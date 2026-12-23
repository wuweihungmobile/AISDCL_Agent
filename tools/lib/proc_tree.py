"""砍掉自己起的整棵子行程樹（跨套件共用：realverify 沙盒／驅動器與 openitems 的 console_run 都要；
扁平單檔、只依賴標準庫。
自 `realverify/sandbox.py` 搬出：openitems 不得 import realverify（成環）。"""
from __future__ import annotations

import contextlib
import ctypes
import os
import signal
import subprocess
import sys
import time


def contain(proc: subprocess.Popen):
    """Windows：把剛起的子行程放進一個 Job Object——之後它起的子孫即使父行程先結束（脫離行程樹、
    `taskkill /T` 走不到）仍在 job 裡。回句柄；建不起來或非 Windows 回 None。不設
    KILL_ON_JOB_CLOSE（正常結束不殺任何東西）。`Popen` 回來到指派完成之間的子行程不在 job 裡。"""
    if os.name != "nt":
        return None
    k32 = _kernel32()
    job = k32.CreateJobObjectW(None, None)
    if job and k32.AssignProcessToJobObject(job, int(proc._handle)):  # noqa: SLF001
        return job
    release(job)
    return None


def stop_contained(proc: subprocess.Popen, job, timeout: float = 30.0) -> str:
    """停整棵樹並**確認**沒有殘留；回空字串＝確認停了，否則回原因（量不到也算沒停）。"""
    if os.name == "nt":
        if job is None:
            kill_tree(proc)
            return "job-unavailable：脫離行程樹的子行程無法確認"
        _kernel32().TerminateJobObject(job, 1)
    else:
        kill_tree(proc)
        with contextlib.suppress(OSError):  # 領頭已收屍時 `kill_tree` 找不到群組
            os.killpg(proc.pid, signal.SIGKILL)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return "still_running"
    deadline = time.monotonic() + timeout
    while (left := _members(proc.pid, job)) != 0:
        if time.monotonic() >= deadline:
            return f"descendants_running={left}"
        time.sleep(0.1)
    return ""


def leftovers(proc: subprocess.Popen, job) -> int:
    """子行程正常結束後，它起的子孫還活著幾個；-1＝量不到（Windows 沒有 job）。"""
    if os.name == "nt" and job is None:
        return -1
    return _members(proc.pid, job)


def release(job) -> None:
    if job and os.name == "nt":
        _kernel32().CloseHandle(job)


def _members(pgid: int, job) -> int:
    """還活著的成員數；-1＝量不到。POSIX 只看行程群組（自行 `setsid` 的子孫看不到）。"""
    if os.name != "nt":
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return 0
        except OSError:
            return -1
        return 1
    info = (ctypes.c_uint32 * 12)()  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION（48 位元組）
    if not _kernel32().QueryInformationJobObject(job, 1, info, ctypes.sizeof(info), None):
        return -1
    return int(info[10])  # ActiveProcesses


def _kernel32():
    if sys.platform != "win32":
        raise OSError("Job Object 只在 Windows")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    vp, u32 = ctypes.c_void_p, ctypes.c_uint32
    k32.CreateJobObjectW.restype = vp  # HANDLE 在 x64 是 64 位：不宣告會被截斷
    k32.CreateJobObjectW.argtypes = [vp, ctypes.c_wchar_p]
    k32.AssignProcessToJobObject.argtypes = [vp, vp]
    k32.TerminateJobObject.argtypes = [vp, u32]
    k32.QueryInformationJobObject.argtypes = [vp, ctypes.c_int, vp, u32, vp]
    k32.CloseHandle.argtypes = [vp]
    return k32


def reap_orphaned_children(proc: subprocess.Popen) -> list[int]:
    """`proc` 已結束而子孫還活著（`taskkill /T` 追不到已死的父）時沿 ppid 收掉；回收掉的 pid。

    只在 Windows、且 Popen 仍握著 handle 時動手：握著期間 pid 不會被重用，ppid 指向它的行程
    （建立時刻不早於它）就是它的子孫。POSIX 由行程群組處理。"""
    handle = getattr(proc, "_handle", None)
    if os.name != "nt" or proc.poll() is None or handle is None or getattr(handle, "closed", False):
        return []
    from lib import proc_identity  # noqa: PLC0415 — 只有 Windows 收尾用得到
    lib_dir = os.path.dirname(os.path.abspath(__file__))
    if lib_dir not in sys.path:
        sys.path.append(lib_dir)  # bootstrap_lock 以平鋪方式 import platform_utils
    import bootstrap_lock  # noqa: PLC0415
    born = proc_identity.created_filetime(proc.pid)
    if born is None:
        return []
    pairs = bootstrap_lock.list_pid_ppid_pairs_windows() or []
    reaped = []
    for pid in sorted(bootstrap_lock.collect_descendant_pids(proc.pid, pairs)):
        started = proc_identity.created_filetime(pid)
        if started is not None and started >= born and proc_identity.pid_alive(pid):
            subprocess.run(  # noqa: S603
                ["taskkill", "/F", "/PID", str(pid)], capture_output=True,  # noqa: S607
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
            reaped.append(pid)
    return reaped


def kill_tree(proc: subprocess.Popen) -> None:
    """連同子行程樹一起砍（只砍我們自己 spawn 的這個 pid 的樹）。Windows 用 `taskkill /T /F`；
    POSIX 砍行程群組（`driver.run_claude` 以 `start_new_session` 開，群組＝它的樹）。"""
    if os.name == "nt":
        subprocess.run(  # noqa: S603
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,  # noqa: S607
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    else:
        try:
            if os.getpgid(proc.pid) == proc.pid:  # 只在它是群組領頭時砍群組（否則會砍到呼叫者）
                os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass
