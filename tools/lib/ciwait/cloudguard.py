"""雲端紅燈守護一趟（REQ-AP-CI-29～31；APD §21.15；`ci_wait --cloud-guard`）。

WHY：自癒鏈此前都掛在本機（互動視窗、OIR CI 項的驅動器），2026-12-21 排程型 macOS run 因缺
arm64 容量被取消後紅了 21 小時沒有任何處置。本模組由 `.github/workflows/ci-red-guard.yml` 在
GitHub 上跑，不依賴本機開著、不讀本機痕跡檔與 OIR 帳本；狀態全由 GitHub 事實推導
（`facts.facts_rows`），重跑／退避／改道判準就是 `heal.apply`，負責狀態就是 `redaudit.audit`。

事件驅動（REQ-AP-CI-34～36）：成功事件也推進；有重跑在途／退避等待時寫 `GITHUB_OUTPUT`，由
workflow 的 `relay` job 睡到點後自派下一趟；排程只是備援。

雲端多兩條限制（只住本檔）：
- 每趟每個 workflow 至多重跑一支（最新者優先），且該 workflow 有進行中的 run 時不重跑——
  同 ref 的 `cancel-in-progress` 會讓一次重跑取消另一支 run。
- 紅燈不讓守護變紅：只有讀不到 GitHub、寫不進追蹤 Issue 或程式例外才非零（rc 3）。

追蹤 Issue 全 repo 只有一張（標籤＋固定標題）：有無主紅或紅滿 `OVERDUE_HOURS` 才開或重開；
內容指紋沒變不更新；
清單空、沒有重跑在途、且內文列過的每支 run 都有綠證據（`greenproof`）才關閉。
末行 `CI_CLOUD_GUARD=<ok|open|pending|unknown> …`。
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import backoff, capacity, classify, facts, failures, flaky, heal, redaudit, tracking
from .ghio import Runner, fetch_jobs, parse_ts, run_key
from .greenproof import Prover
from .oirview import OirView

VERDICT_PREFIX = "CI_CLOUD_GUARD="
LABEL = "ci-red-guard"
TITLE = "CI 紅燈追蹤（ci-red-guard 自動維護）"
FIELDS = heal.LIST_FIELDS + ",url"
ORPHAN, RERUNNING, STALE = "無主", "重跑處理中", "逾窗未修"
_UNOWNED = (ORPHAN, STALE)
_WOULD = ("would-rerun", "would-reroute")
_ACTED = ("rerun", "backoff-rerun", "reroute-dispatch", *_WOULD)
_WAITING = ("awaiting", "backoff-wait")
#: 未證明修復的紅自 run 建立起滿這麼久，不論有沒有 owner 都要有 Issue（對齊 §16.6「再開症狀」）。
OVERDUE_HOURS = 2
#: relay 單段睡眠上下限（秒）；上限＝最長退避間隔，遠低於 job 的 6 小時硬上限。
RELAY_MIN_SEC, RELAY_MAX_SEC = 600, max(backoff.SCHEDULE_MINUTES) * 60
#: 一條自派鏈的段數上限（＝24 小時／最短段長）；另有紅齡 `backoff.HORIZON_HOURS` 這道界。
RELAY_MAX_HOPS = backoff.HORIZON_HOURS * 3600 // RELAY_MIN_SEC
#: 重跑在途時多久回看一次（秒）；完成事件通常更早就到，這是沒到時的備援。
RECHECK_SEC = 900
_OWNER_TEXT = {"backoff": "退避重跑中", "in_progress": "後代 run 執行中",
               "superseded": "由後代紅接手"}


@dataclass
class Item:
    row: redaudit.RedOwner
    state: str
    url: str = ""
    since: str = ""
    category: str = "unknown"
    tests: tuple[str, ...] = ()
    event: str = "push"
    conclusion: str = "failure"
    created: str = ""

    def ref(self) -> list:
        x = self.row
        return [x.run, x.attempt, x.workflow, x.sha, self.event, self.created, self.conclusion]

    def advice(self) -> str:
        if self.state == STALE:
            return ("已滑出稽核窗仍無綠證據：修復後讓同 workflow 同類事件跑綠；確認不需要了可手動"
                    "關閉本 Issue")
        if self.category == "external-service":
            return "外部服務錯誤：依退避表重跑；持續不退請查服務狀態"
        if self.state != ORPHAN:
            return "守護處理中，暫不需人手"
        if self.category == "cloud-capacity":
            return "雲端容量持續不足：查 runner 容量或改道標籤後 gh run rerun --failed"
        return "真缺陷（重跑仍紅或無法重跑）：依 log 修復並推送，讓同 workflow 的後代 run 轉綠"


def _scan(runs: list[dict], reds: list[dict], fixed: dict[int, str], *, run: Runner,
          ledger: capacity.RerunLedger, now: Callable[[], datetime], emit: Callable[[str], None],
          dry_run: bool) -> tuple[list[heal.HealRow], set[int], dict[int, str]]:
    """挑本趟要重跑的紅（每 workflow 一支、被拒換下一支；忙碌者與已修者不動）並執行；
    回 (結果, 本趟真的發出或在退避等待中的 run, {退避等待中的 run: 到點時刻})。"""
    newest = sorted((r for r in reds if run_key(r)[0] not in fixed),
                    key=lambda r: (str(r.get("createdAt")), run_key(r)), reverse=True)
    probe = heal.apply(newest, fixed, run=run, ledger=ledger, now=now, say=lambda _s: None,
                       dry_run=True)
    ready = {x.run for x in probe if x.action in _WOULD}
    busy = set()
    for r in runs:
        made = parse_ts(r.get("createdAt"))
        if r.get("status") != "completed" and (made is None or now() - made <= timedelta(
                minutes=redaudit.IN_PROGRESS_MAX_MIN)):
            busy.add(str(r.get("workflowName")))
    queue: dict[str, list[dict]] = {}
    for r in newest:
        wf = str(r.get("workflowName"))
        if run_key(r)[0] in ready and wf not in busy:
            queue.setdefault(wf, []).append(r)
    done: list[heal.HealRow] = []
    batch = [q.pop(0) for q in queue.values()]
    while batch:
        got = heal.apply(batch, fixed, run=run, ledger=ledger, now=now, say=emit, dry_run=dry_run)
        done += got
        batch = [queue[x.workflow].pop(0) for x in got
                 if x.action == "rerun-failed" and queue.get(x.workflow)]
    failed = {x.run for x in done if x.action == "rerun-failed"}
    pending = {x.run for x in done if x.action != "escalated"}
    pending |= {x.run for x in probe if x.action in _WAITING}
    return done, pending - failed, {x.run: x.due for x in probe if x.action == "backoff-wait"}


def _hours(created: str, now: datetime) -> float:
    made = parse_ts(created)
    return (now - made).total_seconds() / 3600 if made else 0.0


def _rerunning(runs: list[dict]) -> list[dict]:
    """進行中的重跑（attempt > 1）。"""
    return [r for r in runs
            if r.get("status") != "completed" and int(r.get("attempt") or 1) > 1]


def _inflight_reds(runs: list[dict], listed: set[int], *, now: datetime,
                   run: Runner) -> list[Item]:
    """重跑在途、清單沒有、已滿 `OVERDUE_HOURS`、且前一個 attempt 不是全綠 ⇒ 仍是未證明修復。"""
    out: list[Item] = []
    for r in _rerunning(runs):
        rid, att = run_key(r)
        made = str(r.get("createdAt") or "")
        if rid in listed or _hours(made, now) < OVERDUE_HOURS:
            continue
        jobs = fetch_jobs({**r, "attempt": att - 1, "conclusion": None}, run)
        if jobs is not None and all(j.get("conclusion") in ("success", "skipped", "neutral")
                                    for j in jobs):
            continue  # 人手重跑一支綠 run，不是紅
        red = redaudit.RedOwner(str(r.get("workflowName")), rid, att, str(r.get("headSha")),
                                _hours(made, now) * 60, "")
        out.append(Item(red, RERUNNING, str(r.get("url") or ""), made, "unknown", (),
                        str(r.get("event") or "push"), "failure", made))
    return out


def next_wait_sec(items: list[Item], waits: dict[int, str], runs: list[dict],
                  now: datetime) -> int | None:
    """下一次該看的秒數；沒有等到點／重跑處理中的紅（或紅齡已滿 24 小時）＝None。"""
    young = [it for it in items if _hours(it.created, now) < backoff.HORIZON_HOURS]
    marks: list[float] = []
    for it in young:
        if it.state != RERUNNING:
            continue
        due = parse_ts(waits.get(it.row.run) or "")
        marks.append((due - now).total_seconds() if due else RECHECK_SEC)
    if any(_hours(str(r.get("createdAt") or ""), now) < backoff.HORIZON_HOURS
           for r in _rerunning(runs)):
        marks.append(RECHECK_SEC)
    if not marks:
        return None
    marks += [(OVERDUE_HOURS - h) * 3600 for it in young
              if (h := _hours(it.created, now)) < OVERDUE_HOURS]
    return int(min(max(min(marks), RELAY_MIN_SEC), RELAY_MAX_SEC))


def _outputs(wait: int, hop: int) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.write(f"next_wait_sec={wait}\nrelay_hop={hop + 1}\n")


def _items(runs: list[dict], fixed: dict[int, str], pending: set[int], *,
           ledger: capacity.RerunLedger, run: Runner, now: datetime,
           branch: str, prover: Prover) -> list[Item]:
    is_anc = redaudit.ancestor_fn(run)
    owners = redaudit.audit(runs, now=now, minutes=0, trace_rows=ledger.all_rows(), oir=OirView(),
                            branches=[], fixed=fixed, is_ancestor=is_anc, branch=branch,
                            prover=prover)
    by_id = {run_key(r)[0]: r for r in runs}
    active = [by_id[i] for i in pending if i in by_id]
    out: list[Item] = []
    for x in owners:
        if x.owner.startswith("fixed_by:"):
            continue
        r = by_id[x.run]
        if x.run in pending:
            state = RERUNNING
        elif x.owner:
            state = _OWNER_TEXT.get(x.owner.split(":")[0], x.owner)
        elif any(p.get("workflowName") == x.workflow
                 and str(p.get("createdAt")) > str(r.get("createdAt")) and prover.covers(r, p)
                 and is_anc(x.sha, str(p.get("headSha"))) for p in active):
            state = "後代處理中"
        else:
            state = ORPHAN
        flow = failures.classify_reds({x.workflow: r}, run)[0]
        tests = tuple(dict.fromkeys(t for j in flow.jobs for t in j.failed_tests))
        category = "external-service" if classify.is_external(flow.jobs) else (
            flow.category or "unknown")
        out.append(Item(x, state, str(r.get("url") or ""),
                        str(r.get("updatedAt") or r.get("createdAt") or ""), category, tests,
                        str(r.get("event") or "push"), str(r.get("conclusion") or ""),
                        str(r.get("createdAt") or "")))
    return out


def _carried(refs: list[list], listed: set[int], runs: list[dict], *, now: datetime,
             prover: Prover) -> list[Item]:
    """Issue 列過、本趟清單沒有的 run：沒有正面綠證據就留著（重跑中或逾窗未修）。"""
    is_anc = redaudit.ancestor_fn(prover.run)
    by_id = {run_key(r)[0]: r for r in runs}
    out: list[Item] = []
    for rid, att, wf, sha, event, made, concl in refs:
        if rid in listed:
            continue
        red = {"databaseId": rid, "attempt": att, "workflowName": wf, "headSha": sha,
               "event": event, "createdAt": made, "conclusion": concl}
        cur = by_id.get(rid)
        if cur and cur.get("status") != "completed":
            state = RERUNNING
        elif (cur and cur.get("conclusion") == "success") or prover.healed(red, runs, is_anc):
            continue
        else:
            state = STALE
        born = parse_ts(made)
        minutes = (now - born).total_seconds() / 60 if born else 0.0
        out.append(Item(redaudit.RedOwner(wf, rid, att, sha, minutes, ""), state, "", made,
                        "unknown", (), event, concl, made))
    return out


def render_body(items: list[Item], told: set[int] | None = None) -> str:
    """Issue 內文；第一行是內容指紋（已紅時數不入指紋，避免每小時洗版），其後是記憶標記。"""
    lines: list[str] = []
    keys: list[str] = []
    for it in items:
        x = it.row
        tests = "、".join(tracking.safe(t) for t in it.tests[:5]) or "（未抽到失敗測試名）"
        link = f"[run {x.run}]({tracking.safe(it.url)})" if it.url else f"run {x.run}"
        lines += [f"### {tracking.safe(x.workflow)}：{it.state}",
                  f"- {link}（attempt {x.attempt}）｜SHA `{tracking.safe(x.sha, 12)}`"
                  f"｜類別 {it.category}",
                  f"- 紅起時間 {it.since}（本次更新時已紅 {x.minutes / 60:.1f} 小時）",
                  f"- 失敗測試：{tests}",
                  f"- 處置建議：{it.advice()}", ""]
        keys.append(f"{x.run}:{x.attempt}:{it.state}:{it.category}:{tests}")
    mark = hashlib.sha1("\n".join(sorted(keys)).encode("utf-8")).hexdigest()[:16]
    head = [f"<!-- ci-red-guard:fp={mark} -->",
            *tracking.markers([it.ref() for it in items], told or set()),
            "main 上尚未證明已修復的紅燈（由 `ci-red-guard` workflow 自動維護，全部轉綠時自動關閉；"
            "請勿手改內文）。", ""]
    return tracking.clip("\n".join(head + lines))


def green_note(runs: list[dict]) -> str:
    """關閉時的轉綠證據：各 workflow 最新一支成功 run。"""
    latest: dict[str, dict] = {}
    for r in sorted(runs, key=lambda r: str(r.get("createdAt"))):
        if r.get("conclusion") == "success":
            latest[str(r.get("workflowName"))] = r
    rows = [f"- {tracking.safe(wf)}：run {r.get('databaseId')} @ `{str(r.get('headSha'))[:12]}` "
            f"{tracking.safe(r.get('url', ''))}" for wf, r in sorted(latest.items())]
    return tracking.clip("\n".join(
        ["本 Issue 列過的紅皆已轉綠或由同類事件的後代綠證明修復。最新綠 run：", *rows]))


def _write(argv: list[str], run: Runner) -> bool:
    try:
        rc, _out, err = run(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        rc, err = 1, str(exc)
    if rc != 0:
        print(f"gh {argv[1]} {argv[2]} 失敗 rc={rc}：{err.strip()}", flush=True)
    return rc == 0


def _create_steps(body: str) -> list[list[str]]:
    return [["gh", "label", "create", LABEL, "--color", "B60205", "--description",
             "CI 紅燈自動追蹤", "--force"],
            ["gh", "issue", "create", "--title", TITLE, "--label", LABEL, "--body", body]]


def sync_issue(items: list[Item], inflight: bool, runs: list[dict], *, run: Runner,
               dry_run: bool, now: datetime, prover: Prover,
               assignee: str = "") -> tuple[str | None, list[Item]]:
    """唯一追蹤 Issue 的開／更新／重開／關閉／留言；回 (動作, 含沿用項的清單)，
    讀寫 GitHub 失敗時動作為 None。"""
    mine = tracking.list_issues(LABEL, TITLE, run)
    if mine is None:
        return None, items
    opened = [i for i in mine if str(i.get("state")).upper() == "OPEN"]
    closed = [i for i in mine if i not in opened]
    old = str(opened[0].get("body")) if opened else ""
    refs = tracking.tracked(old)
    items = items + _carried(refs or [], {it.row.run for it in items}, runs, now=now,
                             prover=prover)
    orphans = {it.row.run for it in items if it.state in _UNOWNED}
    fresh = sorted(orphans - tracking.told(old)) if opened else []
    alert = orphans or any(_hours(it.created, now) >= OVERDUE_HOURS for it in items)
    body = render_body(items, tracking.told(old) | orphans)
    steps: list[list[str]] = []
    action = "none"
    if not items and not inflight:
        if opened and refs is None:
            action = "held"  # 讀不到列過哪些紅 ⇒ 無從舉證，不關
        elif opened:
            action = "closed"
            steps.append(["gh", "issue", "close", str(opened[0]["number"]), "--comment",
                          green_note(runs)])
    elif opened and items:
        action = "unchanged"
        if body.splitlines()[0] not in old:
            action = "updated"
            number = str(opened[0]["number"])
            if fresh:  # edit 不會通知人，留言才會；先留言再寫 told，寧可重不可漏
                steps.append(["gh", "issue", "comment", number, "--body",
                              "新增無主紅：" + "、".join(f"run {r}" for r in fresh)])
            steps.append(["gh", "issue", "edit", number, "--body", body])
    elif alert and closed:
        number = str(closed[-1]["number"])
        action = "reopened"
        steps += [["gh", "issue", "reopen", number],
                  ["gh", "issue", "edit", number, "--body", body]]
    elif alert:
        action = "created"
        steps += _create_steps(body)
    if dry_run:
        return (f"would-{action}" if steps else action), items
    if not all(_write(s, run) for s in steps):
        return None, items
    if assignee and (action in ("created", "reopened") or (action == "updated" and fresh)):
        _assign(assignee, run)
    return action, items


def _assign(assignee: str, run: Runner) -> None:
    """讓 repo 擁有者收到通知；指派失敗只印一行，不改判決（擁有者是組織時指派不了）。"""
    for issue in tracking.list_issues(LABEL, TITLE, run) or []:
        if str(issue.get("state")).upper() == "OPEN":
            _write(["gh", "issue", "edit", str(issue["number"]), "--add-assignee", assignee], run)
            return


def register_flaky(runs: list[dict], *, run: Runner, dry_run: bool) -> int | None:
    """重跑轉綠留言到追蹤 Issue（同 run 一次；沒有 Issue 就建一張並隨即關閉）；回新登記數。"""
    if not flaky.candidates(runs, set()):
        return 0
    mine = tracking.list_issues(LABEL, TITLE, run)
    if mine is None:
        return None
    notes = tracking.new_flaky(runs, mine, run)
    if not notes or dry_run:
        return len(notes)
    if not mine:
        if not all(_write(s, run) for s in _create_steps(render_body([]))):
            return None
        mine = tracking.list_issues(LABEL, TITLE, run)
        if not mine or not _write(["gh", "issue", "close", str(mine[-1]["number"])], run):
            return None
    number = str(next((i for i in mine if str(i.get("state")).upper() == "OPEN"),
                      mine[-1])["number"])
    ok = all(_write(["gh", "issue", "comment", number, "--body", body], run) for _r, body in notes)
    return len(notes) if ok else None


def run_guard(*, since_days: int, branch: str, run: Runner, emit: Callable[[str], None],
              dry_run: bool = False, trigger: str = "", assignee: str = "", relay_hop: int = 0,
              now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """一趟：撈 → 自癒重跑 → 稽核 → 同步追蹤 Issue。rc 0＝完成（有紅也是 0）｜3＝讀寫失敗。"""
    since = (now() - timedelta(days=since_days)).strftime("%Y-%m-%d")
    runs, full = heal.fetch_window_runs(run, branch, since, FIELDS)
    if runs is None:
        emit(f"{VERDICT_PREFIX}unknown reason=query_failed")
        return 3
    runs = [r for r in runs if r.get("workflowName") != redaudit.GUARD_WORKFLOW
            or r.get("status") == "completed"]  # 本趟自己不算忙碌／在途
    prover = Prover(run)
    reds = heal.unhealed_reds(runs, branch, prover)
    fixed = heal.fixed_by_map(reds, runs, run, prover)
    # 快速結束要三個條件都成立：併發組只留一個 pending，這支成功事件可能取消掉失敗事件那一趟
    if trigger == "success" and not _rerunning(runs) and all(run_key(r)[0] in fixed for r in reds):
        mine = tracking.list_issues(LABEL, TITLE, run)
        if mine is not None and not any(str(i.get("state")).upper() == "OPEN" for i in mine):
            flakes = register_flaky(runs, run=run, dry_run=dry_run)
            state = "unknown reason=issue_sync_failed" if flakes is None else (
                f"ok listed=0 orphan=0 rerun=0 flaky={flakes} issue=none quick=1")
            emit(f"{VERDICT_PREFIX}{state}")
            return 3 if flakes is None else 0
    ledger = capacity.RerunLedger(trace=lambda _row: None)
    ledger.seed(facts.facts_rows(reds, runs, run, now()))
    done, pending, waits = _scan(runs, reds, fixed, run=run, ledger=ledger, now=now, emit=emit,
                          dry_run=dry_run)
    items = _items(runs, fixed, pending, ledger=ledger, run=run, now=now(), branch=branch,
                   prover=prover)
    items += _inflight_reds(runs, {it.row.run for it in items}, now=now(), run=run)
    inflight = bool(_rerunning(runs))
    action, items = sync_issue(items, inflight, runs, run=run, dry_run=dry_run, now=now(),
                               prover=prover, assignee=assignee)
    flakes = register_flaky(runs, run=run, dry_run=dry_run) if action is not None else None
    body = render_body(items) if items else "main 目前沒有未證明修復的紅燈。"
    emit(body)
    if full:
        emit("WARN 紅 run 查詢撈滿上限：更舊的紅可能未被稽核")
    _summary(body)
    if action is None or flakes is None:
        emit(f"{VERDICT_PREFIX}unknown reason=issue_sync_failed")
        return 3
    orphans = sum(it.state in _UNOWNED for it in items)
    state = "open" if orphans else ("pending" if items or inflight else "ok")
    reran = sum(x.action in _ACTED and x.action != "awaiting" for x in done)
    wait = None if dry_run or relay_hop >= RELAY_MAX_HOPS else next_wait_sec(
        items, waits, runs, now())
    if wait is not None:
        _outputs(wait, relay_hop)
    emit(f"{VERDICT_PREFIX}{state} listed={len(items)} orphan={orphans} rerun={reran} "
         f"flaky={flakes} issue={action}{f' next={wait}' if wait else ''}"
         f"{' dry_run=1' if dry_run else ''}")
    return 0


def _summary(body: str) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.write(body + "\n")
