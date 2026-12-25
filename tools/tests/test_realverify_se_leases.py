"""realverify 副作用租約帳的全種類、重放、abandon、發現式掃描與拒跑出口（DES
RealVerify_SideEffect_Isolation §5；
AT-SE-19／20／26／27／30／41）。

受測模組：`tools/lib/realverify/leases.py`、`leases_undo.py`、`leases_discover.py`、`sandbox.py`。
全部用假家目錄、假排程器、假行程表；真行程 smoke 另見 `tools/probe/realverify_leases_e2e.py`。
WHY：任一條退化，孤兒就會在掌舵者桌面再冒出一次（DEF-200-632 的同型）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from _bounded_wait import communicate_bounded, join_bounded, wait_for_exit, wait_until
from _bounded_wait import survivors as still_alive

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import sandbox_scope  # noqa: E402
from lib.realverify import (  # noqa: E402  # noqa: E402
    leases,
    leases_discover,
    leases_undo,
    sandbox,
    sched,
)

NOW = datetime(2026, 11, 22, 12, 0, 0).astimezone()
STARTED = "2026-11-22T10:00:00+08:00"
SID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class _Fake(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)
        self.alive: dict[int, tuple[bool, str | None]] = {}
        self.sched_tasks: dict[str, str] = {}
        self.procs: list[tuple[int, str, str]] = []
        self.calls: list[str] = []
        self.removed_dirs: list[str] = []

        def rm(name):
            self.calls.append(f"sched:{name}")
            self.sched_tasks.pop(name, None)

        def kill(pid):
            self.calls.append(f"kill:{pid}")
            self.procs = [p for p in self.procs if p[0] != pid]

        def git(args, cwd):
            self.calls.append("git:" + " ".join(args[:2]))
            return mock.Mock(stdout="", returncode=0)

        for target, kw in (
            (mock.patch.object(leases, "LEASE_DIR", self.tmp / "leases"), {}),
            (
                mock.patch(
                    "lib.sandbox_scope.proc_probe",
                    side_effect=lambda pid: self.alive.get(
                        pid, (False, None)
                    ),
                ),
                {},
            ),
            (mock.patch.object(sched, "remove", side_effect=rm), {}),
            (
                mock.patch.object(
                    sched,
                    "read_back",
                    side_effect=lambda n: (
                        {"s": 1} if n in self.sched_tasks else None
                    ),
                ),
                {},
            ),
            (
                mock.patch.object(
                    sched,
                    "list_rv",
                    side_effect=lambda: [
                        n
                        for n in self.sched_tasks
                        if n.startswith("AutoSDD_RV_")
                    ],
                ),
                {},
            ),
            (
                mock.patch.object(
                    sched,
                    "list_actions",
                    side_effect=lambda pattern="AutoSDD_*": dict(
                        self.sched_tasks
                    ),
                ),
                {},
            ),
            (
                mock.patch.object(
                    leases_undo,
                    "list_procs",
                    side_effect=lambda: list(self.procs),
                ),
                {},
            ),
            (
                mock.patch.object(leases_undo, "kill_pid", side_effect=kill),
                {},
            ),
            (mock.patch.object(leases_undo, "run_git", side_effect=git), {}),
        ):
            target.start()
            self.addCleanup(target.stop)

    def ours(self, name: str) -> Path:
        d = self.tmp / name
        d.mkdir()
        return d

    def put(self, run_id, kind, ident, state="made", *, pid=4242, meta=None):
        leases.append(
            run_id,
            kind,
            str(ident),
            state,
            owner_pid=pid,
            owner_started=STARTED,
            meta=meta,
        )

    def states(self, run_id):
        return [
            (r["kind"], r["ident"], r["state"])
            for r in leases.read_rows(leases.LEASE_DIR / f"{run_id}.jsonl")
        ]


class ReplayAllKindsTest(_Fake):
    """leases.replay：撤銷序 process → sched_job → worktree → 目錄；process 先驗身分（
    AT-SE-19、MU-SE-09／17）。"""

    def test_dead_owner_rows_are_revoked_in_the_documented_order(self):
        root = self.ours("AutoSDD_RV_sbx_aaaa1111")
        wt = self.ours("AutoSDD_RV_sbx_aaaa1111_wt")
        self.procs = [(900, "claude.exe", f"claude.exe -r {SID} x")]
        self.sched_tasks["AutoSDD_HandoffSpawn_aaaaaaaa_x"] = "a"
        for kind, ident, meta in (
            ("sandbox_root", root, None),
            ("worktree", wt, {"host": str(self.tmp)}),
            ("sched_job", "AutoSDD_HandoffSpawn_aaaaaaaa_x", None),
            ("process", f"sid:{SID}", {"keys": [SID, str(root)]}),
        ):
            self.put("r1", kind, ident, meta=meta)
        real_rt = sandbox._remove_tree
        with mock.patch.object(
            sandbox,
            "_remove_tree",
            side_effect=lambda p, k, **kw: (
                self.calls.append(f"rm:{k}"),
                real_rt(p, k, **kw),
            )[1],
        ):
            self.assertEqual(leases.replay(NOW), [])
        order = [
            c.split(":")[0] if not c.startswith("git") else "worktree"
            for c in self.calls
        ]
        first = {
            k: order.index(k) for k in ("kill", "sched", "worktree", "rm")
        }
        self.assertTrue(
            first["kill"] < first["sched"] < first["worktree"] < first["rm"],
            self.calls,
        )
        self.assertFalse(root.exists())
        self.assertEqual(self.states("r1")[-1], ("run", "*", "closed"))

    def test_unverifiable_process_is_not_killed_then_revoked_once_gone(
        self,
    ):
        self.alive[777] = (True, "2026-11-22T09:00:00+08:00")
        self.procs = [(777, "python.exe", "python sleeper.py")]
        self.put(
            "r1",
            "process",
            "pid:777",
            meta={
                "keys": [SID],
                "pid": 777,
                "pid_started": "2026-11-22T09:00:00+08:00",
            },
        )
        rep = leases.replay_report(NOW)
        self.assertEqual(rep.unrevoked, ["process pid:777"])
        self.assertNotIn(
            "kill:777", self.calls, "驗不到沙盒身分不得砍（MU-SE-09）"
        )
        self.assertEqual(self.states("r1")[-1][2], "unverified")
        self.assertNotIn(("run", "*", "closed"), self.states("r1"))
        self.alive.pop(777)  # 之後行程自己結束
        self.assertEqual(leases.replay_report(NOW).unrevoked, [])
        self.assertEqual(self.states("r1")[-1], ("run", "*", "closed"))

    def test_fork_session_window_is_matched_by_the_old_sid(self):
        self.procs = [
            (55, "claude.exe", f"claude.exe -r {SID} --fork-session")
        ]
        self.put("r1", "process", f"sid:{SID}", meta={"keys": [SID]})
        self.assertEqual(leases.replay(NOW), [])
        self.assertIn("kill:55", self.calls)

    def test_a_live_verified_owner_is_never_replayed_whatever_the_kind(self):
        root = self.ours("AutoSDD_RV_sbx_bbbb2222")
        self.alive[4242] = (True, STARTED)
        self.put("r1", "sandbox_root", root)
        self.assertEqual(leases.replay(NOW), [])
        self.assertTrue(root.exists())

    def test_paths_without_a_harness_prefix_are_refused_even_if_the_ledger_says_so(
        self,
    ):
        victim = self.ours("precious")
        self.put("r1", "sandbox_root", victim)
        self.assertEqual(leases.replay(NOW), [str(victim)])
        self.assertTrue(victim.exists(), "帳被改壞也不得刪到非載具前綴的路徑")

    def test_process_row_is_unique_per_kind_and_ident(self):
        self.put("r1", "process", "sid:a", "intent")
        self.put("r1", "sandbox_root", "sid:a", "made")
        self.assertEqual(
            len(
                leases._pending(
                    leases.read_rows(leases.LEASE_DIR / "r1.jsonl")
                )
            ),
            2,
        )  # noqa: SLF001


class AbandonTest(_Fake):
    """leases.abandon：只動帳，不砍行程、不刪檔、不撤排程（AT-SE-41、MU-SE-23／24）。"""

    def test_abandon_only_touches_the_ledger_and_later_replays_have_nothing_to_do(
        self,
    ):
        root = self.ours("AutoSDD_RV_sbx_cccc3333")
        self.procs = [(9, "x", f"x {SID}")]
        self.put("r1", "sandbox_root", root)
        self.put("r1", "process", f"sid:{SID}", meta={"keys": [SID]})
        self.sched_tasks["AutoSDD_RV_t"] = "a"
        self.put("r1", "sched_job", "AutoSDD_RV_t")
        with self.assertRaises(ValueError):
            leases.abandon("r1", "短")
        self.assertEqual(self.calls, [])
        gone = leases.abandon("r1", "E2E 驗人工出口")
        self.assertEqual(len(gone), 3)
        self.assertEqual(
            self.calls, [], "abandon 期間 kill／disarm／rmtree 皆 0"
        )
        self.assertTrue(root.exists())
        self.assertEqual(leases.replay(NOW), [])
        self.assertIn(
            os.path.normcase(str(root.resolve())), leases.abandoned_paths()
        )
        self.assertEqual(leases.account_state("r1", NOW), "closed")

    def test_unknown_account_is_an_error_not_a_silent_success(self):
        with self.assertRaises(FileNotFoundError):
            leases.abandon("nope", "八個字以上的理由")


class DiscoverTest(_Fake):
    """leases_discover.scan／apply：主人可驗證存活 ⇒ 不動；RVprod 依帳判（AT-SE-26、MU-SE-34）。"""

    def identity(self, home: Path, pid: int):
        sandbox_scope.write_identity(
            home, run_id="rid", sid=SID, owner_pid=pid, now=NOW
        )

    def scan(self):
        return leases_discover.scan(
            NOW,
            tmp_root=self.tmp,
            projects=self.tmp / "projects",
            sessions=self.tmp / "ses",
        )

    def test_dirs_with_a_dead_owner_are_found_a_live_owner_is_kept(self):
        dead, live = (
            self.ours("AutoSDD_RV_sbx_dead0001"),
            self.ours("AutoSDD_RV_sbx_live0002"),
        )
        self.alive[100] = (True, None)
        self.identity(dead, 99)
        self.identity(live, 100)
        names = {Path(f.ident).name for f in self.scan() if f.kind == "dir"}
        self.assertEqual(names, {dead.name})

    def test_identityless_dir_needs_to_be_older_than_lease_cap(self):
        old = self.ours("AutoSDD_RV_sbx_old00003")
        self.ours(
            "AutoSDD_RV_sbx_new00004"
        )  # 新目錄：mtime 未過 LEASE_CAP ⇒ 不該被找到
        past = datetime.now().timestamp() - (sandbox_scope.LEASE_CAP + 1) * 60
        os.utime(old, (past, past))
        names = {Path(f.ident).name for f in self.scan() if f.kind == "dir"}
        self.assertEqual(names, {old.name})

    def test_scheduled_task_with_a_sandbox_root_in_its_action(self):
        dead, live = (
            self.ours("AutoSDD_RV_sbx_dead0005"),
            self.ours("AutoSDD_RV_sbx_live0006"),
        )
        self.alive[100] = (True, None)
        self.identity(dead, 99)
        self.identity(live, 100)
        self.sched_tasks.update(
            {
                "AutoSDD_HandoffSpawn_a": f'pythonw "{dead}\\tools\\x.py"',
                "AutoSDD_Sentinel_b": f'pythonw "{live}\\tools\\x.py"',
                "AutoSDD_Sentinel_plain": r"pythonw D:\repo\tools\x.py",
            }
        )
        self.assertEqual(
            {f.ident for f in self.scan() if f.kind == "sched"},
            {"AutoSDD_HandoffSpawn_a"},
        )

    def test_job_env_pair_in_action_does_not_fake_a_dead_sandbox(self):
        # OI-20261216-009 鄰案（RV-WP47／56）：OIR 驅動器 Action 帶
        # `--job-env AUTOSDD_TRACE_DIR=<家>\traces`；`KEY=` 不得被吃進沙盒根
        # （否則解成不存在的路徑＝主人已死，活沙盒的排隊排程被別的 realverify 撤掉）。
        live = self.ours("AutoSDD_RV_sbx_live0007")
        self.alive[100] = (True, None)
        self.identity(live, 100)
        action = (
            f'pythonw "openitems.py" "--root" "{live}" "--job-env" '
            f'"AUTOSDD_TRACE_DIR={live}\\traces" "run-driver" {live}'
        )
        self.sched_tasks["AutoSDD_OpenItemSbx_x_OI-1"] = action
        self.assertEqual([f for f in self.scan() if f.kind == "sched"], [])

    def test_rvprod_follows_the_run_account_owner(self):
        rid = [
            "20261122T100000-11-aaaaaa",
            "20261122T100000-12-bbbbbb",
            "20261122T100000-13-cccccc",
            "20261122T100000-14-dddddd",
        ]
        self.alive[11] = (True, STARTED)
        leases.append(
            rid[0],
            "temp_file",
            "x",
            "made",
            owner_pid=11,
            owner_started=STARTED,
        )
        leases.append(
            rid[1],
            "temp_file",
            "x",
            "made",
            owner_pid=12,
            owner_started=STARTED,
        )
        leases.append(
            rid[3],
            "temp_file",
            "x",
            "made",
            owner_pid=14,
            owner_started=STARTED,
        )
        leases.append(
            rid[3], "run", "*", "closed", owner_pid=14, owner_started=STARTED
        )
        for i, r in enumerate(rid):
            self.sched_tasks[f"AutoSDD_Sentinel_p{i}"] = (
                rf"pythonw C:\t\AutoSDD_RVprod_{r}\tools\x.py"
            )
        self.sched_tasks["AutoSDD_Sentinel_ok"] = r"pythonw D:\repo\x.py"
        found = {f.ident for f in self.scan() if f.kind == "sched"}
        self.assertEqual(
            found,
            {
                "AutoSDD_Sentinel_p1",
                "AutoSDD_Sentinel_p2",
                "AutoSDD_Sentinel_p3",
            },
            "主人活⇒留；主人死／帳不存在／帳 closed⇒撤；一般正式 repo 不動",
        )

    def test_abandoned_path_and_its_children_are_note_only(self):
        root = self.ours("AutoSDD_RV_sbx_aban0007")
        child = root / "tools"
        child.mkdir()
        self.put("r1", "sandbox_root", root)
        leases.abandon("r1", "放棄這個沙盒根的帳")
        with mock.patch.object(
            leases_discover,
            "_scan_dirs",
            return_value=[
                leases_discover.Finding("dir", str(root), "x"),
                leases_discover.Finding("dir", str(child), "y"),
            ],
        ):
            found = self.scan()
        self.assertEqual(
            {f.action for f in found if f.kind == "dir"}, {"note"}
        )
        with mock.patch.object(
            leases_undo, "revoke_path", return_value=(False, "locked")
        ):
            done, stuck = leases_discover.apply(found)
        self.assertEqual(
            (done, stuck), ([], {}), "abandoned 之下撤不掉：只記 note、不計入 unrevoked"
        )
        self.assertTrue(root.exists())

    def test_abandoned_leftover_is_still_disposed_once_it_can_be(self):
        """`leases_discover.apply`：DES §5.3「殘留物仍由發現式掃描在條件成立時處理」（E2E-SE-18：
        殺 P1 後 sweep 刪 X 根）。abandon 不等於永久豁免處置。"""
        root = self.ours("AutoSDD_RV_sbx_aban0008")
        self.put("r1", "sandbox_root", root)
        leases.abandon("r1", "放棄這個沙盒根的帳")
        found = [leases_discover.Finding("dir", str(root), "x", "note")]
        done, stuck = leases_discover.apply(found)
        self.assertEqual((done, stuck), ([str(root)], {}))
        self.assertFalse(root.exists())

    def test_projects_dir_of_a_vanished_sandbox_is_swept_unless_a_live_cwd_uses_it(
        self,
    ):
        projects = self.tmp / "projects"
        gone = projects / "C--T-AutoSDD-RV-sbx-gone0008"
        gone.mkdir(parents=True)
        res = sandbox.sweep_orphans(
            projects=projects,
            sessions=self.tmp / "ses",
            tmp_root=self.tmp,
            dry_run=True,
        )
        self.assertEqual(res["removed"], [gone.name])
        self.assertTrue(gone.exists(), "dry_run 不刪")


class RootLockedKeepsIdentityTest(_Fake):
    """`tools/lib/realverify/sandbox.py::_remove_tree`：根被行程 cwd 卡住而刪不掉時，身分檔須留著
    （E2E-SE-18：內容被清空、身分檔一起沒了，主人已死的孤兒就被發現式掃描誤判 live）。"""

    def _locked_rmtree(self, path, **_kw):
        for child in Path(path).iterdir():  # 模擬 Windows：內容清得掉、根因 cwd 佔用刪不掉
            child.unlink()
        raise PermissionError("WinError 32 root is the cwd of another process")

    def test_identity_survives_a_failed_root_removal_and_marks_the_owner_dead(self):
        root = self.tmp / "AutoSDD_RV_sbx_locked1"
        root.mkdir()
        sandbox_scope.write_identity(root, run_id="r1", sid=SID, owner_pid=2**22 + 7, now=NOW)
        (root / "payload.txt").write_text("x", encoding="utf-8")
        with mock.patch.object(sandbox.shutil, "rmtree", self._locked_rmtree), \
                mock.patch.object(sandbox.time, "sleep"):
            notes = sandbox._remove_tree(root, "sandbox")  # noqa: SLF001
        self.assertTrue(notes and notes[0].startswith("RESIDUE sandbox"), notes)
        self.assertFalse((root / "payload.txt").exists())
        self.assertTrue((root / sandbox_scope.IDENTITY_NAME).is_file(), "身分檔必須寫回")
        self.assertEqual(leases_discover._home_state(root, NOW), "dead")  # noqa: SLF001
        found = leases_discover.scan(NOW, tmp_root=self.tmp, projects=self.tmp / "p")
        self.assertIn(str(root), [f.ident for f in found if f.kind == "dir"])

    def test_no_identity_is_not_invented(self):
        root = self.tmp / "AutoSDD_RV_sbx_locked2"
        root.mkdir()
        (root / "payload.txt").write_text("x", encoding="utf-8")
        with mock.patch.object(sandbox.shutil, "rmtree", self._locked_rmtree), \
                mock.patch.object(sandbox.time, "sleep"):
            sandbox._remove_tree(root, "sandbox")  # noqa: SLF001
        self.assertFalse((root / sandbox_scope.IDENTITY_NAME).exists())


class AllSettledStillClosesTest(_Fake):
    """`tools/lib/realverify/leases.py::_revoke_rows`：項目都已個別結清時，案例收尾仍須補寫 closed
    （RV-SE11「本批所有帳檔都應 closed」；沒補＝帳永遠停在 revoked）。"""

    def test_revoke_run_appends_closed_when_everything_was_settled_individually(self):
        root = self.ours("AutoSDD_RV_sbx_settled1")
        self.put("r9", "sandbox_root", root)
        self.put("r9", "sandbox_root", root, "revoked")
        self.assertEqual(leases.revoke_run("r9"), [])
        rows = leases.read_rows(leases.LEASE_DIR / "r9.jsonl")
        self.assertEqual((rows[-1]["kind"], rows[-1]["state"]), ("run", "closed"))
        before = len(rows)
        leases.revoke_run("r9")
        self.assertEqual(len(leases.read_rows(leases.LEASE_DIR / "r9.jsonl")), before)


class DeadRegistryRowsTest(_Fake):
    """`tools/lib/realverify/sandbox.py::_drop_dead_registry_rows_in`：被強殺行程的 `~/.claude/s
    essions`
    登記檔由 cleanup 收掉（否則 RV-SE11／sessionctl_watch 的快照在 cleanup 後量到洩漏）。"""

    def _row(self, folder, pid, cwd):
        body = {"pid": pid, "sessionId": "s", "cwd": str(cwd)}
        (folder / f"{pid}.json").write_text(json.dumps(body), encoding="utf-8")

    def test_only_dead_rows_inside_the_sandbox_are_removed(self):
        folder = self.tmp / "sessions"
        folder.mkdir()
        box = self.tmp / "AutoSDD_RV_sbx_dr1"
        other = self.tmp / "AutoSDD_RV_sbx_dr1x"
        self._row(folder, 2**22 + 11, box / "wt")  # 死行程、cwd 在沙盒內 ⇒ 刪
        self._row(folder, 2**22 + 12, other)  # 死行程、別的沙盒（前綴相同）⇒ 留
        self.alive[os.getpid()] = (True, None)
        self._row(folder, os.getpid(), box)  # 活行程 ⇒ 留
        with mock.patch.object(sandbox.time, "sleep"):
            notes = sandbox._drop_dead_registry_rows_in(  # noqa: SLF001
                folder, [box], wait_s=0.0
            )
        self.assertEqual(notes, [])
        left = sorted(p.name for p in folder.glob("*.json"))
        self.assertEqual(left, sorted([f"{2**22 + 12}.json", f"{os.getpid()}.json"]))


class RefusalOutletTest(_Fake):
    """leases_discover.refusal_handback：handback 走 endurance_env 居所並依通知語意入佇列（
    REQ-SE-37）。"""

    def test_handback_lands_in_the_configured_residence_and_lists_the_abandon_command(
        self,
    ):
        hb = self.tmp / "hb"
        with (
            mock.patch.dict(os.environ, {"AUTOSDD_HANDBACK_DIR": str(hb)}),
            mock.patch("lib.quota_escalation.notify", return_value=1) as nt,
            mock.patch("lib.quota_escalation.queue_notify") as q,
        ):
            path = leases_discover.refusal_handback(
                "rid9", {"process pid:1": "驗不到身分"}, now=5.0
            )
        self.assertEqual(path, hb / "realverify_orphans_rid9.md")
        text = path.read_text(encoding="utf-8")
        self.assertIn("process pid:1", text)
        self.assertIn("sweep --abandon", text)
        nt.assert_called_once()
        q.assert_called_once()
        self.assertEqual(q.call_args.args[2:], (1, 5.0))


class StuckOrphanRetryTest(_Fake):
    """`leases_discover.preflight`：占用者正在退出的孤兒要重清一次才決定拒跑；清不掉照舊拒跑。"""

    def _run(self, outcomes):
        found = [leases_discover.Finding("dir", "X", "主人已死")]
        with mock.patch.object(leases_discover, "scan", return_value=found), \
                mock.patch.object(leases_discover, "apply", side_effect=outcomes) as ap, \
                mock.patch.object(leases_discover.time, "sleep"):
            _lines, stuck = leases_discover.preflight()
        return stuck, ap.call_count

    def test_released_orphan_no_longer_refuses_the_batch(self):
        stuck, calls = self._run([([], {"X": "WinError 32"}), (["X"], {})])
        self.assertEqual((stuck, calls), ({}, 2))

    def test_still_occupied_orphan_still_refuses(self):
        stuck, calls = self._run([([], {"X": "WinError 32"})] * leases_discover.STUCK_ATTEMPTS)
        self.assertEqual((list(stuck), calls), (["X"], leases_discover.STUCK_ATTEMPTS))


@unittest.skipUnless(sys.platform == "win32", "[WINDOWS-NATIVE-ONLY] Job Object 只在 Windows")
class SandboxOwnedProcsTest(unittest.TestCase):
    """收尾只結束「本沙盒工作物件的成員」，不靠 pid／ppid 猜（獨立 QA s15 P1：pid 回收誤殺）。
    角色全是本測試自己起的假行程。"""

    def setUp(self):
        sys.path.append(str(_TOOLS / "lib"))
        import bootstrap_lock  # noqa: PLC0415

        from lib import proc_identity, proc_tree  # noqa: PLC0415

        self.lock, self.ident, self.tree = bootstrap_lock, proc_identity, proc_tree
        self.procs = proc_tree.SandboxProcs()
        self.addCleanup(self.procs.close)

    def spawn(self, code="import time; time.sleep(60)", **kw):
        base = getattr(sys, "_base_executable", sys.executable)  # 不經 venv 轉接層
        kw.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
        proc = subprocess.Popen([base, "-c", code], **kw)  # noqa: S603
        self.addCleanup(self.tree.kill_tree, proc)
        return proc

    def kids(self, pid):
        pairs = self.lock.list_pid_ppid_pairs_windows() or []
        return [child for child, parent in pairs if parent == pid]

    def parent_with_child(self, *, own_first):
        parent = subprocess.Popen(["cmd", "/c", "ping -n 60 127.0.0.1 >nul"],  # noqa: S603, S607
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.tree.kill_tree, parent)
        if own_first:
            self.procs.append(parent)
        wait_until(lambda: len(self.kids(parent.pid)) >= 2, "cmd 的子行程（conhost＋ping）",
                   producer=parent)
        kids = self.kids(parent.pid)
        if not own_first:
            self.procs.append(parent)
        parent.kill()  # 只砍父（案例 `proc.kill()` 的形狀）
        wait_for_exit(parent)
        survivors = [pid for pid in kids if self.ident.pid_alive(pid)]
        self.assertTrue(survivors, "前提：子行程活過父行程")
        for pid in survivors:  # 清理只認建立時刻相同的那一支：pid 回收後不得誤殺
            self.addCleanup(self.kill_if_same, pid, self.ident.created_filetime(pid))
        return parent, survivors

    def kill_if_same(self, pid, born):
        if born is not None and self.ident.created_filetime(pid) == born:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)

    def wait_gone(self, pids):
        return still_alive(pids, self.ident.pid_alive)

    def test_orphan_of_a_dead_parent_is_terminated_as_a_member(self):
        _parent, survivors = self.parent_with_child(own_first=True)
        self.assertEqual(self.procs.strays(settle_s=0), [])  # 成員不算脫逃
        killed, left = self.procs.end_members()
        self.assertTrue(set(survivors) <= set(killed), (killed, survivors))
        self.assertEqual((left, self.wait_gone(survivors), self.procs.strays()), (0, [], []))

    def test_child_started_before_assignment_is_listed_and_not_terminated(self):
        _parent, survivors = self.parent_with_child(own_first=False)
        killed, _left = self.procs.end_members()
        self.assertFalse(set(killed) & set(survivors), (killed, survivors))
        self.assertTrue(set(self.procs.strays(settle_s=0)) & set(survivors))
        self.assertTrue(all(map(self.ident.pid_alive, survivors)))

    def test_processes_that_are_not_members_survive_whatever_the_ppid_table_says(self):
        older = self.spawn()  # 舊父殘留的行程：比沙盒子行程早出生
        time.sleep(0.05)
        root = self.spawn()
        self.procs.append(root)
        time.sleep(0.05)
        grandchild = self.spawn()  # 舊父殘留行程之後起的子孫
        reused = self.spawn()  # pid 被回收後的新行程
        child = self.spawn()  # 通過逐層驗證的非成員：只列、不殺
        table = [(older.pid, root.pid), (grandchild.pid, older.pid), (child.pid, root.pid)]
        with mock.patch.object(self.lock, "list_pid_ppid_pairs_windows", return_value=table):
            killed, _left = self.procs.end_members()
            strays = self.procs.strays(settle_s=0)
        others = {older.pid, grandchild.pid, reused.pid, child.pid}
        self.assertIn(root.pid, killed)  # 成員另有 conhost
        self.assertEqual((set(killed) & others, strays), (set(), [child.pid]))
        self.assertEqual([p.poll() for p in (older, grandchild, reused, child)], [None] * 4)

    def test_unverifiable_root_lists_nothing(self):
        root = self.spawn()
        child = self.spawn()
        list.append(self.procs, root)
        table = [(child.pid, root.pid)]
        with mock.patch.object(self.lock, "list_pid_ppid_pairs_windows", return_value=table):
            self.assertEqual(self.procs.strays(settle_s=0), [child.pid])
            real = self.ident.created_filetime
            with mock.patch.object(self.ident, "created_filetime",  # 只有根讀不到
                                   side_effect=lambda p: None if p == root.pid else real(p)):
                self.assertEqual(self.procs.strays(settle_s=0), [])
            root.kill()
            wait_for_exit(root)
            with mock.patch.object(root, "_handle", None):  # 視同 handle 已放掉（真的放掉會讓清理
                self.assertEqual(self.procs.strays(settle_s=0), [])  # 對回收過的 pid 下手）

    def test_every_appended_process_becomes_a_member(self):
        first, second = self.spawn(), self.spawn()
        self.procs.extend([first, second])
        self.assertTrue({first.pid, second.pid} <= self.procs._member_ids())  # noqa: SLF001

    def test_popen_into_leaves_no_window_before_assignment(self):
        code = ("import subprocess, sys, time; g = subprocess.Popen([sys.executable, '-c',"
                " 'import time; time.sleep(60)'], creationflags=0x08000000);"
                " print(g.pid, flush=True); time.sleep(60)")
        real = self.tree._open_handle  # noqa: SLF001

        def slow(proc):
            time.sleep(1.0)  # 拉開「起好→指派」的空窗（實測是忙執行緒搶 GIL）
            return real(proc)

        with mock.patch.object(self.tree, "_open_handle", side_effect=slow):
            root = self.tree.popen_into(
                self.procs, [getattr(sys, "_base_executable", sys.executable), "-c", code],
                stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(root.stdout.close)
        self.addCleanup(self.tree.kill_tree, root)
        self.addCleanup(self.procs.end_members)
        lines: list[bytes] = []
        reader = threading.Thread(target=lambda: lines.append(root.stdout.readline()), daemon=True)
        reader.start()
        join_bounded(reader, ceiling=60)  # 沒放行的子行程不會印：要紅，不要卡死
        grandchild = int(lines[0])
        self.assertIn(grandchild, self.procs._member_ids())  # noqa: SLF001

    def test_member_can_still_break_away(self):
        """產品的脫離式 spawn（`CREATE_BREAKAWAY_FROM_JOB`）在沙盒裡不得變成拒絕存取。"""
        code = ("import subprocess, sys; sys.stdin.read(); subprocess.Popen([sys.executable, '-c',"
                " 'pass'], creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB).wait()")
        member = self.spawn(code, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.procs.extend([member])
        _out, err = communicate_bounded(member, b"")
        self.assertEqual(member.returncode, 0, err)

@unittest.skipUnless(sys.platform == "win32", "[WINDOWS-NATIVE-ONLY] 暫停起／放行只在 Windows")
class PopenIntoBranchTest(unittest.TestCase):
    """`popen_into` 的失敗分支（獨立 QA s29 突變缺口）：任一條退化都會留下永遠暫停的行程，
    或把好好的子行程弄死／弄丟旗標。角色全是本測試自己起的假行程。"""

    def setUp(self):
        from lib import proc_tree  # noqa: PLC0415

        self.tree, self.started = proc_tree, []

    def start(self, procs):
        base = getattr(sys, "_base_executable", sys.executable)
        return self.tree.popen_into(procs, [base, "-c", "print('ran')"], stdout=subprocess.PIPE,
                                    creationflags=subprocess.CREATE_NO_WINDOW)

    def track(self, proc):
        self.started.append(proc)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(wait_for_exit, proc)
        self.addCleanup(proc.kill)

    def test_a_failing_append_still_resumes_the_child(self):
        case = self

        class Refusing(list):
            def append(self, proc):
                case.track(proc)
                raise RuntimeError("登記失敗")

        with self.assertRaises(RuntimeError):
            self.start(Refusing())
        proc = self.started[0]
        self.assertEqual(wait_for_exit(proc, stall=20), 0)
        self.assertEqual(proc.stdout.read().strip(), b"ran")

    def test_a_failed_job_assignment_leaves_the_child_running(self):
        k32 = self.tree._kernel32()  # noqa: SLF001
        k32.AssignProcessToJobObject = lambda *_a: 0
        procs = self.tree.SandboxProcs()
        self.addCleanup(procs.close)
        with mock.patch.object(self.tree, "_kernel32", return_value=k32):
            proc = self.start(procs)
        self.track(proc)
        self.assertEqual(wait_for_exit(proc, stall=20), 0)
        self.assertEqual(proc.stdout.read().strip(), b"ran")

    def test_a_failed_resume_ends_the_child_and_reports_it(self):
        real = self.tree.ctypes.WinDLL
        for status in (1, -1073741790):  # NTSTATUS：錯誤碼是負值
            with self.subTest(status=status):
                ntdll = mock.Mock()
                ntdll.NtResumeProcess.return_value = status
                procs: list = []
                with mock.patch.object(self.tree.ctypes, "WinDLL", side_effect=lambda name, **kw:
                                       ntdll if name == "ntdll" else real(name, **kw)):
                    try:
                        with self.assertRaisesRegex(OSError, "放行失敗"):
                            self.start(procs)
                    finally:
                        self.track(procs[0])
                self.assertNotEqual(wait_for_exit(procs[0], stall=20), 0)

    def test_the_caller_creation_flags_are_kept(self):
        for given, expected in ((None, 0x4), (0x08000000, 0x08000004)):
            kw = {} if given is None else {"creationflags": given}
            popen_patch = mock.patch.object(self.tree.subprocess, "Popen")
            with self.subTest(given=given), popen_patch as popen:
                self.tree.popen_into([], ["x"], **kw)
                self.assertEqual(popen.call_args.kwargs["creationflags"], expected)


class SandboxSpawnSiteLockTest(unittest.TestCase):
    """案例起行程一律走 `popen_into`：先起後 `procs.append` 會漏掉指派前就起好的子孫。"""

    def test_no_realverify_site_appends_a_running_process(self):
        root = _TOOLS / "lib" / "realverify"
        hits = [f"{p.name}: {line.strip()}" for p in sorted(root.rglob("*.py"))
                for line in p.read_text(encoding="utf-8").splitlines()
                if "procs.append(" in line or "procs.extend(" in line]
        self.assertEqual(hits, [], "改用 lib.proc_tree.popen_into")


class LedgerFormatLockTest(unittest.TestCase):
    """leases.py 帳格式與 `sessionctl/rv_orphans.py` 的讀端常數相等（改格式就要同步，
    REQ-SE-36）。"""

    def test_reader_constants_equal_the_writer(self):
        from lib.sessionctl import rv_orphans  # noqa: PLC0415

        self.assertEqual(rv_orphans.PENDING, leases._PENDING)  # noqa: SLF001
        self.assertEqual(rv_orphans.SCHED_KIND, "sched_job")
        self.assertEqual(
            (rv_orphans.SCHED_KIND,), leases.KINDS
        )  # status 只讀排程種類（見 leases.KINDS 註解）
        self.assertEqual(
            Path.home().joinpath(*rv_orphans.LEASE_DIR_PARTS),
            leases.LEASE_DIR,
        )
        self.assertEqual(
            set(leases.UNDO_ORDER),
            set(leases.ALL_KINDS),
            "每個種類都有撤銷序",
        )

    def test_sandbox_ledger_rows_are_written_before_the_directory_exists(
        self,
    ):
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(leases, "LEASE_DIR", Path(d) / "L"),
            mock.patch.object(leases_undo, "list_procs", return_value=[]),
        ):
            seen: list[list] = []
            real = Path.mkdir

            def spy(self_, *a, **k):
                if self_.name.startswith(sandbox.SANDBOX_PREFIX):
                    seen.append(
                        [
                            r["state"]
                            for r in leases.read_rows(
                                next((Path(d) / "L").glob("*.jsonl"))
                            )
                        ]
                    )
                return real(self_, *a, **k)

            with mock.patch.object(Path, "mkdir", spy):
                sb = sandbox.Sandbox.create()
            try:
                self.assertEqual(
                    seen[0].count("intent"),
                    3,
                    "sandbox_root／transcript_dir／process 三列都在 mkdir 之前",
                )
                self.assertTrue(
                    (sb.root / sandbox_scope.IDENTITY_NAME).is_file()
                )
            finally:
                self.assertEqual(sb.cleanup(), [])

    def test_sandbox_cleanup_ends_its_members_and_lists_strays(self):
        """工作物件有自己的測試；這裡守的是收尾真的呼叫它（否則父先死的子孫卡住刪除）。"""
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(leases, "LEASE_DIR", Path(d) / "L"),
            mock.patch.object(leases_undo, "list_procs", return_value=[]),
        ):
            sb = sandbox.Sandbox.create()
            with (
                mock.patch.object(sb.procs, "end_members", return_value=([99], 1)),
                mock.patch.object(sb.procs, "strays", return_value=[77]),
            ):
                notes = sb.cleanup()
            self.assertEqual(notes[0], "killed orphan pid 99")
            self.assertEqual([n.split(" ")[0] for n in notes[1:]], ["RESIDUE", "RESIDUE"])
            self.assertIn("77", notes[2])

if __name__ == "__main__":
    unittest.main()
