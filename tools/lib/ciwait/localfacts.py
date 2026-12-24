"""修紅卡在本機的哪一步：派修排程沒裝、修好合不進去、修好沒推（APD §21.12 十一）。

WHY：看板只看得到 GitHub，分不出「沒人修」和「修好還沒推」（QA S2 情境 ③）。只列名、不改變判決；
由 `ci_wait --board-check` 在背景算好寫進快取，收工關與簡報照印。任何一項查不到就說查不到。
"""

from __future__ import annotations

import contextlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from . import gate, repair, repairfix, stopgate
from .ghio import parse_ts

#: 修正停在本機超過這麼久就列名。
STUCK = timedelta(hours=2)


def unpushed(root: Path, now: datetime) -> str:
    """本機 main 領先 GitHub 的最舊一筆提交滿 `STUCK` ⇒ 列名。"""
    rows = gate._git(root, "log", "--format=%H %cI", "origin/main..main").split("\n")  # noqa: SLF001
    rows = [r for r in rows if r]
    oldest = min((at for r in rows if (at := parse_ts(r.split(" ", 1)[1]))), default=None)
    if oldest is None or now - oldest <= STUCK:
        return ""
    fixes = gate.claims(root, "origin/main", "main")
    tail = f"，內含修紅 {'、'.join(f'#{n}' for n in fixes)}" if fixes else ""
    return f"本機 main 有 {len(rows)} 筆沒推上 GitHub，最舊 {oldest:%m-%d %H:%M}{tail}"


def unmerged(root: Path, now: datetime, trace: list[dict]) -> list[str]:
    """帶 `CI-Fix` 的分支最近一次合入不是 ok 且滿 `STUCK` ⇒ 列名。"""
    last = {str(r.get("branch")): r for r in trace if r.get("step") == "end"}
    out = []
    for branch, row in sorted(last.items()):
        at = parse_ts(row.get("ts"))
        if row.get("verdict") in ("ok", "noop") or at is None or now - at <= STUCK:
            continue
        if fixes := gate.claims(root, "main", branch):
            out.append(f"修紅分支 {branch}（{'、'.join(f'#{n}' for n in fixes)}）"
                       f"合不進去：{row.get('verdict')}，{at.astimezone():%m-%d %H:%M}")
    return out


def merge_trace() -> list[dict]:
    """合入管線的痕跡檔（`~/.autosdd/autopilot/merge.jsonl`；只讀資料檔，不 import 那個套件）。"""
    home = os.environ.get("AUTOSDD_AUTOPILOT_HOME", "").strip()
    path = (Path(home) if home else Path.home() / ".autosdd") / "autopilot" / "merge.jsonl"
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                rows.append(json.loads(line))
    except OSError:
        return []
    return [r for r in rows if isinstance(r, dict)]


def dispatcher(root: Path, now: datetime, backend: object) -> str:
    """派修排程在不在；缺席＝沒有人會自動來修。"""
    rc, line = repair.schedule("status", backend, root, now)
    return "" if rc == 0 else f"派修排程不在（{line}）；安裝：ci_wait.py --board-dispatch-install"


def collect(root: Path, now: datetime, backend: object) -> list[str]:
    """`backend`＝本機排程後端（由 CLI 給）。"""
    repairfix.settle(stopgate.trace_dir(), lambda base, n: n in gate.claims(root, base, "main"))
    found = [unpushed(root, now), *unmerged(root, now, merge_trace())]
    try:
        found.append(dispatcher(root, now, backend))
    except Exception as exc:  # noqa: BLE001 — 排程器各平台例外不一；查不到要說，不得讓對帳整支失敗
        found.append(f"派修排程查不到：{type(exc).__name__}")
    return [x for x in found if x]
