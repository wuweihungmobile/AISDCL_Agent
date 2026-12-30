"""看板一趟（`lib/ciwait/tick.py`）與整合裁決 1～11 的鎖。GitHub 一律用記憶體替身。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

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
    prune,
    refresh,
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

    def test_board_rate_ignores_the_guard_even_after_its_records_are_pruned(self):
        real = [row(2, age_h=48), row(3, "success", age_h=47)]
        for guard in ("ci-red-guard", "ci-red-relay"):
            own = [row(4, "success", age_h=46, workflow=guard),
                   row(5, age_h=45, workflow=guard)]
            hub = Hub(*real, *own)
            go(hub)
            before = local.rate_line(hub, NOW)
            self.assertIn("rate=50.0% nongreen=1 total=2", before[1])
            hub.rows = list(real)  # 守護的綠紀錄與紅紀錄都從清單上消失
            go(hub)
            self.assertEqual(local.rate_line(hub, NOW), before)

    def test_turning_green_leaves_a_resolved_record(self):
        hub = Hub(row(1))
        go(hub)
        hub.rows = [row(1, "success", attempt=2)]
        go(hub, now=NOW + timedelta(hours=1))
        state = B.load(hub)
        self.assertEqual(state.items, [])
        self.assertEqual([(r["id"], r["how"]) for r in state.resolved], [(1, "green")])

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


def cron_fires_per_day(cron: str) -> int:
    """一條 cron 在有跑的日子裡觸發幾次（分×時；日／月／週欄只會讓它更少）。"""
    def size(field: str, span: int) -> int:
        hit: set[int] = set()
        for part in field.split(","):
            base, _slash, step = part.partition("/")
            if base == "*":
                lo, hi = 0, span - 1
            elif "-" in base:
                lo, hi = map(int, base.split("-"))
            else:
                lo = int(base)
                hi = span - 1 if step else lo
            hit.update(range(lo, hi + 1, int(step or 1)))
        return len(hit)

    minute, hour = cron.split()[:2]
    return size(minute, 60) * size(hour, 24)


def long_waits(script: str) -> list[str]:
    """步驟腳本裡超過 5 分鐘、或看不出多久的等待。"""
    found = []
    shell = r"(?m)(?:^|[;&|]|\bdo\b|\bthen\b)\s*sleep\s+([^\s;)&|]+)"
    for word in re.findall(shell, script):
        unit = {"s": 1, "m": 60, "h": 3600, "d": 86400}.get(word[-1:], None)
        number = word[:-1] if unit else word
        if not number.replace(".", "", 1).isdigit() or float(number) * (unit or 1) > 300:
            found.append(f"sleep {word}")
    for word in re.findall(r"time\.sleep\(\s*([^)]*)\)", script):
        if not word.replace(".", "", 1).isdigit() or float(word) > 300:
            found.append(f"time.sleep({word})")
    for unit, word in re.findall(r"Start-Sleep(?:\s+-(Seconds|Milliseconds))?\s+(\S+)", script):
        if not word.isdigit() or int(word) > (300_000 if unit == "Milliseconds" else 300):
            found.append(f"Start-Sleep {word}")
    return found


#: 步驟腳本裡看得出在派發 workflow 的字樣：`gh`（含 `$GH` 這種變數）workflow run、任何打
#: `…/dispatches` 的呼叫（curl／gh api）、github-script 的 createWorkflowDispatch。
_DISPATCH = re.compile(
    r"(?m)(?:^|\$\(|[;&|!]|\bthen\b|\bdo\b|\belse\b)\s*(?:gh|\"?\$\{?\w+\}?\"?)\s+workflow\s+run\b"
    r"|[\"']workflow[\"']\s*,\s*[\"']run[\"']|/dispatches\b|createWorkflowDispatch")


def dispatching(script: str) -> bool:
    """去掉整行註解後看有沒有派發字樣。"""
    code = "\n".join(x for x in script.splitlines() if not x.lstrip().startswith("#"))
    return bool(_DISPATCH.search(code))


class TestQuietWorkflows(unittest.TestCase):
    """守護退回「每支 CI 完成就跑、睡覺等回看」會再淹沒 Actions 清單（12-30：97% 是守護）。"""

    #: 准用的觸發事件；其他（check_run、repository_dispatch、issues、workflow_run…）都會讓一支
    #: workflow 被 CI 自己或別人的事件不斷叫起。真要例外就在 `EXTRA_TRIGGERS` 逐一列名並寫理由。
    TRIGGERS = frozenset({"push", "pull_request", "schedule", "workflow_dispatch"})
    EXTRA_TRIGGERS: dict[tuple[str, str], str] = {}
    #: 允許派發別支 workflow 的步驟（`(workflow, 步驟名)`）與理由；目前沒有任何一個。
    DISPATCHING_STEPS: dict[tuple[str, str], str] = {}
    #: tools/ 裡會派發 workflow 的地方與理由（本機或守護的 Python，不是步驟）。
    DISPATCHING_CODE = {
        "autopilot/cipreflight.py": "合入預跑：推暫存分支後派推送觸發不到的 workflow（本機）",
        "ciwait/actuate.py": "守護改道重跑：同一支 macOS workflow 換機型",
        "ciwait/refresh.py": "本機補一趟守護（看板沒跟上才派，10 分節流）",
    }

    def setUp(self):
        import yaml  # noqa: PLC0415 — 零相依沙箱裡其餘測試照收

        folder = _HERE.parents[1] / ".github" / "workflows"
        self.docs = {p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
                     for p in folder.glob("*.yml")}
        self.guard = self.docs["ci-red-guard"]

    def on(self, doc):
        got = doc.get("on", doc.get(True))
        return got if isinstance(got, dict) else dict.fromkeys(
            [got] if isinstance(got, str) else got)

    def steps(self):
        for name, doc in self.docs.items():
            for job in doc["jobs"].values():
                for step in job.get("steps", []):
                    script = step.get("run", "") + str((step.get("with") or {}).get("script", ""))
                    yield name, step.get("name", step.get("uses", "")), script, step

    def test_guard_runs_four_times_a_day_or_on_demand(self):
        on = self.on(self.guard)
        self.assertEqual(sorted(on), ["schedule", "workflow_dispatch"])
        self.assertEqual([cron_fires_per_day(x["cron"]) for x in on["schedule"]], [4])
        self.assertEqual(self.guard["permissions"], {
            "contents": "write", "actions": "write", "issues": "write", "checks": "read",
            "statuses": "read"})
        self.assertEqual(self.guard["concurrency"], {"group": "ci-red-guard", "queue": "max"})
        job = self.guard["jobs"]["guard"]
        self.assertNotIn("if", job)
        self.assertIn("tools/ci_wait.py --board-tick",
                      " ".join(s.get("run", "") for s in job["steps"]))
        checkout = next(s for s in job["steps"] if "checkout" in s.get("uses", ""))
        self.assertIs(checkout["with"]["persist-credentials"], False)

    def test_no_schedule_fires_more_than_four_times_a_day(self):
        self.assertEqual(cron_fires_per_day("23 * * * *"), 24)
        self.assertEqual(cron_fires_per_day("*/15 1-2 * * *"), 8)
        for name, doc in self.docs.items():
            total = sum(cron_fires_per_day(x["cron"]) for x in self.on(doc).get("schedule") or [])
            self.assertLessEqual(total, 4, f"{name}：每天觸發 {total} 次")

    def test_no_workflow_is_triggered_by_another_completing(self):
        extra = [(name, event) for name, doc in self.docs.items()
                 for event in self.on(doc) if event not in self.TRIGGERS]
        self.assertEqual(extra, list(self.EXTRA_TRIGGERS))

    def test_no_step_dispatches_a_workflow(self):
        for script in ('curl -X POST "$API/actions/workflows/x.yml/dispatches"',
                       "GH=gh; $GH workflow run x.yml", 'gh api -X POST "r/dispatches"',
                       '["gh", "workflow", "run"]',
                       "github.rest.actions.createWorkflowDispatch({})"):
            self.assertTrue(dispatching(script), script)
        self.assertFalse(dispatching("# gh workflow run x\necho workflow_run"))
        found = [(name, step_name) for name, step_name, script, step in self.steps()
                 if dispatching(script) or "workflow-dispatch" in step.get("uses", "")]
        self.assertEqual(found, list(self.DISPATCHING_STEPS))

    def test_the_code_that_dispatches_is_named(self):
        lib = _HERE.parent / "lib"
        mine = {p.relative_to(lib).as_posix() for p in lib.rglob("*.py")
                if "realverify" not in p.parts and re.search(
                    r'"workflow",\s*"run"|/dispatches\b', p.read_text(encoding="utf-8"))}
        self.assertEqual(mine, set(self.DISPATCHING_CODE))
    def test_no_step_waits_more_than_five_minutes(self):
        self.assertEqual(long_waits("sleep 600\nx; sleep 10m\nsleep $WAIT\n"),
                         ["sleep 600", "sleep 10m", "sleep $WAIT"])
        short = "sleep 300\ntime.sleep(300)\nStart-Sleep -Milliseconds 250"
        self.assertEqual(long_waits(short), [])
        for name, step_name, script, _step in self.steps():
            self.assertEqual(long_waits(script), [], f"{name}：{step_name}")


class TestPrune(unittest.TestCase):
    """守護清自己的綠舊紀錄（D8）：只刪自己的、只刪 success、留最新 8 筆。"""

    def mine(self, hub, **env):
        said = []
        with mock.patch.dict(os.environ, {"GITHUB_WORKFLOW": "ci-red-guard", **env}):
            prune.sweep(tick.population.list_runs(hub), hub, said.append, sleep=lambda _s: None)
        return said

    def guards(self, count, first=100, conclusion="success", workflow="ci-red-guard"):
        return [row(first + n, conclusion, workflow=workflow, event="schedule", age_h=1)
                for n in range(count)]

    def gone(self, hub):
        return [int(p.rsplit("/", 1)[1]) for p in hub.deleted]

    def test_only_old_successes_of_our_own_workflows_are_deleted(self):
        hub = Hub(*self.guards(12), *self.guards(3, 50, workflow="ci-red-relay"),
                  *self.guards(2, 60, "failure"), *self.guards(2, 70, "cancelled"),
                  *self.guards(20, 500, workflow="root-infra-ci"),
                  row(80, None, "in_progress", workflow="ci-red-guard", age_h=0))
        self.mine(hub)
        self.assertEqual(self.gone(hub), [50, 51, 52, 100, 101, 102, 103])

    def test_the_newest_eight_stay(self):
        hub = Hub(*self.guards(8))
        self.mine(hub)
        self.assertEqual(hub.deleted, [])

    def test_at_most_fifty_a_tick_oldest_first_one_second_apart(self):
        hub = Hub(*self.guards(80))
        naps = []
        with mock.patch.dict(os.environ, {"GITHUB_WORKFLOW": "ci-red-guard"}):
            prune.sweep(tick.population.list_runs(hub), hub, lambda _s: None, sleep=naps.append)
        self.assertEqual(self.gone(hub), list(range(100, 150)))
        self.assertEqual(naps, [1.0] * 49)

    def test_only_the_cloud_guard_deletes(self):
        hub = Hub(*self.guards(12))
        self.mine(hub, GITHUB_WORKFLOW="")
        self.assertEqual(hub.deleted, [])

    def test_a_tick_prunes_and_a_failed_delete_does_not_redden_it(self):
        class Refused(Hub):
            def __call__(self, argv):
                if "DELETE" in argv:
                    self.calls.append(argv)
                    return 1, "", "gh: Resource not accessible (HTTP 403)"
                return super().__call__(argv)

        me = row(999, None, "in_progress", workflow="ci-red-guard", age_h=0)
        for hub, deletes in ((Hub(*self.guards(12), me), 5), (Refused(*self.guards(12), me), 1)):
            with mock.patch.dict(os.environ, {"GITHUB_WORKFLOW": "ci-red-guard",
                                              "GITHUB_RUN_ID": "999"}):
                rc, lines = go(hub, sleep=lambda _s: None)
            self.assertEqual(rc, 0, lines)
            self.assertEqual(len([c for c in hub.calls if "DELETE" in c]), deletes, lines)
            self.assertEqual(any("清理舊紀錄停在" in x for x in lines), deletes == 1, lines)

    def test_the_list_shrinking_after_a_prune_is_not_distrusted(self):
        """刪掉的全是看板外的綠：總數大減，看板照樣可信（D8）。"""
        old = [row(n, "success", workflow="ci-red-guard", age_h=30) for n in range(100, 200)]
        hub = Hub(row(1), *old)
        self.assertEqual(go(hub)[0], 0)
        hub.rows = hub.rows[:1] + hub.rows[-8:]
        rc, lines = go(hub, now=NOW + timedelta(hours=6))
        self.assertEqual(rc, 0, lines)
        self.assertTrue(B.load(hub).trust.ok, lines)
        self.assertEqual(sorted(items(hub)), [1])


class Guarded(Hub):
    """Hub 之外再答 `gh run list --workflow ci-red-guard.yml`；派出去的那趟照 `finishes` 跑完。"""

    def __init__(self, *rows, last=None, finishes=True):
        super().__init__(*rows)
        self.guard = [last] if last else []
        self.finishes, self.listed = finishes, 0
        self.dispatched: list[list[str]] = []

    def __call__(self, argv):
        if argv[1:3] == ["run", "list"]:
            self.calls.append(argv)
            self.listed += 1  # 第一次列出時照原狀態，之後才算跑完
            if (self.guard and self.finishes and self.listed > 1
                    and self.guard[0]["status"] != "completed"):
                self.guard[0].update(status="completed", conclusion="success")
            return 0, json.dumps(self.guard[:1]), ""
        if argv[1:3] == ["workflow", "run"]:
            self.dispatched.append(argv)
            top = self.guard[0]["databaseId"] + 1 if self.guard else 1
            self.guard = [guard_run(top, "queued", ago_min=0)]
            return 0, "", ""
        return super().__call__(argv)


def guard_run(rid, status="completed", ago_min=60):
    at = (NOW - timedelta(minutes=ago_min)).isoformat()
    return {"databaseId": rid, "status": status, "conclusion": "success", "createdAt": at,
            "updatedAt": at}


class TestBoardRefresh(unittest.TestCase):
    """本機補一趟（D3）：看板沒跟上才派，全綠不派，10 分內跑過或正在跑不另派。"""

    def ensure(self, hub, now=NOW, may_dispatch=True, force=False):
        said = []
        refresh.ensure(hub, say=said.append, may_dispatch=may_dispatch, now=lambda: now,
                       sleep=lambda _s: None, force=force)
        return "\n".join(said)

    def boarded(self, *rows, **kw):
        hub = Guarded(*rows, **kw)
        go(hub)
        return hub

    def test_a_board_that_covers_everything_is_not_refreshed(self):
        for rows, hint in (((row(1, "success"),), ""),
                           ((row(1, attempt=2), row(2, "success", age_h=1)), "--force")):
            hub = self.boarded(*rows)
            said = self.ensure(hub)
            self.assertEqual((hint in said, bool(said)), (True, bool(hint)), said)
            self.assertEqual(hub.dispatched, [])

    def test_a_stale_board_is_refreshed_even_when_green(self):
        hub = self.boarded(row(1, "success"), last=guard_run(7))
        said = self.ensure(hub, now=NOW + timedelta(hours=gate.STALE_HOURS + 1))
        self.assertEqual(hub.dispatched,
                         [["gh", "workflow", "run", "ci-red-guard.yml", "--ref", "main"]], said)
        self.assertIn("守護 run 8 跑完", said)

    def test_an_unlisted_red_or_a_new_attempt_or_an_overdue_rerun_is_refreshed(self):
        for name, change, later in (
                ("unlisted", lambda h: h.rows.append(row(3, age_h=1)), 0),
                ("attempt", lambda h: h.rows[0].update(run_attempt=2), 0),
                ("overdue", lambda h: None, 3)):
            with self.subTest(name):
                hub = self.boarded(row(1))
                change(hub)
                said = self.ensure(hub, now=NOW + timedelta(hours=later))
                self.assertEqual(len(hub.dispatched), 1, said)

    def test_a_main_green_after_the_board_is_compared_against_open_reds(self):
        for name, extra, expect in (
                ("main-green", row(9, "success", age_h=-1), 1),
                ("other-branch", row(9, "success", age_h=-1, branch="x"), 0),
                ("other-workflow", row(9, "success", age_h=-1, workflow="ci"), 0),
                ("already-seen", row(9, "success", age_h=1), 0)):
            with self.subTest(name):
                hub = self.boarded(row(1, attempt=2))
                hub.rows.append(extra)
                said = self.ensure(hub, now=NOW + timedelta(hours=2))
                self.assertEqual(len(hub.dispatched), expect, said)

    def test_a_green_hiding_workflow_nobody_looked_into_is_refreshed(self):
        nightly = dict(workflow="macos-compat-ci", event="schedule")
        for name, extra, expect in (
                ("unseen", row(9, "success", age_h=-1, **nightly), 1),
                ("push-event", row(9, "success", age_h=-1, workflow="macos-compat-ci"), 0),
                ("plain", row(9, "success", age_h=-1), 0)):
            with self.subTest(name):
                hub = self.boarded(row(1, "success"))
                hub.rows.append(extra)
                said = self.ensure(hub, now=NOW + timedelta(hours=2))
                self.assertEqual(len(hub.dispatched), expect, said)

    def test_the_guards_own_finished_run_never_asks_for_another(self):
        """守護的紅未結時，它自己剛跑完的那趟綠（起跑在看板之前、跑完在之後）不得再叫一趟：拿完成
        時間比，就會每次推送都派、永遠補不完。"""
        own = dict(workflow="ci-red-guard", event="schedule")
        hub = self.boarded(row(1, attempt=2, **own))
        self.assertNotIn(B.load(hub).items[0].state, (State.FIXED, State.ARCHIVED))
        tail = row(9, "success", age_h=0.1, **own)
        tail["updated_at"] = (NOW + timedelta(minutes=1)).isoformat()
        hub.rows.append(tail)
        said = self.ensure(hub, now=NOW + timedelta(minutes=30))
        self.assertEqual(hub.dispatched, [], said)
        self.assertIn("--force", said, "推不動時要講得出下一步")

    def test_a_main_green_after_every_red_is_closed_sends_nothing(self):
        """紅都結案了，之後每一支 main 綠都不該再派；改壞＝每次推送多一筆守護紀錄。"""
        hub = self.boarded(row(1, attempt=2), row(2, "success", age_h=1))
        board = B.load(hub)
        board.items = [replace(i, state=State.FIXED) for i in board.items]
        self.assertTrue(board.items and B.save(board, hub))
        hub.rows.append(row(9, "success", age_h=-1))
        said = self.ensure(hub, now=NOW + timedelta(hours=2))
        self.assertEqual(hub.dispatched, [], said)

    def test_an_unreadable_success_list_is_refreshed_not_waved_through(self):
        """讀不到成功清單＝不知道有沒有漏，不得當成沒事放行。"""
        hub = self.boarded(row(1, "success"))
        hub.broken.add("status=success")
        said = self.ensure(hub)
        self.assertEqual(len(hub.dispatched), 1, said)
        self.assertIn("成功清單讀不到", said)

    def test_force_sends_one_tick_but_still_respects_a_recent_one(self):
        """沒料到的卡住也要有出路；但 10 分內剛跑過仍不另派，`--force` 不得變成洗版的後門。"""
        hub = self.boarded(row(1, "success"))
        said = self.ensure(hub, force=True)
        self.assertEqual(len(hub.dispatched), 1, said)
        recent = self.boarded(row(1, "success"), last=guard_run(7, ago_min=5))
        self.assertIn("不另派", self.ensure(recent, force=True))
        self.assertEqual(recent.dispatched, [])

    def test_a_board_holding_a_deleted_run_is_refreshed(self):
        hub = self.boarded(row(1, attempt=2), row(2, "success", age_h=1))
        del hub.rows[0]
        said = self.ensure(hub)
        self.assertEqual(len(hub.dispatched), 1, said)
        self.assertIn("多收了", said)

    def test_a_red_listed_without_evidence_is_refreshed(self):
        hub = self.boarded(row(1, attempt=2))
        board = B.load(hub)
        board.items = [replace(i, state=State.TRIAGE, evidence=replace(i.evidence, collected=False))
                       for i in board.items]
        self.assertTrue(B.save(board, hub))
        said = self.ensure(hub)
        self.assertEqual(len(hub.dispatched), 1, said)
        self.assertIn("還沒取證", said)

    def test_a_recent_or_running_tick_is_not_dispatched_again(self):
        later = NOW + timedelta(hours=gate.STALE_HOURS + 1)
        ago = int((later - NOW).total_seconds() // 60)
        for name, last, word in (
                ("recent", guard_run(7, ago_min=5 - ago), "不另派"),
                ("running", guard_run(7, "in_progress", ago_min=5 - ago), "等它")):
            with self.subTest(name):
                hub = self.boarded(row(1, "success"), last=last)
                said = self.ensure(hub, now=later)
                self.assertEqual(hub.dispatched, [], said)
                self.assertIn(word, said)

    def test_a_run_stuck_for_hours_does_not_block_a_new_one(self):
        hub = self.boarded(row(1, "success"), last=guard_run(7, "queued", ago_min=0),
                           finishes=False)
        said = self.ensure(hub, now=NOW + timedelta(hours=gate.STALE_HOURS + 1))
        self.assertEqual(len(hub.dispatched), 1, said)
        self.assertIn("分內沒跑完", said)

    def test_tests_and_ci_never_dispatch_and_errors_only_speak(self):
        hub = self.boarded(row(1, "success"))
        later = NOW + timedelta(hours=gate.STALE_HOURS + 1)
        self.assertIn("不派守護", self.ensure(hub, now=later, may_dispatch=False))
        self.assertEqual(hub.dispatched, [])
        down = lambda argv: (1, "", "gh: Server Error (HTTP 500)")  # noqa: E731
        self.assertIn("補看板沒做成", self.ensure(down, now=later))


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
        with mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "9"}):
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

    def test_a_dispatched_run_in_flight_is_listed(self):
        """P1-6（QA R13）：改道派出去的那支在看板的在途清單上。"""
        hub = Hub(row(1, attempt=2, age_h=0.1),
                  row(5, None, status="in_progress", event="workflow_dispatch",
                      workflow="macos-compat-ci", age_h=0))
        go(hub)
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

    def test_a_tick_that_cannot_read_the_board_is_red(self):
        hub = Hub(row(1))
        hub.fail = "ref/heads"
        self.assertEqual(go(hub)[0], 3)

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

    def test_losing_every_time_is_not_red_and_leaves_the_board_time(self):
        """看板時間不動：真的一直寫不進去，過期後各關照擋。"""
        hub, rc, lines, passes = self.race(*map(judged, range(7, 40)))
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

    def test_x9_an_untrusted_board_is_recomputed_by_the_next_tick(self):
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
        go(hub, now=NOW + timedelta(hours=2))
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
