"""RV-AP-MG01（TCS-Autopilot AC-MG-01j；ADR-XPLAT-019 合入自動記帳；OI-20261207-005）。

載具：真 `git clone` 本 repo 當主樹、真 `git worktree` 代理分支、真 `merge()` 與真 `repin()`
（兩次收集、ONBOARDING 同步、自行提交）；只有兩樣替身——20 分鐘全套與非綠守衛（拋棄式 repo
沒有 GitHub 可問）。不推送、不起 claude；收尾刪暫存目錄。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

from lib.autopilot import carrier, redgate, testdelta
from lib.autopilot import merge as mg
from lib.autopilot import repin as rp

from ..sandbox import REPO
from . import CaseContext, case

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SAMPLE = "tools/tests/test_zz_rv_mg01.py"
BODY = ("import unittest\n\n\nclass Mg01(unittest.TestCase):\n"
        + "".join(f"    def test_{i}(self):\n        pass\n\n" for i in range(3)))
REASON = "移除測試：演練用的暫時測試，沒有要守的行為"
ENV = {"GIT_AUTHOR_NAME": "rv", "GIT_AUTHOR_EMAIL": "rv@example.invalid",
       "GIT_COMMITTER_NAME": "rv", "GIT_COMMITTER_EMAIL": "rv@example.invalid"}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8", errors="replace",
        env={**os.environ, **ENV}, check=True, creationflags=NOWIN).stdout.strip()


def _min_tests(tree: Path) -> int:
    src = (tree / rp.RUNNER).read_text(encoding="utf-8")
    return int(re.search(r"^MIN_TESTS = (\d+)", src, re.M).group(1))


class _World:
    """主樹（clone 本 repo）：先把 MIN_TESTS 校成本樹實收，讓起點自洽。"""

    def __init__(self, ctx: CaseContext) -> None:
        root = ctx.tmpdir("rv_ap_mg01_")
        self.main, self.home, self.tmp = root / "main", root / "home", root / "tmp"
        self.root = root
        self.tmp.mkdir()
        subprocess.run(["git", "clone", "-q", str(REPO), str(self.main)], check=True,
                       capture_output=True, creationflags=NOWIN)
        _git(self.main, "checkout", "-q", "-B", "main")
        snap = testdelta.probe(self.main, dict(os.environ), sys.executable, floors=False)
        ctx.check("ids" in snap and not snap["errors"],
                  f"起點收集失敗：{snap.get('failed') or snap.get('errors')}")
        self.count = snap["count"]
        rp.apply_min_tests(self.main, self.count, may_lower=True)
        if _git(self.main, "status", "--porcelain", "--untracked-files=no"):
            _git(self.main, "commit", "-q", "-am", "rv: MIN_TESTS 校成起點實收")

    def agent(self, name: str) -> Path:
        wt = self.root / f"wt-{name}"
        _git(self.main, "worktree", "add", "-q", "-b", f"worktree-agent-{name}", str(wt), "HEAD")
        return wt

    def merge(self, name: str) -> mg.MergeResult:
        return mg.merge(
            f"worktree-agent-{name}", main=self.main, home=self.home, tmp_root=self.tmp,
            suite=lambda clone, env, stdin, log: mg.SuiteResult(0, [], "替身全套"),
            repin=rp.repin, venv_src=carrier.venv_source(carrier.main_root(REPO)),
            base_env={**os.environ, **ENV})

    def record(self, since: str) -> str:
        return _git(self.main, "log", "--format=%B", "--grep=合入紀錄", f"{since}..main")


@case("RV-AP-MG01", "autopilot-mg", refs=("AC-MG-01g", "AC-MG-01j"))
def mg01_merge_tool_does_the_bookkeeping(ctx: CaseContext) -> None:
    """加測試自動記帳；刪類別沒交代被擋且點名；補一行交代就合入且紀錄留名與理由。"""
    with mock.patch.object(redgate, "ask", return_value=redgate.PASS):
        w = _World(ctx)
        # ① 加三支測試
        start = _git(w.main, "rev-parse", "HEAD")
        wt = w.agent("add")
        (wt / SAMPLE).write_text(BODY, encoding="utf-8", newline="\n")
        _git(wt, "add", "-A")
        _git(wt, "commit", "-q", "-m", "test: 加三支 (OI-20261207-005)")
        res = w.merge("add")
        ctx.evidence(f"① {res.line} {res.detail[:3]}")
        ctx.check(res.verdict == "ok", f"① 應合入：{res.line} {res.detail}")
        rec = w.record(start)
        want = w.count + 3
        ctx.evidence(f"① 紀錄：{rec}")
        ctx.check(f"測試 {w.count}→{want}" in rec, f"① 紀錄缺支數 {w.count}→{want}：{rec}")
        onboarding = (w.main / "ONBOARDING.md").read_text(encoding="utf-8")
        row = next(ln for ln in onboarding.splitlines() if "rootunit-baseline-live:" in ln)
        ctx.check(_min_tests(w.main) == want and f"{want} tests" in row,
                  f"① MIN_TESTS={_min_tests(w.main)} 與 ONBOARDING 應同為 {want}：{row[:200]}")
        ctx.check(_git(w.main, "status", "--porcelain", "--untracked-files=no") == "", "① 主樹髒")
        # ② 刪掉整個類別、沒寫理由
        before = _git(w.main, "rev-parse", "HEAD")
        wt = w.agent("drop")
        _git(wt, "rm", "-q", SAMPLE)
        _git(wt, "commit", "-q", "-m", "test: 刪掉 (OI-20261207-005)")
        res = w.merge("drop")
        ctx.evidence(f"② {res.line} {res.detail}")
        ctx.check(res.verdict == "repin_blocked", f"② 應擋下：{res.line} {res.detail}")
        ctx.check(any("test_zz_rv_mg01.Mg01 3→0" in d for d in res.detail), f"② 沒點名：{res.detail}")  # noqa: E501
        ctx.check(_git(w.main, "rev-parse", "HEAD") == before, "② main 不得移動")
        # ③ 補一筆空提交寫理由
        _git(wt, "commit", "-q", "--allow-empty", "-m", "test: 交代", "-m", REASON)
        res = w.merge("drop")
        ctx.evidence(f"③ {res.line} {res.detail[:3]}")
        ctx.check(res.verdict == "ok", f"③ 應合入：{res.line} {res.detail}")
        rec = w.record(before)
        ctx.evidence(f"③ 紀錄：{rec}")
        ctx.check("test_zz_rv_mg01.Mg01 3→0" in rec and REASON in rec, f"③ 紀錄缺類別或理由：{rec}")
        ctx.check(_min_tests(w.main) == w.count, f"③ MIN_TESTS 應回到 {w.count}")
