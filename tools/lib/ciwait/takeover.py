"""期限從哪裡起算，以及守衛接手舊程式寫的看板（APD §21.12 十一；§9.13 (k)）。

WHY：①看板先上線、守衛後合入。舊程式標的「已修好」沒有證明欄、「已根治」沒有測試證據，兩者又都是終
態，不重看就永遠擋（S9 P1-1）。所以近 30 天內的舊標記：「已修好」每趟排進重查，證明得了就補上證明、
證明不了就回到待修並寫出缺什麼；「已根治」放回待判，由 `groups` 照當時記下的修復提交重驗一次。②看板
分支被刪掉重建時，期限若從重建那一刻起算，逾期的紅可以反覆洗寬限（S9 P2-7）。所以上線時刻取固定
Issue 的建立時刻，重建後逐筆的起點取「上線時刻與 run 建立時刻較晚者」。

接手期的寬限（`deadline`）：守衛版程式還沒寫過這份看板之前（`Board.guarded_at` 空），舊標記與等重跑
的外部因素一律先不擋；接手後給 `GRACE`，讓會逐支列出測試名的 CI 跑完一輪、證明不了的有時間判定。這段
寬限不會重來：只給接手那一趟從舊看板帶過來的（`Evidence.reopened`），新建或重建的看板都沒有。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .ghio import parse_ts
from .model import NEVER_STARTED, Board, Evidence, Item, Policy, RunFact, State

#: 接手後給舊標記多久補證明。macOS 沒機器時一輪 CI 可能拖上大半天。
GRACE = timedelta(hours=24)
#: 等 GitHub 恢復的成因（重跑就可能轉綠）。
EXTERNAL = ("cloud-capacity", "external", NEVER_STARTED)
#: 有舊標記待補時，為比修復證明重讀整份清單至少隔多久（平時一小時）。
RECHECK_EVERY = timedelta(minutes=15)


def _young(run: RunFact, now: datetime) -> bool:
    return now - run.created_at < timedelta(days=Policy().rerun_window_days)


def unproven_fix(item: Item, now: datetime) -> bool:
    """舊程式標的修復證明：有綠、沒有「原測試跑過」的證明欄。滿 30 天的守衛不採計，不重查。"""
    fix = item.evidence.fix
    return fix is not None and not fix.tests and _young(item.run, now)


def unproven_verdict(item: Item, now: datetime) -> bool:
    """舊程式收下的根治判定：封存了，但沒有測試證據。"""
    ev = item.evidence
    return (item.state is State.ARCHIVED and ev.verdict == "rooted" and ev.covered
            and not ev.verdict_proof and _young(item.run, now))


def reopen(item: Item, now: datetime, *, rechecked: bool, inherited: bool = False) -> Item:
    """舊標記放掉終態，讓 `decide` 照新證據重判。「已修好」要這趟真的重查到了才放（`rechecked`）；
    「已根治」直接放回待判，判定由 `groups` 重驗後再套回來。`inherited`＝接手那一趟：舊程式只挑最
    舊的先重跑，別支可能已經等過頭，所以等重跑的外部因素也給接手寬限。"""
    if inherited and item.state is State.RERUN and item.evidence.category in EXTERNAL:
        return replace(item, evidence=replace(item.evidence, reopened=True))
    if unproven_verdict(item, now):
        ev = replace(item.evidence, verdict="", covered=False, reopened=True)
        return replace(item, state=State.TRIAGE, evidence=ev)
    if rechecked and unproven_fix(item, now):
        return replace(item, state=State.TRIAGE)
    return item


def first_seen(run: RunFact, started_at: str) -> datetime:
    """重建看板時這一筆的期限起點：上線時刻與 run 建立時刻較晚者（不是重建那一刻）。"""
    online = parse_ts(started_at) if started_at else None
    return max(online, run.created_at) if online else run.created_at


def seed(run: RunFact, started_at: str, backlog: bool) -> Item:
    """重建時給 `decide` 當「上一版」的空項：只帶期限起點與歷史旗標。"""
    first = first_seen(run, started_at)
    return Item(run=run, state=State.TRIAGE, owner="", action="", reason="", first_seen=first,
                due=None, triage_due=first, term_due=first, backlog=backlog, evidence=Evidence())


def is_history(run: RunFact, started_at: str, now: datetime, *, still_red: bool) -> bool:
    """重建時算不算歷史積壓：看板上線前建立、之後已經轉綠的，或已超過重跑窗的（與首次匯入同一套）。"""
    online = parse_ts(started_at) if started_at else None
    return not _young(run, now) or (
        online is not None and run.created_at < online and not still_red)


def deadline(item: Item, board: Board, now: datetime) -> datetime:
    """沒有理由的紅最晚何時要處理完（守衛用）。接手期的寬限見檔頭。"""
    due = item.term_due if item.backlog else item.triage_due
    since = parse_ts(board.guarded_at) if board.guarded_at else None
    #: 舊程式不記「排隊中」：等重跑的外部因素看不出是在排隊還是沒人管
    blurred = since is None and item.state is State.RERUN and item.evidence.category in EXTERNAL
    if not (blurred or item.evidence.reopened or unproven_fix(item, now)
            or unproven_verdict(item, now)):
        return due
    return max(due, since + GRACE) if since else max(due, now)
