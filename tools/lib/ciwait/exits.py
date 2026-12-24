"""每一種擋的確切出路：把這一筆的 Issue、run、步驟、workflow 填好，照做就通（APD §21.12 十一；§9.13
(k)）。

WHY：守衛擋得住、但提示寫的指令照做不通，等於鎖死（S9 P2-5：沒有測試名的紅，提示卻叫人補 `run=`）。
這裡只產生文字，不判斷放不放行；`rooted.py` 收得下什麼，這裡就印什麼（測試逐條照印出來的指令執行）。
"""

from __future__ import annotations

from .model import Item, State

_VERDICT = 'python tools/ci_wait.py --board-verdict {issue} rooted --proof "<修復提交>{more}"'
#: 只在排程或手動時跑的紅：推上 main 不會觸發它。
_BY_HAND = ("schedule", "workflow_dispatch")


def workflow_file(item: Item) -> str:
    return item.run.path.split("@")[0].rsplit("/", 1)[-1]


def dispatch(item: Item) -> str:
    """推送觸發不到的紅，修好之後要自己派哪一支；推送會觸發的回空字串。"""
    if item.run.event not in _BY_HAND:
        return ""
    more = " -f wait_sec=60" if workflow_file(item) == "ci-red-relay.yml" else ""
    return f"gh workflow run {workflow_file(item)} --ref main{more}"


def rerun(item: Item) -> str:
    """同一個提交重跑一次：轉綠就證明是暫時故障，看板自動結案。"""
    failed = " --failed" if item.run.conclusion in ("failure", "timed_out") else ""
    return f"gh run rerun {item.run.id}{failed}"


def way_out(item: Item) -> str:
    """這一筆要怎麼離開看板。"""
    ev, run = item.evidence, item.run
    issue = ev.issue or "<Issue>"

    def verdict(more: str) -> str:
        return _VERDICT.format(issue=issue, more=more)

    if run.conclusion == "action_required":
        return f"到 {run.url or f'run {run.id}'} 核准或取消（這是本 repo 的分支，不是外部 PR）"
    if not ev.collected:
        return "等守護下一趟取證，或在本機跑 `python tools/ci_wait.py --board-tick`"
    if item.state is State.RERUN:
        return f"等重跑的結果；一直沒重跑就自己發：`{rerun(item)}`"
    sent = dispatch(item)
    after = f"；它只在排程或手動時跑，修復上 main 後要自己派：`{sent}`" if sent else ""
    if not ev.failed_jobs:
        return (f"這支一個 job 都沒起來：修好 {workflow_file(item)} 的提交帶 `CI-Fix: #{issue}`，"
                f"同一支 workflow 在候選提交上全綠就放行，上 main 跑綠後自動結案{after}")
    if ev.gap_kind == "no-job":
        return (f"job 改了名：在提交訊息加一行 `CI-Fix: #{issue} {ev.failed_jobs[0]} => <新名>`"
                f"（新 job 要綠，而且列得出原失敗測試）；沒改名就把它加回來跑綠{after}")
    if ev.gap_kind == "steps":
        return (f"步驟改了名：在提交訊息加一行 `CI-Fix: #{issue} {ev.failed_steps[0]} => <新名>`，"
                f"或 `{verdict(f' step={ev.failed_steps[0]} => <新名>')}`{after}")
    if ev.gap_kind in ("gone", "skipped"):
        return (f"讓原測試在同一支 job 真的跑過並通過；已改寫成別支測試就："
                f"`{verdict(' test=<修復提交裡的新測試名>')}`{after}")
    if ev.failed_tests:
        return (f"修復上 main 後，下一支逐支列出這些測試通過的 main 綠 run 會自動結案；"
                f"已經有這樣的 run：`{verdict(' run=<那支 main 綠 run 的編號>')}`{after}")
    step = f" step={ev.failed_steps[0]}" if ev.failed_steps else ""
    return (f"修好了：`{verdict(step)}`（修復提交要在 main 上，且動到 .md 以外的檔）；"
            f"暫時故障：`{rerun(item)}`，轉綠就自動結案{after}")
