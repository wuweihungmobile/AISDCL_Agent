"""`--agent-rent-metrics`：子代理租金量測 M-CT1～M-CT5、`COEFF` 行與觀察期判讀（TCS-CtxThreshold
REQ-CT-10／15；ADR-XPLAT-004 §2.24.1／§2.24.5）。量測探針，不接任何閘門 rc。

判準全取單一家：讀價 `lib.claude_price_weights`、租金參數（S_sub／R_sub／q_sub、硬線）取
`quota_policy_env.ENV_SPEC` 出廠值，本檔不寫任何讀價字面、也不 import sessionctl（套件越界基線不
加列；要 sessionctl 判準的主控 C 列到期放在 `boundary_replay.c_row_due_median`）。母體＝子代理
逐字稿（`reader.collect`），每支萃取成一列（不含對話內容）；可存成凍結快照
（`--dump-agent-population`）並以 `--agent-population` 重放（CI 形態）。

名詞（與 ADR 表同口徑）：越線＝峰值 ≥ X（X＝舊固定線 200,000）；越線後剩餘呼叫＝越線那次呼叫之後
的呼叫數；M-CT4 換新划算＝`剩餘呼叫 × rc × (X − S1) > R`（每次呼叫省 `rc·(X−S1)`，一次付 R）。
"""
from __future__ import annotations

import json
import math
import re
import statistics
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from lib.claude_price_weights import SYNTHETIC_MODEL, price_tier, read_weight, write_weight

from . import boundary_replay
from .annotate import ctx as turn_ctx
from .annotate import units
from .reader import W_IN, W_OUT, collect

SCHEMA = "autosdd.wastecensus.agent_population/1"
X_OLD = 200_000          # 舊固定線（ADR (c)(d) 的重放線）
S1 = 100_000             # 接手後工作上下文（ADR (d)：今天接手代理 102,770）
R_GRID = (500_000, 150_000)   # M-CT4 的 R（上界取實測真實接手、下界取純開場）
RC_GRID = (0.05, 0.1)
MIN_BURN_INTERVALS = 8   # M-CT5 區間數下限，不足印「資料不足」
M_K6_MANUAL_BASELINE = 20 / 22   # ADR §2.24.1 (e)：14 天換手 22 次中手動 20 次
_TAKEOVER_RE = re.compile(r"接手|接棒|接續|takeover|\bHB\b", re.IGNORECASE)
_HARD_KEY = "AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS"
_STEADY_KEY = "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS"
_REBUILD_KEY = "AUTOSDD_WATCH_AGENT_REBUILD_UNITS"
_Q_KEY = "AUTOSDD_WATCH_AGENT_Q"


def _factory(name: str) -> float:
    """出廠值（`quota_policy_env.ENV_SPEC` 單一家；普查量的是出廠判準，不吃當下 env）。"""
    import quota_policy_env  # noqa: PLC0415 — lazy：純資料模組

    return float(next(s.default for s in quota_policy_env.ENV_SPEC if s.name == name))


def _hard_line() -> int:
    return int(_factory(_HARD_KEY))


def _rent_threshold() -> float:
    """`R_sub·(1+q_sub)`（同 `costmodel.sub_rebuild_total` 的出廠值）。"""
    return _factory(_REBUILD_KEY) * (1 + _factory(_Q_KEY))


def _pick(values: list[float], frac: float):
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[min(len(ordered) - 1, max(0, math.ceil(frac * len(ordered)) - 1))]


# ───────────────────────────────────────────────────────────── 母體（逐字稿 → 每支代理一列）
def _fate(meta: dict, status_by_tool: dict[str, str]) -> str:
    status = status_by_tool.get(str(meta.get("toolUseId") or ""))
    if status in ("killed", "completed"):
        return status
    return "completed" if meta.get("finished") is True else "unknown"


def _agent_row(sid: str, path: Path, thread: dict, status_by_tool: dict[str, str],
               hard: int) -> dict | None:
    turns = [t for t in thread["turns"] if t["ts_first"]]
    if not turns:
        return None
    meta = thread.get("meta") or {}
    ctxs = [turn_ctx(t) for t in turns]
    steady = _factory(_STEADY_KEY)
    pairs = list(zip(turns, ctxs, strict=True))
    rent = sum(read_weight(t.get("model"), c) * (c - steady) for t, c in pairs if c > steady)

    def after(line: int):
        hit = next((i for i, c in enumerate(ctxs) if c >= line), None)
        return None if hit is None else len(ctxs) - 1 - hit

    models = Counter(t.get("model") or "" for t in turns)
    rebuild, paid = None, 0.0
    for t, c in zip(turns, ctxs, strict=True):
        paid += units(t)
        if c >= S1:
            rebuild = paid
            break
    return {
        "sid": sid, "agent": path.stem.removeprefix("agent-"),
        "model": models.most_common(1)[0][0] or None, "calls": len(turns), "peak": max(ctxs),
        "after_x": after(X_OLD), "after_hard": after(hard), "outcome": _fate(meta, status_by_tool),
        "units": round(sum(units(t) for t in turns), 1), "rent_units": round(rent, 1),
        "autocompact": any(t.get("cause") == "compaction" for t in turns),
        "takeover": bool(_TAKEOVER_RE.search(str(meta.get("description") or ""))),
        "rebuild_units": None if rebuild is None else round(rebuild, 1),
    }


def load_population(base: Path, since_days: float) -> dict:
    """讀逐字稿 ⇒ `{schema, agents:[列], models:{模型: 最大觀測上下文}, turns:[…]}`；
    `turns`（M-CT5 用）不進快照。"""
    data = collect(base, since_days, None)
    status: dict[str, str] = {}
    for group in (data["main"], data["sub"]):
        for _sid, _path, thread in group:
            for note in thread.get("notifs") or []:
                if note.get("tool_use_id") and note.get("status"):
                    status[note["tool_use_id"]] = note["status"]
    hard = _hard_line()
    agents = [row for sid, path, thread in data["sub"]
              if (row := _agent_row(sid, path, thread, status, hard))]
    models: dict[str, int] = {}
    turns = []
    for group in (data["main"], data["sub"]):
        for _sid, _path, thread in group:
            for t in thread["turns"]:
                if t["ts_first"] and t.get("model"):
                    models[t["model"]] = max(models.get(t["model"], 0), turn_ctx(t))
                    turns.append(t)
    return {"schema": SCHEMA, "since_days": since_days, "hard": hard, "x_old": X_OLD,
            "agents": agents, "models": models, "turns": turns}


def write_population(pop: dict, path: Path) -> None:
    body = {k: v for k, v in pop.items() if k != "turns"}
    path.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8",
                    newline="\n")


def read_population(path: Path) -> dict:
    pop = json.loads(path.read_text(encoding="utf-8"))
    if pop.get("schema") != SCHEMA:
        raise ValueError(f"子代理母體快照 schema 不符：{pop.get('schema')!r}（要 {SCHEMA}）")
    pop["turns"] = []
    return pop


# ───────────────────────────────────────────────────────────── M-CT1～M-CT4
def metrics(pop: dict, x: int = X_OLD, s1: int = S1) -> dict:
    agents = pop["agents"]
    hard = pop.get("hard") or _hard_line()
    rent_thr = _rent_threshold()
    crossed = [a for a in agents if a["after_x"] is not None]
    fates = Counter(a["outcome"] for a in crossed)
    killed = [a for a in agents if a["outcome"] == "killed"]
    hard_stops = [a for a in agents if a["after_hard"] is not None]
    woke = [a for a in agents if a["rent_units"] >= rent_thr]
    woke_killed = [a for a in woke if a["outcome"] == "killed" and a not in hard_stops]
    after = [a["after_x"] for a in crossed]
    ct4 = []
    for rc in RC_GRID:
        for r in R_GRID:
            per = rc * (x - s1)
            ct4.append({"rc": rc, "R": r, "breakeven": r / per,
                        "gain": sum(1 for n in after if n * per > r), "n": len(after),
                        "net": round(sum(n * per - r for n in after))})
    takeovers = [a["rebuild_units"] for a in agents if a["takeover"] and a["rebuild_units"]]
    return {
        "agents": len(agents), "x": x, "s1": s1, "hard": hard, "rent_threshold": rent_thr,
        "ct1_old": {"crossed": len(crossed), "killed": fates["killed"],
                    "completed": fates["completed"], "unknown": fates["unknown"],
                    "paid_killed_crossed": round(sum(a["units"] for a in crossed
                                                     if a["outcome"] == "killed")),
                    "killed_all": len(killed),
                    "paid_killed_all": round(sum(a["units"] for a in killed))},
        "ct1_new": {"hard_stops": len(hard_stops),
                    "hard_paid": round(sum(a["units"] for a in hard_stops)),
                    "rent_wakes": len(woke), "rent_then_killed": len(woke_killed),
                    "value": len(hard_stops) + len(woke_killed)},
        "ct2": {"n": len(takeovers), "median": statistics.median(takeovers) if takeovers else None,
                "p75": _pick(takeovers, 0.75), "max": max(takeovers) if takeovers else None},
        "ct3": {"n": len(after), "median": statistics.median(after) if after else None,
                "p75": _pick(after, 0.75), "max": max(after) if after else None},
        "ct4": ct4,
        "completion_rate": (fates["completed"] / len(crossed)) if crossed else None,
        "sub_autocompact": sum(1 for a in agents if a.get("autocompact")),
    }


# ───────────────────────────────────────────────────────────── M-CT5：額度權重回歸
def _burn_points(burn: list[dict]) -> list[tuple[float, float]]:
    pts = []
    for row in burn:
        pct = (row.get("pct") or {}).get("five_hour") if isinstance(row.get("pct"), dict) else None
        try:
            when = datetime.fromisoformat(str(row.get("ts"))).timestamp()
        except ValueError:
            continue
        if type(pct) in (int, float):
            pts.append((when, float(pct)))
    return sorted(pts)


def _split_units(turn: dict) -> tuple[float, float]:
    """回合的（非讀取單位, 讀取 token 數 × tier 乘數）：讀價係數待擬合，所以拆成兩個自變量。"""
    cc1, cc5 = turn["cc1"], turn["cc5"]
    rest = max(0, turn["cc"] - cc1 - cc5)
    write = (cc1 * write_weight(turn.get("model"), turn_ctx(turn), "1h")
             + (cc5 + rest) * write_weight(turn.get("model"), turn_ctx(turn), "5m"))
    return (turn["inp"] * W_IN + turn["out"] * W_OUT + write,
            turn["cr"] * price_tier(turn.get("model"), turn_ctx(turn)))


def _r2(ys: list[float], us: list[float]) -> float:
    """過原點單變量擬合的未中心化 R²（y ≈ k·u）。"""
    den = sum(u * u for u in us)
    if not den:
        return 0.0
    k = sum(y * u for y, u in zip(ys, us, strict=True)) / den
    tot = sum(y * y for y in ys)
    return 1.0 - sum((y - k * u) ** 2 for y, u in zip(ys, us, strict=True)) / tot if tot else 0.0


def quota_weight_fit(burn: list[dict], turns: list[dict], min_n: int = MIN_BURN_INTERVALS) -> dict:
    """M-CT5：`quota_burn.jsonl` 相鄰兩讀數的五小時百分比增量 y，對同區間（含終點）的加權單位
    `nonread + rc·read` 做過原點擬合，比較 rc＝0.05 與 0.1 的 R²，並由雙變量最小平方解出
    有效讀價 `rc_fit`。百分比下降（視窗重置）與跨度 > 3 小時的區間略過；區間數 < `min_n` ⇒ `n`
    照實回報、`leans` 為 None（呼叫端印「資料不足」）。"""
    pts = _burn_points(burn)
    parts = sorted((t["ts_first"], *_split_units(t)) for t in turns if t.get("ts_first"))
    ys, nonread, reads = [], [], []
    for (t0, p0), (t1, p1) in zip(pts, pts[1:], strict=False):
        if not (0 < t1 - t0 <= 3 * 3600) or p1 < p0:
            continue
        inside = [(a, b) for ts, a, b in parts if t0 < ts <= t1]
        if not inside:
            continue
        ys.append(p1 - p0)
        nonread.append(sum(a for a, _ in inside))
        reads.append(sum(b for _, b in inside))
    out = {"n": len(ys), "min_n": min_n, "leans": None, "r2": {}, "rc_fit": None}
    if len(ys) < min_n:
        return out
    out["r2"] = {rc: _r2(ys, [a + rc * b for a, b in zip(nonread, reads, strict=True)])
                 for rc in RC_GRID}
    out["leans"] = max(RC_GRID, key=lambda rc: out["r2"][rc])
    saa = sum(a * a for a in nonread)
    sbb = sum(b * b for b in reads)
    sab = sum(a * b for a, b in zip(nonread, reads, strict=True))
    det = saa * sbb - sab * sab
    if det:
        ca = (sum(y * a for y, a in zip(ys, nonread, strict=True)) * sbb
              - sum(y * b for y, b in zip(ys, reads, strict=True)) * sab) / det
        cb = (saa * sum(y * b for y, b in zip(ys, reads, strict=True))
              - sab * sum(y * a for y, a in zip(ys, nonread, strict=True))) / det
        if ca > 0:
            out["rc_fit"] = cb / ca
    return out


# ───────────────────────────────────────────────────────────── COEFF 行
def coeff_lines(models: dict[str, int]) -> list[str]:
    """每個見到的模型一行：該模型最大觀測上下文下的讀價／寫價／tier（量不到模型名的不出行）。"""
    out = []
    for model, peak in sorted(models.items()):
        if not str(model).strip() or model == SYNTHETIC_MODEL:
            continue
        out.append(f"COEFF model={model} rc={read_weight(model, peak):g} "
                   f"wc5={write_weight(model, peak, '5m'):g} "
                   f"wc1={write_weight(model, peak, '1h'):g} "
                   f"tier={price_tier(model, peak)} at_ctx={peak}")
    return out


# ───────────────────────────────────────────────────────────── 額度趨勢（REQ-CT-15 末項）
def _half_burn(rows: list[tuple[float, str, float]], lo: float, hi: float) -> float | None:
    """`[lo, hi)` 內同一長窗（同軸、同 reset 整點）相鄰讀數的正向增量總和（pp）；無相鄰對 ⇒ None。
    reset 換窗時水位歸零，故只在「同一窗」內取差，且負增量（換窗／雜訊）不計。"""
    total, pairs, prev = 0.0, 0, {}
    for ts, key, pct in rows:
        if not lo <= ts < hi:
            continue
        if key in prev:
            total, pairs = total + max(0.0, pct - prev[key]), pairs + 1
        prev[key] = pct
    return total if pairs else None


def quota_trend_ok(burn: list[dict], halt_dir: Path, since_days: float,
                   now: float | None = None) -> bool | None:
    """額度趨勢「不升」判讀：觀察窗切前後兩半，後半 ≤ 前半 ⇒ True。兩項都要成立——
    (1) 五小時窗撞牆（`halt_*.json` 標記；NODISPATCH 擋派工的持久痕跡，與 `pace_metrics.m_p1` 同源）
    件數；(2) 長窗（週）軸燒量＝同窗相鄰讀數的正向增量和。WHY 不直接數 NODISPATCH：該判決只印在
    watch／quota 輸出，沒有落檔；撞牆標記是它的持久後果。燒量任一半量不到（落款不足）⇒ None
    （「未量」，不當未達也不單獨觸發 reopen）；不拋。"""
    import quota_pace  # noqa: PLC0415 — lazy：與 pace_metrics 同源的窗長文法

    from . import pace_metrics as pm  # noqa: PLC0415 — lazy

    now =time.time() if now is None else now
    floor, mid = now - since_days * 86400, now - since_days * 43200
    halts = [0, 0]
    try:
        paths = sorted(halt_dir.glob("halt_*.json")) if halt_dir.is_dir() else []
    except OSError:
        paths = []
    for path in paths:
        try:
            marker = json.loads(path.read_text(encoding="utf-8"))
            at = pm.epoch(marker["at"])
            win = quota_pace.window_minutes(str(marker.get("binding")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if at is not None and floor <= at <= now and win == 300.0:
            halts[0 if at < mid else 1] += 1
    rows: list[tuple[float, str, float]] = []
    for row in burn:
        pcts, resets, ts = row.get("pct") or {}, row.get("resets_at") or {}, pm.epoch(row.get("ts"))
        for kind, raw in (resets.items() if isinstance(resets, dict) else ()):
            win, key = quota_pace.window_minutes(kind), pm.hour_key(raw)
            if (ts is not None and floor <= ts <= now and win is not None
                    and win >= pm.WEEK_MINUTES and key is not None
                    and isinstance(pcts.get(kind), (int, float))):
                rows.append((ts, f"{kind}@{key}", float(pcts[kind])))
    rows.sort()
    first, second = _half_burn(rows, floor, mid), _half_burn(rows, mid, now + 1)
    if first is None or second is None:
        return None
    return halts[1] <= halts[0] and second <= first


# ───────────────────────────────────────────────────────────── 觀察期判讀（REQ-CT-15）
def observe(m: dict) -> tuple[str, list[str]]:
    """`CT_OBSERVE_VERDICT`：只判讀、不接任何閘。`m` 的鍵缺席或值 None ＝「未量」
    （不算未達、也不單獨觸發 reopen）。回 `(ok｜reopen, 逐項行)`。"""
    goals = (
        ("M-CT1 硬線停 ≤ 1", m.get("m_ct1"), lambda v: v <= 1, "{:g}"),
        ("子代理越 20 萬完成率 ≥ 95%", m.get("completion_rate"), lambda v: v >= 0.95, "{:.1%}"),
        ("主控 C 列到期中位 ≥ 450,000", m.get("c_median"), lambda v: v >= 450_000, "{:,.0f}"),
        ("M-K6 手動換手占比不升", m.get("manual_share"),
         lambda v: v <= M_K6_MANUAL_BASELINE + 1e-9, "{:.1%}"),
        ("額度 NODISPATCH 次數與週額度斜率不升", m.get("quota_trend_ok"), lambda v: bool(v), "{}"),
    )
    triggers = (
        ("M-CT5 顯示額度權重 ≥ 0.1", m.get("quota_leans"), lambda v: v >= 0.1, "{:g}"),
        ("子代理在硬線前被 harness autocompact", m.get("sub_autocompact"), lambda v: v > 0, "{:g}"),
        ("越線代理 QA 退件率顯著高於未越線者", m.get("qa_reject_gap"), lambda v: bool(v), "{}"),
    )
    lines, failed = [], False
    for name, value, ok, fmt in goals:
        if value is None:
            lines.append(f"   [未量] {name}")
            continue
        met = ok(value)
        failed = failed or not met
        lines.append(f"   [{'達標' if met else '未達'}] {name}：{fmt.format(value)}")
    for name, value, hit, fmt in triggers:
        if value is None:
            lines.append(f"   [未量] reopen 條件：{name}")
            continue
        fired = hit(value)
        failed = failed or fired
        tag = "觸發" if fired else "未觸發"
        lines.append(f"   [{tag}] reopen 條件：{name}：{fmt.format(value)}")
    return ("reopen" if failed else "ok"), lines


# ───────────────────────────────────────────────────────────── 輸出
def _fmt(x, spec: str = ",.0f") -> str:
    return "—" if x is None else format(x, spec)


def print_metrics(m: dict, since_days: float) -> None:
    o, n = m["ct1_old"], m["ct1_new"]
    print(f"\n== 子代理租金量測 M-CT1～M-CT5（近 {since_days:g} 天；"
          f"母體：子代理 {m['agents']} 支）==")
    print(f"   M-CT1 舊線（≥{m['x']:,}）：越線 {o['crossed']} 支；被停 {o['killed']}／完成 "
          f"{o['completed']}／不明 {o['unknown']}；越線被停已付 {o['paid_killed_crossed']:,} 單位"
          f"（全部被停 {o['killed_all']} 支／{o['paid_killed_all']:,} 單位）")
    print(f"   M-CT1′ 新判準重放（硬線 {m['hard']:,}＋rent 門檻 {m['rent_threshold']:,.0f}）："
          f"硬線停 {n['hard_stops']} 支／{n['hard_paid']:,} 單位；"
          f"rent 叫醒 {n['rent_wakes']} 支（叫醒後被停 "
          f"{n['rent_then_killed']}）；M-CT1（新）＝{n['value']}")
    c2 = m["ct2"]
    print("   M-CT2 接手代理重建成本 R_sub（描述指向接手；開場到上下文 "
          f"≥{m['s1']:,} 已付單位）：" + (f"n={c2['n']} 中位 {c2['median']:,.0f} "
                                        f"p75 {c2['p75']:,.0f} "
                                        f"max {c2['max']:,.0f}" if c2["n"] else "資料不足"))
    c3 = m["ct3"]
    print(f"   M-CT3 越線後剩餘呼叫：n={c3['n']} 中位 {_fmt(c3['median'], 'g')} p75 "
          f"{_fmt(c3['p75'], 'g')} max {_fmt(c3['max'], 'g')}")
    print(f"   M-CT4 重放表（X={m['x']:,}、S1={m['s1']:,}；省＝剩餘呼叫×rc×(X−S1)，付＝R）：")
    for r in m["ct4"]:
        print(f"        rc={r['rc']:g} R={r['R']:,} 打平 {r['breakeven']:.0f} 次｜划算 "
              f"{r['gain']}／{r['n']}｜淨省 {r['net']:,}")


def print_quota_fit(fit: dict | None) -> None:
    if fit is None:
        print("   M-CT5 額度權重回歸：資料不足（快照不含逐回合用量；改讀逐字稿重跑）")
    elif fit["leans"] is None:
        print(f"   M-CT5 額度權重回歸：資料不足（區間 n={fit['n']} < {fit['min_n']}）")
    else:
        r2 = fit["r2"]
        rc = "—" if fit["rc_fit"] is None else f"{fit['rc_fit']:.3f}"
        print(f"   M-CT5 額度權重回歸：區間 n={fit['n']}｜R² rc=0.05 {r2[0.05]:.4f}／rc=0.1 "
              f"{r2[0.1]:.4f}｜偏向 rc={fit['leans']:g}｜有效讀價 rc_fit={rc}")


def _manual_share(body: dict | None) -> float | None:
    trig = (((body or {}).get("ctl") or {}).get("m_c4") or {}).get("triggers")
    if not isinstance(trig, dict) or not sum(trig.values()):
        return None
    return trig.get("manual", 0) / sum(trig.values())


def burn_path_of(args, trace_file: Path) -> Path:
    return Path(args.burn_file) if args.burn_file else trace_file.parent / "quota_burn.jsonl"


def run(args, base: Path, trace_file: Path) -> int:
    """`--agent-rent-metrics` 本體（併 `--switch-metrics` 時先跑它、取 M-K6 與主控母體）。"""
    sink: dict = {}
    if args.switch_metrics:
        from . import keep_load  # noqa: PLC0415 — lazy

        if (rc := keep_load.run(args, base, trace_file, sink=sink)) != 0:
            return rc
    try:
        pop = (read_population(Path(args.agent_population)) if args.agent_population
               else load_population(base, args.since_days))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    m = metrics(pop)
    print_metrics(m, args.since_days)
    fit = None
    if pop["turns"]:
        burn_path = burn_path_of(args, trace_file)
        burn = []
        try:
            raw = burn_path.read_text(encoding="utf-8").splitlines()
            burn = [json.loads(x) for x in raw if x.strip()]
        except (OSError, ValueError):
            pass
        fit = quota_weight_fit(burn, pop["turns"])
    print_quota_fit(fit)
    for line in coeff_lines(pop["models"]):
        print(line)
    if args.dump_agent_population:
        write_population(pop, Path(args.dump_agent_population))
        print(f"子代理母體快照已寫：{args.dump_agent_population}")
    halt_dir = (Path(args.halt_dir) if getattr(args, "halt_dir", None) else trace_file.parent)
    try:
        from .pace_metrics import load_jsonl  # noqa: PLC0415 — lazy

        trend = quota_trend_ok(load_jsonl(burn_path_of(args, trace_file)), halt_dir,
                               args.since_days)
    except Exception:  # noqa: BLE001 — 量測探針：判讀失敗＝未量，不拋
        trend = None
    mains = (sink.get("pop") or {}).get("main")
    c_med, c_n = boundary_replay.c_row_due_median(mains) if mains else (None, 0)
    verdict, lines = observe({
        "m_ct1": m["ct1_new"]["value"], "completion_rate": m["completion_rate"],
        "c_median": (math.inf if mains and c_n == 0 else c_med),
        "manual_share": _manual_share(sink.get("body")),
        "quota_trend_ok": trend,
        "quota_leans": None if fit is None else fit["leans"],
        "sub_autocompact": m["sub_autocompact"]})
    c_note = f"主控 C 列到期 {c_n} 支" if mains else "主控 C 列未量：加 --switch-metrics"
    print(f"\n== 觀察期判讀（R-4.5.15-7；只判讀、不接任何閘；{c_note}）==")
    print("\n".join(lines))
    print(f"CT_OBSERVE_VERDICT={verdict}")
    if args.out:
        Path(args.out).write_text(json.dumps({"kind": "agent_rent", "metrics": m, "quota_fit": fit,
                                              "verdict": verdict}, ensure_ascii=False, default=str)
                                  + "\n", encoding="utf-8", newline="\n")
    return 0
