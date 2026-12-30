#!/usr/bin/env python3
"""Windows Store App Execution Alias（WindowsApps 空殼）排除 guard 收斂鎖
（R37 Architect 架構最佳化重構）。

背景：同一條規則（排除 WindowsApps 空殼別名）曾在 bootstrap.ps1／dev_start.ps1 內嵌三份複本，同缺
陷類別復發四次（DEF-101-273／279／300／303）；R37 抽出
`tools/lib/WindowsAppsGuard.ps1::Test-IsRealPython` 共用函式，舊的「三份複製彼此一致」文字比對不再
有意義，重構為下列三鎖。背景全文搬至
Guard_Line_History_2.md〈R186 淨減法搬遷〉§74。  round-label-ok
  ① 存在性檢查：`bootstrap.ps1`／`dev_start.ps1` 確實 dot-source 共用檔案 +
     呼叫 `Test-IsRealPython`（且不得殘留內嵌判斷式，防未來繞過共用函式又
     內嵌一份）。
  ② 共用函式本身的行為測試：透過 shadow `Get-Command`（見下方
     `TestWindowsAppsGuardSharedFunctionBehavior` docstring 說明手法）直接
     驗證 `Test-IsRealPython` 的判斷邏輯，不受各平台 `Get-Command` 路徑解析
     語意差異影響。
  ③ 保留有意義的端到端行為回歸鎖（`TestDevStartPs1WindowsAppsGuard`，R34
     補齊的第 4 個實作零覆蓋缺口），調整 fixture 使其在新架構下仍具鑑別力
     （dot-source 目標檔案需隨腳本一併複製到隔離的臨時目錄，否則 dot-source
     會因找不到檔案而失敗、測試會因錯誤的理由而通過，喪失鑑別力）。

執行：python3 -m unittest discover -s tools/tests -p "test_*.py" -v
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
# 🔴 R80 S5-03：`_bash_exe()` 原本在本檔獨立寫一份，docstring 逐字宣稱那是「各消費者
# 獨立重寫」的架構慣例。實測：本檔那份與 `test_windowsapps_guard_bash_parity.py` 的
# 同名函式是同一段程式碼的兩份手抄，且**已經漂移**——本檔寫 `except OSError`、對面寫
# `except Exception`。`subprocess.TimeoutExpired` 繼承 `SubprocessError` 而不是
# `OSError` ⇒ 候選一旦卡住，本檔那份會讓例外逸出、module import 期就炸，對面那份會
# 安靜換下一個候選。兩份的行為分歧沒有任何一支測試在比對，也就是說「獨立重寫」在這裡
# 只買到兩種失敗模式。兩份收斂至既有 SSOT。
from _bounded_wait import run_bounded
from _platform_helpers import usable_bash_for_fixture as _bash_exe  # noqa: E402
from _ps_engine import production_engine  # noqa: E402  # R60 DEF-101-548：引擎述詞 SSOT

_REPO_ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
import git_paths  # noqa: E402  ← git 路徑列舉唯一取數層
import sdd_latest  # noqa: E402

_BOOTSTRAP_PS1 = _REPO_ROOT / "tools" / "bootstrap.ps1"
_DEV_START_PS1 = _REPO_ROOT / "tools" / "dev_start.ps1"
_BOOTSTRAP_CORE_PY = _REPO_ROOT / "tools" / "bootstrap_core.py"
_GUARD_PS1 = _REPO_ROOT / "tools" / "lib" / "WindowsAppsGuard.ps1"
_GUARD_SH = _REPO_ROOT / "tools" / "lib" / "windowsapps_guard.sh"

# 共用函式的 dot-source 相對路徑（兩份呼叫端皆直接位於 tools/ 下，故皆為
# "lib/WindowsAppsGuard.ps1"；一併鎖住路徑片段本身，防呼叫端誤用其他相對路徑）
_DOT_SOURCE_RE = re.compile(
    r'\.\s+"\$PSScriptRoot/lib/WindowsAppsGuard\.ps1"'
)
_INLINE_NOTLIKE_RE = re.compile(r"-notlike\s+'\*\\WindowsApps\\\*'")

# R67 B3 修法後的 guard 邏輯本體形狀：以 `[\\/]` 切段 + 對段做小寫精確比對
# （比照姊妹 capability `tools/lib/Find-GitBash.ps1::Test-HasSystem32Segment`）。
_SEGMENT_SPLIT_RE = re.compile(r"-split\s+'\[\\\\/\]\+'")
_SEGMENT_EQ_RE = re.compile(r"ToLowerInvariant\(\)\s+-eq\s+'windowsapps'")

_PS_BLOCK_COMMENT_RE = re.compile(r"<#.*?#>", re.DOTALL)


def _ps_code_only(text: str) -> str:
    """剝掉 PowerShell 註解（`<# … #>` 區塊註解與 `#` 行尾註解），只留程式碼。

    🔴 R67 B3 才發現的假綠通道：`test_shared_guard_file_exists_and_defines_the_function`
    對整檔文字 `assertRegex(_INLINE_NOTLIKE_RE)`，而 R67 修法把舊寫法
    `-notlike '*\\WindowsApps\\*'` **原文引述**寫進了 `<# … #>` 檔頭沿革說明——
    邏輯本體已改成逐段比對，該斷言卻仍靠註解裡的字面值維持全綠（一個「宣稱鎖住
    邏輯本體、實際只鎖住字串曾出現過」的鎖，與本檔 R46 在 bash 側修過的
    `_has_ssot_guard` 是同一個病）。故靜態斷言一律先過本函式。

    侷限（誠實記載）：`#` 判定不追蹤字串內文，`"abc#def"` 這種行會被截斷。
    `WindowsAppsGuard.ps1` 現無此形狀；真正的行為鑑別力由下方 ④ 行為表 parity
    負責，本函式只是不讓靜態鎖被註解餵成假綠。
    """
    body = _PS_BLOCK_COMMENT_RE.sub("", text)
    return "\n".join(line.split("#", 1)[0] for line in body.splitlines())


def _pwsh_exe() -> str | None:
    """委派 `_ps_engine.production_engine()`（R60 收斂，DEF-101-548）。

    原實作是 `shutil.which("pwsh") or shutil.which("powershell")`＝**pwsh 7 優先**，
    與 R59 DEF-101-509 拍板的「生產引擎（Windows PowerShell 5.1）優先、pwsh 只作
    本機無 5.1 時的兜底」**方向相反**——本檔驗的正是受 `tools/` 5.1 政策約束的
    `bootstrap.ps1`／`dev_start.ps1`／`WindowsAppsGuard.ps1`，用 pwsh 7 去驗會讓
    「只在 5.1 上壞掉」的語法/語意差異整批漏放。函式名保留不改（呼叫點 4 處、
    語意不變＝「拿一個引擎來真跑」），只把引擎選擇交給唯一具名述詞。
    """
    return production_engine()


# ---------------------------------------------------------------------------
# ① 存在性檢查：呼叫端須 dot-source 共用檔案 + 呼叫共用函式，且不得殘留內嵌判斷式
# ---------------------------------------------------------------------------
class TestWindowsAppsGuardEnrollment(unittest.TestCase):
    def setUp(self) -> None:
        self.bootstrap_text = _BOOTSTRAP_PS1.read_text(encoding="utf-8")
        self.dev_start_text = _DEV_START_PS1.read_text(encoding="utf-8")
        self.guard_text = _GUARD_PS1.read_text(encoding="utf-8")

    def test_shared_guard_file_exists_and_defines_the_function(self) -> None:
        """guard 邏輯本體必須在（且是 R67 修法後的逐段比對形狀）。

        🔴 R67 B3：本測試原本 `assertRegex(self.guard_text, _INLINE_NOTLIKE_RE)`
        ——比對**整檔文字**，而修法把舊寫法原文引述進了 `<# … #>` 沿革說明，於是
        邏輯本體換掉了、斷言仍靠註解裡的字面值全綠。改為 (a) 只看非註解程式碼、
        (b) 斷言**新形狀在**且**舊形狀不在**（舊形狀回歸＝B3 復發）。
        """
        self.assertTrue(_GUARD_PS1.is_file(), f"{_GUARD_PS1} 不存在")
        code = _ps_code_only(self.guard_text)
        self.assertIn(
            "function Test-IsRealPython", code,
            "tools/lib/WindowsAppsGuard.ps1 未定義 Test-IsRealPython 共用函式",
        )
        self.assertRegex(
            code, _SEGMENT_SPLIT_RE,
            "共用函式內找不到 `-split '[\\\\/]+'` 分隔符正規化——R67 B3 修法本體"
            "（`/` 與 `\\` 同視為路徑分隔符）是否被改寫或移除？",
        )
        self.assertRegex(
            code, _SEGMENT_EQ_RE,
            "共用函式內找不到 `ToLowerInvariant() -eq 'windowsapps'` 逐段精確比對"
            "——退化成子字串比對會誤傷 `MyWindowsAppsBackup`（bash 側 R43 二審修過"
            "的同一個偽陽性）",
        )
        self.assertNotRegex(
            code, _INLINE_NOTLIKE_RE,
            "共用函式又出現分隔符敏感的 `-notlike '*\\WindowsApps\\*'`——R67 B3 迴歸"
            "（正斜線／混用分隔符的 WindowsApps 空殼會被判為真 Python）",
        )

    def test_bootstrap_ps1_dot_sources_shared_guard(self) -> None:
        self.assertRegex(
            self.bootstrap_text, _DOT_SOURCE_RE,
            "tools/bootstrap.ps1 未 dot-source tools/lib/WindowsAppsGuard.ps1",
        )

    def test_dev_start_ps1_dot_sources_shared_guard(self) -> None:
        self.assertRegex(
            self.dev_start_text, _DOT_SOURCE_RE,
            "tools/dev_start.ps1 未 dot-source tools/lib/WindowsAppsGuard.ps1",
        )

    def test_bootstrap_ps1_calls_shared_function_for_both_python_and_python3(
        self,
    ) -> None:
        """bootstrap.ps1 有兩處候選（python／python3），皆須改呼叫共用函式，
        且以字面值（非變數）傳入候選名稱——呼叫端只是
        `Test-IsRealPython -CandidateName 'python'` 這種直接傳字面值的單行
        判斷式，不再有「兩個中繼變數互換」的複製貼上空間，DEF-101-303 描述的
        錯配情境在此架構下結構性消失（見本檔頂部 docstring）。
        """
        calls = re.findall(
            r"Test-IsRealPython\s+-CandidateName\s+'(python3?)'", self.bootstrap_text
        )
        self.assertEqual(
            sorted(calls), ["python", "python3"],
            f"tools/bootstrap.ps1 應恰有兩處以字面值呼叫 Test-IsRealPython"
            f"（'python' 與 'python3'），實際找到：{calls}",
        )

    def test_dev_start_ps1_delegates_candidate_selection_to_ssot(self) -> None:
        """🔴 R69 P2 改寫（鎖**遷移**，非放寬）：舊鎖要求恰一處
        """
        selector_calls = re.findall(r"\bGet-PythonGeMin\b", _ps_code_only(self.dev_start_text))
        self.assertEqual(
            len(selector_calls), 1,
            f"tools/dev_start.ps1 應恰有一處呼叫 SSOT 候選鏈 Get-PythonGeMin"
            f"（tools/lib/WindowsAppsGuard.ps1），實際找到 {len(selector_calls)} 處",
        )
        inline_calls = re.findall(
            r"Test-IsRealPython\s+-CandidateName\s+'(python3?)'", self.dev_start_text
        )
        self.assertEqual(
            inline_calls, [],
            f"tools/dev_start.ps1 又出現自行判斷裸名候選的 Test-IsRealPython 呼叫："
            f"{inline_calls}——候選挑選（含 >= 3.11 版本下限）一律由 SSOT "
            f"Get-PythonGeMin 負責，wrapper 只做委派（R69 P2 迴歸鎖）",
        )

    def test_ssot_selector_applies_windowsapps_guard_to_bare_candidates(self) -> None:
        """R69 P2：候選鏈本體必須真的把裸名候選餵給 `Test-IsRealPython`——否則
        鎖遷移就變成把 guard 整條丟掉（`py` launcher 候選依檔頭記載刻意不套）。"""
        code = _ps_code_only(_GUARD_PS1.read_text(encoding="utf-8"))
        self.assertIn("function Get-PythonGeMin", code, "SSOT 未定義 Get-PythonGeMin")
        self.assertRegex(
            code, r"Test-IsRealPython\s+-CandidateName\s+\$exe",
            "Get-PythonGeMin 內找不到對裸名候選呼叫 Test-IsRealPython——"
            "候選鏈繞過空殼 guard 即 DEF-101-273/279/300/303 復發",
        )

    def test_bootstrap_ps1_no_longer_has_inline_notlike_guard(self) -> None:
        """呼叫端不得殘留內嵌的 `-notlike '*\\WindowsApps\\*'` 判斷式——若殘留，
        代表有人繞過共用函式又內嵌了一份複製，正是本輪要收斂消滅的問題本身。
        """
        self.assertNotRegex(
            self.bootstrap_text, _INLINE_NOTLIKE_RE,
            "tools/bootstrap.ps1 仍殘留內嵌 WindowsApps -notlike 判斷式——"
            "應已全數改為呼叫 Test-IsRealPython 共用函式",
        )

    def test_dev_start_ps1_no_longer_has_inline_notlike_guard(self) -> None:
        self.assertNotRegex(
            self.dev_start_text, _INLINE_NOTLIKE_RE,
            "tools/dev_start.ps1 仍殘留內嵌 WindowsApps -notlike 判斷式——"
            "應已全數改為呼叫 Test-IsRealPython 共用函式",
        )

    def test_bootstrap_core_py_has_symmetric_stub_detector(self) -> None:
        """Python 核心側（bootstrap_core.py）須有對稱的 WindowsApps 空殼偵測，
        且比對邏輯為「路徑分段」（非任意子字串），避免 `C:\\FooWindowsAppsBar\\`
        這類非真實 WindowsApps 路徑被誤判命中（DEF-101-281 既有設計）。這是
        不同語言的獨立第 4 份實作，語言邊界問題不在本輪收斂範圍內，維持不動。
        """
        text = _BOOTSTRAP_CORE_PY.read_text(encoding="utf-8")
        self.assertIn("_is_windows_apps_stub", text)
        self.assertIn('part.lower() == "windowsapps"', text)


# ---------------------------------------------------------------------------
# ② 共用函式本身的行為測試
# ---------------------------------------------------------------------------
@unittest.skipIf(_pwsh_exe() is None, "需要 powershell/pwsh")
class TestWindowsAppsGuardSharedFunctionBehavior(unittest.TestCase):
    """直接對 `Test-IsRealPython` 做行為測試。

    手法：在 dot-source 共用檔案「之前」先定義一個同名 `Get-Command` 函式
    （PowerShell 的命令解析對函式與 cmdlet 同名時，函式優先於內建 cmdlet），
    讓 `Test-IsRealPython` 呼叫到的 `Get-Command` 回傳我們指定的假 `.Source`
    字串——藉此在任何平台（含本開發機的 macOS pwsh）上都能正確驗證
    WindowsApps 段排除邏輯本身（R67 B3 前為 `-notlike '*\\WindowsApps\\*'`，
    現為 `Test-HasWindowsAppsSegment` 逐段比對），不受各平台 `Get-Command`
    對裸名候選的路徑解析語意差異影響（真實 Windows 路徑用反斜線，macOS/Linux
    上 `Get-Command` 找到的可執行檔路徑用斜線，若改用真實 PATH 佈局測試會
    因平台差異而失去鑑別力，此為既有測試套件記載的已知侷限——見本檔其他
    class 的說明）。
    """

    def _run(self, get_command_body: str, call_expr: str) -> str:
        exe = _pwsh_exe()
        script = (
            "function Get-Command {\n"
            "  param(\n"
            "    [Parameter(Position=0)][string]$Name,\n"
            "    [Parameter(ValueFromRemainingArguments=$true)] $Rest\n"
            "  )\n"
            f"  {get_command_body}\n"
            "}\n"
            f'. "{_GUARD_PS1}"\n'
            f"Write-Output ({call_expr})\n"
        )
        proc = run_bounded(
            [exe, "-NoProfile", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout.strip()

    def test_windowsapps_stub_source_is_rejected(self) -> None:
        body = (
            'return [PSCustomObject]@{ '
            'Source = "C:\\Users\\me\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe" }'  # platform-ok: 純字面值餵給 PowerShell 腳本文字，非 Python Path join
        )
        out = self._run(body, "Test-IsRealPython -CandidateName 'python'")
        self.assertEqual(out, "False", out)

    def test_real_source_outside_windowsapps_is_accepted(self) -> None:
        body = 'return [PSCustomObject]@{ Source = "C:\\Python311\\python3.exe" }'  # platform-ok: 同上，純字面值餵給 PowerShell 腳本文字
        out = self._run(body, "Test-IsRealPython -CandidateName 'python3'")
        self.assertEqual(out, "True", out)

    def test_missing_candidate_returns_false(self) -> None:
        """`Get-Command` 找不到候選（回傳 `$null`）時必須回傳 `$false`，不得
        因 `$cmd.Source` 存取 null 屬性而拋例外或誤判為真直譯器。"""
        out = self._run("return $null", "Test-IsRealPython -CandidateName 'python'")
        self.assertEqual(out, "False", out)

    def test_windowsapps_segment_match_is_case_insensitive(self) -> None:
        """路徑中的 WindowsApps 區段大小寫不同（系統本地化／大小寫不敏感檔案系統
        回傳的不同大小寫）仍須被排除。R67 B3 前這靠 `-notlike` 天生不分大小寫，
        現靠 `Test-HasWindowsAppsSegment` 的 `ToLowerInvariant()`——本測試防的是
        「改寫比對方式時把大小寫不敏感這條性質弄丟」（如 `-ceq`／`-cnotlike`）。"""
        body = (
            'return [PSCustomObject]@{ '
            'Source = "C:\\Users\\me\\AppData\\Local\\Microsoft\\windowsapps\\python.exe" }'  # platform-ok: 純字面值餵給 PowerShell 腳本文字，非 Python Path join
        )
        out = self._run(body, "Test-IsRealPython -CandidateName 'python'")
        self.assertEqual(out, "False", out)


@unittest.skipIf(_pwsh_exe() is None, "需要 powershell/pwsh")
class TestGetRepoPythonBehavior(unittest.TestCase):
    """DEF-200-315（2026-09-19 掌舵者裁決）行為測試：`Get-RepoPython` 三情境
    ——repo 根層 .venv 存在即釘死用它；缺席時只在 CI／逃生口才容許退回 PATH；
    本機一律 fail-loud。手法對齊本檔既有 `TestWindowsAppsGuardSharedFunctionBehavior`
    （dot-source 共用檔案後直接呼叫函式）。與 bash 側
    `test_windowsapps_guard_bash_parity.py::TestPickRepoPythonBehavior` 的差異：
    PowerShell 的 `&` 呼叫走原生 CreateProcess，不像 bash 有 shebang 解譯，文字
    存根命名成 `.exe` 無法真的執行——情境 1 的候選檔改複製自本測試自身正在
    執行的直譯器（真實可執行檔）。"""

    def _run(
        self, script_body: str, env_overrides: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        exe = _pwsh_exe()
        script = f'. "{_GUARD_PS1}"\n{script_body}\n'
        env = dict(os.environ)
        for var in ("CI", "GITHUB_ACTIONS", "AUTOSDD_ALLOW_PATH_PYTHON"):
            env.pop(var, None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [exe, "-NoProfile", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, env=env,
        )

    def test_repo_venv_present_is_preferred(self) -> None:
        """情境 1：repo 根層 .venv 存在 ⇒ 回傳該候選路徑（兩候選皆備好且都是真直譯器
        ＋pyvenv.cfg，否則兩者皆落回 fail-loud、弱斷言 `assertIn(".venv", …)` 照樣過——D-F2）。

        🔴 DEF-200-325（2026-09-19 掌舵者 Windows 11 物理機親眼所見）：Windows 上把
        `.venv/bin/python` 這個無副檔名候選交給 `&`，PowerShell 會回退 ShellExecute、在桌面
        彈出「選取應用程式以開啟 python」對話框（探針 rc/stdout 皆空；19f3e75 初版把這個現象
        誤記為「& 呼叫限制」，每跑一次全套就彈一次）。修法＝`Get-RepoPython` 在 Windows 主機
        只探測 PATHEXT 內的候選（鎖見 `test_get_repo_python_skips_extensionless_candidates_
        on_windows`），故 Windows 分支的正解是選中 `Scripts/python.exe`；POSIX 分支維持
        `bin/python` 優先（本開發機為 Windows，該分支留待 macOS/Linux 或雲端 CI 複驗）。"""
        tmp = Path(tempfile.mkdtemp(prefix="get_repo_python_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        venv_bin = tmp / ".venv" / "bin"
        venv_scripts = tmp / ".venv" / "Scripts"
        venv_bin.mkdir(parents=True)
        venv_scripts.mkdir(parents=True)
        shutil.copy2(sys.executable, venv_bin / "python")
        shutil.copy2(sys.executable, venv_scripts / "python.exe")
        real_pyvenv_cfg = Path(sys.prefix) / "pyvenv.cfg"
        if real_pyvenv_cfg.is_file():
            shutil.copy2(real_pyvenv_cfg, tmp / ".venv" / "pyvenv.cfg")
        proc = self._run(f"Get-RepoPython -RepoRoot '{tmp}'")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        stdout = proc.stdout.strip().replace("\\", "/")
        with self.subTest(platform=sys.platform):
            if sys.platform.startswith("win"):
                self.assertTrue(
                    stdout.endswith(".venv/Scripts/python.exe"),
                    f"stdout={proc.stdout!r} stderr={proc.stderr!r} "
                    "未落在已知的 Windows 原生 & 呼叫限制下的預期候選"
                    "（見本測試 docstring 的真機實測記載）",
                )
            else:
                self.assertTrue(
                    stdout.endswith(".venv/bin/python"),
                    f"stdout={proc.stdout!r} stderr={proc.stderr!r} 未選中 .venv/bin/python",
                )

    def test_ci_env_falls_back_to_path_python(self) -> None:
        """情境 2：無 .venv、env CI=true ⇒ 退回 PATH 上的 python。"""
        tmp = Path(tempfile.mkdtemp(prefix="get_repo_python_ci_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        env = dict(os.environ)
        for var in ("GITHUB_ACTIONS", "AUTOSDD_ALLOW_PATH_PYTHON"):
            env.pop(var, None)
        env["CI"] = "true"
        env["PATH"] = os.pathsep.join(
            [str(Path(sys.executable).parent), env.get("PATH", "")]
        )
        proc = subprocess.run(
            [_pwsh_exe(), "-NoProfile", "-Command",
             f'. "{_GUARD_PS1}"\nGet-RepoPython -RepoRoot \'{tmp}\'\n'],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "python", f"stdout={proc.stdout!r}")

    def test_no_venv_no_escape_hatch_fails_loud(self) -> None:
        """情境 3：無 .venv、清掉 CI／GITHUB_ACTIONS／AUTOSDD_ALLOW_PATH_PYTHON
        ⇒ 回傳 $null（空輸出），並印出補救訊息。"""
        tmp = Path(tempfile.mkdtemp(prefix="get_repo_python_fail_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        proc = self._run(f"Get-RepoPython -RepoRoot '{tmp}'")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        # Write-Host 訊息與函式回傳值（$null）共用 stdout（PowerShell 非互動
        # 呼叫下 Write-Host 落在同一個被重導向的串流），故不斷言「乾淨空字串」，
        # 只斷言補救訊息確實出現、且沒有印出看似合法的直譯器路徑。
        self.assertIn(
            "找不到 repo 根層 .venv 直譯器", proc.stdout + proc.stderr,
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}",
        )

    def test_get_repo_python_skips_extensionless_candidates_on_windows(self) -> None:
        """DEF-200-325 回歸鎖（文字層、平台無關）：`Get-RepoPython` 候選迴圈必須帶 Windows
        主機 PATHEXT 過濾——少了它，無副檔名候選經 `&` 回退 ShellExecute 彈對話框
        （DEF-101-759 同型），而該對話框在無人值守環境下結構上不可觀測。"""
        m = re.search(r"function Get-RepoPython\s*\{(?P<body>.*?)\n\}",
                      _GUARD_PS1.read_text(encoding="utf-8-sig"), re.DOTALL)
        self.assertIsNotNone(m, "WindowsAppsGuard.ps1 找不到 Get-RepoPython 函式")
        body = _ps_code_only(m.group("body"))
        for needle in ("PATHEXT", "GetExtension", "-notcontains"):
            self.assertIn(
                needle, body,
                f"Get-RepoPython 候選迴圈缺 {needle}（DEF-200-325：無副檔名候選會彈對話框）",
            )


# ---------------------------------------------------------------------------
# ③ 端到端行為回歸鎖：dev_start.ps1 本身（R34 前零覆蓋的第 4 個獨立實作）
# ---------------------------------------------------------------------------
def _windows_pwsh_available() -> bool:
    """僅供依賴 Windows PATHEXT／`.cmd` 解析語意的測試使用（見各該測試
    docstring）：這類測試用 `.cmd` 假直譯器讓 `Get-Command python` 命中它，
    但 `.cmd` 需要 `cmd.exe` 解譯——在裝有 pwsh 的 macOS/Linux 開發機上呼叫
    `.cmd` 檔案會靜默無回應，使測試確定性失敗而非雜訊。單純檢查
    `shutil.which("pwsh")` 不足以排除這類機器，必須同時檢查平台本身。
    """
    return sys.platform.startswith("win") and _pwsh_exe() is not None


@unittest.skipIf(_pwsh_exe() is None, "需要 powershell/pwsh")
class TestDevStartPs1WindowsAppsGuard(unittest.TestCase):
    def _run(self, path_dirs: list[Path]) -> subprocess.CompletedProcess:
        # dev_start.ps1 選直譯器前會先檢查 `$Root/.venv/Scripts/python.exe`
        # （$Root 由 $PSScriptRoot 反推）——若直接對本 repo 的真實 dev_start.ps1
        # 下手，本機既有 .venv 會讓 Test-Path 短路成功，guard 分支永遠不會被
        # 執行到。故複製一份到零 .venv 的臨時 fake <root>/tools/ 結構下執行，
        # 讓 $Root 解析到乾淨臨時目錄（同 test_bootstrap_ps1.py 手法的延伸——
        # 該檔的 bootstrap.ps1 本身無 .venv 短路分支，不需此步）。
        #
        # R37 架構收斂後 dev_start.ps1 dot-source `$PSScriptRoot/lib/
        # WindowsAppsGuard.ps1`——fake tools/ 結構下若不一併複製該共用檔案，
        # dot-source 會找不到檔案而失敗（非終止性錯誤），guard 呼叫
        # 也隨之失敗，腳本最終仍會落到「找不到 Python」分支，但那是「共用檔案
        # 遺失」而非「guard 邏輯正確排除空殼」造成的假綠——故必須一併複製，
        # 保持測試對 guard 邏輯本身的鑑別力。
        exe = _pwsh_exe()
        with tempfile.TemporaryDirectory() as fake_root_td:
            fake_tools = Path(fake_root_td) / "tools"
            fake_lib = fake_tools / "lib"
            fake_lib.mkdir(parents=True)
            fake_ps1 = fake_tools / "dev_start.ps1"
            fake_ps1.write_text(_DEV_START_PS1.read_text(encoding="utf-8"), encoding="utf-8")
            (fake_lib / "WindowsAppsGuard.ps1").write_text(
                _GUARD_PS1.read_text(encoding="utf-8"), encoding="utf-8"
            )
            env = dict(os.environ)
            env["PATH"] = os.pathsep.join(str(p) for p in path_dirs)
            cmd = (
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                f"& '{fake_ps1}'"
            )
            return run_bounded(
                [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env,
            )

    def test_windowsapps_only_python_stub_is_skipped_and_reports_not_found(self) -> None:
        """PATH 上只有一個位於 WindowsApps 路徑下的 python.exe 空殼、無 py 時，
        dev_start.ps1 必須跳過該空殼並回報「找不到 Python 直譯器」，而不是把
        空殼當真直譯器去呼叫 tools/dev_start.py——與 bootstrap.ps1 既有回歸鎖
        同款情境。

        已知侷限（如實揭露）：macOS/Linux `pwsh` 的 `Get-Command python` 不走
        Windows PATHEXT 語意，`$PyCand` 恆為 null ⇒ 本測試在真 Windows
        PowerShell（`windows-compat-ci.yml` 的 `windows-latest` runner）上才
        具備鑑別力；共用函式排除邏輯已由 `TestWindowsAppsGuardSharedFunctionBehavior`
        跨平台驗證過。史料見證據檔〈第七輪 史料搬遷（Dev-Trim8）〉。
        """
        with tempfile.TemporaryDirectory() as td:
            stub_dir = Path(td) / "WindowsApps"
            stub_dir.mkdir()
            (stub_dir / "python.exe").write_bytes(b"")
            proc = self._run([stub_dir])
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("找不到", proc.stdout + proc.stderr)

    @unittest.skipUnless(
        _windows_pwsh_available(),
        "[WINDOWS-NATIVE-ONLY] 此測試用 .cmd 假直譯器驗證 WindowsApps guard，依賴 "
        "Windows PATHEXT 解析語意，僅能在真 Windows 平台上跑（見 "
        "_windows_pwsh_available 說明；R43 DEF-101-348 標籤，供 run_root_unittests.py "
        "彙整可見度）",
    )
    def test_windowsapps_stub_present_first_is_rejected_not_silently_bypassed(
        self,
    ) -> None:
        """R42 四方複審修正：前身測試的期待本身是錯的。

        dev_start.ps1 只有**單一** `python` 候選名稱（無 `python3`／`py` 第二
        候選可退而求其次）。`Test-IsRealPython` 是 `Get-Command $CandidateName`
        （依 PATH 順序取第一個），呼叫端拿到 `$true` 後一律用候選名稱字面值
        （非解析出的完整路徑）呼叫——故 WindowsApps 空殼排前面時，guard 正確
        回傳 `$false` 並停下，物理上不可能跳過空殼找到後面的真直譯器（除非
        `Test-IsRealPython` 同時回傳完整路徑且三個呼叫端都跟著改，屬超出本輪
        比例原則的高風險大改動）。bootstrap.ps1 因有 `python`／`python3` 兩個
        候選名可迴避此問題，dev_start.ps1 沒有第二候選名可用。修正動機與逐步
        推導史料見證據檔〈第七輪 史料搬遷（Dev-Trim8）〉。
        """
        with tempfile.TemporaryDirectory() as td:
            stub_dir = Path(td) / "WindowsApps"
            stub_dir.mkdir()
            (stub_dir / "python.exe").write_bytes(b"")
            real_dir = Path(td) / "real"
            real_dir.mkdir()
            fake = real_dir / "python.cmd"
            fake.write_text("@echo off\r\necho FAKE_PYTHON_INVOKED\r\nexit /b 42\r\n",
                             encoding="ascii")
            proc = self._run([stub_dir, real_dir])
            output = proc.stdout + proc.stderr
            self.assertNotIn("FAKE_PYTHON_INVOKED", output, output)
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("找不到", output)


# ---------------------------------------------------------------------------
# ④ repo-wide 前瞻防增生鎖：不得有新的 WindowsApps guard 獨立副本繞過 SSOT
#    （R40 Architect 架構最佳化）。
#
# 背景：①②節只鎖「已知具名檔案」的行為細節，若有人在 repo 別處新增呼叫點卻忘記 dot-source SSOT（或
# 內嵌重寫一份判斷式）它們完全看不見；本節 repo-wide 掃描「有沒有經過 SSOT」，不管新檔案叫什麼、放
# 在哪裡。復發模式沿革搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§75。  round-label-ok
# ---------------------------------------------------------------------------
def _latest_sdd_root() -> Path:
    """LATEST 版根目錄（sdd_version.py SSOT；解析失敗即 AssertionError）。委派
    tools/lib/sdd_latest.py 單一真相源（ADR-XPLAT-002 Phase 2-C，R66 收斂）。"""
    return sdd_latest.resolve_latest_root(_REPO_ROOT / "AISDLC_SDD")


def _tracked_files(pattern: str) -> list[str]:
    """git tracked ∪ untracked-not-ignored 且符合 glob pattern 的 repo-relative
    路徑清單（fail-loud）。

    用 `git ls-files` 而非 `Path.rglob`：天然排除 `.git`／`.venv`／
    `__pycache__`／`node_modules`。取數本體委派 `tools/lib/git_paths.py`
    （quotepath 旗標的唯一取數層）；scope 為 union（`-o --exclude-standard`）
    而非只掃 tracked，因為 untracked 新檔曾使一個真實違規躲過四輪複審直到
    `git add -A` 才顯形，史料見證據檔〈第七輪 史料搬遷（Dev-Trim8）〉。
    """
    rels = sorted(
        set(git_paths.ls_files(_REPO_ROOT, "--", pattern))
        | set(git_paths.ls_files(_REPO_ROOT, "-o", "--exclude-standard", "--", pattern))
    )
    assert rels, (
        f"git ls-files -- {pattern}（tracked）與 git ls-files -o --exclude-standard -- "
        f"{pattern}（untracked-not-ignored）兩次呼叫皆回空 ⇒ 掃描邊界不得靜默縮小"
    )
    return rels


# R66 ADR-XPLAT-002 Phase 2-D 收斂（DEF-101-624）：`_FROZEN_SDD_VERSION_RE` 與
# 本函式本體改委派 tools/lib/sdd_latest.py 單一真相源（同批收斂另四份複本，見
# tools/tests/test_windows_forbidden_filename_parity.py 檔內 R59/R66 沿革註解）。


def _exclude_frozen_sdd_versions(paths: list[str], latest_name: str) -> list[str]:
    """排除 AISDLC_SDD 凍結版本（v0.01 ~ 除 LATEST 以外者）——凍結版依鐵律
    (CLAUDE.md「Copy-on-Evolve」慣例) 不應被新規則追殺歷史快照。"""
    return sdd_latest.exclude_frozen_sdd_versions(paths, latest_name)


_WINDOWSAPPS_LITERAL = "WindowsApps"
_SSOT_REL_PATH = "tools/lib/WindowsAppsGuard.ps1"

# Python 側 WindowsApps 空殼判斷式的站點偵測＝**雙錨聯集**（函式名 ∪ 小寫引號字面值），
# 兩錨皆帶 `re.I`。以下每一句都是「不准回頭改掉」的設計約束；逐輪沿革（R56 round 1~5 的
# A~O 變體注入矩陣、三位審查員各自實測的紅綠對照、以及被證偽後刪掉的那條錯誤理由的完整
# 經過）已搬進 `docs/06_quality/AutoSDD_Defect_Log.md` 的 R84「護欄層淨減法」列（本檔刻意
# 不寫死 DEF 編號：編號由帳本持有者在收輪時配，寫死會在配號漂移時變成懸空引用）——那些
# 表格記的是**當時**兩個候選錨各自的命中，而今天
# 真正在守的是 `TestStubAnchorDiscriminatingPower`（常駐、逐變體注入），不是那些表格。
#
#   · **聯集不是取代**：兩錨互補而非包含。實測過的四個象限都存在（同名改寫法／改名同
#     寫法／同名反向比較序／改名另寫法），把函式名錨換成運算式錨等於「一邊補洞一邊新開
#     洞」。第二錨刻意由「運算式形狀」降級為「不可能被改名的小寫引號字面值」——所有改寫
#     法的變體都必然帶 `"windowsapps"` 字面值。
#   · **`re.I` 不得拿掉**：姊妹語言 SSOT `tools/lib/WindowsAppsGuard.ps1:55` 逐字寫的是
#     `-notlike '*\WindowsApps\*'`（**大寫**），仿照它在 Python 側新寫一份判斷式的人最
#     自然就會打出大寫形態；旗標缺席時那一整組（含 camelCase 函式名）靜默逃逸。
#     名錨須寫成 `re.MULTILINE | re.I`，**勿覆蓋掉**原有的 MULTILINE。
#   · **引號界定必須保留**（精度取捨，2026-07-27 實測、round 5 在 re.I 下重驗仍成立）：
#     改掃**裸**字面值會多命中只是提及 `tools/lib/windowsapps_guard.sh` 檔名的三支守門
#     工具（check_script_parity.py／check_wrapper_thinness.py／check_gha_action_versions.py）
#     ＝5 支，再加 re.I 還會多命中 boot_helper.py＝6 支；「引號界定 ＋ re.I」穩定維持 2 支。
#     零偽陽性實測：候選集合（scoped prefix ∩ 非測試檔）378 支生產 `.py`，加旗標前後命中
#     集合**完全相同**（`pre_run_validator.py` ＋ `tools/bootstrap_core.py`），新增偽陽性 0。
#   · **不得回頭寫「大小寫敏感是刻意的」**（round 5 訂正、已被實測證偽的錯誤理由）：
#     `pre_run_validator.py` 的使用者訊息是 `f"WindowsApps App Execution Alias 空殼（…"`，
#     `WindowsApps` 後接**空白**，引號界定的 `["']windowsapps["']` 本來就不匹配（已實測，
#     並由下方 negative case 常駐鎖住）；且該檔早已登記在 `_APPROVED_SECOND_IMPLS`。
#
# 方法論邊界（如實揭露，勿留「已涵蓋全類別」錯覺）：**兩錨同時避開**者仍逃得掉，既知邊界
# 收斂為兩種，共同特徵是「字面值不以完整 token 形式出現在一對引號內，且函式名不含
# windows/apps 字樣」：把字面值嵌進更大字串（`"\\windowsapps\\" in p.lower()`）、
# 字串串接（`("windows"+"apps")`）。這是逐行正則相對於 AST 解析的結構性天花板，同
# `DEF-101-333` 的四方一致裁定（**不是** `DEF-101-433`——該則的前提已於 R56 由
# bug-injection 證偽，不宜作為判例），非本鎖可解。
# **R60 訂正**：本段原句寫「Python 側只有這一層，破了本鎖即零訊號」，該宣稱自本檔末段的
# `TestZeroGuardBarePythonSitesAreEnrolled`（B-01）起已失實——兩層互為補位：本鎖漏掉的
# 「改名 ＋ 字面值拆開」若仍以裸 `python` 名稱交給 OS 會被那一層抓到，反之那一層豁免的檔
# 哪天內嵌一份判斷式會被本鎖抓到。**仍不宣稱兩層合併後涵蓋全類別**：兩者同時避開者
# （例如 `os.environ["PY"]`）依舊逃得掉。
_STUB_NAME_RE = re.compile(r"^\s*def\s+\w*windows_?apps\w*", re.MULTILINE | re.I)
_STUB_PREDICATE_RE = re.compile(r"""["']windowsapps["']""", re.I)


def _matches_stub_anchor(text: str) -> bool:
    """兩錨的**聯集**——只要任一錨命中即視為「疑似第二份 stub 判斷式實作」。
    """
    return bool(_STUB_NAME_RE.search(text) or _STUB_PREDICATE_RE.search(text))

# 已核准的第二份 Python 實作（附理由白名單，比照 `_EXEMPT_PS1_FILES` 慣例）。
_APPROVED_SECOND_IMPLS = {
    "AutoClaude/autoclaude/execution/pre_run_validator.py": (
        "`autoclaude` 為可獨立 pip 安裝的套件，不可 import monorepo 根層 "
        "tools/*.py（該檔 L25-28 明文論證，同 autoclaude/utils/logger.py "
        "`_sanitize_log_filename` 語言/套件邊界先例）；boot_helper.py 是從本檔 "
        "import 共用，非再寫第三份"
    ),
}


def _is_test_py(rel: str) -> bool:
    """是否為測試檔（`tools/tests/…`、`AutoClaude/tests/…`、`test_*.py`）——
    測試檔內出現判斷式字面值是「對 SSOT 內容做斷言」，非生產路徑第二實作。"""
    return "/tests/" in rel or Path(rel).name.startswith("test_")

# `_EXEMPT_PS1_FILES`（裸 `python` 呼叫點掃描的已知豁免檔，皆須附理由）目前為空：R44 兩輪對抗式複
# 審證明先前登記的兩筆（`ci-gate.ps1`、`g0_gate_check.ps1`）皆可直接補 guard（各兩行），已補並移出
# 清單。缺口本體與複審經過搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§76。  round-label-ok
_EXEMPT_PS1_FILES: set[str] = set()

# 真正的 dot-source 呼叫語法（PowerShell dot-source 運算子只能出現在陳述式
# 開頭：行首（可有前導空白）緊接 `.` + 空白）。兩種既有呼叫端寫法皆須涵蓋：
#   ① 字面路徑：`. "$PSScriptRoot/lib/WindowsAppsGuard.ps1"`（bootstrap.ps1／
#      dev_start.ps1）
#   ② 變數持有路徑：`. $WindowsAppsGuardPath`（install_post_commit.ps1，變數
#      名稱本身含 WindowsAppsGuard，其值由前面 `Join-Path ... "...
#      WindowsAppsGuard.ps1"` 組出）
# 只鎖「提及字串」會被 SD 對抗式驗證構造的偽裝繞過（把兩個子字串塞進註解／
# 字串常數即可放行）；改鎖「陳述式開頭的 dot-source 語法」才是本質判準。
_DOT_SOURCE_SSOT_RE = re.compile(
    r'^[ \t]*\.\s+(?:"[^"\n]*WindowsAppsGuard\.ps1"|\$\w*WindowsAppsGuard\w*)'
)
_TEST_IS_REAL_PYTHON_CALL_RE = re.compile(
    r'\bTest-IsRealPython\s+-CandidateName\b'
)
# 🔴 R69 P2：SSOT 的**入口函式**由一個變成兩個——`Get-PythonGeMin`（挑 >= 3.11
# 直譯器的候選鏈）同樣定義在 `tools/lib/WindowsAppsGuard.ps1`、內部**逐個裸名
# 候選**呼叫 `Test-IsRealPython`，故呼叫它與直接呼叫 `Test-IsRealPython` 對
# 「有沒有繞過空殼 guard」等價（強度不變，不是放寬：兩個名字都只存在於 SSOT
# 一份實作裡，自行內嵌判斷式的 .ps1 照樣被判 offender）。bash 側對稱調整見
# `test_windowsapps_guard_bash_parity.py::_SSOT_ENTRYPOINTS`。
#
# DEF-200-315（2026-09-19）：第三個入口函式 `Get-RepoPython`——互動式入口
# （ci-gate.ps1／integration_gate.ps1）改優先釘死 repo 根層 .venv，內部沿用
# 同一份 `Test-IsRealPython` 判空殼（只在 CI／逃生口才落回 PATH 候選），故與
# 前兩者同理等價，加入同一組入口白名單。
_SSOT_ENTRYPOINT_CALL_RE = re.compile(
    r'\b(?:Test-IsRealPython\s+-CandidateName|Get-PythonGeMin|Get-RepoPython)\b'
)


def _line_is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def _strip_trailing_line_comment(line: str) -> str:
    """移除行尾不在字串常值內的 `#` 註解（PowerShell 行內註解字元）。

    R40 QA 二審對抗式驗證揪出：舊版只濾掉「整行以 `#` 開頭」的註解，未濾掉
    「程式碼陳述式後緊接的行尾註解」——攻擊者可在同一行放一段完全不相關的
    真實敘述（如 `Write-Host $x`），再接行尾註解裝飾性提及
    `Test-IsRealPython -CandidateName`，讓掃描器誤判為「真正呼叫」。逐字掃
    描追蹤是否身處雙/單引號字串內，遇到不在字串內的 `#` 即截斷該行之後的
    內容，關閉此裝飾性行尾註解繞過向量。"""
    in_double = False
    in_single = False
    for i, ch in enumerate(line):
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == "#" and not in_double and not in_single:
            return line[:i]
    return line


def _quote_parity_open(line: str, pos: int) -> bool:
    """`pos` 之前的同一行文字內，雙引號或單引號的出現次數是否為奇數（代表
    `pos` 落在尚未關閉的字串常值內）。不處理跳脫字元——本專案 .ps1 呼叫端
    寫法皆簡單，足以擋下「呼叫語法整段藏在字串常數/註解裡偽裝」的繞過手法。
    """
    prefix = line[:pos]
    return (prefix.count('"') % 2 == 1) or (prefix.count("'") % 2 == 1)


def _has_real_dot_source_of_ssot(text: str) -> bool:
    """檔案中是否存在「真正的」dot-source SSOT 陳述式（非註解、非字串常值、
    非行尾裝飾性註解）。"""
    for raw_line in text.splitlines():
        if _line_is_comment(raw_line):
            continue
        line = _strip_trailing_line_comment(raw_line)
        m = _DOT_SOURCE_SSOT_RE.search(line)
        if m and not _quote_parity_open(line, m.start()):
            return True
    return False


_BLOCK_COMMENT_RE = re.compile(r"<#.*?#>", re.DOTALL)
_BARE_PYTHON_WORD_RE = re.compile(r"\bpython3?\b")


def _strip_block_comments(text: str) -> str:
    """移除 PowerShell `<# ... #>` 區塊註解（含 comment-based help），保留原本
    的換行數（用等量 `\\n` 取代整段，而非直接刪空）——避免區塊註解前後文字
    因刪除而被意外接合到同一行，干擾逐行掃描與同行的引號奇偶追蹤。"""
    return _BLOCK_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _invokes_python_in_ps1(text: str) -> bool:
    """R44 Architect 深度架構評估找到的系統性缺口：檔案是否有呼叫
    python/python3 的痕跡——刻意用寬鬆的全字比對（不限定 `& python` 呼叫運算子
    語法），因為既有 7 支真實命中檔案的呼叫寫法不一致（`& python (...)`／裸
    `python -m ...`／裸 `python <script>.py ...`皆有）。逐行跳過整行註解 +
    行尾裝飾性註解（沿用 `_line_is_comment` / `_strip_trailing_line_comment`），
    並用 `_quote_parity_open` 排除純字串常值內的提及（如 Write-Host 印出的
    說明文字、或 `-CandidateName 'python'` 這種傳給共用函式的字面值參數，
    不是直接呼叫直譯器本身）。呼叫前須先 `_strip_block_comments`，否則
    `.DESCRIPTION`／`.EXAMPLE` 這類 comment-based help 區塊內提及 python 的
    說明文字會被誤判為真實呼叫。"""
    stripped_text = _strip_block_comments(text)
    for raw_line in stripped_text.splitlines():
        if _line_is_comment(raw_line):
            continue
        line = _strip_trailing_line_comment(raw_line)
        for m in _BARE_PYTHON_WORD_RE.finditer(line):
            if not _quote_parity_open(line, m.start()):
                return True
    return False


def _has_real_test_is_real_python_call(text: str) -> bool:
    """檔案中是否存在「真正呼叫」`Test-IsRealPython -CandidateName ...` 的陳
    述式（非註解、非字串常值、非行尾裝飾性註解——單純提及函式名稱不算，也
    不能是另一個函式名稱如 `Test-IsRealPython-Reimplemented` 的一部分，
    `-CandidateName` 參數名稱要求已天然排除此類命名混淆）。"""
    for raw_line in text.splitlines():
        if _line_is_comment(raw_line):
            continue
        line = _strip_trailing_line_comment(raw_line)
        for m in _TEST_IS_REAL_PYTHON_CALL_RE.finditer(line):
            if not _quote_parity_open(line, m.start()):
                return True
    return False


def _has_real_ssot_entrypoint_call(text: str) -> bool:
    """R69 P2：同 `_has_real_test_is_real_python_call`，但認得 SSOT 的**兩個**
    入口函式（見 `_SSOT_ENTRYPOINT_CALL_RE` 上方 WHY）。repo-wide 掃描改用本
    述詞；`_has_real_test_is_real_python_call` 保留給「必須逐字呼叫
    Test-IsRealPython」的既有專屬鎖（bootstrap.ps1 兩處候選）。"""
    for raw_line in text.splitlines():
        if _line_is_comment(raw_line):
            continue
        line = _strip_trailing_line_comment(raw_line)
        for m in _SSOT_ENTRYPOINT_CALL_RE.finditer(line):
            if not _quote_parity_open(line, m.start()):
                return True
    return False


# ---------------------------------------------------------------------------
# R44 SA 一審證偽：舊版只做檔案層級判斷（全檔有一處 guard 即視為安全），把 `run_local_nightly.ps1`
# 改回僅 1 處 guard、其餘 15+ 處裸呼叫與 guard 結果無關，測試仍全綠。證偽實測搬至
# Guard_Line_History_2.md〈R186 淨減法搬遷〉§77。  round-label-ok
#
# 修復：改為呼叫點層級判斷。掃描現存全部正確呼叫端（bootstrap.ps1／
# dev_start.ps1／local_ci_gate.ps1／run_act.ps1／integration_gate.ps1／
# GitHooksInstallCommon.ps1／windows_smoke_local.ps1／ci-gate.ps1／
# install_post_commit.ps1／run_self_evolution.ps1）後歸納出兩種目前皆存在、
# 皆合法的安全形狀：
#   (A) 「fail-fast 後裸呼叫」：guard 判斷失敗時緊接 `exit`/`return`/`throw`
#       提前結束，之後的裸 `python` 呼叫因此保證只在 guard 判斷通過時才會
#       執行到——這批呼叫端在 guard 呼叫後數行內（實測最大間隔 7 行）即有此
#       提前結束陳述式；
#   (B) 「變數替換」：guard 判斷結果存進變數（如 `$script:PyExe`），之後全部
#       呼叫點一律改用該變數（`& $script:PyExe ...`），檔案裡 `python` 字面值
#       本身不再作為呼叫出現（只留在 guard 呼叫自身的 `-CandidateName` 字面
#       值參數裡，本就已被引號奇偶排除）。
# 只要 guard 呼叫附近（同一視窗內）找不到提前結束陳述式，且檔案裡仍有真正的
# 裸 `python`/`python3` 呼叫，代表 guard 的判斷結果對這些呼叫點形同虛設，判
# 定為未受保護。
# ---------------------------------------------------------------------------
_EARLY_EXIT_RE = re.compile(r"\b(?:exit|return|throw)\b", re.IGNORECASE)
# 排除 Docker image tag 這種 `python:3.11-slim` 寫法（`run_local_nightly.ps1`
# 既有真實案例）——冒號緊接在後代表這是映像檔標籤字面值，不是呼叫直譯器。
_CALL_SHAPED_PYTHON_RE = re.compile(r"\bpython3?\b(?!:)")
# 觀察到的最大「guard 呼叫→提前結束陳述式」間隔為 7 行（tools/dev_start.ps1／
# tools/bootstrap.ps1 巢狀候選分支各自的判斷式與其提前結束陳述式之間）；window
# 取 15 行留有餘裕，同時遠小於 run_local_nightly.ps1 guard 呼叫到檔尾無關
# `exit 0` 的行距（750+ 行），不會誤將無關的檔尾退出陳述式當成此 guard 的
# fail-fast 保護。
_EARLY_EXIT_WINDOW = 15


def _real_match_line_indices(text: str, pattern: re.Pattern[str]) -> list[int]:
    """逐行掃描 `pattern`（先經 `_strip_block_comments` 前處理，保留行號對齊），
    回傳所有「真正」命中（非整行註解、非行尾裝飾性註解、非字串常值內）的
    0-based 行號列表。"""
    stripped_text = _strip_block_comments(text)
    indices: list[int] = []
    for i, raw_line in enumerate(stripped_text.splitlines()):
        if _line_is_comment(raw_line):
            continue
        line = _strip_trailing_line_comment(raw_line)
        for m in pattern.finditer(line):
            if not _quote_parity_open(line, m.start()):
                indices.append(i)
                break
    return indices


def _all_python_invocations_are_ssot_protected(text: str) -> bool:
    """呼叫點層級判斷（取代舊版純檔案層級判斷）：檔案內每一個真正的裸
    `python`/`python3` 呼叫，是否都能歸類到上方 docstring 記載的兩種已知安全
    形狀之一——(A) guard 判斷失敗時緊接 fail-fast、(B) guard 判斷結果存進變
    數後檔案裡已無真正的裸字面值呼叫。任一裸呼叫點找不到歸類即回傳 False。"""
    if not _has_real_dot_source_of_ssot(text):
        return False
    # R69 P2：guard 判斷可以是 `Test-IsRealPython`，也可以是同屬 SSOT 的候選鏈
    # 入口 `Get-PythonGeMin`（內部逐個裸名候選呼叫前者）。
    guard_lines = _real_match_line_indices(text, _SSOT_ENTRYPOINT_CALL_RE)
    if not guard_lines:
        return False
    call_lines = _real_match_line_indices(text, _CALL_SHAPED_PYTHON_RE)
    if not call_lines:
        return True  # (B) 變數替換：檔案裡已無真正的裸字面值呼叫
    guard_line = max(guard_lines)
    exit_lines = _real_match_line_indices(text, _EARLY_EXIT_RE)
    nearby_exit = [
        e for e in exit_lines if guard_line <= e <= guard_line + _EARLY_EXIT_WINDOW
    ]
    if not nearby_exit:
        return False  # (A) 不成立：guard 判斷附近找不到提前結束陳述式
    gate_line = min(nearby_exit)
    return all(c > gate_line for c in call_lines)  # 所有裸呼叫皆在提前結束之後


class TestInvokesPythonInPs1(unittest.TestCase):
    """R44 Architect 深度架構評估新增的鑑別力回歸鎖：直接對
    `_invokes_python_in_ps1` 純函式單元測試各種情境，確認寬鬆的全字比對不會
    誤判註解／字串內的提及為真實呼叫，也不會漏放各種既有呼叫寫法。"""

    def test_call_operator_invocation_is_detected(self) -> None:
        text = "& python (Join-Path $PSScriptRoot 'local_ci_gate.py') @CliArgs\n"
        self.assertTrue(_invokes_python_in_ps1(text))

    def test_bare_module_invocation_without_call_operator_is_detected(self) -> None:
        text = 'python -m tools.arch_fitness.arch_fitness --strict --quiet --json $JsonOut | Out-Null\n'
        self.assertTrue(_invokes_python_in_ps1(text))

    def test_bare_script_path_invocation_is_detected(self) -> None:
        text = '$ac4 = python tools/ac4_progress_check.py --history .ac4_history.jsonl --json 2>&1 | Out-String\n'
        self.assertTrue(_invokes_python_in_ps1(text))

    def test_mention_inside_double_quoted_string_is_not_flagged(self) -> None:
        text = (
            'Write-Host "  替代：bash tools/fsm_runtime/formal/run_tlc.sh，'
            '或五軌權威路徑 python -m tools.fsm_runtime.tlc_runner" -ForegroundColor Yellow\n'
        )
        self.assertFalse(_invokes_python_in_ps1(text))

    def test_candidate_name_literal_argument_is_not_flagged(self) -> None:
        """傳給共用函式的字面值參數（`-CandidateName 'python'`）是字串常值，
        不是直接呼叫直譯器——即使被漏判，這類檔案本就因具備
        `_has_real_dot_source_of_ssot` + `_has_real_test_is_real_python_call`
        而在上層被排除，本測試單純鎖住 helper 本身的鑑別力。"""
        text = "Test-IsRealPython -CandidateName 'python'\n"
        self.assertFalse(_invokes_python_in_ps1(text))

    def test_mention_inside_line_comment_is_not_flagged(self) -> None:
        text = "#    python -m tools.fsm_runtime.tlc_runner --module <五軌各一>\n"
        self.assertFalse(_invokes_python_in_ps1(text))

    def test_mention_inside_block_comment_help_is_not_flagged(self) -> None:
        text = (
            "<#\n.SYNOPSIS\n本地 nightly 排程腳本\n.EXAMPLE\n"
            "    python -m tools.arch_fitness.arch_fitness\n#>\n"
            "Write-Host 'ok'\n"
        )
        self.assertFalse(_invokes_python_in_ps1(text))

    def test_no_mention_at_all_is_not_flagged(self) -> None:
        self.assertFalse(_invokes_python_in_ps1("Write-Host 'hello'\n"))


class TestAllPythonInvocationsAreSsotProtected(unittest.TestCase):
    """R44 SA 一審對抗式複審回歸鎖：直接對
    `_all_python_invocations_are_ssot_protected` 純函式單元測試，鎖住「呼叫點
    層級」判斷的鑑別力——尤其是舊版「檔案層級」判準會誤判為安全的部分覆蓋情
    境（guard 存在，但呼叫點與其判斷結果無關）。"""

    _GUARD_HEADER = (
        '. "$PSScriptRoot/lib/WindowsAppsGuard.ps1"\n'
        "if (Test-IsRealPython -CandidateName 'python') { $script:PyExe = 'python' }\n"
    )

    def test_fail_fast_pattern_with_many_bare_calls_after_is_protected(self) -> None:
        """(A) 形狀：guard 判斷失敗時緊接 exit，之後任意多個裸呼叫皆安全
        （比照 tools/bootstrap.ps1／local_ci_gate.ps1 既有實作）。"""
        text = (
            '. "$PSScriptRoot/lib/WindowsAppsGuard.ps1"\n'
            "if (-not (Test-IsRealPython -CandidateName 'python')) {\n"
            "  Write-Host 'not found'\n"
            "  exit 1\n"
            "}\n"
            "& python tools/a.py\n"
            "python -m tools.b\n"
            "python tools/c.py\n"
        )
        self.assertTrue(_all_python_invocations_are_ssot_protected(text))

    def test_variable_substitution_pattern_with_no_bare_calls_is_protected(self) -> None:
        """(B) 形狀：guard 判斷結果存進變數，之後全部呼叫點改用該變數，檔案裡
        已無真正的裸字面值呼叫（比照 AutoClaude/tools/run_local_nightly.ps1
        既有實作，且不要求 guard 附近有 exit——設計上刻意不 fail-fast）。"""
        text = (
            self._GUARD_HEADER
            + "if (-not $script:PyExe) { Log 'not found' }\n"
            + "& $script:PyExe tools/a.py\n"
            + "& $script:PyExe -m tools.b\n"
        )
        self.assertTrue(_all_python_invocations_are_ssot_protected(text))

    def test_docker_image_tag_is_not_mistaken_for_a_bare_call(self) -> None:
        """`python:3.11-slim` 是 Docker image tag 字面值，不是呼叫直譯器——
        比照 AutoClaude/tools/run_local_nightly.ps1 mutation stage 既有實作，
        不應被計入需要保護的裸呼叫點。"""
        text = (
            self._GUARD_HEADER
            + "if (-not $script:PyExe) { Log 'not found' }\n"
            + "docker run --rm python:3.11-slim bash script.sh\n"
            + "& $script:PyExe tools/a.py\n"
        )
        self.assertTrue(_all_python_invocations_are_ssot_protected(text))

    def test_guard_exists_but_unrelated_bare_calls_afterward_is_not_protected(self) -> None:
        """R44 SA 一審對抗式複審實測構造的核心反例：guard（dot-source +
        Test-IsRealPython 呼叫）確實存在，但其判斷結果從未 gate 任何東西——
        既未 fail-fast、也未存進變數給後續呼叫點使用——後續裸呼叫點與 guard
        判斷結果無關。舊版檔案層級判準只看「guard 是否存在」會誤判為安全
        （PASSED，本該 FAILED）；本測試鎖住新版呼叫點層級判準能正確抓到。"""
        text = (
            self._GUARD_HEADER
            + "if (-not $script:PyExe) { Log 'not found' 'ERROR' } else { Log 'ok' }\n"
            + "& python tools/a.py\n"  # 裸呼叫：與 $script:PyExe 判斷結果無關
            + "python -m tools.b\n"
        )
        self.assertFalse(_all_python_invocations_are_ssot_protected(text))

    def test_bare_call_before_the_guard_is_not_protected(self) -> None:
        """即使檔案稍後有 fail-fast，發生在 guard 判斷之前的裸呼叫仍不安全
        （guard 尚未執行，判斷結果不可能保護到它）。"""
        text = (
            "& python tools/too_early.py\n"
            + '. "$PSScriptRoot/lib/WindowsAppsGuard.ps1"\n'
            + "if (-not (Test-IsRealPython -CandidateName 'python')) {\n"
            + "  exit 1\n"
            + "}\n"
        )
        self.assertFalse(_all_python_invocations_are_ssot_protected(text))

    def test_missing_dot_source_is_not_protected_even_with_guard_call(self) -> None:
        text = (
            "if (-not (Test-IsRealPython -CandidateName 'python')) { exit 1 }\n"
            "& python tools/a.py\n"
        )
        self.assertFalse(_all_python_invocations_are_ssot_protected(text))

    def test_missing_guard_call_is_not_protected_even_with_dot_source(self) -> None:
        text = (
            '. "$PSScriptRoot/lib/WindowsAppsGuard.ps1"\n'
            "& python tools/a.py\n"
        )
        self.assertFalse(_all_python_invocations_are_ssot_protected(text))


class TestStubAnchorDiscriminatingPower(unittest.TestCase):
    """R56 round 5 新增：直接對 `_STUB_NAME_RE`／`_STUB_PREDICATE_RE` 兩個錨做純
    函式鑑別力測試（比照本檔 `TestInvokesPythonInPs1` 慣例）。

    WHY 不只靠上方 repo-wide 掃描：掃描鎖只會在「repo 裡真的出現第二實作」時才
    翻紅，兩個錨的鑑別力被悄悄弱化（例如有人拿掉 `re.I`，或把名錨的
    `re.MULTILINE | re.I` 誤寫回單一旗標）時完全零訊號——round 5 之前的大小寫
    敏感缺口正是這樣存活到第四輪複審才被三方各自以 bug-injection 撞出來。本
    class 把那次 bug-injection 的結論固化成常駐斷言：旗標被拿掉即紅。
    """

    def test_union_catches_name_only_reinvention(self) -> None:
        """R56 round 6（QA 複核）：**只有名錨命中**的形狀——函式名帶 WindowsApps
        但字面值以字串串接組出，判斷式錨盲。掃描端若把兩錨的 `or` 收緊為 `and`，
        本例即逃逸（QA 實測：改 3 個字元後全檔 40 支測試仍 OK）。"""
        self.assertTrue(_matches_stub_anchor(
            'def isWindowsAppsStub(p):\n'
            '    return any(s.casefold() == ("win" + "dowsapps") for s in p.parts)\n'
        ))

    def test_union_catches_predicate_only_reinvention(self) -> None:
        """R56 round 6（QA 複核）：**只有判斷式錨命中**的形狀——函式名完全不含
        windows/apps（名錨盲），靠裸大寫字面值被判斷式錨收攏。與上一支共同鎖住
        「∪」語意本身，兩者在 `∩` 下必死。"""
        self.assertTrue(_matches_stub_anchor(
            'def _store_alias_path(p):\n'
            '    return any(x == "WindowsApps" for x in p.parts)\n'
        ))

    def test_name_anchor_matches_camel_case_reinvention(self) -> None:
        """變體 N：camelCase 函式名（`re.I` 缺席時整組逃逸）。"""
        self.assertRegex("def isWindowsAppsStub(p):\n", _STUB_NAME_RE)

    def test_name_anchor_still_matches_canonical_snake_case(self) -> None:
        self.assertRegex("def _is_windows_apps_stub(p):\n", _STUB_NAME_RE)

    def test_name_anchor_keeps_multiline_semantics(self) -> None:
        """`re.MULTILINE` 不得因補 `re.I` 而被覆蓋掉：`^` 必須仍能錨到檔案中間
        任一行的行首（實務上判斷式不會出現在檔案第一行）。"""
        self.assertRegex("import os\n\n\ndef _is_windows_apps_stub(p):\n", _STUB_NAME_RE)

    def test_predicate_anchor_matches_upper_case_literal(self) -> None:
        """變體 L：**裸大寫**字面值——與姊妹語言 SSOT
        `tools/lib/WindowsAppsGuard.ps1` 的 `'*\\WindowsApps\\*'` 同款寫法，是
        仿照它新寫 Python 判斷式時最自然會打出的形狀。"""
        self.assertRegex('any(x == "WindowsApps" for x in p.parts)', _STUB_PREDICATE_RE)

    def test_predicate_anchor_still_matches_lower_case_literal(self) -> None:
        """變體 L2 對照組：`re.I` 缺席時本例即已翻紅，L 卻放行——兩者的差異就是
        缺口本身，故兩例都要鎖。"""
        self.assertRegex('part.lower() == "windowsapps"', _STUB_PREDICATE_RE)

    def test_predicate_anchor_does_not_match_prose_mention(self) -> None:
        """零偽陽性的關鍵 negative case（取自 `pre_run_validator.py:98` 實際文字）：
        引號後緊接 `WindowsApps` 但其後是**空白**而非引號，屬使用者訊息文字而非
        判斷式，補 `re.I` 後仍不得命中——這正是被 round 5 證偽的「刻意大小寫敏感」
        理由所擔心的情境，實際由引號界定（而非大小寫）擋下。"""
        self.assertNotRegex(
            'f"WindowsApps App Execution Alias 空殼（{resolved}），"', _STUB_PREDICATE_RE
        )

    def test_predicate_anchor_does_not_match_guard_script_filename(self) -> None:
        """另一個零偽陽性關鍵 negative case：守門工具提及的
        `"tools/lib/windowsapps_guard.sh"` 檔名（`windowsapps` 後接 `_`），
        補 `re.I` 後仍不得命中（見上方「精度取捨」段）。"""
        self.assertNotRegex('"tools/lib/windowsapps_guard.sh"', _STUB_PREDICATE_RE)


class TestNoOrphanWindowsAppsImplementation(unittest.TestCase):
    """repo-wide 前瞻防增生鎖——任何新增的呼叫點／獨立副本都逃不過。

    ①②節（`TestWindowsAppsGuardEnrollment`／`TestWindowsAppsGuardSharedFunctionBehavior`）
    只守「3 個已知呼叫端」的行為細節；本 class 守「repo-wide 有沒有新的獨立
    副本繞過 SSOT」——兩者分工互補，缺一不可。
    """

    def test_ps1_mentions_of_windowsapps_all_go_through_ssot(self) -> None:
        """任何提及 `WindowsApps` 字面字串的 .ps1 檔案，必須是 SSOT 本身，或
        同時具備「真正的」dot-source SSOT 陳述式與「真正呼叫」
        `Test-IsRealPython` 的陳述式——否則列為 offender（獨立副本嫌疑）。

        R40 SD 對抗式驗證揪出前版漏洞（只查全檔文字同時含兩個子字串即可被
        註解偽裝騙過）後改為 `_has_real_dot_source_of_ssot` /
        `_has_real_test_is_real_python_call`：要求陳述式開頭的 dot-source
        語法與非註解非字串常值的實際函式呼叫，並濾掉行尾裝飾性註解。
        射程／已知不涵蓋：逐字見 R213 證據檔附錄 A-4。"""
        latest_name = _latest_sdd_root().name
        scoped_ps1 = _exclude_frozen_sdd_versions(_tracked_files("*.ps1"), latest_name)

        offenders = []
        for rel in scoped_ps1:
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            if _WINDOWSAPPS_LITERAL not in text:
                continue
            if rel == _SSOT_REL_PATH:
                continue  # SSOT 本身
            if _has_real_dot_source_of_ssot(text) and _has_real_ssot_entrypoint_call(text):
                continue  # 正確經過 SSOT dot-source + 呼叫（兩個入口函式擇一，R69 P2）
            offenders.append(rel)

        self.assertEqual(
            offenders, [],
            "發現提及 WindowsApps 但未經 SSOT（須同時具備真正的 dot-source "
            "tools/lib/WindowsAppsGuard.ps1 陳述式 + 真正呼叫 "
            f"Test-IsRealPython 陳述式）的 .ps1 檔案，疑似獨立副本繞過共用"
            f"函式：{offenders}——新呼叫點須 dot-source tools/lib/"
            "WindowsAppsGuard.ps1 後呼叫 Test-IsRealPython，不得內嵌重新發明"
            "判斷式（同本檔頂部 docstring 記載的 DEF-101-273/279/300/303 復發模式）",
        )

    def test_python_calls_in_ps1_all_go_through_ssot(self) -> None:
        """R44 Architect 深度架構評估找到的系統性缺口：上一測試只掃『提及
        WindowsApps 字面值』者，抓不到『整支檔案從未提及卻直接裸呼叫 python』
        這個更原始形狀。本測試 repo-wide 掃描全部 tracked `*.ps1`，找出「呼叫
        python 但未 dot-source SSOT 且未呼叫 Test-IsRealPython」者，不再要求
        先提及 WindowsApps 字面值。

        判準是呼叫點層級（`_all_python_invocations_are_ssot_protected`）：每個裸呼叫都要歸類到 (A)
        guard 失敗即 fail-fast 或 (B) guard 結果存變數、全呼叫點改用該變數，任一歸類不到即未受保護。
        R44 SA 一審追加揪出的初版缺陷（檔案層級判準）與真實案例清單沿革搬至
        Guard_Line_History_2.md〈R194 淨減法搬遷〉§104。  round-label-ok
        """
        latest_name = _latest_sdd_root().name
        scoped_ps1 = _exclude_frozen_sdd_versions(_tracked_files("*.ps1"), latest_name)

        offenders = []
        for rel in scoped_ps1:
            if rel == _SSOT_REL_PATH or rel in _EXEMPT_PS1_FILES:
                continue
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            if not _invokes_python_in_ps1(text):
                continue
            if _all_python_invocations_are_ssot_protected(text):
                continue  # 每個真正的裸呼叫點皆已歸類到已知安全形狀 (A)/(B)
            offenders.append(rel)

        self.assertEqual(
            offenders, [],
            "發現呼叫 python 但未經 SSOT（須同時具備真正的 dot-source "
            "tools/lib/WindowsAppsGuard.ps1 陳述式 + 真正呼叫 "
            f"Test-IsRealPython 陳述式）的 .ps1 檔案：{offenders}——新呼叫點須"
            "dot-source tools/lib/WindowsAppsGuard.ps1 後呼叫 "
            "Test-IsRealPython，不得裸呼叫 python（同本檔頂部 docstring 記載的"
            "DEF-101-273/279/300/303 復發模式；R44 Architect 深度架構評估：舊"
            "判準僅在檔案提及 WindowsApps 字面值時才檢查，本測試移除此前提，"
            "或於 _EXEMPT_PS1_FILES 附理由登記豁免）",
        )

    def test_known_call_sites_still_exist(self) -> None:
        """已知清單防腐化：5 個正確呼叫端須持續存在，避免清單本身腐化成
        「檔案已刪除／改名但測試仍宣稱通過」的假綠。

        `AISDLC_SDD/scripts/ci-gate.ps1` 為 R44 二審新收斂的第 4 個呼叫端
        （原豁免清單登記，經對抗式複審揪出豁免理由與既有判例不對等後補上
        guard，見 `_EXEMPT_PS1_FILES` 前方註解）。`AutoClaude/tools/
        g0_gate_check.ps1` 為同輪另一位一審對抗式複審對僅存豁免提出同款質疑後
        新收斂的第 5 個呼叫端（同一原因：豁免清單現已清空）。"""
        latest_name = _latest_sdd_root().name
        known = [
            _REPO_ROOT / "tools" / "bootstrap.ps1",
            _REPO_ROOT / "tools" / "dev_start.ps1",
            _REPO_ROOT / "AISDLC_SDD" / latest_name / "tools" / "install_hooks"
            / "install_post_commit.ps1",
            _REPO_ROOT / "AISDLC_SDD" / "scripts" / "ci-gate.ps1",
            _REPO_ROOT / "AutoClaude" / "tools" / "g0_gate_check.ps1",
        ]
        for path in known:
            self.assertTrue(path.is_file(), f"已知呼叫端遺失：{path}")

    def test_windows_apps_predicate_impls_are_all_registered(self) -> None:
        """Python 側 WindowsApps 空殼判斷式的實作站點必須全部登記在案。

        站點偵測以判斷式內容為錨（並比照 `_EXEMPT_PS1_FILES` 慣例登記白名單）：取 `_STUB_NAME_RE`
        ∪ `_STUB_PREDICATE_RE` 雙錨並大小寫不敏感（既知邊界：改名且嵌進更大字串或字串串接組出者仍
        逃得掉）；掃描面與姊妹 `.ps1`／`.sh` 同政策（只排凍結版與測試檔）。白名單有 stale 檢查，測
        試檔本身排除在外。三輪訂正的逐輪實測與 bug-injection 案例沿革搬至
        Guard_Line_History_2.md〈R194 淨減法搬遷〉§103。  round-label-ok
        """
        latest_name = _latest_sdd_root().name
        all_py = _exclude_frozen_sdd_versions(_tracked_files("*.py"), latest_name)
        candidate_py = [rel for rel in all_py if not _is_test_py(rel)]

        hits = []
        for rel in candidate_py:
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            if _matches_stub_anchor(text):
                hits.append(rel)

        expected = sorted(["tools/bootstrap_core.py", *_APPROVED_SECOND_IMPLS])
        self.assertEqual(
            sorted(hits), expected,
            f"WindowsApps 判斷式的實作站點與登記不符（雙錨，皆不分大小寫：函式名 "
            f"`def \\w*windows_?apps\\w*` ∪ 引號界定字面值 `\"windowsapps\"`）——"
            f"實測：{sorted(hits)}；登記：{expected}。多出的站點代表**本鎖涵蓋範圍內**"
            f"出現新的 Python 側判斷實作（繞過 SSOT），若確有語言/套件邊界理由請在"
            f"`_APPROVED_SECOND_IMPLS` 附理由登記；少掉的站點代表登記已腐化"
            f"（檔案移除或兩錨皆不再命中），請同步清單",
        )

    def test_scan_loop_goes_through_matches_stub_anchor(self) -> None:
        """R57 新增（A4）：**掃描端本身**必須走 `_matches_stub_anchor()`。

        WHY：R56 round 6 把「兩錨聯集」抽成純函式並補了兩支單錨樣本測試，鎖住的
        只是 helper 內部語意（`or` 不得收緊為 `and`）。掃描迴圈**呼叫誰**這件事
        沒有任何鎖——把上一支測試裡的 `if _matches_stub_anchor(text):` 換回內聯
        `if _STUB_NAME_RE.search(text) and _STUB_PREDICATE_RE.search(text):`
        （繞過 helper ＋ 翻運算子的複合動作），helper 的兩支單錨測試依然全綠，
        變體 L 完整逃逸——等於 round 6 的修復被整個繞過。本斷言直接讀掃描測試的
        原始碼，要求它呼叫 helper、且不得內聯任一裸錨。
        """
        import inspect

        # 剝除 docstring：上一支測試的 docstring 詳述了兩個裸錨的沿革（會讓下方
        # `assertNotIn` 假紅），本斷言只針對可執行碼。
        src = re.sub(
            r'"""(?:.|\n)*?"""',
            "",
            inspect.getsource(
                type(self).test_windows_apps_predicate_impls_are_all_registered
            ),
        )
        self.assertIn(
            "_matches_stub_anchor(", src,
            "repo-wide 掃描迴圈未呼叫 `_matches_stub_anchor()`——兩錨聯集語意的"
            "唯一真相源被繞過，helper 的單錨測試對此零訊號",
        )
        for raw_anchor in ("_STUB_NAME_RE", "_STUB_PREDICATE_RE"):
            self.assertNotIn(
                raw_anchor, src,
                f"掃描迴圈直接內聯裸錨 `{raw_anchor}`——請一律經 "
                "`_matches_stub_anchor()`，否則聯集/交集語意可被就地改寫而無訊號",
            )


# ═══════════════════════════════════════════════════════════════════════════
# Python 側「零 guard 裸 python 名稱」repo-wide 前瞻掃描（R60，B-01）
#
# WHY：同一個 guard 家族在 .sh／.ps1 各有兩條前瞻掃描軸，Python 側原本只有「判斷式實作登記」一條，
# 而它的兩個錨都長在判斷式上——對「從頭到尾不提 WindowsApps、只把裸 `python` 名稱交給 OS 解析」的新
# 檔結構上全盲。本節補的是**呼叫端納管**（非實作間行為等價）；判準刻意寬鬆（字面值而非呼叫語法，過
# 度觸發是 fail-loud）、走 AST（註解／docstring 天然排除）。刻意不涵蓋：註解／docstring 提及、測試
# 檔、凍結版、字面值被拆開或間接組出者（靜態掃描天花板）。已實測涵蓋／不涵蓋的逐項清單與 R44／R46
# 沿革全文搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§78。  round-label-ok
# ═══════════════════════════════════════════════════════════════════════════
# 首個空白分隔 token 恰為裸 `python`／`python3`（`$` 錨定尾端或空白）——即「會被交給 OS／
# shell 當指令首 token 的裸直譯器名稱」。`python3.11`／`python:3.11-slim`／`py -3.11`
# 皆不匹配（後接 `.`／`:`／不同字首）。
_BARE_PY_COMMAND_RE = re.compile(r"^python3?(?:\s|$)")


def _docstring_constant_ids(tree: ast.AST) -> set[int]:
    """module／class／def 的 docstring 常數節點 id 集合——供掃描時排除。

    docstring 在 AST 裡與一般字串常數同型（`ast.Constant`），不排除的話本家族每一支
    帶說明文字的檔案都會命中（本檔自己的 docstring 就提了好幾次 `python`）。
    """
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", [])
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            ids.add(id(body[0].value))
    return ids


def _bare_python_command_literals(text: str, rel: str = "<memory>") -> list[str]:
    """回傳「首 token 為裸 python/python3 的字串常數」站點描述（`L<行號>:<值>`）。

    parse 失敗一律 fail-loud（AssertionError），不得靜默回空——掃描邊界不得靜默縮小
    （同 `_tracked_files()`／`_latest_sdd_root()` 判準）。
    """
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:  # pragma: no cover - repo 內生產 .py 應恆可 parse
        raise AssertionError(
            f"{rel} 無法以 ast.parse 解析（{exc}）——掃描邊界不得靜默縮小；"
            "若確為刻意的語法示例檔，請登記豁免而非讓掃描沉默"
        ) from exc
    skip = _docstring_constant_ids(tree)
    hits = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
            and _BARE_PY_COMMAND_RE.match(node.value)
        ):
            hits.append(f"L{node.lineno}:{node.value!r}")
    return hits


def _has_zero_guard_bare_python(text: str, rel: str = "<memory>") -> bool:
    """檔案含裸 python 指令首 token 字面值、且**自身不帶**任何 WindowsApps 可用性判斷。

    帶 guard 者（`_matches_stub_anchor`）由 `test_windows_apps_predicate_impls_are_all_
    registered` 那條「等價／實作站點」軸負責，本軸不重複計——兩條軸各自維護註冊表，
    同一支檔案不會同時出現在兩邊，避免登記漂移時互相掩護。
    """
    if not _bare_python_command_literals(text, rel):
        return False
    return not _matches_stub_anchor(text)


# 註冊表：鍵＝repo 相對路徑（LATEST 版前綴正規化為 `<LATEST>`），值＝**角色**註記。
# 登記時必須當場分診「是真的把裸名交給 OS，還是只是資料/樣式/訊息字串」——比照
# `_KNOWN_NTFS_ANCHOR_SITES`（tools/tests/test_windows_forbidden_filename_parity.py）
# 與 `_EXEMPT_PS1_FILES`／bash 側 `_EXEMPT_SH_FILES` 的附理由登記慣例。
_ZERO_GUARD_BARE_PY_SITES = {
    # ── 真的以裸名兜底（暴露面存在，但結構性極窄）────────────────────────────
    "AutoClaude/autoclaude/evolution/_evaluator_derivation.py": (
        "真兜底：`_QUOTED_PY = '\"%s\"' % (sys.executable or \"python3\")`——僅在 "
        "sys.executable 為空（嵌入式/凍結直譯器）時才落到裸名。AutoClaude 的入口是 "
        "`python -m autoclaude`／console script，該情境下 sys.executable 恆為 venv 內"
        "絕對路徑（2026-07 登記當時實測本機 .venv 與今已作廢的 AutoClaude/.venv 皆非空；"
        "單一 .venv 收斂後全樹只剩根層 .venv，結論不變）；且該行是**模組載入期**"
        "求值，若真為空則整個套件早已無法運作。不改生產碼，改在此登記並保留訊號。"
    ),
    "AutoClaude/autoclaude/execution/mutation_applier/_simple_mutations.py": (
        "真兜底：`python_bin = sys.executable or \"python3\"`，理由同上一筆。該函式的 "
        "docstring 自陳「W6 已拔除、目前無非測試呼叫點，暫不可觸發」，暴露面更窄。"
    ),
    # ── 非呼叫：資料/樣式/訊息字串（粗粒度字面值判準的可見成本）────────────────
    "AISDLC_SDD/<LATEST>/tools/fsm_runtime/sandbox_runner.py": (
        "非呼叫：docker image tag 白名單元素（`\"busybox\", \"alpine\", \"python\", "
        "\"python:3.11-slim\"…`）——交給 `docker run` 當 image 名，不經 PATH 解析"
    ),
    "tools/lib/autopilot/carrier.py": (
        "非呼叫：`venv / \"bin\" / \"python\"` 的**路徑片段**（組出 clone 內 `.venv` 的絕對路徑，"
        "供 carrier 自證與 junction 目標解析），不經 PATH 解析；與同表 "
        "`tools/lib/platform_utils.py` 逐字同型"
    ),
    "tools/lib/autopilot/cimap.py": (
        "非呼叫：`line.startswith(\"python -m pytest\")` 比對 workflow 文字擷取參數；"
        "`leg_run` 一律 `[sys.executable, \"-m\", …]`，不經 PATH 解析（OI-20261210-019）"
    ),
    "tools/lib/autopilot/engine_bridge_leg.py": (
        "非呼叫：`\"python -m pytest\" in <workflow step run>` 比對與錯誤訊息字串，用來確認 "
        "workflow 有 pytest 步驟；指令本身在容器內執行，不經本機 PATH 解析（WP-PD-3）"
    ),
    "tools/lib/ciwait/exits.py": (
        "非呼叫：`_VERDICT` 是守衛擋下時印給**人／主控**照抄的判定指令，本檔只組文字、不 spawn；"
        "與同表 `tools/lib/sessionctl/park.py` 同型（OI-20261209-006）"
    ),
    "tools/lib/openitems/drive.py": (
        "非呼叫：OIR check 的 argv 資料（`[\"python\", \"tools/realverify.py\", …]`）"
        "與 `console_run` 內的 `argv[0] in (\"python\", \"python3\")` 比對；"
        "spawn 前一律換成 `throttle.console_python()`（當前直譯器絕對路徑），裸名不經 PATH 解析"
    ),
    "tools/lib/openitems/driver_run.py": (
        "非呼叫：交給 `deps.run`（預設 `drive.console_run`）的 argv 資料，spawn 前由 `console_run` "
        "把 `python` 換成當前直譯器絕對路徑，裸名不經 PATH 解析"
    ),
    "tools/probe/openitems_drive_e2e.py": (
        "非呼叫：寫進沙盒 OIR 的 check argv 資料（`python -c \"print('HELLO')\"`），由驅動器的 "
        "`console_run` 換成當前直譯器後才執行，裸名不經 PATH 解析"
    ),
    "AutoClaude/autoclaude/models/escalation.py": (
        "非呼叫：ESCALATION 報告內給人看的建議修復指令字串（`python -m py_compile …`），"
        "本行程不 spawn 它"
    ),
    "AutoClaude/autoclaude/tools/sdd_compile.py": (
        "非呼叫：`argparse.ArgumentParser(prog=\"python -m autoclaude.tools.sdd_compile\")`"
        "——只用於 usage/help 輸出"
    ),
    "AutoClaude/tools/three_tier_to_playbook.py": (
        "非呼叫：`_EVAL_ALLOWED_HEAD`／`_PY_HEADS` 是 evaluator 指令**首 token 白名單**"
        "（驗證用途，本檔不 spawn）。註：被放行的 evaluator 字串日後由 ShellEvaluator "
        "以 shell 執行，那條路的 guard 屬 evaluator/載具領域，不在本軸"
    ),
    "tools/check_wrapper_thinness.py": (
        "非呼叫：薄殼守門工具的**禁用子字串樣式**字面值（`\"python -c\"`／"
        "`\"python3 -c\"`，用來偵測厚殼），是比對資料而非指令"
    ),
    "tools/run_root_unittests.py": (
        "非呼叫：`install_hint()` 組給**人**複製貼上的安裝指令字串"
        "（`\"python -m pip install \" + …`）——本行程只 print 它、不 spawn。"
        "R68 新增：缺第三方相依時 runner fail-fast 並印出這行修法"
    ),
    "tools/lib/sessionctl/handoff.py": (
        "非呼叫：`_CMD = \"python tools/sessionctl.py handoff\"` 是組進出聲訊息、給**人**複製貼上的"
        "指令前綴（--finalize／--spawn 提示），本行程只 print、不 spawn；"
        "互動 spawn 的 argv[0] 是已解析的 claude"
    ),
    "tools/lib/sessionctl/last_stop.py": (
        "開場停工提示裡給人照打的 `python tools/sessionctl.py …` 指令字串，"
        "與同表 `tools/lib/sessionctl/park.py` 同型（OI-20261229-003）"
    ),
    "tools/lib/sessionctl/last_stop_todo.py": (
        "同上：「沒做完」那一行附的精確比對指令字串（OI-20261229-003）"
    ),
    "tools/lib/sessionctl/park.py": (
        "非呼叫：`PARK_CMD = \"python tools/sessionctl.py park\"` 是組進 Stop 推回訊息、給主控"
        "照抄的指令前綴，本行程只輸出文字、不 spawn；排程 argv[0] 由 engine_resume_job 解析"
    ),
    "tools/lib/sessionctl/seal.py": (
        "非呼叫：`_SEAL_CMD = \"python tools/sessionctl.py handoff\"` 是組進 Stop 推回訊息、給主控"
        "照抄的指令前綴，本行程只輸出文字、不 spawn；與同表 `handoff.py` 同型"
    ),
    "tools/lib/sessionctl/supervise.py": (
        "非呼叫：`WATCH_CMD = \"python tools/sessionctl.py watch\"` 是組進出聲訊息、給主控"
        "照抄的指令前綴，本行程只輸出文字、不 spawn；與同表 `park.py` 同型"
    ),
    "tools/lib/sessionctl/quotawall_verdict.py": (
        "非呼叫：`python tools/sessionctl.py keepwarm／handoff／park` 是組進 watch 額度閂鎖處置表、"
        "給主控照抄的指令字樣（R218 QuotaWall 判決文案），本行程只輸出文字、不 spawn；"
        "與同表 `keepwarm.py`／`park.py`／`seal.py` 同型"
    ),
    "tools/lib/realverify/cases/sideeffect_sites.py": (
        "非呼叫：`--check` 的 JSON 資料 `{\"argv\": [\"python\", \"-c\", \"pass\"]}`"
        "（寫進沙盒 OIR 的"
        "check 列，真機案例 E2E-SE-06 的素材）；列內 argv 由 openitems 驅動器的 `console_run` 在 "
        "spawn 前把 `python` 換成當前直譯器絕對路徑，裸名不經 PATH 解析；與同表 "
        "`tools/probe/openitems_drive_e2e.py`／`tools/lib/openitems/drive.py` 同型"
    ),
    "tools/lib/sessionctl/idlework.py": (
        "非呼叫：`CMD = \"python tools/openitems.py\"` 是組進第七類停推回訊息、給主控照抄的指令"
        "前綴，本行程只輸出文字；真取數用 `sys.executable`＋絕對路徑；與同表 `keepwarm.py` 同型"
    ),
    "tools/lib/sessionctl/keepwarm.py": (
        "非呼叫：`CMD = \"python tools/sessionctl.py keepwarm\"` 是組進 Stop 保溫閘推回訊息、給主控"
        "照抄的指令前綴，本行程只輸出文字、不 spawn；與同表 `supervise.py`／`park.py` 同型"
    ),
    "tools/probe/console_spawn_watch.py": (
        "非呼叫：`str(record.get(\"ParentName\") or \"\").lower().startswith(\"python\")` "
        "的**比對字面**。那個字串是 WMI 從 OS **讀回來**的行程映像名，判準只拿它分類"
        "（`cmd.exe` 的父行程是不是 Python ⇒ `shell=True` 的形狀），一次都不交給 "
        "subprocess／shell／`shutil.which` 去解析 ⇒ 沒有 PATH 撞 WindowsApps 的暴露面。"
        "與同表 `tools/check_wrapper_thinness.py`（禁用子字串樣式字面值）、"
        "`tools/lib/script_interface_parity.py`（外部執行檔白名單資料）同型：都是**資料**"
        "而非指令。同檔 L71 的 `\"python.exe\"` 不匹配 `_BARE_PY_COMMAND_RE`（後接 `.`）。"
        "🔴 立此筆的成因與上一筆 `tools/probe/xplat_injection_matrix.py`、"
        "`tools/lib/script_interface_parity.py` **逐字同型，至此第四次**："
        "該檔是 R82 新增、`git add` 的那一刻才進入本鎖射程（掃描面只看 git-tracked）。"
        "前三次都只把個案登記掉，沒有人動「收尾在 tracked 狀態改變前跑」這個順序，"
        "所以它必然再來——這一次至少是在 commit **之前**被抓到的。"
    ),
    "tools/probe/xplat_injection_matrix.py": (
        "非呼叫：`Gate.describe` 欄位的**人可讀說明字串**"
        "（`\"python tools/run_root_unittests.py（根層護欄層全套）\"`），"
        "只用於報表印出「這一格量的是哪道閘門」，本行程不 spawn 它——"
        "真正跑閘門走的是 `sys.executable`。與同表 `tools/run_root_unittests.py` 同型。"
        "🔴 R79 立此筆的成因本身值得記：該檔在 commit 前是 untracked，"
        "本鎖的掃描面只看 git-tracked ⇒ 它在 commit 的那一刻才首次進入射程並當場轉紅。"
        "「commit 改變 tracked 狀態使掃描面漂移」在本 repo 已是第二次（R78 收輪同型）"
    ),
    "tools/lib/openitems/helm.py": (
        "非直接呼叫：`evaluator_command` 的 playbook 判準字串（DES §9.2 規定逐字），由引擎 shell "
        "執行、env 的 PATH 前綴已是 venv；helm 自己的子行程一律走 `throttle.console_python()`"
    ),
    "tools/lib/platform_utils.py": (
        "非呼叫：`venv_dir / \"bin\" / \"python\"` 的**路徑片段**（組出 venv 內絕對路徑），"
        "不經 PATH 解析。粗粒度判準看不出「字面值當路徑片段」與「當指令首 token」的差別，"
        "此筆即該取捨的成本"
    ),
    "tools/lib/selfimproving/schedarm.py": (
        "非呼叫：`repo / \".venv\" / \"bin\" / \"python\"` 的**路徑片段**（`_write_plist` 把 venv "
        "內絕對路徑寫進 macOS launchd plist 的 ProgramArguments），不經 PATH 解析；與同表 "
        "`tools/lib/platform_utils.py` 逐字同型。Windows 側載具 `tools/si_patrol_tick.ps1` 自行"
        "解析 venv python，本檔一次都不 spawn 裸名（SelfImproving P4 收尾全套實跑時被本鎖抓到）"
    ),
    "tools/lib/script_interface_parity.py": (
        "非呼叫：`_EXTERNAL_BINS` 是「兩平台同名外部執行檔」的**比對用白名單資料**"
        "（`\"python\", \"python3\"` 與 act／docker／ruff 等並列），供 .sh／.ps1 介面等價"
        "判準辨識指令首 token 用；本檔一次都不 spawn 它們。與同表 "
        "`tools/check_wrapper_thinness.py`（禁用子字串樣式字面值）同型。"
        "🔴 立此筆的成因與 `tools/probe/xplat_injection_matrix.py` 那筆**逐字同型**："
        "該檔 commit 前是 untracked、本鎖掃描面只看 git-tracked ⇒ 它在 commit 的那一刻"
        "才首次進入射程並當場轉紅（收尾跑的是 commit 前的樹，所以當時是綠的）。"
        "「commit 改變 tracked 狀態使掃描面漂移」至此已是**第三次**（R78 收輪、R79 那筆、"
        "本筆）——前兩次都只把個案登記掉，沒有人去改「收尾在 commit 前跑」這個順序，"
        "所以它必然再來一次。"
    ),
    "tools/lib/session_brief.py": (
        "非呼叫：`_STATUSLINE_INSTALL_HINT` 是 `_install_command()` 組不出絕對路徑時退回的顯示用"
        "提示字串（給人／模型看），本檔不 spawn 它；同 `tools/probe/xplat_injection_matrix.py`"
    ),
    "tools/lib/sessionctl/switchexec.py": (
        "非呼叫：`_seal_steps()` 的 `cmd = \"python tools/sessionctl.py handoff\"` 只拼進"
        "Stop／預封存推回訊息的顯示用提示字串（給人／模型看，由 `_block` 回傳），本檔不 spawn 它；"
        "同 `tools/lib/session_brief.py`"
    ),
    "tools/lib/sessionctl/sealhandover.py": (
        "非呼叫：`_text()` 的 `cmd = \"python tools/sessionctl.py\"` 只拼進封存交棒推回訊息的"
        "顯示用提示字串（給人／模型看），本檔不 spawn 它；同 `switchexec.py`"
    ),
    "tools/lib/externalagent/container.py": (
        "非呼叫（本機）：`python3` 是 `docker run … <映像>` 之後的容器內指令，不經本機 PATH 解析"
    ),
    "tools/lib/externalagent/exam.py": (
        "非呼叫（本機）：考題的 `verify` 指令字串，寫進任務書後只在容器內由 bash 執行"
    ),
    "tools/lib/realverify/cases/external_agent_run.py": (
        "非呼叫（本機）：假任務書的 `verify` 指令字串，只在容器內執行"
    ),
    "tools/lib/realverify/cases/ctxthreshold_c.py": (
        "非呼叫：`WAIT` 只寫進合成逐字稿與 hook payload 的指令字串，本檔不 spawn 它；"
        "同 `quotawall_gates_stop.py`"
    ),
    "tools/lib/realverify/cases/quotawall_gates_stop.py": (
        "非呼叫：KW_CMD 與 Start-Process python … 只是餵給 Stop／PreToolUse"
        "守衛的 payload 欄位（假背景"
        "任務的指令字串），本檔不 spawn 它"
    ),
    "tools/lib/realverify/cases/sessionctl_handoff.py": (
        "非呼叫：`fill_main_layer`／`seal_session` 的預設參數 `next_step` 只寫進交接包主控層"
        "「## 下一步確切指令」的文字欄（供封存判準⑤驗證至少一條指令），本檔不 spawn 它；"
        "同 `tools/lib/session_brief.py`"
    ),
    "tools/sync_onboarding_baselines.py": (
        "非呼叫：`argparse.ArgumentParser(prog=\"python tools/sync_onboarding_baselines.py\")`"
        "——只用於 usage/help 輸出，與上面 `AutoClaude/autoclaude/tools/sdd_compile.py` 同型。"
        "R67 該檔 argparse 化（R67-D20：原本 `\"--flag\" in argv` 手搓解析，未知旗標靜默 "
        "rc=0）時新增，非新暴露面"
    ),
}


def _normalize_latest_rel(rel: str, latest_name: str) -> str:
    """LATEST 版目錄名換成 `<LATEST>` 佔位——否則與本鎖無關的 Copy-on-Evolve 升版
    （建 v0.31）也會讓註冊表翻紅。手法同 `test_windows_forbidden_filename_parity.py::
    _normalize_latest`（tools/tests 無 `__init__.py`，跨檔 import 需 sys.path 手術，
    沿用本目錄「共用資料規格才抽檔、執行邏輯各自獨立」的既有慣例）。"""
    return rel.replace(f"AISDLC_SDD/{latest_name}/", "AISDLC_SDD/<LATEST>/", 1)


class TestZeroGuardBarePythonSitesAreEnrolled(unittest.TestCase):
    """repo-wide：含裸 python 指令首 token 字面值、且自身無 guard 的生產 `.py` 必須
    與註冊表**等值**。

    WHY 等值而非下限（沿用姊妹鎖判例）：等值一次拿到兩個方向——多一份＝出現未經分診的
    新站點；少一份＝登記腐化或某支檔案的字面值被改寫（例如兜底被改掉了卻沒人更新註記）。
    等值另外免費得到 fail-open 防護：pathspec／排除清單被改壞而掃到 0 份時，`hits=[]`
    ≠ 註冊表必然翻紅，故刻意**不**另設下限。
    """

    def test_zero_guard_bare_python_sites_match_registry_exactly(self) -> None:
        latest_name = _latest_sdd_root().name
        all_py = _exclude_frozen_sdd_versions(_tracked_files("*.py"), latest_name)
        candidates = [rel for rel in all_py if not _is_test_py(rel)]
        self.assertGreater(
            len(candidates), 0,
            "候選 `.py` 為 0——掃描面塌陷（pathspec 或排除清單被改壞）",
        )

        hits = {}
        for rel in candidates:
            text = (_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            if _has_zero_guard_bare_python(text, rel):
                hits[_normalize_latest_rel(rel, latest_name)] = _bare_python_command_literals(
                    text, rel
                )

        self.assertEqual(
            sorted(hits), sorted(_ZERO_GUARD_BARE_PY_SITES),
            f"零 guard 裸 python 名稱的站點集合與註冊表不符（本次實掃候選 "
            f"{len(candidates)} 份）。實掃命中明細：{hits}\n"
            "  · **多出**檔案 → 出現新的裸 python 名稱站點：先分診它是「真的把裸名交給 "
            "OS 解析」還是「只是資料/樣式/訊息字串」。前者請改走 guard（Python 側 SSOT ＝ "
            "`tools/bootstrap_core.py::_is_windows_apps_stub`，或已核准的 "
            "`_APPROVED_SECOND_IMPLS`），後者連同**角色註記**登記進 "
            "`_ZERO_GUARD_BARE_PY_SITES`。\n"
            "  · **少掉**檔案 → 該站點的字面值消失或該檔已帶 guard：確認是刻意收斂"
            "（而非重構時被順手改成間接組字串而逃出掃描面），確認後同步下修註冊表。",
        )


class TestZeroGuardBarePythonDetectorDiscriminatingPower(unittest.TestCase):
    """對**自建假內容**驗證 helper 正反皆判對（不改任何生產碼）。

    WHY 常駐而非一次性 bug-injection：R56 round 6 的判例——`_matches_stub_anchor` 的
    「∪」語意當時是核心交付物卻完全無鎖，把 `or` 改成 `and`（3 個字元）全檔測試照樣全綠。
    判準函式的鑑別力必須自己有鎖，不能靠下一輪再做一次注入才發現被改弱。
    """

    _GUARD_SRC = (
        'def _is_windows_apps_stub(p):\n'
        '    return any(part.lower() == "windowsapps" for part in p.split("/"))\n'
    )

    def test_subprocess_bare_argv0_is_flagged(self) -> None:
        text = 'import subprocess\nsubprocess.run(["python", "x.py"], check=True)\n'
        self.assertTrue(_has_zero_guard_bare_python(text))

    def test_shutil_which_bare_name_is_flagged(self) -> None:
        text = 'import shutil\nexe = shutil.which("python3")\n'
        self.assertTrue(_has_zero_guard_bare_python(text))

    def test_canonical_list_literal_with_variable_which_is_flagged(self) -> None:
        """本 repo 正典形狀（`bootstrap_core.py` 的寫法）——窄判準對此盲，是本節
        刻意採寬鬆字面值判準的理由，故必須有一支斷言釘住它會被抓到。"""
        text = (
            'import shutil\n'
            'candidates = ["python", "python3"]\n'
            'for cand in candidates:\n'
            '    resolved = shutil.which(cand)\n'
        )
        self.assertTrue(_has_zero_guard_bare_python(text))

    def test_shell_string_command_is_flagged(self) -> None:
        text = 'import subprocess\nsubprocess.run("python -m foo", shell=True)\n'
        self.assertTrue(_has_zero_guard_bare_python(text))

    def test_sys_executable_or_bare_fallback_is_flagged(self) -> None:
        text = 'import sys\npy = sys.executable or "python3"\n'
        self.assertTrue(_has_zero_guard_bare_python(text))

    def test_file_carrying_a_guard_is_not_flagged_by_this_axis(self) -> None:
        """帶 guard 者歸「實作站點」那條軸，本軸不重複計（否則兩張註冊表互相掩護）。"""
        text = 'import shutil\n' + self._GUARD_SRC + 'exe = shutil.which("python")\n'
        self.assertTrue(_matches_stub_anchor(text), "前置條件：本樣本應被視為帶 guard")
        self.assertFalse(_has_zero_guard_bare_python(text))

    def test_comment_only_mention_is_not_flagged(self) -> None:
        text = '# 這裡以前是 python foo.py，現已改走 sys.executable\nimport sys\n'
        self.assertFalse(_has_zero_guard_bare_python(text))

    def test_docstring_only_mention_is_not_flagged(self) -> None:
        text = '"""用法：python -m tool ..."""\n\n\ndef f():\n    """python3 也可以。"""\n'
        self.assertFalse(_has_zero_guard_bare_python(text))

    def test_versioned_and_docker_tag_names_are_not_flagged(self) -> None:
        """首 token 非裸名者不算：py launcher 不經 PATH、版本化名稱與 docker tag 亦然。"""
        for value in ("py -3.11", "python3.11", "python:3.11-slim", "python.exe", "pythonic"):
            with self.subTest(value=value):
                self.assertFalse(
                    _has_zero_guard_bare_python(f'x = {value!r}\n'),
                    f"{value!r} 不應被判為裸直譯器名稱",
                )

    def test_absence_of_any_python_literal_is_not_flagged(self) -> None:
        self.assertFalse(_has_zero_guard_bare_python('import sys\nprint(sys.executable)\n'))

    def test_unparseable_file_fails_loud(self) -> None:
        with self.assertRaises(AssertionError):
            _bare_python_command_literals("def (:\n", "fake.py")


# ---------------------------------------------------------------------------
# ④ 四份實作的**行為表 parity**（R67 B3）
#
# WHY 全文（結構性盲區立案、1 對 3 相反裁決實測、ADR-XPLAT-002 §3.2 裁決引文）搬至
# docs/06_quality/CrossPlatform_Guard_Line_History.md〈R67 B3 四實作行為表 parity 立案史〉節。
# `real_python_candidate` 家族有四份獨立實作（ADR-XPLAT-002 §3.2 明列，bootstrap
# 悖論定案不收斂）——
#
#   ① `tools/lib/WindowsAppsGuard.ps1::Test-IsRealPython`（PowerShell）
#   ② `tools/lib/windowsapps_guard.sh::is_real_python_candidate`（bash）
#   ③ `tools/bootstrap_core.py::_is_windows_apps_stub`（Python，根層）
#   ④ `AutoClaude/autoclaude/execution/pre_run_validator.py::
#      _is_windows_apps_alias_stub`（Python，子專案；刻意不 import 根層 tools/*.py）
#
# 手法（與姊妹鎖同款）：**真的起 PowerShell／bash 去執行生產實作**，不比對原始碼
# 字面；四份吃同一張 `_VERDICT_CASES`（同一個暫存樣本檔同時餵 PS 與 bash，連「兩邊
# 樣本抄歪了」都沒有空間）。
#
# 落點說明：本節原本寫成獨立檔 `tools/tests/test_windowsapps_verdict_parity.py`，
# 被 `test_adr_xplat001_c1c2_lock.py` 的護欄層檔數棘輪擋下（DEF-101-561③：R61 起
# `tools/tests/` 只准合併／刪除，新判準一律**擴充進既有鎖檔**），故併入本檔——本檔
# 正是 WindowsApps guard 家族的傘狀鎖，且 ② 節那張 4 列全反斜線的行為電池正是 B3
# 得以潛伏 7 輪的缺口所在。
# ---------------------------------------------------------------------------
sys.path.insert(0, str(_REPO_ROOT / "tools"))
import bootstrap_core  # noqa: E402

_AUTOCLAUDE_DIR = _REPO_ROOT / "AutoClaude"
if str(_AUTOCLAUDE_DIR) not in sys.path:
    sys.path.insert(0, str(_AUTOCLAUDE_DIR))
# 第 4 份實作住在子專案裡且刻意不 import 根層 tools/*.py（見該檔的套件邊界論證）。
# 直接 import 該函式物件比對其行為，是本 repo 既有慣例——
# `tools/tests/test_windows_forbidden_filename_parity.py` 對
# `autoclaude.utils.logger._sanitize_log_filename` 走的就是同一條路。
from autoclaude.execution.pre_run_validator import (  # noqa: E402
    _is_windows_apps_alias_stub as _autoclaude_is_stub,
)

# 共用樣本表 — 四份實作吃同一張表。`expected_stub=True` 代表「該排除（Store 空殼）」。
#
# 判準（四份實作共同的**意圖**，非某一份的現行行為）：路徑中存在名為 `windowsapps`
# 的**完整路徑段**即為 Store 空殼；`/` 與 `\` 皆為路徑分隔符；比對不分大小寫。
# 三條性質各自都有專屬樣本列，任一份實作單邊弱化任一條性質都會在此翻紅。
_VERDICT_CASES: tuple[tuple[str, bool, str], ...] = (
    # 反斜線基準列：R67 修復前唯一被 PS 側 `-notlike` 抓到的形狀（控制組——
    # 若連這列都翻，代表是驅動器壞了而不是分隔符缺陷）。
    (
        r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\python.exe",  # platform-ok: 純字面值餵給四份實作，非 Path join
        True, "全反斜線（修復前唯一命中）",
    ),
    # 病灶本體①：PATH 條目整條以正斜線書寫。
    (
        r"C:/Users/me/AppData/Local/Microsoft/WindowsApps/python.exe",  # platform-ok: 同上
        True, "全正斜線",
    ),
    # 病灶本體②：`(Get-Command python).Source` 的實測形狀——PATH 條目正斜線，
    # PowerShell 補上的分隔符是反斜線（Find-GitBash.ps1 檔頭 R60 P10-2 段的
    # 真 Windows 實測即此形狀，只是那次的目標段是 System32）。
    (
        r"C:/Users/me/AppData/Local/Microsoft/WindowsApps\python.exe",  # platform-ok: 同上
        True, "混用分隔符（Get-Command Source 實測形狀）",
    ),
    # 病灶本體③④：分隔符混用出現在 WindowsApps 段的前／後。
    (
        r"C:\Users\me\AppData\Local\Microsoft/WindowsApps\python.exe",  # platform-ok: 同上
        True, "混用分隔符（前緣正斜線）",
    ),
    (
        r"C:\Users\me\AppData\Local\Microsoft\WindowsApps/python.exe",  # platform-ok: 同上
        True, "混用分隔符（後緣正斜線）",
    ),
    # 病灶本體⑤：Git Bash（MSYS）風格掛載路徑——`command -v python` 在 Git Bash
    # 上回的就是這個形狀，是 bash 側呼叫端的真實輸入。
    (
        "/c/Users/me/AppData/Local/Microsoft/WindowsApps/python",
        True, "Git Bash MSYS 掛載路徑",
    ),
    # 大小寫：四份都必須不分大小寫（bash 側 R43 二審修過大小寫敏感缺陷；PS 側
    # R67 前靠 `-notlike` 天生不分大小寫，改逐段比對後靠 `ToLowerInvariant()`）。
    (
        r"C:\Users\me\AppData\Local\Microsoft\WINDOWSAPPS\python.exe",  # platform-ok: 同上
        True, "大小寫變體",
    ),
    # UNC 路徑：分隔符正規化不得把 `\\server\share` 的前導雙反斜線吃掉判準。
    (
        r"\\wsl$\Ubuntu\home\me\WindowsApps\python",  # platform-ok: 同上
        True, "UNC 路徑",
    ),
    # 誘餌（偽陽性防線）：含 WindowsApps 子字串但**不是**完整路徑段。bash 側 R43
    # 二審修的就是這個偽陽性；PS 側 R67 改逐段比對時必須一併守住，不得退化成
    # `-like '*windowsapps*'` 這種「順手把大小寫與分隔符一起解決」的寫法。
    (
        r"C:\Users\me\MyWindowsAppsBackup\python.exe",  # platform-ok: 同上
        False, "誘餌：子字串非完整段",
    ),
    # 陰性對照：真直譯器安裝路徑。
    (
        r"C:\Python311\python.exe",  # platform-ok: 同上
        False, "真直譯器路徑",
    ),
    # 判準邊界（如實記載為「已知殘餘盲區」，非「已驗證安全」）：Windows 檔案系統
    # 會忽略目錄名的尾隨點，故 `WindowsApps.` 實際指向同一個目錄，但四份實作
    # **一致**不排除它。本列鎖住「四方一致」這件事——哪天要收掉這個盲區，四份必須
    # 一起改，不會有人靜默單邊處理（同 test_find_git_bash_parity.py 的 Sysnative
    # 盲區那列的用意）。
    (
        r"C:\Users\me\AppData\Local\Microsoft\WindowsApps.\python.exe",  # platform-ok: 同上
        False, "尾隨點盲區（四方一致不排除）",
    ),
)


def _case_inputs() -> tuple[str, ...]:
    return tuple(case for case, _exp, _why in _VERDICT_CASES)


def _write_verdict_samples(td: str) -> Path:
    """把樣本表寫成一個 ASCII 檔案，PS 與 bash 兩側**讀同一個檔**。
    """
    path = Path(td) / "verdict_cases.txt"
    path.write_bytes(("\n".join(_case_inputs()) + "\n").encode("ascii"))
    return path


def _run_verdict_driver(argv: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """跑判定驅動器，取回**換行未被改寫**的 stdout／stderr。

    🔴 刻意不傳 `text=True`（R68）：那會把管線包進 universal-newlines 的
    `TextIOWrapper`，把孤立的 `\\r` **就地翻成 `\\n`**。CR 汙染於是偽裝成一個憑空多出來
    的換行，解析層看到的是兩截殘行（`V|<輸入>` 與 `|STUB`，兩者都不是 3 欄故雙雙被
    跳過）而非一行帶 CR 的完整記錄，只能報「樣本被吃掉」，指不出真兇。
    windows-compat-ci 上的實際形狀正是如此：11 筆樣本全數「不見」，而失敗訊息裡的
    stdout repr 只看得到 `V|…python.exe\\n|STUB`——**CR 早在解析前就被 Python 抹掉了，
    所以在解析層 strip `\\r` 根本救不回來**。改取 bytes 自行解碼，CR 才留得到
    `_parse_verdicts` 裡被具名指認。
    """
    proc = subprocess.run(argv, capture_output=True, timeout=timeout)
    return subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def _parse_verdicts(stdout: str, expected_inputs: tuple[str, ...]) -> dict[str, bool]:
    """解析 `V|<輸入>|STUB|REAL` 行；輸入集合必須與送進去的完全相同。

    行終止符一律自行處理（呼叫端走 `_run_verdict_driver`，stdout 未經 universal
    newlines 改寫）：只以 LF 斷行；行**尾**的 CR 視為 CRLF 的另一半而剝除——PowerShell
    的 `Write-Output` 在 Windows 上輸出的就是 CRLF，那是合法行終止符。CR 出現在行的
    **中間**則代表欄位內容被行尾汙染，就地 fail loud 並指名 CR：既不得默默剝掉當沒事
    （判定不是對表上那個字串做的，剝掉即假綠），也不得放它流到下方的集合比對（那會
    誤報成「驅動器把樣本吃掉了」，把查案方向指往錯的地方——R68 就是這樣被誤導的）。
    """
    out: dict[str, bool] = {}
    for raw_line in stdout.split("\n"):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if "\r" in line:
            raise AssertionError(
                f"判定行的欄位內含 CR（{line!r}）——樣本在送進生產函式的路上被行尾"
                "汙染（典型成因：樣本檔被寫成 CRLF，而 bash `read -r` 只斷 LF、"
                "把 CR 留在 $line 裡），此時的判定不是對樣本表上那個字串做的，"
                f"「全數同判」同樣是假綠。stdout={stdout!r}"
            )
        parts = line.split("|")
        if len(parts) != 3 or parts[0] != "V":
            continue
        out[parts[1]] = parts[2].strip() == "STUB"
    if set(out) != set(expected_inputs):
        missing = sorted(set(expected_inputs) - set(out))
        raise AssertionError(
            f"回報的輸入集合與送進去的不符（缺 {missing}）——驅動器把某些樣本吃掉了，"
            f"這種情況下的「全數同判」是假綠。stdout={stdout!r}"
        )
    return out


# `Test-IsRealPython` 回 $true ＝「真 Python」＝ 非空殼，故此處反相為 STUB/REAL。
# shadow `Get-Command` 手法同本檔 ② 節（見該節 class docstring）。
_PS_VERDICT_DRIVER = """\
$ErrorActionPreference = 'Stop'
$script:FakeSource = ''
function Get-Command {{
  param(
    [Parameter(Position=0)][string]$Name,
    [Parameter(ValueFromRemainingArguments=$true)] $Rest
  )
  return [PSCustomObject]@{{ Source = $script:FakeSource }}
}}
. '{guard}'
foreach ($line in (Get-Content -LiteralPath '{samples}')) {{
  if ([string]::IsNullOrEmpty($line)) {{ continue }}
  $script:FakeSource = $line
  if (Test-IsRealPython -CandidateName 'python') {{
    Write-Output ('V|' + $line + '|REAL')
  }} else {{
    Write-Output ('V|' + $line + '|STUB')
  }}
}}
"""

# shadow `command` builtin：bash 側的對稱手法。`is_real_python_candidate` 內部唯一
# 的外部依賴就是 `command -v "$name"`，覆寫它即可把任意 resolved path 餵進生產函式。
#
# 🔴 路徑刻意用**位置參數**（`bash -c <script> bash <guard> <samples>`）注入，不像
# `_PS_VERDICT_DRIVER` 那樣走 `str.format`：bash 函式定義本身帶 `{ }`，用 `.format`
# 就得把每個大括號寫成 `{{`／`}}`，漏一個即 `KeyError`（R67 本節初稿正是這樣寫、
# 且沒跑過就交出去，三支 bash／四方測試全爆）。位置參數沒有這層轉義，也順帶免掉
# 「路徑含空白／引號」的注入面。
_BASH_VERDICT_DRIVER = r"""
. "$1"
while IFS= read -r line; do
  [ -z "$line" ] && continue
  command() { printf '%s\n' "$line"; }
  if is_real_python_candidate python; then
    printf 'V|%s|REAL\n' "$line"
  else
    printf 'V|%s|STUB\n' "$line"
  fi
done < "$2"
"""


class TestVerdictSourcesExist(unittest.TestCase):
    """四份實作的載體不得腐化（檔案消失／函式改名須 fail-loud，不得靜默少驗一份）。"""

    def test_all_four_implementations_are_present(self) -> None:
        self.assertTrue(_GUARD_PS1.is_file(), f"{_GUARD_PS1} 不存在")
        self.assertTrue(_GUARD_SH.is_file(), f"{_GUARD_SH} 不存在")
        self.assertTrue(callable(bootstrap_core._is_windows_apps_stub))
        self.assertTrue(callable(_autoclaude_is_stub))

    def test_case_table_is_ascii_and_delimiter_safe(self) -> None:
        """樣本必須是 ASCII 且不含 `|`——否則檔案往返／輸出解析會靜默吃掉樣本。"""
        for case, _exp, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                case.encode("ascii")  # 非 ASCII 直接拋 UnicodeEncodeError
                self.assertNotIn("|", case, "樣本不得含 `|`（驅動器輸出的欄位分隔符）")
                self.assertNotIn("\n", case)
                # R68：CR 同樣是行終止符的一半。樣本表本身不得含 CR，`_parse_verdicts`
                # 才能把「判定行裡出現 CR」無歧義地判成行尾汙染而非樣本內容。
                self.assertNotIn("\r", case)

    def test_case_table_has_both_verdicts(self) -> None:
        """表本身必須雙向有樣本——全 True（或全 False）的表對「永遠回同一個值」的
        壞實作零鑑別力。"""
        verdicts = {exp for _c, exp, _w in _VERDICT_CASES}
        self.assertEqual(verdicts, {True, False}, "樣本表必須同時含排除與不排除兩類")


class TestVerdictParsingIsNewlineTransparent(unittest.TestCase):
    """🔴 R68 迴歸鎖：判定行的解析不得被行尾形態左右。

    病灶（windows-compat-ci 首度在真 Windows 跑 `tools/tests/` 時炸出的 3 筆紅）：
    樣本檔在 Windows 被 `write_text` 的預設 `newline` 翻成 CRLF ⇒ bash `read -r` 只斷
    LF、把 `\\r` 留在 `$line` ⇒ 判定行變成 `V|<輸入>\\r|STUB` ⇒ `subprocess(text=True)`
    的 universal newlines 又把那個孤立 CR 翻成 `\\n`、一行裂成兩截殘行 ⇒ 11 筆樣本
    「全數消失」，而失敗訊息只能說「樣本被吃掉」，完全指不出 CR。

    本 class 對 `_parse_verdicts` 純函式釘死三條性質（不需要 bash／PowerShell，
    任何平台都跑）。三條缺一即代表解析層又對換行敏感了。
    """

    # 刻意含一筆帶反斜線的樣本：真實表上的樣本幾乎都是 Windows 路徑。
    _CASES = ("A/x", "B\\y")

    def test_crlf_terminated_lines_parse_identically_to_lf(self) -> None:
        """CRLF 是**合法行終止符**（PowerShell 在 Windows 上的 `Write-Output` 就輸出
        CRLF），必須與 LF 版本解析出完全相同的結果；否則 PS 側會整批誤判為樣本被
        吃掉——那正是「只把 text=True 拿掉、卻沒處理行尾 CR」會踩到的反向坑。"""
        lf = "".join(f"V|{c}|STUB\n" for c in self._CASES)
        crlf = lf.replace("\n", "\r\n")
        self.assertEqual(
            _parse_verdicts(crlf, self._CASES),
            _parse_verdicts(lf, self._CASES),
        )

    def test_cr_inside_a_field_fails_loud_and_names_cr(self) -> None:
        """CR 卡在欄位中間＝樣本在送進生產函式的路上被行尾汙染，判定不是對表上那個
        字串做的。必須 fail loud 並**指名 CR**：默默剝掉是假綠，報「樣本被吃掉」則是
        把查案方向指往錯的地方。"""
        polluted = "".join(f"V|{c}\r|STUB\n" for c in self._CASES)
        with self.assertRaises(AssertionError) as ctx:
            _parse_verdicts(polluted, self._CASES)
        self.assertIn("CR", str(ctx.exception))

    def test_genuinely_eaten_sample_still_reports_eaten(self) -> None:
        """🔴 不得讓原訊息退化：真的少報一筆樣本（與 CR 無關）時，仍必須是原本那句
        「驅動器把某些樣本吃掉了…假綠」，並指名缺的是哪一筆。新增的 CR 檢查是**加在
        前面的更精準診斷**，不是取代這道有牙的自檢。"""
        partial = f"V|{self._CASES[0]}|STUB\n"
        with self.assertRaises(AssertionError) as ctx:
            _parse_verdicts(partial, self._CASES)
        message = str(ctx.exception)
        self.assertIn("吃掉", message)
        self.assertIn("假綠", message)
        self.assertIn(repr(self._CASES[1]), message)


class TestPythonSideVerdicts(unittest.TestCase):
    """兩份 Python 實作（無外部相依，任何平台都實跑）逐筆符合判準。"""

    def test_bootstrap_core_matches_criterion(self) -> None:
        for case, expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    bootstrap_core._is_windows_apps_stub(case), expected,
                    f"tools/bootstrap_core.py::_is_windows_apps_stub 判定與判準不符（{why}）",
                )

    def test_autoclaude_pre_run_validator_matches_criterion(self) -> None:
        for case, expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    _autoclaude_is_stub(case), expected,
                    "AutoClaude/autoclaude/execution/pre_run_validator.py::"
                    f"_is_windows_apps_alias_stub 判定與判準不符（{why}）",
                )


@unittest.skipIf(_pwsh_exe() is None, "需要 powershell/pwsh")
class TestPowerShellSideVerdicts(unittest.TestCase):
    """🔴 R67 B3 迴歸鎖：真的起 PowerShell 執行 `Test-IsRealPython`。

    退回 `-notlike '*\\WindowsApps\\*'`（或任何要求分隔符為反斜線的寫法）即紅。
    """

    def _ps_verdicts(self) -> dict[str, bool]:
        with tempfile.TemporaryDirectory() as td:
            samples = _write_verdict_samples(td)
            script = Path(td) / "verdicts.ps1"
            script.write_text(
                _PS_VERDICT_DRIVER.format(
                    guard=_GUARD_PS1.as_posix(), samples=samples.as_posix()
                ),
                encoding="utf-8",
            )
            proc = _run_verdict_driver(
                [
                    _pwsh_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(script),
                ],
                timeout=120,
            )
        self.assertEqual(
            proc.returncode, 0,
            f"PowerShell 執行失敗（rc={proc.returncode}）：{proc.stdout}\n{proc.stderr}",
        )
        return _parse_verdicts(proc.stdout, _case_inputs())

    def test_powershell_matches_criterion(self) -> None:
        verdicts = self._ps_verdicts()
        for case, expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    verdicts[case], expected,
                    f"tools/lib/WindowsAppsGuard.ps1::Test-IsRealPython 判定與判準不符"
                    f"（{why}）：is_stub={verdicts[case]}，應為 {expected}——"
                    "與另三份實作相反裁決即 R67 B3 迴歸",
                )

    def test_powershell_agrees_with_both_python_impls(self) -> None:
        """四方等值的 PS↔Python 那兩條邊（不經判準常數，直接比對兩份實作的輸出）。"""
        verdicts = self._ps_verdicts()
        for case, _expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    verdicts[case], bootstrap_core._is_windows_apps_stub(case),
                    f"PS 與 bootstrap_core 對同一輸入相反裁決（{why}）",
                )
                self.assertEqual(
                    verdicts[case], _autoclaude_is_stub(case),
                    f"PS 與 pre_run_validator 對同一輸入相反裁決（{why}）",
                )


@unittest.skipUnless(_bash_exe(), "本機找不到可用 bash，略過 bash 側判定")
class TestBashSideVerdicts(unittest.TestCase):
    """真的起 bash 執行 `is_real_python_candidate`（shadow `command` builtin）。"""

    def _bash_verdicts(self) -> dict[str, bool]:
        with tempfile.TemporaryDirectory() as td:
            samples = _write_verdict_samples(td)
            proc = _run_verdict_driver(
                [
                    _bash_exe(), "-c", _BASH_VERDICT_DRIVER,
                    "bash", str(_GUARD_SH), str(samples),
                ],
                timeout=60,
            )
        self.assertEqual(
            proc.returncode, 0,
            f"bash 執行失敗（rc={proc.returncode}）：{proc.stdout}\n{proc.stderr}",
        )
        return _parse_verdicts(proc.stdout, _case_inputs())

    def test_bash_matches_criterion(self) -> None:
        verdicts = self._bash_verdicts()
        for case, expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    verdicts[case], expected,
                    "tools/lib/windowsapps_guard.sh::is_real_python_candidate 判定與"
                    f"判準不符（{why}）：is_stub={verdicts[case]}，應為 {expected}",
                )

    def test_bash_agrees_with_both_python_impls(self) -> None:
        verdicts = self._bash_verdicts()
        for case, _expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                self.assertEqual(
                    verdicts[case], bootstrap_core._is_windows_apps_stub(case),
                    f"bash 與 bootstrap_core 對同一輸入相反裁決（{why}）",
                )
                self.assertEqual(
                    verdicts[case], _autoclaude_is_stub(case),
                    f"bash 與 pre_run_validator 對同一輸入相反裁決（{why}）",
                )


@unittest.skipUnless(_bash_exe(), "本機找不到可用 bash，略過行尾紀律端到端驗證")
class TestBashDriverEndToEndNewlineDiscipline(unittest.TestCase):
    """🔴 R68 迴歸鎖（端到端，且**任何平台都跑得動**）：把 Windows 上的病灶鏈在本機
    原樣重放——樣本檔寫成 CRLF，其餘全走真實 bash 驅動器與真實解析層。

    為何本機就足以證明：CRLF 樣本檔是整條鏈**唯一**的平台變因（Windows 的
    `write_text` 行尾翻譯造成），其後每一段——bash `read -r` 只斷 LF、`printf` 原樣
    輸出、Python 側解碼——在 macOS／Linux 上行為相同。故把那個變因手動注入，本機
    重現出的失敗形態即與 windows-compat-ci 上實測到的一致。
    """

    def _drive(self, samples_bytes: bytes) -> str:
        with tempfile.TemporaryDirectory() as td:
            samples = Path(td) / "verdict_cases.txt"
            samples.write_bytes(samples_bytes)
            proc = _run_verdict_driver(
                [
                    _bash_exe(), "-c", _BASH_VERDICT_DRIVER,
                    "bash", str(_GUARD_SH), str(samples),
                ],
                timeout=60,
            )
        self.assertEqual(
            proc.returncode, 0,
            f"bash 執行失敗（rc={proc.returncode}）：{proc.stdout}\n{proc.stderr}",
        )
        return proc.stdout

    def test_crlf_samples_are_diagnosed_as_cr_not_as_eaten_samples(self) -> None:
        """CRLF 樣本檔 ⇒ 解析層必須指名 CR。若哪天有人把 `text=True` 加回
        `_run_verdict_driver`，universal newlines 會把 CR 翻成換行、訊息退回含糊的
        「樣本被吃掉」，本條即紅。"""
        stdout = self._drive(("\r\n".join(_case_inputs()) + "\r\n").encode("ascii"))
        with self.assertRaises(AssertionError) as ctx:
            _parse_verdicts(stdout, _case_inputs())
        self.assertIn("CR", str(ctx.exception))

    def test_written_samples_are_lf_only_and_round_trip_verbatim(self) -> None:
        """正向對照，鎖住寫入側的修法：`_write_verdict_samples` 實際寫出的位元組不得
        含 CR，且每一筆樣本都要逐字原樣回得來。若有人把 `write_bytes` 改回
        `write_text(...)`（`newline` 預設＝平台行尾），本條在 Windows 上直接紅。"""
        with tempfile.TemporaryDirectory() as td:
            written = _write_verdict_samples(td).read_bytes()
        self.assertNotIn(b"\r", written, "樣本檔不得含 CR——行尾必須硬編碼 LF")
        self.assertEqual(
            set(_parse_verdicts(self._drive(written), _case_inputs())),
            set(_case_inputs()),
        )


@unittest.skipUnless(
    _pwsh_exe() is not None and _bash_exe(),
    "需要同時有 PowerShell 引擎與可用 bash 才能一次比齊四方",
)
class TestFourWayVerdictParity(unittest.TestCase):
    """四方一次比齊：任兩份實作對同一輸入給出不同裁決即紅（含判準本身）。

    上面各 class 逐份對「判準常數」比對；本 class 直接兩兩比對**實作彼此**——判準
    常數若哪天被人跟著壞掉的實作一起改（「改測試讓它綠」的典型手法），逐份比對會
    一起變綠，而本 class 仍會抓到四方之間的分歧。
    """

    def test_all_four_implementations_agree_on_every_case(self) -> None:
        ps = TestPowerShellSideVerdicts()._ps_verdicts()
        sh = TestBashSideVerdicts()._bash_verdicts()
        for case, expected, why in _VERDICT_CASES:
            with self.subTest(case=case, why=why):
                verdicts = {
                    "WindowsAppsGuard.ps1": ps[case],
                    "windowsapps_guard.sh": sh[case],
                    "bootstrap_core.py": bootstrap_core._is_windows_apps_stub(case),
                    "pre_run_validator.py": _autoclaude_is_stub(case),
                }
                self.assertEqual(
                    len(set(verdicts.values())), 1,
                    f"四份實作對同一輸入裁決分歧（{why}）：{verdicts}",
                )
                self.assertEqual(
                    set(verdicts.values()), {expected},
                    f"四方雖一致但與判準不符（{why}）：{verdicts}，判準={expected}",
                )


class TestTrackedFilesScanSurfaceCoversUntracked(unittest.TestCase):
    """DEF-101-752 站點覆蓋（問題 3，永久回歸鎖）：`_tracked_files()` 的 union 邏輯
    必須真的把 `-o --exclude-standard`（untracked-not-ignored）那一次 `git ls-files`
    呼叫的結果併進最終回傳值，不是只呼叫了卻沒接住。此前的驗證手法是「注入探針檔案
    → 確認變紅 → 刪除探針 → 確認變綠」，探針沒有留下，帳本只留文字記載——本 class
    把它機械化、常駐化，不依賴事後人工操作。

    手法：`unittest.mock.patch("subprocess.run")` 讓兩次底層 `git ls-files` 呼叫各自
    回傳可控的假輸出（依 argv 是否帶 `-o` 分流 tracked-only 呼叫 vs untracked 呼叫），
    不需要真的建立磁碟上的 disposable git repo。
    """

    @staticmethod
    def _fake_run(tracked_line: str, untracked_line: str):
        def _run(argv, *args, **kwargs):
            stdout = untracked_line if "-o" in argv else tracked_line
            return subprocess.CompletedProcess(argv, 0, stdout=stdout + "\n", stderr="")
        return _run

    def test_untracked_not_ignored_hit_is_included_in_the_final_scan_surface(self) -> None:
        with mock.patch(
            "subprocess.run",
            side_effect=self._fake_run("probe_tracked.py", "probe_untracked_only.py"),
        ):
            rels = _tracked_files("*.py")
        self.assertIn(
            "probe_tracked.py", rels, "tracked-only 呼叫的結果沒有被併進最終清單")
        self.assertIn(
            "probe_untracked_only.py", rels,
            "`-o --exclude-standard`（untracked-not-ignored）呼叫的結果沒有被併進"
            "最終清單——union 邏輯若退化成只認 tracked 呼叫，本測試會抓到",
        )


if __name__ == "__main__":
    unittest.main()
