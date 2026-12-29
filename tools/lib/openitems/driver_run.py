"""`run-driver <id>`：排程觸發後的一次執行（DES §5.1 第 0～7 步；
REQ-WP-08／11／12／13／19／27／28／102）。

判決一律寫進 OIR 事件、末行 `OPENITEMS_DRIVER=<result> id=<id> n=<n> [extra…]`、**rc 0**
（harness 把背景
指令任何非 0 結束顯示成「failed」，判決只看末行；非 0 只留給真錯誤＝例外）。所有外部效應（排程器、
`--pace`、讓路、行程身分、子行程、時鐘）都從 `Deps` 注入，單元測試走假縫、E2E 走預設真值。
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import unattended_authz  # 套件 __init__ 把 tools/lib 補進 sys.path

from . import drive, driver_ci, evidence, helm, requeue, schedcache, throttle
from . import fold as oi_fold
from . import ledger as oi_ledger
from . import params as oi_params
from .fold import fold

_TOOLS = Path(__file__).resolve().parents[2]
COVERAGE_TIMEOUT_SECONDS = 60


@dataclass
class Deps:
    backend: object | None = None
    now: Callable[[], datetime] = lambda: datetime.now().astimezone()  # noqa: E731
    pace: Callable[[datetime], throttle.Pace] = throttle.read_pace
    interactive: Callable[[Path, datetime], bool] = throttle.interactive_active
    identity: Callable = throttle.proc_identity
    run: Callable = drive.console_run
    case_info: Callable = drive.case_info
    ci_script: Path | None = None  # CI 項的 ci_wait 腳本；None＝tools/ci_wait.py（測試換假的）
    stale: Callable | None = None  # (root, params, now) -> list[id]；None＝不跑 stale-pass
    coverage: Callable[[Path], str] | None = None  # 預設：呼叫 `realverify coverage --write`
    helm_mode: Callable[[Path], str] = helm.mode  # `OPENITEMS_HELM`：off｜autoclaude（REQ-WP-64）
    helm_engine: Callable = helm.default_engine  # 舵手引擎縫；測試換假的
    pid: int = field(default_factory=os.getpid)


def log(item_id: str, message: str, now: datetime | None = None) -> None:
    path = throttle.oi_dir() / f"driver_{item_id}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{stamp} {message}\n")


def _coverage(root: Path, deps: Deps) -> str:
    argv = ["python", str(_TOOLS / "realverify.py"), "coverage", "--write"]
    rc, _out = deps.run(argv, COVERAGE_TIMEOUT_SECONDS, dict(os.environ), root)
    return "ok" if rc == 0 else "failed"


def _tail(text: str, limit: int = 200) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return (lines[-1] if lines else "")[:limit]


def _rule_ok(check: dict, rc: int, out: str) -> bool:
    rule = check["pass"]
    return rc == 0 if rule == "rc0" else bool(re.search(rule[6:], out))


def _judge(item: dict, root: Path, rc: int, out: str, now: datetime,
           attest: dict | None = None) -> tuple[bool, str]:
    """執行結果→`(通過, 證據或失敗理由)`。realverify 案例：子行程 rc 0 且帳本有晚於 open 的
    pass 列；
    帳本在別的根（沙盒）時退認 `REALVERIFY_VERDICT=pass` 末行（誠實標出證據不是帳列）。"""
    check = item["check"]
    if "realverify" not in check:
        return _rule_ok(check, rc, out), f"argv rc={rc} pass={check['pass']} {_tail(out)}".strip()
    ok_run = rc == 0 and "REALVERIFY_VERDICT=pass" in out
    ok_row, proof = evidence.run_check(item, root, now, attest)  # attest＝本次 start
    if ok_run and ok_row:
        return True, proof
    if ok_run and Path(root).resolve() != _TOOLS.parent.resolve():
        return True, f"{check['realverify']} stdout REALVERIFY_VERDICT=pass rc=0（本根帳本未更新）"
    return False, f"rc={rc} {_tail(out) or proof}"


def _redrive(root, params, item_id, deps, now, at) -> bool:
    try:
        drive.drive_item(root, params, item_id, backend=deps.backend, now=now,
                         by=f"driver:{item_id}", at=at)
        return True
    except (drive.DriveFailed, oi_ledger.Reject) as exc:
        log(item_id, f"redrive failed: {exc}", now)
        return False


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _delay(now: datetime, minutes: int) -> datetime:
    return now + timedelta(minutes=minutes)


def _after_reset(now: datetime, pace: throttle.Pace | None, fallback_minutes: int) -> datetime:
    """量到短窗 reset ⇒ reset＋1 分；量不到 ⇒ 退避分鐘（不假設 5 小時）。"""
    if pace is not None and pace.ok and pace.reserve_until is not None:
        return max(pace.reserve_until, now) + timedelta(minutes=1)  # 週保留段解除後
    if pace is not None and pace.ok and pace.short_reset_min is not None:
        return now + timedelta(minutes=pace.short_reset_min + 1)
    when = _delay(now, fallback_minutes)
    hint = pace.retry_at if pace is not None else None  # P4 r5.1：取 max(退避, 伺服器恢復時刻)
    return max(when, hint) if hint is not None else when


def run_driver(root: Path, params: dict, item_id: str, task: str | None, deps: Deps) -> str:
    """跑一次驅動器；回末行字串。例外代表真錯誤（呼叫端 rc 1），判決一律在末行。

    `start` 之後不論怎麼結束（任何例外、`KeyboardInterrupt`、`SystemExit`）帳本都補一筆 `attempt`
    再重拋——否則帳本停在「有 start 無 attempt」，要靠讀端對帳才發現（W5-FIX1）。被外力硬殺（關機、
    `taskkill /F`）行內補不到，那一面由 `fold.driven_verdict` 的 `run_died` 判準負責。"""
    guard: dict = {}
    try:
        return _run(root, params, item_id, task, deps, guard)
    except BaseException as exc:
        _seal_attempt(root, params, item_id, deps, guard, exc)
        raise


def requeue_exhausted(root: Path, params: dict, deps: Deps, now: datetime) -> list[str]:
    """安靜窗口（掌舵者不在打字）把「讓路用盡」的升級項重驅（REQ-QW-95）。週額度停工期沒有任何
    session 在跑 ⇒ 不會有 kick 事件，只能靠排程觸發本身順手做。上限 `max_requeues`；失敗只落
    log，不吃掉本次驅動。"""
    if deps.backend is None or deps.interactive(root, now):
        return []
    try:
        ids = requeue.requeue_all(root, params, now=now, by="driver:quiet-window")
        for other in ids:
            _redrive(root, params, other, deps, now, _delay(now, params["followup_grace_minutes"]))
        return ids
    except Exception as exc:  # noqa: BLE001 — 附帶重驅失敗不得吃掉本次驅動
        log("requeue", f"quiet-window requeue failed: {exc!r}", now)
        return []


def _seal_attempt(root: Path, params: dict, item_id: str, deps: Deps, guard: dict,
                  exc: BaseException) -> None:
    """例外離開時，若本次的 `start` 還沒有任何 `attempt` ⇒ 補寫（中斷＝deferred，不耗重試預算；
    其他例外＝fail，計入 attempts、達上限即升級）。補寫自己失敗只落 driver log，不遮蔽原例外。"""
    if not guard:
        return
    try:
        now = deps.now()
        item = fold(oi_ledger.read_events(oi_params.ledger_path(root))[0], params, now
                    ).items.get(item_id)
        start = item["start"] if item else None
        if (not item or item["state"] != "driven" or item["attempt"] is not None or not start
                or start.get("pid") != deps.pid or item["drive"]["seq"] != guard["seq"]):
            return
        interrupted = not isinstance(exc, Exception)
        base = {"ev": "attempt", "id": item_id, "by": guard["who"], "ts": _iso(now),
                "n": guard["n"], "drive_seq": guard["seq"]}
        if guard.get("ci"):  # CI 項：任何中斷／例外都只是「這跳沒量到」，不計次、不升級
            batch = [{**base, "result": "pending", "ci_state": "pending",
                      "reason": f"error:{type(exc).__name__}"}]
        elif interrupted:
            batch = [{**base, "result": "deferred", "reason": "interrupted"}]
        else:
            batch = [{**base, "result": "fail", "reason": f"error:{type(exc).__name__}",
                      "evidence": f"driver exception {type(exc).__name__}: {str(exc)[:160]}"}]
            if guard["n"] >= params["max_attempts"]:
                batch.append({"ev": "escalate", "id": item_id, "by": guard["who"],
                              "ts": _iso(now), "reason": "attempts_exhausted"})
        oi_ledger.append(root, lambda _e: batch)
        log(item_id, f"sealed attempt after {type(exc).__name__}", now)
        if guard.get("ci"):
            _redrive(root, params, item_id, deps, now, _delay(now, params["ci_poll_minutes"]))
        elif interrupted:
            _redrive(root, params, item_id, deps, now, _delay(now, params["retry_backoff_minutes"]))
    except Exception as inner:  # noqa: BLE001 — 補寫失敗不得遮蔽原例外
        log(item_id, f"seal attempt failed: {inner!r}", None)


def _run(root: Path, params: dict, item_id: str, task: str | None, deps: Deps,
         guard: dict) -> str:
    root = Path(root)
    now = deps.now()
    events, _bad = oi_ledger.read_events(oi_params.ledger_path(root))
    item = fold(events, params, now).items.get(item_id)
    extra_tags: list[str] = []

    def finish(result: str, n: int, *extra: str) -> str:
        end = deps.now()
        schedcache.refresh(params, deps.backend, end)
        if task and deps.backend is not None:
            deps.backend.unregister(task)  # 一次性排程：自己這一次的工作用完即刪
        line = f"OPENITEMS_DRIVER={result} id={item_id} n={n}" + "".join(
            f" {e}" for e in (*extra, *extra_tags))
        log(item_id, line, end)
        return line

    d = item["drive"] if item else None
    if item is None or item["state"] != "driven" or d is None or (task and d.get("task") != task):
        why = "missing" if item is None else f"state={item['state']}"
        log(item_id, f"noop: {why}", now)
        return finish("noop", item["attempts"] if item else 0)
    requeue_exhausted(root, params, deps, now)

    if oi_fold.is_ci(item):  # CI 項：零 token 的 gh 讀取，不受延後條件約束（REQ-AP-CI-07）
        return driver_ci.run_hop(root, params, item, task, deps, guard, finish, _redrive, log)
    n = item["attempts"] + 1
    info = deps.case_info(drive.case_of(item))
    helm_on = deps.helm_mode(root) == helm.AUTOCLAUDE  # 無人舵手＝AutoClaude 引擎（REQ-WP-64）
    if (why := unattended_authz.headless_autostart_refusal()) is not None and (
            helm_on or (drive.case_of(item) and info.spends_claude_tokens)):
        _hand_to_main(root, item_id, deps, why)  # 不起、不算失敗、不耗次數、不重排
        return finish("handed_to_main", item["attempts"])
    budget = drive.budget_minutes(item, info, params)
    who = f"driver:{task or 'manual'}"

    def event(name: str, **fields) -> dict:
        """帶注入時鐘時間戳的事件（測試撥得動時鐘；生產即真時鐘）。"""
        stamp = _iso(deps.now())
        return {"ev": name, "id": item_id, "by": who, "ts": stamp, **fields}

    guard.update(seq=d["seq"], n=n, who=who)  # 從這裡起，任何例外都由 run_driver 補 attempt
    start_ev = event("start", drive_seq=d["seq"], pid=deps.pid,
                     proc_start=deps.identity(deps.pid) or "", budget_minutes=budget)
    oi_ledger.append(root, lambda _e: [start_ev])
    schedcache.refresh(params, deps.backend, now)
    if deps.stale is not None:
        try:
            log(item_id, f"stale-pass opened {deps.stale(root, params, now)}", now)
        except Exception as exc:  # noqa: BLE001 — 附帶掃描失敗不得吃掉本次驅動
            log(item_id, f"stale-pass failed: {exc!r}", now)

    def attempt(result: str, evidence_text: str = "", reason: str = "", detail: str = "") -> dict:
        extra = {k: v for k, v in (("reason", reason), ("detail", detail),
                                   ("evidence", evidence_text)) if v}
        return event("attempt", n=n, result=result, drive_seq=d["seq"], **extra)

    def defer(reason: str, at: datetime, detail: str = "") -> str:
        spent = item["deferrals"] + 1 >= params["max_deferrals"] and reason == "interactive"
        batch = [attempt("deferred", reason=reason, detail=detail)]
        if spent:
            batch.append(event("escalate", reason="deferrals_exhausted"))
        oi_ledger.append(root, lambda _e: batch)
        if not spent:
            ok = _redrive(root, params, item_id, deps, deps.now(), at)
            extra_tags.extend([] if ok else ["redrive=failed"])
        return finish("escalated" if spent else "deferred", n, f"reason={reason}")

    # 延後性質由案例自己宣告（OI-20261209-011）：不需安靜窗者不讓路給互動，零 token 者不受額度延後。
    if (info.needs_quiet_window or helm_on) and deps.interactive(root, now):  # 引擎必讓路（REQ-65）
        return defer("interactive", _delay(now, params["retry_backoff_minutes"]))
    soak = info.kind == "soak"
    spends = info.spends_claude_tokens or helm_on  # 引擎的 claude 步驟一律花訂閱額度
    lane = "soak" if soak else "normal"
    if not throttle.acquire(lane, item_id, budget, now, identity=deps.identity, pid=deps.pid):
        return defer("busy", _delay(now, params["busy_backoff_minutes"]))
    held = True
    try:
        pace = deps.pace(now) if spends else None
        if spends and not soak:
            reset = (now + timedelta(minutes=pace.short_reset_min)
                     if pace.ok and pace.short_reset_min is not None else None)
            w_start, w_end = throttle.window(now, reset, params)
            fresh = fold(oi_ledger.read_events(oi_params.ledger_path(root))[0], params, now)
            if not throttle.window_slot(fresh.items[item_id], fresh.items,
                                        throttle.runs_in_window(w_start), w_end, now, params):
                throttle.release(lane, deps.pid)
                held = False
                nxt = (w_end + timedelta(minutes=1) if w_end is not None  # 下一窗起點（DES §5.4-2）
                       else _after_reset(now, pace, params["retry_backoff_minutes"]))
                return defer("window_cap", nxt)
        if pace is not None and (why := pace.deferral()):
            log(item_id, f"quota deferral: {why}", now)
            throttle.release(lane, deps.pid)
            held = False
            return defer("quota", _after_reset(now, pace, params["retry_backoff_minutes"]), why)
        if spends and not soak:
            throttle.record_run(now, item_id)
        check = item["check"]
        if "realverify" in check:
            argv = ["python", str(_TOOLS / "realverify.py"), "run", "--case", check["realverify"],
                    *(["--long"] if info.long else [])]
        else:
            argv = list(check["argv"])
        wall = params["observe_timeout_minutes"] if item["kind"] == "observe" else info.wall_minutes
        env = {**os.environ, **_spawn_env(), "AUTOSDD_UNATTENDED": "1", "PYTHONUTF8": "1"}
        verdict = None
        if helm_on:  # 判決只看 evaluator（evidence.run_check），引擎 rc 0 不算通過
            outcome = helm.delegate(
                root, item, argv, wall * 60, env, now,
                evaluate=lambda: evidence.run_check(item, root, deps.now(), start_ev),
                yield_now=lambda: deps.interactive(root, deps.now()), engine=deps.helm_engine)
            if outcome.yielded:  # 互動 session 出現 ⇒ 收尾、記 deferred
                throttle.release(lane, deps.pid)
                held = False
                return defer("interactive", _delay(deps.now(), params["retry_backoff_minutes"]),
                             outcome.proof)
            verdict = (outcome.ok, outcome.proof)
        else:
            rc, out = deps.run(argv, wall * 60, env, root)
    finally:
        if held:
            throttle.release(lane, deps.pid)
    end = deps.now()
    ok, proof = verdict if verdict is not None else _judge(item, root, rc, out, end, start_ev)
    exhausted = n >= params["max_attempts"]
    if ok:
        oi_ledger.append(root, lambda _e: [attempt("pass", proof), event("close", evidence=proof)])
    else:
        batch = [attempt("fail", proof), *([event("escalate", reason="attempts_exhausted")]
                                           if exhausted else [])]
        oi_ledger.append(root, lambda _e: batch)
        if not exhausted:
            again = _redrive(root, params, item_id, deps, end,
                                                _delay(end, params["retry_backoff_minutes"]))
            extra_tags.extend([] if again else ["redrive=failed"])
    cov = (deps.coverage or (lambda r: _coverage(r, deps)))(root)
    extra_tags.extend(["coverage=failed"] if cov != "ok" else [])
    return finish("pass" if ok else ("escalated" if exhausted else "fail"), n)


def _hand_to_main(root: Path, item_id: str, deps: Deps, why: str) -> None:
    """OI-20261229-003：要起 claude 的項目改成 `work`——進主控的可自主積壓（收工關會推回），帳上只有
    一筆、不再排程。主控做完以證據結案；原本的 check 留在項目上。"""
    batch = [{"ev": "convert", "id": item_id, "by": f"driver:{item_id}", "ts": _iso(deps.now()),
              "kind": "work", "why": f"交在線主控：{why}"}]
    oi_ledger.append(root, lambda _e: batch)


def _spawn_env() -> dict[str, str]:
    try:
        from lib import resume_route  # noqa: PLC0415 — 取不到只少一組 harness 上限，不擋驅動
        return resume_route.spawn_env()
    except Exception:  # noqa: BLE001
        return {}
