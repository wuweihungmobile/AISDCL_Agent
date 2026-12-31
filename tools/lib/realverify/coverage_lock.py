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
    """(a) PRD §16.2 表列／✅ ID 清單／§16.6 ✅ 列、TCS-SessionSwitch 的 REQ-SS、
    TCS-QuotaWall 的 REQ-QW、TCS-SideEffectIsolation 的 REQ-SE、本檔 REQ-WP、PRD 的 R- 編號 ⊆ 母體。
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
    rids = src.prd_r_ids(root)
    if not rids:
        out.append("PRD R- 編號：解析不到任何條目（來源格式漂移？鎖不得靜默變空）")
    out += [f"PRD {r} 沒有母體列（母體 id 須等於它）" for r in rids if r not in ids]
    ss = src.tcs_req_ss(root)
    out += [f"TCS-SessionSwitch {r} 沒有母體列（任一條目的 prd 須含它）" for r in ss
            if not any(re.search(re.escape(r) + r"(?!\d)", p) for p in prds)]
    out += [f"TCS-WorkProgress {r} 沒有母體列" for r in src.tcs_req_wp(root) if r not in ids]
    for label, reqs in (("TCS-QuotaWall", src.tcs_req_qw(root)),
                        ("TCS-SideEffectIsolation", src.tcs_req_se(root))):
        if not reqs:
            out.append(f"{label}：解析不到任何 REQ（來源格式漂移？鎖不得靜默變空）")
        out += [f"{label} {r} 沒有母體列（任一條目的 prd 須含它）" for r in reqs
                if not any(re.search(re.escape(r) + r"(?!\d)", p) for p in prds)]
    return out


def case_demand_problems(root: Path = REPO) -> list[str]:
    """(i) `cases.json` 每個案例（`role` 為 `fixture`／`selftest` 者除外）至少被母體一個條目的 `e2e`
    要求；沒人要求的案例過期或失敗都不會出現在對照表上。"""  # noqa: E501
    known = src.cases_json(root)
    if not known:
        return ["cases.json 解析不到任何案例（格式漂移？鎖不得靜默變空）"]
    need = {c for e in src.population(root) for c in e.get("e2e", [])}
    return [f"案例 {c} 沒有任何母體條目要求（母體要有一列的 e2e 含它）"
            for c, v in sorted(known.items())
            if c not in need and src.case_role(v) not in ("fixture", "selftest")]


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


def fixture_problems(root: Path = REPO) -> list[str]:
    """REQ-WP-103 夾具鎖：(a) 夾具 id 不得出現在母體任何條目的 `e2e` 欄；(b) 夾具的 `refs` 必須為空。"""  # noqa: E501
    known = src.cases_json(root)
    out: list[str] = []
    for cid in src.fixture_ids(root):
        out += [f"夾具 {cid} 出現在母體條目 {e.get('id')} 的 e2e 欄（夾具不是任何 E2E 的載具，REQ-WP-103）"  # noqa: E501
                for e in src.population(root) if cid in e.get("e2e", [])]
        if known[cid].get("refs"):
            out.append(f"夾具 {cid} 的 refs 必須為空（現為 {list(known[cid]['refs'])}，REQ-WP-103）")  # noqa: E501
    return out


#: REQ-WP-111：標 long／soak 必須有的設計等待下限（秒）
MIN_DESIGNED_WAIT_SECONDS = 60
#: REQ-WP-111 之前就已宣告 `MIN_WALL_SECONDS`（真等待 185～1850 秒）、尚未補 `DESIGNED_WAIT_SECONDS` 的 long 案例；  # noqa: E501
#: 只縮不增（補宣告後必須自此移除，否則鎖紅）。待 PZ 評估是否併入 `coverage_params.json`。
DESIGNED_DECL_LEGACY = frozenset({"RV-PX02", "RV-PX03", "RV-PX06", "RV-PX16"})


def long_decl_problems(root: Path = REPO, meta_of=None) -> list[str]:
    """REQ-WP-111 長宣告鎖 (i)：①long／soak 案例須宣告 `DESIGNED_WAIT_SECONDS ≥ 60`，未宣告者只准住
    `min_wall_decl_debt`；②`min_wall_decl_debt` 內不得殘留已降為一般案例（非 long／soak）的案例（債只縮不增）。  # noqa: E501
    `meta_of`＝案例中繼資料查詢（預設 `coverage_sources.case_meta`；合成測試注入）。"""  # noqa: E501
    meta_of = meta_of or src.case_meta
    debt = set(src.params(root).get("min_wall_decl_debt", []))
    out: list[str] = []
    for cid in sorted(src.cases_json(root)):
        meta = meta_of(cid)
        if not meta or meta.get("kind") not in ("long", "soak"):
            continue
        designed = meta.get("designed")
        if designed is not None and cid in DESIGNED_DECL_LEGACY:
            out.append(f"{cid} 已宣告 DESIGNED_WAIT_SECONDS，請自 DESIGNED_DECL_LEGACY 移除（債只縮不增）")  # noqa: E501
        if designed is None:
            if cid not in debt and cid not in DESIGNED_DECL_LEGACY:
                out.append(f"{cid}（{meta['kind']}）未宣告 DESIGNED_WAIT_SECONDS，也不在 min_wall_decl_debt（REQ-WP-111）")  # noqa: E501
        elif designed < MIN_DESIGNED_WAIT_SECONDS:
            out.append(f"{cid}：DESIGNED_WAIT_SECONDS={designed} < {MIN_DESIGNED_WAIT_SECONDS}（沒有設計等待不得標 {meta['kind']}，REQ-WP-111）")  # noqa: E501
    for cid in sorted(debt):
        meta = meta_of(cid)
        if meta and meta.get("kind") not in ("long", "soak"):
            out.append(f"{cid} 已不是 long／soak，請自 min_wall_decl_debt 移除（債只縮不增，REQ-WP-111）")  # noqa: E501
    return out


def gap_problems(root: Path = REPO) -> list[str]:
    """已知未覆蓋清單（`uncovered_debt`）只縮不增：補了案例、或條目不在了，就要從清單拿掉，
    否則它會一直替之後的缺口打掩護。"""
    empty = {e["id"] for e in src.population(root)
             if e.get("class") == "normal" and not e.get("e2e")}
    return [f"{i} 已有案例或不在母體，請自 uncovered_debt 移除（只縮不增）"
            for i in src.params(root).get("uncovered_debt", []) if i not in empty]


#: 核對結論：full 全驗到、partial 主要行為驗到但缺細項、wrong 主要行為沒驗到、unaudited 還沒核對
LINK_VERDICTS = ("full", "partial", "wrong", "unaudited")
#: 核對紀錄的依據：外部稽核的 run 編號，或獨立 QA 的輪次
LINK_EVIDENCE = re.compile(r"\d{8}T\d{6}-[0-9a-f]{4}|QA 第[一二三四五六七八九十\d]+輪")


def link_problems(root: Path = REPO) -> list[str]:
    """REQ-WP-80 結構鎖：掛了案例的 `R-` 條目一定要有 `link_audit.json` 紀錄，紀錄核對的案例
    要等於母體目前的 `e2e`（換了案例就得重新核對）；判 `wrong` 的條目不得繼續掛案例。"""
    pop = {e.get("id"): e for e in src.population(root)}
    audit = src.link_audit(root)
    ids = [r.get("id") for r in audit]
    out = [f"link_audit.json 重複：{i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    out += [f"{i}：掛了案例卻沒有核對紀錄（link_audit.json）" for i, e in pop.items()
            if str(i).startswith("R-") and e.get("e2e") and i not in ids]
    for r in audit:
        i, verdict, e2e = r.get("id"), r.get("verdict"), pop.get(r.get("id"), {}).get("e2e", [])
        if i not in pop:
            out.append(f"{i}：link_audit.json 有紀錄，母體卻沒有這一條")
        if verdict not in LINK_VERDICTS:
            out.append(f"{i}：核對結論不合法（{verdict}）")
        if verdict == "wrong" and e2e:
            out.append(f"{i}：判 wrong（主要行為沒驗到）不得留著 e2e；清空並列入缺口，或重新核對")
        if verdict != "wrong" and e2e and sorted(r.get("cases", [])) != sorted(e2e):
            out.append(f"{i}：核對時掛的案例 {r.get('cases')} 與母體 e2e {e2e} 不同，要重新核對")
        if (verdict in ("partial", "wrong")) != bool(r.get("missing")):
            out.append(f"{i}：missing 只有、且一定要出現在 partial／wrong（現為 {verdict}）")
        if verdict != "unaudited" and not (r.get("by") and r.get("at")):
            out.append(f"{i}：核對紀錄缺 by／at")
        elif verdict != "unaudited" and not LINK_EVIDENCE.search(str(r["by"])):
            out.append(f"{i}：by 指不到依據（要含稽核 run 編號或 QA 第N輪）：{r['by']}")
    return out


def pass_debt_problems(root: Path = REPO) -> list[str]:
    """REQ-WP-84 棘輪：目前沒有 PASS 的 normal 條目 ⊆ `pass_debt`（只縮不增）。"""
    from . import coverage  # noqa: PLC0415

    par = src.params(root)
    debt = {*par.get("pass_debt", []), *par.get("uncovered_debt", [])}  # 沒有案例的當然沒有 PASS
    # 欠債鎖只看帳本：時效要 git 歷史，改一行產品碼就讓全表過期，不能拿來擋 CI
    now = {x["entry"]["id"] for x in coverage.not_pass(root, freshness=False)}
    return [f"{i} 失去 PASS（或新增條目未 PASS）但不在 pass_debt（債只縮不增，重釘只准收尾單人窗口）"  # noqa: E501
            for i in sorted(now - debt)]
