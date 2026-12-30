"""任務書解析與主機端靜態覆驗（TCS §6）：只讀，不寫工作樹、不執行任何受測檔。"""
from __future__ import annotations

import ast
import contextlib
import fnmatch
import os
import re
import tempfile
from pathlib import Path

from . import providers
from .records import Config, Deps, Refused, Task

TASK_TYPES = ("search", "docs", "tests", "code", "design")
SIZES = ("S", "M", "L")
_SECRET = re.compile(r"sk-(?:cp|api|ant)-[A-Za-z0-9_-]{16,}|BEGIN [A-Z ]*PRIVATE KEY")
_CLAIM = re.compile(r"^\W*VERIFY_CLAIM\W*?:\W*(pass|fail|none)\b", re.MULTILINE)
_SUMMARY = re.compile(r"^\W*SUMMARY\W*?:", re.MULTILINE)


# ── 路徑規則 ─────────────────────────────────────────────────────────────
def path_matches(pattern: str, path: str) -> bool:
    """尾端 `/`＝整個目錄；否則 fnmatch（大小寫敏感）。"""
    return path.startswith(pattern) if pattern.endswith("/") else fnmatch.fnmatchcase(path, pattern)


#: 任何一層出現就擋：複審者讀那棵子樹時會自動載入的指令與工具設定。
_ANY_DEPTH = frozenset({".claude", "claude.md", "claude.local.md", ".mcp.json"})


def is_forbidden(path: str, forbidden: tuple[str, ...]) -> bool:
    """禁區比對不分大小寫（Windows 檔案系統）；不帶 `/` 的項目也涵蓋其下的檔。"""
    low = path.lower()
    if not _ANY_DEPTH.isdisjoint(low.split("/")):
        return True
    return any(low == f.lower().rstrip("/") or low.startswith(f.lower().rstrip("/") + "/")
               for f in forbidden)


def _overlaps(allow: str, forbidden: str) -> bool:
    a, f = allow.lower(), forbidden.lower()
    base = f.rstrip("/") + "/"
    if a.endswith("/"):
        return base.startswith(a) or a.startswith(base)
    if a.startswith(base):
        return True
    return fnmatch.fnmatchcase(f.rstrip("/"), a) or (f.endswith("/")
                                                     and fnmatch.fnmatchcase(base + "x.py", a))


# ── 任務書 ───────────────────────────────────────────────────────────────
def _bare(value: str) -> str:
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


def parse_task(path: str | os.PathLike) -> Task:
    """讀任務書 frontmatter；缺欄或值不合 → `bad_brief`，`allow` 碰禁區 → `forbidden_allow`。"""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        raise Refused("bad_brief", type(exc).__name__) from None
    parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) != 3 or parts[0].strip():
        raise Refused("bad_brief", "no_frontmatter")
    fields: dict[str, str] = {}
    verify: list[str] = []
    for line in parts[1].splitlines():
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or key.startswith("#"):
            continue
        if key == "verify":
            if _bare(value) not in ("", "-"):
                verify.append(value)
            fields["verify"] = fields.get("verify", "") + _bare(value)
        else:
            fields[key] = _bare(value)
    missing = [k for k in ("task_type", "size", "allow", "verify") if not fields.get(k)]
    if missing:
        raise Refused("bad_brief", "missing:" + ",".join(missing))
    kind, size = fields["task_type"], fields["size"]
    if kind not in TASK_TYPES or size not in SIZES:
        raise Refused("bad_brief", "bad_task_type_or_size")
    if kind in ("tests", "code") and not verify:
        raise Refused("bad_brief", "verify_required")
    allow = () if fields["allow"] == "-" else tuple(
        a.strip() for a in fields["allow"].split(",") if a.strip())
    if any(a.startswith(("/", "\\")) or ":" in a or ".." in a.split("/") for a in allow):
        raise Refused("bad_brief", "allow_must_be_repo_relative")
    cfg = providers.load_config(os.environ.get("AUTOSDD_EXTERNAL_PROVIDERS") or None)
    hit = [a for a in allow
           if is_forbidden(a, ()) or any(_overlaps(a, f) for f in cfg.forbidden)]
    if hit:
        raise Refused("forbidden_allow", ",".join(hit))
    try:
        priority = int(fields.get("priority") or 5)
    except ValueError:
        raise Refused("bad_brief", "priority") from None
    return Task(path=str(Path(path).resolve()), task_type=kind, size=size, allow=allow,
                verify=tuple(verify), body=parts[2].strip(), priority=priority,
                fake_scenario=fields.get("fake_scenario", ""))


# ── 靜態覆驗 ─────────────────────────────────────────────────────────────
def claim(report: str | None) -> str:
    found = _CLAIM.search(report or "")
    return found.group(1) if found else "none"


def _git(deps: Deps, repo: Path, index: str, *args: str, patch: bytes | None = None):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
    env["GIT_INDEX_FILE"] = index
    return deps.run(["git", "-C", str(repo), *args], capture_output=True, input=patch,
                    env=env, timeout=120)


def _changes(deps: Deps, repo: Path, base: str, index: str) -> list[tuple[str, str, str, str]]:
    """套進暫時索引後的 (舊模式, 新模式, 狀態, 路徑)。"""
    got = _git(deps, repo, index, "diff", "--cached", "--raw", "-z", "--no-renames", base)
    if got.returncode != 0:
        raise Refused("git_failed", "diff")
    tokens = got.stdout.decode("utf-8", "surrogateescape").split("\0")
    out = []
    for meta, path in zip(tokens[0::2], tokens[1::2]):
        old, new, _, _, status = meta.lstrip(":").split()
        out.append((old, new, status, path))
    return out


def _is_test(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")
                                     or "tests" in parts[:-1])


def _strength(source: bytes) -> tuple[int, int, int] | None:
    """(test 函式數, 跳過類標記數, 斷言數)；剖不動回 None。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    funcs = skips = asserts = 0
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            funcs += node.name.startswith("test")
            names += [_name(d) for d in node.decorator_list if not isinstance(d, ast.Call)]
        elif isinstance(node, ast.ClassDef):
            names += [_name(d) for d in node.decorator_list if not isinstance(d, ast.Call)]
        elif isinstance(node, ast.Assert):
            asserts += 1
        elif isinstance(node, ast.Call):
            called = _name(node.func)
            asserts += called.startswith("assert")
            names.append(called)
    skips = sum("skip" in n.lower() or "xfail" in n.lower() or n == "expectedFailure"
                for n in names)
    return funcs, skips, asserts


def _name(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _weakened(deps: Deps, repo: Path, base: str, index: str, status: str, path: str) -> bool:
    if status == "A" or not _is_test(path):
        return False
    if status == "D":
        return True
    old = _git(deps, repo, index, "show", f"{base}:{path}")
    new = _git(deps, repo, index, "show", f":{path}")
    if old.returncode != 0 or new.returncode != 0:
        return True
    before, after = _strength(old.stdout), _strength(new.stdout)
    if before is None:
        return False
    return (after is None or after[0] < before[0] or after[1] > before[1]
            or after[2] < before[2])


def _diff_reasons(deps: Deps, cfg: Config, task: Task, repo: Path, base: str,
                  patch: bytes) -> list[str]:
    found: set[str] = set()
    heads = re.findall(rb"^(?:diff --git|rename to|copy to) (.*)$", patch, re.MULTILINE)
    if any(re.search(rb"(^|[ /])\.\.($|[ /])", h) for h in heads):
        return ["forbidden_path"]
    with tempfile.TemporaryDirectory(prefix="autosdd_ea_index_") as tmp:
        index = str(Path(tmp) / "index")
        if (_git(deps, repo, index, "read-tree", base).returncode != 0
                or _git(deps, repo, index, "apply", "--cached", "--binary", "-",
                        patch=patch).returncode != 0):
            return ["apply_failed"]
        for old, new, status, path in _changes(deps, repo, base, index):
            if not any(path_matches(a, path) for a in task.allow):
                found.add("out_of_scope")
            if is_forbidden(path, cfg.forbidden):
                found.add("forbidden_path")
            if {old, new} & {"120000", "160000"}:
                found.add("bad_mode")
            elif _weakened(deps, repo, base, index, status, path):
                found.add("test_weakened")
    if not task.allow:
        found.discard("out_of_scope")        # 唯讀件由 read_only_changed 表達
    return sorted(found)


def static_check(deps: Deps, cfg: Config, task: Task, repo: Path, base: str, patch: bytes,
                 report: str | None, key: str) -> list[str]:
    """回原因碼清單；空＝過。"""
    reasons: list[str] = []
    if not (report or "").strip():
        reasons.append("no_report")
    elif not (_CLAIM.search(report) and _SUMMARY.search(report)):
        reasons.append("report_fields")
    if task.allow and not patch.strip():
        reasons.append("empty_diff")
    if patch.strip():
        if not task.allow:
            reasons.append("read_only_changed")
        try:
            reasons += _diff_reasons(deps, cfg, task, Path(repo), base, patch)
        except (Refused, OSError, ValueError) as exc:
            reasons.append(getattr(exc, "reason", "git_failed"))
    blob = patch.decode("utf-8", "replace") + "\n" + (report or "")
    with contextlib.suppress(TypeError):
        if (key and key != "fake-key" and key in blob) or _SECRET.search(blob):
            reasons.append("secret_found")
    return reasons
