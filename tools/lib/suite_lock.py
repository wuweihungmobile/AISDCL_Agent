"""tools/lib/suite_lock.py — 全機單套互斥：同一台機器同時只准一套根層全套（OI-20261207-017）。

事故（2026-12-07 20:56～21:26）：autopilot merge 與兩支代理 worktree 同時各跑一套根層全套，
每套 `cpu_budget` 都取 W=18（20 邏輯核）⇒ 54 worker 搶 20 核、python 行程 80～96 支、CPU 100%、
每套慢 1.5～2.5 倍。`cpu_budget` 只看核數、`parallel_shard` 只有行程內執行緒鎖，「同機同時只准
一套」原本只靠人遵守。本檔把它變成機械物：`tools/run_root_unittests.py` 的 CLI 入口先取全機鎖。

設計（WHY 全文見 docs/02_architecture/Root_Layout_and_Module_Placement.md 的登記列）：
- 鎖檔住 `endurance_env.trace_dir()/suite_lock/`（`~/.autosdd/traces`，與 repo／clone 無關）：
  autopilot merge 在 repo 外暫存 clone 跑同一支腳本，鎖若放 repo 內就互相看不到。測試以
  `AUTOSDD_SUITE_LOCK_PATH` 指到臨時檔，絕不碰真鎖。
- 取鎖走既有 `apply_lock.acquire_guarded`（獨佔建檔）；持鎖者以「pid 存在且行程建立時間相符」判活
  （`sessionctl.holder`），死了就接管、不卡死；正常結束／例外／Ctrl+C 皆於 finally 釋放。
- 等待不靜默：每 `NOTE_SEC` 印一行「[suite_lock] 等待 pid=… cmd=… 已等 …s」。
- 等待上限 `WAIT_SEC`（預設 2 小時，遠大於單套約 3～40 分鐘＋排隊兩三套）；逾時 fail-loud 回 rc 1
  並不開跑——退回「並行跑」正是這個事故本身。
- 不上鎖的情形（行為與修前位元級相同）：CI（`GITHUB_ACTIONS=true`，一台 runner 一套；分片各在
  不同機器）、`AUTOSDD_TEST_SHARD` 有設（分片是刻意的跨機形態）、已在持鎖者的子行程樹內
  （`AUTOSDD_SUITE_LOCK_HELD=<持鎖 pid>` 且該 pid 活著；全套內有測試真跑 runner 子行程，沒有這條
  會自己等自己而死鎖）。
- 鎖目錄寫不進去＝印警告後不上鎖照跑（互斥是保護優化，不是跑測試的前提；與保溫錨同紀律）。
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import apply_lock
import endurance_env

PATH_ENV = "AUTOSDD_SUITE_LOCK_PATH"
HELD_ENV = "AUTOSDD_SUITE_LOCK_HELD"
WAIT_ENV = "AUTOSDD_SUITE_LOCK_WAIT_SEC"
NOTE_ENV = "AUTOSDD_SUITE_LOCK_NOTE_SEC"
DEFAULT_WAIT_SEC = 7200.0
DEFAULT_NOTE_SEC = 30.0
#: 鎖檔剛建立、內容尚未寫入的窗口不得被當陳舊鎖回收；也是持鎖者被殺後最慢的接管延遲。
STALE_AFTER_SEC = 3.0


def lock_path() -> Path:
    override = os.environ.get(PATH_ENV, "").strip()
    if override:
        return Path(override)
    return endurance_env.trace_dir() / "suite_lock" / "root_suite.lock"


def _float_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _pid_alive(pid: object) -> bool:
    from lib.sessionctl import holder  # noqa: PLC0415 — lazy：只有真要判活才付依賴

    return holder.pid_alive(pid)


def _holder_alive(info: dict) -> bool:
    """鎖檔內容指向的行程還是同一個行程（pid 存在且建立時間相符）。"""
    from lib.sessionctl import holder  # noqa: PLC0415

    return holder.is_live({"pid": info.get("pid"), "proc_start": info.get("process_started_utc")})


def _exempt() -> str | None:
    """回「不上鎖」的原因；要上鎖回 None。"""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "CI"
    if os.environ.get("AUTOSDD_TEST_SHARD", "").strip():
        return "分片"
    held = os.environ.get(HELD_ENV, "").strip()
    if held.isdigit() and _pid_alive(int(held)):
        return "已在持鎖者的子行程樹內"
    return None


def _info_path(path: Path) -> Path:
    return path.with_name(path.name + ".info")


def _holder_note(path: Path) -> str:
    try:
        row = json.loads(_info_path(path).read_text(encoding="utf-8"))
        return f"pid={row.get('pid')} cmd={str(row.get('cmd', '?'))[:120]}"
    except (OSError, ValueError):
        return f"pid=? cmd=?（{apply_lock._read_holder(path)}）"


@contextmanager
def _held(path: Path, wait_sec: float, note_sec: float):
    """等到取得鎖（逾時拋 `apply_lock.LockBusyError`）；期間每 `note_sec` 印一行等待。"""
    from lib.sessionctl import holder  # noqa: PLC0415

    started = time.monotonic()
    token = holder.start_token(os.getpid())
    while True:
        remaining = wait_sec - (time.monotonic() - started)
        try:
            with apply_lock.acquire_guarded(
                path, min(note_sec, max(remaining, 0.1)), STALE_AFTER_SEC, 0.2,
                holder_alive=_holder_alive, process_started_utc=token,
            ):
                yield time.monotonic() - started
                return
        except (apply_lock.LockBusyError, PermissionError):
            waited = time.monotonic() - started
            if waited >= wait_sec:
                raise apply_lock.LockBusyError(
                    f"等待逾時（{wait_sec:.0f}s）：{_holder_note(path)}") from None
            print(f"[suite_lock] 等待 {_holder_note(path)} 已等 {waited:.0f}s", flush=True)


def guard(body: Callable[[], int]) -> int:
    """在全機鎖內執行 `body`（回 rc）；不需要上鎖的情形直接執行。"""
    reason = _exempt()
    if reason is not None:
        return body()
    path = lock_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        wait_sec = _float_env(WAIT_ENV, DEFAULT_WAIT_SEC)
        cm = _held(path, wait_sec, _float_env(NOTE_ENV, DEFAULT_NOTE_SEC))
        waited = cm.__enter__()
    except apply_lock.LockBusyError as exc:
        print(f"❌ [suite_lock] {exc}——同機另有全套未結束；不並行硬跑（會把 CPU 打滿），"
              "請等它結束或確認持鎖行程已不存在後重試", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"⚠ [suite_lock] 鎖目錄不可用（{exc}）→ 不上鎖照跑", file=sys.stderr)
        return body()
    try:
        info = {"pid": os.getpid(), "cmd": " ".join(sys.argv)[:200],
                "since": datetime.now(UTC).isoformat()}
        try:
            _info_path(path).write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        print(f"[suite_lock] 已取得全機單套鎖（等待 {waited:.0f}s）：{path}", flush=True)
        previous = os.environ.get(HELD_ENV)
        os.environ[HELD_ENV] = str(os.getpid())
        try:
            return body()
        finally:
            if previous is None:
                os.environ.pop(HELD_ENV, None)
            else:
                os.environ[HELD_ENV] = previous
    finally:
        try:
            _info_path(path).unlink()
        except OSError:
            pass
        cm.__exit__(None, None, None)
