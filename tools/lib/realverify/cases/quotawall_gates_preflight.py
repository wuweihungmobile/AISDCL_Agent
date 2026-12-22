# ruff: noqa: E501
"""quotawall 閘門面：RV-QW35（E2E-QW-35，REQ-QW-80／81）——沙盒內跑真 `tools/realverify.py run`。

沙盒＝工具複本＋三支示範案例模組；`claude` 由 PATH 最前的 `claude.cmd` 替身扮演（只記呼叫、印指定字樣、rc 1）。
內層行程的 `USERPROFILE`／`HOME` 指沙盒 ⇒ 內層的租約帳、halt 標記、逐字稿都在沙盒內，碰不到真機。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from ..sandbox import Sandbox, autosdd_under
from . import CaseContext, case
from .prd_px_lib import ev
from .quotawall_gates_lib import NOWIN, gate_env, gate_sandbox, set_reading

WALL_LINE = "You've hit your session limit · resets 7pm (Asia/Taipei)"  # harness 原文形（母體見 quota_limits 註解）
DEMO = '''\
from . import case


@case("RV-ZZ90", "rvdemo", spends_quota=True)
def rv_zz90(ctx):
    ctx.run_claude(ctx.sandbox(probe_hooks=False), "x", timeout_s=60)


@case("RV-ZZ91", "rvdemo", spends_quota=True)
def rv_zz91(ctx):
    r = ctx.run_claude(ctx.sandbox(probe_hooks=False), "x", timeout_s=60)
    ctx.check(r.rc == 0, f"claude rc={r.rc}")
'''
STUB = '''\
@echo off
echo called>>"%~dp0calls.log"
if exist "%~dp0mark.flag" (
  mkdir "%USERPROFILE%\\.autosdd\\traces" 2>nul
  echo {}>"%USERPROFILE%\\.autosdd\\traces\\halt_rvdemo.json"
)
type "%~dp0out.txt"
exit /b 1
'''


def _inner(ctx: CaseContext, sb: Sandbox, stub: Path, case_id: str, *, pct: float, out: str, mark: bool, tag: str) -> tuple[str, int]:
    """內層真 `realverify run --case`；回 (輸出, 替身被呼叫次數)。"""
    set_reading(sb, {"five_hour": (pct, 150)})
    (stub / "out.txt").write_text(out + "\n", encoding="utf-8")
    (stub / "calls.log").unlink(missing_ok=True)
    flag = stub / "mark.flag"
    flag.write_text("1", encoding="utf-8") if mark else flag.unlink(missing_ok=True)
    env = gate_env(sb, USERPROFILE=str(sb.root / "tmp" / "home"), HOME=str(sb.root / "tmp" / "home"))
    env["PATH"] = str(stub) + os.pathsep + env.get("PATH", "")
    r = subprocess.run([sys.executable, str(sb.root / "tools" / "realverify.py"), "run", "--case", case_id], cwd=str(sb.root), env=env,  # noqa: S603
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, creationflags=NOWIN)
    log = stub / "calls.log"
    calls = len(log.read_text(encoding="utf-8", errors="replace").splitlines()) if log.is_file() else 0
    head = next((ln for ln in r.stdout.splitlines() if ln.startswith("[")), "")
    ctx.evidence(f"{tag} rc={r.returncode} claude呼叫={calls} {head[:200]!r} {r.stderr[-200:]!r}")
    return r.stdout, calls


def _status(out: str) -> str:
    return next((ln for ln in out.splitlines() if ln.startswith(("[PASS]", "[FAIL]", "[ENV "))), "")


@case("RV-QW35", "quotawall", refs=("E2E-QW-35", "REQ-QW-80", "REQ-QW-81"), spends_quota=False)
def rv_qw35(ctx: CaseContext) -> None:
    """E2E-QW-35：(a) close 讀數＋`spends_quota` 案例 ⇒ 整批 env `QUOTA-PREFLIGHT`、替身 0 次呼叫；(b) 替身印撞額度字樣且 rc≠0 ⇒ env；
    (b2) 無字樣、halt 標記晚於開跑 ⇒ env；(c) 無字樣、halt 標記早於開跑 ⇒ fail。"""
    sb = gate_sandbox(ctx, ())
    sb.write_file("tools/lib/realverify/cases/rv_demo_quota.py", DEMO)
    stub = sb.root / "tmp" / "stub"
    (stub).mkdir(parents=True, exist_ok=True)
    (sb.root / "tmp" / "home").mkdir(exist_ok=True)
    (stub / "claude.cmd").write_text(STUB, encoding="ascii", newline="\r\n")
    bad: list[str] = []
    out, calls = _inner(ctx, sb, stub, "RV-ZZ90", pct=93, out="ordinary", mark=False, tag="a")
    if not (_status(out).startswith("[ENV ]") and "QUOTA-PREFLIGHT" in _status(out)) or calls != 0:
        bad.append(f"(a) 期望 env QUOTA-PREFLIGHT 且 claude 0 次：{_status(out)!r} 呼叫={calls}")
    out, calls = _inner(ctx, sb, stub, "RV-ZZ91", pct=20, out=WALL_LINE, mark=False, tag="b")
    if not (_status(out).startswith("[ENV ]") and "quota-wall" in _status(out)) or calls != 1:
        bad.append(f"(b) 撞額度字樣且 rc≠0 期望 env quota-wall：{_status(out)!r} 呼叫={calls}")
    out, calls = _inner(ctx, sb, stub, "RV-ZZ91", pct=20, out="boom", mark=True, tag="b2")
    if not (_status(out).startswith("[ENV ]") and "quota-wall" in _status(out)) or calls != 1:
        bad.append(f"(b2) halt 標記晚於開跑期望 env quota-wall：{_status(out)!r} 呼叫={calls}")
    old = autosdd_under(sb.root / "tmp" / "home") / "traces" / "halt_rvdemo.json"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("{}", encoding="utf-8")
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    out, calls = _inner(ctx, sb, stub, "RV-ZZ91", pct=20, out="boom", mark=False, tag="c")
    if not _status(out).startswith("[FAIL]") or calls != 1:
        bad.append(f"(c) 無字樣、halt 標記早於開跑期望 fail：{_status(out)!r} 呼叫={calls}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-35 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw35_preflight", "(a) QUOTA-PREFLIGHT 且 0 次呼叫；(b)(b2) env quota-wall；(c) fail")
