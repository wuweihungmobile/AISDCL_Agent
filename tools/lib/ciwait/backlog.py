"""缺陷群 ↔ 主控積壓項（OIR `kind=work`）的同步（REQ-AP-CI-53；APD §21.12 四）。

WHY 獨立一檔：`local.dispatch` 管「進積壓、再決定起不起窗口」，本檔只管積壓項的開與結。
OIR 一律經 `tools/openitems.py` 子行程（`lib.ciwait` 不得 import `lib.openitems`）。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import board as board_mod
from . import repair, settle
from .ghio import Runner
from .model import (
    E2E_PREFIX,
    E2E_WORKFLOW,
    NOT_QUEUED,
    TERMINAL,
    Board,
    Item,
    Policy,
    ReadError,
    State,
    outside,
)

_TOOLS = Path(__file__).resolve().parents[2]
_DONE_STATES = ("closed", "retired")
BY = "driver:ci-board"
SCOPE = "ci-board"  # `openitems.backlog` 依它把 CI 項排在其他積壓之前
#: OIR `source` 須落在收件白名單（已立案文件座標）；`#` 之後是冪等鍵。
_SOURCE_PREFIX = "docs/02_architecture/Autopilot_Pipeline_Design.md#ci-board-issue-"
#: 全部歷史缺陷群共用的一筆判定項；scope 不是 `SCOPE`，才不會排在新紅與其他工作之前。
HISTORY_SOURCE = "docs/02_architecture/Autopilot_Pipeline_Design.md#ci-board-history"
HISTORY_SCOPE = "ci-board-history"
_HISTORY_TITLE = ("CI 歷史缺陷群判定：逐群 python tools/ci_wait.py --board-verdict ISSUE "
                  "rooted|bypassed|open --proof 提交或說明（清單見固定 Issue，標籤 ci-board）")


#: 紅了又綠、一再重演的群（修復證明收得掉，但沒人查根因）；`-<issue>-<run id>` 是冪等鍵。
REPEAT_SOURCE = "docs/02_architecture/Autopilot_Pipeline_Design.md#ci-board-repeat-"


def source_of(issue: int) -> str:
    return f"{_SOURCE_PREFIX}{issue}"


#: 排不到機器滿這麼久就要有人負責（守護重跑變不出機器，`runs-on` 機型可能寫錯）。
STARVED_AFTER = timedelta(hours=24)


def _starved(board: Board, now: datetime) -> dict[int, list[Item]]:
    """缺陷群裡有「排隊排不到機器」的紅：GitHub 扣著不放，或領不到機器滿 `STARVED_AFTER`。
    它們停在 RERUN／BLOCKED，不算「待修」，沒有這條就沒有任何人的待辦。"""
    def held(item: Item) -> bool:
        stuck = item.run.status != "completed" and NOT_QUEUED in item.evidence.last_error
        return ((stuck or item.evidence.category == "cloud-capacity") and not outside(item.run)
                and now - item.first_seen > STARVED_AFTER)

    return {m[0].evidence.issue: m for m in board_mod.defect_groups(board.items).values()
            if m[0].evidence.issue and any(map(held, m))}


def _oir(args: list[str], root: Path, run: Runner) -> str:
    """經 CLI 子行程（`lib.ciwait` 不得 import `lib.openitems`：套件邊界鎖）。"""
    argv = [sys.executable, str(_TOOLS / "openitems.py"), "--root", str(root), *args]
    try:
        rc, out, err = run(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"openitems {args[0]} 起不來：{type(exc).__name__}") from exc
    if rc != 0:
        raise ReadError(f"openitems {args[0]} rc={rc}：{(err or out).strip()[-200:]}")
    return out


def _oir_rows(root: Path, run: Runner) -> list[dict]:
    out = _oir(["list", "--json"], root, run)
    try:
        rows, _end = json.JSONDecoder().raw_decode(out.lstrip())
        return [r for r in rows if isinstance(r, dict)]
    except (ValueError, TypeError) as exc:
        raise ReadError(f"openitems list 讀不懂：{str(exc)[:120]}") from exc


def _open(issue: int, members: list[Item], root: Path, run: Runner, what: str = "修復") -> str:
    group = next((i.evidence.group for i in members if i.evidence.group), "") or "未命名群"
    title = f"CI 缺陷群 #{issue} {what}：{board_mod.safe_text(group, 120)}"
    return _open_item(title, source_of(issue), SCOPE, root, run)


def _open_item(title: str, source: str, scope: str, root: Path, run: Runner) -> str:
    out = _oir(["open", "--kind", "work", "--title", title, "--source", source,
                "--scope", scope, "--by", BY], root, run)
    hit = re.search(r"^open (\S+)$", out, re.MULTILINE)
    if not hit:
        raise ReadError(f"openitems open 沒回 id：{out.strip()[-120:]}")
    return hit.group(1)


def _live_rows(rows: list[dict]) -> dict[str, str]:
    """`source → id`（本機制開的、未結案的積壓項）。"""
    return {str(r.get("source")): r["id"] for r in rows
            if r.get("state") not in _DONE_STATES
            and str(r.get("source")).startswith((_SOURCE_PREFIX, HISTORY_SOURCE))}


def _recurring(board: Board) -> dict[int, int]:
    """缺陷群 → 最近一支。任一 14 天窗內 3 支以上不同提交的新紅都由修復證明收掉
    （`settle` 同一套窗）；歷史積壓與刻意造的紅不算。"""
    groups: dict[int, list[Item]] = {}
    for item in board.items:
        if (item.state is State.FIXED and item.evidence.fix and item.evidence.issue
                and not item.backlog and not item.run.branch.startswith(E2E_PREFIX)
                and item.run.workflow != E2E_WORKFLOW):
            groups.setdefault(item.evidence.issue, []).append(item)
    return {issue: max(held) for issue, members in groups.items()
            if (held := settle._chronic(members))}  # noqa: SLF001 — 同套件的同一套窗


def _open_repeats(board: Board, rows: list[dict], root: Path, run: Runner,
                  errors: list[str]) -> list[str]:
    """「反覆」待查：一群同時只掛一筆；結案後要有更新的一支紅才再掛。不影響 FIXED、不代為結案。"""
    opened: list[str] = []
    for issue, newest in sorted(_recurring(board).items()):
        prefix = f"{REPEAT_SOURCE}{issue}-"
        if any(str(r.get("source")).startswith(prefix)
               and (r.get("state") not in _DONE_STATES or r.get("source") == f"{prefix}{newest}")
               for r in rows):
            continue
        title = f"CI 缺陷群 #{issue} 反覆：14 天內 3 支以上提交紅了又綠，待查根因"
        try:
            opened.append(_open_item(title, f"{prefix}{newest}", SCOPE, root, run))
        except ReadError as exc:
            errors.append(f"反覆 #{issue} {exc}")
    return opened


def _sync_backlog(board: Board, root: Path, run: Runner, now: datetime,
                  errors: list[str]) -> tuple[list[str], dict[str, str]]:
    """缺陷群 ↔ 積壓項。新紅一群一項；歷史群全部合成一項（不論待判定或待修）。
    群沒有未終態成員就結案。回 `(新開 id, source→id)`。"""
    due = dict(repair.candidates(board, now))
    open_issues = {i.evidence.issue for i in board.items if i.state not in TERMINAL}
    open_issues |= set(board_mod.flaky_groups(board))
    wait = timedelta(hours=Policy().triage_hours)
    due = {n: m for n, m in due.items() if not board_mod.is_history(m)
           and now - min(i.first_seen for i in m) > wait}
    history = any(board_mod.needs_verdict(m) or board_mod.dispatchable(m, now)
                  for m in board_mod.defect_groups(board.items).values()
                  if board_mod.is_history(m))
    rows = _oir_rows(root, run)
    live = _live_rows(rows)
    opened = _open_repeats(board, rows, root, run, errors)
    starved = {n: m for n, m in _starved(board, now).items() if n not in due}
    for issue, members in sorted({**due, **starved}.items()):
        if source_of(issue) in live:
            continue
        what = "排隊排不到機器（查 runs-on 機型）" if issue in starved else "修復"
        try:
            live[source_of(issue)] = _open(issue, members, root, run, what)
            opened.append(live[source_of(issue)])
        except ReadError as exc:
            errors.append(f"#{issue} {exc}")
    if history and HISTORY_SOURCE not in live:
        try:
            live[HISTORY_SOURCE] = _open_item(_HISTORY_TITLE, HISTORY_SOURCE, HISTORY_SCOPE,
                                              root, run)
            opened.append(live[HISTORY_SOURCE])
        except ReadError as exc:
            errors.append(f"歷史群 {exc}")
    for source, item_id in list(live.items()):
        issue = source.removeprefix(_SOURCE_PREFIX)
        if source == HISTORY_SOURCE:
            done, proof = not history, "看板：歷史缺陷群已無待判定或待修"
        else:
            done = issue.isdigit() and int(issue) not in open_issues
            proof = f"看板：缺陷群 #{issue} 已無未終態成員"
        if done:
            try:
                _oir(["close", item_id, "--by", BY, "--evidence", proof], root, run)
                del live[source]
            except ReadError as exc:
                errors.append(f"{source.rsplit('#', 1)[1]} {exc}")
    return opened, live
