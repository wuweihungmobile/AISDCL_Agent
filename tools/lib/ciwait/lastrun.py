"""最新那次沒跑成時，照哪一次的結果判（APD §21.12；REQ-AP-CI-46）。

WHY 獨立一檔：重跑會一直排隊（GitHub 收下卻沒排進去）、跑到一半被新推送取消、或領不到機器。那一次
沒有結果，上一次真跑出來的紅卻還在；拿沒跑成的那次當證據，真失敗就變成「沒有程式可修」而被放行＝藏紅。
判準只有一條：最新那次沒跑成 ⇒ 證據取自往回最近一次真的紅過的那次；往回都沒紅過，才輪到「沒跑成」。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from . import capacity, neverstarted
from .ghio import Runner
from .model import Evidence, Item, ReadError, RunFact, stuck_in_queue


def holds(fact: RunFact, old: Item | None) -> bool:
    """手上的證據就是最新這一次的：取過證，次數也沒換過（證據的次數 0＝舊程式沒記）。"""
    return bool(old and old.evidence.collected and old.run.attempt == fact.attempt
                and old.evidence.attempt in (0, fact.attempt))


def of_stuck(fact: RunFact, old: Item | None, run: Runner, now: datetime) -> RunFact:
    """卡在排隊的重跑：手上的證據就是這一次的、或它的 job 都已有結果（GitHub 吞掉重跑時次數不動，job
    還是上一次真跑的），就當成跑完了去取證。真的還在排、一步都沒跑過的原樣返回：保留手上的證據。"""
    from .evidence import _HARD, jobs_of  # noqa: PLC0415 — 它也 import 本檔
    if not stuck_in_queue(fact, now):
        return fact
    red = False  # 取過證的只重查修復證明，用不到結論
    if not holds(fact, old):
        try:
            jobs = jobs_of(fact.id, fact.attempt, run)
        except ReadError:
            return fact
        if not jobs or any(j.get("status") != "completed" for j in jobs):
            return fact
        red = any(j.get("conclusion") in _HARD for j in jobs)
    return replace(fact, status="completed", conclusion="failure" if red else "cancelled")


def went_red(fact: RunFact, jobs: list[dict], run: Runner) -> bool:
    """這一次真的跑出失敗（超時另問）。掛著 failure 也可能是沒跑成：分片沒領到機器、彙總 job 因缺片
    而紅；或帳號付款失敗，每支都一步沒跑。"""
    from .evidence import _HARD, _JOB_OK, _as_dict  # noqa: PLC0415 — 同上
    bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
    return (any(j.get("conclusion") in _HARD for j in bad)
            and not neverstarted.never_started(bad, run)
            and capacity.judge_run(_as_dict(fact, fact.attempt, fact.conclusion or None), run,
                                   jobs=jobs, strict=True) is None)


def red_attempt(fact: RunFact, run: Runner) -> int:
    """往回最近一個真的紅過的 attempt（失敗或超時）；沒有回 0。"""
    from .evidence import _JOB_OK, _timed_out, jobs_of  # noqa: PLC0415 — 同上
    for attempt in range(fact.attempt - 1, 0, -1):
        jobs = jobs_of(fact.id, attempt, run)
        bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
        past = replace(fact, attempt=attempt, conclusion="")  # 那一次的 run 級結論讀不到
        if went_red(past, jobs, run) or _timed_out(bad, run):
            return attempt
    return 0


def judged(fact: RunFact, ev: Evidence) -> RunFact:
    """這份證據說的是哪一次：重查修復證明時要拿那一次的 job 去比，不是沒跑成的那次。"""
    return replace(fact, attempt=ev.judged, conclusion="failure") if ev.judged else fact


def red_jobs(item: Item, run: Runner, read: Callable[..., list[dict]]) -> list[dict]:
    """這筆紅的全部 job：證據取自哪一次就讀哪一次（`read`＝`evidence.jobs_of`）。"""
    fact = judged(item.run, item.evidence)
    return read(fact.id, fact.attempt, run)
