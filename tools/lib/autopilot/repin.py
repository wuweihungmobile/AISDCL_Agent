"""自動記帳（APD §3.2 步驟 4；ADR-XPLAT-019）。

合入工具在 clone 的 `autopilot-tip-sync` 上一步做完、自行提交一筆（訊息就是紀錄）：
  ① 比每個測試類別的支數（`testdelta`）；有類別變少而該批提交訊息沒有 `移除測試：` ⇒ 擋
  ② `MIN_TESTS`＝實收數（有交代才往下）
  ③ `skip_tag_policy._TREE_FILE_FLOORS`（只上修、`int(實測×0.8)`）與兩張 `_scan_roots()` 下限
     （超過腐化上界才改）
  ④ `skip_tag_policy._SITE_CLASS_CENSUS`（只准縮小或不變；上升、unclassified 非 0 ⇒ 擋）
  ⑤ 同步 ONBOARDING §7 表①
其餘（E501 存量、wrapper 薄殼 hash）不在本模組，由全套的紅在 `suite` 步驟如實出聲。
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from . import testdelta

RUNNER = Path("tools/run_root_unittests.py")
SYNC = Path("tools/sync_onboarding_baselines.py")
SKIP_POLICY = Path("tools/lib/skip_tag_policy.py")
RATIO = 0.8
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PROBE = r"""
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
import skip_tag_policy as p
import windows_skip_tags as w
trees = w.scan_tree_sources(root, root / "tools" / "tests", "test_*.py")
print(json.dumps({
    "latest_tree": p.LATEST_FSM_TESTS_TREE,
    "files": {t: len(s) for t, s in trees.items()},
    "census": {t: dict(w.site_class_counts(s)) for t, s in trees.items()},
}))
"""


def _py(clone: Path, env: Mapping[str, str], *argv: str) -> subprocess.CompletedProcess:
    e = {**env, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(clone)}
    return subprocess.run(
        [sys.executable, *argv],
        cwd=clone,
        env=e,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        creationflags=_NOWIN,
    )


def measure(clone: Path, env: Mapping[str, str]) -> dict:
    """clone 內重量 skip 兩個棘輪的實測值（掃描面＝tools/tests 等三棵樹，與全套前置掃描同源）。"""
    r = _py(clone, env, "-c", _PROBE, str(clone))
    if r.returncode or not r.stdout.strip():
        return {"failed": testdelta.why_failed(r)}
    return json.loads(r.stdout.strip().splitlines()[-1])


#: skip_tag_policy 內 LATEST 版 fsm_runtime/tests 樹在表裡的鍵是**變數**（不是字串字面）：
#: 版本目錄改名時四張表一起跟著動（DEF-200-673）；其值只能問 `skip_tag_policy`（它經
#: SSOT `sdd_latest` 解析），repin 不自己算 LATEST。
LATEST_KEY_NAME = "LATEST_FSM_TESTS_TREE"


def _key_pat(tree: str, latest: str | None) -> str:
    """表內某棵樹的鍵的 regex：字串字面；若它就是 LATEST 樹，另接受變數名形態。"""
    lit = rf'"{re.escape(tree)}"'
    return rf"(?:{lit}|{LATEST_KEY_NAME})" if latest and tree == latest else lit


def _sub_dict_value(
    src: str, tree_key: str | None, key: str, value: int, latest: str | None = None
) -> tuple[str, bool]:
    """把 `"key": N` 的 N 換成 value；tree_key 非空時只在 `"tree_key": {…}` 區塊內換。

    tree_key 為空時 key 本身就是樹名（`_TREE_FILE_FLOORS` 的鍵，可能是 LATEST 變數名形態）。
    回 (新原始碼, 該格是否存在於表內)；值本來就相等時原始碼不變、但「存在」為真。"""
    lo, hi = 0, len(src)
    if tree_key:
        m = re.search(rf"^    {_key_pat(tree_key, latest)}: \{{", src, re.M)
        if not m:
            return src, False
        lo = m.end()
        hi = src.index("\n    },", lo)
        kpat = rf'"{re.escape(key)}"'
    else:
        kpat = _key_pat(key, latest)
    pat = re.compile(rf"({kpat}: )(\d+)")
    seg = src[lo:hi]
    new, n = pat.subn(lambda m: f"{m.group(1)}{value}", seg, count=1)
    return src[:lo] + new + src[hi:], n == 1


def _read_dict_value(src: str, tree_key: str, key: str, latest: str | None = None) -> int | None:
    """讀 `"tree_key": {… "key": N …}` 區塊內的 N；找不到回 None。"""
    m = re.search(rf"^    {_key_pat(tree_key, latest)}: \{{", src, re.M)
    if not m:
        return None
    seg = src[m.end() : src.index("\n    },", m.end())]
    c = re.search(rf'"{re.escape(key)}": (\d+)', seg)
    return int(c.group(1)) if c else None


def apply_skip(clone: Path, data: Mapping) -> tuple[list[str], list[str]]:
    """套 ①②；回 (已改的鎖名清單, 不能套的格＝擋)。

    census 只准縮小或不變：實測 > 表值、或 unclassified 非 0 ⇒ 不寫、列入第二項
    （APD §3.2 步 4）。"""
    path = clone / SKIP_POLICY
    src = path.read_text(encoding="utf-8")
    changed: list[str] = []
    missing: list[str] = []
    latest = data.get("latest_tree")
    for tree, actual in sorted(data.get("files", {}).items()):
        m = re.search(rf"^    {_key_pat(tree, latest)}: (\d+),", src, re.M)
        want = int(actual * RATIO)
        if m and int(m.group(1)) < want:
            src, _ = _sub_dict_value(src, None, tree, want, latest)
            changed.append(f"_TREE_FILE_FLOORS[{tree}] {m.group(1)}→{want}")
    for tree, cells in sorted(data.get("census", {}).items()):
        for key, val in sorted(cells.items()):
            src2, found = _sub_dict_value(src, tree, key, val, latest)
            old = _read_dict_value(src, tree, key, latest)
            if not found or old is None:
                missing.append(f"站點分類普查 {tree}/{key}={val} 不在表內（新格須人工入表）")
            elif key == "unclassified" and val != 0:
                missing.append(f"站點分類普查 {tree}/unclassified={val}：不變量須為 0，不自動寫")
            elif val > old:
                missing.append(
                    f"站點分類普查 {tree}/{key} 實測 {val} 高於上限 {old}：上升須人工核准，不自動寫"
                )
            elif src2 != src:
                src = src2
                changed.append(f"_SITE_CLASS_CENSUS[{tree}][{key}]→{val}")
    if changed:
        path.write_text(src, encoding="utf-8", newline="\n")
    return changed, missing


def floor_nodes(src: str) -> list[ast.Constant]:
    """`_scan_roots()` 回傳清單裡每列的下限常數節點（順序＝清單順序）。"""
    fn = next(n for n in ast.parse(src).body
              if isinstance(n, ast.FunctionDef) and n.name == "_scan_roots")
    ret = next(n for n in ast.walk(fn) if isinstance(n, ast.Return))
    return [e.elts[-1] for e in ret.value.elts]


def apply_scan_floors(clone: Path, floors: Mapping[str, list]) -> list[str]:
    """實測超過腐化上界才重釘（公式同姊妹鎖 tree_count_verdict）。"""
    changed: list[str] = []
    for rel, rows in sorted(floors.items()):
        path = clone / rel
        lines = path.read_bytes().split(b"\n")
        nodes = floor_nodes(b"\n".join(lines).decode("utf-8"))
        for node, (label, actual, floor) in zip(nodes, rows, strict=True):
            if actual <= max(floor + 10, int(floor * 1.25)):
                continue
            want = max(1, round(actual * 0.95))
            n = node.lineno - 1
            lines[n] = (lines[n][: node.col_offset] + str(want).encode()
                        + lines[n][node.end_col_offset :])
            changed.append(f"{rel}[{label}] {floor}→{want}")
        path.write_bytes(b"\n".join(lines))
    return changed


def apply_min_tests(clone: Path, count: int, may_lower: bool) -> tuple[int, list[str], list[str]]:
    """`MIN_TESTS`＝實收數。回 `(原值, 改動, 擋下原因)`；往下改需 `may_lower`（有交代）。"""
    path = clone / RUNNER
    src = path.read_bytes()
    m = re.search(rb"^MIN_TESTS = (\d+)", src, re.M)
    if not m:
        return count, [], [f"{RUNNER.as_posix()} 找不到 MIN_TESTS 那一行"]
    old = int(m.group(1))
    if old == count:
        return old, [], []
    if count < old and not may_lower:
        return old, [], [f"實收 {count} 支少於 MIN_TESTS {old}、卻沒有任何類別變少：不自動下修"]
    path.write_bytes(src[: m.start(1)] + str(count).encode() + src[m.end(1) :])
    return old, [f"MIN_TESTS {old}→{count}"], []


def repin(clone: Path, env: Mapping[str, str], base: str) -> list[str]:
    """merge 的 `repin` 縫（`base`＝main 頂點）：回非空 ⇒ `repin_blocked`。改動自行提交於當前分支。

    交代從 `autopilot-full-run`（代理的提交）讀：空提交會被帳本分割丟掉；沒有該分支
    （`autopilot check`）就讀 `HEAD`。"""
    clone = Path(clone)
    full = "autopilot-full-run"
    log_ref = full if _git(clone, "rev-parse", "-q", "--verify", full).returncode == 0 else "HEAD"
    messages = _git(clone, "log", "--format=%B", f"{base}..{log_ref}").stdout
    numstat = _git(clone, "diff", "--numstat", "--no-renames", base, "HEAD").stdout
    branch = _git(clone, "symbolic-ref", "--short", "HEAD").stdout.strip()
    if _git(clone, "switch", "-q", "--detach", base).returncode != 0:
        return ["收集基準版本失敗：切不到 main 頂點"]
    before = testdelta.probe(clone, env, sys.executable, floors=False)
    if _git(clone, "switch", "-q", branch).returncode != 0:
        return [f"收集後切不回 {branch}"]
    after = testdelta.probe(clone, env, sys.executable)
    for side, snap in (("main", before), ("候選", after)):
        if "ids" not in snap:
            return [f"測試名收集失敗（{side}；{snap.get('failed')}）：不拿殘缺的數字寫檔"]
    if after["errors"]:
        return [f"收集時模組載入失敗（候選）：{e}" for e in after["errors"]]
    reason = testdelta.waiver(messages)
    main_broken = [f"收集時模組載入失敗（main）：{e}" for e in before["errors"]]
    if main_broken and not reason:
        return [*main_broken, "main 上這幾支比不了支數；本批若就是來修它，提交訊息寫一行"
                " `移除測試：<為什麼比不了、怎麼確認沒有少>` 後重跑"]
    delta = testdelta.compare(before["ids"], after["ids"])
    unexplained = bool(delta.shrunk and not reason)
    problems = testdelta.blocked(delta) if unexplained else []

    data = measure(clone, env)
    if "files" not in data:
        problems.append(f"skip 棘輪實測失敗（{data.get('failed')}）："
                        "無法重釘 _TREE_FILE_FLOORS／_SITE_CLASS_CENSUS")
    applied, missing = apply_skip(clone, data)
    applied += main_broken  # 有交代才走到這裡；沒比到的模組照樣留在紀錄裡
    problems += missing
    old, lowered, why = apply_min_tests(
        clone, after["count"], may_lower=bool(delta.shrunk and reason))
    applied += lowered
    problems += [] if unexplained else why
    applied += apply_scan_floors(clone, after["floors"])
    sync = _py(clone, env, str(clone / SYNC), "--write")
    if sync.returncode != 0:
        problems.append(f"ONBOARDING 同步失敗（rc={sync.returncode}）：{sync.stderr[-300:]}")
    _git(clone, "add", "-u")  # 看暫存區而非 status：行尾轉換會讓 status 假髒
    dirty = _git(clone, "diff", "--cached", "--name-only").stdout.split()
    if "ONBOARDING.md" in dirty:
        applied.append("ONBOARDING §7")
    recorded = _git(clone, "log", "-1", "--format=%s").stdout.startswith(testdelta.RECORD_PREFIX)
    if dirty or ((delta.shrunk or main_broken) and not problems and not recorded):
        msg = testdelta.record(delta, reason, old, after["count"], numstat, messages, applied)
        _git(
            clone,
            "-c",
            "user.name=autopilot",
            "-c",
            "user.email=autopilot@localhost",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            msg,
        )  # clone 沒有安裝 hook（hooksPath 不隨 clone 走），不需任何跳過旗標
    return problems


def _git(clone: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(clone), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NOWIN,
    )
