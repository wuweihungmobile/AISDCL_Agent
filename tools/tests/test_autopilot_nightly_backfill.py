"""`tools/lib/autopilot/nightly_backfill.py`：回填自動提交與合入續做（OI-20261223-023）。真 git。

意圖（Rule 9）：夜間工作改了追蹤檔卻不提交，會讓跑了數小時的合入在最後一步 `ff_refused`。
兩道成對：成因端只提交自己那兩檔且內容經核對；兜底端只在新提交全屬回填時才續做 ff。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools" / "tests"))
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(_REPO / "AutoClaude" / "tools"))
import test_autopilot_merge as base  # noqa: E402
import tree_state  # noqa: E402
from test_autopilot_merge import setUpModule  # noqa: E402, F401

from lib.autopilot import nightly_backfill as nb  # noqa: E402

PERF, DOC = "AutoClaude/.perf_baseline.toml", "ONBOARDING.md"
HISTORY = "AutoClaude/.perf_history.jsonl"
_git, _write = base._git, base._write


def _toml(p95: float, sha: str, at: str) -> str:
    return ("# Auto-generated\n\n[token_halt_roundtrip]\n"
            f"p50_ms = 0.5\np95_ms = {p95}\np99_ms = {p95}\nsamples = 20\n"
            f'git_sha = "{sha}"\ncaptured_at = "{at}"\nenvironment = "x"\n')


def _history(p95: float, sha: str, at: str) -> str:
    def row(value: float, s: str, stamp: str) -> str:
        scen = {"p50_ms": 0.5, "p95_ms": value, "p99_ms": value, "samples": 20,
                "environment": "x"}
        return json.dumps({"timestamp": stamp, "git_sha": s,
                           "scenarios": {"token_halt_roundtrip": scen}})

    old = [row(0.4, f"old{i}", f"2026-01-0{i}T00:00:00+00:00") for i in range(1, 7)]
    return "\n".join([*old, row(p95, sha, at)]) + "\n"


def _doc(run: str, checked: str, body: str = "intro", tail: str = "outro") -> str:
    return (f"# t\n{body}\n\n> | job id | workflow | c | r | n |\n> |---|---|---|---|---|\n"
            f"> | `j` | w.yml | ✅ success | `{run}` ／ `abcdef12` | note |\n>\n"
            "> <!-- cloud-ci-status: red=none nightly-red=none "
            f"nightly-run={run} nightly-checked-at={checked} -->\n\nx\ny\n{tail}\n")


AT0, AT1 = "2026-02-01T00:00:00+00:00", "2026-02-02T00:00:00+00:00"
BASE_PERF, NEW_PERF = _toml(0.6, "aaaa", AT0), _toml(0.7, "bbbb", AT1)
BASE_DOC, NEW_DOC = _doc("1000001", AT0), _doc("1000002", AT1)


class _Repo(unittest.TestCase):
    def setUp(self) -> None:
        self.w = base.World(self)
        _write(self.w.main, ".gitignore", ".env\n.dev_env_state.json\n" + HISTORY + "\n")
        self.w.commit(self.w.main, {PERF: BASE_PERF, DOC: BASE_DOC, "other.txt": "o\n"}, "files")
        env = mock.patch.dict(os.environ, base._GIT_ENV)
        env.start()
        self.addCleanup(env.stop)
        _write(self.w.main, HISTORY, _history(0.7, "bbbb", AT1))

    def backfill(self, **kw) -> tuple[int, str]:
        out: list[str] = []
        rc = nb.commit(self.w.main, emit=out.append, sleeper=lambda _s: None, **kw)
        return rc, "\n".join(out)

    def dirty(self) -> str:
        return _git(self.w.main, "status", "--porcelain")

    def touched(self) -> list[str]:
        return _git(self.w.main, "show", "--name-only", "--format=", "HEAD").split()


class CommitTest(_Repo):
    def test_commits_only_own_files_and_leaves_others_alone(self) -> None:
        _write(self.w.main, "staged.txt", "s\n")
        _git(self.w.main, "add", "staged.txt")
        _write(self.w.main, "other.txt", "edited\n")
        _write(self.w.main, PERF, NEW_PERF)
        _write(self.w.main, DOC, NEW_DOC)
        rc, out = self.backfill()
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(self.touched()), sorted([PERF, DOC]))
        self.assertEqual(_git(self.w.main, "diff", "--cached", "--name-only"), "staged.txt")
        self.assertEqual(_git(self.w.main, "diff", "--name-only"), "other.txt")
        msg = _git(self.w.main, "log", "-1", "--format=%B")
        self.assertIn("chore(perf,onboarding)", msg)
        self.assertIn("p95_ms 0.6→0.7", msg)
        self.assertIn("aaaa→bbbb", msg)
        self.assertIn("1000001→1000002", msg)
        self.assertEqual(_git(self.w.main, "remote"), "", "不推送：沒有任何遠端操作可言")

    def test_clean_tree_is_a_noop(self) -> None:
        head = self.w.head()
        self.assertEqual(self.backfill()[0], 0)
        self.assertEqual(self.w.head(), head)

    def _refused(self, path: str, text: str) -> None:
        head = self.w.head()
        _write(self.w.main, path, text)
        rc, out = self.backfill()
        self.assertEqual(rc, 1, out)
        self.assertIn("NIGHTLY_COMMIT_VERDICT=failed", out)
        self.assertEqual(self.w.head(), head)

    def test_perf_value_without_matching_history_is_refused(self) -> None:
        self._refused(PERF, _toml(0.9, "bbbb", AT1))

    def test_perf_structural_edit_is_refused(self) -> None:
        self._refused(PERF, NEW_PERF.replace('environment = "x"', 'environment = "y"'))

    def test_doc_edit_outside_nightly_fields_is_refused(self) -> None:
        self._refused(DOC, _doc("1000002", AT1, body="hand edit"))

    def test_staged_by_someone_else_is_refused(self) -> None:
        _write(self.w.main, DOC, NEW_DOC)
        _git(self.w.main, "add", DOC)
        self._refused(DOC, NEW_DOC)
        self.assertEqual(_git(self.w.main, "diff", "--cached", "--name-only"), DOC)

    def test_one_bad_file_does_not_block_the_good_one(self) -> None:
        _write(self.w.main, PERF, NEW_PERF)
        _write(self.w.main, DOC, _doc("1000002", AT1, body="hand edit"))
        rc, out = self.backfill()
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.touched(), [PERF])
        self.assertIn(DOC, self.dirty())

    def test_non_main_branch_and_merge_in_progress_are_refused(self) -> None:
        _git(self.w.main, "switch", "-q", "-c", "feature")
        self._refused(PERF, NEW_PERF)
        _git(self.w.main, "switch", "-q", "main")
        (self.w.main / ".git" / "MERGE_HEAD").write_text(self.w.head() + "\n", encoding="ascii")
        self._refused(PERF, NEW_PERF)

    def test_index_lock_is_retried_then_reported_and_never_deleted(self) -> None:
        lock = self.w.main / ".git" / "index.lock"
        lock.write_text("", encoding="ascii")
        self._refused(PERF, NEW_PERF)
        self.assertTrue(lock.exists())
        out: list[str] = []
        rc = nb.commit(self.w.main, emit=out.append, sleeper=lambda _s: lock.unlink())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.touched(), [PERF])

    def test_cli_subcommand_runs_in_the_tree_that_holds_the_tool(self) -> None:
        spec = importlib.util.spec_from_file_location("ap_cli", _REPO / "tools" / "autopilot.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)  # 套件 `lib/autopilot` 同名，故按路徑載入指令入口

        with mock.patch.object(nb, "commit", return_value=0) as called, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["nightly-commit"]), 0)
        self.assertEqual(called.call_args.args[0], _REPO)


class MergeReplayTest(_Repo):
    """合入進行中（全套期間）main 多了提交。"""

    def merge(self, agent: dict[str, str], during) -> object:
        self.w.commit(self.w.agent(), agent, "agent work")
        inner = base.FakeSuite(self.w.head())
        fired: list[int] = []

        def suite(clone, env, stdin, log):
            res = inner(clone, env, stdin, log)
            if not fired:
                fired.append(1)
                during()
            return res

        res, _ = self.w.run(suite=suite)
        return res

    def nightly(self) -> None:
        _write(self.w.main, PERF, NEW_PERF)
        _write(self.w.main, DOC, NEW_DOC)
        self.assertEqual(self.backfill()[0], 0)

    def read(self, rel: str) -> str:
        return (self.w.main / rel).read_text(encoding="utf-8")

    def test_nightly_commit_during_suite_still_fast_forwards(self) -> None:
        res = self.merge({"agent.txt": "x\n"}, self.nightly)
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual((self.read("agent.txt"), self.read(DOC), self.read(PERF)),
                         ("x\n", NEW_DOC, NEW_PERF))
        self.assertEqual(self.dirty(), "")
        self.assertIn("replayed=1", res.line)

    def test_candidate_editing_another_part_of_the_doc_is_kept(self) -> None:
        res = self.merge({DOC: _doc("1000001", AT0, tail="agent tail")}, self.nightly)
        self.assertEqual(res.verdict, "ok", res)
        self.assertEqual(self.read(DOC), _doc("1000002", AT1, tail="agent tail"))

    def test_candidate_editing_the_same_nightly_lines_is_refused(self) -> None:
        res = self.merge({DOC: _doc("1000009", AT0)}, self.nightly)
        self.assertEqual(res.verdict, "ff_refused", res)

    def test_candidate_renaming_a_nightly_file_is_refused(self) -> None:
        """git 的改名偵測會把回填套到新檔名上＝驗證過的內容被改了，接上後的比對要擋下。"""
        agent = self.w.agent()
        _write(agent, "moved.md", BASE_DOC)
        (agent / DOC).unlink()
        self.w.commit(agent, {}, "rename doc")
        inner, fired = base.FakeSuite(self.w.head()), []

        def suite(clone, env, stdin, log):
            res = inner(clone, env, stdin, log)
            if not fired:
                fired.append(1)
                self.nightly()
            return res

        res, _ = self.w.run(suite=suite)
        self.assertEqual(res.verdict, "ff_refused", res)
        self.assertFalse((self.w.main / "moved.md").exists())

    def _refused_after(self, files: dict[str, str]) -> None:
        res = self.merge({"agent.txt": "x\n"}, lambda: self.w.commit(self.w.main, files, "human"))
        self.assertEqual(res.verdict, "ff_refused", res)
        self.assertFalse((self.w.main / "agent.txt").exists())

    def test_general_file_commit_is_refused(self) -> None:
        self._refused_after({"other.txt": "changed\n"})

    def test_routine_file_with_non_nightly_content_is_refused(self) -> None:
        self._refused_after({DOC: _doc("1000002", AT1, body="hand edit")})

    def test_history_of_two_commits_that_cancel_out_is_still_refused(self) -> None:
        def during() -> None:
            self.w.commit(self.w.main, {"other.txt": "changed\n"}, "human")
            self.w.commit(self.w.main, {"other.txt": "o\n"}, "revert")

        self.assertEqual(self.merge({"agent.txt": "x\n"}, during).verdict, "ff_refused")

    def test_uncommitted_nightly_write_is_still_refused(self) -> None:
        res = self.merge({"agent.txt": "x\n"}, lambda: _write(self.w.main, PERF, NEW_PERF))
        self.assertEqual(res.verdict, "ff_refused", res)


class RealDocFormatTest(unittest.TestCase):
    """判準的版面知識與回填工具同步：工具對現行 ONBOARDING 的改寫必須被認得。"""

    def test_rewrite_by_the_real_tool_is_accepted(self) -> None:
        import refresh_nightly_anchor as rna

        text = (_REPO / DOC).read_text(encoding="utf-8").replace("\r\n", "\n")
        samples = [
            rna.Sample(r.wf, r.job, r.job, rna.Run(
                99999999999, rna.datetime.datetime(2030, 1, 1, tzinfo=rna.datetime.UTC),
                "0123456789abcdef", "failure", "schedule"), "cancelled")
            for r in rna.parse_rows(text)
        ]
        new = rna.rewrite_onboarding(text, samples)
        self.assertNotEqual(new, text)
        self.assertEqual(nb.content_problem(DOC, text, new, _REPO), "")


class TreeStateTest(_Repo):
    """nightly 中途自己提交 perf 基線，不得讓後面的觀察樣本被判中間態。"""

    def _capture(self, start: str) -> dict:
        return tree_state.capture(self.w.main, {tree_state.START_ENV: f"{start}|clean"})

    def test_own_perf_commit_is_not_a_changed_head(self) -> None:
        start = self.w.head()
        _write(self.w.main, PERF, NEW_PERF)
        self.assertEqual(self.backfill()[0], 0)
        self.assertIs(self._capture(start)["changed_during_run"], False)
        self.w.commit(self.w.main, {"other.txt": "z\n"}, "human")
        self.assertIs(self._capture(start)["valid"], False)


class NightlyScriptWiringTest(unittest.TestCase):
    def test_both_platform_scripts_call_the_subcommand_after_writing_stages(self) -> None:
        ps1 = (_REPO / "AutoClaude/tools/run_local_nightly.ps1").read_text(encoding="utf-8-sig")
        calls = [ln for ln in ps1.splitlines() if ln.strip() == "Invoke-NightlyBackfillCommit"]
        self.assertEqual(len(calls), 2, "perf stage 與 anchor stage 之後各一次")
        self.assertIn("nightly_backfill_commit=1", ps1)
        sh = (_REPO / "AutoClaude/tools/run_local_nightly.sh").read_text(encoding="utf-8")
        self.assertIn('"$ROOT/tools/autopilot.py" nightly-commit', sh)


if __name__ == "__main__":
    unittest.main()
