"""人和主控都要離開時叫一次 `openitems kick`（TCS-WorkProgress REQ-WP-109；DES §5.6）。

三個呼叫點（keepwarm 判 `cap`、`park --done`、`handoff --spawn` 成功）共用本檔：以子行程
`python tools/openitems.py --root <根> kick`、逾時 30 秒。**只出聲、永不改原指令的 rc 與末行判決**：
結果一行（`kick=ok n=<N>`／`kick=failed`）寫 stderr 並落痕跡，失敗與逾時一律吞掉。

WHY 只在 `env is os.environ`（真行程）時才外呼：測試與沙盒自己給 `env` 字典時不得碰真實 OIR 與排程器
（外呼會重排真正的排隊項）；要驗呼叫點就注入 `runner`。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import switch

_REPO = Path(__file__).resolve().parents[3]
TIMEOUT_SECONDS = 30
_OK = re.compile(r"kick=ok n=(\d+)\s*$")


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return proc.returncode, proc.stdout or ""


def kick(site: str, *, env=None, runner=None, repo: Path | None = None, err=None) -> str:
    """回結果行（`kick=ok n=<N>`／`kick=failed`／`kick=skipped`）；不拋、不改呼叫端 rc。"""
    env = os.environ if env is None else env
    if runner is None and env is not os.environ:
        return "kick=skipped"
    root = Path(repo) if repo is not None else Path(env.get("CLAUDE_PROJECT_DIR") or _REPO)
    argv = [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(root), "kick"]
    try:
        rc, out = (runner or _run)(argv)
    except Exception:  # noqa: BLE001 — 呼叫點的判決不得被 kick 的任何失敗改寫
        rc, out = 1, ""
    last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "")
    hit = _OK.search(last)
    line = f"kick=ok n={hit.group(1)}" if rc == 0 and hit else "kick=failed"
    switch.trace("oi_kick", site=site, result=line)
    print(f"OIR {line}（{site}）", file=err or sys.stderr, flush=True)
    return line
