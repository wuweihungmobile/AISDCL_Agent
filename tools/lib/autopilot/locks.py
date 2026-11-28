"""單一窗口 repo 鎖 `~/.autosdd/autopilot.lock`（鐵律七收尾單人窗口的機械化）。"""

from __future__ import annotations

import os
import time
from pathlib import Path

#: 單次全套（pre-push）子行程的牆鐘上限；`merge.run_prepush` 的 `timeout` 取同一個值。
SUITE_TIMEOUT_SECONDS = 3 * 3600
#: 鎖檔超過此秒數視為前一個窗口已死。WHY：一次合入最壞牆鐘＝基線全套＋候選全套（各至多
#: SUITE_TIMEOUT_SECONDS）＋clone／重釘／自證（< 1 小時）；過期門檻必須大於它，否則仍在跑的
#: 窗口會被他窗判為過期搶鎖＝兩窗並行動同一棵主樹。再加 1 小時餘裕；全套前另有 `touch()` 續期。
STALE_SECONDS = 2 * SUITE_TIMEOUT_SECONDS + 2 * 3600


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
                try:  # 刪前複驗：兩窗同時偵測過期時，後到者不得刪掉先到者剛建的新鎖
                    if time.time() - self.path.stat().st_mtime < self.stale:
                        return self
                except OSError:
                    continue
                self.path.unlink(missing_ok=True)  # 過期鎖：前一窗口已死
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"pid={os.getpid()}\n")
            self.held = True
            return self
        return self

    def touch(self) -> None:
        """續期：長步驟（全套）開始前呼叫，把鎖檔 mtime 推到現在。"""
        if self.held:
            os.utime(self.path)

    def __exit__(self, *exc: object) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)
            self.held = False
