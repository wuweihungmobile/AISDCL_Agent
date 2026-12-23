"""有沒有人在工作（無人修復起窗前的判定；APD §21.12 四）。

WHY 獨立一檔：判定範圍（全部 worktree、子目錄、子代理）與派修流程是兩件事，量不到一律不起窗。
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from .ghio import Runner, default_runner, parse_ts

IDLE_HOURS = 2


def interactive_state(root: Path, now: datetime, projects_dir: Path | None = None,
                      ignore: Callable[[dict], bool] | None = None, *,
                      projects_root: Path | None = None, run: Runner = default_runner) -> str:
    """有沒有人在工作：`""`＝沒有｜`interactive_active`｜`activity_unknown`（量不到，不起窗）。

    互動視窗＝逐字稿有真人提示（`claude -p` 沒有）；「真實工作」＝近 2 小時內有真人提示、主控做過
    非唯讀非監督的工具呼叫，或它的子代理有任何對話記錄（主控等子代理時自己不寫東西）。判準看記錄
    時間戳；mtime 只用來略過不可能有新記錄的舊檔。範圍＝本 repo 全部 worktree 與其子目錄。"""
    cutoff = now - timedelta(hours=IDLE_HOURS)
    try:
        dirs = [projects_dir] if projects_dir else _project_dirs(root, projects_root, run)
        if not dirs or not all(d.is_dir() for d in dirs):
            return "activity_unknown"
        for base in dirs:
            if _session_active(base, cutoff, ignore) or _subagent_active(base, cutoff):
                return "interactive_active"
    except (OSError, subprocess.SubprocessError):
        return "activity_unknown"
    return ""


def _project_dirs(root: Path, projects_root: Path | None, run: Runner) -> list[Path]:
    """本 repo 全部 worktree（含其子目錄開的視窗）的逐字稿目錄；列不出 worktree 回空。
    目錄名＝工作目錄的非英數字元換成 `-`（超過 200 字元的部分被 harness 換成雜湊）；同前綴的鄰居
    資料夾會一起算進來（多算＝少起窗，是安全方向）。"""
    from lib import platform_utils  # noqa: PLC0415

    rc, out, _err = run(["git", "-C", str(root), "worktree", "list", "--porcelain"])
    trees = [ln.removeprefix("worktree ") for ln in out.splitlines() if ln.startswith("worktree ")]
    if rc != 0 or not trees:
        return []
    slugs = {re.sub(r"[^A-Za-z0-9]", "-", str(Path(t).resolve())).lower()
             for t in [str(root), *trees]}
    base = projects_root or platform_utils.claude_home() / "projects"
    if not base.is_dir():
        return []
    return [d for d in base.iterdir() if d.is_dir() and any(
        d.name.lower() == s or d.name.lower().startswith(s[:200] + "-") for s in slugs)]


def _session_active(base: Path, cutoff: datetime,
                    ignore: Callable[[dict], bool] | None) -> bool:
    from lib import transcript_activity  # noqa: PLC0415

    for path in base.glob("*.jsonl"):
        if path.stat().st_mtime < cutoff.timestamp():
            continue
        prompts = transcript_activity.all_human_prompts(path)
        if not prompts:
            continue
        stamps = (parse_ts(p["at"]) for p in prompts)
        if any(s is not None and s >= cutoff for s in stamps) or transcript_activity.worked_since(
                path, cutoff.isoformat(), ignore=ignore):
            return True
    return False


def _subagent_active(base: Path, cutoff: datetime) -> bool:
    """`<sid>/subagents/**.jsonl` 近 2 小時有對話記錄；母 session 是 `claude -p`（沒有真人提示）
    者不算，母逐字稿不在＝分不出、算有人。"""
    from lib import transcript_activity  # noqa: PLC0415

    headless: dict[str, bool] = {}
    for path in base.glob("*/subagents/**/*.jsonl"):
        if path.stat().st_mtime < cutoff.timestamp():
            continue
        sid = path.relative_to(base).parts[0]
        if sid not in headless:
            parent = base / f"{sid}.jsonl"
            headless[sid] = parent.is_file() and not transcript_activity.all_human_prompts(parent)
        if headless[sid]:
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("type") in ("assistant", "user"):
                stamp = parse_ts(row.get("timestamp"))
                if stamp is not None and stamp >= cutoff:
                    return True
    return False
