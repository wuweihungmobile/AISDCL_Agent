"""證據時效（TCS-WorkProgress REQ-WP-125）：PASS 帳列早於受測程式／案例的實質改動＝證據過期。

SOURCES 機械推導（`sources_of`）：案例模組與它匯入的 `cases/` 輔助模組（遞迴），加上這些檔的
`import`（含函式內與字串內嵌的程式）指到的產品模組、字串常數指到的 CLI／hook 腳本，以及 CLI 同名套件
裡與字串常數同名的子模組（`sessionctl.py` ＋ `"handoff"` ⇒ `lib/sessionctl/handoff.py`）。推不到的用模組
常數（或案例函式屬性）`FRESHNESS_SOURCES` 手寫補上。只取直接相依、不做產品端傳遞閉包（否則任一共用件改動全表過期）；
`lib/realverify` 的載具基礎設施（`_HARNESS`）不算受測物。

實質改動的判準與歷史查詢在扁平單檔 `lib/rv_change_history.py`（openitems 也用同一份）。
"""  # noqa: E501

from __future__ import annotations

import ast
import inspect
import re
import sys
from pathlib import Path

from lib.rv_change_history import History, top_level_slice, used_names

from .sandbox import REPO

_PKG = "lib.realverify.cases"
_HARNESS = frozenset(
    "__init__ cli driver runner sandbox sched sched_s4u s4u_pace_job leases leases_undo "
    "leases_discover snapshot transcript fakeclaude interactive ledger sweep_legacy "
    "ui_capture".split()
)
_SCRIPT_DIRS = ("tools", "tools/probe", "tools/lib", ".claude/hooks")
_SCRIPT_RE = re.compile(r"[\w./-]+\.(?:py|ps1|sh)\b")
_EMBEDDED_RE = re.compile(
    r"(?:^|[;\n])\s*(?:from\s+((?:lib|autoclaude)(?:\.\w+)*)\s+import\s+([\w ,]+)"
    r"|import\s+((?:lib|autoclaude)(?:\.\w+)+))"
)
_CACHE: dict[str, tuple[str, ...]] = {}
_TREES: dict[str, ast.Module] = {}
_REFS: dict[tuple[str, frozenset[str] | None], tuple[list, set[str]]] = {}


# ------------------------------------------------------------------ SOURCES 推導
def _module_file(dotted: str) -> str | None:
    """`lib.x.y`／`autoclaude.x`／裸名 → repo 相對路徑；不是本 repo 的模組回 None。"""
    parts = dotted.split(".")
    if parts[0] == "lib":
        bases = [Path("tools", *parts)]
    elif parts[0] == "autoclaude":
        bases = [Path("AutoClaude", *parts)]
    else:
        bases = [Path("tools", "lib", *parts), Path("tools", *parts)]
    for base in bases:
        for cand in (base.with_suffix(".py"), base / "__init__.py"):
            if (REPO / cand).is_file():
                return cand.as_posix()
    return None


def _from_imports(module: str, names: list[str]) -> list[str]:
    out = []
    for name in names:
        hit = _module_file(f"{module}.{name}")
        out.append(hit or _module_file(module))
    return [p for p in out if p]


def _resolve_relative(here: str, level: int, module: str | None) -> str:
    base = here.split(".")[:-level]
    return ".".join([*base, *([module] if module else [])])


def _references(rel: str, symbols: frozenset[str] | None) -> tuple[list, set[str]]:
    if (rel, symbols) not in _REFS:
        _REFS[rel, symbols] = _scan(rel, symbols)
    return _REFS[rel, symbols]


def _scan(rel: str, symbols: frozenset[str] | None) -> tuple[list, set[str]]:
    """單一檔案（或其中 `symbols` 的切片）指到的 `(repo 檔, 需要的名稱|None)` 與字串常數。"""
    tree = _TREES.get(rel)
    if tree is None:
        tree = _TREES[rel] = ast.parse((REPO / rel).read_text(encoding="utf-8"))
    dotted = rel.removeprefix("tools/").removesuffix(".py").replace("/", ".")
    nodes = tree.body if symbols is None else top_level_slice(tree, symbols)
    used = used_names(nodes)
    attrs: dict[str, set[str]] = {}
    attr_bases: set[int] = set()
    bare: set[str] = set()
    for top in nodes:
        for n in ast.walk(top):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                attrs.setdefault(n.value.id, set()).add(n.attr)
                attr_bases.add(id(n.value))
        bare.update(n.id for n in ast.walk(top)
                    if isinstance(n, ast.Name) and id(n) not in attr_bases)
    imports = [n for top in nodes for n in ast.walk(top)
               if isinstance(n, (ast.Import, ast.ImportFrom))]
    if symbols is not None:  # 切片：頂層 import 只取切片真的用到的名字
        imports += [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))
                    and any((a.asname or a.name.split(".")[0]) in used for a in n.names)]
    out: list = []
    for node in imports:
        if isinstance(node, ast.Import):
            out += [(p, None) for a in node.names if (p := _module_file(a.name))]
            continue
        mod = (_resolve_relative(dotted, node.level, node.module) if node.level
               else node.module or "")
        for a in node.names:
            local = a.asname or a.name
            if symbols is not None and node in tree.body and local not in used:
                continue
            sub = _module_file(f"{mod}.{a.name}")
            if sub:  # 匯入的是整個模組：只用屬性存取時，需要的名稱＝那些屬性
                want = None if local in bare or local not in attrs else frozenset(attrs[local])
                out.append((sub, want))
            elif (p := _module_file(mod)):
                out.append((p, frozenset({a.name})))
    texts = {n.value for top in nodes for n in ast.walk(top)
             if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    for text in texts:
        for mod, names, plain in _EMBEDDED_RE.findall(text):
            if plain:
                out += [(p, None) for p in [_module_file(plain)] if p]
            else:
                picked = [n.split()[0] for n in names.split(",") if n.split()]
                out += [(p, None) for p in _from_imports(mod, picked)]
        if "\n" in text or len(text) > 200:
            continue
        for ref in _SCRIPT_RE.findall(text):
            cands = [ref] if "/" in ref else [f"{d}/{ref}" for d in _SCRIPT_DIRS]
            out += [(c, None) for c in cands if (REPO / c).is_file()]
    if "autoclaude" in texts and "-m" in texts:  # 真起引擎行程（`python -m autoclaude`）
        out.append(("AutoClaude/autoclaude", None))
    return out, texts


def _is_case_helper(rel: str) -> bool:
    return rel.startswith("tools/lib/realverify/cases/") and not rel.endswith("__init__.py")


def _is_product(rel: str) -> bool:
    if rel.startswith("tools/tests/") or rel.endswith("/__init__.py"):
        return False
    if rel.startswith("tools/lib/realverify/"):
        return rel.count("/") == 3 and Path(rel).stem not in _HARNESS
    return True


def derive(case_file: str) -> tuple[str, ...]:
    """案例模組（repo 相對路徑）→ SOURCES 規格（排序）。

    規格＝`路徑`（整檔）或 `路徑::名稱,名稱`（`cases/` 輔助模組只算用到的定義：別人案例的改動
    不該讓借它一個工具函式的案例過期）。"""
    if case_file in _CACHE:
        return _CACHE[case_file]
    want: dict[str, frozenset[str] | None] = {case_file: None}
    queue, found, texts = [case_file], set(), set()
    while queue:
        rel = queue.pop()
        refs, strings = _references(rel, want[rel])
        texts |= strings
        for f, names in refs:
            if _is_case_helper(f):
                have = want.get(f, frozenset())
                merged = None if have is None or names is None else have | names
                if f not in want or merged != have:
                    want[f] = merged
                    queue.append(f)
            elif f != case_file and _is_product(f):
                found.add(f)
    for cli in [f for f in found if re.fullmatch(r"tools/\w+\.py", f)]:
        pkg = f"tools/lib/{Path(cli).stem}"
        found.update(f"{pkg}/{t}.py" for t in texts
                     if re.fullmatch(r"\w+", t) and t != "__init__"
                     and (REPO / pkg / f"{t}.py").is_file() and _is_product(f"{pkg}/{t}.py"))
    specs = [f if names is None else f"{f}::{','.join(sorted(names))}"
             for f, names in want.items()]
    out = tuple(sorted([*specs, *found]))
    _CACHE[case_file] = out
    return out


def _written_in(fn) -> str:
    """案例本體寫在哪個模組：`px()` 之類的登記裝飾器回傳的包裝函式 `__module__` 是裝飾器所在模組，
    要沿閉包找回原函式，否則 RV-PX 全家都指到 `prd_px_lib`、推不到受測產品。"""
    for cell in getattr(fn, "__closure__", None) or ():
        inner = cell.cell_contents
        if inspect.isfunction(inner) and inner.__module__.startswith(_PKG + "."):
            return _written_in(inner)
    return getattr(fn, "__module__", "") or ""


def _extra_of(fn, mod) -> tuple[str, ...]:
    """`FRESHNESS_SOURCES`：案例函式屬性（沿 `__wrapped__`）優先，其次模組常數。"""
    while fn is not None:
        if "FRESHNESS_SOURCES" in getattr(fn, "__dict__", {}):
            return tuple(vars(fn)["FRESHNESS_SOURCES"])
        fn = getattr(fn, "__wrapped__", None)
    return tuple(getattr(mod, "FRESHNESS_SOURCES", ()) or ())


def sources_of(fn) -> tuple[str, ...]:
    """案例函式的有效 SOURCES：推導結果＋手寫（`SOURCES`／`FRESHNESS_SOURCES`）。
    非 `cases/` 的函式只有手寫值。"""
    name = _written_in(fn)
    mod = sys.modules.get(name)
    declared = (*(getattr(mod, "SOURCES", ()) or ()), *_extra_of(fn, mod))
    if not name.startswith(_PKG + ".") or mod is None:
        return declared
    rel = Path(mod.__file__).resolve().relative_to(REPO.resolve()).as_posix()
    return tuple(sorted({*derive(rel), *declared}))


def case_sources(case_id: str) -> tuple[str, ...]:
    """登記表裡案例的有效 SOURCES；沒登記回空。"""
    from .cases import discover  # noqa: PLC0415 — 重（匯入全部案例模組）、僅被呼叫時才載

    case = discover().get(case_id)
    return sources_of(case.fn) if case else ()


def expired(root: Path, verdicts: dict[str, dict]) -> tuple[str, str, dict[str, tuple]]:
    """`coverage_ledger.judge` 的結果 → `(status, reason, {案例: (PASS 時戳, 改動時間, 檔)})`。

    只看目前判 PASS 的案例：最近一次 PASS 帳列早於其 SOURCES 最後一次實質提交即過期。
    `status` 非 `ok` 時清單為空——`unknown` 由呼叫端 fail-closed。"""
    out: dict[str, tuple] = {}
    with History(root) as history:
        if history.status == "ok":
            for cid, v in verdicts.items():
                if v["result"] != "pass":
                    continue
                hit = history.latest(case_sources(cid))
                if hit and v["last_pass"].ts < hit[0]:
                    out[cid] = (v["last_pass"].ts_text, *hit)
        return history.status, history.reason, out
