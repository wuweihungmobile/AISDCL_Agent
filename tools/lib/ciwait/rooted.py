"""`rooted` 判定要驗的事：修復提交、同 job 綠、原失敗測試真的跑過（APD §21.12 十一；§9.13 (k)）。

`--proof` 的寫法：`<修復提交> [run=<綠 run>] [test=<替代測試>] [step=<步驟名>]`。
- `run=`：同 job 的綠 log 看不到測試名時，改指一支看得到的 main 綠 run（任何 workflow）。
- `test=`：原測試已改名或拆掉時指替代測試；它的檔案必須在修復提交裡被改到。
- `step=`：紅的 log 抽不到測試名時，指明當時失敗的是哪個步驟（放在最後，名稱可含空白）；程式驗它
  是看板記下的失敗步驟、而且在綠 job 裡成功。
紀錄寫在 Issue 內文**第二行**；外來文字一律刪 `<>`，偽造不出來。
"""

from __future__ import annotations

import re
from datetime import datetime

from . import population, proof
from .evidence import GUARD_JOB, GUARD_WORKFLOW, MAX_GREEN_CHECKS, PROOF_EVENTS, REPO, jobs_of
from .ghio import Runner, gh_read, parse_ts
from .model import Item, ReadError, RunFact

_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
_ROOTED = re.compile(r"\A[^\n]*\n<!-- ci-rooted:([0-9a-f]{40}) (\S+)(?: (\S+))? -->")
_RUN, _TEST = re.compile(r"\brun=(\d+)"), re.compile(r"\btest=(\S+)")
_STEP = re.compile(r"\bstep=(.+)$", re.DOTALL)
WAY_OUT = ("；出路：`run=<看得到這支測試名的 main 綠 run>`、`test=<修復提交裡的替代測試>`，"
           "或以 `CI-Fix: #<Issue>` 的提交讓同 job 在 main 真的轉綠（看板自動結案，不必判定）")


def rooted_record(body: object) -> tuple[str, datetime, str] | None:
    """`(修復提交, 判定時刻, 測試證據)`；沒有紀錄＝`rooted` 標籤不生效。"""
    hit = _ROOTED.match(str(body).replace("\r\n", "\n"))
    at = parse_ts(hit.group(2)) if hit else None
    return (hit.group(1), at, hit.group(3) or "") if at else None


def compare(base: str, head: str, run: Runner) -> str:
    body = gh_read(["gh", "api", f"{REPO}/compare/{base}...{head}?per_page=1"], run)
    if not isinstance(body, dict) or not body.get("status"):
        raise ReadError("compare 回應缺 status")
    return str(body["status"])


def _greens(file: str, fix: str, newest: datetime, run: Runner) -> list[RunFact]:
    """某 workflow 在 main 上、含修復提交、晚於群內最新紅的綠（新到舊，有上限）。"""
    query = "branch=main&status=success&per_page=100"
    body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs?{query}"], run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ReadError(f"{file} 的綠清單形狀不對")
    greens = [g for g in map(population._fact, rows)  # noqa: SLF001
              if g.event in PROOF_EVENTS and g.created_at > newest]
    greens.sort(key=lambda g: g.updated_at, reverse=True)
    return [g for g in greens[:MAX_GREEN_CHECKS]
            if compare(fix, g.sha, run) in ("ahead", "identical")]


def _renamed(item: Item) -> bool:
    """舊版守護的 job 已改名：以看板版守護 job 為準。"""
    return item.evidence.legacy_guard and item.run.workflow == GUARD_WORKFLOW


def _step_problem(members: list[Item], jobs: list[dict], said: str) -> str:
    """抽不到測試名的紅：要指明失敗步驟，且它在綠 job 裡成功。"""
    blind = [m for m in members if not m.evidence.failed_tests and not _renamed(m)
             and (m.evidence.extract_failed or m.evidence.log_expired)]
    if not blind:
        return ""
    known = sorted({s for m in blind for s in m.evidence.failed_steps})
    if not said or said not in known:
        return (f"no-test-name：run {blind[0].run.id} 的 log 抽不到失敗測試名，判不出修好的是不是"
                f"同一件事；請加 step=<當時失敗的步驟>（看板記下的：{'、'.join(known) or '無'}）")
    good = {str(s.get("name")) for j in jobs for s in j.get("steps") or []
            if s.get("conclusion") == "success"}
    return "" if said in good else f"step-not-green：綠 job 裡沒有成功的步驟「{said}」"


def _test_proof(names: tuple[str, ...], red_sha: str, fix: str, newest: datetime,
                same: tuple[RunFact, list[dict]], told: str, run: Runner) -> tuple[str, str]:
    """`(拒絕原因, 證據)`。`told`＝人指的綠 run。"""
    green, jobs = same
    if told:
        fact = population.one_run(int(told), run)
        if (fact is None or fact.branch != "main" or fact.event not in PROOF_EVENTS
                or fact.conclusion != "success" or fact.created_at <= newest
                or compare(fix, fact.sha, run) not in ("ahead", "identical")):
            return f"run {told} 不是修復提交之後、晚於群內最新紅的 main 綠", ""
        green = fact
        jobs = [j for j in jobs_of(fact.id, fact.attempt, run) if j.get("conclusion") == "success"]
    got = proof.check(names, red_sha, green.sha, jobs, run=run, same_job=not told)
    if got.word != proof.PROVEN:
        return (f"test-not-proven：證明不了原失敗測試在綠 run {green.id} 跑過且通過"
                f"（{got.word}；{got.why}）{WAY_OUT}"), ""
    return "", f"run:{green.id}/tests:{len(names)}"


def _green_problem(fix: str, touched: set[str], members: list[Item], text: str,
                   run: Runner) -> tuple[str, str]:
    """修復提交（或其後代）在 main 上同 job 跑綠、晚於群內每一支紅，且原失敗測試真的跑過。
    回 `(拒絕原因, 證據)`。"""
    newest = max(m.run.created_at for m in members)
    told, other = _RUN.search(text), _TEST.search(text)
    step = hit.group(1).strip() if (hit := _STEP.search(text)) else ""
    if other and other.group(1).split("::")[0].split(".")[0].rsplit("/", 1)[-1] not in {
            p.rsplit("/", 1)[-1].split(".")[0] for p in touched}:
        return f"替代測試 {other.group(1)} 的檔案不在修復提交 {fix[:12]} 裡", ""
    files: dict[str, list[Item]] = {}
    for m in members:
        files.setdefault(m.run.path.split("@")[0].rsplit("/", 1)[-1], []).append(m)
    proofs = []
    for file, group in sorted(files.items()):
        needed = set().union(*({GUARD_JOB} if _renamed(m) else m.evidence.failed_jobs
                               for m in group))
        same = None
        for green in _greens(file, fix, newest, run):
            jobs = [j for j in jobs_of(green.id, green.attempt, run)
                    if j.get("conclusion") == "success"]
            if needed <= {str(j.get("name")) for j in jobs}:
                same = green, [j for j in jobs if not needed or str(j.get("name")) in needed]
                break
        if same is None:
            return (f"no-green-proof：{file} 在群內最新的紅之後，沒有含 {fix[:12]} 且同 job "
                    "跑綠的 main run（群內有更新的紅，或修復還沒驗到）"), ""
        if why := _step_problem(group, same[1], step):
            return why, ""
        names = (other.group(1),) if other else tuple(sorted(
            {t for m in group for t in m.evidence.failed_tests}))
        if names:
            base = fix if other else group[0].run.sha
            why, got = _test_proof(names, base, fix, newest, same, told.group(1) if told else "",
                                   run)
            if why:
                return why, ""
            proofs.append(got)
        else:
            proofs.append(f"run:{same[0].id}/{'step' if step else 'job'}")
    return "", ",".join(proofs)


def fix_problem(text: str, members: list[Item], run: Runner) -> tuple[str, str, str]:
    """`rooted` 的證明 → `(拒絕原因, 修復提交全 SHA, 測試證據)`。"""
    hit = _SHA.search(_RUN.sub("", text))
    if not hit:
        return "rooted 須指出 main 上的修復提交（--proof 含提交 SHA）", "", ""
    body = gh_read(["gh", "api", f"{REPO}/commits/{hit.group(0)}"], run)
    sha = str(body.get("sha") or "") if isinstance(body, dict) else ""
    if not sha:
        raise ReadError("提交查詢缺 sha")
    if compare("main", sha, run) not in ("behind", "identical"):
        return f"not-on-main：{sha[:12]} 不在 main 上", "", ""
    for red_sha in sorted({m.run.sha for m in members}):
        if compare(sha, red_sha, run) in ("ahead", "identical"):
            return f"紅提交 {red_sha[:12]} 本來就含有 {sha[:12]}，它修不了這個紅", "", ""
    if not members:
        return "", sha, "no-members"
    touched = {str(f.get("filename")) for f in body.get("files") or [] if isinstance(f, dict)}
    why, got = _green_problem(sha, touched, members, text, run)
    return why, sha, got
