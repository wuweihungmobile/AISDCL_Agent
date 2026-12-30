"""守護清自己的綠色舊紀錄（APD §21.12 十二 D8；掌舵者 2026-12-30「請刪除」）。

WHY：守護自己的成功紀錄對判讀沒有資訊，只把真正的 CI 擠出 Actions 清單。界線：只刪本機制的 workflow
（守護與已退役者）裡「已完成且 success」的；最新 `KEEP` 筆留著（舊守護紅要拿更新的綠當修復證明）；
非綠一律不刪；別的 workflow 一筆不碰；刪不掉只印一行、不讓這一趟變紅；只在雲端守護裡做。
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable

from .ghio import Runner
from .model import SELF_WORKFLOWS, ReadError, RunFact

KEEP, MAX_DELETE, GAP_SEC = 8, 50, 1.0


def doomed(runs: list[RunFact]) -> list[int]:
    """這一趟要刪的 run id（舊到新，至多 `MAX_DELETE` 筆）。"""
    own = sorted((r for r in runs if r.workflow in SELF_WORKFLOWS), key=lambda r: -r.id)
    return sorted(r.id for r in own[KEEP:]
                  if r.status == "completed" and r.conclusion == "success")[:MAX_DELETE]


def sweep(runs: list[RunFact], run: Runner, say: Callable[[str], object], *,
          sleep: Callable[[float], None] = time.sleep) -> None:
    if os.environ.get("GITHUB_WORKFLOW") != "ci-red-guard":
        return
    ids = doomed(runs)
    for n, rid in enumerate(ids):
        if n:
            sleep(GAP_SEC)
        try:
            rc, _out, err = run(["gh", "api", "-X", "DELETE",
                                 f"repos/{{owner}}/{{repo}}/actions/runs/{rid}"])
        except (OSError, subprocess.SubprocessError, ReadError) as exc:
            rc, err = 1, str(exc)
        if rc != 0:
            say(f"清理舊紀錄停在 run {rid}（已刪 {n} 筆）：{' '.join(err.split())[:200]}")
            return
    if ids:
        say(f"清掉守護自己的成功舊紀錄 {len(ids)} 筆")
