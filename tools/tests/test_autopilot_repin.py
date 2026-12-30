"""合入自動記帳（APD §3.2 步驟 4；REQ-AP-MG-01 AC-MG-01g `repin_blocked`；ADR-XPLAT-019）。

受測模組：`tools/lib/autopilot/repin.py`（改寫 `MIN_TESTS`／檔數下限／普查表／ONBOARDING §7）與
`tools/lib/autopilot/testdelta.py`（收集測試名、比類別支數、找交代、組紀錄訊息）。
意圖（Rule 9）：下限只准上修、普查照實測；測試類別變少而沒交代 ⇒ 擋下且點名，不靜默改數字。
E2E：真 `git clone` 本 repo、植一個含 `self.skipTest` 的新測試檔，真跑探針與收集。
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
from lib.autopilot import testdelta as td  # noqa: E402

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
#: 迷你 repo 的假 ONBOARDING 產生器：把當下的 MIN_TESTS 抄進 ONBOARDING.md（驗「先改數字再同步」）。
_SYNC = (
    "import pathlib, re\n"
    "r = pathlib.Path(__file__).resolve().parents[1]\n"
    "n = re.search(r'^MIN_TESTS = (\\d+)', (r / 'tools' / 'run_root_unittests.py')"
    ".read_text(encoding='utf-8'), re.M).group(1)\n"
    "(r / 'ONBOARDING.md').write_text(f'{n} tests OK\\n', encoding='utf-8', newline='\\n')\n"
)


def _tmp(case: unittest.TestCase) -> Path:
    d = Path(tempfile.mkdtemp(prefix="ap_repin_"))
    case.addCleanup(shutil.rmtree, d, True)
    return d


def _git(c: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(c), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **_GENV},
        check=True,
    )
    return r.stdout.strip()


def _write(c: Path, rel: str, text: str) -> None:
    (c / rel).parent.mkdir(parents=True, exist_ok=True)
    (c / rel).write_text(text, encoding="utf-8", newline="\n")


def _mini_clone(case: unittest.TestCase) -> Path:
    c = _tmp(case)
    (c / "tools" / "lib").mkdir(parents=True)
    (c / "tools" / "tests").mkdir(parents=True)
    (c / rp.SKIP_POLICY).write_text(_POLICY, encoding="utf-8")
    for a in (("init", "-q"), ("add", "-A"), ("commit", "-q", "-m", "i")):
        _git(c, *a)
    return c


def _module(*classes: tuple[str, str, list[str]]) -> str:
    """(類別名, 基底, 方法名清單) → 測試模組原始碼。"""
    out = ["import unittest", ""]
    for name, base, methods in classes:
        out += ["", f"class {name}({base}):"]
        out += [f"    def {m}(self):\n        pass" for m in methods] or ["    pass"]
    return "\n".join(out) + "\n"


def _case_a(*methods: str) -> str:
    return _module(("T", "unittest.TestCase", list(methods)))


class _World:
    """迷你 repo：main（base）＋`autopilot-full-run`（代理提交）＋`autopilot-tip-sync`（待記帳）。"""

    def __init__(self, case: unittest.TestCase, base: dict[str, str], cand: dict[str, str | None],
                 messages: tuple[str, ...] = (), min_tests: int = 3) -> None:
        self.c = _tmp(case)
        _git(self.c, "init", "-q", "-b", "main")
        _write(self.c, rp.SKIP_POLICY.as_posix(), _POLICY)
        _write(self.c, "tools/sync_onboarding_baselines.py", _SYNC)
        _write(self.c, "tools/run_root_unittests.py", f"MIN_TESTS = {min_tests}  # WHY\n")
        _write(self.c, "ONBOARDING.md", f"{min_tests} tests OK\n")
        for name, text in base.items():
            _write(self.c, f"tools/tests/{name}", text)
        _git(self.c, "add", "-A")
        _git(self.c, "commit", "-q", "-m", "base")
        self.base = _git(self.c, "rev-parse", "HEAD")
        _git(self.c, "checkout", "-q", "-b", "autopilot-full-run")
        for name, text in cand.items():
            if text is None:
                (self.c / "tools" / "tests" / name).unlink()
            else:
                _write(self.c, f"tools/tests/{name}", text)
        _git(self.c, "add", "-A")
        _git(self.c, "commit", "-q", "--allow-empty", "-m", "change (OI-20261207-005)")
        for msg in messages:
            _git(self.c, "commit", "-q", "--allow-empty", "-m", msg)
        _git(self.c, "checkout", "-q", "-b", "autopilot-tip-sync")

    def repin(self) -> list[str]:
        data = {"files": {"tools/tests": 100}, "census": {}}
        with mock.patch.object(rp, "measure", return_value=data):
            return rp.repin(self.c, {**os.environ, **_GENV}, self.base)

    def min_tests(self) -> int:
        src = (self.c / "tools" / "run_root_unittests.py").read_text(encoding="utf-8")
        return int(re.search(r"^MIN_TESTS = (\d+)", src, re.M).group(1))

    def commits(self) -> int:
        return _commits(self.c)

    def last_message(self) -> str:
        return _git(self.c, "log", "-1", "--format=%B")


def _commits(c: Path) -> int:
    return int(_git(c, "rev-list", "--count", "HEAD"))


def _lines_with(path: Path, needle: str) -> list[str]:
    """逐行判定（不拿整份檔案當 haystack）：含 needle 的行；空清單＝該字樣不在檔內。"""
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if needle in ln]


_THREE = {"test_a.py": _case_a("test_1", "test_2", "test_3")}
_TWO = {"test_a.py": _case_a("test_1", "test_2")}
_REASON = "移除測試：這支守的行為已經整個拿掉了"


class TestDeltaBlockTest(unittest.TestCase):
    """紅面：類別支數變少沒交代、繼承類別整個刪掉、收集時載入失敗。"""

    def test_shrunk_class_without_reason_is_blocked_and_named(self) -> None:
        w = _World(self, _THREE, _TWO)
        problems = w.repin()
        self.assertEqual(sum("test_a.T 3→2" in p for p in problems), 1, problems)
        self.assertTrue(any("移除測試：" in p and "git commit --allow-empty" in p for p in problems))
        self.assertEqual(w.min_tests(), 3, "沒交代不得往下改 MIN_TESTS")

    def test_too_short_or_copied_placeholder_is_not_a_reason(self) -> None:
        for said in ("移除測試：不要了", "移除測試：<理由，至少 10 字>"):
            with self.subTest(said):
                w = _World(self, _THREE, _TWO, messages=(said,))
                self.assertTrue(any("test_a.T 3→2" in p for p in w.repin()))

    def test_failed_collection_on_either_side_blocks_and_moves_nothing(self) -> None:
        """探針掛掉不是「零支」：哪一邊收不到都要擋，否則刪掉的測試會靜默通過（行數帳已退役）。"""
        cand = {"test_a.py": _case_a("test_1", "test_2"), "test_b.py": _case_a("test_9")}
        real = rp.testdelta.probe
        for silent, side in enumerate(("main", "候選")):
            with self.subTest(side):
                w = _World(self, _THREE, cand)
                head, seen = _git(w.c, "rev-parse", "HEAD"), []

                def probe(*a, silent=silent, seen=seen, **kw):
                    seen.append(1)
                    return {} if len(seen) == silent + 1 else real(*a, **kw)

                with mock.patch.object(rp.testdelta, "probe", probe):
                    problems = w.repin()
                self.assertTrue(any("收集失敗" in p for p in problems), problems)
                self.assertEqual((_git(w.c, "rev-parse", "HEAD"), w.min_tests()), (head, 3))

    def test_probe_crash_is_reported_with_its_cause(self) -> None:
        """只說「沒輸出」查不下去（2026-12-30 Linux 腿紅，容器一刪什麼都不剩）：要帶 rc 與錯誤。"""
        rel = td.FLOOR_MODULES[0]
        w = _World(self, _THREE, {Path(rel).name: "def _scan_roots():\n    raise OSError('盤壞了')\n"})
        problems = w.repin()
        self.assertEqual(len(problems), 1, problems)
        for needle in ("收集失敗", "候選", "rc=1", "盤壞了"):
            self.assertIn(needle, problems[0])

    def test_a_module_broken_on_main_needs_a_reason_and_is_recorded(self) -> None:
        """main 上就載入不了的模組比不了支數：來修它的分支要有路走，但要交代、要留紀錄。"""
        base = {**_THREE, "test_b.py": "import no_such_module_zz\n"}
        cand = {"test_b.py": _case_a("test_9")}
        w = _World(self, base, cand)
        problems = w.repin()
        self.assertTrue(any("（main）" in p and "test_b" in p for p in problems), problems)
        self.assertEqual(w.min_tests(), 3)
        w = _World(self, base, cand, messages=("移除測試：main 的 test_b 載入失敗，本批修好它",))
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.min_tests(), 4)
        self.assertIn("載入失敗（main）：test_b", w.last_message())

    def test_a_module_broken_on_main_is_recorded_even_when_no_number_moves(self) -> None:
        """修好後的實收數恰好等於現值：沒有檔案要改，「main 那支沒比到」仍要留一筆紀錄。"""
        base = {**_THREE, "test_b.py": "import no_such_module_zz\n"}
        w = _World(self, base, {"test_b.py": _case_a("test_9")}, min_tests=4,
                   messages=("移除測試：main 的 test_b 載入失敗，本批修好它",))
        self.assertEqual(w.repin(), [])
        n = w.commits()
        self.assertIn("載入失敗（main）：test_b", w.last_message())
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.commits(), n, "重跑不重複提交")

    def test_class_that_only_inherits_is_counted(self) -> None:
        base = {"test_a.py": _module(("Base", "unittest.TestCase", ["test_1", "test_2"]),
                                     ("Sub", "Base", []))}
        cand = {"test_a.py": _module(("Base", "unittest.TestCase", ["test_1", "test_2"]))}
        w = _World(self, base, cand, min_tests=4)
        self.assertTrue(any("test_a.Sub 2→0" in p for p in w.repin()))

    def test_module_load_failure_blocks_and_writes_nothing(self) -> None:
        w = _World(self, _THREE, {"test_b.py": "import no_such_module_zz\n"}, min_tests=3)
        problems = w.repin()
        self.assertTrue(any("載入失敗" in p and "test_b" in p for p in problems), problems)
        self.assertEqual(w.min_tests(), 3)
        self.assertEqual(w.commits(), 2)

    def test_move_in_does_not_hide_a_deletion_in_the_same_class(self) -> None:
        """B 收進一支搬來的、同時刪掉自己一支：B 支數沒變，但全體少一支，必須點名。"""
        base = {"test_a.py": _module(("A", "unittest.TestCase", ["test_x", "test_y"])),
                "test_b.py": _module(("B", "unittest.TestCase", ["test_z"]))}
        cand = {"test_a.py": _module(("A", "unittest.TestCase", ["test_y"])),
                "test_b.py": _module(("B", "unittest.TestCase", ["test_x"]))}
        w = _World(self, base, cand)
        problems = w.repin()
        self.assertTrue(any("test_b.B 1→1（刪了自己的" in p for p in problems), problems)


class TestDeltaPassTest(unittest.TestCase):
    """綠面：搬檔不算少、有交代就放行並留紀錄、數字寫實收、重跑不重複提交。"""

    def test_method_moved_to_another_file_is_not_a_shrink(self) -> None:
        base = {"test_a.py": _module(("A", "unittest.TestCase", ["test_1", "test_2", "test_3"]))}
        cand = {"test_a.py": _module(("A", "unittest.TestCase", ["test_1"])),
                "test_b.py": _module(("B", "unittest.TestCase", ["test_2", "test_3"]))}
        w = _World(self, base, cand)
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.min_tests(), 3)

    def test_reason_lets_it_through_and_is_recorded(self) -> None:
        w = _World(self, _THREE, _TWO, messages=(_REASON,))
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.min_tests(), 2)
        msg = w.last_message()
        self.assertTrue(msg.startswith("chore(autopilot): 合入紀錄 "), msg)
        for needle in (_REASON, "test_a.T 3→2", "測試 3→2（增 0 減 1）", "MIN_TESTS 3→2",
                       "OI-20261207-005", "tools/tests +"):
            self.assertIn(needle, msg)

    def test_growth_writes_min_tests_and_onboarding_with_the_same_number(self) -> None:
        w = _World(self, _THREE, {"test_a.py": _case_a("test_1", "test_2", "test_3", "test_4")})
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.min_tests(), 4)
        self.assertEqual((w.c / "ONBOARDING.md").read_text(encoding="utf-8"), "4 tests OK\n")
        self.assertIn("# WHY", (w.c / "tools" / "run_root_unittests.py").read_text("utf-8"))

    def test_rerun_makes_no_second_commit(self) -> None:
        for cand, messages in (({"test_a.py": _case_a("test_1", "test_2", "test_3", "test_4")}, ()),
                               (_TWO, (_REASON,))):
            w = _World(self, _THREE, cand, messages=messages)
            self.assertEqual(w.repin(), [])
            n = w.commits()
            self.assertEqual(w.repin(), [])
            self.assertEqual(w.commits(), n)

    def test_shrink_with_no_file_to_change_still_leaves_a_record(self) -> None:
        """有類別變少但沒有數字要改：用空提交留紀錄。"""
        base = {"test_a.py": _module(("A", "unittest.TestCase", ["test_1", "test_2"])),
                "test_b.py": _module(("B", "unittest.TestCase", ["test_9"]))}
        cand = {"test_a.py": _module(("A", "unittest.TestCase", ["test_1"])),
                "test_b.py": _module(("B", "unittest.TestCase", ["test_9", "test_8"]))}
        w = _World(self, base, cand, messages=(_REASON,))
        n = w.commits()
        self.assertEqual(w.repin(), [])
        self.assertEqual(w.commits(), n + 1)
        self.assertIn("test_a.A 2→1", w.last_message())


class ScanFloorTest(unittest.TestCase):
    """第 21 條兩張表：實測超過腐化上界才重釘（`suggested_floor`），帶內不動。"""

    def test_only_rotten_floor_is_rewritten(self) -> None:
        c = _tmp(self)
        rel = "tools/tests/test_x.py"
        _write(c, rel, "def _scan_roots():\n    a = 1\n    return [\n"
                       "        (a / 'tools', 10),  # 註解\n        (a, True, 30),\n    ]\n")
        changed = rp.apply_scan_floors(c, {rel: [["tools", 100, 10], ["x", 31, 30]]})
        src = (c / rel).read_text(encoding="utf-8")
        self.assertIn("(a / 'tools', 95),  # 註解", src)
        self.assertIn("(a, True, 30),", src)
        self.assertEqual(changed, ["tools/tests/test_x.py[tools] 10→95"])

    def test_clone_reached_through_a_link_is_measured(self) -> None:
        """macOS 暫存根是連結（`/var`→`/private/var`）：掃描根是真路徑，兩邊要對得上。"""
        d = _tmp(self)
        rel = td.FLOOR_MODULES[0]
        _write(d / "real", rel, "from pathlib import Path\n\n\ndef _scan_roots():\n"
                                "    return [(Path(__file__).resolve().parents[2] / 'tools', 7)]\n")
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(d / "real"), str(d / "link"))
        else:
            os.symlink(d / "real", d / "link")
        snap = td.probe(d / "link", {**os.environ}, sys.executable)
        self.assertEqual(snap.get("floors"), {rel: [["tools", 1, 7]]}, snap)

    def test_real_tables_are_located_and_counted(self) -> None:
        snap = td.probe(_REPO, {**os.environ}, sys.executable)
        for rel in td.FLOOR_MODULES:
            src = (_REPO / rel).read_text(encoding="utf-8")
            self.assertEqual(len(snap["floors"][rel]), len(rp.floor_nodes(src)), rel)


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

    def test_failed_measurement_is_loud(self) -> None:
        """迷你 repo 沒有 `windows_skip_tags`：真的量測必失敗，且要說出缺什麼。"""
        w = _World(self, _THREE, {})
        problems = rp.repin(w.c, {**os.environ, **_GENV}, w.base)
        self.assertTrue(any("實測失敗（rc=1" in p and "windows_skip_tags" in p for p in problems),
                        problems)


class RealCloneE2ETest(unittest.TestCase):
    """真 `git clone` 本 repo＋真探針＋真收集（TCS 自動重釘 E2E）。"""

    def test_planted_skip_site_is_blocked_and_counts_are_synced(self) -> None:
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
        base = _git(clone, "rev-parse", "HEAD")
        start = int(re.search(r"^MIN_TESTS = (\d+)", (clone / rp.RUNNER).read_text("utf-8"), re.M)[1])
        # 若本 worktree 還有未提交修改，clone 看不到——測試只依賴 HEAD 內容，自洽即可
        before = rp.measure(clone, env)
        self.assertIn("tools/tests", before.get("files", {}), before)
        # DEF-200-673：LATEST 樹在表內的鍵是變數，每格都必須讀得到（讀不到＝任何 merge 都 blocked）
        latest = before["latest_tree"]
        self.assertIn(latest, before["census"])
        src = (clone / rp.SKIP_POLICY).read_text(encoding="utf-8")
        for key in before["census"][latest]:
            self.assertIsNotNone(rp._read_dict_value(src, latest, key, latest), key)
        self.assertIsNotNone(re.search(rf"^    {rp._key_pat(latest, latest)}: \d+,", src, re.M))
        _write(clone, "tools/tests/test_zz_" "repin_sample.py",  # 拆開寫：樹裡沒有這支檔
               "import unittest\n\n\nclass T(unittest.TestCase):\n"
               "    def test_x(self) -> None:\n        self.skipTest('sample')\n")
        _git(clone, "add", "-A")
        _git(clone, "commit", "-q", "-m", "plant")
        after = rp.measure(clone, env)
        self.assertEqual(
            after["census"]["tools/tests"]["runtime-skipTest"],
            before["census"]["tools/tests"]["runtime-skipTest"] + 1,
        )
        problems = rp.repin(clone, env, base)
        want = after["census"]["tools/tests"]["runtime-skipTest"]
        # 新增 skip 站點＝census 上升：不得被自動寫進棘輪，必須擋下並列出
        self.assertEqual([], _lines_with(clone / rp.SKIP_POLICY, f'"runtime-skipTest": {want},'))
        self.assertTrue(any("高於上限" in p for p in problems), problems)
        count = td.probe(clone, env, sys.executable)["count"]
        runner = clone / "tools" / "run_root_unittests.py"
        # 本分支刪過測試、還沒合入時起點就高於實收：沒有類別變少便不得自動下修，維持原值
        floor = max(count, start)
        self.assertEqual(1, len(_lines_with(runner, f"MIN_TESTS = {floor}  ")), (count, start))


if __name__ == "__main__":
    unittest.main()
