"""無人行程的 OAuth 權杖過期恢復（P4／REQ-WP-108 r5.1 的 C1；DES §5.7）。

成因：`accessToken` 壽命 8 小時，只有 Claude Code 行程會刷新；互動 session 離開逾 8 小時後，
無人行程（SI 巡邏、OI 驅動器）量額度必得 `token-expired`，於是什麼都不做。

第 0b 步實測（2026-12-06）：`claude auth status` 零推論，但不刷新 `.credentials.json`
（前後 `expiresAt` 相同）；CLI 無其他零推論的刷新子指令 ⇒ 唯一的刷新者是「真的送一個請求」。
主控代決：權杖已過期、且本行程明示需要額度（`WANT_ENV`）時，以最小 `claude -p --model haiku`
一次換刷新（數百 token），
**每 `LATCH_SECONDS` 至多一次**（先落閂鎖再跑：失敗也不重試、子行程的 hook 回呼也不遞迴）。

🔴 本檔**不**自己刷新 OAuth、不改寫 `.credentials.json`、不讀出或印出權杖（那會輪替 refresh token，
讓互動 session 手上的副本失效）；刷新發生在 Claude Code 自己的行程裡。取不到刷新＝照舊量不到
（fail-closed）：不外推讀數、不把 `token-expired` 當放行、不調上限。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import unattended_authz

#: 呼叫端（無人消費端）明示「需要額度」的旗標；互動 hook 不設 ⇒ 不會在關鍵路徑上叫起 `claude -p`
WANT_ENV = "AUTOSDD_QUOTA_TOKEN_REFRESH"
LATCH_NAME = "autosdd_token_refresh.json"
LATCH_SECONDS = 8 * 3600
TIMEOUT_SECONDS = 120
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# 刻意不帶 `--effort`（參數檔 AUTOSDD_MODEL_EFFORT）：這一跑只為換權杖，拉高 effort 只燒額度。
ARGV_TAIL = ["-p", "--model", "haiku", "--no-session-persistence", "--disable-slash-commands"]


def latch_path() -> Path:
    import quota_meter  # noqa: PLC0415 — 與額度快取同目錄（沙盒的 AUTOSDD_QUOTA_CACHE_DIR 一併生效）

    return quota_meter.cache_path().with_name(LATCH_NAME)


def claim_latch(now: float | None = None) -> bool:
    """距上次嘗試不足 `LATCH_SECONDS` ⇒ False；否則落閂鎖回 True（寫不出閂鎖＝不跑）。"""
    stamp = time.time() if now is None else now
    path = latch_path()
    try:
        last = float(json.loads(path.read_text(encoding="utf-8")).get("at", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        last = 0.0
    if stamp - last < LATCH_SECONDS:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": stamp}), encoding="utf-8")
    except OSError:
        return False
    return True


def _run_claude(argv: list[str], prompt: str) -> int:
    proc = subprocess.run(argv, input=prompt, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                          creationflags=_NO_WINDOW)
    return proc.returncode


def refresh_once(*, now: float | None = None, run: Callable[[list[str], str], int] | None = None,
                 which: Callable[[str], str | None] = shutil.which) -> bool:
    """閂鎖放行時跑一次最小 `claude -p`；回「子行程 rc 0」。找不到 claude／逾時／例外＝False。
    沒有主 Agent 在時不自己起 `claude`（`unattended_authz.headless_autostart_refusal`）；
    沙盒目標另過 `sched_isolation.headless_refusal`（REQ-SE-07／08）：本 checkout 與 cwd（子行程
    工作目錄）各判一次。被任一道門擋下都不消耗閂鎖。"""
    if unattended_authz.headless_autostart_refusal() is not None:
        return False  # 先靜默擋：出廠狀態不留任何檔案（含痕跡）
    exe = which("claude")
    if not exe:
        return False
    import sched_isolation  # noqa: PLC0415 — 函式內匯入：不擴本模組的頂層匯入閉包

    for root in (Path(__file__).resolve().parents[2], Path.cwd()):
        if sched_isolation.headless_refusal(
                root, "quota_token_refresh.refresh_once", "", exe) is not None:
            return False
    if not claim_latch(now):
        return False
    try:
        return (run or _run_claude)([exe, *ARGV_TAIL], "ok") == 0
    except (OSError, subprocess.SubprocessError):
        return False


def measure_with_refresh(measure: Callable[[], tuple[dict | None, str]], *,
                         env: dict | None = None,
                         refresh: Callable[[], bool] = refresh_once) -> tuple[dict | None, str]:
    """`measure()`→`(讀數, 字面)`；字面為 `token-expired` 且 `WANT_ENV=1` 時刷新一次再量一次。"""
    reading, reason = measure()
    wanted = (os.environ if env is None else env).get(WANT_ENV) == "1"
    if reading is None and reason == "token-expired" and wanted and refresh():
        return measure()
    return reading, reason
