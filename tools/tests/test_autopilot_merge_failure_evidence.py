"""`autopilot merge` 紅燈失敗明細保全的驗收（OI-20261208-019）。

受測模組：`tools/lib/autopilot/failure_evidence.py`（取名與複製）、
`tools/lib/autopilot/merge.py`（紅燈路徑在 clone 刪除前呼叫它）。
意圖：紅燈之後不必重跑 20 分鐘全套就能知道哪支測試紅——clone 收掉後證據仍在持久痕跡目錄，
且末行與 `merge.jsonl` 帶測試名。E2E 走真 git、真 clone、真 Git Bash 子行程（替身 pre-push）。
"""

from __future__ import annotations

import os
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from test_autopilot_merge import FakeSuite, World, _git, _write  # noqa: E402

from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import failure_evidence as fe  # noqa: E402
from lib.autopilot import merge as mg  # noqa: E402
from lib.autopilot import outcome  # noqa: E402

FAILED_ID = "tools.tests.test_probe_target.ProbeCase.test_flaky_thing"

_RED_HOOK = f"""#!/bin/bash
read -r a b c d
if [ -f RED ]; then
  printf '===== FAIL: {FAILED_ID} =====\\nAssertionError\\n' > tools/.last_failure_abc1234_T.log
  echo "[pre-push dispatcher] ❌ root-infra：tools/tests unittest 失敗"
  exit 1
fi
exit 0
"""


class ExtractFailedTestsTest(unittest.TestCase):
    """受測：`tools/lib/autopilot/failure_evidence.py::extract_failed_tests`。"""

    def test_unittest_headers_and_pytest_summary_are_named_once(self) -> None:
        text = (
            "===== FAIL: a.B.test_one =====\ntb\n===== ERROR: a.B.test_two =====\ntb\n"
            "FAILED tests/x.py::test_three - boom\n===== FAIL: a.B.test_one =====\n"
        )
        self.assertEqual(
            fe.extract_failed_tests(text),
            ["a.B.test_one", "a.B.test_two", "tests/x.py::test_three"],
        )

    def test_verdict_fields_are_empty_without_evidence_and_capped_with_it(self) -> None:
        """沒取到證據＝不附欄位（舊格式不變）；名單超過上限只列前 N 個、總數照報。"""
        self.assertEqual(fe.FailureEvidence().verdict_fields(), {})
        many = [f"t{i}" for i in range(fe.MAX_NAMES_IN_VERDICT + 3)]
        got = fe.FailureEvidence(Path("x/y"), [], many).verdict_fields()
        self.assertEqual(got["failed_count"], len(many))
        self.assertEqual(got["failed_tests"], "|".join(many[: fe.MAX_NAMES_IN_VERDICT]))

    def test_preserve_without_any_source_is_a_quiet_no_op(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            got = fe.preserve_failure_evidence(root / "clone", root / "state", "S", root / "no.log")
            self.assertEqual((got.directory, got.failed_tests), (None, []))


class BaselineDetailIsNotCandidateTest(unittest.TestCase):
    """APD §21.11 E-15（受測 `failure_evidence.py` 切分、`merge.py` 候選全套前記名）：基線全套跑在
    同一個 clone，它的 `.last_failure_*` 只能另標保存、不得算進候選判決。WHY：2026-12-09 末行
    `failed_count=8` 混入基線 4 支，主控因此把基線紅當成候選紅、追錯方向。"""

    BASE_ID, CAND_ID = "t.Base.test_red_only_on_main", "t.Cand.test_red_only_on_branch"

    def _log(self, clone: Path, tag: str, ident: str) -> None:
        _write(clone, f"tools/.last_failure_{tag}_T.log", f"===== FAIL: {ident} =====\nboom\n")

    def test_preserve_keeps_baseline_detail_apart(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            clone = Path(raw) / "clone"
            self._log(clone, "base", self.BASE_ID)
            prior = fe.failure_logs(clone)
            self._log(clone, "cand", self.CAND_ID)
            got = fe.preserve_failure_evidence(
                clone, Path(raw) / "state", "S", Path(raw) / "no.log", baseline=prior
            )
            names = sorted(p.name for p in got.directory.iterdir())
        self.assertEqual(got.failed_tests, [self.CAND_ID])
        self.assertEqual(names, ["baseline-last_failure_base_T.log", "last_failure_cand_T.log"])

    def test_red_line_names_only_the_candidate(self) -> None:
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        fake = FakeSuite(w.head())
        fake.base_legs, fake.cand_legs = ["aisdlc"], ["root-infra"]

        def suite(clone, env, stdin, log):
            res = fake(clone, env, stdin, log)
            on_main = fake.calls[-1] == fake.head
            tag, ident = ("base", self.BASE_ID) if on_main else ("cand", self.CAND_ID)
            self._log(Path(clone), tag, ident)
            return res

        res, _ = w.run(suite=suite)
        self.assertEqual(res.verdict, "red", res)
        self.assertEqual(len(fake.calls), 2, "基線與候選各跑一次全套（同一個 clone）")
        self.assertIn(f"failed_tests={self.CAND_ID}", res.line)
        self.assertIn("failed_count=1", res.line)
        self.assertNotIn(self.BASE_ID, res.line)
        folder = next((w.home / "autopilot").glob("failure-evidence-*"))
        self.assertTrue((folder / "baseline-last_failure_base_T.log").is_file())


class RedMergeKeepsEvidenceE2ETest(unittest.TestCase):
    """E2E：真 `run_prepush`（真 Git Bash 子行程）＋真 clone；home 與暫存目錄皆拋棄式。"""

    @classmethod
    def setUpClass(cls) -> None:
        if cr.find_bash() is None:
            raise unittest.SkipTest("TOOL-ABSENCE：缺 Git Bash")

    def _merge_red(self):
        w = World(self)
        _write(w.main, "tools/git-hooks/pre-push", _RED_HOOK)
        _git(w.main, "add", "-A")
        _git(w.main, "commit", "-q", "-m", "red hook")
        wt = w.agent()
        w.commit(wt, {"RED": "1\n"}, "agent makes it red")
        res = mg.merge(
            "worktree-agent-x",
            main=w.main,
            home=w.home,
            venv_src=w.venv,
            tmp_root=w.tmp,
            prove=lambda c, e: (True, []),
            verify_env=lambda m, c, e: [],
            base_env={"PATH": os.environ.get("PATH", "")},
            same_volume=True,
            objects=0,
        )
        return w, res

    def test_red_line_names_the_failed_test_and_evidence_outlives_the_clone(self) -> None:
        w, res = self._merge_red()
        self.assertEqual(res.verdict, "red", res)
        self.assertIn(f"failed_tests={FAILED_ID}", res.line)
        self.assertIn("failed_count=1", res.line)
        self.assertEqual([p.name for p in w.tmp.iterdir()], [], "clone 已收掉")
        folders = sorted((w.home / "autopilot").glob("failure-evidence-*"))
        self.assertEqual(len(folders), 1, folders)
        self.assertIn(f"evidence={folders[0].as_posix()}", res.line)
        kept = (folders[0] / "last_failure_abc1234_T.log").read_text(encoding="utf-8")
        self.assertIn(FAILED_ID, kept)
        suite_logs = [p.name for p in folders[0].glob("suite-*.log")]
        self.assertEqual(len(suite_logs), 1, suite_logs)
        end = [r for r in outcome.read_trace(w.home) if r.get("step") == "end"][-1]
        self.assertEqual(end["failed_tests"], FAILED_ID)


class ContainerLegTailKeptTest(unittest.TestCase):
    """OI-20261216-010：容器腿判紅（observe 也算）時完整尾段落檔、末行／末筆帶指向鍵。"""

    def _run(self, leg):
        w = World(self)
        w.commit(w.agent(), {"agent.txt": "x\n"}, "agent work")
        res, _ = w.run(linux_leg=leg)
        return w, res

    def test_observe_red_writes_tail_file_and_points_to_it(self) -> None:
        from lib.autopilot import linuxleg  # noqa: PLC0415

        def red(_c, _b, _t):
            return linuxleg.LegResult("red", mode="observe", files=2, tail="FAIL: a.B.test_x\nboom")

        w, res = self._run(red)
        self.assertEqual(res.verdict, "ok", res)
        files = list((w.home / "autopilot").glob("failure-evidence-*/linux_leg_tail_*.log"))
        self.assertEqual(len(files), 1, files)
        self.assertIn("FAIL: a.B.test_x", files[0].read_text(encoding="utf-8"))
        self.assertIn(f"linux_tail={files[0].as_posix()}", res.line)
        end = [r for r in outcome.read_trace(w.home) if r.get("step") == "end"][-1]
        self.assertEqual(end["linux_tail"], files[0].as_posix())

    def test_ok_and_skip_write_nothing(self) -> None:
        from lib.autopilot import linuxleg  # noqa: PLC0415

        for leg in (
            linuxleg.LegResult("ok", tail="Ran 3 tests\nOK"),
            linuxleg.LegResult("skip", reason="no_docker", tail="x"),
        ):
            w, res = self._run(lambda _c, _b, _t, leg=leg: leg)
            self.assertNotIn("_tail=", res.line)
            self.assertEqual(list((w.home / "autopilot").glob("failure-evidence-*")), [])

    def test_container_bundle_keeps_each_red_leg_under_its_own_name(self) -> None:
        from lib.autopilot import container_legs, linuxleg  # noqa: PLC0415

        legs = [linuxleg.LegResult("red", tail="L"),
                linuxleg.LegResult("red", name="backend", tail="B")]
        bundle = container_legs.ContainerLegsResult(legs)
        with tempfile.TemporaryDirectory() as td:
            got = fe.preserve_leg_tails(bundle, Path(td), "S")
            self.assertEqual(sorted(got), ["backend_tail", "linux_tail"])
            self.assertEqual(Path(got["backend_tail"]).read_text(encoding="utf-8"), "B\n")


if __name__ == "__main__":
    unittest.main()
