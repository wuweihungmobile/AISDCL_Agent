"""`tools/lib/temp_roots.py`：暫存根單一判準與磁碟機根新增項目判紅（OI-20261208-029）。

WHY 測什麼：2026-12-09 在 %TEMP% 清出 8,330 筆殘渣、C:\\ 根出現 tmp、D:\\ 根出現 Users。
判準若退回（設定根被忽略、不可寫不退回、磁碟機根新增不判紅），同樣的殘渣會再長出來，
所以落點用真子行程驗（env 真的決定了行程裡的值），不只看函式回傳。
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from pathlib import Path, PureWindowsPath
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
_LIB = _REPO / "tools" / "lib"
sys.path.insert(0, str(_LIB))
import endurance_env  # noqa: E402
import temp_gc  # noqa: E402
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


def _child_args(code: str, env_extra: dict[str, str], *args: str) -> list[str]:
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, str(_LIB), *args], env={**os.environ, **env_extra},
        capture_output=True, encoding="utf-8", check=True, timeout=60,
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


_SCOPE_CHILD = (
    "import os, sys, tempfile; sys.path.insert(0, sys.argv[1]); import temp_roots as t; "
    "tempfile.tempdir = os.path.join(sys.argv[2], 'no-sandbox-here'); s = t.scope_process_tmp(); "
    "print(s); print(t.scope_process_tmp()); d = tempfile.mkdtemp(prefix='leftover_'); "
    "f = os.path.join(d, 'obj'); open(f, 'w').close(); os.chmod(f, 0o400); print(d)"
)


class ProcessScopeLeavesNothingBehindTest(unittest.TestCase):
    """單支行程不清自己的暫存、還留唯讀檔，結束後設定根仍要是空的（修前：逐案例留一個目錄）。"""

    def test_uncleaned_readonly_tree_is_gone_after_exit_and_scope_does_not_nest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="scope_lock_") as base:
            anchor = Path(base).anchor
            scope, again, made = _child_args(_SCOPE_CHILD, {tr.TEST_TMP_ROOT_ENV: base}, anchor)
            self.assertEqual(Path(scope).parent, Path(base))
            self.assertTrue(Path(scope).name.startswith(tr.SCOPE_PREFIX))
            self.assertEqual(again, "None", "已在小區內不得再套一層（路徑只會變長）")
            self.assertEqual(Path(made).parent, Path(scope))
            self.assertEqual(os.listdir(base), [])


class HandbackResidenceIsIsolatedTest(unittest.TestCase):
    """OI-20261229-003：收場路徑寫的機械層交接，單檔直跑與全套圍籬都不得落真實家目錄。"""

    _PRINT = "import endurance_env as e; print(e.handback_dir_status()[0])"

    def _run(self, code: str) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="hb_lock_") as base:
            home, root = Path(base) / "home", Path(base) / "cfg"
            home.mkdir()
            env = {k: v for k, v in os.environ.items() if k != endurance_env.HANDBACK_DIR_ENV}
            env.update({tr.TEST_TMP_ROOT_ENV: str(root), "HOME": str(home),
                        "USERPROFILE": str(home)})
            out = subprocess.run(  # noqa: S603
                [sys.executable, "-c", code, str(_LIB), Path(base).anchor], env=env,
                capture_output=True, encoding="utf-8", check=True, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertFalse((home / ".autosdd" / "handback").exists(), "寫進了家目錄")
            return out.stdout.strip().splitlines()

    def test_single_file_run_puts_handback_inside_the_process_scope(self) -> None:
        scope, got = self._run(
            "import os, sys, tempfile; sys.path.insert(0, sys.argv[1]); import temp_roots as t; "
            "tempfile.tempdir = os.path.join(sys.argv[2], 'no-sandbox-here'); "
            f"print(t.scope_process_tmp()); {self._PRINT}")
        self.assertEqual(Path(got), Path(scope) / "handback")

    def test_suite_fence_puts_handback_inside_the_fence_root(self) -> None:
        root, got = self._run(
            "import sys; sys.path.insert(0, sys.argv[1]); import sentinel_lifecycle as s; "
            f"a = s.fence_enter(); print(a['root'].name); {self._PRINT}; s.fence_exit(a)")
        self.assertEqual(Path(got), Path(root) / "handback")


class TestFilesGoThroughTheSeamTest(unittest.TestCase):
    """tools/tests 取用 tempfile 一律經 `_temp_scope`；例外清單只降不升。"""

    #: 接縫本身，與 2026-12-24 時由他人持有、尚未改接的檔。
    _DIRECT_IMPORT_ALLOWED = {
        "_temp_scope.py", "_platform_helpers.py",
    }
    #: 沒帶 prefix 的 TemporaryDirectory／NamedTemporaryFile（自清型）；只降不升。
    _ANONYMOUS_SELF_CLEANING_CEILING = 447

    def _trees(self, root: Path):
        # `_zzz_*`＝平行測試合成的暫存模組，列得到、讀的時候可能剛被刪
        for path in sorted(p for p in root.rglob("*.py") if not p.name.startswith("_zzz_")):
            yield path, ast.parse(path.read_text(encoding="utf-8"))

    def test_no_test_file_imports_tempfile_directly(self) -> None:
        offenders = set()
        for path, tree in self._trees(_REPO / "tools" / "tests"):
            for n in ast.walk(tree):
                if (isinstance(n, ast.Import) and any(a.name == "tempfile" for a in n.names)) or (
                        isinstance(n, ast.ImportFrom) and n.module == "tempfile"):
                    offenders.add(path.name)
        self.assertEqual(offenders - self._DIRECT_IMPORT_ALLOWED, set(),
                         "改用 `from _temp_scope import tempfile`（單跑才落設定根且不留殘渣）")

    def test_anonymous_temp_names_only_go_down(self) -> None:
        leaky, cleaning = [], 0
        for path, tree in self._trees(_REPO / "tools"):
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or len(n.args) >= 2:
                    continue
                name = getattr(n.func, "attr", getattr(n.func, "id", ""))
                if any(k.arg in ("prefix", None) for k in n.keywords):
                    continue
                if name in ("mkdtemp", "mkstemp"):
                    leaky.append(f"{path.name}:{n.lineno}")
                elif name in ("TemporaryDirectory", "NamedTemporaryFile"):
                    cleaning += 1
        self.assertEqual(leaky, [], "mkdtemp／mkstemp 不自清，一律帶可追查的 prefix")
        self.assertLessEqual(cleaning, self._ANONYMOUS_SELF_CLEANING_CEILING)


class ReclaimOnlyTouchesOurStaleUnusedDirsTest(unittest.TestCase):
    """回收器只在假根上驗。判準任一條放寬都會刪到別人的或正在用的東西。"""

    def setUp(self) -> None:
        td = tempfile.TemporaryDirectory(prefix="gc_fake_root_")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.later = time.time() + temp_gc.MAX_AGE_SECONDS + 3600  # 不改 mtime，改「現在」

    def _dir(self, name: str) -> Path:
        d = self.root / name
        d.mkdir()
        (d / "obj").write_text("x", encoding="utf-8")
        os.chmod(d / "obj", 0o400)
        return d

    def _reclaim(self, **kw):
        kw.setdefault("now", self.later)
        kw.setdefault("evidence", lambda: "python idle")
        return temp_gc.reclaim([self.root], **kw)

    def test_dry_run_lists_and_apply_deletes_including_readonly(self) -> None:
        old = self._dir("ap_push_ab12cd34")
        self.assertEqual(self._reclaim()["removed"], [str(old)])
        self.assertTrue(old.is_dir(), "不帶 apply 不得刪")
        self.assertEqual(self._reclaim(apply=True)["removed"], [str(old)])
        self.assertEqual(os.listdir(self.root), [])

    def test_recent_in_use_and_unmeasured_are_all_kept(self) -> None:
        d = self._dir("autosdd_t_ab12cd34")
        self.assertEqual(self._reclaim(apply=True, now=time.time())["kept"], {"recent": 1})
        busy = self._reclaim(apply=True, evidence=lambda: f"python x.py {d}")
        self.assertEqual(busy["kept"], {"in_use": 1})
        blind = self._reclaim(apply=True, evidence=lambda: None)
        self.assertEqual(blind["kept"], {"processes_unmeasured": 1})
        self.assertTrue(d.is_dir())

    def test_unknown_names_files_and_links_are_counted_not_touched(self) -> None:
        self._dir("tmpab12cd34")
        self._dir("ap_push_notes")  # 有前綴但不是 mkdtemp 的 8 碼尾巴
        (self.root / "autosdd_t_cd34ab12").write_text("state", encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="gc_outside_") as outside:
            (Path(outside) / "keep").write_text("k", encoding="utf-8")
            link = self.root / "coe_test_ab12cd34"
            if sys.platform == "win32":
                import _winapi
                _winapi.CreateJunction(outside, str(link))
                self.addCleanup(os.rmdir, link)
            else:
                os.symlink(outside, link)
            report = self._reclaim(apply=True)
            self.assertEqual((report["removed"], report["unknown"]), ([], 4))
            self.assertTrue((Path(outside) / "keep").is_file())

    def test_a_process_standing_inside_blocks_the_delete(self) -> None:
        d = self._dir("pp_dispatcher_ab12cd34")
        child = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", "print('up', flush=True); input()"], cwd=d,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(child.communicate, b"\n", 30)
        child.stdout.readline()
        report = self._reclaim(apply=True, evidence=temp_gc.process_evidence)
        self.assertEqual(report["removed"], [])
        self.assertTrue((d / "obj").is_file())


class ReclaimerKnowsTheOldTestNamesTest(unittest.TestCase):
    """改落點之前留在系統暫存的測試目錄沒人回收（2026-12-26 實查 140 個，最舊 12-06）。"""

    def test_old_names_are_known_and_lookalikes_are_not(self) -> None:
        for name in ("aps-539a72f1", "si_p2v_jo9vw8v9", "si_scope_p4f34tzg", "qw_smoke_ab12cd34"):
            self.assertTrue(temp_gc._NAME.match(name), name)
        for name in ("aps-notes", "si_p2v", "si_scope_analysis", "si_p2v_jo9vw8v9.zip"):
            self.assertFalse(temp_gc._NAME.match(name), name)


class ReclaimerKnowsOurLiteralPrefixesTest(unittest.TestCase):
    """`tools/**` 以字面前綴建的暫存，回收器要認得；認不得的須具名例外（只降不升）。

    `tools/tests` 不掃：測試暫存落在行程小區 `autosdd_t_*` 裡，整個一起清。
    """

    _EXEMPT = {
        "{SANDBOX_PREFIX}ui1_capture_": "realverify 沙盒根有租約帳，由 sweep 管",
        "{SANDBOX_PREFIX}sweep_": "同上",
        "openitems_ci_": "CI 檢查暫存刻意不回收（temp-hygiene 定案：怕誤刪）",
        "replay-r113-heartbeat-": "一次性歷史重放探針，不定期跑",
        "replay-r113-gate2-": "同上",
        "replay-r113-postcheck-": "同上",
        "replay-r113-real-run-resume-": "同上",
        "replay-r113-chain-": "同上",
        "replay-r113-no-progress-": "同上",
        "replay-r113-quota-": "同上",
        "replay-r113-done-": "同上",
        "replay-r113-refuse-": "同上",
    }
    _EXEMPT_CEILING = 12

    @staticmethod
    def _literal(node: ast.expr) -> str | None:
        """字面前綴原樣；f-string 的常數名留 `{名}`、其他插值當 8 碼標籤；變數回 None。"""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if not isinstance(node, ast.JoinedStr):
            return None
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(v.value)
            else:
                name = getattr(v.value, "id", "")
                parts.append(f"{{{name}}}" if name.isupper() else "0123abcd")
        return "".join(parts)

    def _prefixes(self) -> set[str]:
        found = set()
        for path in (_REPO / "tools").rglob("*.py"):
            if "tests" in path.relative_to(_REPO / "tools").parts:
                continue
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(n, ast.Call):
                    continue
                name = getattr(n.func, "attr", getattr(n.func, "id", ""))
                if name == "mkdtemp":
                    args = [k.value for k in n.keywords if k.arg == "prefix"]
                elif name == "tmpdir":  # CaseContext.tmpdir(prefix)
                    args = n.args[:1]
                else:
                    continue
                found |= {p for a in args if (p := self._literal(a)) is not None}
        return found

    def test_every_literal_prefix_is_reclaimable_or_named(self) -> None:
        unknown = {p for p in self._prefixes() if not temp_gc._NAME.match(p + "ab12cd34")}
        self.assertEqual(sorted(unknown - set(self._EXEMPT)), [],
                         "補進 temp_gc.PREFIXES，或附理由列入 _EXEMPT")
        self.assertEqual(sorted(set(self._EXEMPT) - unknown), [], "例外已用不到，刪掉")
        self.assertLessEqual(len(self._EXEMPT), self._EXEMPT_CEILING)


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
