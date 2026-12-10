"""系統檔與專案外檔案保護守衛的判準函式庫（TCS-SystemFileGuard-20261210，OI-20261210-011）。

掌舵者 2026-12-10 直接指令（sid ba43ac72）原文：「你怎會去刪到這些檔案, 你模型要去避免!
包含其他系統檔! 除非我請你去查或我同意刪除, 請務必改善!」——沒經掌舵者同意，模型連一個系統檔
都不准刪、改。

純函式：輸入 `(tool_name, tool_input, env, cwd)`，輸出命中清單；**不起子行程、不碰檔案系統**
（單次判定遠小於 50 ms）。宿主 hook＝`.claude/hooks/block_destructive_git.py`，只呼叫
`report_sysfile_block()`。

套件分工：`vocabulary`（詞彙表）／`path_rules`（路徑正規化、受保護根、允許根）／
`command_scan`（指令遮蔽、切分、動詞判準）；本檔＝對外 API、出口判定、阻斷訊息。

判準不依賴執行它的作業系統（鐵律三）：PowerShell 指令套 Windows 路徑規則、Bash 指令套 POSIX
規則；路徑一律以字串正規化（`/` 分隔、全小寫、`posixpath.normpath`），不用 `os.path`。

規則編號（與契約一致）：REQ-SFG-01 系統根禁刪改／02 系統破壞性動詞／03 提權與編碼隱藏／
04 專案外刪除／06 Write·Edit·NotebookEdit 路徑；REQ-SFG-05（唯讀放行）＝不列入任何動詞表即放行。
出口 REQ-SFG-07：行尾真註解 `# sysfile-ok: <同意座標，至少 8 字>`；`AUTOSDD_UNATTENDED` 有設時無效；
總開關 `AUTOSDD_SYSFILE_GUARD_OFF`（只讀傳入的 env，即 hook 行程自己的環境）。

誠實劃界（契約 §6）：擋得到＝工具呼叫字串內直接寫出的指令與 Write／Edit 路徑、EncodedCommand 解碼後
內容；擋不到＝先寫成腳本再執行、解析不到的變數與相對路徑（fail-open）、程式內部的 `os.remove`、
以完整路徑呼叫的執行檔（`C:\\...\\sc.exe`）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TextIO

from .command_scan import _scan_command
from .path_rules import _env_get, _protected_root, _resolve
from .vocabulary import EXIT_MARK, GUARD_OFF_ENV, UNATTENDED_ENV, SysFileHit

__all__ = [
    "SysFileHit",
    "block_message",
    "block_message_for",
    "report_sysfile_block",
    "system_file_hits",
]

_FILE_PATH_KEYS = ("file_path", "notebook_path", "path")


def _shape_is_win(path: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:|^\\\\", path))


def system_file_hits(
    tool_name: str, tool_input: object, env: Mapping[str, str], cwd: str | None = None
) -> list[SysFileHit]:
    """回「未被出口放行」的命中清單；空＝放行。總開關有設回空。判準自身例外一律放行（fail-open）。"""
    if _env_get(env, GUARD_OFF_ENV) or not isinstance(tool_input, dict):
        return []
    try:
        if tool_name in ("Bash", "PowerShell"):
            cmd = tool_input.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                return []
            win = tool_name == "PowerShell"
            if _env_get(env, UNATTENDED_ENV):  # 無人窗口：出口無效，掃不帶出口標記的版本
                cmd = _strip_exit_marks(cmd)
            return [h for _, h in _scan_command(cmd, win, env, cwd)]
        if tool_name in ("Write", "Edit", "NotebookEdit", "MultiEdit"):
            for k in _FILE_PATH_KEYS:
                fp = tool_input.get(k)
                if isinstance(fp, str) and fp.strip():
                    win = _shape_is_win(fp)
                    p = _resolve(fp, win, env)
                    root = _protected_root(p, win) if p else None
                    if root:
                        detail = f"{tool_name} 目標落在系統根目錄（{root}）之下"
                        return [SysFileHit("REQ-SFG-06", fp, detail)]
        return []
    except Exception:  # noqa: BLE001 — fail-open 是刻意的（REQ-SFG-10）
        _trace_failopen()
        return []


def _strip_exit_marks(cmd: str) -> str:
    """無人窗口：出口標記無效——把註解裡的標記字樣改掉再掃（行號不變）。"""
    return re.sub(r"#\s*" + EXIT_MARK + r":", "#sysfile-void:", cmd)


def _trace_failopen() -> None:
    try:
        import time
        from pathlib import Path

        import endurance_env  # type: ignore[import-not-found]

        d = endurance_env.trace_dir()
        with open(Path(d) / "system_file_guard_failopen.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + " 判準例外，本次放行\n")
    except Exception:  # noqa: BLE001
        pass


_MSG_HEAD = (
    "🔴 系統檔與專案外檔案保護守衛已擋下這次呼叫（TCS-SystemFileGuard；OI-20261210-011）。\n"
)
_MSG_FOOT = (
    "  沒有掌舵者同意，系統檔與專案外檔案一律不得刪改。須先取得掌舵者同意，再於該行行尾加\n"
    "  `# sysfile-ok: <掌舵者同意座標或原話，至少 8 字>`（獨立註解行無效）。\n"
)
_MSG_UNATTENDED = "  無人窗口：本守衛的出口標記無效，無人看管時永遠不得動系統檔或專案外檔案。\n"


def block_message(hits: list[SysFileHit], unattended: bool = False) -> str:
    """REQ-SFG-08：繁體中文，含規則編號、命中片段、掌舵者同意字樣。"""
    body = "".join(f"   · {h.rule}｜{h.detail}｜{h.fragment}\n" for h in hits)
    return _MSG_HEAD + "  本次命中：\n" + body + (_MSG_UNATTENDED if unattended else _MSG_FOOT)


def block_message_for(
    tool_name: str, tool_input: object, env: Mapping[str, str], cwd: str | None = None
) -> str | None:
    """要阻斷回訊息字串，放行回 None。"""
    hits = system_file_hits(tool_name, tool_input, env, cwd)
    if not hits:
        return None
    return block_message(hits, unattended=bool(_env_get(env, UNATTENDED_ENV)))


def report_sysfile_block(
    tool_name: str, payload: Mapping[str, object], env: Mapping[str, str], err: TextIO
) -> bool:
    """hook 的唯一入口：命中就把訊息寫到 err 並回 True（呼叫端 rc 2 阻斷），放行回 False。"""
    msg = block_message_for(tool_name, payload.get("tool_input"), env, payload.get("cwd"))  # type: ignore[arg-type]
    if msg:
        err.write(msg)
    return bool(msg)
