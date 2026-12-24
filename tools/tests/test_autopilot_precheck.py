"""合入前快檢 `autopilot check` 與紅燈歸屬的驗收（OI-20261209-006；S1 架構報告 D1、D2）。

受測：`tools/lib/autopilot/precheck.py`、`merge.py` 的 4.7／5 步、`tools/git-hooks/pre-push` 的
`--fast-layer-only`。全部真 git 拋棄式 repo＋真子行程（`python -m unittest`、Git Bash hook）；只有
合成樹的快層 hook 與掃描模組是替身。
WHY：掃描型的鎖幾分鐘能抓到的紅，原本排在基線與全套之後，一輪白付 30 分以上。
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from test_autopilot_merge import FakeSuite, World, _git, _write  # noqa: E402

from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import merge as mg  # noqa: E402
from lib.autopilot import outcome, precheck  # noqa: E402

#: 掃描型鎖的替身（名字取 SCAN_MODULES 內的真名）：掃整棵樹的過長行。
SCAN = "test_subprocess_encoding_hygiene"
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


def _module(red_if: str) -> str:
    """工作樹有 `red_if` 檔就紅的模組。"""
    return f"""import pathlib, unittest


class C(unittest.TestCase):
    def test_x(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        self.assertFalse((root / "{red_if}").exists())
"""


def _world(tc: unittest.TestCase, files: dict[str, str] | None = None) -> World:
    if cr.find_bash() is None:
        raise unittest.SkipTest("TOOL-ABSENCE：缺 Git Bash")
    w = World(tc)
    w.commit(w.main, {"tools/git-hooks/pre-push": _HOOK, f"tools/tests/{SCAN}.py": _SCAN_SRC,
                      **(files or {})}, "checks")
    return w


def _merge(w: World, suite: FakeSuite | None = None):
    return w.run(suite=suite, precheck_fn=functools.partial(precheck.check, workers=2),
                 base_env=dict(os.environ))


class PrecheckMergeE2ETest(unittest.TestCase):
    def test_long_line_is_red_at_precheck_and_no_suite_runs(self) -> None:
        w = _world(self)
        w.commit(w.agent(), {"tools/lib/long.py": _LONG}, "plant a long line")
        head = w.head()
        res, suite = _merge(w)
        self.assertEqual(res.verdict, "red", res)
        self.assertIn("legs=precheck", res.line)
        self.assertIn(f"failed={SCAN}", res.line)
        self.assertEqual(suite.calls, [], "任何全套都不得跑")
        self.assertEqual(list((w.home / "autopilot").glob("suite-*.log")), [])
        self.assertEqual(w.head(), head)
        lines = [r["line"] for r in outcome.read_trace(w.home) if r.get("step") == "precheck"]
        self.assertTrue(lines and lines[0].startswith(f"PRECHECK_VERDICT=red failed={SCAN} sec="))

    def test_main_already_red_at_precheck_is_carrier_divergence(self) -> None:
        w = _world(self, {"tools/lib/long.py": _LONG})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, suite = _merge(w)
        self.assertEqual(res.verdict, "carrier_divergence", res)
        self.assertIn("legs=precheck", res.line)
        self.assertEqual(suite.calls, [])

    def test_all_reds_listed_at_once(self) -> None:
        """快層紅＋兩支模組紅一次列齊，不在第一個紅停。"""
        w = _world(self)
        w.commit(w.agent(), {"FASTRED": "1\n", "tools/lib/long.py": _LONG,
                             "tools/tests/test_new_one.py": _module("FASTRED")}, "three reds")
        res, _ = _merge(w)
        self.assertEqual(res.verdict, "red", res)
        self.assertIn(f"failed=fast:tools/check_ntfs_paths.py,test_new_one,{SCAN}", res.line)

    def test_full_suite_red_reruns_on_main_for_real_and_names_the_miss(self) -> None:
        """D2 端到端（真重跑）：main 本來就紅 ⇒ 不算代理的；快檢沒跑到的模組印 precheck_miss。"""
        w = _world(self, {"tools/tests/test_zzz.py": _module("a.txt")})
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")

        def suite(clone, env, stdin, log):
            _write(Path(clone), "tools/.last_failure_c_T.log",
                   "===== FAIL: test_zzz.C.test_x =====\n")
            return mg.SuiteResult(1, ["❌ root-infra：tools/tests unittest 失敗"], "tail")

        res, _ = _merge(w, suite)
        self.assertEqual(res.verdict, "carrier_divergence", res)
        self.assertIn("precheck_miss=test_zzz", res.line)

    def test_module_that_is_new_on_the_branch_is_the_agents_red(self) -> None:
        w = _world(self)
        w.commit(w.agent(), {"tools/tests/test_added.py": "x = 1\n"}, "new module")

        def suite(clone, env, stdin, log):
            _write(Path(clone), "tools/.last_failure_c_T.log",
                   "===== FAIL: test_added.C.test_x =====\n")
            return mg.SuiteResult(1, ["❌ x"], "tail")

        res, _ = w.run(suite=suite, rerun=lambda *a: self.fail("主樹沒有這支，不得重跑"))
        self.assertEqual(res.verdict, "red", res)


class CheckWorktreeE2ETest(unittest.TestCase):
    """`autopilot check` 在開發者 worktree 直接跑：驗的是含未提交修改的現況，且不留 clone。"""

    def _run(self, w: World, wt: Path, **kw):
        tmp = Path(tempfile.mkdtemp(prefix="ap_chk_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.object(precheck.temp_roots, "configured_tmp_root",
                                        return_value=str(tmp)):
            res = precheck.check_worktree(wt, home=w.home, workers=2, emit=lambda _s: None,
                                          **{"repin_fn": lambda c, e: [], **kw})
        return res, sorted(p.name for p in tmp.iterdir())

    def test_uncommitted_and_untracked_changes_are_checked(self) -> None:
        w = _world(self, {".gitignore": ".env\n.venv/\n"})
        (w.main / ".venv").mkdir()
        wt = w.agent()
        ok, left = self._run(w, wt)
        self.assertEqual((ok.red_names(), left), ([], []), ok.detail())
        self.assertTrue(ok.line().startswith("PRECHECK_VERDICT=ok failed=none sec="), ok.line())
        _write(wt, "tools/lib/untracked_long.py", _LONG)
        red, left = self._run(w, wt)
        self.assertEqual((red.red_names(), left), ([SCAN], []), red.detail())
        self.assertEqual(_git(wt, "status", "--porcelain").split()[0], "??", "工作樹不被寫")

    def test_repin_refusal_is_red_like_merge(self) -> None:
        w = _world(self, {".gitignore": ".env\n.venv/\n"})
        (w.main / ".venv").mkdir()
        res, _ = self._run(w, w.agent(), repin_fn=lambda c, e: ["護欄層淨額 +1"])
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


class ScanListTest(unittest.TestCase):
    def test_every_listed_item_exists_so_a_rename_cannot_drop_it_silently(self) -> None:
        missing = [m for m in precheck.SCAN_MODULES
                   if not (_REPO / "tools" / "tests" / f"{m}.py").is_file()]
        self.assertEqual(missing, [])

    def test_affected_tests_are_not_capped(self) -> None:
        files = [f"tools/tests/{p.name}" for p in (_REPO / "tools" / "tests").glob("test_*.py")]
        self.assertGreater(len(precheck.plan(_REPO, files)), 100)


if __name__ == "__main__":
    unittest.main()
