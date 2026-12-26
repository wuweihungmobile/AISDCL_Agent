"""有界事件等待（OI-20261217-027／OI-20261218-002）：測試等真行程／真執行緒的唯一入口。

固定時限（`p.wait(120)`、`deadline = monotonic() + 5`）把「機器忙」判成「程式壞」。本模組改以事件
判定：等到事件就放行；只有觀察得到的卡死才判紅——產出事件的行程已死、行程樹連續
`STALL_SECONDS` 毫無 CPU／IO 進展、或超過絕對上限 `HANG_GUARD_SECONDS`（只防無窮迴圈，
不是效能斷言）。守門：`test_bounded_wait_lock.py`。
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

HANG_GUARD_SECONDS = 900.0
STALL_SECONDS = 120.0
_SLICE_SECONDS = 0.2


def _tree_progress(pid: int) -> tuple | None:
    """行程樹的進展指紋（成員、CPU 時間、IO 次數）；沒有 psutil／行程已消失 ⇒ None（不判停滯）。"""
    try:
        import psutil  # noqa: PLC0415  # 選配：缺了只剩絕對上限

        root = psutil.Process(pid)
        rows = []
        for proc in [root, *root.children(recursive=True)]:
            cpu = proc.cpu_times()
            io = proc.io_counters() if hasattr(proc, "io_counters") else ()
            rows.append((proc.pid, cpu.user + cpu.system, tuple(io)))
        return tuple(sorted(rows))
    except Exception:  # noqa: BLE001  # 量不到進展不得讓測試紅
        return None


def _watch(pid: int, finished: Callable[[float], bool], stall: float, ceiling: float) -> str:
    """輪流呼叫 `finished(slice)`；完成回 ""，卡死回原因。"""
    start = moved = time.monotonic()
    last = None
    while not finished(_SLICE_SECONDS):
        now = time.monotonic()
        sample = _tree_progress(pid)
        if sample is None or sample != last:
            last, moved = sample, now
        if now - moved > stall:
            return f"行程樹 {stall:.0f} 秒毫無 CPU／IO 進展"
        if now - start > ceiling:
            return f"超過絕對上限 {ceiling:.0f} 秒"
    return ""


def communicate_bounded(proc: subprocess.Popen, input=None, *, stall: float = STALL_SECONDS,
                        ceiling: float = HANG_GUARD_SECONDS) -> tuple:
    """`Popen.communicate` 的有界版（邊等邊排空管線）。卡死 ⇒ 砍整棵樹並拋 `TimeoutExpired`。"""
    from _platform_helpers import kill_process_tree  # noqa: PLC0415  # 避免匯入環

    # 用 communicate(timeout=) 分段收（而非另開執行緒呼叫無時限版）：收完後呼叫端（含清理）
    # 再呼叫一次 communicate 仍合法——單管線的無時限版不記狀態，第二次會讀已關閉的檔。
    out: list = []
    pending = [input]

    def finished(slice_s: float) -> bool:
        try:
            out.append(proc.communicate(pending.pop() if pending else None, timeout=slice_s))
        except subprocess.TimeoutExpired:
            return False
        return True

    why = _watch(proc.pid, finished, stall, ceiling)
    if why:
        kill_process_tree(proc)
        finished(HANG_GUARD_SECONDS)
        error = subprocess.TimeoutExpired(proc.args, ceiling, *(out[0] if out else (None, None)))
        error.add_note(why)
        raise error
    return out[0]


def wait_for_exit(proc: subprocess.Popen, *, stall: float = STALL_SECONDS,
                  ceiling: float = HANG_GUARD_SECONDS) -> int:
    """`Popen.wait` 的有界版。呼叫端若開了 PIPE 且子行程輸出量大，改用 `communicate_bounded`。"""
    from _platform_helpers import kill_process_tree  # noqa: PLC0415  # 避免匯入環

    def finished(slice_s: float) -> bool:
        try:
            proc.wait(slice_s)
        except subprocess.TimeoutExpired:
            return False
        return True

    why = _watch(proc.pid, finished, stall, ceiling)
    if why:
        kill_process_tree(proc)
        error = subprocess.TimeoutExpired(proc.args, ceiling)
        error.add_note(why)
        raise error
    return proc.returncode


def run_bounded(args, *, input=None, check: bool = False, capture_output: bool = False,
                stall: float = STALL_SECONDS, ceiling: float = HANG_GUARD_SECONDS,
                **popen_kwargs) -> subprocess.CompletedProcess:
    """`subprocess.run` 的有界版：簽章相同，只是沒有固定 `timeout`。"""
    if capture_output:
        popen_kwargs["stdout"] = popen_kwargs["stderr"] = subprocess.PIPE
    if input is not None:
        popen_kwargs["stdin"] = subprocess.PIPE
    with subprocess.Popen(args, **popen_kwargs) as proc:
        stdout, stderr = communicate_bounded(proc, input, stall=stall, ceiling=ceiling)
    if check and proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, args, stdout, stderr)
    return subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)


def wait_until(predicate: Callable[[], object], what: str, *,
               producer: subprocess.Popen | threading.Thread | None = None,
               interval: float = 0.05, ceiling: float = HANG_GUARD_SECONDS) -> object:
    """等到 `predicate()` 為真並回傳其值。`producer`＝負責產出該事件的行程／執行緒：它結束了而
    事件仍未出現 ⇒ 立刻判紅（不必耗到上限）。"""
    deadline = time.monotonic() + ceiling
    while True:
        dead = producer is not None and (
            producer.poll() is not None if isinstance(producer, subprocess.Popen)
            else not producer.is_alive())
        value = predicate()  # 先取存活、後取事件：產出者「寫完即退」不會被誤判
        if value:
            return value
        if dead:
            raise AssertionError(f"產出者已結束，事件仍未出現：{what}")
        if time.monotonic() > deadline:
            raise AssertionError(f"超過絕對上限 {ceiling:.0f} 秒仍未出現：{what}")
        time.sleep(interval)


def survivors(pids, is_alive: Callable[[int], bool], *,
              ceiling: float = HANG_GUARD_SECONDS) -> list[int]:
    """等 `pids` 全數死亡；回到上限仍活著者（空表＝乾淨）。砍行程是非同步的，忙碌時要好幾秒。"""
    alive = list(pids)

    def all_dead() -> bool:
        alive[:] = [pid for pid in alive if is_alive(pid)]
        return not alive

    try:
        wait_until(all_dead, f"pid 全數結束 {alive}", ceiling=ceiling)
    except AssertionError:
        pass
    return alive



#: 墊片：跑指定腳本，把它每次起行程的指令列與每次連線記成一行 JSON。
_AUDIT_SHIM = """import atexit, json, os, runpy, sys, time
log = open(sys.argv[1], "w", encoding="utf-8")
def note(event, args):
    if event in ("subprocess.Popen", "socket.connect"):
        print(json.dumps([event, str(args[1])]), file=log, flush=True)
sys.addaudithook(note)
atexit.register(lambda: print(json.dumps(["cpu", time.process_time()]), file=log, flush=True))
sys.argv = sys.argv[2:]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def run_audited(script: Path, *, log: Path, **kwargs) -> tuple:
    """跑一支 hook，回 `(CompletedProcess, 起過的指令列, 連過的位址, 用掉的 CPU 秒數)`。

    WHY：hook 慢就慢在外呼、連網與運算。這三樣機器多忙結果都一樣；量牆鐘在忙的雲端機器上會假紅
    （2026-12-26 main 的 Windows CI：上限 9.36 秒、實測 9.45 秒）。"""
    done = run_bounded([sys.executable, "-c", _AUDIT_SHIM, str(log), str(script)], **kwargs)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return (done, [text for event, text in rows if event == "subprocess.Popen"],
            [text for event, text in rows if event == "socket.connect"],
            next(value for event, value in rows if event == "cpu"))


def join_bounded(*threads: threading.Thread, ceiling: float = HANG_GUARD_SECONDS) -> None:
    """join 全部執行緒；任一個到絕對上限仍活著 ⇒ 判紅（不靜默放行去做後續斷言）。"""
    deadline = time.monotonic() + ceiling
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    stuck = [thread.name for thread in threads if thread.is_alive()]
    if stuck:
        raise AssertionError(f"執行緒超過絕對上限 {ceiling:.0f} 秒未結束：{stuck}")
