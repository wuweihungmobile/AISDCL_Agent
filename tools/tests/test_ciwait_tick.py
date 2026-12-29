"""看板一趟（`lib/ciwait/tick.py`）與整合裁決 1～11 的鎖。GitHub 一律用記憶體替身。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from _platform_helpers import usable_bash_for_fixture  # noqa: E402
from test_ciwait_board import B, FakeGitHub  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import (  # noqa: E402
    actuate,
    evidence,
    gate,
    ghio,
    lastrun,
    local,
    neverstarted,
    tick,
    verdicts,
)
from lib.ciwait.model import NONGREEN, NOT_QUEUED, Evidence, Policy, State  # noqa: E402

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
        self.green_log: str | None = None  # 綠 run 的 log；None＝與紅的同一份
        self.remaining = 5000
        self.deleted: list[str] = []
        self.cancelled: list[int] = []
        self.refuse_cancel = ""            # 非空 ⇒ 取消一律回 409 與這句原文
        self.ran: dict[int, str] = {}      # run id → 上一次真跑的 job 結論；queued＝還在排
        #: (run id, 第幾次) → 那一次的 job 結論；unpaid＝付款失敗，一步都沒跑
        self.ran_at: dict[tuple[int, int], str] = {}
        self.logs: dict[int, str] = {}     # job id → 專屬 log（沒列的用 `log`）
        self.notes: dict[int, list[dict]] = {}   # job id → annotation
        self.open_prs: set[str] = set()
        #: main 最新提交（GraphQL）：提交、勾選清單各狀態的數量（None＝還沒有任何檢查）
        self.tip_sha = "d" * 40
        self.tip_checks: dict[str, int] | None = {}

    def tip_reply(self):
        rollup = None if self.tip_checks is None else {"contexts": {
            "checkRunCountsByState": [{"state": s, "count": n}
                                      for s, n in self.tip_checks.items()],
            "statusContextCountsByState": []}}
        commit = {"oid": self.tip_sha, "statusCheckRollup": rollup}
        return {"data": {"repository": {"ref": {"target": commit}}}}

    def __call__(self, argv):
        if argv[:3] == ["gh", "run", "rerun"] or (argv[1] == "workflow"):
            self.calls.append(argv)
            return 0, "", ""
        if argv[1] == "api" and not any("/git/" in a for a in argv):
            self.calls.append(argv)
            if argv[2] != "graphql":
                return self._rest(argv)
            if "graphql" in self.broken:
                return 1, "", "gh: Server Error (HTTP 500)"
            return 0, json.dumps(self.tip_reply()), ""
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
        if argv[1:3] in (["issue", "close"], ["issue", "reopen"]):
            self.calls.append(argv)
            found = next(i for i in self.issues if str(i["number"]) == argv[3])
            found["state"] = "CLOSED" if argv[2] == "close" else "OPEN"
            return 0, "", ""
        if argv[1:3] == ["run", "view"]:
            self.calls.append(argv)
            return 0, self.log, ""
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
        if "-X" in argv and path.endswith("/rerun"):
            return 0, "", ""
        if "-X" in argv and path.endswith("/cancel"):
            rid = int(path.split("/runs/")[1].split("/")[0])
            self.cancelled.append(rid)
            if self.refuse_cancel:
                return 1, "", f"gh: {self.refuse_cancel} (HTTP 409)"
            next(r for r in self.rows if r["id"] == rid).update(
                status="completed", conclusion="cancelled")
            return 0, "", ""
        if "/branches/" in path:
            name = path.split("/branches/")[1].replace("%2F", "/")
            if name not in self.branches:
                return 1, "", "gh: Branch not found (HTTP 404)"
            return ok({"commit": {"sha": "f" * 40}})
        if path.endswith("/logs"):
            jid = int(path.split("/jobs/")[1].split("/")[0])
            if jid in self.logs:
                return 0, self.logs[jid], ""
            rid = jid // 10
            green = any(r["id"] == rid and r["conclusion"] == "success" for r in self.rows)
            return 0, self.green_log if green and self.green_log is not None else self.log, ""
        if "/jobs?" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            found = next((r for r in self.rows if r["id"] == rid), None)
            if found is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            nth = int(path.split("/attempts/")[1].split("/")[0])
            done = (self.ran_at.get((rid, nth)) or self.ran.get(rid) or found["conclusion"]
                    or "success")
            state = "queued" if done == "queued" else "completed"
            # 每次重跑的 job 編號不同（真 GitHub 如此）；只有分次設定的才分
            jid = rid * 10 + (nth - 1 if (rid, nth) in self.ran_at else 0)
            unpaid, done = done == "unpaid", "failure" if done == "unpaid" else done
            jobs = [{"id": jid, "name": "job", "conclusion": done, "status": state,
                     "steps": [] if unpaid else [{"name": "step", "conclusion": done}],
                     "runner_name": "" if unpaid else "r"}]
            return ok({"total_count": 1, "jobs": jobs})
        if "/compare/" in path:
            return ok({"status": "ahead"})
        if "/contents/" in path:  # 預設是看板版的守護
            return ok({"content": "cnVuOiAtLWJvYXJkLXRpY2s="})
        if "/actions/runs/" in path:
            rid = int(path.rsplit("/", 1)[1])
            found = next((r for r in self.rows if r["id"] == rid), None)
            return ok(found) if found else (1, "", "gh: Not Found (HTTP 404)")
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
        hub = Hub(row(1), row(2, "cancelled", age_h=900), row(3, "skipped"),
                  row(4, "success", age_h=1))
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
        later = NOW + timedelta(hours=1)
        rc, lines = go(hub, now=later)
        state = B.load(hub)
        self.assertEqual(rc, 0, "暫時讀不到不讓守護自己變紅")
        self.assertEqual((state.generated_at, len(state.items)), (NOW, 1), "清單與時間不動")
        self.assertEqual(state.missed_since, later.isoformat(timespec="seconds"))
        self.assertIn("missed_since=", lines[-1])
        card = next(i for i in hub.issues if i["title"] == B.TITLE)
        self.assertIn("本趟沒更新", card["body"])
        rc, _lines = go(hub, now=NOW + timedelta(hours=4))
        self.assertEqual(rc, 3, "連續超過期限就不是暫時")
        hub.broken = set()
        rc, lines = go(hub, now=NOW + timedelta(hours=5))
        self.assertEqual((rc, B.load(hub).missed_since), (0, ""), lines)

    def test_a_real_read_failure_still_reddens_the_guard(self):
        """憑證失效（401）不是暫時：照樣 rc 3，不得藏成綠。"""
        class Denied(Hub):
            denied = False

            def _rest(self, argv):
                if self.denied and any("actions/runs?" in a for a in argv):
                    return 1, "", "gh: Bad credentials (HTTP 401)"
                return super()._rest(argv)

        hub = Denied(row(1))
        go(hub)
        hub.denied = True
        rc, lines = go(hub, now=NOW + timedelta(hours=1))
        self.assertEqual((rc, B.load(hub).trust.ok), (3, False), lines)

    def test_a_transient_issue_write_is_noted_not_red(self):
        class Flaky(Hub):
            def __call__(self, argv):
                if argv[1:3] == ["issue", "create"] and "ci-defect" in argv:
                    return 1, "", "HTTP 502: Bad Gateway"
                return super().__call__(argv)

        hub = Flaky(row(1, attempt=2))
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        self.assertTrue(B.load(hub).missed_since)
        self.assertEqual(go(hub, now=NOW + timedelta(hours=3))[0], 3, "連續太久照樣紅")

    def test_budget_counts_calls_and_never_keeps_half_evidence(self):
        hub = Hub(*(row(n, age_h=900 + n) for n in range(1, 30)))
        go(hub, budget=0)
        self.assertFalse([c for c in hub.calls if "/jobs?" in " ".join(c)])  # posix-abs-ok: URL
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
        hub.remaining = 20  # 只夠看板寫入的保留額度：整趟不做、rc 0、什麼都不寫
        rc, lines = go(hub)
        self.assertEqual((rc, hub.head), (0, None), lines)
        self.assertFalse([c for c in hub.calls if "/jobs?" in " ".join(c)])  # posix-abs-ok: URL

    def test_group_issue_number_is_written_back(self):
        hub = Hub(row(1, age_h=900))
        go(hub)
        self.assertEqual(items(hub)[1].evidence.issue, 1)
        self.assertEqual(local.group_status(1, run=hub, now=NOW)[0], 1)
        rc, line = local.group_status(99, run=hub, now=NOW)
        self.assertEqual(rc, 3, "不存在的 Issue 不得說已解")
        self.assertNotIn("resolved", line)
        rc, line = local.group_status(1, run=hub, now=NOW + timedelta(days=3))
        self.assertEqual(rc, 3, line)
        self.assertIn("過期", line)
        hub.fail = "ref/heads"
        self.assertEqual(local.group_status(1, run=hub, now=NOW)[0], 3)

    def test_resolved_only_after_the_last_member_is_gone(self):
        hub = Hub(row(1, age_h=900))
        go(hub)
        hub.rows = [row(1, "success", age_h=900, attempt=2)]
        go(hub, now=NOW + timedelta(hours=1))
        rc, line = local.group_status(1, run=hub, now=NOW + timedelta(hours=1))
        self.assertEqual((rc, "resolved" in line), (0, True), line)

    def test_stale_board_is_printed_and_nonzero(self):
        hub = Hub(row(1))
        go(hub)
        rc, line = local.board_line(hub, NOW)
        self.assertEqual(rc, 0, line)
        rc, line = local.board_line(hub, NOW + timedelta(days=3))
        self.assertEqual(rc, 1, line)
        self.assertIn("stale=72.0h", line)

    def test_board_rate_prints_the_rate_and_its_denominator(self):
        # id 隨建立序遞增：窗外的舊紅 id 最小
        hub = Hub(row(1, age_h=24 * 20), row(2, age_h=48), row(3, "success", age_h=47),
                  row(4, "success", age_h=46), row(5, "success", age_h=45))
        go(hub)
        rc, line = local.rate_line(hub, NOW)
        self.assertEqual(rc, 0, line)
        for part in ("CI_BOARD_RATE=ok", "rate=25.0%", "nongreen=1", "total=4", "days=14"):
            self.assertIn(part, line)
        hub.fail = "ref/heads"
        self.assertEqual(local.rate_line(hub, NOW)[0], 3)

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


class BilledHub(Hub):
    """`billed` 裡的 run：job 零步驟、log 早清掉了；`notes` 給不給註記由各測試決定。"""

    billed: frozenset[int] = frozenset()

    def _rest(self, argv):
        path = next(a for a in argv if a.startswith(("repos/", "rate_limit")))
        rid = int(path.split("/runs/")[1].split("/")[0]) if "/jobs?" in path else 0
        if rid in self.billed:
            return 0, json.dumps({"total_count": 1, "jobs": [
                {"id": rid * 10, "name": "job", "conclusion": "failure", "status": "completed",
                 "steps": [], "runner_name": ""}]}), ""
        if path.endswith("/logs"):
            return 1, "", "gh: Not Found (HTTP 404)"
        return super()._rest(argv)


class TestNeverStartedBacklog(unittest.TestCase):
    def test_old_unknown_items_are_asked_once_then_closed_with_their_issue(self):
        hub = BilledHub(row(1, age_h=900), row(2, "success", age_h=800),
                        row(3, age_h=900, workflow="other"))
        hub.billed = frozenset({1, 3})  # 3 號零步驟但沒有付款失敗的註記
        go(hub)  # 註記還沒有：照舊是成因不明、待判定
        state = B.load(hub)
        stale = [replace(i, evidence=replace(i.evidence, probed=True, failed_jobs=("舊名",)))
                 for i in state.items]
        B.save(replace(state, items=stale), hub)
        self.assertEqual((items(hub)[1].state, items(hub)[1].evidence.category),
                         (State.TRIAGE, "unknown"))
        hub.notes = {10: [{"message": neverstarted.PATTERNS[0]}]}
        go(hub, NOW + timedelta(hours=2))
        done = items(hub)[1]
        self.assertEqual((done.state, done.evidence.category, done.evidence.fix.run_id),
                         (State.FIXED, "never-started", 2))
        group = next(i for i in hub.issues if i["number"] == done.evidence.issue)
        self.assertEqual(group["state"], "CLOSED")
        other = items(hub)[3].evidence  # 只補問一次，舊證據原樣留著
        self.assertEqual((other.category, other.probed, other.failed_jobs),
                         ("unknown", neverstarted.PROBE, ("舊名",)))
        before = len(hub.calls)
        go(hub, NOW + timedelta(hours=4))
        self.assertFalse([c for c in hub.calls[before:] if "check-runs/" in c[-1]])

    def test_one_round_asks_at_most_sixty_newest_first(self):
        def item(rid, **kw):
            fact = SimpleNamespace(status="completed")
            return SimpleNamespace(run=fact, state=State.TRIAGE,
                                   evidence=Evidence(collected=True, **kw))

        prior = {rid: item(rid) for rid in range(1, 71)}
        prior[99] = item(99, probed=neverstarted.PROBE)
        self.assertEqual(tick._probes(prior), frozenset(range(11, 71)))  # noqa: SLF001


class TestVerdictCli(unittest.TestCase):
    def test_board_verdict_reaches_the_issue(self):
        hub = Hub(row(1, age_h=900))
        go(hub)
        seen = []

        def fake(issue, verdict, proof, *, members, run):
            seen.append((issue, verdict, proof, [m.run.id for m in members]))
            return 0, "CI_VERDICT=ok"

        with mock.patch.object(actuate, "set_verdict", fake), mock.patch.object(
                ghio, "default_runner", hub), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = ci_wait.main(["--board-verdict", "1", "open", "--proof", "仍重現"])
        self.assertEqual((rc, seen), (0, [(1, "open", "仍重現", [1])]))


class TestFlakyReachesTheBoard(unittest.TestCase):
    def test_issue_number_of_a_flaky_group_is_saved_with_the_signals(self):
        """偶發群沒有非綠成員：整合層要把 Issue 編號寫進看板，派修與畫面才看得到。"""
        hub = Hub(row(1, "success", age_h=1))
        go(hub)
        state = B.load(hub)
        state.signals = [{"key": "root-infra-ci|job|t_flaky", "run": n,
                          "at": (NOW - timedelta(days=1)).isoformat()} for n in (7, 8)]
        self.assertTrue(B.save(state, hub))
        go(hub, now=NOW + timedelta(hours=1))
        rows = B.load(hub).signals
        self.assertEqual([(r["issue"] > 0, r["open"]) for r in rows], [(True, True)] * 2)


class TestEphemeral(unittest.TestCase):
    #: 刪除要掌舵者開政策；本類其餘測試驗的是「開了之後」的界線。
    ON = Policy(delete_ephemeral=True)

    def delete(self, hub, rid, reason="t", **kw):
        kw.setdefault("policy", self.ON)
        return actuate.delete_ephemeral(rid, run=hub, now=NOW, reason=reason, **kw)

    def test_default_policy_never_sends_delete(self):
        hub = self.hub()
        hub.issues = [i for i in hub.issues if i["title"] == B.TITLE]
        said = []
        rc, line = actuate.delete_ephemeral(1, run=hub, now=NOW, reason="t")
        self.assertEqual(rc, 1, line)
        self.assertIn("delete-not-enabled", line)
        self.assertEqual(actuate.retire_branch("ci-preflight/abc", run=hub, now=NOW,
                                               say=said.append), 0, said)
        self.assertIn("delete-not-enabled", said[-1])
        self.assertTrue(any("ci-defect" in i["labels"] for i in hub.issues), "照樣歸群")
        go(hub, now=NOW + timedelta(hours=1))
        self.assertEqual(hub.deleted, [])
        self.assertFalse([c for c in hub.calls if "DELETE" in c])

    def hub(self):
        hub = Hub(row(1, branch="ci-preflight/abc"), row(2), row(3, "success", branch="ci-e2e/x"))
        go(hub)
        return hub

    def test_only_gone_ephemeral_nongreen_runs_are_deleted(self):
        hub = self.hub()
        for rid in (2, 3):
            self.assertEqual(self.delete(hub, rid)[0], 1)
        hub.branches.add("ci-preflight/abc")
        self.assertEqual(self.delete(hub, 1)[0], 1)
        self.assertEqual(hub.deleted, [])

    def test_gone_but_not_ephemeral_branch_is_refused(self):
        hub = Hub(row(4, branch="feature/x"))
        go(hub)
        self.assertEqual(self.delete(hub, 4)[0], 1)
        self.assertEqual(hub.deleted, [])

    def test_rejected_board_write_keeps_the_run(self):
        hub = self.hub()
        with mock.patch.object(actuate.board, "save", return_value=False):
            self.assertEqual(self.delete(hub, 1)[0], 3)
        self.assertEqual(hub.deleted, [])

    def test_record_is_saved_before_delete(self):
        hub = self.hub()
        rc, line = self.delete(hub, 1, "收尾")
        self.assertEqual(rc, 0, line)
        rec = B.load(hub).resolved[-1]
        self.assertEqual((rec["id"], rec["how"], rec["conclusion"], rec["reason"]),
                         (1, "deleted", "failure", "收尾"))
        self.assertEqual(len(hub.deleted), 1)

    def test_no_record_no_delete(self):
        hub = self.hub()
        hub.fail = "--method POST"
        self.assertEqual(self.delete(hub, 1)[0], 3)
        self.assertEqual(hub.deleted, [])

    def test_retire_branch_groups_then_deletes(self):
        hub = self.hub()
        hub.issues = [i for i in hub.issues if i["title"] == B.TITLE]
        self.assertEqual(actuate.retire_branch("ci-preflight/abc", run=hub, now=NOW,
                                               say=lambda _s: None, policy=self.ON), 0)
        self.assertTrue(any("ci-defect" in i["labels"] for i in hub.issues))
        self.assertEqual(len(hub.deleted), 1)
        self.assertEqual(actuate.retire_branch("main", run=hub, now=NOW, say=lambda _s: None), 1)


class TestTimeGate(unittest.TestCase):
    """守 `tools/lib/ciwait/evidence.py` 的 time-gate 判定。"""

    def category(self, name, attempt):
        hub = Hub(row(1, attempt=attempt), row(2, "success", age_h=1))
        hub.log = f"FAILED {name}::test_x - AssertionError\n##[error]boom\n"
        hub.green_log = f"PASSED {name}::test_x\n"
        fact = [f for f in tick.population.list_runs(hub)]
        red = next(f for f in fact if f.id == 1)
        return evidence.collect(red, fact, None, run=hub)

    def test_listed_test_red_on_rerun_with_fix_is_time_gate(self):
        ev = self.category("tools/tests/test_realverify_coverage_freshness.py", 2)
        self.assertTrue(ev.failed_tests and ev.fix)
        self.assertEqual(ev.category, "time-gate")

    def test_unlisted_or_first_attempt_is_an_ordinary_defect(self):
        self.assertNotEqual(self.category("tools/tests/test_ci_wait.py", 2).category, "time-gate")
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
            "contents": "write", "actions": "write", "issues": "write", "checks": "read",
            "statuses": "read"})
        self.assertEqual(self.guard["concurrency"], {"group": "ci-red-guard", "queue": "max"})
        job = self.guard["jobs"]["guard"]
        self.assertNotIn("if", job)
        runs = " ".join(s.get("run", "") for s in job["steps"])
        self.assertIn("tools/ci_wait.py --board-tick", runs)
        self.assertIn("dispatch_workflow ci-red-relay.yml", runs)
        tick_env = next(s for s in job["steps"] if s.get("id") == "guard")["env"]
        self.assertIn("workflow_run.updated_at", tick_env["CI_GUARD_TRIGGER_AT"])
        relay = next(s for s in job["steps"] if "ci-red-relay" in s.get("run", ""))
        self.assertIn("always()", relay["if"])
        checkout = next(s for s in job["steps"] if "checkout" in s.get("uses", ""))
        self.assertIs(checkout["with"]["persist-credentials"], False)

    def test_relay_never_cancels_and_is_bounded(self):
        self.assertNotIn("concurrency", self.relay)
        job = self.relay["jobs"]["relay"]
        self.assertNotIn("concurrency", job)
        self.assertGreater(job["timeout-minutes"], 120)
        run = job["steps"][0]["run"]
        self.assertIn("GITHUB_RUN_ID", run)
        self.assertIn("dispatch_workflow ci-red-guard.yml", run)

    def dispatchers(self) -> list[str]:
        """每個步驟腳本裡 `dispatch_workflow` 的函式本體。"""
        found = []
        for doc in (self.guard, self.relay):
            for job in doc["jobs"].values():
                for step in job["steps"]:
                    found += re.findall(r"^dispatch_workflow\(\) \{\n.*?^\}$", step.get("run", ""),
                                        re.M | re.S)
        return found

    def test_every_dispatch_goes_through_the_same_retry(self):
        bodies = self.dispatchers()
        self.assertEqual(len(bodies), 2)
        self.assertEqual(bodies[0], bodies[1])
        command = re.compile(r"(^|\$\(|[;&|!]|\bthen|\bdo|\belse)\s*gh workflow run\b")
        for name, doc in self.docs.items():
            for job in doc["jobs"].values():
                for step in job.get("steps", []):
                    script = step.get("run", "").replace(bodies[0], "")
                    bare = [x for x in script.splitlines()
                            if not x.lstrip().startswith("#") and command.search(x)]
                    self.assertEqual(bare, [], f"{name}：派發要走 dispatch_workflow")

    def test_a_transient_dispatch_error_neither_breaks_the_chain_nor_goes_red(self):
        """2026-12-29 run 52599412493：一次 HTTP 502 就讓接力鏈中斷、守護自己變紅。"""
        bash = usable_bash_for_fixture()
        self.assertIsNotNone(bash, "沒有可用的 bash")
        body = self.dispatchers()[0]
        for says, fails, rc, calls in (("HTTP 502: Bad Gateway", 2, 0, 3),
                                       ("HTTP 503: unavailable", 9, 0, 5),
                                       ("HTTP 404: Not Found", 9, 1, 1),
                                       ("HTTP 403: Resource not accessible", 9, 1, 1),
                                       ("could not find any workflows named x", 9, 1, 1),
                                       ("HTTP 403: API rate limit exceeded", 9, 0, 1)):
            with self.subTest(says=says), tempfile.TemporaryDirectory() as tmp:
                script = (f"gh() {{ echo . >> calls; [ $(grep -c . calls) -gt {fails} ] && "
                          f"return 0; echo '{says}'; return 1; }}\nsleep() {{ :; }}\n{body}\n"
                          "dispatch_workflow x.yml --ref main\n")
                got = subprocess.run([bash, "-e", "-c", script], cwd=tmp, capture_output=True,
                                     text=True, encoding="utf-8", errors="replace", timeout=60)
                self.assertEqual(got.returncode, rc, got.stdout + got.stderr)
                self.assertEqual(len((Path(tmp) / "calls").read_text(encoding="utf-8").split()), calls)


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
        go(hub, now=datetime.now(UTC))  # CLI 用真時鐘判過期
        rc, out = self.cli(hub, "--board")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out[-1].startswith("CI_BOARD=ok nongreen=1 "))
        self.assertTrue(self.cli(hub, "--board", "--recompute")[1][-1].startswith("CI_BOARD=ok "))

    def test_removed_flags_are_usage_errors(self):
        for flag in ("--cloud-guard", "--red-audit", "--heal-red", "--main-red", "--sweep"):
            self.assertEqual(self.cli(Hub(), flag)[0], 3, flag)

    def test_nongreen_list_is_the_frozen_one(self):
        self.assertIn("skipped", NONGREEN)


def reruns(hub):
    return [c[3] for c in hub.calls if c[1:3] == ["run", "rerun"]]


@contextlib.contextmanager
def github_env(**extra):
    """模擬 Actions 環境：回傳讀 `GITHUB_OUTPUT` 的函式。"""
    with tempfile.TemporaryDirectory(prefix="ciwait_gh_output_") as folder:
        out = Path(folder) / "out"
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out), **extra}):
            yield lambda: out.read_text(encoding="utf-8").split() if out.is_file() else []


class Refusing(Hub):
    """run 1 的重跑一律被 GitHub 拒絕。"""

    def __call__(self, argv):
        if argv[:4] == ["gh", "run", "rerun", "1"]:
            self.calls.append(argv)
            return 1, "", "cannot be rerun; its workflow file may be broken"
        return super().__call__(argv)


class TestQaReruns(unittest.TestCase):
    def test_the_guard_reruns_its_own_red_while_running(self):
        """P1-5（QA R1：28 天、5 趟、重跑 0 次）。"""
        hub = Hub(row(1, workflow="ci-red-guard", event="schedule"),
                  row(9, None, status="in_progress", workflow="ci-red-guard", age_h=0))
        with github_env(GITHUB_RUN_ID="9"):
            go(hub)
        self.assertEqual(reruns(hub), ["1"])

    def test_refused_rerun_moves_on_and_is_visible(self):
        """P2-2（QA R2：1 筆被拒，48 趟後 5 筆全紅）。"""
        hub = Refusing(row(1, age_h=100), row(2, age_h=50), row(3, "success", age_h=1))
        rc, lines = go(hub)
        self.assertEqual((rc, reruns(hub)), (3, ["1", "2"]), lines)
        first = items(hub)[1]
        self.assertEqual(first.evidence.rerun_errors, 1)
        self.assertIn("重跑被拒 1 次", first.reason)
        self.assertIn("broken", first.evidence.last_error)
        self.assertIn("rerun_rejected=1", lines[-1])
        before = len(reruns(hub))
        rc, lines = go(hub, now=NOW + timedelta(hours=1))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(reruns(hub)[before:], ["2"], "被拒過的排到後面")

    def test_anything_sent_or_in_flight_comes_back_in_fifteen_minutes(self):
        """P1-6（QA R13：發出改道後沒有接力）。"""
        with github_env() as written:
            go(Hub(row(1)))
            self.assertEqual(written(), ["next_wait_sec=900"])
        hub = Hub(row(1, attempt=2, age_h=0.1),
                  row(5, None, status="in_progress", event="workflow_dispatch",
                      workflow="macos-compat-ci", age_h=0))
        with github_env() as written:
            go(hub)
            self.assertEqual(written(), ["next_wait_sec=900"])
        self.assertEqual(B.load(hub).in_flight, [5])

    def test_a_dead_queue_is_freed_and_the_old_macos_reds_move_again(self):
        """真例縮影：幽靈排隊在看板上只算「在途」，macOS 舊紅全部讓路，2026-12-24 起兩天沒動。"""
        mac = "macos-compat-ci"
        ghost = row(9, None, "queued", "ci-preflight/x", 48, 3, mac)
        hub = Hub(row(1, workflow=mac, age_h=60), ghost, row(20, "success", age_h=1))
        hub.branches.add("ci-preflight/x")
        hub.ran[9] = "cancelled"  # 上一次沒領到機器
        rc, lines = go(hub)
        self.assertEqual((rc, hub.cancelled, reruns(hub)), (0, [9], ["1"]), lines)
        self.assertEqual(B.load(hub).in_flight, [], "不再當成有人在跑")
        go(hub, now=NOW + timedelta(hours=1))
        again = [c for c in hub.calls if c[-1].split("/")[-2:] == ["9", "rerun"]]
        self.assertTrue(again, "取消後照常重跑")
        self.assertEqual(hub.cancelled, [9])

    def test_a_dead_queue_github_holds_is_not_our_rejection(self):
        """真例 run 51351334085：GitHub 自己還沒排進去，取消回 409。不記被拒、守護不變紅、別支照跑，
        原文留在證據裡給守衛看，下一趟再試。"""
        mac, said = "macos-compat-ci", f"Cannot cancel a workflow re-run that {NOT_QUEUED}."
        hub = Hub(row(1, workflow=mac, age_h=60), row(20, "success", age_h=1),
                  row(9, None, "queued", "ci-preflight/x", 48, 3, mac))
        hub.branches.add("ci-preflight/x")
        hub.refuse_cancel, hub.ran[9] = said, "cancelled"
        for hour in range(4):
            rc, lines = go(hub, now=NOW + timedelta(hours=hour))
            self.assertEqual(rc, 0, lines)
            ghost = items(hub)[9].evidence
            self.assertEqual(ghost.rerun_errors, 0)
            self.assertIn(said, ghost.last_error)
        self.assertEqual(reruns(hub)[0], "1", "macOS 舊紅沒有陪它等")
        self.assertEqual(hub.cancelled, [9] * 4, "每趟都再試一次")

    def test_a_swallowed_rerun_is_judged_by_the_run_that_really_happened(self):
        """重跑被 GitHub 吞掉時 attempt 不動、job 還是上一次的：沒取過證的補取（看板重建後也走得
        通）；真的還在排、一步都沒跑過的不能當成紅來派修。"""
        for ran, collected, state in (("failure", True, State.FIXING),
                                      ("queued", False, State.RERUN)):
            with self.subTest(ran):
                hub = Hub(row(9, None, "queued", "main", 48, 2), row(20, "success", age_h=99))
                hub.ran[9], hub.refuse_cancel = ran, NOT_QUEUED
                go(hub)
                got = items(hub)[9]
                self.assertEqual((got.evidence.collected, got.state), (collected, state))

    def _red_then(self, status, end, proven=False):
        """第 1 次真失敗並取過證，第 2 次沒跑成（`end`＝那次 job 的結論；queued＝還在排）。"""
        test = "tools/t.py::test_real"
        hub = Hub(row(9), row(10, "success", age_h=40), row(20, "success", age_h=1))
        hub.log = f"FAILED {test} - AssertionError\n##[error]boom\n"
        hub.green_log = f"PASSED {test if proven else 'tools/t.py::test_other'}\n"
        hub.ran_at = {(9, 1): "failure", (9, 2): end}
        go(hub, now=NOW - timedelta(hours=30))
        self.assertEqual(items(hub)[9].evidence.failed_tests, (test,))
        over = {"queued": None, "unpaid": "failure"}.get(end, end)
        hub.rows[0].update(status=status, conclusion=over, run_attempt=2,
                           updated_at=(NOW - timedelta(hours=20)).isoformat())
        hub.logs[91] = "##[error]缺片\n"
        hub.notes[91] = [{"message": neverstarted.PATTERNS[0]}] if end == "unpaid" else []
        hub.refuse_cancel = NOT_QUEUED
        self.assertEqual(go(hub)[0], 0)
        return hub, test

    def test_a_rerun_that_never_ran_does_not_hide_the_real_red(self):
        """最新那次沒跑成（次數加了卻還在排；跑到一半被新推送取消）：第 1 次的真失敗仍是證據。拿空的
        那次來判會變成「沒有程式可修」，main 又有綠，守衛就放行——藏紅。"""
        short = mock.patch.object(  # 分片沒領到機器，彙總 job 因缺片而 failure
            lastrun.capacity, "judge_run",
            side_effect=lambda r, *_a, **_k: ["沒領到機器"] if r["attempt"] == 2 else None)
        for status, end, world in (
                ("queued", "queued", contextlib.nullcontext()),
                ("completed", "cancelled", contextlib.nullcontext()),
                ("completed", "unpaid", contextlib.nullcontext()),
                ("completed", "failure", short)):
            with self.subTest(end), world:
                hub, test = self._red_then(status, end)
                got = items(hub)[9]
                self.assertEqual((got.evidence.failed_tests, got.evidence.fix), ((test,), None))
                self.assertNotIn(got.state, (State.FIXED, State.ARCHIVED))
                late = NOW + timedelta(hours=5)
                live = [f for f in tick.population.list_runs(hub) if f.id == 9]
                self.assertEqual(gate.judge(live, B.load(hub), late).excused, ())

    def test_only_a_run_that_really_went_red_is_looked_back_to(self):
        """往回找的是真的紅過的那次：超時算、只是被取消的不算；最新那次自己超時就是它自己的紅。"""
        slow = [{"message": "The job has exceeded the maximum execution time of 20m0s"}]
        for first, second, notes, category, judged in (
                ("cancelled", "cancelled", {90: slow}, "timeout", 1),
                ("cancelled", "cancelled", {}, "cancelled", 0),
                ("failure", "cancelled", {91: slow}, "timeout", 0)):
            with self.subTest(first=first, notes=sorted(notes)):
                hub = Hub(row(9, "cancelled", attempt=2))
                hub.ran_at, hub.notes = {(9, 1): first, (9, 2): second}, notes
                red = next(iter(tick.population.list_runs(hub)))
                got = evidence.collect(red, [red], None, run=hub)
                self.assertEqual((got.category, got.judged, got.attempt), (category, judged, 2))
        hub = Hub(row(9, "cancelled", attempt=3))
        hub.ran_at = {(9, 1): "failure", (9, 2): "unpaid", (9, 3): "cancelled"}
        hub.notes = {91: [{"message": neverstarted.PATTERNS[0]}]}
        third = next(iter(tick.population.list_runs(hub)))
        got = evidence.collect(third, [third], None, run=hub)
        self.assertEqual(got.judged, 1, "付款失敗那次也是沒跑成，要再往前找")
        jobs = lastrun.red_jobs(SimpleNamespace(run=third, evidence=got), hub, evidence.jobs_of)
        self.assertEqual([j["id"] for j in jobs], [90], "紅的 job 讀的是紅的那次")
        hub.ran_at, hub.notes = {(9, 1): "failure", (9, 2): "cancelled"}, {}
        with mock.patch.object(lastrun.capacity, "judge_run", return_value=["沒領到機器"]):
            self.assertEqual(evidence.collect(red, [red], None, run=hub).judged, 0)

    def test_a_cancelled_rerun_is_rerun_again_and_closes_on_proof(self):
        """真紅還沒被重跑確認過：再重跑；原測試在 main 上真的跑過了才結案。比的是紅的那次的 job。"""
        hub, _ = self._red_then("completed", "cancelled")
        got = items(hub)[9]
        self.assertEqual((got.state, got.action, got.evidence.judged),
                         (State.RERUN, "rerun_all", 1))
        hub.rows.append(row(30, "success", age_h=-1))  # 之後才有的 main 綠，原測試列名通過
        hub.green_log = "PASSED tools/t.py::test_real\n"
        hub.calls.clear()
        go(hub, now=NOW + timedelta(hours=3))
        got = items(hub)[9]
        self.assertEqual((got.state, got.evidence.fix.tests), (State.FIXED, "proven"))
        paths = " ".join(a for c in hub.calls for a in c)
        asked = {n for n in (1, 2) if f"/runs/9/attempts/{n}/jobs" in paths}
        self.assertEqual(asked, {1}, "比的是紅的那次的 job，不是沒跑成的那次")

    def test_a_rerun_seen_running_first_is_still_collected_when_it_ends(self):
        """看板先看到重跑進行中（次數已換、證據還是上一次的），跑完後要取新的那次。"""
        hub, _ = self._red_then("in_progress", "queued")
        hub.logs[91] = "FAILED tools/t.py::test_second - x\n##[error]boom\n"
        hub.ran_at[9, 2] = "failure"
        hub.rows[0].update(status="completed", conclusion="failure", updated_at=NOW.isoformat())
        go(hub, now=NOW + timedelta(hours=1))
        got = items(hub)[9].evidence
        self.assertEqual((got.attempt, got.failed_tests), (2, ("tools/t.py::test_second",)))

    def test_quiet_board_asks_for_no_relay(self):
        hub = Hub(row(1, age_h=900))
        with github_env() as written:
            go(hub)
            self.assertEqual(written(), [])

    def test_failed_tick_still_asks_for_a_relay(self):
        hub = Hub(row(1))
        hub.fail = "ref/heads"
        with github_env() as written:
            self.assertEqual(go(hub)[0], 3)
            self.assertEqual(written(), ["next_wait_sec=1800"])


def judged(issue):
    """人工判定寫進看板的那一筆改動（`--board-verdict` 只動判定列，不動看板時間）。"""
    return lambda theirs: verdicts.put(theirs.verdicts, issue, "c" * 40, NOW.isoformat(),
                                       "run:9/tests:1", [1])


class TestWriteRace(unittest.TestCase):
    """2026-12-26 main 兩筆守護紅（run 51843133924、51843375453）：人工判定逐群送出時，守護每次算完
    要存都搶輸，重算一次再輸就 rc 3——自己製造非綠（OI-20261226-005）。"""
    LATER = NOW + timedelta(hours=1)

    def race(self, *changes):
        """守護每次要存檔前，先有別人把 `changes` 的下一筆寫進看板。回 (rc, 輸出, 算了幾趟)。"""
        hub, real, todo = Hub(row(1)), B.save, iter(changes)
        go(hub)

        def save(state, run):
            if change := next(todo, None):
                other = lambda argv: hub(argv)  # noqa: E731 — 另一個寫入者自己的 runner
                theirs = B.load(other)
                change(theirs)
                self.assertTrue(real(theirs, other))
            return real(state, run)

        with mock.patch.object(B, "save", save), \
                mock.patch.object(tick, "compute", wraps=tick.compute) as computed:
            rc, lines = go(hub, now=self.LATER)
        return hub, rc, lines, computed.call_count

    def test_a_verdict_landing_first_is_merged_without_starting_over(self):
        hub, rc, lines, passes = self.race(judged(7), judged(8))
        state = B.load(hub)
        self.assertEqual((rc, passes, state.generated_at), (0, 1, self.LATER), lines)
        self.assertEqual([v["issue"] for v in state.verdicts], [7, 8])

    def test_a_verdict_withdrawn_meanwhile_stays_withdrawn(self):
        """併過一次之後對方又撤掉：下一次合併要以併過的那份為底，不得把它救回來。"""
        hub, rc, lines, passes = self.race(
            judged(7), lambda theirs: verdicts.drop(theirs.verdicts, 7))
        self.assertEqual((rc, passes, B.load(hub).verdicts), (0, 1, []), lines)

    def test_another_guard_writing_first_starts_over(self):
        """別支守護整份重算過：不能拿舊的蓋上去，照舊整趟重算。"""
        def newer(theirs):
            theirs.generated_at = NOW + timedelta(minutes=30)

        hub, rc, lines, passes = self.race(newer)
        self.assertEqual((rc, passes, B.load(hub).generated_at), (0, 2, self.LATER), lines)

    def test_a_writer_that_changed_more_than_verdicts_starts_over(self):
        """獨立 QA s48 P3-1：記下刪除的那支同樣不動看板時間，只看時間會把它的紀錄蓋掉。"""
        gone = {"id": 99, "attempt": 1, "how": "deleted", "at": NOW.isoformat()}
        hub, rc, lines, passes = self.race(lambda theirs: theirs.resolved.append(gone))
        self.assertEqual((rc, passes), (0, 2), lines)
        self.assertIn(gone, B.load(hub).resolved)

    def test_losing_every_time_is_not_red_and_comes_back_in_a_minute(self):
        """看板時間不動：真的一直寫不進去，過期後各關照擋。"""
        with github_env() as written:
            hub, rc, lines, passes = self.race(*map(judged, range(7, 40)))
            self.assertEqual(written()[-1], "next_wait_sec=60")
        self.assertEqual((rc, passes, B.load(hub).generated_at), (0, 2, NOW), lines)
        self.assertIn("看板沒寫進去", "\n".join(lines))

    def test_each_side_keeps_what_it_changed(self):
        old = [{"issue": n, "fix": "old"} for n in (1, 2, 3)]
        newer, adopted = {"issue": 1, "fix": "newer"}, {"issue": 4, "fix": "guard"}
        # 守護撤了 1、2，收編 4；別人重判 1、撤了 3
        self.assertEqual(verdicts.merge(old, [old[2], adopted], [newer, old[1]]),
                         [newer, adopted])


class TestFirstImportStillRed(unittest.TestCase):
    """主控裁決 A：匯入時 main 上該 workflow 之後沒有任何成功＝目前仍紅，不是歷史積壓。"""

    def backlog(self, hub):
        return {i.run.id: i.backlog for i in B.load(hub).items}

    def test_only_reds_followed_by_a_main_success_of_that_workflow_are_history(self):
        hub = Hub(row(1, age_h=50), row(2, "success", age_h=40), row(3, age_h=30),
                  row(4, age_h=50, workflow="other"),
                  row(5, "success", age_h=1, workflow="other", branch="x"),
                  row(6, age_h=20, branch="x"), row(7, age_h=20, event="pull_request"),
                  row(8, age_h=900, workflow="third"))
        go(hub)
        self.assertEqual(self.backlog(hub),
                         {1: True, 3: False, 4: False, 6: True, 7: True, 8: False})

    def test_a_current_red_on_main_is_dispatched_like_a_new_one(self):
        hub = Hub(row(1, attempt=2))
        go(hub)
        members = list(B.defect_groups(B.load(hub).items).values())
        self.assertTrue(B.dispatchable(members[0], NOW))
        self.assertFalse(B.needs_verdict(members[0]))

    def test_a_rebuild_applies_the_same_rule_and_the_thirty_day_window(self):
        hub = Hub(row(1, age_h=900, workflow="old"))
        go(hub)
        next(i for i in hub.issues if i["title"] == B.TITLE)["createdAt"] = NOW.isoformat()
        hub.head = None
        hub.rows += [row(2, age_h=50), row(3, "success", age_h=40), row(4, age_h=30)]
        go(hub, now=NOW + timedelta(hours=1))
        self.assertEqual(self.backlog(hub), {1: True, 2: True, 4: False})


class TestQaNeverLanded(unittest.TestCase):
    def test_preflight_red_off_main_is_archived_once_grouped_and_branch_gone(self):
        class OffMain(Hub):
            def _rest(self, argv):
                if any(a.endswith("...main") for a in argv):
                    return 0, json.dumps({"status": "diverged"}), ""
                return super()._rest(argv)

        hub = OffMain(row(1, attempt=2, branch="ci-preflight/abc"))
        hub.branches.add("ci-preflight/abc")
        go(hub)
        self.assertIs(items(hub)[1].state, State.FIXING)
        hub.branches.discard("ci-preflight/abc")
        go(hub, now=NOW + timedelta(hours=1))
        self.assertEqual((items(hub)[1].state, items(hub)[1].reason),
                         (State.ARCHIVED, "never_landed"))
        # 主控裁決 B：同一趟留言說明並關群，不刪任何 run
        group = next(i for i in hub.issues if i["title"] != B.TITLE)
        closes = [c for c in hub.calls if c[1:3] == ["issue", "close"]]
        self.assertEqual((group["state"], len(closes), hub.deleted), ("CLOSED", 1, []))
        self.assertIn("never_landed", closes[0][closes[0].index("--comment") + 1])
        go(hub, now=NOW + timedelta(hours=2))
        self.assertEqual(group["state"], "CLOSED")


class TestQaFixRecheck(unittest.TestCase):
    def test_a_recheck_cut_off_by_budget_is_resumed(self):
        """P2-4（QA R8：25 趟後 60 筆只有 11 筆拿到證明）。"""
        class Later(Hub):
            merged = False

            def _rest(self, argv):
                if any("/compare/" in a and not a.endswith("...main") for a in argv):
                    return 0, json.dumps({"status": "ahead" if self.merged else "diverged"}), ""
                return super()._rest(argv)

        hub = Later(*(row(n, attempt=2, age_h=900 + n) for n in range(1, 31)))
        go(hub)
        hub.merged = True
        hub.rows.append(row(99, "success", age_h=-1, sha="e" * 40))
        for hour in range(2, 14):
            go(hub, now=NOW + timedelta(hours=hour), budget=60)
        self.assertEqual(sum(bool(i.evidence.fix) for i in items(hub).values()), 30)


class TestQaWallClock(unittest.TestCase):
    def test_evidence_stops_at_the_wall_clock_and_the_board_is_still_written(self):
        hub = Hub(*(row(n, age_h=900 + n) for n in range(1, 20)))
        ticks = iter(range(0, 100_000, 100))
        rc, lines = go(hub, clock=lambda: next(ticks))
        done = [i for i in items(hub).values() if i.evidence.collected]
        self.assertEqual(rc, 0, lines)
        self.assertTrue(0 < len(done) < 19, len(done))

    def test_progress_is_saved_before_the_tick_finishes(self):
        hub = Hub(row(1, age_h=900), row(2, age_h=901))
        with mock.patch.object(tick, "CHECKPOINT_EVERY", 1), \
                mock.patch.object(tick, "_act", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                go(hub)
        self.assertEqual(sorted(items(hub)), [1, 2])


class TestQaRebuiltBoard(unittest.TestCase):
    def test_a_lost_board_branch_says_so_and_new_reds_are_not_backlog(self):
        """P2-10（QA R17）。"""
        hub = Hub(row(1, age_h=900))
        go(hub)
        online = B.load(hub).started_at
        self.assertEqual(online, NOW.isoformat(timespec="seconds"), "首次上線時刻＝舊帳的界線")
        next(i for i in hub.issues if i["title"] == B.TITLE)["createdAt"] = online
        hub.head = None
        hub.rows.append(row(2, age_h=1))
        later = NOW + timedelta(hours=1)
        _rc, lines = go(hub, now=later)
        state = B.load(hub)
        self.assertEqual(state.rebuilt_at, later.isoformat(timespec="seconds"))
        self.assertEqual({i.run.id: i.backlog for i in state.items}, {1: True, 2: False})
        card = next(i for i in hub.issues if i["title"] == B.TITLE)
        self.assertIn("重建於", card["body"])
        self.assertTrue(any("重建於" in line for line in lines))
        go(hub, now=NOW + timedelta(hours=2))
        self.assertEqual(B.load(hub).rebuilt_at, state.rebuilt_at)
        self.assertEqual(B.load(hub).started_at, online, "重建不得把舊帳的界線往後推")


class TestQaSurvivingMutants(unittest.TestCase):
    """QA 第 7 節自擬突變 X1、X5～X9、X11～X13、X15。"""

    def test_x1_neutral_is_nongreen(self):
        hub = Hub(row(1, "neutral"))
        go(hub)
        self.assertEqual(sorted(items(hub)), [1])

    def test_x5_failed_defect_group_sync_fails_the_tick(self):
        hub = Hub(row(1, attempt=2))
        with mock.patch.object(actuate, "sync_groups", side_effect=tick.ReadError("boom")):
            self.assertEqual(go(hub)[0], 3)

    def test_x6_a_rerun_in_flight_stays_on_the_board(self):
        hub = Hub(row(1))
        go(hub)
        hub.rows = [row(1, None, status="in_progress", attempt=2)]
        go(hub, now=NOW + timedelta(hours=1))
        self.assertIs(items(hub)[1].state, State.RERUN)

    def test_x8_a_new_attempt_is_collected_again(self):
        hub = Hub(row(1, age_h=900))
        go(hub)
        hub.log = "FAILED tools/t.py::test_new - x\n##[error]boom\n"
        hub.rows = [row(1, age_h=900, attempt=2)]
        go(hub, now=NOW + timedelta(hours=1))
        self.assertIn("test_new", " ".join(items(hub)[1].evidence.failed_tests))

    def test_x9_an_untrusted_board_never_exits_early(self):
        class Denied(Hub):  # 5xx 算暫時、看板仍可信；憑證失效才會讓看板不可信
            denied = False

            def _rest(self, argv):
                if self.denied and any("actions/runs?" in a for a in argv):
                    return 1, "", "gh: Bad credentials (HTTP 401)"
                return super()._rest(argv)

        hub = Denied(row(1))
        go(hub)
        hub.denied = True
        go(hub, now=NOW + timedelta(hours=1))
        self.assertFalse(B.load(hub).trust.ok, "前提不成立，下面的斷言是空轉")
        hub.denied = False
        go(hub, now=NOW + timedelta(hours=2), trigger_at=(NOW - timedelta(hours=1)).isoformat())
        self.assertTrue(B.load(hub).trust.ok)

    def test_x11_a_write_conflict_recomputes_once(self):
        hub = Hub(row(1))
        real, answers = B.save, iter([False, None])

        def save(state, run):
            return real(state, run) if next(answers) is None else False

        with mock.patch.object(tick.board, "save", side_effect=save) as spy:
            rc, lines = go(hub)
        self.assertEqual((rc, spy.call_count), (0, 2), lines)
        self.assertEqual(sorted(items(hub)), [1])

    def test_x12_a_board_write_error_is_not_success(self):
        hub = Hub(row(1))
        with mock.patch.object(tick.board, "save", side_effect=tick.ReadError("422")):
            rc, lines = go(hub)
        self.assertEqual(rc, 3, lines)

    def test_x13_flaky_signals_reach_the_board(self):
        class Flaky(Hub):
            def _rest(self, argv):
                if any("/attempts/1/jobs" in a for a in argv):
                    jobs = [{"id": 7, "name": "job", "conclusion": "failure", "steps": []}]
                    return 0, json.dumps({"total_count": 1, "jobs": jobs}), ""
                return super()._rest(argv)

        hub = Flaky(row(1, "success", attempt=2, age_h=1))
        go(hub)
        self.assertEqual([s["run"] for s in B.load(hub).signals], [1])

    def test_x15_the_newest_red_is_collected_first(self):
        hub = Hub(row(1, age_h=901), row(2, age_h=900))
        meter = tick.Meter(hub)
        runs = tick.population.list_runs(meter)
        meter.limit = meter.calls + 4
        got, _failed = tick._collect(runs, runs, {}, meter, NOW)  # noqa: SLF001
        self.assertEqual(sorted(got), [2])


if __name__ == "__main__":
    unittest.main()
