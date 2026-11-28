"""推送範圍棘輪、推送閘、逃生口族（TCS-Autopilot-20261125 §2.3 `CR::`／`PS::`；REQ-AP-G1-01～04）。

真 git 於拋棄式 repo；`sessionctl quota`／pre-push／`git push` 以縫注入（AC-G1-02c 明文）。
受測模組：`tools/lib/ledger_closing_guards.py`、`tools/lib/human_escape.py`、
`tools/lib/autopilot/pushgate.py`。
意圖（Rule 9）：前綴推送放行與「比 `<local_sha>` 不比工作樹／HEAD」是同一件事，MU-G1-1 還原即紅。
"""

from __future__ import annotations

import ast
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
import check_defect_log_crossref as m  # noqa: E402
from lib import human_escape as he  # noqa: E402
from lib import ledger_closing_guards as lcg  # noqa: E402
from lib.autopilot import pushgate as pg  # noqa: E402

LEDGER = pg.LEDGER_REL
_GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.example",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.example",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}
HEAD = (
    "| ID | 日期 | 發現情境 | 現象與證據 | 嚴重度 | 分流去向 | 狀態 |\n"
    "|---|---|---|---|---|---|---|\n"
)


def _row(i: str, status: str) -> str:
    return f"| {i} | d | R99 | x | P3 | y | {status} |\n"


def _human_env(case: unittest.TestCase, **extra: str) -> None:
    patcher = mock.patch.dict(os.environ, extra)
    patcher.start()
    case.addCleanup(patcher.stop)
    for k in (
        "CLAUDECODE",
        "AUTOSDD_UNATTENDED",
        he.NET_RATCHET_OFF,
        he.SNAPSHOT_GATE_OFF,
        lcg.PHASE_ENV,
        lcg.LOCAL_ENV,
        lcg.BASE_ENV,
        lcg.REF_ENV,
    ):
        if k not in extra:
            os.environ.pop(k, None)


class Repo:
    def __init__(self, tc: unittest.TestCase):
        self.root = Path(tempfile.mkdtemp(prefix="ap_push_"))
        tc.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.commit({LEDGER: HEAD + _row("DEF-1-001", "fixed")}, "base")

    def git(self, *a: str) -> str:
        p = subprocess.run(
            ["git", "-C", str(self.root), *a],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, **_GIT_ENV},
        )
        if p.returncode:
            raise AssertionError(f"git {a}: {p.stderr}")
        return p.stdout.strip()

    def commit(self, files: dict[str, str], msg: str) -> str:
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def problems(self, local: str, base: str) -> list[str]:
        return pg.net_problems(self.root, local, base, "refs/heads/main")


class PushRangeRatchetTest(unittest.TestCase):
    """`ledger_closing_guards.net_new_vs_closed_problems` 的推送範圍判準（APD §4.1）。"""

    def setUp(self) -> None:
        _human_env(self)

    def test_push_phase_uses_local_sha(self) -> None:
        """AC-G1-01a：`local_sha` 比 base 多 1 筆未結 ⇒ 阻斷（MU-G1-1）。"""
        r = Repo(self)
        base = r.git("rev-parse", "HEAD")
        c1 = r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "new open"
        )
        got = r.problems(c1, base)
        self.assertEqual(len(got), 1, got)
        self.assertIn("DEF-1-002", got[0])
        self.assertIn("推送範圍", got[0])

    def test_commit_phase_voices_only(self) -> None:
        """AC-G1-01b：未設 PHASE（提交期）淨額 > 0 ⇒ 出聲、問題清單為空（MU-G1-2）。"""
        r = Repo(self)
        curr = {"DEF-1-001": "fixed", "DEF-1-002": "open"}
        buf = io.StringIO()
        with redirect_stderr(buf):
            got = lcg.net_new_vs_closed_problems(
                r.root,
                r.root / LEDGER,
                curr,
                m._table_layout,
                m._row_cells,
                m._classify,
                m._ROW_RE,
                m._ID_RE,
            )
        self.assertEqual(got, [])
        self.assertIn("淨額棘輪違反", buf.getvalue())
        self.assertIn("只出聲", buf.getvalue())

    def test_prefix_push_allowed_despite_worktree_tail(self) -> None:
        """AC-G1-01d（F-05）：工作樹與 HEAD 含尾端新未結列，local＝尾端父提交 ⇒ 淨額 0 放行。"""
        r = Repo(self)
        base = r.git("rev-parse", "HEAD")
        c1 = r.commit({"code.py": "x = 1\n"}, "fix body")
        c2 = r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "ledger tail"
        )
        self.assertEqual(r.problems(c1, base), [], "前綴推送必須放行")
        self.assertNotEqual(r.problems(c2, base), [], "整段推送必須擋（工作樹與 HEAD 都含尾端）")

    def test_multi_ref_stdin(self) -> None:
        """AC-G1-01e：兩行 stdin（淨額 0／>0 各一）⇒ 逐 ref 判，阻斷並列出 >0 的 ref（MU-G1-4）。"""
        r = Repo(self)
        base = r.git("rev-parse", "HEAD")
        c1 = r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "positive"
        )
        ok = pg.net_problems(r.root, base, base, "refs/heads/a")
        bad = pg.net_problems(r.root, c1, base, "refs/heads/b")
        self.assertEqual(ok, [])
        self.assertIn("refs/heads/b", bad[0])

    def test_off_ignored_under_claudecode(self) -> None:
        """AC-G1-03a：`CLAUDECODE`／`AUTOSDD_UNATTENDED`＋OFF ⇒ 照常判並出聲；皆無＋OFF ⇒ 放行。"""
        r = Repo(self)
        base = r.git("rev-parse", "HEAD")
        c1 = r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "positive"
        )
        for who in ("CLAUDECODE", "AUTOSDD_UNATTENDED"):
            with mock.patch.dict(os.environ, {he.NET_RATCHET_OFF: "1", who: "1"}):
                buf = io.StringIO()
                with redirect_stderr(buf):
                    got = r.problems(c1, base)
                self.assertNotEqual(got, [], who)
                self.assertIn(he.IGNORED_MESSAGE, buf.getvalue())
        with mock.patch.dict(os.environ, {he.NET_RATCHET_OFF: "1"}):
            self.assertEqual(r.problems(c1, base), [], "人的終端機：照舊放行")

    def test_new_branch_and_delete_ref_semantics(self) -> None:
        """AC-G1-01c 判準側：local 全零（刪 ref）⇒ 跳過不判；BASE 讀不到 ⇒ fail-open 出聲。"""
        r = Repo(self)
        env = {lcg.LOCAL_ENV: pg.ZERO, lcg.BASE_ENV: "x", lcg.PHASE_ENV: "push"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(pg.ratchet_cli([], r.root), 0)
        buf = io.StringIO()
        with redirect_stderr(buf):
            self.assertEqual(r.problems("HEAD", "deadbeef" * 5), [])
        self.assertIn("fail-open", buf.getvalue())


class HumanEscapeTest(unittest.TestCase):
    """`tools/lib/human_escape.py`：逃生口族單一述詞（AC-G1-04a～c）。"""

    def test_honored_three_states(self) -> None:
        for name in he.HUMAN_ONLY_ESCAPES:
            self.assertEqual(he.honored(name, {name: "1"}), (True, ""))
            for who in ("CLAUDECODE", "AUTOSDD_UNATTENDED"):
                ok, why = he.honored(name, {name: "1", who: ""})
                self.assertEqual((ok, why), (False, he.IGNORED_MESSAGE), (name, who))
            self.assertEqual(he.honored(name, {}), (False, ""))
            self.assertEqual(he.honored(name, {"CLAUDECODE": "1"}), (False, ""), "未設＝不出聲")
        self.assertIn("AUTOSDD_SNAPSHOT_GATE_OFF", he.HUMAN_ONLY_ESCAPES)

    def test_family_reads_only_via_predicate(self) -> None:
        """AC-G1-04b（MU-G1-6）：族成員名稱字串常數只准出現在 `human_escape.py`（其餘經它判斷）。"""
        names, hits = set(he.HUMAN_ONLY_ESCAPES), []
        for root in (_REPO / "tools", _REPO / ".claude" / "hooks"):
            for path in root.rglob("*.py"):
                if "tests" in path.relative_to(_REPO).parts or path.name == "human_escape.py":
                    continue
                if "realverify" in path.parts or "probe" in path.parts:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
                hits += [
                    f"{path.relative_to(_REPO)}:{n.lineno}"
                    for n in ast.walk(tree)
                    if isinstance(n, ast.Constant) and n.value in names
                ]
        self.assertEqual(hits, [], "族成員名稱的環境讀取只准在 human_escape.py")

    def test_family_only_grows(self) -> None:
        """AC-G1-04c：`HUMAN_ONLY_ESCAPES` ⊇ {NET_RATCHET_OFF, SNAPSHOT_GATE_OFF}（只增不減）。"""
        self.assertTrue(
            {"AUTOSDD_NET_RATCHET_OFF", "AUTOSDD_SNAPSHOT_GATE_OFF"} <= set(he.HUMAN_ONLY_ESCAPES)
        )


def _push_world(tc: unittest.TestCase) -> tuple[Repo, str]:
    r = Repo(tc)
    r.git("update-ref", "refs/remotes/origin/main", "HEAD")
    return r, r.git("rev-parse", "HEAD")


class PushGateTest(unittest.TestCase):
    """`pushgate.push`：前綴推送、判決閘、prefix 計算（AC-G1-02a～d）。"""

    def setUp(self) -> None:
        _human_env(self)

    def _push(self, r: Repo, *, action: str = "CONTINUE", **kw):
        pushed: list[str] = []
        home = r.root / "home"
        v = pg.push(
            main=r.root,
            home=home,
            quota_fn=lambda root: action,
            prepush_fn=lambda root, tgt, base: (0, []),
            push_fn=lambda root, sha: (pushed.append(sha), 0)[1],
            **kw,
        )
        return v, pushed, home

    def test_prefix_push_on_net_positive(self) -> None:
        """AC-G1-02a：尾端提交含新未結列 ⇒ net_positive＋prefix＝尾端父提交、產任務書、先推前綴。"""
        r, _ = _push_world(self)
        c1 = r.commit({"code.py": "x = 1\n"}, "fix body")
        r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "ledger tail"
        )
        (verdict, line), pushed, home = self._push(r)
        self.assertEqual(verdict, "net_positive", line)
        self.assertIn(f"prefix={c1}", line)
        self.assertEqual(pushed, [c1])
        self.assertTrue(list((home / "autopilot").glob("fix-*.md")))

    def test_full_push_after_fix(self) -> None:
        """AC-G1-02b：修復提交把列轉 fixed ⇒ 淨額 0 ⇒ 整段可推。"""
        r, _ = _push_world(self)
        r.commit({LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open")}, "tail")
        head = r.commit(
            {LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "fixed")}, "fixed"
        )
        (verdict, _line), pushed, _ = self._push(r)
        self.assertEqual((verdict, pushed), ("ok", [head]))

    def test_push_failed_carries_the_output_tail(self) -> None:
        """DEF-200-670／D-4：push 失敗必須帶 git／pre-push 輸出尾段（結局行帶 brief、尾段 emit、
        任務書含尾段），不能只剩 rc。MU-PS-1：還原成只回 rc ⇒ 本測必紅。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        seen: list[str] = []
        (verdict, line), home = pg.push(
            main=r.root,
            home=r.root / "home",
            quota_fn=lambda root: "CONTINUE",
            prepush_fn=lambda root, tgt, base: (0, []),
            push_fn=lambda root, sha: (1, "pre-push: 紅腿 A\nremote: rejected"),
            emit=seen.append,
        ), r.root / "home"
        self.assertEqual(verdict, "push_failed")
        self.assertIn("rc=1", line)
        self.assertEqual(seen, ["pre-push: 紅腿 A", "remote: rejected"])
        brief = next((home / "autopilot").glob("fix-*.md")).read_text(encoding="utf-8")
        self.assertIn("rejected", brief)

    def test_real_git_push_failure_returns_hook_output(self) -> None:
        """E2E：真 git push、真 bare remote、真 pre-push 失敗 ⇒ 回非 0 與 hook 輸出。"""
        r, _ = _push_world(self)
        bare = r.root.parent / (r.root.name + "-remote.git")
        self.addCleanup(shutil.rmtree, bare, True)
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        r.git("remote", "add", "origin", str(bare))
        hook = r.root / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho 'HOOK-RED-LEG-XYZ' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        sha = r.commit({"code.py": "x = 2\n"}, "work")
        rc, tail = pg._git_push(r.root, sha)
        self.assertNotEqual(rc, 0)
        self.assertIn("HOOK-RED-LEG-XYZ", tail)

    def test_no_push_unless_continue(self) -> None:
        """AC-G1-02c：判決非 CONTINUE ⇒ 不推。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        (verdict, line), pushed, _ = self._push(r, action="PARK")
        self.assertEqual((verdict, pushed), ("not_continue", []))
        self.assertIn("action=PARK", line)

    def test_prefix_none_when_tail_not_ledger(self) -> None:
        """AC-G1-02d（MU-G1-5）：尾端提交不是純帳本提交 ⇒ prefix=none、不推任何一點。"""
        r, _ = _push_world(self)
        r.commit(
            {"first.py": "y = 0\n"}, "earlier work"
        )  # 父提交≠base，才分得出「驗尾端」與「一律取父」
        r.commit(
            {
                "code.py": "x = 1\n",
                LEDGER: HEAD + _row("DEF-1-001", "fixed") + _row("DEF-1-002", "open"),
            },
            "mix",
        )
        (verdict, line), pushed, home = self._push(r)
        self.assertEqual((verdict, pushed), ("net_positive", []))
        self.assertIn("prefix=none", line)
        self.assertTrue(list((home / "autopilot").glob("fix-*.md")))


if __name__ == "__main__":
    unittest.main()
