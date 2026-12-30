"""合入全套子行程的環境白名單（單一家；REQ-AP-CI-08、PRD v2.1 R-4.5.14-7、ADR-XPLAT-018 D9）。

成因（2026-12-08 實證）：`autopilot merge` 的 clone 內全套原本整包繼承父行程環境，於是「使用者層
`AUTOSDD_TEST_TMP_ROOT` 對交棒開出的視窗是否碰巧可見」改變了測試的暫存根，退回深路徑而超過
MAX_PATH。修法＝消除成因：子行程只拿**登記過的鍵**（必要系統鍵＋載具自己設的鍵＋測試鍵），
其餘一律不繼承；本機與 CI 因此同條件。登記表只在本檔；`tools/tests` 的 AST 鎖
（`test_autopilot_childenv.py::TestsEnvKeysRegisteredTest`）保證引用的 `AUTOSDD_TEST_*` 鍵
都在表內、表內鍵都有引用者。

白名單不含 `PYTHONPATH`：它由載具（`carrier.carrier_env`）依 clone 路徑自己組，不吃父行程那一份。
"""

from __future__ import annotations

import os
import sys
import warnings
from collections.abc import Iterable, Mapping
from pathlib import Path

#: 必要系統鍵（缺了 git／bash／python 起不來或解析不到家目錄）；Windows 鍵名大小寫不敏感。
SYSTEM_KEYS_BY_PLATFORM: dict[str, tuple[str, ...]] = {
    "win32": (
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "OS",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "HOME",
        "USERNAME",
        "USERDOMAIN",
        "COMPUTERNAME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "COMMONPROGRAMFILES",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "TEMP",
        "TMP",
        "LANG",
    ),  # fmt: skip
    "posix": (
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TERM",
        "TZ",
        "TMPDIR",
    ),  # fmt: skip
}

#: 載具自己設定、不從父行程取的鍵（`carrier.carrier_env`；D5 含 `.env` 路徑覆寫）。
CARRIER_SET_KEYS: tuple[str, ...] = (
    "PYTHONPATH",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "AUTOSDD_MAIN_WORKTREE",
    "AUTOSDD_LOCAL_ENV_FILE",
    "AUTOSDD_QUOTA_CACHE_DIR",
    "TEMP",
    "TMP",
    "TMPDIR",
)

#: 測試／`tools/lib` 讀取的 `AUTOSDD_TEST_*` 鍵全集（AST 鎖要求與實際引用逐字相等）。
TEST_KEYS: tuple[str, ...] = (
    "AUTOSDD_TEST_SHARD",
    "AUTOSDD_TEST_SHARD_OUT",
    "AUTOSDD_TEST_TMP_ROOT",
    "AUTOSDD_TEST_REAL_HOME",  # `tools/tests/_quota_fence.py` 行程內自設自讀；不轉送
)

#: `TEST_KEYS` 中會傳給合入子行程者。分片鍵刻意不傳：本機合入不分片（CLAUDE.md〈分片規則〉），
#: 傳了會讓本機與 CI 以外的人為設定改變全套形狀。
FORWARDED_TEST_KEYS: tuple[str, ...] = ("AUTOSDD_TEST_TMP_ROOT",)

TMP_ROOT_KEY = "AUTOSDD_TEST_TMP_ROOT"
#: 預設測試暫存根長度上限（字元）；假家目錄的 slug 會把 repo 路徑再算一次，Windows MAX_PATH 260。
DEFAULT_TMP_ROOT_MAX = 48


def _platform_key(platform: str | None = None) -> str:
    return "win32" if (platform or sys.platform) == "win32" else "posix"


def registered_keys(platform: str | None = None) -> frozenset[str]:
    """登記表全集（Windows 一律大寫比較用）；`build` 的輸出鍵集合必為其子集。"""
    keys = {*SYSTEM_KEYS_BY_PLATFORM[_platform_key(platform)], *CARRIER_SET_KEYS, *TEST_KEYS}
    return frozenset(k.upper() if _platform_key(platform) == "win32" else k for k in keys)


def default_test_tmp_root(
    parent_env: Mapping[str, str] | None = None, *, create: bool = False
) -> Path:
    """缺 `AUTOSDD_TEST_TMP_ROOT` 時的可攜短預設：`<家目錄>/.autosdd/tmp`。

    WHY 不用系統暫存：合入載具把 `TEMP` 換成深的 scratch，`tempfile` 解析會落在其下再疊路徑。
    家目錄不隨載具改變、各平台皆有。超過 `DEFAULT_TMP_ROOT_MAX` 大聲警告（不靜默退回深路徑）。"""
    env = parent_env if parent_env is not None else os.environ
    lookup = {k.upper(): v for k, v in env.items()}
    home = (lookup.get("USERPROFILE") if sys.platform == "win32" else None) or lookup.get("HOME")
    root = Path(home or os.path.expanduser("~")) / ".autosdd" / "tmp"
    if len(str(root)) > DEFAULT_TMP_ROOT_MAX:
        warnings.warn(
            f"測試暫存根預設 {root} 長 {len(str(root))} > {DEFAULT_TMP_ROOT_MAX}，"
            f"請設 {TMP_ROOT_KEY}",
            stacklevel=2,
        )
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def build(parent_env: Mapping[str, str], *, platform: str | None = None) -> dict[str, str]:
    """父環境 → 合入全套子行程環境：只含登記的必要系統鍵與轉送的測試鍵；其餘不繼承。

    `AUTOSDD_TEST_TMP_ROOT`：父行程有指到既存目錄者原樣傳，否則補可攜短預設（不得靜默退回深路徑）。
    輸出鍵集合只由登記表與該鍵決定，與白名單外變數存在與否無關。"""
    win = _platform_key(platform) == "win32"
    want = {k.upper() if win else k for k in SYSTEM_KEYS_BY_PLATFORM[_platform_key(platform)]}
    out = {k: v for k, v in parent_env.items() if (k.upper() if win else k) in want}
    configured = (parent_env.get(TMP_ROOT_KEY) or "").strip()
    out[TMP_ROOT_KEY] = (
        configured
        if configured and Path(configured).is_dir()
        else str(default_test_tmp_root(parent_env))
    )
    return out


def env_keys(env: Iterable[str]) -> list[str]:
    """合入痕跡 `merge.jsonl.env_keys` 的值：排序後的鍵名（不含值，免洩機密）。"""
    return sorted(env)
