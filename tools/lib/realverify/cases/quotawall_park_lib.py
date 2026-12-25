# ruff: noqa: E501
"""quotawall 保溫與停工面（RV-QW06～08、12～15、17）共用載具 helper；本檔不登記案例。

沿用既有載具（`quotawall_keepwarm._Kw`／`_Clock`、`sideeffect_lib`、T5 端點替身），這裡只補三樣：
keepwarm 首行解析、沙盒行程的「先驗身分再凍結」（NtSuspendProcess／NtResumeProcess）、背景行程樹查詢。
🔴 凍結／終止只對本案例自己起的行程（命令列含沙盒 sid 或 pid 是自己的 Popen），絕不碰其他行程。
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from datetime import datetime

from ..sandbox import Sandbox
from .autoswitch_hand import quotawall_schema  # 套件邊界：經存量檔間接取用
from .quotawall_keepwarm import _Kw
from .sideeffect_lib import _procs_json

PLAN_LINE = re.compile(r"KEEPWARM_PLAN mode=(\S+) wake_at=(\S+) k=(\d+) target_source=(\S+) early=(\S+)")
_SUSPEND_RESUME = 0x0800


def wait_plan(kw: _Kw, timeout_s: float = 60.0) -> dict | None:
    """等 keepwarm 印出首行計畫；回 `{mode, wake_at(epoch|None), k, source, early}`（逾時／行程先結束 ⇒ None）。"""
    end = time.time() + timeout_s
    while time.time() < end:
        for _t, line in list(kw.lines):
            m = PLAN_LINE.search(line)
            if m:
                wake = None if m[2] == "none" else datetime.fromisoformat(m[2]).timestamp()
                return {"mode": m[1], quotawall_schema.HOLDER_WAKE_AT: wake, "k": int(m[3]), "source": m[4], "early": m[5]}
        if kw.proc.poll() is not None:
            kw._t.join(timeout=5)  # noqa: SLF001 — 收完最後輸出再看一次
            if not any(PLAN_LINE.search(ln) for _t, ln in kw.lines):
                return None
        time.sleep(0.5)
    return None


def sandbox_tree(sb: Sandbox, root_pid: int) -> list[int]:
    """`root_pid`（本案例自己的 Popen）與其子孫中，命令列含完整沙盒 sid 者（venv 啟動器＋真直譯器皆是）。"""
    rows = _procs_json("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress")
    kids: dict[int, list[int]] = {}
    cmd = {}
    for r in rows:
        cmd[int(r["ProcessId"])] = r.get("CommandLine") or ""
        kids.setdefault(int(r["ParentProcessId"]), []).append(int(r["ProcessId"]))
    out, todo = [], [root_pid]
    while todo:
        pid = todo.pop()
        if sb.sid in cmd.get(pid, ""):
            out.append(pid)
            todo += kids.get(pid, [])
    return out


def _nt(pids: list[int], fn_name: str) -> None:
    import ctypes  # noqa: PLC0415
    import ctypes.wintypes as wt  # noqa: PLC0415

    if sys.platform != "win32":
        raise RuntimeError("行程凍結只在 Windows 實作")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    fn = getattr(ctypes.WinDLL("ntdll"), fn_name)
    fn.argtypes = [wt.HANDLE]
    for pid in pids:
        handle = kernel.OpenProcess(_SUSPEND_RESUME, False, pid)
        if not handle:
            raise RuntimeError(f"開不了 pid={pid}（{fn_name}）：{ctypes.get_last_error()}")
        try:
            status = fn(handle)
            if status != 0:
                raise RuntimeError(f"{fn_name}(pid={pid}) NTSTATUS={status:#x}")
        finally:
            kernel.CloseHandle(handle)


def suspend(sb: Sandbox, proc: subprocess.Popen) -> list[int]:
    """凍結本案例自己的行程樹（先驗身分）；回被凍結的 pid。呼叫端一定要在 `finally` 呼叫 `resume`。"""
    pids = sandbox_tree(sb, proc.pid)
    if proc.pid not in pids:
        raise RuntimeError(f"pid={proc.pid} 命令列不含沙盒 sid，拒絕凍結")
    _nt(pids, "NtSuspendProcess")
    return pids


def resume(pids: list[int]) -> None:
    _nt(pids, "NtResumeProcess")
