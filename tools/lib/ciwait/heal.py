"""紅轉綠（REQ-AP-CI-15～17；OI-20261217-016）：把 main 上「尚未轉綠」的紅 run 重新跑一次，
真的過了 GitHub 歷史就變綠，沒過才是真紅。

WHY：`ci_wait` 逾時離場後，OIR 的 CI 項由 ci-sweep 以「後代提交 CI 綠」結案，
**原本紅的 run 不重跑**，GitHub 歷史永遠留紅，人無法分辨哪些紅已修復。本模組對每個
尚未轉綠的紅 run 重跑失敗 job（不分成因類別，掌舵者 2026-12-17 裁示）：
- 雲端容量類（`capacity.judge_run` 判準，不另寫第二套）：沿用 `QUEUE_RERUN_MAX`（同 SHA、
  跨行程）與 `ci_rerun` 痕跡；上限到了**不放棄**，改走 `backoff`（15→30→60→120 分退避、
  24 小時後升級人工清單 `escalated`；OI-20261217-029）。
- 其餘（regression／ratchet／platform／unknown…）：每個 run 至多重跑 1 次（痕跡事件
  `ci_heal_rerun`，以 run id 跨行程計次；刻意不計入容量預算 `_EVENTS`）；重跑後仍紅 ⇒
  `still_red`，並註明
  修復提交（後代綠 SHA）或「尚未修復」。
`--dry-run` 只分類與列出，不發 rerun、不落痕跡。
"""

from __future__ import annotations

import os
import subprocess
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import backoff, capacity, classify, facts, failures, flaky, reroute
from .census import red_population, trusted
from .ghio import Runner, gh_json, parse_ts, run_key
from .greenproof import Prover, same_class
from .oirview import load_oir

LIST_FIELDS = ("databaseId,workflowName,conclusion,status,headSha,headBranch,createdAt,attempt,"
               "updatedAt,startedAt,event")
#: `gh run list --limit`（gh 自動分頁；GitHub 對帶篩選的查詢最多回 1000 筆）。
RUN_LIMIT = 1000
#: 撈滿時另依結論逐類補撈，保證窗內的紅不因總量截斷而漏審（OI-20261218-020③）。
RED_STATUSES = ("failure", "cancelled", "timed_out", "startup_failure", "action_required")
EVENT_HEAL = capacity.EVENT_HEAL
DEFECT_RERUN_MAX = 1
VERDICT_PREFIX = "CI_HEAL_VERDICT="
NOT_FIXED = "尚未修復"
_REPO = Path(__file__).resolve().parents[3]


@dataclass
class HealRow:
    run: int
    attempt: int
    workflow: str
    sha: str
    category: str  # cloud-capacity | defect
    # rerun | would-rerun | backoff-rerun | backoff-wait | escalated | awaiting | still_red
    # | rerun-failed
    action: str
    fixed_by: str = ""  # 後代綠提交（12 碼）；空＝尚未修復
    due: str = ""  # backoff-wait 的下一次到點（ISO）

    def line(self) -> str:
        fixed = f"修復提交＝{self.fixed_by}" if self.fixed_by else NOT_FIXED
        note = {
            "rerun": "已發 gh run rerun --failed",
            "would-rerun": "dry-run：會發 gh run rerun --failed",
            "backoff-rerun": "即時重跑額度已用完，依退避表到點再發 gh run rerun --failed",
            "backoff-wait": f"退避中，下一次重跑不早於 {self.due}",
            "escalated": (f"退避重跑逾 {backoff.HORIZON_HOURS} 小時仍紅 ⇒ 人工清單"
                          f"（不再自動重跑；{fixed}）"),
            "awaiting": "已重跑，等 GitHub 更新 run 狀態",
            "still_red": f"重跑後仍紅；{fixed}",
            "rerun-failed": "gh run rerun 失敗",
            "reroute-dispatch": "連續容量取消 ⇒ 已 workflow_dispatch 改道 Intel 標籤（§21.14 ⑫）",
            "would-reroute": "dry-run：會 workflow_dispatch 改道 Intel 標籤",
        }[self.action]
        tail = f"（已被後代綠 {self.fixed_by} 修復）" if (
            self.fixed_by and self.action in ("rerun", "would-rerun", "backoff-rerun")) else ""
        return (f"{self.workflow} run={self.run} sha={self.sha[:12]} [{self.category}] "
                f"{self.action}：{note}{tail}")


def unhealed_reds(runs: Iterable[dict], branch: str = "main",
                  prover: Prover | None = None) -> list[dict]:
    """母體：completed 且紅、同 (workflow, SHA) 沒有較晚且夠格的 success run
    （判準＝`greenproof`；不給 `prover` 時保守只認同事件類別）。"""
    pool = [r for r in runs if isinstance(r, dict)]
    out = []
    for r in red_population(pool, branch=branch):
        t0 = parse_ts(r.get("createdAt"))
        same = (r.get("headSha"), r.get("workflowName"))
        if any((o.get("headSha"), o.get("workflowName")) == same
               and o.get("conclusion") == "success" and (parse_ts(o.get("createdAt")) or t0) > t0
               and (prover.proves(r, o) if prover else same_class(r, o))
               for o in pool if o is not r):
            continue
        out.append(r)
    return out


def fixed_by_map(reds: list[dict], runs: list[dict], run: Runner,
                 prover: Prover | None = None) -> dict[int, str]:
    """{紅 run id: 同 workflow 最早的、通過 `greenproof` 的後代綠提交 12 碼}。"""
    prover = prover or Prover(run)
    out: dict[int, str] = {}
    memo: dict[tuple[str, str], bool] = {}
    for r in reds:
        t0 = parse_ts(r.get("createdAt"))
        later = sorted(
            ((parse_ts(g.get("createdAt")), g) for g in runs if isinstance(g, dict)
             and g.get("workflowName") == r.get("workflowName") and g.get("conclusion") == "success"
             and g.get("headSha") != r.get("headSha")),
            key=lambda x: x[0] or datetime.max.replace(tzinfo=UTC))
        for made, g in later:
            if t0 is None or made is None or made <= t0:
                continue
            key = (str(r.get("headSha")), str(g.get("headSha")))
            if key not in memo:
                try:
                    memo[key] = run(["git", "merge-base", "--is-ancestor", *key])[0] == 0
                except (OSError, subprocess.SubprocessError):
                    memo[key] = False
            if memo[key] and prover.proves(r, g):
                out[int(r.get("databaseId") or 0)] = str(g["headSha"])[:12]
                break
    return out


def _rerun(rid: int, run: Runner) -> bool:
    return capacity.rerun_failed(rid, run)[0]


def apply(reds: list[dict], fixed: dict[int, str], *, run: Runner, ledger: capacity.RerunLedger,
          now: Callable[[], datetime], say: Callable[[str], None],
          dry_run: bool = False) -> list[HealRow]:
    """對紅 run 清單分類並（非 dry-run）發重跑；回逐 run 的結果列。"""
    stamp = now().astimezone(UTC).isoformat(timespec="seconds")
    healed_ids = ledger.heal_run_ids()
    rows: list[HealRow] = []
    cap_by_sha: dict[str, list[tuple[dict, list[capacity.Evidence]]]] = {}
    for r in reds:
        rid, att = run_key(r)
        sha, wf = str(r.get("headSha")), str(r.get("workflowName") or "?")
        base = (rid, att, wf, sha)
        found = capacity.judge_run(r, run)
        if found is not None:
            if (rid, att) in ledger.done_keys(sha):
                rows.append(HealRow(*base, "cloud-capacity", "awaiting", fixed.get(rid, "")))
            else:
                cap_by_sha.setdefault(sha, []).append((r, found))
            continue
        fx = fixed.get(rid, "")
        flow = failures.classify_reds({wf: r}, run)[0]
        if classify.is_external(flow.jobs):  # 外部服務紅：走退避表，不占一次性重跑額度
            action, p = backoff.act(r, wf, sha, run=run, ledger=ledger, now=now, dry_run=dry_run)
            due = p.due_at.isoformat(timespec="minutes") if p.due_at else ""
            rows.append(HealRow(*base, "external-service", action, fx, due))
        elif rid in healed_ids:
            rows.append(HealRow(*base, "defect", "still_red", fx))
        elif dry_run:
            rows.append(HealRow(*base, "defect", "would-rerun", fx))
        elif _rerun(rid, run):
            ledger.record({"event": EVENT_HEAL, "run": rid, "attempt": att, "workflow": wf,
                           "sha": sha, "at": stamp})
            rows.append(HealRow(*base, "defect", "rerun", fx))
        else:
            rows.append(HealRow(*base, "defect", "rerun-failed", fx))
    for sha, group in sorted(cap_by_sha.items()):
        batch = f"{stamp}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        spent = ledger.used(sha) >= capacity.QUEUE_RERUN_MAX
        for r, evs in group:
            rid, att = run_key(r)
            wf = str(r.get("workflowName") or "?")
            base = (rid, att, wf, sha)
            fx = fixed.get(rid, "")
            if spent:  # 即時預算用完 ⇒ 退避（OI-20261217-029：不再永久放棄；到點先問改道）
                action, p = backoff.act(r, wf, sha, run=run, ledger=ledger, now=now,
                                        dry_run=dry_run)
                due = p.due_at.isoformat(timespec="minutes") if p.due_at else ""
                rows.append(HealRow(*base, "cloud-capacity", action, fx, due))
            elif (moved := reroute.consider(r, wf, sha, run=run, ledger=ledger, now=now,
                                            dry_run=dry_run)) in ("reroute-dispatch",
                                                                  "would-reroute"):
                rows.append(HealRow(*base, "cloud-capacity", moved, fx))  # 人手重跑也算連續
            elif dry_run:
                rows.append(HealRow(*base, "cloud-capacity", "would-rerun", fx))
            elif _rerun(rid, run):
                first = evs[0]
                ledger.record({
                    "event": (capacity.EVENT_ANNOTATION if first.rule == "annotation"
                              else capacity.EVENT_WINDOW),
                    "run": rid, "attempt": att, "job": first.job, "rule": first.rule,
                    "minutes": round(first.minutes, 2), "workflow": wf, "sha": sha,
                    "batch": batch, "at": stamp})
                rows.append(HealRow(*base, "cloud-capacity", "rerun", fx))
            else:
                rows.append(HealRow(*base, "cloud-capacity", "rerun-failed", fx))
    for row in rows:
        say(row.line())
    return rows


def verdict_line(rows: list[HealRow], *, dry_run: bool, flaky_n: int = 0) -> str:
    def n(*actions: str) -> int:
        return sum(1 for x in rows if x.action in actions)
    return (f"{VERDICT_PREFIX}{'dry-run' if dry_run else 'done'} red={len(rows)} "
            f"rerun={n('rerun')} would_rerun={n('would-rerun')} "
            f"backoff_rerun={n('backoff-rerun')} backoff_wait={n('backoff-wait')} "
            f"escalated={n('escalated')} "
            f"still_red={n('still_red')} awaiting={n('awaiting')} failed={n('rerun-failed')} "
            f"unfixed={sum(1 for x in rows if not x.fixed_by)} "
            f"reroute={n('reroute-dispatch', 'would-reroute')} flaky={flaky_n}")


def fetch_window_runs(run: Runner, branch: str, since: str,
                      fields: str = LIST_FIELDS) -> tuple[list[dict] | None, bool]:
    """窗內 run 清單；回 (清單, 紅仍可能被截斷)。任何一次查詢讀不到 ⇒ (None, False)。"""
    def query(*extra: str) -> list | None:
        data = gh_json(["gh", "run", "list", "--branch", branch, "--limit", str(RUN_LIMIT),
                        "--created", f">={since}", *extra, "--json", fields], run)
        return data if isinstance(data, list) else None

    runs = query()
    if runs is None:
        return None, False
    if len(runs) < RUN_LIMIT:
        return [r for r in runs if trusted(r)], False
    seen = {r.get("databaseId") for r in runs}
    full = False
    for status in RED_STATUSES:
        more = query("--status", status)
        if more is None:
            return None, False
        full = full or len(more) >= RUN_LIMIT
        runs += [r for r in more if r.get("databaseId") not in seen]
        seen |= {r.get("databaseId") for r in more}
    return [r for r in runs if trusted(r)], full


def heal_main_reds(*, since_days: int, branch: str, dry_run: bool, run: Runner,
                   emit: Callable[[str], None], ledger: capacity.RerunLedger | None = None,
                   now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                   oi_root: Path = _REPO, opener: flaky.Opener | None = None) -> int:
    """`ci_wait --heal-red`：rc 0＝完成；1＝有 rerun 指令失敗；3＝讀不到 run 清單。
    另判「重跑轉綠」的偶發並立追因項（`flaky.register`；`oi_root`＝OIR 根，E2E 指沙盒）。"""
    since = (datetime.now(UTC) - timedelta(days=since_days)).strftime("%Y-%m-%d")
    runs, _full = fetch_window_runs(run, branch, since)
    if runs is None:
        emit("讀不到 gh run list（gh 缺席、未登入或網路問題）")
        emit(f"{VERDICT_PREFIX}no-runs reason=query_failed")
        return 3
    prover = Prover(run)
    reds = unhealed_reds(runs, branch, prover)
    if ledger is None:  # 併 GitHub 事實：雲端守護（或另一台機器）重跑過的不再重發
        ledger = capacity.RerunLedger()
        ledger.seed(facts.unrecorded(facts.facts_rows(reds, runs, run, now()), ledger.all_rows()))
    fixed = fixed_by_map(reds, runs, run, prover)
    rows = apply(reds, fixed, run=run, ledger=ledger, now=now, say=emit,
                 dry_run=dry_run)
    oir = load_oir(oi_root, now())
    flakes = flaky.register(
        runs, run=run, ledger=ledger, now=now, say=emit, dry_run=dry_run,
        opener=None if oir is None else (opener or flaky.open_work_item(oi_root)),
        open_titles=oir.titles() if oir else [], branch=branch)
    emit(verdict_line(rows, dry_run=dry_run, flaky_n=len(flakes)))
    return 1 if any(x.action == "rerun-failed" for x in rows) else 0


def heal_rows(origin_rows: dict[str, list[dict]], fixed_sha: dict[str, str], *, branch: str,
              run: Runner, ledger: capacity.RerunLedger, now: Callable[[], datetime],
              say: Callable[[str], None]) -> list[HealRow]:
    """ci-sweep 結案前：對原 SHA 在各 workflow 上尚未轉綠的紅 run（`origin_rows`＝{workflow: 該 SHA
    的 run 列}，由 `once` 已讀的清單帶入）先走同一套；修復提交已知＝`fixed_sha[workflow]`。"""
    reds: list[dict] = []
    fixed: dict[int, str] = {}
    for w, rows in origin_rows.items():
        for r in unhealed_reds(rows, branch, Prover(run)):
            reds.append(r)
            if fixed_sha.get(w):
                fixed[int(r.get("databaseId") or 0)] = fixed_sha[w][:12]
    return apply(reds, fixed, run=run, ledger=ledger, now=now, say=say)
