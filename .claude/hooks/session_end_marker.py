#!/usr/bin/env python3
"""SessionStart／SessionEnd hook：落「這一代起訖」紀錄，讓哨兵分得出人關的與意外中斷的。

PRD §4.5.16、ADR-XPLAT-004（OI-20261226-019；2026-12-26 14:56 主控行程被砍、哨兵三次誤判仍活著）。
SessionEnd 寫 `{reason, at, idle_s}`（被砍、當掉、停電時本 hook 根本不會跑，缺紀錄就是證據）；
SessionStart 寫 `started_at`（證明這一代有接線；沒有它，缺結束紀錄不能當成意外）並記下活著的視窗。
`claude -p` 的起訖不記（`CLAUDE_CODE_ENTRYPOINT` 非 cli）——它不是使用者的視窗。
判準住 `tools/lib/sessionctl/lost_window.py`；本檔寫檔即走、任何例外 rc 0（SessionEnd 預算很短）。
"""
from __future__ import annotations

import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    try:
        if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli") != "cli":
            return 0
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
        sid = str(payload.get("session_id") or "")
        event = payload.get("hook_event_name")
        if not sid or any(c in sid for c in "\\/:*?\"<>|.") or event not in (
                "SessionStart", "SessionEnd"):
            return 0
        sys.path.insert(0, os.path.join(_ROOT, "tools", "lib"))
        from sessionctl import lost_window_facts as facts  # noqa: PLC0415

        if event == "SessionEnd":
            facts.record_end(sid, str(payload.get("reason") or "other"))
            return 0
        facts.record_start(sid)
        from sessionctl import procstop  # noqa: PLC0415

        facts.observe(sid, procstop.live_windows_of(sid), time.time())
    except Exception:  # noqa: BLE001 — hook 壞掉不得擋住開場或收尾
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
