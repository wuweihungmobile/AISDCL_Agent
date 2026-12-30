"""realverify 副作用租約帳的全種類、重放、abandon、發現式掃描與拒跑出口（DES
RealVerify_SideEffect_Isolation §5；
AT-SE-19／20／26／27／30／41）。

受測模組：`tools/lib/realverify/leases.py`、`leases_undo.py`、`leases_discover.py`、`sandbox.py`。
全部用假家目錄、假排程器、假行程表；真行程 smoke 另見 `tools/probe/realverify_leases_e2e.py`。
WHY：任一條退化，孤兒就會在掌舵者桌面再冒出一次（DEF-200-632 的同型）。
"""

from __future__ import annotations

import contextlib
import ctypes
import io
import itertools
import json
import os
import subprocess
import sys
import threading
import time
import types
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from _bounded_wait import communicate_bounded, join_bounded, wait_for_exit, wait_until
from _bounded_wait import survivors as still_alive
from _platform_helpers import descendant_pids, stdlib_child_python

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

if str(_TOOLS / "lib") not in sys.path:  # bootstrap_lock 以平鋪方式 import
    sys.path.append(str(_TOOLS / "lib"))

import bootstrap_lock  # noqa: E402

from lib import proc_identity, proc_tree, sandbox_scope  # noqa: E402
from lib.realverify import cases as rv_cases  # noqa: E402
from lib.realverify import (  # noqa: E402  # noqa: E402
    cli,
    leases,
    leases_discover,
    leases_undo,
    runner,
    sandbox,
    sched,
)
from lib.realverify.cases import sideeffect_selftest  # noqa: E402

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
                        if n.startswith(sandbox_scope.NAME_PREFIXES)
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
        root = self.ours("AutoSDD_RealVerify_sbx_aaaa1111")
        wt = self.ours("AutoSDD_RealVerify_sbx_aaaa1111_wt")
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
        root = self.ours("AutoSDD_RealVerify_sbx_bbbb2222")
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
        root = self.ours("AutoSDD_RealVerify_sbx_cccc3333")
        self.procs = [(9, "x", f"x {SID}")]
        self.put("r1", "sandbox_root", root)
        self.put("r1", "process", f"sid:{SID}", meta={"keys": [SID]})
        self.sched_tasks["AutoSDD_RealVerify_t"] = "a"
        self.put("r1", "sched_job", "AutoSDD_RealVerify_t")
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
            self.ours("AutoSDD_RealVerify_sbx_dead0001"),
            self.ours("AutoSDD_RealVerify_sbx_live0002"),
        )
        self.alive[100] = (True, None)
        self.identity(dead, 99)
        self.identity(live, 100)
        names = {Path(f.ident).name for f in self.scan() if f.kind == "dir"}
        self.assertEqual(names, {dead.name})

    def test_identityless_dir_needs_to_be_older_than_lease_cap(self):
        old = self.ours("AutoSDD_RealVerify_sbx_old00003")
        self.ours(
            "AutoSDD_RealVerify_sbx_new00004"
        )  # 新目錄：mtime 未過 LEASE_CAP ⇒ 不該被找到
        past = datetime.now().timestamp() - (sandbox_scope.LEASE_CAP + 1) * 60
        os.utime(old, (past, past))
        names = {Path(f.ident).name for f in self.scan() if f.kind == "dir"}
        self.assertEqual(names, {old.name})

    def test_scheduled_task_with_a_sandbox_root_in_its_action(self):
        dead, live = (
            self.ours("AutoSDD_RealVerify_sbx_dead0005"),
            self.ours("AutoSDD_RealVerify_sbx_live0006"),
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

    def test_a_live_lease_owner_protects_items_whose_home_is_already_gone(self):
        """案例會故意刪掉自己的家目錄（RV-SE01 d）；同時在跑的別的 realverify 行程，開頭掃描
        不得把它的排程與逐字稿目錄當孤兒撤掉。主人死了就照舊是孤兒。"""
        gone = self.tmp / "AutoSDD_RealVerify_sbx_gone0008"
        folder = self.tmp / "projects" / sandbox.slug_of(str(gone))
        folder.mkdir(parents=True)
        job = "AutoSDD_HandoffSpawn_gone"
        self.sched_tasks[job] = f'pythonw "{gone}\\tools\\x.py"'
        both = {("sched", job), ("project", str(folder))}
        self.assertEqual({(f.kind, f.ident) for f in self.scan()}, both)
        self.alive[100] = (True, STARTED)
        self.put("run-live", "sched_job", job, pid=100)
        self.put("run-live", "transcript_dir", folder, pid=100)
        self.assertEqual(self.scan(), [])
        self.alive[100] = (False, None)
        self.assertEqual({(f.kind, f.ident) for f in self.scan()}, both)

    def test_job_env_pair_in_action_does_not_fake_a_dead_sandbox(self):
        # OI-20261216-009 鄰案（RV-WP47／56）：OIR 驅動器 Action 帶
        # `--job-env AUTOSDD_TRACE_DIR=<家>\traces`；`KEY=` 不得被吃進沙盒根
        # （否則解成不存在的路徑＝主人已死，活沙盒的排隊排程被別的 realverify 撤掉）。
        live = self.ours("AutoSDD_RealVerify_sbx_live0007")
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
                rf"pythonw C:\t\AutoSDD_RealVerifyProd_{r}\tools\x.py"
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
        root = self.ours("AutoSDD_RealVerify_sbx_aban0007")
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
        root = self.ours("AutoSDD_RealVerify_sbx_aban0008")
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
        gone = projects / sandbox.slug_of(self.tmp / "AutoSDD_RealVerify_sbx_gone0008")
        gone.mkdir(parents=True)
        res = sandbox.sweep_orphans(
            projects=projects,
            sessions=self.tmp / "ses",
            tmp_root=self.tmp,
            dry_run=True,
        )
        self.assertEqual(res["removed"], [gone.name])
        self.assertTrue(gone.exists(), "dry_run 不刪")

    def test_projects_dir_of_another_temp_root_is_never_deleted(self):
        """看不到別的暫存根的家目錄，不能據此判死（OI-20261226-013：曾刪掉別道活沙盒的逐字稿）。"""
        projects, name = self.tmp / "projects", "AutoSDD_RealVerify_sbx_else0009"
        away = [projects / sandbox.slug_of(self.tmp / "other_root" / name),
                projects / sandbox.slug_of(Path(f"{self.tmp}-twin") / name)]
        for d in away:
            d.mkdir(parents=True)
        res = sandbox.sweep_orphans(projects=projects, sessions=self.tmp / "ses", tmp_root=self.tmp)
        self.assertEqual((res["removed"], [d.exists() for d in away]), ([], [True, True]))
        self.assertIn("不在本行程暫存根之下", res["kept"][0][1])

    def foreign(self, tag, *, cwd=None, idle_min=sandbox_scope.LEASE_CAP + 5):
        """別的暫存根留下的逐字稿目錄（壞行、沒有 cwd 的行在前）；回 `(逐字稿目錄, 它的沙盒家)`。"""
        home = self.tmp / "other_root" / f"AutoSDD_RealVerify_sbx_{tag}"
        folder = self.tmp / "projects" / sandbox.slug_of(home)
        (folder / "sid" / "subagents").mkdir(parents=True)
        row = json.dumps({"cwd": str(home) if cwd is None else cwd})
        text = f'壞行\n{{"type": "summary"}}\n{row}\n'
        (folder / "s.jsonl").write_text(text, encoding="utf-8")
        past = datetime.now().timestamp() - idle_min * 60
        for p in (*folder.rglob("*"), folder):
            os.utime(p, (past, past))
        return folder, home

    def sweep(self) -> dict:
        where = {"projects": self.tmp / "projects", "sessions": self.tmp / "ses"}
        res = sandbox.sweep_orphans(**where, tmp_root=self.tmp)
        return {**dict.fromkeys(res["removed"], "刪"), **dict(res["kept"])}

    def test_another_temp_roots_orphan_goes_once_its_own_transcript_proves_the_home_is_gone(self):
        """別的暫存根的孤兒不是永遠不清：逐字稿記的家不在、沒人用、逾 LEASE_CAP 沒動 ⇒ 收。"""
        folder, _home = self.foreign("gone0011")
        self.assertEqual((self.sweep(), folder.exists()), ({folder.name: "刪"}, False))

    def test_another_temp_roots_folder_stays_while_anything_is_uncertain(self):
        """五種不能判死的情形各一個，少看任何一項就會刪掉別道活沙盒的逐字稿。"""
        here, home = self.foreign("live0012")
        home.mkdir(parents=True)
        fresh, _ = self.foreign("fresh013", idle_min=sandbox_scope.LEASE_CAP - 5)
        mute, _ = self.foreign("mute0014", cwd=7)
        elsewhere = self.tmp / "x" / "AutoSDD_RealVerify_sbx_else"
        astray, _ = self.foreign("stray015", cwd=str(elsewhere))
        used, used_home = self.foreign("used0016")
        deep, _ = self.foreign("deep0017")
        os.utime(deep / "sid" / "subagents")  # 只有子代理那層剛動過
        (self.tmp / "ses").mkdir()
        row = json.dumps({"cwd": str(used_home).upper()})
        (self.tmp / "ses" / "4.json").write_text(row, encoding="utf-8")
        got = self.sweep()
        want = {here: "沙盒根仍存在", fresh: "還動過", mute: "沒有對得上的 cwd",
                astray: "沒有對得上的 cwd", used: "有行程在用", deep: "還動過"}
        for folder, why in want.items():
            self.assertIn(why, got[folder.name])
            self.assertTrue(folder.exists(), why)

    def test_an_unreadable_home_is_not_a_missing_home(self):
        """看不到（沒權限、整顆磁碟離線）不等於不在：只有磁碟在、路徑確定沒有才算家不在。"""
        folder, home = self.foreign("deny0018")
        real = Path.stat
        for gone, exc in ((home.name, PermissionError), ("", FileNotFoundError)):
            def stat(path, _gone=gone.casefold(), _exc=exc, **kw):
                if path.name.casefold() == _gone:  # 名字是空的＝磁碟根
                    raise _exc(2, "x")
                return real(path, **kw)
            with self.subTest(exc.__name__), mock.patch.object(Path, "stat", stat):
                got = self.sweep()
            self.assertIn(exc.__name__, got[folder.name])
            self.assertTrue(folder.exists())

    def test_a_true_orphan_under_our_own_temp_root_is_deleted(self):
        orphan = self.tmp / "projects" / sandbox.slug_of(self.tmp / "AutoSDD_RealVerify_sbx_dead10")
        orphan.mkdir(parents=True)
        res = sandbox.sweep_orphans(
            projects=orphan.parent, sessions=self.tmp / "ses", tmp_root=self.tmp
        )
        self.assertEqual((res["removed"], orphan.exists()), ([orphan.name], False))


class RootLockedKeepsIdentityTest(_Fake):
    """`tools/lib/realverify/sandbox.py::_remove_tree`：根被行程 cwd 卡住而刪不掉時，身分檔須留著
    （E2E-SE-18：內容被清空、身分檔一起沒了，主人已死的孤兒就被發現式掃描誤判 live）。"""

    def _locked_rmtree(self, path, **_kw):
        for child in Path(path).iterdir():  # 模擬 Windows：內容清得掉、根因 cwd 佔用刪不掉
            child.unlink()
        raise PermissionError("WinError 32 root is the cwd of another process")

    def test_identity_survives_a_failed_root_removal_and_marks_the_owner_dead(self):
        root = self.tmp / "AutoSDD_RealVerify_sbx_locked1"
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
        root = self.tmp / "AutoSDD_RealVerify_sbx_locked2"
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
        root = self.ours("AutoSDD_RealVerify_sbx_settled1")
        self.put("r9", "sandbox_root", root)
        self.put("r9", "sandbox_root", root, "revoked")
        self.assertEqual(leases.revoke_run("r9"), [])
        rows = leases.read_rows(leases.LEASE_DIR / "r9.jsonl")
        self.assertEqual((rows[-1]["kind"], rows[-1]["state"]), ("run", "closed"))
        before = len(rows)
        leases.revoke_run("r9")
        self.assertEqual(len(leases.read_rows(leases.LEASE_DIR / "r9.jsonl")), before)


class BatchRefusalAndAbandonExitTest(_Fake):
    """AT-SE-20／41：撤不掉的排程列 ⇒ 整批拒跑（rc 2、reason=orphans）；abandon 之後不再拒跑。"""

    def _run(self) -> tuple[int, str, list]:
        ran: list = []
        case = rv_cases.Case("RV-T-orph", "fake", lambda _c: ran.append(1), (), False, False)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"AUTOSDD_HANDBACK_DIR": str(self.tmp / "hb")}), \
                mock.patch("lib.quota_escalation.notify", return_value=0), \
                mock.patch("lib.quota_escalation.queue_notify"), \
                mock.patch.object(runner, "_take", return_value=None), \
                mock.patch.object(leases_discover, "_scan_dirs", return_value=[]), \
                contextlib.redirect_stdout(out):
            rc = runner.run("t", [case], write_ledger=False)
        return rc, out.getvalue(), ran

    def test_unrevocable_job_refuses_the_batch_until_abandoned(self):
        self.put("r1", "sched_job", "AutoSDD_RealVerify_stuck")
        self.sched_tasks["AutoSDD_RealVerify_stuck"] = "a"
        with mock.patch.object(sched, "remove", return_value=1):  # disarm 回非 0、工作仍在
            rc, out, ran = self._run()
            self.assertEqual((rc, ran), (2, []), out)
            self.assertIn("REALVERIFY_VERDICT=fail reason=orphans", out.splitlines()[-1])
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.sweep(abandon="r1", why="短"), 2)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.sweep(abandon="r1", why="測試人工出口的理由"), 0)
            rc, out, ran = self._run()
        self.assertEqual(ran, [1], out)
        self.assertNotIn("reason=orphans", out)

    def test_abandoned_match_ignores_slash_and_case_form(self):
        root = self.ours("AutoSDD_RealVerify_sbx_form0008")
        spelled = str(root).replace(os.sep, "/")
        if os.path.normcase("A") == os.path.normcase("a"):
            spelled = spelled.upper()
        self.put("r1", "sandbox_root", spelled)
        leases.abandon("r1", "放棄這個沙盒根的帳")
        with mock.patch.object(
            leases_discover, "_scan_dirs",
            return_value=[leases_discover.Finding("dir", str(root), "x")],
        ):
            found = leases_discover.scan(NOW, tmp_root=self.tmp, projects=self.tmp / "p",
                                         sessions=self.tmp / "s")
        self.assertEqual([f.action for f in found if f.kind == "dir"], ["note"])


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
        box = self.tmp / "AutoSDD_RealVerify_sbx_dr1"
        other = self.tmp / "AutoSDD_RealVerify_sbx_dr1x"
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


# 工作物件劇本的兩個「世界」，同一組斷言：模擬世界（記憶體行程表＋kernel32／ntdll 契約）每個
# 平台都跑，只換掉 `proc_tree` 看到的作業系統，被測的指派／放行／收尾／列舉是真程式；真世界
# （真行程＋真 Job Object）在 Windows 再跑一次、順便核對模擬沒走樣。子孫繼承成員資格、脫離
# 工作、ctypes 結構佈局是核心的行為，只有真世界證得了。
_SUSPENDED, _BREAKAWAY_OK = 0x4, 0x800


class _FakeProc:
    def __init__(self, pid, ppid, script):
        self.pid, self.ppid, self.born, self.script = pid, ppid, pid, script
        self._handle = pid  # Popen 的 Handle 是 int 子類
        self.returncode, self.suspended, self.stdout, self.child = None, False, io.BytesIO(), None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("fake", timeout)
        return self.returncode

    def kill(self):
        if self.returncode is None:
            self.returncode = 1


class FakeJobWorld:
    """行程腳本：`sleep` 一直活著；`ran` 一放行就印字收工；`spawner` 一放行就起一支子行程。"""

    def __init__(self, case):
        self.procs, self.jobs, self.refuse_assign = {}, {}, False
        self._ids = itertools.count(1000, 4)
        lib_path = list(sys.path)
        for target, name, value in (
                (proc_tree, "os", types.SimpleNamespace(name="nt", path=os.path)),
                (proc_tree, "sys", types.SimpleNamespace(platform="win32", path=lib_path)),
                (proc_tree, "subprocess", types.SimpleNamespace(
                    Popen=self._popen, PIPE=subprocess.PIPE,
                    TimeoutExpired=subprocess.TimeoutExpired)),
                (ctypes, "WinDLL", self._load),
                (proc_identity, "created_filetime",
                 lambda pid: getattr(self.procs.get(pid), "born", None)),
                (proc_identity, "pid_alive", self.alive),
                (bootstrap_lock, "list_pid_ppid_pairs_windows", self._pairs)):
            patch = mock.patch.object(target, name, value, create=True)
            patch.start()
            case.addCleanup(patch.stop)

    # ---- 行程表 ----
    def _new(self, ppid=1, script="sleep"):
        proc = _FakeProc(next(self._ids), ppid, script)
        self.procs[proc.pid] = proc
        return proc

    def _run(self, proc):
        proc.suspended = False
        if proc.script == "ran":
            proc.stdout, proc.returncode = io.BytesIO(b"ran\n"), 0
        elif proc.script == "spawner":
            proc.child = self._child_of(proc)

    def _child_of(self, parent):
        child = self._new(ppid=parent.pid)
        for job in self.jobs.values():  # 核心契約：成員起的子行程自動是成員
            if parent.pid in job["pids"]:
                job["pids"].add(child.pid)
        return child

    def _popen(self, args, creationflags=0, **_kw):
        proc = self._new(script=args[0])
        proc.suspended = bool(creationflags & _SUSPENDED)
        if not proc.suspended:
            self._run(proc)
        return proc

    def _pairs(self):
        return [(p.pid, p.ppid) for p in self.procs.values() if p.returncode is None]

    def alive(self, pid):
        return pid in self.procs and self.procs[pid].returncode is None

    # ---- kernel32／ntdll 契約 ----
    def _load(self, name, **_kw):
        if name == "ntdll":
            def resume(handle):
                self._run(self.procs[handle])
                return 0

            return types.SimpleNamespace(NtResumeProcess=resume)

        def create(*_a):
            handle = next(self._ids)
            self.jobs[handle] = {"flags": 0, "pids": set()}
            return handle

        def set_info(job, klass, info, _size):
            assert klass == 9, klass  # JobObjectExtendedLimitInformation
            self.jobs[job]["flags"] = info[4]
            return 1

        def assign(job, handle):
            if self.refuse_assign or not self.alive(handle):
                return 0
            self.jobs[job]["pids"].add(handle)
            return 1

        def terminate(job, code):
            for pid in self.jobs[job]["pids"]:
                if self.alive(pid):
                    self.procs[pid].returncode = code
            return 1

        def query(job, klass, buf, _size, _ret):
            live = sorted(p for p in self.jobs[job]["pids"] if self.alive(p))
            if klass == 1:  # BasicAccountingInformation：第 10 格＝ActiveProcesses
                buf[10] = len(live)
                return 1
            assert klass == 3, klass  # BasicProcessIdList：兩個 DWORD＋size_t 陣列
            dwords = ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint32))
            dwords[0] = dwords[1] = len(live)
            first = 8 // ctypes.sizeof(ctypes.c_size_t)
            buf[first:first + len(live)] = live
            return 1

        return types.SimpleNamespace(
            CreateJobObjectW=create, SetInformationJobObject=set_info,
            AssignProcessToJobObject=assign, TerminateJobObject=terminate,
            QueryInformationJobObject=query, CloseHandle=lambda _job: 1)

    # ---- 劇本 ----
    def spawn(self):
        return self._new()

    def spawn_parent(self):
        return self._new()

    def kids(self, parent):
        return [self._child_of(parent).pid]

    def kill_parent(self, parent):
        parent.kill()

    def spawn_with_window(self, procs):
        root = proc_tree.popen_into(procs, ["spawner"])
        return root, root.child.pid

    def breakaway(self, procs, member):
        """成員以 `CREATE_BREAKAWAY_FROM_JOB` 起子行程：工作物件沒開放就是拒絕存取。"""
        denied = any(member.pid in j["pids"] and not j["flags"] & _BREAKAWAY_OK
                     for j in self.jobs.values())
        return (1, b"access denied") if denied else (0, b"")

    def spawn_member(self):
        return self._new()

    def start(self, procs):
        return proc_tree.popen_into(procs, ["ran"], stdout=subprocess.PIPE)

    def track(self, _proc):
        pass

    def exit_code(self, proc):
        assert proc.returncode is not None, f"行程仍暫停／未結束 pid={proc.pid}"
        return proc.returncode

    def assignment_fails(self):
        return mock.patch.object(self, "refuse_assign", True)


class RealJobWorld:
    """真行程、真 Job Object（只有 Windows 會被選用）。角色全是本測試自己起的假行程。"""

    def __init__(self, case):
        self.case = case
        self.base = getattr(sys, "_base_executable", sys.executable)  # 不經 venv 轉接層
        self.alive = proc_identity.pid_alive

    def spawn(self, code="import time; time.sleep(60)", **kw):
        kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
        proc = subprocess.Popen([self.base, "-c", code], **kw)  # noqa: S603
        self.case.addCleanup(proc_tree.kill_tree, proc)
        return proc

    def spawn_parent(self):
        if sys.platform != "win32":
            raise AssertionError("真世界只給 Windows")
        line = "ping -n 60 127.0.0.1 >nul"
        parent = subprocess.Popen(["cmd", "/c", line],  # noqa: S603,S607
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.case.addCleanup(proc_tree.kill_tree, parent)
        return parent

    def kids(self, parent):
        wait_until(lambda: len(descendant_pids(parent.pid)) >= 2, "cmd 的子行程（conhost＋ping）",
                   producer=parent)
        return descendant_pids(parent.pid)

    def kill_parent(self, parent):
        parent.kill()  # 只砍父（案例 `proc.kill()` 的形狀）
        wait_for_exit(parent)
        # 只收建立時刻不早於父者：父行程編號被回收時，掌舵者的視窗（父行程早已結束）會冒充成子行程
        # 而被單獨砍掉（2026-12-26 14:56 主控視窗無預警消失，OI-20261226-018；
        # 同型前例 OI-20261210-020 只修了 descendant_pids，所以這裡改用它）
        for pid in descendant_pids(parent.pid):
            self.case.addCleanup(self._kill_if_same, pid, proc_identity.created_filetime(pid))

    def _kill_if_same(self, pid, born):
        if sys.platform != "win32":
            return
        if born is not None and proc_identity.created_filetime(pid) == born:
            argv = ["/F", "/PID", str(pid)]
            subprocess.run(["taskkill", *argv],  # noqa: S603,S607
                           capture_output=True, check=False)

    def spawn_with_window(self, procs):
        code = ("import subprocess, sys, time; g = subprocess.Popen([sys.executable, '-c',"
                " 'import time; time.sleep(60)'], creationflags=0x08000000);"
                " print(g.pid, flush=True); time.sleep(60)")
        real = proc_tree._open_handle  # noqa: SLF001

        def slow(proc):
            time.sleep(1.0)  # 拉開「起好→指派」的空窗（實測是忙執行緒搶 GIL）
            return real(proc)

        with mock.patch.object(proc_tree, "_open_handle", side_effect=slow):
            root = proc_tree.popen_into(procs, [self.base, "-c", code], stdout=subprocess.PIPE,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.case.addCleanup(root.stdout.close)
        self.case.addCleanup(proc_tree.kill_tree, root)
        self.case.addCleanup(procs.end_members)
        lines: list[bytes] = []
        reader = threading.Thread(target=lambda: lines.append(root.stdout.readline()), daemon=True)
        reader.start()
        join_bounded(reader, ceiling=60)  # 沒放行的子行程不會印：要紅，不要卡死
        return root, int(lines[0])

    def spawn_member(self):
        code = ("import subprocess, sys; sys.stdin.read(); subprocess.Popen([sys.executable, '-c',"
                " 'pass'], creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB).wait()")
        return self.spawn(code, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def breakaway(self, _procs, member):
        _out, err = communicate_bounded(member, b"")
        return member.returncode, err

    def start(self, procs):
        return proc_tree.popen_into(procs, [self.base, "-c", "print('ran')"],
                                    stdout=subprocess.PIPE,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def track(self, proc):
        self.case.addCleanup(proc.stdout.close)
        self.case.addCleanup(wait_for_exit, proc)
        self.case.addCleanup(proc.kill)

    def exit_code(self, proc):
        return wait_for_exit(proc, stall=20)

    @contextlib.contextmanager
    def assignment_fails(self):
        k32 = proc_tree._kernel32()  # noqa: SLF001
        k32.AssignProcessToJobObject = lambda *_a: 0
        with mock.patch.object(proc_tree, "_kernel32", return_value=k32):
            yield


#: Windows 上兩個世界都跑；其他平台沒有 Job Object，跑模擬世界。
WORLDS = (FakeJobWorld, RealJobWorld) if sys.platform == "win32" else (FakeJobWorld,)


def in_every_world(method):
    """劇本逐世界各跑一次，世界之間清乾淨。"""
    def run(self):
        for world in WORLDS:
            with self.subTest(world=world.__name__):
                try:
                    self.world = world(self)
                    method(self)
                finally:
                    self.doCleanups()

    run.__name__, run.__doc__ = method.__name__, method.__doc__
    return run


class SandboxOwnedProcsTest(unittest.TestCase):
    """收尾只結束「本沙盒工作物件的成員」，不靠 pid／ppid 猜（獨立 QA s15 P1：pid 回收誤殺）。
    劇本在上面每個世界各跑一次（模擬世界各平台、真 Job Object 限 Windows）。"""

    def setUp(self):
        self.tree, self.ident, self.lock = proc_tree, proc_identity, bootstrap_lock

    def sandbox_procs(self):
        procs = self.tree.SandboxProcs()
        self.addCleanup(procs.close)
        return procs

    def parent_with_child(self, procs, *, own_first):
        parent = self.world.spawn_parent()
        if own_first:
            procs.append(parent)
        kids = self.world.kids(parent)
        if not own_first:
            procs.append(parent)
        self.world.kill_parent(parent)
        survivors = [pid for pid in kids if self.world.alive(pid)]
        self.assertTrue(survivors, "前提：子行程活過父行程")
        return survivors

    @in_every_world
    def test_orphan_of_a_dead_parent_is_terminated_as_a_member(self):
        procs = self.sandbox_procs()
        survivors = self.parent_with_child(procs, own_first=True)
        self.assertEqual(procs.strays(settle_s=0), [])  # 成員不算脫逃
        killed, left = procs.end_members()
        self.assertTrue(set(survivors) <= set(killed), (killed, survivors))
        self.assertEqual((left, still_alive(survivors, self.world.alive), procs.strays()),
                         (0, [], []))

    @in_every_world
    def test_child_started_before_assignment_is_listed_and_not_terminated(self):
        procs = self.sandbox_procs()
        survivors = self.parent_with_child(procs, own_first=False)
        killed, _left = procs.end_members()
        self.assertFalse(set(killed) & set(survivors), (killed, survivors))
        self.assertTrue(set(procs.strays(settle_s=0)) & set(survivors))
        self.assertTrue(all(map(self.world.alive, survivors)))

    @in_every_world
    def test_processes_that_are_not_members_survive_whatever_the_ppid_table_says(self):
        procs = self.sandbox_procs()
        older = self.world.spawn()  # 舊父殘留的行程：比沙盒子行程早出生
        time.sleep(0.05)
        root = self.world.spawn()
        procs.append(root)
        time.sleep(0.05)
        grandchild = self.world.spawn()  # 舊父殘留行程之後起的子孫
        reused = self.world.spawn()  # pid 被回收後的新行程
        child = self.world.spawn()  # 通過逐層驗證的非成員：只列、不殺
        table = [(older.pid, root.pid), (grandchild.pid, older.pid), (child.pid, root.pid)]
        with mock.patch.object(self.lock, "list_pid_ppid_pairs_windows", return_value=table):
            killed, _left = procs.end_members()
            strays = procs.strays(settle_s=0)
        others = {older.pid, grandchild.pid, reused.pid, child.pid}
        self.assertIn(root.pid, killed)  # 成員另有 conhost
        self.assertEqual((set(killed) & others, strays), (set(), [child.pid]))
        self.assertEqual([p.poll() for p in (older, grandchild, reused, child)], [None] * 4)

    @in_every_world
    def test_unverifiable_root_lists_nothing(self):
        procs = self.sandbox_procs()
        root = self.world.spawn()
        child = self.world.spawn()
        list.append(procs, root)
        table = [(child.pid, root.pid)]
        with mock.patch.object(self.lock, "list_pid_ppid_pairs_windows", return_value=table):
            self.assertEqual(procs.strays(settle_s=0), [child.pid])
            real = self.ident.created_filetime
            with mock.patch.object(self.ident, "created_filetime",  # 只有根讀不到
                                   side_effect=lambda p: None if p == root.pid else real(p)):
                self.assertEqual(procs.strays(settle_s=0), [])
            root.kill()
            wait_for_exit(root)
            with mock.patch.object(root, "_handle", None):  # 視同 handle 已放掉（真的放掉會讓清理
                self.assertEqual(procs.strays(settle_s=0), [])  # 對回收過的 pid 下手）

    @in_every_world
    def test_every_appended_process_becomes_a_member(self):
        procs = self.sandbox_procs()
        first, second = self.world.spawn(), self.world.spawn()
        procs.extend([first, second])
        self.assertTrue({first.pid, second.pid} <= procs._member_ids())  # noqa: SLF001

    @in_every_world
    def test_popen_into_leaves_no_window_before_assignment(self):
        procs = self.sandbox_procs()
        _root, grandchild = self.world.spawn_with_window(procs)
        self.assertIn(grandchild, procs._member_ids())  # noqa: SLF001

    @in_every_world
    def test_member_can_still_break_away(self):
        """產品的脫離式 spawn（`CREATE_BREAKAWAY_FROM_JOB`）在沙盒裡不得變成拒絕存取。"""
        procs = self.sandbox_procs()
        member = self.world.spawn_member()
        procs.extend([member])
        code, err = self.world.breakaway(procs, member)
        self.assertEqual(code, 0, err)


class PopenIntoBranchTest(unittest.TestCase):
    """`popen_into` 的失敗分支（獨立 QA s29 突變缺口）：任一條退化都會留下永遠暫停的行程，
    或把好好的子行程弄死／弄丟旗標。世界同上。"""

    def setUp(self):
        self.tree, self.started = proc_tree, []

    def track(self, proc):
        self.started.append(proc)
        self.world.track(proc)

    @in_every_world
    def test_a_failing_append_still_resumes_the_child(self):
        case = self
        self.started.clear()

        class Refusing(list):
            def append(self, proc):
                case.track(proc)
                raise RuntimeError("登記失敗")

        with self.assertRaises(RuntimeError):
            self.world.start(Refusing())
        proc = self.started[0]
        self.assertEqual(self.world.exit_code(proc), 0)
        self.assertEqual(proc.stdout.read().strip(), b"ran")

    @in_every_world
    def test_a_failed_job_assignment_leaves_the_child_running(self):
        procs = self.tree.SandboxProcs()
        self.addCleanup(procs.close)
        with self.world.assignment_fails():
            proc = self.world.start(procs)
        self.track(proc)
        self.assertEqual(self.world.exit_code(proc), 0)
        self.assertEqual(proc.stdout.read().strip(), b"ran")
        self.assertNotIn(proc.pid, procs._member_ids())  # noqa: SLF001

    @in_every_world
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
                            self.world.start(procs)
                    finally:
                        self.track(procs[0])
                self.assertNotEqual(self.world.exit_code(procs[0]), 0)

    @in_every_world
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
    """leases.py 帳格式與 `sessionctl/realverify_orphans.py` 的讀端常數相等（改格式就要同步，
    REQ-SE-36）。"""

    def test_reader_constants_equal_the_writer(self):
        from lib.sessionctl import realverify_orphans  # noqa: PLC0415

        self.assertEqual(realverify_orphans.PENDING, leases._PENDING)  # noqa: SLF001
        self.assertEqual(realverify_orphans.SCHED_KIND, "sched_job")
        self.assertEqual(
            (realverify_orphans.SCHED_KIND,), leases.KINDS
        )  # status 只讀排程種類（見 leases.KINDS 註解）
        self.assertEqual(
            Path.home().joinpath(*realverify_orphans.LEASE_DIR_PARTS),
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

class RenamedPrefixTest(_Fake):
    """2026-12-26 改名（OI-20261215-001）：舊前綴只認不產生；四個自證名稱不得被當成沙盒物。"""

    OLD_DIRS = ("AutoSDD_RV_sbx_dead0009", "AutoSDD_RVprod_20261125T101010-1-abcdef")

    def found(self) -> set[str]:
        rows = leases_discover.scan(NOW, tmp_root=self.tmp, projects=self.tmp / "projects",
                                    sessions=self.tmp / "ses")
        return {Path(f.ident).name for f in rows}

    def test_leftovers_with_the_old_prefixes_are_still_collected(self):
        for name in self.OLD_DIRS:
            box = self.ours(name)
            self.assertTrue(leases_undo.name_is_ours(box), name)
        past = datetime.now().timestamp() - (sandbox_scope.LEASE_CAP + 1) * 60
        os.utime(self.tmp / self.OLD_DIRS[0], (past, past))
        self.sched_tasks["AutoSDD_RV_stray"] = "pythonw -c pass"
        self.assertEqual(self.found(), {*self.OLD_DIRS, "AutoSDD_RV_stray"})
        self.assertIsNotNone(sandbox_scope.sandbox_home(self.tmp / self.OLD_DIRS[0] / "a"))
        self.assertTrue(sandbox_scope.is_sandbox(self.tmp / "C--T-AutoSDD-RV-sbx-gone0009"))
        self.assertEqual(sched.rv_name("AutoSDD_RV_x"), "AutoSDD_RV_x")
        self.assertEqual(sched.rv_name("x"), "AutoSDD_RealVerify_x")
        # 突變：只認新前綴 ⇒ 舊殘留排程掃不到（本格因此不是空轉）
        with mock.patch.object(sandbox_scope, "NAME_PREFIXES", ("AutoSDD_RealVerify_",)):
            self.assertNotIn("AutoSDD_RV_stray", self.found())

    def test_the_four_self_proof_names_are_not_taken_for_sandbox_things(self):
        heads = (sideeffect_selftest.UNRECORDED_PREFIX, sideeffect_selftest.LEAK_PREFIX,
                 sandbox_scope.OUTPUT_PREFIX, sandbox_scope.PROD_PREFIX)
        for head in heads:
            self.assertFalse(head.startswith(sandbox_scope.NAME_PREFIXES), head)
            self.assertIsNone(sandbox_scope.sandbox_home(self.tmp / f"{head}deadbeef"), head)
        for head in heads[:2]:  # 排程名：不入帳也不得被「前綴殘留」規則撤掉
            self.sched_tasks[f"{head}deadbeef"] = "pythonw -c pass"
        self.assertEqual(self.found(), set())
        # 突變：名字若寫成帶底線的 `AutoSDD_RealVerify_…` 就會被當殘留撤掉
        self.sched_tasks["AutoSDD_RealVerify_Unrecorded_deadbeef"] = "pythonw -c pass"
        self.assertEqual(self.found(), {"AutoSDD_RealVerify_Unrecorded_deadbeef"})


class _TableApi:
    """假行程表（`WinApi` 同名介面）：`table[pid] = (父 pid, 建立時刻)`；handle 就是 pid。"""

    def __init__(self, table, late=None):
        self.table, self.late, self.dead = dict(table), dict(late or {}), []

    def snapshot(self):
        return [(p, row[0]) for p, row in self.table.items() if p not in self.dead]

    def open(self, pid):
        return pid if pid in self.table else None

    def created(self, handle):
        return self.table[handle][1]

    def terminate(self, handle):
        self.dead.append(handle)
        self.table.update(self.late)  # 砍第一支之後才生出來的子行程
        self.late = {}
        return True

    def running(self, handle):
        return False

    def close(self, handle):
        pass


class VerifiedTreeKillTest(unittest.TestCase):
    """OI-20261226-018：父行程編號相同不代表是子行程——回收的編號會讓無關視窗「像」子孫。"""

    #: 10＝本行程、5＝它的父；100＝要砍的根（生於 50）。200 是掌舵者的視窗：父行程編號恰為 100，
    #: 但生於 20（早於根）；201 是它的子行程。300／301＝真子、真孫；302 掛在真子下但早於真子。
    TABLE = {5: (0, 1), 10: (5, 2), 100: (10, 50), 200: (100, 20), 201: (200, 60),
             300: (100, 55), 301: (300, 57), 302: (300, 52), 303: (100, None)}

    def kill(self, pid, born=None, *, table=None, late=None):
        api = _TableApi(table or self.TABLE, late)
        killed, notes = proc_tree.kill_pid_tree(pid, born, api=api, self_pid=10)
        self.assertEqual(sorted(api.dead), sorted(killed))
        return killed, notes

    def test_only_descendants_born_after_their_direct_parent_are_killed_leaf_first(self):
        killed, notes = self.kill(100, 50)
        self.assertEqual((killed, notes), ([301, 300, 100], []))

    def test_root_born_time_must_match_exactly_and_be_readable(self):
        self.assertEqual(self.kill(100, 51), ([], ["born_mismatch"]))
        self.assertEqual(self.kill(303), ([], ["born_unreadable"]))
        self.assertEqual(self.kill(999), ([], ["open_failed"]))
        self.assertEqual(self.kill(0)[0], [])

    def test_self_and_ancestors_are_never_killed(self):
        for pid in (10, 5):
            self.assertEqual(self.kill(pid), ([], ["self_or_ancestor"]), pid)
        # 掛在目標樹裡的自己（快照成環）也不收
        table = {**self.TABLE, 10: (100, 70), 5: (0, 1)}
        self.assertNotIn(10, self.kill(100, table=table)[0])

    def test_a_recycled_parent_number_is_not_an_ancestor(self):
        # 本行程的父編號 5 後來被別人拿走（生得比本行程晚）⇒ 它不是祖先，可以砍
        self.assertEqual(self.kill(5, table={**self.TABLE, 5: (0, 9)}), ([5], []))

    def test_a_child_born_during_the_kill_is_swept(self):
        self.assertIn(400, self.kill(100, late={400: (301, 80)})[0])

    def test_kill_matching_rereads_the_list_before_killing(self):
        answers = iter([[11, 12], [12, 13]])
        with mock.patch.object(proc_identity, "created_filetime", return_value=7), \
                mock.patch.object(proc_tree, "kill_pid_tree",
                                  side_effect=lambda pid, born: ([pid], [])) as kill:
            self.assertEqual(proc_tree.kill_matching(lambda: next(answers)), [12])
        self.assertEqual(kill.call_args_list, [mock.call(12, 7)])

    def test_revoke_refuses_keys_too_short_to_identify_a_sandbox(self):
        with mock.patch.object(leases_undo, "list_procs",
                               return_value=[(55, "claude.exe", "claude.exe")]), \
                mock.patch.object(leases_undo, "kill_pid") as kill:
            self.assertEqual(leases_undo.revoke_process({"keys": ["claude"]})[0], "unverified")
        kill.assert_not_called()

    def test_a_chinese_command_line_of_another_process_is_still_listed(self):
        """PowerShell 5.1 預設以 CP950 輸出，「功許蓋」的第二個位元組是反斜線 ⇒ JSON 曾解不開。"""
        mark = "功許蓋_rvlist"
        child = subprocess.Popen(
            [stdlib_child_python(), "-c", "import time; time.sleep(60)", mark],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        got = {pid: cmd for pid, _name, cmd in leases_undo.list_procs()}
        self.assertIn(child.pid, got)
        if os.name == "nt":
            self.assertIn(mark, got[child.pid])


if __name__ == "__main__":
    unittest.main()
