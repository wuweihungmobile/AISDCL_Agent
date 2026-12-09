"""`tools/lib/temp_roots.py`：暫存根單一判準與磁碟機根新增項目判紅（OI-20261208-029）。

WHY 測什麼：2026-12-09 在 %TEMP% 清出 8,330 筆殘渣、C:\\ 根出現 tmp、D:\\ 根出現 Users。
判準若退回（設定根被忽略、不可寫不退回、磁碟機根新增不判紅），同樣的殘渣會再長出來，
所以落點用真子行程驗（env 真的決定了行程裡的值），不只看函式回傳。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
_LIB = _REPO / "tools" / "lib"
sys.path.insert(0, str(_LIB))
import endurance_env  # noqa: E402
import temp_roots as tr  # noqa: E402

_CHILD = (
    "import sys, tempfile; sys.path.insert(0, sys.argv[1]); import temp_roots as t; "
    "print(t.configured_tmp_root()); print(tempfile.gettempdir())"
)
_FENCE_CHILD = (
    "import sys, tempfile; sys.path.insert(0, sys.argv[1]); import sentinel_lifecycle as s; "
    "from pathlib import Path; a = s.fence_enter(); b = s.fence_enter(); "
    "print(a['parent']); print(Path(a['root'].name).parent); print(b['parent']); "
    "print(Path(b['root'].name).parent); s.fence_exit(b); s.fence_exit(a)"
)


def _child(code: str, env_extra: dict[str, str], unset: bool = False) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k != tr.TEST_TMP_ROOT_ENV}
    env.update(env_extra)
    if unset:
        env.pop(tr.TEST_TMP_ROOT_ENV, None)
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, str(_LIB)], env=env, capture_output=True,
        encoding="utf-8", check=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return out.stdout.strip().splitlines()


class ConfiguredRootDecidesLocationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)

    def test_configured_root_is_used_in_a_real_child_process(self) -> None:
        root = self.base / "cfg_root"
        got, _sys_tmp = _child(_CHILD, {tr.TEST_TMP_ROOT_ENV: str(root)})
        self.assertEqual(Path(got), root)
        self.assertTrue(root.is_dir(), "設定根不存在時要建出來")

    def test_unset_falls_back_to_system_temp(self) -> None:
        got, sys_tmp = _child(_CHILD, {}, unset=True)
        self.assertEqual(Path(got), Path(sys_tmp))

    def test_unwritable_root_falls_back_instead_of_raising(self) -> None:
        blocker = self.base / "a_file"
        blocker.write_text("x", encoding="utf-8")
        got, sys_tmp = _child(_CHILD, {tr.TEST_TMP_ROOT_ENV: str(blocker / "sub")})
        self.assertEqual(Path(got), Path(sys_tmp), "mkdir 不了（父層是檔案）必須退回系統暫存")

    def test_blank_value_is_treated_as_unset(self) -> None:
        got, sys_tmp = _child(_CHILD, {tr.TEST_TMP_ROOT_ENV: "   "})
        self.assertEqual(Path(got), Path(sys_tmp))

    def test_env_mapping_argument_is_honoured(self) -> None:
        root = self.base / "via_mapping"
        self.assertEqual(tr.configured_tmp_root({tr.TEST_TMP_ROOT_ENV: str(root)}), root)


class FenceLandsUnderConfiguredRootTest(unittest.TestCase):
    def test_outermost_fence_uses_configured_root_and_nested_stays_inside(self) -> None:
        # 「最外層」前提：子行程的 TEMP 系列不得落在全套 runner 自己的圍籬內（否則判成巢狀）
        fenced = endurance_env.fenced_root()
        with tempfile.TemporaryDirectory(dir=fenced.parent if fenced else None) as td:
            root, plain = Path(td) / "cfg", Path(td)
            temps = dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(plain))
            outer_parent, outer_actual, inner_parent, inner_actual = _child(
                _FENCE_CHILD, {tr.TEST_TMP_ROOT_ENV: str(root), **temps})
            self.assertEqual(Path(outer_parent), root)
            self.assertEqual(Path(outer_actual), root)
            # 巢狀：內層建在外層隔離根之內，而不是跳回設定根
            self.assertNotEqual(Path(inner_parent), root)
            self.assertEqual(Path(inner_actual).parent, root)


class DriveRootCensusTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        (self.root / "existing").mkdir()

    def _patched(self):
        return mock.patch.object(tr, "drive_roots", lambda repo_anchor=None: [self.root])

    def test_new_entries_are_listed_and_exclude_system_entries(self) -> None:
        before = {"R": frozenset({"a"})}
        after = {"R": frozenset({"a", "tmp", "$Recycle.Bin", "System Volume Information"})}
        # 系統項在 snapshot 階段就被濾掉，所以純比對函式只看傳入集合
        self.assertEqual(tr.drive_root_new_entries(before, {"R": frozenset({"a", "tmp"})}),
                         [str(Path("R") / "tmp")])
        self.assertTrue(tr._is_system_entry("$Recycle.Bin"))
        self.assertTrue(tr._is_system_entry("System Volume Information"))
        self.assertEqual(len(tr.drive_root_new_entries(before, after)), 3)

    def test_new_root_entry_turns_a_green_run_red(self) -> None:
        with self._patched():
            rc = tr.drive_root_census(lambda: (self.root / "tmp").mkdir() or 0)
        self.assertEqual(rc, 1)

    def test_clean_run_keeps_rc_zero(self) -> None:
        with self._patched():
            self.assertEqual(tr.drive_root_census(lambda: 0), 0)

    def test_nonzero_rc_passes_through_untouched(self) -> None:
        with self._patched():
            self.assertEqual(tr.drive_root_census(lambda: (self.root / "Users").mkdir() or 7), 7)

    def test_removed_entries_are_not_stray(self) -> None:
        with self._patched():
            rc = tr.drive_root_census(lambda: (self.root / "existing").rmdir() or 0)
        self.assertEqual(rc, 0)

    def test_non_windows_does_not_judge(self) -> None:
        with mock.patch.object(tr.sys, "platform", "linux"):
            self.assertEqual(tr.drive_roots(), [])
            self.assertEqual(tr.drive_root_census(lambda: 3), 3)

    def test_windows_roots_include_the_repo_and_system_drives(self) -> None:
        """各平台都跑：以 platform 縫模擬 Windows（勘誤 E-78 同型，不 skip）。"""
        env, repo = {"SystemDrive": "Q:"}, str(PureWindowsPath("R:/"))
        with mock.patch.object(tr.sys, "platform", "win32"), mock.patch.dict(tr.os.environ, env):
            got = {str(p).lower() for p in tr.drive_roots(repo)}
        self.assertEqual(got, {str(PureWindowsPath(d)).lower() for d in ("R:/", "Q:/")})


class AutopilotWorkAreasUseTheSingleCriterionTest(unittest.TestCase):
    """autopilot 的 clone／索引／失敗明細暫存不得自己問 `tempfile.gettempdir()`（單一判準）。"""

    def test_no_autopilot_module_resolves_its_own_system_temp(self) -> None:
        offenders = [
            p.name for p in (_LIB / "autopilot").glob("*.py")
            if "tempfile.gettempdir()" in p.read_text(encoding="utf-8")
        ]
        self.assertEqual(offenders, [])

    def test_merge_clone_root_comes_from_temp_roots(self) -> None:
        text = (_LIB / "autopilot" / "merge.py").read_text(encoding="utf-8")
        self.assertIn("temp_roots.configured_tmp_root()", text)


if __name__ == "__main__":
    unittest.main()
