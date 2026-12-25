"""候選提交（合入、推送時判的那一個）修好了沒有：帶 `CI-Fix` 的群，紅掉的東西在它上面是不是真的綠了
（APD §21.12 十一；§9.13 (k)）。

WHY 獨立一檔：`gate` 判每一筆非綠有沒有理由，這裡判「還沒進 main 的提交」。用的是同一份證明
（`proof.run_proof`），只差一條：載入失敗的檔修好後會跑的測試變少，候選放行並說清楚後果。判定只能對
main 上的提交下，候選先擋等於沒有出路（S32 P1-1）；上 main 後看板照樣不自動結案，要有人下判定。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial

from . import exits, population, proof
from .evidence import REPO, jobs_of
from .ghio import Runner, gh_read
from .model import TERMINAL, Board, Item, Policy, ReadError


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


def _owed(item: Item, names: tuple[str, ...]) -> str:
    """放行了，但上 main 之後欠一個判定。"""
    return (f"📣 CI-Fix #{item.evidence.issue}：先放行，上了 main 後要有人下判定，少掉的是 "
            f"{'、'.join(names[:10])}（載入失敗的檔修好後會跑的測試變少，看板不會自動結案；沒人下判定，"
            "之後的推送會被擋）。確認是刻意拿掉的，上 main 跑綠後下 `python tools/ci_wait.py "
            f'--board-verdict {item.evidence.issue} rooted --proof "<修復提交>"`')


def verdict_due(board: Board, issue: int) -> bool:
    """這一群的修復早就在 main 上跑綠、每一筆都只欠判定：判定現在就下得了。群裡還有一筆不是（例如更
    新的紅，還沒有綠），判定會被拒收，不算。"""
    return all(i.evidence.gap_kind == "lost" for i in board.items
               if i.evidence.issue == issue and i.state not in TERMINAL)


def problem(members: list[Item], tip: str, run: Runner, moves: dict[str, str] | None = None, *,
            due: bool = False) -> tuple[str, list[str]]:
    """這一群的紅在 `tip` 上是不是全修好了：`(還缺什麼, 放行但上 main 後欠的)`；前者空＝修好了。
    `due`＝判定現在就下得了（`verdict_due`）：這時不再放行「變少」，否則每次帶 `CI-Fix` 就過、永遠
    不會有人下判定。"""
    moves, owed = moves or {}, []
    files: dict[str, list[Item]] = {}
    for m in members:
        files.setdefault(_moved_to(m, moves), []).append(m)
    for file, group in sorted(files.items()):
        body = gh_read(["gh", "api", f"{REPO}/actions/workflows/{file}/runs"
                        f"?head_sha={tip}&per_page=30"], run)
        rows = body.get("workflow_runs") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ReadError(f"{file} 在候選提交上的 run 清單形狀不對")
        facts = sorted((f for f in map(population._fact, rows) if f.sha == tip),  # noqa: SLF001
                       key=lambda f: f.id)
        jobs = _latest_jobs([jobs_of(f.id, f.attempt, run) for f in facts])
        for m in group:
            ev = m.evidence
            if not jobs or (not ev.failed_jobs and facts[-1].conclusion != "success"):
                names = "、".join(ev.failed_jobs) or "整支 workflow"
                return f"{file} 在 {tip[:12]} 上還沒有綠的：{names}", []
            want = proof.Want(m.run.sha, frozenset(ev.failed_jobs), ev.failed_tests,
                              ev.failed_steps, partial(jobs_of, m.run.id, m.run.attempt, run),
                              flow=m.run.path.split("@")[0])
            got = proof.run_proof(want, jobs, tip, run=run, moves=moves)
            if got.kind == "lost" and not due:
                owed.append(_owed(m, got.names))
            elif got.word not in ("", proof.PROVEN):
                return f"{file} 在 {tip[:12]} 上{got.why}", []
    return "", list(dict.fromkeys(owed))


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
