"""第二次獨立 QA 退件的鎖（`lib/ciwait`）：每條一支 QA 情境、一支換過情境。GitHub 一律用記憶體替身。

受測：`tools/lib/ciwait/groups.py`、`tick.py`、`decide.py`、`evidence.py`、`quota.py`、`population.py`。
"""
from __future__ import annotations

import base64
import json
import os
import sys
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_decide import ev, fact, judge  # noqa: E402
from test_ciwait_tick import NOW, B, Hub, go, items, row  # noqa: E402

from lib.ciwait import (  # noqa: E402
    actuate,
    evidence,
    groups,
    listing,
    population,
    repair,
    settle,
    tick,
    verdicts,
)
from lib.ciwait.model import ONLY_ROOTED, State  # noqa: E402

OLD_H = 24 * 40          # 超過重跑窗


def at(hours: float):
    return NOW + timedelta(hours=hours)


class World(Hub):
    """Hub 加上：線性提交史（compare 依序號）、Issue 編輯／標籤／檢視、main 綠清單、額度。"""

    def __init__(self, *rows):
        super().__init__(*rows)
        self.line = [f"{n}" * 40 for n in "abcde"]   # 舊到新；main＝最後一個
        self.unreadable: set[str] = set()            # 路徑含此字串 ⇒ HTTP 502
        self.reject_rerun = ""
        self.reject_issue = ""                       # "create"｜"close"｜"reopen"
        self.changed: list[str] = []                 # 任兩點之間動到的檔（抽不到測試名的紅看它）
        self.touched: tuple = ("src/fix.py",)        # 每個提交動到的檔；空＝空提交
        self.old_guard: set[str] = set()             # 這些提交上的守護 workflow 是舊版

    def __call__(self, argv):
        if argv[1:3] == ["issue", "edit"] and ("--add-label" in argv or "--remove-label" in argv):
            self.calls.append(argv)
            found = next(i for i in self.issues if str(i["number"]) == argv[3])
            gone = argv[argv.index("--remove-label") + 1].split(",") \
                if "--remove-label" in argv else []
            add = [argv[argv.index("--add-label") + 1]] if "--add-label" in argv else []
            found["labels"] = [x for x in found["labels"] if x not in gone] + add
            return 0, "", ""
        if argv[1:2] == ["issue"] and argv[2] == self.reject_issue \
                and ("ci-defect" in argv or argv[2] != "create"):
            self.calls.append(argv)
            return 1, "", "gh: Forbidden (HTTP 403)"
        if self.reject_rerun and (argv[1:3] == ["run", "rerun"] or argv[-1].endswith("/rerun")):
            self.calls.append(argv)
            return 1, "", self.reject_rerun
        return super().__call__(argv)

    def _rest(self, argv):
        path = next(a for a in argv if a.startswith(("repos/", "rate_limit")))
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        if any(token in path for token in self.unreadable):
            return 1, "", "gh: Server Error (HTTP 502)"
        if "/compare/" in path:
            base, head = path.split("/compare/")[1].split("?")[0].split("...")
            rank = {s: n for n, s in enumerate(self.line)} | {"main": len(self.line) - 1}
            gap = rank[head] - rank[base] if base in rank and head in rank else 1
            return ok({"status": "ahead" if gap > 0 else "behind" if gap else "identical",
                       "commits": [], "files": [{"filename": f} for f in self.changed]})
        if "/commits/" in path:
            sha = path.rsplit("/", 1)[1]
            return ok({"sha": next(s for s in self.line if s.startswith(sha)),
                       "files": [{"filename": f} for f in self.touched]})
        if "/contents/" in path:
            sha = path.rsplit("ref=", 1)[1]
            text = "run: --cloud-guard" if sha in self.old_guard else "run: --board-tick"
            return ok({"content": base64.b64encode(text.encode()).decode()})
        if "/actions/workflows/" in path and "status=success" in path:
            rows = [r for r in self.rows
                    if r["conclusion"] == "success" and r["head_branch"] == "main"]
            return ok({"total_count": len(rows), "workflow_runs": rows})
        return super()._rest(argv)

    def defects(self):
        return [i for i in self.issues if i["title"] != B.TITLE]

    def rooted(self, fix: str, when) -> None:
        """走正式出口下 rooted（記下修復提交與判定時刻）。"""
        issue = self.defects()[0]["number"]
        members = B.defect_groups(B.load(self).items).get(str(issue), [])
        rc, line = actuate.set_verdict(issue, "rooted", f"{fix} step=step", members=members,
                                       run=self, now=when)
        assert rc == 0, line


def green(rid=50, sha="c" * 40, age_h=1.0, **kw):
    return row(rid, "success", sha=sha, age_h=age_h, **kw)


class TestRootedOnlyCoversOldReds(unittest.TestCase):
    """N1：`rooted` 只封存判定前建立、且不含修復提交的紅。"""

    def setup_archived(self, when=1):
        hub = World(row(1, sha="a" * 40, age_h=OLD_H), green())
        hub.line = ["a" * 40, "c" * 40, "d" * 40]
        go(hub)
        hub.rooted("c" * 40, at(when))
        go(hub, now=at(when + 0.25))
        go(hub, now=at(when + 0.5))
        self.assertEqual(items(hub)[1].state, State.ARCHIVED)
        return hub

    def test_a_new_red_after_the_verdict_revokes_it_and_reopens(self):
        hub = self.setup_archived()
        self.assertEqual(hub.defects()[0]["state"], "CLOSED")
        hub.rows.insert(0, row(3, sha="d" * 40, age_h=-3, attempt=2))
        go(hub, now=at(4))
        go(hub, now=at(5))
        got = items(hub)[3]
        self.assertEqual((got.state, got.backlog), (State.FIXING, False), got.reason)
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        self.assertNotIn("verdict:rooted", hub.defects()[0]["labels"])
        self.assertEqual(items(hub)[1].state, State.ARCHIVED, "舊的已封存項不倒退")
        go(hub, now=at(24 * 40))
        self.assertEqual(items(hub)[3].state, State.FIXING, "滿 30 天也不得封存")

    def test_a_later_red_without_the_fix_is_still_a_recurrence(self):
        """換情境：判定之後才冒出來的紅，跑的是**修復前**的舊提交（舊分支）。"""
        hub = self.setup_archived()
        hub.line = ["a" * 40, "b" * 40, "c" * 40, "d" * 40]
        hub.rows.insert(0, row(4, sha="b" * 40, age_h=-3, attempt=2, branch="old-line"))
        go(hub, now=at(4))
        self.assertEqual(items(hub)[4].state, State.FIXING, items(hub)[4].reason)
        self.assertNotIn("verdict:rooted", hub.defects()[0]["labels"])

    def test_a_red_that_predates_the_verdict_but_contains_the_fix_is_a_recurrence(self):
        """換情境：紅在判定**之前**就建立、下判定時看板還沒看到，而且它已經含修復提交。"""
        hub = World(row(1, sha="a" * 40, age_h=OLD_H), green())
        hub.line = ["a" * 40, "c" * 40, "d" * 40]
        go(hub)
        hub.rows.insert(0, row(3, "failure", sha="d" * 40, age_h=-0.5, attempt=2))
        hub.rooted("c" * 40, at(1))
        go(hub, now=at(1.5))
        go(hub, now=at(24 * 31))
        got = items(hub)[3]
        self.assertEqual(got.state, State.FIXING, got.reason)
        self.assertNotIn("verdict:rooted", hub.defects()[0]["labels"])
        self.assertEqual(hub.defects()[0]["state"], "OPEN")

    def test_a_label_without_a_recorded_verdict_archives_nothing(self):
        hub = World(row(1, "skipped", sha="a" * 40, age_h=OLD_H))
        go(hub)
        hub.defects()[0]["labels"].append("verdict:rooted")
        go(hub, now=at(1))
        go(hub, now=at(24 * 31))
        got = items(hub)[1]
        self.assertEqual((got.state, got.reason), (State.TRIAGE, "needs_verdict"))

    def test_an_unreadable_compare_keeps_the_item_waiting(self):
        hub = World(row(1, sha="a" * 40, age_h=OLD_H), green())
        hub.line = ["a" * 40, "c" * 40]
        go(hub)
        hub.rooted("c" * 40, at(1))
        hub.unreadable = {"/compare/" + "c" * 40}
        go(hub, now=at(2))
        self.assertNotEqual(items(hub)[1].state, State.ARCHIVED)

    def test_a_flaky_group_that_flakes_again_after_rooted_is_visible_again(self):
        hub = World(row(1, "success", age_h=1))
        go(hub)
        sig = [{"key": "w|job|t", "run": n, "at": at(-1).isoformat()} for n in (7, 8)]
        rows = lambda: B.load(hub).verdicts  # noqa: E731
        actuate.sync_signals(sig, run=hub, dry_run=False, now=NOW)
        number = hub.defects()[0]["number"]
        rc, line = actuate.set_verdict(number, "rooted", "c" * 40, members=[], run=hub,
                                       now=at(1))
        self.assertEqual(rc, 0, line)
        actuate.sync_signals(sig, run=hub, dry_run=False, now=at(2), rows=rows())
        self.assertFalse(sig[-1]["open"], "判過根治、沒有再犯")
        sig.append({"key": "w|job|t", "run": 9, "at": at(5).isoformat()})
        kept = rows()
        actuate.sync_signals(sig, run=hub, dry_run=False, now=at(6), rows=kept)
        self.assertEqual(kept, [], "看板上的判定一起撤掉")
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        self.assertNotIn("verdict:rooted", hub.defects()[0]["labels"])
        self.assertTrue(sig[-1]["open"])


class TestEvidenceBelongsToItsAttempt(unittest.TestCase):
    """N2：舊 attempt 的證據不得貼到新 attempt。"""

    def rerun_red(self, broken: str, attempt: int = 2):
        hub = World(row(1, age_h=5, sha="a" * 40))
        hub.log = "FAILED tools/t.py::test_flaky - x\n##[error]b\n"
        go(hub)
        self.assertEqual(items(hub)[1].evidence.failed_tests, ("tools/t.py::test_flaky",))
        before = len(hub.defects())
        hub.rows = [row(1, age_h=5, attempt=attempt, sha="a" * 40)]
        hub.log = "FAILED tools/t.py::test_REAL_DEFECT - x\n##[error]b\n"
        hub.unreadable = {broken}
        go(hub, now=at(1))
        got = items(hub)[1]
        self.assertIn("證據待更新", got.reason)
        self.assertEqual((got.evidence.collected, got.evidence.group, got.action), (False, "", ""))
        self.assertEqual(len(hub.defects()), before, "不得拿舊證據開群")
        hub.unreadable = set()
        go(hub, now=at(2))
        got = items(hub)[1]
        self.assertEqual(got.evidence.failed_tests, ("tools/t.py::test_REAL_DEFECT",))
        self.assertEqual(got.state, State.FIXING)

    def test_a_502_on_the_new_attempt_is_retried_until_it_reads(self):
        self.rerun_red("/attempts/2/")

    def test_a_log_500_two_attempts_later_is_not_the_old_log(self):
        """換情境：兩趟之間跳了兩個 attempt，job 清單讀得到、log 讀不到。"""
        self.rerun_red("/logs", attempt=3)

    def test_running_out_of_budget_on_the_new_attempt_is_not_the_old_evidence(self):
        hub = World(row(1, age_h=5))
        go(hub)
        hub.rows = [row(1, age_h=5, attempt=2)]
        go(hub, now=at(1), budget=0)
        got = items(hub)[1]
        self.assertFalse(got.evidence.collected, got.reason)
        self.assertIn("證據待更新", got.reason)


class TestRejectedRerunHasAnEnd(unittest.TestCase):
    """P2-1：重跑被拒 3 次 ⇒ 歸群、FIXING。"""

    def run_ticks(self, hub, n=5):
        for k in range(n):
            go(hub, now=at(24 * k))
        return items(hub)[1]

    def test_a_startup_failure_github_refuses_goes_to_repair(self):
        hub = World(row(1, "startup_failure", age_h=1))
        hub.reject_rerun = "This workflow run cannot be retried"
        got = self.run_ticks(hub)
        self.assertEqual(got.state, State.FIXING, got.reason)
        self.assertIn("重跑被拒 3 次", got.reason)
        self.assertEqual(len(hub.defects()), 1)

    def test_a_refused_retry_of_a_cancelled_second_attempt_also_ends(self):
        """換情境：暫時性成因（取消）第二個 attempt，退避重試一直被拒。"""
        hub = World(row(1, "cancelled", age_h=30, attempt=2))
        hub.reject_rerun = "gh: Forbidden (HTTP 403)"
        self.assertEqual(self.run_ticks(hub).state, State.FIXING)

    def test_two_refusals_are_not_the_end(self):
        hub = World(row(1, "startup_failure", age_h=1))
        hub.reject_rerun = "nope"
        self.assertEqual(self.run_ticks(hub, 2).state, State.RERUN)


class TestIssueWritesAreNotSilent(unittest.TestCase):
    """P2-2：開／重開／關 Issue 失敗 ⇒ 記進看板、rc 3、下一趟補做。"""

    def test_a_refused_create_reddens_the_tick_and_is_retried(self):
        hub = World(row(1, attempt=2, age_h=4))
        hub.reject_issue = "create"
        rc, lines = go(hub)
        self.assertEqual(rc, 3, lines)
        self.assertIn("開缺陷群失敗", " ".join(B.load(hub).notes))
        card = next(i for i in hub.issues if i["title"] == B.TITLE)
        self.assertIn("開缺陷群失敗", card["body"])
        hub.reject_issue = ""
        rc, lines = go(hub, now=at(1))
        self.assertEqual((rc, len(hub.defects()), B.load(hub).notes), (0, 1, []), lines)

    def test_a_refused_close_is_reported_and_done_next_time(self):
        """換情境：關閉被拒。"""
        hub = World(row(1, age_h=5, attempt=2))
        go(hub)
        hub.rows.insert(0, green(sha="c" * 40, age_h=1))
        hub.changed = [hub.rows[1]["path"]]
        hub.reject_issue = "close"
        rc, lines = go(hub, now=at(1))
        self.assertEqual(rc, 3, lines)
        self.assertIn("關閉", " ".join(B.load(hub).notes))
        hub.reject_issue = ""
        rc, _lines = go(hub, now=at(2))
        self.assertEqual((rc, hub.defects()[0]["state"]), (0, "CLOSED"))


class TestImplausibleListIsUnknown(unittest.TestCase):
    """P2-3：清單沒有本次 run、或總數大減 ⇒ unknown，不更新看板。"""

    def guard_env(self, rid):
        return mock.patch.dict(os.environ, {"GITHUB_WORKFLOW": "ci-red-guard",
                                            "GITHUB_RUN_ID": str(rid)})

    def check_untouched(self, hub, rc, lines, head):
        self.assertEqual(rc, 3, lines)
        self.assertTrue(lines[-1].startswith("CI_BOARD=unknown "), lines[-1])
        self.assertEqual(hub.head, head, "不得更新看板")

    def test_an_empty_list_with_empty_counts_is_unknown(self):
        hub = World(row(1, age_h=900), row(2, age_h=100), row(3, "success", age_h=1))
        go(hub)
        saved, head = hub.rows, hub.head
        hub.rows = []
        rc, lines = go(hub, now=at(1))
        self.check_untouched(hub, rc, lines, head)
        hub.rows = saved
        go(hub, now=at(2))
        self.assertTrue(all(i.backlog for i in items(hub).values()), "恢復後歷史仍是歷史")
        self.assertEqual(B.load(hub).resolved, [])

    def test_a_list_without_this_run_is_unknown_even_on_first_import(self):
        """換情境：首次匯入、總數沒得比，但清單裡沒有正在跑的自己。"""
        hub = World(row(1, age_h=900))
        with self.guard_env(777):
            rc, lines = go(hub)
        self.assertEqual((rc, hub.head, hub.issues), (3, None, []), lines)

    def mixed(self, total=100, first_red=91):
        """`total` 支，`first_red` 起是紅；清單與計數端點可藏掉某些 id，單支查詢照樣查得到。"""
        class Truncated(World):
            hidden: set = set()

            def _rest(self, argv):
                path = next(a for a in argv if a.startswith(("repos/", "rate_limit")))
                if "/actions/runs/" in path and path.rsplit("/", 1)[1].isdigit():
                    rid = int(path.rsplit("/", 1)[1])
                    found = next((r for r in self.rows if r["id"] == rid), None)
                    return (0, json.dumps(found), "") if found else (
                        1, "", "gh: Not Found (HTTP 404)")
                rows, self.rows = self.rows, [r for r in self.rows if r["id"] not in self.hidden]
                try:
                    return super()._rest(argv)
                finally:
                    self.rows = rows

        hub = Truncated(*(row(n, "success" if n < first_red else "failure", age_h=n / 4)
                          for n in range(1, total + 1)))
        go(hub)
        return hub

    def test_a_short_list_and_short_counts_below_the_threshold_delete_nothing(self):
        """QA F2：清單與計數同時短漏 53 支（不到 5%）：不得記成 deleted、不得離開看板。"""
        hub = self.mixed(1160, 1101)
        head = hub.head
        hub.hidden = set(range(1101, 1154))
        rc, lines = go(hub, now=at(1))
        self.check_untouched(hub, rc, lines, head)
        self.assertEqual((len(items(hub)), B.load(hub).resolved), (60, []))

    def test_deletions_beyond_the_check_cap_stay_on_the_board_until_checked(self):
        """查詢有上限：沒查到的項留著（下一趟再查），不得當成已刪；查詢不扣取證預算。"""
        hub = self.mixed()
        hub.rows = [r for r in hub.rows if r["id"] not in range(96, 101)]
        hub.calls.clear()
        budgets = []
        real = tick._evidence_limit  # noqa: SLF001

        def spy(meter, budget, reserve):
            budgets.append(budget)
            return real(meter, budget, reserve)

        with mock.patch.object(listing, "GONE_CHECKS", 3), \
                mock.patch.object(tick, "_evidence_limit", spy):
            rc, lines = go(hub, now=at(1))
            self.assertEqual(rc, 0, lines)
            deleted = [r["id"] for r in B.load(hub).resolved if r["how"] == "deleted"]
            self.assertEqual((len(deleted), len(items(hub))), (3, 7))
            tried = {int(c[3]) for c in hub.calls if c[1:3] == ["run", "rerun"]}
            self.assertFalse(tried & set(range(96, 101)), "沒查到的可能已刪，重跑必被拒、守護轉紅")
            self.assertEqual(budgets, [tick.CALL_CAP + 3])
            rc, lines = go(hub, now=at(2))
        self.assertEqual(rc, 0, lines)
        deleted = {r["id"] for r in B.load(hub).resolved if r["how"] == "deleted"}
        self.assertEqual((deleted, len(items(hub))), (set(range(96, 101)), 5))

    def test_every_sampled_vanished_run_is_checked_not_just_the_first(self):
        """QA 突變②：清單少兩支，id 較小的那支真的刪了、另一支其實還在。"""
        hub = self.mixed()
        hub.rows = [r for r in hub.rows if r["id"] != 91]
        hub.hidden = {92}
        head = hub.head
        rc, lines = go(hub, now=at(1))
        self.check_untouched(hub, rc, lines, head)

    def test_a_tenth_missing_from_the_list_is_unknown_but_a_few_deletions_are_not(self):
        hub = self.mixed()
        head = hub.head
        hub.hidden = set(range(91, 101))  # 清單少了、紀錄其實還在
        rc, lines = go(hub, now=at(1))
        self.check_untouched(hub, rc, lines, head)
        hub.hidden = set()
        hub.rows = [r for r in hub.rows if r["id"] not in (1, 2, 3, 4)]
        self.assertEqual(go(hub, now=at(2))[0], 0)

    def test_really_deleted_records_do_not_keep_the_guard_red_forever(self):
        """QA 3 之 P2-4：真的清掉超過 5% 的紀錄（單支查詢 404），守護要能繼續。"""
        for gone in (range(91, 101), range(1, 11)):  # 刪紅的；只刪綠的
            with self.subTest(gone=gone):
                hub = self.mixed()
                hub.rows = [r for r in hub.rows if r["id"] not in gone]
                rc, lines = go(hub, now=at(1))
                self.assertEqual(rc, 0, lines)
                self.assertEqual(B.load(hub).total, 90)
                deleted = {r["id"] for r in B.load(hub).resolved if r["how"] == "deleted"}
                self.assertEqual(deleted, set(gone) & set(range(91, 101)))


class TestRootedNeedsGreen(unittest.TestCase):
    """P2-4：`rooted` 要有該提交或其 main 後代同 job 的綠，且群內沒有更新的紅。"""

    def refuse(self, hub, word):
        go(hub)
        members = B.defect_groups(B.load(hub).items)[str(hub.defects()[0]["number"])]
        rc, line = actuate.set_verdict(hub.defects()[0]["number"], "rooted", "c" * 40,
                                       members=members, run=hub, now=at(1))
        self.assertEqual(rc, 1, line)
        self.assertIn(word, line)
        self.assertNotIn("verdict:rooted", hub.defects()[0]["labels"])

    def test_no_green_of_that_job_after_the_fix_is_refused(self):
        hub = World(row(1, age_h=900, attempt=2, sha="a" * 40))
        hub.line = ["a" * 40, "c" * 40]
        self.refuse(hub, "no-green-proof")

    def test_a_member_newer_than_the_green_is_refused(self):
        """換情境：有綠，但之後群裡又紅過。"""
        hub = World(row(1, age_h=900, attempt=2, sha="a" * 40),
                    green(sha="c" * 40, age_h=100),
                    row(2, age_h=3, attempt=2, sha="b" * 40, branch="x"))
        hub.line = ["a" * 40, "b" * 40, "c" * 40]
        self.refuse(hub, "no-green-proof")


class TestOldGuardIsNeverRevived(unittest.TestCase):
    """P2-5：舊版守護與退役 workflow 的紅不重跑、改待判定。"""

    def check(self, hub, rid=1):
        for k in range(3):
            go(hub, now=at(k))
        self.assertFalse([c for c in hub.calls if c[1:3] == ["run", "rerun"]
                          or c[-1].endswith("/rerun")])  # posix-abs-ok: URL
        got = items(hub)[rid]
        self.assertEqual((got.state, got.action), (State.TRIAGE, "open_group")
                         if not got.evidence.issue else (State.TRIAGE, ""))
        self.assertEqual(repair.candidates(B.load(hub), at(24)), [])

    def test_a_cancelled_old_guard_run_is_not_rerun(self):
        hub = World(row(1, "cancelled", workflow="ci-red-guard", event="schedule", age_h=48,
                        sha="a" * 40))
        hub.old_guard = {"a" * 40}
        self.check(hub)

    def test_an_old_relay_whose_contents_cannot_be_read_is_not_rerun(self):
        """換情境：退役 workflow、且那一趟連舊檔都讀不到（未取證也不得重跑）。"""
        hub = World(row(1, workflow="ci-red-relay", event="workflow_dispatch", age_h=48,
                        sha="a" * 40))
        hub.unreadable = {"/contents/"}
        go(hub)
        self.assertFalse([c for c in hub.calls if c[1:3] == ["run", "rerun"]
                          or c[-1].endswith("/rerun")])  # posix-abs-ok: URL
        hub.old_guard, hub.unreadable = {"a" * 40}, set()
        self.check(hub)


class TestOldGuardHasAWayToClose(unittest.TestCase):
    """QA 3 之 P2-5：舊守護的 job 改了名，`rooted` 要求同名 job 綠＝永遠被拒。"""

    def hub(self, green_job, old_guard=True):
        class Renamed(World):
            def _rest(self, argv):
                path = " ".join(argv)
                if "/jobs?" in path:
                    name = green_job if "/runs/50/" in path else "guard main red runs"
                    done = "success" if "/runs/50/" in path else "failure"
                    return 0, json.dumps({"total_count": 1, "jobs": [{
                        "id": 1, "name": name, "conclusion": done, "status": "completed",
                        "runner_name": "r", "steps": [{"name": "s", "conclusion": done}]}]}), ""
                return super()._rest(argv)

        hub = Renamed(row(1, workflow="ci-red-guard", event="schedule", age_h=48, sha="a" * 40,
                          attempt=2), green(workflow="ci-red-guard", event="schedule"))
        hub.line = ["a" * 40, "c" * 40]
        hub.old_guard = {"a" * 40} if old_guard else set()
        go(hub)
        members = B.defect_groups(B.load(hub).items)[str(hub.defects()[0]["number"])]
        return actuate.set_verdict(hub.defects()[0]["number"], "rooted", "c" * 40,
                                   members=members, run=hub, now=at(1))

    def test_a_green_of_the_renamed_guard_job_closes_the_old_red(self):
        rc, line = self.hub("guard non-green runs")
        self.assertEqual(rc, 0, line)

    def test_a_green_of_some_other_job_is_still_no_proof(self):
        rc, line = self.hub("unrelated")
        self.assertEqual(rc, 1, line)
        self.assertIn("no-green-proof", line)

    def test_a_red_of_the_board_guard_cannot_borrow_the_renamed_job(self):
        """QA 突變④：看板版守護的紅要同一支 job 綠；改名對照只給舊守護。"""
        rc, line = self.hub("guard non-green runs", old_guard=False)
        self.assertEqual(rc, 1, line)
        self.assertIn("no-green-proof", line)

    def test_the_recorded_job_name_matches_the_workflow(self):
        text = (_HERE.parents[1] / ".github" / "workflows" / "ci-red-guard.yml").read_text(
            encoding="utf-8")
        self.assertIn(f"\n    name: {evidence.GUARD_JOB}\n", text)


class TestRepeatedUnlandedGroup(unittest.TestCase):
    """P2-6：同一成因有 2 支以上不同提交 ⇒ 不自動關，進派修候選。"""

    def landing_hub(self, *rows):
        hub = World(*rows, row(90, "success", age_h=1, workflow="other"))
        hub.line = [r["head_sha"] for r in rows] + ["0" * 40]
        hub.line = ["0" * 40] + [r["head_sha"] for r in rows]

        class Diverged(World):
            def _rest(self, argv):
                if any(a.endswith("...main") for a in argv if "/compare/" in a):
                    return 0, json.dumps({"status": "diverged"}), ""
                return super()._rest(argv)

        hub.__class__ = Diverged
        return hub

    def pre(self, rid, age_h, branch=None, **kw):
        return row(rid, age_h=age_h, branch=branch or f"ci-preflight/{rid}", attempt=2, **kw)

    def test_the_same_test_on_three_days_stays_open(self):
        hub = self.landing_hub(self.pre(1, 80))
        for k in (0, 1):
            go(hub, now=at(k))
        self.assertEqual(hub.defects()[0]["state"], "CLOSED")
        hub.rows.insert(0, self.pre(2, -24))
        for k in (25, 26, 27):
            go(hub, now=at(k))
        got = items(hub)[2]
        self.assertEqual(got.state, State.FIXING, got.reason)
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        self.assertTrue(repair.candidates(B.load(hub), at(40)))

    def test_two_commits_seen_in_the_same_tick_are_not_archived(self):
        """換情境：兩支同一趟就看到，其中一支是 PR 事件。"""
        hub = self.landing_hub(self.pre(1, 50),
                               self.pre(2, 40, branch="feature/x", event="pull_request"))
        for k in (0, 1, 2):
            go(hub, now=at(k))
        self.assertEqual({i.state for i in items(hub).values()}, {State.FIXING})
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        return hub

    def test_a_later_main_green_of_the_same_job_settles_the_group(self):
        """R1：沒進 main 的紅自己拿不到修復證明；main 之後真的綠就要有出口。"""
        hub = self.test_two_commits_seen_in_the_same_tick_are_not_archived()
        hub.rows.insert(0, green(rid=51, sha="0" * 40, age_h=45))
        go(hub, now=at(3))
        self.assertEqual({i.state for i in items(hub).values()}, {State.FIXING}, "綠早於最新紅")
        hub.rows.insert(0, green(rid=52, sha="0" * 40, age_h=-3))
        with mock.patch("lib.ciwait.evidence.jobs_of",
                        return_value=[{"name": "other", "conclusion": "success"}]):
            go(hub, now=at(3.5))
        self.assertEqual({i.state for i in items(hub).values()}, {State.FIXING}, "不是同一個 job")
        for k in (4, 5):
            go(hub, now=at(k))
        self.assertEqual({i.state for i in items(hub).values()}, {State.ARCHIVED})
        self.assertEqual(hub.defects()[0]["state"], "CLOSED")
        self.assertEqual(repair.candidates(B.load(hub), at(40)), [])

    def daily(self, gap_h):
        """每天紅一支不同提交、隔天 main 就綠；第三支在第二支之後 `gap_h` 小時。"""
        hub = self.landing_hub(self.pre(1, 80))
        for k in (0, 1):
            go(hub, now=at(k))
        third = 24 + gap_h
        for rid, hours in ((2, 24), (3, third)):
            hub.rows.insert(0, self.pre(rid, -hours))
            go(hub, now=at(hours + 1))
            hub.rows.insert(0, green(rid=50 + rid, sha="0" * 40, age_h=-(hours + 2)))
            for k in (3, 4, 5):
                go(hub, now=at(hours + k))
        return hub, third

    def test_the_third_commit_in_two_weeks_is_not_settled_by_a_green(self):
        """QA N8／X7：每天復發、每天自動關＝永遠沒人查根因。"""
        hub, third = self.daily(24)
        got = items(hub)
        self.assertEqual((got[1].state, got[2].state), (State.ARCHIVED, State.ARCHIVED))
        self.assertEqual(got[3].state, State.FIXING, got[3].reason)
        self.assertIn("只收 rooted", got[3].reason)
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        self.assertTrue(repair.candidates(B.load(hub), at(third + 40)))
        go(hub, now=at(24 * 60))
        self.assertEqual(items(hub)[3].state, State.FIXING, "事後安靜多久都不自動關")
        hub.line = [r["head_sha"] for r in (self.pre(1, 0), self.pre(2, 0), self.pre(3, 0))]
        hub.line += ["c" * 40]
        hub.rows.insert(0, green(rid=60, sha="c" * 40, age_h=-(24 * 61)))
        hub.rooted("c" * 40, at(24 * 61 + 1))
        for k in (2, 3):
            go(hub, now=at(24 * 61 + k))
        self.assertEqual(items(hub)[3].state, State.ARCHIVED, items(hub)[3].reason)
        self.assertEqual(hub.defects()[0]["state"], "CLOSED", "rooted 要真的收得掉")

    def exit_notes(self, hub):
        return [c[c.index("--body") + 1] for c in hub.calls
                if c[1:3] == ["issue", "comment"] and "rooted --proof" in c[c.index("--body") + 1]]

    def test_turning_chronic_tells_the_existing_issue_the_only_exit_once(self):
        """QA F3：Issue 早在第 1 支就開好了，內文不會再寫；變成一再復發要補一則留言。"""
        hub, third = self.daily(24)
        number = hub.defects()[0]["number"]
        for k in (6, 7):
            go(hub, now=at(third + k))
        notes = self.exit_notes(hub)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn(ONLY_ROOTED, notes[0])
        self.assertIn(f"--board-verdict {number} rooted --proof", notes[0])

    def test_a_group_judged_rooted_and_red_again_only_takes_rooted(self):
        """QA 取捨 a②：判過根治又紅（14 天窗外、未滿 3 支），main 綠不得再自動收。"""
        hub = self.test_two_commits_seen_in_the_same_tick_are_not_archived()
        reds = [self.pre(n, 0)["head_sha"] for n in (1, 2, 3)]
        hub.line = [*reds, "c" * 40]
        hub.rows.insert(0, green(rid=60, sha="c" * 40, age_h=-10))
        hub.rooted("c" * 40, at(11))
        for k in (12, 13):
            go(hub, now=at(k))
        self.assertEqual({i.state for i in items(hub).values()}, {State.ARCHIVED})
        hub.rows.insert(0, self.pre(3, -480))
        hub.rows.insert(0, green(rid=61, sha="c" * 40, age_h=-482))
        for k in (483, 484, 485):
            go(hub, now=at(k))
        got = items(hub)[3]
        self.assertEqual(got.state, State.FIXING, got.reason)
        self.assertIn(ONLY_ROOTED, got.reason)
        self.assertEqual(hub.defects()[0]["state"], "OPEN")
        self.assertEqual(len(self.exit_notes(hub)), 1, self.exit_notes(hub))
        hub.rooted("c" * 40, at(486))
        for k in (487, 488):
            go(hub, now=at(k))
        self.assertEqual(items(hub)[3].state, State.ARCHIVED, items(hub)[3].reason)
        hub.rows.insert(0, self.pre(4, -960))
        for k in (961, 962, 963):
            go(hub, now=at(k))
        self.assertEqual(len(self.exit_notes(hub)), 2, "撤判後再復發要再說一次出口")

    def test_a_third_commit_outside_the_window_still_settles(self):
        hub, _third = self.daily(24 * 15)
        self.assertEqual(items(hub)[3].state, State.ARCHIVED, items(hub)[3].reason)

    def settled_with(self, jobs):
        """兩支未進 main 的紅＋之後一支 main 綠，那支綠的 job 清單是 `jobs`。"""
        hub = self.test_two_commits_seen_in_the_same_tick_are_not_archived()
        hub.rows.insert(0, green(rid=52, sha="0" * 40, age_h=-3))
        with mock.patch("lib.ciwait.evidence.jobs_of", return_value=jobs):
            for k in (4, 5):
                go(hub, now=at(k))
        return {i.state for i in items(hub).values()}

    def test_a_skipped_job_on_main_is_not_a_green(self):
        """QA 突變 Q2：綠 run 裡同名 job 被略過＝那支 job 沒跑過。"""
        self.assertEqual(self.settled_with([{"name": "job", "conclusion": "skipped"}]),
                         {State.FIXING})

    def test_a_group_without_job_names_is_never_settled_by_a_green(self):
        """QA 突變 Q5：沒有 job 名＝空集合是任何 job 清單的子集。"""
        hub = self.test_two_commits_seen_in_the_same_tick_are_not_archived()
        rows = list(items(hub).values())
        rows = [replace(i, evidence=replace(i.evidence, failed_jobs=())) for i in rows]
        runs = [i.run for i in rows] + [replace(
            rows[0].run, id=52, conclusion="success", branch="main", event="push",
            created_at=at(3), updated_at=at(3))]
        with mock.patch("lib.ciwait.evidence.jobs_of",
                        return_value=[{"name": "job", "conclusion": "success"}]):
            settle.settled_on_main(rows, runs, hub, at(4))
        self.assertEqual({i.state for i in rows}, {State.FIXING})

    def test_deliberate_reds_do_not_count_as_repeats(self):
        """QA 突變 Q3：同群另一支是 `ci-e2e/*` 刻意造的紅，不得讓單次真紅變成重複發生。"""
        hub = self.landing_hub()
        go(hub, now=at(-100))
        hub.rows = [self.pre(1, 80), self.pre(2, 70, branch="ci-e2e/2")] + hub.rows
        hub.branches.add("ci-e2e/2")
        for k in (0, 1, 2):
            go(hub, now=at(k))
        got = items(hub)
        self.assertFalse(got[1].evidence.repeated)
        self.assertEqual(got[1].state, State.ARCHIVED, got[1].reason)

    def test_a_rooted_verdict_ends_a_repeated_group(self):
        rep = {"issue": 3, "repeated": True, "verdict": "rooted"}
        for covered, want in ((True, State.ARCHIVED), (False, State.FIXING)):
            got = judge(fact(attempt=2), ev(covered=covered, **rep))
            self.assertIs(got.state, want, got.reason)

    def test_deliberate_reds_are_never_rerun_nor_dispatched(self):
        """換情境：`ci-e2e/*` 三支提交同一成因（真資料 51461634212 等）；分支還在時也不派修。"""
        rows = [row(n, age_h=30 * n, branch=f"ci-e2e/{n}") for n in (1, 2, 3)]
        hub = self.landing_hub()
        go(hub, now=at(-100))  # 先有看板：之後的紅是新紅，不是首次匯入的歷史
        hub.rows, hub.branches = rows + hub.rows, [f"ci-e2e/{n}" for n in (1, 2, 3)]
        for k in (0, 1, 30):
            go(hub, now=at(k))
        self.assertEqual({i.state for i in items(hub).values()}, {State.TRIAGE})
        self.assertEqual(repair.candidates(B.load(hub), at(40)), [])
        hub.branches = []
        for k in (41, 42):
            go(hub, now=at(k))
        self.assertEqual({i.reason for i in items(hub).values()}, {"never_landed"})
        self.assertFalse([c for c in hub.calls if c[1:3] == ["run", "rerun"]
                          or c[-1].endswith("/rerun")])  # posix-abs-ok: URL


class TestRootedOnlyGroupsSayHowToCloseThem(unittest.TestCase):
    """QA N4：沒有 job 名的群（與一再復發的群）main 綠解不掉，派修說明要寫出口。"""

    def members(self, jobs, reason=""):
        hub = World(row(1, attempt=2, age_h=30))
        go(hub)
        got = items(hub)[1]
        ev = replace(got.evidence, failed_jobs=jobs)
        return [replace(got, evidence=ev, reason=reason or got.reason)]

    def test_brief_and_issue_body_name_the_only_exit(self):
        for members in (self.members(()), self.members(("job",), f"x：{ONLY_ROOTED}")):
            for text in (repair.brief(7, members, Path("h.md"), Path("t"), Path("r")),
                         "\n".join(groups._describe(members))):  # noqa: SLF001
                self.assertIn(ONLY_ROOTED, text)
                self.assertIn("rooted --proof", text)
        plain = self.members(("job",))
        self.assertNotIn(ONLY_ROOTED, repair.brief(7, plain, Path("h.md"), Path("t"), Path("r")))


class TestProbeWorkflowIsNeverDispatched(unittest.TestCase):
    """QA 3 之 P2：在 main 手動派紅探針不受分支前綴保護，不得叫無人窗口去修刻意造的紅。"""

    def test_a_probe_red_on_main_is_listed_but_not_a_candidate(self):
        hub = World(row(1, attempt=2, age_h=30, workflow="ci-e2e-probe",
                        event="workflow_dispatch"), row(90, "success", age_h=40))
        go(hub)
        go(hub, now=at(1))
        self.assertEqual(items(hub)[1].state, State.FIXING, "仍列在看板")
        self.assertEqual(repair.candidates(B.load(hub), at(40)), [])
        flaky = {"key": "ci-e2e-probe|job|t", "run": 7, "at": at(0).isoformat(),
                 "issue": 9, "open": True}
        board = B.load(hub)
        board.signals.append(flaky)
        self.assertEqual(repair.candidates(board, at(40)), [])


class TestDeliberateRedOnAMainCommit(unittest.TestCase):
    """QA N5：`ci-e2e/*` 頂端就是 main 提交、分支沒刪 ⇒ 原本沒有任何出口。"""

    def hub(self, **green_kw):
        hub = World(row(1, sha="a" * 40, age_h=30, branch="ci-e2e/x"), green(**green_kw))
        hub.line = ["a" * 40, "c" * 40]
        hub.changed = [hub.rows[0]["path"]]
        hub.branches.add("ci-e2e/x")
        go(hub)
        return hub

    def test_a_later_main_green_of_the_same_job_ends_it(self):
        self.assertEqual(items(self.hub())[1].state, State.FIXED)

    def test_a_verdict_that_does_not_cover_the_red_archives_nothing(self):
        """QA 突變⑤：群判了 `rooted`、這支沒被蓋到（`covered=False`）就不封存。"""
        red = replace(fact(attempt=2), branch="ci-e2e/x")
        for covered, want in ((False, State.TRIAGE), (True, State.ARCHIVED)):
            got = judge(red, ev(issue=3, verdict="rooted", covered=covered))
            self.assertIs(got.state, want, got.reason)

    def test_a_rooted_verdict_ends_it(self):
        hub = self.hub(event="workflow_dispatch")  # 手動派的綠不是修復證明，只能走判定
        self.assertEqual(items(hub)[1].state, State.TRIAGE)
        hub.rooted("c" * 40, at(1))
        for k in (2, 3):
            go(hub, now=at(k))
        self.assertEqual(items(hub)[1].state, State.ARCHIVED, items(hub)[1].reason)
        self.assertEqual(hub.defects()[0]["state"], "CLOSED")


class TestJobLevelLine(unittest.TestCase):
    """main 最新提交那一行直接問 GitHub，不從 run 清單猜（OI-20261209-006）。"""

    def hub(self, **checks):
        hub = World(row(7, "success", age_h=1, sha="b" * 40))
        hub.tip_checks = checks
        return hub

    def line(self, hub, **kw):
        go(hub, **kw)
        return B.load(hub).tip_jobs

    def asked(self, hub):
        return [c for c in hub.calls if c[1:3] == ["api", "graphql"]]

    def test_the_tip_is_asked_of_github_not_guessed_from_the_run_list(self):
        """清單裡只剩舊提交的推送（新的被守護紀錄擠掉）：仍講最新提交；下一趟換提交就跟著換。"""
        hub = self.hub(SKIPPED=2, CANCELLED=1, SUCCESS=5)
        want = f"main 最新提交 job 層：略過 2、取消 1（{'d' * 12}）"
        self.assertEqual(self.line(hub), want)
        card = next(i for i in hub.issues if i["title"] == B.TITLE)
        self.assertIn(want, card["body"])
        hub.tip_sha, hub.tip_checks = "e" * 40, {"SKIPPED": 3}
        self.assertEqual(self.line(hub, now=at(1)),
                         f"main 最新提交 job 層：略過 3、取消 0（{'e' * 12}）")

    def test_one_call_reads_the_checklist_the_commit_page_shows(self):
        """同名重跑只算最新是 `statusCheckRollup` 做的；REST check-runs 是另一份清單。"""
        hub = self.hub(SKIPPED=1)
        go(hub)
        [argv] = self.asked(hub)
        self.assertIn('ref(qualifiedName:"refs/heads/main")', argv[-1])
        self.assertIn("statusCheckRollup", argv[-1])
        self.assertIn("owner={owner}", argv)

    def test_more_than_a_hundred_checks_are_all_counted(self):
        self.assertIn("略過 250、取消 120", self.line(self.hub(SKIPPED=250, CANCELLED=120)))

    def test_checks_still_running_are_said(self):
        hub = self.hub(SKIPPED=1, IN_PROGRESS=2, QUEUED=1, WAITING=1, PENDING=1)
        self.assertIn("取消 0，另有 5 項還在跑（", self.line(hub))

    def test_a_commit_without_any_check_says_so_instead_of_zero(self):
        hub = self.hub()
        hub.tip_checks = None
        self.assertEqual(self.line(hub),
                         f"main 最新提交 job 層（{'d' * 12}）：還沒有任何檢查")

    def test_an_unreadable_tip_never_keeps_the_old_numbers(self):
        hub = self.hub(SKIPPED=2)
        go(hub)
        hub.broken = {"graphql"}
        self.assertEqual(self.line(hub, now=at(1)), "main 最新提交 job 層：額度不足或讀不到，未讀")

    def test_a_reply_without_the_commit_is_unread(self):
        hub = self.hub()
        hub.tip_reply = lambda: {"data": {"repository": {"ref": None}}}
        self.assertIn("未讀", self.line(hub))

    def test_an_unreadable_run_list_still_reads_the_tip_afresh(self):
        hub = self.hub(SKIPPED=2)
        go(hub)
        hub.broken, hub.tip_sha = {"actions/runs?"}, "e" * 40
        self.assertIn("e" * 12, self.line(hub, now=at(1)))

    def test_no_budget_says_so_instead_of_zero(self):
        hub = self.hub(SKIPPED=1)
        self.assertIn("未讀", self.line(hub, budget=0))
        self.assertEqual(self.asked(hub), [])

    def test_the_guard_may_read_checks_and_statuses(self):
        text = (_HERE.parents[1] / ".github/workflows/ci-red-guard.yml").read_text(
            encoding="utf-8")
        block = text.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("  checks: read", block)
        self.assertIn("  statuses: read", block)


class TestSameEventFamily(unittest.TestCase):
    """P3：首次匯入「目前仍紅」與修復證明同一套事件分類。"""

    def test_a_red_schedule_leg_is_not_history_because_a_push_leg_is_green(self):
        hub = World(row(1, event="schedule", age_h=30, attempt=2),
                    row(2, "success", age_h=2))
        go(hub)
        self.assertFalse(items(hub)[1].backlog)

    def test_a_red_push_is_not_history_because_a_schedule_is_green(self):
        hub = World(row(1, age_h=30, attempt=2), row(2, "success", event="schedule", age_h=2))
        go(hub)
        self.assertFalse(items(hub)[1].backlog)

    def test_a_failed_rebuild_does_not_turn_history_into_new_reds(self):
        hub = World(row(1, age_h=900), row(2, age_h=800), row(3, "success", age_h=1))
        go(hub)
        hub.head, hub.broken = None, {"actions/runs?"}
        go(hub, now=at(1))
        hub.broken = set()
        go(hub, now=at(2))
        self.assertTrue(all(i.backlog for i in items(hub).values()))

    def test_a_failed_first_import_is_still_a_first_import(self):
        """換情境：第一趟就讀不到（不是重建）。"""
        hub = World(row(1, age_h=900), row(3, "success", age_h=1))
        hub.broken = {"actions/runs?"}
        go(hub)
        hub.broken = set()
        go(hub, now=at(2))
        self.assertTrue(items(hub)[1].backlog)


class TestThirdReviewMutants(unittest.TestCase):
    """第三次 QA 存活的突變 M3～M6、M8、M10。"""

    def test_a_recurrence_leaves_no_member_marked_covered(self):
        """M3：判定後又紅，同群舊紅不得在同一趟被記成「可封存」。"""
        hub = World(row(1, sha="a" * 40, age_h=OLD_H), row(3, sha="d" * 40, age_h=-3))
        hub.line = ["a" * 40, "c" * 40, "d" * 40]
        go(hub)
        members = list(items(hub).values())
        again = groups._apply_rooted(members, [0, 1], verdicts.Verdict(  # noqa: SLF001
            "c" * 40, at(-2), "run:1/tests:1", frozenset({1})), hub)
        self.assertTrue(again)
        self.assertEqual([m.evidence.covered for m in members], [False, False])

    def test_recollecting_the_same_group_remembers_the_recurrence(self):
        """M4：重新取證（新 attempt、log 過期）不得忘記復發。"""
        hub = World(row(1, attempt=2, age_h=30))
        go(hub)
        got = items(hub)[1]
        prior = replace(got.evidence, recurred=True, issue=9)
        again = evidence.collect(got.run, [got.run], prior, run=hub)
        self.assertEqual((again.group, again.issue, again.recurred), (prior.group, 9, True))

    def test_recent_pages_that_do_not_reach_back_far_enough_are_not_used(self):
        """M5：最近幾頁銜接不上上一趟 ⇒ 不得用增量。"""
        hub = World(*(row(n, "success", age_h=n / 10) for n in range(1, 351)))
        self.assertIsNone(population.fetch_recent(hub, [], set(), at(-1000)))
        self.assertIsNotNone(population.fetch_recent(hub, [], set(), at(-1)))

    def test_an_old_unread_item_pulls_the_whole_list(self):
        """M6：有舊項還沒取到證據 ⇒ 增量要銜接到它，否則全量。"""
        hub = World(*(row(n + 1000, "success", age_h=n / 10) for n in range(350)),
                    row(1, age_h=900))
        hub.unreadable = {"/runs/1/attempts/"}
        go(hub)
        hub.calls.clear()
        listing.read(B.load(hub), tick.Meter(hub), at(1))  # 不帶 `older`：只看銜接點
        self.assertTrue([c for c in hub.calls if any("page=5" in a for a in c)], "沒有全量")
    def test_rejections_are_counted_per_attempt(self):
        """M8：新 attempt 的重跑被拒次數從零起算。"""
        hub = World(row(1, age_h=5))
        hub.reject_rerun = "gh: Forbidden (HTTP 403)"
        go(hub)
        self.assertEqual(items(hub)[1].evidence.rerun_errors, 1)
        hub.reject_rerun, hub.rows = "", [row(1, age_h=5, attempt=2)]
        go(hub, now=at(1))
        self.assertEqual(items(hub)[1].evidence.rerun_errors, 0)

    def test_a_quota_hit_does_not_hide_a_failed_issue_write(self):
        """M10：額度擋下部分呼叫時，缺陷群寫入失敗仍要讓該趟 rc 3。"""
        class NoLabels(World):
            def __call__(self, argv):
                if argv[1] == "label":
                    return 1, "", "gh: API rate limit exceeded (HTTP 403)"
                return super().__call__(argv)

        hub = NoLabels(row(1, attempt=2, age_h=5))
        hub.reject_issue = "create"
        rc, lines = go(hub)
        self.assertEqual(rc, 3, lines)
        self.assertIn("API 額度擋下", "\n".join(lines))


class TestSurvivingMutants(unittest.TestCase):
    """第二次 QA 存活的四個突變（T2／T3／E2／E3）。"""

    def test_a_vanished_red_is_recorded_as_deleted_not_green(self):
        hub = World(row(1, age_h=900), row(2, age_h=901),
                    *(row(n, "success", age_h=n) for n in range(10, 50)))
        go(hub)
        hub.rows = hub.rows[1:]
        hub.branches.add("x")
        go(hub, now=at(1))
        self.assertEqual([(r["id"], r["how"]) for r in B.load(hub).resolved], [(1, "deleted")])

    def test_a_red_after_the_first_import_is_not_history(self):
        hub = World(row(1, age_h=900))
        go(hub)
        hub.rows[:0] = [row(3, "success", age_h=-2), row(2, age_h=-1)]  # 之後又轉綠也不算歷史
        go(hub, now=at(3))
        self.assertFalse(items(hub)[2].backlog)

    def test_one_green_job_of_two_red_ones_is_no_proof(self):
        class TwoJobs(World):
            def _rest(self, argv):
                path = " ".join(argv)
                if "/jobs?" in path:
                    green_run = "/runs/2/" in path
                    jobs = [{"id": n, "name": name, "status": "completed", "runner_name": "r",
                             "conclusion": "success" if green_run and name == "a" else "failure",
                             "steps": [{"name": "s", "conclusion": "failure"}]}
                            for n, name in ((11, "a"), (12, "b"))]
                    return 0, json.dumps({"total_count": 2, "jobs": jobs}), ""
                return super()._rest(argv)

        hub = TwoJobs(row(1, attempt=2, age_h=30), row(2, "success", age_h=1))
        go(hub)
        got = items(hub)[1]
        self.assertEqual((got.state, got.evidence.fix), (State.FIXING, None), got.reason)

    def test_a_vanished_commit_is_not_called_never_landed(self):
        class NoCommit(World):
            def _rest(self, argv):
                if any(a.endswith("...main") for a in argv if "/compare/" in a):
                    return 1, "", "gh: Not Found (HTTP 404)"
                return super()._rest(argv)

        hub = NoCommit(row(1, attempt=2, age_h=30, branch="ci-preflight/x"))
        for k in (0, 1, 2):
            go(hub, now=at(k))
        got = items(hub)[1]
        self.assertFalse(got.evidence.never_landed)
        self.assertEqual(got.state, State.FIXING)


if __name__ == "__main__":
    unittest.main()
