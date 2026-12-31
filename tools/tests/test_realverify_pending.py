"""真機案例「平行補跑」（`run --pending`）的契約測試。

為什麼這重要：補跑同時跑太多會彼此干擾（第一次失敗其實是被同批的別人踩到），
失敗若不單獨重跑就會把「被干擾」誤判成真的壞掉；名額算錯則會燒掉額度或整批卡死。
所以這裡把三件事釘死：名額上限不放水、失敗一定單獨重跑、案例判定不被本檔改動。
"""

from __future__ import annotations

import contextlib
import importlib.util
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

from lib.realverify import cases, pending  # noqa: E402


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

    def test_a_solo_case_goes_alone_after_the_rest(self) -> None:
        """為什麼這重要：它自己會再起一整批、或把整台機器吃滿；和別人同時跑，別人會被拖到逾時。
        """
        items = [pending.Item("big", False, False, 99.0, solo=True),
                 *[pending.Item(f"n{i}", False, False, 10.0) for i in range(4)]]
        harness = Harness({}, alone_rc_map={"big": 1})
        results = pending.run(ROOT, items, pending.Limits(3, 1, 1), start=harness.start,
                              sleep=fake_sleep, clock=Clock(), out=lambda *a: None)
        starts = [e for e in harness.events if e[0] == "start"]
        self.assertEqual(starts[-1], ("start", "big", True))
        self.assertEqual([e[1] for e in starts].count("big"), 1)  # 沒過也不再跑第二次
        self.assertEqual(harness.max_alone_total, 1)
        self.assertEqual([(r.rc, r.alone) for r in results if r.id == "big"], [(1, False)])

    def test_started_cases_are_killed_when_starting_another_one_fails(self) -> None:
        """為什麼這重要：起到一半出錯就丟下先起的，它們會在背後繼續跑、繼續入帳。
        """
        items = [pending.Item(f"i{i}", False, False, 10.0) for i in range(3)]
        harness = Harness({})

        def start(item, alone):
            if len(harness.procs) == 2:
                raise OSError("no more processes")
            return harness.start(item, alone)

        with self.assertRaises(OSError):
            pending.run(ROOT, items, pending.Limits(3, 1, 1), start=start,
                        sleep=fake_sleep, clock=Clock(), out=lambda *a: None)
        self.assertEqual([p.killed for p in harness.procs], [True, True])

    def test_a_leak_in_a_child_shows_up_in_the_batch_output(self) -> None:
        """為什麼這重要：整批判準（RV-SE03）只看得到本指令的輸出；洩漏留在子行程 log 裡等於沒查。
        """
        with tempfile.TemporaryDirectory(prefix="rv_pending_") as tmp:
            log = Path(tmp) / "x.log"
            log.write_text("[FAIL] RV-X SIDE-EFFECT LEAK\n        detail: y\n"
                           "REALVERIFY_VERDICT=fail reason=leak n=1 fail=['RV-X']\n",
                           encoding="utf-8")
            child = SimpleNamespace(poll=lambda: 1, log=log, kill=lambda: None)
            said: list[str] = []
            results = pending.run(ROOT, [pending.Item("RV-X", False, False, 1.0)],
                                  pending.Limits(1, 1, 1), start=lambda *a: child,
                                  sleep=fake_sleep, clock=Clock(), out=said.append)
        self.assertIn("[FAIL] RV-X SIDE-EFFECT LEAK", said)
        self.assertEqual(results[0].reasons, ("leak",))

    def test_a_leak_is_not_rerun_into_a_pass(self) -> None:
        """為什麼這重要：洩漏是東西真的留在機器上，不是被同批干擾；重跑過就當沒事，整批就是假綠。
        兩種寫法都要認：案例層的字樣、批次層只有判決行的 `reason=leak`（案例本身還印 [PASS]）。
        """
        verdict = "REALVERIFY_VERDICT=fail{} n=1 fail=['RV-X']\n"
        for first in ("[FAIL] RV-X SIDE-EFFECT LEAK\n" + verdict.format(""),
                      "[PASS] RV-X \n" + verdict.format(" reason=leak")):
            with (self.subTest(first=first),
                  tempfile.TemporaryDirectory(prefix="rv_pending_") as tmp):
                logs = {False: Path(tmp) / "x.log", True: Path(tmp) / "x.alone.log"}
                logs[False].write_text(first, encoding="utf-8")
                logs[True].write_text("[PASS] RV-X \n", encoding="utf-8")

                def start(_item, alone, logs=logs):
                    return SimpleNamespace(poll=lambda: 0 if alone else 1, log=logs[alone],
                                           kill=lambda: None)

                got = pending.run(ROOT, [pending.Item("RV-X", False, False, 1.0)],
                                  pending.Limits(1, 1, 1), start=start, sleep=fake_sleep,
                                  clock=Clock(), out=lambda *a: None)
                self.assertEqual([(r.rc, r.alone, r.reasons) for r in got],
                                 [(1, False, ("leak",))])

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

    def _run_main(self, items, rc_map, alone_rc_map=None, table_error=None, again=None):
        harness = Harness(rc_map, alone_rc_map)
        buf = io.StringIO()
        with tempfile.TemporaryDirectory(prefix="rv_pending_") as tmp:
            tmp_path = Path(tmp)
            with (mock.patch.object(pending, "choose", return_value=items,
                                    side_effect=None if again is None else [items, again]),
                  mock.patch.object(pending, "spawn",
                                    side_effect=lambda r, i, lim, d, a: harness.start(i, a)),
                  mock.patch.object(pending.coverage, "write", side_effect=table_error,
                                    return_value=tmp_path / "cov.md"),
                  mock.patch.object(pending.endurance_env, "trace_dir",
                                    return_value=tmp_path),
                  mock.patch.object(pending, "run", run_with_fakes()),
                  contextlib.redirect_stdout(buf)):
                rc = pending.main(ROOT)
        self.harness = harness
        return rc, buf.getvalue()

    def _run_logs(self, first: str, second: str = "[PASS] RV-X \n"):
        """一案兩次嘗試各給一份 log：第一次 rc=1，重跑 rc=0。回（rc, 末行, 起跑紀錄）。"""
        starts: list[bool] = []
        with tempfile.TemporaryDirectory(prefix="rv_pending_") as tmp:
            logs = {False: Path(tmp) / "x.log", True: Path(tmp) / "x.alone.log"}
            logs[False].write_text(first, encoding="utf-8")
            logs[True].write_text(second, encoding="utf-8")

            def spawn(_root, _item, _limits, _logdir, alone):
                starts.append(alone)
                return SimpleNamespace(poll=lambda: 0 if alone else 1, log=logs[alone],
                                       kill=lambda: None)

            with (mock.patch.object(pending, "choose",
                                    return_value=[pending.Item("RV-X", False, False, 1.0)]),
                  mock.patch.object(pending, "spawn", side_effect=spawn),
                  mock.patch.object(pending.coverage, "write"),
                  mock.patch.object(pending.endurance_env, "trace_dir", return_value=Path(tmp)),
                  mock.patch.object(pending, "run", run_with_fakes()),
                  contextlib.redirect_stdout(io.StringIO()) as buf):
                rc = pending.main(ROOT)
        return rc, buf.getvalue().splitlines()[-1], starts

    def test_a_rerun_that_passes_keeps_the_first_reason(self) -> None:
        """為什麼這重要：孤兒與殘留重跑過可以算通過，但發生過的事不能從總表消失。"""
        for why in ("orphans", "residue"):
            with self.subTest(why=why):
                rc, last, starts = self._run_logs(
                    f"REALVERIFY_VERDICT=fail reason={why} n=1 fail=['RV-X']\n")
                self.assertEqual((rc, starts), (0, [False, True]))
                self.assertIn(f"PENDING_VERDICT=ok reason={why} n=1 pass=1", last)

    def test_a_sched_leak_is_not_rerun_into_a_pass(self) -> None:
        """為什麼這重要：留在排程器裡的工作是真的洩漏，重跑過不等於沒發生。"""
        rc, last, starts = self._run_logs(
            "[PASS] RV-X \nREALVERIFY_VERDICT=fail reason=sched_leak n=1 fail=['x']\n")
        self.assertEqual((rc, starts), (1, [False]))
        self.assertIn("PENDING_VERDICT=fail reason=sched_leak n=1", last)

    def test_every_reason_of_both_attempts_survives(self) -> None:
        """為什麼這重要：只取第一個成因，後面的（可能是洩漏）就被蓋掉。"""
        rc, last, _ = self._run_logs(
            "REALVERIFY_VERDICT=fail reason=residue reason=orphans n=1 fail=['RV-X']\n",
            "REALVERIFY_VERDICT=pass reason=other n=1 fail=[]\n")
        self.assertEqual(rc, 0)
        self.assertIn("PENDING_VERDICT=ok reason=orphans reason=other reason=residue n=1", last)

    def test_both_attempts_fail_is_fail(self) -> None:
        """為什麼這重要：兩次都失敗才是真的壞；rc 要讓呼叫端分得出來。
        """
        rc, out = self._run_main([pending.Item("f1", False, False, 10.0)],
                                 {"f1": 1}, {"f1": 1})
        self.assertEqual(rc, 1)
        self.assertIn("PENDING_VERDICT=fail", out)
        self.assertIn("fail=1", out)
        self.assertIn("interfered=0", out)

    def test_the_full_sweep_goes_first_and_the_rest_is_chosen_again(self) -> None:
        """為什麼這重要：RV-SE03 會把全部案例跑一遍並入帳；照原清單再跑就是整批白跑兩次。
        """
        sweep = pending.Item(pending.FULL_SWEEP, False, False, 9.0, solo=True)
        rc, out = self._run_main([pending.Item("a", False, False, 1.0), sweep], {},
                                 again=[sweep, pending.Item("b", False, False, 1.0)])
        started = [e[1] for e in self.harness.events if e[0] == "start"]
        self.assertEqual((rc, started), (0, [pending.FULL_SWEEP, "b"]))
        self.assertIn("PENDING_VERDICT=ok n=2 pass=2", out)

    def test_not_knowing_what_is_left_after_the_sweep_is_not_ok(self) -> None:
        """為什麼這重要：全跑一遍之後判不出還剩誰要跑，總表要照出、但不能說全過。
        """
        sweep = pending.Item(pending.FULL_SWEEP, False, False, 9.0, solo=True)
        rc, out = self._run_main([sweep], {}, again=RuntimeError("時效判不出來"))
        self.assertEqual(rc, 2)
        self.assertIn("時效判不出來", out)
        self.assertIn("PENDING_VERDICT=env n=1 pass=1 fail=0 env=1", out)

    def test_dry_run_never_runs_anything(self) -> None:
        """為什麼這重要：`run --all --dry-run` 以前會真的開跑（幾小時、燒額度）；不支援的要擋下。
        """
        path = ROOT / "tools" / "realverify.py"
        spec = importlib.util.spec_from_file_location("rv_entry_dry", path)
        entry = importlib.util.module_from_spec(spec)  # 套件同名，入口薄殼只能按路徑載
        spec.loader.exec_module(entry)
        for argv, want, listed in ((["--all"], 0, True), (["--pending", "--long"], 0, True),
                                   (["--case", "RV-A"], 3, False), (["--family", "x"], 3, False)):
            with (self.subTest(argv=argv), mock.patch.object(entry, "find_claude"),
                  mock.patch.object(entry.runner, "main_run", return_value=0) as ran,
                  mock.patch.object(entry.pending, "main", return_value=0) as main,
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(entry.main(["run", *argv, "--dry-run"]), want)
                ran.assert_not_called()
                self.assertEqual([c.kwargs["dry_run"] for c in main.call_args_list],
                                 [True] if listed else [])

    def test_too_many_sched_slots_is_refused_up_front(self) -> None:
        """為什麼這重要：子行程只收 1～8；入口不擋，每個用排程的案例都會報錯，又被最後的單獨重跑
        蓋過去，看起來像全過。
        """
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pending.main(ROOT, sched=pending.SLOTS_MAX + 1), 3)
        self.assertIn("名額上限", out.getvalue())

    def test_a_failed_table_rebuild_still_prints_the_verdict(self) -> None:
        """為什麼這重要：重產對照表丟例外時，跑了幾小時的判決不能跟著不見；也不能說全過。
        """
        rc, out = self._run_main([pending.Item("p1", False, False, 10.0)], {"p1": 0},
                                 table_error=RuntimeError("git log rc=128"))
        self.assertEqual(rc, 1)
        self.assertIn("PENDING_VERDICT=fail n=1 pass=1 fail=0", out)
        self.assertIn("table=failed", out)
        self.assertIn("git log rc=128", out)

    def test_env_missing_twice_is_rc2(self) -> None:
        """為什麼這重要：環境真的缺件不是「壞掉」，呼叫端要分得出來；也不能一直重跑。
        """
        rc, out = self._run_main([pending.Item("e", False, True, 10.0)], {"e": 2}, {"e": 2})
        self.assertEqual(rc, 2)
        self.assertIn("PENDING_VERDICT=env", out)
        self.assertIn("env=1", out)
        self.assertEqual([e[2] for e in self.harness.events if e[0] == "start"], [False, True])

    def test_env_missing_caused_by_the_batch_gets_a_second_chance(self) -> None:
        """為什麼這重要：同批的沙盒一起問額度端點會被限流，「量不到額度」是我們自己造成的；
        不給第二次機會，這種案例在平行段永遠拿不到通過紀錄（2026-12-31 RV-WP71）。
        """
        rc, out = self._run_main([pending.Item("e", False, True, 10.0)], {"e": 2}, {"e": 0})
        self.assertEqual(rc, 0)
        self.assertIn("interfered=1", out)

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

    CASES = {c: cases.Case(c, "x", None, long=c == "longcase", uses_sched=c == "stale",
                           spends_quota=c == "failed")
             for c in ("ok", "stale", "failed", "fresh", "missing", "longcase", "otherclass")}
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

    def test_every_is_the_run_all_list(self) -> None:
        """為什麼這重要：平行跑只改「怎麼跑」；名單和 `run --all` 不同，整批證據就不是同一件事。
        """
        reg = {c: cases.Case(c, fam, None, long=long) for c, fam, long in (
            ("RV-A", "x", False), ("RV-L", "x", True), ("RV-SE01", "sideeffect", False))}
        with (mock.patch.object(pending, "discover", return_value=reg),
              mock.patch.object(pending, "load_rows", return_value=[])):
            self.assertEqual([i.id for i in pending.choose_all(ROOT)], ["RV-A"])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(pending.main(ROOT, every=True, long=True, dry_run=True), 0)
        self.assertIn("RV-L ", out.getvalue())  # `--all --long --workers N` 不得默默丟掉長案

    def test_real_suites_and_batches_are_marked_solo(self) -> None:
        """為什麼這重要：名單對不上登記表（改名、改家族）時，真推送案例會默默回到平行段。
        """
        reg = cases.discover()
        marked = {c for c in reg if pending._item(c, reg[c], []).solo}
        self.assertLessEqual({"RV-SE03", "RV-SE11", *(f"RV-AP-PD0{n}" for n in (1, 2, 3))}, marked)
        for family in pending.SOLO_FAMILIES:
            self.assertTrue([c for c in reg.values() if c.family == family], family)
        self.assertNotIn("RV-L1", marked)

    def test_unknown_freshness_raises(self) -> None:
        """為什麼這重要：判不出證據時效就不能說「不用跑」，那會漏驗還不自知。
        """
        with self.assertRaises(RuntimeError) as ctx:
            self._choose(("unknown", "帳本壞掉了", {}))
        self.assertIn("帳本壞掉了", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
