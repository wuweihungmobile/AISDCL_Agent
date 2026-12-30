"""每一種擋的確切出路：把這一筆的 Issue、run、步驟、workflow 填好，照做就通（APD §21.12 十一；§9.13
(k)）。

WHY：守衛擋得住、但提示寫的指令照做不通，等於鎖死（S9 P2-5：沒有測試名的紅，提示卻叫人補 `run=`）。
這裡只產生文字，不判斷放不放行；`rooted.py` 收得下什麼，這裡就印什麼（測試逐條照印出來的指令執行）。
"""

from __future__ import annotations

from collections.abc import Iterable

from . import platforms, proof
from .model import (
    E2E_PREFIX,
    E2E_WORKFLOW,
    ONLY_ROOTED,
    RETIRED_WORKFLOW,
    Item,
    State,
)

_VERDICT = 'python tools/ci_wait.py --board-verdict {issue} rooted --proof "<修復提交>{more}"'
#: 看板還沒跟上（沒列到、沒取證、證據是舊的那一次）。
TICK = "跑 `python tools/ci_wait.py --board-refresh`（看板沒跟上才派守護一趟）"
#: 只在排程或手動時跑的紅：推上 main 不會觸發它。
_BY_HAND = ("schedule", "workflow_dispatch")
#: 手動派得到、會在那個平台逐支列名（根層套件與 AutoClaude 全套）的 workflow。
_HAND = {"darwin": "macos-compat-ci.yml", "win32": "windows-compat-ci.yml"}
_WHERE = {file: system for system, file in _HAND.items()}
#: 有 `only=nightly` 輸入的 workflow → 夜間工作的 job 名前綴。只紅在這些 job 時手動派只跑它們：
#: 整支派會多佔 5 個 macOS 名額，把推送那次擠到配不到機器（OI-20261230-002）。
_NIGHTLY_JOBS = {"macos-compat-ci.yml": "macOS nightly"}
ONLY_NIGHTLY = " -f only=nightly"
#: 整個檔起不來、步驟指令又非改不可時的路：另開一步逐支列名，綠 log 就看得到那個檔的每一支。
_ADD_STEP = ("在同一支 job 加一步逐支列名跑那個檔（`run: python -m pytest {file} -rsfExXp "
             "--no-fold-skipped`，不帶 -k／-m，env 照修好的寫）")


def workflow_file(item: Item) -> str:
    return item.run.path.split("@")[0].rsplit("/", 1)[-1]


def nightly_only(item: Item) -> bool:
    """紅的 job 全是夜間工作（沒有任何 job 名＝不知道，整支派）。"""
    prefix, jobs = _NIGHTLY_JOBS.get(workflow_file(item)), item.evidence.failed_jobs
    return bool(prefix and jobs) and all(job.startswith(prefix) for job in jobs)


def dispatch(item: Item) -> str:
    """推送觸發不到的紅，修好之後要自己派哪一支；推送會觸發的回空字串。"""
    if item.run.event not in _BY_HAND or item.run.workflow == RETIRED_WORKFLOW:
        return ""
    only = ONLY_NIGHTLY if nightly_only(item) else ""
    return f"gh workflow run {workflow_file(item)} --ref main{only}"


def merge_targets(targets: Iterable[str]) -> list[str]:
    """同一支檔的多個 `<檔>[@dispatch[:nightly]]` 併成一個：全部只要夜間才帶 `:nightly`；
    有任一要手動派就派，有別的紅就整支。"""
    marks: dict[str, set[str]] = {}
    for target in targets:
        file, _at, mark = target.partition("@")
        marks.setdefault(file, set()).add(mark)
    out = []
    for file, got in sorted(marks.items()):
        if got == {""}:
            out.append(file)
        else:
            out.append(f"{file}@dispatch:nightly" if got == {"dispatch:nightly"}
                       else f"{file}@dispatch")
    return out


def targets(pairs: Iterable[tuple[str, Item]]) -> list[str]:
    """`(workflow 檔, 看板項)` → 預跑必須跑到的 `<檔>[@dispatch[:nightly]]`。"""
    return merge_targets(
        file + (("@dispatch:nightly" if nightly_only(item) else "@dispatch")
                if dispatch(item) else "")
        for file, item in pairs)


def rerun(item: Item) -> str:
    """同一個提交重跑一次：轉綠就證明是暫時故障，看板自動結案。"""
    failed = " --failed" if item.run.conclusion in ("failure", "timed_out") else ""
    return f"gh run rerun {item.run.id}{failed}"


def _renames(issue: object, names: tuple[str, ...]) -> str:
    return "、".join(f"`CI-Fix: #{issue} {name} => <新名>`" for name in names)


def by_hand(systems: Iterable[str], names: Iterable[str]) -> str:
    """這些測試紅在這些平台，手動派哪支 workflow 列得出它們；不是那兩套的名字回空字串。"""
    names = tuple(names)
    if not names or not all(proof.root_suite(n) or n.startswith("tests/") for n in names):
        return ""
    # AutoClaude 全套在 macOS 上只由夜間工作跑；根層套件在推送那幾個分片，仍要整支
    nightly = all(n.startswith("tests/") and not proof.root_suite(n) for n in names)
    return "、".join(f"`gh workflow run {_HAND[s]} --ref main"
                    f"{ONLY_NIGHTLY if nightly and _HAND[s] in _NIGHTLY_JOBS else ''}`"
                    for s in sorted(systems) if s in _HAND)


def _stuck(item: Item, verdict) -> str:
    """修復上了 main、同 job 綠了，log 卻沒列出它：除了指別支綠 run，還有哪些路。"""
    names, out = item.evidence.failed_tests, ""
    if any(not n.endswith(".py") for n in names):
        out += f"；改了名或參數化了就指新名字：`{verdict(' test=<修復提交裡的新測試名>')}`"
    if files := [n for n in names if n.endswith(".py")]:
        out += f"；步驟指令有改或本來就篩掉它：{_ADD_STEP.format(file=files[0])}"
    if sent := by_hand({_WHERE.get(workflow_file(item), "")}, names):
        out += f"；沒有列得出的 run 就手動派 {sent}，跑綠後填它的編號"
    return out


def candidate_way(item: Item, kind: str, names: tuple[str, ...]) -> str:
    """修復還沒上 main（合入、推送關）被擋時的路。
    判定指令在這時一律會被拒收（`not-on-main`），不印。"""
    ev, issue = item.evidence, item.evidence.issue
    if kind == "jobs":
        return f"讓紅掉的 job 在這個提交上跑綠（{workflow_file(item)}；autopilot 會先預跑）"
    if kind in ("no-job", "steps"):
        lines = _renames(issue, names or ev.failed_jobs[:1])
        return f"改了名就在提交訊息加獨立一行 {lines}；沒改名就把它加回來跑綠"
    if kind == "system":
        return "讓那支 job 回原本的平台跑綠：在哪個平台紅就要那個平台的綠"
    if kind == "folded":
        return "跑它的 pytest 指令加 `--no-fold-skipped`，略過才會逐支列名"
    if kind == "home":
        where = platforms.named(names)
        return (f"略過理由說它只屬於 {where}：要 {where} 的 job 在這個提交上逐支列出它通過"
                "（在候選分支上手動派那個平台的 workflow，或讓那支 job 跑到這個測試）")
    if kind == "skipped":
        return ("讓原測試真的跑過並通過；它只屬於別的平台就在略過理由最前面標 "
                "[WINDOWS-NATIVE-ONLY]／[MAC-NATIVE-ONLY]／[POSIX-NATIVE-ONLY]，"
                "並讓那個平台在這個提交上逐支列出它通過")
    ways = []
    if any(not n.endswith(".py") for n in ev.failed_tests):
        ways.append("改了名或參數：原名先留著過這一次，改名放到下一次合入的另一個提交；沒改名就讓紅的"
                    "那支 job 逐支列出它（`-rsfExXp --no-fold-skipped`）")
    if files := [n for n in ev.failed_tests if n.endswith(".py")]:
        ways.append("步驟指令或 env 有改就把那個改動拆到下一次合入的另一個提交；"
                    f"原因就在那個步驟而非改不可時，{_ADD_STEP.format(file=files[0])}")
    return "；".join(ways) or "讓紅的那支 job 重新跑到原本失敗的東西並通過"


def way_out(item: Item) -> str:
    """這一筆要怎麼離開看板。"""
    ev, run = item.evidence, item.run
    issue = ev.issue or "<Issue>"

    def verdict(more: str) -> str:
        return _VERDICT.format(issue=issue, more=more)

    if run.branch.startswith(E2E_PREFIX) or run.workflow == E2E_WORKFLOW:
        return f"這是刻意造的紅，現在的機制不該再造：由掌舵者刪掉那支紀錄 `gh run delete {run.id}`"
    if run.conclusion == "action_required":
        return (f"到 {run.url or f'run {run.id}'} 核准，跑綠就結案；不要了就關掉 PR 並刪掉分支，"
                "守護下一趟封存（這是本 repo 的分支，不是外部 PR）")
    if not ev.collected:
        return TICK
    if item.state is State.RERUN:
        return f"等重跑的結果；一直沒重跑就自己發：`{rerun(item)}`"
    sent = dispatch(item)
    after = f"；它只在排程或手動時跑，修復上 main 後要自己派：`{sent}`" if sent else ""
    if not ev.failed_jobs:
        return (f"這支一個 job 都沒起來：修好 {workflow_file(item)} 的提交帶 `CI-Fix: #{issue}`，"
                f"同一支 workflow 在候選提交上全綠就放行，上 main 跑綠後自動結案{after}")
    if ev.gap_kind == "no-job":
        lines = _renames(issue, ev.gap_names or ev.failed_jobs[:1])
        return (f"job 改了名：在提交訊息加獨立一行 {lines}（新 job 要綠，而且列得出原失敗測試；"
                f"搬到別支 workflow 就寫 `<檔名>.yml:<新名>`）；沒改名就把它加回來跑綠{after}")
    if ev.gap_kind == "system":
        lost = "、".join(ev.gap_names or ev.failed_jobs[:1])
        return (f"job「{lost}」換了平台：在哪個平台紅就要那個平台的綠。讓它回原本的平台跑綠就自動"
                f"結案{after}")
    if ev.gap_kind == "lost":
        return (f"修好後會跑的測試少了 {'、'.join(ev.gap_names[:5])}：加回去跑過就自動結案；確認是"
                f"刻意拿掉的就下判定（收下時把少掉的名字寫進紀錄）：`{verdict('')}`{after}")
    if ev.gap_kind == "steps":
        lost = ev.gap_names or ev.failed_steps[:1]
        said = "".join(f" step={name} => <新名>" for name in lost)
        return (f"步驟改了名：在提交訊息加獨立一行 {_renames(issue, lost)}，或 `{verdict(said)}`"
                f"{after}")
    if ev.gap_kind == "home":
        where = platforms.named(ev.gap_names)
        more = "（一支涵蓋不了全部平台時 `run=` 用逗號串多支）" if len(ev.gap_names) > 1 else ""
        return (f"略過理由說它只屬於 {where}，用那個平台的綠作證："
                f"`{verdict(f' run=<{where} 上逐支列出它通過的 main 綠 run 編號>')}`{more}{after}")
    if ev.gap_kind == "folded":
        return ("跑它的 pytest 指令加 `--no-fold-skipped`，略過才會逐支列名；之後同一支 job 的"
                f" main 綠自動結案。已改寫成別支測試就："
                f"`{verdict(' test=<修復提交裡的新測試名>')}`{after}")
    if ev.gap_kind in ("gone", "skipped"):
        more = ""
        if ev.gap_kind == "skipped":
            more = ("。若它本來就只屬於別的平台：在略過理由最前面標 [WINDOWS-NATIVE-ONLY]／"
                    "[MAC-NATIVE-ONLY]／[POSIX-NATIVE-ONLY]，"
                    "上 main 後在判定加 run=那個平台的綠 run")
        return (f"讓原測試在同一支 job 真的跑過並通過；已改寫成別支測試就："
                f"`{verdict(' test=<修復提交裡的新測試名>')}`{after}{more}")
    if ev.failed_tests:
        auto = (f"本群{ONLY_ROOTED}：" if ONLY_ROOTED in item.reason else
                "修復上 main 後，下一支逐支列出這些測試通過的 main 綠 run 會自動結案；已經有這樣"
                "的 run（要跟紅的 job 同一個平台）：")
        stuck = _stuck(item, verdict) if ev.gap_kind == "unproven" else ""
        return f"{auto}`{verdict(' run=<那支 main 綠 run 的編號>')}`{stuck}{after}"
    step = f" step={ev.failed_steps[0]}" if ev.failed_steps else ""
    return (f"修好了：`{verdict(step)}`（修復提交要在 main 上，且不能只改文件或事件帳）；"
            f"暫時故障：`{rerun(item)}`，轉綠就自動結案{after}")
