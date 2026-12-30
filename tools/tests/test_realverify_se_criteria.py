#!/usr/bin/env python3
"""sideeffect 真機案例的**判準**自證（獨立 QA：有案例在產品壞掉時仍會通過）。

每條都注入「產品壞掉／量不到」的情境，要求判準轉紅；不登記真排程、不起真 claude。
WHY（Rule 9）：E2E 假綠最常見的兩種來源是「量測失敗當成沒有」與「判準只看表面」，兩者
單元層就能釘住，不必燒真機。
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

import endurance_env  # noqa: E402
from _bounded_wait import wait_for_exit  # noqa: E402
from _platform_helpers import spawn_stdlib_sleeper  # noqa: E402

from lib.realverify import cases as rv_cases  # noqa: E402
from lib.realverify import snapshot  # noqa: E402
from lib.realverify.cases import CaseContext  # noqa: E402
from lib.realverify.cases import sessionctl_park as sp  # noqa: E402
from lib.realverify.cases import sideeffect_gate as gate  # noqa: E402
from lib.realverify.cases import sideeffect_lib as lib  # noqa: E402
from lib.realverify.cases import sideeffect_misc as misc  # noqa: E402
from lib.realverify.cases import sideeffect_prod as prod  # noqa: E402
from lib.realverify.cases import sideeffect_qw as qw  # noqa: E402
from lib.realverify.cases import sideeffect_replay as replay  # noqa: E402
from lib.realverify.cases import sideeffect_sweep as sweep  # noqa: E402
from lib.sessionctl import park, park_chain, park_cli  # noqa: E402

_CaseFail = rv_cases.CaseFail
_FAKE = Path(tempfile.gettempdir()).resolve()  # 只做字串比對，不落檔


def _ctx() -> CaseContext:
    return CaseContext("RV-SE-UNIT")


class ProbeFailureTest(unittest.TestCase):
    """量不到≠量到零（P2-3／P3-2）。"""

    def _procs(self, rc: int, out: str):
        return mock.patch.object(lib.sched, "_ps", return_value=(rc, out))

    def test_process_query_failure_raises_instead_of_reporting_nothing(self) -> None:
        for rc, out in ((1, ""), (3, "Access denied"), (0, "WARNING: timed out")):
            with self.subTest(rc=rc, out=out), self._procs(rc, out):
                with self.assertRaises(sp.ProbeFailed):
                    lib.window_problems([])

    def test_successful_empty_process_query_is_still_no_problem(self) -> None:
        with self._procs(0, ""):
            self.assertEqual(lib.window_problems([]), [])

    def test_get_task_tells_absent_apart_from_unreadable(self) -> None:
        with mock.patch.object(sp, "ps", return_value=(0, "")):
            self.assertIsNone(sp.get_task("AutoSDD_x"))
        for rc, out in ((3, "Access denied"), (1, ""), (0, "garbage")):
            with self.subTest(rc=rc, out=out), mock.patch.object(sp, "ps", return_value=(rc, out)):
                with self.assertRaises(sp.ProbeFailed):
                    sp.get_task("AutoSDD_x")
                self.assertFalse(sp.task_gone("AutoSDD_x"), "查不到不得當成已消失")

    def test_listing_helpers_raise_when_the_query_itself_fails(self) -> None:
        """「沒有排程／沒有 claude 行程」的斷言都靠這兩支；查不到時回空清單就是假綠。"""
        for call in (lambda: sp.tasks_like("X_*"), lambda: sp.claude_procs("sid")):
            with mock.patch.object(sp, "ps", lambda *_a, **_k: (1, "denied")):
                self.assertRaises(sp.ProbeFailed, call)
            with mock.patch.object(sp, "ps", lambda *_a, **_k: (0, "")):
                self.assertEqual(call(), [])

    def test_cleanup_survives_one_failed_process_query_but_not_a_dead_probe(self) -> None:
        """收尾段一次查詢失敗就放棄＝沙盒視窗殘留；一直查不到仍要出聲。"""
        rows = [{"pid": 7, "name": "claude.exe", "cmd": "claude -r sid-x"}]
        flaky = [sp.ProbeFailed(), rows] * 2  # 砍之前會再列一次確認身分，兩次都要熬得過單次失敗
        for answers, ok in ((flaky, True), ([sp.ProbeFailed()] * 3, False)):
            with (
                mock.patch.object(sp.os, "name", "nt"),
                mock.patch.object(sp, "claude_procs", side_effect=answers),
                mock.patch("lib.proc_identity.created_filetime", return_value=1),
                mock.patch("lib.proc_tree.kill_pid_tree", return_value=([7], [])) as kill,
                mock.patch.object(sp.time, "sleep"),
            ):
                if ok:
                    self.assertEqual(sp.kill_verified("sid-x"), [7])
                    kill.assert_called_once_with(7, 1)
                else:
                    self.assertRaises(sp.ProbeFailed, sp.kill_verified, "sid-x")

    def test_list_actions_never_reports_an_unreadable_scheduler_as_empty(self) -> None:
        """回 `{}` 會讓撤銷段靜默撤 0 個；單次失敗重問、連續失敗才拋。"""
        ok = (0, '{"n": "AutoSDD_x", "a": "py"}')
        with mock.patch.object(sp.sched.os, "name", "nt"), \
                mock.patch.object(sp.sched.time, "sleep"):
            with mock.patch.object(sp.sched, "_ps", side_effect=[(1, "busy"), ok]):
                self.assertEqual(sp.sched.list_actions(), {"AutoSDD_x": "py"})
            for bad in ((1, "denied"), (0, "garbage")):
                with self.subTest(bad=bad), mock.patch.object(sp.sched, "_ps", return_value=bad):
                    self.assertRaises(sp.ProbeFailed, sp.sched.list_actions)

    def test_wait_task_tolerates_a_single_failed_query(self) -> None:
        with mock.patch.object(sp.time, "sleep"):
            answers = [sp.ProbeFailed("busy"), None, {"state": "Ready"}]
            with mock.patch.object(sp, "get_task", side_effect=answers):
                self.assertEqual(sp.wait_task("AutoSDD_x", 30), {"state": "Ready"})
            with mock.patch.object(sp, "get_task", side_effect=sp.ProbeFailed("dead")):
                self.assertRaises(sp.ProbeFailed, sp.wait_task, "AutoSDD_x", 0)
    def test_wait_gone_keeps_a_task_it_cannot_query(self) -> None:
        with mock.patch.object(sp, "ps", return_value=(3, "denied")):
            self.assertEqual(lib.wait_gone(["AutoSDD_x"], 0.05, step=0.01), ["AutoSDD_x"])

    def test_fire_now_does_not_treat_a_failed_query_as_finished(self) -> None:
        alive = {"state": "Ready", "result": 0}
        answers = [sp.ProbeFailed("busy"), alive]
        with (
            mock.patch.object(lib, "get_task", return_value={}),
            mock.patch.object(lib, "ps", return_value=(0, "")),
            mock.patch.object(lib, "task_result", side_effect=answers) as result,
            mock.patch.object(lib.time, "sleep"),
        ):
            lib.fire_now(_ctx(), "AutoSDD_x")
        self.assertEqual(result.call_count, 2)

    def test_leftover_fork_process_query_failure_raises(self) -> None:
        with mock.patch.object(qw, "ps", return_value=(1, "")):
            with self.assertRaises(sp.ProbeFailed):
                qw._procs_with("s1")


class SweepVerdictTest(unittest.TestCase):
    """P3-1：撤不掉的孤兒不得算通過。"""

    def _sweep(self, last: str) -> str:
        done = SimpleNamespace(returncode=0, stdout=f"note\n{last}\n", stderr="")
        with mock.patch.object(lib, "run", return_value=done):
            return lib.sweep_clean(_ctx())

    def test_unrevoked_fails(self) -> None:
        with self.assertRaises(_CaseFail):
            self._sweep("SWEEP_VERDICT=unrevoked n=1")

    def test_clean_and_revoked_pass(self) -> None:
        for last in ("SWEEP_VERDICT=clean", "SWEEP_VERDICT=revoked n=2"):
            self.assertEqual(self._sweep(last), last)


class ProdSnapshotTokenTest(unittest.TestCase):
    """P2-2：正式替身的 sid／根必須進快照字樣，否則漏轉送 TRACE_DIR 也照樣 PASS。"""

    def test_se09_registers_box_tokens_before_anything_can_fail(self) -> None:
        boxes = [SimpleNamespace(sid=f"sid-{t}", root=_FAKE / f"AutoSDD_RealVerifyProd_r-{t}")
                 for t in "abc"]
        ctx = _ctx()

        class Stop(Exception):
            pass

        with (
            mock.patch.object(prod, "_guard_unit_tests"),
            mock.patch.object(prod, "pick_resume_ctx", return_value=(5000, "")),
            mock.patch.object(prod, "_prod_box", side_effect=boxes),
            mock.patch.object(prod.MainWindows, "open", side_effect=Stop),  # 第一個會失敗的步驟
        ):
            with self.assertRaises(Stop):
                prod.rv_se09.__wrapped__(ctx)  # 剝掉 @case 外層
        blank = {"sched": {}, "dirs": {}, "s10": {}, "jsonl": {}, "projects": [],
                 "sessions": {}, "claude_json": [], "procs": []}
        with tempfile.TemporaryDirectory() as tmp:
            traces = Path(tmp) / "traces"
            traces.mkdir()
            (traces / "t.jsonl").write_text('{"sid": "sid-b"}\n', encoding="utf-8")
            after = {**blank, "jsonl": {"t.jsonl": 16}, "_loc": [tmp, tmp, tmp, tmp]}
            leaked = snapshot.leaks(snapshot.diff(blank, after, ctx.tokens()))
        self.assertEqual([i["item"] for i in leaked], ["t.jsonl"])


class ProdArgumentsAndSentinelTest(unittest.TestCase):
    """P3-4：(c) 的引數比對與哨兵斷言。用產品自己的 argv 產生器，不手抄形狀。"""

    def _args(self, root: str, env: dict) -> str:
        box = _FAKE / root
        env = {"AUTOSDD_TRACE_DIR": str(box / "traces"), **env}
        extra = endurance_env.job_env_argv(env, sandbox=False) + ["--claude", str(box / "c.exe")]
        argv = park_cli.job_argv(f"AutoSDD_HandoffSpawn_{box.name}", box.name, box / "p.md",
                                 lib.now(), extra)
        return " ".join(argv[1:])

    def _shape(self, root: str, env: dict) -> str:
        return prod._action_shape(self._args(root, env), SimpleNamespace(root=_FAKE / root))

    def test_c_equals_a_minus_the_two_switch_pairs(self) -> None:
        mode = {"AUTOSDD_SESSION_SWITCH_MODE": "notify"}
        a = self._shape("RVprod-a", {**mode, "AUTOSDD_DESKTOP_NOTIFY": "",
                                          "AUTOSDD_SENTINEL_OFF": "1"})
        c = self._shape("RVprod-c", {**mode, "AUTOSDD_DESKTOP_NOTIFY": "1",
                                          "AUTOSDD_SENTINEL_OFF": ""})
        self.assertEqual(a, c)
        drifted = self._shape("RVprod-c", {"AUTOSDD_SESSION_SWITCH_MODE": "auto"})
        self.assertNotEqual(a, drifted)

    def test_sentinel_assertions_reject_a_product_that_arms_wrongly(self) -> None:
        box = SimpleNamespace(sid="s1")
        with mock.patch.object(prod, "get_task", return_value={"next_run_time": "x"}):
            with self.assertRaises(_CaseFail):
                prod._check_sentinel_absent(_ctx(), "a", box, "… sentinel=absent reason=x")
        with mock.patch.object(prod, "get_task", return_value=None):
            with self.assertRaises(_CaseFail):
                prod._check_sentinel_armed_then_remove(_ctx(), box, "… sentinel=armed")
            with self.assertRaises(_CaseFail):
                prod._check_sentinel_absent(_ctx(), "a", box, "… sentinel=armed")


class GateExpiryTest(unittest.TestCase):
    """P3-3：停用的工作到期前就消失，不得被當成「到期被 OS 刪除」。"""

    def test_a_task_missing_before_expiry_fails(self) -> None:
        with (
            mock.patch.object(gate, "wait_until_time"),
            mock.patch.object(gate, "get_task", return_value=None),
        ):
            with self.assertRaises(_CaseFail):
                gate._check_alive_before_expiry(_ctx(), "t", lib.now() + timedelta(minutes=1))


class RefusedTickTest(unittest.TestCase):
    """P3-5：哨兵一起來就崩，也會「沒接手、沒呼叫」——必須看到 tick 真的跑到判定。"""

    def _fire(self, decided: list[int]) -> None:
        sb = SimpleNamespace(home=Path("x"))
        armed = SimpleNamespace(label="L")
        with (
            mock.patch.object(qw, "new_box", return_value=(sb, Path("c"))),
            mock.patch.object(qw, "arm_park", return_value=armed),
            mock.patch.object(qw.sandbox_scope, "revoke"),
            mock.patch.object(qw, "fire_now"),
            mock.patch.object(qw, "names", return_value=["park_job_start"]),
            mock.patch.object(qw, "refused_rows", return_value=[{"reason": "sandbox_no_lease"}]),
            mock.patch.object(qw, "marker_of", return_value={"status": "refused"}),
            mock.patch.object(qw, "calls", return_value=[]),
            mock.patch.object(qw, "get_task", return_value=None),
            mock.patch.object(qw, "_arm_sentinel", return_value="S"),
            mock.patch.object(qw, "_decided_count", side_effect=decided),
            mock.patch.object(CaseContext, "grant_side_effects"),
        ):
            qw._fire_refused(_ctx(), 5000)

    def test_a_tick_that_never_decides_fails(self) -> None:
        with self.assertRaises(_CaseFail):
            self._fire([0, 0])
        self._fire([0, 1])


class ReplayModeRefusalTest(unittest.TestCase):
    """P3-6 SE01(e2)：拿**真產品**的失敗鏈（模式 notify）驗判準形狀；L1 拒絕或崩潰不得混過。"""

    def test_the_real_chain_in_notify_mode_matches_the_predicate(self) -> None:
        rows: list[dict] = []
        record = lambda event, **kw: rows.append({"event": event, **kw})  # noqa: E731
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(park_chain.switch, "trace", side_effect=record),
            mock.patch("sys.stderr"),
        ):
            pkg = Path(tmp) / "p.md"
            pkg.write_text("x", encoding="utf-8")
            (Path(tmp) / "1.json").write_text(  # 開窗前要有活著的主視窗（NMA；QA-1 P1-3）
                '{"pid": 1, "sessionId": "s1", "procStart": 1, "entrypoint": "cli"}',
                encoding="utf-8")
            env = {"AUTOSDD_SESSION_SWITCH_MODE": "notify"}
            out = park_chain.run(
                "s1", pkg, park.FIRE_RESUME, claude=None, env=env, clock=lib.now,
                S={"platform": "win32", "sessions_dir": Path(tmp), "created_of": lambda _p: 1,
                   "preflight": lambda _p, **_k: []})
        self.assertEqual(out.kind, "failed")
        rows.append({"event": "park_chain_failed"})  # 由呼叫端 park_fire 落（此處只跑鏈本體）
        self.assertTrue(replay._mode_refused(rows), rows)
        refused_by_l1 = [{"event": "park_attempt", "route": "RESUME", "attempted": True,
                          "rc": 10, "reason": "sideeffect_refused"}]
        self.assertFalse(replay._mode_refused(refused_by_l1))

    def test_unattempted_spawn_is_not_attempted(self) -> None:
        self.assertFalse(replay._attempted([{"event": "park_attempt", "attempted": False}]))
        self.assertFalse(replay._attempted([]))


class LegacyFloorTest(unittest.TestCase):
    """P3-6 SE12：`sweep --legacy` 列 0 項不得通過（植入的探針必須被列出）。"""

    def test_a_sweep_that_lists_nothing_fails(self) -> None:
        silent = SimpleNamespace(returncode=0, stderr="",
                                 stdout="SWEEP_LEGACY listed n=0（未加 --apply）\n")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(sweep, "real_autosdd", return_value=Path(tmp)),
            mock.patch.object(sweep, "hash_tree", return_value={}),
            mock.patch.object(sweep, "_realverify", return_value=silent),
        ):
            with self.assertRaises(_CaseFail) as caught:
                sweep.rv_se12(_ctx())
            self.assertIn("探針", str(caught.exception))
            self.assertEqual(list((Path(tmp) / "handoff").iterdir()), [], "探針必須收掉")


class RunAllFloorTest(unittest.TestCase):
    """P3-6 SE03：全 ENV 或中途截斷的 `run --all` 不得因「差異為空」通過。"""

    EXPECTED = ["RV-A1", "RV-A2", "RV-A3"]

    def test_all_env_and_truncated_outputs_fail(self) -> None:
        all_env = "".join(f"[ENV ] {c} x\n" for c in self.EXPECTED)
        self.assertTrue(misc._run_all_coverage_problems(all_env, self.EXPECTED, 3))
        self.assertTrue(misc._run_all_coverage_problems("[PASS] RV-A1 \n", self.EXPECTED, 1))

    def test_quota_wall_env_only_on_spending_cases_passes(self) -> None:
        out = "[PASS] RV-A1 \n[FAIL] RV-A2 x\n[ENV ] RV-A3 QUOTA\n"
        self.assertEqual(misc._run_all_coverage_problems(out, self.EXPECTED, 1), [])

    def test_real_selection_ids_are_all_parseable(self) -> None:
        ids, spending = misc._expected_run_all()
        out = "".join(f"[PASS] {c} \n" for c in ids)
        self.assertEqual(misc._run_all_coverage_problems(out, ids, spending), [])
        self.assertFalse([i for i in ids if i.startswith("RV-SE")])


class ContractMutationTest(unittest.TestCase):
    """AT-SE-32／34 的注入與刪字自證。"""

    def test_at_se_32_both_injected_forms_are_reported(self) -> None:
        list_form = 'run(["python", "tools/realverify.py",\n     "run", "--all"])\n'
        self.assertTrue(misc._run_all_hits("x.py", list_form))
        self.assertTrue(misc._run_all_hits("x.sh", "realverify.py run --all --long\n"))
        self.assertEqual(misc._run_all_hits("x.py", 'run(["realverify.py", "sweep"])\n'), [])

    def test_at_se_32_the_current_tree_has_no_hit(self) -> None:
        files, hits = misc._se61_scan()
        self.assertGreaterEqual(len(files), 30, "掃描面太小＝列舉壞了")
        self.assertEqual(hits, [])

    def test_at_se_34_deleting_one_character_of_an_old_line_is_reported(self) -> None:
        old = ["alpha line", "beta line", "gamma line"]
        self.assertEqual(misc._prd_lost_lines(old, [*old, "appended"])[0], [])
        cut = ["alpha line", "beta lin", "gamma line"]
        self.assertTrue(misc._prd_lost_lines(old, cut)[0])
        self.assertTrue(misc._prd_lost_lines(old, ["alpha line", "gamma line"])[0])


class StopRunnerIdentityTest(unittest.TestCase):
    """收尾只憑裸 pid 殺行程會誤殺（pid 被回收；獨立 QA s23 P2-2）。角色全是本測試起的假行程。"""

    def test_a_pid_taken_over_after_the_runner_ended_is_not_killed(self) -> None:
        runner_proc = spawn_stdlib_sleeper(600)
        self.addCleanup(runner_proc.stdout.close)
        runner_proc.kill()
        wait_for_exit(runner_proc)
        bystander = spawn_stdlib_sleeper(600)  # 扮演拿走舊 pid 的無關行程
        self.addCleanup(bystander.stdout.close)
        self.addCleanup(wait_for_exit, bystander)
        self.addCleanup(bystander.kill)
        runner = lib.Runner(runner_proc, _FAKE, _FAKE / "no-ready", _FAKE / "no-out",
                            info={"pid": bystander.pid})
        with mock.patch.object(lib, "kill_pid") as kill:
            lib.stop_runner(runner)
        kill.assert_not_called()
        self.assertIsNone(bystander.poll())

    def test_a_delayed_kill_needs_the_same_creation_stamp(self) -> None:
        born = (True, "2026-12-25T10:00:00+08:00")
        for now, expected in ((born, 1), ((True, "2026-12-25T10:05:00+08:00"), 0),
                              ((False, None), 0)):
            with self.subTest(now=now), mock.patch.object(lib, "kill_pid") as kill, \
                    mock.patch.object(lib.sandbox_scope, "proc_probe", return_value=now):
                lib.kill_if_same(4321, born)
                self.assertEqual(kill.call_count, expected)
        with mock.patch.object(lib, "kill_pid") as kill, \
                mock.patch.object(lib.sandbox_scope, "proc_probe", return_value=(False, None)):
            lib.kill_if_same(4321, (False, None))  # 起先就不在：兩次都量不到不算同一支
        kill.assert_not_called()

    def test_a_live_runner_still_has_its_owner_pid_killed(self) -> None:
        proc = spawn_stdlib_sleeper(600)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(wait_for_exit, proc)
        self.addCleanup(proc.kill)
        runner = lib.Runner(proc, _FAKE, _FAKE / "no-ready", _FAKE / "no-out",
                            info={"pid": proc.pid})
        with mock.patch.object(lib, "kill_pid") as kill:
            lib.stop_runner(runner)
        kill.assert_called_once_with(proc.pid)
        self.assertIsNotNone(proc.poll())
    def test_se01_kills_the_owner_only_while_it_is_still_our_child(self) -> None:
        """RV-SE01 (a) 隔著建十一個變體才殺主人：子 runner 早已結束時那個 pid 可能換了主人。"""
        self.assertFalse(hasattr(replay, "kill_pid"), "案例不得自己憑裸 pid 下手")
        for running, expected in ((None, 1), (0, 0)):
            with self.subTest(poll=running), mock.patch.object(lib, "kill_pid") as kill, \
                    mock.patch.object(lib, "pid_alive", return_value=True):
                proc = mock.Mock(**{"poll.return_value": running})
                runner = lib.Runner(proc, _FAKE, _FAKE / "no-ready", _FAKE / "no-out",
                                    info={"pid": 4321})
                replay.kill_owner(runner)
                self.assertEqual(kill.call_count, expected)
    def test_finish_runner_kills_only_when_the_runner_outlives_the_wait(self) -> None:
        for outcome, expected in ((None, []), (subprocess.TimeoutExpired("x", 0), [4321])):
            with self.subTest(outcome=outcome), mock.patch.object(lib, "kill_pid") as kill:
                proc = mock.Mock(**{"wait.side_effect": outcome})
                runner = lib.Runner(proc, _FAKE, _FAKE / "no-ready", _FAKE / "no-out",
                                    info={"pid": 4321})
                lib.finish_runner(runner, timeout_s=0)
                self.assertEqual([c.args[0] for c in kill.call_args_list], expected)
                self.assertEqual(proc.kill.call_count, len(expected))


class Se18DelayedKillTest(unittest.TestCase):
    """RV-SE18 隔著三次 realverify 才結束 P1：pid 期間換了主人就不得下手。整支案例跑一遍，
    行程、排程、真 `~/.autosdd` 全用假的。"""

    def kills(self, *, reused: bool) -> list:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        table = {22: (True, "A")}

        def realverify(*_a, **_k):
            if reused:
                table[22] = (True, "B")
            return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

        kill = mock.Mock()
        info = {"pid": 11, "p1_pid": 22, "root": str(root / "x"), "run_id": "r"}
        box = SimpleNamespace(home=root, env=dict)
        ctx = _ctx()
        ctx.check = lambda *_a: None  # 這裡只量「對誰下手」
        fakes = {"new_box": mock.Mock(return_value=(box, None)), "kill_pid": kill,
                 "spawn_runner": mock.Mock(), "wait_ready": mock.Mock(return_value=info),
                 "_wait_dead": mock.Mock(return_value=True), "_realverify": realverify,
                 "real_autosdd": lambda name: root / name, "rmtree": mock.Mock(),
                 "ledger_rows": mock.Mock(return_value=[{}]), "sweep_clean": mock.Mock(),
                 "_isolated_env": mock.Mock(return_value=({}, root))}
        with mock.patch.multiple(sweep, **fakes), mock.patch.object(lib, "kill_pid", kill), \
                mock.patch.object(lib.sandbox_scope, "proc_probe",
                                  side_effect=lambda pid: table[pid]):
            sweep.rv_se18(ctx)
        return [c.args[0] for c in kill.call_args_list]

    def test_p1_is_ended_only_while_it_is_still_the_same_process(self) -> None:
        self.assertEqual(self.kills(reused=False), [11, 22])
        self.assertEqual(self.kills(reused=True), [11])


if __name__ == "__main__":
    unittest.main()
