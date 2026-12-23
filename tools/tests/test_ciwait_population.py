"""CI 非綠看板母體與獨立對帳的行為鎖（REQ-AP-CI-40／41；AC-CI-40a／41a；MU-CI-60～63、65～67）。

意圖：機制的數字必須等於掌舵者在 GitHub 頁面看到的非綠筆數。舊機制用 14 天窗、只收 main、忽略
取消與略過，904 筆非綠時算出 0；這裡任何一種過濾回來、或讀不到被當成「沒有」，都要轉紅。
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.ciwait import population as pop  # noqa: E402
from lib.ciwait.model import NONGREEN, ReadError  # noqa: E402

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=UTC)


def raw(rid, conclusion="success", *, status="completed", branch="main", event="push",
        workflow="root-infra-ci", age=timedelta(hours=1), attempt=1):
    at = (NOW - age).isoformat().replace("+00:00", "Z")
    return {"id": rid, "run_attempt": attempt, "name": workflow, "path": "p.yml", "event": event,
            "head_branch": branch, "head_sha": "a" * 40, "status": status,
            "conclusion": conclusion if status == "completed" else None,
            "created_at": at, "updated_at": at, "html_url": f"u/{rid}"}


class FakeGitHub:
    """依同一份 run 清單回答分頁、逐結論計數與分窗；各種壞法由旗標注入。"""

    def __init__(self, rows, *, page_size=100, break_page=0, bad_body=None, count_shift=None,
                 cap=None, drop_from_list=(), heal_after=None):
        self.rows, self.page_size, self.break_page = rows, page_size, break_page
        self.bad_body, self.count_shift, self.cap = bad_body, dict(count_shift or {}), cap
        self.drop, self.heal_after = set(drop_from_list), heal_after
        self.calls, self.rounds = [], 0

    def __call__(self, argv):
        path = argv[-1]
        self.calls.append(path)
        if "/actions/runs" not in path:
            return 0, json.dumps({"created_at": "2026-10-05T00:00:00Z"}), ""
        q = dict(re.findall(r"[?&](\w+)=([^&]+)", path))
        if "status" in q:
            hits = [r for r in self.rows if r["conclusion"] == q["status"]]
            if "created" in q:
                lo, hi = q["created"].split("..")
                hits = [r for r in hits if lo <= r["created_at"][:10] <= hi]
            n = len(hits) + self.count_shift.get(q["status"], 0)
            if self.cap and "created" not in q:
                n = min(n, self.cap)
            return 0, json.dumps({"total_count": n, "workflow_runs": []}), ""
        if self.bad_body is not None:
            return self.bad_body
        page = int(q.get("page", 0))
        if page == 1:
            self.rounds += 1
            if self.heal_after and self.rounds > self.heal_after:
                self.drop, self.count_shift = set(), {}
        if page and page == self.break_page:
            return 1, "", "HTTP 502"
        rows = [r for r in self.rows if r["id"] not in self.drop]
        chunk = rows[(page - 1) * self.page_size: page * self.page_size] if page else []
        return 0, json.dumps({"total_count": len(self.rows), "workflow_runs": chunk}), ""


class PopulationTest(unittest.TestCase):
    def test_every_kind_of_nongreen_is_in_the_population(self):
        rows = [
            raw(1, "failure", branch="ci-preflight/abc"),
            raw(2, "skipped", workflow="ci-red-guard", event="workflow_run"),
            raw(3, "cancelled"),
            raw(4, "cancelled", workflow="ci-red-guard"),
            raw(5, "failure", event="pull_request", branch="fork-branch"),
            raw(6, "failure", age=timedelta(minutes=5)),
            raw(7, "failure", age=timedelta(days=400)),
            raw(8, "timed_out", event="schedule"),
        ]
        runs = pop.list_runs(FakeGitHub([*rows, raw(9), raw(10, status="in_progress")]))
        self.assertEqual({f.id for f in pop.nongreen(runs)}, set(range(1, 9)))

    def test_the_listing_is_never_filtered(self):
        gh = FakeGitHub([raw(1, "failure")])
        pop.list_runs(gh)
        for path in gh.calls:
            self.assertNotRegex(path, r"[?&](branch|event|created|status|actor)=")

    def test_a_run_shifted_onto_the_next_page_is_counted_once(self):
        rows = [raw(i) for i in range(1, 151)]
        dup = [*rows[:100], rows[99], *rows[100:]]
        gh = FakeGitHub(dup)
        self.assertEqual(len(pop.list_runs(_with_total(gh, 150))), 150)


    def test_a_run_created_while_paging_is_not_an_incomplete_list(self):
        gh = FakeGitHub([raw(i) for i in range(1, 151)])

        def growing(argv):
            rc, out, err = gh(argv)
            body = json.loads(out)
            body["total_count"] += argv[-1].endswith("&page=2")
            return rc, json.dumps(body), err
        self.assertEqual(len(pop.list_runs(growing)), 150)


def _with_total(gh, total):
    def run(argv):
        rc, out, err = gh(argv)
        body = json.loads(out)
        if "status=" not in argv[-1] and "workflow_runs" in body:
            body["total_count"] = total
        return rc, json.dumps(body), err
    return run


class UnreadableIsNotEmptyTest(unittest.TestCase):
    """讀不到＝不知道，不是 0。"""

    def test_every_broken_answer_raises(self):
        rows = [raw(i, "failure") for i in range(1, 151)]
        cases = {
            "第二頁失敗": {"break_page": 2},
            "401": {"bad_body": (1, "", "HTTP 401")},
            "429": {"bad_body": (1, "", "HTTP 429 rate limit")},
            "壞 JSON": {"bad_body": (0, "<html>", "")},
            "空陣列但總數不為 0": {"bad_body": (0, '{"total_count":150,"workflow_runs":[]}', "")},
            "沒有 total_count": {"bad_body": (0, '{"workflow_runs":[]}', "")},
            "不是物件": {"bad_body": (0, "[]", "")},
            "少列幾筆": {"drop_from_list": range(1, 6)},
        }
        for name, kw in cases.items():
            with self.subTest(name), self.assertRaises(ReadError):
                pop.list_runs(FakeGitHub(rows, **kw))

    def test_missing_gh_and_timeouts_raise(self):
        import subprocess
        for exc in (FileNotFoundError("gh"), subprocess.TimeoutExpired("gh", 60)):
            def boom(_argv, exc=exc):
                raise exc
            with self.subTest(type(exc).__name__), self.assertRaises(ReadError):
                pop.list_runs(boom)

    def test_a_row_without_status_or_time_raises(self):
        for key in ("status", "created_at", "id"):
            row = raw(1, "failure")
            row[key] = None
            with self.subTest(key), self.assertRaises(ReadError):
                pop.list_runs(FakeGitHub([row]))


class ReconcileTest(unittest.TestCase):
    ROWS = (raw(1, "failure"), raw(2, "cancelled"), raw(3, "skipped"), raw(4),
            raw(5, status="queued"))

    def test_equal_numbers_are_trusted_and_show_both_sides(self):
        runs, trust = pop.fetch(FakeGitHub(list(self.ROWS)))
        self.assertTrue(trust.ok, trust.reason)
        self.assertEqual(len(runs), 5)
        self.assertEqual(dict(trust.listed), {"failure": 1, "cancelled": 1, "skipped": 1})
        self.assertEqual({k: v for k, v in trust.github if v}, dict(trust.listed))

    def test_any_single_difference_is_untrusted(self):
        for conclusion in ("failure", "cancelled", "skipped", "timed_out"):
            for shift in (1, -1):
                if conclusion == "timed_out" and shift < 0:
                    continue
                gh = FakeGitHub(list(self.ROWS), count_shift={conclusion: shift})
                with self.subTest(conclusion, shift=shift):
                    trust = pop.fetch(gh)[1]
                    self.assertFalse(trust.ok)
                    self.assertIn(conclusion, trust.reason)

    def test_a_conclusion_github_cannot_count_is_untrusted(self):
        """GitHub 對不認得的 status 回 0 不報錯；清單裡出現就不能當作對得上。"""
        for odd in ("startup_failure", "brand_new"):
            gh = FakeGitHub([raw(1, odd)])
            runs = pop.list_runs(gh)
            self.assertEqual(len(pop.nongreen(runs)), 1)
            counts = dict.fromkeys(NONGREEN, 0)
            self.assertFalse(pop.reconcile(runs, counts, 1).ok, odd)

    def test_missing_count_or_wrong_total_is_untrusted(self):
        runs = pop.list_runs(FakeGitHub(list(self.ROWS)))
        good = Counter({c: 0 for c in NONGREEN})
        good.update({"failure": 1, "cancelled": 1, "skipped": 1})
        self.assertTrue(pop.reconcile(runs, dict(good), 5).ok)
        self.assertFalse(pop.reconcile(runs, dict(good), 6).ok)
        for name in NONGREEN:
            self.assertFalse(pop.reconcile(
                runs, {k: v for k, v in good.items() if k != name}, 5).ok, name)

    def test_jitter_is_absorbed_but_a_lasting_gap_is_not(self):
        for heal, rounds in ((1, 2), (2, 3)):  # 補讀最新頁就對上／整輪重取才對上
            jitter = FakeGitHub(list(self.ROWS), count_shift={"failure": 1}, heal_after=heal)
            self.assertTrue(pop.fetch(jitter)[1].ok)
            self.assertEqual(jitter.rounds, rounds)
        lasting = FakeGitHub(list(self.ROWS), count_shift={"failure": 1})
        self.assertFalse(pop.fetch(lasting)[1].ok)
        self.assertEqual(lasting.rounds, 3)

    def test_a_run_finishing_between_the_two_queries_is_picked_up(self):
        gh = FakeGitHub([raw(1, "failure"), raw(2, status="in_progress")])
        runs = pop.list_runs(gh)
        gh.rows[1] = raw(2, "failure")
        with mock.patch.object(pop, "list_runs", return_value=runs) as full:
            got, trust = pop.fetch(gh)
        self.assertTrue(trust.ok, trust.reason)
        self.assertEqual((len(pop.nongreen(got)), full.call_count), (2, 1))


class CountCapTest(unittest.TestCase):
    def test_a_capped_count_is_replaced_by_monthly_windows(self):
        rows = [raw(i, "failure", age=timedelta(days=i % 75)) for i in range(1, 2701)]
        gh = FakeGitHub(rows, cap=2500)
        self.assertEqual(pop.count_by_conclusion(gh)["failure"], 2700)
        self.assertTrue(any("created=" in p for p in gh.calls))

    def test_a_window_that_is_still_capped_raises(self):
        rows = [raw(i, "failure") for i in range(1, 2602)]
        with self.assertRaises(ReadError):
            pop.count_by_conclusion(FakeGitHub(rows, cap=2500))

    def test_windows_cover_every_day_once(self):
        lo, hi = datetime(2026, 1, 31, tzinfo=UTC), datetime(2026, 12, 23, tzinfo=UTC)
        spans = [w.split("..") for w in pop._month_windows(lo, hi)]
        self.assertEqual((spans[0][0], spans[-1][1]), ("2026-01-01", "2026-12-31"))
        for (_a, end), (start, _b) in zip(spans, spans[1:], strict=False):
            gap = datetime.fromisoformat(start) - datetime.fromisoformat(end)
            self.assertEqual(gap, timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
