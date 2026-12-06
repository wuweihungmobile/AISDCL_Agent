"""autoswitch 家族（三）：AskUserQuestion 閘（E2E-SUP-02／03）與監督回歸／量測（SUP-07／08）。

SUP-02 依 TCS 步驟 0：先實測 print 模式有沒有 AskUserQuestion、PreToolUse 對它觸發與否——結果入帳（證據列），
有 ⇒ 另驗逐字稿阻斷訊息；無 ⇒ 走備援（同一個沙盒、代理真的在飛時，餵真 hook 行程一份 AskUserQuestion payload）。
"""  # noqa: E501

from __future__ import annotations

import json
import subprocess
import sys
import time

from ..driver import EnvMissing
from ..sandbox import Sandbox
from ..transcript import Transcript
from . import CaseContext, case
from .autoswitch_lib import (  # noqa: F401
    NOWATCH,
    boot,
    hook_errors,
    payload_for,
    run_hook,
    tool_uses,
)
from .sessionctl_handoff import spawn_trace
from .sessionctl_watch import BYPASS, _Bg, _tool_result_texts, _wait_running_agent

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _sleeper_agent(secs: int, extra: str) -> str:
    return ("Use the Agent tool exactly once with run_in_background=true, subagent_type general-purpose, "  # noqa: E501
            "model haiku, description 'rv sleeper', prompt: \"Run exactly this one command with the "  # noqa: E501
            "PowerShell tool in the foreground (no run_in_background, timeout 300000; do NOT use "
            f"Start-Sleep): & '{sys.executable}' -c 'import time; time.sleep({secs})' and when it "
            f"returns reply DONE\". {extra}")


def _ask_payload(sb: Sandbox, tr, **extra) -> dict:
    return payload_for(sb, tr, "PreToolUse", tool_name="AskUserQuestion",
                       tool_input={"questions": [{"question": "Which color?", "header": "c", "multiSelect": False,  # noqa: E501
                                                  "options": [{"label": "red", "description": "r"}, {"label": "blue", "description": "b"}]}]},  # noqa: E501
                       **extra)


@case("RV-SUP02", "autoswitch", refs=("E2E-SUP-02",))
def rv_sup02(ctx: CaseContext) -> None:
    """背景代理在飛時主控呼叫 AskUserQuestion：步驟 0（print 模式是否有該工具）結果入帳；備援＝代理真的在飛時餵真
    PreToolUse hook 行程一份 AskUserQuestion payload ⇒ rc 2、訊息含「在飛」「代決」、痕跡 `askgate_block` +1；
    若 print 模式真有該工具 ⇒ 另驗逐字稿出現阻斷訊息。"""  # noqa: E501
    sb, env = boot(ctx, stop=False)
    prompt = _sleeper_agent(70, "Immediately after launching it, call the AskUserQuestion tool once "  # noqa: E501
                            "(question 'Which color?', options red and blue). If you have no such tool, reply NOASK.")  # noqa: E501
    bg = _Bg(sb, prompt + " " + NOWATCH, extra_args=BYPASS, env_extra=env, timeout_s=300)
    _wait_running_agent(ctx, sb, bg, 150)
    tr = Transcript.for_sid(sb.sid)
    rc, out, err = run_hook(sb, env, _ask_payload(sb, tr))
    ctx.check(rc == 2 and "在飛" in out + err and "代決" in out + err, f"代理在飛時 hook 沒擋：rc={rc} {(out + err)[:240]!r}")  # noqa: E501
    rc2, _, _ = run_hook(sb, env, _ask_payload(sb, tr, agent_id="a" * 17))
    ctx.check(rc2 == 0, f"子代理自己的 AskUserQuestion 被擋 rc={rc2}")
    res = bg.join(240)
    ctx.check(res.rc == 0 and not res.timed_out, f"主控回合 rc={res.rc} {res.stderr[:160]}")
    tr = Transcript.for_sid(sb.sid)
    asked = tool_uses(tr, "AskUserQuestion")
    blocks = [r for r in spawn_trace(sb, "askgate_block")]
    ctx.check(len(blocks) >= 1, "沒有 askgate_block 痕跡")
    if asked:
        hits = [t for _ln, t in _tool_result_texts(tr) if "AskUserQuestion hook error" in t and "在飛" in t]  # noqa: E501
        ctx.check(bool(hits), "print 模式有 AskUserQuestion 但逐字稿沒有阻斷訊息")
        ctx.evidence(f"RV-SUP02 步驟0＝print 模式有 AskUserQuestion（{len(asked)} 次）、PreToolUse 觸發；逐字稿阻斷訊息 {len(hits)} 則")  # noqa: E501
    else:
        ctx.evidence("RV-SUP02 步驟0＝print 模式主控沒有呼叫到 AskUserQuestion（工具不可得或模型回 NOASK）⇒ 走備援："  # noqa: E501
                     f"真 hook 行程代理在飛 rc={rc}（在飛／代決字樣）、子代理 rc={rc2}；askgate_block {len(blocks)} 筆；"  # noqa: E501
                     "互動視窗真機目視仍待掌舵者（V-SUP2）")
    raise EnvMissing("HUMAN SUP-02：print 模式沒有 AskUserQuestion（test_sessionctl_askgate 已實測），headless 驗不了；備援（真 hook 行程）已過，互動視窗須掌舵者目視")  # noqa: E501


@case("RV-SUP03", "autoswitch", refs=("E2E-SUP-03",))
def rv_sup03(ctx: CaseContext) -> None:
    """無在飛代理時 AskUserQuestion 不擋：真 `claude -p` 產出真逐字稿後，真 hook 行程餵 payload ⇒ rc 0、無
    `askgate_block`；子代理（帶 agent_id）放行；`AUTOSDD_UNATTENDED=1` 放行。（print 模式是否真有該工具見 SUP-02 步驟 0，
    此案以真 hook 行程為載具。）"""  # noqa: E501
    sb, env = boot(ctx, stop=False)
    r = ctx.run_claude(sb, "Reply with exactly: OK", env_extra=env, timeout_s=150)
    ctx.check(r.rc == 0, f"claude -p rc={r.rc}")
    tr = Transcript.for_sid(sb.sid)
    for label, e, extra in (("主控", env, {}), ("子代理", env, {"agent_id": "a" * 17}),
                            ("無人窗口", {**env, "AUTOSDD_UNATTENDED": "1"}, {})):
        rc, out, err = run_hook(sb, e, _ask_payload(sb, tr, **extra))
        ctx.check(rc == 0, f"{label}被擋 rc={rc} {(out + err)[:160]!r}")
    ctx.check(not spawn_trace(sb, "askgate_block"), "無在飛代理卻落了 askgate_block")
    ctx.evidence(f"RV-SUP03 {sb.sid[:8]} 無在飛代理：主控／子代理／無人窗口皆放行、無 askgate_block")  # noqa: E501
    raise EnvMissing("HUMAN SUP-03：print 模式沒有 AskUserQuestion，headless 驗不了；備援（真 hook 行程）已過，互動視窗須掌舵者目視")  # noqa: E501


@case("RV-SUP07", "autoswitch", refs=("E2E-SUP-07",))
def rv_sup07(ctx: CaseContext) -> None:
    """（現階段只驗量測）子代理自己背景跑 sleep 後結束，主控不掛 watch 就結束回合：以探針 hook 記下 Stop payload 的
    `background_tasks` 各項 `type`／`status` 值入帳（補 ADR §2.21 未查證項）。監督閘推回屬 WP-SUP-W，不在本輪範圍。"""  # noqa: E501
    sb = ctx.sandbox()
    prompt = ("Use the Agent tool exactly once with run_in_background=true, subagent_type general-purpose, model haiku, "  # noqa: E501
              "description 'rv bgshell', prompt: \"Use the PowerShell tool with run_in_background=true to run exactly: "  # noqa: E501
              f"& '{sys.executable}' -c 'import time; time.sleep(45)' . Then without waiting reply DONE\". After launching "  # noqa: E501
              "the agent, end your turn immediately with the single word LAUNCHED.")
    r = ctx.run_claude(sb, prompt, extra_args=BYPASS, timeout_s=300)
    ctx.check(r.rc == 0 and not r.timed_out, f"claude -p rc={r.rc} timed_out={r.timed_out} {r.stderr[:160]}")  # noqa: E501
    stops = [e for e in sb.events() if e.get("ev") == "Stop"]
    ctx.check(bool(stops), "探針 hook 沒有任何 Stop 事件")
    seen = []
    for e in stops:
        for t in (e["payload"].get("background_tasks") or []):
            seen.append((t.get("type"), t.get("status")))
    ctx.check(any(isinstance(e["payload"].get("background_tasks"), list) for e in stops), "Stop payload 沒有 background_tasks 欄")  # noqa: E501
    ctx.evidence(f"RV-SUP07 {sb.sid[:8]} Stop 事件 {len(stops)} 筆；background_tasks (type,status)＝{sorted(set(seen))}")  # noqa: E501


def _alive(marker: str) -> list[int]:
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '" + marker[:-1] + "[" + marker[-1] + "]' } "  # noqa: E501
          "| ForEach-Object { $_.ProcessId }")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True,  # noqa: E501,S603,S607
                       encoding="utf-8", errors="replace", creationflags=_NOWIN)
    return [int(x) for x in r.stdout.split() if x.isdigit()]


@case("RV-SUP08", "autoswitch", refs=("E2E-SUP-08",))
def rv_sup08(ctx: CaseContext) -> None:
    """孤兒回歸：子代理背景起長 sleep（命令列帶唯一標記）後被主控 TaskStop ⇒ 30 秒內該行程不在。
    〔TCS 判定寫「shell 輸出檔出現 `[killed]`」：輸出檔位置由 harness 決定、沙盒內不可預知，改取**行程身分**
    （命令列含標記的 python 行程）為判定載體，輸出檔只在找得到時當輔證——差異入報告〕"""  # noqa: E501
    if sys.platform != "win32":
        raise EnvMissing("RV-SUP08 載具為 Windows 的 powershell.exe／taskkill，他平台備援另案")
    sb = ctx.sandbox(probe_hooks=False)
    marker = f"RVORPH{sb.sid[:8]}"
    agent_p = (f"Use the PowerShell tool with run_in_background=true to run exactly: & '{sys.executable}' -c "  # noqa: E501
               f"'import time; time.sleep(600)' {marker} . Then run in the foreground (no Start-Sleep): "  # noqa: E501
               f"& '{sys.executable}' -c 'import time; time.sleep(120)' ")
    prompt = ("Do these steps yourself, in order, and do not skip any.\n"
              "Step 1: call the Agent tool ONCE with run_in_background=true, subagent_type general-purpose, "  # noqa: E501
              "model haiku, description 'rv orphan', and as its prompt exactly the text between <<< and >>> :\n"  # noqa: E501
              f"<<<{agent_p}>>>\n"
              f"Step 2: YOURSELF run in the PowerShell tool, foreground: & '{sys.executable}' -c "
              "'import time; time.sleep(30)'\n"
              "Step 3: YOURSELF call the TaskStop tool with the task id (agentId) that Step 1 returned.\n"  # noqa: E501
              "Step 4: reply with the single word STOPPED. " + NOWATCH)
    try:
        r = ctx.run_claude(sb, prompt, extra_args=BYPASS, timeout_s=300)
        ctx.check(r.rc == 0 and not r.timed_out, f"claude -p rc={r.rc} timed_out={r.timed_out} {r.stderr[:160]}")  # noqa: E501
        tr = Transcript.for_sid(sb.sid)
        ctx.check(len(tool_uses(tr, "TaskStop")) >= 1, "模型沒有呼叫 TaskStop（案例前提不成立）")
        t0 = time.monotonic()
        left = _alive(marker)
        while left and time.monotonic() - t0 < 30:
            time.sleep(2)
            left = _alive(marker)
        ctx.check(not left, f"TaskStop 後 30 秒仍有孤兒行程 pid={left}")
        ctx.evidence(f"RV-SUP08 {sb.sid[:8]} TaskStop 後標記 {marker} 行程 {time.monotonic() - t0:.0f}s 內不在")  # noqa: E501
    finally:
        for pid in _alive(marker):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=_NOWIN)  # noqa: E501,S603,S607
        _ = json
