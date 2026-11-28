"""PRD 全功能 E2E 覆蓋率 CI 鎖（TCS-WorkProgress REQ-WP-80～85、99、100、102；零容忍）。

WHY：掌舵者要求 PRD 每個功能都有真 E2E，且「覆蓋」不能靠人工稽核維持（會漂移）。本檔把「新增 PRD／TCS
條目沒有母體列就紅」「母體指向不存在的案例就紅」「帳列判讀回到假綠就紅」「long／soak 的最短牆鐘被調低就紅」
全部變成可失敗的測試。真 repo 鎖（Locks）以 `RV_COVERAGE_ROOT`（預設 repo 根）為根，E2E-WP-51 以沙盒複本真跑；
合成測試（Synthetic）驗判準本身不會恆綠。
"""  # noqa: E501

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib.realverify import coverage, coverage_lock, coverage_sources, runner  # noqa: E402
from lib.realverify import coverage_ledger as cl  # noqa: E402

ROOT = Path(os.environ.get("RV_COVERAGE_ROOT") or Path(__file__).resolve().parents[2])
#: REQ-WP-99 棘輪下界：只准收尾單人窗口上調，不得下調（`test_floor_not_below_git_head` 再咬 git HEAD）。  # noqa: E501
_MIN_WALL_FLOOR = {"RV-PX02": 185, "RV-PX03": 185, "RV-PX16": 370, "RV-PX06": 1850,
                   "RV-KW8": 6000, "RV-KW9": 10800, "RV-SK1": 21600, "RV-SK2": 86400}


def _head_params() -> dict | None:
    """git HEAD 版 `min_wall_seconds`；讀不到（無 git／沙盒複本）回 None（只略過 (h)，不假裝比過）。"""  # noqa: E501
    try:
        p = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{coverage_sources.PARAMS_REL.as_posix()}"],  # noqa: E501
                           capture_output=True, text=True, encoding="utf-8", check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return None
    return json.loads(p.stdout).get("min_wall_seconds") if p.returncode == 0 else None


class Locks(unittest.TestCase):
    """真 repo（或 RV_COVERAGE_ROOT）的零容忍鎖。"""

    def test_a_every_source_entry_has_a_population_row(self):
        self.assertEqual(coverage_lock.source_problems(ROOT), [])

    def test_b_c_population_schema_and_whitelist(self):
        self.assertEqual([p for p in coverage.check_problems(ROOT) if "對照表" not in p], [])

    def test_d_coverage_check_is_green(self):
        self.assertEqual(coverage.check_problems(ROOT), [])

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
            self.assertEqual([k for k, v in _MIN_WALL_FLOOR.items() if k in head and v < head[k]], [])  # noqa: E501

    def test_pass_debt_ratchet(self):
        self.assertEqual(coverage_lock.pass_debt_problems(ROOT), [])

    def test_population_covers_exactly_the_whitelisted_exceptions(self):
        pop = coverage_sources.population(ROOT)
        self.assertEqual({e["id"] for e in pop if e["class"] != "normal"}, {"C02", "C14", "A53", "A54"})  # noqa: E501
        self.assertEqual(len(pop), 100 + len(coverage_sources.tcs_req_wp(ROOT)))


def _mini_root(tmp: Path, entries: list[dict], cases: dict, ledger: str = "", white: dict | None = None,  # noqa: E501
               debt: list[str] | None = None) -> Path:
    prot = tmp / "docs" / "06_quality" / "RealVerify_Protocol"
    prot.mkdir(parents=True)
    (prot / "prd_population.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    (prot / "cases.json").write_text(json.dumps({"cases": cases}), encoding="utf-8")
    (prot / "coverage_params.json").write_text(json.dumps({"whitelist": white or {}, "pass_debt": debt or []}),  # noqa: E501
                                               encoding="utf-8")
    (tmp / "docs" / "06_quality" / "RealVerify_Result_Ledger.md").write_text(ledger, encoding="utf-8")  # noqa: E501
    tcs = tmp / "docs" / "03_testing" / "contracts"
    tcs.mkdir(parents=True)
    (tcs / "TCS-WorkProgress-20261119.md").write_text("# stub\n", encoding="utf-8")
    return tmp


def _entry(i: str, e2e: list[str], cls: str = "normal") -> dict:
    return {"id": i, "prd": f"§{i}", "class": cls, "e2e": e2e, "why": "w"}


def _row(ts: str, sel: str, res: str, failed: str, secs: int, executed: str | None, ev: str = "-") -> str:  # noqa: E501
    tail = f" {executed} |" if executed is not None else ""
    return f"| {ts} | {sel} | {res} | 1 | {failed} | {ev} | {secs} |{tail}\n"


class Synthetic(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rvcov_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    # AT-WP-79 / MU-WP-25：PRD §16.6 新增一列、母體不動 ⇒ 鎖紅並指名該列
    def test_at79_new_prd_section_16_6_row_without_population_is_red(self):
        for rel in (coverage_sources.PRD_REL, coverage_sources.POPULATION_REL, coverage_sources.TCS_WP_REL):  # noqa: E501
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.tmp / rel)
        ss = ROOT / "docs" / "03_testing" / "contracts"
        for p in ss.glob(coverage_sources.TCS_SS_GLOB):
            shutil.copyfile(p, self.tmp / "docs" / "03_testing" / "contracts" / p.name)
        self.assertEqual(coverage_lock.source_problems(self.tmp), [])           # 對照組：複本本身一致  # noqa: E501
        prd = self.tmp / coverage_sources.PRD_REL
        lines = prd.read_text(encoding="utf-8").splitlines()
        at = next(i for i, ln in enumerate(lines) if ln.startswith("| 2026-10-14 |"))
        lines.insert(at + 1, "| 2026-12-31 | 新需求（測試用） | ✅ | 依據＝測試 |")
        prd.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(coverage_lock.source_problems(self.tmp), ["PRD §16.6 ✅ 列「§16.6 2026-12-31」沒有母體列（prd 座標不符）"])  # noqa: E501

    # AT-WP-80
    def test_at80_population_rules_name_the_entry(self):
        root = _mini_root(self.tmp, [_entry("X1", []), _entry("X2", ["RV-NOPE"]), _entry("X3", [], "human")],  # noqa: E501
                          {"RV-A": {"refs": []}})
        text = "\n".join(coverage.check_problems(root))
        self.assertIn("X1：normal 條目的 e2e 為空", text)
        self.assertIn("X2：e2e 的 RV-NOPE 不在 cases.json", text)
        self.assertIn("X3：非 normal（human）卻不在 coverage_params.json 白名單", text)

    # AT-WP-81（家族列的判讀）
    def test_at81_family_rows_do_not_count_for_old_format_and_failed_column_wins(self):
        led = (_row("2026-11-20T01:00:00Z", "family=F", "pass", "-", 5, None)                   # 舊格式家族列  # noqa: E501
               + _row("2026-11-20T02:00:00Z", "family=F", "pass", "-", 5, "RV-A,RV-B；略過：RV-L(long)")  # noqa: E501
               + _row("2026-11-20T03:00:00Z", "family=F", "fail", "RV-B", 5, "RV-A,RV-B"))
        rows = cl.parse_ledger(led)
        self.assertEqual(cl.judge("RV-A", rows[:1], {}, [])["result"], "none")
        self.assertEqual(cl.judge("RV-A", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-B", rows, {}, [])["result"], "fail")
        self.assertEqual(cl.judge("RV-L", rows, {}, [])["result"], "none")   # 略過者不受影響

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
            json.dumps({"whitelist": {}, "pass_debt": ["X1"]}), encoding="utf-8")
        self.assertEqual(coverage_lock.pass_debt_problems(root), [])

    # AT-WP-84
    def test_at84_require_pass_rc(self):
        ok = _row("2026-11-20T01:00:00Z", "RV-A", "pass", "-", 5, "RV-A")
        bad = ok + _row("2026-11-20T02:00:00Z", "RV-A", "fail", "RV-A", 5, "RV-A")
        r1 = _mini_root(self.tmp / "g", [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, ok)
        r2 = _mini_root(self.tmp / "b", [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}}, bad)
        with mock.patch("builtins.print"):
            self.assertEqual(coverage.main(write_=False, check=False, require_pass=True, root=r1), 0)  # noqa: E501
            self.assertEqual(coverage.main(write_=False, check=False, require_pass=True, root=r2), 1)  # noqa: E501

    # AT-WP-90
    def test_at90_new_and_old_format_judgement(self):
        led = (_row("2026-11-20T01:00:00Z", "RV-B", "pass", "-", 5, None)       # 舊列、選取＝單一案例 ⇒ 有效  # noqa: E501
               + _row("2026-11-20T02:00:00Z", "family=F", "pass", "-", 5, None)  # 舊列家族 ⇒ 不算
               + _row("2026-11-20T03:00:00Z", "family=F", "pass", "RV-C", 5, "RV-A,RV-C"))
        rows = cl.parse_ledger(led)
        self.assertEqual(cl.judge("RV-B", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-A", rows, {}, [])["result"], "pass")
        self.assertEqual(cl.judge("RV-C", rows, {}, [])["result"], "fail")

    # AT-WP-91
    def test_at91_wall_rules(self):
        floor = {"RV-PX02": 185}
        walls = json.loads((ROOT / coverage_sources.PARAMS_REL).read_text(encoding="utf-8"))
        walls["min_wall_seconds"]["RV-KW8"] = 1                      # (b) 與模組宣告不等、(d) 低於下界  # noqa: E501
        root = _mini_root(self.tmp, [], {})
        (root / coverage_sources.PARAMS_REL).write_text(json.dumps(walls), encoding="utf-8")
        out = "\n".join(coverage_lock.wall_problems(root, {**floor, "RV-KW8": 6000}, {"RV-KW8": 7000}))  # noqa: E501
        self.assertIn("RV-KW8：模組 MIN_WALL_SECONDS=6000≠參數檔 1", out)
        self.assertIn("RV-KW8：參數檔 1 < _MIN_WALL_FLOOR 6000", out)
        self.assertIn("低於 git HEAD 版參數檔", out)                  # (e)
        walls["min_wall_seconds"]["RV-L1"] = 5                       # (f) 非 long 案例的鍵
        (root / coverage_sources.PARAMS_REL).write_text(json.dumps(walls), encoding="utf-8")
        self.assertIn("RV-L1 不是 long／soak 案例", "\n".join(coverage_lock.wall_problems(root, floor)))  # noqa: E501
        meta = {"kind": "long", "min_wall": 100, "designed": 200, "asserts": ()}   # (c) <0.9×DESIGNED  # noqa: E501
        with mock.patch.object(coverage_sources, "case_meta", return_value=meta), \
                mock.patch("lib.realverify.cases.discover", return_value={"RV-X": None}):
            self.assertIn("< 0.9×DESIGNED_WAIT_SECONDS", "\n".join(coverage_lock.wall_problems(root, {"RV-X": 1})))  # noqa: E501

    def test_at91_g_runtime_waits_below_designed_fail(self):
        meta = {"kind": "long", "min_wall": 100, "designed": 200, "asserts": ()}
        self.assertIn("waited_short", cl.runtime_problem("RV-X", ["waits_seconds=150（[150]）"], meta, {"RV-X": 100}))  # noqa: E501
        self.assertEqual(cl.runtime_problem("RV-X", ["waits_seconds=200（[200]）"], meta, {"RV-X": 100}), "")  # noqa: E501
        self.assertIn("min_wall_mismatch", cl.runtime_problem("RV-X", ["waits_seconds=200"], meta, {"RV-X": 7}))  # noqa: E501

    # AT-WP-92
    def test_at92_long_pass_needs_oir_reconciliation(self):
        meta = {"kind": "long", "min_wall": 100, "asserts": ()}
        ts = "2026-11-20T04:00:00Z"
        rows = cl.parse_ledger(_row(ts, "RV-L", "pass", "-", 150, "RV-L"))
        ev = f"docs/06_quality/RealVerify_Result_Ledger.md {ts} RV-L"

        def oir(start: str, att: str, evid: str = ev) -> list[dict]:
            return [{"ev": "start", "id": "OI-1", "drive_seq": 1, "ts": start},
                    {"ev": "attempt", "id": "OI-1", "result": "pass", "drive_seq": 1, "ts": att, "evidence": evid}]  # noqa: E501
        self.assertEqual(cl.judge("RV-L", rows, meta, [])["result"], "fail")                       # (a)  # noqa: E501
        self.assertEqual(cl.judge("RV-L", rows, meta, oir("2026-11-20T03:59:30Z", "2026-11-20T04:00:00Z"))["result"],  # noqa: E501
                         "fail")                                                                    # (b) 跨度 30<100  # noqa: E501
        self.assertEqual(cl.judge("RV-L", rows, meta, oir("2026-11-20T03:59:00Z", "2026-11-20T04:00:00Z"))["result"],  # noqa: E501
                         "fail")                                                                    # (c) start 晚於 ts−秒數  # noqa: E501
        self.assertEqual(cl.judge("RV-L", rows, meta, oir("2026-11-20T03:57:00Z", "2026-11-20T04:00:00Z"))["result"],  # noqa: E501
                         "pass")                                                                    # (d)  # noqa: E501
        obs = {"kind": "observe", "min_wall": 0, "due": "2026-11-21", "asserts": ()}
        self.assertEqual(cl.judge("RV-L", rows, obs, oir("2026-11-20T03:57:00Z", "2026-11-20T04:00:00Z"))["result"],  # noqa: E501
                         "fail")                                                                    # (e) 早於 due  # noqa: E501

    # AT-WP-93
    def test_at93_missing_or_empty_assert_key_fails(self):
        meta = {"kind": "normal", "asserts": ("k1", "k2")}
        self.assertEqual(cl.runtime_problem("RV-X", ["k1=1"], meta, None), "assert_missing:k2")
        self.assertEqual(cl.runtime_problem("RV-X", ["k1=1", "k2="], meta, None), "assert_missing:k2")  # noqa: E501
        self.assertEqual(cl.runtime_problem("RV-X", ["k1=1", "k2=2"], meta, None), "")
        rows = cl.parse_ledger(_row("2026-11-20T01:00:00Z", "RV-X", "pass", "-", 1, "RV-X", "k1=1"))
        self.assertIn("缺斷言鍵 k2", cl.judge("RV-X", rows, meta, [])["reason"])    # 帳列證據欄也要含全部鍵  # noqa: E501

    def test_at93_runner_turns_pass_without_key_into_fail(self):
        fake = mock.Mock(id="RV-X")
        with mock.patch.object(coverage_sources, "case_meta", return_value={"kind": "normal", "asserts": ("k",)}):  # noqa: E501
            self.assertEqual(runner._runtime_problem(fake, []), "assert_missing:k")
            self.assertEqual(runner._runtime_problem(fake, ["k=v"]), "")

    # AT-WP-94（附錄 ⇔ 宣告）
    def test_at94_appendix_mismatch_is_named(self):
        rows = {"A01": {"case": "RV-PX01", "coord": "§4.1.1-T5", "carriers": frozenset("PE"),
                        "asserts": frozenset({"t5_get_once", "ttl_cached", "zzz_extra"})}}
        with mock.patch.object(coverage_sources, "appendix_rows", return_value=rows):
            out = "\n".join(coverage_lock.appendix_problems(ROOT))
        self.assertIn("A01／RV-PX01：ASSERTS 缺 ['zzz_extra']", out)
        self.assertIn("多 ['token_absent']", out)
        rows["A01"]["case"] = "RV-NONE"
        with mock.patch.object(coverage_sources, "appendix_rows", return_value=rows):
            self.assertIn("A01 的案例 RV-NONE 不在案例登記", "\n".join(coverage_lock.appendix_problems(ROOT)))  # noqa: E501

    # AT-WP-95
    def test_at95_ledger_append_regenerates_table_or_says_why(self):
        from lib.realverify import ledger  # noqa: PLC0415

        root = _mini_root(self.tmp, [_entry("X1", ["RV-A"])], {"RV-A": {"refs": []}})
        lp = root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
        ledger.append_row("RV-A", "pass", 1, [], ["k=v"], 5.0, lp, executed=["RV-A"])
        self.assertEqual(coverage.check_problems(root), [])                          # (a) 追加後立即一致  # noqa: E501
        row = lp.read_text(encoding="utf-8").strip().splitlines()[-1]
        self.assertTrue(row.endswith("| RV-A |"), row)
        (root / coverage_sources.POPULATION_REL).unlink()                            # (b) 母體不存在  # noqa: E501
        with mock.patch("sys.stderr") as err:
            ledger.append_row("RV-A", "pass", 1, [], [], 5.0, lp, executed=["RV-A"])
        self.assertIn("coverage=failed", "".join(c.args[0] for c in err.write.call_args_list))
        self.assertEqual(len(lp.read_text(encoding="utf-8").strip().splitlines()), 2)  # 帳列仍寫入


if __name__ == "__main__":
    unittest.main()
