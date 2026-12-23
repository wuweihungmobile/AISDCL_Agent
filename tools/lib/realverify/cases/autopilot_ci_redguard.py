# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI23（TCS-Autopilot §9.11：E2E-CI-23；REQ-AP-CI-23；OI-20261217-031）。

載具：**真行程**——預跑閘以真 git（本機 bare origin）＋真 `ci_wait.py` 子行程；只有 `gh`（與
`git merge-base`／`git fetch`）經 sitecustomize 換成依 JSON 規格回放的假後端，**不對真 GitHub
推送或任何寫入**。收尾：刪暫存目錄。
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lib import link_safe_remove

from ..sandbox import REPO
from . import CaseContext, case

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAC = "macos-compat-ci"
_SITE = r'''
import json, os, subprocess
_real = subprocess.run


def _done(argv, out="", rc=0):
    return subprocess.CompletedProcess(argv, rc, out, "")


def _issue(argv):
    store = os.path.join(os.path.dirname(os.environ["FAKE_GH_LOG"]), "issues.json")
    issues = json.load(open(store, encoding="utf-8")) if os.path.isfile(store) else []
    verb = argv[2] if argv[1] == "issue" else ""
    if verb == "list":
        return json.dumps(issues)
    if verb == "create":
        issues.append({"number": len(issues) + 1, "state": "OPEN", "title": argv[argv.index("--title") + 1], "body": argv[argv.index("--body") + 1]})
    elif verb == "edit":
        issues[int(argv[3]) - 1]["body"] = argv[argv.index("--body") + 1]
    elif verb == "comment":
        issues[int(argv[3]) - 1].setdefault("comments", []).append({"body": argv[argv.index("--body") + 1]})
    elif verb:
        issues[int(argv[3]) - 1]["state"] = "OPEN" if verb == "reopen" else "CLOSED"
    json.dump(issues, open(store, "w", encoding="utf-8"))
    return ""


def _fake(argv, *a, **kw):
    if not (isinstance(argv, list) and argv):
        return _real(argv, *a, **kw)
    spec = json.load(open(os.environ["FAKE_GH_SPEC"], encoding="utf-8"))
    if argv[0] == "git" and argv[1:2] == ["merge-base"]:
        return _done(argv, rc=0 if spec.get("ancestor", True) else 1)
    if argv[0] == "git" and argv[1:2] == ["fetch"] and spec.get("fake_fetch", True):
        return _done(argv)
    if argv[0] != "gh":
        return _real(argv, *a, **kw)
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as fh:
        fh.write(" ".join(argv) + "\n")
    tail = argv[2] if len(argv) > 2 else ""
    if " ".join(argv[1:3]) in spec.get("fail", []):
        return _done(argv, rc=1)
    if argv[1] in ("issue", "label"):
        return _done(argv, _issue(argv))
    if argv[1:3] == ["run", "list"]:
        return _done(argv, json.dumps(spec.get("runs", [])))
    if argv[1:3] in (["run", "rerun"], ["workflow", "run"]):
        return _done(argv)
    if argv[1] == "api" and "/attempts/" in tail:
        rid = tail.split("/runs/")[1].split("/")[0]
        att = tail.split("/attempts/")[1].split("/")[0]
        return _done(argv, json.dumps({"jobs": spec.get("jobs", {}).get(f"{rid}:{att}", [])}))
    if argv[1] == "api" and tail.endswith("/annotations"):
        jid = int(tail.split("/check-runs/")[1].split("/")[0])
        hit = jid in spec.get("annotations", [])
        return _done(argv, json.dumps([{"message": "The job was not acquired by Runner of type hosted even after multiple attempts"}] if hit else []))
    if argv[1] == "api" and "/actions/jobs/" in tail:
        return _done(argv, spec.get("logs", {}).get(tail.split("/actions/jobs/")[1].split("/")[0], ""))
    if argv[1] == "api" and "/branches/" in tail:
        return _done(argv, json.dumps({"commit": {"sha": spec["tip"]}})) if spec.get("tip") else _done(argv, rc=1)
    return _done(argv, rc=1)


subprocess.run = _fake
'''


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class _World:
    """暫存根：sitecustomize、痕跡目錄、gh 規格與記錄、沙盒 OIR 根（params.json 取自 repo）。"""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="rv_ci_redguard_"))
        (self.root / "site").mkdir()
        (self.root / "site" / "sitecustomize.py").write_text(_SITE, encoding="utf-8")
        self.trace, self.log, self.spec = self.root / "trace", self.root / "gh.log", self.root / "spec.json"
        self.trace.mkdir()
        self.oi = self.root / "oir"
        proto = self.oi / "docs" / "06_quality" / "OpenItems_Protocol"
        proto.mkdir(parents=True)
        shutil.copy2(REPO / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json", proto / "params.json")
        self.now = datetime.now(UTC)

    def env(self) -> dict[str, str]:
        return {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(self.root / "site"),
                "AUTOSDD_TRACE_DIR": str(self.trace), "FAKE_GH_LOG": str(self.log),
                "FAKE_GH_SPEC": str(self.spec)}

    def write_spec(self, **spec) -> None:
        self.spec.write_text(json.dumps(spec), encoding="utf-8")

    def seed_trace(self, rows: list[dict]) -> None:
        (self.trace / "autosdd_ci_queue.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def ci_wait(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(REPO / "tools" / "ci_wait.py"), *args, "--oi-root", str(self.oi)],
                              cwd=str(REPO), env=self.env(), capture_output=True, encoding="utf-8",
                              errors="replace", timeout=300, check=False, creationflags=NOWIN)

    def gh_lines(self, prefix: str) -> list[str]:
        text = self.log.read_text(encoding="utf-8") if self.log.is_file() else ""
        return [ln for ln in text.splitlines() if ln.startswith(prefix)]

    def issues(self) -> list[dict]:
        f = self.root / "issues.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []

    def writes(self) -> list[str]:
        verbs = ("gh run rerun", "gh workflow run", "gh issue create", "gh issue edit", "gh issue close", "gh issue reopen", "gh issue comment")
        return [v for v in verbs for _ in self.gh_lines(v)]

    def trace_rows(self) -> list[dict]:
        f = self.trace / "autosdd_ci_queue.jsonl"
        return [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()] if f.is_file() else []

    def oir_events(self) -> list[dict]:
        f = self.oi / "docs" / "06_quality" / "OpenItems_Event_Ledger.jsonl"
        return [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()] if f.is_file() else []

    def run(self, rid: int, sha: str, concl: str | None, hours_ago: float, *, wf: str = MAC,
            att: int = 1, status: str = "completed") -> dict:
        t = self.now - timedelta(hours=hours_ago)
        return {"databaseId": rid, "workflowName": wf, "conclusion": concl, "status": status, "headSha": sha,
                "headBranch": "main", "attempt": att, "createdAt": _ts(t), "updatedAt": _ts(t + timedelta(minutes=40))}

    def close(self) -> None:
        with contextlib.suppress(OSError):  # 被占用：留給 temp_gc
            link_safe_remove.rmtree(self.root)  # 唯讀 .git 物件也要刪掉


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8", errors="replace",
                          check=True, creationflags=NOWIN).stdout.strip()


_DEMO_WF = ("name: demo-ci\non:\n  push:\n    branches: [main, \"ci-preflight/**\"]\n    paths: [\".github/workflows/demo-ci.yml\"]\n"
            "jobs:\n  t:\n    runs-on: ubuntu-latest\n    steps: []\n")
_DRIVER = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + "/lib")
from lib.autopilot import cipreflight
work = Path(sys.argv[2])
res = cipreflight.run(work, sys.argv[3], sys.argv[4], main=work, emit=lambda s: None)
print("PREFLIGHT=" + json.dumps({"state": res.state, "branch": res.branch, "workflows": list(res.workflows), "detail": res.detail}, ensure_ascii=False))
'''


@case("RV-AP-CI23", "autopilot-ci", refs=("E2E-CI-23", "AC-CI-23b", "AC-CI-23c"))
def ci23_preflight_pushes_temp_branch_and_gates_on_green(ctx: CaseContext) -> None:
    """E2E-CI-23：真 git（本機 bare origin）＋真 `ci_wait.py` 子行程：workflow 變更 ⇒ 推 `ci-preflight/<sha12>`、等 demo-ci，綠 ⇒ green 且暫存分支已刪；同一提交 CI 紅 ⇒ red（擋 ff）。"""
    w = _World()
    try:
        origin, work = w.root / "origin.git", w.root / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, creationflags=NOWIN)
        subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, creationflags=NOWIN)
        for k, v in (("user.email", "rv@example.invalid"), ("user.name", "rv"), ("commit.gpgsign", "false"), ("core.hooksPath", str(w.root / "nohooks"))):
            _git(work, "config", k, v)
        (work / ".github" / "workflows").mkdir(parents=True)
        (work / ".github" / "workflows" / "demo-ci.yml").write_text(_DEMO_WF, encoding="utf-8")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "base")
        _git(work, "remote", "add", "origin", str(origin))
        head = _git(work, "rev-parse", "HEAD")
        (work / ".github" / "workflows" / "demo-ci.yml").write_text(_DEMO_WF + "# change\n", encoding="utf-8")
        _git(work, "commit", "-q", "-am", "workflow change")
        tip = _git(work, "rev-parse", "HEAD")
        for concl, want in (("success", "green"), ("failure", "red")):
            w.write_spec(runs=[{"databaseId": 7, "workflowName": "demo-ci", "status": "completed", "conclusion": concl,
                                "headSha": tip, "attempt": 1}], fake_fetch=True)
            proc = subprocess.run([sys.executable, "-c", _DRIVER, str(REPO / "tools"), str(work), head, tip], cwd=str(REPO),
                                  env=w.env(), capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                                  check=False, creationflags=NOWIN)
            line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("PREFLIGHT=")), "")
            ctx.evidence(f"{concl}: rc={proc.returncode} {line[:400]}")
            got = json.loads(line[len("PREFLIGHT="):]) if line else {}
            ctx.check(got.get("state") == want and got.get("branch") == f"ci-preflight/{tip[:12]}", f"{concl} ⇒ 應為 {want}：{got} {proc.stderr[-400:]}")
            ctx.check(got.get("workflows") == ["demo-ci"], f"受影響 workflow：{got}")
            ctx.check(_git(origin, "branch", "--list", "ci-preflight/*") == "", "暫存分支應已刪除")
        ctx.check(any(f"--commit {tip}" in ln for ln in w.gh_lines("gh run list")), f"ci_wait 應查該 SHA：{w.gh_lines('gh run list')}")
    finally:
        w.close()
