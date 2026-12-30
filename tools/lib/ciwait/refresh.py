"""本機補一趟看板：看板沒跟上才派守護（APD §21.12 十二 D3；`ci_wait --board-refresh`）。

WHY：守護一天只排 4 次、GitHub 又常遲到，看板落後是常態；推送前與等到紅燈時由在線的這一端補。界線：
- 只有看板過期／不可信、沒收錄某筆紅、收的是舊的那一次執行、或有到點沒做的重跑時才派；全綠且
  看板新鮮時一次都不派。
- 最近一趟 `RECENT` 內完成就直接讀；正有一趟在跑就等它（超過 `DEAD` 的不算在跑）。
- 任何讀寫失敗只出聲、不拋：呼叫端接著讀看板，讀到什麼由守衛判。
"""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from . import board as board_mod
from . import gate, verdicts
from .ghio import Runner, parse_ts
from .model import TERMINAL, Board, ReadError, State, outside

GUARD_FILE = "ci-red-guard.yml"
RECENT, DEAD = timedelta(minutes=10), timedelta(hours=1)
WAIT_SEC, POLL_SEC = 300, 15
_ERRORS = (OSError, subprocess.SubprocessError, ReadError, ValueError, KeyError, TypeError)


def behind(board: Board | None, run: Runner, now: datetime) -> str:
    """看板哪裡沒跟上；空字串＝不用補。"""
    if why := gate._unknown(board, now):  # noqa: SLF001 — 與守衛同一把「判不出」的尺
        return why
    board = verdicts.apply(board)
    items = {i.run.id: i for i in board.items}
    for fact in gate.live_reds(board, run, now):
        if outside(fact) or fact.status != "completed":
            continue
        item = items.get(fact.id)
        if item is None:
            return f"看板沒收錄 run {fact.id}（{fact.workflow}）"
        if item.run.attempt != fact.attempt:
            return f"看板收的是 run {fact.id} 舊的那一次執行"
        if item.state not in TERMINAL and not item.evidence.collected:
            return f"run {fact.id} 還沒取證"
        due = gate.retry_due(item)
        if item.state is State.RERUN and due and now > due:
            return f"run {fact.id} 到點該重跑還沒有人做"
    return ""


def _latest(run: Runner) -> dict | None:
    """守護最新一趟；沒有回 None。"""
    rc, out, err = run(["gh", "run", "list", "--workflow", GUARD_FILE, "--limit", "1",
                        "--json", "databaseId,status,conclusion,createdAt,updatedAt"])
    if rc != 0:
        raise ReadError(f"守護紀錄讀不到：{err.strip()[:200]}")
    rows = json.loads(out)
    return rows[0] if rows else None


def _wait(run: Runner, floor: int, say: Callable[[str], object],
          sleep: Callable[[float], None]) -> None:
    """等 id ≥ `floor` 的那趟跑完，上限 `WAIT_SEC`。"""
    for _poll in range(WAIT_SEC // POLL_SEC):
        sleep(POLL_SEC)
        got = _latest(run)
        if got and got["databaseId"] >= floor and got["status"] == "completed":
            say(f"守護 run {got['databaseId']} 跑完：{got['conclusion']}")
            return
    say(f"守護 {WAIT_SEC // 60} 分內沒跑完，先讀現在的看板")


def ensure(run: Runner, *, say: Callable[[str], object], may_dispatch: bool,
           now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
           sleep: Callable[[float], None] = time.sleep) -> None:
    """看板沒跟上就補一趟（派或等）；不回值，呼叫端接著讀看板。"""
    try:
        try:
            board = board_mod.load(run)
        except ReadError as exc:
            say(f"看板讀不到：{' '.join(str(exc).split())[:200]}")
            board = None
        why = behind(board, run, now())
        if not why:
            return
        if not may_dispatch:
            say(f"看板沒跟上（{why}）；本環境（測試／CI）不派守護")
            return
        last = _latest(run)
        done = bool(last) and last["status"] == "completed"
        if last and not done and now() - parse_ts(last["createdAt"]) < DEAD:
            say(f"看板沒跟上（{why}）；守護正有一趟在跑，等它")
            _wait(run, last["databaseId"], say, sleep)
        elif done and now() - parse_ts(last["updatedAt"]) < RECENT:
            say(f"看板沒跟上（{why}）；守護 {RECENT.seconds // 60} 分內剛跑過"
                f"（{last['conclusion']}），不另派")
        else:
            rc, _out, err = run(["gh", "workflow", "run", GUARD_FILE, "--ref", "main"])
            if rc != 0:
                say(f"守護派不出去：{err.strip()[:200]}")
                return
            say(f"看板沒跟上（{why}）；已派守護一趟，等它跑完")
            _wait(run, last["databaseId"] + 1 if last else 0, say, sleep)
    except _ERRORS as exc:
        say(f"補看板沒做成：{type(exc).__name__} {' '.join(str(exc).split())[:200]}")


__all__ = ["behind", "ensure"]
