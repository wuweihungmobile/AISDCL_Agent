"""CI 項（`check.ci`）的動詞規則（TCS-Autopilot §9.0(c)；REQ-AP-CI-03／05）：立案冪等、結案／改型／
退場的拒絕、`sweep-ci`。`verbs.py` 只分派到這裡（那檔逼近行數上限，CI 專屬邏輯不長在它身上）。

不變式（R-4.5.14-4「CI 綠才可結案」）：CI 項只有三條路結案——驅動器（`driver:openitems`）、
`sweep-ci`（`driver:ci-sweep`）、`close --by check`；三者都經 `ci_check` 的同一份判準。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from . import ci_check, evidence
from . import ledger as oi_ledger
from . import params as oi_params
from .ci_check import DEFAULT_BRANCH
from .fold import fold, is_ci

CLOSE_BY_CHECK = "check"
SWEEP_BY = "driver:ci-sweep"
CHECK_CLOSE_BY = "driver:check"
_REFUSE = ("CI 項只有 CI 綠才可結案（R-4.5.14-4）：不可 {verb}；"
           "驅動器／sweep-ci／`close --by check` 會在綠時結案")


def refuse_if_ci(item: dict, verb: str) -> None:
    """`convert`／`retire` 對 CI 項一律拒絕（帳本不變）。"""
    if is_ci(item):
        raise oi_ledger.Reject([f"{item['id']}：" + _REFUSE.format(verb=verb)])


def existing_item(items, check: dict) -> str | None:
    """同 `(sha, branch)` 已有未結 CI 項、其 workflows ⊇ 新集合 ⇒ 該項 id（冪等；否則 `None`）。"""
    want, branch = set(check["workflows"]), check.get("branch") or DEFAULT_BRANCH
    for item in items:
        have = item.get("check") or {}
        if (is_ci(item) and item["state"] not in ("closed", "retired")
                and have.get("ci") == check["ci"]
                and (have.get("branch") or DEFAULT_BRANCH) == branch
                and want <= set(have.get("workflows") or [])):
            return item["id"]
    return None


def close_proof(item: dict, by: str | None, root: Path, now: datetime) -> tuple[bool, str]:
    """`close` 對 CI 項：只准 `--by check`（現場重驗）；其他 `--by`／任意 evidence 一律 Reject。"""
    if by != CLOSE_BY_CHECK:
        raise oi_ledger.Reject([f"{item['id']}：" + _REFUSE.format(verb=f"以 --by {by or '(預設)'}"
                                                                   " 或任意證據結案")])
    return evidence.run_check(item, root, now)


def do_sweep_ci(a, params: dict, now: datetime) -> int:
    """`sweep-ci [--sha <40>] [--branch main]`：對符合的未結 CI 項各驗一次；綠者 `driver:ci-sweep`
    結案。判決只看末行、rc 0（紅不使其非 0）。"""
    sha = (a.sha or "").lower()
    if sha and not oi_ledger.ci_spec_ok({"ci": sha, "workflows": ["x"]}):
        sys.stderr.write("--sha 必須是 40 碼小寫 hex 的完整 SHA\n")
        return 2
    branch = a.branch or DEFAULT_BRANCH
    events, _bad = oi_ledger.read_events(oi_params.ledger_path(a.root))
    targets = [i for i in fold(events, params, now).items.values()
               if is_ci(i) and i["state"] not in ("closed", "retired")
               and (not sha or i["check"]["ci"] == sha)
               and (i["check"].get("branch") or DEFAULT_BRANCH) == branch]
    closed = red = 0
    for item in targets:
        res = ci_check.evaluate(item["check"], a.root)
        proof = ci_check.evidence_of(item["check"], res)
        if proof is None:
            red += 1 if res.ci_state == "red" else 0
            continue
        wrote = oi_ledger.append(a.root, lambda evs, i=item: _close_if_live(evs, params, i, proof))
        closed += 1 if wrote else 0
    sys.stdout.write(f"SWEEP_CI_VERDICT=closed={closed} open={len(targets) - closed - red} "
                     f"red={red}\n")
    return 0


def _close_if_live(events: list[dict], params: dict, item: dict, proof: str) -> list[dict]:
    cur = fold(events, params, datetime.now().astimezone()).items.get(item["id"])
    if cur is None or cur["state"] in ("closed", "retired"):
        return []  # 並行的驅動器已結：不重複 close
    return [{"ev": "close", "id": item["id"], "by": SWEEP_BY, "evidence": proof}]
