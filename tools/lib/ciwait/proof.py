"""「原本失敗的那支測試，在這支綠 run 真的跑過而且通過」的證明（APD §21.12 十一；§9.13 (k)）。

WHY：job 綠不等於那支測試跑過——刪掉它、改成 skip，job 一樣會綠（QA S2 P1-5）。逐支測試四種結果：
- `gone`：紅提交上找得到它的定義、綠提交上沒有了。
- `skipped`：綠 log 的 skip 清單有它（或同檔有一筆對不到別支測試的 skip）。
- `proven`：綠 log 直接寫它通過；或 log 講得出它所在的模組跑完且通過、skip 又全部列名而沒有它。
- `unproven`：以上都看不出來（log 過期、跑測工具不印名字）；附缺什麼。
修復證明（`FixProof`）與 `rooted` 判定都只收 `proven`：證明不了就還是紅，出路是 `--board-verdict`。
抽不到測試名的紅（建置失敗、逾時）沒有測試可對，改看 `related`：紅到綠之間有提交宣告修這一群並動到
程式，或動到了紅 log 提到的檔、該 workflow 自己；兩者皆無＝不相干的提交剛好綠，不算修好。
讀不到 GitHub 一律 `ReadError`，不當成「看不出來」。
"""

from __future__ import annotations

import ast
import base64
import re
from dataclasses import dataclass

from lib.failure_patterns import gradle_results

from .ghio import GhError, Runner, gh_read, log_lines
from .model import ReadError

PROVEN, UNPROVEN, GONE, SKIPPED = "proven", "unproven", "gone", "skipped"
_REPO = "repos/{owner}/{repo}"
#: 測試名裡的路徑相對於哪個目錄（pytest 的 cwd）；unittest 名只在 `tools/tests`。
_PREFIXES = ("", "AutoClaude/", "AISDLC_SDD/", "AgentConsole/engine-bridge/")
_UNITTEST_DIR = "tools/tests/"
#: 至多讀幾支綠 job 的 log、查幾支測試（其餘視為看不出來）。
MAX_LOGS, MAX_TESTS = 6, 20
_PASS = re.compile(r"\.\.\. ok\b|\bPASSED\b")
_SKIP = re.compile(r"\bskipped\b|\bSKIPPED\b|標籤 \[|標籤\]")
#: 根層跑測工具每跑完一個模組印一行（`run_root_unittests`／`parallel_shard`）。
_MODULE_OK = re.compile(r"\[progress\] \d+/\d+ (\S+) rc=0\b")
_PYTEST_SKIP = re.compile(r"^SKIPPED \[(\d+)\] ([^\s:]+)(?::(\d+))?:")
_PYTEST_END = re.compile(r"\b(\d+) passed\b.* in [\d.]+s")
_PYTEST_SKIPPED = re.compile(r"\b(\d+) skipped\b")
#: 修紅的提交在訊息裡獨立一行的宣告（`gate.claims`、`related` 共用）。
FIX_TRAILER = re.compile(r"^CI-Fix:[ \t]*#(\d+)[ \t]*$", re.MULTILINE | re.IGNORECASE)
#: 到處都有、認不出是哪一個檔的檔名。
_COMMON_NAMES = frozenset({"readme.md", "claude.md", "__init__.py", "conftest.py", "index.ts"})


@dataclass(frozen=True)
class Proof:
    word: str
    why: str = ""


def _source(path: str, sha: str, run: Runner) -> str | None:
    """某提交上的檔案內容；404 回 None。"""
    try:
        body = gh_read(["gh", "api", f"{_REPO}/contents/{path}?ref={sha}"], run)
        return base64.b64decode(body["content"]).decode("utf-8", "replace")
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return None
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise ReadError(f"{path} 內容讀不懂：{type(exc).__name__}") from exc


def _split(name: str) -> tuple[list[str], str]:
    """測試名 → `(可能的檔案路徑, 函式名)`；認不得的形狀回 `([], "")`。函式名空＝只看檔在不在。"""
    if "::" in name:
        path, *rest = name.split("::")
        return [p + path for p in _PREFIXES], rest[-1].split("[")[0]
    parts = name.split(".")
    if "_FailedTest" in parts:  # 模組載入失敗：最後一段是模組名
        return [f"{_UNITTEST_DIR}{parts[-1]}.py"], ""
    if len(parts) >= 3 and parts[0].startswith("test_"):
        return [f"{_UNITTEST_DIR}{parts[0]}.py"], parts[-1]
    return [], ""


def _spans(source: str) -> dict[str, list[tuple[int, int]]]:
    """函式名 → 行範圍（含裝飾器）；語法錯誤回空。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return {}
    out: dict[str, list[tuple[int, int]]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            out.setdefault(node.name, []).append((first, node.end_lineno or node.lineno))
    return out


def _locate(name: str, red_sha: str, run: Runner) -> tuple[str, str] | None:
    """紅提交上真的含這支測試定義的檔；找不到（認不得的工具、別的目錄）回 None。"""
    paths, func = _split(name)
    for path in paths:
        source = _source(path, red_sha, run)
        if source is not None and (not func or func in _spans(source)):
            return path, func
    return None


def _named(name: str, lines: list[str]) -> str:
    """log 有沒有直接寫到這支測試：`proven`／`skipped`／空字串。"""
    token = re.compile(rf"(?<![\w.]){re.escape(name)}(?![\w.\[])")
    hits = [ln for ln in lines if token.search(ln)]
    if (done := gradle_results(hits or lines).get(name)) is not None:
        return PROVEN if done == "PASSED" else SKIPPED
    if any(_SKIP.search(ln) for ln in hits):
        return SKIPPED
    return PROVEN if any(_PASS.search(ln) for ln in hits) else ""


def _by_module(name: str, lines: list[str]) -> bool:
    """根層跑測工具：它所在的模組（或模組.類別）跑完且 rc 0。"""
    module, *rest = name.split(".")
    units = {m.group(1) for ln in lines if (m := _MODULE_OK.search(ln))}
    return module in units or (bool(rest) and f"{module}.{rest[0]}" in units)


def _by_pytest(path: str, func: str, source: str, lines: list[str]) -> Proof:
    """pytest：有通過數、skip 全部列名、同檔的 skip 都落在別支測試的範圍內。"""
    ends = [ln for ln in lines if _PYTEST_END.search(ln)]
    if not ends:
        return Proof(UNPROVEN, "log 沒有測試名，也沒有通過數")
    listed = [m for ln in lines if (m := _PYTEST_SKIP.match(ln.strip()))]
    told = sum(int(m.group(1)) for m in listed)
    total = sum(int(m.group(1)) for ln in ends if (m := _PYTEST_SKIPPED.search(ln)))
    if told < total:
        return Proof(UNPROVEN, f"log 沒有測試名，且 {total} 筆 skip 只列出 {told} 筆")
    spans = _spans(source)
    for hit in (m for m in listed if path.endswith(m.group(2))):
        at = int(hit.group(3) or 0)
        inside = {n for n, rows in spans.items() if any(a <= at <= b for a, b in rows)}
        if func in inside or not any(n.startswith("test") for n in inside):
            return Proof(SKIPPED, f"{path}:{at} 在綠 run 被略過")
    return Proof(PROVEN, "通過數在、skip 全部列名而沒有它")


def check_one(name: str, red_sha: str, green_sha: str, lines: list[str], *, same_job: bool,
              run: Runner) -> Proof:
    """一支測試。`same_job`＝這支綠 job 就是原本會跑它的那支（別的 job 只收 log 直接寫到它的）。"""
    said = _named(name, lines)
    if said == SKIPPED:
        return Proof(SKIPPED, "綠 log 的 skip 清單有它")
    if said == PROVEN:
        return Proof(PROVEN, "log 直接寫它通過")
    found = _locate(name, red_sha, run)
    if found is None:
        return Proof(UNPROVEN, "綠 log 沒有這支測試名，原始碼裡也定位不到它")
    path, func = found
    source = _source(path, green_sha, run)
    if source is None or (func and func not in _spans(source)):
        return Proof(GONE, f"{path} 在 {green_sha[:12]} 已經沒有它")
    if _by_module(name, lines):
        return Proof(PROVEN, "模組跑完 rc 0、skip 清單沒有它")
    if "::" not in name or not same_job:
        return Proof(UNPROVEN, "綠 log 沒有這支測試名" if lines else "綠 log 讀不到（過期）")
    return _by_pytest(path, func, source, lines)


def read_log(jobs: list[dict], run: Runner) -> list[str]:
    """幾支 job 的全 log 接起來；已過期的那支略過。"""
    out: list[str] = []
    for job in jobs[:MAX_LOGS]:
        try:
            out += log_lines(gh_read(
                ["gh", "api", f"{_REPO}/actions/jobs/{job.get('id')}/logs"], run, raw=True))
        except GhError as exc:
            if "HTTP 410" not in exc.err and "HTTP 404" not in exc.err:
                raise
    return out


def check(names: tuple[str, ...], red_sha: str, green_sha: str, jobs: list[dict], *,
          run: Runner, same_job: bool = True) -> Proof:
    """整組測試：有一支不見或被略過就是它；全部 `proven` 才是 `proven`。沒有測試名回空字串。"""
    if not names:
        return Proof("")
    lines = read_log(jobs, run)
    worst = Proof(PROVEN)
    for name in names[:MAX_TESTS]:
        got = check_one(name, red_sha, green_sha, lines, same_job=same_job, run=run)
        if got.word in (GONE, SKIPPED):
            return Proof(got.word, f"{name}：{got.why}")
        if got.word == UNPROVEN and worst.word == PROVEN:
            worst = Proof(UNPROVEN, f"{name}：{got.why}")
        elif worst.word == PROVEN:
            worst = Proof(PROVEN, got.why)
    if len(names) > MAX_TESTS and worst.word == PROVEN:
        return Proof(UNPROVEN, f"共 {len(names)} 支測試，只驗了 {MAX_TESTS} 支")
    return worst


def _named_in(path: str, text: str) -> bool:
    """紅 log 有沒有提到這個檔：完整路徑，或夠獨特的檔名。"""
    name = path.rsplit("/", 1)[-1]
    if re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w-])", text):
        return True
    return ("." in name.strip(".") and name.lower() not in _COMMON_NAMES
            and bool(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text)))


def _declared(body: dict, issue: int, run: Runner) -> str:
    """紅到綠之間宣告 `CI-Fix: #<issue>`、而且不只改文件的提交；沒有回空字串。"""
    for row in body.get("commits") or []:
        said = {int(n) for n in FIX_TRAILER.findall(str(row["commit"]["message"]))}
        if issue and issue in said:
            files = gh_read(["gh", "api", f"{_REPO}/commits/{row['sha']}"], run).get("files") or []
            if any(not str(f.get("filename")).endswith(".md") for f in files):
                return str(row["sha"])
    return ""


def related(red_sha: str, green_sha: str, *, issue: int, workflow: str, log: str,
            run: Runner) -> Proof:
    """抽不到測試名的紅，同 job 之後綠了：中間的提交跟這個紅有沒有關係。"""
    body = gh_read(["gh", "api", f"{_REPO}/compare/{red_sha}...{green_sha}"], run)
    try:
        if fix := _declared(body, issue, run):
            return Proof(PROVEN, f"declared:{fix[:12]}")
        text = log.replace("\\", "/")
        for path in (str(f["filename"]) for f in body.get("files") or []):
            if path == workflow or _named_in(path, text):
                return Proof(PROVEN, f"touched:{path}")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ReadError(f"compare 回應缺欄位：{type(exc).__name__}") from exc
    return Proof(UNPROVEN, "紅 log 沒有測試名，紅到綠之間的提交沒有宣告修這一群，"
                           "也沒動到 log 提到的檔")
