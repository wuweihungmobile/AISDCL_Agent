#!/usr/bin/env python3
"""tools/lib/platform_utils.py 收斂止血鎖（R16 架構最佳化 — Architect 建議 A/E）。

本測試機械鎖住三件事：(1) `platform_utils` 模組本身 API 存在且行為正確（兩平台皆無條件包裝
`_init_utf8_streams()`，見 `test_hooks_stdin_utf8.py`）；(2) 8 個已知呼叫點不再各自定義它；(3)
`resolve_latest_name`／`resolve_latest_root`／`exclude_frozen_sdd_versions` 三函式 repo-wide 唯一
定義。不變量以「**每一個相依孤島內，各 helper 只准有一個定義點**」為界（`autoclaude` 為可獨立 pip
安裝套件，跨孤島各留一份＋以鎖釘住一致性），掃描面涵蓋 tracked ∪ untracked-not-ignored。立案沿革搬
至 Guard_Line_History_2.md〈R194 淨減法搬遷〉§118。  round-label-ok

執行：python3 -m unittest discover -s tools/tests -p "test_*.py" -v
"""
from __future__ import annotations

import ast
import inspect
import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from collections.abc import Mapping
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import platform_utils as m  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]

# 已知呼叫點（R16 收斂範圍）；新增第 9 份複製貼上時本清單需連同修復一併擴充，
# 檔案消失（改名/刪除）亦會被 test_known_call_sites_exist fail-loud 抓到。
_KNOWN_CALL_SITES = (
    "AutoClaude/tools/scaffold_sprint_section.py",
    "AutoClaude/tools/snapshot_sync.py",
    "AutoClaude/tools/hooks/check_lang.py",
    "AutoClaude/tools/hooks/loc_budget_check.py",
    "AutoClaude/tools/hooks/check_ps1_encoding.py",
    "AutoClaude/tools/hooks/check_sh_eol.py",
    "AutoClaude/tools/hooks/enforce_docs_path.py",
    "AutoClaude/tools/hooks/claude_md_freshness.py",
)

# 只比對「函式定義」而非呼叫（呼叫點理應保留 `_init_utf8_streams()` 這行）。
_DEF_RE = re.compile(r"^\s*def\s+_?init_utf8_streams\s*\(")

# R17 DEF-101-231 觀察點 1+2：同一輪新增的 tools/bootstrap_core.py /
# tools/integration_gate_core.py / AutoClaude/tools/run_act_core.py 三份核心，與
# 既有 tools/dev_start.py，全都各自重寫過一份 `os.name == "nt"` 判斷邏輯／
# 「Scripts/python.exe vs bin/python」判斷邏輯，從未 import platform_utils——
# 收斂為 is_windows() / os_label() / venv_python_path() 三個函式後，同款掃描
# 手法（機械掃描 `def <name>(` 是否第二次出現）追加鎖住這三個函式名。
_EXTRA_DEF_RES = {
    name: re.compile(rf"^\s*def\s+{re.escape(name)}\s*\(")
    for name in ("is_windows", "is_macos", "os_label", "venv_python_path")
}

# ── 相依孤島（R70／`DEF-101-751`）────────────────────────────────────────────
# 「孤島」＝一組**彼此可以合法 import、對外不行**的樹。本 repo 目前有兩個與平台判斷
# 有關的孤島：
#
#   root-shared ......... 根層 `tools/`（含 `tools/lib/`）、`AutoClaude/tools/`、
#                         `AISDLC_SDD/scripts/`、各 `.claude/hooks/`。這些是**護欄／
#                         載具層**，一律以 `sys.path.insert(root/"tools"/"lib")` 取用
#                         唯一真相源，且只依賴 stdlib（hook 腳本執行環境不保證有
#                         第三方套件——見 platform_utils.py 檔頭）。
#   autoclaude-package .. `AutoClaude/autoclaude/`。**可獨立 pip 安裝的套件**
#                         （`AutoClaude/pyproject.toml`；hatchling 未宣告
#                         `[tool.hatch.build]`，預設只打包與專案同名的 `autoclaude/`），
#                         根層 `tools/lib/` 不在 wheel 內 ⇒ 純 pip 安裝、脫離 monorepo
#                         checkout 的情境下 import 它必然 ModuleNotFoundError。
#                         反方向同樣不可行：讓 `tools/lib/` 改 import `autoclaude`
#                         會把 pydantic 拉進 hook／AISDLC_SDD CI 的 import graph，
#                         正是 R68 讓 `aisdlc-sdd-ci` 恆紅的那個形態（見
#                         AISDLC_SDD/scripts/tests/test_cross_subproject_import_isolation.py）。
#
# ⇒ 兩島各留一份定義是**結構必然**，不是偷懶；本 repo 對同款情形早有既定解法與判例
#   （`DEF-101-295`：`autoclaude/utils/logger.py` 的 NTFS 判準與根層三處各留一份，
#   一致性由 `tools/tests/test_windows_forbidden_filename_parity.py` 鎖住）。
#   決策記錄見 `docs/04_planning/ADR/ADR-XPLAT-003-…md` §7。
_ROOT_ISLAND = "root-shared"
_AUTOCLAUDE_ISLAND = "autoclaude-package"

#: 孤島判定用的路徑前綴（唯一需要判定的邊界；其餘一律歸 root-shared，故「落在兩島
#: 之外的新樹」不會被靜默放行——它會被算進 root-shared 而成為該島的第二個定義點 ⇒ 紅）。
_AUTOCLAUDE_PACKAGE_PREFIX = "AutoClaude/autoclaude/"

_PLATFORM_UTILS_SSOT = "tools/lib/platform_utils.py"
_PLATFORM_CAPS_SSOT = "AutoClaude/autoclaude/utils/platform_caps.py"

#: helper 名 → {孤島: 該島唯一真相源}。孤島**沒有列在此處**的 helper 一個都不准定義
#: （例：`os_label` 不在 autoclaude-package 島 ⇒ 該島出現 `def os_label(` 即紅）。
_HELPER_ISLAND_SSOT: dict[str, dict[str, str]] = {
    "is_windows": {_ROOT_ISLAND: _PLATFORM_UTILS_SSOT, _AUTOCLAUDE_ISLAND: _PLATFORM_CAPS_SSOT},
    "is_macos": {_ROOT_ISLAND: _PLATFORM_UTILS_SSOT, _AUTOCLAUDE_ISLAND: _PLATFORM_CAPS_SSOT},
    "os_label": {_ROOT_ISLAND: _PLATFORM_UTILS_SSOT},
    "venv_python_path": {_ROOT_ISLAND: _PLATFORM_UTILS_SSOT},
}


def island_of(rel: str) -> str:
    """repo 相對路徑 → 所屬相依孤島（純函式，供合成注入自證共用）。"""
    return _AUTOCLAUDE_ISLAND if rel.startswith(_AUTOCLAUDE_PACKAGE_PREFIX) else _ROOT_ISLAND


def island_violations(helper: str, hits: list[str]) -> list[str]:
    """挑出「不是自己所屬孤島唯一真相源」的定義點（純函式，不碰磁碟）。

    兩種違規形態各對應一個真實風險：
      1. 島內第二個定義點（`rel != 該島 SSOT`）——即 R17 原本要防的複製貼上復發，
         只是判定範圍由「全 repo」收斂為「島內」。
      2. 該島根本不該有這個 helper（`ssot_by_island.get(island) is None`）——防
         「在 autoclaude 套件裡多寫一個 `os_label`」這種擴散。
    """
    ssot_by_island = _HELPER_ISLAND_SSOT[helper]
    bad: list[str] = []
    for rel in hits:
        expected = ssot_by_island.get(island_of(rel))
        if expected is None or rel != expected:
            bad.append(rel)
    return bad

# R66 DEF-101-629：ADR-XPLAT-002 §5 Phase 2-C 驗收判準③ 的機械化——
# `tools/lib/sdd_latest.py`（Phase 2-C／2-D，`DEF-101-624`）收斂了 10 份消費者
# 各自的 LATEST 版本解析／凍結版本 regex 樣板，此三個函式同樣只應定義一處；
# 任一消費者若復發自帶定義（即便邏輯不同），本鎖須紅。
_SDD_LATEST_DEF_RES = {
    name: re.compile(rf"^\s*def\s+{re.escape(name)}\s*\(")
    for name in ("resolve_latest_name", "resolve_latest_root", "exclude_frozen_sdd_versions")
}


def _git_py_paths(*extra_args: str, root: Path | None = None) -> set[str]:
    """`git ls-files [extra_args] -z -- "*.py"` 的相對路徑集合（rc 非零即硬錯）。

    🔴 `root` 存在的唯一理由（R85／QA-06）：`TestScanSurfaceCoversUntrackedFiles` 要造
    一支**真的 untracked 且違規**的 `.py` 才證明得了盲區已封，而此前它造在**共用 repo
    根**上 ⇒ 多包／多行程並行時互相看見對方的探針（QA 實測 traceback 裡的 pid 不是自己
    的行程）。探針改造在測試專屬的拋棄式 git repo 內，共用工作樹零足跡。
    """
    out = subprocess.run(
        ["git", "ls-files", *extra_args, "-z", "--", "*.py"],
        cwd=root or _REPO_ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=True,  # 非 UTF-8 終端下的 mojibake 防護
    ).stdout
    # `-z`：NUL 分隔，git 不做八進位 quote ⇒ 非 ASCII 路徑不需 core.quotepath 處理。
    return {p for p in out.split("\0") if p}


def _tracked_only_py_files(root: Path | None = None) -> list[str]:
    """R70 修**前**的掃描面（只認 tracked）。保留為具名函式的唯一理由：讓
    `TestScanSurfaceCoversUntrackedFiles` 能對「舊掃描面看不到／新掃描面看得到」
    做**同一支測試內的對照實測**，把盲區封閉這件事變成可驗證的斷言，而不是
    改完就沒人再證明的宣稱。除該對照組外，任何斷言都不得用它當掃描面。"""
    return sorted(_git_py_paths(root=root))


def _repo_py_files(root: Path | None = None) -> list[str]:
    """掃描面＝**tracked ∪ untracked-not-ignored** 的 `.py`（R70／`DEF-101-752`）。

    納入 untracked 的理由見檔頭②（新檔正是複製貼上最可能發生的地方；`-o --exclude-standard` 仍尊重
    `.gitignore`）。`_zzz_` 前綴排除：其他測試動態建立又刪除的合成暫存模組會與本函式產生 TOCTOU 競
    態，且從不是本鎖要驗的真實原始碼。兩段沿革（DEF-200-274 第六輪）搬至
    Guard_Line_History_2.md〈R186 淨減法搬遷〉§40。  round-label-ok
    """
    paths = _git_py_paths(root=root) | _git_py_paths("-o", "--exclude-standard", root=root)
    return sorted(p for p in paths if not Path(p).name.startswith("_zzz_"))


def _scan_repo_py_for(pattern: re.Pattern[str], root: Path | None = None) -> list[str]:
    """全 repo（tracked ∪ untracked-not-ignored 的 `.py`）機械掃描，回傳命中檔案的
    repo 相對路徑清單。

    掃描面曾名實不符（僅 `AutoClaude/` 與根層 `tools/` 兩棵樹，`AISDLC_SDD/`／`.claude/hooks/` 全
    在外），現為 `_repo_py_files()` 的 tracked ∪ untracked-not-ignored（`git ls-files`，追蹤檔天然
    排除 venv／快取）。讀不到的檔案一律**紅燈**（掃描面已縮小而縮小掉什麼無從得知），不得靜默跳
    過。R57／R70 沿革與實測搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§41。  round-label-ok
    """
    offenders: list[str] = []
    unreadable: list[str] = []
    for rel in _repo_py_files(root):
        try:
            text = ((root or _REPO_ROOT) / rel).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            unreadable.append(f"{rel}（{type(exc).__name__}）")
            continue
        for line in text.splitlines():
            if pattern.match(line):
                offenders.append(rel)
                break
    if unreadable:
        raise AssertionError(
            f"掃描面內的 .py 有 {len(unreadable)} 支讀不到，掃描面已縮小、本鎖無法"
            f"宣稱「全 repo 已掃」：{unreadable[:10]}"
            f"{' …' if len(unreadable) > 10 else ''}；常見成因：git mv 進行中／"
            "已 rm 未 stage（先完成或 `git checkout --`）、sparse checkout（本鎖需"
            "完整 checkout 才成立）、檔案權限"
        )
    return offenders


class TestPlatformUtilsApi(unittest.TestCase):
    def test_os_label_three_states(self) -> None:
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(m.os_label(), "windows")
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(m.os_label(), "mac")
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(m.os_label(), "linux")

    def test_is_windows_is_macos_is_posix(self) -> None:
        with mock.patch.object(sys, "platform", "win32"):
            self.assertTrue(m.is_windows())
            self.assertFalse(m.is_macos())
            self.assertFalse(m.is_posix())
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertFalse(m.is_windows())
            self.assertTrue(m.is_macos())
            self.assertTrue(m.is_posix())

    # 🔴 R75：下面三支取代原本的 `test_init_utf8_streams_wraps_on_{posix,windows}`。
    # 原斷言是 `assertIsInstance(sys.stdout, io.TextIOWrapper)`——那**釘住的是手法**
    # （「一定要換掉串流物件」），不是意圖（「兩個平台都必須變成 UTF-8/replace」）。
    # R75 去重把唯一實作改成「先就地 `.reconfigure()`、沒有該方法時才包 wrapper」，是先前
    # 兩份實作的嚴格聯集且對真實串流更安全（保留物件同一性與 line_buffering）；照原斷言
    # 會紅，但那是**斷言選錯了層次**，不是行為退化。故改為釘意圖：無論走哪條路徑，
    # 結果都必須是 UTF-8 ＋ `errors="replace"`。
    # 三支合起來覆蓋實作的三條分支（有 reconfigure／只有 buffer／兩者皆無），缺任一支
    # 都會讓另兩條分支可以悄悄壞掉。

    def _fake_std_pair(self, **attrs: object) -> tuple[object, object]:
        """造一對假串流；`spec` 明列屬性，避免 `mock.Mock` 自動長出 `reconfigure`
        （那正是「有 reconfigure」與「沒有 reconfigure」兩條分支分不開的原因）。"""
        return (mock.Mock(**attrs), mock.Mock(**attrs))

    def test_init_utf8_streams_forces_utf8_on_both_platforms(self) -> None:
        """R16 訂正的意圖不變、只是斷言換層次：POSIX 上也必須生效（不是 no-op）——
        `AutoClaude/tests/tools/hooks/test_hooks_stdin_utf8.py` 的
        `test_enforce_docs_path_blocks_chinese_path_under_cp950`
        證明呼叫端可在任何平台以 PYTHONIOENCODING 覆寫預設編碼，POSIX 若不強制改，
        阻斷級 hook 的中文錯誤訊息會被以覆寫編碼寫出而讀成亂碼。

        `errors="replace"` 是斷言的一部分而非細節：R74 的 P0 就是 `sys.stderr` 預設
        `errors='backslashreplace'`，中文指引在非 CJK codepage 降解成 `\\uXXXX` 字面。
        用假串流而非真實 sys.stdout/stderr，避免污染 pytest 自身的擷取機制。
        """
        # 先把委派解析好（`_stdio_utf8` 的 import **本身**就會套用一次——那是它的契約）。
        # 不先暖機的話，第一個 subTest 會量到「import 期那次 ＋ 委派呼叫那次」＝2 次，
        # 讓斷言變成在量「這支測試是不是第一個 import 它的人」而不是在量行為。
        m._stdio_utf8_impl()
        for platform in ("darwin", "win32", "linux"):
            with self.subTest(platform=platform):
                fake_stdout, fake_stderr = self._fake_std_pair()
                with mock.patch.object(sys, "platform", platform), \
                        mock.patch.object(sys, "stdout", fake_stdout), \
                        mock.patch.object(sys, "stderr", fake_stderr):
                    m.init_utf8_streams()
                for stream in (fake_stdout, fake_stderr):
                    stream.reconfigure.assert_called_once_with(
                        encoding="utf-8", errors="replace")

    def test_init_utf8_streams_wraps_when_stream_has_no_reconfigure(self) -> None:
        """回退路徑：沒有 `.reconfigure` 但有 `.buffer` 的串流仍必須被強制成 UTF-8。

        這一路正是去重前 8 支 AutoClaude hook 走的唯一路徑，保留它才叫「嚴格聯集」；
        少了它，遇到非 `TextIOWrapper` 的 stdout 時保護會靜默消失。
        """
        import io

        class _NoReconfigure:  # 刻意不是 Mock：Mock 會自動長出 reconfigure
            def __init__(self) -> None:
                self.buffer = io.BytesIO()

        fake_stdout, fake_stderr = _NoReconfigure(), _NoReconfigure()
        with mock.patch.object(sys, "stdout", fake_stdout), \
                mock.patch.object(sys, "stderr", fake_stderr):
            m.init_utf8_streams()
            for name in ("stdout", "stderr"):
                stream = getattr(sys, name)
                self.assertIsInstance(stream, io.TextIOWrapper, f"sys.{name} 未被包裝")
                self.assertEqual(stream.encoding, "utf-8")
                self.assertEqual(stream.errors, "replace")

    def test_init_utf8_streams_is_a_safe_noop_without_reconfigure_or_buffer(self) -> None:
        """`io.StringIO`（測試替身最常見的形態）兩者皆無 ⇒ 安全 no-op，不拋
        AttributeError。這是 `tools/_stdio_utf8.py` 原本以 `hasattr` 守門承諾的行為，
        去重後必須一字不差地保留（`tools/tests/test_stdio_utf8.py` 亦鎖同一條）。"""
        import io

        fake_stdout, fake_stderr = io.StringIO(), io.StringIO()
        self.assertFalse(hasattr(fake_stdout, "reconfigure"))
        self.assertFalse(hasattr(fake_stdout, "buffer"))
        with mock.patch.object(sys, "stdout", fake_stdout), \
                mock.patch.object(sys, "stderr", fake_stderr):
            m.init_utf8_streams()  # 不應拋例外
            self.assertIs(sys.stdout, fake_stdout, "no-op 路徑不得換掉串流物件")


# DEF-200-427：硬寫家目錄的三種形態＝`/ ".claude"`、`.joinpath(".claude"…)`、
# `os.path.join(expanduser("~"), ".claude"…)`（舊正則只認 `/`，hook 存根走 joinpath 而繞過）。
_HOME = r'(Path\.home\(\)|expanduser\("~"\)\))\s*(/\s*|\.joinpath\(\s*)'
_HARDWIRED = re.compile(_HOME + r'"\.claude"|expanduser\("~"\),\s*"\.claude"')
_HARDWIRED_JSON = re.compile(_HOME + r'"\.claude\.json"')
_FALLBACK_OK = re.compile(r"#\s*claude-home-fallback-ok:\s*\S")


def unexempted_home_sites(src: str, pattern: re.Pattern[str]) -> list[str]:
    """只判程式碼行：註解行與帶反引號的 docstring 史料不算站點；同行帶
    `# claude-home-fallback-ok: <理由>`（理由必填）明示豁免的也不算。"""
    return [ln for ln in src.splitlines()
            if "`" not in ln and not ln.lstrip().startswith("#") and pattern.search(ln)
            and not _FALLBACK_OK.search(ln)]


class TestClaudeHome(unittest.TestCase):
    """`claude_home()`（DEF-200-421）：`~/.claude` 設定目錄解析的單一真相源。

    立案：`tools/install_statusline.py::settings_path()` 早已認官方環境變數
    `CLAUDE_CONFIG_DIR`，但 `tools/probe/` 四個逐字稿站點各自硬寫
    `Path.home() / ".claude" / "projects"`，對同一個變數視而不見。本類只鎖
    `platform_utils.claude_home()` 本體的四種輸入組合；消費端有沒有真的接上
    由下面 `test_audit_session_project_transcript_dir_honors_the_ssot` 證明。
    """

    def test_explicit_home_wins(self) -> None:
        home = Path("/tmp/fake-home-def200421")
        self.assertEqual(m.claude_home(home), home / ".claude")

    def test_env_override_wins_over_default_home(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": td}):
                self.assertEqual(m.claude_home(), Path(td))

    def test_unset_env_falls_back_to_path_home(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(m.claude_home(), Path.home() / ".claude")

    def test_blank_env_is_treated_as_unset(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "   "}):
            self.assertEqual(m.claude_home(), Path.home() / ".claude")

    def test_claude_json_path_has_its_own_shape(self) -> None:
        """DEF-200-427：`.claude.json` 預設是 `~/.claude` 的**手足檔**，覆寫時才長在覆寫目錄**
        底下**——形狀與 `claude_home()` 不同，不能用 `claude_home() / ".claude.json"` 湊合。"""
        home = Path("/tmp/fake-home-def200427")
        with tempfile.TemporaryDirectory() as td:
            for label, env, arg, want in (
                    ("explicit-home", {"CLAUDE_CONFIG_DIR": td}, home, home / ".claude.json"),
                    ("override", {"CLAUDE_CONFIG_DIR": td}, None, Path(td) / ".claude.json"),
                    ("blank", {"CLAUDE_CONFIG_DIR": "  "}, None, Path.home() / ".claude.json"),
                    ("unset", {}, None, Path.home() / ".claude.json")):
                with self.subTest(label), mock.patch.dict(os.environ, env):
                    if not env:
                        os.environ.pop("CLAUDE_CONFIG_DIR", None)
                        self.assertNotEqual(m.claude_json_path(), m.claude_home() / ".claude.json")
                    self.assertEqual(m.claude_json_path(arg), want)

    def test_audit_session_project_transcript_dir_honors_the_ssot(self) -> None:
        """消費端證明：`tools/probe/audit_session.py::project_transcript_dir()` 真的
        接上 `claude_home()`，不是自己另留一份硬寫的 `Path.home() / ".claude"`。"""
        probe_dir = str(Path(__file__).resolve().parents[1] / "probe")
        if probe_dir not in sys.path:
            sys.path.insert(0, probe_dir)
        import audit_session as _audit_session  # noqa: PLC0415 — 隨用隨載，同既有慣例

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": td}):
                got = _audit_session.project_transcript_dir(_REPO_ROOT)
        self.assertEqual(
            got.parent, Path(td) / "projects",
            f"{got} 的父目錄不是 {Path(td) / 'projects'}——消費端沒有真的接上 SSOT")

    def test_every_transcript_consumer_names_the_ssot_and_no_hardwired_home(self) -> None:
        """其餘消費端（模組層常數／argparse 預設值／函式預設）沒有端到端呼叫面可注入，
        改以站點級靜態鎖釘住：來源必含 `claude_home()`，且不得再出現硬寫的
        `Path.home() / ".claude"`／`expanduser("~")) / ".claude"`（複審指出只鎖
        `audit_session` 一站，其餘三站與防污染檢查改回硬寫時測試矩陣抓不到）。joinpath／
        `os.path.join` 形態同判；不可達存根以同行 `# claude-home-fallback-ok: <理由>` 明示。"""
        consumers = (
            "tools/probe/audit_session.py", "tools/probe/causal_form_census.py",
            "tools/probe/reset_window_distribution.py", "tools/probe/shell_command_corpus.py",
            "tools/tests/test_doc_loc_baseline_freshness_r60.py",
            # DEF-200-427：非逐字稿站點（hook 的 settings 鏈／憑證檔／喚醒鏈測試的建目錄）。
            ".claude/hooks/context_budget_guard.py", "tools/lib/quota_meter.py",
            "tools/tests/test_wake_chain_halt_r278.py",
        )
        # DEF-200-427：`.claude.json` 是手足檔、字面不同（`_HARDWIRED` 認不得它）⇒ 另一列。
        sites = [(rel, "claude_home()", _HARDWIRED) for rel in consumers]
        sites.append(("tools/lib/endurance_env.py", "claude_json_path()", _HARDWIRED_JSON))
        for rel, call, pattern in sites:
            with self.subTest(consumer=rel):  # 各站點各自判：一站未落地不遮住其餘站點
                src = (_REPO_ROOT / rel).read_text(encoding="utf-8")
                # assertTrue 而非 assertIn：後者失敗時會把整支原始碼印進訊息。
                self.assertTrue(call in src, f"{rel} 沒有接上 {call} SSOT")
                self.assertEqual([], unexempted_home_sites(src, pattern),
                                 f"{rel} 仍有硬寫的家目錄站點")

    def test_a_hardwired_home_site_is_red_in_every_spelling_unless_marked(self) -> None:
        """DEF-200-427：舊正則只認 `/ ".claude"`，`.joinpath(".claude")`／`os.path.join(…)` 形態
        整個繞過（站點改回這些形態鎖不會紅）。未標記一律紅；同行明示豁免（理由必填）才放行。"""
        for src in ('Path.home() / ".claude"', 'Path.home().joinpath(".claude")',
                    'Path(os.path.expanduser("~")).joinpath(".claude", "x")',
                    'os.path.join(os.path.expanduser("~"), ".claude")'):
            with self.subTest(src=src):
                line = f"    return {src}"
                self.assertEqual(unexempted_home_sites(line, _HARDWIRED), [line])
                for mark, want in (("  # claude-home-fallback-ok: 存根", 0),
                                   ("  # claude-home-fallback-ok:", 1)):  # 沒寫理由不算
                    self.assertEqual(len(unexempted_home_sites(line + mark, _HARDWIRED)), want)
        json_line = '    return Path.home().joinpath(".claude.json")'
        self.assertEqual(unexempted_home_sites(json_line, _HARDWIRED_JSON), [json_line])

    def test_quota_meter_credentials_follow_the_config_dir(self) -> None:
        """`CREDENTIALS` 是 import 時求值的模組層常數 ⇒ 以私有名稱另載一份來量（模組層只有
        常數、無副作用），不 reload 別的測試與 `quota_gate` 都握著的那一份。"""
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_quota_meter_def200427", _REPO_ROOT / "tools" / "lib" / "quota_meter.py")
        fresh = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
                os.environ, {"CLAUDE_CONFIG_DIR": td}):
            spec.loader.exec_module(fresh)
            self.assertEqual(fresh.CREDENTIALS, Path(td) / ".credentials.json")

    def test_endurance_env_reads_claude_json_where_the_config_dir_says(self) -> None:
        """`autocompact_posture()` 稽核的 `.claude.json` 路徑跟著 `CLAUDE_CONFIG_DIR` 走；
        guard 以不讀任何真檔的替身注入，不碰真實家目錄。"""
        import endurance_env
        stub = mock.Mock(CC_WINDOW_ENV="CC_WINDOW_DEF200427", CC_WINDOW_KEY="autoCompactWindow")
        stub.settings_chain.return_value = []
        stub.settings_value.return_value = None
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
                os.environ, {"CLAUDE_CONFIG_DIR": td}):
            got = endurance_env.autocompact_posture(stub)["config_path"]
        self.assertEqual(got, str(Path(td) / ".claude.json"))


class TestNoDuplicateDefinitions(unittest.TestCase):
    def test_known_call_sites_exist(self) -> None:
        """清單本身不得腐化（檔案消失須 fail-loud，不得靜默縮小掃描面）。"""
        for rel in _KNOWN_CALL_SITES:
            self.assertTrue(
                (_REPO_ROOT / rel).is_file(), f"{rel} 不存在——清單需同步更新"
            )

    def test_call_sites_no_longer_define_init_utf8_streams(self) -> None:
        """8 個已知呼叫點不得再各自定義 `_init_utf8_streams`/`init_utf8_streams`
        （只允許 import 唯一真相源）——防未來又複製貼上出第 9 份。"""
        offenders: list[str] = []
        for rel in _KNOWN_CALL_SITES:
            path = _REPO_ROOT / rel
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
            ):
                if _DEF_RE.match(line):
                    offenders.append(f"{rel}:{lineno}: {line.strip()}")
        self.assertEqual(
            offenders,
            [],
            "以下檔案復發自行定義 _init_utf8_streams()——請改為 import "
            "tools/lib/platform_utils.init_utf8_streams：\n" + "\n".join(offenders),
        )

    def test_definition_exists_only_in_platform_utils(self) -> None:
        """全 repo 機械掃描：`def init_utf8_streams(` 只應出現在唯一真相源一處
        （tools/lib/platform_utils.py）。只釘選「命中檔案清單」而非行號——
        行號會隨模組內部改寫漂移，非本測試守護的契約。"""
        offenders = _scan_repo_py_for(_DEF_RE)
        self.assertEqual(
            offenders,
            ["tools/lib/platform_utils.py"],
            "init_utf8_streams 的定義只應出現在 tools/lib/platform_utils.py 一處；"
            f"實際命中：{offenders}",
        )

    def test_platform_judgment_helpers_have_one_definition_per_island(self) -> None:
        """R17 `DEF-101-231` 觀察點 1+2，R70 `DEF-101-751` 改寫射程：
        is_windows／is_macos／os_label／venv_python_path 這四個平台判斷 helper，
        在**每一個相依孤島內**只准有一個定義點。

        R17 原本寫的是「全 repo 一處」，R69 的 `ADR-XPLAT-003` 已把它推翻——
        `AutoClaude/autoclaude/` 是可獨立 pip 安裝的套件、結構上搆不到根層
        `tools/lib/`（見 `_HELPER_ISLAND_SSOT` 上方說明與 ADR §7）。改寫後的鎖
        對「島內第二個定義點」與「某島出現它不該有的 helper」兩種形態都須紅，
        `TestIslandInvariantIsNotAToothlessWhitelist` 以合成注入逐一自證。

        `tools/dev_start.py`、`tools/bootstrap_core.py`、
        `tools/integration_gate_core.py`、`AutoClaude/tools/run_act_core.py`
        四份核心（皆屬 root-shared 島）仍一律 import 呼叫、不得各自重寫第二份。
        """
        for name, pattern in _EXTRA_DEF_RES.items():
            with self.subTest(helper=name):
                hits = _scan_repo_py_for(pattern)
                self.assertEqual(
                    island_violations(name, hits),
                    [],
                    f"{name} 在某個相依孤島內出現了第二個定義點（或出現在不該有它的"
                    f"島）。各島唯一真相源＝{_HELPER_ISLAND_SSOT[name]}；實際命中："
                    f"{hits}。修法：同島者改 import 該島 SSOT；若你認為這是第三個"
                    "孤島，先更新 ADR-XPLAT-003 §7 再擴充 _HELPER_ISLAND_SSOT",
                )
                # 反方向的牙：SSOT 自己若不再定義（改名／regex 壞掉／檔案搬走），
                # 上面的斷言會「零違規」而全綠 ⇒ 恆綠空砲。此處要求每個宣告過的
                # 島 SSOT 都真的在命中集合裡。
                self.assertEqual(
                    sorted(set(hits)),
                    sorted(_HELPER_ISLAND_SSOT[name].values()),
                    f"{name} 的命中集合與宣告的島 SSOT 不符（少掉＝SSOT 已不定義它、"
                    f"本鎖成恆綠空砲；多出＝上一條斷言該抓到）；實際命中：{hits}",
                )

    def test_autoclaude_package_island_cannot_reach_root_tools_lib(self) -> None:
        """孤島邊界是**結構事實**，不是本檔的說法（R70 `DEF-101-751`）。

        本檔容許 `is_windows`／`is_macos` 存在兩份定義，唯一理由是
        `AutoClaude/autoclaude/`（可獨立 pip 安裝的套件）搆不到根層 `tools/lib/`。
        這個前提必須被機械看守：若哪天 `autoclaude/` 真的 import 了 `tools/lib/`
        的任一模組，前提就不成立、兩島應合併為一，屆時本鎖轉紅、逼人回來重新
        決策（並更新 ADR-XPLAT-003 §7），而不是讓雙份定義變成無人複查的既成事實。

        用 AST 而非字串比對：`autoclaude/utils/logger.py` 的**註解**逐字寫著
        「不可依賴 monorepo 根層 tools/lib/*.py」（`DEF-101-295` 的判例記錄），
        純文字掃描會把那句正確的說明誤判成違規。
        """
        lib_modules = sorted(
            p.stem for p in (_REPO_ROOT / "tools" / "lib").glob("*.py")
            if not p.stem.startswith("_")
        )
        # fail-loud 下限：glob 打空 ⇒ 禁用集合變空 ⇒ 本鎖恆綠空砲。
        self.assertGreaterEqual(
            len(lib_modules), 5,
            f"tools/lib/*.py 只取到 {lib_modules}，掃描面疑似縮小；集合若變空，"
            "本鎖會變成恆綠空砲，故此處硬錯不放行",
        )
        violations: list[str] = []
        for rel in _repo_py_files():
            if not rel.startswith(_AUTOCLAUDE_PACKAGE_PREFIX):
                continue
            try:
                tree = ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:  # 語法錯誤另有 pytest collection 把關
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                    names = [node.module]
                else:
                    continue
                for mod in names:
                    if mod.split(".")[0] in lib_modules:
                        violations.append(f"{rel}:{node.lineno} → {mod}")
        self.assertEqual(
            violations, [],
            "AutoClaude/autoclaude/（可獨立 pip 安裝的套件）import 了根層 tools/lib/ "
            "的模組：\n" + "\n".join(violations)
            + "\n這會讓純 pip 安裝、脫離 monorepo checkout 的情境 ModuleNotFoundError"
            "（同 DEF-101-295 判例）。若這是有意的架構變更，兩個相依孤島已合併，"
            "請同步刪除 platform_caps 的重複定義並更新 ADR-XPLAT-003 §7",
        )

    def test_sdd_latest_helpers_defined_only_in_sdd_latest(self) -> None:
        """R66 DEF-101-629（ADR-XPLAT-002 §5 Phase 2-C 驗收判準③ 補齊）：
        `resolve_latest_name`／`resolve_latest_root`／`exclude_frozen_sdd_versions`
        （Phase 2-C／2-D 收斂目標，`DEF-101-624`）同樣只應在
        `tools/lib/sdd_latest.py` 定義一處；10 個消費者
        （`tools/tests/test_bash32_compat.py` 等）若復發自行定義同名函式
        （即便邏輯改寫，只要函式名相同即視為違反「呼叫端改 import、不留第二份
        定義」的收斂契約），本鎖須紅——即 ADR 原始驗收判準③「任一消費者改回
        自帶 `_latest_root`」的機械化版本。"""
        for name, pattern in _SDD_LATEST_DEF_RES.items():
            offenders = _scan_repo_py_for(pattern)
            self.assertEqual(
                offenders,
                ["tools/lib/sdd_latest.py"],
                f"{name} 的定義只應出現在 tools/lib/sdd_latest.py 一處；"
                f"實際命中：{offenders}",
            )


class TestIslandInvariantIsNotAToothlessWhitelist(unittest.TestCase):
    """鎖的鎖（R70 `DEF-101-751`）：證明「每島一個定義點」不是把 `platform_caps.py`
    加進白名單了事。

    白名單與孤島不變量的差別在**注入第三個定義點時會不會紅**：白名單只要再加一筆
    條目就放行，孤島不變量則不論加在哪一島都是違規。下面用合成路徑清單直接餵純函式
    `island_violations()`，兩個方向各鎖一次；不碰磁碟，故不受當下工作樹狀態影響。
    """

    _ROOT_SSOT = _PLATFORM_UTILS_SSOT
    _CAPS_SSOT = _PLATFORM_CAPS_SSOT

    def test_current_shape_is_clean(self) -> None:
        """對照組：兩島各一個定義點＝零違規（否則下面的注入測試證明不了任何事）。"""
        self.assertEqual(
            island_violations("is_windows", [self._ROOT_SSOT, self._CAPS_SSOT]), []
        )
        self.assertEqual(island_violations("os_label", [self._ROOT_SSOT]), [])

    def test_third_definition_inside_root_island_is_flagged(self) -> None:
        """根層孤島內再加第三個定義點 → 必須紅（R17 原本要防的複製貼上復發）。"""
        for injected in (
            "tools/dev_start.py",              # 曾真的自帶過一份（DEF-101-231）
            "tools/bootstrap_core.py",
            "AutoClaude/tools/run_act_core.py",  # AutoClaude 的**護欄層**仍屬根層孤島
            "AISDLC_SDD/scripts/sdd_version.py",
            "some_brand_new_tree/helper.py",   # 兩島之外的新樹一律歸 root-shared ⇒ 仍紅
        ):
            with self.subTest(injected=injected):
                self.assertEqual(
                    island_violations(
                        "is_windows", [self._ROOT_SSOT, self._CAPS_SSOT, injected]
                    ),
                    [injected],
                )

    def test_third_definition_inside_autoclaude_island_is_flagged(self) -> None:
        """AutoClaude 孤島（`AutoClaude/autoclaude/`）內再加第三個定義點 → 必須紅。

        這正是 R69 若有本鎖就會當場被抓到的形態：`platform_caps.py` 之外的任何
        `autoclaude/` 模組復發自帶平台判斷（`evaluator.py` 與 `pty_wrapper.py`
        改前就是各自一份，見 ADR-XPLAT-003 §1）。
        """
        for injected in (
            "AutoClaude/autoclaude/execution/evaluator.py",
            "AutoClaude/autoclaude/perception/pty_wrapper.py",
            "AutoClaude/autoclaude/utils/notifier.py",
        ):
            with self.subTest(injected=injected):
                self.assertEqual(
                    island_violations(
                        "is_windows", [self._ROOT_SSOT, self._CAPS_SSOT, injected]
                    ),
                    [injected],
                )

    def test_helper_not_owned_by_an_island_is_flagged_there(self) -> None:
        """`os_label`／`venv_python_path` 不屬於 autoclaude 孤島 ⇒ 出現在該島即紅
        （防「反正那邊也有一份平台模組」式的擴散）。"""
        self.assertEqual(
            island_violations("os_label", [self._ROOT_SSOT, self._CAPS_SSOT]),
            [self._CAPS_SSOT],
        )

    def test_island_classification_boundary(self) -> None:
        """孤島判定只認 `AutoClaude/autoclaude/` 前綴：AutoClaude 的**護欄層**
        （`AutoClaude/tools/`）屬 root-shared——它確實以 sys.path 取用根層 SSOT
        （見 `AutoClaude/tools/run_act_core.py`），把它劃進套件島會誤放行。"""
        self.assertEqual(island_of("AutoClaude/autoclaude/utils/platform_caps.py"),
                         _AUTOCLAUDE_ISLAND)
        self.assertEqual(island_of("AutoClaude/tools/run_act_core.py"), _ROOT_ISLAND)
        self.assertEqual(island_of("AutoClaude/tests/test_evaluator_kill_tree.py"), _ROOT_ISLAND)
        self.assertEqual(island_of("tools/lib/platform_utils.py"), _ROOT_ISLAND)


class TestScanSurfaceCoversUntrackedFiles(unittest.TestCase):
    """掃描面盲區封閉鎖（R70 `DEF-101-752`）——本輪最有價值的一筆證據的機械化。

    事故沿革搬至 Guard_Line_History_2.md〈R194 淨減法搬遷〉§120。  round-label-ok

    本鎖造一支真的 untracked（且非 ignored）的違規 `.py`，同一支測試內對照兩個
    掃描面：修前的 tracked-only 看不到它／修後的看得到且判紅。缺任一半都證明不了
    「盲區已封」——只證明「現在掃得到」的話，掃描面被改回去時本鎖不會說話。

    🔴 探針造在**測試專屬的拋棄式 git repo** 內，共用工作樹零足跡（並行時別的行程掃到我的探針而互
    相污染，在結構上不可能）。立案沿革（R85／QA-06）搬至
    Guard_Line_History_2.md〈R194 淨減法搬遷〉§119。  round-label-ok
    """

    def test_untracked_offender_is_invisible_to_old_surface_and_caught_by_new(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            # 需要一支 tracked 檔，tracked-only 那一面才不是「空集合當然看不到」的假綠。
            (root / "tracked_noise.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "tracked_noise.py"], cwd=root, check=True)

            rel = "probe_pkg/probe_platform_helper.py"
            (root / "probe_pkg").mkdir()
            (root / rel).write_text(
                "# R70 掃描面盲區探針（拋棄式 repo 內，共用工作樹零足跡）\n"
                "def is_windows():\n"
                "    return False\n",
                encoding="utf-8",
            )
            # 前置條件：探針確實是 untracked 且未被 .gitignore 排除，否則本測試
            # 證明的東西與事故形態不同（fail-loud，不靜默 skip）。
            self.assertIn(rel, _git_py_paths("-o", "--exclude-standard", root=root),
                          f"{rel} 未被 git 視為 untracked-not-ignored——探針失效")

            # ① 修**前**的掃描面：看不到它 ＝ 盲區的實測憑證
            old = _tracked_only_py_files(root)
            self.assertIn("tracked_noise.py", old,
                          "tracked-only 掃描面連 tracked 檔都看不到 ⇒ 下一條會是假綠")
            self.assertNotIn(
                rel, old,
                "tracked-only 掃描面竟看得到未追蹤檔——本鎖賴以成立的前提不成立",
            )
            # ② 修**後**的掃描面：看得到，且被孤島不變量判為違規（根層第二個定義點）
            hits = _scan_repo_py_for(_EXTRA_DEF_RES["is_windows"], root)
            self.assertIn(rel, hits, "擴面後仍掃不到未追蹤的違規檔——盲區未封")
            self.assertIn(
                rel, island_violations("is_windows", hits),
                "未追蹤的違規檔進了掃描面卻沒被判違規——擴面白做",
            )
        # 🔴 共用工作樹零足跡：本測試不得在 repo 根留下任何 `_scan_surface_probe_*`。
        self.assertEqual(
            sorted(p.name for p in _REPO_ROOT.glob("_scan_surface_probe_*")), [],
            "repo 根出現探針目錄——本測試已改為拋棄式 repo，這代表舊形態被改回去了")


# ══════════════════════════════════════════════════════════════════════════════
# R74：島模型對「**行內語句**複本」結構性全盲 —— 先讓它可量測並上棘輪
# ══════════════════════════════════════════════════════════════════════════════
# 🔴 缺陷本體：本檔的比對式一律是 `^\s*def <name>\(`（`_EXTRA_DEF_RES`／
# `_SDD_LATEST_DEF_RES`／`_HELPER_ISLAND_SSOT`），只認**函式定義**形態。於是同一份
# 知識若以「行內語句」複製，島模型一個都看不到——而本 repo 最常被複製的正是這種：
# 有一支公認的共用入口（`import _stdio_utf8`，R74 實測 15 支消費者），但仍有檔案直接寫
# `sys.stdout.reconfigure(encoding="utf-8", ...)` 就地重做一次。
#
# 🔴 R75 訂正：`_stdio_utf8` 與 `platform_utils.init_utf8_streams` 曾是兩個各自宣稱 SSOT 的家，已
# 去重（唯一實作＝`tools/lib/platform_utils.py`，`_stdio_utf8` 委派同一函式物件），並補
# `TestR75StdioUtf8HasOneImplementation` 讓兩把鎖互相看見；訂正原文搬至
# Guard_Line_History_2.md〈R186 淨減法搬遷〉§42。  round-label-ok
#
# 誠實劃界（本輪刻意**不**收斂，只讓它可量測）：
#   · 有些行內複本是**合法的**——`tools/_stdio_utf8.py` 自己、以及刻意驗證行為的鎖
#     （`test_subprocess_encoding_hygiene.py`）、以及測試 fixture 的假 CLI。故判準是
#     **shrink-only 棘輪**而不是「零容忍」：現況凍結，只准變少。
#   · 判準釘的是**本輪實測值**而非任何轉述的數字（診斷階段的「43 份 vs 19 個」轉述實測不複現；逐項
#     實測搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§43）。  round-label-ok
_INLINE_STDIO_RE = re.compile(r"(?:sys\.)?std(?:out|err)\s*\.\s*reconfigure\s*\(")
#: 🔴 R75：**唯一實作**所在（`reconfigure_stdio_utf8`，import 期即生效）。
#: 選它而非 `tools/lib/platform_utils.py` 的理由＝**可搬遷契約**（見該檔檔頭與下方
#: `test_the_ssot_survives_being_copied_out_of_the_repo`）。
_STDIO_IMPL_REL = "tools/_stdio_utf8.py"
#: 委派方（公開名 `init_utf8_streams` 沿用，8 支 AutoClaude hook／工具的呼叫端不動）。
_STDIO_DELEGATE_REL = "tools/lib/platform_utils.py"
_STDIO_SSOT_REL = _STDIO_IMPL_REL  # 沿用舊名（訊息文字與既有斷言引用它）
_STDIO_SSOT_IMPORT_RE = re.compile(r"^\s*import\s+_stdio_utf8\b", re.M)
#: 走委派那個公開名的消費者。
_STDIO_DELEGATE_IMPORT_RE = re.compile(r"^\s*from\s+platform_utils\s+import\b", re.M)

#: 行內複本的 shrink-only 棘輪：{檔案: 該檔命中數}。**只准變少**。
#: 新增一處行內複本（不論在哪一島）即紅，訊息指路 `import _stdio_utf8`。
_FROZEN_INLINE_STDIO_SITES: dict[str, int] = {
    "AISDLC_SDD/scripts/agent_template_lint.py": 1,
    "AutoClaude/tests/fixtures/dummy_cli.py": 2,
    "tools/tests/test_subprocess_encoding_hygiene.py": 1,
}


def _read_scanned(rel: str) -> str:
    """讀掃描面內的一支 `.py`；讀不到即 fail-loud（比照 `_scan_repo_py_for`：靜默跳過
    等於掃描面無聲縮小，而縮小掉什麼無從得知）。"""
    try:
        return (_REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise AssertionError(
            f"掃描面內的 {rel} 讀不到（{type(exc).__name__}）⇒ 掃描面已縮小，"
            "本棘輪的凍結值不再有意義") from exc


#: 唯一實作的住址 ＋ 判準的**定義側**（本檔）——只有這兩者不算「複本」。
#: 🔴 委派方（`tools/lib/platform_utils.py`）**刻意不在此列**：它只准委派、不准自帶機制，
#: 一旦有人在那裡再寫一份就必須被算進棘輪而轉紅。
#: 本檔是判準的定義側（樣式字面 ＋ 判準自檢樣本各命中數次），把定義側算進使用側會讓
#: 判準自我循環——同 `sc7_every_used_scan_code_is_defined` 刻意排除維度表自己的理由。
_SELF_REL = Path(__file__).resolve().relative_to(_REPO_ROOT).as_posix()
#: 重現 GitHub Windows 主控台（cp1252）的那一支：做的是「強制 UTF-8」的反面，改用唯一實作就失去
#: 它存在的目的，所以不算複本。只准設 cp1252，由 `test_the_runner_console_only_forces_cp1252` 釘住。
_STDIO_RUNNER_CONSOLE_REL = "tools/lib/autopilot/ci_console/sitecustomize.py"
_STDIO_LEGIT_HOMES = frozenset({_STDIO_IMPL_REL, _SELF_REL, _STDIO_RUNNER_CONSOLE_REL})


def inline_stdio_sites() -> dict[str, int]:
    """全掃描面（含 untracked）的行內 stdio-UTF-8 複本；SSOT 自己不算。"""
    out: dict[str, int] = {}
    skip = set(_STDIO_LEGIT_HOMES)
    for rel in _repo_py_files():
        if rel in skip:
            continue
        hits = len(_INLINE_STDIO_RE.findall(_read_scanned(rel)))
        if hits:
            out[rel] = hits
    return out


def inline_ratchet_problems(frozen: dict[str, int], current: dict[str, int]) -> list[str]:
    """棘輪判準（純函式，供合成注入自證）：任一檔命中數上升、或出現新檔，即違規。"""
    problems = [
        f"{rel}：行內 stdio-UTF-8 複本 {n} 處 > 凍結值 {frozen.get(rel, 0)} 處"
        for rel, n in sorted(current.items()) if n > frozen.get(rel, 0)
    ]
    return problems


class TestR74InlineCopyRatchetForStdioSsot(unittest.TestCase):
    """島模型看不到行內語句複本 ⇒ 先讓數量可量測、且只准往下。"""

    def test_inline_copies_do_not_grow(self) -> None:
        problems = inline_ratchet_problems(_FROZEN_INLINE_STDIO_SITES, inline_stdio_sites())
        self.assertEqual(
            problems, [],
            "行內 stdio-UTF-8 複本增加了：\n  " + "\n  ".join(problems)
            + f"\n修法＝改用 SSOT：`import _stdio_utf8`（{_STDIO_SSOT_REL}，import 期即生效）。"
            "本棘輪是 shrink-only：要新增一處必須先論證為何不能用 SSOT",
        )

    def test_frozen_map_matches_the_worktree(self) -> None:
        """自緊：刪掉一處而不下修凍結值 ⇒ 餘裕就是破口（同 `_FROZEN_GUARD_LINES`）。"""
        self.assertEqual(
            inline_stdio_sites(), _FROZEN_INLINE_STDIO_SITES,
            "工作樹現況與 `_FROZEN_INLINE_STDIO_SITES` 已漂移——收斂掉一處後請同步下修")

    def test_the_ssot_has_real_consumers(self) -> None:
        """反空轉：SSOT 若零消費者，本棘輪守的就不是「該用 SSOT 卻沒用」而是別的事。"""
        consumers = [rel for rel in _repo_py_files()
                     if rel != _STDIO_SSOT_REL
                     and _STDIO_SSOT_IMPORT_RE.search(_read_scanned(rel))]
        self.assertGreaterEqual(len(consumers), 10,
                                f"`import _stdio_utf8` 消費者異常少（{len(consumers)}）")

    def test_the_ratchet_has_teeth(self) -> None:
        """合成注入（不碰磁碟）：新檔與既有檔命中數上升兩種形態都必須被點名。"""
        frozen = {"a.py": 1}
        self.assertTrue(inline_ratchet_problems(frozen, {"a.py": 2}))
        self.assertTrue(inline_ratchet_problems(frozen, {"a.py": 1, "b.py": 1}))
        self.assertEqual(inline_ratchet_problems(frozen, {"a.py": 1}), [])
        self.assertEqual(inline_ratchet_problems(frozen, {}), [],
                         "收斂到零不得被判違規——棘輪的方向只有一個")

    def test_the_pattern_recognises_both_written_forms(self) -> None:
        """判準自檢：兩種常見寫法都要抓到，否則棘輪的凍結值是假的。"""
        for sample in ('sys.stdout.reconfigure(encoding="utf-8")',
                       'stderr.reconfigure(encoding="utf-8", errors="replace")'):
            with self.subTest(sample=sample):
                self.assertIsNotNone(_INLINE_STDIO_RE.search(sample))
        self.assertIsNone(_INLINE_STDIO_RE.search("f.reconfigure(encoding='utf-8')"),
                          "非 stdio 串流不得誤觸（誤報的鎖最後一定被繞過）")


# ══════════════════════════════════════════════════════════════════════════════
# R75：「強制 stdio 為 UTF-8」只准有一份實作 —— 讓兩把鎖看得見彼此
# ══════════════════════════════════════════════════════════════════════════════
# 🔴 缺陷本體（本輪主題正中靶心）：同一份知識先前有**兩個各自宣稱是 SSOT 的家**，
# 手法／啟用時機／對測試替身的行為三者皆不同，消費端分屬兩群（8 支 AutoClaude hook 走
# `from platform_utils import init_utf8_streams`、15 支根層 tools 走 `import _stdio_utf8`），
# 換用另一支會**靜默改變行為**；而既有兩把鎖（`:335` def 唯一性、上方行內複本棘輪）
# 都只守自己那一支，沒有任何機械物在看「這兩者是同一份知識」。
# R74 的 P0（`sys.stderr` 預設 `errors='backslashreplace'` 讓 hook 中文指引在非 CJK
# codepage 降解）正好就落在這一層。
#
# 本節是「去重之後不准再散開」的機械物，三個方向各一把牙：
#   ① **委派不可退化**：兩個公開名必須是**同一個函式物件**，且 shim 檔內不得有任何
#      `def`——「保留公開名以免動消費端」與「其實各自寫了一份」在原始碼上長得很像，
#      物件同一性是唯一分得清的判準（同 `test_hints_and_tag_are_shared_with_the_
#      runtime_lock_not_copied` 既有手法）。
#   ② **SSOT 必須真的實作**：唯一實作那一支若哪天被改成也去 import 別人（或實作被搬走），
#      ①會照樣成立而整組變成恆綠空砲。故正向釘住「實作的兩條路徑都在該函式體內」。
#   ③ **第三份實作長出來即紅**：判準面刻意比上方 `_INLINE_STDIO_RE` **寬**——它只認
#      `sys.stdout.reconfigure(` 這一種寫法，對 `for s in (sys.stdout, sys.stderr):
#      s.reconfigure(encoding=…)` 這個**實際上最普遍的寫法**結構性全盲（R75 實測：窄判準
#      看得到 9 處／8 檔，寬判準看得到 81 處／77 檔——也就是既有棘輪只看到約一成）。
#      這正是 R73「已知的鎖射程缺口不得只以劃界結案」的形態，故本節補上寬判準。
_STDIO_FORCE_RE = re.compile(
    # a) 任何串流的 `reconfigure(encoding=…)`（含 `for s in (sys.stdout, sys.stderr)`
    #    迴圈變數、以及唯一實作內的裸區域名呼叫）
    r"(?:\breconfigure\s*\(\s*encoding)"
    # b) 直接拿 std 串流的 `.buffer` 包 TextIOWrapper（去重前 `init_utf8_streams` 的手法）
    r"|(?:TextIOWrapper\s*\(\s*(?:sys\.)?std(?:out|err)\s*\.\s*buffer)"
)

#: 凍結版 SDD 樹（Copy-on-Evolve 政策：一律不可改）——單獨成一格，讓「不可修的存量」
#: 與「可修的存量」在基線表上就分得開，而不是混成一個數字之後沒人分得清哪些其實能收斂。
_FROZEN_SDD_TREE_KEY = "AISDLC_SDD/<frozen-versions>"
_FROZEN_SDD_PREFIX = "AISDLC_SDD/AISDLC_SDD_v"
_STDIO_TREE_PREFIXES: tuple[str, ...] = (
    ".claude/hooks", "AISDLC_SDD/scripts", "AutoClaude", "tools",
)

#: 🔴 **shrink-only 棘輪（per-tree）**：R75 實測值，只准變少。
#: 為何是 per-tree 而非 per-file（與上方窄判準的取捨差異，必須寫下來）：寬判準命中 77 檔，
#: 逐檔列名會讓本檔多出近八十行**且大半落在其他包的所有權內**（並行包互踩＝假紅）。
#: per-tree 仍保有「新增一處即紅」的牙，失去的只是「訊息逐字指名哪一支」——而那個由
#: 斷言失敗時當場現查的明細補回（見 `stdio_force_problems` 的訊息）。
_FROZEN_STDIO_FORCE_TREES: dict[str, int] = {
    # `.claude/hooks` 格 2→3→4 的擴面沿革（三道約束相乘＝合法形態只剩就地 reconfigure、
    # 每加一支 hook 必然 +1 的結構性性質、收斂點＝改 shim 起法）全文搬至
    # docs/06_quality/CrossPlatform_Guard_Line_History.md〈stdio 複本棘輪擴面沿革〉節。
    ".claude/hooks": 4,
    _FROZEN_SDD_TREE_KEY: 36,
    "AISDLC_SDD/scripts": 10,
    # R75 收輪下修 26→24：`AutoClaude/tmp_lint_check.py` 是 tracked 的一次性除錯腳本
    # （內容＝重跑 `lint-imports` CLI 已有的行為），本輪依「暫存檔直接刪」慣例 `git rm`，
    # 連帶少掉它自帶的 2 處行內複本。棘輪只准變少，故同步下修而非留餘裕。
    # R213／DEF-101-702：`AutoClaude/tools` 20 檔行內 reconfigure 改走唯一實作  round-label-ok
    # （18 檔硬 import；兩支容器腳本改「根在就用」守衛，硬 import 會 ModuleNotFoundError）
    # ＋`c6_staging_validator.py`；鎖＝`AutoClaude/tests/tools/test_stdio_ssot_consumers.py`。
    # per-tree 23→3，餘 3 處＝`alembic/env.py`／`autoclaude/tools/sdd_compile.py`／
    # `scripts/migrate_file_to_pg.py`（後兩者有結構性理由）；只准往下、不留餘裕。
    "AutoClaude": 3,
    "tools": 6,
}


def stdio_force_tree_of(rel: str) -> str:
    """repo 相對路徑 → 棘輪基線表的樹名（純函式，供合成注入自證）。

    落在所有已知前綴之外的新樹回 `"<other>"`——**不是靜默放行**：`"<other>"` 不在基線表
    內，`stdio_force_problems` 會要求它顯式入表（同 `posix_tag_ratchet_problems` 對
    「出現在掃描面卻不在基線表」的處置）。
    """
    if rel.startswith(_FROZEN_SDD_PREFIX):
        return _FROZEN_SDD_TREE_KEY
    for prefix in _STDIO_TREE_PREFIXES:
        if rel.startswith(prefix + "/"):
            return prefix
    return "<other>"


def stdio_force_sites() -> dict[str, list[str]]:
    """全掃描面（含 untracked）的「強制 stdio 為 UTF-8」複本：`{樹名: [檔(命中數), …]}`。

    兩個公開名的合法住址與本檔（判準定義側）一律排除，見 `_STDIO_LEGIT_HOMES`。
    """
    out: dict[str, list[str]] = {}
    for rel in _repo_py_files():
        if rel in _STDIO_LEGIT_HOMES:
            continue
        hits = len(_STDIO_FORCE_RE.findall(_read_scanned(rel)))
        if hits:
            out.setdefault(stdio_force_tree_of(rel), []).append(f"{rel}({hits})")
    return out


def stdio_force_counts(sites: Mapping[str, list[str]]) -> dict[str, int]:
    """`stdio_force_sites()` → `{樹名: 命中總數}`（純函式）。"""
    return {
        tree: sum(int(entry.rsplit("(", 1)[1].rstrip(")")) for entry in entries)
        for tree, entries in sites.items()
    }


def stdio_force_problems(
    frozen: Mapping[str, int], counts: Mapping[str, int]
) -> list[str]:
    """棘輪判準（純函式，供合成注入自證）：任一樹命中數上升、新樹未入表、
    或樹在表內卻從掃描面消失（＝射程疑似縮小），皆為違規。"""
    problems: list[str] = []
    for tree in sorted(set(frozen) | set(counts)):
        want = frozen.get(tree)
        got = counts.get(tree)
        if want is None:
            problems.append(
                f"{tree}：出現在掃描面卻不在基線表內（實測 {got}）"
                "——新樹必須顯式入表，否則它的複本靜默不計"
            )
        elif got is None:
            problems.append(f"{tree}：在基線表內卻不在掃描面（基線 {want}）——射程疑似縮小")
        elif got > want:
            problems.append(f"{tree}：強制 stdio-UTF-8 的複本 {got} 處 > 凍結值 {want} 處")
    return problems


class TestR75StdioUtf8HasOneImplementation(unittest.TestCase):
    """「強制 stdio 為 UTF-8」的**唯一實作**不變量（R75）。"""

    @staticmethod
    def _ssot():
        """唯一實作（`tools/_stdio_utf8.py`）。

        ⚠️ import 它會**真的**對本進程的 stdout/stderr 動手（那就是它存在的理由）——
        但同一件事 `tools/tests/test_stdio_utf8.py` 早已在同一輪 discovery 裡做過，
        故本測試不引入新的副作用，只是共用它。
        """
        sys.path.insert(0, str(_REPO_ROOT / "tools"))
        import _stdio_utf8

        return _stdio_utf8

    def test_the_delegate_resolves_to_the_ssot_function(self) -> None:
        """① 委派不可退化成獨立複本：委派方解析出來的必須就是 SSOT 那個函式物件。

        驗「同一性」而非「行為等價」：行為等價可以由兩份各自寫對的複本滿足，而那正是
        R75 前的狀態（兩份**都能**強制 UTF-8，差別在啟用時機與測試替身行為，於是沒人
        發現它們是兩份）。同一性是唯一能把「委派」與「巧合一致」分開的判準。
        """
        self.assertIs(
            m._stdio_utf8_impl(), self._ssot().reconfigure_stdio_utf8,
            f"{_STDIO_DELEGATE_REL} 的委派沒有解析到 {_STDIO_IMPL_REL} 的 "
            "reconfigure_stdio_utf8 ⇒ 退化成第二份實作或解析壞了",
        )

    def test_the_delegate_holds_no_mechanism_of_its_own(self) -> None:
        """① 的另一半（原始碼側）：委派方檔內不得出現任何強制 stdio 的**機制**。

        只驗同一性不夠：有人可以在委派方新寫一支「解析失敗時的內建回退」當補強，
        同一性斷言照樣綠，而第二份實作已經進來了。判準用的是與③同一個寬樣式
        ——共用判準才不會兩邊各自漂移。
        """
        hits = _STDIO_FORCE_RE.findall(_read_scanned(_STDIO_DELEGATE_REL))
        self.assertEqual(
            hits, [],
            f"{_STDIO_DELEGATE_REL} 出現了 {len(hits)} 處強制 stdio 的機制（{hits}）"
            f"——它只准委派到 {_STDIO_IMPL_REL}。若真的需要回退，回退本身就是第二份實作，"
            "請改成讓 SSOT 自我完備（那正是 R75 選它當 SSOT 的理由）",
        )

    def test_the_ssot_really_holds_the_implementation(self) -> None:
        """② 反空砲：唯一實作那一支必須真的三條分支都在它體內。

        缺這條時，把 SSOT 改成「去 import 別人」也能讓①全綠——整組鎖變成恆綠空砲
        （同本檔 `test_platform_judgment_helpers_*` 的「反方向的牙」）。
        """
        src = inspect.getsource(self._ssot().reconfigure_stdio_utf8)
        self.assertIn("reconfigure(", src, "SSOT 內找不到就地 reconfigure 那條路徑")
        self.assertIn("TextIOWrapper(", src, "SSOT 內找不到 wrapper 回退那條路徑")
        self.assertIn('errors="replace"', src,
                      "errors 必須顯式為 replace——R74 P0 的成因正是 stderr 預設 "
                      "backslashreplace 讓中文指引降解成 \\uXXXX 字面")

    def test_the_ssot_only_imports_stdlib(self) -> None:
        """🔴 **可搬遷契約（原始碼側）**：SSOT 一個本地 import 都不准有。

        WHY 這條是 blocking 級（R75 第一版當回合實測付過代價）：本檔的既有契約包含
        「被複製到別處單獨執行」——`AISDLC_SDD/scripts/tests/test_copy_on_evolve.py`／
        `test_ntfs_length_gate.py` 會把 `tools/check_ntfs_paths.py` 連同它複製進 tmp
        沙箱 repo（**不含 `tools/lib/`**）再以子行程執行。R75 第一版把實作搬去
        `tools/lib/platform_utils.py`、讓它改成 `from platform_utils import …`，沙箱裡
        import 期 `ModuleNotFoundError`，6 支測試當場紅。
        ⇒ 去重方案不得讓這支基礎件相依於 repo 佈局。
        """
        allowed = {"io", "sys", "__future__"}
        tree = ast.parse((_REPO_ROOT / _STDIO_IMPL_REL).read_text(encoding="utf-8"))
        bad: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                bad += [a.name for a in node.names if a.name.split(".")[0] not in allowed]
            elif isinstance(node, ast.ImportFrom):
                mod_name = node.module or ""
                if node.level or mod_name.split(".")[0] not in allowed:
                    bad.append(f"{'.' * node.level}{mod_name}")
        self.assertEqual(
            bad, [],
            f"{_STDIO_IMPL_REL} import 了非 stdlib 的 {bad} ⇒ 破壞可搬遷契約"
            "（被複製到不含 tools/lib/ 的沙箱時 import 期就會爆，連帶讓消費端全滅）",
        )

    def test_the_ssot_survives_being_copied_out_of_the_repo(self) -> None:
        """🔴 **可搬遷契約（行為側）**：把 SSOT 單獨複製到 tmp 後 import 必須成功，
        且在 R74 P0 的重現環境（`PYTHONIOENCODING=cp1252` ＋剝掉 `PYTHONUTF8`）下
        中文仍不降解。

        只驗「import 不爆」不夠：no-op 降級也能讓 import 成功，但保護就靜默消失了
        ——而沙箱裡那些子行程正是靠這道保護在印中文。故連保護效果一起驗。
        """
        with tempfile.TemporaryDirectory() as td:
            box = Path(td)
            shutil.copy(_REPO_ROOT / _STDIO_IMPL_REL, box / "_stdio_utf8.py")
            probe = box / "probe.py"
            # 探針刻意不帶 lint 抑制註解：`test_no_invalid_escape_sequences.py` 會掃本檔的
            # 字串字面、把「規則碼後緊接非空白」判為非法抑制（實測當回合被它抓到）。
            probe.write_text(
                "import _stdio_utf8\n"
                "import sys\n"
                "assert _stdio_utf8.reconfigure_stdio_utf8 is not None\n"
                "print('中文')\n"
                "print('中文', file=sys.stderr)\n",
                encoding="utf-8", newline="\n",
            )
            env = dict(os.environ)
            env.pop("PYTHONUTF8", None)
            env["PYTHONIOENCODING"] = "cp1252"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            done = subprocess.run(
                [sys.executable, str(probe)], cwd=str(box), capture_output=True, env=env
            )
        want = "中文".encode()
        self.assertEqual(
            done.returncode, 0,
            f"單獨複製到 tmp 後 import 失敗（rc={done.returncode}）："
            f"{done.stderr.decode('utf-8', 'replace')[:400]}",
        )
        self.assertIn(want, done.stdout, "複製版的 stdout 保護失效（中文降解）")
        self.assertIn(want, done.stderr, "複製版的 stderr 保護失效（中文降解）")

    def test_both_public_names_have_real_consumers(self) -> None:
        """兩個公開名都必須有真消費者，否則「保留兩個名字」的理由不成立。"""
        ssot_users, delegate_users = [], []
        for rel in _repo_py_files():
            if rel in _STDIO_LEGIT_HOMES:
                continue
            text = _read_scanned(rel)
            if _STDIO_SSOT_IMPORT_RE.search(text):
                ssot_users.append(rel)
            if _STDIO_DELEGATE_IMPORT_RE.search(text) and "init_utf8_streams" in text:
                delegate_users.append(rel)
        self.assertGreaterEqual(len(ssot_users), 10,
                                f"`import _stdio_utf8` 消費者異常少（{len(ssot_users)}）")
        self.assertGreaterEqual(
            len(delegate_users), 6,
            f"`from platform_utils import init_utf8_streams` 消費者異常少"
            f"（{len(delegate_users)}：{delegate_users}）——若真的歸零，該刪掉的是那個公開名",
        )

    def test_no_third_implementation_grows(self) -> None:
        """③ shrink-only 棘輪：任一樹再長出一處「自己重做一次」即紅。"""
        sites = stdio_force_sites()
        problems = stdio_force_problems(_FROZEN_STDIO_FORCE_TREES, stdio_force_counts(sites))
        self.assertEqual(
            problems, [],
            "強制 stdio-UTF-8 的複本增加了：\n  " + "\n  ".join(problems)
            + "\n現況明細：\n  "
            + "\n  ".join(f"{tree}: {entries}" for tree, entries in sorted(sites.items()))
            + f"\n修法＝改用唯一實作：根層工具 `import _stdio_utf8`（{_STDIO_IMPL_REL}，"
            f"import 期即生效）／其他樹 `from platform_utils import init_utf8_streams`"
            f"（{_STDIO_DELEGATE_REL} 的委派，於 `__main__` 呼叫）。本棘輪是 shrink-only：要新增"
            "一處必須先論證為何不能用它（例：`.claude/hooks/block_bash_on_windows.py` "
            "的 fail-open 契約，該檔已就地寫明理由）",
        )

    def test_the_runner_console_only_forces_cp1252(self) -> None:
        """登記的例外只准做它登記的那件事：設成別的編碼（含 UTF-8）或多一處，就是新的複本。"""
        src = _read_scanned(_STDIO_RUNNER_CONSOLE_REL)
        self.assertEqual(re.findall(r'reconfigure\(\s*encoding\s*=\s*"([^"]+)"', src), ["cp1252"])
        self.assertEqual(len(_STDIO_FORCE_RE.findall(src)), 1)

    def test_frozen_trees_match_the_worktree(self) -> None:
        """自緊：收斂掉一處而不下修基線 ⇒ 餘裕就是破口（同 `_FROZEN_INLINE_STDIO_SITES`）。"""
        self.assertEqual(
            stdio_force_counts(stdio_force_sites()), dict(_FROZEN_STDIO_FORCE_TREES),
            "工作樹現況與 `_FROZEN_STDIO_FORCE_TREES` 已漂移——收斂掉一處後請同步下修")

    def test_the_wide_pattern_sees_what_the_narrow_one_cannot(self) -> None:
        """判準自檢：寬判準必須抓到窄判準結構性看不到的那種寫法，否則③白做。"""
        loop_form = (
            "for _stream in (sys.stdout, sys.stderr):\n"
            '    _stream.reconfigure(encoding="utf-8")\n'
        )
        self.assertIsNone(_INLINE_STDIO_RE.search(loop_form),
                          "窄判準竟看得到迴圈形態——本節的立論前提不成立")
        self.assertIsNotNone(_STDIO_FORCE_RE.search(loop_form), "寬判準漏掉迴圈形態")
        self.assertIsNotNone(
            _STDIO_FORCE_RE.search('io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")'),
            "寬判準漏掉 wrapper 形態（去重前 init_utf8_streams 的手法）")
        self.assertIsNone(
            _STDIO_FORCE_RE.search("f.reconfigure(errors='replace')"),
            "沒帶 encoding= 的 reconfigure 不是本判準的對象（誤報的鎖最後一定被繞過）")

    def test_the_tree_ratchet_has_teeth(self) -> None:
        """合成注入（不碰磁碟）：上升／新樹／樹消失三種形態都必須被點名。"""
        frozen = {"tools": 1}
        self.assertTrue(stdio_force_problems(frozen, {"tools": 2}))
        self.assertTrue(stdio_force_problems(frozen, {"tools": 1, "<other>": 1}))
        self.assertTrue(stdio_force_problems(frozen, {}))
        self.assertEqual(stdio_force_problems(frozen, {"tools": 1}), [])
        self.assertEqual(stdio_force_problems(frozen, {"tools": 0}), [],
                         "收斂到零不得被判違規——棘輪的方向只有一個")

    def test_tree_classification_boundary(self) -> None:
        """樹分類：凍結版 SDD 與活躍樹必須分得開，未知樹不得被靜默歸進既有樹。"""
        self.assertEqual(
            stdio_force_tree_of("AISDLC_SDD/AISDLC_SDD_v0.01/tools/arch_fitness/arch_fitness.py"),
            _FROZEN_SDD_TREE_KEY)
        self.assertEqual(stdio_force_tree_of("AISDLC_SDD/scripts/sdd_version.py"),
                         "AISDLC_SDD/scripts")
        self.assertEqual(stdio_force_tree_of("AutoClaude/tools/local_ci_gate.py"), "AutoClaude")
        self.assertEqual(stdio_force_tree_of("tools/bootstrap_core.py"), "tools")
        self.assertEqual(stdio_force_tree_of("brand_new_tree/helper.py"), "<other>")


if __name__ == "__main__":
    unittest.main()
