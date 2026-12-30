# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""no_main_agent 家族（哨兵以外的站點；OI-20261229-003）：沒有主 Agent 在，任何排程不得自己起 claude。

RV-NMA-S1 引擎續跑工作到點、RV-NMA-S2 未結項驅動器到點、RV-NMA-S3 CI 派修排程安裝、RV-NMA-S4 自我精進巡邏到期。
載具：沙盒工具副本＋真行程＋真 schtasks（只用沙盒 sid，結束由帳撤除）＋假 claude（被叫到就會記一筆）。
四案都不帶放行開關（`AUTOSDD_HEADLESS_AUTOSTART`），也不起真 claude。
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from .. import sched
from ..sandbox import REPO, write_excludes
from . import CaseContext, case
from .sessionctl_park import PY, ctl_env, ps, run, task_gone
from .sideeffect_lib import calls, ends_with_sweep, iso_at, new_box

SPENDS_CLAUDE_TOKENS = False  # 四案都只叫假 claude
_SWITCH = "AUTOSDD_HEADLESS_AUTOSTART"
_OI_PROTOCOL = Path("docs") / "06_quality" / "OpenItems_Protocol"


def _env(sb, extra: dict | None = None) -> dict:
    env = ctl_env(sb, extra=extra)
    env.pop(_SWITCH, None)  # 案例驗的是預設值；跑案例的殼若帶著開關也不得放行
    env["PATH"] = str(sb.home / "bin") + ";" + env.get("PATH", "")
    return env


def _tasks_with(root: Path) -> list[str]:
    r = str(root).lower()
    return sorted(n for n, action in sched.list_actions("AutoSDD_*").items() if r in action.lower())


def _fire_and_wait(ctx: CaseContext, task: str, seconds: float = 120) -> None:
    rc, out = ps(f"Start-ScheduledTask -TaskName '{task}' -ErrorAction Stop")
    ctx.check(rc == 0, f"叫不起排程 {task}：{out[:200]}")
    deadline = time.time() + seconds
    while time.time() < deadline:
        if task_gone(task):
            return
        time.sleep(3)
    ctx.check(False, f"到點工作 {seconds:.0f} 秒內沒有自拆：{task}")


def _rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


@case("RV-NMA-S1", "no_main_agent", sched=True, spends_quota=False)
@ends_with_sweep
def rv_nma_s1(ctx: CaseContext) -> None:
    """引擎續跑工作到點：不跑引擎、不叫 claude、寫下次開場簡報看得到的交接、自拆；登記時就說清楚只會通知。"""
    sb, _exe = new_box(ctx)
    ctx.grant_side_effects(sb, minutes=30, window=False)
    pb = sb.home / "pb.yaml"
    pb.write_text("name: rv-nma\nsteps: []\n", encoding="utf-8")
    at = datetime.now().astimezone() + timedelta(minutes=10)
    got = run([PY, str(sb.root / "tools" / "lib" / "engine_resume_job.py"), "--playbook", str(pb), "--at", iso_at(at), "--cwd", str(sb.root)],
              cwd=sb.root, env=_env(sb), timeout=180)
    ctx.check(got.returncode == 0 and "只會通知" in got.stdout, f"登記應成功並說明只會通知：rc={got.returncode} {got.stdout[-300:]} {got.stderr[-300:]}")
    tasks = _tasks_with(sb.root)
    ctx.check(len(tasks) == 1, f"應恰有一支沙盒引擎續跑工作：{tasks}")
    ctx.sched_track(tasks[0])
    _fire_and_wait(ctx, tasks[0])
    events = [r["event"] for r in _rows(sb.home / "traces" / "autosdd_engine_resume.jsonl")]
    ctx.check("handed_to_main" in events and "job_done" not in events, f"應交給主控且沒跑引擎：{events}")
    noted = _rows(sb.home / "traces" / "autosdd_unattended_outcome.jsonl")
    ctx.check(bool(noted) and "-m autoclaude" in noted[-1]["reason"], f"沒有留下交接：{noted}")
    ctx.check(not calls(sb), f"假 claude 被叫到：{calls(sb)}")
    ctx.evidence(f"{tasks[0]} 到點：handed_to_main、自拆、假 claude 0 次")


@case("RV-NMA-S2", "no_main_agent", sched=True, spends_quota=False)
@ends_with_sweep
def rv_nma_s2(ctx: CaseContext) -> None:
    """未結項驅動器到點、項目要花 token：改成 work 進主控積壓，沒有 start／attempt、排程自拆。"""
    sb, _exe = new_box(ctx)
    write_excludes(sb.root, ("/docs/", "/env.shared"))
    shutil.copytree(REPO / _OI_PROTOCOL, sb.root / _OI_PROTOCOL)
    ctx.grant_side_effects(sb, minutes=30, window=False)
    (sb.root / "env.shared").write_text("OPENITEMS_HELM=autoclaude\n", encoding="utf-8")  # E2E-NMA-13
    tool = str(sb.root / "tools" / "openitems.py")
    opened = run([PY, tool, "--root", str(sb.root), "open", "--title", "rv nma", "--source",
                  "docs/03_testing/contracts/TCS-SideEffectIsolation-20261120.md#E2E-SE-06", "--scope", "sandbox",
                  "--kind", "auto", "--check", json.dumps({"realverify": "RV-L1"}), "--by", "human"],
                 cwd=sb.root, env=_env(sb), timeout=120)
    ctx.check(opened.returncode == 0, f"open 失敗：{opened.stdout[-200:]} {opened.stderr[-300:]}")
    oid = next(w for w in opened.stdout.split() if w.startswith("OI-"))
    at = datetime.now().astimezone() + timedelta(minutes=10)
    driven = run([PY, tool, "--root", str(sb.root), "drive", oid, "--at", iso_at(at)], cwd=sb.root, env=_env(sb), timeout=180)
    ctx.check(driven.returncode == 0, f"drive 失敗：{driven.stderr[-300:]}")
    tasks = _tasks_with(sb.root)
    ctx.check(len(tasks) == 1, f"應恰有一支沙盒驅動器工作：{tasks}")
    ctx.sched_track(tasks[0])
    _fire_and_wait(ctx, tasks[0])
    events = [e for e in _rows(next((sb.root / "docs" / "06_quality").glob("OpenItems_Event_Ledger.jsonl"))) if e["id"] == oid]
    names = [e["ev"] for e in events]
    ctx.check(names[-1:] == ["convert"] and events[-1]["kind"] == "work", f"應交給主控（convert→work）：{names}")
    ctx.check("start" not in names and "attempt" not in names, f"不得起跑、不得耗嘗試次數：{names}")
    ctx.check(not calls(sb), f"假 claude 被叫到：{calls(sb)}")
    ctx.evidence(f"{oid} 到點：convert→work、排程自拆、假 claude 0 次")


@case("RV-NMA-S3", "no_main_agent", sched=True, spends_quota=False)
@ends_with_sweep
def rv_nma_s3(ctx: CaseContext) -> None:
    """CI 派修排程：門關著時安裝被拒、排程器裡沒有任何沙盒的工作。不打 GitHub。"""
    sb, _exe = new_box(ctx)
    ctx.grant_side_effects(sb, minutes=15, window=False)
    got = run([PY, str(sb.root / "tools" / "ci_wait.py"), "--board-dispatch-install"], cwd=sb.root, env=_env(sb), timeout=180)
    ctx.check(got.returncode != 0 and "no_main_agent" in got.stdout, f"安裝應被拒：rc={got.returncode} {got.stdout[-300:]} {got.stderr[-300:]}")
    ctx.check(not _tasks_with(sb.root), f"不得有沙盒工作：{_tasks_with(sb.root)}")
    ctx.check(not calls(sb), f"假 claude 被叫到：{calls(sb)}")
    ctx.evidence(got.stdout.strip().splitlines()[-1])


@case("RV-NMA-S4", "no_main_agent", spends_quota=False)
def rv_nma_s4(ctx: CaseContext) -> None:
    """自我精進巡邏到期（用本 repo 的帳本副本、三天後的時刻、dry-run）：判 `no-main-agent`，不開運轉。"""
    sb, exe = new_box(ctx)
    ctx.grant_side_effects(sb, minutes=15, window=False)
    shutil.copytree(REPO / "docs" / "06_quality", sb.root / "docs" / "06_quality", dirs_exist_ok=True)
    later = (datetime.now().astimezone() + timedelta(days=3)).isoformat(timespec="seconds")
    env = _env(sb, {"AUTOSDD_SI_DIR": str(sb.home / "si")})
    got = run([PY, str(sb.root / "tools" / "selfimproving.py"), "patrol", "--repo", str(sb.root), "--now", later, "--dry-run", "--claude", str(exe)],
              cwd=sb.root, env=env, timeout=300)
    ctx.check(got.returncode == 0 and "no-main-agent" in got.stdout, f"應判 no-main-agent：rc={got.returncode} {got.stdout[-500:]} {got.stderr[-300:]}")
    ctx.check("run-open" not in got.stdout, f"不得打算開運轉：{got.stdout[-500:]}")
    ctx.check(not calls(sb), f"假 claude 被叫到：{calls(sb)}")
    ctx.evidence(got.stdout.strip().replace("\n", "｜")[:400])
