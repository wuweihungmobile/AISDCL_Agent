"""非綠守衛的唯一判準：每一筆非綠都要有附證據的合理理由，否則擋（APD §21.12 十一；§9.13 (k)）。

WHY：掌舵者 2026-12-24「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」。
合入、推送（`autopilot push` 與 pre-push）、收工、雲端四關都呼叫這裡，不准各寫一份。界線：
- `judge` 是純函式。母體＝GitHub 即時清單（看板漏了也看得到）＋看板上「run 綠、job 紅」的項。
- 理由是封閉列舉 `model.Excuse`，由證據推得，不收文字：`bypassed`／`open`／「已知問題」都不算。
- 等重跑的外部因素：到點後 1 小時內重跑才算有人在管；排在同 workflow 別支後面的（`yield`）放寬到 24
  小時，再久沒輪到就擋。修復證明已齊的不必等那次重跑。
- 沒有理由的，寬限 2 小時（首次匯入的歷史項 72 小時）；負責者是誰、有沒有立單都不影響。起算點與接手
  舊看板的寬限住 `takeover`。
- 讀不到、看板過期、不可信、開關沒開 ⇒ rc 3「判不出」，**不是通過**。
- 修紅不鎖死：提交帶 `CI-Fix: #<缺陷群 Issue>`，該群確實擋著、紅掉的 job 在候選提交上全綠，而且原失
  敗測試逐支列名通過 ⇒ 放行。每一筆擋下都附照做就通的出路（`exits`）。
- `--board-verdict` 收下的判定寫在看板上，讀看板那一次就認得，不等守護歸檔（`verdicts.apply`）。
- 外部 PR 的紅不擋 main，但每次都列名；建立滿 30 天的只計數不擋（GitHub 已不准重跑）。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from . import board as board_mod
from . import (
    classify,
    decide,
    exits,
    ghio,
    population,
    proof,
    repairfix,
    stopgate,
    takeover,
    verdicts,
)
from .decide import MAX_RERUNS, NO_CODE, SELF_WORKFLOWS
from .evidence import REPO, SIGNAL_DAYS, jobs_of
from .ghio import Runner, gh_read, parse_ts
from .model import (
    E2E_PREFIX,
    E2E_WORKFLOW,
    HIDDEN,
    NEVER_STARTED,
    PREFLIGHT_PREFIX,
    TERMINAL,
    YIELD,
    Board,
    Evidence,
    Excuse,
    Item,
    Policy,
    ReadError,
    RunFact,
    State,
    causeless,
    outside,
)

PASS, BLOCKED, UNKNOWN = 0, 1, 3
GATES = ("merge", "push", "stop", "cloud")
#: 看板多久沒更新就不能拿來判。
STALE_HOURS = 6
#: 重跑到點後多久還沒動＝理由失效；非綠變動後看板多久還沒跟上＝證據過期。
RERUN_SLACK, BOARD_LAG = timedelta(hours=1), timedelta(minutes=30)
#: 排在同 workflow 別支後面（`yield`）的最多等這麼久：一直輪不到＝沒人管，出路是自己發一次重跑。
QUEUE_LIMIT = timedelta(hours=24)
#: 看板時間比現在還新這麼多＝本機時鐘不對（或看板壞掉），期限算不得數。
CLOCK_SLACK = timedelta(minutes=15)
#: 看板說在重跑、即時清單沒有的，至多逐支查幾筆。
MAX_LOOKUPS = 20
_WORD = {PASS: "pass", BLOCKED: "blocked", UNKNOWN: "unknown"}


@dataclass(frozen=True)
class Block:
    run: int
    workflow: str
    issue: int
    missing: str
    way: str = ""            # 照做就通的出路（末行不印）


@dataclass(frozen=True)
class Verdict:
    rc: int
    at: str = "cloud"
    nongreen: int = 0
    grace: int = 0
    old: int = 0
    excused: tuple[tuple[int, str], ...] = ()
    blocked: tuple[Block, ...] = ()
    fixing: tuple[int, ...] = ()
    reason: str = ""
    notes: tuple[str, ...] = field(default=())
    deleted: int = 0
    moved: int = 0

    def line(self) -> str:
        """各關共用的末行（key=value，以 key 取值）。"""
        gaps = ",".join(f"{b.run}:{'_'.join(b.missing.split())}" for b in self.blocked)
        out = (f"CI_RED_GATE={_WORD[self.rc]} at={self.at} nongreen={self.nongreen} "
               f"excused={len(self.excused)} blocked={len(self.blocked)} grace={self.grace} "
               f"missing={gaps or 'none'}")
        if self.deleted:
            out += f" deleted={self.deleted}"
        if self.moved:
            out += f" moved={self.moved}"
        if self.fixing:
            out += f" fixing={','.join(f'#{n}' for n in self.fixing)}"
        return out + (f" reason={'_'.join(self.reason.split())}" if self.reason else "")

    def lines(self) -> list[str]:
        """給人看的明細＋末行。"""
        body, told = [], set()
        for b in self.blocked:
            tag = f"{b.workflow}{f'，#{b.issue}' if b.issue else ''}"
            body.append(f"❌ run {b.run}（{tag}）：{b.missing}")
            if b.way and b.way not in told:  # 同一群的出路一樣，只說一次
                told.add(b.way)
                body.append(f"   出路：{b.way}")
        if self.rc == UNKNOWN:
            body.append(f"❌ 判不出（不算通過）：{self.reason}。{UNKNOWN_EXIT}")
        elif self.rc == BLOCKED:
            body.append(BLOCKED_EXIT)
        return [*body, *self.notes, self.line()]


BLOCKED_EXIT = ("出口：`python tools/ci_wait.py --board` 看逐筆；修紅的提交帶 `CI-Fix: #<Issue>`，"
                "`autopilot merge`／`push` 會先讓紅掉的 job 在這個提交上預跑，跑綠就放行"
                "（多群紅時修其中一群就能往下走）。")
UNKNOWN_EXIT = ("出口：確認 `gh auth status` 與網路；看板停擺就在本機跑 "
                "`python tools/ci_wait.py --board-tick` 重建")


# ---------------------------------------------------------------- 理由
def _retrying(item: Item, now: datetime) -> tuple[Excuse | None, str]:
    """等重跑的外部因素：綠才算結束，到點沒重跑就失效。"""
    run, ev = item.run, item.evidence
    if ev.category not in takeover.EXTERNAL:
        return None, "重跑中但不是外部因素，結果出來前不算理由"
    # 首跑的紅：期限是「守護看到之後就該重跑」，不是 GitHub 的 25 天
    due = item.first_seen + RERUN_SLACK if run.attempt == 1 and item.action else item.due
    queued = item.reason == YIELD
    if due is None or now > due + (QUEUE_LIMIT if queued else RERUN_SLACK):
        return None, "排隊超過一天還沒輪到重跑" if queued else "外部因素但逾時沒有重跑"
    if ev.category == "cloud-capacity":
        return ((Excuse.CAPACITY_RETRY, "") if ev.capacity_streak > 0
                else (None, "沒有領不到機器的證據"))
    if run.attempt - 1 > MAX_RERUNS:
        return None, f"外部錯誤已重跑 {run.attempt - 1} 次仍紅"
    if ev.category == NEVER_STARTED:  # 證據是取證時讀到的付款失敗註記，沒有 log
        return Excuse.EXTERNAL_RETRY, ""
    if not classify.EXTERNAL.search(ev.log_tail):
        return None, "沒有外部服務的錯誤原文"
    return Excuse.EXTERNAL_RETRY, ""


def _proven(ev: Evidence) -> bool:
    """修復證明齊全：哪個提交、哪支綠 run、紅掉的 job 都在裡面、憑什麼算修好。"""
    fix = ev.fix
    return bool(fix and fix.sha and fix.run_id and set(ev.failed_jobs) <= set(fix.jobs)
                and fix.tests not in ("", proof.UNPROVEN))


def _legacy(item: Item, policy: Policy) -> bool:
    run = item.run
    if policy.excuse_cutoff is None or run.created_at >= policy.excuse_cutoff:
        return False  # 不知道何時上線＝沒有舊帳可言
    old_guard = (run.workflow in SELF_WORKFLOWS and run.conclusion in ("cancelled", "skipped")
                 and item.evidence.legacy_guard)
    return old_guard or run.branch.startswith(E2E_PREFIX) or run.workflow == E2E_WORKFLOW


def excuse(item: Item, now: datetime, policy: Policy | None = None) -> tuple[Excuse | None, str]:
    """`(理由, 缺什麼)`；不在 `Excuse` 內的一律沒有理由。"""
    run, ev, policy = item.run, item.evidence, policy or Policy()
    if outside(run):  # 證據＝事件是 pull_request、來源 repo 不是本 repo
        return (Excuse.AWAITING_APPROVAL if run.conclusion == "action_required"
                else Excuse.FOREIGN_PR), ""
    if _legacy(item, policy):
        return Excuse.LEGACY, ""
    probe = run.branch.startswith(E2E_PREFIX) or run.workflow == E2E_WORKFLOW
    if item.state in (State.FIXED, State.RERUN) and _proven(ev):
        return Excuse.FIXED, ""  # 證明已齊而守護還要照例重跑一次的，不必等那臺機器
    if item.state is State.FIXED:
        return None, ("標已修好但沒有證明原失敗測試跑過" if ev.fix and ev.fix.run_id and set(
            ev.failed_jobs) <= set(ev.fix.jobs) else "標已修好但沒有完整的修復證明")
    if item.state is State.ARCHIVED:
        if ev.verdict == "rooted" and ev.covered:
            good = ev.verdict_fix and ev.verdict_at and ev.verdict_proof
            return (Excuse.ROOTED, "") if good else (None, "根治判定沒有測試證據")
        if ev.never_landed and (ev.issue or causeless(run)) and not probe:
            return (Excuse.PREFLIGHT_CAUGHT if run.branch.startswith(PREFLIGHT_PREFIX)
                    else Excuse.NEVER_LANDED), ""
        return None, "封存但沒有證據"
    if item.state is State.RERUN:
        return _retrying(item, now)
    if not ev.collected:
        return None, "還沒取證"
    if item.state is State.BLOCKED:
        return None, f"等人處置：{item.reason}"
    if ev.verdict in ("bypassed", "open"):
        return None, f"判定 {ev.verdict} 不是理由，尚未修好"
    if ev.fix_gap:
        return None, f"證明不了修好了：{ev.fix_gap}"
    return None, "尚未修好，沒有修復證明"


# ---------------------------------------------------------------- 判準
def _unknown(board: Board | None, now: datetime) -> str:
    if board is None:
        return "看板不存在（上線開關沒開，或守護沒跑過）"
    if not board.trust.ok:
        return f"看板自報不可信：{board.trust.reason}"
    limit = timedelta(hours=STALE_HOURS)
    if board.generated_at - now > CLOCK_SLACK:
        at = board.generated_at.isoformat(timespec="minutes")
        return f"看板時間 {at} 比現在還新（本機時鐘不對？）"
    if now - board.generated_at > limit:
        hours = (now - board.generated_at).total_seconds() / 3600
        return f"看板 {hours:.1f} 小時沒更新（守護可能停擺）"
    missed = parse_ts(board.missed_since) if board.missed_since else None
    if missed and now - missed > limit:
        return f"守護自 {board.missed_since} 起連續讀寫 GitHub 失敗：{board.missed_why}"
    if board.hidden_pending:
        return f"還有 {board.hidden_pending} 支綠 run 沒查過裡面有沒有紅 job"
    return ""


def judge(live: list[RunFact], board: Board | None, now: datetime, *,
          fixing: tuple[int, ...] = (), at: str = "cloud",
          policy: Policy | None = None) -> Verdict:
    """`live`＝GitHub 即時非綠（與還在重跑的）；`board`＝逐筆證據；`fixing`＝已驗過「紅掉的 job 在
    候選提交上全綠」的缺陷群 Issue。"""
    if why := _unknown(board, now):
        return Verdict(UNKNOWN, at, reason=why, nongreen=len(live))
    board, policy = verdicts.apply(board), policy or Policy()
    if policy.excuse_cutoff is None:
        policy = replace(policy, excuse_cutoff=parse_ts(board.started_at))
    items = {i.run.id: i for i in board.items}
    seen = {f.id: f for f in live}
    seen |= {i.run.id: i.run for i in board.items if i.run.conclusion == HIDDEN}
    floor = now - timedelta(days=policy.rerun_window_days)
    window = [f for f in seen.values() if f.created_at >= floor]
    grace, excused, blocked, notes = 0, [], [], []
    for fact in sorted(window, key=lambda f: f.id):
        item = items.get(fact.id)
        if item is None and not outside(fact):
            deadline, why = fact.updated_at + timedelta(hours=policy.triage_hours), "看板沒列到"
            issue, way = 0, exits.TICK
        else:
            if item is None or outside(fact):  # 看板還沒列到的外部 PR 也認得
                item = replace(item or takeover.seed(fact, "", False), run=fact)
            behind = item.run.attempt != fact.attempt
            if fact.status != "completed":  # GitHub 說正在跑＝有人在管，不看板上那個舊期限
                item = replace(item, action="", due=now)
            elif behind:  # 剛又跑完一次，看板還沒跟上（最多容忍 `BOARD_LAG`，見下）
                item = replace(item, action="", due=fact.updated_at)
            if item.evidence.repeated and item.evidence.category in NO_CODE:  # 舊程式記的
                item = decide.decide(item.run, item.evidence, policy, item, now)
            got, why = excuse(item, now, policy)
            if behind and now - fact.updated_at > BOARD_LAG:
                got, why = None, "看板的證據是舊的那一次執行"
            if got:
                excused.append((fact.id, got.value))
                if outside(fact):
                    notes.append(_outside_note(fact, now))
                elif got is Excuse.CAPACITY_RETRY and now - item.first_seen > QUEUE_LIMIT:
                    notes.append(_no_machine_note(fact, item, now))
                continue
            deadline = takeover.deadline(item, board, now)
            issue, way = item.evidence.issue, exits.TICK if behind else exits.way_out(item)
        if now <= deadline:
            grace += 1
        else:
            blocked.append(Block(fact.id, fact.workflow, issue, why, way))
    if not board.guarded_at and any(takeover.unproven_fix(i, now) for i in board.items):
        notes.append("看板還是舊程式寫的：它標「已修好」的項沒有證明，守衛推上 main 後由守護重新"
                     "取證")
    gone = [r for r in board.resolved if r.get("how") == "deleted" and r.get("created_at")
            and (parse_ts(r["created_at"]) or floor) > floor]
    if gone:  # 刪掉不是轉綠：不擋（刪除要掌舵者開政策），但每次都說
        notes.append(f"📣 近 30 天有 {len(gone)} 筆非綠的執行紀錄被刪掉，不是轉綠："
                     + "、".join(str(r["id"]) for r in gone[:10]))
    hopped: dict[int, list[str]] = {}
    since = now - timedelta(days=SIGNAL_DAYS)
    for row in board.signals:
        if row.get("moved") and (parse_ts(row.get("at")) or since) > since:
            test = str(row.get("key")).split("|", 2)[-1] or "（抽不到名字）"
            hopped.setdefault(row["run"], []).append(f"{row['moved']}／{test}")
    if hopped:  # 只出聲不擋：可能只是偶發，也可能是只在原機型壞的真缺陷
        notes.append(f"📣 近 {SIGNAL_DAYS} 天有 {len(hopped)} 筆第一次真的失敗、換機器才綠："
                     + "；".join(f"run {rid}：{'、'.join(rows)}"
                                 for rid, rows in list(hopped.items())[:10]))
    used = tuple(sorted({b.issue for b in blocked if b.issue and b.issue in fixing}))
    return Verdict(BLOCKED if blocked and not used else PASS, at, nongreen=len(window), grace=grace,
                   old=len(seen) - len(window), excused=tuple(excused),
                   blocked=tuple(blocked), fixing=used, notes=tuple(notes), deleted=len(gone),
                   moved=len(hopped))


def _no_machine_note(fact: RunFact, item: Item, now: datetime) -> str:
    """排不到機器沒有總時限（GitHub 缺貨時擋下推送也變不出機器），所以等超過一天就每次點名：可能是機
    型寫錯，不能安靜地等到滿 30 天。"""
    hours = (now - item.first_seen).total_seconds() / 3600
    return (f"📣 run {fact.id}（{fact.workflow}）排不到機器已 {hours:.0f} 小時、重跑過 "
            f"{max(0, fact.attempt - 1)} 次；不擋，但要查 `runs-on` 的機型是不是還在 {fact.url}")


def _outside_note(fact: RunFact, now: datetime) -> str:
    """外部 PR 不擋 main，但每次都出聲：核准要掌舵者按，放著沒人會知道。"""
    hours = (now - fact.created_at).total_seconds() / 3600
    todo = ("等掌舵者核准或關掉 PR" if fact.conclusion == "action_required"
            else f"結論 {fact.conclusion}，由對方修或關掉 PR")
    return (f"📣 run {fact.id}（{fact.workflow}）是外部 PR（{board_mod.safe_text(fact.head_repo)}:"
            f"{board_mod.safe_text(fact.branch)}），{hours:.0f} 小時，{todo}；不擋 main {fact.url}")


# ---------------------------------------------------------------- 取料
def live_reds(board: Board, run: Runner, now: datetime) -> list[RunFact]:
    """30 天內的即時非綠；看板說沒結束、即時清單卻沒有的逐支查，還在重跑的也算進來。"""
    floor = now - timedelta(days=Policy().rerun_window_days)
    live = {f.id: f for f in population.recent_nongreen(run, floor)}
    gone = [i.run for i in board.items if i.state not in TERMINAL and i.run.conclusion != HIDDEN
            and i.run.created_at >= floor and i.run.id not in live]
    for n, old in enumerate(sorted(gone, key=lambda f: -f.id)):
        fact = population.one_run(old.id, run) if n < MAX_LOOKUPS else old
        if fact is not None and not (fact.status == "completed" and fact.conclusion == "success"):
            live[old.id] = fact
    return list(live.values())


def _git(root: Path, *args: str) -> str:
    """git 輸出；失敗回空字串。"""
    try:
        got = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60, check=False,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    return got.stdout.strip() if got.returncode == 0 else ""


def claims(root: Path, base: str, tip: str) -> dict[int, dict[str, str]]:
    """`base..tip` 的提交訊息裡 `CI-Fix: #<Issue>` 的編號 → 宣告改了名的 job 或步驟；git 失敗回空
    （＝不放行）。"""
    return proof.declared(_git(root, "log", "--format=%B%n", f"{base}..{tip}"))


def _only_docs(root: Path, base: str, tip: str, issue: int, members: list[Item]) -> bool:
    """抽不到測試名的紅：宣告修它的提交至少要有一筆動到程式（或紅 log 點名的文件）。"""
    if any(m.evidence.failed_tests for m in members):
        return False  # 有測試名的看它在候選上通過沒有，不看動了什麼檔
    for row in _git(root, "log", "--format=%H%x00%B%x01", f"{base}..{tip}").split("\x01"):
        sha, _nul, message = row.strip().partition("\x00")
        if issue in proof.declared(message):
            files = _git(root, "show", "--name-only", "--format=", sha).split("\n")
            if any(proof.relevant(filter(None, files), m.evidence.log_tail) for m in members):
                return False
    return True


def _open_members(board: Board, issue: int, blocked: tuple[Block, ...]) -> list[Item]:
    ids = {b.run for b in blocked if b.issue == issue}
    return [i for i in board.items if i.run.id in ids]


def _moved_to(item: Item, moves: dict[str, str]) -> str:
    """紅掉的 job 全部搬到別支 workflow 時回那支檔名；否則是它自己的檔。"""
    files = {moves.get(j, "").partition(".yml:")[0] for j in item.evidence.failed_jobs
             if ".yml:" in moves.get(j, "")}
    return f"{files.pop()}.yml" if len(files) == 1 else exits.workflow_file(item)


def _latest_jobs(runs: list[list[dict]]) -> list[dict]:
    """同一提交跑過幾支 run（舊到新）：同名 job 看最新一次有結論的，先綠後紅不算綠；略過、還在跑的不
    蓋掉先前的結論。GitHub 會把長名截成一樣，所以同一支 run 裡同名的全部留著，有一支紅就是紅。"""
    last: dict[str, list[dict]] = {}
    for jobs in runs:
        done: dict[str, list[dict]] = {}
        for j in jobs:
            name = str(j.get("name"))
            if j.get("conclusion") in ("success", "failure", "timed_out"):
                done.setdefault(name, []).append(j)
            else:
                last.setdefault(name, [j])
        last |= done
    return [j for same in last.values() for j in same]


def tip_problem(members: list[Item], tip: str, run: Runner,
                moves: dict[str, str] | None = None) -> str:
    """這一群的紅在 `tip` 上是不是全修好了（`proof.run_proof`）；空字串＝是。"""
    moves = moves or {}
    files: dict[str, list[Item]] = {}
    for m in members:
        files.setdefault(_moved_to(m, moves), []).append(m)
    for file, group in sorted(files.items()):
        body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs"
                        f"?head_sha={tip}&per_page=30"], run)
        rows = body.get("workflow_runs") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ReadError(f"{file} 在候選提交上的 run 清單形狀不對")
        facts = sorted((f for f in map(population._fact, rows) if f.sha == tip),  # noqa: SLF001
                       key=lambda f: f.id)
        jobs = _latest_jobs([jobs_of(f.id, f.attempt, run) for f in facts])
        for m in group:
            ev = m.evidence
            if not jobs or (not ev.failed_jobs and facts[-1].conclusion != "success"):
                names = "、".join(ev.failed_jobs) or "整支 workflow"
                return f"{file} 在 {tip[:12]} 上還沒有綠的：{names}"
            want = proof.Want(m.run.sha, frozenset(ev.failed_jobs), ev.failed_tests,
                              ev.failed_steps, partial(jobs_of, m.run.id, m.run.attempt, run),
                              flow=m.run.path.split("@")[0])
            got = proof.run_proof(want, jobs, tip, run=run, moves=moves)
            if got.word not in ("", proof.PROVEN):
                return f"{file} 在 {tip[:12]} 上{got.why}"
    return ""


def fix_workflows(board: Board, said: dict[int, dict[str, str]], now: datetime) -> list[str]:
    """修紅的提交預跑時必須跑到的 workflow 檔名（合入管線用）。寬限內的也算：全套跑完它就擋人了。
    `@dispatch`＝紅來自排程或手動，那支 job 未必會被推送觸發，要另外派。"""
    floor = now - timedelta(days=Policy().rerun_window_days)
    files: dict[str, bool] = {}
    for i in board.items:
        if i.evidence.issue in said and i.state not in TERMINAL and i.run.created_at >= floor:
            file = _moved_to(i, said[i.evidence.issue])
            files[file] = files.get(file, False) or bool(exits.dispatch(i))
    return [f"{file}{'@dispatch' if by_hand else ''}" for file, by_hand in sorted(files.items())]


def _waiting(got: Verdict, now: datetime) -> Verdict:
    """擋下的群若在本機有放太久的修正檔，把它寫進原因：該做的是合入，不是再修一次。"""
    late = {} if got.at == "cloud" or not got.blocked else repairfix.overdue(
        stopgate.trace_dir(), now)
    return replace(got, blocked=tuple(
        replace(b, missing=f"{b.missing}；{late[b.issue]}") if b.issue in late else b
        for b in got.blocked))


def evaluate(at: str, *, run: Runner, now: datetime, root: Path | None = None, base: str = "",
             tip: str = "", need_green: bool = True, loaded: Board | None = None) -> Verdict:
    """讀看板（`loaded`＝呼叫端剛讀過的那份）與即時清單再判。`need_green=False`＝合入開頭：只看修紅宣告有沒有對到擋著的群
    （job 綠不綠等預跑完再驗一次）。"""
    try:
        board = loaded or board_mod.load(run)
        if why := _unknown(board, now):
            return Verdict(UNKNOWN, at, reason=why)
        if not board.started_at:  # 舊程式寫的看板沒有這一欄：舊帳的界線自己查
            board = replace(board, started_at=board_mod.born(run) or "")
        live = live_reds(board, run, now)
        got = judge(live, board, now, at=at)
        said = claims(root, base, tip) if root and base and tip else {}
        # 給合入管線讀：預跑至少要跑到這幾支，ff 前才驗得到 job 綠
        must = fix_workflows(board, said, now) if said and not need_green else []
        proven, notes = [], [f"CI_FIX_WORKFLOWS={','.join(must)}"] if must else []
        if got.rc != BLOCKED or not said:
            return replace(_waiting(got, now), notes=(*got.notes, *notes))
        for issue, moves in sorted(said.items()):
            members = _open_members(board, issue, got.blocked)
            if not members:
                why = "它不在擋著的清單裡"
            elif _only_docs(root, base, tip, issue, members):
                why = "紅 log 沒有測試名，而宣告的提交只改了文件"
            else:
                why = tip_problem(members, tip, run, moves) if need_green else ""
            if why:
                notes.append(f"CI-Fix #{issue} 不成立：{why}")
            else:
                proven.append(issue)
        got = judge(live, board, now, fixing=tuple(proven), at=at)
        return replace(_waiting(got, now), notes=(*got.notes, *notes))
    except ReadError as exc:
        return Verdict(UNKNOWN, at, reason=f"讀不到 GitHub：{' '.join(str(exc).split())[:200]}")


def enforce(at: str, *, root: Path, tip: str = "", base: str = "", need_green: bool = True,
            run: Runner | None = None, now: datetime | None = None,
            say: Callable[[str], object] = print) -> int:
    """各關的一行呼叫：印明細與末行，回 rc（0 才可以往下走）。`tip` 給了就認它的 `CI-Fix`；
    `base` 預設 `origin/main`。任何沒想到的例外也算判不出，不放行。"""
    try:
        sha = _git(root, "rev-parse", "--verify", "-q", f"{tip}^{{commit}}") if tip else ""
        if tip and not sha:
            got = Verdict(UNKNOWN, at, reason=f"候選提交解析不到：{tip}")
        else:
            got = evaluate(at, run=run or ghio.default_runner, root=root, tip=sha,
                           now=now or datetime.now().astimezone(), need_green=need_green,
                           base=base or _git(root, "rev-parse", "--verify", "-q", "origin/main"))
    except Exception as exc:  # noqa: BLE001 — 守衛自己壞掉＝判不出，不得變成放行
        got = Verdict(UNKNOWN, at, reason=f"判準出錯：{type(exc).__name__} {exc}"[:200])
    for text in got.lines():
        say(text)
    return got.rc
