"""OIR 未結項的唯讀視圖（紅燈稽核 `redaudit` 與偶發登記 `flaky` 共用；APD §21.14）。

WHY 獨立一檔：兩個消費者都要「與完成閘同一份 fold」的未結項，放進任一支都會讓 `heal`↔`redaudit`
循環 import。本檔只讀帳、不寫帳；讀不到一律回 None（呼叫端標 `oir=unreadable`，不得當「沒有項」）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

#: 與 `lib.openitems.fold.TERMINAL`／`ledger.CLAIM_TTL_MIN` 同值（不能 import；改值須同步，
#: test_ciwait_redaudit 有對照鎖）。
_TERMINAL = ("closed", "retired")
CLAIM_TTL_MIN = 90
_CLI_TIMEOUT_SEC = 60


@dataclass
class OirView:
    """未結 OIR 項（fold 後、非 closed／retired）。"""

    items: list[dict] = field(default_factory=list)

    def titles(self) -> list[str]:
        return [str(i.get("title") or "") for i in self.items]


#: work 項在「沒人認領」時仍算「有人接」的寬限（小時）。WHY：work 項是 queued 積壓、不掛驅動器，
#: 沒有 `undriven` 可判；若不設年齡上限，一筆沒人碰的舊項只要文字含 SHA 就讓紅永遠「有主」
#: （QA P2-2）。與 `oir_ci` 對齊的標準＝「有活的負責者，或剛立案尚在寬限內」。
WORK_FRESH_HOURS = 48


def work_owned(item: dict, now: datetime) -> bool:
    """未結 work 項是否有人負責：claim 在 `CLAIM_TTL_MIN` 內，或立案未滿 `WORK_FRESH_HOURS`。"""
    try:
        claim = item.get("claim") or {}
        at = _parse_ts(claim.get("ts")) if claim else None
        if at is not None and now < at + timedelta(minutes=CLAIM_TTL_MIN):
            return True
        opened = _parse_ts(item.get("opened"))
    except Exception:  # noqa: BLE001 — 判不出＝不算有主（寧可多叫）
        return False
    return opened is not None and now - opened < timedelta(hours=WORK_FRESH_HOURS)


def _parse_ts(raw: object) -> datetime | None:
    """帶 offset 的 ISO 時間→aware datetime；缺 offset 或非字串回 None（同 openitems 帳本口徑）。"""
    if not isinstance(raw, str):
        return None
    try:
        out = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return out if out.tzinfo is not None else None


def load_oir(root: Path, now: datetime) -> OirView | None:
    """OIR 未結項；讀不到回 None。

    WHY 走 CLI 子行程：`lib.ciwait` 不得 import 套件 `lib.openitems`（套件邊界鎖，SSOT
    Root_Layout_and_Module_Placement §2）。`openitems list --json` 與完成閘同一份 fold；
    `now` 僅供 `work_owned` 判斷，fold 的存活判定由子行程以真實時鐘做。
    """
    cli = Path(__file__).resolve().parents[2] / "openitems.py"
    try:
        proc = subprocess.run(  # noqa: S603 — 固定 argv、無 shell
            [sys.executable, str(cli), "--root", str(root), "list", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=_CLI_TIMEOUT_SEC, check=False)
        if proc.returncode != 0:
            return None
        body = proc.stdout.rstrip("\n").rsplit("\n", 1)[0]  # 末行是 OPENITEMS_LIST 摘要
        rows = json.loads(body)
    except Exception:  # noqa: BLE001 — 讀不到＝None（verdict 標 oir=unreadable）
        return None
    if not isinstance(rows, list):
        return None
    return OirView([i for i in rows if isinstance(i, dict) and i.get("state") not in _TERMINAL])
