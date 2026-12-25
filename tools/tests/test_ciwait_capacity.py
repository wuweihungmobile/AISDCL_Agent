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
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(_REPO / "tools" / "tests"))

import _ciwait_replay as rp  # noqa: E402

from lib import suite_shard  # noqa: E402
from lib.ciwait import capacity, classify, core, once  # noqa: E402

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


class _MixedGh:
    """三支 run：沒拿到機器（window 形態）、429 限流、真的測試紅。重跑過的那支下一次清單轉綠。"""

    RUNS = {"macos-ci": 11, "backend-ci": 22, "unit-ci": 33}

    def __init__(self, green_after_rerun: bool = True):
        self.calls: list[list[str]] = []
        self.green_after_rerun = green_after_rerun
        self.moved: set[int] = set()

    def reruns(self) -> list[int]:
        return [int(c[3]) for c in self.calls if c[:3] == ["gh", "run", "rerun"]]

    def _row(self, name: str, rid: int) -> dict:
        ok = rid in self.moved
        return {"databaseId": rid, "workflowName": name, "status": "completed",
                "conclusion": "success" if ok else "failure", "headSha": rp.SHA_CAP,
                "headBranch": "main", "attempt": 1 + self.reruns().count(rid)}

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:3] == ["gh", "run", "list"]:
            rows = [self._row(n, i) for n, i in self.RUNS.items()]
            return 0, json.dumps([] if "--branch" in argv else rows), ""
        if argv[:2] == ["gh", "api"] and "/jobs" in argv[2]:
            rid = int(argv[2].split("/")[-4])
            job = {"id": rid * 10, "name": "j", "conclusion": "failure",
                   "steps": [{"name": "s"}], "runner_name": "r", "head_branch": "main",
                   "head_sha": rp.SHA_CAP}
            if rid == 11:
                job.update(conclusion="cancelled", steps=[], runner_name="",
                           created_at="2026-12-08T16:50:40Z", completed_at="2026-12-08T17:05:41Z")
            return 0, json.dumps({"jobs": [job]}), ""
        if argv[:2] == ["gh", "api"] and "/annotations" in argv[2]:
            msg = "The job was not acquired by Runner of type hosted"
            return 0, json.dumps([{"message": msg}]), ""
        if argv[:4] == ["gh", "run", "view", "--job"]:
            body = ("> Could not GET https://repo.example/x. Received status code 429\n##[error]x"
                    if argv[4] == "220" else "===== FAIL: a.B.test_x =====\nAssertionError")
            return 0, body, ""
        if argv[:3] == ["gh", "run", "rerun"]:
            if self.green_after_rerun:
                self.moved.add(int(argv[3]))
            return 0, "", ""
        return 1, "", "unexpected"


class MixedExternalAndRealRedTest(unittest.TestCase):
    """OI-20261209-006：外部紅逐支重跑。WHY：舊作法只要有一支不是容量紅就整包放棄，12-24 19:50
    的預跑（429＋沒機器＋其他紅並存）75 分全廢。"""

    def test_only_the_external_runs_are_rerun_and_the_verdict_stays_red(self) -> None:
        gh, lines = _MixedGh(), []
        rc = core.wait(core.Options(sha=rp.SHA_CAP, interval_sec=30), run=gh, now=lambda: NOW,
                       sleep=lambda _s: None, emit=lines.append, trace=[].append)
        self.assertEqual(rc, core.EXIT_FAIL)
        self.assertEqual(sorted(gh.reruns()), [11, 22], "真紅（33）一律不重跑")
        self.assertIn("rerun=cloud_capacity+external×1", lines[-1])
        self.assertNotIn("external=", lines[-1], "外部那幾支已轉綠")

    def test_external_stays_listed_when_the_budget_is_spent(self) -> None:
        gh, lines, traces = _MixedGh(green_after_rerun=False), [], []
        ledger_rows = [{"event": "ci_rerun", "sha": rp.SHA_CAP, "batch": str(i), "run": rid,
                        "attempt": 9 + i}
                       for i in range(capacity.QUEUE_RERUN_MAX) for rid in (11, 22)]
        ledger = capacity.RerunLedger(traces.append)
        for row in ledger_rows:
            ledger.record(row)
        bad = {n: gh._row(n, i) for n, i in gh.RUNS.items()}
        got = capacity.handle(bad, sha=rp.SHA_CAP, run=gh, ledger=ledger, now=lambda: NOW,
                              say=lines.append)
        self.assertEqual((got.verdict, sorted(got.external)), ("other", ["backend-ci", "macos-ci"]))
        self.assertEqual(gh.reruns(), [], "次數上限沿用 QUEUE_RERUN_MAX，不放大")
        line = core.format_verdict("fail", sha="x", runs=3, external=got.external)
        self.assertTrue(line.endswith("external=backend-ci,macos-ci"), line)

    def test_a_spent_external_red_is_not_labelled_as_cloud_capacity(self) -> None:
        gh, lines = _MixedGh(green_after_rerun=False), []
        gh.RUNS = {"macos-ci": 11, "backend-ci": 22}
        rc = core.wait(core.Options(sha=rp.SHA_CAP, interval_sec=30), run=gh, now=lambda: NOW,
                       sleep=lambda _s: None, emit=lines.append, trace=[].append)
        self.assertEqual(rc, core.EXIT_FAIL)
        self.assertIn("reason=external_exhausted", lines[-1])
        self.assertNotIn("cloud-capacity", lines[-1])

    def test_a_job_with_named_failures_is_not_external_even_with_a_429_line(self) -> None:
        def run(argv):
            return (0, "> Could not GET x: status code 429\n##[error]x\n" + tail, "")
        for tail, want in (("===== FAIL: a.B.test_x =====", False), ("", True)):
            self.assertIs(capacity._is_external_failure({"id": 1}, run), want)


#: run 51574647417 attempt 1（backend job）真 log 的失敗步驟，去時間戳；中段同形重複的相依省略。
RUN_51574647417 = """\
##[group]Run actions/setup-java@v5
with:
  distribution: temurin
##[endgroup]
##[group]Run sh gradlew clean build --no-daemon --parallel
\x1b[36;1msh gradlew clean build --no-daemon --parallel\x1b[0m
shell: /usr/bin/bash -e {0}
##[endgroup]
Downloading https://services.gradle.org/distributions/gradle-9.8.1-bin.zip
Daemon will be stopped at the end of the build

FAILURE: Build failed with an exception.

* What went wrong:
A problem occurred configuring root project 'console'.
> Could not resolve all artifacts for configuration 'classpath'.
   > Could not resolve org.springframework:spring-core:7.0.10.
      > Could not resolve org.springframework:spring-core:7.0.10.
         > Could not get resource 'https://plugins.gradle.org/m2/spring-core-7.0.10.pom'.
            > Could not GET 'https://repo.maven.apache.org/maven2/spring-core-7.0.10.pom'.
               > Received status code 429 from server: Too Many Requests

* Try:
> Run with --stacktrace option to get the stack trace.

BUILD FAILED in 17s
##[error]Process completed with exit code 1.
Post job cleanup.
"""


class ExternalNeedsADownloadTest(unittest.TestCase):
    """S4 洞 3：真缺陷的 log 帶「HTTP 503」不得當外部因素（`classify.external_log`）。"""

    def step(self, command, body, end="##[error]Process completed with exit code 1."):
        script = "\n".join(f"\x1b[36;1m{ln}\x1b[0m" for ln in command.split("\n"))
        first = command.split("\n")[0]
        return f"##[group]Run {first}\n{script}\nshell: bash\n##[endgroup]\n{body}\n{end}\n"

    def ask(self, *steps):
        return classify.external_log("".join(steps).splitlines())

    def test_the_real_429_run_is_still_external(self) -> None:
        self.assertTrue(self.ask(RUN_51574647417))

    def test_the_same_words_from_our_own_program_are_a_defect(self) -> None:
        body = "health check answered HTTP 503"
        self.assertFalse(self.ask(self.step("bash scripts/smoke.sh", body)))
        self.assertFalse(self.ask(self.step("npm ci\nnpm run build", body)), "混著別的指令")
        self.assertTrue(self.ask(self.step("npm ci", body)), "整個步驟只有裝相依")
        self.assertTrue(self.ask(self.step("actions/checkout@v5", body)))

    def test_once_tests_run_in_the_step_nothing_is_external(self) -> None:
        noise = "> Could not GET 'http://localhost/x'.\n> Received status code 503"
        words = "curl: (22) HTTP 503"
        for ran in ("===== test session starts =====", "Ran 12 tests in 3.0s", "3 failed in 1.0s",
                    "[progress] 3/9 test_x rc=0 1.0s", "Test result: FAILURE (3 tests)",
                    "FooIT > bar() PASSED"):
            self.assertFalse(self.ask(self.step("sh run.sh", f"{ran}\n{words}\n{noise}")), ran)
        self.assertTrue(self.ask(self.step("sh run.sh", words)))

    def test_every_failed_step_must_be_external(self) -> None:
        """測試步驟真的紅、收尾上傳又遇到 503：不得因為最後一個錯誤而洗成外部。"""
        real = self.step("sh build.sh", "error: cannot find symbol")
        upload = self.step("actions/upload-artifact@v6", "HTTP 503")
        self.assertFalse(self.ask(real, upload))
        self.assertFalse(self.ask(upload, real))
        fine = self.step("sh build.sh", "ok", end="done")
        self.assertTrue(self.ask(fine, upload))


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
            self.assertIn("reason=cloud_capacity_exhausted", last4)
            self.assertEqual(len(total), capacity.QUEUE_RERUN_MAX, "跨行程合計不得超過上限")
            rows = capacity.read_trace_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r["batch"] for r in rows}), 2)


class RerunSingleHomeTest(unittest.TestCase):
    """AC-CI-04e：重跑指令的住處只有 `capacity`（等待路徑）與 `actuate`（看板）；`core` 委派。
    兩種寫法都認：`gh run rerun` 的 argv 與 `actions/runs/<id>/rerun` 的 API 路徑。"""

    def test_the_rerun_command_lives_only_in_two_homes(self) -> None:
        hits = set()
        for path in (_REPO / "tools").rglob("*.py"):
            if "tests" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                words = [e.value for e in getattr(node, "elts", [])
                         if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                if isinstance(node, ast.List) and "gh" in words and "rerun" in words:
                    hits.add(path.name)
                if isinstance(node, ast.JoinedStr):
                    lit = "".join(str(getattr(v, "value", "")) for v in node.values
                                  if isinstance(v, ast.Constant))
                    if "/actions/runs/" in lit and lit.endswith("/rerun"):
                        hits.add(path.name)
        self.assertEqual(hits, {"capacity.py", "actuate.py"}, hits)

    def test_core_delegates_the_judgement_to_capacity(self) -> None:
        src = (_REPO / "tools" / "lib" / "ciwait" / "core.py").read_text(encoding="utf-8")
        self.assertIn("capacity.handle(", src)
        self.assertEqual([], [ln for ln in src.splitlines() if "queue_rerun" in ln],
                         "舊的就地重跑函式已移除，不留第二份")


class _SlowSiblingGh:
    """假時鐘上的幾支 workflow：`flows`＝名 → (run id, 形態, 第一次跑完的分鐘)。
    形態 `capacity`（沒領到機器）｜`429`｜`real`｜`green`。重跑指令收到後 `flip` 分鐘內清單仍
    停在舊 attempt（GitHub 翻狀態有延遲），`took` 分鐘後新 attempt 綠。"""

    def __init__(self, flows, *, flip=0.0, took=5.0, rerun_rc=0):
        self.flows, self.flip, self.took, self.rerun_rc = flows, flip, took, rerun_rc
        self.t = NOW
        self.sent: dict[int, list[float]] = {}  # run id → 重跑指令的分鐘
        self.jobs_reads: dict[int, int] = {}
        self.lines: list[str] = []
        self.traces: list[dict] = []

    def minute(self) -> float:
        return (self.t - NOW).total_seconds() / 60

    def _row(self, name, rid, kind, first):
        attempt, ended = 1, first
        for at in self.sent.get(rid, []):
            if self.minute() >= at + self.flip:
                attempt, ended = attempt + 1, at + self.took
        done = self.minute() >= ended
        ok = attempt > 1 or kind == "green"
        conclusion = ("success" if ok else "cancelled" if kind == "capacity" else "failure")
        return {"databaseId": rid, "workflowName": name,
                "status": "completed" if done else "in_progress",
                "conclusion": conclusion if done else None, "headSha": rp.SHA_CAP,
                "headBranch": "main", "attempt": attempt}

    def _kind(self, rid):
        return next(f[1] for f in self.flows.values() if f[0] == rid)

    def __call__(self, argv):
        if argv[:3] == ["gh", "run", "list"]:
            rows = [self._row(n, *f) for n, f in self.flows.items()]
            return 0, json.dumps([] if "--branch" in argv else rows), ""
        if argv[:3] == ["gh", "run", "rerun"]:
            if not self.rerun_rc:
                self.sent.setdefault(int(argv[3]), []).append(self.minute())
            return self.rerun_rc, "", "denied" if self.rerun_rc else ""
        if argv[:2] == ["gh", "api"] and "/jobs" in argv[2]:
            rid = int(argv[2].split("/")[-4])
            self.jobs_reads[rid] = self.jobs_reads.get(rid, 0) + 1
            job = {"id": rid * 10, "name": "j", "conclusion": "failure", "steps": [{"name": "s"}],
                   "runner_name": "r"}
            if self._kind(rid) == "capacity":
                job.update(conclusion="cancelled", steps=[], runner_name="")
            return 0, json.dumps({"jobs": [job]}), ""
        if argv[:2] == ["gh", "api"] and "/annotations" in argv[2]:
            return 0, json.dumps([{"message": "was not acquired by Runner"}]), ""
        if argv[:4] == ["gh", "run", "view", "--job"]:
            body = ("> Could not GET https://x. Received status code 429\n##[error]x"
                    if self._kind(int(argv[4]) // 10) == "429"
                    else "===== FAIL: a.B.test_x =====\nAssertionError")
            return 0, body, ""
        if argv[:2] == ["gh", "api"] and "/actions/runs/" in argv[2]:
            return 0, json.dumps({"status": "completed", "run_attempt": 1}), ""
        return 1, "", "unexpected"

    def wait(self, **kw) -> int:
        def sleep(sec):
            self.t += timedelta(seconds=sec)
        return core.wait(core.Options(sha=rp.SHA_CAP, interval_sec=60, **kw), run=self,
                         now=lambda: self.t, sleep=sleep, emit=self.lines.append,
                         trace=self.traces.append)


class RerunWhileOthersStillRunTest(unittest.TestCase):
    """OI-20261225-006：排不到機器的那支一跑完就重跑，不陪其他 workflow 跑完。WHY：main 因此
    多紅半小時以上（提交 bdd0e17c 的 macos-compat-ci run 51655778278 第四次才領到機器）。"""

    def test_the_capacity_red_is_rerun_at_once_and_the_new_attempt_is_awaited(self) -> None:
        gh = _SlowSiblingGh({"mac": (11, "capacity", 0), "slow": (44, "green", 30)}, flip=3)
        self.assertEqual(gh.wait(), core.EXIT_PASS, gh.lines[-1])
        self.assertEqual(gh.sent, {11: [0.0]}, "第一次看到就發；清單還停在舊 attempt 時不重發")
        self.assertIn("pass rerun=cloud_capacity×1 sha=", gh.lines[-1])
        self.assertEqual(gh.minute(), 30, "慢的那支跑完就收，不再多等一輪重跑")

    def test_runs_that_finish_one_after_another_do_not_spend_each_others_reruns(self) -> None:
        gh = _SlowSiblingGh({"mac": (11, "capacity", 0), "win": (12, "capacity", 3),
                             "linux": (13, "capacity", 4), "slow": (44, "green", 30)})
        self.assertEqual(gh.wait(), core.EXIT_PASS, gh.lines[-1])
        self.assertEqual(gh.sent, {11: [0.0], 12: [3.0], 13: [4.0]})
        self.assertIn("rerun=cloud_capacity×1 ", gh.lines[-1], "各重跑一次＝一輪")

    def test_a_real_red_is_neither_rerun_nor_reread_on_every_poll(self) -> None:
        gh = _SlowSiblingGh({"unit": (33, "real", 0), "slow": (44, "green", 30)})
        self.assertEqual(gh.wait(), core.EXIT_FAIL)
        self.assertEqual(gh.sent, {})
        self.assertLessEqual(gh.jobs_reads[33], core.EARLY_JUDGE_TRIES + 1, gh.jobs_reads)

    def test_an_external_service_error_still_waits_for_the_others(self) -> None:
        """限流類錯誤馬上重打多半再撞一次；照舊等全部跑完才重跑。"""
        gh = _SlowSiblingGh({"api": (22, "429", 0), "slow": (44, "green", 30)})
        self.assertEqual(gh.wait(), core.EXIT_PASS, gh.lines[-1])
        self.assertEqual(gh.sent, {22: [30.0]})

    def test_timeout_min_stays_a_hard_limit_while_the_new_attempt_runs(self) -> None:
        gh = _SlowSiblingGh({"mac": (11, "capacity", 0), "slow": (44, "green", 2)}, took=90)
        self.assertEqual(gh.wait(timeout_min=10), core.EXIT_TIMEOUT, gh.lines[-1])
        self.assertEqual((gh.minute(), gh.sent), (10, {11: [0.0]}))

    def test_a_run_that_used_its_share_is_left_alone_and_the_other_is_awaited(self) -> None:
        """一支已重跑 2 次、另一支還沒：只重跑後者；後者還沒翻狀態時也不得提早判紅。"""
        gh = _SlowSiblingGh({"mac": (11, "capacity", 0), "win": (12, "capacity", 0)}, flip=9)
        ledger = capacity.RerunLedger(gh.traces.append)
        for n in range(capacity.QUEUE_RERUN_MAX):
            ledger.record({"event": "ci_rerun", "sha": rp.SHA_CAP, "batch": str(n), "run": 11,
                           "attempt": 7 + n})
        bad = {name: gh._row(name, *flow) for name, flow in gh.flows.items()}
        for sent in ((12,), ()):
            got = capacity.handle(bad, sha=rp.SHA_CAP, run=gh, ledger=ledger, now=lambda: gh.t,
                                  say=gh.lines.append)
            self.assertEqual((got.verdict, got.sent, list(gh.sent)), ("rerun", sent, [12]))

    def test_a_refused_rerun_keeps_waiting_and_ends_red(self) -> None:
        gh = _SlowSiblingGh({"mac": (11, "capacity", 0), "slow": (44, "green", 30)}, rerun_rc=1)
        self.assertEqual(gh.wait(), core.EXIT_FAIL)
        self.assertEqual(gh.minute(), 30, "提早重跑失敗不得提早判紅")
        self.assertEqual(gh.traces, [])


class NewerPushWindowTest(unittest.TestCase):
    """`has_newer_run`：被較新推送取消與排不到機器的分界，判錯會派錯處置。"""

    def test_later_runs_cannot_push_the_newer_commit_out_of_the_list(self):
        """看板一天數十支 run 都在 main 上；只看最新 50 筆，就看不到取消當時那筆較新的推送。"""
        rows = [{"databaseId": n, "headSha": "b" * 40, "createdAt": "2026-12-25T03:00:00Z"}
                for n in range(150)]  # 多於一次查詢的筆數上限
        rows.append({"databaseId": 99, "headSha": "c" * 40, "createdAt": "2026-12-24T10:05:00Z"})

        def gh(argv):
            low, high = (argv[argv.index("--created") + 1].split("..") if "--created" in argv
                         else ("", "9"))
            hit = [x for x in rows if low <= x["createdAt"] <= high]
            return 0, json.dumps(hit[:int(argv[argv.index("--limit") + 1])]), ""

        job = {"head_branch": "main", "head_sha": "a" * 40, "created_at": "2026-12-24T10:00:00Z",
               "completed_at": "2026-12-24T10:20:00Z"}
        self.assertTrue(capacity.has_newer_run(job, gh))
        self.assertFalse(capacity.has_newer_run({**job, "head_sha": "c" * 40}, gh))


if __name__ == "__main__":
    unittest.main()
