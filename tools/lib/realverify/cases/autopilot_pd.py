# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-PD01～03／07（TCS-Autopilot §10.3／§10.6；REQ-AP-CI-10／11／14；OI-20261210-023）。

PD01～03 是**真 `git push`**（拋棄式 bare remote、真 pre-push、真慢層）；整合層沒有「只跑某一條 leg」
的測試縫，慢層照實跑（唯一沿用的既有縫＝AutoClaude 子 hook 的 `AUTOCLAUDE_PUSH_PYTEST_ARGS`）。
clone 的基準＝本機 `main`（合入閘驗過的樹；分支上尚未重釘行數基線的新檔會讓根層全套紅）。
PD07 是真 `gh` 唯讀。各腿的容器案例（PD04～06）在 `autopilot_pd_legs.py`。
判決是純函式（`judge_*`，三態 pass／fail／env），單元層以假資料驗。
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .autopilot_pd_lib import Box, git, reverse_hunks, run
from .wp_pp1 import git_bash

SIDEEFFECT = "tools/lib/realverify/cases/sideeffect_lib.py"
FIX_SHA = "41a31a87"  # sideeffect_lib 的 sys.path 解析修復（其前＝ba95b9fb 範圍的紅版本）
SH_PROBE = "tools/install_mac_nightly.sh"  # macOS 專屬腳本（`**/*.sh` 只在 macos-compat-ci）
AC_PYTEST_ARGS = "tests/test_evaluator.py -q"  # AutoClaude 子 hook 的既有縮限縫（PD01 才會觸發那條 leg）
PUSH_TIMEOUT = 5400
#: clone 的基準：合入閘驗過的樹。main 本身紅（合入中途）時 PD01 放行面必紅，可在驅動端改指已驗候選。
BASE_REF = "refs/heads/main"

#: 每個 push 案例的期望：(應被擋?, 輸出必含)
EXPECT = {
    "pd01_bad": (True, ("執行 AISDLC_SDD pre-push", "test_no_unresolvable_sys_path_inserts")),
    "pd01_good": (False, ("執行 AISDLC_SDD pre-push", "本次 push 觸發的所有 leg 皆通過")),
    "pd02": (True, ("❌ shellcheck 棘輪未通過", "SC2034")),
    "pd03": (False, ("⚠ 本機未覆蓋：", "本次 push 觸發的所有 leg 皆通過")),
}


def judge_push(kind: str, rc: int, output: str, ref_before: str, ref_after: str, tip: str) -> tuple[str, str]:
    """回 `(pass|fail|env, 說明)`。純函式。`ref_*`＝bare remote 上該分支推送前後的提交。"""
    blocked, needles = EXPECT[kind]
    if "找不到 repo 根層 .venv" in output or "找不到 ruff" in output:
        return "env", "clone 內找不到直譯器／ruff（.venv 連結沒接上）"
    if blocked and (rc == 0 or ref_after != ref_before):
        return "fail", f"應被 pre-push 擋下卻放行了（rc={rc}，遠端 {ref_before[:8]}→{ref_after[:8]}）"
    if not blocked and (rc != 0 or ref_after != tip):
        return "fail", f"應放行卻被擋（rc={rc}，遠端停在 {ref_after[:8]}，候選 {tip[:8]}）"
    missing = [n for n in needles if n not in output]
    if missing:
        return "fail", f"輸出缺 {missing}"
    if kind == "pd03":
        line = next(x for x in output.splitlines() if "⚠ 本機未覆蓋：" in x)
        if "macos-compat-ci/" not in line:
            return "fail", f"未覆蓋行沒有 macOS 單位：{line}"
    return "pass", f"rc={rc} 遠端 {ref_before[:8]}→{ref_after[:8]}"


def judge_rate(rc: int, output: str, board_jobs: int | None) -> tuple[str, str]:
    """PD07：`CI_PD` 行兩個量都有值，且三桶合計等於看板現值的紅 job 數。"""
    if rc == 3 or board_jobs is None:
        return "env", f"gh／看板讀不到（rc={rc}）"
    m = re.search(r"^CI_PD m_pd1=(\d+) m_pd2=(\d+) unknown=(\d+) days=(\d+)$", output, re.M)
    if not m:
        return "fail", "沒有 CI_PD 行（或量缺值）"
    total = sum(int(m.group(i)) for i in (1, 2, 3))
    if total != board_jobs:
        return "fail", f"三桶合計 {total} ≠ 看板現值的紅 job 數 {board_jobs}"
    # 窗內零紅是我們要的狀態，不能因此判環境缺件；但只驗到「歸零對得上」，要在證據裡講明
    weak = "；窗內沒有紅，對數字沒有鑑別力（鑑別力由 judge_rate 的單元測試負責）" if board_jobs == 0 else ""
    return "pass", f"{m.group(0)}（看板現值紅 job {board_jobs}{weak}）"


class _Push:
    """一個 bare remote＋一份接了載具的 clone；`push(kind, seed, tip)` 走真 `git push`。"""

    def __init__(self, ctx: CaseContext) -> None:
        if git_bash() is None:
            raise EnvMissing("找不到 Git Bash（pre-push 是 bash 腳本）")
        self.ctx = ctx
        self.box = Box()
        main = run(["git", "-C", str(REPO), "rev-parse", "--verify", f"{BASE_REF}^{{commit}}"])
        if main.returncode != 0:
            raise EnvMissing(f"本機沒有 {BASE_REF} 可當基準")
        self.base = main.stdout.strip()
        self.clone = self.box.clone(self.base, venv=True)

    def push(self, kind: str, seed: str, tip: str) -> None:
        remote = self.box.root / f"{kind}.git"
        git(self.box.root, "init", "-q", "--bare", str(remote))
        git(remote, "fetch", "-q", str(self.clone), f"{seed}:refs/heads/main")  # 播種：fetch 不觸發 hook
        git(self.clone, "config", "core.hooksPath", "tools/git-hooks")
        env = self.box.carrier_env(self.clone)
        env["AUTOCLAUDE_PUSH_PYTEST_ARGS"] = AC_PYTEST_ARGS
        t0 = time.monotonic()
        r = run(["git", "-C", str(self.clone), "push", remote.as_posix(), f"{tip}:refs/heads/main"], env=env, timeout=PUSH_TIMEOUT)
        out = (r.stdout or "") + (r.stderr or "")
        log = Path(self.box.root) / f"{kind}.log"
        log.write_text(out, encoding="utf-8")
        after = git(remote, "rev-parse", "refs/heads/main")
        verdict, why = judge_push(kind, r.returncode, out, seed, after, tip)
        self.ctx.evidence(f"{kind}: {verdict} {why} wall={time.monotonic() - t0:.0f}s")
        for line in [x for x in out.splitlines() if "❌" in x or "本機未覆蓋" in x or "CI 對應" in x][:8]:
            self.ctx.evidence(f"  {line.strip()[:240]}")
        if verdict == "env":
            raise EnvMissing(why)
        self.ctx.check(verdict == "pass", f"{kind}: {why}\n{out[-2500:]}")

    def close(self) -> None:
        self.box.close()


@case("RV-AP-PD01", "autopilot-pd", refs=("E2E-PD-1", "REQ-AP-CI-10"))
def pd01_leg_derivation(ctx: CaseContext) -> None:
    """E2E-PD-1：`sideeffect_lib.py` 的修復前版本 ⇒ SDD 全套啟動並紅、push 被擋；修好版放行。"""
    w = _Push(ctx)
    try:
        reverse_hunks(w.clone, FIX_SHA, (SIDEEFFECT,))
        bad = w.box.commit(w.clone, "rv-pd01: sideeffect_lib back to pre-fix")
        w.push("pd01_bad", w.base, bad)
        git(w.clone, "checkout", "-q", w.base, "--", SIDEEFFECT)
        good = w.box.commit(w.clone, "rv-pd01: sideeffect_lib fixed again")
        w.push("pd01_good", bad, good)  # 遠端停在壞版，推修好版＝真實修復情境（變更集仍是那一檔）
    finally:
        w.close()


@case("RV-AP-PD02", "autopilot-pd", refs=("E2E-PD-2", "REQ-AP-CI-10"))
def pd02_shellcheck_leg(ctx: CaseContext) -> None:
    """E2E-PD-2：植入一支違反基線的 `.sh` 改動 ⇒ pre-push 紅於 shellcheck leg。"""
    w = _Push(ctx)
    try:
        sh = w.clone / SH_PROBE
        sh.write_bytes(sh.read_bytes() + b"\npd02_probe_unused=1\n")
        tip = w.box.commit(w.clone, "rv-pd02: shellcheck violation")
        w.push("pd02", w.base, tip)
    finally:
        w.close()


@case("RV-AP-PD03", "autopilot-pd", refs=("E2E-PD-3", "REQ-AP-CI-11"))
def pd03_uncovered_is_said_out_loud(ctx: CaseContext) -> None:
    """E2E-PD-3：只碰 macOS 專屬腳本 ⇒ 出聲「本機未覆蓋」含 macOS 單位、rc 0 放行。"""
    w = _Push(ctx)
    try:
        sh = w.clone / SH_PROBE
        sh.write_bytes(sh.read_bytes() + b"\n# rv-pd03 probe\n")
        tip = w.box.commit(w.clone, "rv-pd03: macos-only script comment")
        w.push("pd03", w.base, tip)
    finally:
        w.close()


def _board_red_jobs() -> int | None:
    """看板現值裡 14 天窗內 main 推送紅的 job 數（獨立於 `--board-rate` 的分桶重算）。"""
    from datetime import datetime, timedelta  # noqa: PLC0415

    from lib.ciwait import board, ghio  # noqa: PLC0415
    from lib.ciwait.model import ReadError  # noqa: PLC0415

    try:
        state = board.load(ghio.default_runner)
    except ReadError:
        return None
    if state is None:
        return None
    since = datetime.now().astimezone() - timedelta(days=14)
    return sum(len(i.evidence.failed_jobs) for i in state.items
               if i.run.branch == "main" and i.run.event == "push" and i.run.created_at >= since
               and i.run.conclusion in ("failure", "timed_out"))


@case("RV-AP-PD07", "autopilot-pd", refs=("E2E-PD-7", "REQ-AP-CI-14"))
def pd07_board_rate_measures(ctx: CaseContext) -> None:
    """E2E-PD-7：真 gh `ci_wait.py --board-rate` 的 `CI_PD` 兩量都有值且與看板現值對得上。"""
    if run(["gh", "auth", "status"], timeout=60).returncode != 0:
        raise EnvMissing("gh 未登入")
    r = run([sys.executable, str(REPO / "tools" / "ci_wait.py"), "--board-rate"], cwd=REPO, timeout=600)
    verdict, why = judge_rate(r.returncode, r.stdout, _board_red_jobs())
    ctx.evidence(f"rc={r.returncode} {why}")
    if verdict == "env":
        raise EnvMissing(why)
    ctx.check(verdict == "pass", f"{why}\n{r.stdout[-1500:]}")


FRESHNESS_SOURCES = ("tools/git-hooks/pre-push", "tools/lib/autopilot/cimap.py", "tools/lib/autopilot/cimap_table.py",
                     "tools/ci_wait.py")
