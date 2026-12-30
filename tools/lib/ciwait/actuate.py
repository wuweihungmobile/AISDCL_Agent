"""看板處置：重跑排程、macOS 讓路、改道與缺陷群 Issue（TCS-Autopilot §9.13；APD §21.12 三、四）。

WHY：判定只說「這筆該做什麼」，這裡決定「這一趟能不能做」並真的做。界線：
- 同一 workflow 一次至多一支，有排隊或進行中 run 就不發（舊提交帶舊併發設定，會互殺）。
- macOS 機器稀少：預跑＞main 最新＞其他＞舊紅重跑；讓路＝不發重跑。**不取消任何 run**：取消本身就是
  一筆我們自己造的非綠（掌舵者 2026-12-24「不能見紅」），已在排隊的重跑至多佔一個位子，等它跑完。
  唯一例外＝排隊 6 小時還沒開始的（`_cancel`）：它不會自己結束，不取消就不能重跑，還一直佔著位子。
- 改道不改變原 run 的 attempt，所以冪等看 GitHub 上是否已有改道標籤的 dispatch run，不靠看板。
- 缺陷群以內文隱藏標記認人；Issue 清單讀不到或可能截斷 ⇒ 不建立任何東西。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from urllib.parse import quote

from . import board, capacity, decide, evidence, population
from .evidence import REPO, jobs_of
from .ghio import GhError, Runner, gh_read, gh_write, parse_ts
from .groups import (  # noqa: F401  -- 呼叫端與測試沿用 `actuate.<名>`
    FLAKY_LINE,
    ISSUE_LABEL,
    ISSUE_LIMIT,
    MAX_NEW_ISSUES,
    VERDICT_PREFIX,
    VERDICTS,
    _digest,
    _issues,
    is_flaky_body,
    set_verdict,
    sync_groups,
    sync_signals,
)
from .model import (
    CANCEL_STUCK,
    E2E_PREFIX,
    PREFLIGHT_PREFIX,
    TERMINAL,
    YIELD,
    Item,
    Policy,
    ReadError,
    RunFact,
    State,
    stuck_in_queue,
)
from .quota import throttled

PREFLIGHT, MAIN_TIP, OTHER, OLD_RED = range(4)
#: 機制自造的暫存分支；只有這些分支上的非綠 run 可刪（REQ-AP-CI-45）。
EPHEMERAL_PREFIXES = (PREFLIGHT_PREFIX, E2E_PREFIX)
_QUEUED = frozenset({"queued", "waiting", "pending", "requested"})
#: 預跑等待端同一支 run 兩次動作至少隔這麼久（`cipreflight.BACKOFF_POLL_MIN`；少 1 分容時鐘誤差）。
PREFLIGHT_WAIT = timedelta(minutes=14)
#: 可改道的 workflow → (檔名, dispatch 輸入名, 改道標籤)；`macos-15-intel` 為 GitHub 的 x64 標籤。
ROUTES = {"macos-compat-ci": ("macos-compat-ci.yml", "macos_runner", "macos-15-intel")}

def _main_tip(runs: list[RunFact]) -> str:
    pushes = [r for r in runs if r.branch == "main" and r.event == "push"]
    return max(pushes, key=lambda r: (r.created_at, r.id)).sha if pushes else ""


def priority(fact: RunFact, main_tip: str) -> int:
    """0 預跑｜1 main 最新｜2 其他｜3 舊紅重跑。"""
    if fact.branch.startswith(PREFLIGHT_PREFIX):
        return PREFLIGHT
    if fact.branch == "main" and fact.sha == main_tip:
        return MAIN_TIP
    return OLD_RED if fact.attempt > 1 else OTHER


def _executable(item: Item) -> bool:
    """`action_required`（fork 待核准）與略過永遠不重跑；還沒跑完的只有卡死的排隊能動（取消它，結了
    案的也收，不讓它一直掛在排隊中）。"""
    waiting = item.run.status != "completed"
    if waiting or item.action == CANCEL_STUCK:
        return waiting and item.action == CANCEL_STUCK
    return (item.state is State.RERUN and bool(item.action)
            and item.run.conclusion not in ("action_required", "skipped"))


def _handed_over(fact: RunFact, runs: list[RunFact]) -> bool:
    """預跑分支上同 workflow、同提交已有較新的 run（改派）：舊的不再重跑，否則兩邊搶同一臺機器。"""
    return fact.branch.startswith(PREFLIGHT_PREFIX) and any(
        r.id > fact.id and (r.workflow, r.sha, r.branch) == (fact.workflow, fact.sha, fact.branch)
        for r in runs)


def schedule(items: list[Item], runs: list[RunFact], now: datetime, *, self_id: int = 0,
             skip: frozenset[int] = frozenset(), taken: frozenset[str] = frozenset()) -> list[Item]:
    """本趟可執行的重跑：沒被拒過的先、最久沒動過的先（沒機器時才會輪流，別支不會餓死）。讓路與排在同
    workflow 別支後面的留在 `items` 原位、理由改成 `yield`（不耗重跑次數；守衛看它才知道是在排隊）。
    `now` 只用來認卡死的排隊（不算忙碌）；到點沒已由 `decide` 寫在 `action`。`self_id`＝正在跑這一趟
    的 run：它自己（與排在它後面的同 workflow run，`queue: max` 不互相取消）不算忙碌，否則守護自身的
    紅永遠不會被重跑。`skip`／`taken`＝本趟已試過的 run 與已發出重跑的 workflow。"""
    tip, mac = _main_tip(runs), Policy().macos_workflows
    own = next((r.workflow for r in runs if r.id == self_id), None)
    live = [r for r in runs if r.status != "completed" and r.id != self_id
            and not stuck_in_queue(r, now)
            and not (r.workflow == own and r.status in _QUEUED)]
    busy = {r.workflow for r in live} | taken
    mac_busy_higher = any(r.workflow in mac and priority(r, tip) < OLD_RED for r in live)

    def level(fact: RunFact) -> int:
        return priority(replace(fact, attempt=fact.attempt + 1), tip)

    def rank(pair: tuple[int, Item]) -> tuple[bool, int, datetime, int]:
        fact = pair[1].run
        return pair[1].evidence.rerun_errors > 0, level(fact), fact.updated_at, fact.id

    chosen: list[Item] = []
    todo = ((i, x) for i, x in enumerate(items) if _executable(x) and x.run.id not in skip)
    for index, item in sorted(todo, key=rank):
        workflow = item.run.workflow
        if item.action == CANCEL_STUCK:  # 只是取消，不佔機器：不必等，也不佔這支 workflow 的名額
            chosen.append(item)
            continue
        if _handed_over(item.run, runs):
            items[index] = replace(item, reason="預跑分支：已由同提交較新的 run 接手")
            continue
        if workflow in busy or (workflow in mac and mac_busy_higher
                                and level(item.run) == OLD_RED):
            items[index] = replace(item, reason=YIELD)
            continue
        busy.add(workflow)
        chosen.append(item)
    return chosen


# ── 執行 ─────────────────────────────────────────────────────────────────────

def _dispatched(file: str, label: str, sha: str, run: Runner) -> bool:
    """該提交是否已改道過。dispatch run 的 job 還沒出現或沒帶 labels ⇒ 當作是（寧可不再派）。"""
    body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs"
                    f"?event=workflow_dispatch&head_sha={sha}&per_page=30"], run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list) or len(rows) < int(body.get("total_count") or 0):
        raise ReadError(f"{file} 的 dispatch 清單不完整")
    for row in rows:
        jobs = jobs_of(int(row["id"]), int(row.get("run_attempt") or 1), run)
        if not any("labels" in j for j in jobs) or any(label in (j.get("labels") or [])
                                                       for j in jobs):
            return True
    return False


def _reroute(fact: RunFact, run: Runner, dry_run: bool) -> str | None:
    """改派機型。回空字串＝已派（或早就派過）；None＝分支已前進、不適用；其他＝失敗原因。"""
    route = ROUTES.get(fact.workflow)
    if route is None:
        return None
    file, key, label = route
    try:
        tip = gh_read(["gh", "api", f"{REPO}/branches/{fact.branch}"], run)["commit"]["sha"]
        if tip != fact.sha:
            return None  # dispatch 只能指 ref：分支已前進就不是這筆了
        if _dispatched(file, label, fact.sha, run):
            return ""
    except (ReadError, KeyError, TypeError) as exc:
        return f"改派前查詢失敗：{' '.join(str(exc).split())[:120]}"
    return "" if dry_run else gh_write(["gh", "workflow", "run", file, "--ref", fact.branch,
                                        "-f", f"{key}={label}"], run)[0]


def _on_route(fact: RunFact, run: Runner) -> bool:
    """最近一次執行非綠的 job 是否已在改派標籤上；讀不到當不是（照舊走改派）。"""
    route = ROUTES.get(fact.workflow)
    if route is None:
        return False
    try:
        jobs = jobs_of(fact.id, fact.attempt, run)
    except ReadError:
        return False
    return any(j.get("conclusion") != "success" and route[2] in (j.get("labels") or [])
               for j in jobs)


def _cancel(fact: RunFact, run: Runner) -> str | None:
    """取消卡死的排隊；回傳同 `_send`。清單是幾分鐘前的，動手前再讀一次：開始跑了、或剛有人按了
    重跑（更新時間變了，重新排隊）就不動它。"""
    path = f"{REPO}/actions/runs/{fact.id}"
    try:
        row = gh_read(["gh", "api", path], run)
        if row.get("status") != "queued" or parse_ts(row.get("updated_at")) != fact.updated_at:
            return ""
        why = gh_write(["gh", "api", "-X", "POST", f"{path}/cancel"], run)[0]
    except ReadError as exc:
        why = " ".join(str(exc).split())[:160]
    return None if why and throttled(why) else why


def _send(fact: RunFact, action: str, run: Runner, dry_run: bool) -> str | None:
    """發一個重跑類動作：空字串＝已發（或別人已經發了）；None＝沒有發、也不算被拒（改派不適用、
    或額度擋下）；其他＝被拒原因。"""
    if action == "reroute":
        if not _on_route(fact, run):
            why = _reroute(fact, run, dry_run)
            return None if why and throttled(why) else why
        # 這一次已經在改派機型上：另派一支只會多佔機器、多一筆非綠
        action = "rerun_failed" if fact.conclusion in ("failure", "timed_out") else "rerun_all"
    if dry_run:
        return ""
    if action == CANCEL_STUCK:
        return _cancel(fact, run)
    if action == "rerun_failed":
        ok, err = capacity.rerun_failed(fact.id, run)
        why = "" if ok else " ".join((err or "rerun 失敗").split())[:160]
    else:
        why = gh_write(["gh", "api", "-X", "POST", f"{REPO}/actions/runs/{fact.id}/rerun"],
                       run)[0]
    if why and throttled(why):
        return None  # 額度擋下的：沒發出去，也不是 GitHub 拒絕
    return "" if why and capacity.already_moved(fact.id, fact.attempt, run) else why


def execute(items: list[Item], *, run: Runner, dry_run: bool,
            errors: dict[int, str] | None = None) -> list[tuple[int, bool]]:
    """對可執行項發重跑或改道；回 `(run id, 是否成功)`，被拒原因記進 `errors`。
    取消型整支重跑，其餘只重跑失敗 job。"""
    done: list[tuple[int, bool]] = []
    for item in items:
        if not _executable(item):
            continue
        why = _send(item.run, item.action, run, dry_run)
        if why and errors is not None:
            errors[item.run.id] = why
        done.append((item.run.id, why == ""))
    return done


def preflight_retry(row: dict, *, run: Runner, now: datetime, say: Callable[[str], None]) -> bool:
    """預跑分支上即時額度用完的容量紅：滿 15 分就改派或重跑（等待端是第一線、看板守護後備）。
    `row`＝`gh run list` 列。回 True＝已發動作或別人已經動了（繼續等）。"""
    rid, attempt = int(row.get("databaseId") or 0), int(row.get("attempt") or 1)
    try:
        fact = population._fact(gh_read(["gh", "api", f"{REPO}/actions/runs/{rid}"], run))
        if fact.status != "completed" or fact.attempt > attempt:
            return True
        if now - fact.updated_at < PREFLIGHT_WAIT:
            return False
        action = "rerun_failed" if fact.conclusion in ("failure", "timed_out") else "rerun_all"
        # 已改派出去的那支（dispatch）不再改派，只重跑
        if (fact.workflow in Policy().macos_workflows and fact.event != "workflow_dispatch"
                and evidence.capacity_streak(fact, run) >= Policy().reroute_after):
            action = "reroute"
    except ReadError as exc:
        say(f"預跑重跑查詢失敗 run={rid}：{exc}")
        return False
    why = _send(fact, action, run, False)
    if why is None:  # 分支已前進／沒有改派路線：退回原地重跑
        action = "rerun_failed" if fact.conclusion in ("failure", "timed_out") else "rerun_all"
        why = _send(fact, action, run, False)
    say(f"預跑容量紅 run={rid} attempt={fact.attempt} ⇒ {action} {'已發' if not why else why}")
    return why == ""

# ── 刪除（限機制自造的暫存分支）──────────────────────────────────────────────

def _branch_gone(branch: str, run: Runner) -> bool:
    """只有明確的 404 算不存在；其他讀不到一律 `ReadError`。"""
    try:
        gh_read(["gh", "api", f"{REPO}/branches/{quote(branch, safe='')}"], run, raw=True)
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return True
        raise
    return False


_DELETE_OFF = "reason=delete-not-enabled（刪除 GitHub 執行紀錄須掌舵者開啟政策）"


def delete_ephemeral(rid: int, *, run: Runner, now: datetime, reason: str,
                     policy: Policy | None = None) -> tuple[int, str]:
    """刪一支暫存分支上的非綠 run：先在看板寫 `resolved` 並存檔成功，才刪。
    rc 0 已刪｜1 拒絕（政策沒開、或不屬可刪範圍）｜3 讀寫失敗（沒刪）。"""
    def out(rc: int, word: str) -> tuple[int, str]:
        return rc, f"CI_DELETE={word} run={rid}"

    if not (policy or Policy()).delete_ephemeral:
        return out(1, f"refused {_DELETE_OFF}")
    try:
        row = gh_read(["gh", "api", f"{REPO}/actions/runs/{rid}"], run)
        branch = str(row["head_branch"])
        if not branch.startswith(EPHEMERAL_PREFIXES):
            return out(1, "refused reason=not-ephemeral-branch")
        if row["status"] != "completed" or row["conclusion"] == "success":
            return out(1, "refused reason=not-nongreen")
        if not _branch_gone(branch, run):
            return out(1, "refused reason=branch-still-exists")
        state = board.load(run)
        if state is None:
            return out(3, "failed reason=no-board-to-record")
        state.resolved.append({
            "id": rid, "attempt": int(row.get("run_attempt") or 1), "how": "deleted",
            "at": now.isoformat(), "conclusion": row["conclusion"], "sha": row["head_sha"],
            "workflow": row.get("name"),
            "reason": reason})
        state.items = [i for i in state.items if i.run.id != rid]
        if not board.save(state, run):
            return out(3, "failed reason=board-write-rejected")
    except (ReadError, KeyError, TypeError) as exc:
        return out(3, f"failed reason={' '.join(str(exc).split())[:160]}")
    if gh_write(["gh", "api", "-X", "DELETE", f"{REPO}/actions/runs/{rid}"], run)[0]:
        return out(3, "failed reason=delete-rejected")
    return out(0, "ok")


def retire_branch(branch: str, *, run: Runner, now: datetime, say=print,
                  policy: Policy | None = None) -> int:
    """預跑分支收尾：非綠 run 先取證歸群（缺陷群 Issue）；政策開了刪除才逐支刪。
    rc 0 完成（政策沒開＝只歸群、不刪）｜1／3 有沒做完的。"""
    if not branch.startswith(EPHEMERAL_PREFIXES):
        say(f"CI_DELETE=refused reason=not-ephemeral-branch branch={branch}")
        return 1
    try:
        query = f"branch={quote(branch, safe='')}&per_page=100"
        body = gh_read(["gh", "api", f"{REPO}/actions/runs?{query}"], run)
        rows = [r for r in body["workflow_runs"]
                if r["status"] == "completed" and r["conclusion"] != "success"]
        facts = [population._fact(r) for r in body["workflow_runs"]]
        items = []
        for fact in [f for f in facts if f.id in {r["id"] for r in rows}]:
            ev = evidence.collect(fact, facts, None, run=run)
            items.append(decide.decide(fact, ev, Policy(), None, now))
        grouped = [replace(i, action="open_group") for i in items
                   if i.evidence.group and i.state not in TERMINAL]
        sync_groups(grouped, run=run, dry_run=False)
    except (ReadError, KeyError, TypeError) as exc:
        say(f"CI_DELETE=failed branch={branch} reason={' '.join(str(exc).split())[:160]}")
        return 3
    if not (policy or Policy()).delete_ephemeral:
        say(f"CI_DELETE=skipped {_DELETE_OFF} branch={branch} kept={len(rows)} "
            f"grouped={len(grouped)}")
        return 0
    worst = 0
    for row in rows:
        rc, line = delete_ephemeral(row["id"], run=run, now=now, reason=f"暫存分支 {branch} 收尾",
                                    policy=policy)
        say(line)
        worst = max(worst, rc)
    return worst
