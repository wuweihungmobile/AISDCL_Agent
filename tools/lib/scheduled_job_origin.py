"""排程工作是哪一份 checkout 種的（OI-20261218-013）。

WHY：排程器是全機共用的，全套的洩漏圍籬只看「期間新增的 `AutoSDD_*`」；同機另一個 worktree 正在
跑測試或 realverify 案例時，它種的工作會被算到本次全套頭上（2026-12-18 哨兵 92b4dfcc、
2026-12-23 實見另兩包的沙盒 `HandoffSpawn`／`OpenItemSbx`）。工作定義裡的路徑指向別的
worktree＝不是本行程樹種的。讀不到定義或看不出歸屬 ⇒ 仍算本次的（量不到不脫罪）。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _capture(argv: list[str]) -> str:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, errors="replace",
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


def worktree_roots(repo: Path = _REPO) -> list[str]:
    """本 repo 全部 worktree 根；第一個是主工作樹。"""
    listing = _capture(["git", "-C", str(repo), "worktree", "list", "--porcelain"])
    return [ln.split(" ", 1)[1] for ln in listing.splitlines() if ln.startswith("worktree ")]


def _norm(text: str) -> str:
    return str(text).replace("\\", "/").rstrip("/").lower()


def planted_elsewhere(definition: str, own_root: str, roots: list[str]) -> bool:
    """定義裡有別的 worktree 的路徑、且沒有本樹的路徑 ⇒ 別處種的。

    主樹的 `.venv` 不算證據：沒有自己 venv 的 worktree 借用它。
    """
    if not roots:
        return False
    text, own = _norm(definition), _norm(own_root)
    text = text.replace(f"{_norm(roots[0])}/.venv/", "<shared-venv>/")
    owners = {root for root in sorted(map(_norm, roots), key=len, reverse=True)
              if f"{root}/" in text}
    return bool(owners) and own not in owners


def foreign_jobs(labels: list[str]) -> set[str]:
    """`labels` 中由本 repo 其他 worktree 種下者。"""
    roots = worktree_roots()
    return {label for label in labels
            if planted_elsewhere(job_definition(label), str(_REPO), roots)}
