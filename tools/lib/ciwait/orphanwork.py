"""無主的排程／手動真缺陷紅 ⇒ 冪等立 OIR work 項（REQ-AP-CI-38；APD §21.15）。

WHY：推送紅由 `cifail` 立案，排程與手動派發的紅沒有推送、沒有 CI 項，雲端守護只能寫進 Issue
——沒有任何東西指派修復（獨立 QA P2-1）。本機 `--sweep` 稽核到無主時補立。容量紅與外部服務紅
不立（沒有可修的程式）。每個 workflow 同時只留一筆未結項，避免 nightly 每天長一筆；立過的
run 另落本機痕跡，項被結掉後不為同一支 run 重立。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from . import capacity, classify, failures, flaky
from .ghio import Runner, gh_json
from .oirview import load_oir

EVENT_ORPHAN_WORK = "ci_orphan_work"
OI_BY = "driver:ci-orphan"
TITLE_PREFIX = "CI 排程紅修復："
_EVENTS = ("schedule", "workflow_dispatch")
_FIELDS = "databaseId,event,workflowName,headSha,attempt,conclusion,status,createdAt"


def open_items(orphans: list[dict], *, run: Runner, oi_root: Path,
               emit: Callable[[str], None]) -> list[str]:
    """`orphans`＝稽核快取的無主列；回新立的項 id。OIR 讀不到＝不立（下輪重試）。"""
    now = datetime.now(UTC)
    oir = load_oir(oi_root, now)
    if oir is None:
        return []
    titles = oir.titles()
    done = {int(x.get("run") or 0) for x in capacity.read_trace_rows()
            if x.get("event") == EVENT_ORPHAN_WORK}
    opener = flaky.open_work_item(oi_root, by=OI_BY)
    made: list[str] = []
    for row in sorted(orphans, key=lambda x: int(x.get("run") or 0), reverse=True):
        rid, wf, sha = int(row.get("run") or 0), str(row.get("workflow")), str(row.get("sha"))
        prefix = f"{TITLE_PREFIX}{wf} "
        if rid in done or any(t.startswith(prefix) or f"run={rid} " in t for t in titles):
            continue
        r = gh_json(["gh", "run", "view", str(rid), "--json", _FIELDS], run)
        if not isinstance(r, dict) or r.get("event") not in _EVENTS:
            continue
        if capacity.judge_run(r, run) is not None:
            continue
        if classify.is_external(failures.classify_reds({wf: r}, run)[0].jobs):
            continue
        title = f"{prefix}run={rid} sha={sha[:12]}（無主的真缺陷紅，依 log 修復）"
        oid = opener(title, "")
        if oid:
            capacity.trace_to_file({"event": EVENT_ORPHAN_WORK, "run": rid, "workflow": wf,
                                    "sha": sha, "at": now.isoformat(timespec="seconds")})
            titles.append(title)
            made.append(oid)
            emit(f"無主紅 {wf} run={rid} 已立修復項 {oid}")
    return made
