"""雲端容量取消的判準與有上限重跑（REQ-AP-CI-01／04；`wait` 與 `once` 共用，重跑指令只住這裡）。

兩條判準（APD §6、§21.3）：
- window 規則（CI-01）：`cancelled ∧ 零步驟 ∧ runner 未指派 ∧ 14.5～16 分取消`，
  且同 ref 沒有更新的 run（那是 concurrency 自取消）。
- annotation 規則（CI-04）：同形態的 job，其 check-run annotation 命中 `CAPACITY_PATTERNS`
  （`not acquired by Runner…`）。優先於 window 規則（證據較直接，不需猜時間窗）。
容量取消常被下游**彙總 job** 蓋成 run 級 `failure`（本案 run 48110959155：macOS 分片 3
沒拿到 runner，彙總 job 因缺片而紅）；因此還要求**其餘非綠 job 全是衍生失敗**——其
`--log-failed` 的問題行只有 `suite_shard.MISSING_SHARD_PREFIXES` 開頭者。任何一支 job 讀不到、
或有一支不是衍生失敗 ⇒ 不判容量（寧可判紅，不把真紅吸收成重跑）。

重跑端（`handle`）**逐支 run** 判：外部因素（容量取消，或失敗 job 全抽不到測試名且尾段命中
`classify.EXTERNAL`，例 429）只重跑那一支；同 SHA 另有真紅照樣判紅、真紅一律不重跑
（OI-20261209-006：舊作法只要有一支不是容量紅就整包放棄）。

重跑上限 `QUEUE_RERUN_MAX` 是同一 SHA 上**每支 run** 的次數、**跨行程**：每次重跑落一列持久
痕跡，`wait` 與兩次 `once` 各是獨立行程，靠讀回痕跡去重與計次，才不會各燒各的額度。逐支計次是因為
`wait` 一看到排不到機器就重跑（OI-20261225-006）：按整個 SHA 的輪數算，先後跑完的幾支會互吃額度。
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from lib import suite_shard
from lib.failure_patterns import extract_failed_tests

from . import classify
from .ghio import GhError, Runner, fetch_jobs, gh_read, log_lines, parse_ts, run_key
from .model import ReadError

#: 容量類 job annotation 的字面子字串（不分大小寫；字樣表只在此處定義）。
#: `not acquired by Runner`＝本案 failure 級 annotation；`capacity constraints`＝GitHub notice。
CAPACITY_PATTERNS = ("not acquired by Runner", "capacity constraints")

#: 同一 SHA 的同一支 run 至多重跑幾次。WHY：外部現象重跑一次通常就拿到 runner；
#: 超過 2 次仍中就不是偶發，
#: 要大聲失敗而非無限重跑。
QUEUE_RERUN_MAX = 2
#: 排隊逾時的時間窗（分鐘）：GitHub 在排隊恰 15 分鐘取消零步驟 job；上下界各留 0.5～1 分鐘量測誤差。
QUEUE_WINDOW_MIN = (14.5, 16.0)

#: 持久痕跡檔名（退役判準「連續 7 天零命中」的取數面；也是跨行程重跑計次的讀取面）。
TRACE_FILE = "autosdd_ci_queue.jsonl"
#: 痕跡事件名：window 規則沿用 REQ-AP-CI-01 既有名，annotation 規則用新名；兩者同計一個預算。
EVENT_WINDOW, EVENT_ANNOTATION = "ci_queue_timeout", "ci_rerun"
_EVENTS = (EVENT_WINDOW, EVENT_ANNOTATION)
_JOB_OK = frozenset({"success", "skipped", "neutral"})


def trace_to_file(row: dict) -> None:
    """落持久痕跡；不拋（痕跡寫不進去不得讓等待流程失敗）。"""
    try:
        import endurance_env  # tools/lib 已由套件 __init__ 補進 sys.path
        target = endurance_env.trace_dir() / TRACE_FILE
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except (OSError, ImportError):
        pass


def read_trace_rows() -> list[dict]:
    """讀回痕跡檔全部列；檔不存在或壞行一律略過。"""
    try:
        import endurance_env
        text = (endurance_env.trace_dir() / TRACE_FILE).read_text(encoding="utf-8")
    except (OSError, ImportError):
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def rerun_failed(rid: int, run: Runner) -> tuple[bool, str]:
    """重跑 `<rid>` 的失敗 job（指令唯一住處）→ (成功, 錯誤)。"""
    try:
        rc, _out, err = run(["gh", "run", "rerun", str(rid), "--failed"])
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    return rc == 0, err


def already_moved(rid: int, attempt: int, run: Runner) -> bool:
    """那個「已完成的 attempt」是否已被別人重跑（守護、預跑等待端或人手同時動作的防重複）。
    讀不到回 False（照原結果處理）。"""
    data = None
    with contextlib.suppress(ReadError):
        data = gh_read(["gh", "api", f"repos/{{owner}}/{{repo}}/actions/runs/{rid}"], run)
    if not isinstance(data, dict):
        return False
    return (str(data.get("status") or "completed") != "completed"
            or int(data.get("run_attempt") or 0) > attempt)


class RerunLedger:
    """重跑的計次與去重。`trace` 為 None＝持久痕跡檔（跨行程共用）；注入 `trace` 則只認本物件
    自己記過的列（測試用，不讀真痕跡）。"""

    def __init__(self, trace: Callable[[dict], None] | None = None) -> None:
        self._file_backed = trace is None
        self._trace = trace or trace_to_file
        self._mem: list[dict] = []

    def _base(self) -> list[dict]:
        return read_trace_rows() if self._file_backed else self._mem

    def rows(self, sha: str) -> list[dict]:
        return [r for r in self._base() if r.get("sha") == sha and r.get("event") in _EVENTS]

    def used(self, sha: str, rid: int) -> int:
        """這支 run 已重跑幾次＝含它的不同 `batch` 個數（無 batch 的舊列各算一次）。"""
        return len({r.get("batch") or f"legacy-{r.get('attempt')}"
                    for r in self.rows(sha) if int(r.get("run") or 0) == rid})

    def done_keys(self, sha: str) -> set[tuple[int, int]]:
        """已重跑過的 (run, attempt)——GitHub 狀態翻起來之前不得對同一 attempt 再重跑。"""
        return {(int(r.get("run") or 0), int(r.get("attempt") or 1)) for r in self.rows(sha)}

    def record(self, row: dict) -> None:
        self._mem.append(row)
        self._trace(row)



@dataclass(frozen=True)
class Evidence:
    """判為容量取消的一支 job：run／attempt／job id、哪條規則、排隊分鐘。"""
    run: int
    attempt: int
    job: int
    rule: str  # annotation | window | external
    minutes: float


def _minutes(job: dict) -> float | None:
    start, end = parse_ts(job.get("created_at")), parse_ts(job.get("completed_at"))
    return (end - start).total_seconds() / 60 if start and end else None


def _is_capacity_shape(job: dict) -> bool:
    """容量候選形態：cancelled ∧ 零步驟 ∧ runner 未指派（缺欄位不命中）。"""
    return (job.get("conclusion") == "cancelled" and job.get("steps") == []
            and job.get("runner_name") == "")


def queue_job(jobs_json: object) -> tuple[dict, float] | None:
    """attempt 的 jobs JSON 中第一支符合 window 形態的 job（回 job 與排隊分鐘），否則 None。"""
    jobs = jobs_json.get("jobs") if isinstance(jobs_json, dict) else jobs_json
    for job in jobs if isinstance(jobs, list) else []:
        if not isinstance(job, dict) or not _is_capacity_shape(job):
            continue
        minutes = _minutes(job)
        if minutes is not None and QUEUE_WINDOW_MIN[0] <= minutes <= QUEUE_WINDOW_MIN[1]:
            return job, minutes
    return None


def has_newer_run(job: dict, run: Runner, *, strict: bool = False) -> bool:
    """同 ref 在 job 存活區間內是否有不同 SHA 的 run 被建立。查不到＝當作有（保守）；
    `strict`（看板取證）下讀不到改 raise `ReadError`。"""
    branch = job.get("head_branch")
    start, end = parse_ts(job.get("created_at")), parse_ts(job.get("completed_at"))
    data = None
    if branch:
        # 直接限定那段時間：只看最新幾十筆時，後來的 run（看板一天就數十支）會把它擠掉
        span = ([] if not (start and end) else
                ["--created", "..".join(t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                                        for t in (start, end))])
        with contextlib.suppress(ReadError):
            data = gh_read(["gh", "run", "list", "--branch", str(branch), *span, "--json",
                            "databaseId,headSha,createdAt", "--limit", "100"], run)
    if not isinstance(data, list):
        if strict and branch:
            raise ReadError(f"gh run list --branch {branch} 讀不到")
        return True
    for item in data:
        made = parse_ts(item.get("createdAt")) if isinstance(item, dict) else None
        if made and start and end and start <= made <= end \
                and item.get("headSha") != job.get("head_sha"):
            return True
    return False


def _read(argv: list[str], run: Runner) -> str | None:
    """唯讀查詢原文；GitHub 已清掉（404／410）回 None，其他讀不到 raise `ReadError`。"""
    try:
        return gh_read(argv, run, raw=True)
    except GhError as exc:
        if "HTTP 404" in exc.err or "HTTP 410" in exc.err or "log not found" in exc.err:
            return None
        raise


def annotations(job: dict, run: Runner) -> list[str]:
    """job 的 check-run annotation 訊息；讀不到 raise `ReadError`（不當成「沒有」）。"""
    jid = job.get("id")
    if not jid:
        return []
    out = _read(["gh", "api", f"repos/{{owner}}/{{repo}}/check-runs/{jid}/annotations"], run)
    if out is None:
        return []
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise ReadError(f"job {jid} annotation 不是 JSON") from exc
    if not isinstance(data, list):
        raise ReadError(f"job {jid} annotation 形狀不對")
    return [str(a.get("message", "")) for a in data if isinstance(a, dict)]


def _annotation_hit(job: dict, run: Runner, strict: bool) -> bool:
    """annotation 是否命中容量字樣；非 `strict` 讀不到一律 False（保守）。"""
    try:
        messages = annotations(job, run)
    except ReadError:
        if strict:
            raise
        return False
    needles = [p.lower() for p in CAPACITY_PATTERNS]
    return any(n in m.lower() for m in messages for n in needles)


def _is_derived_failure(job: dict, run: Runner, strict: bool) -> bool:
    """失敗的彙總 job 是否**只**因缺片而紅：log 內有自檢標頭，且其下每一行問題都以缺片字樣開頭。"""
    jid = job.get("id")
    if not jid:
        return False
    try:
        out = _read(["gh", "run", "view", "--job", str(int(jid)), "--log-failed"], run)
    except ReadError:
        if strict:
            raise
        return False
    lines = log_lines(out) if out is not None else []
    head = next((i for i, ln in enumerate(lines)
                 if ln.startswith(suite_shard.SELFCHECK_HEADER_PREFIX)), None)
    if head is None:
        return False
    problems: list[str] = []
    for ln in lines[head + 1:]:
        if not ln.startswith(suite_shard.PROBLEM_LINE_PREFIX):
            break
        problems.append(ln[len(suite_shard.PROBLEM_LINE_PREFIX):])
    return bool(problems) and all(p.startswith(suite_shard.MISSING_SHARD_PREFIXES)
                                  for p in problems)

def _is_external_failure(job: dict, run: Runner) -> bool:
    """失敗 job 是否外部服務暫時性錯誤（判準＝`classify.is_external`）；讀不到 log＝不是。"""
    jid = job.get("id")
    if not jid:
        return False
    try:
        out = _read(["gh", "run", "view", "--job", str(int(jid)), "--log-failed"], run)
    except ReadError:
        return False
    lines = log_lines(out) if out is not None else []
    return not extract_failed_tests("\n".join(lines), job_log=True) and classify.external_log(lines)


def judge_run(r: dict, run: Runner, *, jobs: list[dict] | None = None,
              strict: bool = False, external: bool = False) -> list[Evidence] | None:
    """某個非綠 run 是否純屬容量取消：是回證據清單，否 None。
    容量 job 至少一支；其餘非綠 job 全是衍生失敗（或 skipped）；run 級 `failure` 必須有衍生失敗
    的 job 或 failure 級容量 annotation 來解釋它（否則是沒人解釋得了的紅，不吸收）。
    `strict`＝任何一步讀不到都 raise `ReadError`（看板取證用；等待端保守回「不是容量」）。
    `external=True`（重跑端用）＝外部服務錯誤的失敗 job 也算外部因素（規則名 `external`）。"""
    jobs = jobs if jobs is not None else fetch_jobs(r, run)
    if jobs is None:
        return None
    rid, att = run_key(r)
    found: list[Evidence] = []
    derived = 0
    for job in jobs:
        conclusion = job.get("conclusion")
        if conclusion in _JOB_OK:
            continue
        if _is_capacity_shape(job):
            minutes = _minutes(job) or 0.0
            if _annotation_hit(job, run, strict):
                rule = "annotation"
            elif (_minutes(job) is not None
                  and QUEUE_WINDOW_MIN[0] <= minutes <= QUEUE_WINDOW_MIN[1]
                  and not has_newer_run(job, run, strict=strict)):
                rule = "window"
            else:
                return None
            found.append(Evidence(rid, att, int(job.get("id") or 0), rule, minutes))
        elif conclusion == "failure" and _is_derived_failure(job, run, strict):
            derived += 1
        elif conclusion == "failure" and external and _is_external_failure(job, run):
            found.append(Evidence(rid, att, int(job.get("id") or 0), "external", 0.0))
        else:
            return None
    # run 級 failure 的解釋有兩種：缺片衍生失敗（彙總 job 紅），或 failure 級 annotation 本身——
    # GitHub 對「not acquired by Runner」寫 failure 級 annotation 並把整個 run 判 failure
    # （run 49592695319：全部 job 皆 cancelled、無任何衍生失敗，run 級仍是 failure）
    explained = derived > 0 or any(e.rule in ("annotation", "external") for e in found)
    if not found or (r.get("conclusion") == "failure" and not explained):
        return None
    return found


@dataclass
class Decision:
    """`handle` 的結果。verdict：`rerun`（已重跑或等 GitHub 翻狀態，繼續等）｜`exhausted`｜
    `other`（有真紅可判、或重跑指令失敗；照舊判 fail）。`rerun_rounds`＝本次新發的重跑輪數（0/1）。
    `external`＝紅的裡屬外部因素的 run（名 → 清單列）；`verdict="other"` 時非空＝混合紅，
    呼叫端仍須讓這幾支重跑到綠或到總時限。`rerun_names`＝本次重跑（或等翻狀態）的 workflow；
    `sent`＝本次真的發出重跑的 run id。"""
    verdict: str
    rules: tuple[str, ...] = ()
    rerun_rounds: int = 0
    evidence: list[Evidence] = field(default_factory=list)
    external: dict[str, dict] = field(default_factory=dict)
    rerun_names: tuple[str, ...] = ()
    sent: tuple[int, ...] = ()

    def capacity_names(self, bad: dict[str, dict]) -> tuple[str, ...]:
        """`bad` 中次數用盡而屬**容量**取消者；外部服務錯誤不算（標成雲端容量會讓真缺陷沒人修）。"""
        if self.verdict != "exhausted":
            return ()
        ids = {e.run for e in self.evidence if e.rule != "external"}
        return tuple(n for n, r in bad.items() if run_key(r)[0] in ids)

    @property
    def exhausted_reason(self) -> str:
        """用盡時的 reason 代號：有 annotation 證據用新代號，純 window 沿用 CI-01 既有代號；
        只要含外部服務錯誤就用它自己的代號（可能是真缺陷，不得當成容量續等）。"""
        if "external" in self.rules:
            return "external_exhausted"
        return ("cloud_capacity_exhausted" if "annotation" in self.rules
                else "queue_timeout_exhausted")


def handle(bad: dict[str, dict], *, sha: str, run: Runner, ledger: RerunLedger,
           now: Callable[[], datetime], say: Callable[[str], None],
           external_errors: bool = True) -> Decision:
    """逐支 run 判：外部因素的那幾支重跑（每支 ≤ `QUEUE_RERUN_MAX` 次），真紅不重跑。
    `external_errors=False`＝只認排不到機器（外部服務錯誤這次不動）。"""
    done = ledger.done_keys(sha)
    waiting: dict[str, dict] = {}
    fresh: dict[str, tuple[dict, list[Evidence]]] = {}
    real = False
    for name, r in bad.items():
        if run_key(r) in done:
            waiting[name] = r
            continue
        found = judge_run(r, run, external=external_errors)
        if found is None:
            real = True
        else:
            fresh[name] = (r, found)
    external = {**waiting, **{n: r for n, (r, _e) in fresh.items()}}
    rules = tuple(sorted({e.rule for _r, evs in fresh.values() for e in evs}))
    all_ev = [e for _r, evs in fresh.values() for e in evs]
    if not fresh:
        if waiting:
            say("外部因素已重跑，等 GitHub 更新 run 狀態")
            return Decision("rerun", external=external, rerun_names=tuple(waiting))
        return Decision("other")
    allowed = {n: v for n, v in fresh.items()
               if ledger.used(sha, run_key(v[0])[0]) < QUEUE_RERUN_MAX}
    if not allowed:
        if waiting:
            return Decision("rerun", external=external, rerun_names=tuple(waiting))
        return Decision("other" if real else "exhausted", rules, evidence=all_ev,
                        external=external)
    stamp = now().astimezone(UTC).isoformat(timespec="seconds")
    # 每輪唯一：同行程同秒的兩輪不得併成一輪
    batch = f"{stamp}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    for name, (r, evs) in sorted(allowed.items()):
        rid, att = run_key(r)
        try:
            rc, _out, err = run(["gh", "run", "rerun", str(rid), "--failed"])
        except (OSError, subprocess.SubprocessError) as exc:
            rc, err = 1, str(exc)
        if rc != 0 and not already_moved(rid, att, run):
            say(f"外部因素重跑失敗 run={rid}：{err.strip()}")
            return Decision("other")
        first = evs[0]
        ledger.record({"event": EVENT_WINDOW if first.rule == "window" else EVENT_ANNOTATION,
                       "run": rid, "attempt": att, "job": first.job, "rule": first.rule,
                       "minutes": round(first.minutes, 2), "workflow": name, "sha": sha,
                       "batch": batch, "at": stamp})
        say(f"ci_rerun run={rid} attempt={att} rule={first.rule} minutes={first.minutes:.1f}"
            " ⇒ gh run rerun --failed")
    return Decision("rerun", tuple(sorted({e.rule for _r, evs in allowed.values() for e in evs})),
                    1, all_ev, external, (*waiting, *allowed),
                    tuple(run_key(r)[0] for r, _e in allowed.values()))


def rerun_label(rules: Sequence[str]) -> str:
    """末行 `rerun=<規則>×<n>` 的規則名：window 沿用 CI-01 既有名 `queue_timeout`。"""
    label = {"window": "queue_timeout", "external": "external"}
    names = sorted({label.get(r, "cloud_capacity") for r in rules})
    return "+".join(names)
