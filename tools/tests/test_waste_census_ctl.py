"""`wastecensus/sections_ctl.py`／`ctl_load.py` 與 `--replay-plan`（Control_Handover W5；TCS-Control
AT-CTL-70～74、88）。

WHY：換手與掌控機制上線後，只能靠可重跑的數字回答「有沒有變好」：M-W1 修正版（讀真實憑證，舊口徑只當
上界）、M-C1（A4 回歸率）、M-C2～M-C5、M-C6（無人窗口子代理被終止）與決策重放表。本檔證明每個指標的
邊界（為什麼這樣算）、判準函式就是實作函式（`switchplan.decide`／`park.recovered` 的判準，不另寫第二
份）、母體快照重放決定性、入口零 token 且不污染工作樹。
縫：造出來的小型母體與逐字稿（tmp），不讀真實 `~/.claude`、`~/.autosdd`；時間一律 epoch 秒。
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.sessionctl import control, costmodel, switch  # noqa: E402
from lib.wastecensus import ctl_load, keep_load  # noqa: E402
from lib.wastecensus import sections_ctl as sc  # noqa: E402
from lib.wastecensus import supervision as sv  # noqa: E402

_T0 = 1_800_000_000.0
_MIN = 60.0
_PROBE = _REPO / "tools" / "probe" / "waste_census.py"
HARD = switch.threshold(switch.HARD_CTX_KEY, {})[0]
R2 = switch.threshold(switch.R2_KEY, {})[0]
# F 列是主控在線的路（followup=0，ADR-XPLAT-004 §2.27）⇒ BIG 要跨過那一個臨界
BIG = int(costmodel.fresh_ctx_threshold(followup=0) * 1.5)
SMALL = int(costmodel.fresh_ctx_threshold() * 0.5)


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().isoformat()


def _turn(at_min: float, ctx: int, tools=()) -> dict:
    return {"ts_first": _T0 + at_min * _MIN, "ts_last": _T0 + at_min * _MIN + 5, "inp": 1,
            "cc": 0, "cr": ctx - 1, "out": 5, "cc5": 0, "cc1": 0, "cause": "human",
            "tools": list(tools)}


def _main(sid: str, turns: list, compactions=()) -> dict:
    return {"sid": sid, "handoff_start": False, "turns": turns, "compactions": list(compactions),
            "kw_calls": [], "walls": []}


def _pop(mains=(), subs=(), **ctl) -> dict:
    schema = keep_load._SNAPSHOT_SCHEMA  # noqa: SLF001
    return {"schema": schema, "since_days": 14, "main": list(mains),
            "sub": list(subs), "ctl": {"packs": [], "parks": [], "burn": [], **ctl}}


# ───────────────────────────────────────────────────────── M-W1（AT-CTL-70）
def _rec(t_min: float, typ: str, **kw) -> dict:
    return {"t": _T0 + t_min * _MIN, "type": typ, "sub": None, "ok": None, "meta": False, **kw}


def _stop(t_min: float, text: str) -> dict:
    return _rec(t_min, "attachment", hook_event="Stop", content=text)


def _assistant(t_min: float) -> dict:
    return _rec(t_min, "assistant", model="x", use=None, tools=[])


class MW1Test(unittest.TestCase):
    UNSUP = "本回合結束時仍有 2 支背景代理在跑"
    SUP = "本回合結束時仍有 2 支背景代理由監督程序看管中（下次叫醒最晚 15:30）"

    def sessions(self, text: str) -> list[dict]:
        return [{"sid": "s1", "interactive": True,
                 "recs": [_assistant(0), _stop(1, text), _assistant(51)]}]

    def test_no_credential_counts_and_the_old_basis_is_labelled_an_upper_bound(self) -> None:
        got = sc.m_w1_dual(self.sessions(self.UNSUP))
        self.assertEqual(got["corrected"]["n"], 1)
        self.assertEqual(got["corrected"]["gt_30min"], 1)
        self.assertEqual(got["upper_bound"]["n"], 1)
        self.assertIn("上界", got["upper_bound"]["label"])

    def test_voice_with_a_valid_credential_is_not_counted(self) -> None:
        got = sc.m_w1_dual(self.sessions(self.SUP))
        self.assertEqual(got["corrected"]["n"], 0)  # 憑證有效
        self.assertEqual(got["upper_bound"]["n"], 1)  # 舊口徑恆無憑證 ⇒ 仍計（上界）
        self.assertEqual(got["credential_spans"], {"payload": 1})

    def test_a_live_heartbeat_span_covers_the_event(self) -> None:
        span = [(_T0, _T0 + 120 * _MIN, "heartbeat")]
        got = sc.m_w1_dual(self.sessions(self.UNSUP), {"s1": span})
        self.assertEqual(got["corrected"]["n"], 0)
        self.assertEqual(got["credential_spans"], {"heartbeat": 1})
        miss = sc.m_w1_dual(self.sessions(self.UNSUP), {"s1": [(_T0 + 90 * _MIN, _T0 + 99 * _MIN,
                                                                 "heartbeat")]})
        self.assertEqual(miss["corrected"]["n"], 1)  # 區間不含事件 ⇒ 不算憑證

    def test_the_two_bases_are_never_subtracted(self) -> None:
        got = sc.m_w1_dual(self.sessions(self.SUP))
        self.assertNotIn("delta", got)
        self.assertNotEqual(got["corrected"]["n"], got["upper_bound"]["n"])


# ───────────────────────────── WP-SW REQ-CTL-57（AT-CTL-133～135）：哨兵重放第四列「真 tick
# 同輸入」
class ReplayRow4Test(unittest.TestCase):
    """WHY：重放工具只傳原始 halt 標記、grace、driver，不傳 `park=`／`stale=`、不做帳號比對；真
    tick 傳
    `halt=sentinel_halt(…)`＋`park=`＋`stale=`。主控因此被誤導一次（重放得 arm_reset，真實是
    patrol＋崩潰）。"""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util  # noqa: PLC0415

        path = Path(__file__).resolve().parents[1] / "probe" / "sentinel_decide_replay.py"
        spec = importlib.util.spec_from_file_location("sentinel_decide_replay_under_test", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.src = path.read_text(encoding="utf-8")

    def rows(self):
        def r(event, at, **kw):
            return {"event": event, "at": at, "sid": "406454ea-91fc-4481-9c11-b28ed7d9e95f", **kw}

        return [r("park_armed", "2026-11-28T08:00:00+08:00", route="H",
            fire_at="2026-11-28T11:00:00+08:00"),
                r("account_switch", "2026-11-28T10:21:52+08:00", old="eaf5241f6fe2",
                    new="34cd3507237f"),
                r("park_acked_cancel", "2026-11-28T10:13:43+08:00", acker="4290bf58")]

    def test_at_ctl_133_park_as_of_folds_arm_then_cancel(self) -> None:
        rows = self.rows()
        before = datetime.fromisoformat("2026-11-28T09:52:00+08:00")
        after = datetime.fromisoformat("2026-11-28T10:22:00+08:00")
        self.assertEqual(self.mod._asof_park(rows, before)["status"], "armed")  # noqa: SLF001
        self.assertEqual(self.mod._asof_park(rows, after)["status"], "cancelled")  # noqa: SLF001
        early = datetime.fromisoformat("2026-11-28T07:00:00+08:00")
        self.assertIsNone(self.mod._asof_park(rows, early))  # noqa: SLF001
        self.assertIn("valid_until", self.mod._asof_park(rows, before))  # noqa: SLF001

    def test_at_ctl_133_halt_is_account_aware_as_of(self) -> None:
        marker = {"band": "halt", "account": "eaf5241f6fe2"}
        before = datetime.fromisoformat("2026-11-28T09:52:00+08:00")
        after = datetime.fromisoformat("2026-11-28T10:22:00+08:00")
        self.assertEqual(self.mod._asof_halt(marker, self.rows(), before), marker)  # noqa: SLF001
        self.assertIsNone(
            self.mod._asof_halt(marker, self.rows(), after),  # noqa: SLF001
            "作廢事件之後標記不再是輸入")

    def test_at_ctl_134_read_only_never_calls_reconcile_and_title_is_fixed(self) -> None:
        code = self.src.split('"""')[2]
        self.assertNotIn("reconcile(", code.replace("不呼叫 `acctswitch.reconcile`", ""))
        self.assertNotIn("write_text",
            self.src[self.src.index("def _trace_rows"):self.src.index("def main")])
        self.assertIn("不重現排程器 stdio 環境", self.src)
        self.assertIn("第四列「真 tick 同輸入」", self.src)

    def test_at_ctl_134_ast_no_reconcile_call_and_row4_passes_park_and_stale(self) -> None:
        """MU-CTL-64／65：以 AST 判（不看文字）——模組內沒有任何名為 reconcile 的呼叫（有寫入的
        acctswitch
        流程）；第四列的 `sentinel_decide` 呼叫同時帶 `halt=`／`park=`／`stale=`
        三個關鍵字（回到舊輸入＝重放
        再次誤導主控）。"""
        tree = ast.parse(self.src)
        called = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", ""))
                  for n in ast.walk(tree) if isinstance(n, ast.Call)}
        self.assertNotIn("reconcile", called)
        row4 = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name
            == "_row4")
        decide = [n for n in ast.walk(row4) if isinstance(n, ast.Call)
                  and "sentinel_decide" in ast.unparse(n.func)]
        self.assertTrue(decide, "第四列沒有呼叫 sentinel_decide")
        for call in decide:
            self.assertTrue({"halt", "park", "stale"} <= {k.arg for k in call.keywords},
                ast.unparse(call))

    def test_at_ctl_135_three_original_rows_are_still_present(self) -> None:
        for label in ("舊判準 sentinel_decide", "新判準 sentinel_decide", "D3 單獨"):
            self.assertIn(label, self.src)
        self.assertEqual(self.src.count("_row4("), 2, "定義一次、呼叫一次")


# ───────────────────────────── WP-SW REQ-CTL-56（AT-CTL-129～132）：M-W1 只計子代理口徑
class MW1AgentShellSplitTest(unittest.TestCase):
    """WHY：w1_detail 第 14～43 行，29 筆 >30 分中 17 筆是「（1 個背景 shell）」；`STOP_VOICE`
    同時命中代理與
    shell，把 shell 也算成無看管子代理。既有鍵逐字不變，另列 agent／shell 子集（agent.n +
    shell.n == n）。"""

    def evs(self, *voices, pending=False):
        recs = [_assistant(0)]
        for n, text in enumerate(voices):
            recs.append(_stop(1 + 100 * n, text))
            recs.append(_assistant(51 + 100 * n))
        if pending:
            recs += [_rec(300, "system", sub="turn_duration", pending=2), _assistant(360)]
        return sv.stop_events(recs)

    def test_at_ctl_129_classification_table(self) -> None:
        cases = [("本回合結束時仍有 2 支背景代理在跑", "agent"),
                 ("本回合結束時仍有 背景任務在跑：（1 個背景 shell）", "shell"),
                 ("本回合結束時仍有 1 支背景代理在跑：x；另有 1 個背景 shell", "agent")]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(self.evs(text)[0]["kind"], want)
        self.assertEqual(self.evs(pending=True)[0]["kind"], "agent",
            "turn_duration.pending>0 無出聲 ⇒ agent")
        self.assertEqual(self.evs(), [], "pending==0 無出聲 ⇒ 無事件")

    def sessions(self):
        return [{"sid": "s1", "interactive": True, "recs": [
            _assistant(0), _stop(1, "本回合結束時仍有 2 支背景代理在跑"), _assistant(51),
            _stop(100, "本回合結束時仍有 背景任務在跑：（1 個背景 shell）"), _assistant(190)]}]

    def test_at_ctl_130_old_keys_unchanged_and_subsets_sum_to_n(self) -> None:
        got = sv.m_w1(self.sessions())
        for key in ("n", "n_hook_voiced", "total_hours", "gap_min", "gt_60min", "never_returned"):
            self.assertIn(key, got)
        self.assertEqual((got["n"], got["n_hook_voiced"], got["gt_60min"]), (2, 2, 1))
        self.assertEqual(got["agent"]["n"] + got["shell"]["n"], got["n"])
        self.assertEqual((got["agent"]["n"], got["shell"]["n"]), (1, 1))
        for key in ("n", "total_hours", "gt_30min", "gt_60min", "max_min", "never_returned"):
            self.assertIn(key, got["agent"])
        self.assertEqual((got["agent"]["gt_30min"], got["shell"]["gt_30min"]), (1, 1))

    def test_at_ctl_131_credential_applies_to_both_subsets_gt30_counts_gap_1800(self) -> None:
        got = sv.m_w1(self.sessions(), credential=lambda _e: True)
        self.assertEqual((got["n"], got["agent"]["n"], got["shell"]["n"]), (0, 0, 0))
        short = [{"sid": "s", "interactive": True,
                  "recs": [_assistant(0), _stop(1, "本回合結束時仍有 2 支背景代理在跑"),
                      _assistant(31)]}]
        self.assertEqual(sv.m_w1(short)["agent"]["gt_30min"], 0, "gap=30 分整不算 >1800 秒")

    def test_at_ctl_132_sections_reads_the_agent_subset_for_th2(self) -> None:
        """WHY：§2.21 D3 起 TH-2 改讀 M-W1a（子代理、剔除額度牆／中斷）；舊 agent 仍含被剔除者。"""
        dual = sc.m_w1_dual(self.sessions())
        self.assertEqual(dual["th2_basis"], "w1a.gt_30min")
        self.assertEqual(dual["th2_gt_30min"], dual["corrected"]["w1a"]["gt_30min"])


# ───────────────────────────────────────────────────────── M-C1（AT-CTL-71）
class MC1Test(unittest.TestCase):
    def rows(self, event: str, n: int, at0: float = 0.0) -> list[dict]:
        return [{"event": event, "sid": "s1", "_at": _T0 + at0 + i} for i in range(n)]

    def test_old_trace_counts_every_block_after_seal_work_and_the_new_one_counts_zero(self) -> None:
        judge = lambda _row: control.SEAL_INVALIDATED  # noqa: E731 — 夾具：每筆推回當下封存已失效
        old = sc.m_c1(self.rows("finalized_wake_block", 12), judge)
        self.assertEqual((old["blocks"], old["after_seal_work"], old["exempt"]), (12, 12, 0))
        self.assertIsNone(old["regression"])  # 機制還沒留痕＝尚無資料，不是好消息
        self.assertEqual(old["note"], sv.NO_DATA)
        new = sc.m_c1(self.rows(control.EV_COLD_WAKE_EXEMPT, 12, at0=100), lambda _r: "unknown")
        self.assertEqual((new["blocks"], new["after_seal_work"], new["exempt"]), (0, 0, 12))
        self.assertEqual(new["regression"], 0)  # W1 後同情境：放行（分母 12）、推回 0

    def test_a_block_after_the_first_exempt_event_is_a_regression(self) -> None:
        trace = (self.rows(control.EV_COLD_WAKE_EXEMPT, 1, at0=50)
                 + self.rows("finalized_wake_block", 1, at0=60))
        got = sc.m_c1(trace, lambda _r: control.SEAL_INVALIDATED)
        self.assertEqual(got["regression"], 1)

    def test_only_a_sealed_and_still_effective_block_is_not_the_a4_bug(self) -> None:
        got = sc.m_c1(self.rows("finalized_wake_block", 3), lambda _r: control.SEAL_EFFECTIVE)
        self.assertEqual(got["after_seal_work"], 0)


# ───────────────────────────────────────────────────────── M-C2～M-C6（AT-CTL-74、88）
class MC2to6Test(unittest.TestCase):
    def test_m_c2_counts_pasted_summaries_and_rereads_of_old_data(self) -> None:
        def human(t, text):
            return _rec(t, "user", ok="human", tool_result=False, text=text)
        fresh = {"sid": "n1", "interactive": True, "recs": [
            human(0, "按交接包繼續：x"),
            dict(_assistant(1), reads=["/u/.autosdd/handoff/a.prompts.md", "git status"]),
            dict(_assistant(2), reads=["/u/.claude/projects/p/old.jsonl"]),
            dict(_assistant(90), reads=["a.prompts.md"])]}  # 第一小時之後不算
        pasted = {"sid": "n2", "interactive": True,
                  "recs": [human(0, "以下是上輪資訊 " + "x" * 10)]}
        got = sc.m_c2([fresh, pasted], ctl_load.OLD_DATA)
        self.assertEqual((got["pasted"], got["n_interactive"], got["machine_start"]), (1, 2, 1))
        self.assertEqual(got["reread_median"], 2)
        self.assertEqual(got["reread_nonzero"], 1)
        self.assertEqual(got["paste_pct"], 50.0)

    def test_m_c2_prime_excludes_own_pack_and_its_sidecars_but_not_older_packs(self) -> None:
        """WHY：接手 SOP 本來就要讀本包、本包 sidecar、dispatch sidecar，把它們算成「回頭讀舊資料」
        會讓目標（中位 ≤1）永遠達不到；前一棒更早的包才是真的回頭讀。"""
        stem = "65389f03-0000-4000-8000-000000000000_20261121T095211Z"
        h = "/u/.autosdd/handoff/"
        first = _rec(0, "user", ok="human", tool_result=False, text=f"按交接包繼續：{h}{stem}.md")
        fresh = {"sid": "n1", "interactive": True, "recs": [
            first,
            dict(_assistant(1), reads=[f"{h}{stem}.md", f"{h}{stem}.prompts.md"]),
            dict(_assistant(2), reads=[f"{h}{stem}.dispatch-a1.md"]),
            dict(_assistant(3), reads=[f"{h}aaaaaaaa-0000-4000-8000-000000000000_20261101T0Z.md"])]}
        got = sc.m_c2([fresh], ctl_load.OLD_DATA)
        self.assertEqual(sc.own_pack_stem(fresh["recs"]), stem)
        self.assertEqual((got["reread_median"], got["reread_median_incl_own"]), (1, 4))

    def test_m_c3_sums_saved_minutes_and_unmeasured_ratio(self) -> None:
        trace = [{"event": control.EV_PARK_EARLY_RECOVERED, "saved_min": 120.5},
                 {"event": control.EV_PARK_EARLY_RECOVERED, "saved_min": 10},
                 {"event": control.EV_PARK_EARLY_PROBE, "reason": "unmeasured"},
                 {"event": control.EV_PARK_EARLY_PROBE, "reason": "hold"}]
        got = sc.m_c3(trace)
        self.assertEqual((got["recovered"], got["saved_min"], got["unmeasured_ratio"]),
                         (2, 130.5, 0.5))

    def test_m_c4_distribution_followthrough_and_trigger_sources(self) -> None:
        at = lambda m: _T0 + m * _MIN  # noqa: E731
        trace = [
            {"event": control.EV_SWITCH_PLAN, "action": "STAY", "reason": "ok"},
            {"event": control.EV_SWITCH_PLAN, "action": "SWITCH_NOW", "reason": "hard"},
            {"event": control.EV_SWITCH_ADVISE, "sid": "a", "_at": at(0)},
            {"event": control.EV_SWITCH_ADVISE, "sid": "b", "_at": at(0)},
            {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "a", "_at": at(10),
             "handoff": "p1"},
            {"event": "seal_stop_block", "sid": "c", "_at": at(0)},
            {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "c", "_at": at(5), "handoff": "p2"},
            {"event": "forward_spawned", "handoff": "p3"},
            {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "d", "_at": at(1), "handoff": "p3"},
            {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "e", "_at": at(1), "route": "H"},
            {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "f", "_at": at(1), "handoff": "p9"},
            {"event": sv.EV_SESSION_SPAWNED, "ok": False, "sid": "z", "_at": at(1)}]
        got = sc.m_c4(trace)
        self.assertEqual(got["by_action"], {"STAY": 1, "SWITCH_NOW": 1})
        self.assertEqual((got["advise"], got["advise_followed"], got["follow_pct"]), (2, 1, 50.0))
        self.assertEqual(got["triggers"], {"advise": 1, "seal_gate": 1, "forward": 1, "park": 1,
                                           "manual": 1})

    def test_m_c5_counts_cold_returns_that_f4_wants_to_replace_but_have_no_carrier(self) -> None:
        a = _main("aaaa", [_turn(0, BIG), _turn(120, BIG)])  # 冷回、F4 判換新、有封存包 ⇒ F
        b = _main("bbbb", [_turn(0, BIG), _turn(120, BIG)])  # 同上、沒有包 ⇒ F′
        c = _main("cccc", [_turn(0, SMALL), _turn(120, SMALL)])  # 冷回但 F4 不判換新
        d = _main("dddd", [_turn(0, BIG), _turn(10, BIG)])  # 沒冷
        packs = [{"sid": "aaaa", "sealed_at": _T0 + 5 * _MIN, "acker": None, "acked_at": None}]
        got = sc.m_c5(_pop([a, b, c, d], packs=packs))
        self.assertEqual(got, {"cold_returns": 3, "f4_fresh": 2, "f_prime": 1})
        # 只跨過自動路徑臨界（計後續讀取）、沒跨過在線臨界的冷回：重放照正式選路，不判換新
        mid = int((costmodel.fresh_ctx_threshold()
                   + costmodel.fresh_ctx_threshold(followup=0)) / 2)
        e = _main("eeee", [_turn(0, mid), _turn(120, mid)])
        self.assertEqual(sc.m_c5(_pop([e]))["f4_fresh"], 0)

    def test_a_sealed_pack_followed_by_real_work_is_not_a_carrier(self) -> None:
        turns = [_turn(0, BIG), _turn(20, BIG, tools=["Edit"]), _turn(180, BIG)]
        packs = [{"sid": "aaaa", "sealed_at": _T0 + 5 * _MIN}]
        self.assertEqual(sc.sealed_state("aaaa", _T0 + 170 * _MIN, packs, turns),
                         control.SEAL_INVALIDATED)
        calm = [_turn(0, BIG), _turn(20, BIG, tools=["Read", "TaskStop"]), _turn(180, BIG)]
        self.assertEqual(sc.sealed_state("aaaa", _T0 + 170 * _MIN, packs, calm),
                         control.SEAL_EFFECTIVE)
        self.assertEqual(sc.sealed_state("zzzz", _T0, packs, calm), control.SEAL_NONE)

    def test_m_c6_counts_killed_subagents_only_in_unattended_windows(self) -> None:
        note = _rec(5, "user", ok="task-notification", tool_result=False,
                    text="<task-notification><status>killed</status>")
        got = sc.m_c6([{"sid": "u1", "interactive": False, "recs": [note]},
                       {"sid": "i1", "interactive": True, "recs": [note]},
                       {"sid": "u2", "interactive": False, "recs": []}])
        self.assertEqual((got["killed"], got["sessions"], got["target"]), (1, 1, 0))


# ───────────────────────────────────────────────────────── --replay-plan（AT-CTL-72）
class ReplayPlanTest(unittest.TestCase):
    def pop(self) -> dict:
        a = _main("aaaa", [_turn(0, SMALL), _turn(100, HARD)])
        b = _main("bbbb", [_turn(0, SMALL), _turn(100, HARD)])
        c = _main("cccc", [_turn(0, SMALL), _turn(10, SMALL)], compactions=[
            {"ts": _T0, "trigger": "manual", "pre": 1, "idle_min": None}] * R2)
        d = _main("dddd", [_turn(0, BIG), _turn(120, BIG)])
        sub = {"sid": "aaaa", "turns": [_turn(90, 10), _turn(110, 10)], "kw_calls": []}
        packs = [{"sid": "x1", "sealed_at": _T0, "acker": "y1", "acked_at": _T0 + 60},
                 {"sid": "y1", "sealed_at": _T0 + 60 + 10 * _MIN, "acker": None, "acked_at": None},
                 {"sid": "x2", "sealed_at": _T0, "acker": "y2", "acked_at": _T0 + 60},
                 {"sid": "y2", "sealed_at": _T0 + 60 + 400 * _MIN, "acker": None, "acked_at": None}]
        return _pop([a, b, c, d], [sub], packs=packs)

    def row(self, res: dict, prefix: str) -> dict:
        return next(r for r in res["rows"] if r["name"].startswith(prefix))

    def test_every_row_of_the_design_table_is_present_and_deterministic(self) -> None:
        first, second = sc.replay_plan(self.pop()), sc.replay_plan(self.pop())
        self.assertEqual(first, second)
        self.assertEqual([r["name"][:2] for r in first["rows"]],
                         ["H：", "R2", "冷回", "D：", "pa"])

    def test_h_row_splits_drain_from_now_by_agents_in_flight(self) -> None:
        h = self.row(sc.replay_plan(self.pop()), "H")
        self.assertEqual(h["hits"], 2)
        self.assertIn("1 個當下有在飛代理 ⇒ SWITCH_AFTER_DRAIN", h["note"])
        self.assertIn("1 個 ⇒ SWITCH_NOW", h["note"])

    def test_r2_cold_and_debounce_rows(self) -> None:
        res = sc.replay_plan(self.pop())
        self.assertEqual(self.row(res, "R2")["hits"], 1)
        self.assertIn("無推回：1", self.row(res, "R2")["note"])
        cold = self.row(res, "冷回")
        self.assertEqual(cold["hits"], 3)  # a、b（SMALL 回來）與 d（BIG 回來）
        self.assertIn("F′）1", cold["note"])
        deb = self.row(res, "D：")
        self.assertEqual(deb["hits"], 1)  # 10 分的那筆 < 30；400 分的不算
        self.assertEqual(res["detail"]["debounce_gaps"], [10.0, 400.0])

    def park(self, *, drop: bool, same_account: bool = False) -> dict:
        def burn(at_min: float, five: float, week: float, acct: str) -> dict:
            return {"fp": [f"account={acct}", "five_hour", "seven_day"],
                    "ts": _iso(_T0 + at_min * _MIN),
                    "pct": {"five_hour": five, "session": five, "seven_day": week,
                            "weekly_all": week,
                            "spend": 0.0}, "resets_at": {}}
        rows = [burn(-10, 0, 100, "A"),
                burn(120, 0, 3 if drop else 100, "A" if same_account else "B")]
        marker = {"sid": "pppp", "parked_at": _iso(_T0), "fire_at": _iso(_T0 + 300 * _MIN)}
        return sc.replay_plan(_pop(parks=[marker], burn=rows))

    def test_park_early_hit_reports_a_lower_bound_and_the_account_change(self) -> None:
        got = self.row(self.park(drop=True), "park")
        self.assertEqual(got["hits"], 1)
        self.assertIn("pppp"[:8], got["note"])
        self.assertIn("換帳號", got["note"])
        self.assertIn("下界", got["note"])

    def test_park_early_negative_controls_do_not_hit(self) -> None:
        self.assertEqual(self.row(self.park(drop=False), "park")["hits"], 0)  # 讀數沒降
        # 同帳號、讀數降了仍判恢復（換帳號只影響選路，不影響是否恢復）
        self.assertEqual(self.row(self.park(drop=True, same_account=True), "park")["hits"], 1)

    def test_the_replay_uses_the_implementation_not_a_second_copy(self) -> None:
        """AT-CTL-72 末句：`sections_ctl.py` 不複製判準——
        只呼叫 decide／parkprobe／costmodel 本體。"""
        text = (_REPO / "tools/lib/wastecensus/sections_ctl.py").read_text(encoding="utf-8")
        for needle in ("switchplan.decide", "parkprobe.evaluate", "switchplan.Inputs"):
            self.assertIn(needle, text)
        tree = ast.parse(text)
        idents = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
            n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertEqual(idents & {"W_CC1", "fresh_total", "EARLY_DROP_PP"}, set())
        compared = {n.id for c in ast.walk(tree) if isinstance(c, ast.Compare)
                    for n in ast.walk(c) if isinstance(n, ast.Name)}
        self.assertEqual(compared & {"prepare_pct", "policy"}, set())  # 不自己比額度門檻


# ───────────────────────────────────────────────────────── 入口（真行程；零 token）
class EntryPointTest(unittest.TestCase):
    def test_replay_plan_on_a_population_snapshot_is_deterministic_and_clean(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ctl-w5-census-") as tmp:
            snap = Path(tmp) / "pop.json"
            snap.write_text(json.dumps(ReplayPlanTest().pop()), encoding="utf-8")
            before = subprocess.run(["git", "status", "--porcelain", ":!tools/tests"], cwd=_REPO,
                                    text=True, capture_output=True, encoding="utf-8").stdout
            runs = [subprocess.run([sys.executable, str(_PROBE), "--replay-plan", "--population",
                                    str(snap), "--base", tmp, "--trace-file",
                                    str(Path(tmp) / "none.jsonl")], capture_output=True, text=True,
                                   encoding="utf-8", timeout=120, cwd=tmp) for _ in range(2)]
            after = subprocess.run(["git", "status", "--porcelain", ":!tools/tests"], cwd=_REPO,
                                   text=True, capture_output=True, encoding="utf-8").stdout
        for done in runs:
            self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertEqual(runs[0].stdout, runs[1].stdout)  # 同快照兩次輸出逐位元組相同
        self.assertIn("| 判定點 | 命中 | 備註 |", runs[0].stdout)
        self.assertEqual(len(re.findall(r"^\| (?:H|R2|冷回|D|park)", runs[0].stdout, re.M)), 5)
        self.assertEqual(before, after)  # 入口不污染工作樹（略並行夾具）

    def test_switch_metrics_on_a_snapshot_prints_the_m_c_lines(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ctl-w5-census-") as tmp:
            snap, trace = Path(tmp) / "pop.json", Path(tmp) / "trace.jsonl"
            snap.write_text(json.dumps(ReplayPlanTest().pop()), encoding="utf-8")
            trace.write_text(json.dumps({"event": control.EV_SWITCH_PLAN, "action": "STAY",
                                         "reason": "ok", "at": _iso(_T0)}) + "\n", encoding="utf-8")
            done = subprocess.run(
                [sys.executable, str(_PROBE), "--switch-metrics", "--population", str(snap),
                 "--base", tmp, "--trace-file", str(trace), "--handoff-dir", tmp],
                capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp)
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        for token in ("M-C3", "M-C4", "M-C5"):
            self.assertIn(token, done.stdout)


class EventNamesTest(unittest.TestCase):
    def test_trace_events_used_by_the_census_are_the_control_constants(self) -> None:
        text = (_REPO / "tools/lib/wastecensus/sections_ctl.py").read_text(encoding="utf-8")
        for const in ("EV_COLD_WAKE_EXEMPT", "EV_SWITCH_PLAN", "EV_SWITCH_ADVISE",
                      "EV_PARK_EARLY_RECOVERED", "EV_PARK_EARLY_PROBE"):
            self.assertIn(f"control.{const}", text)
        self.assertEqual(len(set(control.CTL_EVENTS)), len(control.CTL_EVENTS))


if __name__ == "__main__":
    unittest.main()
