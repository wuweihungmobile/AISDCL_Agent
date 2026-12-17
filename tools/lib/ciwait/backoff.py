"""容量紅的退避重跑（REQ-AP-CI-19／20；OI-20261217-029；APD §21.13 斷點①②）。

WHY：`capacity.QUEUE_RERUN_MAX`（同 SHA 2 輪）用完後，舊行為是 `exhausted`＝永久放棄——
2026-12-17 run 50012001015（macOS 分片 2 拿不到 runner、彙總 job 紅）在即時兩輪後被判
`exhausted`，之後約 3 小時沒有任何機制再碰它，掌舵者先於主控發現 main 紅。GitHub macOS 容量
缺口常持續數十分鐘到數小時，「立刻再試」與「永不再試」都錯；正解是拉長間隔持續重試。

規則（數字只住本檔）：
- 即時預算用完後，同一 run 依 `SCHEDULE_MINUTES` 退避：距**該 run 最後一次重跑**（即時或退避，
  取痕跡 `at`）滿 15、30、60、120 分各重跑一次，其後每 120 分一次。
- 自該 run 最早的痕跡（或 run 建立時刻）起滿 `HORIZON_HOURS`（24）仍紅 ⇒ `escalated`：不再
  重跑、落一次 `ci_backoff_escalated` 痕跡、列入 `--heal-red` 的人工清單（`escalated=`）；
  `sessionctl watch` 的 `ci_red` 事件照樣會為它叫醒主控（main 仍紅）。
- 同一 (run, attempt) 已退避重跑過 ⇒ `awaiting`（等 GitHub 翻 attempt），不得重複發。
只有容量類（`capacity.judge_run` 成立）走本模組；真缺陷不退避（重跑舊碼多半仍紅，只燒機器）。
`gh run rerun` 指令仍只住 `capacity.rerun_failed`。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import capacity, reroute
from .ghio import Runner, parse_ts, run_key

#: 退避間隔（分鐘）：第 n 次退避重跑距上一次重跑的等待；超出表長沿用最後一格。
SCHEDULE_MINUTES = (15, 30, 60, 120)
#: 自第一次痕跡（或 run 建立）起的總時限；逾時升級人工清單、不再重跑。
HORIZON_HOURS = 24
EVENT_BACKOFF, EVENT_ESCALATED = capacity.EVENT_BACKOFF, capacity.EVENT_ESCALATED


@dataclass(frozen=True)
class Plan:
    """`plan` 的結果。action：`due`（到點、該重跑）｜`wait`｜`awaiting`｜`escalated`。"""
    action: str
    step: int  # 已做過的退避重跑次數
    due_at: datetime | None = None


def _ts(value: object) -> datetime | None:
    got = parse_ts(value) if value else None
    if got is not None and got.tzinfo is None:
        got = got.replace(tzinfo=UTC)
    return got


def plan(r: dict, rows: list[dict], now: datetime) -> Plan:
    """純函式：`r`＝gh run 列；`rows`＝該 run id 的全部痕跡（任何事件）。"""
    _rid, att = run_key(r)
    backoffs = [x for x in rows if x.get("event") == EVENT_BACKOFF]
    step = len(backoffs)
    if any(int(x.get("attempt") or 1) == att for x in backoffs):
        return Plan("awaiting", step)
    stamps = [t for t in (_ts(x.get("at")) for x in rows) if t is not None]
    created = _ts(r.get("createdAt"))
    origin = min([*stamps, *([created] if created else [])], default=None)
    if origin is not None and now - origin >= timedelta(hours=HORIZON_HOURS):
        return Plan("escalated", step)
    last = max(stamps, default=None) or _ts(r.get("updatedAt")) or created
    wait = SCHEDULE_MINUTES[min(step, len(SCHEDULE_MINUTES) - 1)]
    due = (last + timedelta(minutes=wait)) if last is not None else now
    return Plan("due" if now >= due else "wait", step, due)


def act(r: dict, workflow: str, sha: str, *, run: Runner, ledger: capacity.RerunLedger,
        now: Callable[[], datetime], dry_run: bool = False) -> tuple[str, Plan]:
    """依 `plan` 行動；回 (動作, plan)。動作：`backoff-rerun`｜`would-rerun`｜`backoff-wait`｜
    `awaiting`｜`escalated`｜`rerun-failed`｜`reroute-dispatch`｜`would-reroute`。
    非 dry-run 的重跑、改道與升級各落一列痕跡。"""
    rid, att = run_key(r)
    rows = ledger.run_rows(rid)
    stamp_dt = now().astimezone(UTC)
    p = plan(r, rows, stamp_dt)
    stamp = stamp_dt.isoformat(timespec="seconds")
    base = {"run": rid, "attempt": att, "workflow": workflow, "sha": sha, "at": stamp}
    if p.action == "escalated":
        if not dry_run and not any(x.get("event") == EVENT_ESCALATED for x in rows):
            ledger.record({"event": EVENT_ESCALATED, **base, "step": p.step})
        return "escalated", p
    if p.action in ("awaiting", "wait"):
        return ("awaiting" if p.action == "awaiting" else "backoff-wait"), p
    # 到點時先問改道（連續容量取消的 macOS 頂端 SHA ⇒ 換 Intel 標籤；§21.14 ⑫）；不改道才原標籤重跑
    moved = reroute.consider(r, workflow, sha, run=run, ledger=ledger, now=now, dry_run=dry_run)
    if moved in ("reroute-dispatch", "would-reroute"):
        return moved, p
    if dry_run:
        return "would-rerun", p
    if not capacity.rerun_failed(rid, run)[0]:
        return "rerun-failed", p
    ledger.record({"event": EVENT_BACKOFF, **base, "step": p.step + 1})
    return "backoff-rerun", p
