"""推送後等 GitHub CI 的專用等待工具。

本體在 `lib/ciwait/core.py`（等待迴圈）與 `once.py`（`--once` 單次查詢），命令列薄殼在
`tools/ci_wait.py`；`capacity.py`＝雲端容量判準與有上限重跑、`failures.py`＋`classify.py`＝
失敗擷取與成因分類、`ghio.py`＝gh／git 執行縫與共用小工具；
CI 非綠看板（APD §21.12）＝`model`（凍結型別）→`population`（母體與對帳）→`evidence`（取證）
→`decide`（判定）→`actuate`（重跑／缺陷群／刪除）→`board`（儲存與固定 Issue）→`local`（本機對帳、
簡報、派修）→`repair`（無人修復），由 `tick` 串成一趟。落點見根層模組落點 SSOT。

`tools/lib/*` 的同層模組一律以裸名 import（見 `lib/sessionctl/__init__.py`），所以這裡把 `tools/lib`
補進 `sys.path`（只在缺席時 append）；本套件用它取痕跡目錄 SSOT `endurance_env.trace_dir()`。
"""
from __future__ import annotations

import sys
from pathlib import Path

_LIB = str(Path(__file__).resolve().parents[1])
if _LIB not in sys.path:
    sys.path.append(_LIB)
