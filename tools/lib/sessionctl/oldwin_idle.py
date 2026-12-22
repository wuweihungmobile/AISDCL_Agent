"""舊視窗關閉條件② 的「這個視窗還在幹活嗎」判準（自 `oldwin` 拆出守 LOC 線）。

`oldwin.eligible`／`recheck` 共用 `is_idle_status`：登記檔 status 只是輔助，事實面看行程樹。
"""
from __future__ import annotations

from . import procstop, roster

#: harness 自己常駐的子行程映像（實查 idle 視窗：conhost.exe＝主控台宿主、claude.exe＝rg 搜尋
#: 伺服器）。其餘（cmd／pwsh／python／bash…）一律視為真有在跑的 shell，寧可不關也不誤殺。
_HARNESS_RESIDENT_CHILDREN = frozenset({"conhost", "claude"})


#: 行程樹裡只是外殼的映像（harness 的背景 shell＝cmd→pwsh，真命令在子行程的命令列上）。
_SHELL_WRAPPERS = frozenset({"cmd", "pwsh", "powershell"})


def _image(proc: dict) -> str:
    return str(proc.get("name") or "").lower().removesuffix(".exe")


def _is_support_tree(proc: dict, children_of, depth: int = 0) -> bool:
    """這棵子樹是不是「只有監督／保溫」（`sessionctl.py watch`／`keepwarm`，隨行程樹結束不算忙）。
    外殼（cmd／pwsh）自己的命令列不含使用者指令（harness 走環境變數帶腳本）⇒ 只看它的子行程：
    conhost 忽略、其餘全部都得是監督／保溫才成立；沒有子行程的外殼、量不到、認不得的命令一律當
    在幹活（寧可不關）。"""
    if _image(proc) == "conhost":
        return True
    if _image(proc) not in _SHELL_WRAPPERS:
        cmd = str(proc.get("cmd") or "")
        return bool(roster.WATCH_CMD_RE.search(cmd) or roster.KEEPWARM_CMD_RE.search(cmd))
    kids = None if depth >= 4 else children_of(int(proc["pid"]))
    kids = [k for k in kids or [] if _image(k) != "conhost"]
    return bool(kids) and all(_is_support_tree(k, children_of, depth + 1) for k in kids)


def is_idle_status(row: dict, children_of, evidence: dict, *, quiet: bool = True,
                   settled: bool = True) -> bool:
    """條件② 的 status 判準（`eligible` 與 `recheck` 共用的唯一函式，OI-20261218-015／018）。
    WHY：harness 登記檔 status 實查值域有 idle／busy／shell／waiting（waiting＝停在對話框，例如
    撞額度後的 `/rate-limit-options` 選單或「到點自動續接」的等待）。它只是
    輔助：`idle` 直接成立、`busy`（回合進行中）直接不成立；其餘（含缺欄與沒見過的值，避免舊窗永遠
    關不掉）改看事實——名冊與逐字稿無在跑項（`quiet`）、行程樹無存活的工作子行程（常駐與
    監督／保溫 shell 不算）；`shell` 以外再要求逐字稿對話已靜止超過安靜窗（`settled`）。
    列舉失敗＝量不到＝不成立。"""
    status = row.get("status")
    if status == "idle":
        return True
    if status == "busy" or not quiet:
        return False
    if status != "shell" and not settled:
        evidence["transcript_not_settled"] = True
        return False
    lookup = children_of or procstop.child_processes
    kids = lookup(int(row["pid"]))
    if kids is None:
        evidence["children_unknown"] = True
        return False
    live = [k for k in kids if _image(k) not in _HARNESS_RESIDENT_CHILDREN
            and not _is_support_tree(k, lookup)]
    if live:
        evidence["live_children"] = [{"pid": k["pid"], "name": k.get("name")} for k in live]
        return False
    evidence[f"status_{status or 'missing'}_no_child"] = True
    return True
