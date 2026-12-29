"""lost_window 家族（PRD §4.5.16；OI-20261226-019）：主控視窗被砍 ⇒ 真的 `--sentinel-tick` 接回。

RV-LOST1 砍掉替身視窗 ⇒ `-r <sid>` 開替身、只開一次；RV-LOST2 先落 SessionEnd ⇒ 不開窗；
RV-LOST3 同專案另有活替身視窗 ⇒ 不開窗。全部用工具副本沙盒與假 `claude`（除 `seed_session`
那一次 haiku 建逐字稿）。自己起的替身行程只用 `Popen.kill()` 收；開出來的替身睡滿即自行結束。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from lib import proc_identity

from .. import fakeclaude
from ..sandbox import Sandbox
from . import CaseContext, case
from .sentinel import arm, grant_default, tick
from .sessionctl_park import (
    PY,
    axis,
    ensure_fake_claude,
    install_tools,
    park_cleanup,
    seed_session,
    write_quota,
)

_SLEEP = 40
_HOOK = ".claude/hooks/session_end_marker.py"


def _home(sb: Sandbox) -> dict[str, str]:
    """受測行程的家目錄（沙盒內）：視窗登記檔與逐字稿都從這裡讀，看不到也碰不到真機的視窗。"""
    return dict.fromkeys(("USERPROFILE", "HOME"), str(sb.root / "home"))


def _trace(sb: Sandbox) -> list[dict]:
    path = sb.home / "traces" / "autosdd_session_switch.jsonl"
    if not path.is_file():
        return []
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [r for r in rows if str(r.get("event", "")).startswith("lost_window")]


def _hook(ctx: CaseContext, sb: Sandbox, event: str, sid: str, **extra) -> None:
    """經沙盒啟動器跑真的起訖 hook（與 harness 叫起它的形式相同）。"""
    ctx.check((sb.root / _HOOK).is_file(), f"沙盒沒有 {_HOOK}（hook 尚未接線，先套 S62 patch）")
    env = dict(sb.env(_home(sb)), CLAUDE_PROJECT_DIR=str(sb.root), CLAUDE_CODE_ENTRYPOINT="cli")
    payload = json.dumps({"session_id": sid, "hook_event_name": event, **extra})
    done = subprocess.run([PY, str(sb.root / ".claude" / "hooks" / "_hook_launcher.py"), _HOOK],
                          input=payload, text=True, encoding="utf-8", capture_output=True,
                          env=env, cwd=str(sb.root), timeout=60, check=False)
    ctx.check(done.returncode == 0, f"{event} hook rc={done.returncode} {done.stderr[-200:]}")


def _age(transcript: Path) -> None:
    """把逐字稿的時刻改成 15 分鐘前，並以一筆停在 tool_use 的回合收尾（有事沒做完、已靜止）。"""
    then = (datetime.now().astimezone() - timedelta(minutes=15)).isoformat()
    rows = [json.loads(ln) for ln in transcript.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("{")]
    for row in rows:
        if "timestamp" in row:
            row["timestamp"] = then
    rows.append({"type": "assistant", "timestamp": then, "isSidechain": False,
                 "message": {"role": "assistant", "stop_reason": "tool_use", "content": [
                     {"type": "tool_use", "id": "toolu_rv_lost", "name": "PowerShell",
                      "input": {"command": "echo"}}]}})
    transcript.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                          encoding="utf-8", newline="\n")


@contextmanager
def _window(sb: Sandbox, exe: Path, sid: str):
    """起一個替身互動視窗並寫登記檔（procStart 與行程建立時刻全等才算活）。"""
    proc = subprocess.Popen([str(exe), "-r", sid], cwd=str(sb.root), env=sb.env(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    reg = sb.root / "home" / ".claude" / "sessions" / f"{proc.pid}.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps({"pid": proc.pid, "sessionId": sid, "entrypoint": "cli",
                               "procStart": str(proc_identity.created_filetime(proc.pid)),
                               "cwd": str(sb.root)}), encoding="utf-8")
    try:
        yield proc
    finally:
        proc.kill()
        proc.wait(timeout=30)


def _prepare(ctx: CaseContext, sb: Sandbox) -> tuple[Path, Path, Path]:
    install_tools(sb)
    write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
    seeded = seed_session(ctx, sb)
    transcript = sb.root / "home" / ".claude" / "projects" / seeded.parent.name / seeded.name
    transcript.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seeded, transcript)
    exe = ensure_fake_claude(sb)
    fakeclaude.configure(sb.home, "resume_ok", sleep=_SLEEP, projdir=transcript.parent)
    grant_default(sb)
    return transcript, arm(ctx, sb, transcript), exe


def _resumes(sb: Sandbox) -> list[dict]:
    """替身收到的、由哨兵開的接回呼叫（帶提示的那種；本案例自己起的替身視窗沒有提示）。"""
    return [c for c in fakeclaude.calls(sb.home)
            if "-r" in c["argv"] and any("意外中斷" in a for a in c["argv"])]


def _seen_then_killed(ctx: CaseContext, sb: Sandbox, end_reason: str = "") -> Path:
    transcript, plan, exe = _prepare(ctx, sb)
    with _window(sb, exe, sb.sid):
        _hook(ctx, sb, "SessionStart", sb.sid)
        _age(transcript)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        ctx.check(not _resumes(sb), "視窗還活著就被接回")
    if end_reason:
        _hook(ctx, sb, "SessionEnd", sb.sid, reason=end_reason)
    time.sleep(1)
    _age(transcript)
    r = tick(sb, plan, **_home(sb))
    ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
    return plan


@case("RV-LOST1", "lost_window", refs=("§4.5.16", "OI-20261226-019"), sched=True,
      spends_quota=True)
def rv_lost1(ctx: CaseContext) -> None:
    """視窗被砍 ⇒ 以 `-r <sid>` 接回並留痕；下一次巡邏不重開。"""
    sb = ctx.sandbox()
    with park_cleanup(sb):
        plan = _seen_then_killed(ctx, sb)
        ctx.check(len(_resumes(sb)) == 1, f"沒有接回一次：{fakeclaude.calls(sb.home)} {_trace(sb)}")
        ctx.check(sb.sid in _resumes(sb)[0]["argv"], "接回的不是原 sid")
        ctx.check(any(e["event"] == "lost_window_resumed" for e in _trace(sb)), f"{_trace(sb)}")
        tick(sb, plan, **_home(sb))
        ctx.check(len(_resumes(sb)) == 1, "第二次巡邏又開了一個")


@case("RV-LOST2", "lost_window", refs=("§4.5.16", "OI-20261226-019"), sched=True,
      spends_quota=True)
def rv_lost2(ctx: CaseContext) -> None:
    """人關的（SessionEnd）⇒ 不開窗、有痕跡。"""
    sb = ctx.sandbox()
    with park_cleanup(sb):
        _seen_then_killed(ctx, sb, "prompt_input_exit")
        ctx.check(not _resumes(sb), f"人關的被接回：{fakeclaude.calls(sb.home)}")
        # OI-20261229-003：判決在 tick 入口（哨兵整支收場），不再走到 lost_window 的跳過痕跡
        logged = [ln for p in (sb.root / "tmp").glob(f"*{sb.sid}*.jsonl")
                  for ln in p.read_text(encoding="utf-8").splitlines()]
        ctx.check(any("sentinel_closed_by_human" in ln for ln in logged), f"{logged[-5:]}")


@case("RV-LOST3", "lost_window", refs=("§4.5.16", "OI-20261226-019"), sched=True,
      spends_quota=True)
def rv_lost3(ctx: CaseContext) -> None:
    """同專案另有活視窗 ⇒ 不開窗、有痕跡。"""
    sb = ctx.sandbox()
    other = "0f0f0f0f-1111-4222-8333-444444444444"
    with park_cleanup(sb), _window(sb, ensure_fake_claude(sb), other):
        _seen_then_killed(ctx, sb)
        ctx.check(not _resumes(sb), f"雙駕駛：{fakeclaude.calls(sb.home)}")
        ctx.check(any(e.get("reason") == "other_window" for e in _trace(sb)), f"{_trace(sb)}")
