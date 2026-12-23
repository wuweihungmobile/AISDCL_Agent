"""刪除目錄樹前先拆連結（junction／symlink）的唯一入口（DEF-200-702；2026-12-06 主 `.venv` 事故）。

事故：autopilot merge 收尾對代理 worktree 執行 `git worktree remove`；該 worktree 的 `.venv` 是
指向主樹 `.venv` 的 junction，Git for Windows（實測 2.51.0）**穿透 junction** 遞迴刪掉目標內容
（`Lib`、`pyvenv.cfg` 全滅，只剩被行程占用的 `Scripts\\python.exe`），全部 hook 載具 fail-open。

拋棄式沙盒實測（`tools/tests/test_link_safe_remove.py` 以真 junction 重放）：
- `git worktree remove`（帶不帶 `--force` 皆然）＝**穿透**。
- `shutil.rmtree`（3.8 起 `_rmtree_isdir`／`_rmtree_islink` 排除 mount point）、`git clean -fdx`、
  PowerShell 5.1／7 `Remove-Item -Recurse` ＝不穿透。
⇒ 危險原語是 `git worktree remove`，修法是「交給 git 之前先把樹內所有連結拆成只剩連結本身」；
本模組的 `rmtree` 同樣先拆連結，讓不依賴直譯器版本細節（3.12 起改寫 rmtree 判準）。

判準：`lstat` 的 `S_ISLNK`，或 Windows 的 `FILE_ATTRIBUTE_REPARSE_POINT`（junction 在 3.11 的
`os.path.islink` 回 False，不能只看它）。走訪自己寫：`os.walk` 在 3.11 Windows 會走進 junction。
拆不掉（權限、被占用）＝回失敗清單，呼叫端**不得**接著交給 git 或遞迴刪。
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeVar

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_R = TypeVar("_R")


def is_link(path: str | os.PathLike[str]) -> bool:
    """`path` 本身是 symlink 或 Windows reparse point（junction 含在內）；不存在回 False。"""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _unlink_one(path: str) -> None:
    """只刪連結本身：目錄型連結（junction、目錄 symlink）在 Windows 須 `rmdir`。"""
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)  # 非空的真目錄 rmdir 必失敗，不會誤刪內容


def _iter_links(root: str, failed: list[str]) -> Iterator[str]:
    """逐一產出 `root` 樹內（含 `root` 本身）的連結、不進入連結目標；讀不了的目錄記進 `failed`。"""
    stack = [root]
    while stack:
        cur = stack.pop()
        if is_link(cur):
            yield cur
            continue
        try:
            with os.scandir(cur) as it:
                entries = [e.path for e in it]
        except NotADirectoryError:
            continue
        except OSError as exc:
            if os.path.isdir(cur):
                failed.append(f"{cur}: {exc}")
            continue
        for p in entries:
            if is_link(p) or os.path.isdir(p):
                stack.append(p)


def detach_links(root: str | os.PathLike[str]) -> list[str]:
    """拆掉 `root` 樹內（含 `root` 本身）全部連結、不進入連結目標；回拆不掉者的說明。"""
    failed: list[str] = []
    for link in _iter_links(os.fspath(root), failed):
        try:
            _unlink_one(link)
        except OSError as exc:
            failed.append(f"{link}: {exc}")
    return failed


def first_link(root: str | os.PathLike[str]) -> str | None:
    """`detach_links` 的唯讀版：回樹內第一個連結的路徑，沒有或樹不存在回 None（守衛的判準來源）。"""
    return next(_iter_links(os.fspath(root), []), None)


def _chmod_retry(func: Callable[..., object], p: str, _exc: object) -> None:
    os.chmod(p, stat.S_IWRITE)  # Windows 的唯讀 .git 物件
    func(p)


def rmtree(path: str | os.PathLike[str], *, ignore_errors: bool = False) -> list[str]:
    """先拆連結再遞迴刪。拆不掉任何連結＝**不刪**，回失敗清單（`ignore_errors` 只管刪除階段）。
    Windows 一律走 `\\\\?\\` 長路徑：測試 clone 的深層檔會超過 260 字元，刪到一半即停。"""
    if os.name == "nt" and not os.fspath(path).startswith("\\\\"):
        path = "\\\\?\\" + os.path.abspath(path)
    if not os.path.lexists(path):
        return []
    failed = detach_links(path)
    if failed:
        return failed
    if os.path.lexists(path):
        if ignore_errors:
            shutil.rmtree(path, ignore_errors=True)
        else:
            shutil.rmtree(path, onerror=_chmod_retry)
    return []


def remove_worktree(
    wt: str | os.PathLike[str], run: Callable[[list[str]], _R], *, force: bool = False
) -> _R | None:
    """`git worktree remove [--force] <wt>` 的唯一呼叫點：先拆樹內連結；拆不掉回 None、不呼叫 git。

    `run` 收 git 子指令 argv（不含 `git`），回呼叫端自己的結果型別（CompletedProcess 等）。"""
    if Path(wt).exists() and detach_links(wt):
        return None
    argv = ["worktree", "remove", *(["--force"] if force else []), os.fspath(wt)]
    return run(argv)
