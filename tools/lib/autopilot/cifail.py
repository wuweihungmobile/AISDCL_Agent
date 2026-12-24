"""`autopilot push` 的 CI 終態處置：前景等待、紅／逾時／查不到一律立案（REQ-AP-CI-02／03／07）。

WHY：2026-12-08 的 `ci_fail` 只留下含 `sha=` 的任務書，推送 session 一結束，紅的 CI 就沒有任何人會
再看；無人窗口（print 模式）更撐不到 CI 跑完。本檔把「推送後的 CI 結局」收成同一個函式：綠 ⇒
清掉已綠的 OIR CI 項；紅／未完成 ⇒ 子行程 `python tools/openitems.py open` 立案（由驅動器在 session
外巡邏到綠才結案）；查不到（gh 不可讀）⇒ 立 `kind=work` 項，**絕不**回 `oi=none` 而無人知（U-5）。

契約：`TCS-Autopilot-20261125.md` §9.0（`ci_wait` 的 rc 與末行 `CI_WAIT_VERDICT=`、`--failures-json`
schema v1、OIR `open` 的 `--check` ci 子型）。本檔不 import `ciwait`／`openitems`（走 CLI 子行程）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from lib import temp_roots
from lib.unattended_authz import HARNESS_BG_WAIT_ENV, UNATTENDED_ENV

from . import outcome

_TOOLS = Path(__file__).resolve().parents[2]
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_BUDGET_MIN = 40
UNSET_CEILING_BUDGET_MIN = 7  # harness 預設 10 分鐘上限（env 未注入）⇒ 前景等待只敢 7 分鐘
CEILING_MARGIN_MIN = 10
SOURCE = "docs/03_testing/contracts/TCS-Autopilot-20261125.md"
OI_BY = "driver:autopilot-push"
VERDICT_PREFIX = "CI_WAIT_VERDICT="
FAILED_TESTS_MAX = 10
TITLE_TESTS_MAX = 3
OI_TIMEOUT_SECONDS = 120
#: `--no-wait` 剛推完時 run 還沒登記：最多查幾次、每次間隔秒數。
NO_WAIT_TRIES, NO_WAIT_NAP_SEC = 7, 10
#: 看板守護與接力（＝`ciwait.model.SELF_WORKFLOWS`，測試鎖相等）：跑在同一個 SHA 上，但不是這次
#: 推送的 CI；接力一直在睡，列進 CI 項就永遠結不了案（OI-20261225-004）。
BOARD_WORKFLOWS = frozenset({"ci-red-guard", "ci-red-relay"})
_ID_PREFIX = "OI-"


def foreground_budget_min(unattended: bool, env: Mapping[str, str] | None = None) -> int:
    """推送內前景等待 CI 的分鐘預算 B（TCS §9.0(d)）。互動＝40；無人窗口＝依 harness 背景等待上限：
    存在且 >0 ⇒ `min(40, 上限−10)`（至少 1）、存在且為 0（無限）⇒ 40、不存在或讀不懂 ⇒ 7。"""
    if not unattended:
        return DEFAULT_BUDGET_MIN
    raw = str((env if env is not None else {}).get(HARNESS_BG_WAIT_ENV, "")).strip()
    try:
        ms = int(raw)
    except ValueError:
        return UNSET_CEILING_BUDGET_MIN
    if ms == 0:
        return DEFAULT_BUDGET_MIN
    if ms < 0:
        return UNSET_CEILING_BUDGET_MIN
    return max(1, min(DEFAULT_BUDGET_MIN, ms // 60000 - CEILING_MARGIN_MIN))


def is_unattended(env: Mapping[str, str]) -> bool:
    return bool(str(env.get(UNATTENDED_ENV, "")).strip())


@dataclass
class CiOutcome:
    """`ci_wait` 一次前景等待的結果：rc、末行 key=value、`--failures-json` 內容。"""

    rc: int
    tokens: dict[str, str] = field(default_factory=dict)
    failures: dict | None = None
    budget_min: float = DEFAULT_BUDGET_MIN

    @property
    def reason(self) -> str:
        return self.tokens.get("reason", "")

    @property
    def category(self) -> str:
        raw = self.tokens.get("category") or (self.failures or {}).get("category")
        return raw if isinstance(raw, str) and raw else "unknown"


@dataclass(frozen=True)
class Settled:
    verdict: str  # outcome.PUSH_VERDICTS 之一
    line: str  # 非 ok 時的 PUSH_VERDICT 末行；ok 時為空（由 pushgate 組）
    ci: str  # ok 時的 `ci=` 值：pass｜no_runs


@dataclass
class CiContext:
    """測試縫：OIR 帳根、列 workflow 的函式。預設＝真帳（主線根）與真 gh。"""

    oi_root: Path | None = None
    workflows_fn: Callable[[Path, str], list[str]] | None = None
    branch: str = "main"


def parse_verdict_line(text: str) -> dict[str, str]:
    """取 `ci_wait` 輸出最後一個 `CI_WAIT_VERDICT=` 行的 key=value（verdict 另存 `verdict`）。"""
    for ln in reversed(text.splitlines()):
        if ln.startswith(VERDICT_PREFIX):
            parts = ln.split()
            out = {"verdict": parts[0][len(VERDICT_PREFIX) :]}
            out.update(p.split("=", 1) for p in parts[1:] if "=" in p)
            return out
    return {}


def run_ci_wait(
    root: Path,
    sha: str,
    *,
    env: Mapping[str, str] | None = None,
    script: Path | None = None,
    emit: Callable[[str], object] = print,
) -> CiOutcome:
    """前景跑 `ci_wait --commit <sha> --timeout-min B --failures-json <暫存>`；輸出逐行 `emit`。"""
    env = env if env is not None else os.environ
    budget = foreground_budget_min(is_unattended(env), env)
    workdir = Path(tempfile.mkdtemp(prefix="ap_ci_failures_", dir=temp_roots.configured_tmp_root()))
    report = workdir / "failures.json"
    argv = [
        sys.executable,
        str(script or _TOOLS / "ci_wait.py"),
        "--commit",
        sha,
        "--timeout-min",
        str(budget),
        "--failures-json",
        str(report),
    ]
    lines: list[str] = []
    try:
        with subprocess.Popen(  # noqa: S603
            argv,
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_NOWIN,
        ) as proc:
            for ln in proc.stdout or []:
                emit(ln.rstrip("\n"))
                lines.append(ln.rstrip("\n"))
            rc = proc.wait()
    except OSError as exc:
        shutil.rmtree(workdir, ignore_errors=True)
        return CiOutcome(3, {"reason": "query_failed", "detail": str(exc)}, None, budget)
    try:
        failures = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    except (OSError, ValueError):
        failures = None
    shutil.rmtree(workdir, ignore_errors=True)
    return CiOutcome(rc, parse_verdict_line("\n".join(lines)), failures, budget)


def as_outcome(res: object) -> CiOutcome:
    """接受 `CiOutcome` 或舊式整數 rc（測試縫）。"""
    return res if isinstance(res, CiOutcome) else CiOutcome(int(res))  # type: ignore[call-overload]


def list_workflows(root: Path, sha: str) -> list[str]:
    """該提交已有 run 的 workflow 名（去重、保序、不含看板自己的）；gh 不可讀 ⇒ 空（呼叫端改立
    work 項）。"""
    fields = "workflowName,headSha"
    # 上限同 `ciwait.core.RUNS_PER_COMMIT`：太小時看板的 run 會把真 CI 擠出清單
    argv = ["gh", "run", "list", "--commit", sha, "--json", fields, "--limit", "1000"]
    try:
        proc = subprocess.run(  # noqa: S603
            argv,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=_NOWIN,
        )
        data = json.loads(proc.stdout) if proc.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    rows = [d for d in data if isinstance(d, dict) and d.get("headSha") == sha]
    names = [n for d in rows if isinstance(n := d.get("workflowName"), str) and n]
    return list(dict.fromkeys(n for n in names if n not in BOARD_WORKFLOWS))


def _run_openitems(oi_root: Path, args: list[str]) -> tuple[int, str]:
    argv = [sys.executable, str(_TOOLS / "openitems.py"), "--root", str(oi_root), *args]
    try:
        proc = subprocess.run(  # noqa: S603
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=OI_TIMEOUT_SECONDS,
            creationflags=_NOWIN,
        )
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return proc.returncode, proc.stdout or ""


def _id_of(out: str) -> str | None:
    for tok in out.replace("=", " ").split():
        if tok.startswith(_ID_PREFIX):
            return tok
    return None


def open_ci_item(
    *,
    sha: str,
    workflows: list[str],
    title: str,
    oi_root: Path,
    category: str | None = None,
    brief: Path | None = None,
    failed_tests: list[str] | None = None,
    branch: str = "main",
) -> tuple[str | None, str | None]:
    """子行程 `openitems.py open --kind auto --check {"ci":…}`；回 (id, 錯誤 rc 字串)。
    冪等由 OIR 保證（同 (sha, branch) 已有未結項 ⇒ 回既有 id）。"""
    check = {"ci": sha, "workflows": workflows, "branch": branch}
    args = ["open", "--kind", "auto", "--title", title, "--source", SOURCE, "--scope", "ci"]
    args += ["--by", OI_BY, "--check", json.dumps(check, ensure_ascii=False)]
    if category:
        args += ["--category", category]
    if brief is not None:
        args += ["--brief", str(brief)]
    if failed_tests:
        args += ["--failed-tests", json.dumps(failed_tests[:FAILED_TESTS_MAX], ensure_ascii=False)]
    rc, out = _run_openitems(oi_root, args)
    oid = _id_of(out) if rc == 0 else None
    return oid, (None if oid else str(rc))


def open_unreadable_item(
    *, sha: str, title: str, oi_root: Path, brief: Path | None = None
) -> tuple[str | None, str | None]:
    """查不到／無從得知 workflow 清單 ⇒ `kind=work` 項（進 backlog，不用 ci 子型；U-5 裁決）。"""
    args = ["open", "--kind", "work", "--title", title, "--source", SOURCE, "--scope", "ci"]
    args += ["--by", OI_BY]
    if brief is not None:
        args += ["--brief", str(brief)]
    rc, out = _run_openitems(oi_root, args)
    oid = _id_of(out) if rc == 0 else None
    return oid, (None if oid else str(rc))


def _failed_workflows(o: CiOutcome) -> list[dict]:
    flows = (o.failures or {}).get("workflows")
    return [w for w in flows if isinstance(w, dict)] if isinstance(flows, list) else []


def _jobs(flow: dict) -> list[dict]:
    jobs = flow.get("jobs")
    return [j for j in jobs if isinstance(j, dict)] if isinstance(jobs, list) else []


def _failed_tests(o: CiOutcome) -> list[str]:
    seen = (t for w in _failed_workflows(o) for j in _jobs(w) for t in j.get("failed_tests") or [])
    return list(dict.fromkeys(t for t in seen if isinstance(t, str)))


def _extract_failed(o: CiOutcome) -> bool:
    """擷取失敗＝沒有 failures-json，或任一 job 標 `extract=failed`（診斷失敗仍要立案）。"""
    return o.failures is None or any(
        j.get("extract") == "failed" for w in _failed_workflows(o) for j in _jobs(w)
    )


def _tests_field(o: CiOutcome, tests: list[str]) -> str:
    if _extract_failed(o):
        return "failed_tests=unknown extract=failed"
    return "failed_tests=" + (";".join(tests[:TITLE_TESTS_MAX]) if tests else "none")


def _brief_lines(sha: str, o: CiOutcome, cat: str, tests: list[str]) -> list[str]:
    out = [f"sha={sha}", f"category={cat}", _tests_field(o, tests)]
    for w in _failed_workflows(o):
        out.append(
            f"workflow {w.get('name')} run_id={w.get('run_id')} attempt={w.get('attempt')} "
            f"conclusion={w.get('conclusion')}"
        )
        for j in _jobs(w):
            out.append(f"job {j.get('name')} (id={j.get('job_id')}) {j.get('conclusion')}")
            out += [f"失敗測試 {t}" for t in j.get("failed_tests") or []]
            out += [f"  | {ln}" for ln in j.get("tail") or []]
    out.append("修復後走 autopilot merge → push；CI 綠才可結案（R-4.5.14-4），不得以人讀證據結案")
    return out


def _title(sha: str, cat: str, flows: list[str], tests_field: str) -> str:
    suffix = "（雲端容量，非程式錯）" if cat == "cloud-capacity" else ""
    return f"CI 紅 {sha[:12]} [{cat}] {'、'.join(flows) or '?'} {tests_field}{suffix}"


def _on_red(sha: str, o: CiOutcome, home: Path | None, ctx: CiContext, root: Path) -> Settled:
    cat, tests = o.category, _failed_tests(o)
    lister = ctx.workflows_fn or list_workflows
    flows = [str(w["name"]) for w in _failed_workflows(o) if w.get("name")] or lister(root, sha)
    brief = outcome.write_brief(home, "fix", "CI 失敗", _brief_lines(sha, o, cat, tests))
    title = _title(sha, cat, flows, _tests_field(o, tests))
    oi_root = ctx.oi_root or root
    if flows:
        oi, err = open_ci_item(
            sha=sha,
            workflows=flows,
            title=title,
            oi_root=oi_root,
            category=cat,
            brief=brief,
            failed_tests=tests,
            branch=ctx.branch,
        )
    else:  # workflow 清單無從得知 ⇒ 仍立案（work 項），不留「有紅無人知」
        oi, err = open_unreadable_item(sha=sha, title=title, oi_root=oi_root, brief=brief)
    kv: dict[str, object] = {"oi": oi or "none", "category": cat}
    if err:
        kv["oi_error"] = err
        outcome.trace(home, ev="ci_open_failed", sha=sha, rc=err, verdict="ci_fail")
    kv["brief"] = brief
    return Settled("ci_fail", outcome.line("PUSH", "ci_fail", **kv), "fail")


def _on_pending(sha: str, o: CiOutcome, home: Path | None, ctx: CiContext, root: Path) -> Settled:
    reason = "budget" if o.budget_min < DEFAULT_BUDGET_MIN else "timeout"
    flows = (ctx.workflows_fn or list_workflows)(root, sha)
    return _open_pending(sha, o, flows, reason, home, ctx, root)


def _open_pending(sha: str, o: CiOutcome, flows: list[str], reason: str, home: Path | None,
                  ctx: CiContext, root: Path) -> Settled:
    oi_root = ctx.oi_root or root
    if flows:
        oi, err = open_ci_item(
            sha=sha,
            workflows=flows,
            title=f"CI 未完成 {sha[:12]}（{'、'.join(flows)}）",
            oi_root=oi_root,
            branch=ctx.branch,
        )
        tail: dict[str, object] = {"reason": reason}
    else:
        oi, err = open_unreadable_item(
            sha=sha,
            title=f"CI 狀態無法查詢 {sha[:12]}（未完成且 workflow 清單讀不到）",
            oi_root=oi_root,
        )
        tail = {"ci": "unreadable"}
    kv: dict[str, object] = {"oi": oi or "none", **tail}
    if err:
        kv["oi_error"] = err
        outcome.trace(home, ev="ci_open_failed", sha=sha, rc=err, verdict="ci_pending")
    return Settled("ci_pending", outcome.line("PUSH", "ci_pending", **kv), "pending")


def _on_unreadable(
    sha: str, o: CiOutcome, home: Path | None, ctx: CiContext, root: Path
) -> Settled:
    if o.reason in ("", "no_runs"):  # gh 可讀、0 支 run（paths 過濾沒觸發）：開項只會永遠 pending
        return Settled("ok", "", "no_runs")
    outcome.trace(home, ev="ci_unreadable", sha=sha, rc=o.rc, reason=o.reason)
    oi, err = open_unreadable_item(
        sha=sha,
        title=f"CI 狀態無法查詢 {sha[:12]}（reason={o.reason}；查不到不等於綠）",
        oi_root=ctx.oi_root or root,
    )
    kv: dict[str, object] = {"oi": oi or "none", "ci": "unreadable"}
    if err:
        kv["oi_error"] = err
        outcome.trace(home, ev="ci_open_failed", sha=sha, rc=err, verdict="ci_pending")
    return Settled("ci_pending", outcome.line("PUSH", "ci_pending", **kv), "unreadable")


def _tracked_ids(oi_root: Path, sha: str, branch: str) -> list[str]:
    """該 `(sha, branch)` 已有的未結 ci 項 id（讀 `openitems list --json`；讀不到 ⇒ 空）。"""
    rc, out = _run_openitems(oi_root, ["list", "--json"])
    body = out[: out.rfind("OPENITEMS_LIST")] if "OPENITEMS_LIST" in out else out
    try:
        rows = json.loads(body) if rc == 0 else []
    except ValueError:
        return []
    ids = []
    for row in rows if isinstance(rows, list) else []:
        chk = row.get("check") if isinstance(row, dict) else None
        if (
            isinstance(chk, dict)
            and chk.get("ci") == sha
            and (chk.get("branch") or "main") == branch
            and row.get("state") not in ("closed", "retired")
        ):
            ids.append(str(row.get("id")))
    return ids


def track_unwatched(
    root: Path, sha: str, *, home: Path | None, ctx: CiContext | None = None,
    nap: Callable[[float], object] = time.sleep,
) -> Settled:
    """`push --no-wait`（REQ-AP-CI-38）：不等 CI，但仍立 pending 的 CI 項交驅動器。看到第一批 run
    後再查一次取聯集（登記有先後）；始終查不到 ⇒ 立 work 項。"""
    ctx = ctx or CiContext()
    lister = ctx.workflows_fn or list_workflows
    flows: list[str] = []
    for attempt in range(NO_WAIT_TRIES):
        seen = lister(root, sha)
        settled = bool(flows)
        flows = list(dict.fromkeys([*flows, *seen]))
        if settled or attempt == NO_WAIT_TRIES - 1:
            break
        nap(NO_WAIT_NAP_SEC)
    return _open_pending(sha, CiOutcome(2), flows, "no_wait", home, ctx, root)


def advise(root: Path, sha: str, branch: str, report: Path, *, oi_root: Path | None = None) -> str:
    """pre-push advisory 的立案半邊（REQ-AP-CI-02；裸 `git push` 的覆蓋）：該 SHA 紅且尚無 ci 項 ⇒
    開項（冪等）；回要印給人看的一行。永不丟例外、不擋推送（呼叫端 rc 不受影響）。"""
    try:
        failures = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        failures = None
    target = oi_root or root
    known = _tracked_ids(target, sha, branch)
    if known:
        return f"CI 紅（{branch} {sha[:12]}）已有 CI 項 {'、'.join(known)}，不重開"
    ctx = CiContext(oi_root=target, branch=branch)
    settled = _on_red(sha, CiOutcome(1, {}, failures), None, ctx, root)
    return f"CI 紅（{branch} {sha[:12]}）已補立案：{settled.line}"


def settle(
    root: Path, sha: str, o: CiOutcome, *, home: Path | None, ctx: CiContext | None = None
) -> Settled:
    """依 `ci_wait` 結果收尾：綠＝掃一次已綠 CI 項、紅／未完成／查不到＝立案並回對應末行。"""
    ctx = ctx or CiContext()
    if o.rc == 0:
        rc, _ = _run_openitems(ctx.oi_root or root, ["sweep-ci"])
        if rc != 0:
            outcome.trace(home, ev="ci_sweep_failed", sha=sha, rc=rc)
        return Settled("ok", "", "pass")
    if o.rc == 1:
        return _on_red(sha, o, home, ctx, root)
    if o.rc == 2:
        return _on_pending(sha, o, home, ctx, root)
    return _on_unreadable(sha, o, home, ctx, root)
