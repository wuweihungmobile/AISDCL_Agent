"""合入與推送問非綠守衛的唯一一處（APD §21.12 十一）。

判準只住 `lib/ciwait/gate.py`；套件之間不互相 import，所以走它的 CLI。起不來、逾時、認不得的 rc 一律
當判不出（3），不當放行。
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

PASS, BLOCKED, UNKNOWN = 0, 1, 3
CLI = Path(__file__).resolve().parents[2] / "ci_wait.py"
TIMEOUT_SECONDS = 600


def ask(at: str, root: Path, tip: str, emit: Callable[[str], object], *, base: str = "",
        claim_only: bool = False, tree: Path | None = None) -> int:
    """`at`＝merge｜push；`root`＝主線工作樹（`gh` 靠它的 origin 認 repo）；`tree`＝候選提交所在的
    樹，與 `root` 不同時才給（合入用的 clone）。回 0 放行｜1 擋下｜3 判不出。"""
    argv = [sys.executable, str(CLI), "--red-gate", at, "--tip", tip,
            *(["--base", base] if base else []), *(["--claim-only"] if claim_only else []),
            *(["--tree", str(tree)] if tree else [])]
    try:
        got = subprocess.run(argv, cwd=root, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                             stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        emit(f"CI_RED_GATE=unknown at={at} reason=判準起不來_{type(exc).__name__}")
        return UNKNOWN
    for line in (got.stdout + got.stderr).splitlines():
        emit(line)
    return got.returncode if got.returncode in (PASS, BLOCKED) else UNKNOWN
