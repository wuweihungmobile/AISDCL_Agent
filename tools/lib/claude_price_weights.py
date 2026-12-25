"""Claude 快取讀寫價目係數（唯一的家；OI-20261217-017、ADR-XPLAT-004 §2.24 D1）。

只依賴標準庫的扁平單檔：`lib.sessionctl.costmodel` 與 `lib.wastecensus` 兩個套件各自 import 本檔，
不必互相越界 import（套件邊界鎖 `tools/tests/test_tools_lib_package_import_boundary.py`；
SSOT `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2 函式庫列）。

單位：以該模型 tier-1 input 單價＝1.0。快取讀取依模型版本：Opus／Sonnet 5.5、5.6＝基價 5%、
Fable／Mythos 5.1、5.2＝2.5%、其餘 10%（官方價目）；寫入 5 分鐘層 1.25、1 小時層 2.0。
全專案只准從 `read_weight`／`write_weight`／`price_tier` 取讀價；
`tools/lib/**` 其他處不得再寫讀價字面（靜態鎖＝`lib/wastecensus/ctx_line_audit.py` 的
`coefficient_literals`，白名單只有本檔的係數表區塊）。
"""
from __future__ import annotations

import re
import sys

#: 寫入加權（各世代同值：5 分鐘層 1.25、1 小時層 2.0；以基價 input＝1.0 為單位）。
W_CC1, W_CC5 = 2.0, 1.25

# 〔係數表區塊 起〕
#: 鍵＝精確版本（`家族-主[-次]`），不做前綴比對：`fable-5` 與 `fable-5-1` 是兩個價。
_READ_VERSIONS = {"opus-5-5": 0.05, "opus-5-6": 0.05, "sonnet-5-5": 0.05, "sonnet-5-6": 0.05,
                  "fable-5-1": 0.025, "fable-5-2": 0.025, "mythos-5-1": 0.025,
                  "mythos-5-2": 0.025, "haiku-5-5": 0.1, "opus-5": 0.1, "sonnet-5": 0.1,
                  "fable-5": 0.1, "mythos-5": 0.1}
#: tier-1 input 單價（USD／MTok；週用量去向報表換算跨模型權重用，官方價目 2026-12）。
#: 鍵以子字串比對、由具體到寬鬆；Haiku 5.5 超過 10 萬整組 ×5 仍由 price_tier 管。
_INPUT_USD = (("opus-5-5", 4.0), ("opus-5-6", 4.0), ("opus", 5.0), ("sonnet", 2.0),
              ("haiku-5-5", 0.1), ("haiku", 1.0), ("fable-5-2", 8.0), ("mythos-5-2", 8.0),
              ("fable", 10.0), ("mythos", 10.0))
_READ_DEFAULT = 0.1      # 其他／量不到的模型（含舊世代 4.x 的 10%）
_LEGACY_MARKS = ("opus-4", "sonnet-4", "haiku-4", "opus-3", "sonnet-3", "haiku-3",
                 "claude-3-")   # 舊世代一律 10%
_TIER_FAMILIES = ("haiku-5-5",)   # 提示 > 100,000 tokens 時整組單價 ×5
_TIER_THRESHOLD, _TIER_MULTIPLIER = 100_000, 5
_TTL_WRITE = {"5m": W_CC5, "1h": W_CC1}
#: 額度面（`quotawall_calc.p_of`）的讀取權重：與成本面 `read_weight` **分開的具名來源**，維持 0.1
#: （TCS-CtxThreshold §9 C 主控裁決②；M-CT5 量到訂閱額度照價目比例計時再開）。
QUOTA_READ_WEIGHT = 0.1
# 〔係數表區塊 止〕
SYNTHETIC_MODEL = "<synthetic>"
_warned_unknown: list[bool] = []


def _family(model) -> str:
    return str(model or "").strip().lower().translate(str.maketrans("._ ", "---"))


_VERSION = re.compile(r"(opus|sonnet|haiku|fable|mythos)-(\d{1,2})(?!\d)(?:-(\d{1,2})(?!\d))?")


def _version(fam: str) -> str:
    """`claude-fable-5-1[1m]` → `fable-5-1`；8 位日期尾碼不算次版號；認不出 ⇒ 空字串。"""
    found = _VERSION.search(fam)
    return "-".join(part for part in found.groups() if part) if found else ""


def is_known_model(model) -> bool:
    """係數表認得這個版本（含 `<synthetic>` 與舊世代）；否則要補表。"""
    fam = _family(model)
    return (str(model or "") == SYNTHETIC_MODEL or _version(fam) in _READ_VERSIONS
            or any(mark in fam for mark in _LEGACY_MARKS))


def _unknown_once(model) -> None:
    if _warned_unknown:
        return
    _warned_unknown.append(True)
    shown = repr(str(model)) if str(model or "").strip() else "（量不到模型名）"
    print(f"⚠️ 未知模型 {shown}：讀價係數取 {_READ_DEFAULT}（每行程只出聲一次；"
          "新模型請補 claude_price_weights 係數表）", file=sys.stderr)


def input_usd_per_mtok(model) -> float:
    """tier-1 input 單價；`<synthetic>`／未知模型＝0（報表另列未知、不猜價）。"""
    fam = _family(model)
    return next((usd for key, usd in _INPUT_USD if key in fam), 0.0)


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
    weight = _READ_VERSIONS.get(_version(fam))
    if weight is not None:
        return weight * price_tier(model, ctx)
    if not is_known_model(model):
        _unknown_once(model)
    return _READ_DEFAULT


def write_weight(model, ctx=None, ttl: str = "5m") -> float:
    """快取寫入的加權係數：5 分鐘層 1.25／1 小時層 2.0，已含 `price_tier` 乘數。"""
    if ttl not in _TTL_WRITE:
        raise ValueError(f"ttl 必須是 {sorted(_TTL_WRITE)}：{ttl!r}")
    if str(model or "") == SYNTHETIC_MODEL:
        return 0.0
    return _TTL_WRITE[ttl] * price_tier(model, ctx)
