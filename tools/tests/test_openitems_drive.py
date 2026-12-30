"""tools/lib/openitems 的驅動器（A2；TCS-WorkProgress
REQ-WP-05／08／10／11／12／13／17／19／26／27／28／97、
AT-WP-04／06／07／10～16／19／29／50／51／52～57／66／67～69／95）。

WHY：驅動器是「還有什麼沒做完」真的被做完的唯一手腳，它說謊的方向有四個：憑證空也宣稱已排程、
同時燒多支 `claude -p`、讓路／額度失效時照跑、重排失敗卻讓項目永遠算 driven。
縫（TCS §3）：`SCH`＝假排程後端、`RUN`＝假 runner、`Q`＝假 `--pace`、
`TR`＝真檔案系統上的合成逐字稿、`NOW`＝可撥時鐘；鎖與帳本走真檔案、
行程身分走真行程。不 monkeypatch 被測物，外部效應一律從 `Deps` 參數注入。
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import types
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from _bounded_wait import wait_for_exit  # noqa: E402
from _oi_ci_fake import FAILURES, SHA, FakeCiWait  # noqa: E402
from _oi_ci_fake import green as ci_green  # noqa: E402
from _oi_ci_fake import no_runs as ci_no_runs  # noqa: E402
from _oi_ci_fake import pending as ci_pending  # noqa: E402
from _oi_ci_fake import red as ci_red  # noqa: E402

from lib import rv_coverage_ledger as cl  # noqa: E402
from lib.openitems import (  # noqa: E402
    drive,
    driver_run,
    evidence,
    gate,
    schedcache,
    throttle,
    verbs,  # noqa: E402
)
from lib.openitems import ledger as oi_ledger  # noqa: E402
from lib.openitems import params as oi_params  # noqa: E402
from lib.openitems.fold import fold  # noqa: E402
from lib.rv_coverage_ledger import seal_of  # noqa: E402


def sealed_line(cells: list[str]) -> str:
    """帳列＋第 9 欄封印（與 `append_row` 同一份 `seal_of`）；手寫無封印列不計入判讀。"""
    return f"| {' | '.join(cells)} | {seal_of(cells)} |\n"

TZ = timezone(timedelta(hours=8))
T0 = datetime(2026, 11, 20, 12, 0, tzinfo=TZ)
SRC = "docs/03_testing/contracts/TCS-WorkProgress-20261119.md:277"
RV_CHECK = {"realverify": "RV-L1"}
OK_PACE = throttle.Pace(True, 2, {"session": "free", "five_hour": "free", "weekly_all": "free",
                                  "seven_day": "free"}, 120.0)
REAL_PACE_TEXT = (
    "現在可派 0 個 agent（硬上限 cap=1，本視窗已用 1 次）｜band=prepare｜"
    "最緊的一條＝seven_day 95% 剩 6874 分鐘\n"
    "  kind=session 7% 剩 294 分鐘 band=converge horizon=far cap=1 note=x；"
    "kind=weekly_all 95% 剩 6874 分鐘 "
    "band=prepare horizon=far cap=1；kind=five_hour 7% 剩 294 分鐘 band=free horizon=far cap=1；"
    "kind=seven_day 95% 剩 6874 分鐘 band=prepare；kind=extra_usage 0% reset 距離不明 band=free "
    "horizon=none cap=None note=missing\n")


class Clock:
    def __init__(self, at: datetime = T0) -> None:
        self.t = at

    def __call__(self) -> datetime:
        return self.t


class FakeBackend:
    """`SCH`：假排程後端。`credential` 空字串＝回讀不到憑證；`fail_after`＝第 N 次註冊後回空。"""

    name = "fake"

    def __init__(self, credential: str = "2026/11/20 12:02:00",
                 fail_after: int | None = None) -> None:
        self.credential, self.fail_after = credential, fail_after
        self.tasks: dict[str, datetime] = {}
        self.unregistered: list[str] = []
        self.registered = 0
        self.listed = 0

    def register(self, task, at, argv, cwd):
        self.registered += 1
        self.tasks[task] = at
        return "" if self.fail_after is not None and self.registered > self.fail_after \
            else self.credential

    def unregister(self, task):
        self.unregistered.append(task)
        self.tasks.pop(task, None)
        return True

    def list_tasks(self, prefix):
        self.listed += 1
        return {t: "" for t in self.tasks if t.startswith(prefix)}


class FakeRun:
    """`RUN`：假 runner。`script` 逐次回 `(rc, stdout)`；pass 時照真 realverify 往帳本追加一列。"""

    def __init__(self, root: Path, clock: Clock, script=None,
                 default=(0, "REALVERIFY_VERDICT=pass")):
        self.root, self.clock, self.script, self.default = root, clock, list(script or []), default
        self.calls: list[list[str]] = []

    def __call__(self, argv, timeout_s, env, cwd):
        self.calls.append(list(argv))
        rc, out = self.script.pop(0) if self.script else self.default
        if rc == 0 and "REALVERIFY_VERDICT=pass" in out:
            path = Path(self.root) / evidence.RV_LEDGER_REL
            path.parent.mkdir(parents=True, exist_ok=True)
            stamp = self.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(sealed_line([stamp, "RV-L1", "pass", "1", "-", "-", "5", "RV-L1"]))
        return rc, out


def make_root(**overrides) -> Path:
    root = Path(tempfile.mkdtemp(prefix="oi_drv_"))
    data = json.loads((_REPO / oi_params.PARAMS_REL).read_text(encoding="utf-8"))
    data.update(overrides)
    dest = root / oi_params.PARAMS_REL
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps(data), encoding="utf-8")
    return root


class DriverTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.params = oi_params.load(self.root)
        self.clock = Clock()
        self.backend = FakeBackend()
        self.trace = self.root / "_trace"
        patcher = mock.patch.dict(os.environ, {
            "AUTOSDD_TRACE_DIR": str(self.trace),
            "AUTOSDD_HEADLESS_AUTOSTART": "1"})  # 本族驗的是放行後的驅動；預設值另有鎖
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.root, True)

    def deps(self, **kw) -> driver_run.Deps:
        base = {"backend": self.backend, "now": self.clock, "pace": lambda _n: OK_PACE,
                "interactive": lambda _r, _n: False, "identity": lambda _p: "T0",
                "run": FakeRun(self.root, self.clock), "coverage": lambda _r: "ok",
                "case_info": lambda _c: drive.CaseInfo(wall_minutes=60), "pid": 4242}
        base.update(kw)
        return driver_run.Deps(**base)

    def open_item(self, kind="auto", check=None, minutes=0.0, **kw) -> str:
        def make(events):
            ev = {"ev": "open", "id": oi_ledger.next_id(events, T0), "by": "human", "title": "t",
                  "source": SRC, "scope": "r217", "kind": kind,
                  "ts": (T0 + timedelta(minutes=minutes - 60)).isoformat(timespec="seconds"),
                  "check": check or RV_CHECK}
            ev.update(kw)
            return [ev]
        return oi_ledger.append(self.root, make)[0]["id"]

    def drive_item(self, item_id: str, at: datetime | None = None) -> dict:
        return drive.drive_item(self.root, self.params, item_id, backend=self.backend,
                                now=self.clock(), by="human", at=at)

    def events(self, item_id: str | None = None) -> list[dict]:
        evs = oi_ledger.read_events(oi_params.ledger_path(self.root))[0]
        return [e for e in evs if item_id is None or e["id"] == item_id]

    def item(self, item_id: str) -> dict:
        return fold(self.events(), self.params, self.clock()).items[item_id]

    def advance(self, item_id: str) -> dict:
        """把時鐘撥到該列 `d.at` 之後 1 分鐘（不倒退）並回該列的 `drive` 事件。"""
        d = self.item(item_id)["drive"]
        self.clock.t = max(self.clock.t, oi_ledger.parse_ts(d["at"]) + timedelta(minutes=1))
        return d

    def fire(self, item_id: str, deps: driver_run.Deps | None = None) -> str:
        """以該列的排程工作名觸發一次 run-driver。"""
        d = self.advance(item_id)
        run = deps or self.deps()
        return driver_run.run_driver(self.root, self.params, item_id, d["task"], run)

    def evs(self, item_id: str, name: str) -> list[dict]:
        return [e for e in self.events(item_id) if e["ev"] == name]


class DriveVerbTest(DriverTestCase):
    def test_empty_credential_means_no_drive_event_and_task_revoked(self):  # AT-WP-10／MU-WP-05
        self.backend.credential = ""
        item_id = self.open_item()
        with self.assertRaises(drive.DriveFailed):
            self.drive_item(item_id)
        self.assertEqual(self.evs(item_id, "drive"), [])
        self.assertEqual(len(self.backend.unregistered), 1)
        self.assertEqual(self.backend.tasks, {})

    def test_success_records_raw_credential_and_task_name(self):  # REQ-WP-10
        item_id = self.open_item()
        ev = self.drive_item(item_id)
        self.assertEqual(ev["credential"], self.backend.credential)
        self.assertTrue(ev["task"].startswith(self.params["task_prefix"] + item_id + "_"))
        self.assertGreaterEqual(oi_ledger.parse_ts(ev["at"]), T0 + timedelta(minutes=2))

    def test_redrive_unregisters_the_previous_task(self):
        item_id = self.open_item()
        first = self.drive_item(item_id)
        self.clock.t = T0 + timedelta(minutes=30)
        second = self.drive_item(item_id)
        self.assertNotEqual(first["task"], second["task"])
        self.assertIn(first["task"], self.backend.unregistered)

    def test_terminal_human_and_escalated_items_are_rejected(self):
        human = self.open_item("human", why_not_auto="只能由掌舵者目視畫面", check=None,
                               human_reason="eyes")
        with self.assertRaises(oi_ledger.Reject):
            self.drive_item(human)
        self.assertEqual(self.backend.registered, 0)

    def test_thirty_drives_are_staggered(self):  # AT-WP-55／MU-WP-14
        ids = [self.open_item(minutes=i / 60) for i in range(30)]
        ats = sorted(oi_ledger.parse_ts(self.drive_item(i)["at"]) for i in ids)
        gaps = [(b - a).total_seconds() / 60 for a, b in zip(ats, ats[1:], strict=False)]
        self.assertGreaterEqual(min(gaps), self.params["stagger_minutes"])

    def test_observe_is_driven_at_its_due_time(self):
        due = (T0 + timedelta(hours=5)).isoformat(timespec="seconds")
        check = {"argv": ["python", "-c", "1"], "pass": "rc0"}
        item_id = self.open_item("observe", check=check, due=due)
        at = oi_ledger.parse_ts(self.drive_item(item_id)["at"])
        self.assertEqual(at, T0 + timedelta(hours=5))

    def test_pick_slot_is_bounded_and_finds_first_gap(self):
        taken = [T0 + timedelta(minutes=m) for m in (0, 10, 20)]
        self.assertEqual(throttle.pick_slot(T0, taken, 10), T0 + timedelta(minutes=30))
        self.assertEqual(throttle.pick_slot(T0 + timedelta(minutes=45), taken, 10),
                         T0 + timedelta(minutes=45))


class SchedCacheTest(DriverTestCase):
    def test_cache_gives_exists_missing_and_unknown_when_stale(self):  # AT-WP-04
        item_id = self.open_item()
        ev = self.drive_item(item_id, at=T0 + timedelta(minutes=60))
        before = T0 + timedelta(minutes=1)
        schedcache.refresh(self.params, self.backend, before)
        fresh = fold(self.events(), self.params, before, schedcache.exists_fn(self.params, before))
        self.assertFalse(fresh.items[item_id]["undriven"])
        self.backend.tasks.pop(ev["task"])
        schedcache.refresh(self.params, self.backend, before)
        gone = fold(self.events(), self.params, before, schedcache.exists_fn(self.params, before))
        self.assertEqual(gone.items[item_id]["undriven_reason"], "scheduled_task_missing")
        stale_at = before + timedelta(seconds=self.params["sched_cache_ttl_seconds"] + 5)
        lookup = schedcache.exists_fn(self.params, stale_at)
        unknown = fold(self.events(), self.params, stale_at, lookup)
        self.assertFalse(unknown.items[item_id]["undriven"])  # 快取過期＝量不到＝依帳本視為有效

    def test_drive_syncs_a_valid_cache_so_the_new_task_is_not_judged_missing(self):
        """tools/lib/openitems/drive.py＋schedcache.py：登記前拍的快取（TTL 內、不含新工作）不得讓
        剛登記成功的排程被完成閘判 `scheduled_task_missing`（2026-11-22 真實推回的成因）。"""
        schedcache.refresh(self.params, self.backend, T0)  # 登記前拍的快取：空
        item_id = self.open_item()
        ev = self.drive_item(item_id, at=T0 + timedelta(minutes=60))
        got = fold(self.events(), self.params, T0, schedcache.exists_fn(self.params, T0))
        self.assertFalse(got.items[item_id]["undriven"], got.items[item_id]["undriven_reason"])
        self.assertIn(ev["task"], schedcache.read(self.params, T0))

    def test_redrive_drops_the_superseded_task_from_the_cache(self):
        item_id = self.open_item()
        first = self.drive_item(item_id, at=T0 + timedelta(minutes=60))
        schedcache.refresh(self.params, self.backend, T0)
        second = self.drive_item(item_id, at=T0 + timedelta(minutes=120))
        tasks = schedcache.read(self.params, T0)
        self.assertIn(second["task"], tasks)
        self.assertNotIn(first["task"], tasks)

    def test_without_a_usable_cache_drive_neither_creates_nor_extends_one(self):
        """量不到 ≠ 存在：沒檔不憑空造快取；逾 TTL 的舊快取原樣保留、不延長壽命。"""
        item_id = self.open_item()
        self.drive_item(item_id, at=T0 + timedelta(minutes=60))
        self.assertFalse(schedcache.cache_path().exists())
        old = {"at": (T0 - timedelta(seconds=self.params["sched_cache_ttl_seconds"] + 60))
               .isoformat(timespec="seconds"), "platform": "fake",
               "prefix": self.params["task_prefix"], "tasks": {}}
        schedcache.cache_path().parent.mkdir(parents=True, exist_ok=True)
        schedcache.cache_path().write_text(json.dumps(old), encoding="utf-8")
        before = schedcache.cache_path().read_bytes()
        self.drive_item(self.open_item(), at=T0 + timedelta(minutes=90))
        self.assertEqual(schedcache.cache_path().read_bytes(), before)
        self.assertIsNone(schedcache.read(self.params, T0))

    def test_cache_of_another_platform_is_not_touched(self):
        schedcache.refresh(self.params, types.SimpleNamespace(
            name="other", list_tasks=lambda _p: {}), T0)
        before = schedcache.cache_path().read_bytes()
        self.drive_item(self.open_item(), at=T0 + timedelta(minutes=60))
        self.assertEqual(schedcache.cache_path().read_bytes(), before)

    def test_failed_enumeration_keeps_the_old_cache(self):
        schedcache.refresh(self.params, self.backend, T0)
        blind = types.SimpleNamespace(name="x", list_tasks=lambda _p: None)
        self.assertIsNone(schedcache.refresh(self.params, blind, T0 + timedelta(minutes=1)))
        self.assertEqual(schedcache.read(self.params, T0 + timedelta(minutes=2)), {})

    def test_after_trigger_empty_next_run_time_does_not_change_the_verdict(self):  # AT-WP-50／51
        item_id = self.open_item()
        ev = self.drive_item(item_id)
        at = oi_ledger.parse_ts(ev["at"])
        cache = {"at": (at + timedelta(minutes=14)).isoformat(), "platform": "x",
                 "prefix": self.params["task_prefix"], "tasks": {ev["task"]: ""}}
        path = schedcache.cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache), encoding="utf-8")
        for minutes, undriven in ((14, False), (16, True)):
            now = at + timedelta(minutes=minutes)
            cache["at"] = now.isoformat()
            path.write_text(json.dumps(cache), encoding="utf-8")
            got = fold(self.events(), self.params, now, schedcache.exists_fn(self.params, now))
            self.assertEqual(got.items[item_id]["undriven"], undriven)

    def test_list_verify_enumerates_exactly_once_for_any_row_count(self):  # AT-WP-57（列舉面）
        for _ in range(5):
            self.drive_item(self.open_item())
        schedcache.refresh(self.params, self.backend, T0)
        self.assertEqual(self.backend.listed, 1)


class RunDriverTest(DriverTestCase):
    def test_start_event_precedes_everything_with_budget(self):  # AT-WP-29／REQ-WP-08
        item_id = self.open_item()
        d = self.drive_item(item_id)
        deps = self.deps(case_info=lambda _c: drive.CaseInfo(long=True, wall_minutes=180))
        self.fire(item_id, deps)
        start = self.evs(item_id, "start")[0]
        self.assertEqual(start["budget_minutes"], 195)
        self.assertEqual(start["drive_seq"], self.item(item_id)["drive"]["seq"])
        self.assertEqual(d["task"], self.item(item_id)["drive"]["task"])
        self.assertEqual([e["ev"] for e in self.events(item_id)][:3], ["open", "drive", "start"])

    def test_observe_budget_is_the_observe_timeout(self):
        item_id = self.open_item("observe", check={"argv": ["python", "-c", "1"], "pass": "rc0"},
                                 due=T0.isoformat(timespec="seconds"))
        self.drive_item(item_id)
        self.fire(item_id)
        self.assertEqual(self.evs(item_id, "start")[0]["budget_minutes"],
                         self.params["observe_timeout_minutes"])

    def test_pass_writes_attempt_and_close_with_ledger_coordinate(self):  # AT-WP-12
        item_id = self.open_item()
        task = self.drive_item(item_id)["task"]
        line = self.fire(item_id)
        self.assertTrue(line.startswith(f"OPENITEMS_DRIVER=pass id={item_id} n=1"))
        self.assertEqual(self.item(item_id)["state"], "closed")
        self.assertIn("RealVerify_Result_Ledger.md", self.evs(item_id, "close")[0]["evidence"])
        self.assertIn(task, self.backend.unregistered)

    def test_closed_item_is_a_noop_that_deletes_its_task(self):  # AT-WP-11
        item_id = self.open_item()
        task = self.drive_item(item_id)["task"]
        self.fire(item_id)
        self.backend.unregistered.clear()
        line = driver_run.run_driver(self.root, self.params, item_id, task, self.deps())
        self.assertTrue(line.startswith(f"OPENITEMS_DRIVER=noop id={item_id}"))
        self.assertEqual(self.backend.unregistered, [task])

    def test_fail_redrives_after_retry_backoff_then_escalates(self):  # AT-WP-13／06
        item_id = self.open_item()
        self.drive_item(item_id)
        fail = (1, "REALVERIFY_VERDICT=fail")
        deps = self.deps(run=FakeRun(self.root, self.clock, [fail, fail]))
        first = self.fire(item_id, deps)
        self.assertIn("OPENITEMS_DRIVER=fail", first)
        redrive = self.item(item_id)["drive"]
        self.assertGreaterEqual(oi_ledger.parse_ts(redrive["at"]) - self.clock(),
                                timedelta(minutes=self.params["retry_backoff_minutes"] - 1))
        second = self.fire(item_id, deps)
        self.assertIn("OPENITEMS_DRIVER=escalated", second)
        self.assertEqual(self.item(item_id)["state"], "escalated")
        self.assertEqual(len(self.evs(item_id, "drive")), 2)  # 第 2 次後不再寫 drive

    def test_redrive_failure_says_so_and_item_turns_undriven(self):  # AT-WP-66(c)／MU-WP-17
        item_id = self.open_item()
        self.backend.fail_after = 1
        self.drive_item(item_id)
        deps = self.deps(run=FakeRun(self.root, self.clock, [(1, "REALVERIFY_VERDICT=fail")]))
        line = self.fire(item_id, deps)
        self.assertIn("redrive=failed", line)
        self.assertEqual(len(self.evs(item_id, "drive")), 1)
        later = self.clock() + timedelta(minutes=self.params["followup_grace_minutes"] + 1)
        self.assertTrue(fold(self.events(), self.params, later).items[item_id]["undriven"])

    def test_coverage_failure_is_loud_but_does_not_change_the_verdict(self):  # AT-WP-95(d)
        item_id = self.open_item()
        self.drive_item(item_id)
        line = self.fire(item_id, self.deps(coverage=lambda _r: "failed"))
        self.assertIn("OPENITEMS_DRIVER=pass", line)
        self.assertIn("coverage=failed", line)
        self.assertEqual(self.item(item_id)["state"], "closed")

    def test_observe_argv_rule_match_closes_and_mismatch_fails(self):  # AT-WP-16
        for rule, run, state in (("regex:HELLO", (0, "say HELLO"), "closed"),
                                 ("regex:HELLO", (0, "nope"), "driven")):
            item_id = self.open_item("observe", check={"argv": ["python", "-c", "1"], "pass": rule},
                                     due=self.clock().isoformat(timespec="seconds"))
            self.drive_item(item_id)
            self.fire(item_id, self.deps(run=FakeRun(self.root, self.clock, [run])))
            self.assertEqual(self.item(item_id)["state"], state)

    def test_realverify_pass_without_ledger_row_in_the_real_repo_root_is_not_a_pass(self):
        item_id = self.open_item()
        self.drive_item(item_id)
        # 帳本不在本根、本根又不是真 repo：退認 stdout 末行，證據字串誠實標出「本根帳本未更新」
        silent = lambda argv, t, e, c: (0, "REALVERIFY_VERDICT=pass")  # noqa: E731
        self.fire(item_id, self.deps(run=silent))
        self.assertIn("本根帳本未更新", self.evs(item_id, "close")[0]["evidence"])

    def test_item_driven_by_a_newer_task_makes_the_old_task_a_stale_noop(self):
        item_id = self.open_item()
        old = self.drive_item(item_id)["task"]
        self.clock.t += timedelta(minutes=30)
        self.drive_item(item_id)
        line = driver_run.run_driver(self.root, self.params, item_id, old, self.deps())
        self.assertIn("OPENITEMS_DRIVER=noop", line)
        self.assertEqual(self.evs(item_id, "start"), [])

    def test_stale_pass_failure_does_not_swallow_the_drive(self):
        item_id = self.open_item()
        self.drive_item(item_id)

        def boom(*_a):
            raise RuntimeError("scan down")
        self.assertIn("OPENITEMS_DRIVER=pass", self.fire(item_id, self.deps(stale=boom)))


class YieldAndQuotaTest(DriverTestCase):
    def test_interactive_three_minutes_ago_defers_without_an_attempt(self):  # AT-WP-14
        projects = self.root / "projects"
        projects.mkdir()
        item_id = self.open_item()
        self.drive_item(item_id)
        d = self.advance(item_id)
        seen = self.clock().astimezone(UTC) - timedelta(minutes=3)
        transcript = projects / "s1.jsonl"
        record = {"type": "user", "origin": {"kind": "human"}, "message": {"content": "hi"},
                  "timestamp": seen.isoformat().replace("+00:00", "Z")}  # D2：只認真人提示
        transcript.write_text(json.dumps(record) + "\n", encoding="utf-8")
        os.utime(transcript, (seen.timestamp(), seen.timestamp()))  # 假時鐘下 mtime 預篩也要對得上
        deps = self.deps(interactive=lambda r, n: throttle.interactive_active(r, n, projects))
        line = driver_run.run_driver(self.root, self.params, item_id, d["task"], deps)
        att = self.evs(item_id, "attempt")[0]
        self.assertEqual((att["result"], att["reason"]), ("deferred", "interactive"))
        self.assertIn("reason=interactive", line)
        self.assertEqual(self.item(item_id)["attempts"], 0)

    def test_old_interactive_activity_does_not_yield(self):
        projects = self.root / "projects"
        projects.mkdir()
        stamp = self.clock().astimezone(UTC) - timedelta(minutes=40)
        transcript = projects / "s1.jsonl"
        record = {"type": "user", "origin": {"kind": "human"}, "message": {"content": "hi"},
                  "timestamp": stamp.isoformat().replace("+00:00", "Z")}
        transcript.write_text(json.dumps(record) + "\n", encoding="utf-8")
        now_ts = self.clock().timestamp()
        os.utime(transcript, (now_ts, now_ts))  # mtime 新、記錄舊
        self.assertFalse(throttle.interactive_active(self.root, self.clock(), projects))

    def test_six_interactive_deferrals_escalate_with_zero_attempts(self):  # AT-WP-07／AT-WP-69 後半
        item_id = self.open_item()
        self.drive_item(item_id)
        deps = self.deps(interactive=lambda _r, _n: True)
        for _ in range(self.params["max_deferrals"]):
            self.fire(item_id, deps)
        self.assertEqual(self.item(item_id)["state"], "escalated")
        self.assertEqual(self.item(item_id)["attempts"], 0)

    def test_converge_band_defers_quota_and_redrives_after_reset(self):  # AT-WP-15
        item_id = self.open_item()
        self.drive_item(item_id)
        hot = throttle.Pace(True, 2, {**OK_PACE.bands, "session": "converge"}, 40.0)
        self.fire(item_id, self.deps(pace=lambda _n: hot))
        self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "quota")
        self.assertGreaterEqual(oi_ledger.parse_ts(self.item(item_id)["drive"]["at"]),
                                self.clock() + timedelta(minutes=40))
        self.assertEqual(self.item(item_id)["deferrals"], 0)

    def test_three_quota_failure_shapes_all_defer_and_never_run(self):  # AT-WP-56
        shapes = (throttle.Pace(True, 2, {**OK_PACE.bands, "weekly_all": "converge"}, 120.0),
                  throttle.Pace(True, 0, OK_PACE.bands, 120.0),
                  throttle.Pace(False, reason="pace_rc"))
        for pace in shapes:
            item_id = self.open_item()
            self.drive_item(item_id)
            runner = FakeRun(self.root, self.clock)
            self.fire(item_id, self.deps(pace=lambda _n, p=pace: p, run=runner))
            self.assertEqual(runner.calls, [])
            self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "quota")

    def test_unreadable_pace_redrives_after_retry_backoff(self):
        item_id = self.open_item()
        self.drive_item(item_id)
        self.fire(item_id, self.deps(pace=lambda _n: throttle.Pace(False, reason="pace_rc")))
        gap = oi_ledger.parse_ts(self.item(item_id)["drive"]["at"]) - self.clock()
        self.assertGreaterEqual(gap, timedelta(minutes=self.params["retry_backoff_minutes"] - 1))

    def test_quota_defer_records_the_named_detail_and_keeps_reason_quota(self):  # AT-WP-102(h)
        for why in ("token-expired", "pace-rc", "http-401"):
            item_id = self.open_item()
            self.drive_item(item_id)
            self.fire(item_id, self.deps(pace=lambda _n, w=why: throttle.Pace(False, reason=w)))
            attempt = self.evs(item_id, "attempt")[0]
            self.assertEqual((attempt["reason"], attempt["detail"]), ("quota", why))

    def test_429_redrive_is_not_earlier_than_the_server_resume_time(self):  # AT-WP-102(g)
        item_id = self.open_item()
        self.drive_item(item_id)
        resume = self.clock() + timedelta(minutes=self.params["retry_backoff_minutes"] + 30)
        blind = throttle.Pace(False, reason="http-429-unmeasured", retry_at=resume)
        self.fire(item_id, self.deps(pace=lambda _n: blind))
        self.assertGreaterEqual(oi_ledger.parse_ts(self.item(item_id)["drive"]["at"]), resume)

    def test_parse_pace_reads_the_real_report_shape(self):
        pace = throttle.parse_pace(REAL_PACE_TEXT, T0)
        self.assertTrue(pace.ok)
        self.assertEqual((pace.dispatchable, pace.short_reset_min), (0, 294.0))
        self.assertEqual(pace.bands["session"], "converge")
        self.assertNotIn("extra_usage", pace.bands)
        self.assertTrue(pace.deferral())
        self.assertFalse(throttle.parse_pace("亂碼", T0).ok)


class LockTest(DriverTestCase):
    def hold(self, pid: int, budget: int = 60, started: datetime | None = None,
             lane="normal") -> None:
        path = throttle.oi_dir() / throttle.LOCK_FILES[lane]
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {"pid": pid, "proc_start": "T0", "id": "OI-X", "budget_minutes": budget,
                "started_at": (started or self.clock()).isoformat()}
        path.write_text(json.dumps(body), encoding="utf-8")

    def test_alive_holder_blocks_dead_or_overbudget_holder_is_taken_over(self):  # AT-WP-53
        alive = lambda _p: "T0"  # noqa: E731
        dead = lambda _p: None  # noqa: E731
        self.hold(999)
        got = throttle.acquire("normal", "OI-A", 60, self.clock(), identity=alive, pid=1)
        self.assertFalse(got)
        self.assertTrue(throttle.acquire("normal", "OI-A", 60, self.clock(), identity=dead, pid=1))
        throttle.release("normal", 1)
        self.hold(999, budget=30)
        later = self.clock() + timedelta(minutes=31)
        self.assertTrue(throttle.acquire("normal", "OI-A", 60, later, identity=alive, pid=1))
        throttle.release("normal", 1)
        throttle.release("normal", 1)
        self.hold(999)  # pid 被別的行程重用：建立時間對不上 ⇒ 不是原持有者 ⇒ 接手
        self.assertTrue(throttle.acquire("normal", "OI-A", 60, self.clock(),
                                         identity=lambda p: "T0" if p == 1 else "reused", pid=1))

    def test_busy_defers_without_touching_attempts_or_deferrals(self):  # AT-WP-53
        item_id = self.open_item()
        self.drive_item(item_id)
        self.hold(999)
        self.fire(item_id)
        att = self.evs(item_id, "attempt")[0]
        self.assertEqual(att["reason"], "busy")
        got = self.item(item_id)
        self.assertEqual((got["attempts"], got["deferrals"]), (0, 0))

    def test_soak_lane_does_not_take_the_normal_lock_or_a_window_slot(self):  # REQ-WP-97
        item_id = self.open_item()
        self.drive_item(item_id)
        self.hold(999)  # 一般鎖被別人持有
        for _ in range(3):
            throttle.record_run(self.clock(), "OI-other")  # 本窗名額也滿了
        deps = self.deps(case_info=lambda _c: drive.CaseInfo(kind="soak", wall_minutes=600))
        self.assertIn("OPENITEMS_DRIVER=pass", self.fire(item_id, deps))
        self.assertEqual(throttle.runs_in_window(T0 - timedelta(days=1)), 3)  # soak 不記每窗次數

    def test_lock_is_released_after_the_run_even_on_defer(self):
        item_id = self.open_item()
        self.drive_item(item_id)
        self.fire(item_id, self.deps(pace=lambda _n: throttle.Pace(False, reason="pace_rc")))
        self.assertFalse((throttle.oi_dir() / "driver.lock").exists())

    def test_real_processes_exclude_each_other_and_a_killed_holder_is_taken_over(self):
        from _platform_helpers import spawn_stdlib_sleeper  # noqa: PLC0415

        child = spawn_stdlib_sleeper(60)  # 基底直譯器＋握手（OI-20261209-013）
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.kill)
        self.assertIsNotNone(throttle.proc_identity(os.getpid()))
        self.assertIsNone(throttle.proc_identity(2**30))
        now = datetime.now().astimezone()
        self.assertTrue(throttle.acquire("normal", "OI-A", 60, now, pid=child.pid))
        self.assertFalse(throttle.acquire("normal", "OI-B", 60, now))
        child.kill()
        wait_for_exit(child)
        self.assertTrue(throttle.acquire("normal", "OI-B", 60, now))
        throttle.release("normal")


class WindowCapTest(DriverTestCase):
    def test_full_window_defers_window_cap_after_observed_reset(self):  # AT-WP-54
        item_id = self.open_item()
        self.drive_item(item_id)
        d = self.item(item_id)["drive"]
        self.clock.t = oi_ledger.parse_ts(d["at"]) + timedelta(minutes=1)
        for _ in range(2):
            throttle.record_run(self.clock() - timedelta(minutes=10), "OI-other")
        pace = throttle.Pace(True, 2, OK_PACE.bands, 50.0)
        deps = self.deps(pace=lambda _n: pace)
        driver_run.run_driver(self.root, self.params, item_id, d["task"], deps)
        self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "window_cap")
        self.assertGreaterEqual(oi_ledger.parse_ts(self.item(item_id)["drive"]["at"]),
                                self.clock() + timedelta(minutes=50))

    def test_unobserved_reset_uses_rolling_window_and_retry_backoff(self):  # AT-WP-54
        item_id = self.open_item()
        self.drive_item(item_id)
        d = self.item(item_id)["drive"]
        self.clock.t = oi_ledger.parse_ts(d["at"]) + timedelta(minutes=1)
        for _ in range(2):
            throttle.record_run(self.clock() - timedelta(minutes=10), "OI-other")
        blind = throttle.Pace(False, reason="pace_rc")
        deps = self.deps(pace=lambda _n: blind)
        driver_run.run_driver(self.root, self.params, item_id, d["task"], deps)
        self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "window_cap")
        gap = oi_ledger.parse_ts(self.item(item_id)["drive"]["at"]) - self.clock()
        self.assertGreaterEqual(gap, timedelta(minutes=self.params["retry_backoff_minutes"] - 1))
        start, end = throttle.window(self.clock(), None, self.params)
        span = timedelta(minutes=self.params["cap_window_minutes"])
        self.assertEqual((self.clock() - start, end), (span, None))

    def test_window_shorter_than_time_to_reset_still_contains_now(self):  # RV-WP47 14:36
        # cap_window 60 分、reset 遠在 206 分後：舊碼窗＝(reset−60, reset) 不含 now，名額恆空
        self.params["cap_window_minutes"] = 60
        item_id = self.open_item()
        self.drive_item(item_id)
        d = self.item(item_id)["drive"]
        self.clock.t = oi_ledger.parse_ts(d["at"]) + timedelta(minutes=1)
        for back in (6, 4):
            throttle.record_run(self.clock() - timedelta(minutes=back), "OI-other")
        pace = throttle.Pace(True, 2, OK_PACE.bands, 206.0)
        driver_run.run_driver(self.root, self.params, item_id, d["task"],
                              self.deps(pace=lambda _n: pace))
        self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "window_cap")
        start, end = throttle.window(self.clock(), self.clock() + timedelta(minutes=206),
                                     self.params)
        self.assertEqual((start, end), (self.clock() - timedelta(minutes=34),
                                        self.clock() + timedelta(minutes=26)))
        redo = oi_ledger.parse_ts(self.item(item_id)["drive"]["at"])  # 重排＝下一窗起點
        self.assertGreaterEqual(redo, end)
        self.assertLess(redo, self.clock() + timedelta(minutes=206))

    def test_older_queued_item_keeps_the_last_slot_over_a_newer_one(self):  # AT-WP-68／MU-WP-19
        old = self.open_item(minutes=0)
        new = self.open_item(minutes=1)
        self.drive_item(old, at=T0 + timedelta(minutes=60))
        self.drive_item(new, at=T0 + timedelta(minutes=30))
        throttle.record_run(T0 + timedelta(minutes=5), "OI-other")  # 本窗已用 1、名額剩 1
        self.clock.t = T0 + timedelta(minutes=31)
        self.fire(new)
        self.assertEqual(self.evs(new, "attempt")[0]["reason"], "window_cap")
        self.clock.t = T0 + timedelta(minutes=61)
        self.fire(old)
        self.assertEqual(self.evs(old, "attempt")[0]["result"], "pass")

    def test_only_interactive_deferrals_are_spent(self):  # AT-WP-69／MU-WP-18
        item_id = self.open_item()
        self.drive_item(item_id)
        hot = throttle.Pace(False, reason="pace_rc")
        for _ in range(10):  # quota
            self.fire(item_id, self.deps(pace=lambda _n: hot))
        for _ in range(10):  # window_cap（滾動窗內塞滿 2 次；先撥時鐘再記，名額才落在當窗）
            self.advance(item_id)
            for _i in range(2):
                throttle.record_run(self.clock(), "OI-other")
            self.fire(item_id, self.deps(pace=lambda _n: hot))
        throttle_lock = throttle.oi_dir() / "driver.lock"
        for _ in range(10):  # busy
            body = {"pid": 999, "proc_start": "T0", "id": "OI-X", "budget_minutes": 99999,
                    "started_at": self.clock().isoformat()}
            throttle_lock.write_text(json.dumps(body), encoding="utf-8")
            self.fire(item_id)
        throttle_lock.unlink()
        got = self.item(item_id)
        self.assertEqual((got["state"], got["deferrals"], got["attempts"]), ("driven", 0, 0))
        reasons = [e["reason"] for e in self.evs(item_id, "attempt")]
        tally = tuple(reasons.count(r) for r in ("quota", "window_cap", "busy"))
        self.assertEqual(tally, (10, 10, 10))
        interactive = self.deps(interactive=lambda _r, _n: True)
        last = self.params["max_deferrals"] - 1
        for i in range(last):
            self.assertNotEqual(self.item(item_id)["state"], "escalated", f"第 {i} 次不該已升級")
            self.fire(item_id, interactive)
        self.fire(item_id, self.deps(pace=lambda _n: hot))  # deferrals 已是上限−1：quota 不得升級
        got = self.item(item_id)
        self.assertEqual((got["state"], got["deferrals"]), ("driven", last))
        self.fire(item_id, interactive)
        self.assertEqual(self.item(item_id)["state"], "escalated")


class FifoSimulationTest(DriverTestCase):
    def test_thirty_rows_over_fifteen_windows_run_two_per_window_oldest_first(self):  # AT-WP-67
        ids = [self.open_item(minutes=i / 60) for i in range(30)]
        for item_id in ids:
            self.drive_item(item_id)
        span = self.params["cap_window_minutes"]
        run_log: list[tuple[int, str]] = []

        def pace_now(now: datetime) -> throttle.Pace:
            into = (now - T0).total_seconds() / 60 % span
            return throttle.Pace(True, 2, OK_PACE.bands, span - into)
        for _ in range(400):
            folded = fold(self.events(), self.params, self.clock())
            live = [i for i in folded.items.values() if i["state"] == "driven"]
            if not live:
                break
            nxt = min(live, key=lambda i: oi_ledger.parse_ts(i["drive"]["at"]))
            self.clock.t = max(self.clock(), oi_ledger.parse_ts(nxt["drive"]["at"]))
            window_no = int((self.clock() - T0).total_seconds() // 60 // span)
            deps = self.deps(pace=pace_now)
            task = nxt["drive"]["task"]
            line = driver_run.run_driver(self.root, self.params, nxt["id"], task, deps)
            if "OPENITEMS_DRIVER=pass" in line:
                run_log.append((window_no, nxt["id"]))
        final = fold(self.events(), self.params, self.clock()).items
        self.assertTrue(all(i["state"] == "closed" for i in final.values()))
        self.assertEqual(sum(1 for i in final.values() if i["state"] == "escalated"), 0)
        self.assertTrue(all(i["deferrals"] == 0 for i in final.values()))
        by_window: dict[int, list[str]] = {}
        for window_no, item_id in run_log:
            by_window.setdefault(window_no, []).append(item_id)
        self.assertEqual(sorted(by_window), list(range(15)))
        self.assertTrue(all(len(v) == 2 for v in by_window.values()))
        self.assertEqual([i for w in sorted(by_window) for i in by_window[w]], ids)  # 排隊鍵順序


class StalePassTest(DriverTestCase):
    def registry(self, sources=("tools/x.py",)):
        mod = types.ModuleType("oi_fake_family")
        mod.SOURCES = sources
        sys.modules["oi_fake_family"] = mod
        self.addCleanup(sys.modules.pop, "oi_fake_family", None)

        def fn(_ctx):
            return None
        fn.__module__ = "oi_fake_family"
        return {"RV-F1": types.SimpleNamespace(family="fam", fn=fn, long=False)}

    def write_pass(self, when: datetime) -> None:
        path = self.root / evidence.RV_LEDGER_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        path.write_text(sealed_line([stamp, "family=fam", "pass", "1", "-", "-", "5", "-"]),
                        encoding="utf-8")

    def scan(self, src_time: datetime) -> list[str]:
        return drive.stale_pass(self.root, self.params, self.clock(), registry=self.registry(),
                                git_time=lambda _r, _s: src_time)

    def test_newer_source_than_last_pass_opens_one_row_and_never_reopens(self):  # AT-WP-19／52(d)
        self.write_pass(T0 - timedelta(days=1))
        self.assertEqual(len(self.scan(T0 - timedelta(hours=1))), 1)
        for _ in range(3):
            self.assertEqual(self.scan(T0 - timedelta(hours=1)), [])
        self.assertEqual(len([e for e in self.events() if e["ev"] == "open"]), 1)

    def test_source_older_than_last_pass_opens_nothing(self):
        self.write_pass(T0)
        self.assertEqual(self.scan(T0 - timedelta(hours=1)), [])

    def test_escalated_family_reopens_only_after_a_newer_commit(self):  # AT-WP-52(a)(b)
        self.write_pass(T0 - timedelta(days=2))
        (first,) = self.scan(T0 - timedelta(days=1))
        self.drive_item(first)
        # 升級戳必須晚於該列既有事件（drive 事件的 ts 取牆鐘）：寫死 T0 會在牆鐘超過 T0 後讓 fold 把
        # 升級排到 drive 之前，列又回到 driven（時間炸彈；2026-11-21 牆鐘過 T0 後首次轉紅）
        esc_at = max(oi_ledger.parse_ts(e["ts"]) for e in self.events(first)) + timedelta(seconds=1)
        stamp = esc_at.isoformat(timespec="seconds")
        oi_ledger.append(self.root, lambda _e: [{"ev": "escalate", "id": first, "by": "human",
                                                "reason": "x", "ts": stamp}])
        self.assertEqual(self.scan(esc_at - timedelta(hours=1)), [])
        self.assertEqual(len(self.scan(esc_at + timedelta(hours=1))), 1)

    def test_human_listed_family_stays_quiet_without_new_commit(self):  # AT-WP-52(c)
        self.write_pass(T0 - timedelta(days=2))
        (first,) = self.scan(T0 - timedelta(days=1))
        oi_ledger.append(self.root, lambda _e: [{"ev": "convert", "id": first, "by": "human",
                                                "kind": "human", "why": "只能掌舵者目視畫面",
                                                "human_reason": "eyes",
                                                "ts": T0.isoformat(timespec="seconds")}])
        self.assertEqual(self.scan(T0 - timedelta(hours=1)), [])

    def test_family_without_declared_sources_is_never_opened(self):
        self.write_pass(T0 - timedelta(days=1))
        got = drive.stale_pass(self.root, self.params, T0, registry=self.registry(sources=()),
                               git_time=lambda _r, _s: T0)
        self.assertEqual(got, [])


class CaseInfoTest(unittest.TestCase):
    def test_declared_wall_wins_and_long_default_is_180(self):
        mod = types.ModuleType("oi_fake_case")
        mod.KIND, mod.MIN_WALL_SECONDS, mod.SOURCES = "soak", 21600, ("a.py",)
        sys.modules["oi_fake_case"] = mod
        self.addCleanup(sys.modules.pop, "oi_fake_case", None)

        def fn(_c):
            return None
        fn.__module__ = "oi_fake_case"
        reg = {"RV-S": types.SimpleNamespace(family="f", fn=fn, long=True),
               "RV-L": types.SimpleNamespace(family="f", fn=lambda _c: None, long=True)}
        info = drive.case_info("RV-S", reg)
        self.assertEqual((info.kind, info.wall_minutes, info.sources), ("soak", 360, ("a.py",)))
        self.assertEqual(drive.case_info("RV-L", reg).wall_minutes, 180)
        self.assertEqual(drive.case_info("RV-nope", reg), drive.CaseInfo())


LONG = {"kind": "long", "min_wall": 600, "designed": None, "asserts": ()}
S0 = datetime(2026, 12, 1, tzinfo=UTC)


def _stamp(sec: float) -> str:
    return (S0 + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chain(*, by_att="driver:t", by_start="driver:t", pid=1, proc="T", cred="c", attempt=True):
    """合成 OIR：drive → start(S0) → attempt(S0+720s)，引帳列 `_stamp(700)`。"""
    ev = [{"ev": "drive", "id": "OI-1", "seq": 1, "by": "human", "ts": _stamp(-60),
           "task": "t", "credential": cred, "at": _stamp(0)},
          {"ev": "start", "id": "OI-1", "seq": 2, "by": by_start, "ts": _stamp(0), "drive_seq": 1,
           "pid": pid, "proc_start": proc, "budget_minutes": 60}]
    if attempt:
        ev.append({"ev": "attempt", "id": "OI-1", "seq": 3, "by": by_att, "ts": _stamp(720),
                   "n": 1, "drive_seq": 1, "result": "pass", "evidence": f"x {_stamp(700)} RV-X"})
    return ev


def _row(cid="RV-X", secs=600.0, result="pass", failed="-", evid="-", at=700):
    return cl.Row(_stamp(at), S0 + timedelta(seconds=at), cid, result,
                  frozenset(failed.split(",")) - {"-"}, evid, secs, frozenset({cid}), True)


class DriverIdentityJudgeTest(unittest.TestCase):
    """REQ-WP-106／AT-WP-100：對帳要驅動器身分（`by`／pid／proc_start／credential）。"""

    def verdict(self, **kw):
        return cl.judge("RV-X", [_row()], LONG, _chain(**kw))

    def test_full_driver_chain_passes(self):  # (d)
        self.assertEqual(self.verdict()["result"], "pass")

    def test_attempt_by_human_or_sid_is_not_a_pass(self):  # (a)
        for who in ("human", "sid:abc"):
            with self.subTest(who=who):
                got = self.verdict(by_att=who)
                self.assertEqual(got["result"], "fail")
                self.assertIn("attempt.by", got["reason"])

    def test_start_without_pid_or_proc_start_is_not_a_pass(self):  # (b)
        for kw, miss in (({"pid": 0}, "pid"), ({"proc": ""}, "proc_start")):
            with self.subTest(miss=miss):
                got = self.verdict(**kw)
                self.assertEqual(got["result"], "fail")
                self.assertIn(miss, got["reason"])

    def test_drive_without_scheduler_credential_is_not_a_pass(self):  # (c)
        for cred in ("", "  ", None):
            with self.subTest(cred=cred):
                got = self.verdict(cred=cred)
                self.assertEqual(got["result"], "fail")
                self.assertIn("credential", got["reason"])

    def test_driver_start_but_manual_attempt_is_not_a_pass(self):  # (e)
        got = self.verdict(by_att="human")
        self.assertIn("attempt.by", got["reason"])
        self.assertEqual(self.verdict(by_start="human", by_att="driver:t")["result"], "fail")


class AttestJudgeTest(unittest.TestCase):
    """REQ-WP-105／AT-WP-99：驅動器首次判定（尚無 attempt）以本次 start 當待寫 attempt。"""

    def test_attest_makes_the_first_judgement_pass_and_no_attest_does_not(self):
        oir = _chain(attempt=False)
        start = oir[1]
        now = S0 + timedelta(seconds=720)
        self.assertEqual(cl.judge("RV-X", [_row()], LONG, oir)["result"], "fail")
        self.assertEqual(cl.judge("RV-X", [_row()], LONG, oir, start, now)["result"], "pass")

    def test_attest_from_a_manual_start_still_fails(self):
        oir = _chain(attempt=False, by_start="human")
        got = cl.judge("RV-X", [_row()], LONG, oir, oir[1], S0 + timedelta(seconds=720))
        self.assertEqual(got["result"], "fail")


class OnlineMainRunJudgeTest(unittest.TestCase):
    """R-4.5.17-7：long 由在線主控代跑（帳列帶 `main_sid:<id>`）免 OIR；其他條件不放寬。"""

    KEY = f"{cl.main_sid_key('RV-X')}=sid-1"

    def verdict(self, meta=LONG, **kw):
        return cl.judge("RV-X", [_row(**{"evid": self.KEY, **kw})], meta, [])

    def test_long_with_main_sid_passes_without_oir(self):
        self.assertEqual(self.verdict()["result"], "pass")

    def test_long_without_it_fails_and_says_why(self):
        got = self.verdict(evid="-")
        self.assertEqual(got["result"], "fail")
        self.assertIn(cl.main_sid_key("RV-X"), got["reason"])

    def test_another_cases_identity_does_not_count(self):
        for evid in (f"{cl.main_sid_key('RV-Y')}=sid-1", "main_sid=sid-1",
                     f"{cl.main_sid_key('RV-X')}= "):
            with self.subTest(evid=evid):
                self.assertEqual(self.verdict(evid=evid)["result"], "fail")

    def test_soak_and_observe_still_need_the_driver(self):
        for meta in ({**LONG, "kind": "soak"}, {**LONG, "kind": "observe"}):
            with self.subTest(kind=meta["kind"]):
                self.assertEqual(self.verdict(meta)["result"], "fail")

    def test_other_conditions_are_unchanged(self):
        self.assertIn("MIN_WALL", self.verdict(secs=599.0)["reason"])
        self.assertIn("缺斷言鍵", self.verdict({**LONG, "asserts": ("k",)})["reason"])
        self.assertIn("waited_short", self.verdict({**LONG, "designed": 60})["reason"])

    def test_unsealed_or_tampered_row_does_not_count(self):
        cells = [_stamp(700), "RV-X", "pass", "1", "-", self.KEY, "600", "RV-X"]
        sealed = sealed_line(cells)
        self.assertEqual(cl.judge("RV-X", cl.parse_ledger(sealed), LONG, [])["result"], "pass")
        for name, text in (("手寫無封印", "| " + " | ".join(cells) + " |\n"),
                           ("改過 sid", sealed.replace("sid-1", "sid-2"))):
            with self.subTest(name):
                self.assertEqual(cl.judge("RV-X", cl.parse_ledger(text), LONG, [])["result"],
                                 "none")


class SameSourceTest(unittest.TestCase):
    """AT-WP-99：`realverify_pass` 與 `coverage_ledger.judge` 同一判準（不得各自判讀）。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="oi_same_"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def both(self, meta, *, result="pass", failed="-", secs="600", evid="-", oir=None, at=700):
        cells = [_stamp(at), "RV-X", result, "1", failed, evid, secs, "RV-X"]
        rv = self.root / evidence.RV_LEDGER_REL
        rv.parent.mkdir(parents=True, exist_ok=True)
        rv.write_text(sealed_line(cells), encoding="utf-8")
        log = self.root / cl.OIR_REL
        log.write_text("".join(json.dumps(e) + "\n" for e in (oir or [])), encoding="utf-8")
        with mock.patch.object(evidence.rv_case_catalog, "case_meta", return_value=meta):
            via_evidence = evidence.realverify_pass(self.root, "RV-X", S0 - timedelta(days=1))
            via_judge = cl.judge("RV-X", cl.load_rows(self.root), meta, cl.load_oir(self.root))
        self.assertEqual(via_evidence is not None, via_judge["result"] == "pass")
        return via_judge["result"]

    def test_every_kind_and_variant_gives_the_same_verdict(self):
        normal = {"kind": "normal", "asserts": ("k",)}
        soak = {"kind": "soak", "min_wall": 600, "designed": None, "asserts": ()}
        early = {"kind": "observe", "min_wall": 600, "asserts": (), "due": _stamp(900)}
        ripe = {**early, "due": _stamp(100)}
        table = [("normal pass", normal, {"evid": "k=1"}, "pass"),
                 ("normal 缺斷言鍵", normal, {"evid": "-"}, "fail"),
                 ("normal 失敗列", normal,
                  {"result": "fail", "failed": "RV-X", "evid": "k=1"}, "fail"),
                 ("long 手跑", LONG, {}, "fail"),
                 ("long 驅動器", LONG, {"oir": _chain()}, "pass"),
                 ("long 主控代跑", LONG, {"evid": f"{cl.main_sid_key('RV-X')}=s"}, "pass"),
                 ("soak 秒數不足", soak, {"secs": "100", "oir": _chain()}, "fail"),
                 ("soak 驅動器", soak, {"oir": _chain()}, "pass"),
                 ("observe 早於 due", early, {"oir": _chain()}, "fail"),
                 ("observe 到期後", ripe, {"oir": _chain()}, "pass")]
        for name, meta, kw, want in table:
            with self.subTest(name):
                self.assertEqual(self.both(meta, **kw), want)

    def test_evidence_module_has_no_judgement_code_of_its_own(self):
        import ast  # noqa: PLC0415
        tree = ast.parse(Path(evidence.__file__).read_text(encoding="utf-8"))
        banned = {"min_wall", "asserts", "MIN_WALL_SECONDS", "ASSERTS", "evidence_map",
                  "waited_problem", "oir_reconciles"}
        seen = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        seen |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        seen |= {n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertEqual(seen & banned, set())


class ManualCloseTest(DriverTestCase):
    """REQ-WP-105／AT-WP-98：人工 close 遇 soak／observe 一律拒；long 與 normal 須 judge 通過。"""

    def close(self, item_id: str):
        a = types.SimpleNamespace(id=item_id, by="human", evidence=None, projects_dir=None,
                                  root=self.root)
        return verbs._do_close(a, self.params, self.clock())

    def test_soak_observe_are_refused_and_ledger_gains_no_close(self):
        for kind in ("soak", "observe"):
            with self.subTest(kind=kind):
                item_id = self.open_item(check={"realverify": "RV-X"})
                meta = {"kind": kind, "min_wall": 600, "asserts": ()}
                with mock.patch.object(evidence.rv_case_catalog, "case_meta", return_value=meta):
                    with self.assertRaises(oi_ledger.Reject) as ctx:
                        self.close(item_id)
                self.assertIn("此案例只能由驅動器結案", "；".join(ctx.exception.problems))
                self.assertEqual(self.evs(item_id, "close"), [])

    def _normal(self, evid: str) -> str:
        item_id = self.open_item(check={"realverify": "RV-X"})
        stamp = self.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        path = self.root / evidence.RV_LEDGER_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sealed_line([stamp, "RV-X", "pass", "1", "-", evid, "3", "RV-X"]),
                        encoding="utf-8")
        self.clock.t += timedelta(minutes=1)
        return item_id

    def test_long_closes_only_on_an_online_main_run(self):
        meta = {"kind": "long", "min_wall": 1, "designed": None, "asserts": ()}
        with mock.patch.object(evidence.rv_case_catalog, "case_meta", return_value=meta):
            bare = self._normal("-")
            with self.assertRaises(verbs._CheckFailed):
                self.close(bare)
            self.assertEqual(self.evs(bare, "close"), [])
            online = self._normal(f"{cl.main_sid_key('RV-X')}=s-1")
            self.assertEqual(self.close(online)[0]["ev"], "close")

    def test_normal_case_with_trusted_pass_closes_and_missing_assert_is_refused(self):
        meta = {"kind": "normal", "asserts": ("k",)}
        with mock.patch.object(evidence.rv_case_catalog, "case_meta", return_value=meta):
            good = self._normal("k=1")
            self.assertEqual(self.close(good)[0]["ev"], "close")
            bad = self._normal("-")
            with self.assertRaises(verbs._CheckFailed):
                self.close(bad)

    def test_a_manually_closed_case_can_be_opened_again(self):  # AT-WP-101 的帳本面
        meta = {"kind": "normal", "asserts": ()}
        with mock.patch.object(evidence.rv_case_catalog, "case_meta", return_value=meta):
            first = self._normal("-")
            self.close(first)
            again = self.open_item(check={"realverify": "RV-X"}, minutes=5)
        self.assertNotEqual(first, again)
        self.assertEqual(self.item(first)["state"], "closed")
        self.assertEqual(self.item(again)["state"], "open")


class LongCaseDriverTest(DriverTestCase):
    """AT-WP-99 首次判定／E2E 面：驅動器跑 long 案例，帳本帶全套身分欄；手跑列不使其結案。"""

    META = {"kind": "long", "min_wall": 600, "designed": None, "asserts": (), "long": True}

    def real_root(self):
        """沙盒根會退認 stdout 末行（既有行為）；要驗帳列對帳就讓本根冒充真 repo 根。"""
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(driver_run, "_TOOLS", self.root / "tools"))
        stack.enter_context(mock.patch.object(evidence.rv_case_catalog, "case_meta",
                                              return_value=self.META))
        return stack

    def runner(self, secs: int):
        def run(argv, timeout_s, env, cwd):
            self.clock.t += timedelta(seconds=secs)
            path = Path(self.root) / evidence.RV_LEDGER_REL
            path.parent.mkdir(parents=True, exist_ok=True)
            stamp = self.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(sealed_line([stamp, "RV-L1", "pass", "1", "-", "-", str(secs),
                                          "RV-L1"]))
            return 0, "REALVERIFY_VERDICT=pass"
        return run

    def test_driver_pass_closes_a_long_case_through_attest(self):
        item_id = self.open_item()
        self.drive_item(item_id)
        with self.real_root():
            line = self.fire(item_id, self.deps(run=self.runner(700)))
        self.assertIn("OPENITEMS_DRIVER=pass", line)
        start = self.evs(item_id, "start")[0]
        self.assertTrue(start["pid"] and start["proc_start"])
        self.assertTrue(self.evs(item_id, "drive")[0]["credential"])
        self.assertEqual(self.item(item_id)["state"], "closed")

    def test_driver_without_process_identity_cannot_close_a_long_case(self):
        item_id = self.open_item()
        self.drive_item(item_id)
        deps = self.deps(run=self.runner(700), identity=lambda _p: "")
        with self.real_root():
            line = self.fire(item_id, deps)
        self.assertIn("OPENITEMS_DRIVER=fail", line)
        self.assertEqual(self.evs(item_id, "close"), [])


class ManualCloseRealProcessTest(unittest.TestCase):
    """E2E-WP-70② 的真行程面：真 `openitems` 行程對真案例（RV-SK1 soak／RV-OB4 observe）人工
    結案一律 rc 2、指名驅動器；RV-KW9 long 沒有代跑或驅動器的 pass 列也拒；帳本都沒有 close。"""

    def run_cli(self, *args: str):
        env = {**os.environ, "AUTOSDD_TRACE_DIR": str(self.root / "_trace")}
        return subprocess.run([sys.executable, str(_REPO / "tools" / "openitems.py"), "--root",
                               str(self.root), *args], text=True, capture_output=True,
                              encoding="utf-8", env=env, timeout=120, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_real_process_refuses_manual_close_of_long_soak_observe(self):
        self.root = make_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        for case, rc, why in (("RV-KW9", 1, "沒有晚於 open 的"),
                              ("RV-SK1", 2, "此案例只能由驅動器結案"),
                              ("RV-OB4", 2, "此案例只能由驅動器結案")):
            with self.subTest(case=case):
                opened = self.run_cli("open", "--title", "t", "--source", SRC, "--scope", "s",
                                      "--kind", "auto", "--check", json.dumps({"realverify": case}),
                                      "--by", "human")
                self.assertEqual(opened.returncode, 0, opened.stderr)
                item_id = opened.stdout.split()[1]
                closed = self.run_cli("close", item_id, "--by", "human")
                self.assertEqual(closed.returncode, rc, closed.stderr)
                self.assertIn(why, closed.stdout + closed.stderr)
                text = oi_params.ledger_path(self.root).read_text(encoding="utf-8")
                self.assertNotIn('"ev":"close"', text.replace(" ", ""))


class KickTest(DriverTestCase):
    """AT-WP-103(a)～(e)／MU-WP-40：kick 只改「何時再試」，讓路、額度、名額照舊（REQ-WP-109）。
    WHY：驅動器排隊項只能等下次到點；kick 提前它，但若順手跳過判準就會在人還在用時開 claude。"""

    GRACE = timedelta(minutes=15)

    def defer(self, item_id: str, reason: str) -> None:
        """寫成「deferred(reason) 且已重掛到 +360 分」的真實事件形態（同 run_driver 的 defer）。"""
        d, ts = self.item(item_id)["drive"], self.clock().isoformat(timespec="seconds")
        base = {"id": item_id, "by": "driver:t", "ts": ts, "drive_seq": d["seq"]}
        oi_ledger.append(self.root, lambda _e: [
            {"ev": "start", **base, "pid": 1, "proc_start": "T", "budget_minutes": 60},
            {"ev": "attempt", **base, "n": 1, "result": "deferred", "reason": reason}])
        self.drive_item(item_id, at=self.clock() + timedelta(minutes=360))

    def build(self) -> dict[str, str]:
        """(a) 帳本：interactive×2、quota×1、window_cap×1、driven×1、closed×1。
        I1 的 id 比 I2 小、但 open.ts 比 I2 晚（排隊鍵看 open.ts）。"""
        ids = {"I1": self.open_item(minutes=5), "I2": self.open_item(minutes=0),
               "Q": self.open_item(minutes=2), "W": self.open_item(minutes=3),
               "D": self.open_item(minutes=4), "C": self.open_item(minutes=6)}
        for key in ("I1", "I2", "Q", "W", "D", "C"):
            self.drive_item(ids[key], at=self.clock() + timedelta(minutes=360))
        for key, reason in (("I1", "interactive"), ("I2", "interactive"), ("Q", "quota"),
                            ("W", "window_cap")):
            self.defer(ids[key], reason)
        oi_ledger.append(self.root, lambda _e: [
            {"ev": "close", "id": ids["C"], "by": "human", "evidence": "x"}])
        return ids

    def kick(self) -> int:
        self.clock.t = T0 + timedelta(minutes=30)
        return drive.kick(self.root, self.params, backend=self.backend, now=self.clock(),
                          by="driver:kick")

    def at(self, item_id: str) -> datetime:
        return oi_ledger.parse_ts(self.item(item_id)["drive"]["at"])

    def test_only_interactive_and_quota_items_are_rescheduled(self):  # AT-WP-103(a)(b)
        ids = self.build()
        before = {k: self.item(v)["drive"]["seq"] for k, v in ids.items()}
        self.assertEqual(self.kick(), 3)
        floor, gap = self.clock() + self.GRACE, timedelta(minutes=self.params["stagger_minutes"])
        moved = sorted(self.at(ids[k]) for k in ("I1", "I2", "Q"))
        self.assertGreaterEqual(moved[0], floor)
        self.assertTrue(all(b - a >= gap for a, b in zip(moved, moved[1:], strict=False)))
        for key in ("W", "D", "C"):  # window_cap／driven／closed 一律不動
            self.assertEqual(self.item(ids[key])["drive"]["seq"], before[key], key)
        self.assertEqual(self.item(ids["C"])["state"], "closed")

    def test_slots_follow_the_queue_key_not_the_id(self):  # AT-WP-103(e)
        ids = self.build()
        self.kick()
        order = sorted(("I1", "I2", "Q"), key=lambda k: self.at(ids[k]))
        self.assertEqual(order, ["I2", "Q", "I1"])  # open.ts 0、2、5 分；I1 的 id 反而最小

    def test_kicked_items_still_defer_when_the_old_gates_say_no(self):  # AT-WP-103(c)／MU-WP-40
        ids = self.build()
        self.kick()
        runner = FakeRun(self.root, self.clock)
        self.fire(ids["I2"], self.deps(interactive=lambda _r, _n: True, run=runner))
        hot = throttle.Pace(True, 2, {**OK_PACE.bands, "session": "converge"}, 40.0)
        self.fire(ids["Q"], self.deps(pace=lambda _n: hot, run=runner))
        for _ in range(2):  # 本窗名額已滿
            throttle.record_run(self.clock() - timedelta(minutes=10), "OI-other")
        self.fire(ids["I1"], self.deps(run=runner))
        got = [self.evs(ids[k], "attempt")[-1] for k in ("I2", "Q", "I1")]
        self.assertEqual([(a["result"], a["reason"]) for a in got],
                         [("deferred", "interactive"), ("deferred", "quota"),
                          ("deferred", "window_cap")])
        self.assertEqual(runner.calls, [])  # 三道判準都沒被跳過：一次案例都沒跑

    def test_unreadable_credential_writes_nothing_and_raises(self):  # AT-WP-103(d)
        ids = self.build()
        drives = len(self.evs(ids["I2"], "drive"))
        self.backend.credential = ""
        with self.assertRaises(drive.DriveFailed):
            self.kick()
        self.assertEqual(len(self.evs(ids["I2"], "drive")), drives)

    def test_nothing_queued_is_ok_with_zero(self):
        self.open_item()
        self.assertEqual(self.kick(), 0)
        self.assertEqual(self.backend.registered, 0)


_STUB = '''import json, sys
from pathlib import Path
tools, store, cred = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path[:0] = [str(tools), str(tools / "lib")]
from lib.openitems import schedcache, verbs
class Stub:
    name = "stub"
    def load(self):
        return json.loads(store.read_text("utf-8")) if store.exists() else {}
    def register(self, task, at, argv, cwd, **kw):
        data = self.load(); data[task] = at.isoformat()
        store.write_text(json.dumps(data), "utf-8")
        return at.isoformat() if cred == "ok" else ""
    def unregister(self, task):
        data = self.load(); data.pop(task, None); store.write_text(json.dumps(data), "utf-8")
        return True
    def list_tasks(self, prefix):
        return {t: "" for t in self.load() if t.startswith(prefix)}
schedcache.select_backend = lambda *a, **k: Stub()
sys.exit(verbs.main(sys.argv[4:]))
'''


class KickRealProcessTest(unittest.TestCase):
    """E2E-WP-72（真 openitems 行程＋沙盒 OIR＋替身排程載具；不動真排程器）。
    (v) 的真 `claude -p` 活動由案例 RV-WP72（δ 包）承接；此處 (v) 以 AT-WP-103(c) 的
    三道判準判決代驗。(w) 呼叫點：`openitems_kick.kick` 經真行程重排；呼叫點接線見各 sessionctl
    測試。"""

    def setUp(self) -> None:
        self.root, self.tmp = make_root(), Path(tempfile.mkdtemp(prefix="oi_kick_"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stub, self.store = self.tmp / "stub.py", self.tmp / "tasks.json"
        self.stub.write_text(_STUB, encoding="utf-8")
        self.params = oi_params.load(self.root)

    def cli(self, *args: str, cred: str = "ok") -> subprocess.CompletedProcess:
        env = {**os.environ, "AUTOSDD_TRACE_DIR": str(self.tmp / "_trace")}
        return subprocess.run([sys.executable, str(self.stub), str(_REPO / "tools"),
                               str(self.store), cred, "--root", str(self.root), *args],
                              text=True, capture_output=True, encoding="utf-8", env=env,
                              timeout=120, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def queued(self, n: int = 3) -> list[str]:
        far = (datetime.now().astimezone() + timedelta(hours=6)).isoformat(timespec="seconds")
        ids = []
        for _ in range(n):
            out = self.cli("open", "--title", "t", "--source", SRC, "--scope", "s", "--kind",
                           "auto", "--check", json.dumps({"argv": ["python", "-c", "1"],
                                                          "pass": "rc0"}), "--by", "human")
            self.assertEqual(out.returncode, 0, out.stderr)
            ids.append(out.stdout.split()[1])
        for item_id in ids:
            self.assertEqual(self.cli("drive", item_id, "--at", far).returncode, 0)
            seq = self.drive_seq(item_id)
            base = {"id": item_id, "by": "driver:t", "drive_seq": seq,
                    "ts": datetime.now().astimezone().isoformat(timespec="seconds")}
            oi_ledger.append(self.root, lambda _e, b=base: [
                {"ev": "start", **b, "pid": 1, "proc_start": "T", "budget_minutes": 60},
                {"ev": "attempt", **b, "n": 1, "result": "deferred", "reason": "interactive"}])
            self.assertEqual(self.cli("drive", item_id, "--at", far).returncode, 0)
        return ids

    def drive_seq(self, item_id: str) -> int:
        events = oi_ledger.read_events(oi_params.ledger_path(self.root))[0]
        return max(e["seq"] for e in events if e["id"] == item_id and e["ev"] == "drive")

    def slots(self, ids: list[str]) -> list[datetime]:
        events = oi_ledger.read_events(oi_params.ledger_path(self.root))[0]
        return [oi_ledger.parse_ts([e for e in events if e["id"] == i and e["ev"] == "drive"
                                    ][-1]["at"]) for i in ids]

    def test_real_process_kick_moves_three_queued_items_staggered_in_order(self):  # E2E-WP-72
        ids = self.queued()
        start = datetime.now().astimezone()
        out = self.cli("kick")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines()[-1], "OPENITEMS_KICK=ok kick=ok n=3")
        slots = self.slots(ids)
        self.assertGreaterEqual(slots[0], start + timedelta(minutes=15))
        gap = timedelta(minutes=self.params["stagger_minutes"])
        self.assertTrue(all(b - a >= gap for a, b in zip(slots, slots[1:], strict=False)))
        self.assertEqual(len(json.loads(self.store.read_text("utf-8"))), 3)  # 舊工作都已撤

    def test_real_process_kick_with_unreadable_credential_is_failed_rc0_no_event(self):
        ids = self.queued(2)
        events_before = len(oi_ledger.read_events(oi_params.ledger_path(self.root))[0])
        out = self.cli("kick", cred="fail")
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout.splitlines()[-1], "OPENITEMS_KICK=failed kick=failed")
        self.assertEqual(len(oi_ledger.read_events(oi_params.ledger_path(self.root))[0]),
                         events_before)
        self.assertEqual(len(ids), 2)

    def test_call_site_kick_through_a_real_process_and_failure_is_swallowed(self):  # E2E-WP-72(w)
        import io  # noqa: PLC0415 — 只此測試用

        from lib.sessionctl import openitems_kick  # noqa: PLC0415
        ids = self.queued(2)

        def runner(cred):
            def run(argv):  # argv＝[py, openitems.py, --root, <根>, kick]：換成替身載具入口
                got = self.cli(*argv[4:], cred=cred)
                return got.returncode, got.stdout
            return run
        env, err = {"CLAUDE_PROJECT_DIR": str(self.root)}, io.StringIO()
        before = self.slots(ids)
        self.assertEqual(openitems_kick.kick("park_done", env=env, runner=runner("fail"), err=err),
                         "kick=failed")
        self.assertEqual(self.slots(ids), before)
        self.assertEqual(openitems_kick.kick("handoff_spawn", env=env, runner=runner("ok"),
            err=err),
                         "kick=ok n=2")
        self.assertNotEqual(self.slots(ids), before)
        self.assertIn("kick=ok n=2", err.getvalue())
        self.assertEqual(openitems_kick.kick("x", env={}), "kick=skipped")  # 自給 env＝不碰真實 OIR


class RequeueTest(DriverTestCase):
    """AT-WP-121(a)～(d)／MU-WP-46：讓路用盡的升級項由 kick 重驅（REQ-WP-121）。
    WHY：升級後 drive 不再掛、只躺人工清單；成因是互動 session 一直在動，不是驗證失敗。"""

    def exhaust(self, item_id: str) -> None:
        busy = self.deps(interactive=lambda _r, _n: True)
        for _ in range(self.params["max_deferrals"]):
            self.fire(item_id, busy)

    def kick(self) -> int:
        self.clock.t = max(self.clock.t, T0 + timedelta(minutes=30)) + timedelta(minutes=1)
        return drive.kick(self.root, self.params, backend=self.backend, now=self.clock(),
                          by="driver:kick")

    def test_exhausted_item_is_requeued_redriven_and_budget_reset(self):  # AT-WP-121(a)
        item_id = self.open_item()
        self.drive_item(item_id)
        self.exhaust(item_id)
        self.assertEqual(self.item(item_id)["state"], "escalated")
        self.assertEqual(self.kick(), 1)
        item = self.item(item_id)
        self.assertEqual((item["state"], item["requeues"], item["deferrals"]), ("driven", 1, 0))
        grace = timedelta(minutes=self.params["followup_grace_minutes"])
        self.assertGreaterEqual(oi_ledger.parse_ts(item["drive"]["at"]), self.clock() + grace)
        self.assertEqual(len(self.evs(item_id, "requeue")), 1)

    def test_requeued_item_still_yields_to_a_busy_session(self):  # AT-WP-121(b)／MU-WP-46
        item_id = self.open_item()
        self.drive_item(item_id)
        self.exhaust(item_id)
        self.kick()
        runner = FakeRun(self.root, self.clock)
        self.fire(item_id, self.deps(interactive=lambda _r, _n: True, run=runner))
        self.assertEqual(self.evs(item_id, "attempt")[-1]["reason"], "interactive")
        self.assertEqual(runner.calls, [])
        self.assertEqual(self.item(item_id)["state"], "driven")

    def test_other_escalation_reasons_are_never_requeued(self):  # AT-WP-121(c)
        item_id = self.open_item()
        self.drive_item(item_id)
        oi_ledger.append(self.root, lambda _e: [
            {"ev": "escalate", "id": item_id, "by": "driver:t", "reason": "attempts_exhausted"}])
        self.assertEqual(self.kick(), 0)
        self.assertEqual(self.item(item_id)["state"], "escalated")
        self.assertEqual(self.evs(item_id, "requeue"), [])

    def test_requeue_is_capped_per_item(self):  # AT-WP-121(d)
        item_id = self.open_item()
        self.drive_item(item_id)
        for _ in range(self.params["max_requeues"]):
            self.exhaust(item_id)
            self.assertEqual(self.kick(), 1)
        self.exhaust(item_id)
        self.assertEqual(self.kick(), 0)
        self.assertEqual(self.item(item_id)["state"], "escalated")

    def test_requeue_event_is_ignored_unless_exhausted(self):  # fold 層保險：手寫事件也越不過
        item_id = self.open_item()
        oi_ledger.append(self.root, lambda _e: [
            {"ev": "requeue", "id": item_id, "by": "human", "reason": "x"}])
        self.assertEqual(self.item(item_id)["requeues"], 0)


class CiPendingNotCountedTest(DriverTestCase):
    """`tools/lib/openitems/driver_ci.py`＋`fold.py`＋`ci_check.py`：CI 項的驅動器一跳
    （TCS-Autopilot §9.1 AC-CI-04f／05d／07a～07e、MU-CI-20／21／22）。

    WHY：CI 項的紅／pending 是「還沒綠」不是「驗證失敗」——若照 auto 項計 max_attempts，
    修復空窗期間會被升級而無人追；若受讓路／額度延後，掌舵者開著視窗時永遠不重驗。"""

    CI = {"ci": SHA, "workflows": ["windows-compat-ci"]}

    def setUp(self) -> None:
        super().setUp()
        self.fakes = Path(tempfile.mkdtemp(prefix="oi_ciw_"))
        self.addCleanup(shutil.rmtree, self.fakes, True)

    def fake(self, outcome, name="w.py", failures=None) -> FakeCiWait:
        rc, last = outcome
        return FakeCiWait(self.fakes, rc, last, failures, name)

    def ci_deps(self, fake: FakeCiWait, **kw) -> driver_run.Deps:
        return self.deps(**{"ci_script": fake.path, "run": drive.console_run, **kw})  # 真子行程

    def ci_item(self, **kw) -> str:
        item_id = self.open_item(check=dict(self.CI), **kw)
        self.drive_item(item_id)
        return item_id

    def test_pending_not_counted_and_rescheduled(self):  # AC-CI-07a／MU-CI-20
        item_id = self.ci_item()
        outcomes = [ci_pending(), ci_red(), ci_no_runs(), ci_pending(), ci_red(), ci_no_runs(),
                    ci_pending(), ci_red(), ci_no_runs(), ci_pending()]
        for i, outcome in enumerate(outcomes):
            line = self.fire(item_id, self.ci_deps(self.fake(outcome, f"w{i}.py")))
            self.assertTrue(line.startswith("OPENITEMS_DRIVER=pending"), line)
        got = self.item(item_id)
        self.assertEqual((got["attempts"], got["deferrals"], got["state"]), (0, 0, "driven"))
        self.assertEqual(self.evs(item_id, "escalate"), [])  # 跑 10 跳仍不因 max_attempts 升級
        att = self.evs(item_id, "attempt")
        self.assertEqual({a["result"] for a in att}, {"pending"})
        self.assertEqual(len(att), 10)
        drives = self.evs(item_id, "drive")
        want = oi_ledger.parse_ts(att[-1]["ts"]) + timedelta(minutes=self.params["ci_poll_minutes"])
        self.assertEqual(oi_ledger.parse_ts(drives[-1]["at"]), want)  # 下一跳＝ci_poll_minutes 後

    def test_not_deferred(self):  # AC-CI-07b／MU-CI-21
        ci_id, plain = self.ci_item(), self.open_item()
        self.drive_item(plain)
        blocked = {"interactive": lambda _r, _n: True,
                   "pace": lambda _n: throttle.Pace(False, reason="pace_rc")}
        line = self.fire(ci_id, self.ci_deps(self.fake(ci_pending()), **blocked))
        self.assertTrue(line.startswith("OPENITEMS_DRIVER=pending"), line)
        self.assertEqual([a["result"] for a in self.evs(ci_id, "attempt")], ["pending"])
        with mock.patch.object(throttle, "acquire", return_value=False):  # busy 同樣不攔 CI 項
            line = self.fire(ci_id, self.ci_deps(self.fake(ci_pending(), "w2.py")))
        self.assertTrue(line.startswith("OPENITEMS_DRIVER=pending"), line)
        # 對照：非 CI 的 auto 項照舊被讓路延後
        plain_line = self.fire(plain, self.deps(**blocked))
        self.assertTrue(plain_line.startswith("OPENITEMS_DRIVER=deferred"), plain_line)

    def test_green_closes_with_evidence(self):  # AC-CI-05d
        item_id = self.ci_item()
        fake = self.fake(ci_green())
        line = self.fire(item_id, self.ci_deps(fake))
        self.assertTrue(line.startswith("OPENITEMS_DRIVER=pass"), line)
        names = [e["ev"] + ":" + e.get("result", "") for e in self.events(item_id)
                 if e["ev"] in ("attempt", "close")]
        self.assertEqual(names, ["attempt:pass", "close:"])  # attempt pass 先於 close
        close = self.evs(item_id, "close")[0]
        self.assertEqual(close["by"], "driver:openitems")
        self.assertRegex(close["evidence"],
                         rf"^ci green since {SHA[:12]}: windows-compat-ci=9001@{SHA[:12]}$")
        self.assertEqual(self.item(item_id)["state"], "closed")
        argv = fake.calls()[0]  # argv 由程式組：--once／--since-commit／--branch／--workflow
        for flag, value in (("--once", None), ("--since-commit", SHA), ("--branch", "main"),
                            ("--workflow", "windows-compat-ci")):
            self.assertIn(flag, argv)
            if value:
                self.assertEqual(argv[argv.index(flag) + 1], value)

    def test_green_without_green_token_is_not_closed(self):  # rc0 卻無 green=：不編造證據
        item_id = self.ci_item()
        self.fire(item_id, self.ci_deps(self.fake((0, "CI_WAIT_VERDICT=pass sha=x runs=1"))))
        self.assertEqual(self.item(item_id)["state"], "driven")
        self.assertEqual(self.evs(item_id, "attempt")[0]["reason"], "malformed_verdict")

    def test_red_attempt_carries_category_and_failed_tests(self):
        item_id = self.ci_item()
        self.fire(item_id, self.ci_deps(self.fake(ci_red(), failures=FAILURES)))
        att = self.evs(item_id, "attempt")[0]
        self.assertEqual((att["result"], att["ci_state"], att["category"]),
                         ("pending", "red", "platform"))
        self.assertEqual(att["failed_tests"], ["test_a (m.A)", "test_b (m.B)"])
        self.assertTrue(att["red"].startswith("windows-compat-ci=9002@"))
        self.assertEqual(self.item(item_id)["ci_last"]["ci_state"], "red")

    def test_ci_stale_once(self):  # AC-CI-07c／MU-CI-22
        item_id = self.ci_item()
        self.clock.t = T0 + timedelta(hours=self.params["ci_max_open_hours"] + 1)
        self.drive_item(item_id)
        deps = self.ci_deps(self.fake(ci_pending()))
        self.assertTrue(self.fire(item_id, deps).startswith("OPENITEMS_DRIVER=escalated"))
        self.assertTrue(self.fire(item_id, deps).startswith("OPENITEMS_DRIVER=noop"))
        esc = self.evs(item_id, "escalate")
        self.assertEqual([e["reason"] for e in esc], ["ci_stale"])  # 恰一次、再跑不重複
        self.assertEqual(self.item(item_id)["state"], "escalated")

    def test_young_item_is_not_escalated_at_the_boundary(self):
        item_id = self.ci_item()
        limit = self.params["ci_max_open_hours"]
        self.clock.t = T0 - timedelta(hours=1) + timedelta(hours=limit - 1)
        self.drive_item(item_id)
        self.fire(item_id, self.ci_deps(self.fake(ci_pending())))
        self.assertEqual(self.evs(item_id, "escalate"), [])

    def test_orphan_sha_escalates_ci_orphan(self):
        item_id = self.ci_item()
        self.fire(item_id, self.ci_deps(self.fake(ci_no_runs("orphan_sha"))))
        self.assertEqual([e["reason"] for e in self.evs(item_id, "escalate")], ["ci_orphan"])

    def test_capacity_not_in_backlog(self):  # AC-CI-04f：容量用盡不進 backlog；後代綠則結案
        item_id = self.ci_item()
        cap = (1, f"CI_WAIT_VERDICT=fail reason=cloud_capacity_exhausted category=cloud-capacity "
                  f"sha={SHA} runs=1 mode=once red=windows-compat-ci=9003@{SHA[:12]}")
        self.fire(item_id, self.ci_deps(self.fake(cap)))
        self.assertEqual(self.evs(item_id, "attempt")[0]["ci_state"], "cloud-capacity")
        self.assertEqual(gate.load_state(self.root, self.clock()).work, [])
        self.fire(item_id, self.ci_deps(self.fake(ci_green(), "g.py")))
        self.assertEqual(self.item(item_id)["state"], "closed")

    def test_ci_items_do_not_take_a_queue_slot_ahead_of_other_items(self):
        """`throttle.ahead_in_queue`：CI 項不取名額，不得讓較晚開的一般項因它排隊而 window_cap。"""
        ci_id = self.ci_item()
        plain = self.open_item(minutes=5)
        self.drive_item(plain)
        self.clock.t = T0 + timedelta(minutes=10)  # 在 start_grace 內：ci 項仍是有效 driven
        items = fold(self.events(), self.params, self.clock()).items
        self.assertEqual(throttle.ahead_in_queue(items[plain], items, None, self.clock()), 0)
        self.assertEqual(items[ci_id]["state"], "driven")

    def test_no_claude_in_chain(self):  # AC-CI-07e：行程鏈只有 python／ci_wait，不起 claude
        item_id = self.ci_item()
        seen: list[list[str]] = []

        def record(argv, timeout_s, env, cwd):
            seen.append(list(argv))
            return drive.console_run(argv, timeout_s, env, cwd)
        self.fire(item_id, self.ci_deps(self.fake(ci_pending()), run=record))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], throttle.console_python())  # 直譯器 SSOT，非裸名、非 claude
        self.assertFalse([a for a in seen[0] if "claude" in a.lower()])

    def test_exception_in_a_hop_is_pending_never_fail_or_escalation(self):
        item_id = self.ci_item()

        def boom(*_a):
            raise RuntimeError("gh exploded")
        with self.assertRaises(RuntimeError):
            self.fire(item_id, self.ci_deps(self.fake(ci_pending()), run=boom))
        att = self.evs(item_id, "attempt")
        self.assertEqual([(a["result"], a["ci_state"]) for a in att], [("pending", "pending")])
        self.assertEqual(self.evs(item_id, "escalate"), [])
        self.assertEqual(self.item(item_id)["attempts"], 0)


if __name__ == "__main__":
    unittest.main()
