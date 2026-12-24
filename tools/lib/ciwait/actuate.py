"""看板處置：重跑排程、macOS 讓路、改道與缺陷群 Issue（TCS-Autopilot §9.13；APD §21.12 三、四）。

WHY：判定只說「這筆該做什麼」，這裡決定「這一趟能不能做」並真的做。界線：
- 同一 workflow 一次至多一支，有排隊或進行中 run 就不發（舊提交帶舊併發設定，會互殺）。
- macOS 機器稀少：預跑＞main 最新＞其他＞舊紅重跑；取消只動排隊中、零步驟的舊紅重跑。
- 改道不改變原 run 的 attempt，所以冪等看 GitHub 上是否已有改道標籤的 dispatch run，不靠看板。
- 缺陷群以內文隱藏標記認人；Issue 清單讀不到或可能截斷 ⇒ 不建立任何東西。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from urllib.parse import quote

from . import board, capacity, decide, evidence, population
from .evidence import REPO, SIGNAL_DAYS, api, jobs_of
from .ghio import Runner, parse_ts
from .model import PREFLIGHT_PREFIX, TERMINAL, Item, Policy, ReadError, RunFact, State

PREFLIGHT, MAIN_TIP, OTHER, OLD_RED = range(4)
#: 機制自造的暫存分支；只有這些分支上的非綠 run 可刪（REQ-AP-CI-45）。
EPHEMERAL_PREFIXES = (PREFLIGHT_PREFIX, "ci-e2e/")
_QUEUED = frozenset({"queued", "waiting", "pending", "requested"})
#: 預跑等待端同一支 run 兩次動作至少隔這麼久（`cipreflight.BACKOFF_POLL_MIN`；少 1 分容時鐘誤差）。
PREFLIGHT_WAIT = timedelta(minutes=14)
#: 可改道的 workflow → (檔名, dispatch 輸入名, 改道標籤)；`macos-15-intel` 為 GitHub 的 x64 標籤。
ROUTES = {"macos-compat-ci": ("macos-compat-ci.yml", "macos_runner", "macos-15-intel")}

ISSUE_LABEL, VERDICT_PREFIX = "ci-defect", "verdict:"
#: 多個判定標籤並存時取最保守者。
VERDICTS = ("open", "bypassed", "rooted")
ISSUE_LIMIT = 1000
#: 一趟至多新開幾張（GitHub 次級速率限制）；其餘下一趟續開。
MAX_NEW_ISSUES = 20
#: 群標記只認**內文第一行**：後面的內文含外來 log。
_MARK = re.compile(r"\A\s*<!-- ci-group:([0-9a-f]{16}) -->[ \t\r]*(?=\n|\Z)")


def _ok(argv: list[str], run: Runner) -> str | None:
    """會改動遠端的呼叫：成功回 stdout，失敗回 None。"""
    try:
        rc, out, _err = run(argv)
    except (OSError, subprocess.SubprocessError):
        return None
    return out if rc == 0 else None


# ── 排程 ─────────────────────────────────────────────────────────────────────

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
    """`action_required`（fork 待核准）與略過永遠不重跑。"""
    return (item.state is State.RERUN and bool(item.action) and item.run.status == "completed"
            and item.run.conclusion not in ("action_required", "skipped"))


def _handed_over(fact: RunFact, runs: list[RunFact]) -> bool:
    """預跑分支上同 workflow、同提交已有較新的 run（改派）：舊的不再重跑，否則兩邊搶同一臺機器。"""
    return fact.branch.startswith(PREFLIGHT_PREFIX) and any(
        r.id > fact.id and (r.workflow, r.sha, r.branch) == (fact.workflow, fact.sha, fact.branch)
        for r in runs)


def schedule(items: list[Item], runs: list[RunFact], now: datetime, *, self_id: int = 0,
             skip: frozenset[int] = frozenset(), taken: frozenset[str] = frozenset()) -> list[Item]:
    """本趟可執行的重跑（沒被拒過的先、舊的先）。讓路者留在 `items` 原位、理由改成 `yield`（不耗
    重跑次數）。`now` 不影響挑選：到不到點已由 `decide` 寫在 `action` 上。
    `self_id`＝正在跑這一趟的 run：它自己（與排在它後面的同 workflow run，併發組 `queue: max`
    不互相取消）不算忙碌，否則守護自身的紅永遠不會被重跑。`skip`／`taken`＝本趟已試過的 run 與
    已發出重跑的 workflow。"""
    tip, mac = _main_tip(runs), Policy().macos_workflows
    own = next((r.workflow for r in runs if r.id == self_id), None)
    live = [r for r in runs if r.status != "completed" and r.id != self_id
            and not (r.workflow == own and r.status in _QUEUED)]
    busy = {r.workflow for r in live} | taken
    mac_busy_higher = any(r.workflow in mac and priority(r, tip) < OLD_RED for r in live)

    def level(fact: RunFact) -> int:
        return priority(replace(fact, attempt=fact.attempt + 1), tip)

    def rank(pair: tuple[int, Item]) -> tuple[bool, int, datetime, int]:
        fact = pair[1].run
        return pair[1].evidence.rerun_errors > 0, level(fact), fact.created_at, fact.id

    chosen: list[Item] = []
    todo = ((i, x) for i, x in enumerate(items) if _executable(x) and x.run.id not in skip)
    for index, item in sorted(todo, key=rank):
        workflow = item.run.workflow
        if _handed_over(item.run, runs):
            items[index] = replace(item, reason="預跑分支：已由同提交較新的 run 接手")
            continue
        if workflow in mac and mac_busy_higher and level(item.run) == OLD_RED:
            items[index] = replace(item, reason="yield")
            continue
        if workflow not in busy:
            busy.add(workflow)
            chosen.append(item)
    return chosen


def yield_low(runs: list[RunFact], *, run: Runner, dry_run: bool) -> list[int]:
    """推預跑分支或 main 前讓出機器：只取消尚在排隊、零步驟的舊紅重跑。先全部查完再取消，
    任一讀不到 ⇒ `ReadError`、一支都不取消。"""
    tip, mac = _main_tip(runs), Policy().macos_workflows
    idle: list[int] = []
    for fact in runs:
        if (fact.workflow not in mac or fact.status not in _QUEUED
                or priority(fact, tip) != OLD_RED):
            continue
        now_run = api(f"{REPO}/actions/runs/{fact.id}", run)
        if not isinstance(now_run, dict):
            raise ReadError(f"run {fact.id} 形狀不對")
        if now_run.get("status") not in _QUEUED or now_run.get("run_attempt") != fact.attempt:
            continue
        jobs = jobs_of(fact.id, fact.attempt, run)
        if any(j.get("status") == "in_progress" or (j.get("status") != "completed"
                                                    and j.get("steps")) for j in jobs):
            continue
        idle.append(fact.id)
    if dry_run:
        return idle
    return [rid for rid in idle if _ok(["gh", "run", "cancel", str(rid)], run) is not None]


# ── 執行 ─────────────────────────────────────────────────────────────────────

def _dispatched(file: str, label: str, sha: str, run: Runner) -> bool:
    """該提交是否已改道過。dispatch run 的 job 還沒出現或沒帶 labels ⇒ 當作是（寧可不再派）。"""
    body = api(f"{REPO}/actions/workflows/{file}/runs?event=workflow_dispatch&head_sha={sha}"
               "&per_page=30", run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list) or len(rows) < int(body.get("total_count") or 0):
        raise ReadError(f"{file} 的 dispatch 清單不完整")
    for row in rows:
        jobs = jobs_of(int(row["id"]), int(row.get("run_attempt") or 1), run)
        if not any("labels" in j for j in jobs) or any(label in (j.get("labels") or [])
                                                       for j in jobs):
            return True
    return False


def _post(argv: list[str], run: Runner) -> str:
    """會改動遠端的呼叫：成功回空字串，失敗回原因（寫進看板）。"""
    try:
        rc, out, err = run(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__} {exc}"
    return "" if rc == 0 else " ".join((err or out or f"rc={rc}").split())[:160]


def _reroute(fact: RunFact, run: Runner, dry_run: bool) -> str | None:
    """改派機型。回空字串＝已派（或早就派過）；None＝分支已前進、不適用；其他＝失敗原因。"""
    route = ROUTES.get(fact.workflow)
    if route is None:
        return None
    file, key, label = route
    try:
        tip = api(f"{REPO}/branches/{fact.branch}", run)["commit"]["sha"]
        if tip != fact.sha:
            return None  # dispatch 只能指 ref：分支已前進就不是這筆了
        if _dispatched(file, label, fact.sha, run):
            return ""
    except (ReadError, KeyError, TypeError) as exc:
        return f"改派前查詢失敗：{' '.join(str(exc).split())[:120]}"
    return "" if dry_run else _post(["gh", "workflow", "run", file, "--ref", fact.branch,
                                     "-f", f"{key}={label}"], run)


def _send(fact: RunFact, action: str, run: Runner, dry_run: bool) -> str | None:
    """發一個重跑類動作：空字串＝已發（或別人已經發了）；None＝改派不適用（沒有發、不算被拒）；
    其他＝被拒原因。"""
    if action == "reroute":
        return _reroute(fact, run, dry_run)
    if dry_run:
        return ""
    if action == "rerun_failed":
        ok, err = capacity.rerun_failed(fact.id, run)
        why = "" if ok else " ".join((err or "rerun 失敗").split())[:160]
    else:
        why = _post(["gh", "api", "-X", "POST", f"{REPO}/actions/runs/{fact.id}/rerun"], run)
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
        fact = population._fact(api(f"{REPO}/actions/runs/{rid}", run))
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

# ── 缺陷群 Issue ─────────────────────────────────────────────────────────────

def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _issues(run: Runner) -> dict[str, dict]:
    """標記摘要 → Issue（同摘要取編號最小者）。"""
    try:
        rc, out, err = run(["gh", "issue", "list", "--label", ISSUE_LABEL, "--state", "all",
                            "--limit", str(ISSUE_LIMIT), "--json",
                            "number,title,state,body,labels,closedAt"])
        rows = json.loads(out) if rc == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ReadError(f"gh issue list 失敗：{type(exc).__name__}") from exc
    if not isinstance(rows, list):
        raise ReadError(f"gh issue list rc={rc}：{err.strip()[:160]}")
    if len(rows) >= ISSUE_LIMIT:
        raise ReadError("缺陷群 Issue 達清單上限，可能截斷")
    found: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: r["number"]):
        if hit := _MARK.match(str(row.get("body"))):
            found.setdefault(hit.group(1), row)
    return found


def _verdict(issue: dict) -> str:
    names = {str(label.get("name")) for label in issue.get("labels") or []}
    return next((v for v in VERDICTS if VERDICT_PREFIX + v in names), "")


def _create(key: str, lines: list[str], run: Runner) -> int:
    """開一張缺陷群 Issue；失敗回 0（下一趟重試；先查清單所以不會重複）。"""
    for name, color in ((ISSUE_LABEL, "b60205"), *((VERDICT_PREFIX + v, "ededed")
                                                   for v in VERDICTS)):
        _ok(["gh", "label", "create", name, "--color", color, "--force"], run)
    body = "\n".join([f"<!-- ci-group:{_digest(key)} -->",
                      f"成因群：{board.safe_text(key, 2000)}", "", *lines])
    out = _ok(["gh", "issue", "create", "--title", f"CI 缺陷群：{board.safe_text(key, 180)}",
               "--label", ISSUE_LABEL, "--body", body[:60_000]], run)
    hit = re.search(r"/issues/(\d+)", out or "")
    return int(hit.group(1)) if hit else 0


def _describe(members: list[Item]) -> list[str]:
    ev = next((m for m in members if m.run.event in board.TRUSTED_EVENTS), members[0]).evidence
    safe = board.safe_text
    tail = "\n".join(safe(ln, 300, flat=False) for ln in ev.log_tail.splitlines()[-20:])
    note = "log 已過期（log-expired）" if ev.log_expired else (
        "抽取失敗：log 讀得到但抽不到測試名" if ev.extract_failed else "")
    return [f"類別：{ev.category}　{note}",
            f"失敗 job：{safe('、'.join(ev.failed_jobs), 300)}",
            f"失敗測試：{safe('、'.join(ev.failed_tests[:30]), 3000) or '（無）'}", "",
            "成員 run：", *(f"- {m.run.id}（{m.run.sha[:12]}）{safe(m.run.url, 300)}"
                          for m in members[:30]),
            "", "log 尾段：", "```", tail, "```"]


_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")


def _compare(base: str, head: str, run: Runner) -> str:
    body = api(f"{REPO}/compare/{base}...{head}?per_page=1", run)
    if not isinstance(body, dict) or not body.get("status"):
        raise ReadError("compare 回應缺 status")
    return str(body["status"])


def _fix_problem(proof: str, members: list[Item], run: Runner) -> str:
    """`rooted` 的證明：指得出 main 上的修復提交，且不是紅提交本來就含有的。回拒絕原因或空字串。"""
    hit = _SHA.search(proof)
    if not hit:
        return "rooted 須指出 main 上的修復提交（--proof 含提交 SHA）"
    body = api(f"{REPO}/commits/{hit.group(0)}", run)
    sha = str(body.get("sha") or "") if isinstance(body, dict) else ""
    if not sha:
        raise ReadError("提交查詢缺 sha")
    if _compare("main", sha, run) not in ("behind", "identical"):
        return f"not-on-main：{sha[:12]} 不在 main 上"
    for red_sha in sorted({m.run.sha for m in members}):
        if _compare(sha, red_sha, run) in ("ahead", "identical"):
            return f"紅提交 {red_sha[:12]} 本來就含有 {sha[:12]}，它修不了這個紅"
    return ""


def set_verdict(issue: int, verdict: str, proof: str, *, members: list[Item],
                run: Runner) -> tuple[int, str]:
    """歷史缺陷群的人工判定：掛 `verdict:` 標籤並留證明。`members`＝看板上該群未終態成員。
    rc 0 已寫｜1 拒絕（沒寫）｜3 讀寫失敗。"""
    def out(rc: int, word: str) -> tuple[int, str]:
        return rc, f"CI_VERDICT={word} issue={issue} verdict={board.safe_text(verdict, 20)}"

    if verdict not in VERDICTS or not proof.strip():
        return out(1, "refused reason=判定限 rooted／bypassed／open 且 --proof 不得空白")
    try:
        rc, raw, _err = run(["gh", "issue", "view", str(issue), "--json", "state,labels"])
        if rc != 0:
            return out(3, "failed reason=Issue 讀不到")
        names = {str(x.get("name")) for x in json.loads(raw)["labels"]}
        if ISSUE_LABEL not in names:
            return out(1, f"refused reason=不是缺陷群 Issue（缺 {ISSUE_LABEL} 標籤）")
        if verdict == "rooted" and (why := _fix_problem(proof, members, run)):
            return out(1, f"refused reason={why}")
    except (ReadError, OSError, subprocess.SubprocessError, ValueError, KeyError,
            TypeError, AttributeError) as exc:
        return out(3, f"failed reason={' '.join(str(exc).split())[:160]}")
    for name in VERDICTS:
        _ok(["gh", "label", "create", VERDICT_PREFIX + name, "--color", "ededed", "--force"], run)
    others = ",".join(VERDICT_PREFIX + v for v in VERDICTS if v != verdict)
    edit = ["gh", "issue", "edit", str(issue), "--add-label", VERDICT_PREFIX + verdict,
            "--remove-label", others]
    note = f"判定 {verdict}。證明：{board.safe_text(proof, 1000)}"
    if _ok(edit, run) is None or _ok(["gh", "issue", "comment", str(issue), "--body", note],
                                     run) is None:
        return out(3, "failed reason=寫入被拒")
    if verdict == "rooted" and not members:  # 沒有非綠成員（偶發群）：看板不會替它關
        _ok(["gh", "issue", "close", str(issue)], run)
    return out(0, "ok")


def sync_groups(items: list[Item], *, run: Runner, dry_run: bool) -> dict[str, tuple[int, str]]:
    """一群一張 Issue：缺者建立、人手關掉而成員未終態者重開；成員全終態時，有修復證明或判定
    `rooted` 者關閉，含 `never_landed` 成員者留言說明後關閉（偶發群除外）。回
    `{群鍵: (編號, 判定)}`。"""
    issues = _issues(run)
    groups: dict[str, list[Item]] = {}
    for item in items:
        if item.evidence.group:
            groups.setdefault(item.evidence.group, []).append(item)
    out: dict[str, tuple[int, str]] = {}
    opened = 0
    for key, members in sorted(groups.items()):
        issue = issues.get(_digest(key))
        if issue is None:
            if (dry_run or opened >= MAX_NEW_ISSUES
                    or not any(m.action == "open_group" for m in members)):
                continue
            number = _create(key, _describe(members), run)
            if number:
                opened += 1
                out[key] = (number, "")
            continue
        verdict = _verdict(issue)
        out[key] = (issue["number"], verdict)
        if dry_run:
            continue
        closed = str(issue.get("state")).upper() == "CLOSED"
        live = [m for m in members if m.state not in TERMINAL]
        # 成員還沒讀到 rooted 就仍非終態是正常的一趟時差；讀到了仍非終態才算人手關早了
        if closed and live and (verdict != "rooted"
                                or any(m.evidence.verdict == "rooted" for m in live)):
            _ok(["gh", "issue", "reopen", str(issue["number"])], run)
        elif not closed and not live and (
                verdict == "rooted"
                or any(m.state is State.FIXED and m.evidence.fix for m in members)):
            _ok(["gh", "issue", "close", str(issue["number"])], run)
        elif (not closed and not live and not is_flaky_body(issue.get("body"))
                and any(m.evidence.never_landed for m in members)):
            _ok(["gh", "issue", "close", str(issue["number"]), "--comment", _UNLANDED_NOTE], run)
    return out


_UNLANDED_NOTE = ("本群已無未終態成員：紅提交從未進 main，且分支／PR 已收掉（never_landed）。"
                  "自動關閉；這不是「已修復」，沒有刪除任何 run。")


def sync_signals(signals: list[dict], *, run: Runner, dry_run: bool, now: datetime,
                 quiet: list[int] | None = None) -> dict[str, tuple[int, str]]:
    """偶發信號同鍵 14 天內來自兩支不同 run ⇒ 立缺陷群（REQ-AP-CI-51）。關閉後又再犯即重開。
    就地在信號列記 `issue`／`open`：看板、派修與積壓由此看得到這種沒有非綠成員的群。
    `quiet` 收窗內一次都沒再犯、Issue 仍開著的偶發群編號（看板淡出時留一行）。"""
    cutoff = now - timedelta(days=SIGNAL_DAYS)
    hits: dict[str, dict[int, datetime]] = {}
    for row in signals:
        at = parse_ts(row.get("at"))
        if row.get("key") and at and at > cutoff:
            hits.setdefault(row["key"], {})[row["run"]] = at
    repeated = {key: seen for key, seen in hits.items() if len(seen) >= 2}
    issues = _issues(run)
    if quiet is not None:
        recent = {_digest(key) for key in hits}
        quiet += [i["number"] for mark, i in issues.items()
                  if mark not in recent and is_flaky_body(i.get("body"))
                  and str(i.get("state")).upper() == "OPEN" and _verdict(i) != "rooted"]
    out: dict[str, tuple[int, str]] = {}
    for key, seen in sorted(repeated.items()):
        issue = issues.get(_digest(key))
        if issue is None:
            if not dry_run and len(out) < MAX_NEW_ISSUES:
                number = _create(key, [f"{FLAKY_LINE}兩次以上。", "",
                                       *(f"- run {rid}" for rid in sorted(seen))], run)
                if number:
                    out[key] = (number, "")
                    _annotate(signals, key, number, True)
            continue
        verdict = _verdict(issue)
        out[key] = (issue["number"], verdict)
        closed_at = parse_ts(issue.get("closedAt"))
        again = bool(closed_at) and max(seen.values()) > closed_at
        if not dry_run and again:
            _ok(["gh", "issue", "reopen", str(issue["number"])], run)
        is_open = str(issue.get("state")).upper() != "CLOSED" or again
        _annotate(signals, key, issue["number"], is_open and verdict != "rooted")
    return out


#: 偶發群 Issue 內文的類別行開頭（沒有非綠成員 ≠ 已解）。
FLAKY_LINE = "偶發：重跑轉綠"


def is_flaky_body(body: object) -> bool:
    """只看內文開頭幾行：log 尾段裡的同樣字樣不算。"""
    return any(ln.startswith(FLAKY_LINE) for ln in str(body).split("\n")[1:5])


def _annotate(signals: list[dict], key: str, number: int, is_open: bool) -> None:
    for row in signals:
        if row.get("key") == key:
            row["issue"], row["open"] = number, is_open


# ── 刪除（限機制自造的暫存分支）──────────────────────────────────────────────

def _branch_gone(branch: str, run: Runner) -> bool:
    """只有明確的 404 算不存在；其他讀不到一律 `ReadError`。"""
    try:
        rc, _out, err = run(["gh", "api", f"{REPO}/branches/{quote(branch, safe='')}"])
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"分支查詢失敗：{type(exc).__name__}") from exc
    if rc == 0:
        return False
    if "HTTP 404" in err:
        return True
    raise ReadError(f"分支查詢 rc={rc}：{err.strip()[:160]}")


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
        row = api(f"{REPO}/actions/runs/{rid}", run)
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
            "reason": reason})
        state.items = [i for i in state.items if i.run.id != rid]
        if not board.save(state, run):
            return out(3, "failed reason=board-write-rejected")
    except (ReadError, KeyError, TypeError) as exc:
        return out(3, f"failed reason={' '.join(str(exc).split())[:160]}")
    if _ok(["gh", "api", "-X", "DELETE", f"{REPO}/actions/runs/{rid}"], run) is None:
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
        body = api(f"{REPO}/actions/runs?branch={quote(branch, safe='')}&per_page=100", run)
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
