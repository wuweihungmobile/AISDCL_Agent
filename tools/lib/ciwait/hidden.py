"""run 綠、裡面有 job 紅：逐支查 job 層，找到的當成非綠列入看板（APD §21.12 十一）。

WHY：job 層 `continue-on-error` 讓 GitHub 的結論是 success，看板母體（結論≠success）看不到（QA S2
P1-7）。哪些 workflow 有這種 job 寫在 `model.HIDDEN_WORKFLOWS`，由 `test_ci_hidden_red_lock` 對照
workflow 檔。每支綠 run 每次執行只查一次（`Board.hidden_seen`）；沒查完的支數記在
`Board.hidden_pending`，守衛看到 >0 就判不出。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from . import evidence
from .model import HIDDEN, HIDDEN_WORKFLOWS, Item, Policy, ReadError, RunFact
from .quota import Meter

#: 記住幾支查過的（30 天內這幾支 workflow 的綠遠少於此）。
KEEP_SEEN = 3000
_BAD = frozenset({"failure", "timed_out", "cancelled"})


def _watched(fact: RunFact) -> bool:
    events = HIDDEN_WORKFLOWS.get(fact.workflow)
    return (events is not None and (not events or fact.event in events)
            and fact.status == "completed" and fact.conclusion == "success")


def scan(runs: list[RunFact], prior: dict[int, Item], seen: list[str], meter: Meter,
         now: datetime) -> tuple[list[RunFact], list[str], int]:
    """回 `(藏著紅的 run，結論改成 HIDDEN；查過的；還沒查的支數)`。讀不到的那支留給下一趟。"""
    floor = now - timedelta(days=Policy().rerun_window_days)
    done, found, pending = set(seen), [], 0
    for fact in sorted((r for r in runs if _watched(r)), key=lambda f: -f.id):
        known = prior.get(fact.id)
        if known and known.run.conclusion == HIDDEN and known.run.attempt == fact.attempt:
            found.append(replace(fact, conclusion=HIDDEN))
            continue
        key = f"{fact.id}.{fact.attempt}"
        if key in done or fact.created_at < floor:
            continue
        if meter.exhausted:
            pending += 1
            continue
        try:
            jobs = evidence.jobs_of(fact.id, fact.attempt, meter)
        except ReadError as exc:
            if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):  # 紀錄已被 GitHub 清掉，不會再有
                done.add(key)
            else:
                pending += 1
            continue
        if any(j.get("conclusion") in _BAD for j in jobs):
            found.append(replace(fact, conclusion=HIDDEN))
        else:
            done.add(key)
    return found, sorted(done, key=lambda k: int(k.split(".")[0]))[-KEEP_SEEN:], pending
