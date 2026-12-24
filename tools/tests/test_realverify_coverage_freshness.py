"""AT-WP-125～128：證據時效——PASS 早於受測程式／案例的實質改動＝證據過期（REQ-WP-125）。

git 歷史用拋棄式 repo（指定 committer 時間），不依賴本 repo 的歷史（CI 淺層 clone 也能跑）。
"""  # noqa: E501

from __future__ import annotations

import os
import sys
import types
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from test_openitems_drive import DriverTestCase  # noqa: E402
from test_realverify_prd_coverage import _entry, _mini_root, _row  # noqa: E402

from lib import git_paths  # noqa: E402
from lib.openitems import drive, evidence  # noqa: E402
from lib.realverify import coverage, coverage_lock, coverage_sources, ledger  # noqa: E402
from lib.realverify import coverage_freshness as fresh  # noqa: E402
from lib.realverify.cases import discover  # noqa: E402

V1 = ("def used():\n    return helper()\n\n\n"
      "def helper():\n    return 1\n\n\n"
      "def other():\n    return 1\n")
COSMETIC = ('"""說明。"""\n# 註解\n'
            'def used():\n    """doc"""\n    return helper()  # noqa\n\n'
            "def helper():\n    return 1\n\n"
            "def other():\n    return 1\n")


def _edit(func: str, value: int) -> str:
    return V1.replace(f"def {func}():\n    return 1", f"def {func}():\n    return {value}")


def _git(root: Path, *args: str, when: str | None = None) -> None:
    dates = {"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when} if when else {}
    with mock.patch.dict(os.environ, dates):
        proc = git_paths.run(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                             "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args)
    if proc.returncode != 0:
        raise AssertionError(f"git {args}: {proc.stderr}")


def _commit(root: Path, rel: str, text: str, when: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8", newline="\n")
    _git(root, "add", rel)
    _git(root, "commit", "-q", "-m", when, when=when)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(prefix="coverage-freshness-")
        self.addCleanup(self._dir.cleanup)
        self.tmp = Path(self._dir.name)


class SubstantiveChangeTest(_Tmp):
    """AT-WP-125：註解／docstring／排版提交不算；切片只看用到的定義。"""

    def last(self, spec: str):
        with fresh.History(self.tmp) as history:
            self.assertEqual(history.status, "ok")
            when = history.last_change(spec)
        return when and when.astimezone(UTC).day

    def test_cosmetic_commits_do_not_move_the_time_but_code_does(self):
        _git(self.tmp, "init", "-q")
        _commit(self.tmp, "tools/p.py", V1, "2026-11-01T00:00:00Z")
        _commit(self.tmp, "tools/p.py", COSMETIC, "2026-11-02T00:00:00Z")
        self.assertEqual(self.last("tools/p.py"), 1)
        _commit(self.tmp, "tools/p.py", _edit("other", 2), "2026-11-03T00:00:00Z")
        self.assertEqual(self.last("tools/p.py"), 3)
        self.assertEqual(self.last("tools/p.py::used"), 1)  # other() 不在 used 的切片裡
        _commit(self.tmp, "tools/p.py", _edit("helper", 9), "2026-11-04T00:00:00Z")
        self.assertEqual(self.last("tools/p.py::used"), 4)  # used → helper 是遞迴相依

    def test_directory_spec_and_never_committed_path(self):
        _git(self.tmp, "init", "-q")
        _commit(self.tmp, "AutoClaude/autoclaude/a.py", "x = 1\n", "2026-11-05T00:00:00Z")
        _commit(self.tmp, "AutoClaude/autoclaude/a.py", "x = 1  # c\n", "2026-11-06T00:00:00Z")
        self.assertEqual(self.last("AutoClaude/autoclaude"), 5)
        self.assertIsNone(self.last("tools/absent.py"))

    def test_shallow_clone_is_unknown_and_non_repo_is_not_applicable(self):
        src = self.tmp / "src"
        src.mkdir()
        _git(src, "init", "-q")
        _commit(src, "a.py", "x = 1\n", "2026-11-01T00:00:00Z")
        _commit(src, "a.py", "x = 2\n", "2026-11-02T00:00:00Z")
        _git(self.tmp, "clone", "-q", "--depth", "1", src.as_uri(), "shallow")
        with fresh.History(self.tmp / "shallow") as history:
            self.assertEqual(history.status, "unknown")
        plain = self.tmp / "plain"
        plain.mkdir()
        with fresh.History(plain) as history:
            self.assertEqual(history.status, "n/a")


class CoverageExpiryTest(_Tmp):
    """AT-WP-126：對照表標「證據過期」、結案判準算未 PASS；`--check` 與欠債鎖不看 git 歷史。"""

    def make(self) -> Path:
        led = _row("2026-11-03T00:00:00Z", "RV-A", "pass", "-", 5, "RV-A")
        root = _mini_root(self.tmp / "r", [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, led)
        _git(root, "init", "-q")
        _commit(root, "tools/p.py", "x = 1\n", "2026-11-01T00:00:00Z")
        patcher = mock.patch.object(fresh, "case_sources", lambda _cid: ("tools/p.py",))
        patcher.start()
        self.addCleanup(patcher.stop)
        return root

    def test_newer_substantive_commit_expires_the_pass(self):
        root = self.make()
        self.assertEqual(coverage.counts(root)["pass"], 1)
        _commit(root, "tools/p.py", "x = 1  # 只改註解\n", "2026-11-04T00:00:00Z")
        self.assertEqual(coverage.counts(root)["pass"], 1)
        _commit(root, "tools/p.py", "x = 2\n", "2026-11-05T00:00:00Z")
        got = coverage.counts(root)
        self.assertEqual((got["pass"], got["stale"]), (0, 1))
        table = coverage.write(root).read_text(encoding="utf-8")
        self.assertIn("| 證據過期 |", table)
        self.assertIn("tools/p.py", table)
        self.assertIn("PASS 0", table)
        with mock.patch("builtins.print"):
            rc = coverage.main(write_=False, check=False, require_pass=True, root=root)
        self.assertEqual(rc, 1)

    def test_appending_a_ledger_row_never_reads_git_history(self):
        root = self.make()
        coverage.write(root)
        lp = root / coverage_sources.TABLE_REL.with_name("RealVerify_Result_Ledger.md")
        with mock.patch.object(fresh, "History", side_effect=AssertionError) as history, \
                mock.patch.object(fresh, "expired", side_effect=AssertionError) as expired:
            ledger.append_row("RV-A", "pass", 1, [], [], 5.0, lp, executed=["RV-A"])
        self.assertEqual((history.call_count, expired.call_count), (0, 0))
        table = (root / coverage_sources.TABLE_REL).read_text(encoding="utf-8")
        self.assertIn("跑 coverage --write 套用", table)
        self.assertEqual(coverage.check_problems(root), [coverage.QUICK_PROBLEM])

    def test_quick_table_fails_check_but_only_a_committed_one_fails_the_lock(self):
        """OI-20261224-005：`--check` 一律擋快速版；CI 鎖只放過「未提交的產品原樣」。"""
        root = self.make()
        coverage.write(root)
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "official")
        coverage.write(root, freshness=False)
        with mock.patch("builtins.print"):
            self.assertEqual(coverage.main(write_=False, check=True, require_pass=False,
                                           root=root), 1)
        self.assertEqual(coverage.lock_problems(root), [])
        table = root / coverage_sources.TABLE_REL
        quick = table.read_text(encoding="utf-8")
        table.write_text(quick + "手改\n", encoding="utf-8", newline="\n")
        self.assertIn(coverage.QUICK_PROBLEM, coverage.lock_problems(root))
        table.write_text(quick, encoding="utf-8", newline="\n")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "quick table committed")
        self.assertEqual(coverage.lock_problems(root), [coverage.QUICK_PROBLEM])

    def test_check_and_debt_lock_ignore_history(self):
        root = self.make()
        before = coverage.write(root).read_bytes()
        _commit(root, "tools/p.py", "x = 2\n", "2026-11-05T00:00:00Z")
        self.assertEqual(coverage.check_problems(root), [])  # 改了碼不重產表：CI 不紅
        coverage.write(root)
        self.assertNotEqual(before, (root / coverage_sources.TABLE_REL).read_bytes())
        self.assertEqual(coverage.check_problems(root), [])  # 重產出過期標記：照樣一致
        self.assertEqual(coverage_lock.pass_debt_problems(root), [])
        table = root / coverage_sources.TABLE_REL
        text = table.read_text(encoding="utf-8")
        table.write_text(text.replace("| pass |", "| PASs |"), encoding="utf-8")
        self.assertTrue(any("對照表不是最新" in p for p in coverage.check_problems(root)))

    def test_unknown_history_fails_require_pass(self):
        root = self.make()
        with mock.patch.object(fresh.History, "_probe", lambda _s: ("unknown", "淺層 clone")), \
                mock.patch("builtins.print"):
            rc = coverage.main(write_=False, check=False, require_pass=True, root=root)
        self.assertEqual(rc, 1)


class DerivedSourcesTest(unittest.TestCase):
    """AT-WP-128：SOURCES 由案例的 import／CLI 字串機械推得。"""

    @classmethod
    def setUpClass(cls):
        cls.registry = discover()

    def paths(self, cid: str) -> set[str]:
        return {s.partition("::")[0] for s in fresh.sources_of(self.registry[cid].fn)}

    def test_cli_verb_and_helper_slice(self):
        got = fresh.sources_of(self.registry["RV-W7"].fn)
        self.assertIn("tools/sessionctl.py", got)
        self.assertIn("tools/lib/sessionctl/watch.py", got)
        self.assertTrue(any(s.startswith("tools/lib/realverify/cases/sessionctl_park.py::")
                            for s in got), got)

    def test_wrapped_px_case_and_engine_process(self):
        self.assertIn("tools/lib/realverify/cases/prd_px_boot.py", self.paths("RV-PX13"))
        self.assertIn("AutoClaude/autoclaude", self.paths("RV-PX13"))

    def test_every_case_reaches_a_product_file(self):
        """推不到產品檔的案例永遠不會過期：要手寫 `FRESHNESS_SOURCES`。"""
        orphan = sorted(c for c in self.registry
                        if all(p.startswith("tools/lib/realverify/cases/") for p in self.paths(c)))
        self.assertEqual(orphan, [])

    def test_every_source_exists(self):
        missing = {s for c in self.registry.values() for s in fresh.sources_of(c.fn)
                   if not (ROOT / s.partition("::")[0]).exists()}
        self.assertEqual(missing, set())


class StaleScanTest(DriverTestCase):
    """AT-WP-127：`scan --stale-pass` 與覆蓋表同一判準（逐案比，不是只比家族最後一筆 pass）。"""

    def registry(self):
        def fn(_ctx):
            return None
        return {cid: types.SimpleNamespace(family="fam", fn=fn, long=False)
                for cid in ("RV-F1", "RV-F2")}

    def scan(self, rows: str, changed: datetime) -> list[str]:
        path = self.root / evidence.RV_LEDGER_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rows, encoding="utf-8")
        def sources(_case, derived):
            return ("tools/x.py",) if derived else ()

        with mock.patch.object(drive, "_case_sources", sources):
            return drive.stale_pass(self.root, self.params, self.clock(), registry=self.registry(),
                                    git_time=lambda _r, _s: changed)

    def test_one_stale_case_opens_the_family_even_if_a_sibling_passed_later(self):
        rows = (_row("2026-11-01T00:00:00Z", "RV-F1", "pass", "-", 5, "RV-F1")
                + _row("2026-11-09T00:00:00Z", "RV-F2", "pass", "-", 5, "RV-F2"))
        self.assertEqual(len(self.scan(rows, datetime(2026, 11, 5, tzinfo=UTC))), 1)

    def test_never_passed_family_with_only_derived_sources_is_not_opened(self):
        self.assertEqual(self.scan("", datetime(2026, 11, 5, tzinfo=UTC)), [])


if __name__ == "__main__":
    unittest.main()
