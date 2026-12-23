"""可自主積壓：OIR `kind=work` 的「現在可以做哪幾件」（第七類停；設計 §2.2）。

WHY：`human` 曾是開發工作的停車場（完成閘只數 undriven，human／listed 都算有人管），主控自認完成、
積壓在、額度足卻閒置六小時。`work` 是主控可自主完成的工作，狀態 `queued`（不算 undriven）；本檔回答
「此刻哪些可做」＝ queued ∧ 無未到期 snooze ∧ 非他 session 有效 claim。純函式為主；`load` 只讀帳本、
不開子行程；讀不到回 `None`（呼叫端 fail-open）。由 `sessionctl/idlework.py` 以參數注入使用
（sessionctl 不 import 本套件）。
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import fold as oi_fold
from . import gate
from . import ledger as oi_ledger

#: CI 缺陷群積壓項的 scope（`ciwait/local.py::SCOPE`；套件間不互相 import，測試鎖相等）。
CI_SCOPE = "ci-board"


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    source: str
    opened: str
    ci: dict | None = None  # 只有 CI 項帶：{sha, workflows, branch, category, brief}


def _ci_view(item: dict) -> dict | None:
    if not oi_fold.is_ci(item):
        return None
    check, last = item["check"], item.get("ci_last") or {}
    return {"sha": check["ci"], "workflows": check["workflows"],
            "branch": check.get("branch") or "main",
            "category": last.get("category") or item.get("category"), "brief": item.get("brief"),
            "ci_state": last.get("ci_state")}


def _snoozed(item: dict, now: datetime) -> bool:
    until = oi_ledger.parse_ts(item.get("snooze_until"))
    return until is not None and until > now


def _claimed_by_other(item: dict, sid: str, now: datetime,
                      claim_alive: Callable[[str], bool | None] | None) -> bool:
    """他人的 claim 只在對方「還活著」時有效：`claim_alive(by)` 明確回 True／False 就照它；
    未注入或量不到（`None`）退回 claim 時間戳＋`CLAIM_TTL_MIN`（防搶同一項，過期自然釋放）。"""
    claim = item.get("claim")
    if not claim or claim["by"] == f"sid:{sid}":
        return False
    alive = claim_alive(claim["by"]) if claim_alive else None
    if alive is not None:
        return alive
    at = oi_ledger.parse_ts(claim["ts"])
    return at is not None and now < at + timedelta(minutes=oi_ledger.CLAIM_TTL_MIN)


def actionable(state: gate.State | None, sid: str, now: datetime,
               claim_alive: Callable[[str], bool | None] | None = None) -> list[Item]:
    """可自主做的積壓，依 (opened, id) 排序。`state` 為 `None`（讀不到）回空清單。"""
    if state is None:
        return []
    rows = [i for i in state.work
            if not _snoozed(i, now) and not _claimed_by_other(i, sid, now, claim_alive)]
    rows.sort(key=lambda i: (i.get("scope") != CI_SCOPE, i["opened"], i["id"]))  # CI 類先做
    return [Item(i["id"], i["title"], i["source"], i["opened"], _ci_view(i)) for i in rows]


def load(root: Path | None = None, now: datetime | None = None, sid: str = "",
         claim_alive: Callable[[str], bool | None] | None = None) -> list[Item] | None:
    """讀帳本→fold→`actionable`；OIR 讀不到回 `None`（與「讀到了、沒有積壓」的空清單分得開）。"""
    at = now or datetime.now().astimezone()
    state = gate.load_state(root, at)
    return None if state is None else actionable(state, sid, at, claim_alive)


def do_backlog(a, params, now) -> int:
    """`openitems backlog [--json] [--sid]`：末行 `OPENITEMS_BACKLOG=n=<N> top=<id|none>`，恆 rc 0；
    讀不到末行 `OPENITEMS_BACKLOG=unreadable`（呼叫端據此退回舊行為，不當成「沒有積壓」）。"""
    sid = a.sid or os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    items = load(a.root, now, sid)
    if items is None:
        sys.stdout.write("OPENITEMS_BACKLOG=unreadable\n")
        return 0
    if a.json:
        # 非 CI 項的形狀與舊版逐鍵相同（不帶 ci 鍵）
        rows = [{k: v for k, v in i.__dict__.items() if k != "ci" or v is not None} for i in items]
        sys.stdout.write(json.dumps(rows, ensure_ascii=False) + "\n")
    else:
        for i in items:
            sys.stdout.write(f"{i.id}｜{i.title}｜{i.source}\n")
    top = items[0].id if items else "none"
    sys.stdout.write(f"OPENITEMS_BACKLOG=n={len(items)} top={top}\n")
    return 0
