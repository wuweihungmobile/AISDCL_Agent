"""CI-09 歸因普查（唯讀）：main 上的紅 run 母體 × OIR 帳 ⇒ 類別計數、紅到綠時差、未覆蓋紅。

WHY：「推送後必等、紅必立案」是**慣例**，而慣例會被裸推、session 死掉、gh 不可讀悄悄繞過；
沒有一支唯讀的普查，就沒人知道有幾筆紅沒被任何東西接住
（2026-12-08 實況：11 個紅 SHA 只有 4 個有立案座標）。
本模組只做純函式運算（輸入＝`gh run list` 的 JSON、OIR 事件 JSONL、可選的類別對照），
**不寫任何帳**；入口與真 gh 讀取在 `tools/probe/ciwait_red_census.py`。

判準：
- 母體＝紅 run（conclusion∈`RED`；進行中不算）；`headBranch` 存在且≠`branch` 的
  （含 `ci-e2e/**` 探針分支）不計入；沒有 `headBranch` 欄的錄製資料視為該分支。
- 覆蓋＝OIR 有 `open` 事件，其 `check.ci` 等於該 SHA，或標題含該 SHA 前 8 碼（人工立案的舊慣例）。
- 紅到綠時差＝紅 run 之後同 workflow 的下一個 success run 的建立時間差（小時）；沒有後續綠＝None。
- 「已結案但後代仍紅」＝ci 項已 `close`，而結案當下其 workflow 在 S 之後（含）最新的 run
  仍是紅（應為 0；無 git 祖先資訊，以 run 建立時間近似「後代」）。
- `flaky` 事後標註：同 (workflow, SHA) 另有較晚的 success run，
  且該 SHA 沒有 `ci_rerun` 容量重跑痕跡。
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from . import classify
from .ghio import parse_ts

RED = frozenset({"failure", "cancelled", "timed_out", "startup_failure", "action_required"})
_GREEN = frozenset({"success", "skipped", "neutral"})
#: 雲端守護 workflow 的 `name:`（＝檔名）。
GUARD_WORKFLOW = "ci-red-guard"
#: 只有本 repo 能觸發的事件。WHY：`gh run list --branch` 比的是 head_branch，fork 取名 main 的
#: pull_request run 會混入（repo 是 public），而清單拿不到來源 repo。
TRUSTED_EVENTS = frozenset({"push", "schedule", "workflow_dispatch"})


def _wf(run: dict) -> str:
    return str(run.get("workflowName") or run.get("name") or "?")


def _created(run: dict) -> datetime | None:
    return parse_ts(run.get("createdAt"))


def trusted(run: dict) -> bool:
    """可否進母體（本機與雲端同一份）：事件白名單；守護自身另收 `workflow_run`、但不收 cancelled
    （併發組擠掉的 pending 不是紅）。沒有 `event` 欄的錄製資料視為 push。"""
    event = run.get("event") or "push"
    if _wf(run) != GUARD_WORKFLOW:
        return event in TRUSTED_EVENTS
    return run.get("conclusion") != "cancelled" and event in (*TRUSTED_EVENTS, "workflow_run")


def red_population(runs: Iterable[dict], *, branch: str = "main") -> list[dict]:
    """母體：紅 run（不含進行中、不含 `headBranch` 非 `branch` 者）。"""
    return [r for r in runs
            if isinstance(r, dict) and r.get("conclusion") in RED
            and r.get("headBranch", branch) == branch and trusted(r)]


def read_events(text: str) -> list[dict]:
    """OIR 事件 JSONL → 事件列（壞行略過）。唯讀。"""
    out: list[dict] = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def covered_by(events: Iterable[dict], shas: Iterable[str]) -> dict[str, list[str]]:
    """{SHA: 覆蓋它的 OIR 項 id 們}（見模組說明的覆蓋判準）；沒有覆蓋者不出現在結果。"""
    opens = [e for e in events if e.get("ev") == "open"]
    out: dict[str, list[str]] = {}
    for sha in shas:
        ids = []
        for e in opens:
            check = e.get("check") if isinstance(e.get("check"), dict) else {}
            if check.get("ci") == sha or sha[:8] in str(e.get("title", "")):
                ids.append(str(e.get("id")))
        if ids:
            out[sha] = ids
    return out


def hours_to_green(red: dict, runs: Iterable[dict]) -> float | None:
    """紅 run 之後同 workflow 的下一個 success run 的間隔（小時）；沒有回 None。"""
    t0 = _created(red)
    if t0 is None:
        return None
    later = sorted(t for r in runs
                   if _wf(r) == _wf(red) and r.get("conclusion") == "success"
                   and (t := _created(r)) is not None and t > t0)
    return round((later[0] - t0).total_seconds() / 3600, 1) if later else None


def is_flaky(red: dict, runs: Iterable[dict], rerun_shas: set[str]) -> bool:
    t0 = _created(red)
    if t0 is None or red.get("headSha") in rerun_shas:
        return False
    return any(r is not red and r.get("headSha") == red.get("headSha") and _wf(r) == _wf(red)
               and r.get("conclusion") == "success" and (_created(r) or t0) > t0 for r in runs)


def closed_but_still_red(runs: list[dict], events: list[dict]) -> list[str]:
    """已結案的 ci 項中，結案當下其 workflow 的最新 run 仍紅者（項 id）；應為空。"""
    opened = {e["id"]: e for e in events if e.get("ev") == "open"
              and isinstance(e.get("check"), dict) and e["check"].get("ci")}
    bad: list[str] = []
    for close in (e for e in events if e.get("ev") == "close" and e.get("id") in opened):
        item, closed_at = opened[close["id"]], parse_ts(close.get("ts"))
        origin = next((r for r in runs if r.get("headSha") == item["check"]["ci"]), None)
        t_s = _created(origin) if origin else None
        if closed_at is None or t_s is None:
            continue
        for w in item["check"].get("workflows", []):
            seen = sorted(((t, r) for r in runs if _wf(r) == w and r.get("conclusion")
                           and (t := _created(r)) is not None and t_s <= t <= closed_at),
                          key=lambda x: x[0])
            if seen and seen[-1][1].get("conclusion") in RED:
                bad.append(str(close["id"]))
                break
    return bad


@dataclass
class Census:
    red_runs: int
    red_shas: int
    by_category: dict[str, int]
    unknown: int
    covered: int
    uncovered: list[str]
    hours: dict[str, float | None]  # SHA → 該 SHA 各紅 run 中最長的紅到綠時差（小時）
    closed_still_red: list[str]
    flaky_shas: list[str] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        return self.covered / self.red_shas if self.red_shas else 1.0


def build(runs: list[dict], events: list[dict], *, branch: str = "main",
          categories: Mapping[str, str] | None = None,
          rerun_shas: set[str] | None = None) -> Census:
    """`categories`：{SHA: 類別}（由失敗擷取或 OIR 項而來）；缺的 SHA 計 `unknown`
    （誠實：未分類不猜）。"""
    pop = red_population(runs, branch=branch)
    shas = sorted({r["headSha"] for r in pop})
    cover = covered_by(events, shas)
    cats: Counter[str] = Counter()
    flaky: list[str] = []
    for sha in shas:
        cat = (categories or {}).get(sha) or "unknown"
        if cat == "unknown" and any(is_flaky(r, runs, rerun_shas or set())
                                    for r in pop if r["headSha"] == sha):
            cat = "flaky"
            flaky.append(sha)
        cats[cat if cat in classify.CATEGORIES else "unknown"] += 1
    hours = {}
    for sha in shas:
        values = [h for r in pop if r["headSha"] == sha
                  if (h := hours_to_green(r, runs)) is not None]
        hours[sha] = max(values) if values else None
    return Census(len(pop), len(shas), {c: cats.get(c, 0) for c in classify.CATEGORIES},
                  cats.get("unknown", 0), len(cover), [s for s in shas if s not in cover], hours,
                  closed_but_still_red(runs, events), flaky)


def render(c: Census) -> list[str]:
    """人讀輸出（最後一行 `CI_CENSUS_VERDICT=` 供機器讀）。"""
    known = [h for h in c.hours.values() if h is not None]
    lines = [f"紅 run {c.red_runs} 筆／{c.red_shas} 個 SHA；有立案覆蓋 {c.covered} 個"
             f"（{c.coverage:.0%}）",
             "類別計數：" + "、".join(f"{k}={v}" for k, v in c.by_category.items()),
             f"unknown 計數：{c.unknown}",
             ("紅到綠時差（小時，各 SHA 最長）：" + "、".join(
                 f"{s[:8]}={h}" for s, h in sorted(c.hours.items()) if h is not None)
              + (f"（中位 {sorted(known)[len(known) // 2]}）" if known else "")),
             f"未覆蓋紅（{len(c.uncovered)}）：" + "、".join(s[:8] for s in c.uncovered),
             f"已結案但後代仍紅（應為 0）：{len(c.closed_still_red)}"
             + ("（" + "、".join(c.closed_still_red) + "）" if c.closed_still_red else "")]
    lines.append(f"CI_CENSUS_VERDICT=red_runs={c.red_runs} red_shas={c.red_shas} "
                 f"uncovered={len(c.uncovered)} unknown={c.unknown} "
                 f"closed_still_red={len(c.closed_still_red)}")
    return lines
