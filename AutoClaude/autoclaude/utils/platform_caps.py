# 平台能力抽象層 —— autoclaude/ 內平台判斷與行程樹回收的唯一收斂點。
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

# 為何在 utils/ 而不是 core/ports/ + infra/adapters/（ADR-XPLAT-002 §7 決策記錄）：
#   Port 的存在理由是「同一介面、多種可在 wiring 期抽換的實作」。作業系統不是
#   可注入的相依，它在 process 啟動時就定死；把它做成 Port 會多出 interface +
#   adapter + wiring 註冊（實測 ≥ 80 LOC），而 notifier.notify() 這類模組級函式
#   根本不在 Kernel 的建構鏈上、拿不到注入。utils/ 是既有的 shared-kernel 層
#   （core / execution / perception / plugins 皆已 import，如 utils.trace_context），
#   放這裡零新增 importlinter ignore 條目、且本模組純函式無狀態無 I/O 策略。
#
# 本模組刻意「讀 sys.platform 於呼叫時」而非模組載入時快取：測試以
# `patch("autoclaude.utils.platform_caps.sys.platform", ...)` 模擬 Windows 分支
# （該輪有無 Windows 真機屬輪次屬性，見 ADR-XPLAT-002 §6），快取會讓那些模擬失效。
# 唯一的例外是呼叫端自行在 import 期算出的 `_NEW_SESSION_KWARGS` 常數（見 execution/evaluator.py）。

#: POSIX 收殺節奏：先 SIGTERM 給緩衝，輪詢到期仍活才升級 SIGKILL。
_SIGTERM_GRACE_SECONDS = 2.0
_KILL_POLL_INTERVAL_SECONDS = 0.05


def is_windows() -> bool:
    # 目前直譯器是否跑在 Windows。
    return sys.platform == "win32"


def is_macos() -> bool:
    # 目前直譯器是否跑在 macOS。
    return sys.platform == "darwin"


def is_linux() -> bool:
    # 目前直譯器是否跑在 Linux。唯一消費者是 execution/boot_self_check.detect_isolation_env：
    # 容器訊號（.dockerenv／cgroup／container=）都是 Linux 的慣例，其他平台上不具意義。
    return sys.platform.startswith("linux")


def platform_key() -> str:
    # 量測 provenance 用的平台識別字串（`sys.platform` 原值：win32／darwin／linux）。
    # 讀取點收在本模組：`tests/test_evaluator_kill_tree.py` 的架構鎖要求 autoclaude/
    # 內任何 `sys.platform` 存取只能住這裡，消費者（utils/perf_baseline）一律經本函式。
    return sys.platform


#: 無視窗旗標。POSIX 的 `subprocess` 上這個常數**不存在**，`getattr` 取 0 ＝不加任何旗標，
#: 正是 POSIX 上正確的值（根 CLAUDE.md 鐵律三「這在另一個平台是什麼值」）。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def new_session_kwargs() -> dict:
    # `subprocess.Popen` 的行程組隔離參數（＋Windows 的無視窗旗標）。
    # POSIX 要整棵殺，子行程須先成為新 session 的 process group leader（PID 即
    # pgid），`kill_process_tree()` 的 killpg 才打得到整棵樹而不是打到呼叫者自己
    # 所在的 group（自殺級退化，見 tests/test_evaluator_kill_tree.py 1b 節）。
    # start_new_session 為 POSIX only，Windows 上不支援。
    #
    # 🔴 Windows 那一格由 `{}` 改成帶 `creationflags`（掌舵者回報「cmd 不定時彈跳」的
    # **實測歸因**）：本函式的兩個消費者都是 `shell=True`（`execution/evaluator.py`／
    # `mutation_applier/_conditional.py`），而 `shell=True` 在 Windows 上就是
    # `cmd.exe /c <指令>`。父行程若沒有 console（schtasks 的 pythonw、GUI 啟動器），
    # Windows 必定替那個 cmd 新配置一個 console ＝跳到使用者臉上的黑框，**每一個
    # playbook 步驟一次**。實測憑證（`tools/probe/console_spawn_watch.py`，17 分鐘窗）：
    #   cmd.exe ← python.exe :: cmd.exe /c "pytest tests -k "AT_001_1_1" -q"
    #   cmd.exe ← python.exe :: cmd.exe /c "python -c "import time; time.sleep(5)""
    # 收在這一格而不是逐一改兩個呼叫端：兩者都已 splat `**_NEW_SESSION_KWARGS`，
    # 改這裡零新增站點，且 `test_evaluator_kill_tree.py` 那條 splat 的 AST 鎖原樣成立。
    # 對 `kill_process_tree()` 零影響：Windows 側走 handle 驗身分的行程樹終止，不靠 process group。
    return {"creationflags": _NO_WINDOW} if is_windows() else {"start_new_session": True}


class _WinProcessApi:
    # Toolhelp32／行程 handle 原語（只在 Windows 建得起來；測試以假行程表替換 `_win_api`）。
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Toolhelp32 只在 Windows")
        import ctypes
        import ctypes.wintypes as wt

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("pid", wt.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                        ("ppid", wt.DWORD), ("priority", ctypes.c_long), ("flags", wt.DWORD),
                        ("exe", ctypes.c_wchar * 260)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
        k32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
        for name in ("Process32FirstW", "Process32NextW"):
            getattr(k32, name).argtypes = [wt.HANDLE, ctypes.c_void_p]
        self._ct, self._wt, self._k32, self._entry = ctypes, wt, k32, Entry

    def open(self, pid: int):
        return self._k32.OpenProcess(0x0001 | 0x1000, False, pid) or None  # TERMINATE｜QUERY

    def created(self, handle):
        times = [self._wt.FILETIME() for _ in range(4)]
        if not self._k32.GetProcessTimes(handle, *(self._ct.byref(t) for t in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime

    def terminate(self, handle) -> bool:
        return bool(self._k32.TerminateProcess(handle, 1))

    def close(self, handle) -> None:
        self._k32.CloseHandle(handle)

    def snapshot(self) -> list[tuple[int, int]]:
        snap = self._k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if snap in (None, self._ct.c_void_p(-1).value):
            return []
        rows, entry = [], self._entry()
        entry.dwSize = self._ct.sizeof(entry)
        try:
            more = self._k32.Process32FirstW(snap, self._ct.byref(entry))
            while more:
                rows.append((entry.pid, entry.ppid))
                more = self._k32.Process32NextW(snap, self._ct.byref(entry))
        finally:
            self._k32.CloseHandle(snap)
        return rows


def _win_api() -> _WinProcessApi:
    return _WinProcessApi()


def _kill_windows_tree(api, pid: int, born: int | None = None) -> list[int]:
    # 不用系統指令的連樹旗標：它只看父行程編號、不驗建立時刻，編號回收時會砍到使用者無關的視窗
    # （根層 tools/lib/proc_tree.kill_pid_tree 是同一套判準；本套件不得 import 根層 tools）。
    # 判準：根的建立時刻要全等（`born` 有給時）、子行程不早於直接父、讀不到＝不砍、不砍自己與祖先。
    def born_of(target):
        handle = api.open(target) if target else None
        created = api.created(handle) if handle is not None else None
        if handle is not None:
            api.close(handle)
        return created

    parent_of = dict(api.snapshot())
    shield, cur = set(), os.getpid()
    cur_born = born_of(cur)
    while cur and cur not in shield:
        shield.add(cur)
        cur = parent_of.get(cur)
        up_born = born_of(cur)
        if up_born is not None and cur_born is not None and up_born > cur_born:
            break  # 「父」比子晚生＝編號被回收，不是真祖先
        cur_born = up_born or cur_born
    held: dict[int, tuple[object, int]] = {}
    killed: list[int] = []

    def hold(target: int, not_before: int) -> bool:
        handle = api.open(target)
        if handle is None:
            return False
        created = api.created(handle)
        if created is None or created < not_before:
            api.close(handle)
            return False
        held[target] = (handle, created)
        return True

    try:
        if pid in shield or not hold(pid, 0) or (born is not None and held[pid][1] != born):
            return killed
        batch = [pid]
        for _sweep in range(2):  # 第二輪收掉第一輪終止期間新生的子行程
            queue, rows = list(held), api.snapshot()
            while queue:
                parent = queue.pop(0)
                for child, ppid in rows:
                    if (ppid == parent and child not in held and child not in shield
                            and hold(child, held[parent][1])):
                        queue.append(child)
                        batch.append(child)
            killed += [victim for victim in reversed(batch) if api.terminate(held[victim][0])]
            batch = []
        return killed
    finally:
        for handle, _created in held.values():
            api.close(handle)


def kill_process_tree(proc: subprocess.Popen) -> None:
    # 終結 proc 及其任意深度的孫行程（全樹唯一實作）。
    # 為何需要：`subprocess.run(..., timeout=)` 或 `Popen.terminate()` 只處理直接
    # 子行程（POSIX 的 /bin/sh、Windows 的 cmd.exe）；該殼再 fork 出的孫行程會變
    # 孤兒（PPID→1）續跑並寫檔，使「已判失敗」的工作仍在背景產生副作用。
    # pid 非真實整數即跳過（測試常以 MagicMock 充當 proc，其 .pid 非 int，
    # 不得因此真的去殺東西）。
    pid = getattr(proc, "pid", None)
    if not isinstance(pid, int):
        return
    # Windows：驗身分後逐支終止。失敗一律吞掉——收殺是 best-effort 的清理路徑，不該讓呼叫端的
    # 錯誤處理再被二次例外蓋掉。
    if is_windows():
        try:
            api = _win_api()
            handle = getattr(proc, "_handle", None)  # Popen 仍握著 handle ⇒ 建立時刻可全等比對
            born = api.created(int(handle)) if isinstance(handle, int) else None
            _kill_windows_tree(api, pid, born)
        except Exception:
            pass
        return
    # POSIX：對整個 process group 送訊號（前提是 new_session_kwargs() 已讓子行程
    # 自成 group）。signal 0 為存活探測，不送實際訊號。
    try:
        pgid = os.getpgid(pid)
        os.killpg(pgid, signal.SIGTERM)
        deadline = time.monotonic() + _SIGTERM_GRACE_SECONDS
        while time.monotonic() < deadline:
            try:
                os.killpg(pgid, 0)
            except OSError:
                return
            time.sleep(_KILL_POLL_INTERVAL_SECONDS)
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass
