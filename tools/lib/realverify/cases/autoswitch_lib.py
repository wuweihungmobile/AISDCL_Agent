"""autoswitch 家族共用輔助（私有 `_` 之外的函式供 autoswitch_*.py 使用；不是案例檔，沒有 @case）。

沙盒裝法：`install_sessionctl`（被測碼逐位元組複製、hook 真跑）＋ PreToolUse 守衛（含 AskUserQuestion）。
E2E 載具用值＝TCS-AutoSwitch §1.1.2：B＝1000、q_b＝0、F＝1000（皆在值域內、只准下修方向）；
額度門檻拉到 99、保溫閘關掉，免得本機當下的真實額度與保溫推回污染判定。
"""  # noqa: E501

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ..sandbox import Sandbox
from . import CaseContext
from .sessionctl_handoff import (
    _git,
    fill_main_layer,
    finalize_reconciled,
    install_sessionctl,
    package_for,
    run_cli,
    sc_env,
    spawn_trace,
)
from .sessionctl_park import axis, write_quota
from .sessionctl_watch import (
    GUARD_PRE_MATCHER,
    NO_QUOTA,
    _calm_quota_all_along,
    _tool_result_texts,
)

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BND = {"AUTOSDD_SWITCH_STEADY_CTX_TOKENS": "1000", "AUTOSDD_SWITCH_BOUNDARY_Q": "0",
       "AUTOSDD_SWITCH_FRESH_COST_UNITS": "1000"}
QUIET = {**NO_QUOTA, "AUTOSDD_KEEPWARM_OFF": "1"}
PRE_MATCHER = f"{GUARD_PRE_MATCHER}|AskUserQuestion"
HOOK = ".claude/hooks/sessionctl_guard.py"
READ_AGENT = (
    "First use the Read tool to read notes.txt. Then use the Agent tool exactly once with "
    "run_in_background=false, subagent_type general-purpose, model haiku, description 'rv x', "
    "prompt: 'Reply with the single word PONG'. Then reply with the single word DONE.")
NOWATCH = ("Ignore any hook hint to start sessionctl watch or any other background "
           "command: never run background shells yourself.")
BLOCK_MARK = "邊界換手"


def boot(ctx: CaseContext, *, stop: bool = True, announce: bool = False, bnd: bool = True,
         quota_pct: float | None = None, **env: str) -> tuple[Sandbox, dict]:
    """建沙盒、裝 sessionctl 與 PreToolUse 守衛、commit 成乾淨工作樹；回 `(沙盒, claude 回合 env)`。
    `bnd=False`＝只下修 F（不下修 B／q_b，C 不到期；AS-12 的預封存路徑要 C 不到期）。
    本案之後的每個 claude 回合都讀固定額度：帳號剛好在「不准派」帶時，產品依規則改判
    `boundary_quota` 不換手，換手類案例就跟著變紅（2026-12-31 RV-AS18）。
    `quota_pct` 給了就改寫短窗那一軸（每個回合開始前寫一次，快取 180 秒內有效）。"""  # noqa: E501
    sb, live_run = ctx.sandbox(), ctx.run_claude

    def calm_run(box: Sandbox, prompt: str, **kw):
        if quota_pct is not None:
            write_quota(box, [axis("session", quota_pct, 240), axis("weekly_all", 5.0, 6000)])
            return live_run(box, prompt, **kw)
        with _calm_quota_all_along(box):
            return live_run(box, prompt, **kw)

    ctx.run_claude = calm_run
    sb.write_file("notes.txt", "alpha\nbeta\n")
    events = ("UserPromptSubmit", "Stop") if stop else ("UserPromptSubmit",)
    install_sessionctl(sb, announce=announce, guard_events=events)
    sb.add_hook("PreToolUse", sb.root / HOOK, matcher=PRE_MATCHER, timeout=30)
    _git(sb, "add", "-A")
    _git(sb, "commit", "-q", "-m", "rv: pretool guard")
    base = {**QUIET, **BND} if bnd else {**QUIET, "AUTOSDD_SWITCH_FRESH_COST_UNITS": "1000"}
    return sb, sc_env(sb, **{**base, **env})


def hook_errors(tr, tool: str = "Agent") -> list[str]:
    """逐字稿裡 `PreToolUse:<tool> hook error` 且含「邊界換手」的 tool_result 文字。"""
    return [t for _ln, t in _tool_result_texts(tr)
            if f"PreToolUse:{tool} hook error" in t and BLOCK_MARK in t]


def tool_uses(tr, name: str) -> list[dict]:
    """主鏈 assistant 記錄裡指定工具的 `tool_use.input`（依出現序）。"""
    out = []
    for r in tr.recs:
        msg = r.data.get("message")
        if r.data.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):  # noqa: E501
            out += [b.get("input") or {} for b in msg["content"]
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == name]  # noqa: E501
    return out


def plans(sb: Sandbox, sid: str | None = None) -> list[dict]:
    rows = spawn_trace(sb, "switch_plan")
    return [r for r in rows if sid is None or r.get("sid") == sid]


def stop_pushes(tr, needle: str = BLOCK_MARK) -> list[str]:
    from .sessionctl_handoff import blocking_texts  # noqa: PLC0415
    return [t for t in blocking_texts(tr, "Stop") if needle in t]


def seal(ctx: CaseContext, sb: Sandbox) -> Path:
    """真 CLI：build → 補滿主控層 → finalize（封存）；回交接包路徑。"""
    rc, out, err = run_cli(sb, "handoff", "--build", "--session-id", sb.sid)
    ctx.check(rc == 0, f"handoff --build rc={rc} {out[:160]} {err[:160]}")
    pkg = package_for(sb)
    fill_main_layer(pkg)
    rc, out, err = finalize_reconciled(sb, pkg)  # AS-3 的〈提示對帳〉補法＝全家族單一來源
    ctx.check(rc == 0 and pkg.with_suffix(".sealed").is_file(), f"finalize rc={rc} {out[:500]} {err[:300]}")  # noqa: E501
    return pkg


def run_hook(sb: Sandbox, env: dict, payload: dict, timeout: int = 60) -> tuple[int, str, str]:
    """直接以真 hook 行程（沙盒內複本、沙盒 env）餵一份 payload。"""
    p = subprocess.run([sys.executable, str(sb.root / HOOK)], input=json.dumps(payload),  # noqa: S603
                       cwd=str(sb.root), env=sb.env(env), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, creationflags=_NOWIN)
    return p.returncode, p.stdout, p.stderr


def payload_for(sb: Sandbox, tr, event: str, **extra) -> dict:
    return {"hook_event_name": event, "session_id": sb.sid, "transcript_path": str(tr.path),
            "cwd": str(sb.root), **extra}


def hold_state(sb: Sandbox, sid: str | None = None) -> Path:
    return sb.root / "traces" / "switch" / f"{sid or sb.sid}.hold.json"


def inject_human_prompt(path: Path, sid: str, text: str = "RV injected human prompt") -> None:
    """`claude -p` 的 user 記錄沒有 `origin` 欄（互動視窗才有）⇒ 產品的真人提示判準（`transcript_activity`）在
    headless 逐字稿看不到任何提示。要驗「下一則真人提示後 hold 失效」，只能在**沙盒自己的逐字稿**補一筆帶
    `origin.kind=human` 的 user 記錄（等同互動視窗的真人提示）；載具限制入報告。"""  # noqa: E501
    import uuid  # noqa: PLC0415
    from datetime import UTC, datetime  # noqa: PLC0415

    rec = {"type": "user", "origin": {"kind": "human"}, "isSidechain": False, "parentUuid": None,
           "uuid": str(uuid.uuid4()), "sessionId": sid, "message": {"role": "user", "content": text},  # noqa: E501
           "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z")}
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
