# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI02／CI05／CI07／CI02B（TCS-Autopilot §9.3：E2E-CI-1／2／3／8；REQ-AP-CI-02／03／05／07）。

載具：**真 GitHub**——把 origin 的淺複本推成一次性分支 `ci-e2e/<時戳>`，旗標檔 `ci-e2e/flag`（red／green）
決定 `.github/workflows/ci-e2e-probe.yml` 的真 Actions run 結局；真 `gh`、真 `git push`、真
`pushgate.push`（經 `cifail.run_ci_wait` 真跑 `tools/ci_wait.py`）、真 `tools/openitems.py`（拋棄式沙盒帳）。
收尾（無論成敗）：刪遠端 `ci-e2e/*` 分支、刪本機暫存（Windows `D:\\tmp\\ci_e2e`）。禁用 `gh run rerun`。
前置不齊（gh 未登入、origin 還沒有探針 workflow）一律 `EnvMissing`（rc 2），不算 PASS。
誠實劃界：RV-AP-CI07 用 `AUTOSDD_UNATTENDED` 行程環境＋縮小的前景預算驗「逾時即交給 OIR」；真 `claude -p`
外層（session 結束後無 claude 行程存活）不在本載具內，由 QA 收尾驗並入帳。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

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
sys.path[:0] = [str(repo / "tools" / "lib"), str(repo / "tools")]
from lib.autopilot import cifail, outcome, pushgate

verdict, line = pushgate.push(
    main=work, remote_ref=branch, quota_fn=lambda r: "CONTINUE",
    ci_fn=lambda r, s: cifail.run_ci_wait(r, s, script=repo / "tools" / "ci_wait.py", emit=print),
    ci_ctx=cifail.CiContext(oi_root=oi, branch=branch), emit=print)
print(line)
sys.exit(outcome.push_exit_code(verdict, line))  # rc 表單一家（與 autopilot.py push 同源）
"""


def _run(argv: list[str], cwd: Path | None = None, env: dict | None = None, timeout: int = 3000) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, env=env, capture_output=True, encoding="utf-8", errors="replace", creationflags=NOWIN, timeout=timeout, check=False)  # noqa: S603


def _git(cwd: Path, *args: str) -> str:
    r = _run(["git", "-C", str(cwd), *args], timeout=300)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} rc={r.returncode} {r.stderr[-300:]}")
    return r.stdout.strip()


def _tmp_root() -> Path:
    if os.name == "nt":
        return Path("D:/tmp/ci_e2e")  # platform-ok: 掌舵者指定的 Windows 測試暫存根（D:\tmp）
    return Path(tempfile.gettempdir()) / "ci_e2e"


class _World:
    """一次性分支世界：淺複本＋分支＋沙盒 OIR 帳；`close()` 刪遠端分支與暫存。"""

    def __init__(self, tag: str) -> None:
        if _run(["gh", "auth", "status"], timeout=60).returncode != 0:
            raise EnvMissing("gh 未登入（真 GitHub E2E 需要唯讀＋推送權限）")
        url = _git(REPO, "remote", "get-url", "origin")
        if PROBE_WORKFLOW not in _git(REPO, "ls-tree", "-r", "--name-only", "origin/main").splitlines():
            raise EnvMissing("origin/main 還沒有 ci-e2e-probe.yml（須先由收尾推送）")
        self.branch = f"ci-e2e/{tag}-{time.strftime('%Y%m%dT%H%M%S')}"
        self.root = _tmp_root() / self.branch.replace("/", "_")
        self.root.mkdir(parents=True)
        self.work, self.oi = self.root / "work", self.root / "oi"
        _git(self.root, "clone", "--depth", "1", url, str(self.work))
        for k, v in (("user.name", "ci-e2e"), ("user.email", "ci-e2e@example.invalid")):
            _git(self.work, "config", k, v)
        _git(self.work, "checkout", "-q", "-b", self.branch)
        rel = Path("docs/06_quality/OpenItems_Protocol/params.json")
        (self.oi / rel).parent.mkdir(parents=True)
        shutil.copyfile(REPO / rel, self.oi / rel)

    def set_flag(self, flag: str) -> str:
        (self.work / "ci-e2e").mkdir(exist_ok=True)
        (self.work / "ci-e2e" / "flag").write_text(flag + "\n", encoding="utf-8")
        _git(self.work, "add", "ci-e2e/flag")
        _git(self.work, "commit", "-q", "-m", f"ci-e2e: flag={flag}")
        return _git(self.work, "rev-parse", "HEAD")

    def push(self, env: dict | None = None) -> subprocess.CompletedProcess:
        full = {**os.environ, "PYTHONUTF8": "1", "AUTOSDD_AUTOPILOT_HOME": str(self.root / "home"), "AUTOSDD_TRACE_DIR": str(self.root / "trace"), **(env or {})}
        return _run([sys.executable, "-c", _PUSH, str(REPO), str(self.work), self.branch, str(self.oi)], env=full)

    def openitems(self, *args: str) -> subprocess.CompletedProcess:
        return _run([sys.executable, str(REPO / "tools" / "openitems.py"), "--root", str(self.oi), *args], timeout=600)

    def events(self) -> list[dict]:
        path = self.oi / "docs" / "06_quality" / "OpenItems_Event_Ledger.jsonl"
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()] if path.is_file() else []

    def close(self) -> None:
        _run(["git", "-C", str(self.work), "push", "origin", "--delete", self.branch], timeout=300)
        shutil.rmtree(self.root, ignore_errors=True)


def _last(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else ""


@case("RV-AP-CI02", "autopilot-ci", refs=("E2E-CI-1", "AC-CI-02d", "AC-CI-03c", "AC-CI-03h"))
def ci02_red_push_opens_item(ctx: CaseContext) -> None:
    """E2E-CI-1：旗標設紅→真推送→等真 Actions：末行 `ci_fail oi=<id>`；任務書含失敗測試名與 run id；OIR 多一列 check.ci。"""
    w = _World("e2e1")
    try:
        sha = w.set_flag("red")
        proc = w.push()
        last = _last(proc)
        ctx.evidence(f"push rc={proc.returncode} last={last}")
        ctx.check(last.startswith("PUSH_VERDICT=ci_fail oi=OI-"), f"末行應為 ci_fail 且帶 oi：{last}")
        opened = [e for e in w.events() if e["ev"] == "open" and (e.get("check") or {}).get("ci") == sha]
        ctx.check(len(opened) == 1, f"OIR 應恰多一列 check.ci={sha[:12]}：{opened}")
        brief = Path(opened[0].get("brief", ""))
        ctx.check(brief.is_file(), f"任務書不存在：{brief}")
        text = brief.read_text(encoding="utf-8")
        ctx.check("ciwait_e2e_probe" in text, "任務書應含探針失敗測試名")
        ctx.check("run_id=" in text, "任務書應含 run id")
        ctx.check("platform" not in last, "探針只在單一 workflow 紅，不得宣稱 platform")
    finally:
        w.close()


@case("RV-AP-CI05", "autopilot-ci", refs=("E2E-CI-2", "AC-CI-05b", "AC-CI-05d"))
def ci05_only_green_closes(ctx: CaseContext) -> None:
    """E2E-CI-2：紅立案後 `close --by human`／`convert`／`retire` 皆被拒；旗標改綠再推新 SHA，掃一次（驅動器同一判準 sweep-ci）後結案、證據含綠 SHA 與 run id。"""
    w = _World("e2e2")
    try:
        w.set_flag("red")
        last = _last(w.push())
        ctx.check(last.startswith("PUSH_VERDICT=ci_fail oi=OI-"), f"前置：應先紅立案：{last}")
        oid = last.split("oi=")[1].split()[0]
        for args in (("close", oid, "--by", "human", "--evidence", "手動宣稱已修好了"), ("convert", oid, "--kind", "human", "--why", "想繞過 CI 綠才結案", "--human-reason", "x"), ("retire", oid, "--why", "想繞過 CI 綠才結案", "--basis", "x")):
            ctx.check(w.openitems(*args).returncode != 0, f"{args[0]} 對 ci 項應被拒")
        green = w.set_flag("green")
        proc = w.push()
        ctx.evidence(f"green push last={_last(proc)}")
        ctx.check("ci=pass" in _last(proc), f"綠推送應 ok ci=pass：{_last(proc)}")
        closed = [e for e in w.events() if e["ev"] == "close" and e["id"] == oid]
        ctx.check(len(closed) == 1, f"綠後 {oid} 應已結案（push 內 sweep-ci）：{closed}")
        ctx.check(green[:12] in closed[0].get("evidence", ""), f"證據應含綠 SHA：{closed[0]}")
        ctx.check("@" in closed[0].get("evidence", ""), "證據應含 run id@sha")
    finally:
        w.close()


@case("RV-AP-CI07", "autopilot-ci", refs=("E2E-CI-3", "AC-CI-02e", "AC-CI-07a"))
def ci07_unattended_budget_hands_over(ctx: CaseContext) -> None:
    """E2E-CI-3（降階）：`AUTOSDD_UNATTENDED=1`＋harness 上限縮到 11 分鐘 ⇒ 前景預算 B=1 分鐘；真 CI 超過 B ⇒ `ci_pending oi=<id> reason=budget`，OI 留給驅動器。真 `claude -p` 外層不在本載具（見檔頭劃界）。"""
    w = _World("e2e3")
    try:
        sha = w.set_flag("green")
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


@case("RV-AP-CI02B", "autopilot-ci", refs=("E2E-CI-8", "AC-CI-02f"))
def ci02b_bare_push_advisory(ctx: CaseContext) -> None:
    """E2E-CI-8：真裸 `git push origin ci-e2e/<ts>`（旗標紅，不經 autopilot）；待 CI 紅後真跑 pre-push advisory 段（只查該分支、帳走沙盒）：補立案且 hook 段 rc 0。"""
    w = _World("e2e8")
    try:
        sha = w.set_flag("red")
        ctx.check(_run(["git", "-C", str(w.work), "push", "origin", f"{sha}:refs/heads/{w.branch}"], timeout=900).returncode == 0, "裸推應成功")
        _git(w.work, "fetch", "-q", "origin", w.branch)
        _git(w.work, "update-ref", f"refs/remotes/origin/{w.branch}", sha)
        waited = _run([sys.executable, str(REPO / "tools" / "ci_wait.py"), "--commit", sha, "--timeout-min", "20"], cwd=w.work, timeout=1500)
        ctx.check(waited.returncode == 1, f"探針應紅（ci_wait rc=1）：{_last(waited)}")
        text = (REPO / "tools" / "git-hooks" / "pre-push").read_text(encoding="utf-8")
        section = text.split("# ci-advisory-begin\n")[1].split("# ci-advisory-end")[0]
        fwd = lambda p: Path(p).as_posix()  # noqa: E731
        script = w.root / "advisory.sh"
        script.write_text("\n".join([f"TOPLEVEL='{fwd(REPO)}'", f"PY='{fwd(sys.executable)}'", f"export AUTOSDD_CI_ADVISORY_BRANCH='{w.branch}' AUTOSDD_ADVISORY_OI_ROOT='{fwd(w.oi)}'", f"export AUTOSDD_AUTOPILOT_HOME='{fwd(w.root / 'home')}' AUTOSDD_TRACE_DIR='{fwd(w.root / 'trace')}'", "set -uo pipefail", section, "echo ADV_RC=$?", ""]), encoding="utf-8", newline="\n")
        proc = _run([git_bash(), fwd(script)], cwd=REPO, timeout=600)
        out = proc.stdout + proc.stderr
        ctx.evidence(out[-400:])
        ctx.check("ADV_RC=0" in out, "advisory 段必須 rc 0（不擋推送）")
        ctx.check(any(e["ev"] == "open" and (e.get("check") or {}).get("ci") == sha for e in w.events()), "advisory 應補立案")
    finally:
        w.close()
