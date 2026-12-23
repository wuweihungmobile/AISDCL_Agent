"""`realverify coverage`：PRD 全功能 E2E 對照表的產生器與結案判準（TCS-WorkProgress REQ-WP-80～85、99、102）。

動詞：`--write`（產出 `PRD_E2E_Coverage_Table.md`）、`--check`（母體／cases.json／TCS／對照表一致，rc 0／1）、
`--require-pass`（R217 結案判準：全部 normal 條目的每個 E2E 最近一次有效結果為 PASS 且 pass_debt 為空，rc 0／1）。
對照表只由本程式產生（檔頭標明、同輸入逐位元組相同；內容不含任何「現在時間」）。
"""  # noqa: E501

from __future__ import annotations

import sys
from pathlib import Path

from lib import rv_coverage_ledger as cl

from . import coverage_lock as lock
from . import coverage_sources as src
from .sandbox import REPO

HEADER = """# PRD 全功能 E2E 對照表

> **程式產生、勿手改**：`python tools/realverify.py coverage --write`（TCS-WorkProgress REQ-WP-81）。
> 來源＝`docs/06_quality/RealVerify_Protocol/prd_population.json`（母體）＋`cases.json`（案例登記）＋
> `docs/06_quality/RealVerify_Result_Ledger.md`（結果帳，判讀規則 REQ-WP-82）＋
> `docs/06_quality/OpenItems_Event_Ledger.jsonl`（long／soak／observe 的 OIR 對帳）。
> 手改會被 `coverage --check` 與 CI 鎖 `tools/tests/test_realverify_prd_coverage.py` 擋下。

"""  # noqa: E501


def _entry_rows(root: Path) -> tuple[list[dict], dict[str, dict]]:
    """逐條目判讀。回（每條目一個 dict，案例 id → judge 結果）。"""
    pop = src.population(root)
    known = src.cases_json(root)
    rows, oir = cl.load_rows(root), cl.load_oir(root)
    verdicts: dict[str, dict] = {}
    for e in pop:
        for cid in e.get("e2e", []):
            if cid not in verdicts and cid in known:
                verdicts[cid] = cl.judge(cid, rows, src.case_meta(cid), oir)
    out = []
    for e in pop:
        ids = list(e.get("e2e", []))
        if e["class"] != "normal":
            state = f"例外({e['class']})"
        elif not ids or any(i not in known for i in ids):
            state = "未覆蓋"
        elif all(verdicts[i]["result"] == "pass" for i in ids):
            state = "PASS"
        else:
            state = "未PASS"
        out.append({"entry": e, "state": state})
    return out, verdicts


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def render(root: Path = REPO) -> str:
    entries, verdicts = _entry_rows(root)
    count = {k: sum(1 for x in entries if x["state"] == k) for k in ("PASS", "未PASS", "未覆蓋")}
    exc = sum(1 for x in entries if x["state"].startswith("例外"))
    total = len(entries)
    out = [HEADER,
           f"條目 {total}（normal {total - exc}、例外 {exc}）｜**未覆蓋 {count['未覆蓋']}**｜"
           f"**未 PASS {count['未PASS']}**｜PASS {count['PASS']}\n",
           "狀態：PASS＝該條目每個 E2E 最近一次有效結果皆 PASS；未PASS＝有案例但缺有效 PASS（含 planned）；"  # noqa: E501
           "未覆蓋＝`e2e` 為空或含 `cases.json` 沒有的 id；例外＝`coverage_params.json` 白名單。\n",
           "| 條目 | PRD 座標 | E2E id | 最近一次 PASS 帳列 | 最近一次結果 | 狀態 |", "|---|---|---|---|---|---|"]  # noqa: E501
    known = src.cases_json(root)
    for x in entries:
        e = x["entry"]
        ids = e.get("e2e") or ["—"]
        for i, cid in enumerate(ids):
            v = verdicts.get(cid)
            if v is None:
                last_pass, last = "—", ("planned 外未登記" if cid != "—" and cid not in known else "—")  # noqa: E501
            else:
                lp = v["last_pass"]
                last_pass = f"{lp.ts_text} {_cell(lp.selection)}" if lp else "—"
                last = {"pass": "pass", "fail": f"fail（{v['reason']}）", "none": "無有效帳列"}[v["result"]]  # noqa: E501
            state = x["state"] if i == 0 else ""
            out.append(f"| {e['id'] if i == 0 else ''} | {_cell(e['prd']) if i == 0 else ''} | {cid} | "  # noqa: E501
                       f"{last_pass} | {_cell(last)} | {state} |")
    return "\n".join(out) + "\n"


def write(root: Path = REPO) -> Path:
    text = render(root)  # 先算再建目錄：母體讀不到時不在別處留下空目錄
    p = Path(root) / src.TABLE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def check_problems(root: Path = REPO) -> list[str]:
    """母體 schema、案例登記、TCS 的 E2E-WP 全數有案例、對照表新鮮。空 list＝一致。"""
    out: list[str] = []
    pop, par, known = src.population(root), src.params(root), src.cases_json(root)
    white = par.get("whitelist", {})
    ids = [e.get("id") for e in pop]
    out += [f"母體條目重複：{i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for e in pop:
        i = e.get("id", "?")
        if e.get("class") not in src.CLASSES:
            out.append(f"{i}：class 不合法（{e.get('class')}）")
        for k in ("prd", "why"):
            if not str(e.get(k, "")).strip():
                out.append(f"{i}：缺 {k}")
        if e.get("class") == "normal":
            if not e.get("e2e"):
                out.append(f"{i}：normal 條目的 e2e 為空")
            out += [f"{i}：e2e 的 {c} 不在 cases.json" for c in e.get("e2e", []) if c not in known]
        elif i not in white:
            out.append(f"{i}：非 normal（{e.get('class')}）卻不在 coverage_params.json 白名單")
    out += [f"白名單條目 {i} 不在母體或其 class 與白名單不符"
            for i in white if next((e for e in pop if e.get("id") == i), {}).get("class") != white[i].get("class")]  # noqa: E501
    refs = {r for v in known.values() for r in v.get("refs", [])}
    out += [f"{t} 沒有任何案例的 refs 含它（REQ-WP-86）" for t in src.tcs_e2e_rows(root) if t not in refs]  # noqa: E501
    out += lock.fixture_problems(root) + lock.long_decl_problems(root)
    out += cl.ledger_problems(root)
    table = Path(root) / src.TABLE_REL
    if not table.is_file():
        out.append(f"對照表不存在：{src.TABLE_REL.as_posix()}（先跑 coverage --write）")
    elif table.read_text(encoding="utf-8") != render(root):
        out.append("對照表不是最新（與母體／帳本重新產生的結果不同；手改或帳本已更新）：跑 coverage --write")  # noqa: E501
    return out


def not_pass(root: Path = REPO) -> list[dict]:
    return [x for x in _entry_rows(root)[0] if x["state"] in ("未PASS", "未覆蓋")]


def counts(root: Path = REPO) -> dict[str, int]:
    st = [x["state"] for x in _entry_rows(root)[0]]
    return {"total": len(st), "uncovered": st.count("未覆蓋"), "not_pass": st.count("未PASS"),
            "pass": st.count("PASS"), "exception": sum(1 for s in st if s.startswith("例外"))}


def main(*, write_: bool, check: bool, require_pass: bool, root: Path = REPO) -> int:
    if sum([write_, check, require_pass]) > 1:
        print("❌ --write／--check／--require-pass 只能擇一", file=sys.stderr)
        return 3
    if write_:
        print(f"COVERAGE_WRITE {write(root)}")
        return 0
    if check:
        bad = check_problems(root)
        for ln in bad:
            print(f"✗ {ln}")
        print(f"COVERAGE_CHECK={'ok' if not bad else 'fail'} problems={len(bad)}")
        return 0 if not bad else 1
    c = counts(root)
    line = (f"條目 {c['total']}：PASS {c['pass']}／未PASS {c['not_pass']}／未覆蓋 {c['uncovered']}／"  # noqa: E501
            f"例外 {c['exception']}")
    if not require_pass:
        print(line)
        if (n := cl.untrusted_count(root)):
            print(f"note: 結果帳有 {n} 列沒有有效封印（手寫／改過；不計入判讀）")
        return 0
    bad = not_pass(root)
    for x in bad:
        print(f"✗ {x['entry']['id']} {x['state']}（{', '.join(x['entry'].get('e2e', [])) or '無 e2e'}）")  # noqa: E501
    debt = src.params(root).get("pass_debt", [])
    if debt:
        print(f"✗ pass_debt 非空（{len(debt)} 條）：R217 結案要求為空")
    print(f"{line}")
    print(f"COVERAGE_REQUIRE_PASS={'ok' if not bad and not debt else 'fail'} not_pass={len(bad)} debt={len(debt)}")  # noqa: E501
    return 0 if not bad and not debt else 1
