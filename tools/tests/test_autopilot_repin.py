"""自動重釘（APD §3.2 步驟 4；REQ-AP-MG-01 AC-MG-01g `repin_blocked`）。

受測模組：`tools/lib/autopilot/repin.py`（改寫 `tools/lib/skip_tag_policy.py` 兩張表與
c1c2 逐檔表）。
意圖（Rule 9）：下限只准上修、普查照實測、淨額非 0 絕不偽造核准（回 problems）；
還原任一修法對應 AT 轉紅（MU-RP-1 下限降級、MU-RP-2 淨額不擋；實打皆轉紅）。
E2E：真 `git clone` 本 repo、植一個含 `self.skipTest` 的新測試檔，真跑 `--print-guard-lines`
與真掃描探針，驗證 clone 內長出重釘提交且被改的值與重量一致。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
from lib.autopilot import repin as rp  # noqa: E402

_GENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t.example",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t.example",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}
_POLICY = (
    "_TREE_FILE_FLOORS = {\n"
    '    "tools/tests": 100,\n'
    '    "other": 50,\n'
    "}\n"
    "_SITE_CLASS_CENSUS = {\n"
    '    "tools/tests": {\n'
    '        "runtime-skipTest": 3,\n'
    '        "unclassified": 0,\n'
    "    },\n"
    '    "other": {\n'
    '        "runtime-skipTest": 1,\n'
    "    },\n"
    "}\n"
)
_TABLE = '_FROZEN_GUARD_LINES: dict[str, int] = {\n    "a.py": 1,\n    "b.py": 2,\n}\n'


def _tmp(case: unittest.TestCase) -> Path:
    d = Path(tempfile.mkdtemp(prefix="ap_repin_"))
    case.addCleanup(shutil.rmtree, d, True)
    return d


def _mini_clone(case: unittest.TestCase) -> Path:
    c = _tmp(case)
    (c / "tools" / "lib").mkdir(parents=True)
    (c / "tools" / "tests").mkdir(parents=True)
    (c / rp.SKIP_POLICY).write_text(_POLICY, encoding="utf-8")
    (c / rp.C1C2).write_text("X = 1\n" + _TABLE + "Y = 2\n", encoding="utf-8")
    env = {**os.environ, **_GENV}
    for a in (("init", "-q"), ("add", "-A"), ("commit", "-q", "-m", "i")):
        subprocess.run(["git", "-C", str(c), *a], check=True, env=env, capture_output=True)
    return c


def _commits(c: Path) -> int:
    r = subprocess.run(
        ["git", "-C", str(c), "rev-list", "--count", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **_GENV},
    )
    return int(r.stdout.strip())


def _lines_with(path: Path, needle: str) -> list[str]:
    """逐行判定（不拿整份檔案當 haystack）：含 needle 的行；空清單＝該字樣不在檔內。"""
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if needle in ln]


class ApplyTest(unittest.TestCase):
    def test_floor_only_raises(self) -> None:
        """AC：下限只上修（`int(實測×0.8)`）；實測縮面時不降下限（縮面要紅、不被吞掉）。MU-RP-1。"""
        c = _mini_clone(self)
        changed, _ = rp.apply_skip(c, {"files": {"tools/tests": 200, "other": 10}, "census": {}})
        src = (c / rp.SKIP_POLICY).read_text(encoding="utf-8")
        self.assertIn('"tools/tests": 160,', src)
        self.assertIn('"other": 50,', src)  # 10×0.8=8 < 50：不降
        self.assertEqual(changed, ["_TREE_FILE_FLOORS[tools/tests] 100→160"])

    def test_census_only_tightens_inside_own_tree_block(self) -> None:
        """縮小（實測 < 上限）可自動套；別棵樹同名格不受影響。"""
        c = _mini_clone(self)
        data = {"files": {}, "census": {"tools/tests": {"runtime-skipTest": 2, "unclassified": 0}}}
        changed, missing = rp.apply_skip(c, data)
        src = (c / rp.SKIP_POLICY).read_text(encoding="utf-8")
        self.assertIn('"runtime-skipTest": 2,', src)
        self.assertIn('"other": {\n        "runtime-skipTest": 1,', src)
        self.assertEqual(changed, ["_SITE_CLASS_CENSUS[tools/tests][runtime-skipTest]→2"])
        self.assertEqual(missing, [])

    def test_census_growth_is_blocked_never_written(self) -> None:
        """APD §3.2 步 4：任何上升都不寫、列入擋清單。MU-RP-2：改回自動寫 ⇒ 本測必紅。"""
        c = _mini_clone(self)
        before = (c / rp.SKIP_POLICY).read_text(encoding="utf-8")
        data = {"census": {"tools/tests": {"runtime-skipTest": 99}}}
        changed, missing = rp.apply_skip(c, data)
        self.assertEqual(changed, [])
        self.assertEqual(len(missing), 1)
        self.assertIn("上限", missing[0])
        self.assertEqual((c / rp.SKIP_POLICY).read_text(encoding="utf-8"), before)

    def test_unclassified_nonzero_is_blocked(self) -> None:
        c = _mini_clone(self)
        before = (c / rp.SKIP_POLICY).read_text(encoding="utf-8")
        changed, missing = rp.apply_skip(c, {"census": {"tools/tests": {"unclassified": 3}}})
        self.assertEqual(changed, [])
        self.assertTrue(any("unclassified" in m for m in missing))
        self.assertEqual((c / rp.SKIP_POLICY).read_text(encoding="utf-8"), before)

    def test_unknown_census_cell_is_reported_not_invented(self) -> None:
        c = _mini_clone(self)
        _, missing = rp.apply_skip(c, {"census": {"tools/tests": {"brand-new-class": 2}}})
        self.assertEqual(len(missing), 1)
        self.assertEqual([], _lines_with(c / rp.SKIP_POLICY, "brand-new-class"))

    def test_latest_tree_keyed_by_variable_is_found_and_tightened(self) -> None:
        """DEF-200-673：LATEST 樹在表裡以變數為鍵（非字串字面）；舊 regex 只認 `"…": {`，
        於是任何 merge 都 repin_blocked。MU-RP-3：`_key_pat` 退回只認字面 ⇒ 本測必紅。"""
        c = _mini_clone(self)
        latest = "AISDLC_SDD/AISDLC_SDD_v9.99/tools/fsm_runtime/tests"
        p = c / rp.SKIP_POLICY
        p.write_text(
            p.read_text(encoding="utf-8")
            .replace('"other": 50,', f'"other": 50,\n    {rp.LATEST_KEY_NAME}: 70,')
            .replace(
                '    "other": {\n',
                f'    {rp.LATEST_KEY_NAME}: {{   # 註解\n'
                '        "windows-only": 2,\n        "unclassified": 0,\n    },\n'
                '    "other": {\n',
            ),
            encoding="utf-8",
        )
        data = {
            "latest_tree": latest,
            "files": {latest: 200},
            "census": {latest: {"windows-only": 1, "unclassified": 0}},
        }
        changed, missing = rp.apply_skip(c, data)
        src = p.read_text(encoding="utf-8")
        self.assertEqual(missing, [])
        self.assertIn(f"{rp.LATEST_KEY_NAME}: 160,", src)
        self.assertIn('"windows-only": 1,', src)
        self.assertEqual(len(changed), 2, changed)
        # 沒有 latest_tree 線索時，變數鍵的格不得被當成已知（不猜）
        _, missing2 = rp.apply_skip(c, {**data, "latest_tree": None})
        self.assertTrue(missing2, "無 latest 線索卻認得變數鍵＝regex 過寬")

    def test_guard_table_block_replaced_surgically(self) -> None:
        c = _mini_clone(self)
        new = (
            "_FROZEN_GUARD_LINES: dict[str, int] = {\n"
            '    "a.py": 1,\n    "b.py": 9,\n    "c.py": 3,\n}\n'
        )
        self.assertTrue(rp.apply_guard_table(c, new))
        src = (c / rp.C1C2).read_text(encoding="utf-8")
        self.assertTrue(src.startswith("X = 1\n") and src.endswith("Y = 2\n"))
        self.assertIn('"c.py": 3', src)
        self.assertFalse(rp.apply_guard_table(c, new))  # 冪等


class RepinTest(unittest.TestCase):
    def _patch(self, data, table):
        return (
            mock.patch.object(rp, "measure", return_value=data),
            mock.patch.object(rp, "guard_table", return_value=table),
        )

    def test_net_zero_applies_and_commits(self) -> None:
        c = _mini_clone(self)
        block = '_FROZEN_GUARD_LINES: dict[str, int] = {\n    "a.py": 2,\n    "b.py": 1,\n}\n'
        a, b = self._patch({"files": {"tools/tests": 200}, "census": {}}, (0, 2, block, 0))
        with a, b:
            problems = rp.repin(c, {})
        self.assertEqual(problems, [])
        self.assertEqual(_commits(c), 2)

    def test_nonzero_net_never_forges_the_log_chain(self) -> None:
        """MU-RP-2：淨額 ≠ 0 ⇒ 回 problems 並列出未涵蓋的鎖與 WHY（merge ⇒ repin_blocked）。"""
        c = _mini_clone(self)
        block = '_FROZEN_GUARD_LINES: dict[str, int] = {\n    "a.py": 50,\n    "b.py": 2,\n}\n'
        a, b = self._patch({"files": {}, "census": {}}, (49, 1, block, 0))
        with a, b:
            problems = rp.repin(c, {})
        self.assertTrue(any("+49" in p for p in problems))
        self.assertGreaterEqual(sum("未涵蓋" in p for p in problems), len(rp.UNSUPPORTED))
        self.assertEqual([], _lines_with(c / rp.C1C2, "_GUARD_LINES_REPIN_LOG"))

    def test_nothing_to_pin_makes_no_commit(self) -> None:
        """沒有任何可套值 ⇒ 不產空提交（git 自己也拒絕空提交，所以「永遠提交」是等價突變）。"""
        c = _mini_clone(self)
        a, b = self._patch({"files": {"tools/tests": 100}, "census": {}}, (0, 0, "", 0))
        with a, b:
            self.assertEqual(rp.repin(c, {}), [])
        self.assertEqual(_commits(c), 1)

    def test_failed_measurement_is_loud(self) -> None:
        c = _mini_clone(self)
        a, b = self._patch({}, (0, 0, "", 0))
        with a, b:
            self.assertTrue(any("實測失敗" in p for p in rp.repin(c, {})))

    def test_guard_lines_tool_failure_is_loud(self) -> None:
        c = _mini_clone(self)
        a, b = self._patch({"files": {}, "census": {}}, (0, 0, "", 2))
        with a, b:
            self.assertTrue(any("rc=2" in p for p in rp.repin(c, {})))


class RealCloneE2ETest(unittest.TestCase):
    """真 `git clone` 本 repo＋真探針＋真 `--print-guard-lines`（TCS 自動重釘 E2E）。"""

    def test_planted_skip_site_is_repinned_and_committed(self) -> None:
        tmp = _tmp(self)
        clone = tmp / "c"
        env = {**os.environ, **_GENV}
        r = subprocess.run(
            ["git", "clone", "-q", "--no-hardlinks", str(_REPO), str(clone)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        # 若本 worktree 還有未提交修改，clone 看不到——測試只依賴 HEAD 內容，自洽即可
        before = rp.measure(clone, env)
        self.assertTrue(before and "tools/tests" in before["files"], before)
        # DEF-200-673：LATEST 樹在表內的鍵是變數，每格都必須讀得到（讀不到＝任何 merge 都 blocked）
        latest = before["latest_tree"]
        self.assertIn(latest, before["census"])
        src = (clone / rp.SKIP_POLICY).read_text(encoding="utf-8")
        for key in before["census"][latest]:
            self.assertIsNotNone(rp._read_dict_value(src, latest, key, latest), key)
        self.assertIsNotNone(re.search(rf"^    {rp._key_pat(latest, latest)}: \d+,", src, re.M))
        sample =clone / "tools" / "tests" / "test_zz_repin_sample.py"
        sample.write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n"
            "    def test_x(self) -> None:\n        self.skipTest('sample')\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["git", "-C", str(clone), "add", "-A"], env=env, check=True, capture_output=True
        )
        subprocess.run(
            ["git", "-C", str(clone), "commit", "-q", "-m", "plant"],
            env=env,
            check=True,
            capture_output=True,
        )
        after = rp.measure(clone, env)
        self.assertEqual(
            after["census"]["tools/tests"]["runtime-skipTest"],
            before["census"]["tools/tests"]["runtime-skipTest"] + 1,
        )
        n0 = _commits(clone)
        problems = rp.repin(clone, env)
        self.assertEqual(_commits(clone), n0 + 1, "逐檔表重釘必須落成 clone 內的提交")
        want = after["census"]["tools/tests"]["runtime-skipTest"]
        # 新增 skip 站點＝census 上升：不得被自動寫進棘輪，必須擋下並列出
        self.assertEqual([], _lines_with(clone / rp.SKIP_POLICY, f'"runtime-skipTest": {want},'))
        self.assertTrue(any("高於上限" in p for p in problems), problems)
        table = (clone / rp.C1C2).read_text(encoding="utf-8")
        self.assertIn('"test_zz_repin_sample.py"', table)  # 逐檔表長出新檔
        self.assertTrue(any("淨額" in p for p in problems), problems)  # 新檔行數 ⇒ 淨額 ≠ 0 ⇒ 擋


if __name__ == "__main__":
    unittest.main()
