"""2026-12-18 撞牆字面的分類與帶日期 reset 解析（REQ-CTL-66）。純函式，零 I/O 外呼。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

import quota_limits as q  # noqa: E402

WEEKLY = ("You've hit your weekly limit · resets Dec 22, 7pm (Asia/Taipei)"
          " · out of usage credits")
HOURLY = "You've hit your 5-hour limit · resets 3:40am (Asia/Taipei)"
AT = datetime.fromisoformat("2026-12-18T10:46:26+08:00")


class WallFormsTest(unittest.TestCase):
    def test_req_ctl_66_both_real_wordings_are_waitable_walls(self) -> None:
        for text in (WEEKLY, HOURLY):
            self.assertEqual(q.classify_limit(text), q.LIMIT_SESSION, text)
        self.assertEqual(q.classify_limit("You've hit your monthly spend limit"), q.LIMIT_SPEND)

    def test_req_ctl_66_dated_reset_is_read_literally(self) -> None:
        self.assertEqual(q.parse_reset_at(WEEKLY, AT).isoformat(), "2026-12-22T19:00:00+08:00")
        self.assertEqual(q.parse_reset_at(HOURLY, AT).isoformat(), "2026-12-19T03:40:00+08:00")
        new_year = datetime.fromisoformat("2026-12-30T12:00:00+08:00")
        self.assertEqual(q.parse_reset_at("resets Jan 2, 7pm", new_year).year, 2027)
        self.assertIsNone(q.parse_reset_at("resets Feb 30, 7pm", AT))

    def test_req_ctl_66_weekly_wall_stays_unhandled_until_something_succeeds(self) -> None:
        """69e6ab81 的形狀（一個回合後撞週牆）：數天後巡邏仍要看得到這筆撞線。"""
        rows = [
            {"type": "assistant", "timestamp": "2026-12-18T02:45:30Z",
             "message": {"model": "claude-opus", "usage": {"input_tokens": 1}, "content": []}},
            {"type": "assistant", "timestamp": "2026-12-18T02:46:26Z",
             "message": {"model": "<synthetic>",
                         "content": [{"type": "text", "text": WEEKLY}]}},
        ]
        with tempfile.TemporaryDirectory(prefix="weekly-wall-") as td:
            path = Path(td) / "s.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            event = q.unhandled_limit_event(path, now=AT.timestamp() + 4 * 86400)
        self.assertEqual(event["kind"], q.LIMIT_SESSION)


if __name__ == "__main__":
    unittest.main()
