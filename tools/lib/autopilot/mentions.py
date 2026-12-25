"""合入前快檢的第二種挑法：測試把被改的檔當文字讀（OI-20261225-009）。

WHY：`linuxleg.affected_tests` 只看 import。讀原始碼文字、數行數、比對腳本內容的測試，以及
子專案自己的 pytest，它挑不到，紅要到全套或 GitHub 預跑才現形（2026-12-25 同批兩次）。
判準＝測試檔原始碼提到被改檔的檔名（含副檔名）；只在註解裡提到也算，寧可多跑。
太常見的檔名改比對完整相對路徑，免得把整批測試拉進來。樹上不只一個檔叫這個名字時（`runner.py`、
`sandbox.py`），測試還要提到它的上層目錄名才算：不分這層會把另一個套件最慢的那批測試拉進來。

只給快檢用；Linux 腿的挑法不動（它有檔數上限，加料會擠掉原本會跑的檔）。
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

#: 只寫檔名分不出是哪一個的常見檔名（小寫比對）。
COMMON_NAMES = frozenset({
    "readme.md", "skill.md", "claude.md", "__init__.py", "__main__.py", "conftest.py", "main.py",
    "settings.json", "pyproject.toml", "package.json", ".gitignore", ".gitattributes",
})

ROOT_TESTS = "tools/tests"
#: (子專案根, 測試目錄)。不限改到子專案才看：根層的檔也會被子專案的測試讀。
SUBPROJECTS: tuple[tuple[str, str], ...] = (
    ("AISDLC_SDD/", "AISDLC_SDD/scripts/tests"),
    ("AutoClaude/", "AutoClaude/tests"),
)
#: 住在子專案、掃的卻是根層全樹的測試（從檔名看不出來，2026-12-25 送到 GitHub 才現形）：每次都跑。
ROOT_SCANNERS = ("AISDLC_SDD/scripts/tests/test_ci_paths_cover_root_consumers.py",)
#: 要外部服務或量效能的目錄，快檢不挑；同類的個別測試靠 `-m` 濾掉。
_SKIPPED_DIRS = ("AutoClaude/tests/perf/",)
_AUTOCLAUDE_ARGS = ("-p", "no:xdist", "-o", "addopts=", "-m", "not pg_real and not perf")


#: 一條判準＝(要出現的字串們之一, 另外也要出現的上層目錄名)。
Rule = tuple[re.Pattern[str], re.Pattern[str] | None]


def _shared_names(tree: Path, changed: Sequence[str]) -> set[str]:
    """不只一個檔在用的檔名（含本次刪掉的）。樹不是 git 庫＝當作都不重名，寧可多跑。"""
    got = subprocess.run(["git", "-C", str(tree), "ls-files", "-z"], capture_output=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    known = got.stdout.decode("utf-8", "replace").split("\0") if got.returncode == 0 else []
    count = Counter(PurePosixPath(p).name for p in {*known, *changed} if p)
    return {name for name, n in count.items() if n > 1}


def _rules(changed: Sequence[str], shared: set[str], root: str = "") -> list[Rule]:
    plain: set[str] = set()
    rules: list[Rule] = []
    for rel in changed:
        path = PurePosixPath(rel)
        short = rel.removeprefix(root)
        if path.name.lower() in COMMON_NAMES:
            plain.update({rel, short} if "/" in short else {rel})
        elif path.name in shared and path.parent.name:
            parent = re.compile(
                rf"(?<![^\W_]){re.escape(path.parent.name)}(?![^\W_])", re.IGNORECASE)
            rules.append((_exact({path.name}), parent))
        else:
            plain.add(path.name)
    return [*rules, (_exact(plain), None)] if plain else rules


def _exact(needles: set[str]) -> re.Pattern[str]:
    # 前後不得接識別字：`gate.py` 不算提到 `quota_gate.py`
    body = "|".join(map(re.escape, sorted(needles)))
    return re.compile(rf"(?<![\w-])(?:{body})(?![\w-])")


def _hits(tree: Path, files: Sequence[Path], rules: Sequence[Rule]) -> list[str]:
    out = []
    for p in files if rules else ():
        text = p.read_text(encoding="utf-8", errors="replace")
        if any(name.search(text) and (parent is None or parent.search(text))
               for name, parent in rules):
            out.append(p.relative_to(tree).as_posix())
    return out


def items(tree: Path, changed: Sequence[str]) -> list[str]:
    """快檢要加跑的項目：根層回模組名，子專案回 repo 相對的 pytest 檔。"""
    tree = Path(tree)
    shared = _shared_names(tree, changed)
    root = sorted((tree / ROOT_TESTS).glob("test_*.py"))
    out = [PurePosixPath(f).stem for f in _hits(tree, root, _rules(changed, shared))]
    for sub, tests in SUBPROJECTS:
        files = sorted((tree / tests).rglob("test_*.py"))
        picked = {c for c in changed if c.startswith(f"{tests}/") and (tree / c) in files}
        picked.update(_hits(tree, files, _rules(changed, shared, sub)))
        out += sorted(f for f in picked if not f.startswith(_SKIPPED_DIRS))
    return [*out, *(f for f in ROOT_SCANNERS if f not in out and (tree / f).is_file())]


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
