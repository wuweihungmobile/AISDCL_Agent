"""結果帳判讀（TCS-WorkProgress REQ-WP-82）：哪些帳列對哪個案例「有效」、PASS 還要過哪些條件。

判讀規則（單一實作；`tools/lib/openitems/evidence.py::realverify_pass` 對 OIR 結案的判讀介面不變、規則同源）：
  1. 新格式（≥8 欄）只認第 8 欄「執行案例」列出的 id；舊 7 欄只在「選取」恰為該單一案例 id 時有效，
     `family=…`／`all` 舊列一律不算（無從得知 long 案例有沒有被篩掉——舊判讀的假綠）。
  2. 有效列：結果 pass 且 id 不在失敗案例欄 ⇒ pass；id 在失敗案例欄 ⇒ fail；其餘（別人失敗而本案沒列失敗）不採信。
  3. PASS 還要：證據欄含該案例全部 `ASSERTS` 鍵；long／soak 秒數 ≥ `MIN_WALL_SECONDS`；long／soak／observe
     與 OIR 對帳（attempt(pass) 引此帳列、同 drive_seq 的 start 早於帳列時間減秒數、跨度 ≥ MIN_WALL；observe
     另須帳列時間 ≥ due）。不符者「不算 PASS」並記原因。
  4. 最近一次結果取最晚的有效帳列。
"""  # noqa: E501

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

LEDGER_REL = Path("docs") / "06_quality" / "RealVerify_Result_Ledger.md"
OIR_REL = Path("docs") / "06_quality" / "OpenItems_Event_Ledger.jsonl"
_ID = r"RV-[\w-]+"


def parse_ts(text: object) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.astimezone()


@dataclass(frozen=True)
class Row:
    ts_text: str
    ts: datetime
    selection: str
    result: str
    failed: frozenset[str]
    evidence: str
    seconds: float
    executed: frozenset[str] | None  # None＝舊 7 欄格式


def parse_ledger(text: str) -> list[Row]:
    rows: list[Row] = []
    for raw in text.splitlines():
        if not raw.startswith("| 20"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", raw.strip().strip("|"))]
        stamp = parse_ts(cells[0]) if len(cells) >= 7 else None
        if stamp is None:
            continue
        try:
            seconds = float(cells[6])
        except ValueError:
            seconds = 0.0
        executed = None
        if len(cells) >= 8:
            executed = frozenset(re.findall(_ID, cells[7].split("略過：", 1)[0]))
        rows.append(Row(cells[0], stamp, cells[1], cells[2], frozenset(re.findall(_ID, cells[4])),
                        cells[5], seconds, executed))
    return rows


def load_rows(root: Path) -> list[Row]:
    p = Path(root) / LEDGER_REL
    return parse_ledger(p.read_text(encoding="utf-8")) if p.is_file() else []


def load_oir(root: Path) -> list[dict]:
    p = Path(root) / OIR_REL
    out: list[dict] = []
    if not p.is_file():
        return out
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def runtime_problem(cid: str, evidences: list[str], meta: dict, wall_params: dict | None) -> str:
    """案例回 pass 之後的執行期防線（REQ-WP-99、100）；回失敗原因，沒問題回空字串。

    ① `ASSERTS` 每個鍵都要有非空 `鍵=值` 證據（空殼防線）；② long／soak 的模組 `MIN_WALL_SECONDS` 要等於
    參數檔值；③ 宣告了 `DESIGNED_WAIT_SECONDS` 者，證據 `waits_seconds` 的總和不得少於它。"""  # noqa: E501
    have = {}
    for e in evidences:
        key, sep, val = e.partition("=")
        if sep and val.strip():
            have.setdefault(key.strip(), val.strip())
    for k in meta.get("asserts", ()):
        if k not in have:
            return f"assert_missing:{k}"
    if meta.get("kind") in ("long", "soak"):
        if wall_params is not None and meta.get("min_wall") is not None \
                and wall_params.get(cid) != meta["min_wall"]:
            return f"min_wall_mismatch:{cid} 模組 {meta['min_wall']}≠參數檔 {wall_params.get(cid)}"
        if meta.get("designed") is not None:
            m = re.match(r"\d+(?:\.\d+)?", have.get("waits_seconds", ""))
            if not m or float(m.group(0)) < meta["designed"]:
                return f"waited_short:waits_seconds={have.get('waits_seconds', '缺')} < DESIGNED_WAIT_SECONDS={meta['designed']}"  # noqa: E501
    return ""


def _applies(row: Row, cid: str) -> bool:
    if row.executed is not None:
        return cid in row.executed
    return row.selection == cid


def oir_reconciles(row: Row, cid: str, min_wall: float, oir: list[dict]) -> bool:
    """存在 `attempt(pass)` 引此帳列（時間戳＋案例 id），且同 drive_seq 的 start 夠早、跨度夠長。"""
    for att in oir:
        if att.get("ev") != "attempt" or att.get("result") != "pass":
            continue
        evid = str(att.get("evidence", ""))
        if row.ts_text not in evid or cid not in evid:
            continue
        seq, item = att.get("drive_seq"), att.get("id")
        a_ts = parse_ts(att.get("ts"))
        for st in oir:
            if st.get("ev") != "start" or st.get("id") != item or st.get("drive_seq") != seq:
                continue
            s_ts = parse_ts(st.get("ts"))
            if a_ts and s_ts and (row.ts - s_ts).total_seconds() >= row.seconds \
                    and (a_ts - s_ts).total_seconds() >= min_wall:
                return True
    return False


def judge(cid: str, rows: list[Row], meta: dict, oir: list[dict]) -> dict:
    """回 `{result: pass|fail|none, reason, last_pass: Row|None, last: Row|None}`。

    `result=none`＝沒有任何有效帳列；`fail` 也涵蓋「有 pass 列但條件不符」（reason 說明）。"""
    last = last_pass = None
    verdict, reason = "none", ""
    for row in sorted((r for r in rows if _applies(r, cid)), key=lambda r: r.ts):
        if cid in row.failed:
            verdict, reason, last = "fail", "帳列失敗案例欄含此案例", row
            continue
        if row.result != "pass":
            continue
        why = _unqualified(cid, row, meta, oir)
        last = row
        if why:
            verdict, reason = "fail", f"pass 列不算：{why}"
        else:
            verdict, reason, last_pass = "pass", "", row
    return {"result": verdict, "reason": reason, "last_pass": last_pass, "last": last}


def _unqualified(cid: str, row: Row, meta: dict, oir: list[dict]) -> str:
    miss = [k for k in meta.get("asserts", ()) if f"{k}=" not in row.evidence]
    if miss:
        return f"證據欄缺斷言鍵 {','.join(miss)}"
    kind = meta.get("kind", "normal")
    if kind in ("long", "soak"):
        floor = meta.get("min_wall")
        if floor is not None and row.seconds < floor:
            return f"秒數 {row.seconds:.0f} < MIN_WALL_SECONDS {floor}"
    if kind in ("long", "soak", "observe"):
        due = parse_ts(meta.get("due")) if meta.get("due") else None
        if kind == "observe" and due is not None and row.ts < due:
            return f"帳列時間早於 due {meta['due']}"
        if not oir_reconciles(row, cid, float(meta.get("min_wall") or 0), oir):
            return "OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）"
    return ""
