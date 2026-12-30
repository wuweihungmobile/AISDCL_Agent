"""tools/lib/sessionctl/keepwarm_run.py（含 keepwarm_wake／keepwarm_ledger／watch_wake）：R218
QuotaWall Q2 主載具
（TCS-QuotaWall REQ-QW-20～29、65、66；AT-QW-21、23～28、35、63、65、75、78～81；
 MU-QW-29、47～51）。

縫：假時鐘、隨時鐘變化的短窗讀數（`_Quota`）、`refresh` 補量縫、tmp 逐字稿／痕跡／交接包目錄；
不開任何測試用環境變數、不 monkeypatch 被測判準。`work_mark` 的「監督」文法只認
`control.is_supervision_call`（單一家），這裡不另寫指令正則。
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import types
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

import quota_policy  # noqa: E402

from lib.sessionctl import (  # noqa: E402
    forward,
    handoff,
    holder,
    keepwarm,
    keepwarm_ledger,
    keepwarm_run,
    oldwin_park,
    park,
    park_announce,
    park_chain,
    park_cli,
    park_fire,
    park_yield,
    quotawall_plan,
    quotawall_schema,
    seal,
    switch,
    watch,
)

SID = "7d2e3f40-9b52-4d2e-8e1f-4b63d2e9f022"
T0 = datetime(2026, 11, 22, 12, 0, 0, tzinfo=UTC).timestamp()
MIN = 60.0
SKEW = 120.0  # quota_messages.HALT_RESET_SKEW_SECONDS（s＝2 分）


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat()


def _asst(epoch: float, ctx: int = 300_000, tools=()) -> dict:
    usage = {"input_tokens": 1, "cache_read_input_tokens": ctx - 1,
             "cache_creation_input_tokens": 0, "output_tokens": 7}
    blocks = [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}
              for i, (n, inp) in enumerate(tools)]
    return {"type": "assistant", "timestamp": _iso(epoch),
            "message": {"id": f"m{epoch}", "usage": usage, "content": blocks}}


def _ps(command: str) -> tuple[str, dict]:
    return "PowerShell", {"command": command}


def _no_refresh(_now):
    raise RuntimeError("測試：補量端點不可用")


def setUpModule() -> None:
    """本檔驗的是 park 到點之後的邏輯，前提是原主視窗還活著（NMA P4，OI-20261229-003；
    「視窗不在就不開」另有專測，住 test_sessionctl_lost_window.py）。"""
    from unittest import mock as _mock

    alive = _mock.patch("lib.sessionctl.no_main_window.window_alive", return_value=True)
    alive.start()
    unittest.addModuleCleanup(alive.stop)

class _Clock:
    def __init__(self, start: float, on_sleep=None) -> None:
        self.t, self.on_sleep, self.sleeps = start, on_sleep, 0

    def now(self) -> float:
        return self.t

    def sleep(self, sec: float) -> None:
        self.sleeps += 1
        if self.sleeps > 20_000:
            raise AssertionError("keepwarm 迴圈未終止（假時鐘已睡 20,000 輪）")
        if self.on_sleep:
            self.on_sleep(self)
        self.t += sec


class _Quota:
    """隨時鐘變化的短窗讀數：`fn(epoch)`→`(pct, reset_epoch)`｜None；讀數時刻＝現在（不陳舊）。"""

    def __init__(self, fn, age: float = 0.0) -> None:
        self.fn, self.age, self.reads = fn, age, 0

    def read(self, now: datetime):
        self.reads += 1
        got = self.fn(now.timestamp())
        if got is None:
            return None
        pct, reset = got
        axes = (quota_policy.Axis("five_hour", pct, _iso(reset)),)
        return quota_policy.QuotaState(axes, _iso(now.timestamp() - self.age), "test")


def _const(pct: float, reset: float) -> _Quota:
    return _Quota(lambda _t: (pct, reset))


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="kwq2-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.slug, self.hdir, self.tdir = (self.tmp / n for n in ("slug", "handoff", "traces"))
        for folder in (self.slug, self.hdir, self.tdir):
            folder.mkdir()
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.tdir),
                                             "AUTOSDD_HANDOFF_DIR": str(self.hdir)})
        patch.start()
        self.addCleanup(patch.stop)
        for key in ("AUTOSDD_UNATTENDED", keepwarm.OFF_ENV, keepwarm.MINUTES_KEY,
                    switch.MODE_KEY):
            os.environ.pop(key, None)
        self.env = {"AUTOSDD_HANDOFF_DIR": str(self.hdir)}
        self.path = self.slug / f"{SID}.jsonl"
        self.live: tuple | Exception = (0, True)  # 在飛單位數 `(N, 量得到)`；測試改它即可
        probe = mock.patch.object(quotawall_plan, "live_count", side_effect=self._live_probe)
        probe.start()
        self.addCleanup(probe.stop)

    def _live_probe(self, _sid, _transcript, min_age=None):
        self.min_age = min_age
        if isinstance(self.live, Exception):
            raise self.live
        return self.live

    def write(self, *records: dict) -> None:
        self.path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    def append(self, *records: dict) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(r) for r in records) + "\n")

    def run_kw(self, clock: _Clock, quota: _Quota | None = None, *, platform_name="win32",
               **seams) -> tuple[int, str]:
        out = io.StringIO()
        quota = quota or _Quota(lambda _t: None)
        rc = keepwarm.run(SID, self.path, t_kw_min=45, env=self.env, now_fn=clock.now,
                          sleep_fn=clock.sleep, poll_sec=60.0, out=out, read_quota=quota.read,
                          refresh=_no_refresh, platform_name=platform_name, **seams)
        return rc, out.getvalue()

    def traces(self, event: str | None = None) -> list[dict]:
        target = self.tdir / "autosdd_session_switch.jsonl"
        rows = ([json.loads(x) for x in target.read_text(encoding="utf-8").splitlines()]
                if target.exists() else [])
        return [r for r in rows if event is None or r.get("event") == event]

    def ledger(self) -> dict:
        return json.loads(keepwarm.ledger_path(SID).read_text(encoding="utf-8"))

    def package(self, *, acked: bool) -> Path:
        pkg = self.hdir / f"{SID}_20261122T000000Z.md"
        pkg.write_text(f"# 交接包 <!-- sessionctl-handoff sid={SID} at=x -->\n", encoding="utf-8")
        pkg.with_suffix(".sealed").write_text(datetime.now(UTC).isoformat() + "\n",
                                              encoding="utf-8")
        if acked:
            pkg.with_suffix(".ack").write_text("acked x sid=other-sid", encoding="utf-8")
        return pkg

    def arm_park(self, pkg: Path) -> None:
        """掛一張 armed 的 park 備援標記，指向 `pkg`。"""
        now = datetime.now(UTC)
        marker = {"schema": park.SCHEMA, "sid": SID, "route": park.ROUTE_DONE,
                  "status": "armed", "parked_at": now.isoformat(),
                  "valid_until": (now + timedelta(hours=9)).isoformat(),
                  "why": "測試：備援掛著，還有剩餘工作", "jobs": [], "pkg": str(pkg),
                  **quotawall_schema.marker_extra(T0 + 100 * MIN, "reset", T0 + 110 * MIN, False,
                      None)}
        self.assertTrue(park.write_marker(marker)[0])


def _verdict(out: str) -> str:
    return out.strip().splitlines()[-1]


def _plan_line(out: str) -> dict:
    line = next(x for x in out.splitlines() if x.startswith("KEEPWARM_PLAN"))
    return dict(re.findall(r"(\w+)=(\S+)", line))


# ═══════════════════════════════════════════════════════════════ 模式與首行
class PlanLineTest(_Base):
    """tools/lib/sessionctl/keepwarm_run.py：首行 `KEEPWARM_PLAN`、holder 列三欄（AT-QW-23、28）。
    """

    def test_chain_single_periodic_first_line_and_holder_row(self) -> None:
        """REQ-QW-28。WHY：首行是 D-K 憑證（主控要把它貼進回覆）、holder 列是 S-18 主載具憑證；
        兩者的 mode／wake_at／target_source 不一致，守衛就會把活的主載具當成沒有。"""
        reset = T0 + 100 * MIN
        for name, quota, want in (
                ("chain", _const(93, reset), ("chain", "reset", "on")),
                ("single", _const(99.5, reset), ("single", "reset", "on")),
                ("periodic", _const(40, reset), ("periodic", "none", "off"))):
            with self.subTest(name):
                self.write(_asst(T0))
                seen: list[dict | None] = []
                clock = _Clock(T0 + 1 * MIN, on_sleep=lambda c: seen.append(holder.read(SID)))
                _rc, out = self.run_kw(clock, quota)
                plan = _plan_line(out)
                self.assertEqual((plan["mode"], plan["target_source"], plan["early"]), want)
                self.assertTrue(out.splitlines()[0].startswith("KEEPWARM_PLAN"), "必須是首行")
                row = quotawall_schema.holder_wake(seen[0])
                self.assertEqual((row.mode, row.target_source), (want[0], want[1]))
                if name != "periodic":  # 目標＝reset＋s，而且 wake_at 欄與首行同值
                    self.assertEqual(row.wake_at, reset + SKEW)
                    self.assertEqual(plan["wake_at"], quotawall_schema.iso(reset + SKEW))
                self.assertIsNone(holder.read(SID), "結束必須釋放保溫錨")

    def test_at_qw_28_the_plan_line_is_flushed_before_the_first_sleep(self) -> None:
        """REQ-QW-28。WHY：背景指令的輸出有緩衝；不 flush，主控整段睡眠期間讀不到首行憑證。"""
        flushed: list = []
        at_sleep: list = []

        class _Out(io.StringIO):
            def flush(inner) -> None:  # noqa: N805
                flushed.append(inner.getvalue())

        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN, on_sleep=lambda _c: at_sleep.append(list(flushed)))
        keepwarm.run(SID, self.path, t_kw_min=45, env=self.env, now_fn=clock.now,
                     sleep_fn=clock.sleep, poll_sec=60.0, out=_Out(),
                     read_quota=_const(93, T0 + 100 * MIN).read, refresh=_no_refresh,
                     platform_name="win32")
        self.assertTrue(at_sleep[0], "首次睡眠前一次 flush 都沒有")
        self.assertIn("KEEPWARM_PLAN", at_sleep[0][-1])
    def test_chain_k_and_first_ping_follow_the_future_schedule_only(self) -> None:
        """REQ-QW-23／65、S-24。WHY：chain 只算未來還要付的 k 次；即使帳上已有 6 次歷史 ping，也不
        得因此改成 single 或 cap（歷史是沉沒成本）。第一個叫醒是錨點＋45 分的付費 ping，
        不是目標。"""
        reset = T0 + 100 * MIN
        for history in (6, 9):  # 9＝已達 n*：歷史次數仍不得讓有目標的一輪退成 single／cap
            with self.subTest(history=history):
                self.write(_asst(T0))
                keepwarm_ledger.record_ping(
                    SID, history, 300_000, 9, keepwarm_ledger.human_mark(self.path),
                    work=keepwarm_ledger.work_mark(self.path))
                clock = _Clock(T0 + 1 * MIN)
                _rc, out = self.run_kw(clock, _const(93, reset))
                plan = _plan_line(out)
                self.assertEqual((plan["mode"], plan["k"]), ("chain", "2"))
                self.assertEqual(_verdict(out), f"KEEPWARM_VERDICT=ping k={history + 1} n=9")
                self.assertEqual(clock.t, T0 + 45 * MIN)

    def test_no_park_skip_and_marker_does_not_stop_the_carrier(self) -> None:
        """REQ-QW-20、AT-QW-75。WHY：park 只是備援；armed 標記不得讓主載具不掛（舊行為＝park 一格
        ＝每次保溫回合被要求 park、park 又讓保溫不掛，兩者互鎖）。來源 `park`、標記
        `primary_source=reset` ⇒ `early=on`；`at` ⇒ `early=off`。"""
        pkg = self.package(acked=False)
        target = T0 + 3 * 3600
        for source, early in (("reset", "on"), ("at", "off")):
            with self.subTest(source):
                self.write(_asst(T0))
                marker = {"schema": park.SCHEMA, "sid": SID, "route": park.ROUTE_DONE,
                          "status": "armed", "parked_at": datetime.now(UTC).isoformat(),
                          "valid_until": (datetime.now(UTC) + timedelta(hours=9)).isoformat(),
                          "why": "測試：還有剩餘工作", "jobs": [], "pkg": str(pkg),
                          **quotawall_schema.marker_extra(target, source, target + 600, False,
                              None)}
                self.assertTrue(park.write_marker(marker)[0])
                _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(40, target - SKEW))
                plan = _plan_line(out)
                self.assertEqual((plan["target_source"], plan["early"]), ("park", early))
                self.assertEqual(plan["wake_at"], quotawall_schema.iso(target))
                self.assertNotIn("reason=park", out)


class SingleHopTest(_Base):
    """tools/lib/sessionctl/keepwarm_run.py：付不起時退成單跳（AT-QW-21、MU-QW-47）。"""

    def test_unaffordable_or_small_context_goes_single_with_zero_pings(self) -> None:
        """REQ-QW-21。WHY：不得不掛——沒預算付費保溫時仍要在 reset 後叫醒主控（單跳到目標），否則
        牆後沒人叫它（22:42 事故的缺口）。付費次數 0、末跳恰在目標。"""
        reset = T0 + 100 * MIN
        for name, ctx, quota in (("unaffordable", 300_000, _const(99.5, reset)),
                                 ("small_ctx", 20_000, _const(96, reset))):
            with self.subTest(name):
                self.write(_asst(T0, ctx=ctx))
                clock = _Clock(T0 + 1 * MIN)
                _rc, out = self.run_kw(clock, quota)
                self.assertEqual(_plan_line(out)["mode"], "single")
                self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
                self.assertAlmostEqual(clock.t, reset + SKEW, delta=60)
                self.assertEqual(self.traces("keepwarm_ping_cost"), [])
                self.assertEqual(self.ledger()["pings"], 0)


class ResumeTest(_Base):
    """tools/lib/sessionctl/keepwarm_run.py：到目標＝resume，並記原主人續跑（AT-QW-27、AT-QW-52）。
    """

    def test_resume_row_exists_and_marks_the_owner_session_resumed(self) -> None:
        """REQ-QW-27、DES §8 觸發 1。WHY：原主人在原窗續工＝沒有交棒；不記 `.resumed`，
        封存戳會留著，
        冷叫醒閘之後仍叫它 TaskStop 在飛代理（22:54 誤推）。已交棒者另一條（見下）不得記。"""
        pkg = self.package(acked=False)
        self.write(_asst(T0))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(99.5, T0 + 100 * MIN))
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertIn(f"處置：{keepwarm.DISPOSAL['resume']}", out)
        self.assertTrue(seal.resumed_path(pkg).exists())
        self.assertFalse(seal.sealed_path(pkg).exists(), "封存已作廢")

    def resume_with_park(self, *, sealed: bool, parked: bool) -> tuple[Path, str]:
        """建包（可不封存）、可掛 armed park 指向它，跑到 `resume`；回 (包, 輸出)。"""
        pkg = self.package(acked=False)
        if not sealed:
            seal.sealed_path(pkg).unlink()
        if parked:
            self.arm_park(pkg)
        self.write(_asst(T0))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(99.5, T0 + 100 * MIN))
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        return pkg, out

    def test_an_unsealed_package_under_a_park_backup_is_marked_resumed(self) -> None:
        """RV-QW37 (d)：備援只看包是不是 live；原主人醒來沒記續跑，備援到點就另開一個視窗。"""
        pkg, out = self.resume_with_park(sealed=False, parked=True)
        self.assertTrue(seal.resumed_path(pkg).exists())
        self.assertIn("交接包已記為續跑", out)

    def test_nothing_to_mark_never_claims_a_resume_record(self) -> None:
        """沒寫 `.resumed` 卻宣稱已記、備援會讓路，主控會信以為真。"""
        pkg, out = self.resume_with_park(sealed=False, parked=False)
        self.assertFalse(seal.resumed_path(pkg).exists())
        self.assertNotIn("已記為續跑", out)
        self.assertIn("沒有記任何交接包為續跑", out)

    def test_a_failed_resume_record_says_the_backup_is_still_armed(self) -> None:
        """記不成（寫檔失敗）時備援仍在：必須照實講，並給撤備援的指令。"""
        with mock.patch.object(seal, "mark_resumed", return_value=False):
            _pkg, out = self.resume_with_park(sealed=True, parked=True)
        self.assertNotIn("已記為續跑", out)
        self.assertIn("park 備援仍在", out)
        self.assertIn("park --cancel", out)

    def test_a_handed_over_package_stops_the_carrier_without_resuming(self) -> None:
        """REQ-QW-42、AT-QW-63、MU-QW-29。WHY：備援已在別的 session 接手後，舊窗的 keepwarm 若晚醒
        還 resume＝兩個視窗同時動同一棵工作樹；叫醒時刻先重判交棒，已交棒 ⇒ `handed_over`、
        不 ping、不記 `.resumed`。"""
        self.write(_asst(T0))
        holder_box: list[Path] = []

        def hand_over(clock: _Clock) -> None:
            if clock.t >= T0 + 30 * MIN and not holder_box:
                holder_box.append(self.package(acked=True))
        clock = _Clock(T0 + 1 * MIN, on_sleep=hand_over)
        _rc, out = self.run_kw(clock, _const(40, T0 + 400 * MIN))
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=handed_over")
        self.assertIn(keepwarm.DISPOSAL["handed_over"], out)
        self.assertFalse(seal.resumed_path(holder_box[0]).exists())
        self.assertFalse(keepwarm.ledger_path(SID).exists(), "不計 pings")


class ParkBackupAfterResumeTest(_Base):
    """park 備援到點 vs. 續跑記錄（獨立 QA s15 P2-1）：讓路要有「真的在做」的證據。"""

    def resume(self, *, sealed: bool = False, quota: bool = True) -> Path:
        pkg = self.package(acked=False)
        if not sealed:
            seal.sealed_path(pkg).unlink()
        self.arm_park(pkg)
        self.write(_asst(T0))
        readings = _const(99.5, T0 + 100 * MIN) if quota else None
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), readings)
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertTrue(seal.resumed_path(pkg).exists())
        return pkg

    def turn(self, *, model: str = "claude-x", **extra) -> None:
        record = _asst(datetime.now(UTC).timestamp() + 60)
        record["message"]["model"] = model
        self.append(record | extra)

    def fire(self, pkg: Path, transcript: Path | None = None,
             after: timedelta = timedelta(minutes=30),
             verdict: dict | None = None) -> tuple[bool, list, list]:
        """跑 park job 本體；回 (有沒有開窗鏈, skip 理由, 公告 tail)。"""
        marker = park.read_marker(SID)
        marker["jobs"] = [{"label": "L"}]
        opened, said = [], []

        def chain(*_a, **_k):
            opened.append(seal.resumed_path(pkg).exists())
            return types.SimpleNamespace(kind="fired", event="SPAWNED",
                                         attempts=[{"rc": 0, "route": "x", "fork": False}])

        with mock.patch.object(park_chain, "run", chain), \
                mock.patch.object(park_chain, "settle"), \
                mock.patch.object(park_announce, "announce",
                                  side_effect=lambda *_a, **k: said.append(k["tail"])), \
                mock.patch.object(park_cli, "_disarm_verified"), \
                mock.patch.object(park_cli, "_fire_route", return_value=("r", "w", 1)), \
                mock.patch.object(park_yield, "decide",  # 讓路觀察另有自己的測試
                                  return_value=verdict or {"act": "go", "stuck": False}):
            park_fire.run(types.SimpleNamespace(claude="claude"), SID, dict(self.env),
                          {"transcript": lambda _s: transcript or self.path,
                           "alive": lambda *_a: False},
                          None, marker, "L", pkg, datetime.now(UTC) + after)
        self.assertNotIn(True, opened, "開窗時包必須回到 live（.resumed 已撤）")
        reasons = [r.get("reason") for r in self.traces("handoff_spawn_skipped")]
        return bool(opened), reasons, said

    def test_a_window_that_worked_after_the_wake_is_left_alone(self) -> None:
        for sealed in (True, False):
            with self.subTest(sealed=sealed):
                pkg = self.resume(sealed=sealed)
                self.turn()
                opened, reasons, _said = self.fire(pkg)
                self.assertEqual((opened, reasons[-1]), (False, "resumed"))
                keepwarm_ledger.ledger_path(SID).unlink(missing_ok=True)

    def test_a_woken_window_without_any_ai_turn_is_taken_over(self) -> None:
        for label, after in (("零動作", None), ("額度仍牆的合成訊息", {"model": "<synthetic>"}),
                             ("API 錯誤", {"isApiErrorMessage": True}),
                             ("只有子代理側鏈", {"isSidechain": True})):
            with self.subTest(label):
                pkg = self.resume()
                if after:
                    self.turn(**after)
                self.assertEqual(self.fire(pkg)[0], True)
                self.assertFalse(seal.resumed_path(pkg).exists())
        self.assertTrue(self.traces("park_resumed_silent"))

    def test_a_silent_window_still_yields_to_an_opened_window_or_the_primary(self) -> None:
        for reason, where, value in (
                ("spawned", (handoff, "_duplicate_refusals"), ["already"]),
                ("primary_woke", None, {"act": "skip", "reason": "primary_woke"})):
            with self.subTest(reason):
                pkg = self.resume()
                before = len(self.traces("handoff_spawn_skipped"))
                if where:
                    with mock.patch.object(*where, return_value=value):
                        got = self.fire(pkg)
                else:
                    got = self.fire(pkg, verdict=value)
                self.assertEqual((got[0], got[1][before:]), (False, [reason]))

    def test_the_word_assistant_in_another_record_is_not_a_turn(self) -> None:
        pkg = self.resume()
        later = datetime.fromtimestamp(seal.resumed_at(pkg) + 60, UTC).isoformat()
        self.append({"type": "system", "content": "assistant", "timestamp": later})
        self.assertTrue(self.fire(pkg)[0])

    def test_unreadable_quota_resume_is_taken_over_when_nothing_happens(self) -> None:
        self.assertTrue(self.fire(self.resume(quota=False))[0])

    def test_unmeasurable_activity_does_not_open_a_second_driver_but_is_announced(self) -> None:
        pkg = self.resume()
        opened, reasons, said = self.fire(pkg, transcript=self.tmp / "gone.jsonl")
        self.assertEqual((opened, reasons, said),
                         (False, ["resumed_unverified"], ["park_resumed_unverified"]))
        seal.resumed_path(pkg).write_text("壞掉的時刻\n", encoding="utf-8")
        self.assertEqual(self.fire(pkg)[1], ["resumed_unverified"] * 2)  # 兩次都要各留一筆

    def test_a_transcript_that_cannot_be_read_is_not_taken_over(self) -> None:
        pkg = self.resume()
        real = Path.open

        def locked(path, *args, **kw):
            if path == self.path:
                raise PermissionError(13, "locked")
            return real(path, *args, **kw)

        with mock.patch.object(Path, "open", locked):
            self.assertEqual(self.fire(pkg)[:2], (False, ["resumed_unverified"]))

    def test_input_before_the_wake_does_not_hide_a_silent_window(self) -> None:
        for offset, opened, reasons in ((-30, True, []), (30, False, ["live_driver"])):
            with self.subTest(offset=offset):
                pkg = self.resume()
                typed = datetime.fromtimestamp(seal.resumed_at(pkg) + offset, UTC).isoformat()
                self.append({"type": "user", "origin": {"kind": "human"}, "timestamp": typed})
                before = len(self.traces("handoff_spawn_skipped"))
                got = self.fire(pkg, after=timedelta(seconds=60))
                self.assertEqual((got[0], got[1][before:]), (opened, reasons))

    def test_an_aged_out_package_is_not_revived_by_its_resume_record(self) -> None:
        pkg = self.resume()
        os.utime(pkg, (0, 0))
        self.assertEqual(self.fire(pkg)[:2], (False, ["expired"]))

    def second_package(self, *, ack_by: str = "") -> Path:
        """同 sid 較新的一包（預設 live＋已封存；`ack_by` 給了＝被那個 session 接走）。"""
        pkg = self.hdir / f"{SID}_20261122T010000Z.md"
        pkg.write_text(f"# 交接包 <!-- sessionctl-handoff sid={SID} at=x -->\n", encoding="utf-8")
        pkg.with_suffix(".sealed").write_text(datetime.now(UTC).isoformat() + "\n",
                                              encoding="utf-8")
        if ack_by:
            pkg.with_suffix(".ack").write_text(f"acked x sid={ack_by}", encoding="utf-8")
        return pkg

    def test_only_an_armed_backup_with_a_live_package_counts(self) -> None:
        pkg = self.package(acked=False)
        self.arm_park(pkg)
        self.assertIsNotNone(keepwarm_run.live_backup(SID, self.env))
        park.write_marker(park.read_marker(SID) | {"status": "cancelled"})
        self.assertIsNone(keepwarm_run.live_backup(SID, self.env), "已撤的備援不算")
        self.arm_park(pkg)
        pkg.with_suffix(".ack").write_text("acked x sid=other-sid", encoding="utf-8")
        self.assertIsNone(keepwarm_run.live_backup(SID, self.env), "包已不是 live")

    def test_a_handed_over_session_records_nothing_even_for_the_backup_package(self) -> None:
        older = self.package(acked=False)
        self.arm_park(older)
        self.second_package(ack_by="other-sid")
        self.assertFalse(keepwarm_run.mark_resumed_if_owner(SID, self.env))
        self.assertFalse(seal.resumed_path(older).exists())

    def test_one_failed_record_out_of_two_targets_is_not_a_success(self) -> None:
        older = self.package(acked=False)
        self.arm_park(older)
        self.second_package()
        with mock.patch.object(seal, "mark_resumed", side_effect=lambda p: p == older) as marked:
            self.assertFalse(keepwarm_run.mark_resumed_if_owner(SID, self.env))
        self.assertEqual(marked.call_count, 2)

    def test_resume_note_only_mentions_a_backup_that_exists(self) -> None:
        self.assertNotIn("park 備援", keepwarm_run.resume_note(SID, self.env, True))
        self.arm_park(self.package(acked=False))
        self.assertIn("沒有就照常接手", keepwarm_run.resume_note(SID, self.env, True))

class ParkBackupRealDecideTest(_Base):
    """同一條路走**真的** `park_yield.decide`（獨立 QA s29 P2-A）：上面那組把它整個換掉，
    讓路觀察沒帶續跑下界時照樣全綠。只替掉開窗、排程撤除與時鐘；`.resumed` 一律由產品自己寫。"""

    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.dict(os.environ, {"AUTOSDD_HANDBACK_DIR": str(self.tmp / "handback"),
                                             "AUTOSDD_DESKTOP_NOTIFY": ""})
        patch.start()
        self.addCleanup(patch.stop)
        (self.tmp / "handback").mkdir()

    def fresh(self) -> Path:
        for stale in (*self.hdir.glob("*"), *self.tdir.glob("*")):
            if stale.is_file():
                stale.unlink()
        pkg = self.package(acked=False)
        self.arm_park(pkg)
        return pkg

    def typed(self, epoch: float) -> None:
        self.append({"type": "user", "timestamp": _iso(epoch), "origin": {"kind": "human"},
                     "message": {"role": "user", "content": "請繼續"}})

    def answered(self, epoch: float) -> dict:
        record = _asst(epoch)
        record["message"]["model"] = "claude-x"
        return record

    def fire(self, pkg: Path, after: timedelta) -> tuple[list, list]:
        """到點跑真的 park job；回 (開窗呼叫, skip 理由)。"""
        marker = park.read_marker(SID)
        marker["jobs"] = [{"label": "L"}]
        at = [datetime.now().astimezone() + after]
        opened: list[str] = []
        seams = {"transcript": lambda _s: self.path, "alive": lambda *_a: False,
                 "platform": "win32",
                 "sleep": lambda sec: at.__setitem__(0, at[0] + timedelta(seconds=sec)),
                 "spawn": lambda *_a, **_k: opened.append("fresh") or 0,
                 "resume": lambda *_a, **_k: opened.append("resume") or 0}
        with mock.patch.object(park_cli, "_disarm_verified", return_value=True):
            park_fire.run(types.SimpleNamespace(claude=None), SID, dict(self.env), seams,
                          lambda: at[0], marker, "L", pkg, at[0])
        return opened, [r.get("reason") for r in self.traces("handoff_spawn_skipped")]

    def test_input_before_the_wake_then_silence_is_taken_over(self) -> None:
        """叫醒前 3 分鐘有人打字／AI 回過、叫醒後零動作：備援要接手並記 `park_resumed_silent`。"""
        for label in ("真人打字", "AI 回過"):
            with self.subTest(label):
                pkg = self.fresh()
                self.write(_asst(T0))
                before = datetime.now(UTC).timestamp() - 180
                if label == "真人打字":
                    self.typed(before)
                else:
                    self.append(self.answered(before))
                _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(99.5, T0 + 100 * MIN))
                self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
                self.assertTrue(seal.resumed_path(pkg).exists())
                opened, reasons = self.fire(pkg, timedelta(minutes=10))
                self.assertEqual((len(opened), reasons), (1, []))
                self.assertEqual(len(self.traces("park_resumed_silent")), 1)

    def test_a_prompt_in_the_original_window_is_not_doubled(self) -> None:
        """打字觸發續跑（UserPromptSubmit hook 本體）、AI 首筆還沒落盤時備援到點：讓路。
        逐字稿先寫、hook 後記，打字時刻早於 `.resumed` 一瞬（真機中位 0.13 秒）。"""
        for prompt, cold, alive in (("請繼續", False, True), ("請繼續", False, False),
                                    ("留：請繼續", True, True)):
            with self.subTest(prompt=prompt, alive=alive):
                pkg = self.fresh()
                now = datetime.now(UTC).timestamp()
                self.write(self.answered(now - 40 * MIN))
                self.typed(now - 0.13)
                forward.prompt_verdict(
                    {"prompt": prompt, "session_id": SID, "transcript_path": str(self.path)},
                    dict(self.env), cache=lambda *_a, **_k: {"cold": cold, "idle_s": 5},
                    crons=lambda *_a: False, preflight=lambda *_a, **_k: [],
                    alive=lambda *_a: False, spawn=lambda *_a, **_k: 1, platform_name="win32")
                self.assertTrue(seal.resumed_path(pkg).exists(), "前提：hook 記了續跑")
                windows = [{"entrypoint": "cli", "pid": 1}] if alive else []
                with mock.patch.object(oldwin_park.procstop, "live_windows_of",
                                       return_value=windows):
                    opened, reasons = self.fire(pkg, timedelta(seconds=8))
                self.assertEqual((opened, reasons), ([], ["live_driver"]))


# ═══════════════════════════════════════════════════════════════ 牆、defer、提前重置
class WallAndDeferTest(_Base):
    """tools/lib/sessionctl/keepwarm_wake.py：牆內不結束、defer、提前重置（AT-QW-24～26）。"""

    def test_a_wake_inside_the_wall_is_deferred_and_never_pings(self) -> None:
        """REQ-QW-24。WHY：保溫在牆內醒＝一次 429（T923／T926）。讀數 100 ⇒ 目標延到 reset＋s，
        牆內零 ping、不記帳。"""
        reset = T0 + 40 * MIN
        quota = _Quota(lambda t: (100, reset) if t < reset else (20, reset + 300 * MIN))
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, quota)
        self.assertEqual(_plan_line(out)["mode"], "single")
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertGreaterEqual(clock.t, reset + SKEW)
        self.assertEqual([r for r in self.traces("keepwarm_verdict")
                          if r["verdict"] == "ping"], [])
        self.assertEqual(self.traces("keepwarm_early_reset"), [], "準時到新窗不算提前")

    def test_at_the_target_a_still_full_window_defers_to_the_new_reset(self) -> None:
        """REQ-QW-26。WHY：reset 的觀測值會晚（伺服器重估）。到目標時讀數仍 100 且回報新的未來
        reset ⇒ 延到新 reset＋s（`KEEPWARM_DEFER`、痕跡 `keepwarm_defer`、holder 列同步改寫）；
        不得自行推算，也不得照舊目標叫醒（又是一次 429）。"""
        reset = T0 + 100 * MIN
        later = reset + 40 * MIN
        quota = _Quota(lambda t: (99.5, reset) if t < reset + SKEW else
                       ((100, later) if t < later + SKEW else (20, later + 300 * MIN)))
        self.write(_asst(T0))
        rows: list = []
        clock = _Clock(T0 + 1 * MIN, on_sleep=lambda c: rows.append(holder.read(SID)))
        _rc, out = self.run_kw(clock, quota)
        self.assertIn("KEEPWARM_DEFER", out)
        self.assertEqual(len(self.traces("keepwarm_defer")), 1)
        self.assertGreaterEqual(clock.t, later + SKEW)
        wakes = {quotawall_schema.holder_wake(r).wake_at for r in rows if r}
        self.assertEqual(wakes, {reset + SKEW, later + SKEW}, "defer 後 holder 的 wake_at 跟著改")
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")

    def test_a_defer_moves_the_reference_to_the_new_reset_at_100(self) -> None:
        """REQ-QW-26、AT-QW-25⑤（MU-QW-38b）。WHY：延到新 reset 之後，提前重置要拿「新 reset、
        100%」當參照；參照停在舊窗時，同一個新窗讀到 99 就被當成提前重置，主控早醒撞牆。"""
        reset = T0 + 100 * MIN
        later = reset + 40 * MIN
        turn = reset + SKEW + 2 * MIN
        quota = _Quota(lambda t: (99.5, reset) if t < reset + SKEW else
                       ((100, later) if t < turn else
                        ((99, later) if t < later + SKEW else (20, later + 300 * MIN))))
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, quota)
        self.assertIn("KEEPWARM_DEFER", out)
        self.assertEqual(self.traces("keepwarm_early_reset"), [])
        self.assertGreaterEqual(clock.t, later + SKEW)
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")

    def test_a_transcript_wall_with_a_fresh_new_window_resumes_on_the_target(self) -> None:
        """REQ-QW-26（逐字稿牆那格；E2E-QW-02 真跑暴露）。WHY：主鏈最後一筆是 `<synthetic>` 限額
        記錄時，牆要等主控續上才消失；到目標讀數已降到 20、reset 晚於目標＝伺服器已換新窗，若仍以
        新窗 reset 當牆 defer，主控會多睡一整個五小時窗。"""
        reset = T0 + 40 * MIN
        quota = _Quota(lambda t: (100, reset) if t < reset else (20, reset + 300 * MIN))
        self.write(_asst(T0), {"type": "assistant", "timestamp": _iso(T0 + 1),
                               "message": {"id": "syn", "model": "<synthetic>", "content": [
                                   {"type": "text", "text": "You've hit your usage limit"}]}})
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, quota)
        self.assertNotIn("KEEPWARM_DEFER", out)
        self.assertEqual(self.traces("keepwarm_defer"), [])
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertAlmostEqual(clock.t, reset + SKEW, delta=60)

    def test_a_full_reading_without_a_reset_resumes_on_the_original_target(self) -> None:
        """AT-QW-25（100 但無 reset 那格）。WHY：沒有 reset 就不推算新時刻，照原目標叫醒。"""
        reset = T0 + 100 * MIN
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)

        def read(now: datetime):
            full = now.timestamp() >= reset
            axis = quota_policy.Axis("five_hour", 100 if full else 99.5,
                                     None if full else _iso(reset))
            return quota_policy.QuotaState((axis,), _iso(now.timestamp()), "test")

        out = io.StringIO()
        keepwarm.run(SID, self.path, t_kw_min=45, env=self.env, now_fn=clock.now,
                     sleep_fn=clock.sleep, poll_sec=60.0, out=out, read_quota=read,
                     refresh=_no_refresh, platform_name="win32")
        self.assertEqual(_verdict(out.getvalue()), "KEEPWARM_VERDICT=resume")
        self.assertEqual(self.traces("keepwarm_defer"), [])
        self.assertAlmostEqual(clock.t, reset + SKEW, delta=60)

    def test_at_qw_75_an_early_reset_of_a_park_target_voids_the_backup(self) -> None:
        """AT-QW-75④。WHY：park 目標提前重置、原主人自己續跑後，備援憑證必須失效，否則到點時第二個
        駕駛去動同一棵工作樹。"""
        pkg = self.package(acked=False)
        wake = T0 + 3 * 3600
        now = datetime.now(UTC)
        fire = (now + timedelta(hours=4)).isoformat()
        marker = {"schema": park.SCHEMA, "sid": SID, "route": park.ROUTE_H, "status": "armed",
                  "parked_at": now.isoformat(), "why": "測試：剩餘工作",
                  "reset_at": fire, "fire_at": fire, "reason": "測試", "outcome": None,
                  "axis": {"kind": "five_hour", "pct": 93.0},
                  "valid_until": (now + timedelta(hours=9)).isoformat(), "pkg": str(pkg),
                  "jobs": [{"role": "primary", "credential": "NextRunTime = x", "fire_at": fire,
                            "label": "AutoSDD_HandoffSpawn_798a7bf1_202611152002"}],
                  **quotawall_schema.marker_extra(wake, "reset", wake + 600, False, None)}
        ok, why = park.write_marker(marker)
        self.assertTrue(ok, why)
        ref = wake - SKEW
        quota = _Quota(lambda t: (93, ref) if t < T0 + 40 * MIN else (20, ref + 300 * MIN))
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, quota)
        self.assertEqual(_plan_line(out)["target_source"], "park")
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertEqual(len(self.traces("keepwarm_early_reset")), 1)
        self.assertEqual(self.ledger()["pings"], 0)
        self.assertTrue(pkg.with_suffix(".resumed").exists())
        self.assertFalse(park.credential_ok(park.read_marker(SID), datetime.now(UTC))[0])

    def test_at_qw_76_the_wake_time_reading_is_refreshed_when_stale(self) -> None:
        """AT-QW-76⑤。WHY：叫醒時刻拿陳舊快取判讀，提前重置與帳上讀數都會用舊數字。"""
        reset = T0 + 400 * MIN
        calls: list = []

        def refresh(now: datetime):
            calls.append(now.timestamp())
            return _const(95, reset).read(now)

        self.write(_asst(T0, ctx=200_000))
        clock = _Clock(T0 + 1 * MIN)
        out = io.StringIO()
        keepwarm.run(SID, self.path, t_kw_min=45, env=self.env, now_fn=clock.now,
                     sleep_fn=clock.sleep, poll_sec=60.0, out=out,
                     read_quota=_Quota(lambda _t: (86, reset), age=300).read, refresh=refresh,
                     platform_name="win32")
        self.assertTrue(_verdict(out.getvalue()).startswith("KEEPWARM_VERDICT=ping"))
        self.assertEqual((len(calls), calls[-1]), (2, clock.t), "啟動與叫醒各補量一次")
        self.assertEqual(self.ledger()["last_ping_pct"], 95.0)

    def test_at_qw_77_a_reading_older_than_the_reference_never_raises_it(self) -> None:
        """AT-QW-77。WHY：早於參照的 99% 若抬高參照，之後任何讀數都像「已降」⇒ 誤判提前重置。"""
        from types import SimpleNamespace  # noqa: PLC0415

        from lib.sessionctl import keepwarm_wake  # noqa: PLC0415

        ref = (T0 + 100 * MIN, 89.0, T0)
        for reading_at, want in ((T0 - 5 * MIN, 89.0), (T0 + 1 * MIN, 99.0)):
            with self.subTest(older=reading_at < T0):
                plan = SimpleNamespace(r=1.0, reset=T0 + 100 * MIN, reading_at=reading_at)
                car = SimpleNamespace(plan=plan, early=True, ref=ref)
                self.assertFalse(keepwarm_wake._check_early(car, T0 + 2 * MIN))
                self.assertEqual(car.ref[1], want)
    def test_reading_unmeasurable_at_the_target_resumes_on_the_original_target(self) -> None:
        """REQ-QW-26（讀不到那格）。WHY：PRD §4.5.10 不猜時刻——讀不到就照原目標叫醒。"""
        reset = T0 + 100 * MIN
        quota = _Quota(lambda t: (99.5, reset) if t < reset else None)
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, quota)
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertEqual(self.traces("keepwarm_defer"), [])
        self.assertAlmostEqual(clock.t, reset + SKEW, delta=60)

    def test_early_reset_resumes_at_once_without_paying_the_ping(self) -> None:
        """REQ-QW-26、AT-QW-25④⑥、AT-QW-75。WHY：reset 比估計早（11-21 實證）。ping 時刻讀到 reset
        晚於參照且讀數已降 ⇒ 立即 resume、該時刻不 ping、帳歸零、痕跡 `keepwarm_early_reset`；
        反例：reset 變晚但讀數沒降（只是估早了）⇒ 照常 ping。"""
        reset = T0 + 100 * MIN
        fresh = _Quota(lambda t: (93, reset) if t < T0 + 40 * MIN else (20, reset + 300 * MIN))
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self.run_kw(clock, fresh)
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertAlmostEqual(clock.t, T0 + 45 * MIN, delta=60)
        self.assertEqual(len(self.traces("keepwarm_early_reset")), 1)
        self.assertEqual(self.ledger()["pings"], 0)
        # 反例：讀數 95（≥ 參照 93）、reset 變晚 ⇒ 不是提前重置
        self.reset_traces()
        slip = _Quota(lambda t: (93, reset) if t < T0 + 40 * MIN else (95, reset + 70 * MIN))
        self.write(_asst(T0))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), slip)
        self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)
        self.assertEqual(self.traces("keepwarm_early_reset"), [])

    def test_park_at_marker_turns_the_early_check_off(self) -> None:
        """AT-QW-75⑦。WHY：`park --at` 是掌舵者指定的時刻，不是 reset；用 reset 的提前判準去提早
        叫醒＝違背指定時刻。`early=off` 時同樣的讀數照常 ping。"""
        pkg = self.package(acked=False)
        target = T0 + 3 * 3600
        marker = {"schema": park.SCHEMA, "sid": SID, "route": park.ROUTE_DONE, "status": "armed",
                  "parked_at": datetime.now(UTC).isoformat(),
                  "valid_until": (datetime.now(UTC) + timedelta(hours=9)).isoformat(),
                  "why": "測試：指定時刻續工", "jobs": [], "pkg": str(pkg),
                  **quotawall_schema.marker_extra(target, "at", target + 600, False, None)}
        self.assertTrue(park.write_marker(marker)[0])
        quota = _Quota(lambda t: (93, target - SKEW) if t < T0 + 40 * MIN
                       else (20, target + 300 * MIN))
        self.write(_asst(T0))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), quota)
        self.assertEqual(_plan_line(out)["early"], "off")
        self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)

    def reset_traces(self) -> None:
        for item in self.tdir.glob("autosdd_session_switch.jsonl"):
            item.unlink()


class PollingTest(_Base):
    """tools/lib/sessionctl/keepwarm_run.py：牆鐘輪詢與 darwin 心跳（AT-QW-26、AT-QW-65）。"""

    def test_a_frozen_process_ends_within_one_poll_after_the_deadline(self) -> None:
        """REQ-QW-25。WHY：機器睡眠／行程被凍結跨過截止（睡了 40 分鐘）後，必須下一輪就結束；
        單次長 sleep 會在恢復後再睡滿原剩餘時間。每次 sleep 參數 ≤ 60。"""
        sleeps: list[float] = []
        froze = {"done": False}
        self.write(_asst(T0))
        clock = _Clock(T0 + 1 * MIN)

        def freezing_sleep(sec: float) -> None:
            sleeps.append(sec)
            clock.sleep(sec)
            if clock.t >= T0 + 20 * MIN and not froze["done"]:
                froze["done"] = True
                clock.t += 40 * MIN  # 跨過 T0+45 的截止

        out = io.StringIO()
        keepwarm.run(SID, self.path, t_kw_min=45, env=self.env, now_fn=clock.now,
                     sleep_fn=freezing_sleep, poll_sec=60.0, out=out,
                     read_quota=lambda _n: None, refresh=_no_refresh)
        self.assertLessEqual(max(sleeps), 60.0)
        self.assertTrue(_verdict(out.getvalue()).startswith("KEEPWARM_VERDICT=ping"))
        self.assertLessEqual(clock.t, T0 + 20 * MIN + 40 * MIN + 61, "恢復後至多一輪就結束")
    def test_darwin_prints_a_heartbeat_and_marks_backup_absent(self) -> None:
        """REQ-QW-38（keepwarm 側）。WHY：macOS 記憶體壓力下閒置 ≥30 分的背景指令會被收（CARC）；
        心跳每 ≤10 分印一行（零 token）。非 win32 沒有自動開窗備援，首行如實印 `backup=absent`。"""
        self.write(_asst(T0))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(40, T0 + 400 * MIN),
                               platform_name="darwin")
        self.assertGreaterEqual(out.count("KEEPWARM_HEARTBEAT"), 2)
        self.assertIn("backup=absent(platform)", out.splitlines()[0])
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(40, T0 + 400 * MIN),
                               platform_name="win32")
        self.assertNotIn("KEEPWARM_HEARTBEAT", out)
        self.assertNotIn("backup=absent", out)


# ═══════════════════════════════════════════════════════════════ 保溫帳歸零與 Δ
class WorkMarkTest(_Base):
    """tools/lib/sessionctl/keepwarm_ledger.py：主控真工作記錄的歸零標記（AT-QW-79；MU-QW-51）。"""

    def _seed(self, pings: int = 6) -> None:
        self.write(_asst(T0))
        keepwarm_ledger.record_ping(SID, pings, 300_000, 9, keepwarm_ledger.human_mark(self.path),
                              work=keepwarm_ledger.work_mark(self.path))

    def _pings_after(self, *records: dict) -> int:
        self._seed()
        self.append(*records)
        return keepwarm_ledger.load_ledger(SID, self.path)["pings"]

    def test_real_work_zeroes_the_ledger_but_supervision_calls_do_not(self) -> None:
        """REQ-QW-65。WHY：讀 keepwarm 輸出並重掛的回合若歸零，periodic 的 cap 永遠不觸發＝無限
        付費（QA5 P2-2）。監督文法只認 `control.is_supervision_call`；解析不出的指令算真工作。"""
        out = "keepwarm_out.txt"
        rehang = f"python tools/sessionctl.py keepwarm --sid {SID}"
        cases = (
            ("edit", [_asst(T0 + 60, tools=[("Edit", {"file_path": "x"})])], 0),
            ("rehang_x3", [_asst(T0 + 60 + i, tools=[_ps(rehang)]) for i in range(3)], 6),
            ("read_then_rehang", [_asst(T0 + 60, tools=[
                ("Read", {"file_path": out}), _ps(f"Get-Content {out} -Tail 5 ; {rehang}")])], 6),
            ("taskoutput_status", [_asst(T0 + 60, tools=[
                ("TaskOutput", {"task_id": "b1"}),
                _ps("python tools/sessionctl.py status")])], 6),
            ("git_add_after_read", [_asst(T0 + 60, tools=[_ps(f"Get-Content {out} ; git add -u")])],
             0),
            ("unparsable", [_asst(T0 + 60, tools=[_ps("echo 'unclosed")])], 0),
        )
        for name, records, want in cases:
            with self.subTest(name):
                self.assertEqual(self._pings_after(*records), want)

    def test_auto_continuation_zeroes_the_ledger(self) -> None:
        """AT-QW-79①。WHY：harness 自動續接開了新回合＝窗口翻新，帳歸零。"""
        import quota_limits  # noqa: PLC0415
        resume = {"type": "user", "timestamp": _iso(T0 + 60),
                  "origin": {"kind": quota_limits.RESUME_ORIGIN},
                  "message": {"role": "user", "content": "continue"}}
        self.assertEqual(self._pings_after(resume), 0)

    def test_periodic_caps_after_n_star_rehang_cycles_even_when_each_turn_reads_the_output(
            self) -> None:
        """AT-QW-81、REQ-QW-23。WHY：periodic 無目標時 cap 是成本上界；每回合「讀輸出＋重掛」不得
        使帳歸零。n*－1 次 ping 之後的第 n* 次叫醒判 cap，帳不因讀輸出而歸零。"""
        self.write(_asst(T0))
        rehang = f"python tools/sessionctl.py keepwarm --sid {SID}"
        star = keepwarm.n_star(300_000)
        epoch = T0
        for i in range(star - 1):  # 第 n* 次叫醒本身就是 cap（既有語意：k ≥ n* ⇒ cap）
            _rc, out = self.run_kw(_Clock(epoch + 1 * MIN))
            self.assertEqual(_verdict(out), f"KEEPWARM_VERDICT=ping k={i + 1} n={star}", i)
            epoch += 46 * MIN
            self.append(_asst(epoch, tools=[("Read", {"file_path": "keepwarm_out.txt"}),
                                            _ps(f"Get-Content keepwarm_out.txt ; {rehang}")]))
        _rc, out = self.run_kw(_Clock(epoch + 1 * MIN))
        self.assertEqual(_verdict(out), f"KEEPWARM_VERDICT=cap k={star}")


class PingCostTest(_Base):
    """tools/lib/sessionctl/keepwarm_wake.py：ping 實測 Δ（AT-QW-80；MU-QW-49／50）。"""

    def _two_pings(self, first: float, second: float, *, reset2: float | None = None,
                   between=()) -> dict:
        reset = T0 + 400 * MIN
        self.write(_asst(T0, ctx=200_000))
        _rc, out = self.run_kw(_Clock(T0 + 1 * MIN), _const(first, reset))
        self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)
        self.append(*between, _asst(T0 + 46 * MIN, ctx=200_000))
        _rc, out = self.run_kw(_Clock(T0 + 47 * MIN), _const(second, reset2 or reset))
        self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)
        return self.ledger()

    def _chain(self, readings, lives=None) -> dict:
        """連跑 len(readings) 次 ping 叫醒（每次相隔 46 分）；`lives[i]`＝第 i 次叫醒的在飛數。"""
        reset = T0 + 400 * MIN
        self.write(_asst(T0, ctx=200_000))
        for i, pct in enumerate(readings):
            if i:
                self.append(_asst(T0 + 46 * i * MIN, ctx=200_000))
            self.live = (lives[i], True) if lives else (0, True)
            _rc, out = self.run_kw(_Clock(T0 + (46 * i + 1) * MIN), _const(pct, reset))
            self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)
        return self.ledger()

    def test_the_delta_between_adjacent_pings_is_recorded_and_raises_the_plan(self) -> None:
        """REQ-QW-66①、74。WHY：未校準的每次保溫成本是縮放推估；乾淨的實測 Δ 取大才能在上線到校準
        之間自行收斂。Δ＝相鄰兩次 ping 叫醒的讀數差（重掛啟動時不量）。採用量測值要乾淨樣本 ≥ 3
        （W11c③）：兩筆時仍用縮放值，第三筆進帳後才生效。"""
        row = self._two_pings(80, 81)
        self.assertEqual(self.min_age, 0, "判乾淨不套年齡門檻：剛起的行程一樣污染樣本")
        self.assertEqual(quotawall_schema.ping_costs(row), [1.0])
        self.assertEqual([t["clean"] for t in self.traces("keepwarm_ping_cost")], [True])
        read = _const(81, T0 + 400 * MIN).read
        now = datetime.fromtimestamp(T0 + 48 * MIN, UTC)

        def plan_now():
            return quotawall_plan.plan(SID, self.path, {}, now, read_quota=read,
                refresh=_no_refresh,
                                live_fn=lambda *_a: (0, True))
        self.assertEqual((plan_now().ping_pp_src, plan_now().ping_pp), ("scaled", 0.5))
        self.setUp()  # 乾淨起點：連四次 ping ⇒ 三筆乾淨樣本
        row = self._chain([80, 81, 82, 83])
        self.assertEqual(quotawall_schema.ping_costs(row), [1.0, 1.0, 1.0])
        plan = plan_now()
        self.assertEqual((round(plan.ping_pp, 2), plan.ping_pp_src, plan.calibrated),
                         (1.0, "measured", False))
        self.assertEqual(row["schema"], "autosdd.keepwarm/2")
        self.assertEqual(sorted(row["ping_costs"][0]), ["clean", "pp"])  # 每筆 {pp, clean}

    def test_in_flight_interval_deltas_are_traced_unclean_and_never_recorded(self) -> None:
        """REQ-QW-73、AT-QW-86、MU-QW-55。WHY：兩次 ping 之間有子代理或背景 claude 在跑，讀數差
        是它們的燒量不是保溫成本（12:16 的 6.0 即此）；只落 `clean=false` 痕跡、不入帳。
        ①本次叫醒時在飛 ②上一次叫醒時在飛 ③全無（對照組，記一筆 clean=true）④在飛數讀取拋例外。"""
        cases = (("now_in_flight", [0, 1], 0), ("prev_in_flight", [2, 0], 0),
                 ("none", [0, 0], 1))
        for name, lives, kept in cases:
            with self.subTest(name):
                self.setUp()
                row = self._chain([80, 83], lives)
                self.assertEqual(len(quotawall_schema.ping_costs(row)), kept)
                self.assertEqual([t["clean"] for t in self.traces("keepwarm_ping_cost")],
                                 [bool(kept)])
        self.setUp()  # ④：讀取拋例外 ⇒ 視為不乾淨，叫醒本身不得因此失敗
        reset = T0 + 400 * MIN
        self.write(_asst(T0, ctx=200_000))
        self.run_kw(_Clock(T0 + 1 * MIN), _const(80, reset))
        self.append(_asst(T0 + 46 * MIN, ctx=200_000))
        self.live = OSError("roster down")
        _rc, out = self.run_kw(_Clock(T0 + 47 * MIN), _const(83, reset))
        self.assertTrue(_verdict(out).startswith("KEEPWARM_VERDICT=ping"), out)
        self.assertEqual(quotawall_schema.ping_costs(self.ledger()), [])

    def test_interval_clean_needs_both_endpoints_and_no_dispatch_in_between(self) -> None:
        """tools/lib/sessionctl/keepwarm_wake.py interval_clean／_dispatched_between（REQ-QW-73）。
        WHY：判準＝兩端點在飛數皆量到且為 0，且逐字稿區間內無主控派工 tool_use；子代理自己的
        記錄（sidechain）不算；讀不到逐字稿 ⇒ 不乾淨。"""
        from lib.sessionctl import keepwarm_wake  # noqa: PLC0415
        t0, t1 = T0, T0 + 46 * MIN
        row = {"last": (80.0, t0, 0), "last_n": 0}
        self.write(_asst(T0 + 10 * MIN, tools=[("Read", {"file_path": "x"})]))
        self.assertTrue(keepwarm_wake.interval_clean(row, t1, 0, self.path))
        self.assertFalse(keepwarm_wake.interval_clean(row, t1, None, self.path))     # 本端量不到
        self.assertFalse(keepwarm_wake.interval_clean({**row, "last_n": None}, t1, 0, self.path))
        self.assertFalse(keepwarm_wake.interval_clean({**row, "last": None}, t1, 0, self.path))
        self.assertFalse(keepwarm_wake.interval_clean(row, t1, 0, self.tmp / "missing.jsonl"))
        self.assertFalse(keepwarm_wake.interval_clean(row, t1, 0, None))
        self.write(_asst(T0 + 10 * MIN, tools=[("Agent", {"prompt": "x"})]))
        self.assertFalse(keepwarm_wake.interval_clean(row, t1, 0, self.path))        # 區間內派工
        self.write(_asst(T0 - 10 * MIN, tools=[("Agent", {})]))                # 區間外
        self.assertTrue(keepwarm_wake.interval_clean(row, t1, 0, self.path))
        side = _asst(T0 + 10 * MIN, tools=[("Agent", {})])
        side["isSidechain"] = True
        self.write(side)
        self.assertTrue(keepwarm_wake.interval_clean(row, t1, 0, self.path))

    def test_unreliable_intervals_are_not_recorded(self) -> None:
        """REQ-QW-66③～⑦。WHY：區間內有真工作、換窗、讀數反降的 Δ 不是保溫成本，記了會把
        ping_pp 墊歪（只抬不降）。"""
        edit = _asst(T0 + 20 * MIN, ctx=200_000, tools=[("Edit", {"file_path": "x"})])
        for name, kw in (("work_between", {"between": (edit,)}),
                         ("new_window", {"reset2": T0 + 400 * MIN + 120 * MIN}),
                         ("reading_dropped", {"second": 79})):
            with self.subTest(name):
                self.setUp()
                args = {"first": 80, "second": 83, **kw}
                row = self._two_pings(args.pop("first"), args.pop("second"), **args)
                self.assertEqual(quotawall_schema.ping_costs(row), [])
                self.assertEqual(self.traces("keepwarm_ping_cost"), [])

    def test_a_v1_ledger_never_contributes_samples_even_in_the_new_shape(self) -> None:
        """REQ-QW-75、MU-QW-65。WHY：舊版帳的樣本量自污染區間；欄位長得像新版也不得採信。"""
        path = keepwarm_ledger.ledger_path(SID, write=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        for schema, want in (("autosdd.keepwarm/1", []), (keepwarm_ledger.SCHEMA, [6.0])):
            with self.subTest(schema):
                path.write_text(json.dumps({"schema": schema, "sid": SID, "pings": 2,
                                            "ping_costs": [{"pp": 6.0, "clean": True}]}),
                                encoding="utf-8")
                row = keepwarm_ledger.read_ledger(SID)
                self.assertEqual((row["pings"], row["costs"]), (2, want))

    def test_a_stale_reading_and_an_early_reset_leave_no_last_ping(self) -> None:
        """AT-QW-80③⑥。WHY：陳舊讀數或換窗後留著上一筆，下一次的 Δ 就不是一次保溫的成本。"""
        from types import SimpleNamespace  # noqa: PLC0415

        from lib.sessionctl import keepwarm_wake  # noqa: PLC0415

        reset = T0 + 400 * MIN
        stale = SimpleNamespace(r=17.0, reset=reset, stale=True)
        row = {"last": (80.0, T0, 0), "last_n": 0, "last_reset": reset, "costs": [1.0]}
        self.assertEqual(keepwarm_wake.ping_cost(SID, row, stale, T0 + 46 * MIN,
                                                 live=lambda *_a: (0, True)),
                         (None, [1.0], None))
        self.write(_asst(T0, ctx=200_000))
        self.run_kw(_Clock(T0 + 1 * MIN), _const(93, reset))
        self.assertEqual(self.ledger()["last_ping_pct"], 93.0)
        self.append(_asst(T0 + 46 * MIN, ctx=200_000))
        renewed = _Quota(lambda t: (93, reset) if t < T0 + 60 * MIN else (20, reset + 300 * MIN))
        _rc, out = self.run_kw(_Clock(T0 + 47 * MIN), renewed)
        self.assertEqual(_verdict(out), "KEEPWARM_VERDICT=resume")
        self.assertIsNone(self.ledger().get("last_ping_pct"))
    def test_only_the_latest_five_costs_are_kept(self) -> None:
        """AT-QW-80⑧。WHY：帳只留最近 5 筆，計畫取近 3 筆平均；無界成長會讓舊值壓住新情況。"""
        costs: list[float] = []
        for delta in range(1, 8):
            costs = quotawall_schema.append_cost(costs, float(delta))
        self.assertEqual(costs, [3.0, 4.0, 5.0, 6.0, 7.0])
        self.assertEqual(quotawall_schema.measured_mean(costs), 6.0)


class WatchWallTest(unittest.TestCase):
    """tools/lib/sessionctl/watch_wake.py：四級帶級與處置（REQ-QW-17／18；AT-QW-33）。"""

    def test_bands_rank_prepare_below_nodispatch_below_close_below_halt(self) -> None:
        """WHY：同窗內只有「更嚴重」才再觸發一次（閂鎖看級別）。QVD C5（WP-QV）：級別改為判決動作
        NODISPATCH＜WAIT_RESET＜PARK＜HALT_WEEKLY；舊的帶級表與兩序列常數退役（不得再存在）。"""
        rank = keepwarm._ACTION_RANK
        self.assertEqual(sorted(rank, key=rank.get),
                         ["NODISPATCH", "WAIT_RESET", "PARK", "HALT_WEEKLY"])
        self.assertFalse(hasattr(keepwarm, "_BANDS") or hasattr(keepwarm, "SERIES"))

    def test_dispositions_per_stage_never_say_wait_for_agents_to_finish(self) -> None:
        """REQ-QW-17。WHY：nodispatch／close 時「代理快完成 ⇒ 重掛」會把主控帶回舊流程（派不完、
        收不了尾）；close 必須列 TaskStop→封存→park→keepwarm，nodispatch 只說不派新代理。"""
        from lib.sessionctl import watch_wake  # noqa: PLC0415
        for action in ("NODISPATCH", "WAIT_RESET", "PARK", "HALT_WEEKLY"):
            self.assertNotIn("快完成", watch_wake.quota_disposal(action))
        for word in ("TaskStop", "finalize", "park", "keepwarm"):
            self.assertIn(word, watch_wake.quota_disposal("PARK"))
        self.assertIn("不再派新代理", watch_wake.quota_disposal("NODISPATCH"))
        self.assertIsNone(watch_wake.quota_disposal("prepare"))  # 舊帶級名不再是處置鍵


class WatchCarrierTest(_Base):
    """tools/lib/sessionctl/watch_wake.py：watch 持錨與 keepwarm 同一份 schedule（AT-QW-35）。"""

    def _watch(self, clock: _Clock, quota: _Quota, **seams) -> tuple[int, str]:
        out = io.StringIO()
        rc = watch.run(SID, watch.Cfg(), now_fn=clock.now, sleep_fn=clock.sleep, poll_sec=60.0,
                       roster_fn=lambda: [], quota_fn=lambda: None, out=out, pid=os.getpid(),
                       projects_dir=str(self.tmp), read_quota=quota.read, refresh=_no_refresh,
                       env=self.env, **seams)
        return rc, out.getvalue()

    def _transcript(self) -> None:
        (self.tmp / SID).mkdir(exist_ok=True)
        (self.tmp / f"{SID}.jsonl").write_text(json.dumps(_asst(T0)) + "\n", encoding="utf-8")

    def test_watch_and_keepwarm_wake_at_the_same_times_for_the_same_input(self) -> None:
        """REQ-QW-29、AT-QW-35。WHY：watch 持有保溫錨時若另算一套排程，主控會在兩個不同的時刻被叫
        醒（或在該叫醒時沒被叫醒）。同輸入：第一個叫醒時刻相同。"""
        reset = T0 + 100 * MIN
        self._transcript()
        self.path = self.tmp / f"{SID}.jsonl"
        kw_clock = _Clock(T0 + 1 * MIN)
        self.run_kw(kw_clock, _const(93, reset))
        w_clock = _Clock(T0 + 1 * MIN)
        _rc, out = self._watch(w_clock, _const(93, reset))
        self.assertEqual(out.strip().splitlines()[-1].split()[0], "WATCH_VERDICT=keepwarm")
        self.assertEqual(w_clock.t, kw_clock.t)

    def test_watch_and_keepwarm_give_the_same_sequence_of_wake_times(self) -> None:
        """AT-QW-35。WHY：第一次相同、之後分岔一樣會讓主控在錯的時刻被叫醒。"""
        reset = T0 + 100 * MIN
        sequences = []
        for carrier in ("keepwarm", "watch"):
            self.setUp()
            self._transcript()
            self.path = self.tmp / f"{SID}.jsonl"
            times, start = [], T0 + 1 * MIN
            for _ in range(3):
                clock = _Clock(start)
                if carrier == "keepwarm":
                    self.run_kw(clock, _const(93, reset))
                else:
                    self._watch(clock, _const(93, reset))
                times.append(clock.t)
                self.append(_asst(clock.t + 1))
                start = clock.t + 2
            sequences.append(times)
        for kw_at, watch_at in zip(*sequences, strict=True):
            self.assertAlmostEqual(kw_at, watch_at, delta=60)  # 一個輪詢步內
        self.assertEqual(len(set(sequences[0])), 3)
    def test_watch_resume_that_cannot_record_says_the_backup_is_still_armed(self) -> None:
        """OI-20261224-006。WHY：watch 的 resume 路沒記成續跑時，主控若照做就與到點的備援同時動
        同一棵工作樹；必須講明備援仍在並給撤備援指令。"""
        self._transcript()
        self.arm_park(self.package(acked=False))
        with mock.patch.object(seal, "mark_resumed", return_value=False):
            _rc, out = self._watch(_Clock(T0 + 1 * MIN), _const(99.5, T0 + 100 * MIN))
        self.assertEqual(out.strip().splitlines()[-1].split()[0], "WATCH_VERDICT=resume")
        self.assertIn("park 備援仍在", out)
        self.assertIn("park --cancel", out)

    def test_watch_resume_at_target_and_wall_is_silent(self) -> None:
        """REQ-QW-18／29。WHY：單跳到目標時 watch 判 `resume`（主控該接著做事）；牆中 watch 不判任何
        事件、不記保溫帳，只寫心跳（牆內叫醒＝429）。"""
        reset = T0 + 100 * MIN
        self._transcript()
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self._watch(clock, _const(99.5, reset))
        self.assertEqual(out.strip().splitlines()[-1].split()[0], "WATCH_VERDICT=resume")
        self.assertIn(keepwarm.DISPOSAL["resume"], out)
        self.assertAlmostEqual(clock.t, reset + SKEW, delta=60)
        self.assertIn("沒有記任何交接包為續跑", out)  # OI-20261224-006：與 keepwarm 同一句實話
        # 牆中：整段時間都在牆內 ⇒ 到 reset＋s 之前沒有任何事件
        wall = _Quota(lambda t: (100, T0 + 200 * MIN) if t < T0 + 200 * MIN
                      else (20, T0 + 500 * MIN))
        self._transcript()
        clock = _Clock(T0 + 1 * MIN)
        _rc, out = self._watch(clock, wall)
        self.assertGreaterEqual(clock.t, T0 + 200 * MIN)
        self.assertEqual([r for r in self.traces("watch_verdict")
                          if r["verdict"] in ("keepwarm", "cap")], [])

    def test_at_qw_34_a_stalled_agent_raises_nothing_until_the_wall_lifts(self) -> None:
        """REQ-QW-18。WHY：牆中叫醒主控只會 429；名冊裡有停滯代理時，牆中仍只寫心跳，牆一解除
        就照常判事件。"""
        lifts = T0 + 10 * MIN
        self._transcript()
        clock = _Clock(T0 + 1 * MIN)
        wall = _Quota(lambda t: (100 if t < lifts else 20, T0 + 200 * MIN))
        agent = {"id": "a1", "type": "subagent", "last_at": _iso(T0 - 60 * MIN)}
        out, beats = io.StringIO(), []
        with mock.patch.object(watch, "write_heartbeat",
                               side_effect=lambda *a: beats.append(a[3])):
            watch.run(SID, watch.Cfg(), now_fn=clock.now, sleep_fn=clock.sleep, poll_sec=60.0,
                      roster_fn=lambda: [agent], end_turn_fn=lambda _a: False,
                      quota_fn=lambda: None, out=out, pid=os.getpid(), env=self.env,
                      projects_dir=str(self.tmp), read_quota=wall.read, refresh=_no_refresh)
        self.assertEqual(out.getvalue().strip().splitlines()[-1].split()[0],
                         "WATCH_VERDICT=stall")
        self.assertGreaterEqual(clock.t, lifts)
        self.assertGreaterEqual(len([b for b in beats if b < lifts]), 3)

if __name__ == "__main__":
    unittest.main()
