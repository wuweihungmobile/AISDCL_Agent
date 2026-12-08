"""CI 紅的失敗擷取與成因分類的行為鎖（REQ-AP-CI-03；TCS-Autopilot §9.1 AC-CI-03a／b／f／g／i）。

受測模組：`tools/lib/ciwait/failures.py`（逐 job 擷取、schema）、`tools/lib/ciwait/classify.py`
（七值封閉類別與有序規則）、`tools/lib/failure_patterns.py`（失敗名 regex 單一家）、
`tools/lib/autopilot/failure_evidence.py`（改 import 它）。
意圖：把「讀 CI log 找原因」做成機械步驟，且判不出就老實標 `unknown`、讀不到就標 `extract=failed`，
不猜、不吞；真 log 夾具取自 be02a8ed 三條 workflow 的 `gh run view --log-failed`（唯讀）。
"""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "tests"))

import _ciwait_replay as rp  # noqa: E402

from lib import failure_patterns  # noqa: E402
from lib.autopilot import failure_evidence  # noqa: E402
from lib.ciwait import classify, failures  # noqa: E402

_HEADER = re.compile(r"===== (?:FAIL|ERROR): (\S+) =====")


def _headers(blob: str) -> list[str]:
    return list(dict.fromkeys(_HEADER.findall(blob)))


class RealLogFixtureTest(unittest.TestCase):
    """AC-CI-03a：be02a8ed 真 log ⇒ 失敗測試名與夾具內 `===== FAIL/ERROR:` 標頭逐一相等，
    類別＝凍結值。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.gh = rp.Be02Gh()
        cls.flows = failures.collect(cls.gh.runs(), cls.gh)
        cls.expected = rp.load("expected.json")["be02a8ed"]

    def test_failed_test_names_equal_the_headers_inside_each_real_log(self) -> None:
        for wf in self.flows:
            for job in wf.jobs:
                if job.extract != "ok":
                    continue
                raw = self.gh(["gh", "run", "view", "--job", str(job.job_id), "--log-failed"])[1]
                self.assertEqual(job.failed_tests, _headers(raw), (wf.name, job.name))
                self.assertEqual(len(job.failed_tests),
                                 self.expected["jobs"][str(job.job_id)]["failed_count"])

    def test_categories_match_the_frozen_expectation(self) -> None:
        got_jobs = {str(j.job_id): j.category for wf in self.flows for j in wf.jobs
                    if j.extract == "ok"}
        want_jobs = {k: v["category"] for k, v in self.expected["jobs"].items()}
        self.assertEqual(got_jobs, want_jobs)
        self.assertEqual({wf.name: wf.category for wf in self.flows},
                         self.expected["workflows"])
        self.assertEqual(failures.overall_category(self.flows), self.expected["overall"])
        for wf in self.flows:
            self.assertIn(wf.category, ("platform", "env-missing"), "真 log 不得被猜成 regression")

    def test_env_missing_is_recognised_from_the_real_chinese_message(self) -> None:
        """真 log 的缺 `.venv` 載具字樣是中文『載具不存在』：初稿英文 regex 認不得，
        會誤判 regression。"""
        win = next(wf for wf in self.flows if wf.name == "windows-compat-ci")
        self.assertEqual(win.category, "env-missing")
        self.assertIn("載具不存在", "\n".join(win.jobs[0].tail + [win.jobs[0].evidence]))

    def test_report_is_schema_valid_and_tails_are_bounded(self) -> None:
        from datetime import UTC, datetime
        rep = failures.build_report(sha=rp.SHA_BE02, branch="main", overall="fail",
                                    flows=self.flows, reruns=[],
                                    now=datetime(2026, 12, 9, tzinfo=UTC))
        self.assertEqual(failures.validate_report(rep), [])
        for wf in rep["workflows"]:
            for job in wf["jobs"]:
                self.assertLessEqual(len(job["tail"]), failures.TAIL_LINES)


class ShardedJobsTest(unittest.TestCase):
    """AC-CI-03i：分片 job 逐 job 抓 log——各片抽自己的失敗名、不串片、不漏片。"""

    def test_each_failed_shard_keeps_only_its_own_failures(self) -> None:
        gh = rp.Be02Gh()
        macos = next(wf for wf in failures.collect(gh.runs(), gh) if wf.name == "macos-compat-ci")
        shards = {j.name.rsplit("(", 1)[1]: j for j in macos.jobs if j.extract == "ok"}
        self.assertEqual(sorted(shards), ["2)", "4)"], "兩片紅的分片都在，綠片不入列")
        a, b = shards["2)"].failed_tests, shards["4)"].failed_tests
        self.assertTrue(a and b)
        self.assertFalse(set(a) & set(b), "兩片失敗名不得串片")
        self.assertTrue(all("selfimproving_backtest" in t for t in b))
        self.assertFalse(any("selfimproving_backtest" in t for t in a))
        for job in macos.jobs:
            self.assertNotIn(job.conclusion, ("success", "skipped"))

    def test_a_job_without_steps_is_listed_but_never_log_fetched(self) -> None:
        """macOS 彙總 job 零步驟被取消（容量形態）：列入、extract=none、不呼叫 gh 讀 log。"""
        gh = rp.Be02Gh()
        macos = next(wf for wf in failures.collect(gh.runs(), gh) if wf.name == "macos-compat-ci")
        cancelled = next(j for j in macos.jobs if j.conclusion == "cancelled")
        self.assertEqual(cancelled.extract, "none")
        asked = [c[4] for c in gh.calls if c[:4] == ["gh", "run", "view", "--job"]]
        self.assertNotIn(str(cancelled.job_id), asked)


class ExtractFailureStillOpensTest(unittest.TestCase):
    """AC-CI-03g（本模組半邊）：擷取失敗 ⇒ `extract=failed`、類別 `unknown`，報告照樣產出，
    讓上游仍能立案（診斷失敗不得變成不立案的理由）。立案本身的接線屬 `autopilot/cifail`。"""

    def test_log_fetch_failure_is_loud_and_downgrades_to_unknown(self) -> None:
        gh = rp.Be02Gh(log_rc=1)
        flows = failures.collect(gh.runs(), gh)
        jobs = [j for wf in flows for j in wf.jobs if j.conclusion == "failure"]
        self.assertTrue(jobs)
        self.assertTrue(all(j.extract == "failed" and j.category == "unknown"
                            and j.failed_tests == [] for j in jobs))
        self.assertTrue(all(wf.category == "unknown" for wf in flows))
        self.assertEqual(failures.overall_category(flows), "unknown")

    def test_job_list_failure_is_loud_too(self) -> None:
        def run(argv):
            return 1, "", "HTTP 502"
        flows = failures.collect({"w": {"databaseId": 7, "status": "completed",
                                        "conclusion": "failure", "attempt": 1}}, run)
        self.assertEqual(flows[0].jobs[0].extract, "failed")
        self.assertEqual(flows[0].category, "unknown")


class ClosedCategoryTest(unittest.TestCase):
    """AC-CI-03b：類別恆在七值閉集；無命中 ⇒ unknown；regression 須同名測試在 ≥2 條 workflow 皆紅；
    flaky 不由 classify 回傳。"""

    SAMPLES = [
        "", "random text", "AssertionError: 1 != 2", "MAX_PATH 262", "ModuleNotFoundError: x",
        "棘輪 重釘", "flaky retry passed", "WinError 206", "command not found: x",
        "===== FAIL: t.A.b =====\nAssertionError",
    ]

    def test_result_is_always_inside_the_seven_value_set(self) -> None:
        for text in self.SAMPLES:
            for tests in ([], ["t.A.b"]):
                for cross in ((), ("t.A.b",)):
                    got = classify.classify_job(text, tests, cross)
                    self.assertIn(got, classify.CATEGORIES, (text, tests, cross))
                    self.assertNotEqual(got, "flaky", "flaky 只由普查／OIR 事後標註")

    def test_no_rule_hit_is_unknown_not_a_guess(self) -> None:
        self.assertEqual(classify.classify_job("nothing recognisable", []), "unknown")
        self.assertEqual(classify.classify_job("AssertionError", ["t.A.b"]), "unknown")

    def test_regression_needs_the_same_test_red_in_two_workflows(self) -> None:
        text = "===== FAIL: t.A.b =====\nAssertionError: 1 != 2"
        self.assertEqual(classify.classify_job(text, ["t.A.b"], cross_workflow=()), "unknown")
        self.assertEqual(classify.classify_job(text, ["t.A.b"], cross_workflow=("t.A.b",)),
                         "regression")
        names = classify.cross_workflow_names({"w1": ["t.A.b", "x"], "w2": ["t.A.b"], "w3": ["x"]})
        self.assertEqual(names, frozenset({"t.A.b", "x"}))
        self.assertEqual(classify.cross_workflow_names({"w1": ["a", "a"]}), frozenset())

    def test_rule_order_and_capacity_priority(self) -> None:
        both = "MAX_PATH ratchet MIN_TESTS"
        self.assertEqual(classify.classify_job(both, []), "ratchet", "ratchet 先於 platform")
        self.assertEqual(classify.classify_job("ratchet", [], capacity=True), "cloud-capacity")
        self.assertEqual([c for c, _f in classify.RULES],
                         ["ratchet", "env-missing", "platform", "regression"])

    def test_overall_follows_the_documented_priority(self) -> None:
        self.assertIsNone(classify.overall([]))
        self.assertEqual(classify.overall(["platform", "platform"]), "platform")
        self.assertEqual(classify.overall(["cloud-capacity", "unknown", "env-missing"]),
                         "env-missing")
        self.assertEqual(classify.overall(["platform", "regression", "ratchet"]), "regression")
        self.assertEqual(classify.overall(["flaky", "cloud-capacity"]), "flaky")

    def test_oir_ledger_category_set_mirrors_classify(self) -> None:
        """七值在 `ciwait/classify.py` 與 `openitems/ledger.py` 各一份（套件間不互相 import），
        對照鎖：任一邊增刪改序即紅，否則 ci_wait 產出的類別會被 OIR 形狀驗證拒絕。"""
        from lib.openitems import ledger  # noqa: PLC0415

        seven = ("platform", "env-missing", "ratchet", "flaky", "cloud-capacity", "regression",
                 "unknown")
        self.assertEqual(classify.CATEGORIES, seven, "TCS §9.0(b) 定義序")
        self.assertEqual(ledger.CI_CATEGORIES, classify.CATEGORIES)
        self.assertEqual(set(classify.PRIORITY), set(classify.CATEGORIES))


class FailurePatternsSingleHomeTest(unittest.TestCase):
    """AC-CI-03f：失敗名 regex 只住 `failure_patterns.py`；兩個消費端皆 import 它；
    搬出後行為相同。"""

    def _py_files(self):
        for base in (_REPO / "tools" / "lib", _REPO / "tools"):
            yield from (p for p in base.rglob("*.py") if "tests" not in p.parts)

    def test_no_other_file_defines_the_patterns(self) -> None:
        home = _REPO / "tools" / "lib" / "failure_patterns.py"
        for path in set(self._py_files()):
            if path == home:
                continue
            src = path.read_text(encoding="utf-8")
            self.assertNotIn("UNITTEST_HEADER", src.replace("failure_patterns", ""), path)
            for needle in ("PYTEST_SUMMARY", "===== (?:FAIL"):
                self.assertEqual([], [ln for ln in src.splitlines() if needle in ln], path)

    def test_both_consumers_import_the_single_home(self) -> None:
        for rel in ("tools/lib/autopilot/failure_evidence.py", "tools/lib/ciwait/failures.py"):
            tree = ast.parse((_REPO / rel).read_text(encoding="utf-8"))
            mods = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
            self.assertIn("lib.failure_patterns", mods, rel)

    def test_extract_is_byte_identical_after_the_move(self) -> None:
        text = ("===== FAIL: a.B.c =====\nx\n===== ERROR: a.B.d =====\n"
                "===== UNEXPECTED SUCCESS: a.B.e =====\nFAILED tests/x.py::t\n"
                "ERROR tests/y.py::u\n===== FAIL: a.B.c =====\n== FAIL: no ==\n")
        want = ["a.B.c", "a.B.d", "a.B.e", "tests/x.py::t", "tests/y.py::u"]
        self.assertEqual(failure_patterns.extract_failed_tests(text), want)
        self.assertIs(failure_evidence.extract_failed_tests,
                      failure_patterns.extract_failed_tests)


if __name__ == "__main__":
    unittest.main()
