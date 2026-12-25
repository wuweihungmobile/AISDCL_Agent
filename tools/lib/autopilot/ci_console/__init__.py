"""快檢單位的起法：照 GitHub Windows 分片 worker（OI-20261225-009）。

worker 匯入 `parallel_shard` 時把自己的 stdio 改成 UTF-8，它再起的子行程則落到 runner 的 cp1252。
前者由 `_MAIN` 照做，後者由同目錄的 `sitecustomize.py` 重現。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
_TOOLS = str(Path(__file__).resolve().parents[3])
# 單位自身 UTF-8 走唯一實作 `_stdio_utf8`（受測樹在 PYTHONPATH 上的那份優先，沒有才用快檢自己的）
_MAIN = ("import sys, unittest\n"
         f"sys.path.append({_TOOLS!r})\n"
         "import _stdio_utf8\n"
         f"sys.path.remove({_TOOLS!r})\n"
         "unittest.main(module=None, argv=['unittest', sys.argv[1]])")


def unit_argv(python: str, unit: str) -> list[str]:
    return [python, "-c", _MAIN, unit]


def unit_env(env: Mapping[str, str]) -> dict[str, str]:
    out = {k: v for k, v in env.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    out["PYTHONPATH"] = os.pathsep.join(p for p in (HERE, out.get("PYTHONPATH", "")) if p)
    return out
