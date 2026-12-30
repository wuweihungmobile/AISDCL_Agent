# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（期 E β）：E2E-WP-23 stale-pass 掃描（真 git 歷史＋沙盒 git repo 重演）、E2E-WP-42 事件型案例聚合判讀。
兩案例皆非 sched：不登記任何排程；RV-WP42 只讀真帳、不寫任何帳。"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import time
import types
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from lib import rv_coverage_ledger as cl

from .. import coverage_sources as src
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .wp_e2e_drive import oi_api
from .wp_oir import CLI, seed_docs

_OI = oi_api()
drive, oi_ledger, oi_params, fold = _OI.drive, _OI.ledger, _OI.params, _OI.fold

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_RV_PROTOCOL = Path("docs") / "06_quality" / "RealVerify_Protocol"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "-"


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=_NOWIN, check=False)  # noqa: S603,S607
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} rc={proc.returncode}：{proc.stderr[-300:]}")
    return proc.stdout.strip()


def _fake_registry(sources: tuple[str, ...]) -> dict:
    """單一家族 `fam`、案例模組手寫 `SOURCES`（沙盒重演用：沒有任何 pass 帳列也要開列，只有手寫宣告才有此行為）。"""
    mod = types.ModuleType("rv_wp23_fake_family")
    mod.SOURCES = sources
    sys.modules[mod.__name__] = mod

    def fn(_ctx):
        return None
    fn.__module__ = mod.__name__
    return {"RV-F1": types.SimpleNamespace(family="fam", fn=fn, long=False)}


def _lines(path: Path) -> Counter:
    return Counter(path.read_text(encoding="utf-8", errors="replace").splitlines()) if path.is_file() else Counter()


def _dry_run_writes(before: dict[Path, tuple[str, Counter]], opened_fams: set[str]) -> list[str]:
    """dry-run 後真帳上「本案自己寫的」痕跡。真帳同時有別的視窗／並行案例在追加（結果帳、OIR），
    整檔雜湊相等會把別人的寫入算到本案頭上；本案的寫入只可能是：改掉或刪掉既有列、動到參數檔、
    或替這次開列的家族在真 OIR 帳追加 `driver:stale-pass` 事件。"""
    bad = []
    for path, (sha, lines) in before.items():
        if path.suffix == ".json":
            if _sha(path) != sha:
                bad.append(f"{path.name} 被改動")
            continue
        now_lines = _lines(path)
        if lines - now_lines:
            bad.append(f"{path.name} 既有列被改掉或刪掉")
        for row in (now_lines - lines):
            if '"driver:stale-pass"' in row and any(f'"realverify-family:{f}"' in row for f in opened_fams):
                bad.append(f"{path.name} 多出本次 dry-run 的開列：{row[:160]}")
    return bad


def _opened_not_in_copy(opened, items) -> list[str]:
    """回「產品回報開了、但複本帳裡沒有」的 id（排序）：守的是產品把列寫到真帳或別本帳、而不是寫進複本帳。"""
    ids = {opened} if isinstance(opened, str) else set(opened)
    return sorted(i for i in ids if i not in items)


def _real_part(ctx: CaseContext, sb) -> tuple[int, int]:
    """真 repo 歷史的 dry-run：把真帳複本放進沙盒根、`git_time` 指向真 repo，真 registry 真掃；真帳不被本案寫入。
    手算讀的是**同一份複本**（開掃前拍的）：掃描要跑幾十秒，期間別的案例寫進真帳的 pass 不在產品看到的輸入裡。回（有 SOURCES 的家族數, 開列數）。"""
    real_files = [REPO / oi_params.ledger_path(REPO).relative_to(REPO), REPO / cl.LEDGER_REL, REPO / _RV_PROTOCOL / "coverage_params.json", oi_params.params_path(REPO)]
    before = {p: (_sha(p), _lines(p)) for p in real_files}
    for p in real_files:
        if p.is_file():
            dst = sb.root / "realcopy" / p.relative_to(REPO)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
    copy_root = sb.root / "realcopy"
    params = oi_params.load(copy_root)
    from ..coverage_freshness import sources_of  # noqa: PLC0415
    from . import discover  # noqa: PLC0415 — 重（匯入全部案例模組）

    registry = discover()
    now = datetime.now(UTC)
    # 開掃前先取複本上的輸入（帳列與既有家族列）：stale_pass 會往複本的 OIR 帳追加
    rows = [r for r in cl.load_rows(copy_root) if r.trusted and r.result == "pass"]
    folded = fold(oi_ledger.read_events(oi_params.ledger_path(copy_root))[0], params, now).items
    scoped = {i["scope"].split(":", 1)[1] for i in folded.values() if i["scope"].startswith("realverify-family:")}
    opened = drive.stale_pass(copy_root, params, now, git_time=lambda _r, s: drive._git_time(REPO, s))
    fams: dict[str, set[str]] = {}
    srcs: dict[str, set[str]] = {}
    declared: set[str] = set()
    for cid, c in registry.items():
        fams.setdefault(c.family, set()).add(cid)
        srcs.setdefault(c.family, set()).update(s.partition("::")[0] for s in sources_of(c.fn))
        if getattr(sys.modules.get(c.fn.__module__), "SOURCES", ()):
            declared.add(c.family)
    srcs = {f: s for f, s in srcs.items() if s}
    # 手算（不經 stale_pass）：原始 git log（含只改註解的提交，故是實質改動判準的超集）與各案例 pass 時間比較；
    # 從沒 pass 過、但案例模組手寫 SOURCES 的家族，產品規則上也要開列
    candidates: set[str] = set()
    for fam, files in srcs.items():
        t_text = _git(REPO, "log", "-1", "--format=%cI", "--", *sorted(files))
        t_src = oi_ledger.parse_ts(t_text) if t_text else None
        last = [max((r.ts for r in rows if (cid in r.executed if r.executed is not None else r.selection == cid)), default=None) for cid in fams[fam]]
        never = not any(r.selection == f"family={fam}" for r in rows) and not any(last)
        if t_src is not None and (any(t is not None and t_src > t for t in last) or (never and fam in declared)):
            candidates.add(fam)
    after_items = fold(oi_ledger.read_events(oi_params.ledger_path(copy_root))[0], params, now).items
    opened_fams = {i["scope"].split(":", 1)[1] for i in after_items.values() if i["id"] in opened}
    missing = _opened_not_in_copy(opened, after_items)
    ctx.check(not missing, f"產品說開了 {missing}，複本帳卻找不到：寫到別本帳了")
    ctx.check(opened_fams <= candidates, f"開列的家族不在手算候選內：開列 {sorted(opened_fams)} 候選 {sorted(candidates)}")
    ctx.check(bool(opened_fams or scoped) or not candidates, f"有手算候選卻一列都沒開、真帳也沒有家族列：{sorted(candidates)}")
    wrote = _dry_run_writes(before, opened_fams)
    ctx.check(not wrote, f"真帳（OIR／結果帳／參數檔）被 dry-run 寫到：{wrote}")
    return len(srcs), len(opened)

@case("RV-WP23", "workprogress", refs=("E2E-WP-23",))
def rv_wp23(ctx: CaseContext) -> None:
    """（a）真 repo 歷史 dry-run：列出的家族與 git log／帳本手算一致、不寫真帳；（b）沙盒 git repo 真 commit 重演：
    家族列 escalate → 重掃不開列 → 動 `SOURCES` 再 commit → 重掃恰開 1 列。（c）CLI `scan --stale-pass` 在沙盒根 rc 0、不寫帳。"""
    sb = ctx.sandbox(probe_hooks=False)
    seed_docs(sb)
    n_fam, n_open = _real_part(ctx, sb)
    ev(ctx, "real_history_dry_run", f"有 SOURCES 的家族 {n_fam}、開列 {n_open}、與手算一致、真帳未改")

    # (b) 沙盒 git repo 真 commit 重演
    root = sb.root
    params = oi_params.load(root)
    registry = _fake_registry(("src/fam_src.py",))
    scan = lambda: drive.stale_pass(root, params, datetime.now(UTC), registry=registry)  # noqa: E731
    sb.write_file("src/fam_src.py", "x = 1\n")
    _git(root, "add", "src/fam_src.py")
    _git(root, "commit", "-q", "-m", "rv-wp23 first")
    time.sleep(2)  # %cI 秒級：之後的 escalate／commit 時戳必須嚴格晚於前一步
    first = scan()
    ctx.check(len(first) == 1, f"首次重演應開 1 列：{first}")
    esc_at = datetime.now(UTC).isoformat(timespec="seconds")
    oi_ledger.append(root, lambda _e: [{"ev": "escalate", "id": first[0], "by": "human", "reason": "rv-wp23 escalate", "ts": esc_at}])
    state = fold(oi_ledger.read_events(oi_params.ledger_path(root))[0], params, datetime.now(UTC)).items[first[0]]["state"]
    ctx.check(state == "escalated", f"escalate 後列狀態應為 escalated：{state}")
    again = [scan() for _ in range(2)]
    ctx.check(again == [[], []], f"escalate 後重掃不得再開列：{again}")
    time.sleep(2)
    sb.write_file("src/fam_src.py", "x = 2\n")
    _git(root, "add", "src/fam_src.py")
    _git(root, "commit", "-q", "-m", "rv-wp23 second")
    reopened = scan()
    ctx.check(len(reopened) == 1, f"新 commit 後重掃應恰開 1 列：{reopened}")
    ctx.check(scan() == [], "新列 open 期間再掃不得重開（防永動）")
    ev(ctx, "sandbox_escalate_no_reopen", f"escalate({first[0]}) 後重掃 2 次皆 0 列；新 commit 後恰開 1 列（{reopened[0]}）")

    # (c) CLI 入口：沙盒根真跑，rc 0
    lines_before = (oi_params.ledger_path(root).read_text(encoding="utf-8")).count("\n")
    r = subprocess.run([sys.executable, CLI, "--root", str(root), "--trace-dir", str(root / "traces"), "scan", "--stale-pass"], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=root, env=sb.env(), timeout=180, creationflags=_NOWIN, check=False)  # noqa: S603
    lines_after = (oi_params.ledger_path(root).read_text(encoding="utf-8")).count("\n")
    ctx.check(r.returncode == 0, f"CLI scan --stale-pass rc={r.returncode} {r.stderr[-300:]}")
    ctx.check(lines_after == lines_before, f"沙盒 repo 沒有產品檔的提交歷史，不應開列：{lines_before}→{lines_after}")
    ev(ctx, "cli_scan_rc0", f"rc=0 stdout={r.stdout.strip()[:80] or '(空)'}")


# ───────────────────────── E2E-WP-42：事件型案例聚合判讀 ─────────────────────────
#: TCS E2E-WP-42 列：A8 後都有 drive 憑證、之後結果帳最近一次為 PASS 的案例；OB4／OB5 帳列時間須 ≥ due
_AGGREGATED = ("RV-LW3", "RV-W6", "RV-SK1", "RV-SK2", "RV-K2B", "RV-OB4", "RV-OB5", "RV-KW6", "RV-KW7")
_SOAK = ("RV-SK1", "RV-SK2")
_OBSERVE_DUE = {"RV-OB4": "2026-12-02", "RV-OB5": "2026-11-30"}


@case("RV-WP42", "workprogress", refs=("E2E-WP-42",))
def rv_wp42(ctx: CaseContext) -> None:
    """聚合判讀（唯讀真帳）：RV-LW3／W6／SK1／SK2／K2B／OB4／OB5／KW6／KW7 每案例經 `rv_coverage_ledger.judge`（與覆蓋帳、OI 結案同一判準）
    最近一次結果為 PASS；SK1／SK2 秒數 ≥ `MIN_WALL_SECONDS`；OB4／OB5 帳列時間 ≥ due。任一未達即紅（事件未發生就不是通過）。"""
    rows, oir = cl.load_rows(REPO), cl.load_oir(REPO)
    verdicts = {cid: cl.judge(cid, rows, src.case_meta(cid), oir) for cid in _AGGREGATED}
    bad = {cid: v["reason"] or v["result"] for cid, v in verdicts.items() if v["result"] != "pass"}
    items = {i["id"]: i for i in fold(oi_ledger.read_events(oi_params.ledger_path(REPO))[0], oi_params.load(REPO), datetime.now(UTC)).items.values()}
    state_of = {cid: sorted({f"{i['id']}:{i['state']}" for i in items.values() if (i.get("check") or {}).get("realverify") == cid}) for cid in _AGGREGATED}
    ctx.check(not bad, f"聚合案例未全數 PASS：{bad}（OIR 列態 {state_of}）")
    for cid in _SOAK:
        floor = src.case_meta(cid).get("min_wall")
        row = verdicts[cid]["last_pass"]
        ctx.check(floor is not None and row is not None and row.seconds >= floor, f"{cid} 秒數未達 MIN_WALL_SECONDS：{getattr(row, 'seconds', None)} < {floor}")
    for cid, due_text in _OBSERVE_DUE.items():
        due = cl.parse_ts(src.case_meta(cid).get("due") or due_text)
        row = verdicts[cid]["last_pass"]
        ctx.check(due is not None and row is not None and row.ts >= due, f"{cid} 帳列時間早於 due {due_text}：{getattr(row, 'ts_text', None)}")
    ev(ctx, "all_nine_pass", ",".join(f"{c}@{verdicts[c]['last_pass'].ts_text}" for c in _AGGREGATED))
    ev(ctx, "soak_wall_floor", ",".join(f"{c}={verdicts[c]['last_pass'].seconds:.0f}s" for c in _SOAK))
    ev(ctx, "observe_due_floor", ",".join(f"{c}>={d}" for c, d in _OBSERVE_DUE.items()))


rv_wp23.CARRIER, rv_wp23.ASSERTS = "R", ("real_history_dry_run", "sandbox_escalate_no_reopen", "cli_scan_rc0")
rv_wp42.CARRIER, rv_wp42.ASSERTS = "R", ("all_nine_pass", "soak_wall_floor", "observe_due_floor")
