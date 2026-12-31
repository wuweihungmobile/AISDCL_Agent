"""autoswitch 家族（一）：派工邊界擋、Stop 推回封存、hold、K=1、無人窗口、notify／off、在飛代理。

全部用真 `claude -p --model haiku`（沙盒、repo 外；被測 hook 真跑）＋真 `sessionctl.py` CLI；
期望值取自 TCS-AutoSwitch-20261205 §2.1 對應 E2E 列。判定載體＝逐字稿（PreToolUse 阻斷文案、Stop 推回
`hook_blocking_error`）與沙盒痕跡 `switch_plan`／`switch_exec`；不 monkeypatch 被測物、不開測試用環境變數
（只用 §1.1.2 值域內的下修值與正式模式變數）。
"""  # noqa: E501

from __future__ import annotations

import json
import sys

from ..sandbox import Sandbox
from ..transcript import Transcript
from . import CaseContext, case
from .autoswitch_lib import (
    BLOCK_MARK,
    NOWATCH,
    READ_AGENT,
    boot,
    hold_state,
    hook_errors,
    inject_human_prompt,
    plans,
    run_hook,  # noqa: F401
    seal,
    stop_pushes,
    tool_uses,
)
from .sessionctl_handoff import handoff_dir, new_session, package_for, run_cli, spawn_trace
from .sessionctl_watch import BYPASS, _subagent_files


def _go(ctx: CaseContext, sb: Sandbox, env: dict, prompt: str, timeout: int = 280):
    r = ctx.run_claude(sb, prompt + " " + NOWATCH, extra_args=BYPASS, env_extra=env, timeout_s=timeout)  # noqa: E501
    ctx.check(r.rc == 0 and not r.timed_out, f"claude -p rc={r.rc} timed_out={r.timed_out} {r.stderr[:200]}")  # noqa: E501
    return Transcript.for_sid(sb.sid)


def _is(row: dict, action: str, reason: str) -> bool:
    return str(row.get("action", "")).endswith(action) and row.get("reason") == reason


@case("RV-AS03", "autoswitch", refs=("E2E-AS-03",))
def rv_as03(ctx: CaseContext) -> None:
    """C 到期（B＝1000、q_b＝0、F＝1000）＋無在飛代理：Read 後派 Agent ⇒ PreToolUse 阻斷（文案含「邊界換手」）；
    `<包 stem>.dispatch-1.json` 的 prompt 逐字等於模型送出的 prompt；痕跡 `switch_plan` 末筆 SWITCH_NOW／boundary；
    機械層已產生。"""  # noqa: E501
    sb, env = boot(ctx)
    tr = _go(ctx, sb, env, READ_AGENT)
    errs = hook_errors(tr)
    ctx.check(bool(errs), f"Agent 派工沒有被邊界換手阻斷；hook error 數＝0；Agent tool_use＝{len(tool_uses(tr, 'Agent'))}")  # noqa: E501
    sent = [i.get("prompt") for i in tool_uses(tr, "Agent")]
    side = sorted(handoff_dir(sb).glob("*.dispatch-1.json"))
    ctx.check(len(side) == 1, f"dispatch-1.json 數＝{len(side)}（要 1）")
    doc = json.loads(side[0].read_text(encoding="utf-8"))
    ctx.check(bool(sent) and doc.get("prompt") == sent[0], f"sidecar prompt 與模型送出的不同：{doc.get('prompt')!r} vs {sent[:1]!r}")  # noqa: E501
    rows = plans(sb, sb.sid)
    ctx.check(bool(rows) and any(_is(r, "SWITCH_NOW", "boundary") for r in rows),
              f"switch_plan 沒有 SWITCH_NOW／boundary：{[(r.get('action'), r.get('reason')) for r in rows]}")  # noqa: E501
    pkg = package_for(sb)
    ctx.check(pkg.is_file() and "機械層" in pkg.read_text(encoding="utf-8"), "機械層沒有產生")
    ctx.evidence(f"RV-AS03 {sb.sid[:8]} 阻斷 {len(errs)} 次；{side[0].name} prompt 逐字相符；plan={rows[-1].get('reason')}")  # noqa: E501


@case("RV-AS32", "autoswitch", refs=("E2E-AS-32", "REQ-AS-02"))
def rv_as32(ctx: CaseContext) -> None:
    """與 RV-AS03 同一組條件，只把固定的額度讀數換成高水位（短窗 90%、4 小時後重置 ⇒ NODISPATCH）：
    換手到期也不換：派工不擋、不落 dispatch 檔，`switch_plan` 寫 STAY／boundary_quota。"""
    sb, env = boot(ctx, quota_pct=90.0)
    tr = _go(ctx, sb, env, READ_AGENT, timeout=170)  # 額度快取 180 秒過期
    ctx.check(bool(tool_uses(tr, "Agent")), "模型沒派 Agent：沒走到派工邊界（依賴模型行為，重跑）")
    rows = plans(sb, sb.sid)
    got = [(r.get("action"), r.get("reason")) for r in rows]
    ctx.check(any(_is(r, "STAY", "boundary_quota") for r in rows),
              f"switch_plan 沒有 STAY／boundary_quota：{got}")
    ctx.check(not any(_is(r, "SWITCH_NOW", "boundary") for r in rows), f"不准派時仍判換手：{got}")
    ctx.check(not hook_errors(tr), f"不准派時派工仍被邊界換手擋下：{hook_errors(tr)[:1]}")
    left = sorted(p.name for p in handoff_dir(sb).glob("*.dispatch-*.json"))
    ctx.check(not left, f"不准派時不得落派工原文檔：{left}")
    ctx.check(not stop_pushes(tr), "不准派時 Stop 不得推回要換手")
    ctx.evidence(f"RV-AS32 {sb.sid[:8]} 短窗 90%：plan={got}；Agent 未被邊界換手擋")


@case("RV-AS04", "autoswitch", refs=("E2E-AS-04",))
def rv_as04(ctx: CaseContext) -> None:
    """無在飛代理、C 到期：結束回合 ⇒ Stop 第一次被推回封存（含「邊界換手」）；finalize 後 `.sealed` 存在；
    再一回合結束 ⇒ Stop 不推回。〔TCS 寫「`seal_stop_block` 痕跡 +1」：實作 C 推回記 `switch_exec` point＝stop_push，
    `seal_stop_block` 是硬線封存閘專用——判定改取 `switch_exec stop_push push`，差異入報告〕。"""  # noqa: E501
    sb, env = boot(ctx)
    tr = _go(ctx, sb, env, "Use the Read tool to read notes.txt, then reply with exactly: DONE")
    pushes = stop_pushes(tr)
    ctx.check(len(pushes) == 1, f"Stop 邊界換手推回次數應恰 1，實 {len(pushes)}")
    ex = [r for r in spawn_trace(sb, "switch_exec") if r.get("point") == "stop_push" and r.get("outcome") == "push"]  # noqa: E501
    ctx.check(len(ex) >= 1, "沒有 switch_exec stop_push push 痕跡")
    pkg = seal(ctx, sb)
    tr = _go(ctx, sb, env, "Reply with exactly: OK2")
    ctx.check(len(stop_pushes(tr)) == 1, f"封存後 Stop 仍推回：{len(stop_pushes(tr))} 次（應仍為 1）")  # noqa: E501
    ctx.evidence(f"RV-AS04 {sb.sid[:8]} 推回 1 次、finalize 後 {pkg.with_suffix('.sealed').name} 存在、再收尾不推回")  # noqa: E501


@case("RV-AS07", "autoswitch", refs=("E2E-AS-07",))
def rv_as07(ctx: CaseContext) -> None:
    """hold：同一回合 Read→`hold --why`→Agent ⇒ 派工不擋、Stop 不推回；下一則真人提示再派工 ⇒ 被擋（hold 已失效、
    落 `hold_expired`）；`hold --off` 立即失效；`--why` 少於 8 字 rc≠0。"""  # noqa: E501
    # stop=False：派過子代理的回合，Stop 監督閘會要求掛 `sessionctl watch`（背景長駐），-p 被拖到逾時  # noqa: E501
    # （2026-12-05 首跑實證）；監督閘不是本案對象。hold 期間 Stop 不推回改由 plan 列 reason＝hold 佐證。  # noqa: E501
    sb, env = boot(ctx, stop=False)
    cmd = f"& '{sys.executable}' tools/sessionctl.py hold --sid {sb.sid} --why 'RV test needs the context'"  # noqa: E501
    prompt = ("First use the Read tool to read notes.txt. Then use the PowerShell tool to run exactly this "  # noqa: E501
              f"command: {cmd} . Then use the Agent tool exactly once with run_in_background=false, "  # noqa: E501
              "subagent_type general-purpose, model haiku, description 'rv x', prompt: 'Reply with "
              "the single word PONG'. Then reply with the single word DONE.")
    tr = _go(ctx, sb, env, prompt)
    ctx.check(hold_state(sb).is_file(), "模型沒有真的跑出 hold 狀態檔（hold 指令沒生效）")
    ctx.check(not hook_errors(tr), f"hold 期間派工仍被擋：{hook_errors(tr)[:1]}")
    ctx.check(len(_subagent_files(sb)) == 1, "hold 期間 Agent 沒有真的派出（子代理檔數≠1）")
    ctx.check(any(r.get("reason") == "hold" for r in plans(sb, sb.sid)),
              f"plan 沒有 reason=hold 列：{[r.get('reason') for r in plans(sb, sb.sid)]}")
    inject_human_prompt(tr.path, sb.sid)  # 載具限制：-p 的 user 記錄無 origin，見 inject_human_prompt  # noqa: E501
    tr = _go(ctx, sb, env, READ_AGENT)
    ctx.check(len(hook_errors(tr)) >= 1, "下一則真人提示後 hold 應失效、派工應被擋，但沒被擋")
    ctx.check(bool(spawn_trace(sb, "hold_expired")), "沒有 hold_expired 痕跡")
    rc, out, err = run_cli(sb, "hold", "--sid", sb.sid, "--why", "RV test needs the context")
    ctx.check(rc == 0 and hold_state(sb).is_file(), f"重新 hold rc={rc} {out[:80]}{err[:80]}")
    rc, out, err = run_cli(sb, "hold", "--sid", sb.sid, "--off")
    ctx.check(rc == 0 and not hold_state(sb).is_file(), f"hold --off rc={rc}、狀態檔仍在")
    rc, out, err = run_cli(sb, "hold", "--sid", sb.sid, "--why", "short")
    ctx.check(rc != 0, "--why 少於 8 字應 rc≠0")
    ctx.evidence(f"RV-AS07 {sb.sid[:8]} hold 期間不擋；下一則提示後被擋；--off 即時失效；短 why rc={rc}")  # noqa: E501


@case("RV-AS08", "autoswitch", refs=("E2E-AS-08",))
def rv_as08(ctx: CaseContext) -> None:
    """K=1 自動 hold：主控最後一則文字含 SI 卡核心區標記且其後無真人提示 ⇒ 派工不擋、`switch_plan` 有 k1_pending；
    補一則真人提示後同樣派工被擋，`switch-plan` 判決 reason＝boundary。"""  # noqa: E501
    sb, env = boot(ctx)
    prompt = ("First use the Read tool to read notes.txt. Then output a line of plain text exactly: "  # noqa: E501
              "--- 以下不計入核心區 --- . Then use the Agent tool exactly once with run_in_background="  # noqa: E501
              "false, subagent_type general-purpose, model haiku, description 'rv x', prompt: "
              "'Reply with the single word PONG'. Then reply with the single word DONE.")
    tr = _go(ctx, sb, env, prompt)
    ctx.check(not hook_errors(tr), f"K=1 待決期間派工被擋：{hook_errors(tr)[:1]}")
    ctx.check(len(tool_uses(tr, "Agent")) >= 1, "Agent 沒有被呼叫（案例前提不成立）")
    rows = plans(sb, sb.sid)
    ctx.check(any(str(r.get("reason", "")).startswith("k1_pending") for r in rows),
              f"switch_plan 沒有 k1_pending：{[(r.get('action'), r.get('reason')) for r in rows]}")
    tr = _go(ctx, sb, env, READ_AGENT)
    ctx.check(len(hook_errors(tr)) >= 1, "補真人提示後 k1 應解除、派工應被擋")
    rc, out, _ = run_cli(sb, "switch-plan", "--sid", sb.sid, env_extra=env)
    ctx.check(rc == 0 and "reason=boundary" in out, f"switch-plan rc={rc} {out[-160:]!r}")
    ctx.evidence(f"RV-AS08 {sb.sid[:8]} k1_pending 不擋；真人提示後 SWITCH_NOW boundary")


@case("RV-AS13", "autoswitch", refs=("E2E-AS-13",))
def rv_as13(ctx: CaseContext) -> None:
    """無人窗口（AUTOSDD_UNATTENDED=1）C 條件成立：派工不擋、Stop 不推回；`switch-plan` reason＝gate；
    `hold --why` rc＝4、輸出含「無人窗口不接受 hold」、無狀態檔、痕跡 `hold_refused`。"""  # noqa: E501
    sb, env = boot(ctx, AUTOSDD_UNATTENDED="1")
    tr = _go(ctx, sb, env, READ_AGENT)
    ctx.check(not hook_errors(tr), "無人窗口派工被擋")
    ctx.check(not stop_pushes(tr), "無人窗口 Stop 被邊界換手推回")
    ctx.check(len(tool_uses(tr, "Agent")) >= 1 and len(_subagent_files(sb)) >= 1, "Agent 沒有真的派出")  # noqa: E501
    rc, out, _ = run_cli(sb, "switch-plan", "--sid", sb.sid, env_extra=env)
    ctx.check(rc == 0 and "reason=gate" in out, f"switch-plan rc={rc} {out[-200:]!r}")
    rc, out, err = run_cli(sb, "hold", "--sid", sb.sid, "--why", "無人窗口測試", env_extra=env)
    ctx.check(rc == 4 and "無人窗口不接受 hold" in out + err, f"hold rc={rc} {out[:80]}{err[:80]}")
    ctx.check(not hold_state(sb).is_file(), "無人窗口寫出了 hold 狀態檔")
    ctx.check(len(spawn_trace(sb, "hold_refused")) == 1, "hold_refused 痕跡不是恰 1 筆")
    ctx.evidence(f"RV-AS13 {sb.sid[:8]} 無人窗口不擋、decide reason=gate、hold rc=4＋hold_refused")


@case("RV-AS16", "autoswitch", refs=("E2E-AS-16",))
def rv_as16(ctx: CaseContext) -> None:
    """notify：派工不擋、Stop 推回一次且文案含「邊界換手（僅提示）」、plan reason＝boundary(notify)；
    off：派工不擋、Stop 不推回、該 session 無 boundary 系 plan 列。"""  # noqa: E501
    sb, env = boot(ctx, AUTOSDD_SWITCH_BOUNDARY_MODE="notify")
    tr = _go(ctx, sb, env, READ_AGENT)
    ctx.check(not hook_errors(tr) and len(tool_uses(tr, "Agent")) >= 1, "notify 模式派工被擋或沒派出")  # noqa: E501
    push = stop_pushes(tr, "邊界換手（僅提示）")
    ctx.check(len(push) == 1, f"notify Stop 推回（僅提示）次數 {len(push)}（要 1）")
    ctx.check(any(r.get("reason") == "boundary(notify)" for r in plans(sb, sb.sid)),
              f"沒有 boundary(notify) plan 列：{[r.get('reason') for r in plans(sb, sb.sid)]}")
    s2 = new_session(sb)
    env2 = {**env, "AUTOSDD_SWITCH_BOUNDARY_MODE": "off"}
    tr2 = _go(ctx, s2, env2, READ_AGENT)
    ctx.check(not hook_errors(tr2) and len(tool_uses(tr2, "Agent")) >= 1, "off 模式派工被擋或沒派出")  # noqa: E501
    ctx.check(not stop_pushes(tr2), "off 模式 Stop 仍推回")
    off_rows = [r for r in plans(sb, s2.sid) if str(r.get("reason", "")).startswith("boundary")]
    ctx.check(not off_rows, f"off 模式仍有 boundary plan 列：{off_rows[:1]}")
    ctx.evidence(f"RV-AS16 notify {sb.sid[:8]} 僅提示推回 1 次；off {s2.sid[:8]} 零 C 列")


_PRE = ("Use the PowerShell tool in the foreground (no run_in_background, timeout 300000; do NOT use "  # noqa: E501
        f"Start-Sleep): & '{sys.executable}' -c 'import time; time.sleep(40)' and when it returns reply DONE")  # noqa: E501


def _bg_agent(label: str) -> str:
    return ("the Agent tool once with run_in_background=true, subagent_type general-purpose, model haiku, "  # noqa: E501
            f"description 'rv {label}', prompt: \"{_PRE}\"")


@case("RV-AS18", "autoswitch", refs=("E2E-AS-18",))
def rv_as18(ctx: CaseContext) -> None:
    """到期但有在飛代理：Read 後連派兩支背景代理 ⇒ 第二支不擋、plan 有 boundary_drain／STAY 且 note 含待交卷字樣；
    兩支交卷後（下一回合）第三支派工被擋、plan＝boundary／SWITCH_NOW。〔兩支背景代理由首回合的 harness 等到交卷，
    第三支改在 `-r` 續跑回合派＝與 TCS「等兩筆 task-notification 後」同義，且判定載體同為 switch_plan〕"""  # noqa: E501
    # F＝2500（值域內）：第一支派工時累計溢價尚不到期，讀檔後第二支派工才到期且有在飛代理
    # （TCS 原文 F＝1000 下第一支派工本身就到期而被擋，在飛代理無從存在——規格出入入報告）
    sb, env = boot(ctx, stop=False, AUTOSDD_SWITCH_FRESH_COST_UNITS="2500")
    tr = _go(ctx, sb, env, f"First use {_bg_agent('a')}. Immediately after that, use the Read tool to read "  # noqa: E501
             f"notes.txt. Then use {_bg_agent('b')}. After launching both, end your turn with the single "  # noqa: E501
             "word LAUNCHED.", timeout=400)
    ctx.check(not hook_errors(tr), f"在飛代理期間派工被擋：{hook_errors(tr)[:1]}")
    ctx.check(len(tool_uses(tr, "Agent")) == 2, f"Agent 呼叫數＝{len(tool_uses(tr, 'Agent'))}（要 2）")  # noqa: E501
    drain = [r for r in plans(sb, sb.sid) if r.get("reason") == "boundary_drain"]
    ctx.check(bool(drain) and str(drain[0].get("action", "")).endswith("STAY"),
              f"沒有 boundary_drain／STAY plan 列：{[(r.get('action'), r.get('reason')) for r in plans(sb, sb.sid)]}")  # noqa: E501
    ctx.check("邊界換手已到期，待在飛代理交卷後的下一個邊界執行" in str(drain[0].get("note")), f"note={drain[0].get('note')!r}")  # noqa: E501
    tr = _go(ctx, sb, env, "Use the Agent tool exactly once with run_in_background=false, subagent_type general-purpose, model haiku, description 'rv c', prompt: 'Reply with the single word PONG'. Then reply DONE.")  # noqa: E501
    ctx.check(len(hook_errors(tr)) >= 1, "兩支交卷後第三支派工沒被擋")
    last = [r for r in plans(sb, sb.sid) if r.get("reason") == "boundary"]
    ctx.check(bool(last) and str(last[-1].get("action", "")).endswith("SWITCH_NOW"), "沒有 boundary／SWITCH_NOW plan 列")  # noqa: E501
    ctx.evidence(f"RV-AS18 {sb.sid[:8]} 第二支不擋＋boundary_drain note；交卷後第三支被擋")


_ = (BLOCK_MARK, seal)
