"""砍掉自己起的整棵子行程樹（跨套件共用：realverify 沙盒／驅動器與 openitems 的 console_run 都要；
扁平單檔、只依賴標準庫。
自 `realverify/sandbox.py` 搬出：openitems 不得 import realverify（成環）。"""
from __future__ import annotations

import os
import signal
import subprocess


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
