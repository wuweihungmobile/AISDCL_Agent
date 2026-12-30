"""合入時比「每個測試類別還有幾支」（ADR-XPLAT-019；取代測試行數帳）。

量法：在 clone 裡真的收集（與 `run_root_unittests.py` 同一個 discover），不讀原始碼猜；鍵＝
「模組.類別」。同名方法出現在別的類別（改檔名、搬檔）就抵掉；抵不掉、也沒有新增可補 ⇒ 該類別
「變少」，要有一行 `移除測試：<理由>` 才放行。紀錄就是工具自己那筆提交的訊息。
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: 檔數下限另外兩張表（各自的 `_scan_roots()`；`repin.apply_scan_floors` 改寫）。
FLOOR_MODULES = ("tools/tests/test_subprocess_encoding_hygiene.py",
                 "tools/tests/test_platform_neutral_paths.py")
RECORD_PREFIX = "chore(autopilot): 合入紀錄 "
#: 理由以 `<` 開頭＝照抄 `blocked()` 印的佔位字串，不算交代。
WAIVER = re.compile(r"^移除測試[：:][ \t]*((?!<)\S.{9,}?)[ \t]*$", re.M)
_MARK = "TESTDELTA="

_PROBE = r"""
import importlib, json, sys, unittest
from pathlib import Path
root = Path(sys.argv[1]).resolve()  # 掃描根是真路徑；macOS 暫存根是連結，不解析就對不上
tests = root / "tools" / "tests"
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
suite = unittest.TestLoader().discover(str(tests), pattern="test_*.py")
ids, errors, stack = [], [], [suite]
while stack:
    t = stack.pop()
    if isinstance(t, unittest.TestSuite):
        stack.extend(t)
    elif type(t).__name__ == "_FailedTest":
        errors.append(f"{t._testMethodName}: {str(t._exception).strip().splitlines()[-1]}")
    else:
        ids.append([f"{type(t).__module__}.{type(t).__qualname__}", t._testMethodName])
floors = {}
for rel in sys.argv[2:]:
    if not (root / rel).is_file():
        continue
    mod = importlib.import_module(Path(rel).stem)
    if hasattr(mod, "_scan_units"):
        floors[rel] = [[u[0], len(u[1]), u[2]] for u in mod._scan_units()[:len(mod._scan_roots())]]
    else:
        floors[rel] = [
            [r.relative_to(root).as_posix(),
             len([p for p in r.rglob("*.py") if not p.name.startswith("_zzz_")]), f]
            for r, f in mod._scan_roots()]
print("TESTDELTA=" + json.dumps(
    {"ids": ids, "errors": errors, "count": suite.countTestCases(), "floors": floors}))
"""


@dataclass(frozen=True)
class Delta:
    shrunk: tuple[tuple[str, int, int], ...]  # (模組.類別, 原支數, 新支數)
    added: int
    removed: int


def why_failed(r: subprocess.CompletedProcess) -> str:
    """探針失敗的原因：rc＋輸出末 3 行（只說「沒輸出」的話，容器一刪就無從查起）。"""
    tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
    return f"rc={r.returncode} {' | '.join(s.strip() for s in tail)[-600:]}".strip()


def probe(clone: Path, env: Mapping[str, str], python: str, *, floors: bool = True) -> dict:
    """收集 clone 當下的樹；失敗回 `{"failed": 原因}`。不寫 .pyc（兩次收集之間會切換分支）。"""
    e = {**env, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
         "PYTHONPATH": str(clone)}
    r = subprocess.run(
        [python, "-c", _PROBE, str(clone), *(FLOOR_MODULES if floors else ())],
        cwd=clone, env=e, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600, creationflags=_NOWIN, check=False)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith(_MARK)]
    if r.returncode or not lines:
        return {"failed": why_failed(r)}
    return json.loads(lines[-1][len(_MARK):])


def _by_class(ids: list) -> dict[str, Counter]:
    out: dict[str, Counter] = {}
    for cls, method in ids:
        out.setdefault(cls, Counter())[method] += 1
    return out


def compare(base_ids: list, cand_ids: list) -> Delta:
    """搬走的同名方法抵掉；收進來的那支不能拿來遮掉同一類別裡真的刪掉的另一支。"""
    base, cand = _by_class(base_ids), _by_class(cand_ids)
    names = sorted(base.keys() | cand.keys())
    gone = {k: base.get(k, Counter()) - cand.get(k, Counter()) for k in names}
    new = {k: cand.get(k, Counter()) - base.get(k, Counter()) for k in names}
    free = {k: Counter(v) for k, v in new.items()}
    moved: Counter = Counter()
    for k in names:
        for method, n in gone[k].items():
            for dst in names:
                take = min(n, free[dst][method])
                free[dst][method] -= take
                moved[k] += take
                n -= take
    shrunk = []
    for k in names:
        if sum(gone[k].values()) - moved[k] - sum(free[k].values()) > 0:
            shrunk.append((k, sum(base.get(k, Counter()).values()),
                           sum(cand.get(k, Counter()).values())))
    return Delta(tuple(shrunk), sum(sum(v.values()) for v in free.values()),
                 sum(sum(v.values()) for v in gone.values()) - sum(moved.values()))


def waiver(messages: str) -> str:
    """該批提交訊息裡第一行有效的 `移除測試：<理由，至少 10 字>`；沒有回空字串。"""
    m = WAIVER.search(messages)
    return m.group(1) if m else ""


def _said(row: tuple[str, int, int]) -> str:
    cls, before, after = row
    same = "（刪了自己的、又搬進別的，支數才沒變）" if before == after else ""
    return f"{cls} {before}→{after}{same}"


def blocked(delta: Delta) -> list[str]:
    return [
        *[f"測試類別變少沒有交代：{_said(row)}" for row in delta.shrunk],
        "補救：在該分支加一行交代後重跑——git commit --allow-empty -m "
        "\"test: 移除測試\" -m \"移除測試：<理由，至少 10 字>\"",
    ]


def line_stats(numstat: str) -> str:
    """`git diff --numstat` → 「tools/tests +A −D、.claude/hooks +A −D」（沒動的樹略過）。"""
    tally = {"tools/tests": [0, 0], ".claude/hooks": [0, 0]}
    for row in numstat.splitlines():
        parts = row.split("\t")
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        for tree, sums in tally.items():
            if parts[2].startswith(tree + "/"):
                sums[0] += int(parts[0])
                sums[1] += int(parts[1])
    said = [f"{t} +{a} −{d}" for t, (a, d) in tally.items() if a or d]
    return "、".join(said) or "tools/tests +0 −0"


def record(delta: Delta, reason: str, before: int, after: int, numstat: str, messages: str,
           changed: list[str]) -> str:
    """工具那筆提交的訊息（查紀錄：`git log --grep 合入紀錄`）。"""
    ids = "、".join(sorted(set(re.findall(r"OI-\d{8}-\d{3}", messages)))) or "無編號"
    out = [f"{RECORD_PREFIX}{line_stats(numstat)}；測試 {before}→{after}"
           f"（增 {delta.added} 減 {delta.removed}）（{ids}）"]
    if delta.shrunk:
        out += [f"移除測試：{reason}",
                "變少的類別：" + "、".join(map(_said, delta.shrunk))]
    if changed:
        out.append("自動改的數字：" + "；".join(changed))
    return "\n".join(out)
