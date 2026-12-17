"""推送後等 GitHub CI 的專用等待工具。

本體在 `lib/ciwait/core.py`（等待迴圈）與 `once.py`（`--once` 單次查詢），命令列薄殼在
`tools/ci_wait.py`；`capacity.py`＝雲端容量判準與有上限重跑、`failures.py`＋`classify.py`＝
失敗擷取與成因分類、`census.py`＝CI-09 歸因普查、`ghio.py`＝gh／git 執行縫與共用小工具；
`heal.py`／`backoff.py`／`mainred.py`＝紅轉綠、退避、main 紅哨（APD §21.12～13）；`redaudit.py`
＝無主紅稽核、`reroute.py`＝macOS 容量改道、`flaky.py`＝重跑轉綠偶發登記、`oirview.py`＝OIR 唯讀視圖
（APD §21.14）。落點見根層模組落點 SSOT。

`tools/lib/*` 的同層模組一律以裸名 import（見 `lib/sessionctl/__init__.py`），所以這裡把 `tools/lib`
補進 `sys.path`（只在缺席時 append）；本套件用它取痕跡目錄 SSOT `endurance_env.trace_dir()`。
"""
from __future__ import annotations

import sys
from pathlib import Path

_LIB = str(Path(__file__).resolve().parents[1])
if _LIB not in sys.path:
    sys.path.append(_LIB)
