"""看板取證：每筆非綠的成因、失敗測試、成因群與修復證明（TCS-Autopilot §9.13；APD §21.12）。

WHY：判定（`decide`）是純函式，它需要的事實全在這裡向 GitHub 讀。兩條界線：
- 讀不到、清單不完整 ⇒ `ReadError`，不回空證據當沒事。唯二例外：log 過期（HTTP 410／404，
  記 `log_expired`，群鍵退回 job＋step）；修復證明查不到＝「未證明」（保守側，`FIXED` 是終態）。
- 修復證明只認 **main 上**、事件為 push／schedule／workflow_dispatch 的 success：提交在 main 祖先
  鏈上、是紅提交的後代（不含同一提交），且 `proof.run_proof` 說紅掉的東西真的綠了；容量紅另外放寬
  事件類別。容量判準仍只住 `capacity.judge_run`。
- job／step 超過時間上限在結論上只是 `cancelled`／`failure`，要讀 annotation 才認得出（`timeout`）。
"""

from __future__ import annotations

import base64
from dataclasses import replace
from datetime import datetime, timedelta
from urllib.parse import quote

from lib.failure_patterns import extract_failed_tests

from . import capacity, classify, failures, lastrun, neverstarted, proof, testnames
from .decide import SELF_WORKFLOWS, TRANSIENT
from .ghio import GhError, Runner, gh_read, jobs_path, log_lines, parse_ts
from .model import Evidence, FixProof, Policy, ReadError, RunFact, causeless, outside

REPO = "repos/{owner}/{repo}"
PER_PAGE, MAX_JOB_PAGES = 100, 10
_JOB_OK = frozenset({"success", "skipped", "neutral"})
_HARD = frozenset({"failure", "timed_out"})
#: 每筆 run 至多讀幾支 job 的 log、比幾個候選提交、讀幾支候選綠的 job（API 配額上限；
#: 超出者一律視為「未讀」＝少抽測試名或未證明，不會變成已修）。
MAX_LOG_JOBS, MAX_COMPARES, MAX_GREEN_CHECKS = 6, 30, 8
SIGNAL_DAYS, SIGNALS_PER_RUN = 14, 3
#: 守護 workflow 與它「已是看板版」的可驗事實（提交的檔案內容含這個字樣）。
GUARD_FILE, GUARD_MARK = ".github/workflows/ci-red-guard.yml", "--board-tick"
#: 看板版守護的 job 顯示名（舊版叫別的名字，原名永遠綠不了）。
GUARD_WORKFLOW, GUARD_JOB = "ci-red-guard", "guard non-green runs"
#: 可當修復證明的 main run 事件（`pull_request` 的 workflow 內容由對方決定，不算）。
PROOF_EVENTS = ("push", "schedule", "workflow_dispatch")
#: 紅的事件屬「程式碼變更」類（證明須是 main push）；其餘（排程、手動）證明須非 push。
_CODE_EVENTS = ("push", "pull_request", "pull_request_target")
#: job／step 超過上限的 annotation 字樣（GitHub 實文：`…exceeded the maximum execution time of
#: 20m0s`、`The action 'x' has timed out after 5 minutes.`）。
TIMEOUT_PATTERNS = ("exceeded the maximum execution time", "has timed out after")
#: 有人（或本機制）按取消的 annotation 字樣（實文 `The run was canceled by @<帳號>.`）：時間再像也
#: 不是沒機器。
CANCELLED_BY = "canceled by @"
#: 「舊提交重跑仍紅」不代表缺陷的測試（模組名；住這一處）。WHY：它們拿現在時刻或目前總量比
#: 提交當時的落款——覆蓋表／文件基線新鮮度、skip 天花板——舊提交放久了必紅，後代提交已重填。
TIME_GATE_TESTS = ("test_doc_loc_baseline_freshness", "test_realverify_coverage_freshness",
                   "test_skip_ceiling_ratchet")


def jobs_of(rid: int, attempt: int, run: Runner) -> list[dict]:
    """某 attempt 的全部 job；分頁不完整 ⇒ `ReadError`。"""
    rows: list[dict] = []
    seen: set[object] = set()
    for page in range(1, MAX_JOB_PAGES + 1):
        query = f"per_page={PER_PAGE}&page={page}"
        body = gh_read(["gh", "api", f"{jobs_path(rid, attempt)}?{query}"], run)
        got = body.get("jobs") if isinstance(body, dict) else None
        total = body.get("total_count") if isinstance(body, dict) else None
        if not isinstance(got, list) or not isinstance(total, int):
            raise ReadError(f"run {rid} 的 job 清單形狀不對")
        fresh = [j for j in got if isinstance(j, dict) and j.get("id") not in seen]
        seen |= {j.get("id") for j in fresh}
        rows += fresh
        if len(rows) >= total:
            return rows
        if not fresh:
            break
    raise ReadError(f"run {rid} 的 job 清單不完整：讀到 {len(rows)} 筆")


def _log(job: dict, run: Runner) -> list[str] | None:
    """單一 job（該 attempt 本身）的全 log；已過期回 None，其他失敗 `ReadError`。"""
    try:
        out = gh_read(["gh", "api", f"{REPO}/actions/jobs/{job.get('id')}/logs"], run, raw=True)
    except GhError as exc:
        if "HTTP 410" in exc.err or "HTTP 404" in exc.err:
            return None
        raise
    return log_lines(out)


def _tail(lines: list[str]) -> list[str]:
    """停在最後一個 `##[error]`：全 log 的最後幾十行是收尾步驟，不是失敗現場。"""
    end = next((i + 1 for i in range(len(lines) - 1, -1, -1) if "##[error]" in lines[i]),
               len(lines))
    return [ln[:failures.TAIL_LINE_CHARS] for ln in lines[max(0, end - failures.TAIL_LINES):end]]


def _read_logs(jobs: list[dict], run: Runner) -> tuple[list[failures.JobFailure], int]:
    """(讀到 log 的 job, 過期支數)。零步驟且讀不到 log 的 job 本來就沒有 log，不算過期。"""
    read: list[failures.JobFailure] = []
    expired = 0
    for job in jobs[:MAX_LOG_JOBS]:
        lines = _log(job, run)
        if lines is None:
            expired += 1
            continue
        read.append(failures.JobFailure(
            job_id=int(job.get("id") or 0), name=str(job.get("name")),
            conclusion=str(job.get("conclusion")), failed_tests=extract_failed_tests(
                "\n".join(lines), job_log=True), tail=_tail(lines), extract="ok",
            external=classify.external_log(lines),
            evidence="\n".join(lines[-failures.EVIDENCE_LINES:])))
    return read, expired


def _as_dict(fact: RunFact, attempt: int, conclusion: str | None) -> dict:
    """`capacity.judge_run` 吃的 `gh run list` 形狀。"""
    return {"databaseId": fact.id, "attempt": attempt, "conclusion": conclusion,
            "headBranch": fact.branch}


def _capacity_shape(jobs: list[dict]) -> bool:
    return any(j.get("conclusion") == "cancelled" and j.get("steps") == []
               and not j.get("runner_name") for j in jobs)


def _superseded(fact: RunFact, runs: list[RunFact]) -> bool:
    """存活期間同 workflow、同分支建立了別的提交的 run＝併發組取消。"""
    return any(r.workflow == fact.workflow and r.branch == fact.branch and r.sha != fact.sha
               and fact.created_at < r.created_at <= fact.updated_at for r in runs)


def _timed_out(bad: list[dict], run: Runner) -> bool:
    """有任一非綠 job 的 annotation 說超過時間上限；讀不到 annotation ⇒ `ReadError`。"""
    ran = [j for j in bad if j.get("conclusion") != "skipped" and j.get("steps") != []]
    return any(p in message for job in ran[:MAX_LOG_JOBS]
               for message in capacity.annotations(job, run) for p in TIMEOUT_PATTERNS)


def _category(fact: RunFact, runs: list[RunFact], jobs: list[dict],
              read: list[failures.JobFailure], hard: bool, timeout: bool, run: Runner) -> str:
    found = None
    if _capacity_shape(jobs):
        found = capacity.judge_run(_as_dict(fact, fact.attempt, fact.conclusion), run, jobs=jobs,
                                   strict=True)
    if found and any(e.rule == "annotation" for e in found):
        return "cloud-capacity"
    if timeout:
        return "timeout"
    if fact.conclusion == "cancelled" and not hard and _superseded(fact, runs):
        return "superseded"
    if found:
        by_hand = any(CANCELLED_BY in m.lower() for j in jobs if j.get("conclusion") == "cancelled"
                      for m in capacity.annotations(j, run))
        return "cancelled" if by_hand else "cloud-capacity"
    if read:
        if classify.is_external(read):
            return "external"
        return classify.overall(
            classify.classify_job(j.evidence, j.failed_tests) for j in read) or "unknown"
    return "cancelled" if fact.conclusion == "cancelled" and not hard else "unknown"


def capacity_streak(fact: RunFact, run: Runner) -> int:
    """最新 attempt 已是容量紅；往回數連續容量紅的 attempt 數（數到改道門檻即止）。"""
    n = 1
    for attempt in range(fact.attempt - 1, 0, -1):
        if n >= Policy().reroute_after:
            break
        jobs = jobs_of(fact.id, attempt, run)
        if capacity.judge_run(_as_dict(fact, attempt, None), run, jobs=jobs,
                              strict=True) is None:
            break
        n += 1
    return n


def _is_tip(fact: RunFact, run: Runner) -> bool:
    """讀不到（含分支已刪）＝不是頂端＝不改道。"""
    try:
        body = gh_read(["gh", "api", f"{REPO}/branches/{quote(fact.branch, safe='')}"], run)
        return body["commit"]["sha"] == fact.sha
    except (ReadError, KeyError, TypeError):
        return False


def _greens(fact: RunFact, runs: list[RunFact], any_event: bool) -> list[RunFact]:
    """可能當修復證明的 main 綠（依完成時刻先後）。"""
    code = fact.event in _CODE_EVENTS
    return sorted(
        (r for r in runs if r.workflow == fact.workflow and r.status == "completed"
         and r.conclusion == "success" and r.branch == "main" and r.event in PROOF_EVENTS
         and r.created_at > fact.created_at and (any_event or (r.event == "push") == code)),
        key=lambda r: (r.updated_at, r.id))


def _unchecked(greens: list[RunFact], seen: str) -> list[RunFact]:
    mark = parse_ts(seen) if seen else None
    return [g for g in greens if mark is None or g.updated_at > mark]


def _candidates(fact: RunFact, runs: list[RunFact], category: str) -> list[RunFact]:
    """這個成因認哪些 main 綠。從沒開始跑的任何事件都認，但要晚於它最後一次紅。"""
    if category == neverstarted.NEVER_STARTED:
        return neverstarted.later(fact, _greens(fact, runs, True))
    return _greens(fact, runs, category == "cloud-capacity")


def proof_pending(fact: RunFact, runs: list[RunFact], ev: Evidence) -> bool:
    """有還沒比過的 main 綠（上一趟沒查到、或之後才完成的）。"""
    if outside(fact):
        return False
    return bool(_unchecked(_candidates(fact, runs, ev.category), ev.seen_green))


def _compare(base: str, head: str, run: Runner) -> str | None:
    """`base...head` 的狀態；提交已不存在回空字串，其他讀不到回 None（下趟再查）。"""
    try:
        body = gh_read(["gh", "api", f"{REPO}/compare/{base}...{head}"], run)
    except ReadError as exc:
        return "" if "HTTP 404" in str(exc) else None
    return str(body.get("status") or "") if isinstance(body, dict) else None


def _moved(moves: dict[str, str], green: RunFact, runs: list[RunFact]) -> RunFact | None:
    """宣告把 job 搬到別支 workflow 檔：那支檔在 `green` 那個提交或之後的第一支 main 綠。"""
    file = next(new.partition(".yml:")[0] for new in moves.values() if ".yml:" in new) + ".yml"
    return min((r for r in runs if r.path.split("@")[0].endswith("/" + file)
                and r.branch == "main" and r.event in PROOF_EVENTS and r.status == "completed"
                and r.conclusion == "success"
                and (r.sha == green.sha or r.created_at > green.created_at)),
               key=lambda r: r.created_at, default=None)


def _proof_of(fact: RunFact, green: RunFact, needed: set[str], ev: Evidence, runs: list[RunFact],
              now: datetime | None, run: Runner) -> tuple[str, proof.Proof, RunFact]:
    """一支 main 綠證不證明得了修好：`(憑什麼算修好, 判決, 哪一支綠)`，前者空＝不算。滿 30 天的舊紅
    守衛不採計、log 也多半過期，job 綠而看不出測試的照收，但寫明 `unproven`。"""
    if fact.conclusion == "skipped" and not needed:
        return "", proof.Proof(proof.UNPROVEN, "略過的 run 沒有 job 名，無法對照", "jobs"), green
    soft = ev.category in TRANSIENT or fact.conclusion == "skipped"  # 沒有程式可修
    want = proof.Want(fact.sha, frozenset(needed), ev.failed_tests, () if soft else ev.failed_steps,
                      lambda: jobs_of(fact.id, fact.attempt, run),
                      flow=fact.path.split("@")[0])
    jobs = jobs_of(green.id, green.attempt, run)
    got = proof.run_proof(want, jobs, green.sha, run=run)
    if got.kind in ("no-job", "steps") and ev.issue and (
            moves := proof.moves_between(fact.sha, green.sha, ev.issue, run)):
        if any(".yml:" in new for new in moves.values()):
            if (there := _moved(moves, green, runs)) is None:
                return "", proof.Proof(proof.UNPROVEN, "宣告搬去的那支 workflow 在 main 還沒有綠",
                                       "moving"), green
            green, jobs = there, jobs_of(there.id, there.attempt, run)
        got = proof.run_proof(want, jobs, green.sha, run=run, moves=moves)
    word = got.word
    if not word:  # 該綠的都綠了，但沒有測試名可對
        if soft:
            return "no-code", got, green
        got = proof.related(fact.sha, green.sha, issue=ev.issue, log=ev.log_tail, run=run,
                            workflow=fact.path.split("@")[0])
        word = got.why
    if got.word == proof.PROVEN:
        return word, got, green
    old = now is not None and now - fact.created_at >= timedelta(days=Policy().rerun_window_days)
    return (proof.UNPROVEN if old and got.word == proof.UNPROVEN
            and got.kind not in ("jobs", "no-job") else ""), got, green


def _fix(fact: RunFact, needed: set[str], ev: Evidence, runs: list[RunFact], run: Runner,
         now: datetime | None) -> Evidence:
    """補上修復證明、查到哪、還缺什麼。比過且不算數的綠記進水位，下一趟只看更新的；任何一支讀不到，
    水位停在它之前。有測試名的先看最新那支綠：跑測工具若還不會逐支列名，更舊的也不會，整批略過。"""
    todo = _unchecked(_candidates(fact, runs, ev.category), ev.seen_green)
    if ev.category == neverstarted.NEVER_STARTED:
        return neverstarted.proven(ev, todo, needed)
    descendant: dict[str, str | None] = {}
    dead: set[int] = set()                      # 比過而不算數的
    gaps: dict[int, proof.Proof] = {}
    checked = 0
    for green in ([todo[-1], *todo[:-1]] if ev.failed_tests and todo else todo):
        if green.sha not in descendant:
            if len(descendant) >= MAX_COMPARES:
                break
            status = _compare(fact.sha, green.sha, run)
            # 後代之外還要在 main 上（main 被強推掉的提交不算）
            if status == "ahead":
                main = _compare(green.sha, "main", run)
                status = None if main is None else (
                    "ahead" if main in ("ahead", "identical") else "off-main")
            descendant[green.sha] = status
        if descendant[green.sha] is None:
            continue
        if descendant[green.sha] == "ahead":
            if checked >= MAX_GREEN_CHECKS:
                break
            checked += 1
            try:
                word, got, seen_in = _proof_of(fact, green, needed, ev, runs, now, run)
            except ReadError:
                continue
            if word:
                return replace(ev, fix_gap="", gap_kind="", gap_run=0, gap_names=(), fix=FixProof(
                    sha=seen_in.sha, run_id=seen_in.id, jobs=tuple(sorted(needed)), tests=word))
            gaps[green.id] = got
            if got.kind == "moving":  # 不記進水位：等搬去的那支綠了再比一次
                continue
            if got.mute and green is todo[-1]:
                dead |= {g.id for g in todo}
                break
        dead.add(green.id)
    seen = ev.seen_green
    for green in todo:
        if green.id not in dead:
            break
        seen = green.updated_at.isoformat()
    ev = replace(ev, fix=None, seen_green=seen)
    if not gaps:
        return ev
    last = max(gaps)
    word = "是綠的" if gaps[last].kind in ("jobs", "no-job", "moving") else "同 job 綠"
    return replace(ev, fix_gap=f"run {last} {word}，但{gaps[last].why}", gap_run=last,
                   gap_kind=gaps[last].kind, gap_names=gaps[last].names)


def _bad_jobs(fact: RunFact, jobs: list[dict]) -> list[dict]:
    if fact.conclusion == "skipped":
        return jobs
    return [j for j in jobs if j.get("conclusion") not in _JOB_OK]


def _time_gate(fact: RunFact, ev: Evidence) -> Evidence:
    if (fact.attempt > 1 and ev.fix and ev.failed_tests
            and all(any(gate in name for gate in TIME_GATE_TESTS) for name in ev.failed_tests)):
        return replace(ev, category="time-gate")
    return ev


def _old_guard(sha: str, run: Runner) -> bool:
    """該提交上的守護 workflow 還不是看板版（重跑它＝舊機制復活）。檔案不存在也算舊。"""
    try:
        body = gh_read(["gh", "api", f"{REPO}/contents/{GUARD_FILE}?ref={sha}"], run)
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return True
        raise
    try:
        return GUARD_MARK not in base64.b64decode(body["content"]).decode("utf-8", "replace")
    except (KeyError, TypeError, ValueError) as exc:
        raise ReadError(f"{sha[:12]} 的守護 workflow 讀不懂：{exc}") from exc


def refresh(fact: RunFact, runs: list[RunFact], ev: Evidence, *, run: Runner,
            now: datetime | None = None) -> Evidence:
    """只重查修復證明（成因、log、群不變）。"""
    fact = lastrun.judged(fact, ev)
    needed = {str(j.get("name")) for j in _bad_jobs(fact, jobs_of(fact.id, fact.attempt, run))}
    return _time_gate(fact, _fix(fact, needed, ev, runs, run, now))


def probe(fact: RunFact, runs: list[RunFact], ev: Evidence, *, run: Runner) -> Evidence:
    """舊證據只補問一次「是不是從沒開始跑」；不是就原樣保留，讀不到 raise `ReadError`。"""
    bad = _bad_jobs(fact, jobs_of(fact.id, fact.attempt, run))
    if not neverstarted.never_started(bad, run):
        return replace(ev, probed=neverstarted.PROBE)
    ev = replace(ev, probed=neverstarted.PROBE, category=neverstarted.NEVER_STARTED, log_tail="",
                 log_expired=False, extract_failed=False, seen_green="", fix=None)
    return _fix(fact, {str(j.get("name")) for j in bad}, ev, runs, run, None)


def landing(fact: RunFact, ev: Evidence, branches: set[str], pr_heads: set[str], *,
            run: Runner) -> Evidence:
    """紅提交從未進 main 且來源已收掉（分支不存在；PR 事件＝沒有開啟中的 PR）⇒ `never_landed`。
    成因尚未歸群者不判（紅不能沒留紀錄就消失）；讀不到一律維持原狀。"""
    if ev.on_main or ev.never_landed or not (ev.issue or causeless(fact)):
        return ev
    if fact.branch == "main" and fact.event in PROOF_EVENTS:
        return ev
    live = pr_heads if fact.event.startswith("pull_request") else branches
    if fact.branch in live:
        return ev
    status = _compare(fact.sha, "main", run)
    if status in ("ahead", "identical"):
        return replace(ev, on_main=True)
    return replace(ev, never_landed=True) if status in ("behind", "diverged") else ev

def group_key(workflow: str, ev: Evidence) -> str:
    """`workflow|job|測試名（排序）`；抽不到名字改用 step 名；log 可讀卻沒名字另立抽取失敗群。"""
    what = ev.failed_tests or ev.failed_steps
    key = f"{workflow}|{','.join(sorted(ev.failed_jobs))}|{','.join(sorted(what))}"
    return f"抽取失敗|{key}" if ev.extract_failed else key


def collect(fact: RunFact, runs: list[RunFact], prior: Evidence | None, *,
            run: Runner, now: datetime | None = None) -> Evidence:
    """一筆非綠的證據。`prior`＝上一版同一筆：log 過期時保住名字與群鍵，Issue／判定隨群鍵帶走。"""
    if fact.status != "completed":
        return prior or Evidence()
    if outside(fact):  # 外部 PR：不讀外人控制的 log、不歸群，只要知道它來自哪裡
        return Evidence(collected=True, attempt=fact.attempt, probed=neverstarted.PROBE,
                        never_landed=bool(prior and prior.never_landed))
    jobs = jobs_of(fact.id, fact.attempt, run)
    bad = _bad_jobs(fact, jobs)
    hard = [j for j in bad if j.get("conclusion") in _HARD]
    timeout = _timed_out(bad, run)
    if (fact.attempt > 1 and not timeout and not lastrun.went_red(fact, jobs, run)
            and (real := lastrun.red_attempt(fact, run))):
        ev = collect(replace(fact, attempt=real, conclusion="failure"), runs, prior, run=run,
                     now=now)
        return replace(ev, attempt=fact.attempt, judged=real)
    named = hard or bad
    steps = [s for j in named for s in j.get("steps") or [] if isinstance(s, dict)]
    red_steps = [s for s in steps if s.get("conclusion") in _HARD] or [
        s for s in steps if s.get("conclusion") == "cancelled"]
    # 零步驟的舊 job 也要試讀：GitHub 會清掉舊 run 的步驟清單（log 回 410）
    stalled = neverstarted.never_started(bad, run)  # 沒跑過就沒有 log 可讀
    read, expired = ([], 0) if stalled else _read_logs(hard or (named if timeout else []), run)
    category = neverstarted.NEVER_STARTED if stalled else _category(
        fact, runs, jobs, read, bool(hard), timeout, run)
    tests = tuple(testnames.real_names(
        sorted({t for j in read for t in j.failed_tests}), fact.sha, run))
    ev = Evidence(
        collected=True, category=category, attempt=fact.attempt, probed=neverstarted.PROBE,
        legacy_guard=fact.workflow in SELF_WORKFLOWS and _old_guard(fact.sha, run),
        failed_jobs=tuple(sorted({str(j.get("name")) for j in named})),
        failed_steps=tuple(sorted({str(s.get("name")) for s in red_steps})),
        failed_tests=tests,
        log_tail="\n".join(read[0].tail) if read else "",
        log_expired=bool(expired),
        # 容量紅的彙總 log 本來就沒有測試名，不算抽取失敗
        extract_failed=bool(read) and not tests and category not in ("cloud-capacity", "timeout"),
        capacity_streak=capacity_streak(fact, run) if category == "cloud-capacity" else 0,
        branch_tip=_is_tip(fact, run) if category == "cloud-capacity" else False)
    ev = _carry(replace(ev, group=group_key(fact.workflow, ev)), prior, bool(read))
    # log 過期時測試名由上一版補：不補就會退成「抽不到名字」那條較寬的判準
    names = ev.failed_tests or (prior.failed_tests if prior and expired else ())
    done = _fix(fact, {str(j.get("name")) for j in bad}, replace(ev, failed_tests=names), runs,
                run, now)
    return _time_gate(fact, replace(done, failed_tests=ev.failed_tests))


def _carry(ev: Evidence, prior: Evidence | None, read: bool) -> Evidence:
    """上一版同一筆帶過來的：log 過期時的名字與群鍵；同一群的 Issue 與判定。"""
    if prior is None:
        return ev
    ev = replace(ev, reopened=prior.reopened)  # 接手寬限跟著這一筆，不因重跑而少
    if not prior.collected:
        return ev
    if ev.log_expired and not read:
        ev = replace(ev, category=prior.category, failed_tests=prior.failed_tests,
                     log_tail=prior.log_tail, extract_failed=prior.extract_failed,
                     group=prior.group or ev.group)
    if ev.group == prior.group:
        ev = replace(ev, issue=prior.issue, verdict=prior.verdict, recurred=prior.recurred)
    return ev


def family_key(key: str) -> str:
    """信號鍵 `workflow|job|測試名` 的 job 去片號：兩個提交之間測試會換片。"""
    parts = key.split("|", 2)
    if len(parts) == 3:
        parts[1] = proof.shard_family(parts[1])
    return "|".join(parts)


def _other_machine(red: dict, green: dict | None) -> bool:
    """紅的那次與轉綠那次是不是不同機器（兩邊都要有 `labels`、而且轉綠那支真的跑綠）。"""
    before, after = set(red.get("labels") or ()), set((green or {}).get("labels") or ())
    return bool(before and after and before != after and green.get("conclusion") == "success")


def _first_red(fact: RunFact, run: Runner) -> list[tuple[str, str]] | None:
    """重跑轉綠的 run：往回最近一個有真失敗的 attempt 的 `(成因鍵, 換機器才綠的 job 名或 "")`。
    沒領到機器、只有取消的 attempt 說不出成因，繼續往回；往回全是這種才回鍵 `""`（非偶發）；
    None＝往回沒有非綠 attempt。"""
    nongreen = False
    for attempt in range(fact.attempt - 1, 0, -1):
        jobs = jobs_of(fact.id, attempt, run)
        bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
        if not bad:
            continue
        nongreen = True
        if capacity.judge_run(_as_dict(fact, attempt, None), run, jobs=jobs,
                              strict=True) is not None:
            continue
        hard = [j for j in bad if j.get("conclusion") in _HARD]
        if not hard:
            continue
        green = {str(j.get("name")): j for j in jobs_of(fact.id, fact.attempt, run)}
        keys: dict[str, str] = {}
        for job in hard[:MAX_LOG_JOBS]:
            lines = _log(job, run)
            names = extract_failed_tests("\n".join(lines or []), job_log=True) or sorted(
                str(s.get("name")) for s in job.get("steps") or []
                if s.get("conclusion") in _HARD) or [""]
            name = str(job.get("name"))
            # 外部 PR 的 job／測試名是外人寫的，不進守衛的點名
            hop = name if not outside(fact) and _other_machine(job, green.get(name)) else ""
            for test in names:
                key = family_key(f"{fact.workflow}|{name}|{test}")
                keys[key] = keys.get(key) or hop
        # 超過上限時先留換機器的
        return sorted(keys.items(), key=lambda kv: not kv[1])[:SIGNALS_PER_RUN]
    return [("", "")] if nongreen else None


def signals(runs: list[RunFact], prior: list[dict], *, run: Runner, now: datetime,
            failed: list[str] | None = None) -> list[dict]:
    """14 天內的「重跑轉綠」紀錄 `{key, run, at[, moved]}`；同一 run 只判一次，逾窗者淘汰。
    `key=""`＝曾非綠但不是偶發（仍計入非綠率）。單筆讀不到只略過那一筆（下趟再讀），原因記進
    `failed`。"""
    cutoff = now - timedelta(days=SIGNAL_DAYS)
    kept, have = [], set()
    for row in prior:  # 舊版寫的鍵含片號：讀進來就去掉，同一 run 同一鍵只留一列
        if (parse_ts(row.get("at")) or cutoff) <= cutoff:
            continue
        row = {**row, "key": family_key(str(row.get("key") or ""))}
        if (row["key"], row.get("run")) not in have:
            have.add((row["key"], row.get("run")))
            kept.append(row)
    seen = {s.get("run") for s in kept}
    for fact in runs:
        if (fact.conclusion != "success" or fact.status != "completed" or fact.attempt < 2
                or fact.updated_at <= cutoff or fact.id in seen):
            continue
        try:
            keys = _first_red(fact, run) or []
        except ReadError as exc:
            if failed is not None:
                failed.append(f"run {fact.id}：{exc}")
            continue
        kept += [{"key": key, "run": fact.id, "at": fact.updated_at.isoformat(),
                  **({"moved": hop} if hop else {})} for key, hop in keys]
    return kept
