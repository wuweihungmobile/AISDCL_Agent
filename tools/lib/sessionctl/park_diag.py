"""park 到點選路「上下文量不到」的診斷欄位（AutoSwitch AS-3d／REQ-AS-15；ADR-XPLAT-004 §2.20.4）。

WHY：2026-12-05 13:12 sid 9d9d3c66 的 `park_route` 痕跡印 `ctx=0`、理由「上下文量不到（-r 需要讀得到
逐字稿）」。`ctx=0` 有兩個候選成因：①逐字稿**壓縮後尚無新 usage**（`roster._scan` 依 DEF-200-611
把最後一筆 `compact_boundary` 之後、尚無 assistant usage 的態記為 0，視為「上下文小」，而
`park.fire_route` 把 `held<=0` 當量不到）；②逐字稿路徑解析不到或不是檔案。本檔先只診斷
（TCS REQ-AS-15、E2E-AS-21）：量不到時多記三個欄位，下次不用猜。診斷證實成因是①後，
DEF-200-696 改為：壓縮後態的量測值取 `POST_COMPACT_CTX_ESTIMATE` 交給 F4（`park_cli._fire_route`）；
仍量不到（②或無 usage 無壓縮邊界）才維持 FRESH 並記三欄。

實證（本機 sid 9d9d3c66 逐字稿）：檔案存在，最後一筆 `compact_boundary` 在第 1296 行、其後直到檔尾
（第 1319 行）沒有任何帶 usage 的 assistant 記錄 ⇒ 成因是候選①（壓縮後態），不是路徑解析。
"""
from __future__ import annotations

from pathlib import Path

#: 壓縮後尚無新 usage 時的上下文估計（DEF-200-696）：壓縮後只剩摘要＋系統提示，遠小於換新代價，
#: 取保守小值交給 F4 判成本（`roster._scan` 依 DEF-200-611 記 0＝「小」，不是「量不到」）。
POST_COMPACT_CTX_ESTIMATE = 50_000


def post_compact(path: Path) -> bool:
    """逐字稿尾端往回掃：先遇到 `compact_boundary`（而非帶 usage 的記錄）＝壓縮後尚無新 usage。"""
    from . import roster  # noqa: PLC0415 — lazy：只有量不到時才付載入成本

    try:
        for rec in reversed(list(roster._records(Path(path), tail=True))):  # noqa: SLF001
            if roster._is_compact_boundary(rec):  # noqa: SLF001
                return True
            if roster._usage(rec) is not None:  # noqa: SLF001
                return False
    except Exception:  # noqa: BLE001 — 診斷不得讓 job 本體失敗
        return False
    return False


def fields(transcript, held) -> dict:
    """`held` 量不到（None 或 ≤0）時回併入 `park_route` 痕跡的三欄；量得到回 `{}`（痕跡不變）。"""
    if held is not None and held > 0:
        return {}
    path = Path(transcript) if transcript is not None else None
    is_file = bool(path is not None and path.is_file())
    return {"transcript_path": str(path) if path is not None else None,
            "transcript_is_file": is_file,
            "post_compact": post_compact(path) if is_file else False}
