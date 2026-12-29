"""讀價係數「單一家」靜態盤點（TCS-CtxThreshold REQ-CT-02；ADR-XPLAT-004 §2.24 D1）。

`tools/lib/**/*.py` 以 AST 掃描：任何名稱（`W_CR`、`READ_WEIGHT`、`RC`、`READ_W*`…）被賦以讀價數值
字面（0.1／0.05／0.025），或算式含「`0.1 *`／`* 0.1`」且另一運算元是上下文量（`c`、`ctx`、`cr`…）
的讀價用法，一律列為違規；白名單只有 `tools/lib/claude_price_weights.py` 的
〔係數表區塊 起／止〕之間。
本檔只有純函式、只讀檔、不 import sessionctl（量測套件不得反向依賴守衛碼）；下半部是固定上下文線
盤點（REQ-CT-12）：`tools/lib/**`、`.claude/agents/**`、根 `CLAUDE.md` 派工段裡所有「上下文 ≥ N 即
停／即換」，白名單＝兩條品質硬線與成本判準參數鍵；`run()` 是
`waste_census --ctx-line-audit` 的本體。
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


# ───────────────────────────────────────────────── 固定上下文線盤點（REQ-CT-12；R-4.5.15-1）
#: 白名單鍵（合法的「上下文 ≥ N」來源）：品質硬線兩條＋成本判準的參數（B／S_sub 穩態、冷續棒臨界、
#: 保溫下限、新 session 起始上下文 c0＝都不是停線）；退役鍵只准出現在「已退役」出聲處。
HARD_KEYS = ("AUTOSDD_SWITCH_HARD_CTX_TOKENS", "AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS")
COST_KEYS = ("AUTOSDD_SWITCH_STEADY_CTX_TOKENS", "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS",
             "AUTOSDD_RESUME_AGENT_TOKENS", "AUTOSDD_KEEPWARM_MIN_CTX_TOKENS",
             "AUTOSDD_SWITCH_FRESH_CTX_TOKENS")
RETIRED_KEYS = ("AUTOSDD_WATCH_AGENT_CTX_TOKENS",)
ALLOWED_KEYS = HARD_KEYS + COST_KEYS + RETIRED_KEYS
MIN_FIXED_LINE = 100_000   # 比較對象是 ≥ 這個字面數值 ⇒ 視為固定線（比它小的是技術閾值，如 5_000）
_KEY_RE = re.compile(r"^AUTOSDD_[A-Z_]*(?:CTX|AGENT)_?[A-Z_]*TOKENS$")
_CTX_NAME_RE = re.compile(
    r"^(ctx|ctx_tokens|context_tokens|ctx_now|used_tokens|used|held|peak_ctx)$")
#: 比較對象的文字含這些詞＝成本判準／硬線本身（合法）；含下列鍵形詞而不在其中＝非白名單的線。
_OK_WORDS = ("hard", "steady", "rent", "boundary", "ctx_max", "resume_agent")
_KEYISH_RE = re.compile(r"CTX_TOKENS|AGENT_TOKENS|_KEY\b|threshold\(|environ", re.IGNORECASE)
_STOP_VERBS = r"(?:停手|停止|停下|換\s*session|換手|換新|交棒|收手)"
_DOC_RES = (
    re.compile(r"(?:到|超過|達到?|逾|≥|>=)\s*\**\s*\d+(?:\.\d+)?\s*萬\s*\**\s*(?:token|tokens)?"
               r"[^。\n]{0,10}?" + _STOP_VERBS, re.IGNORECASE),
    re.compile(r"在\s*\**\s*\d+(?:\.\d+)?\s*萬[^。\n]{0,12}(?:叫醒|停掉|停手)"),
)
_DOC_OK_WORDS = ("硬線", "HARD_CTX")


def _side_is_ctx(node: ast.AST) -> bool:
    return bool(_CTX_NAME_RE.match(_ident(node)))


def _line_why(cmp: ast.Compare) -> str | None:
    """`ctx ≥ X` 型比較（ctx 在左用 ≥／>，在右用 ≤／<）的違規理由；合法或不是這型 ⇒ None。"""
    other = None
    if _side_is_ctx(cmp.left) and isinstance(cmp.ops[0], (ast.GtE, ast.Gt)):
        other = cmp.comparators[0]
    elif _side_is_ctx(cmp.comparators[0]) and isinstance(cmp.ops[0], (ast.LtE, ast.Lt)):
        other = cmp.left
    if other is None:
        return None
    if isinstance(other, ast.Constant) and isinstance(other.value, (int, float)) \
            and not isinstance(other.value, bool):
        return (f"上下文與固定數值 {other.value:,.0f} 比較（上下文大小不是停／換的理由）"
                if other.value >= MIN_FIXED_LINE else None)
    text = ast.unparse(other)
    if any(w in text.lower() for w in _OK_WORDS):
        return None
    return f"上下文與非白名單的線比較（{text}）" if _KEYISH_RE.search(text) else None


def _scan_lines(path: Path, rel: str, allowed: dict[str, int]) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and (why := _line_why(node)):
            out.append(f"{rel}:{node.lineno} {why}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and _KEY_RE.match(node.value):
            if node.value in ALLOWED_KEYS:
                allowed[node.value] = allowed.get(node.value, 0) + 1
            else:
                out.append(f"{rel}:{node.lineno} 非白名單的上下文線環境鍵 {node.value}")
    return out


def _dispatch_section(text: str) -> list[tuple[int, str]]:
    """根 CLAUDE.md 的〈派工模型〉段（含標題行，到下一個同級或更高級標題前）：`(行號, 行)`。"""
    lines, start, level = text.splitlines(), None, 0
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,6})\s", ln)
        if start is None:
            if m and "派工模型" in ln:
                start, level = i, len(m.group(1))
        elif m and len(m.group(1)) <= level:
            return [(j + 1, lines[j]) for j in range(start, i)]
    return [] if start is None else [(j + 1, lines[j]) for j in range(start, len(lines))]


def _scan_doc(rel: str, numbered: list[tuple[int, str]]) -> list[str]:
    out = []
    for no, line in numbered:
        if any(w in line for w in _DOC_OK_WORDS):
            continue
        if any(rx.search(line) for rx in _DOC_RES):
            out.append(f"{rel}:{no} 文字規則含「上下文 N 萬即停／即換」：{line.strip()[:60]}")
    return out


def fixed_lines(root=None) -> dict:
    """固定上下文線盤點：`{"violations": ["相對路徑:行 說明", …], "allowed": {白名單鍵: 次數}}`。
    掃 `tools/lib/**/*.py`（AST：`ctx ≥ 字面／非白名單鍵` 比較、非白名單的上下文線環境鍵）、
    `.claude/agents/**/*.md`（全文）、根 `CLAUDE.md` 的〈派工模型〉段（文字規則）。"""
    base = Path(root) if root is not None else repo_root()
    lib, allowed, out = base / "tools" / "lib", {}, []
    for path in sorted(lib.rglob("*.py")):
        out += _scan_lines(path, "tools/lib/" + path.relative_to(lib).as_posix(), allowed)
    agents = base / ".claude" / "agents"
    for path in sorted(agents.rglob("*.md")) if agents.is_dir() else ():
        text = path.read_text(encoding="utf-8", errors="replace")
        out += _scan_doc(path.relative_to(base).as_posix(), list(enumerate(text.splitlines(), 1)))
    claude_md = base / "CLAUDE.md"
    if claude_md.is_file():
        text = claude_md.read_text(encoding="utf-8", errors="replace")
        out += _scan_doc("CLAUDE.md", _dispatch_section(text))
    return {"violations": out, "allowed": allowed}


def audit(root=None) -> dict:
    """`--ctx-line-audit` 的完整盤點＝讀價字面（REQ-CT-02）＋固定線（REQ-CT-12）；乾淨＝零違規。"""
    got = fixed_lines(root)
    return {"violations": coefficient_literals(root) + got["violations"], "allowed": got["allowed"]}


def run(root=None) -> int:
    """印盤點結果；rc 0＝零違規，rc 1＝有違規（逐筆指名檔:行）。"""
    base = Path(root) if root is not None else repo_root()
    got = audit(base)
    print(f"== 固定上下文線盤點（{base}）==")
    for key, n in sorted(got["allowed"].items()):
        print(f"   白名單 {key}：{n} 處")
    for row in got["violations"]:
        print(f"   VIOLATION {row}")
    print(f"CTX_LINE_AUDIT violations={len(got['violations'])}")
    return 1 if got["violations"] else 0
