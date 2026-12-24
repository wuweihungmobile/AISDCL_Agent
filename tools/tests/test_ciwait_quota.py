"""看板的額度、增量讀清單、上線開關與窗口殘留（第二次獨立 QA 退件 N3／P2-7／P3）。

受測：`tools/lib/ciwait/quota.py`、`population.py`、`tick.py`、`repair.py`、兩支看板 workflow。
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import yaml

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from _bounded_wait import run_bounded  # noqa: E402
from test_ciwait_recheck import World, at  # noqa: E402
from test_ciwait_tick import NOW, B, go, items, row  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import ghio, listing, quota, repair  # noqa: E402
from lib.ciwait.model import State  # noqa: E402

_WORKFLOWS = _HERE.parents[1] / ".github" / "workflows"


class Metered(World):
    """每次 REST 呼叫扣一次額度；扣完回 GitHub 的速率限制原文。"""

    def __init__(self, *rows):
        super().__init__(*rows)
        self.left = 5000

    def __call__(self, argv):
        if argv[:3] == ["gh", "api", "rate_limit"]:
            reset = int((NOW + timedelta(minutes=40)).timestamp())
            self.calls.append(argv)
            return 0, f'{{"resources":{{"core":{{"remaining":{self.left},"reset":{reset}}}}}}}', ""
        if argv[1] in ("api", "label", "run"):
            if self.left <= 0:
                return 1, "", "gh: API rate limit exceeded for installation (HTTP 403)"
            self.left -= 1
        return super().__call__(argv)

    def made(self, *head):
        return [c for c in self.calls if c[1:1 + len(head)] == list(head)]


def output_of(hub, **kw):
    with tempfile.TemporaryDirectory(prefix="ciboard_output_test_") as tmp:
        target = Path(tmp) / "out"
        target.write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(target)}):
            rc, lines = go(hub, **kw)
        return rc, lines, target.read_text(encoding="utf-8")


class TestQuota(unittest.TestCase):
    def test_too_little_quota_does_nothing_and_sleeps_until_reset(self):
        hub = Metered(row(1, age_h=900))
        hub.left = 30
        rc, lines, out = output_of(hub)
        self.assertEqual((rc, hub.head, hub.issues), (0, None, []), lines)
        self.assertIn("CI_BOARD_SKIP=quota", "\n".join(lines))
        self.assertEqual(out.strip(), "next_wait_sec=2430")

    def test_quota_taken_by_others_mid_tick_is_not_a_rejected_rerun(self):
        """換情境：開趟夠用，重跑那一刻額度被別的 workflow 用完。"""
        class Drained(Metered):
            def __call__(self, argv):
                if argv[1:3] == ["run", "rerun"]:
                    self.calls.append(argv)
                    return 1, "", "gh: API rate limit exceeded for installation (HTTP 403)"
                return super().__call__(argv)

        hub = Drained(row(1, age_h=5))
        for k in range(4):
            rc, lines, out = output_of(hub, now=at(k))
            self.assertEqual(rc, 0, lines)
        got = items(hub)[1]
        self.assertEqual((got.state, got.evidence.rerun_errors), (State.RERUN, 0), got.reason)
        self.assertIn("next_wait_sec=", out)

    def test_the_board_is_saved_even_when_the_import_eats_the_quota(self):
        hub = Metered(*(row(n, age_h=900 + n) for n in range(1, 200)))
        hub.left = 400
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        saved = [i for i in items(hub).values() if i.evidence.collected]
        self.assertTrue(0 < len(saved) < 199, len(saved))
        before = len(saved)
        hub.left = 400
        go(hub, now=at(1))
        self.assertGreater(sum(i.evidence.collected for i in items(hub).values()), before,
                           "取證不白做")

    def test_the_meter_keeps_the_last_calls_for_the_board(self):
        meter = quota.Meter(lambda argv: (0, "{}", ""))
        meter.start = quota.SAVE_RESERVE + 1
        self.assertEqual(meter(["gh", "api", "repos/x"])[0], 0)
        self.assertEqual(meter(["gh", "api", "repos/y"])[0], 1)
        self.assertEqual(meter(["gh", "api", "--method", "POST", "repos/x/git/blobs"])[0], 0)
        self.assertTrue(meter.hit)

    def test_the_job_line_is_read_even_when_the_import_eats_the_budget(self):
        hub = Metered(row(1000, "success", age_h=1),
                      *(row(n, age_h=900 + n) for n in range(1, 60)))
        _rc, lines = go(hub, budget=60)
        self.assertIn("預算用完", "\n".join(lines))
        self.assertIn("job 層：略過 0、取消 0", B.load(hub).tip_jobs)

    def test_labels_are_created_once_per_tick(self):
        hub = Metered(*(row(n, age_h=5, attempt=2, workflow=f"w{n}") for n in (1, 2, 3)))
        go(hub)
        self.assertEqual(len(hub.defects()), 3)
        self.assertEqual(len(hub.made("label", "create", "ci-defect")), 1)

    def test_exhausted_with_nothing_else_to_wait_for_still_relays(self):
        hub = Metered(*(row(n, "skipped", age_h=900 + n) for n in range(1, 40)))
        _rc, lines, out = output_of(hub, budget=30)
        self.assertIn("預算用完", "\n".join(lines))
        self.assertIn("next_wait_sec=", out)


class TestIncremental(unittest.TestCase):
    """P2-7：平時只讀最近幾頁加看板存量；數字對不上就當場全量。"""

    def big(self, *extra):
        greens = [row(1000 + n, "success", age_h=n / 10) for n in range(350)]
        hub = Metered(*greens, *extra)
        hub.log = "FAILED tools/t.py::test_x - x\n##[error]boom\n"
        hub.green_log = "PASSED tools/t.py::test_x\n"
        rc, lines = go(hub)
        self.assertEqual(rc, 0, lines)
        hub.calls.clear()
        return hub

    def pages(self, hub):
        return sorted({int(a.rsplit("page=", 1)[1]) for c in hub.calls for a in c
                       if "actions/runs?per_page=100&page=" in a})

    def test_a_quiet_hour_reads_only_the_recent_pages(self):
        hub = self.big(row(1, age_h=900), row(2, "skipped", age_h=901))
        rc, lines = go(hub, now=at(1))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.pages(hub), [1, 2, 3])
        self.assertEqual(sorted(items(hub)), [1, 2])
        self.assertEqual(B.load(hub).resolved, [], "存量不得被當成已刪除")

    def test_an_old_run_turning_green_by_hand_forces_a_full_read(self):
        """換情境：清單外的舊紅被人手重跑轉綠，逐結論計數對不上。"""
        hub = self.big(row(1, age_h=900), row(2, "skipped", age_h=901))
        hub.rows[-2] = row(1, "success", age_h=900, attempt=2)
        rc, lines = go(hub, now=at(1))
        self.assertEqual(rc, 0, lines)
        self.assertIn(5, self.pages(hub), "有全量")
        self.assertEqual(sorted(items(hub)), [2])

    def test_once_a_day_the_whole_list_is_read(self):
        hub = self.big(row(1, age_h=900))
        go(hub, now=at(25))
        self.assertIn(5, self.pages(hub))

    def test_an_old_red_that_needs_proof_reads_the_whole_list(self):
        """QA 3 之 P2-3：修復綠在近 3 頁之外；近頁另有一支不合格的綠不得把水位推過它。"""
        hub = self.big(row(500, "success", age_h=60, workflow="shellcheck-ci"),
                       row(1, age_h=200, workflow="shellcheck-ci"))

        class Other(Metered):
            def _rest(self, argv):
                if any("/runs/600/" in a and "/jobs?" in a for a in argv):
                    return 0, ('{"total_count":1,"jobs":[{"id":1,"name":"other",'
                               '"status":"completed","conclusion":"success","steps":[]}]}'), ""
                return super()._rest(argv)

        hub.__class__ = Other
        hub.rows.insert(5, row(600, "success", age_h=0.5, workflow="shellcheck-ci"))
        hub.rows[-1] = row(1, age_h=200, workflow="shellcheck-ci", attempt=2)
        rc, lines = go(hub, now=at(1))
        self.assertEqual(rc, 0, lines)
        self.assertIn(5, self.pages(hub), "有全量")
        self.assertEqual(items(hub)[1].state, State.FIXED, items(hub)[1].reason)

    def hidden_proof(self):
        """舊紅（近 3 頁外）先看過一次；之後合格的綠補在清單深處，近頁另有一支不合格的綠。"""
        hub = self.big(row(1, age_h=200, workflow="shellcheck-ci", attempt=2))

        class Other(Metered):
            def _rest(self, argv):
                if any("/runs/600/" in a and "/jobs?" in a for a in argv):
                    return 0, ('{"total_count":1,"jobs":[{"id":1,"name":"other",'
                               '"status":"completed","conclusion":"success","steps":[]}]}'), ""
                return super()._rest(argv)

        hub.__class__ = Other
        hub.rows.insert(-1, row(500, "success", age_h=60, workflow="shellcheck-ci"))
        hub.rows.insert(5, row(600, "success", age_h=0.2, workflow="shellcheck-ci"))
        return hub

    def test_old_proofs_force_a_full_read_at_most_hourly_and_miss_no_green(self):
        """QA F1：距上次全量不到 1 小時不再全量；那些舊紅的水位原樣，下次全量仍看得到綠。"""
        hub = self.hidden_proof()
        before = items(hub)[1].evidence.seen_green
        rc, lines = go(hub, now=at(0.5))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.pages(hub), [1, 2, 3], "一小時內不全量")
        self.assertEqual(items(hub)[1].evidence.seen_green, before, "水位不動")
        rc, lines = go(hub, now=at(1.2))
        self.assertIn(5, self.pages(hub), "滿一小時才全量")
        self.assertEqual(items(hub)[1].state, State.FIXED, items(hub)[1].reason)

    def test_a_full_read_for_another_reason_neither_digs_nor_delays_the_next_round(self):
        """一小時內別的原因讀了全量：舊紅仍不重查；也不把下一輪往後推（否則永遠輪不到）。"""
        hub = self.hidden_proof()
        first = B.load(hub).proof_at
        hub.rows.insert(-1, row(2, "skipped", age_h=300))  # 深處多一筆 ⇒ 計數不等 ⇒ 全量
        rc, lines = go(hub, now=at(0.5))
        self.assertEqual(rc, 0, lines)
        self.assertIn(5, self.pages(hub), "有全量")
        self.assertNotEqual(items(hub)[1].state, State.FIXED, items(hub)[1].reason)
        self.assertEqual(B.load(hub).proof_at, first)
        go(hub, now=at(1.2))
        self.assertEqual(items(hub)[1].state, State.FIXED, items(hub)[1].reason)

    def test_the_opening_floor_counts_the_full_read_it_is_about_to_make(self):
        """QA F1：要讀全量的趟次，額度不夠就開趟前整趟不做，不是讀到一半才延後。"""
        old = replace(B.load(self.hidden_proof()), total=3400)
        full = listing.minimum_quota(old, at(1.2)) - listing.minimum_quota(old, at(0.5))
        self.assertGreaterEqual(full, 30, "全量要多算整份清單頁")

    def test_a_recent_red_waiting_for_proof_does_not_pull_the_whole_list(self):
        """QA 突變⑥：比近頁新的紅要比證明，不必全量。"""
        hub = self.big(row(1, age_h=2, workflow="shellcheck-ci", attempt=2))
        hub.rows.insert(5, row(600, "success", age_h=0.2, workflow="shellcheck-ci"))
        rc, lines = go(hub, now=at(1.5))
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.pages(hub), [1, 2, 3])

    def test_a_rerun_we_sent_is_read_back_even_outside_the_window(self):
        hub = self.big(row(1, age_h=200))
        self.assertEqual(B.load(hub).sent, [1])
        hub.rows[-1] = row(1, age_h=200, attempt=2)  # 重跑後仍紅：計數不變
        go(hub, now=at(1))
        self.assertEqual(items(hub)[1].run.attempt, 2)


class TestSwitch(unittest.TestCase):
    """上線開關：預設關閉，job 照樣成功（不得變成 skipped）。"""

    def test_every_script_step_returns_early_unless_enabled(self):
        for name in ("ci-red-guard", "ci-red-relay"):
            doc = yaml.safe_load((_WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))
            (job,) = doc["jobs"].values()
            self.assertNotIn("if", job)
            env = {**job.get("env", {})}
            for step in job["steps"]:
                env.update(step.get("env", {}))
                if "run" in step:
                    self.assertRegex(  # 逐字：比較式改成預設開，Windows 上也要紅
                        step["run"], r'\A(\[ "\$CI_BOARD_ENABLED" = "true" \] \|\| exit 0'
                        r'|if \[ "\$CI_BOARD_ENABLED" != "true" \]; then)\n', name)
            self.assertEqual(env["CI_BOARD_ENABLED"], "${{ vars.CI_BOARD_ENABLED }}")

    def test_disabled_scripts_exit_zero_without_touching_gh(self):
        """開關被改壞時這支測試也不得在開發機碰到真的 `gh`：PATH 前放替身、數呼叫。"""
        from lib.autopilot.carrier import find_bash
        with tempfile.TemporaryDirectory(prefix="ciboard_switch_shim_") as tmp:
            shim, log = Path(tmp), Path(tmp) / "calls.log"
            for name in ("gh", "python", "python3"):
                (shim / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "$SHIM_LOG"\n',
                                         encoding="utf-8", newline="\n")
                (shim / name).chmod(0o755)

            def sh(script: str, **extra: str):
                env = {**os.environ, "SHIM": str(shim), "SHIM_LOG": log.as_posix(),
                       "WAIT_SEC": "1", **extra}
                return run_bounded(
                    [find_bash(), "-euc", 'PATH="$(cd "$SHIM" && pwd):$PATH"\n' + script],
                    capture_output=True, encoding="utf-8", env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

            sh("gh control; python3 control")
            self.assertEqual(log.read_text(encoding="utf-8").split("\n")[:2],
                             ["gh control", "python3 control"], "替身沒被解析到，下面的 0 不算數")
            log.unlink()
            for name in ("ci-red-guard", "ci-red-relay"):
                doc = yaml.safe_load((_WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))
                (job,) = doc["jobs"].values()
                for step in (s for s in job["steps"] if "run" in s):
                    for value in ("", "false", "TRUE"):
                        got = sh(step["run"], CI_BOARD_ENABLED=value)
                        self.assertEqual(got.returncode, 0, got.stderr)
            self.assertFalse(log.exists(), log.exists() and log.read_text(encoding="utf-8"))


class TestWindowLeftovers(unittest.TestCase):
    """P3：窗口正常結束也不得留下脫離的子行程。"""

    def test_a_child_left_behind_by_a_finished_window_is_stopped(self):
        with tempfile.TemporaryDirectory(prefix="ciboard_leftover_test_") as tmp:
            base = Path(tmp)
            beat = base / "beat.txt"
            child = (f"import time\nfor _ in range(300):\n open({str(beat)!r},'a').write('x')\n"
                     " time.sleep(0.1)\n")
            parent = ("import subprocess,sys,time\ntime.sleep(0.5)\n"
                      f"subprocess.Popen([sys.executable,'-c',{child!r}],stdin=-3,stdout=-3,"
                      "stderr=-3)\ntime.sleep(1)\n")
            rc = repair.spawn_window([sys.executable, "-c", parent], dict(os.environ), base, base)
            self.assertEqual(rc, 0)
            size = beat.stat().st_size
            time.sleep(1)
            self.assertEqual(beat.stat().st_size, size, "子行程還在寫")


class TestPrePushSplit(unittest.TestCase):
    """REQ-AP-CI-14 的兩個量改由看板資料算（舊普查探針已刪）。"""

    ROOT = _HERE.parents[1]

    def test_names_that_match_nothing_are_unknown_not_uncovered(self):
        from lib.autopilot import cimap

        got = cimap.red_split(self.ROOT, [
            (".github/workflows/root-infra-ci.yml", "no such job"),
            (".github/workflows/gone.yml", "x")])
        self.assertEqual(got, {"m_pd1": 0, "m_pd2": 0, "unknown": 2})

    def test_display_names_and_matrix_suffixes_still_map(self):
        """換情境：看板上是 job 顯示名（含 matrix 尾綴），表的鍵是 job id。"""
        from lib.autopilot import cimap

        rows = []
        for stem, jid in (("root-infra-ci", "root-infra"), ("agentconsole-ci", "frontend")):
            doc = yaml.safe_load((_WORKFLOWS / f"{stem}.yml").read_text(encoding="utf-8"))
            name = str(doc["jobs"][jid].get("name") or jid).split("${{")[0]
            rows.append((f".github/workflows/{stem}.yml", name))
        self.assertEqual(cimap.red_split(self.ROOT, rows),
                         {"m_pd1": 1, "m_pd2": 1, "unknown": 0})

    def test_board_rate_prints_the_line_before_the_verdict(self):
        hub = World(row(1, age_h=5, workflow="root-infra-ci"))
        go(hub, now=datetime.now(UTC))
        out = io.StringIO()
        with mock.patch.object(ghio, "default_runner", hub), contextlib.redirect_stdout(out):
            ci_wait.main(["--board-rate"])
        lines = out.getvalue().strip().splitlines()
        self.assertTrue(lines[-2].startswith("CI_PD m_pd1="), lines)
        self.assertTrue(lines[-1].startswith("CI_BOARD_RATE="), lines)


if __name__ == "__main__":
    unittest.main()
