"""根治判定的紀錄：住在看板分支，由 `--board-verdict` 驗過才寫；Issue 的標籤與內文只是顯示
（APD §21.12 四；§9.13 (k)）。

WHY 兩件事一起解：紀錄放在 Issue 內文時，有寫入權的人手改第二行就算根治（S9 P2-9）；而且要等守護讀
到、再跑一趟才歸檔，判定完在本機重判仍被同一筆推回（主控 2026-12-25 實況）。放在看板分支，寫得進去的
只有程式，守衛讀看板那一次就看得到（`apply`），不必等守護，也不多打 API。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from . import board as board_mod
from .ghio import Runner, parse_ts
from .model import TERMINAL, Board, Item, State

#: 看板剛好被守護寫過（非快進）時重讀重寫幾次。
WRITE_TRIES = 3
OLD_BOARD = ("看板還是舊程式寫的：守衛推上 main、守護跑過一趟之後再下判定"
             "（現在寫進去，線上的舊守護會讀不懂看板）")


@dataclass(frozen=True)
class Verdict:
    fix: str                 # 修復提交
    at: datetime             # 判定時刻
    proof: str               # 驗過的測試證據（哪支綠 run、怎麼證明）
    runs: frozenset[int]     # 判定當下驗過的紅


def find(rows: list[dict], issue: int) -> Verdict | None:
    """這一群的判定；沒有、或那一列缺東西（不是本程式寫的）回 None。"""
    for row in rows:
        at = parse_ts(row.get("at")) if row.get("issue") == issue else None
        if at and row.get("fix") and row.get("proof") and isinstance(row.get("runs"), list):
            return Verdict(str(row["fix"]), at, str(row["proof"]), frozenset(row["runs"]))
    return None


def drop(rows: list[dict], issue: int) -> bool:
    """撤掉這一群的判定；回有沒有東西可撤。"""
    kept = [r for r in rows if r.get("issue") != issue]
    changed = len(kept) != len(rows)
    rows[:] = kept
    return changed


def put(rows: list[dict], issue: int, fix: str, at: str, proof: str, runs: Iterable[int]) -> bool:
    drop(rows, issue)
    rows.append({"issue": issue, "fix": fix, "at": at, "proof": proof, "runs": sorted(runs)})
    return True


def write(run: Runner, change: Callable[[list[dict]], bool]) -> str:
    """改看板上的判定並存回；回失敗原因（空＝寫成了或本來就不用改）。讀不到看板 raise `ReadError`。
    """
    for _ in range(WRITE_TRIES):
        state = board_mod.load(run)
        if state is None:
            return "看板不存在"
        if not state.guarded_at:
            return OLD_BOARD
        if not change(state.verdicts) or board_mod.save(state, run):
            return ""
    return "看板一直有別的寫入者，稍後再下一次"


def merge(base: list[dict], mine: list[dict], theirs: list[dict]) -> list[dict]:
    """守護與人工判定都改過判定列時的三方合併：`base` 之後別人動過的那幾群照別人的（剛驗過），其餘照
    守護這一趟的。"""
    old, ours, new = ({r.get("issue"): r for r in rows} for rows in (base, mine, theirs))
    picked = ((new if new.get(n) != old.get(n) else ours).get(n) for n in {**old, **new, **ours})
    return [row for row in picked if row]


def save_over(state: Board, run: Runner) -> bool:
    """存守護這一趟的看板。被人工判定搶先寫了（除了判定列，跟自己上次讀寫的一字不差）就併進來再存，
    不整趟重算；別的也變了（別支守護、記下刪除的）、或連搶 `WRITE_TRIES` 次都輸，回 False。"""
    for _ in range(WRITE_TRIES):
        mine = board_mod.seen(run)
        if board_mod.save(state, run):
            return True
        now = board_mod.load(run)
        if mine is None or now is None or replace(now, verdicts=mine.verdicts) != mine:
            return False
        state.verdicts = merge(mine.verdicts, state.verdicts, now.verdicts)
    return False


def _covers(board: Board, item: Item, got: Verdict) -> bool:
    """這筆是判定當下驗過的紅，而且判定之後同群沒有新紅（有就是復發：判定作廢，由守護撤掉）。以成因群認，
    新紅還沒編到 Issue 也算。"""
    return item.run.id in got.runs and not any(
        i.evidence.group == item.evidence.group and i.run.created_at >= got.at
        for i in board.items)


def apply(board: Board) -> Board:
    """投影：判定過、守護還沒歸檔的紅先當成已封存。守衛、簡報、派修、`--group-status` 共用，判定完在
    本機重判就認得；看板上的原始狀態不動，歸檔仍由守護做。"""
    items = list(board.items)
    for n, item in enumerate(items):
        got = find(board.verdicts, item.evidence.issue) if item.evidence.issue else None
        if got is None or item.state in TERMINAL or not _covers(board, item, got):
            continue
        seen = replace(item.evidence, verdict="rooted", covered=True, verdict_fix=got.fix,
                       verdict_at=got.at.isoformat(), verdict_proof=got.proof)
        items[n] = replace(item, state=State.ARCHIVED, owner="", action="", due=None,
                           reason="已判定根治，等守護歸檔", evidence=seen)
    return replace(board, items=items)
