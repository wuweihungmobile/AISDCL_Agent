"""no_main_agent 家族（OI-20261229-003）：沒有主 Agent 在，任何排程都不得自己起 `claude`。

事故重放與停止：
RV-NMA1 人關掉視窗後撞線、reset 已過 ⇒ 真的 `--sentinel-tick` 解除自己、不起 claude；
RV-NMA2 park 待命中人關視窗 ⇒ park 一併取消、排程拆掉；
RV-NMA3 `sessionctl stop` 之後排程器裡沒有東西、下一次巡邏也不重掛；
RV-NMA4 視窗早就不在（無 SessionEnd）而撞線已過 reset ⇒ 交接＋解除。

全部在工具副本沙盒、真排程器、沙盒 sid；逐字稿是本檔合成的（**不起任何真 claude**，假 claude 只當
「有沒有人叫它」的偵測器）。收尾依完整沙盒 sid 拆排程。
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from .. import fakeclaude
from ..sandbox import Sandbox, write_excludes
from . import CaseContext, case
from .sentinel import append_limit_event, arm, grant_default, task_name, tick
from .sessionctl_park import (
    PY,
    axis,
    ctl,
    ensure_fake_claude,
    get_task,
    install_tools,
    iso_in,
    make_package,
    park_cleanup,
    read_marker,
    write_quota,
)

_HOOK = ".claude/hooks/session_end_marker.py"


def _home(sb: Sandbox) -> dict[str, str]:
    """受測行程的家目錄（沙盒內）：視窗登記檔讀不到真機的視窗。"""
    return dict.fromkeys(("USERPROFILE", "HOME"), str(sb.home / "userhome"))


def _hook(ctx: CaseContext, sb: Sandbox, event: str, **extra) -> None:
    env = dict(sb.env(_home(sb)), CLAUDE_PROJECT_DIR=str(sb.root), CLAUDE_CODE_ENTRYPOINT="cli")
    payload = json.dumps({"session_id": sb.sid, "hook_event_name": event, **extra})
    done = subprocess.run([PY, str(sb.root / ".claude" / "hooks" / "_hook_launcher.py"), _HOOK],
                          input=payload, text=True, encoding="utf-8", capture_output=True,
                          env=env, cwd=str(sb.root), timeout=60, check=False)
    ctx.check(done.returncode == 0, f"{event} hook rc={done.returncode} {done.stderr[-200:]}")


def _synthetic_transcript(sb: Sandbox) -> Path:
    """合成一份沙盒逐字稿（一輪人類提問＋AI 回合），不起任何 claude。"""
    path = sb.home / "userhome" / ".claude" / "projects" / "nma-sandbox" / f"{sb.sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    then = (datetime.now().astimezone() - timedelta(minutes=30)).isoformat()
    base = {"sessionId": sb.sid, "cwd": str(sb.root), "isSidechain": False, "timestamp": then}
    rows = [dict(base, type="user", uuid="00000000-0000-4000-8000-000000000001",
                 message={"role": "user", "content": "繼續做 NMA 案例"}),
            dict(base, type="assistant", uuid="00000000-0000-4000-8000-000000000002",
                 message={"role": "assistant", "id": "msg_nma_1", "model": "claude-opus-5-6",
                          "stop_reason": "end_turn",
                          "usage": {"input_tokens": 100, "output_tokens": 10,
                                    "cache_read_input_tokens": 1000},
                          "content": [{"type": "text", "text": "好"}]})]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8", newline="\n")
    return path


def _hit_wall(transcript: Path) -> None:
    """植入 20 分鐘前的撞線記錄，reset 時刻在 5 分鐘前（＝事故當時的形態）。"""
    target = datetime.now().astimezone() - timedelta(minutes=5)
    stamp = f"{(target.hour % 12) or 12}:{target.minute:02d}{'am' if target.hour < 12 else 'pm'}"
    append_limit_event(transcript, datetime.now().astimezone() - timedelta(minutes=20),
                       f"You've hit your session limit · resets {stamp}")


def _setup(ctx: CaseContext, sb: Sandbox) -> tuple[Path, Path]:
    install_tools(sb)
    write_excludes(sb.root, ("/userhome/",))  # 假家目錄不算工作樹變更（park 前置要乾淨）
    (sb.home / "userhome" / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)  # 沒視窗
    write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
    transcript = _synthetic_transcript(sb)
    ensure_fake_claude(sb)
    fakeclaude.configure(sb.home, "fail")
    grant_default(sb)
    return transcript, arm(ctx, sb, transcript)


def _events(sb: Sandbox) -> list[str]:
    log = sorted((sb.root / "tmp").glob(f"*{sb.sid}*.jsonl"))
    rows = [json.loads(ln) for p in log for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("{")]
    return [str(r.get("event")) for r in rows]


def _handbacks(sb: Sandbox) -> list[Path]:
    return sorted(sb.home.rglob(f"{sb.sid}_no_main_window.md"))


def _assert_silent_and_gone(ctx: CaseContext, sb: Sandbox, event: str) -> None:
    ctx.check(get_task(task_name(sb)) is None, f"哨兵排程還在：{get_task(task_name(sb))}")
    ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
    ctx.check(event in _events(sb), f"痕跡缺 {event}：{_events(sb)}")
    ctx.check(bool(_handbacks(sb)), "沒有留交接")


@case("RV-NMA1", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma1(ctx: CaseContext) -> None:
    """事故重放：人關視窗 → 撞線且 reset 已過 → 真哨兵巡邏 ⇒ 解除、不起 claude、只留交接。"""
    sb = ctx.sandbox(probe_hooks=False)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stdout[-300:]}{r.stderr[-300:]}")
        _assert_silent_and_gone(ctx, sb, "sentinel_closed_by_human")
        ctx.evidence(f"RV-NMA1 事件 {_events(sb)}")


@case("RV-NMA2", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma2(ctx: CaseContext) -> None:
    """park 待命中人關視窗 ⇒ 巡邏把 park 標記改 cancelled、拆 park 與哨兵排程。"""
    sb = ctx.sandbox(probe_hooks=False)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        pkg = make_package(ctx, sb)
        parked = ctl(sb, "park", "--session-id", sb.sid, "--pkg", str(pkg), "--at", iso_in(600),
                     "--next-est", "99")  # 沙盒額度很寬，顯式說下一棒放不下才掛得上
        ctx.check(parked.returncode == 0, f"park rc={parked.returncode} {parked.stderr[-300:]}")
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(marker is not None and marker["status"] == "armed", f"park 沒掛上：{marker}")
        label = marker["jobs"][0]["label"]
        ctx.check(get_task(label) is not None, f"park 排程查不到 {label}")
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        after = read_marker(sb.sid, sb.home / "traces")
        ctx.check(after is not None and after["status"] == "cancelled", f"park 標記：{after}")
        ctx.check(get_task(label) is None, f"park 排程還在：{label}")
        _assert_silent_and_gone(ctx, sb, "sentinel_closed_by_human")


@case("RV-NMA3", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma3(ctx: CaseContext) -> None:
    """`sessionctl stop` ⇒ 排程器裡沒有本 sid 的工作；之後的巡邏（模擬父行程收尾）也掛不回來。"""
    sb = ctx.sandbox(probe_hooks=False)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        ctx.check(get_task(task_name(sb)) is not None, "前置：哨兵沒掛上")
        stopped = ctl(sb, "stop", "--window", sb.sid)
        ctx.check(stopped.returncode == 0, f"stop rc={stopped.returncode} {stopped.stderr[-300:]}")
        ctx.check(get_task(task_name(sb)) is None, "stop 之後哨兵排程還在")
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb))  # 事故 4 秒後那一次：父行程收尾又跑了一輪
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        _assert_silent_and_gone(ctx, sb, "sentinel_closed_by_human")


@case("RV-NMA4", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma4(ctx: CaseContext) -> None:
    """沒有任何結束紀錄、視窗早就不在、撞線 reset 已過 ⇒ 不探測、交接、解除（門關著）。"""
    sb = ctx.sandbox(probe_hooks=False)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        _assert_silent_and_gone(ctx, sb, "sentinel_no_main_window")
