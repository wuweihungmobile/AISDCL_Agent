"""合入全套紅燈時，把暫存 clone 內的失敗明細搬到持久痕跡目錄（OI-20261208-019）。

WHY：`run_root_unittests` 的失敗測試名只落在 clone 的 `tools/.last_failure_*.log`，而 clone 在
`merge` 的 `finally` 一律刪掉；紅燈之後唯一能知道「哪支測試紅」的辦法就是在 worktree 重跑
一次約 20 分鐘的全套，且非決定性翻紅（單跑全綠）的成因就此永久不可知。本模組只在紅燈路徑
上多做一次複製與摘要，不改任何判決、不吃例外（診斷輔助不得變成新的失敗來源）。
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

#: 末行與 `merge.jsonl` 最多列出幾個失敗測試名（其餘看複製出來的明細檔）。
MAX_NAMES_IN_VERDICT = 5

_UNITTEST_HEADER = re.compile(r"^===== (?:FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) =====$")
_PYTEST_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (\S+)")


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


def extract_failed_tests(text: str) -> list[str]:
    """從 unittest 失敗明細（`===== FAIL: <id> =====`）與 pytest 摘要（`FAILED <nodeid>`）取名。"""
    names: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        hit = _UNITTEST_HEADER.match(line) or _PYTEST_SUMMARY.match(line)
        if hit and hit.group(1) not in names:
            names.append(hit.group(1))
    return names


def preserve_failure_evidence(
    clone: Path, state_dir: Path, stamp: str, suite_log: Path
) -> FailureEvidence:
    """複製 clone 的 `tools/.last_failure_*.log` 與全套輸出到 `failure-evidence-<stamp>/`。

    任何 OSError 一律吞掉並回已取得的部分（紅燈判決不因取證失敗而改變）。
    """
    evidence = FailureEvidence()
    sources = sorted((clone / "tools").glob(".last_failure_*.log"))
    if suite_log.is_file():
        sources.append(suite_log)
    if not sources:
        return evidence
    target = state_dir / f"failure-evidence-{stamp}"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return evidence
    for src in sources:
        try:
            shutil.copy2(src, target / src.name.lstrip("."))
            text = src.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        evidence.copied.append(src.name)
        for name in extract_failed_tests(text):
            if name not in evidence.failed_tests:
                evidence.failed_tests.append(name)
    evidence.directory = target
    return evidence
