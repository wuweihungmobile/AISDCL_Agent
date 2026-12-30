"""P4／REQ-WP-108 r5.1：無人行程讀不到額度的具名原因與過期恢復（AT-WP-102(e)～(h) 的行程內層）。

受測：`tools/lib/quota_meter.py`（`expiresAt` 預檢）、`tools/lib/quota_gate.py`（`slot-lost`）、
`tools/lib/quota_ruling.py`（判決行 `why=`）、`tools/lib/openitems/throttle.py`
（`parse_pace`／`read_pace`）、
`tools/lib/quota_token_refresh.py`（過期恢復＋8 小時閂鎖）、`tools/lib/selfimproving/sched.py`。
縫：憑證檔指到暫存、快取目錄圍到暫存、HTTP 取數與 `claude -p` 全為替身；不讀真額度、真權杖、真行程。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

import quota_gate  # noqa: E402
import quota_meter  # noqa: E402
import quota_policy  # noqa: E402
import quota_ruling as QR  # noqa: E402
import quota_token_refresh as QTR  # noqa: E402
import sentinel_lifecycle as SL  # noqa: E402

from lib.openitems import throttle  # noqa: E402
from lib.selfimproving import sched  # noqa: E402

_FENCES: list[dict] = []
T0 = 1_000_000_000.0  # 遠大於閂鎖秒數的假時鐘
_NOW =datetime(2026, 12, 6, 12, 0, tzinfo=timezone(timedelta(hours=8)))  # noqa: UP017


def setUpModule() -> None:
    _FENCES.append(SL.fence_enter())


def tearDownModule() -> None:
    SL.fence_exit(_FENCES.pop())


class _Sandbox(unittest.TestCase):
    """憑證檔與快取目錄都在暫存內；測試結束還原。"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cache_dir = self.tmp / "not-yet-created" / "cache"  # 刻意不建
        self.cred = self.tmp / ".credentials.json"
        patches = [mock.patch.object(quota_meter, "CREDENTIALS", self.cred),
                   mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_CACHE_DIR": str(self.cache_dir)})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def write_cred(self, expires_ms: object = "absent") -> bytes:
        oauth: dict = {"accessToken": "tok-" + "x" * 30}
        if expires_ms != "absent":
            oauth["expiresAt"] = expires_ms
        self.cred.write_text(json.dumps({"claudeAiOauth": oauth}), encoding="utf-8")
        return self.cred.read_bytes()


class TokenExpiredPrecheckTest(_Sandbox):
    """AT-WP-102(f)：憑證 `expiresAt` 已過 ⇒ `token-expired`，端點 0 次呼叫。"""

    def _calls(self, expires_ms: object) -> tuple[tuple, int]:
        self.write_cred(expires_ms)
        count = []
        with mock.patch.object(quota_meter, "fetch_usage",
                               lambda *a, **k: count.append(1) or (401, None, {})):
            return quota_meter.measure_detail(4, platform="win32"), len(count)

    def test_expired_token_never_reaches_the_endpoint(self) -> None:
        past = int((time.time() - 60) * 1000)
        self.assertEqual(self._calls(past), ((None, "token-expired"), 0))

    def test_a_live_or_unknown_expiry_still_hits_the_endpoint(self) -> None:
        future = int((time.time() + 3600) * 1000)
        for label, value in (("future", future), ("absent", "absent"),
                             ("garbage", "soon"), ("bool", True)):
            with self.subTest(label):
                self.assertEqual(self._calls(value), ((None, "http-401"), 1))

    def test_darwin_keychain_blob_is_vetted_by_the_same_rule(self) -> None:
        blob = json.dumps({"claudeAiOauth": {"accessToken": "t" * 30, "expiresAt": 1}})
        got = quota_meter.token_detail("darwin", lambda argv: (0, blob))
        self.assertEqual(got, ("", "token-expired"))

    def test_the_credentials_file_is_never_rewritten(self) -> None:
        before = self.write_cred(1)
        quota_meter.measure_detail(4, platform="win32")
        self.assertEqual(self.cred.read_bytes(), before)


class SlotLostTest(unittest.TestCase):
    """搶輸名額且等不到贏家讀數 ⇒ 具名 `slot-lost`；贏家自己失敗則沿用取數層字面。"""

    def _pace(self, won: bool) -> str:
        dead = quota_policy.QuotaState((), "none", "no-cache")
        with mock.patch.object(quota_gate, "read_quota", lambda _n: dead), \
                mock.patch.object(quota_gate, "claim_refresh_slot", lambda: won), \
                mock.patch.object(quota_gate, "settled_quota", lambda _w: dead), \
                mock.patch.object(quota_gate, "trace_measure_failure", lambda _r: None), \
                mock.patch.object(quota_meter, "measure_detail",
                                  lambda *_a, **_k: (None, "http-401")):
            quota_gate.pace_state(_NOW)
        return quota_gate.MEASURE_NOTE["reason"]

    def test_lost_slot_is_named_and_a_won_slot_keeps_the_meter_reason(self) -> None:
        self.assertEqual(self._pace(False), "slot-lost")
        self.assertEqual(self._pace(True), "http-401")


class VerdictLineWhyTest(unittest.TestCase):
    """判決行只在 `deg=unmeasured` 時帶 `why=`；量得到時絕不出現。"""

    def _ruling(self, usable: bool, detail: str) -> QR.Ruling:
        axes = (quota_policy.Axis("session", 10.0, (_NOW + timedelta(hours=2)).isoformat()),
                ) if usable else ()
        state = quota_policy.QuotaState(axes, _NOW.isoformat(), "endpoint")
        decision = SimpleNamespace(cap=2, band="free")
        policy = quota_policy.load_policy({})[0]
        return QR.ruling(state, decision, model=None, policy=policy, now=_NOW, detail=detail)

    def test_degraded_line_carries_why_and_parse_reads_it_back(self) -> None:
        text = self._ruling(False, "token-expired").line()
        self.assertIn("deg=unmeasured why=token-expired", text)
        self.assertEqual(QR.parse(text)["why"], "token-expired")

    def test_a_measured_ruling_never_prints_why(self) -> None:
        self.assertNotIn("why=", self._ruling(True, "token-expired").line())

    def test_no_detail_keeps_the_old_line(self) -> None:
        text = self._ruling(False, "").line()
        self.assertIn("deg=unmeasured", text)
        self.assertNotIn("why=", text)

    def test_json_form_exposes_why_only_when_degraded(self) -> None:
        self.assertEqual(QR.as_json(self._ruling(False, "http-401"))["why"], "http-401")
        self.assertNotIn("why", QR.as_json(self._ruling(True, "http-401")))


_PACE_DEGRADED = ("QUOTA_VERDICT=CONTINUE acct=none win=none wk=none cap=1 measured_at=none "
                  "expires_at=2026-12-06T12:03:00+08:00 vid=ab12cd34 mdl=none "
                  "deg=unmeasured why={why}\n  量不到額度讀數\n")


class ParsePaceDetailTest(unittest.TestCase):
    """AT-WP-102(a)(b)(c)(h)：`Pace.reason` 一律具名；舊 `pace_unreadable` 字面退役。"""

    def test_why_from_the_verdict_line_becomes_the_pace_reason(self) -> None:
        for why in ("http-401", "http-429-unmeasured", "no-credentials", "token-expired",
                    "slot-lost"):
            with self.subTest(why):
                pace = throttle.parse_pace(_PACE_DEGRADED.format(why=why), _NOW)
                self.assertEqual((pace.ok, pace.deferral()), (False, why))

    def test_missing_axes_without_why_is_pace_unparsed(self) -> None:
        pace = throttle.parse_pace("亂碼", _NOW)
        self.assertEqual((pace.ok, pace.deferral()), (False, "pace-unparsed"))
        self.assertNotEqual(pace.deferral(), "pace_unreadable")

    def _read(self, **kw) -> throttle.Pace:
        with mock.patch.object(throttle.subprocess, "run", **kw):
            return throttle.read_pace(_NOW)

    def test_child_failures_are_named_pace_rc_and_pace_failed(self) -> None:
        bad_rc = subprocess.CompletedProcess([], 3, stdout="", stderr="")
        self.assertEqual(self._read(return_value=bad_rc).deferral(), "pace-rc")
        self.assertEqual(self._read(side_effect=subprocess.TimeoutExpired("x", 1)).deferral(),
                         "pace-failed")
        self.assertEqual(self._read(side_effect=OSError("boom")).deferral(), "pace-failed")

    def test_the_child_is_told_to_recover_an_expired_token(self) -> None:
        seen: dict = {}

        def fake(argv, **kw):
            seen.update(kw["env"])
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        self._read(side_effect=fake)
        self.assertEqual(seen.get(QTR.WANT_ENV), "1")


class RetryHintTest(_Sandbox):
    """AT-WP-102(g)：429 重排時刻 ≥ 伺服器自報的恢復時刻。"""

    def _hint(self, when: datetime) -> None:
        self.cache_dir.mkdir(parents=True)
        (self.cache_dir / quota_meter.RETRY_HINT_NAME).write_text(
            json.dumps({"retry_after": when.isoformat()}), encoding="utf-8")

    def test_429_pace_carries_the_server_resume_time(self) -> None:
        resume = _NOW + timedelta(minutes=47)
        self._hint(resume)
        out = subprocess.CompletedProcess([], 0, stdout=_PACE_DEGRADED.format(
            why="http-429-unmeasured"), stderr="")
        with mock.patch.object(throttle.subprocess, "run", return_value=out):
            pace = throttle.read_pace(_NOW)
        self.assertEqual((pace.deferral(), pace.retry_at), ("http-429-unmeasured", resume))

    def test_other_reasons_never_read_the_hint(self) -> None:
        self._hint(_NOW + timedelta(minutes=47))
        out = subprocess.CompletedProcess([], 0, stdout=_PACE_DEGRADED.format(why="http-401"),
                                          stderr="")
        with mock.patch.object(throttle.subprocess, "run", return_value=out):
            self.assertIsNone(throttle.read_pace(_NOW).retry_at)

    def test_unreadable_hint_is_none_not_a_guess(self) -> None:
        self.assertIsNone(throttle.rate_limit_resume_at())


class QuotaVerdictWhyTest(unittest.TestCase):
    """SI `sched.quota_verdict` 帶出具名原因；量得到的判決形狀不變。"""

    def test_unmeasured_ruling_forwards_why(self) -> None:
        ruling = {"action": "CONTINUE", "deg": "unmeasured", "band": "unmeasured",
                  "why": "token-expired"}
        self.assertEqual(sched.quota_verdict(ruling),
                         {"skip": True, "degrade": False, "why": "token-expired"})

    def test_measured_ruling_shape_is_unchanged(self) -> None:
        self.assertEqual(sched.quota_verdict({"action": "CONTINUE", "band": "free"}),
                         {"skip": False, "degrade": False})


class TokenRefreshTest(_Sandbox):
    """C1 恢復：過期＋明示需要額度＋閂鎖放行才叫一次最小 `claude -p`；絕不碰憑證檔。"""

    def setUp(self) -> None:
        super().setUp()
        opened = mock.patch.dict(os.environ, {"AUTOSDD_HEADLESS_AUTOSTART": "1"})
        opened.start()
        self.addCleanup(opened.stop)

    def test_without_a_main_agent_it_never_starts_claude_nor_takes_the_latch(self) -> None:
        ran: list = []
        with mock.patch.dict(os.environ):
            os.environ.pop("AUTOSDD_HEADLESS_AUTOSTART")  # 出廠狀態（PRD §4.5.17）
            self.assertFalse(self._refresh(T0, ran))
        self.assertEqual(ran, [])
        self.assertFalse((self.cache_dir / QTR.LATCH_NAME).exists(),
                         "被門擋下不得消耗八小時一次的機會")

    def _refresh(self, now: float, ran: list, rc: int = 0, exe: str | None = "claude") -> bool:
        return QTR.refresh_once(now=now, which=lambda _n: exe,
                                run=lambda argv, prompt: ran.append((argv, prompt)) or rc)

    def test_leaseless_sandbox_never_starts_claude_nor_takes_the_latch(self) -> None:
        """REQ-SE-07／08：cwd 是沒有租約的驗證沙盒 ⇒ 不起 `claude`、不消耗閂鎖。"""
        home = self.cache_dir / "AutoSDD_RealVerify_sbx_token"
        home.mkdir(parents=True)
        ran: list = []
        with mock.patch.object(QTR.Path, "cwd", return_value=home), \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.cache_dir)}), \
                mock.patch("sys.stderr"):
            self.assertFalse(self._refresh(T0, ran))
        self.assertEqual(ran, [])
        self.assertFalse((self.cache_dir / QTR.LATCH_NAME).exists())

    def test_runs_the_cheapest_haiku_print_call_and_not_with_bare(self) -> None:
        ran: list = []
        self.assertTrue(self._refresh(T0, ran))
        argv, prompt = ran[0]
        self.assertEqual((argv[0], prompt), ("claude", "ok"))
        self.assertIn("haiku", argv)
        self.assertIn("-p", argv)
        self.assertNotIn("--bare", argv)  # bare 不讀 OAuth ⇒ 刷新不了

    def test_latch_allows_one_attempt_per_eight_hours_even_after_failure(self) -> None:
        ran: list = []
        self.assertFalse(self._refresh(T0, ran, rc=1))
        self.assertFalse(self._refresh(T0 + 8 * 3600 - 1, ran))
        self.assertEqual(len(ran), 1, "失敗也落閂鎖，不得重試")
        self.assertTrue(self._refresh(T0 + 8 * 3600, ran))
        self.assertEqual(len(ran), 2)

    def test_missing_claude_binary_is_false_not_an_exception(self) -> None:
        self.assertFalse(self._refresh(T0, [], exe=None))

    def test_latch_lives_next_to_the_quota_cache_not_in_the_real_home(self) -> None:
        self._refresh(T0, [])
        self.assertTrue((self.cache_dir / QTR.LATCH_NAME).is_file())

    def test_refresh_never_touches_the_credentials_file(self) -> None:
        before = self.write_cred(1)
        self._refresh(T0, [])
        self.assertEqual(self.cred.read_bytes(), before)

    def _measure(self, first: tuple, env: dict, refreshed: bool = True):
        calls, refreshes = [], []
        script = iter([first, (None, "http-401")])

        def measure():
            calls.append(1)
            return next(script)

        got = QTR.measure_with_refresh(measure, env=env,
                                       refresh=lambda: refreshes.append(1) or refreshed)
        return got, len(calls), len(refreshes)

    def test_expired_and_wanted_refreshes_once_then_measures_again(self) -> None:
        got, calls, refreshes = self._measure((None, "token-expired"), {QTR.WANT_ENV: "1"})
        self.assertEqual((got, calls, refreshes), ((None, "http-401"), 2, 1))

    def test_unwanted_or_other_reasons_never_refresh(self) -> None:
        for first, env in (((None, "token-expired"), {}), ((None, "http-401"), {QTR.WANT_ENV: "1"}),
                           (({"axes": []}, "ok"), {QTR.WANT_ENV: "1"})):
            with self.subTest(first=first[1], env=env):
                self.assertEqual(self._measure(first, env)[1:], (1, 0))

    def test_failed_refresh_stays_unmeasured_and_does_not_extrapolate(self) -> None:
        got, calls, _ = self._measure((None, "token-expired"), {QTR.WANT_ENV: "1"},
                                      refreshed=False)
        self.assertEqual((got, calls), ((None, "token-expired"), 1))

    def test_the_si_runner_uses_the_same_flag_literal(self) -> None:
        text = (_REPO_ROOT / "tools/lib/selfimproving/runner.py").read_text(encoding="utf-8")
        self.assertIn(f'"{QTR.WANT_ENV}": "1"', text)


class SchedulerCarrierTest(unittest.TestCase):
    """OI-20261129-001：排程載具取決於 repo（`.venv`），不取決於誰登記。"""

    def test_repo_venv_pythonw_wins_over_the_registrants_interpreter(self) -> None:
        import win_spawn  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp) / ".venv" / "Scripts"
            venv.mkdir(parents=True)
            (venv / "pythonw.exe").write_bytes(b"")
            fake = str(Path(tmp) / "tools" / "lib" / "win_spawn.py")
            with mock.patch.object(win_spawn, "__file__", fake), \
                    mock.patch.object(win_spawn, "quiet_python", lambda: "PYENV-pythonw"):
                got = win_spawn.repo_quiet_python()
            want = str((venv / "pythonw.exe").resolve()) if os.name == "nt" else "PYENV-pythonw"
            self.assertEqual(got, want)

    def test_without_a_repo_venv_it_falls_back_to_quiet_python(self) -> None:
        import win_spawn  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            fake = str(Path(tmp) / "tools" / "lib" / "win_spawn.py")
            with mock.patch.object(win_spawn, "__file__", fake), \
                    mock.patch.object(win_spawn, "quiet_python", lambda: "FALLBACK"):
                self.assertEqual(win_spawn.repo_quiet_python(), "FALLBACK")

    def test_openitems_registration_uses_that_carrier(self) -> None:
        from lib.openitems import drive  # noqa: PLC0415

        with mock.patch.object(drive.win_spawn, "repo_quiet_python", lambda: "REPO-CARRIER"):
            argv = drive.action_argv(Path("."), "OI-20261206-001", "task")
        self.assertEqual(argv[0], "REPO-CARRIER")
        text = (_REPO_ROOT / "tools/lib/openitems/schedcache.py").read_text(encoding="utf-8")
        self.assertIn("win_spawn.repo_quiet_python()", text)


if __name__ == "__main__":
    unittest.main()
