"""2026-12-18 撞牆字面的分類與帶日期 reset 解析（REQ-CTL-66）。純函式，零 I/O 外呼。"""
from __future__ import annotations

import json
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta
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


def _record(text: str, *, status: int = 429, api_error: str | None = "usage_limit_reached",
            resets_at: int | None = None) -> dict:
    """真逐字稿的撞線記錄形狀（harness 2.1.330／352；結構欄位在頂層）。"""
    rec = {"type": "assistant", "timestamp": "2026-12-18T02:46:26Z",
           "isApiErrorMessage": True, "error": "rate_limit", "apiErrorStatus": status,
           "message": {"model": "<synthetic>", "content": [{"type": "text", "text": text}]}}
    if api_error:
        rec["apiError"] = api_error
        rec["quotaLimits"] = {"status": "rejected", "rateLimitType": "seven_day"}
        if resets_at:
            rec["quotaLimits"]["resetsAt"] = resets_at
    return rec


REWORDED = "Weekly allowance used up, come back later"
RESETS = int(datetime.fromisoformat("2026-12-22T19:00:00+08:00").timestamp())


def _event_of(*records: dict) -> dict | None:
    with tempfile.TemporaryDirectory(prefix="wall-record-") as td:
        path = Path(td) / "s.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        return q.unhandled_limit_event(path, now=AT.timestamp() + 3600)


class StructuralWallTest(unittest.TestCase):
    def test_req_ctl_67_unknown_wording_is_still_a_waitable_wall(self) -> None:
        event = _event_of(_record(REWORDED, resets_at=RESETS))
        self.assertEqual((event["kind"], event["wording_known"]), (q.LIMIT_SESSION, False))
        self.assertEqual(q.event_reset_at(event, AT).timestamp(), RESETS)
        known = _event_of(_record(WEEKLY))
        self.assertTrue(known["wording_known"])
        self.assertEqual(q.event_reset_at(known, AT).isoformat(), "2026-12-22T19:00:00+08:00")

    def test_req_ctl_67_server_side_throttle_is_transient(self) -> None:
        text = "API Error: Server is temporarily limiting requests (not your usage limit) · x"
        self.assertEqual(q.classify_limit(text), q.LIMIT_TRANSIENT)
        self.assertIsNone(_event_of(_record(text, api_error=None)))

    def test_req_ctl_67_spend_and_transient_are_not_swallowed(self) -> None:
        spend = _event_of(_record("You've hit your monthly spend limit"))
        self.assertEqual(spend["kind"], q.LIMIT_SPEND)
        self.assertIsNone(_event_of(_record("API Error: overloaded", status=529, api_error=None)))
        self.assertIsNone(_event_of(_record("try again", api_error=None)))

    def test_req_ctl_68_fallback_picks_only_a_full_axis(self) -> None:
        def axis(pct: float, hours: int) -> dict:
            return {"pct": pct, "resets_at": (AT + timedelta(hours=hours)).isoformat()}

        def pick(*axes: dict):
            return q.fallback_reset_at({"axes": list(axes)}, AT)

        self.assertEqual(pick(axis(100, 80), axis(40, 3)), AT + timedelta(hours=80))
        self.assertEqual(pick(axis(100, 2), axis(100, 80)), AT + timedelta(hours=80))
        self.assertIsNone(pick(axis(40, 3), axis(97, 50)), "沒有任何軸滿 ⇒ 不推時刻")
        self.assertIsNone(pick(axis(100, -1)))
        self.assertIsNone(q.fallback_reset_at(None, AT))

    def test_req_ctl_67_sentinel_arms_at_the_record_reset(self) -> None:
        import session_resume_planner as planner

        event = _event_of(_record(REWORDED, resets_at=RESETS))
        decision = planner.sentinel_decide(event, "", 5.0, AT)
        self.assertEqual(decision["action"], "arm_reset")
        self.assertEqual(decision["reset_at"].timestamp(), RESETS)

if __name__ == "__main__":
    unittest.main()
