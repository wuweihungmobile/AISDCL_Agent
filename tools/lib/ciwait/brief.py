"""SessionStart 簡報的 main CI 燈號（REQ-AP-CI-32；APD §21.15）。

WHY：2026-12-21 的排程型紅掛了 21 小時，開窗簡報一字未提。本模組只讀稽核快取
`ci_red_audit.json`（與 Stop 收尾閘同一份）；快取過期或缺席時，以背景子行程跑
`ci_wait --sweep` 刷新（零 token、不等待、輸出落痕跡目錄 `ci_red_sweep.log`）。
只在**真實 session**（逐字稿位於 Claude 的 projects 目錄）出聲與刷新：測試與沙盒不得因組簡報
而打真 GitHub。任何失敗都不得擋 SessionStart。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import redaudit

LOG_FILE = "ci_red_sweep.log"
MARK_FILE = "ci_red_sweep.spawned"
#: 兩次背景刷新至少間隔（分鐘）：多視窗同時開時只起一支。
SPAWN_GAP_MIN = 10
_CLI = Path(__file__).resolve().parents[2] / "ci_wait.py"


def is_real_session(transcript: str | None, env: dict[str, str] | None = None) -> bool:
    """逐字稿在 Claude projects 目錄下，且不在測試圍籬／CI／痕跡覆寫之中。"""
    env = dict(os.environ if env is None else env)
    if not transcript or env.get("AUTOSDD_TRACE_DIR") or env.get("GITHUB_ACTIONS"):
        return False
    import endurance_env  # noqa: PLC0415 — tools/lib 由套件 __init__ 補進 sys.path
    if endurance_env.fenced_root() is not None:
        return False
    home = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return Path(transcript).resolve().is_relative_to((home / "projects").resolve())


def spawn_sweep(now: float, popen: Callable[..., object] = subprocess.Popen) -> str:
    """背景起一支 `ci_wait --sweep`；回 `started`／`recent`／`failed`。"""
    try:
        trace = redaudit._trace_dir()
        mark = trace / MARK_FILE
        if mark.is_file() and now - mark.stat().st_mtime < SPAWN_GAP_MIN * 60:
            return "recent"
        mark.write_text(f"{now:.0f}\n", encoding="utf-8")
        flags = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        with (trace / LOG_FILE).open("w", encoding="utf-8") as log:
            popen([sys.executable, str(_CLI), "--sweep"], cwd=str(_CLI.parents[1]),
                  stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                  env={**os.environ, "PYTHONUTF8": "1"}, **flags)
    except (OSError, subprocess.SubprocessError, ValueError):
        return "failed"
    return "started"


def brief_line(*, now: float | None = None,
               popen: Callable[..., object] = subprocess.Popen) -> str:
    """一行燈號（不含前導標點）。"""
    now = time.time() if now is None else now
    cache = redaudit.read_cache()
    at = cache.get("at")
    orphans = cache.get("orphans") or []
    note = redaudit.guard_note(cache.get("guard_ok_at"), now)
    tail = f"；{note}" if note else ""
    if isinstance(at, (int, float)) and now - at <= redaudit.GATE_FRESH_MIN * 60:
        age = f"{(now - at) / 60:.0f} 分前稽核"
        if orphans:
            return (f"main CI：🔴 無主紅 {len(orphans)} 支（{age}；"
                    f"`python tools/ci_wait.py --red-audit` 看明細，不處置不得收工）{tail}")
        return f"main CI：無無主紅（{age}）{tail}"
    state = {"started": "已在背景刷新", "recent": "背景刷新進行中",
             "failed": "背景刷新起不來"}[spawn_sweep(now, popen)]
    last = f"；過期快取顯示無主紅 {len(orphans)} 支" if orphans else ""
    return f"main CI：稽核快取{'過期' if at else '缺席'}，{state}{last}{tail}"
