"""看板的一趟：母體 → 取證 → 判定 → 缺陷群 → 重跑 → 寫看板與固定 Issue（APD §21.12；§9.13）。

WHY：各步的判準各住各的模組，本檔只管順序與三條界線：
- 母體或對帳讀不到 ⇒ 整趟 `unknown`，上一份清單與它的時間原樣保留；單筆取證讀不到只讓該筆
  維持 TRIAGE 並記原因。
- API 配額以**呼叫次數**計（每趟上限 `CALL_CAP`，再受 `rate_limit` 剩餘額度限制）；用完就停，
  半套的證據不寫入，留給下一趟。
- 守護有牆鐘上限：取證滿 `EVIDENCE_WALL_SEC` 就停、已取到的先存（途中每 `CHECKPOINT_EVERY` 筆
  也存一次），重跑與寫看板照做。
- `dry_run` 一個字都不寫出去。
- 開趟先問剩餘額度，不夠就整趟不做、接力睡到重置（`quota`）；額度擋下的不算失敗。
- 平時只讀最近幾頁加看板存量，逐結論對不上、有未取證的舊項、或距上次全量滿一天才全量讀。
任何輸出的 CI 狀態只有 `CI_BOARD=` 這一行。
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from . import actuate, board, decide, evidence, population, quota
from .ghio import Runner, parse_ts
from .model import TERMINAL, Board, Evidence, Item, Policy, ReadError, RunFact, State, Trust
from .quota import Meter

#: 雲端每趟 API 呼叫上限（`GITHUB_TOKEN` 每小時 1000 次）。
CALL_CAP = 600
#: 取證預算裡留給偶發信號的上限（否則歷史積壓會一直把它擠掉）。
SIGNAL_RESERVE = 100
#: 取證階段的牆鐘上限（守護 job 30 分逾時，留時間做重跑與寫看板）。
EVIDENCE_WALL_SEC, CHECKPOINT_EVERY = 20 * 60, 50
#: 重跑被拒後同一趟改挑下一筆的回合數；一趟至多查幾支紅提交是否進過 main。
EXECUTE_ROUNDS, LANDING_PER_TICK = 3, 100
#: 這一趟失敗時多久後仍要回看（接力鏈不得因一次失敗中斷）。
FAILED_RECHECK_SEC = 1800
#: 全量讀清單至少一天一次；清單總數比上一版少超過這個比例＝不可信。
FULL_EVERY, SHRINK_LIMIT = timedelta(hours=24), 0.05


def _evidence_limit(meter: Meter, budget: int, reserve: int) -> int:
    """取證階段的累計呼叫上限；剩餘額度讀不到就不取證。"""
    remaining = meter.remaining()
    return min(budget, meter.calls + max(0, (remaining or 0) - reserve))


def _wants_evidence(fact: RunFact, old: Item | None, runs: list[RunFact]) -> int | None:
    """取證順位（小者先）：0 整筆重取｜1 只重查修復證明（有還沒比過的 main 綠）；None＝不用。"""
    if fact.status != "completed":
        return None
    if (old is None or not old.evidence.collected or old.run.attempt != fact.attempt
            or old.evidence.attempt not in (0, fact.attempt)):
        return 0
    if old.state in TERMINAL or old.evidence.fix:
        return None
    return 1 if evidence.proof_pending(fact, runs, old.evidence) else None


def _collect(facts: list[RunFact], runs: list[RunFact], prior: dict[int, Item], meter: Meter,
             now: datetime, checkpoint: Callable[[dict[int, Evidence]], None] | None = None,
             ) -> tuple[dict[int, Evidence], dict[int, str]]:
    """回 `(run id → 新證據, run id → 取證失敗原因)`。新的取證先於重查；取證內可重跑者先、其次
    新到舊；重查內最久沒查的先（新綠不斷進來時舊項不餓死）。"""
    todo = []
    for fact in facts:
        old = prior.get(fact.id)
        rank = _wants_evidence(fact, old, runs)
        if rank is not None:
            seen = old.evidence.seen_green if rank else ""
            todo.append((rank, seen, not decide.rerunnable(fact, Policy(), now),
                         -fact.created_at.timestamp(), fact.id, fact))
    got: dict[int, Evidence] = {}
    failed: dict[int, str] = {}
    for rank, *_key, fact in sorted(todo, key=lambda t: t[:5]):
        if meter.exhausted:
            break
        old = prior.get(fact.id)
        try:
            ev = (evidence.refresh(fact, runs, old.evidence, run=meter) if rank else
                  evidence.collect(fact, runs, old.evidence if old else None, run=meter))
        except ReadError as exc:
            if not meter.exhausted:
                failed[fact.id] = " ".join(str(exc).split())[:160]
            continue
        if meter.exhausted:  # 預算在途中用完：查不到的項目會被當成「沒有」，整份丟掉
            continue
        if old and old.run.attempt == fact.attempt:  # 被拒次數跟著 attempt 走
            ev = replace(ev, rerun_errors=old.evidence.rerun_errors,
                         last_error=old.evidence.last_error)
        got[fact.id] = ev
        if checkpoint and len(got) % CHECKPOINT_EVERY == 0:
            checkpoint(got)
    return got, failed

def _judge(fact: RunFact, ev: Evidence, old: Item | None, now: datetime, backlog: bool,
           why: str = "") -> Item:
    stale = fact.status == "completed" and ev.attempt not in (0, fact.attempt)
    if stale:  # 舊 attempt 的證據不得拿來開群或派修
        ev = Evidence(attempt=ev.attempt, recurred=ev.recurred)
    item = decide.decide(fact, ev, Policy(), old, now)
    if (old is None and backlog) or ev.legacy_guard:
        item = replace(item, backlog=True)
    if why and not ev.collected:
        item = replace(item, reason=f"取證失敗：{why}")
    if stale and item.state not in TERMINAL:
        item = replace(item, reason=f"證據待更新（{item.reason}）")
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
                before: list[Item]) -> list[Item]:
    """缺陷群編號、判定與 `rooted` 蓋得到與否寫回證據並重判。"""
    out = []
    for item, old in zip(items, before, strict=True):
        hit = opened.get(item.evidence.group) if item.evidence.group else None
        same = hit is None or (item.evidence.issue, item.evidence.verdict) == hit
        if same and item.evidence == old.evidence:
            out.append(item)
            continue
        ev = replace(item.evidence, issue=hit[0], verdict=hit[1]) if hit else item.evidence
        fresh = decide.decide(item.run, ev, Policy(), item, now)
        out.append(replace(fresh, backlog=item.backlog))
    return out


def _rebuilt(run: Runner) -> bool:
    """看板分支不存在、固定 Issue 卻在（或讀不到）＝重建，不是首次匯入。"""
    try:
        rc, out, _err = run(["gh", "issue", "list", "--label", board.LABEL, "--state", "all",
                             "--limit", "50", "--json", "number,title"])
        return rc != 0 or any(r.get("title") == board.TITLE for r in json.loads(out))
    except (ReadError, OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return True


def _listing(old: Board | None, meter: Meter, now: datetime,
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
                                          min([old.generated_at - timedelta(hours=2), *waiting]))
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


def _tip_jobs(old: Board | None, runs: list[RunFact], meter: Meter) -> tuple[str, str]:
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


def compute(old: Board | None, meter: Meter, now: datetime, budget: int,
            say: Callable[[str], None], *, dry_run: bool = True,
            deadline: float | None = None) -> tuple[Board, list[RunFact]]:
    """母體＋取證＋判定（除取證途中的看板存檔外不寫任何東西）。不可信 ⇒ 回上一份清單加
    `trust`。"""
    runs, trust, total, full_at = _listing(old, meter, now)
    #: 上一版是「從沒成功讀到清單」的空看板＝這趟仍是首次匯入（或重建）
    blank = old is not None and not old.items and not old.trust.ok
    rebuilt = (old is None and _rebuilt(meter)) or (blank and bool(old.rebuilt_at))
    rebuilt_at = now.isoformat(timespec="seconds") if rebuilt else (old.rebuilt_at if old else "")
    if old is None and rebuilt:
        say(f"看板分支不見了，重建於 {rebuilt_at}（期限自此重算）")
    if meter.hold:
        say(f"清單不可信：{meter.hold}；不更新看板（若真的刪了紀錄，刪 {board.BRANCH} 分支重建）")
    if not trust.ok:
        kept = old or Board(generated_at=now, trust=trust, items=[])
        return replace(kept, trust=trust, rebuilt_at=rebuilt_at), []
    prior = {i.run.id: i for i in old.items} if old else {}
    #: 首趟（沒有看板，或之前只寫過不可信的空看板）匯入的紅，除了「目前仍紅」者都是歷史積壓。
    first = not rebuilt_at and (old is None or blank)
    stale = now - timedelta(days=Policy().rerun_window_days)
    facts = population.nongreen(runs)
    facts += [r for r in runs if r.status != "completed" and r.id in prior]
    in_flight = [r.id for r in runs if r.status != "completed" and r.id not in prior
                 and (r.attempt > 1
                      or (r.event == "workflow_dispatch" and r.workflow in actuate.ROUTES))]
    def still_red(fact: RunFact) -> bool:
        """main 上的紅，且它之後沒有可當修復證明的成功（事件分類與修復證明同一套）。"""
        return (fact.branch == "main" and fact.event in evidence.PROOF_EVENTS
                and not evidence._greens(fact, runs, False))  # noqa: SLF001

    signals = old.signals if old else []
    resolved = _resolved(old, runs, now) if old else []

    def build(got: dict[int, Evidence], failed: dict[int, str], sig: list[dict]) -> Board:
        items = []
        for fact in facts:
            known = prior.get(fact.id)
            ev = got.get(fact.id) or (known.evidence if known else Evidence())
            # 目前仍紅的照新紅派修；重建時另外超過重跑窗的一律算歷史
            backlog = ((first and not still_red(fact))
                       or (rebuilt and (not still_red(fact) or fact.created_at < stale)))
            items.append(_judge(fact, ev, known, now, backlog, failed.get(fact.id, "")))
        return Board(generated_at=now, trust=trust, items=items, in_flight=in_flight,
                     resolved=resolved, signals=sig, rebuilt_at=rebuilt_at,
                     quiet_flaky=old.quiet_flaky if old else 0, total=total, full_at=full_at)

    def checkpoint(got: dict[int, Evidence]) -> None:
        """取證途中先存：守護被砍掉也不白做。清單時間沿用上一份（不讓下一趟以為已經做完）。"""
        partial = replace(build(got, {}, signals), generated_at=old.generated_at if old else now)
        saved_limit, saved_deadline = meter.limit, meter.deadline
        meter.limit = meter.deadline = None
        try:
            board.save(partial, meter)
        except ReadError as exc:
            say(f"取證途中存檔失敗：{exc}")
        finally:
            meter.limit, meter.deadline = saved_limit, saved_deadline

    pending = sum(1 for f in facts if _wants_evidence(f, prior.get(f.id), runs) == 0)
    reserve = quota.write_reserve(
        groups=pending, reruns=len({f.workflow for f in facts
                                    if decide.rerunnable(f, Policy(), now)}))
    limit = _evidence_limit(meter, budget, reserve)
    meter.deadline = deadline  # 牆鐘只管取證；母體與對帳一定讀完
    meter.limit = limit - min(SIGNAL_RESERVE, max(0, limit - meter.calls) // 5)
    got, failed = _collect(facts, runs, prior, meter, now, None if dry_run else checkpoint)
    spent, meter.limit, meter.exhausted = meter.exhausted, limit, False
    unread: list[str] = []
    signals = evidence.signals(runs, signals, run=meter, now=now, failed=unread)
    if unread:
        say(f"偶發信號 {len(unread)} 筆這趟讀不到（下趟再讀）：{unread[0][:200]}")
    meter.limit, meter.deadline, meter.exhausted = None, None, spent or meter.exhausted
    state = build(got, failed, signals)
    spent, meter.limit = meter.exhausted, limit  # job 層那一行同樣受預算管，不算取證用完
    state.tip_key, state.tip_jobs = _tip_jobs(old, runs, meter)
    meter.limit, meter.exhausted = None, spent
    say(f"取證 {len(got)} 筆、失敗 {len(failed)} 筆" + ("、預算用完" if meter.exhausted else ""))
    return state, runs


def _retire_unlanded(items: list[Item], meter: Meter, now: datetime,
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
        if ev.never_landed and len({i.run.sha for i in items
                                    if i.evidence.group == ev.group}) > 1:
            ev = replace(ev, never_landed=False, repeated=True)
        if ev != item.evidence:
            looked += 1
            fresh = decide.decide(item.run, ev, Policy(), item, now)
            items[index] = replace(fresh, backlog=item.backlog)


def _rerun(state: Board, runs: list[RunFact], meter: Meter, now: datetime, dry_run: bool,
           say: Callable[[str], None]) -> tuple[int, int]:
    """重跑／改派。被 GitHub 拒絕的記次數與原因、同一趟換下一筆。回 (已試幾支, 首次被拒幾支)。"""
    self_id = int(os.environ.get("GITHUB_RUN_ID") or 0)
    tried: set[int] = set()
    taken: set[str] = set()
    fresh_rejects = 0
    for _round in range(EXECUTE_ROUNDS):
        due = actuate.schedule(state.items, runs, now, self_id=self_id, skip=frozenset(tried),
                               taken=frozenset(taken))
        errors: dict[int, str] = {}
        done = actuate.execute(due, run=meter, dry_run=dry_run, errors=errors)
        action = {i.run.id: i.action for i in due}
        for rid, sent in done:
            word = "會做" if dry_run else ("已發" if sent else "失敗")
            say(f"{word} {action[rid]} run={rid}" + (f"：{errors[rid]}" if rid in errors else ""))
        tried |= {rid for rid, _sent in done}
        if not dry_run:
            state.sent += [rid for rid, sent in done if sent]
        taken |= {i.run.workflow for i in due if i.run.id not in errors}
        for index, item in enumerate(state.items):
            why = errors.get(item.run.id)
            if why:
                times = item.evidence.rerun_errors + 1
                fresh_rejects += times == 1
                state.items[index] = replace(
                    item, reason=f"重跑被拒 {times} 次：{why}",
                    evidence=replace(item.evidence, rerun_errors=times, last_error=why))
        if not errors:
            break
    return len(tried), fresh_rejects


def _act(state: Board, runs: list[RunFact], meter: Meter, now: datetime, dry_run: bool,
         say: Callable[[str], None]) -> tuple[bool, int]:
    """缺陷群、偶發、重跑（就地更新 `state.items`）。回 (全部成功, 已試重跑數)；首次被拒算失敗。"""
    ok = True
    problems: list[str] = []
    _retire_unlanded(state.items, meter, now, say)  # 先封存，缺陷群同一趟就能收掉
    try:
        before = list(state.items)
        opened = actuate.sync_groups(state.items, run=meter, dry_run=dry_run, problems=problems)
        state.items = _write_back(state.items, opened, now, before)
        quiet: list[int] = []
        actuate.sync_signals(state.signals, run=meter, dry_run=dry_run, now=now, quiet=quiet,
                             problems=problems)
        state.quiet_flaky = len(quiet)
    except ReadError as exc:
        say(f"缺陷群同步失敗：{exc}")
        ok = False
    tried, rejected = _rerun(state, runs, meter, now, dry_run, say)
    if dry_run:
        wanted = {i.evidence.group for i in state.items
                  if i.action == "open_group" and i.evidence.group}
        say(f"會開缺陷群 {min(len(wanted), actuate.MAX_NEW_ISSUES)}／待開 {len(wanted)}")
    state.notes = problems
    for line in problems:
        say(line)
    return ok and not rejected and not problems, tried

def _next_wait(state: Board, tried: int, now: datetime) -> int | None:
    """下一次該回來看的秒數；None＝沒有要等的。本趟發過動作或有在途 run ⇒ 至多 15 分。"""
    due = [i.due for i in state.items if i.state is State.RERUN and i.due and i.due > now]
    wait = min(min(due) - now, timedelta(hours=2)) if due else None
    if tried or state.in_flight or any(i.run.status != "completed" for i in state.items):
        wait = min(wait or decide.RECHECK, decide.RECHECK)
    return max(60, int(wait.total_seconds())) if wait else None

def _output(**values: object) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{k}={v}\n" for k, v in values.items())


def _need(old: Board | None) -> int:
    """這一趟最少要多少額度：固定開銷（清單頁）＋依待辦量的寫入預留。"""
    pages = population.HEAD_PAGES
    last = parse_ts(old.full_at) if old and old.full_at else None
    if old is None or last is None or datetime.now(UTC) - last >= FULL_EVERY:
        pages = max(pages, (old.total if old else 0) // population.PER_PAGE + 2)
    items = old.items if old else []
    groups = {i.evidence.group for i in items if i.action == "open_group"}
    reruns = {i.run.workflow for i in items if i.state is State.RERUN and i.action}
    return quota.BASE_OVERHEAD + pages + quota.write_reserve(groups=len(groups),
                                                             reruns=len(reruns))


def _defer(meter: Meter, now: datetime, dry_run: bool, say: Callable[[str], None],
           left: int | None, need: int) -> int:
    """額度不夠：整趟不做、rc 0、印明原因，接力睡到重置。"""
    wait = quota.wait_for_reset(meter, now, FAILED_RECHECK_SEC)
    say(f"CI_BOARD_SKIP=quota remaining={left} need={need} next={wait}s"
        "（API 額度不足，本趟不做事；看板維持上一版）")
    if not dry_run:
        _output(next_wait_sec=wait)
    return 0


def tick(*, run: Runner, now: datetime, dry_run: bool, budget: int = CALL_CAP,
         trigger_at: str = "", say: Callable[[str], None] = print,
         clock: Callable[[], float] = time.monotonic) -> int:
    """一趟。rc 0＝可信且都寫成（有非綠也是 0）｜3＝不可信、讀寫失敗或有重跑首次被拒。"""
    meter = Meter(run, clock)
    started = clock()
    tried = 0
    left = meter.remaining()
    meter.start = left
    if left is not None and left <= quota.SAVE_RESERVE + quota.BASE_OVERHEAD:
        return _defer(meter, now, dry_run, say, left, quota.SAVE_RESERVE + quota.BASE_OVERHEAD)
    for retry in (False, True):
        try:
            old = board.load(meter)
        except ReadError as exc:
            if meter.hit:
                return _defer(meter, now, dry_run, say, left, 0)
            say(f"CI_BOARD=unknown reason=看板讀不到：{' '.join(str(exc).split())}")
            if not dry_run:
                _output(next_wait_sec=FAILED_RECHECK_SEC)
            return 3
        finished = parse_ts(trigger_at) if trigger_at else None
        if old and old.trust.ok and finished and old.generated_at > finished:
            say(f"看板已涵蓋觸發事件（{trigger_at}），本趟不重算")
            say(board.summary_line(old, now))
            return 0
        need = _need(old)
        if left is not None and left < need:
            return _defer(meter, now, dry_run, say, left, need)
        state, runs = compute(old, meter, now, budget, say, dry_run=dry_run,
                              deadline=started + EVIDENCE_WALL_SEC)
        ok = state.trust.ok
        if ok:
            ok, sent = _act(state, runs, meter, now, dry_run, say)
            tried += sent
        if meter.hold:
            say(board.summary_line(state, now))
            return 3
        if dry_run:
            break
        if meter.hit and not state.trust.ok:
            return _defer(meter, now, dry_run, say, left, 0)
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
    wait = _next_wait(state, tried, now) if state.trust.ok else None
    if meter.hit:  # 額度擋下的部分下一趟補做：不算失敗，睡到重置
        say("API 額度擋下了部分呼叫：本趟做到哪算哪，重置後補做")
        ok = state.trust.ok and not state.notes
    if not (ok and state.trust.ok):
        wait = min(wait or FAILED_RECHECK_SEC, FAILED_RECHECK_SEC)
    if meter.hit or meter.exhausted:  # 沒別的待辦也要接力，否則剩下的取證沒人叫
        wait = max(wait or 0, quota.wait_for_reset(meter, now, FAILED_RECHECK_SEC))
    if wait and not dry_run:
        _output(next_wait_sec=wait)
    say(f"API 呼叫 {meter.calls} 次")
    rejected = sum(1 for i in state.items
                   if i.state not in TERMINAL and i.evidence.rerun_errors)
    say(board.summary_line(state, now) + (f" rerun_rejected={rejected}" if rejected else ""))
    return 0 if ok and state.trust.ok else 3


def yield_runners(*, run: Runner, dry_run: bool) -> tuple[int, str]:
    """推送前讓出 macOS 機器；讀不到就一支都不取消。"""
    try:
        ids = actuate.yield_low(population.list_runs(run), run=run, dry_run=dry_run)
    except ReadError as exc:
        return 3, f"CI_YIELD=unknown cancelled=0 reason={' '.join(str(exc).split())}"
    return 0, f"CI_YIELD=ok cancelled={len(ids)}"


__all__ = ["CALL_CAP", "Meter", "compute", "tick", "yield_runners"]
