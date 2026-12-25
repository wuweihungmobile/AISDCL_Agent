"""滿載時的超標標為無法比較、閒置時真的變慢仍要紅（OI-20261225-003）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import perf_baseline_lock, perf_host_load, perf_regression_check

_LIMIT = perf_host_load.HOST_BUSY_LIMIT


def _files(tmp_path: Path, p95: float, busy: float | None) -> tuple[Path, Path]:
    section = {"p50_ms": p95, "p95_ms": p95, "p99_ms": p95, "samples": 20}
    if busy is not None:
        section["host_busy"] = busy
    results = tmp_path / "perf_results.json"
    results.write_text(json.dumps({"decide_correction": section}), encoding="utf-8")
    baseline = tmp_path / "baseline.toml"
    baseline.write_text("[decide_correction]\np95_ms = 2.1\nsamples = 20\n", encoding="utf-8")
    return results, baseline


@pytest.mark.parametrize(("p95", "busy", "rc"), [
    (4.6, _LIMIT, 2),        # 滿載超標：無法比較（不是通過、也不是紅）
    (4.6, 0.02, 1),          # 閒置超標：真的變慢仍要紅
    (4.6, None, 1),          # 量不到占用：照原判準
    (2.1, 0.9, 0),           # 滿載但沒超標：照常通過
])
def test_check_needs_measured_load_to_call_it_incomparable(tmp_path, p95, busy, rc):
    assert perf_regression_check.check(*_files(tmp_path, p95, busy)) == rc


def test_loaded_run_never_feeds_the_baseline(tmp_path):
    results, baseline = _files(tmp_path, 4.6, 0.9)
    history = tmp_path / "history.jsonl"
    got = perf_baseline_lock.run(results, history, baseline)
    assert (got["status"], got["skipped_host_busy"]) == ("skipped_host_busy", ["decide_correction"])
    assert not history.exists()


def test_idle_run_is_recorded(tmp_path):
    results, baseline = _files(tmp_path, 2.1, 0.02)
    history = tmp_path / "history.jsonl"
    assert perf_baseline_lock.run(results, history, baseline)["skipped_host_busy"] == []
    assert history.exists()


def test_busy_fraction_is_the_share_of_the_slept_window():
    ticks = iter([(100.0, 1000.0), (160.0, 1200.0)])
    slept: list[float] = []
    got = perf_host_load.busy_fraction(0.5, ticks=lambda: next(ticks), sleep=slept.append)
    assert (got, slept) == (0.3, [0.5])


def test_this_platform_can_actually_measure():
    got = perf_host_load.busy_fraction(0.05)
    assert got is not None and 0.0 <= got <= 1.0
