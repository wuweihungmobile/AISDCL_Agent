"""推送範圍棘輪、推送閘、逃生口族（TCS-Autopilot-20261125 §2.3 `CR::`／`PS::`；REQ-AP-G1-01～04）。

真 git 於拋棄式 repo；`sessionctl quota`／pre-push／`git push` 以縫注入（AC-G1-02c 明文）。
受測模組：`tools/lib/ledger_closing_guards.py`、`tools/lib/human_escape.py`、
`tools/lib/autopilot/pushgate.py`。
意圖（Rule 9）：前綴推送放行與「比 `<local_sha>` 不比工作樹／HEAD」是同一件事，MU-G1-1 還原即紅。
"""

from __future__ import annotations

import ast
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import drop_tree, tempfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
import check_defect_log_crossref as m  # noqa: E402
from lib import human_escape as he  # noqa: E402
from lib import ledger_closing_guards as lcg  # noqa: E402
from lib.autopilot import cifail  # noqa: E402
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
        tc.addCleanup(drop_tree, self.root)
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
            **{"gate_fn": lambda *_a: 0, **kw},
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
        """DEF-200-674：push 失敗必須帶 git／pre-push 輸出尾段（結局行帶 brief、尾段 emit、
        任務書含尾段），不能只剩 rc。MU-PS-1：還原成只回 rc ⇒ 本測必紅。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        seen: list[str] = []
        (verdict, line), home = pg.push(
            main=r.root,
            gate_fn=lambda *_a: 0,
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
        self.addCleanup(drop_tree, bare)
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        r.git("remote", "add", "origin", str(bare))
        hook = r.root / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho 'HOOK-RED-LEG-XYZ' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        sha = r.commit({"code.py": "x = 2\n"}, "work")
        rc, tail = pg._git_push(r.root, sha)
        self.assertNotEqual(rc, 0)
        self.assertIn("HOOK-RED-LEG-XYZ", tail)

    def test_a_push_stops_only_when_a_red_ci_could_not_be_fixed_in_time(self) -> None:
        """AC-G1-02c：離重置還久（PARK／HALT_WEEKLY）或判不出 ⇒ 不推；不派新、等重置 ⇒ 照推。"""
        for action, goes in (("PARK", False), ("HALT_WEEKLY", False), ("UNKNOWN", False),
                             ("NODISPATCH", True), ("WAIT_RESET", True)):
            with self.subTest(action):
                r, _ = _push_world(self)
                r.commit({"code.py": "x = 1\n"}, "work")
                (verdict, line), pushed, _ = self._push(r, action=action)
                self.assertEqual((verdict == "not_continue", bool(pushed)), (not goes, goes), line)
                if not goes:
                    self.assertIn(f"action={action}", line)

    def test_push_refuses_on_blocked_and_unknown(self) -> None:
        """AC-CI-54b：守衛 rc 1（沒理由）、rc 3（判不出）都不推；只守 main。"""
        for gate_rc, want in ((1, []), (3, []), (0, 1)):
            r, _ = _push_world(self)
            r.commit({"code.py": "x = 1\n"}, "work")
            asked: list[str] = []
            (verdict, line), pushed, _ = self._push(
                r, gate_fn=lambda _r, tip, _e, rc=gate_rc, seen=asked: (seen.append(tip), rc)[1])
            self.assertEqual(asked, [r.git("rev-parse", "HEAD")])
            if want == []:
                self.assertEqual((verdict, pushed), ("red", []))
                self.assertIn(f"legs=ci_red_gate gate_rc={gate_rc}", line)
            else:
                self.assertEqual((verdict, len(pushed)), ("ok", 1))
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        (verdict, _line), pushed, _ = self._push(r, remote_ref="ci-preflight/x",
                                                 gate_fn=lambda *_a: self.fail("非 main 不判"))
        self.assertEqual((verdict, len(pushed)), ("ok", 1))

    def test_a_preflight_only_buys_a_second_look(self) -> None:
        """AC-CI-54g：推送端補跑預跑後要再問守衛；預跑沒綠、或綠了守衛仍擋，都不推。"""
        from lib.autopilot import cipreflight, redgate

        for state, answers, want, asked in (("green", [1, 0], "ok", 2), ("green", [1, 1], "red", 2),
                                            ("green", [1, 3], "red", 2), ("red", [1, 0], "red", 1),
                                            ("green", [3, 0], "red", 1)):
            r, _ = _push_world(self)
            r.commit({"code.py": "x = 1\n"}, "work")
            left, ran = list(answers), []

            def preflight(*a, _s=state, _ran=ran, **kw):
                _ran.append(kw["must"])
                return cipreflight.PreflightResult(_s)
            with mock.patch.object(redgate, "push_fix_targets", return_value=("a.yml",)):
                (verdict, line), pushed, _ = self._push(
                    r, gate_fn=lambda *_a, _l=left: _l.pop(0), preflight_fn=preflight)
            self.assertEqual((verdict, bool(pushed)), (want, want == "ok"), (state, answers, line))
            self.assertEqual(len(answers) - len(left), asked, (state, answers))
            self.assertEqual(ran, [("a.yml",)] if answers[0] == 1 else [], "判不出不是修紅能解的")

    def test_the_board_is_refreshed_before_the_push_gate_is_asked(self) -> None:
        """推 main 前先補看板再問守衛；非 main、乾跑不補；注入假守衛時不起真的補看板。"""
        from lib.autopilot import redgate

        for kw, want in (({}, ["refresh", "gate"]), ({"remote_ref": "ci-e2e/x"}, []),
                         ({"dry_run": True}, ["gate"])):
            r, _ = _push_world(self)
            r.commit({"code.py": "x = 1\n"}, "work")
            order: list[str] = []
            self._push(r, gate_fn=lambda *_a, _o=order: _o.append("gate") or 0,
                       refresh_fn=lambda *_a, _o=order: _o.append("refresh"), **kw)
            self.assertEqual(order, want, kw)
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        with mock.patch.object(redgate, "refresh_board") as real:
            self._push(r, gate_fn=lambda *_a: 0)
        real.assert_not_called()

    def test_the_default_push_gate_is_the_real_one(self) -> None:
        """不給縫時真的起 `ci_wait --red-gate push`；問不到 GitHub 就不推。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        said: list[str] = []
        with mock.patch.dict(os.environ, {"GH_REPO": "autosdd-no-such-owner/none", "GH_TOKEN": "x",
                                          "GH_HOST": "invalid.example"}):
            (verdict, line), pushed, _ = self._push(r, gate_fn=None, emit=said.append)
        self.assertEqual((verdict, pushed), ("red", []))
        self.assertIn("gate_rc=3", line)
        self.assertTrue(any(s.startswith("CI_RED_GATE=unknown at=push") for s in said), said)

    def test_a_gate_that_cannot_start_or_answers_nonsense_is_unknown(self) -> None:
        from lib.autopilot import redgate

        for effect, want in ((OSError("x"), 3), (subprocess.TimeoutExpired("x", 1), 3),
                             ([mock.Mock(stdout="", stderr="", returncode=2)], 3),
                             ([mock.Mock(stdout="", stderr="", returncode=1)], 1),
                             ([mock.Mock(stdout="", stderr="", returncode=0)], 0)):
            with mock.patch.object(redgate.subprocess, "run", side_effect=effect):
                self.assertEqual(redgate.ask("push", Path("."), "t", lambda _s: None), want)

    def test_the_merge_opening_says_the_warnings_right_away(self) -> None:
        """合入開頭放行時，守衛的提醒要當場印；擋下時整段交給呼叫端，不重複印。"""
        from lib.autopilot import redgate

        warn = "📣 run 7 會在合入期間過寬限"
        for rc, want in ((0, ([], {"must": ("a.yml",)})),
                         (1, (["CI_FIX_WORKFLOWS=a.yml", warn, "CI_RED_GATE=x"], {}))):
            def ask(_at, _root, _tip, emit, _rc=rc, **_kw):
                for line in ("CI_FIX_WORKFLOWS=a.yml", warn, "CI_RED_GATE=x"):
                    emit(line)
                return _rc
            shown: list[str] = []
            with mock.patch.object(redgate, "ask", ask), \
                    mock.patch.object(redgate, "external_problems", return_value=[]):
                self.assertEqual(redgate.merge_opening(Path("."), "t", "b", shown.append), want)
            self.assertEqual(shown, [warn] if rc == 0 else [])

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


_SHA = "a" * 40


class _CiWorld(unittest.TestCase):
    """CI 終態處置共用世界（受測 `tools/lib/autopilot/cifail.py`、`pushgate.py`）：拋棄式 OIR 帳根
    （真 `python tools/openitems.py` 子行程）＋拋棄式痕跡根；gh 以 `workflows_fn` 縫替身。"""

    def setUp(self) -> None:
        from lib.openitems import params as oi_params  # noqa: PLC0415

        _human_env(self, AUTOSDD_TRACE_DIR=tempfile.mkdtemp(prefix="ap_ci_trace_"))
        self.oi = Path(tempfile.mkdtemp(prefix="ap_ci_oi_"))
        self.home = Path(tempfile.mkdtemp(prefix="ap_ci_home_"))
        for d in (self.oi, self.home, Path(os.environ["AUTOSDD_TRACE_DIR"])):
            self.addCleanup(drop_tree, d)
        dest = self.oi / oi_params.PARAMS_REL
        dest.parent.mkdir(parents=True)
        shutil.copyfile(_REPO / oi_params.PARAMS_REL, dest)
        self.params = oi_params
        self.ctx = cifail.CiContext(oi_root=self.oi, workflows_fn=lambda _r, _s: ["w1", "w2"])

    def events(self) -> list[dict]:
        from lib.openitems import ledger  # noqa: PLC0415

        return ledger.read_events(self.oi / self.params.LEDGER_REL)[0]

    def settle(self, outcome_: cifail.CiOutcome, sha: str = _SHA) -> cifail.Settled:
        return cifail.settle(self.oi, sha, outcome_, home=self.home, ctx=self.ctx)


def _failures(extract: str = "ok", cat: str = "platform") -> dict:
    return {
        "schema": 1, "sha": _SHA, "branch": "main", "overall": "fail", "category": cat,
        "workflows": [{
            "name": "windows-compat-ci", "run_id": 9002, "attempt": 1, "status": "completed",
            "conclusion": "failure", "category": cat,
            "jobs": [{
                "job_id": 7, "name": "tools-unittests (3/4)", "conclusion": "failure",
                "failed_tests": ["test_a (m.A)", "test_b (m.B)"] if extract == "ok" else [],
                "tail": ["Traceback", "WinError 206"], "extract": extract}]}]}


class CiPendingHandoffTest(_CiWorld):
    """`tools/lib/autopilot/cifail.py`＋`pushgate.py`：推送後 CI 終態的交接（AC-CI-02d／02e；
    REQ-AP-CI-02／07）。意圖：任何非綠終態都有人（OIR 項）接手，查不到也不得靜默。"""

    def test_green_is_ok_and_opens_nothing(self) -> None:
        """AC-CI-02d：rc0 ⇒ ok／`ci=pass`，帳不變。"""
        res = self.settle(cifail.CiOutcome(0))
        self.assertEqual((res.verdict, res.ci, res.line), ("ok", "pass", ""))
        self.assertEqual(self.events(), [])

    def test_timeout_opens_ci_item_and_hands_over(self) -> None:
        """AC-CI-02d（MU-CI-8）：rc2 ⇒ `ci_pending oi=<id> reason=timeout`＋帳多一列 `check.ci`。"""
        res = self.settle(cifail.CiOutcome(2, {"verdict": "timeout"}))
        self.assertEqual(res.verdict, "ci_pending")
        self.assertRegex(res.line, r"^PUSH_VERDICT=ci_pending oi=OI-\S+ reason=timeout$")
        opened = [e for e in self.events() if e["ev"] == "open"]
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0]["check"]["ci"], _SHA)
        self.assertEqual(opened[0]["check"]["workflows"], ["w1", "w2"])
        self.assertEqual(opened[0]["kind"], "auto")

    def test_the_boards_own_workflows_are_not_part_of_a_push(self) -> None:
        """看板自己的 workflow 也跑在這個 SHA 上，但不是這次推送的 CI；列進 CI 項就可能永遠
        結不了案（OI-20261225-004）。名單與 ciwait 相等（本套件不 import 它，靠這裡鎖）。"""
        from lib.ciwait.model import SELF_WORKFLOWS  # noqa: PLC0415

        self.assertEqual(cifail.BOARD_WORKFLOWS, SELF_WORKFLOWS)
        # 新到舊；同一支 workflow 重跑過，所以有兩筆
        names = [*sorted(SELF_WORKFLOWS) * 200, "root-infra-ci", "root-infra-ci"]
        rows = [{"workflowName": n, "headSha": _SHA} for n in names]

        def gh(argv, **_kw):
            keep = int(argv[argv.index("--limit") + 1])
            return subprocess.CompletedProcess(argv, 0, json.dumps(rows[:keep]), "")

        with mock.patch.object(cifail.subprocess, "run", side_effect=gh):
            self.assertEqual(cifail.list_workflows(self.oi, _SHA), ["root-infra-ci"])

    def test_budget_exhaustion_is_reported_as_budget(self) -> None:
        """AC-CI-02e：預算被無人窗口壓小（B<40）而逾時 ⇒ `reason=budget`（與互動逾時分得開）。"""
        res = self.settle(cifail.CiOutcome(2, {}, None, budget_min=7))
        self.assertIn("reason=budget", res.line)

    def test_same_sha_pending_twice_opens_one_item(self) -> None:
        """AC-CI-03d：同 SHA 兩次 rc2 ⇒ 帳只有一列 open（冪等由 OIR 保證）。"""
        first = self.settle(cifail.CiOutcome(2))
        second = self.settle(cifail.CiOutcome(2))
        self.assertEqual(first.line, second.line)
        self.assertEqual(len([e for e in self.events() if e["ev"] == "open"]), 1)

    def test_no_runs_with_readable_gh_is_ok_without_item(self) -> None:
        """U-5：gh 可讀、寬限後 0 支 run（paths 過濾沒觸發）⇒ `ok ci=no_runs`，不開項。"""
        for reason in ("", "no_runs"):
            res = self.settle(cifail.CiOutcome(3, {"reason": reason} if reason else {}))
            self.assertEqual((res.verdict, res.ci), ("ok", "no_runs"))
        self.assertEqual(self.events(), [])

    def test_unreadable_opens_work_item_never_oi_none(self) -> None:
        """U-5（主控裁決）：`query_failed` ⇒ 立 `kind=work` 項、進 backlog；絕不 `oi=none`。"""
        res = self.settle(cifail.CiOutcome(3, {"reason": "query_failed"}))
        self.assertEqual(res.verdict, "ci_pending")
        self.assertRegex(res.line, r"oi=OI-\S+ ci=unreadable$")
        self.assertNotIn("oi=none", res.line)
        opened = [e for e in self.events() if e["ev"] == "open"]
        self.assertEqual((opened[0]["kind"], _SHA[:12] in opened[0]["title"]), ("work", True))
        proc = subprocess.run(
            [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(self.oi),
             "backlog", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False)
        self.assertIn(opened[0]["id"], proc.stdout)

    def test_unknown_rc3_reason_is_not_mistaken_for_no_runs(self) -> None:
        """MU 對照：`fetch_failed`／`usage`／缺末行的 rc3 一律當查不到（保守），不能 ok。"""
        for tokens in ({"reason": "fetch_failed"}, {"reason": "usage"}, {"reason": "orphan_sha"}):
            self.assertEqual(self.settle(cifail.CiOutcome(3, tokens)).verdict, "ci_pending")

    def test_open_failure_is_loud_not_silent(self) -> None:
        """立案子行程失敗（帳根壞）⇒ `oi=none oi_error=<rc>` 大聲，並留痕跡。"""
        bad = cifail.CiContext(oi_root=self.oi / "nope", workflows_fn=lambda _r, _s: ["w"])
        res = cifail.settle(self.oi, _SHA, cifail.CiOutcome(2), home=self.home, ctx=bad)
        self.assertRegex(res.line, r"oi=none .*oi_error=\d+")
        trace = cifail.outcome.read_trace(self.home)
        self.assertTrue(any(r.get("ev") == "ci_open_failed" for r in trace))

    def test_foreground_budget(self) -> None:
        """AC-CI-02e（MU-CI-31）：互動 40；無人＝env 三態（>0 ⇒ 上限−10 取 ≤40／0 ⇒ 40／缺 ⇒ 7）"""
        env = cifail.HARNESS_BG_WAIT_ENV
        self.assertEqual(cifail.foreground_budget_min(False, {env: "1"}), 40)
        self.assertEqual(cifail.foreground_budget_min(True, {env: str(30 * 60000)}), 20)
        self.assertEqual(cifail.foreground_budget_min(True, {env: str(240 * 60000)}), 40)
        self.assertEqual(cifail.foreground_budget_min(True, {env: "0"}), 40)
        self.assertEqual(cifail.foreground_budget_min(True, {}), 7)
        self.assertEqual(cifail.foreground_budget_min(True, {env: "abc"}), 7)
        from lib.unattended_authz import RESUME_BG_WAIT_CEILING_SECONDS  # noqa: PLC0415

        ceiling = {env: str(RESUME_BG_WAIT_CEILING_SECONDS * 1000)}
        limit_min = RESUME_BG_WAIT_CEILING_SECONDS / 60
        self.assertLess(cifail.foreground_budget_min(True, ceiling), limit_min)

    def test_run_ci_wait_real_subprocess_carries_budget_and_reads_report(self) -> None:
        """真子行程：`run_ci_wait` 組的 argv 含 `--timeout-min B`／`--failures-json`，並把假
        ci_wait 寫的 failures-json 與末行 key=value 帶回（無人窗口 B＝7）。"""
        fake = self.oi / "fake_ci_wait.py"
        log = self.oi / "calls.json"
        fake.write_text(
            "import json, sys\n"
            f"open({str(log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            "i = sys.argv.index('--failures-json') + 1\n"
            "open(sys.argv[i], 'w', encoding='utf-8').write(json.dumps({'category': 'ratchet'}))\n"
            "print('CI_WAIT_VERDICT=fail category=ratchet sha=' + sys.argv[2] + ' runs=1')\n"
            "sys.exit(1)\n", encoding="utf-8")
        seen: list[str] = []
        res = cifail.run_ci_wait(
            self.oi, _SHA, env={cifail.UNATTENDED_ENV: "1"}, script=fake, emit=seen.append)
        argv = json.loads(log.read_text(encoding="utf-8"))
        self.assertEqual(argv[argv.index("--timeout-min") + 1], "7")
        self.assertEqual((res.rc, res.category, res.budget_min), (1, "ratchet", 7))
        self.assertTrue(seen[-1].startswith("CI_WAIT_VERDICT=fail"))

    def test_push_end_to_end_hands_over_on_timeout(self) -> None:
        """AC-CI-02d：`pushgate.push` 全流程（真 git、推送縫替身）：ci_fn 回逾時 ⇒ 末行
        `ci_pending oi=<id>`，OIR 多一列。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        verdict, line = pg.push(
            main=r.root, gate_fn=lambda *_a: 0, home=self.home, quota_fn=lambda root: "CONTINUE",
            prepush_fn=lambda root, tgt, base: (0, []), push_fn=lambda root, sha: 0,
            ci_fn=lambda root, sha: cifail.CiOutcome(2), ci_ctx=self.ctx)
        self.assertEqual(verdict, "ci_pending")
        self.assertIn("oi=OI-", line)
        self.assertEqual(len([e for e in self.events() if e["ev"] == "open"]), 1)

    def test_git_push_targets_the_given_remote_ref(self) -> None:
        """真 git、真 bare remote：`_git_push(remote_ref=…)` 推到一次性分支（E2E 載具用），
        預設仍是 main；不再把 `refs/heads/main` 寫死。"""
        r, _ = _push_world(self)
        bare = r.root.parent / (r.root.name + "-remote.git")
        self.addCleanup(drop_tree, bare)
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        r.git("remote", "add", "origin", str(bare))
        sha = r.commit({"code.py": "x = 3\n"}, "work")
        self.assertEqual(pg._git_push(r.root, sha, remote_ref="ci-e2e/x")[0], 0)
        self.assertEqual(pg._git_push(r.root, sha)[0], 0)
        heads = subprocess.run(["git", "-C", str(bare), "for-each-ref", "--format=%(refname)"],
                               capture_output=True, text=True, encoding="utf-8").stdout.split()
        self.assertEqual(sorted(heads), ["refs/heads/ci-e2e/x", "refs/heads/main"])

    def test_nothing_of_ours_can_make_a_red_run_on_purpose(self) -> None:
        """AC-CI-54i：探針恆綠、workflow 沒有輸入可選；驗收案例不寫會讓它紅的旗標、不推造紅分支。"""
        probe = _REPO / "tools" / "probe" / "ciwait_e2e_probe.py"
        d = Path(tempfile.mkdtemp(prefix="ap_probe_"))
        self.addCleanup(drop_tree, d)
        (d / "ci-e2e").mkdir()
        (d / "ci-e2e" / "flag").write_text("red\n", encoding="utf-8")
        p = subprocess.run([sys.executable, str(probe), str(d)], cwd=d, capture_output=True,
                           text=True, encoding="utf-8", check=False)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        flow = (_REPO / ".github/workflows/ci-e2e-probe.yml").read_text(encoding="utf-8")
        self.assertNotIn("inputs:", [ln.split("#")[0].strip() for ln in flow.splitlines()])
        nodes = list(ast.walk(ast.parse(
            (_REPO / "tools/lib/realverify/cases/autopilot_ci.py").read_text(encoding="utf-8"))))
        names = {getattr(n, "attr", getattr(n, "id", "")) for n in nodes}
        texts = [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertNotIn("set_flag", names)
        self.assertEqual([s for s in texts if s == "flag" or "flag=red" in s], [])

    def test_push_ok_line_carries_ci_state(self) -> None:
        """AC-CI-02d：綠 ⇒ `PUSH_VERDICT=ok … ci=pass`；`no_runs` ⇒ `ci=no_runs`。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        for out, want in ((cifail.CiOutcome(0), "ci=pass"), (cifail.CiOutcome(3), "ci=no_runs")):
            verdict, line = pg.push(
                main=r.root, gate_fn=lambda *_a: 0, home=self.home,
                quota_fn=lambda root: "CONTINUE",
                prepush_fn=lambda root, tgt, base: (0, []), push_fn=lambda root, sha: 0,
                ci_fn=lambda root, sha, o=out: o, ci_ctx=self.ctx)
            self.assertEqual(verdict, "ok", line)
            self.assertTrue(line.endswith(want), line)

class CiFailOpensOiTest(_CiWorld):
    """`tools/lib/autopilot/cifail.py`：`ci_fail` 必伴隨 OIR 立案與任務書（AC-CI-03c／03g／03h；
    REQ-AP-CI-03）。意圖：紅的 CI 不得只留下一個含 sha 的檔案。"""

    def test_write_brief_ci_site_lives_only_in_cifail_and_is_followed_by_open(self) -> None:
        """AC-CI-03c（MU-CI-7）：AST——`write_brief(…"CI 失敗"…)` 呼叫點全 `autopilot/` 只有 cifail
        一處，且同函式內其後必呼叫 `open_ci_item`。"""
        def name(call: ast.Call) -> str:
            f = call.func
            return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")

        sites = []
        for path in sorted((_REPO / "tools" / "lib" / "autopilot").glob("*.py")):
            for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(fn, ast.FunctionDef):
                    continue
                calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
                for c in calls:
                    if name(c) == "write_brief" and any(
                            isinstance(a, ast.Constant) and a.value == "CI 失敗" for a in c.args):
                        later = any(
                            name(k) == "open_ci_item" and k.lineno > c.lineno for k in calls)
                        sites.append((path.name, fn.name, later))
        self.assertEqual(sites, [("cifail.py", "_on_red", True)])

    def test_red_opens_item_with_brief_and_title(self) -> None:
        """AC-CI-03h：任務書含 SHA／job 名／失敗測試名／尾段／run id／類別；OIR 的 `brief`
        指向存在的檔；題名含 SHA 前 12 碼與類別；`ci_fail` 末行含 `oi=`。"""
        res = self.settle(cifail.CiOutcome(1, {"category": "platform"}, _failures()))
        self.assertEqual(res.verdict, "ci_fail")
        self.assertRegex(res.line, r"^PUSH_VERDICT=ci_fail oi=OI-\S+ category=platform brief=\S+")
        opened = [e for e in self.events() if e["ev"] == "open"][0]
        brief = Path(opened["brief"])
        self.assertTrue(brief.is_file())
        text = brief.read_text(encoding="utf-8")
        for needle in (_SHA, "tools-unittests (3/4)", "test_a (m.A)", "test_b (m.B)",
                       "WinError 206", "run_id=9002", "category=platform"):
            self.assertIn(needle, text)
        self.assertIn(_SHA[:12], opened["title"])
        self.assertIn("platform", opened["title"])
        self.assertEqual(opened["failed_tests"], ["test_a (m.A)", "test_b (m.B)"])
        self.assertEqual(opened["check"]["workflows"], ["windows-compat-ci"])

    def test_extraction_failure_still_opens_item(self) -> None:
        """AC-CI-03g（MU-CI-11）：擷取失敗（extract=failed 或沒有 failures-json）⇒ 仍開項，題名與
        任務書都寫 `failed_tests=unknown extract=failed`，類別 unknown。"""
        for failures in (_failures("failed", "unknown"), None):
            self.setUp()
            res = self.settle(cifail.CiOutcome(1, {}, failures))
            self.assertEqual(res.verdict, "ci_fail", res.line)
            opened = [e for e in self.events() if e["ev"] == "open"]
            self.assertEqual(len(opened), 1)
            self.assertIn("failed_tests=unknown extract=failed", opened[0]["title"])
            self.assertIn("failed_tests=unknown extract=failed",
                          Path(opened[0]["brief"]).read_text(encoding="utf-8"))
            self.assertIn("category=unknown", res.line)

    def test_cloud_capacity_title_says_not_a_code_error(self) -> None:
        """AC-CI-04f：容量用盡 ⇒ 題名含「非程式錯」、category=cloud-capacity。"""
        res = self.settle(cifail.CiOutcome(1, {"category": "cloud-capacity",
                                               "reason": "cloud_capacity_exhausted"}, None))
        self.assertIn("category=cloud-capacity", res.line)
        self.assertIn("非程式錯", [e for e in self.events() if e["ev"] == "open"][0]["title"])

    def test_red_without_any_workflow_list_still_opens_work_item(self) -> None:
        """failures-json 缺且 gh 列不出 workflow ⇒ 仍立案（work 項），不留「有紅無人知」。"""
        self.ctx.workflows_fn = lambda _r, _s: []
        res = self.settle(cifail.CiOutcome(1, {}, None))
        self.assertRegex(res.line, r"oi=OI-\S+")
        self.assertEqual([e for e in self.events() if e["ev"] == "open"][0]["kind"], "work")

    def test_push_end_to_end_ci_fail(self) -> None:
        """`pushgate.push` 全流程：ci_fn 回紅 ⇒ `ci_fail`，OIR 多一列、任務書落在 home。"""
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        verdict, line = pg.push(
            main=r.root, gate_fn=lambda *_a: 0, home=self.home, quota_fn=lambda root: "CONTINUE",
            prepush_fn=lambda root, tgt, base: (0, []), push_fn=lambda root, sha: 0,
            ci_fn=lambda root, sha: cifail.CiOutcome(1, {}, _failures()), ci_ctx=self.ctx)
        self.assertEqual(verdict, "ci_fail")
        self.assertIn("oi=OI-", line)
        self.assertTrue(list((self.home / "autopilot").glob("fix-*.md")))


class NoWaitTracksCiTest(_CiWorld):
    """REQ-AP-CI-38（QA P2-2）：`push --no-wait` 推完仍要有 pending 的 CI 項交驅動器。"""

    def _no_wait(self, listings: list[list[str]]) -> tuple[str, str, list[float]]:
        r, _ = _push_world(self)
        r.commit({"code.py": "x = 1\n"}, "work")
        self.ctx.workflows_fn = lambda _r, _s: listings.pop(0) if listings else []
        naps: list[float] = []
        verdict, line = pg.push(
            main=r.root, gate_fn=lambda *_a: 0, home=self.home, quota_fn=lambda root: "CONTINUE",
            prepush_fn=lambda root, tgt, base: (0, []), push_fn=lambda root, sha: 0,
            ci_ctx=self.ctx, no_wait=True, nap=naps.append)
        return verdict, line, naps

    def test_runs_appearing_late_still_open_a_pending_ci_item(self) -> None:
        verdict, line, naps = self._no_wait([[], ["demo-ci"]])
        self.assertEqual((verdict, len(naps)), ("ci_pending", 2), line)
        self.assertRegex(line, r"oi=OI-\S+ reason=no_wait")
        opened = [e for e in self.events() if e["ev"] == "open"]
        self.assertEqual(opened[0]["check"]["workflows"], ["demo-ci"])

    def test_no_listed_run_opens_a_work_item_instead_of_nothing(self) -> None:
        verdict, line, naps = self._no_wait([])
        self.assertEqual(verdict, "ci_pending", line)
        self.assertTrue(naps)
        self.assertEqual([e["kind"] for e in self.events() if e["ev"] == "open"], ["work"])


class PushCliContractTest(unittest.TestCase):
    """`tools/autopilot.py` push 子指令與 `tools/lib/autopilot/outcome.py::push_exit_code`
    （TCS §9.3 E2E-CI-1 的 `--branch`、§9.8 CLOSE 勘誤的 rc 表）。意圖：E2E 推一次性分支時
    目標 ref 與 OIR 項的 branch 必須同源；`ci_pending` 只在 OIR 確實接手時回 0。"""

    def test_branch_flag_reaches_push_ref_and_oi_branch(self) -> None:
        """`push --branch ci-e2e/x` ⇒ `remote_ref` 與 `ci_ctx.branch` 皆為該分支；預設 main。"""
        sys.path.insert(0, str(_REPO / "tools"))
        import autopilot as cli  # noqa: PLC0415

        seen: list[dict] = []

        def fake_push(**kw):
            seen.append(kw)
            return "nothing", "PUSH_VERDICT=nothing"

        with mock.patch.object(cli.pushgate, "push", fake_push), \
                mock.patch.object(cli.carrier, "main_root", lambda r: r), \
                redirect_stderr(io.StringIO()), mock.patch("builtins.print"):
            self.assertEqual(cli.main(["push", "--no-wait", "--branch", "ci-e2e/x"]), 0)
            self.assertEqual(cli.main(["push", "--no-wait"]), 0)
        self.assertEqual([k["remote_ref"] for k in seen], ["ci-e2e/x", "main"])
        self.assertEqual([k["ci_ctx"].branch for k in seen], ["ci-e2e/x", "main"])
        self.assertEqual([k["no_wait"] for k in seen], [True, True])

    def test_exit_code_table(self) -> None:
        """ok／nothing／已交接的 ci_pending ⇒ 0；立案失敗的 ci_pending 與其餘判決 ⇒ 1。"""
        from lib.autopilot import outcome  # noqa: PLC0415

        cases = {
            ("ok", "PUSH_VERDICT=ok sha=a ci=pass"): 0,
            ("nothing", "PUSH_VERDICT=nothing"): 0,
            ("ci_pending", "PUSH_VERDICT=ci_pending oi=OI-1 reason=timeout"): 0,
            ("ci_pending", "PUSH_VERDICT=ci_pending oi=OI-1 ci=unreadable"): 0,
            ("ci_pending", "PUSH_VERDICT=ci_pending oi=none reason=timeout oi_error=2"): 1,
            ("ci_pending", "PUSH_VERDICT=ci_pending oi=none ci=unreadable"): 1,
            ("ci_fail", "PUSH_VERDICT=ci_fail oi=OI-1 category=platform brief=x"): 1,
            ("red", "PUSH_VERDICT=red brief=x"): 1,
            ("push_failed", "PUSH_VERDICT=push_failed sha=a rc=1 brief=x"): 1,
        }
        for (verdict, line), rc in cases.items():
            with self.subTest(line=line):
                self.assertEqual(outcome.push_exit_code(verdict, line), rc)


if __name__ == "__main__":
    unittest.main()
