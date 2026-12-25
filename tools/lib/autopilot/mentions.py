"""合入前快檢的第二種挑法：測試把被改的檔當文字讀（OI-20261225-009）。

WHY：`linuxleg.affected_tests` 只看 import。讀原始碼文字、數行數、比對腳本內容的測試，以及
子專案自己的 pytest，它挑不到，紅要到全套或 GitHub 預跑才現形（2026-12-25 同批兩次）。
判準＝測試檔原始碼提到被改檔的檔名（含副檔名）；只在註解裡提到也算，寧可多跑。
太常見的檔名改比對完整相對路徑，免得把整批測試拉進來。

只給快檢用；Linux 腿的挑法不動（它有檔數上限，加料會擠掉原本會跑的檔）。
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

#: 只寫檔名分不出是哪一個的常見檔名（小寫比對）。
COMMON_NAMES = frozenset({
    "readme.md", "skill.md", "claude.md", "__init__.py", "__main__.py", "conftest.py", "main.py",
    "settings.json", "pyproject.toml", "package.json", ".gitignore", ".gitattributes",
})

ROOT_TESTS = "tools/tests"
#: (子專案根, 觸發前綴, 測試目錄)。根層測試每次都看，子專案的要改到自己的範圍才看。
SUBPROJECTS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("AISDLC_SDD/", ("AISDLC_SDD/scripts/",), "AISDLC_SDD/scripts/tests"),
    ("AutoClaude/", ("AutoClaude/tools/", "AutoClaude/tests/"), "AutoClaude/tests"),
)
#: 要外部服務或量效能的目錄，快檢不挑；同類的個別測試靠 `-m` 濾掉。
_SKIPPED_DIRS = ("AutoClaude/tests/perf/",)
_AUTOCLAUDE_ARGS = ("-p", "no:xdist", "-o", "addopts=", "-m", "not pg_real and not perf")


def _pattern(changed: Sequence[str], root: str = "") -> re.Pattern[str] | None:
    needles: set[str] = set()
    for rel in changed:
        name = PurePosixPath(rel).name
        if name.lower() not in COMMON_NAMES:
            needles.add(name)
            continue
        short = rel.removeprefix(root)
        needles.update({rel, short} if "/" in short else {rel})
    if not needles:
        return None
    # 前後不得接識別字：`gate.py` 不算提到 `quota_gate.py`
    return re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(needles)))})(?![\w-])")


def _hits(tree: Path, files: Sequence[Path], pattern: re.Pattern[str] | None) -> list[str]:
    if pattern is None:
        return []
    return [p.relative_to(tree).as_posix() for p in files
            if pattern.search(p.read_text(encoding="utf-8", errors="replace"))]


def items(tree: Path, changed: Sequence[str]) -> list[str]:
    """快檢要加跑的項目：根層回模組名，子專案回 repo 相對的 pytest 檔。"""
    tree = Path(tree)
    root = sorted((tree / ROOT_TESTS).glob("test_*.py"))
    out = [PurePosixPath(f).stem for f in _hits(tree, root, _pattern(changed))]
    for sub, prefixes, tests in SUBPROJECTS:
        mine = [c for c in changed if c.startswith(prefixes)]
        if not mine:
            continue
        files = sorted((tree / tests).rglob("test_*.py"))
        picked = {c for c in mine if c.startswith(f"{tests}/") and (tree / c) in files}
        picked.update(_hits(tree, files, _pattern(mine, sub)))
        out += sorted(f for f in picked if not f.startswith(_SKIPPED_DIRS))
    return out


def pytest_call(tree: Path, python: str, unit: str,
                env: Mapping[str, str]) -> tuple[list[str], Path, dict[str, str]]:
    """pytest 項目的 `(argv, cwd, env)`：AutoClaude 在子專案根跑，其餘在 repo 根。"""
    tree = Path(tree)
    env = dict(env)
    argv = [python, "-m", "pytest", unit, "-q", "-p", "no:cacheprovider"]
    if not unit.startswith(("AutoClaude/", "AISDLC_SDD/")):
        return argv, tree, env
    # 子專案有自己的 `tools`／`lib`，根層的搜尋路徑不得蓋過去
    ours = {str(tree / ROOT_TESTS), str(tree / "tools")}
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and p not in ours)
    if not unit.startswith("AutoClaude/"):
        return argv, tree, env
    argv[3] = unit.removeprefix("AutoClaude/")
    # 全域 addopts 是 `-n auto`：快檢已經按檔平行，裡面再開一層只會互搶
    return [*argv, *_AUTOCLAUDE_ARGS], tree / "AutoClaude", env


def passed(unit: str, rc: int) -> bool:
    """AutoClaude 檔的案例可能全被 `-m` 濾掉（rc 5＝沒有可跑的），不算紅。"""
    return rc == 0 or (rc == 5 and unit.startswith("AutoClaude/"))
