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

import yaml

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.ciwait import brief, cloudguard, facts, heal, redaudit  # noqa: E402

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

    def writes(self):
        verbs = (["run", "rerun"], ["workflow", "run"], ["label", "create"],
                 ["issue", "create"], ["issue", "edit"], ["issue", "close"],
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
        if key == "issue list":
            return 0, json.dumps(self.issues), ""
        if key == "issue create":
            self.issues.append({"number": len(self.issues) + 1, "state": "OPEN",
                                "title": argv[argv.index("--title") + 1],
                                "body": argv[argv.index("--body") + 1]})
        elif argv[1] == "issue":
            issue = self.issues[int(argv[3]) - 1]
            if argv[2] == "edit":
                issue["body"] = argv[argv.index("--body") + 1]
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
        gh = FakeGitHub([_run(1, "cancelled", event="schedule")], {"1:1": [_cap(11)]}, [11])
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
        gh.issues = [{"number": 1, "state": "OPEN", "title": cloudguard.TITLE, "body": "x"}]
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

    def test_guard_runs_are_not_part_of_the_population(self):
        gh = FakeGitHub([_run(9, wf=redaudit.GUARD_WORKFLOW)])
        _rc, out = _guard(gh)
        self.assertIn("CI_CLOUD_GUARD=ok listed=0", out[-1])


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

    def test_stale_guard_is_announced(self):
        self._cache(5, guard=self.now - 10 * 3600)
        self.assertIn("最近一次成功已 10 小時", self._line())
        self._cache(5, guard=0.0)
        self.assertIn("從未成功", self._line())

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

    def test_minimal_permissions_and_single_concurrency_group(self):
        self.assertEqual(self.guard["permissions"],
                         {"contents": "read", "actions": "write", "issues": "write"})
        self.assertEqual(self.guard["concurrency"],
                         {"group": "ci-red-guard", "cancel-in-progress": False})


if __name__ == "__main__":
    unittest.main()
