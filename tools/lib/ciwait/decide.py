"""CI 非綠看板的唯一判定：逐筆一個狀態（APD §21.12 三〈狀態轉移表〉；REQ-AP-CI-42～44）。

純函式，零 I/O。判定順序就是轉移表的列序，先中者為準。兩條最容易被改壞的界線：
- 後代提交綠（`Evidence.fix`）只是證據：仍可重跑、又從沒重跑過的，一律先重跑。
- 終態只有 `FIXED`／`ARCHIVED`；逾期是旗標不是狀態，等不到機器、等人處置都不算結案。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .model import TERMINAL, Evidence, Item, Policy, RunFact, State

GUARD, MASTER, HELMSMAN = "guard", "master", "helmsman"
#: 重跑舊碼就可能轉綠的成因：退避重試，不派修。
TRANSIENT = frozenset({"cloud-capacity", "external", "superseded", "cancelled"})
#: 沒有程式可修、只能等人或等外部的成因。
_UNFIXABLE = frozenset({"cloud-capacity", "external"})
#: 只重跑失敗 job 就夠的結論；其餘（取消、啟動失敗、過期…）整支重跑。
_FAILED_ONLY = frozenset({"failure", "timed_out"})
#: 重跑在途時多久回看一次。
RECHECK = timedelta(minutes=15)


def rerunnable(run: RunFact, policy: Policy, now: datetime) -> bool:
    """GitHub 還准不准重跑。略過的重跑仍略過；`action_required` 要的是核准，不是重跑。"""
    return (run.conclusion not in ("skipped", "action_required")
            and run.attempt < policy.max_attempts
            and now - run.created_at < timedelta(days=policy.rerun_window_days))


def _rerun_action(run: RunFact) -> str:
    return "rerun_failed" if run.conclusion in _FAILED_ONLY else "rerun_all"


def _retry(run: RunFact, ev: Evidence, policy: Policy, prior: Item | None,
           now: datetime) -> tuple[str, str, datetime]:
    """暫時性成因的 `(動作, 理由, 到點時刻)`；沒到點動作為空。"""
    steps = policy.backoff_minutes
    due = run.updated_at + timedelta(minutes=steps[min(run.attempt - 2, len(steps) - 1)])
    if now < due:
        return "", f"{ev.category}：退避等待", due
    # 同一 attempt 已改道過就回到重跑：改道不改變這支 run 的 attempt，否則每一趟都會再派一次
    rerouted = (prior is not None and prior.action == "reroute"
                and prior.run.attempt == run.attempt)
    if (run.workflow in policy.macos_workflows and ev.category == "cloud-capacity"
            and ev.branch_tip and ev.capacity_streak >= policy.reroute_after and not rerouted):
        return "reroute", f"連續 {ev.capacity_streak} 次沒有機器，改派機型", due
    return _rerun_action(run), f"{ev.category}：退避到點重跑", due


def decide(run: RunFact, ev: Evidence, policy: Policy, prior: Item | None,
           now: datetime) -> Item:
    """一筆非綠（或重跑在途）的處置。`prior`＝上一版看板的同一筆。"""
    if prior and prior.state in TERMINAL and prior.run.attempt == run.attempt \
            and run.status == "completed":
        return replace(prior, run=run)

    first = prior.first_seen if prior else now
    triage_due = first + timedelta(hours=policy.triage_hours)
    term_due = first + timedelta(hours=policy.term_hours)

    def item(state: State, owner: str, action: str, reason: str,
             due: datetime | None) -> Item:
        return Item(run=run, state=state, owner=owner, action=action, reason=reason,
                    first_seen=first, due=due, triage_due=triage_due, term_due=term_due,
                    backlog=prior.backlog if prior else False, evidence=ev)

    def fixing(reason: str) -> Item:
        return item(State.FIXING, f"issue#{ev.issue}" if ev.issue else MASTER,
                    "" if ev.issue else "open_group", reason, term_due)

    if run.status != "completed":
        return item(State.RERUN, GUARD, "", "重跑進行中", now + RECHECK)

    if rerunnable(run, policy, now):
        if run.attempt == 1:
            return item(State.RERUN, GUARD, _rerun_action(run), "還沒重跑過",
                        run.created_at + timedelta(days=policy.must_rerun_by_days))
        if ev.collected and ev.category in TRANSIENT:
            return item(State.RERUN, GUARD, *_retry(run, ev, policy, prior, now))
        if ev.collected:
            if ev.fix:
                return item(State.FIXED, "", "", f"重跑仍紅，已由 {ev.fix.sha[:12]} 修復", None)
            return fixing("重跑仍紅，沒有修復證明")
    else:
        if run.conclusion == "skipped" and ev.fix:
            return item(State.FIXED, "", "", f"同 job 已由 {ev.fix.sha[:12]} 真的跑綠", None)
        if ev.verdict == "rooted":
            return item(State.ARCHIVED, "", "", "不可重跑，成因群已根治", None)
        if ev.verdict in ("bypassed", "open"):
            return fixing(f"不可重跑，成因群判定 {ev.verdict}")
        if run.attempt >= 2 and ev.fix:
            return item(State.FIXED, "", "", f"重跑過仍紅，已由 {ev.fix.sha[:12]} 修復", None)
        if run.conclusion == "action_required" or (ev.collected and ev.category in _UNFIXABLE):
            return item(State.BLOCKED, HELMSMAN, "", "沒有可修的程式，也不能再重跑", term_due)

    needs_group = ev.collected and not ev.issue
    return item(State.TRIAGE, MASTER, "open_group" if needs_group else "",
                "待歸群判定" if ev.collected else "尚未取證", triage_due)


def overdue(item: Item, now: datetime) -> bool:
    """逾期旗標。退避到點不是逾期；首次重跑過了必跑期限才是。"""
    if item.state in TERMINAL:
        return False
    if now > item.term_due or (item.state is State.TRIAGE and now > item.triage_due):
        return True
    first_rerun = item.state is State.RERUN and item.run.attempt == 1 and bool(item.action)
    return first_rerun and item.due is not None and now > item.due
