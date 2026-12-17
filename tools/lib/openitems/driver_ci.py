"""驅動器的 CI 項一跳（TCS-Autopilot §9.0(c)；REQ-AP-CI-05／07）。

與一般 auto 項的差別（都由 `run_driver._run` 在 `start` 之前分流進來）：
  · 不受 `interactive／quota／window_cap／busy` 延後、不取節流通道、不記 run：只是零 token 的
    gh 讀取，且**不起 `claude`**（子行程鏈只有 `python tools/ci_wait.py`，其下 `git`／`gh`）；
  · 結果寫 `attempt result=pending`（紅／容量／還沒完成），**不計** `max_attempts`、
    `max_deferrals`；唯一上限＝`ci_max_open_hours`，逾時一次性 `escalate reason=ci_stale`
    （孤兒 SHA＝`ci_orphan`）；
  · 綠＝`attempt pass` 先於 `close`（by `driver:openitems`），證據含綠 SHA 與 run id。
下一跳＝`ci_poll_minutes` 後（重掛排程）。外部效應（時鐘、runner、排程）全由 `Deps` 注入。
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from . import ci_check, schedcache
from . import ledger as oi_ledger
from .ledger import parse_ts

#: 一跳的預算（分鐘，不含 params 的 margin）：略大於 `CHECK_TIMEOUT_SECONDS`。
BUDGET_MINUTES = 6
CLOSE_BY = "driver:openitems"
ORPHAN_REASON = "orphan_sha"


def _stale(item: dict, params: dict, now: datetime) -> bool:
    opened = parse_ts(item["opened"])
    return opened is not None and now - opened > timedelta(hours=params["ci_max_open_hours"])


def run_hop(root: Path, params: dict, item: dict, task: str | None, deps, guard: dict,
            finish: Callable[..., str], redrive: Callable[..., bool],
            log: Callable[..., None]) -> str:
    """一個 CI 項一跳；回 `finish` 的末行。例外照樣由 `run_driver` 補 attempt（guard 帶 `ci`）。"""
    d, item_id = item["drive"], item["id"]
    n = item["ci_polls"] + 1
    who = f"driver:{task or 'manual'}"
    guard.update(seq=d["seq"], n=n, who=who, ci=True)

    def event(name: str, **fields) -> dict:
        stamp = deps.now().astimezone().isoformat(timespec="seconds")  # 帶 offset：跨 DST 可比
        return {"ev": name, "id": item_id, "by": who, "ts": stamp, **fields}

    start = event("start", drive_seq=d["seq"], pid=deps.pid,
                  proc_start=deps.identity(deps.pid) or "",
                  budget_minutes=BUDGET_MINUTES + params["run_budget_margin_minutes"])
    oi_ledger.append(root, lambda _e: [start])
    schedcache.refresh(params, deps.backend, deps.now())
    res = ci_check.evaluate(item["check"], root, run=deps.run, script=deps.ci_script)
    end = deps.now()
    proof = ci_check.evidence_of(item["check"], res)
    if proof is not None:
        oi_ledger.append(root, lambda _e: [
            event("attempt", n=n, result="pass", drive_seq=d["seq"], evidence=proof),
            {**event("close", evidence=proof), "by": CLOSE_BY}])
        return finish("pass", n, "ci=green")
    orphan = res.rc == 3 and res.reason == ORPHAN_REASON
    batch = [event("attempt", n=n, result="pending", drive_seq=d["seq"], ci_state=res.ci_state,
                   **_detail(res))]
    stale = _stale(item, params, end)
    if orphan or stale:
        batch.append(event("escalate", reason="ci_orphan" if orphan else "ci_stale"))
    oi_ledger.append(root, lambda _e: batch)
    tags: list[str] = []
    if not (orphan or stale):
        again = redrive(root, params, item_id, deps, end,
                        end + timedelta(minutes=params["ci_poll_minutes"]))
        tags = [] if again else ["redrive=failed"]
    log(item_id, f"ci hop rc={res.rc} state={res.ci_state} reason={res.reason or '-'}", end)
    # 無人窗口自癒（APD §21.14 ⑭）：測試注入假 ci_script 時不掃（假腳本不認 --sweep）
    if deps.ci_script is None:
        log(item_id, f"ci sweep {ci_check.sweep(root, run=deps.run) or '-'}", end)
    return finish("escalated" if orphan or stale else "pending", n, f"ci_state={res.ci_state}",
                  *tags)


def _detail(res: ci_check.CiResult) -> dict:
    """attempt 上的選填明細；rc 0 卻沒有 green（契約破壞）另記 `malformed_verdict`。"""
    out: dict = {}
    reason = res.reason or ("malformed_verdict" if res.rc == 0 else "")
    for key, val in (("reason", reason), ("category", res.category),
                     ("failed_tests", res.failed_tests), ("red", res.tokens.get("red"))):
        if val:
            out[key] = val
    return out
