"""非綠守衛「只出聲、不擋」的提示（APD §21.12 十一）。擋不擋的判準全在 `gate`。"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import board as board_mod
from . import takeover
from .evidence import SIGNAL_DAYS
from .ghio import parse_ts
from .model import Board, Item, RunFact


def standing(board: Board, now: datetime, floor: datetime) -> tuple[list[str], int, int]:
    """不擋但每次都說的三件事；回 `(提示, 近 30 天被刪掉幾筆, 換機器才綠幾筆)`。"""
    notes = []
    if not board.guarded_at and any(takeover.unproven_fix(i, now) for i in board.items):
        notes.append("看板還是舊程式寫的：它標「已修好」的項沒有證明，守衛推上 main 後由守護重新"
                     "取證")
    gone = [r for r in board.resolved if r.get("how") == "deleted" and r.get("created_at")
            and (parse_ts(r["created_at"]) or floor) > floor]
    if gone:  # 刪掉不是轉綠：不擋（刪除要掌舵者開政策），但每次都說
        notes.append(f"📣 近 30 天有 {len(gone)} 筆非綠的執行紀錄被刪掉，不是轉綠："
                     + "、".join(str(r["id"]) for r in gone[:10]))
    hopped: dict[int, list[str]] = {}
    since = now - timedelta(days=SIGNAL_DAYS)
    for row in board.signals:
        if row.get("moved") and (parse_ts(row.get("at")) or since) > since:
            test = str(row.get("key")).split("|", 2)[-1] or "（抽不到名字）"
            hopped.setdefault(row["run"], []).append(f"{row['moved']}／{test}")
    if hopped:  # 只出聲不擋：可能只是偶發，也可能是只在原機型壞的真缺陷
        notes.append(f"📣 近 {SIGNAL_DAYS} 天有 {len(hopped)} 筆第一次真的失敗、換機器才綠："
                     + "；".join(f"run {rid}：{'、'.join(rows)}"
                                 for rid, rows in list(hopped.items())[:10]))
    return notes, len(gone), len(hopped)


def no_machine(fact: RunFact, item: Item, now: datetime) -> str:
    """排不到機器沒有總時限（GitHub 缺貨時擋下推送也變不出機器），所以等超過一天就每次點名：可能是機
    型寫錯，不能安靜地等到滿 30 天。"""
    hours = (now - item.first_seen).total_seconds() / 3600
    return (f"📣 run {fact.id}（{fact.workflow}）排不到機器已 {hours:.0f} 小時、重跑過 "
            f"{max(0, fact.attempt - 1)} 次；不擋，但要查 `runs-on` 的機型是不是還在 {fact.url}")


def foreign(fact: RunFact, now: datetime) -> str:
    """外部 PR 不擋 main，但每次都出聲：核准要掌舵者按，放著沒人會知道。"""
    hours = (now - fact.created_at).total_seconds() / 3600
    todo = ("等掌舵者核准或關掉 PR" if fact.conclusion == "action_required"
            else f"結論 {fact.conclusion}，由對方修或關掉 PR")
    return (f"📣 run {fact.id}（{fact.workflow}）是外部 PR（{board_mod.safe_text(fact.head_repo)}:"
            f"{board_mod.safe_text(fact.branch)}），{hours:.0f} 小時，{todo}；不擋 main {fact.url}")
