"""沒有修復證明的紅怎麼離開看板：從未進 main 者封存、重複發生的群等 main 綠（APD §21.12 三）。

WHY 獨立一檔：`tick` 管一趟的順序；本檔管「哪些群可以自己收、哪些一再復發只收 `rooted`」。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from . import decide, evidence, population
from .model import (
    E2E_PREFIX,
    ONLY_ROOTED,
    TERMINAL,
    Item,
    Policy,
    ReadError,
    RunFact,
)
from .quota import Meter

#: 一趟至多查幾支紅提交是否進過 main。
LANDING_PER_TICK = 100
#: 同群在這個窗內出現第幾支不同提交起，不再因 main 綠自動解除。
CHRONIC_COMMITS, CHRONIC_WINDOW = 3, timedelta(days=14)


def retire_unlanded(items: list[Item], meter: Meter, now: datetime,
                     say: Callable[[str], None]) -> None:
    """紅提交從未進 main 且分支／PR 已收掉者封存（就地更新）。"""
    todo = [(n, i) for n, i in enumerate(items)
            if i.state not in TERMINAL and i.run.status == "completed" and i.evidence.issue
            and not (i.evidence.on_main or i.evidence.never_landed or i.evidence.repeated)
            and not (i.run.branch == "main" and i.run.event in evidence.PROOF_EVENTS)]
    if not todo:
        return
    try:
        branches, pr_heads = population.live_refs(meter)
    except ReadError as exc:
        say(f"分支／PR 清單讀不到，這趟不判 never_landed：{exc}")
        return
    looked = 0
    for index, item in todo:
        if looked >= LANDING_PER_TICK:
            break
        ev = evidence.landing(item.run, item.evidence, branches, pr_heads, run=meter)
        if ev.never_landed and _real(item) and len(
                {i.run.sha for i in items if i.evidence.group == ev.group and _real(i)}) > 1:
            ev = replace(ev, never_landed=False, repeated=True)
        if ev != item.evidence:
            looked += 1
            fresh = decide.decide(item.run, ev, Policy(), item, now)
            items[index] = replace(fresh, backlog=item.backlog)


def _real(item: Item) -> bool:
    return not item.run.branch.startswith(E2E_PREFIX)


def _chronic(members: list[Item]) -> set[int]:
    """任一 `CHRONIC_WINDOW` 內含 `CHRONIC_COMMITS` 支以上不同提交 ⇒ 那一窗的 run id（已封存的也
    算提交數）。窗以紅的建立時刻定錨，所以事後安靜再久也不會退出。"""
    held: set[int] = set()
    for end in members:
        window = [m for m in members
                  if timedelta(0) <= end.run.created_at - m.run.created_at <= CHRONIC_WINDOW]
        if len({m.run.sha for m in window}) >= CHRONIC_COMMITS:
            held |= {m.run.id for m in window}
    return held


def settled_on_main(items: list[Item], runs: list[RunFact], meter: Meter, now: datetime) -> None:
    """重複發生的群（`repeated`）：群內最新一筆紅之後，main 上同 workflow 的綠含全部紅 job ⇒ 解除
    （就地更新成 `never_landed`）。沒有這個出口，它們拿不到修復證明、會永遠 FIXING。
    一再復發者（`_chronic`）與判過 `rooted` 又紅者不走這個出口，只收 `rooted`。"""
    jobs: dict[int, set[str]] = {}
    for index, item in enumerate(items):
        ev = item.evidence
        if item.state in TERMINAL or not ev.repeated:
            continue
        members = [i for i in items if i.evidence.group == ev.group and _real(i)]
        judged = any(m.evidence.verdict == "rooted" or m.evidence.verdict_at
                     or m.evidence.recurred for m in members)
        if judged or item.run.id in _chronic(members):
            again = "判過根治又紅" if judged else "同一成因一再復發"
            items[index] = replace(item, reason=f"{again}：{ONLY_ROOTED}")
            continue
        if not ev.failed_jobs:
            continue
        newest = max(i.run.created_at for i in members)
        green = max((r for r in runs if r.workflow == item.run.workflow and r.branch == "main"
                     and r.event in evidence.PROOF_EVENTS and r.conclusion == "success"
                     and r.status == "completed" and r.created_at > newest),
                    key=lambda r: r.created_at, default=None)
        if green is None:
            continue
        try:
            if green.id not in jobs:
                jobs[green.id] = {str(j.get("name")) for j in
                                  evidence.jobs_of(green.id, green.attempt, meter)
                                  if j.get("conclusion") == "success"}
        except ReadError:
            continue  # 讀不到就維持待修，下一趟再查
        if set(ev.failed_jobs) <= jobs[green.id]:
            fresh = decide.decide(item.run, replace(ev, repeated=False, never_landed=True),
                                  Policy(), item, now)
            items[index] = replace(fresh, backlog=item.backlog)
