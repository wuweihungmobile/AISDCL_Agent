"""合入載具暫存根（clone／scratch）的收尾刪除與孤兒回收（OI-20261215-002、APD §3.5）。

WHY 獨立模組：`merge.py` 已在 LOC tier 上限；且刪除判準（連結安全、唯讀 .git 物件、留痕）
是一件獨立的事。舊作法 `shutil.rmtree(scratch, ignore_errors=True)` 在 Windows 遇到唯讀
`.git/objects/*`（測試在 scratch 下建的假 repo）會靜默整批刪不掉，D:\\tmp 逐次累積殘渣。
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from lib import link_safe_remove

from . import outcome

ORPHAN_MAX_AGE_SECONDS = 4 * 3600  # 大於全套逾時（3h）：持鎖下仍存在的更舊根必為被殺行程的遺留
_ROOT_NAME = re.compile(r"^autopilot-(scratch-)?[0-9a-f]{8}$")


def ready_root(root: Path | str) -> Path:
    """回傳已存在的載具暫存根：量可用空間與卷冊（`disk_usage`／`stat`）都要它先在。"""
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    return path


def remove_root(path: Path, home: Path | None, branch: str = "") -> bool:
    """連結安全地遞迴刪 `path`（唯讀檔 chmod 重試）；刪不掉＝trace 留痕並回 False，不丟例外。"""
    try:
        failed = link_safe_remove.rmtree(path)
        left = [str(p) for p in failed] or ([str(path)] if path.exists() else [])
    except OSError as exc:  # 被占用（WinError 32）等：不得讓收尾蓋掉合入結局，但必須留痕
        left = [f"{path}: {exc}"]
    if left:
        outcome.trace(home, branch=branch, step="cleanup_failed", root=str(path), left=left[:5])
    return not left


def gc_stale(
    tmp: Path, home: Path | None, *, now: float | None = None, max_age: int = ORPHAN_MAX_AGE_SECONDS
) -> list[str]:
    """持鎖時呼叫：刪 `tmp` 下 mtime 超過 `max_age` 的 `autopilot-[scratch-]<8hex>` 孤兒根。"""
    cutoff = (time.time() if now is None else now) - max_age
    removed: list[str] = []
    try:
        entries = list(tmp.iterdir())
    except OSError:
        return removed
    for p in entries:
        try:
            old = _ROOT_NAME.match(p.name) and p.is_dir() and p.stat().st_mtime < cutoff
        except OSError:
            continue
        if old and remove_root(p, home):
            removed.append(p.name)
    if removed:
        outcome.trace(home, step="orphan_gc", removed=removed)
    return removed
