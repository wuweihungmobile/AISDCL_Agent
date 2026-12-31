"""PRD 全功能 E2E 覆蓋率 CI 鎖（TCS-WorkProgress REQ-WP-80～85、99、100、102；零容忍）。

WHY：掌舵者要求 PRD 每個功能都有真 E2E，且「覆蓋」不能靠人工稽核維持（會漂移）。
本檔把「新增 PRD／TCS 條目沒有母體列就紅」「母體指向不存在的案例就紅」
「帳列判讀回到假綠就紅」「long／soak 的最短牆鐘被調低就紅」全部變成可失敗的測試。
真 repo 鎖（Locks）以 `RV_COVERAGE_ROOT`（預設 repo 根）為根，
E2E-WP-51 以沙盒複本真跑；合成測試（Synthetic）驗判準本身不會恆綠。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import rv_coverage_ledger as cl  # noqa: E402
from lib.realverify import coverage, coverage_lock, coverage_sources, runner  # noqa: E402

ROOT = Path(os.environ.get("RV_COVERAGE_ROOT") or Path(__file__).resolve().parents[2])
#: REQ-WP-99 棘輪下界：只准收尾單人窗口上調，不得下調
#: （`test_h_floor_not_below_git_head` 再咬 git HEAD）。
_MIN_WALL_FLOOR = {
    "RV-PX02": 185,
    "RV-PX03": 185,
    "RV-PX16": 370,
    "RV-PX06": 1850,
    "RV-KW8": 6000,
    "RV-KW9": 10800,
    "RV-SK1": 21600,
    "RV-SK2": 86400,
    "RV-PX26": 270,
    "RV-PX27": 270,
    "RV-QW06": 1320,
    "RV-QW07": 1080,
    "RV-QW08": 420,
    "RV-QW37": 480,
    "RV-QW38": 480,
    "RV-QW12": 780,
    "RV-QW13": 720,
    "RV-QW14": 1080,
    "RV-QW15": 720,
    "RV-QW17": 180,
    "RV-QW22": 1800,
    "RV-QW23": 840,
    "RV-QW24": 14400,
    "RV-QW30": 2000,
}

#: 2026-12-31 普查時還沒有案例的條目。已驗過的條目不得把案例清空、改塞進未覆蓋清單來變綠；
#: 真的查出新缺口要加名字時，在同一個提交寫明是哪一次稽核查到的。
_UNCOVERED_CENSUS = frozenset({
    "R-4.1.5-2", "R-4.1.6-3", "R-4.1.6-6", "R-4.1.6-7", "R-4.1.6-8", "R-4.1.7-1", "R-4.1.7-2",
    "R-4.1.7-5", "R-4.1.7-6", "R-4.1.7-7", "R-4.5.6-1", "R-4.5.6-3", "R-4.5.6-4", "R-4.5.6-5",
    "R-4.5.8-1", "R-4.5.8-3", "R-4.5.9-2", "R-4.5.9-3", "R-4.5.10-2", "R-4.5.10-3", "R-4.5.11-1",
    "R-4.5.12-1", "R-4.5.12-3", "R-4.5.12-4", "R-4.5.12-5", "R-4.5.13-2", "R-4.5.14-8",
    "R-4.5.14-14", "R-4.5.14-16", "R-4.5.14-17", "R-4.5.14-18", "R-4.5.14-19", "R-4.5.14-20",
    "R-4.5.14-21", "R-4.5.14-22", "R-4.5.14-25", "R-4.5.14-27", "R-4.5.14-29", "R-4.5.14-35",
    "R-4.5.14-36", "R-4.5.14-38", "R-4.5.14-40", "R-4.5.14-42", "R-4.5.14-43", "R-4.5.15-5",
    "R-4.8-12", "R-4.8-20", "R-4.8-28",
    # 2026-12-31 逐條核對（link_audit.json 判 wrong）查出的缺口
    "R-4.1.7-3", "R-4.5.8-2", "R-4.5.12-2", "R-4.5.13-5", "R-4.8-13", "R-4.8-14",
    "R-4.8-15", "R-4.8-16", "R-4.8-17", "R-4.8-18", "R-4.8-19", "R-4.8-21",
    "R-4.8-22", "R-4.8-23", "R-4.8-25", "R-4.8-26", "R-4.8-27", "R-4.8-29",
    "R-4.8-30", "R-4.5.16-5", "R-6.2-3",
    "R-4.5.14-1", "R-4.5.14-2", "R-4.5.14-3", "R-4.5.14-5", "R-4.5.14-6",
    "R-4.5.14-9", "R-4.5.14-10", "R-4.5.14-11", "R-4.5.14-24", "R-4.5.14-31",
    "R-4.5.14-34", "R-4.5.14-37", "R-4.5.14-41", "R-4.5.16-1", "R-4.5.16-2",
    "R-4.5.16-3", "R-4.5.16-4", "R-6.2-2",
    # 2026-12-31 QA 第四輪改判 wrong
    "R-4.1.5-1", "R-4.1.6-1", "R-4.1.6-4", "R-4.1.6-5", "R-4.5.6-6", "R-4.8-3", "R-4.5.14-39",
})

#: 導入核對紀錄時還沒核對到的條目（2026-12-31）。只縮不增：新掛的案例要核對過才能進來。
_UNAUDITED_CENSUS = frozenset({
    "R-4.5.9-4", "R-4.5.10-1", "R-4.5.10-4", "R-4.5.11-2", "R-4.5.11-3",
    "R-4.5.11-4", "R-4.5.11-5", "R-4.5.11-6", "R-4.5.17-1", "R-4.5.17-3",
    "R-4.5.17-4", "R-4.5.17-5", "R-4.5.17-7", "R-4.5.17-8", "R-4.5.17-9",
    "R-4.8-1", "R-4.8-2", "R-4.8-4", "R-4.8-5", "R-4.8-6",
    "R-4.8-7", "R-4.8-8", "R-4.8-9", "R-4.8-10", "R-4.8-11",
    # QA 第二輪抽驗沒有逐條覆核；第四輪抽 3 條全有缺，整批退回待核對
    "R-4.1.7-4", "R-4.5.6-2", "R-4.5.7-2", "R-4.5.7-3", "R-4.5.13-3",
    "R-4.5.14-13", "R-4.5.15-3", "R-4.5.17-2", "R-4.5.17-6",
})


def _head_params() -> dict | None:
    """git HEAD 版 `min_wall_seconds`；
    讀不到（無 git／沙盒複本）回 None（只略過 (h)，不假裝比過）。"""
    try:
        p = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"HEAD:{coverage_sources.PARAMS_REL.as_posix()}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return None
    return json.loads(p.stdout).get("min_wall_seconds") if p.returncode == 0 else None


class Locks(unittest.TestCase):
    """真 repo（或 RV_COVERAGE_ROOT）的零容忍鎖。"""

    def test_a_every_source_entry_has_a_population_row(self):
        self.assertEqual(coverage_lock.source_problems(ROOT), [])

    def test_i_every_registered_case_is_demanded_by_an_entry(self):
        self.assertEqual(coverage_lock.case_demand_problems(ROOT), [])

    def test_b_c_population_schema_and_whitelist(self):
        self.assertEqual([p for p in coverage.check_problems(ROOT) if "對照表" not in p], [])

    def test_d_coverage_check_is_green(self):
        self.assertEqual(coverage.lock_problems(ROOT), [])

    def test_e_redirected_cases_carry_the_entry_coordinate(self):
        self.assertEqual(coverage_lock.redirect_problems(ROOT), [])

    def test_f_case_declarations_equal_appendix(self):
        self.assertEqual(coverage_lock.appendix_problems(ROOT), [])
        self.assertEqual(coverage_lock.decl_debt_problems(ROOT), [])

    def test_g_min_wall_declared_and_ratcheted(self):
        self.assertEqual(coverage_lock.wall_problems(ROOT, _MIN_WALL_FLOOR, _head_params()), [])

    def test_h_floor_not_below_git_head(self):
        head = _head_params()
        if head is not None:
            self.assertEqual(
                [k for k, v in _MIN_WALL_FLOOR.items() if k in head and v < head[k]], []
            )

    def test_known_gaps_only_shrink(self):
        """補了案例卻沒從清單拿掉，清單就會替之後的缺口打掩護；清單外的空條目則一定要紅。"""
        pop = [{"id": i, "class": "normal", "prd": "x", "why": "x", "e2e": e}
               for i, e in (("R-1", []), ("R-2", ["RV-L1"]), ("R-3", []))]
        with mock.patch.object(coverage_sources, "population", return_value=pop), \
                mock.patch.object(coverage_sources, "params",
                                  return_value={"uncovered_debt": ["R-1", "R-2", "R-9"]}):
            left = [p.split()[0] for p in coverage_lock.gap_problems(ROOT)]
            empty = [p for p in coverage.check_problems(ROOT) if "e2e 為空" in p]
        self.assertEqual(left, ["R-2", "R-9"])
        self.assertEqual([p.split("：")[0] for p in empty], ["R-3"])

    def test_known_gaps_stay_inside_the_census(self):
        """清單只准變小：把驗過的條目清空案例再塞進來，或新需求直接塞清單，都要紅。"""
        gaps = coverage_sources.params(ROOT).get("uncovered_debt", [])
        self.assertEqual(sorted(set(gaps) - _UNCOVERED_CENSUS), [])

    def test_unaudited_links_only_shrink(self):
        now = {r["id"] for r in coverage_sources.link_audit(ROOT) if r["verdict"] == "unaudited"}
        self.assertEqual(sorted(now - _UNAUDITED_CENSUS), [])

    def test_pass_debt_ratchet(self):
        self.assertEqual(coverage_lock.pass_debt_problems(ROOT), [])

    def test_population_covers_exactly_the_whitelisted_exceptions(self):
        pop = coverage_sources.population(ROOT)
        self.assertEqual(
            {e["id"] for e in pop if e["class"] != "normal"},
            {"C02", "C14", "A53", "A54", "E2E-AS-15", "E2E-AS-17", "E2E-SUP-02", "E2E-SUP-03",
             # PRD 明文作廢或被後面的條文取代；R-4.5.14-12 是做事紀律，沒有產品行為可驗
             "R-4.5.13-7", "R-4.5.14-12", "R-4.5.14-15", "R-4.5.14-23", "R-4.5.14-26",
             "R-4.5.14-28", "R-4.5.14-30", "R-4.5.14-32", "R-6.2-1"}
        )
        # 固定來源（SA 矩陣 100 條、三份 TCS 的 REQ、PRD 的 R- 編號）之外的列，
        # 只准是為了要求某個案例而立的（e2e 不得為空）
        matrix = {e["id"] for e in pop if re.fullmatch(r"[ABCD]\d\d[a-z]?", e["id"])}
        self.assertEqual(len(matrix), 100)
        fixed = matrix | {
            *coverage_sources.tcs_req_wp(ROOT), *coverage_sources.tcs_req_qw(ROOT),
            *coverage_sources.tcs_req_se(ROOT), *coverage_sources.prd_r_ids(ROOT),
        }
        ids = [e["id"] for e in pop]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(fixed, set(ids))
        self.assertEqual([e["id"] for e in pop if e["id"] not in fixed and not e["e2e"]], [])


def _mini_root(
    tmp: Path,
    entries: list[dict],
    cases: dict,
    ledger: str = "",
    white: dict | None = None,
    debt: list[str] | None = None,
) -> Path:
    prot = tmp / "docs" / "06_quality" / "RealVerify_Protocol"
    prot.mkdir(parents=True)
    (prot / "prd_population.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    (prot / "cases.json").write_text(json.dumps({"cases": cases}), encoding="utf-8")
    (prot / "coverage_params.json").write_text(
        json.dumps({"whitelist": white or {}, "pass_debt": debt or []}), encoding="utf-8"
    )
    (tmp / "docs" / "06_quality" / "RealVerify_Result_Ledger.md").write_text(
        ledger, encoding="utf-8"
    )
    tcs = tmp / "docs" / "03_testing" / "contracts"
    tcs.mkdir(parents=True)
    (tcs / "TCS-WorkProgress-20261119.md").write_text("# stub\n", encoding="utf-8")
    return tmp


def _entry(i: str, e2e: list[str], cls: str = "normal") -> dict:
    return {"id": i, "prd": f"§{i}", "class": cls, "e2e": e2e, "why": "w"}


def _row(
    ts: str, sel: str, res: str, failed: str, secs: int, executed: str | None, ev: str = "-"
) -> str:
    """executed=None＝凍結舊 7 欄格式（無封印）；
    否則 8 欄＋第 9 欄封印（與 ledger.append_row 同一支 seal_of）。"""
    cells = [ts, sel, res, "1", failed, ev, str(secs)]
    if executed is None:
        return "| " + " | ".join(cells) + " |\n"
    cells.append(executed)
    return "| " + " | ".join(cells) + f" | {cl.seal_of(cells)} |\n"


def _driver_chain(start: str, att: str, evid: str, item: str = "OI-1") -> list[dict]:
    """drive(帶 credential)→start(帶 pid／proc_start)→attempt，`by` 皆 `driver:`（REQ-WP-106）"""
    who = {"by": "driver:t", "id": item}
    return [
        {"ev": "drive", "seq": 1, "credential": "c", **who},
        {"ev": "start", "drive_seq": 1, "ts": start, "pid": 1, "proc_start": "T", **who},
        {"ev": "attempt", "result": "pass", "drive_seq": 1, "ts": att, "evidence": evid, **who},
    ]


def _parse(text: str, legacy_rows: int = 0) -> list:
    """解析帳本；前 `legacy_rows` 列視為凍結舊格式（以其整段摘要豁免封印）。"""
    lines = [ln for ln in text.splitlines() if ln.startswith("| 20")]
    legacy = (
        {"rows": legacy_rows, "sha256": cl.legacy_digest(lines[:legacy_rows])}
        if legacy_rows
        else None
    )
    return cl.parse_ledger(text, legacy)


class Synthetic(unittest.TestCase):
    """合成帳本／母體：受測模組 tools/lib/rv_coverage_ledger.py、
    coverage_lock.py、coverage.py、ledger.py。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rvcov_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    # AT-WP-79 / MU-WP-25：PRD §16.6 新增一列、母體不動 ⇒ 鎖紅並指名該列
    def test_at79_new_prd_section_16_6_row_without_population_is_red(self):
        for rel in (
            coverage_sources.PRD_REL,
            coverage_sources.POPULATION_REL,
            coverage_sources.TCS_WP_REL,
        ):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.tmp / rel)
        ss = ROOT / "docs" / "03_testing" / "contracts"
        for glob in (coverage_sources.TCS_SS_GLOB, coverage_sources.TCS_QW_GLOB,
                     coverage_sources.TCS_SE_GLOB):
            for p in ss.glob(glob):
                shutil.copyfile(p, self.tmp / "docs" / "03_testing" / "contracts" / p.name)
        self.assertEqual(coverage_lock.source_problems(self.tmp), [])  # 對照組：複本本身一致
        prd = self.tmp / coverage_sources.PRD_REL
        lines = prd.read_text(encoding="utf-8").splitlines()
        at = next(i for i, ln in enumerate(lines) if ln.startswith("| 2026-10-14 |"))
        lines.insert(at + 1, "| 2026-12-31 | 新需求（測試用） | ✅ | 依據＝測試 |")
        prd.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(
            coverage_lock.source_problems(self.tmp),
            ["PRD §16.6 ✅ 列「§16.6 2026-12-31」沒有母體列（prd 座標不符）"],
        )

    # OI-20261217-002（TCS-QuotaWall §9.4 判準 b）：母體缺 REQ-QW／REQ-SE 列 ⇒ 鎖紅並指名
    def test_qw_se_population_rows_are_locked_to_their_tcs(self):
        qw, se = coverage_sources.tcs_req_qw(ROOT), coverage_sources.tcs_req_se(ROOT)
        self.assertGreater(len(qw), 0)
        self.assertGreater(len(se), 0)
        pop = coverage_sources.population(ROOT)
        for pfx, reqs in (("REQ-QW-", qw), ("REQ-SE-", se)):
            self.assertEqual(sorted(e["id"] for e in pop if e["id"].startswith(pfx)), sorted(reqs))
        for rel in (coverage_sources.PRD_REL, coverage_sources.TCS_WP_REL):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.tmp / rel)
        cdir = self.tmp / "docs" / "03_testing" / "contracts"
        for glob in (coverage_sources.TCS_SS_GLOB, coverage_sources.TCS_QW_GLOB,
                     coverage_sources.TCS_SE_GLOB):
            for p in (ROOT / "docs" / "03_testing" / "contracts").glob(glob):
                shutil.copyfile(p, cdir / p.name)
        pop_path = self.tmp / coverage_sources.POPULATION_REL
        pop_path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads((ROOT / coverage_sources.POPULATION_REL).read_text(encoding="utf-8"))
        full = list(data["entries"])
        pop_path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(coverage_lock.source_problems(self.tmp), [])  # 對照組
        for victim in (qw[0], se[-1]):  # 突變：拿掉收編的一列
            data["entries"] = [e for e in full if e["id"] != victim]
            pop_path.write_text(json.dumps(data), encoding="utf-8")
            got = coverage_lock.source_problems(self.tmp)
            self.assertEqual(len(got), 1, got)
            self.assertIn(victim, got[0])

    # OI-20261217-005：PRD 的每個 R- 編號都要有母體列；解析不到任何一個也要紅
    def test_every_prd_r_id_needs_a_population_row(self):
        for rel in (coverage_sources.PRD_REL, coverage_sources.POPULATION_REL,
                    coverage_sources.TCS_WP_REL):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.tmp / rel)
        for glob in (coverage_sources.TCS_SS_GLOB, coverage_sources.TCS_QW_GLOB,
                     coverage_sources.TCS_SE_GLOB):
            for p in (ROOT / "docs" / "03_testing" / "contracts").glob(glob):
                shutil.copyfile(p, self.tmp / "docs" / "03_testing" / "contracts" / p.name)
        self.assertEqual(coverage_lock.source_problems(self.tmp), [])  # 對照組
        pop_path = self.tmp / coverage_sources.POPULATION_REL
        data = json.loads(pop_path.read_text(encoding="utf-8"))
        victim = coverage_sources.prd_r_ids(ROOT)[-1]
        data["entries"] = [e for e in data["entries"] if e["id"] != victim]
        pop_path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(coverage_lock.source_problems(self.tmp),
                         [f"PRD {victim} 沒有母體列（母體 id 須等於它）"])
        prd = self.tmp / coverage_sources.PRD_REL
        prd.write_text(prd.read_text(encoding="utf-8").replace("R-", "Q-"), encoding="utf-8")
        self.assertIn("PRD R- 編號：解析不到任何條目（來源格式漂移？鎖不得靜默變空）",
                      coverage_lock.source_problems(self.tmp))

    # OI-20261217-005：已登記案例沒有任何條目要求 ⇒ 紅並指名；夾具除外
    def test_every_case_needs_an_entry_that_demands_it(self):
        cases = {"RV-A": {"refs": []}, "RV-B": {"refs": []},
                 "RV-FIX": {"refs": [], "role": "fixture"}}
        root = _mini_root(self.tmp / "ok", [_entry("X1", ["RV-A", "RV-B"])], cases)
        self.assertEqual(coverage_lock.case_demand_problems(root), [])
        root = _mini_root(self.tmp / "drop", [_entry("X1", ["RV-A"])], cases)
        self.assertEqual(coverage_lock.case_demand_problems(root),
                         ["案例 RV-B 沒有任何母體條目要求（母體要有一列的 e2e 含它）"])
        root = _mini_root(self.tmp / "empty", [], {})
        self.assertIn("解析不到任何案例", coverage_lock.case_demand_problems(root)[0])

    # AT-WP-80
    def test_at80_population_rules_name_the_entry(self):
        root = _mini_root(
            self.tmp,
            [_entry("X1", []), _entry("X2", ["RV-NOPE"]), _entry("X3", [], "human")],
            {"RV-A": {"refs": []}},
        )
        text = "\n".join(coverage.check_problems(root))
        self.assertIn("X1：normal 條目的 e2e 為空", text)
        self.assertIn("X2：e2e 的 RV-NOPE 不在 cases.json", text)
        self.assertIn("X3：非 normal（human）卻不在 coverage_params.json 白名單", text)

    # AT-WP-81（家族列的判讀）
    def test_at81_family_rows_do_not_count_for_old_format_and_failed_column_wins(self):
        led = (
            _row("2026-11-20T01:00:00Z", "family=F", "pass", "-", 5, None)  # 舊格式家族列
            + _row(
                "2026-11-20T02:00:00Z", "family=F", "pass", "-", 5, "RV-A,RV-B；略過：RV-L(long)"
            )
            + _row("2026-11-20T03:00:00Z", "family=F", "fail", "RV-B", 5, "RV-A,RV-B")
        )
        rows = _parse(led, 1)
        self.assertEqual(cl.judge("RV-A", rows[:1], {}, [])["result"], "none")
        self.assertEqual(cl.judge("RV-A", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-B", rows, {}, [])["result"], "fail")
        self.assertEqual(cl.judge("RV-L", rows, {}, [])["result"], "none")  # 略過者不受影響

    def test_at81_long_pass_below_min_wall_and_observe_before_due_do_not_count(self):
        rows = cl.parse_ledger(_row("2026-11-20T01:00:00Z", "RV-L", "pass", "-", 50, "RV-L"))
        meta = {"kind": "long", "min_wall": 100, "asserts": ()}
        self.assertIn("秒數", cl.judge("RV-L", rows, meta, [])["reason"])
        obs = {"kind": "observe", "due": "2026-12-02", "min_wall": 0, "asserts": ()}
        self.assertIn("due", cl.judge("RV-L", rows, obs, [])["reason"])

    # AT-WP-82
    def test_at82_write_is_byte_identical_and_hand_edit_fails_check(self):
        led = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A")
        root = _mini_root(self.tmp, [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, led)
        p = coverage.write(root)
        first = p.read_bytes()
        coverage.write(root)
        self.assertEqual(first, p.read_bytes())
        self.assertEqual(coverage.check_problems(root), [])
        p.write_text(p.read_text(encoding="utf-8").replace("PASS", "PASs", 1), encoding="utf-8")
        self.assertTrue(any("對照表不是最新" in x for x in coverage.check_problems(root)))

    # AT-WP-83
    def test_at83_pass_debt_only_shrinks(self):
        root = _mini_root(self.tmp, [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, "")
        self.assertTrue(any("X1" in x for x in coverage_lock.pass_debt_problems(root)))
        (root / coverage_sources.PARAMS_REL).write_text(
            json.dumps({"whitelist": {}, "pass_debt": ["X1"]}), encoding="utf-8"
        )
        self.assertEqual(coverage_lock.pass_debt_problems(root), [])

    # AT-WP-84
    def test_at84_require_pass_rc(self):
        ok = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A")
        bad = ok + _row("2026-11-20T02:00:00Z", "RV-A", "fail", "RV-A", 5, "RV-A")
        r1 = _mini_root(self.tmp / "g", [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, ok)
        r2 = _mini_root(self.tmp / "b", [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, bad)
        with mock.patch("builtins.print"):
            self.assertEqual(
                coverage.main(write_=False, check=False, require_pass=True, root=r1), 0
            )
            self.assertEqual(
                coverage.main(write_=False, check=False, require_pass=True, root=r2), 1
            )

    # AT-WP-90
    def test_at90_new_and_old_format_judgement(self):
        led = (
            _row(
                "2026-11-20T01:00:00Z", "RV-B", "pass", "-", 5, None
            )  # 舊列、選取＝單一案例 ⇒ 有效
            + _row("2026-11-20T02:00:00Z", "family=F", "pass", "-", 5, None)  # 舊列家族 ⇒ 不算
            + _row("2026-11-20T03:00:00Z", "family=F", "pass", "RV-C", 5, "RV-A,RV-C")
        )
        rows = _parse(led, 2)
        self.assertEqual(cl.judge("RV-B", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-A", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-C", rows, {}, [])["result"], "fail")

    # AT-WP-91
    def test_at91_wall_rules(self):
        floor = {"RV-PX02": 185}
        walls = json.loads((ROOT / coverage_sources.PARAMS_REL).read_text(encoding="utf-8"))
        walls["min_wall_seconds"]["RV-KW8"] = 1  # (b) 與模組宣告不等、(d) 低於下界
        root = _mini_root(self.tmp, [], {})
        (root / coverage_sources.PARAMS_REL).write_text(json.dumps(walls), encoding="utf-8")
        out = "\n".join(
            coverage_lock.wall_problems(root, {**floor, "RV-KW8": 6000}, {"RV-KW8": 7000})
        )
        self.assertIn("RV-KW8：模組 MIN_WALL_SECONDS=6000≠參數檔 1", out)
        self.assertIn("RV-KW8：參數檔 1 < _MIN_WALL_FLOOR 6000", out)
        self.assertIn("低於 git HEAD 版參數檔", out)  # (e)
        walls["min_wall_seconds"]["RV-L1"] = 5  # (f) 非 long 案例的鍵
        (root / coverage_sources.PARAMS_REL).write_text(json.dumps(walls), encoding="utf-8")
        self.assertIn(
            "RV-L1 不是 long／soak 案例", "\n".join(coverage_lock.wall_problems(root, floor))
        )
        meta = {
            "kind": "long",
            "min_wall": 100,
            "designed": 200,
            "asserts": (),
        }  # (c) <0.9×DESIGNED
        with (
            mock.patch.object(coverage_sources, "case_meta", return_value=meta),
            mock.patch("lib.realverify.cases.discover", return_value={"RV-X": None}),
        ):
            self.assertIn(
                "< 0.9×DESIGNED_WAIT_SECONDS",
                "\n".join(coverage_lock.wall_problems(root, {"RV-X": 1})),
            )

    def test_at91_g_runtime_waits_below_designed_fail(self):
        meta = {"kind": "long", "min_wall": 100, "designed": 200, "asserts": ()}
        self.assertIn(
            "waited_short",
            cl.runtime_problem("RV-X", ["waits_seconds=150（[150]）"], meta, {"RV-X": 100}),
        )
        self.assertEqual(
            cl.runtime_problem("RV-X", ["waits_seconds=200（[200]）"], meta, {"RV-X": 100}), ""
        )
        self.assertIn(
            "min_wall_mismatch",
            cl.runtime_problem("RV-X", ["waits_seconds=200"], meta, {"RV-X": 7}),
        )

    # AT-WP-92
    def test_at92_long_pass_needs_oir_reconciliation(self):
        meta = {"kind": "long", "min_wall": 100, "asserts": ()}
        ts = "2026-11-20T04:00:00Z"
        rows = cl.parse_ledger(_row(ts, "RV-L", "pass", "-", 150, "RV-L"))
        ev = f"docs/06_quality/RealVerify_Result_Ledger.md {ts} RV-L"

        def oir(start: str, att: str, evid: str = ev) -> list[dict]:
            return _driver_chain(start, att, evid)

        self.assertEqual(cl.judge("RV-L", rows, meta, [])["result"], "fail")  # (a)
        self.assertEqual(
            cl.judge("RV-L", rows, meta, oir("2026-11-20T03:59:30Z", "2026-11-20T04:00:00Z"))[
                "result"
            ],
            "fail",
        )  # (b) 跨度 30<100
        self.assertEqual(
            cl.judge("RV-L", rows, meta, oir("2026-11-20T03:59:00Z", "2026-11-20T04:00:00Z"))[
                "result"
            ],
            "fail",
        )  # (c) start 晚於 ts−秒數
        self.assertEqual(
            cl.judge("RV-L", rows, meta, oir("2026-11-20T03:57:00Z", "2026-11-20T04:00:00Z"))[
                "result"
            ],
            "pass",
        )  # (d)
        obs = {"kind": "observe", "min_wall": 0, "due": "2026-11-21", "asserts": ()}
        self.assertEqual(
            cl.judge("RV-L", rows, obs, oir("2026-11-20T03:57:00Z", "2026-11-20T04:00:00Z"))[
                "result"
            ],
            "fail",
        )  # (e) 早於 due

    # AT-WP-93
    def test_at93_missing_or_empty_assert_key_fails(self):
        meta = {"kind": "normal", "asserts": ("k1", "k2")}
        self.assertEqual(cl.runtime_problem("RV-X", ["k1=1"], meta, None), "assert_missing:k2")
        self.assertEqual(
            cl.runtime_problem("RV-X", ["k1=1", "k2="], meta, None), "assert_missing:k2"
        )
        self.assertEqual(cl.runtime_problem("RV-X", ["k1=1", "k2=2"], meta, None), "")
        rows = cl.parse_ledger(_row("2026-11-20T01:00:00Z", "RV-X", "pass", "-", 1, "RV-X", "k1=1"))
        self.assertIn(
            "缺斷言鍵 k2", cl.judge("RV-X", rows, meta, [])["reason"]
        )  # 帳列證據欄也要含全部鍵

    def test_at93_runner_turns_pass_without_key_into_fail(self):
        fake = mock.Mock(id="RV-X")
        with mock.patch.object(
            coverage_sources, "case_meta", return_value={"kind": "normal", "asserts": ("k",)}
        ):
            self.assertEqual(runner._runtime_problem(fake, []), "assert_missing:k")
            self.assertEqual(runner._runtime_problem(fake, ["k=v"]), "")

    # AT-WP-94（附錄 ⇔ 宣告）
    def test_at94_appendix_mismatch_is_named(self):
        rows = {
            "A01": {
                "case": "RV-PX01",
                "coord": "§4.1.1-T5",
                "carriers": frozenset("PE"),
                "asserts": frozenset({"t5_get_once", "ttl_cached", "zzz_extra"}),
            }
        }
        with mock.patch.object(coverage_sources, "appendix_rows", return_value=rows):
            out = "\n".join(coverage_lock.appendix_problems(ROOT))
        self.assertIn("A01／RV-PX01：ASSERTS 缺 ['zzz_extra']", out)
        self.assertIn("多 ['token_absent']", out)
        rows["A01"]["case"] = "RV-NONE"
        with mock.patch.object(coverage_sources, "appendix_rows", return_value=rows):
            self.assertIn(
                "A01 的案例 RV-NONE 不在案例登記", "\n".join(coverage_lock.appendix_problems(ROOT))
            )

    # AT-WP-95
    def test_at95_ledger_append_regenerates_table_or_says_why(self):
        from lib.realverify import ledger  # noqa: PLC0415

        root = _mini_root(self.tmp, [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}})
        lp = root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
        ledger.append_row("RV-A", "pass", 1, [], ["k=v"], 5.0, lp, executed=["RV-A"])
        self.assertEqual(coverage.check_problems(root), [coverage.QUICK_PROBLEM])  # (a) 只差時效
        row = lp.read_text(encoding="utf-8").strip().splitlines()[-1]
        self.assertIn(f"| RV-A | {cl.seal_of(row.strip('|').split('|')[:8])} |", row)
        (root / coverage_sources.POPULATION_REL).unlink()  # (b) 母體不存在
        with mock.patch("sys.stderr") as err:
            ledger.append_row("RV-A", "pass", 1, [], [], 5.0, lp, executed=["RV-A"])
        self.assertIn("coverage=failed", "".join(c.args[0] for c in err.write.call_args_list))
        self.assertEqual(len(lp.read_text(encoding="utf-8").strip().splitlines()), 2)  # 帳列仍寫入

    # QA P3-1：帳列證據欄的斷言鍵——精確鍵＋非空值（舊碼用子字串，`k2=` 空值與 `xk2=…` 都會過）
    def test_p3_1_judge_assert_keys_are_exact_and_nonempty(self):
        meta = {"kind": "normal", "asserts": ("k1", "k2")}

        def verdict(evidence: str) -> dict:
            return cl.judge(
                "RV-X",
                _parse(_row("2026-11-20T01:00:00Z", "RV-X", "pass", "-", 1, "RV-X", evidence)),
                meta,
                [],
            )

        self.assertIn("缺斷言鍵 k2", verdict("k1=1; k2=")["reason"])  # 空值
        self.assertIn("缺斷言鍵 k2", verdict("k1=1; xk2=5")["reason"])  # 別的鍵的尾巴
        self.assertIn("缺斷言鍵 k2", verdict("k1=1; note k2=5")["reason"])  # 鍵前綴字不是鍵本身
        self.assertEqual(verdict("k1=1; k2=2")["result"], "pass")

    # QA P3-2：judge 端自己重驗 waits_seconds（舊碼只在 runtime 擋；手寫／舊執行器的 long 列會過）
    def test_p3_2_judge_rechecks_waits_seconds_against_designed(self):
        meta = {"kind": "long", "min_wall": 100, "designed": 200, "asserts": ()}
        ts = "2026-11-20T04:00:00Z"
        oir = _driver_chain(
            "2026-11-20T03:55:00Z", ts, f"docs/06_quality/RealVerify_Result_Ledger.md {ts} RV-L"
        )

        def verdict(evidence: str) -> dict:
            return cl.judge(
                "RV-L", _parse(_row(ts, "RV-L", "pass", "-", 150, "RV-L", evidence)), meta, oir
            )

        self.assertIn("waited_short", verdict("waits_seconds=150")["reason"])
        self.assertIn("waited_short", verdict("note=1")["reason"])  # 缺 waits_seconds
        self.assertEqual(verdict("waits_seconds=200（[200]）")["result"], "pass")  # OIR 對帳亦符

    # QA P3-3：帳列封印——手寫列、改過的列不計入；append_row 產的列計入；凍結前綴被改紅
    def test_p3_3_hand_written_rows_never_count_and_sealed_rows_do(self):
        from lib.realverify import ledger  # noqa: PLC0415

        meta = {"kind": "normal", "asserts": ()}
        forged8 = (
            _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A").rsplit(" | ", 1)[0]
            + " |\n"
        )  # 8 欄無封印
        forged7 = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, None)  # 舊 7 欄手寫
        badseal = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A").replace(
            "pass", "fail", 1
        )
        flipped = badseal.replace("fail", "pass", 1).replace(
            "| 5 |", "| 6 |", 1
        )  # 改動欄位、封印沿用
        for text in (forged8, forged7, flipped):
            self.assertEqual(cl.judge("RV-A", _parse(text), meta, [])["result"], "none", text)
        lp = self.tmp / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
        lp.parent.mkdir(parents=True)
        ledger.append_row("RV-A", "pass", 1, [], ["k=v"], 5.0, lp, executed=["RV-A"])
        rows = _parse(lp.read_text(encoding="utf-8"))
        self.assertEqual(cl.judge("RV-A", rows, meta, [])["result"], "pass")  # 真產物計入
        legacy = _row("2026-11-19T01:00:00Z", "RV-B", "pass", "-", 5, None)
        lines = [legacy.rstrip("\n")]
        root = _mini_root(self.tmp / "m", [], {}, legacy)
        par = root / coverage_sources.PARAMS_REL
        par.write_text(
            json.dumps({"ledger_legacy": {"rows": 1, "sha256": cl.legacy_digest(lines)}}),
            encoding="utf-8",
        )
        self.assertEqual(cl.ledger_problems(root), [])
        self.assertEqual(
            cl.judge("RV-B", cl.load_rows(root), meta, [])["result"], "pass"
        )  # 凍結前綴吻合 ⇒ 計入
        (root / cl.LEDGER_REL).write_text(
            legacy.replace("| 5 |", "| 9 |"), encoding="utf-8"
        )  # 改前綴
        self.assertTrue(any("凍結舊格式" in p for p in cl.ledger_problems(root)))
        self.assertEqual(cl.judge("RV-B", cl.load_rows(root), meta, [])["result"], "none")


def _meta_of(table: dict):
    return lambda cid: table.get(cid, {})


class LinkAudit(unittest.TestCase):
    """需求與案例的對應要有逐條核對紀錄（REQ-WP-80；`link_audit.json`，OI-20261217-005）。"""

    GREEN_ROW = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rvlink_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _root(self, e2e, record=None):
        cases = {"RV-A": {"refs": []}, "RV-B": {"refs": []}}
        root = _mini_root(self.tmp, [_entry("R-9.1-1", e2e)], cases, self.GREEN_ROW)
        if record is not None:
            full = {"id": "R-9.1-1", "cases": ["RV-A"], "by": "QA 第1輪", "at": "2026-12-31",
                    "missing": [], **record}
            (root / coverage_sources.PROTOCOL / "link_audit.json").write_text(
                json.dumps({"entries": [full]}), encoding="utf-8")
        coverage.write(root)
        return root

    def _table(self, root):
        return (root / coverage_sources.TABLE_REL).read_text(encoding="utf-8")

    def _require_pass(self, root):
        with mock.patch("builtins.print"):
            return coverage.main(write_=False, check=False, require_pass=True, root=root)

    def test_link_new_r_entry_without_audit_record_is_red(self):
        bad = coverage.check_problems(self._root(["RV-A"]))
        self.assertTrue(any("R-9.1-1" in p and "沒有核對紀錄" in p for p in bad), bad)

    def test_link_audit_by_must_point_to_evidence(self):
        """`by` 要指得到依據（外部稽核 run 編號或 QA 輪次），隨便填字不算核對過。"""
        bad = coverage.check_problems(self._root(["RV-A"], {"verdict": "full", "by": "看過了"}))
        self.assertTrue(any("R-9.1-1" in p and "依據" in p for p in bad), bad)
        for by in ("稽核 20261231T100756-90f2", "QA 第四輪獨立審查"):
            self.tmp = Path(tempfile.mkdtemp(prefix="rvlinkby_"))
            self.addCleanup(shutil.rmtree, self.tmp, True)
            root = self._root(["RV-A"], {"verdict": "full", "by": by})
            self.assertEqual(coverage.check_problems(root), [], by)

    def test_link_changed_cases_need_a_new_audit(self):
        bad = coverage.check_problems(self._root(["RV-B"], {"verdict": "full"}))
        self.assertTrue(any("R-9.1-1" in p and "重新核對" in p for p in bad), bad)

    def test_link_unaudited_never_shows_pass(self):
        root = self._root(["RV-A"], {"verdict": "unaudited"})
        table = self._table(root)
        self.assertIn("| 待核對 |", table)
        self.assertIn("｜PASS 0｜細項待補 0 條 0 點｜待核對 1", table)
        self.assertEqual(coverage.check_problems(root), [])
        self.assertEqual(self._require_pass(root), 1)
        # PASS 債只管案例有沒有過：待核對不必塞進 pass_debt
        self.assertEqual(coverage_lock.pass_debt_problems(root), [])

    def test_link_partial_shows_how_many_details_are_missing(self):
        root = self._root(["RV-A"], {"verdict": "partial", "missing": ["甲", "乙"]})
        table = self._table(root)
        self.assertIn("| PASS（細項缺 2） |", table)
        self.assertIn("｜PASS 1｜細項待補 1 條 2 點｜待核對 0", table)
        self.assertEqual(self._require_pass(root), 0)
        self.assertEqual(coverage.unmark("| 證據過期（細項缺 2） |"), "| PASS（細項缺 2） |")

    def test_link_wrong_verdict_cannot_keep_cases(self):
        root = self._root(["RV-A"], {"verdict": "wrong", "missing": ["主要行為沒驗"]})
        bad = coverage.check_problems(root)
        self.assertTrue(any("R-9.1-1" in p and "wrong" in p for p in bad), bad)
        self.assertNotIn("| PASS |", self._table(root))


class FixtureRolesAndLongDecl(unittest.TestCase):
    """AT-WP-96／97／105（REQ-WP-103／104／111）：夾具角色鎖、外層案例母體、long 宣告鎖。
    受測模組 tools/lib/realverify/coverage_lock.py、coverage_sources.py、coverage.py。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rvcov96_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _root(self, entries, cases, debt=None):
        self.n = getattr(self, "n", 0) + 1
        root = _mini_root(self.tmp / f"r{self.n}", entries, cases)
        par = root / coverage_sources.PARAMS_REL
        params = {"whitelist": {}, "pass_debt": [], "min_wall_decl_debt": debt or []}
        par.write_text(json.dumps(params), encoding="utf-8")
        return root

    def test_at96_a_fixture_in_population_is_red_and_named(self):
        root = self._root([_entry("X1", ["RV-FIX"])], {"RV-FIX": {"refs": [], "role": "fixture"}})
        bad = coverage.check_problems(root)
        self.assertTrue(any("夾具 RV-FIX" in p and "X1" in p for p in bad), bad)

    def test_at96_b_fixture_with_refs_is_red_and_named(self):
        root = self._root([], {"RV-FIX": {"refs": ["E2E-WP-04"], "role": "fixture"}})
        bad = coverage.check_problems(root)
        self.assertTrue(any("夾具 RV-FIX 的 refs 必須為空" in p for p in bad), bad)

    def test_at96_c_d_clean_fixture_and_legacy_case_are_green(self):
        root = self._root(
            [_entry("X1", ["RV-OLD"])],
            {"RV-FIX": {"refs": [], "role": "fixture"}, "RV-OLD": {"refs": ["E2E-WP-01"]}},
        )
        self.assertEqual(coverage_lock.fixture_problems(root), [])
        self.assertEqual([p for p in coverage.check_problems(root) if "夾具" in p], [])

    def test_at96_e_sources_read_role_and_default_is_plain_case(self):
        root = self._root(
            [], {"RV-FIX": {"refs": [], "role": "fixture"}, "RV-OLD": {"refs": ["E2E-WP-01"]}})
        self.assertEqual(coverage_sources.fixture_ids(root), ["RV-FIX"])
        cases = coverage_sources.cases_json(root)
        self.assertEqual(coverage_sources.case_role(cases["RV-FIX"]), "fixture")
        self.assertEqual(coverage_sources.case_role(cases["RV-OLD"]), "case")

    def test_at97_outer_cases_replace_the_fixture_in_population(self):
        pop = {e["id"]: e for e in coverage_sources.population(ROOT)}
        want = {
            "REQ-WP-03": ["RV-WP03", "RV-WP46"],
            "REQ-WP-05": ["RV-WP04", "RV-WP33"],
            "REQ-WP-08": ["RV-WP03", "RV-WP46"],
            "REQ-WP-15": ["RV-WP04", "RV-WP21"],
            "REQ-WP-64": ["RV-WP32", "RV-WP33"],
        }
        for rid, ids in want.items():
            self.assertEqual(sorted(pop[rid]["e2e"]), sorted(ids), rid)
            self.assertNotIn("RV-OI1", pop[rid]["e2e"], rid)
        cases = coverage_sources.cases_json(ROOT)
        pairs = (("RV-WP04", "E2E-WP-04"), ("RV-WP46", "E2E-WP-46"), ("RV-WP33", "E2E-WP-33"))
        for cid, tag in pairs:
            self.assertIn(tag, cases[cid]["refs"], cid)
        self.assertEqual(coverage_lock.pass_debt_problems(ROOT), [])  # now ⊆ debt：改指不新增債

    def test_at105_a_long_without_designed_wait_and_not_in_debt_is_red(self):
        root = self._root([], {"RV-L": {"refs": []}})
        meta = _meta_of({"RV-L": {"kind": "long", "designed": None}})
        got = coverage_lock.long_decl_problems(root, meta)
        self.assertTrue(any("RV-L" in p and "未宣告 DESIGNED_WAIT_SECONDS" in p for p in got))
        root2 = self._root([], {"RV-L": {"refs": []}}, debt=["RV-L"])
        self.assertEqual(coverage_lock.long_decl_problems(root2, meta), [])  # 住債表者不紅

    def test_at105_b_designed_wait_30_is_red(self):
        root = self._root([], {"RV-L": {"refs": []}})
        meta = _meta_of({"RV-L": {"kind": "long", "designed": 30}})
        bad = coverage_lock.long_decl_problems(root, meta)
        self.assertTrue(any("RV-L" in p and "DESIGNED_WAIT_SECONDS=30" in p for p in bad), bad)

    def test_at105_c_debt_cannot_keep_a_case_downgraded_to_normal(self):
        root = self._root([], {"RV-N": {"refs": []}}, debt=["RV-N"])
        meta = _meta_of({"RV-N": {"kind": "normal", "designed": None}})
        bad = coverage_lock.long_decl_problems(root, meta)
        self.assertTrue(any("RV-N" in p and "min_wall_decl_debt" in p for p in bad), bad)

    def test_at105_d_wake_cases_declare_designed_wait_and_px49_is_normal(self):
        for cid, wall in (("RV-PX26", 270), ("RV-PX27", 270)):
            meta = coverage_sources.case_meta(cid)
            got = (meta["kind"], meta["designed"], meta["min_wall"])
            self.assertEqual(got, ("long", 300, wall), cid)
        self.assertEqual(coverage_sources.case_meta("RV-PX49")["kind"], "normal")

    def test_at105_e_population_never_names_the_fixture(self):
        for e in coverage_sources.population(ROOT):
            for fid in coverage_sources.fixture_ids(ROOT):
                self.assertNotIn(fid, e.get("e2e", []), e["id"])
        self.assertIn("RV-OI1", coverage_sources.fixture_ids(ROOT))


class DriverCoverageHook(unittest.TestCase):
    """AT-WP-95 (c)(d)：驅動器（`tools/lib/openitems/driver_run.py::_coverage`）第 7 步重產對照表；
    受測模組另含 `tools/lib/realverify/coverage.py`（產物）與 `tools/lib/realverify/ledger.py`。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rvcov95_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_at95c_driver_coverage_write_reflects_the_attempt(self):
        """(c) `run-driver` 寫 `attempt(pass)` 後跑的 `coverage --write`：
        產物由 not-PASS 變 PASS（long 案例的 OIR 對帳成立）。"""
        from lib.openitems import driver_run  # noqa: PLC0415

        ts = "2026-11-20T04:00:00Z"
        led = _row(ts, "RV-L", "pass", "-", 150, "RV-L", "waits_seconds=200（[200]）")
        root = _mini_root(self.tmp, [_entry("X1", ["RV-L"])], {"RV-L": {"refs": []}}, led)
        oir = root / cl.OIR_REL
        calls: list[tuple] = []

        def in_process(argv, timeout_s, env, cwd):
            calls.append((argv[-2:], timeout_s, Path(cwd)))
            return coverage.main(write_=True, check=False, require_pass=False, root=Path(cwd)), ""

        meta = {"kind": "long", "min_wall": 100, "designed": 200, "asserts": ()}
        with (
            mock.patch.object(coverage_sources, "case_meta", return_value=meta),
            mock.patch("builtins.print"),
        ):
            deps = driver_run.Deps(run=in_process)
            self.assertEqual(driver_run._coverage(root, deps), "ok")
            self.assertIn(
                "| 未PASS |", (root / coverage_sources.TABLE_REL).read_text(encoding="utf-8")
            )  # 尚無 attempt
            ev = f"docs/06_quality/RealVerify_Result_Ledger.md {ts} RV-L"
            oir.write_text(
                "\n".join(
                    json.dumps(e)
                    for e in _driver_chain("2026-11-20T03:55:00Z", ts, ev)
                )
                + "\n",
                encoding="utf-8",
            )
            self.assertEqual(driver_run._coverage(root, deps), "ok")
        self.assertIn(
            "| PASS |", (root / coverage_sources.TABLE_REL).read_text(encoding="utf-8")
        )  # 產物反映該 attempt
        self.assertEqual(
            calls[-1], (["coverage", "--write"], driver_run.COVERAGE_TIMEOUT_SECONDS, root)
        )
        self.assertEqual(driver_run.COVERAGE_TIMEOUT_SECONDS, 60)

    def test_at95d_real_child_timeout_is_failed_not_exception(self):
        """(d) 真子行程逾時（`drive.console_run` 殺整棵樹回 124）⇒ `_coverage` 回 `failed`、
        不拋例外、判決行 tag 由呼叫端加。"""
        from lib.openitems import drive, driver_run  # noqa: PLC0415

        seen: list[float] = []

        def hang(argv, timeout_s, env, cwd):
            seen.append(timeout_s)
            return drive.console_run(
                [sys.executable, "-c", "import time; time.sleep(600)"],
                1,
                dict(os.environ),
                Path(cwd),
            )

        t0 = time.monotonic()
        self.assertEqual(driver_run._coverage(self.tmp, driver_run.Deps(run=hang)), "failed")
        self.assertEqual(seen, [driver_run.COVERAGE_TIMEOUT_SECONDS])  # 驅動器傳的就是 60 秒上限
        self.assertLess(time.monotonic() - t0, 300)  # 時限即被測行為：砍掉／等滿 600 秒


if __name__ == "__main__":
    unittest.main()
