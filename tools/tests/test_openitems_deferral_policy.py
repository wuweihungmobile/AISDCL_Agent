"""OIR 延後判準依項目性質分級（OI-20261209-011；D1 案例自宣告、D2 只認真人在場、D3 升級不變）。

WHY：驅動器原本只要同專案 15 分鐘內有任何對話記錄就把所有項目延後（含保溫 ping 產生的 assistant
記錄），額度延後也一體套用——零 token、只碰自己沙盒的長案與觀測項結構上永遠跑不到。判準改為案例模組
自宣告 `NEEDS_QUIET_WINDOW`／`SPENDS_CLAUDE_TOKENS`，互動中只認真人提示。
"""
from __future__ import annotations

import json
import os
import re
import sys
import unittest
from datetime import UTC, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_openitems_drive as base  # noqa: E402

drive, driver_run, throttle = base.drive, base.driver_run, base.throttle
HOT_PACE = throttle.Pace(False, reason="pace_rc")  # 讀不到額度 ⇒ 會 quota 延後


def _info(quiet: bool, spends: bool, kind: str = "normal") -> drive.CaseInfo:
    return drive.CaseInfo(kind=kind, wall_minutes=60, needs_quiet_window=quiet,
                          spends_claude_tokens=spends)


class DeferralPolicyTest(base.DriverTestCase):
    def _fire(self, quiet: bool, spends: bool, *, interactive: bool, pace=base.OK_PACE) -> str:
        item_id = self.open_item()
        self.drive_item(item_id)
        deps = self.deps(case_info=lambda _c: _info(quiet, spends),
                         interactive=lambda _r, _n: interactive, pace=lambda _n: pace)
        self.fire(item_id, deps)
        self._id = item_id
        att = self.evs(item_id, "attempt")
        return f"{att[-1]['result']}:{att[-1].get('reason', '')}" if att else "none"

    def test_quiet_not_needed_runs_despite_interactive(self):
        self.assertEqual(self._fire(False, True, interactive=True), "pass:")

    def test_quiet_needed_still_yields_to_interactive(self):
        self.assertEqual(self._fire(True, True, interactive=True), "deferred:interactive")

    def test_zero_token_ignores_quota_deferral(self):
        self.assertEqual(self._fire(False, False, interactive=False, pace=HOT_PACE), "pass:")

    def test_token_spender_still_defers_on_quota(self):
        outcome = self._fire(False, True, interactive=False, pace=HOT_PACE)
        self.assertEqual(outcome, "deferred:quota")

    def test_zero_token_does_not_consume_a_window_slot(self):
        since = self.clock() - timedelta(hours=1)
        self._fire(False, False, interactive=False)
        self.assertEqual(throttle.runs_in_window(since), 0)
        self._fire(False, True, interactive=False)  # 對照：花 token 的項目要佔名額
        self.assertEqual(throttle.runs_in_window(since), 1)

    def test_undeclared_case_keeps_conservative_defaults(self):
        info = drive.CaseInfo()
        self.assertEqual((info.needs_quiet_window, info.spends_claude_tokens), (True, True))

    def test_deferrals_exhausted_still_counts_only_interactive(self):  # D3
        item_id = self.open_item()
        self.drive_item(item_id)
        deps = self.deps(case_info=lambda _c: _info(True, True), interactive=lambda _r, _n: True)
        for _ in range(self.params["max_deferrals"]):
            self.fire(item_id, deps)
        self.assertEqual(self.item(item_id)["state"], "escalated")

    def test_case_info_reads_module_declarations(self):
        import types
        mod = types.ModuleType("oi_deferral_decl")
        mod.NEEDS_QUIET_WINDOW, mod.SPENDS_CLAUDE_TOKENS = False, False
        sys.modules["oi_deferral_decl"] = mod
        self.addCleanup(sys.modules.pop, "oi_deferral_decl", None)

        def fn(_c):
            return None
        fn.__module__ = "oi_deferral_decl"
        reg = {"RV-D": types.SimpleNamespace(family="f", fn=fn, long=True)}
        info = drive.case_info("RV-D", reg)
        self.assertEqual((info.needs_quiet_window, info.spends_claude_tokens), (False, False))


class HumanPresenceTest(unittest.TestCase):
    """D2：保溫／叫醒型記錄不算「互動中」，真人提示才算。"""

    def setUp(self) -> None:
        self.clock = base.Clock()
        self.root = base.make_root()
        self.addCleanup(base.shutil.rmtree, self.root, True)
        self.projects = self.root / "projects"
        self.projects.mkdir()

    def _write(self, records: list[dict]) -> None:
        path = self.projects / "s1.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        now = self.clock().timestamp()
        os.utime(path, (now, now))

    def _stamp(self, minutes_ago: int) -> str:
        return (self.clock().astimezone(UTC) - timedelta(minutes=minutes_ago)
                ).isoformat().replace("+00:00", "Z")

    def _active(self) -> bool:
        return throttle.interactive_active(self.root, self.clock(), self.projects)

    def test_keepwarm_assistant_and_task_notification_do_not_count(self):
        self._write([
            {"type": "assistant", "timestamp": self._stamp(1)},
            {"type": "user", "origin": {"kind": "human"}, "timestamp": self._stamp(2),
             "message": {"content": "<task-notification>done</task-notification>"}},
        ])
        self.assertFalse(self._active())

    def test_recent_human_prompt_counts(self):
        self._write([{"type": "user", "origin": {"kind": "human"}, "timestamp": self._stamp(3),
                      "message": {"content": "繼續"}}])
        self.assertTrue(self._active())

    def test_old_human_prompt_does_not_count(self):
        self._write([{"type": "user", "origin": {"kind": "human"}, "timestamp": self._stamp(40),
                      "message": {"content": "繼續"}}])
        self.assertFalse(self._active())


class RealDeclarationsAndRealTranscriptsTest(base.DriverTestCase):
    """端到端（驅動器入口 `run_driver` 全程走真值：真案例模組宣告經 `drive.case_info`、真逐字稿檔經
    `throttle.interactive_active`，用 CLAUDE_CONFIG_DIR 指到拋棄式目錄）。只換三個外部縫：排程後端、
    runner、`--pace`（讀不到額度＝會 quota 延後）。劃界：不起真 claude、不建真排程。"""

    def setUp(self) -> None:
        super().setUp()
        self.home = self.root / "claude_home"
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(self.root.resolve()))
        self.projects = self.home / "projects" / slug
        self.projects.mkdir(parents=True)
        patcher = base.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _transcript(self, *records: dict) -> None:
        path = self.projects / "s1.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        now = self.clock().timestamp()
        os.utime(path, (now, now))

    def _stamp(self) -> str:
        two_minutes_ago = self.clock().astimezone(UTC) - timedelta(minutes=2)
        return two_minutes_ago.isoformat().replace("+00:00", "Z")

    def _drive(self, case_id: str) -> tuple[str, int]:
        item_id = self.open_item(check={"realverify": case_id})
        self.drive_item(item_id)
        runner = base.FakeRun(self.root, self.clock)
        deps = self.deps(case_info=drive.case_info, interactive=throttle.interactive_active,
                         pace=lambda _n: HOT_PACE, run=runner)
        self.fire(item_id, deps)
        return self.evs(item_id, "attempt")[-1]["result"], len(runner.calls)

    def _human(self) -> dict:
        return {"type": "user", "origin": {"kind": "human"}, "timestamp": self._stamp(),
                "message": {"content": "你好"}}

    def _keepwarm(self) -> dict:
        return {"type": "assistant", "timestamp": self._stamp()}

    def test_zero_token_observe_runs_with_human_present_and_quota_blind(self):
        self._transcript(self._human())
        result, calls = self._drive("RV-OB5")
        self.assertNotEqual(result, "deferred")
        self.assertEqual(calls, 1)

    def test_quiet_needing_case_defers_for_human_but_not_for_keepwarm(self):
        self._transcript(self._human())
        self.assertEqual(self._drive("RV-T3"), ("deferred", 0))
        self._transcript(self._keepwarm())
        result, _calls = self._drive("RV-T3")
        # 保溫記錄不擋；之後只剩額度（hot pace）
        self.assertNotEqual(result, "deferred:interactive")
        self.assertEqual(self.evs(self.item_ids()[-1], "attempt")[-1]["reason"], "quota")

    def item_ids(self) -> list[str]:
        return [e["id"] for e in self.events() if e["ev"] == "open"]


class LongCaseModulesDeclareDeferralNatureTest(unittest.TestCase):
    """機械鎖：KIND 為 long／soak／observe 的案例模組必須顯式宣告兩個常數（缺一即紅）。"""

    def test_every_long_soak_observe_module_declares_both_constants(self):
        from lib.realverify.cases import discover
        mods = {sys.modules[c.fn.__module__] for c in discover().values()
                if c.fn.__module__ in sys.modules}
        governed = [m for m in mods if getattr(m, "KIND", "normal") in ("long", "soak", "observe")]
        self.assertGreaterEqual(len(governed), 5)  # 母體不得悄悄縮成空集
        missing = sorted(m.__name__ for m in governed
                         if not all(isinstance(getattr(m, k, None), bool)
                                    for k in ("NEEDS_QUIET_WINDOW", "SPENDS_CLAUDE_TOKENS")))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
