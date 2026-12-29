"""`sessionctl/last_stop`：新視窗開場的「上次停在哪」（OI-20261229-003，需求 R9）。

全部用沙盒目錄與注入縫；不讀真家目錄、不起 claude、不查排程。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
for _p in (_TOOLS, _TOOLS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lib.sessionctl import handoff, last_stop, oldwin  # noqa: E402
from lib.sessionctl import lost_window_facts as facts  # noqa: E402

_TZ = timezone(timedelta(hours=8))
_WALL = datetime(2026, 12, 26, 23, 57, 57, tzinfo=_TZ)
_CLOSE = datetime(2026, 12, 27, 0, 29, 17, tzinfo=_TZ)
_RESET = datetime(2026, 12, 29, 19, 0, 0, tzinfo=_TZ)
_NOW = datetime(2026, 12, 29, 22, 3, 0, tzinfo=_TZ)
_OLD = "2d7cd9ee-20b1-4ac6-a4d1-741f4feaf92c"
_NEW = "bcf0c677-ff2e-4a9c-9762-b20ee518545f"


def _NO_GIT(*_a, **_k):  # noqa: N802 — 注入的 runner：不跑 git、不查排程
    return 1, "", None


def _NO_QUOTA(_now):  # noqa: N802 — 不讀真額度快取、不打網路
    raise RuntimeError("test")


def _iso(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _rec(when: datetime, kind: str, content, *, entrypoint: str = "cli", **extra) -> dict:
    message = {"role": kind, "content": content}
    message.update(extra.pop("message", {}))
    return {"type": kind, "timestamp": _iso(when), "entrypoint": entrypoint,
            "isSidechain": False, "message": message, **extra}


def _tool(when: datetime, name: str = "PowerShell", **kw) -> dict:
    return _rec(when, "assistant", [{"type": "tool_use", "id": "t1", "name": name, "input": {}}],
                **kw)


def _say(when: datetime, text: str, **kw) -> dict:
    return _rec(when, "assistant", [{"type": "text", "text": text}], **kw)


def _wall(when: datetime = _WALL, kind: str = "seven_day", reset: datetime = _RESET) -> dict:
    return _rec(when, "assistant", [{"type": "text", "text": "You've hit your weekly limit"}],
                message={"model": "<synthetic>"}, isApiErrorMessage=True,
                apiError="usage_limit_reached",
                quotaLimits={"status": "rejected", "rateLimitType": kind,
                             "resetsAt": int(reset.timestamp())})


def _incident_rows() -> list[dict]:
    """事故形狀：做事 → 一則回覆 → 撞週額度牆 → 人關窗 → 之後無人視窗（sdk-cli）自己跑一段。"""
    later = datetime(2026, 12, 29, 21, 53, tzinfo=_TZ)
    return [_rec(_WALL - timedelta(hours=1), "user", "幫我做完"),
            _tool(_WALL - timedelta(minutes=10)),
            _say(_WALL - timedelta(minutes=5), "上次最後一則回覆：batch8 還沒合入。"),
            _wall(),
            _tool(later, entrypoint="sdk-cli"),
            _say(later + timedelta(minutes=5), "無人視窗的話", entrypoint="sdk-cli")]


class _Sandbox(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="last_stop_ut_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.root / "handoff").mkdir()  # 不存在時讀取端會退回系統暫存，沙盒就不密閉
        self.env = {"AUTOSDD_HANDOFF_DIR": str(self.root / "handoff"),
                    "AUTOSDD_TRACE_DIR": str(self.root / "traces")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.live: set[str] = set()

    def write(self, sid: str, rows: list[dict], mtime: datetime | None = None) -> Path:
        path = self.project / f"{sid}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8")
        stamp = (mtime or _NOW - timedelta(minutes=1)).timestamp()
        os.utime(path, (stamp, stamp))
        return path

    def mark_closed(self, sid: str = _OLD, reason: str = "prompt_input_exit",
                    when: datetime = _CLOSE) -> None:
        facts.record_end(sid, reason, now=when.timestamp(), idle=0.05)

    def find(self, now: datetime = _NOW, current: str = _NEW):
        return last_stop.find(self.project, current, env=self.env, now=now,
                              live=lambda sid: sid in self.live)

    def brief(self, now: datetime = _NOW, current: str = _NEW) -> str:
        return last_stop.block(self.project, current, env=self.env, now=now, repo=self.root,
                               live=lambda sid: sid in self.live,
                               backlog=lambda repo: (25, ["OI-1 甲", "OI-2 乙", "OI-3 丙"]),
                               worktrees=lambda repo: [("perf-test-clock", 2, 5)])


class IncidentReplayTest(_Sandbox):
    def test_the_brief_tells_when_why_reset_and_what_is_left(self) -> None:
        self.write(_OLD, _incident_rows())
        self.mark_closed()
        text = self.brief()
        for needle in ("12-26 23:57", "週額度用完", "12-29 19:00", "已重置", "12-27 00:29",
                       "您關掉視窗", "2 天 21 小時", "未結 25 項", "OI-1 甲", "perf-test-clock",
                       "2 筆未合入", "5 個未提交檔", "handoff --ack", "sessionctl.py last-stop",
                       "不用等人重貼背景"):
            self.assertIn(needle, text)

    def test_the_unattended_tail_is_not_the_stop_time_nor_the_last_reply(self) -> None:
        self.write(_OLD, _incident_rows())
        self.mark_closed()
        stop = self.find()
        self.assertEqual(stop.stopped_at, _WALL.timestamp())
        self.assertIn("batch8 還沒合入", stop.last_reply)
        self.assertNotIn("無人視窗", stop.last_reply)

    def test_before_the_reset_it_says_how_long_to_wait(self) -> None:
        self.write(_OLD, _incident_rows())
        self.mark_closed()
        text = self.brief(now=datetime(2026, 12, 27, 19, 0, tzinfo=_TZ))
        self.assertIn("還要等 2 天 0 小時", text)
        self.assertNotIn("已重置", text)

    def test_seven_days_later_it_is_still_shown(self) -> None:
        self.write(_OLD, _incident_rows(), mtime=_WALL)
        self.mark_closed()
        self.assertIn("週額度用完", self.brief(now=_NOW + timedelta(days=7)))

    def test_expired_handoff_ttl_does_not_hide_it(self) -> None:
        self.write(_OLD, _incident_rows(), mtime=_WALL)
        self.mark_closed()
        old = self.root / "handoff" / f"{_OLD}_20261226T100412Z.md"
        old.write_text(f"# 交接包 <!-- sessionctl-handoff sid={_OLD} -->\n", encoding="utf-8")
        stamp = (_NOW - timedelta(days=9)).timestamp()
        os.utime(old, (stamp, stamp))
        text = self.brief(now=_NOW + timedelta(days=7))
        self.assertIn(old.name, text)

    def test_a_live_old_window_is_not_reported(self) -> None:
        self.write(_OLD, _incident_rows())
        self.live.add(_OLD)
        self.assertEqual(self.brief(), "")


class TakenOverTest(_Sandbox):
    def setUp(self) -> None:
        super().setUp()
        self.write(_OLD, _incident_rows(), mtime=_WALL)
        self.mark_closed()

    def test_ack_hides_it_forever_and_no_older_session_takes_its_place(self) -> None:
        self.write("older-0000", [_tool(_WALL - timedelta(days=2))], mtime=_WALL
                   - timedelta(days=2))
        package = last_stop.write_package(self.find(), env=self.env, now=_NOW, repo=self.root,
                                          runner=_NO_GIT, quota_fn=_NO_QUOTA)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": _NEW}), \
                mock.patch.object(oldwin, "on_ack", return_value=""):  # 不掃真排程與行程表
            self.assertEqual(handoff.ack(package), 0)
        self.assertEqual(self.brief(), "")

    def test_ack_made_before_the_stop_does_not_count(self) -> None:
        old = self.root / "handoff" / f"{_OLD}_20261226T100412Z.md"
        old.write_text("x", encoding="utf-8")
        ack = old.with_suffix(".ack")
        ack.write_text(f"acked x sid={_NEW}\n", encoding="utf-8")
        stamp = (_WALL - timedelta(hours=5)).timestamp()
        os.utime(ack, (stamp, stamp))
        self.assertIn("週額度用完", self.brief())

    def test_a_later_session_that_did_real_work_supersedes_it(self) -> None:
        later = _CLOSE + timedelta(days=1)
        self.write("newer-1111", [_tool(later)], mtime=later)
        self.mark_closed("newer-1111", when=later + timedelta(minutes=1))
        self.assertEqual(self.find().sid, "newer-1111")

    def test_a_later_session_that_only_read_does_not_supersede_it(self) -> None:
        later = _CLOSE + timedelta(days=1)
        self.write("reader-2222", [_tool(later, "Read"), _say(later, "看一下")], mtime=later)
        self.assertEqual(self.find().sid, _OLD)

    def test_a_headless_only_session_is_not_a_main_window(self) -> None:
        later = _CLOSE + timedelta(days=1)
        self.write("bot-3333", [_tool(later, entrypoint="sdk-cli")], mtime=later)
        self.assertEqual(self.find().sid, _OLD)


class ReasonTest(_Sandbox):
    def test_five_hour_wall(self) -> None:
        rows = [_tool(_WALL - timedelta(minutes=1)), _wall(kind="five_hour")]
        self.write(_OLD, rows)
        self.mark_closed()
        self.assertIn("五小時額度用完", self.brief())

    def test_wall_followed_by_a_real_reply_is_not_a_stop_reason(self) -> None:
        rows = [_tool(_WALL - timedelta(minutes=1)), _wall(),
                _say(_WALL + timedelta(minutes=1), "續做中")]
        self.write(_OLD, rows)
        self.mark_closed()
        self.assertNotIn("額度用完", self.brief())

    def test_started_without_end_is_an_unexpected_loss(self) -> None:
        self.write(_OLD, [_tool(_WALL)], mtime=_WALL)
        facts.record_start(_OLD, now=(_WALL - timedelta(hours=1)).timestamp())
        self.assertIn("意外中斷", self.brief())

    def test_no_marker_at_all_says_unmeasurable(self) -> None:
        self.write(_OLD, [_tool(_WALL)], mtime=_WALL)
        self.assertIn("關閉方式量不到", self.brief())

    def test_an_unreadable_transcript_is_said_out_loud(self) -> None:
        (self.project / f"{_OLD}.jsonl").mkdir()
        self.assertIn("讀不到", self.brief())


class PackageTest(_Sandbox):
    def test_package_carries_the_full_last_reply_and_the_stop_reason(self) -> None:
        self.write(_OLD, _incident_rows())
        self.mark_closed()
        stop = self.find()
        package = last_stop.write_package(stop, env=self.env, now=_NOW, repo=self.root,
                                          runner=_NO_GIT, quota_fn=_NO_QUOTA)
        text = package.read_text(encoding="utf-8")
        self.assertEqual(package.name, last_stop.package_path(stop).name)
        self.assertIn("### 18 上次最後一則主控回覆全文", text)
        self.assertIn("### 19 停下原因與重置時刻", text)
        self.assertIn("batch8 還沒合入", text)
        self.assertIn("週額度用完", text)
        self.assertIn(handoff.MAIN_MARK, text)

    def test_package_is_written_once_per_stop(self) -> None:
        self.write(_OLD, _incident_rows())
        stop = self.find()
        first = last_stop.write_package(stop, env=self.env, now=_NOW, repo=self.root,
                                        runner=_NO_GIT, quota_fn=_NO_QUOTA)
        first.write_text("人手改過", encoding="utf-8")
        again = last_stop.write_package(stop, env=self.env, now=_NOW, repo=self.root,
                                        runner=_NO_GIT, quota_fn=_NO_QUOTA)
        self.assertEqual(again.read_text(encoding="utf-8"), "人手改過")


class ResumeHintTest(_Sandbox):
    def test_reopening_an_old_window_says_the_rewrite_cost(self) -> None:
        usage = {"usage": {"input_tokens": 2, "cache_read_input_tokens": 400000,
                           "cache_creation_input_tokens": 1000}}
        path = self.write(_OLD, [_say(_WALL, "a", message=usage)], mtime=_WALL)
        text = last_stop.resume_hint(path, now=_NOW)
        for needle in ("401,002", "快取已冷", "改開新視窗", "2 天 22 小時"):
            self.assertIn(needle, text)

    def test_a_warm_window_says_nothing(self) -> None:
        path = self.write(_OLD, [_say(_NOW - timedelta(minutes=10), "a")])
        self.assertEqual(last_stop.resume_hint(path, now=_NOW), "")


class HookWiringTest(_Sandbox):
    def test_the_sessionstart_brief_puts_the_block_first(self) -> None:
        import session_brief_oi  # noqa: PLC0415

        self.write(_OLD, _incident_rows())
        self.mark_closed()
        new = self.project / f"{_NEW}.jsonl"
        got = session_brief_oi.lead({"session_id": _NEW, "transcript_path": str(new),
                                     "source": "startup", "cwd": str(self.root)})
        self.assertTrue(got.startswith("\n📌 上次停在"), got)

    def test_compact_says_nothing(self) -> None:
        import session_brief_oi  # noqa: PLC0415

        self.write(_OLD, _incident_rows())
        got = session_brief_oi.lead({"session_id": _NEW, "source": "compact",
                                     "transcript_path": str(self.project / "x.jsonl")})
        self.assertEqual(got, "")


class CloseWindowWordingTest(unittest.TestCase):
    def test_the_line_states_what_really_happens(self) -> None:
        import quota_messages  # noqa: PLC0415

        text = quota_messages.close_window_line("12-29 19:00")
        for needle in ("可以放心關掉視窗", "12-29 19:00", "開場會自動提示", "關掉就等您開"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
