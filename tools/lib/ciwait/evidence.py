"""看板取證：每筆非綠的成因、失敗測試、成因群與修復證明（TCS-Autopilot §9.13；APD §21.12）。

WHY：判定（`decide`）是純函式，它需要的事實全在這裡向 GitHub 讀。兩條界線：
- 讀不到、清單不完整 ⇒ `ReadError`，不回空證據當沒事。唯二例外：log 過期（HTTP 410／404，
  記 `log_expired`，群鍵退回 job＋step）；修復證明查不到＝「未證明」（保守側，`FIXED` 是終態）。
- 「後代綠」只算**後代提交**（不含同一提交）上同 workflow 的 success，且紅掉的 job 全在內為
  success；容量紅另外放寬事件類別。容量判準仍只住 `capacity.judge_run`。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta

from lib.failure_patterns import extract_failed_tests

from . import capacity, classify, failures
from .ghio import Runner, jobs_path, log_lines, parse_ts
from .model import Evidence, FixProof, Policy, ReadError, RunFact

REPO = "repos/{owner}/{repo}"
PER_PAGE, MAX_JOB_PAGES = 100, 10
_JOB_OK = frozenset({"success", "skipped", "neutral"})
_HARD = frozenset({"failure", "timed_out"})
#: 每筆 run 至多讀幾支 job 的 log、比幾個候選提交、讀幾支候選綠的 job（API 配額上限；
#: 超出者一律視為「未讀」＝少抽測試名或未證明，不會變成已修）。
MAX_LOG_JOBS, MAX_COMPARES, MAX_GREEN_CHECKS = 6, 30, 8
SIGNAL_DAYS, SIGNALS_PER_RUN = 14, 3
#: 「舊提交重跑仍紅」不代表缺陷的測試（模組名；住這一處）。WHY：它們拿現在時刻或目前總量比
#: 提交當時的落款——覆蓋表／文件基線新鮮度、skip 天花板——舊提交放久了必紅，後代提交已重填。
TIME_GATE_TESTS = ("test_doc_loc_baseline_freshness", "test_realverify_coverage_freshness",
                   "test_skip_ceiling_ratchet")


def api(path: str, run: Runner) -> object:
    """唯讀 REST 查詢；任何失敗 raise `ReadError`。"""
    try:
        rc, out, err = run(["gh", "api", path])
        if rc != 0:
            raise ReadError(f"gh api {path} rc={rc}：{(err or out).strip()[:200]}")
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ReadError(f"gh api {path} 讀取失敗：{type(exc).__name__}") from exc


def jobs_of(rid: int, attempt: int, run: Runner) -> list[dict]:
    """某 attempt 的全部 job；分頁不完整 ⇒ `ReadError`。"""
    rows: list[dict] = []
    seen: set[object] = set()
    for page in range(1, MAX_JOB_PAGES + 1):
        body = api(f"{jobs_path(rid, attempt)}?per_page={PER_PAGE}&page={page}", run)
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
        rc, out, err = run(["gh", "api", f"{REPO}/actions/jobs/{job.get('id')}/logs"])
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"job {job.get('id')} log 讀取失敗：{type(exc).__name__}") from exc
    if rc == 0:
        return log_lines(out)
    if "HTTP 410" in err or "HTTP 404" in err:
        return None
    raise ReadError(f"job {job.get('id')} log rc={rc}：{err.strip()[:160]}")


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
                "\n".join(lines)), tail=_tail(lines), extract="ok",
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


def _category(fact: RunFact, runs: list[RunFact], jobs: list[dict],
              read: list[failures.JobFailure], hard: bool, run: Runner) -> str:
    found = None
    if _capacity_shape(jobs):
        found = capacity.judge_run(_as_dict(fact, fact.attempt, fact.conclusion), run, jobs=jobs)
    if found and any(e.rule == "annotation" for e in found):
        return "cloud-capacity"
    if fact.conclusion == "cancelled" and not hard and _superseded(fact, runs):
        return "superseded"
    if found:
        return "cloud-capacity"
    if read:
        if classify.is_external(read):
            return "external"
        return classify.overall(
            classify.classify_job(j.evidence, j.failed_tests) for j in read) or "unknown"
    return "cancelled" if fact.conclusion == "cancelled" and not hard else "unknown"


def _streak(fact: RunFact, run: Runner) -> int:
    """最新 attempt 已是容量紅；往回數連續容量紅的 attempt 數（數到改道門檻即止）。"""
    n = 1
    for attempt in range(fact.attempt - 1, 0, -1):
        if n >= Policy().reroute_after:
            break
        jobs = jobs_of(fact.id, attempt, run)
        if capacity.judge_run(_as_dict(fact, attempt, None), run, jobs=jobs) is None:
            break
        n += 1
    return n


def _is_tip(fact: RunFact, run: Runner) -> bool:
    """讀不到（含分支已刪）＝不是頂端＝不改道。"""
    try:
        body = api(f"{REPO}/branches/{fact.branch}", run)
        return body["commit"]["sha"] == fact.sha
    except (ReadError, KeyError, TypeError):
        return False


def _fix(fact: RunFact, needed: set[str], any_event: bool, runs: list[RunFact],
         run: Runner) -> FixProof | None:
    if not needed:
        return None
    greens = sorted(
        (r for r in runs if r.workflow == fact.workflow and r.status == "completed"
         and r.conclusion == "success" and r.created_at > fact.created_at
         and (any_event or (r.event == "push") == (fact.event == "push"))),
        key=lambda r: (r.created_at, r.id))
    descendant: dict[str, bool] = {}
    checked = 0
    for green in greens:
        if green.sha not in descendant:
            if len(descendant) >= MAX_COMPARES:
                break
            try:
                body = api(f"{REPO}/compare/{fact.sha}...{green.sha}", run)
                descendant[green.sha] = isinstance(body, dict) and body.get("status") == "ahead"
            except ReadError:
                descendant[green.sha] = False
        if not descendant[green.sha]:
            continue
        if checked >= MAX_GREEN_CHECKS:
            break
        checked += 1
        try:
            jobs = jobs_of(green.id, green.attempt, run)
        except ReadError:
            continue
        if needed <= {str(j.get("name")) for j in jobs if j.get("conclusion") == "success"}:
            return FixProof(sha=green.sha, run_id=green.id, jobs=tuple(sorted(needed)))
    return None


def group_key(workflow: str, ev: Evidence) -> str:
    """`workflow|job|測試名（排序）`；抽不到名字改用 step 名；log 可讀卻沒名字另立抽取失敗群。"""
    what = ev.failed_tests or ev.failed_steps
    key = f"{workflow}|{','.join(sorted(ev.failed_jobs))}|{','.join(sorted(what))}"
    return f"抽取失敗|{key}" if ev.extract_failed else key


def collect(fact: RunFact, runs: list[RunFact], prior: Evidence | None, *,
            run: Runner) -> Evidence:
    """一筆非綠的證據。`prior`＝上一版同一筆：log 過期時保住名字與群鍵，Issue／判定隨群鍵帶走。"""
    if fact.status != "completed":
        return prior or Evidence()
    jobs = jobs_of(fact.id, fact.attempt, run)
    bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
    if fact.conclusion == "skipped":
        bad = jobs
    hard = [j for j in bad if j.get("conclusion") in _HARD]
    named = hard or bad
    steps = [s for j in named for s in j.get("steps") or [] if isinstance(s, dict)]
    red_steps = [s for s in steps if s.get("conclusion") in _HARD] or [
        s for s in steps if s.get("conclusion") == "cancelled"]
    # 零步驟的舊 job 也要試讀：GitHub 會清掉舊 run 的步驟清單（log 回 410）
    read, expired = _read_logs(hard, run)
    category = _category(fact, runs, jobs, read, bool(hard), run)
    tests = tuple(sorted({t for j in read for t in j.failed_tests}))
    ev = Evidence(
        collected=True, category=category,
        failed_jobs=tuple(sorted({str(j.get("name")) for j in named})),
        failed_steps=tuple(sorted({str(s.get("name")) for s in red_steps})),
        failed_tests=tests,
        log_tail="\n".join(read[0].tail) if read else "",
        log_expired=bool(expired),
        # 容量紅的彙總 log 本來就沒有測試名，不算抽取失敗
        extract_failed=bool(read) and not tests and category != "cloud-capacity",
        fix=_fix(fact, {str(j.get("name")) for j in bad}, category == "cloud-capacity", runs, run),
        capacity_streak=_streak(fact, run) if category == "cloud-capacity" else 0,
        branch_tip=_is_tip(fact, run) if category == "cloud-capacity" else False)
    if (fact.attempt > 1 and ev.fix and tests
            and all(any(gate in name for gate in TIME_GATE_TESTS) for name in tests)):
        ev = replace(ev, category="time-gate")
    ev = replace(ev, group=group_key(fact.workflow, ev))
    if prior is None or not prior.collected:
        return ev
    if ev.log_expired and not read:
        ev = replace(ev, category=prior.category, failed_tests=prior.failed_tests,
                     log_tail=prior.log_tail, extract_failed=prior.extract_failed,
                     group=prior.group or ev.group)
    if ev.group == prior.group:
        ev = replace(ev, issue=prior.issue, verdict=prior.verdict)
    return ev


def _first_red(fact: RunFact, run: Runner) -> list[str] | None:
    """重跑轉綠的 run：往回最近一個非綠 attempt 的成因鍵。`[""]`＝容量或只有取消（非偶發）；
    None＝往回沒有非綠 attempt。"""
    for attempt in range(fact.attempt - 1, 0, -1):
        jobs = jobs_of(fact.id, attempt, run)
        bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
        if not bad:
            continue
        if capacity.judge_run(_as_dict(fact, attempt, None), run, jobs=jobs) is not None:
            return [""]
        hard = [j for j in bad if j.get("conclusion") in _HARD]
        keys: list[str] = []
        for job in hard[:MAX_LOG_JOBS]:
            lines = _log(job, run)
            names = extract_failed_tests("\n".join(lines or [])) or sorted(
                str(s.get("name")) for s in job.get("steps") or []
                if s.get("conclusion") in _HARD) or [""]
            keys += [f"{fact.workflow}|{job.get('name')}|{n}" for n in names]
        return keys[:SIGNALS_PER_RUN] or [""]
    return None


def signals(runs: list[RunFact], prior: list[dict], *, run: Runner,
            now: datetime) -> list[dict]:
    """14 天內的「重跑轉綠」紀錄 `{key, run, at}`；同一 run 只判一次，逾窗者淘汰。
    `key=""`＝曾非綠但不是偶發（仍計入非綠率）。"""
    cutoff = now - timedelta(days=SIGNAL_DAYS)
    kept = [s for s in prior if (parse_ts(s.get("at")) or cutoff) > cutoff]
    seen = {s.get("run") for s in kept}
    for fact in runs:
        if (fact.conclusion != "success" or fact.status != "completed" or fact.attempt < 2
                or fact.updated_at <= cutoff or fact.id in seen):
            continue
        kept += [{"key": key, "run": fact.id, "at": fact.updated_at.isoformat()}
                 for key in _first_red(fact, run) or []]
    return kept
