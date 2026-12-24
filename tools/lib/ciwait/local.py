"""看板的本機端：獨立對帳、簡報行、完成閘、派修（REQ-AP-CI-46／48；APD §21.12 四、七）。

本機是雲端守護之外的第二來源：`check` 自己查 GitHub 的逐結論計數比看板，不信看板自報的數字。
簡報與 Stop 閘只讀 `check` 寫下的快取（零 gh 呼叫），過期時背景起一支 `ci_wait --board-check`。

派修做兩件事（REQ-AP-CI-53）：①缺陷群進主控積壓（OIR `kind=work`、scope `ci-board`，冪等鍵＝
缺陷群 Issue 編號；群解掉就結案）；②沒有互動視窗時由 `repair.attempt` 起一個無人修復窗口。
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

from . import actuate, decide, population, repair
from . import board as board_mod
from .ghio import Runner, parse_ts
from .model import TERMINAL, Board, Item, Policy, ReadError, RunFact

CACHE_FILE, MARK_FILE, LOG_FILE = "ci_board_cache.json", "ci_board.spawned", "ci_board_check.log"
STALE_HOURS = 6
CACHE_FRESH_MIN = 60
#: 存在＝本機讀到過看板（守護開過）；快取缺席或壞掉時靠它分辨「從沒開過」。
SEEN_FILE = "ci_board_seen.json"
STALE_HEAD = "看板快取"
SPAWN_GAP_MIN = 10
#: 看板清單時間之後的非綠超過這麼久還沒入板＝守護停擺（觸發到寫完一趟含取證在此之內）。
UNLISTED_GRACE_MIN = 30
WOKE_FILE, REWAKE_MIN = "ci_board_woke.json", 120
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
        if fields.get("generated_at"):
            (_trace_dir() / SEEN_FILE).write_text("{\"seen\": true}", encoding="utf-8")
    except (OSError, ImportError) as exc:
        print(f"看板快取寫不進去：{exc}", file=sys.stderr)


# ---------------------------------------------------------------- 獨立對帳
def _diff(board: Board, run: Runner) -> tuple[list[int], list[int], int, list[RunFact]]:
    """逐筆比對（只在計數不等時做）：`(看板漏的, 看板多的, 看板之後的變動數, 之後未入板的非綠)`。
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
    unlisted = [live[i] for i in sorted(nongreen - have) if live[i].updated_at > cutoff]
    return missing, sorted(extra), sum(1 for f in runs if f.updated_at > cutoff), unlisted


def _sample(board: Board, run: Runner) -> tuple[list[int], list[int]]:
    """最新 `population.HEAD_PAGES` 頁逐 id 比對（計數相等時也做：同結論一多一少看不出來）。"""
    have = {i.run.id for i in board.items if i.run.status == "completed"}
    missing, extra = [], []
    for number in range(1, population.HEAD_PAGES + 1):
        for fact in population._page(number, run)[1]:  # noqa: SLF001 — 同套件的單頁讀取
            if fact.status != "completed" or fact.updated_at > board.generated_at:
                continue
            if fact.conclusion != "success" and fact.id not in have:
                missing.append(fact.id)
            elif fact.conclusion == "success" and fact.id in have:
                extra.append(fact.id)
    return sorted(missing), sorted(extra)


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
        missing, extra, newer, unlisted = _diff(board, run)
        if missing or extra:
            return 1, (f"CI_BOARD_CHECK=mismatch missing={_ids(missing)} extra={_ids(extra)} "
                       f"counts={';'.join(bad)}{stale}")
        if not newer:
            return 3, f"CI_BOARD_CHECK=unknown reason=GitHub 計數與清單互相矛盾：{';'.join(bad)}"
        detail = f" newer={newer}"
        if unlisted:
            detail += f" unlisted={_ids([f.id for f in unlisted])}"
            grace = timedelta(minutes=UNLISTED_GRACE_MIN)
            if any(now - f.updated_at > grace for f in unlisted):
                return 1, f"CI_BOARD_CHECK=mismatch{detail}{stale}"
    if not bad:
        missing, extra = _sample(board, run)
        if missing or extra:
            return 1, f"CI_BOARD_CHECK=mismatch missing={_ids(missing)} extra={_ids(extra)}{stale}"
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
        try:
            seen["blocked"] = board_mod.blocked_issues(run)
        except ReadError as exc:  # 讀不到保留上一份清單（_write_cache 只覆寫有給的鍵）
            print(f"BLOCKED 標籤讀不到：{exc}", file=sys.stderr)
        board = board_mod.apply_blocked(board, list(seen.get("blocked") or []))
        late = [i for i in board.items if _gate_item(i, now)]
        seen |= {"summary": board_mod.summary_line(board, now),
                "generated_at": board.generated_at.isoformat(), "master_overdue": len(late),
                "master_ids": [i.run.id for i in late[:5]]}
    _write_cache(at=now.timestamp(), rc=rc, check=line, **seen)
    return rc, line


def _stale_hours(board: Board, now: datetime) -> float:
    """看板過期幾小時；沒過期回 0。"""
    age = (now - board.generated_at).total_seconds() / 3600
    return age if age > STALE_HOURS else 0.0


def board_line(run: Runner, now: datetime) -> tuple[int, str]:
    """`--board`：rc 0 可信且新｜1 過期（數字不代表現況）｜3 讀不到／不可信。"""
    try:
        state = board_mod.load(run)
        if state is None:
            raise ReadError("看板不存在")
        state = board_mod.apply_blocked(state, board_mod.blocked_issues(run))
    except ReadError as exc:
        return 3, f"CI_BOARD=unknown reason=看板讀不到：{' '.join(str(exc).split())}"
    line = board_mod.summary_line(state, now)
    head = ""
    if state.tip_jobs:  # 加一行在前，`CI_BOARD=` 仍是最後一行
        head = f"{board_mod.safe_text(state.tip_jobs, 200)}\n"
    if not state.trust.ok:
        return 3, head + line
    if age := _stale_hours(state, now):
        return 1, f"{head}{line} stale={age:.1f}h（看板過期：守護可能停擺，數字不代表現況）"
    return 0, head + line


def group_status(issue: int, *, run: Runner, now: datetime) -> tuple[int, str]:
    """`--group-status`：rc 0 已解｜1 未解｜3 讀不到、看板過期或不可信、不是缺陷群 Issue。"""
    def out(rc: int, word: str, tail: str = "") -> tuple[int, str]:
        return rc, f"CI_GROUP={word} issue={issue}{tail}"

    try:
        state = board_mod.load(run)
    except ReadError as exc:
        return out(3, "unknown", f" reason={' '.join(str(exc).split())}")
    if state is None or not state.trust.ok:
        return out(3, "unknown", " reason=沒有可信的看板")
    if age := _stale_hours(state, now):
        return out(3, "unknown", f" reason=看板過期 {age:.1f} 小時")
    live = [i.run.id for i in state.items
            if i.evidence.issue == issue and i.state not in TERMINAL]
    if live:
        return out(1, "open", f" runs={len(live)}")
    try:
        rc, raw, _err = run(["gh", "issue", "view", str(issue), "--json", "state,labels,body"])
        body = json.loads(raw) if rc == 0 else None
        names = {str(x.get("name")) for x in body["labels"]}
        text = body["body"]
        is_open = str(body["state"]).upper() == "OPEN"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            AttributeError):
        return out(3, "unknown", " reason=Issue 讀不到")
    if actuate.ISSUE_LABEL not in names:
        return out(3, "unknown", " reason=不是缺陷群 Issue")
    flaky = issue in board_mod.flaky_groups(state) or actuate.is_flaky_body(text)
    if flaky and is_open and actuate.VERDICT_PREFIX + "rooted" not in names:
        return out(1, "open", " reason=偶發群尚無判定或修復")
    return out(0, "resolved")


def rate_line(run: Runner, now: datetime, days: int = 14) -> tuple[int, str]:
    """`--board-rate`：窗內非綠率與分母（REQ-AP-CI-52）。rc 0｜1 看板過期｜3 讀不到。"""
    try:
        state = board_mod.load(run)
        if state is None or not state.trust.ok:
            raise ReadError("沒有可信的看板")
        since = now - timedelta(days=days)
        window = [r for r in population.list_runs(run) if r.created_at >= since]
        if not window:
            raise ReadError("窗內沒有任何 run")
        got = nongreen_rate(state.items, state.resolved, state.signals,
                            total_runs=len(window), since_id=min(r.id for r in window))
    except ReadError as exc:
        return 3, f"CI_BOARD_RATE=unknown reason={' '.join(str(exc).split())}"
    line = (f"CI_BOARD_RATE=ok rate={got['rate']:.1%} nongreen={got['nongreen']} "
            f"total={got['total']} failure={got['failure']} cancelled={got['cancelled']} "
            f"days={days} target=<3% met={'yes' if got['target_met'] else 'no'}")
    if age := _stale_hours(state, now):
        return 1, f"{line} stale={age:.1f}h"
    return 0, line


def _gate_item(item: Item, now: datetime) -> bool:
    """擋主控收工的項：歷史積壓由分批取證消化，不算。"""
    return item.owner == "master" and not item.backlog and decide.overdue(item, now)


# ---------------------------------------------------------------- 簡報與完成閘
def _may_spawn() -> bool:
    """測試（痕跡目錄被覆寫）與 CI 不得背景打真 GitHub。"""
    return not (os.environ.get("AUTOSDD_TRACE_DIR") or os.environ.get("GITHUB_ACTIONS"))


def _number(value: object) -> float:
    """快取欄位壞掉一律當 0（缺席），不讓型別錯誤被 hook 的 fail-open 吞掉。"""
    return value if isinstance(value, int | float) else 0


def _guard_seen(cache: dict) -> bool:
    return bool(cache.get("generated_at") or _read_json(SEEN_FILE))


def _refresh(now: float) -> str:
    """背景起一支對帳；回這次刷新的下落（給閘的那一行用）。"""
    if not _may_spawn():
        return "本環境不背景查詢"
    if now - _number(_read_json(MARK_FILE).get("at")) < SPAWN_GAP_MIN * 60:
        return "背景查詢已派出、尚未回來"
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
        return f"背景查詢起不來：{type(exc).__name__}"
    return "已派背景查詢"


def is_real_session(transcript: str | None, env: dict[str, str] | None = None) -> bool:
    """逐字稿在 Claude projects 目錄下，且不在測試圍籬／CI／痕跡覆寫之中（沙盒不得打真 GitHub）。"""
    env = dict(os.environ if env is None else env)
    if not transcript or env.get("AUTOSDD_TRACE_DIR") or env.get("GITHUB_ACTIONS"):
        return False
    import endurance_env  # noqa: PLC0415

    if endurance_env.fenced_root() is not None:
        return False
    home = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return Path(transcript).resolve().is_relative_to((home / "projects").resolve())


def brief_line(*, now: float | None = None) -> str:
    """開窗簡報：與 CLI 同一行 `CI_BOARD=…`，過期／讀不到／對帳不符附在後面。"""
    now = time.time() if now is None else now
    cache = _read_json(CACHE_FILE)
    age_min = (now - _number(cache.get("at"))) / 60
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
    if " unlisted=" in str(cache.get("check")):  # 看板之後另有非綠：清單上的數字不算現況
        line = str(line).replace("CI_BOARD=ok ", "CI_BOARD=unknown ", 1)
        notes.append(f"⚠️ 看板之後另有非綠未入板（守護可能停擺）：{cache.get('check')}")
    if cache.get("rc") == 1 and "missing=" in str(cache.get("check")):
        notes.append(f"⚠️ 獨立對帳不符：{cache.get('check')}")
    elif cache.get("rc") == 3:
        notes.append(f"⚠️ 最近一次讀不到或不可信，數字是上一份：{cache.get('check')}")
    if age_min > CACHE_FRESH_MIN:
        notes.append(f"（{age_min:.0f} 分前讀到）")
    banner = board_mod.blocked_banner(list(cache.get("blocked") or []))
    return "；".join([x for x in (banner, line, *notes) if x])


def _cache_state(now: float, fresh_min: float) -> tuple[dict, str]:
    """`(快取, 不能用的原因)`；原因空字串＝欄位完好且夠新。"""
    cache = _read_json(CACHE_FILE)
    at = _number(cache.get("at"))
    if not (at and isinstance(cache.get("rc"), int)
            and isinstance(cache.get("master_overdue", 0), int)
            and isinstance(cache.get("master_ids", []), list)):
        return cache, "缺席或壞掉"
    if now - at > fresh_min * 60:
        return cache, f"過期（上次對帳 {datetime.fromtimestamp(at):%m-%d %H:%M}）"
    return cache, ""


def gate_reason(now: float, fresh_min: float = CACHE_FRESH_MIN) -> str:
    """Stop 閘（不讀 GitHub）：對帳不符、主控名下逾期、看板讀不到或快取不能用 ⇒ 推回文字。
    快取不能用時先叫背景刷新；守護從沒開過（本機沒讀到過看板）不擋，說明走 `gate_note`。"""
    cache, unusable = _cache_state(now, fresh_min)
    lines = []
    if unusable:
        how = _refresh(now)
        if not _guard_seen(cache):
            return ""
        lines.append(f"{STALE_HEAD}{unusable}，現在判不出有沒有新的無主紅（{how}）")
        if unusable == "缺席或壞掉":
            cache = {}
    elif cache["rc"] == 3 and _guard_seen(cache):
        lines.append(f"看板讀不到或不可信：{cache.get('check')}")
    if cache.get("rc") == 1:
        lines.append(f"看板與 GitHub 獨立對帳不符：{cache.get('check')}")
    if late := cache.get("master_overdue"):
        ids = "、".join(map(str, cache.get("master_ids") or []))
        lines.append(f"主控名下有 {late} 筆 CI 非綠逾期（run {ids}）")
    if not lines:
        return ""
    body = "\n".join(f"- {x}" for x in lines)
    return (f"🔴 CI 非綠看板：\n{body}\n出口：`python tools/ci_wait.py --board` 看逐筆；"
            "歸群判定或派修後 `python tools/ci_wait.py --board-check` 重判。")


def gate_note(_now: float) -> str:
    """只說明不擋：查過 GitHub、但從沒讀到過看板（守護沒開過）時的一行。"""
    cache = _read_json(CACHE_FILE)
    if cache.get("rc") != 3 or _guard_seen(cache):
        return ""
    return ("CI 看板：本機從沒讀到過看板（守護沒開？），非綠燈目前沒有人看；"
            "只說明不擋。出口：`python tools/ci_wait.py --board-check`。")


class BoardProbe:
    """`sessionctl watch` 的 `ci_red` 事件源：看板閘文字（只讀快取；過期由 `brief_line` 背景刷新）。
    同一段文字叫醒後 `REWAKE_MIN` 分內不再叫。"""

    def __init__(self) -> None:
        self.pending = ""
        self.stale_since: float | None = None

    def __call__(self) -> str | None:
        now = time.time()
        brief_line(now=now)
        text = gate_reason(now)
        if STALE_HEAD in text:  # 剛叫的背景刷新要一點時間；刷不回來才叫醒
            self.stale_since = now if self.stale_since is None else self.stale_since
            if now - self.stale_since < SPAWN_GAP_MIN * 60:
                return None
        else:
            self.stale_since = None
        last = _read_json(WOKE_FILE)
        if not text or (last.get("text") == text and now - float(last.get("at") or 0)
                        < REWAKE_MIN * 60):
            return None
        self.pending = text
        return text

    def settle(self) -> None:
        """watch 真的以 `ci_red` 叫醒時才記下（別的事件搶先時下一輪仍會判到）。"""
        try:
            (_trace_dir() / WOKE_FILE).write_text(
                json.dumps({"text": self.pending, "at": time.time()}, ensure_ascii=False),
                encoding="utf-8", newline="\n")
        except (OSError, ImportError) as exc:
            print(f"看板叫醒閂鎖寫不進去：{exc}", file=sys.stderr)


# ---------------------------------------------------------------- 派修
def source_of(issue: int) -> str:
    return f"{_SOURCE_PREFIX}{issue}"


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
    title = f"CI 缺陷群 #{issue} 修復：{board_mod.safe_text(group, 120)}"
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
    live = _live_rows(_oir_rows(root, run))
    opened: list[str] = []
    for issue, members in sorted(due.items()):
        if source_of(issue) in live:
            continue
        try:
            live[source_of(issue)] = _open(issue, members, root, run)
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


def dispatch(board: Board, *, root: Path, run: Runner, now: datetime,
             deps: repair.Deps | None = None) -> list[str]:
    """缺陷群進主控積壓，再交 `repair.attempt` 判要不要起無人修復窗口；回本次新開的 OIR id。
    個別群失敗不擋其他群與修復，最後一併 raise。"""
    if not board.trust.ok:
        raise ReadError(f"看板不可信，不派修：{board.trust.reason}")
    errors: list[str] = []
    opened, live = _sync_backlog(board, root, run, now, errors)
    if deps is None:
        deps = repair.default_deps(root)
        if not _may_spawn():  # 測試／CI：預設接縫不得起真的無人代理
            deps.claude = lambda: None

    def hide_from_backlog(issue: int, until: datetime) -> None:
        item_id = live.get(source_of(issue)) or live.get(HISTORY_SOURCE)
        if item_id:
            try:
                _oir(["snooze", item_id, "--by", BY, "--until",
                      until.isoformat(timespec="seconds"), "--why", "無人修復窗口進行中"],
                     root, run)
            except ReadError as exc:
                print(f"積壓項暫緩失敗：{exc}", file=sys.stderr)

    deps.on_start = hide_from_backlog
    print(repair.attempt(board, run=run, now=now, deps=deps).line())
    if errors:
        raise ReadError(f"積壓同步未完成（已開 {opened}）：{'；'.join(errors)}")
    return opened


# ---------------------------------------------------------------- 量測
def nongreen_rate(items: list[Item], resolved: list[dict], signals: list[dict], *,
                  total_runs: int, since_id: int) -> dict:
    """14 天非綠率（REQ-AP-CI-52）：窗內「曾經非綠」的 run／窗內建立的全部 run。

    `since_id`＝窗內建立的最小 run id（id 隨建立序遞增）、`total_runs`＝GitHub 清單上窗內建立的
    run 數。分子取 items∪resolved∪signals 的 run id，所以轉綠與刪除不會讓比率變好看；已刪除者
    清單上查不到，分母補回。failure／cancelled 只能從仍在母體的 items 分列。"""
    inside = {i.run.id: i.run.conclusion for i in items
              if i.run.status == "completed" and i.run.id >= since_id}
    gone = [r for r in resolved if int(r["id"]) >= since_id]
    ever = set(inside) | {int(r["id"]) for r in gone} | {
        int(s["run"]) for s in signals if int(s["run"]) >= since_id}
    total = total_runs + len({int(r["id"]) for r in gone if r.get("how") == "deleted"})
    if total <= 0 or len(ever) > total:
        raise ReadError(f"分母不成立：total={total} 非綠={len(ever)}")
    tally = Counter(inside.values())
    return {"rate": len(ever) / total, "nongreen": len(ever), "total": total,
            "failure": tally["failure"], "cancelled": tally["cancelled"],
            "target_met": len(ever) / total < 0.03}
