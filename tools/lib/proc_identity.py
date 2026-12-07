"""行程身分判準的單一家：pid 是否存活、行程建立時間記號、是否仍是「同一個」行程。

WHY：同一組判準（pid 存活＋建立時間防 pid 重用）原先住在 `sessionctl`（`handoff._alive`、
`procstop.created_filetime`、`holder.pid_alive／start_token`）；autopilot 鎖要用它時只能跨套件
import `lib.sessionctl`，違反落點 SSOT「跨模組只准 import `tools/lib/` 共用單檔」。
判準抽成本扁平單檔，
sessionctl 各處改委派，autopilot 直接 import 本檔——整個 repo 只留一份實作，
不會兩邊漂移。只依賴標準庫（不 import 任何套件），
Windows 走 ctypes、POSIX 走 `os.kill`／`ps`。
"""
from __future__ import annotations

import os
import subprocess
import sys

_QUERY_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_STILL_ACTIVE = 259


def pid_alive(pid) -> bool:
    """行程還活著嗎。Windows＝OpenProcess＋GetExitCodeProcess（STILL_ACTIVE）；
    其他＝`os.kill(pid, 0)`。"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 — Windows 專屬

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(_QUERY_LIMITED, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return bool(ok) and code.value == _STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # PermissionError 等：行程存在
    return True


def created_filetime(pid) -> int | None:
    """行程建立時刻的 FILETIME（GetProcessTimes；只在 Windows，其餘平台或取不到＝`None`）。"""
    if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
        return None
    import ctypes  # noqa: PLC0415
    import ctypes.wintypes as wt  # noqa: PLC0415

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wt.HANDLE
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
    handle = k32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return None
    try:
        cre, ext, kern, usr = (wt.FILETIME() for _ in range(4))
        ok = k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in (cre, ext, kern, usr)))
        return (cre.dwHighDateTime << 32) | cre.dwLowDateTime if ok else None
    finally:
        k32.CloseHandle(handle)


def start_token(pid, *, runner=None) -> str | None:
    """行程建立時間的字串記號：Windows＝FILETIME；POSIX＝`ps -o lstart=`。取不到 ⇒ `None`
    （呼叫端不比對，退回只看 pid 存在）。`runner` 供測試注入（吃 argv、回 stdout／returncode）。"""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform == "win32":
        stamp = created_filetime(pid)
        return None if stamp is None else str(stamp)
    try:
        proc = (runner or _ps_runner)(["ps", "-o", "lstart=", "-p", str(pid)])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    text = (proc.stdout or "").strip()
    return text if proc.returncode == 0 and text else None


def _ps_runner(argv):
    return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                          timeout=30, check=False)


def same_process(pid, stored_token, *, alive=pid_alive, token=start_token) -> bool:
    """`pid` 仍是當初記下 `stored_token` 的那個行程：pid 存活，且（有記號 ∧ 現在也取得到
    ⇒ 必須相等）。沒有記號或現在取不到記號 ⇒ 退回只看存活（寧可判活、不誤殺他人的鎖）。"""
    if not alive(pid):
        return False
    if not (isinstance(stored_token, str) and stored_token):
        return True
    now = token(pid)
    return now is None or now == stored_token
