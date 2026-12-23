# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI23～29（TCS-Autopilot §9.11～9.12：E2E-CI-23～29；REQ-AP-CI-23～31；OI-20261217-031／20261218-001）。

載具：**真行程**——`tools/ci_wait.py`（`--red-audit`／`--heal-red`，真 argparse、真痕跡檔、真
`tools/openitems.py` 子行程寫**沙盒** OIR 帳）；預跑閘以真 git（本機 bare origin）＋真 `ci_wait.py`
子行程。只有 `gh`（與 `git merge-base`／`git fetch`）經 sitecustomize 換成依 JSON 規格回放的假後端，
**不對真 GitHub 推送、dispatch、rerun 或任何寫入**。收尾：刪暫存目錄。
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


def _last(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else ""


def _sha(c: str) -> str:
    return c * 40


def _cap_job(jid: int) -> dict:
    return {"id": jid, "name": f"macOS 分片 {jid}", "conclusion": "cancelled", "steps": [], "runner_name": "",
            "head_branch": "main"}


@case("RV-AP-CI24", "autopilot-ci", refs=("E2E-CI-24", "AC-CI-24a", "AC-CI-24c"))
def ci24_red_audit_flags_orphans_then_ok_when_owned(ctx: CaseContext) -> None:
    """E2E-CI-24：今天三紅形狀（c6aade97→63cb10b1→11755c0b 祖先鏈）無任何負責狀態 ⇒ rc 1 `orphan n=3`＋快取；頂端有新鮮退避痕跡 ⇒ 整條鏈 superseded，rc 0 `ok n=0`。"""
    w = _World()
    try:
        tip = _sha("c")
        runs = [w.run(50012001015, _sha("a"), "failure", 18, att=4), w.run(50053356748, _sha("b"), "cancelled", 14, att=2),
                w.run(50100418765, tip, "failure", 10, att=2)]
        w.write_spec(runs=runs, ancestor=True)
        proc = w.ci_wait("--red-audit", "--since-days", "2")
        last = _last(proc)
        ctx.evidence(f"audit#1 rc={proc.returncode} last={last}")
        ctx.check(proc.returncode == 1 and last.startswith("CI_RED_AUDIT=orphan n=3"), f"應判三支無主：{last} {proc.stderr[-300:]}")
        cache = json.loads((w.trace / "ci_red_audit.json").read_text(encoding="utf-8"))
        ctx.check(len(cache.get("orphans", [])) == 3, f"Stop hook 快取應列 3 支：{cache}")
        w.seed_trace([{"event": "ci_backoff_rerun", "run": 50100418765, "attempt": 2, "sha": tip, "at": _ts(w.now)}])
        again = w.ci_wait("--red-audit", "--since-days", "2")
        ctx.evidence(f"audit#2 rc={again.returncode} last={_last(again)}")
        ctx.check(again.returncode == 0 and _last(again).startswith("CI_RED_AUDIT=ok n=0"), f"退避有主 ⇒ ok：{again.stdout[-600:]}")
        ctx.check("superseded:50100418765" in again.stdout, f"舊紅應 superseded 追到頂端：{again.stdout[-600:]}")
    finally:
        w.close()


@case("RV-AP-CI25", "autopilot-ci", refs=("E2E-CI-25", "AC-CI-25a", "AC-CI-25b"))
def ci25_heal_reroutes_consecutive_capacity_tip_to_intel(ctx: CaseContext) -> None:
    """E2E-CI-25：頂端 SHA 的 macOS run 兩個 attempt 皆容量取消 ⇒ `--heal-red` 發一次 `gh workflow run macos-compat-ci.yml --ref main -f macos_runner=macos-15-intel`、落 `ci_reroute_dispatch`、末行 `reroute=1`；再跑不重發。"""
    w = _World()
    try:
        tip = _sha("c")
        w.write_spec(runs=[w.run(50100418765, tip, "failure", 1, att=2)], tip=tip,
                     jobs={"50100418765:1": [_cap_job(11)], "50100418765:2": [_cap_job(21)]}, annotations=[11, 21])
        proc = w.ci_wait("--heal-red", "--since-days", "2")
        last = _last(proc)
        ctx.evidence(f"heal#1 rc={proc.returncode} last={last}")
        want = "gh workflow run macos-compat-ci.yml --ref main -f macos_runner=macos-15-intel"
        ctx.check(proc.returncode == 0 and "reroute=1" in last, f"應改道一次：{last} {proc.stderr[-300:]}")
        ctx.check(w.gh_lines("gh workflow run") == [want], f"dispatch 呼叫：{w.gh_lines('gh workflow run')}")
        ctx.check(not w.gh_lines("gh run rerun"), f"改道那一跳不得同時原標籤重跑：{w.gh_lines('gh run rerun')}")
        ctx.check([r.get("label") for r in w.trace_rows() if r.get("event") == "ci_reroute_dispatch"] == ["macos-15-intel"],
                  f"改道痕跡：{w.trace_rows()}")
        w.ci_wait("--heal-red", "--since-days", "2")
        ctx.check(len(w.gh_lines("gh workflow run")) == 1, "同 (SHA, workflow) 只改道一次")
    finally:
        w.close()


@case("RV-AP-CI26", "autopilot-ci", refs=("E2E-CI-26", "AC-CI-26a", "AC-CI-26b"))
def ci26_heal_registers_flaky_and_opens_work_item_once(ctx: CaseContext) -> None:
    """E2E-CI-26：agentconsole-ci 首跑 backend 紅（Gradle `ResearchWatchSourceApiIT > AT_965_5_1_…() FAILED`）、attempt 2 綠 ⇒ `--heal-red` 末行 `flaky=1`、真 `openitems.py` 在沙盒 OIR 帳立一筆 work 追因項；再跑 `flaky=0`、不重複立案。"""
    w = _World()
    try:
        line = "2026-12-17T12:34:33.5479502Z ResearchWatchSourceApiIT > AT_965_5_1_onlyAdminCanWriteAndEveryoneCanRead() FAILED\n"
        backend = {"id": 154305191067, "name": "backend", "conclusion": "failure", "steps": [{"n": 1}], "runner_name": "r"}
        w.write_spec(runs=[w.run(50053356317, _sha("b"), "success", 2, wf="agentconsole-ci", att=2)],
                     jobs={"50053356317:1": [backend]}, logs={"154305191067": line})
        proc = w.ci_wait("--heal-red", "--since-days", "2")
        last = _last(proc)
        ctx.evidence(f"heal#1 rc={proc.returncode} last={last}")
        ctx.check(proc.returncode == 0 and last.endswith("flaky=1"), f"應判一支偶發：{last} {proc.stderr[-400:]}")
        opened = [e for e in w.oir_events() if e.get("ev") == "open"]
        ctx.evidence(f"oir opens={[(e.get('id'), e.get('kind'), e.get('title')) for e in opened]}")
        ctx.check(len(opened) == 1 and opened[0].get("kind") == "work"
                  and "ResearchWatchSourceApiIT.AT_965_5_1_" in str(opened[0].get("title")), f"應立一筆 work 追因項：{opened}")
        again = _last(w.ci_wait("--heal-red", "--since-days", "2"))
        ctx.check(again.endswith("flaky=0") and len([e for e in w.oir_events() if e.get("ev") == "open"]) == 1,
                  f"同 run 不重判、不重複立案：{again}")
    finally:
        w.close()


def _bad_job(jid: int) -> dict:
    return {"id": jid, "name": "test", "conclusion": "failure", "steps": [{"n": 1}], "runner_name": "r"}


@case("RV-AP-CI27", "autopilot-ci", refs=("E2E-CI-27", "AC-CI-29a"))
def ci27_cloud_guard_reruns_scheduled_capacity_red(ctx: CaseContext) -> None:
    """E2E-CI-27：排程型（`event=schedule`）macOS run 零步驟容量取消 ⇒ `--cloud-guard` 不需任何本機痕跡／CI 項就發一次 `gh run rerun --failed`，不開 Issue、rc 0。"""
    w = _World()
    try:
        red = {**w.run(50850853254, _sha("a"), "cancelled", 1), "event": "schedule"}
        w.write_spec(runs=[red], jobs={"50850853254:1": [_cap_job(11)]}, annotations=[11], tip=_sha("a"))
        proc = w.ci_wait("--cloud-guard")
        ctx.evidence(f"guard rc={proc.returncode} last={_last(proc)}")
        ctx.check(proc.returncode == 0 and _last(proc).startswith("CI_CLOUD_GUARD=pending"), f"{_last(proc)} {proc.stderr[-400:]}")
        ctx.check(w.writes() == ["gh run rerun"], f"只該重跑一次：{w.writes()}")
        ctx.check(not w.trace_rows(), f"雲端模式不得寫本機痕跡：{w.trace_rows()}")
    finally:
        w.close()


@case("RV-AP-CI28", "autopilot-ci", refs=("E2E-CI-28", "AC-CI-30a", "AC-CI-30b"))
def ci28_cloud_guard_single_issue_open_quiet_close(ctx: CaseContext) -> None:
    """E2E-CI-28：真缺陷紅（attempt 2 仍紅）⇒ 開唯一追蹤 Issue；再跑同一事實 ⇒ 零寫入（不洗版）；attempt 3 轉綠 ⇒ 關閉同一張。"""
    w = _World()
    try:
        jobs = {"7:1": [_bad_job(71)], "7:2": [_bad_job(72)], "7:3": [{**_bad_job(73), "conclusion": "success"}]}
        w.write_spec(runs=[w.run(7, _sha("a"), "failure", 3, att=2)], jobs=jobs)
        first = w.ci_wait("--cloud-guard")
        ctx.evidence(f"#1 rc={first.returncode} last={_last(first)}")
        ctx.check(first.returncode == 0 and "issue=created" in _last(first), f"{_last(first)} {first.stderr[-400:]}")
        ctx.check(w.writes() == ["gh issue create"] and len(w.issues()) == 1 and "run 7" in w.issues()[0]["body"], f"{w.writes()} {w.issues()}")
        second = w.ci_wait("--cloud-guard")
        ctx.evidence(f"#2 last={_last(second)}")
        ctx.check("issue=unchanged" in _last(second) and w.writes() == ["gh issue create"], f"不得洗版：{w.writes()}")
        w.write_spec(runs=[w.run(7, _sha("a"), "success", 3, att=3)], jobs=jobs)
        third = w.ci_wait("--cloud-guard")
        ctx.evidence(f"#3 last={_last(third)}")
        ctx.check("flaky=1" in _last(third) and len(w.issues()[0].get("comments", [])) == 1, f"轉綠偶發應留一則：{w.issues()}")
        ctx.check("issue=closed" in _last(third) and [i["state"] for i in w.issues()] == ["CLOSED"], f"{_last(third)} {w.issues()}")
    finally:
        w.close()


@case("RV-AP-CI29", "autopilot-ci", refs=("E2E-CI-29", "AC-CI-31a"))
def ci29_cloud_guard_unreadable_github_is_nonzero(ctx: CaseContext) -> None:
    """E2E-CI-29：`gh run list` 讀不到 ⇒ rc 3、末行 `unknown`（不得當成沒有紅而靜默綠燈）。"""
    w = _World()
    try:
        w.write_spec(fail=["run list"])
        proc = w.ci_wait("--cloud-guard")
        ctx.evidence(f"rc={proc.returncode} last={_last(proc)}")
        ctx.check(proc.returncode == 3 and _last(proc).startswith("CI_CLOUD_GUARD=unknown"), f"{proc.returncode} {_last(proc)}")
        ctx.check(not w.writes(), f"讀不到不得寫：{w.writes()}")
    finally:
        w.close()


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
