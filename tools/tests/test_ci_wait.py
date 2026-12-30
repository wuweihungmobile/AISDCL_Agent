"""推送後等 CI 工具 `tools/lib/ciwait/core.py` 與入口 `tools/ci_wait.py` 的行為鎖。

立案事故（sid 680d8411，2026-11-14）：手寫輪詢用短 SHA 查 `gh run list` 得 `[]` 且 rc=0，結束條件
永不成立，CI 全綠後主控仍閒置 78 分鐘。本檔每條測試守的是「結束條件由值決定、不由 rc 決定」
與「迴圈自帶截止時間」；外部指令、時鐘、睡眠全部注入，不外呼、不真睡。
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "tests"))

import _ciwait_replay as rp  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import core, failures, once  # noqa: E402

FULL = "43b4b0f9" + "a" * 32
OTHER = "deadbeef" + "b" * 32


class _World:
    """假的外部世界：假時鐘（睡眠推進它）＋可程式化的 git／gh 回應。"""

    def __init__(self, script=None, gh_exc=None):
        self.t = datetime(2026, 11, 14, 20, 52, tzinfo=UTC)
        # 每次 gh 查詢依序回的 runs（list）或 Exception／None＝gh 失敗
        self.script = list(script or [])
        self.gh_exc = gh_exc
        self.gh_calls: list[list[str]] = []
        self.git_calls: list[list[str]] = []
        self.lines: list[str] = []
        self.traces: list[dict] = []

    def now(self):
        return self.t

    def sleep(self, sec):
        self.t += timedelta(seconds=sec)

    def run(self, argv):
        if argv[0] == "git":
            self.git_calls.append(argv)
            return 0, FULL + "\n", ""
        self.gh_calls.append(argv)
        if self.gh_exc:
            raise self.gh_exc
        last = self.script[0] if self.script else []
        step = self.script.pop(0) if len(self.script) > 1 else last
        if step is None:
            return 1, "", "HTTP 401"
        return 0, json.dumps(step), ""

    def wait(self, on_red=None, **kw):
        opts = core.Options(sha=FULL, **kw)
        return core.wait(opts, run=self.run, now=self.now, sleep=self.sleep, emit=self.lines.append,
                         trace=self.traces.append, on_red=on_red)


def r(name, status="completed", conclusion="success", rid=1, sha=FULL):
    return {"databaseId": rid, "workflowName": name, "status": status,
            "conclusion": conclusion, "headSha": sha, "createdAt": "2026-11-14T00:00:00Z"}


class ExitCodeTest(unittest.TestCase):
    def test_four_exit_codes_are_distinct_and_last_line_names_the_verdict(self):
        """四種結果的 rc 互不相同；最後一行恆為 `CI_WAIT_VERDICT=`（呼叫端只讀這一行就夠）。"""
        cases = {
            core.EXIT_PASS: ([[r("a"), r("b")]], "pass"),
            core.EXIT_FAIL: ([[r("a"), r("b", conclusion="failure")]], "fail"),
            core.EXIT_TIMEOUT: ([[r("a"), r("b", "in_progress", None)]], "timeout"),
            core.EXIT_NO_RUNS: ([[]], "no-runs"),
        }
        seen = {}
        for want, (script, verdict) in cases.items():
            w = _World(script)
            rc = w.wait(timeout_min=10, interval_sec=60, grace_min=2)
            seen[rc] = w.lines[-1]
            self.assertEqual(rc, want, verdict)
            want = f"CI_WAIT_VERDICT={verdict} sha={FULL} runs={len(script[0])}"
            self.assertEqual(w.lines[-1], want)
        self.assertEqual(sorted(seen), [0, 1, 2, 3])

    def test_only_a_red_verdict_asks_for_a_board_refresh_before_the_last_line(self):
        """看板只在等到紅燈時補一趟（全綠一次都不派）；末行仍是判決行。"""
        for script, asked in (([[r("a")]], 0), ([[r("a", conclusion="failure")]], 1),
                              ([[r("a", "in_progress", None)]], 0), ([[]], 0)):
            world, seen = _World(script), []
            world.wait(timeout_min=10, grace_min=2, on_red=lambda say: (seen.append(1),
                                                                       say("補看板")))
            self.assertEqual(len(seen), asked, script)
            self.assertTrue(world.lines[-1].startswith("CI_WAIT_VERDICT="), world.lines[-1])
            if asked:
                self.assertIn("補看板", world.lines[-2])

    def test_the_cli_wires_the_refresh_and_never_dispatches_from_tests(self):
        from lib.ciwait import refresh

        got = {}
        with mock.patch.object(core, "wait", lambda _o, **kw: got.update(kw) or 1), \
                mock.patch.object(core, "resolve_sha", lambda *_a: (FULL, "")):
            self.assertEqual(ci_wait.main(["--commit", "HEAD"]), 1)
        with mock.patch.object(refresh, "ensure") as ensure, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": "x"}):
            got["on_red"](print)
        self.assertFalse(ensure.call_args.kwargs["may_dispatch"])

    def test_skipped_and_neutral_count_as_pass_but_cancelled_does_not(self):
        """GitHub 把 skipped／neutral 當通過；cancelled 是失敗（否則取消的 run 會被讀成綠）。"""
        w = _World([[r("a", conclusion="skipped"), r("b", conclusion="neutral", rid=2)]])
        self.assertEqual(w.wait(), core.EXIT_PASS)
        w = _World([[r("a", conclusion="cancelled")]])
        self.assertEqual(w.wait(), core.EXIT_FAIL)
        self.assertIn("gh run view 1 --log-failed", w.lines[-2])

    def test_the_board_guard_and_the_retired_workflow_are_not_waited_for(self):
        """看板自己的 workflow 不算進等待：算進去會等到逾時，真紅沒人處理（2026-12-25 實況）。"""
        relay = r("ci-red-relay", "in_progress", None, rid=9)
        w = _World([[r("a"), r("ci-red-guard", conclusion="failure", rid=8), relay]])
        self.assertEqual(w.wait(grace_min=1), core.EXIT_PASS)
        note = next(ln for ln in w.lines if "看板自己的工作有紅" in ln)
        self.assertIn("ci-red-guard", note, "不擋，但推送的人要當場看到")
        self.assertNotIn("ci-red-relay", note, "還在跑的退役 workflow 不是紅")
        guard = r("ci-red-guard", conclusion="failure")
        self.assertEqual(core.board_reds([guard], ["ci-red-guard"]), "", "點名在等的不重複列")
        self.assertEqual(sorted(core.watched([r("a"), relay], ["ci-red-relay"])), ["ci-red-relay"])
        self.assertEqual(run_once_with(_World([[r("a"), relay]]).run)[0], core.EXIT_PASS)
        named = run_once_with(_World([[r("a"), relay]]).run, workflows=("a", "ci-red-relay"))
        self.assertEqual(named[0], core.EXIT_TIMEOUT, "單次快照點名時照等")

    def test_board_runs_never_crowd_the_real_ci_out_of_the_list(self):
        """看板自己的 run 也跑在 main 頂端；查詢筆數太小時真紅被擠出清單而判沒有 CI。"""
        rows = [r("ci-red-guard", rid=n) for n in range(900, 500, -1)]
        rows.append(r("a", conclusion="failure", rid=2))

        def gh(argv):
            return 0, json.dumps(rows[:int(argv[argv.index("--limit") + 1])]), ""

        self.assertIn("a", core.watched(core.query_runs(FULL, gh)[0], ()))

    def test_waits_while_pending_then_passes(self):
        """前幾輪還有 in_progress ⇒ 繼續等、每輪睡 interval，最終全過回 0；每輪都印心跳。"""
        w = _World([[r("a", "in_progress", None)], [r("a", "in_progress", None)], [r("a")]])
        self.assertEqual(w.wait(interval_sec=30, grace_min=1), core.EXIT_PASS)
        self.assertEqual(len(w.gh_calls), 3)
        self.assertEqual(len([ln for ln in w.lines if "完成" in ln]), 3)
        self.assertTrue(all(ln.startswith("[2026-11-14T") and "+00:00]" in ln
                            for ln in w.lines[:-1]), "心跳帶 offset 的時間戳")


class VanishedRunsTest(unittest.TestCase):
    """看過的 workflow 後來沒被列出＝查詢不完整（OI-20261223-021；2026-12-23 推送真實發生）。"""

    BOTH = [r("a"), r("b", "in_progress", None, rid=2)]

    def test_an_empty_list_after_runs_were_seen_is_not_no_runs(self):
        w = _World([self.BOTH, [], [r("a"), r("b", rid=2)]])
        self.assertEqual(w.wait(interval_sec=60, grace_min=0.5), core.EXIT_PASS)
        self.assertEqual(len(w.gh_calls), 3)

    def test_a_partial_list_of_green_runs_is_not_a_pass(self):
        """少回的正是未完成那支（整支 workflow，或它較新的那筆 run），剩下全綠。"""
        rerun = [r("a"), r("b", rid=2), r("b", "in_progress", None, rid=5)]
        for first, short in ((self.BOTH, [r("a")]), (rerun, [r("a"), r("b", rid=2)])):
            w = _World([first, short, [r("a"), r("b", conclusion="failure", rid=5)]])
            self.assertEqual(w.wait(interval_sec=60), core.EXIT_FAIL)
            self.assertEqual(sum("list" in c for c in w.gh_calls), 3)

    def test_persistently_partial_lists_end_as_query_failed(self):
        w = _World([self.BOTH, [r("a")]])
        self.assertEqual(w.wait(interval_sec=60), core.EXIT_NO_RUNS)
        self.assertEqual(len(w.gh_calls), 1 + core.MAX_CONSECUTIVE_QUERY_FAILURES)
        self.assertIn("reason=query_failed", w.lines[-1])

    def test_never_having_seen_a_run_keeps_the_grace_behaviour(self):
        w = _World([[]])
        self.assertEqual(w.wait(interval_sec=60, grace_min=2), core.EXIT_NO_RUNS)
        self.assertEqual(len(w.gh_calls), 3)
        self.assertNotIn("reason=", w.lines[-1])


class SettledListingTest(unittest.TestCase):
    """剛推送時 GitHub 只列出一部分 workflow：沒指定清單時，單次清單全綠不得判 pass。"""

    def test_a_first_listing_that_is_partial_and_green_is_not_a_pass(self):
        for last, want in (("success", core.EXIT_PASS), ("failure", core.EXIT_FAIL)):
            w = _World([[r("a")], [r("a"), r("b", "in_progress", None, rid=2)],
                        [r("a"), r("b", conclusion=last, rid=2)]])
            self.assertEqual(w.wait(interval_sec=60, grace_min=2), want, w.lines)
            self.assertEqual(sum("list" in c for c in w.gh_calls), 3)

    def test_all_green_from_the_start_waits_no_longer_than_the_grace(self):
        w = _World([[r("a")]])
        self.assertEqual(w.wait(interval_sec=60, grace_min=5), core.EXIT_PASS)
        self.assertEqual((w.t - _World().t).total_seconds(), 300)

    def test_a_listing_already_stable_while_pending_passes_without_extra_polls(self):
        busy = [[r("a", "in_progress", None)]] * 6
        w = _World([*busy, [r("a")]])
        self.assertEqual(w.wait(interval_sec=60, grace_min=5), core.EXIT_PASS)
        self.assertEqual(len(w.gh_calls), 7)

    def test_a_deadline_shorter_than_the_grace_still_passes_a_stable_listing(self):
        w = _World([[r("a")]])
        self.assertEqual(w.wait(timeout_min=2, interval_sec=60), core.EXIT_PASS)

    def test_named_workflows_or_expect_and_red_are_judged_at_once(self):
        for kw, rows, want in (({"workflows": ("a",)}, [r("a")], core.EXIT_PASS),
                               ({"expect": 1}, [r("a")], core.EXIT_PASS),
                               ({}, [r("a", conclusion="failure")], core.EXIT_FAIL)):
            w = _World([rows])
            self.assertEqual(w.wait(**kw), want)
            self.assertEqual(sum("list" in c for c in w.gh_calls), 1)

    def test_once_holds_a_fresh_or_short_listing_as_pending(self):
        """`--once` 沒有前一次清單可比：最新一筆 run 建立未滿寬限（或讀不到時間）就不判綠。"""
        fresh = dict(r("b", rid=2), createdAt="2026-12-08T23:58:00Z")
        undated = dict(r("a"))
        del undated["createdAt"]
        for rows, kw in (([r("a"), fresh], {}), ([undated], {}), ([r("a")], {"expect": 2})):
            rc, lines = run_once_with(_World([rows]).run, **kw)
            self.assertEqual((rc, kv(lines[-1])["CI_WAIT_VERDICT"]),
                             (core.EXIT_TIMEOUT, "pending"), lines)
        for rows, kw in (([r("a")], {}), ([fresh], {"workflows": ("b",)}),
                         ([fresh], {"expect": 1})):
            self.assertEqual(run_once_with(_World([rows]).run, **kw)[0], core.EXIT_PASS)


class IncidentShapesTest(unittest.TestCase):
    def test_short_sha_is_resolved_to_full_sha_before_gh_is_asked(self):
        """事故形狀一：`gh run list --commit <短 SHA>` 回 `[]` 且 rc=0。短 SHA 進來必須先經
        `git rev-parse` 解成完整 SHA，gh 只准看到完整 SHA。"""
        calls: list[list[str]] = []

        def run(argv):
            calls.append(argv)
            return 0, FULL + "\n", ""

        sha, err = core.resolve_sha("43b4b0f9", run)
        self.assertEqual((sha, err), (FULL, ""))
        self.assertEqual(calls[0][:3], ["git", "rev-parse", "--verify"])
        self.assertEqual(calls[0][3], "43b4b0f9^{commit}")
        w = _World([[r("a")]])
        w.wait()
        self.assertEqual(w.gh_calls[0][w.gh_calls[0].index("--commit") + 1], FULL)

    def test_zero_runs_after_grace_ends_as_no_runs_instead_of_waiting_forever(self):
        """事故形狀二：查詢 rc=0 但永遠 0 支 run。超過 grace 即 no-runs 結束，遠早於 timeout。"""
        w = _World([[]])
        rc = w.wait(timeout_min=40, interval_sec=60, grace_min=5)
        self.assertEqual(rc, core.EXIT_NO_RUNS)
        self.assertIn("查不到任何 run", w.lines[-2])
        self.assertLess((w.t - datetime(2026, 11, 14, 20, 52, tzinfo=UTC)).total_seconds(), 7 * 60)

    def test_unresolvable_rev_is_exit_3(self):
        sha, err = core.resolve_sha("nope", lambda argv: (128, "", "fatal: bad revision"))
        self.assertIsNone(sha)
        self.assertIn("解不出提交", err)
        sha, err = core.resolve_sha("--upload-pack=x", lambda argv: (0, FULL, ""))
        self.assertIsNone(sha)
        buf = io.StringIO()
        sys.path.insert(0, str(_REPO_ROOT / "tools"))
        import ci_wait  # 薄殼
        with mock.patch.object(core, "default_runner", lambda argv: (128, "", "bad")), \
                redirect_stdout(buf):
            self.assertEqual(ci_wait.main(["--commit", "nope"]), core.EXIT_NO_RUNS)
        self.assertIn("CI_WAIT_VERDICT=no-runs", buf.getvalue())


class EntryPointTest(unittest.TestCase):
    def test_entry_point_passes_the_resolved_full_sha_to_wait(self):
        """入口把 `--commit <短 SHA>` 解成完整 SHA 才交給 wait（事故一在入口層的鎖）。"""
        import ci_wait
        got = {}

        def fake_wait(opts, **kw):
            got["sha"] = opts.sha
            return core.EXIT_PASS

        with mock.patch.object(core, "default_runner", lambda argv: (0, FULL + "\n", "")), \
                mock.patch.object(core, "wait", fake_wait):
            self.assertEqual(ci_wait.main(["--commit", "43b4b0f9"]), core.EXIT_PASS)
        self.assertEqual(got["sha"], FULL)


class RobustnessTest(unittest.TestCase):
    def test_timeout_is_a_hard_cap_and_lists_the_running_workflows(self):
        w = _World([[r("a"), r("slow", "in_progress", None, rid=2)]])
        rc = w.wait(timeout_min=3, interval_sec=60)
        self.assertEqual(rc, core.EXIT_TIMEOUT)
        self.assertIn("slow", w.lines[-2])
        started = datetime(2026, 11, 14, 20, 52, tzinfo=UTC)
        self.assertLessEqual((w.t - started).total_seconds(), 3 * 60)

    def test_default_deadline_is_shorter_than_the_main_cache_lifetime(self):
        # WHY：等待若超過主控 1 小時快取壽命，醒來時快取已冷、整包重寫（FR-TW-12）。
        self.assertLess(core.Options(sha=FULL).timeout_min, 60)

    def test_foreign_head_sha_rows_are_dropped_even_if_gh_returned_them(self):
        """不相信 gh 的過濾：headSha 不等於完整 SHA 的筆一律丟掉（否則別筆提交的綠燈會混入）。"""
        w = _World([[r("a", sha=OTHER), r("b")]])
        self.assertEqual(w.wait(), core.EXIT_PASS)
        self.assertEqual(w.lines[-1], f"CI_WAIT_VERDICT=pass sha={FULL} runs=1")

    def test_rerun_takes_the_latest_run_per_workflow(self):
        """同一 workflow 重跑：先失敗後成功 ⇒ 以較新（databaseId 大）的那筆為準。"""
        w = _World([[r("a", conclusion="failure", rid=1), r("a", conclusion="success", rid=9)]])
        self.assertEqual(w.wait(), core.EXIT_PASS)
        w = _World([[r("a", conclusion="success", rid=1), r("a", conclusion="failure", rid=9)]])
        self.assertEqual(w.wait(), core.EXIT_FAIL)

    def test_missing_gh_is_exit_3_immediately_without_retry(self):
        w = _World([[]], gh_exc=FileNotFoundError("gh"))
        self.assertEqual(w.wait(), core.EXIT_NO_RUNS)
        self.assertEqual(len(w.gh_calls), 1)
        self.assertIn("找不到 gh", w.lines[-2])

    def test_persistent_query_failure_gives_up_after_the_named_limit(self):
        """gh 未登入（rc≠0）是永久性的：連續 N 次失敗就結束，不得無限重試。"""
        w = _World([None])
        self.assertEqual(w.wait(timeout_min=999), core.EXIT_NO_RUNS)
        self.assertEqual(len(w.gh_calls), core.MAX_CONSECUTIVE_QUERY_FAILURES)

    def test_a_transient_failure_resets_the_counter(self):
        w = _World([None, None, [r("a", "in_progress", None)], None, [r("a")]])
        self.assertEqual(w.wait(), core.EXIT_PASS)

    def test_non_json_output_is_a_query_failure_not_a_crash(self):
        runs, err, fatal = core.query_runs(FULL, lambda argv: (0, "<html>", ""))
        self.assertIsNone(runs)
        self.assertFalse(fatal)
        self.assertIn("不是 JSON", err)
        runs, err, _ = core.query_runs(FULL, lambda argv: (0, '{"a": 1}', ""))
        self.assertIsNone(runs)

    def test_expect_requires_at_least_n_runs_and_workflow_filter_requires_each_name(self):
        w = _World([[r("a")]])
        self.assertEqual(w.wait(expect=2, grace_min=1, interval_sec=30), core.EXIT_NO_RUNS)
        self.assertIn("--expect", w.lines[-2])
        w = _World([[r("a"), r("b", conclusion="failure", rid=2)]])
        self.assertEqual(w.wait(workflows=("a",)), core.EXIT_PASS, "沒被點名的 b 不算")
        w = _World([[r("a")]])
        self.assertEqual(w.wait(workflows=("a", "ghost"), grace_min=1, interval_sec=30),
                         core.EXIT_NO_RUNS)
        self.assertIn("ghost", w.lines[-2])


class RealRunnerTest(unittest.TestCase):
    def test_default_runner_decodes_utf8_and_spawns_without_a_console_window(self):
        """default_runner 用 argv list、UTF-8、no-window 旗標（跨平台紀律）；不外呼真指令。"""
        with mock.patch.object(subprocess, "run") as m:
            m.return_value = subprocess.CompletedProcess([], 0, "ok", "")
            self.assertEqual(core.default_runner(["gh", "x"]), (0, "ok", ""))
        kw = m.call_args.kwargs
        self.assertEqual(kw["encoding"], "utf-8")
        self.assertFalse(kw["shell"])
        self.assertEqual(kw["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))


# 三支真 run（macos-compat-ci，2026-11-24）attempt 1 的 cancelled job：created_at → completed_at。
# 取自 `gh api repos/{owner}/{repo}/actions/runs/<id>/attempts/1/jobs`（唯讀 GET），
# steps／runner_name 同真值。
RECORDED_QUEUE_JOBS = {
    45427135743: ("2026-11-24T15:34:44Z", "2026-11-24T15:49:45Z"),
    45439253352: ("2026-11-24T16:37:16Z", "2026-11-24T16:52:16Z"),
    45456241389: ("2026-11-24T18:08:26Z", "2026-11-24T18:23:26Z"),
}
T_START, T_END = RECORDED_QUEUE_JOBS[45427135743]
T_MID = "2026-11-24T15:40:00Z"


def qjob(created=T_START, completed=T_END, *, conclusion="cancelled",
         steps=None, runner="", branch="main", sha=FULL):
    return {"conclusion": conclusion, "steps": [] if steps is None else steps,
            "runner_name": runner, "created_at": created, "completed_at": completed,
            "head_branch": branch, "head_sha": sha}


def jobs_of(*jobs):
    skipped = qjob(conclusion="skipped", created=T_START, completed=T_START)
    return {"total_count": len(jobs) + 1, "jobs": [*jobs, skipped]}


def verdict_line(w):
    return w.lines[-1]


class QueueTimeoutTest(unittest.TestCase):
    """tools/lib/ciwait/core.py 的排隊逾時自動重跑（REQ-AP-CI-01）：
    只對「cancelled ∧ 零步驟 ∧ runner 未指派 ∧ 14.5～16 分」重跑、次數有上限，
    其餘一律照舊 fail（真紅不得被吸收成綠）。"""

    def test_classify_recorded_attempts(self):
        """AC-CI-01a：三支真 run 命中；有步驟／14 分／16.5 分／有 runner 不命中。"""
        for rid, (c, e) in RECORDED_QUEUE_JOBS.items():
            self.assertIsNotNone(core.queue_job(jobs_of(qjob(c, e))), rid)
        misses = [
            qjob(steps=[{"name": "x"}]), qjob(completed="2026-11-24T15:48:44Z"),
            qjob(completed="2026-11-24T15:51:14Z"), qjob(runner="GitHub Actions 7"),
            qjob(conclusion="failure")]
        for job in misses:
            self.assertIsNone(core.queue_job(jobs_of(job)), job)
        for junk in (None, {}, "x", {"jobs": "x"}, [None], {"jobs": [qjob(created="bad")]}):
            self.assertIsNone(core.queue_job(junk), junk)
    def test_newer_run_on_same_ref_inside_the_window_is_concurrency_not_queue(self):
        job = qjob()
        inside = [{"databaseId": 9, "headSha": OTHER, "createdAt": T_MID}]
        outside = [{"databaseId": 9, "headSha": OTHER, "createdAt": "2026-11-24T16:40:00Z"},
                   {"databaseId": 8, "headSha": FULL, "createdAt": T_MID}]

        def runner(data):
            return lambda argv: (0, json.dumps(data), "")
        self.assertTrue(core.has_newer_run(job, runner(inside)))
        self.assertFalse(core.has_newer_run(job, runner(outside)), "窗外或同 SHA 的 run 不算")
        self.assertTrue(core.has_newer_run(job, lambda argv: (1, "", "boom")), "查不到＝保守當有")

    def _world(self, listing, jobs=None, *, rerun_rc=0, newer=()):
        """路由假世界：`gh run list --commit` 依序回 listing；`gh api` 回 jobs；
        `--branch` 回 newer。"""
        w = _World()
        w.reruns: list[list[str]] = []
        script = list(listing)
        base_run = w.run
        jobs = jobs or jobs_of(qjob())

        def run(argv):
            if argv[:2] == ["gh", "api"]:
                w.gh_calls.append(argv)
                return 0, json.dumps(jobs), ""
            if argv[:3] == ["gh", "run", "rerun"]:
                w.reruns.append(argv)
                return rerun_rc, "", "denied" if rerun_rc else ""
            if "--branch" in argv:
                return 0, json.dumps(list(newer)), ""
            if argv[:3] == ["gh", "run", "list"]:
                step = script.pop(0) if len(script) > 1 else script[0]
                return 0, json.dumps(step), ""
            return base_run(argv)
        w.run = run
        return w

    @staticmethod
    def _q(attempt, status="completed", conclusion="cancelled"):
        return [{**r("macos-compat-ci", status, conclusion, rid=45427135743),
                 "attempt": attempt}]

    def test_rerun_and_exhaustion(self):
        """AC-CI-01b：命中 ⇒ `gh run rerun <id> --failed` 並繼續等，末行
        `pass rerun=queue_timeout×1`；第 3 次排隊逾時 ⇒ `fail reason=queue_timeout_exhausted`
        rc 1，且只重跑過 2 次。"""
        q = self._q
        w = self._world([q(1), q(2, "in_progress", None), q(2, conclusion="success")])
        self.assertEqual(w.wait(interval_sec=30), core.EXIT_PASS)
        self.assertEqual(w.reruns, [["gh", "run", "rerun", "45427135743", "--failed"]])
        self.assertTrue(verdict_line(w).startswith(
            "CI_WAIT_VERDICT=pass rerun=queue_timeout×1 sha="), verdict_line(w))
        self.assertEqual(len(w.traces), 1)
        self.assertEqual((w.traces[0]["event"], w.traces[0]["run"], w.traces[0]["attempt"]),
                         ("ci_queue_timeout", 45427135743, 1))
        self.assertAlmostEqual(w.traces[0]["minutes"], 15.02, places=1)
        w = self._world([q(1), q(2), q(3)])
        self.assertEqual(w.wait(interval_sec=30), core.EXIT_FAIL)
        self.assertEqual(len(w.reruns), core.QUEUE_RERUN_MAX)
        self.assertTrue(verdict_line(w).startswith(
            "CI_WAIT_VERDICT=fail reason=queue_timeout_exhausted sha="), verdict_line(w))

    def test_stale_listing_right_after_rerun_does_not_rerun_twice(self):
        """rerun 後 GitHub 可能仍短暫列出同一 attempt 的 cancelled；同 (run, attempt) 不得
        重跑第二次。"""
        q = self._q
        w = self._world([q(1), q(1), q(1), q(2, conclusion="success")])
        self.assertEqual(w.wait(interval_sec=30), core.EXIT_PASS)
        self.assertEqual(len(w.reruns), 1)

    def test_real_failures_are_never_absorbed_into_a_rerun(self):
        """有步驟的 cancelled（真取消）、failure、同 ref 有較新 run：一律 fail 且 0 次重跑；
        「排隊逾時＋真失敗」並存時只重跑排隊逾時那一支，整體仍 fail。"""
        w = self._world([self._q(1)], jobs_of(qjob(steps=[{"name": "checkout"}])))
        self.assertEqual(w.wait(), core.EXIT_FAIL)
        self.assertEqual(w.reruns, [])
        self.assertEqual(verdict_line(w), f"CI_WAIT_VERDICT=fail sha={FULL} runs=1")
        w = self._world([self._q(1, conclusion="failure")])
        self.assertEqual(w.wait(), core.EXIT_FAIL)
        self.assertEqual(w.reruns, [])
        mixed = self._q(1) + [r("other-wf", conclusion="failure", rid=2)]
        moved = self._q(2, conclusion="success") + [r("other-wf", conclusion="failure", rid=2)]
        w = self._world([mixed, moved])
        self.assertEqual(w.wait(), core.EXIT_FAIL, "外部那支轉綠，真紅仍是紅")
        self.assertEqual(len(w.reruns), 1, w.reruns)
        self.assertNotIn("2", w.reruns[0], "真紅的 run 一律不重跑")
        newer = [{"databaseId": 9, "headSha": OTHER, "createdAt": T_MID}]
        w = self._world([self._q(1)], newer=newer)
        self.assertEqual(w.wait(), core.EXIT_FAIL, "同 ref 較新 run＝concurrency 自取消")
        self.assertEqual(w.reruns, [])

    def test_rerun_command_failure_degrades_to_plain_fail(self):
        w = self._world([self._q(1)], rerun_rc=1)
        self.assertEqual(w.wait(), core.EXIT_FAIL)
        self.assertTrue(verdict_line(w).startswith(f"CI_WAIT_VERDICT=fail sha={FULL}"))
        self.assertEqual(w.traces, [], "重跑沒成功就不落命中痕跡")

    def test_default_trace_lands_in_the_trace_dir(self):
        import os
        from _temp_scope import tempfile
        row = {"event": "ci_queue_timeout", "run": 1, "attempt": 1, "minutes": 15.0}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": td}):
            core._trace_default(row)
            text = (Path(td) / "autosdd_ci_queue.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text.splitlines()[0])["event"], "ci_queue_timeout")


_FAKE_GH_SITE = '''
"""sitecustomize 注入真 ci_wait 行程：攔 gh 呼叫，重放錄製的真實 JSON 形狀。"""
import json, os, subprocess
_real = subprocess.run
_state = {"lists": 0}
_SHA = os.environ["FAKE_SHA"]
_LOG = os.environ["FAKE_LOG"]
_T0, _T1 = "2026-11-24T15:34:44Z", "2026-11-24T15:49:45Z"

def _job(conclusion, end):
    return {"conclusion": conclusion, "steps": [], "runner_name": "",
            "head_branch": "main", "head_sha": _SHA, "created_at": _T0, "completed_at": end}

def _jobs():
    return {"total_count": 2, "jobs": [_job("cancelled", _T1), _job("skipped", _T0)]}

def _done(argv, out="", rc=0, err=""):
    return subprocess.CompletedProcess(argv, rc, out, err)

def _fake(argv, *a, **kw):
    if argv and argv[0] == "gh":
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(" ".join(argv) + "\\n")
        if argv[1:3] == ["run", "list"] and "--commit" in argv:
            _state["lists"] += 1
            done = _state["lists"] >= 3
            row = {"databaseId": 45427135743, "workflowName": "macos-compat-ci",
                   "headSha": _SHA, "status": "completed", "attempt": 2 if done else 1,
                   "conclusion": "success" if done else "cancelled"}
            return _done(argv, json.dumps([row]))
        if argv[1] == "api":
            return _done(argv, json.dumps(_jobs()))
        if argv[1:3] == ["run", "list"]:
            return _done(argv, "[]")
        if argv[1:3] == ["run", "rerun"]:
            return _done(argv)
        return _done(argv, rc=1, err="unexpected gh call")
    return _real(argv, *a, **kw)

subprocess.run = _fake
'''


class QueueTimeoutRealProcessTest(unittest.TestCase):
    """E2E-AP-CI-01：真 `tools/ci_wait.py` 行程（真 git rev-parse、真 default_runner、
    真 argparse），gh 呼叫由 sitecustomize 重放錄製形狀；不碰真 GitHub、不做任何寫操作。"""

    def test_real_process_reruns_once_then_passes(self):
        import os
        from _temp_scope import tempfile
        sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                             encoding="utf-8", cwd=_REPO_ROOT, check=True).stdout.strip()
        with tempfile.TemporaryDirectory() as td:
            Path(td, "sitecustomize.py").write_text(_FAKE_GH_SITE, encoding="utf-8")
            log = Path(td, "gh.log")
            env = {**os.environ, "PYTHONPATH": td, "FAKE_SHA": sha, "FAKE_LOG": str(log),
                   "PYTHONUTF8": "1", "AUTOSDD_TRACE_DIR": td}
            proc = subprocess.run(
                [sys.executable, str(_REPO_ROOT / "tools" / "ci_wait.py"), "--commit", "HEAD",
                 "--interval-sec", "0.05", "--timeout-min", "2", "--grace-min", "0"],
                capture_output=True, encoding="utf-8", env=env, cwd=_REPO_ROOT,
                timeout=120, check=False)
            calls = log.read_text(encoding="utf-8").splitlines()
            trace = Path(td, "autosdd_ci_queue.jsonl").read_text(encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        last = proc.stdout.strip().splitlines()[-1]
        self.assertTrue(last.startswith("CI_WAIT_VERDICT=pass rerun=queue_timeout×1 sha="), last)
        reruns = [c for c in calls if " rerun " in c]
        self.assertEqual(reruns, ["gh run rerun 45427135743 --failed"])
        self.assertIn('"event": "ci_queue_timeout"', trace)


_VERDICT_RE = re.compile(
    r"^CI_WAIT_VERDICT=(pass|fail|timeout|pending|no-runs)( reason=[a-z_0-9]+)?"
    r"( category=[a-z-]+)?( rerun=\S+)? sha=([0-9a-f]{40}|\?) runs=\d+"
    r"( mode=once)?( branch=\S+)?( green=\S+)?( red=\S+)?( heal=\S+)?$")


def kv(line: str) -> dict[str, str]:
    """末行 `key=value` 以空白分隔 ⇒ dict（消費端一律以 key 取值）。"""
    return dict(tok.split("=", 1) for tok in line.split())


def run_once_with(world, **kw):
    lines: list[str] = []
    opts = once.OnceOptions(sha=kw.pop("sha", FULL), **kw)
    rc = once.run_once(opts, run=world, now=lambda: datetime(2026, 12, 9, tzinfo=UTC),
                       emit=lines.append, trace=[].append)
    return rc, lines


def _cli(*args: str) -> subprocess.CompletedProcess:
    import os
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, str(_REPO_ROOT / "tools" / "ci_wait.py"), *args],
                          capture_output=True, encoding="utf-8", env=env, cwd=_REPO_ROOT,
                          timeout=120, check=False)


class OnceModeTest(unittest.TestCase):
    """`tools/lib/ciwait/once.py`＋`tools/ci_wait.py --once`（AC-CI-02a／b／c）：單次查詢、
    不輪詢、不睡眠；rc 0 綠｜1 紅｜2 未完成〔verdict `pending`〕｜3 查不到；usage 一律 rc 3。"""

    def test_exit_codes_and_last_line(self):
        """AC-CI-02a：全綠 0／任一失敗 1／有 in_progress 2（pending）／`[]` 3（no-runs）；
        末行逐字符合 §9.0(a) 格式。"""
        cases = [
            ([r("a"), r("b")], core.EXIT_PASS, "pass"),
            ([r("a"), r("b", conclusion="failure", rid=2)], core.EXIT_FAIL, "fail"),
            ([r("a"), r("b", "in_progress", None, rid=2)], core.EXIT_TIMEOUT, "pending"),
            ([], core.EXIT_NO_RUNS, "no-runs"),
        ]
        for runs, want_rc, name in cases:
            rc, lines = run_once_with(_World([runs]).run)
            self.assertEqual(rc, want_rc, name)
            self.assertRegex(lines[-1], _VERDICT_RE)
            got = kv(lines[-1])
            self.assertEqual(got["CI_WAIT_VERDICT"], name)
            self.assertEqual((got["sha"], got["mode"], got["branch"]), (FULL, "once", "main"))
        self.assertIn("reason=no_runs", lines[-1])
        self.assertIn("red=b=2@" + FULL[:12], run_once_with(_World([cases[1][0]]).run)[1][-1])
        self.assertIn("green=a=1@" + FULL[:12], run_once_with(_World([cases[0][0]]).run)[1][-1])

    def test_workflow_names_with_spaces_stay_one_token(self):
        rc, lines = run_once_with(_World([[r("AutoClaude CI")]]).run)
        self.assertEqual(rc, 0)
        self.assertRegex(lines[-1], _VERDICT_RE)
        self.assertIn("green=AutoClaude%20CI=1@", lines[-1])

    def test_gh_failure_is_no_runs_with_query_failed(self):
        rc, lines = run_once_with(_World([None]).run)
        self.assertEqual(rc, core.EXIT_NO_RUNS)
        self.assertIn("reason=query_failed", lines[-1])

    def test_never_sleeps_never_polls(self):
        """AC-CI-02b：睡眠一被呼叫就紅；每條 workflow 的 `gh run list` 至多 1 次。"""
        w = _World([[r("a", "in_progress", None)]])
        with mock.patch("time.sleep", side_effect=AssertionError("--once 不得睡眠")):
            rc, _ = run_once_with(w.run)
        self.assertEqual(rc, core.EXIT_TIMEOUT)
        self.assertEqual(sum(1 for c in w.gh_calls if c[:3] == ["gh", "run", "list"]), 1)

    def test_usage_errors_are_rc3(self):
        """AC-CI-02c：usage 錯誤（真行程跑 argparse）一律 rc 3＋`reason=usage`，不得是 2。"""
        bad = [("--since-commit", "HEAD", "--workflow", "a"),
               ("--once", "--since-commit", "HEAD", "--commit", "HEAD", "--workflow", "a"),
               ("--once", "--since-commit", "HEAD"),
               ("--bogus",), ("--timeout-min", "abc")]
        for args in bad:
            proc = _cli(*args)
            self.assertEqual(proc.returncode, 3, (args, proc.stdout, proc.stderr))
            self.assertRegex(proc.stdout.strip().splitlines()[-1],
                             r"^CI_WAIT_VERDICT=no-runs reason=usage sha=\? runs=0$")

    def test_cli_once_with_an_unresolvable_rev_is_rc3_in_a_real_process(self):
        """真行程：`--once --commit <不存在的 rev>` ⇒ rc 3、末行仍合 §9.0(a) 格式（sha=?）。"""
        proc = _cli("--once", "--commit", "no-such-rev-for-ci-wait")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        last = proc.stdout.strip().splitlines()[-1]
        self.assertRegex(last, _VERDICT_RE)
        self.assertTrue(last.startswith("CI_WAIT_VERDICT=no-runs"))


S_, X_, Y_, Z_ = "1" * 40, "2" * 40, "3" * 40, "4" * 40
_ANCESTORS = {S_: {S_}, X_: {S_, X_}, Y_: {S_, X_, Y_}, Z_: {Z_}}


def sr(name, sha, conclusion="success", rid=1, created="2026-12-09T10:00:00Z", status=None):
    """`gh run list --branch --workflow` 的一列（含 createdAt）。"""
    return {"databaseId": rid, "workflowName": name, "status": status or (
        "completed" if conclusion else "in_progress"), "conclusion": conclusion or None,
        "headSha": sha, "attempt": 1, "createdAt": created}


#: 2026-12-30 事故的兩支 run（`407e756a`）：推送那次紅、之後手動派的那次綠（OI-20261230-002）。
PUSH_RUN, HAND_RUN = 52726896955, 52727433654
MACOS = "macos-compat-ci"
NIGHTLY = "macOS nightly full suite（深度回歸，非阻斷）"
SMOKE = "macOS smoke（實際執行關鍵腳本，非僅語法解析）"


def _ev(rid, event, conclusion="success", status="completed", sha=FULL,
        made="2026-12-30T10:03:00Z"):
    return {"databaseId": rid, "workflowName": MACOS, "status": status, "event": event,
            "conclusion": conclusion, "headSha": sha, "headBranch": "main", "createdAt": made}


class _Jobs:
    """gh 假件：`run list` 回固定清單；jobs API 回各 run 的 job（`{名: conclusion}`）。"""

    def __init__(self, rows, jobs=None):
        self.rows, self.jobs = rows, jobs or {}

    def __call__(self, argv):
        if argv[0] == "git":
            return 0, FULL + "\n" if "rev-parse" in argv else "", ""
        if argv[:3] == ["gh", "run", "list"]:
            return 0, json.dumps(self.rows), ""
        hit = re.search(r"/actions/runs/(\d+)/(?:attempts/\d+/)?jobs", argv[-1])
        if hit and int(hit.group(1)) in self.jobs:
            got = [{"id": n, "name": name, "conclusion": c}
                   for n, (name, c) in enumerate(self.jobs[int(hit.group(1))].items(), 1)]
            return 0, json.dumps({"total_count": len(got), "jobs": got}), ""
        return 1, "", "HTTP 500"


class EachTriggerIsJudgedOnItsOwnTest(unittest.TestCase):
    """同一提交、同一支 workflow，推送那次與手動派那次各自判；任何一次沒綠就不算過。"""

    def verdicts(self, gh):
        """`(wait 的 rc, --once 的 rc, --once 末行)`。"""
        start = clock = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
        waited, once_lines = [], []

        def sleep(seconds):
            nonlocal clock
            clock += timedelta(seconds=seconds)
        rc = core.wait(core.Options(sha=FULL, timeout_min=10, grace_min=0), run=gh,
                       now=lambda: clock, sleep=sleep, emit=waited.append,
                       trace=lambda _row: None)
        self.assertLess(clock - start, timedelta(minutes=10), waited)
        rc_once = once.run_once(once.OnceOptions(sha=FULL), run=gh, now=lambda: clock,
                                emit=once_lines.append, trace=lambda _row: None)
        return rc, rc_once, once_lines[-1]

    def test_a_green_hand_run_does_not_cover_the_red_push_run(self):
        gh = _Jobs([_ev(PUSH_RUN, "push", "failure"), _ev(HAND_RUN, "workflow_dispatch")])
        rc, rc_once, last = self.verdicts(gh)
        self.assertEqual((rc, rc_once), (core.EXIT_FAIL, core.EXIT_FAIL), last)
        self.assertIn(f"={PUSH_RUN}@", last.split(" red=")[1])
        self.assertIn(f"={HAND_RUN}@", last.split(" green=")[1].split(" ")[0])

    def test_a_green_push_run_does_not_cover_the_red_hand_run(self):
        gh = _Jobs([_ev(PUSH_RUN, "push"), _ev(HAND_RUN, "workflow_dispatch", "failure")])
        rc, rc_once, last = self.verdicts(gh)
        self.assertEqual((rc, rc_once), (core.EXIT_FAIL, core.EXIT_FAIL), last)
        self.assertIn(f"={HAND_RUN}@", last.split(" red=")[1])

    def test_a_full_redispatch_supersedes_the_older_red_one(self):
        gh = _Jobs([_ev(1, "workflow_dispatch", "failure"), _ev(2, "workflow_dispatch")],
                   {1: {SMOKE: "cancelled", NIGHTLY: "success"},
                    2: {SMOKE: "success", NIGHTLY: "success"}})
        self.assertEqual(self.verdicts(gh)[:2], (core.EXIT_PASS, core.EXIT_PASS))

    def test_a_nightly_only_redispatch_does_not_supersede_a_red_smoke(self):
        for case, newer, jobs in (
                ("略過", "workflow_dispatch", {SMOKE: "skipped", NIGHTLY: "success"}),
                ("排程只跑夜間", "schedule", {SMOKE: "skipped", NIGHTLY: "success"}),
                ("job 清單讀不到", "workflow_dispatch", None)):
            with self.subTest(case):
                known = {1: {SMOKE: "cancelled", NIGHTLY: "success"}}
                if jobs:
                    known[2] = jobs
                gh = _Jobs([_ev(1, "workflow_dispatch", "failure"), _ev(2, newer)], known)
                self.assertEqual(self.verdicts(gh)[:2], (core.EXIT_FAIL, core.EXIT_FAIL))

    def test_since_commit_judges_each_trigger_at_its_own_newest_commit(self):
        """後面某個提交上只手動派夜間而且綠了，不能結掉推送那次的紅。"""
        rows = [_ev(PUSH_RUN, "push", "failure"),
                _ev(HAND_RUN, "workflow_dispatch", sha=OTHER, made="2026-12-30T11:00:00Z")]
        lines = []
        rc = once.run_once(
            once.OnceOptions(sha=FULL, since=True, workflows=(MACOS,)), run=_Jobs(rows),
            now=lambda: datetime(2026, 12, 30, 12, 0, tzinfo=UTC), emit=lines.append,
            trace=lambda _row: None)
        self.assertEqual(rc, core.EXIT_FAIL, lines)
        self.assertIn(f"={PUSH_RUN}@", lines[-1].split(" red=")[1])

    def test_failure_details_keep_the_plain_workflow_name(self):
        """明細的 name 是結案用的 `--workflow` 名，不能帶事件後綴。"""
        bad = {f"{MACOS}@workflow_dispatch": _ev(HAND_RUN, "workflow_dispatch", "failure")}
        flows = failures.collect(bad, _Jobs([]),
                                 capacity_runs=(f"{MACOS}@workflow_dispatch",))
        self.assertEqual([(f.name, f.category) for f in flows], [(MACOS, "cloud-capacity")])


class _SinceWorld:
    """假 git／gh：祖先關係表＋逐 workflow 的 run 清單；記下每次呼叫。"""

    def __init__(self, runs, *, tip=Y_, fetch_rc=0, merge_base_rc=None):
        self.runs, self.tip, self.fetch_rc, self.mb_rc = runs, tip, fetch_rc, merge_base_rc
        self.calls: list[list[str]] = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:2] == ["git", "fetch"]:
            return self.fetch_rc, "", "net"
        if argv[:3] == ["git", "merge-base", "--is-ancestor"]:
            if self.mb_rc is not None:
                return self.mb_rc, "", ""
            a, b = argv[3], self.tip if argv[4] == "origin/main" else argv[4]
            return (0 if a in _ANCESTORS.get(b, {b}) else 1), "", ""
        if argv[:3] == ["gh", "run", "list"]:
            return 0, json.dumps(self.runs.get(argv[argv.index("--workflow") + 1], [])), ""
        return 1, "", "no"


class SinceCommitDescendantTest(unittest.TestCase):
    """AC-CI-05c：`--since-commit` 的結案判準＝S 本身或其後代的最新提交上，每條 workflow
    最新 attempt 皆綠；沒有後代 run ⇒ pending；X 綠但更新的 Y 紅 ⇒ 紅；
    S 不在 origin 祖先鏈 ⇒ rc 3 orphan_sha。"""

    def _go(self, runs, workflows=("A",), **kw):
        w = _SinceWorld(runs, **kw)
        rc, lines = run_once_with(w, sha=S_, since=True, workflows=workflows)
        return rc, lines[-1], w

    def test_red_at_s_but_green_at_a_descendant_closes(self):
        rc, last, _w = self._go({"A": [sr("A", S_, "failure", 10, "2026-12-09T08:00:00Z"),
                                       sr("A", X_, "success", 11)]})
        self.assertEqual(rc, core.EXIT_PASS, last)
        self.assertRegex(last, _VERDICT_RE)
        self.assertIn(f"green=A=11@{X_[:12]}", last)

    def test_green_at_s_itself_counts(self):
        self.assertEqual(self._go({"A": [sr("A", S_)]})[0], core.EXIT_PASS)

    def test_no_run_of_the_workflow_at_s_or_descendants_is_pending_not_red(self):
        rc, last, _w = self._go({"A": [sr("A", Z_, "success", 12)]})  # Z 不是 S 的後代
        self.assertEqual(rc, core.EXIT_TIMEOUT, last)
        self.assertIn("CI_WAIT_VERDICT=pending", last)
        self.assertEqual(self._go({"A": []})[0], core.EXIT_TIMEOUT)

    def test_a_newer_red_descendant_wins_over_an_older_green_one(self):
        rc, last, _w = self._go({"A": [sr("A", X_, "success", 11, "2026-12-09T09:00:00Z"),
                                       sr("A", Y_, "failure", 12, "2026-12-09T11:00:00Z")]})
        self.assertEqual(rc, core.EXIT_FAIL, last)
        self.assertIn(f"red=A=12@{Y_[:12]}", last)

    def test_a_non_descendant_green_does_not_count(self):
        """MU-CI-19：任何較新提交的綠都算（不驗祖先）會把別的分支線的綠當結案。"""
        rc, _last, _w = self._go({"A": [sr("A", S_, "failure", 10, "2026-12-09T08:00:00Z"),
                                        sr("A", Z_, "success", 12, "2026-12-09T12:00:00Z")]})
        self.assertEqual(rc, core.EXIT_FAIL, "Z 較新但不是 S 的後代，S 的紅仍在")

    def test_each_workflow_is_judged_on_its_own_descendants(self):
        """MU-CI-18：A 綠、B 在後代沒有 run ⇒ rc 2，不是 0（paths 過濾讓 B 沒跑，不是 B 綠）。"""
        runs = {"A": [sr("A", X_, "success", 11)], "B": []}
        rc, last, _w = self._go(runs, workflows=("A", "B"))
        self.assertEqual(rc, core.EXIT_TIMEOUT, last)
        self.assertIn("green=A=11@", last)
        runs["B"] = [sr("B", X_, "failure", 13)]
        self.assertEqual(self._go(runs, workflows=("A", "B"))[0], core.EXIT_FAIL)
        runs["B"] = [sr("B", Y_, "success", 14)]
        self.assertEqual(self._go(runs, workflows=("A", "B"))[0], core.EXIT_PASS)

    def test_orphan_sha_and_fetch_failure_are_rc3_with_their_own_reason(self):
        rc, last, _w = self._go({"A": [sr("A", S_)]}, tip=Z_)
        self.assertEqual((rc, "reason=orphan_sha" in last), (core.EXIT_NO_RUNS, True), last)
        rc, last, _w = self._go({"A": [sr("A", S_)]}, fetch_rc=1)
        self.assertEqual((rc, "reason=fetch_failed" in last), (core.EXIT_NO_RUNS, True), last)
        rc, last, _w = self._go({"A": [sr("A", S_)]}, merge_base_rc=128)
        self.assertIn("reason=fetch_failed", last)

    def test_board_watchers_named_by_an_old_item_do_not_block_closing(self):
        """帳本只增、CI 項不准改條件：OI-20261225-004 點名看板自己的 workflow，照等就永遠結不了案。
        真的 CI 還沒完成或紅照舊判；只點名它們時照舊可等。"""
        runs = {"A": [sr("A", S_)], "ci-red-relay": [sr("ci-red-relay", S_, None, 9)],
                "ci-red-guard": [sr("ci-red-guard", S_, "failure", 8)]}
        every = ("ci-red-relay", "A", "ci-red-guard")
        rc, lines = run_once_with(_SinceWorld(runs), sha=S_, since=True, workflows=every)
        last = lines[-1]
        self.assertEqual((rc, "green=A=1@" in last, "ci-red" in last), (0, True, False), last)
        told = any("ci-red-relay、ci-red-guard" in ln for ln in lines)
        self.assertTrue(told, "略過了什麼要印出來")
        for conclusion, want in ((None, core.EXIT_TIMEOUT), ("failure", core.EXIT_FAIL)):
            got = self._go({**runs, "A": [sr("A", S_, conclusion)]}, workflows=every)
            self.assertEqual(got[0], want, got[1])
        self.assertEqual(self._go(runs, workflows=("ci-red-relay",))[0], core.EXIT_TIMEOUT)

    def test_one_gh_run_list_per_workflow_and_fetch_first(self):
        _rc, _last, w = self._go({"A": [sr("A", S_)], "B": [sr("B", X_)]}, workflows=("A", "B"))
        listed = [c for c in w.calls if c[:3] == ["gh", "run", "list"]]
        self.assertEqual(len(listed), 2)
        self.assertEqual(w.calls[0], ["git", "fetch", "--quiet", "origin", "main"])


class _Be02List(rp.Be02Gh):
    """`Be02Gh` ＋ `gh run list --commit`：三條 workflow 紅、`AutoClaude CI` 綠。"""

    def __call__(self, argv):
        if argv[:3] == ["gh", "run", "list"] and "--commit" in argv:
            runs = list(self.runs().values()) + [{
                "databaseId": 5, "workflowName": "AutoClaude CI", "status": "completed",
                "conclusion": "success", "headSha": rp.SHA_BE02, "attempt": 1}]
            return 0, json.dumps(runs), ""
        return super().__call__(argv)


class FailuresJsonTest(unittest.TestCase):
    """AC-CI-03e：`--failures-json` 符合 schema v1（手寫驗證）；綠時 `overall=pass`；原子寫；
    不可寫 ⇒ rc 3。"""

    def _tmp(self):
        from _temp_scope import tempfile
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def test_a_red_run_produces_a_schema_valid_report_with_a_category(self):
        out = self._tmp() / "f.json"
        rc, lines = run_once_with(_Be02List(), sha=rp.SHA_BE02, failures_json=str(out))
        self.assertEqual(rc, core.EXIT_FAIL)
        rep = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(failures.validate_report(rep), [])
        self.assertEqual((rep["overall"], rep["category"]), ("fail", "platform"))
        self.assertEqual(sorted(w["name"] for w in rep["workflows"]),
                         ["macos-compat-ci", "root-infra-ci", "windows-compat-ci"])
        self.assertIn("category=platform", lines[-1])
        self.assertRegex(lines[-1], _VERDICT_RE)
        self.assertFalse(out.with_name("f.json.tmp").exists(), "原子寫完不留 .tmp")

    def test_green_also_writes_overall_pass_with_empty_arrays(self):
        out = self._tmp() / "g.json"
        rc, _ = run_once_with(_World([[r("a")]]).run, failures_json=str(out))
        self.assertEqual(rc, 0)
        rep = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((rep["overall"], rep["workflows"], rep["reruns"], rep["category"]),
                         ("pass", [], [], None))
        self.assertEqual(failures.validate_report(rep), [])

    def test_wait_mode_writes_the_report_too(self):
        out = self._tmp() / "w.json"
        w = _World([[r("a"), r("b", conclusion="failure", rid=2)]])
        rc = w.wait(failures_json=str(out))
        self.assertEqual(rc, core.EXIT_FAIL)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["overall"], "fail")

    def test_unwritable_target_is_rc3_and_leaves_no_half_file(self):
        out = self._tmp() / "x.json"
        with mock.patch.object(failures.os, "replace", side_effect=OSError("boom")):
            rc, lines = run_once_with(_World([[r("a")]]).run, failures_json=str(out))
        self.assertEqual(rc, core.EXIT_NO_RUNS)
        self.assertIn("reason=failures_json_unwritable", lines[-1])
        self.assertFalse(out.exists())
        rc, lines = run_once_with(_World([[r("a")]]).run,
                                  failures_json=str(self._tmp() / "no_such_dir" / "y.json"))
        self.assertEqual(rc, core.EXIT_NO_RUNS)
        self.assertIn("reason=failures_json_unwritable", lines[-1])

    def test_the_validator_can_fail(self):
        """驗證函式自己要能紅：缺鍵、型別錯、未知類別、尾段超長都被指出。"""
        from datetime import UTC as _U
        good = failures.build_report(sha=FULL, branch="main", overall="pass", flows=[],
                                     reruns=[], now=datetime(2026, 12, 9, tzinfo=_U))
        self.assertEqual(failures.validate_report(good), [])
        for key in ("schema", "sha", "overall", "workflows", "reruns", "generated_at"):
            bad = dict(good)
            del bad[key]
            self.assertTrue(failures.validate_report(bad), key)
        self.assertTrue(failures.validate_report({**good, "overall": "weird"}))
        self.assertTrue(failures.validate_report({**good, "category": "made-up"}))
        self.assertTrue(failures.validate_report({**good, "generated_at": "2026-12-09T00:00:00"}))
        job = {"job_id": 1, "name": "j", "conclusion": "failure", "failed_tests": [],
               "tail": ["x"] * 41, "extract": "ok"}
        wf = {"name": "w", "run_id": 1, "attempt": 1, "status": "completed",
              "conclusion": "failure", "category": "unknown", "jobs": [job]}
        self.assertTrue(failures.validate_report({**good, "workflows": [wf]}))


if __name__ == "__main__":
    unittest.main()
