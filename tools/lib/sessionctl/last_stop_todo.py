"""「上次停在哪」的沒做完清單（OI-20261229-003）：未結項、還沒收的工作樹、斷掉的背景代理。

從 `last_stop.py` 拆出（單檔行數上限）。全部唯讀；量不到的照講，不靜默。
"""
from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import lost_window_facts as facts

_CMD = "python tools/sessionctl.py"


_PAIRS = dict(zip("（(【「『[{", "）)】」』]}", strict=True))
_BREAKS = "，。、；：,;／ "


def clip(title: str, limit: int = 30) -> str:
    """標題太長時在自然斷點截斷並加「…」，不留半個括號。"""
    if len(title) <= limit:
        return title
    cut, opened = title[:limit], []
    for at, char in enumerate(cut):
        if char in _PAIRS:
            opened.append(at)
        elif opened and char == _PAIRS[cut[opened[-1]]]:
            opened.pop()
    if opened and opened[0] > 0:
        cut = cut[:opened[0]]
    else:
        cut = cut[1:] if opened else cut
        at = max(cut.rfind(mark) for mark in _BREAKS)
        cut = cut[:at] if at >= limit // 2 else cut
    return cut.rstrip(_BREAKS + "-") + "…"


def backlog_summary(rows: list[dict] | None) -> tuple[int, list[str]] | None:
    """未結工作項清單 ⇒ `(數目, 前三項)`；量不到（`None`）照回 `None`。"""
    if rows is None:
        return None
    rows = sorted(rows, key=lambda i: (i.get("opened", ""), i["id"]))
    return len(rows), [f"{i['id']} {clip(str(i.get('title') or ''))}".strip() for i in rows[:3]]


def _backlog(_repo: Path) -> tuple[int, list[str]] | None:
    """預設取數＝既有子行程 `idlework.fetch_backlog`（套件之間不互相 import）；開場簡報由組合層
    `session_brief_oi` 傳入同行程版本，省一次子行程。"""
    from . import idlework  # noqa: PLC0415

    return backlog_summary(idlework.fetch_backlog())


def _git(repo: Path, *args: str, timeout: float = 10.0) -> list[str] | None:
    """一條唯讀 git；逾時就殺掉（不留執行緒拖住 hook 結束）。失敗／逾時 ⇒ `None`。"""
    if timeout <= 0:
        return None
    try:
        done = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(repo), "--no-optional-locks", *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    return [line for line in done.stdout.splitlines() if line.strip()]


Tree = tuple[str, int | None, int | None]


def _worktrees(repo: Path, budget: float = 0.9) -> list[Tree] | None:
    """`(工作樹名, 內容還沒進 main 的提交數, 未提交檔數)`；`None`＝時間內沒比完。

    提交數用 `git cherry`（比內容）：內容已換成別的提交進 main 的不算。兩個數都是 0 的樹不回。
    """
    listing = _git(repo, "worktree", "list", "--porcelain")
    if listing is None:
        return None
    trees: list[list] = []  # [路徑, HEAD sha, 分支名]
    for line in listing:
        key, _, value = line.partition(" ")
        if key == "worktree":
            trees.append([Path(value), "", ""])
        elif key == "HEAD" and trees:
            trees[-1][1] = value
        elif key == "branch" and trees:
            trees[-1][2] = value.removeprefix("refs/heads/")
    fmt = "--format=%(refname:short)\t%(ahead-behind:main)"
    ahead = {}
    for line in _git(repo, "for-each-ref", "refs/heads", fmt) or []:
        name, _, pair = line.partition("\t")
        ahead[name] = int(pair.split()[0]) if pair.split() else None
    deadline = time.monotonic() + budget

    def left() -> float:
        return deadline - time.monotonic()

    def dirty(row: list) -> int | None:
        status = _git(row[0], "status", "--porcelain", timeout=left())
        return None if status is None else len(status)

    def unmerged(row: list) -> int | None:
        _path, head, branch = row
        if ahead.get(branch) == 0:  # 領先 0 筆的不必比內容
            return 0
        cherry = _git(repo, "cherry", "main", branch or head, timeout=left())
        return None if cherry is None else sum(ln.startswith("+") for ln in cherry)

    with ThreadPoolExecutor(16) as pool:  # 先排完全部「未提交檔」再排內容比對：時間不夠先顧前者
        uncommitted = [pool.submit(dirty, row) for row in trees]
        compared = [pool.submit(unmerged, row) for row in trees]
    rows = [(row[0].name, c.result(), d.result())
            for row, c, d in zip(trees, compared, uncommitted, strict=True)]
    rows = [r for r in rows if r[1] != 0 or r[2] != 0]
    return sorted(rows, key=lambda r: (-(r[1] or 0), -(r[2] or 0), r[0]))


def _trees_text(rows: list[Tree] | None) -> tuple[str, str]:
    """`(長版, 短版)`；沒有要講的 ⇒ 兩個空字串。"""
    if rows is None:
        return "工作樹狀態量不到", "工作樹狀態量不到"
    known = [r for r in rows if (r[1] or 0) > 0 or (r[2] or 0) > 0]
    waiting = len(rows) - len(known)
    long, short = [], []
    if known:
        shown = "、".join(
            f"{n}（{'未合入待比對' if c is None else f'{c} 筆未合入'}、"
            f"{'未提交檔量不到' if d is None else f'{d} 個未提交檔'}）" for n, c, d in known[:3])
        long.append(f"{len(known)} 棵工作樹有東西沒收：{shown}" + ("…" if known[3:] else ""))
        short.append(f"{len(known)} 棵工作樹有東西沒收")
    if waiting:
        long.append(f"另有 {waiting} 棵工作樹待比對（精確比對：{_CMD} last-stop）")
        short.append(f"另有 {waiting} 棵待比對")
    return "；".join(long), "、".join(short)


def _broken(stop, env: Mapping, now: datetime) -> str:
    from . import oldwin  # noqa: PLC0415

    agents = facts.open_agents(stop.sid, stop.transcript, env, now.timestamp())
    shells = oldwin.bg_shells(stop.transcript)[0]
    if not agents and not shells:
        return ""
    ids = "、".join(a["id"][:8] for a in agents[:3])
    return (f"斷掉的背景代理 {len(agents)} 支" + (f"（{ids}）" if ids else "")
            + f"、背景工作 {len(shells)} 個")


def unfinished(stop, repo: Path, *, env: Mapping, now: datetime,
               backlog: Callable | None = None,
               worktrees: Callable | None = None) -> tuple[str, str]:
    """沒做完的 `(長版一行, 短版一行)`；量不到的照講。"""
    long, short = [], []
    try:
        got = (backlog or _backlog)(repo)
        if got is None:
            long.append("未結工作項量不到")
            short.append("未結項量不到")
        else:
            long.append(f"未結 {got[0]} 項" + (f"（前三：{'；'.join(got[1])}）" if got[1] else ""))
            short.append(f"未結 {got[0]} 項")
    except Exception as exc:  # noqa: BLE001 — 量不到要講出來
        long.append(f"未結工作項量不到（{type(exc).__name__}）")
        short.append("未結項量不到")
    try:
        for bucket, item in zip((long, short), _trees_text((worktrees or _worktrees)(repo)),
                                strict=True):
            if item:
                bucket.append(item)
    except Exception as exc:  # noqa: BLE001
        long.append(f"工作樹狀態量不到（{type(exc).__name__}）")
        short.append("工作樹狀態量不到")
    try:
        if found := _broken(stop, env, now):
            long.append(found)
    except Exception as exc:  # noqa: BLE001
        long.append(f"背景代理量不到（{type(exc).__name__}）")
    return "沒做完：" + "；".join(long) + "。", "沒做完：" + "、".join(short) + "。"
