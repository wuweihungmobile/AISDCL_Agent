"""`MERGE_VERDICT=`／`PUSH_VERDICT=` 末行組字與 `merge.jsonl` 痕跡（APD §3.2、§10）。

v1.0 名 `verdict.py`，改名以免與 `quota_ruling`、`quotawall_verdict` 混淆（F-26）。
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
# 末行「本機未覆蓋」鍵（TCS-Autopilot §10.0(d)；恆出現，0 也印；單位名＝`<workflow>/<job>`）
UNCOVERED_KEY = "uncovered"
UNCOVERED_UNITS_KEY = "uncovered_units"


def uncovered_fields(units: list[str]) -> dict[str, object]:
    """未覆蓋單位 → 末行鍵值：`uncovered=<n>` 恆有；`uncovered_units=<逗號串>` 只在 n>0 時有。"""
    names = sorted(set(units))
    out: dict[str, object] = {UNCOVERED_KEY: len(names)}
    if names:
        out[UNCOVERED_UNITS_KEY] = ",".join(names)
    return out


PUSH_VERDICTS = (
    "ok",
    "red",
    "net_positive",
    "not_continue",
    "push_failed",
    "ci_fail",
    "ci_pending",
    "nothing",
)


def push_exit_code(verdict: str, line: str) -> int:
    """`autopilot push` 的 rc：0＝推送完成且後續有人接手；1＝需要處理。

    `ci_pending` 只在 OIR 項確實開成（末行 `oi=<id>`、無 `oi_error=`）時回 0：推送已完成、CI 終態
    已交給 OIR 驅動器（R-4.5.14-6），此時回 1 會讓無人窗口把「交棒成功」當成失敗去修；立案失敗
    （`oi=none`）則沒人追蹤這個 SHA，必須回 1 大聲失敗。判決仍以末行為準，rc 只是摘要。"""
    if verdict in ("ok", "nothing"):
        return 0
    if verdict != "ci_pending":
        return 1
    kv = dict(p.split("=", 1) for p in line.split()[1:] if "=" in p)
    return 0 if kv.get("oi", "none") != "none" and "oi_error" not in kv else 1


def home() -> Path:
    """痕跡根（`~/.autosdd`；測試以 `AUTOSDD_AUTOPILOT_HOME` 換成拋棄式目錄）。"""
    env = os.environ.get("AUTOSDD_AUTOPILOT_HOME", "").strip()
    return Path(env) if env else Path.home() / ".autosdd"


def state_dir(base: Path | None = None) -> Path:
    d = (base or home()) / "autopilot"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_brief(home: Path | None, kind: str, title: str, lines: list[str]) -> Path:
    """任務書 `<kind>-<時戳>.md` 寫進 `~/.autosdd/autopilot/`；`pushgate`、`cifail` 共用。"""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")  # noqa: UP017
    path = state_dir(home) / f"{kind}-{stamp}.md"
    path.write_text(
        f"# {title}\n\n" + "\n".join(f"- {ln}" for ln in lines) + "\n", encoding="utf-8"
    )
    return path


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
