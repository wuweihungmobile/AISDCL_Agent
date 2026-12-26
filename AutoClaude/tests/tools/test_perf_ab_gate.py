"""同機 A/B 效能回歸閘（ADR-SD08-003 §2.8 / OI-20261224-011）。

端到端案例用一個極小的假 repo 跑真 CLI：工作負載只撥快虛擬時鐘，比值與機器忙不忙無關，
「退化」＝把每次撥快的量放大。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import perf_ab_gate as gate
from tools.perf_ab_base import BaseUnavailable, NoPassedRun, resolve_base

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GATE = PROJECT_ROOT / "tools" / "perf_ab_gate.py"
MODULES = {
    "test_decide_correction": "def _make_workload():\n    return work\n",
    "test_dry_run_e2e": "def _make_workload(tmp):\n    return work\n",
    "test_token_halt_roundtrip": "def _make_workload():\n    return work\n",
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=", *args],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout.strip()


def _commit(repo: Path, message: str, files: dict[str, str]) -> str:
    for rel, body in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _product(seconds: float) -> str:
    """不真的睡（OI-20261226-022）：Mac 夜間忙碌時同一份碼量出 1.34 倍，測到的是機器。"""
    return (
        "import time\n\n_now = [0]\ntime.perf_counter_ns = lambda: _now[0]\n\n\n"
        f"def work():\n    _now[0] += {round(seconds * 1e9)}\n"
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    files = {
        "AutoClaude/autoclaude/__init__.py": "",
        "AutoClaude/autoclaude/product.py": _product(0.004),
        "AutoClaude/tests/__init__.py": "",
        "AutoClaude/tests/perf/__init__.py": "",
    }
    for name, body in MODULES.items():
        files[f"AutoClaude/tests/perf/{name}.py"] = f"from autoclaude.product import work\n\n{body}"
    _commit(root, "base", files)
    return root


def _run_gate(
    repo: Path, tmp_path: Path, *extra: str, event: str = ""
) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    env.update({"GITHUB_EVENT_NAME": event} if event else {})
    return subprocess.run(
        [sys.executable, str(GATE), "--repo", str(repo), "--rounds", "3", "--samples", "2",
         "--report-dir", str(tmp_path / "report"), *extra],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=240,
    )


def _report(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "report" / "perf_ab_report.json").read_text(encoding="utf-8"))


def test_same_code_passes(repo: Path, tmp_path: Path) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "comment", {"AutoClaude/autoclaude/product.py": _product(0.004) + "# x\n"})

    result = _run_gate(repo, tmp_path, "--base", base)

    assert result.returncode == 0, result.stdout + result.stderr
    rows = _report(tmp_path)["rows"]
    assert {(r["status"], r["ratio"]) for r in rows} == {("pass", 1.0)}, rows


def test_unmeasured_change_is_skipped_out_loud_except_on_schedule(
    repo: Path, tmp_path: Path
) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "docs only", {"note.txt": "x"})

    result = _run_gate(repo, tmp_path, "--base", base, event="push")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _report(tmp_path)["status"] == "unchanged" and "未量測" in result.stdout
    assert _run_gate(repo, tmp_path, "--base", base, event="schedule").returncode == 0
    assert len(_report(tmp_path)["rows"]) == len(gate.SCENARIOS), "週排程照常量測"


def test_one_scenario_without_a_base_is_not_a_pass() -> None:
    rows = [{"scenario": n, "status": s}
            for n, s in zip(sorted(gate.SCENARIOS), ("base_failed", "pass", "pass"), strict=True)]

    assert gate.verdict_rc(rows) == gate.RC_CANNOT_COMPARE


def test_injected_regression_is_blocked(repo: Path, tmp_path: Path) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "slow", {"AutoClaude/autoclaude/product.py": _product(0.012)})

    result = _run_gate(repo, tmp_path, "--base", base)

    assert result.returncode == 1, result.stdout + result.stderr
    rows = _report(tmp_path)["rows"]
    assert {(r["status"], r["ratio"]) for r in rows} == {("block", 3.0)}, rows
    assert all(r["confirm_ratio"] > gate.BLOCK_RATIO for r in rows), "超線必須另量一組確認"
    assert "::error title=Perf A/B::" in result.stdout


def test_unknown_base_is_not_a_pass(repo: Path, tmp_path: Path) -> None:
    result = _run_gate(repo, tmp_path, "--base", "0" * 40)

    assert result.returncode == gate.RC_CANNOT_COMPARE, result.stdout + result.stderr
    assert "不是通過" in result.stdout


def test_base_that_cannot_run_is_not_a_pass(repo: Path, tmp_path: Path) -> None:
    broken = _commit(repo, "broken", {"AutoClaude/autoclaude/product.py": "raise SystemError\n"})
    _commit(repo, "fixed", {"AutoClaude/autoclaude/product.py": _product(0.004)})

    result = _run_gate(repo, tmp_path, "--base", broken)

    assert result.returncode == gate.RC_CANNOT_COMPARE, result.stdout + result.stderr
    assert {r["status"] for r in _report(tmp_path)["rows"]} == {"base_failed"}


def test_head_that_cannot_run_fails(repo: Path, tmp_path: Path) -> None:
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "broken", {"AutoClaude/autoclaude/product.py": "raise SystemError\n"})

    result = _run_gate(repo, tmp_path, "--base", base)

    assert result.returncode == 1, result.stdout + result.stderr


def _rounds(ratio: float, rounds: int = 3) -> list[dict]:
    return [
        {"base": {n: [10.0] for n in gate.SCENARIOS},
         "head": {n: [10.0 * ratio] for n in gate.SCENARIOS}}
        for _ in range(rounds)
    ]


def test_single_noisy_set_does_not_block() -> None:
    rows = gate.evaluate(_rounds(1.3), lambda: _rounds(1.0))

    assert gate.verdict_rc(rows) == 0
    assert {r["status"] for r in rows} == {"warn"}


def test_report_only_scenario_says_it_does_not_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "REPORT_ONLY", frozenset({"dry_run_e2e"}))
    rows = gate.evaluate(_rounds(1.3), lambda: _rounds(1.3))

    assert gate.verdict_rc(rows) == 1
    assert "沒有在擋" in gate.render(rows, "h")


# ---- 基準提交的選法 ----


def _main_env(**extra: str) -> dict[str, str]:
    return {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main",
            "GITHUB_REPOSITORY": "o/r", **extra}


def _fake_api(runs: list[tuple[str, str]]):
    """runs＝[(sha, 本閘 job 的結論)]，新到舊。"""

    def fetch(path: str) -> dict:
        if "/workflows/" in path:
            return {"workflow_runs": [{"id": i, "head_sha": s} for i, (s, _) in enumerate(runs)]}
        index = int(path.split("/runs/")[1].split("/")[0])
        return {"jobs": [{"name": "Perf Baseline (x)", "conclusion": runs[index][1]}]}

    return fetch


def _three_commits(repo: Path) -> tuple[str, str, str]:
    first = _git(repo, "rev-parse", "HEAD")
    second = _commit(repo, "second", {"a.txt": "1"})
    third = _commit(repo, "third", {"a.txt": "2"})
    _git(repo, "update-ref", "refs/remotes/origin/main", third)
    return first, second, third


def test_main_push_compares_with_last_passed_not_last_commit(repo: Path) -> None:
    first, second, third = _three_commits(repo)
    api = _fake_api([(third, "success"), (second, "failure"), (first, "success")])

    base, _ = resolve_base(repo, "HEAD", explicit=None, env=_main_env(), fetch=api)

    assert base == first, "紅的提交不可變成基準，否則退化被下一次推送吸收"


def test_main_without_any_passed_run_is_unavailable(repo: Path) -> None:
    _, second, _ = _three_commits(repo)

    with pytest.raises(BaseUnavailable):
        resolve_base(repo, "HEAD", explicit=None, env=_main_env(),
                     fetch=_fake_api([(second, "skipped")]))


def test_head_as_its_own_base_is_refused(repo: Path) -> None:
    with pytest.raises(BaseUnavailable, match="同一提交"):
        resolve_base(repo, "HEAD", explicit="HEAD", env={})


def test_accept_file_unlocks_a_main_that_has_been_red_too_long(repo: Path) -> None:
    _, second, _ = _three_commits(repo)
    api = _fake_api([(second, "failure")])
    with pytest.raises(NoPassedRun):
        resolve_base(repo, "HEAD", explicit=None, env=_main_env(), fetch=api)
    entry = f'[[accept]]\nsha = "{second}"\nreason = "reviewed"\n'
    _commit(repo, "accept", {"AutoClaude/.perf_accept.toml": entry})

    base, how = resolve_base(repo, "HEAD", explicit=None, env=_main_env(), fetch=api)

    assert base == second and "reviewed" in how


def test_api_failure_is_unavailable(repo: Path) -> None:
    _three_commits(repo)

    def fetch(path: str) -> dict:
        raise OSError("403")

    with pytest.raises(BaseUnavailable, match="403"):
        resolve_base(repo, "HEAD", explicit=None, env=_main_env(), fetch=fetch)


def test_pull_request_uses_merge_base(repo: Path, tmp_path: Path) -> None:
    fork = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "topic", {"t.txt": "t"})
    _git(repo, "checkout", "-q", "main")
    target = _commit(repo, "main moved", {"m.txt": "m"})
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"base": {"sha": target}}}), encoding="utf-8")
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(event)}

    base, _ = resolve_base(repo, "topic", explicit=None, env=env)

    assert base == fork


def test_accept_file_moves_base_and_requires_reason(repo: Path) -> None:
    first, second, _ = _three_commits(repo)
    entry = f'[[accept]]\nsha = "{second}"\nreason = "new feature"\n'
    _commit(repo, "accept", {"AutoClaude/.perf_accept.toml": entry})

    base, how = resolve_base(repo, "HEAD", explicit=first, env={})

    assert base == second and "new feature" in how
    _commit(repo, "no reason", {"AutoClaude/.perf_accept.toml": f'[[accept]]\nsha="{second}"\n'})
    with pytest.raises(BaseUnavailable):
        resolve_base(repo, "HEAD", explicit=first, env={})


# ---- workflow 接線 ----


def _perf_job() -> tuple[str, str]:
    path = PROJECT_ROOT.parent / ".github" / "workflows" / "autoclaude-ci.yml"
    text = path.read_text(encoding="utf-8")
    _, sep, job = text.partition("\n  perf-baseline-nightly:\n")
    assert sep, "找不到 perf-baseline-nightly job"
    code = "\n".join(ln for ln in job.splitlines() if not ln.lstrip().startswith("#"))
    return text, code


def test_ci_runs_the_ab_gate_on_push_and_pull_request() -> None:
    _, job = _perf_job()
    condition = next(ln for ln in job.splitlines() if ln.startswith("    if:"))

    assert "python tools/perf_ab_gate.py" in job
    assert "github.event_name == 'push'" in condition
    assert "github.event_name == 'pull_request'" in condition
    assert "fetch-depth: 0" in job, "淺層 clone 取不到基準提交"
    assert "actions: read" in job and "GITHUB_TOKEN" in job, "main 上要查前一個通過的提交"
    assert "--scratch /dev/shm" in job, "磁碟 I/O 是 dry_run 離群來源"


def test_ci_perf_job_cannot_swallow_the_verdict() -> None:
    _, job = _perf_job()

    for escape in ("continue-on-error", "|| true", "perf_regression_check.py", "set +e"):
        assert escape not in job, escape
