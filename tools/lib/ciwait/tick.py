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
from datetime import datetime, timedelta

from . import actuate, board, decide, evidence, hidden, listing, population, quota, settle
from .ghio import Runner, parse_ts, transient
from .model import (
    TERMINAL,
    Board,
    Evidence,
    Item,
    Policy,
    ReadError,
    RunFact,
    State,
)
from .quota import Meter

#: 雲端每趟 API 呼叫上限（`GITHUB_TOKEN` 每小時 1000 次）。
CALL_CAP = 600
#: 取證預算裡留給偶發信號的上限（否則歷史積壓會一直把它擠掉）。
SIGNAL_RESERVE = 100
#: 取證階段的牆鐘上限（守護 job 30 分逾時，留時間做重跑與寫看板）。
EVIDENCE_WALL_SEC, CHECKPOINT_EVERY = 20 * 60, 50
#: 重跑被拒後同一趟改挑下一筆的回合數。
EXECUTE_ROUNDS = 3
#: 連續這麼久都因暫時讀不到 GitHub 而沒更新完，就不再當暫時：守護自己變紅。
MISS_LIMIT = timedelta(hours=2)
#: 這一趟失敗時多久後仍要回看（接力鏈不得因一次失敗中斷）。
FAILED_RECHECK_SEC = 1800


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
             held_below: datetime | None = None,
             ) -> tuple[dict[int, Evidence], dict[int, str]]:
    """回 `(run id → 新證據, run id → 取證失敗原因)`。新的取證先於重查；取證內可重跑者先、其次
    新到舊；重查內最久沒查的先（新綠不斷進來時舊項不餓死）。比 `held_below` 舊的不重查（清單只有
    近頁，拿半份比會把水位推過頭；留給下一次全量）。"""
    todo = []
    for fact in facts:
        old = prior.get(fact.id)
        rank = _wants_evidence(fact, old, runs)
        if rank == 1 and held_below and fact.created_at < held_below:
            continue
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


def _resolved(old: Board, runs: list[RunFact], now: datetime, still: set[int]) -> list[dict]:
    """離開母體者：轉綠記 `green`；清單上已不存在記 `deleted`。`still`＝run 綠但仍有 job 紅的。"""
    live = {r.id: r for r in runs}
    out = list(old.resolved)
    known = {(r["id"], r["how"]) for r in out}
    for item in old.items:
        fact = live.get(item.run.id)
        if fact is None:
            how, attempt = "deleted", item.run.attempt
        elif (fact.status == "completed" and fact.conclusion == "success"
              and fact.id not in still):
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


def compute(old: Board | None, meter: Meter, now: datetime, budget: int,
            say: Callable[[str], None], *, dry_run: bool = True,
            deadline: float | None = None) -> tuple[Board, list[RunFact]]:
    """母體＋取證＋判定（除取證途中的看板存檔外不寫任何東西）。不可信 ⇒ 回上一份清單加
    `trust`。"""
    prior = {i.run.id: i for i in old.items} if old else {}

    age = listing.age_of(old.proof_at, now) if old else None
    recent = age is not None and age < listing.OLDER_EVERY

    def older(seen: list[RunFact], floor: datetime) -> bool:
        """比最近幾頁更舊的 run 要比修復證明：它的綠可能在清單外 ⇒ 改全量。這一小時內比過一輪
        （`recent`）就不為它讀；整筆重取者照舊全量。"""
        ranks = [_wants_evidence(f, prior.get(f.id), seen)
                 for f in population.nongreen(seen) if f.created_at < floor]
        return any(r == 0 or (r == 1 and not recent) for r in ranks)

    runs, trust, total, full_at = listing.read(old, meter, now, older)
    #: 比過一輪後的一小時內，舊紅整批不重查（連為別的原因讀了全量的趟次也一樣，水位不動）
    held_below = listing.head_floor(runs) if recent else None
    proof_at = old.proof_at if old else ""
    if not recent and full_at != (old.full_at if old else ""):
        proof_at = full_at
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
        why = ""
        if not meter.hold and transient(trust.reason):
            why = f"清單讀不到：{trust.reason}"[:200]
            if old and old.trust.ok:  # 上一份照舊可信；時間不動，滿 `gate.STALE_HOURS` 守衛就判不出
                trust = old.trust
        return replace(kept, trust=trust, rebuilt_at=rebuilt_at, missed_why=why), []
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
                     quiet_flaky=old.quiet_flaky if old else 0, total=total, full_at=full_at,
                     proof_at=proof_at, hidden_seen=looked, hidden_pending=unlooked)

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
    limit = _evidence_limit(meter, budget + meter.aside, reserve)
    meter.limit = limit  # job 層那一行先讀：呼叫很少，排在取證後面就永遠輪不到
    tip = listing.tip_jobs(old, runs, meter)
    masked, looked, unlooked = hidden.scan(runs, prior, old.hidden_seen if old else [], meter, now)
    facts += masked
    resolved = _resolved(old, runs, now, {f.id for f in masked}) if old else []
    meter.exhausted = False
    meter.deadline = deadline  # 牆鐘只管取證；母體與對帳一定讀完
    meter.limit = limit - min(SIGNAL_RESERVE, max(0, limit - meter.calls) // 5)
    got, failed = _collect(facts, runs, prior, meter, now, None if dry_run else checkpoint,
                           held_below)
    spent, meter.limit, meter.exhausted = meter.exhausted, limit, False
    unread: list[str] = []
    red_inside = {f.id for f in masked}
    signals = evidence.signals([r for r in runs if r.id not in red_inside], signals, run=meter,
                               now=now, failed=unread)
    if unread:
        say(f"偶發信號 {len(unread)} 筆這趟讀不到（下趟再讀）：{unread[0][:200]}")
    meter.limit, meter.deadline, meter.exhausted = None, None, spent or meter.exhausted
    state = build(got, failed, signals)
    state.tip_key, state.tip_jobs = tip
    say(f"取證 {len(got)} 筆、失敗 {len(failed)} 筆" + ("、預算用完" if meter.exhausted else ""))
    return state, runs


def _rerun(state: Board, runs: list[RunFact], meter: Meter, now: datetime, dry_run: bool,
           say: Callable[[str], None], misses: list[str]) -> tuple[int, int]:
    """重跑／改派。被 GitHub 拒絕的記次數與原因、同一趟換下一筆。回 (已試幾支, 首次被拒幾支)。"""
    self_id = int(os.environ.get("GITHUB_RUN_ID") or 0)
    tried: set[int] = set()
    taken: set[str] = set()
    fresh_rejects = 0
    for _round in range(EXECUTE_ROUNDS):
        due = actuate.schedule(state.items, runs, now, self_id=self_id,
                               skip=frozenset(tried | meter.unseen), taken=frozenset(taken))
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
                if transient(why):
                    misses.append(f"run {item.run.id} 重跑沒發出去：{why}")
                else:
                    fresh_rejects += times == 1
                state.items[index] = replace(
                    item, reason=f"重跑被拒 {times} 次：{why}",
                    evidence=replace(item.evidence, rerun_errors=times, last_error=why))
        if not errors:
            break
    return len(tried), fresh_rejects


def _act(state: Board, runs: list[RunFact], meter: Meter, now: datetime, dry_run: bool,
         say: Callable[[str], None], misses: list[str]) -> tuple[bool, int]:
    """缺陷群、偶發、重跑（就地更新 `state.items`）。回 (全部成功, 已試重跑數)；首次被拒算失敗。
    暫時讀寫不到 GitHub 的記進 `misses`，不算失敗（下一趟補做；連續太久由 `tick` 判紅）。"""
    ok = True
    problems: list[str] = []
    settle.retire_unlanded(state.items, meter, now, say)  # 先封存，缺陷群同一趟就能收掉
    settle.settled_on_main(state.items, runs, meter, now)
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
        if transient(exc):
            misses.append(f"缺陷群同步失敗：{exc}")
        else:
            ok = False
    tried, rejected = _rerun(state, runs, meter, now, dry_run, say, misses)
    if dry_run:
        wanted = {i.evidence.group for i in state.items
                  if i.action == "open_group" and i.evidence.group}
        say(f"會開缺陷群 {min(len(wanted), actuate.MAX_NEW_ISSUES)}／待開 {len(wanted)}")
    state.notes = problems
    for line in problems:
        say(line)
    misses += [p for p in problems if transient(p)]
    return ok and not rejected and all(transient(p) for p in problems), tried

def _mark_missed(state: Board, old: Board | None, misses: list[str], now: datetime) -> bool:
    """把「這趟沒更新完」記在看板上（沒有就清空）；回是否已連續超過 `MISS_LIMIT`。"""
    state.missed_why = misses[0][:200] if misses else ""
    state.missed_since = ((old.missed_since if old else "") or now.isoformat(timespec="seconds")
                          ) if misses else ""
    since = parse_ts(state.missed_since) if misses else None
    return since is not None and now - since > MISS_LIMIT


def _save_quietly(state: Board, meter: Meter, say: Callable[[str], None]) -> None:
    try:
        board.save(state, meter)
    except ReadError as exc:
        say(f"看板補記失敗：{exc}")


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
            say(f"CI_BOARD=unknown reason=看板讀不到：{' '.join(str(exc).split())}"
                "（本趟沒更新）")
            if not dry_run:
                _output(next_wait_sec=FAILED_RECHECK_SEC)
            return 0 if transient(exc) else 3
        finished = parse_ts(trigger_at) if trigger_at else None
        if old and old.trust.ok and finished and old.generated_at > finished:
            say(f"看板已涵蓋觸發事件（{trigger_at}），本趟不重算")
            say(board.summary_line(old, now))
            return 0
        need = listing.minimum_quota(old, now)
        if left is not None and left < need:
            return _defer(meter, now, dry_run, say, left, need)
        state, runs = compute(old, meter, now, budget, say, dry_run=dry_run,
                              deadline=started + EVIDENCE_WALL_SEC)
        misses: list[str] = [state.missed_why] if state.missed_why else []
        ok = state.trust.ok or bool(misses)
        if state.trust.ok and not misses:
            ok, sent = _act(state, runs, meter, now, dry_run, say, misses)
            tried += sent
        overdue = _mark_missed(state, old, misses, now)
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
            if transient(exc):  # 沒寫進去＝看板時間不動，守衛會看到它過期
                break
            saved, retry = False, True
        if saved:
            heard: list[str] = []
            if not board.sync_issue(state, run=meter, now=now, warn=heard.append):
                if heard and all(map(transient, heard)):
                    overdue = _mark_missed(state, old, [*misses, *heard], now)
                    _save_quietly(state, meter, say)
                else:
                    ok = False
            for line in heard:
                say(line)
            break
        if retry:
            ok = False
            say("看板沒寫進去（別的寫入者先寫了）")
            break
    wait = _next_wait(state, tried, now) if state.trust.ok else None
    if meter.hit:  # 額度擋下的部分下一趟補做：不算失敗，睡到重置
        say("API 額度擋下了部分呼叫：本趟做到哪算哪，重置後補做")
        ok = state.trust.ok and all(map(transient, state.notes))
    if state.missed_why:
        say(f"本趟沒更新完（暫時讀寫不到 GitHub，自 {state.missed_since} 起）：{state.missed_why}")
    if overdue:
        say(f"已連續超過 {MISS_LIMIT.total_seconds() / 3600:.0f} 小時，不再當暫時")
        ok = False
    if not (ok and state.trust.ok) or state.missed_why:
        wait = min(wait or FAILED_RECHECK_SEC, FAILED_RECHECK_SEC)
    if meter.hit or meter.exhausted:  # 沒別的待辦也要接力，否則剩下的取證沒人叫
        wait = max(wait or 0, quota.wait_for_reset(meter, now, FAILED_RECHECK_SEC))
    if wait and not dry_run:
        _output(next_wait_sec=wait)
    say(f"API 呼叫 {meter.calls} 次")
    rejected = sum(1 for i in state.items
                   if i.state not in TERMINAL and i.evidence.rerun_errors)
    say(board.summary_line(state, now) + (f" rerun_rejected={rejected}" if rejected else ""))
    return 0 if ok and (state.trust.ok or state.missed_why) else 3


def yield_runners(*, run: Runner, dry_run: bool) -> tuple[int, str]:
    """推送前讓出 macOS 機器；讀不到就一支都不取消。"""
    try:
        ids = actuate.yield_low(population.list_runs(run), run=run, dry_run=dry_run)
    except ReadError as exc:
        return 3, f"CI_YIELD=unknown cancelled=0 reason={' '.join(str(exc).split())}"
    return 0, f"CI_YIELD=ok cancelled={len(ids)}"


__all__ = ["CALL_CAP", "Meter", "compute", "tick", "yield_runners"]
