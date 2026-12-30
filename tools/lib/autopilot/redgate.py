"""合入與推送問非綠守衛的唯一一處（APD §21.12 十一）。

判準只住 `lib/ciwait/gate.py`；套件之間不互相 import，所以走它的 CLI。起不來、逾時、認不得的 rc 一律
當判不出（3），不當放行。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

PASS, BLOCKED, UNKNOWN = 0, 1, 3
CLI = Path(__file__).resolve().parents[2] / "ci_wait.py"
# 外部模型代理的合入閘（PRD §4.8）：帶 External-Agent 尾行而沒有通過的複審就不准合。
EXTERNAL_GATE = CLI.with_name("external_agent.py")
EXTERNAL_GATE_TIMEOUT = 120
TIMEOUT_SECONDS = 600
#: 守衛印的「修紅宣告要驗哪幾支 workflow」（`gate.fix_workflows`）；`@dispatch`＝推送觸發不到。
_FIX_LINE = re.compile(r"^CI_FIX_WORKFLOWS=(\S+)$")


def ask(at: str, root: Path, tip: str, emit: Callable[[str], object], *, base: str = "",
        claim_only: bool = False, tree: Path | None = None) -> int:
    """`at`＝merge｜push；`root`＝主線工作樹（`gh` 靠它的 origin 認 repo）；`tree`＝候選提交所在的
    樹，與 `root` 不同時才給（合入用的 clone）。回 0 放行｜1 擋下｜3 判不出。"""
    argv = [sys.executable, str(CLI), "--red-gate", at, "--tip", tip,
            *(["--base", base] if base else []), *(["--claim-only"] if claim_only else []),
            *(["--tree", str(tree)] if tree else [])]
    try:
        got = subprocess.run(argv, cwd=root, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                             stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        emit(f"CI_RED_GATE=unknown at={at} reason=判準起不來_{type(exc).__name__}")
        return UNKNOWN
    for line in (got.stdout + got.stderr).splitlines():
        emit(line)
    return got.returncode if got.returncode in (PASS, BLOCKED) else UNKNOWN


def refresh_board(root: Path, emit: Callable[[str], object]) -> None:
    """問推送關之前補看板（`ci_wait --board-refresh`；不用補就只讀一行）。起不來不擋：守衛照判。"""
    try:
        got = subprocess.run([sys.executable, str(CLI), "--board-refresh"], cwd=root,
                             capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=TIMEOUT_SECONDS, check=False, stdin=subprocess.DEVNULL,
                             env={**os.environ, "PYTHONUTF8": "1"},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        emit(f"看板沒補成：{type(exc).__name__}")
        return
    for line in (got.stdout + got.stderr).splitlines():
        emit(line)


def fix_targets(said: list[str]) -> tuple[str, ...]:
    """候選帶 `CI-Fix` 時預跑必須跑到的 `<workflow 檔>[@dispatch]`；沒有回空。"""
    hits = [m.group(1) for s in said if (m := _FIX_LINE.match(s))]
    return tuple(x for x in hits[-1].split(",") if x) if hits else ()


def external_problems(main: Path, tip: str, base: str) -> list[str]:
    """外部模型代理的提交有沒有過複審；回擋下的說明，空＝放行。起不來與非 0 一律擋。"""
    argv = [sys.executable, str(EXTERNAL_GATE), "gate", "--repo", str(main), "--base", base,
            "--tip", tip]
    try:
        got = subprocess.run(argv, cwd=main, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=EXTERNAL_GATE_TIMEOUT, check=False,
                             stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ["外部複審閘：判不出"]
    if got.returncode == 0:
        return []
    return (got.stdout + got.stderr).splitlines() or ["外部複審閘：判不出"]


def merge_opening(main: Path, tip: str, base: str, emit: Callable[[str], object] = print,
                  ) -> tuple[list[str], dict[str, tuple[str, ...]]]:
    """合入開頭：`(擋下的說明, 給預跑的參數)`。判不出不在這裡擋（全套照跑，停在 ff 前）。
    放行時守衛的提醒（📣：最後要憑什麼放行、哪些紅會在合入期間過寬限）當場印，不等跑完才說。"""
    if problems := external_problems(main, tip, base):
        return problems, {}
    said: list[str] = []
    if ask("merge", main, tip, said.append, base=base, claim_only=True) == BLOCKED:
        return said or ["非綠守衛擋下"], {}
    for line in said:
        if line.startswith("📣"):
            emit(line)
    must = fix_targets(said)
    return [], {"must": must} if must else {}


def merge_final(main: Path, tip: str, base: str, clone: Path) -> tuple[int, list[str]]:
    """ff 之前：`(rc, 說明)`；非 0（含判不出）一律不准 ff。"""
    said: list[str] = []
    return ask("merge", main, tip, said.append, base=base, tree=clone), said


def push_fix_targets(main: Path, tip: str) -> tuple[str, ...]:
    """推送被擋時：候選帶的 `CI-Fix` 若對得上擋著的群，回預跑要跑到的 workflow；對不上回空。"""
    said: list[str] = []
    ok = ask("push", main, tip, said.append, claim_only=True) == PASS
    return fix_targets(said) if ok else ()
