"""換 session／監督門檻：環境變數鍵名與 `threshold()` 取值（只依標準庫＋純資料 quota_policy_env）。

WHY 扁平單檔（OI-20261208-018）：`sessionctl.switch` 與只讀量測工具 `wastecensus` 都要取同一個
門檻；wastecensus 不得 import sessionctl 套件（落點 SSOT：跨模組只准 import 共用單檔），
所以門檻的鍵名與取值判準獨立成本檔，`switch.py` 以原名重新匯出（呼叫端與測試一字不改）。
出廠值與說明只有 `quota_policy_env.ENV_SPEC` 一個家（本檔不寫第二份數字）。
"""
from __future__ import annotations

import os
import sys

#: 門檻的環境變數名。
R1_KEY = "AUTOSDD_SWITCH_R1_CTX_TOKENS"  # 退役（R216）：25 萬換窗由硬線承接，只剩讀取＋出聲
R2_KEY = "AUTOSDD_SWITCH_R2_COMPACTIONS"
R3_KEY = "AUTOSDD_SWITCH_R3_CACHE_CREATION_TOKENS"  # 退役（R216）：由 F4 成本選路取代
STALE_HOURS_KEY = "AUTOSDD_STALE_SESSION_HOURS"
AGENT_TOKENS_KEY = "AUTOSDD_RESUME_AGENT_TOKENS"  # D6 續棒閘（消費端用 `threshold()` 取）
HANDOFF_TTL_KEY = "AUTOSDD_HANDOFF_TTL_HOURS"  # D4 公告存活
ROSTER_QUIET_KEY = "AUTOSDD_ROSTER_QUIET_MINUTES"  # D7 名冊「安靜」門檻
#: 換 session 的唯一上下文線（R216 起 850,000，低於流程內 autocompact 最小點 881,938；
#: 不再要求「已出聲」）：主控上下文達此值 ⇒ 擋 Agent／Task／Workflow、Stop 推回封存、
#: `advise_once` 出聲。判準住 `converge.py`／`seal.py`／`handoff.py`。
HARD_CTX_KEY = "AUTOSDD_SWITCH_HARD_CTX_TOKENS"
#: 背景代理監督（`watch.py`）的三個門檻鍵；只有 ctx 上限方向鎖（放大＝代理可無限長大）。
WATCH_STALL_KEY = "AUTOSDD_WATCH_STALL_MINUTES"
WATCH_WALL_KEY = "AUTOSDD_WATCH_AGENT_WALL_MINUTES"
#: 退役（OI-20261217-017，ADR-XPLAT-004 §2.24 D2）：20 萬固定線已拿掉，常數只剩「有設值時出聲
#: 已退役」的用途，不在 `ENV_SPEC`、不走 `threshold()`。
WATCH_CTX_KEY = "AUTOSDD_WATCH_AGENT_CTX_TOKENS"
#: 子代理品質硬線（只准下修）與租金叫醒 rent 三參數（治理校準值，不設方向鎖；TCS §9 疑義 B）。
WATCH_HARD_CTX_KEY = "AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS"
WATCH_STEADY_KEY = "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS"
WATCH_REBUILD_KEY = "AUTOSDD_WATCH_AGENT_REBUILD_UNITS"
WATCH_Q_KEY = "AUTOSDD_WATCH_AGENT_Q"
#: 方向鎖：這四個只准下修（放寬＝退回 E1：20 MB／60 萬 token 的舊 session 仍被整份重讀；
#: 硬線放寬＝越過 autocompact 點、上下文被摘要砍光）。R1／R3 已退役，不在此列。
#: `STALE_SESSION_HOURS` 刻意不在內：調小更積極拆哨兵、調大更晚拆，兩向都有風險（主控裁決 7）。
_DOWNWARD_ONLY = (R2_KEY, AGENT_TOKENS_KEY, HARD_CTX_KEY, WATCH_HARD_CTX_KEY)


def _factory(name: str) -> object:
    import quota_policy_env  # noqa: PLC0415 — lazy：純資料模組，只有取出廠值時才需要

    return next(spec.default for spec in quota_policy_env.ENV_SPEC if spec.name == name)


def threshold(name: str, env=None) -> tuple[int, str]:
    """一個正整數門檻：`(值, note)`。env 缺席／空＝出廠值；病態值（非整數／<1）與方向鎖鍵的放寬值
    （> 出廠值）一律退回出廠值並 stderr 出聲一次（`note` 非空；同 `_transcript_cap` 的紀律）。"""
    base, raw = int(_factory(name)), str((os.environ if env is None else env).get(name) or "").strip()  # noqa: E501
    if not raw:
        return base, ""
    try:
        val = int(raw)
    except ValueError:
        val = 0
    if val < 1:
        note = f"{name}={raw!r} 是病態值（非正整數）⇒ 退回出廠值 {base:,}"
    elif name in _DOWNWARD_ONLY and val > base:
        note = f"{name}={val:,} 大於出廠值 {base:,}（只准下修、不准放寬）⇒ 退回出廠值"
    else:
        return val, ""
    print(f"⚠️ {note}", file=sys.stderr)
    return base, note
