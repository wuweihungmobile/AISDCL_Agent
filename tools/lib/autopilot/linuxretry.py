"""Linux 腿紅了就重跑一次，兩次都紅才算紅（REQ-AP-CI-06；APD §21.6）。

WHY：容器內各檔平行跑，機器忙時單支可能撞時限而假紅；預設是 gate（紅擋合入），所以要先把
負載造成的紅濾掉。重跑只重跑紅檔且一次一支；讀不到紅檔名（整個容器逾時、起不來）就整組重跑。
重跑**分不出**確定性的紅：那種紅兩次都紅，照擋。
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath

# 容器腳本的末行（`linuxleg._SCRIPT`）
_RED_LINE = re.compile(r"^linuxleg 紅檔：(.*)$", re.MULTILINE)

#: 跑一次容器；`(檔案清單, 平行度覆寫, 名稱尾碼)` → 結果，逾時回訊息字串
Once = Callable[[Sequence[str], "int | None", str], "subprocess.CompletedProcess | str"]


def red_files(files: Sequence[str], output: str) -> list[str]:
    """輸出末行點名的紅檔（`files` 的子集）；沒點名回空清單。"""
    found = _RED_LINE.findall(output)
    names = set(found[-1].split()) if found else set()
    return [f for f in files if PurePosixPath(f).stem in names]


def output_of(result: subprocess.CompletedProcess | str) -> str:
    if isinstance(result, str):
        return result
    return (result.stdout or "") + (result.stderr or "")


def run_twice(
    files: Sequence[str], once: Once
) -> tuple[subprocess.CompletedProcess | str, int, str]:
    """跑一次，紅了（含逾時）再跑一次。回（定案那次的結果, 重跑檔數, 第一次的紅輸出）。"""
    first = once(files, None, "")
    if not isinstance(first, str) and first.returncode == 0:
        return first, 0, ""
    named = [] if isinstance(first, str) else red_files(files, output_of(first))
    again = named or list(files)
    print(
        f"[linuxleg] 第一次紅，重跑一次（{'單獨' if named else '整組'} {len(again)} 檔）："
        + " ".join(PurePosixPath(f).stem for f in named),
        file=sys.stderr,
    )
    # 點了名的一次一支跑（`單獨`）；整組重跑照原平行度，序列跑完必撞容器牆鐘
    return once(again, 1 if named else None, "-retry"), len(again), output_of(first)
