"""紅的測試名指的是什麼、原始碼與 workflow 前後兩版差在哪（APD §21.12 十一；§9.13 (k)）。

WHY：有些紅名是整個單位（檔、類別、模組）起不來，綠 log 永遠不會列出它；照一般測試名比對就永遠
結不了案，放寬成「job 綠就算」又會讓人把測試刪到剩一支。`proof` 靠這裡分辨兩者。
"""

from __future__ import annotations

import ast
import base64
import re
from collections.abc import Iterable

from .ghio import GhError, Runner, gh_read
from .model import ReadError

_REPO = "repos/{owner}/{repo}"
#: 測試名裡的路徑相對於哪個目錄（pytest 的 cwd）；unittest 名只在 `tools/tests`。
_PREFIXES = ("", "AutoClaude/", "AISDLC_SDD/", "AgentConsole/engine-bridge/")
_UNITTEST_DIR = "tools/tests/"
#: 佔位名：模組載入失敗、整片當掉（根層跑測工具）。
PLACEHOLDER = re.compile(r"^(?:shard_crash::|(?:\w+\.)*_FailedTest\.)([\w.]+)$")
#: Gradle 的假方法名：前面那一段（類別、巢狀類別、某支參數化方法）起不來、拆不掉時印的。
_GRADLE_BROKEN = re.compile(r"^(.+?)(\.| > )(?:executionError|initializationError)$")
#: Gradle 參數化方法本身的名字；log 只列它的每一組（`類別.方法(型別) > [1] 值`）。
_GRADLE_METHOD = re.compile(r"^[^:]+\([^()]*\)$")
#: 看得到動過哪些檔時，動過的至多讀幾個（一個檔讀紅綠兩版）；看不到時至多逐檔看幾個。
MAX_TOUCHED, MAX_SOURCES = 50, 3
#: compare 一次最多列這麼多個檔；列滿就當作沒列完。
_COMPARE_LIMIT = 300
#: 差異原文裡只動到匯入、註解、空行的一行。
_IMPORT_LINE = re.compile(r"[+-]\s*(?:#.*|(?:from\s+\S+\s+)?import\s[^;]*)?")
#: 掛在函式或類別上就代表它不算「會跑的測試」。
_NOT_RUN = frozenset({"skip", "skipif", "skipIf", "skipUnless", "xfail", "expectedFailure"})


def source(path: str, sha: str, run: Runner) -> str | None:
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


def _class_of(name: str) -> bool:
    """`檔::類別`（pytest 的類別層錯誤）：最後一段大寫開頭、不帶參數；測試函式以 `test` 開頭。"""
    return "::" in name and name.rsplit("::", 1)[-1][:1].isupper() and "[" not in name


def unit(name: str) -> str:
    """整個單位（檔、類別、模組、Gradle 的一支參數化方法）的名字 → 綠 run 裡屬於它的測試名怎麼開頭；
    一般測試名回空字串。WHY：綠 run 永遠不會列出這種名字，照一般測試名比對就永遠證明不了，那筆紅會鎖
    住推送三十天（S19 P1-1）；單位取大了（方法起不來卻看整個類別），那支標掉也自動結案（S32 P2-2）。
    """
    if hit := PLACEHOLDER.match(name):
        return hit.group(1) + "."
    if name.endswith(".py") or _class_of(name):  # pytest 收集錯誤只寫檔名（或檔名加類別）
        return name + "::"
    if hit := _GRADLE_BROKEN.match(name):
        return "".join(hit.groups())
    return f"{name} > " if _GRADLE_METHOD.match(name) else ""


def members(name: str, listed: Iterable[str]) -> list[str]:
    """`listed` 裡屬於這個單位的名字。Gradle 整支方法標略過時只印方法自己那一行，也算。"""
    start = unit(name)
    return [n for n in listed if n.startswith(start) or f"{n} > " == start]


def split(name: str) -> tuple[list[str], str]:
    """測試名 → `(可能的檔案路徑, 函式名)`；認不得的形狀回 `([], "")`。函式名空＝只看檔在不在。"""
    if hit := PLACEHOLDER.match(name):
        return [f"{_UNITTEST_DIR}{hit.group(1).split('.')[0]}.py"], ""
    if name.endswith(".py"):
        return [p + name for p in _PREFIXES], ""
    if "::" in name:
        path, *rest = name.split("::")
        return [p + path for p in _PREFIXES], rest[-1].split("[")[0]
    parts = name.split(".")
    if len(parts) >= 3 and parts[0].startswith("test_"):
        return [f"{_UNITTEST_DIR}{parts[0]}.py"], parts[-1]
    return [], ""


def _functions(text: str) -> set[str]:
    """檔裡定義的函式與類別名；語法錯誤回空。"""
    try:
        return {n.name for n in ast.walk(ast.parse(text))
                if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)}
    except (SyntaxError, ValueError):
        return set()


def deleted(name: str, red_sha: str, green_sha: str, run: Runner) -> str:
    """紅提交上找得到定義、綠提交上沒有了 ⇒ 回那個檔；否則空字串。"""
    paths, func = split(name)
    for path in paths:
        text = source(path, red_sha, run)
        if text is not None and (not func or func in _functions(text)):
            now = source(path, green_sha, run)
            return "" if now is not None and (not func or func in _functions(now)) else path
    return ""


def real_names(names: list[str], sha: str, run: Runner) -> list[str]:
    """剔掉不是這次真的跑過的名字：失敗訊息夾帶另一次跑測工具的明細（`test_sample.…`）、跑測工具自己
    當掉的 `shard_crash::run_parallel`。判準只有一個：紅提交上讀得到 `tools/tests`，而裡面沒有那個
    模組（檔或目錄都沒有）。pytest 與 Gradle 的名字、讀不出的一律留著——不能把真的失敗剔掉。"""
    out = []
    for name in names:
        if name.startswith("shard_crash::"):
            module = name.partition("::")[2].split(".")[0]
        elif (name.startswith("test_") and "::" not in name and not name.endswith(".py")
                and len(name.split(".")) >= 3):
            module = name.split(".")[0]
        else:
            module = ""
        if not module or _there(f"{_UNITTEST_DIR}{module}.py", sha, run) \
                or _there(f"{_UNITTEST_DIR}{module}", sha, run) \
                or not _there(_UNITTEST_DIR.rstrip("/"), sha, run):
            out.append(name)
    return out


def _there(path: str, sha: str, run: Runner) -> bool:
    """有沒有這個檔或目錄；讀得到東西但讀不懂（目錄回清單）當作有。"""
    try:
        return source(path, sha, run) is not None
    except ReadError:
        return True


# ---------------------------------------------------------------- 載入失敗的檔不能修到變少
#: 測試（`類別::函式`）→ 掛在它與外層上、決定它跑不跑的東西。
_Tests = dict[str, tuple[str, ...]]


def _marks(node: ast.AST) -> tuple[str, ...]:
    """掛在這一層的東西：裝飾器、`pytestmark`、包住定義的 `if`／`try`。"""
    if isinstance(node, ast.If | ast.Try):
        return ("try" if isinstance(node, ast.Try) else f"if {ast.unparse(node.test)}",)
    found = list(getattr(node, "decorator_list", ()))
    for line in node.body if isinstance(node, ast.Module | ast.ClassDef) else ():
        if isinstance(line, ast.Assign) and getattr(line.targets[0], "id", "") == "pytestmark":
            many = isinstance(line.value, ast.List | ast.Tuple)
            found += line.value.elts if many else [line.value]
    return tuple(map(ast.unparse, found))


def _off(mark: str) -> bool:
    """直接寫出來的略過或預期失敗（`pytest.mark.skipif(…)`、`skipUnless(…)`）。"""
    return re.match(r"[\w.]*", mark).group().rsplit(".", 1)[-1] in _NOT_RUN


def _walk(node: ast.AST, inside: str, over: tuple[str, ...], out: _Tests) -> None:
    for child in ast.iter_child_nodes(node):
        marks = (*over, *_marks(child))
        if isinstance(child, ast.ClassDef):
            _walk(child, f"{inside}{child.name}::", marks, out)
        elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            if child.name.startswith("test") and not any(map(_off, marks)):
                out[inside + child.name] = marks
        else:
            _walk(child, inside, marks, out)


def _by_lines(text: str) -> _Tests:
    """讀不成語法樹時逐行認 `class`／`def` 與它上面的裝飾器（`pytestmark`、`if` 看不到）。"""
    out: _Tests = {}
    marks: list[str] = []
    scopes: list[tuple[int, str, tuple[str, ...]]] = []  # (縮排, 類別名, 掛在它與外層上的裝飾器)
    for line in text.splitlines():
        body = line.strip()
        indent = len(line) - len(line.lstrip())
        hit = re.match(r"(class|def|async def)\s+(\w+)", body)
        if body.startswith("@"):
            marks.append(body[1:])
        elif marks and not hit:  # 裝飾器寫成好幾行
            marks[-1] += body
        elif hit or not body.startswith(("#", ")", "]", "}")) and body:
            scopes = [s for s in scopes if s[0] < indent]
        if hit:
            over, marks = (*(scopes[-1][2] if scopes else ()), *marks), []
            if hit.group(1) == "class":
                scopes.append((indent, hit.group(2), over))
            elif hit.group(2).startswith("test") and not any(map(_off, over)):
                out["".join(f"{s[1]}::" for s in scopes) + hit.group(2)] = over
    return out


def _running(then: str, now: str) -> tuple[_Tests, _Tests]:
    """紅、綠兩版各自「會跑的測試函式」；直接標了略過或預期失敗的不算。紅的那一版常常就是語法錯誤：
    任一版讀不成語法樹，兩版都逐行抽，字串裡的範例 `def test_…` 才不會只算到一邊（S32 a5：只補一個括
    號，卻被說少了 30 支從來沒有的測試）。"""
    red: _Tests = {}
    green: _Tests = {}
    try:
        for text, out in ((then, red), (now, green)):
            tree = ast.parse(text)
            _walk(tree, "", _marks(tree), out)
    except (SyntaxError, ValueError):
        return _by_lines(then), _by_lines(now)
    return red, green


def _heard(name: str, listed: dict[str, set[str]]) -> dict[str, set[str]]:
    """綠 log 對這個檔裡每一支說了什麼：`{類別::函式: {結果}}`，參數去掉；整類略過記在類別名下。"""
    hit = PLACEHOLDER.match(name)
    start = f"{hit.group(1).split('.')[0]}." if hit else f"{name.partition('::')[0]}::"
    out: dict[str, set[str]] = {}
    for full, words in listed.items():
        if full.startswith(start):
            test = full[len(start):].split("[")[0].replace(".", "::")
            out.setdefault(test, set()).update(words)
    return out


def _stopped(test: str, then: tuple[str, ...], now: tuple[str, ...] | None,
             heard: dict[str, set[str]]) -> bool:
    """紅的那一版會跑的這支，修好之後是不是不跑了。綠 log 說它通過就是還在跑；綠的那一版沒有它、或
    直接標了略過，就是不跑。別名裝飾器、`pytestmark` 看原始碼認不出是不是略過，要 log 說它沒通過、
    而且掛的東西前後不同才算（S32 P2-1）；前後一樣＝本來就略過。新包進 `if`／`try`、log 又列了同檔
    別支卻沒列它＝根本沒定義。"""
    words = set().union(*(w for x, w in heard.items() if test == x or test.startswith(f"{x}::")))
    if "PASSED" in words or now is None:
        return "PASSED" not in words
    wrapped = any(m.startswith(("if ", "try")) for m in set(now) - set(then))
    return now != then and bool(words or (heard and wrapped))


def _imports_only(row: dict) -> bool:
    """這個檔只改了匯入、註解、空行：定義與裝飾器一字沒動，讀了也一樣。"""
    diff = [x for x in str(row.get("patch") or "").splitlines() if x.startswith(("+", "-"))]
    return row.get("status") == "modified" and bool(diff) and all(map(_IMPORT_LINE.fullmatch, diff))


def _touched(red_sha: str, green_sha: str, run: Runner) -> frozenset[str] | None:
    """紅到綠之間動過、所以可能少測試的檔（改名的新舊路徑都算）。看不全回 None：清單列滿，或綠的不是
    紅的後代（那時 compare 只列分岔之後綠那邊動的）。"""
    try:
        body = gh_read(["gh", "api", f"{_REPO}/compare/{red_sha}...{green_sha}"], run)
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return None
        raise
    rows = body.get("files") if isinstance(body, dict) else None
    if (not isinstance(rows, list) or len(rows) >= _COMPARE_LIMIT
            or body.get("status") not in ("ahead", "identical")):
        return None
    return frozenset(str(path) for row in rows if not _imports_only(row)
                     for path in (row.get("filename"), row.get("previous_filename")) if path)


def _whole(name: str) -> tuple[list[str], str] | None:
    """整個檔（模組、類別）起不來的紅名 → `(可能的路徑, 只看哪個類別底下)`；別種名字回 None。"""
    if name.endswith(".py") or PLACEHOLDER.match(name):
        return split(name)[0], ""
    path, _sep, cls = name.partition("::")
    return ([p + path for p in _PREFIXES], cls + "::") if _class_of(name) else None


def _dropped(path: str, inside: str, red_sha: str, green_sha: str, run: Runner,
             heard: dict[str, set[str]]) -> set[str] | None:
    """這個檔修好之後不再跑的測試；整個檔不見了就是全部（抽不到名字就寫那個檔）。紅的那一版沒有它回
    None。"""
    if (then := source(path, red_sha, run)) is None:
        return None
    now = source(path, green_sha, run)
    red, green = _running(then, now or "")
    gone = {test for test, marks in red.items()
            if test.startswith(inside) and _stopped(test, marks, green.get(test), heard)}
    return gone or ({path} if now is None else set())


def fewer(names: Iterable[str], red_sha: str, green_sha: str, run: Runner,
          listed: dict[str, set[str]] | None = None) -> dict[str, list[str]]:
    """整個檔（模組、類別）載入失敗的紅名 → 修好之後不再跑的測試函式；沒少的不在裡面。先問一次動過哪
    些檔，沒動過的不可能少、不讀：共用模組壞掉時幾百個檔同時紅，逐檔讀會燒光取證預算，修好了也永遠結不
    了案（S32 P1-2）。看不完的寫「看不出有沒有少」，要有人看過，不當成沒少。`listed`＝綠 log 的逐支
    結果；沒給就只比原始碼。"""
    whole = {n: at for n in names if (at := _whole(n))}
    files = _touched(red_sha, green_sha, run) if whole else None
    left = MAX_SOURCES if files is None else MAX_TOUCHED
    out: dict[str, list[str]] = {}
    for name, (paths, inside) in whole.items():
        if files is not None:  # 跑測的目錄不在 `_PREFIXES` 時，比路徑結尾
            tail = "/" + re.sub(r"^(?:\.\.?/)+", "", paths[0])
            paths = [p for p in paths if p in files] or sorted(
                f for f in files if f"/{f}".endswith(tail))
        if not paths:
            continue
        left -= 1
        if left < 0:
            out[name] = [f"{name}（檔太多沒逐檔看，看不出有沒有少）"]
            continue
        heard = _heard(name, listed or {})
        got = [_dropped(path, inside, red_sha, green_sha, run, heard) for path in paths]
        gone = set().union(*(g for g in got if g))
        if files is None and all(g is None for g in got):
            gone = {f"{name}（找不到紅的那一版，看不出有沒有少）"}
        if gone:
            out[name] = sorted(gone)
    return out


def lost(name: str, red_sha: str, green_sha: str, run: Runner) -> list[str]:
    """`fewer`，只問一個名字。"""
    return fewer([name], red_sha, green_sha, run).get(name, [])


# ---------------------------------------------------------------- 紅掉的步驟指令有沒有改
def _step_blocks(text: str, step: str) -> list[list[str]]:
    """workflow 裡叫 `step` 的步驟（沒取名的叫 `Run <指令首行>`）各自的整段文字，去掉註解與空行。"""
    lines = [x.rstrip() for x in text.splitlines()
             if x.strip() and not x.lstrip().startswith("#")]
    out, n = [], 0
    while n < len(lines):
        head = re.match(r"(\s*)- (?=[\w-]+:)", lines[n])
        n += 1
        if not head:
            continue
        indent = len(head.group(1))
        block = [lines[n - 1]]
        while n < len(lines) and len(lines[n]) - len(lines[n].lstrip()) > indent:
            block.append(lines[n])
            n += 1
        keys = [block[0][indent + 2:]] + [x[indent + 2:] for x in block[1:]]
        name = next((k[5:].strip().strip("'\"") for k in keys if k.startswith("name:")), "")
        if not name:
            said = _run_of(block)
            name = f"Run {said[0].strip()}" if said else ""
        if name == step:
            out.append(block)
    return out


def _run_of(block: list[str]) -> list[str]:
    """步驟裡 `run:` 的內容行。"""
    for n, line in enumerate(block):
        hit = re.match(r"(\s*(?:- )?)run:\s*(.*)$", line)
        if not hit:
            continue
        first = hit.group(2)
        out = [] if first[:1] in ("|", ">", "") else [first]
        for more in block[n + 1:]:
            if len(more) - len(more.lstrip()) <= len(hit.group(1)):
                break
            out.append(more)
        return out
    return []


def same_pytest_step(flow: str, step: str, red_sha: str, green_sha: str, run: Runner) -> bool:
    """那個步驟在紅、綠兩版 workflow 一字不差，而且指令裡直接看得到 `pytest`。"""
    then, now = source(flow, red_sha, run), source(flow, green_sha, run)
    if then is None or now is None:
        return False
    red, green = _step_blocks(then, step), _step_blocks(now, step)
    return bool(red) and red == green and all(
        "pytest" in "\n".join(_run_of(block)) for block in red)
