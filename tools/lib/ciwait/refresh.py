"""本機補一趟看板：看板沒跟上才派守護（APD §21.12 十二 D3；`ci_wait --board-refresh`）。

WHY：守護一天只排 4 次、GitHub 又常遲到，看板落後是常態；推送前與等到紅燈時由在線的這一端補。界線：
- 只有看板過期／不可信、沒收錄某筆紅、收的是舊的那一次執行、有到點沒做的重跑、有看板之後才完成
  而還沒比過／沒查過 job 層的綠、或看板多收了已不存在的非綠時才派；沒有未結的紅、也沒有沒看過的
  藏紅綠 run 時一次都不派。
- 最近一趟 `RECENT` 內完成就直接讀；正有一趟在跑就等它（超過 `DEAD` 的不算在跑）。
- 任何讀寫失敗只出聲、不拋：呼叫端接著讀看板，讀到什麼由守衛判。
"""

from __future__ import annotations

import json
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta

from . import board as board_mod
from . import gate, hidden, local, population, verdicts
from .ghio import Runner, parse_ts
from .model import (
    HIDDEN,
    SELF_WORKFLOWS,
    TERMINAL,
    Board,
    Policy,
    ReadError,
    State,
    outside,
)

GUARD_FILE = "ci-red-guard.yml"
RECENT, DEAD = timedelta(minutes=10), timedelta(hours=1)
WAIT_SEC, POLL_SEC = 300, 15
_ERRORS = (OSError, subprocess.SubprocessError, ReadError, ValueError, KeyError, TypeError)


def _unseen_green(board: Board, run: Runner, now: datetime) -> str:
    """看板之後才完成的綠 run 有沒有守護還沒做的事：main 上的綠可能修好了未結的紅（修復證明），
    藏紅 workflow 的綠裡可能有紅 job。守護跑過一趟後清單時間前移，同一支不會再觸發。"""
    unsettled = {i.run.workflow for i in board.items
                 if i.state not in TERMINAL and not outside(i.run)}
    looked = set(board.hidden_seen) | {f"{i.run.id}.{i.run.attempt}" for i in board.items
                                       if i.run.conclusion == HIDDEN}
    floor = now - timedelta(days=Policy().rerun_window_days)
    for fact in population.recent_success(run):
        # 守護自己那一趟一定在清單時間之後才完成：它看的是「起跑」在之後的，否則永遠補不完
        seen_at = fact.created_at if fact.workflow in SELF_WORKFLOWS else fact.updated_at
        if seen_at <= board.generated_at:
            continue
        if fact.branch == "main" and fact.workflow in unsettled:
            return f"run {fact.id}（{fact.workflow}）是看板之後的 main 綠，未結的紅還沒比過"
        if (hidden.watched(fact) and fact.created_at >= floor
                and f"{fact.id}.{fact.attempt}" not in looked):
            return f"run {fact.id}（{fact.workflow}）是看板之後的綠，還沒查過裡面有沒有紅 job"
    return ""


def _surplus(board: Board, run: Runner) -> str:
    """看板收著 GitHub 已經沒有的非綠（紀錄被刪）：收工關會判對帳不符，補一趟才清得掉。先比逐結論
    計數，多了才逐筆比（與 `--board-check` 同一把尺）。"""
    listed = Counter(i.run.conclusion for i in board.items
                     if i.run.status == "completed" and i.run.conclusion != HIDDEN)
    if not listed:
        return ""
    counts = population.count_by_conclusion(run)
    if all(n <= counts.get(k, 0) for k, n in listed.items()):
        return ""
    extra = local._diff(board, run)[1]  # noqa: SLF001 — 與獨立對帳同一把尺
    return f"看板多收了 GitHub 沒有的非綠（run {extra[0]} 等 {len(extra)} 筆）" if extra else ""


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
    try:
        why = _unseen_green(board, run, now)
    except ReadError as exc:  # 不知道有沒有漏：當成沒跟上去補，不放行
        why = f"成功清單讀不到：{' '.join(str(exc).split())[:120]}"
    return why or _surplus(board, run)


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


def ensure(run: Runner, *, say: Callable[[str], object], may_dispatch: bool, force: bool = False,
           now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
           sleep: Callable[[float], None] = time.sleep) -> None:
    """看板沒跟上就補一趟（派或等）；不回值，呼叫端接著讀看板。`force`＝自認沒落後也補（沒料到的卡住
    也要有出路，例：守護自己的紅修好後還列著），剛跑過或正在跑照樣不另派。"""
    try:
        try:
            board = board_mod.load(run)
        except ReadError as exc:
            say(f"看板讀不到：{' '.join(str(exc).split())[:200]}")
            board = None
        why = behind(board, run, now()) or ("主控指定補一趟" if force else "")
        if not why:
            if any(i.state not in TERMINAL and not outside(i.run) for i in board.items):
                say("看板已跟上 GitHub，仍有未結的紅；確定修好了卻還列著就加 `--force` 再補一趟")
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
