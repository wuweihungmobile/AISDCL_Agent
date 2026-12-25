"""量測當下這台機器有沒有被別的工作占住（OI-20261225-003；ADR-SD08-003 §2.9）。

立案：2026-12-24 夜間 `decide_correction` p95 2.1ms→4.6ms 判紅，當時合入全套與多位代理同時占著
CPU。固定毫秒基線在滿載機器上量到的數字不能拿來比；但「放寬門檻」會連真的變慢一起放掉，
故改量證據：每支 perf 測試跑前、跑後各取一段「本行程睡著」的視窗，視窗內的 CPU 占用就是別人的
負載。占用達上限且數字超標 ⇒ 無法比較（不是通過）；沒超標、或量不到占用 ⇒ 照原判準。
"""
from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

#: 全部邏輯 CPU 中被別人占用的比例。量尺是單執行緒，四分之一以上的邏輯 CPU 忙碌時，
#: 同一顆實體核的另一條 SMT 執行緒與降頻開始影響它。
HOST_BUSY_LIMIT = 0.25
#: 寫進 `perf_results.json` 各場景的鍵。
BUSY_KEY = "host_busy"
WINDOW_SECONDS = 0.5


def cpu_ticks() -> tuple[float, float] | None:
    """`(busy, total)` 累計值（單位任意、兩者同單位）；本平台量不到 ⇒ None。"""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        gone, sys_, usr = ((t.dwHighDateTime << 32) | t.dwLowDateTime
                           for t in (idle, kernel, user))
        return float(sys_ + usr - gone), float(sys_ + usr)  # kernel 時間含 idle
    try:
        head = Path("/proc/stat").read_text("ascii").splitlines()[0]
        fields = [float(x) for x in head.split()[1:9]]
    except (OSError, ValueError, IndexError):
        return None
    total = sum(fields)
    return total - fields[3] - fields[4], total  # idle、iowait


def busy_fraction(window: float = WINDOW_SECONDS, *,
                  ticks: Callable[[], tuple[float, float] | None] = cpu_ticks,
                  sleep: Callable[[float], object] = time.sleep) -> float | None:
    """睡一個視窗、回其間整機 CPU 占用（0～1）。沒有 tick 來源的平台退到 load average。"""
    first = ticks()
    if first is None:
        if not hasattr(os, "getloadavg"):
            return None
        return min(1.0, os.getloadavg()[0] / (os.cpu_count() or 1))
    sleep(window)
    second = ticks()
    if second is None or second[1] <= first[1]:
        return None
    return max(0.0, min(1.0, (second[0] - first[0]) / (second[1] - first[1])))


def loaded(busy: object) -> bool:
    """量到的占用是否高到讓固定基線的比較不成立；沒量到 ⇒ False（照原判準）。"""
    return isinstance(busy, (int, float)) and busy >= HOST_BUSY_LIMIT
