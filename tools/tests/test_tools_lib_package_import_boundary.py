"""OI-20261208-017：`tools/lib/<套件>/` 不得 import 另一個 `tools/lib/<套件>`（AST 邊界鎖）。

WHY：落點 SSOT（`docs/02_architecture/Root_Layout_and_Module_Placement.md` §2 函式庫列）規定
跨模組只准 import `tools/lib/` 的共用扁平單檔。2026-12-08 一條分支的 `autopilot/locks.py`
直接 `from lib.sessionctl import holder`，全套綠、靠主控人眼才抓到——規則沒有機械物。
判準：套件內模組的每個 import（含函式內的惰性 import、相對 import）解析出的 `lib` 第一層名字，
若是「別的套件目錄」即違規；標準庫、第三方、扁平單檔、自身套件放行。存量違規登記在
`_BASELINE`，棘輪只准減：新增即紅、已清掉卻留在表上也紅（強迫同 commit 刪列）。
誠實劃界：只判靜態 import 語句，`importlib.import_module("lib.x")` 這類字串動態載入不判。
入口薄殼 `tools/<module>.py` 與 `tools/tests/` 不在射程（SSOT 允許入口與測試依賴套件）。
"""

from __future__ import annotations

import ast
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_LIB = _REPO / "tools" / "lib"
_SSOT = "docs/02_architecture/Root_Layout_and_Module_Placement.md §2 函式庫列"
_LIB_ROOTS = (("lib",), ("tools", "lib"))

#: 存量違規（檔相對 tools/lib → 被越界 import 的套件）；shrink-only。2026-12-23 歸零
#: （OI-20261208-018），之後不得加列：新越界不是改碼就是進下面的具名例外並在 SSOT 寫 WHY。
_BASELINE: frozenset[tuple[str, str]] = frozenset()

#: 具名單向例外的方向（來源路徑前綴 → 套件）；SSOT §2 函式庫列同文。
#: ① wastecensus → sessionctl（OI-20261208-025 主控代決）：wastecensus 是量測工具，天生要重放
#:    sessionctl 的判準（REQ-CTL-42：量測必須與實況同一份判準），複製判準會讓量測與實況漂移。
#: ② realverify/cases → sessionctl／wastecensus／openitems（OI-20261208-018 主控裁決）、
#:    autopilot／ciwait（OI-20261207-005、OI-20261210-023，2026-12-30 主控裁決，同一理由）：真機驗證
#:    案例是被驗套件的載具，依賴被驗對象是本質；改走複本會讓「驗的不是產品那一份」。
#:    只准 cases/ 這一層，realverify 載具本體（runner、sandbox、coverage…）不在例外內；
#:    反向（被驗套件 → realverify）一律不准，否則成環（見 test_package_graph_has_no_cycle）。
_EXCEPTION_DIRECTIONS: frozenset[tuple[str, str]] = frozenset({
    ("wastecensus/", "sessionctl"),
    ("realverify/cases/", "sessionctl"),
    ("realverify/cases/", "wastecensus"),
    ("realverify/cases/", "openitems"),
    ("realverify/cases/", "autopilot"),
    ("realverify/cases/", "ciwait"),
})
#: 例外表不是存量債：不隨棘輪消失，但每一列都必須真的存在（過期即紅）。
_EXCEPTIONS: frozenset[tuple[str, str]] = frozenset({
    ("wastecensus/boundary_replay.py", "sessionctl"),
    ("wastecensus/ctl_load.py", "sessionctl"),
    ("wastecensus/sections_ctl.py", "sessionctl"),
    ("wastecensus/sections_keep.py", "sessionctl"),
    ("wastecensus/sections_wall.py", "sessionctl"),
    ("realverify/cases/autopilot_merge.py", "autopilot"),
    ("realverify/cases/autopilot_pd.py", "ciwait"),
    ("realverify/cases/autopilot_pd_legs.py", "autopilot"),
    ("realverify/cases/autopilot_pd_lib.py", "autopilot"),
    ("realverify/cases/autoswitch_hand.py", "sessionctl"),
    ("realverify/cases/autoswitch_seal.py", "sessionctl"),
    ("realverify/cases/control.py", "sessionctl"),
    ("realverify/cases/control.py", "wastecensus"),
    ("realverify/cases/control_real_park.py", "sessionctl"),
    ("realverify/cases/quotawall_replay_incident.py", "sessionctl"),
    ("realverify/cases/quotawall_watch_wall.py", "sessionctl"),
    ("realverify/cases/sessionctl_oldwin.py", "sessionctl"),
    ("realverify/cases/sessionctl_switchcensus.py", "sessionctl"),
    ("realverify/cases/sessionctl_switchcensus.py", "wastecensus"),
    ("realverify/cases/sessionctl_watch.py", "sessionctl"),
    ("realverify/cases/sideeffect_lib.py", "sessionctl"),
    ("realverify/cases/wp_e2e_drive.py", "openitems"),
    ("realverify/cases/wp_s4u.py", "openitems"),
})


def _allowed_direction(row: tuple[str, str]) -> bool:
    return any(row[0].startswith(src) and row[1] == dst for src, dst in _EXCEPTION_DIRECTIONS)


def find_cycle(edges: set[tuple[str, str]]) -> list[str]:
    """套件邊集合裡的一個環（首尾同名的路徑）；無環回空串列。"""
    graph: dict[str, set[str]] = {}
    for src, dst in edges:
        graph.setdefault(src, set()).add(dst)
    done: set[str] = set()

    def walk(node: str, path: list[str]) -> list[str]:
        if node in path:
            return path[path.index(node):] + [node]
        if node in done:
            return []
        for nxt in sorted(graph.get(node, ())):
            found = walk(nxt, [*path, node])
            if found:
                return found
        done.add(node)
        return []

    for start in sorted(graph):
        found = walk(start, [])
        if found:
            return found
    return []


def _is_pkg(lib_dir: Path, name: str) -> bool:
    """`lib_dir/<name>/` 是目錄套件（有 `__init__.py`）。扁平單檔 `<name>.py` 不算。"""
    return (lib_dir / name / "__init__.py").is_file()


def _targets(node: ast.AST, here: tuple[str, ...]) -> list[str]:
    """一個 import 節點觸及的 `lib` 第一層名字；`here`＝本檔所在套件鏈（含套件名）。"""
    if isinstance(node, ast.Import):
        parts = [a.name.split(".") for a in node.names]
        return [p[len(r)] for p in parts for r in _LIB_ROOTS
                if len(p) > len(r) and tuple(p[:len(r)]) == r]
    if not isinstance(node, ast.ImportFrom):
        return []
    mod = node.module.split(".") if node.module else []
    if node.level:  # 相對 import：往上 level-1 層後落在 lib 根時，第一個名字才是別的套件
        base = list(here[:max(len(here) - (node.level - 1), 0)])
        if base:
            return []
        return mod[:1] if mod else [a.name for a in node.names]
    for r in _LIB_ROOTS:
        if tuple(mod[:len(r)]) == r:
            rest = mod[len(r):]
            return rest[:1] if rest else [a.name for a in node.names]
    return []


def scan(lib_dir: Path) -> set[tuple[str, str]]:
    """回傳 `{(檔相對路徑, 被越界 import 的套件)}`；只掃 `lib_dir/<套件>/**.py`。"""
    found: set[tuple[str, str]] = set()
    for pkg in sorted(p for p in lib_dir.iterdir() if _is_pkg(lib_dir, p.name)):
        for path in sorted(pkg.rglob("*.py")):
            here = path.relative_to(lib_dir).parent.parts
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                for tgt in _targets(node, here):
                    if tgt != pkg.name and _is_pkg(lib_dir, tgt):
                        found.add((path.relative_to(lib_dir).as_posix(), tgt))
    return found


def _guidance(pairs: set[tuple[str, str]]) -> str:
    rows = "\n".join(f"  tools/lib/{f} -> import 了套件 lib.{t}" for f, t in sorted(pairs))
    return (f"套件間越界 import：\n{rows}\n"
            f"修法：把共用邏輯抽成 tools/lib/ 的扁平單檔（只依賴標準庫），兩邊各自 import 它；"
            f"或改走 CLI 子行程／資料檔／帳本。SSOT：{_SSOT}。不得往 _BASELINE 加列。")


class TestPackageImportBoundary(unittest.TestCase):
    """`tools/lib/` 全部套件（見 tools/lib/*/__init__.py）的越界 import 鎖與存量棘輪。"""

    def test_no_new_cross_package_import(self) -> None:
        new = scan(_LIB) - _BASELINE - _EXCEPTIONS
        self.assertEqual(set(), new, _guidance(new))

    def test_baseline_only_shrinks(self) -> None:
        stale = sorted(_BASELINE - scan(_LIB))
        self.assertEqual([], stale, f"已清掉的存量要同 commit 從 _BASELINE 刪列：{stale}")

    def test_exceptions_are_only_the_named_one_way_directions(self) -> None:
        """例外只准落在具名方向；反向或別的套件對一律不算例外。"""
        wrong = sorted(r for r in _EXCEPTIONS if not _allowed_direction(r))
        self.assertEqual([], wrong, f"例外表只准 {sorted(_EXCEPTION_DIRECTIONS)}：{wrong}")
        self.assertEqual(set(), _EXCEPTIONS & _BASELINE, "同一列不得同時在例外與存量棘輪")

    def test_reverse_and_non_case_rows_are_not_exceptions(self) -> None:
        for row in (("sessionctl/x.py", "wastecensus"), ("openitems/drive.py", "realverify"),
                    ("realverify/runner.py", "openitems"),
                    ("realverify/cases/x.py", "selfimproving")):
            self.assertFalse(_allowed_direction(row), row)

    def test_package_graph_has_no_cycle(self) -> None:
        """例外是單向的：連例外一起算，套件依賴圖不得成環。"""
        edges = {(f.split("/", 1)[0], t) for f, t in scan(_LIB)}
        self.assertEqual([], find_cycle(edges))
        self.assertEqual(["a", "b", "a"], find_cycle({("a", "b"), ("b", "a")}))

    def test_exceptions_still_exist(self) -> None:
        stale = sorted(_EXCEPTIONS - scan(_LIB))
        self.assertEqual([], stale, f"例外列已無 import，同 commit 刪列：{stale}")

    def test_baseline_rows_point_at_real_files_and_packages(self) -> None:
        bad = [(f, t) for f, t in sorted(_BASELINE | _EXCEPTIONS)
               if not (_LIB / f).is_file() or not _is_pkg(_LIB, t)]
        self.assertEqual([], bad)


class TestScannerCatchesEveryImportShape(unittest.TestCase):
    """鎖本身要能紅：在拋棄式目錄造兩個套件，逐種 import 形態驗掃描器抓得到。"""

    def _lib(self, tmp: str, body: str, rel: str = "pa/mod.py") -> Path:
        lib = Path(tmp)
        for pkg in ("pa", "pb"):
            (lib / pkg).mkdir()
            (lib / pkg / "__init__.py").write_text("", encoding="utf-8")
        (lib / "flat.py").write_text("X = 1\n", encoding="utf-8")
        target = lib / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        return lib

    def _scan(self, body: str, rel: str = "pa/mod.py") -> set[tuple[str, str]]:
        with tempfile.TemporaryDirectory() as tmp:
            return scan(self._lib(tmp, body, rel))

    def test_each_cross_package_shape_is_red(self) -> None:
        shapes = {
            "from_pkg_mod": "from lib.pb import holder\n",
            "from_pkg_only": "from lib import pb\n",
            "import_dotted": "import lib.pb.holder\n",
            "tools_prefix": "from tools.lib.pb import holder\n",
            "lazy_in_function": "def f():\n    from lib.pb import holder\n",
            "relative_to_lib_root": "from ... import pb\n",
            "relative_dotted": "from ...pb import holder\n",
        }
        rel = "pa/sub/mod.py"
        for name, body in shapes.items():
            with self.subTest(shape=name):
                got = self._scan(body, rel)
                self.assertEqual({(rel, "pb")}, got, f"{name} 應判違規：{body!r}")

    def test_allowed_shapes_stay_green(self) -> None:
        allowed = [
            "import os\nimport json\n",
            "from lib import flat\n",
            "from lib.flat import X\n",
            "from . import sibling\n",
            "from .sibling import y\n",
            "from lib.pa import sibling\n",
            "import lib.pa.sibling\n",
            "import numpy\n",
        ]
        for body in allowed:
            with self.subTest(body=body):
                self.assertEqual(set(), self._scan(body))

    def test_guidance_names_the_fix_and_the_ssot(self) -> None:
        text = _guidance({("pa/mod.py", "pb")})
        for needle in ("扁平單檔", "CLI", "Root_Layout_and_Module_Placement.md"):
            self.assertIn(needle, text)


class TestRealRepoSnapshot(unittest.TestCase):
    """真 repo 母體：確認鎖掃得到東西（不是掃空氣而假綠）。"""

    def test_scan_actually_sees_the_real_packages(self) -> None:
        pkgs = [p.name for p in _LIB.iterdir() if _is_pkg(_LIB, p.name)]
        self.assertGreaterEqual(len(pkgs), 5, f"tools/lib 套件數異常少：{pkgs}")


if __name__ == "__main__":
    unittest.main()
