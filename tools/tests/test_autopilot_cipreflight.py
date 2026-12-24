"""CI 結構變更預跑閘的判準鎖（APD §21.14 斷點⑨；REQ-AP-CI-23；OI-20261217-031）。

受測：`tools/lib/autopilot/cipreflight.py`（結構面判準、可預跑性、暫存分支推送＋等綠）、
`.github/workflows/*.yml` 的 `on.push.branches`（必須讓 `ci-preflight/**` 觸發）。
WHY：OI-016 把 macOS 彙總搬 ubuntu，本機全套與容器腿都綠，第一次真跑在 main 上紅（c6aade97、
63cb10b1）——workflow 結構變更只有 GitHub 驗得到。所有外部動作以假 git／假 ci_wait 注入，
不對真 GitHub 推送或觸發。
"""
from __future__ import annotations

import shutil
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.autopilot import cipreflight as cp  # noqa: E402

TIP = "abcdef0123456789abcdef0123456789abcdef01"
WF = ("name: demo-ci\non:\n  push:\n    branches: [main, \"ci-preflight/**\"]\n"
      "    paths: [\"tools/**\", \".github/workflows/demo-ci.yml\"]\n"
      "jobs:\n  t:\n    runs-on: ubuntu-latest\n    steps: []\n")


class _Git:
    def __init__(self, files, diff="", push_rc=0):
        self.files, self.diff, self.push_rc, self.calls = files, diff, push_rc, []

    def __call__(self, cwd, *args, timeout=600):
        self.calls.append(list(args))
        if "--name-only" in args:
            return 0, "\n".join(self.files)
        if "-U0" in args:
            return 0, self.diff
        if args[:2] == ("remote", "get-url"):
            return 0, "https://example.invalid/repo.git"
        if args[:1] == ("push",):
            return (0 if "--delete" in args else self.push_rc), ""
        return 0, ""


class _Ci:
    def __init__(self, results):
        self.results, self.calls, self.board = list(results), [], []

    def __call__(self, main, args, emit):
        if args[0].startswith("--board"):  # 讓機器／收尾：不佔等待結果
            self.board.append(list(args))
            return cp.CiResult(0, {}, None)
        self.calls.append(list(args))
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


_TREES: list[Path] = []


def tearDownModule() -> None:
    for root in _TREES:
        shutil.rmtree(root, ignore_errors=True)


def _tree(text=WF) -> Path:
    root = Path(tempfile.mkdtemp(prefix="test_cipreflight_"))
    _TREES.append(root)
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "demo-ci.yml").write_text(text, encoding="utf-8")
    return root


def _run(git, ci, root, clock=None):
    t = {"v": 0.0}
    be = cp.Backend(git=git, ci_wait=ci, sleep=lambda s: t.__setitem__("v", t["v"] + s),
                    clock=clock or (lambda: t["v"]))
    return cp.run(root, "0" * 40, TIP, main=root, backend=be, emit=lambda s: None)


class SurfaceLockTest(unittest.TestCase):
    def test_surface_table_has_required_rows(self):
        """WHY：結構面表是閘門範圍；少一列＝該類變更又回到「只有 GitHub 驗得到、本機放行」。"""
        globs = {r.glob for r in cp.SURFACE}
        for need in (".github/workflows/**", "tools/shard_census.py", "tools/lib/suite_shard.py",
                     "tools/lib/skip_profile_key.py", "tools/run_root_unittests.py"):
            self.assertIn(need, globs)
        self.assertTrue(all(r.why for r in cp.SURFACE))

    def test_runner_file_hits_only_on_profile_or_shard_hunks(self):
        """WHY：run_root_unittests 每天都改；只有剖面／分片段才是 CI 結構面（避免每次都預跑）。"""
        f = "tools/run_root_unittests.py"
        self.assertEqual(cp.surface_hits([f], lambda p: "+    x = 1\n"), [])
        self.assertEqual(cp.surface_hits([f], lambda p: "+    key = skip_census_profile()\n"), [f])
        self.assertEqual(cp.surface_hits([".github/workflows/a.yml", "README.md"],
                                         lambda p: ""), [".github/workflows/a.yml"])


class WorkflowBranchLockTest(unittest.TestCase):
    def test_every_main_push_workflow_also_triggers_on_preflight_branch(self):
        """WHY：暫存分支觸發不了的 workflow ⇒ 預跑閘只能回 error（擋 ff），等於閘門自鎖。"""
        files = [f".github/workflows/{p.name}" for p in
                 (_REPO / ".github" / "workflows").glob("*.yml")]
        files += ["tools/x.py", "AutoClaude/x.py", "AISDLC_SDD/x.py", "AgentConsole/x.py"]
        names, blind = cp.preflight_workflows(_REPO, files)
        self.assertTrue(names)
        self.assertEqual(blind, [])

    def test_main_only_branch_filter_is_reported_blind(self):
        root = _tree(WF.replace(', "ci-preflight/**"', ""))
        self.assertEqual(cp.preflight_workflows(root, ["tools/a.py"]), (["demo-ci"], ["demo-ci"]))


class RunTest(unittest.TestCase):
    def test_no_structure_change_skips_without_push(self):
        git = _Git(["tools/lib/foo.py"])
        res = _run(git, _Ci([cp.CiResult(0)]), _tree())
        self.assertEqual((res.state, res.blocks), ("skip", False))
        self.assertFalse(any(c[:1] == ["push"] for c in git.calls))

    def test_green_pushes_temp_branch_waits_and_deletes(self):
        """WHY：等受影響 workflow 綠才准 ff；暫存分支用完一定刪（finally）。"""
        git, ci = _Git([".github/workflows/demo-ci.yml"]), _Ci([cp.CiResult(0)])
        res = _run(git, ci, _tree())
        self.assertEqual((res.state, res.branch), ("green", f"ci-preflight/{TIP[:12]}"))
        pushes = [c for c in git.calls if c[:1] == ["push"]]
        self.assertIn(f"{TIP}:refs/heads/ci-preflight/{TIP[:12]}", pushes[0])
        self.assertIn("--delete", pushes[-1])
        self.assertEqual(ci.calls[0][:4], ["--commit", TIP, "--workflow", "demo-ci"])
        self.assertEqual([c[0] for c in ci.board], ["--board-yield", "--board-retire"],
                         "推送前讓出機器、刪分支後歸群並刪非綠 run")

    def test_red_blocks_with_detail(self):
        fail = cp.CiResult(1, {"verdict": "fail"}, {"workflows": [
            {"name": "demo-ci", "run_id": 9, "category": "regression",
             "jobs": [{"name": "t", "conclusion": "failure", "failed_tests": ["a.b"]}]}]})
        res = _run(_Git([".github/workflows/demo-ci.yml"]), _Ci([fail]), _tree())
        self.assertEqual((res.state, res.blocks), ("red", True))
        self.assertIn("run=9", res.detail[0])

    def test_capacity_backs_off_then_green_or_horizon_blocks(self):
        """WHY：容量紅不是程式錯，走退避再等；但逾總時限仍不得放行（capacity＝擋）。"""
        cap = cp.CiResult(1, {"verdict": "fail", "reason": "cloud_capacity_exhausted"})
        res = _run(_Git([".github/workflows/demo-ci.yml"]), _Ci([cap, cp.CiResult(0)]), _tree())
        self.assertEqual(res.state, "green")
        stuck = _run(_Git([".github/workflows/demo-ci.yml"]), _Ci([cap]), _tree(),
                     clock=iter(range(0, 10 ** 9, 3600)).__next__)
        self.assertEqual((stuck.state, stuck.blocks), ("capacity", True))

    def test_mixed_red_keeps_the_branch_until_external_runs_are_retried(self):
        """WHY：另有真紅時整體仍紅，但外部那幾支要重跑到沒有可重跑的（或總時限）才收分支。"""
        mixed = cp.CiResult(1, {"verdict": "fail", "external": "demo-ci"})
        real = cp.CiResult(1, {"verdict": "fail"})
        git, ci = _Git([".github/workflows/demo-ci.yml"]), _Ci([mixed, mixed, real])
        res = _run(git, ci, _tree())
        self.assertEqual((res.state, res.reason), ("red", "ci_preflight_red"))
        self.assertEqual([("--once" in c) for c in ci.calls], [False, True, True])
        stuck = _run(_Git([".github/workflows/demo-ci.yml"]), _Ci([mixed]), _tree(),
                     clock=iter(range(0, 10 ** 9, 3600)).__next__)
        self.assertEqual(stuck.state, "red", "到總時限仍是紅（有真紅），不得放行")

    def test_push_failure_and_unpreflightable_workflow_are_errors(self):
        res = _run(_Git([".github/workflows/demo-ci.yml"], push_rc=1), _Ci([cp.CiResult(0)]),
                   _tree())
        self.assertEqual((res.state, res.reason), ("error", "ci_preflight_push_failed"))
        blind = _run(_Git([".github/workflows/demo-ci.yml"]), _Ci([cp.CiResult(0)]),
                     _tree(WF.replace(', "ci-preflight/**"', "")))
        self.assertEqual((blind.state, blind.reason), ("error", "workflow_not_preflightable"))


if __name__ == "__main__":
    unittest.main()
