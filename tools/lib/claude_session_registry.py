"""harness 行程登記目錄 `~/.claude/sessions` 的唯讀讀取（跨套件共用：sessionctl 判活與 realverify
孤兒掃描都要；扁平單檔、只依賴標準庫。自 `sessionctl/procstop.py` 搬出，該檔原名重新匯出）。"""
from __future__ import annotations

import json
from pathlib import Path


def sessions_dir() -> Path:
    """`~/.claude/sessions`（harness 的行程登記目錄：`<pid>.json`＝`sessionId`／`procStart`／
    `status`…）。"""
    return Path.home() / ".claude" / "sessions"


def registry_rows(folder: Path | None = None) -> list[dict]:
    """登記檔全部列（壞檔略過）；每列補 `pid`（取檔名，檔內 `pid` 優先）。讀不到回空。"""
    rows: list[dict] = []
    try:
        for path in (folder or sessions_dir()).glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                pid = data.get("pid") if isinstance(data.get("pid"), int) else (
                    int(path.stem) if path.stem.isdigit() else None)
                rows.append(dict(data, pid=pid))
    except OSError:
        pass
    return rows
