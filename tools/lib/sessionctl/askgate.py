"""AskUserQuestion 閘：背景代理在飛時，主控不得停在等人（ADR-XPLAT-004 §2.21 D1／D2；DEF-200-690）。

WHY：AskUserQuestion 讓回合不結束，harness 就不交付背景代理的完成通知，`sessionctl watch` 這個
唯一叫醒源也失效（sid 4a45bc75 2026-11-20 10:47:47～17:46:40 卡 418.9 分鐘、12 則通知排隊、
醒來冷重寫 313,174 token）。本檔是**判準單一家**：PreToolUse 閘（`pretool_verdict`）與 Stop 守衛
`check_pending_handoff.py` 的推回文案（D2）共用 `inflight_agents`，兩支守衛不會給出互相矛盾的指令。

在飛判準沿用 `roster`（payload `background_tasks` 優先、缺席才退 `roster.running` 純讀檔）；
`seal.agents_running` 是同判準的布林形態，已改為委派本檔，不留第二份。

誠實劃界：PreToolUse payload 是否帶 `background_tasks` 未查證——缺席就退讀檔；任何例外一律
fail-open（空清單／放行）。擋的只有主控本人；子代理、無人窗口、模式非 auto 一律放行。
"""
from __future__ import annotations

import os
from datetime import datetime

from . import roster

ASK_TOOL = "AskUserQuestion"
TRACE_EVENT = "askgate_block"


def inflight_agents(payload: dict, sid: str = "", *, now: datetime | None = None) -> list[dict]:
    """在飛的背景**代理**清單（背景 shell 不算）；任何例外 ⇒ `[]`（fail-open）。

    payload 有 `background_tasks`：取 `type == "subagent"` 且 status 為 running（缺 status 視為
    running，與 `roster._running_text` 同讀法）；欄位缺席：退 `roster.running(sid)` 純讀檔。"""
    try:
        if not isinstance(payload, dict):
            return []
        tasks = roster._tasks(payload)
        if tasks is not None:
            return [t for t in tasks if t.get("type") == "subagent"
                    and str(t.get("status") or "running") == "running"]
        sid = sid or roster._payload_sid(payload)
        if not sid:
            return []
        return roster.running(sid, projects_dir=roster._payload_projects(payload), now=now)
    except Exception:  # noqa: BLE001 — 判不出＝當作沒有（hook 不得因此崩潰）
        return []


def block_text(count: int) -> str:
    """阻斷訊息：「在飛」「代決」「TaskStop」三關鍵字與三條出路（REQ-SUP-02）。"""
    return (f"🔴 有 {count} 支背景代理在飛：AskUserQuestion 會讓你停在等人，代理交卷與 watch 叫醒"
            "全部排隊（2026-11-20 sid 4a45bc75 實例卡 7 小時）。出路：①能代決就代決，並把 WHY "
            "寫進帳本或 commit；②真屬只能由人決定的兩類（不可復原的整體毀壞、非訂閱制且費用 > 50 "
            "美元）⇒ 先 TaskStop 在飛代理，或等它們交卷（watch 會叫醒你）再問；③K=1 須掌舵者親打"
            "的決定，照舊寫在回覆裡並標明「須掌舵者親打」。\n")


def pretool_verdict(payload: dict, env=None, *, now: datetime | None = None) -> tuple[int, str]:
    """PreToolUse／AskUserQuestion：回 `(rc, 訊息)`；阻斷＝`(2, 訊息)`（並落痕跡 `askgate_block`）。

    擋 ⇔ 工具是 AskUserQuestion ∧ 主控本人（payload 無 `agent_id`）∧ 非 `AUTOSDD_UNATTENDED` ∧
    換手模式為 auto ∧ 在飛代理 ≥ 1。解析不到／任何例外 ⇒ `(0, "")`。"""
    try:
        env = os.environ if env is None else env
        if not isinstance(payload, dict) or payload.get("tool_name") != ASK_TOOL:
            return 0, ""
        if payload.get("agent_id") or env.get("AUTOSDD_UNATTENDED"):
            return 0, ""
        from . import switch  # noqa: PLC0415 — lazy：只在真的要判時付 import 成本

        if switch.switch_mode(env) != "auto":
            return 0, ""
        sid = roster._payload_sid(payload)
        agents = inflight_agents(payload, sid, now=now)
        if not agents:
            return 0, ""
        switch.trace(TRACE_EVENT, session_id=sid, inflight=len(agents))
        return 2, block_text(len(agents))
    except Exception:  # noqa: BLE001 — fail-open（P0）
        return 0, ""
