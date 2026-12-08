"""監督／保溫背景 shell 的指令字樣判準（`sessionctl.py watch`／`keepwarm`）：單一家、只依標準庫。

WHY 扁平單檔（OI-20261208-018）：sessionctl 的監督憑證、冷叫醒閘豁免、Stop 出聲都靠它；只讀量測工具
`wastecensus` 重放同一判準時不得 import sessionctl 套件（落點 SSOT：跨模組只准 import 共用單檔），
故判準獨立成本檔，`sessionctl.roster` 以原名重新匯出。
容忍腳本路徑後的引號（PowerShell 形態 `& 'py' '<絕對路徑>/sessionctl.py' watch`，DEF-200-615）。
"""
from __future__ import annotations

import re

WATCH_CMD_RE = re.compile(r"sessionctl\.py[\"']?\s+watch\b")
KEEPWARM_CMD_RE = re.compile(r"sessionctl\.py[\"']?\s+keepwarm\b")
