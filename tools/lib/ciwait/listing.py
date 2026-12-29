"""看板這一趟要讀什麼、最少要多少額度（APD §21.12 二；§9.13）。

WHY 獨立一檔：`tick` 管順序；本檔管「清單讀多少、讀到的可不可信、額度夠不夠開工」。界線：
- 平時只讀最近幾頁加看板存量；讀全量：每日一次、逐結論
  計數對不上、有未取證的舊項、有舊 run 要比修復證明。
- 看板項從清單消失就逐支查（上限 `GONE_CHECKS`）；沒查到的留在看板。查得到、清單裡沒有本次
  run、或總數大減而對帳不符 ⇒ `meter.hold`：判不可信且連看板都不更新。
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta

from . import population, quota
from .ghio import gh_read, parse_ts
from .model import TERMINAL, Board, ReadError, RunFact, State, Trust, as_listed
from .quota import Meter

#: 全量讀清單至少一天一次；清單總數比上一版少超過這個比例＝不可信。
FULL_EVERY, SHRINK_LIMIT = timedelta(hours=24), 0.05
#: 比近頁舊的紅比修復證明，至少隔這麼久才做一輪（含為它讀全量）：每趟做會把額度吃滿。
OLDER_EVERY = timedelta(hours=1)
#: 一趟至多逐支查幾筆「看板有、清單沒有」的 run（平均抽）；次數不扣取證預算（`Meter.aside`）。
GONE_CHECKS = 200
#: GitHub 提交頁勾選清單＝`statusCheckRollup`（同名重跑只算最新、不含守護自己的排程 job）。REST
#: `check-runs` 不是同一份：守護每趟掛兩筆在同一提交上，2026-12-30 實測 757 筆對清單 34 項。
_TIP_QUERY = (
    "query($owner:String!,$repo:String!){repository(owner:$owner,name:$repo){"
    'ref(qualifiedName:"refs/heads/main"){target{... on Commit{oid statusCheckRollup{'
    "contexts(first:1){checkRunCountsByState{state count}"
    " statusContextCountsByState{state count}}}}}}}}")
_UNFINISHED = ("IN_PROGRESS", "PENDING", "QUEUED", "WAITING", "EXPECTED")


def _vanished(old: Board, runs: list[RunFact], meter: Meter) -> tuple[str, list[RunFact]]:
    """看板上有、清單沒有的 run：逐支查到 404 才算真的刪了。回 `(清單不可信原因, 沒查到的)`。
    清單整份是空的、或有一支其實還查得到＝清單不全；超過上限沒查到的由呼叫端留在看板。只少了
    看板外的綠（沒有任何一筆會離開看板）不算問題。"""
    if not runs:
        return "清單是空的", []
    listed = {r.id for r in runs}
    gone = sorted((as_listed(i.run) for i in old.items if i.run.id not in listed),
                  key=lambda r: r.id)
    size = min(GONE_CHECKS, len(gone))
    picked = {n * len(gone) // size for n in range(size)}
    for n in sorted(picked):
        meter.aside += 1
        if population.one_run(gone[n].id, meter) is not None:
            return f"run {gone[n].id} 查得到卻不在清單裡", []
    return "", [r for n, r in enumerate(gone) if n not in picked]


def read(old: Board | None, meter: Meter, now: datetime,
         older: Callable[[list[RunFact], datetime], bool] | None = None,
         ) -> tuple[list[RunFact], Trust, int, str]:
    """回 `(清單, 對帳, GitHub 總數, 最近全量時刻)`。清單明顯不對時另設 `meter.hold`。"""
    total, full_at = (old.total, old.full_at) if old else (0, "")
    try:
        got, partial = None, False
        last = parse_ts(full_at) if full_at else None
        if (old and old.trust.ok and old.items and last and now - last < FULL_EVERY
                and not old.hidden_pending):  # 還有綠 run 沒查過 job 層：近頁看不到它們
            known = [as_listed(i.run) for i in old.items]
            waiting = [i.run.created_at for i in old.items
                       if i.state not in TERMINAL and not i.evidence.collected]
            reread = set(old.in_flight) | set(old.sent) | {
                r.id for r in known if r.status != "completed"}
            got = population.fetch_recent(meter, known, reread,
                                          min([old.generated_at - timedelta(hours=2), *waiting]),
                                          older)
            partial = got is not None
        if got is None or (partial and got[2] < total * (1 - SHRINK_LIMIT)):
            runs, trust = population.fetch(meter)  # 增量帶著看板存量，大減時看不出誰不見了
            got, full_at = (runs, trust, len(runs)), now.isoformat(timespec="seconds")
        runs, trust, count = got
        gone_why, unchecked = "", []
        listed = {r.id for r in runs}
        if old and trust.ok and (count < total * (1 - SHRINK_LIMIT)
                                 or any(i.run.id not in listed for i in old.items)):
            gone_why, unchecked = _vanished(old, runs, meter)
            meter.unseen = {r.id for r in unchecked}
    except ReadError as exc:
        return [], Trust(ok=False, reason=" ".join(str(exc).split())[:300]), total, full_at
    mine = int(os.environ.get("GITHUB_RUN_ID") or 0)
    if os.environ.get("GITHUB_WORKFLOW") == "ci-red-guard" and mine not in {r.id for r in runs}:
        meter.hold = f"清單裡沒有正在跑的本次 run {mine}"
    elif gone_why or (count < total * (1 - SHRINK_LIMIT) and not trust.ok):
        meter.hold = f"run 總數自 {total} 掉到 {count}（{gone_why or trust.reason}）"
    if meter.hold:
        return [], Trust(ok=False, reason=meter.hold), total, full_at
    return runs + unchecked, trust, count, full_at


def tip_jobs(meter: Meter) -> str:
    """main 最新提交在 GitHub 提交頁那份勾選清單的略過／取消數（1 次呼叫；讀不到就寫未讀）。"""
    head = "main 最新提交 job 層"
    try:
        got = gh_read(["gh", "api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}",
                       "-f", f"query={_TIP_QUERY}"], meter)
        commit = got["data"]["repository"]["ref"]["target"]
        sha, rollup = commit["oid"][:12], commit["statusCheckRollup"]
        if rollup is None:
            return f"{head}（{sha}）：還沒有任何檢查"
        count: Counter[str] = Counter()
        for kind in ("checkRunCountsByState", "statusContextCountsByState"):
            for row in rollup["contexts"][kind]:
                count[row["state"]] += row["count"]
    except (ReadError, KeyError, TypeError):
        return f"{head}：額度不足或讀不到，未讀"
    running = sum(count[s] for s in _UNFINISHED)
    more = f"，另有 {running} 項還在跑" if running else ""
    return f"{head}：略過 {count['SKIPPED']}、取消 {count['CANCELLED']}{more}（{sha}）"


def age_of(stamp: str, now: datetime) -> timedelta | None:
    """距 `stamp` 多久；沒有紀錄回 None。"""
    last = parse_ts(stamp) if stamp else None
    return now - last if last else None


def head_floor(runs: list[RunFact]) -> datetime | None:
    """近幾頁涵蓋到的最舊建立時刻；清單不超過近頁＝None（沒有「更舊的」）。"""
    window = population.HEAD_PAGES * population.PER_PAGE
    if len(runs) <= window:
        return None
    return sorted((r.created_at for r in runs), reverse=True)[window - 1]


def minimum_quota(old: Board | None, now: datetime) -> int:
    """這一趟最少要多少額度：固定開銷（清單頁）＋依待辦量的寫入預留。可能讀全量的趟次（有未取證
    項，或距上次舊紅比對滿 `OLDER_EVERY` 且有紅等修復證明）另加整份清單頁。"""
    pages = population.HEAD_PAGES
    age = age_of(old.full_at, now) if old else None
    proof = age_of(old.proof_at, now) if old else None
    due = proof is None or proof >= OLDER_EVERY
    whole = (old.total if old else 0) // population.PER_PAGE + 2
    items = old.items if old else []
    if old is None or age is None or age >= FULL_EVERY:
        pages = max(pages, whole)
    elif any(i.state not in TERMINAL and not i.evidence.fix
             and (not i.evidence.collected or due) for i in items):
        pages += whole  # 先讀近頁，發現不夠才改全量：兩段都要算
    groups = {i.evidence.group for i in items if i.action == "open_group"}
    reruns = {i.run.workflow for i in items if i.state is State.RERUN and i.action}
    return quota.BASE_OVERHEAD + pages + quota.write_reserve(groups=len(groups),
                                                             reruns=len(reruns))
