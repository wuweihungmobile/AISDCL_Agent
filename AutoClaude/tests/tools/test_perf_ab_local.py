"""本機夜間的同機 A/B（ADR-SD08-003 §2.10 / OI-20261225-008）。

基準＝上一次本機對打通過的提交（狀態檔）；紅的提交不得變成基準。端到端案例沿用
test_perf_ab_gate 的假 repo（工作負載是 sleep，忙碌機器上比值仍穩定）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.tools import test_perf_ab_gate as shared
from tools import perf_ab_base as selector
from tools import perf_ab_gate as gate

PROJECT_ROOT = shared.PROJECT_ROOT
PS1 = PROJECT_ROOT / "tools" / "run_local_nightly.ps1"
repo = shared.repo  # 共用的假 repo fixture
_commit, _git, _product = shared._commit, shared._git, shared._product
_report, _run_gate = shared._report, shared._run_gate


def _state(tmp_path: Path) -> Path:
    return tmp_path / "local_base.json"


def _history(repo: Path, *shas: str) -> None:
    path = repo / selector.LOCAL_HISTORY
    lines = [json.dumps({"git_sha": s}) for s in shas]
    path.write_text("".join(f"{ln}\n" for ln in lines), encoding="utf-8", newline="\n")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text(".perf_history.jsonl\n", encoding="utf-8")


def _local(repo: Path, tmp_path: Path, **kw: str) -> subprocess.CompletedProcess:
    return _run_gate(repo, tmp_path, "--local-state", str(_state(tmp_path)), **kw)


def _recorded(tmp_path: Path) -> str | None:
    return json.loads(_state(tmp_path).read_text(encoding="utf-8"))["commit"]


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD")


def _write_state(tmp_path: Path, sha: str) -> None:
    _state(tmp_path).write_text(json.dumps({"commit": sha}), encoding="utf-8")


# ---- 選基準（不量測） ----


def test_state_commit_is_the_base_and_beats_history(repo: Path, tmp_path: Path) -> None:
    first = _head(repo)
    second = _commit(repo, "second", {"a.txt": "1"})
    head = _commit(repo, "third", {"a.txt": "2"})
    _history(repo, second)
    _write_state(tmp_path, first)

    base, how = selector.resolve_local_base(repo, head, _state(tmp_path))

    assert base == first and "上一次本機對打通過" in how


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "不存在"),
        ('{"commit": "' + "0" * 40 + '"}', "找不到"),
    ],
)
def test_unusable_state_falls_back_to_history_and_says_why(
    repo: Path, tmp_path: Path, content: str | None, reason: str
) -> None:
    older = _head(repo)
    head = _commit(repo, "second", {"a.txt": "1"})
    _history(repo, older[:8], head[:8])  # 歷史存的是短 sha；最近一筆是 HEAD，要跳過
    if content is not None:
        _state(tmp_path).write_text(content, encoding="utf-8")

    base, how = selector.resolve_local_base(repo, head, _state(tmp_path))

    assert base == older
    assert reason in how and ".perf_history.jsonl" in how


@pytest.mark.parametrize("content", ["{not json", '["x"]', '{"commit": "HEAD"}', "\0" * 64])
def test_a_broken_state_file_is_red_and_kept(repo: Path, tmp_path: Path, content: str) -> None:
    """紅過的提交清單也在這個檔裡：讀不懂就不能走退路（會撿到紅過的提交當基準，退化被吸收），也不能
    覆寫成「沒有紅過」。每晚照紅，直到有人照訊息改寫它；要填的提交有什麼條件，訊息也要講清楚。"""
    older = _head(repo)
    head = _commit(repo, "second", {"a.txt": "1"})
    _history(repo, older)
    state = _state(tmp_path)
    state.write_text(content, encoding="utf-8")

    with pytest.raises(selector.BaseUnavailable, match="壞掉") as told:
        selector.resolve_local_base(repo, head, state)
    selector.record_local_result(state, head, passed=False, report=tmp_path / "r.json")

    assert state.read_text(encoding="utf-8") == content
    way_out = re.search(r"\{.*?\}", str(told.value).split("改寫成", 1)[1])
    assert way_out and "HEAD 祖先" in way_out[0], "訊息要寫出照做就通的內容與條件"
    state.write_text(re.sub(r"<[^>]*>", older, way_out[0]), encoding="utf-8")
    assert selector.resolve_local_base(repo, head, state)[0] == older


def test_state_pointing_off_branch_falls_back(repo: Path, tmp_path: Path) -> None:
    older = _head(repo)
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, "side", {"s.txt": "s"})
    _git(repo, "checkout", "-q", "main")
    head = _commit(repo, "main", {"m.txt": "m"})
    _history(repo, older, side)  # 歷史裡最近一筆也不是祖先，要再往前找
    _write_state(tmp_path, side)

    base, how = selector.resolve_local_base(repo, head, _state(tmp_path))

    assert base == older and "不是 HEAD 的祖先" in how


def test_accept_file_still_unlocks_local_base(repo: Path, tmp_path: Path) -> None:
    first = _head(repo)
    slow = _commit(repo, "slow", {"a.txt": "1"})
    entry = f'[[accept]]\nsha = "{slow}"\nreason = "reviewed"\n'
    head = _commit(repo, "accept", {"AutoClaude/.perf_accept.toml": entry})
    _write_state(tmp_path, first)

    base, how = selector.resolve_local_base(repo, head, _state(tmp_path))

    assert base == slow and "reviewed" in how


@pytest.mark.parametrize("failures", [1, selector.REPLACE_ATTEMPTS])
def test_state_write_retries_then_fails_loud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failures: int
) -> None:
    real, calls = selector.os.replace, []

    def busy(src: Path, dst: Path) -> None:
        calls.append(src)
        if len(calls) <= failures:
            raise PermissionError("檔案被別人開著")
        real(src, dst)

    monkeypatch.setattr(selector.os, "replace", busy)
    monkeypatch.setattr(selector.time, "sleep", lambda _s: None)
    record = lambda: selector.record_local_result(  # noqa: E731
        _state(tmp_path), "a" * 40, passed=True, report=tmp_path / "r.json"
    )

    if failures < selector.REPLACE_ATTEMPTS:
        record()
        assert _recorded(tmp_path) == "a" * 40
    else:
        with pytest.raises(PermissionError):
            record()
        assert not _state(tmp_path).exists()


# ---- 端到端：什麼時候更新基準 ----


def test_first_run_passes_and_records_head(repo: Path, tmp_path: Path) -> None:
    result = _local(repo, tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "第一次" in result.stdout and _recorded(tmp_path) == _head(repo)
    assert _report(tmp_path)["status"] == "first_run"


def test_green_advances_the_base_and_red_does_not(repo: Path, tmp_path: Path) -> None:
    assert _local(repo, tmp_path).returncode == 0
    good = _commit(repo, "comment", {"AutoClaude/autoclaude/product.py": _product(0.004) + "#\n"})

    result = _local(repo, tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _recorded(tmp_path) == good
    _commit(repo, "slow", {"AutoClaude/autoclaude/product.py": _product(0.012)})
    for _ in range(2):  # 第二晚照紅：紅的提交不會自己變成基準
        result = _local(repo, tmp_path)
        assert result.returncode == 1, result.stdout + result.stderr
        assert _recorded(tmp_path) == good
    assert not list(tmp_path.glob("*.tmp")), "寫狀態檔用暫存檔換名，不得留殘檔"


def test_red_commit_is_not_picked_from_history_later(repo: Path, tmp_path: Path) -> None:
    base = _head(repo)
    red = _commit(repo, "slow", {"AutoClaude/autoclaude/product.py": _product(0.012)})
    _history(repo, base)
    assert _local(repo, tmp_path).returncode == 1
    assert _recorded(tmp_path) is None
    _history(repo, base, red)  # 夜間的 baseline_lock 不看對打結果，紅的那晚也會記歷史
    _commit(repo, "unrelated", {"note.txt": "x"})

    result = _local(repo, tmp_path)

    assert result.returncode == 1, result.stdout + result.stderr


def test_history_with_only_red_commits_is_not_a_first_run(repo: Path, tmp_path: Path) -> None:
    red = _head(repo)
    _commit(repo, "next", {"note.txt": "x"})
    _history(repo, red)
    _state(tmp_path).write_text(json.dumps({"commit": None, "red": [red]}), encoding="utf-8")

    result = _local(repo, tmp_path)

    assert result.returncode == gate.RC_CANNOT_COMPARE, result.stdout + result.stderr
    assert _recorded(tmp_path) is None


def test_cannot_compare_keeps_the_base(repo: Path, tmp_path: Path) -> None:
    broken = _commit(repo, "broken", {"AutoClaude/autoclaude/product.py": "raise SystemError\n"})
    _commit(repo, "fixed", {"AutoClaude/autoclaude/product.py": _product(0.004)})
    _write_state(tmp_path, broken)

    result = _local(repo, tmp_path)

    assert result.returncode == gate.RC_CANNOT_COMPARE, result.stdout + result.stderr
    assert _recorded(tmp_path) == broken


def test_same_commit_twice_is_unchanged_unless_scheduled(repo: Path, tmp_path: Path) -> None:
    _write_state(tmp_path, _head(repo))

    assert _local(repo, tmp_path).returncode == 0
    assert _report(tmp_path)["status"] == "unchanged"
    result = _local(repo, tmp_path, event="schedule")  # 量測腳本靠這條做兩側同碼實量
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(_report(tmp_path)["rows"]) == len(gate.SCENARIOS)


# ---- 沒帶旗標＝CI 路徑不變 ----


def test_without_the_flag_no_local_logic_runs(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kw: object) -> None:
        raise AssertionError("CI 路徑不得走本機選基準／寫狀態")

    monkeypatch.setattr(gate, "resolve_local_base", boom)
    monkeypatch.setattr(gate, "record_local_result", boom)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)

    rc = gate.main(["--repo", str(repo), "--base", "HEAD", "--report-dir", str(tmp_path / "r")])

    assert rc == gate.RC_CANNOT_COMPARE, "CI 上基準與 HEAD 同一提交仍是無法比較"


def test_ci_workflow_does_not_use_local_state() -> None:
    path = PROJECT_ROOT.parent / ".github" / "workflows" / "autoclaude-ci.yml"
    assert "--local-state" not in path.read_text(encoding="utf-8")


# ---- 夜間腳本接線 ----


def _perf_stage() -> str:
    text = PS1.read_text(encoding="utf-8-sig")
    start = text.index("$rc3 = Invoke-Stage 'perf-baseline' {")
    return text[start:text.index("\nInvoke-NightlyBackfillCommit", start)]


def _run_stage(tmp_path: Path, gate_rc: int, check_rc: int) -> int:
    """用真的 PowerShell 執行腳本裡那段 perf stage；python 換成只回指定 rc 的替身。
    Windows 用夜間實際的 5.1；GitHub 的 Ubuntu／macOS 機器內建 `pwsh`，不得略過。"""
    shell = shutil.which("powershell") or shutil.which("pwsh")
    assert shell, "找不到 powershell／pwsh：這段接線沒有被驗到"
    (tmp_path / "perf_results.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".perf_baseline.toml").write_text("", encoding="utf-8")
    harness = f"""
$ErrorActionPreference = 'Stop'
function Log {{ param($m, $l) Write-Host $m }}
function Invoke-Native {{ param([scriptblock]$Block) & $Block }}
function Invoke-Stage {{ param($Name, [scriptblock]$Block) $global:LASTEXITCODE = 0
  $null = & $Block; return $global:LASTEXITCODE }}
function fake {{
  $joined = $args -join ' '
  if ($joined -like '*perf_ab_gate.py*') {{ $global:LASTEXITCODE = {gate_rc} }}
  elseif ($joined -like '*perf_regression_check.py*') {{ $global:LASTEXITCODE = {check_rc} }}
  else {{ $global:LASTEXITCODE = 0 }}
}}
$script:PyExe = 'fake'
$sha = 'abc'
{_perf_stage()}
exit $rc3
"""
    script = tmp_path / "stage.ps1"
    script.write_text(harness, encoding="utf-8-sig")
    return subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script)],
        cwd=tmp_path, capture_output=True, timeout=120,
    ).returncode


@pytest.mark.parametrize(
    ("gate_rc", "check_rc", "expected"),
    [(0, 1, 0), (1, 0, 1), (3, 0, 3), (2, 0, 1)],
)
def test_perf_stage_rc_comes_from_the_ab_gate(
    tmp_path: Path, gate_rc: int, check_rc: int, expected: int
) -> None:
    assert _run_stage(tmp_path, gate_rc, check_rc) == expected


def test_local_state_file_is_ignored_by_git() -> None:
    assert ".perf_ab_local_base.json" in _perf_stage()
    text = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "\n.perf_ab_local_base.json\n" in text
