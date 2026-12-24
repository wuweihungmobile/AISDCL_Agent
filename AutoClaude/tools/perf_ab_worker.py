#!/usr/bin/env python
"""同機 A/B 效能量測的單側工作行程（ADR-SD08-003 §2.8 / OI-20261224-011）。

由 perf_ab_gate.py 啟動：cwd＝某一側（基準或 HEAD）的 AutoClaude 目錄，只 import 該側的
`autoclaude` 與量尺（tests/perf 的工作負載），把各場景原始樣本（ms）以一行 JSON 印到 stdout。
除 repo 根層的 stdio 實作外只用標準函式庫——本檔要能在任一側的原始碼上執行。
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "lib"))
from platform_utils import (  # noqa: E402
    init_utf8_streams as _init_utf8_streams,  # type: ignore[import-not-found]
)

#: 場景 → (工作負載模組, 每個樣本呼叫幾次)。次數只為把單一樣本拉到數毫秒以上，
#: 壓過計時器與排程器的顆粒；兩側同值，不影響比值的意義。
SCENARIOS: dict[str, tuple[str, int]] = {
    "decide_correction": ("tests.perf.test_decide_correction", 3),
    "dry_run_e2e": ("tests.perf.test_dry_run_e2e", 2),
    "token_halt_roundtrip": ("tests.perf.test_token_halt_roundtrip", 10),
}
#: 每場景丟棄的暖身次數（實測首次呼叫含延遲 import，約為常態的 60 倍）。
WARMUP_CALLS = 3


def measure_scenario(name: str, scratch: Path, samples: int) -> list[float]:
    module_name, inner = SCENARIOS[name]
    make = importlib.import_module(module_name)._make_workload
    if name == "dry_run_e2e":
        work = scratch / name
        work.mkdir(parents=True, exist_ok=True)
        workload = make(work)
    else:
        workload = make()
    for _ in range(WARMUP_CALLS):
        workload()
    out: list[float] = []
    for _ in range(samples):
        start = time.perf_counter_ns()
        for _ in range(inner):
            workload()
        out.append((time.perf_counter_ns() - start) / 1_000_000.0)
    return out


def main() -> int:
    _init_utf8_streams()
    parser = argparse.ArgumentParser(description="Perf A/B worker (one side)")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--scenario", action="append", choices=sorted(SCENARIOS))
    args = parser.parse_args()

    side = Path.cwd().resolve()
    sys.path.insert(0, str(side))
    autoclaude = importlib.import_module("autoclaude")
    loaded = Path(autoclaude.__file__).resolve()
    if side not in loaded.parents:
        # editable 安裝指回 HEAD 時，兩側會量到同一份碼＝永遠綠；寧可直接炸。
        print(f"autoclaude 載自 {loaded}，不在本側 {side}", file=sys.stderr)
        return 4

    payload: dict[str, object] = {}
    for name in args.scenario or sorted(SCENARIOS):
        try:
            payload[name] = measure_scenario(name, args.scratch, args.samples)
        except Exception as exc:  # noqa: BLE001 — 逐場景回報，由 gate 判定
            payload[name] = {"error": f"{type(exc).__name__}: {exc}"}
    # 產品碼的 log 走 stderr；結果行帶固定前綴，避免被 stdout 雜訊混淆。
    sys.__stdout__.write("\nPERF_AB_SAMPLES=" + json.dumps(payload) + "\n")
    sys.__stdout__.flush()
    os._exit(0)  # 不跑 atexit：產品碼的背景清理不屬於量測，也不該拖時間


if __name__ == "__main__":
    sys.exit(main())
