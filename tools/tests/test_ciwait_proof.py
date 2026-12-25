"""原失敗測試真的跑過才算修好（`ciwait/proof.py`、`rooted.py`）；綠 run 裡的紅 job 入板
（`hidden.py`）。"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sys
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import B  # noqa: E402
from test_ciwait_evidence import FIX, LOG, NOW, RED, Gh, fact, job  # noqa: E402
from test_ciwait_recheck import World, at, green  # noqa: E402
from test_ciwait_tick import NOW as TICK_NOW  # noqa: E402
from test_ciwait_tick import Hub, go, items, row  # noqa: E402

from lib import parallel_shard  # noqa: E402
from lib.ciwait import actuate, evidence, gate, local, proof  # noqa: E402
from lib.ciwait.model import HIDDEN, ReadError, State  # noqa: E402
from lib.failure_patterns import extract_failed_tests, named_results  # noqa: E402

TESTS = "tools/" + "tests/"
PATH, NAME = TESTS + "test_x.py", "test_x.T.test_one"
SOURCE = ("class T:\n    def test_one(self):\n        pass\n\n"
          "    def test_two(self):\n        pass\n")
MODULE_LOG = "[progress] 3/9 test_x rc=0 1.0s\n"
#: 根層跑測工具在 CI 上逐支印通過的測試（`parallel_shard`）。
NAMED_LOG = MODULE_LOG + f"PASSED {NAME}\n"


class TestDeclaredLine(unittest.TestCase):
    def test_windows_line_endings_declare_the_same_fix(self):
        """提交 d0759faa 帶 `CI-Fix: #136`、行尾 CRLF：合入認得、雲端守護認不得，修好了還擋著收工。"""
        for text, want in (("修\n\nCI-Fix: #136\n\nCo", {136: {}}),
                           ("CI-Fix: #7 舊 名 => a.yml:新 名\nx", {7: {"舊 名": "a.yml:新 名"}}),
                           ("修 CI-Fix: #9 不算", {})):
            with self.subTest(text):
                self.assertEqual(proof.declared(text), want)
                self.assertEqual(proof.declared(text.replace("\n", "\r\n")), want)


class TestTheTestReallyRan(unittest.TestCase):
    """S9 P1-3：`tools/lib/ciwait/proof.py` 只收綠 run 逐支寫出「原失敗測試通過」；推論（模組綠、
    skip 清單沒有它）一律不收。"""
    PYTEST, PYPATH = "tests/test_x.py::T::test_one[a]", "AutoClaude/tests/test_x.py"

    def ask(self, name=NAME, log=NAMED_LOG, now_source=SOURCE, path=PATH):
        gh = Gh()
        gh.files = {(path, RED): SOURCE}
        if now_source is not None:
            gh.files[(path, FIX)] = now_source
        gh.logs[21] = log
        return proof.check((name,), RED, FIX, [job(21, conclusion="success")], run=gh)

    def test_the_log_names_it_as_passed(self):
        for log in (NAMED_LOG, f"test_one ({NAME}) ... ok\n", f"{NAME} PASSED\n".replace(
                NAME, self.PYTEST)):
            name = self.PYTEST if "::" in log else NAME
            self.assertEqual(self.ask(name, log, now_source=None).word, proof.PROVEN, log)
        for line in (f"PASSED {self.PYTEST}", f"[gw1] [ 9%] PASSED {self.PYTEST}"):
            self.assertEqual(self.ask(self.PYTEST, line + "\n").word, proof.PROVEN, line)

    def test_a_unittest_that_did_not_pass_is_never_proof(self):
        """預期失敗、整類或整個模組略過、模組層綠：job 都會綠。"""
        for tail, word in (
                ("", proof.UNPROVEN), ("OK (expected failures=1)\n", proof.UNPROVEN),
                (f"test_one ({NAME}) ... expected failure\n", proof.SKIPPED),
                (f"test_one ({NAME}) ... unexpected success\n", proof.SKIPPED),
                (f"test_one ({NAME}) ... skipped 'x'\n", proof.SKIPPED),
                ("setUpClass (test_x.T) ... skipped 'x'\n", proof.SKIPPED),
                ("setUpModule (test_x) ... skipped 'x'\n", proof.SKIPPED),
                ("   - [已標籤 [TOOL-ABSENCE]] setUpClass (test_x.T)\n", proof.SKIPPED),
                (f"   - [未標籤] {NAME}\n", proof.SKIPPED),
                (f"PASSED {NAME}_more\n", proof.UNPROVEN)):
            self.assertEqual(self.ask(log=MODULE_LOG + tail).word, word, tail)

    def test_a_pytest_that_did_not_pass_is_never_proof(self):
        """xfail、`--deselect`、少跑一個檔、整檔略過：通過數照樣好看。"""
        for log, word in (
                ("10 passed in 1.0s\n", proof.UNPROVEN),
                ("10 passed, 1 xfailed in 1.0s\n", proof.UNPROVEN),
                ("10 passed, 1 deselected in 1.0s\n", proof.UNPROVEN),
                ("SKIPPED [1] tests/test_x.py:5: no\n5 passed, 1 skipped in 1.0s\n",
                 proof.UNPROVEN),
                (f"XFAIL {self.PYTEST} - why\n", proof.SKIPPED),
                (f"XPASS {self.PYTEST}\n", proof.SKIPPED),
                (f"{self.PYTEST} SKIPPED (no) [ 5%]\n", proof.SKIPPED),
                ("PASSED tests/test_x.py::T::test_one[ab]\n", proof.UNPROVEN)):
            self.assertEqual(self.ask(self.PYTEST, log, path=self.PYPATH).word, word, log)

    def test_one_bad_result_beats_any_pass(self):
        for bad in (f"FAILED {NAME} - x\n", f"   - [未標籤] {NAME}\n"):
            self.assertEqual(self.ask(log=NAMED_LOG + bad).word, proof.SKIPPED, bad)

    def test_a_deleted_test_is_named_as_gone(self):
        gone = SOURCE.replace("test_one", "test_renamed")
        for source in (gone, None):
            self.assertEqual(self.ask(log=MODULE_LOG, now_source=source).word, proof.GONE)

    def test_a_module_that_could_not_load_is_proven_by_any_test_in_it(self):
        """`_FailedTest`、`shard_crash` 是佔位名，綠 run 不會有它；看那個模組有沒有測試真的通過。"""
        for name in ("unittest.loader._FailedTest.test_x", "shard_crash::test_x",
                     "shard_crash::test_x.T"):
            self.assertEqual(self.ask(name).word, proof.PROVEN, name)
            self.assertNotEqual(self.ask(name, MODULE_LOG).word, proof.PROVEN, name)
            self.assertNotEqual(self.ask(name, NAMED_LOG.replace("test_x.", "test_xy.")).word,
                                proof.PROVEN, name)

    def test_what_compare_cannot_show_is_read_file_by_file(self):
        """S32 P1-2：動過哪些檔看不全（綠的不是紅的後代、提交查不到）就逐檔看，不得當成沒動過；讀不
        到 GitHub 是讀不到，不算看不全。"""
        gh = Gh()
        gh.files = {(PATH, RED): SOURCE, (PATH, FIX): SOURCE.split("    def test_two")[0]}
        gh.logs[21] = NAMED_LOG

        def ask(run):
            return proof.check(("unittest.loader._FailedTest.test_x",), RED, FIX,
                               [job(21, conclusion="success")], run=run)

        for status, kind in (("diverged", "lost"), ("behind", "lost"), ("ahead", "")):
            gh.compare = {(RED, FIX): status}
            self.assertEqual(ask(gh).kind, kind, status)
        gone = ask(lambda argv: (1, "", "gh: Not Found (HTTP 404)") if "compare/" in argv[-1]
                   else gh(argv))
        self.assertEqual(gone.kind, "lost")
        gh.fail = "compare/"
        with self.assertRaises(ReadError):
            ask(gh)

    def test_a_name_cut_at_a_space_needs_every_variant_green(self):
        """舊程式把 `test_p[a b]` 記成 `test_p[a`：同開頭的每一支都要通過。"""
        cut = "tests/t.py::test_p[a"
        both = "PASSED tests/t.py::test_p[a b]\n{} tests/t.py::test_p[a c]\n"
        self.assertEqual(self.ask(cut, both.format("PASSED")).word, proof.PROVEN)
        self.assertEqual(self.ask(cut, both.format("XFAIL")).word, proof.SKIPPED)

    def test_an_expired_log_or_unknown_tool_is_unproven_not_passed(self):
        self.assertEqual(self.ask(log=410).word, proof.UNPROVEN)
        got = self.ask("ResearchApiIT.AT_1", "BUILD SUCCESSFUL\n")
        self.assertEqual(got.word, proof.UNPROVEN)
        self.assertTrue(got.why)
        self.assertEqual(proof.check((), RED, FIX, [], run=Gh()).word, "")

    def test_red_names_survive_subtests_and_parameters(self):
        """S2 P2：總結行不是測試名；subTest、帶空白的參數要收得到完整的那一支。"""
        self.assertEqual(extract_failed_tests("FAILED (failures=1)\nFAILED (errors=2)\n"), [])
        text = (f"===== FAIL: {NAME} (n=1) =====\n===== ERROR: {NAME} [why] (n=2) =====\n"
                "===== ERROR: setUpClass (test_x.T) =====\n"
                "FAILED tests/t.py::test_p[a b] - assert [1] == [2]\n")
        self.assertEqual(extract_failed_tests(text), [NAME, "tests/t.py::test_p[a b]"])


class TestFixProofNeedsTheTest(unittest.TestCase):
    def fix(self, log=NAMED_LOG, source=SOURCE):
        gh = Gh()
        gh.jobs = {(1, 1): [job(11)], (2, 1): [job(21, conclusion="success")]}
        gh.logs = {11: LOG, 21: log}
        gh.compare = {(RED, FIX): "ahead", (FIX, "main"): "ahead"}
        gh.files = {(PATH, RED): SOURCE, (PATH, FIX): source}
        runs = [fact(age=2.0), fact(2, "success", sha=FIX, age=1.0)]
        return evidence.collect(runs[0], runs, None, run=gh).fix

    def test_deleting_or_skipping_the_test_does_not_close_the_red(self):
        self.assertEqual(self.fix().tests, proof.PROVEN)
        self.assertIsNone(self.fix(log="ok\n"), "看不出來＝證明不了，不算修好")
        self.assertIsNone(self.fix(log=MODULE_LOG), "模組綠、沒有逐支列名")
        self.assertIsNone(self.fix(log=MODULE_LOG, source="class T:\n    pass\n"))
        self.assertIsNone(self.fix(log=f"{MODULE_LOG}SKIPPED {NAME}\n"))


    def test_the_gap_is_kept_and_a_red_past_thirty_days_is_only_labelled(self):
        def ask(now):
            gh = Gh()
            gh.jobs = {(1, 1): [job(11)], (2, 1): [job(21, conclusion="success")]}
            gh.logs = {11: LOG, 21: "ok\n"}
            gh.compare = {(RED, FIX): "ahead", (FIX, "main"): "ahead"}
            gh.files = {(PATH, RED): SOURCE, (PATH, FIX): SOURCE}
            runs = [fact(age=2.0), fact(2, "success", sha=FIX, age=1.0)]
            return evidence.collect(runs[0], runs, None, run=gh, now=now)
        young, old = ask(NOW), ask(NOW + timedelta(days=28))
        self.assertIsNone(young.fix)
        self.assertIn("run 2 同 job 綠，但", young.fix_gap)
        self.assertEqual((old.fix.tests, old.fix_gap), (proof.UNPROVEN, ""))


class TestRedWithoutATestName(unittest.TestCase):
    """建置失敗、逾時：沒有測試可對，看紅到綠之間的提交跟它有沒有關係。"""
    BUILD = "Execution failed for task ':compileJava'.\nsrc/main/java/Foo.java:3: error\n"

    def ask(self, changed=(), commits=(), log=BUILD, issue=7, note=None):
        gh = Gh()
        gh.jobs = {(1, 1): [job(11)], (2, 1): [job(21, conclusion="success")]}
        gh.logs = {11: log + "##[error]x\n", 21: "ok\n"}
        gh.compare = {(RED, FIX): "ahead", (FIX, "main"): "ahead"}
        gh.changed, gh.commits = list(changed), list(commits)
        gh.annotations[11] = [{"message": note}] if note else []
        runs = [fact(age=2.0), fact(2, "success", sha=FIX, age=1.0)]
        prior = evidence.collect(runs[0], runs[:1], None, run=gh)
        return evidence.refresh(runs[0], runs, replace(prior, issue=issue), run=gh)

    def test_an_unrelated_commit_with_a_lucky_green_is_not_a_fix(self):
        for changed in ((), ("README.md", "docs/a.md"), ("src/main/java/Food.java",)):
            got = self.ask(changed, [("d" * 40, "docs", ["README.md"])])
            self.assertIsNone(got.fix, changed)
            self.assertIn("沒有測試名", got.fix_gap)

    def test_touching_the_named_file_or_the_workflow_counts(self):
        for path in ("backend/src/main/java/Foo.java", ".github/workflows/ci.yml"):
            self.assertEqual(self.ask((path,)).fix.tests, f"touched:{path}")
        self.assertIsNone(self.ask(("a/README.md",), log="see README.md\n").fix, "到處都有的檔名")

    def test_a_declared_fix_counts_only_for_this_group_and_only_with_code(self):
        said = "fix\n\nCI-Fix: #7"
        self.assertEqual(self.ask(commits=[("d" * 40, said, ["a.py"])]).fix.tests,
                         f"declared:{'d' * 12}")
        self.assertIsNone(self.ask(commits=[("d" * 40, said, ["README.md"])]).fix)
        self.assertIsNone(self.ask(commits=[("d" * 40, said, ["a.py"])], issue=8).fix)

    def test_a_timeout_follows_the_same_rule_but_a_lost_machine_needs_no_code(self):
        note = "The job has exceeded the maximum execution time of 20m0s"
        self.assertEqual(self.ask(note=note).category, "timeout")
        self.assertIsNone(self.ask(note=note).fix)
        gh = Gh()
        gh.jobs = {(1, 1): [job(11, conclusion="cancelled")], (2, 1): [job(21, "unit", "success")]}
        gh.compare = {(RED, FIX): "ahead", (FIX, "main"): "ahead"}
        runs = [fact(conclusion="cancelled", age=2.0), fact(2, "success", sha=FIX, age=1.0)]
        self.assertEqual(evidence.collect(runs[0], runs, None, run=gh).fix.tests, "no-code")


class TestLinesThatOnlyLookLikeResults(unittest.TestCase):
    def test_a_captured_log_line_is_not_a_test_and_never_crashes_the_guard(self):
        """pytest 附的程式記錄長 `ERROR    <記錄器>:<檔>:<行> <訊息>`：抽不到名字時以前整趟當掉。"""
        said = ["ERROR    root:a.py:3 boom", "FAILED  [ 50%]", "SKIPPED [2] a.py:3: why",
                "ERROR a.py::t_x - boom"]
        self.assertEqual(named_results(said), {"a.py::t_x": {"ERROR"}})


    def test_two_versions_in_one_job_do_not_vouch_for_each_other(self):
        """S19 P2-1：SDD 兩版在同一支 job 先後跑、測試同名。LATEST 標略過，凍結版的通過不算數。"""
        one = "tools/x/test_a.py::test_x"
        red_log = f"[test-scope] V1/\nPASSED {one}\n[test-scope] V2/\nFAILED {one} - boom"
        self.assertEqual(extract_failed_tests(red_log, job_log=True), [f"V2/{one}"])
        said = named_results(red_log.replace("FAILED", "SKIPPED").splitlines())
        self.assertEqual(said, {f"V1/{one}": {"PASSED"}, f"V2/{one}": {"SKIPPED"}})
        after = f"[test-scope] V2/\n##[group]Run x\nPASSED {one}"
        self.assertEqual(list(named_results(after.splitlines())), [one], "下一個步驟就歸零")
        script = (_HERE.parents[1] / "AISDLC_SDD/scripts/ci-gate.sh").read_text(encoding="utf-8")
        before, _rest = script.split('"$PY" -m pytest tools/fsm_runtime/tests/', 1)
        self.assertIn('echo "[test-scope] ${VER}/"', before[-300:])

    def test_pytest_text_quoted_by_a_failing_root_test_is_not_a_test(self):
        text = ("##[group]Run python run_root\n===== FAIL: test_x.T.test_one =====\n"
                "FAILED test_case.py::test_no - assert False\n"
                "##[group]Run python -m pytest\nFAILED tests/test_b.py::test_z - boom")
        self.assertEqual(extract_failed_tests(text, job_log=True),
                         ["test_x.T.test_one", "tests/test_b.py::test_z"])
        self.assertEqual(len(extract_failed_tests(text)), 3, "本機合在一起的輸出照舊全收")


class TestTheRootRunnerListsWhatPassed(unittest.TestCase):
    """根層跑測工具：只有真的通過的才列名（真子行程那條路在跑測工具自己的測試檔）。"""

    def test_only_a_real_pass_is_listed_and_the_guard_can_read_it(self):
        class T(unittest.TestCase):
            def test_ok(self):
                with self.subTest(n=1):
                    self.assertTrue(True)

            def test_part_skipped(self):
                with self.subTest(n=1):
                    self.skipTest("x")

            @unittest.expectedFailure
            def test_expected(self):
                self.fail("還是壞的")

            @unittest.skipIf(True, "x")
            def test_skipped(self):
                self.fail("沒跑")

        class Whole(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise unittest.SkipTest("整類沒跑")

            def test_never(self):
                self.fail("沒跑")

        load = unittest.defaultTestLoader.loadTestsFromTestCase
        for where, want in (("true", [T("test_ok").id()]), ("", [])):
            said = io.StringIO()
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": where}), \
                    contextlib.redirect_stdout(said):
                got = unittest.TextTestRunner(
                    stream=io.StringIO(), resultclass=parallel_shard.NamedResult).run(
                        unittest.TestSuite([load(T), load(Whole)]))
            self.assertTrue(got.wasSuccessful(), "job 是綠的")
            self.assertEqual(list(named_results(said.getvalue().splitlines())), want)


class TestGradleNames(unittest.TestCase):
    """AgentConsole backend：綠 run 也逐支印結果（`build.gradle.kts` 的 `testLogging`）。"""
    NAME = "ResearchApiIT.AT_1_逾時會重試"

    def word(self, log):
        return proof.check((self.NAME,), RED, FIX, [job(21)], run=self.gh(log)).word

    def gh(self, log):
        gh = Gh()
        gh.logs[21] = log
        return gh

    def test_red_and_green_lines_give_the_same_name(self):
        line = "ResearchApiIT > AT_1_逾時會重試() "
        self.assertEqual(extract_failed_tests(line + "FAILED"), [self.NAME])
        self.assertEqual(self.word(line + "PASSED\n"), proof.PROVEN)
        self.assertEqual(self.word(line + "SKIPPED\n"), proof.SKIPPED)
        self.assertEqual(self.word("ResearchApiIT > AT_1_逾時會重試2() PASSED\n"), proof.UNPROVEN)

    def test_the_tools_that_hide_names_were_told_to_print_them(self):
        """拿掉任一行，這兩支 job 的紅就永遠只能靠人判定。"""
        root = _HERE.parents[1]
        gradle = (root / "AgentConsole/backend/build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('testLogging { events("passed", "skipped", "failed") }', gradle)
        flow = (root / ".github/workflows/agentconsole-ci.yml").read_text(encoding="utf-8")
        self.assertIn("python -m pytest -q -rsfExXp ", flow)


class TestCancelledByHandIsNotCapacity(unittest.TestCase):
    def test_our_own_cancel_inside_the_fifteen_minute_window(self):
        """S2：51327656968 是我們帳號取消的，卻被記成沒機器。"""
        made = NOW - timedelta(hours=1)
        dead = job(11, "mac", "cancelled", steps=(), runner_name="",
                   created_at=made.isoformat(), completed_at=(
                       made + timedelta(minutes=15)).isoformat(), head_branch="main", head_sha=RED)
        for note, want in ((None, "cloud-capacity"),
                           ("The run was canceled by @someone.", "cancelled")):
            gh = Gh()
            gh.jobs[(1, 1)] = [{**dead, "runner_name": ""}]
            gh.annotations[11] = [{"message": note}] if note else []
            got = evidence.collect(fact(conclusion="cancelled"), [fact()], None, run=gh)
            self.assertEqual(got.category, want, note)


class Named(World):
    """紅的 log 有測試名；`green_log` 是綠 run 的 log（沒給就是什麼測試都沒列）。"""

    def _rest(self, argv):
        path = argv[-1]
        if path.endswith("/logs"):
            rid = int(path.split("/jobs/")[1].split("/")[0]) // 10
            red = next(r for r in self.rows if r["id"] == rid)["conclusion"] != "success"
            return 0, LOG if red else self.green_log or "nothing\n", ""
        if f"/contents/{TESTS}" in path:
            return 0, json.dumps({"content": base64.b64encode(SOURCE.encode()).decode()}), ""
        return super()._rest(argv)


class TestRootedNeedsTheTest(unittest.TestCase):
    def say(self, text, green_log="nothing\n", touched=("src/fix.py",), hub_type=Named):
        hub = hub_type(row(1, age_h=900, attempt=2, sha="a" * 40), green(sha="c" * 40, age_h=100))
        hub.line = ["a" * 40, "c" * 40]
        hub.green_log, hub.touched = green_log, touched
        hub.rows[1]["conclusion"] = "failure"  # 首趟先立群，再讓綠出現（不然直接有修復證明）
        hub.rows = hub.rows[:1]
        go(hub)
        hub.rows.append(green(sha="c" * 40, age_h=100))
        number = hub.defects()[0]["number"]
        members = B.defect_groups(B.load(hub).items)[str(number)]
        return hub, actuate.set_verdict(number, "rooted", text, members=members, run=hub, now=at(1))

    def test_a_green_job_alone_is_refused_and_says_what_is_missing(self):
        """S2：指一支只改 README 的提交、同 job 剛好綠 ⇒ 以前收下。"""
        _hub, (rc, line) = self.say("c" * 40)
        self.assertEqual(rc, 1, line)
        for word in ("test-not-proven", NAME, "run=", "CI-Fix"):
            self.assertIn(word, line)

    def test_proof_is_recorded_and_reaches_the_board(self):
        hub, (rc, line) = self.say("c" * 40, green_log=NAMED_LOG)
        self.assertEqual(rc, 0, line)
        self.assertIn(" run:50/tests:1 -->", hub.defects()[0]["body"].splitlines()[1])
        hub.rows = hub.rows[:1]
        go(hub, now=TICK_NOW + timedelta(hours=2))
        self.assertIn("run:50/tests:1", [i.evidence.verdict_proof for i in items(hub).values()])

    def test_the_ways_out(self):
        """證明不了的出路：指另一支看得到的綠 run、指替代測試。"""
        _hub, (rc, line) = self.say("c" * 40 + " run=50", green_log=NAMED_LOG)
        self.assertEqual(rc, 0, line)
        _hub, (rc, line) = self.say("c" * 40 + " run=1")
        self.assertIn("run 1 不是", line)
        _hub, (rc, line) = self.say("c" * 40 + " run=50,1", green_log=NAMED_LOG)
        self.assertEqual(rc, 1, "串多支時有一支不合格就整個拒收，不默默略過")
        self.assertIn("run 50,1 不是", line)
        swap = "c" * 40 + " test=test_y.T.test_new"
        self.assertIn("不在修復提交", self.say(swap, touched=("notes.txt",))[1][1])
        _hub, (rc, line) = self.say(swap, touched=(TESTS + "test_y.py",),
                                    green_log="PASSED test_y.T.test_new\n")
        self.assertEqual(rc, 0, line)

    def test_a_red_without_a_test_name_needs_its_step_named(self):
        _hub, (rc, line) = self.say("c" * 40, hub_type=World)
        self.assertEqual(rc, 1, line)
        self.assertIn("no-test-name", line)
        self.assertEqual(self.say("c" * 40 + " step=lint", hub_type=World)[1][0], 1)
        self.assertEqual(self.say("c" * 40 + " step=step", hub_type=World)[1][0], 0)

    def test_a_full_stop_is_not_an_explanation(self):
        for verdict in ("bypassed", "open"):
            hub = World(row(1, attempt=2))
            go(hub)
            number = hub.defects()[0]["number"]
            self.assertEqual(actuate.set_verdict(number, verdict, "。", members=[], run=hub)[0], 1)
            rc, line = actuate.set_verdict(number, verdict, "已知問題", members=[], run=hub)
            self.assertEqual(rc, 0)
            self.assertIn("excuse=no", line)


class TestYoungRedLeavesThroughAVerdict(unittest.TestCase):
    """30 天內的紅：不相干的提交讓同 job 轉綠 ⇒ 照擋；附上原測試跑過的 run ⇒ 才放行。"""

    def test_block_then_verdict_then_pass(self):
        hub = Named(row(1, age_h=30, attempt=2, sha="a" * 40))
        hub.line = ["a" * 40, "c" * 40]
        go(hub)
        hub.rows.append(green(sha="c" * 40, age_h=2))
        for hours in (1, 6):
            go(hub, now=TICK_NOW + timedelta(hours=hours))

        def judge(hours):
            now = TICK_NOW + timedelta(hours=hours)
            return gate.judge([i.run for i in items(hub).values()], B.load(hub), now)
        self.assertIs(items(hub)[1].state, State.FIXING)
        self.assertIn("run 50 同 job 綠，但", items(hub)[1].reason, "看板上也看得到缺什麼")
        got = judge(6)
        self.assertEqual(got.rc, 1)
        self.assertIn("run 50 同 job 綠", got.blocked[0].missing)
        number = hub.defects()[0]["number"]
        hub.green_log = NAMED_LOG
        rc, line = actuate.set_verdict(
            number, "rooted", "c" * 40 + " run=50", run=hub, now=at(6),
            members=B.defect_groups(B.load(hub).items)[str(number)])
        self.assertEqual(rc, 0, line)
        go(hub, now=TICK_NOW + timedelta(hours=7))
        self.assertIs(items(hub)[1].state, State.ARCHIVED, items(hub)[1].reason)
        self.assertEqual(judge(7).excused, ((1, "rooted"),))


class Masked(Hub):
    """run 綠、`bad` 內的 run id 有一支 job 紅。"""
    bad: frozenset = frozenset()

    def _rest(self, argv):
        path = argv[-1]
        if "/jobs?" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            if rid in self.bad and not any(x in path for x in self.broken):
                done = [("nightly", "failure"), ("alert", "success")]
                return 0, json.dumps({"total_count": 2, "jobs": [
                    {"id": rid * 10 + n, "name": name, "conclusion": c, "runner_name": "r",
                     "steps": [{"name": "step", "conclusion": c}]}
                    for n, (name, c) in enumerate(done)]}), ""
        return super()._rest(argv)


class TestRedInsideGreen(unittest.TestCase):
    def hub(self, **kw):
        hub = Masked(row(1, "success", workflow="windows-compat-ci", event="schedule", age_h=30,
                         **kw), row(2, "success", workflow="windows-compat-ci", age_h=29),
                     row(3, "success", age_h=28))
        hub.bad = frozenset({1, 2, 3})
        return hub

    def test_it_enters_the_board_and_the_counts_still_agree(self):
        hub = self.hub()
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        got = items(hub)
        self.assertEqual({r: i.run.conclusion for r, i in got.items()}, {1: HIDDEN},
                         "push 事件跑不到那支 job、別的 workflow 沒有藏紅的 job")
        self.assertIs(got[1].state, State.RERUN)
        self.assertEqual(got[1].action, "rerun_all", "GitHub 不讓綠 run 只重跑失敗的 job")
        self.assertIn("nongreen=1", lines[-1])
        for hours in (1, 2):
            rc, lines = go(hub, now=TICK_NOW + timedelta(hours=hours))
            self.assertEqual((rc, sorted(items(hub))), (0, [1]), lines)
        self.assertEqual(B.load(hub).resolved, [], "還紅著，不得記成轉綠")
        self.assertEqual(local._compare(B.load(hub), hub, TICK_NOW)[0], 0)  # noqa: SLF001

    def test_a_clean_rerun_resolves_it_and_a_still_red_one_goes_to_repair(self):
        hub = self.hub()
        go(hub)
        hub.rows[0]["run_attempt"] = 2
        go(hub, now=TICK_NOW + timedelta(hours=1))
        self.assertIs(items(hub)[1].state, State.FIXING)
        self.assertEqual([s for s in B.load(hub).signals if s["run"] == 1], [], "不是重跑轉綠")
        hub.bad = frozenset()
        hub.rows[0]["run_attempt"] = 3
        go(hub, now=TICK_NOW + timedelta(hours=2))
        state = B.load(hub)
        self.assertEqual((state.items, [r["how"] for r in state.resolved]), ([], ["green"]))

    def test_unread_job_lists_are_counted_and_read_only_once(self):
        hub = self.hub()
        hub.broken = {"/runs/1/attempts/"}
        go(hub)
        self.assertEqual(B.load(hub).hidden_pending, 1)
        hub.broken, hub.bad = set(), frozenset()
        go(hub, now=TICK_NOW + timedelta(hours=1))
        self.assertEqual((B.load(hub).hidden_pending, B.load(hub).hidden_seen), (0, ["1.1"]))
        before = len(hub.calls)
        go(hub, now=TICK_NOW + timedelta(hours=2))
        again = [c for c in hub.calls[before:] if "runs/1/attempts/" in c[-1]]
        self.assertEqual(again, [])


if __name__ == "__main__":
    unittest.main()
