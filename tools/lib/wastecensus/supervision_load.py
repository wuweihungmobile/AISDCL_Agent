"""`--supervision-metrics` 的 I/O 層：主逐字稿、交接包、痕跡 → supervision.py 的輕量記錄並印表。

判準單一家：起因 kind 取 `transcript_activity._origin_kind`（同一份 origin 判斷，不自創第二套）。
零 token、只讀檔；壞行略過。
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import supervision_command_patterns as cmdpat
import transcript_activity as ta

from . import fgblock
from . import supervision as sv

_HOOK_KEEP = 800  # Stop 出聲內容只留前這麼多字（判準只看開頭字樣）
_NOTIF_RE = re.compile(r"<task-notification>.*?</task-notification>", re.S)


def _epoch(raw) -> float | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _blocks(rec: dict) -> list[dict]:
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def notifs(text) -> list[dict]:
    """完成通知文字 → `[{tool_use_id, task_id, status}]`（一則文字可含多個 task-notification）。"""
    out = []
    for block in _NOTIF_RE.findall(text if isinstance(text, str) else ""):
        got = {k: (m.group(1).strip() if (m := re.search(rf"<{tag}>(.*?)</{tag}>", block, re.S))
                   else None)
               for k, tag in (("tool_use_id", "tool-use-id"), ("task_id", "task-id"),
                              ("status", "status"))}
        out.append(got)
    return out


def _call(block: dict) -> dict:
    """tool_use 區塊 → 判準欄位（名稱／id／背景與 watch 旗標／代理 description／TaskStop 目標）。"""
    data = block.get("input") if isinstance(block.get("input"), dict) else {}
    name, bg = block.get("name"), data.get("run_in_background") is True
    return {"id": block.get("id"), "name": name, "bg": bg,
            "watch": bool(bg and name in ("Bash", "PowerShell")
                          and cmdpat.WATCH_CMD_RE.search(str(data.get("command") or ""))),
            "desc": str(data.get("description") or "")[:80] if name in fgblock.AGENT_TOOLS else "",
            "task_id": str(data.get("task_id") or data.get("shell_id") or "")
            if name == "TaskStop" else ""}


def light(rec: dict) -> dict | None:
    """一筆原始記錄縮成判準要用的欄位；無時戳回 None。"""
    t, typ = _epoch(rec.get("timestamp")), rec.get("type")
    if t is None:
        return None
    out = {"t": t, "type": typ, "sub": rec.get("subtype"), "ok": ta._origin_kind(rec),
           "meta": bool(rec.get("isMeta"))}
    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
    if typ == "assistant":
        use = msg.get("usage") if isinstance(msg.get("usage"), dict) else None
        out["model"] = msg.get("model")
        out["use"] = ({k: v for k, v in use.items() if type(v) is int} if use else None)
        uses = [b for b in _blocks(rec) if b.get("type") == "tool_use"]
        out["tools"] = [b.get("name") for b in uses]
        out["calls"] = [_call(b) for b in uses]
    elif typ == "user":
        text = ta._text_of(rec)
        out["tool_result"] = text is None
        out["text"] = (text or "")[:3000]
        out["textlen"] = len(text or "")
        out["interrupt"] = (text or "").startswith("[Request interrupted")
        out["result_ids"] = [b.get("tool_use_id") for b in _blocks(rec)
                             if b.get("type") == "tool_result"]
        result = rec.get("toolUseResult")
        out["bg_task"] = result.get("backgroundTaskId") if isinstance(result, dict) else None
        out["notif"] = notifs(text)
    elif typ == "attachment":
        att = rec.get("attachment") if isinstance(rec.get("attachment"), dict) else {}
        if att.get("type") == "hook_system_message":
            out["hook_event"] = att.get("hookEvent")
            out["content"] = str(att.get("content") or "")[:_HOOK_KEEP]
        elif att.get("type") == "queued_command":
            out["notif"] = notifs(att.get("prompt"))
    elif typ == "queue-operation" and rec.get("operation") == "enqueue":
        out["notif"] = notifs(rec.get("content"))
    elif typ == "system" and rec.get("subtype") == "turn_duration":
        out["pending"] = rec.get("pendingBackgroundAgentCount")
    return out


def load_sessions(base: Path, since_days: float, light_fn=None,
                  now: float | None = None) -> list[dict]:
    floor, out = (time.time() if now is None else now) - since_days * 86400, []
    for path in sorted(base.glob("*.jsonl")):
        try:
            if path.stat().st_mtime < floor:
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        recs, eps = [], Counter()
        for line in lines:
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if not isinstance(raw, dict):
                continue
            if raw.get("entrypoint"):
                eps[raw["entrypoint"]] += 1
            if (r := (light_fn or light)(raw)) is not None:
                recs.append(r)
        interactive = bool(eps) and eps.get("cli", 0) >= max(eps.values())
        out.append({"sid": path.stem, "recs": recs, "interactive": interactive})
    return out


def load_packs(handoff_dir: Path) -> list[dict]:
    """交接包 → `{sid, built_at, finalized, todo}`；finalized＝有「主控層」且無 `TODO:`（唯讀近似，
    不呼叫 handoff.finalize，避免量測探針依賴會變動的寫入面）。"""
    packs = []
    for path in sorted(handoff_dir.glob("*_????????T??????Z.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        head = text.splitlines()[0] if text else ""
        sid, at = re.search(r"sid=(\S+)", head), re.search(r"at=(\S+)", head)
        todo = text.count("TODO:")
        packs.append({"sid": sid.group(1) if sid else path.stem.rsplit("_", 1)[0],
                      "built_at": _epoch(at.group(1)) if at else None,
                      "finalized": "主控層" in text and todo == 0, "todo": todo})
    return packs


def load_trace(trace_file: Path) -> list[dict]:
    rows = []
    try:
        lines = trace_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            row["_at"] = _epoch(row.get("at"))
            rows.append(row)
    return rows


def _inputs(base: Path, since_days: float, handoff_dir: Path, trace_file: Path, now: float,
            pop: dict | None, clip: bool):
    """`(sessions, 監督用包, 掌控用包, judge, 憑證區間)`：給了快照 `pop` 就只讀快照。"""
    from . import ctl_load, popv2  # noqa: PLC0415 — lazy：ctl_load 反向 import 本檔
    if pop is not None:
        return (popv2.light_sessions(pop), pop["ctl"]["sv_packs"], pop["ctl"]["packs"],
                lambda _row: "unknown", {})  # 快照無檔案內容：M-C1 判不了、watch 心跳檔不存在
    fn = ctl_load.light
    if clip:
        def fn(raw):  # noqa: E306 — `--now` 之後的記錄不屬於母體（與快照傾印同口徑）
            got = ctl_load.light(raw)
            return got if got is not None and got["t"] <= now else None
    c_packs = ctl_load.load_packs(handoff_dir)
    return (load_sessions(base, since_days, fn, now), load_packs(handoff_dir), c_packs,
            ctl_load.make_judge(base, c_packs), ctl_load.heartbeat_spans(trace_file.parent))


def run(base: Path, since_days: float, trace_file: Path, handoff_dir: Path, out: str | None,
        hard: int | None = None, now: float | None = None, pop: dict | None = None,
        clip: bool = False) -> int:
    from . import ctl_load, sections_ctl  # noqa: PLC0415 — lazy：ctl_load 反向 import 本檔
    hard = sv.hard_line() if hard is None else hard
    now = time.time() if now is None else now
    sessions, packs, _c_packs, judge, spans = _inputs(base, since_days, handoff_dir, trace_file,
                                                      now, pop, clip)
    trace = load_trace(trace_file)
    got = sv.compute(sessions, packs, trace, hard=hard, window_from=now - since_days * 86400)
    w2, f1 = got["m_w2"], got["m_f1"]
    s1, s2, s3 = got["m_s1"], got["m_s2"], got["m_s3"]
    ctl = sections_ctl.ctl_metrics(sessions, trace, ctl_load.OLD_DATA, judge, spans)
    print(f"== 監督與換手量測（近 {since_days:g} 天；硬線={hard:,}）==")
    ctl_load.print_w1(ctl)
    print(f"   M-W2 背景叫醒冷重寫（同一次喚醒只算一次）：{w2['n']} 次／{w2['tokens']:,} tok")
    w5, w6 = got["m_w5"], got["m_w6"]
    print(f"   M-W5 前景阻塞（非背景呼叫 ≥{fgblock.FG_BLOCK_MIN_S / 60:g} 分且有背景子代理在飛）："
          f"{w5['n']} 筆合計 {w5['total_min']} 分；最大 {w5['max_min']} 分；{w5['by_tool'] or '無'}"
          f"；前幾名 {w5['top'] or '無'}")
    print(f"   M-W6 轉場：{w6['events']} 件 {w6['by_kind'] or ''}（當下有在飛代理 "
          f"{w6['events_with_inflight']} 件／共 {w6['inflight_total']} 支）；被切重派延遲 "
          f"{w6['cut_relaunch']}；被停重派延遲 {w6['stopped_relaunch']}")
    w3, w4, f2 = got["m_w3"], got["m_w4"], got["m_f2"]
    print(f"   M-W3 監督推回：{w3['supervise_stop_block']} 件／派工波 {w3['dispatch_waves']}"
          f"{'（' + w3['note'] + '）' if w3['note'] else ''}")
    print(f"   M-W4 watch 判決：{w4['watch_verdicts']} 件（{w4['note']}）")
    print(f"   M-F1 冷真人重寫：{f1['n']} 次／{f1['tokens']:,} tok")
    print(f"   M-F2 轉送：spawned {f2[sv.EV_FORWARD_SPAWNED]}／failed {f2[sv.EV_FORWARD_FAILED]}"
          f"／pass {f2[sv.EV_FORWARD_PASS]}{'（' + f2['note'] + '）' if f2['note'] else ''}")
    print(f"   M-F3 舊視窗再打字：spawn {got['m_f3']['spawned']} 次、其後真人提示 "
          f"{got['m_f3']['human_prompts_after_spawn']} 件")
    print(f"   M-S1 無封存回合結束（上下文 ≥ 硬線）：{s1['without_finalized_pack']}／"
          f"{s1['turn_ends_ge_hard']}（封存閘推回 {s1['seal_stop_block']}）")
    print(f"   M-S2 手貼接續：{s2['pasted']}／{s2['n_interactive']} 互動 session；{s2['by_class']}")
    print(f"   M-S3 包過時（分）：n={s3['n_packs']} {s3['lag_min']}")
    ctl_load.print_ctl(ctl)
    if out:
        Path(out).write_text(json.dumps({"kind": "supervision_metrics", **got, "ctl": ctl},
                                        ensure_ascii=False, default=str) + "\n",
                             encoding="utf-8", newline="\n")
    return 0
