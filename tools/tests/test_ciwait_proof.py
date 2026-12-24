"""原失敗測試真的跑過才算修好（`ciwait/proof.py`、`rooted.py`）；綠 run 裡的紅 job 入板
（`hidden.py`）。"""
from __future__ import annotations

import base64
import json
import sys
import unittest
from datetime import timedelta
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import B  # noqa: E402
from test_ciwait_evidence import FIX, LOG, NOW, RED, Gh, fact, job  # noqa: E402
from test_ciwait_recheck import World, at, green  # noqa: E402
from test_ciwait_tick import NOW as TICK_NOW  # noqa: E402
from test_ciwait_tick import Hub, go, items, row  # noqa: E402

from lib.ciwait import actuate, evidence, local, proof  # noqa: E402
from lib.ciwait.model import HIDDEN, State  # noqa: E402
from lib.failure_patterns import extract_failed_tests  # noqa: E402

TESTS = "tools/" + "tests/"
PATH, NAME = TESTS + "test_x.py", "test_x.T.test_one"
SOURCE = ("class T:\n    def test_one(self):\n        pass\n\n"
          "    def test_two(self):\n        pass\n")
MODULE_LOG = "[progress] 3/9 test_x rc=0 1.0s\n"


class TestTheTestReallyRan(unittest.TestCase):
    def ask(self, name=NAME, log=MODULE_LOG, now_source=SOURCE, path=PATH, same_job=True):
        gh = Gh()
        gh.files = {(path, RED): SOURCE}
        if now_source is not None:
            gh.files[(path, FIX)] = now_source
        gh.logs[21] = log
        return proof.check((name,), RED, FIX, [job(21, conclusion="success")], run=gh,
                           same_job=same_job)

    def test_the_log_names_it_as_passed(self):
        for log in ("test_one (test_x.T.test_one) ... ok\n", "test_x.T.test_one PASSED\n"):
            self.assertEqual(self.ask(log=log, now_source=None).word, proof.PROVEN)

    def test_the_module_finished_green_and_it_is_not_among_the_skips(self):
        self.assertEqual(self.ask().word, proof.PROVEN)
        self.assertEqual(self.ask(log="[progress] 3/9 test_x.T rc=0 1.0s\n").word, proof.PROVEN)
        for log in ("[progress] 3/9 test_x rc=1 1.0s\n", "[progress] 3/9 test_xy rc=0 1.0s\n",
                    "all good\n"):
            self.assertEqual(self.ask(log=log).word, proof.UNPROVEN, log)

    def test_a_deleted_or_skipped_test_is_not_a_fix(self):
        gone = SOURCE.replace("test_one", "test_renamed")
        self.assertEqual(self.ask(now_source=gone).word, proof.GONE)
        self.assertEqual(self.ask(now_source=None).word, proof.GONE)
        skipped = MODULE_LOG + "  - [已標籤 [ENV-DISABLED]] test_x.T.test_one\n"
        self.assertEqual(self.ask(log=skipped).word, proof.SKIPPED)
        other = MODULE_LOG + "  - [已標籤 [ENV-DISABLED]] test_x.T.test_one_more\n"
        self.assertEqual(self.ask(log=other).word, proof.PROVEN, "名字只是開頭相同")

    def test_pytest_needs_every_skip_accounted_for(self):
        name = "tests/test_x.py::T::test_one[a]"
        path = "AutoClaude/" + name.split("::")[0]
        for log, word in (
                ("5 passed in 1.0s\n", proof.PROVEN),
                ("SKIPPED [1] tests/test_x.py:5: no\n5 passed, 1 skipped in 1.0s\n", proof.PROVEN),
                ("SKIPPED [1] tests/test_x.py:2: no\n5 passed, 1 skipped in 1.0s\n",
                 proof.SKIPPED),
                ("5 passed, 1 skipped in 1.0s\n", proof.UNPROVEN),
                ("", proof.UNPROVEN)):
            self.assertEqual(self.ask(name, log, path=path).word, word, log)
        self.assertEqual(self.ask(name, "5 passed in 1.0s\n", path=path, same_job=False).word,
                         proof.UNPROVEN, "別的 job 的通過數證明不了它有收這支")

    def test_an_expired_log_or_unknown_tool_is_unproven_not_passed(self):
        self.assertEqual(self.ask(log=410).word, proof.UNPROVEN)
        got = self.ask("ResearchApiIT.AT_1", "BUILD SUCCESSFUL\n")
        self.assertEqual(got.word, proof.UNPROVEN)
        self.assertTrue(got.why)
        self.assertEqual(proof.check((), RED, FIX, [], run=Gh()).word, "")

    def test_the_unittest_summary_line_is_not_a_test_name(self):
        """S2 P2：`FAILED (failures=1)` 曾被當成測試名，不同缺陷併成一群。"""
        self.assertEqual(extract_failed_tests("FAILED (failures=1)\nFAILED (errors=2)\n"), [])


class TestFixProofNeedsTheTest(unittest.TestCase):
    def fix(self, log=MODULE_LOG, source=SOURCE):
        gh = Gh()
        gh.jobs = {(1, 1): [job(11)], (2, 1): [job(21, conclusion="success")]}
        gh.logs = {11: LOG, 21: log}
        gh.compare = {(RED, FIX): "ahead", (FIX, "main"): "ahead"}
        gh.files = {(PATH, RED): SOURCE, (PATH, FIX): source}
        runs = [fact(age=2.0), fact(2, "success", sha=FIX, age=1.0)]
        return evidence.collect(runs[0], runs, None, run=gh).fix

    def test_deleting_or_skipping_the_test_does_not_close_the_red(self):
        self.assertEqual(self.fix().tests, proof.PROVEN)
        self.assertEqual(self.fix(log="ok\n").tests, proof.UNPROVEN, "看不出來的照收、但寫明")
        self.assertIsNone(self.fix(source="class T:\n    pass\n"))
        self.assertIsNone(self.fix(log=MODULE_LOG + "skipped: test_x.T.test_one\n"))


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
    """紅的 log 有測試名；`green_log` 是綠 run 的 log。"""
    green_log = "nothing\n"
    touched: tuple = ()

    def _rest(self, argv):
        path = argv[-1]
        if path.endswith("/logs"):
            rid = int(path.split("/jobs/")[1].split("/")[0]) // 10
            red = next(r for r in self.rows if r["id"] == rid)["conclusion"] != "success"
            return 0, LOG if red else self.green_log, ""
        if f"/contents/{TESTS}" in path:
            return 0, json.dumps({"content": base64.b64encode(SOURCE.encode()).decode()}), ""
        rc, out, err = super()._rest(argv)
        if "/commits/" in path and rc == 0:
            out = json.dumps({**json.loads(out), "files": [{"filename": f} for f in self.touched]})
        return rc, out, err


class TestRootedNeedsTheTest(unittest.TestCase):
    def say(self, text, green_log="nothing\n", touched=(), hub_type=Named):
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
        hub, (rc, line) = self.say("c" * 40, green_log=MODULE_LOG)
        self.assertEqual(rc, 0, line)
        self.assertIn(" run:50/tests:1 -->", hub.defects()[0]["body"].splitlines()[1])
        hub.rows = hub.rows[:1]
        go(hub, now=TICK_NOW + timedelta(hours=2))
        self.assertIn("run:50/tests:1", [i.evidence.verdict_proof for i in items(hub).values()])

    def test_the_ways_out(self):
        """證明不了的出路：指另一支看得到的綠 run、指替代測試。"""
        _hub, (rc, line) = self.say("c" * 40 + " run=50", green_log=f"{NAME} PASSED\n")
        self.assertEqual(rc, 0, line)
        _hub, (rc, line) = self.say("c" * 40 + " run=1")
        self.assertIn("run 1 不是", line)
        swap = "c" * 40 + " test=test_y.T.test_new"
        self.assertIn("不在修復提交", self.say(swap, touched=("notes.txt",))[1][1])
        _hub, (rc, line) = self.say(swap, touched=(TESTS + "test_y.py",),
                                    green_log="test_y.T.test_new PASSED\n")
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
