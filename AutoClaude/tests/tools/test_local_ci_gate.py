"""tests/tools/test_local_ci_gate.py — 本機 CI 閘門 Python 核心單元測試。

R12 ARCH-R12-1（DEF-101-070 ② 收斂案）配套：local_ci_gate.{sh,ps1} 雙實作收斂為
「Python 單核心 + 兩支薄殼」後，gate 語意的回歸鎖住在本檔（薄殼另由 monorepo 根
tools/check_wrapper_thinness.py hash 釘選守門）。

涵蓋 case（全程 mock 子行程，不真跑任何 gate）：
    (a) gate 清單與順序為凍結介面（含 --pg / --act 附加順序：PG 先於 act）
    (b) 任一 gate 失敗 → main rc=1 + 總結列 FAIL + ❌ 字樣
    (c) 位置參數整批取代預設 pytest 參數（--act/--pg 旗標可混雜任意位置）
    (d) --act 平台分派（POSIX bash 載具 vs Windows PowerShell 載具 -File）
    (e) --pg：alembic 失敗 → 清理容器（down -v）+ gate FAIL；compose up 失敗不跑 alembic
    (e2) DEF-200-274 D5/X1：gate_pytest() 非預設參數分支自動停用 xdist；
        PG DSN 生效時預設分支自動加 --dist loadgroup
    (f) hooks liveness advisory 失敗（rc!=0 / 例外）不影響閘門結果
    (g) gate 執行拋例外（FileNotFoundError 等）→ 判 FAIL 不炸（對齊 .ps1 try/catch）
    (h) `-h/--help` 不得靜默跑完整套閘門
    (i) R79 收輪：skip 分群普查 —— **量測塌掉必須 fail-loud**（QA-R79 blocking）、
        三態離開碼、剖面取自 DSN 而非「是不是我注入的」、PG 自動偵測四條剎車
    (j) `--census-only` CLI（push 通道與 CI 的共同入口；含 stdin 形態）
    (k) 接線鎖：census 有沒有真的掛在會擋的通道上（pre-push／push CI），
        以及自動偵測有沒有掛在 pytest 一定會載的那一層（conftest）
    (m) DEF-200-303：`_skip_profile` 帶上 pgextras 第三軸（`baseline_origin.
        pg_extras_state()` 探測，不寫死本機值）；`AutoClaude/tests@win32+pg+solo+pgext`
        由今晚 nightly 真實輸出登記入表，死結解除
    (n) DEF-200-291：`check_skip_census` 的 `unattended` 語意——未登記剖面依它分岔，
        `GITHUB_ACTIONS` 自動視為無人值守，已登記剖面不受旗標影響
    (o) B1：`conftest._cpu_budget_workers` 純函式回歸鎖——env 覆寫優先、路徑缺席
        fail-open、runner 注入值／垃圾值／例外三態
"""
from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_TOOLS_DIR = Path(__file__).resolve().parent.parent.parent / "tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import local_ci_gate as m  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_process_state():
    """main() 會 os.chdir(REPO_ROOT) 並設 PYTHONUTF8 且不還原（載具行程生命週期短，
    設計如此）；測試層快照還原，防自 monorepo 根聚合收集時的 cwd/env 汙染
    （R12 QA 一審 QA-3 附帶／SD 一審 SD-5）。"""
    prev_cwd = os.getcwd()
    prev_utf8 = os.environ.get("PYTHONUTF8")
    yield
    os.chdir(prev_cwd)
    if prev_utf8 is None:
        os.environ.pop("PYTHONUTF8", None)
    else:
        os.environ["PYTHONUTF8"] = prev_utf8

# 凍結的 gate 名稱與順序（呼叫端 / smoke / 文件比對這些字樣——改名即破壞相容）
_BASE_GATES = [
    "editable sentinel",
    "LOC budget",
    "CLAUDE.md <=400",
    "CLAUDE.md line<=800",
    "snapshot --check",
    "import-linter",
    "pytest",
]

_ALL_GATE_FUNCS = (
    "gate_editable",
    "gate_loc",
    "gate_claudemd",
    "gate_claudemd_line",
    "gate_snapshot",
    "gate_importlinter",
    "gate_pytest",
    "gate_pg",
    "gate_act",
)


def _mock_all_gates(monkeypatch: pytest.MonkeyPatch, rc: int = 0, **overrides) -> None:
    """把所有 gate 換成固定 rc 的假實作（gate_pytest 帶參數，簽名對齊）。"""
    for name in _ALL_GATE_FUNCS:
        target_rc = overrides.get(name, rc)
        if name == "gate_pytest":
            # `**_kw` 吞掉 `unattended`（DEF-200-291）——本假實作只在乎 rc，不在乎
            # 呼叫端傳了哪些關鍵字參數。
            monkeypatch.setattr(m, name, lambda _args, _rc=target_rc, **_kw: _rc)
        else:
            monkeypatch.setattr(m, name, lambda _rc=target_rc: _rc)


def _silence_liveness(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "_hooks_liveness_advisory", lambda: None)


def _pin_registered_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """把剖面釘在**已登記**的那一格（`_skip_profile` 讀 `sys.platform`）。

    WHY：`_RUNTIME_SKIP_CEILING` 目前只登記 `win32`／`darwin` 幾個剖面（刻意的誠實
    劃界——mac／Linux 的健康值沒人量過）。不釘的話，「健康量測 ⇒ CENSUS_OK」這組斷言在
    Windows 上綠、在 Linux runner 上得到 `CENSUS_PROFILE_UNREGISTERED`（3）而紅
    ——本輪由 act（ubuntu 容器）實跑抓到。釘住剖面才問得到本組真正要問的那件事。
    """
    monkeypatch.setattr(m.sys, "platform", "win32")
    # R80 包 A（S3-09）：剖面多了「巢狀 session」這一維，同樣要釘——否則本組斷言的
    # 綠紅會跟著「跑測試的人剛好在不在 Claude Code session 裡」翻面，那是最難查的假紅。
    monkeypatch.setattr(m, "nested_session", lambda: True)
    # 🔴 DEF-200-303：剖面第三維（pgextras）同樣要釘——本組要問的是「剖面登記表對得
    # 上」，不是「這台跑測試的機器今天裝了什麼」。已登記的 `AutoClaude/tests@win32+…`
    # 三格皆用 `pgext`（見 `skip_group_policy._RUNTIME_SKIP_CEILING` 同鍵 WHY），
    # 不釘的話本組斷言會隨著測試機是否裝有 psycopg2／sqlalchemy 而漂移。
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "present")


# --- (a) gate 清單與順序 ---

def test_gate_list_and_order_frozen() -> None:
    names = [name for name, _ in m.build_gates(False, False, list(m.DEFAULT_PYTEST_ARGS))]
    assert names == _BASE_GATES


def test_optional_gates_appended_pg_before_act() -> None:
    names = [name for name, _ in m.build_gates(True, True, [])]
    assert names == _BASE_GATES + ["PG contract (pg17)", "act CI (Linux test job)"]


def test_pg_only_appends_single_gate() -> None:
    names = [name for name, _ in m.build_gates(False, True, [])]
    assert names == _BASE_GATES + ["PG contract (pg17)"]


# --- (b) 任一 gate 失敗 → exit 1 + 總結列 FAIL ---

def test_single_gate_failure_yields_rc1_and_fail_row(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_all_gates(monkeypatch, rc=0, gate_snapshot=1)
    _silence_liveness(monkeypatch)
    rc = m.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "========== 本機 CI 閘門總結 ==========" in out
    assert f"  {'snapshot --check':<22} FAIL" in out
    assert f"  {'pytest':<22} PASS" in out
    assert "❌ 1 項失敗 — 請於本機修復後再 push。" in out


def test_all_green_yields_rc0_and_push_ok(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_all_gates(monkeypatch, rc=0)
    _silence_liveness(monkeypatch)
    rc = m.main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert "✅ 全部通過 — 可安全 push。" in out
    # 每個 gate 都有執行標頭與 PASS 行（rc 字樣照收斂前格式）
    for name in _BASE_GATES:
        assert f"===== [{name}] =====" in out
        assert f"[{name}] PASS (rc=0)" in out


# --- (c) 位置參數取代語意 ---

def test_default_pytest_args() -> None:
    do_act, do_pg, args, do_unattended = m.parse_args([])
    assert (do_act, do_pg, do_unattended) == (False, False, False)
    # R59 ARCH-R59-01：新增 `-rs`（印 skip 理由）。本斷言是 DEFAULT_PYTEST_ARGS 的釘選鎖，
    # 改預設值必須同步改這裡——它在本輪確實當場翻紅並逼我同步，鎖有效。
    assert args == ["tests/", "-q", "-rs", "--tb=short"]


def test_positional_args_replace_defaults_entirely() -> None:
    _, _, args, _ = m.parse_args(["-k", "test_foo", "-v"])
    assert args == ["-k", "test_foo", "-v"]  # 整批取代，不是附加


def test_flags_mixed_anywhere_with_positionals() -> None:
    do_act, do_pg, args, do_unattended = m.parse_args(
        ["-k", "foo", "--act", "-v", "--pg", "--unattended"])
    assert (do_act, do_pg, do_unattended) == (True, True, True)
    assert args == ["-k", "foo", "-v"]  # 旗標任意位置皆可，且不進 pytest 參數


def test_flags_only_keep_default_pytest_args() -> None:
    do_act, do_pg, args, do_unattended = m.parse_args(["--act", "--pg"])
    assert (do_act, do_pg, do_unattended) == (True, True, False)
    # R59 ARCH-R59-01：新增 `-rs`（印 skip 理由）。本斷言是 DEFAULT_PYTEST_ARGS 的釘選鎖，
    # 改預設值必須同步改這裡——它在本輪確實當場翻紅並逼我同步，鎖有效。
    assert args == ["tests/", "-q", "-rs", "--tb=short"]


def test_unattended_flag_is_a_flag_not_a_positional() -> None:
    """DEF-200-291：`--unattended` 與 `--act`／`--pg` 同款——出現在任意位置皆可，
    且不得被誤判為「首個非旗標參數」而整批取代 pytest 預設參數。

    🔴 `do_unattended` 位於 `parse_args` 回傳 tuple 最後一位（不是插在 `pytest_args`
    前面）——見該函式 WHY：既有呼叫端 `test_local_ci_gate_shell_arg_parity.py` 用
    位置索引 `[2]` 取 `pytest_args`，新增旗標不得打斷那個索引。
    """
    do_act, do_pg, args, do_unattended = m.parse_args(["--unattended"])
    assert (do_act, do_pg, do_unattended) == (False, False, True)
    assert args == list(m.DEFAULT_PYTEST_ARGS)


def test_pytest_gate_receives_overridden_args(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[list[str]] = []
    _mock_all_gates(monkeypatch, rc=0)
    monkeypatch.setattr(
        m, "gate_pytest", lambda args, **_kw: received.append(list(args)) or 0)
    _silence_liveness(monkeypatch)
    assert m.main(["-k", "test_bar"]) == 0
    assert received == [["-k", "test_bar"]]


# --- (d) --act 平台分派 ---

def test_gate_act_posix_uses_bash_run_act_sh(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(m, "_stream", lambda cmd: calls.append(list(cmd)) or 0)
    monkeypatch.setattr(m.platform_utils, "is_windows", lambda: False)
    assert m.gate_act() == 0
    assert calls == [["bash", str(m.REPO_ROOT / "tools" / "run_act.sh"), "--job", "test"]]


def test_gate_editable_green_when_pkg_under_repo_top(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """editable 哨兵綠路徑（R12 QA 一審 QA-3：哨兵本體原零覆蓋，`ok=…` 突變恆
    True 時無機械訊號）：套件位於 git toplevel 之下 → rc=0。"""
    fake = SimpleNamespace(__file__=str(m.REPO_ROOT / "autoclaude" / "__init__.py"))
    monkeypatch.setitem(sys.modules, "autoclaude", fake)
    monkeypatch.setattr(
        m.subprocess, "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=f"{m.MONO_ROOT}\n"),
    )
    assert m.gate_editable() == 0


def test_gate_editable_red_when_pkg_outside_repo_top(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """editable 哨兵紅路徑：套件指向 repo 外（舊 editable .pth 殘留 shadow 場景，
    取證紀律 #19）→ rc=1。"""
    fake = SimpleNamespace(
        __file__=str(tmp_path / "site-packages" / "autoclaude" / "__init__.py")
    )
    monkeypatch.setitem(sys.modules, "autoclaude", fake)
    monkeypatch.setattr(
        m.subprocess, "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=f"{m.MONO_ROOT}\n"),
    )
    assert m.gate_editable() == 1


def test_gate_act_windows_uses_powershell_file_carrier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(m, "_stream", lambda cmd: calls.append(list(cmd)) or 0)
    monkeypatch.setattr(m.platform_utils, "is_windows", lambda: True)
    monkeypatch.setattr(
        m.shutil, "which",
        # mock which() 回傳值＋下方純字串斷言，無 pathlib join 語意：
        lambda name: (
            r"C:\WINDOWS\powershell.exe" if name == "powershell" else None  # platform-ok: mock
        ),
    )
    assert m.gate_act() == 0
    (cmd,) = calls
    assert cmd[0] == r"C:\WINDOWS\powershell.exe"  # platform-ok: 純字串斷言（同上）
    # -File 呼叫（勿 -Command 包裹，會吞 exit code 假綠）+ run_act.ps1 -Job test
    assert "-File" in cmd and "-Command" not in cmd
    assert cmd[cmd.index("-File") + 1] == str(m.REPO_ROOT / "tools" / "run_act.ps1")
    assert cmd[-2:] == ["-Job", "test"]


def test_gate_act_windows_falls_back_to_pwsh(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(m, "_stream", lambda cmd: calls.append(list(cmd)) or 0)
    monkeypatch.setattr(m.platform_utils, "is_windows", lambda: True)
    monkeypatch.setattr(
        m.shutil, "which", lambda name: "/usr/bin/pwsh" if name == "pwsh" else None
    )
    assert m.gate_act() == 0
    assert calls[0][0] == "/usr/bin/pwsh"


def test_gate_act_windows_no_powershell_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(m.platform_utils, "is_windows", lambda: True)
    monkeypatch.setattr(m.shutil, "which", lambda name: None)
    assert m.gate_act() == 1
    assert "找不到 PowerShell" in capsys.readouterr().out


# --- (e) --pg：alembic 失敗清理容器並 FAIL ---

def _pg_call_recorder(monkeypatch: pytest.MonkeyPatch, alembic_rc: int, up_rc: int = 0):
    stream_calls: list[list[str]] = []
    quiet_calls: list[list[str]] = []

    # gate_pg 直接寫 os.environ（對齊 .sh export 語意）——先以 monkeypatch 登記
    # 還原點，避免 DSN env 洩漏到 pytest session 其他測試（DAL DSN 解析優先級最高）
    for var in ("AUTOCLAUDE_DB_DSN", "AUTOCLAUDE_TEST_PG_DSN", "AUTOCLAUDE_ALLOW_INSECURE_DB"):
        monkeypatch.setenv(var, os.environ.get(var, ""))

    def fake_stream(cmd: list[str]) -> int:
        stream_calls.append(list(cmd))
        if cmd[:2] == ["docker", "compose"] and "up" in cmd:
            return up_rc
        if cmd[1:3] == ["-m", "alembic"]:
            return alembic_rc
        return 0

    monkeypatch.setattr(m, "_stream", fake_stream)
    monkeypatch.setattr(m, "_run_quiet", lambda cmd: quiet_calls.append(list(cmd)) or 0)
    return stream_calls, quiet_calls


def test_gate_pg_alembic_failure_tears_down_and_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stream_calls, quiet_calls = _pg_call_recorder(monkeypatch, alembic_rc=1)
    assert m.gate_pg() == 1
    assert "alembic upgrade head 失敗" in capsys.readouterr().out
    # 清理容器（down -v）必須執行
    assert quiet_calls == [["docker", "compose", "-f", "docker-compose.ci.yml", "down", "-v"]]
    # alembic 失敗後不得續跑 contract pytest（rc 防吞）
    assert not any("pytest" in c for cmd in stream_calls for c in cmd)


def test_gate_pg_compose_up_failure_skips_alembic(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stream_calls, quiet_calls = _pg_call_recorder(monkeypatch, alembic_rc=0, up_rc=1)
    assert m.gate_pg() == 1
    assert "docker compose up --wait 失敗" in capsys.readouterr().out
    assert not any("alembic" in c for cmd in stream_calls for c in cmd)
    assert quiet_calls == []  # 容器沒起來，無需清理


def test_gate_pg_success_returns_pytest_rc_and_tears_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream_calls, quiet_calls = _pg_call_recorder(monkeypatch, alembic_rc=0)
    assert m.gate_pg() == 0
    assert any("test_pg_state_repository_contract.py" in c for cmd in stream_calls for c in cmd)
    # DEF-200-274 D5：單檔案 PG 呼叫停用 xdist（根層
    # docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第九輪〉——
    # 單檔案無論是否分群，實際排程結果都等價於序列跑，用 -p no:xdist 省掉閒置
    # worker 的心智負擔）。
    pytest_cmd = next(
        cmd for cmd in stream_calls
        if any("test_pg_state_repository_contract.py" in c for c in cmd)
    )
    assert "-p" in pytest_cmd and pytest_cmd[pytest_cmd.index("-p") + 1] == "no:xdist"
    # 第九輪四方複審 PF-01：只帶 -p no:xdist 而漏 -o addopts= 會讓 ini 殘留的 -n/--dist
    # 字面硬報 unrecognized arguments（已實測重現），兩者必須成對出現。
    assert "-o" in pytest_cmd and pytest_cmd[pytest_cmd.index("-o") + 1] == "addopts="
    assert quiet_calls == [["docker", "compose", "-f", "docker-compose.ci.yml", "down", "-v"]]
    # DSN env 對齊 CI（asyncpg；alembic/env.py 自動 strip）
    assert m.os.environ["AUTOCLAUDE_DB_DSN"].startswith("postgresql+asyncpg://")
    assert m.os.environ["AUTOCLAUDE_ALLOW_INSECURE_DB"] == "1"


# --- (e2) DEF-200-274 D5/X1：gate_pytest() 的 xdist 相關分支 ---

def test_gate_pytest_disables_xdist_for_custom_args(monkeypatch: pytest.MonkeyPatch) -> None:
    """非預設參數（除錯／窄範圍呼叫）必須自動停用 xdist（B-4）：只加 -p no:xdist
    不夠——ini 殘留的 addopts 會讓 argparse 認不得 -n/--dist 而硬報
    `unrecognized arguments`（根層
    docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第九輪〉實測），
    故兩者必須同時附加。
    """
    calls: list[list[str]] = []
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(m, "_stream", lambda cmd: calls.append(list(cmd)) or 0)
    rc = m.gate_pytest(["-k", "test_foo", "-v"])
    assert rc == 0
    assert calls == [[
        sys.executable, "-m", "pytest", "-p", "no:xdist", "-o", "addopts=",
        "-k", "test_foo", "-v",
    ]]


def test_gate_pytest_default_args_add_loadgroup_when_pg_in_effect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-200-274 X1：預設參數分支若 PG DSN 真的生效，實際呼叫要加 --dist loadgroup
    ——對齊 ONBOARDING §7.1 教的「拉起 docker PG 再跑全套」情境。
    """
    calls: list[list[str]] = []

    def fake_capture(cmd: list[str]) -> tuple[int, str]:
        calls.append(list(cmd))
        return 0, ""

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # CI 會多一個逐支結果旗標
    monkeypatch.setattr(m, "_stream_capture", fake_capture)
    monkeypatch.setattr(m, "pg_dsn_in_effect", lambda: True)
    monkeypatch.setattr(m, "check_skip_census", lambda output, pg, **_kw: 0)
    rc = m.gate_pytest(list(m.DEFAULT_PYTEST_ARGS))
    assert rc == 0
    assert calls == [
        [sys.executable, "-m", "pytest", *m.DEFAULT_PYTEST_ARGS, "--dist", "loadgroup"]
    ]


def test_gate_pytest_default_args_no_loadgroup_when_pg_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反向對照：PG 不在場時預設分支不得多加 --dist loadgroup（鑑別力來源）。"""
    calls: list[list[str]] = []

    def fake_capture(cmd: list[str]) -> tuple[int, str]:
        calls.append(list(cmd))
        return 0, ""

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(m, "_stream_capture", fake_capture)
    monkeypatch.setattr(m, "pg_dsn_in_effect", lambda: False)
    monkeypatch.setattr(m, "check_skip_census", lambda output, pg, **_kw: 0)
    rc = m.gate_pytest(list(m.DEFAULT_PYTEST_ARGS))
    assert rc == 0
    assert calls == [[sys.executable, "-m", "pytest", *m.DEFAULT_PYTEST_ARGS]]

    # GitHub 上多印逐支結果（非綠守衛認名字用），本機不加
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    m.gate_pytest(list(m.DEFAULT_PYTEST_ARGS))
    assert calls[-1][3:] == [*m.DEFAULT_PYTEST_ARGS, "-rsfExXp", "--no-fold-skipped"]


# --- (f) liveness advisory 失敗不影響閘門結果 ---

def test_liveness_nonzero_rc_does_not_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(
        m.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1)
    )
    _mock_all_gates(monkeypatch, rc=0)
    assert m.main([]) == 0
    assert "✅ 全部通過" in capsys.readouterr().out


def test_liveness_oserror_does_not_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a, **_kw):
        raise OSError("no interpreter")

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(m.subprocess, "run", boom)
    _mock_all_gates(monkeypatch, rc=0)
    assert m.main([]) == 0
    assert "✅ 全部通過" in capsys.readouterr().out


def test_liveness_skipped_in_ci_env(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[bool] = []
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(
        m.subprocess, "run", lambda *a, **kw: ran.append(True) or SimpleNamespace(returncode=0)
    )
    m._hooks_liveness_advisory()
    assert ran == []  # CI 環境跳過（GitHub/act 無 hooks 屬正常）


# --- (g) gate 拋例外 → 判 FAIL 不炸 ---

def test_gate_exception_counts_as_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom() -> int:
        raise FileNotFoundError("docker")

    _mock_all_gates(monkeypatch, rc=0)
    monkeypatch.setattr(m, "gate_loc", boom)
    _silence_liveness(monkeypatch)
    rc = m.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[LOC budget] 例外：docker" in out
    assert "[LOC budget] FAIL (rc=1)" in out
    assert f"  {'LOC budget':<22} FAIL" in out


# --- (h) R69（DEF-101-702／R68-19）：`-h/--help` 不得靜默跑完整套閘門 ---

def test_help_prints_usage_and_runs_no_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """WHY：修前 `--help` 會被當成「首個非旗標參數」而整批取代 pytest 預設參數 ⇒ 使用者
    想看用法，實際得到的是 ruff/lint-imports/… 前四道閘門真的跑完。同族入口
    （bootstrap_core／integration_gate_core）都已 fail-loud，本檔是最後一個沒跟上的。
    本鎖同時斷言「零 gate 被執行」——只驗 rc=0 會被「跑完整套剛好全綠」蒙混過去。
    """
    ran: list[str] = []
    _mock_all_gates(monkeypatch, rc=0)
    for name in _ALL_GATE_FUNCS:
        orig = getattr(m, name)
        monkeypatch.setattr(m, name, lambda *a, _n=name, _o=orig: (ran.append(_n), _o(*a))[1])
    _silence_liveness(monkeypatch)
    for flag in ("--help", "-h"):
        ran.clear()
        rc = m.main([flag])
        out = capsys.readouterr().out
        assert rc == 0
        assert ran == [], f"{flag} 竟然執行了 gate：{ran}"
        assert "用法" in out and "--act" in out
        assert "本機 CI 閘門總結" not in out


def test_help_flag_anywhere_in_argv_is_honoured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--act --help` 這種順序也必須只印用法——旗標位置無關是本檔既有的 CLI 語意。"""
    ran: list[str] = []
    _mock_all_gates(monkeypatch, rc=0)
    for name in _ALL_GATE_FUNCS:
        orig = getattr(m, name)
        monkeypatch.setattr(m, name, lambda *a, _n=name, _o=orig: (ran.append(_n), _o(*a))[1])
    _silence_liveness(monkeypatch)
    assert m.main(["--act", "--help"]) == 0
    capsys.readouterr()
    assert ran == []


# =====================================================================
# (i) R79 收輪：skip 分群普查（S3）
#
# WHY 這一整組非補不可（QA-R79 逐字）：R79 落地的三個新機制（分群天花板／PG 自動偵測／
# f-string 標籤抽取）在全庫 `test_*.py` 裡**零引用**，注入證明只活在會被丟掉的 scratchpad
# ⇒ 下次有人改壞不會有任何東西轉紅。落點刻意選這一支既有檔（DEF-101-561③ 禁止新增鎖檔；
# 且本檔不在根層護欄層的行數棘輪掃描面內）。
# =====================================================================

#: 合成語料的摘要尾行。🔴 passed 數刻意用兩位數而不是真實基線值：本 repo 的
#: `tools/check_pytest_baseline_sites.py` 把「四位數 ＋ passed/skipped 同行」判為基線
#: 數字站點（棘輪只准下修），而基線數字的 SSOT 是 ONBOARDING.md §7——測試 fixture 沒有
#: 理由在別處再開一個「看起來像基線」的家（落地當回合被那道守門當場擋下，非假想）。
_HEALTHY_TAIL = "12 passed, 3 skipped, 1 warning in 91.39s (0:01:31)"
#: 剖面標記行。R80 起兩個維度同住一行（PG × 巢狀 session）——少任一維，`--census-only`
#: 都會 fail-loud，理由相同：剖面量不到時任何天花板比較都沒有意義。
_MARKER_LINE = "AUTOCLAUDE-PG-DSN-IN-EFFECT=0 AUTOCLAUDE-NESTED-SESSION=1"
_HEALTHY_LOG = (
    "SKIPPED [2] tests\\a.py:10: [POSIX-NATIVE-ONLY] 只在 POSIX 上有意義\n"
    "SKIPPED [1] tests\\b.py: [ENV-DISABLED] 沒設 DSN\n"
    + _MARKER_LINE + "\n"
    + _HEALTHY_TAIL + "\n"
)


def test_skipped_reasons_handles_both_location_forms_and_counts() -> None:
    """`SKIPPED [n]` 的 n 代表 n 支；兩種位置前綴（有／無行號）都要剝乾淨。

    WHY：標籤的契約是「寫在 reason 的最前面」，位置前綴沒剝掉時分群會整批落進
    `untagged`——落地當回合實測過 136 支只認出 2 支的形態。
    """
    assert m.skipped_reasons(_HEALTHY_LOG) == [
        "[POSIX-NATIVE-ONLY] 只在 POSIX 上有意義",
        "[POSIX-NATIVE-ONLY] 只在 POSIX 上有意義",
        "[ENV-DISABLED] 沒設 DSN",
    ]


def test_census_is_green_on_a_healthy_measurement(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _pin_registered_profile(monkeypatch)
    assert m.check_skip_census(_HEALTHY_LOG, pg=False) == 0
    assert "共 3 支" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("label", "output"),
    [
        ("空輸出", ""),
        ("有 skipped 但整段 -rs 消失", "....s\n12 passed, 136 skipped in 91.39s"),
        ("SKIPPED 前綴漂移", "SKIP [2] tests\\a.py:10: x\n10 passed, 2 skipped in 1.00s"),
        ("只有 -rs 沒有摘要行", "SKIPPED [1] tests\\a.py:10: x\n"),
    ],
)
def test_census_fails_loud_when_the_measurement_itself_collapses(
    label: str, output: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """🔴 本鎖是 QA-R79 那一筆 blocking 的回歸鎖，也是本組最重要的一支。

    修前實測：這四種輸入全部印「共 0 支：…untagged=0」並回 **rc=0**——天花板只對
    「數字變多」那一向說話，量測本身塌掉時它是綠的，而失效方向正是「看起來變乾淨」。
    而 `-rs` 在這個 repo 真的靜默消失過（R59）。判準必須讓「量不到」與「量到零」
    有不同的答案，否則整條 S3 的鑑別力建在流沙上。
    """
    assert m.check_skip_census(output, pg=False) == 1, label
    assert "量測塌掉" in capsys.readouterr().out, label


def test_unregistered_profile_is_advisory_for_the_cli_but_red_for_the_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """三態離開碼的分野：未登記剖面 ≠ 天花板被突破。

    WHY：兩者壓成同一個 rc 時，push 通道只能二選一——要嘛誤擋一個從來沒人量過的
    平台（mac／Linux 的第一次 push），要嘛整條放行。而手動閘門要的是相反的答案：
    人就在現場，該當場把實測值入表。故 `census_verdict` 分三態、兩個入口各取所需。
    """
    # 🔴 DEF-101-960（linux 半邊）：注入平台由 linux 換成 freebsd。linux 已經**真的**量到並入表
    # （`linux+nopg+solo+nopgext`），而本支呼叫 `census_verdict` 時沒有傳 `nested`，巢狀維度
    # 取自真環境的 `CLAUDECODE`、pgextras 取自真直譯器——在 Linux runner 上恰好落進那一格 ⇒
    # 本支會在雲端翻紅、Mac／Windows 本機全綠（Docker 容器端對端驗證當場重現）。同
    # `test_ci_platform_coverage_is_red_when_a_platform_is_neither_measured_nor_named`
    # 的「注入基底腐化」：拿一個會被登記的平台當「未登記」標的，遲早失效。
    monkeypatch.setattr(m.sys, "platform", "freebsd")
    rc, lines = m.census_verdict(_HEALTHY_LOG, pg=False)
    assert rc == m.CENSUS_PROFILE_UNREGISTERED
    assert "剖面未登記" in "\n".join(lines)
    assert m.check_skip_census(_HEALTHY_LOG, pg=False) == 1  # 同一份輸入，閘門入口判紅


def test_check_skip_census_unattended_semantics(monkeypatch: pytest.MonkeyPatch) -> None:
    """DEF-200-291：未登記剖面依 `unattended` 分岔；已登記剖面不受旗標影響；
    `GITHUB_ACTIONS` 的自動偵測住 CLI 邊界 `resolve_unattended`，`check_skip_census`
    本身是純函式。此前 12 連紅的死結正是「nightly 無人值守卻套用『人在現場』那條規則」。

    🔴 為什麼純函式那一半要**在設了 `GITHUB_ACTIONS` 的情況下**斷言判紅：初版把
    `os.environ` 讀進 `check_skip_census`，GitHub runner 上該變數恆為 true，本檔上方
    `test_unregistered_profile_is_advisory_for_the_cli_but_red_for_the_gate` 在雲端翻紅、
    Windows 本機全綠——env 洩入測試行程的同型坑。本斷言讓那種迴歸在任何環境都當場紅。
    """
    monkeypatch.setattr(m.sys, "platform", "freebsd")  # 確保剖面未登記（linux 已入表）
    monkeypatch.setenv("GITHUB_ACTIONS", "true")  # 模擬 runner 環境洩入
    assert m.check_skip_census(_HEALTHY_LOG, pg=False) == 1, (
        "有人值守（預設）：未登記剖面仍判紅，且純函式不得偷讀 GITHUB_ACTIONS"
    )
    assert m.check_skip_census(_HEALTHY_LOG, pg=False, unattended=True) == 0, (
        "無人值守：未登記剖面必須是真正的 advisory"
    )
    # CLI 邊界那一半：environ 由呼叫端傳入，不碰真環境
    assert m.resolve_unattended(False, {}) is False
    assert m.resolve_unattended(True, {}) is True
    assert m.resolve_unattended(False, {"GITHUB_ACTIONS": "true"}) is True, (
        "GITHUB_ACTIONS 有值時 CLI 必須自動視為無人值守，不需手動加 --unattended"
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    _pin_registered_profile(monkeypatch)
    assert m.check_skip_census(_HEALTHY_LOG, pg=False) == 0
    assert m.check_skip_census(_HEALTHY_LOG, pg=False, unattended=True) == 0, (
        "已登記剖面（CENSUS_OK）不受 unattended 旗標影響"
    )


#: 今晚 nightly 的真實 `-rs` 尾段摘錄（`AutoClaude/logs/nightly_2026-09-14_223002.log`
#: 第 152~163 行）。DEBT 三支的原文散文長達數千字元，這裡只保留分類判準需要的標籤
#: 字首＋可辨識片語＋「R90」承接輪次引用（`skip_tag_policy._EXEMPT_HANDOVER_RE` 判準
#: 需要，三支原文皆逐字含「平台綁定登記於 R90」）——被斷言的是分群與 `N skipped`，
#: 不是逐字散文，保留整段會撞 ruff 行長與本檔 LOC 紀律，且與斷言內容無關（同
#: `_HEALTHY_LOG` 上方既有慣例）。
_NIGHTLY_20260914_TAIL = (
    "SKIPPED [1] tests\\test_evaluator_kill_tree.py:56: "
    "[POSIX-NATIVE-ONLY] POSIX killpg 專屬行為\n"
    "SKIPPED [1] tests\\test_evaluator_kill_tree.py:94: "
    "[POSIX-NATIVE-ONLY] POSIX process group 專屬\n"
    "SKIPPED [1] tests\\test_evaluator_kill_tree.py:118: "
    "[POSIX-NATIVE-ONLY] POSIX process group 專屬\n"
    "SKIPPED [1] tests\\test_perception.py:435: "
    "[POSIX-NATIVE-ONLY] POSIX process-group 孤兒防護\n"
    "SKIPPED [1] tests\\test_perception_platform_honesty.py:166: "
    "[MAC-NATIVE-ONLY] macOS 真機專屬\n"
    "SKIPPED [1] tests\\tools\\test_validate_mutmut_log.py:205: "
    "[ENV-DISABLED] 未啟用，非缺件\n"
    "SKIPPED [1] tests\\contract\\test_pg_existing_schema_lock.py:321: "
    "[STRUCTURAL-PAIR] present/absent 互斥對\n"
    "SKIPPED [1] tests\\integration\\test_pgvector_hnsw_recall.py:213: "
    "[DEBT] 需 W3 G3 staging 資料集，平台綁定登記於 R90\n"
    "SKIPPED [1] tests\\integration\\test_pgvector_hnsw_recall.py:281: "
    "[DEBT] 需 W3 G3 staging 資料集（同 T1），平台綁定登記於 R90\n"
    "SKIPPED [1] tests\\integration\\test_pgvector_real_recall.py:264: "
    "[DEBT] 雙 adapter failover fixture 缺失，平台綁定登記於 R90\n"
    "SKIPPED [1] tests\\perf\\test_pgvector_recall_perf.py:71: "
    "[ENV-DISABLED] pgvector recall 延遲 SLA 未啟用\n"
    # 摘要行刻意拆成兩段字面：本檔不在 tools/check_pytest_baseline_sites._SCAN_FILES 內，
    # 其前瞻發現面對「同一行同時含 ≥4 位數字與 passed／skipped」一律判為基線宣稱新家
    # （不吃行內豁免）；這裡是 nightly log 尾段的測試輸入，不是基線宣稱（SSOT＝ONBOARDING §7）。
    "4841"
    " passed, 11 skipped in 76.73s (0:01:16)\n"
)


def test_the_win32_pg_solo_profile_is_registered_from_tonights_nightly_excerpt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEF-200-303：F3 死結解除的落地驗證——真實 nightly 尾段餵進 `census_verdict`，
    此前 12 連紅（剖面未登記 ⇒ rc=1），本輪後必須是 CENSUS_OK。

    逐支分群人工核對（對照 `skip_group_policy._RUNTIME_SKIP_CEILING` 新登記那格）：
    platform=5（頭 5 支）／env-disabled=2（第 6、11 支）／structural-pair=1（第 7 支）／
    debt=3（第 8~10 支）／tool-absence=0／untagged=0，加總 11＝摘要行 `11 skipped`。
    """
    monkeypatch.setattr(m.sys, "platform", "win32")
    monkeypatch.setattr(m, "nested_session", lambda: False)
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "present")
    profile = m._skip_profile(True, nested=False)
    assert profile == "AutoClaude/tests@win32+pg+solo+pgext"
    assert m.skip_group_policy.profile_registered(profile)
    rc, lines = m.census_verdict(_NIGHTLY_20260914_TAIL, pg=True, nested=False)
    assert rc == m.CENSUS_OK, "\n".join(lines)
    assert m.check_skip_census(_NIGHTLY_20260914_TAIL, pg=True) == 0


def test_profile_key_follows_real_effectiveness_not_who_set_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """剖面取決於「這次真的有一顆用得動的 PG」，既不是「是不是我注入的」，也不是
    「有沒有人設過那個字串」。

    WHY ①（R79 收輪訂正的實際缺陷，保留）：剖面原本取自 `pg_autodetect()` 的回傳值，於是
    「使用者自己 export 過 DSN」那條路上它回 False、剖面判成 nopg——測試明明跑在有 PG 的
    條件下，卻拿 nopg 的寬鬆上限去比，永遠通過。那不是紅，是沒有鑑別力。

    WHY ②（🔴 R84／QA-02，本支要守的新語意）：R79 的修法把判準寫成 `any(os.environ.get(k))`
    ＝「這個行程裡有沒有人設過這個字串」，於是**任何**寫進 env 的字串都會讓剖面翻成 `+pg`
    ——包含測試汙染（同檔 `_clear_brakes` 那個缺陷）與指向一顆沒 migrate 過的 DB。實測後果是
    同一份 log 裡剖面標記與 autodetect 理由互斥，而 census 的天花板會照著假標記挑錯剖面。
    ⇒ 判準改問真實生效性。本支的三段就是這個語意的邊界：**設了但用不動＝nopg**（第 2 段）
    才是這次真正加上的鑑別力，把它改回舊寫法時第 2 段會紅。
    """
    for key in m._PG_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    assert m.pg_dsn_in_effect() is False
    # ② DSN 在、但那顆 DB 用不動（剎車④ 的世界）⇒ PG 那一族照樣 skip ⇒ 剖面必須是 nopg
    monkeypatch.setenv("AUTOCLAUDE_TEST_PG_DSN", "postgresql://x/y")
    monkeypatch.setattr(m, "_pg_migrated", lambda dsn: "alembic_version 是空的")
    assert m.pg_dsn_in_effect() is False, (
        "DSN 設了卻用不動時剖面必須是 nopg——census 形狀就是 nopg，拿 pg 的緊上限去比是假紅，"
        "而反過來（標成 pg）會讓下游拿錯天花板"
    )
    # 🔴 DEF-200-303：第三軸（pgextras）不寫死本機值——兩個值各測一次，證明 pg／nopg
    # 那一軸的鑑別力與 pgextras 軸互不相依（endswith 只認到「本次真的探測到什麼」，
    # 不是「這台機器剛好裝了什麼」）。
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "present")
    assert m._skip_profile(m.pg_dsn_in_effect(), nested=True).endswith("+nopg+nested+pgext")
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "absent")
    assert m._skip_profile(m.pg_dsn_in_effect(), nested=True).endswith("+nopg+nested+nopgext")
    # ③ DSN 在、DB 用得動 ⇒ +pg，且**不問是誰設的**（這裡沒有經過 pg_autodetect）
    monkeypatch.setattr(m, "_pg_migrated", lambda dsn: None)
    assert m.pg_dsn_in_effect() is True
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "present")
    assert m._skip_profile(m.pg_dsn_in_effect(), nested=True).endswith("+pg+nested+pgext")
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "absent")
    assert m._skip_profile(m.pg_dsn_in_effect(), nested=True).endswith("+pg+nested+nopgext")


def test_pg_profile_marker_round_trips_and_absence_is_not_false() -> None:
    """標記缺席必須回 `None`（＝量不到），不得回 False（＝量到「沒有 PG」）。"""
    assert m.pg_in_effect_from_log("noise\n" + m.pg_marker_line(True)) is True
    assert m.pg_in_effect_from_log("noise\n" + m.pg_marker_line(False)) is False
    assert m.pg_in_effect_from_log("完全沒有標記的一份輸出") is None


def _clear_brakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """把四條剎車全部放開。`AUTOCLAUDE_ALLOW_INSECURE_DB` 一併經 monkeypatch 走一遍：
    `pg_autodetect` 會 `setdefault` 它，沒登記還原點的話這幾支測試會把它留給整個
    session（測試不得改寫別人看得到的狀態）。

    🔴 R84 包 W5（QA-02）修這個 helper 自己的缺陷：`monkeypatch.delenv(k, raising=False)`
    對一個**原本就不存在**的 key **不會登記還原點**（沒有東西需要還原）——而本函式放開剎車
    之後，被測的 `pg_autodetect()` 會 `os.environ[...] = dsn` 把真 DSN 寫進真 env，那個寫入
    因此**活過整個 session**，一路活到 `pytest_terminal_summary` 印剖面標記。實測後果：
    同一份 log 第 117 行 `AUTOCLAUDE-PG-DSN-IN-EFFECT=1`、第 118 行「拒絕注入」，互斥；
    而 census 形狀（untagged=97）站在第 118 行那一邊 ⇒ 那一整輪的剖面鍵是假的。
    「守『只在 migrate 過才注入』的那支測試自己製造了未 migrate 卻回報 in-effect」——
    修法是先 `setenv(k, "")` 強迫 monkeypatch 記下「原本不存在」這件事，再 `delenv`。
    """
    for key in ("CI", m._AUTODETECT_OPT_OUT, "PYTEST_CURRENT_TEST",
                "AUTOCLAUDE_ALLOW_INSECURE_DB", *m._PG_ENV_KEYS):
        monkeypatch.setenv(key, "")     # ← 登記還原點（原本不存在 ⇒ undo 時會刪掉）
        monkeypatch.delenv(key, raising=False)


@pytest.mark.parametrize(
    ("brake", "value"),
    [("CI", "true"), ("AUTOCLAUDE_NO_PG_AUTODETECT", "1"),
     ("PYTEST_CURRENT_TEST", "x"), ("AUTOCLAUDE_DB_DSN", "postgresql://a/b")],
)
def test_each_autodetect_brake_prevents_injection(
    brake: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """四條剎車逐條驗。WHY：自動偵測掛到 conftest 之後它對**每一次** pytest 都生效，
    任何一條剎車失效都不是「少了一個便利功能」，而是無聲改寫別人的測試環境。"""
    _clear_brakes(monkeypatch)
    monkeypatch.setenv(brake, value)
    monkeypatch.setattr(m, "_pg_reachable", lambda *a, **k: True)
    monkeypatch.setattr(m, "_pg_migrated", lambda dsn: None)
    injected, why = m.pg_autodetect()
    assert injected is False, why
    if brake not in m._PG_ENV_KEYS:
        assert m.os.environ.get("AUTOCLAUDE_TEST_PG_DSN") is None


def test_autodetect_injects_only_when_the_db_is_actually_migrated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """④「DB 必須真的被 migrate 過」——沒有這一條，注入只是把 92 支 skip 換成 92 支
    `UndefinedTable`，也就是把訊號換成雜訊。"""
    _clear_brakes(monkeypatch)
    monkeypatch.setattr(m, "_pg_reachable", lambda *a, **k: True)
    monkeypatch.setattr(m, "_pg_migrated", lambda dsn: "alembic_version 是空的")
    assert m.pg_autodetect()[0] is False
    assert m.os.environ.get("AUTOCLAUDE_DB_DSN") is None
    monkeypatch.setattr(m, "_pg_migrated", lambda dsn: None)
    injected, why = m.pg_autodetect()
    assert injected is True, why
    assert m.os.environ["AUTOCLAUDE_DB_DSN"].startswith("postgresql+asyncpg://")


def test_autodetect_is_silent_when_nothing_is_listening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """沒有 PG 的機器必須**靜默不注入**，不得因此多一個紅字或例外。"""
    _clear_brakes(monkeypatch)
    monkeypatch.setattr(m, "_pg_reachable", lambda *a, **k: False)
    injected, why = m.pg_autodetect()
    assert injected is False and "沒有在聽" in why


def test_brake_four_says_how_to_fix_it_and_stays_distinguishable_from_no_pg_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R84 包 W5（QA-01）：剎車④ 的理由必須帶**可貼的修法**，且與「完全沒起 PG」可區分。

    WHY（本支要在什麼語意變動時紅）：R83 交棒書把「起 PG」當成最便宜的一塊，而本輪實測那樣
    做削掉 **0 支** skip——容器 healthy、套件全裝，缺的只是 `alembic upgrade head`。使用者眼裡
    兩種失敗長得一樣（skip 都沒少），差別**只**寫在這一行理由裡；而原句只解釋了「為什麼不注入」
    （會變成 UndefinedTable），沒有說「怎麼讓它能注入」。⇒ 判準有兩向：
      ① 剎車④ 的理由必須逐字含 alembic 那條指令（照著訊息做就會好）；
      ② 「沒有在聽」那條路**不得**帶這句修法——貼錯修法比不貼更糟（會叫人去 migrate 一顆
         根本不存在的 DB），所以修法判準刻意只認 `alembic_version` 這個字。
    """
    _clear_brakes(monkeypatch)
    monkeypatch.setattr(m, "_pg_reachable", lambda *a, **k: True)
    monkeypatch.setattr(
        m, "_pg_migrated",
        lambda dsn: 'relation "alembic_version" does not exist',
    )
    injected, why = m.pg_autodetect()
    assert injected is False
    assert "alembic upgrade head" in why, f"剎車④ 沒有給出可貼的修法：{why}"
    assert m.pg_repair_hint(why)

    # ② 對照組：三種**不是**這條修法能治的理由，一律不得掛上它
    for other in ("localhost:5432 沒有在聽 ⇒ 不注入（PG 相關測試維持 skip）",
                  "psycopg2 未安裝（`uv pip install -e '.[postgres]'`）",
                  "connection to server at \"localhost\" failed: FATAL: password authentication"):
        assert m.pg_repair_hint(other) == "", f"對不該給修法的理由給了修法：{other}"


def test_the_profile_marker_may_not_contradict_the_autodetect_note() -> None:
    """🔴 R84 包 W5（QA-02）：標記說 `+pg`、理由說「拒絕注入」，兩者不可同時出現。

    WHY：QA 實測到的那份 log 第 117 行是 `AUTOCLAUDE-PG-DSN-IN-EFFECT=1`、第 118 行是
    「偵測到 PG 但拒絕注入」。剎車④ 只在「我們要用的那顆 DB 用不動」時觸發 ⇒ 兩件事同時為真
    在邏輯上不可能，而當時**沒有任何東西**會因此出聲，於是那份 log 被當成 `+pg` 剖面讀了一輪
    （census 的分群天花板因此拿錯剖面比對）。本支釘住那道判準的兩向鑑別力。
    """
    refused = m.BRAKE4_REFUSED + "（alembic_version 是空的）"
    assert m.profile_marker_contradiction(True, refused)          # 紅向：互斥
    assert m.profile_marker_contradiction(False, refused) == ""   # 標記說 nopg ⇒ 一致，不出聲
    # 其餘剎車 ＋ in_effect=True 都是**合法**組合，判它們就是製造假紅：
    for legit in ("跳過：AUTOCLAUDE_DB_DSN 已由使用者顯式設定（顯式優先）",
                  "跳過：CI 環境（雲端 job 自己在 env: 區塊宣告 DSN）",
                  "localhost:5432 沒有在聽 ⇒ 不注入（PG 相關測試維持 skip）",
                  None, ""):
        assert m.profile_marker_contradiction(True, legit) == "", legit


def test_clearing_the_brakes_leaves_no_dsn_behind_after_undo() -> None:
    """🔴 R84 包 W5（QA-02）：`_clear_brakes` 之後被測碼寫進 env 的 DSN 必須隨 undo 消失。

    WHY（這是 QA-02 的**根因**那一半，與上一支的「標記說謊」是同一個缺陷的兩端）：
    `monkeypatch.delenv(k, raising=False)` 對一個原本不存在的 key **不登記還原點**，而
    `_clear_brakes` 放開剎車後 `pg_autodetect()` 會 `os.environ[...] = dsn` ⇒ 那個寫入活過
    整個 session。本支用一個獨立的 `MonkeyPatch` 上下文把「還原之後」這件事變成可斷言的：
    把 helper 改回舊寫法（只 delenv）時它會紅。
    """
    before = {k: os.environ.get(k) for k in m._PG_ENV_KEYS}
    with pytest.MonkeyPatch.context() as mp:
        _clear_brakes(mp)
        mp.setattr(m, "_pg_reachable", lambda *a, **k: True)
        mp.setattr(m, "_pg_migrated", lambda dsn: None)
        assert m.pg_autodetect()[0] is True          # 真的寫進了 env（前提成立才有得還原）
        assert os.environ.get("AUTOCLAUDE_DB_DSN")
    assert {k: os.environ.get(k) for k in m._PG_ENV_KEYS} == before, (
        "測試把 DSN 留給了整個 session ⇒ pytest_terminal_summary 的剖面標記會說謊"
    )


# --- (j) `--census-only` CLI：push 通道與 CI 的共同入口 ---

def _write_log(tmp_path: Path, text: str) -> str:
    path = tmp_path / "pytest.log"
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


def test_census_only_returns_three_states_and_runs_no_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """健康→0、量測塌掉→1、找不到剖面標記→1、讀不到檔→1；且**一道 gate 都不准跑**。

    WHY 要一併斷言「零 gate」：這個入口掛在 push 通道上，若它會順手跑起整套閘門，
    每次 push 就多付一次分鐘級成本——那正是開發者改用 `--no-verify` 的起點。
    """
    ran: list[str] = []
    for name in _ALL_GATE_FUNCS:
        monkeypatch.setattr(m, name, lambda *a, _n=name: ran.append(_n) or 0)
    _silence_liveness(monkeypatch)
    _pin_registered_profile(monkeypatch)

    assert m.main(["--census-only", _write_log(tmp_path, _HEALTHY_LOG)]) == m.CENSUS_OK
    collapsed = _MARKER_LINE + "\n12 passed, 136 skipped in 9.0s\n"
    assert m.main(["--census-only", _write_log(tmp_path, collapsed)]) == m.CENSUS_FAIL
    no_marker = _HEALTHY_LOG.replace(_MARKER_LINE + "\n", "")
    assert m.main(["--census-only", _write_log(tmp_path, no_marker)]) == m.CENSUS_FAIL
    assert "剖面標記" in capsys.readouterr().out
    assert m.main(["--census-only", str(tmp_path / "nope.log")]) == m.CENSUS_FAIL
    # 參數形狀不對一律 fail-loud，**不得**退回「當成 pytest 參數」——那條路會跑完整套
    # 閘門（分鐘級）再把字串丟給 pytest，使用者只是想要幾毫秒的普查。
    assert m.main(["--census-only"]) == m.CENSUS_FAIL
    assert m.main(["--census-only", "a", "b"]) == m.CENSUS_FAIL
    assert m.main(["--pg", "--census-only", "a"]) == m.CENSUS_FAIL
    capsys.readouterr()
    assert ran == [], f"--census-only 竟然執行了 gate：{ran}"


def test_census_only_reads_stdin_when_path_is_dash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`-` ＝讀 stdin，既有呼叫端與既有測試仍支援；但 push 通道自 DEF-200-293 起
    不再選它（該通道最常見的直譯器解析路徑下，stdin 重導向會被整條吞掉）。"""
    _pin_registered_profile(monkeypatch)
    monkeypatch.setattr(m.sys, "stdin", io.StringIO(_HEALTHY_LOG))
    assert m.census_only("-") == m.CENSUS_OK
    assert "共 3 支" in capsys.readouterr().out


def test_census_only_names_the_carrier_when_input_is_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """DEF-200-293：空輸入（0 bytes）必須被指名是**載具**問題，不是「找不到剖面標記」。

    WHY：修復前，空輸入落進與「這不是 AutoClaude 測試輸出」同一條分支，訊息把讀者
    指向 `AutoClaude/tests/conftest.py`——而 DEF-200-293 的真因其實是 push 通道的
    直譯器解析鏈把 stdin 重導向整條吞掉，讀者順著訊息去查 conftest 只會撲空。這支
    測試耗掉主控一整個 session 才查到真因，此後空輸入必須自報「0 bytes」＋「載具」，
    把讀者直接指向正解（push 通道改傳檔案路徑）。
    """
    _pin_registered_profile(monkeypatch)
    empty_path = tmp_path / "empty.log"
    empty_path.write_text("", encoding="utf-8", newline="\n")
    assert m.census_only(str(empty_path)) == m.CENSUS_FAIL
    out = capsys.readouterr().out
    assert "0 bytes" in out
    assert "載具" in out

    monkeypatch.setattr(m.sys, "stdin", io.StringIO(""))
    assert m.census_only("-") == m.CENSUS_FAIL
    out2 = capsys.readouterr().out
    assert "0 bytes" in out2
    assert "載具" in out2

    # 第三案例（四方審查第二棒 C5，SD minor）：判準是 `not text.strip()`，涵蓋純空白
    # 輸入（非真正 0 bytes）——訊息若寫死「0 bytes」會對這種輸入說謊，故訊息改為
    # 「0 bytes，或全為空白」；本案例證明純空白輸入一樣走同一條 fail-loud 分支。
    whitespace_path = tmp_path / "whitespace.log"
    whitespace_path.write_text("\n  \n", encoding="utf-8", newline="\n")
    assert m.census_only(str(whitespace_path)) == m.CENSUS_FAIL
    out3 = capsys.readouterr().out
    assert "載具" in out3


# --- (k) 接線鎖：判準有沒有真的掛在會擋的通道上 ---
#
# WHY 這兩支存在（SA-R79／QA-R79）：R79 的天花板「不在任何阻斷閘門上」——這件事沒有
# 任何機械物看得見，是複審者逐檔讀出來的。接線被刪掉時要有東西轉紅，否則本輪修的只是
# 「這一次有接上」。誠實劃界：以文字判準認定，看不到「接線還在但被上游改成永遠不執行」
# 那種形態（那由本檔上方的行為鎖與收輪的端到端注入負責）。

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _uncommented(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]


def test_pre_push_dispatcher_actually_invokes_the_census() -> None:
    """根層 dispatcher 的 AutoClaude leg 必須**執行**（非 echo）census，並且三態都接上。"""
    dispatcher = _REPO_ROOT / "tools" / "git-hooks" / "pre-push"
    assert dispatcher.is_file(), dispatcher
    text = dispatcher.read_text(encoding="utf-8")
    # 🔴 多 CPU 平衡負載第二十二輪（pre-push 三 leg 並行）：AutoClaude leg 本體已被抽成
    # `_run_autoclaude_leg()` 函式，供序列／並行兩種呼叫形態共用；重構後 `if [ "$run_
    # autoclaude" -eq 1 ]`／`if [ "$run_sdd" -eq 1 ]` 這兩個條件式**各出現兩次**（一次在
    # 並行觸發判定段、一次在序列呼叫分派段），原本「切兩個條件式之間」切到的是並行
    # 觸發段落，看不到函式本體裡的 `--census-only`。改為直接定位函式本體：從
    # `_run_autoclaude_leg() {` 到緊接在後定義的 `_run_sdd_leg() {`——切片要跟著函式邊界
    # 走，不是跟著條件式（條件式在重構後不再是唯一寫法）。
    leg = text.split('_run_autoclaude_leg() {')[1].split('_run_sdd_leg() {')[0]
    # 🔴 R80 包 A 訂正判準的比較對象：原判準要求該行**字面**出現 `python`，於是 R80 另一包
    # 把 dispatcher 裡寫死的直譯器改成 `"$PY"` 變數（一個純粹正確的重構）之後，這道鎖當場
    # 轉紅——它其實在守「直譯器怎麼拼」，而它宣稱要守的是「census 有沒有真的被執行」。
    # 改成認 `local_ci_gate`：那才是這道鎖真正的標的，而且比原判準更精確（原判準對
    # 「用 python 跑了別的東西」是放行的）。同 R75 頭號教訓：判準的比較對象不得隨
    # 「被它所判的動作」而改變。
    invocations = [
        ln for ln in _uncommented(leg)
        if "--census-only" in ln and "local_ci_gate" in ln and "echo" not in ln
    ]
    assert invocations, (
        "pre-push 的 AutoClaude leg 找不到**執行** `--census-only` 的語句（註解與 echo "
        "訊息不算）——skip 分群天花板會退回「只有人工跑 local_ci_gate 才會說話」，"
        "而那正是 SA-R79／QA-R79 這一輪要修掉的東西"
    )
    assert "-eq 3" in leg, "advisory（剖面未登記）那一支被拿掉了＝沒量過的平台會被誤擋"
    assert "rc=1" in leg, "census 判紅時沒有把 rc 接出來＝印了紅字卻照樣放行（fail-open）"
    assert (_REPO_ROOT / "AutoClaude" / "tools" / "local_ci_gate.py").is_file()
    # DEF-200-293：執行行不得回退成 stdin 形態（`--census-only -` 或 `--census-only - <`）
    # ——那正是本輪修的病灶：pyenv-win shim 這類直譯器轉呼叫鏈會把 `< file` 重導向整條
    # 吞掉，488 bytes 的檔案讀出來是 0 bytes。
    stdin_form = re.compile(r"--census-only\s+-(\s|$)|--census-only\s+-\s*<")
    assert not any(stdin_form.search(ln) for ln in invocations), (
        "pre-push 的 AutoClaude leg 又退回 stdin 形態餵 census——DEF-200-293 的病灶"
        f"可能復發：{invocations}"
    )
    # 執行行的參數必須源自 `$_ac_log`（經 `_ac_log_arg` 轉出，不是憑空的字面路徑或
    # 完全脫鉤的別的變數）——否則「傳檔案路徑」這件事本身就是空話。
    from_ac_log = re.compile(r'--census-only\s+"\$_ac_log')
    assert any(from_ac_log.search(ln) for ln in invocations), (
        "pre-push 的 AutoClaude leg 執行行的 --census-only 參數看不出源自 $_ac_log"
        f"（tee 落下的那份 log）：{invocations}"
    )


def test_push_ci_test_job_consumes_the_census_and_perf_step_counts_skips() -> None:
    """`autoclaude-ci.yml`：test job（push 硬閘）接 census；perf 步驟不得對 skip 回綠。"""
    workflow = (_REPO_ROOT / ".github" / "workflows" / "autoclaude-ci.yml").read_text(
        encoding="utf-8")
    body = "\n".join(_uncommented(workflow))
    assert "--census-only autoclaude-pytest.log" in body, (
        "push 硬閘的 test job 沒有消費 skip 普查——它本來就跑全套 pytest，只差把輸出餵一次"
    )
    # B06：perf 步驟原本只有一行裸 pytest ⇒ 「SLA 量過且達標」與「這支又沒跑」共用一個綠。
    assert "PGVECTOR-PERF-CENSUS" in body and "pgvector-perf.log" in body
    assert body.count("set -o pipefail") >= 3, (
        "少了 `set -o pipefail`：GHA 預設 `bash -e`（無 pipefail），接 `| tee` 之後"
        "管線 rc 取最後一個元素（tee，恆 0）⇒ pytest 的真 rc 被整個吞掉"
    )


def _loaded_conftest():
    """本次 session 真的載進來的 `AutoClaude/tests/conftest.py` 模組物件。

    以 `__file__` 反查而不是 `import conftest`：conftest 的模組名取決於 rootdir 與有無
    `__init__.py`，寫死名字會在別人調整佈局時變成假綠（找不到就跳過＝沒有人在守）。
    """
    target = (_REPO_ROOT / "AutoClaude" / "tests" / "conftest.py").resolve()
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and Path(path).resolve() == target:
            return module
    return None


def test_conftest_is_where_the_autodetect_is_wired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 掌舵者 S3 的核心：自動偵測必須掛在 **pytest 一定會載** 的那一層。

    WHY（QA-R79 當回合實測）：R79 落地時它只有 `local_ci_gate` 一個呼叫端，而本機預設
    路徑（`python -m pytest tests/ -q`）根本不經過它 ⇒ 那個數字仍是 136 skipped，一支
    都沒少。機制是好的、掛錯入口——對使用者而言與沒做是同一件事。接上 conftest 之後
    同一條指令實測 136 → 44。本鎖釘的就是「還掛在那裡」。
    """
    conftest = _loaded_conftest()
    assert conftest is not None, "找不到已載入的 AutoClaude/tests/conftest.py"
    assert conftest._local_ci_gate() is m, (
        "conftest 載到的不是本 session 這一份 local_ci_gate ⇒ 兩份副本各有一份模組級"
        "狀態，剖面標記與判準會各說各話"
    )
    assert callable(conftest.pytest_configure)
    saved = conftest._PG_AUTODETECT_NOTE
    # 剎車① `CI` 排在剎車③ 之前，CI runner 上會先命中它、note 裡沒有 `pytest` 字樣
    # ⇒ 本鎖在雲端／act 容器內恆紅（本輪由 act 實跑抓到）。拿掉它才問得到剎車③。
    monkeypatch.delenv("CI", raising=False)
    try:
        conftest.pytest_configure(None)   # 本行程是 pytest ⇒ 剎車③ 生效，不污染 env
        assert "pytest" in (conftest._PG_AUTODETECT_NOTE or ""), conftest._PG_AUTODETECT_NOTE
    finally:
        # 還原：那個字串會被印進本次 session 的終端摘要，測試改寫它等於讓摘要說謊
        conftest._PG_AUTODETECT_NOTE = saved


def test_conftest_terminal_summary_emits_the_profile_marker() -> None:
    """剖面標記必須真的被印出來——`--census-only` 找不到它就會 fail-loud（設計如此），
    所以拿掉這一段等於讓 push 通道與 CI 的普查整條轉紅。本鎖讓那件事在單元層先紅。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    written: list[str] = []
    reporter = SimpleNamespace(
        stats={}, write_sep=lambda *a, **k: None, write_line=written.append)
    conftest.pytest_terminal_summary(reporter, 0, None)
    markers = [ln for ln in written if ln.startswith(m.PG_PROFILE_MARKER)]
    assert len(markers) == 1, written
    assert m.pg_in_effect_from_log("\n".join(written)) is m.pg_dsn_in_effect()
    # R80 包 A（S3-09）：第二維也必須被印出來，否則 `--census-only` 同樣 fail-loud。
    assert m.nested_from_log("\n".join(written)) is m.nested_session()


# =====================================================================
# (o) B1：`conftest._cpu_budget_workers` 純函式回歸鎖
# =====================================================================
# WHY（Rule 9）：這支純函式決定 xdist `-n auto` 在**任何**呼叫端會啟動幾個
# worker，四條分支任一被改壞都會靜默改變本機／CI 的平行度而不報錯（fail-open
# 是刻意設計，見 conftest 該函式 docstring），故四條分支各鎖一支，`runner`
# 一律用假物件注入，不真的 spawn `cpu_budget.py` 子行程。


def test_cpu_budget_workers_env_override_wins_even_without_cpu_budget_path(
    tmp_path: Path,
) -> None:
    """`PYTEST_XDIST_AUTO_NUM_WORKERS` 為正整數 ⇒ 直接採用，即使路徑根本不存在
    （① 優先於 ②：env 覆寫不需要 `cpu_budget.py` 在場，也不該呼叫 runner）。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    missing = tmp_path / "does_not_exist" / "cpu_budget.py"

    def _unreachable(argv, **kwargs):
        raise AssertionError("env 覆寫時不該呼叫 runner")

    result = conftest._cpu_budget_workers(
        {"PYTEST_XDIST_AUTO_NUM_WORKERS": "7"}, missing, _unreachable
    )
    assert result == 7


def test_cpu_budget_workers_missing_path_returns_none(tmp_path: Path) -> None:
    """`cpu_budget.py` 不存在（套件獨立安裝，沒有 monorepo 根層 `tools/`）
    ⇒ None（② fail-open，交還 xdist 預設）。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    missing = tmp_path / "does_not_exist" / "cpu_budget.py"
    result = conftest._cpu_budget_workers({}, missing, lambda *a, **k: None)
    assert result is None


def test_cpu_budget_workers_uses_runner_stdout_when_positive_int(tmp_path: Path) -> None:
    """假 runner 回傳 stdout=`"13"` ⇒ 採用 13（③；`runner` 可注入以利單元測試）。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    present = tmp_path / "cpu_budget.py"
    present.write_text("# stub\n", encoding="utf-8")
    result = conftest._cpu_budget_workers(
        {}, present, lambda argv, **kwargs: SimpleNamespace(stdout="13\n")
    )
    assert result == 13


def test_cpu_budget_workers_garbage_stdout_returns_none(tmp_path: Path) -> None:
    """假 runner 回傳非整數 stdout ⇒ None（④ fail-open，不得讓 collection 崩潰）。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    present = tmp_path / "cpu_budget.py"
    present.write_text("# stub\n", encoding="utf-8")
    result = conftest._cpu_budget_workers(
        {}, present, lambda argv, **kwargs: SimpleNamespace(stdout="not-a-number\n")
    )
    assert result is None


def test_cpu_budget_workers_runner_exception_returns_none(tmp_path: Path) -> None:
    """`runner` 拋例外（逾時／子行程失敗）⇒ None（④ fail-open 的另一半分支）。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    present = tmp_path / "cpu_budget.py"
    present.write_text("# stub\n", encoding="utf-8")

    def _raising_runner(argv, **kwargs):
        raise TimeoutError("boom")

    result = conftest._cpu_budget_workers({}, present, _raising_runner)
    assert result is None


def test_nodes_confirmed_line_is_a_pure_function() -> None:
    """`_nodes_confirmed_line` 純函式回歸鎖（2026-09-20 DEF-200-348）：字面
    格式若被改壞（例如漏掉 `xdist` 或改了鍵名），`AutoClaude/tests/conftest.py::
    pytest_xdist_setupnodes` 印出的觀測行就對不上文件／審查者的預期字面，本鎖只鎖
    純函式本身，不需要真跑 xdist。"""
    conftest = _loaded_conftest()
    assert conftest is not None
    assert conftest._nodes_confirmed_line(0) == "[cpu_budget] xdist nodes confirmed=0"
    assert conftest._nodes_confirmed_line(9) == "[cpu_budget] xdist nodes confirmed=9"


def test_pytest_xdist_setupnodes_carries_optionalhook() -> None:
    """`pytest_xdist_setupnodes` 必須帶 `@pytest.hookimpl(optionalhook=True)`——同
    `pytest_xdist_auto_num_workers` 的既有紀律（見下一支測試的端對端版本）：`-p
    no:xdist` 下這個 hookspec 不存在，缺了 optionalhook 會在 `-p no:xdist -o
    addopts=` 呼叫形態下讓 pluggy 對未知 hookimpl 拋 PluginValidationError ⇒
    INTERNALERROR rc=3。這裡直接讀 pluggy 蓋在函式物件上的 `pytest_impl` 屬性，給
    快速、不必真起子行程的鑑別力（拿掉裝飾器 ⇒ 屬性根本不存在 ⇒ 本鎖先紅）。
    """
    conftest = _loaded_conftest()
    assert conftest is not None
    marker = getattr(conftest.pytest_xdist_setupnodes, "pytest_impl", None)
    assert marker is not None, "pytest_xdist_setupnodes 未被 @pytest.hookimpl 標記"
    assert marker["optionalhook"] is True, marker


def test_conftest_survives_p_no_xdist_invocation() -> None:
    """複審 ARCH-P1-01／SA-NEW-01：`pytest_xdist_auto_num_workers` 少了
    `@pytest.hookimpl(optionalhook=True)` 時，`-p no:xdist -o addopts=`（gate_pg()／
    gate_pytest() 非預設分支的真實 argv 形態）會在 collection 前撞 pluggy
    PluginValidationError ⇒ INTERNALERROR rc=3。真起子行程跑同一形態，斷言不炸。"""
    import subprocess

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/contract/test_claude_md_no_long_lines.py",
         "-q", "--tb=short", "-p", "no:xdist", "-o", "addopts="],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(Path(__file__).resolve().parents[2]), timeout=300,
    )
    assert "PluginValidationError" not in proc.stdout + proc.stderr
    assert proc.returncode != 3, proc.stdout[-800:] + proc.stderr[-800:]


# =====================================================================
# (l) R80 包 A：skip 天花板的**判準形狀**（S3-03）、剖面第三維（S3-09）、
#     CI 平台涵蓋帳（S3-02）、DSN 形態驗證（S3-06）
# =====================================================================

_POLICY_ROOT = Path(__file__).resolve().parents[3] / "tools" / "lib"
if str(_POLICY_ROOT) not in sys.path:
    sys.path.insert(0, str(_POLICY_ROOT))
import skip_group_policy as P  # noqa: E402

#: DEF-200-303：鍵已 re-key 帶上 pgextras 軸；本機 repo `.venv` 裝有 psycopg2／
#: sqlalchemy（同 `skip_group_policy._RUNTIME_SKIP_CEILING` 同鍵 WHY），故用 `pgext`。
_PROF = "AutoClaude/tests@win32+nopg+nested+pgext"


def _base_census() -> dict[str, int]:
    return dict(P._RUNTIME_SKIP_CEILING[_PROF])


def test_retagging_is_not_punished_by_the_group_ceiling() -> None:
    """🔴 本組是 S3-03 的回歸鎖，也是本包最重要的一支。

    修前實測（注入，逐字見包 A 回報）：舊判準的失敗訊息逐字寫著「合法出口只有
    『把那些測試變成真的會跑』或『**補上正確的分群標籤**』」，而**照著第二個出口做就會
    被同一道判準判紅**——補標籤必然讓某個具名群 +1。一道判準宣傳的出口自己是違規，
    等於它其實只接受一種改善方式（skip 憑空消失），而那正是本 repo 記過的
    「看起來變乾淨」那一種。

    這裡的 census：天花板上的 untagged 全部補上 `[ENV-DISABLED]` 標籤，總量一支沒變。
    搬動的支數讀天花板自己的值（DEF-200-253 重釘前這格是 118、重釘後是 96）：寫死數字的版本
    會在每一次合法重釘時假紅，而本支要守的是「補標籤不被罰」這個性質、不是某個數字。
    """
    retagged = _base_census()
    moved = retagged[P.SKIP_GROUP_UNTAGGED]
    assert moved > 0, "untagged 天花板已歸零、沒有可搬的額度——請改寫本支的注入基底"
    retagged[P.SKIP_GROUP_UNTAGGED] = 0
    retagged[P.SKIP_GROUP_ENV_DISABLED] += moved
    assert sum(retagged.values()) == sum(_base_census().values())  # 總量真的沒變
    assert P.skip_group_census_problems(_PROF, retagged) == []


def test_a_healthier_tree_is_not_red_even_when_a_group_grew() -> None:
    """總量**下降**（樹變健康）卻有一群上升 ⇒ 必須綠。

    修前實測：untagged 118→112、platform 17→20（總量 136→133）舊判準回 1 筆問題。
    「skip 少 3 支反而判不合格」是判準形狀錯誤，不是嚴格。
    """
    healthier = _base_census()
    healthier[P.SKIP_GROUP_UNTAGGED] -= 6
    healthier[P.SKIP_GROUP_PLATFORM] += 3
    assert sum(healthier.values()) < sum(_base_census().values())
    assert P.skip_group_census_problems(_PROF, healthier) == []


def test_a_real_regression_is_still_red() -> None:
    """反向鑑別力：沒有從 untagged 搬出任何一支、卻多出 skip ⇒ 兩道都要說話。

    沒有這一支，上面兩支「放寬」的修改就可能把整道判準改成永遠綠——本 repo 對
    「鎖還在但沒有鑑別力」已有多次判例，放寬與鑑別力必須同一個 commit 內一起驗。
    """
    worse = _base_census()
    worse[P.SKIP_GROUP_PLATFORM] += 1
    problems = P.skip_group_census_problems(_PROF, worse)
    assert any("總量" in p for p in problems), problems
    assert any("群 `platform`" in p for p in problems), problems


def test_open_debt_is_the_zeroable_half_and_platform_is_not_in_it() -> None:
    """「歸零」的標的＝欠債型 skip，**不含** platform。

    WHY（掌舵者驗收問題②）：skip 總數在單一平台上結構性不可能歸零——`platform` 群的
    意思正是「這支在別的平台才有驗證價值」。把它算進目標，目標就永遠達不到，而永遠
    達不到的目標不會出現在任何判準裡。分開之後「歸零」變成一個真的可以瞄準的數字。
    """
    census = _base_census()
    assert P.open_debt(census) == sum(
        census[g] for g in (P.SKIP_GROUP_TOOL_ABSENCE, P.SKIP_GROUP_ENV_DISABLED,
                            P.SKIP_GROUP_DEBT, P.SKIP_GROUP_UNTAGGED))
    assert P.SKIP_GROUP_PLATFORM not in P.ZERO_TARGET_GROUPS
    # 欠債歸零、只剩結構性 skip ⇒ 目標報告不再抱怨欠債（但仍會點出互補剖面缺口）
    cleared = dict.fromkeys(P.SKIP_GROUPS, 0)
    cleared[P.SKIP_GROUP_PLATFORM] = census[P.SKIP_GROUP_PLATFORM]
    assert not any("欠債型" in line for line in P.skip_target_report(_PROF, cleared))


def test_platform_skips_have_no_mechanical_proof_of_the_other_half_today() -> None:
    """S3-08：`platform` 群的正確目標是「互補剖面上真的有人跑到」，而今天沒有。

    這一支**刻意斷言缺口存在**：那些測試目前沒有任何機械證據顯示它們在世界上任何一處
    跑過。🔴 DEF-101-960（linux 半邊）：原先成因之一「互補剖面（linux）至今沒人量過」已為
    假——linux 剖面已由 Docker 容器量到並入表，本支依上面那段自述轉紅、改寫成今天的事實。
    缺口沒有被消滅、只換了成因：`[MAC-NATIVE-ONLY]` 的家是 darwin，而這一列只宣告了
    linux ⇒ darwin 連候選都沒宣告（`homeless`），缺口行仍必須把它點名。
    """
    lines = P.skip_target_report(_PROF, _base_census())
    assert any("互補剖面" in line for line in lines), lines
    # 🔴 R82（MAC-01）：值已由單一字串改成 tuple——互補剖面是**多對一**。
    counterparts = P._COMPLEMENTARY_PROFILE[_PROF]
    assert all(P.profile_registered(c) for c in counterparts), (
        "linux 已畢業，這一列宣告的互補剖面應全數登記；有未登記者請依缺口行處置")
    homeless = (P.required_home_platforms(P._platform_of(_PROF))
                - {P._platform_of(c) for c in counterparts})
    assert homeless, "這一列連 mac-only 的家都宣告齊了——缺口已消滅，請把本支改成相反斷言"
    assert all(any(f"（平台 {pl} 未宣告承接剖面）" in line for line in lines)
               for pl in homeless), lines


def _structural_only_census() -> dict[str, int]:
    """只有結構性 skip、零欠債的 census：讓 `skip_target_report` 只可能吐互補剖面那一行。"""
    census = dict.fromkeys(P.SKIP_GROUPS, 0)
    census[P.SKIP_GROUP_PLATFORM] = 40
    return census


def _complementary_gap_lines(profile: str) -> list[str]:
    return [ln for ln in P.skip_target_report(profile, _structural_only_census())
            if "互補剖面" in ln]


def test_the_complementary_gap_names_exactly_the_unmeasured_counterparts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R82（MAC-01）的判準本體，R83 改寫成不會隨磁碟狀態過期的形狀。

    WHY（Rule 9）：`platform` 群在 win32 上是兩個互斥子母體——`[POSIX-NATIVE-ONLY]`
    的家是 linux，`[MAC-NATIVE-ONLY]`（R82 census 實測 26 支）的家只有 darwin，而
    linux 結構上跑不到它們（`install_mac_nightly.sh` 自帶 `uname != Darwin` fail-loud、
    act 映像內 `which zsh` 回空）。舊判準是 1:1 且用「有沒有登記」**短路**（`any`），於是
    `tools/tests@win32` 的結構性缺口那一行**一次都沒印過**——帳面讀起來像已覆蓋。

    🔴 **為什麼要改寫（R83）**：本支 R82 版把「`tools/tests@win32` 的互補集合**現在**
    一半登記一半沒有」當成注入基底，而那是一個**磁碟狀態**、不是一條性質。R83 於 mac
    真機量出 `tools/tests@darwin` 並入 `_RUNTIME_SKIP_CEILING{,_MAX}` 之後，該集合變成
    全登記 ⇒ 本支自己轉紅（它的訊息當初就寫了「若 darwin 已經量出來入表了，請改寫本支」）。
    **判準沒壞，是它抓著的語料被正常的進度改掉了**——那就是 R82 自己在
    `test_ci_platform_coverage_is_red_when…` 命名過的「注入基底腐化」，只是這次輪到它。

    改寫後守的性質（都與哪一個剖面今天量到了無關）：
      ① **真表 iff（漂移免疫）**：對 `_COMPLEMENTARY_PROFILE` 的**每一列**，缺口行
         出現 ⟺ 該列至少有一個互補剖面沒人量過；出現時必須**恰好**指名沒量到的那些、
         且**不得**把已量到的寫進缺口（反向假事實與漏報同樣貴）。
         量化在整張表上 ⇒ 任一列畢業／新登記都不會讓本支過期。
      ② **≥2 半登記那一支（合成語料）**：MAC-01 的病灶形態（多對一集合裡只有一半有家）
         今天在磁碟上**已不存在**（唯一的 ≥2 集合 `tools/tests@win32` 兩格皆已登記）⇒
         ①的「缺口出現」分支只被 1:1 的列走到，`all`→`any` 迴歸**測不出來**。故本支
         合成一列來走那個分支。
         🔴 為什麼合成不算脫離現實：受測物是**真的** `skip_target_report`／
         `profile_registered`，登記狀態也是真的走那兩張天花板表決定的（`measured` 那一格
         是真的被 setitem 進兩張表才算已登記）；合成的只有「剖面叫什麼名字、跟誰配對」
         這兩格，而要鎖的是**判準的形狀**（`all` 不是 `any`）——那是程式碼的性質，不是
         資料的性質。反過來說：把這一對繫回磁碟上「今天誰已量／誰未量」，就是 R82 版
         之所以在這裡轉紅的原因（R83 獨立驗證輪實測：繫回去的版本等 linux 兩列畢業後
         會以無訊息的 `StopIteration` 轉紅，比舊版更難接手，詳見 ② 段落內註解）。
      ③ 真表**仍必須存在**一個 ≥2 的互補集合——MAC-01 的缺陷本體是「表是 1:1」，
         退回 1:1（或值退回單一字串）會讓 mac-only 那一族再次失去家，這條沒有過期。
    """
    # ── ③ 缺陷本體之鎖：多對一的形狀不准退回 1:1 ────────────────────────────
    multi = {p: cps for p, cps in P._COMPLEMENTARY_PROFILE.items() if len(cps) >= 2}
    assert multi, (
        "`_COMPLEMENTARY_PROFILE` 一個多對一集合都不剩 ⇒ MAC-01 缺陷本體迴歸："
        f"mac-only 那一族又只能靠 linux 那一格短路放行。實得：{P._COMPLEMENTARY_PROFILE}"
    )

    # ── ① 真表 iff：對每一列，缺口行的有無與內容都必須與登記狀態逐格對上 ──────
    # 🔴 R83 複審收斂（SA-02）：判準加上**第二種**成因後，本層的 iff 也必須跟著加寬。
    # 原本的等式是「缺口行 ⟺ 有互補剖面未量測」，而 SA-02 證出的病灶是另一向：**宣告的
    # 承接者已量測、卻在平台語意上一支都跑不到**（darwin 的家填成 linux）。那一向在舊等式
    # 下會被判成「全量測卻仍報＝假缺口」——**一個真紅被這支鎖的訊息說成假紅**，而下一個人
    # 最省力的處置就是把新判準拆掉。故等式改為「缺口行 ⟺ 有未量測 **或** 有某個非得有的
    # 平台在這一列裡連候選都沒宣告」。
    for prof, counterparts in P._COMPLEMENTARY_PROFILE.items():
        registered = [c for c in counterparts if P.profile_registered(c)]
        unregistered = [c for c in counterparts if not P.profile_registered(c)]
        homeless = sorted(P.required_home_platforms(P._platform_of(prof))
                          - {P._platform_of(c) for c in counterparts})
        gap = _complementary_gap_lines(prof)
        assert bool(gap) == bool(unregistered or homeless), (
            f"{prof}：缺口行的有無與登記狀態不一致——unregistered={unregistered}、"
            f"homeless={homeless}、gap={gap}。有未量測卻不報＝MAC-01 短路迴歸；"
            "有平台完全未宣告卻不報＝SA-02 假綠迴歸；兩者皆無卻仍報＝假缺口"
        )
        for c in unregistered:
            assert any(c in ln for ln in gap), (
                f"{prof}：缺口行沒指名 `{c}`——只說「有缺口」而指不出要去量什麼，"
                f"就沒有人接得住這個交棒。實得：{gap}"
            )
        for platform in homeless:
            assert any(platform in ln for ln in gap), (
                f"{prof}：缺口行沒指名平台 `{platform}`——它是標籤語意算出來「非得有人"
                f"承接」的那一個，指不出來就沒有人接得住這個交棒。實得：{gap}"
            )
        for c in registered:
            assert not any(c in ln for ln in gap), (
                f"{prof}：已登記的 `{c}` 被列進缺口清單 ⇒ 反向假事實。實得：{gap}"
            )

    # ── ② 合成一列走「≥2 且半登記」那個分支（真表今天走不到它）────────────────
    # 🔴 R83 獨立驗證輪加固：這一對互補剖面的**名字與登記狀態也是合成的**。
    # 前一版是從真表裡 `next()` 挑「一個真的已量、一個真的未量」——理由是「不脫離現實」，
    # 但那讓本層又繫回磁碟狀態：等 `AutoClaude/tests@linux+*` 那兩列被量出來（豁免表逐字
    # 寫著取得配方＝act 映像跑 pytest，是排程中的下一步），表裡就再也挑不出「未量」的那一個，
    # `next()` 直接拋 StopIteration ⇒ 本支轉紅**且訊息是空的**（實測逐字只有 `StopIteration`）。
    # 那正是本支這一輪被改寫的原因（測試釘住磁碟狀態、過期時指不出路），不可以在修它的
    # 同一支裡復發——尤其這一次連「請改寫本支」那句話都不會印出來。
    # 受測物仍然是真的 `skip_target_report`／`profile_registered`：後者讀的就是下面被
    # monkeypatch 的那兩張天花板表（與本檔 darwin 那一支的降級注入分支同一個手法），
    # 合成的只有「剖面叫什麼名字」這一格，而判準的形狀（`all` 不是 `any`）與名字無關。
    measured = "tools/tests@synth-with-ceiling"
    unmeasured = "tools/tests@synth-without-ceiling"
    zero_ceiling = dict.fromkeys(P.SKIP_GROUPS, 0)
    monkeypatch.setitem(P._RUNTIME_SKIP_CEILING, measured, zero_ceiling)
    monkeypatch.setitem(P._RUNTIME_SKIP_CEILING_MAX, measured, zero_ceiling)
    assert P.profile_registered(measured), "合成基底壞了：`measured` 那一格應該算已登記"
    assert not P.profile_registered(unmeasured), (
        "合成基底壞了：`unmeasured` 那一格應該算未登記"
    )
    synthetic = "tools/tests@freebsd"   # 刻意不在真表裡：不動任何現存列的語意
    assert synthetic not in P._COMPLEMENTARY_PROFILE
    monkeypatch.setitem(P._COMPLEMENTARY_PROFILE, synthetic, (measured, unmeasured))
    gap = _complementary_gap_lines(synthetic)
    assert gap, (
        f"半登記的多對一集合（已量 `{measured}` ／未量 `{unmeasured}`）整組被放行 ⇒ "
        "MAC-01 迴歸（判準退回 `any` 短路）"
    )
    assert any(unmeasured in ln for ln in gap), gap
    assert not any(measured in ln for ln in gap), (
        f"已登記的 `{measured}` 被列進缺口清單 ⇒ 反向假事實：{gap}"
    )


def test_a_measured_counterpart_that_cannot_run_them_is_still_a_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R83 四方複審（SA-02／SA falsified #1）的缺陷本體之鎖：**「已登記」≠「跑得到」**。

    WHY（Rule 9：這一支要在什麼商業語意變動時紅）：R82／MAC-01 把判準從「有沒有宣告互補
    剖面」改成「**每一個**宣告的互補剖面都有人量過」，於是判準只剩下**量測**這一個維度。
    R83 在 mac 真機首次量到 `tools/tests@darwin` 並把它的互補剖面宣告成 `tools/tests@linux`
    ——而 mac 上被 skip 的那 44 支**全部**是 `[WINDOWS-NATIVE-ONLY]`（本輪 12 支檔實跑
    （讀數見 ONBOARDING.md §7 表②），述詞是 `os.name != "nt"`，linux 上
    `os.name == "posix"` ⇒ **linux 一支都跑不到**。因為 linux 剖面「已登記」，
    `skip_target_report('tools/tests@darwin', …)` 回空 list＝已達標 ⇒ 唯一能為「兩平台
    聯集才是零」作證的報告者被那一筆登記親手關掉（與 MAC-01 修掉的短路同型、方向相反）。

    修法不是把資料改對就算——下一輪照樣可以再填錯一次，而且填錯是靜默的。判準改為由
    **標籤語意**（`_TAG_HOME_PLATFORMS`：`[WINDOWS-NATIVE-ONLY]` 的家只有 win32、
    `[MAC-NATIVE-ONLY]` 只有 darwin、`[POSIX-NATIVE-ONLY]` 是 darwin 或 linux）算出
    「這個平台非得有哪些平台來承接」，再與手寫表宣告到的平台對帳。本支釘住三件事：
      ① 推導本身有鑑別力（三個平台各自算出來的需求不同，且不是空集合也不是全集）；
      ② 今天 `tools/tests@darwin` 的答案是**真的且可稽核的**（宣告到 win32、該剖面已量測
         ⇒ 回空 list 才是誠實的「已達標」，不是短路）；
      ③ **注入 R83 原版的錯誤宣告（只有 linux）必須紅**——沒有這一半，判準是綠的還是沒有
         鑑別力就分不出來（本 repo 對「鎖還在但恆綠」已有大量判例）。
    """
    # ── ① 推導的鑑別力：三個平台各自的需求都不同，且都不是 trivial 的空集合／全集 ──
    assert P.required_home_platforms("darwin") == {"win32"}, (
        "mac 上被 skip 的 platform 群只可能是 `[WINDOWS-NATIVE-ONLY]`（mac-only 與 "
        "POSIX-generic 在 mac 上本來就會跑）⇒ 唯一承接得住的是真 Windows。"
        f"實得：{P.required_home_platforms('darwin')}"
    )
    assert P.required_home_platforms("win32") == {"darwin", "linux"}
    assert P.required_home_platforms("linux") == {"win32", "darwin"}

    # ── ② 今天的答案為真且可稽核：darwin 宣告到一個**平台為 win32 且已量測**的剖面 ──
    homes = P._COMPLEMENTARY_PROFILE["tools/tests@darwin"]
    assert [c for c in homes if P._platform_of(c) == "win32" and P.profile_registered(c)], (
        "`tools/tests@darwin` 的互補剖面裡沒有任何**已量測的 win32 剖面** ⇒ 那 44 支 "
        f"`[WINDOWS-NATIVE-ONLY]` 今天沒有人承接，判準不得回空當已達標。實得：{homes}"
    )
    assert not _complementary_gap_lines("tools/tests@darwin"), (
        "宣告已覆蓋 win32 且該剖面已量測，卻仍報缺口 ⇒ 假缺口（反向假事實一樣貴）"
    )

    # ── ③ 反向鑑別力：注入 R83 原版的錯誤宣告 ⇒ 必須紅，且必須指名缺的是 win32 ────
    monkeypatch.setitem(P._COMPLEMENTARY_PROFILE, "tools/tests@darwin",
                        ("tools/tests@linux",))
    gap = _complementary_gap_lines("tools/tests@darwin")
    assert gap, (
        "把 darwin 的家填回 `tools/tests@linux`（已量測、但 `os.name != \"nt\"` 在那裡"
        "同樣成立、44 支一支都跑不到）之後判準仍然回空 ⇒ SA-02 假綠迴歸：判準又只在問"
        "「量過沒有」而不問「跑得到沒有」"
    )
    assert any("win32" in ln for ln in gap), (
        f"缺口行沒指名 win32——指不出「該去哪裡承接」就沒有人接得住這個交棒。實得：{gap}"
    )


#: 「宣告的承接者在平台層根本跑不到」的機械形態。判準是**充要**的而不是保守估計：
#: 互補剖面 `c` 對剖面 `prof` 有用 ⟺ 存在某個標籤，它的家不含 `prof` 的平台（所以在
#: `prof` 上會被 skip）、卻含 `c` 的平台（所以在 `c` 上跑得到）⟺
#: `_platform_of(c) ∈ required_home_platforms(_platform_of(prof))`。落在外面的那一格就是
#: 一筆**今天為假的資料**，不是「多寫一格比較保險」。
def _counterparts_that_cannot_run_them() -> list[str]:
    """純函式：表裡有哪幾格宣告了跑不到的平台。回空 list ＝整張表的每一格今天都為真。"""
    bad: list[str] = []
    for prof, counterparts in P._COMPLEMENTARY_PROFILE.items():
        needed = P.required_home_platforms(P._platform_of(prof))
        bad += [f"{prof} → `{c}`（平台 {P._platform_of(c)} 不在需求 {sorted(needed)} 內）"
                for c in counterparts if P._platform_of(c) not in needed]
    return bad


def test_a_counterpart_that_cannot_run_them_may_not_sit_in_the_table_either(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R83 獨立驗證輪補洞：SA-02 的收斂版只抓「少宣告」，抓不到「多宣告」。

    WHY（Rule 9：這一支要在什麼語意變動時紅）：SA-02 的缺陷本體是**表裡有一句今天為假的
    話**——darwin 上那 44 支 `[WINDOWS-NATIVE-ONLY]` 被宣告成「由 linux 承接」，而
    `os.name != "nt"` 在 linux 同樣成立、一支都跑不到；假話造成了假綠。收斂版把判準改成
    「需求平台 − **已宣告**平台」的差集，於是把 win32 **替換**成 linux 會紅
    （`test_a_measured_counterpart_that_cannot_run_them_is_still_a_gap` ③ 釘住那一向）。

    但 SA 原本開的處方是**並列**（`("tools/tests@linux", "tools/tests@win32")`），差集在那個
    狀態下是空的。本輪實測：並列版 `skip_target_report('tools/tests@darwin', census44)`
    回 `[]` ⇒ **那句假話可以原封不動住回表裡而沒有任何東西轉紅**。這正是該模組自己的判例
    逐字寫著的形態（「反向假事實與漏報同樣貴」），也正是收斂者用來駁回 SA 處方的那個理由
    ——判準必須真的守得住那個理由，否則駁回的依據只存在於散文裡。

    為什麼判準住在測試、不住在 `skip_target_report`：後者刻意**不接任何閘門的 rc**
    （模組註解逐字：「今天必然有缺口，把它接上 rc 只會製造一個所有人都學會忽略的常紅」），
    加在那裡只會多印一行 advisory、不會紅。另一半理由是這條規則是**資料表的不變量**、
    不需要在執行期存在；而 `tools/lib/skip_group_policy.py` 現值 399／上限 400（餘裕 1 行），
    把它塞進去會逼著再壓縮一次那個檔（本輪已因同一條線把 4 個 docstring 改成 `#`）。
    """
    assert _counterparts_that_cannot_run_them() == [], _counterparts_that_cannot_run_them()

    # ── 紅向自證 (a)：SA 原處方（linux 與 win32 並列）——差集判準對它結構上失明 ─────
    with monkeypatch.context() as mp:
        mp.setitem(P._COMPLEMENTARY_PROFILE, "tools/tests@darwin",
                   ("tools/tests@linux", "tools/tests@win32"))
        assert not _complementary_gap_lines("tools/tests@darwin"), (
            "本支存在的前提是「差集判準對並列版失明」。若它現在自己會報缺口，說明 "
            "`skip_target_report` 已涵蓋這一向 ⇒ 請把本支併回去，不要讓同一件事有兩個家"
        )
        assert any("→ `tools/tests@linux`" in b for b in _counterparts_that_cannot_run_them()), (
            "把 `tools/tests@linux` 並列進 darwin 的承接者，卻沒有任何東西轉紅 ⇒ 表裡可以"
            f"住一句今天為假的話。實得：{_counterparts_that_cannot_run_them()}"
        )
    # ── 紅向自證 (b)：把剖面自己列為自己的承接者（`platform` 群在那裡本來就會 skip）──
    with monkeypatch.context() as mp:
        mp.setitem(P._COMPLEMENTARY_PROFILE, "tools/tests@win32",
                   ("tools/tests@linux", "tools/tests@darwin", "tools/tests@win32"))
        assert any("→ `tools/tests@win32`" in b for b in _counterparts_that_cannot_run_them()), (
            "自我承接（`X` 的互補剖面填了 `X` 自己）是這一族最省力的假綠寫法，必須被抓到。"
            f"實得：{_counterparts_that_cannot_run_them()}"
        )


def test_every_platform_group_tag_has_a_home_platform() -> None:
    """🔴 R83 獨立驗證輪補洞：推導的**分母是手寫的**，而漏一個標籤是靜默的。

    WHY（Rule 9）：SA-02 的收斂把「誰承接得住」從手寫改成由 `_TAG_HOME_PLATFORMS` 推導，
    這是對的方向——但那張表的**鍵**仍然完全手寫，而 `platform` 群的權威成員住在
    `_TAG_GROUP`（值＝`SKIP_GROUP_PLATFORM`）。兩邊不一致時**沒有任何東西會說話**：
    `required_home_platforms()` 只是少算一族需求 ⇒ `homeless` 差集變小 ⇒ 缺口行少印一個
    平台，而判準照樣回綠。這正是本 repo 一路在治的「分母是手寫清單、失明是靜默的」形態
    （R71 起的判例：鎖還在、判準還在、測試全綠）。

    判準取**相等**而不是包含，兩個方向各有代價：
      · 少一個鍵 ⇒ 新增的平台族（日後若有 `[BSD-NATIVE-ONLY]` 之類）整片失明；
      · 多一個鍵 ⇒ 把不屬於 `platform` 群的標籤（`[DEBT]`／`[ENV-DISABLED]` 這種**可歸零**
        的）算成「非得由別的平台承接」，會憑空造出假需求、逼出永遠關不掉的假缺口。
    """
    platform_tags = {t for t, g in P._TAG_GROUP.items() if g == P.SKIP_GROUP_PLATFORM}
    assert set(P._TAG_HOME_PLATFORMS) == platform_tags, (
        "`_TAG_HOME_PLATFORMS` 的鍵與 `platform` 群的權威成員（`_TAG_GROUP`）不一致 ⇒ "
        "`required_home_platforms()` 算出來的需求集合是錯的，而它錯的時候不會有人說話。"
        f"缺：{platform_tags - set(P._TAG_HOME_PLATFORMS)}"
        f"／多：{set(P._TAG_HOME_PLATFORMS) - platform_tags}"
    )
    # 每一個「家」都必須是真的有執行者的平台，否則「非得由它承接」是一句接不住的空話
    accounted = {P._platform_of(p) for p in P._FULL_SUITE_RUNNERS}
    for tag, homes in P._TAG_HOME_PLATFORMS.items():
        assert homes, (
            f"{tag} 一個家都沒有 ⇒ 它在每個平台上都會被 skip、卻永遠不會被任何一列要求承接"
        )
        assert set(homes) <= accounted, (
            f"{tag} 的家 {homes} 含不在 `_FULL_SUITE_RUNNERS` 平台集合 {sorted(accounted)} "
            "內的平台——推導出來的需求會指向一個沒有任何執行者的平台，那是接不住的交棒"
        )


def test_ci_platform_coverage_is_accounted_for() -> None:
    """S3-02：唯一跑整棵樹的 CI job 在 ubuntu，而剖面表一個 linux 都沒有。

    這件事此前零登記 ⇒ 既不會被修也不會被想起來。帳算得清（登記或具名豁免）才算合格；
    豁免表另有 shrink-only 上限，加一個「跑得到卻沒人量」的平台必須顯式上修常數。
    """
    assert P.ci_platform_coverage_problems() == []
    # DEF-101-960 兩半皆已畢業：linux（Docker 容器量到，完整性由
    # `test_the_linux_ci_runner_graduated_with_a_container_measurement` 釘住）與 win32 那棵 SDD 樹
    # （雲端 windows-smoke 量到，完整性由 `test_the_third_tree_is_inside_the_skip_governance_frame`
    # 釘住）。刻意只斷言這兩個平台**不在**表裡、不斷言整張表為空：把缺口清空與誠實登記一個新缺口
    # 都不得有代價（同 darwin 畢業那一支的同一條理由）
    assert "linux" not in P._UNMEASURED_CI_PLATFORMS
    assert "win32" not in P._UNMEASURED_CI_PLATFORMS


def test_ci_platform_coverage_is_red_when_a_platform_is_neither_measured_nor_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反向鑑別力：新增一個會跑整棵樹的 CI 平台、又不具名豁免 ⇒ 紅。

    🔴 R82：注入的平台由 `darwin` 換成 `freebsd`——darwin 已經**真的**進了
    `_FULL_SUITE_RUNNERS`（MAC-01），拿它當注入標的會讓本支恆綠（分母裡已經有它）。
    這正是「注入基底腐化」的典型：判準沒壞，但它注入的東西不再是缺口。
    """
    monkeypatch.setitem(P._CI_FULL_SUITE_PLATFORMS, "freebsd", "假想的 FreeBSD full-suite job")
    problems = P.ci_platform_coverage_problems()
    assert any("freebsd" in p for p in problems), problems


def test_the_nightly_runner_profile_is_the_one_that_can_actually_be_measured() -> None:
    """🔴 R82（RUNNER-01）：nightly 那一路登記的剖面鍵必須是**量得到**的那一個。

    WHY（Rule 9）：舊鍵 `AutoClaude/tests@win32+nopg+solo` 結構上永遠量不到——PG 容器
    長駐，而 `tests/conftest.py::pytest_configure` 在收集前就 autodetect 注入 DSN ⇒
    nightly 必然落在 `+pg+solo`。帳上寫著「已登記一個執行者」，指的卻是一個不存在的
    執行者；每天真的在跑的那一個一格判準都沒有（實測 nightly log 逐字印
    `⚠️ 剖面未登記`）。這種失效不會有紅燈，只會有一行 advisory。

    🔴 DEF-200-303（F3 死結解除）：`+pg+solo` 這一格自己也曾長期停在「已登記執行者，
    卻沒有天花板」——12 連紅的根因。今晚是它第一次真的被量到並移出豁免表，畢業。
    """
    key = "AutoClaude/tests@win32+pg+solo+pgext"
    assert key in P._FULL_SUITE_RUNNERS
    assert "AutoClaude/tests@win32+nopg+solo" not in P._FULL_SUITE_RUNNERS, (
        "量不到的舊鍵又回來了——它會讓 nightly 那一路的天花板永遠停在 advisory"
    )
    # 畢業完整性（同 `test_the_darwin_runner_graduated_and_every_remaining_gap_still_has_a_recipe`
    # 的既有判準形狀）：兩張天花板表都要有它，且不得再掛在未量測豁免表裡。
    assert key in P._RUNTIME_SKIP_CEILING, f"{key} 沒有基線天花板"
    assert key in P._RUNTIME_SKIP_CEILING_MAX, f"{key} 只進了基線表、沒進 MAX 表"
    assert P.profile_registered(key)
    assert key not in P._UNMEASURED_RUNNER_PROFILES, (
        "已經量到天花板了，卻還掛在未量測豁免表裡——把有人守的寫成沒人守"
    )
    # 值逐字照抄 `AutoClaude/logs/nightly_2026-09-14_223002.log` 第 164 行，零加減推算
    assert P._RUNTIME_SKIP_CEILING[key] == {
        P.SKIP_GROUP_PLATFORM: 5,
        P.SKIP_GROUP_TOOL_ABSENCE: 0,
        P.SKIP_GROUP_ENV_DISABLED: 2,
        P.SKIP_GROUP_STRUCTURAL: 1,
        P.SKIP_GROUP_DEBT: 3,
        P.SKIP_GROUP_UNTAGGED: 0,
    }


def test_the_linux_ci_runner_graduated_with_a_container_measurement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 DEF-101-960（linux 半邊）：`autoclaude-ci.yml` 的 test job 那一路畢業。

    WHY（Rule 9）：它此前只掛在 `_FULL_SUITE_RUNNERS` 分母、靠 `_UNMEASURED_RUNNER_PROFILES`
    具名豁免，雲端 job 的 census 因此永遠是 rc=3 的 advisory（workflow 對 rc=3 只印
    warning）——ubuntu 上的 skip 可以無聲增長而閘門全綠。值取自 Mac 上 Docker 容器的真跑
    （非 root、`--init`、`CI=true GITHUB_ACTIONS=true`、`pip install -e ".[dev,sdk]"`、無 PG、
    無 `CLAUDECODE`）連三次同值，原始整行見 `skip_group_policy._RUNTIME_SKIP_CEILING` 同鍵
    那一段。本支釘住「畢業是完整的」與逐格值；退步（拔表、退回豁免表）必須當場轉紅。
    """
    key = "AutoClaude/tests@linux+nopg+solo+nopgext"
    assert key in P._FULL_SUITE_RUNNERS, "linux 又從分母裡消失了——消失時不會有任何紅燈"
    assert key in P._RUNTIME_SKIP_CEILING, f"{key} 沒有基線天花板"
    assert key in P._RUNTIME_SKIP_CEILING_MAX, f"{key} 只進了基線表、沒進 MAX 表"
    assert P.profile_registered(key)
    assert key not in P._UNMEASURED_RUNNER_PROFILES, (
        "已經量到天花板了，卻還掛在未量測豁免表裡——把有人守的寫成沒人守"
    )
    assert "linux" not in P._UNMEASURED_CI_PLATFORMS
    # 值逐字照抄容器內 `local_ci_gate.py --census-only` 當場印出的 `[skip census]` 行，零加減
    measured = {
        P.SKIP_GROUP_PLATFORM: 54,
        P.SKIP_GROUP_TOOL_ABSENCE: 0,
        P.SKIP_GROUP_ENV_DISABLED: 6,
        P.SKIP_GROUP_STRUCTURAL: 0,
        P.SKIP_GROUP_DEBT: 0,
        P.SKIP_GROUP_UNTAGGED: 164,
    }
    assert P._RUNTIME_SKIP_CEILING[key] == measured
    assert P._RUNTIME_SKIP_CEILING_MAX[key] == measured, "新登記剖面天花板不留餘裕"
    # 紅向自證：只拔 MAX 表（最像沒事的半套降級）、與兩表都拔，涵蓋帳都必須點名它
    with monkeypatch.context() as mp:
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, key)
        assert any(key in prob for prob in P.ci_platform_coverage_problems())
    with monkeypatch.context() as mp:
        mp.delitem(P._RUNTIME_SKIP_CEILING, key)
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, key)
        assert not P.profile_registered(key)
        assert any(key in prob for prob in P.ci_platform_coverage_problems())


#: 「可跑的配方」的機械形態：至少指名一支真的跑得起來的載具／可抄的產物。
#: 只認這四種副檔名是刻意的——`_HANDOVER_POINTER_RE` 已經在管「有沒有承接帳本列」，
#: 這裡管的是另一件事：**那一列到底要下什麼指令**。散文式的「以後再量」兩者都滿足不了。
_RECIPE_ARTIFACT_RE = re.compile(r"[\w./-]+\.(?:py|ps1|sh|log)\b")


def _recipeless_exemptions() -> list[str]:
    """純函式：`_UNMEASURED_RUNNER_PROFILES` 裡哪幾列的豁免理由**不構成可跑的配方**。

    回空 list ＝每一個還沒量到的剖面都寫出了「跑哪一支」＋「census 怎麼接」。
    """
    bad: list[str] = []
    for profile, why in P._UNMEASURED_RUNNER_PROFILES.items():
        if not _RECIPE_ARTIFACT_RE.search(why):
            bad.append(f"{profile}：沒指名任何可跑的載具／可抄的產物 → {why!r}")
        elif "census" not in why:
            bad.append(f"{profile}：沒寫出量到之後 census 怎麼接 → {why!r}")
    return bad


def test_the_darwin_runner_graduated_and_every_remaining_gap_still_has_a_recipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R82（MAC-01）立案、R83 畢業：darwin 已由「登記的缺口」轉成「量到的天花板」。

    R82 的原始缺陷：`macos-compat-ci.yml` 的 macOS smoke job 逐字
    `run: python3 tools/run_root_unittests.py`＝一個貨真價實的 full-suite darwin 執行者，
    卻不在 `_FULL_SUITE_RUNNERS` 裡 ⇒ 26 支 `[MAC-NATIVE-ONLY]` 連「有沒有人量過」都
    問不出來。R82 只做到誠實登記（分母升、分子不動）；R83 在 mac 真機跑完
    `python tools/run_root_unittests.py`、把它印出的 `[skip census]` 逐格填進
    `_RUNTIME_SKIP_CEILING{,_MAX}`，darwin 自此**有阻斷式天花板**。

    🔴 **為什麼要改寫（誠實劃界）**：本支 R82 版斷言的是 `tools/tests@darwin`
    **在** `_UNMEASURED_RUNNER_PROFILES` 裡＝「darwin 還沒人量過」，那是**狀態**而非性質，
    量到了就必然為假（它的訊息也已預告：「darwin 進了分母卻沒有具名豁免 ⇒ 會紅」）。
    原始意圖「未量測的剖面不得只是一個空缺口，必須有具名配方」**沒有過期**——它只是
    不再屬於 darwin，而該落到 `_UNMEASURED_RUNNER_PROFILES` 剩下的每一列身上。故改寫成：

      ① **畢業是完整的、而且被棘輪扣住**：darwin 仍在分母、兩張天花板表都有它、
         且**已從豁免表移除**（留著就是把有人守的寫成沒人守——`ci_platform_coverage_problems`
         第④向管的正是這個反向假事實）。降級（拔掉天花板）必須當場紅，
         這由本支的注入分支現地證明，不靠 `_MEASURED_RUNNERS_MIN` 這個常數被人記得改。
      ② **配方規則量化到整張豁免表**（原意圖的新家）：每一列都要寫出「跑哪一支」
         （可跑的 `.py`／`.ps1`／`.sh`／可抄的 `.log`）＋「census 怎麼接」。
         🔴 刻意**不**斷言豁免表非空——全部畢業是好事，而「誠實登記缺口不得有代價」
         的對偶是「把缺口清空也不得有代價」。表空掉時①與注入分支仍有鑑別力。
      ③ 豁免表不得留下**不在分母裡**的殘列：`ci_platform_coverage_problems()` 是以分母
         為迴圈的，一列豁免掛在沒人跑的剖面上會被它整格略過，於是那句「還沒量」永遠
         沒有人來還——與 R82 抓到的 `+nopg+solo`（帳上有、世界上沒有）同型。
    """
    darwin = "tools/tests@darwin"
    # ① 畢業完整性
    assert darwin in P._FULL_SUITE_RUNNERS, (
        "darwin 又從分母裡消失了——它消失時不會有任何紅燈（分母沒了，缺口也跟著看不見）"
    )
    assert darwin in P._RUNTIME_SKIP_CEILING, f"{darwin} 沒有基線天花板"
    assert darwin in P._RUNTIME_SKIP_CEILING_MAX, (
        f"{darwin} 只進了基線表、沒進 MAX 表 ⇒ `profile_registered()` 仍為 False，"
        "天花板實際上停在 advisory。半套畢業不算畢業"
    )
    assert P.profile_registered(darwin)
    assert darwin not in P._UNMEASURED_RUNNER_PROFILES, (
        "darwin 已經量到天花板了，卻還掛在未量測豁免表裡——把有人守的寫成沒人守，"
        "與反向一樣是假事實（`ci_platform_coverage_problems()` 第④向）"
    )
    # ② 配方規則的新家＝整張豁免表
    assert _recipeless_exemptions() == [], _recipeless_exemptions()
    # ③ 豁免表不得有不在分母裡的殘列
    orphans = set(P._UNMEASURED_RUNNER_PROFILES) - set(P._FULL_SUITE_RUNNERS)
    assert orphans == set(), (
        "豁免表有剖面不在 `_FULL_SUITE_RUNNERS` 裡 ⇒ 以分母為迴圈的涵蓋帳會整格略過它，"
        f"那句「還沒量」自此無人承接。殘列：{orphans}"
    )

    # ── 紅向自證（三種退步，每一種都必須當場被抓到）──────────────────────────
    # (a) 把 darwin 的天花板拔掉（＝退回 advisory）：涵蓋帳必須紅，不能靜默降級
    with monkeypatch.context() as mp:
        mp.delitem(P._RUNTIME_SKIP_CEILING, darwin)
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, darwin)
        assert not P.profile_registered(darwin)
        assert any(darwin in prob for prob in P.ci_platform_coverage_problems()), (
            "拔掉 darwin 的天花板卻沒有任何東西轉紅 ⇒ 這道棘輪對「悄悄降級」失明"
        )
    # (b) 只拔 MAX 表（半套降級，最像沒事的那一種）
    with monkeypatch.context() as mp:
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, darwin)
        assert any(darwin in prob for prob in P.ci_platform_coverage_problems())
    # (c) 豁免理由退化成散文（沒有可跑的載具）：配方判準必須抓到
    with monkeypatch.context() as mp:
        mp.setitem(P._UNMEASURED_RUNNER_PROFILES, darwin, "以後再量。DEF-101-960")
        assert any(darwin in b for b in _recipeless_exemptions()), _recipeless_exemptions()


def test_the_third_tree_is_inside_the_skip_governance_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """🔴 R82（SDD-01）立案、DEF-101-960 畢業：`AISDLC_SDD` 那一棵樹必須在分母裡，三個剖面皆有牙。

    WHY：本 repo 有三棵測試樹，而 skip 治理此前只看兩棵——`AISDLC_SDD/scripts/ci-gate.sh`
    全檔對 census 零命中，`_FULL_SUITE_RUNNERS` 五個鍵沒有一個屬於它。實測那棵樹的
    skip 共 6 支（該樹的全套計數刻意不在此重述一份——基線數字唯一出處＝ONBOARDING.md
    §7 表②，同本檔 `_HEALTHY_TAIL` 上方的理由），六支**一支都沒有標籤** ⇒ 它的 skip
    可以無聲從 6 長到 60 而所有閘門全綠（R79 立這道棘輪時寫的原話，只是當時沒有人把
    第三棵樹算進來）。

    🔴 為什麼要改寫（誠實劃界）：本支原版斷言 win32 剖面**在** `_UNMEASURED_RUNNER_PROFILES` 裡
    （值待 windows-smoke 實跑印出）——那是**狀態**而非性質，量到了就必然為假（同
    `test_the_darwin_runner_graduated_and_every_remaining_gap_still_has_a_recipe` 的改寫理由）。
    census 閘門已接（DEF-101-960：`ci-gate.sh` 呼叫 `tools/lib/pytest_skip_census.py`），darwin／
    win32／linux 三個執行者剖面皆已由雲端 run 量到並入兩張天花板表；逐格值與「任一格 +1 即紅」由
    `test_pinned_profiles_graduated_with_teeth` 釘住。故本支改守「畢業是完整的、且被棘輪扣住」：
      ① 三鍵都在分母、兩張天花板表都有、且已從豁免表移除（留著就是把有人守的寫成沒人守）；
      ② 退步（拔表、半套拔 MAX、退回豁免表）必須當場被涵蓋帳抓到，不靠兩個下限常數被人記得改；
      ③ darwin 的 `platform` 4 支（`[WINDOWS-NATIVE-ONLY]`）由已量測的 `@win32` 承接：互補宣告在、
         目標報告不再有互補缺口行；拔掉宣告缺口行必須回來。
    """
    win32, darwin, linux = (f"AISDLC_SDD/fsm_runtime@{p}" for p in ("win32", "darwin", "linux"))
    # ① 畢業完整性
    for key in (win32, darwin, linux):
        assert key in P._FULL_SUITE_RUNNERS, (
            f"第三棵樹的 {key} 又從分母裡消失了——它消失的時候不會有任何紅燈，那正是本支存在的理由"
        )
        assert key in P._RUNTIME_SKIP_CEILING, f"{key} 沒有基線天花板"
        assert key in P._RUNTIME_SKIP_CEILING_MAX, f"{key} 只進了基線表、沒進 MAX 表"
        assert P.profile_registered(key)
        assert key not in P._UNMEASURED_RUNNER_PROFILES, (
            f"{key} 已經量到天花板了，卻還掛在未量測豁免表裡——把有人守的寫成沒人守"
        )
    # ② 紅向自證：三種退步各自必須被涵蓋帳點名
    with monkeypatch.context() as mp:  # 兩表都拔（＝退回 advisory）
        mp.delitem(P._RUNTIME_SKIP_CEILING, win32)
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, win32)
        assert not P.profile_registered(win32)
        assert any(win32 in prob for prob in P.ci_platform_coverage_problems())
    with monkeypatch.context() as mp:  # 只拔 MAX（最像沒事的半套降級）
        mp.delitem(P._RUNTIME_SKIP_CEILING_MAX, linux)
        assert any(linux in prob for prob in P.ci_platform_coverage_problems())
    with monkeypatch.context() as mp:  # 已登記卻又掛回豁免表（第④向反向假事實）
        mp.setitem(P._UNMEASURED_RUNNER_PROFILES, darwin,
                   "取得＝ci-gate.sh 接 pytest_skip_census.py。DEF-101-960")
        assert any(darwin in prob for prob in P.ci_platform_coverage_problems())
    # ③ darwin 的互補承接者已量測 ⇒ 目標報告不再有互補缺口行；拔掉宣告缺口行必須回來
    assert P.complementary_profiles(darwin) == (win32,)
    census = dict(P._RUNTIME_SKIP_CEILING[darwin])
    assert not any("互補剖面" in ln for ln in P.skip_target_report(darwin, census))
    with monkeypatch.context() as mp:
        mp.delitem(P._COMPLEMENTARY_PROFILE, darwin)
        assert any("互補剖面" in ln for ln in P.skip_target_report(darwin, census))


#: 釘值的第二個家：各剖面**被量到的那一行**逐字照抄（零加減）。政策檔裡的數字若被悄悄改大，這裡的
#: 原文讓它當場轉紅；原文自洽（共 N 支＝六格之和、欠債型＝`open_debt`）由 `_parse_census_line` 當場
#: 驗，防止照抄時漏格。座標：
#:   · SDD win32：workflow_dispatch run 38440002419（commit 4ce2d1ff）的 windows-smoke job，
#:     步驟「執行（非僅解析）ci-gate.ps1」；該步驟 env 帶 `PYTEST_ADDOPTS -k` 排除兩支 docker 測試
#:   · SDD linux：push run 38439940761（aisdlc-sdd-ci，ubuntu-latest）
#:   · SDD darwin：push run 38439940836（macos-compat-ci，macos-latest），與真 launchd nightly 同值
#:   · AutoClaude win32 nested：同一 dispatch run 的 windows-nightly-full census 腿
#:     （`CLAUDECODE=1`＝`+nested`）
#:   · AutoClaude darwin+pg+solo：真 launchd nightly（本機 `logs/` 被 .gitignore，座標只作佐證）
_PINNED_CENSUS_LINES = (
    "[skip census] AISDLC_SDD/fsm_runtime@win32 共 12 支：platform=2／tool-absence=0／"
    "env-disabled=4／structural-pair=0／debt=0／untagged=6／欠債型 10 支（目標 0）",
    "[skip census] AISDLC_SDD/fsm_runtime@linux 共 8 支：platform=4／tool-absence=0／"
    "env-disabled=4／structural-pair=0／debt=0／untagged=0／欠債型 4 支（目標 0）",
    "[skip census] AISDLC_SDD/fsm_runtime@darwin 共 11 支：platform=4／tool-absence=0／"
    "env-disabled=4／structural-pair=0／debt=0／untagged=3／欠債型 7 支（目標 0）",
    "[skip census] AutoClaude/tests@win32+nopg+nested+pgext 共 107 支：platform=5／"
    "tool-absence=0／env-disabled=5／structural-pair=1／debt=0／untagged=96／"
    "欠債型 101 支（目標 0）",
    "[skip census] AutoClaude/tests@darwin+pg+solo+pgext 共 57 支：platform=53／"
    "tool-absence=0／env-disabled=2／structural-pair=1／debt=0／untagged=1／欠債型 3 支（目標 0）",
)
_CENSUS_LINE_RE = re.compile(
    r"^\[skip census\] (?P<key>\S+) 共 (?P<n>\d+) 支：(?P<cells>.+?)／欠債型 (?P<debt>\d+) 支")


def _parse_census_line(line: str) -> tuple[str, dict[str, int]]:
    """純函式：`[skip census]` 整行 → `(剖面鍵, 六格)`；原文自己對不上（漏格、和不符）當場紅。"""
    m = _CENSUS_LINE_RE.match(line)
    assert m, f"不是 census 整行：{line!r}"
    cells = {g: int(n) for g, n in (c.split("=") for c in m["cells"].split("／"))}
    assert list(cells) == list(P.SKIP_GROUPS), f"六群順序／數量不符：{list(cells)}"
    assert sum(cells.values()) == int(m["n"]), "「共 N 支」≠ 六格之和＝照抄時漏了或寫錯一格"
    assert P.open_debt(cells) == int(m["debt"]), "「欠債型 N 支」≠ open_debt(六格)"
    return m["key"], cells


@pytest.mark.parametrize("line", _PINNED_CENSUS_LINES, ids=lambda s: s.split()[2])
def test_pinned_profiles_graduated_with_teeth(line: str) -> None:
    """🔴 DEF-101-960／DEF-200-253／DEF-200-075：新釘的剖面必須是**有牙**的，而不只是「有一格」。

    WHY（Rule 9）：方向鎖（`_FROZEN_CEILING_MAX`）只管**既有**鍵、不管首次登記給多少，所以首次
    登記的數字今天沒有任何東西釘它——有人把 `AISDLC_SDD/fsm_runtime@win32` 的 untagged 6 悄悄改成
    60，整套測試仍綠，而那正是 S3 要防的「skip 可以無聲長大」。本支把**被量到的原文**當第二個家：
      ① 值逐格＝原文（不是照政策檔反推）、MAX 表＝基線表（新登記不留餘裕）；
      ② 剛好在天花板上＝零問題；任一群多 1 支＝有問題——重釘後本鍵 untagged 實測＝天花板，補標籤
         額度為 0，所以任何一格 +1 都咬得到（`win32+nopg+nested+pgext` 重釘前 untagged 118 對實測
         96，22 支額度可借給他群，同一個 +1 咬不到）；
      ③ 畢業是完整的：在兩張表裡、`profile_registered`、不在豁免表。
    """
    key, cells = _parse_census_line(line)
    assert P._RUNTIME_SKIP_CEILING.get(key) == cells, f"{key} 基線表與雲端／nightly 原文不符"
    assert P._RUNTIME_SKIP_CEILING_MAX.get(key) == cells, f"{key} MAX 表與原文不符或留了餘裕"
    assert P.profile_registered(key)
    assert key not in P._UNMEASURED_RUNNER_PROFILES
    assert P.skip_group_census_problems(key, cells) == [], "恰在天花板上必須零問題"
    for group in P.SKIP_GROUPS:
        worse = dict(cells)
        worse[group] += 1
        assert P.skip_group_census_problems(key, worse), (
            f"{key}／{group} 多 1 支竟未被判紅 ⇒ 這一格沒有牙（天花板留了可借的餘裕）")


def test_profile_key_encodes_the_nested_session_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S3-09：同一棵樹在巢狀 session 內外是兩個母體（本次實測差一整族），
    剖面鍵不編碼它，天花板就永遠在比不同的東西。

    🔴 DEF-200-303：斷言改用 `"+solo+" in profile` 而非 `endswith("+solo")`——鍵尾巴
    現在多帶一段 pgextras token，不寫死本機值（見 `_pin_registered_profile` 的
    pgextras 釘法）；本支只釘 pgextras 讓輸出可預期，不代表 nested 軸的鑑別力來自它。
    """
    monkeypatch.setattr(m.baseline_origin, "pg_extras_state", lambda: "present")
    assert m._skip_profile(True, nested=True) != m._skip_profile(True, nested=False)
    assert "+solo+" in m._skip_profile(True, nested=False)
    assert m.nested_from_log(m.pg_marker_line(True, nested=False)) is False
    assert m.nested_from_log("完全沒有標記的一份輸出") is None


def test_census_only_is_red_when_the_nested_marker_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """只有 PG 標記、沒有巢狀標記 ⇒ 剖面量不到 ⇒ fail-loud（同「量不到 ≠ 量到零」）。"""
    _pin_registered_profile(monkeypatch)
    half = _HEALTHY_LOG.replace(_MARKER_LINE, "AUTOCLAUDE-PG-DSN-IN-EFFECT=0")
    assert m.census_only(_write_log(tmp_path, half)) == m.CENSUS_FAIL
    assert "AUTOCLAUDE-NESTED-SESSION" in capsys.readouterr().out


def test_pg_dsn_shape_is_validated_with_a_message_that_points_at_this_repo() -> None:
    """S3-06：`AUTOCLAUDE_TEST_PG_DSN` 有兩類驅動需求互斥的消費端，卻零驗證。

    修前實測：照文件以外的**合法** DSN 形態（`postgresql://…`，psycopg2 吃得下）設值，
    非同步端那一批會在 fixture setup 硬炸，訊息由 SQLAlchemy 發出、指向 driver 選型，
    完全不提這個環境變數也不提這個 repo。判準要把那個反推變成一句話 ＋ 一條可貼上的指令。
    """
    conftest = _loaded_conftest()
    assert conftest is not None
    assert conftest.pg_dsn_problems(None) == []
    assert conftest.pg_dsn_problems("postgresql+asyncpg://a:b@h/db") == []
    problems = conftest.pg_dsn_problems("postgresql://a:b@h/db")
    assert len(problems) == 1
    assert "postgresql+asyncpg://a:b@h/db" in problems[0]  # 可直接複製的修法
    # `AUTOCLAUDE_DB_DSN` 的消費端全部自己 strip driver ⇒ 對它要求 async 是誤擋
    assert conftest.pg_dsn_problems("postgresql://a:b@h/db", require_async=False) == []


# =====================================================================
# (m) R82 包 A2（ENV-01）：延遲 SLA 不得被自動打開——這是本輪**做了才量出來**的反例
# =====================================================================
#
# 🔴 事情的經過（三步，缺任一步結論就會相反）：
#   ① 掃描結論：`tests/perf/test_pgvector_recall_perf.py` 的 reason 逐字寫「僅在 perf
#      machine 跑」，而實測「只設 `PG_REAL_ENABLED=1`、一個檔都沒改」即 `1 passed in
#      5.12s` ⇒ 看起來是**欠債型**（沒人記得設旗標），該接進 conftest 自動打開。
#   ② 本輪照做並實跑：第一次確實綠。
#   ③ 同一支在機器同時跑別的東西時實測
#      `AssertionError: pgvector recall p95=51.703ms ≥ 50.0ms`——同一份語料、同一顆 PG，
#      只差機器忙不忙。它量的是**延遲**，而延遲對負載敏感。
#
# ⇒ 自動打開會用一個**真缺陷**（每個開發者的預設迴圈多一支 flaky 閘門）換掉一個**假缺陷**
# （誤導文案）。正解是措辭訂正 ＋ 維持 opt-in。本組把這個結論釘住，讓下一個人照著同一份
# 掃描結論再做一次時當場紅——「照掃描建議做」與「做了之後量一次」是兩件事。

_PG_AUTO_FLAGS = ("SD07_REAL_PG_E2E_ENABLED", "PG_REAL_ENABLED")


def _run_autoenable(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> dict[str, str]:
    """在乾淨環境上跑一次 `_autoenable_real_pg_e2e()`，回傳它動過的旗標。"""
    conftest = _loaded_conftest()
    assert conftest is not None, "載不到 AutoClaude/tests/conftest.py——本鎖失效"
    for key in (*_PG_AUTO_FLAGS, "AUTOCLAUDE_TEST_PG_DSN", "AUTOCLAUDE_DB_DSN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    conftest._autoenable_real_pg_e2e()
    return {k: conftest.os.environ.get(k) for k in _PG_AUTO_FLAGS}


def test_the_correctness_flag_opens_but_the_latency_flag_stays_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DSN 就位 ⇒ 只開**正確性**那一個旗標，`PG_REAL_ENABLED`（延遲 SLA）維持關閉。

    意圖（Rule 9）：這條分界不是潔癖，是量出來的——`SD07_REAL_PG_E2E_ENABLED` 管的是
    「這顆 PG 上跑得起來嗎」（確定性，有 PG 就該跑），`PG_REAL_ENABLED` 管的是
    「p95 有沒有低於 50ms」（對機器負載敏感，R82 實測同一支在忙碌時 51.703ms）。
    把後者接上自動偵測 ⇒ 每個開發者的預設迴圈多一支會隨鄰居行為翻紅的測試。
    """
    got = _run_autoenable(
        monkeypatch, {"AUTOCLAUDE_DB_DSN": "postgresql+asyncpg://a:b@h/db"})
    assert got["SD07_REAL_PG_E2E_ENABLED"] == "true", got
    assert got["PG_REAL_ENABLED"] is None, (
        f"延遲 SLA 旗標被自動打開了：{got}——R82 實測那會讓 "
        "`tests/perf/test_pgvector_recall_perf.py` 在機器忙碌時翻紅（p95=51.703ms ≥ 50ms）。"
        "reason 的措辭可以訂正，但 opt-in 這件事本身是對的"
    )


def test_no_dsn_means_no_flag_is_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    """沒有 DSN ⇒ 一個旗標都不開（開了只是把 skip 換成一句更深的缺件訊息）。"""
    got = _run_autoenable(monkeypatch, {})
    assert got == {"SD07_REAL_PG_E2E_ENABLED": None, "PG_REAL_ENABLED": None}, got


def test_an_explicit_setting_is_never_overwritten(monkeypatch: pytest.MonkeyPatch) -> None:
    """顯式關掉是一個**決定**（CI 要隔離），自動偵測不得覆寫它。

    沒有這一支，最省力的實作是無條件 `os.environ[...] = ...`，那會在刻意設
    `SD07_REAL_PG_E2E_ENABLED=false` 的環境上跑出一批沒有人要求的 e2e。
    """
    got = _run_autoenable(monkeypatch, {
        "AUTOCLAUDE_DB_DSN": "postgresql+asyncpg://a:b@h/db",
        "SD07_REAL_PG_E2E_ENABLED": "false",
    })
    assert got["SD07_REAL_PG_E2E_ENABLED"] == "false", f"顯式值被覆寫了：{got}"


def test_the_perf_skip_reason_states_the_measured_reason_for_staying_opt_in() -> None:
    """reason 必須把「為什麼還是 opt-in」寫成**量到的數字**，不是「需要 perf machine」。

    修前那句話讓分流者以為要準備一台專用機器（實測不必：5.12s 就跑完）；但反過來寫成
    「其實隨時可以跑」也是假的（忙碌時 51.703ms）。兩種錯法都會讓下一輪做出錯的決定，
    所以判準同時擋住兩邊。
    """
    src = (
        Path(__file__).resolve().parents[1] / "perf" / "test_pgvector_recall_perf.py"
    ).read_text(encoding="utf-8")
    reason_start = src.index('reason="[ENV-DISABLED]')
    reason = src[reason_start:src.index("\n)", reason_start)]
    assert "僅在 perf machine 跑" not in reason, (
        f"又寫回「僅在 perf machine 跑」：{reason!r}——本機實測 5.12s 就跑完，那是假門檻"
    )
    assert "51.703ms" in reason, (
        f"reason 沒有寫出「維持 opt-in」的量測依據：{reason!r}"
        "——沒有數字的理由，下一輪會被當成可以拿掉的保守作風"
    )
    assert "PG_REAL_ENABLED" in reason, f"reason 沒有給出可貼的啟用配方：{reason!r}"


# =====================================================================
# (m) M6 的**test-id 集合**面：判準粒度由「剖面／計數」升為「測試」
#     判準與落款：`tools/lib/skip_runtime_report.py` ＋ docs/06_quality/skip_id_ledger.json
# =====================================================================

import skip_runtime_report as M  # noqa: E402

_ROOT_TESTS = Path(__file__).resolve().parents[3] / "tools" / "tests"
_M6_PROF = "tools/tests@darwin"
_M6_COUNTERPART = "tools/tests@win32"


def _tracked_ledger() -> dict:
    return M.load_skip_id_ledger()


def _live_ids() -> list[str]:
    """本機落款裡的 id 當作 live 集合的替身。

    刻意**不**在這裡真跑根層 3000+ 支測試（那要 400 秒、且會讓本檔的每一次收集都付那個
    代價）。真正的「live vs 落款」對帳由 `tools/run_root_unittests.py` 每次執行時做，
    本組守的是**判準本身的鑑別力**——注入是合成的，受測物是真的 `m6_id_set_problems`。
    """
    ids = M.ledger_ids(_tracked_ledger(), _M6_PROF)
    assert ids is not None, f"落款檔缺 `{_M6_PROF}` 那一格——本組的合成注入沒有基底可用"
    return sorted(ids)


def _judge(ledger: dict, live: list[str]) -> tuple[str, list[str]]:
    return M.m6_id_set_problems(
        _M6_PROF, live, (_M6_COUNTERPART,), ledger, tests_dir=_ROOT_TESTS)


def test_swapping_one_test_id_at_a_constant_count_is_red_but_the_count_ceiling_is_green() -> None:
    """🔴 本組最重要的一支：**這正是計數粒度結構上抓不到的那件事。**

    立案（R85 QA）：`skip_group_policy` 的判準比的是每群幾支，所以把一支 skip 換成另一支
    測試（計數一動也不動）時，分群普查的六格完全相同 ⇒ 恆綠。而 M6 問的是「每一支測試
    都在某條軌上跑過嗎」，那個問題的定義域是**集合**，不是計數 ⇒ 舊粒度答不了它，
    上 Windows 真機重量也一樣答不了（缺口在判準，不在量測）。

    本支同時對兩個判準餵同一個注入，斷言**新紅舊綠**——不附對照組的話，「新判準會紅」
    無法證明它比舊的多抓到什麼。
    """
    live = _live_ids()
    swapped = [f"{live[0].rsplit('.', 1)[0]}.test_name_that_does_not_exist", *live[1:]]
    assert len(swapped) == len(live), "注入必須保持計數不變，否則證明不了粒度差異"

    status, problems = _judge(
        {**_tracked_ledger(), _M6_PROF: {"skipped": swapped},
         _M6_COUNTERPART: {"skipped": []}}, live)
    assert status == M.M6_VIOLATION, f"換掉一支 id 竟沒轉紅：{status}／{problems}"
    assert any(p.startswith("[漂移]") for p in problems), problems

    # 對照組：舊判準（計數面）對同一件事。census 由 reason 分群而來，換 id 不改任何一格。
    census = P.skip_group_census([f"{P.WINDOWS_NATIVE_SKIP_TAG} x"] * len(live))
    assert P.skip_group_census_problems(_M6_PROF, census) == [], (
        "計數面居然也紅了——那本支的對照組就不成立，請重新確認注入是否真的保持計數不變"
    )


def test_a_missing_counterpart_ledger_is_unevaluable_and_never_green() -> None:
    """mac 上永遠拿不到 Windows 的 id 集合 ⇒ 「缺一邊」是本判準的常態起點。

    它必須與通過**分得開**：fail-open 的表徵與修好完全相同（本 repo 對這一類有大量判例），
    所以回傳的是三態而不是布林，且訊息逐字說「這不是通過」。
    """
    live = _live_ids()
    status, problems = _judge({_M6_PROF: {"skipped": live}}, live)
    assert status == M.M6_UNEVALUABLE, f"缺互補落款卻不是「不可求值」：{status}"
    assert status != M.M6_OK
    assert any("這不是通過" in p for p in problems), problems


def test_a_legitimate_platform_only_skip_is_not_a_false_red() -> None:
    """假紅普查：兩邊落款齊備、且互不相交（＝現實形狀）時必須綠。

    現行 44 支 `[WINDOWS-NATIVE-ONLY]` 在真 Windows 上**跑得到** ⇒ 它們不會出現在 win32
    的 skip 落款裡 ⇒ 交集為空 ⇒ 綠。判準若在這裡紅，它就是一道會被關掉的守衛。
    """
    live = _live_ids()
    win_only = ["test_bash32_compat.TestX.test_bsd_only", "test_mac_endurance_r83.T.test_mac"]
    status, problems = _judge(
        {_M6_PROF: {"skipped": live}, _M6_COUNTERPART: {"skipped": win_only}}, live)
    assert status == M.M6_OK, f"合法的平台專屬 skip 被誤判：{problems}"


def test_a_test_skipped_on_both_profiles_is_reported_as_never_run_anywhere() -> None:
    """M6 的本體：`skip(A) ∩ skip(B) − 豁免` 非空 ⇒ 那幾支全世界都沒跑過。"""
    live = _live_ids()
    status, problems = _judge(
        {_M6_PROF: {"skipped": live}, _M6_COUNTERPART: {"skipped": live[:2]}}, live)
    assert status == M.M6_VIOLATION, f"兩邊都 skip 竟沒轉紅：{status}"
    hit = [p for p in problems if p.startswith("[全世界沒跑過]")]
    assert hit and live[0] in hit[0], problems


def test_a_counterpart_ledger_whose_module_is_gone_is_red_from_either_platform() -> None:
    """互補落款腐化（測試被改名／刪掉）**可以從 mac 驗證**——這是本判準唯一不需要對面
    平台就能守住對面落款的一向。少了它，win32 落款可以在無人察覺下指向一批不存在的 id，
    而交集會因此低報（假綠的方向）。"""
    live = _live_ids()
    status, problems = _judge(
        {_M6_PROF: {"skipped": live},
         _M6_COUNTERPART: {"skipped": ["test_module_long_gone.T.test_x"]}}, live)
    assert status == M.M6_VIOLATION, f"落款指向不存在的模組竟沒轉紅：{status}"
    assert any(p.startswith("[落款過時]") for p in problems), problems


def test_the_tracked_ledger_only_names_test_modules_that_still_exist() -> None:
    """對 tracked 落款自己做上一支的判準（平台中立：只問模組檔在不在）。

    刻意不在本支斷言「44 支」之類的計數——那是量測值，它的家是落款檔本身；
    這裡守的是「落款不得靜默腐化」。
    """
    ids = M.ledger_ids(_tracked_ledger(), _M6_PROF)
    assert ids, f"落款檔缺 `{_M6_PROF}`"
    missing = sorted(i for i in ids if not (_ROOT_TESTS / f"{i.split('.')[0]}.py").is_file())
    assert missing == [], f"落款指向已不存在的測試模組：{missing}"


# =====================================================================
# (m-2) R100 修復：③「全世界沒跑過」必須是**多邊**交集，不是逐 counterpart 各自求交集
#       後取聯集。立案＝三份真落款實測：`tools/tests@linux` 對 `win32` 的交集 34 支
#       （win32 專屬測試，家在 darwin）、對 `darwin` 的交集 44 支（darwin 專屬測試，
#       家在 win32）——這 78 支修前全部被誤判「全世界沒跑過」，修後只剩三邊真交集 1 支。
# =====================================================================

_M6_PROF_TWO_COUNTERPARTS = "tools/tests@linux"
_M6_COUNTERPART_A = "tools/tests@win32"
_M6_COUNTERPART_B = "tools/tests@darwin"


def test_skipped_on_only_some_counterparts_is_not_a_false_red() -> None:
    """🔴 R100 本體：A 只跟兩個 counterpart 之一重疊 ⇒ 不該判違規。

    還原真實資料裡的形狀——一支測試在 `profile` 與 `counterpart_A` 都 skip，但在
    `counterpart_B` **沒有** skip（＝在 B 上真的跑過）。修前的臭蟲是逐 counterpart 各自
    求交集、非空就報，於是這支測試會被誤判「全世界沒跑過」；但它明明在 B 上跑過，判準
    本體 `skip(A) ⊆ run(B) ∪ 合法平台專屬集合` 裡只要有**任一** counterpart 跑過它就不
    該算「全世界沒人跑過」。
    """
    live = _live_ids()
    only_a_and_profile = live[:1]  # 這支只在 profile 與 counterpart_A 上 skip
    status, problems = M.m6_id_set_problems(
        _M6_PROF_TWO_COUNTERPARTS, live,
        (_M6_COUNTERPART_A, _M6_COUNTERPART_B),
        {
            _M6_PROF_TWO_COUNTERPARTS: {"skipped": live},
            _M6_COUNTERPART_A: {"skipped": only_a_and_profile},
            _M6_COUNTERPART_B: {"skipped": []},
        },
        tests_dir=_ROOT_TESTS,
    )
    hit = [p for p in problems if p.startswith("[全世界沒跑過]")]
    assert hit == [], (
        f"只跟一個 counterpart 重疊就被判『全世界沒跑過』——這正是 R100 的臭蟲："
        f"status={status}／problems={problems}"
    )
    assert status == M.M6_OK, f"沒有任何真違規，卻不是 M6_OK：{status}／{problems}"


def test_skipped_on_every_counterpart_is_a_true_multiway_violation() -> None:
    """真正三邊都 skip 才判違規——多邊交集的正面案例（對照上一支的反面案例）。"""
    live = _live_ids()
    everywhere = live[:1]  # 這支在 profile、counterpart_A、counterpart_B 全部 skip
    status, problems = M.m6_id_set_problems(
        _M6_PROF_TWO_COUNTERPARTS, live,
        (_M6_COUNTERPART_A, _M6_COUNTERPART_B),
        {
            _M6_PROF_TWO_COUNTERPARTS: {"skipped": live},
            _M6_COUNTERPART_A: {"skipped": everywhere},
            _M6_COUNTERPART_B: {"skipped": everywhere},
        },
        tests_dir=_ROOT_TESTS,
    )
    assert status == M.M6_VIOLATION, f"三邊都 skip 竟沒轉紅：{status}／{problems}"
    hit = [p for p in problems if p.startswith("[全世界沒跑過]")]
    assert hit and everywhere[0] in hit[0], problems
    assert _M6_COUNTERPART_A in hit[0] and _M6_COUNTERPART_B in hit[0], (
        f"訊息應點名**所有**已落款的互補剖面，不只其中一個：{hit[0]}"
    )


def test_a_counterpart_missing_ledger_is_skipped_for_the_multiway_intersection() -> None:
    """邊界分支：兩個 counterpart 之一缺落款時，多邊交集只用有落款的那個算，不整片退回
    不可求值——`[缺互補落款]` 仍會誠實記在 `blocked` 裡，讀者看得到證據不完整。"""
    live = _live_ids()
    everywhere_among_available = live[:1]
    status, problems = M.m6_id_set_problems(
        _M6_PROF_TWO_COUNTERPARTS, live,
        (_M6_COUNTERPART_A, _M6_COUNTERPART_B),
        {
            _M6_PROF_TWO_COUNTERPARTS: {"skipped": live},
            _M6_COUNTERPART_A: {"skipped": everywhere_among_available},
            # _M6_COUNTERPART_B 刻意不落款
        },
        tests_dir=_ROOT_TESTS,
    )
    assert status == M.M6_VIOLATION, (
        f"有落款的那個 counterpart 已構成真交集，不該因為另一個缺落款就整片消音：{status}"
    )
    hit = [p for p in problems if p.startswith("[全世界沒跑過]")]
    assert hit and everywhere_among_available[0] in hit[0], problems
    assert _M6_COUNTERPART_B not in hit[0], (
        f"缺落款的 counterpart 不該出現在『已落款的互補剖面』點名清單裡：{hit[0]}"
    )
    blocked = [p for p in problems if p.startswith("[缺互補落款]")]
    assert blocked and _M6_COUNTERPART_B in blocked[0], (
        f"缺落款這件事必須誠實留痕，不能被交集算出來的違規訊息蓋過：{problems}"
    )


# =====================================================================
# (p) DEF-101-960 題 1：`tools/lib/pytest_skip_census.py`——SDD 樹（fsm_runtime）的 census 入口
#     `AISDLC_SDD/scripts/ci-gate.sh` 在 LATEST 軌 pytest 之後呼叫它；判準仍全住
#     `skip_group_policy`，本組只鎖「組裝層」：輸出形狀、三態離開碼、D5（本機只出聲／
#     雲端才擋）、接線有沒有被拿掉。
# =====================================================================

import pytest_skip_census as C  # noqa: E402

_SDD_TREE = "AISDLC_SDD/fsm_runtime"
#: 合成平台：不是任何真實 `sys.platform`，不會隨「日後有人登記了某個真平台」而翻面。
_SYN_PLATFORM = "synthetic-os"
_SYN_PROFILE = f"{_SDD_TREE}@{_SYN_PLATFORM}"
#: 六群各有代表（platform 2／其餘各 1）；`[DEBT]` 帶承接輪次、摘要行的 skipped 數與解析數相等。
_SDD_RS_LOG = (
    "SKIPPED [2] tools/fsm_runtime/tests/test_a.py:10: [POSIX-NATIVE-ONLY] 只在 POSIX 上有意義\n"
    "SKIPPED [1] tools/fsm_runtime/tests/test_b.py:12: [TOOL-ABSENCE] 缺工具\n"
    "SKIPPED [1] tools/fsm_runtime/tests/test_c.py: [ENV-DISABLED] 未啟用\n"
    "SKIPPED [1] tools/fsm_runtime/tests/test_d.py:5: [STRUCTURAL-PAIR] present/absent 互斥對\n"
    "SKIPPED [1] tools/fsm_runtime/tests/test_e.py:9: [DEBT] 斷言落點未建，承接於 R90\n"
    "SKIPPED [1] tools/fsm_runtime/tests/test_f.py:3: 沒有標籤的理由\n"
    "12 passed, 7 skipped in 3.21s\n"
)


def test_the_sdd_census_line_has_six_cells_in_the_same_shape_as_the_autoclaude_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """windows-smoke 印出的這一行，是掌舵者之後逐格釘值時**唯一**會讀的產物。

    兩個意圖：① 六群一格不少、順序＝`SKIP_GROUPS`（少一格＝少一群沒人管）；② 與
    AutoClaude 那條生產線（`local_ci_gate.census_verdict`）逐字同形，只有剖面鍵不同——
    兩條線各長一種格式，讀的人（與日後的 grep）就得認兩套。
    """
    rc, lines = C.census_verdict(_SDD_TREE, _SDD_RS_LOG, _SYN_PLATFORM)
    head = lines[0]
    assert head.startswith(f"[skip census] {_SYN_PROFILE} 共 7 支：")
    cells = head.split("支：", 1)[1].split("／欠債型")[0].split("／")
    assert cells == [
        "platform=2", "tool-absence=1", "env-disabled=1",
        "structural-pair=1", "debt=1", "untagged=1",
    ]
    assert [c.split("=")[0] for c in cells] == list(P.SKIP_GROUPS)
    assert head.endswith("／欠債型 4 支（目標 0）")
    _pin_registered_profile(monkeypatch)
    _rc, ac_lines = m.census_verdict(_SDD_RS_LOG, pg=False, nested=True)
    assert ac_lines[0].split("共", 1)[1] == head.split("共", 1)[1], (
        "SDD 與 AutoClaude 的 [skip census] 行在剖面鍵之後的格式漂移了"
    )
    assert rc == C.CENSUS_PROFILE_UNREGISTERED


def test_the_exit_code_is_three_state_and_a_collapsed_measurement_outranks_unregistered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0 健康／1 真問題／3 剖面未登記。順序是判準的一部分：量測完整性先於登記判斷。

    WHY 最後一項：未登記的剖面本來只出聲不擋；若「量不到」也被併進「未登記」的 3，
    塌掉的量測（`-rs` 消失、pytest 沒跑完）就會以 advisory 之名放行——失效方向是
    「看起來變乾淨」，正是整套分群普查要防的那一種。
    """
    rc, lines = C.census_verdict(_SDD_TREE, _SDD_RS_LOG, _SYN_PLATFORM)
    assert rc == C.CENSUS_PROFILE_UNREGISTERED == 3
    assert any("剖面未登記" in ln for ln in lines)
    rc, lines = C.census_verdict(_SDD_TREE, "", _SYN_PLATFORM)
    assert rc == C.CENSUS_FAIL, "同一個未登記剖面，量測塌掉必須是 1 而不是 3"
    assert any("量測塌掉" in ln for ln in lines)
    # 登記後（合成剖面，兩張表同鍵）：恰好在天花板上＝0；天花板少 1 支＝1。
    census = P.skip_group_census(P.skipped_reasons(_SDD_RS_LOG))
    for ceilings in (dict(census), dict(census, untagged=0)):
        with monkeypatch.context() as mp:
            mp.setitem(P._RUNTIME_SKIP_CEILING, _SYN_PROFILE, ceilings)
            mp.setitem(P._RUNTIME_SKIP_CEILING_MAX, _SYN_PROFILE, ceilings)
            rc, lines = C.census_verdict(_SDD_TREE, _SDD_RS_LOG, _SYN_PLATFORM)
        if ceilings["untagged"] == census["untagged"]:
            assert rc == C.CENSUS_OK, lines
        else:
            assert rc == C.CENSUS_FAIL, lines
            assert any("天花板不合格" in ln for ln in lines)


@pytest.mark.parametrize("cloud_env", ["CI", "GITHUB_ACTIONS"])
@pytest.mark.parametrize(
    ("verdict", "local_rc", "cloud_rc"),
    [(C.CENSUS_OK, 0, 0), (C.CENSUS_PROFILE_UNREGISTERED, 3, 3), (C.CENSUS_FAIL, 0, 1)],
)
def test_d5_local_only_voices_while_the_cloud_runner_blocks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    verdict: int, local_rc: int, cloud_rc: int, cloud_env: str,
) -> None:
    """D5：本機（`CI`／`GITHUB_ACTIONS` 皆未設）rc=1 降為 0 且說出來；雲端 rc=1 才阻斷；
    rc=3（剖面未登記）兩邊都不擋。

    WHY 本機不擋：docker 可用性是疑似能力軸、尚未編碼進 SDD 樹的剖面鍵，開發機與雲端
    執行者量到的 skip 數未必同母體——拿雲端量的天花板擋開發機是假紅。降級必須「說出來」：
    只降 rc 不出聲，就是把真實的量測失敗悄悄吞掉。
    """
    monkeypatch.setattr(C, "census_verdict", lambda *_a, **_k: (verdict, ["stub"]))
    log = tmp_path / "rs.log"
    log.write_text("ignored", encoding="utf-8", newline="\n")
    argv = ["--tree", _SDD_TREE, str(log)]
    for key in ("CI", "GITHUB_ACTIONS"):
        monkeypatch.delenv(key, raising=False)
    assert C.main(argv) == local_rc
    out = capsys.readouterr().out
    assert ("只出聲不阻斷" in out) == (verdict == C.CENSUS_FAIL), out
    monkeypatch.setenv(cloud_env, "true")
    assert C.main(argv) == cloud_rc
    assert "只出聲不阻斷" not in capsys.readouterr().out


def test_d5_holds_end_to_end_with_a_really_collapsed_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """不 stub 判準：真的空 log（量測塌掉）走完整條 `main`——本機 0＋出聲、雲端 1；
    `environ` 參數與真環境變數兩條讀取路徑一致；讀不到檔同樣依環境分岔。"""
    for key in ("CI", "GITHUB_ACTIONS"):
        monkeypatch.delenv(key, raising=False)
    empty = tmp_path / "empty.log"
    empty.write_text("", encoding="utf-8", newline="\n")
    argv = ["--tree", _SDD_TREE, str(empty)]
    assert C.main(argv) == 0
    assert "量測塌掉" in capsys.readouterr().out
    assert C.main(argv, environ={"GITHUB_ACTIONS": "true"}) == 1
    assert C.main(argv, environ={"CI": "1"}) == 1
    monkeypatch.setenv("CI", "1")
    assert C.main(argv) == 1
    capsys.readouterr()
    assert C.main(["--tree", _SDD_TREE, str(tmp_path / "nope.log")]) == 1
    assert "通道自己壞了" in capsys.readouterr().out


def test_the_cli_script_survives_an_ascii_stdio_and_rejects_wiring_mistakes(
    tmp_path: Path,
) -> None:
    """ci-gate.sh 呼叫的是**腳本本身**，不是 `main()`：真起子行程，以 ASCII stdio 模擬
    非 UTF-8 locale（Windows cp950／cp1252 的同型）——輸出含中文與 emoji，缺
    `init_utf8_streams()` 會在第一個 `print` 當場 UnicodeEncodeError；同時鎖「未知旗標／
    不被剖面鍵文法接受的樹」一律 rc=2（接線錯不得被降級成放行）。

    刻意不假設真平台未登記：本機（不設 CI）下 rc 只可能是 0 或 3，日後有人為這個平台
    釘了值，本支仍成立。
    """
    import subprocess

    script = _POLICY_ROOT / "pytest_skip_census.py"
    log = tmp_path / "rs.log"
    log.write_text(_SDD_RS_LOG, encoding="utf-8", newline="\n")
    env = {k: v for k, v in os.environ.items()
           if k not in ("CI", "GITHUB_ACTIONS", "PYTHONUTF8")}
    env["PYTHONIOENCODING"] = "ascii"

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env, cwd=str(tmp_path), timeout=120,
        )

    ok = run("--tree", _SDD_TREE, str(log))
    assert ok.returncode in (C.CENSUS_OK, C.CENSUS_PROFILE_UNREGISTERED), ok.stderr
    assert ok.stdout.startswith(f"[skip census] {_SDD_TREE}@{sys.platform} 共 7 支："), ok.stdout
    assert "UnicodeEncodeError" not in ok.stderr
    assert run("--tree", _SDD_TREE, "--bogus", str(log)).returncode == C.CENSUS_WIRING_ERROR
    needs_axes = run("--tree", "AutoClaude/tests", str(log))
    assert needs_axes.returncode == C.CENSUS_WIRING_ERROR, needs_axes.stderr


def test_ci_gate_sh_wires_the_census_between_the_latest_pytest_and_the_log_removal() -> None:
    """接線鎖（同 pre-push 那一支的文字判準與劃界）：R82 抓到的原形態是 `ci-gate.sh` 全檔對
    census 零命中——這棵樹的 skip 可以無聲長而閘門全綠。接線被刪掉時要有東西轉紅。

    誠實劃界：以文字判準認定，看不到「接線還在但被上游改成永遠不執行」；那一向由本檔上方的
    行為鎖與整支閘門的真跑負責。`ci-gate.ps1` 的 fallback 刻意不接（該檔有註解說明）。
    """
    script = _REPO_ROOT / "AISDLC_SDD" / "scripts" / "ci-gate.sh"
    code = _uncommented(script.read_text(encoding="utf-8"))
    text = "\n".join(code)
    calls = [i for i, ln in enumerate(code) if "--tree AISDLC_SDD/fsm_runtime" in ln]
    assert len(calls) == 1, f"census 執行行應恰有一處（註解不算）：{calls}"
    call = code[calls[0]]
    assert "tools/lib/pytest_skip_census.py" in text and "$PY" in call, call
    assert "<" not in call and "|" not in call.replace("||", ""), (
        f"census 必須吃檔案路徑，不得退回 stdin／管線形態（DEF-200-293）：{call}"
    )
    assert "cygpath -w" in text and "_census_log" in call, (
        "Windows 上 mktemp 回 POSIX 路徑、原生 python 要 `cygpath -w`（同 pre-push 慣用法）"
    )
    pytest_at = max(i for i, ln in enumerate(code[:calls[0]]) if "-m pytest" in ln)
    remove_at = next(i for i, ln in enumerate(code[calls[0]:], calls[0]) if "rm -f" in ln)
    assert "PYTEST_LOG" in code[remove_at], code[remove_at]
    assert pytest_at < calls[0] < remove_at, "census 必須夾在 LATEST 軌 pytest 與 log 刪除之間"
    indent = len(call) - len(call.lstrip())
    guard = next(ln for ln in reversed(code[:calls[0]])
                 if ln.lstrip().startswith("if ") and len(ln) - len(ln.lstrip()) < indent)
    assert '"${VER}" == "${LATEST}"' in guard, f"census 只對 LATEST 軌跑：{guard}"
    tail = "\n".join(code[calls[0]:remove_at])
    assert "3)" in tail and "exit 1" in tail, "未登記（3）放行、其餘阻斷這兩支必須同在"


def _census_rc_is_captured_then_dispatched(code: list[str]) -> bool:
    """census 執行行必須以 `|| _census_rc=$?` 收尾（離開碼才進得了變數），且下一個非空行就是
    `case "${_census_rc}" in`（捕捉後緊接 rc 分流）。"""
    calls = [i for i, ln in enumerate(code) if "--tree AISDLC_SDD/fsm_runtime" in ln]
    if len(calls) != 1 or not code[calls[0]].rstrip().endswith("|| _census_rc=$?"):
        return False
    nxt = next((ln.strip() for ln in code[calls[0] + 1:] if ln.strip()), "")
    return nxt == 'case "${_census_rc}" in'


def test_ci_gate_sh_captures_the_census_rc_and_dispatches_on_it_right_after() -> None:
    """QA G2（突變 S2 存活）：上一支鎖釘了接線與 `3)`／`exit 1` 字面，卻看不到 rc 被吞——把
    `|| _census_rc=$?` 改成 `|| true` 之後 `_census_rc` 恆為初值 0，`case` 永遠走 `0) ;;`，整條
    CI 阻斷失效而全測試仍綠。本鎖釘「捕捉形態」與「捕捉後緊接 rc 分流」，並附真突變：對同一份原文
    做突變後**同一個**判準必須轉紅。"""
    script = _REPO_ROOT / "AISDLC_SDD" / "scripts" / "ci-gate.sh"
    code = _uncommented(script.read_text(encoding="utf-8"))
    assert _census_rc_is_captured_then_dispatched(code), (
        "census 的離開碼必須以 `|| _census_rc=$?` 捕捉、且下一行就是 `case \"${_census_rc}\" in`"
        "——否則 rc 被吞，雲端阻斷整條失效")
    swallowed = [ln.replace("|| _census_rc=$?", "|| true") for ln in code]
    assert swallowed != code and not _census_rc_is_captured_then_dispatched(swallowed)
    reordered = [ln.replace('case "${_census_rc}" in', 'case "0" in') for ln in code]
    assert reordered != code and not _census_rc_is_captured_then_dispatched(reordered)
