"""看板處置（TCS-Autopilot §9.13 P2；REQ-AP-CI-44／46）。全程假 gh，不外呼。"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
for _p in (str(_TOOLS), str(_TOOLS / "lib")):
    if _p not in sys.path:
        sys.path.append(_p)

from test_ciwait_board import B, FakeGitHub, board  # noqa: E402

from lib.autopilot import cipreflight  # noqa: E402
from lib.ciwait import actuate, core, decide, once, population  # noqa: E402
from lib.ciwait.model import (  # noqa: E402
    CANCEL_STUCK,
    Evidence,
    Item,
    Policy,
    ReadError,
    RunFact,
    State,
    Trust,
)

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
        self.updated: dict[int, datetime] = {}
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
                              "updated_at": self.updated.get(rid, NOW).isoformat(),
                              "run_attempt": self.attempt}), ""


class ScheduleTest(unittest.TestCase):
    def pick(self, items, runs):
        return [i.run.id for i in actuate.schedule(items, runs, NOW)]

    def test_one_per_workflow_oldest_first(self):
        items = [item(fact(1, age=3)), item(fact(2, age=24)), item(fact(3, wf="other", age=1))]
        self.assertEqual(self.pick(items, [i.run for i in items]), [2, 3])

    def test_a_red_that_keeps_failing_does_not_starve_the_rest(self):
        """沒機器時每次重跑都又紅：剛試過的排到後面，否則最舊那支一直插隊，別支永遠輪不到。"""
        tried = replace(fact(1, age=24), updated_at=NOW - timedelta(hours=1))
        items = [item(tried), item(fact(2, age=9)), item(fact(3, age=3))]
        self.assertEqual(self.pick(items, [i.run for i in items]), [2])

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
        for higher in (fact(9, wf=MAC, branch="ci-preflight/x", status="queued", age=0.01),
                       fact(9, wf=MAC, sha=TIP, status="in_progress"),
                       fact(9, wf=MAC, branch="feature", status="queued", age=0.01)):
            with self.subTest(higher.branch, status=higher.status):
                items = [item(fact(1, wf=MAC))]
                self.assertEqual(self.pick(items, [items[0].run, higher, tip_run()]), [])
                self.assertEqual((items[0].reason, items[0].state), ("yield", State.RERUN))

    def test_old_macos_reds_go_one_at_a_time(self):
        items = [item(fact(1, wf=MAC, age=3)), item(fact(2, wf=MAC, age=9))]
        runs = [i.run for i in items] + [tip_run()]
        self.assertEqual(self.pick(items, runs), [2])
        in_flight = fact(9, wf=MAC, att=2, status="queued", age=0.01)
        self.assertEqual(self.pick(items, runs + [in_flight]), [])

    def test_a_dead_queue_blocks_nobody_and_its_cancel_never_waits(self):
        """2026-12-24 起一支幽靈排隊讓 11 筆 macOS 舊紅全部讓路，兩天一筆都沒重跑。"""
        ghost = fact(9, wf=MAC, att=3, branch="ci-preflight/x", status="queued", age=2)
        items = [item(fact(1, wf=MAC)), item(ghost, action=CANCEL_STUCK)]
        runs = [i.run for i in items] + [tip_run()]
        self.assertEqual(self.pick(items, runs), [9, 1])
        alive = fact(8, wf=MAC, sha=TIP, status="in_progress", age=0.01)
        self.assertEqual(self.pick(items, [*runs, alive]), [9])
        self.assertEqual(items[0].reason, "yield", "有別支真的在跑，舊紅照舊讓路")

    def test_priority_has_four_levels(self):
        self.assertEqual(
            [actuate.priority(f, TIP) for f in
             (fact(branch="ci-preflight/x", att=3), fact(sha=TIP, att=2),
              fact(branch="feature"), fact(att=2))], [0, 1, 2, 3])


class NothingIsCancelledTest(unittest.TestCase):
    def test_only_a_dead_queue_is_ever_cancelled(self):
        """S2 P1-6：讓機器時取消舊紅重跑，會把它變成我們自己造的 `cancelled`。唯一例外＝從沒開始的
        幽靈排隊（`actuate._cancel`）：不取消，GitHub 也不准重跑它。"""
        root = Path(__file__).resolve().parents[2]
        files = [p for d in ("tools/lib/ciwait", "tools/lib/autopilot")
                 for p in (root / d).glob("*.py")]
        files += [root / "tools/ci_wait.py", *(root / ".github/workflows").glob("*.yml")]
        self.assertGreater(len(files), 40)
        verbs = re.compile(r"""["']run["'],\s*["']cancel["']|gh run cancel|/cancel\b""")
        hits = [p.name for p in files for _ in verbs.findall(p.read_text(encoding="utf-8"))]
        self.assertEqual(hits, ["actuate.py"])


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

    def test_a_dead_queue_is_reread_right_before_it_is_cancelled(self):
        """清單是幾分鐘前的：這期間開始跑了、或剛有人按了重跑（仍是 queued），都不准取消。"""
        ghost = item(fact(1, att=3, status="queued", age=2), action=CANCEL_STUCK)
        listed = ghost.run.updated_at
        for seen, moved, sent in (("queued", listed, 1), ("queued", NOW, 0),
                                  ("in_progress", listed, 0), ("completed", listed, 0)):
            with self.subTest(seen, moved=moved):
                gh = Gh()
                gh.status[1], gh.updated[1] = seen, moved
                self.assertEqual(actuate.execute([ghost], run=gh, dry_run=False), [(1, True)])
                self.assertEqual([w[-1] for w in gh.writes],
                                 ["repos/{owner}/{repo}/actions/runs/1/cancel"] * sent)
        gh, errors = Gh(), {}
        gh.fail, gh.updated[1] = "/cancel", listed
        self.assertEqual(actuate.execute([ghost], run=gh, dry_run=False, errors=errors),
                         [(1, False)])
        self.assertIn("500", errors[1])

    def test_a_dead_queue_already_settled_is_still_cancelled(self):
        """結了案的幽靈也要收掉，不然 GitHub 頁面上永遠掛著一支「排隊中」；跑完的不動。"""
        for status, sent in (("queued", 1), ("completed", 0)):
            with self.subTest(status):
                ghost = item(fact(1, att=3, status=status, age=2), action=CANCEL_STUCK,
                             state=State.FIXED)
                gh = Gh()
                gh.status[1], gh.updated[1] = "queued", ghost.run.updated_at
                actuate.execute([ghost], run=gh, dry_run=False)
                self.assertEqual(len(gh.writes), sent)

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

    def test_an_attempt_already_on_intel_is_rerun_not_dispatched(self):
        for done, sent in (("cancelled", False), ("success", True)):
            with self.subTest(done):
                gh = Gh()
                gh.status[1], gh.attempt = "completed", 2
                gh.jobs[1] = [{"id": 5, "conclusion": done, "labels": ["macos-15-intel"]}]
                actuate.execute([self.reroute_item()], run=gh, dry_run=False)
                self.assertEqual(any("workflow" in w for w in gh.writes), sent, gh.writes)
                rerun = any(w[-1].endswith("/rerun") for w in gh.writes)
                self.assertEqual(rerun, not sent)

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


def red(rid=1, *, group="ci|unit|t", state=State.FIXING, issue=0, verdict="", fix=None,
        tail="boom @someone <!-- x -->"):
    ev = Evidence(collected=True, group=group, issue=issue, verdict=verdict, fix=fix,
                  failed_tests=("t",), log_tail=tail)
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
                rows = [{"issue": 100, "fix": "f" * 40, "at": NOW.isoformat(),
                         "proof": "run:1/tests:1", "runs": [1]}] if verdict else []
                gh.writes.clear()
                member = red(state=state, issue=100, fix=fix)
                seen = replace(member.evidence, covered=True, verdict_at=NOW.isoformat())
                actuate.sync_groups([replace(member, action="", evidence=seen)], run=gh,
                                    dry_run=False, rows=rows)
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


class ForgedMarkerTest(unittest.TestCase):
    """外人控得到 log／測試名／workflow 名；不得藉此把別群的紅綁到自己那張 Issue。"""

    KEY = "ci|unit|victim"

    def evil(self):
        return f"<!<!---- ci-group:{actuate._digest(self.KEY)} ---->>"  # noqa: SLF001

    def test_nested_comment_in_log_cannot_hijack_another_group(self):
        gh = Gh()
        first = actuate.sync_groups([red(1, group="evil|g", tail=self.evil())], run=gh,
                                    dry_run=False)
        both = actuate.sync_groups([red(1, group="evil|g", tail=self.evil()),
                                    red(2, group=self.KEY)], run=gh, dry_run=False)
        self.assertEqual(len(gh.issues), 2)
        self.assertNotEqual(both[self.KEY][0], first["evil|g"][0])
        self.assertEqual(gh.issues[0]["body"].count("<"), 1, "只剩機制自己的首行標記")

    def test_only_the_first_body_line_is_a_marker(self):
        gh = Gh()
        mark = actuate._digest(self.KEY)  # noqa: SLF001
        gh.issues = [{"number": 7, "state": "OPEN", "labels": [], "closedAt": None,
                      "title": "t", "body": f"說明\n<!-- ci-group:{mark} -->"}]
        got = actuate.sync_groups([red(1, group=self.KEY)], run=gh, dry_run=False)
        self.assertNotEqual(got[self.KEY][0], 7)

    def test_title_and_group_line_carry_no_markup(self):
        gh = Gh()
        actuate.sync_groups([red(1, group="wf <!-- x --> @a|`b`|t")], run=gh, dry_run=False)
        for text in (gh.issues[0]["title"], gh.issues[0]["body"].split("\n")[1]):
            for bad in ("<", ">", "`", "@a"):
                self.assertNotIn(bad, text)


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


class TestQuietFlaky(unittest.TestCase):
    """主控裁決 B：偶發群 14 天沒再犯自看板淡出，固定 Issue 仍留一行數目。"""

    def test_open_flaky_issues_without_a_recent_hit_are_counted(self):
        gh, maker = Gh(), SignalGroupTest("sig")
        actuate.sync_signals([maker.sig(1), maker.sig(2)], run=gh, dry_run=False, now=NOW)
        for rows, expected in (([], 1), ([maker.sig(1, days=15)], 1), ([maker.sig(3)], 0)):
            quiet: list[int] = []
            actuate.sync_signals(rows, run=gh, dry_run=False, now=NOW, quiet=quiet)
            self.assertEqual(len(quiet), expected, rows)
        gh.issues[0]["state"] = "CLOSED"
        actuate.sync_signals([], run=gh, dry_run=False, now=NOW, quiet=quiet)
        self.assertEqual(quiet, [])

    def test_the_fixed_issue_says_how_many_are_quiet(self):
        state = actuate.board.Board(generated_at=NOW, trust=Trust(ok=True), items=[],
                                    quiet_flaky=2)
        text = actuate.board.render_issue(state, NOW)
        self.assertIn("另有 2 個偶發群已 14 天未再犯，Issue 仍開", text)
        self.assertEqual(actuate.board.from_json(actuate.board.to_json(state)).quiet_flaky, 2)


class VerdictGh(Gh):
    """再加 `issue view`、提交查詢與 compare（`ancestors`＝(祖先, 後代) 的集合）。"""

    MAIN = "m" * 40

    def __init__(self, fix="f" * 40):
        super().__init__()
        self.fix, self.ancestors = fix, {(fix, self.MAIN)}
        self.issues = [{"number": 5, "state": "OPEN", "title": "t", "body": "b",
                        "closedAt": None, "labels": [{"name": "ci-defect"}]}]
        self.hub = FakeGitHub()          # 看板分支：判定寫在這裡
        assert B.save(board(guarded_at=NOW.isoformat()), self.hub)

    def __call__(self, argv):
        if any("/git/" in a for a in argv):
            return self.hub(argv)
        if argv[1:3] == ["issue", "view"]:
            row = next((i for i in self.issues if str(i["number"]) == argv[3]), None)
            return (0, json.dumps(row), "") if row else (1, "", "no such issue")
        path = argv[-1]
        if "/actions/workflows/" in path:  # 修復提交之後、同 workflow 的 main 綠
            when = NOW.isoformat()
            return 0, json.dumps({"workflow_runs": [{
                "id": 900, "status": "completed", "conclusion": "success", "event": "push",
                "head_branch": "main", "head_sha": self.fix, "created_at": when,
                "updated_at": when}]}), ""
        if "/attempts/" in path:
            return 0, json.dumps({"total_count": 1, "jobs": [
                {"id": 90, "name": "unit", "conclusion": "success", "steps": []}]}), ""
        if path.endswith("/jobs/90/logs"):
            return 0, "PASSED t\n", ""
        if "/commits/" in path:
            sha = path.rsplit("/", 1)[1]
            return (0, json.dumps({"sha": self.fix, "files": [{"filename": "src/fix.py"}]}),
                    "") if self.fix.startswith(sha) else (1, "", "gh: Not Found (HTTP 404)")
        if "/compare/" in path:
            base, head = path.split("/compare/")[1].split("?")[0].split("...")
            base = self.MAIN if base == "main" else base
            if base == head:
                status = "identical"
            elif (base, head) in self.ancestors:
                status = "ahead"
            elif (head, base) in self.ancestors:
                status = "behind"
            else:
                status = "diverged"
            return 0, json.dumps({"status": status}), ""
        return super().__call__(argv)


class VerdictTest(unittest.TestCase):
    def say(self, gh, verdict, proof, members=()):
        return actuate.set_verdict(5, verdict, proof, members=list(members), run=gh)

    def test_rooted_needs_a_fix_commit_on_main(self):
        for proof in ("已經好了", "修在 " + "b" * 12):
            gh = VerdictGh()
            rc, line = self.say(gh, "rooted", proof)
            self.assertNotEqual(rc, 0, line)
            self.assertEqual(gh.writes, [])
        gh = VerdictGh()
        gh.ancestors = set()
        rc, line = self.say(gh, "rooted", "f" * 12)
        self.assertEqual(rc, 1, line)
        self.assertIn("not-on-main", line)
        self.assertEqual(gh.writes, [])

    def test_a_fix_the_red_commit_already_had_is_no_fix(self):
        gh = VerdictGh()
        gh.ancestors.add((gh.fix, OLD))
        rc, line = self.say(gh, "rooted", gh.fix, members=[red(1, issue=5)])
        self.assertEqual(rc, 1, line)
        self.assertEqual(gh.writes, [])

    def test_accepted_verdict_replaces_the_label_and_leaves_the_proof(self):
        gh = VerdictGh()
        rc, line = self.say(gh, "rooted", f"{gh.fix[:12]} <!-- x --> @a",
                            members=[red(1, issue=5)])
        self.assertEqual(rc, 0, line)
        self.assertEqual([(r["issue"], r["fix"], r["runs"]) for r in B.load(gh.hub).verdicts],
                         [(5, gh.fix, [1])], "看板上的紀錄才算數")
        edit = next(w for w in gh.writes if w[1:3] == ["issue", "edit"])
        self.assertEqual(edit[edit.index("--add-label") + 1], "verdict:rooted")
        self.assertIn("verdict:open", edit[edit.index("--remove-label") + 1])
        note = next(w for w in gh.writes if w[1:3] == ["issue", "comment"])[-1]
        self.assertIn(gh.fix[:12], note)
        self.assertNotIn("<", note)
        self.assertNotIn("@a", note)
        self.assertFalse([w for w in gh.writes if w[1:3] == ["issue", "close"]],
                         "有未終態成員：關閉交給看板")

    def test_open_takes_any_explanation_but_not_an_empty_one(self):
        self.assertEqual(self.say(VerdictGh(), "open", "  ")[0], 1)
        self.assertEqual(self.say(VerdictGh(), "open", "仍會重現")[0], 0)
        self.assertEqual(self.say(VerdictGh(), "fixed", "x")[0], 1)

    def test_only_defect_issues_take_a_verdict(self):
        gh = VerdictGh()
        gh.issues[0]["labels"] = []
        self.assertEqual(self.say(gh, "open", "仍會重現")[0], 1)
        gh.issues = []
        self.assertEqual(self.say(gh, "open", "仍會重現")[0], 3)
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
        # 重跑換 Intel：排不到 arm64 的紅再排同一種機器多半再撞一次，main 自己的紅才轉得了綠
        want = f"${{{{github.run_attempt>1&&'{label}'||inputs.{key}||'macos-latest'}}}}"
        for job in ("macos-smoke", "macos-unittests", "macos-nightly-full"):
            self.assertEqual(self.doc["jobs"][job]["runs-on"], want, job)

    def test_census_stays_on_ubuntu_and_nightly_skips_reroute(self):
        jobs = self.doc["jobs"]
        self.assertEqual(jobs["macos-unittests-census"]["runs-on"], "ubuntu-latest")
        for job in ("macos-nightly-full", "macos-nightly-alert"):
            self.assertIn("inputs.macos_runner == 'macos-latest'", jobs[job]["if"], job)


class ReplayGh:
    """以 2026-12-23 真實 run（51396249438）的每次執行時長重放：誰在何時要求重跑，下一次就從那
    一刻起跑同樣久、得到同樣結果。當晚是另派一支手動 run 放行；手動派的現在代替不了推送那次
    （OI-20261230-002），第 3 次改用當晚那支在 Intel 上跑綠的時長（重跑自動換 Intel）。"""

    ORIGINAL, DISPATCHED = 51396249438, 51411861597
    SHA, BRANCH = "66d8fc907779" + "0" * 28, "ci-preflight/66d8fc907779"
    #: (run, attempt) → (執行秒數, 結論)
    TRUTH = {(ORIGINAL, 1): (1291, "failure"), (ORIGINAL, 2): (1236, "failure"),
             (ORIGINAL, 3): (1485, "success")}
    T0 = datetime(2026, 12, 23, 17, 36, 22, tzinfo=UTC)

    def __init__(self):
        self.now = self.T0
        self.runs: dict[int, dict] = {}
        self.actions: list[tuple[str, str]] = []
        self._start(self.ORIGINAL, 1, "push")

    def _start(self, rid, attempt, event):
        seconds, result = self.TRUTH.get((rid, attempt), (1300, "failure"))
        self.runs[rid] = {"attempt": attempt, "event": event, "made": self.now,
                          "end": self.now + timedelta(seconds=seconds), "result": result}

    def row(self, rid):
        run = self.runs[rid]
        done = self.now >= run["end"]
        return {"id": rid, "name": MAC, "path": "m.yml", "event": run["event"],
                "head_branch": self.BRANCH, "head_sha": self.SHA, "run_attempt": run["attempt"],
                "status": "completed" if done else "in_progress",
                "conclusion": run["result"] if done else None,
                "created_at": run["made"].isoformat(),
                "updated_at": (run["end"] if done else self.now).isoformat(), "html_url": ""}

    def __call__(self, argv):
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        stamp = self.now.strftime("%H:%M")
        if argv[1:3] == ["run", "list"]:
            rows = [self.row(r) for r in self.runs]
            return ok([{"databaseId": r["id"], "workflowName": MAC, "status": r["status"],
                        "conclusion": r["conclusion"], "headSha": self.SHA,
                        "headBranch": self.BRANCH, "attempt": r["run_attempt"],
                        "event": r["event"], "createdAt": r["created_at"]} for r in rows])
        if argv[1:3] == ["run", "rerun"]:
            rid = int(argv[3])
            if self.now < self.runs[rid]["end"]:
                return 1, "", "run is already running"
            self.actions.append((stamp, f"rerun {rid}"))
            self._start(rid, self.runs[rid]["attempt"] + 1, self.runs[rid]["event"])
            return 0, "", ""
        if argv[1:3] == ["workflow", "run"]:
            self.actions.append((stamp, "reroute"))
            self._start(self.DISPATCHED, 1, "workflow_dispatch")
            return 0, "", ""
        path = argv[-1]
        if "/check-runs/" in path:
            return ok([{"message": "The job was not acquired by Runner of type hosted"}])
        if "/branches/" in path:
            return ok({"commit": {"sha": self.SHA}})
        if "/workflows/" in path:
            rows = [self.row(r) for r in self.runs if r == self.DISPATCHED]
            return ok({"total_count": len(rows), "workflow_runs": rows})
        rid = int(path.split("/actions/runs/")[1].split("/")[0])
        if "/jobs" not in path:
            return ok(self.row(rid))
        parts = path.split("/attempts/")
        attempt = int(parts[1].split("/")[0]) if len(parts) > 1 else self.runs[rid]["attempt"]
        green = self.TRUTH.get((rid, attempt), (0, "failure"))[1] == "success"
        job = {"id": rid + attempt, "name": "smoke", "steps": [], "runner_name": "",
               "conclusion": "success" if green else "cancelled",
               "labels": ["macos-15-intel"] if rid == self.DISPATCHED else ["macos-latest"]}
        return ok({"total_count": 1, "jobs": [job]})


class PreflightReplayTest(unittest.TestCase):
    """P1-6：預跑等待端自己重跑與改派，守護（每分鐘都試的最積極版本）只當後備。"""

    def test_last_night_passes_no_later_than_before_and_nothing_runs_twice(self):
        hub = ReplayGh()
        prior: dict[int, Item] = {}

        def guard():
            facts = [population._fact(hub.row(r)) for r in list(hub.runs)]
            items = []
            for f in facts:
                if f.status == "completed" and f.conclusion != "success":
                    ev = Evidence(collected=True, category="cloud-capacity", branch_tip=True,
                                  capacity_streak=min(f.attempt, 2))
                    prior[f.id] = decide.decide(f, ev, Policy(), prior.get(f.id), hub.now)
                    items.append(prior[f.id])
            actuate.execute(actuate.schedule(items, facts, hub.now), run=hub, dry_run=False)

        def sleep(seconds):
            end = hub.now + timedelta(seconds=seconds)
            while hub.now < end:
                hub.now = min(end, hub.now + timedelta(seconds=60))
                guard()

        def ci_wait(_main, args, emit):
            common = {"run": hub, "now": lambda: hub.now, "emit": emit}
            lines: list[str] = []
            common["emit"] = lines.append
            if "--once" in args:
                rc = once.run_once(once.OnceOptions(sha=hub.SHA, workflows=(MAC,)), **common)
            else:
                rc = core.wait(core.Options(sha=hub.SHA, timeout_min=90, workflows=(MAC,)),
                               sleep=sleep, **common)
            return cipreflight.CiResult(rc, cipreflight.parse_verdict(lines))

        backend = cipreflight.Backend(ci_wait=ci_wait, sleep=sleep,
                                      clock=lambda: (hub.now - hub.T0).total_seconds())
        with tempfile.TemporaryDirectory(prefix="ciwait_replay_trace_") as trace, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": trace}):
            state, reason, _res = cipreflight._settle(  # noqa: SLF001
                hub.SHA, [MAC], Path("."), backend, lambda _s: None)
        self.assertEqual((state, reason), ("green", ""), hub.actions)
        # 舊做法昨晚 20:01:39 轉綠、下一次輪詢（60 秒內）放行
        self.assertLessEqual(hub.now, datetime(2026, 12, 23, 20, 3, tzinfo=UTC), hub.actions)
        self.assertEqual([what for _at, what in hub.actions],
                         [f"rerun {hub.ORIGINAL}"] * 2, hub.actions)


class PushRunKeepsItsOwnRerunTest(unittest.TestCase):
    """手動派的那次不能代替推送那次（OI-20261230-002）：推送紅照樣自己重跑、不另派。"""

    def test_a_newer_hand_run_does_not_take_over_a_preflight_push_red(self):
        red_push = fact(1, "cancelled", branch="ci-preflight/x", att=2)
        items = [item(red_push)]
        other = fact(2, "success", branch="ci-preflight/x", event="workflow_dispatch", age=4)
        self.assertEqual([i.run.id for i in actuate.schedule(items, [red_push, other], NOW)], [1])

    def test_a_push_red_without_machines_is_rerun_not_redispatched(self):
        for event, action in (("push", "rerun_all"), ("workflow_dispatch", "reroute")):
            run = fact(1, "cancelled", wf=MAC, sha=TIP, att=2, event=event)
            starved = Evidence(collected=True, category="cloud-capacity", branch_tip=True,
                               capacity_streak=2)
            got = decide.decide(run, starved, Policy(), None, NOW + timedelta(days=1))
            self.assertEqual(got.action, action, event)


class QaScheduleTest(unittest.TestCase):
    def test_the_running_guard_does_not_block_rerunning_its_own_red(self):
        """P1-5：守護執行中，`ci-red-guard` 一定有一支在跑——那支是自己。"""
        items = [item(fact(1, wf="ci-red-guard"))]
        me = fact(9, wf="ci-red-guard", status="in_progress", age=0.01)
        follower = fact(10, wf="ci-red-guard", status="pending", age=0.0)
        runs = [items[0].run, me, follower]
        self.assertEqual(actuate.schedule(items, runs, NOW), [])
        got = actuate.schedule(items, runs, NOW, self_id=9)
        self.assertEqual([i.run.id for i in got], [1])
        other = fact(11, wf="ci-red-guard", status="in_progress", age=0.01)
        self.assertEqual(actuate.schedule(items, runs + [other], NOW, self_id=9), [])

    def test_rerun_refused_because_someone_already_did_it_is_not_a_failure(self):
        gh = Gh()
        gh.fail = "run rerun"
        gh.status[1], gh.attempt = "in_progress", 2
        errors: dict[int, str] = {}
        self.assertEqual(actuate.execute([item(fact(1))], run=gh, dry_run=False, errors=errors),
                         [(1, True)])
        self.assertEqual(errors, {})


if __name__ == "__main__":
    unittest.main()
