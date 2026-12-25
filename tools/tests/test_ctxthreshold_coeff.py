"""TCS-CtxThreshold-20261217 A 組（CT-1）：讀價係數單一家、設定面。

AT-CT-01～13（REQ-CT-01、02、08、09）＋ AT-CT-16／29（REQ-CT-14 的設定面）。
被測：`tools/lib/sessionctl/costmodel.py`（係數表、`read_weight`／`write_weight`／`price_tier`）、
`tools/lib/sessionctl/premium.py`、`keepwarm.py`、`longwait.py`、`quotawall_calc.py`、
`tools/lib/wastecensus/ctx_line_audit.py`（靜態鎖）、`tools/lib/quota_policy_env.py`（ENV_SPEC）。
縫：`NOW`／tmp 圍籬／行程內 stderr 捕捉；不讀本機真實 `~/.claude`、不開任何測試用環境變數鉤。
"""
from __future__ import annotations

import io
import json
import math
import os
import sys
import unittest
from _temp_scope import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

import quota_policy as Q  # noqa: E402
import quota_policy_env  # noqa: E402

from lib import claude_price_weights  # noqa: E402
from lib.sessionctl import costmodel, keepwarm, longwait, premium, quotawall_calc  # noqa: E402
from lib.wastecensus import ctx_line_audit, reader, weekly_spend  # noqa: E402
from lib.wastecensus import sections_keep as sk  # noqa: E402

OPUS, SONNET = "claude-opus-5-5", "claude-sonnet-5-5-20261001"
FABLE, MYTHOS, HAIKU = "claude-fable-5-2", "claude-mythos-5-1", "claude-haiku-5-5"
UNKNOWN = "claude-foo-9"


def _quiet(func, *args):
    buf = io.StringIO()
    with redirect_stderr(buf):
        out = func(*args)
    return out, buf.getvalue()


class _Fresh(unittest.TestCase):
    def setUp(self) -> None:
        costmodel._warned_unknown.clear()
        self.addCleanup(costmodel._warned_unknown.clear)


class CoefficientTableTest(_Fresh):
    """tools/lib/sessionctl/costmodel.py：係數表即官方價目（REQ-CT-01）。"""

    def test_at_ct_01_opus_and_sonnet_5_5_read_at_five_percent(self) -> None:
        for model in (OPUS, SONNET, "CLAUDE-OPUS-5-5", "claude-opus-5-5-20261117"):
            for ctx in (1, 300_000, 900_000):
                with self.subTest(model=model, ctx=ctx):
                    self.assertEqual(costmodel.read_weight(model, ctx), 0.05)

    def test_at_ct_02_fable_and_mythos_read_at_two_and_a_half_percent(self) -> None:
        for model in (FABLE, MYTHOS):
            self.assertEqual(costmodel.read_weight(model, 300_000), 0.025)

    def test_at_ct_02b_version_match_is_exact(self) -> None:
        """OI-20261223-018。WHY：前綴比對把 Fable 5／Mythos 5（10%）算成 5.x 的 2.5%。"""
        for model in ("claude-fable-5", "claude-mythos-5", "claude-fable-5-20260601",
                      "claude-fable-5[1m]", "claude-opus-5", "claude-sonnet-5"):
            with self.subTest(model=model):
                self.assertEqual(_quiet(costmodel.read_weight, model, 300_000), (0.1, ""))
        for model in ("claude-fable-5-1[1m]", "Fable 5.2", "claude-mythos-5-2-20261001"):
            self.assertEqual(costmodel.read_weight(model, 1), 0.025, model)

    def test_at_ct_02c_a_newer_version_is_unknown_not_silently_matched(self) -> None:
        """WHY：下一個新版本出現時要看得見，不得沿用舊版係數或靜默退回 0.1。"""
        got, err = _quiet(costmodel.read_weight, "claude-opus-5-7", 300_000)
        self.assertEqual(got, 0.1)
        self.assertIn("claude-opus-5-7", err)
        self.assertEqual([claude_price_weights.is_known_model(m) for m in (
            "claude-opus-5-7", "claude-opus-5-6", "claude-fable-5", "claude-3-5-sonnet-20241022",
            "<synthetic>")], [False, True, True, True, True])

    def test_weekly_spend_lists_models_missing_from_the_table(self) -> None:
        """WHY：真逐字稿出現未知版本時要成為看得見的待辦（仍按家族價計入）。"""
        rows = [json.dumps({"timestamp": "2027-01-15T08:00:00+00:00", "requestId": m,
                            "message": {"id": m, "model": m, "usage": {"input_tokens": 9}}})
                for m in ("claude-opus-5-7", "claude-opus-5-6")]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "s.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
            os.utime(base / "s.jsonl", (1800000000.0, 1800000000.0))  # 2027-01-15＝週期內
            burn = base / "burn.txt"
            burn.write_text(json.dumps({
                "ts": "2027-01-15T08:00:00+00:00", "pct": {"weekly_all": 10},
                "resets_at": {"weekly_all": "2027-01-18T08:00:00+00:00"}}), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                weekly_spend.run(base, burn, datetime.fromisoformat("2027-01-15T09:00:00+00:00"),
                                 99.0, {})
        line = next(x for x in buf.getvalue().splitlines() if "待辦" in x)
        self.assertIn("claude-opus-5-7", line)
        self.assertNotIn("claude-opus-5-6", line)

    def test_at_ct_03_haiku_tier_multiplies_above_100k(self) -> None:
        low, high = 100_000, 100_001
        self.assertEqual((costmodel.price_tier(HAIKU, low), costmodel.price_tier(HAIKU, high)),
                         (1, 5))
        self.assertEqual((costmodel.read_weight(HAIKU, low), costmodel.read_weight(HAIKU, high)),
                         (0.1, 0.5))
        self.assertEqual((costmodel.write_weight(HAIKU, low, "5m"),
                          costmodel.write_weight(HAIKU, high, "5m")), (1.25, 6.25))
        self.assertEqual((costmodel.write_weight(HAIKU, low, "1h"),
                          costmodel.write_weight(HAIKU, high, "1h")), (2.0, 10.0))
        self.assertEqual(costmodel.price_tier(OPUS, 900_000), 1, "只有 Haiku 5.5 分級")

    def test_at_ct_04_unknown_model_is_one_tenth_and_speaks_once_per_process(self) -> None:
        def burst():
            return [costmodel.read_weight(m, 300_000)
                    for _ in range(3) for m in (UNKNOWN, None, "")]
        got, err = _quiet(burst)
        self.assertEqual(set(got), {0.1})
        lines = [x for x in err.splitlines() if "未知模型" in x]
        self.assertEqual(len(lines), 1, err)
        self.assertIn(UNKNOWN, lines[0])

    def test_at_ct_04_synthetic_contributes_zero_and_is_silent(self) -> None:
        got, err = _quiet(costmodel.read_weight, "<synthetic>", 300_000)
        self.assertEqual((got, err), (0.0, ""))
        self.assertEqual(costmodel.write_weight("<synthetic>", 300_000, "5m"), 0.0)

    def test_older_generations_are_one_tenth_without_noise(self) -> None:
        """Opus／Sonnet／Haiku 4.x 世代讀價本來就是 10%：不算「未知模型」、不出聲。"""
        got, err = _quiet(costmodel.read_weight, "claude-sonnet-4-5", 300_000)
        self.assertEqual((got, err), (0.1, ""))

    def test_at_ct_05_write_weights_are_the_same_across_families(self) -> None:
        for model in (OPUS, SONNET, FABLE):
            self.assertEqual((costmodel.write_weight(model, 300_000, "5m"),
                              costmodel.write_weight(model, 300_000, "1h")), (1.25, 2.0))
        with self.assertRaises(ValueError):
            costmodel.write_weight(OPUS, 1, "2h")

    def test_quota_read_weight_is_a_separate_named_source_kept_at_one_tenth(self) -> None:
        """TCS §9 C 主控裁決②：額度面維持 0.1，且與成本面 `read_weight` 是兩個具名來源。"""
        self.assertEqual(costmodel.QUOTA_READ_WEIGHT, 0.1)
        self.assertNotEqual(costmodel.QUOTA_READ_WEIGHT, costmodel.read_weight(OPUS, 300_000))


class SingleSourceLockTest(_Fresh):
    """tools/lib/wastecensus/ctx_line_audit.py：讀價字面只准住係數表（REQ-CT-02）。"""

    def test_at_ct_06_the_real_tree_has_no_read_price_literal_outside_the_table(self) -> None:
        self.assertEqual(ctx_line_audit.coefficient_literals(), [])

    def test_at_ct_07_planted_violations_are_named_with_file_and_line(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ct-lock-") as tmp:
            lib = Path(tmp) / "tools" / "lib" / "sessionctl"
            lib.mkdir(parents=True)
            (lib / "keepwarm.py").write_text("W_CR, W_CC1 = 0.1, 2.0\n", encoding="utf-8")
            (lib / "premium.py").write_text("READ_WEIGHT = 0.05\n", encoding="utf-8")
            (lib / "x.py").write_text("def f(c):\n    cost = 0.1 * c\n    return cost\n",
                                      encoding="utf-8")
            (lib / "fine.py").write_text(
                "COMPACT_RATIO = 0.6\ntimeout = 0.1\nbase = 0.1 * own\n", encoding="utf-8")
            got = ctx_line_audit.coefficient_literals(tmp)
        joined = "\n".join(got)
        for needle in ("sessionctl/keepwarm.py:1", "sessionctl/premium.py:1",
                       "sessionctl/x.py:2"):
            self.assertIn(needle, joined)
        self.assertNotIn("fine.py", joined, "非讀價名稱的 0.1／0.6 不誤報")
        self.assertEqual(len(got), 3)

    def test_at_ct_08_modules_expose_no_read_price_constant_any_more(self) -> None:
        for module in (keepwarm, premium, longwait, reader, quotawall_calc, costmodel):
            for name in ("W_CR", "READ_WEIGHT"):
                with self.subTest(module=module.__name__, name=name):
                    self.assertFalse(hasattr(module, name))


class AccumulatorFollowsTheModelTest(_Fresh):
    """tools/lib/sessionctl/premium.py：C 列累積器逐呼叫讀價（REQ-CT-08）。"""

    def _first_due(self, model: str, calls: int = 400) -> tuple[int | None, float]:
        a, prev, due = 0.0, None, None
        for i in range(calls):
            a, prev, _ = premium._step(a, prev, 0, 450_000, 150_000.0, model)
            if due is None and costmodel.boundary_due(a, 450_000, {}):
                due = i + 1
        return due, a

    def test_at_ct_09_half_the_rate_doubles_the_accumulator_and_delays_the_due_point(self) -> None:
        a_opus, a_old = self._first_due(OPUS, 50)[1], self._first_due(UNKNOWN, 50)[1]
        self.assertAlmostEqual(a_old, 2 * a_opus)
        due_opus, due_old = self._first_due(OPUS)[0], self._first_due(UNKNOWN)[0]
        self.assertEqual((due_old, due_opus), (48, 96))  # R＝480,000×3；每呼叫 rc×300,000

    def test_at_ct_10_a_version_1_state_file_is_dropped_and_rescanned(self) -> None:
        self.assertGreaterEqual(premium.STATE_VERSION, 2)
        with tempfile.TemporaryDirectory(prefix="ct-prem-") as tmp:
            base, path = Path(tmp) / "state", Path(tmp) / "t.jsonl"
            use = {"input_tokens": 1, "cache_read_input_tokens": 449_999,
                   "cache_creation_input_tokens": 0, "output_tokens": 5}
            rec = {"type": "assistant", "timestamp": "2026-12-17T00:00:00+08:00",
                   "message": {"id": "a", "model": OPUS, "usage": use}}
            path.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            premium.state_path("s", base).parent.mkdir(parents=True)
            stale = {**premium._fresh(150_000.0), "v": 1, "A": 999_999.0, "offset": 1}
            premium.state_path("s", base).write_text(json.dumps(stale), encoding="utf-8")
            got = premium.accumulate(path, "s", {}, base=base)
        self.assertAlmostEqual(got, 0.05 * 300_000)

    def test_at_ct_11_the_boundary_factory_values_are_unchanged(self) -> None:
        self.assertEqual((costmodel.steady_ctx({}), costmodel.boundary_q({})), (150_000, 2.0))
        spec = {s.name: s.default for s in quota_policy_env.ENV_SPEC}
        self.assertEqual(spec["AUTOSDD_SWITCH_HARD_CTX_TOKENS"], 850_000)
        self.assertEqual(spec[keepwarm.MIN_CTX_KEY], 30_000)
        self.assertEqual(costmodel.OBSERVED_AUTOCOMPACT_MIN, 881_938)


class NStarFollowsTheCoefficientTest(_Fresh):
    """keepwarm／sections_keep／quotawall_calc／longwait 的 n*：rc 一律取自係數表（REQ-CT-09）。"""

    def test_at_ct_12_n_star_agrees_across_keepwarm_and_the_census_and_moves_with_rc(self) -> None:
        want = math.floor(2.0 * 300_000 / (2 * 0.05 * 300_000 + 4500))
        self.assertEqual(want, 17)
        self.assertEqual(keepwarm.n_star(300_000, OPUS), want)
        self.assertEqual(sk.n_star(300_000, OPUS), want)
        old = math.floor(600_000 / (60_000 + 4500))
        self.assertEqual((old, keepwarm.n_star(300_000, "claude-sonnet-4-5")), (9, 9))
        self.assertEqual(sk.n_star(300_000, UNKNOWN), 9)

    def test_at_ct_12_the_quota_ping_unit_reads_the_quota_weight_not_the_cost_one(self) -> None:
        """主控裁決②：`quotawall_calc.p_of(c)＝2·0.1·c＋P_FIX`，不隨成本面的 0.05 動。"""
        self.assertEqual(quotawall_calc.p_of(300_000), 2 * 0.1 * 300_000 + keepwarm.P_FIX)
        self.assertEqual(quotawall_calc.p_of(0), keepwarm.P_FIX)

    def test_at_ct_13_the_f2_segment_cap_uses_the_model_rate(self) -> None:
        c = 300_000
        self.assertEqual(longwait.n_s_star(c, OPUS),
                         math.floor(1.25 * c / (0.05 * c + 1500)))
        self.assertEqual(longwait.n_s_star(c, UNKNOWN), math.floor(1.25 * c / (0.1 * c + 1500)))
        self.assertEqual(longwait.n_s_star(10**9, OPUS), 24, "c 大時趨近 25、不是舊註解的 12")
        self.assertEqual(longwait.N_S_STAR, 25)


class EnvSurfaceTest(unittest.TestCase):
    """tools/lib/quota_policy_env.py：ENV_SPEC 設定面（REQ-CT-14）。"""

    def test_at_ct_16_env_spec_drops_the_retired_key_and_gains_the_four_new_ones(self) -> None:
        spec = {s.name: s.default for s in quota_policy_env.ENV_SPEC}
        self.assertNotIn("AUTOSDD_WATCH_AGENT_CTX_TOKENS", spec)
        self.assertEqual(spec["AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS"], 700_000)
        self.assertEqual(spec["AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS"], 100_000)
        self.assertEqual(spec["AUTOSDD_WATCH_AGENT_REBUILD_UNITS"], 500_000)
        self.assertEqual(spec["AUTOSDD_WATCH_AGENT_Q"], 1.0)

    def test_the_resume_threshold_factory_is_the_derived_cost_value(self) -> None:
        """出廠值由公式導出：`R_sub·(1+q_sub) ÷ 5 分鐘寫價 1.25＝800,000`（Opus／Sonnet 同）。"""
        spec = {s.name: s.default for s in quota_policy_env.ENV_SPEC}
        for model in (OPUS, SONNET):
            derived = costmodel.sub_rebuild_total({}) / costmodel.write_weight(model, 1, "5m")
            self.assertEqual(spec["AUTOSDD_RESUME_AGENT_TOKENS"], derived)

    def test_the_rent_parameters_fall_back_to_the_factory_on_non_positive_values(self) -> None:
        for key, getter, want in (
                (costmodel.SUB_STEADY_KEY, costmodel.sub_steady_ctx, 100_000),
                (costmodel.SUB_REBUILD_KEY, costmodel.sub_rebuild_units, 500_000),
                (costmodel.SUB_Q_KEY, costmodel.sub_q, 1.0)):
            for bad in ("0", "-5", "abc", "inf"):
                with self.subTest(key=key, bad=bad):
                    got, err = _quiet(getter, {key: bad})
                    self.assertEqual(got, want)
                    self.assertIn(key, err)
        self.assertEqual(costmodel.sub_rebuild_total({}), 1_000_000)

    def test_at_ct_29_env_example_is_fresh_and_lists_the_new_keys(self) -> None:
        text = (_REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(Q.env_example_problems(text), [])
        retired = "AUTOSDD_WATCH_AGENT_CTX_TOKENS"
        self.assertEqual([ln for ln in text.splitlines() if retired in ln], [])
        for key in ("AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS", "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS",
                    "AUTOSDD_WATCH_AGENT_REBUILD_UNITS", "AUTOSDD_WATCH_AGENT_Q"):
            self.assertIn(key + "=", text)


if __name__ == "__main__":
    unittest.main()
