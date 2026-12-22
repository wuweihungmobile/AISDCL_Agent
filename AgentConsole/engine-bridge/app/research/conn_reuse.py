"""研究庫連線重用（OI-20261210-021）。

為什麼需要：`ResearchDb` 原本一個交易開一條新 TCP 連線、用完即關；客戶端先關的那一側在 Windows
留下 TIME_WAIT，高平行測試很快把動態埠（16384 個）耗盡 ⇒ `connect` 隨機失敗（WinError 10048）。
這裡只留幾條閒置連線給下一個交易用；不開背景執行緒（實例多、生命短的呼叫端不必收尾）。
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import psycopg

MAX_IDLE = 4


class ConnectionReuse:
    """`acquire()` 拿一條可用連線，`release()` 交易結束（提交或回滾）後收回。"""

    def __init__(self, connect: Callable[[], Any], *, max_idle: int = MAX_IDLE) -> None:
        self._connect = connect
        self._max_idle = max_idle
        self._idle: list[Any] = []
        self._lock = threading.Lock()

    def acquire(self) -> Any:
        while True:
            with self._lock:
                conn = self._idle.pop() if self._idle else None
            if conn is None:
                return self._connect()
            try:  # 閒置期間伺服器可能重啟或砍掉連線：探一下，壞的丟掉換下一條
                conn.execute("SELECT 1")
                conn.rollback()
                return conn
            except psycopg.Error:
                conn.close()

    def release(self, conn: Any, *, commit: bool) -> None:
        """成功者提交後收回；失敗者直接關閉（未提交的交易隨之作廢，不重用出過錯的連線）。"""
        if not commit:
            conn.close()
            return
        try:
            conn.commit()
            conn.read_only = None
        except psycopg.Error:
            conn.close()
            raise
        with self._lock:
            if len(self._idle) < self._max_idle:
                self._idle.append(conn)
                return
        conn.close()
