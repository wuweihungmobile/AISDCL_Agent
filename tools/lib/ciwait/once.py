"""`ci_wait --once`：單次查詢、不輪詢、不睡眠（REQ-AP-CI-02／05；OIR 驅動器每一跳呼叫的就是它）。

兩種形態：
- `--once --commit <rev>`：只看該提交的各 workflow 最新 run（等同 `wait` 的單次快照）。
  沒指定 `--workflow`／`--expect` 時沒有前一次清單可比：最新一筆 run 建立未滿寬限（或沒有
  `createdAt`）⇒ 全綠也只回 pending（剛推送的清單可能只有一部分）。
- `--once --since-commit <rev> --branch <b> --workflow <w>…`（CI-05 的結案判準）：
  對每條 workflow w，取 `origin/<b>` 上「S 本身或其後代」且有 w 的 run 的**最新提交 X**，
  看 X 上 w 最新 attempt。WHY 不是「S 本身綠」：S 紅之後修復的提交 X 才是綠的證據，
  後代綠＝該紅已被修掉；**也不是**「最新提交每條 workflow 都綠」：`paths` 過濾會讓某些
  workflow 在最新提交根本沒跑，那不是紅。沒有後代 run ⇒ pending（不是紅）；X 綠但更新的
  Y 紅 ⇒ 紅（Y 才是最新）。多 workflow 逐條判、紅優先於 pending 優先於綠。

結束碼同 `core`（0 綠｜1 紅｜2 未完成〔verdict 名 `pending`〕｜3 查不到），
查不到的細項見 `reason=`。容量取消會走 `capacity.handle`（同一份判準、同一份跨行程重跑
配額）：重跑後回 pending。即時配額用完後走 `backoff`（OI-20261217-029）：到點重跑或等 attempt
翻狀態 ⇒ pending；仍在退避 ⇒ fail `reason=cloud_capacity_backoff`；逾 24 小時 ⇒
`reason=cloud_capacity_exhausted`（人工清單）。真缺陷紅不在此重跑（證據由 failures.json 帶）。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import backoff, capacity, heal
from .core import (
    EXIT_FAIL,
    EXIT_NO_RUNS,
    EXIT_PASS,
    EXIT_TIMEOUT,
    PASS_CONCLUSIONS,
    Options,
    format_verdict,
    latest_per_workflow,
    query_runs,
    run_tokens,
    write_failures,
)
from .ghio import Runner, default_runner, gh_json, parse_ts

_LIST_FIELDS = ("databaseId,workflowName,status,conclusion,headSha,headBranch,attempt,"
                "createdAt,event")


@dataclass
class OnceOptions(Options):
    since: bool = False  # True＝`--since-commit` 結案判準；False＝`--commit` 單次快照


def _state(row: dict) -> str:
    if row.get("status") != "completed":
        return "pending"
    return "green" if row.get("conclusion") in PASS_CONCLUSIONS else "red"


def _git_rc(run: Runner, argv: list[str]) -> int | None:
    try:
        return run(["git", *argv])[0]
    except (OSError, subprocess.SubprocessError):
        return None


def _since_entries(opts: OnceOptions, run: Runner,
                   origin_rows: dict[str, list[dict]] | None = None
                   ) -> tuple[dict[str, tuple[dict, str]], str, str]:
    """回 (entries, reason, 說明)；reason 非空＝整個查詢不可用（rc 3）。
    entries 缺的 workflow＝尚無後代 run。`origin_rows` 若給，收集原 SHA 自己的 run 列
    （{workflow: rows}；紅轉綠用，不另外多打一次 `gh run list`）。"""
    branch = opts.branch
    if _git_rc(run, ["fetch", "--quiet", "origin", branch]) != 0:
        return {}, "fetch_failed", f"git fetch origin {branch} 失敗"
    anc = _git_rc(run, ["merge-base", "--is-ancestor", opts.sha, f"origin/{branch}"])
    if anc == 1:
        return {}, "orphan_sha", f"{opts.sha[:12]} 不在 origin/{branch} 的祖先鏈上（歷史被改寫？）"
    if anc != 0:
        return {}, "fetch_failed", "git merge-base 失敗（無法判斷祖先關係）"
    descendant: dict[str, bool] = {opts.sha: True}  # 同一 SHA 跨 workflow 只問 git 一次
    entries: dict[str, tuple[dict, str]] = {}
    for w in opts.workflows:
        data = gh_json(["gh", "run", "list", "--branch", branch, "--workflow", w, "--json",
                        _LIST_FIELDS, "--limit", "50"], run)
        if not isinstance(data, list):
            return {}, "query_failed", f"gh run list --workflow {w} 讀不到"
        rows = [d for d in data if isinstance(d, dict) and d.get("headSha")]
        if origin_rows is not None:
            origin_rows[w] = [{**d, "workflowName": w} for d in rows if d["headSha"] == opts.sha]
        for sha in {d["headSha"] for d in rows} - descendant.keys():
            descendant[sha] = _git_rc(run, ["merge-base", "--is-ancestor", opts.sha, sha]) == 0
        mine = [d for d in rows if descendant[d["headSha"]]]
        if not mine:
            continue
        # 最新提交 X＝這些 run 中建立時間最新者（同刻取 run id 大者）；再取 X 上 w 的最新 run
        newest = max(mine, key=lambda d: (parse_ts(d.get("createdAt")) or datetime.min.replace(
            tzinfo=UTC), int(d.get("databaseId") or 0)))
        at_x = [d for d in mine if d["headSha"] == newest["headSha"]]
        row = latest_per_workflow([{**d, "workflowName": w} for d in at_x])[w]
        entries[w] = (row, _state(row))
    return entries, "", ""


def _commit_entries(opts: OnceOptions, run: Runner) -> tuple[dict[str, tuple[dict, str]], str, str]:
    runs, err, _fatal = query_runs(opts.sha, run)
    if runs is None:
        return {}, "query_failed", err
    cur = latest_per_workflow(runs)
    if opts.workflows:
        cur = {n: r for n, r in cur.items() if n in opts.workflows}
    if not cur:
        return {}, "no_runs", "查不到任何 run（這個提交沒有觸發 workflow、SHA 不對、或 gh 未登入）"
    return {n: (r, _state(r)) for n, r in cur.items()}, "", ""


def _unsettled(opts: OnceOptions, entries: dict, now: datetime) -> str:
    """單次清單還不能判綠的原因；空字串＝可以。"""
    if len(entries) < opts.expect:
        return f"只有 {len(entries)} 支，少於 --expect {opts.expect}"
    if opts.workflows or opts.expect:
        return ""
    made = [parse_ts(r.get("createdAt")) for r, _s in entries.values()]
    if None in made or now - max(made) < timedelta(minutes=Options.grace_min):
        return f"最新的 run 建立未滿 {Options.grace_min:g} 分鐘，清單可能尚未列齊"
    return ""


def _heal_origin(opts: OnceOptions, entries: dict, origin_rows: dict[str, list[dict]],
                 run: Runner, ledger: capacity.RerunLedger, now: Callable[[], datetime],
                 say: Callable[[str], None]) -> str:
    """ci-sweep 以後代綠結案前，先對原 SHA 上尚未轉綠的紅 run 走紅轉綠（`heal.heal_sha`）。
    回結案證據 token：`rerun:<run id,…>` 與 `fixed_by:<後代綠 sha12>` 以 `+` 相連；沒有則空。"""
    fixed = {w: str(r.get("headSha") or "") for w, (r, _s) in entries.items()}
    rows = heal.heal_rows(origin_rows, fixed, branch=opts.branch, run=run, ledger=ledger,
                          now=now, say=say)
    reruns = [str(x.run) for x in rows if x.action == "rerun"]
    fixes = sorted({x.fixed_by for x in rows if x.fixed_by})
    parts = ([f"rerun:{','.join(reruns)}"] if reruns else []) \
        + ([f"fixed_by:{','.join(fixes)}"] if fixes else [])
    return "+".join(parts)


#: 即時預算用完、各 run 仍在退避等待（未到點、未升級）時的 `reason=`（驅動器記 cloud-capacity）。
BACKOFF_REASON = "cloud_capacity_backoff"


def _backoff(reds: dict[str, dict], sha: str, run: Runner, ledger: capacity.RerunLedger,
             now: Callable[[], datetime], say: Callable[[str], None]) -> dict[str, str]:
    """即時預算用完的容量紅逐 run 走 `backoff.act`（OIR CI 驅動器每一跳經此；REQ-AP-CI-19／20）。"""
    acts: dict[str, str] = {}
    for name, r in sorted(reds.items()):
        acts[name], p = backoff.act(r, name, sha, run=run, ledger=ledger, now=now)
        due = f" 下一次不早於 {p.due_at.isoformat(timespec='minutes')}" if p.due_at else ""
        say(f"{name} run={r.get('databaseId')} 退避：{acts[name]}（第 {p.step} 次已做）{due}")
    return acts


def _progress(acts: dict[str, str]) -> bool:
    """有任一 run 新發了退避重跑或正等 GitHub 翻 attempt ⇒ 這一跳算 pending（不是紅）。"""
    return any(a in ("backoff-rerun", "awaiting", "reroute-dispatch") for a in acts.values())


def run_once(opts: OnceOptions, *, run: Runner = default_runner,
             now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
             emit: Callable[[str], None] = print,
             trace: Callable[[dict], None] = capacity.trace_to_file) -> int:
    """單次查詢；回結束碼，最後一行印 `CI_WAIT_VERDICT=… mode=once …`。不睡眠、不輪詢。"""
    ledger = capacity.RerunLedger(None if trace is capacity.trace_to_file else trace)
    rounds, rules = 0, set()
    healed = ""  # 結案前紅轉綠的證據 token（`rerun:<id>+fixed_by:<sha12>`），只在綠時填

    def say(msg: str) -> None:
        stamp = now().astimezone(UTC).isoformat(timespec="seconds")
        emit(f"[{stamp}] ci_wait --once sha={opts.sha[:12]} {msg}")

    def finish(rc: int, msg: str, *, reason: str = "", entries=None, bad=None,
               capacity_names=()) -> int:
        say(msg)
        entries = entries or {}
        wrote, category = write_failures(opts, rc, bad or {}, ledger, run, now, capacity_names)
        if not wrote:
            rc, reason, category = EXIT_NO_RUNS, "failures_json_unwritable", ""
        elif rc == EXIT_FAIL and reason in ("cloud_capacity_exhausted", BACKOFF_REASON):
            category = category or "cloud-capacity"
        green = run_tokens((n, r) for n, (r, s) in sorted(entries.items()) if s == "green")
        red = run_tokens((n, r) for n, (r, s) in sorted(entries.items()) if s == "red") \
            if rc == EXIT_FAIL else ""
        name = {EXIT_PASS: "pass", EXIT_FAIL: "fail", EXIT_TIMEOUT: "pending",
                EXIT_NO_RUNS: "no-runs"}[rc]
        emit(format_verdict(
            name, sha=opts.sha, runs=len(entries), reason=reason, category=category,
            rerun=(f"{capacity.rerun_label(rules)}×{rounds}" if rounds and not reason else ""),
            mode="once", branch=opts.branch, green=green, red=red, heal=healed))
        return rc

    origin_rows: dict[str, list[dict]] = {}
    entries, reason, why = (_since_entries(opts, run, origin_rows) if opts.since
                            else _commit_entries(opts, run))
    if reason:
        return finish(EXIT_NO_RUNS, f"{reason}：{why}", reason=reason)
    reds = {n: r for n, (r, s) in entries.items() if s == "red"}
    acts: dict[str, str] = {}
    if reds:
        decision = capacity.handle(reds, sha=opts.sha, run=run, ledger=ledger, now=now, say=say)
        if decision.verdict == "rerun":
            rounds += decision.rerun_rounds
            rules.update(decision.rules)
            entries = {n: (r, "pending" if n in reds else s) for n, (r, s) in entries.items()}
        elif decision.verdict == "exhausted" and (acts := _backoff(
                reds, opts.sha, run, ledger, now, say)) and _progress(acts):
            # OI-20261217-029：即時預算用完不再永久放棄——到點退避重跑（或已重跑等翻狀態）⇒ pending
            rounds += int(bool({"backoff-rerun", "reroute-dispatch"} & set(acts.values())))
            rules.add("backoff")
            entries = {n: (r, "pending" if n in reds else s) for n, (r, s) in entries.items()}
        else:
            exhausted = decision.verdict == "exhausted"
            hint = "；".join(f"{n}={r.get('conclusion')}（gh run view {r.get('databaseId')} "
                            "--log-failed）" for n, r in sorted(reds.items()))
            waiting = exhausted and "escalated" not in acts.values()
            return finish(EXIT_FAIL, f"有 workflow 未通過：{hint}",
                          reason=(BACKOFF_REASON if waiting else decision.exhausted_reason)
                          if exhausted else "",
                          entries=entries, bad=reds, capacity_names=reds if exhausted else ())
    waiting = [w for w in (opts.workflows or entries) if w not in entries
               or entries[w][1] == "pending"]
    if waiting:
        return finish(EXIT_TIMEOUT, f"尚未完成：{'、'.join(sorted(waiting))}", entries=entries)
    if why := _unsettled(opts, entries, now()):
        return finish(EXIT_TIMEOUT, why, entries=entries)
    if opts.since:
        healed = _heal_origin(opts, entries, origin_rows, run, ledger, now, say)
    return finish(EXIT_PASS, f"全部通過（{len(entries)} 支）", entries=entries)
