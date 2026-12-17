"""OIR 未結項的唯讀視圖（紅燈稽核 `redaudit` 與偶發登記 `flaky` 共用；APD §21.14）。

WHY 獨立一檔：兩個消費者都要「與完成閘同一份 fold」的未結項，放進任一支都會讓 `heal`↔`redaudit`
循環 import。本檔只讀帳、不寫帳；讀不到一律回 None（呼叫端標 `oir=unreadable`，不得當「沒有項」）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class OirView:
    """未結 OIR 項（fold 後、非 closed／retired）。"""

    items: list[dict] = field(default_factory=list)

    def titles(self) -> list[str]:
        return [str(i.get("title") or "") for i in self.items]


def load_oir(root: Path, now: datetime) -> OirView | None:
    """OIR fold（與完成閘同一份：帳本＋參數＋排程快取＋執行者存活）；讀不到回 None。"""
    try:
        from lib.openitems import fold as oi_fold  # noqa: PLC0415 — 只在稽核時載入
        from lib.openitems import ledger as oi_ledger
        from lib.openitems import liveness, schedcache
        from lib.openitems import params as oi_params

        params = oi_params.load(root)
        events, _bad = oi_ledger.read_events(oi_params.ledger_path(root))
        folded = oi_fold.fold(events, params, now, schedcache.exists_fn(params, now),
                              liveness.default_run_alive(now))
    except Exception:  # noqa: BLE001 — 讀不到＝None（verdict 標 oir=unreadable）
        return None
    return OirView([i for i in folded.items.values() if i["state"] not in oi_fold.TERMINAL])
