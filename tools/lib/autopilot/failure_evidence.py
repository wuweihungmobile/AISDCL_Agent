"""合入全套紅燈時，把暫存 clone 內的失敗明細搬到持久痕跡目錄（OI-20261208-019）。

WHY：`run_root_unittests` 的失敗測試名只落在 clone 的 `tools/.last_failure_*.log`，而 clone 在
`merge` 的 `finally` 一律刪掉；紅燈之後唯一能知道「哪支測試紅」的辦法就是在 worktree 重跑
一次約 20 分鐘的全套，且非決定性翻紅（單跑全綠）的成因就此永久不可知。本模組只在紅燈路徑
上多做一次複製與摘要，不改任何判決、不吃例外（診斷輔助不得變成新的失敗來源）。
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from lib.failure_patterns import extract_failed_tests  # noqa: F401  # 擷取判準單一家，本檔沿用舊名

#: 末行與 `merge.jsonl` 最多列出幾個失敗測試名（其餘看複製出來的明細檔）。
MAX_NAMES_IN_VERDICT = 5


@dataclass
class FailureEvidence:
    directory: Path | None = None
    copied: list[str] = field(default_factory=list)
    failed_tests: list[str] = field(default_factory=list)

    def verdict_fields(self) -> dict[str, object]:
        """附在 `MERGE_VERDICT=red` 末行與 `merge.jsonl` 的欄位（空證據＝不附，維持舊格式）。"""
        if self.directory is None:
            return {}
        shown = self.failed_tests[:MAX_NAMES_IN_VERDICT]
        out: dict[str, object] = {"evidence": self.directory.as_posix()}
        if self.failed_tests:
            out["failed_count"] = len(self.failed_tests)
            out["failed_tests"] = "|".join(shown)
        return out


def failure_logs(clone: Path) -> frozenset[str]:
    """clone 內現有的 `tools/.last_failure_*.log` 檔名。
    候選全套開跑前取一次＝同一個 clone 先跑的基線那批（APD §21.11 E-15）。"""
    return frozenset(p.name for p in (clone / "tools").glob(".last_failure_*.log"))


def preserve_leg_tails(legs: object, state_dir: Path, stamp: str) -> dict[str, object]:
    """容器腿（linux／engine_bridge／backend）判紅時，尾段寫進 `failure-evidence-<stamp>/`。

    OI-20261216-010：observe 紅不擋 ff、merge 走 ok 路徑，尾段原本隨記憶體消失；此處一律落檔，
    回傳併入 `MERGE_VERDICT=` 末行與 `merge.jsonl` 的鍵 `<腿名>_tail=<檔路徑>`（紅且有尾段才有）。
    `legs` 為單一 `LegResult` 或帶 `.legs` 的 `ContainerLegsResult`。寫檔失敗不改判決。
    """
    out: dict[str, object] = {}
    for leg in getattr(legs, "legs", [legs]):
        if getattr(leg, "value", "") != "red" or not getattr(leg, "tail", ""):
            continue
        target = state_dir / f"failure-evidence-{stamp}"
        dest = target / f"{leg.name}_leg_tail_{stamp}.log"
        try:
            target.mkdir(parents=True, exist_ok=True)
            dest.write_text(leg.tail + "\n", encoding="utf-8")
        except OSError:
            continue
        out[f"{leg.name}_tail"] = dest.as_posix()
    return out


def preserve_failure_evidence(
    clone: Path,
    state_dir: Path,
    stamp: str,
    suite_log: Path,
    baseline: frozenset[str] = frozenset(),
) -> FailureEvidence:
    """複製 clone 的 `tools/.last_failure_*.log` 與全套輸出到 `failure-evidence-<stamp>/`。

    `baseline`＝候選全套開跑前已在 clone 的明細（`failure_logs`）：照樣複製但檔名加 `baseline-`
    前綴、不擷取測試名——`failed_tests`／`failed_count` 只代表候選（APD §21.11 E-15）。
    任何 OSError 一律吞掉並回已取得的部分（紅燈判決不因取證失敗而改變）。
    """
    evidence = FailureEvidence()
    found = sorted((clone / "tools").glob(".last_failure_*.log"))
    sources = [(src, src.name in baseline) for src in found]
    if suite_log.is_file():
        sources.append((suite_log, False))
    if not sources:
        return evidence
    target = state_dir / f"failure-evidence-{stamp}"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return evidence
    for src, is_baseline in sources:
        dest = ("baseline-" if is_baseline else "") + src.name.lstrip(".")
        try:
            shutil.copy2(src, target / dest)
            text = src.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        evidence.copied.append(src.name)
        if is_baseline:
            continue
        for name in extract_failed_tests(text):
            if name not in evidence.failed_tests:
                evidence.failed_tests.append(name)
    evidence.directory = target
    return evidence
