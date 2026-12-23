"""證據時效的歷史面（REQ-WP-125）：「受測規格最後一次實質提交在何時」，只依賴 git 與標準庫。

扁平單檔放在 `tools/lib/`：覆蓋表（realverify）與 `scan --stale-pass`（openitems）要用同一份判準，
而 openitems 不得 import realverify（套件邊界鎖，OI-20261208-018）。SOURCES 的推導留在
`realverify/coverage_freshness.py`。

實質改動（`is_substantive`）：`.py` 比 AST（去 docstring；註解、排版、`noqa` 不算）；其他檔比
「去空行與 `#` 註解行」後的內容。只看已提交的歷史（committer 時間），未提交的改動不算。
淺層 clone 或 git 失效 ⇒ `unknown`，呼叫端不得當成「新鮮」。
"""

from __future__ import annotations

import ast
import subprocess
from datetime import datetime
from pathlib import Path

from lib import git_paths

_LOG_SCOPE = ("tools", ".claude/hooks", "AutoClaude/autoclaude")


def defined_names(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
    return []


def used_names(nodes) -> set[str]:
    return {n.id for top in nodes for n in ast.walk(top) if isinstance(n, ast.Name)}


def top_level_slice(tree: ast.Module, symbols: frozenset[str]) -> list[ast.stmt]:
    """頂層定義中 `symbols` 與它們（同檔內遞迴）引用到的那些敘述，依原檔順序。"""
    by_name: dict[str, list[ast.stmt]] = {}
    for node in tree.body:
        for name in defined_names(node):
            by_name.setdefault(name, []).append(node)
    queue, seen, picked = list(symbols), set(), set()
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        for node in by_name.get(name, []):
            picked.add(id(node))
            queue.extend(used_names([node]))
    return [n for n in tree.body if id(n) in picked]


# ------------------------------------------------------------------ 實質改動判準
def _parsed(path: str, blob: bytes) -> ast.Module | str:
    """比較用的正規形：`.py`＝去 docstring 的 AST；語法錯或其他檔＝文字（去空行與 `#` 註解行）。"""
    text = blob.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if not path.endswith(".py"):
        lines = (ln.strip() for ln in text.split("\n"))
        return "\n".join(ln for ln in lines if ln and not ln.startswith("#"))
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return text
    _strip_docstrings(tree)
    return tree


def _strip_docstrings(node: ast.AST) -> None:
    """只沿敘述往下走（docstring 只出現在 module／class／def 的第一句），不掃運算式子樹。"""
    body = getattr(node, "body", None)
    if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        node.body = body[1:] or [ast.Pass()]
    for field in ("body", "orelse", "finalbody", "handlers", "cases"):
        for child in getattr(node, field, None) or ():
            if isinstance(child, ast.AST):
                _strip_docstrings(child)


def _dump(form: ast.Module | str, symbols: frozenset[str] | None) -> str:
    if isinstance(form, str):
        return form
    if symbols is not None:
        form = ast.Module(body=top_level_slice(form, symbols), type_ignores=[])
    return ast.dump(form)


def is_substantive(path: str, old: bytes | None, new: bytes | None,
                   symbols: frozenset[str] | None = None) -> bool:
    """同一檔兩版內容是否有實質差異（`None`＝該版沒有這個檔；`symbols`＝只看那些定義的切片）。"""
    if old is None or new is None:
        return old is not new
    return _dump(_parsed(path, old), symbols) != _dump(_parsed(path, new), symbols)


class History:
    """單一 repo 的提交歷史查詢（`git cat-file --batch` 一個行程讀全部 blob）。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._cat: subprocess.Popen | None = None
        self._last: dict[str, datetime | None] = {}
        self._log_rows: list[tuple[str, str, list[str]]] | None = None
        self._index: dict[str, list[tuple[str, str, str]]] = {}
        self._forms: dict[tuple[str, str], ast.Module | str | None] = {}
        self._dumps: dict[tuple[str, str, frozenset[str] | None], str] = {}
        self.status, self.reason = self._probe()

    def _probe(self) -> tuple[str, str]:
        """`ok`／`n/a`（根本不是 git 工作樹：沙盒根）／`unknown`（淺層 clone、git 失效）。"""
        try:
            proc = git_paths.run(self.root, "rev-parse", "--is-shallow-repository")
        except (OSError, subprocess.SubprocessError) as exc:
            return "unknown", f"git 無法執行：{exc!r}"
        if proc.returncode != 0:
            if (self.root / ".git").exists():
                return "unknown", f"git rev-parse rc={proc.returncode}"
            return "n/a", "不是 git 工作樹"
        if proc.stdout.strip() != "false":
            return "unknown", "淺層 clone（歷史不完整）"
        return "ok", ""

    def _blob(self, spec: str) -> bytes | None:
        if self._cat is None:
            self._cat = subprocess.Popen(  # noqa: S603
                git_paths.git_argv(self.root, "cat-file", "--batch"), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._cat.stdin.write(spec.encode("utf-8") + b"\n")
        self._cat.stdin.flush()
        head = self._cat.stdout.readline().split()
        if not head or head[-1] == b"missing":
            return None
        data = self._cat.stdout.read(int(head[-1]) + 1)
        return data[:-1]

    def _log(self, only: str | None = None) -> list[tuple[str, str, list[str]]]:
        """提交 `(sha, committer 時間, 改到的檔)`，新到舊。受測範圍（`_LOG_SCOPE`）整段一次取回
        （逐檔各跑一次 `git log` 在本 repo 每次要上百毫秒）；範圍外的路徑才用 `only` 單查。"""
        if only is None and self._log_rows is not None:
            return self._log_rows
        proc = git_paths.run(self.root, "log", "--format=%x01%H%x09%cI", "--name-only",
                             "--no-renames", "--", *([only] if only else _LOG_SCOPE))
        if proc.returncode != 0:
            raise RuntimeError(f"git log rc={proc.returncode}：{proc.stderr[-200:]}")
        rows = []
        for chunk in proc.stdout.split("\x01")[1:]:
            head, *files = [ln for ln in chunk.split("\n") if ln]
            sha, stamp = head.split("\t")
            rows.append((sha, stamp, files))
        if only is None:
            self._log_rows = rows
        return rows

    def _touches(self, path: str) -> list[tuple[str, str, str]]:
        """`path`（檔或目錄）的 `(sha, 時間, 檔)`，新到舊。"""
        if path not in self._index:
            prefix = path + "/"
            scoped = any(path == d or path.startswith(d + "/") for d in _LOG_SCOPE)
            self._index[path] = [(sha, stamp, f) for sha, stamp, files
                                 in self._log(None if scoped else path)
                                 for f in files if f == path or f.startswith(prefix)]
        return self._index[path]

    def _form(self, spec: str, path: str) -> ast.Module | str | None:
        if (spec, path) not in self._forms:
            blob = self._blob(spec)
            self._forms[spec, path] = None if blob is None else _parsed(path, blob)
        return self._forms[spec, path]

    def _changed(self, sha: str, path: str, symbols: frozenset[str] | None) -> bool:
        old = self._form(f"{sha}^:{path}", path)
        new = self._form(f"{sha}:{path}", path)
        if old is None or new is None:
            return old is not new
        return (self._dumped(f"{sha}^:{path}", path, symbols)
                != self._dumped(f"{sha}:{path}", path, symbols))

    def _dumped(self, spec: str, path: str, symbols: frozenset[str] | None) -> str:
        if (spec, path, symbols) not in self._dumps:
            self._dumps[spec, path, symbols] = _dump(self._form(spec, path), symbols)
        return self._dumps[spec, path, symbols]

    def last_change(self, spec: str) -> datetime | None:
        """規格（檔、目錄或 `路徑::名稱,…`）最後一次實質提交的時間；沒有提交過回 None。"""
        if spec not in self._last:
            path, sep, names = spec.partition("::")
            symbols = frozenset(names.split(",")) if sep else None
            self._last[spec] = next(
                (datetime.fromisoformat(stamp) for sha, stamp, f in self._touches(path)
                 if self._changed(sha, f, symbols)), None)
        return self._last[spec]

    def latest(self, paths) -> tuple[datetime, str] | None:
        """`paths`（規格）中最晚的實質改動 `(時間, 檔)`。"""
        hits = [(t, p.partition("::")[0]) for p in paths if (t := self.last_change(p)) is not None]
        return max(hits) if hits else None

    def close(self) -> None:
        if self._cat is not None:
            self._cat.stdin.close()
            self._cat.stdout.close()
            self._cat.wait(timeout=30)
            self._cat = None

    def __enter__(self) -> History:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
