"""CI 紅的失敗擷取：逐失敗 job 抓 `--log-failed`、抽失敗測試名與尾段、判類別，
並寫 `--failures-json`。

WHY：2026-12-08 的 `ci_fail` 只留下含 `sha=` 的 `fix-*.md`——沒有哪支 job、哪支測試、什麼
原因，立案與修復都得人先去讀 log。本模組把「讀 log」做成機械步驟：分片 job 逐 job 抓
（不串片、不漏片）；任何一步讀不到都**大聲標記**（`extract=failed`、類別 `unknown`），
不吞、也不因診斷失敗而讓上游不立案。輸出 schema＝TCS-Autopilot §9.0(a)
〈`--failures-json` schema v1〉；`validate_report` 是同一份契約的手寫驗證。
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from lib.failure_patterns import extract_failed_tests

from . import capacity, classify
from .ghio import Runner, fetch_job_log, fetch_jobs, run_key

SCHEMA = 1
TAIL_LINES, TAIL_LINE_CHARS = 40, 300
#: 判類別用的證據文字最多取幾行（失敗明細區塊或尾段；與 JSON 的 40 行尾段是兩件事：
#: 類別要看到 traceback）。
EVIDENCE_LINES = 400
_JOB_OK = frozenset({"success", "skipped", "neutral"})
_DETAIL_HEADER = re.compile(r"^# run_root_unittests 失敗明細")
OVERALLS = ("pass", "fail", "pending", "no-runs")
_REPLACE_TRIES = 3


@dataclass
class JobFailure:
    job_id: int
    name: str
    conclusion: str
    failed_tests: list[str] = field(default_factory=list)
    tail: list[str] = field(default_factory=list)
    extract: str = "none"  # ok | failed | none
    evidence: str = ""  # 判類別用的文字（不寫進 JSON）
    category: str = "unknown"
    external: bool = False  # `classify.external_log`（看板取證用，不寫進 JSON）

    def to_json(self) -> dict:
        return {"job_id": self.job_id, "name": self.name, "conclusion": self.conclusion,
                "failed_tests": list(self.failed_tests), "tail": list(self.tail),
                "extract": self.extract}


@dataclass
class WorkflowFailure:
    name: str
    run_id: int
    attempt: int
    status: str
    conclusion: str | None
    category: str | None = None
    jobs: list[JobFailure] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"name": self.name, "run_id": self.run_id, "attempt": self.attempt,
                "status": self.status, "conclusion": self.conclusion, "category": self.category,
                "jobs": [j.to_json() for j in self.jobs]}


def _evidence(lines: list[str]) -> str:
    """類別判準的證據文字：最後一個「失敗明細」區塊起至尾（否則取最後 `EVIDENCE_LINES` 行）。"""
    starts = [i for i, ln in enumerate(lines) if _DETAIL_HEADER.match(ln)]
    chosen = lines[starts[-1]:] if starts else lines[-EVIDENCE_LINES:]
    return "\n".join(chosen[:EVIDENCE_LINES])


def _failure_of_job(job: dict, run: Runner) -> JobFailure:
    jid = int(job.get("id") or 0)
    out = JobFailure(job_id=jid, name=str(job.get("name", "?")),
                     conclusion=str(job.get("conclusion")))
    if job.get("steps") == [] or not jid:
        return out  # 零步驟（容量取消等）沒有 log 可讀：extract=none，不是失敗
    lines = fetch_job_log(jid, run)
    if lines is None:
        out.extract = "failed"
        return out
    out.extract = "ok"
    out.failed_tests = extract_failed_tests("\n".join(lines), job_log=True)
    out.tail = [ln[:TAIL_LINE_CHARS] for ln in lines[-TAIL_LINES:]]
    out.evidence = _evidence(lines)
    return out


def collect(bad: dict[str, dict], run: Runner, *,
            capacity_runs: Iterable[str] = ()) -> list[WorkflowFailure]:
    """對每支非綠 run 逐失敗 job 抓 log，並判各 job／workflow 類別。
    `capacity_runs`＝經 `capacity` 判為容量取消的 workflow 名（其類別直接 `cloud-capacity`）。"""
    cap, cap_runs = set(capacity_runs), set()
    flows: list[WorkflowFailure] = []
    for name, r in sorted(bad.items()):
        rid, att = run_key(r)
        if name in cap:
            cap_runs.add(rid)
        # `name` 是顯示鍵（可能帶事件後綴）；明細寫 workflow 原名，結案的 `--workflow` 用它
        wf = WorkflowFailure(name=str(r.get("workflowName") or name), run_id=rid, attempt=att,
                             status=str(r.get("status")), conclusion=r.get("conclusion"))
        jobs = fetch_jobs(r, run)
        if jobs is None:
            wf.jobs.append(JobFailure(0, "(job 清單讀不到)", "unknown", extract="failed"))
        else:
            wf.jobs = [_failure_of_job(j, run) for j in jobs if j.get("conclusion") not in _JOB_OK]
        flows.append(wf)
    cross = classify.cross_workflow_names(
        {wf.name: [t for j in wf.jobs for t in j.failed_tests] for wf in flows})
    for wf in flows:
        for j in wf.jobs:
            j.category = classify.classify_job(j.evidence, j.failed_tests, cross,
                                               capacity=wf.run_id in cap_runs)
        wf.category = classify.overall(j.category for j in wf.jobs) or (
            "cloud-capacity" if wf.run_id in cap_runs else "unknown")
    return flows


def classify_reds(bad: dict[str, dict], run: Runner) -> list[WorkflowFailure]:
    """容量感知的類別入口（普查探針與紅燈稽核共用；判準仍只住 `capacity.judge_run`）。
    WHY：普查原本直接 `collect(bad, run)`、不帶 `capacity_runs`，零步驟 cancelled 的容量取消
    沒有 log 可讀 ⇒ 一律落 `unknown`；2026-12-18 的 14 天普查 `cloud-capacity=0`，而 11755c0b
    的 macos-compat-ci 兩個 attempt 都是 `not acquired by Runner`（OI-20261218-001）。"""
    cap = [name for name, r in bad.items() if capacity.judge_run(r, run) is not None]
    return collect(bad, run, capacity_runs=cap)


def overall_category(flows: Iterable[WorkflowFailure]) -> str | None:
    return classify.overall(wf.category for wf in flows if wf.category)


def build_report(*, sha: str, branch: str, overall: str, flows: list[WorkflowFailure],
                 reruns: list[dict], now: datetime) -> dict:
    return {"schema": SCHEMA, "sha": sha, "branch": branch,
            "generated_at": now.astimezone().isoformat(timespec="seconds"),
            "overall": overall, "category": overall_category(flows),
            "reruns": [{"run": int(r["run"]), "attempt": int(r["attempt"]),
                        "job": int(r.get("job") or 0), "rule": str(r["rule"])} for r in reruns],
            "workflows": [wf.to_json() for wf in flows]}


def write_report(path: str | Path, report: dict) -> None:
    """原子寫（先寫 `.tmp` 再 `os.replace`；UTF-8、LF）。
    失敗拋 OSError（由呼叫端轉 rc 3，不吞）。"""
    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                   newline="\n")
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            # Windows：目標檔剛好被別的行程開著（WinError 5）；短暫重試，仍失敗才拋給呼叫端
            if attempt == _REPLACE_TRIES - 1:
                raise
            time.sleep(0.2)


def validate_report(obj: object) -> list[str]:
    """手寫的 schema v1 驗證：回問題清單（空＝合格）。缺鍵／型別錯皆列出。"""
    probs: list[str] = []

    def need(d: object, key: str, types: tuple, where: str) -> object:
        if not isinstance(d, dict) or key not in d:
            probs.append(f"{where}：缺鍵 {key}")
            return None
        v = d[key]
        if not isinstance(v, types) or (isinstance(v, bool) and bool not in types):
            probs.append(f"{where}.{key}：型別 {type(v).__name__} 不合")
            return None
        return v

    need(obj, "schema", (int,), "root")
    if isinstance(obj, dict) and obj.get("schema") != SCHEMA:
        probs.append("root.schema：不是 1")
    need(obj, "sha", (str,), "root")
    need(obj, "branch", (str,), "root")
    gen = need(obj, "generated_at", (str,), "root")
    if isinstance(gen, str) and (datetime.fromisoformat(gen).tzinfo is None):
        probs.append("root.generated_at：沒有 offset")
    ov = need(obj, "overall", (str,), "root")
    if isinstance(ov, str) and ov not in OVERALLS:
        probs.append(f"root.overall：{ov!r} 不在 {OVERALLS}")
    if isinstance(obj, dict) and "category" in obj:
        cat = obj["category"]
        if cat is not None and cat not in classify.CATEGORIES:
            probs.append(f"root.category：{cat!r} 不在七值")
    else:
        probs.append("root：缺鍵 category")
    for i, rr in enumerate(need(obj, "reruns", (list,), "root") or []):
        for k, t in (("run", int), ("attempt", int), ("job", int), ("rule", str)):
            need(rr, k, (t,), f"reruns[{i}]")
        if isinstance(rr, dict) and rr.get("rule") not in ("annotation", "window", "external"):
            probs.append(f"reruns[{i}].rule：不在 annotation|window|external")
    for i, wf in enumerate(need(obj, "workflows", (list,), "root") or []):
        w = f"workflows[{i}]"
        for k, t in (("name", str), ("run_id", int), ("attempt", int), ("status", str)):
            need(wf, k, (t,), w)
        if isinstance(wf, dict):
            for k in ("conclusion", "category"):
                if k not in wf:
                    probs.append(f"{w}：缺鍵 {k}")
            if wf.get("category") is not None and wf["category"] not in classify.CATEGORIES:
                probs.append(f"{w}.category：不在七值")
        for j, job in enumerate(need(wf, "jobs", (list,), w) or []):
            jw = f"{w}.jobs[{j}]"
            for k, t in (("job_id", int), ("name", str), ("conclusion", str)):
                need(job, k, (t,), jw)
            tests = need(job, "failed_tests", (list,), jw)
            if tests is not None and not all(isinstance(x, str) for x in tests):
                probs.append(f"{jw}.failed_tests：含非字串")
            tail = need(job, "tail", (list,), jw)
            if tail is not None and (len(tail) > TAIL_LINES or not all(
                    isinstance(x, str) and len(x) <= TAIL_LINE_CHARS for x in tail)):
                probs.append(f"{jw}.tail：超過 {TAIL_LINES} 行或行長 {TAIL_LINE_CHARS}")
            ext = need(job, "extract", (str,), jw)
            if ext is not None and ext not in ("ok", "failed", "none"):
                probs.append(f"{jw}.extract：不在 ok|failed|none")
    return probs
