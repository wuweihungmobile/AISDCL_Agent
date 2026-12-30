"""`--pace`／`sessionctl status` 的外部代理一行（PRD §4.8；TCS §10）。

只以子行程呼叫 `external_agent.py route --pace-line`（不起工作者、不改既有行）；任何失敗回固定一行。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_ENTRY = Path(__file__).resolve().parents[1] / "external_agent.py"
UNMEASURED = "external: 量不到\n"


def line(timeout: float = 20) -> str:
    try:
        got = subprocess.run(
            [sys.executable, str(_ENTRY), "route", "--pace-line"], capture_output=True,
            timeout=timeout, encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return UNMEASURED
    first = (got.stdout or "").strip().split("\n")[0].strip()
    return f"{first}\n" if got.returncode == 0 and first.startswith("external:") else UNMEASURED
