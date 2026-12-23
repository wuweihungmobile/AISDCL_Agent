"""本機端：獨立對帳、簡報行、完成閘、派修（REQ-AP-CI-46／48；APD §21.12 四、七）。

受測：`tools/lib/ciwait/local.py`。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import NOW, B, FakeGitHub, board, fact, item  # noqa: E402

from lib.ciwait import local as L  # noqa: E402
from lib.ciwait import population  # noqa: E402
from lib.ciwait.model import NONGREEN, ReadError, State  # noqa: E402

_REPO = _HERE.parents[1]


class _Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ciboard_local_test_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)


class TestCheck(_Env):
    def setup_github(self, items, runs, at=None):
        """看板放 `items`；GitHub 端事實是 `runs`（計數由它算）。"""
        gh = FakeGitHub()
        self.assertTrue(B.save(board(items, at=at), gh))
        counts = dict.fromkeys(NONGREEN, 0)
        for r in runs:
            if r.status == "completed" and r.conclusion != "success":
                counts[r.conclusion] += 1
        self.patch(population, "count_by_conclusion", lambda _run: counts)
        self.patch(population, "list_runs", lambda _run: list(runs))
        return gh

    def test_match_is_rc0(self):
        gh = self.setup_github([item(1), item(2, conclusion="skipped")],
                               [fact(1), fact(2, "skipped")])
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 0, line)
        self.assertTrue(line.startswith("CI_BOARD_CHECK=ok "), line)

    def test_board_missing_one_is_rc1(self):
        """AC-CI-48a／MU-CI-66：看板被竄改少一筆 ⇒ rc 1 且點名。"""
        gh = self.setup_github([item(1)], [fact(1), fact(2, "cancelled")])
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 1, line)
        self.assertIn("missing=2", line)

    def test_board_has_extra_old_item_is_rc1(self):
        gh = self.setup_github([item(1), item(2)], [fact(1)])
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 1, line)
        self.assertIn("extra=2", line)

    def test_changes_after_the_board_are_not_a_mismatch(self):
        newer = fact(2, updated=NOW - timedelta(minutes=1))
        gh = self.setup_github([item(1)], [fact(1), newer])
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 0, line)

    def test_counts_disagree_with_list_is_unknown(self):
        gh = self.setup_github([item(1)], [fact(1)])
        self.patch(population, "count_by_conclusion", lambda _r: {"failure": 5})
        self.assertEqual(L.check(gh, NOW)[0], 3)

    def test_stale_board_is_rc1(self):
        gh = self.setup_github([item(1)], [fact(1)], at=NOW - timedelta(hours=7))
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 1, line)
        self.assertIn("stale", line)

    def test_unreadable_is_rc3(self):
        """MU-CI-65／C5-N2：看板讀不到、不存在、不可信、計數查不到 ⇒ rc 3。"""
        gh = FakeGitHub()
        self.assertEqual(L.check(gh, NOW)[0], 3, "看板不存在")
        gh.fail = "git/ref"
        self.assertEqual(L.check(gh, NOW)[0], 3, "讀失敗")
        gh = FakeGitHub()
        B.save(board([], ok=False, reason="x"), gh)
        self.assertEqual(L.check(gh, NOW)[0], 3, "看板本身不可信")
        gh = self.setup_github([], [])

        def boom(_run):
            raise ReadError("429")
        self.patch(population, "count_by_conclusion", boom)
        rc, line = L.check(gh, NOW)
        self.assertEqual(rc, 3)
        self.assertTrue(line.startswith("CI_BOARD_CHECK=unknown "), line)


class TestBriefAndGate(_Env):
    def checked(self, items, at=None, now=NOW, runs=None):
        gh = FakeGitHub()
        B.save(board(items, at=at), gh)
        runs = [i.run for i in items] if runs is None else runs
        counts = dict.fromkeys(NONGREEN, 0)
        for r in runs:
            counts[r.conclusion] += 1
        self.patch(population, "count_by_conclusion", lambda _r: counts)
        self.patch(population, "list_runs", lambda _r: runs)
        return gh, L.check(gh, now)

    def ts(self, after_min=0):
        return (NOW + timedelta(minutes=after_min)).timestamp()

    def test_brief_is_the_same_line_as_cli(self):
        items = [item(1, state=State.FIXING, owner="issue#3")]
        gh, _ = self.checked(items)
        self.assertEqual(L.brief_line(now=self.ts()), B.summary_line(B.load(gh), NOW))

    def test_no_cache_says_unreadable_never_clean(self):
        line = L.brief_line(now=self.ts())
        self.assertTrue(line.startswith("CI_BOARD=unknown "), line)
        self.assertIn("讀不到", line)

    def test_stale_board_is_said_out_loud(self):
        """看板超過 6 小時沒更新 ⇒ 簡報明說過期。"""
        self.checked([item(1)])
        line = L.brief_line(now=self.ts(after_min=7 * 60))
        self.assertIn("看板已過期", line)

    def test_failed_refresh_keeps_last_list_and_marks_unreadable(self):
        gh, _ = self.checked([item(1)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        line = L.brief_line(now=self.ts())
        self.assertIn("nongreen=1", line)
        self.assertIn("讀不到", line)

    def test_mismatch_shows_in_brief_and_gate(self):
        self.checked([item(1)], runs=[fact(1), fact(2)])
        self.assertIn("對帳不符", L.brief_line(now=self.ts()))
        self.assertIn("missing=2", L.gate_reason(self.ts()))

    def test_gate_blocks_on_overdue_master_item_not_backlog(self):
        self.checked([item(1, first_h=5), item(2, first_h=500, backlog=True)])
        reason = L.gate_reason(self.ts())
        self.assertIn("1 筆", reason)
        self.checked([item(2, first_h=500, backlog=True)])
        self.assertEqual(L.gate_reason(self.ts()), "")

    def test_gate_ignores_old_cache(self):
        self.checked([item(1, first_h=5)])
        self.assertEqual(L.gate_reason(self.ts(after_min=61)), "")

    def test_stale_cache_spawns_one_background_check(self):
        calls = []
        self.patch(L.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        self.patch(L, "_may_spawn", lambda: True)
        L.brief_line(now=self.ts())
        L.brief_line(now=self.ts(after_min=1))
        self.assertEqual([a[-1] for a in calls], ["--board-check"])

    def test_tests_never_spawn(self):
        calls = []
        self.patch(L.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        L.brief_line(now=self.ts())
        self.assertEqual(calls, [])


class _Oir:
    """openitems CLI 的替身。"""

    def __init__(self, gh, rows=()):
        self.gh, self.rows, self.verbs, self.drive_rc = gh, list(rows), [], 0

    def __call__(self, argv):
        if argv[0] == "gh":
            return self.gh(argv)
        verb = argv[4]
        self.verbs.append(argv[4:])
        if verb == "list":
            return 0, json.dumps(self.rows, indent=1) + "\nOPENITEMS_LIST=n=1\n", ""
        if verb == "open":
            n = len(self.rows) + 1
            self.rows.append({"id": f"OI-{n}", "state": "open", "undriven": True,
                              "source": argv[argv.index("--source") + 1]})
            return 0, f"open OI-{n}\n", ""
        if self.drive_rc == 0:
            for row in self.rows:
                if row["id"] == argv[5]:
                    row.update(state="driven", undriven=False)
        return self.drive_rc, "", "boom"


class TestDispatch(_Env):
    def gh(self, *comments, number=1):
        gh = FakeGitHub()
        gh.issues = [{"number": n, "state": "OPEN", "title": "g", "comments": []}
                     for n in range(1, number + 1)]
        gh.issues[0]["comments"] = [{"body": c} for c in comments]
        return gh

    def fixing(self, rid=1, issue=1, first_h=3.0):
        return item(rid, state=State.FIXING, owner=f"issue#{issue}", issue=issue,
                    first_h=first_h)

    def go(self, items, oir, now=NOW, **kw):
        return L.dispatch(board(items, **kw), root=self.tmp, run=oir, now=now)

    def claim(self, hours):
        return f"ci-claim: sid:abc until {(NOW + timedelta(hours=hours)).isoformat()}"

    def test_unclaimed_group_is_opened_once_per_issue_and_driven(self):
        oir = _Oir(self.gh(number=2))
        items = [self.fixing(1), self.fixing(2), self.fixing(3, issue=2)]
        self.assertEqual(self.go(items, oir), ["OI-1", "OI-2"])
        self.assertEqual(self.go(items, oir), [], "冪等鍵＝Issue 編號")
        opened = [v for v in oir.verbs if v[0] == "open"]
        check = json.loads(opened[0][opened[0].index("--check") + 1])
        self.assertEqual(check, {"argv": ["python", "tools/ci_wait.py", "--group-status", "1"],
                                 "pass": "rc0"})
        self.assertEqual(opened[0][opened[0].index("--kind") + 1], "auto")
        self.assertEqual([v[1] for v in oir.verbs if v[0] == "drive"], ["OI-1", "OI-2"])

    def test_live_claim_blocks_expired_claim_does_not(self):
        """MU-CI-72／AC-CI-46b：有效認領不派；過期即視為無人。"""
        oir = _Oir(self.gh(self.claim(1)))
        self.assertEqual(self.go([self.fixing()], oir), [])
        self.assertEqual(self.go([self.fixing()], oir, now=NOW + timedelta(hours=2)), ["OI-1"])

    def test_unparsable_claim_is_nobody(self):
        oir = _Oir(self.gh("ci-claim: me until soon"))
        self.assertEqual(self.go([self.fixing()], oir), ["OI-1"])

    def test_young_group_and_non_fixing_wait(self):
        oir = _Oir(self.gh())
        items = [self.fixing(first_h=1.5), item(2, state=State.TRIAGE, issue=1),
                 item(3, state=State.FIXING, issue=0)]
        self.assertEqual(self.go(items, oir), [])

    def test_opened_but_undriven_is_redriven_escalated_is_left(self):
        src = L.source_of(1)
        oir = _Oir(self.gh(), [{"id": "OI-9", "source": src, "state": "open", "undriven": True}])
        self.assertEqual(self.go([self.fixing()], oir), ["OI-9"])
        oir.rows[0].update(state="escalated", undriven=False)
        self.assertEqual(self.go([self.fixing()], oir), [])

    def test_closed_item_with_group_still_fixing_is_reopened(self):
        src = L.source_of(1)
        oir = _Oir(self.gh(), [{"id": "OI-9", "source": src, "state": "closed",
                                "undriven": False}])
        self.assertEqual(self.go([self.fixing()], oir), ["OI-2"])

    def test_failures_are_loud(self):
        oir = _Oir(self.gh())
        with self.assertRaises(ReadError):
            self.go([self.fixing()], oir, ok=False)
        oir.gh.fail = "issue view"
        with self.assertRaises(ReadError):
            self.go([self.fixing()], oir)
        oir = _Oir(self.gh())
        oir.drive_rc = 3
        with self.assertRaises(RuntimeError):
            self.go([self.fixing()], oir)

    def test_real_openitems_cli_accepts_the_item(self):
        """真 CLI（沙盒根）收得下這個 open；`drive` 攔掉，不登記排程。"""
        rel = Path("docs/06_quality/OpenItems_Protocol/params.json")
        (self.tmp / rel).parent.mkdir(parents=True)
        shutil.copy(_REPO / rel, self.tmp / rel)
        gh, driven = self.gh(), []

        def run(argv):
            if argv[0] == "gh":
                return gh(argv)
            if argv[4] == "drive":
                driven.append(argv[5])
                return 0, "", ""
            p = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                               timeout=120, check=False)
            return p.returncode, p.stdout, p.stderr
        first = self.go([self.fixing()], run)
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0].startswith("OI-"), first)
        self.assertEqual(driven, first)
        self.assertEqual(self.go([self.fixing()], run), first, "仍 undriven ⇒ 重掛同一項、不新開")


if __name__ == "__main__":
    unittest.main()
