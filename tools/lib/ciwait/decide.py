"""CI 非綠看板的唯一判定：逐筆一個狀態（APD §21.12 三〈狀態轉移表〉；REQ-AP-CI-42～44）。

純函式，零 I/O。判定順序就是轉移表的列序，先中者為準。兩條最容易被改壞的界線：
- 後代提交綠（`Evidence.fix`）只是證據：仍可重跑、又從沒重跑過的，一律先重跑。
- 終態只有 `FIXED`／`ARCHIVED`；逾期是旗標不是狀態，等不到機器、等人處置都不算結案。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .model import (
    CANCEL_STUCK,
    E2E_PREFIX,
    HELD_EXPIRED,
    NEVER_STARTED,
    NOT_QUEUED,
    PREFLIGHT_PREFIX,
    RETIRED_WORKFLOW,
    SELF_WORKFLOWS,
    TERMINAL,
    Evidence,
    Item,
    Policy,
    RunFact,
    State,
    causeless,
    outside,
    stuck_in_queue,
)

GUARD, MASTER, HELMSMAN = "guard", "master", "helmsman"
#: 重跑舊碼就可能轉綠的成因：退避重試，不派修。
TRANSIENT = frozenset({"cloud-capacity", "external", "superseded", "cancelled", NEVER_STARTED})
#: 沒領到機器、被新推送或人取消：沒有程式可修，幾支廢棄提交都遇到也不是「重複發生的缺陷」。
NO_CODE = TRANSIENT - {"external"}
#: 沒有程式可修、只能等人或等外部的成因。
_UNFIXABLE = frozenset({"cloud-capacity", "external"})
#: 只重跑失敗 job 就夠的結論；其餘（取消、啟動失敗、過期…）整支重跑。
_FAILED_ONLY = frozenset({"failure", "timed_out"})
#: 重跑在途列寫在看板上的到期時刻（沒有人睡著等它，下一趟照讀）。
RECHECK = timedelta(minutes=15)
#: 非容量成因連續重跑超過這個次數仍紅就不再當暫時性（交給人修）。
MAX_RERUNS = 3
#: 同一 attempt 的重跑被 GitHub 拒絕這麼多次就不再試（歸群派修）。
MAX_REJECTS = 3
#: 預跑分支的紅先留給等待端（它 15 分重跑／改派）；守護過這段時間沒人動才接手。
PREFLIGHT_GRACE = timedelta(minutes=30)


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
    # 改派只給手動派的 run：另派一支代替不了推送那次（`core.judged_runs`），推送紅要自己重跑
    if (run.event == "workflow_dispatch" and run.workflow in policy.macos_workflows
            and ev.category == "cloud-capacity"
            and ev.branch_tip and ev.capacity_streak >= policy.reroute_after and not rerouted):
        return "reroute", f"連續 {ev.capacity_streak} 次沒有機器，改派機型", due
    return _rerun_action(run), f"{ev.category}：退避到點重跑", due


def decide(run: RunFact, ev: Evidence, policy: Policy, prior: Item | None,
           now: datetime) -> Item:
    """一筆非綠（或重跑在途）的處置。`prior`＝上一版看板的同一筆。"""
    if ev.repeated and ev.category in NO_CODE:  # 不算重複發生（含舊看板記下的）
        ev = replace(ev, repeated=False, never_landed=True)
    if prior and prior.state in TERMINAL and prior.run.attempt == run.attempt \
            and run.status == "completed" and prior.reason != HELD_EXPIRED:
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
        # 證明不了自動修好的紅，出口是帶測試證據的根治判定（`rooted.fix_problem` 驗過才寫得進去）
        if ev.verdict == "rooted" and ev.covered:
            return item(State.ARCHIVED, "", "", "成因群已根治", None)
        return item(State.FIXING, f"issue#{ev.issue}" if ev.issue else MASTER,
                    "" if ev.issue else "open_group", reason, term_due)

    if (run.status != "completed" and NOT_QUEUED in ev.last_error
            and run.branch.startswith((PREFLIGHT_PREFIX, E2E_PREFIX))
            and now - run.created_at >= timedelta(days=policy.rerun_window_days)):
        return item(State.ARCHIVED, "", "", HELD_EXPIRED, None)

    if dead := stuck_in_queue(run, now):
        if ev.rerun_errors >= MAX_REJECTS:
            return fixing(f"卡在排隊又取消不掉（被拒 {ev.rerun_errors} 次）：{ev.last_error}")
        if ev.collected:  # 上一次真跑的證據還在：修好了、已根治、該派修的照樣判，不陪 GitHub 等
            ran = replace(run, status="completed", conclusion="failure",
                          attempt=max(run.attempt, 2))  # 按過重跑了，只是被 GitHub 吞掉
            past = decide(ran, ev, policy, prior, now)
            if past.state is not State.RERUN:
                return replace(past, run=run, action=past.action or CANCEL_STUCK)
        return item(State.RERUN, GUARD, CANCEL_STUCK, "排隊太久沒開始：取消後重跑", dead)
    if run.status != "completed":
        return item(State.RERUN, GUARD, "", "重跑進行中", now + RECHECK)

    # 紅提交從未進 main、分支／PR 已收掉且成因已歸群：封存列名，不是「已修復」
    if ev.never_landed and (ev.issue or causeless(run)):
        return item(State.ARCHIVED, "", "", "never_landed", None)

    if outside(run):  # 程式不在我們手上：不重跑、不立單、不派修，只列名等掌舵者
        return item(State.BLOCKED, HELMSMAN, "", f"外部 PR（{run.head_repo}）等掌舵者核准或關閉"
                    if run.conclusion == "action_required" else
                    f"外部 PR（{run.head_repo}）自己的紅，由對方修或關閉 PR", term_due)

    if run.branch.startswith(E2E_PREFIX):
        # 分支頂端就是 main 提交時永遠判不成 never_landed：修復證明或根治判定是它的出口
        if ev.fix:
            return item(State.FIXED, "", "", f"同 job 自 {ev.fix.sha[:12]} 起轉綠", None)
        if ev.verdict == "rooted" and ev.covered:
            return item(State.ARCHIVED, "", "", "刻意造的紅，成因群已根治", None)
        return item(State.TRIAGE, MASTER, "open_group" if ev.collected and not ev.issue else "",
                    "刻意造的紅：不重跑、不派修，分支收掉即封存", term_due)

    # 從未進 main 的成因在多支提交上出現＝重複發生的真問題，不自動關；出口＝根治判定，或 main 上
    # 同 job 之後真的綠（`settle.settled_on_main`）——這種紅自己永遠拿不到修復證明
    if ev.repeated and not ev.fix:
        if ev.verdict == "rooted" and ev.covered:
            return item(State.ARCHIVED, "", "", "從未進 main，成因群已根治", None)
        return fixing("同一成因在多支不同提交上出現")

    spent = run.attempt - 1 > MAX_RERUNS
    # 沒有程式可修（一步都沒跑、被取代、取消、沒領到機器）：之後 main 綠過、又不再重跑它，就結案，
    # 不要求先重跑過，也沒有東西可給人判
    over = ev.legacy_guard or not rerunnable(run, policy, now)
    if (ev.category in NO_CODE and ev.fix and ev.verdict not in ("bypassed", "open")
            and (over or (spent and ev.category == NEVER_STARTED))):
        return item(State.FIXED, "", "", (
            f"從沒開始跑（帳號付款失敗），自 run {ev.fix.run_id} 起正常"
            if ev.category == NEVER_STARTED else
            f"沒有程式可修（{ev.category}），同 job 自 {ev.fix.sha[:12]} 起轉綠"), None)

    # 沒領到機器、從沒開始跑的沒有程式可修，重跑幾次仍紅也不派修
    if (ev.collected and ev.category in TRANSIENT - {"cloud-capacity", NEVER_STARTED}
            and spent):
        if ev.fix:
            return item(State.FIXED, "", "", f"重跑仍紅，{ev.fix.sha[:12]} 起轉綠", None)
        return fixing(f"重跑 {run.attempt - 1} 次仍紅（{ev.category}）")

    def rerun(action: str, reason: str, due: datetime) -> Item:
        """重跑類處置；預跑分支在寬限內只排時間，不與等待端搶著動。"""
        grace = run.updated_at + PREFLIGHT_GRACE
        if action and run.branch.startswith(PREFLIGHT_PREFIX) and now < grace:
            return item(State.RERUN, GUARD, "", "預跑分支：等待端先處理", grace)
        if action and ev.rerun_errors:
            reason = f"重跑被拒 {ev.rerun_errors} 次：{ev.last_error}"
            if ev.collected and ev.rerun_errors >= MAX_REJECTS:
                return fixing(reason)
        return item(State.RERUN, GUARD, action, reason, due)

    revives = (ev.legacy_guard or run.workflow == RETIRED_WORKFLOW
               or (run.workflow in SELF_WORKFLOWS and not ev.collected))
    if rerunnable(run, policy, now) and not revives:
        if run.attempt == 1:
            return rerun(_rerun_action(run), "還沒重跑過",
                         run.created_at + timedelta(days=policy.must_rerun_by_days))
        if ev.collected and ev.category in TRANSIENT:
            return rerun(*_retry(run, ev, policy, prior, now))
        if ev.collected:
            if ev.fix:
                return item(State.FIXED, "", "", f"重跑仍紅，{ev.fix.sha[:12]} 起轉綠", None)
            if ev.judged and not spent:  # 上次重跑沒跑成：真紅還沒被確認過，再跑一次
                return rerun(*_retry(run, ev, policy, prior, now))
            why = f"證明不了修好了：{ev.fix_gap}" if ev.fix_gap else "重跑仍紅，沒有修復證明"
            return fixing("timeout" if ev.category == "timeout" else why)
    else:
        if run.conclusion == "skipped" and ev.fix:
            return item(State.FIXED, "", "", f"同 job 自 {ev.fix.sha[:12]} 起真的跑綠", None)
        if ev.verdict == "rooted" and ev.covered:
            return item(State.ARCHIVED, "", "", "不可重跑，成因群已根治", None)
        if ev.recurred and not ev.fix:
            return fixing("根治判定後復發")
        if ev.verdict in ("bypassed", "open"):
            return fixing(f"不可重跑，成因群判定 {ev.verdict}")
        if run.attempt >= 2 and ev.fix:
            return item(State.FIXED, "", "", f"重跑過仍紅，{ev.fix.sha[:12]} 起轉綠", None)
        if run.attempt >= 2 and ev.category == "timeout":
            return fixing("timeout")
        if run.conclusion == "action_required" or (ev.collected and ev.category in _UNFIXABLE):
            return item(State.BLOCKED, HELMSMAN, "", "沒有可修的程式，也不能再重跑", term_due)

    needs_group = ev.collected and not ev.issue
    reason = "尚未取證"
    if ev.collected:
        reason = "needs_verdict" if ev.issue else "待歸群判定"
    if ev.legacy_guard:
        reason = "needs_verdict"
    return item(State.TRIAGE, MASTER, "open_group" if needs_group else "", reason, triage_due)

def overdue(item: Item, now: datetime) -> bool:
    """逾期旗標。退避到點不是逾期；首次重跑過了必跑期限才是。"""
    if item.state in TERMINAL:
        return False
    if now > item.term_due or (item.state is State.TRIAGE and now > item.triage_due):
        return True
    first_rerun = item.state is State.RERUN and item.run.attempt == 1 and bool(item.action)
    return first_rerun and item.due is not None and now > item.due
