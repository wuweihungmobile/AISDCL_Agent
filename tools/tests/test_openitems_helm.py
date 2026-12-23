"""OIR 無人舵手（期 B）：tools/lib/openitems/helm.py 與 run-driver 委派的回歸鎖。

對應 TCS REQ-WP-60～66、AT-WP-60～65、MU-WP-09；DES §9。引擎、讓路、evaluator 都走縫注入
（不起真引擎、不花 token）；真行程只用在 `console_run_watched` 的砍樹行為。
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import quota_policy_env  # noqa: E402
import test_openitems_drive as base  # noqa: E402

from lib.openitems import drive, driver_run, evidence, helm, throttle, verbs  # noqa: E402
from lib.rv_coverage_ledger import Row  # noqa: E402

SECRET = "sk-helm-secret-0123456789"  # secret-scan-ok: 假金鑰，測試驗證它不外洩


def _row(case: str, result: str, minute: int) -> Row:
    ts = datetime(2026, 12, 17, 9, 0, tzinfo=base.TZ) + timedelta(minutes=minute)
    return Row(ts.isoformat(), ts, case, result, frozenset(), "e", 5.0, frozenset({case}), True)


def _check_run(rc_by_marker: dict[str, int], log: list | None = None):
    """假 runner：argv 含哪個標記就回哪個 rc（預設 0）；金鑰以外的輸出一律固定字串。"""
    def run(argv, _timeout, _env, _cwd):
        if log is not None:
            log.append(list(argv))
        joined = " ".join(argv)
        for marker, rc in rc_by_marker.items():
            if marker in joined:
                return rc, ("not in head" if marker == "alembic" else "x")
        return 0, "ok"
    return run


class HelmCheckTest(unittest.TestCase):
    """tools/lib/openitems/helm.py：`helm-check` 的必要條件與資訊列（REQ-WP-60、AT-WP-60）。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="oi_helm_"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def storage(self, mode: str, name: str = "config.yaml") -> None:
        cfg = self.root / "AutoClaude" / name
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(f"storage:\n  mode: {mode}\n", encoding="utf-8")

    def run_cli(self, environ: dict, run) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = helm.do_helm_check(SimpleNamespace(root=self.root), {}, None, run=run,
                                    environ=environ)
        return rc, out.getvalue(), err.getvalue()

    def test_missing_key_is_rc2_and_names_only_the_key(self):  # AT-WP-60(a)
        self.storage("yaml_only")
        rc, out, err = self.run_cli({}, _check_run({}))
        self.assertEqual(rc, 2)
        self.assertIn("MINIMAX_API_KEY", err)
        self.assertIn("missing=MINIMAX_API_KEY", out)

    def test_yaml_only_prints_pg_and_alembic_as_info_without_changing_rc(self):  # AT-WP-60(b)
        self.storage("yaml_only")
        run = _check_run({"alembic": 1, "docker": 1})
        rc, out, _err = self.run_cli({"MINIMAX_API_KEY": SECRET}, run)
        self.assertEqual(rc, 0, out)
        self.assertIn("alembic_head: not_ok（資訊，不影響 rc）", out)
        self.assertIn("autoclaude_pg_healthy: not_ok（資訊，不影響 rc）", out)
        self.assertIn("engine import origin", out)

    def test_host_db_only_override_does_not_block_the_helm(self):  # AT-WP-60(b)
        self.storage("db_only", "config.local.yaml")
        rc, out, err = self.run_cli({"MINIMAX_API_KEY": SECRET}, _check_run({"alembic": 1}))
        self.assertEqual(rc, 0, err)
        self.assertIn("storage.mode: yaml_only", out)

    def test_pg_mode_promotes_both_probes_to_required(self):  # AT-WP-60(c)
        run = _check_run({"alembic": 1, "docker": 1})
        with mock.patch.object(helm, "engine_config", lambda: {"storage": {"mode": "both"}}):
            rc, out, err = self.run_cli({"MINIMAX_API_KEY": SECRET}, run)
        self.assertEqual(rc, 2)
        self.assertIn("alembic_head", err)
        self.assertIn("autoclaude_pg_healthy", err)
        self.assertIn("missing=alembic_head,autoclaude_pg_healthy", out)

    def test_alembic_probe_gets_db_settings_from_engine_env_file_unprinted(self):
        self.storage("yaml_only")
        dsn = "postgresql+asyncpg://u:rv-dsn-secret@localhost/db"
        env_file = self.root / "AutoClaude" / ".env"
        env_file.write_text(f"AUTOCLAUDE_DB_DSN={dsn}\n", encoding="utf-8")
        seen: dict = {}

        def run(argv, timeout, env, cwd):
            seen["alembic" if "alembic" in argv else argv[-1]] = dict(env)
            return 0, "0018 (head)"

        _rc, out, err = self.run_cli({"MINIMAX_API_KEY": SECRET}, run)
        self.assertEqual(seen["alembic"].get("AUTOCLAUDE_DB_DSN"), dsn)
        self.assertNotIn("AUTOCLAUDE_DB_DSN", seen["--help"])
        self.assertNotIn("rv-dsn-secret", out + err)

    def test_engine_import_failure_and_help_failure_are_missing(self):
        self.storage("yaml_only")
        rc, out, err = self.run_cli({"MINIMAX_API_KEY": SECRET}, _check_run({"-c": 1, "--help": 1}))
        self.assertEqual(rc, 2)
        self.assertIn("engine_import", err)
        self.assertIn("engine_help", err)
        self.assertNotIn("engine import origin", out)

    def test_output_never_carries_the_key_value(self):  # E2E-WP-30 單元面：輸出無金鑰值
        self.storage("yaml_only")
        rc, out, err = self.run_cli({"MINIMAX_API_KEY": SECRET}, _check_run({"docker": 1}))
        self.assertEqual(rc, 0)
        self.assertNotIn(SECRET, out + err)
        self.assertIn("MINIMAX_API_KEY: present", out)

    def test_key_in_the_engine_env_file_counts_but_stays_unprinted(self):
        self.storage("yaml_only")
        (self.root / "AutoClaude" / ".env").write_text(f"MINIMAX_API_KEY={SECRET}\n",
                                                       encoding="utf-8")
        rc, out, err = self.run_cli({}, _check_run({}))
        self.assertEqual(rc, 0, err)
        self.assertNotIn(SECRET, out + err)

    def test_verbs_are_registered_in_the_cli(self):
        parser = verbs._parser()
        self.assertEqual(parser.parse_args(["helm-check"]).verb, "helm-check")
        self.assertEqual(parser.parse_args(["helm-status"]).verb, "helm-status")
        self.assertIn("helm-check", verbs._READERS)
        self.assertIn("helm-status", verbs._READERS)


class HelmSwitchTest(unittest.TestCase):
    """tools/lib/openitems/helm.py：`OPENITEMS_HELM` 開關（出廠 off；只認 autoclaude）。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="oi_helm_"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_factory_default_is_off(self):
        self.assertEqual(helm.mode(self.root, {}), "off")

    def test_only_the_exact_value_turns_it_on(self):
        self.assertEqual(helm.mode(self.root, {"OPENITEMS_HELM": "autoclaude"}), "autoclaude")
        for bad in ("on", "true", "autoclaud", "1", ""):
            self.assertEqual(helm.mode(self.root, {"OPENITEMS_HELM": bad}), "off", bad)

    def test_env_shared_layer_is_read_and_process_env_wins(self):
        (self.root / "env.shared").write_text("OPENITEMS_HELM=autoclaude\n", encoding="utf-8")
        self.assertEqual(helm.mode(self.root, {}), "autoclaude")
        self.assertEqual(helm.mode(self.root, {"OPENITEMS_HELM": "off"}), "off")

    def test_the_key_is_declared_in_env_spec_with_factory_off(self):
        spec = {s.name: s for s in quota_policy_env.ENV_SPEC}["OPENITEMS_HELM"]
        self.assertEqual(spec.default, "off")
        text = (_REPO / ".env.example").read_text(encoding="utf-8")
        self.assertIn("OPENITEMS_HELM", text)


class HelmPlaybookTest(unittest.TestCase):
    """tools/lib/openitems/helm.py：playbook 與引擎設定生成（REQ-WP-61、63；AT-WP-61、62）。"""

    ITEM = {"id": "OI-20261217-901", "title": "舵手測試\n換行"}

    def setUp(self) -> None:
        self.trace = Path(tempfile.mkdtemp(prefix="oi_helm_trace_"))
        self.addCleanup(shutil.rmtree, self.trace, True)
        patcher = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.trace)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_playbook_has_goal_and_the_openitems_check_as_evaluator(self):  # AT-WP-62
        argv = ["python", "tools/realverify.py", "run", "--case", "RV-L1"]
        pb = helm.build_playbook(_REPO, self.ITEM, argv, 3600)
        self.assertIn(self.ITEM["id"], pb["global_goal"])
        last = pb["tasks"][-1]
        self.assertEqual(last["evaluator_command"],
                         f"python tools/openitems.py check --id {self.ITEM['id']} --run")
        self.assertEqual(last["evaluator_timeout_seconds"], 3600)
        self.assertIn("python tools/realverify.py run --case RV-L1", pb["tasks"][0]["prompt"])
        self.assertEqual([t["step_id"] for t in pb["tasks"]], ["H01", "H02", "H03"])

    def test_no_placeholder_is_left_and_other_roots_get_an_explicit_root_flag(self):
        sandbox = Path(tempfile.mkdtemp(prefix="oi_helm_sbx_"))
        self.addCleanup(shutil.rmtree, sandbox, True)  # 沙盒根沒有範本：退回 repo 範本
        pb = helm.build_playbook(sandbox, self.ITEM, ["python", "-c", "1"], 600)
        text = json.dumps(pb, ensure_ascii=False)
        self.assertNotIn("{item_id}", text)
        self.assertNotIn("{check_command}", text)
        self.assertIn("--root", pb["tasks"][-1]["evaluator_command"])
        self.assertNotIn("\n換行", pb["global_goal"].splitlines()[0] + "x")

    def test_engine_config_keeps_checkpoints_yaml_and_out_of_the_engine_tree(self):  # AT-WP-61
        cfg = helm.engine_config("sonnet")
        ckpt = Path(cfg["checkpoint_dir"])
        self.assertEqual(ckpt, self.trace / "openitems" / "checkpoints")
        self.assertEqual(ckpt, helm.checkpoint_dir())
        self.assertEqual(cfg["storage"]["mode"], "yaml_only")
        self.assertNotIn("AutoClaude", ckpt.parts)  # REQ-WP-62：不汙染 AutoClaude/checkpoints/
        self.assertEqual(cfg["claude"]["extra_args"][:2], ["--model", "sonnet"])

    def test_written_files_land_under_the_openitems_dir(self):
        path = helm.write_playbook(_REPO, self.ITEM, ["python", "-c", "1"], 600,
                                   datetime(2026, 12, 17, 9, 30, 5))
        self.assertEqual(path.parent, self.trace / "openitems")
        self.assertEqual(path.name, "pb-OI-20261217-901-20261217T093005.yaml")
        self.assertTrue(path.is_file())

    def test_engine_env_points_at_the_engine_tree_and_injects_the_key(self):
        env = helm.engine_env(_REPO, {"PATH": "p"}, {"MINIMAX_API_KEY": SECRET})
        self.assertTrue(env["PYTHONPATH"].startswith(str(_REPO / "AutoClaude")))
        self.assertEqual(env["MINIMAX_API_KEY"], SECRET)
        self.assertEqual(env["PYTHONUTF8"], "1")


class FakeEngine:
    """引擎縫：記錄呼叫、可模擬「通過時寫帳列」「rc」「第 N 步前讓路」。"""

    def __init__(self, test, rc=0, writes_row=False, yield_at=None):
        self.test, self.rc, self.writes_row, self.yield_at = test, rc, writes_row, yield_at
        self.calls: list[tuple] = []

    def __call__(self, argv, env, cwd, timeout_s, should_stop):
        self.calls.append((list(argv), dict(env)))
        for step in (1, 2, 3):  # 每一步前問一次讓路
            if self.yield_at == step and should_stop():
                return 124, "", True
        if self.writes_row:  # 模擬引擎內 claude 真的跑了驗收案例
            base.FakeRun(self.test.root, self.test.clock)(["x"], 1, {}, self.test.root)
        return self.rc, f"engine done rc={self.rc} {SECRET}", False


class HelmDelegationTest(base.DriverTestCase):
    """helm.py＋driver_run.py：OPENITEMS_HELM=autoclaude 委派（AT-WP-63～64）。"""

    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"MINIMAX_API_KEY": SECRET})
        patcher.start()
        self.addCleanup(patcher.stop)

    def helm_deps(self, engine, interactive=None, mode="autoclaude", **kw) -> driver_run.Deps:
        return self.deps(helm_mode=lambda _r: mode, helm_engine=engine,
                         interactive=interactive or (lambda _r, _n: False),
                         run=mock.Mock(side_effect=AssertionError("委派時不得走 deps.run")), **kw)

    def armed(self) -> str:
        item_id = self.open_item()
        self.drive_item(item_id)
        return item_id

    def test_engine_rc0_with_a_failing_evaluator_is_a_failed_attempt(self):  # AT-WP-63／MU-WP-09
        item_id = self.armed()
        engine = FakeEngine(self, rc=0, writes_row=False)  # LLM 宣告完成、但沒有任何通過證據
        line = self.fire(item_id, self.helm_deps(engine))
        self.assertIn("OPENITEMS_DRIVER=fail", line)
        attempt = self.evs(item_id, "attempt")[0]
        self.assertEqual(attempt["result"], "fail")
        self.assertIn("evaluator=fail", attempt["evidence"])
        self.assertEqual(self.item(item_id)["state"], "driven")  # 重排，未結案
        self.assertEqual(len(engine.calls), 1)

    def test_pass_needs_the_evaluator_and_records_the_helm_marker(self):
        item_id = self.armed()
        engine = FakeEngine(self, rc=0, writes_row=True)
        line = self.fire(item_id, self.helm_deps(engine))
        self.assertIn("OPENITEMS_DRIVER=pass", line)
        self.assertEqual(self.item(item_id)["state"], "closed")
        close = self.evs(item_id, "close")[0]["evidence"]
        self.assertIn("helm=autoclaude engine_rc=0 evaluator=pass", close)
        self.assertNotIn(SECRET, close)  # 金鑰值不入帳
        argv, env = engine.calls[0]
        self.assertEqual(argv[1:3], ["-m", "autoclaude"])
        self.assertEqual(env["MINIMAX_API_KEY"], SECRET)  # 引擎拿得到金鑰（只在子行程環境）

    def test_engine_escalation_is_a_failed_attempt_even_if_a_row_exists(self):  # REQ-WP-64
        item_id = self.armed()
        engine = FakeEngine(self, rc=1, writes_row=True)
        line = self.fire(item_id, self.helm_deps(engine))
        self.assertIn("OPENITEMS_DRIVER=fail", line)
        self.assertIn("escalated", self.evs(item_id, "attempt")[0]["evidence"])
        self.assertNotIn(SECRET, self.evs(item_id, "attempt")[0]["evidence"])

    def test_interactive_before_launch_defers_without_starting_the_engine(self):  # AT-WP-64(a)
        item_id = self.armed()
        engine = FakeEngine(self)
        line = self.fire(item_id, self.helm_deps(engine, interactive=lambda _r, _n: True))
        self.assertIn("OPENITEMS_DRIVER=deferred", line)
        self.assertIn("reason=interactive", line)
        self.assertEqual(engine.calls, [])
        self.assertEqual(self.item(item_id)["attempts"], 0)  # deferred 不耗重試預算

    def test_interactive_appearing_before_step_two_wraps_up_as_deferred(self):  # AT-WP-64(b)
        item_id = self.armed()
        asked = {"n": 0}

        def interactive(_root, _now) -> bool:  # 啟動前沒有人、引擎跑到第 2 步前出現互動記錄
            asked["n"] += 1
            return asked["n"] >= 2

        engine = FakeEngine(self, writes_row=True, yield_at=2)
        line = self.fire(item_id, self.helm_deps(engine, interactive=interactive))
        self.assertIn("OPENITEMS_DRIVER=deferred", line)
        self.assertIn("reason=interactive", line)
        self.assertEqual(self.item(item_id)["attempts"], 0)
        self.assertEqual(self.item(item_id)["state"], "driven")
        self.assertFalse((throttle.oi_dir() / "driver.lock").exists(), "讓路後鎖沒有釋放")

    def test_a_zero_token_case_still_yields_when_the_helm_is_on(self):
        item_id = self.armed()
        zero = lambda _c: drive.CaseInfo(wall_minutes=60, needs_quiet_window=False,  # noqa: E731
                                         spends_claude_tokens=False)
        engine = FakeEngine(self)
        line = self.fire(item_id, self.helm_deps(engine, interactive=lambda _r, _n: True,
                                                 case_info=zero))
        self.assertIn("reason=interactive", line)
        self.assertEqual(engine.calls, [])

    def test_helm_off_keeps_the_original_runner_path(self):
        item_id = self.armed()
        engine = FakeEngine(self)
        line = self.fire(item_id, self.deps(helm_mode=lambda _r: "off", helm_engine=engine))
        self.assertIn("OPENITEMS_DRIVER=pass", line)
        self.assertEqual(engine.calls, [])


class HelmStatusTest(unittest.TestCase):
    """tools/lib/openitems/helm.py：翻預設資格（REQ-WP-66、AT-WP-65）。"""

    def test_dry_run_then_three_trailing_real_passes_is_eligible(self):  # AT-WP-65
        rows = [_row(helm.CASE_DRY, "pass", 0)] + [
            _row(helm.CASE_REAL, r, 10 + i)
            for i, r in enumerate(("pass", "pass", "fail", "pass", "pass", "pass"))]
        ok, last, dry = helm.eligibility(rows)
        self.assertTrue(ok)
        self.assertTrue(dry)
        self.assertEqual([r.ts_text for r in last], [r.ts_text for r in rows[-3:]])

    def test_a_failure_inside_the_last_three_resets_the_streak(self):
        rows = [_row(helm.CASE_DRY, "pass", 0)] + [
            _row(helm.CASE_REAL, r, 10 + i) for i, r in enumerate(("pass", "pass", "pass", "fail",
                                                                  "pass", "pass"))]
        self.assertFalse(helm.eligibility(rows)[0])

    def test_without_a_dry_run_pass_it_is_not_eligible(self):
        rows = [_row(helm.CASE_REAL, "pass", 10 + i) for i in range(3)]
        ok, _last, dry = helm.eligibility(rows)
        self.assertFalse(ok)
        self.assertFalse(dry)

    def test_a_dry_run_that_only_passed_after_the_streak_does_not_count(self):
        rows = [_row(helm.CASE_REAL, "pass", 10 + i) for i in range(3)]
        rows.append(_row(helm.CASE_DRY, "pass", 99))
        self.assertFalse(helm.eligibility(rows)[0])

    def test_untrusted_rows_never_count(self):
        rows = [_row(helm.CASE_DRY, "pass", 0)] + [
            _row(helm.CASE_REAL, "pass", 10 + i) for i in range(3)]
        rows[-1] = dataclasses.replace(rows[-1], trusted=False)
        self.assertFalse(helm.eligibility(rows)[0])

    def test_cli_prints_the_verdict_line_and_the_three_rows(self):
        root = Path(tempfile.mkdtemp(prefix="oi_helm_"))
        self.addCleanup(shutil.rmtree, root, True)
        rows = [_row(helm.CASE_DRY, "pass", 0)] + [
            _row(helm.CASE_REAL, "pass", 10 + i) for i in range(3)]
        with mock.patch.object(evidence, "ledger_rows", return_value=rows):
            out = io.StringIO()
            with redirect_stdout(out):
                rc = helm.do_helm_status(SimpleNamespace(root=root), {}, None)
        self.assertEqual(rc, 0)
        self.assertIn("OPENITEMS_HELM_STATUS=eligible=yes dry_run=ok streak=3/3", out.getvalue())
        self.assertEqual(out.getvalue().count("helm-status row"), 3)


class WatchedRunTest(unittest.TestCase):
    """tools/lib/openitems/drive.py：`console_run_watched`（引擎讓路時整棵樹砍掉）的真行程面。"""

    def test_stop_request_kills_the_tree_quickly(self):
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
        rc, _out, stopped = drive.console_run_watched(sleeper, 120, dict(os.environ), _REPO,
                                                      lambda: True, poll_seconds=0.3)
        self.assertEqual((rc, stopped), (124, True))  # 等滿會是 rc 0／stopped False

    def test_normal_exit_returns_output_and_rc(self):
        cmd = [sys.executable, "-c", "print('hello'); raise SystemExit(3)"]
        rc, out, stopped = drive.console_run_watched(cmd, 60, dict(os.environ), _REPO,
                                                     lambda: False, poll_seconds=0.3)
        self.assertEqual((rc, stopped), (3, False))
        self.assertIn("hello", out)

    def test_wall_clock_expiry_is_a_timeout_not_a_yield(self):
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
        rc, out, stopped = drive.console_run_watched(sleeper, 0.5, dict(os.environ), _REPO,
                                                     lambda: False, poll_seconds=0.2)
        self.assertEqual((rc, out, stopped), (124, "timeout", False))


class HelmCliSmokeTest(unittest.TestCase):
    """tools/openitems.py：兩個新動詞在真子行程下跑得起來（rc 與判決行格式）。"""

    def test_helm_status_runs_for_real_on_an_empty_root(self):
        root = base.make_root()  # 只含 params.json 的暫存根
        self.addCleanup(shutil.rmtree, root, True)
        done = subprocess.run([sys.executable, str(_REPO / "tools" / "openitems.py"), "--root",
                               str(root), "helm-status"], capture_output=True, text=True,
                              encoding="utf-8", timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("OPENITEMS_HELM_STATUS=eligible=no dry_run=none streak=0/3",
                      done.stdout)


if __name__ == "__main__":
    unittest.main()
