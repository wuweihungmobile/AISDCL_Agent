"""看板取證（TCS-Autopilot §9.13 P2；REQ-AP-CI-43／46／51）。全程假 gh，不外呼。"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

_TOOLS = Path(__file__).resolve().parents[1]
for _p in (str(_TOOLS), str(_TOOLS / "lib")):
    if _p not in sys.path:
        sys.path.append(_p)

from lib import suite_shard  # noqa: E402
from lib.ciwait import evidence, ghio, groups, neverstarted  # noqa: E402
from lib.ciwait.model import Evidence, ReadError, RunFact, outside  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
RED, FIX = "a" * 40, "b" * 40
LOG = ("2026-12-23T04:00:00.0Z setup\n"
       "2026-12-23T04:00:01.0Z ===== FAIL: test_x.T.test_one =====\n"
       "2026-12-23T04:00:02.0Z AssertionError: 1 != 2\n"
       "2026-12-23T04:00:03.0Z ##[error]Process completed with exit code 1.\n"
       "2026-12-23T04:00:04.0Z Post job cleanup.\n")
GREEN_LOG = "test_one (test_x.T.test_one) ... ok\n"


def fact(rid=1, conclusion="failure", *, wf="ci", sha=RED, att=1, age=1.0, event="push",
         branch="main", status="completed"):
    made = NOW - timedelta(days=age)
    return RunFact(id=rid, attempt=att, workflow=wf, path=f".github/workflows/{wf}.yml",
                   event=event, branch=branch, sha=sha, status=status, conclusion=conclusion,
                   created_at=made, updated_at=made + timedelta(minutes=30))


def job(jid, name="unit", conclusion="failure", steps=None, **extra):
    if steps is None:
        steps = (("test", "success" if conclusion == "success" else "failure"),)
    return {"id": jid, "name": name, "conclusion": conclusion, "status": "completed",
            "runner_name": "r1",
            "steps": [{"name": n, "conclusion": c} for n, c in steps], **extra}


class Gh:
    """假 gh：以 REST 路徑與子指令回放；記下每次呼叫。"""

    def __init__(self):
        self.jobs: dict[tuple[int, int], list[dict]] = {}
        self.logs: dict[int, str | int] = {}
        self.compare: dict[tuple[str, str], str] = {}
        self.tips: dict[str, str] = {}
        self.annotations: dict[int, list[dict]] = {}
        self.files: dict[tuple[str, str], str] = {}   # (路徑, 提交) → 原始碼
        self.changed: list[str] = []                  # 紅到綠之間動到的檔
        self.commits: list[tuple] = []                # 紅到綠之間的 (提交, 訊息, 動到的檔)
        self.fail: str = ""
        self.calls: list[list[str]] = []

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[1] != "api":
            if argv[1:3] == ["run", "view"]:
                return 0, self.logs[int(argv[4])], ""
            return (0, "[]", "") if argv[1:3] == ["run", "list"] else (1, "", "unexpected")
        url = urlsplit(argv[-1])
        path = url.path.split("repos/{owner}/{repo}/", 1)[1]
        if self.fail and self.fail in path:
            return 1, "", "gh: Server Error (HTTP 500)"
        parts = path.split("/")
        if path.endswith("/jobs"):
            rows = self.jobs.get((int(parts[2]), int(parts[4])), [])
            page = int(parse_qs(url.query).get("page", ["1"])[0])
            return 0, json.dumps({"total_count": len(rows),
                                  "jobs": rows[(page - 1) * 100:page * 100]}), ""
        if path.endswith("/logs"):
            got = self.logs.get(int(parts[2]), 410)
            if isinstance(got, int):
                return 1, "", f"gh: Server Error (HTTP {got})"
            return 0, got, ""
        if path.startswith("compare/"):
            base, head = path[len("compare/"):].split("...")
            status = "identical" if base == head else self.compare.get((base, head), "diverged")
            return 0, json.dumps({"status": status, "files": [
                {"filename": f} for f in self.changed], "commits": [
                {"sha": s, "commit": {"message": m}} for s, m, _f in self.commits]}), ""
        if path.startswith("commits/"):
            got = next(f for s, _m, f in self.commits if s == path.split("/")[1])
            return 0, json.dumps({"files": [{"filename": f} for f in got]}), ""
        if path.startswith("branches/"):
            sha = self.tips.get(path[len("branches/"):], "")
            return 0, json.dumps({"commit": {"sha": sha}}), ""
        if path.startswith("contents/"):
            text = self.files.get((path[len("contents/"):], url.query.removeprefix("ref=")))
            if text is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            return 0, json.dumps({"content": base64.b64encode(text.encode()).decode()}), ""
        if path.startswith("check-runs/"):
            return 0, json.dumps(self.annotations.get(int(parts[1]), [])), ""
        return 1, "", f"unexpected {path}"


def red_gh():
    gh = Gh()
    gh.jobs[(1, 1)] = [job(11), job(12, "lint", "success")]
    gh.logs[11] = LOG
    return gh


class LogEvidenceTest(unittest.TestCase):
    def test_failed_job_log_yields_tests_tail_and_group(self):
        ev = evidence.collect(fact(), [fact()], None, run=red_gh())
        self.assertTrue(ev.collected)
        self.assertEqual((ev.failed_jobs, ev.failed_steps, ev.failed_tests),
                         (("unit",), ("test",), ("test_x.T.test_one",)))
        self.assertTrue(ev.log_tail.endswith("Process completed with exit code 1."))
        self.assertNotIn("Post job cleanup", ev.log_tail)
        self.assertEqual(ev.group, "ci|unit|test_x.T.test_one")
        self.assertFalse(ev.extract_failed)

    def test_expired_log_still_has_a_group_key_from_steps(self):
        gh = red_gh()
        gh.logs[11] = 410
        ev = evidence.collect(fact(), [fact()], None, run=gh)
        self.assertTrue(ev.log_expired)
        self.assertEqual(ev.group, "ci|unit|test")

    def test_expiry_after_first_collection_keeps_the_group_and_labels(self):
        first = evidence.collect(fact(), [fact()], None, run=red_gh())
        prior = Evidence(**{**first.__dict__, "issue": 7, "verdict": "open"})
        gh = red_gh()
        gh.logs[11] = 410
        ev = evidence.collect(fact(), [fact()], prior, run=gh)
        self.assertEqual((ev.group, ev.failed_tests, ev.issue, ev.verdict),
                         (first.group, first.failed_tests, 7, "open"))
        self.assertTrue(ev.log_expired)

    def test_readable_log_without_test_names_is_an_extraction_group(self):
        gh = red_gh()
        gh.logs[11] = "##[error]boom\n"
        ev = evidence.collect(fact(), [fact()], None, run=gh)
        self.assertTrue(ev.extract_failed)
        self.assertEqual(ev.group, "抽取失敗|ci|unit|test")
        self.assertIn("boom", ev.log_tail)

    def test_two_causes_in_one_workflow_are_two_groups(self):
        gh = red_gh()
        gh.jobs[(2, 1)] = [job(21)]
        gh.logs[21] = LOG.replace("test_one", "test_two")
        runs = [fact(), fact(2)]
        keys = {evidence.collect(f, runs, None, run=gh).group for f in runs}
        self.assertEqual(len(keys), 2)

    def test_a_log_with_colour_codes_is_fetched_again_with_the_flag_gh_names(self):
        refuse = "the response contains terminal escape sequences; pass --allow-escape-sequences"
        seen = []

        def fake(cmd, **_kw):
            seen.append(cmd)
            ok = ghio.ESCAPE_FLAG in cmd
            return subprocess.CompletedProcess(cmd, 0 if ok else 1, "log" if ok else "",
                                               "" if ok else refuse)
        with mock.patch.object(ghio.subprocess, "run", fake):
            self.assertEqual(ghio.default_runner(["gh", "api", "x"]), (0, "log", ""))
        self.assertEqual(len(seen), 2, "只在被 gh 點名時才重取一次")

    def test_external_service_error_is_its_own_category(self):
        gh = red_gh()
        for line, want in (("curl: (22) HTTP 503", "external"),
                           ("service answered HTTP 503", "unknown")):
            gh.logs[11] = f"{line}\n##[error]exit 22\n"
            self.assertEqual(evidence.collect(fact(), [fact()], None, run=gh).category, want)

    def test_group_key_sorts_the_names(self):
        ev = Evidence(failed_jobs=("j",), failed_tests=("b", "a"))
        self.assertEqual(evidence.group_key("w", ev), "w|j|a,b")


class ReadFailureTest(unittest.TestCase):
    def test_unreadable_job_list_raises(self):
        gh = red_gh()
        gh.fail = "/jobs"
        with self.assertRaises(ReadError):
            evidence.collect(fact(), [fact()], None, run=gh)

    def test_unreadable_log_that_is_not_expiry_raises(self):
        gh = red_gh()
        gh.logs[11] = 500
        with self.assertRaises(ReadError):
            evidence.collect(fact(), [fact()], None, run=gh)

    def test_job_list_shorter_than_total_count_raises(self):
        class Short(Gh):
            def __call__(self, argv):
                return 0, json.dumps({"total_count": 3, "jobs": [job(11)]}), ""
        with self.assertRaises(ReadError):
            evidence.collect(fact(), [fact()], None, run=Short())

    def test_job_list_is_paginated(self):
        gh = Gh()
        gh.jobs[(1, 1)] = [job(100 + n, f"ok{n}", "success") for n in range(100)] + [job(11)]
        gh.logs[11] = LOG
        self.assertEqual(evidence.collect(fact(), [fact()], None, run=gh).failed_jobs, ("unit",))


class UploadWaitTest(unittest.TestCase):
    def waited(self, argv) -> float:
        done = subprocess.CompletedProcess(argv, 0, "", "")
        with mock.patch.object(ghio.subprocess, "run", return_value=done) as run:
            ghio.default_runner(argv)
        return run.call_args.kwargs["timeout"]

    def test_upload_waits_by_file_size_between_the_floor_and_the_cap(self):
        kb = 1024
        with tempfile.TemporaryDirectory() as folder:
            body = Path(folder) / "body.json"
            for size, want in ((10 * kb, 60), (2400 * kb, 240), (9000 * kb, 300)):
                body.write_bytes(b"x" * size)
                argv = ["gh", "api", "repos/o/r/git/blobs", "--input", str(body)]
                self.assertEqual(self.waited(argv), want, size)

    def test_other_calls_and_unreadable_bodies_keep_the_fixed_wait(self):
        for argv in (["gh", "api", "x"], ["gh", "api", "x", "--input", "-"],
                     ["gh", "api", "x", "--input"]):
            self.assertEqual(self.waited(argv), ghio.CALL_TIMEOUT_SEC, argv)


BILLING = [{"message": "The job was not started because recent account payments have failed or "
            "your spending limit needs to be increased. Please check the 'Billing & plans' "
            "section in your settings"}]


def billed_gh():
    """兩支沒開始跑的紅 job，加一支下游略過的。"""
    gh = Gh()
    gh.jobs[(1, 1)] = [job(11, steps=()), job(12, "lint", steps=()),
                       job(13, "gate", "skipped", ())]
    gh.annotations = {11: BILLING, 12: BILLING}
    return gh


class NeverStartedTest(unittest.TestCase):
    RED_RUN = fact(age=40)
    LATER = replace(fact(2, "success", sha=FIX, age=30, event="schedule"), id=2)

    def collect(self, gh, runs=()):
        return evidence.collect(self.RED_RUN, [self.RED_RUN, *runs], None, run=gh)

    def test_billing_failure_is_recognised_and_a_later_main_green_closes_it(self):
        gh = billed_gh()
        ev = self.collect(gh, [self.LATER])
        self.assertEqual((ev.category, ev.probed, ev.log_expired),
                         ("never-started", neverstarted.PROBE, False))
        self.assertEqual((ev.fix.run_id, ev.fix.tests, ev.fix.jobs),
                         (2, "no-code", ("lint", "unit")))
        costly = [c for c in gh.calls if c[-1].endswith("logs") or "compare/" in c[-1]]
        self.assertEqual(costly, [])

    def test_one_job_that_really_ran_and_failed_disqualifies_the_run(self):
        gh = billed_gh()
        gh.jobs[(1, 1)][1] = job(12, "lint")
        gh.logs[12] = LOG
        ev = self.collect(gh, [self.LATER])
        self.assertNotEqual(ev.category, "never-started")
        self.assertIsNone(ev.fix)

    def test_every_stalled_job_needs_the_billing_note(self):
        gh = billed_gh()
        del gh.annotations[12]
        self.assertNotEqual(self.collect(gh).category, "never-started")

    def test_one_unpaid_and_one_without_a_machine_is_still_a_stall(self):
        """run 31119121708（2026-08-06）：兩支都一步沒跑，一支付款失敗、一支沒領到機器。"""
        gh = billed_gh()
        gh.annotations[12] = [{"message": "The job was not acquired by Runner of type hosted"}]
        self.assertEqual(self.collect(gh).category, "never-started")
        gh.annotations[11] = gh.annotations[12]
        self.assertNotEqual(self.collect(gh).category, "never-started", "全是沒機器的歸容量類")

    def test_only_skipped_or_no_jobs_is_not_a_stall(self):
        for jobs in ([], [job(13, "gate", "skipped", ())]):
            self.assertFalse(neverstarted.never_started(jobs, billed_gh()), jobs)

    def test_a_machine_that_never_came_is_still_capacity(self):
        gh = Gh()
        gh.jobs[(1, 1)] = [job(11, conclusion="cancelled", steps=(), runner_name="")]
        gh.annotations = {11: [{"message": "The job was not acquired by Runner of type hosted"}]}
        red = fact(conclusion="cancelled")
        self.assertEqual(evidence.collect(red, [red], None, run=gh).category, "cloud-capacity")

    def test_unreadable_note_raises_so_the_next_round_reads_again(self):
        gh = billed_gh()
        gh.fail = "check-runs/"
        with self.assertRaises(ReadError):
            self.collect(gh)
        with self.assertRaises(ReadError):
            evidence.probe(self.RED_RUN, [], Evidence(collected=True), run=gh)

    def test_only_a_later_main_green_of_the_same_workflow_counts(self):
        green = self.LATER
        meanwhile = self.RED_RUN.created_at + timedelta(minutes=10)  # 紅還沒跑完就建立的
        for name, other in (("早於紅", replace(green, created_at=meanwhile)),
                            ("別的分支", replace(green, branch="x")),
                            ("別支 workflow", replace(green, workflow="other")),
                            ("對方決定內容的事件", replace(green, event="pull_request")),
                            ("紅", replace(green, conclusion="failure"))):
            self.assertIsNone(self.collect(billed_gh(), [other]).fix, name)

    def test_probe_only_rewrites_evidence_that_really_never_started(self):
        old = Evidence(collected=True, failed_jobs=("lint", "unit"), issue=7, group="ci|lint,unit|",
                       log_expired=True, seen_green=NOW.isoformat())
        runs = [self.RED_RUN, self.LATER]
        got = evidence.probe(self.RED_RUN, runs, old, run=billed_gh())
        self.assertEqual((got.category, got.probed, got.issue, got.group, got.fix.run_id),
                         ("never-started", neverstarted.PROBE, 7, "ci|lint,unit|", 2))
        gh = billed_gh()
        gh.annotations = {}
        self.assertEqual(evidence.probe(self.RED_RUN, runs, old, run=gh),
                         replace(old, probed=neverstarted.PROBE))

    def test_only_old_nameless_unknown_evidence_is_asked_again(self):
        old = Evidence(collected=True)
        self.assertTrue(neverstarted.needs_probe(old))
        for change in ({"collected": False}, {"probed": neverstarted.PROBE},
                       {"category": "external"},
                       {"failed_steps": ("test",)}, {"failed_tests": ("t",)}):
            self.assertFalse(neverstarted.needs_probe(replace(old, **change)), change)


class CancelledAndCapacityTest(unittest.TestCase):
    CAP = [job(11, "mac", "cancelled", steps=(), runner_name="")]

    def cap_gh(self):
        gh = Gh()
        gh.jobs[(1, 2)] = gh.jobs[(1, 1)] = self.CAP
        gh.annotations[11] = [{"message": "The job was not acquired by Runner of type hosted"}]
        gh.tips["main"] = RED
        return gh

    def test_capacity_counts_the_streak_and_the_branch_tip(self):
        f = fact(conclusion="cancelled", att=2)
        ev = evidence.collect(f, [f], None, run=self.cap_gh())
        self.assertEqual((ev.category, ev.capacity_streak, ev.branch_tip),
                         ("cloud-capacity", 2, True))

    def test_capacity_aggregator_log_is_not_an_extraction_failure(self):
        gh = self.cap_gh()
        gh.jobs[(1, 1)] = [*self.CAP, job(12, "aggregate")]
        gh.logs[12] = (f"{suite_shard.SELFCHECK_HEADER_PREFIX}\n{suite_shard.PROBLEM_LINE_PREFIX}"
                       f"{suite_shard.MISSING_SHARD_PREFIXES[0]} 2\n")
        ev = evidence.collect(fact(), [fact()], None, run=gh)
        self.assertEqual((ev.category, ev.extract_failed, ev.group.split("|")[0]),
                         ("cloud-capacity", False, "ci"))

    def test_cancelled_by_a_newer_push_is_superseded(self):
        gh = Gh()
        gh.jobs[(1, 1)] = [job(11, "unit", "cancelled", steps=(("test", "cancelled"),))]
        old = fact(conclusion="cancelled")
        newer = fact(2, "success", sha=FIX, age=1.0 - 0.01)
        self.assertEqual(evidence.collect(old, [old, newer], None, run=gh).category, "superseded")
        self.assertEqual(evidence.collect(old, [old], None, run=gh).category, "cancelled")


class FixProofTest(unittest.TestCase):
    """修復證明三態（AC-CI-43b）：非後代、後代但 job 沒跑、合格。"""

    def setup_green(self, *, relation="ahead", green_job="success", event="push", sha=FIX):
        gh = red_gh()
        gh.compare[(RED, FIX)] = relation
        gh.compare[(FIX, "main")] = "identical"
        gh.jobs[(2, 1)] = [job(21, "unit", green_job), job(22, "lint", "success")]
        gh.logs[21] = GREEN_LOG
        runs = [fact(age=2.0), fact(2, "success", sha=sha, age=1.0, event=event)]
        return gh, runs

    def proof(self, **kw):
        gh, runs = self.setup_green(**kw)
        return evidence.collect(runs[0], runs, None, run=gh).fix

    def test_non_descendant_green_is_no_proof(self):
        self.assertIsNone(self.proof(relation="diverged"))

    def test_descendant_that_skipped_the_job_is_no_proof(self):
        self.assertIsNone(self.proof(green_job="skipped"))

    def test_descendant_with_the_same_job_green_is_proof(self):
        fix = self.proof()
        self.assertEqual((fix.sha, fix.run_id, fix.jobs), (FIX, 2, ("unit",)))

    def test_another_event_class_is_no_proof(self):
        self.assertIsNone(self.proof(event="schedule"))

    def test_same_commit_green_is_not_a_fix(self):
        self.assertIsNone(self.proof(sha=RED))

    def test_unreadable_ancestry_is_no_proof(self):
        gh, runs = self.setup_green()
        gh.fail = "compare/"
        self.assertIsNone(evidence.collect(runs[0], runs, None, run=gh).fix)

    def test_skipped_run_needs_the_skipped_job_to_really_run(self):
        gh, runs = self.setup_green()
        gh.jobs[(1, 1)] = [job(11, "unit", "skipped", steps=())]
        red = fact(conclusion="skipped", age=2.0)
        self.assertEqual(evidence.collect(red, [red, runs[1]], None, run=gh).fix.run_id, 2)
        gh.jobs[(1, 1)] = []
        self.assertIsNone(evidence.collect(red, [red, runs[1]], None, run=gh).fix)


class SignalTest(unittest.TestCase):
    def flaky_gh(self):
        gh = Gh()
        gh.jobs[(5, 1)] = [job(51)]
        gh.logs[51] = LOG
        return gh

    def test_green_after_rerun_records_the_first_red(self):
        green = fact(5, "success", att=2)
        got = evidence.signals([green], [], run=self.flaky_gh(), now=NOW)
        self.assertEqual(got, [{"key": "ci|unit|test_x.T.test_one", "run": 5,
                                "at": green.updated_at.isoformat()}])
        again = self.flaky_gh()
        self.assertEqual(evidence.signals([green], got, run=again, now=NOW), got)
        self.assertEqual(again.calls, [])

    def test_old_signals_age_out_after_14_days(self):
        old = {"key": "k", "run": 9, "at": (NOW - timedelta(days=15)).isoformat()}
        self.assertEqual(evidence.signals([], [old], run=Gh(), now=NOW), [])

    def test_capacity_attempt_is_remembered_but_not_a_flake(self):
        gh = CancelledAndCapacityTest().cap_gh()
        green = fact(1, "success", att=2)
        got = evidence.signals([green], [], run=gh, now=NOW)
        self.assertEqual([s["key"] for s in got], [""])

    def test_one_unreadable_attempt_does_not_drop_the_others(self):
        """P2-7：逐筆容錯；讀不到的那筆不落紀錄（下趟再讀），其餘照記。"""
        gh = self.flaky_gh()
        gh.jobs[(6, 1)] = gh.jobs[(5, 1)]
        gh.fail = "runs/5/"
        notes: list[str] = []
        got = evidence.signals([fact(5, "success", att=2), fact(6, "success", att=2)], [],
                               run=gh, now=NOW, failed=notes)
        self.assertEqual(([s["run"] for s in got], len(notes)), ([6], 1))


ARM, INTEL = ["macos-latest"], ["macos-15-intel"]


class FirstRedSurvivesTest(unittest.TestCase):
    """P2-B：第一次真的失敗不能因為之後沒機器、換片或換機器而消失。"""

    KEY = "ci|unit|test_x.T.test_one"

    def rerun_green(self, *attempts, last=INTEL, name="unit"):
        """`attempts`＝各次非綠的 (labels, 有沒有機器)；最後一次在 `last` 上綠。"""
        gh = Gh()
        for att, (labels, machine) in enumerate(attempts, 1):
            jid = 50 + att
            if machine:
                gh.jobs[(5, att)] = [job(jid, name, labels=labels)]
                gh.logs[jid] = LOG
            else:
                gh.jobs[(5, att)] = [job(jid, name, "cancelled", steps=(), labels=labels,
                                         runner_name="")]
                gh.annotations[jid] = [{"annotation_level": "failure", "message":
                                        "The job was not acquired by Runner of type hosted "
                                        "even after multiple attempts"}]
        last_att = len(attempts) + 1
        gh.jobs[(5, last_att)] = [job(59, name, "success", labels=last)]
        return fact(5, "success", att=last_att), gh

    def signal(self, *attempts, **kw):
        green, gh = self.rerun_green(*attempts, **kw)
        return evidence.signals([green], [], run=gh, now=NOW)

    def test_no_machine_in_between_keeps_the_earlier_failure(self):
        got = self.signal((ARM, True), (INTEL, False))
        self.assertEqual([(s["key"], s.get("moved")) for s in got], [(self.KEY, "unit")])

    def test_only_no_machine_all_the_way_back_is_not_a_flake(self):
        got = self.signal((ARM, False), (INTEL, False))
        self.assertEqual([(s["key"], s.get("moved")) for s in got], [("", None)])

    def test_rerun_on_the_same_machine_is_not_listed_as_moved(self):
        got = self.signal((ARM, True), last=ARM)
        self.assertEqual([(s["key"], s.get("moved")) for s in got], [(self.KEY, None)])

    def test_missing_labels_are_not_a_move(self):
        got = self.signal((None, True))
        self.assertNotIn("moved", got[0])

    def test_outside_pull_request_names_are_not_listed(self):
        green, gh = self.rerun_green((ARM, True))
        green = replace(green, event="pull_request", head_repo="someone/fork")
        self.assertTrue(outside(green))
        self.assertNotIn("moved", evidence.signals([green], [], run=gh, now=NOW)[0])

    def test_shard_number_is_not_part_of_the_key(self):
        got = self.signal((ARM, True), name="macOS 分片 (3)")
        self.assertEqual([(s["key"], s["moved"]) for s in got],
                         [("ci|macOS 分片|test_x.T.test_one", "macOS 分片 (3)")])

    def test_old_shard_keys_on_the_board_merge_without_double_counting(self):
        at = NOW.isoformat()
        old = [{"key": f"ci|unit ({n})|t", "run": 9, "at": at} for n in (1, 2)]
        got = evidence.signals([], old, run=Gh(), now=NOW)
        self.assertEqual(got, [{"key": "ci|unit|t", "run": 9, "at": at}])

    def test_an_issue_opened_under_a_shard_key_is_reused(self):
        rows = [{"key": "ci|unit|t", "run": n, "at": NOW.isoformat(), "issue": 5} for n in (1, 2)]
        body = f"x\n{groups.FLAKY_LINE}兩次以上。"
        old = {"舊指紋": {"number": 5, "state": "OPEN", "body": body, "labels": [],
                          "closedAt": None}}
        quiet: list[int] = []
        with mock.patch.object(groups, "_issues", return_value=old):
            got = groups.sync_signals(rows, run=Gh(), dry_run=True, now=NOW, quiet=quiet)
        self.assertEqual((got["ci|unit|t"][0], quiet), (5, []))


class QaProofMustComeFromMainTest(unittest.TestCase):
    """P1-1：沒合入 main 的分支綠、PR 綠、被強推掉的提交，都不能把 main 的紅判成修好。"""

    def proof(self, red_event="push", *, branch="main", event="push", on_main="identical"):
        gh = red_gh()
        gh.compare[(RED, FIX)] = "ahead"
        gh.compare[(FIX, "main")] = on_main
        gh.jobs[(2, 1)] = [job(21, "unit", "success")]
        gh.logs[21] = GREEN_LOG
        green = fact(2, "success", sha=FIX, age=1.0, branch=branch, event=event)
        red = fact(age=2.0, event=red_event)
        return evidence.collect(red, [red, green], None, run=gh).fix

    def test_branch_green_pr_green_and_off_main_green_are_not_proof(self):
        self.assertIsNotNone(self.proof())
        self.assertIsNone(self.proof(branch="ci-preflight/zzz"))
        self.assertIsNone(self.proof("schedule", event="pull_request", branch="feature"))
        self.assertIsNone(self.proof("schedule", event="pull_request"))
        self.assertIsNone(self.proof(on_main="diverged"))


class QaProofWatermarkTest(unittest.TestCase):
    def test_a_run_with_no_jobs_is_not_rechecked_forever(self):
        red = fact(conclusion="startup_failure", age=2.0)
        green = fact(2, "success", sha=FIX, age=1.0)
        ev = evidence.collect(red, [red, green], None, run=Gh())
        self.assertFalse(evidence.proof_pending(red, [red, green], ev))
        later = fact(3, "success", sha=FIX, age=0.5)
        self.assertTrue(evidence.proof_pending(red, [red, green, later], ev))


class QaTimeoutTest(unittest.TestCase):
    """P1-2：逾時在結論上只是 cancelled／failure，要讀 annotation。"""

    NOTE = "The job has exceeded the maximum execution time of 20m0s"

    def gh(self, conclusion="cancelled", note=NOTE):
        gh = Gh()
        gh.jobs[(1, 1)] = [job(11, "guard", conclusion, steps=(("parity", conclusion),))]
        gh.logs[11] = "##[error]The operation was canceled.\n"
        gh.annotations[11] = [{"message": note}, {"message": "The operation was canceled."}]
        return gh

    def test_job_timeout_and_step_timeout_are_their_own_category(self):
        ev = evidence.collect(fact(conclusion="cancelled"), [], None, run=self.gh())
        self.assertEqual((ev.category, ev.extract_failed, ev.group), ("timeout", False,
                                                                     "ci|guard|parity"))
        step = self.gh("failure", "The action 'parity' has timed out after 5 minutes.")
        self.assertEqual(evidence.collect(fact(), [], None, run=step).category, "timeout")

    def test_a_plain_cancel_is_still_cancelled(self):
        gh = self.gh(note="The operation was canceled.")
        self.assertEqual(evidence.collect(fact(conclusion="cancelled"), [], None, run=gh).category,
                         "cancelled")

    def test_unreadable_annotation_is_a_read_error_not_no_hit(self):
        """P2-3：502 一次不得把容量紅或逾時永久記成 unknown。"""
        gh = self.gh()
        gh.fail = "check-runs/"
        with self.assertRaises(ReadError):
            evidence.collect(fact(conclusion="cancelled"), [], None, run=gh)
        cap = CancelledAndCapacityTest().cap_gh()
        cap.fail = "check-runs/"
        with self.assertRaises(ReadError):
            evidence.collect(fact(conclusion="cancelled"), [], None, run=cap)


class QaNeverLandedTest(unittest.TestCase):
    def landing(self, *, branch="ci-preflight/x", event="push", branches=(), prs=(),
                status="diverged", issue=7):
        gh = Gh()
        gh.compare[(RED, "main")] = status
        red = fact(branch=branch, event=event)
        return evidence.landing(red, Evidence(collected=True, issue=issue), set(branches),
                                set(prs), run=gh)

    def test_only_a_gone_source_off_main_and_already_grouped(self):
        self.assertTrue(self.landing().never_landed)
        self.assertFalse(self.landing(branches=("ci-preflight/x",)).never_landed)
        self.assertFalse(self.landing(issue=0).never_landed)
        landed = self.landing(status="ahead")
        self.assertEqual((landed.never_landed, landed.on_main), (False, True))
        self.assertFalse(self.landing(branch="f", event="pull_request", prs=("f",)).never_landed)
        self.assertTrue(self.landing(branch="f", event="pull_request",
                                     branches=("f",)).never_landed, "PR 已關閉、分支還在")


if __name__ == "__main__":
    unittest.main()
