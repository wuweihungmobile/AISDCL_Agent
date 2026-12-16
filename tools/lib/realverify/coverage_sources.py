"""PRD 全功能 E2E 覆蓋率（TCS-WorkProgress REQ-WP-80～86）的來源解析：PRD §16.2／§16.6、TCS 的 REQ／E2E 表、
§10.3 附錄與案例中繼資料。純讀檔、不寫任何東西；母體與參數檔的載入也在這裡（單一讀入口）。

WHY 獨立一支：`coverage.py` 管產出（對照表、`--check`／`--require-pass`），CI 鎖與產生器共用同一份解析，
所以來源格式漂移（PRD 改表頭、TCS 改欄位）時兩邊一起紅、不會各解各的。
"""  # noqa: E501

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .sandbox import REPO

PROTOCOL = Path("docs") / "06_quality" / "RealVerify_Protocol"
POPULATION_REL = PROTOCOL / "prd_population.json"
PARAMS_REL = PROTOCOL / "coverage_params.json"
CASES_REL = PROTOCOL / "cases.json"
TABLE_REL = Path("docs") / "06_quality" / "PRD_E2E_Coverage_Table.md"
PRD_REL = Path("docs") / "01_requirements" / "AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md"
TCS_WP_REL = Path("docs") / "03_testing" / "contracts" / "TCS-WorkProgress-20261119.md"
TCS_SS_GLOB = "TCS-SessionSwitch*.md"
TCS_QW_GLOB = "TCS-QuotaWall*.md"
TCS_SE_GLOB = "TCS-SideEffectIsolation*.md"
CLASSES = ("normal", "decision_retired", "human")


def read_json(root: Path, rel: Path) -> dict:
    return json.loads((Path(root) / rel).read_text(encoding="utf-8"))


def _lines(root: Path, rel: Path) -> list[str]:
    return (Path(root) / rel).read_text(encoding="utf-8").splitlines()


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def population(root: Path = REPO) -> list[dict]:
    return read_json(root, POPULATION_REL)["entries"]


def params(root: Path = REPO) -> dict:
    return read_json(root, PARAMS_REL)


def cases_json(root: Path = REPO) -> dict:
    return read_json(root, CASES_REL).get("cases", {})


def case_role(entry: dict) -> str:
    """案例物件的 `role`（REQ-WP-103）；缺省＝`"case"`（一般案例）。"""
    return str(entry.get("role") or "case")


def fixture_ids(root: Path = REPO) -> list[str]:
    """`cases.json` 內 `role=fixture` 的案例 id（結構上刻意必敗、只作內層被驅動物，不是任何 E2E 的載具）。"""  # noqa: E501
    return sorted(k for k, v in cases_json(root).items() if case_role(v) == "fixture")


# ------------------------------------------------------------------ TCS-WorkProgress
def tcs_req_wp(root: Path = REPO) -> list[str]:
    """本檔全部 REQ-WP-nn（依出現序、去重）。"""
    seen: dict[str, None] = {}
    for ln in _lines(root, TCS_WP_REL):
        m = re.match(r"\| (REQ-WP-\d+) \|", ln)
        if m:
            seen.setdefault(m.group(1))
    return list(seen)


def tcs_e2e_rows(root: Path = REPO) -> dict[str, set[int]]:
    """`E2E-WP-nn` → 其「REQ」欄展開的 REQ 號集合（`80～84、86` ⇒ {80..84, 86}）。"""
    out: dict[str, set[int]] = {}
    for ln in _lines(root, TCS_WP_REL):
        m = re.match(r"\| (E2E-WP-\d+) \| ([^|]*)\|", ln)
        if not m:
            continue
        nums: set[int] = set()
        for a, b in re.findall(r"(\d+)(?:～(\d+))?", m.group(2)):
            nums |= set(range(int(a), int(b or a) + 1))
        out[m.group(1)] = nums
    return out


def tcs_req_ss(root: Path = REPO) -> list[str]:
    seen: dict[str, None] = {}
    for p in sorted((Path(root) / "docs" / "03_testing" / "contracts").glob(TCS_SS_GLOB)):
        for ln in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\| (REQ-SS-\d+) \|", ln)
            if m:
                seen.setdefault(m.group(1))
    return list(seen)


def _tcs_req_ids(root: Path, glob: str, prefix: str) -> list[str]:
    seen: dict[str, None] = {}
    for p in sorted((Path(root) / "docs" / "03_testing" / "contracts").glob(glob)):
        for ln in p.read_text(encoding="utf-8").splitlines():
            m = re.match(rf"\| (REQ-{prefix}-\d+) \|", ln)
            if m:
                seen.setdefault(m.group(1))
    return list(seen)


def tcs_req_qw(root: Path = REPO) -> list[str]:
    """TCS-QuotaWall 全部 REQ-QW-nn（TCS §9.4 決策 A；表格第一欄、去重）。"""
    return _tcs_req_ids(root, TCS_QW_GLOB, "QW")


def tcs_req_se(root: Path = REPO) -> list[str]:
    """TCS-SideEffectIsolation 全部 REQ-SE-nn（TCS-QuotaWall §9.4 決策 A；同法）。"""
    return _tcs_req_ids(root, TCS_SE_GLOB, "SE")


def appendix_rows(root: Path = REPO) -> dict[str, dict]:
    """TCS §10.3 附錄：`A01`…`B03` → `{case, carriers, asserts}`（CI 鎖 (f) 的單一真相源）。"""
    lines = _lines(root, TCS_WP_REL)
    out: dict[str, dict] = {}
    for ln in lines:
        c = _cells(ln)
        if len(c) != 6 or not re.fullmatch(r"[AB]\d\d", c[0]):
            continue
        case = re.search(r"RV-[A-Z0-9]+", c[2])
        if not case:
            continue
        out[c[0]] = {
            "case": case.group(0),
            "coord": re.split(r"[（：]", c[1], maxsplit=1)[0].strip(),
            "carriers": frozenset(x for x in re.split(r"[＋+]", c[3].replace(" ", "")) if x),
            "asserts": _assert_keys(c[5]),
        }
    return out


def _assert_keys(cell: str) -> frozenset[str]:
    """斷言鍵欄：以「；」分段，每段第一個「：」之前的反引號識別字（改指列的「同 A12：」前綴先剝）。"""  # noqa: E501
    keys: set[str] = set()
    for seg in cell.split("；"):
        head = re.sub(r"^同 \w+：", "", seg.strip()).split("：", 1)[0]
        keys |= set(re.findall(r"`([A-Za-z0-9_]+)`", head))
    return frozenset(keys)


# ------------------------------------------------------------------ PRD
def prd_matrix_ids(root: Path = REPO) -> list[str]:
    """§16.2 開頭「僅列矩陣 ID 供對帳」的 ✅ 矩陣 ID 清單。"""
    marker = "僅列矩陣 ID 供對帳："
    for ln in _lines(root, PRD_REL):
        if marker in ln:
            return [t.strip() for t in ln.split(marker, 1)[1].split("。", 1)[0].split("、") if t.strip()]  # noqa: E501
    return []


def _table_after(root: Path, header_prefix: str) -> list[list[str]]:
    lines = _lines(root, PRD_REL)
    start = next((i for i, ln in enumerate(lines) if ln.startswith(header_prefix)), None)
    if start is None:
        return []
    rows: list[list[str]] = []
    for ln in lines[start + 2:]:
        if not ln.startswith("|"):
            break
        rows.append(_cells(ln))
    return rows


def prd_active_rows(root: Path = REPO) -> list[str]:
    """§16.2 結案表第一欄（結案格 ✅ 或 ⏸ 的列；表本身已只剩活躍列）。"""
    return [r[0] for r in _table_after(root, "| PRD 座標 | R211 矩陣判定") if len(r) >= 3 and r[2] in ("✅", "⏸")]  # noqa: E501


def prd_ledger_keys(root: Path = REPO) -> list[str]:
    """§16.6 結案格 ✅ 的列，鍵＝`§16.6 <立案日期>`；〔OI〕／⏸ 列由 OIR 承接，不入此集合。"""
    rows = _table_after(root, "| 立案日期 | 需求")
    return [f"§16.6 {r[0].split('（', 1)[0].strip()}" for r in rows if len(r) >= 3 and r[2] == "✅"]


# ------------------------------------------------------------------ 案例中繼資料（執行期登記表）
def case_meta(case_id: str) -> dict:
    """案例宣告：`kind`／`min_wall`／`designed`／`asserts`／`carrier`／`due`。

    來源優先序：案例函式屬性（`px()` 掛上）＞ 案例模組常數。模組常數以「同一模組只登記一個案例」為前提
    （多案例模組的常數不屬於任何單一案例，不採信）。回 `{}` 表示案例未登記。"""  # noqa: E501
    from .cases import discover  # noqa: PLC0415 — 重（匯入全部案例模組）、僅被呼叫時才載

    reg = discover()
    c = reg.get(case_id)
    if c is None:
        return {}
    fn = c.fn
    mod = sys.modules.get(fn.__module__)
    single = sum(1 for x in reg.values() if x.fn.__module__ == fn.__module__) == 1

    def pick(name: str):
        f = fn  # `@case(sched=True)` 會用 functools.wraps 包整案：宣告掛在原函式，沿 __wrapped__ 找
        while f is not None:
            if hasattr(f, name):
                return getattr(f, name)
            f = getattr(f, "__wrapped__", None)
        return getattr(mod, name, None) if (mod and single) else None

    kind = pick("KIND") or ("long" if c.long else "normal")
    return {"kind": kind, "long": c.long, "min_wall": pick("MIN_WALL_SECONDS"),
            "designed": pick("DESIGNED_WAIT_SECONDS"),
            "asserts": tuple(pick("ASSERTS") or ()), "carrier": pick("CARRIER"), "due": pick("DUE"),
            "refs": tuple(c.refs)}
