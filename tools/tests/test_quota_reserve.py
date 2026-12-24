"""週額度保留段與安靜窗口重驅（TCS-QuotaWall REQ-QW-90～95）。

WHY：2026-12-15 重置後 2.65 天週額度就燒到 99%，乾等 4.35 天，期間掌舵者想服務、main CI 要修都沒額度
（簡報 F4）。保留段讓自主工作提早停、把剩下的留給這兩件事；本檔釘住「判決只有一個家」與每個自主
消費端的行為。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

import quota_policy  # noqa: E402
import quota_policy_env  # noqa: E402
import quota_reserve  # noqa: E402
import quota_ruling as QR  # noqa: E402

from lib.openitems import driver_run, throttle  # noqa: E402
from lib.openitems.drive import case_info  # noqa: E402
from lib.selfimproving import sched as si_sched  # noqa: E402
from lib.sessionctl import idlework, park, park_reset, parkprobe  # noqa: E402
from lib.wastecensus import weekly_spend  # noqa: E402

TPE = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=TPE)
WEEK_RESET = datetime(2026, 12, 22, 19, 0, tzinfo=TPE)  # 距 NOW 5.375 天
POLICY = quota_policy.load_policy({"AUTOSDD_QUOTA_HALT_PCT": "100"})[0]
CFG = (quota_reserve.PER_DAY_DEFAULT, quota_reserve.MAX_DEFAULT)


def _state(week_pct, *, reset=WEEK_RESET, short_pct=10.0, now=NOW):
    axes = [quota_policy.Axis("five_hour", short_pct,
                              (now + timedelta(hours=3)).isoformat()),
            quota_policy.Axis("seven_day", week_pct, None if reset is None else reset.isoformat())]
    return quota_policy.QuotaState(tuple(axes), now.isoformat(), "cache", "ok", "acct1234567890")


def _rule(week_pct, *, now=NOW, cfg=CFG, **kw):
    state = kw.pop("state", None) or _state(week_pct, now=now)
    return QR.ruling(state, SimpleNamespace(cap=4, band="converge"), model="sonnet",
                     policy=POLICY, now=now, reserve_cfg=cfg, **kw)


class ReserveShapeTest(unittest.TestCase):
    def test_reserve_shrinks_linearly_to_zero_so_reset_can_reach_100(self):
        """REQ-QW-90：min(12, 2×剩餘天)；遠端封頂、近重置歸零（不平均攤平）。"""
        far = quota_reserve.evaluate(95, WEEK_RESET, WEEK_RESET - timedelta(days=7), 100, 2, 12)
        self.assertEqual(far.pp, 12)
        mid = quota_reserve.evaluate(95, WEEK_RESET, WEEK_RESET - timedelta(days=3), 100, 2, 12)
        self.assertEqual(mid.pp, 6)
        near = WEEK_RESET - timedelta(hours=1)
        self.assertIsNone(quota_reserve.evaluate(99, WEEK_RESET, near, 100, 2, 12))

    def test_release_time_has_hysteresis_and_stays_before_reset(self):
        held = quota_reserve.evaluate(90, WEEK_RESET, NOW, 100, 2, 12)
        self.assertEqual(held.until, WEEK_RESET - timedelta(days=(100 - 90 - 3) / 2))
        almost = quota_reserve.evaluate(98, WEEK_RESET, NOW, 100, 2, 12)
        self.assertEqual(almost.until, WEEK_RESET)

    def test_disabled_or_halted_is_no_reserve(self):
        self.assertIsNone(quota_reserve.evaluate(99, WEEK_RESET, NOW, 100, 0, 12))
        self.assertIsNone(quota_reserve.evaluate(100, WEEK_RESET, NOW, 100, 2, 12))

    def test_config_bad_values_fall_back_and_keys_declared(self):
        self.assertEqual(quota_reserve.config({}), (2.0, 12.0))
        self.assertEqual(quota_reserve.config({quota_reserve.PER_DAY_KEY: "abc",
                                               quota_reserve.MAX_KEY: "99"}), (2.0, 12.0))
        names = {s.name for s in quota_policy_env.ENV_SPEC}
        self.assertTrue({quota_reserve.PER_DAY_KEY, quota_reserve.MAX_KEY} <= names)


class RulingTest(unittest.TestCase):
    def test_reserve_keeps_action_continue_and_names_release_time(self):
        """REQ-QW-91：動作仍 CONTINUE（真人照常），只多一個欄位。"""
        r = _rule(92)
        self.assertEqual((r.action, r.cap), (QR.CONTINUE, 4))
        self.assertTrue(r.reserve_until)
        fields = QR.parse(QR.line(r))
        self.assertEqual(fields["rsv_until"], r.reserve_until)
        self.assertEqual(QR.as_json(r)["reserve_until"], r.reserve_until)
        self.assertIn("週保留段", r.reason)

    def test_below_line_or_unconfigured_has_no_field_and_same_vid(self):
        r = _rule(80)
        self.assertFalse(r.reserve_until)
        self.assertNotIn("rsv", QR.head(r))
        self.assertEqual(r.vid, _rule(80, cfg=None).vid)

    def test_weekly_reset_unmeasured_keeps_current_behaviour_and_says_so(self):
        r = _rule(99, state=_state(99, reset=None))
        self.assertEqual((r.action, r.reserve_until), (QR.CONTINUE, ""))
        self.assertIn("週保留段未啟用", r.reason)

    def test_halt_and_short_window_rows_still_win(self):
        self.assertEqual(_rule(100).action, QR.HALT_WEEKLY)
        r = _rule(92, state=_state(92, short_pct=96))
        self.assertIn(r.action, (QR.PARK, QR.WAIT_RESET))
        self.assertFalse(r.reserve_until)


class ConsumerTest(unittest.TestCase):
    def test_idle_push_only_keeps_ci_red_items(self):
        """REQ-QW-92：保留段裡「做下一件」只剩 CI 真紅。"""
        with tempfile.TemporaryDirectory(prefix="quota_reserve_idle_") as tmp, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp}):
            plain = [{"id": "OI-1", "title": "x"}]
            ci = [*plain, {"id": "OI-2", "title": "ci", "ci": {"sha": "a", "ci_state": "red"}}]
            pending = [*plain, {"id": "OI-3", "title": "ci", "ci": {"ci_state": "pending"}}]
            kw = dict(env={}, now=NOW)
            self.assertEqual(idlework.judge("s", None, plain, _rule(92), **kw).why_not, "reserve")
            got = idlework.judge("s", None, ci, _rule(92), **kw)
            self.assertEqual([i["id"] for i in got.top], ["OI-2"])
            self.assertEqual(idlework.judge("s", None, pending, _rule(92), **kw).why_not,
                             "reserve", "pending 的 CI 項不是 main 真紅")
            self.assertEqual(idlework.judge("s", None, plain, _rule(50), **kw).kind, "work")

    def test_parked_session_is_not_fired_early_in_reserve(self):
        marker = {parkprobe.MK_PARKED_PCT: 80.0}
        r = _rule(92)
        out = parkprobe.evaluate(marker, _state(92), r, NOW)
        self.assertFalse(out["recovered"])

    def test_selfimproving_patrol_skips_in_reserve(self):
        self.assertTrue(si_sched.quota_verdict(QR.as_json(_rule(92)))["skip"])
        self.assertFalse(si_sched.quota_verdict(QR.as_json(_rule(50)))["skip"])

    def test_driver_pace_defers_spending_cases_until_release(self):
        r = _rule(92)
        text = QR.line(r) + "\nkind=five_hour 10.0% 剩 200 分鐘 band=free\n" \
            "kind=seven_day 92.0% 剩 7740 分鐘 band=notice\n現在可派 3 個\n"
        pace = throttle.parse_pace(text, NOW)
        self.assertEqual(pace.deferral(), "weekly-reserve")
        at = driver_run._after_reset(NOW, pace, 30)  # noqa: SLF001
        self.assertEqual(at, datetime.fromisoformat(r.reserve_until) + timedelta(minutes=1))


class RelayResumesAfterReserveTest(unittest.TestCase):
    def test_reserve_stop_reschedules_the_relay_at_release_time(self):
        """REQ-QW-92：接力因保留段停 ⇒ 排在解除時刻接回；本來就會停的不硬接。"""
        import relay_machine as relay

        now = datetime.now().astimezone()
        until = now + timedelta(days=2)
        ruling = SimpleNamespace(action="CONTINUE", reserve_until=until.isoformat(),
                                 degraded=False)
        planner = SimpleNamespace(
            ruling_io=SimpleNamespace(gather=lambda now: SimpleNamespace(ruling=ruling)))
        stop = {"next_state": "relay_stop_quota"}
        for later, expected in ((relay.STATE_RELAY_NEXT, until), ("relay_stop_done", None)):
            with mock.patch.object(relay, "_planner", return_value=planner), \
                    mock.patch.object(relay, "resolve", return_value={"next_state": later}):
                outcome, at = relay._resume_after_reserve({}, "WEEKLY_RESERVE", now, stop)
            self.assertEqual(at, expected)
            self.assertEqual(outcome["next_state"], later if expected else "relay_stop_quota")
        self.assertEqual(relay._resume_after_reserve({}, "PARK", now, stop), (stop, None))


    def test_settle_window_schedules_the_relay_at_the_release_time(self):
        """WHY（複審 F5 n12）：算出解除時刻而接線沒用它 ⇒ 立刻接下一窗，又被保留段擋掉。"""
        import relay_machine as relay

        until = datetime.now().astimezone() + timedelta(days=2)
        ruling = SimpleNamespace(action="CONTINUE", reserve_until=until.isoformat())
        planner = mock.MagicMock(RESET_SKEW_SECONDS=60)
        planner.ruling_io.gather.return_value = SimpleNamespace(ruling=ruling)
        planner._cleared_credentials.return_value = {}
        planner._register_and_record.return_value = (0, "ok")
        verdicts = {"WEEKLY_RESERVE": "relay_stop_quota", "CONTINUE": relay.STATE_RELAY_NEXT}
        with mock.patch.object(relay, "_planner", return_value=planner), \
                mock.patch.object(relay, "current_band", return_value="WEEKLY_RESERVE"), \
                mock.patch.object(relay, "_record_outcome"), \
                mock.patch.object(relay, "resolve",
                                  side_effect=lambda s, b, **kw: {"next_state": verdicts[b]}):
            rc = relay.settle_window(SimpleNamespace(task_name="T"), {"relay_seq": 1},
                                     Path("plan.md"), Path("log.jsonl"), 0)
        self.assertEqual((rc, planner._register_and_record.call_args.args[2]), (0, until))


class ParkTest(unittest.TestCase):
    SID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="quota_reserve_park_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {"AUTOSDD_TRACE_DIR": tmp.name, "AUTOSDD_QUOTA_HALT_PCT": "100"}  # 蓋過本機 .env
        patch = mock.patch.dict(os.environ, {**env, quota_reserve.MAX_KEY: "12"})
        patch.start()
        self.addCleanup(patch.stop)

    def _transcript(self, prompt_at: datetime | None) -> str:
        self.n = getattr(self, "n", 0) + 1
        path = self.tmp / f"t{self.n}.jsonl"
        rows = [] if prompt_at is None else [{
            "type": "user", "origin": {"kind": "human"}, "timestamp": prompt_at.isoformat(),
            "message": {"role": "user", "content": "請幫我看一下"}}]
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8")
        return str(path)

    def _stop(self, week_pct, prompt_at=None, items=()) -> str:
        payload = {"session_id": self.SID, "transcript_path": self._transcript(prompt_at)}
        return park.stop_verdict(
            payload, {"AUTOSDD_QUOTA_HALT_PCT": "100"}, now=NOW,
            read_quota=lambda _n: _state(week_pct), carrier_fn=lambda: True,
            spawned_fn=lambda _s, _e: False, backlog_fn=lambda: list(items))

    def test_stop_in_reserve_pushes_park_at_release(self):
        """REQ-QW-93：保留段 Stop 推 park --at 解除時刻。"""
        out = self._stop(92)
        self.assertIn("週保留段", out)
        self.assertIn("--at ", out)
        self.assertEqual(self._stop(50), "")

    def test_typing_human_or_ci_red_is_never_pushed_to_park(self):
        self.assertEqual(self._stop(92, prompt_at=NOW - timedelta(minutes=2)), "")
        self.assertNotEqual(self._stop(92, prompt_at=NOW - timedelta(hours=2)), "")
        self.assertEqual(self._stop(92, items=[{"id": "OI-2", "ci": {"ci_state": "red"}}]), "")

    def test_park_accepts_reserve_and_uses_release_time(self):
        r = _rule(92)
        snap = SimpleNamespace(ruling=r, state=_state(92))
        opts = SimpleNamespace(next_est=None, at=None)
        with mock.patch.object(park_reset, "ruling_for", return_value=snap):
            reset, _axis, _skew, rc = park_reset.resolve(opts, self.SID, {}, NOW)
        self.assertEqual((rc, reset), (0, datetime.fromisoformat(r.reserve_until)))


class QuietWindowRequeueTest(unittest.TestCase):
    """REQ-QW-95：週停工期沒有 session、沒有 kick——讓路用盡的升級項靠排程觸發順手重驅。"""

    def _deps(self, interactive: bool):
        return driver_run.Deps(backend=object(), interactive=lambda _r, _n: interactive)

    def test_quiet_requeues_and_redrives_busy_does_not(self):
        with mock.patch.object(driver_run.requeue, "requeue_all", return_value=["OI-9"]) as rq, \
                mock.patch.object(driver_run, "_redrive") as redrive:
            params = {"followup_grace_minutes": 15}
            got = driver_run.requeue_exhausted(Path("."), params, self._deps(False), NOW)
            self.assertEqual(got, ["OI-9"])
            redrive.assert_called_once()
            busy = driver_run.requeue_exhausted(Path("."), params, self._deps(True), NOW)
            self.assertEqual((busy, rq.call_count), ([], 1))


class WeeklySpendReportTest(unittest.TestCase):
    """REQ-QW-96：週用量去向（角色占比、主控重讀、用完與保留段時刻）。"""

    def test_report_splits_roles_and_forecasts_reserve(self):
        with tempfile.TemporaryDirectory(prefix="quota_reserve_spend_") as tmp:
            base = Path(tmp)
            burn = base / "quota_burn.jsonl"
            burn.write_text(json.dumps({
                "ts": NOW.isoformat(), "pct": {"weekly_all": 60.0},
                "resets_at": {"weekly_all": WEEK_RESET.isoformat()}}) + "\n", encoding="utf-8")
            usage = {"input_tokens": 0, "output_tokens": 1000, "cache_read_input_tokens": 100000}
            record = {"timestamp": (NOW - timedelta(hours=1)).isoformat(), "requestId": "r1",
                      "message": {"id": "m1", "model": "claude-opus-5-6", "usage": usage}}
            (base / "a.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
            spent, reread, unknown = weekly_spend.spend_rows(base, NOW - timedelta(days=2), NOW)
            self.assertEqual(list(spent), [("主控", "claude-opus-5-6")])
            self.assertAlmostEqual(reread, 4.0 * 0.05 * 100000 / 1e6)
            self.assertEqual(unknown, 0)
            self.assertEqual(weekly_spend.week_position(burn, NOW), (60.0, WEEK_RESET))
            held, empty = weekly_spend.forecast(60.0, WEEK_RESET, NOW, 1.0, 100.0, CFG)
            self.assertLess(held, empty)


class CaseDeclarationTest(unittest.TestCase):
    def test_long_cases_declare_their_spend_and_quiet_needs(self):
        """REQ-QW-94：零 token 案例不受週額度延後；長案不為互動讓路。"""
        zero = ["RV-SK1", "RV-OB4", "RV-OB5", "RV-PX02", "RV-PX03", "RV-PX06", "RV-PX16"]
        for cid in zero:
            self.assertEqual((case_info(cid).spends_claude_tokens,
                              case_info(cid).needs_quiet_window), (False, False), cid)
        for cid in ("RV-SK2", "RV-KW9", "RV-W6", "RV-PX26", "RV-PX27"):
            self.assertEqual((case_info(cid).spends_claude_tokens,
                              case_info(cid).needs_quiet_window), (True, False), cid)
        self.assertFalse(case_info("RV-WP35").spends_claude_tokens)


if __name__ == "__main__":
    unittest.main()
