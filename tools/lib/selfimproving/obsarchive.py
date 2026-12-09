"""SelfImproving 觀察帳本歸檔：`obs-archive`（PRD NFR-SI-08-1 的搬遷工具；OI-20261210-008）。

能力類別 `rw`：只動工作樹的 OBS 主帳本與 `…_archive<NN>.md` 封存檔（不 commit、不寫事件）。
把主檔中**已結**（處置首詞為 `fixed@`／`DEF-`／`merged@`／`retired`／`decided`）的**最舊**列逐字搬進
封存檔，直到主檔位元組低於 `ledger_warn_bytes × TARGET_FRAC`。`open`、`deferred`、`proposed@` 不搬
（尚未結案）；遷移確認列（`migration_base_sha` 的掌舵者確認，`si check` 要在主檔找它）不搬。

保證（對應機械鎖 `tools/tests/test_selfimproving_obsarchive.py`）：
- 逐字：搬走的列原文＝封存檔列原文；ID 不改、不重排、不重寫（歸檔不改 ID，PRD §5.1.1）。
- 同一本帳：讀取端與 `si check` 的歷史比對把封存檔併入同一本帳；搬進封存檔不是 ROW-MUTATED，
  搬走後再被改寫或刪除才是。
- 全有或全無：先寫封存檔、再寫主檔；主檔寫入失敗即把封存檔還原到寫入前。
- 與 `obs-add`／`obs-close` 共用同一把寫入鎖，不與其交錯。
- 只准互動使用：`AUTOSDD_UNATTENDED` 有設時一律拒收（`unattended.C_CLASS`）。
"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

from lib import apply_lock

from . import check as si_check
from . import events as si_events
from . import evwrite
from . import history as si_history
from . import params as si_params
from . import rows as si_rows
from .decwrite import refuse_unattended
from .ledger import parse_ledger
from .obswrite import _atomic_write
from .writeverbs import Out, UsageError

ARCHIVE_STEM = "SelfImproving_Observation_Ledger_archive"
_QUALITY = posixpath.dirname(si_check.LEDGER_REL)
# 歸檔後主檔的目標位元組＝warn 線的 90%：留出約一成餘裕，避免下一輪巡邏入帳又立刻越線。
TARGET_FRAC = 0.9
_CLOSED_PREFIXES = ("fixed@", "DEF-", "merged@")
_CLOSED_WORDS = ("retired", "decided")
_DECL_RE = re.compile(r"^<!--\s*si-ledger:")
_HEADER_RE = re.compile(r"^\|\s*ID\s*\|")


@dataclass
class Plan:
    moved_idx: list[int]  # 主檔行索引（0 起算），依檔內順序
    moved_ids: list[str]
    before: int
    after: int
    reached: bool


def is_closed(disposition_cell: str) -> bool:
    """處置首詞是終值（已結）。`open`／`deferred`／`proposed@…` 或無法辨識者不是。"""
    tok = si_rows.disp_token(disposition_cell)
    return bool(tok) and (tok.startswith(_CLOSED_PREFIXES) or tok in _CLOSED_WORDS)


def plan(text: str, target_bytes: int, migration_sha: str | None = None) -> Plan:
    """由舊到新挑已結列，直到主檔 ≤ target_bytes 或已結列用盡；不改任何檔。"""
    size = len(text.encode("utf-8"))
    pieces = text.split("\n")
    idx: list[int] = []
    ids: list[str] = []
    cur = size
    for row in parse_ledger(text).rows:
        if cur <= target_bytes:
            break
        if row.kind != 1 or not row.nine or not is_closed(row.cells[7]):
            continue
        if migration_sha and si_history._is_confirm(row, migration_sha):
            continue
        idx.append(row.lineno - 1)
        ids.append(row.ident)
        cur -= len(pieces[row.lineno - 1].encode("utf-8")) + 1
    return Plan(idx, ids, size, cur, cur <= target_bytes)


def _archive_name(num: int) -> str:
    return f"{ARCHIVE_STEM}{num:02d}.md"


def _new_archive_text(main_text: str, num: int, rows: list[str]) -> str:
    """新封存檔：說明散文＋主檔的 tz 宣告與表頭（逐字沿用）＋搬來的列。"""
    lines = main_text.replace("\r\n", "\n").split("\n")
    decl = next((ln for ln in lines if _DECL_RE.match(ln)), "")
    hi = next(i for i, ln in enumerate(lines) if _HEADER_RE.match(ln))
    head = [f"# SelfImproving 開發情境帳本封存檔 {num:02d}（Observation Ledger archive）", "",
            "**定位**：自 `SelfImproving_Observation_Ledger.md` 以 `python tools/selfimproving.py "
            "obs-archive` 逐字搬來的**已結**列（處置為終值）；ID 不改、列不改寫，與主檔視為同一本帳"
            "（`si check`、`si issues`、`si export` 皆併讀）。本檔不新增列、不原地改寫；"
            "要更正走主檔追加 `rel=corrects:<ID>` 列。", "", decl, "", lines[hi], lines[hi + 1]]
    return "\n".join(head + rows) + "\n"


def _append_rows(archive_text: str, rows: list[str]) -> str:
    """把列接在封存檔最後一個資料列之後；沿用該檔行尾。"""
    last = max(r.lineno for r in parse_ledger(archive_text).rows)
    pieces = archive_text.split("\n")
    crlf = pieces[last - 1].endswith("\r")
    pieces[last:last] = [r + ("\r" if crlf else "") for r in rows]
    return "\n".join(pieces)


def _pick_archive(repo: Path, add_bytes: int, warn: int) -> tuple[Path, str | None]:
    """承接的封存檔：最後一份加新列仍低於 warn 線就續用，否則開下一號。回（路徑, 全文或 None）。"""
    qdir = repo / _QUALITY
    # 只認本工具命名 archive<數字>.md；手工命名的封存檔照讀、不承接。
    numbered = sorted((int(m.group(1)), f) for f in qdir.glob(f"{ARCHIVE_STEM}*.md")
                      if (m := re.search(r"archive(\d+)\.md$", f.name)))
    if numbered:
        last = numbered[-1][1]
        raw = last.read_bytes()
        if len(raw) + add_bytes < warn:
            return last, raw.decode("utf-8")
        return qdir / _archive_name(numbered[-1][0] + 1), None
    return qdir / _archive_name(1), None


def _render(plan_: Plan, moved: list[str], target: Path, dry_run: bool, as_json: bool,
            archive_rel: str, reached: bool) -> Out:
    obj = {"ok": reached, "dry_run": dry_run, "moved": len(plan_.moved_ids),
           "first": plan_.moved_ids[0] if plan_.moved_ids else None,
           "last": plan_.moved_ids[-1] if plan_.moved_ids else None,
           "bytes_before": plan_.before, "bytes_after": plan_.after, "archive": archive_rel}
    if as_json:
        return Out(0 if reached else 1, json.dumps(obj, ensure_ascii=False) + "\n")
    head = "dry-run " if dry_run else ""
    tail = "" if reached else "（已結列用盡仍未低於目標：其餘為 open／deferred，請先處置）"
    return Out(0 if reached else 1,
               f"{head}obs-archive 搬 {obj['moved']} 列 {obj['first']}～{obj['last']}"
               f" → {archive_rel}；主檔 {plan_.before} → {plan_.after} 位元組{tail}\n")


def archive(repo: Path, *, dry_run: bool = False, target_bytes: int | None = None,
            as_json: bool = False) -> Out:
    refused = refuse_unattended(repo, "obs-archive", as_json)
    if refused:
        return refused
    ledger = repo / si_check.LEDGER_REL
    if not ledger.is_file():
        raise UsageError(f"OBS 帳本不存在：{ledger}")
    params = si_check.load_params(repo / si_check.PARAMS_REL)
    valid = si_params.valid_keys(params)
    if "ledger_warn_bytes" not in valid:
        raise UsageError("ledger_warn_bytes 無效，無法決定歸檔目標")
    warn = params["ledger_warn_bytes"]
    target = target_bytes if target_bytes is not None else int(warn * TARGET_FRAC)
    if target < 1 or target >= warn:
        raise UsageError(f"--target-bytes 須在 1～{warn - 1}（低於 warn 線）")
    si = si_events.si_dir()
    try:
        evwrite.ensure_home(si)
    except evwrite.HomeUnwritable as exc:
        raise UsageError(f"HOME-UNWRITABLE {exc}") from exc
    lock = evwrite.lock_path_for(si, repo / si_events.LEDGER_REL)
    try:
        with apply_lock.acquire(lock, evwrite.LOCK_TIMEOUT_SECONDS, evwrite.LOCK_STALE_SECONDS):
            return _archive_locked(repo, ledger, params, target, warn, dry_run, as_json)
    except apply_lock.LockBusyError as exc:
        raise UsageError(f"LOCK-BUSY 寫入鎖被占用，稍後重試（{exc}）") from exc


def _archive_locked(repo: Path, ledger: Path, params: dict, target: int, warn: int,
                    dry_run: bool, as_json: bool) -> Out:
    raw = ledger.read_bytes()
    text = raw.decode("utf-8")
    p = plan(text, target, params.get("migration_base_sha"))
    pieces = text.split("\n")
    moved = [pieces[i] for i in p.moved_idx]
    path, existing = _pick_archive(repo, sum(len(m.encode("utf-8")) + 1 for m in moved), warn)
    rel = f"{_QUALITY}/{path.name}"
    if dry_run or not moved:
        return _render(p, moved, path, dry_run, as_json, rel, p.reached)
    num = int(re.search(r"archive(\d+)\.md$", path.name).group(1))
    new_arch = _append_rows(existing, moved) if existing is not None \
        else _new_archive_text(text, num, moved)
    drop = set(p.moved_idx)
    new_main = "\n".join(ln for i, ln in enumerate(pieces) if i not in drop)
    old_arch = path.read_bytes() if existing is not None else None
    try:
        _atomic_write(path, new_arch.encode("utf-8"))
        _atomic_write(ledger, new_main.encode("utf-8"))
    except (evwrite.Reject, OSError):
        if old_arch is None:
            path.unlink(missing_ok=True)
        else:
            _atomic_write(path, old_arch)
        raise
    return _render(p, moved, path, False, as_json, rel, p.reached)
