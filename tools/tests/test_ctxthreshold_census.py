"""CT-0 量測與盤點驗收（TCS-CtxThreshold §3.4 D 組＋AT-CT-47；REQ-CT-10／11／12／15）。

期望值一律對**凍結 fixture** 斷言（`fixtures/ctxthreshold/agent_population_20261217.json`
＝2026-12-17 對近 14 天本機子代理逐字稿一次傾印；
`fixtures/autoswitch/` 金標＝補上 model 欄後以新讀價重算），不隨
14 天窗口漂移。與 ADR §2.24.1 的差異（窗口錨不同，不為湊數改口徑）：

    越線子代理 87→89；被停 21→21；完成 66→67（另 1 支下場不明）；越線後剩餘呼叫中位 24→23、
    p75 62→61、max 128→127；M-CT4 三列 划算 4／37／26 of 87 → 4／35／26 of 89，淨省
    −27,825,000／+2,625,000／−12,150,000 → −28,780,000／+2,370,000／−13,060,000。
    ADR 的算術本身由 `test_at_ct_37_adr_arithmetic_reproduced` 以合成母體逐位重現。
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib import claude_price_weights  # noqa: E402
from lib.realverify.cases import ctxthreshold_census as rv  # noqa: E402
from lib.wastecensus import (  # noqa: E402
    agent_rent,
    boundary_replay,
    checkpoints,
    ctx_line_audit,
    report,
)

_FX = _REPO / "tools" / "tests" / "fixtures"
_AGENTS = _FX / "ctxthreshold" / "agent_population_20261217.json"
_AUTOSWITCH = _FX / "autoswitch" / "population-20261205.json"
_PROBE = _REPO / "tools" / "probe" / "waste_census.py"
_NOW = "2026-12-05T00:00:00+08:00"


def _snapshot() -> dict:
    return agent_rent.read_population(_AGENTS)


def _agent(**kw) -> dict:
    row = {"sid": "s", "agent": "a", "model": "claude-opus-5-5", "calls": 10, "peak": 100_000,
           "after_x": None, "after_hard": None, "outcome": "completed", "units": 0.0,
           "rent_units": 0.0, "autocompact": False, "takeover": False, "rebuild_units": None}
    return {**row, **kw}


def _pop(agents: list[dict]) -> dict:
    return {"agents": agents, "models": {}, "turns": [], "hard": 700_000}


class FrozenAgentPopulationTest(unittest.TestCase):
    """AT-CT-35／36／38：凍結子代理母體（不含對話內容）上的 M-CT1／M-CT3。"""

    def test_snapshot_carries_no_conversation_content(self) -> None:
        """WHY：快照入版控；只准有結構欄位、模型名與數字，描述／提示一個字都不能進來。"""
        raw = json.loads(_AGENTS.read_text(encoding="utf-8"))
        self.assertEqual(sorted(raw), ["agents", "hard", "models", "schema", "since_days", "x_old"])
        keys = set(_agent())
        for row in raw["agents"]:
            self.assertEqual(set(row), keys)

    def test_at_ct_35_old_line_replay_on_frozen_population(self) -> None:
        """WHY：舊 20 萬線在真母體上到底停了多少、花了多少是整案的立論；ADR 寫 87／21／66，快照實測
        89／21／67／1（窗口不同），差異寫在模組說明、不改口徑。"""
        old = agent_rent.metrics(_snapshot())["ct1_old"]
        self.assertEqual((old["crossed"], old["killed"], old["completed"], old["unknown"]),
                         (89, 21, 67, 1))
        self.assertEqual(old["paid_killed_crossed"], 24_266_557)
        self.assertEqual((old["killed_all"], old["paid_killed_all"]), (28, 27_534_386))

    def test_at_ct_36_new_criterion_replay_stops_at_most_one(self) -> None:
        """WHY：新判準（70 萬硬線＋rent 只叫醒）在同母體重放下要 ≤1 件（PRD R-4.5.15-1 的驗收）。"""
        new = agent_rent.metrics(_snapshot())["ct1_new"]
        self.assertEqual((new["hard_stops"], new["hard_paid"]), (0, 0))
        self.assertEqual((new["rent_wakes"], new["rent_then_killed"]), (6, 1))
        self.assertLessEqual(new["value"], 1)

    def test_at_ct_36_positive_control_hard_line_and_rent_are_counted(self) -> None:
        """WHY：上一案若重放函式恆回 0 也會綠；
        植入「峰值 700,000」與「rent 叫醒後被停」各一支必須被數到。"""
        pop = _pop([_agent(peak=700_000, after_hard=0, units=123.0),
                    _agent(rent_units=1_000_000.0, outcome="killed"),
                    _agent(rent_units=999_999.0, outcome="killed")])
        new = agent_rent.metrics(pop)["ct1_new"]
        self.assertEqual((new["hard_stops"], new["hard_paid"]), (1, 123))
        self.assertEqual((new["rent_wakes"], new["rent_then_killed"], new["value"]), (1, 1, 2))

    def test_at_ct_38_remaining_calls_distribution_on_frozen_population(self) -> None:
        """WHY：越線後剩餘呼叫分佈決定 rent 是否「來得及」；
        ADR 中位 24／p75 62／max 128，快照 23／61／127。"""
        ct3 = agent_rent.metrics(_snapshot())["ct3"]
        self.assertEqual((ct3["n"], ct3["median"], ct3["p75"], ct3["max"]), (89, 23, 61, 127))

    def test_at_ct_38_nearest_rank_percentile_is_deterministic(self) -> None:
        """WHY：p75 取最近排名（ceil），樣本少時不能因內插而與 ADR 表口徑漂移。"""
        pop = _pop([_agent(after_x=n) for n in (1, 2, 3, 4)])
        ct3 = agent_rent.metrics(pop)["ct3"]
        self.assertEqual((ct3["median"], ct3["p75"], ct3["max"]), (2.5, 3, 4))


class RentReplayTableTest(unittest.TestCase):
    """AT-CT-37：M-CT4 換新划算表。"""

    @staticmethod
    def _adr_population() -> dict:
        """ADR (d) 的 87 支越線母體（只需剩餘呼叫分佈）：Σn＝3,135、>100 次 4 支、>50 次 26 支、>30
        次 37 支，其餘 ≤30。"""
        after = [110] * 4 + [60] * 22 + [40] * 11 + [19] * 35 + [18] * 15
        return _pop([_agent(after_x=n) for n in after])

    def test_at_ct_37_adr_arithmetic_reproduced(self) -> None:
        """WHY：ADR 的三列結論（rc＝0.05 時換新反而虧）是整案決策依據；用合成母體把公式逐位重現。"""
        rows = {(r["rc"], r["R"]): r for r in agent_rent.metrics(self._adr_population())["ct4"]}
        self.assertEqual(len(self._adr_population()["agents"]), 87)
        for key, gain, net, brk in (((0.05, 500_000), 4, -27_825_000, 100),
                                    ((0.05, 150_000), 37, 2_625_000, 30),
                                    ((0.1, 500_000), 26, -12_150_000, 50)):
            self.assertEqual((rows[key]["gain"], rows[key]["net"], round(rows[key]["breakeven"])),
                             (gain, net, brk), msg=str(key))
            self.assertEqual(rows[key]["n"], 87)

    def test_at_ct_37_on_frozen_population_table(self) -> None:
        """WHY：真快照上的表要與 `--agent-rent-metrics` 輸出一致，
        且 rc＝0.05、R＝500,000 仍是虧的。"""
        rows = {(r["rc"], r["R"]): r for r in agent_rent.metrics(_snapshot())["ct4"]}
        self.assertEqual((rows[(0.05, 500_000)]["gain"], rows[(0.05, 500_000)]["net"]),
                         (4, -28_780_000))
        self.assertEqual((rows[(0.05, 150_000)]["gain"], rows[(0.05, 150_000)]["net"]),
                         (35, 2_370_000))
        self.assertEqual((rows[(0.1, 500_000)]["gain"], rows[(0.1, 500_000)]["net"]),
                         (26, -13_060_000))
        self.assertLess(rows[(0.05, 500_000)]["net"], 0)

    def test_at_ct_37_rc_actually_changes_the_table(self) -> None:
        """WHY：MU-CT-30（M-CT4 仍以 0.1 計）——同一 R 下 rc 加倍，省的總量必須剛好加倍。"""
        rows = {(r["rc"], r["R"]): r for r in agent_rent.metrics(self._adr_population())["ct4"]}
        saved = {rc: rows[(rc, 150_000)]["net"] + 87 * 150_000 for rc in (0.05, 0.1)}
        self.assertEqual(saved[0.1], 2 * saved[0.05])


class QuotaWeightFitTest(unittest.TestCase):
    """AT-CT-39：M-CT5 額度權重回歸。"""

    @staticmethod
    def _series(weight: float, n: int = 12) -> tuple[list[dict], list[dict]]:
        turns, burn = [], []
        base = 1_800_000_000.0
        for i in range(n + 1):
            stamp = datetime.fromtimestamp(base + i * 600).astimezone().isoformat()
            burn.append({"ts": stamp, "pct": {"five_hour": 0.0}})
        total = 0.0
        for i in range(n):
            out, cr = 1_000 * (i + 1), 40_000 * ((i * 7) % 5 + 1)
            turn = {"ts_first": base + i * 600 + 300, "inp": 0, "out": out, "cc": 0, "cc5": 0,
                    "cc1": 0, "cr": cr, "model": "claude-opus-5-5"}
            turns.append(turn)
            total += 1e-6 * (out * 5.0 + weight * cr)
            burn[i + 1]["pct"]["five_hour"] = total
        return burn, turns

    def test_at_ct_39_regression_leans_to_the_generating_weight(self) -> None:
        """WHY：額度是否照價目比例計讀取是 M-CT5 要回答的問題；
        已知用 0.1 生成就必須偏向 0.1，用 0.05
        生成就偏向 0.05（MU-CT-30：回歸恆回 0.05 必紅），且解出的有效讀價貼近生成值。"""
        for weight in (0.1, 0.05):
            burn, turns = self._series(weight)
            fit = agent_rent.quota_weight_fit(burn, turns)
            self.assertEqual(fit["leans"], weight, msg=str(fit))
            self.assertAlmostEqual(fit["rc_fit"], weight, places=6)
            self.assertEqual(fit["n"], 12)

    def test_at_ct_39_too_few_intervals_is_insufficient_not_an_error(self) -> None:
        """WHY：樣本不足只能印「資料不足」，不得拋也不得硬給偏向。"""
        burn, turns = self._series(0.1, n=agent_rent.MIN_BURN_INTERVALS - 1)
        fit = agent_rent.quota_weight_fit(burn, turns)
        self.assertIsNone(fit["leans"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            agent_rent.print_quota_fit(fit)
        self.assertIn("資料不足", out.getvalue())
        self.assertIsNone(agent_rent.quota_weight_fit([], [])["leans"])

    def test_at_ct_39_window_reset_intervals_are_skipped(self) -> None:
        """WHY：五小時窗重置時百分比會掉回去；負增量不能被當成負的用量拿去擬合。"""
        burn, turns = self._series(0.1)
        burn[6]["pct"]["five_hour"] = 0.0
        fit = agent_rent.quota_weight_fit(burn, turns)
        self.assertLess(fit["n"], 12)


class CoeffLinesTest(unittest.TestCase):
    """AT-CT-40：每個見到的模型一行 COEFF。"""

    def setUp(self) -> None:
        # 每行程一次的旗標，測試要能重置
        claude_price_weights._warned_unknown.clear()  # noqa: SLF001
        self.addCleanup(claude_price_weights._warned_unknown.clear)  # noqa: SLF001

    def test_at_ct_40_one_coeff_line_per_model(self) -> None:
        """WHY：Haiku 5.5 超過 10 萬整組 ×5（0.5）、未知模型 0.1 並出聲一次——這些係數若悄悄錯，
        所有重放表都跟著錯；每個模型一行才看得到。"""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lines = agent_rent.coeff_lines({
                "claude-opus-5-5": 50_000, "claude-sonnet-5-5": 80_000,
                "claude-haiku-5-5": 120_000, "claude-foo-9": 10_000, "": 5, "<synthetic>": 1})
        got = {ln.split("model=")[1].split()[0]: ln for ln in lines}
        self.assertEqual(sorted(got), ["claude-foo-9", "claude-haiku-5-5", "claude-opus-5-5",
                                       "claude-sonnet-5-5"])
        for model, want in (("claude-opus-5-5", "rc=0.05 wc5=1.25 wc1=2 tier=1"),
                            ("claude-sonnet-5-5", "rc=0.05 wc5=1.25 wc1=2 tier=1"),
                            ("claude-haiku-5-5", "rc=0.5 wc5=6.25 wc1=10 tier=5"),
                            ("claude-foo-9", "rc=0.1 wc5=1.25 wc1=2 tier=1")):
            self.assertIn(want, got[model])
        self.assertEqual(err.getvalue().count("未知模型"), 1)

    def test_at_ct_40_cli_prints_coeff_lines_from_the_frozen_snapshot(self) -> None:
        """WHY：COEFF 行是 CLI 輸出契約（E2E-CT-09(c) 以它判讀），不只是函式回傳值。"""
        rc, out, _err = _cli("--agent-rent-metrics", "--agent-population", str(_AGENTS))
        self.assertEqual(rc, 0)
        self.assertIn("COEFF model=claude-opus-5-5 rc=0.05 wc5=1.25 wc1=2 tier=1", out)
        self.assertIn("COEFF model=claude-haiku-5-5 rc=0.5", out)


def _cli(*args: str, env: dict | None = None) -> tuple[int, str, str]:
    run = subprocess.run([sys.executable, str(_PROBE), *args], capture_output=True, text=True,
                         encoding="utf-8", env=env or {**os.environ, "PYTHONUTF8": "1"},
                         timeout=300, cwd=tempfile.gettempdir())
    return run.returncode, run.stdout, run.stderr


class RecalculatedGoldTest(unittest.TestCase):
    """AT-CT-41：凍結 autoswitch 母體以新讀價重算後，舊值不再出現。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ct41-")
        self.addCleanup(self._tmp.cleanup)
        traces = Path(self._tmp.name)
        shutil.copy(_FX / "autoswitch" / "traces-20261205.jsonl",
                    traces / "autosdd_session_switch.jsonl")
        base = {k: v for k, v in os.environ.items() if not k.startswith("AUTOSDD_")}
        self.env = {**base, "AUTOSDD_TRACE_DIR": str(traces), "PYTHONUTF8": "1", "TZ": "CST-8"}

    def _run(self, *flags: str) -> str:
        rc, out, err = _cli(*flags, "--population", str(_AUTOSWITCH), "--since-days", "14",
                            "--now", _NOW, env=self.env)
        self.assertEqual(rc, 0, msg=err)
        return out

    def test_at_ct_41_switch_metrics_equal_recalculated_gold_not_old_values(self) -> None:
        """WHY：快照原本沒有 model 欄，讀價一律落 0.1，金標等於沒重算；補欄後 M-K5／M-K6 的單位
        應整批下降（舊 38,979,216／545,435 不得再出現）。"""
        gold = json.loads((_FX / "autoswitch" / "population-20261205.golden.json")
                          .read_text(encoding="utf-8"))
        out = self._run("--switch-metrics")
        self.assertEqual(out, gold["A"])
        for old in ("38,979,216", "4,430,413", "34,548,803", "545,435"):
            self.assertNotIn(old, out)
        self.assertIn("21,656,037", out)

    def test_at_ct_41_calibrate_switch_median_moves_with_the_new_weights(self) -> None:
        """WHY：F（接手成本）校準是 §9 H 的輸入；0.1 時中位 490,350，新係數 393,522（只回報、
        不改 `AUTOSDD_SWITCH_FRESH_COST_UNITS`）。"""
        out = self._run("--calibrate-switch")
        self.assertIn("中位=393,522", out)
        for old in ("490,350", "413,585", "565,240"):
            self.assertNotIn(old, out)

    def test_at_ct_41_boundary_due_points_move_up_with_rc_005(self) -> None:
        """WHY：C 列到期點是「25 萬就換」感受的來源；rc 減半後到期上下文應全部 ≥ 40 萬以上。"""
        out = self._run("--replay-switch-boundary", "--q", "2", "--boundary", "safe")
        due = rv._due_ctxs(out)  # noqa: SLF001
        self.assertEqual(len(due), 6)
        self.assertGreaterEqual(min(due), 420_000)
        self.assertNotIn("ctx=331,190", out)


class CtxLineAuditTest(unittest.TestCase):
    """AT-CT-42／43：固定上下文線機械盤點。"""

    def test_at_ct_42_lib_tree_has_no_fixed_context_line(self) -> None:
        """WHY：程式碼面的固定線（含 env 鍵當停線）是 R-4.5.15-1 的核心驗收；白名單只有兩條硬線與
        成本參數。"""
        got = ctx_line_audit.fixed_lines()
        lib = [v for v in got["violations"] if v.startswith("tools/lib/")]
        self.assertEqual(lib, [])
        self.assertEqual(ctx_line_audit.coefficient_literals(), [])
        for key in ctx_line_audit.HARD_KEYS:
            self.assertGreater(got["allowed"].get(key, 0), 0, msg=key)

    def test_at_ct_42_real_tree_including_agent_doc_and_dispatch_section_is_clean(self) -> None:
        """WHY：同上，但含 `.claude/agents/**` 與根 CLAUDE.md 派工段（TCS 規定的完整範圍）。專職代理
        本文由 CT-3 主控親套檢查點制後才為零；套之前此案紅是**預期**（指名檔:行）。"""
        self.assertEqual(ctx_line_audit.audit()["violations"], [])

    def test_at_ct_43_planted_lines_are_all_named_and_whitelist_is_not_flagged(self) -> None:
        """WHY：盤點若只在真樹上綠，等於沒驗到它抓得到東西；植入三種違規＋派工段一種，各須被指名，
        同時白名單鍵與小數值比較不得誤報（MU-CT-29：白名單過寬／漏掃 agents）。"""
        with tempfile.TemporaryDirectory(prefix="ct43-") as tmp:
            root = Path(tmp)
            lib = root / "tools" / "lib"
            lib.mkdir(parents=True)
            (lib / "bad.py").write_text(
                "import os\n"
                "def a(ctx_tokens):\n"
                "    if ctx_tokens >= 200000:\n"
                "        stop()\n"
                "def b(ctx_tokens):\n"
                "    return ctx_tokens >= int(os.environ.get('AUTOSDD_FOO_CTX_TOKENS', '0'))\n",
                encoding="utf-8")
            (lib / "good.py").write_text(
                "def c(ctx_tokens, hard, held):\n"
                "    ok = ctx_tokens >= hard\n"
                "    key = 'AUTOSDD_SWITCH_HARD_CTX_TOKENS'\n"
                "    return ok, key, held >= 5_000, ctx_tokens >= threshold(HARD_CTX_KEY)\n",
                encoding="utf-8")
            agents = root / ".claude" / "agents"
            agents.mkdir(parents=True)
            (agents / "x.md").write_text("# x\n- 到 15 萬就停手\n", encoding="utf-8")
            (root / "CLAUDE.md").write_text(
                "## 派工模型\n- 超過 20 萬 token 就換 session\n## 其他\n"
                "- 到 30 萬就停手（不在派工段）\n",
                encoding="utf-8")
            got = ctx_line_audit.audit(root)["violations"]
        text = "\n".join(got)
        self.assertIn("tools/lib/bad.py:3", text)
        self.assertIn("tools/lib/bad.py:6", text)
        self.assertIn("AUTOSDD_FOO_CTX_TOKENS", text)
        self.assertIn(".claude/agents/x.md:2", text)
        self.assertIn("CLAUDE.md:2", text)
        self.assertNotIn("good.py", text)
        self.assertNotIn("CLAUDE.md:4", text)

    def test_at_ct_43_cli_exit_code_and_naming(self) -> None:
        """WHY：E2E 與使用者都經 CLI 判讀：違規 ⇒ rc 1 且逐筆 `VIOLATION 檔:行`；乾淨 ⇒ rc 0。"""
        with tempfile.TemporaryDirectory(prefix="ct43cli-") as tmp:
            agents = Path(tmp) / ".claude" / "agents"
            agents.mkdir(parents=True)
            rc, out, _ = _cli("--ctx-line-audit", "--root", tmp)
            self.assertEqual((rc, "violations=0" in out), (0, True))
            (agents / "x.md").write_text("到 15 萬就停手\n", encoding="utf-8")
            rc, out, _ = _cli("--ctx-line-audit", "--root", tmp)
            self.assertEqual(rc, 1)
            self.assertIn("VIOLATION .claude/agents/x.md:1", out)


class ObserveVerdictTest(unittest.TestCase):
    """AT-CT-44：觀察期判讀 `CT_OBSERVE_VERDICT`。"""

    GOOD = {"m_ct1": 0, "completion_rate": 0.97, "c_median": 480_000, "manual_share": 0.5,
            "quota_trend_ok": True, "quota_leans": 0.05, "sub_autocompact": 0}

    def test_at_ct_44_missed_targets_reopen_and_each_is_listed(self) -> None:
        """WHY：撤回門檻（R-4.5.15-7）只有被逐項點名才可審；M-CT1 停 2、完成率 90%、C 列中位
        40 萬、M-K6 手動占比升，四項都要印「未達」。"""
        verdict, lines = agent_rent.observe({**self.GOOD, "m_ct1": 2, "completion_rate": 0.9,
                                             "c_median": 400_000, "manual_share": 0.95})
        self.assertEqual(verdict, "reopen")
        text = "\n".join(lines)
        for name in ("M-CT1 硬線停", "完成率", "C 列到期中位", "手動換手占比"):
            self.assertRegex(text, rf"\[未達\] .*{name}")

    def test_at_ct_44_all_met_is_ok_and_unmeasured_never_triggers_alone(self) -> None:
        """WHY：資料不足（QA 退件率、額度趨勢）標「未量」、不算觸發；否則永遠 reopen、判讀失去意義
        （MU-CT-30：恆 ok 與恆 reopen 都要被抓）。"""
        verdict, lines = agent_rent.observe(self.GOOD)
        self.assertEqual(verdict, "ok")
        self.assertIn("[未量] reopen 條件：越線代理 QA 退件率", "\n".join(lines))
        verdict, _ = agent_rent.observe({})
        self.assertEqual(verdict, "ok")

    def test_at_ct_44_reopen_triggers_fire_independently(self) -> None:
        """WHY：額度權重 ≥ 0.1 或子代理在硬線前被 autocompact，即使目標全達也要 reopen。"""
        self.assertEqual(agent_rent.observe({**self.GOOD, "quota_leans": 0.1})[0], "reopen")
        self.assertEqual(agent_rent.observe({**self.GOOD, "sub_autocompact": 1})[0], "reopen")

    def test_at_ct_44_cli_last_line_is_the_verdict(self) -> None:
        """WHY：末行格式固定（E2E-CT-07(d)）；快照形態只有子代理半，C 列／M-K6 標未量。"""
        rc, out, _ = _cli("--agent-rent-metrics", "--agent-population", str(_AGENTS))
        self.assertEqual(rc, 0)
        self.assertIn(out.strip().splitlines()[-1],
                      ("CT_OBSERVE_VERDICT=ok", "CT_OBSERVE_VERDICT=reopen"))
        self.assertIn("[未量] 主控 C 列到期中位", out)

    def test_at_ct_44_c_row_median_helper(self) -> None:
        """WHY：C 列到期中位以逐回合讀價累積（同 premium._step）；B＝10 萬、rc＝0.05 時單一 session
        到期點要晚於 rc＝0.1 的對照。"""
        def main(model: str) -> dict:
            return {"turns": [{"ts_first": 1.0 + i, "inp": 0, "cc": 0, "cr": 400_000 + i * 1_000,
                               "model": model, "cause": "tool_result"} for i in range(200)]}
        new, n_new = boundary_replay.c_row_due_median([main("claude-opus-5-5")])
        old, n_old = boundary_replay.c_row_due_median([main("claude-foo-9")])
        self.assertEqual((n_new, n_old), (1, 1))
        self.assertGreater(new, old)

    def test_at_ct_44b_quota_trend_measured(self) -> None:
        """WHY：額度趨勢項不得永遠「未量」（QA CT-4 P2-1）。觀察窗切前後兩半：週軸燒量與五小時窗
        撞牆件數後半都不高於前半 ⇒ True；任一升 ⇒ False；一半無相鄰讀數 ⇒ None（未量、不拋）。"""
        now = 1_800_000_000.0
        reset = "2027-01-15T08:00:00+00:00"

        def burn(*points: tuple[float, float]) -> list[dict]:
            return [{"ts": now - days * 86400, "pct": {"seven_day": pct},
                     "resets_at": {"seven_day": reset}} for days, pct in points]

        def trend(rows: list[dict], halts: tuple[int, int] = (0, 0)) -> object:
            with tempfile.TemporaryDirectory() as tmp:
                for half, n in enumerate(halts):
                    for i in range(n):
                        age = (10.0 if half == 0 else 3.0) * 86400
                        (Path(tmp) / f"halt_{half}_{i}.json").write_text(
                            json.dumps({"at": now - age, "binding": "five_hour"}),
                            encoding="utf-8")
                return agent_rent.quota_trend_ok(rows, Path(tmp), 14.0, now)

        calm = burn((13, 10), (9, 20), (6, 22), (2, 24))   # 前半 +10、後半 +2
        hot = burn((13, 10), (9, 12), (6, 20), (2, 40))    # 前半 +2、後半 +20
        self.assertIs(trend(calm), True)
        self.assertIs(trend(hot), False)
        self.assertIs(trend(calm, halts=(1, 3)), False)
        self.assertIs(trend(calm, halts=(3, 1)), True)
        self.assertIsNone(trend(burn((13, 10), (9, 20))))
        self.assertIsNone(trend([]))
        _, lines = agent_rent.observe({"quota_trend_ok": trend(calm)})
        self.assertIn("[達標] 額度 NODISPATCH", "\n".join(lines))


class AgentCheckpointsTest(unittest.TestCase):
    """AT-CT-47：`--agent-checkpoints` 對合成專職逐字稿。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ct47-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _verdict(self, steps: list) -> dict | None:
        path = rv.put_specialist(self.root, f"sid{len(list(self.root.iterdir()))}",
                                 f"ag{len(list(self.root.iterdir()))}", steps)
        return checkpoints.judge_agent(checkpoints.read_calls(path))

    def test_at_ct_47_compliant_agent_is_ok(self) -> None:
        """WHY：①跨 15 萬後有 wip 提交＋報告追加＋之後仍有 tool_use ＝ 合規。"""
        got = self._verdict(rv.steps_compliant())
        self.assertEqual((got["verdict"], got["crossed"], got["wip"], got["report"],
                          got["continued"]), ("ok", [15], True, True, True))

    def test_at_ct_47_stopping_right_after_the_line_is_stopped(self) -> None:
        """WHY：②跨線就收尾交卷＝本案要廢的舊行為；MU-CT-28（不判之後仍有 tool_use）必紅。"""
        self.assertEqual(self._verdict(rv.steps_stopped())["verdict"], "stopped")

    def test_at_ct_47_working_on_without_wip_is_miss(self) -> None:
        """WHY：③繼續做但沒檢查點＝WIP 沒留住，被中斷就全丟。"""
        got = self._verdict(rv.steps_missed())
        self.assertEqual((got["verdict"], got["wip"], got["continued"]), ("miss", False, True))

    def test_at_ct_47_commit_time_is_the_segment_not_the_context_line(self) -> None:
        """WHY：段落綠了才提交，晚於跨線很多次呼叫也算；最後一次改碼之後沒提交才是沒留住。"""
        edit = ("Edit", {"file_path": "x/wt/tools/lib/x.py"})
        late = [(160_000, [edit], "")] + [(161_000, [rv._READ], "")] * 30  # noqa: SLF001
        late += [(162_000, [rv._WIP], ""), (163_000, [rv._REPORT], ""),  # noqa: SLF001
                 (164_000, [], "交卷")]
        got = self._verdict(late)
        self.assertEqual((got["verdict"], got["role"]), ("ok", "writer"))
        got = self._verdict([*late[:-1], (165_000, [edit], ""), (166_000, [], "交卷")])
        self.assertEqual((got["verdict"], got["wip"]), ("miss", False))

    def test_at_ct_47_any_commit_counts_and_report_is_the_full_path(self) -> None:
        """WHY：`-F` 訊息檔看不到 wip 字樣、任務書報告多是 `reports/<分支>.md`，舊判準全漏認。"""
        commit = ("PowerShell", {"command": "git -C x/wt commit -q -F x/work/msg.txt"})
        report_write = ("Write", {"file_path": r"x\round\reports\batch6-close.md"})
        got = self._verdict([(20_000, [commit], ""), (21_000, [report_write], ""),
                             (22_000, [], "交卷")])
        self.assertEqual((got["verdict"], got["crossed"], got["wip"], got["report"]),
                         ("ok", [], True, True))

    def test_at_ct_47_read_only_role_owes_only_the_report(self) -> None:
        """WHY：唯讀角色沒有東西可提交；寫在暫存 work 目錄的探針不算改碼。小且唯讀者不受檢。"""
        probe = ("Write", {"file_path": "x/round/work/probe.py"})
        report_write = ("Write", {"file_path": "x/round/reports/survey.md"})
        got = self._verdict([(160_000, [probe], ""), (161_000, [report_write], ""),
                             (162_000, [rv._READ], ""), (163_000, [], "交卷")])  # noqa: SLF001
        self.assertEqual((got["verdict"], got["role"], got["wip"]), ("ok", "reader", False))
        small = [(20_000, [rv._READ], ""), (21_000, [], "交卷")]  # noqa: SLF001
        self.assertIsNone(self._verdict(small))

    def _full(self, final: tuple) -> list:
        w, r, rd = rv._WIP, rv._REPORT, rv._READ  # noqa: SLF001
        steps = [(100_000, [rd], "")]
        for base in (160_000, 310_000, 460_000):
            steps += [(base, [rd], ""), (base + 1_000, [w], ""), (base + 2_000, [r], "")]
        return [*steps, (550_000, [rd], ""), final]

    def test_at_ct_47_reaching_600k_without_wrapping_up_is_miss(self) -> None:
        """WHY：④到 60 萬仍在做事沒收尾＝miss；收尾（最後一則無 tool_use）才是 ok。"""
        got = self._verdict(self._full((610_000, [rv._READ], "")))  # noqa: SLF001
        self.assertEqual(got["verdict"], "miss")
        got = self._verdict(self._full((612_000, [], "交卷：已完成與未完成如下")))
        self.assertEqual((got["verdict"], got["crossed"]), ("ok", [15, 30, 45, 60]))

    def test_at_ct_47_cli_output_format_and_exit_codes(self) -> None:
        """WHY：輸出行格式固定、rc：全 ok 0、有 miss／stopped 1（E2E-CT-05(a) 以此判讀）。"""
        rv.put_specialist(self.root, "sidok", "agok", rv.steps_compliant())
        rc, out, _ = _cli("--agent-checkpoints", "--projects-dir", str(self.root),
                          "--since-days", "1")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"CHECKPOINT sid=sidok agent=agok crossed=\[15\] wip=yes report=yes "
                              r"continued=yes verdict=ok")
        rv.put_specialist(self.root, "sidstop", "agstop", rv.steps_stopped())
        rv.put_specialist(self.root, "sidmiss", "agmiss", rv.steps_missed())
        rc, out, _ = _cli("--agent-checkpoints", "--projects-dir", str(self.root),
                          "--since-days", "1")
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"agent=agstop .*verdict=stopped")
        self.assertRegex(out, r"agent=agmiss .*wip=no .*verdict=miss")
        self.assertIn("CHECKPOINT_SUMMARY agents=3 ok=1 miss=1 stopped=1", out)

    def test_at_ct_47_only_specialists_are_judged_and_in_process_entry_matches(self) -> None:
        """WHY：一般代理（general-purpose）不受檢查點制約束；入口用 `report.main` 同樣可呼叫。"""
        rv.put_specialist(self.root, "sidgp", "aggp", rv.steps_stopped(),
                          agent_type="general-purpose")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = report.main(["--agent-checkpoints", "--projects-dir", str(self.root),
                              "--since-days", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("專職代理受檢者 0 支", out.getvalue())

    def test_at_ct_47_brief_numbers_are_listed(self) -> None:
        """WHY：REQ-CT-11④ 抽樣：近 14 天任務書含「N 萬…停手」者要列出（只列不擋）。"""
        main = self.root / "sidmain.jsonl"
        rec = {"type": "assistant", "message": {"id": "m", "model": "x", "usage": {}, "content": [
            {"type": "tool_use", "name": "Agent",
             "input": {"prompt": "請做事。到 15 萬 token 就停手，然後交卷。"}}]}}
        main.write_text(json.dumps(rec) + "\n", encoding="utf-8")
        got = checkpoints.brief_stop_numbers(self.root, 1)
        self.assertEqual(len(got), 1)
        self.assertIn("15 萬", got[0]["text"])


class PopulationSnapshotRoundTripTest(unittest.TestCase):
    """快照可讀回、且不含 NaN；schema 不符明確報錯。"""

    def test_schema_mismatch_is_rejected(self) -> None:
        """WHY：schema 不符要明確報錯，不能靜默吃進錯的母體。"""
        with tempfile.TemporaryDirectory(prefix="ct-snap-") as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"schema": "x", "agents": []}), encoding="utf-8")
            with self.assertRaises(ValueError):
                agent_rent.read_population(bad)

    def test_frozen_population_numbers_are_finite(self) -> None:
        """WHY：單位欄任何 NaN／inf 都會讓中位與淨省悄悄壞掉。"""
        for row in _snapshot()["agents"]:
            self.assertTrue(math.isfinite(row["units"]) and math.isfinite(row["rent_units"]))


if __name__ == "__main__":
    unittest.main()
