"""`tools/lib/sessionctl/hold.py` 與 `sessionctl hold`（TCS-AutoSwitch REQ-AS-04、E2E-AS-07／13）。

WHY：hold 是「本任務需要上下文」的宣告，只擋邊界成本換手 C 列；無人窗口沒有人可以接手被擱置的換手，
所以必須拒絕且不留狀態檔（否則無人窗口的 C 列會被一個永遠不會失效的 hold 悄悄關掉）。
縫：`AUTOSDD_TRACE_DIR` 指 tmp（狀態檔與痕跡都落在那）；指令面用真行程（subprocess）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.sessionctl import hold  # noqa: E402

SID = "aa11bb22-cccc-dddd-eeee-ffff00001111"
MARK = hold.K1_MARKER


def _human(at: str, text: str = "請繼續") -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "timestamp": at,
            "message": {"content": text}}


def _asst(text: str, mid: str, side: bool = False) -> dict:
    return {"type": "assistant", "timestamp": "2026-12-05T00:00:00+08:00", "isSidechain": side,
            "message": {"id": mid, "content": [{"type": "text", "text": text}]}}


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.env = {**os.environ, "AUTOSDD_TRACE_DIR": str(self.tmp), "CLAUDE_CODE_SESSION_ID": SID}
        self.env.pop("AUTOSDD_UNATTENDED", None)

    def run_hold(self, *args: str, **env) -> subprocess.CompletedProcess:
        cmd = [sys.executable, str(_REPO / "tools" / "sessionctl.py"), "hold", *args]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120,
                              env={**self.env, **env}, cwd=str(self.tmp))

    @property
    def state(self) -> Path:
        return self.tmp / "switch" / f"{SID}.hold.json"

    def trace_events(self) -> list[str]:
        path = self.tmp / "autosdd_session_switch.jsonl"
        if not path.is_file():
            return []
        return [json.loads(x)["event"] for x in path.read_text(encoding="utf-8").splitlines()]


class HoldCliTest(_Case):
    def test_set_status_off_round_trip_in_a_real_process(self) -> None:
        done = self.run_hold("--why", "測試需要這份上下文")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("HOLD=on", done.stdout)
        self.assertTrue(self.state.is_file())
        self.assertIn("HOLD=on", self.run_hold("--status").stdout)
        off = self.run_hold("--off")
        self.assertEqual((off.returncode, off.stdout.strip()), (0, "HOLD=off"))
        self.assertFalse(self.state.exists())
        self.assertEqual(self.trace_events(), ["hold_set", "hold_off"])

    def test_a_short_why_is_rejected_and_writes_nothing(self) -> None:
        """`--why` 少於 8 字 ⇒ rc≠0、不寫狀態檔（一個沒說清理由的 hold 不接受）。"""
        for args in (("--why", "太短了"), ()):
            done = self.run_hold(*args)
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertFalse(self.state.exists())

    def test_unattended_window_is_refused_rc4_before_any_other_check(self) -> None:
        """E2E-AS-13：無人窗口 rc 4、輸出「無人窗口不接受 hold」、無狀態檔、痕跡 `hold_refused`。
        `--why` 只有 6 字也一樣先拒（檢查順序：無人窗口在長度檢查之前）。"""
        done = self.run_hold("--why", "無人窗口測試", AUTOSDD_UNATTENDED="1")
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertIn("無人窗口不接受 hold", done.stdout)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.trace_events(), ["hold_refused"])
        again = self.run_hold("--why", "夠長的理由說明文字", AUTOSDD_UNATTENDED="1")
        self.assertEqual(again.returncode, 4)
        self.assertEqual(self.trace_events().count("hold_refused"), 2)

    def test_missing_sid_is_rc2_not_a_guess(self) -> None:
        env = {k: v for k, v in self.env.items() if k != "CLAUDE_CODE_SESSION_ID"}
        done = subprocess.run([sys.executable, str(_REPO / "tools" / "sessionctl.py"), "hold",
                               "--why", "夠長的理由說明文字"], capture_output=True, text=True,
                              encoding="utf-8", env=env, timeout=120, cwd=str(self.tmp))
        self.assertEqual(done.returncode, 2)
        self.assertFalse(self.state.exists())


class HoldActiveTest(_Case):
    def test_expires_at_the_next_human_prompt_not_before(self) -> None:
        transcript = self.tmp / "t.jsonl"
        self.run_hold("--why", "測試需要這份上下文")
        since = json.loads(self.state.read_text(encoding="utf-8"))["since"]
        transcript.write_text(json.dumps(_human("2000-01-01T00:00:00+00:00")) + "\n",
                              encoding="utf-8")  # hold 之前的提示不算
        with _env(self.env):
            self.assertTrue(hold.active(SID, transcript))
            transcript.write_text(json.dumps(_human("2000-01-01T00:00:00+00:00")) + "\n"
                                  + json.dumps(_human("2999-01-01T00:00:00+00:00")) + "\n",
                                  encoding="utf-8")
            self.assertFalse(hold.active(SID, transcript))
        self.assertFalse(self.state.exists(), since)
        self.assertEqual(self.trace_events(), ["hold_set", "hold_expired"])

    def test_unreadable_transcript_keeps_the_hold(self) -> None:
        self.run_hold("--why", "測試需要這份上下文")
        with _env(self.env):
            self.assertTrue(hold.active(SID, self.tmp / "missing.jsonl"))
            self.assertTrue(hold.active(SID, None))

    def test_no_state_file_means_no_hold(self) -> None:
        with _env(self.env):
            self.assertFalse(hold.active(SID, None))


class K1PendingTest(_Case):
    def check(self, rows: list[dict]) -> bool:
        path = self.tmp / "k1.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8")
        return hold.k1_pending(path)

    def test_marker_in_the_last_main_text_with_no_human_after_is_pending(self) -> None:
        """E2E-AS-08 前半：最後一則主控文字含 SI 卡核心區標記、其後無真人提示 ⇒ K=1 待決。"""
        self.assertTrue(self.check([_human("2026-12-05T00:00:00+08:00"),
                                    _asst(f"卡內容\n{MARK}\n引用", "a")]))

    def test_a_human_prompt_after_the_card_clears_it(self) -> None:
        self.assertFalse(self.check([_asst(f"{MARK}", "a"), _human("2026-12-05T01:00:00+08:00")]))

    def test_a_later_plain_text_or_a_subagent_card_do_not_count(self) -> None:
        self.assertFalse(self.check([_asst(f"{MARK}", "a"), _asst("後來的普通回覆", "b")]))
        self.assertFalse(self.check([_asst(f"{MARK}", "side", side=True)]))
        self.assertTrue(self.check([_asst(f"{MARK}", "a"), _asst(f"{MARK}", "side", side=True),
                                    _asst("子代理的普通文字", "s2", side=True)]))

    def test_no_marker_or_unreadable_is_false(self) -> None:
        self.assertFalse(self.check([_asst("沒有標記", "a")]))
        self.assertFalse(hold.k1_pending(self.tmp / "missing.jsonl"))
        self.assertFalse(hold.k1_pending(None))


class _env:  # noqa: N801 — context manager：AUTOSDD_TRACE_DIR 指到 tmp（hold 讀 os.environ）
    def __init__(self, env: dict) -> None:
        self.env, self.old = env, {}

    def __enter__(self) -> None:
        for key in ("AUTOSDD_TRACE_DIR",):
            self.old[key] = os.environ.get(key)
            os.environ[key] = self.env[key]

    def __exit__(self, *exc) -> None:
        for key, val in self.old.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
