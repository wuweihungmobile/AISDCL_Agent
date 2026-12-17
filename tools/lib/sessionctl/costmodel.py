"""sessionctl 成本模型（R216；設計 SessionSwitch_CostModel_Design §3／§4.4／§11 掌舵者裁決）。

只留裁決後仍有作用對象的部分：快取**已經冷了**之後，續跑與換新誰便宜（F4），加上硬線不變式。
軟線 `T_soft`／hold 依掌舵者裁決（D-1＝③ 不設軟線、D-2＝hold 不實作）不在此，所以參數表
也不含 `B`、`N_lo`（那兩個只餵 F3）。純函式＋讀 env，不寫檔、不 spawn。

單位與 `tools/lib/wastecensus/reader.py` 同一組加權：cache_read 依模型（`read_weight`，
Opus／Sonnet 5.5＝0.05）／cache_write(1h) 2.0／cache_write(5m) 1.25。一個上下文 c token 的
session，快取過期後同 session 續跑必整份重寫
＝ `W_CC1·c`（主控 1 小時層）；開新 session 的接手成本＝ `F·(1+q)`（F＝實測接手成本，
q＝失去上下文的品質損失係數，q=1 治理決定，設計 §3.2）。
"""
from __future__ import annotations

import math
import os
import sys

#: 寫入加權（各世代同值：5 分鐘層 1.25、1 小時層 2.0；以基價 input＝1.0 為單位）。
W_CC1, W_CC5 = 2.0, 1.25

# ───────────────────────────────────────── 讀價係數表（唯一的家；OI-20261217-017、ADR §2.24 D1）
# 快取讀取價依模型：Opus／Sonnet 5.5＝基價 5%、Fable／Mythos 5.x＝2.5%、其餘 10%（官方價目）。
# 全專案只准從 `read_weight`／`write_weight`／`price_tier` 取讀價；`tools/lib/**` 其他處不得再
# 寫讀價字面（靜態鎖＝`wastecensus/ctx_line_audit.coefficient_literals`，白名單只有本區塊）。
# 〔係數表區塊 起〕
_READ_FAMILIES = (("opus-5-5", 0.05), ("sonnet-5-5", 0.05), ("fable-5", 0.025),
                  ("mythos-5", 0.025), ("haiku-5-5", 0.1))
_READ_DEFAULT = 0.1      # 其他／量不到的模型（含舊世代 4.x 的 10%）
_LEGACY_FAMILIES = ("opus-4", "sonnet-4", "haiku-4", "opus-3", "sonnet-3", "haiku-3")
_TIER_FAMILIES = ("haiku-5-5",)   # 提示 > 100,000 tokens 時整組單價 ×5
_TIER_THRESHOLD, _TIER_MULTIPLIER = 100_000, 5
_TTL_WRITE = {"5m": W_CC5, "1h": W_CC1}
#: 額度面（`qw_calc.p_of`）的讀取權重：與成本面 `read_weight` **分開的具名來源**，維持 0.1
#: （TCS-CtxThreshold §9 C 主控裁決②；M-CT5 量到訂閱額度照價目比例計時再開）。
QUOTA_READ_WEIGHT = 0.1
# 〔係數表區塊 止〕
SYNTHETIC_MODEL = "<synthetic>"
_warned_unknown: list[bool] = []


def _family(model) -> str:
    return str(model or "").strip().lower().replace(".", "-").replace("_", "-")


def _unknown_once(model) -> None:
    if _warned_unknown:
        return
    _warned_unknown.append(True)
    shown = repr(str(model)) if str(model or "").strip() else "（量不到模型名）"
    print(f"⚠️ 未知模型 {shown}：讀價係數取 {_READ_DEFAULT}（每行程只出聲一次；"
          "新模型請補 costmodel 係數表）", file=sys.stderr)


def price_tier(model, ctx) -> int:
    """Haiku 5.5 提示 > 100,000 tokens 時整組單價 ×5（回 5），其餘一律 1。"""
    fam = _family(model)
    big = ctx is not None and ctx > _TIER_THRESHOLD
    return _TIER_MULTIPLIER if big and any(t in fam for t in _TIER_FAMILIES) else 1


def read_weight(model, ctx=None) -> float:
    """快取讀取的加權係數（以該模型 tier-1 input 單價為單位，**已含** `price_tier` 乘數）。
    `<synthetic>`＝0（不計）；未知或量不到＝0.1 並每行程出聲一次。"""
    fam = _family(model)
    if str(model or "") == SYNTHETIC_MODEL:
        return 0.0
    for key, weight in _READ_FAMILIES:
        if key in fam:
            return weight * price_tier(model, ctx)
    if not any(key in fam for key in _LEGACY_FAMILIES):
        _unknown_once(model)
    return _READ_DEFAULT


def write_weight(model, ctx=None, ttl: str = "5m") -> float:
    """快取寫入的加權係數：5 分鐘層 1.25／1 小時層 2.0，已含 `price_tier` 乘數。"""
    if ttl not in _TTL_WRITE:
        raise ValueError(f"ttl 必須是 {sorted(_TTL_WRITE)}：{ttl!r}")
    if str(model or "") == SYNTHETIC_MODEL:
        return 0.0
    return _TTL_WRITE[ttl] * price_tier(model, ctx)

FRESH_COST_KEY = "AUTOSDD_SWITCH_FRESH_COST_UNITS"
VALUE_Q_KEY = "AUTOSDD_SWITCH_CONTEXT_VALUE_Q"

#: 觀測到的「流程內 autocompact」最小上下文（設計 §1.4-1：881,938）。硬線必須嚴格小於它，
#: 否則 autocompact 會搶在主動交棒之前把上下文砍到 1～2 萬（比交接包更失真，設計 X-2）。
#: 這是量測值不是定律：重量後只准上修，並同步 `quota_policy_env` 的 HARD 出廠值檢查。
OBSERVED_AUTOCOMPACT_MIN = 881_938


def _factory(name: str) -> float:
    import quota_policy_env  # noqa: PLC0415 — lazy：純資料模組，只有取出廠值時才需要

    return float(next(spec.default for spec in quota_policy_env.ENV_SPEC if spec.name == name))


def _param(name: str, env, *, minimum: float, downward_only: bool = False) -> float:
    """一個有限實數參數：env 缺席／空＝出廠值；非數字、NaN／inf、< `minimum` 一律退回出廠值
    並 stderr 出聲一次（同 `switch.threshold` 的紀律；壞值不拋、不靜默吞）。`downward_only`：
    方向鎖鍵（B、q_b）大於出廠值也退回出廠值（調高＝改出廠值，走 PRD §16.5）。"""
    base = _factory(name)
    raw = str((os.environ if env is None else env).get(name) or "").strip()
    if not raw:
        return base
    try:
        val = float(raw)
    except ValueError:
        val = math.nan
    if math.isfinite(val) and val >= minimum and not (downward_only and val > base):
        return val
    why = f"不是 ≥ {minimum:g} 的有限數" + ("且不得大於出廠值（只准下修）" if downward_only else "")
    print(f"⚠️ {name}={raw!r} {why} ⇒ 退回出廠值 {base:g}", file=sys.stderr)
    return base


def fresh_cost(env=None) -> float:
    """`F`：新 session 接手成本（加權單位；出廠 480,000＝實測中位）。必須 ≥ 1。"""
    return _param(FRESH_COST_KEY, env, minimum=1.0)


def value_q(env=None) -> float:
    """`q`：上下文價值係數（出廠 1.0；0＝只看 token 成本）。必須 ≥ 0。"""
    return _param(VALUE_Q_KEY, env, minimum=0.0)


def fresh_total(env=None) -> float:
    """`F·(1+q)`：換新 session 的總代價（含失去上下文的品質損失）。"""
    return fresh_cost(env) * (1.0 + value_q(env))


def fresh_ctx_threshold(env=None) -> float:
    """F4 的臨界上下文 `F(1+q)/W_CC1`（出廠 480,000 token）：c 超過它，冷快取下續跑的重寫
    成本就高過換新。"""
    return fresh_total(env) / W_CC1


def fresh_is_cheaper(c: int | float | None, *, cold: bool, env=None) -> bool:
    """(F4) 快取**已冷**時，換新 session 是否比同 session 續跑便宜：`W_CC1·c > F(1+q)`。

    · 快取仍熱 ⇒ 一律 False（讀價 `0.1c` 必小於 F；不是這條要判的情境）；
    · c 量不到（None／非正）⇒ False（FRESH 的代價是丟上下文，量不到不該單方面造成資訊損失）；
    · 邊界：c＝臨界值時相等 ⇒ False（嚴格大於才換新，與設計 §3.3 不等號一致）。
    """
    if not cold or c is None or c <= 0:
        return False
    return W_CC1 * c > fresh_total(env)


# ───────────────────────────────────────── 子代理重建代價（ADR §2.24 D2b／D5；rent、續棒閘共用）
SUB_STEADY_KEY = "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS"
SUB_REBUILD_KEY = "AUTOSDD_WATCH_AGENT_REBUILD_UNITS"
SUB_Q_KEY = "AUTOSDD_WATCH_AGENT_Q"
_POSITIVE = 1e-9  # 「非 >0 有限數退回出廠」：`_param` 的下限是含等號，取極小正數表「必須 >0」


def sub_steady_ctx(env=None) -> float:
    """`S_sub`：新子代理的穩態上下文（出廠 100,000；非 >0 有限數退回出廠並出聲）。"""
    return _param(SUB_STEADY_KEY, env, minimum=_POSITIVE)


def sub_rebuild_units(env=None) -> float:
    """`R_sub`：換新子代理的重建成本（加權單位；出廠 500,000）。"""
    return _param(SUB_REBUILD_KEY, env, minimum=_POSITIVE)


def sub_q(env=None) -> float:
    """`q_sub`：子代理失去上下文的品質損失係數（出廠 1.0）。"""
    return _param(SUB_Q_KEY, env, minimum=_POSITIVE)


def sub_rebuild_total(env=None) -> float:
    """`R_sub·(1+q_sub)`：累計租金（rent）與冷續棒重寫成本的共同門檻（出廠 1,000,000）。"""
    return sub_rebuild_units(env) * (1.0 + sub_q(env))


# ───────────────────────────────────────── 邊界成本換手 C 列（ADR-XPLAT-004 §2.20.1 D1）
STEADY_CTX_KEY = "AUTOSDD_SWITCH_STEADY_CTX_TOKENS"
BOUNDARY_Q_KEY = "AUTOSDD_SWITCH_BOUNDARY_Q"
BOUNDARY_MODE_KEY = "AUTOSDD_SWITCH_BOUNDARY_MODE"
BOUNDARY_MODES = ("auto", "notify", "off")
BOUNDARY_FLOOR_DIV = 3  # 到期另需 c−B ≥ B/3（放這裡而非 switchplan：不動 AT-CTL-48 常數集合鎖）


def steady_ctx(env=None) -> float:
    """`B`：新 session 的穩態上下文（出廠 150,000；下限 1,000；只准下修）。"""
    return _param(STEADY_CTX_KEY, env, minimum=1000.0, downward_only=True)


def boundary_q(env=None) -> float:
    """`q_b`：邊界換手的品質損失係數（出廠 2.0；下限 0；只准下修）。"""
    return _param(BOUNDARY_Q_KEY, env, minimum=0.0, downward_only=True)


def boundary_total(env=None) -> float:
    """`R＝F·(1+q_b)`：累計讀取溢價達此值即到期。"""
    return fresh_cost(env) * (1.0 + boundary_q(env))


def boundary_mode(env=None) -> str:
    """`AUTOSDD_SWITCH_BOUNDARY_MODE`：auto／notify／off；缺席或未知值退出廠值 `auto` 並出聲。"""
    raw = str((os.environ if env is None else env).get(BOUNDARY_MODE_KEY) or "").strip().lower()
    if raw in BOUNDARY_MODES:
        return raw
    if raw:
        print(f"⚠️ {BOUNDARY_MODE_KEY}={raw!r} 不是 {'／'.join(BOUNDARY_MODES)} ⇒ 退回 auto",
              file=sys.stderr)
    return "auto"


def boundary_due(premium: float | None, ctx: int | float | None, env=None) -> bool:
    """C 列到期條件：`A ≥ F·(1+q_b)` ∧ `c−B ≥ B/3`。`premium` 或 `ctx` 量不到（None）⇒ False
    （偏續跑，C 列整列不評）。"""
    if premium is None or ctx is None:
        return False
    steady = steady_ctx(env)
    return premium >= boundary_total(env) and ctx - steady >= steady / BOUNDARY_FLOOR_DIV


def f4_reason(c: int | float, env=None) -> str:
    """命中時給人看的理由字串（`fresh_reasons` 逐條列出用）。"""
    return (f"F4 快取已冷且續跑重寫 {W_CC1 * c:,.0f} 單位 > 換新 {fresh_total(env):,.0f} 單位"
            f"（上下文 {c:,} > 臨界 {fresh_ctx_threshold(env):,.0f} tokens）")
