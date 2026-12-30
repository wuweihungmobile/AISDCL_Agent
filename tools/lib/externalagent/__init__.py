"""外部模型代理：把外部模型當子代理，工作者關在 Docker 容器裡（PRD §4.8；ADR-XPLAT-020）。

`tools/lib/*` 的同層模組一律以裸名 import（見 `lib/ciwait/__init__.py`），所以這裡把 `tools/lib`
補進 `sys.path`（只在缺席時 append）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_LIB = str(Path(__file__).resolve().parents[1])
if _LIB not in sys.path:
    sys.path.append(_LIB)
