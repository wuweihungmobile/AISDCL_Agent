"""CI 非綠看板逐筆判定的行為鎖（REQ-AP-CI-42～44；AC-CI-42a／43a／44b；MU-CI-64、68）。

意圖：每一筆非綠都恰有一個狀態、一個負責者、一個期限；後代提交綠不能讓從沒重跑過的紅消失；等不到
機器的紅不能停在「處理中」沒人知道。
"""
from __future__ import annotations

import itertools
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.ciwait.decide import MAX_RERUNS, decide, overdue, rerunnable  # noqa: E402
from lib.ciwait.model import (  # noqa: E402
    CANCEL_STUCK,
    HELD_EXPIRED,
    NONGREEN,
    TERMINAL,
    Evidence,
    FixProof,
    Policy,
    RunFact,
    State,
)

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=UTC)
P = Policy()
FIX = FixProof("f" * 40, 99, ("unit",))
YOUNG, OLD = timedelta(days=2), timedelta(days=40)


def fact(conclusion="failure", attempt=1, age=YOUNG, *, status="completed",
         workflow="root-infra-ci", idle=timedelta(hours=1)):
    return RunFact(7, attempt, workflow, "p.yml", "push", "main", "a" * 40, status,
                   conclusion if status == "completed" else "", NOW - age, NOW - idle)


def ev(category="regression", **kw):
    return Evidence(collected=True, category=category, **kw)


def judge(run, evidence=Evidence(), prior=None, now=NOW):
    return decide(run, evidence, P, prior, now)


class DeadQueueTest(unittest.TestCase):
    """GitHub 收下重跑卻沒真的排進去：那支 run 永遠停在 queued（51396249438，卡了兩天）。"""

    def test_only_a_run_queued_past_the_limit_is_cancelled(self):
        for status, idle, action in (("queued", timedelta(hours=5, minutes=59), ""),
                                     ("queued", timedelta(hours=6, minutes=1), CANCEL_STUCK),
                                     ("in_progress", timedelta(days=3), ""),
                                     ("waiting", timedelta(days=3), "")):
            with self.subTest(status, idle=idle):
                got = judge(fact(status=status, attempt=3, idle=idle))
                self.assertEqual((got.state, got.action), (State.RERUN, action))

    def test_a_queue_that_cannot_be_cancelled_is_handed_over(self):
        run = fact(status="queued", attempt=3, idle=timedelta(hours=9))
        refused = {"last_error": "HTTP 403", "issue": 5, "category": "cloud-capacity"}
        self.assertEqual(judge(run, ev(rerun_errors=2, **refused)).action, CANCEL_STUCK)
        got = judge(run, ev(rerun_errors=3, **refused))
        self.assertIs(got.state, State.FIXING)
        self.assertIn("HTTP 403", got.reason)

    def test_a_red_whose_reruns_never_ran_is_retried_then_repaired(self):
        """重跑都沒跑成：先再試（可能只是偶發），試到上限還是沒有結果就當真缺陷派修，不無限重試。"""
        red = ev("unknown", failed_tests=("t",), judged=1)
        for attempt, state in ((2, State.RERUN), (MAX_RERUNS + 2, State.FIXING)):
            self.assertEqual(judge(fact("cancelled", attempt), red).state, state, attempt)
        self.assertEqual(judge(fact("cancelled", 2), replace(red, fix=FIX)).state, State.FIXED)

    def test_a_dead_queue_is_judged_by_its_last_real_run(self):
        """上一次真跑的證據還在：修好了、已根治的照樣結案，真失敗照樣派修，不陪 GitHub 等；同時每趟
        都試著把它取消掉（要先開缺陷群的，開完再取消）。"""
        rooted = {"verdict": "rooted", "covered": True, "issue": 5}
        for attempt, extra, state, action in (
                (1, {"fix": FIX}, State.FIXED, CANCEL_STUCK),
                (3, {"fix": FIX}, State.FIXED, CANCEL_STUCK),
                (1, rooted, State.ARCHIVED, CANCEL_STUCK),
                (3, {"issue": 5}, State.FIXING, CANCEL_STUCK),
                (3, {}, State.FIXING, "open_group"),
                (3, {"category": "cloud-capacity", "issue": 5}, State.RERUN, CANCEL_STUCK)):
            with self.subTest(attempt, **extra):
                run = fact(status="queued", attempt=attempt, idle=timedelta(hours=9))
                got = judge(run, ev(**extra))
                self.assertEqual((got.state, got.action, got.run), (state, action, run))


class HeldByGitHubTest(unittest.TestCase):
    """GitHub 扣著排不進去的試跑紅：滿重跑期限就封存並寫原因，不掛成沒人負責（群 #15 兩筆）。"""

    def test_an_expired_held_preflight_run_is_archived_with_the_reason(self):
        held = ev("cloud-capacity", last_error="Cannot cancel a run that has not yet queued.")
        for branch, age, archived in (("ci-preflight/abc", timedelta(days=31), True),
                                      ("ci-preflight/abc", timedelta(days=29), False),
                                      ("main", timedelta(days=31), False)):
            with self.subTest(branch=branch, age=age):
                run = replace(fact(attempt=3, age=age, status="queued"), branch=branch)
                got = judge(run, held)
                self.assertEqual(got.state is State.ARCHIVED, archived, got.reason)
                self.assertEqual(got.reason == HELD_EXPIRED, archived, got.reason)
        done = replace(run, branch="ci-preflight/abc", status="completed", conclusion="failure")
        prior = replace(got, state=State.ARCHIVED, reason=HELD_EXPIRED, run=done)
        self.assertIsNot(judge(done, held, prior).state, State.ARCHIVED, "跑完了就重新判")


class TransitionTableTest(unittest.TestCase):
    def check(self, item, state, owner, action):
        self.assertEqual((item.state, item.owner, item.action), (state, owner, action), item)

    def test_row_0_a_terminal_state_holds_until_the_attempt_changes(self):
        done = judge(fact(attempt=2), ev(fix=FIX))
        self.assertIs(done.state, State.FIXED)
        self.assertIs(judge(fact(attempt=2), Evidence(), done).state, State.FIXED)
        self.assertIsNot(judge(fact(attempt=3), Evidence(), done).state, State.FIXED)
        self.assertIs(judge(fact(attempt=3, status="queued"), Evidence(), done).state, State.RERUN)

    def test_row_1_a_rerun_in_flight_waits(self):
        self.check(judge(fact(status="in_progress", attempt=2)), State.RERUN, "guard", "")

    def test_row_2_never_rerun_means_rerun_even_with_a_green_descendant(self):
        """舊機制的病根：後代綠就結案，145 筆紅裡 126 筆從沒重跑過。"""
        for evidence in (Evidence(), ev(), ev(fix=FIX), ev(fix=FIX, verdict="rooted")):
            self.check(judge(fact(), evidence), State.RERUN, "guard", "rerun_failed")
        for whole in ("cancelled", "startup_failure", "stale"):
            self.check(judge(fact(whole)), State.RERUN, "guard", "rerun_all")

    def test_row_3_transient_backs_off_then_reruns_without_an_attempt_limit(self):
        early = judge(fact(attempt=2, idle=timedelta(minutes=5)), ev("cloud-capacity"))
        self.check(early, State.RERUN, "guard", "")
        self.assertEqual(early.due, NOW + timedelta(minutes=10))
        for attempt in (2, 6, 49):
            run = fact("cancelled", attempt, idle=timedelta(hours=13))
            self.check(judge(run, ev("cloud-capacity")), State.RERUN, "guard", "rerun_all")

    def test_row_3_macos_without_machines_is_rerouted_once_per_attempt(self):
        run = replace(fact(attempt=3, workflow="macos-compat-ci", idle=timedelta(hours=2)),
                      event="workflow_dispatch")  # 推送紅不改派：另派的代替不了它
        starved = ev("cloud-capacity", capacity_streak=2, branch_tip=True)
        first = judge(run, starved)
        self.check(first, State.RERUN, "guard", "reroute")
        self.check(judge(run, starved, first), State.RERUN, "guard", "rerun_failed")
        self.check(judge(replace(run, attempt=4), starved, first), State.RERUN, "guard", "reroute")
        for other in (replace(starved, branch_tip=False), replace(starved, capacity_streak=1),
                      replace(starved, category="external")):
            self.assertEqual(judge(run, other).action, "rerun_failed")

    def test_row_4_red_again_is_fixed_only_with_proof_else_someone_fixes_it(self):
        self.check(judge(fact(attempt=2), ev(fix=FIX)), State.FIXED, "", "")
        self.check(judge(fact(attempt=2), ev()), State.FIXING, "master", "open_group")
        self.check(judge(fact(attempt=2), ev(issue=31)), State.FIXING, "issue#31", "")

    def test_rows_5_to_9_when_github_refuses_reruns(self):
        self.check(judge(fact(age=OLD), ev(verdict="rooted", covered=True)), State.ARCHIVED, "", "")
        self.check(judge(fact("skipped"), ev(fix=FIX)), State.FIXED, "", "")
        for verdict in ("bypassed", "open"):
            self.check(judge(fact(age=OLD), ev(verdict=verdict, issue=5)),
                       State.FIXING, "issue#5", "")
        self.check(judge(fact(attempt=2, age=OLD), ev(fix=FIX)), State.FIXED, "", "")
        self.check(judge(fact(attempt=9, age=OLD), ev("cloud-capacity")),
                   State.BLOCKED, "helmsman", "")
        self.check(judge(fact("action_required")), State.BLOCKED, "helmsman", "")
        self.check(judge(fact(age=OLD)), State.TRIAGE, "master", "")
        self.check(judge(fact(age=OLD), ev()), State.TRIAGE, "master", "open_group")

    def test_an_old_red_with_only_a_green_descendant_is_not_closed(self):
        """從沒重跑、也沒人判定根治：後代綠不足以結案。"""
        self.assertIs(judge(fact(age=OLD), ev(fix=FIX)).state, State.TRIAGE)


class RerunnableTest(unittest.TestCase):
    def test_github_hard_limits(self):
        day = timedelta(days=1)
        self.assertTrue(rerunnable(fact(age=30 * day - timedelta(minutes=1)), P, NOW))
        self.assertFalse(rerunnable(fact(age=30 * day), P, NOW))
        self.assertTrue(rerunnable(fact(attempt=49), P, NOW))
        self.assertFalse(rerunnable(fact(attempt=50), P, NOW))
        for never in ("skipped", "action_required"):
            self.assertFalse(rerunnable(fact(never), P, NOW))


class EveryRedIsAccountedForTest(unittest.TestCase):
    def test_any_combination_has_one_state_an_owner_and_a_deadline(self):
        cats = ("unknown", "regression", "cloud-capacity", "external", "superseded", "cancelled",
                "time-gate")
        n = 0
        for con, att, age, cat, got, fix, verdict, issue in itertools.product(
                NONGREEN, (1, 2, 50), (YOUNG, OLD), cats, (True, False), (None, FIX),
                ("", "rooted", "bypassed", "open"), (0, 8)):
            evidence = Evidence(collected=got, category=cat, fix=fix, verdict=verdict, issue=issue)
            item = judge(fact(con, att, age), evidence)
            n += 1
            self.assertIsInstance(item.state, State)
            self.assertTrue(item.reason)
            if item.state in TERMINAL:
                self.assertEqual((item.owner, item.action, item.due), ("", "", None))
                self.assertTrue(fix or verdict == "rooted", item)
            else:
                self.assertTrue(item.owner and item.due, item)
        self.assertGreater(n, 5000)


class OverdueTest(unittest.TestCase):
    def test_triage_two_hours_and_everything_three_days(self):
        triage = judge(fact(age=OLD))
        self.assertFalse(overdue(triage, NOW + timedelta(hours=2)))
        self.assertTrue(overdue(triage, NOW + timedelta(hours=2, seconds=1)))
        fixing = judge(fact(attempt=2), ev())
        self.assertFalse(overdue(fixing, NOW + timedelta(hours=72)))
        self.assertTrue(overdue(fixing, NOW + timedelta(hours=72, seconds=1)))

    def test_machines_that_never_come_become_overdue_not_silent(self):
        """容量恆取消推進 7 天：一直列名、一直有負責者，72 小時後標逾期。"""
        item, now, attempt = None, NOW, 2
        while now < NOW + timedelta(days=7):
            run = replace(fact("cancelled", attempt), updated_at=now - timedelta(hours=1))
            item = judge(run, ev("cloud-capacity"), item, now)
            self.assertEqual((item.state, item.owner), (State.RERUN, "guard"))
            self.assertEqual(overdue(item, now), now > NOW + timedelta(hours=72))
            attempt += bool(item.action)
            now += timedelta(hours=6)
        self.assertEqual(item.first_seen, NOW)

    def test_a_backoff_that_is_due_is_not_overdue_but_a_missed_first_rerun_is(self):
        self.assertFalse(overdue(judge(fact(attempt=2), ev("external")), NOW))
        late = judge(fact(age=timedelta(days=26)))
        self.assertTrue(overdue(late, NOW))
        self.assertFalse(overdue(judge(fact(age=timedelta(days=24))), NOW))

    def test_terminal_states_are_never_overdue(self):
        done = judge(fact(age=OLD), ev(verdict="rooted", covered=True))
        self.assertFalse(overdue(done, NOW + timedelta(days=99)))


class QaEveryRedHasAWayOutTest(unittest.TestCase):
    def test_timeout_is_fixing_after_one_rerun_and_when_github_refuses(self):
        for attempt, age in ((2, YOUNG), (49, YOUNG), (50, YOUNG), (2, OLD)):
            item = judge(fact("cancelled", attempt, age), ev("timeout"))
            self.assertEqual((item.state, item.reason), (State.FIXING, "timeout"), (attempt, age))

    def test_transient_causes_stop_after_three_reruns_but_capacity_does_not(self):
        late = timedelta(hours=13)
        for category in ("cancelled", "external", "superseded"):
            still = judge(fact("cancelled", 4, idle=late), ev(category))
            self.assertIs(still.state, State.RERUN, category)
            gave_up = judge(fact("cancelled", 5, idle=late), ev(category))
            self.assertEqual((gave_up.state, gave_up.action), (State.FIXING, "open_group"))
        self.assertIs(judge(fact("cancelled", 30, idle=late), ev("cloud-capacity")).state,
                      State.RERUN)

    def test_never_landed_is_archived_and_never_called_fixed(self):
        item = judge(fact(attempt=2), ev(never_landed=True, issue=3))
        self.assertEqual((item.state, item.reason), (State.ARCHIVED, "never_landed"))
        self.assertIsNot(judge(fact(attempt=2), ev(never_landed=True)).state, State.ARCHIVED)

    def test_old_grouped_red_without_a_verdict_says_so(self):
        item = judge(fact(age=OLD), ev(issue=3))
        self.assertEqual((item.state, item.reason), (State.TRIAGE, "needs_verdict"))

    def test_proof_wording_does_not_claim_who_fixed_it(self):
        self.assertIn("起轉綠", judge(fact(attempt=2), ev(fix=FIX)).reason)

    def test_guard_gives_the_preflight_waiter_half_an_hour_first(self):
        run = replace(fact(idle=timedelta(minutes=10)), branch="ci-preflight/abc")
        early = judge(run)
        self.assertEqual((early.action, early.due), ("", run.updated_at + timedelta(minutes=30)))
        self.assertEqual(judge(replace(run, updated_at=NOW - timedelta(minutes=31))).action,
                         "rerun_failed")


class NeverStartedDecisionTest(unittest.TestCase):
    PROOF = FixProof("f" * 40, 99, ("unit",), "no-code")

    def test_beyond_rerunning_a_later_green_closes_it_without_any_rerun(self):
        done = judge(fact(age=OLD), ev("never-started", fix=self.PROOF))
        self.assertEqual((done.state, done.reason),
                         (State.FIXED, "從沒開始跑（帳號付款失敗），自 run 99 起正常"))
        waiting = judge(fact(age=OLD), ev("never-started"))
        self.assertIs(waiting.state, State.TRIAGE)
        self.assertEqual(waiting.reason, "待歸群判定")

    def test_a_human_verdict_still_outranks_the_green(self):
        for verdict in ("open", "bypassed"):
            got = judge(fact(age=OLD), ev("never-started", fix=self.PROOF, verdict=verdict))
            self.assertIs(got.state, State.FIXING, verdict)

    def test_still_rerunnable_reruns_like_an_outside_cause_and_never_dispatches_a_fixer(self):
        first = judge(fact(), ev("never-started", fix=self.PROOF))
        self.assertEqual((first.state, first.action), (State.RERUN, "rerun_failed"))
        stuck = judge(fact(attempt=6), ev("never-started"))
        self.assertIs(stuck.state, State.RERUN)
        self.assertIs(judge(fact(attempt=6), ev("never-started", fix=self.PROOF)).state,
                      State.FIXED)


class NoCodeToFixTest(unittest.TestCase):
    """`tools/lib/ciwait/decide.py`：被新推送取代、被取消、沒領到機器，都沒有程式可修。過了可重跑
    期，之後同 job 也綠過，就沒有東西可給人判了（2026-12-26 看板有 70 筆這種卡在待判定）。"""
    KINDS = ("superseded", "cancelled", "cloud-capacity")

    def test_beyond_rerunning_a_later_green_of_the_same_job_closes_it(self):
        for category in self.KINDS:
            for run, more in ((fact("cancelled", age=OLD), {}),
                              (fact("cancelled"), {"legacy_guard": True})):
                with self.subTest(category, **more):
                    done = judge(run, ev(category, fix=FIX, issue=3, **more))
                    self.assertIs(done.state, State.FIXED)
                    self.assertIn("沒有程式可修", done.reason)
                    self.assertIsNot(judge(run, ev(category, issue=3, **more)).state, State.FIXED)
                    for verdict in ("open", "bypassed"):
                        said = ev(category, fix=FIX, issue=3, verdict=verdict, **more)
                        self.assertIs(judge(run, said).state, State.FIXING)

    def test_while_github_allows_it_is_rerun_first(self):
        for category in self.KINDS:
            self.assertIs(judge(fact("cancelled"), ev(category, fix=FIX)).state, State.RERUN)

    def test_other_causes_still_need_someone(self):
        for category in ("unknown", "regression", "external", "ratchet"):
            got = judge(fact(age=OLD), ev(category, fix=FIX, issue=3))
            self.assertIn(got.state, (State.TRIAGE, State.BLOCKED), category)


class RepeatedCauseTest(unittest.TestCase):
    def test_only_causes_without_code_stop_counting_as_a_repeat(self):
        """沒機器的幾支廢棄提交不是缺陷；外部服務錯誤在好幾支提交上都中，仍要有人看。"""
        for category, want in (("external", State.FIXING), ("cloud-capacity", State.ARCHIVED)):
            got = judge(replace(fact(), branch="ci-preflight/1"),
                        ev(category, repeated=True, issue=9))
            self.assertIs(got.state, want, category)


if __name__ == "__main__":
    unittest.main()
