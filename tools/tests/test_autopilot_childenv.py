"""合入全套子行程環境白名單的驗收（TCS-Autopilot-20261125 §9 `CE::`；REQ-AP-CI-08）。

受測模組：`tools/lib/autopilot/childenv.py`（登記表＋建構器）、`tools/lib/autopilot/carrier.py`
（`carrier_env` 走白名單）、`tools/tests/_selfimproving_p6_fixtures.py`（測試暫存根自給預設）。
意圖（Rule 9）：本機與 CI 同條件——使用者層變數碰巧可見與否不得改變全套（2026-12-08 實證）。
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import sys
import unittest
import warnings
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))
sys.path.insert(0, str(_REPO / "tools" / "tests"))
import _selfimproving_p6_fixtures as px  # noqa: E402

from lib.autopilot import carrier as cr  # noqa: E402
from lib.autopilot import childenv  # noqa: E402

_KEY = re.compile(r"AUTOSDD_TEST_[A-Z0-9_]+")
_LEAK = (
    "leak-marker"  # 父行程 PYTHONPATH 的假值；不用路徑形字面（鐵律三：路徑字面值各平台渲染不同）
)
_WIN_PARENT = {
    "Path": "p", "SystemRoot": "r", "FOO_X": "1", "USERPROFILE": "winhome",
    "AUTOSDD_TEST_SHARD": "1/3", "PYTHONPATH": _LEAK,
}  # fmt: skip
_POSIX_PARENT = {"PATH": "p", "HOME": "posixhome", "FOO_X": "1", "PYTHONPATH": _LEAK}


def _upper(keys) -> set[str]:
    return {k.upper() for k in keys}


def referenced_test_keys(roots: list[Path], skip: set[str]) -> dict[str, set[str]]:
    """AST：各 `.py` 內「字串常數整串等於 `AUTOSDD_TEST_*`」的引用（docstring 敘述不整串相等）。"""
    found: dict[str, set[str]] = {}
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            if path.name in skip or "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and _KEY.fullmatch(node.value)
                ):
                    found.setdefault(node.value, set()).add(path.name)
    return found


class AllowlistTest(unittest.TestCase):
    """AC-CI-08a：`childenv.build`（`tools/lib/autopilot/childenv.py`）鍵集合 ⊆ 登記表。"""

    def test_keys_are_registered_on_both_platforms(self) -> None:
        for plat, parent in (("win32", _WIN_PARENT), ("linux", _POSIX_PARENT)):
            with self.subTest(plat=plat):
                out = childenv.build(parent, platform=plat)
                reg = childenv.registered_keys(plat)
                got = _upper(out) if plat == "win32" else set(out)
                self.assertLessEqual(got, set(reg), f"登記外的鍵：{got - set(reg)}")
                self.assertNotIn("FOO_X", out)
                self.assertNotIn("PYTHONPATH", out, "PYTHONPATH 由載具依 clone 路徑自己組")

    def test_unlisted_variable_never_changes_the_result(self) -> None:
        """負控（雙向）：加 `FOO_X`、拿掉 `AUTOSDD_TEST_TMP_ROOT`，鍵集合都不因 FOO_X 而變。"""
        base = dict(_POSIX_PARENT)
        with_foo = {**base, "FOO_X": "1", "BAR_Y": "2"}
        without_foo = {k: v for k, v in base.items() if k != "FOO_X"}
        self.assertEqual(
            childenv.build(with_foo, platform="linux"),
            childenv.build(without_foo, platform="linux"),
        )
        tmp_dir = tempfile.mkdtemp(prefix="ce_")
        self.addCleanup(Path(tmp_dir).rmdir)
        has_root = {**base, childenv.TMP_ROOT_KEY: tmp_dir}
        self.assertEqual(
            set(childenv.build(has_root, platform="linux")),
            set(childenv.build(base, platform="linux")),
            "有無使用者層暫存根，鍵集合必須相同（缺時由預設補上）",
        )

    def test_local_env_file_and_every_carrier_key_are_registered(self) -> None:
        """D5：`AUTOSDD_LOCAL_ENV_FILE` 在表內；載具 `carrier_env` 實際輸出的鍵全在表內。"""
        self.assertIn(cr.ENV_OVERRIDE, childenv.CARRIER_SET_KEYS)
        self.assertIn(cr.MAIN_TREE_ENV, childenv.CARRIER_SET_KEYS)
        env = cr.carrier_env(
            Path("/c"), Path("/m"), _POSIX_PARENT, env_override=True, scratch=Path("/s")
        )
        reg = childenv.registered_keys("linux")
        self.assertLessEqual(set(env), set(reg), f"載具設了未登記的鍵：{set(env) - set(reg)}")
        self.assertNotIn(_LEAK, env["PYTHONPATH"], "父行程 PYTHONPATH 不得滲入載具環境")

    def test_forwarded_test_keys_are_a_subset_of_test_keys(self) -> None:
        self.assertLessEqual(set(childenv.FORWARDED_TEST_KEYS), set(childenv.TEST_KEYS))
        out = childenv.build(_WIN_PARENT, platform="win32")
        self.assertNotIn("AUTOSDD_TEST_SHARD", out, "本機合入不分片：分片鍵不傳")


class TestsEnvKeysRegisteredTest(unittest.TestCase):
    """AC-CI-08b：AST 掃 `tools/tests/**` 與 `tools/lib/**` 的 `AUTOSDD_TEST_*` 引用 ⇔ 登記表。"""

    _SKIP = {"childenv.py", "test_autopilot_childenv.py"}

    def test_every_referenced_key_is_registered_and_every_entry_is_referenced(self) -> None:
        roots = [_REPO / "tools" / "tests", _REPO / "tools" / "lib"]
        found = referenced_test_keys(roots, self._SKIP)
        unregistered = set(found) - set(childenv.TEST_KEYS)
        stale = set(childenv.TEST_KEYS) - set(found)
        self.assertFalse(
            unregistered, f"未登記的測試環境鍵：{ {k: found[k] for k in unregistered} }"
        )
        self.assertFalse(stale, f"過期登記（表內鍵無任何引用者）：{stale}")

    def test_scanner_detects_an_unregistered_key_in_a_synthetic_tree(self) -> None:
        """掃描器自證：同一判準對造出的樹必須抓到新鍵（不是恆空的假綠）。"""
        with tempfile.TemporaryDirectory(prefix="ce_scan_") as tmp:
            (Path(tmp) / "t.py").write_text(
                'import os\nos.environ.get("AUTOSDD_TEST_NEW_KEY")\n"""AUTOSDD_TEST_PROSE x"""\n',
                encoding="utf-8",
            )
            found = referenced_test_keys([Path(tmp)], set())
        self.assertEqual(set(found), {"AUTOSDD_TEST_NEW_KEY"})


class PortableDefaultTmpRootTest(unittest.TestCase):
    """AC-CI-08c：缺 `AUTOSDD_TEST_TMP_ROOT` 時暫存根自給可攜短預設
    （`childenv.default_test_tmp_root`；`_selfimproving_p6_fixtures.short_home_parent` 走它）。"""

    def test_default_is_short_and_not_under_the_suite_fence(self) -> None:
        for parent in (_WIN_PARENT, _POSIX_PARENT):
            root = childenv.default_test_tmp_root(parent)
            self.assertLessEqual(len(str(root)), childenv.DEFAULT_TMP_ROOT_MAX)
            self.assertFalse(any(p.startswith("suite_tmp_") for p in root.parts))

    def test_short_home_parent_ignores_a_deep_fenced_tempdir_when_key_missing(self) -> None:
        """圍籬與家目錄都建在本測試自己的基底下，判準是「不在本測試造的圍籬之下」。
        WHY：環境暫存根本身可能已在別人的 `suite_tmp_*` 內（合入全套即如此），對整條絕對
        路徑做子字串比對，綠紅就取決於在哪跑（2026-12-09 合入全套紅、單跑綠）。"""
        base = Path(tempfile.mkdtemp(prefix="ce_fence_"))
        self.addCleanup(shutil.rmtree, base, True)
        deep, home = base / "suite_tmp_fence" / "deeper", base / "ce_home"
        for d in (deep, home):
            d.mkdir(parents=True)
        env = {"HOME": str(home), "USERPROFILE": str(home)}
        with mock.patch.dict(os.environ, env), mock.patch.object(tempfile, "tempdir", str(deep)):
            os.environ.pop(childenv.TMP_ROOT_KEY, None)
            with warnings.catch_warnings():  # 本測的假家目錄在暫存下、必超長；警告另有專測
                warnings.simplefilter("ignore")
                got = px.short_home_parent()
        self.assertEqual(got, home / ".autosdd" / "tmp")
        self.assertTrue(got.is_dir(), "預設根由 helper 自建，呼叫端不需先建")
        self.assertFalse(got.is_relative_to(deep), "缺鍵時不得落在 TEMP 圍籬之下")

    def test_configured_existing_dir_wins_and_missing_dir_falls_back(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ce_cfg_") as cfg:
            out = childenv.build({"PATH": "/x", childenv.TMP_ROOT_KEY: cfg}, platform="linux")
            self.assertEqual(out[childenv.TMP_ROOT_KEY], cfg)
        gone = childenv.build({"PATH": "/x", childenv.TMP_ROOT_KEY: cfg}, platform="linux")
        self.assertNotEqual(gone[childenv.TMP_ROOT_KEY], cfg, "指向不存在目錄＝等同缺席，補預設")

    def test_overlong_default_is_said_out_loud(self) -> None:
        long_home = "/h/" + "x" * 80
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            childenv.default_test_tmp_root({"HOME": long_home, "USERPROFILE": long_home})
        self.assertTrue(any(childenv.TMP_ROOT_KEY in str(w.message) for w in caught))


if __name__ == "__main__":
    unittest.main()
