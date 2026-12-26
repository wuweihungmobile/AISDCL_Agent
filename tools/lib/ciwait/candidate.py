"""候選提交（合入、推送時判的那一個）修好了沒有：帶 `CI-Fix` 的群，紅掉的東西在它上面是不是真的綠了
（APD §21.12 十一；§9.13 (k)）。

WHY 獨立一檔：`gate` 判每一筆非綠有沒有理由，這裡判「還沒進 main 的提交」。用的是同一份證明
(`proof.run_proof`)，只差兩條：載入失敗的檔修好後會跑的測試變少、或紅的測試標了只屬於別的平台而那個
平台在候選上已列名通過，候選放行並說清楚後果。判定只能對 main 上的提交下，候選先擋等於沒有出路（S32
P1-1、P1-3）；上 main 後看板照樣不自動結案，要有人下判定。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial

from . import exits, lastrun, platforms, population, proof
from .evidence import PROOF_EVENTS, REPO, jobs_of
from .ghio import Runner, gh_read
from .model import TERMINAL, Board, Item, Policy, ReadError

#: `proven_on` 的祖先清單。
Earlier = Callable[[], list[tuple[str, list[str]]]]
#: `run=` 可寫多支：一支 run 涵蓋不了全部平台時。
_SEVERAL = "（一支涵蓋不了全部平台時 `run=` 用逗號串多支）"


def _moved_to(item: Item, moves: dict[str, str]) -> str:
    """紅掉的 job 全部搬到別支 workflow 時回那支檔名；否則是它自己的檔。"""
    files = {moves.get(j, "").partition(".yml:")[0] for j in item.evidence.failed_jobs
             if ".yml:" in moves.get(j, "")}
    return f"{files.pop()}.yml" if len(files) == 1 else exits.workflow_file(item)


def _latest_jobs(runs: list[list[dict]]) -> list[dict]:
    """同一提交跑過幾支 run（舊到新）：同名 job 看最新一次有結論的，先綠後紅不算綠；略過、還在跑的不
    蓋掉先前的結論。GitHub 會把長名截成一樣，所以同一支 run 裡同名的全部留著，有一支紅就是紅。"""
    last: dict[str, list[dict]] = {}
    for jobs in runs:
        done: dict[str, list[dict]] = {}
        for j in jobs:
            name = str(j.get("name"))
            if j.get("conclusion") in ("success", "failure", "timed_out"):
                done.setdefault(name, []).append(j)
            else:
                last.setdefault(name, [j])
        last |= done
    return [j for same in last.values() for j in same]


def tip_runs(file: str, tip: str, run: Runner) -> list:
    """`tip` 這個提交上某支 workflow 的 run，舊到新。"""
    body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs"
                    f"?head_sha={tip}&per_page=30"], run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ReadError(f"{file} 在候選提交上的 run 清單形狀不對")
    return sorted((f for f in map(population._fact, rows) if f.sha == tip),  # noqa: SLF001
                  key=lambda f: f.id)


def proven_on(file: str, tip: str, members: list[Item], run: Runner,
              earlier: Earlier | None = None) -> str:
    """拿哪個提交的試跑作證：`tip` 自己跑過就是它；沒跑過就往回找最近一個跑過的祖先（合入後又加了入
    帳提交），條件是從那裡到 `tip` 只動了跟這些紅無關的文件（`proof.relevant`）。找不到回 `tip`。
    `earlier`＝`(祖先, 它到 tip 之間改過的檔)`，新到舊，只含還沒進基準的提交。"""
    if earlier is None or tip_runs(file, tip, run):
        return tip
    for sha, files in earlier():
        if any(proof.relevant(files, m.evidence.log_tail) for m in members):
            break
        if tip_runs(file, sha, run):
            return sha
    return tip


def _owed(item: Item, names: tuple[str, ...], homes: str = "") -> str:
    """放行了，但上 main 之後欠一個判定。`homes`＝紅的測試標了只屬於這些平台
    （否則是檔裡的測試變少）。"""
    issue = item.evidence.issue
    what = (f"要判定的是 {'、'.join(item.evidence.failed_tests[:10])}（標了只屬於 {homes}"
            if homes else
            f"少掉的是 {'、'.join(names[:10])}（載入失敗的檔修好後會跑的測試變少")
    more = f" run=<{homes} 上逐支列出它通過的 main 綠 run 編號>" if homes else ""
    if sent := exits.dispatch(item):
        what += f"；它只在排程或手動時跑，上 main 後要自己派 `{sent}`"
    return (f"📣 CI-Fix #{issue}：先放行，上了 main 後要有人下判定，{what}，看板不會自動結案；"
            "沒人下判定，之後的推送會被擋）。確認是刻意的，上 main 跑綠後下 "
            "`python tools/ci_wait.py "
            f'--board-verdict {issue} rooted --proof "<修復提交>{more}"`'
            f"{_SEVERAL if homes else ''}")


def _listed_on(m: Item, sha: str, own: list[dict], moves: dict[str, str], run: Runner,
               main: bool = False) -> tuple[int, ...]:
    """標籤說的那些平台，在 `sha` 上哪幾支綠 run 逐支列名通過了它們（上 main 後的判定要的就是這個；
    一支 run 涵蓋不了全部時回多支）；沒有回空。
    `main`＝只認判定收得下的（main 上、晚於這筆紅）。"""
    ev = m.evidence
    body = gh_read(["gh", "api", f"{REPO}/actions/runs?head_sha={sha}&per_page=50"], run)
    rows = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise ReadError(f"{sha[:12]} 的 run 清單形狀不對")
    red = lastrun.red_jobs(m, run, jobs_of)
    needed = frozenset(ev.failed_jobs) | {new.rpartition(".yml:")[2] for new in moves.values()}
    greens: list[tuple[int, list[dict]]] = []

    def covers(picked: list[tuple[int, list[dict]]]) -> bool:
        got, homes = proof.told_proof(ev.failed_tests, m.run.sha, sha, own,
                                      [j for _rid, jobs in picked for j in jobs], needed=needed,
                                      reds=proof.systems_of(red, ev.failed_jobs), red=red, run=run)
        return got.word == proof.PROVEN and bool(homes)

    for fact in map(population._fact, rows):  # noqa: SLF001
        if fact.sha != sha or fact.conclusion != "success" or main and (
                fact.branch != "main" or fact.event not in PROOF_EVENTS
                or fact.created_at <= m.run.created_at):
            continue
        greens.append((fact.id, [j for j in jobs_of(fact.id, fact.attempt, run)
                                 if j.get("conclusion") == "success"]))
        if covers(greens[-1:]):
            return (fact.id,)
    if len(greens) < 2 or not covers(greens):
        return ()
    for one in list(greens):  # 拿掉沒有貢獻的，判定指令只列需要的那幾支
        rest = [g for g in greens if g is not one]
        if covers(rest):
            greens = rest
    return tuple(sorted(rid for rid, _jobs in greens))


def _already_listed(m: Item, moves: dict[str, str], run: Runner,
                    newest: int = 0) -> tuple[int, ...]:
    """這一筆的修復早就上了 main、標籤說的平台也列出來了（判定現在就下得了）：回那幾支 run。"""
    ev = m.evidence
    if ev.gap_kind != "home" or ev.gap_run <= newest:
        return ()
    fact = population.one_run(ev.gap_run, run)
    if fact is None:
        return ()
    own = [j for j in jobs_of(fact.id, fact.attempt, run) if j.get("conclusion") == "success"]
    ran = _listed_on(m, fact.sha, own, moves, run, main=True)
    return ran if ran and ran[0] > newest else ()


def _open_red(board: Board, issue: int) -> list[Item]:
    return [i for i in board.items if i.evidence.issue == issue and i.state not in TERMINAL]


def newest_red(board: Board, issue: int) -> int:
    """這一群最新一筆還沒結案的紅（run 編號）；判定指的綠要晚於它才收得下。"""
    return max((i.run.id for i in _open_red(board, issue)), default=0)


def verdict_due(board: Board, issue: int) -> bool:
    """這一群 main 上的紅都只欠判定、而且那支綠晚於群內每一筆未結案的紅：判定現在就下得了（跟
    `rooted` 收判定的條件相同）。沒進 main 的紅不要求它自己有證明。"""
    landed = [i.evidence for i in _open_red(board, issue) if i.run.branch == "main"]
    newest = newest_red(board, issue)
    return bool(landed) and all(e.gap_kind == "lost" and e.gap_run > newest for e in landed)


def problem(members: list[Item], tip: str, run: Runner, moves: dict[str, str] | None = None, *,
            due: bool = False, newest: int = 0,
            earlier: Earlier | None = None) -> tuple[str, list[str], str]:
    """這一群的紅在 `tip` 上是不是全修好了：`(還缺什麼, 放行但上 main 後欠的, 出路)`；
    第一個空＝修好了。
    `due`＝判定現在就下得了（`verdict_due`）：這時不再放行「變少」，否則每次帶 `CI-Fix` 就過、永遠
    不會有人下判定。"""
    moves, owed = moves or {}, []

    def stuck(m: Item, file: str, why: str, kind: str,
              names: tuple[str, ...] = ()) -> tuple[str, list[str], str]:
        way = exits.candidate_way(m, kind, names)
        if m.evidence.gap_kind:  # main 上已經有一份同 job 綠的修復：照它下判定的指令仍然有效
            way += f"；已經上了 main 的那份修復則是：{exits.way_out(m)}"
        return f"{file} 在 {tip[:12]} 上{why}", [], way

    files: dict[str, list[Item]] = {}
    for m in members:
        files.setdefault(_moved_to(m, moves), []).append(m)
    for file, group in sorted(files.items()):
        at = proven_on(file, tip, group, run, earlier)
        facts = tip_runs(file, at, run)
        jobs = _latest_jobs([jobs_of(f.id, f.attempt, run) for f in facts])
        for m in group:
            ev = m.evidence
            if not jobs or (not ev.failed_jobs and facts[-1].conclusion != "success"):
                names = "、".join(ev.failed_jobs) or "整支 workflow"
                return stuck(m, file, f"還沒有綠的：{names}", "jobs")
            want = proof.Want(m.run.sha, frozenset(ev.failed_jobs), ev.failed_tests,
                              ev.failed_steps, partial(lastrun.red_jobs, m, run, jobs_of),
                              flow=m.run.path.split("@")[0])
            got = proof.run_proof(want, jobs, at, run=run, moves=moves)
            if got.kind == "lost" and not due:
                owed.append(_owed(m, got.names))
            elif got.kind == "lost":  # 只欠判定：指令下得了，原樣印
                return f"{file} 在 {tip[:12]} 上{got.why}", [], exits.way_out(m)
            elif got.kind == "home" and _listed_on(
                    m, at, [j for j in jobs if j.get("conclusion") == "success"], moves, run):
                # 別讓每次帶 `CI-Fix` 都過、沒人判定；群裡有更新的紅時那支舊的綠不算
                if ran := _already_listed(m, moves, run, newest):
                    return (f"{file} 在 {tip[:12]} 上{got.why}；修復早就上了 main，只欠判定", [],
                            f"下判定：`python tools/ci_wait.py --board-verdict {m.evidence.issue} "
                            f'rooted --proof "<修復提交> run={",".join(map(str, ran))}"`')
                owed.append(_owed(m, got.names, platforms.named(got.names)))
            elif got.word not in ("", proof.PROVEN):
                return stuck(m, file, got.why, got.kind, got.names)
    return "", list(dict.fromkeys(owed)), ""


def fix_workflows(board: Board, said: dict[int, dict[str, str]], now: datetime) -> list[str]:
    """修紅的提交預跑時必須跑到的 workflow 檔名（合入管線用）。寬限內的也算：全套跑完它就擋人了。
    `@dispatch`＝紅來自排程或手動，那支 job 未必會被推送觸發，要另外派。"""
    floor = now - timedelta(days=Policy().rerun_window_days)
    files: dict[str, bool] = {}
    for i in board.items:
        if i.evidence.issue in said and i.state not in TERMINAL and i.run.created_at >= floor:
            file = _moved_to(i, said[i.evidence.issue])
            files[file] = files.get(file, False) or bool(exits.dispatch(i))
    return [f"{file}{'@dispatch' if by_hand else ''}" for file, by_hand in sorted(files.items())]
