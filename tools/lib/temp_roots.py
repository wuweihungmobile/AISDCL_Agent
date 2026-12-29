"""測試與 autopilot 暫存根的單一判準（OI-20261208-029）。

掌舵者 2026-12-09 指令：Windows 統一用 D:\\tmp、Mac 用 tmp，別再到處建檔。

判準只有一個：讀 `AUTOSDD_TEST_TMP_ROOT`（人在使用者層設一次），目錄建得起來且可寫就用它，
否則退回系統暫存（`tempfile.gettempdir()`）。CI／Linux／mac 沒有 D:\\ 時走退回路徑照常跑，
所以本模組**不寫死任何磁碟機路徑**（鐵律三：這在另一個平台是什麼值？）。

WHY 不沿用 `autopilot.childenv.default_test_tmp_root`（家目錄下 `.autosdd/tmp`）：那是「合入子行程
缺設定時」的最後保底，目的是路徑要短；本模組是「平常該落哪」的判準，兩者次序是 設定根 → 系統暫存。

第二件事：全套前後比對磁碟機根新增項目（`drive_root_census`）。WHY：2026-12-09 在 C:\\ 根找到
`tmp`、D:\\ 根找到 `Users`——測試把 POSIX 字面 `/tmp`、`/Users` 在 Windows 解析成「目前磁碟機根」建了
實體目錄。這種殘渣沒有任何 TEMP 圍籬看得到，只能前後比對。只在 Windows 判（POSIX 的 `/` 本來就是
根，在那裡建 `/tmp` 是另一個問題，且沒有「磁碟機根」這個概念）。
"""

from __future__ import annotations

import atexit
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

TEST_TMP_ROOT_ENV = "AUTOSDD_TEST_TMP_ROOT"

#: 磁碟機根比對時略過的系統自建項（`$` 開頭的元資料目錄與卷冊資訊），避免系統本身的活動被判紅。
_SYSTEM_ROOT_ENTRIES = frozenset({"system volume information", "found.000"})


def configured_tmp_root(env: dict[str, str] | None = None) -> Path:
    """暫存根：設定根（存在或建得起來、且可寫）→ 否則系統暫存。永不拋例外。"""
    configured = ((env if env is not None else os.environ).get(TEST_TMP_ROOT_ENV) or "").strip()
    if configured:
        want = Path(configured)
        try:
            want.mkdir(parents=True, exist_ok=True)
        except OSError:
            return Path(tempfile.gettempdir())
        if os.access(want, os.W_OK):
            return want
    return Path(tempfile.gettempdir())


def fence_parent() -> Path:
    """全套圍籬隔離根的父目錄。最外層＝設定的暫存根；外層已有圍籬時（巢狀：模組圍籬在 runner
    圍籬內）沿用當下系統暫存，內層才建在外層隔離根之內、各自 `fence_exit` 後進先出。"""
    import endurance_env  # noqa: PLC0415 — 只有 flat 載入的圍籬呼叫；autopilot 套件載入面不需 tools/lib 在 sys.path

    if endurance_env.fenced_root() is not None:
        return Path(tempfile.gettempdir())
    return configured_tmp_root()


#: 單支測試行程的暫存小區前綴（`temp_gc` 認得它；圍籬外起的測試都住在這裡）。
SCOPE_PREFIX = "autosdd_t_"  # 短：Windows 260 字元上限，每多一字深層 clone 就少一字


def in_test_sandbox(path: Path | None = None) -> bool:
    """`path`（預設目前的系統暫存）已在全套圍籬或某支行程的暫存小區之內。"""
    import endurance_env  # noqa: PLC0415 — 同 fence_parent

    here = Path(path or tempfile.gettempdir())
    return any(c.name.startswith((SCOPE_PREFIX, endurance_env.FENCE_PREFIX))
               for c in (here, *here.parents))


def scope_process_tmp() -> Path | None:
    """測試行程的落點接縫：暫存改落 `<設定根>/autosdd_t_*`，行程結束整個刪掉。

    WHY：`AUTOSDD_TEST_TMP_ROOT` 原本只有全套 runner 套用，單檔直跑落在 %TEMP%；而測試自己的
    `rmtree(ignore_errors=True)` 在 Windows 刪不掉唯讀 git 物件又靜默吞掉，逐次累積殘渣。
    另把 handback 居所指進小區（呼叫端沒顯式指定才補）：它跟 `$HOME` 走，單檔直跑時收場路徑會把
    fixture 交接寫進開發者真實 `~/.autosdd/handback`（OI-20261229-003）。
    由各測試框架的共用載入點呼叫。已在圍籬或小區內（runner worker、子行程）回 None 不再套一層
    （巢狀只會加長路徑）。硬殺留下的小區由 `temp_gc` 依前綴回收。
    """
    if in_test_sandbox():
        return None
    import endurance_env  # noqa: PLC0415 — 同 fence_parent
    import link_safe_remove  # noqa: PLC0415 — flat 載入面才需要（同 fence_parent）

    owner = os.getpid()
    scope = Path(tempfile.mkdtemp(prefix=SCOPE_PREFIX, dir=configured_tmp_root()))
    os.environ.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(scope)))
    tempfile.tempdir = str(scope)
    os.environ.setdefault(endurance_env.HANDBACK_DIR_ENV, str(scope / "handback"))

    def _drop() -> None:
        if os.getpid() != owner:  # fork 出的子行程不得代刪
            return
        try:
            link_safe_remove.rmtree(scope)
        except OSError as exc:  # 多半是殘存子行程還握著檔案：出聲，留給 temp_gc
            print(f"⚠️  暫存小區沒清乾淨（{scope}）：{exc}", file=sys.stderr)

    atexit.register(_drop)
    return scope


def _is_system_entry(name: str) -> bool:
    return name.startswith("$") or name.lower() in _SYSTEM_ROOT_ENTRIES


def drive_roots(repo_anchor: str | None = None) -> list[Path]:
    """要看的磁碟機根：系統碟（`SystemDrive`）與 repo 所在磁碟。非 Windows 回空（不判）。"""
    if sys.platform != "win32":
        return []
    anchors = {Path(repo_anchor or Path(__file__).resolve().anchor)}
    system_drive = os.environ.get("SystemDrive", "")
    if system_drive:
        anchors.add(Path(system_drive + "\\"))
    return sorted(anchors)


def drive_root_snapshot(roots: list[Path] | None = None) -> dict[str, frozenset[str]]:
    """`{根: 頂層項目名集合}`；列不出來的根記空集合（量測器故障不得變成全套的故障源）。"""
    out: dict[str, frozenset[str]] = {}
    for root in drive_roots() if roots is None else roots:
        try:
            out[str(root)] = frozenset(n for n in os.listdir(root) if not _is_system_entry(n))
        except OSError:
            out[str(root)] = frozenset()
    return out


def drive_root_new_entries(
    before: dict[str, frozenset[str]], after: dict[str, frozenset[str]]
) -> list[str]:
    """前後比對新增的磁碟機根項目，格式 `<根>/<名>`；只看新增（消失不算殘渣）。"""
    return [
        str(Path(root) / name)
        for root, names in sorted(after.items())
        for name in sorted(names - before.get(root, frozenset()))
    ]


def drive_root_census(run: Callable[[], int]) -> int:
    """包住全套：前後比對磁碟機根，有新增項目就列出並把原本 rc 0 改判 1（非 0 原樣回傳）。
    非 Windows 不判、直接 `run()`。"""
    if not drive_roots():
        return run()
    before = drive_root_snapshot()
    rc = run()
    strays = drive_root_new_entries(before, drive_root_snapshot())
    if strays:
        print("❌ 磁碟機根新增項目（測試或程式把 POSIX 字面 /tmp、/Users 等當實體路徑建在磁碟機根，"
              f"暫存一律走 {TEST_TMP_ROOT_ENV}）：" + "、".join(strays), file=sys.stderr)
        return rc or 1
    return rc
