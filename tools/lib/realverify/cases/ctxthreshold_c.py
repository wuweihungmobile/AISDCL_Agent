"""ctxthreshold 家族（續）：RV-CT11（同回覆串行等待）、RV-CT12（主控 60 萬不因大小而動作）。

OI-20261217-017 QA P1-1／P2-2。全部真 hook 行程＋合成逐字稿（形態仿真實子代理檔：同一
`message.id` 的 thinking 與每個 tool_use 各占一行）；不 monkeypatch 被測模組、不起真模型。
CT12 的 86 萬那一輪是正對照：三處都要動作，否則 60 萬的「沒動作」只是開關沒開。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .ctxthreshold import NOWIN, OPUS
from .ctxthreshold_b import HOOK, _put_main, _trace_rows
from .sessionctl_watch import NO_QUOTA

BUDGET_HOOK = REPO / ".claude" / "hooks" / "context_budget_guard.py"
AGENT = "rvct11serial"
WAIT = "python tools/sessionctl.py waitfor --done D:/rv/suite.log.done --max-sec 170"


def _run_hook(sb: Sandbox, hook: Path, payload: dict, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(hook)], input=json.dumps(payload), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=90, cwd=str(sb.root), env=env,
        creationflags=NOWIN)


def _said(got: subprocess.CompletedProcess) -> str:
    """hook 的 stdout 是 ASCII 跳脫的 JSON：解回原文再比對。"""
    try:
        return json.dumps(json.loads(got.stdout), ensure_ascii=False) + got.stderr
    except ValueError:
        return got.stdout + got.stderr


def _put_turn(projects: Path, sid: str, commands: list[str], age_s: float) -> None:
    """一則 `age_s` 秒前開始、一次發出多個 PowerShell 呼叫的回覆。"""
    stamp = (datetime.now(UTC) - timedelta(seconds=age_s)).isoformat()

    def line(block: dict) -> str:
        return json.dumps({"type": "assistant", "timestamp": stamp.replace("+00:00", "Z"),
                           "isSidechain": True, "agentId": AGENT,
                           "message": {"id": "msg_rv", "role": "assistant", "content": [block]}})

    rows = [line({"type": "thinking", "thinking": ""})]
    rows += [line({"type": "tool_use", "id": f"toolu_{i}", "name": "PowerShell",
                   "input": {"command": c, "timeout": 178000}}) for i, c in enumerate(commands)]
    sub = projects / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    (sub / f"agent-{AGENT}.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")


@case("RV-CT11", "ctxthreshold", refs=("E2E-CT-11", "REQ-SS-12", "OI-20261217-017"))
def rv_ct11(ctx: CaseContext) -> None:
    """(a) 173 秒後的第 2 個 waitfor ⇒ rc 2、訊息含「一回合只發一個等待」、痕跡 `turn_wait`；
    (b) 同回覆第 1 個呼叫、(c) 第 2 個是短指令、(d) 前一個 5 秒就回、(e) 主控、(f) 帶
    `# keepwarm-ok:` ⇒ rc 0；(g) 無人窗口豁免無效。"""
    sb = ctx.sandbox()
    projects = Path(tempfile.mkdtemp(prefix="AutoSDD_RV_ct11_"))
    env = sb.env(NO_QUOTA)

    def run(commands: list[str], call: int, age_s: float = 173.0, *, agent: bool = True,
            env_: dict | None = None) -> subprocess.CompletedProcess:
        _put_turn(projects, sb.sid, commands, age_s)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell",
                   "session_id": sb.sid, "transcript_path": str(projects / f"{sb.sid}.jsonl"),
                   "tool_use_id": f"toolu_{call}",
                   "tool_input": {"command": commands[call], "timeout": 178000}}
        if agent:
            payload.update(agent_id=AGENT, agent_type="autosdd-specialist")
        return _run_hook(sb, HOOK, payload, env_ or env)

    blocked = run([WAIT, WAIT], 1)
    ctx.check(blocked.returncode == 2 and "一回合只發一個等待" in blocked.stderr,
              f"CT11(a)：要 rc 2：rc={blocked.returncode} {blocked.stderr[:300]!r}")
    ctx.check(any(r.get("reason") == "turn_wait" for r in _trace_rows(env)),
              "CT11(a)：沒有 turn_wait 痕跡")
    exempt = WAIT + "  # keepwarm-ok: 單一阻塞等待無法拆"
    for tag, got in (("b 第一個", run([WAIT, WAIT], 0)),
                     ("c 短指令", run([WAIT, "git status"], 1)),
                     ("d 早回", run([WAIT, WAIT], 1, 5.0)),
                     ("e 主控", run([WAIT, WAIT], 1, agent=False)),
                     ("f 豁免", run([WAIT, exempt], 1))):
        ctx.check(got.returncode == 0 and not got.stderr.strip(),
                  f"CT11({tag})：要放行：rc={got.returncode} {got.stderr[:300]!r}")
    unatt = run([WAIT, exempt], 1, env_=sb.env({**NO_QUOTA, "AUTOSDD_UNATTENDED": "1"}))
    ctx.check(unatt.returncode == 2, f"CT11(g)：無人窗口豁免無效：rc={unatt.returncode}")
    ctx.evidence("RV-CT11 第 2 個等待 rc 2；第 1 個／短指令／早回／主控／豁免放行；無人 rc 2")


@case("RV-CT12", "ctxthreshold", refs=("E2E-CT-12", "REQ-CT-04", "OI-20261217-017"))
def rv_ct12(ctx: CaseContext) -> None:
    """主控上下文 600,000：派工（PreToolUse Agent，兩支守衛）、Stop（封存閘）、出聲（PostToolUse
    換窗線）都不因大小而動作。正對照 860,000：三處都動作。硬線改壞成 250,000 時本案要紅。"""
    sb = ctx.sandbox()
    projects = Path(tempfile.mkdtemp(prefix="AutoSDD_RV_ct12_"))
    env = sb.env({**NO_QUOTA, "AUTOSDD_CONTEXT_WINDOW": "1000000"})

    def probe(size: int) -> dict[str, bool]:
        sid = str(uuid.uuid4())
        path = _put_main(projects, sid, OPUS, size, 5)
        base = {"session_id": sid, "transcript_path": str(path), "cwd": str(sb.root)}
        agent = {**base, "hook_event_name": "PreToolUse", "tool_name": "Agent",
                 "tool_input": {"description": "rv", "prompt": "rv", "subagent_type": "Explore"}}
        dispatch = [_run_hook(sb, h, agent, env) for h in (HOOK, BUDGET_HOOK)]
        stop = _run_hook(sb, HOOK, {**base, "hook_event_name": "Stop",
                                    "stop_hook_active": False, "background_tasks": []}, env)
        voice = _run_hook(sb, BUDGET_HOOK, {
            **base, "hook_event_name": "PostToolUse", "tool_name": "Read",
            "tool_input": {"file_path": str(path)}, "tool_response": {}}, env)
        return {"派工": any(d.returncode == 2 and re.search(r"收斂閘|context 水位", d.stderr)
                          for d in dispatch),
                "Stop": "封存閘" in _said(stop),
                "出聲": "換窗線" in _said(voice)}

    below = probe(600_000)
    ctx.check(not any(below.values()), f"CT12：600,000 不該因大小而動作：{below}")
    above = probe(860_000)
    ctx.check(all(above.values()), f"CT12：正對照 860,000 三處都要動作：{above}")
    ctx.evidence(f"RV-CT12 600,000＝{below}；860,000＝{above}")
