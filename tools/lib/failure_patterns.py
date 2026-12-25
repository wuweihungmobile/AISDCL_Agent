"""失敗測試名與逐支測試結果的擷取判準（單一家）：`autopilot/failure_evidence.py`、`ciwait/failures.py`、
`ciwait/proof.py` 共用。

WHY：合入全套紅燈（clone 內的 `.last_failure_*.log`）與 CI 的 `gh run view --log-failed` 是**同一份
runner 輸出**（`# run_root_unittests 失敗明細` 區塊的 `===== FAIL: <id> =====` 標頭，或 pytest 摘要
`FAILED <nodeid>`）。兩邊各寫一份 regex，格式一改就會其中一邊靜默抽不到名字、任務書寫成
`failed_tests=unknown`。regex 字面只准住本檔（TCS-Autopilot §9.0(b)、AC-CI-03f）。紅的名字與綠的
列名（`named_results`）寫法要相同才對得起來，所以也住這裡。
"""

from __future__ import annotations

import re
from typing import NamedTuple

#: `===== FAIL: 模組.類別.方法 =====`；subTest 失敗時名字後面多一段 `(n=1)` 或 `[訊息]`，要去掉才認
#: 得是哪一支。`setUpClass (模組.類別)` 這種 fixture 層條目不是測試名（沒有點），不收。
UNITTEST_HEADER = re.compile(
    r"^===== (?:FAIL|ERROR|UNEXPECTED SUCCESS): ([^\s()]*[.:][^\s()]*)(?: [\[(].*)? =====$")
#: `FAILED (failures=1)`／`FAILED (errors=2)` 是 unittest 的總結行，不是測試名。參數化的中括號裡可有
#: 空白，收到 ` - 訊息` 或行尾為止。
PYTEST_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (?!\()([^\s\[]+(?:\[.*?\](?= - |$))?)")
#: pytest 9 的 subTest 行：`SUBFAILED(n=1) <nodeid>`、`SUBSKIPPED[訊息] <nodeid>`。同一支的外層
#: 照樣印 `PASSED <nodeid>`，不認這一行就會把它當成通過。
PYTEST_SUBTEST = re.compile(
    r"^(?:\[gw\d+\]\s+)?(?:\[\s*\d+%\]\s+)?SUB(FAILED|SKIPPED)[\[(].*?[\])] "
    r"([^\s\[()]+::[^\s\[]+(?:\[.*?\](?= - |$))?)")
#: Gradle（AgentConsole backend）：`<Class> > <method>() FAILED`。WHY：2026-12-17 63cb10b1 的
#: agentconsole-ci 首跑紅於 `ResearchWatchSourceApiIT > AT_965_5_1_…() FAILED`，重跑轉綠；舊兩條
#: regex 都抽不到它，偶發帳只能寫 unknown（OI-20261217-031；APD §21.14 ⑬）。
#: `> Task :test FAILED` 以 `>` 起頭不命中。
GRADLE_FAILED = re.compile(r"^([A-Za-z_][\w.$]*) > (.+?)(?:\(\))? FAILED$")
#: 逐支結果。pytest `-r…p` 摘要、xdist 的 `-v`，以及根層跑測工具在 CI 上印的
#: `PASSED 模組.類別.方法`；`SKIPPED [2] 檔:行` 是分群行、`ERROR    記錄器:檔:行 訊息` 是 pytest
#: 附的程式記錄（結果字樣後不只一個空白），都不是名字。
_WORD = r"(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)"
_WORD_FIRST = re.compile(rf"^(?:\[gw\d+\]\s+)?(?:\[\s*\d+%\]\s+)?{_WORD} (?![\[(\s])(.+)$")
#: 名字在前：pytest 單行程的 `-v`（`<nodeid> PASSED [ 5%]`）、`模組.類別.方法 PASSED`。
_WORD_LAST = re.compile(
    rf"^(\S+::.*?|[\w.]+\.\w+) {_WORD}(?: \(.*\))?(?:\s+\[\s*\d+%\])?$")
#: unittest `-v`：`方法 (模組.類別.方法) ... ok`；`setUpClass (模組.類別) ... skipped 'x'` 記在類別
#: 名下。
_UNITTEST_LINE = re.compile(r"^\S+ \(([\w.]+)\)(?: .*)? \.\.\. (\w+)")
#: 同一個 Gradle 格式的通過與略過（`build.gradle.kts` 的 `testLogging` 讓綠 run 也印）。
_GRADLE_DONE = re.compile(r"^([A-Za-z_][\w.$]*) > (.+?)(?:\(\))? (PASSED|SKIPPED|FAILED)$")
#: 根層跑測工具的 skip 清單：`- [已標籤 [ENV-DISABLED]] <名>`、`- [未標籤] setUpClass (<類別>)`；
#: 下一行是 `理由：…`。
_CENSUS = re.compile(r"^- \[(?:已標籤 (\[.*?\])|未標籤)\] (?:\w+ \()?([\w.]+)\)?$")
_CENSUS_WHY = "理由："
#: pytest 的略過行。帶 `--no-fold-skipped`（CI 都帶）：`SKIPPED <節點名> - Skipped: <理由>`，
#: 整檔略過的節點名就是檔名。沒帶就合併成 `SKIPPED [n] <檔>:<行>: <理由>`，看不出是哪幾支；
#: 位置裡本身有冒號，認到第一個 `.py:` 為止，沒有位置的整段都是理由。
_SKIP_NAMED = re.compile(r"^SKIPPED ([^\s\[]+(?:\[.*?\](?= - |$))?)")
_SKIP_FOLDED = re.compile(r"^SKIPPED \[(\d+)\] (?:(.*?\.py):(?:\d+:)? )?(.*)$")
_COLOR = re.compile(r"\x1b\[[0-9;]*m")
#: 測試範圍標記。同一支 job 先後跑兩個版本、節點名完全一樣時（`ci-gate.sh` 的 SDD v0.01 與
#: LATEST），跑測腳本先印 `[test-scope] <目錄>/`，之後的 pytest 名都冠上它，否則一版的通過會替另一
#: 版作證。
_SCOPE = re.compile(r"^\[test-scope\]\s*(\S*)$")
#: job log 裡每個步驟的開頭；範圍標記到此歸零。
_STEP = re.compile(r"^##\[group\]Run ")


def _steps(lines: list[str]) -> list[list[tuple[str, str]]]:
    """去色後照步驟切開，每行附上當時的範圍：`[[(範圍, 行), …], …]`。沒有步驟標記就是一整段。"""
    out: list[list[tuple[str, str]]] = [[]]
    scope = ""
    for raw in lines:
        line = _COLOR.sub("", raw).strip()
        if _STEP.match(line):
            out.append([])
            scope = ""
        if hit := _SCOPE.match(line):
            scope = hit.group(1)
            continue
        out[-1].append((scope, line))
    return out


def _is_pytest(name: str) -> bool:
    """pytest 的節點名，或收集錯誤只寫的檔名。`ERROR gw2 - …`、`ERROR in ./src…` 都不是。"""
    return "::" in name or name.endswith(".py")


def named_results(lines: list[str]) -> dict[str, set[str]]:
    """log 裡逐支列名的測試 → 出現過的結果（`PASSED`、`SKIPPED`、`XFAIL`、`FAILED`…）。名字寫法與
    `extract_failed_tests` 相同；沒有列名的不在裡面，由呼叫端當成看不出來。"""
    out: dict[str, set[str]] = {}
    for scope, line in (row for step in _steps(lines) for row in step):
        if hit := PYTEST_SUBTEST.match(line):
            word, name = hit.groups()
        elif hit := _WORD_FIRST.match(line):
            word, name = hit.groups()
            if word != "PASSED":  # 後面接 ` - 理由`；通過的整行都是名字（參數裡可有 ` - `）
                name = re.match(r"[^\s\[]+(?:\[.*?\](?= - |$))?", name).group(0)
        elif hit := _WORD_LAST.match(line):
            name, word = hit.groups()
        elif hit := _GRADLE_DONE.match(line):
            name, word = f"{hit.group(1)}.{hit.group(2)}", hit.group(3)
        elif hit := _UNITTEST_LINE.match(line):
            name, word = hit.group(1), "PASSED" if hit.group(2) == "ok" else hit.group(2).upper()
        elif hit := _CENSUS.match(line):
            name, word = hit.group(2), "SKIPPED"
        else:
            continue
        out.setdefault(scope + name if _is_pytest(name) else name, set()).add(word)
    return out


class Skip(NamedTuple):
    where: str      # 節點名；整檔略過只有檔名
    count: int
    reason: str
    folded: bool    # 合併行：`where` 是檔名（或空），看不出是哪幾支


def pytest_skip(line: str) -> Skip | None:
    """這一行是不是 pytest 摘要裡的略過（逐支、subTest、合併三種寫法）。skip 普查與非綠守衛共用。"""
    if hit := _SKIP_FOLDED.match(line):
        count, where, reason = hit.groups()
        return Skip((where or "").replace("\\", "/"), int(count), reason.strip(), True)
    hit = (PYTEST_SUBTEST if line.startswith("SUBSKIPPED") else _SKIP_NAMED).match(line)
    if not hit or not _is_pytest(hit.group(hit.lastindex)):
        return None
    reason = line[hit.end():].removeprefix(" - ").removeprefix("Skipped: ")
    return Skip(hit.group(hit.lastindex), 1, reason.strip(), False)


def skip_reasons(lines: list[str]) -> tuple[dict[str, set[str]], set[str]]:
    """log 裡的略過：`(名字 → 理由原文, 合併行的位置)`，名字寫法同 `named_results`。整檔略過記在檔名
    下。合併行只有位置（可能是空的、或共用的輔助檔），看不出略過的是哪幾支，所以另外放。"""
    out: dict[str, set[str]] = {}
    folded: set[str] = set()
    rows = [row for step in _steps(lines) for row in step]
    for n, (scope, line) in enumerate(rows):
        if (got := pytest_skip(line)) and got.folded:
            folded.add(scope + got.where)
            continue
        if got:
            name, why = scope + got.where, got.reason
        elif hit := _CENSUS.match(line):
            after = rows[n + 1][1] if n + 1 < len(rows) else ""
            said = after.startswith(_CENSUS_WHY)
            name, why = hit.group(2), after[len(_CENSUS_WHY):] if said else hit.group(1) or ""
        else:
            continue
        out.setdefault(name, set()).add(why)
    return out, folded


def _red_name(line: str) -> str:
    """這一行說哪一支紅了；不是失敗行、或結果字樣後面不是測試名，回空字串。"""
    if hit := UNITTEST_HEADER.match(line):
        return hit.group(1)
    if hit := PYTEST_SUMMARY.match(line):
        return hit.group(1) if _is_pytest(hit.group(1)) else ""
    if hit := GRADLE_FAILED.match(line):
        return f"{hit.group(1)}.{hit.group(2)}"
    hit = PYTEST_SUBTEST.match(line)
    return hit.group(2) if hit and hit.group(1) == "FAILED" else ""


def extract_failed_tests(text: str, *, job_log: bool = False) -> list[str]:
    """從 unittest 失敗明細（`===== FAIL: <id> =====`）、pytest 摘要（`FAILED <nodeid>`）與
    Gradle（`<Class> > <method>() FAILED` ⇒ `<Class>.<method>`）取名。`job_log`＝這是 GitHub 一支
    job 的 log：根層跑測工具的步驟只收它自己的明細——失敗訊息常夾帶測試裡另起的 pytest 原文，收進來的
    名字沒有一支綠 run 列得出，那筆紅就永遠結不了案。"""
    names: list[str] = []
    for step in _steps(text.splitlines()):
        root = job_log and any(UNITTEST_HEADER.match(line) for _scope, line in step)
        for scope, line in step:
            name = _red_name(line)
            if not name or (root and not UNITTEST_HEADER.match(line)):
                continue
            name = scope + name if _is_pytest(name) else name
            if name not in names:
                names.append(name)
    return names
