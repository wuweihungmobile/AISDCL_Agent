"""`MERGE_VERDICT=`／`PUSH_VERDICT=` 末行組字與 `merge.jsonl` 痕跡（APD §3.2、§10）。

v1.0 名 `verdict.py`，改名以免與 `quota_ruling`、`qw_verdict` 混淆（F-26）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

MERGE_VERDICTS = (
    "ok",
    "noop",
    "busy",
    "dirty",
    "no_space",
    "conflict",
    "repin_blocked",
    "carrier_leak",
    "carrier_divergence",
    "red",
    "ff_refused",
    "no_branch",
)
PUSH_VERDICTS = ("ok", "red", "net_positive", "not_continue", "push_failed", "ci_fail", "nothing")


def home() -> Path:
    """痕跡根（`~/.autosdd`；測試以 `AUTOSDD_AUTOPILOT_HOME` 換成拋棄式目錄）。"""
    env = os.environ.get("AUTOSDD_AUTOPILOT_HOME", "").strip()
    return Path(env) if env else Path.home() / ".autosdd"


def state_dir(base: Path | None = None) -> Path:
    d = (base or home()) / "autopilot"
    d.mkdir(parents=True, exist_ok=True)
    return d


def line(kind: str, verdict: str, **kv: object) -> str:
    """`MERGE_VERDICT=ok sha=…` 形態的末行；`kind` 為 MERGE／PUSH。"""
    pool = MERGE_VERDICTS if kind == "MERGE" else PUSH_VERDICTS
    if verdict not in pool:
        raise ValueError(f"未登記的 {kind} 結局：{verdict}")
    return f"{kind}_VERDICT={verdict}" + "".join(f" {k}={v}" for k, v in kv.items())


def trace(base: Path | None, **rec: object) -> None:
    """附加一筆 `merge.jsonl`（帶 offset 的 UTC 時戳；寫不進去不得讓合入失敗）。"""
    rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}  # noqa: UP017
    try:
        with (state_dir(base) / "merge.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def read_trace(base: Path | None) -> list[dict]:
    path = state_dir(base) / "merge.jsonl"
    if not path.is_file():
        return []
    out = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(raw))
        except ValueError:
            continue
    return out
