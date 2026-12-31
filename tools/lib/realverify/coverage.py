"""`realverify coverage`：PRD 全功能 E2E 對照表的產生器與結案判準（TCS-WorkProgress REQ-WP-80～85、99、102）。

動詞：`--write`（產出 `PRD_E2E_Coverage_Table.md`）、`--check`（母體／cases.json／TCS／對照表一致，rc 0／1）、
`--require-pass`（R217 結案判準：全部 normal 條目的每個 E2E 最近一次有效結果為 PASS 且 pass_debt 為空，rc 0／1）。
對照表只由本程式產生（檔頭標明、同輸入逐位元組相同；內容不含任何「現在時間」）。
證據時效（REQ-WP-125）：PASS 早於受測程式／案例的實質提交＝「證據過期」，算未 PASS。`--write`／
`--require-pass`／計數看 git 歷史；`--check` 與欠債鎖只看帳本（`unmark` 剝掉時效標記後比對），
所以改了碼還沒重產對照表、或淺層 clone，都不會讓 CI 轉紅或轉綠。
"""  # noqa: E501

from __future__ import annotations

import re
import sys
from pathlib import Path

from lib import git_paths
from lib import rv_coverage_ledger as cl

from . import coverage_freshness as fresh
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


_STALE = "證據過期"
_UNAUDITED = "待核對"  # 案例過了，但沒有人逐條核對過它是否驗到條文（REQ-WP-80）
_MARK = "> 證據時效"
_QUICK_MARK = f"{_MARK}：未套用"
QUICK_PROBLEM = "對照表帶「證據時效：未套用」標記（快速重產版，不可提交）：跑 coverage --write"


def _entry_rows(root: Path, freshness: bool = True) -> tuple[list[dict], dict[str, dict], tuple]:
    """逐條目判讀。回（每條目一個 dict，案例 id → judge 結果，`fresh.expired` 三元組）。"""
    pop = src.population(root)
    known = src.cases_json(root)
    rows, oir = cl.load_rows(root), cl.load_oir(root)
    verdicts: dict[str, dict] = {}
    for e in pop:
        for cid in e.get("e2e", []):
            if cid not in verdicts and cid in known:
                verdicts[cid] = cl.judge(cid, rows, src.case_meta(cid), oir)
    aged = fresh.expired(root, verdicts) if freshness else ("ok", "", {})
    audit = {r.get("id"): r for r in src.link_audit(root)}
    out = []
    for e in pop:
        ids = list(e.get("e2e", []))
        if e["class"] != "normal":
            state = f"例外({e['class']})"
        elif not ids or any(i not in known for i in ids):
            state = "未覆蓋"
        elif all(verdicts[i]["result"] == "pass" for i in ids):
            state = _STALE if any(i in aged[2] for i in ids) else "PASS"
        else:
            state = "未PASS"
        link = audit.get(e["id"], {})
        verdict = link.get("verdict")
        if str(e["id"]).startswith("R-") and state in ("PASS", _STALE) \
                and verdict not in ("full", "partial"):
            state = _UNAUDITED
        missing = len(link.get("missing", [])) if verdict == "partial" and ids else 0
        out.append({"entry": e, "state": state, "missing": missing})
    return out, verdicts, aged


def _cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _marks(entries: list[dict], aged: tuple) -> list[str]:
    """時效標記區塊（全部以 `> 證據時效` 開頭，`unmark` 整塊剝掉）。"""
    status, reason, cases = aged
    if status == "unknown":
        return [f"{_MARK}：無法判定（{reason}）；本表未套用時效判準。", ""]
    n = sum(1 for x in entries if x["state"] == _STALE)
    if not n:
        return []
    return [f"{_MARK}：過期 {n} 條（計未 PASS）。狀態「{_STALE}」＝PASS 帳列早於受測程式／案例的最後實質提交，重跑該案例即解。",  # noqa: E501
            *(f"{_MARK}：{cid}（PASS {ts}）⇐ {path} 於 {when.isoformat()} 改動"
              for cid, (ts, when, path) in sorted(cases.items())), ""]


def unmark(table: str) -> str:
    """剝掉時效標記，還原成「只看帳本」的表（`--check` 比對用，不需要 git 歷史）。"""
    hit = re.search(rf"^{_MARK}：過期 (\d+) 條", table, re.M)
    n = int(hit.group(1)) if hit else 0
    table = re.sub(rf"(?:^{_MARK}[^\n]*\n)+\n", "", table, flags=re.M)
    table = re.sub(rf"\| {_STALE}((?:（細項缺 \d+）)?) \|$", r"| PASS\1 |", table, flags=re.M)
    return re.sub(r"\*\*未 PASS (\d+)\*\*｜PASS (\d+)",
                  lambda m: f"**未 PASS {int(m[1]) - n}**｜PASS {int(m[2]) + n}", table, count=1)


def render(root: Path = REPO, *, freshness: bool = True) -> str:
    entries, verdicts, aged = _entry_rows(root, freshness)
    count = {k: sum(1 for x in entries if x["state"] == k) for k in ("PASS", "未PASS", "未覆蓋")}
    count["未PASS"] += sum(1 for x in entries if x["state"] == _STALE)
    exc = sum(1 for x in entries if x["state"].startswith("例外"))
    total = len(entries)
    short = [x["missing"] for x in entries if x["missing"]]
    unaudited = sum(1 for x in entries if x["state"] == _UNAUDITED)
    out = [HEADER,
           f"條目 {total}（normal {total - exc}、例外 {exc}）｜**未覆蓋 {count['未覆蓋']}**｜"
           f"**未 PASS {count['未PASS']}**｜PASS {count['PASS']}｜"
           f"細項待補 {len(short)} 條 {sum(short)} 點｜{_UNAUDITED} {unaudited}\n",
           *_marks(entries, aged),
           "狀態：PASS＝該條目每個 E2E 最近一次有效結果皆 PASS；未PASS＝有案例但缺有效 PASS（含 planned）；"  # noqa: E501
           "未覆蓋＝`e2e` 為空或含 `cases.json` 沒有的 id；例外＝`coverage_params.json` 白名單；\n"
           "待核對＝案例通過，但 `link_audit.json` 還沒核對它是否驗到條文（不算 PASS）；"
           "細項缺 n＝主要行為驗到，另有 n 點沒驗（逐點見 `link_audit.json`）。\n",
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
            if state and x["missing"]:
                state += f"（細項缺 {x['missing']}）"
            out.append(f"| {e['id'] if i == 0 else ''} | {_cell(e['prd']) if i == 0 else ''} | {cid} | "  # noqa: E501
                       f"{last_pass} | {_cell(last)} | {state} |")
    return "\n".join(out) + "\n"


def quick_text(root: Path = REPO) -> str:
    """快速重產的產物：不套時效，表頭照實寫明（`unmark` 會剝掉這一塊）。"""
    note = f"{_QUICK_MARK}（帳列追加時的快速重產；跑 coverage --write 套用）。\n\n"
    return render(root, freshness=False).replace("狀態：PASS＝", note + "狀態：PASS＝", 1)


def _is_quick(table: str) -> bool:
    return any(ln.startswith(_QUICK_MARK) for ln in table.splitlines())


def write(root: Path = REPO, *, freshness: bool = True) -> Path:
    text = render(root) if freshness else quick_text(root)  # 先算再建目錄：母體讀不到時不留空目錄
    p = Path(root) / src.TABLE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def check_problems(root: Path = REPO) -> list[str]:
    """母體 schema、案例登記、TCS 的 E2E-WP 全數有案例、對照表新鮮。空 list＝一致。"""
    out: list[str] = []
    pop, par, known = src.population(root), src.params(root), src.cases_json(root)
    white, gaps = par.get("whitelist", {}), par.get("uncovered_debt", [])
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
            if not e.get("e2e") and i not in gaps:
                out.append(f"{i}：normal 條目的 e2e 為空，也不在已知未覆蓋清單（uncovered_debt）")
            out += [f"{i}：e2e 的 {c} 不在 cases.json" for c in e.get("e2e", []) if c not in known]
        elif i not in white:
            out.append(f"{i}：非 normal（{e.get('class')}）卻不在 coverage_params.json 白名單")
    out += [f"白名單條目 {i} 不在母體或其 class 與白名單不符"
            for i in white if next((e for e in pop if e.get("id") == i), {}).get("class") != white[i].get("class")]  # noqa: E501
    refs = {r for v in known.values() for r in v.get("refs", [])}
    out += [f"{t} 沒有任何案例的 refs 含它（REQ-WP-86）" for t in src.tcs_e2e_rows(root) if t not in refs]  # noqa: E501
    out += lock.fixture_problems(root) + lock.long_decl_problems(root) + lock.gap_problems(root)
    out += lock.link_problems(root)
    out += cl.ledger_problems(root)
    table = Path(root) / src.TABLE_REL
    if not table.is_file():
        out.append(f"對照表不存在：{src.TABLE_REL.as_posix()}（先跑 coverage --write）")
        return out
    text = table.read_text(encoding="utf-8")
    if unmark(text) != render(root, freshness=False):
        out.append("對照表不是最新（與母體／帳本重新產生的結果不同；手改或帳本已更新）：跑 coverage --write")  # noqa: E501
    if _is_quick(text):
        out.append(QUICK_PROBLEM)
    return out


def local_quick_table(root: Path = REPO) -> bool:
    """工作樹的表＝未提交的程式產物原樣，且 HEAD 版本不帶快速標記（OI-20261224-005）。快速版（入帳時
    重產）逐字相等；完整版（排程驅動器驗過後跑 `--write`）剝掉時效標記後相等——時效會隨新提交變動。
    手改、讀不到 HEAD、已把快速版提交進去 ⇒ False。"""
    table = Path(root) / src.TABLE_REL
    head = git_paths.run(Path(root), "show", f"HEAD:{src.TABLE_REL.as_posix()}")
    if head.returncode != 0 or _is_quick(head.stdout) or not table.is_file():
        return False
    text = table.read_text(encoding="utf-8")
    if _is_quick(text):
        return text == quick_text(root)
    return unmark(text) == render(root, freshness=False)


def lock_problems(root: Path = REPO) -> list[str]:
    """CI 鎖用的 `check_problems`：本機未提交的快速版是例行狀態，不讓推送期全套轉紅。"""
    bad = check_problems(root)
    if QUICK_PROBLEM in bad and local_quick_table(root):
        bad.remove(QUICK_PROBLEM)
    return bad


def resync_local(root: Path = REPO) -> None:
    """合入換掉正式表後，本機帳本有表上沒有的帳列 ⇒ 重產快速版（正式版已在 HEAD，不受影響）。"""
    table = Path(root) / src.TABLE_REL
    if unmark(table.read_text(encoding="utf-8")) != render(root, freshness=False):
        write(root, freshness=False)


_NOT_PASS = ("未PASS", "未覆蓋", _STALE)


def not_pass(root: Path = REPO, *, freshness: bool = True) -> list[dict]:
    return [x for x in _entry_rows(root, freshness)[0] if x["state"] in _NOT_PASS]


def _tally(entries: list[dict]) -> dict[str, int]:
    st = [x["state"] for x in entries]
    return {"total": len(st), "uncovered": st.count("未覆蓋"), "not_pass": st.count("未PASS"),
            "stale": st.count(_STALE), "pass": st.count("PASS"),
            "unaudited": st.count(_UNAUDITED),
            "exception": sum(1 for s in st if s.startswith("例外"))}


def counts(root: Path = REPO) -> dict[str, int]:
    return _tally(_entry_rows(root)[0])


def main(*, write_: bool, check: bool, require_pass: bool, root: Path = REPO,
         local_quick: bool = False, resync: bool = False) -> int:
    if sum([write_, check, require_pass, local_quick, resync]) > 1:
        print("❌ --write／--check／--require-pass／--local-quick／--resync-local 只能擇一",
              file=sys.stderr)
        return 3
    if local_quick:
        return 0 if local_quick_table(root) else 1
    if resync:
        resync_local(root)
        return 0
    if write_:
        print(f"COVERAGE_WRITE {write(root)}")
        return 0
    if check:
        bad = check_problems(root)
        for ln in bad:
            print(f"✗ {ln}")
        print(f"COVERAGE_CHECK={'ok' if not bad else 'fail'} problems={len(bad)}")
        return 0 if not bad else 1
    entries, _, aged = _entry_rows(root)
    c = _tally(entries)
    line = (f"條目 {c['total']}：PASS {c['pass']}／未PASS {c['not_pass']}／證據過期 {c['stale']}／"
            f"未覆蓋 {c['uncovered']}／例外 {c['exception']}／{_UNAUDITED} {c['unaudited']}")
    unknown = aged[0] == "unknown"
    if unknown:
        print(f"✗ 證據時效無法判定：{aged[1]}")
    if not require_pass:
        print(line)
        if (n := cl.untrusted_count(root)):
            print(f"note: 結果帳有 {n} 列沒有有效封印（手寫／改過；不計入判讀）")
        return 0
    bad = [x for x in entries if x["state"] in (*_NOT_PASS, _UNAUDITED)]
    for x in bad:
        print(f"✗ {x['entry']['id']} {x['state']}（{', '.join(x['entry'].get('e2e', [])) or '無 e2e'}）")  # noqa: E501
    debt = src.params(root).get("pass_debt", [])
    if debt:
        print(f"✗ pass_debt 非空（{len(debt)} 條）：R217 結案要求為空")
    print(f"{line}")
    print(f"COVERAGE_REQUIRE_PASS={'fail' if bad or debt or unknown else 'ok'} not_pass={len(bad)} debt={len(debt)}")  # noqa: E501
    return 1 if bad or debt or unknown else 0
