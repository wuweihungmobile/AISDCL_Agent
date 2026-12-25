"""RV-WP30／WP36／WP46／W7 判準的反向驗證：產品壞掉時案例必須轉紅（不起 claude／排程、不寫帳）。

受測模組：`tools/lib/realverify/cases/{wp_e2e_helm,wp_e2e_drive,sessionctl_watch}.py`。
WHY：這幾案在真機跑之前沒有任何東西證明「壞掉的產品過不了」；以假 CLI／假帳列注入壞行為，
RV-W7 與 RV-WP46 的完成閘則走真產品行程。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib import quota_gate, sandbox_scope  # noqa: E402
from lib import rv_coverage_ledger as cl  # noqa: E402
from lib.realverify.cases import sessionctl_watch as watch  # noqa: E402
from lib.realverify.cases import wp_e2e_drive as drive_cases  # noqa: E402
from lib.realverify.cases import wp_e2e_helm as helm  # noqa: E402
from lib.realverify.cases import wp_soak  # noqa: E402
from lib.realverify.cases.wp_oir import GOOD, LEDGER_REL, seed_docs  # noqa: E402

_REDIRECTS = ("AUTOSDD_TRACE_DIR", "AUTOSDD_QUOTA_CACHE_DIR", "AUTOSDD_HANDOFF_DIR",
              "AUTOSDD_HANDBACK_DIR", "AUTOSDD_PLAN_DIR", "AUTOSDD_CONTEXT_FEED_DIR",
              "AUTOSDD_SI_DIR")


class _Sandbox:
    """案例需要的最小沙盒面：root／sid／procs／env／write_file。"""

    def __init__(self, root: Path, env_extra: dict | None = None):
        self.root, self.sid, self.procs = root, "rvunit-0000-0000", []
        self._extra = env_extra or {}

    def env(self, extra: dict | None = None) -> dict:
        base = {**os.environ, "PYTHONUTF8": "1", "AUTOSDD_SENTINEL_OFF": "1"}
        for key in _REDIRECTS:
            base[key] = str(self.root / "home" / key.lower())
        return {**base, **self._extra, **(extra or {})}

    def write_file(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path


class _Ctx:
    def __init__(self, sb: _Sandbox):
        self.sb, self.marks = sb, []

    def sandbox(self, probe_hooks: bool = True) -> _Sandbox:
        return self.sb

    def check(self, ok, msg: str) -> None:
        if not ok:
            raise AssertionError(msg)

    def evidence(self, text: str) -> None:
        self.marks.append(text)


class _Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="AutoSDD_RealVerifyUnit_wp_rest_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


def _proc(rc: int, out: str, err: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


class HelmCheckCaseTest(_Base):
    """RV-WP30：以假 CLI 注入產品缺陷，三臂判準各自要紅。"""

    def _run(self, fault: str = "") -> _Ctx:
        def fake_run(argv, *, cwd, env, timeout):
            root_arm = "--root" in argv
            key = env.get("MINIMAX_API_KEY") if root_arm else "host-key"
            host_bad = fault == "host_config_blocks" and not root_arm
            mode = "db_only" if host_bad else "yaml_only"
            info = ["helm-check engine import origin: /x/autoclaude/__init__.py",
                    f"helm-check storage.mode: {mode}"]
            missing = ["alembic_head"] if host_bad else []
            if key or fault == "always_ok":
                info.append("helm-check MINIMAX_API_KEY: present")
            else:
                missing.append("MINIMAX_API_KEY")
            if fault == "leaks_key" and key:
                info.append(f"helm-check key={key}")
            if fault == "pg_required_under_yaml" and root_arm:
                missing.append("alembic_head")
            info += [f"helm-check {name}: not_ok（資訊，不影響 rc）"
                     for name in ("alembic_head", "autoclaude_pg_healthy") if name not in missing]
            info.append(f"OPENITEMS_HELM_CHECK={'missing' if missing else 'ok'} "
                        f"missing={','.join(missing) or '-'} mode=off")
            rc = 2 if missing else 0
            if fault == "rc_ignores_missing" and missing:
                rc = 0
            err = "".join(f"helm-check 缺件：{name}\n" for name in missing)
            return _proc(rc, "\n".join(info) + "\n", err)

        ctx = _Ctx(_Sandbox(self.root))
        with mock.patch.object(helm, "run", fake_run):
            helm.rv_wp30(ctx)
        return ctx

    def test_correct_product_passes_all_three_arms(self):
        self.assertEqual(len(self._run().marks), 3)

    def test_broken_products_turn_the_case_red(self):
        for fault in ("always_ok", "leaks_key", "pg_required_under_yaml",
                      "host_config_blocks", "rc_ignores_missing"):
            with self.subTest(fault=fault), self.assertRaises(AssertionError):
                self._run(fault)


class HelmStatusCaseTest(unittest.TestCase):
    """RV-WP36：CLI 判決須與結果帳重算一致。"""

    @staticmethod
    def _row(n: int, case: str, result: str = "pass") -> cl.Row:
        ts = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=n)
        return cl.Row(ts.strftime("%Y-%m-%dT%H:%M:%SZ"), ts, case, result, frozenset(), "-", 1.0,
                      frozenset({case}), True)

    def _rows(self, real=("pass", "pass", "pass")) -> list:
        return [self._row(0, "RV-WP31")] + [self._row(i + 1, "RV-WP32", r)
                                            for i, r in enumerate(real)]

    def _run(self, rows: list, verdict: str, listed: list) -> None:
        out = "".join(f"helm-status row {r.ts_text} RV-WP32 pass\n" for r in listed)
        out += f"OPENITEMS_HELM_STATUS={verdict} mode=off\n"
        with mock.patch.object(helm, "load_rows", lambda _root: rows), \
                mock.patch.object(helm, "_openitems", lambda *_a: _proc(0, out)):
            helm.rv_wp36(_Ctx(_Sandbox(Path("unused"))))

    def test_three_real_passes_pass(self):
        rows = self._rows()
        self._run(rows, "eligible=yes dry_run=ok streak=3/3", rows[1:])

    def test_cli_claims_yes_while_ledger_has_a_failure(self):
        rows = self._rows(("pass", "fail", "pass"))
        with self.assertRaisesRegex(AssertionError, "不一致"):
            self._run(rows, "eligible=yes dry_run=ok streak=3/3", rows[1:])

    def test_cli_lists_other_rows_than_ledger(self):
        rows = self._rows()
        with self.assertRaisesRegex(AssertionError, "不一致"):
            self._run(rows, "eligible=yes dry_run=ok streak=3/3", [rows[0], *rows[2:]])

    def test_honest_no_stays_red(self):
        rows = self._rows(("pass", "fail", "pass"))
        with self.assertRaisesRegex(AssertionError, "資格未達"):
            self._run(rows, "eligible=no dry_run=ok streak=1/3", rows[3:])


class CompletionGateTest(_Base):
    """RV-WP46：完成閘輔助走真 `gate` 行程。"""

    def test_gate_lists_an_undriven_item_and_stays_quiet_without_one(self):
        sb = _Sandbox(self.root)
        seed_docs(sb)
        self.assertNotIn("完成閘", drive_cases._stop_gate_reason(sb))
        opened = subprocess.run(  # noqa: S603 — 固定 argv
            [sys.executable, str(_TOOLS / "openitems.py"), "--root", str(self.root), *GOOD],
            cwd=str(self.root), env=sb.env(), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=120, check=False)
        self.assertEqual(opened.returncode, 0, opened.stderr)
        first = (self.root / LEDGER_REL).read_text(encoding="utf-8").splitlines()[0]
        item = json.loads(first)["id"]
        self.assertIn(item, drive_cases._stop_gate_reason(sb))


class WatchHardLineCaseTest(_Base):
    """RV-W7：真 `sessionctl.py watch` 子行程；把產品門檻下修 1 token，反向臂要紅。"""

    def test_factory_line_passes(self):
        ctx = _Ctx(_Sandbox(self.root))
        watch.rv_w7(ctx)
        self.assertEqual(len(ctx.marks), 1)

    def test_lowered_line_turns_red(self):
        low = {"AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS": "699999"}
        with self.assertRaisesRegex(AssertionError, "699,999"):
            watch.rv_w7(_Ctx(_Sandbox(self.root, low)))


class RealHistoryCensusCarrierTest(_Base):
    """受測模組：`tools/lib/realverify/cases/wp_ob5.py`、`wp_ob4.py` 與共用的 `wp_lib.real_census`。

    WHY（OI-20261120-008）：量真機歷史的案例若帶沙盒環境，讀到的是沙盒空痕跡夾。
    """

    _OUT = ("M-R1 x p90=1.0\nM-R4 park_stop_block 0 件；無憑證停點 0 個\n"
            "M-K2 x：0 次／\n")

    def _calls(self, module, fn) -> list:
        seen = []

        def fake_run(argv, *, cwd, env, timeout):
            seen.append((argv, env))
            return _proc(0, self._OUT)

        ctx = _Ctx(_Sandbox(self.root))
        with mock.patch.object(module, "run", fake_run):
            fn(ctx)
        return seen

    def test_history_measurements_do_not_read_the_sandbox_residences(self):
        from lib.realverify.cases import wp_ob4, wp_ob5  # noqa: PLC0415

        for module, fn in ((wp_ob5, wp_ob5.rv_ob5), (wp_ob4, wp_ob4.rv_ob4)):
            argv, env = self._calls(module, fn)[0]
            self.assertEqual(env.get("AUTOSDD_TRACE_DIR"), os.environ.get("AUTOSDD_TRACE_DIR"),
                             module.__name__)
            self.assertIn("--base", argv, module.__name__)

    def test_no_case_hands_a_sandbox_env_to_waste_census(self):
        cases = _TOOLS / "lib" / "realverify" / "cases"
        bad = [f"{p.name}:{n}" for p in sorted(cases.glob("*.py"))
               for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if ("waste_census" in line or "census)," in line)
               and ("env=sb.env(" in line or "env=_env(sb" in line)]
        self.assertEqual(bad, [])


class SoakCarrierTest(_Base):
    """受測模組：`tools/lib/realverify/cases/wp_soak.py`（分段續租與替身注入；假時鐘，不起排程）。

    WHY（OI-20261120-004／-005）：30 分租約撐不過哨兵 900 秒一次的重排；OS 起的 tick 落到真 claude。
    """

    def _six_hours(self, keeper_factory) -> list[str]:
        """假時鐘走 6 小時：每 60 秒一圈、每 900 秒一次重排登記；回被拒的原因。"""
        home = self.root / "home"
        home.mkdir()
        base = datetime.now().astimezone()
        clock = [0]
        now = lambda: base + timedelta(seconds=clock[0])  # noqa: E731
        sandbox_scope.write_identity(home, run_id="t", sid="s", owner_pid=os.getpid(), now=base)
        sandbox_scope.grant(home, until=base + timedelta(minutes=30), now=base)  # 武裝時的預設
        keeper = keeper_factory(SimpleNamespace(home=home), lambda: clock[0], now)
        refused = []
        for clock[0] in range(0, 21_600 + 1, 60):
            keeper.renew()
            if clock[0] % 900 == 0:
                verdict = sandbox_scope.register_verdict(
                    cwd=home, fire_at=now() + timedelta(seconds=900), now=now())
                if not verdict.allow:
                    refused.append(verdict.reason)
        return refused

    def test_segmented_renewal_keeps_every_reschedule_allowed_for_six_hours(self):
        self.assertEqual(self._six_hours(
            lambda sb, clock, now: wp_soak.LeaseKeeper(sb, clock=clock, now=now)), [])

    def test_without_renewal_the_patrol_is_refused(self):
        refused = self._six_hours(lambda *_a: SimpleNamespace(renew=lambda: None))
        self.assertIn("lease_shorter_than_fire", refused)

    def test_the_keeper_answers_the_probe_from_the_sandbox_not_the_real_endpoint(self):
        """WHY（OI-20261120-005，2026-12-26 短跑 1296 秒）：額度檔過期 ⇒ 探測改問真端點，真端點
        限流就多等一個巡邏間隔。對照組：同一份檔放 15 分鐘（一個巡邏間隔）就會去問真端點。"""
        from lib.realverify.cases import wp_sk2  # noqa: PLC0415

        home = self.root / "home"
        home.mkdir()
        now = datetime.now().astimezone()
        sandbox_scope.write_identity(home, run_id="t", sid="s", owner_pid=os.getpid(), now=now)
        wp_sk2.SoakKeeper(SimpleNamespace(home=home)).renew()
        asked = []
        refresh = lambda: asked.append(1)  # noqa: E731  # 真端點的替身：回 None＝量不到
        with mock.patch.dict(os.environ, {"AUTOSDD_QUOTA_CACHE_DIR": str(home / "qcache")}):
            verdict = quota_gate.endpoint_probe_verdict(now + timedelta(seconds=60),
                                                        refresh=refresh)
            self.assertTrue(verdict and verdict["open"], verdict)
            self.assertEqual(asked, [])
            stale = quota_gate.endpoint_probe_verdict(now + timedelta(seconds=900),
                                                      refresh=refresh)
            self.assertEqual((stale, asked), (None, [1]))

    def test_standin_replaces_the_default_claude_of_the_sandbox_planner(self):
        root = self.root / "sbx"
        (root / "tools").mkdir(parents=True)
        planner = root / "tools" / "session_resume_planner.py"
        planner.write_bytes((_TOOLS / "session_resume_planner.py").read_bytes())
        for args in (["init", "-q"], ["config", "user.email", "rv@example.invalid"],
                     ["config", "user.name", "rv"]):
            subprocess.run(["git", *args], cwd=root, check=True,  # noqa: S603,S607
                           capture_output=True)
        exe = root / "bin" / "claude.exe"
        ctx = _Ctx(SimpleNamespace(root=root, home=root))
        ctx.fake_claude = lambda sb, **kw: exe
        wp_soak.inject_standin_claude(ctx, ctx.sb, self.root / "t.jsonl")
        self.assertIn(f'dest="probe_command", default={str(exe)!r},',
                      planner.read_text(encoding="utf-8"))
        self.assertTrue(sandbox_scope.exe_in_home(exe, root))


if __name__ == "__main__":
    unittest.main()
