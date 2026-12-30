"""CI 結構變更預跑閘（APD §21.14 斷點⑨；REQ-AP-CI-23；OI-20261217-031）。

WHY（暴露證據）：2026-12-17 OI-016 把 `macos-unittests-census` 由 macOS 搬到 ubuntu，本機全套與
`autopilot merge` 的 Linux 容器腿都綠，但「彙總跑 ubuntu、分片跑 macOS」這個組合**只存在於 GitHub**
——c6aade97、63cb10b1 兩支 macos-compat-ci 第一次真跑就在 main 上紅（M6 live 47 vs 落款 83）。
本機任何一層結構上都驗不到 workflow 本身的變更；唯一能驗它的是 GitHub。故：待合入差異觸及
「CI 結構面」（`SURFACE`，判準只住本檔）⇒ 先把候選提交推到暫存分支 `ci-preflight/<sha12>`，以
`tools/ci_wait.py` 等受影響 workflow 全綠才准快轉 main；紅＝`MERGE_VERDICT=red legs=ci_preflight`
附失敗明細。另一個觸發＝修紅（§21.12 十一）：候選帶 `CI-Fix: #<Issue>` 時，不論改了什麼都要跑到
當初紅的那幾支 workflow；推送觸發不到的（排程才跑、路徑不符、不聽預跑分支）改用 `gh workflow run
--ref <暫存分支>` 派。容量紅由本閘自己每 15 分重跑／改派（`ci_wait --once`，看板守護只當後備）；
結束一律刪暫存分支。

推送從 merge 的載具 clone 發出（clone 不繼承主樹本機設定 `core.hooksPath`——候選全套剛在同一個
clone、同一個 tip 跑完，不重跑第二次；本檔不帶任何跳過 hook 的旗標）。所有外部動作經 `Backend`
注入，測試以假 gh／假 git 執行，不對真 GitHub 推送或觸發。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from lib import temp_roots

from . import cimap

BRANCH_PREFIX = "ci-preflight/"
#: workflow `on.push.branches` 必須同時涵蓋 main 與本 glob（`test_autopilot_cipreflight` 鎖）。
BRANCH_GLOB = "ci-preflight/**"
WAIT_TIMEOUT_MIN = 90  # 單次阻塞等待（macOS 排隊＋分片＋彙總實測 40～70 分）
HORIZON_MIN = 240  # 含容量退避的總時限；逾時＝capacity（擋 ff，不放行）
BACKOFF_POLL_MIN = 15  # 容量紅後每隔幾分鐘跑一次 `ci_wait --once`（到點重跑／改派）
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TOOLS = Path(__file__).resolve().parents[2]
VERDICT_PREFIX = "CI_WAIT_VERDICT="
CAPACITY_REASONS = ("cloud_capacity_exhausted",)
#: 剛推的分支 GitHub 可能還查不到 ref：派發失敗隔幾秒再試，共試幾次。
DISPATCH_TRIES, DISPATCH_GAP_SEC = 3, 20
PUSH_TIMEOUT = 600


@dataclass(frozen=True)
class SurfaceRule:
    """CI 結構面一條：`glob` 命中且（`keywords` 空，或差異行／hunk 函式脈絡命中 `keywords`）。"""

    glob: str
    keywords: str = ""
    why: str = ""


#: CI 結構面（單一家）。改這張表＝改閘門範圍，`test_autopilot_cipreflight.SurfaceLockTest` 鎖住
#: 必備列；新增 workflow 相關的判準檔時補一列並寫 WHY。
SURFACE: tuple[SurfaceRule, ...] = (
    SurfaceRule(".github/workflows/**", why="workflow 本身：runner、needs、矩陣、觸發條件"),
    SurfaceRule("tools/shard_census.py", why="分片彙總入口（OI-016 ⑧ 的執行點）"),
    SurfaceRule("tools/lib/suite_shard.py", why="分片切分與紀錄合併（platform 欄）"),
    SurfaceRule("tools/lib/skip_profile_key.py", why="skip 普查剖面鍵（平台身分）"),
    SurfaceRule("tools/run_root_unittests.py", r"(?i)shard|census|profile|sys\.platform",
                why="只有剖面／分片段：skip_census_profile、report_skip_census、分片參數"),
)


@dataclass
class PreflightResult:
    """`state`：skip｜green｜red｜capacity｜error；`blocks` 為真 ⇒ merge 回 red、不 ff。"""

    state: str
    reason: str = ""
    branch: str = ""
    workflows: tuple[str, ...] = ()
    detail: list[str] = field(default_factory=list)

    @property
    def blocks(self) -> bool:
        return self.state in ("red", "capacity", "error")

    def fields(self) -> dict[str, object]:
        out: dict[str, object] = {"ci_preflight": self.state}
        if self.reason:
            out["ci_preflight_reason"] = self.reason
        if self.branch:
            out["ci_preflight_branch"] = self.branch
        return out


@dataclass
class CiResult:
    rc: int
    tokens: dict[str, str] = field(default_factory=dict)
    failures: dict | None = None

    @property
    def capacity(self) -> bool:
        return self.rc == 1 and (self.tokens.get("reason") in CAPACITY_REASONS
                                 or self.tokens.get("category") == "cloud-capacity")


def _rule_hit(rule: SurfaceRule, path: str, diff_of: Callable[[str], str]) -> bool:
    if not cimap.glob_regex(rule.glob).match(path):
        return False
    if not rule.keywords:
        return True
    pat = re.compile(rule.keywords)
    for ln in diff_of(path).splitlines():
        body = ln.split("@@", 2)[-1] if ln.startswith("@@") else (
            ln[1:] if ln[:1] in "+-" and not ln.startswith(("+++", "---")) else "")
        if body and pat.search(body):
            return True
    return False


def surface_hits(files: Iterable[str], diff_of: Callable[[str], str]) -> list[str]:
    """純函式（`diff_of(path)`＝該檔 `git diff -U0` 文字）：觸及 CI 結構面的路徑（保序去重）。"""
    out: list[str] = []
    for f in files:
        if f not in out and any(_rule_hit(r, f, diff_of) for r in SURFACE):
            out.append(f)
    return out


def _workflow_docs(root: Path) -> dict[str, dict]:
    import yaml  # noqa: PLC0415

    docs: dict[str, dict] = {}
    for f in sorted((root / ".github" / "workflows").glob("*.yml")):
        doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            docs[f.stem] = doc
    return docs


def _on(doc: dict) -> object:
    return doc["on"] if "on" in doc else doc.get(True)


def dispatchable(doc: dict) -> bool:
    on = _on(doc)
    return on == "workflow_dispatch" or (isinstance(on, list | dict) and "workflow_dispatch" in on)


def push_branches(doc: dict) -> list[str] | None:
    """`on.push.branches`；無 push 觸發回 None，無 branches 篩選回 `[]`（＝所有分支）。"""
    has, cfg = cimap._push_cfg(_on(doc))
    if not has:
        return None
    raw = cfg.get("branches")
    return [str(b) for b in raw] if raw else []


def preflight_workflows(root: Path, files: list[str]) -> tuple[list[str], list[str]]:
    """候選樹的 workflow：(此差異推上 main 會觸發者的 `name:`, 其中在暫存分支不會觸發者)。
    觸發判準沿用 `cimap`（paths 篩選、job `if:`），不另寫第二套。"""
    stems = sorted({u.workflow for u in cimap.ci_units(root) if cimap.triggered(u, files)})
    docs = _workflow_docs(root)
    names, blind = [], []
    for stem in stems:
        doc = docs.get(stem, {})
        name = str(doc.get("name") or stem)
        names.append(name)
        br = push_branches(doc)
        if br is None or (br and not cimap.path_matches(br, f"{BRANCH_PREFIX}x")):
            blind.append(name)
    return names, blind


def fix_plan(root: Path, must: Iterable[str],
             pushed: Iterable[str]) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """修紅要跑到的 workflow：`(要等的 name:, 要另外派的 (檔名, only 輸入), 跑不到的原因)`。
    `must` 每項是 `<檔>[@dispatch[:nightly]]`；`pushed`＝推送就會觸發的 `name:`，已涵蓋的不重派。
    `:nightly`＝紅的只有夜間工作，手動派帶 `only=nightly`（不重跑推送已經在跑的那幾個）。"""
    docs = _workflow_docs(root)
    names, send, why = [], [], []
    for item in must:
        file, _at, mark = item.partition("@")
        doc = docs.get(file.removesuffix(".yml"))
        if doc is None:
            why.append(f"{file} 不在候選樹裡：紅掉的 job 沒有地方可以跑綠")
            continue
        name = str(doc.get("name") or file.removesuffix(".yml"))
        names.append(name)
        if name in pushed and not mark:
            continue
        if dispatchable(doc):
            send.append((file, "nightly" if mark.endswith(":nightly") else ""))
        else:
            why.append(f"{file} 沒有 workflow_dispatch：預跑分支上叫不動它")
    return names, send, why


# ---------------------------------------------------------------- 外部動作（可注入）
def _dispatch(main: Path, file: str, branch: str, only: str = "") -> tuple[int, str]:
    argv = ["gh", "workflow", "run", file, "--ref", branch,
            *(["-f", f"only={only}"] if only else [])]
    try:
        p = subprocess.run(argv, cwd=main, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120, creationflags=_NOWIN, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def _git(cwd: Path, *args: str, timeout: int = 600) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=_NOWIN, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def _ci_wait(main: Path, args: list[str], emit: Callable[[str], object]) -> CiResult:
    work = Path(tempfile.mkdtemp(prefix="ap_ci_preflight_", dir=temp_roots.configured_tmp_root()))
    report = work / "failures.json"
    argv = [sys.executable, str(_TOOLS / "ci_wait.py"), *args, "--failures-json", str(report)]
    lines: list[str] = []
    try:
        with subprocess.Popen(argv, cwd=main, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace",
                              creationflags=_NOWIN) as proc:
            for ln in proc.stdout or []:
                emit(ln.rstrip("\n"))
                lines.append(ln.rstrip("\n"))
            rc = proc.wait()
        failures = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    except (OSError, ValueError):
        rc, failures = 3, None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return CiResult(rc, parse_verdict(lines), failures)


def parse_verdict(lines: Iterable[str]) -> dict[str, str]:
    for ln in reversed(list(lines)):
        if ln.startswith(VERDICT_PREFIX):
            parts = ln.split()
            out = {"verdict": parts[0][len(VERDICT_PREFIX):]}
            out.update(p.split("=", 1) for p in parts[1:] if "=" in p)
            return out
    return {}


@dataclass
class Backend:
    """外部動作縫；預設＝真 git／真 `tools/ci_wait.py`。測試換成假的，絕不碰真 GitHub。"""

    git: Callable[..., tuple[int, str]] = _git
    dispatch: Callable[..., tuple[int, str]] = _dispatch
    ci_wait: Callable[[Path, list[str], Callable[[str], object]], CiResult] = _ci_wait
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic


def _wf_args(names: list[str]) -> list[str]:
    return [a for n in names for a in ("--workflow", n)]


def _detail(res: CiResult) -> list[str]:
    """失敗明細：workflow／run／job／失敗測試＋讀 log 的指令（`--failures-json` schema v1）。"""
    out = []
    for w in (res.failures or {}).get("workflows") or []:
        if not isinstance(w, dict):
            continue
        out.append(f"預跑紅：{w.get('name')} run={w.get('run_id')} "
                   f"category={w.get('category')}（gh run view {w.get('run_id')} --log-failed）")
        for j in w.get("jobs") or []:
            tests = ";".join((j.get("failed_tests") or [])[:5]) or "none"
            out.append(f"  job={j.get('name')} {j.get('conclusion')} failed_tests={tests}")
    tok = " ".join(f"{k}={v}" for k, v in res.tokens.items())
    return out or [f"預跑未綠：{tok or f'rc={res.rc}'}"]


def _settle(sha: str, names: list[str], main: Path, be: Backend,
            emit: Callable[[str], object]) -> tuple[str, str, CiResult]:
    """阻塞等待；純容量紅改走 `--once`（到點重跑／改派）直到綠／總時限。有真紅、或外部服務錯誤的
    重跑次數用完，立刻判紅：續等只會占著合入鎖（最長 4 小時），外部那幾支由看板接著重跑。"""
    deadline = be.clock() + HORIZON_MIN * 60
    base = ["--commit", sha, *_wf_args(names)]
    res = be.ci_wait(main, [*base, "--timeout-min", str(WAIT_TIMEOUT_MIN)], emit)
    while True:
        if res.rc == 0:
            return "green", "", res
        if not res.capacity:
            reason = {2: "ci_preflight_timeout", 3: "ci_preflight_no_runs"}.get(res.rc, "")
            return ("error" if reason else "red"), reason or "ci_preflight_red", res
        if be.clock() >= deadline:
            return "capacity", "ci_preflight_capacity", res
        be.sleep(BACKOFF_POLL_MIN * 60)
        nxt = be.ci_wait(main, [*base, "--once"], emit)
        if nxt.rc == 2:  # 剛重跑／改派（或別人先動了）⇒ 回阻塞等待
            nxt = be.ci_wait(main, [*base, "--timeout-min", str(WAIT_TIMEOUT_MIN)], emit)
        res = nxt


def _send(files: list[tuple[str, str]], branch: str, main: Path, be: Backend) -> str:
    """逐支派發；回失敗原因（空＝都派出去了）。"""
    for file, only in files:
        for left in range(DISPATCH_TRIES - 1, -1, -1):
            rc, out = be.dispatch(main, file, branch, *([only] if only else []))
            if rc == 0:
                break
            if not left:
                return f"{file}：{out[-300:]}"
            be.sleep(DISPATCH_GAP_SEC)
    return ""


def run(clone: Path, head: str, new_tip: str, *, main: Path, backend: Backend | None = None,
        emit: Callable[[str], object] = print, must: tuple[str, ...] = (),
        push_timeout: int = PUSH_TIMEOUT) -> PreflightResult:
    """merge 步驟 5.7：`(clone, head, new_tip)` 與 Linux 腿同簽名（CLI 以 partial 綁 `main`）。
    `must`＝修紅宣告要驗的 workflow（`redgate.fix_targets`）；非空時不論有沒有觸及結構面都預跑。"""
    be = backend or Backend()
    rc, out = be.git(clone, "-c", "core.quotepath=false", "diff", "--name-only", "--no-renames",
                     head, new_tip)
    if rc != 0:
        return PreflightResult("error", "ci_preflight_diff_failed", detail=[out[-300:]])
    files = [f for f in out.splitlines() if f.strip()]
    hits = surface_hits(files, lambda p: be.git(clone, "diff", "-U0", head, new_tip, "--", p)[1])
    if not hits and not must:
        return PreflightResult("skip", "no_ci_structure_change")
    try:
        names, blind = preflight_workflows(clone, files)
        extra, send, why = fix_plan(clone, must, [n for n in names if n not in blind])
    except Exception as exc:  # noqa: BLE001 — workflow 讀不到＝不猜，擋
        return PreflightResult("error", "workflow_unreadable", detail=[repr(exc)[:300]])
    if why:
        return PreflightResult("error", "fix_workflow_unreachable", workflows=tuple(extra),
                               detail=why)
    if not hits:  # 只為修紅而跑：不聽預跑分支的那幾支由 `send` 派，其餘不擋
        names, blind = [n for n in names if n not in blind], []
    names = list(dict.fromkeys([*names, *extra]))
    if blind := [n for n in blind if n not in extra]:
        why = [f"{n} 的 on.push.branches 未含 {BRANCH_GLOB}" for n in blind]
        return PreflightResult("error", "workflow_not_preflightable", workflows=tuple(names),
                               detail=why)
    if not names:
        return PreflightResult("skip", "no_workflow_triggered", detail=hits)
    branch = f"{BRANCH_PREFIX}{new_tip[:12]}"
    rc, url = be.git(main, "remote", "get-url", "origin")
    if rc != 0 or not url:
        return PreflightResult("error", "no_origin", branch, tuple(names), [url[-300:]])
    rc, out = be.git(clone, "push", url, f"{new_tip}:refs/heads/{branch}", timeout=push_timeout)
    if rc != 0:
        return PreflightResult("error", "ci_preflight_push_failed", branch, tuple(names),
                               [out[-300:]])
    try:
        be.git(main, "fetch", "-q", str(clone), new_tip)  # ci_wait 在主樹解 SHA
        because = f"觸及 CI 結構面：{', '.join(hits)}" if hits else "修紅的提交要先轉綠"
        emit(f"[ci-preflight] {branch} {because}；等 {', '.join(names)}"
             + (f"（另派 {', '.join(f for f, _only in send)}）" if send else ""))
        if why := _send(send, branch, main, be):
            state, reason, res = "error", "ci_preflight_dispatch_failed", CiResult(3)
        else:
            state, reason, res = _settle(new_tip, names, main, be, emit)
    finally:
        be.git(clone, "push", url, "--delete", f"refs/heads/{branch}")
        # 暫存分支上的非綠 run：歸缺陷群、不刪（刪除須掌舵者開政策，REQ-AP-CI-45）。失敗留在看板
        be.ci_wait(main, ["--board-retire", branch], emit)
    detail = [] if state == "green" else [why] if why else _detail(res)
    return PreflightResult(state, "" if state == "green" else reason, branch, tuple(names), detail)
