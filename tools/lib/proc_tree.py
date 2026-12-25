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
    k32.SetInformationJobObject.argtypes = [vp, ctypes.c_int, vp, u32]
    return k32


def popen_into(procs, args, **kw) -> subprocess.Popen:
    """起子行程並交給 `procs.append`。Windows 上先暫停著起、指派完才放行——否則子行程搶在指派前起的
    子孫不是工作物件成員，收尾收不到（獨立 QA s23 P3-1）。"""
    if os.name == "nt":
        kw["creationflags"] = kw.get("creationflags", 0) | 0x4  # CREATE_SUSPENDED
    proc = subprocess.Popen(args, **kw)  # noqa: S603
    try:
        procs.append(proc)
    finally:  # 指派失敗也要放行：留著暫停的行程只會讓案例空等到逾時
        _resume(proc)
    return proc


def _resume(proc) -> None:
    handle = _open_handle(proc)
    if sys.platform != "win32" or handle is None:
        return
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    if ntdll.NtResumeProcess(handle):
        proc.kill()
        raise OSError(f"暫停中的子行程放行失敗 pid={proc.pid}")


class SandboxProcs(list):
    """沙盒自己起的 Popen 清單；`append` 時指派進本清單的 Job Object。收尾只結束該工作的成員：
    「是不是我們的」由核心的成員資格決定，不靠 pid／ppid 猜（pid 回收後，舊父殘留行程的子孫會冒充
    我們的子孫）。脫離工作（breakaway）、指派前就起好的子行程不是成員 ⇒ `strays` 只列、不殺。"""

    def __init__(self):
        super().__init__()
        self._job = None

    def append(self, proc) -> None:
        super().append(proc)
        handle = _open_handle(proc)
        if handle is None:
            return
        k32 = _kernel32()
        if self._job is None:
            self._job = _new_owned_job(k32)
        if self._job:  # 已結束的行程指派不進去：它起過的子行程由 `strays` 列出
            k32.AssignProcessToJobObject(self._job, handle)

    def extend(self, procs) -> None:
        for proc in procs:
            self.append(proc)

    def end_members(self, timeout: float = 5.0) -> tuple[list[int], int]:
        """結束工作物件裡還活著的成員；回 (被結束的 pid, 逾時仍活著的成員數)。"""
        if not self._job:
            return [], 0
        k32 = _kernel32()
        killed = sorted(self._member_ids())
        k32.TerminateJobObject(self._job, 1)
        deadline = time.monotonic() + timeout
        while (left := _members(0, self._job)) > 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        return killed, max(left, 0)

    def _member_ids(self) -> set[int]:
        if not self._job:
            return set()
        ids = (ctypes.c_size_t * 1025)()  # JOBOBJECT_BASIC_PROCESS_ID_LIST：兩個 DWORD＋pid 陣列
        _kernel32().QueryInformationJobObject(self._job, 3, ids, ctypes.sizeof(ids), None)
        count = ctypes.cast(ids, ctypes.POINTER(ctypes.c_uint32))[1]
        first = 8 // ctypes.sizeof(ctypes.c_size_t)
        return {int(ids[first + i]) for i in range(count)}

    def strays(self, settle_s: float = 2.0) -> list[int]:
        """不是成員、但可逐層證明是清單內行程子孫且還活著的 pid（剛被砍的給 `settle_s` 秒消失）。"""
        deadline = time.monotonic() + settle_s
        while True:
            seen = {pid for proc in self for pid in _verified_descendants(proc)}
            found = sorted(seen - self._member_ids())
            if not found or time.monotonic() >= deadline:
                return found
            time.sleep(0.1)

    def close(self) -> None:
        release(self._job)
        self._job = None


def _open_handle(proc) -> int | None:
    """Windows 上仍握著 handle 的 Popen 回其 handle（握著期間 pid 不會被重用）；否則 None。"""
    handle = getattr(proc, "_handle", None)
    if os.name != "nt" or not isinstance(handle, int):  # Popen 的 Handle 是 int 子類
        return None
    return None if getattr(handle, "closed", False) else int(handle)


def _new_owned_job(k32):
    """允許 breakaway 的工作物件：產品的脫離式 spawn 在沙盒裡照常成功（脫離者不歸我們結束）。"""
    job = k32.CreateJobObjectW(None, None)
    size = 144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112  # EXTENDED_LIMIT_INFORMATION
    info = (ctypes.c_uint32 * (size // 4))()
    info[4] = 0x800  # LimitFlags＝JOB_OBJECT_LIMIT_BREAKAWAY_OK
    if job and k32.SetInformationJobObject(job, 9, info, size):
        return job
    release(job)
    return None


def _verified_descendants(proc) -> list[int]:
    """逐層驗證：子行程建立時刻不早於**直接父**才算，不合格整枝剪掉。只供列舉，不據以結束行程。"""
    if _open_handle(proc) is None:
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
    frontier, seen, found = [(proc.pid, born)], {proc.pid}, []
    while frontier:
        parent, parent_born = frontier.pop()
        for pid, ppid in pairs:
            if ppid != parent or pid in seen:
                continue
            started = proc_identity.created_filetime(pid)
            if started is None or started < parent_born or not proc_identity.pid_alive(pid):
                continue
            seen.add(pid)
            found.append(pid)
            frontier.append((pid, started))
    return found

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
