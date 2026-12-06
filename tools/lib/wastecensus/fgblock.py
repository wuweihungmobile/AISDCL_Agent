"""監督量測的逐字稿判準：背景工作起訖、watch 憑證、M-W5 前景阻塞、M-W6 轉場（ADR §2.21 D3）。

WHY：2026-11-20 sid 4a45bc75 主控卡在 AskUserQuestion 418.9 分鐘、三支背景代理交卷全進佇列叫不醒它；
舊 M-W1 量不到這種「主控被前景工具卡住」，而且把 107 筆背景 shell 事件當成「子代理沒人管」。
本檔全是純函式，輸入是 `supervision_load.light` 縮出的記錄（`calls`／`result_ids`／`notif` 等欄位，
t 為 epoch 秒），不讀檔、不碰痕跡目錄；痕跡列由呼叫端傳入。

完成通知三處都要讀（只讀 user 記錄會漏約九成：141／154 支代理的完成通知只出現在佇列記錄）：
`queue-operation enqueue`、`attachment queued_command`、`user` 的 task-notification。
"""
from __future__ import annotations

from collections import Counter
from statistics import median

HOOK_MERGE_S = 10.0  # turn_duration 與 Stop 出聲相距這麼近視為同一事件
FG_BLOCK_MIN_S = 180.0  # M-W5：前景呼叫到 tool_result 至少這麼久才算「阻塞」
AGENT_TOOLS = ("Agent", "Task")
EV_SESSION_SPAWNED = "session_switch_spawned"
EV_PARK_ARMED = "park_armed"
TRANSITIONS = {EV_SESSION_SPAWNED: "spawn", EV_PARK_ARMED: "park"}


def credential_intervals(recs: list[dict]) -> list[tuple[float, float, str]]:
    """Stop 出聲含「看管中」＝該刻 payload 憑證有效（`supervise` 只在憑證 valid 時改這個字樣）。"""
    return [(r["t"] - HOOK_MERGE_S, r["t"] + HOOK_MERGE_S, "payload") for r in recs
            if r["type"] == "attachment" and r.get("hook_event") == "Stop"
            and "看管中" in r.get("content", "")]


def _calls(recs: list[dict]):
    for r in recs:
        if r["type"] == "assistant":
            for call in r.get("calls", ()):
                yield r, call


def _task_map(recs: list[dict]) -> dict[str, str]:
    """task_id → 啟動它的 tool_use id（背景啟動的 tool_result 與完成通知兩處都帶）。"""
    out: dict[str, str] = {}
    for r in recs:
        if r.get("bg_task") and r.get("result_ids"):
            out[r["bg_task"]] = r["result_ids"][0]
        for n in r.get("notif") or ():
            if n.get("task_id") and n.get("tool_use_id"):
                out[n["task_id"]] = n["tool_use_id"]
    return out


def ends(recs: list[dict]) -> dict[str, tuple[float, str]]:
    """背景 tool_use id → (結束時刻, `done`／`killed`／`stop`)；取最早者。完成通知三處皆讀。"""
    out: dict[str, tuple[float, str]] = {}

    def put(tid, t, how):
        if tid and (tid not in out or t < out[tid][0]):
            out[tid] = (t, how)

    for r in recs:
        for n in r.get("notif") or ():
            put(n.get("tool_use_id"), r["t"], "killed" if n.get("status") == "killed" else "done")
    tmap = _task_map(recs)
    for r, call in _calls(recs):
        if call["name"] == "TaskStop":
            put(tmap.get(call.get("task_id") or ""), r["t"], "stop")
    return out


def launches(recs: list[dict]) -> list[dict]:
    """背景啟動（`run_in_background`，或有完成通知的 Agent）→
    `{id, name, t0, t1, how, desc, watch}`；沒有結束記錄者 `t1`＝逐字稿最後一筆（`how="open"`）。"""
    done, last = ends(recs), (recs[-1]["t"] if recs else 0.0)
    out = []
    for r, call in _calls(recs):
        if not (call["bg"] or (call["name"] in AGENT_TOOLS and call["id"] in done)):
            continue
        t1, how = done.get(call["id"], (last, "open"))
        out.append({"id": call["id"], "name": call["name"], "t0": r["t"], "t1": max(t1, r["t"]),
                    "how": how, "desc": call.get("desc", ""), "watch": call.get("watch", False)})
    return out


def watch_spans(recs: list[dict]) -> list[tuple[float, float, str]]:
    """逐字稿證實在跑的 watch shell（背景 tool_use 指令符合 `roster.WATCH_CMD_RE`）→ 憑證區間：
    啟動時刻到完成通知／TaskStop（都沒有則到逐字稿尾）。"""
    return [(f["t0"], f["t1"], "watch") for f in launches(recs) if f["watch"]]


def all_credentials(recs: list[dict]) -> list[tuple[float, float, str]]:
    return credential_intervals(recs) + watch_spans(recs)


def agent_flights(recs: list[dict]) -> list[dict]:
    return [f for f in launches(recs) if f["name"] in AGENT_TOOLS]


def inflight_at(flights: list[dict], at: float) -> list[dict]:
    return [f for f in flights if f["t0"] <= at < f["t1"]]


# ───────────────────────────────────────────────────────── M-W5 前景阻塞
def _result_times(recs: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in recs:
        for tid in r.get("result_ids") or ():
            out.setdefault(tid, r["t"])
    return out


def m_w5(sessions: list[dict]) -> dict:
    """主控任一非背景 tool_use 到其 tool_result ≥ `FG_BLOCK_MIN_S` 且期間有背景子代理在動
    （只讀逐字稿）。
    只計互動 session。無 tool_result 的呼叫（被中斷）改取下一筆 user／assistant 記錄為終點。"""
    items = []
    for s in sessions:
        recs = s["recs"]
        flights = agent_flights(recs) if s.get("interactive") else []
        if not flights:
            continue
        results = _result_times(recs)
        for i, r in enumerate(recs):
            if r["type"] != "assistant":
                continue
            for call in r.get("calls", ()):
                if call["bg"]:
                    continue
                end = results.get(call["id"])
                if end is None:
                    end = next((x["t"] for x in recs[i + 1:] if x["type"] in ("user", "assistant")
                                and x["t"] > r["t"]), None)
                if end is None or end - r["t"] < FG_BLOCK_MIN_S:
                    continue
                if any(f["id"] != call["id"] and f["t0"] <= end and f["t1"] >= r["t"]
                       for f in flights):
                    items.append({"sid": s["sid"], "tool": call["name"],
                                  "min": (end - r["t"]) / 60})
    mins = [x["min"] for x in items]
    top = sorted(items, key=lambda x: -x["min"])[:5]
    return {"n": len(items), "total_min": round(sum(mins), 1),
            "max_min": round(max(mins), 1) if mins else 0.0,
            "by_tool": dict(Counter(x["tool"] for x in items)),
            "top": [{"sid": x["sid"][:8], "tool": x["tool"], "min": round(x["min"], 1)}
                    for x in top]}


# ───────────────────────────────────────────────────────── M-W6 轉場
def _relaunch_min(sessions: list[dict], desc: str, after: float) -> float | None:
    """`sessions` 內 `after` 之後第一次同名（description 相同）重派 Agent 的延遲分鐘。"""
    hits = [r["t"] for s in sessions for r, c in _calls(s["recs"])
            if c["name"] in AGENT_TOOLS and c.get("desc") == desc and r["t"] > after]
    return round((min(hits) - after) / 60, 1) if hits else None


def _lat(vals: list[float | None]) -> dict:
    got = [v for v in vals if v is not None]
    return {"n": len(got), "none": len(vals) - len(got),
            "median_min": round(median(got), 1) if got else None,
            "max_min": max(got) if got else None}


def m_w6(sessions: list[dict], trace: list[dict], window_from: float | None = None) -> dict:
    """轉場：痕跡 spawn／park 當下在飛的子代理數，以及被切（轉場當下仍在飛）與被停
    （TaskStop／killed）的代理到同名重派的延遲。被切者在原 session（續跑）與痕跡列
    `new_transcripts` 指到的新 session 找；
    被停者在同一 session 找。找不到（`none`）＝尚未重派，不是 0 延遲。"""
    by_sid = {s["sid"]: s for s in sessions}
    flights = {s["sid"]: agent_flights(s["recs"]) for s in sessions}
    events, cut_lat, kinds, inflight = 0, [], Counter(), []
    for row in trace:
        kind, at = TRANSITIONS.get(row.get("event")), row.get("_at")
        if kind is None or at is None or (window_from is not None and at < window_from):
            continue
        if row.get("event") == EV_SESSION_SPAWNED and row.get("ok") is not True:
            continue
        cut = inflight_at(flights.get(row.get("sid"), []), at)
        events, inflight = events + 1, inflight + [len(cut)]
        kinds[kind] += 1
        pool = [by_sid[x] for x in [row.get("sid"), *(str(n).removesuffix(".jsonl")
                for n in row.get("new_transcripts") or [])] if x in by_sid]
        cut_lat += [_relaunch_min(pool, f["desc"], at) for f in cut if f["desc"]]
    stopped = [(s, f) for s in sessions for f in flights[s["sid"]]
               if f["how"] in ("stop", "killed")]
    return {"events": events, "by_kind": dict(kinds), "inflight_total": sum(inflight),
            "events_with_inflight": sum(1 for n in inflight if n), "cut_relaunch": _lat(cut_lat),
            "stopped_relaunch": _lat([_relaunch_min([s], f["desc"], f["t1"])
                                      for s, f in stopped if f["desc"]])}
