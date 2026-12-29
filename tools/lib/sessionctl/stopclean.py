"""`sessionctl stop` 的「停就是停」收尾（NMA R6；OI-20261229-003）：標記、等父行程退場、卸排程回讀。

事故（2026-12-29）：`stop` 卸了哨兵，4 秒後父行程（`pythonw … --sentinel-tick`）收到子行程結束又把
哨兵登記回來。順序因此固定：砍之前先寫「被命令停的」
（掛排程處問 `lost_window.human_closed` 就不重掛）
→ 砍 → 等無頭視窗的父行程退場（有上限）→ 卸排程並回讀（仍在就再卸一次）→ 仍在 ⇒ rc≠0。
"""
from __future__ import annotations

import sys
import time

import proc_identity

SENTINEL_PREFIX = "AutoSDD_Sentinel_"
RESUME_PREFIX = "AutoSDD_SessionResume_"
PARENT_EXIT_WAIT_SECONDS = 30.0
STOP_REASON = "stopped_by_command"


def job_names(sid: str) -> set[str]:
    return {f"{SENTINEL_PREFIX}{sid}", f"{RESUME_PREFIX}{sid}"}


def default_disarm(sid: str) -> int:
    """撤銷 armed 的 park、拆本 sid 的哨兵／續航排程（只拆排程器列得出來的；量不到照名字拆）。"""
    import schedule_backend  # noqa: PLC0415 — lazy：只有真的停視窗時才需要

    from . import park, park_cli  # noqa: PLC0415

    marker = park.read_marker(sid)
    rcs = [park_cli.cancel_marker(sid, event=STOP_REASON)] \
        if marker is not None and marker.get("status") == "armed" else []
    listed = schedule_backend.select().list_jobs("AutoSDD_")
    names = job_names(sid) if listed is None else job_names(sid) & set(listed)
    rcs += [int(schedule_backend.select().disarm(name)) for name in sorted(names)]
    return max(rcs or [0])


def default_jobs(sid: str) -> list[str] | None:
    """排程器裡還掛著的本 sid 排程；量不到回 None。"""
    import schedule_backend  # noqa: PLC0415

    listed = schedule_backend.select().list_jobs("AutoSDD_")
    return None if listed is None else sorted(job_names(sid) & set(listed))


def mark_stopped(sid: str) -> None:
    """砍行程之前寫「這一代是被命令停的」（砍掉的行程不會跑 `SessionEnd`）。"""
    from . import lost_window_facts  # noqa: PLC0415

    lost_window_facts.record_end(sid, STOP_REASON)


def wait_exit(pid: int, pid_alive=None, sleep=None,
              limit: float = PARENT_EXIT_WAIT_SECONDS) -> None:
    """等父行程退場（有上限）：它收尾時可能把排程掛回去，退場後回讀才算數。"""
    alive = pid_alive or proc_identity.pid_alive
    deadline = time.monotonic() + limit
    while alive(pid) and time.monotonic() < deadline:
        (sleep or time.sleep)(0.2)


def disarm_and_verify(sid: str, disarm, jobs) -> tuple[int, list[str]]:
    """卸排程並回讀；還在就再卸一次。回 `(最後一次 disarm rc, 仍掛著的)`。
    只注入 `disarm`（測試縫）而沒注入 `jobs` ⇒ 不回讀真排程器。"""
    act = disarm or default_disarm
    rc = act(sid)
    reread = jobs if jobs is not None else (None if disarm is not None else default_jobs)
    if reread is None:
        return rc, []
    left = reread(sid)
    if left:
        rc = act(sid)
        left = reread(sid)
    return rc, ["量不到排程器"] if left is None else list(left)


def report_left(left: list[str], rc: int) -> int:
    if not left:
        return rc
    print(f"❌ 停不乾淨：仍掛著排程 {'、'.join(left)}（請手動移除）", file=sys.stderr)
    return 1
