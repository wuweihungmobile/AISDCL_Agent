"""讀價係數「單一家」靜態盤點（TCS-CtxThreshold REQ-CT-02；ADR-XPLAT-004 §2.24 D1）。

`tools/lib/**/*.py` 以 AST 掃描：任何名稱（`W_CR`、`READ_WEIGHT`、`RC`、`READ_W*`…）被賦以讀價數值
字面（0.1／0.05／0.025），或算式含「`0.1 *`／`* 0.1`」且另一運算元是上下文量（`c`、`ctx`、`cr`…）
的讀價用法，一律列為違規；白名單只有 `tools/lib/claude_price_weights.py` 的
〔係數表區塊 起／止〕之間。
本檔只有純函式、只讀檔、不 import sessionctl（量測套件不得反向依賴守衛碼）；固定上下文線盤點
（`--ctx-line-audit` 的其餘部分）由 CT-0 在本檔擴充。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

READ_PRICE_LITERALS = (0.1, 0.05, 0.025)
_NAME_RE = re.compile(r"^(W_CR|READ_WEIGHT|RC|READ_W\w*)$")
_CTX_RE = re.compile(r"^(c|ctx|cr|ctx_tokens|cache_read\w*|read_tokens?)$", re.IGNORECASE)
_ALLOWED_FILE = "claude_price_weights.py"
_BLOCK_BEGIN, _BLOCK_END = "〔係數表區塊 起〕", "〔係數表區塊 止〕"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _is_price(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and type(node.value) is float
            and node.value in READ_PRICE_LITERALS)


def _ident(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return str(node.slice.value)
    if isinstance(node, ast.Call):
        return _ident(node.func)
    return ""


def _targets(node: ast.AST):
    """`(目標節點, 值節點)` 逐元配對（元組賦值逐項拆開）。"""
    if isinstance(node, ast.Assign):
        pairs = [(t, node.value) for t in node.targets]
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        pairs = [(node.target, node.value)]
    else:
        return
    for tgt, val in pairs:
        pair = (isinstance(tgt, ast.Tuple) and isinstance(val, ast.Tuple)
                and len(tgt.elts) == len(val.elts))
        if pair:
            yield from zip(tgt.elts, val.elts, strict=True)
        else:
            yield tgt, val


def _allowed_lines(path: Path, rel: str, text: str) -> range:
    if not rel.endswith(_ALLOWED_FILE):
        return range(0)
    lines = text.splitlines()
    begin = next((i for i, ln in enumerate(lines, 1) if _BLOCK_BEGIN in ln), None)
    end = next((i for i, ln in enumerate(lines, 1) if _BLOCK_END in ln), None)
    return range(begin, end + 1) if begin and end and begin < end else range(0)


def _scan_file(path: Path, rel: str) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    allowed, out = _allowed_lines(path, rel, text), []
    for node in ast.walk(tree):
        hits: list[tuple[int, str]] = []
        for tgt, val in _targets(node):
            if isinstance(tgt, ast.Name) and _NAME_RE.match(tgt.id) and _is_price(val):
                hits.append((tgt.lineno, f"{tgt.id} 被賦以讀價字面 {val.value}"))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for price, other in ((node.left, node.right), (node.right, node.left)):
                if _is_price(price) and _CTX_RE.match(_ident(other)):
                    hits.append((node.lineno, f"算式含讀價字面 {price.value} × 上下文量"))
        out += [f"{rel}:{ln} {why}" for ln, why in hits if ln not in allowed]
    return out


def coefficient_literals(root=None) -> list[str]:
    """`tools/lib/**/*.py` 內違反「讀價單一家」者，每筆 `相對路徑:行 說明`；乾淨＝空串列。
    `root`＝含 `tools/lib` 的樹根（預設本 repo；測試植入用 tmp 樹）。"""
    base = Path(root) if root is not None else repo_root()
    lib = base / "tools" / "lib"
    out: list[str] = []
    for path in sorted(lib.rglob("*.py")):
        out += _scan_file(path, path.relative_to(lib).as_posix())
    return out
