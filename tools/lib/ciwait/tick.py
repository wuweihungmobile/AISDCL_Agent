"""看板的一趟：母體 → 取證 → 判定 → 缺陷群 → 重跑 → 寫看板與固定 Issue（APD §21.12；§9.13）。

WHY：各步的判準各住各的模組，本檔只管順序與三條界線：
- 母體或對帳讀不到 ⇒ 整趟 `unknown`，上一份清單與它的時間原樣保留；單筆取證讀不到只讓該筆
  維持 TRIAGE 並記原因。
- API 配額以**呼叫次數**計（每趟上限 `CALL_CAP`，再受 `rate_limit` 剩餘額度限制）；用完就停，
  半套的證據不寫入，留給下一趟。
- `dry_run` 一個字都不寫出去。
任何輸出的 CI 狀態只有 `CI_BOARD=` 這一行。
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from . import actuate, board, decide, evidence, population
from .ghio import Runner, parse_ts
from .model import TERMINAL, Board, Evidence, Item, Policy, ReadError, RunFact, State, Trust

#: 雲端每趟 API 呼叫上限（`GITHUB_TOKEN` 每小時 1000 次）。
CALL_CAP = 600
#: 取證之後還要重跑、開 Issue、寫看板；`rate_limit` 剩餘額度至少替這些留這麼多。
CALL_RESERVE = 100
#: 取證預算裡留給偶發信號的上限（否則歷史積壓會一直把它擠掉）。
SIGNAL_RESERVE = 100
#: 內容不會變的查詢（同提交的 compare、某 attempt 的 job 與 log）跨筆快取。
_CACHEABLE = ("/compare/", "/attempts/", "/actions/jobs/")


class Meter:
    """數 gh 呼叫、快取不變的查詢；`limit` 有值且用完 ⇒ `ReadError`。"""

    def __init__(self, run: Runner) -> None:
        self._run, self._lock, self._cache = run, threading.Lock(), {}
        self.calls, self.limit, self.exhausted = 0, None, False

    def __call__(self, argv: list[str]) -> tuple[int, str, str]:
        key = tuple(argv)
        keep = argv[:2] == ["gh", "api"] and len(argv) == 3 and any(
            m in argv[2] for m in _CACHEABLE)
        with self._lock:
            if keep and key in self._cache:
                return self._cache[key]
            if self.limit is not None and self.calls >= self.limit:
                self.exhausted = True
                raise ReadError("API 呼叫預算用完")
            self.calls += 1
        got = self._run(argv)
        if keep and got[0] == 0:
            self._cache[key] = got
        return got


def _evidence_limit(meter: Meter, budget: int) -> int:
    """取證階段的累計呼叫上限。`rate_limit` 查詢不耗額度；讀不到就不取證。"""
    try:
        rc, out, _err = meter(["gh", "api", "rate_limit"])
        remaining = json.loads(out)["resources"]["core"]["remaining"] if rc == 0 else 0
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        remaining = 0
    return min(budget, meter.calls + max(0, int(remaining) - CALL_RESERVE))


def _wants_evidence(fact: RunFact, old: Item | None, newest_green: dict[str, datetime],
                    since: datetime | None) -> int | None:
    """取證順位（小者先）；None＝這趟不用。"""
    if fact.status != "completed":
        return None
    if old is None or not old.evidence.collected or old.run.attempt != fact.attempt:
        return 0
    if old.state in TERMINAL or old.evidence.fix:
        return None
    green = newest_green.get(fact.workflow)
    return 1 if green and since and green > since else None


def _collect(facts: list[RunFact], runs: list[RunFact], prior: dict[int, Item],
             since: datetime | None, meter: Meter, now: datetime,
             ) -> tuple[dict[int, Evidence], dict[int, str]]:
    """回 `(run id → 新證據, run id → 取證失敗原因)`。可重跑者先、其次新到舊。"""
    greens: dict[str, datetime] = {}
    for r in runs:
        if r.conclusion == "success":
            greens[r.workflow] = max(greens.get(r.workflow, r.created_at), r.created_at)
    todo = []
    for fact in facts:
        rank = _wants_evidence(fact, prior.get(fact.id), greens, since)
        if rank is not None:
            todo.append((rank, not decide.rerunnable(fact, Policy(), now),
                         -fact.created_at.timestamp(), fact.id, fact))
    got: dict[int, Evidence] = {}
    failed: dict[int, str] = {}
    for *_key, fact in sorted(todo, key=lambda t: t[:4]):
        if meter.exhausted:
            break
        old = prior.get(fact.id)
        try:
            ev = evidence.collect(fact, runs, old.evidence if old else None, run=meter)
        except ReadError as exc:
            if not meter.exhausted:
                failed[fact.id] = " ".join(str(exc).split())[:160]
            continue
        if not meter.exhausted:  # 預算在途中用完：查不到的項目會被當成「沒有」，整份丟掉
            got[fact.id] = ev
    return got, failed


def _judge(fact: RunFact, ev: Evidence, old: Item | None, now: datetime, backlog: bool,
           why: str = "") -> Item:
    item = decide.decide(fact, ev, Policy(), old, now)
    if old is None and backlog:
        item = replace(item, backlog=True)
    if why and not ev.collected:
        item = replace(item, reason=f"取證失敗：{why}")
    return item


def _resolved(old: Board, runs: list[RunFact], now: datetime) -> list[dict]:
    """離開母體者：轉綠記 `green`；清單上已不存在記 `deleted`。"""
    live = {r.id: r for r in runs}
    out = list(old.resolved)
    known = {(r["id"], r["how"]) for r in out}
    for item in old.items:
        fact = live.get(item.run.id)
        if fact is None:
            how, attempt = "deleted", item.run.attempt
        elif fact.status == "completed" and fact.conclusion == "success":
            how, attempt = "green", fact.attempt
        else:
            continue
        if (item.run.id, how) not in known:
            out.append({"id": item.run.id, "attempt": attempt, "how": how, "at": now.isoformat(),
                        "conclusion": item.run.conclusion, "sha": item.run.sha})
    return out


def _write_back(items: list[Item], opened: dict[str, tuple[int, str]], now: datetime,
                ) -> list[Item]:
    """缺陷群編號與判定寫回證據並重判。"""
    out = []
    for item in items:
        hit = opened.get(item.evidence.group) if item.evidence.group else None
        if hit is None or (item.evidence.issue, item.evidence.verdict) == hit:
            out.append(item)
            continue
        ev = replace(item.evidence, issue=hit[0], verdict=hit[1])
        fresh = decide.decide(item.run, ev, Policy(), item, now)
        out.append(replace(fresh, backlog=item.backlog))
    return out


def compute(old: Board | None, meter: Meter, now: datetime, budget: int,
            say: Callable[[str], None]) -> tuple[Board, list[RunFact]]:
    """母體＋取證＋判定（不寫任何東西）。不可信 ⇒ 回上一份清單加 `trust`。"""
    try:
        runs, trust = population.fetch(meter)
    except ReadError as exc:
        runs, trust = [], Trust(ok=False, reason=" ".join(str(exc).split())[:300])
    if not trust.ok:
        kept = old or Board(generated_at=now, trust=trust, items=[])
        return replace(kept, trust=trust), []
    prior = {i.run.id: i for i in old.items} if old else {}
    #: 首趟（沒有看板，或之前只寫過不可信的空看板）匯入的都是歷史積壓。
    backlog = old is None or (not old.items and not old.trust.ok)
    facts = population.nongreen(runs)
    facts += [r for r in runs if r.status != "completed" and r.id in prior]
    in_flight = [r.id for r in runs
                 if r.status != "completed" and r.attempt > 1 and r.id not in prior]
    limit = _evidence_limit(meter, budget)
    meter.limit = limit - min(SIGNAL_RESERVE, max(0, limit - meter.calls) // 5)
    got, failed = _collect(facts, runs, prior, old.generated_at if old else None, meter, now)
    signals = old.signals if old else []
    spent, meter.limit, meter.exhausted = meter.exhausted, limit, False
    try:
        signals = evidence.signals(runs, signals, run=meter, now=now)
    except ReadError as exc:
        say(f"偶發信號這趟沒更新：{exc}")
    meter.limit, meter.exhausted = None, spent or meter.exhausted
    items = []
    for fact in facts:
        known = prior.get(fact.id)
        ev = got.get(fact.id) or (known.evidence if known else Evidence())
        items.append(_judge(fact, ev, known, now, backlog, failed.get(fact.id, "")))
    say(f"取證 {len(got)} 筆、失敗 {len(failed)} 筆" + ("、預算用完" if meter.exhausted else ""))
    fresh = Board(generated_at=now, trust=trust, items=items, in_flight=in_flight,
                  resolved=_resolved(old, runs, now) if old else [], signals=signals)
    return fresh, runs


def _act(state: Board, runs: list[RunFact], meter: Meter, now: datetime, dry_run: bool,
         say: Callable[[str], None]) -> bool:
    """缺陷群、偶發、重跑；就地更新 `state.items`。回 False＝有一步讀寫失敗。"""
    ok = True
    try:
        state.items = _write_back(
            state.items, actuate.sync_groups(state.items, run=meter, dry_run=dry_run), now)
        actuate.sync_signals(state.signals, run=meter, dry_run=dry_run, now=now)
    except ReadError as exc:
        say(f"缺陷群同步失敗：{exc}")
        ok = False
    due = actuate.schedule(state.items, runs, now)
    done = actuate.execute(due, run=meter, dry_run=dry_run)
    action = {i.run.id: i.action for i in due}
    for rid, sent in done:
        word = "會做" if dry_run else ("已發" if sent else "失敗")
        say(f"{word} {action[rid]} run={rid}")
    if dry_run:
        wanted = {i.evidence.group for i in state.items
                  if i.action == "open_group" and i.evidence.group}
        say(f"會開缺陷群 {min(len(wanted), actuate.MAX_NEW_ISSUES)}／待開 {len(wanted)}")
    return ok


def _next_wait(items: list[Item], now: datetime) -> int | None:
    """下一次該回來看的秒數；None＝沒有要等的。"""
    due = [i.due for i in items if i.state is State.RERUN and i.due and i.due > now]
    if not due:
        return None
    wait = min(min(due) - now, timedelta(hours=2))
    return max(60, int(wait.total_seconds()))


def _output(**values: object) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{k}={v}\n" for k, v in values.items())


def tick(*, run: Runner, now: datetime, dry_run: bool, budget: int = CALL_CAP,
         trigger_at: str = "", say: Callable[[str], None] = print) -> int:
    """一趟。rc 0＝可信且都寫成（有非綠也是 0）｜3＝不可信或讀寫失敗。"""
    meter = Meter(run)
    for retry in (False, True):
        try:
            old = board.load(meter)
        except ReadError as exc:
            say(f"CI_BOARD=unknown reason=看板讀不到：{' '.join(str(exc).split())}")
            return 3
        finished = parse_ts(trigger_at) if trigger_at else None
        if old and old.trust.ok and finished and old.generated_at > finished:
            say(f"看板已涵蓋觸發事件（{trigger_at}），本趟不重算")
            say(board.summary_line(old, now))
            return 0
        state, runs = compute(old, meter, now, budget, say)
        ok = state.trust.ok
        if ok:
            ok = _act(state, runs, meter, now, dry_run, say)
        if dry_run:
            break
        try:
            saved = board.save(state, meter)
        except ReadError as exc:
            say(f"看板寫入失敗：{exc}")
            saved, retry = False, True
        if saved:
            ok = board.sync_issue(state, run=meter, now=now, warn=say) and ok
            break
        if retry:
            ok = False
            say("看板沒寫進去（別的寫入者先寫了）")
            break
    wait = _next_wait(state.items, now) if state.trust.ok else None
    if wait and not dry_run:
        _output(next_wait_sec=wait)
    say(f"API 呼叫 {meter.calls} 次")
    say(board.summary_line(state, now))
    return 0 if ok and state.trust.ok else 3


def group_status(issue: int, *, run: Runner) -> tuple[int, str]:
    """rc 0 已解｜1 未解｜3 讀不到。"""
    try:
        state = board.load(run)
    except ReadError as exc:
        return 3, f"CI_GROUP=unknown issue={issue} reason={' '.join(str(exc).split())}"
    if state is None or not state.trust.ok:
        return 3, f"CI_GROUP=unknown issue={issue} reason=沒有可信的看板"
    live = [i.run.id for i in state.items
            if i.evidence.issue == issue and i.state not in TERMINAL]
    if live:
        return 1, f"CI_GROUP=open issue={issue} runs={len(live)}"
    return 0, f"CI_GROUP=resolved issue={issue}"


def yield_runners(*, run: Runner, dry_run: bool) -> tuple[int, str]:
    """推送前讓出 macOS 機器；讀不到就一支都不取消。"""
    try:
        ids = actuate.yield_low(population.list_runs(run), run=run, dry_run=dry_run)
    except ReadError as exc:
        return 3, f"CI_YIELD=unknown cancelled=0 reason={' '.join(str(exc).split())}"
    return 0, f"CI_YIELD=ok cancelled={len(ids)}"


__all__ = ["CALL_CAP", "Meter", "compute", "group_status", "tick", "yield_runners"]
