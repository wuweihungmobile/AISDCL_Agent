"""`rooted` 判定要驗的事：修復提交、同 job 綠、原失敗測試逐支列名通過（APD §21.12 十一；§9.13
(k)）。

`--proof` 的寫法：
`<修復提交> [run=<綠 run>] [test=[<舊> => ]<替代測試>] [job=<舊> => <新>] [step=<步驟>[ => <新>]]`。
- 修復提交要在 main 上、紅的提交不含它，而且動到 `.md` 以外的檔（或紅 log 點名的那份文件）。
- `run=`：同 job 的綠 log 看不到測試名時，改指一支看得到的 main 綠 run（任何 workflow）。同一支
  workflow 的紅 job 分在推送與夜間兩種 run 才跑得到時，用逗號指多支，合起來要蓋住全部紅 job。
- `test=`：原測試已改名或拆掉時指替代測試；它的檔案必須在修復提交裡被改到。群裡還有別的測試時寫
  `<舊> => <新>`（可寫多次），只換那一支（舊名要是這群的原失敗測試），其餘照原名、照紅的提交逐支驗。
- `job=`：紅的 job 改了名、或搬到別支 workflow（`<舊> => <檔名>.yml:<新>`）。
- `step=`：紅的 log 抽不到測試名時，指明當時失敗的是哪個步驟（名稱可含空白）；程式驗它是看板記下的
  失敗步驟、而且在綠 job 裡成功。步驟改了名就寫 `<舊> => <新>`；搬進後來才有的 job（拆成分片）也認。
驗過的紀錄由 `verdicts` 寫進看板分支；Issue 內文第二行只是給人看的。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from . import exits, lastrun, platforms, population, proof, testnames
from .evidence import GUARD_JOB, GUARD_WORKFLOW, MAX_GREEN_CHECKS, PROOF_EVENTS, REPO, jobs_of
from .ghio import Runner, gh_read, parse_ts
from .model import Item, ReadError, RunFact

_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
_ROOTED = re.compile(r"\A[^\n]*\n<!-- ci-rooted:([0-9a-f]{40}) (\S+)(?: (\S+))? -->")
#: 值到下一個鍵或結尾為止，可含空白（job、步驟名）。
_KEY = re.compile(r"(?:^|\s)(run|test|job|step)=")
WAY_OUT = ("；出路：`run=<列得出這些測試通過的 main 綠 run>`、`test=<修復提交裡的替代測試>`，"
           "或以 `CI-Fix: #<Issue>` 的提交讓同 job 在 main 真的轉綠（看板自動結案，不必判定）")
#: 原本跑它的 job 略過了（或看不出有沒有）時的出路：別支綠 run 不能單獨作證。
SKIP_WAY_OUT = ("；出路：修好它讓同 job 真的跑過；已改寫成別支就加 `test=<修復提交裡的替代測試>`；"
                "它本來就只屬於別的平台，就在略過理由最前面標 [WINDOWS-NATIVE-ONLY]／"
                "[MAC-NATIVE-ONLY]／[POSIX-NATIVE-ONLY]，再指那個平台逐支列出它通過的 main 綠 run")


def rooted_record(body: object) -> tuple[str, datetime, str] | None:
    """Issue 內文第二行的 `(修復提交, 判定時刻, 測試證據)`。只有舊程式收下、看板還沒有紀錄的判定才拿
    它當線索重驗（`groups`）；它本身不算數。"""
    hit = _ROOTED.match(str(body).replace("\r\n", "\n"))
    at = parse_ts(hit.group(2)) if hit else None
    return (hit.group(1), at, hit.group(3) or "") if at else None


def compare(base: str, head: str, run: Runner) -> str:
    body = gh_read(["gh", "api", f"{REPO}/compare/{base}...{head}?per_page=1"], run)
    if not isinstance(body, dict) or not body.get("status"):
        raise ReadError("compare 回應缺 status")
    return str(body["status"])


def _greens(file: str, fix: str, newest: datetime, run: Runner) -> list[RunFact]:
    """某 workflow 在 main 上、含修復提交、晚於群內最新紅的綠（新到舊，有上限）。"""
    query = "branch=main&status=success&per_page=100"
    body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs?{query}"], run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ReadError(f"{file} 的綠清單形狀不對")
    greens = [g for g in map(population._fact, rows)  # noqa: SLF001
              if g.event in PROOF_EVENTS and g.created_at > newest]
    greens.sort(key=lambda g: g.updated_at, reverse=True)
    return [g for g in greens[:MAX_GREEN_CHECKS]
            if compare(fix, g.sha, run) in ("ahead", "identical")]


@dataclass(frozen=True)
class Said:
    """下判定的人在 `--proof` 裡說的話。"""
    head: str = ""                                          # 第一個鍵之前的字（修復提交在這裡）
    run: str = ""                                           # 指的綠 run，逗號隔開
    test: str = ""                                          # 整組換掉的替代測試
    swaps: dict[str, str] = field(default_factory=dict)     # 逐支換的測試：舊名 → 新名
    moves: dict[str, str] = field(default_factory=dict)     # 改名的 job 與步驟：舊名 → 新名
    steps: frozenset[str] = frozenset()                     # 指名的失敗步驟（改了名的記舊名）


def said(text: str) -> Said:
    head, *rest = _KEY.split(text)
    plain: dict[str, str] = {}
    swaps, moves, steps = {}, {}, set()
    for key, value in zip(rest[::2], rest[1::2], strict=True):
        old, arrow, new = (part.strip() for part in value.partition(" => "))
        if key == "step":
            steps.add(old)
        if arrow:  # 改名的可以有好幾支，逐個寫
            (swaps if key == "test" else moves)[old] = new
        else:
            plain[key] = old
    return Said(head, plain.get("run", ""), plain.get("test", ""), swaps, moves, frozenset(steps))


def _swap_problem(fix: str, touched: set[str], members: list[Item], told: Said) -> str:
    """替代測試站不站得住：逐支換的舊名要是這群的原失敗測試，替代測試的檔案要在修復提交裡。"""
    red = {t for m in members for t in m.evidence.failed_tests}
    if told.swaps and told.test:
        return "test=<替代測試>（整組換掉）與 test=<舊> => <新>（逐支換）不能混用"
    if lost := sorted(set(told.swaps) - red):
        return f"test= 的舊名 {'、'.join(lost)} 不是這群的原失敗測試"
    if same := sorted({told.test, *told.swaps.values()} & red):
        return f"test= 寫的 {'、'.join(same)} 本來就是這群的紅名，不是替代測試；沒改名就不用寫"
    files = {p.rsplit("/", 1)[-1].split(".")[0] for p in touched}
    for other in sorted({*told.swaps.values(), told.test} - {""}):
        if other.split("::")[0].split(".")[0].rsplit("/", 1)[-1] not in files:
            return f"替代測試 {other} 的檔案不在修復提交 {fix[:12]} 裡"
    return ""


def _renamed(item: Item) -> bool:
    """舊版守護的 job 已改名：以看板版守護 job 為準。"""
    return item.evidence.legacy_guard and item.run.workflow == GUARD_WORKFLOW


def _step_problem(members: list[Item], named: frozenset[str]) -> str:
    """抽不到測試名的紅：下判定的人要指明當時失敗的是哪個步驟（綠不綠由 `run_proof` 驗）。"""
    blind = [m for m in members if not m.evidence.failed_tests and not _renamed(m)
             and (m.evidence.extract_failed or m.evidence.log_expired)]
    known = sorted({s for m in blind for s in m.evidence.failed_steps})
    if not known or named & set(known):
        return ""
    return (f"no-test-name：run {blind[0].run.id} 的 log 抽不到失敗測試名，判不出修好的是不是"
            f"同一件事；請加 step=<當時失敗的步驟>（看板記下的：{'、'.join(known)}）")


def _told(numbers: str, fix: str, newest: datetime,
          run: Runner) -> tuple[list[RunFact], list[dict]] | None:
    """人指的綠 run（可用逗號串多支：不同平台的測試由各自平台的 run 列名）；任一支不是修復提交之後、
    晚於群內最新紅的 main 綠回 None。回 `(舊到新, 全部的成功 job)`。"""
    facts, jobs = [], []
    for number in (n.strip() for n in numbers.split(",")):
        fact = population.one_run(int(number), run) if number.isdigit() else None
        if (fact is None or fact.branch != "main" or fact.event not in PROOF_EVENTS
                or fact.conclusion != "success" or fact.created_at <= newest
                or compare(fix, fact.sha, run) not in ("ahead", "identical")):
            return None
        facts.append(fact)
        jobs += [j for j in jobs_of(fact.id, fact.attempt, run) if j.get("conclusion") == "success"]
    return sorted(facts, key=lambda f: f.id), jobs


def _file_proof(file: str, group: list[Item], fix: str, newest: datetime, words: Said,
                told: tuple[list[RunFact], list[dict]] | None, run: Runner) -> tuple[str, str]:
    """一支 workflow 的紅：`(拒絕原因, 證據)`。"""
    moves = words.moves
    names = (words.test,) if words.test else tuple(sorted(
        {words.swaps.get(t, t) for m in group for t in m.evidence.failed_tests}))
    needed = frozenset().union(*({GUARD_JOB} if _renamed(m) else m.evidence.failed_jobs
                                 for m in group))
    steps = tuple(sorted({s for m in group if not m.evidence.failed_tests and not _renamed(m)
                          for s in m.evidence.failed_steps}))
    base = fix if words.test else group[0].run.sha  # 逐支換的照紅的提交比
    # 群內每一支紅的全部 job：在哪些平台紅、紅的是哪幾個步驟都看它
    red = [j for m in group for j in lastrun.red_jobs(m, run, jobs_of)]
    want = proof.Want(base, needed, () if told else names, () if names else steps,
                      lambda: red, bool(names), group[0].run.path.split("@")[0])
    moved = {new.partition(".yml:")[0] for new in moves.values() if ".yml:" in new}
    file = f"{moved.pop()}.yml" if len(moved) == 1 else file
    first: tuple[RunFact, proof.Proof] | None = None
    # 人指明的那幾支先看、合起來看：夜間 job 每週才跑，不在最近幾支綠裡，那支又沒有推送才跑的
    named = [f for f in told[0][::-1] if f.path.split("@")[0].endswith("/" + file)] if told else []
    for greens in [*([named] if named else []), *([g] for g in _greens(file, fix, newest, run))]:
        green, here = greens[0], [j for g in greens for j in jobs_of(g.id, g.attempt, run)]
        got = proof.run_proof(want, here, green.sha, run=run, moves=moves, judged=True,
                              named=words.steps)
        if got.word in ("", proof.PROVEN):
            break
        first = first or (green, got)
        if got.mute:
            return _refusal(file, fix, *first), ""
    else:
        return _refusal(file, fix, *(first or (None, None))), ""
    if why := _step_problem(group, words.steps):
        return why, ""
    if not names:
        seen = "+".join(str(g.id) for g in greens)
        return "", f"run:{seen}/{'step' if words.steps else 'job'}"
    home = ""
    if told:
        # 原本跑它的 job 自己說略過（只在那個平台壞、就在那裡標略過）⇒ 要標籤說的那個平台作證
        good = [j for j in here if j.get("conclusion") == "success"]
        reds = proof.systems_of(red, needed)
        now = {new.rpartition(".yml:")[2] for new in moves.values()}
        last, jobs = told[0][-1], told[1]
        got, homes = proof.told_proof(names, base, last.sha, good, jobs, needed=needed | now,
                                      reds=reds, red=red, run=run, judged=True)
        if got.word != proof.PROVEN:
            return _refusal(file, fix, last, got, names), ""
        green = last
        home = f"/home:{platforms.named(homes)}" if homes else ""
    # 下判定收下的，修好後不再跑的測試要寫在紀錄上（自動結案不收這種）；別名裝飾器標掉的要看綠 log
    good = [j for j in (*here, *(told[1] if told else ())) if j.get("conclusion") == "success"]
    listed = proof._read((), good, needed, run)[0]  # noqa: SLF001
    gone = sorted({f for row in testnames.fewer(
        {t for m in group for t in m.evidence.failed_tests}, group[0].run.sha, green.sha, run,
        listed).values() for f in row})
    fewer = f"/lost:{'、'.join(gone[:20])}" if gone else ""
    return "", f"run:{green.id}/tests:{len(names)}{home}{fewer}"


def _platform_way(got: proof.Proof, names: tuple[str, ...]) -> str:
    """紅的平台沒有證據時的出路。手動派的指令只在那支 workflow 手動時真的逐支列名這些測試才印：根層
    套件在 compat 兩支的 unittests job，AutoClaude 全套在 nightly-full job（`local_ci_gate.py` 在
    GitHub 上帶 `-rsfExXp --no-fold-skipped`）。"""
    way = ("；出路：讓紅的那個平台的 job 重新跑到它（之後同一支 job 的 main 綠自動結案），或 "
           "`run=<同一平台上逐支列出它通過的 main 綠 run>`，或 `test=<修復提交裡的替代測試>`")
    sent = exits.by_hand(got.names, names)
    return f"{way}；手動派：{sent}" if sent else way


def _refusal(file: str, fix: str, green: RunFact | None, got: proof.Proof | None,
             names: tuple[str, ...] = ()) -> str:
    if green is None or got.kind in ("jobs", "no-job"):
        why = f"；{got.why}" if got else ""
        return (f"no-green-proof：{file} 在群內最新的紅之後，沒有含 {fix[:12]} 且同 job 跑綠的 "
                f"main run（群內有更新的紅，或修復還沒驗到{why}）。job 改了名就加 job=<舊> => <新>")
    if got.kind == "system":
        return f"platform-changed：綠 run {green.id} {got.why}；出路：讓那支 job 回原本的平台跑綠"
    if got.kind == "platform":
        return (f"test-not-proven：證明不了原失敗測試在綠 run {green.id} 跑過且通過"
                f"（{got.word}；{got.why}）{_platform_way(got, names)}")
    if got.kind == "steps":
        return f"step-not-green：綠 run {green.id} {got.why}；步驟改了名就寫 step=<舊> => <新>"
    way = SKIP_WAY_OUT if got.kind in (proof.SKIPPED, "home", "folded") else WAY_OUT
    return (f"test-not-proven：證明不了原失敗測試在綠 run {green.id} 跑過且通過"
            f"（{got.word}；{got.why}）{way}")


def _green_problem(fix: str, touched: set[str], members: list[Item], words: Said,
                   run: Runner) -> tuple[str, str]:
    """修復提交（或其後代）在 main 上同 job 跑綠、晚於群內每一支紅，且原失敗測試逐支列名通過。
    回 `(拒絕原因, 證據)`。"""
    newest = max(m.run.created_at for m in members)
    if why := _swap_problem(fix, touched, members, words):
        return why, ""
    told = _told(words.run, fix, newest, run) if words.run else None
    if words.run and told is None:
        return f"run {words.run} 不是修復提交之後、晚於群內最新紅的 main 綠", ""
    files: dict[str, list[Item]] = {}
    for m in members:
        files.setdefault(m.run.path.split("@")[0].rsplit("/", 1)[-1], []).append(m)
    proofs = []
    for file, group in sorted(files.items()):
        why, got = _file_proof(file, group, fix, newest, words, told, run)
        if why:
            return why, ""
        proofs.append(got)
    return "", ",".join(proofs)


def fix_problem(text: str, members: list[Item], run: Runner) -> tuple[str, str, str]:
    """`rooted` 的證明 → `(拒絕原因, 修復提交全 SHA, 測試證據)`。"""
    words = said(text)
    hit = _SHA.search(words.head)
    if not hit:
        return "rooted 須指出 main 上的修復提交（--proof 含提交 SHA）", "", ""
    body = gh_read(["gh", "api", f"{REPO}/commits/{hit.group(0)}"], run)
    sha = str(body.get("sha") or "") if isinstance(body, dict) else ""
    if not sha:
        raise ReadError("提交查詢缺 sha")
    if compare("main", sha, run) not in ("behind", "identical"):
        return f"not-on-main：{sha[:12]} 不在 main 上", "", ""
    for red_sha in sorted({m.run.sha for m in members}):
        if compare(sha, red_sha, run) in ("ahead", "identical"):
            return f"紅提交 {red_sha[:12]} 本來就含有 {sha[:12]}，它修不了這個紅", "", ""
    if not members:
        return "", sha, "no-members"
    touched = {str(f.get("filename")) for f in body.get("files") or [] if isinstance(f, dict)}
    if not any(proof.relevant(touched, m.evidence.log_tail) for m in members):
        return (f"docs-only：{sha[:12]} 是空提交或只改了文件，不會是這個紅的修復提交"), "", ""
    why, got = _green_problem(sha, touched, members, words, run)
    return why, sha, got
