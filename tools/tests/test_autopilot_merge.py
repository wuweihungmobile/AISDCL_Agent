"""`autopilot merge` 的驗收（TCS-Autopilot-20261125 §2.3 `MG::`；REQ-AP-MG-01～03、REQ-AP-WT-01）。

全部用真 git 於拋棄式 repo（含真 `git worktree`、真 clone、真 junction）；只有「全套」以縫注入
（AC-MG-01c 明文：縫＝假 pre-push）。意圖（Rule 9）：每條斷言都對應一個「修法被還原就必紅」的
突變（MU-MG-1～17），不是只看函式有回傳值。受測模組：`tools/lib/autopilot/merge.py`、
`tools/lib/autopilot/carrier.py`、`tools/lib/autopilot/ledgersplit.py`。
"""

from __future__ import annotations

import ast
import functools
import importlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import drop_tree, tempfile
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from test_ciwait_gate import FIXED, NOW, Hub, red, run_row  # noqa: E402
from test_realverify_prd_coverage import _entry, _mini_root  # noqa: E402

from lib import endurance_env  # noqa: E402
from lib.autopilot import (  # noqa: E402
    backend_leg,
    childenv,
    cimap,
    cipreflight,
    container_legs,
    engine_bridge_leg,
    linuxleg,
    outcome,
    precheck,
    pushgate,
    redgate,
)
from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import merge as mg  # noqa: E402
from lib.autopilot import platform_skips as estimate  # noqa: E402
from lib.autopilot.failure_evidence import FailureEvidence, extract_failed_tests  # noqa: E402
from lib.ciwait import gate, population  # noqa: E402
from lib.realverify import coverage, coverage_sources, ledger  # noqa: E402

LEDGER = "docs/06_quality/AutoSDD_Defect_Log.md"
_GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.example",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.example",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def setUpModule() -> None:
    """非綠守衛預設放行：拋棄式 repo 沒有 GitHub 可問。守衛的案例（`RedGateMergeTest`）換回真的。"""
    p = mock.patch.object(redgate, "ask", return_value=redgate.PASS)
    p.start()
    unittest.addModuleCleanup(p.stop)


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, **_GIT_ENV},
    )
    if check and proc.returncode:
        raise AssertionError(f"git {args} rc={proc.returncode}: {proc.stderr}")
    return proc.stdout.strip()


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class FakeSuite:
    """假 pre-push：記錄每次呼叫時 clone 的檢出 HEAD；`cand_legs` 非空＝紅。"""

    def __init__(self, head: str):
        self.head, self.cand_legs, self.calls, self.envs = head, [], [], []

    def __call__(self, clone, env, stdin, log):
        local = _git(Path(clone), "rev-parse", "HEAD")
        self.calls.append(local)
        self.envs.append(
            (
                dict(env),
                (Path(clone) / ".git" / "autopilot-clone").is_file(),
                (Path(clone) / ".env").exists(),
            )
        )
        legs = self.cand_legs
        return mg.SuiteResult(1 if legs else 0, list(legs), "tail")


class World:
    """拋棄式主樹＋一支真 `git worktree` 代理分支。"""

    def __init__(self, tc: unittest.TestCase, parent: Path | None = None):
        self.root = Path(tempfile.mkdtemp(prefix="ap_world_"))
        tc.addCleanup(drop_tree, self.root)
        self.main, self.home, self.tmp = (
            (parent or self.root) / "main",
            self.root / "home",
            self.root / "tmp",
        )
        self.tmp.mkdir()
        self.venv = self.root / "venv"
        _write(self.venv, "marker.txt", "keep")
        self.main.mkdir()
        _git(self.main, "init", "-q", "-b", "main")
        _write(self.main, ".gitignore", ".env\n.dev_env_state.json\n.hypothesis/\n")
        _write(self.main, "a.txt", "a0\n")
        _write(self.main, LEDGER, "| ID | 狀態 |\n|---|---|\n| DEF-1-001 | fixed |\n")
        _git(self.main, "add", "-A")
        _git(self.main, "commit", "-q", "-m", "base")
        self.base = _git(self.main, "rev-parse", "HEAD")

    def agent(self, name: str = "worktree-agent-x") -> Path:
        wt = self.root / f"wt-{name}"
        _git(self.main, "worktree", "add", "-q", "-b", name, str(wt), "HEAD")
        return wt

    def commit(self, repo: Path, files: dict[str, str], msg: str) -> str:
        for rel, text in files.items():
            _write(repo, rel, text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", msg)
        return _git(repo, "rev-parse", "HEAD")

    def head(self) -> str:
        return _git(self.main, "rev-parse", "HEAD")

    def run(self, branch: str = "worktree-agent-x", suite: FakeSuite | None = None, **kw):
        suite = suite or FakeSuite(self.head())
        args = {
            "main": self.main,
            "home": self.home,
            "suite": suite,
            "venv_src": self.venv,
            "tmp_root": self.tmp,
            "prove": lambda c, e: (True, []),
            "verify_env": lambda m, c, e: [],
            "base_env": {"PATH": os.environ.get("PATH", "")},
            "same_volume": True,
            "objects": 0,
        }
        args.update(kw)
        return mg.merge(branch, **args), suite


class MergeTest(unittest.TestCase):
    """`tools/lib/autopilot/merge.py`：W11b2 形狀、冪等、紅不 ff、帳本尾端、清理、鎖。"""

    def test_rebase_or_conflict_bundle(self) -> None:
        """AC-MG-01a：代理落後、主線已前進 ⇒ rebase 成功；有衝突 ⇒ conflict＋衝突包、不留狀態。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        w.commit(w.main, {"main_new.txt": "m\n"}, "main moved on")  # W6 已在主線
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual((w.main / "agent.txt").read_text(encoding="utf-8"), "x\n")
        self.assertTrue((w.main / "main_new.txt").exists())
        # 衝突：兩邊改同一檔
        wt2 = w.agent("worktree-agent-y")
        w.commit(wt2, {"a.txt": "agent side\n"}, "agent edits a")
        w.commit(w.main, {"a.txt": "main side\n"}, "main edits a")
        head = w.head()
        res, suite = w.run("worktree-agent-y")
        self.assertEqual(res.verdict, "conflict", res)
        self.assertEqual(w.head(), head, "主樹不得被動")
        self.assertEqual(suite.calls, [], "衝突時不得跑全套")
        bundles = list((w.home / "autopilot").glob("conflict-*"))
        self.assertEqual(len(bundles), 1)
        self.assertTrue(any(p.name.endswith(".theirs") for p in bundles[0].iterdir()))
        self.assertFalse((w.main / ".git" / "CHERRY_PICK_HEAD").exists())
        self.assertEqual([p.name for p in w.tmp.iterdir()], [], "clone 必須被移除")

    def test_idempotent_rerun(self) -> None:
        """AC-MG-01b：同指令重跑 ⇒ noop（patch-id 略過；MU-MG-1）。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        self.assertEqual(w.run()[0].verdict, "ok")
        head = w.head()
        res, suite = w.run()
        self.assertEqual(res.verdict, "noop", res)
        self.assertEqual((w.head(), suite.calls), (head, []))
        # 分支還在、但提交已被主線吸收（patch-id 相同）⇒ 同樣 noop，不重複套用
        wt2 = w.agent("worktree-agent-z")
        w.commit(wt2, {"agent.txt": "x\n", "z.txt": "z\n"}, "same+more")
        w.commit(w.main, {"z.txt": "z\n", "agent.txt": "x\n"}, "same content, different commit")
        res3, suite3 = w.run("worktree-agent-z")
        self.assertEqual(
            (res3.verdict, suite3.calls), ("noop", []), res3
        )  # patch-id 相同 ⇒ 不重複套用

    def test_red_suite_keeps_main(self) -> None:
        """AC-MG-01c：全套紅 ⇒ red、主樹 HEAD 不動（MU-MG-2：紅時仍 ff）。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        suite = FakeSuite(w.head())
        suite.cand_legs = ["❌ root-infra：guard 失敗"]
        head = w.head()
        res, _ = w.run(suite=suite)
        self.assertEqual(res.verdict, "red", res)
        self.assertEqual(w.head(), head)
        self.assertIn("root-infra", res.line)

    def test_ledger_changes_moved_to_tail(self) -> None:
        """AC-MG-01d：帳本變更散在三個提交 ⇒ 結果中帳本只出現在尾端單一提交（MU-MG-4）。"""
        w = World(self)
        wt = w.agent()
        for i in (1, 2, 3):
            w.commit(
                wt,
                {
                    f"f{i}.txt": f"{i}\n",
                    LEDGER: f"| ID | 狀態 |\n|---|---|\n| DEF-1-00{i + 1} | open |\n",
                },
                f"c{i}",
            )
        self.assertEqual(w.run()[0].verdict, "ok")
        log = _git(w.main, "log", "--format=%h", f"{w.base}..HEAD").split()
        touched = [_git(w.main, "show", "--name-only", "--format=", h).split() for h in log]
        with_ledger = [t for t in touched if LEDGER in t]
        self.assertEqual(len(log), 4, "三個程式提交＋一個尾端帳本提交")
        self.assertEqual(with_ledger, [[LEDGER]], "帳本只准在尾端提交，且該提交只含帳本")
        self.assertEqual(touched[0], [LEDGER], "log 最新在前：尾端帳本提交")
        self.assertIn("DEF-1-004", (w.main / LEDGER).read_text(encoding="utf-8"))

    def test_cleanup_no_force(self) -> None:
        """AC-MG-01e：清理用 `worktree remove`（不帶 --force）；worktree／代理分支回到起始集合。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        wts0 = _git(w.main, "worktree", "list", "--porcelain").count("worktree ")
        argv: list[list[str]] = []

        def spy(cmd, *a, **k):
            argv.append(list(cmd))
            return subprocess.run(cmd, *a, **k)

        self.assertEqual(w.run(git_runner=spy)[0].verdict, "ok")
        removes = [c for c in argv if "worktree" in c and "remove" in c]
        self.assertEqual(len(removes), 1)
        self.assertNotIn("--force", removes[0])
        self.assertFalse(any(c[-1:] == ["-D"] or "-D" in c for c in argv), "不得以 branch -D 強刪")
        self.assertEqual(_git(w.main, "branch", "--list", "worktree-agent-*"), "")
        self.assertEqual(
            _git(w.main, "worktree", "list", "--porcelain").count("worktree "), wts0 - 1
        )

    def test_lock_and_dirty(self) -> None:
        """AC-MG-01f：鎖存在 ⇒ busy；主樹髒 ⇒ dirty。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        w.home.mkdir(parents=True, exist_ok=True)
        (w.home / "autopilot.lock").write_text(f"pid={os.getpid()}\n", encoding="utf-8")
        self.assertEqual(w.run()[0].verdict, "busy")
        (w.home / "autopilot.lock").unlink()
        _write(w.main, "dirty.txt", "x")
        res, suite = w.run()
        self.assertEqual((res.verdict, suite.calls), ("dirty", []))
        self.assertFalse((w.home / "autopilot.lock").exists(), "鎖必須在離開時釋放")

    def test_repin_blocked(self) -> None:
        """AC-MG-01g：`repin` 縫回問題 ⇒ repin_blocked、全套未跑、主樹不動。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        head = w.head()
        res, suite = w.run(repin=lambda clone, env, base: ["淨額超過單輪上限"])
        self.assertEqual((res.verdict, suite.calls, w.head()), ("repin_blocked", [], head))

    def test_base_drift_recorded(self) -> None:
        """AC-WT-01b：`--base-at-dispatch` 與 merge-base 不等 ⇒ 落 base_drift 痕跡、仍 rebase。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, _ = w.run(base_at_dispatch="deadbeef")
        self.assertEqual(res.verdict, "ok", res)
        self.assertTrue([r for r in outcome.read_trace(w.home) if r.get("step") == "base_drift"])
        w2 = World(self)
        w2.commit(w2.agent(), {"agent.txt": "x\n"}, "agent work")
        w2.run(base_at_dispatch=w2.base)
        self.assertFalse([r for r in outcome.read_trace(w2.home) if r.get("step") == "base_drift"])

    def test_residual_agent_branches_census(self) -> None:
        """AC-WT-01c：痕跡已 ok／noop 的代理分支仍在 ⇒ 普查非空；只看 worktree 即漏。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        self.assertEqual(mg.residual_census(w.main, w.home), [], "尚未合入、不算殘留")
        outcome.trace(w.home, branch="worktree-agent-x", step="end", verdict="ok")
        got = mg.residual_census(w.main, w.home)
        self.assertIn("branch:worktree-agent-x", got)
        self.assertTrue(any(r.startswith("worktree:") for r in got))
        _git(w.main, "worktree", "remove", "--force", str(wt))  # 測試自己的收尾（非受測路徑）
        self.assertEqual(mg.residual_census(w.main, w.home), ["branch:worktree-agent-x"])
        res, _ = w.run(dry_run=True)
        self.assertTrue(any("殘留" in d for d in res.detail), res.detail)


def _failing_runner(verb: str, rc: int = 1, stderr: str = "boom"):
    """git_runner 縫：第一個 git 子指令是 `verb` 的呼叫假裝失敗（只限 clone 內），其餘照真跑。"""

    def run(cmd, *a, **k):
        sub = [c for c in cmd[3:] if not c.startswith("-") and "=" not in c]
        if sub[:1] == [verb] and "autopilot-" in cmd[2] and not {"--skip", "--abort"} & set(cmd):
            return subprocess.CompletedProcess(cmd, rc, "", stderr)
        return subprocess.run(cmd, *a, **k)

    return run


class EnvKeysTraceTest(unittest.TestCase):
    """AC-CI-08d：`merge.jsonl` 該次紀錄含 `env_keys`（排序鍵名、不含值）；受測
    `tools/lib/autopilot/merge.py`＋`childenv.py`。假 clone 子行程＝`FakeSuite` 縫拿到的環境。"""

    def test_env_keys_match_what_the_suite_child_received(self) -> None:
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, suite = w.run(base_env={"PATH": "/bin", "FOO_X": "1", "SECRET": "hush-value"})
        self.assertEqual(res.verdict, "ok", res)
        recs = [r for r in outcome.read_trace(w.home) if r.get("step") == "env"]
        self.assertEqual(len(recs), 1, "一次合入一筆環境痕跡")
        keys = recs[0]["env_keys"]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(keys, sorted(suite.envs[0][0]), "痕跡鍵集合＝全套子行程實得")
        self.assertNotIn("FOO_X", keys)
        self.assertNotIn("hush-value", str(recs[0]), "只記鍵名，不記值")


class MergeSafetyFixTest(unittest.TestCase):
    """QA 實作審 D4／D6：失敗的 cherry-pick 不得靜默 skip、刪分支前重驗吸收、checkout 檢 rc。"""

    def test_nonempty_cherry_pick_failure_is_loud_not_skipped(self) -> None:
        """D4：非衝突且非「變空」的 cherry-pick 失敗 ⇒ conflict（why=cherry_pick_failed）、
        不跑全套、主樹不動、代理分支保留。MU-MG-13：改回靜默 `--skip` ⇒ 結局變 ok、本測紅。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        head = w.head()
        res, suite = w.run(git_runner=_failing_runner("cherry-pick"))
        self.assertEqual(res.verdict, "conflict", res)
        self.assertIn("cherry_pick_failed", res.line)
        self.assertEqual((suite.calls, w.head()), ([], head))
        self.assertIn("worktree-agent-x", _git(w.main, "branch", "--list", "worktree-agent-*"))

    def test_became_empty_pick_is_the_only_legit_skip_and_branch_is_kept(self) -> None:
        """D4：套完變空（內容已在主線、patch-id 不同）可跳過；但 patch-id 無法證明吸收 ⇒ ok 之後
        分支與 worktree 保留（trace cleanup unabsorbed>0），不得誤刪。"""
        w = World(self)
        w.commit(w.agent(), {"a.txt": "a1\n"}, "agent: a1")
        w.commit(w.main, {"a.txt": "a1\n", "other.txt": "o\n"}, "main: a1 + other")
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        self.assertIn("cleanup=kept", res.line)
        self.assertIn("worktree-agent-x", _git(w.main, "branch", "--list", "worktree-agent-*"))
        steps = [r for r in outcome.read_trace(w.home) if r.get("step") == "cleanup"]
        self.assertTrue(steps and steps[-1]["unabsorbed"] >= 1 and steps[-1]["branch_tip"])

    def test_ok_path_records_old_tip_and_deletes_when_proven(self) -> None:
        """D4：證明吸收後才刪；trace 帶舊 tip（供復原）、unabsorbed=0。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        tip = _git(w.main, "rev-parse", "worktree-agent-x")
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        self.assertNotIn("cleanup=kept", res.line)
        self.assertEqual(_git(w.main, "branch", "--list", "worktree-agent-*"), "")
        steps = [r for r in outcome.read_trace(w.home) if r.get("step") == "cleanup"]
        self.assertEqual((steps[-1]["branch_tip"], steps[-1]["unabsorbed"]), (tip, 0))

    def test_cleanup_refuses_to_delete_unabsorbed_branch(self) -> None:
        """D4：`_cleanup_agent` 自己重驗——分支內容不在 HEAD ⇒ 回清單、分支與 worktree 原封不動。
        MU-MG-14：拿掉重驗直接刪 ⇒ 本測紅。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        g = cr.Git(w.main)
        tip = _git(w.main, "rev-parse", "worktree-agent-x")
        left = mg._cleanup_agent(g, "worktree-agent-x", tip, w.base, w.home)
        self.assertTrue(left, "主線沒有該提交，必須列為未吸收")
        self.assertEqual(_git(w.main, "rev-parse", "worktree-agent-x"), tip)
        self.assertTrue(wt.exists())

    def test_ledger_lines_missing_in_head_block_deletion(self) -> None:
        """D4：帳本新增行不在 HEAD ⇒ 視為未吸收（ledger split 重寫提交，patch-id 看不到帳本）。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {LEDGER: "| ID | 狀態 |\n|---|---|\n| DEF-9-009 | open |\n"}, "ledger only")
        tip = _git(w.main, "rev-parse", "worktree-agent-x")
        self.assertIn(f"ledger:{LEDGER}", mg.unabsorbed(cr.Git(w.main), w.base, tip))

    def test_merge_commit_in_branch_is_refused_loudly(self) -> None:
        """D4：分支含 merge 提交（`--no-merges` 重放會丟內容）⇒ conflict、why=merge_commit。"""
        w = World(self)
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        _git(wt, "switch", "-q", "-c", "side", w.base)
        w.commit(wt, {"side.txt": "s\n"}, "side work")
        _git(wt, "switch", "-q", "worktree-agent-x")
        _git(wt, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        head = w.head()
        res, suite = w.run()
        self.assertEqual(res.verdict, "conflict", res)
        self.assertIn("merge_commit_in_branch", res.line)
        self.assertEqual((suite.calls, w.head()), ([], head))

    def test_checkout_failure_is_carrier_leak(self) -> None:
        """D6：clone 內 `checkout -b autopilot-full-run` 失敗 ⇒ carrier_leak（checkout_failed），
        不續行。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, suite = w.run(git_runner=_failing_runner("checkout"))
        self.assertEqual((res.verdict, suite.calls), ("carrier_leak", []), res)
        self.assertIn("checkout_failed", res.line)


class LockTest(unittest.TestCase):
    """QA 實作審 D5：鎖過期門檻 ≥ 最壞牆鐘、全套前續期、過期搶鎖前複驗。"""

    def test_stale_threshold_exceeds_worst_case_wall_clock(self) -> None:
        """最壞牆鐘＝基線＋候選兩次全套（各至多 SUITE_TIMEOUT_SECONDS）；過期門檻必須更大。"""
        from lib.autopilot import locks

        self.assertGreater(locks.STALE_SECONDS, 2 * locks.SUITE_TIMEOUT_SECONDS)

    def test_prepush_timeout_is_the_same_constant(self) -> None:
        from lib.autopilot import locks

        seen: dict = {}

        def fake_run(argv, **kw):
            seen.update(kw, argv=argv)
            Path(kw["stdout"].name).write_text("ok\n", encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0)

        tmp = Path(tempfile.mkdtemp(prefix="ap_to_"))
        self.addCleanup(drop_tree, tmp)
        with (
            mock.patch.object(cr, "find_bash", return_value="bash"),
            mock.patch.object(mg.subprocess, "run", fake_run),
        ):
            mg.run_prepush(tmp, {}, "", tmp / "log")
        self.assertEqual(seen["timeout"], locks.SUITE_TIMEOUT_SECONDS)
        # 不給目的地 ⇒ hook 去問 GitHub、讀不到、每次合入都被擋（2026-12-25 實例）
        self.assertEqual(seen["argv"][2:], ["autopilot-clone", tmp.as_posix()])

    def test_fresh_lock_blocks_and_old_lock_is_taken_and_touch_renews(self) -> None:
        from lib.autopilot import locks

        d = Path(tempfile.mkdtemp(prefix="ap_lk_"))
        self.addCleanup(drop_tree, d)
        p = d / "autopilot.lock"
        with locks.RepoLock(p) as a:
            self.assertTrue(a.held)
            with locks.RepoLock(p) as b:
                self.assertFalse(b.held, "未過期的鎖不得被搶")
            old = os.stat(p).st_mtime - 3600
            os.utime(p, (old, old))
            a.touch()
            self.assertGreater(os.stat(p).st_mtime, old + 1800, "touch 必須續期")
        p.write_text("pid=1\n", encoding="utf-8")
        past = os.stat(p).st_mtime - locks.STALE_SECONDS - 10
        os.utime(p, (past, past))
        with locks.RepoLock(p) as c:
            self.assertTrue(c.held, "過期鎖可接手")


class CarrierTest(unittest.TestCase):
    """`tools/lib/autopilot/carrier.py`：獨立 clone、自證、連結清理、空間、本地狀態、基線、跨卷。"""

    def test_clone_has_own_git_dir(self) -> None:
        """AC-MG-01h：clone 的 git-common-dir 指向 clone 自己（不是 linked worktree；MU-MG-5）。"""
        w = World(self)
        clone = w.tmp / "c"
        proc = cr.make_clone(w.main, clone, cr.Git(w.main))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        common = Path(_git(clone, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.assertEqual(common.resolve(), (clone / ".git").resolve())
        self.assertNotEqual(common.resolve(), (w.main / ".git").resolve())

    def test_leak_is_fail_closed(self) -> None:
        """AC-MG-03a：自證失敗（import 落到 clone 外）⇒ carrier_leak、不跑全套（MU-MG-7）。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        leaked = ["/main/autoclaude/__init__.py", "/main/lib/q.py"]  # 原樣轉述的字串，非 Path 輸出
        res, suite = w.run(prove=lambda c, e: (False, leaked))
        self.assertEqual((res.verdict, suite.calls), ("carrier_leak", []))
        self.assertEqual(res.detail, leaked)

    def test_clone_and_scratch_names_are_short_and_not_string_prefixes(self) -> None:
        """DEF-200-676：clone 目錄名要短（Windows 260 上限，舊長名使 SI 測試群整片假紅）；
        scratch 路徑不得以 clone 路徑為字串前綴。MU-MD-6：還原舊名即紅。"""
        clone = Path("/t") / cr.clone_dirname("1a2b3c4d")
        self.assertLessEqual(len(clone.name), 20)
        self.assertFalse(str(cr.scratch_dir(clone)).startswith(str(clone)))
        self.assertEqual(cr.scratch_dir(clone), clone.parent / "autopilot-scratch-1a2b3c4d")

    def test_link_removed_target_intact(self) -> None:
        """AC-MG-03c：`.venv` 連結被刪、目標完好；連結身分驗不到 ⇒ 中止清理並記痕跡、不遞迴刪。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        self.assertEqual(w.run()[0].verdict, "ok")
        self.assertEqual((w.venv / "marker.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual([p.name for p in w.tmp.iterdir()], [])
        w2 = World(self)
        w2.commit(w2.agent(), {"agent.txt": "x\n"}, "agent work")
        with mock.patch.object(cr, "is_link", return_value=False):
            res, _ = w2.run(suite=FakeSuite("x"))
        self.assertEqual(
            (w2.venv / "marker.txt").read_text(encoding="utf-8"), "keep", "不得遞迴刪進目標"
        )
        self.assertTrue(
            [r for r in outcome.read_trace(w2.home) if r.get("step") == "cleanup_aborted"]
        )
        self.assertTrue(res.verdict in ("ok", "red"))
        for left in w2.tmp.iterdir():  # 測試自己清掉殘留連結（只刪連結本身）
            if (left / ".venv").exists():
                (os.unlink if (left / ".venv").is_symlink() else os.rmdir)(left / ".venv")
            shutil.rmtree(left, ignore_errors=True)
        self.assertEqual((w2.venv / "marker.txt").read_text(encoding="utf-8"), "keep")

    def test_no_space(self) -> None:
        """AC-MG-03d：可用空間 < 2×已追蹤檔總大小 ⇒ no_space、不建 clone。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, suite = w.run(disk_free=1)
        self.assertEqual((res.verdict, suite.calls, list(w.tmp.iterdir())), ("no_space", [], []))
    def test_missing_tmp_root_is_created(self) -> None:
        """暫存根還不存在（新機器）：量可用空間前先建出來，不得 FileNotFoundError。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, _ = w.run(tmp_root=w.root / "not-yet" / "tmp")
        self.assertEqual(res.verdict, "ok", res.line)

    def test_local_state_allowlist_carried_and_verified(self) -> None:
        """AC-MG-03e：`.dev_env_state.json` 帶入且雜湊相等；`.env` 不進 clone、標記在、
        環境含路徑覆寫；帶入失敗 ⇒ carrier_divergence 且全套未啟動；主樹沒有該檔 ⇒ 跳過；
        `.hypothesis/` 不帶（MU-MG-9、12）。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        _write(w.main, ".dev_env_state.json", '{"p": 1}')
        _write(w.main, ".env", "K=1\n")
        _write(w.main, ".hypothesis/x", "cache")
        res, suite = w.run()
        self.assertEqual(res.verdict, "ok", res)
        env, marked, has_env = suite.envs[-1]
        self.assertEqual(env["AUTOSDD_LOCAL_ENV_FILE"], str(w.main / ".env"))
        self.assertEqual(env["AUTOSDD_MAIN_WORKTREE"], str(w.main))
        self.assertTrue(marked)
        self.assertFalse(has_env, "clone 根不得有 .env")
        # 縫：帶入步驟跳過該項 ⇒ divergence、全套 0 次
        w2 = World(self)
        w2.commit(w2.agent(), {"agent.txt": "x\n"}, "agent work")
        _write(w2.main, ".dev_env_state.json", '{"p": 1}')
        res2, suite2 = w2.run(skip_local_state=(".dev_env_state.json",))
        self.assertEqual((res2.verdict, suite2.calls), ("carrier_divergence", []))
        self.assertIn(".dev_env_state.json", " ".join(res2.detail))
        # 主樹本身沒有該檔 ⇒ 跳過、不判 divergence、不設覆寫
        w3 = World(self)
        w3.commit(w3.agent(), {"agent.txt": "x\n"}, "agent work")
        res3, suite3 = w3.run()
        self.assertEqual(res3.verdict, "ok")
        self.assertNotIn("AUTOSDD_LOCAL_ENV_FILE", suite3.envs[-1][0])
        clone = w.tmp / "c"
        cr.make_clone(w.main, clone, cr.Git(w.main))
        self.assertEqual(cr.carry_local_state(w.main, clone), [])
        self.assertFalse((clone / ".hypothesis").exists())

    def _attributed(self, cand: list[str], base_red: dict[str, set[str]]):
        """候選全套紅（失敗明細列 `cand`）；主樹 HEAD 重跑的結果由 `base_red` 決定。"""
        w = World(self)
        for name in {c.split(".", 1)[0] for c in cand}:
            w.commit(w.main, {f"tools/tests/{name}.py": "x = 1\n"}, f"add {name}")
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        head, reruns = w.head(), []

        def suite(clone, env, stdin, log):
            body = "".join(f"===== FAIL: {c} =====\n" for c in cand)
            _write(Path(clone), "tools/.last_failure_c_T.log", body)
            return mg.SuiteResult(1, ["❌ root-infra：tools/tests unittest 失敗"], "tail")

        def rerun(clone, env, items):
            reruns.append((_git(Path(clone), "rev-parse", "HEAD"), sorted(items)))
            return {i: precheck.ItemResult(i not in base_red, base_red.get(i, set()))
                    for i in items}

        res, _ = w.run(suite=suite, rerun=rerun)
        self.assertEqual(w.head(), head, "紅不得 ff")
        return res, reruns, head

    def test_main_already_red_is_carrier_divergence_and_only_red_modules_rerun(self) -> None:
        """AC-MG-03f：候選紅的同名測試在主樹 HEAD 也紅 ⇒ 不算代理的；只重跑紅的那幾支。"""
        res, reruns, head = self._attributed(["test_a.C.test_x"], {"test_a": {"test_a.C.test_x"}})
        self.assertEqual(res.verdict, "carrier_divergence", res)
        self.assertIn("legs=test_a", res.line)
        self.assertEqual(reruns, [(head, ["test_a"])], "在主樹 HEAD 上、只跑紅的模組")

    def test_green_on_base_or_different_test_is_the_agents_red(self) -> None:
        res, _, _ = self._attributed(["test_a.C.test_x"], {})
        self.assertEqual(res.verdict, "red", res)
        res2, _, _ = self._attributed(
            ["test_a.C.test_new"], {"test_a": {"test_a.C.test_old"}})
        self.assertEqual(res2.verdict, "red", "同模組但紅的是另一支測試＝代理弄紅的")

    def test_mixed_main_red_and_new_red_names_which_is_old(self) -> None:
        res, _, _ = self._attributed(
            ["test_a.C.test_x", "test_b.C.test_y"], {"test_a": {"test_a.C.test_x"}})
        self.assertEqual(res.verdict, "red", res)
        self.assertIn("main_red=test_a", res.line)

    def test_red_without_test_names_is_the_candidates_and_nothing_reruns(self) -> None:
        """認不出是哪支測試紅（例：帳本淨額棘輪）⇒ 不猜是主樹的，照算候選紅。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        suite = FakeSuite(w.head())
        suite.cand_legs = ["❌ 推送範圍帳本淨額棘輪未過"]
        res, _ = w.run(suite=suite, rerun=lambda *a: self.fail("無項目可重跑"))
        self.assertEqual(res.verdict, "red", res)
        self.assertEqual(len(suite.calls), 1, "全套只跑候選一次，沒有整套基線")

    def _world_with_origin(self) -> World:
        """本地 main＝origin/main（空轉重現前提）：裸 origin、推 main、fetch 出 origin/main。"""
        w = World(self)
        bare = w.root / "origin.git"
        _git(w.root, "init", "-q", "--bare", str(bare))
        _git(w.main, "remote", "add", "origin", str(bare))
        _git(w.main, "push", "-q", "origin", "main")
        _git(w.main, "fetch", "-q", "origin")
        self.assertEqual(_git(w.main, "rev-parse", "origin/main"), w.head())
        return w

    def test_scope_stdin_includes_the_repin_commit(self) -> None:
        """AC-MG-03i（DEF-200-684）：repin 提交在 autopilot-tip-sync 上，範圍 stdin 的 local
        必須是重釘後的 tip，
        repin 動到的檔才在 pre-push 的差集內（舊碼用重釘前 tip ⇒ 消費檔 leg 靜默漏跑）。
        （MU-MG-20：範圍 stdin 還原成 split_ledger 回傳的 new_tip）"""
        w = self._world_with_origin()
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        seen: list[tuple[str, list[str]]] = []

        def repin(clone, env, base):
            _write(Path(clone), "pinned.txt", "repinned\n")
            _git(Path(clone), "add", "-A")
            _git(Path(clone), "commit", "-q", "-m", "chore(autopilot): 自動重釘 t")
            return []

        def suite(clone, env, stdin, log):
            _, local, _, remote = stdin.split()
            names = _git(Path(clone), "diff", "--name-only", remote, local).splitlines()
            seen.append((local, names))
            return mg.SuiteResult(0, [], "tail")

        res, _ = w.run(suite=suite, repin=repin)
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual(len(seen), 1, "只跑候選全套")
        for local, names in seen:
            self.assertIn("pinned.txt", names, "repin 提交必須在範圍內")
            self.assertEqual(local, _git(w.main, "rev-parse", "HEAD"), "範圍 tip＝最後 ff 的 tip")

    def test_cross_volume_clone_and_space(self) -> None:
        """AC-MG-03g：clone 不帶 `--local`；跨卷時空間需求加計物件庫、同卷不加（MU-MG-16）。"""
        self.assertEqual(
            cr.space_needed(Path("."), Path("."), tracked=100, same=False, objects=1000), 1200
        )
        self.assertEqual(
            cr.space_needed(Path("."), Path("."), tracked=100, same=True, objects=1000), 200
        )
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        argv: list[list[str]] = []

        def spy(cmd, *a, **k):
            argv.append(list(cmd))
            return subprocess.run(cmd, *a, **k)

        res, _ = w.run(git_runner=spy)
        self.assertEqual(res.verdict, "ok")
        clones = [c for c in argv if "clone" in c]
        self.assertTrue(clones and all("--local" not in c for c in clones), clones)
        w2 = World(self)
        w2.commit(w2.agent(), {"agent.txt": "x\n"}, "agent work")
        res2, _ = w2.run(same_volume=False, objects=10_000, disk_free=9_999)
        self.assertEqual(res2.verdict, "no_space")
        res3, _ = w2.run(same_volume=True, objects=10_000, disk_free=9_999)
        self.assertNotEqual(res3.verdict, "no_space", "同卷不得加計物件庫")


_STUB_HOOK = """#!/bin/bash
read -r a b c d
echo "FIELDS:$a $c"
echo "LEG:fast"
echo "LEG:slow"
if [ -f RED ]; then echo "[pre-push dispatcher] ❌ root-infra：guardX 失敗"; exit 1; fi
exit 0
"""


def _rmtree(path: Path) -> None:
    from lib import link_safe_remove

    link_safe_remove.rmtree(path)


class RealCarrierE2ETest(unittest.TestCase):
    """E2E-AP-MG-01～03：真 clone（含跨卷）、真 `.venv` junction、真 bash pre-push 替身、
    真執行期自證。

    與單元層差別：不注入 `suite`／`prove`／`verify_env` 縫——走預設的 `run_prepush`
    （真 Git Bash）與 `selfproof`（真 `.venv` 直譯器 `import autoclaude, lib.quota_policy`）。
    誠實劃界：全套是替身 hook（不在測試內起整套守門）；真全套對本 repo 的載具自證見
    交卷報告 E2E 段。"""

    @classmethod
    def setUpClass(cls) -> None:
        if cr.find_bash() is None:
            raise unittest.SkipTest("TOOL-ABSENCE：缺 Git Bash")
        cls.venv = cr.venv_source(_REPO) or cls._build_sandbox_venv()

    @classmethod
    def _build_sandbox_venv(cls) -> Path:
        """主 checkout 沒有 `.venv`（CI 結構上沒有）時，沙盒建最小臨時 venv 讓本類真跑、不 skip。

        `--without-pip`：載具只需要「有直譯器的 venv 目錄」（pre-push 認 clone 根 `.venv` 連結，
        自證 `import autoclaude, lib.quota_policy`）。`--system-site-packages`：真 clone 的
        `autoclaude.utils.config` 要 `import yaml` 等相依，CI 把它們裝在跑測試的直譯器上，
        沙盒 venv 讓出這一層（不另裝一份）。Windows 佈局 `Scripts\\python.exe`／
        POSIX 佈局 `bin/python` 由 `cr.venv_python` 分支涵蓋。另寫一個指向主樹 `AutoClaude/` 的
        `.pth`，重現真 `.venv` 的 editable 安裝——洩漏案例（MU-MG-6）才有東西可洩，不致落到 skip。"""
        root = Path(tempfile.mkdtemp(prefix="ap_sandbox_venv_"))
        cls.addClassCleanup(drop_tree, root)
        venv = root / "venv"
        built = subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if built.returncode != 0:
            raise AssertionError(f"沙盒 venv 建立失敗 rc={built.returncode}: {built.stderr[-300:]}")
        purelib = subprocess.run(
            [
                str(cr.venv_python(venv)),
                "-c",
                "import sysconfig;print(sysconfig.get_path('purelib'))",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.strip()
        Path(purelib).mkdir(parents=True, exist_ok=True)
        (Path(purelib) / "autoclaude_editable.pth").write_text(
            str(_REPO / "AutoClaude") + "\n", encoding="utf-8"
        )
        return venv

    def _world(self, parent: Path | None = None) -> World:
        w = World(self, parent=parent)  # parent：把主樹放進指定卷（跨卷案例）
        if parent is not None:
            self.addCleanup(_rmtree, parent)
        _write(w.main, "AutoClaude/autoclaude/__init__.py", "")
        _write(w.main, "tools/lib/__init__.py", "")
        # 與真 repo 同形：quota_policy 內 bare `import quota_pace`（DEF-200-675）
        _write(w.main, "tools/lib/quota_policy.py", "import quota_pace as W\n")
        _write(w.main, "tools/lib/quota_pace.py", "")
        _write(w.main, "tools/git-hooks/pre-push", _STUB_HOOK)
        _git(w.main, "add", "-A")
        _git(w.main, "commit", "-q", "-m", "carrier stubs")
        w.venv = self.venv
        return w

    def _real(self, w: World, branch: str = "worktree-agent-x", **kw):
        args = {
            "main": w.main,
            "home": w.home,
            "venv_src": self.venv,
            "tmp_root": w.tmp,
            "base_env": {**os.environ, "PYTHONPATH": ""},
        }
        args.update(kw)
        return mg.merge(branch, **args)

    def test_real_merge_ok_and_red(self) -> None:
        """E2E-AP-MG-01：W11b2 形狀（主線前進、代理落後）真合入 ok；放 RED 檔 ⇒ 真 bash 判紅。"""
        w = self._world()
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        w.commit(w.main, {"main_new.txt": "m\n"}, "main moved on")
        res = self._real(w)
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual([p.name for p in w.tmp.iterdir()], [], "clone、scratch 都要清掉")
        self.assertTrue((self.venv / "pyvenv.cfg").exists(), "主 .venv 完好")
        wt2 = w.agent("worktree-agent-y")
        w.commit(wt2, {"agent2.txt": "y\n", "RED": "1\n"}, "red agent")
        head = w.head()
        res2 = self._real(w, "worktree-agent-y")
        self.assertEqual(res2.verdict, "red", res2)
        self.assertIn("guardX", res2.line)
        self.assertEqual(w.head(), head)

    def test_real_whitelist_env_reaches_the_bash_suite(self) -> None:
        """E2E-CI-6（真行程鏈版）／AC-CI-08a／08d：真 Git Bash 子行程實際拿到的環境——白名單外
        變數（`FOO_X`、機密樣式）不在、父行程無 `AUTOSDD_TEST_TMP_ROOT` 時由預設補上、
        `merge.jsonl.env_keys` 不含值。受測：`merge.py`／`carrier.py`／`childenv.py`。"""
        w = self._world()
        dump = (w.root / "envdump.txt").as_posix()
        _write(w.main, "tools/git-hooks/pre-push", f"#!/bin/bash\nenv > '{dump}'\nexit 0\n")
        _git(w.main, "add", "-A")
        _git(w.main, "commit", "-q", "-m", "env dump hook")
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        base = {**os.environ, "PYTHONPATH": "", "FOO_X": "1", "SECRET_TOKEN": "s3cr3t-value"}
        base.pop(childenv.TMP_ROOT_KEY, None)
        res = self._real(w, base_env=base)
        self.assertEqual(res.verdict, "ok", res)
        got = {
            ln.split("=", 1)[0]
            for ln in (w.root / "envdump.txt")
            .read_text(encoding="utf-8", errors="replace")
            .splitlines()
            if "=" in ln
        }
        self.assertFalse({"FOO_X", "SECRET_TOKEN"} & got, "白名單外變數不得進全套子行程")
        self.assertIn("AUTOSDD_TEST_TMP_ROOT", got, "缺鍵時預設由載具補上")
        self.assertIn("PYTHONUTF8", got)
        rec = [r for r in outcome.read_trace(w.home) if r.get("step") == "env"][-1]
        self.assertNotIn("FOO_X", rec["env_keys"])
        self.assertNotIn("s3cr3t-value", str(rec), "痕跡只記鍵名、不記值")
        self.assertTrue({"AUTOSDD_TEST_TMP_ROOT", "PYTHONUTF8"} <= set(rec["env_keys"]))

    def test_real_selfproof_and_carrier_leak(self) -> None:
        """E2E-AP-MG-03（自證段）＋MU-MG-6：不注入 PYTHONPATH ⇒ import 落 clone 外 ⇒ leak。"""
        w = self._world()
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        real_env = cr.carrier_env
        with mock.patch.object(
            cr,
            "carrier_env",
            side_effect=lambda *a, **k: {
                kk: vv for kk, vv in real_env(*a, **k).items() if kk != "PYTHONPATH"
            },
        ):
            res = self._real(w)
        editable = subprocess.run(
            [str(cr.venv_python(self.venv)), "-c", "import autoclaude;print(autoclaude.__file__)"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=w.tmp,
        ).stdout.strip()
        if "autoclaude" in editable and not editable.startswith(str(w.tmp)):
            self.assertEqual(
                res.verdict, "carrier_leak", res
            )  # editable .pth 寫死主樹＝靜默測錯樹的成因
        else:
            self.skipTest("TOOL-ABSENCE：此 .venv 沒有 editable autoclaude，洩漏路徑無從重現")
        ok = self._real(w)  # 注入後自證通過、可合入
        self.assertEqual(ok.verdict, "ok", ok)

    def test_synthetic_stdin_same_legs_as_real_push(self) -> None:
        """AC-MG-02a／E2E-AP-MG-02：合成 stdin 與真 `git push` 觸發的 hook 欄位與 leg 集合相同。"""
        w = self._world()
        bare = w.root / "bare.git"
        _git(w.root, "init", "-q", "--bare", "-b", "main", str(bare))
        _git(w.main, "remote", "add", "origin", str(bare))
        hook = w.main / ".git" / "hooks" / "pre-push"
        hook.write_text(_STUB_HOOK, encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        push = subprocess.run(
            ["git", "-C", str(w.main), "push", "origin", "main"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, **_GIT_ENV},
        )
        self.assertEqual(push.returncode, 0, push.stderr)
        real = [
            ln
            for ln in (push.stderr + push.stdout).splitlines()
            if ln.startswith(("FIELDS:", "LEG:"))
        ]
        log = w.root / "synthetic.log"
        env = {**os.environ}
        mg.run_prepush(w.main, env, f"refs/heads/main {w.head()} refs/heads/main {'0' * 40}\n", log)
        synthetic = [
            ln
            for ln in log.read_text(encoding="utf-8").splitlines()
            if ln.startswith(("FIELDS:", "LEG:"))
        ]
        self.assertEqual(real[0].split()[0], "FIELDS:refs/heads/main")
        self.assertEqual(synthetic[0].split()[0], "FIELDS:refs/heads/main")
        self.assertEqual(sorted(real[1:]), sorted(synthetic[1:]))
        self.assertEqual(synthetic[1:], ["LEG:fast", "LEG:slow"])

    def test_real_verify_env_override_with_real_dotenv_in_main(self) -> None:
        """E2E-AP-MG-03（`.env` 段；D1）：主樹**真有** `.env` 時，不注入 `verify_env` 縫、
        用真 clone＋真 `.venv` 直譯器跑兩側讀者的本機層路徑探針，必須回空清單；沒帶覆寫變數
        則必須報分歧（證明探針真的在判，不是恆空）。
        MU-MG-12：拿掉探針字串的 `from pathlib import Path` ⇒ 本測紅。"""
        tmp = Path(tempfile.mkdtemp(prefix="ap_envprobe_"))
        self.addCleanup(_rmtree, tmp)
        main, clone = tmp / "main", tmp / "clone"
        main.mkdir()
        (main / ".env").write_text("K=1\n", encoding="utf-8")
        r = subprocess.run(
            # core.longpaths：本測可能跑在 autopilot clone 內（暫存根很深），Windows 260 上限
            ["git", "-c", "core.longpaths=true", "clone", "-q", "--no-hardlinks"]
            + [str(_REPO), str(clone)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, **_GIT_ENV},
        )
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        cr.link_venv(clone, self.venv)
        self.addCleanup(cr.unlink_venv, clone)
        cr.write_clone_mark(clone)
        base = {**os.environ, "PYTHONPATH": ""}
        base.pop(cr.ENV_OVERRIDE, None)
        good = cr.carrier_env(clone, main, base, env_override=True)
        self.assertEqual(cr.verify_env_override(main, clone, good), [])
        bad = cr.carrier_env(clone, main, base, env_override=False)
        self.assertTrue(
            cr.verify_env_override(main, clone, bad), "未帶覆寫卻無分歧＝探針是恆空的假綠"
        )

    def test_cross_volume_real_clone(self) -> None:
        """E2E-AP-MG-03（跨卷段）：主樹與暫存目錄不同卷時，不帶 `--local` 的真 clone 建得起來
        並合入成功。同卷機器（`st_dev` 相同；Linux／macOS CI runner 通常如此）無法重現跨卷，
        此時**不 skip**：同一條真 clone＋合入路徑照跑，只把「跨卷才成立」的斷言降為
        如實反映偵測結果（`same_volume=true`）——不假綠，也不讓 skip 天花板多一筆。"""
        outer = Path(tempfile.mkdtemp(prefix="ap_xvol_", dir=_REPO.parent))  # 同卷、不在 repo 內
        cross = os.stat(outer).st_dev != os.stat(tempfile.gettempdir()).st_dev
        w = self._world(parent=outer)
        w.tmp = Path(tempfile.mkdtemp(prefix="ap_xvol_tmp_"))  # 暫存目錄在系統暫存卷
        self.addCleanup(drop_tree, w.tmp)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res = self._real(w, same_volume=None, objects=None)
        self.assertEqual(res.verdict, "ok", res)
        self.assertIn(f"same_volume={'false' if cross else 'true'}", res.line)


SI_LEDGER = "docs/06_quality/SelfImproving_Event_Ledger.jsonl"


class MainRootAndRoutineLedgerTest(unittest.TestCase):
    """DEF-200-671／672：主線根由 git-common-dir 推；SI 例行帳本的未提交列不算髒。

    意圖（Rule 9）：從 linked worktree 執行時，把「主線」誤指到 worktree 會讓合入／推送作用在
    錯的樹（MU-MD-1：`main_root` 改回 show-toplevel ⇒ 本類 D-1 案例紅）；步驟 0 把例行帳本列
    當髒＝真機合入永遠 `dirty`（MU-MD-2：`dirty_lines` 改回裸 porcelain ⇒ D-2 案例紅）。"""

    def test_main_root_from_linked_worktree_is_the_main_tree(self) -> None:
        w = World(self)
        wt = w.agent()
        self.assertEqual(cr.main_root(wt).resolve(), w.main.resolve())
        self.assertEqual(cr.main_root(w.main).resolve(), w.main.resolve())

    def test_routine_ledger_modification_is_not_dirty_but_anything_else_is(self) -> None:
        w = World(self)
        w.commit(w.main, {SI_LEDGER: '{"seq":1}\n'}, "si ledger")
        g = cr.Git(w.main)
        _write(w.main, SI_LEDGER, '{"seq":1}\n{"seq":2}\n')
        self.assertEqual(cr.dirty_lines(g), [], "例行帳本的 ` M` 列不算髒")
        self.assertIn("docs/06_quality/OpenItems_Event_Ledger.jsonl", cr.ROUTINE_LOCAL_LEDGERS)
        self.assertIn("docs/06_quality/RealVerify_Result_Ledger.md", cr.ROUTINE_LOCAL_LEDGERS)
        _write(w.main, "a.txt", "changed\n")
        self.assertEqual(cr.dirty_lines(g), [" M a.txt"], "其他已追蹤檔的修改仍算髒")
        _write(w.main, "a.txt", "a0\n")  # 還原內容（不用毀滅性 git 形態）
        _write(w.main, "x.txt", "new\n")
        self.assertEqual(cr.dirty_lines(g), ["?? x.txt"], "新增（未追蹤）檔仍算髒")

    def test_merge_runs_with_routine_ledger_modified(self) -> None:
        """AC：主樹只有 SI 帳本例行列未提交 ⇒ 不是 `dirty`，走完 ok（真 clone、假全套）。"""
        w = World(self)
        w.commit(w.main, {SI_LEDGER: '{"seq":1}\n'}, "si ledger")
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        _write(w.main, SI_LEDGER, '{"seq":1}\n{"seq":2}\n')
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual((w.main / SI_LEDGER).read_text(encoding="utf-8"), '{"seq":1}\n{"seq":2}\n')


class CoverageQuickTableMergeTest(unittest.TestCase):
    """OI-20261224-005：E2E 入帳後的快速重產表（帶「未套用」）不擋合入；人手改動照舊拒絕。

    受測：`tools/lib/autopilot/carrier.py` 的 `dirty_lines`／`ff_past_quick_table`＋真
    `tools/realverify.py coverage`。
    表與帳列一律由產品寫入（`ledger.append_row`），不手搓。"""

    TABLE = coverage_sources.TABLE_REL.as_posix()
    RV = "docs/06_quality/RealVerify_Result_Ledger.md"

    def _world(self) -> World:
        w = World(self)
        _mini_root(w.main, [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}})
        _git(w.main, "config", "core.autocrlf", "false")
        coverage.write(w.main)
        _git(w.main, "add", "-A")
        _git(w.main, "commit", "-q", "-m", "official table")
        return w

    def _read(self, root: Path) -> str:
        return (root / self.TABLE).read_text(encoding="utf-8")

    def _run_case(self, root: Path) -> None:
        ledger.append_row("RV-A", "pass", 1, [], [], 5.0, root / self.RV, executed=["RV-A"])

    def test_quick_table_does_not_block_and_is_left_alone(self) -> None:
        self.assertEqual(cr.COVERAGE_TABLE, self.TABLE)
        w = self._world()
        official = _git(w.main, "show", f"HEAD:{self.TABLE}")
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        self._run_case(w.main)
        quick = self._read(w.main)
        self.assertIn("證據時效：未套用", quick)
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual(self._read(w.main), quick)
        self.assertEqual(_git(w.main, "show", f"HEAD:{self.TABLE}"), official)

    def test_full_table_rewritten_by_the_driver_does_not_block_either(self) -> None:
        """排程驅動器驗過後跑完整版 `--write`：2026-12-26 01:06 真合入因此一起步就判 dirty。"""
        w = self._world()
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        self._run_case(w.main)
        coverage.write(w.main)
        full = self._read(w.main)
        self.assertNotIn("證據時效：未套用", full)
        self.assertIn(f"M {self.TABLE}", _git(w.main, "status", "--porcelain", "-uall"))
        self.assertEqual(w.run()[0].verdict, "ok")
        self.assertEqual(self._read(w.main), full)
        _write(w.main, self.TABLE, full + "人手備註\n")
        self.assertEqual(cr.dirty_lines(cr.Git(w.main)), [f" M {self.TABLE}"])

    def test_merge_that_changes_the_table_lands_official_and_stays_consistent(self) -> None:
        w = self._world()
        wt = w.agent()
        _write(wt, coverage_sources.POPULATION_REL.as_posix(),
               json.dumps({"entries": [_entry("X1", ["RV-A"]), _entry("X2", ["RV-A"])]}))
        coverage.write(wt)
        _git(wt, "add", "-A")
        _git(wt, "commit", "-q", "-m", "new entry + official table")
        self._run_case(w.main)
        res, _ = w.run()
        self.assertEqual(res.verdict, "ok", res)
        committed = _git(w.main, "show", f"HEAD:{self.TABLE}")
        self.assertIn("| X2 |", committed)
        self.assertNotIn("證據時效：未套用", committed, "已提交的正式表不得被蓋成快速版")
        # 主樹帳本有正式表沒有的本機帳列 ⇒ 重產成與新 HEAD＋帳本一致的快速版（仍是例行檔）
        self.assertIn("| X2 |", self._read(w.main))
        self.assertEqual(coverage.lock_problems(w.main), [])
        self.assertEqual(cr.dirty_lines(cr.Git(w.main)), [])

    def test_hand_edit_or_staged_table_is_still_dirty_and_untouched(self) -> None:
        w = self._world()
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        head = w.head()
        self._run_case(w.main)
        quick = self._read(w.main)
        edited = quick + "人手備註\n"
        _write(w.main, self.TABLE, edited)
        res, suite = w.run()
        self.assertEqual((res.verdict, suite.calls), ("dirty", []), res)
        self.assertEqual((self._read(w.main), w.head()), (edited, head))
        _write(w.main, self.TABLE, quick)
        _git(w.main, "add", self.TABLE)
        self.assertEqual(w.run()[0].verdict, "dirty", "已 stage＝有人要提交它，不是例行寫入")

    def test_refused_fast_forward_puts_the_quick_table_back(self) -> None:
        w = self._world()
        wt = w.agent()
        _write(wt, self.TABLE, self._read(wt) + "branch side\n")
        _git(wt, "add", "-A")
        _git(wt, "commit", "-q", "-m", "branch touches table")
        self._run_case(w.main)
        quick, head = self._read(w.main), w.head()
        _git(w.main, "fetch", "-q", str(w.main), "worktree-agent-x")
        real = cr.Git(w.main)

        def refuse_ff(*args, **kw):
            if args[:2] == ("merge", "--ff-only"):
                return subprocess.CompletedProcess(args, 1, "", "refused")
            return real(*args, **kw)

        refuse_ff.cwd = w.main
        self.assertFalse(cr.ff_past_quick_table(refuse_ff))
        self.assertEqual((self._read(w.main), w.head()), (quick, head))


# merge 路徑真實載入的套件外依賴：cifail→unattended_authz、
# failure_evidence→failure_patterns；少一支＝最小副本 import 失敗、merge 無輸出（WP-AP 合入實證）。
_TOOL_FILES = (
    "tools/autopilot.py",
    "tools/_stdio_utf8.py",
    "tools/lib/link_safe_remove.py",
    "tools/lib/temp_roots.py",
    "tools/lib/unattended_authz.py",
    "tools/lib/failure_patterns.py",
)


class RealToolFromWorktreeE2ETest(unittest.TestCase):
    """E2E（真行程）：`python <worktree>/tools/autopilot.py merge` 從 linked worktree 執行。

    主樹與 worktree 都含工具本體（committed）。`--dry-run` 的 `pending=` 是區分「作用在主線」與
    「作用在 worktree」的探針：代理分支領先主線 1 筆；若誤把 worktree 當主線，worktree 的 HEAD 就是
    分支 tip，pending 會是 0（D-1 的原始症狀）。步驟 0 的髒判準也走真行程（D-2）。"""

    def _setup(self):
        w = World(self)
        for rel in _TOOL_FILES:
            _write(w.main, rel, (_REPO / rel).read_text(encoding="utf-8"))
        package = _REPO / "tools" / "lib" / "autopilot"
        for src in package.rglob("*.py"):
            _write(w.main, f"tools/lib/autopilot/{src.relative_to(package).as_posix()}",
                   src.read_text(encoding="utf-8"))
        _write(w.main, SI_LEDGER, '{"seq":1}\n')
        _git(w.main, "add", "-A")
        _git(w.main, "commit", "-q", "-m", "tool + si ledger")
        wt = w.agent()
        w.commit(wt, {"agent.txt": "x\n"}, "agent work")
        return w, wt

    def _tool(self, w: World, wt: Path) -> tuple[int, str]:
        proc = subprocess.run(
            [
                sys.executable,
                str(wt / "tools" / "autopilot.py"),
                "merge",
                "--branch",
                "worktree-agent-x",
                "--dry-run",
            ],
            cwd=wt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "AUTOSDD_AUTOPILOT_HOME": str(w.home)},
            timeout=300,
        )
        return proc.returncode, proc.stdout.strip().splitlines()[-1] if proc.stdout else ""

    def test_tool_run_from_worktree_acts_on_the_main_tree(self) -> None:
        w, wt = self._setup()
        rc, last = self._tool(w, wt)
        self.assertIn("MERGE_VERDICT=noop", last)
        self.assertIn("pending=1", last, f"作用在 worktree 而非主線：{last}")
        self.assertEqual(rc, 0)

    def test_routine_ledger_row_is_tolerated_but_other_dirt_is_not(self) -> None:
        w, wt = self._setup()
        _write(w.main, SI_LEDGER, '{"seq":1}\n{"seq":2}\n')  # 主樹（非 worktree）的例行列
        _, last = self._tool(w, wt)
        self.assertIn("pending=1", last, last)
        _write(w.main, "junk.txt", "x\n")
        rc, last = self._tool(w, wt)
        self.assertIn("MERGE_VERDICT=dirty", last)
        self.assertEqual(rc, 1)


_DRIVER = (
    "import sys; sys.path[:0] = [sys.argv[1] + '/tools', sys.argv[1] + '/tools/lib']\n"
    "from pathlib import Path\n"
    "from lib.autopilot import merge\n"
    "print(merge.merge(sys.argv[3], main=Path(sys.argv[2])).line)\n"
)
OBS_LEDGER = "docs/06_quality/SelfImproving_Observation_Ledger.md"
FOURQ = "docs/06_quality/SelfImproving_Proposals/_fourq/RUN-SI-021.md"


class DeadLockAndPatrolWritesE2ETest(unittest.TestCase):
    """OI-20261208-005／006：真子行程跑 `merge.merge`（`tools/lib/autopilot/merge.py`）的
    鎖取得（`tools/lib/autopilot/locks.py`）與主樹髒判準（`tools/lib/autopilot/carrier.py`）。

    意圖（Rule 9）：持有者崩潰後鎖不得卡 8 小時回 `busy`（死者接管）；活持有者仍須 `busy`；
    SI 巡邏一次運轉的真實寫入面（事件帳本＋觀察帳本的 ` M`、四問答案檔 `??`）不算髒，
    其餘新增檔仍算髒。分支故意不存在：過了鎖與髒判準才會走到 `no_branch`。"""

    def _drive(self, repo: Path, home: Path) -> str:
        proc = subprocess.run(
            [sys.executable, "-c", _DRIVER, str(_REPO), str(repo), "nobranch"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=repo,
            env={**os.environ, **_GIT_ENV, "AUTOSDD_AUTOPILOT_HOME": str(home)},
        )
        return proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr

    def _repo(self) -> tuple[Path, Path]:
        root = Path(tempfile.mkdtemp(prefix="ap_e2e_"))
        self.addCleanup(drop_tree, root)
        repo = root / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        for rel in (SI_LEDGER, OBS_LEDGER):
            _write(repo, rel, "a\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "init")
        return repo, root / "home"

    def test_dead_pid_lock_is_taken_over_and_live_pid_is_busy(self) -> None:
        repo, home = self._repo()
        home.mkdir()
        from _platform_helpers import spawn_stdlib_sleeper  # noqa: PLC0415

        dead = spawn_stdlib_sleeper(0)  # 基底直譯器＋握手：記下的死 pid 就是真直譯器的
        dead.wait()
        dead.stdout.close()
        (home / "autopilot.lock").write_text(f"pid={dead.pid}\n", encoding="utf-8")
        self.assertIn("MERGE_VERDICT=no_branch", self._drive(repo, home), "死者鎖應被接管")
        live = spawn_stdlib_sleeper(60)
        self.addCleanup(live.stdout.close)
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        (home / "autopilot.lock").write_text(f"pid={live.pid}\n", encoding="utf-8")
        self.assertIn("MERGE_VERDICT=busy", self._drive(repo, home), "活持有者必須 busy")

    def test_reused_pid_with_other_start_time_is_taken_over(self) -> None:
        repo, home = self._repo()
        home.mkdir()
        (home / "autopilot.lock").write_text(
            f"pid={os.getpid()}\nstart=1\n", encoding="utf-8"
        )  # pid 活著但建立時間不符＝被重用
        self.assertIn("MERGE_VERDICT=no_branch", self._drive(repo, home))

    def test_si_patrol_write_surface_is_not_dirty_but_other_new_files_are(self) -> None:
        repo, home = self._repo()
        _write(repo, SI_LEDGER, "a\nb\n")
        _write(repo, OBS_LEDGER, "a\nobs\n")
        _write(repo, FOURQ, "answers\n")
        self.assertIn("MERGE_VERDICT=no_branch", self._drive(repo, home))
        _write(repo, "docs/06_quality/SelfImproving_Proposals/_fourq/other.md", "x\n")
        self.assertIn("MERGE_VERDICT=dirty", self._drive(repo, home), "非樣式新增檔仍算髒")

    def test_other_tracked_modification_beside_patrol_writes_is_dirty(self) -> None:
        repo, home = self._repo()
        _write(repo, SI_LEDGER, "a\nb\n")
        _write(repo, OBS_LEDGER, "a\nobs\nmore\n")
        self.assertIn("MERGE_VERDICT=no_branch", self._drive(repo, home))
        _write(repo, "docs/x.md", "new\n")
        self.assertIn("MERGE_VERDICT=dirty", self._drive(repo, home))


class ScratchRootCleanupTest(unittest.TestCase):
    """OI-20261215-002：成功／失敗／例外三路徑收尾後，暫存根（clone＋scratch）都不得殘留。

    WHY 唯讀檔：測試在 scratch 下建的假 git repo 有唯讀 `.git/objects/*`，Windows 上
    `rmtree(ignore_errors=True)` 對它們靜默失敗，D:\\tmp 逐次累積 `autopilot-scratch-*`。"""

    @staticmethod
    def _dirty_suite(suite: FakeSuite, boom: bool = False):
        def run(clone, env, stdin, log):
            obj = cr.scratch_dir(Path(clone)) / "coe_test_x" / ".git" / "objects" / "ab" / "cd"
            if not obj.exists():  # 基線與候選各呼叫一次
                obj.parent.mkdir(parents=True, exist_ok=True)
                obj.write_text("x", encoding="utf-8")
                os.chmod(obj, 0o444)
            if boom:
                raise RuntimeError("suite crashed")
            return suite(clone, env, stdin, log)

        return run

    def _roots_left(self, w: World) -> list[str]:
        return [p.name for p in w.tmp.iterdir()]

    def test_roots_removed_on_ok_red_and_exception(self) -> None:
        for mode in ("ok", "red", "boom"):
            with self.subTest(mode=mode):
                w = World(self)
                w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
                inner = FakeSuite(w.head())
                if mode == "red":
                    inner.cand_legs = ["❌ root-infra：guard 失敗"]
                run = self._dirty_suite(inner, boom=mode == "boom")
                if mode == "boom":
                    with self.assertRaises(RuntimeError):
                        w.run(suite=run)
                else:
                    self.assertEqual(w.run(suite=run)[0].verdict, mode)
                self.assertEqual(self._roots_left(w), [], "clone／scratch 必須被刪")

    def test_undeletable_root_is_traced_loudly(self) -> None:
        """刪不掉不得靜默：trace 必須有 cleanup_failed，且不丟例外蓋掉合入結局。"""
        from lib.autopilot import scratchgc

        w = World(self)
        root = w.tmp / "autopilot-scratch-0a1b2c3d"
        root.mkdir()
        with mock.patch.object(
            scratchgc.link_safe_remove, "rmtree", side_effect=PermissionError("32")
        ):
            self.assertFalse(scratchgc.remove_root(root, w.home, "br"))
        trace = (w.home / "autopilot" / "merge.jsonl").read_text(encoding="utf-8")
        self.assertIn("cleanup_failed", trace)

    def test_stale_orphans_collected_fresh_and_foreign_kept(self) -> None:
        """被殺行程遺留的舊根（超齡）下次合入前被回收；新根與非本工具目錄不碰。"""
        from lib.autopilot import scratchgc

        w = World(self)
        old, fresh, foreign = (
            w.tmp / "autopilot-d82ffc35",
            w.tmp / "autopilot-scratch-0a1b2c3d",
            w.tmp / "autopilot-notes",
        )
        for d in (old, fresh, foreign):
            _write(d, ".git/objects/ab/cd", "x")
        os.chmod(old / ".git" / "objects" / "ab" / "cd", 0o444)
        future = Path(old).stat().st_mtime + scratchgc.ORPHAN_MAX_AGE_SECONDS + 10
        # now 設在「old 與 fresh 之間」：只有 mtime 早於 now-max_age 者超齡
        os.utime(fresh, (future, future))
        os.utime(foreign, (0, 0))
        removed = scratchgc.gc_stale(w.tmp, w.home, now=future)
        self.assertEqual(removed, ["autopilot-d82ffc35"])
        self.assertTrue(fresh.exists() and foreign.exists() and not old.exists())


class ProcIdentityTest(unittest.TestCase):
    """`tools/lib/proc_identity.py`：autopilot 鎖與 sessionctl.holder 共用的行程身分判準。
    意圖（Rule 9）：判準只留一份；真子行程活著判活、結束判死、記號不符即「被重用」。"""

    def test_real_child_alive_then_dead_and_token_mismatch_means_reuse(self) -> None:
        import proc_identity as pi
        from _platform_helpers import spawn_stdlib_sleeper

        child = spawn_stdlib_sleeper(60)  # 基底直譯器＋握手（OI-20261209-013）
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        token = pi.start_token(child.pid)
        self.assertTrue(pi.pid_alive(child.pid))
        self.assertTrue(pi.same_process(child.pid, token))
        if token:  # 取得到建立時間的平台才有「重用」這一格
            self.assertFalse(pi.same_process(child.pid, token + "x"))
        child.kill()
        child.wait()
        self.assertFalse(pi.pid_alive(child.pid))
        self.assertFalse(pi.same_process(child.pid, token))

    def test_garbage_pid_is_dead_and_missing_token_falls_back_to_alive(self) -> None:
        import proc_identity as pi

        for bad in (None, 0, -1, "7"):
            self.assertFalse(pi.pid_alive(bad))
            self.assertIsNone(pi.start_token(bad))
        self.assertTrue(pi.same_process(os.getpid(), ""))

    def test_holder_and_procstop_delegate_to_the_single_implementation(self) -> None:
        import proc_identity as pi

        from lib.sessionctl import holder, procstop

        self.assertEqual(holder.start_token(os.getpid()), pi.start_token(os.getpid()))
        self.assertEqual(procstop.created_filetime(os.getpid()), pi.created_filetime(os.getpid()))
        self.assertTrue(holder.pid_alive(os.getpid()))


def _cp(rc: int = 0, out: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, out, "")


class FakeDocker:
    """`runner` 縫：git 查詢回固定變更檔、docker 子指令回設定值；記錄每次 argv。"""

    def __init__(self, changed: str = "tools/lib/x.py", **cfg: object):
        self.calls: list[list[str]] = []
        self.changed = changed
        self.cfg = {"os": "linux", "image_rc": 0, "run": _cp(0, "Ran 2 tests in 0.1s\n\nOK\n")}
        self.cfg.update(cfg)

    def __call__(self, argv, **_kw):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return _cp(0, self.changed.replace(",", "\0") + "\0")
        sub = argv[1]
        if sub == "info":
            rc = 1 if self.cfg["os"] is None else 0
            return _cp(rc, f"{self.cfg['os']}\n")
        if sub == "image":
            return _cp(int(self.cfg["image_rc"]))
        if sub == "run":
            return self.cfg["run"]
        return _cp(0)

    def docker_subcommands(self) -> list[str]:
        return [c[1] for c in self.calls if c[0] == "docker"]


class _SequenceDocker(FakeDocker):
    """`docker run` 依序回傳給定結局（例外就拋出）。"""

    def __init__(self, outcomes: list) -> None:
        super().__init__()
        self.outcomes = list(outcomes)

    def __call__(self, argv, **kw):
        if argv[:2] != ["docker", "run"]:
            return super().__call__(argv, **kw)
        self.calls.append(list(argv))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _leg_tree(tc: unittest.TestCase) -> Path:
    """拋棄式「clone」：Dockerfile＋被測試 import 的模組＋測試檔（Linux 腿只讀它）。"""
    root = Path(tempfile.mkdtemp(prefix="ap_leg_"))
    tc.addCleanup(drop_tree, root)
    _write(root, "tools/act/Dockerfile.linuxleg", "FROM x\n")
    _write(root, "tools/lib/x.py", "VALUE = 1\n")
    _write(root, "tools/tests/test_x.py", "import x\n")
    return root


def _leg(tc: unittest.TestCase, fake: FakeDocker, **kw):
    root = _leg_tree(tc)
    args = {"runner": fake, "which": lambda _n: "docker", "guard": lambda body: body()}
    args.update(kw)
    return linuxleg.run_leg(root, "b", "t", **args), root


class LinuxLegTest(unittest.TestCase):
    """REQ-AP-CI-06 Linux 腿（AC-CI-06a～06e、MU-CI-24～27）；受測
    `tools/lib/autopilot/linuxleg.py`、`tools/lib/autopilot/merge.py` 接線點、
    `tools/autopilot.py` 子指令。docker 以 `runner` 縫假造；真容器 E2E 歸 realverify
    `RV-AP-CI06`（TCS §9.3／§9.8 T-16：依賴本機映像的測試不住 tools/tests，免新增 skip）。"""

    def test_affected_algorithm(self) -> None:
        """AC-CI-06a：變更測試檔入列；變更模組 ⇒ import 它的測試檔（一層 AST）；
        間接的補到 60 為止，改過的測試檔一律跑（截掉就到 GitHub 才紅）。"""
        root = Path(tempfile.mkdtemp(prefix="ap_aff_"))
        self.addCleanup(drop_tree, root)
        tests = {
            "test_a.py": "from lib.x import foo\n",
            "test_b.py": "import x\n",
            "test_c.py": "from lib.pkg import mod\n",
            "test_d.py": "import unrelated\n",
            "test_e.py": "import y\n",
            "test_f.py": "import lib.pkg.other\n",
            "test_g.py": "from lib import x as xx\n",
        }
        for name, src in tests.items():
            _write(root, f"tools/tests/{name}", src)
        for rel in ("tools/lib/x.py", "tools/lib/pkg/mod.py", "tools/y.py"):
            _write(root, rel, "pass\n")

        def got(*changed: str) -> list[str]:
            return [Path(p).name for p in linuxleg.affected_tests(root, changed)[0]]

        self.assertEqual(got("tools/tests/test_d.py"), ["test_d.py"], "變更的測試檔直接入列")
        self.assertEqual(got("tools/tests/test_gone.py"), [], "已刪除的測試檔不入列")
        self.assertEqual(got("tools/lib/x.py"), ["test_a.py", "test_b.py", "test_g.py"])
        self.assertEqual(got("tools/lib/pkg/mod.py"), ["test_c.py"], "子模組只中 import 它的")
        self.assertEqual(got("tools/lib/pkg/__init__.py"), ["test_c.py", "test_f.py"])
        self.assertEqual(got("tools/y.py"), ["test_e.py"])
        self.assertEqual(got("README.md", "tools/lib/none.py"), [], "0 支 ⇒ 空清單")
        for i in range(70):
            _write(root, f"tools/tests/test_n{i:02d}.py", "import x\n")
        files, capped = linuxleg.affected_tests(root, ["tools/lib/x.py"])
        self.assertEqual((len(files), capped), (60, True))
        self.assertEqual(files, sorted(files))
        late = [f"tools/tests/test_z{i}.py" for i in range(3)]
        for rel in late:
            _write(root, rel, "import unrelated\n")
        files, capped = linuxleg.affected_tests(root, ["tools/lib/x.py", *late])
        self.assertEqual((files[:3], len(files), capped), (late, 60, True), "改過的排最前")
        every = [f"tools/tests/test_n{i:02d}.py" for i in range(70)]
        self.assertEqual(linuxleg.affected_tests(root, every), (every, False), "改過的不受上限")

    def test_skip_reasons_never_ok(self) -> None:
        """AC-CI-06b／MU-CI-24：每個前置不齊都 skip＋合法原因代號，絕不印 ok。"""
        cases = {
            "docker_absent": ({}, {"which": lambda _n: None}),
            "docker_absent ": ({"os": None}, {}),  # 引擎沒起來
            "non_linux_capable": ({"os": "windows"}, {}),
            "no_image": ({"image_rc": 1}, {"auto_build": False}),
            "no_affected": ({"changed": "README.md"}, {}),
            "mode_off": ({}, {"mode": "off"}),
            "no_tests": ({"run": _cp(0, "Ran 0 tests in 0.0s\n\nNO TESTS RAN\n")}, {}),
            "no_tests  ": ({"run": _cp(0, "Ran 3 tests in 0.0s\n\nOK (skipped=3)\n")}, {}),
            "no_tests   ": ({"run": _cp(0, "")}, {}),
            "no_tests    ": (  # 每檔一份摘要，加總後全被略過
                {"run": _cp(0, "Ran 3 tests in 0s\n\nOK (skipped=3)\n" * 2)}, {}),
        }
        for want, (cfg, kw) in cases.items():
            with self.subTest(want):
                res, _ = _leg(self, FakeDocker(**cfg), **kw)
                self.assertEqual(res.value, "skip", res)
                self.assertEqual(res.reason, want.strip())
                self.assertIn(res.reason, linuxleg.REASONS)
                self.assertEqual(res.fields()["linux"], "skip")
                self.assertNotEqual(res.fields()["linux"], "ok")
        fake = FakeDocker()
        res, _ = _leg(self, fake, which=lambda _n: None)
        self.assertEqual(fake.docker_subcommands(), [], "docker 缺席時不得呼叫 docker")
        ok, _ = _leg(self, FakeDocker())
        tail_skip = "Ran 9 tests in 1s\n\nOK\nRan 1 test in 0s\n\nOK (skipped=1)\n"
        mixed, _ = _leg(self, FakeDocker(run=_cp(0, tail_skip)))
        self.assertEqual(mixed.value, "ok", "最後一檔全略過，不得把前面真跑過的算成沒跑")
        red, _ = _leg(self, FakeDocker(run=_cp(1, "Ran 2 tests in 0.1s\n\nFAILED (failures=1)\n")))
        self.assertEqual((ok.value, red.value), ("ok", "red"))
        self.assertIn("FAILED", red.tail)
        for v in (ok.value, red.value, "skip"):
            self.assertIn(v, linuxleg.VALUES)

    def test_lock_timeout_and_container_timeout_are_red_not_green(self) -> None:
        """body 沒跑（鎖逾時）或容器逾時 ⇒ red（fail-loud），並移除逾時的容器。"""
        res, _ = _leg(self, FakeDocker(), guard=lambda _body: 1)
        self.assertEqual(res.value, "red")
        self.assertIn("沒有執行", res.tail)

        class Slow(FakeDocker):
            def __call__(self, argv, **kw):
                if argv[:2] == ["docker", "run"]:
                    self.calls.append(list(argv))
                    raise subprocess.TimeoutExpired(argv, 1)
                return super().__call__(argv, **kw)

        slow = Slow()
        res, _ = _leg(self, slow)
        self.assertEqual(res.value, "red")
        self.assertIn("rm", slow.docker_subcommands())

    def test_red_files_are_rerun_alone_and_only_twice_red_blocks(self) -> None:
        """紅檔單獨重跑一次（LEG_WORKERS=1）：第二次綠放行並記 `linux_retried`，兩次紅才算紅。"""
        red = _cp(1, "Ran 2 tests in 1s\nlinuxleg 紅檔： test_x\n")
        green = _cp(0, "Ran 2 tests in 1s\n")
        for second, value in ((green, "ok"), (red, "red"), (_cp(0, "no summary"), "red")):
            fake = _SequenceDocker([red, second])
            res, _ = _leg(self, fake)
            self.assertEqual((res.value, res.fields()["linux_retried"]), (value, 1), second)
            self.assertEqual(res.blocks, value == "red", "預設 gate")
            runs = [c for c in fake.calls if c[:2] == ["docker", "run"]]
            self.assertEqual(len(runs), 2, "只重跑一次")
            self.assertEqual(runs[1][-1], "test_x")
            self.assertIn("LEG_WORKERS=1", runs[1])
            self.assertNotIn("LEG_WORKERS=1", runs[0])
        res, _ = _leg(self, _SequenceDocker([green]))
        self.assertNotIn("linux_retried", res.fields())

    def test_every_named_red_file_is_rerun(self) -> None:
        """點名兩個紅檔就重跑兩個：只重跑第一個，會把第二個沒重跑到的紅當成綠（獨立 QA s47）。"""
        seen = []

        def once(picked, workers, _suffix):
            seen.append((list(picked), workers))
            return _cp(1 if len(seen) == 1 else 0, "linuxleg 紅檔： test_x test_z\n")

        files = [f"tools/tests/test_{n}.py" for n in "xyz"]
        self.assertEqual(linuxleg.linuxretry.run_twice(files, once)[1], 2)
        self.assertEqual(seen, [(files, None), ([files[0], files[2]], 1)])

    def test_rerun_without_named_red_files_reruns_everything(self) -> None:
        """容器逾時或紅了卻沒列檔名 ⇒ 整組重跑一次（平行度照舊）。"""
        for first in (subprocess.TimeoutExpired("docker", 1), _cp(125, "daemon error")):
            fake = _SequenceDocker([first, _cp(0, "Ran 2 tests in 1s\n")])
            res, _ = _leg(self, fake)
            self.assertEqual((res.value, res.retried), ("ok", 1), first)
            runs = [c for c in fake.calls if c[:2] == ["docker", "run"]]
            self.assertEqual(runs[1][-1], "test_x")
            self.assertNotIn("LEG_WORKERS=1", runs[1])

    def test_modes(self) -> None:
        """AC-CI-06c／MU-CI-25：observe 紅不擋 ff；gate 紅擋 ff 且主樹不動；off 不啟動容器。"""
        for mode, verdict, moved in (("observe", "ok", True), ("gate", "red", False)):
            with self.subTest(mode):
                w = World(self)
                w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
                head = w.head()

                def red_leg(_clone, _base, _tip, mode=mode):
                    return linuxleg.LegResult("red", img="autosdd-linuxleg:abc", mode=mode, files=2)

                res, _ = w.run(linux_leg=red_leg)
                self.assertEqual(res.verdict, verdict, res)
                self.assertEqual(w.head() != head, moved)
                self.assertIn("linux=red", res.line)
                self.assertIn("linux_img=autosdd-linuxleg:abc", res.line)
        fake = FakeDocker()
        res, _ = _leg(self, fake, mode="off")
        self.assertEqual((res.value, res.reason), ("skip", "mode_off"))
        self.assertEqual(fake.calls, [], "off 不得起任何子行程")
        self.assertEqual(linuxleg.resolve_mode({}), "gate", "預設 gate")
        self.assertEqual(linuxleg.resolve_mode({linuxleg.MODE_ENV: "observe"}), "observe")
        self.assertEqual(linuxleg.resolve_mode({linuxleg.MODE_ENV: "GATE"}), "gate")
        self.assertEqual(linuxleg.resolve_mode({linuxleg.MODE_ENV: "bogus"}), "gate")
        off = {linuxleg.MODE_ENV: "off"}
        self.assertEqual(linuxleg.resolve_mode(off), "off")
        self.assertEqual(linuxleg.resolve_mode(off, force=True), "gate", "--linux-affected")

    def test_container_argv_shape(self) -> None:
        """AC-CI-06d／MU-CI-26：--rm／無網路／唯讀掛載／TMPDIR=/tmp／不掛 .venv／非 root。"""
        fake = FakeDocker()
        res, root = _leg(self, fake)
        run = next(c for c in fake.calls if c[:2] == ["docker", "run"])
        self.assertLessEqual({"--rm", "--init"}, set(run), "--init：PID 1 須是 tini（收孤兒）")
        self.assertEqual(run[run.index("--network") + 1], "none")
        mounts = [run[i + 1] for i, a in enumerate(run) if a == "-v"]
        self.assertEqual(len(mounts), 1, "只掛一個來源")
        self.assertTrue(mounts[0].endswith(":/src:ro"), mounts)
        self.assertIn("TMPDIR=/tmp", run)
        self.assertFalse([a for a in run if ".venv" in a], "不得掛或引用 .venv")
        self.assertNotEqual(run[run.index("--user") + 1].split(":")[0], "0", "不得以 root 跑")
        tag = linuxleg.image_tag(root)
        self.assertIn(tag, run)
        self.assertEqual(res.fields()["linux_img"], tag)
        self.assertRegex(tag, r"^autosdd-linuxleg:[0-9a-f]{12}$")
        self.assertEqual(run[-1], "test_x", "容器內以模組名跑受影響檔")
        script = run[run.index("-c") + 1]
        self.assertIn("git clone -q file:///src ", script, "不得退回逐檔複製綁定掛載")
        self.assertIn("cpu_budget.py --legs 1", script, "worker 數只有一個來源")
        self.assertIn('xargs -P "$w"', script, "受影響檔要平行跑，不得退回單行程序列")

    def test_image_tag_follows_dockerfile_content_not_line_endings(self) -> None:
        """標籤＝內容雜湊：改內容換標籤；CRLF／LF 不換（另一台機器 autocrlf 不得改標籤）。"""
        root = _leg_tree(self)
        base = linuxleg.image_tag(root)
        _write(root, "tools/act/Dockerfile.linuxleg", "FROM y\n")
        self.assertNotEqual(linuxleg.image_tag(root), base)
        (root / "tools/act/Dockerfile.linuxleg").write_bytes(b"FROM x\r\n")
        self.assertEqual(linuxleg.image_tag(root), base)
        (root / "tools/act/Dockerfile.linuxleg").unlink()
        self.assertEqual(linuxleg.image_tag(root), "")

    def test_runs_under_suite_lock_after_suite(self) -> None:
        """AC-CI-06e：repo 鎖取得 < 全套 < 單套鎖內 Linux 腿 < 鎖釋放；merge 期間不 pull／build。"""
        w = World(self)
        base_files = {"tools/act/Dockerfile.linuxleg": "FROM x\n", "tools/lib/x.py": "V=1\n"}
        w.commit(w.main, base_files, "d")
        w.commit(w.main, {"tools/tests/test_x.py": "import x\n"}, "t")
        w.commit(w.agent(), {"tools/lib/x.py": "V=2\n"}, "touch x")
        lock = w.home / "autopilot.lock"
        events: list[tuple[str, bool]] = []
        inner = FakeSuite(w.head())

        def suite(clone, env, stdin, log):
            events.append(("suite", lock.exists()))
            return inner(clone, env, stdin, log)

        def guard(body):
            events.append(("guard_enter", lock.exists()))
            rc = body()
            events.append(("guard_exit", lock.exists()))
            return rc

        fake = FakeDocker(changed="tools/lib/x.py")
        leg = functools.partial(
            linuxleg.run_leg, runner=fake, which=lambda _n: "docker", guard=guard
        )
        res, _ = w.run(suite=suite, linux_leg=leg)
        self.assertEqual(res.verdict, "ok", res)
        self.assertIn("linux=ok", res.line)
        names = [n for n, _ in events]
        self.assertEqual(names, ["suite", "guard_enter", "guard_exit"])
        self.assertTrue(all(held for _, held in events), "全部發生在 repo 鎖持有期間")
        self.assertIn("run", fake.docker_subcommands())
        self.assertFalse({"pull", "build"} & set(fake.docker_subcommands()), "映像在＝不建")
        self.assertFalse(lock.exists(), "合入結束後鎖已釋放")

    def test_build_image_is_explicit_and_idempotent(self) -> None:
        """build 只在 `linux-image build`：標籤已在不重建；缺檔／缺 docker 誠實回報。"""
        root = _leg_tree(self)
        tag = linuxleg.image_tag(root)
        have = FakeDocker(image_rc=0)
        with mock.patch.object(linuxleg.shutil, "which", return_value="docker"):
            self.assertEqual(linuxleg.build_image(root, have), ("exists", tag))
            self.assertNotIn("build", have.docker_subcommands())
            missing = FakeDocker(image_rc=1)
            self.assertEqual(linuxleg.build_image(root, missing), ("built", tag))
            argv = next(c for c in missing.calls if c[1] == "build")
            self.assertEqual(argv[argv.index("-t") + 1], tag)
            self.assertTrue(argv[argv.index("-f") + 1].endswith("Dockerfile.linuxleg"))
        with mock.patch.object(linuxleg.shutil, "which", return_value=None):
            self.assertEqual(linuxleg.build_image(root, have)[0], "docker_absent")
        (root / "tools/act/Dockerfile.linuxleg").unlink()
        self.assertEqual(linuxleg.build_image(root, have), ("no_dockerfile", ""))

    def test_cli_wires_flag_and_subcommand(self) -> None:
        """`--linux-affected` 把 off 升為 gate 並交給 merge；`linux-image build` 回 rc。"""
        import importlib.util  # `autopilot` 名稱在 sys.path 上也是 tools/lib 套件：以路徑載入

        cli = _REPO / "tools" / "autopilot.py"
        spec = importlib.util.spec_from_file_location("autopilot_cli", cli)
        autopilot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(autopilot)
        seen: dict = {}

        def fake_merge(branch, **kw):
            seen.update(kw)
            return mg.MergeResult("ok", "MERGE_VERDICT=ok")

        for flag, env_mode, want in ((False, "off", "off"), (True, "off", "gate")):
            with (
                mock.patch.dict(os.environ, {linuxleg.MODE_ENV: env_mode}),
                mock.patch.object(autopilot._merge, "merge", fake_merge),
            ):
                argv = ["merge", "--branch", "b", *(["--linux-affected"] if flag else [])]
                self.assertEqual(autopilot.main(argv), 0)
            self.assertEqual(seen["linux_leg"].keywords["mode"], want)
        for status, rc in (("built", 0), ("exists", 0), ("failed", 1), ("docker_absent", 1)):
            with (
                mock.patch.object(autopilot.linuxleg, "build_image", return_value=(status, "t:1")),
                mock.patch.object(
                    autopilot.engine_bridge_leg, "build_image", return_value=("built", "e:1")
                ),
            ):
                self.assertEqual(autopilot.main(["linux-image", "build"]), rc)
        with (
            mock.patch.object(autopilot.linuxleg, "build_image", return_value=("built", "t:1")),
            mock.patch.object(
                autopilot.engine_bridge_leg, "build_image", return_value=("failed", "e:1")
            ),
        ):
            rc = autopilot.main(["linux-image", "build"])
            self.assertEqual(rc, 1, "engine-bridge 映像失敗也紅")


_REAL_MODULE = "tools/lib/autopilot/linuxleg.py"  # 真有測試檔 import 它（Linux 腿受影響檔非空）


class FakeBridgeDocker(FakeDocker):
    """engine-bridge 腿的假 docker：記錄每條 argv；可設 PG 就緒與測試容器結局。"""

    def __init__(self, **cfg: object):
        passed = _cp(0, "== 12 passed in 3.2s ==\n")
        super().__init__(**{"ready": True, "build_rc": 0, "net_rc": 0, "run": passed, **cfg})

    def __call__(self, argv, **kw):
        sub = argv[1] if argv[0] == "docker" else ""
        if sub == "build":
            self.calls.append(list(argv))
            return _cp(int(self.cfg["build_rc"]))
        if sub == "network" and argv[2] == "create":
            self.calls.append(list(argv))
            return _cp(int(self.cfg["net_rc"]))
        if sub == "exec":
            self.calls.append(list(argv))
            return _cp(0 if self.cfg["ready"] else 1)
        if sub == "run" and "-d" in argv:
            self.calls.append(list(argv))
            return _cp(0)
        return super().__call__(argv, **kw)


def _bridge(tc: unittest.TestCase, fake: FakeDocker, **kw):
    args = {"runner": fake, "which": lambda _n: "docker", "guard": lambda body: body()}
    args.update(kw)
    return engine_bridge_leg.run_leg(_REPO, **args)


class EngineBridgeLegTest(unittest.TestCase):
    """REQ-AP-CI-12（AT-CI-12-1、MU-PD-9）：engine-bridge 容器腿；受測
    `tools/lib/autopilot/engine_bridge_leg.py`。docker 以 `runner` 縫假造；真容器腿由
    realverify E2E-PD-4 與交卷報告的真跑輸出把關。"""

    def setUp(self) -> None:
        patcher = mock.patch.object(engine_bridge_leg.time, "sleep", lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_commands_come_verbatim_from_workflow_not_hand_copied(self) -> None:
        """AT-CI-12-1／MU-PD-9：容器內 ruff／pytest 指令＝workflow 文字；workflow 改，腿跟著改。"""
        spec = engine_bridge_leg.read_spec(_REPO)
        cmds = cimap.pytest_commands(_REPO, "agentconsole-ci", "engine-bridge")
        self.assertTrue(cmds and "python -m pytest" in spec.pytest_run)
        self.assertEqual(spec.ruff_run, "ruff check AgentConsole/engine-bridge")
        argv = engine_bridge_leg.container_argv("img:1", Path("/c"), spec, "run", "pg")
        self.assertIn(spec.pytest_run, argv)
        self.assertIn(spec.ruff_run, argv)
        self.assertIn("BRIDGE_TEST_DSN=postgresql://bridge:bridge@127.0.0.1:5432/bridge", argv)
        root = Path(tempfile.mkdtemp(prefix="ap_ebwf_"))
        self.addCleanup(drop_tree, root)
        wf = (_REPO / ".github/workflows/agentconsole-ci.yml").read_text(encoding="utf-8")
        self.assertIn("--dist worksteal", wf)
        _write(root, ".github/workflows/agentconsole-ci.yml", wf.replace("worksteal", "loadfile"))
        self.assertIn("--dist loadfile", engine_bridge_leg.read_spec(root).pytest_run)

    def test_argv_is_private_network_readonly_nonroot(self) -> None:
        """PG sidecar 走 --internal 私網、測試容器共用其網路；來源唯讀、非 root、無 host 網路。"""
        fake = FakeBridgeDocker()
        res = _bridge(self, fake)
        self.assertEqual((res.value, res.name), ("ok", "engine_bridge"), res)
        net = next(c for c in fake.calls if c[1:3] == ["network", "create"])
        self.assertIn("--internal", net)
        pg = next(c for c in fake.calls if c[1] == "run" and "-d" in c)
        self.assertEqual(pg[pg.index("--network") + 1], net[-1])
        run = next(c for c in fake.calls if c[1] == "run" and "-d" not in c)
        self.assertTrue(run[run.index("--network") + 1].startswith("container:"))
        self.assertNotIn("host", run)
        self.assertTrue(next(a for a in run if a.endswith(":/src:ro")))
        self.assertNotEqual(run[run.index("--user") + 1].split(":")[0], "0")
        self.assertEqual(res.fields()["engine_bridge"], "ok")
        img = res.fields()["engine_bridge_img"]
        self.assertRegex(img, r"^autosdd-engine-bridge-leg:[0-9a-f]{12}$")
        cleaned = [c for c in fake.calls if c[1] in ("rm", "network") and "rm" in c[1:3]]
        self.assertEqual(len(cleaned), 2, "容器／PG 與私網都要清")

    def test_skip_reasons_and_red_never_green(self) -> None:
        """前置不齊＝skip＋原因；0 passed＝skip；pytest 非 0＝red；gate 紅擋 ff。"""
        cases = {
            "docker_absent": ({}, {"which": lambda _n: None}),
            "non_linux_capable": ({"os": "windows"}, {}),
            "mode_off": ({}, {"mode": "off"}),
            "sidecar_failed": ({"ready": False}, {}),
            "build_failed": ({"image_rc": 1, "build_rc": 1}, {}),
            "no_image": ({"image_rc": 1}, {"auto_build": False}),
            "no_tests": ({"run": _cp(0, "no tests ran\n")}, {}),
        }
        for want, (cfg, kw) in cases.items():
            with (
                self.subTest(want),
                mock.patch.object(
                    engine_bridge_leg, "READY_SECONDS", 0 if want == "sidecar_failed" else 90
                ),
            ):
                res = _bridge(self, FakeBridgeDocker(**cfg), **kw)
                self.assertEqual((res.value, res.reason), ("skip", want), res)
                self.assertIn(res.reason, linuxleg.REASONS)
        red = _bridge(self, FakeBridgeDocker(run=_cp(1, "1 failed, 3 passed\n")))
        self.assertEqual(red.value, "red")
        self.assertIn("1 failed", red.tail)
        self.assertTrue(red.blocks, "預設 gate：紅擋 ff")
        self.assertEqual(engine_bridge_leg.resolve_mode({}), "gate")
        self.assertFalse(_bridge(self, FakeBridgeDocker(run=_cp(1, "x")), mode="observe").blocks)

    def test_missing_image_is_built_once_then_runs_offline(self) -> None:
        """MU-PD-7：映像缺＝建一次（上下文只含兩份 pyproject）後照跑；執行容器無外網。"""
        fake = FakeBridgeDocker(image_rc=1)
        res = _bridge(self, fake)
        self.assertEqual(res.value, "ok", res)
        builds = [c for c in fake.calls if c[1] == "build"]
        self.assertEqual(len(builds), 1)
        dockerfile = builds[0][builds[0].index("-f") + 1]
        self.assertTrue(dockerfile.endswith("Dockerfile.engine_bridge_leg"))
        self.assertEqual(engine_bridge_leg.image_tag(_REPO), builds[0][builds[0].index("-t") + 1])


class FakeBackendDocker(FakeDocker):
    """backend 腿的假 docker／git：`git archive` 落一個 tar 檔；`docker pull` 可設失敗。"""

    def __call__(self, argv, **kw):
        if argv[:1] == ["git"] and "archive" in argv:
            Path(argv[argv.index("-o") + 1]).write_bytes(b"tar")
            self.calls.append(list(argv))
            return _cp(0)
        if argv[:2] == ["docker", "pull"]:
            self.calls.append(list(argv))
            return _cp(int(self.cfg.get("pull_rc", 0)))
        return super().__call__(argv, **kw)


class BackendLegTest(unittest.TestCase):
    """REQ-AP-CI-12 AT-CI-12-2：backend 容器腿（可行性實測後接上）；受測
    `tools/lib/autopilot/backend_leg.py`。docker 以 `runner` 縫假造；真跑數字見交卷報告。"""

    @staticmethod
    def _fake(**cfg: object) -> FakeDocker:
        return FakeBackendDocker(**{"run": _cp(0, "BUILD SUCCESSFUL in 7m\n"), **cfg})

    def _run(self, fake, **kw):
        args = {"runner": fake, "which": lambda _n: "docker", "guard": lambda body: body()}
        args.update(kw)
        return backend_leg.run_leg(_REPO, **args)

    def test_spec_comes_from_workflow_and_argv_shape(self) -> None:
        """指令、工作目錄、JDK 版本逐字取自 workflow；docker.sock＋唯讀 tar；不掛原始碼目錄。"""
        image, workdir, cmd = backend_leg.read_spec(_REPO)
        self.assertEqual((image, workdir), ("eclipse-temurin:21-jdk", "AgentConsole/backend"))
        self.assertTrue(cmd.startswith("sh gradlew clean build"))
        fake = self._fake()
        res = self._run(fake)
        self.assertEqual((res.value, res.name), ("ok", "agentconsole_backend"), res)
        run = next(c for c in fake.calls if c[:2] == ["docker", "run"])
        self.assertIn(cmd, run)
        sock = "/var/run/docker.sock:/var/run/docker.sock"
        self.assertIn(sock, run)
        self.assertTrue(any(a.endswith(":/src.tar:ro") for a in run))
        self.assertFalse([a for a in run if a.endswith(":/src:ro")], "不掛來源目錄")
        self.assertEqual(res.fields()["agentconsole_backend"], "ok")

    def test_skip_reasons_and_red_never_green(self) -> None:
        cases = {
            "docker_absent": ({}, {"which": lambda _n: None}),
            "non_linux_capable": ({"os": "windows"}, {}),
            "mode_off": ({}, {"mode": "off"}),
            "build_failed": ({"image_rc": 1, "pull_rc": 1}, {}),
            "no_tests": ({"run": _cp(0, "nothing\n")}, {}),
        }
        for want, (cfg, kw) in cases.items():
            with self.subTest(want):
                res = self._run(self._fake(**cfg), **kw)
                self.assertEqual((res.value, res.reason), ("skip", want), res)
                self.assertIn(res.reason, linuxleg.REASONS)
        red = self._run(self._fake(run=_cp(1, "BUILD FAILED\n")))
        self.assertEqual(red.value, "red")
        self.assertFalse(red.blocks, "預設 observe：紅不擋 ff")
        self.assertTrue(self._run(self._fake(run=_cp(1, "x")), mode="gate").blocks)
        self.assertEqual(backend_leg.resolve_mode({}), "observe")

    def test_container_legs_runs_backend_only_when_triggered(self) -> None:
        """backend 路徑變更 ⇒ 多一條 backend 腿；其單位在腿真跑後不再算未覆蓋。"""
        fake = self._fake(changed="AgentConsole/backend/x.java")
        with mock.patch.object(engine_bridge_leg.time, "sleep", lambda _s: None):
            res = container_legs.run_container_legs(
                _REPO, "b", "t", env={}, runner=fake, which=lambda _n: "docker",
                guard=lambda body: body(),
            )  # fmt: skip
        self.assertIn("agentconsole_backend", [r.name for r in res.legs])
        self.assertNotIn("agentconsole-ci/backend", res.uncovered)


class ContainerLegsAndUncoveredTest(unittest.TestCase):
    """REQ-AP-CI-11（AT-CI-11-2／11-3、MU-PD-7／8）：容器腿總成、`uncovered` 末行鍵、自動建置。
    受測 `container_legs.py`、`outcome.uncovered_fields`、`linuxleg.run_leg` 自動建置。"""

    def _drive(self, changed: str, fake: FakeDocker, **kw) -> container_legs.ContainerLegsResult:
        args = {"runner": fake, "which": lambda _n: "docker", "guard": lambda body: body()}
        args.update(kw)
        with mock.patch.object(engine_bridge_leg.time, "sleep", lambda _s: None):
            return container_legs.run_container_legs(_REPO, "b", "t", env={}, **args)

    def test_uncovered_fields_always_printed_even_zero(self) -> None:
        """MU-PD-8：`uncovered=0` 也印、`uncovered_units` 只在 n>0 時印；單位去重排序。"""
        self.assertEqual(outcome.uncovered_fields([]), {"uncovered": 0})
        got = outcome.uncovered_fields(["b/y", "a/x", "a/x"])
        self.assertEqual(got, {"uncovered": 2, "uncovered_units": "a/x,b/y"})

    def test_merge_last_line_carries_uncovered_for_any_leg_type(self) -> None:
        """merge 末行恆有 `uncovered=`：單腿結局型別（不認識 uncovered）補 0；容器總成照實印。"""
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")

        def plain(_c, _b, _t):
            return linuxleg.LegResult("ok", img="autosdd-linuxleg:abc")

        res, _ = w.run(linux_leg=plain)
        self.assertEqual(res.verdict, "ok", res)
        self.assertIn("uncovered=0", res.line)
        self.assertNotIn("uncovered_units", res.line)
        w2 = World(self)
        w2.commit(w2.agent(), {"agent.txt": "x\n"}, "agent work")

        def holes(_c, _b, _t):
            return container_legs.ContainerLegsResult([linuxleg.LegResult("ok")], ["a/x"])

        res2, _ = w2.run(linux_leg=holes)
        self.assertIn("uncovered=1 uncovered_units=a/x", res2.line)

    def test_build_failure_is_loud_and_counted_uncovered(self) -> None:
        """AT-CI-11-2：映像缺＋建置失敗 ⇒ `build_failed`、`uncovered≥1` 含 Linux 單位，不靜默。"""
        fake = FakeDocker(changed=_REAL_MODULE, image_rc=1)
        orig = fake.__call__

        def failing(argv, **kw):
            if argv[:2] == ["docker", "build"]:
                fake.calls.append(list(argv))
                return _cp(1, "boom\n")
            return orig(argv, **kw)

        res = self._drive(_REAL_MODULE, fake)
        res2 = container_legs.run_container_legs(
            _REPO, "b", "t", env={}, runner=failing, which=lambda _n: "docker",
            guard=lambda body: body(),
        )  # fmt: skip
        self.assertEqual(res.legs[0].value, "ok", "建置成功＝該腿照跑")
        self.assertEqual((res2.legs[0].value, res2.legs[0].reason), ("skip", "build_failed"))
        self.assertGreaterEqual(res2.fields()["uncovered"], 1)
        self.assertIn("root-infra-ci/root-infra-unittests", res2.fields()["uncovered_units"])
        self.assertNotEqual(res2.legs[0].reason, "no_image")

    def test_auto_build_exactly_once_and_run_stays_offline(self) -> None:
        """AT-CI-11-3／MU-PD-7：映像缺 ⇒ build 恰一次；執行 argv 仍 `--network none`。"""
        fake = FakeDocker(changed=_REAL_MODULE, image_rc=1)
        res = container_legs.run_container_legs(
            _REPO, "b", "t", env={}, runner=fake, which=lambda _n: "docker",
            guard=lambda body: body(),
        )  # fmt: skip
        self.assertEqual(res.legs[0].value, "ok", res.legs[0])
        self.assertEqual(fake.docker_subcommands().count("build"), 1)
        run = next(c for c in fake.calls if c[:2] == ["docker", "run"])
        self.assertEqual(run[run.index("--network") + 1], "none")

    def test_none_and_unimplemented_executors_count_as_uncovered(self) -> None:
        """`none:*` 與尚未實作的腿（backend）不得被當成已驗；engine-bridge 觸發才跑橋接腿。"""
        fake = FakeBridgeDocker(changed="AgentConsole/engine-bridge/a.py")
        res = self._drive("AgentConsole/engine-bridge/a.py", fake)
        # agentconsole-ci 是整個 workflow 觸發：同一份變更也觸發 backend 腿
        # （假 docker 不會真跑 Gradle）
        names = [r.name for r in res.legs]
        self.assertEqual(names, ["linux", "engine_bridge", "agentconsole_backend"])
        self.assertEqual(res.fields()["engine_bridge"], "ok")
        self.assertIn("agentconsole-ci/backend", res.uncovered, "backend 沒真的跑通＝未覆蓋")
        self.assertNotIn("agentconsole-ci/engine-bridge", res.uncovered)
        win = FakeBridgeDocker(os="windows", changed="AgentConsole/engine-bridge/a.py")
        down = self._drive("AgentConsole/engine-bridge/a.py", win)
        self.assertIn("agentconsole-ci/engine-bridge", down.uncovered, "腿沒真的跑＝未覆蓋")
        mac = self._drive(_REAL_MODULE, FakeDocker(changed=_REAL_MODULE))
        self.assertTrue(any(u.startswith("macos-compat-ci/") for u in mac.uncovered), mac.uncovered)


# ---------------------------------------------------------------- 合入前快檢 `autopilot check`
# 受測另含 `precheck.py`、`pre-push` 的 `--fast-layer-only`（OI-20261209-006；S1 D1、D2）。
# WHY：掃描型的鎖幾分鐘能抓到的紅，原本排在基線與全套之後，一輪白付 30 分以上。

#: 掃描型鎖的替身（名字取 SCAN_MODULES 內的真名）：掃整棵樹的過長行。
SCAN = "test_subprocess_encoding_hygiene"
#: 合成樹裡的模組名（不寫成 `檔名.py` 字面，免得被「指名的鎖檔必須存在」掃描當成死信）。
NEW_MOD, BASE_MOD, ADDED_MOD = "test_new_one", "test_zzz", "test_added"
_SCAN_SRC = """import pathlib, unittest


class LintTest(unittest.TestCase):
    def test_e501_debt_only_shrinks(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        long = [p.name for p in root.rglob("*.py")
                if any(len(ln) > 100 for ln in p.read_text("utf-8").splitlines())]
        self.assertEqual(long, [])
"""
_HOOK = """#!/bin/bash
if [ "$#" -eq 1 ] && [ "$1" = "--fast-layer-only" ]; then
  if [ -f FASTRED ]; then
    echo "[pre-push dispatcher] ❌ root-infra：tools/check_ntfs_paths.py 失敗"; exit 1
  fi
  exit 0
fi
exit 0
"""
_LONG = "X = '" + "x" * 120 + "'\n"


def _red_when(red_if: str) -> str:
    """工作樹有 `red_if` 檔就紅的模組。"""
    return f"""import pathlib, unittest


class C(unittest.TestCase):
    def test_x(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        self.assertFalse((root / "{red_if}").exists())
"""


def _precheck_world(tc: unittest.TestCase, files: dict[str, str] | None = None) -> World:
    if cr.find_bash() is None:
        raise unittest.SkipTest("TOOL-ABSENCE：缺 Git Bash")
    w = World(tc)
    w.commit(w.main, {"tools/git-hooks/pre-push": _HOOK, f"tools/tests/{SCAN}.py": _SCAN_SRC,
                      **(files or {})}, "checks")
    return w


def _precheck_merge(w: World, suite: FakeSuite | None = None):
    return w.run(suite=suite, precheck_fn=functools.partial(precheck.check, workers=2),
                 base_env=dict(os.environ))


class PrecheckMergeE2ETest(unittest.TestCase):
    def test_a_preflight_probe_that_did_not_finish_is_never_green(self) -> None:
        for rc, text in ((1, "Traceback"), (0, ""), (1, "PREFLIGHT_DONE")):
            with self.subTest(rc=rc, text=text), \
                    mock.patch.object(precheck, "_run", lambda *a, r=(rc, text): r):
                got = precheck._static(_REPO, dict(os.environ))
                self.assertEqual((got.ok, got.unstarted), (False, True))

    def test_long_line_is_red_at_precheck_and_no_suite_runs(self) -> None:
        w = _precheck_world(self)
        w.commit(w.agent(), {"tools/lib/long.py": _LONG}, "plant a long line")
        head = w.head()
        res, suite = _precheck_merge(w)
        self.assertEqual(res.verdict, "red", res)
        self.assertIn("legs=precheck", res.line)
        self.assertIn(f"failed={SCAN}", res.line)
        self.assertEqual(suite.calls, [], "任何全套都不得跑")
        self.assertEqual(list((w.home / "autopilot").glob("suite-*.log")), [])
        self.assertEqual(w.head(), head)
        lines = [r["line"] for r in outcome.read_trace(w.home) if r.get("step") == "precheck"]
        self.assertTrue(lines and lines[0].startswith(f"PRECHECK_VERDICT=red failed={SCAN} sec="))

    def test_main_already_red_at_precheck_is_carrier_divergence(self) -> None:
        w = _precheck_world(self, {"tools/lib/long.py": _LONG})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, suite = _precheck_merge(w)
        self.assertEqual(res.verdict, "carrier_divergence", res)
        self.assertIn("legs=precheck", res.line)
        self.assertEqual(suite.calls, [])

    def test_all_reds_listed_at_once(self) -> None:
        """快層紅＋兩支模組紅一次列齊，不在第一個紅停。"""
        w = _precheck_world(self)
        w.commit(w.agent(), {"FASTRED": "1\n", "tools/lib/long.py": _LONG,
                             f"tools/tests/{NEW_MOD}.py": _red_when("FASTRED")}, "three reds")
        res, _ = _precheck_merge(w)
        self.assertEqual(res.verdict, "red", res)
        self.assertIn(f"failed=fast:tools/check_ntfs_paths.py,{NEW_MOD},{SCAN}", res.line)

    def test_full_suite_red_reruns_on_main_for_real_and_names_the_miss(self) -> None:
        """D2 端到端（真重跑）：main 本來就紅 ⇒ 不算代理的；快檢沒跑到的模組印 precheck_miss。"""
        w = _precheck_world(self, {f"tools/tests/{BASE_MOD}.py": _red_when("a.txt")})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")

        def suite(clone, env, stdin, log):
            _write(Path(clone), "tools/.last_failure_c_T.log",
                   "===== FAIL: test_zzz.C.test_x =====\n")
            return mg.SuiteResult(1, ["❌ root-infra：tools/tests unittest 失敗"], "tail")

        res, _ = _precheck_merge(w, suite)
        self.assertEqual(res.verdict, "carrier_divergence", res)
        self.assertIn("precheck_miss=test_zzz", res.line)

    def test_module_that_is_new_on_the_branch_is_the_agents_red(self) -> None:
        w = _precheck_world(self)
        w.commit(w.agent(), {f"tools/tests/{ADDED_MOD}.py": "x = 1\n"}, "new module")

        def suite(clone, env, stdin, log):
            _write(Path(clone), "tools/.last_failure_c_T.log",
                   "===== FAIL: test_added.C.test_x =====\n")
            return mg.SuiteResult(1, ["❌ x"], "tail")

        res, _ = w.run(suite=suite, rerun=lambda *a: self.fail("主樹沒有這支，不得重跑"))
        self.assertEqual(res.verdict, "red", res)

    def test_every_listed_item_exists_so_a_rename_cannot_drop_it_silently(self) -> None:
        missing = [m for m in precheck.SCAN_MODULES
                   if not (_REPO / "tools" / "tests" / f"{m}.py").is_file()]
        self.assertEqual(missing, [])

    def test_the_longest_unit_is_dispatched_first(self) -> None:
        # 排到最後的長單位會單獨拖長牆鐘（2026-12-24 快檢實跑 25 分）
        units = precheck._units(_REPO, dict(os.environ),
                                ["test_bash32_compat", "test_selfimproving_fourq_gate"])
        seed = json.loads((_REPO / "tools/lib/parallel_timing_seed.json").read_text("utf-8"))
        costs = [seed.get(u, float("inf")) for u in units]
        self.assertEqual(costs, sorted(costs, reverse=True), units)
        self.assertGreater(len(set(costs)), 1, "樣本要分得出先後")

    def test_affected_tests_are_not_capped(self) -> None:
        files = [f"tools/tests/{p.name}" for p in (_REPO / "tools" / "tests").glob("test_*.py")]
        self.assertGreater(len(precheck.plan(_REPO, files)), 100)


#: 全套開跑前判定的替身：`tools/run_root_unittests.py` 內快檢探針用到的那幾個入口。
_RUNNER_STUB = """import pathlib

_TESTS_DIR = pathlib.Path(__file__).resolve().parent / "tests"
_PATTERN, MIN_TESTS = "test_*.py", 0


class suite_shard:
    spec_problem = staticmethod(lambda: "")


class _Empty:
    countTestCases = staticmethod(lambda: 0)


report_min_tests_note_stale_tokens = report_missing_third_party_prereqs = lambda: []
discover_suite = lambda start: _Empty()
collection_gaps = lambda suite, start: []
report_discovery_placeholders = lambda suite: []


def report_untagged_windows_skip_decorators(tests_dir, pattern):
    stale = tests_dir.parents[1] / "STALE"
    if not stale.is_file():
        return []
    n = stale.read_text("utf-8").strip()
    print(f"下限過期，請重釘為 {n}")
    return [f"掃描面下限：tools/tests 下限過期，請重釘為 {n}"]
"""


class PrecheckStaticScanE2ETest(unittest.TestCase):
    """全套開頭那段判定快檢也要跑（真例：快檢 ok、全套 27 秒就退出）。"""

    def _world(self, files: dict[str, str] | None = None) -> World:
        return _precheck_world(self, {"tools/run_root_unittests.py": _RUNNER_STUB, **(files or {})})

    def test_stale_floor_is_red_at_precheck_with_the_number_to_fill(self) -> None:
        w = self._world()
        w.commit(w.agent(), {"STALE": "7\n"}, "stale floor")
        res, suite = _precheck_merge(w)
        self.assertEqual((res.verdict, suite.calls), ("red", []), res)
        self.assertIn("failed=static", res.line)
        self.assertIn("請重釘為 7", "\n".join(res.detail))

    def test_main_already_stale_is_not_the_agents_red_even_if_the_number_moved(self) -> None:
        w = self._world({"STALE": "7\n"})
        w.commit(w.agent(), {"STALE": "8\n"}, "number moved")
        res, _ = _precheck_merge(w)
        self.assertEqual(res.verdict, "carrier_divergence", res)

    def test_every_gate_main_runs_before_the_suite_is_in_the_probe(self) -> None:
        """全套開跑前多一道判定而快檢沒接＝又一次「快檢綠、全套秒退」。"""
        source = (_REPO / "tools/run_root_unittests.py").read_text("utf-8")
        main = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.FunctionDef) and n.name == "main")
        gates = {(c.func.attr if isinstance(c.func, ast.Attribute) else c.func.id)
                 for stmt in main.body if isinstance(stmt, ast.If)
                 for c in ast.walk(stmt.test) if isinstance(c, ast.Call)} - {"is_dir"}
        self.assertIn("report_untagged_windows_skip_decorators", gates)
        self.assertEqual({g for g in gates if f"{g}(" not in precheck._PREFLIGHT}, set())


class PrecheckUnstartedE2ETest(unittest.TestCase):
    """起不來不是「main 本來就紅」：兩邊都起不來＝載具問題，要照實標。"""

    def _assert_unstarted(self, res, suite) -> None:
        self.assertEqual((res.verdict, suite.calls), ("carrier_leak", []), res)
        self.assertIn("why=precheck_unstarted", res.line)

    def test_hook_without_the_flag_on_main_too(self) -> None:
        w = _precheck_world(self, {precheck.HOOK: "#!/bin/bash\nexit 0\n"})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        self._assert_unstarted(*_precheck_merge(w))

    def test_no_bash(self) -> None:
        w = _precheck_world(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        with mock.patch.object(cr, "find_bash", return_value=None):
            self._assert_unstarted(*_precheck_merge(w))

    def test_interpreter_missing(self) -> None:
        w = _precheck_world(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        with mock.patch.object(precheck, "_python", return_value=str(w.main / "nope.exe")):
            self._assert_unstarted(*_precheck_merge(w))

    def test_candidate_breaking_the_hook_stays_its_own_red(self) -> None:
        w = _precheck_world(self)
        w.commit(w.agent(), {precheck.HOOK: "#!/bin/bash\nexit 0\n"}, "drop the flag")
        res, _ = _precheck_merge(w)
        self.assertEqual(res.verdict, "red", res)

    def test_switch_to_main_failing_never_reads_as_main_red(self) -> None:
        w = _precheck_world(self, {"tools/lib/long.py": _LONG})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")

        def no_detach(cmd, *a, **k):
            if "switch" in cmd and "--detach" in cmd:
                return subprocess.CompletedProcess(cmd, 1, "", "boom")
            return subprocess.run(cmd, *a, **k)

        res, _ = w.run(precheck_fn=functools.partial(precheck.check, workers=2),
                       base_env=dict(os.environ), git_runner=no_detach)
        self.assertEqual(res.verdict, "red", res)


class PrecheckStrictnessTest(unittest.TestCase):
    """`tools/lib/autopilot/precheck.py` 的快檢不得比全套寬（獨立 QA s8 的存活突變）。"""

    def _tree(self, files: dict[str, str]) -> Path:
        root = Path(tempfile.mkdtemp(prefix="ap_precheck_tree_"))
        self.addCleanup(drop_tree, root)
        for rel, text in files.items():
            _write(root, rel, text)
        return root

    def test_a_module_that_exits_zero_without_running_is_red(self) -> None:
        tree = self._tree({f"tools/tests/{NEW_MOD}.py": "import os\nos._exit(0)\n"})
        got = precheck.run_items(tree, dict(os.environ), [NEW_MOD], workers=1)
        self.assertFalse(got[NEW_MOD].ok)

    def test_a_hook_without_the_flag_is_red(self) -> None:
        tree = self._tree({precheck.HOOK: "#!/bin/bash\nexit 0\n"})
        got = precheck.run_items(tree, dict(os.environ), [precheck.FAST], workers=1)
        self.assertEqual([(k, v.ok) for k, v in got.items()], [("fast:unsupported", False)])

    def test_a_module_the_expansion_missed_still_runs(self) -> None:
        with mock.patch.object(precheck, "_run", return_value=(0, 'UNITS=["test_a.C"]')):
            units = precheck._units(_REPO, {}, ["test_a", "test_b"])
        self.assertEqual(units, ["test_a.C", "test_b"])

    def test_a_red_subtest_keeps_its_name_in_the_suite_evidence(self) -> None:
        """抽不到名字的 subTest 紅會被同模組的主樹舊紅吸收成 carrier_divergence。"""
        names = extract_failed_tests(f"===== FAIL: {BASE_MOD}.C.test_new (name='a b') =====\n")
        self.assertEqual(names, [f"{BASE_MOD}.C.test_new"])

    def test_an_unrecognised_red_is_never_absorbed_by_an_old_red(self) -> None:
        tree = self._tree({f"tools/tests/{BASE_MOD}.py": "x = 1\n"})
        old = f"{BASE_MOD}.C.test_x"
        found = FailureEvidence(failed_tests=[old, "no_such_module.C.test_y"])
        verdict, _, _ = precheck.red_suite(
            mg.SuiteResult(1, ["❌ x"], "tail"), found, tree, None,
            lambda _items: {BASE_MOD: precheck.ItemResult(False, {old})})
        self.assertEqual(verdict, "red")


class PrecheckMentionTest(unittest.TestCase):
    """測試把被改的檔當文字讀，快檢也要挑得到（OI-20261225-009）。"""

    _tree = PrecheckStrictnessTest._tree
    SUB = "AISDLC_SDD/scripts"
    ROOT = "tools/tests/test"  # 假樹的檔名，拆開寫才不會被當成真鎖檔的座標

    def _picked(self, files: dict[str, str], *changed: str) -> list[str]:
        return precheck.plan(self._tree(files), list(changed))

    def test_a_test_that_names_the_changed_file_is_picked(self) -> None:
        files = {f"{self.ROOT}_reads.py": "# 只在註解提到 planner.py\n",
                 f"{self.ROOT}_doc.py": "D = 'gone.md'\n",
                 f"{self.ROOT}_other.py": "x = 'quota_planner.py planner.pyc'\n"}
        got = self._picked(files, "tools/planner.py", "docs/gone.md")  # 兩檔樹上都沒有＝刪除
        self.assertIn("test_reads", got)
        self.assertIn("test_doc", got)
        self.assertNotIn("test_other", got, "檔名只是別的字串的一段，不算提到")

    def test_a_common_name_needs_the_full_path(self) -> None:
        files = {f"{self.ROOT}_bare.py": "x = 'README.md __init__.py'\n",
                 f"{self.ROOT}_full.py": "x = 'AgentConsole/README.md'\n"}
        got = self._picked(files, "AgentConsole/README.md", "tools/lib/__init__.py")
        self.assertIn("test_full", got)
        self.assertNotIn("test_bare", got)

    def test_a_shared_name_also_needs_its_directory(self) -> None:
        tree = self._tree({
            "tools/lib/alpha/runner.py": "", "tools/lib/beta/runner.py": "",
            f"{self.ROOT}_alpha.py": "P = ROOT / ALPHA_DIR / 'runner.py'\n",
            f"{self.ROOT}_beta.py": "P = ROOT / 'beta' / 'runner.py'\n"})
        _git(tree, "init", "-q")
        _git(tree, "add", "-A")
        got = precheck.plan(tree, ["tools/lib/alpha/runner.py"])
        self.assertIn("test_alpha", got)
        self.assertNotIn("test_beta", got)

    def test_subproject_script_tests_are_picked(self) -> None:
        tests = f"{self.SUB}/tests"
        files = {f"{tests}/test_gate.py": "x = 'ci-gate.ps1'\n",
                 f"{tests}/test_else.py": "x = 1\n"}
        got = self._picked(files, f"{self.SUB}/ci-gate.ps1")
        self.assertIn(f"{tests}/test_gate.py", got)
        self.assertNotIn(f"{tests}/test_else.py", got)

    def test_root_changes_reach_subproject_tests(self) -> None:
        """子專案的測試讀根層的檔也要跑；掃根層全樹的那支每次都跑。"""
        reads, scanner = f"{self.SUB}/tests/test_z.py", precheck.mentions.ROOT_SCANNERS[0]
        got = self._picked({reads: "x = 'budget.py'\n", scanner: "x = 1\n"}, "tools/budget.py")
        self.assertEqual([i for i in got if "/" in i], [reads, scanner])
        self.assertTrue((_REPO / scanner).is_file())

    def test_autoclaude_changed_and_naming_tests_are_picked_but_not_perf(self) -> None:
        files = {"AutoClaude/tests/tools/test_names.py": "x = 'gate_tool.py'\n",
                 "AutoClaude/tests/tools/test_edited.py": "x = 1\n",
                 "AutoClaude/tests/perf/test_speed.py": "x = 'gate_tool.py'\n"}
        got = self._picked(files, "AutoClaude/tools/gate_tool.py",
                           "AutoClaude/tests/tools/test_edited.py",
                           "AutoClaude/tests/tools/test_removed.py")
        self.assertEqual([i for i in got if i.startswith("AutoClaude/")],
                         ["AutoClaude/tests/tools/test_edited.py",
                          "AutoClaude/tests/tools/test_names.py"])

    def test_subproject_items_run_and_report_red(self) -> None:
        marks = "[tool.pytest.ini_options]\naddopts = ['-n', 'auto']\nmarkers = ['pg_real: x']\n"
        red, pg = "AutoClaude/tests/test_red.py", "AutoClaude/tests/test_pg.py"
        sub = f"{self.SUB}/tests/test_ok.py"
        tree = self._tree({
            "AutoClaude/pyproject.toml": marks,
            red: "def test_x():\n    assert False\n",
            pg: "import pytest\n\n\n@pytest.mark.pg_real\ndef test_x():\n    assert False\n",
            sub: "def test_x():\n    pass\n"})
        got = precheck.run_items(tree, dict(os.environ), [red, pg, sub], workers=2)
        self.assertEqual({k: v.ok for k, v in got.items()}, {red: False, pg: True, sub: True},
                         {k: v.tail for k, v in got.items()})
        self.assertEqual(got[red].names, {"tests/test_red.py::test_x"})

    def test_a_subproject_run_drops_the_root_search_path(self) -> None:
        env = {"PYTHONPATH": os.pathsep.join(
            [str(_REPO / "tools" / "tests"), "keep", str(_REPO / "tools")])}
        for unit, cwd in (("AutoClaude/tests/test_a.py", _REPO / "AutoClaude"),
                          (f"{self.SUB}/tests/test_a.py", _REPO)):
            argv, got_cwd, got = precheck.mentions.pytest_call(_REPO, "py", unit, env)
            self.assertEqual((got_cwd, got["PYTHONPATH"]), (cwd, "keep"), argv)
            self.assertEqual("addopts=" in argv, cwd != _REPO, "子專案的 -n auto 要關掉")
        self.assertFalse(precheck.mentions.passed(f"{self.SUB}/tests/test_a.py", 5))

    def test_red_legs_are_only_failure_conclusions(self) -> None:
        note = "ℹ️ macOS 欄上次量測很久了；真正有牙的是本機平台欄，見同段的 ✅／❌ 那一行"
        why = "[pre-push dispatcher] 真因＝上面輸出裡**最後一個 ❌ 開頭的行**，往上捲找它，"
        leg = "[pre-push dispatcher] ❌ root-infra：tools/tests unittest 失敗"
        total = "[pre-push dispatcher] ❌❌❌ 本次 push 被擋下（rc=1）"
        text = "\n".join([note, leg, "  ❌ 子閘門失敗", total, why])
        self.assertEqual(mg.parse_red_legs(text, 1), [leg, "❌ 子閘門失敗"])
        self.assertEqual(mg.parse_red_legs("\n".join([note, why]), 1), ["rc=1"])


#: 略過估算的替身：只回一筆，驗快檢探針有沒有呼叫它、紅有沒有傳出來。
_ESTIMATE_STUB = """seen = []
install = lambda: seen.append("install")
uninstall = lambda: seen.append("uninstall")


def problems(cases):
    print("+ test_new.C.test_windows_only order=" + ",".join(seen))
    return [("tools/tests@linux 略過數超過上限", "明細")]
"""


#: 假樹要是正規套件，探針的 `lib` 才不會落到 PYTHONPATH 上的真樹
_STUB_PACKAGE = {"tools/lib/__init__.py": "", "tools/lib/autopilot/__init__.py": ""}


class PrecheckLikeGitHubTest(unittest.TestCase):
    """GitHub 上才紅的三種成因，快檢要在本機重現（OI-20261225-009；`e2915c70`）。"""

    _tree = PrecheckStrictnessTest._tree
    PROBE = f"tools/tests/{NEW_MOD}.py"

    def _unit(self, body: str) -> precheck.ItemResult:
        source = ("import os, sys, unittest\n\n\nclass C(unittest.TestCase):\n"
                  f"    def test_x(self):\n        {body}\n")
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        return precheck.run_items(self._tree({self.PROBE: source}), env, [NEW_MOD],
                                  workers=1)[NEW_MOD]

    def test_a_child_of_a_test_gets_the_windows_runner_console(self) -> None:
        code = "import sys; print(sys.stdout.encoding)"
        got = self._unit("import subprocess; run = lambda *f: subprocess.run("
                         f"[sys.executable, *f, '-c', {code!r}], capture_output=True, "
                         "text=True).stdout.strip(); "
                         "self.assertEqual((sys.stdout.encoding, run(), run('-X', 'utf8')), "
                         "('utf-8', 'cp1252', 'utf-8'))")
        self.assertTrue(got.ok, got.tail)

    def test_the_runner_console_still_raises_on_unencodable_text(self) -> None:
        """runner 上印不出的字是炸掉而不是變問號：模擬時不得放寬編碼錯誤處理。"""
        code = "print(chr(0x6574))"
        got = self._unit("import subprocess; r = subprocess.run("
                         f"[sys.executable, '-X', 'utf8=0', '-c', {code!r}], capture_output=True, "
                         "env={k: v for k, v in os.environ.items() if k != 'PYTHONIOENCODING'}); "
                         "self.assertIn(b'UnicodeEncodeError', r.stderr); "
                         "self.assertNotEqual(r.returncode, 0)")
        self.assertTrue(got.ok, got.tail)

    def test_the_red_tail_stays_readable(self) -> None:
        got = self._unit("self.fail(chr(0x6574) + chr(0x6a94))")
        self.assertFalse(got.ok)
        self.assertIn(chr(0x6574) + chr(0x6a94), got.tail)

    def test_the_static_probe_asks_the_platform_skip_estimate(self) -> None:
        tree = self._tree({precheck.RUNNER: _RUNNER_STUB,
                           **_STUB_PACKAGE, "tools/lib/autopilot/platform_skips.py": _ESTIMATE_STUB,
                           "tools/lib/parallel_shard.py": "_flatten = lambda suite: []\n"})
        got = precheck._static(tree, {**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual((got.ok, got.names), (False, {"tools/tests@linux 略過數超過上限"}),
                         got.tail)
        self.assertIn("order=install,uninstall", got.tail, "要在探索前後包住")

    def test_a_broken_estimate_is_not_silently_skipped(self) -> None:
        tree = self._tree({precheck.RUNNER: _RUNNER_STUB,
                           **_STUB_PACKAGE,
                           "tools/lib/autopilot/platform_skips.py": "import no_such_module\n"})
        got = precheck._static(tree, {**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual((got.ok, got.unstarted), (False, True))

    def test_the_linux_leg_temp_root_is_a_symlink(self) -> None:
        """暫存根上層走符號連結、深度比照 macOS（TMPDIR≥48、解析後≥56；OI-20261226-015）。"""
        script, root = linuxleg._SCRIPT, linuxleg.TMP_ROOT
        fence = linuxleg.FENCE_NAME
        self.assertIn(f"ln -s /tmp/private /tmp/t; export TMPDIR={root}/{fence}; ", script)
        self.assertTrue(fence.startswith(endurance_env.FENCE_PREFIX), "照 CI 的圍籬目錄形狀")
        self.assertEqual(len(fence), len(endurance_env.FENCE_PREFIX) + 8, "同 mkdtemp 的長度")
        self.assertNotRegex(script, r"mkdir -p [^;]*/tmp/t\b", "先建成目錄就連不成")
        self.assertIn(linuxleg.REAL_TMP_ROOT, script.split("ln -s")[0], "真目錄要先建")
        real = root.replace(linuxleg._TMP_LINK, linuxleg._TMP_REAL, 1)
        self.assertEqual(real, linuxleg.REAL_TMP_ROOT)
        self.assertGreaterEqual(len(root), 48)
        self.assertGreaterEqual(len(linuxleg.REAL_TMP_ROOT), 56)
        argv = linuxleg.container_argv("img:1", Path("/c"), ["test_x.py"], "n")
        self.assertIn(f"AUTOSDD_TEST_TMP_ROOT={root}", argv)


_SKIP_WAYS = '''import unittest
from skip_tag_policy import WINDOWS_NATIVE_SKIP_TAG as TAG
import skip_tag_policy

REASON = f"{TAG} 常數"

def need_windows(case):
    case.skipTest(REASON)

class Raises(unittest.TestCase):
    def test_x(self):
        raise unittest.SkipTest(f"{TAG} x")

class InSetUpClass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest(TAG + " x")
    def test_x(self): ...

class Chained(unittest.TestCase):
    def test_x(self):
        self.skipTest(skip_tag_policy.WINDOWS_NATIVE_SKIP_TAG + " x")

class Helper(unittest.TestCase):
    def _need(self):
        self._deeper()
    def _deeper(self):
        self.skipTest(f"{TAG} x")
    def test_x(self):
        self._need()

class _Base(unittest.TestCase):
    def setUp(self):
        self.skipTest(f"{TAG} x")

class BaseSetUp(_Base):
    def setUp(self):
        super().setUp()
    def test_x(self): ...

class ModuleHelper(unittest.TestCase):
    def test_x(self):
        need_windows(self)

class OnlyAString(unittest.TestCase):
    def test_x(self):
        sample = "self.skipTest(f'{WINDOWS_NATIVE_SKIP_TAG} x')"

class Overridden(_Base):
    def setUp(self): ...
    def test_x(self): ...
'''


class SkipPlatformEstimateTest(unittest.TestCase):
    """`tools/lib/autopilot/platform_skips.py`：在本機估別平台的略過集合。"""

    WIN = estimate.WINDOWS_NATIVE_SKIP_TAG
    MAC = estimate.MAC_NATIVE_SKIP_TAG

    def _cases(self) -> list:
        win, mac = self.WIN, self.MAC
        estimate.install()
        when, unless = unittest.skipIf, unittest.skipUnless  # 別名：站點普查不把假案例算進去
        try:
            @unless(True, f"{win} 整類")
            class Base(unittest.TestCase):
                def test_in_class(self): ...

            class Child(Base):
                def test_child(self): ...

            class Plain(unittest.TestCase):
                @when(False, f"{mac} 單支")
                def test_mac(self): ...

                @when(False, "缺工具")
                def test_untagged(self): ...

                def test_plain(self): ...
        finally:
            estimate.uninstall()
        return [Base("test_in_class"), Child("test_child"), Child("test_in_class"),
                Plain("test_mac"), Plain("test_untagged")]

    def test_a_runtime_skip_with_a_platform_tag_counts(self) -> None:
        source = 'self.skip' + 'Test(f"{MAC_NATIVE_SKIP_TAG} x")'
        with mock.patch.object(estimate.inspect, "getsource", return_value=source):
            self.assertEqual(estimate._runtime_tags(len), (self.MAC,))

    def test_tags_follow_decorators_and_inheritance(self) -> None:
        self.assertIs(unittest.skipIf, estimate._ORIGINAL[0], "探索完要還原")
        got = [estimate.platform_tags(c) for c in self._cases()]
        self.assertEqual(got, [{self.WIN}] * 3 + [{self.MAC}, set()])

    def test_a_subclass_tag_does_not_leak_to_its_parent(self) -> None:
        estimate.install()
        try:
            class Parent(unittest.TestCase):
                def test_x(self): ...

            @getattr(unittest, "skipUnless")(True, f"{self.WIN} 子類")
            class Child(Parent):
                pass
        finally:
            estimate.uninstall()
        self.assertEqual(estimate.platform_tags(Parent("test_x")), set())
        self.assertEqual(estimate.platform_tags(Child("test_x")), {self.WIN})

    def test_a_keyword_reason_is_accepted_and_tagged(self) -> None:
        """`skipUnless(條件, reason=…)` 是合法寫法：不得炸掉整個模組。"""
        estimate.install()
        try:
            @getattr(unittest, "skipUnless")(True, reason=f"{self.WIN} 具名")
            class Keyword(unittest.TestCase):
                def test_x(self): ...
        finally:
            estimate.uninstall()
        self.assertEqual(estimate.platform_tags(Keyword("test_x")), {self.WIN})

    def test_every_way_of_writing_a_runtime_skip_is_seen(self) -> None:
        """`raise SkipTest`、`setUpClass`、屬性串接、輔助方法、基底類別 `setUp` 都估得到。"""
        root = Path(tempfile.mkdtemp(prefix="ap_skip_ways_"))
        self.addCleanup(drop_tree, root)
        (root / "ap_skip_ways_sample.py").write_text(_SKIP_WAYS, encoding="utf-8")
        with mock.patch.object(sys, "path", [str(root), *sys.path]):
            sample = importlib.import_module("ap_skip_ways_sample")
        self.addCleanup(sys.modules.pop, "ap_skip_ways_sample", None)
        for name in ("Raises", "InSetUpClass", "Chained", "Helper", "BaseSetUp", "ModuleHelper"):
            got = estimate.platform_tags(getattr(sample, name)("test_x"))
            self.assertEqual(got, {self.WIN}, name)
        for name in ("OnlyAString", "Overridden"):
            self.assertEqual(estimate.platform_tags(getattr(sample, name)("test_x")), set(), name)

    def test_predict_counts_per_platform(self) -> None:
        tagged = {"m.C.win": {self.WIN}, "m.C.mac": {self.MAC}, "m.C.old": {"[TOOL-ABSENCE]"},
                  "m.C.both": set()}
        ledger = {"m.C.old", "m.C.deleted", "m.C.exempt_gone"}
        exempt = ["m.C.exempt_gone"]
        self.assertEqual(estimate.predict(ledger, tagged, "linux", exempt),
                         (4, ["m.C.mac", "m.C.win"], ["m.C.deleted"]))
        self.assertEqual(estimate.predict(ledger, tagged, "darwin", exempt),
                         (3, ["m.C.win"], ["m.C.deleted"]))

    def test_a_ledger_id_that_lost_its_platform_skip_is_listed(self) -> None:
        """落款內的測試拿掉平台略過（到處都跑），GitHub 的集合比對會紅；缺工具那種不算。"""
        tagged = {"m.C.now_runs": set(), "m.C.mac_only": {self.MAC}, "m.C.tool": {"[TOOL-ABSENCE]"}}
        self.assertEqual(estimate.predict(set(tagged), tagged, "linux", []),
                         (2, [], ["m.C.now_runs"]))
        self.assertEqual(estimate.predict(set(tagged), tagged, "darwin", []),
                         (1, [], ["m.C.mac_only", "m.C.now_runs"]))

    def _problems(self, ledger_ids: list, ceiling: int) -> list:
        cases = self._cases()[:1]
        path = Path(tempfile.mkdtemp(prefix="ap_skip_ledger_")) / "ledger.json"
        self.addCleanup(drop_tree, path.parent)
        path.write_text(json.dumps({"t@linux": {"skipped": ledger_ids}}), encoding="utf-8")
        table = {"t@linux": {"platform": ceiling}}
        with mock.patch.object(estimate.skip_group_policy, "_RUNTIME_SKIP_CEILING", table):
            return estimate.problems(cases, ledger_path=path, tree="t")

    def test_over_the_ceiling_names_the_tests(self) -> None:
        got = dict(self._problems([], 0))
        self.assertEqual(sorted(got), ["t@linux 略過 id 落款不符", "t@linux 略過數超過上限"])
        self.assertIn("1 支 > 上限 0", got["t@linux 略過數超過上限"])
        self.assertIn("test_in_class", got["t@linux 略過數超過上限"])

    def test_within_the_ceiling_and_on_the_ledger_is_quiet(self) -> None:
        ids = [self._cases()[0].id()]
        self.assertEqual(self._problems(ids, 1), [])
        self.assertEqual([n for n, _ in self._problems(ids, 0)], ["t@linux 略過數超過上限"])


class CheckWorktreeE2ETest(unittest.TestCase):
    """`autopilot check` 在開發者 worktree 直接跑：驗的是含未提交修改的現況，且不留 clone。"""

    def _run(self, w: World, wt: Path, **kw):
        tmp = Path(tempfile.mkdtemp(prefix="ap_chk_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.object(precheck.temp_roots, "configured_tmp_root",
                                        return_value=str(tmp)):
            res = precheck.check_worktree(wt, home=w.home, workers=2, emit=lambda _s: None,
                                          **{"repin_fn": lambda c, e, b: [], **kw})
        return res, sorted(p.name for p in tmp.iterdir())

    def test_uncommitted_and_untracked_changes_are_checked(self) -> None:
        w = _precheck_world(self, {".gitignore": ".env\n.venv/\n"})
        (w.main / ".venv").mkdir()
        wt = w.agent()
        ok, left = self._run(w, wt)
        self.assertEqual((ok.red_names(), left), ([], []), ok.detail())
        self.assertTrue(ok.line().startswith("PRECHECK_VERDICT=ok failed=none sec="), ok.line())
        _write(wt, "tools/lib/untracked_long.py", _LONG)
        red, left = self._run(w, wt)
        self.assertEqual((red.red_names(), left), ([SCAN], []), red.detail())
        self.assertEqual(_git(wt, "status", "--porcelain").split()[0], "??", "工作樹不被寫")

    def test_a_branch_name_as_base_becomes_a_commit_before_the_clone(self) -> None:
        """`--base main`：clone 裡沒有這個分支名；沒先解成提交，記帳就切不到基準（2026-12-30）。"""
        w = _precheck_world(self, {".gitignore": ".env\n.venv/\n"})
        (w.main / ".venv").mkdir()
        want, name = (_git(w.main, "rev-parse", *a, "HEAD").strip() for a in ((), ("--abbrev-ref",)))
        seen: list[str] = []
        wt = w.agent()
        self._run(w, wt, base=name, repin_fn=lambda c, e, b: seen.append(b) or [])
        self.assertEqual(seen, [want])
        res, _ = self._run(w, wt, base="no-such-ref")
        self.assertTrue(res.red_names())
        self.assertIn("--base", "".join(res.detail()))

    def test_repin_refusal_is_red_like_merge(self) -> None:
        w = _precheck_world(self, {".gitignore": ".env\n.venv/\n"})
        (w.main / ".venv").mkdir()
        res, _ = self._run(w, w.agent(), repin_fn=lambda c, e, b: ["護欄層淨額 +1"])
        self.assertEqual(res.red_names(), ["repin"])


class FastLayerFlagTest(unittest.TestCase):
    """真 `pre-push`：`--fast-layer-only` 只跑快層（清單仍只住 hook）。"""

    def test_real_hook_runs_only_the_fast_layer(self) -> None:
        bash = cr.find_bash()
        if bash is None:
            raise unittest.SkipTest("TOOL-ABSENCE：缺 Git Bash")
        root = Path(tempfile.mkdtemp(prefix="ap_fastflag_"))
        self.addCleanup(shutil.rmtree, root, True)
        for rel in (precheck.HOOK, "tools/lib/windowsapps_guard.sh"):
            _write(root, rel, (_REPO / rel).read_text(encoding="utf-8"))
        _git(root, "init", "-q")
        env = {**os.environ, "GITHUB_ACTIONS": "true"}
        proc = subprocess.run(
            [bash, (root / precheck.HOOK).as_posix(), precheck.FAST_FLAG], cwd=root, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            stdin=subprocess.DEVNULL)
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 1, out)  # 空樹：守門全缺＝紅
        keys = {m.group(2) for ln in out.splitlines()
                if (m := precheck._FAST_RED.search(ln)) and m.group(2)}
        self.assertIn("tools/check_ntfs_paths.py", keys, "紅行須認得出是哪一支守門")
        self.assertNotIn("fail-safe", out, "不得走進推送範圍判定與各 leg")

    def test_flag_needs_exactly_one_argument_so_git_push_cannot_hit_it(self) -> None:
        text = (_REPO / precheck.HOOK).read_text(encoding="utf-8")
        self.assertIn('[ "$#" -eq 1 ] && [ "$1" = "--fast-layer-only" ]', text)

GATED_CI = """name: root-infra-ci
on:
  push:
    branches: [main, "ci-preflight/**"]
  workflow_dispatch:
jobs:
  unit:
    runs-on: ubuntu-latest
    steps: []
"""


class RedGateMergeTest(unittest.TestCase):
    """合入關接非綠守衛（APD §21.12 十一；REQ-AP-CI-54）；`tools/lib/autopilot/redgate.py`。"""

    def _case(self, msg: str = "agent work") -> World:
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, msg)
        return w

    def test_merge_asks_at_the_start_and_again_right_before_ff(self) -> None:
        """AC-CI-54b：開頭被擋 ⇒ 不跑全套；開頭判不出 ⇒ 全套照跑但不 ff；ff 前非 0 一律不 ff。"""
        for answers, held, suites in (([1], False, 0), ([0, 1], True, 1), ([3, 3], True, 1),
                                      ([0, 3], True, 1)):
            with mock.patch.object(redgate, "ask", side_effect=answers) as ask:
                w = self._case()
                before = w.head()
                res, suite = w.run()
            self.assertEqual((res.verdict, w.head()), ("red", before), answers)
            self.assertEqual((ask.call_count, len(suite.calls)), (len(answers), suites))
            self.assertIn("legs=ci_red_gate", res.line)
            self.assertEqual("ff_held=1" in res.line, held)
        with mock.patch.object(redgate, "ask", side_effect=[3, 0]):
            self.assertEqual(self._case().run()[0].verdict, "ok", "中途恢復就放行")

    def _refused_by_external_gate(self, *patches) -> str:
        """外部複審閘不放行 ⇒ 全套不跑、不 ff；回結果行。"""
        for patch in (mock.patch.object(redgate, "ask", return_value=0), *patches):
            patch.start()
            self.addCleanup(patch.stop)
        w = self._case()
        before = w.head()
        res, suite = w.run()
        self.assertEqual((res.verdict, w.head(), len(suite.calls)), ("red", before, 0))
        return res.line

    def test_external_gate_blocks_the_merge_opening(self) -> None:
        box = tempfile.TemporaryDirectory(prefix="ap_world_")
        self.addCleanup(box.cleanup)
        stub = Path(box.name) / "gate_stub.py"
        seen = Path(box.name) / "argv.txt"
        stub.write_text("import pathlib, sys\n"
                        f"pathlib.Path({str(seen)!r}).write_text(' '.join(sys.argv[1:]), "
                        "encoding='utf-8')\nsys.exit(1)\n", encoding="utf-8")
        line = self._refused_by_external_gate(mock.patch.object(redgate, "EXTERNAL_GATE", stub))
        self.assertIn("legs=ci_red_gate", line)
        argv = seen.read_text(encoding="utf-8").split()
        self.assertEqual((argv[0], argv[1], argv[3], argv[5]),
                         ("gate", "--repo", "--base", "--tip"))

    def test_external_gate_that_cannot_start_blocks(self) -> None:
        broken = mock.Mock(executable="autosdd-no-such-python")
        self.assertIn("legs=ci_red_gate",
                      self._refused_by_external_gate(mock.patch.object(redgate, "sys", broken)))

    def test_the_last_look_is_at_the_commit_that_will_land(self) -> None:
        seen: list[tuple] = []

        def ask(at, root, tip, _emit, *, base="", claim_only=False, tree=None):
            seen.append((at, root, tip, base, claim_only, tree is not None))
            return 0
        w = self._case()
        head, tip = w.head(), _git(w.main, "rev-parse", "worktree-agent-x")
        with mock.patch.object(redgate, "ask", ask):
            self.assertEqual(w.run()[0].verdict, "ok")
        self.assertEqual(seen, [("merge", w.main, tip, head, True, False),
                                ("merge", w.main, w.head(), head, False, True)])

    def _github(self, w: World, hub: Hub) -> tuple[list, Callable]:
        """真判準、真預跑、真推送（本機 bare 當 origin）；只有 GitHub 是假的。"""
        waited: list[tuple[str, list[str]]] = []

        def ask(at, root, tip, emit, *, base="", claim_only=False, tree=None):
            return gate.enforce(at, root=tree or root, tip=tip, base=base, run=hub, now=hub.now,
                                need_green=not claim_only, say=emit)

        def ci_wait(_main, args, _emit):
            if args[0] != "--commit":
                return cipreflight.CiResult(0)
            waited.append((args[1], args[3:-2:2]))
            hub.tip_rows = [run_row(9, args[1])]
            hub.jobs = {9: [{"id": 1, "name": "unit", "conclusion": hub.unit}]}
            return cipreflight.CiResult(0 if hub.unit == "success" else 1)
        for target, name, new in ((redgate, "ask", ask),
                                  (population, "recent_nongreen", lambda run, _s: list(run.live)),
                                  (population, "one_run", lambda _r, _x: None)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        be = cipreflight.Backend(ci_wait=ci_wait, sleep=lambda _s: None,
                                 dispatch=lambda *_a: self.fail("推送就會觸發的不重派"))
        hub.now, hub.unit = NOW, "success"

        def preflight(*a, main=w.main, **k):
            return cipreflight.run(*a, main=main, backend=be, emit=lambda _s: None, **k)
        return waited, preflight

    def _world(self) -> World:
        w = World(self)
        w.commit(w.main, {".github/workflows/root-infra-ci.yml": GATED_CI}, "ci")
        bare = w.root / "origin.git"
        _git(w.root, "init", "-q", "--bare", "-b", "main", str(bare))
        _git(w.main, "remote", "add", "origin", str(bare))
        _git(w.main, "push", "-q", "origin", "main")
        return w

    def test_red_blocks_work_but_never_the_fix(self) -> None:
        """端到端：有紅 → 一般提交被擋 → 修紅提交（沒動 workflow）強制預跑、綠了才進 → 推送放行
        → 轉綠後一般提交放行。"""
        w, hub = self._world(), Hub([red()])
        waited, leg = self._github(w, hub)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        before = w.head()
        res, suite = w.run(ci_preflight=leg)
        self.assertEqual((res.verdict, w.head(), suite.calls, waited), ("red", before, [], []))

        w.commit(w.agent("worktree-agent-fix"), {"fix.txt": "x\n"}, "fix it\n\nCI-Fix: #2")
        hub.unit = "failure"
        res, _ = w.run("worktree-agent-fix", ci_preflight=leg)
        self.assertEqual((res.verdict, w.head(), len(waited)), ("red", before, 1), res)
        self.assertIn("legs=ci_preflight", res.line, "預跑紅就停，不 ff")
        hub.unit = "success"
        res, _ = w.run("worktree-agent-fix", ci_preflight=leg)
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual(waited[-1], (w.head(), ["root-infra-ci"]), "預跑的就是落地的那個提交")

        def push(**more):
            return pushgate.push(main=w.main, home=w.home, quota_fn=lambda _r: "CONTINUE",
                                 emit=lambda _s: None, **more)
        with mock.patch.object(pushgate, "net_problems", return_value=[]):
            self.assertEqual(push(dry_run=True)[0], "ok", "同一個提交預跑過，推送不必再驗")
            w.commit(w.main, {"later.txt": "x\n"}, "帳本之類的後續提交")
            self.assertEqual(push()[0], "red", "SHA 變了：沒有預跑能力就擋")
            hub.unit = "failure"
            self.assertEqual(push(preflight_fn=leg)[0], "red", "預跑紅不得放行")
            hub.unit = "success"
            verdict, line = push(preflight_fn=leg)
        self.assertEqual(verdict, "ok", line)
        self.assertEqual(waited[-1][0], w.head())
        self.assertEqual(_git(w.root / "origin.git", "rev-parse", "main"), w.head())

        _waited, leg = self._github(w, Hub([red(**FIXED)]))
        self.assertEqual(w.run(ci_preflight=leg)[0].verdict, "ok", "轉綠後一般提交放行")

    def test_a_group_still_in_grace_is_preflighted_before_it_starts_to_block(self) -> None:
        """全套要跑很久：開頭還在寬限內的群，ff 前可能已經擋人；宣告了就先預跑。"""
        w, hub = self._world(), Hub([red(first_h=1.0)])
        waited, leg = self._github(w, hub)
        w.commit(w.agent(), {"fix.txt": "x\n"}, "fix it\n\nCI-Fix: #2")
        suite = FakeSuite(w.head())

        def slow(*a):
            hub.now = NOW + timedelta(hours=2)
            return suite(*a)
        res, _ = w.run(suite=slow, ci_preflight=leg)
        self.assertEqual((res.verdict, len(waited)), ("ok", 1), res)


if __name__ == "__main__":
    unittest.main()
