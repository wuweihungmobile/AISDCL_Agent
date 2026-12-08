"""OIR fold：事件序列→每個 OI 的現態與「有沒有有效驅動器」（DES §3.3；REQ-WP-01／03／27／28）。

純函式：不讀檔、不呼叫排程器、不看時鐘。排程工作存不存在由呼叫端以 `sched_exists(task)` 注入
（`True`／`False`／`None`＝快取過期或讀不到）；觸發後的有效性只看帳本（`start`／`attempt`），
完全不讀 `NextRunTime`（Windows 一次性排程觸發後為空、macOS 無此值，所以兩平台同一張表）。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .ledger import is_ci_check, parse_ts

TERMINAL = ("closed", "retired")
#: `escalate.reason`：互動讓路次數用盡＝被排隊擠出（非驗證失敗）；唯一可 `requeue` 的升級原因
DEFERRALS_EXHAUSTED = "deferrals_exhausted"


@dataclass
class Folded:
    items: dict[str, dict] = field(default_factory=dict)
    orphans: int = 0  # 指向不存在的 OI、或對終態項目的事件（資訊用）

    def undriven(self) -> list[dict]:
        return [i for i in self.items.values() if i["undriven"]]


def _sort_key(ev: dict) -> tuple[datetime, int]:
    return parse_ts(ev["ts"]), ev["seq"]


def _new_item(ev: dict) -> dict:
    kind = ev.get("kind")
    return {
        "id": ev["id"], "title": ev.get("title", ""), "source": ev.get("source", ""),
        "scope": ev.get("scope", ""), "kind": kind, "check": ev.get("check"), "due": ev.get("due"),
        "why_not_auto": ev.get("why_not_auto"), "opened": ev["ts"], "opened_seq": ev["seq"],
        "state": _initial_state(kind), "human_reason": ev.get("human_reason"),
        "attempts": 0, "deferrals": 0, "drive": None, "start": None, "attempt": None,
        "evidence": None, "undriven": False, "undriven_reason": "",
        "snooze_until": None, "claim": None, "escalate_reason": None, "requeues": 0,
        # CI 項（check.ci）專用：任務書路徑／成因類別／失敗測試（open 帶入）、最近一次 attempt 的
        # CI 結論（`ci_last`：redrive 會重置 `attempt`，所以另存）、輪詢次數（不計入 attempts）
        "brief": ev.get("brief"), "category": ev.get("category"),
        "failed_tests": ev.get("failed_tests") or [], "ci_last": None, "ci_polls": 0,
    }


def is_ci(item: dict) -> bool:
    """CI 項：check 是 `{"ci":…}` 子型。其 attempt 不計 max_attempts／max_deferrals。"""
    return is_ci_check(item.get("check"))


def _initial_state(kind: str | None) -> str:
    """human／k1＝人工清單；work＝可自主積壓（queued：不算 undriven，不要求 drive）；其餘＝open。"""
    return "listed" if kind in ("human", "k1") else "queued" if kind == "work" else "open"


def _reset_life(item: dict) -> None:
    item.update(drive=None, start=None, attempt=None, attempts=0, deferrals=0)


def _apply(item: dict, ev: dict) -> bool:
    """把一個事件套到項目上；回 `False`＝事件被忽略（終態項目、或對不上目前的 drive）。"""
    kind = ev["ev"]
    if item["state"] in TERMINAL:
        return False
    if kind == "drive":
        if item["kind"] not in ("auto", "observe") or item["state"] == "escalated":
            return False
        item.update(state="driven", drive=ev, start=None, attempt=None)
    elif kind == "start":
        d = item["drive"]
        if not d or ev.get("drive_seq") != d["seq"]:
            return False
        item["start"] = ev
    elif kind == "attempt":
        d = item["drive"]
        if is_ci(item):  # REQ-AP-CI-07：唯一上限是 ci_max_open_hours，不因失敗／讓路次數升級
            item["ci_polls"] += 1
            item["ci_last"] = ev if ev.get("result") == "pending" else None
        elif ev.get("result") == "fail":
            item["attempts"] += 1
        elif ev.get("result") == "deferred" and ev.get("reason") == "interactive":
            item["deferrals"] += 1  # 只有 interactive 計；quota／busy／window_cap 不計（D-11）
        if not d or ev.get("drive_seq") != d["seq"]:
            return False
        item["attempt"] = ev
    elif kind == "close":
        item.update(state="closed", evidence=ev.get("evidence"))
    elif kind == "retire":
        item["state"] = "retired"
    elif kind == "escalate":
        item.update(state="escalated", escalate_reason=ev.get("reason"))
    elif kind == "requeue":  # R-4.5.13-6：只有「被排隊擠出」的升級可回到 open，其餘升級原因不動
        if item["state"] != "escalated" or item["escalate_reason"] != DEFERRALS_EXHAUSTED:
            return False
        _reset_life(item)
        item.update(state="open", escalate_reason=None, requeues=item["requeues"] + 1)
    elif kind == "convert":
        item["kind"] = ev["kind"]
        item["check"] = ev.get("check", item["check"])
        item["due"] = ev.get("due", item["due"])
        item["why_not_auto"] = ev.get("why", item["why_not_auto"]) if ev["kind"] in (
            "human", "k1") else item["why_not_auto"]
        item["human_reason"] = ev.get("human_reason") if ev["kind"] == "human" else None
        _reset_life(item)
        item["state"] = _initial_state(ev["kind"])
    elif kind == "snooze":
        item["snooze_until"] = ev.get("until")  # 最新一筆為準；過期自動回到可做（backlog 判）
    elif kind == "claim":
        item["claim"] = {"by": ev["by"], "ts": ev["ts"]}
    return True


def driven_verdict(item: dict, params: dict, now: datetime,
                   sched_exists: Callable[[str], bool | None] | None,
                   run_alive: Callable[[dict], bool | None] | None = None) -> tuple[bool, str]:
    """`driven` 項目的憑證此刻是否有效；回 `(有效, 無效原因)`（DES §3.3 對帳表）。

    `run_alive(start 事件)`：執行者是否還活著（`True`／`False`／`None`＝量不到）。只有明確 `False`
    才判 `run_died`；`None`／未注入一律退回預算界（fail-safe：量不到不得誤判死亡）。"""
    d, s, a = item["drive"], item["start"], item["attempt"]
    at = parse_ts(d.get("at")) if d else None
    if at is None:
        return False, "drive_without_at"
    if a is not None:  # attempt 之後 run-driver 還沒接上後續事件：只給 followup_grace
        ok = now < parse_ts(a["ts"]) + timedelta(minutes=params["followup_grace_minutes"])
        return ok, "" if ok else "followup_lapsed"
    if s is not None:  # 有 start 無 attempt：執行者已死（關機／被殺）立即判死；否則以預算為界
        if run_alive is not None and run_alive(s) is False:
            return False, "run_died"
        ok = now < parse_ts(s["ts"]) + timedelta(minutes=s["budget_minutes"])
        return ok, "" if ok else "run_budget_exceeded"
    if now < at:
        alive = sched_exists(d.get("task", "")) if sched_exists else None
        return (alive is not False), "" if alive is not False else "scheduled_task_missing"
    ok = now < at + timedelta(minutes=params["start_grace_minutes"])
    return ok, "" if ok else "never_started"


def fold(events: list[dict], params: dict, now: datetime,
         sched_exists: Callable[[str], bool | None] | None = None,
         run_alive: Callable[[dict], bool | None] | None = None) -> Folded:
    out = Folded()
    for ev in sorted(events, key=_sort_key):
        item = out.items.get(ev["id"])
        if ev["ev"] == "open":
            if item is None:
                out.items[ev["id"]] = _new_item(ev)
            else:
                out.orphans += 1  # 同 id 重複 open：以第一筆為準
            continue
        if item is None or not _apply(item, ev):
            out.orphans += 1
    for item in out.items.values():
        if item["state"] == "open":
            item["undriven"], item["undriven_reason"] = True, "no_drive"
        elif item["state"] == "driven":
            ok, why = driven_verdict(item, params, now, sched_exists, run_alive)
            item["undriven"], item["undriven_reason"] = (not ok), why
    return out
