"""這一趟因為暫時讀寫不到 GitHub 而沒更新完：記在看板上，不讓守護自己變紅（APD §21.12 十一）。

WHY：GitHub 偶發 5xx、逾時時守護自己的 run 變紅，等於自己製造非綠（QA S2 P1-6）。但不得因此把真失敗
藏起來：連續超過 `LIMIT` 照樣變紅；看板時間不動，滿 `gate.STALE_HOURS` 各關判不出、一律擋下。憑證
失效、權限不足、GitHub 拒絕重跑、對帳不符都不算暫時（`ghio.transient`）。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from . import board
from .ghio import parse_ts
from .model import Board, ReadError
from .quota import Meter

#: 連續這麼久都沒更新完就不再當暫時。
LIMIT = timedelta(hours=2)


def mark(state: Board, old: Board | None, misses: list[str], now: datetime) -> bool:
    """把「這趟沒更新完」記在看板上（沒有就清空）；回是否已連續超過 `LIMIT`。"""
    state.missed_why = misses[0][:200] if misses else ""
    state.missed_since = ((old.missed_since if old else "") or now.isoformat(timespec="seconds")
                          ) if misses else ""
    since = parse_ts(state.missed_since) if misses else None
    return since is not None and now - since > LIMIT


def save_quietly(state: Board, meter: Meter, say: Callable[[str], None]) -> None:
    try:
        board.save(state, meter)
    except ReadError as exc:
        say(f"看板補記失敗：{exc}")
