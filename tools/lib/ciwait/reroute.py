"""macOS 容量改道（REQ-AP-CI-25；APD §21.14 斷點⑫；OI-20261218-001）。

WHY（暴露證據）：2026-12-17 main 11755c0b 的 macos-compat-ci run 50100418765 **連續兩個 attempt**
都是 smoke＋3 分片 `cancelled steps=0`，annotation 原文「The job was not acquired by Runner of
type hosted even after multiple attempts」「Due to capacity constraints, jobs targeting macOS arm64
runners may experience longer queue times.」——缺的是 **arm64**（`macos-latest`）容量。
§21.13 的退避只會在同一個缺容量的 runner 標籤上一直排隊；GitHub 同時提供 Intel 標籤
（`macos-15-intel`，docs「GitHub-hosted runners」表列 x64；2026-12-18 查證），換標籤才是
「拿得到機器」的另一條路。

規則（數字只住本檔）：
- 只對 `ROUTES` 內的 workflow；該 run **最新 attempt 往回連續 `REROUTE_AFTER` 個 attempt** 皆為
  容量取消（判準仍是 `capacity.judge_run`，逐 attempt 讀 GitHub 事實，不靠本機痕跡；人手 rerun
  也算）。
- 只改道**分支頂端**的 SHA（`workflow_dispatch` 只能指 ref；非頂端的舊紅由後代 run 接手，稽核
  記 `superseded`）。改道＝`gh workflow run <檔> --ref <分支> -f <輸入>=<Intel 標籤>`；同
  (SHA, workflow) 只改道一次（痕跡 `ci_reroute_dispatch`，跨行程）。
- 改道後的 run 仍由同一 workflow 的彙總 job 判；平台鍵取自分片紀錄（`suite_shard` 的 `platform`
  欄＝`darwin`，Intel 與 arm64 同鍵），不因換機型改變 skip 普查口徑。
`gh workflow run` 指令只住本檔；`gh run rerun` 仍只住 `capacity.rerun_failed`。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from . import capacity
from .ghio import Runner, gh_json, run_key


@dataclass(frozen=True)
class Route:
    file: str  # .github/workflows/ 下的檔名
    input: str  # workflow_dispatch 輸入名（workflow 內 runs-on 以它決定標籤）
    label: str  # 改道標籤


#: 可改道的 workflow（名 → Route）。`test_ciwait_redaudit.RerouteWorkflowLockTest` 鎖住：檔內
#: `workflow_dispatch.inputs.<input>` 的 options 含 `label`，且 macOS job 的 runs-on 讀這個輸入。
ROUTES: dict[str, Route] = {
    "macos-compat-ci": Route("macos-compat-ci.yml", "macos_runner", "macos-15-intel"),
}
#: 連續幾個 attempt 容量取消才改道。WHY：＝`capacity.QUEUE_RERUN_MAX`——即時兩輪重跑都在同一標籤
#: 拿不到機器，再排同一個標籤的期望值最低；比它小會把一次性的排隊抖動也改道。
REROUTE_AFTER = capacity.QUEUE_RERUN_MAX
EVENT_REROUTE = capacity.EVENT_REROUTE


def capacity_streak(r: dict, run: Runner, limit: int = REROUTE_AFTER) -> int:
    """最新 attempt 已知是容量取消（呼叫端判過）；往回數連續容量取消的 attempt 數（上限 limit）。"""
    _rid, att = run_key(r)
    n = 1
    for a in range(att - 1, max(0, att - limit), -1):
        if capacity.judge_run({**r, "attempt": a}, run) is None:
            break
        n += 1
    return n


def branch_tip(branch: str, run: Runner) -> str:
    """唯讀：分支頂端 SHA（讀不到回空字串＝不改道）。"""
    data = gh_json(["gh", "api", f"repos/{{owner}}/{{repo}}/branches/{branch}"], run)
    commit = data.get("commit") if isinstance(data, dict) else None
    return str(commit.get("sha") or "") if isinstance(commit, dict) else ""


def already(rows: list[dict], sha: str, workflow: str) -> bool:
    return any(x.get("event") == EVENT_REROUTE and x.get("sha") == sha
               and x.get("workflow") == workflow for x in rows)


def consider(r: dict, workflow: str, sha: str, *, run: Runner, ledger: capacity.RerunLedger,
             now: Callable[[], datetime], dry_run: bool = False, branch: str = "main") -> str:
    """容量紅 run 該不該改道；回動作：`reroute-dispatch`｜`would-reroute`｜`reroute-failed`｜
    空字串（不改道，呼叫端照原路重跑／退避）。分支取該 run 自己的 `headBranch`（預跑分支
    `ci-preflight/*` 的容量紅要改道到它自己；run 51241091714），沒有這欄才用 `branch`。"""
    branch = str(r.get("headBranch") or branch)
    route = ROUTES.get(workflow)
    if route is None or already(ledger.all_rows(), sha, workflow):
        return ""
    if capacity_streak(r, run) < REROUTE_AFTER or branch_tip(branch, run) != sha:
        return ""
    if dry_run:
        return "would-reroute"
    argv = ["gh", "workflow", "run", route.file, "--ref", branch,
            "-f", f"{route.input}={route.label}"]
    try:
        rc = run(argv)[0]
    except (OSError, subprocess.SubprocessError):
        rc = 1
    if rc != 0:
        return "reroute-failed"
    rid, att = run_key(r)
    ledger.record({"event": EVENT_REROUTE, "run": rid, "attempt": att, "workflow": workflow,
                   "sha": sha, "label": route.label,
                   "at": now().astimezone(UTC).isoformat(timespec="seconds")})
    return "reroute-dispatch"
