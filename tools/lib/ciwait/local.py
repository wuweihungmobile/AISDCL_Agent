"""看板的本機端：獨立對帳、簡報行、完成閘、派修（REQ-AP-CI-46／48；APD §21.12 四、七）。

本機是雲端守護之外的第二來源：`check` 自己查 GitHub 的逐結論計數比看板，不信看板自報的數字。
簡報與 Stop 閘只讀 `check` 寫下的快取（零 gh 呼叫），過期時背景起一支 `ci_wait --board-check`。

派修只做「開 OIR `kind=auto` 項並掛驅動器」，冪等鍵＝缺陷群 Issue 編號。**這一步本身不會有人
改程式**：驅動器預設只重跑 check 指令（`openitems/driver_run.py`），真正動手的執行者由整合棒接。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from . import board as board_mod
from . import decide, population
from .ghio import Runner, parse_ts
from .model import Board, Item, Policy, ReadError, State

CACHE_FILE, MARK_FILE, LOG_FILE = "ci_board_cache.json", "ci_board.spawned", "ci_board_check.log"
STALE_HOURS = 6
CACHE_FRESH_MIN = 60
SPAWN_GAP_MIN = 10
_TOOLS = Path(__file__).resolve().parents[2]
_CLAIM = re.compile(r"ci-claim:\s*\S+\s+until\s+(\S+)")
_DONE_STATES = ("closed", "retired")
BY = "driver:ci-board"
#: OIR `source` 須落在收件白名單（已立案文件座標）；`#` 之後是冪等鍵。
_SOURCE = "docs/02_architecture/Autopilot_Pipeline_Design.md#ci-board-issue-"


# ---------------------------------------------------------------- 快取
def _trace_dir() -> Path:
    import endurance_env  # noqa: PLC0415 — tools/lib 由套件 __init__ 補進 sys.path
    return endurance_env.trace_dir()


def _read_json(name: str) -> dict:
    try:
        body = json.loads((_trace_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return body if isinstance(body, dict) else {}


def _write_cache(**fields: object) -> None:
    """只覆寫有給的鍵：這次讀不到看板時，上一份清單那一行原樣保留。"""
    body = {**_read_json(CACHE_FILE), **fields}
    try:
        (_trace_dir() / CACHE_FILE).write_text(json.dumps(body, ensure_ascii=False),
                                               encoding="utf-8", newline="\n")
    except (OSError, ImportError) as exc:
        print(f"看板快取寫不進去：{exc}", file=sys.stderr)


# ---------------------------------------------------------------- 獨立對帳
def _diff(board: Board, run: Runner) -> tuple[list[int], list[int], int]:
    """逐筆比對（只在計數不等時做）：`(看板漏的, 看板多的, 看板之後的變動數)`。
    看板開始取清單之後才變動的 run 不算不一致。"""
    runs = population.list_runs(run)
    live = {f.id: f for f in runs}
    nongreen = {f.id for f in population.nongreen(runs)}
    cutoff = board.generated_at
    have = {i.run.id for i in board.items}
    missing = [i for i in sorted(nongreen - have) if live[i].updated_at <= cutoff]
    extra = [i.run.id for i in board.items
             if i.run.status == "completed" and i.run.id not in nongreen
             and (i.run.id not in live or live[i.run.id].updated_at <= cutoff)]
    return missing, sorted(extra), sum(1 for f in runs if f.updated_at > cutoff)


def _ids(values: list[int]) -> str:
    return ",".join(map(str, values[:10])) + ("…" if len(values) > 10 else "") or "none"


def _compare(board: Board, run: Runner, now: datetime) -> tuple[int, str]:
    if not board.trust.ok:
        return 3, f"CI_BOARD_CHECK=unknown reason=看板自報不可信：{board.trust.reason}"
    counts = population.count_by_conclusion(run)
    listed = Counter(i.run.conclusion for i in board.items if i.run.status == "completed")
    bad = [f"{k}:看板{listed[k]}/GitHub{counts.get(k, 0)}"
           for k in sorted(set(listed) | set(counts)) if listed[k] != counts.get(k, 0)]
    age = (now - board.generated_at).total_seconds() / 3600
    stale = f" stale={age:.1f}h" if age > STALE_HOURS else ""
    detail = ""
    if bad:
        missing, extra, newer = _diff(board, run)
        if missing or extra:
            return 1, (f"CI_BOARD_CHECK=mismatch missing={_ids(missing)} extra={_ids(extra)} "
                       f"counts={';'.join(bad)}{stale}")
        if not newer:
            return 3, f"CI_BOARD_CHECK=unknown reason=GitHub 計數與清單互相矛盾：{';'.join(bad)}"
        detail = f" newer={newer}"
    if stale:
        return 1, f"CI_BOARD_CHECK=mismatch{stale}{detail}"
    return 0, f"CI_BOARD_CHECK=ok nongreen={sum(listed.values())}{detail}"


def check(run: Runner, now: datetime) -> tuple[int, str]:
    """rc 0 一致｜1 不一致或看板過期｜3 讀不到／不可信。結果寫快取。"""
    board = None
    try:
        board = board_mod.load(run)
        if board is None:
            rc, line = 3, "CI_BOARD_CHECK=unknown reason=看板不存在"
        else:
            rc, line = _compare(board, run, now)
    except ReadError as exc:
        rc, line = 3, f"CI_BOARD_CHECK=unknown reason=讀不到：{' '.join(str(exc).split())}"
    seen: dict[str, object] = {}
    if board is not None:
        late = [i for i in board.items if _gate_item(i, now)]
        seen = {"summary": board_mod.summary_line(board, now),
                "generated_at": board.generated_at.isoformat(), "master_overdue": len(late),
                "master_ids": [i.run.id for i in late[:5]]}
    _write_cache(at=now.timestamp(), rc=rc, check=line, **seen)
    return rc, line


def _gate_item(item: Item, now: datetime) -> bool:
    """擋主控收工的項：歷史積壓由分批取證消化，不算。"""
    return item.owner == "master" and not item.backlog and decide.overdue(item, now)


# ---------------------------------------------------------------- 簡報與完成閘
def _may_spawn() -> bool:
    """測試（痕跡目錄被覆寫）與 CI 不得背景打真 GitHub。"""
    return not (os.environ.get("AUTOSDD_TRACE_DIR") or os.environ.get("GITHUB_ACTIONS"))


def _refresh(now: float) -> None:
    if not _may_spawn() or now - float(_read_json(MARK_FILE).get("at") or 0) < SPAWN_GAP_MIN * 60:
        return
    flags = {"start_new_session": True} if os.name != "nt" else {
        "creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        trace = _trace_dir()
        (trace / MARK_FILE).write_text(json.dumps({"at": now}), encoding="utf-8")
        with (trace / LOG_FILE).open("w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, str(_TOOLS / "ci_wait.py"), "--board-check"],
                             cwd=str(_TOOLS.parent), stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1"},
                             **flags)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"看板背景查詢起不來：{exc}", file=sys.stderr)


def brief_line(*, now: float | None = None) -> str:
    """開窗簡報：與 CLI 同一行 `CI_BOARD=…`，過期／讀不到／對帳不符附在後面。"""
    now = time.time() if now is None else now
    cache = _read_json(CACHE_FILE)
    age_min = (now - float(cache.get("at") or 0)) / 60
    if age_min > CACHE_FRESH_MIN:
        _refresh(now)
    line = cache.get("summary")
    if not line:
        why = cache.get("check") or "尚無本機快取（背景查詢中）"
        return f"CI_BOARD=unknown reason=看板讀不到：{why}"
    notes = []
    built = parse_ts(cache.get("generated_at"))
    if built is not None and now - built.timestamp() > STALE_HOURS * 3600:
        notes.append(f"⚠️ 看板已過期 {(now - built.timestamp()) / 3600:.0f} 小時（守護可能停擺）")
    if cache.get("rc") == 1 and "missing=" in str(cache.get("check")):
        notes.append(f"⚠️ 獨立對帳不符：{cache.get('check')}")
    elif cache.get("rc") == 3:
        notes.append(f"⚠️ 最近一次讀不到或不可信，數字是上一份：{cache.get('check')}")
    if age_min > CACHE_FRESH_MIN:
        notes.append(f"（{age_min:.0f} 分前讀到）")
    return "；".join([line, *notes])


def gate_reason(now: float, fresh_min: float = CACHE_FRESH_MIN) -> str:
    """Stop 閘（零子行程、只讀快取）：對帳不符或主控名下逾期 ⇒ 推回文字；否則空字串。"""
    cache = _read_json(CACHE_FILE)
    if now - float(cache.get("at") or 0) > fresh_min * 60:
        return ""
    lines = []
    if cache.get("rc") == 1:
        lines.append(f"看板與 GitHub 獨立對帳不符：{cache.get('check')}")
    if late := int(cache.get("master_overdue") or 0):
        ids = "、".join(map(str, cache.get("master_ids") or []))
        lines.append(f"主控名下有 {late} 筆 CI 非綠逾期（run {ids}）")
    if not lines:
        return ""
    body = "\n".join(f"- {x}" for x in lines)
    return (f"🔴 CI 非綠看板：\n{body}\n出口：`python tools/ci_wait.py --board` 看逐筆；"
            "歸群判定或派修後 `python tools/ci_wait.py --board-check` 重判。")


# ---------------------------------------------------------------- 派修
def source_of(issue: int) -> str:
    return f"{_SOURCE}{issue}"


def _claimed(issue: int, run: Runner, now: datetime) -> bool:
    """Issue 上有未過期的 `ci-claim: <誰> until <時刻>` 留言；時刻解不出＝沒人。"""
    try:
        rc, out, err = run(["gh", "issue", "view", str(issue), "--json", "state,comments"])
        if rc != 0:
            raise ReadError(f"issue #{issue} 讀不到：{err.strip()[:160]}")
        bodies = [str(c["body"]) for c in json.loads(out)["comments"]]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise ReadError(f"issue #{issue} 讀不到：{type(exc).__name__}") from exc
    for body in bodies:
        for raw in _CLAIM.findall(body):
            until = parse_ts(raw)
            if until is not None and until.tzinfo is not None and until > now:
                return True
    return False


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


def _open(issue: int, members: list[Item], root: Path, run: Runner) -> str:
    group = next((i.evidence.group for i in members if i.evidence.group), "") or "未命名群"
    check = {"argv": ["python", "tools/ci_wait.py", "--group-status", str(issue)],
             "pass": "rc0"}
    out = _oir(["open", "--kind", "auto", "--title", f"CI 缺陷群 #{issue} 修復：{group[:120]}",
                "--source", source_of(issue), "--scope", "ci-board", "--by", BY,
                "--check", json.dumps(check)], root, run)
    hit = re.search(r"^open (\S+)$", out, re.MULTILINE)
    if not hit:
        raise ReadError(f"openitems open 沒回 id：{out.strip()[-120:]}")
    return hit.group(1)


def dispatch(board: Board, *, root: Path, run: Runner, now: datetime) -> list[str]:
    """超過分流時限、沒有有效認領的 FIXING 群開項並掛驅動器；回本次新開或重掛的 OIR id。
    個別群失敗不擋其他群，最後一併 raise。"""
    if not board.trust.ok:
        raise ReadError(f"看板不可信，不派修：{board.trust.reason}")
    groups: dict[int, list[Item]] = {}
    for item in board.items:
        if item.state is State.FIXING and item.evidence.issue:
            groups.setdefault(item.evidence.issue, []).append(item)
    wait = timedelta(hours=Policy().triage_hours)
    due = {n: m for n, m in groups.items() if now - min(i.first_seen for i in m) > wait}
    if not due:
        return []
    rows = _oir_rows(root, run)
    done, errors = [], []
    for issue, members in sorted(due.items()):
        try:
            if _claimed(issue, run, now):
                continue
            live = [r for r in rows if r.get("source") == source_of(issue)
                    and r.get("state") not in _DONE_STATES]
            if not live:
                item_id = _open(issue, members, root, run)
            elif live[0].get("undriven") and live[0].get("state") != "escalated":
                item_id = live[0]["id"]  # 上次開了但沒掛上驅動器
            else:
                continue  # 有驅動器在跑，或已升級給人
            _oir(["drive", item_id, "--by", BY], root, run)
            done.append(item_id)
        except ReadError as exc:
            errors.append(f"#{issue} {exc}")
    if errors:
        raise ReadError(f"派修未完成（已派 {done}）：{'；'.join(errors)}")
    return done
