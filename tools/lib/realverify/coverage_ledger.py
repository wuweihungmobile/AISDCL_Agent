"""結果帳判讀（TCS-WorkProgress REQ-WP-82）：哪些帳列對哪個案例「有效」、PASS 還要過哪些條件。

判讀規則（單一實作；`tools/lib/openitems/evidence.py::realverify_pass` 對 OIR 結案的判讀介面不變、規則同源）：
  1. 新格式（≥8 欄）只認第 8 欄「執行案例」列出的 id；舊 7 欄只在「選取」恰為該單一案例 id 時有效，
     `family=…`／`all` 舊列一律不算（無從得知 long 案例有沒有被篩掉——舊判讀的假綠）。
  2. 有效列：結果 pass 且 id 不在失敗案例欄 ⇒ pass；id 在失敗案例欄 ⇒ fail；其餘（別人失敗而本案沒列失敗）不採信。
  3. PASS 還要：證據欄含該案例全部 `ASSERTS` 鍵；long／soak 秒數 ≥ `MIN_WALL_SECONDS`；long／soak／observe
     與 OIR 對帳（attempt(pass) 引此帳列、同 drive_seq 的 start 早於帳列時間減秒數、跨度 ≥ MIN_WALL；observe
     另須帳列時間 ≥ due）。不符者「不算 PASS」並記原因。
  4. 最近一次結果取最晚的有效帳列。
  5. 帳列必須「可信」才參與判讀（P3-c 防手寫帳列）：第 9 欄封印＝`seal_of(前 8 欄)`，只有 `ledger.append_row`
     會產；凍結舊格式前 N 列（`coverage_params.json` 的 `ledger_legacy`：列數＋sha256）免封印但整段摘要
     必須吻合。手寫列、改過的列、封印不符的列一律不計（fail-closed）。劃界：封印是 tamper-evidence，不是密碼學
     防偽——倉內程式碼公開，蓄意者可呼叫 `append_row` 自造；它擋的是「手寫一行就拿 PASS」。
"""  # noqa: E501

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

LEDGER_REL = Path("docs") / "06_quality" / "RealVerify_Result_Ledger.md"
OIR_REL = Path("docs") / "06_quality" / "OpenItems_Event_Ledger.jsonl"
_ID = r"RV-[\w-]+"
SEAL_SALT = "rvseal1"


def seal_of(cells: list[str]) -> str:
    """帳列前 8 欄（已 strip）的封印；寫入端（ledger.append_row）與判讀端同用這一支。"""
    return hashlib.sha256((SEAL_SALT + "\x1f" + "\x1f".join(c.strip() for c in cells[:8])).encode("utf-8")).hexdigest()[:16]  # noqa: E501


def legacy_digest(row_lines: list[str]) -> str:
    return hashlib.sha256("\n".join(row_lines).encode("utf-8")).hexdigest()


def evidence_map(items: Iterable[str]) -> dict[str, str]:
    """證據項 `鍵=值` → {鍵: 值}：鍵精確比對、值必須非空（子字串比對會讓 `k=` 或別鍵的尾巴冒充）。"""  # noqa: E501
    have: dict[str, str] = {}
    for e in items:
        key, sep, val = e.partition("=")
        if sep and val.strip():
            have.setdefault(key.strip(), val.strip())
    return have


def waited_problem(have: dict[str, str], meta: dict) -> str:
    """宣告了 `DESIGNED_WAIT_SECONDS` 的 long／soak：證據 `waits_seconds` 開頭數字不得少於它。空字串＝沒問題。"""  # noqa: E501
    if meta.get("kind") not in ("long", "soak") or meta.get("designed") is None:
        return ""
    m = re.match(r"\d+(?:\.\d+)?", have.get("waits_seconds", ""))
    if not m or float(m.group(0)) < meta["designed"]:
        return f"waited_short:waits_seconds={have.get('waits_seconds', '缺')} < DESIGNED_WAIT_SECONDS={meta['designed']}"  # noqa: E501
    return ""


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
    trusted: bool = False  # 凍結舊格式前綴（摘要吻合）或封印吻合；其餘不計入判讀


def _trust(cells: list[str], idx: int, legacy_ok: bool, legacy_n: int) -> bool:
    if idx < legacy_n:
        return legacy_ok
    return len(cells) >= 9 and cells[8] == seal_of(cells)


def parse_ledger(text: str, legacy: dict | None = None) -> list[Row]:
    """`legacy`＝`{"rows": N, "sha256": 摘要}`（凍結舊格式前綴）；None＝不豁免任何列（只認封印）。"""  # noqa: E501
    lines = [ln for ln in text.splitlines() if ln.startswith("| 20")]
    legacy_n = int(legacy["rows"]) if legacy else 0
    legacy_ok = bool(legacy) and legacy_digest(lines[:legacy_n]) == legacy.get("sha256")
    rows: list[Row] = []
    for idx, raw in enumerate(lines):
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
                        cells[5], seconds, executed, _trust(cells, idx, legacy_ok, legacy_n)))
    return rows


def _legacy_param(root: Path) -> dict | None:
    try:
        params = Path(root) / "docs" / "06_quality" / "RealVerify_Protocol" / "coverage_params.json"
        return json.loads(params.read_text(encoding="utf-8")).get("ledger_legacy")
    except (OSError, ValueError):
        return None  # 參數檔讀不到：不豁免任何舊列（fail-closed；CI 鎖會指名參數檔缺席）


def load_rows(root: Path) -> list[Row]:
    p = Path(root) / LEDGER_REL
    return parse_ledger(p.read_text(encoding="utf-8"), _legacy_param(root)) if p.is_file() else []


def ledger_problems(root: Path) -> list[str]:
    """帳本自身的完整性問題（`coverage --check` 與 CI 鎖共用）：凍結舊格式前綴被改動或少於宣告列數。"""  # noqa: E501
    p = Path(root) / LEDGER_REL
    legacy = _legacy_param(root)
    if not p.is_file() or not legacy:
        return []
    lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("| 20")]
    n = int(legacy["rows"])
    if len(lines) < n or legacy_digest(lines[:n]) != legacy.get("sha256"):
        return [f"結果帳前 {n} 列（凍結舊格式）與 coverage_params.json 的 ledger_legacy 摘要不符：帳本被改動"]  # noqa: E501
    return []


def untrusted_count(root: Path) -> int:
    """帳列中不可信（手寫／改過／封印不符）者的數目；只出聲，不計入判讀。"""
    return sum(1 for r in load_rows(root) if not r.trusted)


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
    have = evidence_map(evidences)
    for k in meta.get("asserts", ()):
        if k not in have:
            return f"assert_missing:{k}"
    if meta.get("kind") in ("long", "soak"):
        if wall_params is not None and meta.get("min_wall") is not None \
                and wall_params.get(cid) != meta["min_wall"]:
            return f"min_wall_mismatch:{cid} 模組 {meta['min_wall']}≠參數檔 {wall_params.get(cid)}"
        return waited_problem(have, meta)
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
    for row in sorted((r for r in rows if r.trusted and _applies(r, cid)), key=lambda r: r.ts):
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
    have = evidence_map(row.evidence.split("; "))  # 證據欄＝各證據項以「; 」連接（ledger.append_row）  # noqa: E501
    miss = [k for k in meta.get("asserts", ()) if k not in have]
    if miss:
        return f"證據欄缺斷言鍵 {','.join(miss)}"
    waited = waited_problem(have, meta)
    if waited:
        return waited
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
