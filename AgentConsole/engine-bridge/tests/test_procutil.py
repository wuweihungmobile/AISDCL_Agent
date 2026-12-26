"""procutil：行程樹的快照／終止／強殺與 pid 身分判定（真行程，不是 mock）。"""
from __future__ import annotations

import subprocess
import sys
import textwrap
import time

import psutil

from app import procutil

_PARENT = textwrap.dedent("""
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", {child_code!r}])
    print(child.pid, flush=True)
    time.sleep(60)
""")
_SLEEPER = "import time; time.sleep(60)"
_STUBBORN = ("import signal, sys, time\n"
             "if sys.platform != 'win32':\n"
             "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
             "print('ready', flush=True)\ntime.sleep(60)")


def _spawn_tree(child_code: str) -> tuple[subprocess.Popen, int]:
    parent = subprocess.Popen(
        [sys.executable, "-c", _PARENT.format(child_code=child_code)],
        stdout=subprocess.PIPE, text=True, **procutil.popen_platform_kwargs())
    assert parent.stdout is not None
    return parent, int(parent.stdout.readline())


def _wait_until(pred, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_terminate_takes_the_grandchild_too() -> None:
    parent, child_pid = _spawn_tree(_SLEEPER)
    try:
        procs = procutil.begin_terminate(parent.pid)
        snapshot = {p.pid for p in procs}
        if sys.platform == "win32":
            # Windows 行為＝venv 的 python.exe 是啟動器（venvlauncher），會再 spawn 真正的
            # 直譯器當子行程，所以樹裡除了 parent／child 還有啟動器子行程（Windows 實測
            # 4 個 python.exe）；快照必須「涵蓋」parent 與 child，而不是恰好等於它們。
            assert {parent.pid, child_pid} <= snapshot
        else:
            assert snapshot == {parent.pid, child_pid}
        parent.wait(timeout=10)
        assert _wait_until(lambda: not procutil.survivors(procs, exclude_pid=parent.pid))
        # POSIX 行為＝parent 一死，child 被 init／subreaper 收養；SIGTERM 後到被收養者 wait() 回收
        # 之前是殭屍：survivors() 已不算它（status 判殭屍），pid_exists() 仍回 True。這個回收
        # 時刻不在 procutil 手上（雲端 CI 實測在此處間歇性失敗），所以等它消失而不是立即斷言。
        assert _wait_until(lambda: not procutil.pid_alive(child_pid))
    finally:
        parent.kill()
        parent.wait()


def test_a_child_that_ignores_the_terminate_signal_is_force_killed() -> None:
    parent, child_pid = _spawn_tree(_STUBBORN)
    try:
        assert _wait_until(lambda: procutil.pid_alive(child_pid))
        time.sleep(0.5)                    # 讓子行程裝好 SIGTERM 忽略
        procs = procutil.begin_terminate(parent.pid)
        parent.wait(timeout=10)
        time.sleep(0.3)
        left = procutil.survivors(procs, exclude_pid=parent.pid)
        if sys.platform != "win32":
            # POSIX 行為＝SIGTERM 被忽略，行程仍在，必須升級強殺。
            # Windows 行為＝terminate 即 TerminateProcess，無法被忽略，所以這裡不會有倖存者。
            assert [p.pid for p in left] == [child_pid]
        killed = procutil.force_kill(left)
        assert killed == [p.pid for p in left]
        assert _wait_until(lambda: not procutil.pid_alive(child_pid))
    finally:
        parent.kill()
        parent.wait()


def test_begin_terminate_on_a_gone_pid_is_a_noop() -> None:
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    assert procutil.begin_terminate(done.pid) == []


def test_pid_alive_checks_identity_not_just_existence() -> None:
    proc = subprocess.Popen([sys.executable, "-c", _SLEEPER])
    try:
        created = procutil.process_create_time(proc.pid)
        assert created is not None
        assert procutil.pid_alive(proc.pid)
        assert procutil.pid_alive(proc.pid, created)
        assert not procutil.pid_alive(proc.pid, created - 3600), "create_time 對不上＝pid 被重用"
    finally:
        proc.kill()
        proc.wait()
    # Windows 行為＝wait() 回來後 pid 仍可能在行程表上短暫存在（見 tests/timing.py 檔頭），所以是
    # 有界輪詢，不是立即斷言（2026-10-31 `-n auto` 第三次全套在這一行紅過一次）。
    assert _wait_until(lambda: not procutil.pid_alive(proc.pid))
    assert not procutil.pid_alive(None)
    assert not procutil.pid_alive(0)
    assert not procutil.pid_alive(-5)


def test_platform_kwargs_match_the_platform() -> None:
    kwargs = procutil.popen_platform_kwargs()
    if sys.platform == "win32":
        assert set(kwargs) == {"creationflags"}
    else:
        assert kwargs == {"start_new_session": True}


def test_psutil_is_what_the_module_uses() -> None:
    assert procutil.psutil is psutil


def test_a_failing_descendant_listing_still_terminates_the_root(monkeypatch) -> None:
    proc = subprocess.Popen([sys.executable, "-c", _SLEEPER])
    try:
        def boom(self, recursive=False):
            raise psutil.AccessDenied(self.pid)

        monkeypatch.setattr(psutil.Process, "children", boom)
        procs = procutil.begin_terminate(proc.pid)
        assert [p.pid for p in procs] == [proc.pid]
        proc.wait(timeout=10)
    finally:
        monkeypatch.undo()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


class _Node:
    def __init__(self, pid: int, ppid: int, born: float) -> None:
        self.pid, self._ppid, self._born = pid, ppid, born

    def ppid(self) -> int:
        return self._ppid

    def create_time(self) -> float:
        return self._born


def test_descendants_born_before_their_direct_parent_are_pruned() -> None:
    """父行程編號相同但早於直接父出生（編號回收）的行程與其子孫不得進終止清單。"""
    root = _Node(100, 1, 50.0)
    listed = [_Node(300, 100, 55.0), _Node(301, 300, 57.0), _Node(302, 300, 52.0),
              _Node(200, 100, 20.0), _Node(201, 200, 60.0)]
    assert [p.pid for p in procutil._verified(root, listed)] == [300, 301]
