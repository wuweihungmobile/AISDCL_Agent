"""無主紅稽核（APD §21.14 斷點⑩；REQ-AP-CI-24；OI-20261217-031）。

WHY（暴露證據）：2026-12-17 晚 main 同時有兩支紅（c6aade97、63cb10b1 的 macos-compat-ci），
掌舵者兩度先於主控發現：「紅燈有無進行確認與修復？不要讓紅燈都沒人去檢討與修復」。§21.13
補了「紅了會叫醒」（`ci_red`）與「容量紅會一直重跑」（backoff），但沒有任何判準回答**這支紅現在
由誰負責**——主控為避 OI-026 誤判「先不掛驅動器」時，OIR CI 項在帳上、卻沒有任何東西在推它。

判準（純函式 `audit`；唯一住處）：main 上窗內每一支「尚未被同 workflow＋同 SHA 較晚 success 取代」
且已紅 ≥ 門檻分鐘（`mainred.threshold_minutes`）的 run，必須對得到下列負責狀態之一，否則＝無主紅：
- `fixed_by:<sha12>`：同 workflow 有後代綠（`heal.fixed_by_map`，git 祖先判準）。
- `in_progress:<run>`：同 workflow 在後代提交（或同 SHA 的改道 dispatch）上有進行中的 run。
- `superseded:<run>`：同 workflow 在後代提交上有較新的紅，且那支紅本身有主（同一個成因只追最新）。
  ＝「已由後代修復、但後代驗證未完成」（c6aade97 型：修正已在 main，後代的 macOS run 卡容量）
  的合法有主狀態；責任鏈一路追到後代綠（屆時轉 `fixed_by`）；後代那支若無主，舊紅回到下列判準。
- `backoff`：容量重跑／改道痕跡（即時、退避或 `ci_reroute_dispatch`）存在、未升級，且最後一次距今
  ≤ `BACKOFF_FRESH_MIN`（最長退避間隔＋30 分）——超過＝退避停擺（沒人再呼叫 heal／驅動器），
  不算有主。
- `oir_ci:<id>`：OIR 未結 CI 項（`check.ci` 為該 SHA 或其祖先、workflow 在清單內）**且**驅動器有效
  （fold 的 `undriven` 為假）。CI 項在帳上但沒驅動器＝不算（今天「先不掛驅動器」的情形）。
- `oir_work:<id>`：OIR 未結 work 項的文字（title／source／scope／brief）含該 SHA 12 碼或 run id，
  **且**有人負責（`oirview.work_owned`：claim 在 TTL 內，或立案未滿 `WORK_FRESH_HOURS`）——與
  `oir_ci` 同標準，沒人碰的舊項不得讓紅永遠有主。`in_progress` 另限 run 年齡 ≤ `IN_PROGRESS_MAX_MIN`
  （卡 queued 數天的 run 不是在跑）。
- `fix_branch:<分支>`：本機分支名含「引用該紅的未結 OIR 項 id」（修復分支已立）。
讀不到 gh ⇒ `unknown`（rc 3），不得當成沒有紅。結果另寫痕跡目錄 `ci_red_audit.json`，供 Stop hook
零子行程讀取（`gate_reason`）。
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import backoff, capacity, census, facts, heal, mainred, oirview
from .ghio import Runner, gh_json, parse_ts, run_key
from .greenproof import Prover, same_class
from .oirview import OirView, load_oir

VERDICT_PREFIX = "CI_RED_AUDIT="
CACHE_FILE = "ci_red_audit.json"
#: 退避痕跡的新鮮度：最長退避間隔＋30 分；超過＝沒有人在推退避（停擺），不算有主。
BACKOFF_FRESH_MIN = max(backoff.SCHEDULE_MINUTES) + 30
#: Stop hook 只信這麼新的稽核快取（watch 探針每 10 分、`--red-audit` 隨時可更新）。
GATE_FRESH_MIN = 60
#: `in_progress` 算有主的 run 年齡上限（分鐘）。WHY：GitHub 單 job 硬上限 360 分鐘，建立超過這麼久
#: 還沒 completed 的 run 不是「正在跑」而是卡死（queued 7 天仍 `!= completed`；QA P2-1），
#: 不得讓舊紅永遠有主。真容量排隊另由 `backoff` 痕跡負責。
IN_PROGRESS_MAX_MIN = 6 * 60
#: 撈滿＝窗可能截斷，更舊的紅未被稽核（P3 警告；分頁與補撈見 `heal.fetch_window_runs`）。
RUN_LIMIT = heal.RUN_LIMIT
#: 雲端守護 workflow（`.github/workflows/ci-red-guard.yml` 的 `name:` 與檔名）。
GUARD_WORKFLOW = census.GUARD_WORKFLOW
#: 守護每小時跑一次；逾此時數沒有成功 run ⇒ 出聲（GitHub 排程延遲與偶發失敗的寬限）。
GUARD_STALE_HOURS = 6
#: 排程觸發逾此時數沒有成功 ⇒ 只提示。WHY：本 repo 的每日排程實測慣遲 5～7 小時（2026-12），
#: 事件驅動的成功又會掩蓋排程全掉，故另看一次、門檻放寬到一天。
SCHEDULE_STALE_HOURS = 24
#: 預跑暫存分支前綴＝`autopilot.cipreflight.BRANCH_PREFIX`（兩處由測試對照；本層不 import 它）。
PREFLIGHT_PREFIX = "ci-preflight/"
_RERUN_EVENTS = (capacity.EVENT_WINDOW, capacity.EVENT_ANNOTATION, capacity.EVENT_BACKOFF,
                 capacity.EVENT_REROUTE)
_REPO = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class RedOwner:
    workflow: str
    run: int
    attempt: int
    sha: str
    minutes: float
    owner: str  # 空＝無主
    note: str = ""

    @property
    def key(self) -> str:
        return f"orphan:{self.run}:{self.attempt}"

    def line(self) -> str:
        tag = self.owner or "無主"
        tail = f"；{self.note}" if self.note else ""
        return (f"[{tag}] {self.workflow} run={self.run} attempt={self.attempt} "
                f"sha={self.sha[:12]} 已紅 {self.minutes:.0f} 分{tail}")


def _ts(value: object) -> datetime | None:
    got = parse_ts(value) if value else None
    return got.replace(tzinfo=UTC) if got is not None and got.tzinfo is None else got


def _age(r: dict, now: datetime) -> float:
    since = _ts(r.get("updatedAt")) or _ts(r.get("createdAt"))
    return (now - since).total_seconds() / 60 if since else 0.0


def _since_created(r: dict, now: datetime) -> float:
    """run 自建立起的分鐘數（讀不到建立時間＝0，保守算「新」＝維持舊行為）。"""
    made = _ts(r.get("createdAt"))
    return (now - made).total_seconds() / 60 if made else 0.0


def _item_text(item: dict) -> str:
    parts = [item.get(k) for k in ("title", "source", "scope", "brief", "why_not_auto")]
    return " ".join(str(p) for p in parts if p)


def _backoff_owner(rows: list[dict], now: datetime) -> tuple[bool, str]:
    if any(x.get("event") == capacity.EVENT_ESCALATED for x in rows):
        return False, "容量退避已逾 24 小時升級人工清單"
    stamps = [t for t in (_ts(x.get("at")) for x in rows if x.get("event") in _RERUN_EVENTS) if t]
    if not stamps:
        return False, ""
    idle = (now - max(stamps)).total_seconds() / 60
    if idle <= BACKOFF_FRESH_MIN:
        return True, ""
    return False, f"容量重跑痕跡停擺 {idle:.0f} 分（> {BACKOFF_FRESH_MIN} 分，沒有人再推退避）"


def _oir_owner(r: dict, oir: OirView | None, branches: list[str],
               is_ancestor: Callable[[str, str], bool], now: datetime) -> tuple[str, str]:
    if oir is None:
        return "", "OIR 讀不到"
    sha, rid = str(r.get("headSha") or ""), str(r.get("databaseId") or "")
    wf = r.get("workflowName")
    refs: list[str] = []
    notes: list[str] = []
    for it in oir.items:
        check = it.get("check") if isinstance(it.get("check"), dict) else {}
        ci = str(check.get("ci") or "")
        if ci and wf in (check.get("workflows") or [wf]) and (ci == sha or is_ancestor(ci, sha)):
            refs.append(it["id"])
            if not it.get("undriven"):
                return f"oir_ci:{it['id']}", ""
            notes.append(f"OIR CI 項 {it['id']} 無有效驅動器（{it.get('undriven_reason') or '?'}）")
        elif sha[:12] in _item_text(it) or (rid and rid in _item_text(it)):
            refs.append(it["id"])
            if it.get("kind") == "work":
                if oirview.work_owned(it, now):
                    return f"oir_work:{it['id']}", ""
                notes.append(f"OIR work 項 {it['id']} 已逾 {oirview.WORK_FRESH_HOURS} 小時"
                             "且無有效 claim")
    for b in branches:
        hit = next((i for i in refs if i in b), None)
        if hit:
            return f"fix_branch:{b}", ""
    return "", "；".join(notes)


def audit(runs: Iterable[dict], *, now: datetime, minutes: float, trace_rows: list[dict],
          oir: OirView | None, branches: list[str], fixed: dict[int, str],
          is_ancestor: Callable[[str, str], bool], branch: str = "main",
          prover: Prover | None = None) -> list[RedOwner]:
    """純函式：窗內未轉綠且紅 ≥ minutes 分的 run 各自的負責狀態（新到舊；`owner` 空＝無主）。"""
    pool = [r for r in runs if isinstance(r, dict)]
    reds = sorted(heal.unhealed_reds(pool, branch, prover),
                  key=lambda r: (_ts(r.get("createdAt")) or now, int(r.get("databaseId") or 0)),
                  reverse=True)
    owned: dict[int, str] = {}
    out: list[RedOwner] = []
    for r in reds:
        rid, att = run_key(r)
        wf, sha, age = str(r.get("workflowName") or "?"), str(r.get("headSha") or ""), _age(r, now)
        t0 = _ts(r.get("createdAt")) or now
        # 較晚的同 workflow run：後代提交上的，或**同一 SHA** 上的（容量改道 dispatch 出來的新 run）
        later = [o for o in pool if o is not r and o.get("workflowName") == wf
                 and o.get("headBranch", branch) == branch
                 and (prover.covers(r, o) if prover else same_class(r, o))
                 and (_ts(o.get("createdAt")) or now) > t0
                 and (o.get("headSha") == sha or is_ancestor(sha, str(o.get("headSha") or "")))]
        owner, note = "", ""
        if rid in fixed:
            owner = f"fixed_by:{fixed[rid]}"
        elif run := next((o for o in later if o.get("status") != "completed"
                          and _since_created(o, now) <= IN_PROGRESS_MAX_MIN), None):
            owner = f"in_progress:{run.get('databaseId')}"
        elif run := next((o for o in later if owned.get(int(o.get("databaseId") or 0))), None):
            owner = f"superseded:{run.get('databaseId')}"
        else:
            ok, note = _backoff_owner([x for x in trace_rows if int(x.get("run") or 0) == rid], now)
            if ok:
                owner = "backoff"
            else:
                owner, why = _oir_owner(r, oir, branches, is_ancestor, now)
                note = "；".join(n for n in (note, why) if n and not owner)
        owned[rid] = owner
        if age >= minutes:
            out.append(RedOwner(wf, rid, att, sha, age, owner, note))
    return out


def verdict_line(rows: list[RedOwner], oir: OirView | None) -> str:
    orphans = [x for x in rows if not x.owner]
    tail = " oir=unreadable" if oir is None else ""
    return (f"{VERDICT_PREFIX}{'orphan' if orphans else 'ok'} n={len(orphans)} "
            f"red={len(rows)}{tail}")


# ---------------------------------------------------------------- 真依賴（可注入）
def git_runner(argv: list[str]) -> tuple[int, str, str]:
    r = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                       cwd=str(_REPO), timeout=60, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, r.stdout or "", r.stderr or ""


def ancestor_fn(run: Runner) -> Callable[[str, str], bool]:
    memo: dict[tuple[str, str], bool] = {}

    def is_anc(a: str, b: str) -> bool:
        if not a or not b:
            return False
        if (a, b) not in memo:
            try:
                memo[(a, b)] = run(["git", "merge-base", "--is-ancestor", a, b])[0] == 0
            except (OSError, subprocess.SubprocessError):
                memo[(a, b)] = False
        return memo[(a, b)]
    return is_anc


def local_branches(run: Runner) -> list[str]:
    try:
        rc, out, _ = run(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"])
    except (OSError, subprocess.SubprocessError):
        return []
    return [b for b in out.splitlines() if b.strip()] if rc == 0 else []


def _trace_dir() -> Path:
    import endurance_env  # noqa: PLC0415 — tools/lib 已由套件 __init__ 補進 sys.path
    return endurance_env.trace_dir()


def read_cache() -> dict:
    """稽核快取內容；缺席／壞檔＝空字典。"""
    try:
        body = json.loads((_trace_dir() / CACHE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return body if isinstance(body, dict) else {}


def guard_last_ok(run: Runner, event: str = "") -> float | None:
    """雲端守護最近一次成功的時戳；0＝查得到但從沒成功過；None＝查不到（未合入、gh 壞）。
    `event` 非空＝只看該觸發事件。"""
    data = gh_json(["gh", "run", "list", "--workflow", f"{GUARD_WORKFLOW}.yml", "--status",
                    "success", *(["--event", event] if event else []),
                    "--limit", "1", "--json", "updatedAt,conclusion"], run)
    if not isinstance(data, list):
        return None
    stamps = [t for t in (_ts(r.get("updatedAt")) for r in data
                          if isinstance(r, dict) and r.get("conclusion") == "success") if t]
    return max(stamps).timestamp() if stamps else 0.0


def guard_note(last_ok: float | None, now: float) -> str:
    """守護太久沒成功 ⇒ 一句警告；查不到或仍新鮮 ⇒ 空字串。"""
    if last_ok is None or now - last_ok <= GUARD_STALE_HOURS * 3600:
        return ""
    age = f"最近一次成功已 {(now - last_ok) / 3600:.0f} 小時" if last_ok else "從未成功過"
    return f"雲端守護 {GUARD_WORKFLOW} {age}（gh workflow view {GUARD_WORKFLOW}.yml）"


def schedule_note(last_ok: float | None, now: float) -> str:
    """守護的排程觸發太久沒成功 ⇒ 一句提示（不當紅）；查不到或仍新鮮 ⇒ 空字串。"""
    if last_ok is None or now - last_ok <= SCHEDULE_STALE_HOURS * 3600:
        return ""
    age = f"最近一次成功已 {(now - last_ok) / 3600:.0f} 小時" if last_ok else "從未成功過"
    return f"雲端守護的排程觸發{age}（事件驅動仍在推進；排程只是備援）"


def write_cache(rows: list[RedOwner], now: datetime, line: str,
                guard_ok: float | None = None, schedule_ok: float | None = None) -> None:
    prev = read_cache()
    body = {"at": now.timestamp(), "verdict": line,
            "guard_ok_at": guard_ok if guard_ok is not None else prev.get("guard_ok_at"),
            "schedule_ok_at": schedule_ok if schedule_ok is not None
            else prev.get("schedule_ok_at"),
            "orphans": [asdict(x) | {"text": x.line()} for x in rows if not x.owner]}
    try:
        (_trace_dir() / CACHE_FILE).write_text(json.dumps(body, ensure_ascii=False),
                                               encoding="utf-8")
    except (OSError, ImportError):
        pass


def audit_runs(runs: list[dict], now: datetime, minutes: float, *, run: Runner = git_runner,
               root: Path = _REPO, branch: str = "main",
               guard_ok: float | None = None,
               schedule_ok: float | None = None) -> tuple[list[RedOwner], str]:
    """以真依賴稽核一份 run 清單並寫快取；回 (逐 run 結果, 末行)。watch 探針與 CLI 共用。"""
    is_anc = ancestor_fn(run)
    prover = Prover(run)
    reds = heal.unhealed_reds(runs, branch, prover)
    oir = load_oir(root, now)
    local = capacity.read_trace_rows()
    trace = local + facts.unrecorded(facts.facts_rows(reds, runs, run, now), local)
    rows = audit(runs, now=now, minutes=minutes, trace_rows=trace, oir=oir,
                 branches=local_branches(run), fixed=heal.fixed_by_map(reds, runs, run, prover),
                 is_ancestor=is_anc, branch=branch, prover=prover)
    line = verdict_line(rows, oir)
    write_cache(rows, now, line, guard_ok, schedule_ok)
    return rows, line


def cache_age_min(now: float) -> float | None:
    """稽核快取距 `now` 幾分鐘；讀不到＝None（`sweep` 節流用）。"""
    try:
        body = json.loads((_trace_dir() / CACHE_FILE).read_text(encoding="utf-8"))
        return (now - float(body["at"])) / 60
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        return None


def gate_reason(now: float, fresh_min: float = GATE_FRESH_MIN) -> str:
    """Stop hook 用（零子行程、只讀快取）：新鮮快取有無主紅 ⇒ 推回文字；否則空字串。"""
    try:
        body = json.loads((_trace_dir() / CACHE_FILE).read_text(encoding="utf-8"))
        at, orphans = float(body["at"]), list(body.get("orphans") or [])
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        return ""
    if not orphans or now - at > fresh_min * 60:
        return ""
    rows = "\n".join(f"- {o.get('text')}" for o in orphans[:5])
    return (f"🔴 main 上有 {len(orphans)} 支無主紅 CI（沒有退避重跑、沒有有效 OIR 驅動器、沒有修復"
            f"分支／work 項、也沒有後代綠）：\n{rows}\n出口：`python tools/ci_wait.py --heal-red`"
            "（容量類重跑）；真缺陷 ⇒ `python tools/openitems.py open --kind work …` 立修復項"
            "並派代理（或 `drive` 掛驅動器）；處置後 `python tools/ci_wait.py --red-audit` 重判。")


def window_warnings(n_runs: int, since_days: int, run: Runner) -> list[str]:
    """稽核盲區警告（只警示、不改判決）：①撈滿 `RUN_LIMIT` ＝更舊的紅被截掉未稽核；②遠端殘留
    `ci-preflight/*` 預跑分支（merge 預跑結束必刪；殘留＝行程被硬殺，會一直觸發 push 事件）。"""
    out: list[str] = []
    if n_runs >= RUN_LIMIT:
        out.append(f"WARN 稽核窗撈滿 {RUN_LIMIT} 支 run（--since-days {since_days}）：窗內更舊的紅"
                   "可能未被稽核；縮小 --since-days 重跑可補看")
    try:
        rc, text, _ = run(["git", "ls-remote", "--heads", "origin", f"{PREFLIGHT_PREFIX}*"])
    except (OSError, subprocess.SubprocessError):
        rc, text = 1, ""
    left = [ln.split("refs/heads/", 1)[1] for ln in text.splitlines() if "refs/heads/" in ln]
    if rc == 0 and left:
        out.append(f"WARN 遠端殘留 {len(left)} 支預跑暫存分支（{', '.join(left[:3])}）："
                   "沒有進行中的 merge 即為殘留，清除：git push origin --delete <分支>")
    return out


def cli_main(*, since_days: int, branch: str, run: Runner, emit: Callable[[str], None],
             now: Callable[[], datetime] = lambda: datetime.now(UTC), env=None,
             root: Path = _REPO) -> int:
    """`ci_wait --red-audit`：rc 0 無無主紅｜1 有無主紅｜3 讀不到 run 清單；`root`＝OIR 根。"""
    since = (now() - timedelta(days=since_days)).strftime("%Y-%m-%d")
    runs, full = heal.fetch_window_runs(run, branch, since)
    if runs is None:
        emit(f"{VERDICT_PREFIX}unknown reason=query_failed")
        return 3
    guard, scheduled = guard_last_ok(run), guard_last_ok(run, "schedule")
    rows, line = audit_runs(runs, now(), mainred.threshold_minutes(env, warn=emit), run=run,
                            root=root, branch=branch, guard_ok=guard, schedule_ok=scheduled)
    for x in rows:
        emit(x.line())
    for warning in window_warnings(RUN_LIMIT if full else 0, since_days, run):
        emit(warning)
    for note in (guard_note(guard, now().timestamp()),
                 schedule_note(scheduled, now().timestamp())):
        if note:
            emit(f"WARN {note}")
    emit(line)
    return 1 if any(not x.owner for x in rows) else 0
