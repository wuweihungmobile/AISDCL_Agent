"""看板處置（TCS-Autopilot §9.13 P2；REQ-AP-CI-44／46）。全程假 gh，不外呼。"""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
for _p in (str(_TOOLS), str(_TOOLS / "lib")):
    if _p not in sys.path:
        sys.path.append(_p)

from lib.ciwait import actuate  # noqa: E402
from lib.ciwait.model import Evidence, Item, ReadError, RunFact, State  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
TIP, OLD = "c" * 40, "a" * 40
MAC = "macos-compat-ci"


def fact(rid=1, conclusion="failure", *, wf="ci", sha=OLD, att=1, age=5.0, event="push",
         branch="main", status="completed"):
    made = NOW - timedelta(days=age)
    return RunFact(id=rid, attempt=att, workflow=wf, path=f".github/workflows/{wf}.yml",
                   event=event, branch=branch, sha=sha, status=status,
                   conclusion="" if status != "completed" else conclusion,
                   created_at=made, updated_at=made + timedelta(minutes=30))


def item(run, action="rerun_failed", state=State.RERUN, ev=None, reason="r"):
    return Item(run=run, state=state, owner="guard", action=action, reason=reason,
                first_seen=NOW, due=NOW, triage_due=NOW, term_due=NOW,
                evidence=ev or Evidence(collected=True))


def tip_run():
    return fact(999, "success", sha=TIP, age=0.1)


class Gh:
    """假 gh：Issue、run、job、改道查詢；`writes` 只收會改動遠端的呼叫。"""

    def __init__(self):
        self.issues: list[dict] = []
        self.jobs: dict[int, list[dict]] = {}
        self.status: dict[int, str] = {}
        self.attempt = 2
        self.dispatched: list[dict] = []
        self.tips = {"main": TIP}
        self.fail = ""
        self.writes: list[list[str]] = []

    def __call__(self, argv):
        verb = argv[1:3]
        if self.fail and self.fail in " ".join(argv):
            return 1, "", "gh: Server Error (HTTP 500)"
        if verb == ["issue", "list"]:
            return 0, json.dumps(self.issues), ""
        if verb == ["issue", "create"]:
            self.writes.append(argv)
            number = 100 + len(self.issues)
            self.issues.append({"number": number, "state": "OPEN", "labels": [],
                                "body": argv[argv.index("--body") + 1], "closedAt": None,
                                "title": argv[argv.index("--title") + 1]})
            return 0, f"https://github.com/o/r/issues/{number}\n", ""
        if verb[0] in ("label", "issue", "run", "workflow"):
            self.writes.append(argv)
            return 0, "", ""
        path = argv[-1]
        if argv[2] == "-X":
            self.writes.append(argv)
            return 0, "", ""
        if "/workflows/" in path:
            return 0, json.dumps({"total_count": len(self.dispatched),
                                  "workflow_runs": self.dispatched}), ""
        if "/branches/" in path:
            return 0, json.dumps({"commit": {"sha": self.tips[path.rsplit("/", 1)[1]]}}), ""
        rid = int(path.split("/actions/runs/")[1].split("/")[0].split("?")[0])
        if "/jobs" in path:
            rows = self.jobs.get(rid, [])
            return 0, json.dumps({"total_count": len(rows), "jobs": rows}), ""
        return 0, json.dumps({"id": rid, "status": self.status.get(rid, "queued"),
                              "run_attempt": self.attempt}), ""


class ScheduleTest(unittest.TestCase):
    def pick(self, items, runs):
        return [i.run.id for i in actuate.schedule(items, runs, NOW)]

    def test_one_per_workflow_oldest_first(self):
        items = [item(fact(1, age=3)), item(fact(2, age=24)), item(fact(3, wf="other", age=1))]
        self.assertEqual(self.pick(items, [i.run for i in items]), [2, 3])

    def test_busy_workflow_gets_nothing(self):
        for status in ("queued", "in_progress", "waiting", "pending"):
            with self.subTest(status):
                busy = fact(9, status=status, age=0.01)
                self.assertEqual(self.pick([item(fact(1))], [fact(1), busy]), [])

    def test_items_without_an_action_are_not_executable(self):
        items = [item(fact(1), action=""), item(fact(2, wf="b"), state=State.FIXING,
                                                 action="open_group"),
                 item(fact(3, "action_required", wf="c"))]
        self.assertEqual(self.pick(items, [i.run for i in items]), [])

    def test_old_red_yields_to_any_higher_macos_run_and_says_so(self):
        for higher in (fact(9, wf=MAC, branch="ci-preflight/x", status="queued"),
                       fact(9, wf=MAC, sha=TIP, status="in_progress"),
                       fact(9, wf=MAC, branch="feature", status="queued")):
            with self.subTest(higher.branch, status=higher.status):
                items = [item(fact(1, wf=MAC))]
                self.assertEqual(self.pick(items, [items[0].run, higher, tip_run()]), [])
                self.assertEqual((items[0].reason, items[0].state), ("yield", State.RERUN))

    def test_old_macos_reds_go_one_at_a_time(self):
        items = [item(fact(1, wf=MAC, age=3)), item(fact(2, wf=MAC, age=9))]
        runs = [i.run for i in items] + [tip_run()]
        self.assertEqual(self.pick(items, runs), [2])
        in_flight = fact(9, wf=MAC, att=2, status="queued")
        self.assertEqual(self.pick(items, runs + [in_flight]), [])

    def test_priority_has_four_levels(self):
        self.assertEqual(
            [actuate.priority(f, TIP) for f in
             (fact(branch="ci-preflight/x", att=3), fact(sha=TIP, att=2),
              fact(branch="feature"), fact(att=2))], [0, 1, 2, 3])


class YieldLowTest(unittest.TestCase):
    def runs(self):
        return [tip_run(),
                fact(1, wf=MAC, att=2, status="queued"),                     # 舊紅重跑、排隊
                fact(2, wf=MAC, att=2, status="queued"),                     # 舊紅重跑、已開跑
                fact(3, wf=MAC, sha=TIP, att=2, status="queued"),            # main 最新
                fact(4, wf=MAC, branch="ci-preflight/x", att=2, status="queued"),
                fact(5, wf=MAC, branch="feature", status="queued"),          # 其他
                fact(6, wf="ci", att=2, status="queued")]                    # 非 macOS

    def gh(self):
        gh = Gh()
        gh.jobs = {n: [{"id": n, "status": "queued", "steps": []}] for n in range(1, 7)}
        gh.jobs[2] = [{"id": 2, "status": "in_progress", "steps": [{"name": "x"}]}]
        return gh

    def test_only_queued_zero_step_old_reds_are_cancelled(self):
        gh = self.gh()
        self.assertEqual(actuate.yield_low(self.runs(), run=gh, dry_run=False), [1])
        self.assertEqual(gh.writes, [["gh", "run", "cancel", "1"]])

    def test_a_run_that_started_meanwhile_is_left_alone(self):
        gh = self.gh()
        gh.status[1] = "in_progress"
        self.assertEqual(actuate.yield_low(self.runs(), run=gh, dry_run=False), [])
        self.assertEqual(gh.writes, [])

    def test_unreadable_cancels_nothing(self):
        gh = self.gh()
        gh.jobs[2] = [{"id": 2, "status": "queued", "steps": []}]
        gh.fail = "runs/2/"
        with self.assertRaises(ReadError):
            actuate.yield_low(self.runs(), run=gh, dry_run=False)
        self.assertEqual(gh.writes, [])

    def test_dry_run_only_lists(self):
        gh = self.gh()
        self.assertEqual(actuate.yield_low(self.runs(), run=gh, dry_run=True), [1])
        self.assertEqual(gh.writes, [])


class ExecuteTest(unittest.TestCase):
    def test_failed_reruns_failed_jobs_and_cancelled_reruns_everything(self):
        gh = Gh()
        items = [item(fact(1)), item(fact(2, "cancelled"), action="rerun_all")]
        self.assertEqual(actuate.execute(items, run=gh, dry_run=False), [(1, True), (2, True)])
        self.assertEqual(gh.writes, [
            ["gh", "run", "rerun", "1", "--failed"],
            ["gh", "api", "-X", "POST", "repos/{owner}/{repo}/actions/runs/2/rerun"]])

    def test_fork_approval_and_unactionable_items_are_never_rerun(self):
        gh = Gh()
        items = [item(fact(1, "action_required")), item(fact(2, "skipped")),
                 item(fact(3), action=""), item(fact(4), state=State.FIXING),
                 item(fact(5, status="queued"))]
        self.assertEqual(actuate.execute(items, run=gh, dry_run=False), [])
        self.assertEqual(gh.writes, [])

    def test_rejected_rerun_is_reported(self):
        gh = Gh()
        gh.fail = "rerun"
        gh.status[1], gh.attempt = "completed", 1
        self.assertEqual(actuate.execute([item(fact(1))], run=gh, dry_run=False), [(1, False)])

    def test_dry_run_writes_nothing(self):
        gh = Gh()
        self.assertEqual(actuate.execute([item(fact(1))], run=gh, dry_run=True), [(1, True)])
        self.assertEqual(gh.writes, [])

    def reroute_item(self):
        return item(fact(1, "cancelled", wf=MAC, sha=TIP, att=2), action="reroute")

    def test_reroute_dispatches_the_intel_label_once(self):
        gh = Gh()
        self.assertEqual(actuate.execute([self.reroute_item()], run=gh, dry_run=False),
                         [(1, True)])
        self.assertEqual(gh.writes, [["gh", "workflow", "run", "macos-compat-ci.yml", "--ref",
                                      "main", "-f", "macos_runner=macos-15-intel"]])
        gh.writes.clear()
        gh.dispatched = [{"id": 50, "run_attempt": 1}]
        gh.jobs[50] = [{"id": 5, "labels": ["macos-15-intel"]}]
        self.assertEqual(actuate.execute([self.reroute_item()], run=gh, dry_run=False),
                         [(1, True)])
        self.assertEqual(gh.writes, [])

    def test_manual_dispatch_on_the_default_label_does_not_count(self):
        gh = Gh()
        gh.dispatched = [{"id": 50, "run_attempt": 1}]
        gh.jobs[50] = [{"id": 5, "labels": ["macos-latest"]}]
        actuate.execute([self.reroute_item()], run=gh, dry_run=False)
        self.assertEqual(len(gh.writes), 1)

    def test_reroute_needs_the_branch_tip_and_a_readable_history(self):
        for fail, tip in (("", OLD), ("/workflows/", TIP), ("/branches/", TIP)):
            with self.subTest(fail=fail, tip=tip[:1]):
                gh = Gh()
                gh.fail, gh.tips["main"] = fail, tip
                gh.status[1], gh.attempt = "completed", 2
                got = actuate.execute([self.reroute_item()], run=gh, dry_run=False)
                self.assertEqual((got, gh.writes), ([(1, False)], []))


def red(rid=1, *, group="ci|unit|t", state=State.FIXING, issue=0, verdict="", fix=None):
    ev = Evidence(collected=True, group=group, issue=issue, verdict=verdict, fix=fix,
                  failed_tests=("t",), log_tail="boom @someone <!-- x -->")
    return item(fact(rid), action="" if issue else "open_group", state=state, ev=ev)


class GroupIssueTest(unittest.TestCase):
    def test_same_group_key_is_one_issue_however_often_synced(self):
        gh = Gh()
        items = [red(1), red(2), red(3, group="ci|unit|other")]
        first = actuate.sync_groups(items, run=gh, dry_run=False)
        second = actuate.sync_groups(items, run=gh, dry_run=False)
        self.assertEqual(first, second)
        self.assertEqual(len(gh.issues), 2)
        self.assertEqual(sorted(first), ["ci|unit|other", "ci|unit|t"])
        self.assertNotIn("@someone", gh.issues[0]["body"])
        self.assertEqual(gh.issues[0]["body"].count("<!--"), 1)

    def test_verdict_label_is_read_back_open_wins(self):
        gh = Gh()
        actuate.sync_groups([red()], run=gh, dry_run=False)
        gh.issues[0]["labels"] = [{"name": "verdict:rooted"}, {"name": "verdict:open"}]
        got = actuate.sync_groups([red()], run=gh, dry_run=False)
        self.assertEqual(got["ci|unit|t"], (100, "open"))

    def test_closed_by_hand_with_a_live_member_is_reopened(self):
        gh = Gh()
        actuate.sync_groups([red()], run=gh, dry_run=False)
        gh.issues[0]["state"] = "CLOSED"
        gh.writes.clear()
        actuate.sync_groups([red(issue=100)], run=gh, dry_run=False)
        self.assertEqual(gh.writes, [["gh", "issue", "reopen", "100"]])

    def test_closes_only_when_every_member_is_terminal_with_proof_or_rooted(self):
        cases = ((State.FIXING, "rooted", None, False), (State.ARCHIVED, "rooted", None, True),
                 (State.FIXED, "", None, False), (State.FIXED, "", object(), True))
        for state, verdict, fix, closes in cases:
            with self.subTest(state=state, verdict=verdict, fix=bool(fix)):
                gh = Gh()
                actuate.sync_groups([red()], run=gh, dry_run=False)
                if verdict:
                    gh.issues[0]["labels"] = [{"name": f"verdict:{verdict}"}]
                gh.writes.clear()
                member = red(state=state, issue=100, fix=fix)
                actuate.sync_groups([replace(member, action="")], run=gh, dry_run=False)
                self.assertEqual(["gh", "issue", "close", "100"] in gh.writes, closes)

    def test_unreadable_issue_list_creates_nothing(self):
        gh = Gh()
        gh.fail = "issue list"
        with self.assertRaises(ReadError):
            actuate.sync_groups([red()], run=gh, dry_run=False)
        self.assertEqual(gh.writes, [])

    def test_new_issues_are_capped_per_call(self):
        gh = Gh()
        items = [red(n, group=f"g{n}") for n in range(actuate.MAX_NEW_ISSUES + 5)]
        actuate.sync_groups(items, run=gh, dry_run=False)
        self.assertEqual(len(gh.issues), actuate.MAX_NEW_ISSUES)

    def test_dry_run_writes_nothing(self):
        gh = Gh()
        self.assertEqual(actuate.sync_groups([red()], run=gh, dry_run=True), {})
        self.assertEqual(gh.writes, [])


class SignalGroupTest(unittest.TestCase):
    def sig(self, rid, key="ci|unit|t", days=1):
        return {"key": key, "run": rid, "at": (NOW - timedelta(days=days)).isoformat()}

    def test_two_flakes_in_14_days_open_one_group(self):
        gh = Gh()
        rows = [self.sig(1), self.sig(2), self.sig(3, "once"), self.sig(4, ""), self.sig(5, "")]
        got = actuate.sync_signals(rows, run=gh, dry_run=False, now=NOW)
        actuate.sync_signals(rows, run=gh, dry_run=False, now=NOW)
        self.assertEqual((list(got), len(gh.issues)), (["ci|unit|t"], 1))

    def test_one_run_twice_or_one_stale_flake_is_not_enough(self):
        gh = Gh()
        for rows in ([self.sig(1), self.sig(1)], [self.sig(1), self.sig(2, days=15)]):
            self.assertEqual(actuate.sync_signals(rows, run=gh, dry_run=False, now=NOW), {})
        self.assertEqual(gh.writes, [])


class RerouteWorkflowLockTest(unittest.TestCase):
    """改道表 ↔ workflow 的雙向鎖：輸入選項、runs-on 讀輸入、週檢不被改道觸發。"""

    @classmethod
    def setUpClass(cls):
        import yaml  # noqa: PLC0415

        repo = Path(__file__).resolve().parents[2]
        cls.doc = yaml.safe_load(
            (repo / ".github" / "workflows" / "macos-compat-ci.yml").read_text(encoding="utf-8"))

    def test_route_input_offers_label_and_jobs_read_it(self):
        _file, key, label = actuate.ROUTES["macos-compat-ci"]
        on = self.doc.get("on", self.doc.get(True))
        spec = on["workflow_dispatch"]["inputs"][key]
        self.assertEqual(spec["type"], "choice")
        self.assertIn(label, spec["options"])
        self.assertEqual(spec["default"], "macos-latest")
        want = f"${{{{inputs.{key}||'macos-latest'}}}}"
        for job in ("macos-smoke", "macos-unittests"):
            self.assertEqual(self.doc["jobs"][job]["runs-on"], want, job)

    def test_census_stays_on_ubuntu_and_nightly_skips_reroute(self):
        jobs = self.doc["jobs"]
        self.assertEqual(jobs["macos-unittests-census"]["runs-on"], "ubuntu-latest")
        for job in ("macos-nightly-full", "macos-nightly-alert"):
            self.assertIn("inputs.macos_runner == 'macos-latest'", jobs[job]["if"], job)


if __name__ == "__main__":
    unittest.main()
