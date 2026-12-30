"""主控視窗意外消失的接回（PRD §4.5.16；OI-20261226-019）：登記目錄、逐字稿、狀態全用暫存夾具。"""
import ctypes
import functools
import io
import json
import os
import re
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _bounded_wait import run_bounded

_TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_TOOLS / "lib"), str(_TOOLS)]

import claude_session_registry  # noqa: E402
import proc_identity  # noqa: E402
import quota_escalation  # noqa: E402
import quota_messages  # noqa: E402
import quota_policy  # noqa: E402
import quota_policy_env  # noqa: E402
import relay_machine  # noqa: E402

import session_resume_planner  # noqa: E402
from lib.sessionctl import (  # noqa: E402
    crashguard,
    handoff,
    lost_window,
    no_main_window,
    oldwin_park,
    park,
    park_announce,
    park_chain,
    park_takeover,
    procstop,
    side_effect_gate,
    statuscmd,
    switchexec,
)
from lib.sessionctl import lost_window_facts as facts  # noqa: E402

SID = "aaaaaaaa-1111-2222-3333-444444444444"
OTHER = "bbbbbbbb-1111-2222-3333-444444444444"
AGENT_CWD = "agent-worktree"  # 提示裡要原樣帶出的工作目錄字串
NOW = datetime(2026, 12, 26, 15, 8).astimezone()
BORN = NOW - timedelta(hours=1)
STAMP = int(BORN.timestamp() * 1e7) + facts.FILETIME_EPOCH


def _iso(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


class _Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s62_lost_window_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo, self.reg, self.proj = (self.tmp / n for n in ("repo", "reg", "proj"))
        for folder in (self.repo, self.reg, self.proj):
            folder.mkdir()
        env = mock.patch.dict(os.environ, {
            "AUTOSDD_TRACE_DIR": str(self.tmp / "trace"),
            "AUTOSDD_HANDOFF_DIR": str(self.tmp / "handoff")})
        env.start()
        self.addCleanup(env.stop)
        self.log = self.tmp / "sentinel.jsonl"
        self.transcript = self.proj / f"{SID}.jsonl"
        self.live_stamps, self.calls = {}, []
        self.S = {
            "sessions_dir": self.reg, "repo": self.repo, "platform": "win32",
            "created_of": self.live_stamps.get, "pid_alive": lambda _p: False,
            "boot": lambda: (NOW - timedelta(days=1)).timestamp(),
            "quota": lambda: "CONTINUE", "backlog": lambda: [],
            "transcript": lambda _s: self.transcript,
            "ensure": lambda sid, tp, **kw: self.tmp / "pkg.md",
            "resume": self._resume, "spawn": self._spawn,
            "runner": lambda argv, **kw: (0, "", None)}
        self.resume_rc = self.spawn_rc = 0
        self.write_transcript()

    def _resume(self, sid, pkg, **kw):
        self.calls.append(("resume", sid, kw["prompt"]))
        kw["runner"](["claude", "-r", sid])
        return self.resume_rc

    def _spawn(self, pkg, **kw):
        self.calls.append(("spawn", str(pkg), kw["origin"]))
        return self.spawn_rc

    def write_transcript(self, *tail, minutes_ago=15):
        rows = [{"type": "user", "timestamp": _iso(minutes_ago + 1), "cwd": str(self.repo),
                 "message": {"role": "user", "content": "修一下"}},
                *(tail or (self.assistant("tool_use", minutes_ago),))]
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def assistant(self, stop, minutes_ago=15):
        return {"type": "assistant", "timestamp": _iso(minutes_ago),
                "message": {"role": "assistant", "stop_reason": stop,
                            "content": [{"type": "text", "text": "x"}]}}

    def agent(self, name="a1", minutes_ago=14, **meta):
        folder = self.proj / SID / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"agent-{name}.meta.json").write_text(
            json.dumps({"description": "修監看案例", **meta}), encoding="utf-8")
        (folder / f"agent-{name}.jsonl").write_text(json.dumps({
            "type": "assistant", "timestamp": _iso(minutes_ago), "cwd": AGENT_CWD,
            "message": {"content": [{"type": "tool_use", "name": "PowerShell"}]}}) + "\n",
            encoding="utf-8")

    def row(self, pid, sid, stamp, entrypoint="cli", cwd=None, live=True, kind=None):
        (self.reg / f"{pid}.json").write_text(json.dumps({
            "pid": pid, "sessionId": sid, "procStart": str(stamp), "entrypoint": entrypoint,
            "kind": kind, "cwd": str(cwd or self.repo)}), encoding="utf-8")
        if live:
            self.live_stamps[pid] = stamp

    def seen_then_died(self, *, started=True, end=None, idle=1.0):
        """上一次巡邏看過它活著；之後行程不在。"""
        if started:
            facts.record_start(SID, BORN.timestamp())
        facts.observe(SID, [{"pid": 8244, "procStart": str(STAMP), "entrypoint": "cli"}],
                      (NOW - timedelta(minutes=10)).timestamp())
        if end:
            facts.record_end(SID, end, (NOW - timedelta(minutes=9)).timestamp(), idle=idle)

    def patrol(self, tick=False, **env):
        return lost_window.on_patrol(SID, self.log, env=dict(os.environ, **env), S=self.S,
                                     clock=lambda: NOW, flag_from_tick=tick)

    def traces(self):
        path = self.tmp / "trace" / "autosdd_session_switch.jsonl"
        rows = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [(r["event"], r.get("reason")) for r in map(json.loads, rows)
                if r["event"].startswith("lost_window")]


class DetectAndResumeTest(_Base):
    def test_killed_window_with_open_agent_is_resumed_once(self):
        self.seen_then_died()
        self.agent()
        self.assertEqual(self.patrol(), "resumed")
        kind, sid, prompt = self.calls[0]
        self.assertEqual((kind, sid), ("resume", SID))
        for token in ("意外中斷", "a1", "修監看案例", "PowerShell", AGENT_CWD, "SendMessage"):
            self.assertIn(token, prompt)
        self.assertEqual(self.patrol(), "skipped:already_resumed")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("主控行程已不在", self.log.read_text(encoding="utf-8"))

    def test_live_window_is_recorded_and_left_alone(self):
        self.row(8244, SID, STAMP)
        self.assertEqual(self.patrol(), "alive")
        self.assertEqual(facts.read_state(SID)["observed"][0]["pid"], 8244)
        self.assertEqual(self.calls, [])

    def test_dead_registry_row_counts_as_seen_alive(self):
        facts.record_start(SID, BORN.timestamp())
        self.row(8244, SID, STAMP, live=False)
        with mock.patch.object(park_announce, "announce"):
            self.assertEqual(self.patrol(), "skipped:death_time_unknown",
                             "登記檔殘留列沒有「最後看到它活著」的時刻 ⇒ 量不到，只通知不開窗")
        self.assertEqual(self.calls, [])

    def test_never_seen_is_not_resumed(self):
        self.row(8244, SID, STAMP, entrypoint="sdk-cli", live=False)
        self.assertEqual(self.patrol(), "skipped:never_seen")

    def test_unreadable_registry_is_not_judged(self):
        self.seen_then_died()
        self.S["sessions_dir"] = self.tmp / "missing"
        self.assertEqual(self.patrol(), "skipped:registry_unreadable")

    def test_headless_process_on_same_sid_blocks(self):
        self.seen_then_died()
        self.row(9, SID, STAMP + 1, entrypoint="sdk-cli")
        self.assertEqual(self.patrol(), "skipped:another_driver")


class HumanCloseTest(_Base):
    def test_exit_commands_are_never_reopened(self):
        for reason in facts.END_HUMAN:
            self.seen_then_died(end=reason)
            self.S["boot"] = NOW.timestamp
            self.assertEqual(self.patrol(), f"skipped:closed_by_human:{reason}")
        self.assertEqual(self.calls, [])

    def test_a_reboot_never_turns_a_human_close_into_an_accident(self):
        """NMA（OI-20261229-003）：人自己關機時剛動過滑鼠，「重開機過＝意外」已刪。"""
        self.seen_then_died(end="other")
        self.assertEqual(self.patrol(), "skipped:closed_by_human:other")
        self.S["boot"] = (NOW - timedelta(minutes=2)).timestamp
        self.assertEqual(self.patrol(), "skipped:closed_by_human:other")
        self.assertEqual(self.calls, [])

    def test_unmeasured_idle_counts_as_human(self):
        self.seen_then_died(end="other", idle=None)
        with mock.patch.object(facts, "user_idle_seconds", return_value=None):
            facts.record_end(SID, "other", (NOW - timedelta(minutes=9)).timestamp(), idle=None)
        self.assertEqual(self.patrol(), "skipped:closed_by_human:other")

    def test_end_marker_of_an_older_incarnation_is_ignored(self):
        facts.record_end(SID, "prompt_input_exit", (BORN - timedelta(hours=1)).timestamp())
        self.seen_then_died(started=False)
        data = facts.read_marker(SID)
        facts._write(facts.state_dir(write=True) / f"{SID}.marker.json",
                     dict(data, started_at=BORN.timestamp()))
        self.assertEqual(self.patrol(), "resumed")

    def test_without_start_record_the_hook_is_unproven(self):
        self.seen_then_died(started=False)
        self.assertEqual(self.patrol(), "skipped:end_hook_unproven")


class OnlyAFreshDeathIsReopenedTest(_Base):
    """NMA P6：只接回剛當掉的主視窗（45 分鐘內看過它活著、之後沒重開機）；否則只通知一次。"""

    def _only_told(self, reason):
        with mock.patch.object(park_announce, "announce") as said:
            self.assertEqual([self.patrol(), self.patrol()], [f"skipped:{reason}"] * 2)
        said.assert_called_once()
        self.assertEqual(self.calls, [])

    def test_a_death_older_than_45_minutes_is_only_told(self):
        facts.record_start(SID, BORN.timestamp())
        facts.observe(SID, [{"pid": 8244, "procStart": str(STAMP), "entrypoint": "cli"}],
                      (NOW - timedelta(minutes=46)).timestamp())
        self._only_told("stale_death")

    def test_a_reboot_since_it_was_last_seen_is_only_told(self):
        self.seen_then_died()
        self.S["boot"] = (NOW - timedelta(minutes=2)).timestamp
        self._only_told("rebooted")

    def test_unknown_boot_time_is_only_told(self):
        self.seen_then_died()
        self.S["boot"] = lambda: None
        self._only_told("boot_unknown")


def _last_boot_event() -> float | None:
    """系統事件記錄最近一次「開機」（Kernel-Boot 27；休眠喚醒 BootType 2 不算）；讀不到 ⇒ None。"""
    query = ("*[System[Provider[@Name='Microsoft-Windows-Kernel-Boot'] and (EventID=27)]"
             " and EventData[Data[@Name='BootType']!='2']]")
    try:
        out = run_bounded(["wevtutil", "qe", "System", f"/q:{query}", "/c:1", "/rd:true",
                           "/f:xml"], capture_output=True, encoding="utf-8", errors="replace",
                          check=True).stdout
        stamp = re.search(r"SystemTime=['\"]([0-9T:\-]+)", out).group(1)
    except (OSError, subprocess.SubprocessError, AttributeError):
        return None
    return datetime.fromisoformat(stamp).replace(tzinfo=UTC).timestamp()


class LogonBoundBootTimeTest(unittest.TestCase):
    """快速啟動關機再開機不重置 GetTickCount64 ⇒ 開機起點要與主控台登入時刻取較晚者（P1-2）。"""

    def boot(self, ticks, logon):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(facts, "_tick_boot_time", return_value=ticks), \
                mock.patch.object(facts, "_console_logon_time", return_value=logon):
            return facts.boot_time()

    def test_the_later_of_the_two_sources_wins_and_one_missing_is_unknown(self):
        self.assertEqual(self.boot(100.0, 900.0), 900.0)  # 快速啟動：登入晚於推得的開機
        self.assertEqual(self.boot(900.0, 100.0), 900.0)
        self.assertIsNone(self.boot(None, 900.0))
        self.assertIsNone(self.boot(100.0, None))
        self.assertEqual(ctypes.sizeof(facts._wts_info_type()), 216)

    def test_the_real_call_is_not_earlier_than_the_last_logged_boot(self):
        got = facts.boot_time()
        if sys.platform != "win32":
            self.assertIsNone(got)
            return
        event = _last_boot_event()
        floor = facts._tick_boot_time() if event is None else event - 300
        self.assertGreaterEqual(got, floor)
        self.assertLessEqual(got, datetime.now().timestamp() + 1)


class ColdResumeCostTest(_Base):
    def test_a_cold_and_big_session_goes_straight_to_a_new_window(self):
        self.seen_then_died()
        with mock.patch.object(lost_window, "_prefer_fresh", return_value=True), \
                mock.patch.object(lost_window, "_fill_main_layer"):
            self.assertEqual(self.patrol(), "resumed")
        self.assertEqual([c[0] for c in self.calls], ["spawn"], "冷且划算就不續跑原視窗")

    def test_the_formula_decides_from_the_real_transcript(self):
        big = dict(self.assistant("tool_use"))
        big["message"] = dict(big["message"], id="m1", model="claude-opus-5-6",
                              usage={"input_tokens": 400_000, "output_tokens": 1})
        self.write_transcript(big, minutes_ago=15)
        with mock.patch("lib.sessionctl.cachestate.cache_state", return_value={"cold": True}):
            self.assertTrue(lost_window._prefer_fresh(self.transcript, {}, NOW))
        with mock.patch("lib.sessionctl.cachestate.cache_state", return_value={"cold": False}):
            self.assertFalse(lost_window._prefer_fresh(self.transcript, {}, NOW))


class NobodyElseAndUnfinishedTest(_Base):
    def test_other_live_window_in_same_project_blocks_and_is_told_once(self):
        self.seen_then_died()
        self.agent()
        self.row(39692, OTHER, 111)
        with mock.patch("lib.sessionctl.oldwin.notice") as notice:
            self.assertEqual(self.patrol(), "skipped:other_window")
            self.assertEqual(self.patrol(), "skipped:other_window")
        self.assertEqual(self.calls, [])
        notice.assert_called_once()
        self.assertEqual(notice.call_args.args[0], OTHER)

    def test_live_window_of_another_project_does_not_block(self):
        self.seen_then_died()
        self.row(39692, OTHER, 111, cwd=self.tmp / "elsewhere")
        self.assertEqual(self.patrol(), "resumed")

    def test_handed_over_session_is_skipped(self):
        self.seen_then_died()
        with mock.patch("lib.sessionctl.seal.wake_package", return_value=self.tmp / "p.md"):
            self.assertEqual(self.patrol(), "skipped:handed_over_or_sealed")

    def test_park_marker_owns_the_session(self):
        self.seen_then_died()
        marker = {"status": "armed", "valid_until": _iso(-60)}
        with mock.patch("lib.sessionctl.park.read_marker", return_value=marker):
            self.assertEqual(self.patrol(), "skipped:parked")
        with mock.patch("lib.sessionctl.park.read_marker",
                        return_value=dict(marker, valid_until=_iso(60))):
            self.assertEqual(self.patrol(), "resumed")

    def test_finished_turn_without_leftovers_is_not_resumed(self):
        self.seen_then_died()
        self.write_transcript(self.assistant("end_turn"))
        self.agent(finished=True)
        self.assertEqual(self.patrol(), "skipped:nothing_pending")

    def test_each_leftover_kind_counts(self):
        self.seen_then_died()
        shell = {"type": "assistant", "timestamp": _iso(15), "message": {"content": [{
            "type": "tool_use", "id": "t1", "name": "PowerShell",
            "input": {"command": "sleep 999", "run_in_background": True}}],
            "stop_reason": "end_turn"}}
        self.write_transcript(shell)
        self.assertEqual(lost_window.gather(SID, self.transcript, os.environ, NOW, self.S)
                         .pending(), ["shell:t1"])
        self.write_transcript(self.assistant("end_turn"))
        self.agent()
        self.assertEqual(lost_window.gather(SID, self.transcript, os.environ, NOW, self.S)
                         .pending(), ["agent:a1"])

    def test_quiet_and_quota_wait_without_losing_state(self):
        self.seen_then_died()
        self.write_transcript(minutes_ago=1)
        self.assertEqual(self.patrol(), "skipped:not_quiet")
        self.write_transcript()
        self.S["quota"] = lambda: "WAIT_RESET"
        self.assertEqual(self.patrol(), "skipped:quota")
        self.S["quota"] = lambda: "NODISPATCH"  # 只限制派代理，主控自己能繼續做
        self.assertEqual(self.patrol(), "resumed")

    def test_a_window_that_closed_while_nobody_was_there_is_not_a_human_close(self):
        """終端機半夜自己掛掉，claude 一樣會收尾並回報 `other`；沒人在電腦前就不是人關的。"""
        self.seen_then_died(end="other", idle=lost_window.HUMAN_AWAY_SECONDS)
        self.assertEqual(self.patrol(), "resumed")

    def test_an_editor_window_on_the_same_project_also_blocks_a_second_window(self):
        self.seen_then_died()
        self.row(77, OTHER, STAMP + 5, entrypoint="claude-vscode", kind="interactive")
        self.assertEqual(self.patrol(), "skipped:other_window")
        self.assertEqual(self.calls, [])

    def test_backlog_counts_inside_the_sentinel_tick_and_is_never_charged(self):
        """哨兵自己補的無人旗標不得讓積壓判定失效；沒接回的巡邏也不得吃掉推進次數（上限 3）。"""
        self.seen_then_died()
        self.write_transcript(self.assistant("end_turn"))
        ruling = SimpleNamespace(action="CONTINUE", degraded=False, reserve_until="")
        self.S.update(backlog=lambda: [{"id": "OI-1"}], idle_ruling=lambda *_a: ruling,
                      quota=lambda: "WAIT_RESET")
        seen = [self.patrol(tick=True, AUTOSDD_UNATTENDED="1") for _ in range(5)]
        self.assertEqual(seen, ["skipped:quota"] * 5)
        self.S["quota"] = lambda: "CONTINUE"
        self.assertEqual(self.patrol(tick=True, AUTOSDD_UNATTENDED="1"), "resumed")


class ActionTest(_Base):
    def test_a_window_that_opened_but_stays_silent_is_never_opened_twice(self):
        """視窗起來了、只是限時內逐字稿沒長大：再開 FRESH 就是兩個主控做同一份工作；只告警一次。"""
        self.seen_then_died()
        self.resume_rc = 1
        self.S.update(runner=lambda argv, **kw: (0, "", 4242), pid_alive=lambda pid: pid == 4242)
        with mock.patch.object(park_announce, "announce") as said:
            self.assertEqual([self.patrol(), self.patrol()], ["resumed", "skipped:already_resumed"])
        self.assertEqual([c[0] for c in self.calls], ["resume"])
        said.assert_called_once()

    def test_notify_mode_and_resume_off_only_announce_once(self):
        self.seen_then_died()
        for env in ({"AUTOSDD_SESSION_SWITCH_MODE": "notify"}, {"AUTOSDD_RESUME_OFF": "1"}):
            with mock.patch.object(park_announce, "announce") as said:
                self.assertEqual(self.patrol(**env), "skipped:notify_only")
            self.assertLessEqual(said.call_count, 1)
        self.assertEqual(self.calls, [])

    def test_unmeasurable_liveness_is_never_read_as_dead(self):
        self.seen_then_died()
        self.row(9, SID, STAMP + 1, live=False)
        self.S["pid_alive"] = lambda _p: True
        self.assertEqual(self.patrol(), "skipped:liveness_unmeasurable")
        self.S.update(pid_alive=lambda _p: False, platform="darwin")
        self.assertEqual(self.patrol(), "skipped:liveness_unmeasurable")
        self.assertEqual(lost_window.status_lines(os.environ, S=self.S, now=NOW), [])
        self.assertEqual(self.calls, [])

    def test_resume_failure_falls_back_to_fresh_with_finalized_package(self):
        self.seen_then_died()
        pkg = self.tmp / "pkg.md"
        main = f"{handoff.MAIN_MARK}\n\n{handoff._skeleton()}\n"
        pkg.write_text(f"# 交接包\n\n## 機械層\nx\n\n{main}", encoding="utf-8")
        self.resume_rc = 1
        self.assertEqual(self.patrol(), "resumed")
        self.assertEqual([c[0] for c in self.calls], ["resume", "spawn"])
        self.assertEqual(handoff.finalize(pkg), (0, []))

    def test_three_failures_then_give_up_and_alert_once(self):
        self.seen_then_died()
        self.resume_rc = self.spawn_rc = 1
        with mock.patch.object(park_announce, "announce") as said:
            results = [self.patrol() for _ in range(5)]
        self.assertEqual(results, ["failed"] * 3 + ["skipped:gave_up"] * 2)
        said.assert_called_once()
        self.assertIn(("lost_window_gave_up", None), self.traces())

    def test_resume_loop_is_capped(self):
        self.seen_then_died()
        state = facts.read_state(SID)
        state["resumes"] = [NOW.timestamp() - 60] * lost_window.MAX_RESUMES_PER_DAY
        facts.write_state(state)
        self.assertEqual(self.patrol(), "skipped:resume_loop")

    def test_every_skip_leaves_a_trace(self):
        self.seen_then_died(end="clear")
        self.patrol()
        self.assertEqual(self.traces(), [("lost_window_skipped", "closed_by_human:clear")])

    def test_probe_error_is_traced_not_raised(self):
        self.seen_then_died()
        self.S["boot"] = mock.Mock(side_effect=RuntimeError)
        self.assertIsNone(self.patrol())
        self.assertEqual(self.traces(), [("lost_window_skipped", "error:RuntimeError")])


class WiringTest(_Base):
    def test_sentinel_patrol_hook_point_calls_it_with_claude(self):
        with mock.patch.object(lost_window, "on_patrol") as called:
            park_takeover.on_patrol(SID, self.log, env={}, claude="c.exe", flag_from_tick=True)
        self.assertEqual(called.call_args.kwargs["claude"], "c.exe")
        self.assertTrue(called.call_args.kwargs["flag_from_tick"])

    def test_status_names_dead_session_with_open_agents(self):
        self.seen_then_died()
        self.agent()
        line = "\n".join(lost_window.status_lines(os.environ, S=self.S, now=NOW))
        self.assertIn(f"claude -r {SID}", line)
        self.row(8244, SID, STAMP)
        self.assertEqual(lost_window.status_lines(os.environ, S=self.S, now=NOW), [])
        with mock.patch.object(lost_window, "status_lines", return_value=["lost: x"]):
            self.assertEqual(statuscmd.lost_text({}), "lost: x\n")


class _FakePlanner:
    """`no_main_window` 只用到 planner 的這幾個面；記下做過什麼。"""

    PLAN_PREFIX, DEFAULT_TASK_NAME, SENTINEL_IDLE_SECONDS = "plan_", "AutoSDD_SessionResume", 21600

    def __init__(self):
        self.removed, self.armed, self.logged, self.written = [], [], [], []

    def parse_relay(self, _text):
        return {"session_id": SID, "task_name": f"AutoSDD_Sentinel_{SID}", "plan_path": "p"}

    def _cleared_credentials(self):
        return {}

    def _write_relay_best_effort(self, _plan, state):
        self.written.append(dict(state))

    def _schtasks_remove(self, name):
        self.removed.append(name)
        return 0

    def sentinel_task_name(self, sid):
        return f"AutoSDD_Sentinel_{sid}"

    def resume_task_name(self, sid):
        return f"AutoSDD_SessionResume_{sid}"

    def resolve_transcript(self, _sid):
        return None

    def append_log(self, _log, event, **fields):
        self.logged.append((event, fields))

    def _arm_sentinel(self, args, transcript, plan):
        self.armed.append(str(transcript))
        return 0


class _NoMainBase(_Base):
    def setUp(self):
        super().setUp()
        self.planner = _FakePlanner()
        self.plan = self.tmp / f"plan_{SID}.md"
        self.plan.write_text("x", encoding="utf-8")
        self.args = SimpleNamespace(task_name=f"AutoSDD_Sentinel_{SID}")
        for patcher in (mock.patch.dict(os.environ, {
                "AUTOSDD_HANDBACK_DIR": str(self.tmp / "handback")}),
                        mock.patch("schedule_backend.select", return_value=SimpleNamespace(
                            list_jobs=lambda _p: [f"AutoSDD_Sentinel_{SID}",
                                                  f"AutoSDD_Sentinel_{OTHER}"]))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def closed(self, reason="prompt_input_exit"):
        facts.record_start(SID, BORN.timestamp())
        facts.record_end(SID, reason, (NOW - timedelta(minutes=9)).timestamp(), idle=1.0)

    def handback(self):
        return self.tmp / "handback" / f"{SID}_no_main_window.md"


class HumanClosedTest(_NoMainBase):
    def test_the_trace_dir_alone_decides_and_a_live_window_wins(self):
        """排程器起的行程可能看不到登記目錄：人關的判得出來；重開了（有活視窗）就不算。"""
        self.closed()
        self.S["sessions_dir"] = self.tmp / "missing"
        self.assertEqual(lost_window.human_closed(SID, S=self.S),
                         "closed_by_human:prompt_input_exit")
        self.S["sessions_dir"] = self.reg
        self.row(5, SID, STAMP)
        self.assertIsNone(lost_window.human_closed(SID, S=self.S))

    def test_stopped_by_command_is_a_human_close_but_a_bare_start_is_not(self):
        facts.record_start(SID, BORN.timestamp())
        self.assertIsNone(lost_window.human_closed(SID, S=self.S))
        self.closed("stopped_by_command")
        self.assertEqual(lost_window.human_closed(SID, S=self.S),
                         "closed_by_human:stopped_by_command")


class RetireTest(_NoMainBase):
    def retire(self):
        return no_main_window.retire_if_human_closed(
            self.planner, self.args, self.plan, self.log, S=self.S)

    def test_a_human_close_tears_down_this_sid_only_and_writes_one_handback(self):
        self.closed("clear")  # `/clear`：同一視窗換了 session，新 sid 的排程不得受影響
        self.assertEqual(self.retire(), 0)
        self.assertEqual(set(self.planner.removed), {f"AutoSDD_Sentinel_{SID}"})
        self.assertEqual(self.planner.written[-1]["state"], "disarmed")
        self.assertEqual([e for e, _ in self.planner.logged], [no_main_window.EV_CLOSED])
        first = self.handback().read_text(encoding="utf-8")
        self.handback().with_suffix(".ack").write_text("ok", encoding="utf-8")
        self.retire()
        self.assertEqual(self.handback().read_text(encoding="utf-8"), first)
        self.assertTrue(self.handback().with_suffix(".ack").exists(), "同一事件不得重新叫人")

    def test_the_new_sids_park_survives_a_clear_of_the_old_one(self):
        self.closed("resume")
        markers = {SID: {"status": "armed", "jobs": []}, OTHER: {"status": "armed", "jobs": []}}
        with mock.patch("lib.sessionctl.park.read_marker", side_effect=markers.get), \
                mock.patch("lib.sessionctl.park_cli.cancel_marker", return_value=0) as cancel:
            self.retire()
        self.assertEqual([c.args[0] for c in cancel.call_args_list], [SID])

    def test_not_closed_means_nothing_happens(self):
        self.assertIsNone(self.retire())
        self.assertEqual(self.planner.removed, [])


class HeldProbeTest(_NoMainBase):
    def hold(self, state=None):
        state = state or {"session_id": SID, "transcript": str(self.transcript),
                          "task_name": f"AutoSDD_Sentinel_{SID}"}
        return no_main_window.hold_probe_without_main(
            self.planner, self.args, state, self.plan, self.log, S=self.S)

    def test_the_door_open_lets_the_probe_run(self):
        with mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": "1"}):
            self.assertIsNone(self.hold())

    def test_window_alive_goes_back_to_patrol_without_probing(self):
        self.row(8244, SID, STAMP)
        self.assertEqual(self.hold(), 0)
        self.assertEqual(self.planner.armed, [str(self.transcript)])
        self.assertFalse(self.handback().exists())

    def test_window_gone_and_unrecoverable_retires_with_handback_and_one_notice(self):
        with mock.patch.object(park_announce, "announce") as said:
            self.assertEqual(self.hold(), 0)
        self.assertEqual(self.planner.armed, [])
        self.assertIn(f"AutoSDD_Sentinel_{SID}", self.planner.removed)
        self.assertIn("claude -r", self.handback().read_text(encoding="utf-8"))
        said.assert_called_once()

    def test_the_same_event_is_told_once_and_a_new_wall_is_told_again(self):
        """R-4.5.17-4：收場後同一支巡邏又被叫起，不得再通知；換一次撞線才是新事件。"""
        self.S.update(ensure=lambda *_a, **_k: self.tmp / "pkg.md", notify=lambda *_a: 0)
        state = {"session_id": SID, "transcript": str(self.transcript)}
        with mock.patch.object(side_effect_gate, "check", return_value=None), \
                mock.patch.object(park_announce, "_enqueue") as queued:
            for reset_at, told in (("r1", 1), ("r1", 1), ("r2", 2)):
                self.hold({**state, "reset_at": reset_at})
                self.assertEqual(queued.call_count, told, reset_at)

    def test_a_death_still_within_reach_keeps_patrolling(self):
        self.seen_then_died()
        self.S.update(quota=lambda: "WAIT_RESET", clock=lambda: NOW)
        self.assertEqual(self.hold(), 0)
        self.assertEqual(self.planner.armed, [str(self.transcript)])


class ResumeAndParkGateTest(_NoMainBase):
    def test_resume_refusal_order_door_then_human_then_live_window(self):
        with mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": ""}):
            self.assertIsNotNone(no_main_window.resume_refusal(SID, S=self.S))
        with mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": "1"}):
            self.assertIsNone(no_main_window.resume_refusal(SID, S=self.S))
            self.row(8244, SID, STAMP)
            self.assertIn("活視窗", no_main_window.resume_refusal(SID, S=self.S))
            self.live_stamps.clear()
            self.closed()
            self.assertIn("closed_by_human", no_main_window.resume_refusal(SID, S=self.S))

    def test_park_opens_only_with_a_living_main_window(self):
        self.assertEqual(no_main_window.park_refusal(SID, S=self.S),
                         ("failed", "main_window_gone"))
        self.row(8244, SID, STAMP)
        self.assertIsNone(no_main_window.park_refusal(SID, S=self.S))
        self.live_stamps.clear()
        self.closed()
        self.assertEqual(no_main_window.park_refusal(SID, S=self.S),
                         ("cancelled", "closed_by_human:prompt_input_exit"))


class UnmeasurableIsNotAbsentTest(_NoMainBase):
    """QA-1 P2-2：非 Windows 量不到不等於不在。事故形狀＝登記檔有活視窗、對話靜止 30 小時。"""

    def setUp(self):
        super().setUp()
        self.S.update(platform="darwin", pid_alive=lambda pid: pid == 8244,
                      clock=lambda: NOW)
        self.row(8244, SID, STAMP)
        self.write_transcript(self.assistant("end_turn", 1800), minutes_ago=1800)

    def hold(self):
        return no_main_window.hold_probe_without_main(
            self.planner, self.args,
            {"session_id": SID, "transcript": str(self.transcript)},
            self.plan, self.log, S=self.S)

    def events(self):
        return [event for event, _fields in self.planner.logged]

    def test_a_live_row_keeps_patrolling_and_says_nothing_about_absence(self):
        with mock.patch.object(park_announce, "announce") as said:
            self.assertEqual(self.hold(), 0)
        said.assert_not_called()
        self.assertEqual((self.events(), self.planner.armed),
                         ([no_main_window.EV_HELD], [str(self.transcript)]))
        self.assertFalse(self.handback().exists())
        self.assertIsNone(no_main_window.park_refusal(SID, S=self.S))

    def test_an_unreadable_registry_is_unmeasurable_not_gone(self):
        self.S["sessions_dir"] = self.tmp / "missing"
        with mock.patch.object(park_announce, "announce") as said:
            self.assertEqual(self.hold(), 0)
        said.assert_not_called()
        self.assertEqual(self.events(), [no_main_window.EV_UNKNOWN])
        self.assertFalse(self.handback().exists())
        self.assertTrue(
            lost_window.still_recoverable(SID, self.transcript, os.environ, NOW, self.S))
        self.assertEqual(no_main_window.park_refusal(SID, S=self.S),
                         ("failed", "main_window_unmeasurable"))
        with mock.patch.object(park_announce, "announce") as said:
            no_main_window.close_park_refused(SID, self.tmp / "pkg.md", {"fire_at": "x"}, "failed",
                                              "main_window_unmeasurable")
        self.assertIn("量不到", said.call_args.kwargs["title"])
        self.assertNotIn("視窗不在", said.call_args.kwargs["title"])

    def test_a_dead_pid_is_gone(self):
        self.S["pid_alive"] = lambda _p: False
        self.assertEqual(no_main_window.park_refusal(SID, S=self.S), ("failed", "main_window_gone"))
        self.assertFalse(
            lost_window.still_recoverable(SID, self.transcript, os.environ, NOW, self.S))

    def test_windows_pid_alive_without_a_creation_time_is_unmeasurable(self):
        self.S.update(platform="win32", created_of=lambda _p: None)
        self.assertEqual(no_main_window.window_state(SID, S=self.S), no_main_window.UNKNOWN)


class HumanCloseWiringTest(_NoMainBase):
    """QA-1 P2-1：拿掉任一處「人關的就不再掛排程／開窗／講可以關窗」的接線，這裡要紅。
    全部走真的呼叫路徑；排程器、開窗 runner 一律是替身。"""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {
            "CLAUDE_CONFIG_DIR": str(self.tmp / "cfg"),
            "AUTOSDD_QUOTA_CACHE_DIR": str(self.tmp / "quota"),
            "AUTOSDD_SESSION_SWITCH_MODE": "auto", "AUTOSDD_UNATTENDED": "",
            "AUTOSDD_SENTINEL_OFF": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def close_now(self):
        facts.record_start(SID, BORN.timestamp())
        facts.record_end(SID, "prompt_input_exit", datetime.now().timestamp(), idle=1.0)

    def patched(self, *targets):
        for target, name, kwargs in targets:
            patcher = mock.patch.object(target, name, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_both_spawn_sites_refuse_a_window_closed_after_the_park_check(self):
        """R2c／R2d：關窗發生在 park 檢查之後（競態）⇒ 兩個開窗站點自己各查一次。"""
        runner = mock.Mock(return_value=(1, "stub", None))
        self.patched((handoff.build, "default_runner", {"new": runner}),
                     (side_effect_gate, "check", {"return_value": None}),
                     (no_main_window, "park_refusal", {"return_value": None}),
                     (oldwin_park, "resume_gate",
                      {"return_value": {"act": "go", "reason": ""}}))
        self.close_now()
        pkg = self.tmp / "handoff" / f"{SID}_20261226T000000Z.md"
        pkg.parent.mkdir(exist_ok=True)
        pkg.write_text("x", encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            out = park_chain.run(SID, pkg, park.FIRE_RESUME, claude=None, env=os.environ,
                                 S={"platform": "win32", "preflight": lambda *_a, **_k: []},
                                 clock=lambda: NOW)
        self.assertEqual(out.kind, "failed")
        self.assertIn("不自動續跑：closed_by_human", err.getvalue())  # spawn_resume
        self.assertIn("不自動另開視窗：closed_by_human", err.getvalue())  # handoff.spawn
        self.assertEqual([c for c in runner.call_args_list if c.args[0][0] == "claude"], [])

    def tick_planner(self, body):
        self.planner.__dict__.update(
            escalation=quota_escalation, SENTINEL_TICK="s", RESUME_TICK="r",
            SENTINEL_INTERVAL_SECONDS=900, endurance_log_path=lambda _p: self.log,
            _sentinel_tick=body, _resume_tick=body,
            _register_and_record=lambda *a: (0, "x"))
        keep = mock.patch.dict(quota_escalation.__dict__)
        keep.start()
        self.addCleanup(keep.stop)
        return crashguard.planner_tick(
            "sentinel-tick", SimpleNamespace(plan=str(self.plan), task_name=self.args.task_name),
            self.planner)

    def test_the_tick_entry_retires_before_the_body_runs(self):
        """R2f（事故主路徑）。"""
        self.close_now()
        body = mock.Mock(return_value=0)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.tick_planner(body), 0)
        body.assert_not_called()
        self.assertIn(f"AutoSDD_Sentinel_{SID}", self.planner.removed)

    def test_drift_self_heal_does_not_rearm_a_closed_session(self):
        """R2e：tick 進行中才關窗，漂移自癒（第二條掛排程接縫）不得重掛。"""
        backend = mock.Mock(list_jobs=mock.Mock(return_value=[]),
                            arm=mock.Mock(return_value=(0, "cred")))
        state = {"session_id": SID, "task_name": f"AutoSDD_Sentinel_{SID}", "state": "patrolling",
                 "plan_path": str(self.plan)}

        def heal(_args, close):
            if close:
                self.close_now()
            quota_escalation._heal_armed_drift(state, NOW, 900.0, "s", self.log)
            return 0

        for close, armed in ((False, 1), (True, 0)):
            with self.subTest(close=close), \
                    mock.patch("schedule_backend.select", return_value=backend):
                backend.arm.reset_mock()
                self.assertEqual(self.tick_planner(lambda a, c=close: heal(a, c)), 0)
                self.assertEqual(backend.arm.call_count, armed)

    def relay(self, **patches):
        """`settle_window`／`_rearm_after_stop` 的 planner 面一律換成替身。"""
        seen = {name: mock.Mock(return_value=value) for name, value in (
            ("_arm_sentinel", 0), ("_schtasks_remove", 0), ("write_relay", None),
            ("append_log", None), ("_register_and_record", (1, "")))}
        seen.update(patches)
        self.patched(*[(session_resume_planner, k, {"new": v}) for k, v in seen.items()],
                     (session_resume_planner.escalation, "alert", {"return_value": {}}),
                     (relay_machine, "current_band", {"return_value": "free"}),
                     (relay_machine, "_record_outcome", {}),
                     (relay_machine, "resolve",
                      {"return_value": {"next_state": relay_machine.STATE_RELAY_NEXT,
                                        "relay_seq": 1}}),
                     (relay_machine, "_resume_after_reserve",
                      {"side_effect": lambda _s, _b, _n, out: (out, None)}))
        return seen

    def settle(self):
        state = {"session_id": SID, "task_name": "T", "transcript": str(self.transcript)}
        relay_machine.settle_window(SimpleNamespace(), state, self.plan, self.log, 0)
        return state

    def test_a_closed_window_stops_the_relay_without_a_next_tick(self):
        """R5b（根因三）。"""
        seen = self.relay()
        self.close_now()
        state = self.settle()
        self.assertEqual(state.get("state"), "disarmed")
        seen["_register_and_record"].assert_not_called()
        seen["_arm_sentinel"].assert_not_called()
        self.assertIn("relay_stopped_no_rearm",
                      [c.args[1] for c in seen["append_log"].call_args_list])

    def test_a_close_during_the_relay_registration_does_not_rearm_the_sentinel(self):
        """R5c（根因三）：收尾途中才關窗，排下一窗失敗後的重掛哨兵要自己再查。"""
        def register(*_a, **_k):
            self.close_now()
            return 1, ""

        seen = self.relay(_register_and_record=mock.Mock(side_effect=register))
        self.settle()
        seen["_register_and_record"].assert_called_once()
        seen["_arm_sentinel"].assert_not_called()

    def test_register_and_record_refuses_to_schedule_a_closed_session(self):
        """R5e：掛排程接縫。"""
        register = mock.Mock(return_value=(0, "cred"))
        backend = SimpleNamespace(list_jobs=lambda _p: [], credential_key="credential")
        patcher = mock.patch("schedule_backend.select", return_value=backend)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.patched((session_resume_planner, "register_endurance", {"new": register}))
        self.close_now()
        got = session_resume_planner._register_and_record(
            self.plan, {"session_id": SID, "task_name": f"AutoSDD_Sentinel_{SID}"}, NOW,
            session_resume_planner.RESUME_TICK)
        self.assertEqual(got, (0, relay_machine.DEFERRED_CREDENTIAL))
        register.assert_not_called()

    def test_every_weekly_stop_message_says_the_window_may_be_closed(self):
        """R8：週停的三種訊息都帶「可以放心關掉視窗」；五小時停的不帶。"""
        now = datetime.now().astimezone()
        for kind, weekly in (("seven_day", True), ("five_hour", False)):
            resets = (now + timedelta(days=3)).isoformat()
            state = quota_policy.QuotaState(
                (quota_policy.Axis(kind, 99.0, resets),), now.isoformat(), "test")
            decision = quota_policy.decide(state, now, quota_policy_env.load_policy({})[0])
            act = {"branch": quota_messages.QUOTA_BRANCH_NOTIFY, "plan": "P", "armed": False,
                   "now": now, "kind": kind, "sentinel_off": False, "posix": False}
            texts = (quota_messages.quota_prepare_message(decision, "P", now),
                     quota_messages.quota_halt_message(decision, act))
            for index, text in enumerate(texts):
                with self.subTest(kind=kind, message=index):
                    self.assertEqual("可以放心關掉視窗" in text, weekly)


class StopMeansStopTest(_NoMainBase):
    def test_the_marker_is_written_before_the_kill_and_the_scheduler_is_reread(self):
        order, left = [], [["AutoSDD_Sentinel_x"], []]
        proc = {"pid": 7, "ppid": 3, "created": 100.0, "name": "claude.exe",
                "cmd": f"claude -p -r {SID}"}
        with mock.patch.object(procstop, "_kill", side_effect=lambda *a: order.append("kill") or 0):
            rc = procstop.stop_window(
                SID, procs=[proc], anchors=[100.0], platform_name="win32",
                mark=lambda _s: order.append("mark"), pid_alive=lambda _p: False,
                disarm=lambda _s: order.append("disarm") or 0, jobs=lambda _s: left.pop(0),
                trace=lambda _r: None)
        self.assertEqual(rc, 0)
        self.assertEqual(order, ["mark", "kill", "disarm", "disarm"])

    def test_a_schedule_that_will_not_go_away_is_rc_nonzero(self):
        rc = procstop.stop_window(SID, procs=[], platform_name="win32", mark=lambda _s: None,
                                  disarm=lambda _s: 0, jobs=lambda _s: ["AutoSDD_Sentinel_x"])
        self.assertEqual(rc, 1)

    def test_the_default_marker_makes_the_close_human(self):
        procstop.stop_window(SID, procs=[], platform_name="win32", disarm=lambda _s: 0)
        self.assertEqual(lost_window.human_closed(SID, S=self.S),
                         "closed_by_human:stopped_by_command")


class AutoSpawnNeedsMainWindowTest(_NoMainBase):
    """QA-1b P2-B：自動來源（Stop 備援、park）開窗前原主視窗要活著；走真的 `handoff.spawn`，
    開窗 runner 是替身。"""

    def setUp(self):
        super().setUp()
        self.runner = mock.Mock(return_value=(1, "stub", None))
        self.said = mock.Mock()
        self.alerts = mock.Mock()
        for target, name, kwargs in (
                (side_effect_gate, "check", {"return_value": None}),
                (handoff, "_refusals", {"return_value": []}),
                (handoff, "_duplicate_refusals", {"return_value": []}),
                (handoff.build, "default_runner", {"new": self.runner}),
                (claude_session_registry, "sessions_dir", {"return_value": self.reg}),
                (procstop, "created_filetime", {"new": self.live_stamps.get}),
                (proc_identity, "pid_alive", {"new": lambda pid: pid in self.live_stamps}),
                (park_announce, "announce", {"new": self.said}),
                (switchexec, "_alert", {"new": self.alerts})):
            patcher = mock.patch.object(target, name, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {
            "AUTOSDD_SESSION_SWITCH_MODE": "auto", "AUTOSDD_UNATTENDED": "",
            "AUTOSDD_SENTINEL_OFF": ""})
        env.start()
        self.addCleanup(env.stop)
        self.pkg = self.tmp / "handoff" / f"{SID}_20261226T000000Z.md"
        self.pkg.parent.mkdir(exist_ok=True)
        self.pkg.write_text("x", encoding="utf-8")
        # 開窗只在 Windows：真的 `handoff.spawn` 注入平台，各平台都驗得到同一段邏輯
        self.win_spawn = functools.partial(handoff.spawn, platform_name="win32")

    def spawn(self, **kw):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            return handoff.spawn(self.pkg, platform_name="win32", repo=self.repo,
                                 projects_dir=self.proj, **kw)

    def test_stop_fallback_and_park_need_a_living_main_window(self):
        for origin in no_main_window.AUTO_ORIGINS:
            with self.subTest(origin=origin):
                self.assertEqual(self.spawn(origin=origin), no_main_window.RC_NO_MAIN_WINDOW)
        self.runner.assert_not_called()
        self.said.assert_called_once()  # park 路的通知歸呼叫端；這一次是 Stop 備援的
        self.assertIn("Stop 備援", self.said.call_args.kwargs["title"])

    def test_the_stop_worker_notifies_exactly_once_across_retries(self):
        for _ in range(2):
            with redirect_stderr(io.StringIO()), \
                    mock.patch.object(handoff, "spawn", self.win_spawn):
                self.assertEqual(handoff.cli(["--spawn", str(self.pkg), "--origin",
                                              "stop_fallback"]), no_main_window.RC_NO_MAIN_WINDOW)
        self.runner.assert_not_called()
        self.said.assert_called_once()
        self.alerts.assert_not_called()

    def test_a_broken_notice_still_refuses_without_crashing(self):
        self.said.side_effect = ModuleNotFoundError("context_budget_guard")
        self.assertEqual(self.spawn(origin="stop_fallback"), no_main_window.RC_NO_MAIN_WINDOW)
        self.runner.assert_not_called()

    def test_an_unmeasurable_window_is_refused_too(self):
        with mock.patch.object(claude_session_registry, "sessions_dir",
                               return_value=self.tmp / "missing"):
            self.assertEqual(self.spawn(origin="stop_fallback"), no_main_window.RC_NO_MAIN_WINDOW)
        self.assertIn("量不到", self.said.call_args.kwargs["title"])
        self.runner.assert_not_called()

    def test_a_living_window_a_manual_spawn_and_our_own_close_still_open(self):
        self.assertEqual(self.spawn(), 1)  # 真人手動：不看視窗
        self.assertEqual(self.spawn(origin="park", window_closed_by_us=True), 1)
        self.row(8244, SID, STAMP)
        self.assertEqual(self.spawn(origin="stop_fallback"), 1)  # rc 1＝替身 runner 回失敗
        self.assertEqual(self.runner.call_count, 3)
        self.said.assert_not_called()

    def test_every_notice_site_hands_the_claude_path_to_the_side_effect_gate(self):
        """通知站點沒拿到 `claude` 時，沙盒裡會以預設 `claude` 被隔離擋下、通知驗不到。"""
        transcript = self.transcript
        no_main_window.close_park_refused(SID, self.pkg, {"fire_at": "x"}, "failed",
                                          "main_window_gone", claude="sb-park")
        self.seen_then_died()
        self.agent()
        lost_window.on_patrol(SID, self.log,
                              env=dict(os.environ, AUTOSDD_SESSION_SWITCH_MODE="off"),
                              S=self.S, clock=lambda: NOW, claude="sb-lost")
        self.args.probe_command = "sb-hold"
        with redirect_stdout(io.StringIO()):
            no_main_window.hold_probe_without_main(
                self.planner, self.args,
                {"session_id": SID, "transcript": str(transcript), "reset_at": "r"},
                self.plan, self.log, S=dict(self.S, quota=lambda: "CONTINUE",
                                            clock=lambda: NOW + timedelta(days=1)))
        self.assertEqual([c.kwargs["claude"] for c in self.said.call_args_list],
                         ["sb-park", "sb-lost", "sb-hold"])

    def test_a_window_lost_between_the_park_check_and_the_spawn_ends_as_no_window(self):
        gone = ("failed", "main_window_gone")
        S = {"platform": "win32", "preflight": lambda *_a, **_k: [], "spawn": self.win_spawn,
             "resume": lambda *_a, **_k: 1}  # 第一路失敗；視窗在第二路（最後一路）開窗前不見
        with mock.patch.object(no_main_window, "park_refusal",
                               side_effect=[None, None, gone, gone]), \
                mock.patch.object(oldwin_park, "resume_gate",
                                  return_value={"act": "go", "reason": ""}):
            with redirect_stderr(io.StringIO()):
                out = park_chain.run(SID, self.pkg, park.FIRE_RESUME, claude=None, env=os.environ,
                                     S=S, clock=lambda: NOW)
        self.assertEqual((out.kind, out.reason, out.status), ("no_window", gone[1], gone[0]))
        self.runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
