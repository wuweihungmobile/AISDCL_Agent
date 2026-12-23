"""雲端容量取消的判準與有上限重跑的行為鎖（REQ-AP-CI-04；TCS-Autopilot §9.1 AC-CI-04a～e）。

受測模組：`tools/lib/ciwait/capacity.py`（判準、重跑配額、痕跡）、`tools/lib/ciwait/core.py`
（`wait` 委派）、`tools/lib/ciwait/once.py`（`--once` 共用同一判準）、`tools/lib/suite_shard.py`
（缺片字樣常數）。意圖：GitHub macOS runner 容量不足而取消分片、被彙總 job 蓋成紅時，只有
「容量 job＋其餘全是衍生失敗」才重跑；任何一點對不上都照舊判紅（真紅不得被吸收成重跑），
且同一 SHA 的重跑額度跨行程共用（`wait` 與兩次 `once` 各燒各的就會失控）。
夾具＝run 48110959155 attempt 1 的真 jobs／annotations／彙總 job log（唯讀錄製）。
"""
from __future__ import annotations

import ast
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(_REPO / "tools" / "tests"))

import _ciwait_replay as rp  # noqa: E402

from lib import suite_shard  # noqa: E402
from lib.ciwait import capacity, core, once  # noqa: E402

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class _ListGh(rp.ReplayGh):
    """在 `ReplayGh` 之上加 `gh run list --commit` 的逐次回應（最後一筆重複）。"""

    def __init__(self, listing, **kw):
        super().__init__(**kw)
        self.listing = list(listing)

    def __call__(self, argv):
        if argv[:3] == ["gh", "run", "list"] and "--commit" in argv:
            self.calls.append(list(argv))
            step = self.listing.pop(0) if len(self.listing) > 1 else self.listing[0]
            return 0, json.dumps(step), ""
        return super().__call__(argv)


def _wait(gh, traces, **kw):
    lines: list[str] = []
    t = {"v": NOW}

    def sleep(sec):
        t["v"] = t["v"].replace(minute=(t["v"].minute + 1) % 60)
    rc = core.wait(core.Options(sha=rp.SHA_CAP, interval_sec=30, **kw), run=gh,
                   now=lambda: t["v"], sleep=sleep, emit=lines.append, trace=traces.append)
    return rc, lines


class Run48110959155ReplayTest(unittest.TestCase):
    """AC-CI-04a：錄製的 run 48110959155 attempt 1 ⇒ cloud-capacity；
    `gh run rerun --failed` 恰 1 次。"""

    def test_the_recorded_attempt_is_judged_capacity_by_the_annotation_rule(self) -> None:
        gh = rp.ReplayGh()
        found = capacity.judge_run(rp.cap_run(), gh)
        self.assertEqual([(e.run, e.attempt, e.job, e.rule) for e in found],
                         [(rp.RUN_CAP, 1, rp.JOB_CANCELLED, "annotation")])
        self.assertEqual(gh.reruns(), [], "判準本身不重跑")

    def test_wait_reruns_exactly_once_and_leaves_a_ci_rerun_trace(self) -> None:
        gh = _ListGh([[rp.cap_run()], [rp.cap_run()], [rp.cap_run("success", 2)]])
        traces: list[dict] = []
        rc, lines = _wait(gh, traces)
        self.assertEqual(rc, core.EXIT_PASS)
        self.assertEqual(gh.reruns(), [["gh", "run", "rerun", str(rp.RUN_CAP), "--failed"]])
        self.assertEqual(len(traces), 1)
        row = traces[0]
        self.assertEqual((row["event"], row["run"], row["attempt"], row["job"], row["rule"]),
                         ("ci_rerun", rp.RUN_CAP, 1, rp.JOB_CANCELLED, "annotation"))
        self.assertEqual(row["sha"], rp.SHA_CAP)
        self.assertTrue(lines[-1].startswith("CI_WAIT_VERDICT=pass rerun=cloud_capacity×1 sha="))

    def test_the_replay_only_reads_except_the_single_rerun(self) -> None:
        gh = _ListGh([[rp.cap_run()], [rp.cap_run("success", 2)]])
        _wait(gh, [])
        for argv in gh.calls:
            self.assertNotIn("POST", argv)
            self.assertNotIn("-X", argv)
            self.assertTrue(argv[:2] == ["gh", "api"] or argv[:3] in (
                ["gh", "run", "list"], ["gh", "run", "view"], ["gh", "run", "rerun"]), argv)

    def test_once_mode_shares_the_judgement_and_reports_pending_after_the_rerun(self) -> None:
        gh = _ListGh([[rp.cap_run()]])
        lines: list[str] = []
        rc = once.run_once(once.OnceOptions(sha=rp.SHA_CAP), run=gh, now=lambda: NOW,
                           emit=lines.append, trace=[].append)
        self.assertEqual(rc, core.EXIT_TIMEOUT)
        self.assertTrue(lines[-1].startswith("CI_WAIT_VERDICT=pending rerun=cloud_capacity×1"))
        self.assertEqual(len(gh.reruns()), 1)


class NegativeControlTest(unittest.TestCase):
    """AC-CI-04b：負控全部不重跑（真紅不得被吸收成重跑）。"""

    _REAL = object()

    def _judge(self, jobs=None, ann=None, log=_REAL, run=None):
        """`log=None`＝彙總 job 的 log 讀不到；預設用錄製的真 log。"""
        gh = rp.ReplayGh(jobs=jobs, annotations=ann)
        if log is not self._REAL:
            gh.log = log
        return capacity.judge_run(run or rp.cap_run(), gh), gh

    def _jobs(self):
        return copy.deepcopy(rp.load("run48110959155_attempt1_jobs.json"))

    def _cancelled(self, jobs):
        return next(j for j in jobs["jobs"] if j["id"] == rp.JOB_CANCELLED)

    def test_positive_control(self) -> None:
        self.assertIsNotNone(self._judge()[0])

    def test_another_job_is_a_program_failure_not_a_derived_one(self) -> None:
        jobs = self._jobs()
        jobs["jobs"].append({"id": 9, "name": "unit", "status": "completed",
                             "conclusion": "failure", "steps": [{"name": "t"}],
                             "runner_name": "GitHub Actions 7"})
        self.assertIsNone(self._judge(jobs)[0])

    def test_the_aggregate_log_has_a_non_missing_shard_problem_line(self) -> None:
        log = rp.text("run48110959155_attempt1_aggregate_logfailed.txt").replace(
            suite_shard.MISSING_SHARD_PREFIXES[1], "片 [1, 3] 的切分摘要 abc ≠ 本機重算 def")
        self.assertIsNone(self._judge(log=log)[0])

    def test_the_aggregate_log_cannot_be_read(self) -> None:
        self.assertIsNone(self._judge(log=None)[0], "任何一支 job 讀不到 ⇒ 不判容量")

    def test_annotation_unreadable_and_outside_the_queue_window(self) -> None:
        jobs = self._jobs()
        self._cancelled(jobs)["completed_at"] = "2026-12-08T17:30:00Z"
        self.assertIsNone(self._judge(jobs, ann={})[0])

    def test_annotation_unreadable_inside_the_window_falls_back_to_window(self) -> None:
        found, _gh = self._judge(ann={})
        self.assertEqual([e.rule for e in found], ["window"])

    def test_window_only_evidence_is_dropped_when_a_newer_run_exists(self) -> None:
        gh = rp.ReplayGh(annotations={})
        newer = [{"databaseId": 1, "headSha": "f" * 40, "createdAt": "2026-12-08T17:00:00Z"}]
        orig = gh.__call__

        def call(argv):
            if argv[:3] == ["gh", "run", "list"] and "--branch" in argv:
                return 0, json.dumps(newer), ""
            return orig(argv)
        self.assertIsNone(capacity.judge_run(rp.cap_run(), call))

    def test_the_cancelled_job_has_steps_or_a_runner(self) -> None:
        for key, value in (("steps", [{"name": "checkout"}]), ("runner_name", "GitHub Actions 3")):
            jobs = self._jobs()
            self._cancelled(jobs)[key] = value
            self.assertIsNone(self._judge(jobs)[0], key)

    def test_a_run_level_failure_nobody_can_explain(self) -> None:
        jobs = self._jobs()
        jobs["jobs"] = [j for j in jobs["jobs"] if j["id"] != rp.JOB_AGGREGATE]
        self.assertIsNone(self._judge(jobs, ann={})[0],
                          "只有 window 證據、無 failure 級 annotation：run 級 failure 無從解釋")
        self.assertIsNotNone(self._judge(jobs)[0],
                             "failure 級 annotation 本身就解釋了 run 級 failure（run 49592695319）")
        self.assertIsNotNone(self._judge(jobs, run=rp.cap_run("cancelled"))[0],
                             "run 級 cancelled（沒有彙總 job）仍是 CI-01 既有形態")

    def test_the_rerun_command_failing_degrades_to_plain_fail_without_a_trace(self) -> None:
        gh = _ListGh([[rp.cap_run()]], rerun_rc=1)
        traces: list[dict] = []
        rc, lines = _wait(gh, traces)
        self.assertEqual((rc, traces), (core.EXIT_FAIL, []))
        self.assertTrue(lines[-1].startswith(f"CI_WAIT_VERDICT=fail sha={rp.SHA_CAP}"))

    def test_the_third_rerun_of_the_same_sha_is_exhausted(self) -> None:
        gh = _ListGh([[rp.cap_run(attempt=1)], [rp.cap_run(attempt=2)], [rp.cap_run(attempt=3)]])
        traces: list[dict] = []
        rc, lines = _wait(gh, traces)
        self.assertEqual(rc, core.EXIT_FAIL)
        self.assertEqual(len(gh.reruns()), capacity.QUEUE_RERUN_MAX)
        last = lines[-1]
        self.assertIn("reason=cloud_capacity_exhausted", last)
        self.assertIn("category=cloud-capacity", last)

    def test_a_pure_window_exhaustion_keeps_the_ci01_reason_code(self) -> None:
        jobs = {"jobs": [{"id": 1, "conclusion": "cancelled", "steps": [], "runner_name": "",
                          "created_at": "2026-12-08T16:50:40Z",
                          "completed_at": "2026-12-08T17:05:41Z", "head_branch": "main",
                          "head_sha": rp.SHA_CAP}]}
        gh = _ListGh([[rp.cap_run("cancelled", a)] for a in (1, 2, 3)], jobs=jobs,
                     annotations={})
        rc, lines = _wait(gh, [])
        self.assertEqual(rc, core.EXIT_FAIL)
        self.assertIn("reason=queue_timeout_exhausted", lines[-1])


class Run49592695319AllCancelledTest(unittest.TestCase):
    """OI-20261216-003：全部非綠 job 都是容量取消（含彙總 job 自己也沒拿到 runner）、
    GitHub 因 failure 級 annotation 把 run 級判成 `failure`。
    WHY：舊判準要求 run 級 failure 必須有「缺片衍生失敗」job 解釋，此形態沒有 ⇒ 被當成沒人解釋的
    紅而不重跑、成因類別落成 unknown。夾具＝run 49592695319 attempt 1 的真 jobs／annotations。"""

    @staticmethod
    def _gh():
        jobs = rp.load("run49592695319_attempt1_jobs.json")
        return rp.ReplayGh(jobs=jobs, annotations=rp.load(
            "run49592695319_attempt1_annotations.json"), log="")

    @staticmethod
    def _run(conclusion="failure", attempt=1):
        return {"databaseId": 49592695319, "workflowName": "macos-compat-ci",
                "status": "completed", "conclusion": conclusion, "headSha": rp.SHA_CAP,
                "attempt": attempt}

    def test_run_level_failure_with_only_capacity_jobs_is_capacity(self) -> None:
        found = capacity.judge_run(self._run(), self._gh())
        self.assertEqual(sorted(e.job for e in found),
                         [152714160554, 152714161148, 152714161422, 152726060153])
        self.assertEqual({e.rule for e in found}, {"annotation"})

    def test_wait_reruns_failed_and_ends_pass_instead_of_unknown_fail(self) -> None:
        gh = _ListGh([[self._run()], [self._run("success", 2)]], jobs=self._gh().jobs,
                     annotations=self._gh().ann, log="")
        traces: list[dict] = []
        rc, lines = _wait(gh, traces)
        self.assertEqual(rc, core.EXIT_PASS)
        self.assertEqual(gh.reruns(), [["gh", "run", "rerun", "49592695319", "--failed"]])
        self.assertTrue(lines[-1].startswith("CI_WAIT_VERDICT=pass rerun=cloud_capacity×1"))
        self.assertNotIn("category=unknown", lines[-1])

    def test_a_real_failure_job_next_to_the_capacity_ones_is_still_red(self) -> None:
        gh = self._gh()
        gh.jobs["jobs"].append({"id": 9, "name": "unit", "status": "completed",
                                "conclusion": "failure", "steps": [{"name": "t"}],
                                "runner_name": "GitHub Actions 7"})
        self.assertIsNone(capacity.judge_run(self._run(), gh))


class MarkerSingleHomeTest(unittest.TestCase):
    """AC-CI-04c：缺片字樣同源——`merge_records` 的每一條缺片 problems 都以常數組開頭。"""

    def _tests(self):
        mod = {"__module__": "test_ciwait_capacity_synth", "test_a": lambda s: None,
               "test_b": lambda s: None}
        classes = [type(f"T{i}", (unittest.TestCase,), dict(mod)) for i in range(3)]
        return [c(m) for c in classes for m in ("test_a", "test_b")]

    def _records(self, tests, directory: Path, *, drop=None, mutate=None):
        import dispatch_granularity
        units = dispatch_granularity.suite_dispatch_units(tests)
        assign = suite_shard.plan(units, 3)
        sha = suite_shard.plan_digest(assign)
        for i in (1, 2, 3):
            if i == drop:
                continue
            ids = sorted(t.id() for t in tests
                         if assign[dispatch_granularity.dispatch_key(t)] == i)
            rec = {"shard": [i, 3], "plan_sha": sha, "planned_ids": ids,
                   "tests_run": len(ids), "skipped": [], "platform": sys.platform}
            if mutate:
                mutate(i, rec)
            (directory / f"shard-{i}-of-3.json").write_text(json.dumps(rec), encoding="utf-8")
        return assign

    def test_every_missing_shard_problem_starts_with_a_registered_prefix(self) -> None:
        tests = self._tests()
        with tempfile.TemporaryDirectory() as td:
            _m, empty = suite_shard.merge_records(Path(td), tests)
            self.assertEqual(len(empty), 1)
            import dispatch_granularity
            owner = suite_shard.plan(dispatch_granularity.suite_dispatch_units(tests), 3)
            full = self._records(tests, Path(td), drop=next(iter(owner.values())))
            _m, probs = suite_shard.merge_records(Path(td), tests)
        self.assertTrue(full)
        self.assertGreaterEqual(len(probs), 2, probs)
        for line in empty + probs:
            self.assertTrue(line.startswith(suite_shard.MISSING_SHARD_PREFIXES), line)
        self.assertTrue(any(p.startswith(suite_shard.MISSING_SHARD_PREFIXES[0]) for p in probs))
        self.assertTrue(any(p.startswith(suite_shard.MISSING_SHARD_PREFIXES[1]) for p in probs))
        self.assertTrue(empty[0].startswith(suite_shard.MISSING_SHARD_PREFIXES[2]))

    def test_a_plan_digest_mismatch_is_not_a_missing_shard_line(self) -> None:
        tests = self._tests()
        with tempfile.TemporaryDirectory() as td:
            self._records(tests, Path(td),
                          mutate=lambda i, r: r.update(plan_sha="deadbeef0000") if i == 1 else None)
            _m, probs = suite_shard.merge_records(Path(td), tests)
        self.assertTrue(probs)
        self.assertFalse(any(p.startswith(suite_shard.MISSING_SHARD_PREFIXES) for p in probs),
                         "切分摘要不符是真壞掉，不是容量取消的衍生失敗")

    def test_the_prefixes_cover_the_real_aggregate_log_verbatim(self) -> None:
        lines = capacity_problem_lines(rp.text("run48110959155_attempt1_aggregate_logfailed.txt"))
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertTrue(line.startswith(suite_shard.MISSING_SHARD_PREFIXES), line)

    def test_census_and_capacity_both_go_through_the_constants(self) -> None:
        census_src = (_REPO / "tools" / "shard_census.py").read_text(encoding="utf-8")
        self.assertIn("suite_shard.SELFCHECK_HEADER_PREFIX", census_src)
        self.assertIn("suite_shard.PROBLEM_LINE_PREFIX", census_src)
        self.assertEqual([], [ln for ln in census_src.splitlines() if "分片機制自檢失敗" in ln])
        cap_src = (_REPO / "tools" / "lib" / "ciwait" / "capacity.py").read_text(encoding="utf-8")
        self.assertIn("suite_shard.MISSING_SHARD_PREFIXES", cap_src)
        for needle in ("各片聯集", "分片紀錄不完整", "沒有任何分片紀錄"):
            self.assertEqual([], [ln for ln in cap_src.splitlines() if needle in ln], needle)


def capacity_problem_lines(log_text: str) -> list[str]:
    """用 `ghio.log_lines` 還原內容行後取自檢標頭之下的問題行（與 `capacity` 同一剖析法）。"""
    from lib.ciwait import ghio
    lines = ghio.log_lines(log_text)
    head = next(i for i, ln in enumerate(lines)
                if ln.startswith(suite_shard.SELFCHECK_HEADER_PREFIX))
    out = []
    for ln in lines[head + 1:]:
        if not ln.startswith(suite_shard.PROBLEM_LINE_PREFIX):
            break
        out.append(ln[len(suite_shard.PROBLEM_LINE_PREFIX):])
    return out


class RerunBudgetSharedTest(unittest.TestCase):
    """AC-CI-04d：重跑配額跨行程——`wait` 與兩次 `once` 各是獨立行程（共用痕跡檔讀回去重）合計 ≤2；
    同一 (run, attempt) 不重複重跑。"""

    def test_three_independent_processes_share_one_budget_of_two(self) -> None:
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": td}):
            total = []
            gh1 = _ListGh([[rp.cap_run(attempt=1)], [rp.cap_run("success", 2)]])
            lines: list[str] = []
            rc = core.wait(core.Options(sha=rp.SHA_CAP, interval_sec=1, grace_min=0), run=gh1,
                           now=lambda: NOW, sleep=lambda s: None, emit=lines.append)
            self.assertEqual(rc, core.EXIT_PASS)
            total += gh1.reruns()

            def once_run(listing):
                gh = _ListGh([listing])
                out: list[str] = []
                rc = once.run_once(once.OnceOptions(sha=rp.SHA_CAP), run=gh, now=lambda: NOW,
                                   emit=out.append)
                return rc, out[-1], gh.reruns()

            rc2, last2, r2 = once_run([rp.cap_run(attempt=2)])
            total += r2
            self.assertEqual((rc2, len(r2)), (core.EXIT_TIMEOUT, 1), last2)
            rc3, last3, r3 = once_run([rp.cap_run(attempt=2)])
            self.assertEqual((rc3, r3), (core.EXIT_TIMEOUT, []), "同一 (run, attempt) 不重複重跑")
            rc4, last4, r4 = once_run([rp.cap_run(attempt=3)])
            total += r4
            self.assertEqual((rc4, r4), (core.EXIT_FAIL, []))
            # OI-20261217-029：即時額度用完不再判 exhausted（永久放棄），改退避等待（15 分未到）
            self.assertIn("reason=cloud_capacity_backoff", last4)
            self.assertEqual(len(total), capacity.QUEUE_RERUN_MAX, "跨行程合計不得超過上限")
            rows = capacity.read_trace_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r["batch"] for r in rows}), 2)


class RerunSingleHomeTest(unittest.TestCase):
    """AC-CI-04e：`gh run rerun` 的 argv 字面只准出現在 `capacity.py`；`core` 委派它。"""

    def test_the_rerun_literal_lives_only_in_capacity(self) -> None:
        hits = []
        for base in (_REPO / "tools" / "lib", _REPO / "tools"):
            for path in base.rglob("*.py"):
                if "tests" in path.parts or path in hits:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.List) and any(
                            isinstance(e, ast.Constant) and e.value == "rerun" for e in node.elts) \
                            and any(isinstance(e, ast.Constant) and e.value == "gh"
                                    for e in node.elts):
                        hits.append(path)
        self.assertEqual({p.name for p in hits}, {"capacity.py"}, hits)

    def test_core_delegates_the_judgement_to_capacity(self) -> None:
        src = (_REPO / "tools" / "lib" / "ciwait" / "core.py").read_text(encoding="utf-8")
        self.assertIn("capacity.handle(", src)
        self.assertEqual([], [ln for ln in src.splitlines() if "queue_rerun" in ln],
                         "舊的就地重跑函式已移除，不留第二份")


def _hr(rid, conclusion="failure", sha="a" * 40, created="2026-12-10T10:00:00Z",
        wf="macos-compat-ci"):
    return {"databaseId": rid, "workflowName": wf, "conclusion": conclusion,
            "status": "completed", "headSha": sha, "headBranch": "main",
            "createdAt": created, "attempt": 1}


class _HealGh:
    """假 gh／git：`capacity=True` 時每個 run 的 jobs／annotations 讀成容量取消；否則 api 讀不到
    （judge_run 保守回 None＝真缺陷類）。記下全部呼叫。"""

    def __init__(self, listing, *, capacity=False, rerun_rc=0):
        self.listing, self.capacity, self.rerun_rc = listing, capacity, rerun_rc
        self.calls: list[list[str]] = []

    def reruns(self):
        return [c for c in self.calls if c[:3] == ["gh", "run", "rerun"]]

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:3] == ["gh", "run", "rerun"]:
            return self.rerun_rc, "", "denied" if self.rerun_rc else ""
        if argv[:3] == ["gh", "run", "list"]:
            return 0, json.dumps(self.listing), ""
        if argv[:2] == ["git", "merge-base"]:
            return 0, "", ""
        if self.capacity and argv[:2] == ["gh", "api"]:
            if argv[2].endswith("/annotations"):
                return 0, json.dumps([{"message": "not acquired by Runner"}]), ""
            job = {"id": 7, "conclusion": "cancelled", "steps": [], "runner_name": "",
                   "created_at": "2026-12-10T10:00:00Z", "completed_at": "2026-12-10T10:15:00Z"}
            return 0, json.dumps({"jobs": [job]}), ""
        if argv[:2] == ["gh", "api"] and "/attempts/" in argv[2]:
            rid = int(argv[2].split("/runs/")[1].split("/")[0])
            ok = any(r["databaseId"] == rid and r["conclusion"] == "success" for r in self.listing)
            job = {"id": 7, "name": "test", "conclusion": "success" if ok else "failure"}
            return 0, json.dumps({"jobs": [job]}), ""
        return 1, "", "no"


class HealRedTest(unittest.TestCase):
    """AC-CI-15：紅轉綠＝對 main 上尚未轉綠的紅 run 發 `rerun --failed`（不分類別）；容量類吃
    `QUEUE_RERUN_MAX`，其餘每 run 一次；dry-run 不發；重跑後仍紅要列修復提交或「尚未修復」。"""

    def _heal(self, gh, ledger, dry_run=False):
        from lib.ciwait import heal
        lines: list[str] = []
        rc = heal.heal_main_reds(since_days=14, branch="main", dry_run=dry_run, run=gh,
                                 emit=lines.append, ledger=ledger, now=lambda: NOW)
        return rc, lines

    def test_defect_run_is_rerun_once_then_reported_still_red(self):
        green = _hr(9, "success", "b" * 40, "2026-12-11T10:00:00Z")
        gh = _HealGh([_hr(1), green])
        ledger = capacity.RerunLedger(lambda _row: None)
        rc, lines = self._heal(gh, ledger)
        self.assertEqual((rc, gh.reruns()), (0, [["gh", "run", "rerun", "1", "--failed"]]))
        self.assertIn("rerun=1 ", lines[-1])
        rc, lines = self._heal(gh, ledger)  # 第二次：不再重跑，列修復提交
        self.assertEqual(len(gh.reruns()), 1)
        self.assertIn("still_red=1", lines[-1])
        self.assertIn("重跑後仍紅；修復提交＝" + "b" * 12, lines[0])

    def test_unfixed_red_says_not_yet_fixed(self):
        gh = _HealGh([_hr(1)])
        ledger = capacity.RerunLedger(lambda _row: None)
        self._heal(gh, ledger)
        _rc, lines = self._heal(gh, ledger)
        self.assertIn("重跑後仍紅；尚未修復", lines[0])
        self.assertIn("unfixed=1", lines[-1])

    def test_dry_run_neither_reruns_nor_records(self):
        gh = _HealGh([_hr(1)])
        ledger = capacity.RerunLedger(lambda _row: None)
        _rc, lines = self._heal(gh, ledger, dry_run=True)
        self.assertEqual((gh.reruns(), ledger.heal_run_ids()), ([], set()))
        self.assertIn("would_rerun=1", lines[-1])

    def test_capacity_run_shares_the_per_sha_budget(self):
        gh = _HealGh([{**_hr(1, "cancelled"), "attempt": 3}], capacity=True)
        ledger = capacity.RerunLedger(lambda _row: None)
        _rc, lines = self._heal(gh, ledger)
        self.assertEqual(len(gh.reruns()), 1)
        self.assertEqual(ledger.used("a" * 40), 1)
        for n in range(capacity.QUEUE_RERUN_MAX):  # 用盡預算（不同 batch）
            ledger.record({"event": capacity.EVENT_ANNOTATION, "sha": "a" * 40,
                           "run": 100 + n, "attempt": 1, "batch": f"x{n}"})
        gh2 = _HealGh([_hr(2, "cancelled")], capacity=True)
        _rc, lines = self._heal(gh2, ledger)
        self.assertEqual(gh2.reruns(), [])  # 預算用完：不立即重跑，進退避（OI-20261217-029）
        self.assertIn("backoff_wait=1", lines[-1])

    def test_red_with_a_later_green_of_same_sha_is_already_healed(self):
        gh = _HealGh([_hr(1), _hr(2, "success", created="2026-12-10T12:00:00Z")])
        _rc, lines = self._heal(gh, capacity.RerunLedger(lambda _row: None))
        self.assertEqual(gh.reruns(), [])
        self.assertIn("red=0", lines[-1])

    def test_rerun_failure_is_rc1_and_not_recorded(self):
        gh = _HealGh([_hr(1)], rerun_rc=1)
        ledger = capacity.RerunLedger(lambda _row: None)
        rc, lines = self._heal(gh, ledger)
        self.assertEqual((rc, ledger.heal_run_ids()), (1, set()))
        self.assertIn("failed=1", lines[-1])

    def test_sweep_evidence_carries_rerun_and_fixed_by(self):
        from lib.openitems import ci_check
        res = ci_check.CiResult(0, {"green": "A=11@bbbb", "heal": "rerun:1,2+fixed_by:bbbb"})
        self.assertEqual(ci_check.evidence_of({"ci": "a" * 40}, res),
                         "ci green since " + "a" * 12 + ": A=11@bbbb rerun=1,2 fixed_by=bbbb")
        bare = ci_check.CiResult(0, {"green": "A=11@bbbb"})
        self.assertTrue(ci_check.evidence_of({"ci": "a" * 40}, bare).endswith("A=11@bbbb"))

    def test_unreadable_listing_is_rc3(self):
        rc, lines = self._heal(lambda argv: (1, "", "x"), capacity.RerunLedger(lambda _r: None))
        self.assertEqual(rc, 3)
        self.assertTrue(lines[-1].startswith("CI_HEAL_VERDICT=no-runs"))


def _ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


def _spent(ledger, rid=1, sha="a" * 40, at_min=20.0):
    """即時預算（QUEUE_RERUN_MAX 輪）已用完；最後一輪在 `at_min` 分前。"""
    for n in range(capacity.QUEUE_RERUN_MAX):
        ledger.record({"event": capacity.EVENT_ANNOTATION, "sha": sha, "run": rid,
                       "attempt": n + 1, "batch": f"b{n}", "at": _ago(at_min + 30 - 30 * n)})


class BackoffPlanTest(unittest.TestCase):
    """AC-CI-19a／b：退避表 15→30→60→120（之後每 120）分、同 attempt 不重發、24 小時升級。
    WHY（OI-20261217-029）：run 50012001015 即時兩輪後被判 exhausted＝永久放棄，3 小時無人碰。"""

    def _plan(self, rows, attempt=3, created=None):
        from lib.ciwait import backoff
        r = {"databaseId": 1, "attempt": attempt, **({"createdAt": created} if created else {})}
        return backoff.plan(r, rows, NOW)

    def test_schedule_counts_from_the_last_rerun_of_that_run(self):
        from lib.ciwait import backoff
        cap = [{"event": "ci_rerun", "run": 1, "attempt": 2, "at": _ago(14)}]
        self.assertEqual(self._plan(cap).action, "wait")
        self.assertEqual(self._plan([{**cap[0], "at": _ago(15)}]).action, "due")
        for step, wait in enumerate((30, 60, 120, 120), start=1):
            rows = [{"event": backoff.EVENT_BACKOFF, "run": 1, "attempt": 2 + k,
                     "at": _ago(wait if k == step - 1 else 500)} for k in range(step)]
            self.assertEqual(self._plan(rows, attempt=2 + step).action, "due", (step, wait))
            rows[-1]["at"] = _ago(wait - 1)
            self.assertEqual(self._plan(rows, attempt=2 + step).action, "wait", (step, wait))

    def test_same_attempt_already_backoff_rerun_is_awaiting(self):
        from lib.ciwait import backoff
        rows = [{"event": backoff.EVENT_BACKOFF, "run": 1, "attempt": 3, "at": _ago(300)}]
        self.assertEqual(self._plan(rows, attempt=3).action, "awaiting")

    def test_escalates_after_24_hours_from_the_first_trace(self):
        rows = [{"event": "ci_rerun", "run": 1, "attempt": 1, "at": _ago(24 * 60 + 1)}]
        self.assertEqual(self._plan(rows).action, "escalated")
        self.assertEqual(self._plan([], created=_ago(24 * 60)).action, "escalated")


class HealBackoffTest(unittest.TestCase):
    """AC-CI-19c～f：`--heal-red` 在即時預算用完後走退避（修前：一律 `exhausted`、不再碰）。"""

    def _heal(self, gh, ledger, dry_run=False):
        from lib.ciwait import heal
        lines: list[str] = []
        heal.heal_main_reds(since_days=14, branch="main", dry_run=dry_run, run=gh,
                            emit=lines.append, ledger=ledger, now=lambda: NOW)
        return lines

    def test_due_run_is_rerun_with_a_trace_then_awaits_github(self):
        from lib.ciwait import backoff
        ledger = capacity.RerunLedger(lambda _row: None)
        _spent(ledger)
        gh = _HealGh([{**_hr(1, "cancelled"), "attempt": 3}], capacity=True)
        lines = self._heal(gh, ledger)
        self.assertEqual(gh.reruns(), [["gh", "run", "rerun", "1", "--failed"]])
        self.assertIn("backoff_rerun=1", lines[-1])
        row = [r for r in ledger.run_rows(1) if r["event"] == backoff.EVENT_BACKOFF]
        self.assertEqual([(r["attempt"], r["step"]) for r in row], [(3, 1)])
        lines = self._heal(gh, ledger)  # GitHub 尚未翻 attempt：不得重發
        self.assertEqual(len(gh.reruns()), 1)
        self.assertIn("awaiting=1", lines[-1])

    def test_not_yet_due_waits_and_says_when(self):
        ledger = capacity.RerunLedger(lambda _row: None)
        _spent(ledger, at_min=5)
        gh = _HealGh([{**_hr(1, "cancelled"), "attempt": 3}], capacity=True)
        lines = self._heal(gh, ledger)
        self.assertEqual(gh.reruns(), [])
        self.assertIn("backoff_wait=1", lines[-1])
        self.assertIn("退避中，下一次重跑不早於", lines[0])

    def test_over_24_hours_escalates_once_and_stops_rerunning(self):
        from lib.ciwait import backoff
        ledger = capacity.RerunLedger(lambda _row: None)
        _spent(ledger, at_min=24 * 60)
        gh = _HealGh([{**_hr(1, "cancelled"), "attempt": 3}], capacity=True)
        self._heal(gh, ledger)
        lines = self._heal(gh, ledger)
        self.assertEqual(gh.reruns(), [])
        self.assertIn("escalated=1", lines[-1])
        self.assertIn("人工清單", lines[0])
        esc = [r for r in ledger.run_rows(1) if r["event"] == backoff.EVENT_ESCALATED]
        self.assertEqual(len(esc), 1)

    def test_dry_run_reports_would_rerun_without_trace(self):
        ledger = capacity.RerunLedger(lambda _row: None)
        _spent(ledger)
        before = len(ledger.run_rows(1))
        gh = _HealGh([{**_hr(1, "cancelled"), "attempt": 3}], capacity=True)
        lines = self._heal(gh, ledger, dry_run=True)
        self.assertEqual((gh.reruns(), len(ledger.run_rows(1))), ([], before))
        self.assertIn("would_rerun=1", lines[-1])


class OnceBackoffTest(unittest.TestCase):
    """AC-CI-20a／b：OIR CI 驅動器每一跳（`ci_wait --once`）在即時預算用完後：到點 ⇒ 退避重跑、
    回 pending；未到點 ⇒ 判 fail `reason=cloud_capacity_backoff`（修前為 exhausted）。"""

    def _once(self, at_min):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": td}):
            for n in range(capacity.QUEUE_RERUN_MAX):
                capacity.trace_to_file({"event": capacity.EVENT_ANNOTATION, "sha": rp.SHA_CAP,
                                        "run": rp.RUN_CAP, "attempt": n + 1, "batch": f"b{n}",
                                        "at": _ago(at_min)})
            gh = _ListGh([[rp.cap_run(attempt=3)]])
            out: list[str] = []
            rc = once.run_once(once.OnceOptions(sha=rp.SHA_CAP), run=gh, now=lambda: NOW,
                               emit=out.append)
            rows = capacity.read_trace_rows()
        return rc, out[-1], gh.reruns(), rows

    def test_due_backoff_reruns_and_is_pending(self):
        rc, last, reruns, rows = self._once(20)
        self.assertEqual((rc, len(reruns)), (core.EXIT_TIMEOUT, 1), last)
        self.assertIn("rerun=capacity_backoff×1", last)
        self.assertEqual([r["event"] for r in rows][-1], capacity.EVENT_BACKOFF)

    def test_waiting_backoff_is_red_with_the_backoff_reason(self):
        rc, last, reruns, _rows = self._once(5)
        self.assertEqual((rc, reruns), (core.EXIT_FAIL, []))
        self.assertIn("reason=cloud_capacity_backoff", last)
        self.assertIn("category=cloud-capacity", last)

def _mr(rid, wf, conclusion, *, created_min, updated_min=None, status="completed", attempt=1):
    return {"databaseId": rid, "workflowName": wf, "conclusion": conclusion, "status": status,
            "headSha": "c" * 40, "headBranch": "main", "attempt": attempt,
            "createdAt": _ago(created_min), "updatedAt": _ago(
                created_min if updated_min is None else updated_min)}


class MainRedJudgeTest(unittest.TestCase):
    """AC-CI-21a～c：main 紅哨判準（`ciwait.mainred`；watch `ci_red` 與 `--main-red` 共用）。
    WHY（OI-20261217-029）：c6aade97 紅約 3 小時、掌舵者先於主控發現——主控身上沒有任何訊號。"""

    def _judge(self, runs, minutes=30.0):
        from lib.ciwait import mainred
        return [(r.workflow, r.run) for r in mainred.judge(runs, NOW, minutes)]

    def test_only_the_latest_run_of_each_workflow_counts(self):
        runs = [_mr(1, "A", "failure", created_min=200), _mr(2, "A", "success", created_min=100),
                _mr(3, "B", "failure", created_min=90, updated_min=40),
                _mr(4, "C", None, created_min=50, status="in_progress"),
                _mr(5, "C", "failure", created_min=300)]
        self.assertEqual(self._judge(runs), [("B", 3)])

    def test_threshold_is_inclusive_and_measured_from_updated_at(self):
        self.assertEqual(self._judge([_mr(1, "A", "cancelled", created_min=99,
                                          updated_min=29.9)]), [])
        self.assertEqual(self._judge([_mr(1, "A", "cancelled", created_min=99,
                                          updated_min=30)]), [("A", 1)])

    def test_env_threshold_may_only_be_lowered(self):
        from lib.ciwait import mainred
        said: list[str] = []
        key = mainred.THRESHOLD_ENV
        self.assertEqual(mainred.threshold_minutes({}), 30.0)
        self.assertEqual(mainred.threshold_minutes({key: "10"}), 10.0)
        for bad in ("45", "abc", "0"):
            self.assertEqual(mainred.threshold_minutes({key: bad}, warn=said.append), 30.0)
        self.assertEqual(len(said), 3)
        self.assertIn("只准下修", said[0])


class _MainRedGh:
    def __init__(self, runs, rc=0):
        self.runs, self.rc, self.calls = runs, rc, 0

    def __call__(self, argv):
        self.calls += 1
        assert argv[:3] == ["gh", "run", "list"], argv
        return (self.rc, json.dumps(self.runs), "") if self.rc == 0 else (1, "", "offline")


class MainRedProbeTest(unittest.TestCase):
    """AC-CI-21d～g：watch 探針——無快取起手延後、每 10 分至多一次 gh、閂鎖只在真叫醒後寫、
    gh 讀不到＝不判且不每輪重打。"""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        patcher = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": td.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.t = NOW.timestamp()

    def _probe(self, gh, started_ago=0.0):
        from lib.ciwait import mainred
        return mainred.WatchProbe(self.t - started_ago, run=gh, env={},
                                  now_fn=lambda: self.t)

    def test_first_probe_waits_without_cache_then_fires_and_latches_after_settle(self):
        gh = _MainRedGh([_mr(7, "macos-compat-ci", "failure", created_min=200, updated_min=60)])
        probe = self._probe(gh)
        self.assertIsNone(probe())
        self.assertEqual(gh.calls, 0, "起手不打網路")
        self.t += 121
        detail = probe()
        self.assertIn("macos-compat-ci run=7", detail)
        self.assertEqual(gh.calls, 1)
        self.assertIsNotNone(probe(), "未 settle（別的事件搶先）⇒ 下一輪仍判")
        probe.settle()
        self.assertIsNone(probe(), "settle 後同 attempt 閂鎖")
        self.assertEqual(gh.calls, 1, "10 分內共用快取")
        self.t += 121 * 60
        self.assertIsNotNone(probe(), "120 分後仍紅再叫")

    def test_unreadable_gh_is_no_verdict_and_is_cached(self):
        gh = _MainRedGh([], rc=1)
        probe = self._probe(gh, started_ago=600)
        self.assertIsNone(probe())
        self.assertIsNone(probe())
        self.assertEqual(gh.calls, 1)

    def test_cli_main_reports_the_same_judgement(self):
        from lib.ciwait import mainred
        out: list[str] = []
        gh = _MainRedGh([_mr(7, "A", "failure", created_min=99, updated_min=45)])
        rc = mainred.cli_main(branch="main", run=gh, emit=out.append, now=lambda: NOW, env={})
        self.assertEqual(rc, 0)
        self.assertEqual(out[-1], "CI_MAIN_RED_VERDICT=red red=1 minutes=30")
        rc = mainred.cli_main(branch="main", run=_MainRedGh([], rc=1), emit=out.append, env={})
        self.assertEqual((rc, out[-1]), (3, "CI_MAIN_RED_VERDICT=unknown reason=query_failed"))

if __name__ == "__main__":
    unittest.main()
