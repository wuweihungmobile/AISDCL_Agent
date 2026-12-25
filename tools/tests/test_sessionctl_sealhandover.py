"""`sealhandover`：封存交棒完成閘（TCS-AutoSwitch REQ-AS-16／17；E2E-AS-22～31；DEF-200-703）。

WHY：sid 75c537aa 封存後結束回合，推回文字承諾「hook 會代為開新視窗」，但 Stop 備援只認 dispatch
起點、不符就靜默 PASS 不留痕跡 ⇒ 舊視窗閒置 176 分。這裡的測試編碼「承諾 ⇔ 實作」：
任何有效封存都會被接手（不論起點），每個不開窗的分支都有痕跡與原因，沒有任何分支靜默。
縫：tmp 逐字稿／交接包／痕跡目錄（整檔圍住）；`plan_fn`／`preflight`／`launcher`／`platform_name`。
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _quota_fence import calm_quota_env  # noqa: E402

from lib.sessionctl import (  # noqa: E402
    converge,
    handoff,
    midwork,
    park,
    quotawall_schema,
    seal,
    sealhandover,
    switchexec,
    switchfacts,
    switchplan,
)

SID = "75c537aa-b413-491b-87eb-44a998fdaf65"
HOOK = _REPO / ".claude" / "hooks" / "sessionctl_guard.py"
FIXTURE = _REPO / "tools" / "tests" / "fixtures" / "autoswitch" / "stop-origin-75c537aa"
MAIN = "\n\n".join(f"{h}\n內容 {i}" for i, h in enumerate(handoff.SECTIONS))
NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)


def _turn(ctx: int, at: datetime) -> str:
    use = {"input_tokens": 1, "cache_read_input_tokens": ctx - 1, "output_tokens": 5,
           "cache_creation_input_tokens": 0}
    return json.dumps({"type": "assistant", "timestamp": at.isoformat(),
                       "message": {"id": "m1", "model": "claude-x", "usage": use}}) + "\n"


def _human(at: datetime) -> str:
    return json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": at.isoformat(),
                       "message": {"role": "user", "content": "掌舵者新提示"}}) + "\n"


class _Box(unittest.TestCase):
    """已封存、無背景任務的標準現場；每個測試只改動一個條件。"""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="sc-shv-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        (self.tmp / "handoff").mkdir()
        self.env = {"AUTOSDD_TRACE_DIR": str(self.tmp / "tr"),
                    "AUTOSDD_HANDOFF_DIR": str(self.tmp / "handoff"), **calm_quota_env(self.tmp)}
        fence = mock.patch.dict(os.environ, self.env)
        fence.start()
        self.addCleanup(fence.stop)
        for key in ("AUTOSDD_UNATTENDED", "AUTOSDD_SESSION_SWITCH_MODE",
                    "AUTOSDD_SWITCH_BOUNDARY_MODE"):
            os.environ.pop(key, None)
        sealhandover._MEMO.clear()
        self.transcript = self.tmp / f"{SID}.jsonl"
        self.transcript.write_text(_turn(20_000, datetime.now(UTC)), encoding="utf-8")
        self.pkg = self.tmp / "handoff" / f"{SID}_20261206T000000Z.md"
        self.pkg.write_text(
            f"# 交接包 <!-- sessionctl-handoff sid={SID} at=x -->\n\n"
            f"## 機械層\n\n資料\n\n{handoff.MAIN_MARK}\n\n{MAIN}\n", encoding="utf-8")
        self.stamp = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        seal.sealed_path(self.pkg).write_text(self.stamp + "\n", encoding="utf-8")
        self.launched: list = []

    def payload(self, **extra) -> dict:
        return {"hook_event_name": "Stop", "session_id": SID, "background_tasks": [],
                "transcript_path": str(self.transcript), **extra}

    def plan_fn(self, **over):
        def fn(payload, sid, env, now, trace=False):
            inputs = switchplan.Inputs(**{"ctx": 20_000, "env": self.env, **over})
            return inputs, switchplan.decide(inputs)
        return fn

    def seams(self, *, plat="win32", left=(), **plan):
        return {"plan_fn": self.plan_fn(**plan), "preflight": lambda p: list(left),
                "platform_name": plat}

    def assess(self, payload=None, **kw) -> sealhandover.Assessment:
        seams = self.seams(**{k: v for k, v in kw.items() if k in ("plat", "left")})
        return sealhandover.assess(payload or self.payload(), self.env, **seams)

    def execute(self, payload=None, **kw) -> sealhandover.Assessment:
        seams = self.seams(**{k: v for k, v in kw.items() if k in ("plat", "left")})
        return sealhandover.execute(
            payload or self.payload(), self.env, launcher=lambda p: self.launched.append(p) or 4242,
            **seams)

    def rows(self, event: str | None = None) -> list[dict]:
        path = self.tmp / "tr" / "autosdd_session_switch.jsonl"
        if not path.is_file():
            return []
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]
        return [r for r in rows if event is None or r.get("event") == event]

    def exec_rows(self, outcome: str) -> list[dict]:
        return [r for r in self.rows(switchexec.EV_EXEC)
                if r.get("point") == "stop_fallback" and r.get("outcome") == outcome]

    def append(self, text: str) -> None:
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(text)


class SpawnScopeTest(_Box):
    def test_any_origin_of_a_sealed_session_is_spawned(self) -> None:
        """REQ-AS-16：stop／seal（無標記）／dispatch 三種起點一律 spawn（75c537aa 即 stop）。"""
        for origin in ("stop", None, "dispatch"):
            with self.subTest(origin=origin):
                switchexec.due_path(SID).unlink(missing_ok=True)
                if origin:
                    switchexec.write_due(SID, origin)
                got = self.assess()
                self.assertEqual((got.kind, got.pkg), ("spawn", self.pkg))
                self.assertEqual(got.origin, origin or "seal")

    @mock.patch("sys.platform", "win32")  # 承諾依平台分流：釘 Windows
    def test_the_push_text_promise_matches_the_fallback_scope(self) -> None:
        """承諾（推回文字說會代為開窗）⇔ 存在會 spawn 的狀態；兩者不一致正是 75c537aa 的成因。"""
        text = switchexec._push_text(mock.Mock(premium=1.0, ctx=1), self.env, SID, self.pkg, False)
        self.assertTrue(all(w in text for w in ("代為開新視窗", "park --done")), text)
        switchexec.write_due(SID, "stop")
        self.assertEqual(self.assess().kind, "spawn")

    def test_execute_writes_the_intent_before_the_launcher_and_clears_the_marker(self) -> None:
        switchexec.write_due(SID, "stop")
        seen: dict = {}

        def launcher(pkg):
            seen["intent_first"] = bool(self.rows(quotawall_schema.EV_SPAWNING))
            return 4242
        got = sealhandover.execute(self.payload(), self.env, launcher=launcher, **self.seams())
        self.assertEqual((got.kind, got.why), ("spawn", "launched"))
        self.assertTrue(seen["intent_first"], "意圖必須先於 spawn 呼叫（防轉送重複開窗）")
        spawned = self.exec_rows("spawned")
        self.assertEqual((len(spawned), spawned[0]["origin"]), (1, "stop"))
        self.assertIsNone(switchexec.read_due(SID), "到期標記已完成任務、不得殘留")
        again = self.execute()  # 同一包第二次 Stop：意圖仍在 TTL 內 ⇒ 已交棒
        self.assertEqual((again.kind, again.why), ("skip", "handed_over"))
        self.assertEqual(self.launched, [])

    def test_a_failed_launch_marks_the_intent_failed_and_says_so(self) -> None:
        got = sealhandover.execute(self.payload(), self.env, launcher=lambda p: None,
                                   **self.seams())
        self.assertEqual((got.kind, got.why), ("skip", "launch_failed"))
        self.assertEqual(len(self.exec_rows("launch_failed")), 1)
        self.assertFalse(seal._spawned(self.pkg), "失敗列要讓意圖立即失效，不等 90 秒 TTL")

    def test_a_failed_worker_frees_the_package_and_attempts_are_capped(self) -> None:
        """E2E-AS-29 鏈：spawn → worker 失敗 → 可再試；第 3 次起 exhausted ⇒ 推回指路（P3-1）。"""
        for attempt in (1, 2):
            self.assertEqual(self.execute().kind, "spawn", f"第 {attempt} 次")
            self.assertTrue(seal._spawned(self.pkg))
            switchexec.on_worker_result(self.pkg, 1, "stop_fallback")
            self.assertFalse(seal._spawned(self.pkg), "worker 失敗後意圖須立即失效")
        third = self.execute()
        self.assertEqual((third.kind, third.why), ("push", "attempts_exhausted"))
        self.assertIn("handoff --spawn", sealhandover._text(third))
        self.assertEqual(len(self.launched), 2)

    def test_one_stop_pays_for_the_assessment_once(self) -> None:
        """hook 內 `stop_fallback` 與 `converge` 各問一次，但 git status／額度讀取只付一次。"""
        calls: list = []
        payload = self.payload(stop_hook_active=False)
        seams = {**self.seams(), "preflight": lambda p: calls.append(p) or []}
        sealhandover.execute(payload, self.env, launcher=lambda p: 4242, **seams)
        self.assertEqual(sealhandover.stop_push(payload, self.env), "")
        self.assertTrue(sealhandover.will_launch(payload, self.env), "沿用 execute 的判決")
        self.assertEqual(len(calls), 1, "preflight（git status）一次 Stop 只能付一次")


class MemoAndHumanTest(_Box):
    def test_the_memo_survives_the_real_converge_call_shape(self) -> None:
        """QA P3-1：converge 以 `now=None` 呼叫；None 縫不是真縫，必須沿用 execute 的判決（舊碼
        `not seams` 對 `{"now": None}` 永遠 miss，一次 Stop 付兩次 git status）。"""
        payload = self.payload()
        sealhandover.execute(payload, self.env, launcher=lambda p: 4242, **self.seams())
        with mock.patch.object(sealhandover, "assess", side_effect=AssertionError("重判")):
            self.assertEqual(sealhandover.stop_push(payload, self.env, now=None), "")
            self.assertTrue(sealhandover.will_launch(payload, self.env, now=None))

    def test_one_bad_prompt_timestamp_only_skips_that_prompt(self) -> None:
        """QA P3-2：單筆壞時戳不得吞掉後面真的有人說話的證據（舊碼整段回 False ⇒ 偏向開窗）。"""
        later = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
        for prompts, want in (([{"at": "壞"}, {"at": later}], True), ([{"at": "壞"}], False),
                              ([{}, {"at": later}], True)):
            with self.subTest(prompts), mock.patch("transcript_activity.all_human_prompts",
                                                   return_value=prompts):
                self.assertEqual(sealhandover._human_after(self.stamp, self.transcript), want)


class SkipBranchTest(_Box):
    """REQ-AS-16：每個合法不開窗的分支都有原因代號與痕跡（舊碼在 :259 靜默 PASS）。"""

    def test_every_skip_branch_names_its_reason_and_leaves_a_trace(self) -> None:
        future = (NOW + timedelta(days=3650)).isoformat()
        done = {"status": "armed", "route": park.ROUTE_DONE, "valid_until": future}
        shell = [{"type": "shell", "status": "running", "command": "ci_wait"}]
        cases = (
            ("bg_tasks", {"payload": self.payload(background_tasks=shell)}),
            ("no_tasks_field", {"payload": {k: v for k, v in self.payload().items()
                                            if k != "background_tasks"}}),
            ("park_done", {"patch": (park, "read_marker", done)}),
            ("k1_pending", {"patch": (switchfacts, "k1_of", True)}),
            ("hold", {"patch": (switchfacts, "hold_of", True)}),
            ("quota:wait_reset", {"quota": switchplan.Quota(action="WAIT_RESET")}),
            ("quota:park", {"quota": switchplan.Quota(action="PARK", win=future)}),
        )
        for why, case in cases:
            with self.subTest(why):
                before = len(self.exec_rows("skip"))
                with contextlib.ExitStack() as stack:
                    if "patch" in case:
                        owner, attr, value = case["patch"]
                        stack.enter_context(mock.patch.object(owner, attr, return_value=value))
                    seams = self.seams(**({"quota": case["quota"]} if "quota" in case else {}))
                    got = sealhandover.execute(case.get("payload") or self.payload(), self.env,
                                               launcher=lambda p: self.launched.append(p), **seams)
                self.assertEqual((got.kind, got.why), ("skip", why))
                self.assertEqual(len(self.exec_rows("skip")), before + 1)
                self.assertEqual(self.exec_rows("skip")[-1]["why"], why)
        self.assertEqual(self.launched, [])

    def test_after_the_background_task_ends_the_next_stop_spawns(self) -> None:
        """E2E-AS-23 鏈：有 running 背景任務 ⇒ 不開窗（冷叫醒閘叫 TaskStop）；TaskStop 後的
        active Stop（`background_tasks` 空）⇒ 備援接手。"""
        shell = [{"type": "shell", "status": "running", "command": "ci_wait"}]
        self.assertEqual(self.execute(self.payload(background_tasks=shell)).why, "bg_tasks")
        got = self.execute(self.payload(stop_hook_active=True))
        self.assertEqual((got.kind, got.why), ("spawn", "launched"))

    def test_handed_over_package_is_skipped(self) -> None:
        switchexec.write_due(SID, "stop")
        seal.switch.trace("session_switch_spawned", handoff=str(self.pkg), sid=SID, ok=True, pid=1)
        got = self.execute()
        self.assertEqual((got.kind, got.why), ("skip", "handed_over"))

    def test_work_after_the_seal_invalidates_it(self) -> None:
        """封存後主控又做了非唯讀工作＝封存失效＝本窗續做，不開窗。"""
        later = datetime.now(UTC) + timedelta(seconds=5)
        self.append(json.dumps({"type": "assistant", "timestamp": later.isoformat(), "message": {
            "content": [{"type": "tool_use", "name": "Edit", "input": {}}]}}) + "\n")
        got = self.execute()
        self.assertEqual((got.kind, got.why), ("skip", "not_sealed:invalidated"))

    def test_a_human_prompt_after_the_seal_means_the_human_is_at_the_window(self) -> None:
        self.append(_human(datetime.now(UTC) + timedelta(seconds=5)))
        got = self.execute()
        self.assertEqual((got.kind, got.why), ("skip", "human_after_seal"))
        self.assertEqual(self.launched, [])

    def test_a_prompt_before_the_seal_does_not_block(self) -> None:
        self.append(_human(datetime.now(UTC) - timedelta(minutes=30)))
        self.assertEqual(self.assess().kind, "spawn")

    def test_out_of_scope_sessions_leave_no_trace(self) -> None:
        """kind=none 不是「跳過」而是範圍外：沒有 `.sealed`、無人窗口（模式與 C 模式不是範圍）。"""
        seal.sealed_path(self.pkg).unlink()
        self.assertEqual(self.execute().kind, "none")
        seal.sealed_path(self.pkg).write_text(self.stamp + "\n", encoding="utf-8")
        for key, value in (("AUTOSDD_UNATTENDED", "1"),):
            with self.subTest(key), mock.patch.dict(os.environ, {key: value}):
                env = {**self.env, key: value}
                got = sealhandover.execute(self.payload(), env, **self.seams())
                self.assertEqual(got.kind, "none")
        self.assertEqual(self.rows(switchexec.EV_EXEC), [])


class StuckTest(_Box):
    """想開卻開不了：第一次 Stop 推回並指路，active 的 Stop 跳過並留痕。"""

    def test_non_windows_pushes_once_and_never_promises_a_window(self) -> None:
        first = self.execute(plat="linux")
        self.assertEqual((first.kind, first.why), ("push", "platform"))
        text = sealhandover.stop_push(self.payload(), self.env, **self.seams(plat="linux"))
        for needle in ("handoff --spawn", "park --done", "只推回這一次"):
            self.assertIn(needle, text)
        self.assertNotIn("已代為開新視窗", text)
        again = self.execute(self.payload(stop_hook_active=True), plat="linux")
        self.assertEqual((again.kind, again.why), ("skip", "platform"))
        self.assertEqual(self.launched, [])

    def test_session_switch_mode_notify_or_off_pushes_once_and_never_opens_a_window(self) -> None:
        """QA P2-1：總開關 notify／off＝hook 不開窗，但**不得無聲**（off 也推回一次、指路手動）。"""
        for mode in ("notify", "off"):
            with self.subTest(mode):
                sealhandover._MEMO.clear()
                env = {**self.env, "AUTOSDD_SESSION_SWITCH_MODE": mode}
                got = sealhandover.execute(self.payload(), env, **self.seams(),
                                           launcher=lambda p: self.launched.append(p))
                self.assertEqual((got.kind, got.why), ("push", f"mode_{mode}"))
                text = sealhandover.stop_push(self.payload(), env, **self.seams())
                for needle in (mode, "handoff --spawn", "park --done"):
                    self.assertIn(needle, text)
                self.assertNotIn("已代為開新視窗", text)
                r = sealhandover.execute(self.payload(stop_hook_active=True), env, **self.seams())
                self.assertEqual((r.kind, r.why), ("skip", f"mode_{mode}"))
        self.assertEqual(self.launched, [])

    def test_boundary_mode_is_decoupled_from_the_handover(self) -> None:
        """QA P2-1：`AUTOSDD_SWITCH_BOUNDARY_MODE` 只管 C 列觸發；任何值下有效封存都被接手。"""
        for mode in ("notify", "off", "auto"):
            with self.subTest(mode):
                env = {**self.env, "AUTOSDD_SWITCH_BOUNDARY_MODE": mode}
                self.assertEqual(sealhandover.assess(self.payload(), env, **self.seams()).kind,
                                 "spawn")

    def test_every_after_seal_promise_follows_the_same_predicate(self) -> None:
        """QA P2-1：HARD 封存閘／C 推回／C 擋派工／預封存四處文案，只在 hook 真的會開窗時才說
        「代為開新視窗」；notify／非 Windows 改指路手動 --spawn。"""
        premium = mock.Mock(premium=1.0, ctx=1, sealed="none")
        off = {**self.env, "AUTOSDD_SESSION_SWITCH_MODE": "notify"}
        for env, plat, promised in ((self.env, "win32", True), (off, "win32", False),
                                    (self.env, "linux", False)):
            with self.subTest(env=env.get("AUTOSDD_SESSION_SWITCH_MODE"), plat=plat), \
                    mock.patch.object(sealhandover.sys, "platform", plat), \
                    mock.patch.object(switchexec.switch.sys, "platform", plat):
                texts = [switchexec._push_text(premium, env, SID, self.pkg, False),
                         seal._seal_text(500_000, 400_000, "未封存", None, env),
                         switchexec._after_seal(env, self.pkg)]
                for text in texts:
                    self.assertEqual("代為開新視窗" in text, promised, text)
                    if not promised:
                        self.assertIn("--spawn", text)

    def test_a_dirty_tree_is_pushed_once_then_alerted_and_skipped(self) -> None:
        with mock.patch.object(switchexec, "_alert") as alert:
            first = self.execute(left=["工作樹髒"])
            text = sealhandover.stop_push(self.payload(), self.env, **self.seams(left=["工作樹髒"]))
            self.assertEqual((first.kind, first.why), ("push", "preflight"))
            self.assertIn("工作樹髒", text)
            self.assertIn("wip-preserved", text)
            again = self.execute(self.payload(stop_hook_active=True), left=["工作樹髒"])
            self.assertEqual((again.kind, again.why), ("skip", "preflight"))
            self.assertEqual(alert.call_count, 2, "兩種情形都要桌面告警")
        self.assertEqual(self.launched, [])
        ok = self.execute(left=[])  # 補好 wip tag 後同一現場即 spawn
        self.assertEqual(ok.kind, "spawn")


class ConvergeAndMidworkTest(_Box):
    def test_a_stuck_seal_is_pushed_by_the_converge_gate_without_a_keepwarm_ask(self) -> None:
        with mock.patch.object(sealhandover, "stop_push", return_value="HAND"), \
                mock.patch.object(converge.keepwarm, "stop_verdict", return_value="KEEP") as keep, \
                mock.patch.object(converge.switchexec, "stop_push") as bound, \
                mock.patch("lib.sessionctl.quotawall_wall.default_read", return_value=None):
            why = converge.stop_verdict(self.payload(), self.env)
        self.assertIn("HAND", why)
        self.assertNotIn("KEEP", why)
        keep.assert_not_called()
        bound.assert_not_called()

    def test_sealed_alone_is_no_longer_a_legal_handoff_exit_for_midwork(self) -> None:
        """封存本身不產生叫醒源；只有 spawn／park／park --done 才是（DEF-200-703）。"""
        for text in ("交接包已封存，接下來我派下一棒。",
                     "已執行 handoff --finalize，現查後再派下一棒"):
            with self.subTest(text):
                self.assertIsNone(midwork.HANDOFF_EXIT_RE.search(text))
                self.assertTrue(midwork.midwork_hits(text, lambda *a: False))
        for text in ("已 spawn", "python tools/sessionctl.py park --done", "已交棒"):
            with self.subTest(text):
                self.assertTrue(midwork.HANDOFF_EXIT_RE.search(text))

    def test_will_launch_is_the_same_predicate_as_execute(self) -> None:
        self.assertTrue(sealhandover.will_launch(self.payload(), self.env, **self.seams()))
        self.assertFalse(sealhandover.will_launch(self.payload(), self.env,
                                                  **self.seams(plat="linux")))


class Replay75c537aaTest(_Box):
    """E2E-AS-22：sid 75c537aa 真逐字稿（去內容、截到 10:03:59Z）＋真封存戳＋`origin=stop` 標記。"""

    def setUp(self) -> None:
        super().setUp()
        self.transcript = self.tmp / f"{SID}.jsonl"
        self.transcript.write_bytes((FIXTURE / "transcript.jsonl").read_bytes())
        stamp = "2026-12-06T18:03:27.652394+08:00\n"
        seal.sealed_path(self.pkg).write_text(stamp, encoding="utf-8")
        switchexec.write_due(SID, "stop")
        switchexec.due_path(SID).write_text(json.dumps({"origin": "stop"}), encoding="utf-8")

    def test_the_real_transcript_is_effectively_sealed_and_gets_a_worker(self) -> None:
        self.assertEqual(seal.effective(self.pkg, self.transcript), "effective")
        got = self.execute()
        self.assertEqual((got.kind, got.origin, got.why), ("spawn", "stop", "launched"))
        self.assertEqual(self.launched, [self.pkg])
        self.assertEqual(self.exec_rows("spawned")[0]["origin"], "stop")
        self.assertEqual(len(self.rows(quotawall_schema.EV_SPAWNING)), 1)

    def test_the_real_hook_process_under_notify_pushes_once_and_never_spawns(self) -> None:
        """真 hook 行程（hook 版本無關的事實）：notify 下不開窗——既不會誤開真視窗，也驗到
        「已封存」現場在真 hook 內被判到、推回一次、第二次放行且留 skip 痕跡。"""
        home = {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")}
        env = {**os.environ, **self.env, **home, "AUTOSDD_SESSION_SWITCH_MODE": "notify"}
        env.pop("AUTOSDD_UNATTENDED", None)

        def run(**extra) -> subprocess.CompletedProcess:
            stop = {**self.payload(), **extra}
            return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(stop),
                                  capture_output=True, text=True, encoding="utf-8", env=env,
                                  timeout=120, check=False)
        first = run()
        self.assertEqual(first.returncode, 0, first.stderr)
        out = json.loads(first.stdout)
        self.assertEqual(out["decision"], "block")
        self.assertIn("handoff --spawn", out["reason"])
        second = run(stop_hook_active=True)
        self.assertEqual((second.returncode, second.stdout.strip()), (0, ""), second.stderr)
        self.assertIn("mode_notify", [r.get("why") for r in self.exec_rows("skip")])
        self.assertEqual(self.exec_rows("spawned"), [])


if __name__ == "__main__":
    unittest.main()
