"""「main 紅持續 N 分鐘」判準與探針（REQ-AP-CI-21；OI-20261217-029；APD §21.13 斷點③）。

WHY：2026-12-17 c6aade97 的 macos-compat-ci 紅了約 3 小時，**掌舵者先於主控發現**——
`ci_wait` 判 fail 後，heal 只在推送 CI 綠後跑、OIR CI 驅動器排程被撤，主控身上沒有任何一條
訊號會因「main 現在是紅的」而響。本模組是該判準的唯一住處，`sessionctl watch` 的 `ci_red`
事件與 `ci_wait --main-red` 都呼叫它。

判準（純函式 `judge`）：每條 workflow 取 main 上**最新**的 run（createdAt，同刻取 id 大者）；
它 completed 且結論屬 `census.RED`，且自 `updatedAt`（該 attempt 結束）起已 ≥ 門檻分鐘 ⇒ 列入。
進行中（含重跑排隊中）不算紅；較舊提交上的紅已被更新的 run 取代、也不算（那是 heal 的母體）。
門檻：出廠 30 分；`AUTOSDD_CI_RED_MINUTES` **只准下修**（大於出廠、非數字、<1 ⇒ 出聲退回 30）。

探針（`WatchProbe`，給 watch 每輪呼叫）：gh 讀取最多每 `PROBE_MINUTES` 一次，結果快取在
痕跡目錄 `ci_main_red_probe.json`（跨 watch 行程共用）；**沒有任何快取**時第一次探測延到 watch
啟動 `FIRST_PROBE_SECONDS` 之後（起手不打網路；也讓短命的 watch 子行程測試不外呼）。同一
(run, attempt) 叫醒過一次後閂鎖 `RENOTIFY_MINUTES`，之後仍紅再叫。gh 讀不到＝本輪不判（不叫醒、
不寫快取），不得把「量不到」當成「綠」或「紅」。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .census import RED, trusted
from .ghio import Runner, gh_json, parse_ts

THRESHOLD_ENV = "AUTOSDD_CI_RED_MINUTES"
DEFAULT_MINUTES = 30.0
PROBE_MINUTES = 10.0
FIRST_PROBE_SECONDS = 120.0
RENOTIFY_MINUTES = 120.0
PROBE_FILE, LATCH_FILE = "ci_main_red_probe.json", "ci_main_red_latch.json"
LIST_FIELDS = ("databaseId,workflowName,conclusion,status,headSha,headBranch,createdAt,"
               "updatedAt,attempt,event")
VERDICT_PREFIX = "CI_MAIN_RED_VERDICT="
_REPO = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Red:
    workflow: str
    run: int
    attempt: int
    sha: str
    conclusion: str
    minutes: float

    @property
    def key(self) -> str:
        return f"{self.run}:{self.attempt}"

    def line(self) -> str:
        return (f"{self.workflow} run={self.run} attempt={self.attempt} sha={self.sha[:12]} "
                f"{self.conclusion} 已紅 {self.minutes:.0f} 分")


def threshold_minutes(env=None, warn: Callable[[str], None] | None = None) -> float:
    """門檻分鐘：env 只准下修；病態值出聲退回出廠值。"""
    raw = str((os.environ if env is None else env).get(THRESHOLD_ENV) or "").strip()
    if not raw:
        return DEFAULT_MINUTES
    try:
        val = float(raw)
    except ValueError:
        val = -1.0
    if 1 <= val <= DEFAULT_MINUTES:
        return val
    (warn or (lambda m: print(m, file=sys.stderr)))(
        f"⚠️ {THRESHOLD_ENV}={raw!r} 不合法（只准 1～{DEFAULT_MINUTES:g}，只准下修）"
        f"⇒ 退回 {DEFAULT_MINUTES:g}")
    return DEFAULT_MINUTES


def _ts(value: object) -> datetime | None:
    got = parse_ts(value) if value else None
    return got.replace(tzinfo=UTC) if got is not None and got.tzinfo is None else got


def judge(runs: Iterable[dict], now: datetime, minutes: float, branch: str = "main") -> list[Red]:
    """純函式：main 上「各 workflow 最新 run 已紅 ≥ minutes 分」的清單（依 workflow 名排序）。"""
    latest: dict[str, dict] = {}
    floor = datetime.min.replace(tzinfo=UTC)
    for r in runs:
        if not isinstance(r, dict) or r.get("headBranch", branch) != branch or not trusted(r):
            continue
        wf = str(r.get("workflowName") or "?")
        rank = (_ts(r.get("createdAt")) or floor, int(r.get("databaseId") or 0))
        cur = latest.get(wf)
        if cur is None or rank > (_ts(cur.get("createdAt")) or floor,
                                  int(cur.get("databaseId") or 0)):
            latest[wf] = r
    out: list[Red] = []
    for wf, r in sorted(latest.items()):
        if r.get("status") != "completed" or r.get("conclusion") not in RED:
            continue
        since = _ts(r.get("updatedAt")) or _ts(r.get("createdAt"))
        age = (now - since).total_seconds() / 60 if since else 0.0
        if age >= minutes:
            out.append(Red(wf, int(r.get("databaseId") or 0), int(r.get("attempt") or 1),
                           str(r.get("headSha") or ""), str(r.get("conclusion")), age))
    return out


def query(run: Runner, branch: str = "main") -> list[dict] | None:
    data = gh_json(["gh", "run", "list", "--branch", branch, "--limit", "60", "--json",
                    LIST_FIELDS], run)
    return data if isinstance(data, list) else None


def repo_runner(argv: list[str]) -> tuple[int, str, str]:
    """以 repo 根為 cwd 的 gh 執行（watch 的 cwd 不保證是 repo；gh 由 git remote 推 repo）。"""
    r = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                       cwd=str(_REPO), timeout=60, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, r.stdout or "", r.stderr or ""


def _trace_dir() -> Path:
    import endurance_env  # tools/lib 已由套件 __init__ 補進 sys.path
    return endurance_env.trace_dir()


def _read(name: str) -> dict:
    try:
        data = json.loads((_trace_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(name: str, data: dict) -> None:
    try:
        (_trace_dir() / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except (OSError, ImportError):
        pass


def refresh_audit(runs: list[dict], now: float, minutes: float) -> None:
    """無主紅稽核快取跟著探針的同一份 run 清單刷新（Stop hook 只讀快取、零子行程；REQ-AP-CI-24）。
    任何失敗都不得影響 `ci_red` 本身（快取變舊 ⇒ 閘門自然不信它）。"""
    try:
        from . import redaudit  # noqa: PLC0415 — redaudit 依賴本模組，延遲載入避循環 import
        redaudit.audit_runs(runs, datetime.fromtimestamp(now, UTC), minutes)
    except Exception:  # noqa: BLE001,S110 — 稽核是旁路；失敗由快取時戳變舊顯形
        pass


class WatchProbe:
    """`sessionctl watch` 每輪呼叫：回事件明細字串（該叫醒）或 None。時鐘與 runner 可注入。"""

    def __init__(self, started: float, *, run: Runner = repo_runner, env=None,
                 now_fn: Callable[[], float] | None = None, audit: bool | None = None) -> None:
        import time
        self.started, self.run = started, run
        # 稽核快取只在真 gh 讀取時刷新：注入假 runner 的測試不得把假資料寫進 Stop hook 讀的快取
        self.audit = (run is repo_runner) if audit is None else audit
        self.minutes = threshold_minutes(env)
        self.now_fn = now_fn or time.time
        self.pending: dict[str, float] = {}

    def settle(self) -> None:
        """watch 真的以 `ci_red` 叫醒時才呼叫：把這次的 (run, attempt) 寫進閂鎖（別的事件搶先時
        不寫，下一輪仍會判到它）。"""
        if self.pending:
            _write(LATCH_FILE, {**_read(LATCH_FILE), **self.pending})

    def _runs(self, now: float) -> list[dict] | None:
        cache = _read(PROBE_FILE)
        at = cache.get("probed_at")
        fresh = isinstance(at, (int, float)) and now - at < PROBE_MINUTES * 60
        if fresh:  # 讀不到也快取（runs=None）：gh 壞時不得每輪 30 秒打一次
            return cache["runs"] if isinstance(cache.get("runs"), list) else None
        if not cache and now - self.started < FIRST_PROBE_SECONDS:
            return None
        runs = query(self.run)
        _write(PROBE_FILE, {"probed_at": now, "runs": runs})
        if runs is not None and self.audit:
            refresh_audit(runs, now, self.minutes)
        return runs

    def __call__(self) -> str | None:
        now = self.now_fn()
        self.pending = {}
        runs = self._runs(now)
        if runs is None:
            return None
        reds = judge(runs, datetime.fromtimestamp(now, UTC), self.minutes)
        latch = _read(LATCH_FILE)
        due = [r for r in reds if now - float(latch.get(r.key, 0)) >= RENOTIFY_MINUTES * 60]
        self.pending = {r.key: now for r in due}
        if not due:
            return None
        rows = "\n".join(f"  - {r.line()}" for r in due)
        return f"main 上的 workflow 已紅 ≥ {self.minutes:g} 分（同一 attempt 每 " \
               f"{RENOTIFY_MINUTES:g} 分至多叫醒一次）：\n{rows}"


def cli_main(*, branch: str, run: Runner, emit: Callable[[str], None],
             now: Callable[[], datetime] = lambda: datetime.now(UTC), env=None) -> int:
    """`ci_wait --main-red`：同一判準的一次性查詢；rc 0（含紅，判決在末行）｜3 讀不到。"""
    runs = query(run, branch)
    if runs is None:
        emit(f"{VERDICT_PREFIX}unknown reason=query_failed")
        return 3
    minutes = threshold_minutes(env, warn=emit)
    reds = judge(runs, now(), minutes, branch)
    for r in reds:
        emit(r.line())
    emit(f"{VERDICT_PREFIX}{'red' if reds else 'ok'} red={len(reds)} minutes={minutes:g}")
    return 0
