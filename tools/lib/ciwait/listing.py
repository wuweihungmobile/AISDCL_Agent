"""看板這一趟要讀什麼、最少要多少額度（APD §21.12 二；§9.13）。

WHY 獨立一檔：`tick` 管順序；本檔管「清單讀多少、讀到的可不可信、額度夠不夠開工」。界線：
- 平時只讀最近幾頁加看板存量；讀全量：每日一次、逐結論
  計數對不上、有未取證的舊項、有舊 run 要比修復證明。
- 清單裡沒有本次 run、或總數比上一版大減 ⇒ `meter.hold`：判不可信且連看板都不更新。
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime, timedelta

from . import actuate, evidence, population, quota
from .ghio import parse_ts
from .model import TERMINAL, Board, ReadError, RunFact, State, Trust
from .quota import Meter

#: 全量讀清單至少一天一次；清單總數比上一版少超過這個比例＝不可信。
FULL_EVERY, SHRINK_LIMIT = timedelta(hours=24), 0.05


def read(old: Board | None, meter: Meter, now: datetime,
         older: Callable[[list[RunFact], datetime], bool] | None = None,
         ) -> tuple[list[RunFact], Trust, int, str]:
    """回 `(清單, 對帳, GitHub 總數, 最近全量時刻)`。清單明顯不對時另設 `meter.hold`。"""
    total, full_at = (old.total, old.full_at) if old else (0, "")
    try:
        got = None
        last = parse_ts(full_at) if full_at else None
        if old and old.trust.ok and old.items and last and now - last < FULL_EVERY:
            known = [i.run for i in old.items]
            waiting = [i.run.created_at for i in old.items
                       if i.state not in TERMINAL and not i.evidence.collected]
            reread = set(old.in_flight) | set(old.sent) | {
                r.id for r in known if r.status != "completed"}
            got = population.fetch_recent(meter, known, reread,
                                          min([old.generated_at - timedelta(hours=2), *waiting]),
                                          older)
        if got is None:
            runs, trust = population.fetch(meter)
            got, full_at = (runs, trust, len(runs)), now.isoformat(timespec="seconds")
    except ReadError as exc:
        return [], Trust(ok=False, reason=" ".join(str(exc).split())[:300]), total, full_at
    runs, trust, count = got
    mine = int(os.environ.get("GITHUB_RUN_ID") or 0)
    if os.environ.get("GITHUB_WORKFLOW") == "ci-red-guard" and mine not in {r.id for r in runs}:
        meter.hold = f"清單裡沒有正在跑的本次 run {mine}"
    elif count < total * (1 - SHRINK_LIMIT):
        meter.hold = f"run 總數自 {total} 掉到 {count}"
    if meter.hold:
        return [], Trust(ok=False, reason=meter.hold), total, full_at
    return runs, trust, count, full_at


def tip_jobs(old: Board | None, runs: list[RunFact], meter: Meter) -> tuple[str, str]:
    """main 最新提交各 run 的 job 層略過／取消數（看板母體只算 run，這行讓人對得上勾選清單）。
    回 `(算自哪些 run, 那一行)`。"""
    sha = actuate._main_tip(runs)  # noqa: SLF001
    latest: dict[str, RunFact] = {}
    for fact in sorted(runs, key=lambda f: f.id):
        if fact.sha == sha and fact.branch == "main" and fact.status == "completed":
            latest[fact.workflow] = fact
    if not latest:
        return "", ""
    key = f"{sha}:" + ",".join(f"{f.id}.{f.attempt}" for f in sorted(latest.values(),
                                                                     key=lambda f: f.id))
    if old and old.tip_key == key:
        return key, old.tip_jobs
    head = f"main 最新提交 job 層（{sha[:12]}）"
    try:
        found = [str(j.get("conclusion")) for f in latest.values()
                 for j in evidence.jobs_of(f.id, f.attempt, meter)]
    except ReadError:
        return "", f"{head}：額度不足或讀不到，未讀"
    return key, (f"main 最新提交 job 層：略過 {found.count('skipped')}、取消 "
                 f"{found.count('cancelled')}（{sha[:12]}）")


def minimum_quota(old: Board | None, now: datetime) -> int:
    """這一趟最少要多少額度：固定開銷（清單頁）＋依待辦量的寫入預留。"""
    pages = population.HEAD_PAGES
    last = parse_ts(old.full_at) if old and old.full_at else None
    if old is None or last is None or now - last >= FULL_EVERY:
        pages = max(pages, (old.total if old else 0) // population.PER_PAGE + 2)
    items = old.items if old else []
    groups = {i.evidence.group for i in items if i.action == "open_group"}
    reruns = {i.run.workflow for i in items if i.state is State.RERUN and i.action}
    return quota.BASE_OVERHEAD + pages + quota.write_reserve(groups=len(groups),
                                                             reruns=len(reruns))
