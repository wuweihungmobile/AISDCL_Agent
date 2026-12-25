"""「原本失敗的那支測試，在這支綠 run 有列名、而且結果是通過」的證明（APD §21.12 十一；§9.13 (k)）。

WHY：job 綠不等於那支測試跑過——刪掉、略過、標成預期失敗、從指令排除，job 一樣會綠（QA S2 P1-5、
S9 P1-3）。所以只認一件事：綠 run 的 log 逐支寫出它通過；「模組跑完、skip 清單沒有它」這種推論不收。
- `proven`：有列名、結果是通過，而且沒有任何一行說它略過、預期失敗或失敗。
- `skipped`：有列名，但結果不是通過。
- `gone`：沒有列名，綠提交上也已經沒有它的定義。
- `unproven`：沒有列名，看不出來；附缺什麼。
看板的修復證明（`FixProof`）、`rooted` 判定、候選提交上的修紅驗證都走 `run_proof`，只收 `proven`。
抽不到測試名的紅（建置失敗、逾時）沒有測試可對：紅掉的步驟要在綠 job 裡成功，再加 `related`——紅到綠
之間有提交宣告修這一群並動到程式，或動到了紅 log 提到的檔、該 workflow 自己。兩者皆無＝不相干的提交
剛好綠，不算修好。讀不到 GitHub 一律 `ReadError`，不當成「看不出來」。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import cache

from lib.failure_patterns import extract_failed_tests, named_results, skip_reasons

from . import platforms, testnames
from .ghio import GhError, Runner, gh_read, log_lines
from .model import ReadError

PROVEN, UNPROVEN, GONE, SKIPPED = "proven", "unproven", "gone", "skipped"
_REPO = "repos/{owner}/{repo}"
#: 紅掉的 job（含同組分片）與同一支 run 的其他 job，各至多讀幾支 log。
MAX_LOGS = 12
_FINE = frozenset({"success", "skipped", "neutral"})
#: 跨 runner 分片在 job 名後面的片號；測試會換片，比對時看整組。
_SHARD = re.compile(r" \(\d+\)$")
#: 修紅的提交在訊息裡獨立一行的宣告。紅的 job（或步驟）改了名時接在同一行：
#: `CI-Fix: #7 舊名 => 新名`；搬到別支 workflow 寫 `舊名 => 檔名.yml:新名`。
FIX_TRAILER = re.compile(
    r"^CI-Fix:[ \t]*#(\d+)(?:[ \t]+(\S.*?)[ \t]+=>[ \t]+(\S.*?))?[ \t]*$",
    re.MULTILINE | re.IGNORECASE)
#: 到處都有、認不出是哪一個檔的檔名。
_COMMON_NAMES = frozenset({"readme.md", "claude.md", "__init__.py", "conftest.py", "index.ts"})


@dataclass(frozen=True)
class Proof:
    word: str
    why: str = ""
    #: 缺哪一種（`exits` 依它給出路）：jobs｜no-job｜steps｜folded｜home｜其餘同 `word`
    kind: str = ""
    mute: bool = False   # 這支綠 run 完全沒有逐支列名（跑測工具還不會印、或 log 過期）
    #: 找不到的是哪幾支 job 或步驟（提示照它逐個印）；略過的則是標籤說它屬於哪些平台
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Want:
    """一筆（或一群同 workflow 的）紅要證明什麼。`jobs` 空＝一支 job 都沒起來（workflow 啟動失敗）。
    `was`＝去讀紅的那支 run 的全部 job（有人宣告改名時才讀）。"""
    red_sha: str
    jobs: frozenset[str] = frozenset()
    tests: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    was: Callable[[], list[dict]] | None = field(default=None, compare=False)
    #: 有沒有測試名可逐支對（`tests` 空、但由呼叫端另外對的也算）。
    named: bool = False
    #: 紅的那支 workflow 檔路徑（整檔載入失敗時比它紅掉的步驟指令）。
    flow: str = ""


# ---------------------------------------------------------------- 修紅宣告
def declared(text: str) -> dict[int, dict[str, str]]:
    """提交訊息裡的 `CI-Fix`：`{缺陷群編號: {舊名: 新名}}`（沒有改名就是空字典）。"""
    out: dict[int, dict[str, str]] = {}
    for number, old, new in FIX_TRAILER.findall(text):
        out.setdefault(int(number), {}).update({old: new} if old else {})
    return out


# ---------------------------------------------------------------- 測試列名
def _said(name: str, listed: dict[str, set[str]]) -> set[str]:
    """log 說這支測試怎麼了；沒有列名回空集合。"""
    if unit := testnames.unit(name):
        words = set().union(listed.get(name, set()),
                            *(w for n, w in listed.items() if n.startswith(unit)))
        return words - {"SKIPPED"} if "PASSED" in words else words
    if "[" in name and not name.endswith("]"):  # 舊程式在參數的空白處截斷過：同開頭的每一支都算
        return set().union(*(w for n, w in listed.items() if n.startswith(name)))
    if name in listed:
        return listed[name]
    parents = [name.rsplit(".", k)[0] for k in (1, 2)] if "::" not in name else []
    return set().union(*(listed.get(p, set()) - {"PASSED"} for p in parents))  # 整類、整個模組略過


def _judge(name: str, listed: dict[str, set[str]], red_sha: str, green_sha: str, *,
           same_job: bool, run: Runner | None) -> Proof:
    words = _said(name, listed)
    if words == {"PASSED"}:
        return Proof(PROVEN, "log 列名通過")
    mute = not any("PASSED" in w for w in listed.values())
    if words:
        return Proof(SKIPPED, f"綠 log 說它是 {'／'.join(sorted(words))}，不是通過", SKIPPED)
    if run is not None and (path := testnames.deleted(name, red_sha, green_sha, run)):
        return Proof(GONE, f"{path} 在 {green_sha[:12]} 已經沒有它", GONE, mute)
    where = "原本跑它的 job" if same_job else "那支 run"
    return Proof(UNPROVEN, f"{where}的 log {'沒有逐支列出測試' if mute else '沒有列出它'}",
                 UNPROVEN, mute)


#: 整檔載入失敗、又不能自動放行時附上。
_LOAD_HINT = ("（整檔載入失敗：同名同平台 job 的同一步驟指令沒改且看得到 pytest、又成功才算；"
              "否則要同平台逐支列出它的綠）")


def check_one(name: str, red_sha: str, green_sha: str, lines: list[str], *, same_job: bool = True,
              run: Runner) -> Proof:
    """一支測試在一份綠 log 裡的結果。`same_job`＝這份 log 出自原本會跑它的 job（只影響說明）。"""
    return _judge(name, named_results(lines), red_sha, green_sha, same_job=same_job, run=run)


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


def root_suite(name: str) -> bool:
    """`tools/tests` 的 unittest 名：只有根層跑測工具會印，在哪支 job 看到都是同一套測試。"""
    return bool(testnames.PLACEHOLDER.match(name)) or (
        name.startswith("test_") and "::" not in name and not name.endswith(".py"))


def _read(names: tuple[str, ...], jobs: list[dict], needed: Iterable[str], run: Runner,
          reds: set[str] = frozenset()
          ) -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
    """`(列名結果, 略過理由, 合併行位置)`。先讀 `needed` 那幾支 job（同組分片一起讀）；根層 unittest
    在那裡看不到時，才往同一支 run 的其他 job 找，而且只找紅掉的那些平台。"""
    groups = {shard_family(n) for n in needed}
    first = [j for j in jobs if not groups or shard_family(str(j.get("name"))) in groups]
    lines = read_log(first, run)
    if any(root_suite(n) and not _said(n, named_results(lines)) for n in names):
        lines += read_log([j for j in on(jobs, reds) if j not in first], run)
    return (named_results(lines), *skip_reasons(lines))


def _why_skipped(name: str, skips: dict[str, set[str]]) -> set[str]:
    """log 給的略過理由：這支測試自己的、它整個檔的、它整類或整個模組的。"""
    if unit := testnames.unit(name):
        keys = [k for k in skips if k == name or k.startswith(unit)]
    elif "[" in name and not name.endswith("]"):
        keys = [k for k in skips if k.startswith(name)]
    else:
        whole = ([name.split("::")[0]] if "::" in name
                 else [name.rsplit(".", k)[0] for k in (1, 2)])
        keys = [name, *whole]
    return set().union(*(skips.get(k, set()) for k in keys))


def _maybe_skipped(name: str, folded: set[str]) -> bool:
    """舊格式的合併行有沒有可能就是這支：位置是它的檔，或是看不出屬於哪個測試檔的地方（共用輔助檔、
    pytest 自己的檔、沒寫位置）。只套單支 pytest 名；整檔名照原本的規則。"""
    if "::" not in name:
        return False
    mine = name.split("::")[0]
    return any(at == mine or not re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", at)
               for at in folded)


def _unproven_skip(name: str, got: Proof, skips: dict[str, set[str]],
                   folded: set[str]) -> Proof:
    """沒列名通過的那支，是不是被略過了（`names`＝標籤說它屬於哪些平台）。"""
    if why := _why_skipped(name, skips):
        said = "／".join(sorted(why - {""}))
        said = f"（理由：{said}）" if said else ""
        return Proof(SKIPPED, f"{name}：綠 log 說它 SKIPPED，不是通過{said}", SKIPPED,
                     names=tuple(sorted(platforms.home_of(why))))
    if got.word == UNPROVEN and _maybe_skipped(name, folded):
        return replace(got, kind="folded",
                       why=f"{got.why}；同一份 log 有合併格式的略過行，看不出是不是它")
    return got


def _silent(name: str, listed: dict[str, set[str]], skips: dict[str, set[str]],
            folded: set[str]) -> bool:
    """整個檔起不來的紅名，而綠 log 對那個檔一個字都沒說（沒列名、沒略過、沒有看不出的合併行）。"""
    return (name.endswith(".py") and not _said(name, listed) and not _why_skipped(name, skips)
            and all(at != name and re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", at)
                    for at in folded))


def _loader(want: Want, red: list[dict], jobs: list[dict], green_sha: str,
            run: Runner) -> Callable[[str], bool]:
    """整個檔載入失敗、同 job 沒列名它時算不算修好：pytest 只要有一個檔載入失敗整個指令就失敗，所以
    要紅掉的步驟在同名同平台的 job 成功、而且那個步驟的指令沒改又看得到 `pytest`。檔刪了也算修好，由
    `check` 說它少了哪些測試。紅 log 與 workflow 檔一次判決只看一遍，不跟著檔數長。"""
    @cache
    def reds() -> list[tuple[list[str], bool]]:
        """每支紅掉的 job：`(它說哪些測試紅了, 紅掉的步驟是不是原樣再跑且成功)`。"""
        out = []
        for job in red:
            family, system = shard_family(str(job.get("name"))), platforms.system_of(job)
            if family not in {shard_family(n) for n in want.jobs} or job.get("conclusion") in _FINE:
                continue
            steps = {str(s.get("name")) for s in job.get("steps") or []
                     if s.get("conclusion") in ("failure", "timed_out")}
            done = {str(s.get("name")) for j in jobs if j.get("conclusion") == "success"
                    and platforms.system_of(j) == system
                    and shard_family(str(j.get("name"))) == family
                    for s in j.get("steps") or [] if s.get("conclusion") == "success"}
            names = extract_failed_tests("\n".join(read_log([job], run)), job_log=True)
            out.append((names, bool(system and steps) and steps <= done and all(
                testnames.same_pytest_step(want.flow, s, want.red_sha, green_sha, run)
                for s in steps)))
        return out

    def loaded(name: str) -> bool:
        hit = [good for names, good in reds() if name in names] if want.flow else []
        return bool(hit) and all(hit)

    return loaded


def check(names: tuple[str, ...], red_sha: str, green_sha: str, jobs: list[dict], *, run: Runner,
          same_job: bool = True, needed: Iterable[str] = (),
          reds: set[str] = frozenset(), judged: bool = False,
          loaded: Callable[[str], bool] | None = None) -> Proof:
    """整組測試：每一支都列名通過才是 `proven`。沒有測試名回空字串。`needed`＝原本紅掉的 job 名。
    沒過的全都是標了平台標籤的略過，`names` 才回那些平台。載入失敗的檔修到變少（`lost`）排在最後：
    回它就代表別的都過了，候選關才敢放行。"""
    if not names:
        return Proof("")
    listed, skips, folded = _read(names, jobs, needed, run, reds)
    unlisted = [n for n in names if not _said(n, listed)]
    bad: list[Proof] = []
    fine: list[str] = []
    for name in sorted(names, key=lambda n: n in unlisted):  # 列名說沒過的先講，再講沒列名的
        look = run if name in unlisted[:testnames.MAX_SOURCES] else None
        got = _judge(name, listed, red_sha, green_sha, same_job=same_job, run=look)
        if got.word in (UNPROVEN, GONE) and loaded and _silent(name, listed, skips, folded):
            got = Proof(PROVEN) if loaded(name) else replace(got, why=got.why + _LOAD_HINT)
        elif got.word == GONE and testnames.PLACEHOLDER.match(name):  # 整個模組刪掉＝它的測試全少了
            got = Proof(PROVEN)
        if got.word == PROVEN:
            fine.append(name)
        else:
            bad.append(_unproven_skip(name, replace(got, why=f"{name}：{got.why}"), skips, folded))
    if bad:
        homes = set(bad[0].names).intersection(*(b.names for b in bad[1:]))
        return replace(bad[0], names=tuple(sorted(homes)))
    if not judged and (fewer := testnames.fewer(fine, red_sha, green_sha, run, listed)):
        return _fewer(fewer)
    return Proof(PROVEN, f"{len(names)} 支原失敗測試逐支列名通過")


def _fewer(fewer: dict[str, list[str]]) -> Proof:
    """別的都過了，只剩修好後會跑的測試變少（`{紅名: 少掉的}`）。"""
    said = [f"{name}：修好之後會跑的測試少了 {'、'.join(x[:10])}" for name, x in fewer.items()]
    more = f"；另有 {len(said) - 3} 個檔也是" if said[3:] else ""
    names = [x for gone in fewer.values() for x in gone]
    return Proof(UNPROVEN, "；".join(said[:3]) + more, "lost", names=tuple(names[:20]))


def systems_of(jobs: list[dict], needed: Iterable[str]) -> set[str]:
    """`needed` 那幾支 job（同組分片一起算）跑在哪些平台。"""
    groups = {shard_family(n) for n in needed}
    return {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name"))) in groups}


def on(jobs: list[dict], systems: set[str]) -> list[dict]:
    """跑在 `systems` 的 job。兩邊任一看不出平台（缺 `labels`）就照舊全算；真 GitHub 一定有。"""
    if not systems or "" in systems:
        return list(jobs)
    return [j for j in jobs if platforms.system_of(j) in ("", *systems)]


def _by_platform(names: tuple[str, ...], red: list[dict], needed: Iterable[str],
                 run: Runner) -> dict[str, tuple[str, ...]]:
    """`{平台: 在那個平台紅的測試}`。只紅在一個平台就是全部；紅在好幾個平台才去讀紅 log 分家，紅 log
    裡找不到的名字（過期、宣告的替代測試）每個平台都要。"""
    groups = {shard_family(n) for n in needed}
    mine = [j for j in red if shard_family(str(j.get("name"))) in groups
            and j.get("conclusion") not in _FINE]
    systems = {platforms.system_of(j) for j in mine} - {""}
    if len(systems) < 2:
        return {s: names for s in systems} or {"": names}
    said = {s: set(extract_failed_tests("\n".join(read_log(on(mine, {s}), run)), job_log=True))
            for s in systems}
    lost = set(names) - set().union(*said.values())
    return {s: tuple(n for n in names if n in said[s] | lost) for s in sorted(systems)}


def check_each(names: tuple[str, ...], red_sha: str, green_sha: str, jobs: list[dict],
               red: list[dict], *, run: Runner, needed: Iterable[str], same_job: bool = True,
               **how: object) -> Proof:
    """`check`，但在哪個平台紅就要那個平台的 job 列名通過（S27c 規則一）。"""
    got = fewer = Proof("")
    for system, mine in _by_platform(names, red, needed, run).items():
        if not mine:
            continue
        got = check(mine, red_sha, green_sha, on(jobs, {system}), run=run, same_job=same_job,
                    needed=needed if same_job else (), reds={system} if system else set(), **how)
        if got.kind == "lost":  # 別的平台也要過，才輪得到說「只剩變少」
            fewer = got
        elif got.word != PROVEN:
            return got
    if fewer.kind:
        return fewer
    return got if len(names) < 2 or got.word != PROVEN else Proof(
        PROVEN, f"{len(names)} 支原失敗測試逐支列名通過")


def moved_system(needed: dict[str, str], red: list[dict], jobs: list[dict]) -> list[str]:
    """同名（或宣告改名）的 job 換了平台的那幾支。`needed`＝`{現在的名字: 紅的那次的名字}`。"""
    out = []
    for now, then in needed.items():
        was = {platforms.system_of(j) for j in red if shard_family(str(j.get("name")))
               == shard_family(then) and j.get("conclusion") not in _FINE} - {""}
        got = {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name")))
               == shard_family(now) and j.get("conclusion") == "success"}
        if was and got and "" not in got and not was <= got:
            out.append(now)
    return sorted(out)


def _same_system(then: str, now: str, red: list[dict], jobs: list[dict]) -> bool:
    """兩支 job 都認得出平台，而且紅的平台現在那支都有跑（缺 `labels` 不算認得出）。"""
    was = {platforms.system_of(j) for j in red if shard_family(str(j.get("name")))
           == shard_family(then) and j.get("conclusion") not in _FINE}
    got = {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name")))
           == shard_family(now) and j.get("conclusion") == "success"}
    return bool(was) and "" not in was | got and was <= got


def belongs_elsewhere(homes: Iterable[str], reds: set[str]) -> bool:
    """標籤說的平台不含任何一個紅掉的平台，而且紅掉的平台都認得出。"""
    return bool(homes) and bool(reds) and reds <= platforms.KNOWN and not reds & set(homes)


def told_proof(names: tuple[str, ...], red_sha: str, green_sha: str, own: list[dict],
               theirs: list[dict], *, needed: Iterable[str], reds: set[str],
               red: list[dict], run: Runner, judged: bool = False) -> tuple[Proof, set[str]]:
    """人指了別支綠 run（`theirs`）時：原本跑它的 job（`own`）逐支列名通過就算數；沒列名的只在
    `theirs` 裡紅掉那個平台的 job 找。`own` 自己說略過的，只有「標籤說它屬於別的平台，而且那個平台的
    job 逐支列名通過」才收。回 `(判決, 憑哪些平台作證)`。`red`＝紅的那次的 job。"""
    listed, skips, folded = _read(names, own, needed, run, reds)
    plain, homes = [], set()
    for name in names:
        words = _said(name, listed)
        why = _why_skipped(name, skips)
        if words == {"PASSED"}:
            continue
        if words - {"PASSED", "SKIPPED"}:
            return Proof(SKIPPED, f"{name}：原本跑它的 job 說它是 {'／'.join(sorted(words))}，"
                                  "不是通過", SKIPPED), set()
        elif why or words:
            home = platforms.home_of(why)
            if not belongs_elsewhere(home, reds):
                return Proof(SKIPPED, f"{name}：原本跑它的 job 說它 SKIPPED，理由沒有說它只屬於"
                                      f" {platforms.named(reds)} 以外的平台", SKIPPED), set()
            for system in sorted(home):
                there = [j for j in theirs if platforms.system_of(j) == system]
                got = check((name,), red_sha, green_sha, there, run=run, same_job=False,
                            judged=judged)
                if got.word == PROVEN:
                    homes.add(system)
                    break
            else:
                where = platforms.named(home)
                return Proof(UNPROVEN, f"{name}：略過理由說它只屬於 {where}，而指的那支 run 沒有 "
                                       f"{where} 的 job 逐支列出它通過",
                             "home", names=tuple(sorted(home))), set()
        elif _maybe_skipped(name, folded):
            return Proof(UNPROVEN, f"{name}：原本跑它的 job 有合併格式的略過行，看不出是不是它",
                         "folded"), set()
        else:
            plain.append(name)
    if not plain:
        return Proof(PROVEN), homes
    got = check_each(tuple(plain), red_sha, green_sha, on(theirs, reds), red, run=run,
                     needed=needed, same_job=False, judged=judged)
    if got.word != PROVEN:
        where = platforms.named(reds - {""})
        got = replace(got, kind="platform", names=tuple(sorted(reds - {""})), why=(
            f"{got.why}；在哪個平台紅就要那個平台的綠（{where}）"))
    return got, homes


# ---------------------------------------------------------------- 一支綠 run 夠不夠
def shard_family(name: str) -> str:
    """去掉片號的 job 名（`… (3)` → `…`）。"""
    return _SHARD.sub("", name)


def uncovered(needed: Iterable[str], jobs: list[dict]) -> list[str]:
    """`needed` 裡還沒有綠的 job 名。同組分片（GitHub 也會把長名截成一樣）要整組都綠才算。"""
    green: dict[str, bool] = {}
    for job in jobs:
        if job.get("conclusion") not in ("skipped", "neutral"):
            group = shard_family(str(job.get("name")))
            green[group] = green.get(group, True) and job.get("conclusion") == "success"
    return sorted(n for n in needed if not green.get(shard_family(n)))


def _impostors(want: Want, moves: dict[str, str], run: Runner,
               jobs: Iterable[dict] = ()) -> set[str]:
    """宣告的新名在紅的那次就已經有了＝不是改名，是拿本來就綠的 job（或步驟）頂替。回這些宣告的舊
    名。例外：有測試名可逐支對、而且新 job 與紅的 job 同平台（併進既有的 job），由列名通過決定。"""
    red = want.was() if moves and want.was else []
    mine = {shard_family(n) for n in want.jobs}
    there = {shard_family(str(j.get("name"))) for j in red} | {
        str(s.get("name")) for j in red if shard_family(str(j.get("name"))) in mine
        for s in j.get("steps") or []}
    out = set()
    for old, new in moves.items():
        file, cross, job = new.partition(".yml:")
        if (want.named or want.tests) and old in want.jobs and _same_system(
                old, job if cross else new, red, list(jobs)):
            continue
        if cross:
            text = testnames.source(f".github/workflows/{file}.yml", want.red_sha, run) or ""
            if re.search(rf"^\s*(?:name:\s*)?['\"]?{re.escape(job)}['\"]?:?\s*$", text, re.M):
                out.add(old)
        elif shard_family(new) in there:
            out.add(old)
    return out


def _renamed(names: Iterable[str], moves: dict[str, str], still: set[str],
             fake: set[str]) -> tuple[set[str], str]:
    """把宣告改了名的換成新名：`(要對的名字, 不算數的宣告)`。舊名還在就不是改名，照舊名要求（搬到別
    支 workflow 的不看這條）；`fake` 見 `_impostors`。只記一筆說明，免得寫錯的連累後面對的。"""
    out, odd = set(), []
    for name in names:
        new = moves.get(name) or moves.get(shard_family(name))
        if new and ((name in still and ".yml:" not in new) or {name, shard_family(name)} & fake):
            odd.append(name)
            new = ""
        out.add(new.rpartition(".yml:")[2] if new else name)
    return out, (f"（宣告「{'、'.join(sorted(odd))}」改名，但它還在、或新名在紅的那次就有了，不算）"
                 if odd else "")


def run_proof(want: Want, jobs: list[dict], green_sha: str, *, run: Runner,
              moves: dict[str, str] | None = None, judged: bool = False) -> Proof:
    """這支 run（`jobs`＝它的全部 job）證不證明得了 `want`：紅掉的 job 全綠，原失敗測試逐支列名通
    過；沒有測試名的，紅掉的步驟要成功，並回 `word` 空字串（提交有沒有關係由呼叫端看 `related`）。
    `moves`＝`CI-Fix` 宣告的改名（job 或步驟）。`judged`＝有人下判定：修好後測試變少不擋。"""
    good, moves = [j for j in jobs if j.get("conclusion") == "success"], moves or {}
    if not want.jobs:
        whole = good and all(j.get("conclusion") in _FINE for j in jobs)
        return Proof("" if whole else UNPROVEN, "" if whole else "整支 workflow 還沒有全綠", "jobs")
    there, fake = {str(j.get("name")) for j in jobs}, _impostors(want, moves, run, jobs)
    needed, odd = _renamed(want.jobs, moves, there, fake)
    if short := uncovered(needed, jobs):
        groups = {shard_family(n) for n in there}
        lost = [n for n in short if shard_family(n) not in groups]
        why = f"沒有「{'、'.join(lost)}」這支 job" if lost else f"還沒有綠的：{'、'.join(short)}"
        return Proof(UNPROVEN, why + odd, "no-job" if lost else "jobs", names=tuple(lost))
    red = want.was() if want.was else []
    then = {n: n for n in want.jobs} | {
        new.rpartition(".yml:")[2]: old for old, new in moves.items() if old in want.jobs}
    if changed := moved_system({n: then.get(n, n) for n in needed}, red, jobs):
        was = platforms.named(systems_of(red, want.jobs) - {""})
        return Proof(UNPROVEN, f"「{'、'.join(changed)}」換了平台，原本紅在 {was}；在哪個平台紅就要"
                               f"那個平台的綠{odd}", "system", names=tuple(changed))
    if want.tests:
        got = check_each(
            want.tests, want.red_sha, green_sha, good, red, run=run, needed=needed, judged=judged,
            loaded=_loader(want, red, good, green_sha, run))
        if got.kind != SKIPPED or not got.names or not want.was:
            return got
        if not belongs_elsewhere(got.names, systems_of(red, want.jobs)):
            return replace(got, names=())
        where = platforms.named(got.names)
        return replace(got, kind="home", why=f"{got.why}；它只屬於 {where}，要那個平台的綠作證")
    groups = {shard_family(n) for n in needed}
    done = {str(s.get("name")) for j in good if shard_family(str(j.get("name"))) in groups
            for s in j.get("steps") or [] if s.get("conclusion") == "success"}
    steps, odd = _renamed(want.steps, moves, done, fake)
    if missing := sorted(steps - done):
        lost = "、".join(missing)
        return Proof(UNPROVEN, f"當時失敗的步驟「{lost}」沒有在綠 job 裡成功{odd}", "steps",
                     names=tuple(missing))
    return Proof("")


# ---------------------------------------------------------------- 沒有測試名的紅
def _named_in(path: str, text: str) -> bool:
    """紅 log 有沒有提到這個檔：完整路徑、夠獨特的檔名，或測試模組名（`test_x.類別`）。"""
    name = path.rsplit("/", 1)[-1]
    if re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w-])", text):
        return True
    if name.startswith("test_") and name.endswith(".py"):
        return bool(re.search(rf"(?<![\w-]){re.escape(name[:-3])}(?=\.\w|\b(?!-))", text))
    return ("." in name.strip(".") and name.lower() not in _COMMON_NAMES
            and bool(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text)))


def relevant(files: Iterable[str], log: str) -> bool:
    """這個提交夠不夠格說「修了這個紅」：動到 `.md` 以外的檔，或紅 log 點名的那份文件。"""
    text = log.replace("\\", "/")
    return any(not f.endswith(".md") or _named_in(f, text) for f in files)


def files_of(sha: str, run: Runner) -> list[str]:
    body = gh_read(["gh", "api", f"{_REPO}/commits/{sha}"], run)
    rows = body.get("files") if isinstance(body, dict) else None
    return [str(f.get("filename")) for f in rows or [] if isinstance(f, dict)]


def between(red_sha: str, green_sha: str, run: Runner) -> tuple[list[tuple[str, str]], list[str]]:
    """紅到綠之間：`([(提交, 訊息)], 動到的檔)`。"""
    body = gh_read(["gh", "api", f"{_REPO}/compare/{red_sha}...{green_sha}"], run)
    try:
        return ([(str(r["sha"]), str(r["commit"]["message"])) for r in body.get("commits") or []],
                [str(f["filename"]) for f in body.get("files") or []])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ReadError(f"compare 回應缺欄位：{type(exc).__name__}") from exc


def moves_between(red_sha: str, green_sha: str, issue: int, run: Runner) -> dict[str, str]:
    """紅到綠之間為這一群宣告的改名。"""
    out: dict[str, str] = {}
    for _sha, message in between(red_sha, green_sha, run)[0]:
        out |= declared(message).get(issue, {})
    return out


def related(red_sha: str, green_sha: str, *, issue: int, workflow: str, log: str,
            run: Runner) -> Proof:
    """抽不到測試名的紅，同 job 之後綠了：中間的提交跟這個紅有沒有關係。"""
    commits, files = between(red_sha, green_sha, run)
    for sha, message in commits:
        if issue and issue in declared(message) and relevant(files_of(sha, run), log):
            return Proof(PROVEN, f"declared:{sha[:12]}")
    text = log.replace("\\", "/")
    for path in files:
        if path == workflow or _named_in(path, text):
            return Proof(PROVEN, f"touched:{path}")
    return Proof(UNPROVEN, "紅 log 沒有測試名，紅到綠之間的提交沒有宣告修這一群，"
                           "也沒動到 log 提到的檔", "unrelated")
