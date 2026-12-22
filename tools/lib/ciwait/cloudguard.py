"""雲端紅燈守護一趟（REQ-AP-CI-29～31；APD §21.15；`ci_wait --cloud-guard`）。

WHY：自癒鏈此前都掛在本機（互動視窗、OIR CI 項的驅動器），2026-12-21 排程型 macOS run 因缺
arm64 容量被取消後紅了 21 小時沒有任何處置。本模組由 `.github/workflows/ci-red-guard.yml` 在
GitHub 上跑，不依賴本機開著、不讀本機痕跡檔與 OIR 帳本；狀態全由 GitHub 事實推導
（`facts.facts_rows`），重跑／退避／改道判準就是 `heal.apply`，負責狀態就是 `redaudit.audit`。

雲端多兩條限制（只住本檔）：
- 每趟每個 workflow 至多重跑一支（最新者優先），且該 workflow 有進行中的 run 時不重跑——
  同 ref 的 `cancel-in-progress` 會讓一次重跑取消另一支 run。
- 紅燈不讓守護變紅：只有讀不到 GitHub、寫不進追蹤 Issue 或程式例外才非零（rc 3）。

追蹤 Issue 全 repo 只有一張（標籤＋固定標題）：有無主紅才開或重開；內容指紋沒變不更新；
窗內沒有未證明修復的紅且沒有重跑在途才關閉。末行 `CI_CLOUD_GUARD=<ok|open|pending|unknown> …`。
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import capacity, facts, failures, heal, redaudit
from .ghio import Runner, gh_json, run_key
from .oirview import OirView

VERDICT_PREFIX = "CI_CLOUD_GUARD="
LABEL = "ci-red-guard"
TITLE = "CI 紅燈追蹤（ci-red-guard 自動維護）"
FIELDS = heal.LIST_FIELDS + ",url"
ORPHAN, RERUNNING = "無主", "重跑處理中"
_WOULD = ("would-rerun", "would-reroute")
_ACTED = ("rerun", "backoff-rerun", "reroute-dispatch", "awaiting", *_WOULD)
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

    def advice(self) -> str:
        if self.state != ORPHAN:
            return "守護處理中，暫不需人手"
        if self.category == "cloud-capacity":
            return "雲端容量持續不足：查 runner 容量或改道標籤後 gh run rerun --failed"
        return "真缺陷（重跑仍紅或無法重跑）：依 log 修復並推送，讓同 workflow 的後代 run 轉綠"


def _scan(runs: list[dict], reds: list[dict], fixed: dict[int, str], *, run: Runner,
          ledger: capacity.RerunLedger, now: Callable[[], datetime], emit: Callable[[str], None],
          dry_run: bool) -> tuple[list[heal.HealRow], set[int]]:
    """挑本趟要重跑的紅（每 workflow 至多一支、忙碌者不動）並執行；回 (結果, 處理中 run)。"""
    newest = sorted(reds, key=lambda r: (str(r.get("createdAt")), run_key(r)), reverse=True)
    probe = heal.apply(newest, fixed, run=run, ledger=ledger, now=now, say=lambda _s: None,
                       dry_run=True)
    ready = {x.run for x in probe if x.action in _WOULD}
    busy = {r.get("workflowName") for r in runs if r.get("status") != "completed"}
    picked: dict[str, dict] = {}
    for r in newest:
        wf = str(r.get("workflowName"))
        if run_key(r)[0] in ready and wf not in busy:
            picked.setdefault(wf, r)
    done = heal.apply(list(picked.values()), fixed, run=run, ledger=ledger, now=now, say=emit,
                      dry_run=dry_run)
    failed = {x.run for x in done if x.action == "rerun-failed"}
    pending = ready | {x.run for x in (*probe, *done) if x.action in _ACTED}
    return done, pending - failed


def _items(runs: list[dict], fixed: dict[int, str], pending: set[int], *,
           ledger: capacity.RerunLedger, run: Runner, now: datetime,
           branch: str) -> list[Item]:
    owners = redaudit.audit(runs, now=now, minutes=0, trace_rows=ledger.all_rows(), oir=OirView(),
                            branches=[], fixed=fixed, is_ancestor=redaudit.ancestor_fn(run),
                            branch=branch)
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
                 and str(p.get("createdAt")) > str(r.get("createdAt")) for p in active):
            state = "後代處理中"
        else:
            state = ORPHAN
        flow = failures.classify_reds({x.workflow: r}, run)[0]
        tests = tuple(dict.fromkeys(t for j in flow.jobs for t in j.failed_tests))
        out.append(Item(x, state, str(r.get("url") or ""),
                        str(r.get("updatedAt") or r.get("createdAt") or ""),
                        flow.category or "unknown", tests))
    return out


def render_body(items: list[Item]) -> str:
    """Issue 內文；第一行是內容指紋（已紅時數不入指紋，避免每小時洗版）。"""
    lines: list[str] = []
    keys: list[str] = []
    for it in items:
        x = it.row
        tests = "、".join(it.tests[:5]) or "（未抽到失敗測試名）"
        link = f"[run {x.run}]({it.url})" if it.url else f"run {x.run}"
        lines += [f"### {x.workflow}：{it.state}",
                  f"- {link}（attempt {x.attempt}）｜SHA `{x.sha[:12]}`｜類別 {it.category}",
                  f"- 紅起時間 {it.since}（本次更新時已紅 {x.minutes / 60:.1f} 小時）",
                  f"- 失敗測試：{tests}",
                  f"- 處置建議：{it.advice()}", ""]
        keys.append(f"{x.run}:{x.attempt}:{it.state}:{it.category}:{tests}")
    mark = hashlib.sha1("\n".join(sorted(keys)).encode("utf-8")).hexdigest()[:16]
    head = [f"<!-- ci-red-guard:fp={mark} -->",
            "main 上尚未證明已修復的紅燈（由 `ci-red-guard` workflow 自動維護，全部轉綠時自動關閉；"
            "請勿手改內文）。", ""]
    return "\n".join(head + lines)


def green_note(runs: list[dict]) -> str:
    """關閉時的轉綠證據：各 workflow 最新一支成功 run。"""
    latest: dict[str, dict] = {}
    for r in sorted(runs, key=lambda r: str(r.get("createdAt"))):
        if r.get("conclusion") == "success":
            latest[str(r.get("workflowName"))] = r
    rows = [f"- {wf}：run {r.get('databaseId')} @ `{str(r.get('headSha'))[:12]}` {r.get('url', '')}"
            for wf, r in sorted(latest.items())]
    return "\n".join(["窗內紅燈皆已轉綠或由後代綠證明修復。最新綠 run：", *rows])


def _write(argv: list[str], run: Runner) -> bool:
    try:
        rc, _out, err = run(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        rc, err = 1, str(exc)
    if rc != 0:
        print(f"gh {argv[1]} {argv[2]} 失敗 rc={rc}：{err.strip()}", flush=True)
    return rc == 0


def sync_issue(items: list[Item], inflight: bool, runs: list[dict], *, run: Runner,
               dry_run: bool) -> str | None:
    """唯一追蹤 Issue 的開／更新／重開／關閉；回動作字串，讀寫 GitHub 失敗回 None。"""
    found = gh_json(["gh", "issue", "list", "--label", LABEL, "--state", "all", "--limit", "50",
                     "--json", "number,title,state,body"], run)
    if not isinstance(found, list):
        return None
    mine = [i for i in found if i.get("title") == TITLE]
    opened = sorted((i for i in mine if str(i.get("state")).upper() == "OPEN"),
                    key=lambda i: i["number"])
    closed = sorted((i for i in mine if i not in opened), key=lambda i: i["number"])
    orphan = any(it.state == ORPHAN for it in items)
    body = render_body(items)
    steps: list[list[str]] = []
    action = "none"
    if not items and not inflight:
        if opened:
            action = "closed"
            steps.append(["gh", "issue", "close", str(opened[0]["number"]), "--comment",
                          green_note(runs)])
    elif opened and items:
        action = "unchanged"
        if body.splitlines()[0] not in str(opened[0].get("body")):
            action = "updated"
            steps.append(["gh", "issue", "edit", str(opened[0]["number"]), "--body", body])
    elif orphan and closed:
        number = str(closed[-1]["number"])
        action = "reopened"
        steps += [["gh", "issue", "reopen", number],
                  ["gh", "issue", "edit", number, "--body", body]]
    elif orphan:
        action = "created"
        steps += [["gh", "label", "create", LABEL, "--color", "B60205", "--description",
                   "CI 紅燈自動追蹤", "--force"],
                  ["gh", "issue", "create", "--title", TITLE, "--label", LABEL, "--body", body]]
    if dry_run:
        return f"would-{action}" if steps else action
    return action if all(_write(s, run) for s in steps) else None


def run_guard(*, since_days: int, branch: str, run: Runner, emit: Callable[[str], None],
              dry_run: bool = False,
              now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """一趟：撈 → 自癒重跑 → 稽核 → 同步追蹤 Issue。rc 0＝完成（有紅也是 0）｜3＝讀寫失敗。"""
    since = (now() - timedelta(days=since_days)).strftime("%Y-%m-%d")
    runs, full = heal.fetch_window_runs(run, branch, since, FIELDS)
    if runs is None:
        emit(f"{VERDICT_PREFIX}unknown reason=query_failed")
        return 3
    runs = [r for r in runs if r.get("workflowName") != redaudit.GUARD_WORKFLOW]
    reds = heal.unhealed_reds(runs, branch)
    ledger = capacity.RerunLedger(trace=lambda _row: None)
    ledger.seed(facts.facts_rows(reds, runs, run, now()))
    fixed = heal.fixed_by_map(reds, runs, run)
    done, pending = _scan(runs, reds, fixed, run=run, ledger=ledger, now=now, emit=emit,
                          dry_run=dry_run)
    items = _items(runs, fixed, pending, ledger=ledger, run=run, now=now(), branch=branch)
    inflight = any(r.get("status") != "completed" and int(r.get("attempt") or 1) > 1
                   for r in runs)
    action = sync_issue(items, inflight, runs, run=run, dry_run=dry_run)
    body = render_body(items) if items else "main 目前沒有未證明修復的紅燈。"
    emit(body)
    if full:
        emit("WARN 紅 run 查詢撈滿上限：更舊的紅可能未被稽核")
    _summary(body)
    if action is None:
        emit(f"{VERDICT_PREFIX}unknown reason=issue_sync_failed")
        return 3
    orphans = sum(it.state == ORPHAN for it in items)
    state = "open" if orphans else ("pending" if items or inflight else "ok")
    reran = sum(x.action in _ACTED and x.action != "awaiting" for x in done)
    emit(f"{VERDICT_PREFIX}{state} listed={len(items)} orphan={orphans} rerun={reran} "
         f"issue={action}{' dry_run=1' if dry_run else ''}")
    return 0


def _summary(body: str) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.write(body + "\n")
