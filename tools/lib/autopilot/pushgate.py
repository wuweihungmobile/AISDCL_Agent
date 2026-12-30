"""`autopilot push`＋推送範圍棘輪的 pre-push 入口（APD §4；REQ-AP-G1-01、G1-02）。

判決只讀 `sessionctl quota --json` 的 `action`（QV 設計）；淨額棘輪比的是 pre-push stdin 的
`<local_sha>` 對 `<remote_sha>`（不讀工作樹、不讀 HEAD）；帳本變更在尾端單一提交（`ledgersplit`）⇒
淨額 > 0 時 `prefix`＝尾端提交的父提交，先推修復本體、帳本尾端留本地。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import carrier as cr
from . import cifail, outcome, redgate
from .ledgersplit import is_ledger
from .locks import SUITE_TIMEOUT_SECONDS

ZERO = "0" * 40
LEDGER_REL = "docs/06_quality/AutoSDD_Defect_Log.md"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def net_problems(root: Path, local: str, base: str, ref: str = "") -> list[str]:
    """推送範圍淨額棘輪（回問題清單；空＝放行）。pre-push 逐 ref 與 `push` 共用同一個判準。"""
    import check_defect_log_crossref as m  # tools/ 在 sys.path（`tools/autopilot.py` 所在）
    from lib import ledger_closing_guards as lcg

    keys = {lcg.PHASE_ENV: "push", lcg.LOCAL_ENV: local, lcg.BASE_ENV: base, lcg.REF_ENV: ref}
    saved = {k: os.environ.get(k) for k in keys}
    os.environ.update(keys)
    try:
        return lcg.net_new_vs_closed_problems(
            root,
            root / LEDGER_REL,
            {},
            m._table_layout,
            m._row_cells,
            m._classify,
            m._ROW_RE,
            m._ID_RE,
            block=True,
        )
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def ratchet_cli(argv: list[str], root: Path) -> int:
    """pre-push 逐 ref 呼叫一次：環境已帶 PHASE／LOCAL／BASE／REF；local 全零（刪 ref）跳過。"""
    local = os.environ.get("AUTOSDD_NET_RATCHET_LOCAL", "")
    base = os.environ.get("AUTOSDD_NET_RATCHET_BASE", "")
    if not local or local == ZERO:
        return 0
    problems = net_problems(root, local, base, os.environ.get("AUTOSDD_NET_RATCHET_REF", ""))
    for p in problems:
        print(f"[pre-push ratchet] ❌ {p}", file=sys.stderr)
    return 1 if problems else 0


def prefix_for(g: cr.Git, head: str, base: str) -> str | None:
    """尾端提交是純帳本提交 ⇒ 它的父提交；否則 `None`（帳本未剝離，不推任何一點）。"""
    files = [
        p
        for p in g.out(
            "-c",
            "core.quotepath=false",
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            "-z",
            head,
        ).split("\0")
        if p
    ]
    if not files or not all(is_ledger(p) for p in files):
        return None
    parent = g.out("rev-parse", f"{head}^")
    return parent if parent and parent != base else None


#: 這幾種判決照推（OI-20261230-003；APD §4 步 1）：推送本身不吃額度，
#: 要防的只是「推了、CI 紅了卻沒額度修」。
#: NODISPATCH＝不派新代理、主控自己的工作照做；WAIT_RESET＝等待上限內就重置，比一輪 CI 還早。
#: PARK／HALT_WEEKLY（離重置還久）與 UNKNOWN（判不出）不推。
PUSH_ACTIONS = ("CONTINUE", "NODISPATCH", "WAIT_RESET")


def quota_action(root: Path) -> str:
    """`sessionctl quota --json` 的 `action`；取不到一律 `UNKNOWN`（不推）。"""
    import json

    proc = subprocess.run(
        [sys.executable, str(root / "tools" / "sessionctl.py"), "quota", "--json"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=_NOWIN,
    )
    try:
        return str(json.loads(proc.stdout.strip().splitlines()[-1]).get("action", "UNKNOWN"))
    except (ValueError, IndexError, AttributeError):
        return "UNKNOWN"


write_brief = outcome.write_brief  # 任務書寫檔只有 outcome 一家；舊名保留給既有呼叫點


def _preflight(fn: Callable, main: Path, base: str, target: str, must: tuple[str, ...],
               emit: Callable[[str], object]) -> bool:
    """在 main 工作樹推預跑分支：pre-push 照跑，所以牆鐘上限與全套同源。"""
    res = fn(main, base, target, main=main, must=must, push_timeout=SUITE_TIMEOUT_SECONDS)
    for line in res.detail:
        emit(line)
    emit(f"[ci-preflight] state={res.state} reason={res.reason or 'none'}")
    return res.state == "green"


def push(
    *,
    main: Path,
    remote_ref: str = "main",
    home: Path | None = None,
    dry_run: bool = False,
    quota_fn: Callable[[Path], str] | None = None,
    prepush_fn: Callable[[Path, str, str], tuple[int, list[str]]] | None = None,
    push_fn: Callable[[Path, str], int | tuple[int, str]] | None = None,
    ci_fn: Callable[[Path, str], cifail.CiOutcome | int] | None = None,
    ci_ctx: cifail.CiContext | None = None,
    emit: Callable[[str], object] | None = None,
    gate_fn: Callable[[Path, str, Callable[[str], object]], int] | None = None,
    preflight_fn: Callable | None = None,
    refresh_fn: Callable[[Path, Callable[[str], object]], object] | None = None,
    no_wait: bool = False,
    nap: Callable[[float], object] = time.sleep,
) -> tuple[str, str]:
    """回 `(verdict, 末行)`。`*_fn` 為測試縫；預設走真 sessionctl／pre-push／git push／ci_wait。
    `ci_fn` 回 `CiOutcome`（或舊式整數 rc）；CI 終態的處置（立案、末行）全在 `cifail.settle`。"""
    g = cr.Git(main)
    act = (quota_fn or quota_action)(main)
    if act not in PUSH_ACTIONS:
        return "not_continue", outcome.line("PUSH", "not_continue", action=act)
    head = g.out("rev-parse", "HEAD")
    base = g.out("rev-parse", "--verify", "-q", f"origin/{remote_ref}") or ZERO
    if head == base:
        return "nothing", outcome.line("PUSH", "nothing")
    target, briefs, prefix = head, [], None
    net = net_problems(main, head, base, f"refs/heads/{remote_ref}")
    if net:
        prefix = prefix_for(g, head, base)
        added = sorted(
            {
                i
                for p in net
                for i in re.findall(r"DEF-\d+-\d+", p.split("新增：")[-1].split("；")[0])
            }
        )
        briefs = [
            str(
                write_brief(
                    home, "fix", f"同輪修復任務書 {i}", [f"帳本列 {i}（淨額棘輪：推送範圍）"]
                )
            )
            for i in added
        ]
        if prefix is None:
            return "net_positive", outcome.line(
                "PUSH", "net_positive", briefs=len(briefs), prefix="none"
            )
        target = prefix
    if remote_ref == "main":  # 只守 main：預跑分支正是用來證明「修好了」的，不能擋
        ask = gate_fn or partial(redgate.ask, "push")
        refresh = refresh_fn or (None if gate_fn else redgate.refresh_board)
        if refresh is not None and not dry_run:
            refresh(main, emit or print)
        gate_rc = ask(main, target, emit or print)
        # 修紅的提交還沒在這個 SHA 上驗過（合入後又多了提交、或直接提交在 main）：先預跑再問一次
        if gate_rc == redgate.BLOCKED and preflight_fn is not None and not dry_run:
            must = redgate.push_fix_targets(main, target)
            if must and _preflight(preflight_fn, main, base, target, must, emit or print):
                gate_rc = ask(main, target, emit or print)
        if gate_rc != 0:
            return "red", outcome.line("PUSH", "red", legs="ci_red_gate", gate_rc=gate_rc)
    if prepush_fn is not None:
        rc, legs = prepush_fn(main, target, base)
        if rc != 0:
            brief = write_brief(home, "fix", "pre-push 紅", legs or [f"rc={rc}"])
            return "red", outcome.line("PUSH", "red", brief=brief)
    if dry_run:
        return ("net_positive" if net else "ok"), outcome.line(
            "PUSH",
            "net_positive" if net else "ok",
            briefs=len(briefs),
            prefix=prefix or "none",
            dry_run=1,
        )
    pushed = (push_fn or partial(_git_push, remote_ref=remote_ref))(main, target)
    rc, tail = pushed if isinstance(pushed, tuple) else (pushed, "")
    if rc != 0:  # D-4：git／pre-push 的輸出尾段必須帶出，否則診斷得靠人重跑一次全套
        tail_lines = tail.splitlines()
        brief = write_brief(
            home, "fix", "git push 失敗", [f"sha={target} rc={rc}", *(tail_lines or ["（無輸出）"])]
        )
        for ln in tail_lines:
            (emit or (lambda _s: None))(ln)
        return "push_failed", outcome.line("PUSH", "push_failed", sha=target, rc=rc, brief=brief)
    ci_tag: dict[str, str] = {}
    if no_wait:
        tracked = cifail.track_unwatched(main, target, home=home, ctx=ci_ctx, nap=nap)
        if not net:
            return tracked.verdict, tracked.line
        ci_tag = {"ci": "pending", "oi": tracked.line.split("oi=")[1].split()[0]}
    elif ci_fn is not None:
        settled = cifail.settle(
            main, target, cifail.as_outcome(ci_fn(main, target)), home=home, ctx=ci_ctx
        )
        if settled.verdict != "ok":
            return settled.verdict, settled.line
        ci_tag = {"ci": settled.ci}
    verdict = "net_positive" if net else "ok"
    return verdict, outcome.line(
        "PUSH", verdict, sha=target, briefs=len(briefs), prefix=prefix or "none", **ci_tag
    )


PUSH_TAIL_LINES = 60


def _git_push(root: Path, sha: str, remote_ref: str = "main") -> tuple[int, str]:
    """`git push` 回 (rc, 輸出尾段)；牆鐘上限與全套同源（pre-push 會在這一步跑完整全套）。
    `remote_ref` 預設 main；E2E 載具推一次性分支 `ci-e2e/<時戳>` 時才不同。"""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "push", "origin", f"{sha}:refs/heads/{remote_ref}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUITE_TIMEOUT_SECONDS,
            creationflags=_NOWIN,
        )
    except subprocess.TimeoutExpired:
        return 124, f"git push 逾時（> {SUITE_TIMEOUT_SECONDS} 秒）"
    text = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, "\n".join(text.splitlines()[-PUSH_TAIL_LINES:])
