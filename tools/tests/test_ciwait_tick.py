"""看板一趟（`lib/ciwait/tick.py`）與整合裁決 1～11 的鎖。GitHub 一律用記憶體替身。"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import B, FakeGitHub  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import actuate, evidence, ghio, local, tick  # noqa: E402
from lib.ciwait.model import NONGREEN, State  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def row(rid, conclusion="failure", status="completed", branch="main", age_h=48.0, attempt=1,
        workflow="root-infra-ci", event="push", sha=None):
    made = (NOW - timedelta(hours=age_h)).isoformat()
    return {"id": rid, "name": workflow, "path": "w.yml", "event": event, "head_branch": branch,
            "head_sha": sha or f"{rid:040d}", "status": status, "conclusion": conclusion,
            "created_at": made, "updated_at": made, "run_attempt": attempt,
            "html_url": f"https://github.com/o/r/actions/runs/{rid}"}


class Hub(FakeGitHub):
    """看板／Issue（父類）之外，再加 run 清單、job、log、分支與刪除。"""

    def __init__(self, *rows):
        super().__init__()
        self.rows = list(rows)
        self.broken: set[str] = set()      # 路徑含此字串 ⇒ HTTP 500
        self.branches: set[str] = {"main"}
        self.log = "##[error]boom\n"
        self.remaining = 5000
        self.deleted: list[str] = []
        self.cancelled: list[str] = []
        self.notes: dict[int, list[dict]] = {}   # job id → annotation
        self.open_prs: set[str] = set()

    def __call__(self, argv):
        if argv[:3] == ["gh", "run", "rerun"] or (argv[1] == "workflow"):
            self.calls.append(argv)
            return 0, "", ""
        if argv[1] == "api" and not any("/git/" in a for a in argv):
            self.calls.append(argv)
            return self._rest(argv)
        if argv[1:3] == ["issue", "list"]:
            self.calls.append(argv)
            label = argv[argv.index("--label") + 1]
            out = [{**i, "labels": [{"name": n} for n in i.get("labels", [])],
                    "closedAt": None} for i in self.issues if label in i.get("labels", [])]
            return 0, json.dumps(out), ""
        if argv[1:3] == ["issue", "create"]:
            self.calls.append(argv)
            opt = lambda n: argv[argv.index(n) + 1]  # noqa: E731
            body = (Path(opt("--body-file")).read_text(encoding="utf-8")
                    if "--body-file" in argv else opt("--body"))
            self.issues.append({"number": len(self.issues) + 1, "state": "OPEN", "body": body,
                                "title": opt("--title"), "labels": [opt("--label")],
                                "comments": []})
            return 0, f"https://github.com/o/r/issues/{len(self.issues)}", ""
        if argv[1:3] == ["issue", "pin"]:
            return 0, "", ""
        return super().__call__(argv)

    def _rest(self, argv):
        path = next(a for a in argv if a.startswith(("repos/", "rate_limit")))
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        if any(token in path for token in self.broken):
            return 1, "", "gh: Server Error (HTTP 500)"
        if path == "rate_limit":
            return ok({"resources": {"core": {"remaining": self.remaining}}})
        if "-X" in argv and argv[argv.index("-X") + 1] == "DELETE":
            self.deleted.append(path)
            return 0, "", ""
        if "check-runs/" in path:
            return ok(self.notes.get(int(path.split("check-runs/")[1].split("/")[0]), []))
        if "/branches?" in path:
            return ok([{"name": n} for n in sorted(self.branches)])
        if "/pulls?" in path:
            return ok([{"head": {"ref": n}} for n in sorted(self.open_prs)])
        if "/branches/" in path:
            name = path.split("/branches/")[1].replace("%2F", "/")
            if name not in self.branches:
                return 1, "", "gh: Branch not found (HTTP 404)"
            return ok({"commit": {"sha": "f" * 40}})
        if path.endswith("/logs"):
            return 0, self.log, ""
        if "/jobs?" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            found = next(r for r in self.rows if r["id"] == rid)
            done = found["conclusion"] or "success"
            jobs = [{"id": rid * 10, "name": "job", "conclusion": done, "status": "completed",
                     "steps": [{"name": "step", "conclusion": done}], "runner_name": "r"}]
            return ok({"total_count": 1, "jobs": jobs})
        if "/compare/" in path:
            return ok({"status": "ahead"})
        if "/actions/runs/" in path:
            rid = int(path.rsplit("/", 1)[1])
            return ok(next(r for r in self.rows if r["id"] == rid))
        query = dict(p.split("=", 1) for p in path.split("?", 1)[1].split("&"))
        rows = self.rows
        if "status" in query:
            rows = [r for r in rows if r["conclusion"] == query["status"]]
        if "branch" in query:
            rows = [r for r in rows if r["head_branch"] == query["branch"].replace("%2F", "/")]
        size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
        return ok({"total_count": len(rows), "workflow_runs": rows[(page - 1) * size:][:size]})


def go(hub, now=NOW, **kw):
    lines = []
    kw.setdefault("dry_run", False)
    rc = tick.tick(run=hub, now=now, say=lines.append, **kw)
    return rc, lines


def items(hub):
    return {i.run.id: i for i in B.load(hub).items}


class TestTick(unittest.TestCase):
    def test_first_import_takes_every_nongreen_as_backlog(self):
        hub = Hub(row(1), row(2, "cancelled", age_h=900), row(3, "skipped"), row(4, "success"))
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(items(hub)), [1, 2, 3])
        self.assertTrue(all(i.backlog for i in items(hub).values()))
        self.assertTrue(lines[-1].startswith("CI_BOARD=ok nongreen=3 "), lines[-1])
        card = next(i for i in hub.issues if i["title"] == B.TITLE)
        self.assertIn("請勿手動關閉", card["body"])
        self.assertIn("待開缺陷群", card["body"])

    def test_dry_run_writes_nothing(self):
        hub = Hub(row(1))
        rc, lines = go(hub, dry_run=True)
        self.assertEqual((rc, hub.head, hub.issues), (0, None, []), lines)
        self.assertFalse([c for c in hub.calls if "--method" in c or c[1:3] == ["run", "rerun"]])

    def test_one_unreadable_item_stays_triage_others_go_on(self):
        hub = Hub(row(1, age_h=900), row(2, age_h=901))
        hub.broken = {"/runs/2/attempts/"}
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        got = items(hub)
        self.assertEqual(got[2].state, State.TRIAGE)
        self.assertIn("取證失敗", got[2].reason)
        self.assertTrue(got[1].evidence.collected)

    def test_population_failure_keeps_previous_list_and_time(self):
        hub = Hub(row(1))
        go(hub)
        hub.broken = {"actions/runs?"}
        rc, lines = go(hub, now=NOW + timedelta(hours=1))
        state = B.load(hub)
        self.assertEqual(rc, 3)
        self.assertEqual((state.trust.ok, state.generated_at, len(state.items)), (False, NOW, 1))
        self.assertTrue(lines[-1].startswith("CI_BOARD=unknown "), lines[-1])

    def test_budget_counts_calls_and_never_keeps_half_evidence(self):
        hub = Hub(*(row(n, age_h=900 + n) for n in range(1, 30)))
        go(hub, budget=0)
        self.assertFalse([c for c in hub.calls if "/jobs?" in " ".join(c)])  # posix-abs-ok: URL 片段
        self.assertFalse(any(i.evidence.collected for i in items(hub).values()))
        meter = tick.Meter(hub)
        state, _runs = tick.compute(None, meter, NOW, 40, lambda _s: None)
        done = [i for i in state.items if i.evidence.collected]
        self.assertTrue(meter.exhausted)
        self.assertTrue(0 < len(done) < 29, len(done))
        self.assertTrue(all(i.evidence.failed_jobs for i in done))

    def test_budget_ending_inside_a_swallowed_lookup_drops_the_item(self):
        """修復證明查詢會吞 `ReadError`：預算在那裡用完時不得把「沒查到」寫成沒有證明。"""
        hub = Hub(row(1, age_h=900), row(2, "success", age_h=1))
        meter = tick.Meter(hub)
        runs = tick.population.list_runs(meter)
        meter.limit = meter.calls + 3  # job 清單＋annotation＋log，compare 就超額
        got, _failed = tick._collect([r for r in runs if r.id == 1], runs, {}, meter,
                                     NOW)  # noqa: SLF001
        self.assertTrue(meter.exhausted)
        self.assertEqual(got, {})

    def test_rate_limit_remaining_caps_the_budget(self):
        hub = Hub(row(1, age_h=900))
        hub.remaining = tick.CALL_RESERVE
        go(hub)
        self.assertFalse(items(hub)[1].evidence.collected)

    def test_group_issue_number_is_written_back(self):
        hub = Hub(row(1, age_h=900))
        go(hub)
        self.assertEqual(items(hub)[1].evidence.issue, 1)
        self.assertEqual(tick.group_status(1, run=hub)[0], 1)
        self.assertEqual(tick.group_status(99, run=hub)[0], 0)
        hub.fail = "ref/heads"
        self.assertEqual(tick.group_status(1, run=hub)[0], 3)

    def test_turning_green_leaves_a_resolved_record(self):
        hub = Hub(row(1))
        go(hub)
        hub.rows = [row(1, "success", attempt=2)]
        go(hub, now=NOW + timedelta(hours=1))
        state = B.load(hub)
        self.assertEqual(state.items, [])
        self.assertEqual([(r["id"], r["how"]) for r in state.resolved], [(1, "green")])

    def test_newer_board_than_trigger_exits_early(self):
        hub = Hub(row(1))
        go(hub)
        before = len(hub.calls)
        rc, lines = go(hub, trigger_at=(NOW - timedelta(hours=1)).isoformat())
        self.assertEqual(rc, 0, lines)
        self.assertFalse([c for c in hub.calls[before:] if "actions/runs" in " ".join(c)])

    def test_same_count_one_extra_one_missing_is_mismatch(self):
        """裁決 10：逐結論計數相等也要抓得到。"""
        hub = Hub(row(1))
        go(hub)
        hub.rows = [row(2)]
        rc, line = local._compare(B.load(hub), hub, NOW)  # noqa: SLF001
        self.assertEqual(rc, 1, line)
        self.assertIn("missing=2", line)


class TestEphemeral(unittest.TestCase):
    def hub(self):
        hub = Hub(row(1, branch="ci-preflight/abc"), row(2), row(3, "success", branch="ci-e2e/x"))
        go(hub)
        return hub

    def test_only_gone_ephemeral_nongreen_runs_are_deleted(self):
        hub = self.hub()
        for rid in (2, 3):
            self.assertEqual(actuate.delete_ephemeral(rid, run=hub, now=NOW, reason="t")[0], 1)
        hub.branches.add("ci-preflight/abc")
        self.assertEqual(actuate.delete_ephemeral(1, run=hub, now=NOW, reason="t")[0], 1)
        self.assertEqual(hub.deleted, [])

    def test_gone_but_not_ephemeral_branch_is_refused(self):
        hub = Hub(row(4, branch="feature/x"))
        go(hub)
        self.assertEqual(actuate.delete_ephemeral(4, run=hub, now=NOW, reason="t")[0], 1)
        self.assertEqual(hub.deleted, [])

    def test_rejected_board_write_keeps_the_run(self):
        hub = self.hub()
        with mock.patch.object(actuate.board, "save", return_value=False):
            self.assertEqual(actuate.delete_ephemeral(1, run=hub, now=NOW, reason="t")[0], 3)
        self.assertEqual(hub.deleted, [])

    def test_record_is_saved_before_delete(self):
        hub = self.hub()
        rc, line = actuate.delete_ephemeral(1, run=hub, now=NOW, reason="收尾")
        self.assertEqual(rc, 0, line)
        rec = B.load(hub).resolved[-1]
        self.assertEqual((rec["id"], rec["how"], rec["conclusion"], rec["reason"]),
                         (1, "deleted", "failure", "收尾"))
        self.assertEqual(len(hub.deleted), 1)

    def test_no_record_no_delete(self):
        hub = self.hub()
        hub.fail = "--method POST"
        self.assertEqual(actuate.delete_ephemeral(1, run=hub, now=NOW, reason="t")[0], 3)
        self.assertEqual(hub.deleted, [])

    def test_retire_branch_groups_then_deletes(self):
        hub = self.hub()
        hub.issues = [i for i in hub.issues if i["title"] == B.TITLE]
        self.assertEqual(actuate.retire_branch("ci-preflight/abc", run=hub, now=NOW,
                                               say=lambda _s: None), 0)
        self.assertTrue(any("ci-defect" in i["labels"] for i in hub.issues))
        self.assertEqual(len(hub.deleted), 1)
        self.assertEqual(actuate.retire_branch("main", run=hub, now=NOW, say=lambda _s: None), 1)


class TestTimeGate(unittest.TestCase):
    """守 `tools/lib/ciwait/evidence.py` 的 time-gate 判定。"""

    def category(self, name, attempt):
        hub = Hub(row(1, attempt=attempt), row(2, "success", age_h=1))
        hub.log = f"FAILED {name}::test_x - AssertionError\n##[error]boom\n"
        fact = [f for f in tick.population.list_runs(hub)]
        red = next(f for f in fact if f.id == 1)
        return evidence.collect(red, fact, None, run=hub)

    def test_listed_test_red_on_rerun_with_fix_is_time_gate(self):
        ev = self.category("tools/tests/test_realverify_coverage_freshness.py", 2)
        self.assertTrue(ev.failed_tests and ev.fix)
        self.assertEqual(ev.category, "time-gate")

    def test_unlisted_or_first_attempt_is_an_ordinary_defect(self):
        self.assertNotEqual(self.category("tools/tests/test_other.py", 2).category, "time-gate")
        listed = "tools/tests/test_realverify_coverage_freshness.py"
        self.assertNotEqual(self.category(listed, 1).category, "time-gate")


class TestGuardWorkflows(unittest.TestCase):
    """`workflow_run.workflows` 用 name；漏一支＝那支非綠要等每小時排程才處置。"""

    def setUp(self):
        import yaml  # noqa: PLC0415 — 零相依沙箱裡其餘測試照收

        folder = _HERE.parents[1] / ".github" / "workflows"
        self.docs = {p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
                     for p in folder.glob("*.yml")}
        self.guard, self.relay = self.docs["ci-red-guard"], self.docs["ci-red-relay"]

    def on(self, doc):
        return doc.get("on", doc.get(True))

    def test_guard_lists_every_other_workflow(self):
        want = sorted(d["name"] for n, d in self.docs.items()
                      if n not in ("ci-red-guard", "ci-red-relay"))
        run = self.on(self.guard)["workflow_run"]
        self.assertEqual(sorted(run["workflows"]), want)
        self.assertEqual(run["types"], ["completed"])
        self.assertNotIn("branches", run, "非 main 的非綠也要即時處置")
        self.assertRegex(self.on(self.guard)["schedule"][0]["cron"], r"^\d{1,2} \* \* \* \*$")

    def test_guard_runs_the_tick_and_dispatches_the_relay(self):
        self.assertEqual(self.guard["permissions"], {
            "contents": "write", "actions": "write", "issues": "write", "checks": "read"})
        self.assertEqual(self.guard["concurrency"], {"group": "ci-red-guard", "queue": "max"})
        job = self.guard["jobs"]["guard"]
        self.assertNotIn("if", job)
        runs = " ".join(s.get("run", "") for s in job["steps"])
        self.assertIn("tools/ci_wait.py --board-tick", runs)
        self.assertIn("gh workflow run ci-red-relay.yml", runs)
        tick_env = next(s for s in job["steps"] if s.get("id") == "guard")["env"]
        self.assertIn("workflow_run.updated_at", tick_env["CI_GUARD_TRIGGER_AT"])

    def test_relay_never_cancels_and_is_bounded(self):
        self.assertNotIn("concurrency", self.relay)
        job = self.relay["jobs"]["relay"]
        self.assertNotIn("concurrency", job)
        self.assertGreater(job["timeout-minutes"], 120)
        run = job["steps"][0]["run"]
        self.assertIn("GITHUB_RUN_ID", run)
        self.assertIn("gh workflow run ci-red-guard.yml", run)


class TestCli(unittest.TestCase):
    def cli(self, hub, *args):
        out = io.StringIO()
        with mock.patch.object(ghio, "default_runner", hub), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                rc = ci_wait.main(list(args))
            except SystemExit as exc:
                rc = exc.code
        return rc, out.getvalue().strip().splitlines()

    def test_board_prints_the_one_line(self):
        hub = Hub(row(1))
        self.assertEqual(self.cli(hub, "--board")[0], 3)
        go(hub)
        rc, out = self.cli(hub, "--board")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out[-1].startswith("CI_BOARD=ok nongreen=1 "))
        self.assertTrue(self.cli(hub, "--board", "--recompute")[1][-1].startswith("CI_BOARD=ok "))

    def test_removed_flags_are_usage_errors(self):
        for flag in ("--cloud-guard", "--red-audit", "--heal-red", "--main-red", "--sweep"):
            self.assertEqual(self.cli(Hub(), flag)[0], 3, flag)

    def test_nongreen_list_is_the_frozen_one(self):
        self.assertIn("skipped", NONGREEN)


if __name__ == "__main__":
    unittest.main()
