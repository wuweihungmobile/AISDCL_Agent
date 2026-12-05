"""DEF-200-702：刪目錄樹／`git worktree remove` 前必先拆連結（2026-12-06 主 `.venv` 遭穿透刪除）。

WHY：Git for Windows 的 `git worktree remove` 會穿透 worktree 內的 junction 刪掉目標；autopilot
merge 收尾對代理 worktree（`.venv` 指向主樹 `.venv` 的 junction）執行它，主 `.venv` 全滅、全部
hook 載具 fail-open。本檔三面：①真 git＋真連結＋拋棄式假 venv 的行為（目標必須活著）；②拆不掉
就不交給 git；③站點鎖——`"worktree", "remove"` 只准出現在唯一入口，新寫一處繞過即紅。
沙盒一律在 `tempfile` 自建目錄，連結目標是自建假 venv，絕不指向任何真 `.venv`。
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from lib import link_safe_remove as lsr  # noqa: E402
from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import merge as mg  # noqa: E402

_AC_COPY = _REPO / "AutoClaude" / "autoclaude" / "utils" / "link_safe.py"
#: 唯一入口與 AutoClaude 副本（獨立套件不 import 根層；呼叫前須 `detach_links(`）。
_HOMES = {"tools/lib/link_safe_remove.py": None,
          "AutoClaude/autoclaude/execution/boot_self_check.py": "detach_links("}
#: 殼腳本站點：只對自己 `git init` 的拋棄式假 repo 動手、樹內不建連結（WHY 見各檔上下文）。
_SHELL_EXEMPT = {"tools/windows_smoke_local.ps1": 3, "tools/macos_smoke_local.sh": 3}
_PY_HIT = re.compile(r"""["']worktree["']\s*,\s*["']remove["']""")
_SH_HIT = re.compile(r"worktree\s+remove")


def _link(target: Path, link: Path) -> None:
    if sys.platform == "win32":
        import _winapi  # noqa: PLC0415

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link)


def _git(cwd: Path, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


class _Sandbox(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lsr_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.venv = self.root / "fake_venv"
        (self.venv / "Lib" / "site-packages").mkdir(parents=True)
        (self.venv / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")

    def venv_alive(self) -> bool:
        return (self.venv / "pyvenv.cfg").is_file() and (self.venv / "Lib").is_dir()

    def make_worktree(self) -> tuple[Path, Path]:
        main = self.root / "main"
        main.mkdir()
        _git(main, "init", "-q", "-b", "main")
        (main / ".gitignore").write_text(".venv\n", encoding="utf-8")
        _git(main, "add", ".")
        _git(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i")
        wt = self.root / "wt"
        self.assertEqual(_git(main, "worktree", "add", "-q", "-b", "agent", str(wt)).returncode, 0)
        _link(self.venv, wt / ".venv")
        return main, wt


class RemoveWorktreeKeepsLinkTargetTest(_Sandbox):
    def test_remove_worktree_keeps_junction_target(self) -> None:
        """事故原型：worktree 內 `.venv` 連到假 venv；經唯一入口移除後目標必須完好。"""
        main, wt = self.make_worktree()
        cp = lsr.remove_worktree(wt, lambda a: _git(main, *a))
        self.assertIsNotNone(cp)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertFalse(wt.exists())
        self.assertTrue(self.venv_alive(), "連結目標被穿透刪除（DEF-200-702 回歸）")

    def test_merge_cleanup_agent_keeps_junction_target(self) -> None:
        """autopilot `_cleanup_agent` 真跑：代理 worktree 移除、分支收回、主 venv 不受波及。"""
        main, wt = self.make_worktree()
        g = cr.Git(main)
        tip = g.out("rev-parse", "agent")
        self.assertEqual(mg._cleanup_agent(g, "agent", tip, tip, None), [])
        self.assertFalse(wt.exists())
        self.assertTrue(self.venv_alive(), "_cleanup_agent 穿透刪除連結目標")

    def test_undetachable_link_never_reaches_git(self) -> None:
        """拆不掉連結＝回 None 且 git 一次都不被呼叫（寧可殘留 worktree，不賭 git 的走訪）。"""
        _main, wt = self.make_worktree()
        calls: list[list[str]] = []
        with mock.patch.object(lsr, "_unlink_one", side_effect=PermissionError("locked")):
            self.assertIsNone(lsr.remove_worktree(wt, calls.append))
        self.assertEqual(calls, [])
        self.assertTrue(self.venv_alive())


class RmtreeKeepsLinkTargetTest(_Sandbox):
    def test_rmtree_nested_and_top_level_links(self) -> None:
        tree = self.root / "tree" / "deep"
        tree.mkdir(parents=True)
        _link(self.venv, tree / ".venv")
        self.assertEqual(lsr.rmtree(self.root / "tree"), [])
        self.assertFalse((self.root / "tree").exists())
        top = self.root / "top_link"
        _link(self.venv, top)
        self.assertEqual(lsr.rmtree(top), [])
        self.assertFalse(os.path.lexists(top))
        self.assertTrue(self.venv_alive())

    def test_autoclaude_copy_has_same_verdict(self) -> None:
        """AutoClaude 副本與根層同判準：拆連結本身、目標不動。"""
        spec = importlib.util.spec_from_file_location("ac_link_safe", _AC_COPY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tree = self.root / "ac"
        tree.mkdir()
        _link(self.venv, tree / ".venv")
        self.assertTrue(mod.is_link(str(tree / ".venv")))
        self.assertEqual(mod.detach_links(str(tree)), [])
        self.assertFalse(os.path.lexists(tree / ".venv"))
        self.assertTrue(self.venv_alive())


def _tracked(*specs: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(_REPO), "-c", "core.quotepath=false", "ls-files", "-z",
                          "--", *specs], capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


class WorktreeRemoveSiteLockTest(unittest.TestCase):
    """新寫 `git worktree remove` 繞過唯一入口即紅（測試檔除外：只對自建、無連結的假 repo）。"""

    def test_python_sites_only_in_homes(self) -> None:
        bad = []
        for rel in _tracked("tools/*.py", "AutoClaude/autoclaude/*.py"):
            if rel.startswith("tools/tests/"):
                continue
            text = (_REPO / rel).read_text(encoding="utf-8", errors="replace")
            if not _PY_HIT.search(text):
                continue
            need = _HOMES.get(rel, "")
            if rel not in _HOMES or (need and need not in text):
                bad.append(rel)
        self.assertEqual(bad, [], "改走 tools/lib/link_safe_remove.remove_worktree（DEF-200-702）")

    def test_shell_sites_are_registered(self) -> None:
        seen = {}
        for rel in _tracked("tools/*.ps1", "tools/*.sh", "tools/*.psm1"):
            n = len(_SH_HIT.findall((_REPO / rel).read_text(encoding="utf-8", errors="replace")))
            if n:
                seen[rel] = n
        self.assertEqual(seen, _SHELL_EXEMPT, "殼腳本新增 worktree remove：先拆連結再登記")


if __name__ == "__main__":
    unittest.main()
