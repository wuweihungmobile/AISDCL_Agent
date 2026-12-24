"""CI 紅的成因類別（封閉七值）與判準規則表（TCS-Autopilot §9.0(b)；常數只准住本檔）。

類別只是「這次紅需要誰動手」的路由：`regression` 要人改程式、`ratchet` 要重釘、
`platform`／`env-missing` 要補跨平台／環境、`cloud-capacity` 是非程式錯。判準刻意**證據式且
保守**：規則表有序、先中先贏、判不出就是 `unknown`，不猜；`regression` 需同一失敗測試名在
同 SHA 的 ≥2 條 workflow 皆紅才成立。`flaky` 不由本模組產生——它只能事後由普查／OIR 結案
標註（同 SHA 重跑翻綠且無容量重跑痕跡）。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence

CATEGORIES = ("platform", "env-missing", "ratchet", "flaky", "cloud-capacity", "regression",
              "unknown")
#: 多 workflow 的整體類別優先序。WHY：越需要人改程式越優先；容量最後，以免誤標「非程式錯」。
PRIORITY = ("regression", "ratchet", "platform", "env-missing", "unknown", "flaky",
            "cloud-capacity")

_RATCHET = re.compile(r"棘輪|ratchet|重釘|repin|過長行|MIN_TESTS|行數預算", re.IGNORECASE)
# `EnvMissing`／`載具不存在`：本案 be02a8ed 的真實 log（realverify 缺 `.venv` 載具）用的是這個字樣，
# 初稿 regex 只認英文 `No such file|not found`，會把真實的環境缺件判成 `regression`（真 log 校準）。
_ENV_MISSING = re.compile(
    r"\.venv.*(No such file|not found)|ModuleNotFoundError|No suitable Python"
    r"|py(thon)? ?-?3\.\d+.*(not found|找不到)|command not found|EnvMissing|載具不存在")
_PLATFORM = re.compile(
    r"WinError 206|MAX_PATH|File name too long|path too long|/private/var|bad interpreter"
    r"|illegal option|unrecognized option|CRLF|\\r\\n|RUNNER~\d")
_ASSERTION = re.compile(r"AssertionError|^===== FAIL:", re.MULTILINE)


def _hit(pattern: re.Pattern[str]) -> Callable[[str, Sequence[str], frozenset[str]], bool]:
    def check(text: str, tests: Sequence[str], _cross: frozenset[str]) -> bool:
        return bool(pattern.search(text) or any(pattern.search(t) for t in tests))
    return check


def _regression(text: str, tests: Sequence[str], cross: frozenset[str]) -> bool:
    return bool(tests) and bool(_ASSERTION.search(text)) and any(t in cross for t in tests)


#: 外部服務（下載源、套件庫、GitHub API）暫時性錯誤字樣。WHY：重跑舊碼可能自癒，走退避表而非
#: 一次性重跑。字樣本身不夠：真缺陷的 log 也會帶「HTTP 503」，採信條件見 `external_log`。
EXTERNAL = re.compile(
    r"HTTP(?: Error)? 50[234]\b|50[234] (?:Bad Gateway|Service Unavailable|Gateway Time-?out)"
    r"|Could not resolve host|Temporary failure in name resolution|ECONNRESET|ETIMEDOUT"
    r"|Connection (?:reset by peer|timed out)|API rate limit exceeded|TLS handshake timeout"
    r"|status code 429\b|429 (?:Client Error: )?Too Many Requests",
    re.IGNORECASE)


#: 一個步驟在 log 裡的開頭（GitHub runner 印的）。
_STEP = re.compile(r"^##\[group\]Run (.*)")
_ERROR = "##[error]"
#: 只做「下載／裝相依」的指令或 action；整個步驟都是這種，裡面的外部字樣才直接採信。
_FETCH = re.compile(
    r"^(?:actions/(?:checkout|setup-\w+|cache|(?:up|down)load-artifact)@"
    r"|(?:sudo )?(?:apt-get|apt|brew|choco) (?:install|update)\b"
    r"|(?:python3? -m )?pip install\b|npm (?:ci|install)\b|npx playwright install\b"
    r"|docker (?:pull|login)\b|curl |wget |git (?:clone|fetch)\b)")
#: 其他步驟（建置、檢查）裡，字樣要出自下載工具自己的輸出：同一行或前 `_NEAR` 行有它的招牌。
_TOOL = re.compile(
    r"> Could not (?:GET|HEAD|download|resolve|get resource)\b|curl: \(\d+\)"
    r"|ERROR: (?:HTTP error|Could not install packages)|WARNING: Retrying \(Retry|pip\._vendor"
    r"|npm (?:ERR!|error)|Error response from daemon|fatal: unable to access"
    r"|E: Failed to fetch|^Err:\d+ https?:|^gh: ", re.MULTILINE)
_NEAR = 3
#: 這個步驟已經在跑測試：之後的外部字樣可能是測試的輸出，一律不採信。
_TESTING = re.compile(
    r"^=+ test session starts|^Ran \d+ tests?\b|^\[progress\] \d+/|^Test result: "
    r"|^\S.* > .+ (?:PASSED|FAILED|SKIPPED)$|^(?:PASSED|FAILED|ERROR) \S+::"
    r"|\b\d+ (?:passed|failed)\b|^Running \d+ tests? using|^\.{3,}\s*(?:\[ *\d+%\])?$",
    re.MULTILINE)
_COLOR = re.compile(r"\x1b\[[0-9;]*m")


def _steps(lines: Sequence[str]) -> list[list[str]]:
    """依 `##[group]Run` 切成步驟（第一段是 runner 的開場；沒有標記時整份算一段）。"""
    out: list[list[str]] = [[]]
    for ln in lines:
        if _STEP.match(ln):
            out.append([])
        out[-1].append(ln)
    return out


def _only_fetches(step: Sequence[str]) -> bool:
    """步驟的指令全是下載／裝相依。多行指令 runner 會逐行上色列在 `##[endgroup]` 之前。"""
    head = _STEP.match(step[0]) if step else None
    if not head:
        return False
    end = next((i for i, ln in enumerate(step) if ln.startswith("##[endgroup]")), len(step))
    script = [_COLOR.sub("", ln).strip() for ln in step[1:end] if "\x1b[36;1m" in ln]
    script = [ln for ln in script if ln and not ln.startswith("#")] or [head.group(1)]
    return all(_FETCH.match(ln) for ln in script)


def _step_is_external(step: Sequence[str]) -> bool:
    hits = [i for i, ln in enumerate(step) if EXTERNAL.search(ln)]
    if not hits or _TESTING.search("\n".join(step)):
        return False
    return _only_fetches(step) or any(
        _TOOL.search("\n".join(step[max(0, i - _NEAR):i + 1])) for i in hits)


def external_log(lines: Sequence[str]) -> bool:
    """一支失敗 job 的 log（去掉時間戳）是不是外部服務壞掉：每個報錯步驟都要出自下載或裝相依。

    WHY（S4 洞 3）：只看「尾段有沒有 HTTP 503」會把真缺陷當外部因素重跑約 6.6 小時才立案。"""
    failed = [s for s in _steps(lines) if any(ln.startswith(_ERROR) for ln in s)]
    return bool(failed) and all(map(_step_is_external, failed))


def is_external(jobs: Sequence) -> bool:
    """`jobs`＝`failures.JobFailure` 們：全部抽不到失敗測試名，且 log 判為外部（`external_log`）。"""
    return bool(jobs) and all(not j.failed_tests and j.external for j in jobs)


#: 有序規則表（先中先贏）；`cloud-capacity` 不在表內：它只認 `capacity` 判準的輸出，不看文字。
RULES: tuple[tuple[str, Callable[[str, Sequence[str], frozenset[str]], bool]], ...] = (
    ("ratchet", _hit(_RATCHET)),
    ("env-missing", _hit(_ENV_MISSING)),
    ("platform", _hit(_PLATFORM)),
    ("regression", _regression),
)


def classify_job(text: str, failed_tests: Sequence[str], cross_workflow: Iterable[str] = (),
                 *, capacity: bool = False) -> str:
    """一支失敗 job 的類別。`text`＝失敗證據文字；
    `cross_workflow`＝同 SHA 在 ≥2 條 workflow 皆紅的測試名。"""
    if capacity:
        return "cloud-capacity"
    cross = frozenset(cross_workflow)
    for category, matches in RULES:
        if matches(text, failed_tests, cross):
            return category
    return "unknown"


def overall(categories: Iterable[str]) -> str | None:
    """多個類別合成一個：全部相同取該值；不同時依 `PRIORITY`；空集合回 None。"""
    seen = {c for c in categories if c in CATEGORIES}
    if not seen:
        return None
    return next(c for c in PRIORITY if c in seen)


def cross_workflow_names(by_workflow: dict[str, Iterable[str]]) -> frozenset[str]:
    """{workflow 名: 失敗測試名們} → 在 ≥2 條不同 workflow 皆紅的測試名。"""
    count: dict[str, int] = {}
    for names in by_workflow.values():
        for n in set(names):
            count[n] = count.get(n, 0) + 1
    return frozenset(n for n, c in count.items() if c >= 2)
