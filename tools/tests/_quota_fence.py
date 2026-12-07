"""測試圍籬共用：把額度來源指到測試自有的「平靜」合成快取（DEF-200-706；OI-20261207-012）。

WHY：起真 hook 子行程或呼叫 `converge.stop_verdict` 的測試，其 Stop／PreToolUse 判決會讀額度。
圍籬若沒指定 `AUTOSDD_QUOTA_CACHE_DIR`，讀到的是全套共用目錄或使用者真檔；快取逾 TTL 時
`ruling_io.gather` 還會用真憑證補量一次，把**真實**額度寫回去。真實額度在 WAIT_RESET 時，
判決被「請掛 keepwarm」推回取代，與該測試要驗的閘無關的假紅。本檔給單一出口：寫一份新鮮、
低水位的合成快取到測試 tmp，回傳要併入圍籬 env 的鍵（子行程與行程內共用同一鍵）。
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

CACHE_DIR_ENV = "AUTOSDD_QUOTA_CACHE_DIR"


def calm_quota_env(tmp: Path) -> dict:
    """`tmp/quota` 下寫一份新鮮低水位（5%、reset 在 4 小時後）快取，回 `{CACHE_DIR_ENV: 目錄}`。"""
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
