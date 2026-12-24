"""失敗測試名的擷取判準（單一家）：`autopilot/failure_evidence.py` 與 `ciwait/failures.py` 共用。

WHY：合入全套紅燈（clone 內的 `.last_failure_*.log`）與 CI 的 `gh run view --log-failed` 是**同一份
runner 輸出**（`# run_root_unittests 失敗明細` 區塊的 `===== FAIL: <id> =====` 標頭，或 pytest 摘要
`FAILED <nodeid>`）。兩邊各寫一份 regex，格式一改就會其中一邊靜默抽不到名字、任務書寫成
`failed_tests=unknown`。regex 字面只准住本檔（TCS-Autopilot §9.0(b)、AC-CI-03f）。
"""

from __future__ import annotations

import re

UNITTEST_HEADER = re.compile(r"^===== (?:FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) =====$")
#: `FAILED (failures=1)`／`FAILED (errors=2)` 是 unittest 的總結行，不是測試名。
PYTEST_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (?!\()(\S+)")
#: Gradle（AgentConsole backend）：`<Class> > <method>() FAILED`。WHY：2026-12-17 63cb10b1 的
#: agentconsole-ci 首跑紅於 `ResearchWatchSourceApiIT > AT_965_5_1_…() FAILED`，重跑轉綠；舊兩條
#: regex 都抽不到它，偶發帳只能寫 unknown（OI-20261217-031；APD §21.14 ⑬）。
#: `> Task :test FAILED` 以 `>` 起頭不命中。
GRADLE_FAILED = re.compile(r"^([A-Za-z_][\w.$]*) > (.+?)(?:\(\))? FAILED$")


def extract_failed_tests(text: str) -> list[str]:
    """從 unittest 失敗明細（`===== FAIL: <id> =====`）、pytest 摘要（`FAILED <nodeid>`）與
    Gradle（`<Class> > <method>() FAILED` ⇒ `<Class>.<method>`）取名。"""
    names: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        hit = UNITTEST_HEADER.match(line) or PYTEST_SUMMARY.match(line)
        name = hit.group(1) if hit else ""
        if not hit and (g := GRADLE_FAILED.match(line)):
            name = f"{g.group(1)}.{g.group(2)}"
        if name and name not in names:
            names.append(name)
    return names
