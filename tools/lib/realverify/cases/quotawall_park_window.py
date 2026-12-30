# ruff: noqa: E501
"""park 到點類案例共用（OI-20261229-003）：「原主視窗活著」的替身與「沒有主視窗 ⇒ 不開窗」的判定。本檔不登記案例。

產品判活＝`~/.claude/sessions/<pid>.json` 的 `sessionId`＝本 sid、`entrypoint` 非 `sdk-cli`、`procStart` 與行程建立
時刻全等。排程器起的 job 看不到沙盒家目錄 ⇒ 登記列落在真家目錄那一份，收尾只刪自己那支 `<pid>.json`。
替身是一支只會睡的 python 行程：映像不在 claude 家族，產品即使想關舊窗也關不掉它。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from lib.proc_identity import created_filetime
from lib.proc_tree import popen_into

from ..driver import EnvMissing
from ..sandbox import Sandbox, claude_home
from .autoswitch_hand import quotawall_schema
from .sideeffect_lib import calls, events, marker_of

#: 替身最長存活秒數（收尾沒跑到時的自滅上限；長於本家族最長租約）。
_STAND_IN_SECONDS = 7200
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MainWindows:
    """`with MainWindows() as wins: wins.open(sb)`——離開區塊即殺替身、刪登記列。"""

    def __init__(self) -> None:
        self._open: list[tuple[subprocess.Popen, Path]] = []

    def __enter__(self) -> MainWindows:
        return self

    def open(self, sb: Sandbox, sid: str | None = None, seconds: int = _STAND_IN_SECONDS) -> int:
        """起一支替身並登記成本沙盒 sid 的互動主視窗；回 pid。`seconds`＝替身自滅上限（soak 長跑放寬）。"""
        exe = getattr(sys, "_base_executable", None) or sys.executable  # 不走 venv 啟動器（pid 要是本體）
        proc = popen_into(sb.procs, [exe, "-c", f"import time; time.sleep({seconds})"],  # noqa: S603
                          cwd=str(sb.home), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=_NOWIN)
        born = created_filetime(proc.pid)
        path = claude_home() / "sessions" / f"{proc.pid}.json"
        self._open.append((proc, path))
        if born is None:
            raise EnvMissing(f"量不到替身主視窗 pid={proc.pid} 的建立時刻（判活只在 Windows）")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pid": proc.pid, "sessionId": sid or sb.sid, "procStart": born, "entrypoint": "cli",
                                    "status": "idle", "cwd": str(sb.root)}), encoding="utf-8")
        return proc.pid

    def __exit__(self, *_exc) -> None:
        for proc, path in self._open:
            path.unlink(missing_ok=True)
            proc.kill()
            proc.wait(timeout=30)
        self._open.clear()


def refused_problems(sb: Sandbox, tag: str, status: str, why: str) -> list[str]:
    """到點時沒有主視窗的判定：不開窗、標記終態與原因、交接留下、通知一次（人關的不通知）、spawn 0 次。
    回不符清單（空＝全過）。"""
    mk = marker_of(sb) or {}
    rows = events(sb)
    names = [e.get("event") for e in rows]
    reasons = [str(e.get("reason")) for e in rows if e.get("event") == "handoff_spawn_skipped"]
    event = str((mk.get("outcome") or {}).get("event") or "")
    queue_path = sb.home / "traces" / "autosdd_notify_queue.json"
    queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.is_file() else []
    want_queue = 1 if status == "failed" else 0
    bad = []
    if mk.get("status") != status or not event.startswith(why):
        bad.append(f"({tag}) 標記期望 {status}／{why}*、實得 {mk.get('status')}／{event!r}")
    if len(reasons) != 1 or not reasons[0].startswith(why):
        bad.append(f"({tag}) handoff_spawn_skipped 期望恰 1 列 {why}*：{reasons}")
    if calls(sb) or {"park_route", "park_attempt", quotawall_schema.EV_SPAWNING, "session_switch_spawned"} & set(names):
        bad.append(f"({tag}) 不得開窗／選路：calls={len(calls(sb))} events={names}")
    if len(queue) != want_queue:
        bad.append(f"({tag}) 通知佇列期望 {want_queue} 列、實得 {len(queue)}")
    if not list(sb.home.rglob(f"{sb.sid}_no_main_window.md")):
        bad.append(f"({tag}) 沒有留交接 {sb.sid}_no_main_window.md")
    if status == "failed" and not list(sb.home.rglob(f"{sb.sid}_park_no_main_window.md")):
        bad.append(f"({tag}) 通知沒有附交接 {sb.sid}_park_no_main_window.md")
    return bad
