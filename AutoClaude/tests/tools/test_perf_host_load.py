"""滿載時的超標標為無法比較、閒置時真的變慢仍要紅（OI-20261225-003）。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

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


def test_a_night_that_cannot_compare_three_times_turns_red(tmp_path, capsys):
    """一直量不到等於沒有守門：同日重跑不累加、第 3 晚判紅、量到一次就歸零。"""
    streak = tmp_path / "streak.json"
    busy, idle = _files(tmp_path, 4.6, 0.9), None

    def night(day: str, files=busy) -> int:
        return perf_regression_check.check(*files, streak_path=streak, today=day)

    assert [night("d1"), night("d1"), night("d2")] == [2, 2, 2]
    assert night("d3") == 1
    assert "守門已連續 3 晚量不到" in capsys.readouterr().out
    idle = _files(tmp_path, 2.1, 0.02)
    assert night("d4", idle) == 0
    busy = _files(tmp_path, 4.6, 0.9)
    assert night("d5", busy) == 2


def test_a_broken_streak_record_is_red_not_a_silent_restart(tmp_path, capsys):
    streak = tmp_path / "streak.json"
    streak.write_text('{"s": [2, "d', encoding="utf-8")
    files = _files(tmp_path, 4.6, 0.9)
    assert perf_regression_check.check(*files, streak_path=streak, today="d1") == 1
    assert "讀不懂" in capsys.readouterr().out
    assert perf_regression_check.check(*files, streak_path=streak, today="d2") == 2


def test_the_command_line_passes_the_streak_file_on(tmp_path, monkeypatch):
    streak = tmp_path / "streak.json"
    streak.write_text('{"decide_correction": [2, "d0"]}', encoding="utf-8")
    argv = ["x", *map(str, _files(tmp_path, 4.6, 0.9)), "--streak-file", str(streak)]
    monkeypatch.setattr("sys.argv", argv)
    assert perf_regression_check.main() == 1


def test_nightly_hands_the_checker_its_streak_file():
    ps1 = (Path(__file__).resolve().parents[2] / "tools" / "run_local_nightly.ps1").read_text(
        "utf-8-sig")
    assert "--streak-file .perf_unmeasured_streak.json" in ps1


def test_a_quarter_of_the_machine_already_counts_as_loaded():
    assert [perf_host_load.loaded(x) for x in (0.24, 0.25, 0.3, None)] == [False, True, True, False]


@pytest.mark.parametrize(("before", "after"), [(0.01, 0.9), (0.9, 0.01)])
def test_the_busier_of_before_and_after_is_recorded(monkeypatch, before, after):
    """只量跑前會漏掉跑到一半才滿載的那一次。"""
    path = Path(__file__).resolve().parents[1] / "perf" / "conftest.py"
    spec = importlib.util.spec_from_file_location("perf_conftest_under_test", path)
    conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)
    seen = iter([before, after])
    monkeypatch.setattr(conftest, "_host_load",
                        lambda: SimpleNamespace(busy_fraction=lambda: next(seen)))
    fixture = conftest._sample_host_load
    run = getattr(fixture, "__wrapped__", None) or fixture._get_wrapped_function()
    gen = run()
    next(gen)
    conftest._PERF_RESULTS.append(SimpleNamespace(scenario="s"))
    next(gen, None)
    assert conftest._HOST_BUSY == {"s": 0.9}


def test_this_platform_can_actually_measure():
    got = perf_host_load.busy_fraction(0.05)
    assert got is not None and 0.0 <= got <= 1.0
