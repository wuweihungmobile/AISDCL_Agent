"""非綠守衛的唯一判準（`lib/ciwait/gate.py`；APD §21.12 十一；§9.13 (k)；REQ-AP-CI-54）。"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import B, FakeGitHub, board, fact, item  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import candidate, gate, ghio, localfacts, population, trialred  # noqa: E402
from lib.ciwait.model import (  # noqa: E402
    HIDDEN,
    ONLY_ROOTED,
    Evidence,
    Excuse,
    FixProof,
    Policy,
    ReadError,
    State,
)

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
TIP = "f" * 40


def red(rid=1, state=State.FIXING, first_h=5.0, due_h=None, backlog=False, conclusion="failure",
        workflow="root-infra-ci", branch="main", made_h=5.0, attempt=2, action="", event="push",
        head_repo="", **ev):
    """一筆看板項；時間一律相對本檔的 NOW。"""
    first = NOW - timedelta(hours=first_h)
    ev = {"collected": True, "issue": 2, "attempt": attempt, "failed_jobs": ("unit",), **ev}
    base = item(rid, state=state, owner="issue#2", conclusion=conclusion, workflow=workflow,
                branch=branch, attempt=attempt)
    made = NOW - timedelta(hours=made_h)
    return replace(base, first_seen=first, triage_due=first + timedelta(hours=2), action=action,
                   term_due=first + timedelta(hours=72), backlog=backlog,
                   due=None if due_h is None else NOW + timedelta(hours=due_h),
                   run=replace(base.run, created_at=made, updated_at=made, event=event,
                               head_repo=head_repo, path=f".github/workflows/{workflow}.yml"),
                   evidence=Evidence(**ev))


ONLINE = NOW - timedelta(days=2)      # 看板首次上線


def world(items, **kw):
    kw.setdefault("at", NOW - timedelta(minutes=5))
    kw.setdefault("started_at", ONLINE.isoformat())
    kw.setdefault("guarded_at", ONLINE.isoformat())
    return board(items, **kw)


OLD_OK = Policy(excuse_cutoff=ONLINE)


def judge(items, live=None, now=NOW, **kw):
    runs = [i.run for i in items if i.run.conclusion != HIDDEN] if live is None else live
    return gate.judge(runs, world(items), now, **kw)


CAPACITY = {"state": State.RERUN, "category": "cloud-capacity", "capacity_streak": 1, "due_h": 0.2}
EXTERNAL = {"state": State.RERUN, "category": "external", "due_h": 0.2,
            "log_tail": "Received status code 429 from server"}
FIXED = {"state": State.FIXED, "fix": FixProof("c" * 40, 9, ("unit",), "proven")}
ROOTED = {"state": State.ARCHIVED, "verdict": "rooted", "covered": True, "verdict_fix": "c" * 40,
          "verdict_at": "2026-12-26T00:00:00+00:00", "verdict_proof": "run:9/tests:1"}
CAUGHT = {"state": State.ARCHIVED, "never_landed": True, "branch": "ci-preflight/x"}
LANDLESS = {**CAUGHT, "branch": "feature/x"}
LEGACY = {"workflow": "ci-red-guard", "conclusion": "cancelled", "legacy_guard": True,
          "made_h": 24 * 5}
FORK = {"state": State.BLOCKED, "conclusion": "action_required", "event": "pull_request",
        "head_repo": "someone/fork", "issue": 0, "failed_jobs": ()}
FORK_RED = {**FORK, "conclusion": "failure"}


class TestExcuses(unittest.TestCase):
    def test_excuse_set_is_closed_and_each_needs_evidence(self):
        """每個理由拿掉任一件證據就不成立；九種以外沒有理由。"""
        cases = (
            (Excuse.CAPACITY_RETRY, CAPACITY, [{"capacity_streak": 0}, {"due_h": -1.1},
                                               {"category": "unknown"}, {"due_h": None}]),
            (Excuse.EXTERNAL_RETRY, EXTERNAL, [{"log_tail": "boom"}, {"attempt": 5},
                                               {"due_h": -1.1}]),
            (Excuse.FIXED, FIXED, [{"fix": None},
                                   {"fix": FixProof("c" * 40, 0, ("unit",), "proven")},
                                   {"fix": FixProof("c" * 40, 9, ("unit",))},
                                   {"fix": FixProof("c" * 40, 9, ("unit",), "unproven")},
                                   {"fix": FixProof("c" * 40, 9, ("other",), "proven")}]),
            (Excuse.ROOTED, ROOTED, [{"covered": False}, {"verdict_fix": ""}, {"verdict_at": ""},
                                     {"verdict_proof": ""}]),
            (Excuse.PREFLIGHT_CAUGHT, CAUGHT, [{"never_landed": False}, {"issue": 0},
                                               {"branch": "ci-e2e/x"}]),
            (Excuse.NEVER_LANDED, LANDLESS, [{"never_landed": False}, {"issue": 0}]),
            (Excuse.AWAITING_APPROVAL, FORK, [{"head_repo": ""}, {"event": "push"}]),
            (Excuse.FOREIGN_PR, FORK_RED, [{"head_repo": ""}, {"event": "workflow_dispatch"}]),
            (Excuse.LEGACY, LEGACY, [{"legacy_guard": False}, {"made_h": 1},
                                     {"conclusion": "failure"}, {"workflow": "root-infra-ci"}]),
        )
        # CANDIDATE_PROVEN 不由 `excuse` 給，要有候選的試跑（TestTrialRed）
        self.assertEqual({c[0] for c in cases}, set(Excuse) - {Excuse.CANDIDATE_PROVEN})
        for want, good, breaks in cases:
            self.assertEqual(gate.excuse(red(**good), NOW, OLD_OK)[0], want)
            self.assertEqual(judge([red(**good)]).rc, 0, want)
            for change in breaks:
                got, why = gate.excuse(red(**{**good, **change}), NOW, OLD_OK)
                self.assertIsNone(got, (want, change))
                self.assertTrue(why, "要說缺什麼")
                self.assertEqual(judge([red(**{**good, **change})]).rc, 1, (want, change))

    def test_never_started_waits_on_the_same_deadline_as_an_outside_cause(self):
        stalled = {"state": State.RERUN, "category": "never-started", "due_h": 0.2}
        self.assertEqual(gate.excuse(red(**stalled), NOW, OLD_OK)[0], Excuse.EXTERNAL_RETRY)
        for change in ({"attempt": 5}, {"due_h": -1.1}, {"due_h": None}):
            self.assertIsNone(gate.excuse(red(**{**stalled, **change}), NOW, OLD_OK)[0], change)
        green = {**stalled, "fix": FixProof("c" * 40, 9, ("unit",), "no-code")}
        self.assertEqual(gate.excuse(red(**green), NOW, OLD_OK)[0], Excuse.FIXED)

    def test_vague_verdicts_are_not_a_reason(self):
        """S2 P1-5：`bypassed`／`open` 可以記，照擋。"""
        for verdict in ("bypassed", "open"):
            got = judge([red(verdict=verdict)])
            self.assertEqual(got.rc, 1)
            self.assertIn("不是理由", got.blocked[0].missing)

    def test_capacity_excuse_lapses_when_rerun_overdue(self):
        self.assertEqual(judge([red(**{**CAPACITY, "due_h": -0.9})]).rc, 0)
        self.assertEqual(judge([red(**{**CAPACITY, "due_h": -1.1})]).rc, 1)
        # 首跑的紅 `due` 是 25 天後；守護看到之後一直沒重跑就不算理由
        first = {**CAPACITY, "attempt": 1, "action": "rerun_all", "due_h": 24 * 24}
        self.assertEqual(judge([red(**first, first_h=1.9)]).rc, 0)
        self.assertEqual(judge([red(**first, first_h=2.1)]).rc, 1)

    def test_a_deliberate_probe_after_the_cutoff_has_no_reason(self):
        """界線＝看板首次上線時刻，不是寫死的日期；不知道何時上線就一筆都不算舊帳。"""
        old, new = red(branch="ci-e2e/x", made_h=24 * 5), red(branch="ci-e2e/x", made_h=5)
        self.assertIsNone(Policy().excuse_cutoff)
        for started, item_, want in ((ONLINE.isoformat(), old, 0), (ONLINE.isoformat(), new, 1),
                                     (NOW.isoformat(), new, 0), ("", old, 1)):
            got = gate.judge([item_.run], world([item_], started_at=started), NOW)
            self.assertEqual(got.rc, want, (started, item_.run.created_at))


class TestJudge(unittest.TestCase):
    def test_unlisted_nongreen_blocks_after_grace(self):
        """看板漏列的紅，靠即時清單擋得到。"""
        def live(hours):
            made = NOW - timedelta(hours=hours)
            return [replace(fact(7), created_at=made, updated_at=made)]
        got = judge([], live=live(3))
        self.assertEqual((got.rc, got.blocked[0].run), (1, 7))
        self.assertIn("missing=7:看板沒列到", got.line())
        self.assertEqual(judge([], live=live(1)).rc, 0)

    def test_owner_or_issue_never_exempts(self):
        """S2 P1-2：立單、修失敗、等核准，過了寬限一律擋。"""
        for state, why in ((State.FIXING, "尚未修好"), (State.BLOCKED, "等人處置"),
                           (State.TRIAGE, "尚未修好")):
            self.assertEqual(judge([red(state=state, first_h=1.9)]).rc, 0)
            got = judge([red(state=state, first_h=80)])
            self.assertEqual(got.rc, 1, state)
            self.assertIn(why, got.blocked[0].missing)
        waiting = red(state=State.BLOCKED, conclusion="action_required", first_h=80)
        self.assertEqual(judge([waiting]).rc, 1)

    def test_recent_backlog_item_is_not_exempt(self):
        self.assertEqual(judge([red(backlog=True, first_h=71)]).rc, 0)
        self.assertEqual(judge([red(backlog=True, first_h=73)]).rc, 1)

    def test_older_than_thirty_days_is_counted_not_blocked(self):
        got = judge([red(made_h=24 * 31, first_h=100), red(2, **FIXED)])
        self.assertEqual((got.rc, got.nongreen, got.old), (0, 1, 1))

    def test_unreadable_stale_or_disabled_is_never_pass(self):
        fine = red(**FIXED)
        cases = {
            "看板不存在": None,
            "不可信": world([fine], ok=False, reason="x"),
            "沒更新": world([fine], at=NOW - timedelta(hours=gate.STALE_HOURS + 0.1)),
            "連續讀寫": world([fine], missed_since=(
                NOW - timedelta(hours=gate.STALE_HOURS + 1)).isoformat()),
            "沒查過": world([fine], hidden_pending=1),
        }
        for word, state in cases.items():
            got = gate.judge([fine.run], state, NOW, at="push")
            self.assertEqual(got.rc, 3, word)
            self.assertIn(word, got.reason)
            self.assertTrue(got.line().startswith("CI_RED_GATE=unknown at=push "), got.line())
        ok = world([fine], missed_since=(NOW - timedelta(hours=1)).isoformat())
        self.assertEqual(gate.judge([fine.run], ok, NOW).rc, 0, "剛開始讀不到還不到期限")

    def test_evidence_of_an_older_attempt_expires(self):
        kept = red(**CAPACITY)
        for minutes, rc in ((20, 0), (40, 1)):
            again = replace(kept.run, attempt=3, updated_at=NOW - timedelta(minutes=minutes))
            self.assertEqual(judge([kept], live=[again]).rc, rc, minutes)

    def test_a_red_job_inside_a_green_run_counts(self):
        """S2 P1-7：看板上的 HIDDEN 項不在 GitHub 的非綠清單裡，照樣要有理由。"""
        got = judge([red(conclusion=HIDDEN)])
        self.assertEqual((got.rc, got.nongreen), (1, 1))

    def test_a_green_that_proves_nothing_blocks_and_says_how_to_prove_it(self):
        """S4 洞 1：同 job 之後綠過、但看不出原測試跑過 ⇒ 照擋，並給出路。"""
        got = judge([red(fix_gap="run 9 同 job 綠，但綠 log 沒有這支測試名",
                         failed_tests=("t.A.b",))])
        self.assertEqual(got.rc, 1)
        self.assertIn("run 9 同 job 綠", got.blocked[0].missing)
        for word in ("--board-verdict 2 rooted", "run=<那支 main 綠 run 的編號>"):
            self.assertIn(word, got.blocked[0].way)
        self.assertIn(got.blocked[0].way, "\n".join(got.lines()))
        self.assertNotIn("--board-verdict", got.line(), "末行只留原因")

    def test_a_rerun_that_turned_green_is_not_held_against_anyone(self):
        self.assertEqual(judge([red()], live=[]).rc, 0)


def run_row(rid, sha, conclusion="success"):
    at = (NOW - timedelta(hours=1)).isoformat()
    return {"id": rid, "name": "root-infra-ci", "path": "w", "event": "push", "head_sha": sha,
            "head_branch": "ci-preflight/x", "status": "completed", "conclusion": conclusion,
            "created_at": at, "updated_at": at, "run_attempt": 1, "html_url": ""}


class Hub(FakeGitHub):
    """看板之外，再加：即時清單、候選提交上的 run、job、log 與原始碼。"""

    def __init__(self, items, live=None, **kw):
        super().__init__()
        assert B.save(world(items, **kw), self)
        self.live = [i.run for i in items] if live is None else live
        self.tip_rows: list[dict] = []
        self.jobs: dict[int, list[dict]] = {}
        self.sources: dict[str, str] = {}
        self.compare = "diverged"  # 紅提交相對 main（`ahead`＝已在 main 上）

    def _api(self, argv):
        path = argv[-1]
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        if "/git/" in " ".join(argv):
            return super()._api(argv)
        if "/compare/" in path:
            return ok({"status": self.compare})
        if "head_sha=" in path:
            rows = [r for r in self.tip_rows if f"head_sha={r['head_sha']}" in path]
            return ok({"total_count": len(rows), "workflow_runs": rows})
        if "/jobs?" in path:
            rows = self.jobs.get(int(path.split("/runs/")[1].split("/")[0]), [])
            return ok({"total_count": len(rows), "jobs": rows})
        return 1, "", "gh: Not Found (HTTP 404)"


class TestEvaluate(unittest.TestCase):
    def setUp(self):
        for name, value in (("recent_nongreen", lambda run, _since: list(run.live)),
                            ("one_run", lambda _rid, _run: None)):
            p = mock.patch.object(population, name, value)
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory(prefix="ci_red_gate_repo_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args, **env):
        got = subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t.example",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            capture_output=True, text=True, encoding="utf-8", check=True,
            env={**__import__("os").environ, **env} if env else None)
        return got.stdout.strip()

    def commit(self, text, path="src/a.py", **env):
        """改 `path` 一行再提交；空字串＝空提交。"""
        if path:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("x\n")
            self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", text, **env)
        return self.git("rev-parse", "HEAD")

    def ask(self, hub, tip="", **kw):
        said = []
        rc = gate.enforce("push", root=self.root, tip=tip, base=self.base, run=hub, now=NOW,
                          say=said.append, **kw)
        return rc, said

    def test_fix_branch_passes_only_when_red_job_green_on_tip(self):
        hub = Hub([red()])
        plain = self.commit("work")
        self.assertEqual(self.ask(hub, plain)[0], 1, "沒有 CI-Fix 照擋")
        tip = self.commit("fix it\n\nCI-Fix: #2")
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, "只有宣告、job 還沒在候選上綠")
        self.assertTrue(any("還沒有綠的：unit" in s for s in said), said)
        rc, said = self.ask(hub, tip, need_green=False)
        self.assertEqual(rc, 0, "合入開頭只看宣告")
        self.assertIn("CI_FIX_WORKFLOWS=root-infra-ci.yml", said, "預跑要跑到哪幾支要講出來")
        hub.tip_rows, hub.jobs = [run_row(9, tip)], {9: [{"id": 1, "name": "unit",
                                                          "conclusion": "failure"}]}
        self.assertEqual(self.ask(hub, tip)[0], 1, "候選上那支 job 也紅")
        hub.jobs = {9: [{"id": 1, "name": "unit", "conclusion": "success"}]}
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 0, said)
        self.assertIn("fixing=#2", said[-1])
        hub.tip_rows.insert(0, run_row(12, tip, "failure"))
        hub.jobs[12] = [{"id": 2, "name": "unit", "conclusion": "failure"}]
        self.assertEqual(self.ask(hub, tip)[0], 1, "同一提交後來又紅：最新一次才算")
        hub.jobs[12][0]["conclusion"] = "skipped"
        self.assertEqual(self.ask(hub, tip)[0], 0, "略過不蓋掉先前的綠")

    def test_the_fix_hint_covers_groups_in_grace_and_marks_scheduled_reds(self):
        nightly = red(7, workflow="drift-daily", first_h=1.0)
        nightly = replace(nightly, run=replace(nightly.run, event="schedule"))
        hub = Hub([red(first_h=1.0), nightly, red(8, workflow="old", made_h=24 * 31)])
        rc, said = self.ask(hub, self.commit("x\n\nCI-Fix: #2"), need_green=False)
        self.assertEqual(rc, 0)
        self.assertIn("CI_FIX_WORKFLOWS=drift-daily.yml@dispatch,root-infra-ci.yml", said)
        self.base = self.git("rev-parse", "HEAD")
        rc, said = self.ask(hub, self.commit("y\n\nCI-Fix: #77"), need_green=False)
        self.assertFalse([s for s in said if s.startswith("CI_FIX") and "root-infra" in s],
                         "#2 之外的宣告不增列")

    def test_a_fix_claim_for_something_else_does_not_open_the_gate(self):
        hub = Hub([red()])
        tip = self.commit("x\n\nCI-Fix: #77")
        rc, said = self.ask(hub, tip, need_green=False)
        self.assertEqual(rc, 1)
        self.assertTrue(any("CI-Fix #77 不成立" in s for s in said), said)
        tip = self.commit("提到 CI-Fix: #2 但不是獨立一行")
        self.assertEqual(gate.claims(self.root, self.base, tip), {77: {}})

    def test_fixing_one_of_two_groups_is_enough_to_move(self):
        """不鎖死：多群紅時一次修一群。"""
        hub = Hub([red(), red(5, issue=6)])
        tip = self.commit("x\n\nCI-Fix: #6")
        hub.tip_rows, hub.jobs = [run_row(9, tip)], {9: [{"id": 1, "name": "unit",
                                                          "conclusion": "success"}]}
        self.assertEqual(self.ask(hub, tip)[0], 0)

    def test_every_read_failure_is_unknown(self):
        hub = Hub([red(**FIXED)])
        self.assertEqual(self.ask(hub)[0], 0)
        for broken in (ReadError("HTTP 502"), RuntimeError("bug")):
            with mock.patch.object(population, "recent_nongreen", side_effect=broken):
                rc, said = self.ask(hub)
            self.assertEqual(rc, 3, broken)
            self.assertIn("CI_RED_GATE=unknown", said[-1])
        hub.fail = "git/ref"
        self.assertEqual(self.ask(hub)[0], 3)
        self.assertEqual(self.ask(Hub([red(**FIXED)]), "no-such-commit")[0], 3)

    def test_cli_prints_the_line_and_the_rc(self):
        for hub, rc in ((Hub([red(**FIXED)], at=datetime.now(UTC)), 0), (FakeGitHub(), 3)):
            hub.live = []
            out = io.StringIO()
            with mock.patch.object(ghio, "default_runner", hub), contextlib.redirect_stdout(out):
                self.assertEqual(ci_wait.main(["--red-gate", "merge"]), rc)
            self.assertRegex(out.getvalue().splitlines()[-1], r"^CI_RED_GATE=\w+ at=merge ")

    def test_the_candidate_may_live_in_another_tree(self):
        """合入的候選提交在 clone 裡，`gh` 卻要在主樹問。"""
        tip = self.commit("only here")
        hub = Hub([red(**FIXED)], at=datetime.now(UTC))
        for tree, rc in (([], 3), (["--tree", str(self.root)], 0)):
            with mock.patch.object(ghio, "default_runner", hub), \
                    contextlib.redirect_stdout(io.StringIO()):
                got = ci_wait.main(["--red-gate", "merge", "--tip", tip, "--base", self.base,
                                    *tree])
            self.assertEqual(got, rc, tree)

    def test_unpushed_main_older_than_two_hours_is_named(self):
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.assertEqual(localfacts.unpushed(self.root, NOW), "")
        when = (NOW - timedelta(hours=3)).isoformat()
        self.commit("fix\n\nCI-Fix: #2", GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when)
        said = localfacts.unpushed(self.root, NOW)
        self.assertIn("1 筆沒推上 GitHub", said)
        self.assertIn("#2", said)
        self.assertEqual(localfacts.unpushed(self.root, NOW - timedelta(hours=2)), "")

    def test_a_fix_branch_that_cannot_merge_is_named(self):
        self.git("checkout", "-q", "-b", "fix-x")
        self.commit("fix\n\nCI-Fix: #2")
        self.git("checkout", "-q", "main")
        row = {"branch": "fix-x", "step": "end", "verdict": "red",
               "ts": (NOW - timedelta(hours=3)).isoformat()}
        self.assertIn("fix-x（#2）", localfacts.unmerged(self.root, NOW, [row])[0])
        self.assertEqual(localfacts.unmerged(self.root, NOW, [row, {**row, "verdict": "ok"}]), [])


class TestDeadQueue(unittest.TestCase):
    def test_a_dead_queue_is_no_excuse(self):
        """GitHub 說在排隊＝有人在管，只在真的會輪到時成立；排隊超過 6 小時沒開始就不收。"""
        for hours, status, want in ((5, "queued", gate.PASS), (8, "queued", gate.BLOCKED),
                                    (8, "in_progress", gate.PASS)):
            with self.subTest(status, hours=hours):
                red_one = red(**{**CAPACITY, "first_h": 80})
                live = replace(red_one.run, status=status, conclusion="",
                               updated_at=NOW - timedelta(hours=hours))
                got = judge([red_one], [live])
                self.assertEqual(got.rc, want)
                self.assertTrue(all("--board-refresh" in b.way for b in got.blocked), got.blocked)

    def test_a_dead_queue_github_will_not_let_go_blocks_nobody(self):
        """真例 run 51351334085：GitHub 收下重跑沒排進去，取消、再按都回 409／403，誰都動不了。守護
        記下它的原文才放行；放行的只有沒領到機器這類，真失敗照擋，而且給得出能走的路。"""
        refused = "gh: Cannot cancel a workflow re-run that has not yet queued. (HTTP 409)"
        for said, want in ((refused, gate.PASS), ("HTTP 403", gate.BLOCKED)):
            with self.subTest(said):
                red_one = red(**{**CAPACITY, "first_h": 80, "last_error": said})
                live = replace(red_one.run, status="queued", conclusion="",
                               updated_at=NOW - timedelta(hours=40))
                self.assertEqual(judge([red_one], [live]).rc, want)
        real = red(state=State.FIXING, first_h=80, last_error=refused)
        live = replace(real.run, status="queued", conclusion="",
                       updated_at=NOW - timedelta(hours=40))
        got = judge([real], [live])
        self.assertEqual(got.rc, gate.BLOCKED)
        self.assertNotIn("--board-refresh", got.blocked[0].way, "真失敗的路是修，不是等守護")


class TestLiveList(unittest.TestCase):
    def hub(self, rows, total=None):
        def run(argv):
            path = argv[-1]
            hit = rows if "status=failure" in path else []
            page = int(path.rsplit("page=", 1)[1])
            return 0, json.dumps({"total_count": len(hit) if total is None else total,
                                  "workflow_runs": hit[(page - 1) * 100:page * 100]}), ""
        return run

    def test_reads_every_page_and_refuses_a_short_list(self):
        rows = [run_row(n, "a" * 40, "failure") for n in range(1, 151)]
        since = NOW - timedelta(days=30)
        self.assertEqual(len(population.recent_nongreen(self.hub(rows), since)), 150)
        with self.assertRaises(ReadError):
            population.recent_nongreen(self.hub(rows[:3], total=9), since)

    def test_a_rerun_in_progress_is_looked_up_one_by_one(self):
        """即時清單只有已結束的非綠；重跑中的不得因此從守衛眼前消失。"""
        running = replace(red().run, status="in_progress", conclusion="", attempt=3)
        with mock.patch.object(population, "recent_nongreen", lambda _r, _s: []), \
                mock.patch.object(population, "one_run", lambda _rid, _r: running):
            got = gate.live_reds(world([red()]), None, NOW)
        self.assertEqual(got, [running])
        self.assertEqual(gate.judge(got, world([red()]), NOW).rc, 1)


TRIAL = {"branch": "ci-preflight/x", "attempt": 1}
UNIT_GREEN = [{"id": 1, "name": "unit", "conclusion": "success"}]


class TestTrialRed(unittest.TestCase):
    """tools/lib/ciwait/trialred.py：沒進 main 的試跑紅憑候選自己的試跑作證。"""

    setUp, git, commit, ask = (TestEvaluate.setUp, TestEvaluate.git, TestEvaluate.commit,
                               TestEvaluate.ask)

    def green_on(self, hub, tip):
        hub.tip_rows, hub.jobs = [run_row(9, tip)], {9: UNIT_GREEN}

    def test_candidate_run_releases_a_left_behind_red_without_any_claim(self):
        repeated = red(1, repeated=True, **TRIAL)
        queued = red(2, state=State.RERUN, issue=0, category="ratchet", **TRIAL)
        hub = Hub([repeated, queued])
        tip = self.commit("next version")
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, "候選還沒有試跑")
        self.assertTrue(any("憑候選作證不成立" in s for s in said), said)
        self.assertTrue(any("自己跑一次 root-infra-ci.yml 的試跑" in s for s in said), said)
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 0, said)
        for rid in (1, 2):
            self.assertTrue(any(f"run {rid}（" in s and "試跑 run 9" in s for s in said), said)
        self.assertEqual(self.ask(hub, "")[0], 1, "沒有候選提交＝照舊")
        hub.jobs = {9: [{**UNIT_GREEN[0], "conclusion": "failure"}]}
        self.assertEqual(self.ask(hub, tip)[0], 1, "候選上同一支 job 也紅")

    def test_only_reds_that_live_on_trial_branches_qualify(self):
        tip = self.commit("next version")
        cases = (
            ("main 分支的紅", [red(1)], {}),
            ("功能分支的紅", [red(1, branch="feature/x", attempt=1)], {}),
            ("紅提交已在 main", [red(1, **TRIAL)], {"compare": "ahead"}),
            ("紅提交就是 main 頂端", [red(1, **TRIAL)], {"compare": "identical"}),
            ("比不出來", [red(1, **TRIAL)], {"compare": ""}),
            ("看板記著在 main", [red(1, on_main=True, **TRIAL)], {}),
            ("PR 觸發", [red(1, event="pull_request", **TRIAL)], {}),
            ("還沒取證", [red(1, collected=False, **TRIAL)], {}),
            ("同群有 main 的紅", [red(1, **TRIAL), red(2)], {}),
        )
        for label, items, hub_says in cases:
            hub = Hub(items)
            self.green_on(hub, tip)
            vars(hub).update(hub_says)
            rc, said = self.ask(hub, tip)
            self.assertEqual(rc, 1, f"{label}：{said}")
            self.assertFalse([s for s in said if "逐支列名通過放行" in s and "run 1（" in s], label)

    def test_stale_evidence_waits_but_a_rerun_in_flight_does_not(self):
        tip = self.commit("next version")
        item_ = red(1, **TRIAL)
        again = replace(item_.run, attempt=2)
        hub = Hub([item_], live=[again])
        self.green_on(hub, tip)
        self.assertEqual(self.ask(hub, tip)[0], 1, "又跑完一次、看板還沒重新取證")
        hub.live = [replace(again, status="in_progress", conclusion="")]
        self.assertEqual(self.ask(hub, tip)[0], 0, "正在重跑舊版本不影響候選的證明")

    def test_releasing_a_trial_red_releases_nothing_else(self):
        other = red(2, issue=3, workflow="other-ci")
        hub = Hub([red(1, **TRIAL), other])
        tip = self.commit("next version")
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, said)
        self.assertIn("missing=2:", said[-1])
        self.assertNotIn("1:", said[-1].split("missing=")[1])

    def test_a_proof_that_still_owes_a_verdict_does_not_count(self):
        hub = Hub([red(1, **TRIAL)])
        tip = self.commit("next version")
        self.green_on(hub, tip)
        with mock.patch.object(candidate, "problem", return_value=("", ["欠判定"], "")):
            rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, said)
        self.assertTrue(any("只能先放行、上 main 後補判定" in s for s in said), said)

    BOOKS = "docs/06_quality/OpenItems_Event_Ledger.jsonl"

    def test_a_ledger_commit_on_top_rides_the_proof_of_the_commit_below(self):
        hub = Hub([red(1, **TRIAL)])
        proved = self.commit("next version")
        self.commit("ledger", self.BOOKS)
        top = self.commit("table", "docs/06_quality/PRD_E2E_Coverage_Table.md")
        self.green_on(hub, proved)
        rc, said = self.ask(hub, top)
        self.assertEqual(rc, 0, said)
        self.assertTrue(any(f"祖先 {proved[:12]}" in s and "試跑 run 9" in s for s in said), said)
        hub.jobs = {9: [{**UNIT_GREEN[0], "conclusion": "failure"}]}
        self.assertEqual(self.ask(hub, top)[0], 1, "那個提交的試跑是紅的")
        hub.jobs = {9: [{**UNIT_GREEN[0], "conclusion": None}]}
        self.assertEqual(self.ask(hub, top)[0], 1, "那個提交的試跑還沒跑完")

    def test_code_or_a_named_document_on_top_needs_its_own_run(self):
        for path, log in (("src/b.py", ""), ("docs/x.json", ""),
                          (self.BOOKS, f"E {self.BOOKS} 壞掉"),
                          ("docs/a.md", "FAILED docs/a.md")):
            with self.subTest(path=path, log=log):
                hub = Hub([red(1, log_tail=log, **TRIAL)])
                proved = self.commit("next version")
                self.green_on(hub, proved)
                self.assertEqual(self.ask(hub, self.commit("more", path))[0], 1)

    def test_a_run_outside_what_is_being_merged_never_counts(self):
        hub = Hub([red(1, **TRIAL)])
        self.git("checkout", "-q", "-b", "side")
        other = self.commit("someone else")
        self.git("checkout", "-q", "main")
        self.green_on(hub, other)
        self.assertEqual(self.ask(hub, self.commit("ledger", self.BOOKS))[0], 1)
        self.green_on(hub, self.base)
        self.assertEqual(self.ask(hub, self.git("rev-parse", "HEAD"))[0], 1,
                         "基準本身不在 base..tip 裡")

    def test_the_declared_path_uses_the_same_ancestor_rule(self):
        hub = Hub([red(1)])
        proved = self.commit("fix\n\nCI-Fix: #2")
        self.green_on(hub, proved)
        rc, said = self.ask(hub, self.commit("ledger", self.BOOKS))
        self.assertEqual(rc, 0, said)
        self.assertEqual(self.ask(hub, self.commit("code", "src/c.py"))[0], 1)

    def test_the_opening_names_what_will_expire_during_the_merge(self):
        soon_trial = red(1, first_h=1.0, **TRIAL)
        soon_main = red(2, issue=3, first_h=1.0, workflow="other-ci")
        later = red(3, issue=4, first_h=-1.0, workflow="third-ci")
        hub = Hub([soon_trial, soon_main, later])
        tip = self.commit("next version")
        rc, said = self.ask(hub, tip, need_green=False)
        self.assertEqual(rc, 0, "還沒過寬限的不擋，只是先講")
        self.assertIn("CI_FIX_WORKFLOWS=root-infra-ci.yml", said)
        text = "\n".join(said)
        self.assertIn("run 2（other-ci）會在合入期間過寬限", text)
        self.assertIn("CI-Fix: #3", text)
        self.assertNotIn("CI-Fix: #4", text, "一趟合入之內不會過寬限的不講")
        rc, said = self.ask(hub, self.commit("y\n\nCI-Fix: #3"), need_green=False)
        self.assertNotIn("會在合入期間過寬限", "\n".join(said), "已經帶了宣告")


    def test_a_candidate_that_ran_red_cannot_borrow_the_green_below(self):
        hub = Hub([red(1, **TRIAL)])
        proved = self.commit("next version")
        top = self.commit("ledger", self.BOOKS)
        hub.tip_rows = [run_row(9, proved), run_row(10, top)]
        hub.jobs = {9: UNIT_GREEN, 10: [{**UNIT_GREEN[0], "conclusion": "failure"}]}
        self.assertEqual(self.ask(hub, top)[0], 1)

    def test_a_closed_main_red_in_the_group_does_not_close_the_door(self):
        hub = Hub([red(1, **TRIAL), red(2, state=State.ARCHIVED)])
        tip = self.commit("next version")
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 0, said)

    def test_a_hand_started_trial_red_asks_the_preflight_to_dispatch(self):
        hub = Hub([red(1, event="workflow_dispatch", **TRIAL)])
        _rc, said = self.ask(hub, self.commit("next version"))
        self.assertIn("CI_FIX_WORKFLOWS=root-infra-ci.yml@dispatch", said)

    def renamed_job(self, hub, tip):
        hub.tip_rows = [run_row(9, tip)]
        hub.jobs = {9: [{**UNIT_GREEN[0], "name": "unit-tests"}]}

    def test_once_the_candidate_ran_the_way_out_is_the_one_that_works(self):
        hub = Hub([red(1, **TRIAL)])
        tip = self.commit("next version")
        self.renamed_job(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, said)
        text = "\n".join(said)
        self.assertIn("CI-Fix: #2 unit => ", text)
        self.assertNotIn("自己跑一次", text, "跑過了，再跑一次沒有用")

    def test_a_declared_rename_is_not_locked_out(self):
        hub = Hub([red(1, **TRIAL), red(2, issue=3, workflow="other-ci")])
        tip = self.commit("x\n\nCI-Fix: #2 unit => unit-tests")
        self.renamed_job(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 0, said)

    def test_a_trial_group_proven_by_the_candidate_carries_no_other_group(self):
        hub = Hub([red(1, **TRIAL), red(2, issue=3, workflow="other-ci")])
        tip = self.commit("x\n\nCI-Fix: #2")
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, said)
        self.assertIn("missing=2:", said[-1])

    def test_the_opening_of_a_merge_does_not_credit_a_trial_group_either(self):
        hub = Hub([red(1, **TRIAL), red(2, issue=3, workflow="other-ci")])
        rc, said = self.ask(hub, self.commit("x\n\nCI-Fix: #2"), need_green=False)
        self.assertEqual(rc, 1, said)
        self.assertIn("missing=2:", said[-1])

    def test_the_opening_lets_a_declared_rename_wait_for_the_run(self):
        hub = Hub([red(1, **TRIAL), red(2, issue=3, workflow="other-ci")])
        tip = self.commit("x\n\nCI-Fix: #2 unit => unit-tests")
        rc, said = self.ask(hub, tip, need_green=False)
        self.assertEqual(rc, 0, said)

    def test_a_trial_group_owing_a_verdict_releases_only_itself(self):
        owed = mock.patch.object(candidate, "problem", return_value=("", ["欠判定"], ""))
        other = red(2, issue=3, workflow="other-ci")
        for items, want in (([red(1, **TRIAL)], 0), ([red(1, **TRIAL), other], 1)):
            hub = Hub(items)
            tip = self.commit(f"x{want}\n\nCI-Fix: #2")
            self.green_on(hub, tip)
            with owed:
                rc, said = self.ask(hub, tip)
            self.assertEqual(rc, want, said)
            self.assertIn("欠判定", "\n".join(said))
        self.assertIn("missing=2:", said[-1])

    def test_a_group_with_a_main_red_still_counts_as_fixed_when_owing(self):
        """群裡混了進過 main 的紅：上 main 後有人會補判定，照一般宣告走（獨立 QA s47 存活突變）。"""
        both = [red(1, **TRIAL), red(2)]
        trials = trialred.Trials(left=(1,))
        self.assertEqual(trials.declared(both, ["欠判定"]), (trials, True))
        self.assertEqual(trials.declared(both[:1], ["欠判定"]),
                         (replace(trials, proven=(1,)), False))

    def test_a_red_without_a_test_name_is_not_fixed_by_documents(self):
        hub = Hub([red(1, **TRIAL)])
        tip = self.commit("words", "docs/a.md")
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 1, said)
        self.assertIn("只改了文件", "\n".join(said))
        tip = self.commit("code", "src/b.py")
        self.green_on(hub, tip)
        rc, said = self.ask(hub, tip)
        self.assertEqual(rc, 0, said)
        text = "\n".join(said)
        self.assertIn("沒有逐支列名可比", text)
        self.assertNotIn("逐支列名通過放行", text)

    def test_a_chronic_trial_group_still_shows_how_to_close_it(self):
        hub = Hub([replace(red(1, **TRIAL), reason=f"一再復發：{ONLY_ROOTED}")])
        _rc, said = self.ask(hub, self.commit("next version"))
        self.assertIn("--board-verdict 2 rooted", "\n".join(said))
        self.assertIn("不能只改文件或事件帳", "\n".join(said))


class TestVerdictDue(unittest.TestCase):
    """tools/lib/ciwait/candidate.py：判定現在下不下得了，跟 `rooted` 收判定同一個條件。"""

    @staticmethod
    def due(*items):
        return candidate.verdict_due(world(items), 2)

    def test_unlanded_reds_need_no_proof_of_their_own(self):
        landed = red(1, gap_kind="lost", gap_run=50)
        trial = red(2, **TRIAL)
        self.assertTrue(self.due(landed, trial), "試跑紅永遠不會有自己的綠")
        self.assertFalse(self.due(trial), "main 上沒有任何一支綠可指")
        self.assertFalse(self.due(red(1), trial), "main 那筆還沒有綠")
        self.assertFalse(self.due(red(1, gap_kind="home", gap_run=50)), "標籤那種另走一路")

    def test_a_closed_red_neither_needs_proof_nor_outranks_the_green(self):
        owed = red(1, gap_kind="lost", gap_run=50)
        for closed in (State.ARCHIVED, State.FIXED):
            self.assertTrue(self.due(owed, red(60, state=closed)), closed)

    def test_a_green_older_than_the_newest_red_cannot_carry_a_verdict(self):
        old = red(1, gap_kind="lost", gap_run=50)
        for newer in (red(60, **TRIAL), red(60)):
            self.assertFalse(self.due(old, newer), newer.run.branch)
        self.assertEqual(candidate.newest_red(world([old, red(60)]), 2), 60)
        self.assertFalse(self.due(red(50, gap_kind="lost", gap_run=50)), "要晚於那筆紅")

    def test_a_listing_older_than_a_newer_red_is_not_waiting_for_a_verdict(self):
        item_ = red(1, gap_kind="home", gap_run=50)
        with mock.patch.object(candidate.population, "one_run", return_value=item_.run), \
                mock.patch.object(candidate, "jobs_of", return_value=[]), \
                mock.patch.object(candidate, "_listed_on", return_value=(50, 51)):
            self.assertEqual(candidate._already_listed(item_, {}, None, 40), (50, 51))
            self.assertEqual(candidate._already_listed(item_, {}, None, 50), ())
            self.assertEqual(candidate._already_listed(item_, {}, None, 60), ())
        with mock.patch.object(candidate.population, "one_run", return_value=item_.run), \
                mock.patch.object(candidate, "jobs_of", return_value=[]), \
                mock.patch.object(candidate, "_listed_on", return_value=(45, 51)):
            self.assertEqual(candidate._already_listed(item_, {}, None, 47), (),
                             "平台列名的那支也要晚於群內最新的紅")


if __name__ == "__main__":
    unittest.main()
