"""`tools/git-hooks/pre-push` 逐 ref 棘輪與 `post-merge` 唯讀分支的驗收（與 hook 同 commit）。

覆蓋 TCS-Autopilot-20261125：AC-G1-01c／01e、E2E-AP-G1-01（真 `git push` 對拋棄式 bare remote
觸發真 hook 片段）、AC-MG-03h③／MU-MG-17（post-merge 在覆寫生效時只體檢、不呼叫 `--fix`、rc 0）。
受測檔：`tools/git-hooks/pre-push`（取 `autopilot-ratchet` 標記區塊原文）、
`tools/git-hooks/post-merge`、
`tools/lib/autopilot/pushgate.py`。誠實劃界：不在測試裡起整支 pre-push（它會跑全套守門與單元測試）；
片段原文逐字取自真 hook，迴圈殼（`while read`、base 回退）照抄 hook 同形，兩者由本檔的同形斷言互鎖。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import pushgate as pg  # noqa: E402

_PREPUSH = (_REPO / "tools" / "git-hooks" / "pre-push").read_text(encoding="utf-8")
_POSTMERGE = _REPO / "tools" / "git-hooks" / "post-merge"
_BASH = cr.find_bash()
_GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.example",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.example",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}
LEDGER = pg.LEDGER_REL
HEAD = (
    "| ID | 日期 | 發現情境 | 現象與證據 | 嚴重度 | 分流去向 | 狀態 |\n"
    "|---|---|---|---|---|---|---|\n"
)


def _row(i: str, status: str) -> str:
    return f"| {i} | d | R99 | x | P3 | y | {status} |\n"


def _snippet() -> str:
    m = re.search(r"  # >>> autopilot-ratchet.*?  # <<< autopilot-ratchet\n", _PREPUSH, re.S)
    assert m, "pre-push 缺 autopilot-ratchet 標記區塊"
    return m.group(0)


def _posix(path: Path | str) -> str:
    return Path(path).as_posix()


class PrePushRatchetSnippetTest(unittest.TestCase):
    """真 `git push` → 真 hook 片段 → `tools/autopilot.py ratchet`（E2E-AP-G1-01、AC-G1-01c）。"""

    @classmethod
    def setUpClass(cls) -> None:
        if _BASH is None:
            raise unittest.SkipTest("TOOL-ABSENCE：找不到 Git Bash")

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="ap_hook_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.work, self.remote, holder = (
            self.root / "work",
            self.root / "remote.git",
            self.root / "holder",
        )
        holder.mkdir()
        # holder/tools ⇒ 真 tools（junction／symlink）：hook 片段的 $TOPLEVEL/tools/autopilot.py
        # 找得到入口，而 `git rev-parse --show-toplevel`（入口讀被推送 repo）仍指向 work。
        cr.link_venv(holder / "x", _REPO / "tools") if False else self._link(
            holder / "tools", _REPO / "tools"
        )
        self._git(self.root, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.work.mkdir()
        self._git(self.work, "init", "-q", "-b", "main")
        self._git(self.work, "remote", "add", "origin", str(self.remote))
        self.base = self._commit({LEDGER: HEAD + _row("DEF-1-001", "fixed")}, "base")
        self._git(self.work, "push", "-q", "origin", "main")
        hook = self.work / ".git" / "hooks" / "pre-push"
        hook.write_text(
            "#!/bin/sh\n"
            f'PY="{_posix(sys.executable)}"\nTOPLEVEL="{_posix(holder)}"\nZERO="{"0" * 40}"\n'
            "ratchet_rc=0\n"
            "while read -r local_ref local_sha remote_ref remote_sha; do\n"
            '  [ -z "${local_ref:-}" ] && continue\n'
            '  if [ "$local_sha" = "$ZERO" ]; then continue; fi\n'
            '  base="$remote_sha"\n'
            '  if [ "$remote_sha" = "$ZERO" ]; then '
            'base="$(git merge-base origin/main "$local_sha")"; fi\n'
            f"{_snippet()}"
            "done\n"
            'exit "$ratchet_rc"\n',
            encoding="utf-8",
            newline="\n",
        )
        hook.chmod(0o755)

    @staticmethod
    def _link(link: Path, target: Path) -> None:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link)

    def tearDown(self) -> None:
        tools = self.root / "holder" / "tools"
        if tools.exists() or tools.is_symlink():  # 只刪連結本身，不遞迴進真 tools
            os.unlink(tools) if tools.is_symlink() else os.rmdir(tools)

    def _git(self, cwd: Path, *a: str, check: bool = True) -> subprocess.CompletedProcess:
        env = {**os.environ, **_GIT_ENV, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        for k in ("CLAUDECODE", "AUTOSDD_UNATTENDED", "AUTOSDD_NET_RATCHET_OFF"):
            env.pop(k, None)
        p = subprocess.run(
            ["git", "-C", str(cwd), *a],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=300,
        )
        if check and p.returncode:
            raise AssertionError(f"git {a} rc={p.returncode}: {p.stderr}")
        return p

    def _commit(self, files: dict[str, str], msg: str) -> str:
        for rel, text in files.items():
            path = self.work / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self._git(self.work, "add", "-A")
        self._git(self.work, "commit", "-q", "-m", msg)
        return self._git(self.work, "rev-parse", "HEAD").stdout.strip()

    def _remote_main(self) -> str:
        return self._git(self.remote, "rev-parse", "refs/heads/main").stdout.strip()

    def test_whole_push_blocked_prefix_push_allowed(self) -> None:
        """E2E-AP-G1-01：工作樹與 HEAD 含尾端新列——整段推被擋（remote 不動）、前綴推放行。"""
        c1 = self._commit({"code.py": "x = 1\n"}, "fix body")
        self._commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "ledger tail"
        )
        whole = self._git(self.work, "push", "origin", "HEAD:refs/heads/main", check=False)
        self.assertNotEqual(whole.returncode, 0, whole.stderr)
        self.assertIn("淨額棘輪違反", whole.stderr)
        self.assertIn("refs/heads/main", whole.stderr)
        self.assertEqual(self._remote_main(), self.base, "被擋的推送不得改動 remote")
        prefix = self._git(self.work, "push", "origin", f"{c1}:refs/heads/main", check=False)
        self.assertEqual(prefix.returncode, 0, prefix.stderr)
        self.assertEqual(self._remote_main(), c1)

    def test_per_ref_export_multi_new_branch_and_delete(self) -> None:
        """AC-G1-01c／01e：stdin 多行逐 ref 判——一行淨額 0、一行 >0 ⇒ 整體阻斷且只點名 >0 那一 ref；
        新分支（remote 全零）用 merge-base 回退值；刪 ref（local 全零）跳過。"""
        good = self._commit({"code.py": "x = 1\n"}, "fix body")
        self._git(self.work, "branch", "good", good)
        bad = self._commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "positive"
        )
        self._git(self.work, "branch", "bad", bad)
        both = self._git(
            self.work, "push", "origin", "good:refs/heads/good", "bad:refs/heads/bad", check=False
        )
        self.assertNotEqual(both.returncode, 0)
        self.assertIn("refs/heads/bad", both.stderr)
        self.assertNotIn("淨額棘輪違反 refs/heads/good", both.stderr.replace("（推送範圍）", ""))
        only_good = self._git(self.work, "push", "origin", "good:refs/heads/good", check=False)
        self.assertEqual(
            only_good.returncode, 0, only_good.stderr
        )  # 新分支：merge-base 回退、淨額 0
        gone = self._git(self.work, "push", "origin", ":refs/heads/good", check=False)
        self.assertEqual(gone.returncode, 0, gone.stderr)  # 刪 ref：跳過、不判

    def test_snippet_shape_matches_the_real_hook(self) -> None:
        """同形互鎖：真 hook 迴圈有該區塊、`ratchet_rc` 初始化與早退段，入口路徑不寫字面。"""
        self.assertIn("ratchet_rc=0", _PREPUSH)
        self.assertIn('if [ "$ratchet_rc" -ne 0 ]; then', _PREPUSH)
        self.assertIn("</dev/null", _snippet())
        self.assertNotIn(
            "tools/autopilot.py",
            "\n".join(ln for ln in _PREPUSH.splitlines() if not ln.lstrip().startswith("#")),
        )


class PostMergeReadOnlyOverrideTest(unittest.TestCase):
    """AC-MG-03h③／MU-MG-17：覆寫生效（變數有設＋`.git/autopilot-clone` 標記）時 post-merge 只體檢、
    不呼叫 `--fix`、一律 exit 0 並印含「唯讀」的訊息；標記缺席時照舊呼叫 `--fix`。"""

    def setUp(self) -> None:
        if _BASH is None:
            raise unittest.SkipTest("TOOL-ABSENCE：找不到 Git Bash")
        self.root = Path(tempfile.mkdtemp(prefix="ap_pm_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        r = self.root
        subprocess.run(
            ["git", "-C", str(r), "init", "-q"], check=True, env={**os.environ, **_GIT_ENV}
        )
        (r / "tools" / "git-hooks").mkdir(parents=True)
        (r / "tools" / "lib").mkdir(parents=True)
        shutil.copy2(_POSTMERGE, r / "tools" / "git-hooks" / "post-merge")
        (r / "tools" / "lib" / "windowsapps_guard.sh").write_text(
            f'pick_repo_python() {{ echo "{_posix(sys.executable)}"; }}\n',
            encoding="utf-8",
            newline="\n",
        )
        self.fixlog = r / "fix.log"
        (r / "tools" / "lib" / "quota_policy.py").write_text(
            "import sys\n"
            "if '--fix' in sys.argv:\n"
            f"    open({str(self.fixlog)!r}, 'a').write('fix\\n')\n    sys.exit(0)\n"
            "print('  [redundant] .env:1 X=1：與下一層相同')\nsys.exit(1)\n",
            encoding="utf-8",
        )

    def _run(self, *, marker: bool) -> subprocess.CompletedProcess:
        if marker:
            (self.root / ".git" / "autopilot-clone").write_text("1", encoding="utf-8")
        env = {
            **os.environ,
            "AUTOSDD_LOCAL_ENV_FILE": _posix(self.root / "main.env"),
            "PYTHONUTF8": "1",
        }
        for k in ("AUTOSDD_UNATTENDED", "AUTOCLAUDE_SKIP_HOOKS"):
            env.pop(k, None)
        return subprocess.run(
            [_BASH, _posix(self.root / "tools" / "git-hooks" / "post-merge")],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_override_active_never_calls_fix(self) -> None:
        proc = self._run(marker=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("唯讀", proc.stderr)
        self.assertFalse(self.fixlog.exists(), "覆寫生效時不得呼叫 --fix（MU-MG-17）")

    def test_without_marker_fix_still_runs(self) -> None:
        proc = self._run(marker=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.fixlog.exists(), "標記缺席＝一般機器：照舊自動修復")


if __name__ == "__main__":
    unittest.main()
