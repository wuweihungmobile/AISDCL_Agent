"""SelfImproving `status`：啟動事件偵測與狀態摘要（TCS-SelfImproving-P1 R60）。

唯讀、離線、無常駐行程；`export --kind status` 的 `items[0]` 由同一個 `build` 產生。事件偵測的
窗＝最近一筆 `run.close` 之後的事件；量不到的來源進 `unavailable`、不併入零；容量事件（e）在
P3 的 `capacity` 動詞建成前印 NOT-EVALUABLE、不得印成零。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import backtest_score as si_btscore
from . import capacity as si_capacity
from . import consoleaudit, fourqparse, measure_plan
from . import events as si_events
from . import fold as si_fold
from . import measure as si_measure
from . import params as si_params
from . import registry as si_registry
from . import scan as si_scan
from . import sched as si_sched
from . import transcript as si_transcript
from .git import Git

_REOPENED_STATES = ("promoted", "measuring", "closed")


def _friction(repo: Path) -> dict:
    """交卷對帳（NFR-SI-09-2）：逐字稿目錄取不到＝transcript-unavailable；取得到而 P1 未建解析器
    （「流程摩擦」節項數的解析屬刻意不做，TCS §4）＝transcript-parser-not-established。
    兩者皆 NOT-EVALUABLE、絕不印成 0。"""
    found = si_transcript.transcript_dir(repo).is_dir()
    return {"status": "NOT-EVALUABLE",
            "reason": "transcript-parser-not-established" if found else "transcript-unavailable"}


def _detect(f: si_fold.Folded, window: list[dict], hits: list) -> list[dict]:
    out: list[dict] = []
    for ev in window:
        if ev.get("kind") != "attr.confirm":
            continue
        att = f.atts.get(ev.get("att"))
        if att is None or att.type != "link":
            continue
        out.append({"trigger": "b", "subject": att.id,
                    "detail": f"同一症狀再現、經審查者確認（reopens {att.ev.get('reopens')}）"})
        for p in f.props.values():
            if p.state in _REOPENED_STATES and att.ev.get("reopens") in p.sources:
                out.append({"trigger": "d", "subject": p.id,
                            "detail": f"已確認的復發連結落在已採納的提案（{att.id}）"})
    out += [{"trigger": "c", "subject": r.ident,
             "detail": f"缺陷帳本新立 {r.severity} 未結列（發現日期 {r.date}）"} for r in hits]
    return sorted(out, key=lambda e: (e["trigger"], e["subject"]))


def console_pending(events: list[dict], read_home: bool = True) -> dict:
    """R99 (a)：`<si>/console_audit/<uuid>.json` 中尚無對應事件者（只列檔名與 `kind`）；
    目錄不存在或讀不到＝NOT-EVALUABLE；`export` 不讀家目錄，恆為 `export-reads-no-home`。"""
    if not read_home:
        return {"status": "NOT-EVALUABLE", "reason": "export-reads-no-home"}
    box = si_events.si_dir() / consoleaudit.AUDIT_DIR
    try:
        names = sorted(p for p in box.iterdir() if p.is_file())
    except OSError:
        return {"status": "NOT-EVALUABLE", "reason": "home-unavailable"}
    used = {e.get("audit_ref") for e in events
            if e["kind"] in ("dec", "obs.add", "obs.close", "sched.set", "run.open", "sched.skip",
                             "research.registry")}
    items = []
    for p in names:
        if p.suffix != ".json" or not si_events.valid_uuid(p.stem) or p.stem in used:
            continue
        try:
            kind = json.loads(p.read_bytes().decode("utf-8")).get("kind")
        except (OSError, ValueError, AttributeError):
            kind = None
        items.append({"audit_ref": p.stem, "kind": kind if kind in consoleaudit.KINDS else None})
    items.sort(key=lambda i: i["audit_ref"])
    return {"status": "read", "count": len(items), "items": items}


MEASURE_KEYS = ("w_opp", "w_evt", "w_min", "w_n", "stop_after_bad")


def measure_value(repo: Path, git: Git, params: dict, events: list[dict] | None) -> dict:
    """R130 (c)：採納窗摘要；量不到（載體缺席、錨或帳本不可用）＝NOT-EVALUABLE 並帶理由。"""
    if events is None:
        return {"status": "NOT-EVALUABLE", "reason": "carrier-not-established"}
    if not set(MEASURE_KEYS) <= si_params.valid_keys(params):
        return {"status": "NOT-EVALUABLE", "reason": "params-invalid"}
    ctx = si_measure.build_ctx(repo, git, params, events)
    if ctx.bad:
        return {"status": "NOT-EVALUABLE", "reason": si_measure.INVALID}
    plan = measure_plan.plan(ctx)
    bad = measure_plan.input_problems(ctx, plan)
    if bad:
        return {"status": "NOT-EVALUABLE", "reason": bad[0].lower()}
    keep = ("prop", "state", "result", "n_opp")
    return {"status": "read", "due": len(plan),
            "windows": [{k: w[k] for k in keep} for w in measure_plan.window_rows(ctx)],
            "candidates_unsettled": measure_plan.unsettled_candidates(ctx),
            "rollback_pending": measure_plan.rollback_pending(ctx)}


def schedule_value(events: list[dict] | None, params: dict, read_home: bool, now=None,
                   armed=None) -> dict:
    """R158：`schedule` 物件；排程參數無效＝NOT-EVALUABLE；`armed` 為可呼叫者時只在排程啟用時現查
    （避免每次 `status` 都起一個 OS 查詢行程）；`export`（`read_home` 為假）恆為固定 NE 字串。"""
    if not set(si_params.SCHED_KEYS) <= si_params.valid_keys(params):
        return {"status": "NOT-EVALUABLE", "reason": "params-invalid"}
    now = now or datetime.now().astimezone()
    obj = si_sched.schedule_obj(events, params, now)
    if not read_home:
        obj["armed"] = si_sched.EXPORT_ARMED
    elif callable(armed) and obj["enabled"]:
        obj["armed"] = armed()
    return obj


def registry_value(events: list[dict] | None, params: dict) -> dict:
    """D-RR-15：`research_fetch_max`（參數無效＝null）與 `research_registry`（最新一筆
    `research.registry` 事件的 seq／audit_ref／registry_sha256／watch_on；尚無＝null）。"""
    mx = params.get("research_fetch_max")
    mx = mx if isinstance(mx, int) and not isinstance(mx, bool) and mx >= 1 else None
    ev = si_registry.latest_event(events or [])
    reg = None if ev is None else {
        "seq": ev["seq"], "audit_ref": ev["audit_ref"], "registry_sha256": ev["registry_sha256"],
        "watch_enabled": ev["watch_on"]}
    return {"research_fetch_max": mx, "research_registry": reg,
            "backtest": si_btscore.status_value(events)}  # AC-SI-46-8：無事件＝null


def build(repo: Path, git: Git, params: dict, read_home: bool = True, *, now=None,
          armed=None) -> dict:
    """狀態物件；鍵序固定（R60；其後附加 `console_pending`〔R99〕、`measure`〔R130〕與末鍵
    `schedule`〔R158〕）。"""
    events = si_events.load_sound_events(repo / si_events.LEDGER_REL)
    f = si_fold.fold(events or [], params.get("stop_after_bad"))
    closes = [e["seq"] for e in events or [] if e.get("kind") == "run.close"]
    window = [e for e in events or [] if not closes or e["seq"] > closes[-1]]
    a = si_scan.anchor(git, events, params, None)
    hits, why = si_scan.defect_hits(repo, a)
    unavailable = [{"trigger": "c", "reason": why}] if why else []
    cap, cap_events = (si_capacity.default_summary(repo, params) if read_home else (
        {"status": "NOT-EVALUABLE", "reason": "export-reads-no-home"}, []))
    detected = sorted(_detect(f, window, hits) + cap_events,
                      key=lambda e: (e["trigger"], e["subject"]))
    link_ids = {a_.id for a_ in f.atts.values() if a_.type == "link"}
    return {
        "events_detected": detected,
        "unavailable": unavailable,
        "open_runs": [{"run": r.id, "opened_seq": r.opened_seq,
                       "research": ({"kind": r.research[0], "seq": r.research[1]}
                                    if r.research else None), "props": list(r.prop_ids)}
                      for r in f.runs.values() if r.closed_seq is None],
        "pending_props": [{"id": p.id, "rev": p.rev, "state": p.state, "route": p.route,
                           "digest8": p.digest.split(":", 1)[-1][:8]}
                          for p in f.props.values() if p.state in ("proposed", "verified")],
        "suspended": f.suspended,
        "cooldowns": f.cooldowns,
        "skip_reasons": dict(f.skip_reasons),
        "capacity": cap,
        "root_cause_changes": f.root_cause_changes,
        "reopen_candidates": {"unsettled": sum(1 for i in link_ids if f.atts[i].settled is None)},
        "pending_windows": f.pending_windows,
        "friction_reconcile": _friction(repo),
        "no_event": not detected,
        "console_pending": console_pending(events or [], read_home),
        "measure": measure_value(repo, git, params, events),
        "schedule": schedule_value(events, params, read_home, now, armed),
        "fourq": fourqparse.status_value(repo, events, params),
        **registry_value(events, params),  # P6：research_fetch_max、research_registry
    }


def render_json(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False) + "\n"


def _capacity_line(cap: dict) -> str:
    if cap["status"] != "read":
        return f"capacity NOT-EVALUABLE（{cap['reason']}）"
    return "capacity read over_cap=" + ("、".join(cap["over_cap"]) or "無")


def tri_text(v, none: str = "null") -> str:
    """布林三態與 null 的文字形（`true`／`false`／`null`；時間字串原樣）。"""
    return none if v is None else (str(v).lower() if isinstance(v, bool) else str(v))


def render_text(obj: dict) -> str:
    k = len(obj["unavailable"])
    lines = [f"events_detected: {len(obj['events_detected'])}"]
    lines += [f"  {e['trigger']} {e['subject']} {e['detail']}" for e in obj["events_detected"]]
    lines += [f"  unavailable {u['trigger']} {u['reason']}" for u in obj["unavailable"]]
    runs = "、".join(f"{r['run']}（props={len(r['props'])}）" for r in obj["open_runs"]) or "無"
    pend = "、".join(f"{p['id']}={p['state']}" for p in obj["pending_props"]) or "無"
    sus = obj["suspended"]["run"] if obj["suspended"] else "null"
    cools = "、".join(c["prop"] for c in obj["cooldowns"]) or "無"
    skips = " ".join(f"{k_}={v}" for k_, v in obj["skip_reasons"].items())
    fr = obj["friction_reconcile"]
    lines += [f"open_runs: {runs}", f"pending_props: {pend}", f"suspended: {sus}",
              f"cooldowns: {cools}", f"skip_reasons: {skips}", _capacity_line(obj["capacity"]),
              f"root_cause_changes: {obj['root_cause_changes']}",
              f"reopen_candidates: unsettled={obj['reopen_candidates']['unsettled']}",
              f"pending_windows: {len(obj['pending_windows'])}",
              f"friction_reconcile: {fr['status']}（{fr.get('reason', '')}）"]
    cp = obj["console_pending"]
    lines.append(f"console_pending: {cp['count']}" if cp["status"] == "read"
                 else f"console_pending: NOT-EVALUABLE（{cp['reason']}）")
    m = obj["measure"]
    lines.append(f"measure: due={m['due']} measuring="
                 f"{sum(1 for w in m['windows'] if w['state'] == 'measuring')} "
                 f"candidates_unsettled={m['candidates_unsettled']}" if m["status"] == "read"
                 else f"measure: NOT-EVALUABLE（{m['reason']}）")
    s = obj["schedule"]
    lines.append(f"schedule: enabled={str(s['enabled']).lower()} period={s['period_minutes']} "
                 f"cell={tri_text(s['cell_start'], 'null')}/{tri_text(s['cell_end'], 'null')} "
                 f"overdue={tri_text(s['overdue'])}"
                 if "enabled" in s else f"schedule: NOT-EVALUABLE（{s['reason']}）")
    if "fourq" in obj:
        lines.append(fourqparse.status_line(obj["fourq"]))
    if "research_fetch_max" in obj:
        rg = obj["research_registry"]
        lines.append(f"research_fetch_max: {tri_text(obj['research_fetch_max'])}")
        lines.append("research_registry: " + ("null" if rg is None else (
            f"seq={rg['seq']} watch_enabled={rg['watch_enabled']} "
            f"sha={rg['registry_sha256'][7:19]}")))
    if "backtest" in obj:
        lines.append(si_btscore.status_line(obj["backtest"]))
    if obj["no_event"]:
        lines.append("無事件" + (f"（{k} 個來源量不到）" if k else ""))
    return "\n".join(lines) + "\n"
