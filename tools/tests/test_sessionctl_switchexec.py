"""`switchexec`：C 列邊界成本換手的執行面（TCS-AutoSwitch REQ-AS-03／05／06／07／08／09／10）。

WHY：`decide` 的 C 列只是純函式；執行面錯了＝該換不換（多付讀取費）或不該換硬換（丟上下文）。
判準單一家：這裡的假 `plan_fn` 只組 `Inputs`、判決一律走真 `switchplan.decide`，不複製判準。
縫：tmp 逐字稿／交接包／痕跡目錄（整檔圍住，不碰真實 ~/.autosdd）；launcher／preflight 注入。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _quota_fence import calm_quota_env  # noqa: E402

from lib.sessionctl import (  # noqa: E402
    control,
    forward,
    handoff,
    keepwarm,
    seal,
    switchexec,
    switchfacts,
    switchplan,
)

SID = "d4ed2654-9181-4df1-a6e6-2d712956e23b"
HOOK = _REPO / ".claude" / "hooks" / "sessionctl_guard.py"
#: TCS §1.1.2 E2E 載具用值（皆在值域內）：R＝F·(1+q_b)＝1000，單回合 0.1·(c−B) 在 c≥1.1 萬即達標
ENV = {"AUTOSDD_SWITCH_FRESH_COST_UNITS": "1000", "AUTOSDD_SWITCH_BOUNDARY_Q": "0",
       "AUTOSDD_SWITCH_STEADY_CTX_TOKENS": "1000"}


def _turn(ctx: int, mid: str = "m1") -> str:
    use = {"input_tokens": 1, "cache_read_input_tokens": ctx - 1, "output_tokens": 5,
           "cache_creation_input_tokens": 0}
    return json.dumps({"type": "assistant", "timestamp": datetime.now(UTC).isoformat(),
                       "message": {"id": mid, "model": "claude-x", "usage": use}}) + "\n"


class _Box(unittest.TestCase):
    """tmp 圍籬：逐字稿、交接包目錄、痕跡目錄；環境以 `mock.patch.dict` 圍住整個測試。"""

    ctx = 20_000

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="sc-swx-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.transcript = self.tmp / f"{SID}.jsonl"
        self.transcript.write_text(_turn(self.ctx), encoding="utf-8")
        (self.tmp / "handoff").mkdir()
        self.env = {**ENV, "AUTOSDD_TRACE_DIR": str(self.tmp / "tr"),
                    "AUTOSDD_HANDOFF_DIR": str(self.tmp / "handoff"), **calm_quota_env(self.tmp)}
        fence = mock.patch.dict(os.environ, self.env)
        fence.start()
        self.addCleanup(fence.stop)
        os.environ.pop("AUTOSDD_UNATTENDED", None)

    def payload(self, tool: str = "Agent", **extra) -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": tool, "session_id": SID,
                "transcript_path": str(self.transcript),
                "tool_input": {"subagent_type": "general-purpose", "model": "sonnet",
                               "description": "d", "prompt": "請逐字保留這段派工原文"}, **extra}

    def plan_fn(self, **over):
        base = {"ctx": self.ctx, "premium": 5000.0, "hard": 850_000, "env": self.env}

        def fn(payload, sid, env, now, trace=False):
            inputs = switchplan.Inputs(**{**base, **over})
            return inputs, switchplan.decide(inputs)
        return fn

    def verdict(self, point="pretool", payload=None, env=None, **over):
        seams = {"plan_fn": self.plan_fn(**{k: v for k, v in over.items() if k not in
                                            ("ensure", "launcher", "preflight")}),
                 **{k: v for k, v in over.items() if k in ("ensure", "launcher", "preflight")}}
        return switchexec.verdict(payload or self.payload(), point, env or self.env, **seams)

    def ensure(self, sid, tp, env=None):
        path = self.tmp / "handoff" / f"{SID}_20261205T000000Z.md"
        path.write_text("# pkg\n", encoding="utf-8")
        return path

    def trace_rows(self) -> list[dict]:
        path = self.tmp / "tr" / "autosdd_session_switch.jsonl"
        if not path.is_file():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


class PretoolTest(_Box):
    def test_due_dispatch_is_blocked_and_the_original_text_is_kept(self) -> None:
        """REQ-AS-05：到期且無在飛代理 ⇒ block；tool_input 原文逐字落 dispatch-1；寫到期標記。"""
        got = self.verdict(ensure=self.ensure)
        self.assertEqual(got.kind, "block")
        self.assertIn("邊界換手", got.text)
        side = next((self.tmp / "handoff").glob("*.dispatch-1.json"))
        self.assertEqual(json.loads(side.read_text(encoding="utf-8"))["prompt"],
                         self.payload()["tool_input"]["prompt"])
        self.assertEqual(switchexec.read_due(SID)["origin"], "dispatch")
        self.verdict(ensure=self.ensure)
        self.assertTrue(list((self.tmp / "handoff").glob("*.dispatch-2.json")))

    def test_inflight_agents_never_block_only_note(self) -> None:
        """REQ-AS-03／E2E-AS-18（函式層）：到期但有在飛代理 ⇒ 不擋、只附一行提示、不落 sidecar。"""
        got = self.verdict(agents=1, ensure=self.ensure)
        self.assertEqual((got.kind, got.text), ("note", switchexec.DRAIN_NOTE))
        self.assertFalse(list((self.tmp / "handoff").glob("*.dispatch-*.json")))

    def test_every_suppression_row_passes_the_dispatch_through(self) -> None:
        """REQ-AS-03：hold／K=1 待決／額度 NODISPATCH／防抖 ⇒ 都不擋（決策取自 decide）。"""
        quota = switchplan.Quota(action="NODISPATCH")
        for name, over in (("hold", {"hold": True}), ("k1", {"k1_pending": True}),
                           ("quota", {"quota": quota}), ("debounce", {"since_takeover_min": 5}),
                           ("handed", {"handed_over": True})):
            with self.subTest(name):
                self.assertEqual(self.verdict(ensure=self.ensure, **over).kind, "pass")

    def test_gates_unattended_off_and_subagent_calls(self) -> None:
        """REQ-AS-03①／REQ-AS-10：無人窗口、總開關 off、C 列 off、子代理自己的呼叫 ⇒ 一律放行。"""
        for name, env in (("unattended", {**self.env, "AUTOSDD_UNATTENDED": "1"}),
                          ("mode_off", {**self.env, "AUTOSDD_SESSION_SWITCH_MODE": "off"}),
                          ("boundary_off", {**self.env, "AUTOSDD_SWITCH_BOUNDARY_MODE": "off"})):
            with self.subTest(name):
                self.assertEqual(self.verdict(env=env, ensure=self.ensure).kind, "pass")
        self.assertEqual(self.verdict(payload=self.payload(agent_id="a1")).kind, "pass")

    def test_notify_only_speaks_and_never_blocks(self) -> None:
        """REQ-AS-10：notify ⇒ 不擋派工、不落 sidecar，附「僅提示」。"""
        got = self.verdict(mode="notify", ensure=self.ensure)
        self.assertEqual(got.kind, "note")
        self.assertIn(switchexec.NOTIFY_LABEL, got.text)
        self.assertFalse(list((self.tmp / "handoff").glob("*.dispatch-*.json")))

    def test_non_windows_degrades_to_notify_on_every_platform(self) -> None:
        """E2E-AS-17（備援：平台各一條，不只在 Windows 跑）：非 Windows ⇒ `boundary_mode_of` 填
        notify ⇒ 只出聲、不擋；環境明設 off 仍是 off（不被平台規則抬高）。"""
        from lib.sessionctl import switchfacts
        self.assertEqual(switchfacts.boundary_mode_of(self.env, "linux"), "notify")
        self.assertEqual(switchfacts.boundary_mode_of(self.env, "darwin"), "notify")
        off = {**self.env, "AUTOSDD_SWITCH_BOUNDARY_MODE": "off"}
        self.assertEqual(switchfacts.boundary_mode_of(off, "linux"), "off")
        got = self.verdict(boundary_mode=switchfacts.boundary_mode_of(self.env, "linux"),
                           ensure=self.ensure)
        self.assertEqual((got.kind, got.why), ("note", "boundary(notify)"))

    def test_small_context_never_reaches_the_plan(self) -> None:
        """前置便宜判斷：A 未到期 ⇒ 不呼叫整張決策表（plan_fn 一呼叫就失敗）。"""
        self.transcript.write_text(_turn(900), encoding="utf-8")

        def boom(*a, **k):
            raise AssertionError("不該付決策表成本")
        self.assertEqual(switchexec.verdict(self.payload(), "pretool", self.env,
                                            plan_fn=boom).kind, "pass")


class StopTest(_Box):
    def test_unsealed_due_stop_is_pushed_back_once_with_the_boundary_wording(self) -> None:
        """REQ-AS-06：無在飛代理＋未封存 ⇒ push；notify 字面含「邊界換手（僅提示）」。"""
        got = self.verdict("stop_push", self.payload())
        self.assertEqual(got.kind, "push")
        self.assertIn("邊界換手", got.text)
        note = self.verdict("stop_push", self.payload(), mode="notify")
        self.assertEqual(note.kind, "push")
        self.assertIn(switchexec.NOTIFY_LABEL, note.text)
        self.assertIn("systemMessage", switchexec.show_fields(note.text))
        self.assertEqual(switchexec.show_fields(got.text), {})

    def test_sealed_stop_is_not_pushed_again_and_keeps_the_dispatch_origin(self) -> None:
        switchexec.write_due(SID, "dispatch", package="p")
        got = self.verdict("stop_push", self.payload(), sealed=control.SEAL_EFFECTIVE)
        self.assertEqual(got.kind, "pass")
        self.assertEqual(switchexec.read_due(SID)["origin"], "dispatch")

    def test_agents_in_flight_give_a_note_not_a_push(self) -> None:
        got = self.verdict("stop_push", self.payload(), agents=1)
        self.assertEqual((got.kind, got.text), ("note", switchexec.DRAIN_NOTE))


    def test_stop_note_point_has_no_side_effects_even_on_the_second_stop(self) -> None:
        """QA P3-2：第二次 Stop（stop_hook_active）的附註不得寫假的 push 痕跡或 due 標記。"""
        again = self.payload(stop_hook_active=True)
        self.assertEqual(switchexec.stop_note(again, self.env, plan_fn=self.plan_fn()), "")
        self.assertEqual([r for r in self.trace_rows() if r.get("outcome") == "push"], [])
        self.assertIsNone(switchexec.read_due(SID))
        self.assertEqual(self.verdict("stop_note", self.payload(), agents=1).kind, "note")


class FallbackTest(_Box):
    """REQ-AS-07／16：Stop 備援 spawn（任何次，含 stop_hook_active；判準住 `sealhandover`）。"""

    def setUp(self) -> None:
        super().setUp()
        self.pkg = self.ensure(SID, self.transcript)
        seal.sealed_path(self.pkg).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        switchexec.write_due(SID, "dispatch", package=str(self.pkg), attempts=0)
        self.launched: list = []

    def run_stop(self, tasks=(), *, plat="win32", sealed=control.SEAL_EFFECTIVE, left=(), **over):
        payload = {"hook_event_name": "Stop", "session_id": SID, "stop_hook_active": True,
                   "transcript_path": str(self.transcript), "background_tasks": list(tasks)}
        with mock.patch.object(seal, "effective", return_value=sealed):
            return switchexec.verdict(
                payload, "stop_fallback", over.pop("env", self.env), plan_fn=self.plan_fn(**over),
                launcher=lambda p: self.launched.append(p) or 4242,
                preflight=lambda p: list(left), platform_name=plat)

    def test_sealed_and_due_launches_the_worker_even_when_stop_hook_is_active(self) -> None:
        got = self.run_stop()
        self.assertEqual((got.kind, self.launched), ("spawn", [self.pkg]))
        row = [r for r in self.trace_rows() if r.get("outcome") == "spawned"][-1]
        self.assertEqual(row["pid"], 4242)

    def test_each_blocker_keeps_the_marker_and_leaves_a_reason(self) -> None:
        shell = [{"type": "shell", "status": "running", "command": "ci_wait"}]
        notify = {**self.env, "AUTOSDD_SESSION_SWITCH_MODE": "notify"}
        cases = (("bg_tasks", dict(tasks=shell)),
                 ("not_sealed:none", dict(sealed=control.SEAL_NONE)),
                 ("platform", dict(plat="linux")), ("preflight", dict(left=["工作樹髒"])),
                 ("mode_notify", dict(env=notify)))
        for why, kw in cases:
            with self.subTest(why):
                self.assertEqual(self.run_stop(**kw).why, why)
        for why, fact in (("k1_pending", "k1_of"), ("hold", "hold_of")):  # 封存後才出現的事實
            with self.subTest(why), mock.patch.object(switchfacts, fact, return_value=True):
                self.assertEqual(self.run_stop().why, why)
        self.assertEqual(self.launched, [])
        self.assertIsNotNone(switchexec.read_due(SID))

    def test_attempts_are_capped_so_a_dead_worker_is_not_retried_every_stop(self) -> None:
        for _ in range(switchexec.MAX_ATTEMPTS):  # 以痕跡計數，不靠到期標記欄位
            switchexec._trace(SID, "stop_fallback", "spawned", package=str(self.pkg))
        self.assertEqual(self.run_stop().why, "attempts_exhausted")

    def test_stop_origin_sealed_session_is_spawned(self) -> None:
        """DEF-200-703：sid 75c537aa 形態（origin=stop、無 package 欄）舊碼靜默 PASS、閒置 176 分；
        備援不再問起點，只問「封存已完成、有沒有人接手」。"""
        switchexec.write_due(SID, "stop")
        switchexec.due_path(SID).write_text(json.dumps({"origin": "stop"}), encoding="utf-8")
        self.assertEqual(self.run_stop().kind, "spawn")
        self.assertEqual(self.launched, [self.pkg])

    def test_the_boundary_off_mode_never_gates_a_sealed_handover(self) -> None:
        """DEF-200-703 QA P2-1：邊界模式只管 C 列觸發；封存不論來源，有效封存即交棒。"""
        got = self.run_stop(env={**self.env, "AUTOSDD_SWITCH_BOUNDARY_MODE": "off"})
        self.assertEqual(got.kind, "spawn")

    def test_the_boundary_notify_mode_never_gates_a_sealed_handover_either(self) -> None:
        got = self.run_stop(env={**self.env, "AUTOSDD_SWITCH_BOUNDARY_MODE": "notify"})
        self.assertEqual(got.kind, "spawn")

    def test_the_worker_argv_is_detached_and_carries_the_origin(self) -> None:
        seen: dict = {}

        def runner(argv, **kw):
            seen.update(argv=argv, **kw)
            return 0, "", 77
        self.assertEqual(switchexec.launch_worker(self.pkg, runner=runner), 77)
        self.assertEqual(seen["argv"][-4:], ["--spawn", str(self.pkg), "--origin", "stop_fallback"])
        self.assertFalse(seen["creationflags"] and seen["wait"])

    def test_cli_accepts_origin_and_a_failed_worker_leaves_a_trace(self) -> None:
        """`handoff --spawn --origin` 不是 usage 錯誤；失敗 ⇒ 痕跡 worker_failed（兜底交轉送）。"""
        env = {**self.env, "AUTOSDD_SESSION_SWITCH_MODE": "notify"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stderr"):
            rc = handoff.cli(["--spawn", str(self.pkg), "--origin", "stop_fallback"])
        self.assertNotEqual(rc, 0)
        self.assertTrue([r for r in self.trace_rows() if r.get("outcome") == "worker_failed"])


class KeepwarmAndForwardTest(_Box):
    def test_sealed_and_due_makes_keepwarm_skip_with_switch_due(self) -> None:
        """REQ-AS-09：封存且到期 ⇒ `skip_reason`＝switch_due；沒有 `.sealed` ⇒ 不影響。"""
        pkg = self.ensure(SID, self.transcript)
        switchexec.write_due(SID, "stop")
        self.assertNotEqual(keepwarm.skip_reason(SID, self.env, ctx=self.ctx), "switch_due")
        seal.sealed_path(pkg).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        with mock.patch.object(handoff, "spawn_preflight", return_value=[]), \
                mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(keepwarm.skip_reason(SID, self.env, ctx=self.ctx), "switch_due")

    def test_keepwarm_stays_when_the_stop_fallback_would_not_open_a_window(self) -> None:
        """DEF-200-703 QA P2-2：停掛保溫的前提是備援真的會 spawn；推回／非 Windows／前置不過／
        attempts 用盡時沒有任何叫醒源，保溫照掛（否則快取冷掉卻沒人接手）。"""
        pkg = self.ensure(SID, self.transcript)
        switchexec.write_due(SID, "stop")
        seal.sealed_path(pkg).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        exhausted = [("spawned", {})] * switchexec.MAX_ATTEMPTS
        cases = (("platform", "linux", [], {}, []), ("preflight", "win32", ["工作樹髒"], {}, []),
                 ("mode_notify", "win32", [], {"AUTOSDD_SESSION_SWITCH_MODE": "notify"}, []),
                 ("attempts", "win32", [], {}, exhausted))
        for w, plat, lf, extra, prior in cases:
            with self.subTest(w), mock.patch.object(handoff, "spawn_preflight", return_value=lf), \
                    mock.patch.object(sys, "platform", plat):
                for outcome, _ in prior:
                    switchexec._trace(SID, "stop_fallback", outcome, package=str(pkg))
                self.assertFalse(switchexec.keepwarm_skip(SID, {**self.env, **extra}), w)
                self.assertNotEqual(keepwarm.skip_reason(SID, {**self.env, **extra}, ctx=self.ctx),
                                    "switch_due", w)

    def test_full_pings_and_big_context_push_a_preseal(self) -> None:
        """REQ-AS-09：帳滿 ∧ c＞F4 臨界 ∧ 未封存 ⇒ 預封存；已封存／小上下文／hold ⇒ 不推。"""
        args = (self.payload(), SID, 400_000, 9, 9, self.env)
        self.assertIn("預封存", switchexec.preseal_text(*args))
        self.assertEqual(switchexec.preseal_text(self.payload(), SID, 500, 9, 9, self.env), "")
        with mock.patch.object(seal, "effective", return_value=control.SEAL_EFFECTIVE):
            self.ensure(SID, self.transcript)
            self.assertEqual(switchexec.preseal_text(*args), "")

    def _forward(self, *, cold: bool, due: bool) -> dict:
        pkg = self.ensure(SID, self.transcript)
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "prompt": "新問題"}
        now = datetime.now(UTC)
        with mock.patch.object(forward.switchexec, "forward_due", return_value=due):
            return forward._forward_verdict(
                pkg, payload, self.env, now, spawn=lambda *a, **k: 0, alive=lambda pid: True,
                cache=lambda *a: {"cold": cold, "idle_s": 4000}, crons=lambda sid: False,
                preflight=lambda p: [], refresh=lambda *a, **k: None, plat="win32", mode="auto")

    def test_forward_wording_is_split_between_hot_boundary_and_cold(self) -> None:
        """REQ-AS-08：熱快取的 C 到期轉送文案含「邊界成本」、不含「快取已冷」；冷快取照舊。"""
        hot = self._forward(cold=False, due=True)
        self.assertEqual(hot["kind"], "block")
        self.assertIn("邊界成本", hot["text"])
        self.assertNotIn("快取已冷", hot["text"])
        cold = self._forward(cold=True, due=False)
        self.assertEqual(cold["kind"], "block")
        self.assertIn("快取已冷", cold["text"])
        self.assertEqual(self._forward(cold=False, due=False)["kind"], "pass")


class HookSubprocessTest(_Box):
    """真 hook 行程（`.claude/hooks/sessionctl_guard.py`，子行程餵 payload）：到期擋、備援負面。"""

    def run_hook(self, payload: dict, **extra) -> subprocess.CompletedProcess:
        # HOME 指到空 tmp：額度快取／park 標記讀不到 ⇒ 量不到偏續跑，不受開發機即時額度影響
        home = {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")}
        env = {**os.environ, **self.env, **home, **extra}
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env=env,
                              timeout=120, check=False)

    def test_real_stop_with_a_running_shell_does_not_spawn_nor_block(self) -> None:
        """E2E-AS-05 真 Stop 子案：背景 shell 在跑 ⇒ rc 0、不 block、標記保留、痕跡留因。"""
        pkg = self.ensure(SID, self.transcript)
        seal.sealed_path(pkg).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        switchexec.write_due(SID, "dispatch", package=str(pkg), attempts=0)
        stop = {"hook_event_name": "Stop", "session_id": SID, "stop_hook_active": True,
                "transcript_path": str(self.transcript),
                "background_tasks": [{"type": "shell", "status": "running", "command": "x"}]}
        proc = self.run_hook(stop)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("decision", proc.stdout)
        self.assertIsNotNone(switchexec.read_due(SID))
        self.assertIn("bg_tasks", [r.get("why") for r in self.trace_rows()])

    def test_real_hook_blocks_a_due_dispatch_and_notify_does_not(self) -> None:
        """E2E-AS-03／16（hook 層，真 `controlfacts.plan`）：到期 ⇒ rc 2、文案含「邊界換手」、
        `switch_plan` 末筆 `SWITCH_NOW boundary`；notify ⇒ rc 0、不落 sidecar。"""
        proc = self.run_hook(self.payload(), AUTOSDD_SESSION_SWITCH_MODE="auto")
        last = [r for r in self.trace_rows() if r.get("event") == control.EV_SWITCH_PLAN][-1]
        self.assertIn("flags", last)
        side = list((self.tmp / "handoff").glob("*.dispatch-*.json"))
        if sys.platform == "win32":  # 只有 Windows 有已驗證的開窗載具（鐵律三）：auto 才真擋
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("邊界換手", proc.stderr)
            self.assertEqual((last["action"], last["reason"]), ("SWITCH_NOW", "boundary"))
            self.assertEqual(len(side), 1)
        else:  # 其他平台：同一份到期事實只降成出聲（notify），不擋、不落 sidecar
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertEqual((last["action"], last["reason"]),
                             ("SWITCH_NOW", "boundary(notify)"))
            self.assertEqual(side, [])
        for f in side:
            f.unlink()
        quiet = self.run_hook(self.payload(), AUTOSDD_SWITCH_BOUNDARY_MODE="notify")
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertFalse(list((self.tmp / "handoff").glob("*.dispatch-*.json")))

    def test_real_hook_stop_pushes_the_seal_once_and_notify_says_so(self) -> None:
        """E2E-AS-04／16（hook 層）：Stop 推回封存、第二次放行；notify 推回帶 systemMessage。"""
        stop = {"hook_event_name": "Stop", "session_id": SID, "background_tasks": [],
                "transcript_path": str(self.transcript)}
        first = self.run_hook(stop)
        self.assertEqual(first.returncode, 0, first.stderr)
        out = json.loads(first.stdout)
        self.assertEqual(out["decision"], "block")
        self.assertIn("邊界換手", out["reason"])
        self.assertEqual(self.run_hook({**stop, "stop_hook_active": True}).stdout.strip(), "")
        quiet = json.loads(self.run_hook(stop, AUTOSDD_SWITCH_BOUNDARY_MODE="notify").stdout)
        self.assertIn(switchexec.NOTIFY_LABEL, quiet["systemMessage"])

    def test_real_hook_unattended_never_blocks_a_due_dispatch(self) -> None:
        """E2E-AS-13（hook 層）：無人窗口 ⇒ 不擋派工、rc 0、不寫 sidecar。"""
        proc = self.run_hook(self.payload(), AUTOSDD_UNATTENDED="1")
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, ""), proc.stderr)
        self.assertFalse(list((self.tmp / "handoff").glob("*.dispatch-*.json")))


if __name__ == "__main__":
    unittest.main()
