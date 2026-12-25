"""「從沒開始跑」的紅：帳號付款失敗，工作一個步驟都沒跑（APD §21.12；REQ-AP-CI-46）。

WHY 獨立一檔：這一類沒有 log、沒有失敗步驟、沒有修復提交可指，判準、舊證據補問與結案證明都跟
一般的紅不同。判準只認 GitHub 的原始證據（零步驟加上付款失敗的 annotation）；有一支 job 真的跑過
步驟而失敗就不算——放寬＝藏紅。要向 GitHub 讀 job 清單、比 main 綠的部分仍住 `evidence`。
"""

from __future__ import annotations

from dataclasses import replace

from .capacity import CAPACITY_PATTERNS, annotations
from .ghio import Runner
from .model import NEVER_STARTED, Evidence, FixProof, RunFact

#: job 從沒開始跑的 annotation 字面子字串（字樣表只在此處定義）。
PATTERNS = (
    "The job was not started because recent account payments have failed or your spending limit "
    "needs to be increased",)
#: 判準的版本：改了判準就加一，舊證據會再補問一次。2＝認得付款失敗與沒領到機器混在同一支 run。
PROBE = 2
__all__ = ["NEVER_STARTED", "PATTERNS", "PROBE", "later", "needs_probe", "never_started", "proven"]
_JOB_OK = frozenset({"success", "skipped", "neutral"})


def never_started(jobs: list[dict], run: Runner) -> bool:
    """非綠且非略過的 job **每一支**都零步驟、annotation 又都說付款失敗才算；夾著「沒領到機器」的也
    算（同樣一步沒跑），但全是沒機器的歸容量類。annotation 讀不到 raise `ReadError`（下趟再讀）。"""
    red = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
    if not red or any(j.get("steps") != [] for j in red):
        return False
    said = ["\n".join(annotations(j, run)).lower() for j in red]
    unpaid = [any(p.lower() in text for p in PATTERNS) for text in said]
    return any(unpaid) and all(
        paid or any(p.lower() in text for p in CAPACITY_PATTERNS)
        for paid, text in zip(unpaid, said, strict=True))


def needs_probe(ev: Evidence) -> bool:
    """舊版取的證：成因不明、沒有失敗步驟也沒有失敗測試名、還沒用現行判準問過是不是從沒開始跑。"""
    return (ev.collected and ev.probed < PROBE and ev.category == "unknown"
            and not ev.failed_steps and not ev.failed_tests)


def later(fact: RunFact, greens: list[RunFact]) -> list[RunFact]:
    """晚於這支 run 最後一次紅的 main 綠（之前的綠說明不了付款問題解了沒）。"""
    return [g for g in greens if g.created_at > fact.updated_at]


def proven(ev: Evidence, greens: list[RunFact], needed: set[str]) -> Evidence:
    """一步都沒跑，跟哪支 job、哪個提交無關：同一支 workflow 之後在 main 有綠就算正常。"""
    fix = FixProof(sha=greens[0].sha, run_id=greens[0].id, jobs=tuple(sorted(needed)),
                   tests="no-code") if greens else None
    return replace(ev, fix=fix, fix_gap="", gap_kind="", gap_run=0, gap_names=())
