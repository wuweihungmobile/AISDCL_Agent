"""CI 鎖 `tools/tests/test_realverify_prd_coverage.py` 的判準本體（TCS-WorkProgress REQ-WP-83、99、100）。

測試檔只負責「呼叫＋斷言空」，判準住這裡，所以 E2E-WP-51 能以沙盒複本為根真跑同一份判準。
每個函式回「問題字串 list」，空＝通過；問題字串一律點名條目或案例。
"""  # noqa: E501

from __future__ import annotations

import re
from pathlib import Path

from . import coverage_sources as src
from .sandbox import REPO


def source_problems(root: Path = REPO) -> list[str]:
    """(a) PRD §16.2 表列／✅ ID 清單／§16.6 ✅ 列、TCS-SessionSwitch 的 REQ-SS、本檔 REQ-WP ⊆ 母體。
    新增來源條目卻沒有母體列（也就沒有 E2E）＝紅。"""  # noqa: E501
    pop = src.population(root)
    prds = [str(e.get("prd", "")) for e in pop]
    ids = {e.get("id") for e in pop}
    out: list[str] = []
    for label, items in (("PRD §16.2 結案表列", src.prd_active_rows(root)),
                         ("PRD §16.2 ✅ 矩陣 ID", src.prd_matrix_ids(root)),
                         ("PRD §16.6 ✅ 列", src.prd_ledger_keys(root))):
        if not items:
            out.append(f"{label}：解析不到任何條目（來源格式漂移？鎖不得靜默變空）")
        out += [f"{label}「{i}」沒有母體列（prd 座標不符）" for i in items if i not in prds]
    ss = src.tcs_req_ss(root)
    out += [f"TCS-SessionSwitch {r} 沒有母體列（任一條目的 prd 須含它）" for r in ss
            if not any(re.search(re.escape(r) + r"(?!\d)", p) for p in prds)]
    out += [f"TCS-WorkProgress {r} 沒有母體列" for r in src.tcs_req_wp(root) if r not in ids]
    return out


def redirect_problems(root: Path = REPO) -> list[str]:
    """(e) 母體把條目改指「別條目的 RV-PXnn」時，該案例 refs 必含此條目的 PRD 座標。"""
    refs = {k: set(v.get("refs", [])) for k, v in src.cases_json(root).items()}
    coords = {k: v["coord"] for k, v in src.appendix_rows(root).items()}
    out: list[str] = []
    for e in src.population(root):
        m = re.fullmatch(r"([AB])(\d\d)", str(e.get("id")))
        if not m:
            continue
        own = int(m.group(2)) + (46 if m.group(1) == "B" else 0)
        for cid in e.get("e2e", []):
            mm = re.fullmatch(r"RV-PX(\d\d)", cid)
            want = coords.get(e["id"], e["prd"])
            if mm and int(mm.group(1)) != own and want not in refs.get(cid, set()):
                out.append(f"{e['id']} 改指 {cid}，但該案例 refs 不含此條目的 PRD 座標「{want}」")
    return out


def appendix_problems(root: Path = REPO) -> list[str]:
    """(f) §10.3 附錄逐列 ⇔ 案例宣告：`CARRIER` 集合、`ASSERTS` 集合相同；附錄有列而案例不存在也紅。"""  # noqa: E501
    out: list[str] = []
    rows = src.appendix_rows(root)
    if not rows:
        return ["TCS §10.3 附錄解析不到任何列（格式漂移？）"]
    for key, row in rows.items():
        cid = row["case"]
        meta = src.case_meta(cid)
        if not meta:
            out.append(f"附錄 {key} 的案例 {cid} 不在案例登記（cases/*.py）")
            continue
        carrier = frozenset(x for x in re.split(r"[＋+]", (meta.get("carrier") or "").replace(" ", "")) if x)  # noqa: E501
        if carrier != row["carriers"]:
            out.append(f"{key}／{cid}：CARRIER {sorted(carrier)}≠附錄 {sorted(row['carriers'])}")
        have = frozenset(meta.get("asserts", ()))
        if have != row["asserts"]:
            out.append(f"{key}／{cid}：ASSERTS 缺 {sorted(row['asserts'] - have)}、多 {sorted(have - row['asserts'])}")  # noqa: E501
    return out


def decl_debt_problems(root: Path = REPO) -> list[str]:
    """§15.5 範圍案例必須宣告 `ASSERTS`；尚未宣告者只准住 `assert_decl_debt`（只縮不增）。"""
    par = src.params(root)
    debt = set(par.get("assert_decl_debt", []))
    out: list[str] = []
    required = {r["case"] for r in src.appendix_rows(root).values()}
    from .cases import discover  # noqa: PLC0415

    required |= {c for c in discover() if re.fullmatch(r"RV-WP\d\d", c)}
    for cid in sorted(required):
        has = bool(src.case_meta(cid).get("asserts"))
        if not has and cid not in debt:
            out.append(f"{cid} 屬 §15.5 範圍卻未宣告 ASSERTS，也不在 assert_decl_debt")
        if has and cid in debt:
            out.append(f"{cid} 已宣告 ASSERTS，請自 assert_decl_debt 移除（債只縮不增）")
    return out


def wall_problems(root: Path, floor: dict[str, int], head_params: dict | None = None) -> list[str]:
    """(g)(h) long／soak 案例的 `MIN_WALL_SECONDS`：宣告完整、等於參數檔、≥0.9×DESIGNED、≥ `floor`；
    `floor` 不得低於 git HEAD 版參數檔；參數檔不得有非 long／soak 案例的鍵。"""
    par = src.params(root)
    walls: dict[str, int] = par.get("min_wall_seconds", {})
    debt = set(par.get("min_wall_decl_debt", []))
    from .cases import discover  # noqa: PLC0415

    reg = discover()
    out: list[str] = []
    for cid in sorted(reg):
        meta = src.case_meta(cid)
        if meta.get("kind") not in ("long", "soak"):
            continue
        declared = meta.get("min_wall")
        if declared is None:
            if cid not in debt:
                out.append(f"{cid}（{meta['kind']}）未宣告 MIN_WALL_SECONDS，也不在 min_wall_decl_debt")  # noqa: E501
            continue
        if cid in debt:
            out.append(f"{cid} 已宣告 MIN_WALL_SECONDS，請自 min_wall_decl_debt 移除（債只縮不增）")
        if walls.get(cid) != declared:
            out.append(f"{cid}：模組 MIN_WALL_SECONDS={declared}≠參數檔 {walls.get(cid)}")
        designed = meta.get("designed")
        if designed is not None and declared < 0.9 * designed:
            out.append(f"{cid}：MIN_WALL_SECONDS={declared} < 0.9×DESIGNED_WAIT_SECONDS={designed}")
        if cid in floor and walls.get(cid, 0) < floor[cid]:
            out.append(f"{cid}：參數檔 {walls.get(cid)} < _MIN_WALL_FLOOR {floor[cid]}")
        if cid not in floor:
            out.append(f"{cid} 不在 _MIN_WALL_FLOOR（新 long／soak 案例要同 commit 釘下界）")
    out += [f"參數檔鍵 {k} 不是 long／soak 案例" for k in walls
            if src.case_meta(k).get("kind") not in ("long", "soak")]
    if head_params is not None:
        out += [f"_MIN_WALL_FLOOR[{k}]={v} 低於 git HEAD 版參數檔 {head_params[k]}（下界只准上調）"
                for k, v in floor.items() if k in head_params and v < head_params[k]]
    return out


def pass_debt_problems(root: Path = REPO) -> list[str]:
    """REQ-WP-84 棘輪：目前沒有 PASS 的 normal 條目 ⊆ `pass_debt`（只縮不增）。"""
    from . import coverage  # noqa: PLC0415

    debt = set(src.params(root).get("pass_debt", []))
    now = {x["entry"]["id"] for x in coverage.not_pass(root)}
    return [f"{i} 失去 PASS（或新增條目未 PASS）但不在 pass_debt（債只縮不增，重釘只准收尾單人窗口）"  # noqa: E501
            for i in sorted(now - debt)]
