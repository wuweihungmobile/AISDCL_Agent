"""`--replay-switch-boundary`：把 C 列（邊界成本換手）判準重放回主逐字稿母體，並出 M-SW1～M-SW5。

判準單一家（REQ-AS-02／REQ-CTL-42 同款）：累積器步進用 `premium._step`、參數用 `costmodel`、
決策用 `switchplan.decide`——本檔只負責把逐字稿走成「回合序列」、追蹤在飛代理、挑邊界、彙整，
不複製任何門檻。輸入是 schema v2 快照（`popv2`）：不含內容，所以在飛代理只能靠
`tools`／`queue_op`／`attachment_type` 欄位追蹤（`fgblock.agent_flights`）。

邊界種類（`--boundary`，逗號分隔，各自獨立重放）：
- `round`：每個回合結尾都算邊界，且不看在飛代理（理論上界：到期即換）；
- `safe`：每個回合結尾、且當下無在飛背景代理（對應 hook 的 D2 安全邊界）；
- `human`：只在「下一筆是真人提示」的回合結尾、且無在飛代理（人剛好在等你的時刻）。
"""
from __future__ import annotations

from datetime import datetime
from statistics import median

import transcript_activity as ta

from lib.sessionctl import costmodel, premium
from lib.sessionctl.switchplan import Action, Inputs, decide

from . import fgblock, popv2
from . import sections_ctl as sc
from . import supervision as sv

KINDS = ("human", "safe", "round")
DUE_WINDOW_MIN = 30.0  # M-SW1：到期後這麼久內要換手
MECHANICAL_ORIGINS = ("dispatch", "stop_fallback")  # 新機制 spawn 痕跡的 origin 值
MECHANICAL_KINDS = ("forward", "park", "seal_gate")  # `trigger_sources` 的機械類


def c_row_due_median(mains: list[dict]) -> tuple[float | None, int]:
    """`--agent-rent-metrics` 觀察期判讀用：主控 turn 級母體（`{turns:[…]}`，快照或即時皆可）逐回合
    以 `premium._step` 累積、`costmodel.boundary_due` 判到期；回（到期上下文中位, 到期數）。
    壓縮回合歸零；回合帶 `model` 才有依模型的讀價（舊快照缺欄 ⇒ 0.1）。"""
    step, due = costmodel.steady_ctx({}), []
    for main in mains:
        acc, prev = 0.0, None
        for turn in main["turns"]:
            if not turn.get("ts_first"):
                continue
            if turn.get("cause") == "compaction":
                acc, prev = 0.0, None
            c = turn["inp"] + turn["cc"] + turn["cr"]
            acc, prev, _ = premium._step(acc, prev, 0, c, step, turn.get("model"))  # noqa: SLF001
            if costmodel.boundary_due(acc, c, {}):
                due.append(c)
                break
    return (median(due) if due else None), len(due)


def _ctx(use: dict) -> int:
    keys = ("input", "cache_creation", "cache_read")
    return sum(int(use.get(k, 0)) for k in keys)


def turns_of(records: list[dict]) -> list[dict]:
    """主執行緒回合序列（`message.id` 去重、同 id 取最大 ctx，同 `premium._feed`）；
    `{"reset": True}` 項＝壓縮邊界。每個回合帶 `i`（最後一筆記錄索引）、`human_after`。"""
    items: list[dict] = []
    cur, seen, noid = None, set(), 0
    for i, rec in enumerate(records):
        if rec["type"] == "system" and rec.get("compact_boundary"):
            cur = _flush(items, cur)
            items.append({"reset": True, "i": i})
            continue
        if (rec["type"] != "assistant" or rec.get("sidechain") or rec.get("synthetic")
                or not rec.get("usage")):
            if rec.get("human_prompt") and cur is not None:
                cur["human_after"] = True  # 最近一個回合之後、下一個回合之前出現真人提示
            continue
        mid = rec.get("msg_id")
        if not mid:
            noid += 1
            mid = f"noid-{noid}"
        ctx = _ctx(rec["usage"])
        if cur is not None and cur["id"] == mid:
            cur["ctx"], cur["i"] = max(cur["ctx"], ctx), i
        elif mid not in seen:
            cur = _flush(items, cur)
            seen.add(mid)
            cur = {"id": mid, "ctx": ctx, "i": i, "human_after": False,
                   "model": rec.get("model")}
    _flush(items, cur)
    return items


def _flush(items: list[dict], cur: dict | None) -> None:
    if cur is not None:
        items.append(cur)
    return None


def _inputs(a: float, ctx: int, agents: int, hard: int, env: dict) -> Inputs:
    return Inputs(premium=a, ctx=ctx, hard=hard, agents=agents, boundary_mode="auto", env=env)


def replay_session(sid: str, records: list[dict], light: list[dict], kind: str, env: dict,
                   hard: int) -> dict:
    """一個 session 的重放：回到期點、換手點（第一個 `SWITCH_NOW boundary`）與現行機制（只有硬線）
    的換手點。換手後的新 session 不續模擬（C 列只問「第一次該換」）。"""
    step, flights = costmodel.steady_ctx(env), fgblock.agent_flights(light)
    a, prev, row = 0.0, None, {"sid": sid, "turns": 0, "due": None, "switch": None, "hard": None}
    for item in turns_of(records):
        if item.get("reset"):
            a, prev = 0.0, None
            continue
        a, prev, _ = premium._step(a, prev, 0, item["ctx"], step, item.get("model"))  # noqa: SLF001, E501
        row["turns"] += 1
        t, ctx = light[item["i"]]["t"], item["ctx"]
        inflight = len(fgblock.inflight_at(flights, t))
        old = decide(Inputs(ctx=ctx, hard=hard, env=env))  # 現行機制：沒有 premium，只剩硬線
        if row["hard"] is None and old.reason.startswith("hard"):
            row["hard"] = {"t": t, "ctx": ctx}
        if row["due"] is None and costmodel.boundary_due(a, ctx, env):
            row["due"] = {"t": t, "ctx": ctx, "A": round(a, 1), "agents": inflight}
        eligible = kind == "round" or (kind == "safe" or item["human_after"]) and inflight == 0
        if row["switch"] is None and eligible and row["due"] is not None:
            got = decide(_inputs(a, ctx, 0 if kind == "round" else inflight, hard, env))
            if got.action == Action.SWITCH_NOW and got.reason.startswith("boundary"):
                row["switch"] = {"t": t, "ctx": ctx, "A": round(a, 1)}
    return row


def _spawns(traces: list[dict]) -> list[dict]:
    return [r for r in traces
            if r.get("event") == fgblock.EV_SESSION_SPAWNED and r.get("ok") is True]


def _epoch(raw) -> float | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def m_sw3(traces: list[dict]) -> dict:
    """機械觸發占比：觸發源分類單一家＝`sections_ctl.trigger_sources`（forward／park／
    seal_gate 算機械；advise／manual 不算）；新機制 spawn 另帶 `origin` 直接算機械。"""
    rows = [dict(r, _at=_epoch(r.get("at"))) for r in traces]
    by_kind = sc.trigger_sources(rows)
    new = sum(1 for r in _spawns(traces) if r.get("origin") in MECHANICAL_ORIGINS)
    spawns = len(_spawns(traces))
    mech = sum(n for k, n in by_kind.items() if k in MECHANICAL_KINDS) + new
    return {"spawns": spawns, "mechanical": mech, "by_kind": by_kind,
            "share": round(mech / spawns, 3) if spawns else None}


def m_sw4(sessions: list[dict], traces: list[dict]) -> dict:
    """雙駕駛：spawn 後舊 sid 仍有主控的非唯讀工具呼叫（上界：快照無指令字串，扣不掉監督呼叫）。"""
    by_sid = {s["sid"]: s for s in sessions}
    hits = []
    for row in _spawns(traces):
        at, old = _epoch(row.get("at")), by_sid.get(str(row.get("sid")))
        if at is None or old is None:
            continue
        late = sum(1 for r in old["recs"] if r["type"] == "assistant" and r["t"] > at
                   and any(n not in ta.READ_ONLY_TOOLS for n in r.get("tools", ())))
        if late:
            hits.append({"sid": old["sid"][:8], "calls": late})
    return {"spawns": len(_spawns(traces)), "double_driver": len(hits), "items": hits}


def run_kind(pop: dict, kind: str, q: float, traces: list[dict]) -> dict:
    env = {costmodel.BOUNDARY_Q_KEY: f"{q:g}"}
    hard = sv.hard_line()
    light = {s["sid"]: s for s in popv2.light_sessions(pop)}
    rows = [replay_session(s["sid"], s["records"], light[s["sid"]]["recs"], kind, env, hard)
            for s in pop["sessions"]]
    packs = {}
    for p in pop["ctl"].get("sv_packs", ()):
        if p.get("built_at") is not None:
            packs[p["sid"]] = min(p["built_at"], packs.get(p["sid"], p["built_at"]))
    for row in rows:
        row["pack_at"] = packs.get(row["sid"])
        due = row["due"]
        row["due_before_pack"] = (None if due is None or row["pack_at"] is None
                                  else due["t"] < row["pack_at"])
    due_rows = [r for r in rows if r["due"]]
    plain = [r for r in due_rows if r["due"]["agents"] == 0]  # 到期當下有在飛代理者扣除（REQ）
    quick = [r for r in plain
             if r["switch"] and r["switch"]["t"] - r["due"]["t"] <= DUE_WINDOW_MIN * 60]
    extra = [r["switch"]["A"] - r["due"]["A"] for r in due_rows if r["switch"]]
    r_total = costmodel.boundary_total(env)
    return {"kind": kind, "q": q, "R": r_total, "B": costmodel.steady_ctx(env), "hard_line": hard,
            "sessions": len(rows), "hard_switches": sum(1 for r in rows if r["hard"]),
            "due": len(due_rows), "switched": sum(1 for r in due_rows if r["switch"]),
            "rows": [r for r in rows if r["due"] or r["hard"]],
            "m_sw1": {"eligible": len(plain), "within_30min": len(quick),
                      "rate": round(len(quick) / len(plain), 3) if plain else None,
                      "deducted_inflight": len(due_rows) - len(plain)},
            "m_sw2": {"n": len(extra), "median": round(median(extra), 1) if extra else None,
                      "limit_half_R": r_total * 0.5},
            "m_sw3": m_sw3(traces), "m_sw4": m_sw4(list(light.values()), traces),
            "m_sw5": {"note": "快照不含檔案路徑與提示文字：第一小時讀舊逐字稿請看即時模式的 "
                              "M-C2′（--switch-metrics --base）；`留：` 占比量不到"}}


def _stamp(t: float | None) -> str:
    if t is None:
        return "—"
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def print_kind(got: dict) -> None:
    print(f"== 邊界換手重放（--boundary {got['kind']}；q_b={got['q']:g}、R={got['R']:,.0f}、"
          f"B={got['B']:,.0f}、硬線={got['hard_line']:,}）==")
    print(f"   母體主控 session {got['sessions']} 支；現行機制（只有硬線）換手 "
          f"{got['hard_switches']} 次；"
          f"C 到期 {got['due']} 支、重放換手 {got['switched']} 支")
    for r in got["rows"]:
        due, sw = r["due"], r["switch"]
        line = f"   {r['sid'][:8]} 回合 {r['turns']}"
        if due:
            line += (f"｜首次到期 {_stamp(due['t'])} ctx={due['ctx']:,} A={due['A']:,.0f} "
                     f"在飛 {due['agents']}")
        line += f"｜換手點 {_stamp(sw['t'])} ctx={sw['ctx']:,}" if sw else "｜未換手"
        if r["due_before_pack"] is not None:
            line += f"｜到期早於交接包 {_stamp(r['pack_at'])}：{r['due_before_pack']}"
        print(line)
    m1, m2, m3, m4 = got["m_sw1"], got["m_sw2"], got["m_sw3"], got["m_sw4"]
    print(f"   M-SW1 到期後 {DUE_WINDOW_MIN:g} 分內換手：{m1['within_30min']}／{m1['eligible']}"
          f"（比例 {m1['rate']}；扣到期當下有在飛代理 {m1['deducted_inflight']} 支；目標 ≥80%）")
    print(f"   M-SW2 到期後到換手前多付溢價：n={m2['n']} 中位 {m2['median']}（上限 0.5·R="
          f"{m2['limit_half_R']:,.0f}）")
    print(f"   M-SW3 機械觸發占比：{m3['mechanical']}／{m3['spawns']}（{m3['share']}；"
          f"{m3['by_kind']}；目標 ≥80%）")
    print(f"   M-SW4 雙駕駛（上界）：{m4['double_driver']}／{m4['spawns']} 次 spawn；"
          f"{m4['items'] or '無'}")
    print(f"   M-SW5 {got['m_sw5']['note']}")
