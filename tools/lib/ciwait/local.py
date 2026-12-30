"""看板的本機端：獨立對帳、簡報行、完成閘、派修（REQ-AP-CI-46／48；APD §21.12 四、七）。

本機是雲端守護之外的第二來源：`check` 自己查 GitHub 的逐結論計數比看板，不信看板自報的數字。
簡報與 Stop 閘只讀 `check` 寫下的快取（零 gh 呼叫），過期時背景起一支 `ci_wait --board-check`。

派修做兩件事（REQ-AP-CI-53）：①缺陷群進主控積壓（OIR `kind=work`、scope `ci-board`，冪等鍵＝
缺陷群 Issue 編號；群解掉就結案）；②沒有互動視窗時由 `repair.attempt` 起一個無人修復窗口。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import actuate, gate, population, repair, repairfix, stopgate, verdicts
from . import board as board_mod
from .backlog import (  # noqa: F401 — SCOPE／source_of 是本模組對外座標
    BY,
    HISTORY_SOURCE,
    SCOPE,
    _oir,
    _sync_backlog,
    source_of,
)
from .gate import STALE_HOURS
from .ghio import Runner, parse_ts
from .model import HIDDEN, SELF_WORKFLOWS, TERMINAL, Board, Item, ReadError, RunFact, outside
from .stopgate import (  # noqa: F401 — 收工關住 `stopgate`；舊名是 hook／watch／測試的對外座標
    CACHE_FILE,
    CACHE_FRESH_MIN,
    GATE_FILE,
    REWAKE_MIN,
    SPAWN_GAP_MIN,
    STALE_HEAD,
    gate_reason,
    stop_gate,
)

#: 看板清單時間之後的非綠超過這麼久還沒入板＝守護停擺（一個排程週期含 GitHub 遲到）。
UNLISTED_GRACE_MIN = STALE_HOURS * 60
WOKE_FILE = "ci_board_woke.json"
#: 收工推回與簡報至多列幾筆。
SHOWN = 5
#: 未結案的紅老過這麼多天就每次點名（滿 30 天守衛不再擋、GitHub 不准重跑，先講）。
AGING_DAYS = 25


# ---------------------------------------------------------------- 獨立對帳
def _diff(board: Board, run: Runner) -> tuple[list[int], list[int], int, list[RunFact]]:
    """逐筆比對（只在計數不等時做）：`(看板漏的, 看板多的, 看板之後的變動數, 之後未入板的非綠)`。
    看板開始取清單之後才變動的 run 不算不一致。"""
    runs = population.list_runs(run)
    live = {f.id: f for f in runs}
    nongreen = {f.id for f in population.nongreen(runs)}
    cutoff = board.generated_at
    have = {i.run.id for i in board.items if i.run.conclusion != HIDDEN}
    missing = [i for i in sorted(nongreen - have) if live[i].updated_at <= cutoff]
    extra = [i.run.id for i in board.items if i.run.conclusion != HIDDEN
             and i.run.status == "completed" and i.run.id not in nongreen
             and (i.run.id not in live or live[i.run.id].updated_at <= cutoff)]
    unlisted = [live[i] for i in sorted(nongreen - have) if live[i].updated_at > cutoff]
    return missing, sorted(extra), sum(1 for f in runs if f.updated_at > cutoff), unlisted


def _sample(board: Board, run: Runner) -> tuple[list[int], list[int]]:
    """最新 `population.HEAD_PAGES` 頁逐 id 比對（計數相等時也做：同結論一多一少看不出來）。"""
    have = {i.run.id for i in board.items if i.run.status == "completed"
            and i.run.conclusion != HIDDEN}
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
    # 「run 綠、job 紅」在 GitHub 的計數是 success，由看板逐支查 job，這裡不比
    listed = Counter(i.run.conclusion for i in board.items if i.run.status == "completed"
                     and i.run.conclusion != HIDDEN)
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
    masked = sum(1 for i in board.items if i.run.conclusion == HIDDEN)
    return 0, (f"CI_BOARD_CHECK=ok nongreen={sum(listed.values())}"
               f"{f' hidden={masked}' if masked else ''}{detail}")


def _aging(board: Board, now: datetime) -> str:
    old = sorted(i.run.id for i in board.items
                 if i.state not in TERMINAL and not outside(i.run)
                 and now - i.run.created_at > timedelta(days=AGING_DAYS))
    return (f"逾 {AGING_DAYS} 天仍未結案的紅 {len(old)} 筆（滿 30 天守衛就不再擋）：{_ids(old)}；"
            "`ci_wait.py --board` 看逐筆、`--board-verdict` 下判定") if old else ""


def check(run: Runner, now: datetime,
          facts: Callable[[], list[str]] = list) -> tuple[int, str]:
    """rc 0 一致｜1 不一致或看板過期｜3 讀不到／不可信。對帳與守衛判決（`gate.judge`）都寫快取。
    `facts`＝修正卡在本機哪一步（`localfacts.collect`；CLI 給，測試與雲端不查）。"""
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
        except ReadError as exc:  # 讀不到保留上一份清單（write_cache 只覆寫有給的鍵）
            print(f"BLOCKED 標籤讀不到：{exc}", file=sys.stderr)
        board = board_mod.apply_blocked(verdicts.apply(board), list(seen.get("blocked") or []))
        seen |= {"summary": board_mod.summary_line(board, now), "aging": _aging(board, now),
                 "generated_at": board.generated_at.isoformat()}
    got = gate.evaluate("stop", run=run, now=now, loaded=board)
    work = [f"run {b.run}（{b.workflow}，{f'#{b.issue}' if b.issue else '未立單'}）沒有合理理由："
            f"{b.missing}" for b in got.blocked[:SHOWN]]
    if len(got.blocked) > SHOWN:
        work.append(f"另有 {len(got.blocked) - SHOWN} 筆沒有理由的非綠")
    tries = {i.run.id: i.run.attempt for i in board.items} if board else {}
    ids = [f"{b.run}.{tries.get(b.run, 0)}" for b in got.blocked]
    if got.rc == gate.UNKNOWN:  # 這次判不出：上次還擋著的不能因此消失
        last = stopgate.read_json(CACHE_FILE).get("red_gate")
        last = last if isinstance(last, dict) else {}
        work, ids = list(last.get("work") or []), list(last.get("ids") or [])
    stopgate.write_cache(at=now.timestamp(), rc=rc, check=line, facts=facts(), red_gate={
        "rc": got.rc, "reason": got.reason, "line": got.line(), "work": work,
        "ids": ids}, **seen)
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
        state = board_mod.apply_blocked(verdicts.apply(state), board_mod.blocked_issues(run))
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
    live = [i.run.id for i in verdicts.apply(state).items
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
        own = {r.id for r in window if r.workflow in SELF_WORKFLOWS}
        if len(window) == len(own):
            raise ReadError("窗內沒有任何 run")
        since_id = min(r.id for r in window)
        got = nongreen_rate(state.items, state.resolved, state.signals,
                            total_runs=len(window) - len(own), since_id=since_id, own=own)
    except ReadError as exc:
        return 3, f"CI_BOARD_RATE=unknown reason={' '.join(str(exc).split())}"
    line = (f"CI_BOARD_RATE=ok rate={got['rate']:.1%} nongreen={got['nongreen']} "
            f"total={got['total']} failure={got['failure']} cancelled={got['cancelled']} "
            f"days={days} target=<3% met={'yes' if got['target_met'] else 'no'}")
    if got["unattributed"]:  # 舊帳沒記 workflow：可能含守護自己的紀錄，隨 14 天窗淘汰
        line += f" unattributed={got['unattributed']}"
    if age := _stale_hours(state, now):
        return 1, f"{line} stale={age:.1f}h"
    return 0, line


# ---------------------------------------------------------------- 簡報與完成閘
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


def _late_fixes(now: float) -> list[str]:
    """放太久沒合入的修正檔；看板讀不到時照樣要說（它只看本機檔案）。"""
    late = repairfix.overdue(stopgate.trace_dir(), datetime.fromtimestamp(now, UTC))
    return [f"🔴 #{issue} {text}" for issue, text in sorted(late.items())]


def brief_line(*, now: float | None = None) -> str:
    """開窗簡報：與 CLI 同一行 `CI_BOARD=…`，過期／讀不到／對帳不符附在後面。"""
    now = time.time() if now is None else now
    cache = stopgate.read_json(CACHE_FILE)
    age_min = (now - stopgate.number(cache.get("at"))) / 60
    asked = (stopgate.refresh(now)
             if age_min > CACHE_FRESH_MIN or stopgate.sync_owed(cache, now) else "")
    line = cache.get("summary")
    if not line:
        why = cache.get("check") or "尚無本機快取（背景查詢中）"
        return "；".join([f"CI_BOARD=unknown reason=看板讀不到：{why}", *_late_fixes(now)])
    notes = []
    built = parse_ts(cache.get("generated_at"))
    if built is not None and now - built.timestamp() > STALE_HOURS * 3600:
        notes.append(f"⚠️ 看板已過期 {(now - built.timestamp()) / 3600:.0f} 小時（守護可能停擺）；"
                     "補一趟 `python tools/ci_wait.py --board-refresh`")
    unlisted = " unlisted=" in str(cache.get("check"))
    offline = age_min > CACHE_FRESH_MIN
    if unlisted or offline or notes or cache.get("rc") != 0:  # 不是現況的數字不得印成 ok
        line = str(line).replace("CI_BOARD=ok ", "CI_BOARD=unknown ", 1)
    if unlisted:  # 看板之後另有非綠：清單上的數字不算現況
        notes.append(f"⚠️ 看板之後另有非綠未入板（守護可能停擺）：{cache.get('check')}")
    if cache.get("rc") == 1 and "missing=" in str(cache.get("check")):
        notes.append(f"⚠️ 獨立對帳不符：{cache.get('check')}")
    elif cache.get("rc") == 3:
        notes.append(f"⚠️ 最近一次讀不到或不可信，數字是上一份：{cache.get('check')}")
    if offline:
        doing = "背景正在查" if asked.startswith(("已派", "背景查詢已派出")) else asked
        notes.append(f"⚠️ 本機離線 {age_min / 60:.0f} 小時，新紅還沒查，{doing}；"
                     "補一趟 `python tools/ci_wait.py --board-refresh`")
    if aging := cache.get("aging"):
        notes.append(f"🟡 {aging}")
    banner = board_mod.blocked_banner(list(cache.get("blocked") or []))
    return "；".join([x for x in (banner, line, *_late_fixes(now), *notes) if x])


class BoardProbe:
    """`sessionctl watch` 的 `ci_red` 事件源：看板閘文字（只讀快取；過期由 `brief_line` 背景刷新）。
    同一批紅叫醒後 `REWAKE_MIN` 分內不再叫；多出新的紅才再叫。"""

    def __init__(self) -> None:
        self.pending, self.keys = "", set()
        self.stale_since: float | None = None

    def __call__(self) -> str | None:
        now = time.time()
        brief_line(now=now)
        text = gate_reason(now, remember=False)
        if STALE_HEAD in text:  # 剛叫的背景刷新要一點時間；刷不回來才叫醒
            self.stale_since = now if self.stale_since is None else self.stale_since
            if now - self.stale_since < SPAWN_GAP_MIN * 60:
                return None
        else:
            self.stale_since = None
        last = stopgate.read_json(WOKE_FILE)
        keys = stopgate.woke_keys(text)
        if not text or stopgate.same_batch(last, keys, now):
            return None
        self.pending, self.keys = text, keys
        return text

    def settle(self) -> None:
        """watch 真的以 `ci_red` 叫醒時才記下（別的事件搶先時下一輪仍會判到）。"""
        try:
            (stopgate.trace_dir() / WOKE_FILE).write_text(
                json.dumps({"keys": sorted(self.keys), "text": self.pending,
                            "at": time.time()}, ensure_ascii=False),
                encoding="utf-8", newline="\n")
        except (OSError, ImportError) as exc:
            print(f"看板叫醒閂鎖寫不進去：{exc}", file=sys.stderr)


# ---------------------------------------------------------------- 派修
def dispatch(board: Board, *, root: Path, run: Runner, now: datetime,
             deps: repair.Deps | None = None) -> list[str]:
    """缺陷群進主控積壓，再交 `repair.attempt` 判要不要起無人修復窗口；回本次新開的 OIR id。
    個別群失敗不擋其他群與修復，最後一併 raise。"""
    if not board.trust.ok:
        raise ReadError(f"看板不可信，不派修：{board.trust.reason}")
    errors: list[str] = []
    board = verdicts.apply(board)  # 剛判過根治的群不再派人修
    opened, live = _sync_backlog(board, root, run, now, errors)
    if deps is None:
        deps = repair.default_deps(root)
        if not stopgate.may_spawn():  # 測試／CI：預設接縫不得起真的無人代理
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
                  total_runs: int, since_id: int, own: set[int] = frozenset()) -> dict:
    """14 天非綠率（REQ-AP-CI-52）：窗內「曾經非綠」的 run／窗內建立的全部 run。

    `since_id`＝窗內建立的最小 run id（id 隨建立序遞增）、`total_runs`＝GitHub 清單上窗內建立的
    run 數。分子取 items∪resolved∪signals 的 run id，所以轉綠與刪除不會讓比率變好看；已刪除者
    清單上查不到，分母補回。failure／cancelled 只能從仍在母體的 items 分列。

    分子分母都不含守護自己（`SELF_WORKFLOWS`）：它的綠紀錄會被清掉，算進分母比率就被動升高。
    `own`＝清單上屬守護的 run id（`total_runs` 已不含它們）。"""
    mine = set(own) | {i.run.id for i in items if i.run.workflow in SELF_WORKFLOWS}
    mine |= {int(r["id"]) for r in resolved if r.get("workflow") in SELF_WORKFLOWS}
    mine |= {int(s["run"]) for s in signals
             if str(s.get("key") or "").split("|")[0] in SELF_WORKFLOWS}
    inside = {i.run.id: i.run.conclusion for i in items
              if i.run.status == "completed" and i.run.id >= since_id and i.run.id not in mine}
    gone = [r for r in resolved if int(r["id"]) >= since_id and int(r["id"]) not in mine]
    ever = set(inside) | {int(r["id"]) for r in gone} | {
        int(s["run"]) for s in signals
        if int(s["run"]) >= since_id and int(s["run"]) not in mine}
    deleted = [r for r in gone if r.get("how") == "deleted"]
    total = total_runs + len({int(r["id"]) for r in deleted})
    if total <= 0 or len(ever) > total:
        raise ReadError(f"分母不成立：total={total} 非綠={len(ever)}")
    tally = Counter(inside.values())
    return {"rate": len(ever) / total, "nongreen": len(ever), "total": total,
            "failure": tally["failure"], "cancelled": tally["cancelled"],
            "target_met": len(ever) / total < 0.03,
            "unattributed": len({int(r["id"]) for r in deleted if not r.get("workflow")})}
