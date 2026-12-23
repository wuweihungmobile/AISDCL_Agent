"""TCS-CtxThreshold-20261217 B 組（CT-2）：watch 的硬線、租金（rent）、事件先後。

AT-CT-14、15、17～28（REQ-CT-03～06、13）。AT-CT-16／29（設定面）在 `test_ctxthreshold_coeff.py`。
被測：`tools/lib/sessionctl/watch.py`（`decide`／`resolve_cfg`／`ORDER`／`DISPOSAL`）與
`tools/lib/sessionctl/watch_rent.py`（`rent_units`／`RentMeter`／閂鎖）。
縫：tmp 圍籬＋`AUTOSDD_TRACE_DIR` 指向 tmp、純函式餵合成代理列、stderr 行內捕捉；
不開任何測試用環境變數鉤。
"""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import unittest
from _temp_scope import tempfile
from contextlib import redirect_stderr
from datetime import datetime
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

from lib.sessionctl import costmodel, switch, watch, watch_rent  # noqa: E402

SONNET, OPUS, UNKNOWN = "claude-sonnet-5-5", "claude-opus-5-5", "claude-foo-9"
SID = "70f1bbb5-bed3-40a6-a826-8f3b0988d55d"
T0 = 1_800_000_000.0
MIN = 60.0
HARD, STEADY = switch.WATCH_HARD_CTX_KEY, costmodel.SUB_STEADY_KEY
REBUILD, QKEY = costmodel.SUB_REBUILD_KEY, costmodel.SUB_Q_KEY


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


def _row(aid: str = "a1", *, last: float = T0, started: float = T0, ctx: int = 1000,
         rent: float | None = None) -> dict:
    row = {"id": aid, "model": "sonnet", "description": f"任務{aid}", "last_at": _iso(last),
           "started_at": _iso(started), "ctx_tokens": ctx}
    if rent is not None:
        row["rent_units"] = rent
    return row


def _stderr(func, *args, **kw):
    buf = io.StringIO()
    with redirect_stderr(buf):
        out = func(*args, **kw)
    return out, buf.getvalue()


def _write_agent(base: Path, aid: str, calls: list[tuple[str, str, int]]) -> Path:
    """`base/slug/<SID>/subagents/agent-<aid>.jsonl`：每筆 (message.id, model, ctx)；
    ctx＝cache_read，負值＝該筆不帶 usage。"""
    sub = base / "slug" / SID / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    rows = []
    for mid, model, ctx in calls:
        msg: dict = {"id": mid, "model": model, "stop_reason": "tool_use"}
        if ctx >= 0:
            msg["usage"] = {"input_tokens": 0, "cache_read_input_tokens": ctx,
                            "cache_creation_input_tokens": 0, "output_tokens": 5}
        rows.append({"type": "assistant", "timestamp": _iso(T0), "message": msg})
    path = sub / f"agent-{aid}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    path.with_name(path.stem + ".meta.json").write_text("{}", encoding="utf-8")
    return path


class _Fence(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="ct2-watch-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        patcher = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.tmp / "trace")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in (switch.WATCH_CTX_KEY, HARD, STEADY, REBUILD, QKEY):
            os.environ.pop(key, None)
        costmodel._warned_unknown.clear()
        watch_rent._fired_in_process.clear()
        watch_rent._warned.clear()
        self.addCleanup(watch_rent._fired_in_process.clear)
        self.addCleanup(watch_rent._warned.clear)
        self.addCleanup(costmodel._warned_unknown.clear)


class RetiredKeyTest(_Fence):
    """被測：`watch.resolve_cfg`／`watch.decide`（退役鍵不生效）。"""

    def test_at_ct_14_retired_key_is_said_and_ignored(self) -> None:
        cfg, err = _stderr(watch.resolve_cfg, {"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "150000"})
        self.assertEqual(cfg.ctx_max, 700_000)
        self.assertIn("已退役", err)

    def test_at_ct_15_a_202k_agent_never_triggers_budget_whatever_the_old_key_says(self) -> None:
        agents = [_row(ctx=202_008)]
        for env in ({}, {"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "150000"},
                    {"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "200000"}):
            with self.subTest(env=env):
                cfg, _err = _stderr(watch.resolve_cfg, env)
                got = watch.decide(agents, T0, T0, cfg, False)
                self.assertTrue(got is None or got[0] != "budget", got)


class HardLineTest(_Fence):
    """被測：`watch.decide` 的 budget（品質硬線）、`resolve_cfg`（只准下修）、
    `DISPOSAL["budget"]`。"""

    def test_at_ct_17_hard_line_is_inclusive_and_names_the_agent(self) -> None:
        cfg = watch.resolve_cfg({})
        self.assertEqual((cfg.ctx_max, watch.Cfg().ctx_max), (700_000, 700_000))
        self.assertIsNone(watch.decide([_row(ctx=699_999)], T0, T0, cfg, False))
        for ctx in (700_000, 700_001):
            got = watch.decide([_row(ctx=ctx)], T0, T0, cfg, False)
            self.assertEqual(got[0], "budget")
            self.assertIn(f"{ctx:,}", got[1])
            self.assertIn("任務a1", got[1])

    def test_at_ct_18_hard_line_only_goes_down(self) -> None:
        for kwargs, env in (({}, {HARD: "900000"}), ({"ctx_max": 900_000}, {})):
            cfg, err = _stderr(watch.resolve_cfg, env, **kwargs)
            self.assertEqual(cfg.ctx_max, 700_000)
            self.assertEqual(len([ln for ln in err.splitlines() if ln.strip()]), 1, err)
        self.assertEqual(watch.resolve_cfg({HARD: "500000"}).ctx_max, 500_000)
        self.assertEqual(watch.resolve_cfg({}, ctx_max=120_000).ctx_max, 120_000)

    def test_at_ct_19_budget_disposal_wording(self) -> None:
        how = watch.DISPOSAL["budget"]
        self.assertIn("autocompact", how)
        self.assertIn("WIP", how)
        self.assertNotIn("每輪都更貴", how)


class RentAccumulationTest(_Fence):
    """被測：`watch_rent.rent_units`（逐呼叫累積）、`watch.Cfg.rent_total`、
    `watch.decide` 的 rent。"""

    def _units(self, calls: list[tuple[str, str, int]], env=None) -> float:
        path = _write_agent(self.tmp, "ag1", calls)
        return watch_rent.rent_units(path, env)

    def test_at_ct_20_threshold_is_inclusive_at_one_million(self) -> None:
        cfg = watch.resolve_cfg({})
        self.assertEqual(cfg.rent_total, 1_000_000)
        for n, want, fires in ((99, 990_000, False), (100, 1_000_000, True)):
            calls = [(f"m{i}", SONNET, 300_000) for i in range(n)]
            units = self._units(calls)
            self.assertAlmostEqual(units, want)
            got = watch.decide([_row(rent=units)], T0, T0, cfg, False)
            self.assertEqual(got is not None and got[0] == "rent", fires, got)

    def test_at_ct_21_dupes_small_ctx_synthetic_no_usage_do_not_accumulate(self) -> None:
        calls = ([("dup", SONNET, 300_000)] * 100            # 同 message.id 重複列＝只算一次
                 + [(f"s{i}", SONNET, 100_000) for i in range(50)]   # c <= S_sub 不累積
                 + [(f"y{i}", "<synthetic>", 300_000) for i in range(50)]
                 + [(f"n{i}", SONNET, -1) for i in range(50)])        # 無 usage
        self.assertAlmostEqual(self._units(calls), 10_000)

    def test_at_ct_22_unknown_model_uses_the_tenth_rate_from_the_single_source(self) -> None:
        calls = [(f"m{i}", UNKNOWN, 300_000) for i in range(50)]
        units, err = _stderr(self._units, calls)
        self.assertAlmostEqual(units, 1_000_000)
        self.assertEqual(err.count("未知模型"), 1)

    def test_at_ct_24_bad_env_values_fall_back_to_factory_and_say_so(self) -> None:
        path = _write_agent(self.tmp, "ag1", [("m", SONNET, 300_000)])
        for bad in ("0", "-5", "abc", "inf"):
            with self.subTest(key=STEADY, bad=bad):
                units, err = _stderr(watch_rent.rent_units, path, {STEADY: bad})
                self.assertAlmostEqual(units, 10_000)  # S_sub 退回 100,000
                self.assertIn(STEADY, err)
            for key in (REBUILD, QKEY):
                with self.subTest(key=key, bad=bad):
                    cfg, err = _stderr(watch.resolve_cfg, {key: bad})
                    self.assertEqual(cfg.rent_total, 1_000_000)
                    self.assertIn(key, err)

    def test_at_ct_24_valid_env_values_move_the_threshold(self) -> None:
        cfg = watch.resolve_cfg({REBUILD: "2000", QKEY: "1.0"})
        self.assertEqual(cfg.rent_total, 4_000)

    def test_at_ct_25_rent_disposal_wording(self) -> None:
        how = watch.DISPOSAL["rent"]
        for needle in ("預設是讓它做完", "30 次呼叫內收尾", "TaskStop＋拆小重派"):
            self.assertIn(needle, how)


class RentLatchTest(_Fence):
    """被測：`watch_rent.RentMeter`／`record_fired`／閂鎖檔 `<sid>.rent.json`。"""

    def _meter(self) -> watch_rent.RentMeter:
        return watch_rent.RentMeter(SID, self.tmp, {REBUILD: "2000", QKEY: "1.0"})

    def _annotated(self, meter, *ids: str) -> dict[str, float | None]:
        rows = [{"id": i} for i in ids]
        meter.annotate(rows)
        return {r["id"]: r.get("rent_units") for r in rows}

    def test_at_ct_23_latch_fires_once_per_agent_and_records_both_agents(self) -> None:
        _write_agent(self.tmp, "agentAAAA", [("a1", SONNET, 300_000)])
        _write_agent(self.tmp, "agentBBBB", [("b1", SONNET, 300_000)])
        meter = self._meter()
        first = self._annotated(meter, "agentAAAA")
        self.assertEqual(first["agentAAAA"], 10_000)
        watch_rent.record_fired(SID, ["agentAAAA"], T0)
        second = self._annotated(meter, "agentAAAA", "agentBBBB")
        self.assertIsNone(second["agentAAAA"])          # 已閂鎖：不再帶 rent_units
        self.assertEqual(second["agentBBBB"], 10_000)   # 另一代理自己觸發
        watch_rent.record_fired(SID, ["agentBBBB"], T0 + 1)
        row = json.loads(watch_rent.latch_path(SID).read_text(encoding="utf-8"))
        self.assertEqual(set(row["agents"]), {"agentAAAA", "agentBBBB"})
        self.assertTrue(all(row["agents"].values()))

    def test_at_ct_23_a_new_meter_in_a_new_process_still_respects_the_latch_file(self) -> None:
        _write_agent(self.tmp, "agentAAAA", [("a1", SONNET, 300_000)])
        watch_rent.record_fired(SID, ["agentAAAA"], T0)
        watch_rent._fired_in_process.clear()  # 模擬重掛（新行程）：只剩閂鎖檔
        self.assertIsNone(self._annotated(self._meter(), "agentAAAA")["agentAAAA"])

    def test_at_ct_23_corrupt_latch_never_raises_and_never_calls(self) -> None:
        _write_agent(self.tmp, "agentAAAA", [("a1", SONNET, 300_000)])
        path = watch_rent.latch_path(SID)
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")
        got, err = _stderr(self._annotated, self._meter(), "agentAAAA")
        self.assertIsNone(got["agentAAAA"])
        self.assertIn("讀不動", err)
        _stderr(watch_rent.record_fired, SID, ["agentAAAA"], T0)  # 不拋
        self.assertEqual(path.read_text(encoding="utf-8"), "{not json")

    def test_at_ct_23_unwritable_latch_does_not_raise_or_repeat(self) -> None:
        _write_agent(self.tmp, "agentAAAA", [("a1", SONNET, 300_000)])
        meter = self._meter()
        with mock.patch.object(Path, "write_text", side_effect=PermissionError("ro")):
            # `_write_agent` 已寫完；只有 record_fired 會走到被擋的 write_text
            _stderr(watch_rent.record_fired, SID, ["agentAAAA"], T0)
        self.assertIsNone(self._annotated(meter, "agentAAAA")["agentAAAA"])


class EventOrderTest(_Fence):
    """被測：`watch.ORDER`／`watch.decide` 的多事件先後。"""

    def test_at_ct_26_order_is_pinned(self) -> None:
        self.assertEqual(watch.ORDER, ("handed_over", "quota", "ci_red", "budget", "stall",
                                       "overrun", "rent", "resume", "keepwarm", "cap", "idle"))

    def _agents(self, *, budget: bool, stall: bool, overrun: bool, rent: bool) -> list[dict]:
        return [_row("b", ctx=700_000 if budget else 1000, rent=2_000_000 if rent else None,
                     last=T0 - (30 * MIN if stall else 0),
                     started=T0 - (200 * MIN if overrun else 0))]

    def test_at_ct_27_decide_returns_the_first_of_quota_budget_stall_overrun_rent(self) -> None:
        cfg = watch.Cfg(keepwarm_min=10**6)
        flags = dict(budget=True, stall=True, overrun=True, rent=True)
        for quota, want in (("額度牆", "quota"), (False, "budget")):
            self.assertEqual(watch.decide(self._agents(**flags), T0, T0, cfg, quota)[0], want)
        for drop, want in (("budget", "stall"), ("stall", "overrun"), ("overrun", "rent")):
            flags[drop] = False
            self.assertEqual(watch.decide(self._agents(**flags), T0, T0, cfg, False)[0], want)
        flags["rent"] = False
        self.assertIsNone(watch.decide(self._agents(**flags), T0, T0, cfg, False))

    def test_at_ct_27_quota_with_rent_alone_only_reports_quota(self) -> None:
        cfg = watch.Cfg(keepwarm_min=10**6)
        ag = self._agents(budget=False, stall=False, overrun=False, rent=True)
        self.assertEqual(watch.decide(ag, T0, T0, cfg, "額度牆")[0], "quota")
        self.assertEqual(watch.decide(ag, T0, T0, cfg, False)[0], "rent")

    def test_at_ct_28_rent_and_budget_predicates_do_not_read_quota(self) -> None:
        tree = ast.parse(Path(watch.__file__).read_text(encoding="utf-8"))
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for name in ("rent_found", "budget_found"):
            node = funcs[name]
            self.assertEqual([a.arg for a in node.args.args], ["agents", "cfg"])
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            names |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            self.assertFalse([x for x in names if "quota" in x.lower()], names)
        rent_src = Path(watch_rent.__file__).read_text(encoding="utf-8")
        imports = [ln for ln in rent_src.splitlines() if ln.startswith(("import ", "from "))]
        self.assertFalse([ln for ln in imports if "quota" in ln.lower()], imports)

    def test_ci_red_comes_after_quota_and_before_agent_events(self) -> None:
        """AC-CI-21h（OI-20261217-029）：main 紅叫醒主控——額度牆仍最先，代理類事件在後；處置列
        指向 `--board`。修前紅：`decide` 沒有 `ci_red` 參數、`ORDER` 無此事件。"""
        cfg = watch.Cfg(keepwarm_min=10**6)
        ag = self._agents(budget=True, stall=True, overrun=True, rent=True)
        red = "main 上的 workflow 已紅 ≥ 30 分"
        self.assertEqual(watch.decide(ag, T0, T0, cfg, "額度牆", ci_red=red)[0], "quota")
        self.assertEqual(watch.decide(ag, T0, T0, cfg, False, ci_red=red), ("ci_red", red))
        self.assertIsNone(watch.decide([], T0, T0, cfg, False, ci_red=None))
        self.assertIn("ci_wait.py --board", watch.DISPOSAL["ci_red"])


if __name__ == "__main__":
    unittest.main()
