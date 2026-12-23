"""cimap：本機檢查集由 workflow 檔推導（OI-20261210-019；TCS-Autopilot §10）。

涵蓋 AT-CI-10-1～7、11-1、12-1。

WHY：pre-push 的 leg 過去由手寫路徑前綴決定，CI 由各 workflow 的 paths 決定，兩者無機械對應——
2026-12-10 ba95b9fb 的 compat CI 紅、本機 pre-push 照放行就是這個縫。本檔鎖住「對應表與 workflow
雙向一致、glob 語意與 GitHub 一致、pre-push 不再手抄 paths」。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))
from lib.autopilot import cimap, cimap_table  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cimap"
PRE_PUSH = REPO_ROOT / "tools" / "git-hooks" / "pre-push"


def _wf(root: Path, name: str, text: str) -> None:
    d = root / ".github" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yml").write_text(text, encoding="utf-8", newline="\n")


class GlobSemanticsTest(unittest.TestCase):
    """AT-CI-10-2：GitHub paths glob 語意（TCS §10.0(c)）。"""

    def test_star_does_not_cross_slash_double_star_does(self) -> None:
        self.assertTrue(cimap.path_matches(["tools/**"], "tools/a/b.py"))
        self.assertFalse(cimap.path_matches(["tools/*.py"], "tools/a/b.py"))
        self.assertTrue(cimap.path_matches(["tools/*.py"], "tools/b.py"))

    def test_double_star_slash_matches_zero_directories(self) -> None:
        self.assertTrue(cimap.path_matches(["**/*.sh"], "a.sh"))
        self.assertTrue(cimap.path_matches(["**/*.sh"], "x/y/a.sh"))
        self.assertFalse(cimap.path_matches(["**/*.sh"], "a.py"))

    def test_negation_later_overrides_earlier_and_alone_matches_nothing(self) -> None:
        pats = ["x/**", "!x/skip/**"]
        self.assertTrue(cimap.path_matches(pats, "x/a.py"))
        self.assertFalse(cimap.path_matches(pats, "x/skip/a.py"))
        self.assertTrue(cimap.path_matches(["!x/**", "x/a.py"], "x/a.py"))  # 後者覆蓋前者
        self.assertFalse(cimap.path_matches(["!x/**"], "y/a.py"))

    def test_question_mark_is_one_character(self) -> None:
        self.assertTrue(cimap.path_matches(["a?.py"], "ab.py"))
        self.assertFalse(cimap.path_matches(["a?.py"], "a/.py"))


class IfExpressionTest(unittest.TestCase):
    """job 的 `if:` 在 event=push 下是否成立（只認得 event_name 與 always／failure 等）。"""

    def test_known_atoms(self) -> None:
        f = cimap._if_runs_on_push
        self.assertTrue(f(None))
        self.assertTrue(f("github.event_name != 'schedule'"))
        self.assertFalse(f("github.event_name == 'schedule'"))
        self.assertFalse(f("github.event_name == 'workflow_dispatch'"))
        self.assertFalse(f("(github.event_name == 'schedule' && github.event.schedule == 'x')"))
        self.assertTrue(
            f("${{ !cancelled() && github.event_name != 'schedule' && needs.a.result != 'x' }}")
        )
        self.assertFalse(
            f("always() && (github.event_name == 'schedule' ||"
              " github.event_name == 'workflow_dispatch')")
        )

    def test_unknown_atom_is_included_not_dropped(self) -> None:
        # 寧可多算一個單位，不可少算（漏算＝盲區）
        self.assertTrue(cimap._if_runs_on_push("contains(github.ref, 'x')"))


class RealWorkflowsTest(unittest.TestCase):
    """AT-CI-10-1／10-3：對 repo 真 workflow 的解析與表的雙向一致。"""

    def test_units_include_known_jobs_and_exclude_nightly_and_coe(self) -> None:
        keys = {u.key for u in cimap.ci_units(REPO_ROOT)}
        for must in (
            ("agentconsole-ci", "engine-bridge"),
            ("shellcheck-ci", "shellcheck"),
            ("windows-compat-ci", "windows-smoke"),
            ("aisdlc-sdd-ci", "offline-gate"),
        ):
            self.assertIn(must, keys)
        for never in (
            ("windows-compat-ci", "windows-nightly-full"),  # continue-on-error
            ("autoclaude-mutation-on-change", "mutation-on-change"),  # continue-on-error
            ("autoclaude-ci", "pg-e2e-nightly"),  # 只在 schedule
            ("aisdlc-sdd-fsm-chaos-nightly", "chaos"),  # 無 push 觸發
            ("ci-e2e-probe", "probe"),  # 只在 ci-e2e/** 分支
        ):
            self.assertNotIn(never, keys)

    def test_table_and_workflows_are_two_way_consistent(self) -> None:
        self.assertEqual(cimap.validate(REPO_ROOT), [])

    def test_unregistered_job_and_renamed_key_are_both_red(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _wf(
                root,
                "wf-a",
                "on:\n  push:\n    paths: ['a/**']\njobs:\n"
                "  j1:\n    runs-on: x\n  j2:\n    runs-on: x\n",
            )
            table = {("wf-a", "j1"): ("pp:rootinfra",), ("wf-a", "gone"): ("pp:rootinfra",)}
            problems = "\n".join(cimap.validate(root, table))
            self.assertIn("wf-a/j2", problems)  # 新 job 沒登記
            self.assertIn("wf-a/gone", problems)  # 表內鍵不存在
            with self.assertRaises(cimap.CimapError):
                cimap.select(root, ["a/x.py"], table)

    def test_none_executors_have_closed_set_reason_and_reopen_symptom(self) -> None:
        """AT-CI-10-4：none:* 必帶封閉集原因與再開症狀。"""
        for r, (why, reopen) in cimap_table.NONE_REASONS.items():
            self.assertTrue(why.strip() and reopen.strip(), r)
        used = {x for ids in cimap_table.EXECUTORS.values() for x in ids if x.startswith("none:")}
        self.assertLessEqual(used, cimap_table.NONE_EXECUTORS)
        bad = {("wf-a", "j1"): ("none:made_up_reason",)}
        with tempfile.TemporaryDirectory() as d:
            _wf(Path(d), "wf-a", "on: push\njobs:\n  j1:\n    runs-on: x\n")
            self.assertIn("封閉集", "\n".join(cimap.validate(Path(d), bad)))
        gutted = dict(cimap_table.NONE_REASONS)
        gutted["no_evidence"] = ("why", " ")
        saved = cimap_table.NONE_REASONS
        cimap_table.NONE_REASONS = gutted
        try:
            self.assertIn("再開症狀", "\n".join(cimap.validate(REPO_ROOT)))
        finally:
            cimap_table.NONE_REASONS = saved

    def test_every_executor_id_is_in_the_closed_set(self) -> None:
        for key, ids in cimap_table.EXECUTORS.items():
            for x in ids:
                self.assertIn(x, cimap_table.ALL_EXECUTORS, key)


class CounterfactualReplayTest(unittest.TestCase):
    """AT-CI-10-5：三次 CI 紅的推送範圍（凍結夾具）在舊 pre-push 都沒有對應 leg，現在必須有。"""

    def _legs(self, name: str) -> tuple[list[str], list[str]]:
        files = (FIXTURES / f"{name}.files").read_text(encoding="utf-8").split()
        return cimap.select(REPO_ROOT, files)

    def test_fixtures_are_labelled_with_their_source_range(self) -> None:
        meta = json.loads((FIXTURES / "sources.json").read_text(encoding="utf-8"))
        for name in ("ba95b9fb", "cf5f4e93", "dd9f8c54"):
            self.assertTrue(meta[name]["head"].startswith(name))
            self.assertGreater(meta[name]["files"], 0)

    def test_ba95b9fb_range_starts_the_sdd_gate(self) -> None:
        self.assertIn("pp:sdd_gate", self._legs("ba95b9fb")[0])

    def test_cf5f4e93_range_starts_the_engine_bridge_container_leg(self) -> None:
        self.assertIn("ct:engine_bridge", self._legs("cf5f4e93")[0])

    def test_dd9f8c54_range_starts_the_shellcheck_leg(self) -> None:
        self.assertIn("pp:shellcheck", self._legs("dd9f8c54")[0])

    def test_macos_units_are_reported_uncovered(self) -> None:
        """AT-CI-11-1：觸發 macos-compat-ci ⇒ UNCOVERED 含 macOS 單位。"""
        execs, uncovered = self._legs("cf5f4e93")
        self.assertIn("macos-compat-ci/macos-smoke", uncovered)
        self.assertNotIn("none:macos_host_absent", execs)


class LegsCommandContractTest(unittest.TestCase):
    """TCS §10.0(a)：`tools/lib/autopilot/cimap.py` 經 legs 恰三行；ok rc 0、error rc 2。"""

    def test_cli_prints_exactly_three_lines_in_order(self) -> None:
        r = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "autopilot.py"), "legs",
             "--files-from", "-"],
            input="docs/x.md\n", capture_output=True, text=True, encoding="utf-8", check=False,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(lines[0].startswith("LEGS="))
        self.assertTrue(lines[1].startswith("UNCOVERED="))
        self.assertEqual(lines[2], "LEGS_VERDICT=ok")

    def test_unparseable_or_missing_workflows_report_error(self) -> None:
        out: list[str] = []
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "f.txt").write_text("a.py\n", encoding="utf-8")
            rc = cimap.legs_cli(Path(d), str(Path(d) / "f.txt"), emit=out.append)
        self.assertEqual(rc, 2)
        self.assertEqual(out[-1], "LEGS_VERDICT=error")

    def test_no_changed_files_trigger_nothing_but_still_verdict_ok(self) -> None:
        out: list[str] = []
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("\n")
        try:
            self.assertEqual(cimap.legs_cli(REPO_ROOT, f.name, emit=out.append), 0)
        finally:
            Path(f.name).unlink()
        self.assertEqual(out, ["LEGS=", "UNCOVERED=", "LEGS_VERDICT=ok"])


class CommandsComeFromWorkflowTest(unittest.TestCase):
    """AT-CI-12-1（取指令那一半）／MU-PD-9：pytest 指令逐字取自 workflow，不手抄第二份。"""

    def test_engine_bridge_pytest_command_is_read_from_the_workflow(self) -> None:
        cmds = cimap.pytest_commands(REPO_ROOT, "agentconsole-ci", "engine-bridge")
        self.assertEqual(len(cmds), 1)
        cwd, argv = cmds[0]
        self.assertEqual(cwd, "AgentConsole/engine-bridge")
        self.assertIn("worksteal", argv)
        self.assertIn("-q", argv)

    def test_smoke_subset_is_identical_between_windows_and_macos_jobs(self) -> None:
        win = cimap.pytest_commands(REPO_ROOT, "windows-compat-ci", "windows-smoke")
        mac = cimap.pytest_commands(REPO_ROOT, "macos-compat-ci", "macos-smoke")
        self.assertEqual(win, mac, "兩支 compat smoke 的 AutoClaude pytest 步驟必須同源")
        self.assertTrue(any("-k" in argv for _, argv in win))


class SmokeLegRunsWithoutPgLikeCiTest(unittest.TestCase):
    """smoke 腿的環境要與 CI runner 一致（無 PG）。

    WHY：2026-12-15 autopilot push 被擋——本機常駐 PG 被 AutoClaude conftest 自動偵測，撞上
    workflow 逐字的 `--dist worksteal`，競態防護拒絕啟動；CI 端沒有 PG 永遠不會撞。
    指令同 CI、環境不同 CI ＝ 本機假紅。"""

    PG_VARS = {
        "SD07_REAL_PG_E2E_ENABLED": "true",
        "AUTOCLAUDE_TEST_PG_DSN": "postgresql://x",
        "AUTOCLAUDE_DB_DSN": "postgresql://y",
        "AUTOCLAUDE_PG_DSN": "postgresql://z",
    }

    def test_parity_env_drops_pg_and_disables_autodetect(self) -> None:
        env = cimap.ci_parity_env({**self.PG_VARS, "KEEP_ME": "1"})
        for k in self.PG_VARS:
            self.assertNotIn(k, env)
        self.assertEqual(env["AUTOCLAUDE_NO_PG_AUTODETECT"], "1")
        self.assertEqual(env["KEEP_ME"], "1")

    def test_leg_run_passes_the_parity_env_to_pytest(self) -> None:
        seen: list[dict] = []

        def fake_run(argv, cwd, env, check):  # noqa: ARG001
            seen.append(env)
            return subprocess.CompletedProcess(argv, 0)

        orig_run, orig_env = cimap.subprocess.run, dict(cimap.os.environ)
        cimap.subprocess.run = fake_run
        cimap.os.environ.update(self.PG_VARS)
        try:
            self.assertEqual(cimap.leg_run(REPO_ROOT, "pp:autoclaude_smoke"), 0)
        finally:
            cimap.subprocess.run = orig_run
            cimap.os.environ.clear()
            cimap.os.environ.update(orig_env)
        self.assertTrue(seen)
        for env in seen:
            self.assertEqual(env.get("AUTOCLAUDE_NO_PG_AUTODETECT"), "1")
            self.assertFalse(set(self.PG_VARS) & set(env))


class PrePushDoesNotHandCopyPathsTest(unittest.TestCase):
    """AT-CI-10-6：pre-push 的 leg 判準只剩前綴下限＋cimap；不再有第二份手寫 paths。"""

    FLOOR_LITERALS = ("AutoClaude/*", "AISDLC_SDD/*", "tools/integration_gate*")

    def _code(self) -> str:
        text = PRE_PUSH.read_text(encoding="utf-8")
        return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))

    def test_calls_legs_and_no_longer_has_the_point_fixes(self) -> None:
        code = self._code()
        self.assertIn('autopilot.py" legs --files-from', code)
        for gone in ("run_sdd_syspath_lock", "run_sdd_consumer", "SDD_CI_YML", "consumer_paths"):
            self.assertNotIn(gone, code)

    def test_every_run_flag_case_arm_is_floor_or_cimap(self) -> None:
        arms = re.findall(r"(\S+)\)\s*run_\w+=1", self._code())
        self.assertTrue(arms)
        for arm in arms:
            ok = (
                arm == "*"  # 前綴下限第三條：非兩子專案路徑 → root-infra
                or any(lit in arm for lit in self.FLOOR_LITERALS)
                or re.fullmatch(r"\*,pp:[a-z_]+,\*", arm)
            )
            self.assertTrue(ok, f"pre-push 出現手寫路徑判準（應由 cimap 推導）：{arm}")

    def test_every_pp_executor_has_a_case_arm(self) -> None:
        code = self._code()
        for ex in sorted(cimap_table.PP_EXECUTORS):
            self.assertIn(f"*,{ex},*)", code, f"{ex} 在表內但 pre-push 沒有接線")


if __name__ == "__main__":
    unittest.main()
