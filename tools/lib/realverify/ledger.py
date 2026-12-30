"""結果帳本：每次 run 追加一列到 docs/06_quality/RealVerify_Result_Ledger.md（唯一寫入點）。

第 8 欄「執行案例」（TCS-WorkProgress REQ-WP-99）：本次實際執行的案例 id（依執行順序、逗號分隔），被 `--long`
篩掉或未執行者以「；略過：id(原因)」標在同欄末尾；判讀規則見 `rv_coverage_ledger.py`。追加後在同一行程內
重產對照表（REQ-WP-102；不開子行程；
不套證據時效——整批跑完另跑一次 `coverage --write`，REQ-WP-125）。

🔴 追加要拿鎖（真機案例同時跑）：`append_row` 從「建檔頭」到「附加一列」到「重產對照表」整段在
`lib.apply_lock` 的鎖內（鎖檔住 `trace_dir()/"realverify"/"locks"`，不住 repo）。Windows 上兩個行程
同時附加會互相蓋掉對方的列；鎖內取時間戳，帳列順序與時間一致。
"""  # noqa: E501

from __future__ import annotations

import hashlib
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from lib import apply_lock, endurance_env
from lib.rv_coverage_ledger import seal_of

from .sandbox import REPO

#: 取鎖逾時秒數：逾時拋出（不吞掉）——入帳失敗要讓 run 紅，不准假綠。
LOCK_TIMEOUT_SECONDS = 300.0
#: 鎖檔放多久算主人已死。寫一列加重產對照表只要幾秒，十分鐘很寬。
LOCK_STALE_SECONDS = 600.0

LEDGER = REPO / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
HEADER = """# RealVerify 結果帳本

每次 `python tools/realverify.py run …` 追加一列（程式寫入，勿手改既有列）。
證據座標＝`<sid 前 8 碼>:<逐字稿行號>`；沙盒逐字稿於案例結束後即刪，座標用於當下對照。
rc 0＝全過、1＝有失敗、2＝環境缺件（不算綠）。第 8 欄「執行案例」只認列出的 id（舊 7 欄列的判讀見 coverage_ledger.py）；第 9 欄「封印」由程式產、手寫列不計入判讀。

| 時間（UTC） | 選取 | 結果 | n | 失敗案例 | 證據座標／備註 | 秒數 | 執行案例 | 封印 |
|---|---|---|---|---|---|---|---|---|
"""  # noqa: E501


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def lock_path_for(ledger: Path) -> Path:
    """這本帳本的鎖檔路徑：同一本帳本同一把鎖（`trace_dir()/"realverify"/"locks"`，不住 repo）。"""
    key = hashlib.sha256(os.path.realpath(ledger).encode("utf-8")).hexdigest()[:16]
    return endurance_env.trace_dir() / "realverify" / "locks" / f"{key}.lock"


def append_row(selection: str, verdict: str, n: int, failed: list[str], evidence: list[str], seconds: float,  # noqa: E501
               path: Path | None = None, *, executed: list[str] | None = None,
               skipped: list[str] | None = None) -> str:
    """追加一列（封印＋對照表重產）。整段在鎖內：多行程同時入帳不得互相蓋掉。

    逾時（`LOCK_TIMEOUT_SECONDS` 內拿不到鎖）讓例外往上丟，不吞掉——入帳沒成就要讓 run 紅。
    """
    p = path or LEDGER
    p.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_path_for(p)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with apply_lock.acquire(lock, LOCK_TIMEOUT_SECONDS, LOCK_STALE_SECONDS):
        if not p.is_file():
            p.write_text(HEADER, encoding="utf-8", newline="\n")
        ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")  # 鎖內取：帳列順序與時間一致
        ran = ",".join(executed or []) + (f"；略過：{','.join(skipped)}" if skipped else "")
        cells = [ts, _cell(selection), verdict, str(n), _cell(','.join(failed) or '-'),
                 _cell('; '.join(evidence) or '-'), f"{seconds:.0f}", _cell(ran or '-')]
        row = "| " + " | ".join(cells) + f" | {seal_of(cells)} |\n"  # 第 9 欄封印：判讀只認吻合的列
        with p.open("a", encoding="utf-8", newline="\n") as f:
            f.write(row)
        _regenerate_table(p)
        return row


def _regenerate_table(ledger_path: Path) -> None:
    """REQ-WP-102①：同行程重產對照表；母體讀不到或任何失敗只在 stderr 出一行、帳列保留、rc 不受影響。"""  # noqa: E501
    if ledger_path == LEDGER:
        root = REPO
    elif ledger_path.parent.name == "06_quality" and ledger_path.parent.parent.name == "docs":
        root = ledger_path.parent.parent.parent
    else:  # 不在 <根>/docs/06_quality/ 之下：不猜根（猜錯會在別處寫檔）
        print("coverage=failed 帳本不在 <根>/docs/06_quality/ 之下，對照表未重產", file=sys.stderr)
        return
    try:
        from . import coverage  # noqa: PLC0415 — 循環匯入（coverage 讀 ledger 模組常數）
        coverage.write(root, freshness=False)  # 入帳不掃 git 歷史（約 19 秒／列）
    except Exception as exc:  # noqa: BLE001 — 帳列已寫，對照表重產失敗不得讓 run 的判決改變
        print(f"coverage=failed 對照表未重產：{type(exc).__name__}: {exc}", file=sys.stderr)
