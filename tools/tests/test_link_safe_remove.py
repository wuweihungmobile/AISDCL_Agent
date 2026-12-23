"""DEF-200-702：刪目錄樹／`git worktree remove` 前必先拆連結（2026-12-06 主 `.venv` 遭穿透刪除）。

WHY：Git for Windows 的 `git worktree remove` 會穿透 worktree 內的 junction 刪掉目標；autopilot
merge 收尾對代理 worktree（`.venv` 指向主樹 `.venv` 的 junction）執行它，主 `.venv` 全滅、全部
hook 載具 fail-open。本檔三面：①真 git＋真連結＋拋棄式假 venv 的行為（目標必須活著）；②拆不掉
就不交給 git；③站點鎖——`"worktree", "remove"` 只准出現在唯一入口，新寫一處繞過即紅。
沙盒一律在 `tempfile` 自建目錄，連結目標是自建假 venv，絕不指向任何真 `.venv`。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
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


_HOOK = _REPO / ".claude" / "hooks" / "block_destructive_git.py"
_WIN = sys.platform == "win32"  # 連結穿透只在 Windows 的 git 發生；他平台 hook 不判（放行）


def _run_hook(command: str) -> subprocess.CompletedProcess:
    """以真 hook 子行程餵 PowerShell 的 PreToolUse payload（同 production 的 spawn 形態）。"""
    env = {k: v for k, v in os.environ.items()
           if k not in ("AUTOSDD_GIT_GUARD_OFF", "AUTOSDD_UNATTENDED")}
    env["CLAUDE_PROJECT_DIR"] = str(_REPO)
    payload = {"tool_name": "PowerShell", "tool_input": {"command": command}}
    return subprocess.run([sys.executable, str(_HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env, cwd=str(_REPO), timeout=60, check=False)


class FirstLinkTest(_Sandbox):
    """`first_link` 是守衛的判準來源：唯讀、與 `detach_links` 同走訪、不進連結目標。"""

    def test_finds_nested_link_and_never_enters_it(self) -> None:
        tree = self.root / "t" / "a"
        tree.mkdir(parents=True)
        (self.venv / "inner").mkdir()
        _link(self.venv, tree / ".venv")
        self.assertEqual(Path(lsr.first_link(self.root / "t")), tree / ".venv")
        self.assertTrue(self.venv_alive(), "唯讀判準不得動到連結或目標")
        self.assertTrue(os.path.lexists(tree / ".venv"))

    def test_none_without_link_or_missing_root(self) -> None:
        (self.root / "plain" / "d").mkdir(parents=True)
        self.assertIsNone(lsr.first_link(self.root / "plain"))
        self.assertIsNone(lsr.first_link(self.root / "absent"))


class WorktreeRemoveGuardE2ETest(_Sandbox):
    """DEF-200-702：真 git worktree＋真 junction＋真 hook 子行程；連結目標是拋棄式假 venv。"""

    def test_blocks_remove_with_junction_with_or_without_force(self) -> None:
        main, wt = self.make_worktree()
        for cmd in (f'git worktree remove "{wt}"', f'git -C "{main}" worktree remove -f "{wt}"',
                    f'git worktree remove --force "{wt}"'):
            cp = _run_hook(cmd)
            # Windows：連結穿透守衛一律 2（含 force）。他平台：沙盒樹在專案外（foreign tree），
            # R84 的 `--force` 阻擋對它放寬、連結守衛不判 ⇒ 全部放行 0（force 對專案內樹照擋，另由
            # test_block_destructive_git_r83 覆蓋）
            self.assertEqual(cp.returncode, 2 if _WIN else 0, cmd + cp.stderr)
            self.assertEqual("DEF-200-702" in cp.stderr, _WIN, cp.stderr)
        self.assertTrue(wt.exists() and self.venv_alive(), "擋下後樹與連結目標都不得被動")

    def test_allows_after_detach_and_for_other_verbs(self) -> None:
        main, wt = self.make_worktree()
        self.assertEqual(_run_hook(f'git -C "{main}" worktree list').returncode, 0)
        self.assertEqual(lsr.detach_links(wt), [])
        self.assertEqual(_run_hook(f'git worktree remove "{wt}"').returncode, 0)

    def test_exemption_and_missing_path_pass(self) -> None:
        _main, wt = self.make_worktree()
        ok = _run_hook(f'git worktree remove "{wt}"  # git-guard-ok: 測試豁免')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        gone = self.root / "never_created"
        self.assertEqual(_run_hook(f'git worktree remove "{gone}"').returncode, 0)

    def test_real_remove_via_entry_point_after_block(self) -> None:
        """被擋後依指示走唯一入口，樹收乾淨且假 venv 完好。"""
        main, wt = self.make_worktree()
        self.assertEqual(_run_hook(f'git worktree remove "{wt}"').returncode, 2 if _WIN else 0)
        cp = lsr.remove_worktree(wt, lambda a: _git(main, *a))
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertFalse(wt.exists())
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
