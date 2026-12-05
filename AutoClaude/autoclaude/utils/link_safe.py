"""`git worktree remove` 之前先拆樹內連結（junction／symlink）——DEF-200-702。

Git for Windows（實測 2.51.0）的 `git worktree remove` 會穿透 worktree 內的 junction，遞迴刪掉
連結目標（2026-12-06 主樹 `.venv` 因代理 worktree 的 `.venv` junction 被刪光）。根層對應實作＝
`tools/lib/link_safe_remove.py`；AutoClaude 是獨立套件、不 import 根層 `tools/`，故在此保留同判準
的最小副本，兩份由根層鎖 `tools/tests/test_link_safe_remove.py` 一起釘住。
"""

from __future__ import annotations

import os
import stat

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_link(path: str) -> bool:
    """symlink 或 Windows reparse point（3.11 的 `os.path.islink` 對 junction 回 False）。"""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def detach_links(root: str) -> list[str]:
    """拆掉 `root` 樹內全部連結本身、不進入目標；回拆不掉者。"""
    failed: list[str] = []
    stack = [os.fspath(root)]
    while stack:
        cur = stack.pop()
        if is_link(cur):
            try:
                try:
                    os.unlink(cur)
                except OSError:
                    os.rmdir(cur)  # 目錄型連結；非空真目錄 rmdir 必失敗、不誤刪
            except OSError as exc:
                failed.append(f"{cur}: {exc}")
            continue
        try:
            with os.scandir(cur) as it:
                stack.extend(e.path for e in it if is_link(e.path) or e.is_dir())
        except OSError:
            continue
    return failed
