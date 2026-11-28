"""單一窗口 repo 鎖 `~/.autosdd/autopilot.lock`（鐵律七收尾單人窗口的機械化）。"""

from __future__ import annotations

import os
import time
from pathlib import Path

#: 鎖檔超過此秒數視為前一個窗口已死（全套最長一輪遠小於此）。
STALE_SECONDS = 6 * 3600


class RepoLock:
    """`with RepoLock(path) as lock:`；`lock.held` 為假＝已有別的窗口在跑（busy）。"""

    def __init__(self, path: Path, stale_seconds: float = STALE_SECONDS):
        self.path = path
        self.stale = stale_seconds
        self.held = False

    def __enter__(self) -> RepoLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    continue
                if age < self.stale:
                    return self
                self.path.unlink(missing_ok=True)  # 過期鎖：前一窗口已死
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"pid={os.getpid()}\n")
            self.held = True
            return self
        return self

    def __exit__(self, *exc: object) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)
            self.held = False
