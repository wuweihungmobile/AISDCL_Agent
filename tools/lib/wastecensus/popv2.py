"""母體快照 schema v2（去內容版；ADR-XPLAT-004 §2.20.1 D7、TCS-AutoSwitch REQ-AS-14）。

WHY：舊快照只留每回合 usage，算不出 M-W1a／M-W5／M-W6 與「在飛代理追蹤」；而逐字稿本體含訊息文字、
指令與路徑，不能入庫。v2 在主逐字稿的每筆記錄上只留判準欄位（時戳、型別、id、tool 名、背景／watch
旗標、queue-operation、attachment 型別、各種布林），**不含訊息文字、tool_input、指令、檔案路徑**。

判準單一家：編碼＝`supervision_load.light`（＋`ctl_load.light`）之後的純函式，解碼（`light_sessions`）
還原成同一份 light 記錄餵 `supervision`／`fgblock`／`sections_ctl`，不另寫第二套判準。內容相依的欄位
（人類提示文字、Stop 出聲內文、代理描述）改存衍生旗標或雜湊，解碼時換成中性替身字樣：判準只看字樣
開頭或關鍵詞，所以結果與直讀逐字稿逐位相同（`test_waste_census_snapshot_v2` 以真行程對照）。
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from . import ctl_load
from . import supervision as sv
from . import supervision_load as sl

POPULATION_SCHEMA = 2
K1_MARK = "--- 以下不計入核心區 ---"  # SI 卡核心區標記（K=1 待決）
MISSING = "快照缺欄，請重新 --dump-population"
MISSING_CTL = "快照缺 ctl（請重新 --dump-population）"
_USE = (("input", "input_tokens"), ("output", "output_tokens"),
        ("cache_read", "cache_read_input_tokens"),
        ("cache_creation", "cache_creation_input_tokens"))
_PARK_TEXT = ("pkg", "why")  # park 標記裡的路徑與自由文字（判準不讀；不入快照）
_FIRST = {"machine_handoff_prompt": sv.MACHINE_FIRST[0],
          "human_pasted_prior_summary": sv.PASTE_HINTS[0]}  # 首則真人提示的替身字樣（判準看開頭）


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds")


def _desc_hash(desc: str) -> str:
    return hashlib.sha1(desc.encode("utf-8")).hexdigest()[:10]


def _has_k1(raw: dict) -> bool:
    return any(K1_MARK in str(b.get("text", "")) for b in sl._blocks(raw)  # noqa: SLF001
               if b.get("type") == "text")


def encode(raw: dict, lt: dict) -> dict:
    """一筆原始記錄＋其 light 縮寫 → 快照記錄（只留布林、id、型別、數字；預設值不寫）。"""
    msg = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    att = raw.get("attachment") if isinstance(raw.get("attachment"), dict) else {}
    typ = lt["type"]
    rec: dict = {"ts": iso(lt["t"]), "type": typ}
    flags = {
        "uuid": raw.get("uuid"), "msg_id": msg.get("id") if typ == "assistant" else None,
        "sidechain": raw.get("isSidechain") is True, "origin": lt.get("ok"),
        "subtype": lt.get("sub"),
        "meta": lt.get("meta"), "interrupt": lt.get("interrupt"), "human_prompt": sv.is_human(lt),
        "compact_boundary": typ == "system" and lt.get("sub") == "compact_boundary",
        "synthetic": typ == "assistant" and lt.get("model") == "<synthetic>",
        "k1_marker": typ == "assistant" and _has_k1(raw),
        "queue_op": raw.get("operation") if typ == "queue-operation" else None,
        "queue_notif": typ == "queue-operation" and bool(lt.get("notif")),
        "attachment_type": att.get("type") if typ == "attachment" else None,
        "tool_result": lt.get("tool_result") if typ == "user" else None,
        "textlen": lt.get("textlen"), "bg_task": lt.get("bg_task"), "pending": lt.get("pending"),
        "hook_event": lt.get("hook_event"),
        "killed": typ == "user" and "<status>killed</status>" in lt.get("text", ""),
        "result_for": [i for i in lt.get("result_ids") or () if isinstance(i, str)],
        "notifs": [{k: v for k, v in n.items() if v} for n in lt.get("notif") or ()],
    }
    content = lt.get("content")
    if isinstance(content, str) and sv.STOP_VOICE in content:
        flags["voice"] = sv._voice_kind(content)  # noqa: SLF001
    if lt.get("hook_event") == "Stop" and "看管中" in (content or ""):
        flags["watching"] = True
    rec.update({k: v for k, v in flags.items() if v not in (None, False, [], "", 0)})
    if typ == "assistant" and lt.get("model") and lt["model"] != "<synthetic>":
        rec["model"] = lt["model"]  # 模型名非內容；讀價係數逐回合依模型（CT-0），不帶就一律 0.1
    if lt.get("use") is not None:
        rec["usage"] ={short: int(lt["use"].get(long, 0)) for short, long in _USE}
    if typ == "assistant":
        rec["tools"] = [{k: v for k, v in {
            "name": c["name"], "id": c["id"], "bg": c["bg"], "watch": c["watch"],
            "desc_h": _desc_hash(c["desc"]) if c["desc"] else "", "task_id": c["task_id"],
        }.items() if v not in (None, False, "")} for c in lt.get("calls") or ()]
    return rec


def _text_for(rec: dict, first_class: str | None) -> str:
    if rec.get("human_prompt"):
        return _FIRST.get(first_class, "h") if first_class else "h"
    if rec.get("killed"):
        return "<status>killed</status>"
    return "<system-reminder>" if rec.get("textlen") else ""


def decode(rec: dict, first_class: str | None = None) -> dict:
    """快照記錄 → light 記錄（`first_class`：該 session 首則真人提示才給類別，其餘 None）。"""
    out = {"t": datetime.fromisoformat(rec["ts"]).timestamp(), "type": rec["type"],
           "sub": rec.get("subtype"), "ok": rec.get("origin"), "meta": bool(rec.get("meta"))}
    typ, use = rec["type"], rec.get("usage")
    if typ == "assistant":
        out["model"] = "<synthetic>" if rec.get("synthetic") else rec.get("model") or "m"
        out["use"] = ({long: use[short] for short, long in _USE} if use else None)
        calls = [{"id": c.get("id"), "name": c["name"], "bg": bool(c.get("bg")),
                  "watch": bool(c.get("watch")),
                  "desc": "h:" + c["desc_h"] if c.get("desc_h") else "",
                  "task_id": c.get("task_id", "")} for c in rec.get("tools") or ()]
        out.update(tools=[c["name"] for c in calls], calls=calls, reads=[])
    elif typ == "user":
        text = _text_for(rec, first_class)
        out.update(tool_result=bool(rec.get("tool_result")), text=text,
                   textlen=rec.get("textlen", 0), interrupt=bool(rec.get("interrupt")),
                   result_ids=list(rec.get("result_for") or ()), bg_task=rec.get("bg_task"),
                   notif=list(rec.get("notifs") or ()))
        if rec.get("killed") and not out["notif"]:
            out["notif"] = [{"status": "killed"}]
    elif typ == "attachment":
        if rec.get("hook_event"):
            voice = rec.get("voice")
            out["hook_event"] = rec["hook_event"]
            body = "個背景 shell" if voice == "shell" else "支背景代理"
            out["content"] = (sv.STOP_VOICE + body if voice else "x") + (
                "看管中" if rec.get("watching") else "")
        elif rec.get("attachment_type") == "queued_command":
            out["notif"] = list(rec.get("notifs") or ())
    elif typ == "queue-operation" and rec.get("queue_op") == "enqueue":
        out["notif"] = list(rec.get("notifs") or ())
    elif typ == "system" and rec.get("subtype") == "turn_duration":
        out["pending"] = rec.get("pending")
    return out


def _wrap(base: Path, since_days: float, now: float | None) -> list[dict]:
    """含 `_v2` 暫存欄的 light 記錄（編碼用）；`now` 給了就丟掉其後的記錄（錨點之後不屬於母體）。"""
    def fn(raw: dict):
        lt = ctl_load.light(raw)
        if lt is None or (now is not None and lt["t"] > now):
            return None
        lt["_v2"] = encode(raw, lt)
        return lt
    return sl.load_sessions(base, since_days, light_fn=fn, now=now)


def dump_sessions(base: Path, since_days: float, now: float | None) -> list[dict]:
    out = []
    for s in _wrap(base, since_days, now):
        if not s["recs"]:
            continue
        light = [{k: v for k, v in r.items() if k != "_v2"} for r in s["recs"]]
        out.append({"sid": s["sid"], "interactive": s["interactive"],
                    "first_class": sv.first_prompt_class(light),
                    "records": [r["_v2"] for r in s["recs"]]})
    return out


def sv_packs(handoff_dir: Path) -> list[dict]:
    return [{"sid": p["sid"], "built_at": p["built_at"], "finalized": p["finalized"],
             "todo": p["todo"]} for p in sl.load_packs(handoff_dir)]


def extend(pop: dict, base: Path, since_days: float, now: float, handoff_dir: Path,
           trace_dir: Path) -> dict:
    """把 v1 的 turn 級母體補成 v2（加 `population_schema`／`dumped_at`／`sessions`／`ctl`）。"""
    ctl = ctl_load.load_ctl(handoff_dir, trace_dir)
    ctl["parks"] = [{k: v for k, v in p.items() if k not in _PARK_TEXT} for p in ctl["parks"]]
    floor = now - (since_days + 1) * 86400  # 讀數只留取樣窗口（含前一天墊底）
    ctl["burn"] = [r for r in ctl["burn"] if (ctl_load._epoch(r.get("ts")) or 0) >= floor]  # noqa: SLF001
    ctl["sv_packs"] = sv_packs(handoff_dir)
    pop.update(population_schema=POPULATION_SCHEMA, dumped_at=iso(now), ctl=ctl,
               sessions=dump_sessions(base, since_days, now))
    return pop


def has_v2(pop: dict) -> bool:
    return (pop.get("population_schema") == POPULATION_SCHEMA
            and isinstance(pop.get("sessions"), list))


def light_sessions(pop: dict) -> list[dict]:
    """快照 → `supervision`／`fgblock` 吃的 sessions（與 `load_sessions` 同形）。"""
    out = []
    for s in pop["sessions"]:
        seen_first, recs = False, []
        for rec in s["records"]:
            first = None if seen_first or not rec.get("human_prompt") else s.get("first_class")
            seen_first = seen_first or bool(rec.get("human_prompt"))
            recs.append(decode(rec, first))
        out.append({"sid": s["sid"], "recs": recs, "interactive": bool(s.get("interactive"))})
    return out


def anchor_epoch(pop: dict | None, now_arg: str | None, time_now: float) -> float:
    """時間錨：`--now` ＞ 快照 `dumped_at` ＞ 牆鐘；解不出 `--now` 一律大聲失敗（不退回牆鐘）。"""
    raw = now_arg or (pop or {}).get("dumped_at")
    if raw is None:
        return time_now
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except ValueError as exc:
        raise ValueError(f"時間錨解析失敗：{raw!r}（要 ISO 8601 含 offset）") from exc
