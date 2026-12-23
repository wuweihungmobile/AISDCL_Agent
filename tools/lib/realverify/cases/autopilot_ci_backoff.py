# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI19／CI20（TCS-Autopilot §9.10：E2E-CI-19／20；REQ-AP-CI-19／20；OI-20261217-029）。

載具：**真 `tools/ci_wait.py` 行程**（真 argparse、真 `ghio.default_runner`、真痕跡檔讀寫），只有
`gh`／`git fetch`／`git merge-base` 經 sitecustomize 換成重放（run 50012001015 的容量取消形態：零步驟
cancelled、runner 未指派、annotation 命中 `not acquired by Runner`）。**不對真 GitHub 發任何 rerun**。
痕跡目錄（`AUTOSDD_TRACE_DIR`）預種「即時兩輪已用完」的 `ci_rerun` 列，驗即時上限後的退避行為。
收尾：刪暫存目錄。E2E-CI-21（watch `ci_red`）的真行程載具＝`tools/tests/test_sessionctl_watch.py::CiRedCliTest`。
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lib import link_safe_remove

from ..sandbox import REPO
from . import CaseContext, case

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_ID = 50012001015
_SITE = r'''
import json, os, subprocess
_real = subprocess.run


def _done(argv, out="", rc=0):
    return subprocess.CompletedProcess(argv, rc, out, "")


def _fake(argv, *a, **kw):
    if not (isinstance(argv, list) and argv):
        return _real(argv, *a, **kw)
    if argv[0] == "git" and argv[1:2] in (["fetch"], ["merge-base"]):
        return _done(argv)
    if argv[0] != "gh":
        return _real(argv, *a, **kw)
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as fh:
        fh.write(" ".join(argv) + "\n")
    rid, sha = int(os.environ["FAKE_RUN"]), os.environ["FAKE_SHA"]
    row = {"databaseId": rid, "workflowName": "macos-compat-ci", "status": "completed",
           "conclusion": "failure", "headSha": sha, "headBranch": "main", "attempt": 3,
           "createdAt": os.environ["FAKE_CREATED"], "updatedAt": os.environ["FAKE_CREATED"]}
    if argv[1:3] == ["run", "list"]:
        return _done(argv, json.dumps([row]))
    if argv[1:3] == ["run", "rerun"]:
        return _done(argv)
    if argv[1] == "api" and argv[2].endswith("/annotations"):
        return _done(argv, json.dumps([{"message": "The job was not acquired by Runner of type hosted"}]))
    if argv[1] == "api" and "/jobs" in argv[2]:
        job = {"id": 7, "name": "macOS tools/tests 分片 (2)", "conclusion": "cancelled", "steps": [],
               "runner_name": "", "head_branch": "main", "head_sha": sha,
               "created_at": "2026-12-17T03:00:00Z", "completed_at": "2026-12-17T03:15:00Z"}
        return _done(argv, json.dumps({"jobs": [job]}))
    return _done(argv, rc=1)


subprocess.run = _fake
'''


class _World:
    def __init__(self, seed_minutes_ago: float) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="rv_ci_backoff_"))
        (self.root / "site").mkdir()
        (self.root / "site" / "sitecustomize.py").write_text(_SITE, encoding="utf-8")
        self.trace, self.log = self.root / "trace", self.root / "gh.log"
        self.trace.mkdir()
        self.sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                                  encoding="utf-8", check=True, creationflags=NOWIN).stdout.strip()
        at = (datetime.now(UTC) - timedelta(minutes=seed_minutes_ago)).isoformat(timespec="seconds")
        rows = [{"event": "ci_rerun", "run": RUN_ID, "attempt": n + 1, "sha": self.sha, "batch": f"seed{n}",
                 "rule": "annotation", "at": at} for n in range(2)]
        (self.trace / "autosdd_ci_queue.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.created = (datetime.now(UTC) - timedelta(hours=2)).isoformat(timespec="seconds")

    def ci_wait(self, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(self.root / "site"),
               "AUTOSDD_TRACE_DIR": str(self.trace), "FAKE_GH_LOG": str(self.log),
               "FAKE_RUN": str(RUN_ID), "FAKE_SHA": self.sha, "FAKE_CREATED": self.created}
        return subprocess.run([sys.executable, str(REPO / "tools" / "ci_wait.py"), *args], cwd=str(REPO),
                              env=env, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=300, check=False, creationflags=NOWIN)

    def reruns(self) -> list[str]:
        text = self.log.read_text(encoding="utf-8") if self.log.is_file() else ""
        return [ln for ln in text.splitlines() if ln.startswith("gh run rerun")]

    def events(self) -> list[dict]:
        return [json.loads(ln) for ln in
                (self.trace / "autosdd_ci_queue.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]

    def close(self) -> None:
        with contextlib.suppress(OSError):  # 被占用：留給 temp_gc
            link_safe_remove.rmtree(self.root)  # 唯讀 .git 物件也要刪掉


def _last(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else ""


@case("RV-AP-CI19", "autopilot-ci", refs=("E2E-CI-19", "AC-CI-19c", "AC-CI-19d"))
def ci19_heal_backoff_reruns_after_budget(ctx: CaseContext) -> None:
    """E2E-CI-19：即時兩輪 20 分前用完 ⇒ `--heal-red` 退避重跑一次、落 `ci_backoff_rerun step=1`；再跑 ⇒ awaiting、不重發。"""
    w = _World(seed_minutes_ago=20)
    try:
        proc = w.ci_wait("--heal-red", "--since-days", "2")
        last = _last(proc)
        ctx.evidence(f"heal#1 rc={proc.returncode} last={last}")
        ctx.check(proc.returncode == 0, f"rc 應為 0：{proc.stderr[-400:]}")
        ctx.check("backoff_rerun=1" in last, f"應退避重跑一次：{last}")
        ctx.check(w.reruns() == [f"gh run rerun {RUN_ID} --failed"], f"rerun 呼叫：{w.reruns()}")
        rows = [e for e in w.events() if e.get("event") == "ci_backoff_rerun"]
        ctx.check([(r["attempt"], r["step"]) for r in rows] == [(3, 1)], f"退避痕跡：{rows}")
        again = _last(w.ci_wait("--heal-red", "--since-days", "2"))
        ctx.evidence(f"heal#2 last={again}")
        ctx.check("awaiting=1" in again and len(w.reruns()) == 1, f"同 attempt 不得重發：{again}")
    finally:
        w.close()


@case("RV-AP-CI20", "autopilot-ci", refs=("E2E-CI-20", "AC-CI-20a", "AC-CI-20b"))
def ci20_once_backoff_is_pending_or_backoff_red(ctx: CaseContext) -> None:
    """E2E-CI-20：OIR CI 驅動器每跳的 `--once --since-commit`：到點 ⇒ rc 2、`rerun=capacity_backoff×1`；未到點 ⇒ rc 1 `reason=cloud_capacity_backoff`。"""
    for minutes, want_rc in ((20, 2), (5, 1)):
        w = _World(seed_minutes_ago=minutes)
        try:
            proc = w.ci_wait("--once", "--since-commit", w.sha, "--branch", "main",
                             "--workflow", "macos-compat-ci")
            last = _last(proc)
            ctx.evidence(f"once seed={minutes}m rc={proc.returncode} last={last}")
            ctx.check(proc.returncode == want_rc, f"seed={minutes}m rc 應為 {want_rc}：{last} {proc.stderr[-300:]}")
            if want_rc == 2:
                ctx.check("rerun=capacity_backoff×1" in last and len(w.reruns()) == 1, f"應退避重跑：{last}")
            else:
                ctx.check("reason=cloud_capacity_backoff" in last and not w.reruns(), f"應退避等待：{last}")
        finally:
            w.close()
