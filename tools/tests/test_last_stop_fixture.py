#!/usr/bin/env python3
"""停工案例的凍結樣本：公開 repo 不得夾帶逐字稿內容（白名單欄位），且仍要讀得出事故事實。"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib.sessionctl import last_stop  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "last_stop_fixture_probe", _TOOLS / "probe" / "last_stop_fixture.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

_WALL_TEXT = ("You've hit your weekly limit · resets Dec 29, 7pm (Asia/Taipei)"
              " · out of usage credits")
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")


def _rows() -> list[dict]:
    return [json.loads(ln) for ln in probe.OUT.read_text(encoding="utf-8").splitlines()]


class FrozenSampleTest(unittest.TestCase):
    def assert_only_whitelisted(self, rec: dict) -> None:
        self.assertLessEqual(set(rec), {*probe.TOP_KEYS, "quotaLimits", "message"})
        self.assertIn(rec["type"], ("user", "assistant"))
        self.assertTrue(_STAMP.fullmatch(rec["timestamp"]), rec["timestamp"])
        self.assertIn(rec.get("entrypoint", "cli"), ("cli",))
        self.assertIn(rec.get("apiError", "usage_limit_reached"), ("usage_limit_reached",))
        self.assertIsInstance(rec.get("isApiErrorMessage", False), bool)
        limits = rec.get("quotaLimits", {})
        self.assertLessEqual(set(limits), set(probe.LIMIT_KEYS))
        self.assertIn(limits.get("status", "rejected"), ("rejected", "allowed"))
        self.assertIn(limits.get("rateLimitType", "seven_day"), ("seven_day", "five_hour"))
        self.assertIsInstance(limits.get("resetsAt", 0), int)
        message = rec["message"]
        self.assertLessEqual(set(message), {"role", "content", "model", "usage"})
        self.assertIn(message["role"], ("user", "assistant"))
        self.assertEqual(message.get("model", probe.SYNTHETIC), probe.SYNTHETIC)
        self.assertLessEqual(set(message.get("usage", {})), set(probe.USAGE_KEYS))
        self.assertTrue(all(isinstance(v, int) for v in message.get("usage", {}).values()))
        content = message["content"]
        if isinstance(content, str):
            self.assertEqual(content, probe.PLACEHOLDER)
            return
        for block in content:
            if block["type"] == "tool_use":
                self.assertEqual({k: v for k, v in block.items() if k != "name"},
                                 {"type": "tool_use", "id": "toolu_fixture", "input": {}})
                self.assertIn(block["name"], ("Read", "Edit"))
            else:
                self.assertEqual(set(block), {"type", "text"})
                self.assertEqual(block["type"], "text")
                wall = message.get("model") == probe.SYNTHETIC
                self.assertEqual(block["text"], _WALL_TEXT if wall else probe.PLACEHOLDER)

    def assert_only_listed_files(self, directory: Path) -> None:
        self.assertEqual(sorted(p.name for p in directory.iterdir()), [probe.OUT.name])

    def test_frozen_sample_carries_no_transcript_content(self):
        self.assert_only_listed_files(probe.OUT.parent)
        self.assertLessEqual(probe.OUT.stat().st_size, 60 * 1024)
        for line in probe.OUT.read_text(encoding="utf-8").splitlines():
            # 重複鍵或多餘空白都藏得住文字（json.loads 只留最後一個值）
            self.assertEqual(line, json.dumps(json.loads(line), ensure_ascii=False))
            self.assert_only_whitelisted(json.loads(line))

    def _row_with(self, key: str) -> dict:
        return next(r for r in _rows() if key == "timestamp" or any(
            b["type"] == key for b in r["message"]["content"]))

    def test_text_appended_to_a_timestamp_is_red(self):
        rec = self._row_with("timestamp")
        rec["timestamp"] += " 夾帶的對話原文"
        with self.assertRaises(AssertionError):
            self.assert_only_whitelisted(rec)

    def test_text_smuggled_in_a_block_type_is_red(self):
        rec = self._row_with("text")
        next(b for b in rec["message"]["content"] if b["type"] == "text")["type"] = "夾帶的原文"
        with self.assertRaises(AssertionError):
            self.assert_only_whitelisted(rec)

    def test_extra_file_beside_the_sample_is_red(self):
        tmp = Path(tempfile.mkdtemp(prefix="laststop_fixture_dir_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / probe.OUT.name).write_bytes(b"")
        (tmp / "notes.txt").write_text("夾帶的對話原文", encoding="utf-8")
        with self.assertRaises(AssertionError):
            self.assert_only_listed_files(tmp)

    def test_reducer_drops_everything_it_was_not_asked_to_keep(self):
        secret = "sk-SECRET someone@example.com D:/private"
        rec = {"type": "assistant", "timestamp": "2026-01-01T00:00:00.000Z", "cwd": secret,
               "sessionId": secret, "gitBranch": secret, "toolUseResult": secret,
               "quotaLimits": {"status": "rejected", "overageDisabledReason": secret},
               "message": {"id": secret, "role": "assistant", "model": "claude-x",
                           "usage": {"input_tokens": 3, "note": secret},
                           "content": [{"type": "text", "text": secret},
                                       {"type": "thinking", "thinking": secret},
                                       {"type": "tool_use", "id": secret, "name": "mcp__" + secret,
                                        "input": {"command": secret}}]}}
        self.assertNotIn("SECRET", json.dumps(probe.reduce_record(rec)))
        rec = {"type": "user", "timestamp": "2026-01-01T00:00:00.000Z",
               "message": {"role": "user", "content": secret}}
        self.assertNotIn("SECRET", json.dumps(probe.reduce_record(rec)))

    def test_sample_still_tells_the_incident(self):
        stop, seen = last_stop.scan(probe.OUT)
        self.assertTrue(seen and stop.worked)
        self.assertEqual(stop.limit, "weekly")
        wall = datetime.fromisoformat("2026-12-26T23:57:57+08:00").timestamp()
        self.assertEqual(int(stop.limit_at), int(wall))
        reset = datetime.fromisoformat("2026-12-29T19:00:00+08:00").timestamp()
        self.assertEqual(stop.reset_at, reset)


if __name__ == "__main__":
    unittest.main()
