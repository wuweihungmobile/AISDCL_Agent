"""測試圍籬共用：把額度來源指到測試自有的「平靜」合成快取（DEF-200-706；OI-20261207-012）。

WHY：起真 hook 子行程或呼叫 `converge.stop_verdict` 的測試，其 Stop／PreToolUse 判決會讀額度。
圍籬若沒指定 `AUTOSDD_QUOTA_CACHE_DIR`，讀到的是全套共用目錄或使用者真檔；快取逾 TTL 時
`ruling_io.gather` 還會用真憑證補量一次，把**真實**額度寫回去。真實額度在 WAIT_RESET 時，
判決被「請掛 keepwarm」推回取代，與該測試要驗的閘無關的假紅。本檔給單一出口：寫一份新鮮、
低水位的合成快取到測試 tmp，回傳要併入圍籬 env 的鍵（子行程與行程內共用同一鍵）。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

CACHE_DIR_ENV = "AUTOSDD_QUOTA_CACHE_DIR"

#: 第一個隔離的行程記下真實家目錄（子行程沿用；同時是「已隔離」記號，子行程不覆寫父測試的假快取）
REAL_HOME_ENV = "AUTOSDD_TEST_REAL_HOME"
#: 斷掉真實用量端點：https 一律送到沒人聽的埠，取數回「量不到」（子行程隨環境繼承）
DEAD_PROXY = "http://127.0.0.1:9"
# 兩個字面＝quota_meter.CACHE_NAME／USAGE_URL（守門測試釘相等）；不在此 import quota_meter：
# 它匯入當下就定憑證路徑，提早匯入會害之後改 CLAUDE_CONFIG_DIR 的測試失效。
CACHE_FILE = "autosdd_quota.json"
USAGE_PATH = "api/oauth/usage"
_armed: list[str] = []


class RealQuotaRead(BaseException):
    """測試讀到真實額度。刻意不繼承 `Exception`：產品的 fail-open `except` 吞不掉它。"""


def _tripwire(event: str, args: tuple) -> None:
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        name = os.fsdecode(args[0])
        if name.endswith(CACHE_FILE) and os.path.normcase(os.path.abspath(name)) == _armed[0]:
            raise RealQuotaRead(f"測試開了真實額度快取 {name}；請把 {CACHE_DIR_ENV} 指到假快取")
    elif event == "urllib.Request" and USAGE_PATH in str(args[0]):
        if not (os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")):
            raise RealQuotaRead("測試即將用真憑證打真實用量端點；請注入取數縫或假快取")


def isolate_process_quota(tmp_dir: str) -> None:
    """本行程（與子行程）讀不到真實額度：快取改指空目錄、用量端點斷線、漏網即紅。

    由 `_temp_scope` 匯入即呼叫；測試要特定讀數就自己蓋 `AUTOSDD_QUOTA_CACHE_DIR`。
    """
    if REAL_HOME_ENV not in os.environ:
        os.environ[REAL_HOME_ENV] = str(Path.home())
        os.environ[CACHE_DIR_ENV] = str(Path(tmp_dir) / f"autosdd_quota_isolated_{os.getpid()}")
        os.environ.update(HTTPS_PROXY=DEAD_PROXY, https_proxy=DEAD_PROXY)
    if not _armed:
        real = Path(os.environ[REAL_HOME_ENV]) / CACHE_FILE
        _armed.append(os.path.normcase(os.path.abspath(real)))
        sys.addaudithook(_tripwire)


def calm_quota_env(tmp: Path) -> dict:
    """`tmp/quota` 下寫一份新鮮低水位（5%、reset 在 4 小時後）快取，回 `{CACHE_DIR_ENV: 目錄}`。"""
    from datetime import UTC, datetime, timedelta  # noqa: PLC0415 — 匯入面維持舊直譯器可載

    import quota_meter  # noqa: PLC0415 — 與 sys.path 設定同處延後

    now = datetime.now(UTC).astimezone()
    resets = (now + timedelta(hours=4)).isoformat()
    axes = [{"kind": kind, "pct": 5.0, "group": None, "via": "limits[].percent",
             "resets_at": resets} for kind in ("session", "five_hour")]
    body = {"schema": quota_meter.SCHEMA, "axes": axes, "source": "endpoint",
            "measured_at": now.isoformat(timespec="seconds")}
    qdir = Path(tmp) / "quota"
    qdir.mkdir(parents=True, exist_ok=True)
    (qdir / quota_meter.CACHE_NAME).write_text(json.dumps(body), encoding="utf-8", newline="\n")
    return {CACHE_DIR_ENV: str(qdir)}
