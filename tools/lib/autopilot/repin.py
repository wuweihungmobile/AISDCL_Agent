"""自動重釘（APD §3.2 步驟 4；WP-MERGE 接續棒，主控裁示不接受延後）。

只套「工具算得出、且不含人為核准語意」的棘輪值，套在 clone 的 `autopilot-tip-sync` 分支並自行提交：
  ① `skip_tag_policy._TREE_FILE_FLOORS`（只上修、`int(實測×0.8)`；判準＝`tree_floor_problems`）
  ② `skip_tag_policy._SITE_CLASS_CENSUS`（只准縮小或不變；上升、unclassified 非 0 ⇒ 擋）
  ③ c1c2 `_FROZEN_GUARD_LINES` 逐檔值（`--print-guard-lines` 當回合實量）
**不自動套、列清單並回非空 problems（merge ⇒ `repin_blocked`）**：
護欄層淨額 ≠ 0 時的 c1c2 重釘日誌鏈
（`_GUARD_LINES_REPIN_LOG`／`_REGRESSION_LANE_LOG`／前綴長度／sha 鏈／兩份 doc-total 站點）——
理由文字、輪號標籤、回歸鎖軌劃分是人為語意，且淨額超過每輪上限須
`_REPIN_APPROVED_ROUND_OVERAGE` 四方核准，自動寫入＝偽造核准。
其餘無計算輔助者（分桶棘輪、E501 存量、wrapper 薄殼 hash、MIN_TESTS）
同樣列名；它們由全套的紅在 `suite` 步驟如實出聲。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

C1C2 = Path("tools/tests/test_adr_xplat001_c1c2_lock.py")
SKIP_POLICY = Path("tools/lib/skip_tag_policy.py")
RATIO = 0.8
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: 無計算輔助、本模組不處理的鎖（每筆 WHY）；net≠0 時隨 problems 一併列出。
UNSUPPORTED: tuple[tuple[str, str], ...] = (
    (
        "c1c2 重釘日誌鏈與兩份 doc-total 站點",
        "理由文字／輪號標籤／軌別劃分是人為語意；超過每輪上限須四方核准名冊",
    ),
    ("分桶棘輪（guard_bucket_policy）", "以頂層 class/def 為單位判 prose／mixed，歸類屬設計判斷"),
    ("tools/tests E501 存量棘輪", "東亞寬度長行須人工縮短，無自動修法"),
    ("wrapper 薄殼 hash（check_wrapper_thinness）", "動薄殼屬守衛面，須人審後 --print-hash 重釘"),
)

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
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout else {}


def guard_table(clone: Path, env: Mapping[str, str]) -> tuple[int, int, str, int]:
    """`--print-guard-lines`：回 (淨額差, 漂移檔數, 新逐檔表區塊, 失敗 rc)；區塊空字串＝未取得。"""
    r = _py(clone, env, str(clone / C1C2), "--print-guard-lines")
    if r.returncode != 0:
        return 0, 0, "", r.returncode
    net = re.search(r"# 淨額 \d+→\d+ \(([+-]\d+)\)", r.stdout)
    drift = re.search(r"# 逐檔漂移 (\d+) 支", r.stdout)
    blk = re.search(r"^_FROZEN_GUARD_LINES: dict\[str, int\] = \{\n.*?^\}\n", r.stdout, re.M | re.S)
    return (
        int(net.group(1)) if net else 0,
        int(drift.group(1)) if drift else 0,
        blk.group(0) if blk else "",
        0,
    )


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


def apply_guard_table(clone: Path, block: str) -> bool:
    path = clone / C1C2
    src = path.read_text(encoding="utf-8")
    new = re.sub(
        r"^_FROZEN_GUARD_LINES: dict\[str, int\] = \{\n.*?^\}\n",
        lambda _m: block,
        src,
        count=1,
        flags=re.M | re.S,
    )
    if new == src:
        return False
    path.write_text(new, encoding="utf-8", newline="\n")
    return True


def repin(clone: Path, env: Mapping[str, str]) -> list[str]:
    """merge 的 `repin` 縫：回非空 ⇒ `repin_blocked`。已套用的值自行提交於 clone 當前分支。"""
    clone = Path(clone)
    data = measure(clone, env)
    problems: list[str] = []
    if not data:
        problems.append(
            "skip 棘輪實測失敗（探針無輸出）：無法重釘 _TREE_FILE_FLOORS／_SITE_CLASS_CENSUS"
        )
    applied, missing = apply_skip(clone, data) if data else ([], [])
    problems += missing
    net, drift, block, rc = guard_table(clone, env)
    if rc != 0:
        problems.append(f"--print-guard-lines rc={rc}：c1c2 逐檔表無法重量")
    elif block and (drift or net != 0):  # 新檔只進淨額、不算「漂移」：只看 drift 會整段跳過
        if apply_guard_table(clone, block):
            applied.append(f"_FROZEN_GUARD_LINES 逐檔表（漂移 {drift} 支、淨額 {net:+d}）")
        if net != 0:
            problems.append(f"護欄層淨額 {net:+d}：c1c2 需追加重釘日誌列（人為語意，不自動寫）")
            problems += [f"未涵蓋：{name}（{why}）" for name, why in UNSUPPORTED]
    if applied:
        _git(clone, "add", "-u")
        _git(
            clone,
            "-c",
            "user.name=autopilot",
            "-c",
            "user.email=autopilot@localhost",
            "commit",
            "-q",
            "-m",
            "chore(autopilot): 自動重釘 " + "；".join(applied),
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
