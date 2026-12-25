"""期間新增的排程是不是「別人活著的 realverify 租約」種的（OI-20261218-013）。

WHY：排程器全機共用，全套的洩漏圍籬只看「期間新增的 `AutoSDD_*`」；同機另一支 realverify
案例正在跑時，它的沙盒排程會被算到本次全套頭上（2026-12-23 02:25 合入全套因此判死）。
放行要三件同時成立：工作（名稱或定義）指到某份租約帳登記的東西、該帳的持有行程活著且建立
時間相符、持有者不在本行程樹裡。持有者已死的殘留、自己行程樹種的、查無租約的，照舊判死。
只讀租約帳，不匯入 realverify 套件（同 `sessionctl/realverify_orphans.py`）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import sandbox_scope

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def lease_dir() -> Path:
    return Path.home().joinpath(".autosdd", "realverify_leases")  # 測試以 mock.patch.object 換掉


def _capture(argv: list[str]) -> str:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace",
                              timeout=60, check=False, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout if proc.returncode == 0 else ""


def job_definition(label: str) -> str:
    """工作的完整定義文字（Windows＝工作 XML；macOS＝plist）；讀不到回空字串。"""
    if os.name == "nt":
        return _capture(["schtasks", "/query", "/tn", label, "/xml"])
    try:
        plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
        return plist.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _parent_of(pid: int) -> int:
    if os.name == "nt":
        sys.path.append(str(Path(__file__).resolve().parents[1]))  # tools/：裸名會載到入口檔
        from lib.sessionctl import winproc  # noqa: PLC0415 — lazy：只有圍籬真的抓到新工作才用

        return dict(winproc.WinApi().snapshot()).get(pid, 0)
    out = _capture(["ps", "-o", "ppid=", "-p", str(pid)]).strip()
    return int(out) if out.isdigit() else 0


def in_own_tree(pid: int, root: int | None = None, parent_of=_parent_of) -> bool:
    """`pid` 是不是 `root`（預設本行程）或它的後代。"""
    root, seen = os.getpid() if root is None else root, set()
    while pid and pid not in seen:
        if pid == root:
            return True
        seen.add(pid)
        pid = parent_of(pid)
    return False


def _owner_alive(row: dict, probe) -> bool:
    """持有行程活著且建立時間對得上（pid 被重用不算）；只有一邊量不到 ⇒ 當作驗不過。

    POSIX 的 `proc_probe` 結構上量不到建立時間，租約帳同源也是空 ⇒ 兩邊皆空只看存活。"""
    alive, started = probe(row.get("owner_pid"))
    if started is None and row.get("owner_started") is None:
        return alive
    try:
        gap = datetime.fromisoformat(started) - datetime.fromisoformat(row["owner_started"])
    except (KeyError, TypeError, ValueError):
        return False
    return alive and abs(gap.total_seconds()) <= sandbox_scope._OWNER_START_TOLERANCE_SEC  # noqa: SLF001


def _tokens(row: dict) -> set[str]:
    """一列租約能拿來認排程的字串：登記的工作名、沙盒家目錄名、session id。"""
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    found = set()
    for raw in [row.get("ident"), *(meta.get("keys") or [])]:
        text = str(raw or "").removeprefix("sid:").replace("\\", "/").rstrip("/")
        name = text.rsplit("/", 1)[-1]
        if len(name) >= 12:  # `*`、短字不得拿來比對（會比中任何工作）
            found.add(name.lower())
    return found


def foreign_live_tokens(folder: Path | None = None, *, probe=sandbox_scope.proc_probe,
                        own=in_own_tree) -> set[str]:
    """「持有者活著且不在本行程樹」的租約帳裡登記的全部識別字串。"""
    tokens: set[str] = set()
    for path in sorted((folder or lease_dir()).glob("*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        verdicts: dict = {}
        for line in lines:
            try:
                row = json.loads(line)
                key = (row["owner_pid"], row.get("owner_started"))
            except (ValueError, KeyError, TypeError):
                continue  # 半截／壞列只略過這一列
            if key not in verdicts:
                verdicts[key] = _owner_alive(row, probe) and not own(row["owner_pid"])
            if verdicts[key]:
                tokens |= _tokens(row)
    return tokens


def foreign_leased(labels: list[str], folder: Path | None = None, *,
                   definition=job_definition, **seams) -> set[str]:
    """`labels` 中由「別人的活租約」種下者。"""
    tokens = foreign_live_tokens(folder, **seams)
    if not tokens:
        return set()
    found = set()
    for label in labels:
        haystack = f"{label}\n{definition(label)}".lower()
        if any(token in haystack for token in tokens):
            found.add(label)
    return found
