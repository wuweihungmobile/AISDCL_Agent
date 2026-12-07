"""escalated 重驅動（PRD v2.1 R-4.5.13-6；設計 WorkProgress_Axis_Design §6.6；REQ-WP-121）。

WHY：auto／observe 項因互動 session 一直在動、讓路次數用盡（`escalate.reason=deferrals_exhausted`）
而升級，成因是「被排隊擠出」不是驗證失敗；留在 `escalated` 就永遠不再被驅動，也只會躺在人工清單。
`kick`（主控與人都離開的事件）先把這類項目 `requeue` 回 `open`，再走原本的 `drive_item`：重掛後
仍由 run-driver 判互動靜默／鎖／名額／額度，所以「互動 session 靜默且額度 CONTINUE」才真的跑。
其他升級原因（`attempts_exhausted` 等）是驗證真的失敗，一律不動。
防迴圈＝每項最多 `max_requeues` 次。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import ledger as oi_ledger
from .fold import DEFERRALS_EXHAUSTED, fold


def eligible(item: dict, params: dict) -> bool:
    return (item["state"] == "escalated" and item["kind"] in ("auto", "observe")
            and item["escalate_reason"] == DEFERRALS_EXHAUSTED
            and item["requeues"] < params["max_requeues"])


def requeue_all(root: Path, params: dict, *, now: datetime, by: str) -> list[str]:
    """在 OIR 寫入鎖內重判並追加 `requeue`（兩行程不會雙重重驅）；回被重驅的 id。"""
    def make(events: list[dict]) -> list[dict]:
        items = fold(events, params, now).items
        return [{"ev": "requeue", "id": i["id"], "by": by, "ts": now.isoformat(timespec="seconds"),
                 "reason": DEFERRALS_EXHAUSTED}
                for i in items.values() if eligible(i, params)]

    return [e["id"] for e in oi_ledger.append(root, make)]
