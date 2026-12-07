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
        self.took_over = ""  # 非空＝本次接管了死者的鎖（內容為前持有者記錄，供 merge 留痕）

    def _dead_holder(self) -> str:
        """鎖檔記錄的持有者已死（pid 不在，或 pid 被他人重用＝建立時間不符）⇒ 回該記錄；
        活著、讀不到、舊格式無法判斷 ⇒ 空字串（照舊 busy／等 mtime 過期）。OI-20261208-005：
        只靠 mtime 過期，持有者崩潰後最久要卡 `STALE_SECONDS`（8 小時）而全程 `busy`。"""
        try:
            raw = self.path.read_text(encoding="utf-8")
            fields = dict(ln.split("=", 1) for ln in raw.splitlines() if "=" in ln)
            pid = int(fields["pid"])
            from lib.sessionctl import holder  # noqa: PLC0415 — tools/lib 在 sys.path（入口載入）

            row = {"pid": pid, "proc_start": fields.get("start", "")}
            return "" if holder.is_live(row) else raw.strip().replace("\n", " ")
        except (OSError, ValueError, KeyError, ImportError):
            return ""

    def __enter__(self) -> RepoLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                dead = self._dead_holder()
                if dead:  # 刪前複驗內容未變：兩窗同時接管時，後到者不得刪掉先到者剛建的新鎖
                    if self._dead_holder() == dead:
                        self.took_over = dead
                        self.path.unlink(missing_ok=True)
                    continue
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
                try:  # 建立時間記號：pid 被重用時才認得出持有者已換人
                    from lib.sessionctl import holder  # noqa: PLC0415

                    fh.write(f"start={holder.start_token(os.getpid()) or ''}\n")
                except ImportError:
                    pass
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
