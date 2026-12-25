#!/usr/bin/env python3
"""sessionctl 守衛（跳板）：Stop 出聲／推回；PreToolUse 續棒成本閘與收斂閘。

判準全在 `tools/lib/sessionctl/`（本檔零判準）：SendMessage 走 `roster.resume_gate`
（續棒看快取冷熱）；Agent／Task／Workflow 走 `converge.converge_verdict`（主控上下文達
硬線 850,000，不再要求先出聲；R216）。Stop：仍有背景代理在跑 ⇒
`{"systemMessage": ...}` rc 0；否則收斂閘成立 ⇒
`{"decision":"block","reason":...}` 推回一次（`stop_hook_active` 為真即放行，判準
`converge.stop_verdict`；其尾端另判 park＝額度停工憑證 `park.stop_verdict`，
逃生口 `AUTOSDD_PARK_GUARD_OFF`）。額度牆（QuotaWall Q4）：Agent／Task／Workflow 的
PreToolUse 於 `converge_verdict` 內併判 `quotawall.pretool_verdict`（W11a，逃生口
`AUTOSDD_QUOTAWALL_OFF`）；Stop 先算牆中／準備帶靜音（`quotawall_guard.mute`，牆中整體不推回）、
OIR 讓路在準備帶不設 KEEPWARM_OFF，無推回時帶出「備援缺席」（`converge.stop_notice`）。
第七類停（DEF-200-706，ADR §2.22）：Stop 讀 OIR 可自主積壓（`openitems.backlog.load`，讀不到＝
None），經 `converge.stop_verdict` 交 `idlework`——判決 CONTINUE ∧ 積壓在 ⇒ 推回「做下一件」並
取代保溫閘。
PreToolUse：rc 2 ＝阻斷（stderr 回饋模型）；解析不到一律放行。
PreToolUse／PowerShell、Bash：子代理（payload 有 `agent_id`）的前景呼叫 timeout > 270000 ms ⇒ rc 2，
指路 `sessionctl runlong`／`waitfor`（`longwait.pretool_verdict`；R216 WP-D、設計 §4.5 D13；行內豁免
`# keepwarm-ok: <WHY>`）；主控的 shell 呼叫不判、不付 import 成本。
UserPromptSubmit：呼叫 `forward.hook_output`（冷舊窗的真人提示自動轉送新 session；已交棒舊窗回
說明；R3 WP-5，ADR-XPLAT-004 §2.13）；輸出 block／additionalContext JSON，其餘無輸出。
PreToolUse／AskUserQuestion：主控本人在背景代理在飛時 rc 2（`askgate.pretool_verdict`；ADR-XPLAT-004
§2.21 D1、DEF-200-690——AskUserQuestion 讓回合不結束，代理交卷通知與 watch 叫醒全部排隊）。
AS-2（ADR §2.20.1 D3）：PreToolUse 派工擋併判 C 列邊界換手（`converge_verdict` 內呼叫
`switchexec.verdict`，文案「邊界換手」、痕跡 `switch_plan`）；Stop 在 `stop_hook_active`
短路**之前**呼叫 `switchexec.stop_fallback`（已封存＋到期標記 ⇒ detached worker
spawn，rc 0 不阻斷）。
任何例外 rc 0（fail-open，P0）；不 import planner（轉送的 spawn 在 `forward`／`handoff` 內）。
逃生口：`AUTOSDD_SESSIONCTL_GUARD_OFF`（刻意不與其他守衛共用）。回歸鎖
`tools/tests/test_sessionctl_hooks.py`；設計＝ADR-XPLAT-004 §2.13.6、§2.14。
"""
from __future__ import annotations

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(_ROOT, "tools", "lib"))
sys.path.append(os.path.join(_ROOT, "tools"))  # `lib.sessionctl` 套件在 tools/ 之下
try:
    from platform_utils import init_utf8_streams, read_hook_payload  # type: ignore

    init_utf8_streams()
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（fail-open 是 P0）
    def read_hook_payload() -> dict:  # type: ignore[misc]
        return {}


def _emit(doc: dict) -> None:
    sys.stdout.write(json.dumps(doc, ensure_ascii=True) + "\n")


def _backlog(sid: str = "") -> list | None:
    """OIR 可自主積壓 `[{id, title}]`（排除他 sid 有效 claim）；讀不到 ⇒ `None`（不判）。"""
    try:
        from lib.openitems import backlog  # noqa: PLC0415

        rows = backlog.load(sid=sid)
        return None if rows is None else [{"id": r.id, "title": r.title} for r in rows]
    except Exception:  # noqa: BLE001 — 取數壞了不得連累其他 Stop 閘
        return None


def main() -> int:
    try:
        if os.environ.get("AUTOSDD_SESSIONCTL_GUARD_OFF"):
            return 0
        payload = read_hook_payload()
        event, tool = payload.get("hook_event_name"), payload.get("tool_name")
        if event == "UserPromptSubmit":  # 判準全在 forward.py：舊窗冷快取轉送／已交棒告知
            from lib.sessionctl import forward, oldwin  # noqa: PLC0415

            out = forward.hook_output(payload, os.environ)
            if out:
                _emit(out)
            elif note := "\n".join(filter(None, (
                    oldwin.take_unread_notice(str(payload.get("session_id") or "")),
                    oldwin.pending_manual_close(str(payload.get("session_id") or ""))))):
                _emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",  # 舊窗關（§7.1）
                                              "additionalContext": note}, "systemMessage": note})
            return 0
        if event == "PreToolUse" and tool in ("PowerShell", "Bash"):
            # 長前景閘（R216 WP-D）：只判子代理（帶 agent_id）；主控不付 import 成本
            if payload.get("agent_id"):
                from lib.sessionctl import longwait  # noqa: PLC0415

                rc, text = longwait.pretool_verdict(payload, os.environ)
                if rc == 2:
                    sys.stderr.write(text)
                    return 2
            return 0
        if event == "PreToolUse" and tool == "AskUserQuestion":  # §2.21 D1：代理在飛時不得停在等人
            from lib.sessionctl import askgate  # noqa: PLC0415

            rc, text = askgate.pretool_verdict(payload, os.environ)
            if rc == 2:
                sys.stderr.write(text)
            return rc
        from lib.sessionctl import (  # noqa: PLC0415 — 真的要判才付 import 成本
            converge,
            oldwin,
            roster,
            switchexec,
        )

        if event == "Stop":
            try:  # 封存交棒完成閘（ADR §2.20.7）：任何次 Stop（含 active）；detached、不阻斷
                spawned = switchexec.stop_fallback(payload, os.environ).kind == "spawn"
            except Exception:  # noqa: BLE001 — 備援壞了不得連累其他 Stop 閘
                spawned = False
            if spawned:  # D-5 互斥：新視窗已在開，再推回會讓新舊兩窗同時動工作樹
                _emit({"systemMessage": "封存交棒：hook 已代為開新視窗接手；本視窗到此收尾。"})
                return 0
            env, mute, backlog, yield_oi = os.environ, None, None, False
            if not payload.get("stop_hook_active"):  # 完成閘讓路：OIR undriven 不叫掛保溫（§4.4）
                try:
                    from lib.openitems import gate  # noqa: PLC0415
                    from lib.sessionctl import quotawall_guard  # noqa: PLC0415

                    mute = quotawall_guard.mute(payload, os.environ)
                    # 額度準備帶（quota）時不讓路：close 階段正需要掛主載具（REQ-QW-16）
                    sid_ = str(payload.get("session_id") or "")
                    if mute != "quota" and gate.keepwarm_yields(sid_):
                        env, yield_oi = {**os.environ, "AUTOSDD_KEEPWARM_OFF": "1"}, True
                except Exception:  # noqa: BLE001 — 讓路壞了不得連累其他 Stop 閘
                    pass
                # 第七類停（DEF-200-706）：OIR 可自主積壓（排除他 sid 的有效 claim）；讀不到 ⇒ None
                backlog = _backlog(str(payload.get("session_id") or ""))
            # 先判推回：背景 shell 不得蓋掉它；raw_env＝主載具閘判 off 的原始環境（OIR 注入不算）
            why = converge.stop_verdict(payload, env, mute=mute, raw_env=os.environ,
                                        backlog=backlog, yield_oi=yield_oi)
            try:  # 到期但有在飛代理：只附一行（附註壞了不得連累其他附註，同備援的 fail-open 紀律）
                bound_note = switchexec.stop_note(payload, os.environ)
            except Exception:  # noqa: BLE001
                bound_note = ""
            msg = "" if why else "\n".join(filter(None, (
                roster.stop_message(payload), converge.stop_notice(payload, env), bound_note)))
            sid = str(payload.get("session_id") or "")
            if not why and (note := "\n".join(filter(None, (
                    oldwin.take_unread_notice(sid), oldwin.pending_manual_close(sid))))):
                # 舊窗關閉出聲（§7.1；notice 出聲一次、讀過即標已讀；放棄／降級後的
                # 「請手動關閉」每回合重提醒、直到舊視窗真的關掉為止——R217 F7，不得無聲）
                msg = f"{msg}\n{note}".strip()
            if why:
                try:
                    extra = switchexec.show_fields(why)
                except Exception:  # noqa: BLE001 — 僅提示欄壞了仍要推回
                    extra = {}
                _emit({"decision": "block", "reason": why, **extra})
            elif msg:
                _emit({"systemMessage": msg})
            return 0
        if event != "PreToolUse":
            return 0
        if tool == "SendMessage":
            rc, text = roster.resume_gate(payload, os.environ)
        elif tool in converge.EXPAND_TOOLS:
            rc, text = converge.converge_verdict(payload, os.environ)
        else:
            return 0
        if rc == 2:
            sys.stderr.write(text)
            return 2
        if text:
            sys.stderr.write(text + "\n")
            _emit({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "additionalContext": text}})
        return 0
    except Exception:  # noqa: BLE001 — fail-open（P0：hook 崩潰不得演變成阻斷）
        return 0


if __name__ == "__main__":
    sys.exit(main())
