"""把 GitHub 事實翻成 `capacity.RerunLedger` 痕跡列（REQ-AP-CI-29；APD §21.15）。

WHY：重跑計次、退避與改道原本只記在本機痕跡檔。GitHub runner 上沒有那個檔，換一台機器也沒有，
於是「這支紅重跑過幾次」只能問 GitHub 本身：`attempt`、各 attempt 的 job、`startedAt`、同 SHA 的
`workflow_dispatch` run。本模組只做翻譯，**不另寫判準**：容量與否仍問 `capacity.judge_run`，
退避表仍在 `backoff`，改道仍在 `reroute`。

翻譯規則（`att`＝run 目前的 attempt；`att > 1` 表示已重跑 `att - 1` 次，人手重跑也算）：
- 往回 `HISTORY_MAX` 個 attempt 內有非容量的紅（或讀不到）⇒ `ci_heal_rerun`：真缺陷的一次性
  重跑額度已用掉（讀不到往保守側＝不重跑）。
- 目前是容量紅 ⇒ 前 `QUEUE_RERUN_MAX` 次重跑算即時重跑，其後算退避重跑；`at`＝本次 attempt 的
  `startedAt`。自 run 建立逾 `HORIZON_HOURS` ⇒ 另補升級列。
- 可改道 workflow 的 `workflow_dispatch` run 且 job 的 `labels` 含改道標籤 ⇒ 該 SHA 已改道過
  （`run=0`，不冒充任何紅的退避痕跡）。以預設標籤手動派發的 run 不算（REQ-AP-CI-39）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from . import backoff, capacity, reroute
from .ghio import Runner, fetch_jobs, parse_ts, run_key

#: 往回查幾個 attempt 找「真缺陷重跑過」的證據（每個 attempt 一到數次 gh 讀取，不全查）。
HISTORY_MAX = 3
_JOB_OK = frozenset({"success", "skipped", "neutral"})


def _defect_before(r: dict, run: Runner) -> bool:
    _rid, att = run_key(r)
    for a in range(att - 1, max(0, att - 1 - HISTORY_MAX), -1):
        prev = {**r, "attempt": a, "conclusion": None}
        jobs = fetch_jobs(prev, run)
        if jobs is None:
            return True
        if all(j.get("conclusion") in _JOB_OK for j in jobs):
            continue
        if capacity.judge_run(prev, run, jobs=jobs) is None:
            return True
    return False


def _rerouted(d: dict, run: Runner) -> bool:
    """讀不到、還沒有 job、或 job 沒帶 `labels` ⇒ 保守視為改道（寧可不再派）。"""
    jobs = fetch_jobs(d, run)
    if not jobs or not any("labels" in j for j in jobs):
        return True
    label = reroute.ROUTES[d["workflowName"]].label
    return any(label in (j.get("labels") or []) for j in jobs)


def facts_rows(reds: list[dict], runs: list[dict], run: Runner, now: datetime) -> list[dict]:
    """由 GitHub 事實合成的痕跡列（`reds`＝未轉綠紅 run；`runs`＝同一份清單，取改道 dispatch）。"""
    rows: list[dict] = []
    for d in runs:
        if (d.get("event") == "workflow_dispatch" and d.get("workflowName") in reroute.ROUTES
                and _rerouted(d, run)):
            rows.append({"event": capacity.EVENT_REROUTE, "run": 0, "attempt": 0,
                         "workflow": d.get("workflowName"), "sha": d.get("headSha"),
                         "at": d.get("createdAt")})
    for r in reds:
        rid, att = run_key(r)
        if not rid or att <= 1:
            continue
        base = {"run": rid, "workflow": r.get("workflowName"), "sha": r.get("headSha")}
        at = r.get("startedAt") or r.get("updatedAt") or r.get("createdAt")
        if _defect_before(r, run):
            rows.append({**base, "event": capacity.EVENT_HEAL, "attempt": att - 1, "at": at})
        if capacity.judge_run(r, run) is None:
            continue
        for a in range(1, att):
            immediate = a <= capacity.QUEUE_RERUN_MAX
            rows.append({**base, "attempt": a, "at": at, "batch": f"gh-attempt-{a}",
                         "event": capacity.EVENT_ANNOTATION if immediate else
                         capacity.EVENT_BACKOFF})
        made = parse_ts(r.get("createdAt"))
        if made and now.astimezone(UTC) - made >= timedelta(hours=backoff.HORIZON_HOURS):
            rows.append({**base, "event": capacity.EVENT_ESCALATED, "attempt": att, "at": at})
    return rows


def unrecorded(rows: list[dict], local: list[dict]) -> list[dict]:
    """本機痕跡已記過的 (run, attempt) 不重複計（否則同一次重跑吃兩次預算）。"""
    seen = {(int(x.get("run") or 0), int(x.get("attempt") or 1)) for x in local}
    return [x for x in rows if not x["run"] or (x["run"], x["attempt"]) not in seen]
