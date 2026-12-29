"""quotawall 家族（TCS-QuotaWall-20261120 §4）：普查與原始碼／文件面的真機案例。

RV-QW18＝E2E-QW-18（真跑 oldwin 測試，真痕跡檔不得被污染）、RV-QW20＝E2E-QW-20（真本機資料跑
`waste_census --calibrate-quotawall` 兩次）、RV-QW21＝E2E-QW-21（PRD 只追加＋連動文件註記＋AT-QW-61 掃描）。
三案都不開沙盒、不碰排程、零 token；期望照 TCS §4 原文，產品或文件與期望不符＝如實 FAIL。
"""
# ruff: noqa: E501
from __future__ import annotations

import difflib
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..sandbox import REPO
from . import CaseContext, case
from .census_corpus import census_base
from .prd_px_lib import ev

TESTS = REPO / "tools" / "tests"
PRD = REPO / "docs" / "01_requirements" / "AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md"
PRD_REL = "docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md"
R217_CLOSE_SHA = "553d3fe5"   # R217 收尾 commit（feat(r217) 工作推進軸期 A 收尾）
BASELINE_SHA = "133c3a38"     # DES 附錄 A 量測基準 HEAD
DES_NAME = "QuotaWall_CacheContinuity_Design"


def _run(argv: list[str], *, cwd: Path, timeout: int = 280) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, stdin=subprocess.DEVNULL, check=False)


def _real_oldwin_events() -> Path:
    # 路徑用本檔位置推（cases→realverify→lib→tools），讓 AISDLC_SDD 的 sys.path.insert 靜態解析鎖讀得懂
    tools = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    try:
        import lib.endurance_env as endurance_env  # noqa: PLC0415
        return endurance_env.trace_dir_peek()[0] / "oldwin" / "events.jsonl"
    finally:
        sys.path.remove(tools)


def _load_test_module():
    spec = importlib.util.spec_from_file_location("rv_qw18_oldwin_tests", TESTS / "test_sessionctl_oldwin.py")
    mod = importlib.util.module_from_spec(spec)
    tools = str(Path(__file__).resolve().parents[3])
    tests = str(Path(__file__).resolve().parents[3] / "tests")
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(tests)
        sys.path.remove(tools)
    return mod


@case("RV-QW18", "quotawall", refs=("E2E-QW-18",))
def rv_qw18(ctx: CaseContext) -> None:
    """E2E-QW-18：真跑 oldwin 測試檔 rc 0；真 `~/.autosdd/traces/oldwin/events.jsonl` 測試期間新增段
    不含 `OLDWIN_TEST_SID_MARK`／tmp 路徑／沙盒字樣（真 session 同時追加不算失敗）。"""
    mark = _load_test_module().OLDWIN_TEST_SID_MARK
    ctx.check(bool(mark), "標記失效：OLDWIN_TEST_SID_MARK 為空")
    src = (TESTS / "test_sessionctl_oldwin.py").read_text(encoding="utf-8")
    ctx.check(src.count("OLDWIN_TEST_SID_MARK") >= 3 and "{OLDWIN_TEST_SID_MARK}" in src, "標記失效：測試未實際使用該常數組 sid")
    path = _real_oldwin_events()
    before = path.stat().st_size if path.is_file() else 0
    ctx.evidence(f"real_events={path} before_bytes={before} mark={mark}")
    r = _run([sys.executable, "-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_sessionctl_oldwin.py"], cwd=REPO)
    tail = (r.stderr or r.stdout)[-300:]
    ctx.evidence(f"unittest rc={r.returncode} tail={tail!r}")
    ctx.check(r.returncode == 0, f"oldwin 測試 rc={r.returncode}：{tail}")
    fresh = path.read_bytes()[before:].decode("utf-8", errors="replace") if path.is_file() else ""
    there = "檔案存在" if path.is_file() else "檔案不存在（無真痕跡可污染）"
    ctx.evidence(f"after_new_bytes={len(fresh.encode('utf-8'))}；{there}")
    leaked = [w for w in (mark, tempfile.gettempdir(), "AutoSDD_RealVerify_sbx", "AutoSDD_RV_sbx", "sandbox", "沙盒") if w and w in fresh]
    ctx.check(not leaked, f"真痕跡檔新增段含測試殘跡：{leaked}")
    ev(ctx, "qw18_real_trace_clean", f"oldwin 測試 rc 0；真痕跡新增 {len(fresh.encode('utf-8'))} bytes 不含標記／tmp／沙盒字樣")


@case("RV-QW20", "quotawall", refs=("E2E-QW-20",))
def rv_qw20(ctx: CaseContext) -> None:
    """E2E-QW-20：真本機資料跑 `waste_census --calibrate-quotawall` 兩次：rc 0、印區間數與建議或「未校準」、
    兩次輸出逐位元組相同、`git status` 顯示 `env.shared` 未被工具改動（上線閘結果只入證據，未校準仍 PASS）。"""
    def dirty() -> str:
        return _run(["git", "status", "--porcelain", "--", "env.shared"], cwd=REPO).stdout

    with tempfile.TemporaryDirectory(prefix="realverify-qw20-census-") as tmp:
        base, source = census_base(Path(tmp))
        argv = [sys.executable, "tools/probe/waste_census.py", "--calibrate-quotawall", "--base", str(base)]
        d0 = dirty()
        a = _run(argv, cwd=REPO)
        b = _run(argv, cwd=REPO)
    ctx.evidence(f"母體＝{source}；run1 rc={a.returncode} bytes={len(a.stdout.encode('utf-8'))}；run2 rc={b.returncode}")
    ctx.check(a.returncode == 0 and b.returncode == 0, f"rc 期望 0／0、實得 {a.returncode}／{b.returncode}：{(a.stderr or b.stderr)[-300:]!r}")
    ctx.check(a.stdout.encode("utf-8") == b.stdout.encode("utf-8"), "兩次輸出不是逐位元組相同")
    keys = [ln.strip() for ln in a.stdout.splitlines() if ln.strip().startswith("AUTOSDD_QUOTAWALL_")]
    ctx.check(len(keys) == 3 and all(("未校準" in k) or re.search(r"=\S+\s+區間 n=\d+", k) for k in keys),
              f"三鍵行應各為『建議值＋區間 n』或『未校準』：{keys}")
    for k in keys:
        ctx.evidence(f"gate_key {k}")
    ctx.check(dirty() == d0 == "", f"env.shared 在 git status 顯示被改動：before={d0!r} after={dirty()!r}")
    ev(ctx, "qw20_calibrate", f"兩次逐位元組相同；三鍵={'未校準' if any('未校準' in k for k in keys) else '皆有建議值'}；env.shared 未動")


def _blob_lines(sha: str) -> list[str]:
    r = subprocess.run(["git", "-C", str(REPO), "show", f"{sha}:{PRD_REL}"], capture_output=True, check=False)  # noqa: S603
    if r.returncode != 0:
        raise AssertionError(f"git show {sha} rc={r.returncode}：{r.stderr[-200:]!r}")
    return r.stdout.decode("utf-8").split("\n")


# Token PRD 既有條文只追加；行內追加僅限這兩種完整加註塊（舊字一字不動，新增整塊插入即可）：
# 版本加註 `【vX.Y.Z 加註】…`（可帶前導句號）與未結項編號 `〔OI-…、OI-…〕`。
_ANNOTATION = re.compile(r"。?【v\d+(?:\.\d+)+ 加註】[^|\n【】]*|〔OI-\d{8}-\d{3}(?:、OI-\d{8}-\d{3})*〕")


def _only_annotated(old_line: str, new_line: str) -> bool:
    """`new_line` 是否只由 `old_line` 插入完整加註塊而成（刪字、改字、插入非加註文字一律 False）。"""
    ops = difflib.SequenceMatcher(None, old_line, new_line, autojunk=False).get_opcodes()
    return all(t == "equal" or (t == "insert" and _ANNOTATION.fullmatch(new_line[j1:j2])) for t, _i1, _i2, j1, j2 in ops)


def _rewritten(old: list[str], new: list[str]) -> list[int]:
    """回被刪或被改寫的舊行號（1 起算）；只追加整行、或行內插入加註塊者不算。同序比對，不得重複使用新行。"""
    bad: list[int] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag not in ("delete", "replace"):
            continue
        at = j1
        for i in range(i1, i2):
            hit = next((j for j in range(at, j2) if _only_annotated(old[i], new[j])), None)
            if hit is None:
                bad.append(i + 1)
            else:
                at = hit + 1
    return bad


# DES 附錄 A 七處的行首字面（A-5／A-6 兩處註記同為 `> 🔴 【v2.1.24 註記】`，依序各一）
SEVEN_PLACES = (("A-1", "| **v2.1.24（"), ("A-2", "> 🔴 【v2.1.24 新增｜"), ("A-3", "> 🔴 【v2.1.24 新增】**R-4.5.7-4"),
                ("A-4", "#### 4.5.11 "), ("A-5", "> 🔴 【v2.1.24 註記】"), ("A-6", "> 🔴 【v2.1.24 註記】"),
                ("A-7", "| 2026-11-20 | 額度牆前的快取續航"))


@case("RV-QW21", "quotawall", refs=("E2E-QW-21",))
def rv_qw21(ctx: CaseContext) -> None:
    """E2E-QW-21：PRD 對修憲前 blob 只追加（舊字句一字不刪不改、同相對次序；行內只准插入完整加註塊）、
    新增含 DES 附錄 A 七處；三處連動註記存在；AT-QW-61 原始碼掃描於實作 HEAD 真跑綠。"""
    bad: list[str] = []
    new = PRD.read_bytes().decode("utf-8").split("\n")
    # ① 對 R217 收尾 blob：舊字句一字不刪不改（行內只准插入完整加註塊）、同序
    old_r217 = _blob_lines(R217_CLOSE_SHA)
    lost = _rewritten(old_r217, new)
    ctx.evidence(f"vs_{R217_CLOSE_SHA} old={len(old_r217)} new={len(new)} 刪改行={len(lost)}")
    if lost:
        bad.append(f"對 {R217_CLOSE_SHA} 有 {len(lost)} 行舊條文被刪或改寫（原行號 {lost[:10]}）")
    # ② 對 DES 量測基準：同一判準，七處新增各在新檔中、舊檔中沒有、且依序
    old = _blob_lines(BASELINE_SHA)
    lost0 = _rewritten(old, new)
    ctx.evidence(f"vs_{BASELINE_SHA} old={len(old)} 刪改行={len(lost0)}")
    if lost0:
        bad.append(f"對 {BASELINE_SHA} 有 {len(lost0)} 行舊條文被刪或改寫（原行號 {lost0[:10]}）")
    pos = -1
    for name, prefix in SEVEN_PLACES:
        idx = next((i for i, ln in enumerate(new) if i > pos and ln.startswith(prefix)), -1)
        if idx < 0:
            bad.append(f"{name} 落點缺席或次序錯：{prefix!r}")
            continue
        pos = idx
        if any(ln.startswith(prefix) for ln in old):
            bad.append(f"{name} 在修憲前 blob 就已存在（非新增）：{prefix!r}")
    # ③ 三份連動文件的追加註記（Q7 面）
    arch = REPO / "docs" / "02_architecture"
    for fname in ("WorkProgress_Axis_Design.md", "SessionSwitch_CostModel_Design.md"):
        if DES_NAME not in (arch / fname).read_text(encoding="utf-8"):
            bad.append(f"{fname} 沒有指向 {DES_NAME} 的追加註記（REQ-QW-62；DES §12 Q7 項）")
    cl = (REPO / "CLAUDE.md").read_text(encoding="utf-8")
    sop = cl[cl.find("因額度停工走"):][:6000] if "因額度停工走" in cl else ""
    if not ("主載具" in sop and "雙憑證" in sop):
        bad.append("根 CLAUDE.md〈因額度停工走 park〉段缺主載具／雙憑證（REQ-QW-62）")
    # ④ AT-QW-61 掃描真跑
    r = _run([sys.executable, "-m", "unittest", "test_sessionctl_quotawall.FieldNameScanLockTest"], cwd=TESTS)
    ctx.evidence(f"at_qw_61 rc={r.returncode} {(r.stderr or r.stdout)[-160:]!r}")
    if r.returncode != 0:
        bad.append(f"AT-QW-61 掃描 rc={r.returncode}：{(r.stderr or r.stdout)[-300:]}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-21 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw21_prd_append_only", "PRD 只追加＋七處＋三處連動註記＋AT-QW-61 綠")
