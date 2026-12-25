"""試跑分支留下、沒進 main 的紅：合入與推送憑候選自己的試跑作證（APD §21.12 十一；§9.13 (k)）。

WHY：試跑版本被更新的版本取代後沒有人會再修它，但同一個錯在兩個試跑版本出現就被當成
重複發生的缺陷（`settle.retire_unlanded`），排著重跑的也不算有理由。2026-12-25 的第二批因此在
本機、容器、GitHub 全綠之後仍停在合入最後一關，出路卻是「帶 `CI-Fix`」或「重跑沒人要的舊版本」。
界線（不是「試跑的紅一律不算」）：
- 紅必須在 `ci-preflight/*` 上、由推送或手動觸發、紅提交不在 main；
  同一缺陷群只要有一筆不是就整群照舊。
- 證據跟 `CI-Fix` 同一把尺（`candidate.problem`）：同平台、原失敗測試在候選上逐支列名通過。
  要「先放行、上 main 後補判定」的（測試變少、只屬於別平台）不算——沒進 main 的紅沒有人會補判定。
- 只放行被證明的那幾筆，不像 `CI-Fix` 修好一群就放行其他群。試跑群帶了 `CI-Fix` 也一樣：已由候選
  作證、或只欠判定的，都不拿來放行別群（合入開頭就照這條擋）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from . import candidate, evidence, exits
from .ghio import Runner
from .model import ONLY_ROOTED, PREFLIGHT_PREFIX, TERMINAL, Board, Excuse, Item, RunFact, outside

#: 合入開頭往後看多久（一趟合入約 100 分鐘）：這段期間會過寬限的紅，一開始就講。
HORIZON = timedelta(hours=2)


@dataclass(frozen=True)
class Trials:
    proven: tuple[int, ...] = ()          # 放行的 run
    ways: tuple[tuple[int, str], ...] = ()  # 證明不了的 run 與出路
    notes: tuple[str, ...] = ()
    workflows: tuple[str, ...] = ()       # 預跑必須跑到的 `<檔>[@dispatch]`
    left: tuple[int, ...] = ()            # 整群都是被丟下的試跑紅的那些 run

    def settled(self, members: list, moves: dict, need_green: bool) -> bool:
        """這一群已由候選作證放行，宣告不必再驗。合入開頭帶了改名的照宣告走（跑完才知道）。"""
        return all(m.run.id in self.proven for m in members) and (need_green or not moves)

    def declared(self, members: list, owed: list) -> tuple[Trials, bool]:
        """`CI-Fix` 成立之後：`(結果, 算不算修好一群)`。欠判定的試跑群只放行自己（沒進 main
        的紅沒有人會補判定，不能拿它放行別群）。"""
        if owed and all(m.run.id in self.left for m in members):
            return replace(self, proven=self.proven + tuple(m.run.id for m in members)), False
        return self, True


def _left_behind(item: Item, fact: RunFact | None, run: Runner) -> bool:
    """這一筆只活在試跑分支上、提交沒進 main，而且看板的證據沒有落後。"""
    r, ev = item.run, item.evidence
    if (fact is None or not r.branch.startswith(PREFLIGHT_PREFIX) or outside(r)
            or r.event not in evidence.PROOF_EVENTS or not ev.collected or ev.on_main):
        return False
    if fact.status == "completed" and ev.attempt != fact.attempt:
        return False  # 又跑完一次、看板還沒跟上：不知道這次紅了什麼
    return evidence._compare(r.sha, "main", run) in ("behind", "diverged")  # noqa: SLF001


def eligible(board: Board, ids: tuple[int, ...], live: list[RunFact], run: Runner) -> list[Item]:
    """`ids` 裡可以走「候選作證」的項：它的缺陷群每一筆還沒結案的紅都是被丟下的試跑紅。"""
    facts = {f.id: f for f in live}
    items = {i.run.id: i for i in board.items}
    seen: dict[int, bool] = {}

    def left(i: Item) -> bool:
        if i.run.id not in seen:
            seen[i.run.id] = _left_behind(i, facts.get(i.run.id, i.run), run)
        return seen[i.run.id]

    out = []
    for rid in ids:
        item = items.get(rid)
        if item is None:
            continue
        issue = item.evidence.issue
        group = [i for i in board.items if i.evidence.issue == issue
                 and i.state not in TERMINAL] if issue else [item]
        if all(left(i) for i in group):
            out.append(item)
    return out


def workflows(items: list[Item]) -> tuple[str, ...]:
    """這幾筆要候選的試跑跑到哪幾支。"""
    return tuple(sorted({f"{exits.workflow_file(i)}{'@dispatch' if exits.dispatch(i) else ''}"
                         for i in items}))


def _used(item: Item, at: str, run: Runner) -> str:
    """作證的是候選上哪幾支 run（印給人查的）。"""
    needed, out = set(item.evidence.failed_jobs), []
    for fact in candidate.tip_runs(exits.workflow_file(item), at, run):
        ran = (fact.conclusion == "success" if not needed else any(
            j.get("conclusion") == "success" and str(j.get("name")) in needed
            for j in evidence.jobs_of(fact.id, fact.attempt, run)))
        if ran:
            out.append(str(fact.id))
    return "、".join(out) or "（同名 job 合併判定）"


def _passes(item: Item) -> str:
    """作證要看到什麼：紅 log 有測試名才比得了逐支列名。"""
    return ("原失敗測試逐支列名通過" if item.evidence.failed_tests
            else "紅掉的 job 跑綠（紅 log 沒有測試名，沒有逐支列名可比）")


def prove(items: list[Item], tip: str, run: Runner, earlier: candidate.Earlier | None = None,
          docs_only: Callable[[Item], bool] | None = None) -> Trials:
    """逐筆驗候選的試跑；通過的列入放行並說明憑哪一支。"""
    proven, ways, notes = [], [], []
    for item in items:
        rid, file = item.run.id, exits.workflow_file(item)
        why, owed, better = candidate.problem([item], tip, run, earlier=earlier)
        if not why and not owed and docs_only and docs_only(item):
            why = "紅 log 沒有測試名，而候選只改了文件"  # 跟 `CI-Fix` 同一把尺
            better = "紅 log 沒有測試名：候選要動到程式（或紅 log 點名的文件）才算修好"
        if not why and not owed:
            proven.append(rid)
            at = candidate.proven_on(file, tip, [item], run, earlier)
            whose = f"候選 {at[:12]} " if at == tip else (
                f"祖先 {at[:12]}（到候選 {tip[:12]} 之間只動了無關的文件）")
            notes.append(f"📣 run {rid}（{item.run.workflow}）是沒進 main 的試跑紅：憑{whose}"
                         f"的試跑 run {_used(item, at, run)} {_passes(item)}放行")
            continue
        issue = item.evidence.issue
        why = why or f"{file} 只能先放行、上 main 後補判定"
        notes.append(f"run {rid} 憑候選作證不成立：{why}")
        way = (f"讓候選 {tip[:12]} 自己跑一次 {file} 的試跑（`python tools/autopilot.py merge`／"
               f"`push` 會代跑），{_passes(item)}就放行，不必重跑舊版本"
               + (f"；證明只到一半的，提交訊息帶 `CI-Fix: #{issue}`" if issue else ""))
        if better and issue and candidate.tip_runs(
                file, candidate.proven_on(file, tip, [item], run, earlier), run):
            # 跑過了還不成立：再跑一次沒有用
            way = better + ("（宣告寫在候選的提交訊息）" if "CI-Fix:" in better else "")
        if ONLY_ROOTED in item.reason:  # 一再復發的群上了 main 也不離開看板
            way += f"；要讓它永久離開看板：{exits.way_out(item)}"
        ways.append((rid, f"這是沒進 main 的試跑紅：{way}"))
    return Trials(tuple(proven), tuple(ways), tuple(notes), workflows(items),
                  tuple(i.run.id for i in items))


def promised(items: list[Item]) -> Trials:
    """合入開頭：還沒跑試跑，先放行、講清楚最後憑什麼放行。"""
    notes = tuple(f"📣 run {i.run.id}（{i.run.workflow}）是沒進 main 的試跑紅：不必宣告，預跑要在 "
                  f"{exits.workflow_file(i)} 做到{_passes(i)}，否則合入最後一關照擋"
                  for i in items)
    ids = tuple(i.run.id for i in items)
    return Trials(ids, (), notes, workflows(items), ids)


def apply(got, trials: Trials):  # noqa: ANN001, ANN201 — `gate.Verdict`，不反向 import
    """把放行的那幾筆從擋下移到有理由，沒放行的換成走得通的出路。"""
    ways = dict(trials.ways)
    left = tuple(replace(b, way=ways.get(b.run, b.way)) for b in got.blocked
                 if b.run not in trials.proven)
    moved = tuple((b.run, Excuse.CANDIDATE_PROVEN.value) for b in got.blocked
                  if b.run in trials.proven)
    rc = 0 if got.blocked and (not left or got.fixing) else got.rc
    return replace(got, rc=rc, blocked=left, excused=got.excused + moved)


def later(board: Board, now: datetime) -> tuple[Board, datetime]:
    """往後看一趟合入那麼久時用的 `(看板, 時間)`：看板的新舊照現在算，不因往後看而變成過期。"""
    then = now + HORIZON
    return replace(board, generated_at=then, missed_since=""), then


def warn(board: Board, soon: list, trials: Trials, said: set[int]) -> tuple[str, ...]:
    """合入期間會過寬限、又不能憑候選作證的紅：一開始就講要帶哪一行。"""
    items = {i.run.id: i for i in board.items}
    out = []
    for b in soon:
        if b.run in trials.proven or b.run not in items or b.issue in said:
            continue
        how = (f"在提交訊息帶 `CI-Fix: #{b.issue}`" if b.issue else b.way or exits.TICK)
        out.append(f"📣 run {b.run}（{b.workflow}）會在合入期間過寬限（{b.missing}）：現在就{how}")
    return tuple(out)
