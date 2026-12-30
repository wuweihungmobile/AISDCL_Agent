"""真機案例「平行補跑」（`run --pending`）的契約測試。

為什麼這重要：補跑同時跑太多會彼此干擾（第一次失敗其實是被同批的別人踩到），
失敗若不單獨重跑就會把「被干擾」誤判成真的壞掉；名額算錯則會燒掉額度或整批卡死。
所以這裡把三件事釘死：名額上限不放水、失敗一定單獨重跑、案例判定不被本檔改動。
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from lib.realverify import pending  # noqa: E402


def fake_sleep(_seconds: float) -> None:
    """假的 sleep：測試不得真的等（否則每次跑要幾十秒）。"""


class Clock:
    """假的 monotonic clock：每次呼叫 +1 秒，讓耗時是整數、好驗。"""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 1.0
        return self.t


class FakeProc:
    """假的子行程把手：poll() 兩次後回 rc；kill() 記錄被砍。"""

    def __init__(self, harness, item, alone, rc) -> None:
        self.harness = harness
        self.item = item
        self.alone = alone
        self.rc = rc
        self.log = Path("fake-logs") / f"{item.id}{'.alone' if alone else ''}.log"
        self.left = 1
        self.finished = False
        self.killed = False

    def poll(self):
        if self.finished:
            return self.rc
        if self.left > 0:
            self.left -= 1
            return None
        self.finished = True
        self.harness.finished(self)
        return self.rc

    def kill(self) -> None:
        self.killed = True
        self.harness.killed(self)


class Harness:
    """假的執行器：記錄每次開始／結束，並追蹤同時在跑的案例數。"""

    def __init__(self, rc_map: dict, alone_rc_map: dict | None = None) -> None:
        self.rc_map = rc_map
        self.alone_rc_map = alone_rc_map or {}
        self.events: list = []  # ("start"/"end"/"kill", 案例 id, 是否單獨重跑)
        self.running: list = []
        self.procs: list = []
        self.max_total = 0
        self.max_sched = 0
        self.max_quota = 0
        self.max_alone_total = 0

    def start(self, item, alone):
        rc = (self.alone_rc_map if alone else self.rc_map).get(item.id, 0)
        proc = FakeProc(self, item, alone, rc)
        self.procs.append(proc)
        self.running.append(proc)
        self.events.append(("start", item.id, alone))
        self.max_total = max(self.max_total, len(self.running))
        self.max_sched = max(self.max_sched, sum(1 for p in self.running if p.item.sched))
        self.max_quota = max(self.max_quota, sum(1 for p in self.running if p.item.quota))
        if alone:
            self.max_alone_total = max(self.max_alone_total, len(self.running))
        return proc

    def finished(self, proc) -> None:
        if proc in self.running:
            self.running.remove(proc)
        self.events.append(("end", proc.item.id, proc.alone))

    def killed(self, proc) -> None:
        if proc in self.running:
            self.running.remove(proc)
        self.events.append(("kill", proc.item.id, proc.alone))


def run_with_fakes():
    """把 `pending.run` 的 sleep／clock 換成假的（測試不得真的等）。"""
    real = pending.run

    def fake(root, items, limits, *, start, **kw):
        kw.setdefault("sleep", fake_sleep)
        kw.setdefault("clock", Clock())
        return real(root, items, limits, start=start, **kw)

    return fake


class PendingRunTest(unittest.TestCase):
    """`run`：名額上限、不死鎖、失敗單獨重跑。"""

    def test_caps_never_exceeded(self) -> None:
        """為什麼這重要：同時跑太多會互相干擾、會燒掉額度；名額放水＝整批白跑。
        """
        items = [pending.Item(f"c{i:02d}", sched=(i % 3 == 0), quota=(i % 5 == 0), secs=10.0)
                 for i in range(24)]
        limits = pending.Limits(workers=3, sched=1, quota=2)
        harness = Harness({it.id: 0 for it in items})
        out = io.StringIO()
        results = pending.run(ROOT, items, limits, start=harness.start,
                              sleep=fake_sleep, clock=Clock(), out=out.write)
        self.assertEqual(len(results), 24)
        self.assertTrue(all(r.rc == 0 for r in results))
        self.assertLessEqual(harness.max_total, limits.workers)
        self.assertLessEqual(harness.max_sched, limits.sched)
        self.assertLessEqual(harness.max_quota, limits.quota)
        self.assertEqual(harness.max_total, limits.workers)  # 有真的平行，不是排隊
        self.assertIn("[1/24] c00 pass", out.getvalue())

    def test_plain_case_runs_while_sched_slot_full(self) -> None:
        """為什麼這重要：真排程名額滿時若整批等著，這批永遠排不出去（死鎖）。
        """
        items = [pending.Item("s1", True, False, 10.0),
                 pending.Item("s2", True, False, 10.0),
                 pending.Item("p1", False, False, 10.0)]
        limits = pending.Limits(workers=3, sched=1, quota=1)
        harness = Harness({it.id: 0 for it in items})
        results = pending.run(ROOT, items, limits, start=harness.start,
                              sleep=fake_sleep, clock=Clock(), out=lambda *a: None)
        self.assertEqual(len(results), 3)
        started = [e[1] for e in harness.events if e[0] == "start"]
        self.assertLess(started.index("p1"), started.index("s2"))

    def test_failed_case_is_rerun_alone_and_wins(self) -> None:
        """為什麼這重要：第一次失敗常只是被同批的別人干擾；不單獨重跑＝誤殺好案例。
        """
        items = [pending.Item("a1", False, False, 10.0),
                 pending.Item("a2", False, False, 10.0)]
        harness = Harness({"a1": 1, "a2": 0}, alone_rc_map={"a1": 0})
        results = pending.run(ROOT, items, pending.Limits(2, 1, 1), start=harness.start,
                              sleep=fake_sleep, clock=Clock(), out=lambda *a: None)
        by_id = {r.id: r for r in results}
        self.assertEqual(by_id["a1"].rc, 0)
        self.assertTrue(by_id["a1"].alone)
        self.assertEqual(by_id["a2"].rc, 0)
        self.assertFalse(by_id["a2"].alone)
        # 重跑期間只有它自己在跑，而且發生在其它案例都跑完之後
        alone_at = [i for i, e in enumerate(harness.events) if e == ("start", "a1", True)]
        self.assertTrue(alone_at)
        last_end = max(i for i, e in enumerate(harness.events)
                       if e[0] == "end" and not e[2])
        self.assertGreater(alone_at[0], last_end)
        self.assertEqual(harness.max_alone_total, 1)

    def test_a_crashed_case_is_also_rerun_alone(self) -> None:
        """為什麼這重要：被系統砍掉的行程 rc 不是 1；只認 1 就會把它直接當成真的壞掉。
        """
        items = [pending.Item("x1", False, False, 10.0)]
        harness = Harness({"x1": 3221225786}, alone_rc_map={"x1": 0})
        results = pending.run(ROOT, items, pending.Limits(2, 1, 1), start=harness.start,
                              sleep=fake_sleep, clock=Clock(), out=lambda *a: None)
        self.assertEqual([(r.rc, r.alone) for r in results], [(0, True)])

    def test_ctrl_c_kills_running_cases(self) -> None:
        """為什麼這重要：按 Ctrl-C 時沒砍掉的子行程會變孤兒，繼續燒額度、繼續改檔。
        """
        items = [pending.Item(f"i{i}", False, False, 10.0) for i in range(3)]
        harness = Harness({it.id: 0 for it in items})

        def boom(_seconds):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            pending.run(ROOT, items, pending.Limits(3, 1, 1), start=harness.start,
                        sleep=boom, clock=Clock(), out=lambda *a: None)
        self.assertEqual(len(harness.procs), 3)
        self.assertTrue(all(p.killed for p in harness.procs))


class PendingMainTest(unittest.TestCase):
    """`main`：總表與 rc 的判定。"""

    def _run_main(self, items, rc_map, alone_rc_map=None, table_error=None):
        harness = Harness(rc_map, alone_rc_map)
        buf = io.StringIO()
        with tempfile.TemporaryDirectory(prefix="rv_pending_") as tmp:
            tmp_path = Path(tmp)
            with (mock.patch.object(pending, "choose", return_value=items),
                  mock.patch.object(pending, "spawn",
                                    side_effect=lambda r, i, lim, d, a: harness.start(i, a)),
                  mock.patch.object(pending.coverage, "write", side_effect=table_error,
                                    return_value=tmp_path / "cov.md"),
                  mock.patch.object(pending.endurance_env, "trace_dir",
                                    return_value=tmp_path),
                  mock.patch.object(pending, "run", run_with_fakes()),
                  contextlib.redirect_stdout(buf)):
                rc = pending.main(ROOT)
        return rc, buf.getvalue()

    def test_both_attempts_fail_is_fail(self) -> None:
        """為什麼這重要：兩次都失敗才是真的壞；rc 要讓呼叫端分得出來。
        """
        rc, out = self._run_main([pending.Item("f1", False, False, 10.0)],
                                 {"f1": 1}, {"f1": 1})
        self.assertEqual(rc, 1)
        self.assertIn("PENDING_VERDICT=fail", out)
        self.assertIn("fail=1", out)
        self.assertIn("interfered=0", out)

    def test_a_failed_table_rebuild_still_prints_the_verdict(self) -> None:
        """為什麼這重要：重產對照表丟例外時，跑了幾小時的判決不能跟著不見；也不能說全過。
        """
        rc, out = self._run_main([pending.Item("p1", False, False, 10.0)], {"p1": 0},
                                 table_error=RuntimeError("git log rc=128"))
        self.assertEqual(rc, 1)
        self.assertIn("PENDING_VERDICT=fail n=1 pass=1 fail=0", out)
        self.assertIn("table=failed", out)
        self.assertIn("git log rc=128", out)

    def test_env_missing_is_rc2_without_rerun(self) -> None:
        """為什麼這重要：環境缺件不是「壞掉」，重跑也補不回來（會白燒額度）。
        """
        rc, out = self._run_main([pending.Item("e1", False, False, 10.0)], {"e1": 2})
        self.assertEqual(rc, 2)
        self.assertIn("PENDING_VERDICT=env", out)
        self.assertIn("env=1", out)

    def test_nothing_to_run_is_ok(self) -> None:
        """為什麼這重要：沒事可跑要算成功，否則 nightly 會天天紅。
        """
        rc, out = self._run_main([], {})
        self.assertEqual(rc, 0)
        self.assertIn("PENDING_VERDICT=ok", out)
        self.assertIn("n=0", out)

    def test_first_fail_then_alone_pass_is_interfered(self) -> None:
        """為什麼這重要：被干擾的失敗要認得出來（interfered），不能算成真的壞掉。
        """
        rc, out = self._run_main([pending.Item("i1", False, False, 10.0)],
                                 {"i1": 1}, {"i1": 0})
        self.assertEqual(rc, 0)
        self.assertIn("PENDING_VERDICT=ok", out)
        self.assertIn("interfered=1", out)


class ImportTest(unittest.TestCase):
    def test_the_module_loads_with_only_the_cli_path(self) -> None:
        """為什麼這重要：指令列只有 `tools/` 在路徑上；測試自己多補了 `tools/lib`，
        單元測試全綠、真的一下指令就匯入失敗（2026-12-31 實際發生）。
        """
        code = "import sys; sys.path.insert(0, sys.argv[1]); from lib.realverify import pending"
        got = subprocess.run([sys.executable, "-c", code, str(ROOT / "tools")],
                             capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(got.returncode, 0, got.stderr[-600:])


class ChooseTest(unittest.TestCase):
    """`choose`：挑出該跑的案例。"""

    CASES = {
        "ok": SimpleNamespace(long=False, uses_sched=False, spends_quota=False),
        "stale": SimpleNamespace(long=False, uses_sched=True, spends_quota=False),
        "failed": SimpleNamespace(long=False, uses_sched=False, spends_quota=True),
        "fresh": SimpleNamespace(long=False, uses_sched=False, spends_quota=False),
        "missing": SimpleNamespace(long=False, uses_sched=False, spends_quota=False),
        "longcase": SimpleNamespace(long=True, uses_sched=False, spends_quota=False),
        "otherclass": SimpleNamespace(long=False, uses_sched=False, spends_quota=False),
    }
    ENTRIES = [
        {"entry": {"id": "E1", "class": "normal",
                   "e2e": ["ok", "stale", "failed", "fresh", "missing", "longcase"]}},
        {"entry": {"id": "E2", "class": "other", "e2e": ["otherclass"]}},
    ]
    VERDICTS = {"ok": {"result": "pass"}, "stale": {"result": "pass"},
                "failed": {"result": "fail"}, "fresh": {"result": "pass"},
                "longcase": {"result": "fail"}}
    ROWS = [SimpleNamespace(result="pass", executed=frozenset({"stale"}),
                            selection="stale", seconds=30.0)]

    def _choose(self, aged, long=False):
        with (mock.patch.object(pending.coverage, "_entry_rows",
                                return_value=(self.ENTRIES, self.VERDICTS, aged)),
              mock.patch.object(pending, "discover", return_value=self.CASES),
              mock.patch.object(pending, "load_rows", return_value=self.ROWS)):
            return pending.choose(ROOT, long=long)

    def test_picks_stale_failed_and_untested_only(self) -> None:
        """為什麼這重要：選案錯了就會漏跑（該驗的沒驗）或白跑（浪費額度）。
        """
        aged = ("ok", "", {"stale": ("2020-01-01", None, None)})
        ids = [i.id for i in self._choose(aged)]
        self.assertNotIn("ok", ids)         # 有效的 PASS 不用重跑
        self.assertNotIn("fresh", ids)      # 有效的 PASS 不用重跑
        self.assertIn("stale", ids)         # 證據過期
        self.assertIn("failed", ids)        # 判失敗
        self.assertIn("missing", ids)       # 沒紀錄
        self.assertNotIn("longcase", ids)   # long=False 不跑長等案例
        self.assertNotIn("otherclass", ids)  # 非 normal 條目不在範圍

    def test_long_flag_includes_long_cases(self) -> None:
        """為什麼這重要：長等案例很貴，沒人明講就不該跑（--long 才放行）。
        """
        aged = ("ok", "", {"stale": ("2020-01-01", None, None)})
        ids = [i.id for i in self._choose(aged, long=True)]
        self.assertIn("longcase", ids)

    def test_seconds_come_from_single_case_pass_rows(self) -> None:
        """為什麼這重要：耗時估錯，預估分鐘就錯，名額排程跟著錯。
        """
        aged = ("ok", "", {"stale": ("2020-01-01", None, None)})
        by_id = {i.id: i for i in self._choose(aged)}
        self.assertEqual(by_id["stale"].secs, 30.0)
        self.assertEqual(by_id["failed"].secs, pending.DEFAULT_SECS)

    def test_unknown_freshness_raises(self) -> None:
        """為什麼這重要：判不出證據時效就不能說「不用跑」，那會漏驗還不自知。
        """
        with self.assertRaises(RuntimeError) as ctx:
            self._choose(("unknown", "帳本壞掉了", {}))
        self.assertIn("帳本壞掉了", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
