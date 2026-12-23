"""SelfImproving 自有寫入面的路徑前綴 SSOT。

跨套件共用：selfimproving 巡邏／提交白名單與 sessionctl 的 spawn 前置排除都要，故扁平、零依賴
（sessionctl 不得 import selfimproving 套件）。
"""
from __future__ import annotations

LEDGER_REL = "docs/06_quality/SelfImproving_Event_Ledger.jsonl"
PROPOSALS_REL = "docs/06_quality/SelfImproving_Proposals"
OBS_LEDGER_PREFIX = "docs/06_quality/SelfImproving_Observation_Ledger"
BACKTEST_PREFIX = "docs/06_quality/SelfImproving_Backtest/"  # P6：回測案例檔與結果帳本（SI 自有）
#: SI 自有寫入面（巡邏與 SI 動詞會自動寫的路徑前綴）。公開 SSOT，別處不得另抄一份（DEF-200-609）。
OWN_PREFIXES = (LEDGER_REL, PROPOSALS_REL + "/", OBS_LEDGER_PREFIX,
                "docs/06_quality/SelfImproving_Protocol/research_registry.json", BACKTEST_PREFIX)
