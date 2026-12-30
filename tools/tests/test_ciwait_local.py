"""本機端：獨立對帳、簡報行、完成閘、派修（REQ-AP-CI-46／48；APD §21.12 四、七）。

受測：`tools/lib/ciwait/local.py`。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_board import NOW, B, FakeGitHub, board, fact, item  # noqa: E402

from lib.ciwait import local as L  # noqa: E402
from lib.ciwait import population, stopgate  # noqa: E402
from lib.ciwait.model import NONGREEN, FixProof, ReadError, State  # noqa: E402

_REPO = _HERE.parents[1]


class _Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ciboard_local_test_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.tmp),
                                             "CLAUDE_CODE_SESSION_ID": ""})
        patch.start()
        self.addCleanup(patch.stop)
        self.patch(stopgate, "ROOT", self.tmp)  # 主工作樹與否由各測試自己決定

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def live(self, runs):
        """守衛自己向 GitHub 讀的即時非綠清單。"""
        self.patch(population, "recent_nongreen",
                   lambda _r, _since: [f for f in population.nongreen(list(runs))])
        self.patch(population, "one_run",
                   lambda rid, _r: next((f for f in runs if f.id == rid), None))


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
        self.patch(population, "_page", lambda n, _run: (len(runs), list(runs) if n == 1 else []))
        self.live(runs)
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
        gh = self.setup_github([item(1)], [fact(1)],
                               at=NOW - timedelta(hours=L.STALE_HOURS + 1))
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
        self.patch(population, "_page", lambda n, _r: (len(runs), list(runs) if n == 1 else []))
        self.live(runs)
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
        """看板超過 14 小時沒更新 ⇒ 簡報明說過期。"""
        self.checked([item(1)])
        line = L.brief_line(now=self.ts(after_min=(L.STALE_HOURS + 1) * 60))
        self.assertIn("看板已過期", line)

    def test_failed_refresh_keeps_last_list_and_marks_unreadable(self):
        gh, _ = self.checked([item(1)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        line = L.brief_line(now=self.ts())
        self.assertIn("nongreen=1", line)
        self.assertIn("讀不到", line)

    def test_numbers_that_are_not_current_are_never_printed_as_ok(self):
        """簡報那行是主控唯一一眼看到的結論：本機太久沒查（看板時戳再新也一樣），或最近一次讀不到，
        上一份的 `ok` 不代表現在沒有紅——印成 ok 就沒有人會去查。"""
        gh, _ = self.checked([])
        self.assertTrue(L.brief_line(now=self.ts()).startswith("CI_BOARD=ok "))
        late = self.ts(after_min=stopgate.CACHE_FRESH_MIN + 1)  # 看板本身還沒到過期時數
        offline = L.brief_line(now=late)
        self.assertNotIn("看板已過期", offline)
        self.assertTrue(offline.startswith("CI_BOARD=unknown "), offline)
        gh.fail = "git/ref"
        L.check(gh, NOW)
        unread = L.brief_line(now=self.ts())
        self.assertTrue(unread.startswith("CI_BOARD=unknown "), unread)

    def test_mismatch_shows_in_brief_and_gate(self):
        self.checked([item(1)], runs=[fact(1), fact(2)])
        self.assertIn("對帳不符", L.brief_line(now=self.ts()))
        self.assertIn("missing=2", L.gate_reason(self.ts()))

    def test_a_red_without_a_reason_blocks_whoever_owns_it(self):
        """QA S2 P1-2：立了單、等掌舵者、修失敗都照催；歷史項過 72 小時也要有理由。"""
        for state, owner in ((State.TRIAGE, "master"), (State.FIXING, "issue#3"),
                             (State.BLOCKED, "helmsman")):
            self.checked([item(1, state=state, owner=owner, issue=3)])
            for minute in (0, 1):
                self.assertIn("run 1（", L.gate_reason(self.ts(minute)), (state, owner))
        self.checked([item(1, first_h=1.5), item(2, first_h=71, backlog=True)])
        self.assertEqual(L.gate_reason(self.ts()), "", "還在寬限內")
        self.checked([item(2, first_h=73, backlog=True)])
        self.assertIn("run 2（", L.gate_reason(self.ts()))

    def woken(self, probe):
        with mock.patch.object(L.time, "time", return_value=self.ts(1)):
            text = probe()
            if text:
                probe.settle()
        return bool(text)

    def test_watch_wakes_for_each_new_red_even_beyond_the_listed_five(self):
        """獨立 QA s47 P2：推回文字只列 5 筆，第 7 筆沒列出來也要叫；清單遞補不是新紅。"""
        probe, last = L.BoardProbe(), item(7, first_h=5)
        six = [item(n, first_h=5) for n in range(1, 7)]
        again = replace(last, run=replace(last.run, attempt=last.run.attempt + 1))
        for items, wakes, why in ((six, True, "第一次"), (six, False, "同一批"),
                                  ([*six, last], True, "6+1"),
                                  ([*six[1:], last], False, "清單遞補"),
                                  ([*six[1:], again], True, "重跑後又紅")):
            self.checked(items)
            self.assertEqual(self.woken(probe), wakes, why)

    def test_watch_wakes_when_the_board_misses_another_run(self):
        """看板漏了一筆、那筆還在寬限內（不在擋著的清單裡）：換一筆就是新的事。"""
        probe = L.BoardProbe()
        for run, wakes in ((8, True), (8, False), (9, True)):
            stopgate.write_json(L.CACHE_FILE, {
                "at": self.ts(), "rc": 1, "check": f"CI_BOARD_CHECK=mismatch missing={run}",
                "red_gate": {"rc": 0, "work": [], "ids": []}})
            self.assertEqual(self.woken(probe), wakes, run)

    def test_an_expired_cache_is_said_and_still_shows_the_last_reds(self):
        """過期不得無聲放行：先叫刷新、印原因與出口。"""
        self.checked([item(1, first_h=5)])
        calls = []
        self.patch(stopgate.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        self.patch(stopgate, "may_spawn", lambda: True)
        reason = L.gate_reason(self.ts(after_min=61))
        self.assertEqual([a[-1] for a in calls], ["--board-check"])
        for word in ("快取過期", "--board-check", "run 1（"):
            self.assertIn(word, reason)

    def test_a_missing_or_broken_cache_is_never_silent(self):
        self.checked([item(1, first_h=1)])
        cache = self.tmp / L.CACHE_FILE
        good = cache.read_text(encoding="utf-8")
        old = {k: v for k, v in json.loads(good).items() if k != "red_gate"}
        for broken in (None, "{not json", '{"at": "x", "rc": 0}', json.dumps(old),
                       f'{{"at": {self.ts()}, "rc": 0, "red_gate": {{"rc": "0", "work": []}}}}'):
            with self.subTest(broken=broken):
                (self.tmp / L.GATE_FILE).unlink(missing_ok=True)
                if broken is None:
                    cache.unlink()
                else:
                    cache.write_text(broken, encoding="utf-8")
                self.assertIn("缺席或壞掉", L.gate_reason(self.ts()))
                self.assertIn("CI_BOARD=", L.brief_line(now=self.ts()))

    def test_an_untrusted_board_is_not_silent(self):
        gh, _ = self.checked([item(1)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        self.assertIn("讀不到或不可信", L.gate_reason(self.ts()))

    def test_a_guard_never_switched_on_is_said_not_passed(self):
        """QA S2 P1-4：開關沒開、換新機器都不得無聲；同因兩小時內改成看得見的一行。"""
        first = L.stop_gate(self.ts())
        self.assertIn("這台機器還沒有看板快取", first.block)
        self.assertEqual(L.check(FakeGitHub(), NOW)[0], 3)
        said = L.stop_gate(self.ts(1))
        self.assertIn("看板不存在", said.block)
        again = L.stop_gate(self.ts(2))
        self.assertEqual(again.block, "")
        self.assertIn("判不出", again.note)
        rows = [json.loads(x) for x in (self.tmp / stopgate.TRACE_FILE).read_text(
            encoding="utf-8").splitlines()]
        self.assertEqual([r["event"] for r in rows], ["block", "block", "note"])

    def test_stale_cache_spawns_one_background_check(self):
        calls = []
        self.patch(stopgate.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        self.patch(stopgate, "may_spawn", lambda: True)
        L.brief_line(now=self.ts())
        L.brief_line(now=self.ts(after_min=1))
        self.assertEqual([a[-1] for a in calls], ["--board-check"])

    def test_a_stalled_guard_is_not_reported_ok(self):
        """QA 3 之 P2-2：看板停住後出現的新紅，一個排程週期內簡報也不得說 ok。"""
        runs = [fact(1), fact(2, updated=NOW)]
        _gh, (rc, line) = self.checked([item(1)], runs=runs, now=NOW + timedelta(minutes=5))
        self.assertEqual(rc, 0, line)
        brief = L.brief_line(now=self.ts(5))
        self.assertNotIn("CI_BOARD=ok", brief)
        self.assertIn("未入板", brief)
        later = L.UNLISTED_GRACE_MIN + 10
        _gh, (rc, line) = self.checked([item(1)], runs=runs,
                                       now=NOW + timedelta(minutes=later))
        self.assertEqual(rc, 1, line)
        self.assertIn("unlisted=2", line)
        self.assertIn("unlisted=2", L.gate_reason(self.ts(later)))

    def spawns(self):
        calls = []
        self.patch(stopgate.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        self.patch(stopgate, "may_spawn", lambda: True)
        return calls

    def test_an_expired_cache_pushes_once_then_only_speaks(self):
        self.checked([item(1, first_h=0.5)])
        calls = self.spawns()
        self.assertIn("快取過期", L.stop_gate(self.ts(61)).block)
        self.assertEqual([a[-1] for a in calls], ["--board-check"])
        for minute in (62, 100, 180):
            got = L.stop_gate(self.ts(minute))
            self.assertEqual(got.block, "", minute)
            self.assertIn("快取過期", got.note, minute)
        self.assertIn("快取過期", L.stop_gate(self.ts(182)).block)

    def test_two_reasons_taking_turns_do_not_push_every_time(self):
        gh, _ = self.checked([item(1, first_h=0.5)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        self.assertNotEqual(L.gate_reason(self.ts()), "")
        (self.tmp / L.CACHE_FILE).unlink()
        self.assertNotEqual(L.gate_reason(self.ts(1)), "")
        L.check(gh, NOW + timedelta(minutes=2))
        self.assertEqual(L.gate_reason(self.ts(2)), "", "同一原因兩小時內推過")

    def test_what_is_stuck_on_this_machine_is_named(self):
        self.checked([item(1, first_h=0.5)])
        stopgate.write_cache(facts=["本機 main 有 3 筆沒推上 GitHub"])
        got = L.stop_gate(self.ts())
        self.assertEqual(got.block, "")
        self.assertIn("3 筆沒推", got.note)
        self.checked([item(1, first_h=5)])
        stopgate.write_cache(facts=["本機 main 有 3 筆沒推上 GitHub"])
        self.assertIn("3 筆沒推", L.stop_gate(self.ts()).block)

    def test_a_refresh_that_cannot_start_is_said_at_once(self):
        self.checked([item(1, first_h=0.5)])
        self.spawns()

        def boom(_argv, **_kw):
            raise OSError("no")
        self.patch(stopgate.subprocess, "Popen", boom)
        self.assertIn("起不來", L.gate_reason(self.ts(after_min=61)))

    def test_the_same_unreadable_reason_is_pushed_once_in_two_hours(self):
        """gh 不可用：同一原因 2 小時一次；原因變了、或滿 2 小時才再推。"""
        gh, _ = self.checked([item(1, first_h=0.5)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        self.assertIn("讀不到或不可信", L.gate_reason(self.ts()))
        self.assertEqual(L.gate_reason(self.ts(after_min=1)), "")
        L.check(gh, NOW + timedelta(minutes=110))
        self.assertEqual(L.gate_reason(self.ts(after_min=111)), "")
        self.assertIn("讀不到或不可信", L.gate_reason(self.ts(after_min=121)))
        L.check(FakeGitHub(), NOW + timedelta(minutes=122))  # 原因變成「看板不存在」
        self.assertIn("看板不存在", L.gate_reason(self.ts(after_min=123)))

    def test_real_work_is_pushed_every_time_and_a_probe_does_not_use_up_the_push(self):
        gh, _ = self.checked([item(1, first_h=5)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        for minute in (0, 1, 2):
            self.assertIn("run 1（", L.gate_reason(self.ts(after_min=minute)))
        gh, _ = self.checked([item(1, first_h=0.5)])
        gh.fail = "git/ref"
        L.check(gh, NOW)
        self.assertNotEqual(L.gate_reason(self.ts(), remember=False), "")
        self.assertNotEqual(L.gate_reason(self.ts()), "")

    def test_tests_never_spawn(self):
        calls = []
        self.patch(stopgate.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        L.brief_line(now=self.ts())
        self.assertEqual(calls, [])


class _Oir:
    """openitems CLI 的替身。"""

    def __init__(self, gh, rows=()):
        self.gh, self.rows, self.verbs, self.open_rc = gh, list(rows), [], 0

    def __call__(self, argv):
        if argv[0] == "gh":
            return self.gh(argv)
        verb = argv[4]
        self.verbs.append(argv[4:])
        if verb == "list":
            return 0, json.dumps(self.rows, indent=1) + "\nOPENITEMS_LIST=n=1\n", ""
        if verb == "open":
            if self.open_rc:
                return self.open_rc, "", "boom"
            n = len(self.rows) + 1
            self.rows.append({"id": f"OI-{n}", "state": "queued",
                              "source": argv[argv.index("--source") + 1]})
            return 0, f"open OI-{n}\n", ""
        if verb == "close":
            next(r for r in self.rows if r["id"] == argv[5])["state"] = "closed"
        return 0, "", ""


class TestRedReachesTheMaster(_Env):
    """缺陷群搬進主控積壓、簡報看板行：拿掉任一段接線都要紅（獨立 QA 突變 M6／M7／M10）。"""

    def test_the_background_check_files_the_group_into_the_backlog(self):
        import unattended_authz  # noqa: PLC0415

        from lib.ciwait import localfacts  # noqa: PLC0415

        (self.tmp / "root" / ".git").mkdir(parents=True)
        self.patch(unattended_authz, "headless_autostart_refusal", lambda: "門關著")
        self.patch(localfacts.repair, "schedule", lambda *_a: (1, "none"))
        gh = FakeGitHub()
        B.save(board([item(1, state=State.FIXING, owner="issue#1", issue=1, first_h=3)]), gh)
        oir = _Oir(gh)
        with mock.patch.dict(os.environ, {"AUTOSDD_AUTOPILOT_HOME": str(self.tmp)}):
            got = localfacts.collect(self.tmp / "root", NOW, object(), oir)
        self.assertEqual(got, [])
        self.assertIn("open", [v[0] for v in oir.verbs])

    def test_board_check_cli_hands_the_local_facts_to_the_cache(self):
        import ci_wait  # noqa: PLC0415
        from lib.ciwait import ghio, localfacts  # noqa: PLC0415

        roots = []
        self.patch(ghio, "default_runner", FakeGitHub())
        self.patch(stopgate, "may_spawn", lambda: True)
        self.patch(localfacts, "collect", lambda root, *_a: roots.append(root) or ["FACT"])
        with contextlib.redirect_stdout(io.StringIO()):
            ci_wait.main(["--board-check"])
        self.assertEqual(roots, [_REPO])
        self.assertEqual(stopgate.read_json(L.CACHE_FILE).get("facts"), ["FACT"])

    def test_the_session_brief_carries_the_board_line(self):
        from lib import session_brief_oi  # noqa: PLC0415

        self.assertEqual(session_brief_oi.ci_red_note("t", line=lambda: "X"), " X")
        self.patch(L, "is_real_session", lambda _t: True)
        self.patch(L, "brief_line", lambda: "Y")
        self.assertEqual(session_brief_oi.ci_red_note("t"), " Y")


class TestNothingGoesQuiet(_Env):
    """離線回來、快要掉出視窗、排不到機器、worktree 佔走快取：都要出聲（OI-20261209-006）。"""

    def checked(self, items, now=NOW):
        gh = FakeGitHub()
        B.save(board(items, at=now), gh)
        runs = [i.run for i in items]
        counts = dict.fromkeys(NONGREEN, 0)
        for r in runs:
            if r.status == "completed":
                counts[r.conclusion] += 1
        self.patch(population, "count_by_conclusion", lambda _r: counts)
        self.patch(population, "list_runs", lambda _r: runs)
        self.patch(population, "_page", lambda n, _r: (len(runs), list(runs) if n == 1 else []))
        self.live(runs)
        L.check(gh, now)

    def spawns(self):
        calls = []
        self.patch(stopgate.subprocess, "Popen", lambda argv, **kw: calls.append(argv))
        self.patch(stopgate, "may_spawn", lambda: True)
        return calls

    def test_back_from_offline_says_unknown_and_the_next_stop_lists_the_new_red(self):
        self.checked([])
        calls = self.spawns()
        later = NOW + timedelta(days=3)
        brief = L.brief_line(now=later.timestamp())
        self.assertNotIn("CI_BOARD=ok", brief)
        for word in ("離線 72 小時", "新紅還沒查", "背景正在查", "--board"):
            self.assertIn(word, brief)
        self.assertEqual([a[-1] for a in calls], ["--board-check"])
        self.checked([item(1, first_h=-48)], now=later)  # 派出去的那一支查完了
        self.assertIn("run 1（", L.stop_gate(later.timestamp()).block)

    def test_a_red_about_to_leave_the_window_is_named_every_time(self):
        old = item(7, state=State.FIXING, owner="issue#1", issue=1, first_h=0.5)
        old = replace(old, run=replace(old.run, created_at=NOW - timedelta(days=26)))
        self.checked([old])
        for _ in range(2):
            self.assertIn("逾 25 天", L.brief_line(now=NOW.timestamp()))
            got = L.stop_gate(NOW.timestamp())
            self.assertIn("逾 25 天", got.block + got.note)

    def test_a_worktree_check_does_not_stand_in_for_the_main_tree(self):
        self.checked([item(1, first_h=0.5)])
        calls = self.spawns()
        (self.tmp / ".git").mkdir()  # 主工作樹；快取剛由別棵樹寫好
        L.stop_gate(NOW.timestamp())
        self.assertEqual([a[-1] for a in calls], ["--board-check"])
        stopgate.write_cache(synced=NOW.timestamp())
        (self.tmp / stopgate.MARK_FILE).unlink()
        L.stop_gate(NOW.timestamp())
        L.brief_line(now=NOW.timestamp())
        self.assertEqual(len(calls), 1)

    def test_a_group_with_no_machine_gets_an_owner(self):
        held = item(1, state=State.RERUN, owner="guard", issue=15, first_h=30)
        held = replace(held, evidence=replace(held.evidence, category="cloud-capacity"))
        oir = _Oir(FakeGitHub())
        L._sync_backlog(board([held]), self.tmp, oir, NOW, [])
        opened = next(v for v in oir.verbs if v[0] == "open")
        self.assertIn("排不到機器", opened[opened.index("--title") + 1])


    def test_a_group_still_queuing_within_a_day_is_not_filed(self):
        """剛排不到機器多半自己會排到（守護會重跑）；一排隊就開單，主控積壓會被瞬時雜訊淹掉。"""
        held = item(1, state=State.RERUN, owner="guard", issue=15, first_h=23)
        held = replace(held, evidence=replace(held.evidence, category="cloud-capacity"))
        oir = _Oir(FakeGitHub())
        L._sync_backlog(board([held]), self.tmp, oir, NOW, [])
        self.assertNotIn("open", [v[0] for v in oir.verbs])

    def test_a_closed_red_is_not_named_as_about_to_leave_the_window(self):
        """已修好／已歸檔的紅舊了是正常的；照樣點名，主控每次收工都被催一件做完的事，
        真正快掉出視窗的那筆就淹在裡面。"""
        def old(state):
            row = item(7, state=state)
            return replace(row, run=replace(row.run, created_at=NOW - timedelta(days=26)))

        self.assertIn("逾 25 天", L._aging(board([old(State.FIXING)]), NOW))  # 對照：未結案要點名
        for state in (State.FIXED, State.ARCHIVED):
            self.assertEqual(L._aging(board([old(state)]), NOW), "", state)


class TestSameBatchIsPushedOnce(_Env):
    """收工關不重複推回同一批紅（D7；主控 2 小時內被同樣兩筆推回 7 次）。"""

    def cache(self, *ids, at=NOW):
        stopgate.write_cache(at=at.timestamp(), rc=0, check="CI_BOARD_CHECK=ok", red_gate={
            "rc": 1 if ids else 0, "reason": "", "line": "", "ids": [f"{n}.1" for n in ids],
            "work": [f"run {n}（w，未立單）沒有合理理由：看板沒列到" for n in ids]})

    def stop(self, minute, sid="s1"):
        now = NOW + timedelta(minutes=minute)
        stopgate.write_cache(at=now.timestamp())
        return L.stop_gate(now.timestamp(), session=sid)

    def test_the_same_batch_is_pushed_once_then_only_said(self):
        self.cache(1, 2)
        self.assertIn("run 1（", self.stop(0).block)
        again = self.stop(30)
        self.assertEqual(again.block, "")
        self.assertIn("已推回過", again.note)
        self.cache(1)  # 少了一筆：沒有新的紅
        self.assertEqual(self.stop(40).block, "")

    def test_a_new_red_or_another_session_or_two_hours_pushes_again(self):
        self.cache(1)
        self.assertTrue(self.stop(0).block)
        self.cache(1, 3)
        self.assertIn("run 3（", self.stop(5).block, "有新的紅要重新推回")
        self.assertTrue(self.stop(6, sid="s2").block, "別的 session 第一次照推")
        self.assertEqual(self.stop(7).block, "")
        self.assertTrue(self.stop(5 + stopgate.REWAKE_MIN).block)

    def test_without_a_session_id_it_keeps_pushing_and_asking_takes_nothing(self):
        self.cache(1)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.assertTrue(self.stop(0, sid=None).block and self.stop(1, sid=None).block)
        L.stop_gate((NOW + timedelta(minutes=2)).timestamp(), session="s9", remember=False)
        self.assertTrue(self.stop(3, sid="s9").block, "只問現況不佔掉那一次推回")

    def test_the_session_comes_from_the_environment_when_not_given(self):
        self.cache(1)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "env-sid"}):
            self.assertTrue(self.stop(0, sid=None).block)
            self.assertEqual(self.stop(1, sid=None).block, "")

    def test_the_exit_text_names_the_refresh_command(self):
        self.cache(1)
        self.assertIn("--board-refresh", self.stop(0).block)


class TestDispatch(_Env):
    """守 `tools/lib/ciwait/local.py` 的派修。"""

    def setUp(self):
        super().setUp()
        self.asked = []

        def fake_attempt(board, *, run, now, deps):
            self.asked.append(deps)
            return L.repair.Outcome("interactive_active")
        self.patch(L.repair, "attempt", fake_attempt)

    def fixing(self, rid=1, issue=1, first_h=3.0):
        return item(rid, state=State.FIXING, owner=f"issue#{issue}", issue=issue,
                    first_h=first_h)

    def go(self, items, oir, now=NOW, **kw):
        return L.dispatch(board(items, **kw), root=self.tmp, run=oir, now=now)

    def test_each_group_enters_backlog_once_as_ci_work(self):
        """REQ-AP-CI-53 第 7 點：有人在線時缺陷群要進得了主控積壓（kind=work、CI 類）。"""
        oir = _Oir(FakeGitHub())
        items = [self.fixing(1), self.fixing(2), self.fixing(3, issue=2)]
        self.assertEqual(self.go(items, oir), ["OI-1", "OI-2"])
        self.assertEqual(self.go(items, oir), [], "冪等鍵＝Issue 編號")
        opened = [v for v in oir.verbs if v[0] == "open"][0]
        self.assertEqual(opened[opened.index("--kind") + 1], "work")
        self.assertEqual(opened[opened.index("--scope") + 1], L.SCOPE)
        self.assertNotIn("drive", [v[0] for v in oir.verbs])
        self.assertEqual(len(self.asked), 2, "每趟都要交給修復執行者判定")
        self.assertIsNone(self.asked[0].claude(), "測試環境的預設接縫不得起真 claude")

    def test_young_group_and_non_fixing_wait(self):
        oir = _Oir(FakeGitHub())
        items = [self.fixing(first_h=1.5), item(2, state=State.FIXING, issue=0)]
        self.assertEqual(self.go(items, oir), [])

    def history(self, rid, issue):
        return item(rid, state=State.TRIAGE, owner="master", issue=issue, first_h=300.0,
                    backlog=True)

    def test_history_groups_share_one_item_behind_new_reds(self):
        oir = _Oir(FakeGitHub())
        rows = [self.history(n, n) for n in range(10, 40)] + [self.fixing(1, issue=1)]
        self.assertEqual(len(self.go(rows, oir)), 2, "新紅一筆＋歷史合一筆")
        self.assertEqual(self.go(rows, oir), [])
        opened = [v for v in oir.verbs if v[0] == "open"]
        sources = [v[v.index("--source") + 1] for v in opened]
        self.assertEqual(sources, [L.source_of(1), L.HISTORY_SOURCE])
        history = opened[1]
        self.assertNotEqual(history[history.index("--scope") + 1], L.SCOPE, "不得插在新紅之前")
        self.assertIn("--board-verdict", history[history.index("--title") + 1])
        self.go([item(1, state=State.FIXED, owner="", issue=1)], oir)
        self.assertEqual([r["state"] for r in oir.rows], ["closed", "closed"])

    def proven(self, rid, sha, days, **kw):
        """一支由修復證明收掉的紅（缺陷群 #4）。"""
        row = item(rid, state=State.FIXED, owner="", issue=4, **kw)
        return replace(row, evidence=replace(row.evidence, fix=FixProof("c" * 40, 9, ("job",))),
                       run=replace(row.run, sha=sha * 40, created_at=NOW - timedelta(days=days)))

    def test_the_third_proven_red_in_two_weeks_hangs_one_repeat_item(self):
        """QA 取捨 a①：同群紅了又綠三支提交 ⇒ 另掛「反覆」待查；紅照樣是 FIXED。"""
        oir = _Oir(FakeGitHub())
        two = [self.proven(1, "a", 10), self.proven(2, "b", 5)]
        self.assertEqual(self.go([*two, self.proven(3, "b", 1)], oir), [], "同一支提交不算三支")
        rows = [*two, self.proven(3, "d", 1)]
        self.assertEqual(self.go(rows, oir), ["OI-1"])
        opened = next(v for v in oir.verbs if v[0] == "open")
        self.assertIn("反覆", opened[opened.index("--title") + 1])
        self.assertEqual(opened[opened.index("--scope") + 1], L.SCOPE)
        self.assertEqual(self.go(rows, oir), [], "一群一筆")
        oir.rows[0]["state"] = "closed"
        self.assertEqual(self.go(rows, oir), [], "查過結案後，沒有新的紅不重掛")
        self.assertEqual(self.go([*rows, self.proven(4, "e", 0)], oir), ["OI-2"])
        for quiet in ([self.proven(1, "a", 40), self.proven(2, "b", 30), self.proven(3, "d", 1)],
                      [self.proven(n, s, n, backlog=True) for n, s in enumerate("abd", 1)]):
            self.assertEqual(self.go(quiet, _Oir(FakeGitHub())), [])

    def test_outside_names_cannot_mark_up_the_item_title(self):
        row = self.fixing(1)
        row = replace(row, evidence=replace(row.evidence, group="wf|<!-- x -->|@a`b`"))
        oir = _Oir(FakeGitHub())
        self.go([row], oir)
        opened = next(v for v in oir.verbs if v[0] == "open")
        title = opened[opened.index("--title") + 1]
        for bad in ("<", ">", "`", "@a"):
            self.assertNotIn(bad, title)

    def test_resolved_group_closes_its_item(self):
        oir = _Oir(FakeGitHub(), [{"id": "OI-9", "source": L.source_of(7), "state": "queued"}])
        self.go([item(1, state=State.FIXED, owner="", issue=7)], oir)
        self.assertEqual(oir.rows[0]["state"], "closed")
        self.assertEqual([v[0] for v in oir.verbs], ["list", "close"])

    def test_group_still_open_keeps_its_item(self):
        oir = _Oir(FakeGitHub(), [{"id": "OI-9", "source": L.source_of(1), "state": "queued"}])
        self.assertEqual(self.go([self.fixing(first_h=1.0)], oir), [])
        self.assertEqual(oir.rows[0]["state"], "queued")

    def test_failures_are_loud(self):
        oir = _Oir(FakeGitHub())
        with self.assertRaises(ReadError):
            self.go([self.fixing()], oir, ok=False)
        self.assertEqual(self.asked, [], "不可信看板不得派修")
        oir.open_rc = 3
        with self.assertRaises(ReadError):
            self.go([self.fixing()], oir)

    def test_real_openitems_cli_accepts_work_item_snooze_and_close(self):
        """真 CLI（沙盒根）收得下 open／snooze／close。"""
        rel = Path("docs/06_quality/OpenItems_Protocol/params.json")
        (self.tmp / rel).parent.mkdir(parents=True)
        shutil.copy(_REPO / rel, self.tmp / rel)

        def run(argv):
            if argv[0] == "gh":
                return FakeGitHub()(argv)
            p = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                               timeout=120, check=False)
            return p.returncode, p.stdout, p.stderr
        first = self.go([self.fixing()], run)
        self.assertEqual(len(first), 1)
        hide = self.asked[-1].on_start
        hide(1, datetime.now().astimezone() + timedelta(hours=4))
        ledger = next(self.tmp.rglob("OpenItems_Event_Ledger.jsonl")).read_text(encoding="utf-8")
        self.assertIn('"ev": "snooze"', ledger.replace('"ev":"snooze"', '"ev": "snooze"'))
        self.go([item(1, state=State.FIXED, owner="", issue=1)], run)
        rows = run([sys.executable, str(_REPO / "tools" / "openitems.py"), "--root",
                    str(self.tmp), "list", "--json"])[1]
        self.assertIn('"state": "closed"', rows)


class TestBoardProbe(unittest.TestCase):
    """`watch` 的 `ci_red`：有閘文字才叫醒，同一段叫醒後不重叫。"""

    def test_same_text_wakes_once(self):
        with tempfile.TemporaryDirectory(prefix="ciboard_probe_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}), mock.patch.object(
                L, "gate_reason", return_value="🔴 x"):
            probe = L.BoardProbe()
            self.assertEqual(probe(), "🔴 x")
            self.assertEqual(probe(), "🔴 x", "沒叫醒（沒 settle）下一輪仍要判到")
            probe.settle()
            self.assertIsNone(probe())

    def test_a_red_growing_old_does_not_wake_the_master_again(self):
        """「快掉出視窗」那行隨天數自己冒出來、筆數也會變；拿它當新事件，同一批紅會反覆叫醒
        主控（每次叫醒都是一次冷重寫）。它照樣寫在推回文字裡，只是不當叫醒鍵。"""
        def cache(**extra):
            stopgate.write_json(L.CACHE_FILE, {
                "at": L.time.time(), "rc": 0, **extra,
                "red_gate": {"rc": 1, "work": ["run 11（wf，#1）沒有合理理由：尚未修好"]}})

        with tempfile.TemporaryDirectory(prefix="ciboard_probe_aging_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}), mock.patch.object(L, "brief_line"):
            probe = L.BoardProbe()
            cache()
            self.assertTrue(probe())
            probe.settle()
            cache(aging="逾 25 天仍未結案的紅 1 筆：11")
            self.assertIn("逾 25 天", L.gate_reason(L.time.time(), remember=False))
            self.assertIsNone(probe())

    def test_the_latch_follows_the_red_runs_not_the_wording(self):
        """OI-20261226-001：同三筆紅、只多一句「本機 main 有 N 筆沒推」，7 分鐘內叫醒兩次。"""
        def cache(runs, facts, why="尚未修好"):
            stopgate.write_json(L.CACHE_FILE, {
                "at": L.time.time(), "rc": 0, "facts": facts, "red_gate": {
                    "rc": 1, "work": [f"run {r}（wf，#1）沒有合理理由：{why}" for r in runs]}})

        with tempfile.TemporaryDirectory(prefix="ciboard_probe_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}), mock.patch.object(L, "brief_line"):
            probe = L.BoardProbe()
            cache([11, 22], [])
            self.assertTrue(probe())
            probe.settle()
            for runs, facts, why in (([11, 22], ["main 有 2 筆沒推，最舊 22:48"], "尚未修好"),
                                     ([11, 22], ["main 有 9 筆沒推，最舊 23:10"], "重跑中"),
                                     ([22], [], "尚未修好")):
                cache(runs, facts, why)
                self.assertIsNone(probe(), (runs, facts, why))
            cache([22, 33], [])
            self.assertIn("run 33", probe() or "", "多出新的紅就要再叫")
            for sec, wakes in ((30, True), (31, False)):  # 判不出的原因只差數字＝同一件事
                stopgate.write_json(L.CACHE_FILE, {"at": L.time.time(), "rc": 3, "red_gate": {
                    "rc": 3, "reason": f"查詢逾時 {sec} 秒", "work": []}})
                self.assertEqual(bool(probe()), wakes, sec)
                probe.settle()

    def test_a_stale_cache_waits_for_the_refresh_before_waking(self):
        stale = f"🔴 CI 非綠看板：\n- {L.STALE_HEAD}過期"
        with tempfile.TemporaryDirectory(prefix="ciboard_probe_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}), mock.patch.object(
                L, "gate_reason", return_value=stale), mock.patch.object(L.time, "time") as now:
            probe = L.BoardProbe()
            now.return_value = 1000.0
            self.assertIsNone(probe(), "背景刷新還沒回來就叫醒＝每次過期都叫一次")
            now.return_value = 1000.0 + L.SPAWN_GAP_MIN * 60
            self.assertEqual(probe(), stale, "刷不回來就要叫")

    def test_a_refreshed_cache_restarts_the_stale_wait(self):
        """QA 突變③：刷回來過，下一次過期要重新等，不沿用上一次的起算點。"""
        stale = f"🔴 CI 非綠看板：\n- {L.STALE_HEAD}過期"
        with tempfile.TemporaryDirectory(prefix="ciboard_probe_") as tmp, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": tmp}), mock.patch.object(
                L, "gate_reason", side_effect=[stale, "", stale]), mock.patch.object(
                L.time, "time") as now:
            probe = L.BoardProbe()
            for when in (1000.0, 1100.0, 1000.0 + L.SPAWN_GAP_MIN * 60 + 100):
                now.return_value = when
                self.assertIsNone(probe())


if __name__ == "__main__":
    unittest.main()
