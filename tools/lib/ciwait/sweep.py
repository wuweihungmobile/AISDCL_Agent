"""無人窗口的自癒一跳：`heal-red`（重跑／改道／偶發登記）＋無主紅稽核快取刷新
（APD §21.14 斷點⑭；REQ-AP-CI-28；OI-20261218-005 QA P2-3）。

WHY：自癒鏈原本只靠 `sessionctl watch`（互動 session）在線——沒人在線時稽核快取 60 分過期、
Stop 閘靜默放行，無主紅仍無人管。本模組是**不依賴互動 session** 的載具入口：由已登記的排程行程
（OIR 驅動器的 CI 跳，`openitems/driver_ci.py`）順帶呼叫；本檔不新增任何排程登記。

節流：稽核快取（`ci_red_audit.json`）新於 `min_interval_min` 分就整段略過（驅動器每
`ci_poll_minutes` 分一跳，不得每跳都掃 200 支 run）。末行
`CI_RED_SWEEP=<ok|orphan|unknown|skipped>`，rc 恆 0（呼叫端是旁路，判決看末行）。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from . import heal, orphanwork, redaudit
from .ghio import Runner

VERDICT_PREFIX = "CI_RED_SWEEP="
DEFAULT_MIN_INTERVAL_MIN = 10.0  # 同 `mainred.PROBE_MINUTES`：與 watch 探針同節奏


def sweep_main(*, since_days: int, branch: str, run: Runner, emit: Callable[[str], None],
               min_interval_min: float = DEFAULT_MIN_INTERVAL_MIN,
               now: Callable[[], float] = time.time, oi_root: Path | None = None) -> int:
    """`ci_wait --sweep`：快取夠新 ⇒ 略過；否則 heal（重跑／改道／偶發）後稽核並刷新快取。"""
    age = redaudit.cache_age_min(now())
    if age is not None and 0 <= age < min_interval_min:
        emit(f"{VERDICT_PREFIX}skipped fresh_min={age:.0f}")
        return 0
    root = {"oi_root": oi_root} if oi_root else {}
    heal.heal_main_reds(since_days=since_days, branch=branch, dry_run=False, run=run,
                        emit=emit, **root)
    lines: list[str] = []
    redaudit.cli_main(since_days=since_days, branch=branch, run=run,
                      emit=lambda s: (lines.append(s), emit(s)),
                      **({"root": oi_root} if oi_root else {}))
    verdict = next((x for x in reversed(lines) if x.startswith(redaudit.VERDICT_PREFIX)), "")
    state = verdict[len(redaudit.VERDICT_PREFIX):].split()[0] if verdict else "unknown"
    if state == "orphan":  # 本趟稽核剛寫的快取
        orphanwork.open_items(redaudit.read_cache().get("orphans") or [], run=run,
                              oi_root=oi_root or redaudit._REPO, emit=emit)
    emit(f"{VERDICT_PREFIX}{state}")
    return 0
