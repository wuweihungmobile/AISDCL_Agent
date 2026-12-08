"""失敗測試名的擷取判準（單一家）：`autopilot/failure_evidence.py` 與 `ciwait/failures.py` 共用。

WHY：合入全套紅燈（clone 內的 `.last_failure_*.log`）與 CI 的 `gh run view --log-failed` 是**同一份
runner 輸出**（`# run_root_unittests 失敗明細` 區塊的 `===== FAIL: <id> =====` 標頭，或 pytest 摘要
`FAILED <nodeid>`）。兩邊各寫一份 regex，格式一改就會其中一邊靜默抽不到名字、任務書寫成
`failed_tests=unknown`。regex 字面只准住本檔（TCS-Autopilot §9.0(b)、AC-CI-03f）。
"""

from __future__ import annotations

import re

UNITTEST_HEADER = re.compile(r"^===== (?:FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) =====$")
PYTEST_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (\S+)")


def extract_failed_tests(text: str) -> list[str]:
    """從 unittest 失敗明細（`===== FAIL: <id> =====`）與 pytest 摘要（`FAILED <nodeid>`）取名。"""
    names: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        hit = UNITTEST_HEADER.match(line) or PYTEST_SUMMARY.match(line)
        if hit and hit.group(1) not in names:
            names.append(hit.group(1))
    return names
