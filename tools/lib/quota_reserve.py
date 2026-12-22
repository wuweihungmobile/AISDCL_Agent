"""週額度保留段（REQ-QW-90～94；QuotaVerdict 設計 §3.7）——純函式，零 I/O。

距週重置還遠時，自主工作（OIR 第七類停、驅動器花額度案例、無人續跑、SI 巡邏）用到
`halt − 保留量(剩餘天數)` 就停，把剩下的週額度留給掌舵者親自打字的提示與 main CI 真紅的修復。
保留量隨重置接近線性歸零 ⇒ 重置前自然用到 100%（掌舵者 2026-11-07 指令，不做平均攤平）。

    保留量 pp ＝ min(上限 pp, 每天 pp × 剩餘天數)
    自主解除時刻 ＝ 重置 − max(0, halt − 已用 − RELEASE_STEP_PP) ÷ 每天 pp 天

出廠值校準（2026-12-15～18 真逐字稿價格加權：1pp ≈ $2.66；主控單次呼叫均值 $0.079；
CI 紅修復子代理樣本中位 0.65pp、p75 1.2pp、最大 5.9pp；一個滿的 5 小時窗 ≈ 13～15pp）：
每天 2pp ≈ 66 次主控呼叫（約 6～7 則真人請求），上限 12pp ≈ 一次架構級紅修復＋兩次常規紅修復。

判決只有 `quota_ruling.ruling()` 一家呼叫本檔；消費端只讀 `Ruling.reserve_until`，不得自比門檻。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

PER_DAY_KEY = "AUTOSDD_QUOTA_RESERVE_PP_PER_DAY"
MAX_KEY = "AUTOSDD_QUOTA_RESERVE_MAX_PP"
PER_DAY_DEFAULT, MAX_DEFAULT = 2.0, 12.0
PER_DAY_RANGE, MAX_RANGE = (0.0, 10.0), (0.0, 30.0)
#: 解除時要先空出這麼多 pp 才叫醒：避免「解除一點點 ⇒ 立刻又進保留段」的鋸齒式重登記
RELEASE_STEP_PP = 3.0


@dataclass(frozen=True)
class Reserve:
    pp: float                 # 目前保留量
    until: datetime           # 自主工作最早解除時刻（≤ 週重置）


def _number(env, key: str, default: float, bounds: tuple[float, float]) -> float:
    try:
        value = float(str((env or {}).get(key, "")).strip() or default)
    except ValueError:
        return default
    lo, hi = bounds
    return value if math.isfinite(value) and lo <= value <= hi else default


def config(env) -> tuple[float, float]:
    """`(每天 pp, 上限 pp)`；壞值／越界退出廠值；任一為 0 ⇒ 保留段停用。"""
    return (_number(env, PER_DAY_KEY, PER_DAY_DEFAULT, PER_DAY_RANGE),
            _number(env, MAX_KEY, MAX_DEFAULT, MAX_RANGE))


def evaluate(used_pct: float, reset: datetime, now: datetime, halt_pct: float,
             per_day: float, max_pp: float) -> Reserve | None:
    """保留段是否生效：`used ≥ halt − 保留量` 且 `used < halt`（≥halt 由 HALT_WEEKLY 管）。"""
    days = (reset - now).total_seconds() / 86400.0
    if per_day <= 0 or max_pp <= 0 or days <= 0 or used_pct >= halt_pct:
        return None
    pp = min(max_pp, per_day * days)
    if used_pct < halt_pct - pp:
        return None
    free_days = max(0.0, halt_pct - used_pct - RELEASE_STEP_PP) / per_day
    return Reserve(pp, reset - timedelta(days=free_days))
