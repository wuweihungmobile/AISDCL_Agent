"""雲端紅燈守護的判準鎖（APD §21.15；REQ-AP-CI-29～32；OI-20261218-020）。

受測：`tools/lib/ciwait/cloudguard.py`、`facts.py`、`brief.py`、`heal.fetch_window_runs`、
`.github/workflows/ci-red-guard.yml`。gh／git 一律注入假 runner（有狀態的 Issue），不外呼。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.ciwait import (  # noqa: E402
    brief,
    capacity,
    classify,
    cloudguard,
    facts,
    heal,
    mainred,
    redaudit,
    sweep,
    tracking,
)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
MAC = "macos-compat-ci"
SHA_A, SHA_B = "a" * 40, "b" * 40
NOTE = "The job was not acquired by Runner of type hosted even after multiple attempts"


def _ts(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(rid, concl="failure", *, sha=SHA_A, wf=MAC, att=1, hours=5.0,
         status="completed", event="push"):
    return {"databaseId": rid, "workflowName": wf, "conclusion": concl, "status": status,
            "headSha": sha, "headBranch": "main", "attempt": att, "createdAt": _ts(hours),
            "updatedAt": _ts(hours - 0.5), "startedAt": _ts(hours - 0.4), "event": event,
            "url": f"https://example.invalid/runs/{rid}"}


def _cap(jid):
    return {"id": jid, "name": f"macOS {jid}", "conclusion": "cancelled", "steps": [],
            "runner_name": "", "head_branch": "main"}


def _bad(jid):
    return {"id": jid, "name": "test", "conclusion": "failure", "steps": [{"n": 1}],
            "runner_name": "r", "head_branch": "main"}


class FakeGitHub:
    """有狀態的假 gh：run 清單、各 attempt 的 job、annotation、Issue。"""

    def __init__(self, runs=(), jobs=None, annotations=(), ancestor=True):
        self.runs, self.jobs = list(runs), dict(jobs or {})
        self.annotations, self.ancestor = set(annotations), ancestor
        self.issues: list[dict] = []
        self.calls: list[list[str]] = []
        self.fail: set[str] = set()
        self.log = ""

    def writes(self):
        verbs = (["run", "rerun"], ["workflow", "run"], ["label", "create"],
                 ["issue", "create"], ["issue", "edit"], ["issue", "close"], ["issue", "comment"],
                 ["issue", "reopen"])
        return [c[1:3] for c in self.calls if c[1:3] in verbs]

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return (0 if self.ancestor else 1), "", ""
        key = " ".join(argv[1:3])
        if key in self.fail:
            return 1, "", "boom"
        if key == "run list":
            return 0, json.dumps(self.runs), ""
        if key == "run view":
            if "--log-failed" not in argv:
                hit = [r for r in self.runs if str(r["databaseId"]) == argv[3]]
                return (0, json.dumps(hit[0]), "") if hit else (1, "", "")
            return 0, self.log, ""
        if key == "issue list":
            return 0, json.dumps(self.issues), ""
        if key == "issue create":
            self.issues.append({"number": len(self.issues) + 1, "state": "OPEN",
                                "title": argv[argv.index("--title") + 1],
                                "body": argv[argv.index("--body") + 1]})
        elif argv[1] == "issue":
            issue = self.issues[int(argv[3]) - 1]
            if "--add-assignee" in argv:
                issue.setdefault("assignees", []).append(argv[argv.index("--add-assignee") + 1])
            elif argv[2] == "edit":
                issue["body"] = argv[argv.index("--body") + 1]
            elif argv[2] == "comment":
                issue.setdefault("comments", []).append({"body": argv[argv.index("--body") + 1]})
            else:
                issue["state"] = "OPEN" if argv[2] == "reopen" else "CLOSED"
        elif argv[1] == "api":
            return self._api(argv[2])
        return 0, "", ""

    def _api(self, path):
        if "/attempts/" in path:
            rid = path.split("/runs/")[1].split("/")[0]
            att = path.split("/attempts/")[1].split("/")[0]
            return 0, json.dumps({"jobs": self.jobs.get(f"{rid}:{att}", [])}), ""
        if path.endswith("/annotations"):
            jid = int(path.split("/check-runs/")[1].split("/")[0])
            hit = [{"message": NOTE}] if jid in self.annotations else []
            return 0, json.dumps(hit), ""
        return 1, "", ""


def _guard(gh, **kw):
    out: list[str] = []
    rc = cloudguard.run_guard(since_days=14, branch="main", run=gh, emit=out.append,
                              now=lambda: NOW, **kw)
    return rc, out


class CloudGuardTest(unittest.TestCase):
    def test_scheduled_capacity_red_is_rerun_without_issue(self):
        """WHY：排程型容量紅此前零處置；守護重跑一次，處理中不開 Issue、守護本身 rc 0。"""
        gh = FakeGitHub([_run(1, "cancelled", event="schedule", hours=1)], {"1:1": [_cap(11)]},
                        [11])
        rc, out = _guard(gh)
        self.assertEqual(rc, 0)
        self.assertEqual(gh.writes(), [["run", "rerun"]])
        self.assertEqual(gh.issues, [])
        self.assertIn("CI_CLOUD_GUARD=pending", out[-1])

    def test_defect_red_after_rerun_opens_one_issue_then_stays_quiet_then_closes(self):
        """WHY：單一追蹤 Issue 不洗版；轉綠自動關；之後再紅重開同一張而非另開。"""
        gh = FakeGitHub([_run(2, att=2)], {"2:2": [_bad(22)], "2:1": [_bad(21)]})
        rc, out = _guard(gh)
        self.assertEqual((rc, gh.writes()), (0, [["label", "create"], ["issue", "create"]]))
        self.assertIn("issue=created", out[-1])
        self.assertIn("run 2", gh.issues[0]["body"])
        gh.calls.clear()
        _rc, again = _guard(gh)
        self.assertEqual(gh.writes(), [])
        self.assertIn("issue=unchanged", again[-1])
        gh.runs = [_run(2, "success", att=3)]
        gh.jobs["2:3"] = [_green_job(23)]
        _rc, closed = _guard(gh)
        self.assertIn("issue=closed", closed[-1])
        self.assertEqual(gh.issues[0]["state"], "CLOSED")
        gh.runs = [_run(3, att=2, sha=SHA_B)]
        gh.jobs.update({"3:2": [_bad(32)], "3:1": [_bad(31)]})
        _rc, reopened = _guard(gh)
        self.assertIn("issue=reopened", reopened[-1])
        self.assertEqual(len(gh.issues), 1)

    def test_rerun_in_flight_does_not_close_the_issue(self):
        """WHY：重跑中的紅暫時離開紅母體；此時關 Issue、失敗後再開＝洗版。"""
        gh = FakeGitHub([_run(2, None, att=3, status="in_progress")])
        gh.issues = [{"number": 1, "state": "OPEN", "title": cloudguard.TITLE,
                      "body": cloudguard.render_body([])}]
        _rc, out = _guard(gh)
        self.assertEqual(gh.writes(), [])
        self.assertIn("CI_CLOUD_GUARD=pending", out[-1])

    def test_one_rerun_per_workflow_and_none_while_workflow_is_busy(self):
        """WHY：同 ref 的 cancel-in-progress 讓第二支重跑取消第一支（或取消新推送的 run）。"""
        reds = [_run(5, hours=9), _run(6, sha=SHA_B, hours=3)]
        jobs = {"5:1": [_bad(51)], "6:1": [_bad(61)]}
        gh = FakeGitHub(reds, jobs, ancestor=False)
        _guard(gh)
        rerun = [c[3] for c in gh.calls if c[1:3] == ["run", "rerun"]]
        self.assertEqual(rerun, ["6"])
        busy = FakeGitHub([*reds, _run(7, None, status="queued", hours=0.1)], jobs,
                          ancestor=False)
        _guard(busy)
        self.assertEqual([c for c in busy.writes() if c == ["run", "rerun"]], [])

    def test_rejected_rerun_does_not_turn_guard_red(self):
        """WHY：本機同時重跑同一支時 GitHub 拒絕第二次，屬無害。"""
        gh = FakeGitHub([_run(1, "cancelled")], {"1:1": [_cap(11)]}, [11])
        gh.fail = {"run rerun"}
        rc, _out = _guard(gh)
        self.assertEqual(rc, 0)

    def test_unreadable_github_or_issue_write_failure_is_rc3(self):
        for broken in ("run list", "issue list", "issue create"):
            gh = FakeGitHub([_run(2, att=2)], {"2:2": [_bad(22)], "2:1": [_bad(21)]})
            gh.fail = {broken}
            rc, out = _guard(gh)
            self.assertEqual(rc, 3, broken)
            self.assertIn("CI_CLOUD_GUARD=unknown", out[-1])

    def test_dry_run_writes_nothing(self):
        gh = FakeGitHub([_run(2, att=2)], {"2:2": [_bad(22)], "2:1": [_bad(21)]})
        rc, out = _guard(gh, dry_run=True)
        self.assertEqual((rc, gh.writes()), (0, []))
        self.assertIn("issue=would-created dry_run=1", out[-1])

    def test_only_cancelled_guard_runs_are_left_out(self):
        """WHY：併發擠掉的 cancelled 不是紅；守護真的 failure 是失效訊號。"""
        wf = redaudit.GUARD_WORKFLOW
        for concl, listed in (("cancelled", 0), ("failure", 1)):
            gh = FakeGitHub([_run(9, concl, wf=wf, event="schedule")], {"9:1": [_bad(9)]})
            _rc, out = _guard(gh)
            self.assertIn(f"listed={listed}", out[-1], concl)


class FactsTest(unittest.TestCase):
    def test_capacity_attempts_translate_into_budget_and_backoff(self):
        """WHY：GitHub runner 上沒有本機痕跡；重跑次數只能由 attempt 推得。"""
        r = _run(1, "cancelled", att=4, hours=2)
        gh = FakeGitHub([r], {f"1:{a}": [_cap(a)] for a in range(1, 5)}, range(1, 5))
        rows = facts.facts_rows([r], [r], gh, NOW)
        self.assertEqual([x["event"] for x in rows],
                         ["ci_rerun", "ci_rerun", "ci_backoff_rerun"])

    def test_old_capacity_red_is_escalated_and_defect_history_blocks_rerun(self):
        r = _run(1, "cancelled", att=2, hours=30)
        gh = FakeGitHub([r], {"1:1": [_cap(1)], "1:2": [_cap(2)]}, [1, 2])
        self.assertIn("ci_backoff_escalated",
                      [x["event"] for x in facts.facts_rows([r], [r], gh, NOW)])
        d = _run(2, att=2)
        gh = FakeGitHub([d], {"2:1": [_bad(1)], "2:2": [_bad(2)]})
        self.assertEqual([x["event"] for x in facts.facts_rows([d], [d], gh, NOW)],
                         ["ci_heal_rerun"])

    def test_locally_recorded_attempt_is_not_counted_twice(self):
        rows = [{"run": 1, "attempt": 1}, {"run": 1, "attempt": 2}, {"run": 0, "attempt": 0}]
        self.assertEqual(facts.unrecorded(rows, [{"run": 1, "attempt": 1}]), rows[1:])


class WindowFetchTest(unittest.TestCase):
    def test_full_window_tops_up_each_red_status(self):
        """WHY（OI-20261218-020③）：撈滿總量時更舊的紅被截掉。"""
        seen = []

        def gh(argv):
            seen.append(argv)
            if "--status" not in argv:
                return 0, json.dumps([{"databaseId": i} for i in range(heal.RUN_LIMIT)]), ""
            old = [{"databaseId": 9999}] if "failure" in argv else []
            return 0, json.dumps(old), ""
        runs, full = heal.fetch_window_runs(gh, "main", "2026-12-08")
        self.assertIn(9999, [r["databaseId"] for r in runs])
        self.assertEqual((full, len(seen)), (False, 1 + len(heal.RED_STATUSES)))

    def test_top_up_failure_is_unreadable_not_partial(self):
        def gh(argv):
            if "--status" in argv:
                return 1, "", "x"
            return 0, json.dumps([{"databaseId": 1}] * heal.RUN_LIMIT), ""
        self.assertEqual(heal.fetch_window_runs(gh, "main", "d"), (None, False))


class InProgressBoundaryTest(unittest.TestCase):
    def test_owner_expires_right_after_in_progress_max(self):
        """WHY（OI-20261218-020①）：上限邊界須有專屬測試（含端點算有主，超過 1 分即無主）。"""
        def owner(age_min):
            red = _run(1, hours=20)
            live = _run(2, None, status="in_progress", hours=age_min / 60)
            live["createdAt"] = (NOW - timedelta(minutes=age_min)).isoformat()
            rows = redaudit.audit([red, live], now=NOW, minutes=30, trace_rows=[], oir=None,
                                  branches=[], fixed={}, is_ancestor=lambda a, b: False)
            return rows[0].owner
        self.assertEqual(owner(redaudit.IN_PROGRESS_MAX_MIN), "in_progress:2")
        self.assertEqual(owner(redaudit.IN_PROGRESS_MAX_MIN + 1), "")


def _green_job(jid, name="test"):
    return {"id": jid, "name": name, "conclusion": "success"}


def _defect(rid=2, **kw):
    """已重跑過一次仍紅的真缺陷 run 與其各 attempt 的 job。"""
    return _run(rid, att=2, **kw), {f"{rid}:2": [_bad(rid)], f"{rid}:1": [_bad(rid)]}


class ReviewRegressionTest(unittest.TestCase):
    """獨立 QA 退件（P1×4、P2）的重現；每條在修前為紅。"""

    def test_push_green_does_not_prove_a_scheduled_red(self):
        """WHY：push 沒跑 nightly job；schedule／dispatch 綠且同名 job 為 success 才算修好。"""
        red, jobs = _defect(1, event="schedule", hours=20)
        for event, name, listed in (("push", "test", 1), ("schedule", "renamed", 1),
                                    ("workflow_dispatch", "test", 0)):
            green = _run(2, "success", sha=SHA_B, hours=2, event=event)
            gh = FakeGitHub([red, green], {**jobs, "2:1": [_green_job(9, name)]})
            _rc, out = _guard(gh)
            self.assertIn(f"listed={listed} orphan={listed}", out[-1], event)

    def test_issue_stays_open_until_every_listed_run_has_green_proof(self):
        """WHY：紅滑出稽核窗不是修好；清單空了也不得關。沒有標記的舊內文同樣不關。"""
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _guard(gh)
        gh.runs = [_run(3, "success", wf="shellcheck-ci", sha=SHA_B, hours=2)]
        _rc, out = _guard(gh)
        self.assertEqual(gh.issues[0]["state"], "OPEN")
        self.assertIn("逾窗未修", gh.issues[0]["body"])
        self.assertIn("orphan=1", out[-1])
        gh.runs = [_run(4, "success", sha=SHA_B, hours=1)]
        gh.jobs["4:1"] = [_green_job(4)]
        _rc, closed = _guard(gh)
        self.assertIn("issue=closed", closed[-1])
        gh.issues = [{"number": 1, "state": "OPEN", "title": cloudguard.TITLE, "body": "old"}]
        _rc, held = _guard(gh)
        self.assertIn("issue=held", held[-1])

    def test_fork_pull_request_runs_are_not_in_the_population(self):
        """WHY：fork 取名 main 的 run 會被 `--branch main` 列到，不得重跑、不得寫進 Issue。"""
        gh = FakeGitHub([_run(4, "action_required", event="pull_request")])
        _rc, out = _guard(gh)
        self.assertEqual(gh.writes(), [])
        self.assertIn("CI_CLOUD_GUARD=ok listed=0", out[-1])
        self.assertEqual(mainred.judge(gh.runs, NOW, 30), [])

    def test_outside_strings_are_defused_and_body_is_clipped(self):
        bad = tracking.safe("@all `x` <!-- y -->")
        self.assertEqual(bad, "\u200b@all x  y ")
        red = redaudit.RedOwner("@w", 1, 1, SHA_A, 1.0, "")
        body = cloudguard.render_body([cloudguard.Item(red, "無主")] * 400)
        self.assertTrue("### \u200b@w" in body and "### @w" not in body)
        self.assertLessEqual(len(body), tracking.BODY_MAX)
        self.assertIn("已截斷", body)
        self.assertEqual(tracking.tracked(body)[0][2], "@w")

    def test_stuck_queued_run_does_not_silence_the_red(self):
        red, jobs = _run(5, event="schedule", hours=20), {"5:1": [_bad(51)]}
        stuck = _run(6, None, status="queued", sha=SHA_B, hours=72)
        gh = FakeGitHub([red, stuck], jobs)
        _guard(gh)
        self.assertEqual(gh.writes()[:1], [["run", "rerun"]])
        self.assertIn("run 5", gh.issues[0]["body"])  # 紅滿 2 小時一定有 Issue（REQ-AP-CI-36）

    def test_busy_or_rejected_rerun_is_reported_as_orphan(self):
        """WHY：沒真的發出重跑就不是「處理中」；被拒者本趟換下一支。"""
        reds = [_run(7, hours=30), _run(8, sha=SHA_B, hours=10)]
        gh = FakeGitHub(reds, {"7:1": [_bad(71)], "8:1": [_bad(81)]}, ancestor=False)
        gh.fail = {"run rerun"}
        _rc, out = _guard(gh)
        self.assertEqual([c[3] for c in gh.calls if c[1:3] == ["run", "rerun"]], ["8", "7"])
        self.assertIn("orphan=2", out[-1])
        self.assertIn("issue=created", out[-1])

    def test_already_fixed_red_is_not_rerun(self):
        gh = FakeGitHub([_run(9, hours=30), _run(10, "success", sha=SHA_B, hours=2)],
                        {"9:1": [_bad(91)], "10:1": [_green_job(10)]})
        _guard(gh)
        self.assertEqual(gh.writes(), [])

    def test_new_orphan_is_commented_exactly_once(self):
        """WHY：edit 不通知人。"""
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _guard(gh)
        more, more_jobs = _defect(3, wf="shellcheck-ci")
        gh.runs.append(more)
        gh.jobs.update(more_jobs)
        _guard(gh)
        _guard(gh)
        self.assertEqual([c["body"] for c in gh.issues[0]["comments"]], ["新增無主紅：run 3"])

    def test_age_is_not_part_of_the_fingerprint(self):
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _guard(gh)
        out: list[str] = []
        cloudguard.run_guard(since_days=14, branch="main", run=gh, emit=out.append,
                             now=lambda: NOW + timedelta(hours=3))
        self.assertIn("issue=unchanged", out[-1])

    def test_rerun_turned_green_leaves_one_flaky_note_without_an_open_issue(self):
        """WHY：沒有本機 session 的期間，偶發也要有跡可循。"""
        gh = FakeGitHub([_run(1, "success", att=2)],
                        {"1:1": [_bad(11)], "1:2": [_green_job(12)]})
        _guard(gh)
        _guard(gh)
        self.assertEqual(gh.issues[0]["state"], "CLOSED")
        self.assertEqual(len(gh.issues[0]["comments"]), 1)
        self.assertIn("偶發登記", gh.issues[0]["comments"][0]["body"])

    def test_external_service_red_follows_the_backoff_table(self):
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        gh.log = "j\ts\t2026-12-22T00:00:00Z HTTP Error 503: Service Unavailable"
        _guard(gh)
        body = gh.issues[0]["body"] if gh.issues else ""
        self.assertEqual(gh.writes()[0], ["run", "rerun"])
        self.assertNotIn("真缺陷", body)
        self.assertTrue(classify.is_external(
            [mock.Mock(failed_tests=[], tail=["curl: Could not resolve host: x"])]))
        self.assertFalse(classify.is_external(
            [mock.Mock(failed_tests=["test_a"], tail=["ETIMEDOUT"])]))

    def test_unreadable_attempt_history_blocks_the_defect_rerun(self):
        r = _run(2, att=2)
        gh = FakeGitHub([r])
        gh.fail = {"api repos/{owner}/{repo}/actions/runs/2/attempts/1/jobs?per_page=100"}
        self.assertEqual([x["event"] for x in facts.facts_rows([r], [r], gh, NOW)],
                         ["ci_heal_rerun"])


class ManualDispatchTest(unittest.TestCase):
    """REQ-AP-CI-39（QA P3）：手動派發不得冒充改道。"""

    def test_reroute_is_recognised_by_job_labels(self):
        run = _run(9, "success", event="workflow_dispatch")
        for jobs, want in (([{"labels": ["macos-latest"]}, {"labels": ["ubuntu-latest"]}], 0),
                           ([{"labels": ["macos-15-intel"]}], 1), ([], 1)):
            rows = facts.facts_rows([], [run], FakeGitHub([run], {"9:1": jobs}), NOW)
            self.assertEqual(len(rows), want, jobs)


class LocalUsesGitHubFactsTest(unittest.TestCase):
    """本機 heal／稽核沒有痕跡（換機器、雲端已重跑過）時也要併 GitHub 事實。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ci_facts_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def test_heal_does_not_rerun_what_the_cloud_already_reran(self):
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        heal.heal_main_reds(since_days=14, branch="main", dry_run=False, run=gh,
                            emit=lambda _s: None, now=lambda: NOW, oi_root=self.root)
        self.assertEqual(gh.writes(), [])

    def test_audit_counts_cloud_reruns_as_backoff_owner(self):
        red = _run(1, "cancelled", att=2, hours=2)
        gh = FakeGitHub([red], {"1:1": [_cap(1)], "1:2": [_cap(2)]}, [1, 2])
        capacity.trace_to_file({"event": "ci_rerun", "run": 999, "sha": SHA_B})
        rows, _line = redaudit.audit_runs([red], NOW, 30, run=gh, root=self.root)
        self.assertEqual(rows[0].owner, "backoff")


class BriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ci_brief_")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.spawned: list[list] = []
        self.now = NOW.timestamp()

    def _popen(self, argv, **_kw):
        self.spawned.append(argv)

    def _cache(self, age_min, orphans=(), guard=None):
        body = {"at": self.now - age_min * 60, "orphans": list(orphans), "guard_ok_at": guard}
        (self.dir / redaudit.CACHE_FILE).write_text(json.dumps(body), encoding="utf-8")

    def _line(self):
        return brief.brief_line(now=self.now, popen=self._popen)

    def test_fresh_cache_reports_without_spawning(self):
        self._cache(5, [{"text": "x"}])
        self.assertIn("無主紅 1 支", self._line())
        self._cache(5)
        self.assertIn("無無主紅", self._line())
        self.assertEqual(self.spawned, [])

    def test_stale_or_missing_cache_spawns_one_sweep(self):
        self.assertIn("缺席", self._line())
        self.assertIn("背景刷新進行中", self._line())
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(self.spawned[0][-1], "--sweep")

    def test_stale_cache_never_reports_the_guard_and_two_failed_refreshes_speak(self):
        """WHY：過期快取裡的守護時戳不可信；刷新一直失敗不能只說「背景刷新中」。"""
        self._cache(600, guard=self.now - 10 * 3600)
        self.assertIn("燈號過期，背景刷新中", line := self._line())
        self.assertNotIn("雲端守護", line)
        (self.dir / brief.LOG_FILE).write_text("讀不到 gh run list\n", encoding="utf-8")
        for n in (1, 2):
            os.utime(self.dir / brief.MARK_FILE, (self.now - 3600 * (3 - n),) * 2)
            if n == 2:
                (self.dir / brief.LOG_FILE).write_text("讀不到 gh run list\n", encoding="utf-8")
            line = self._line()
        self.assertIn("連續失敗 2 次：讀不到 gh run list", line)

    def test_stale_guard_is_announced(self):
        self._cache(5, guard=self.now - 10 * 3600)
        self.assertIn("最近一次成功已 10 小時", self._line())
        self._cache(5, guard=0.0)
        self.assertIn("從未成功", self._line())

    def test_stale_guard_schedule_is_announced(self):
        body = {"at": self.now - 60, "orphans": [], "guard_ok_at": self.now,
                "schedule_ok_at": self.now - 30 * 3600}
        (self.dir / redaudit.CACHE_FILE).write_text(json.dumps(body), encoding="utf-8")
        self.assertIn("排程", self._line())

    def test_stop_with_stale_cache_spawns_one_sweep_and_says_so_once(self):
        """WHY（QA P2-3）：長 session 沒掛 watch，快取過期時收尾閘靜默放行。"""
        home = self.dir / "cfg"
        real = str(home / "projects" / "p" / "s.jsonl")
        env = {"CLAUDE_CONFIG_DIR": str(home)}

        def note(path):
            return brief.stale_gate_note(path, now=self.now, popen=self._popen, env=env)
        with mock.patch("endurance_env.fenced_root", return_value=None):
            self._cache(5)
            self.assertEqual(note(real), "")
            self._cache(600)
            self.assertEqual(note(str(self.dir / "s.jsonl")), "")
            self.assertIn("稽核過期", note(real))
            self.assertEqual(note(real), "")
        self.assertEqual(len(self.spawned), 1)

    def test_only_real_sessions_speak(self):
        """WHY：測試與沙盒組簡報時不得讀真快取或起背景打真 GitHub。"""
        home = self.dir / "cfg"
        real = str(home / "projects" / "p" / "s.jsonl")
        env = {"CLAUDE_CONFIG_DIR": str(home)}
        with mock.patch("endurance_env.fenced_root", return_value=None):
            self.assertTrue(brief.is_real_session(real, env))
            self.assertFalse(brief.is_real_session(str(self.dir / "s.jsonl"), env))
            self.assertFalse(brief.is_real_session(real, {**env, "AUTOSDD_TRACE_DIR": "x"}))
            self.assertFalse(brief.is_real_session(None, env))


class GuardWorkflowLockTest(unittest.TestCase):
    """`workflow_run.workflows` 用 name；漏一支＝那支紅要等每小時排程才處置。"""

    def setUp(self):
        import yaml  # 函式內匯入：零相依沙箱裡其餘測試照收，本模組不整份塌掉

        self.docs = {p.name: yaml.safe_load(p.read_text(encoding="utf-8"))
                     for p in (_REPO / ".github" / "workflows").glob("*.yml")}
        self.guard = self.docs[f"{redaudit.GUARD_WORKFLOW}.yml"]

    def test_listed_workflows_cover_every_workflow_that_runs_on_main(self):
        def on_main(doc):
            on = doc.get("on", doc.get(True))
            push = (on.get("push") or {}).get("branches", ["main"]) if "push" in on else []
            return bool({"schedule", "workflow_dispatch"} & set(on)) or "main" in push
        want = {d["name"] for d in self.docs.values()
                if on_main(d) and d["name"] != redaudit.GUARD_WORKFLOW}
        on = self.guard.get("on", self.guard.get(True))
        self.assertEqual(sorted(on["workflow_run"]["workflows"]), sorted(want))

    def test_minimal_permissions_job_level_concurrency_and_fork_guard(self):
        """WHY：併發組若在 workflow 層，被略過的成功事件也會擠掉等待中的守護。"""
        self.assertEqual(self.guard["permissions"], {
            "contents": "read", "actions": "write", "issues": "write", "checks": "read"})
        self.assertNotIn("concurrency", self.guard)
        job = self.guard["jobs"]["guard"]
        self.assertEqual(job["concurrency"],
                         {"group": "ci-red-guard", "cancel-in-progress": False})
        self.assertIn("head_repository.full_name == github.repository", job["if"])

    def test_schedule_is_hourly_and_workflow_run_is_completed_on_main(self):
        """WHY（QA P2-4）：拿掉排程段或改錯觸發型別，此前沒有任何測試會紅。"""
        on = self.guard.get("on", self.guard.get(True))
        self.assertRegex(on["schedule"][0]["cron"], r"^\d{1,2} \* \* \* \*$")
        self.assertEqual(on["workflow_run"]["types"], ["completed"])
        self.assertEqual(on["workflow_run"]["branches"], ["main"])
        self.assertIn("relay_hop", on["workflow_dispatch"]["inputs"])

    def test_job_if_truth_table(self):
        """WHY：成功事件也要推進（修復轉綠即時收尾）；skipped 與 fork 照舊略過。"""
        expr = " ".join(self.guard["jobs"]["guard"]["if"].split())
        for old, new in (("github.event.workflow_run.head_repository.full_name", "head"),
                         ("github.event.workflow_run.conclusion", "concl"),
                         ("github.event_name", "event"), ("github.repository", "repo"),
                         ("&&", " and "), ("||", " or ")):
            expr = expr.replace(old, new)

        def allowed(event="workflow_run", concl="", head="o/r"):
            return eval(expr, {"__builtins__": {}},  # noqa: S307 — 只吃本 repo 的 workflow 運算式
                        {"event": event, "concl": concl, "head": head, "repo": "o/r"})
        for concl in ("failure", "cancelled", "timed_out", "success"):
            self.assertTrue(allowed(concl=concl), concl)
        self.assertFalse(allowed(concl="skipped"))
        for concl in ("failure", "success"):
            self.assertFalse(allowed(concl=concl, head="fork/r"), concl)
        for event in ("schedule", "workflow_dispatch"):
            self.assertTrue(allowed(event=event), event)

    def test_relay_job_is_single_cancellable_and_bounded(self):
        """WHY：睡眠接力只准同時一條，且段長不得超過 job 上限。"""
        jobs = self.guard["jobs"]
        relay = jobs["relay"]
        self.assertEqual(relay["needs"], "guard")
        self.assertIn("needs.guard.outputs.next_wait_sec != ''", relay["if"])
        self.assertEqual(relay["concurrency"],
                         {"group": "ci-red-guard-relay", "cancel-in-progress": True})
        self.assertGreater(relay["timeout-minutes"] * 60, cloudguard.RELAY_MAX_SEC)
        self.assertLess(relay["timeout-minutes"], 360)
        step = relay["steps"][0]
        self.assertIn('sleep "$WAIT_SEC"', step["run"])
        self.assertIn("gh workflow run ci-red-guard.yml", step["run"])
        self.assertIn("github.token", step["env"]["GH_TOKEN"])
        self.assertEqual(set(jobs["guard"]["outputs"]), {"next_wait_sec", "relay_hop"})
        env = jobs["guard"]["steps"][-1]["env"]
        self.assertIn("workflow_run.conclusion", env["CI_GUARD_TRIGGER"])
        self.assertIn("github.repository_owner", env["CI_GUARD_ASSIGNEE"])
        self.assertIn("inputs.relay_hop", env["CI_GUARD_RELAY_HOP"])


class EventDrivenTest(unittest.TestCase):
    """REQ-AP-CI-34／36：成功事件推進、2 小時必有 Issue、指派。"""

    def test_success_event_without_issue_or_red_ends_quickly(self):
        gh = FakeGitHub([_run(1, "success", hours=1)])
        rc, out = _guard(gh, trigger="success")
        self.assertEqual((rc, gh.writes()), (0, []))
        self.assertIn("CI_CLOUD_GUARD=ok", out[-1])
        self.assertIn("quick=1", out[-1])
        self.assertEqual([c for c in gh.calls if c[1] == "api"], [])

    def test_success_event_never_drops_an_unproven_red(self):
        """WHY：併發組只留一個 pending，成功事件可能取消掉失敗事件那一趟。"""
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _rc, out = _guard(gh, trigger="success")
        self.assertNotIn("quick=1", out[-1])
        self.assertIn("issue=created", out[-1])

    def test_success_event_with_open_issue_closes_it(self):
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _guard(gh)
        gh.runs = [_run(2, "success", att=3)]
        gh.jobs["2:3"] = [_green_job(23)]
        _rc, out = _guard(gh, trigger="success")
        self.assertIn("issue=closed", out[-1])

    def test_owned_red_older_than_two_hours_still_gets_an_issue(self):
        """WHY：退避／重跑中算「有主」，但排程沒來時 GitHub 上零痕跡。"""
        for hours, issues in ((1, 0), (3, 1)):
            gh = FakeGitHub([_run(1, "cancelled", hours=hours)], {"1:1": [_cap(11)]}, [11])
            rc, out = _guard(gh)
            self.assertEqual((rc, len(gh.issues)), (0, issues), out[-1])

    def test_in_flight_rerun_of_an_old_red_gets_an_issue_but_a_green_rerun_does_not(self):
        live = _run(2, None, att=3, status="in_progress", hours=5)
        for jobs, issues in (([_bad(2)], 1), ([_green_job(2)], 0)):
            gh = FakeGitHub([live], {"2:2": jobs})
            _guard(gh)
            self.assertEqual(len(gh.issues), issues, jobs)

    def test_owner_is_assigned_on_create_and_failure_is_not_fatal(self):
        red, jobs = _defect()
        gh = FakeGitHub([red], jobs)
        _guard(gh, assignee="boss")
        self.assertEqual(gh.issues[0]["assignees"], ["boss"])
        more, more_jobs = _defect(3, wf="shellcheck-ci")
        gh.runs.append(more)
        gh.jobs.update(more_jobs)
        gh.issues[0]["assignees"] = []
        _guard(gh, assignee="boss")
        self.assertEqual(gh.issues[0]["assignees"], ["boss"])
        broken = FakeGitHub([red], jobs)
        broken.fail = {"issue edit"}
        rc, out = _guard(broken, assignee="boss")
        self.assertEqual(rc, 0, out[-1])


class RelayTest(unittest.TestCase):
    """REQ-AP-CI-35：守護自己接續，有界。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ci_relay_")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "output"
        patch = mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.path)})
        patch.start()
        self.addCleanup(patch.stop)

    def _outputs(self, gh, **kw):
        self.path.write_text("", encoding="utf-8")
        _guard(gh, **kw)
        return dict(x.split("=", 1) for x in self.path.read_text(encoding="utf-8").split())

    def _capacity(self, **kw):
        return FakeGitHub([_run(1, "cancelled", **kw)],
                          {f"1:{a}": [_cap(a)] for a in range(1, 5)}, range(1, 5))

    def test_rerun_in_flight_asks_for_a_later_look(self):
        got = self._outputs(self._capacity(hours=1), relay_hop=4)
        self.assertEqual(got["relay_hop"], "5")
        self.assertTrue(cloudguard.RELAY_MIN_SEC <= int(got["next_wait_sec"])
                        <= cloudguard.RELAY_MAX_SEC, got)

    def test_backoff_wait_sleeps_until_due(self):
        gh = self._capacity(att=3, hours=0.5)
        got = self._outputs(gh)
        self.assertEqual(gh.writes(), [])
        self.assertEqual(got["next_wait_sec"], str(cloudguard.RELAY_MIN_SEC))

    def test_no_relay_when_nothing_waits_or_bounds_are_reached(self):
        self.assertEqual(self._outputs(FakeGitHub([_run(1, "success")])), {})
        red, jobs = _defect()
        self.assertEqual(self._outputs(FakeGitHub([red], jobs)), {})  # 真缺陷已重跑過：不必回看
        self.assertEqual(self._outputs(self._capacity(att=3, hours=30)), {})  # 逾 24 小時
        self.assertEqual(self._outputs(self._capacity(hours=1),
                                       relay_hop=cloudguard.RELAY_MAX_HOPS), {})
        self.assertEqual(self._outputs(self._capacity(hours=1), dry_run=True), {})


class ScheduleHealthTest(unittest.TestCase):
    """REQ-AP-CI-37：手動／事件的成功不得掩蓋排程全掉。"""

    def test_schedule_success_is_queried_separately(self):
        seen = []

        def gh(argv):
            seen.append(argv)
            return 0, "[]", ""
        self.assertEqual(redaudit.guard_last_ok(gh, "schedule"), 0.0)
        self.assertEqual(seen[0][seen[0].index("--event") + 1], "schedule")

    def test_note_thresholds(self):
        now = NOW.timestamp()
        self.assertEqual(redaudit.schedule_note(None, now), "")
        self.assertEqual(redaudit.schedule_note(now - 23 * 3600, now), "")
        self.assertIn("排程", redaudit.schedule_note(now - 25 * 3600, now))
        self.assertIn("從未", redaudit.schedule_note(0.0, now))

    def test_red_audit_warns_without_changing_the_verdict(self):
        with tempfile.TemporaryDirectory(prefix="ci_sched_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}):
            out: list[str] = []
            rc = redaudit.cli_main(since_days=7, branch="main", run=FakeGitHub(),
                                   emit=out.append, root=Path(tmp))
            self.assertEqual(rc, 0, out)
            self.assertTrue(any(x.startswith("WARN") and "排程" in x for x in out), out)
            self.assertEqual(redaudit.read_cache()["schedule_ok_at"], 0.0)


class OrphanWorkTest(unittest.TestCase):
    """REQ-AP-CI-38（QA P2-1）：無主的排程真缺陷紅要有修復項。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ci_orphan_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        params = self.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
        params.parent.mkdir(parents=True)
        params.write_bytes((_REPO / params.relative_to(self.root)).read_bytes())
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def _opens(self):
        ledger = self.root / "docs" / "06_quality" / "OpenItems_Event_Ledger.jsonl"
        if not ledger.is_file():
            return []
        rows = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x]
        return [x for x in rows if x.get("ev") == "open"]

    def _sweep(self, gh):
        out: list[str] = []
        sweep.sweep_main(since_days=7, branch="main", run=gh, emit=out.append,
                         min_interval_min=0, oi_root=self.root)
        return out

    def test_scheduled_defect_orphan_opens_one_work_item_only(self):
        red, jobs = _defect(event="schedule")
        gh = FakeGitHub([red], jobs)
        self._sweep(gh)
        self._sweep(gh)
        opens = self._opens()
        self.assertEqual([x.get("kind") for x in opens], ["work"])
        self.assertIn("run=2", opens[0]["title"])

    def test_push_red_and_capacity_red_open_nothing(self):
        red, jobs = _defect()
        self._sweep(FakeGitHub([red], jobs))
        cap = FakeGitHub([_run(5, "cancelled", event="schedule", hours=30, att=2)],
                         {"5:1": [_cap(1)], "5:2": [_cap(2)]}, [1, 2])
        self._sweep(cap)
        self.assertEqual(self._opens(), [])


if __name__ == "__main__":
    unittest.main()
