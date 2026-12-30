# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI02／CI05／CI07／CI02B（TCS-Autopilot §9.3：E2E-CI-1／2／3／8；REQ-AP-CI-02／03／05／07）。

載具：**真 GitHub**，但**不造紅**（掌舵者 2026-12-24「不能見紅」；AC-CI-54i）：
- CI02／CI05 拿 main 上**既有的歷史真紅** run 當樣本：拋棄式淺層 repo 的 HEAD 指到那個提交，真 `pushgate.push`（只有
  `git push` 那一步換成不動作）、真 `cifail.run_ci_wait`、真 `gh` 讀取、真 `tools/openitems.py`（拋棄式沙盒帳）。
  `ci_wait` 經 `_READONLY` 啟動，會改 GitHub 的指令（重跑、派發）一律拒絕。
- CI07 推一次性分支 `ci-e2e/<時戳>`，`ci-e2e-probe.yml` 恆綠；收尾（無論成敗）刪遠端分支。
本機暫存用完即刪（Windows `D:\\tmp\\ci_e2e`）。禁用 `gh run rerun`。
前置不齊（gh 未登入、origin 還沒有探針 workflow）一律 `EnvMissing`（rc 2），不算 PASS。
誠實劃界：RV-AP-CI07 用 `AUTOSDD_UNATTENDED` 行程環境＋縮小的前景預算驗「逾時即交給 OIR」；真 `claude -p`
外層（session 結束後無 claude 行程存活）不在本載具內，由 QA 收尾驗並入帳。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from lib import link_safe_remove, temp_roots

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .wp_pp1 import git_bash  # 同一份 Git Bash 解析（system32 WSL 佔位版排除）

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROBE_WORKFLOW = ".github/workflows/ci-e2e-probe.yml"
_PUSH = """\
import sys
from pathlib import Path

repo, work, branch, oi = (Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
sample = Path(sys.argv[5]) if len(sys.argv) > 5 else None  # 唯讀啟動器＝拿歷史 run 當樣本，不推
script = sample or repo / "tools" / "ci_wait.py"
sys.path[:0] = [str(repo / "tools" / "lib"), str(repo / "tools")]
from lib.autopilot import cifail, outcome, pushgate

verdict, line = pushgate.push(
    main=work, remote_ref=branch, quota_fn=lambda r: "CONTINUE",
    push_fn=(lambda _r, _s: 0) if sample else None,
    ci_fn=lambda r, s: cifail.run_ci_wait(r, s, script=script, emit=print),
    ci_ctx=cifail.CiContext(oi_root=oi, branch="main" if sample else branch), emit=print)
print(line)
sys.exit(outcome.push_exit_code(verdict, line))  # rc 表單一家（與 autopilot.py push 同源）
"""

#: `ci_wait` 的唯讀啟動器：改 GitHub 的 `gh` 指令一律回失敗，其餘照跑。
_READONLY = """\
import runpy, subprocess, sys
real = subprocess.run
def run(argv, *a, **k):
    if isinstance(argv, list) and argv[:1] == ["gh"] and (
            argv[1:3] in (["run", "rerun"], ["run", "cancel"], ["workflow", "run"]) or "-X" in argv or "--method" in argv):
        return subprocess.CompletedProcess(argv, 1, "", "readonly: refused")
    return real(argv, *a, **k)
subprocess.run = run
sys.path.insert(0, {tools!r})
sys.argv[0] = {script!r}
runpy.run_path({script!r}, run_name="__main__")
"""


def _run(argv: list[str], cwd: Path | None = None, env: dict | None = None, timeout: int = 3000) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, env=env, capture_output=True, encoding="utf-8", errors="replace", creationflags=NOWIN, timeout=timeout, check=False)  # noqa: S603


def _git(cwd: Path, *args: str) -> str:
    r = _run(["git", "-C", str(cwd), *args], timeout=300)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} rc={r.returncode} {r.stderr[-300:]}")
    return r.stdout.strip()


def _tmp_root() -> Path:
    return temp_roots.configured_tmp_root() / "ci_e2e"  # 設定根→系統暫存


def _gh_json(*args: str) -> list[dict]:
    r = _run(["gh", *args], cwd=REPO, timeout=120)
    if r.returncode != 0:
        raise EnvMissing(f"gh {' '.join(args[:3])} 讀不到：{r.stderr[-200:]}")
    return json.loads(r.stdout)


_FIELDS = "databaseId,workflowName,headSha,conclusion,status,createdAt"


def _latest(sha: str) -> dict[str, dict]:
    """該提交每支 workflow 最新一次（只拿來挑樣本；`ci_wait` 的判定另分推送與手動兩類）。"""
    out: dict[str, dict] = {}
    for row in sorted(_gh_json("run", "list", "--commit", sha, "--limit", "100", "--json", _FIELDS), key=lambda r: r["databaseId"]):
        out[row["workflowName"]] = row
    return out


def _red_samples(limit: int = 6) -> list[tuple[str, dict]]:
    """main 上仍紅的歷史真紅 `(提交, run)`，新到舊；一筆都沒有＝環境缺件（全綠是好事，不為此造紅）。"""
    rows = _gh_json("run", "list", "--branch", "main", "--status", "failure", "--limit", "60", "--json", _FIELDS)
    out = []
    for sha in list(dict.fromkeys(r["headSha"] for r in rows))[:limit]:
        flows = _latest(sha)
        if all(r["status"] == "completed" for r in flows.values()):
            out += [(sha, r) for r in flows.values() if r["conclusion"] == "failure"][:1]
    if not out:
        raise EnvMissing("main 最近沒有還紅著的歷史 run 可當樣本（不為驗收造紅）")
    return out


class _Sandbox:
    """沙盒 OIR 帳＋跑真 `pushgate.push` 的子行程。"""

    def __init__(self, tag: str) -> None:
        if _run(["gh", "auth", "status"], timeout=60).returncode != 0:
            raise EnvMissing("gh 未登入（真 GitHub E2E 至少需要唯讀權限）")
        self.url = _git(REPO, "remote", "get-url", "origin")
        self.branch = f"ci-e2e/{tag}-{time.strftime('%Y%m%dT%H%M%S')}"
        self.root = _tmp_root() / self.branch.replace("/", "_")
        self.root.mkdir(parents=True)
        self.work, self.oi = self.root / "work", self.root / "oi"
        rel = Path("docs/06_quality/OpenItems_Protocol/params.json")
        (self.oi / rel).parent.mkdir(parents=True)
        shutil.copyfile(REPO / rel, self.oi / rel)

    def push(self, env: dict | None = None, *extra: str) -> subprocess.CompletedProcess:
        full = {**os.environ, "PYTHONUTF8": "1", "AUTOSDD_AUTOPILOT_HOME": str(self.root / "home"), "AUTOSDD_TRACE_DIR": str(self.root / "trace"), **(env or {})}
        return _run([sys.executable, "-c", _PUSH, str(REPO), str(self.work), self.branch, str(self.oi), *extra], env=full)

    def openitems(self, *args: str) -> subprocess.CompletedProcess:
        return _run([sys.executable, str(REPO / "tools" / "openitems.py"), "--root", str(self.oi), *args], timeout=600)

    def events(self) -> list[dict]:
        path = self.oi / "docs" / "06_quality" / "OpenItems_Event_Ledger.jsonl"
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()] if path.is_file() else []

    def close(self) -> None:
        link_safe_remove.rmtree(self.root, ignore_errors=True)  # 唯讀的 .git 物件也要刪掉


class _History(_Sandbox):
    """HEAD 指到歷史提交的拋棄式 repo（共用物件庫、不檢出）；零寫入 GitHub。"""

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        _git(self.root, "clone", "-q", "--shared", "--no-checkout", str(REPO), str(self.work))
        _git(self.work, "remote", "set-url", "origin", self.url)
        # 沙盒帳搬進這個 repo：結案那一跳以帳根為 cwd 跑 `ci_wait --once`，不是 git repo 就解不出提交
        shutil.copytree(self.oi / "docs", self.work / "docs")
        self.oi = self.work
        self.launcher = self.root / "ci_wait_readonly.py"
        tools = REPO / "tools"
        self.launcher.write_text(_READONLY.format(tools=str(tools), script=str(tools / "ci_wait.py")), encoding="utf-8")

    def push_at(self, sha: str) -> subprocess.CompletedProcess:
        if _run(["git", "-C", str(REPO), "cat-file", "-e", f"{sha}^{{commit}}"]).returncode != 0:
            raise EnvMissing(f"本機沒有提交 {sha[:12]}（先 git fetch origin）")
        _git(self.work, "update-ref", "--no-deref", "HEAD", sha)
        _git(self.work, "update-ref", f"refs/remotes/origin/{self.branch}", f"{sha}^")  # 推送範圍只含這一筆
        return self.push(None, str(self.launcher))

    def red(self, ctx: CaseContext) -> tuple[str, dict, str]:
        """第一筆抽得到失敗測試名的歷史真紅：`(提交, run, 末行)`。"""
        for sha, run in _red_samples():
            last = _last(self.push_at(sha))
            ctx.evidence(f"樣本 run={run['databaseId']}（{run['workflowName']}）{sha[:12]} last={last}")
            opened = [e for e in self.events() if e["ev"] == "open" and (e.get("check") or {}).get("ci") == sha]
            if last.startswith("PUSH_VERDICT=ci_fail oi=OI-") and opened and opened[0].get("failed_tests"):
                return sha, run, last
        raise EnvMissing("歷史真紅都抽不到失敗測試名（log 已過期或屬建置失敗）")


class _World(_Sandbox):
    """一次性分支世界：淺複本＋分支；`close()` 刪遠端分支與暫存。"""

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        if PROBE_WORKFLOW not in _git(REPO, "ls-tree", "-r", "--name-only", "origin/main").splitlines():
            raise EnvMissing("origin/main 還沒有 ci-e2e-probe.yml（須先由收尾推送）")
        _git(self.root, "clone", "--depth", "1", self.url, str(self.work))
        for k, v in (("user.name", "ci-e2e"), ("user.email", "ci-e2e@example.invalid")):
            _git(self.work, "config", k, v)
        _git(self.work, "checkout", "-q", "-b", self.branch)

    def mark(self) -> str:
        """一個不動任何既有檔的提交（探針恆綠，內容不影響結局）。"""
        _git(self.work, "commit", "-q", "--allow-empty", "-m", "ci-e2e: probe")
        return _git(self.work, "rev-parse", "HEAD")

    def close(self) -> None:
        _run(["git", "-C", str(self.work), "push", "origin", "--delete", self.branch], timeout=300)
        super().close()


def _last(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else ""


@case("RV-AP-CI02", "autopilot-ci", refs=("E2E-CI-1", "AC-CI-02d", "AC-CI-03c", "AC-CI-03h"))
def ci02_red_push_opens_item(ctx: CaseContext) -> None:
    """E2E-CI-1：拿歷史真紅提交當「剛推上去的」跑真推送收尾：末行 `ci_fail oi=<id>`；任務書含失敗測試名與 run id；OIR 多一列 check.ci。"""
    w = _History("e2e1")
    try:
        sha, run, last = w.red(ctx)
        opened = [e for e in w.events() if e["ev"] == "open" and (e.get("check") or {}).get("ci") == sha]
        ctx.check(len(opened) == 1, f"OIR 應恰多一列 check.ci={sha[:12]}：{opened}")
        brief = Path(opened[0].get("brief", ""))
        ctx.check(brief.is_file(), f"任務書不存在：{brief}")
        text = brief.read_text(encoding="utf-8")
        ctx.check(opened[0]["failed_tests"][0] in text, "任務書應含失敗測試名")
        ctx.check(f"run_id={run['databaseId']}" in text, f"任務書應含 run id {run['databaseId']}")
        ctx.check(run["workflowName"] in opened[0]["check"]["workflows"], f"check.ci 應含紅的 workflow：{opened[0]['check']}")
        ctx.evidence(f"last={last}")
    finally:
        w.close()


def _green_after(red: str, workflow: str) -> str:
    """main 上含 `red`、全部 workflow 皆綠、且那支 workflow 有跑的最新提交。"""
    head = _gh_json("run", "list", "--branch", "main", "--workflow", workflow, "--limit", "1", "--json", _FIELDS)
    if not head or head[0]["conclusion"] != "success":  # 結案判準看最新那次（CI-05），它沒綠時 sweep-ci 本就不結
        raise EnvMissing(f"main 上 {workflow} 最新一次還不是綠（{head[0]['status'] if head else '沒有 run'}），等它跑完再驗")
    rows = _gh_json("run", "list", "--branch", "main", "--workflow", workflow, "--status", "success", "--limit", "30", "--json", _FIELDS)
    for sha in list(dict.fromkeys(r["headSha"] for r in rows))[:8]:
        if sha == red or _run(["git", "-C", str(REPO), "merge-base", "--is-ancestor", red, sha]).returncode != 0:
            continue
        if all(r["conclusion"] == "success" for r in _latest(sha).values()):
            return sha
    raise EnvMissing(f"{workflow} 在 {red[:12]} 之後還沒有整個提交全綠的 main 樣本")


@case("RV-AP-CI05", "autopilot-ci", refs=("E2E-CI-2", "AC-CI-05b", "AC-CI-05d"))
def ci05_only_green_closes(ctx: CaseContext) -> None:
    """E2E-CI-2：歷史真紅立案後 `close --by human`／`convert`／`retire` 皆被拒；HEAD 移到之後的全綠提交再跑一次推送收尾（驅動器同一判準 sweep-ci）後結案，證據的綠提交是紅提交的後代。"""
    w = _History("e2e2")
    try:
        sha, run, last = w.red(ctx)
        green = _green_after(sha, run["workflowName"])
        oid = last.split("oi=")[1].split()[0]
        for args in (("close", oid, "--by", "human", "--evidence", "手動宣稱已修好了"), ("convert", oid, "--kind", "human", "--why", "想繞過 CI 綠才結案", "--human-reason", "x"), ("retire", oid, "--why", "想繞過 CI 綠才結案", "--basis", "x")):
            ctx.check(w.openitems(*args).returncode != 0, f"{args[0]} 對 ci 項應被拒")
        proc = w.push_at(green)
        ctx.evidence(f"green={green[:12]} last={_last(proc)}")
        ctx.check("ci=pass" in _last(proc), f"綠提交應 ok ci=pass：{_last(proc)}")
        closed = [e for e in w.events() if e["ev"] == "close" and e["id"] == oid]
        ctx.check(len(closed) == 1, f"綠後 {oid} 應已結案（push 內 sweep-ci）：{closed}")
        proof = re.search(r"=(\d+)@([0-9a-f]{12})", closed[0].get("evidence", ""))
        ctx.check(proof is not None, f"證據應含 run id@sha：{closed[0]}")
        after = _run(["git", "-C", str(REPO), "merge-base", "--is-ancestor", sha, proof.group(2)]).returncode if proof else 1
        ctx.check(after == 0, f"證據的綠提交應是 {sha[:12]} 的後代：{closed[0]}")
    finally:
        w.close()


@case("RV-AP-CI07", "autopilot-ci", refs=("E2E-CI-3", "AC-CI-02e", "AC-CI-07a"))
def ci07_unattended_budget_hands_over(ctx: CaseContext) -> None:
    """E2E-CI-3（降階）：`AUTOSDD_UNATTENDED=1`＋harness 上限縮到 11 分鐘 ⇒ 前景預算 B=1 分鐘；真 CI 超過 B ⇒ `ci_pending oi=<id> reason=budget`，OI 留給驅動器。真 `claude -p` 外層不在本載具（見檔頭劃界）。"""
    w = _World("e2e3")
    try:
        sha = w.mark()
        proc = w.push({"AUTOSDD_UNATTENDED": "1", "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": str(11 * 60000)})
        last = _last(proc)
        ctx.evidence(f"push rc={proc.returncode} last={last}")
        if last.startswith("PUSH_VERDICT=ok"):
            raise EnvMissing("探針 CI 在 1 分鐘預算內就跑完了，無法觀察到逾時交接（重跑即可）")
        ctx.check(last.startswith("PUSH_VERDICT=ci_pending oi=OI-") and "reason=budget" in last, f"應逾時交接：{last}")
        opened = [e for e in w.events() if e["ev"] == "open" and (e.get("check") or {}).get("ci") == sha]
        ctx.check(len(opened) == 1, f"OIR 應多一列 check.ci：{opened}")
        ctx.check(not [e for e in w.events() if e["ev"] == "attempt" and e.get("result") == "fail"], "ci 項不得被記失敗 attempt")
    finally:
        w.close()


@case("RV-AP-CI02B", "autopilot-ci", refs=("E2E-CI-8", "AC-CI-54c"))
def ci02b_push_gate_refuses_when_unreadable(ctx: CaseContext) -> None:
    """E2E-CI-8（改）：真跑 pre-push 的非綠守衛段、真 `gh`，指到一個不存在的 repo ⇒ 讀不到＝rc 3＝擋；推非 main 分支則不判。"""
    text = (REPO / "tools" / "git-hooks" / "pre-push").read_text(encoding="utf-8")
    section = text.split("# red-gate-begin\n")[1].split("# red-gate-end")[0]
    fwd = lambda p: Path(p).as_posix()  # noqa: E731
    root = _tmp_root()
    root.mkdir(parents=True, exist_ok=True)
    script = root / "red_gate_section.sh"
    try:
        for tip, want in ((_git(REPO, "rev-parse", "HEAD"), 3), ("", 0)):
            script.write_text("\n".join([f"TOPLEVEL='{fwd(REPO)}'", f"PY='{fwd(sys.executable)}'", f"main_tip='{tip}' main_base=''", "export GH_REPO=autosdd-no-such-owner/no-such-repo", "set -uo pipefail", section, "echo GATE_RC=$red_gate_rc", ""]), encoding="utf-8", newline="\n")
            proc = _run([git_bash(), fwd(script)], cwd=REPO, timeout=300)
            out = proc.stdout + proc.stderr
            ctx.evidence(out[-400:])
            ctx.check(f"GATE_RC={want}" in out, f"tip={tip or '（非 main）'} 應 rc {want}：{out[-300:]}")
    finally:
        script.unlink(missing_ok=True)
