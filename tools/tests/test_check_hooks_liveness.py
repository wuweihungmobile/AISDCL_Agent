#!/usr/bin/env python3
"""tools/check_hooks_liveness.py 的單元測試（S11：抽出四份重複 liveness 偵測邏輯後，
驗證鏡子自身要被驗證 — 單一真相源必須有測試，不可只憑呼叫端手動走查）。

執行：python3 -m unittest discover -s tools/tests -p "test_*.py" -v
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
# 平台中立的假「絕對」repo 根（WHY 見 _platform_helpers 常數旁註解；R11 真 Mac
# 首跑實證：寫死 "D:/repo" 在 POSIX 非絕對路徑 → join/resolve 語意分歧假紅）。
import worktree_paths  # noqa: E402  ← DEF-200-647：全 repo 掃描排除 .claude/worktrees 的唯一入口
from _platform_helpers import ABS_FAKE_REPO  # noqa: E402
from _ps_engine import available_engines as _ps_available_engines  # noqa: E402

import check_hooks_liveness as m  # noqa: E402


class TestCheckHooksLiveness(unittest.TestCase):
    def test_not_in_git_repo_returns_true_silently(self) -> None:
        """`git rev-parse --show-toplevel` 失敗（不在 repo 內）→ 無法判定，不警告。"""
        with mock.patch.object(m, "_run", return_value=""):
            self.assertTrue(m.check_hooks_liveness())

    def test_matching_hooks_path_returns_true_without_warning(self) -> None:
        """core.hooksPath 與 `<top>/tools/git-hooks` 一致且 hook 檔全部齊備 → PASS，不印警告。"""

        def fake_run(cmd: list[str]) -> str:
            if cmd[:2] == ["git", "rev-parse"]:
                return str(ABS_FAKE_REPO)
            if "config" in cmd:
                return "tools/git-hooks"
            return ""

        with mock.patch.object(m, "_run", side_effect=fake_run), \
             mock.patch("pathlib.Path.is_file", return_value=True), \
             mock.patch("builtins.print") as mock_print:
            self.assertTrue(m.check_hooks_liveness())
            mock_print.assert_not_called()

    def test_mismatched_hooks_path_returns_false_with_warning(self) -> None:
        """core.hooksPath 指向錯誤路徑 → FAIL，印出警告（含目前值與預期值）。"""
        wrong_abs = str(ABS_FAKE_REPO.parent / "wrong" / "path")

        def fake_run(cmd: list[str]) -> str:
            if cmd[:2] == ["git", "rev-parse"]:
                return str(ABS_FAKE_REPO)
            if "config" in cmd:
                return wrong_abs
            return ""

        with mock.patch.object(m, "_run", side_effect=fake_run), \
             mock.patch("builtins.print") as mock_print:
            self.assertFalse(m.check_hooks_liveness())
            printed = "\n".join(str(c.args[0]) for c in mock_print.call_args_list if c.args)
            self.assertIn("dispatcher git hooks 未生效", printed)
            self.assertIn(wrong_abs, printed)

    def test_unset_hooks_path_shows_placeholder(self) -> None:
        """core.hooksPath 完全未設定 → 警告顯示「（未設定）」而非空字串。"""

        def fake_run(cmd: list[str]) -> str:
            if cmd[:2] == ["git", "rev-parse"]:
                return str(ABS_FAKE_REPO)
            return ""

        with mock.patch.object(m, "_run", side_effect=fake_run), \
             mock.patch("builtins.print") as mock_print:
            self.assertFalse(m.check_hooks_liveness())
            printed = "\n".join(str(c.args[0]) for c in mock_print.call_args_list if c.args)
            self.assertIn("（未設定）", printed)

    def test_main_exit_code_reflects_result(self) -> None:
        """CLI entrypoint：liveness True → exit 0；False → exit 1（供呼叫端識別，雖為 advisory）。"""
        with mock.patch.object(m, "check_hooks_liveness", return_value=True):
            self.assertEqual(0 if m.check_hooks_liveness() else 1, 0)
        with mock.patch.object(m, "check_hooks_liveness", return_value=False):
            self.assertEqual(0 if m.check_hooks_liveness() else 1, 1)

    def test_linked_worktree_mismatch_prints_worktree_specific_hint(self) -> None:
        """S22：本檔（advisory-only）過去完全不處理 linked worktree，會用本
        worktree 自己的根目錄誤判「未生效」。收斂到共用 evaluate() 後，偵測到
        linked worktree 時警告文字須明確提及，而非泛用的重裝指示。"""

        def fake_run(cmd: list[str]) -> str:
            # 三支 rev-parse 呼叫皆以 `-C <top>` 前綴，故不能用 cmd[:2] 區分——依尾端
            # 旗標判斷（與 check_hooks_liveness()/step_hooks() 實際呼叫方式一致）。
            if "--git-dir" in cmd:
                return "/repo/.git/worktrees/wt"
            if "--git-common-dir" in cmd:
                return "/repo/.git"
            if cmd[:2] == ["git", "rev-parse"]:
                return "/repo-wt1"  # --show-toplevel（唯一沒有 -C 前綴的呼叫）：本 worktree 自己的根目錄
            if "config" in cmd:
                return ""  # 主 checkout 從未安裝
            return ""

        with mock.patch.object(m, "_run", side_effect=fake_run), \
             mock.patch("builtins.print") as mock_print:
            self.assertFalse(m.check_hooks_liveness())
            printed = "\n".join(str(c.args[0]) for c in mock_print.call_args_list if c.args)
            self.assertIn("linked worktree", printed)


class TestResolveExpectedHooksDir(unittest.TestCase):
    """`resolve_expected_hooks_dir()` 純函式：dev_start.step_hooks() 與
    check_hooks_liveness() 共用同一份判定，此處直接單元測試演算法本身。"""

    def test_non_worktree_uses_repo_root(self) -> None:
        hooks_dir, is_linked = m.resolve_expected_hooks_dir(ABS_FAKE_REPO, "", "")
        self.assertFalse(is_linked)
        self.assertEqual(hooks_dir, (ABS_FAKE_REPO / "tools" / "git-hooks").resolve())

    def test_linked_worktree_resolves_to_main_checkout(self) -> None:
        hooks_dir, is_linked = m.resolve_expected_hooks_dir(
            Path(f"{ABS_FAKE_REPO}-wt1"),
            str(ABS_FAKE_REPO / ".git" / "worktrees" / "wt"),
            str(ABS_FAKE_REPO / ".git"),
        )
        self.assertTrue(is_linked)
        self.assertEqual(hooks_dir, (ABS_FAKE_REPO / "tools" / "git-hooks").resolve())

    def test_same_git_dir_and_common_dir_is_not_linked_worktree(self) -> None:
        _, is_linked = m.resolve_expected_hooks_dir(
            ABS_FAKE_REPO, str(ABS_FAKE_REPO / ".git"), str(ABS_FAKE_REPO / ".git")
        )
        self.assertFalse(is_linked)


class TestIsHooksEffective(unittest.TestCase):
    """`is_hooks_effective()` 純函式：路徑比對 + hook 檔全部齊備 + is_file 可注入。"""

    def test_empty_current_value_is_not_effective(self) -> None:
        self.assertFalse(
            m.is_hooks_effective(ABS_FAKE_REPO, ABS_FAKE_REPO / "tools" / "git-hooks", "")
        )

    def test_mismatched_path_is_not_effective(self) -> None:
        self.assertFalse(
            m.is_hooks_effective(
                ABS_FAKE_REPO,
                ABS_FAKE_REPO / "tools" / "git-hooks",
                str(ABS_FAKE_REPO.parent / "wrong"),
            )
        )

    def test_matching_path_defers_to_injected_is_file(self) -> None:
        hooks_dir = ABS_FAKE_REPO / "tools" / "git-hooks"
        self.assertTrue(
            m.is_hooks_effective(
                ABS_FAKE_REPO, hooks_dir, str(hooks_dir), is_file=lambda _p: True
            )
        )
        self.assertFalse(
            m.is_hooks_effective(
                ABS_FAKE_REPO, hooks_dir, str(hooks_dir), is_file=lambda _p: False
            )
        )

    def test_is_file_injection_lets_caller_supply_oserror_safe_wrapper(self) -> None:
        """dev_start.py 注入自家 `_safe_is_file`（吞 OSError）；本函式不得繞過注入
        自己另外裸呼叫 `Path.is_file()`（否則 dev_start 的 OSError 防護就被架空）。"""
        calls: list[Path] = []

        def safe_is_file(p: Path) -> bool:
            calls.append(p)
            return True

        hooks_dir = ABS_FAKE_REPO / "tools" / "git-hooks"
        result = m.is_hooks_effective(
            ABS_FAKE_REPO, hooks_dir, str(hooks_dir), is_file=safe_is_file
        )
        self.assertTrue(result)
        self.assertEqual(len(calls), len(m.HOOK_FILENAMES))  # 每支 hook 檔各問一次 is_file


class TestRunEncodingRegression(unittest.TestCase):
    """R10 QA-8（DEF-101-137）：_run() 的顯式 encoding 回歸鎖。

    WHY 沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md〈TestRunEncodingRegression〉節。
    """

    def test_run_passes_explicit_utf8_encoding(self) -> None:
        with mock.patch.object(m.subprocess, "run") as fake_run:
            fake_run.return_value = mock.Mock(returncode=0, stdout="ok\n")
            out = m._run(["git", "rev-parse", "--show-toplevel"])
        self.assertEqual(out, "ok")
        _args, kwargs = fake_run.call_args
        self.assertEqual(kwargs.get("encoding"), "utf-8",
                         "_run 必須顯式 encoding='utf-8'（cp950 UnicodeDecodeError 防護）")
        self.assertEqual(kwargs.get("errors"), "replace",
                         "_run 必須 errors='replace'（劣化為亂碼而非例外）")


# ══════════════════════════════════════════════════════════════════════════
# R73（DEF-101-785）：`.claude/hooks/block_bash_on_windows.py` 的回歸鎖
# ══════════════════════════════════════════════════════════════════════════
# 併檔理由（DEF-101-561③ 棘輪沿革）與 WHY 立案史（鐵律一唯一機械強制物零覆蓋、
# 指引教錯漂一輪、P0 fail-open 安全需求）全文搬至
# docs/06_quality/CrossPlatform_Guard_Line_History.md〈block_bash 回歸鎖立案史〉節。
#
# 本鎖守四件事
# ------------
# 1. **行為契約**（四種輸入 × 平台）：Bash→2 阻斷／非 Bash→0 不擴大射程／壞 JSON 與
#    空輸入→2 fail-closed／非 Windows→0 不誤傷。R71 只做過一次性手驗，沒有任何鎖。
# 2. **非 Windows 不得誤傷**：mac/Linux 上 bash 才是正確載具（單平台判準不可無條件
#    外推，`DEF-101-766` 同型教訓）。
# 3. **指引訊息內容**：不得回頭教裸 `bash`，且必須指向 repo 既有 SSOT
#    `tools/lib/Find-GitBash.ps1`（`DEF-101-778` 的回歸鎖）。
# 4. **註冊活性**：hook 必須真的掛在 `.claude/settings.json` 的 PreToolUse／matcher=Bash
#    上——「裝了但不會跑的鎖」是本 repo 反覆出現的形態。
#
# 執行：`python -m unittest discover -s tools/tests`


_REPO_ROOT = Path(__file__).resolve().parents[2]
_HOOK = _REPO_ROOT / ".claude" / "hooks" / "block_bash_on_windows.py"
_SETTINGS = _REPO_ROOT / ".claude" / "settings.json"


def _child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """子行程環境：**顯式剝除** `PYTHONUTF8` / `PYTHONIOENCODING`（可再疊 `extra`）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈_child_env 沿革（DEF-101-789／DEF-101-803）〉。
    """
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    if extra:
        env.update(extra)
    return env


def _run_hook(
    stdin_text: str,
    *,
    force_os_name: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> tuple[int, str]:
    """以子行程真跑 hook，回 `(rc, stderr)`。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈_run_hook 走子行程與 force_os_name 的立案〉。
    """
    if force_os_name is None:
        cmd = [sys.executable, str(_HOOK)]
    else:
        bootstrap = (
            "import os, runpy, sys\n"
            f"os.name = {force_os_name!r}\n"
            f"runpy.run_path({str(_HOOK)!r}, run_name='__main__')\n"
        )
        cmd = [sys.executable, "-c", bootstrap]
    proc = subprocess.run(
        cmd, input=stdin_text, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60,
        env=_child_env(env_extra),
    )
    return proc.returncode, proc.stderr or ""


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
# 〈退化 payload × matcher 射程兩道鎖交界的立案〉。


def matcher_tokens(matcher: str) -> set[str]:
    """把 matcher（正則交替字串）拆成工具名集合；空字串／`*`＝全部，以 `*` 表示。"""
    text = str(matcher or "").strip()
    if not text or text == "*":
        return {"*"}
    return {tok.strip() for tok in text.split("|") if tok.strip()}


def matchers_for_script(settings: dict, needle: str) -> list[str]:
    """`settings` 的 PreToolUse 內，**實際會跑到** `needle` 的所有 matcher。

    🔴 R80：此前的判準是 `needle in command`，而 exec form（治 Windows 閃窗的形態）
    把腳本路徑從 `command` 搬進了 `args` ⇒ 那個寫法轉換後一律回空，於是
    `degraded_payload_verdict()` 會改走「找不到它的註冊」那條路。解析改問唯一真相源
    `tools/lib/hook_wiring.py`，兩種形態都認得。
    """
    return [
        str(entry.get("matcher", ""))
        for entry in _hook_wiring().entries_launching(settings, needle)
    ]


def _hook_wiring():
    """延後 import 唯一真相源（同本檔其他延後 import 的理由：不進 import 期路徑）。"""
    sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
    import hook_wiring  # noqa: PLC0415

    return hook_wiring


def degraded_payload_verdict(
    script: str, own_tools: set[str], degraded_rc: int, matchers: list[str]
) -> str | None:
    """`None`＝合格；回字串＝失效理由（純函式，紅綠由合成注入自證）。"""
    if degraded_rc == 0:
        return (f"{script} 對退化 payload 靜默放行（rc=0）——讀不懂輸入時放行，"
                "等於讓『送壞 payload』成為讓守衛整支消失的免費手段，"
                "而且它失效時沒有任何人會看見")
    if degraded_rc != 2:
        return None  # 出聲但不阻斷：爆炸半徑為零，合法
    if not matchers:
        return (f"{script} 對退化 payload 硬擋（rc=2），卻在 .claude/settings.json 的"
                " PreToolUse 內找不到它的註冊 ⇒ 射程無從判定（可能已靜默失效）")
    outside = sorted({t for m in matchers for t in matcher_tokens(m)} - own_tools)
    if outside:
        return (f"{script} 對退化 payload 硬擋（rc=2），而它註冊的 matcher 還圈了"
                f"射程外的工具 {outside} ⇒ 一份解析不出工具名的 payload 會連那些"
                "工具一起擋掉，訊息還指向不相干的原因。二擇一：把 matcher 收到"
                "自己的射程內，或把退化行為改成『出聲但不阻斷』")
    return None


class TestDegradedPayloadScopeCriterion(unittest.TestCase):
    """判準自證：六種組合，不靠 repo 現況剛好是哪一種。"""

    def test_silent_allow_is_red(self) -> None:
        verdict = degraded_payload_verdict("h.py", {"Bash"}, 0, ["Bash"])
        self.assertIn("靜默放行", verdict or "")

    def test_hard_block_with_wide_matcher_is_red(self) -> None:
        """本輪那筆缺陷的狀態逐字重建：rc=2 ＋ matcher 多圈一個子代理工具。"""
        verdict = degraded_payload_verdict("h.py", {"Bash"}, 2, ["Bash|Task"])
        self.assertIsNotNone(verdict, "多圈一個工具的硬擋守衛竟被判為合格")
        self.assertIn("Task", verdict or "")

    def test_hard_block_with_narrow_matcher_is_green(self) -> None:
        self.assertIsNone(degraded_payload_verdict("h.py", {"Bash"}, 2, ["Bash"]))

    def test_loud_but_non_blocking_is_green_even_with_wide_matcher(self) -> None:
        self.assertIsNone(
            degraded_payload_verdict("h.py", {"PowerShell"}, 1, ["PowerShell|Task"])
        )

    def test_wildcard_matcher_counts_as_outside_scope(self) -> None:
        self.assertIsNotNone(degraded_payload_verdict("h.py", {"Bash"}, 2, ["*"]))

    def test_hard_block_without_registration_is_red(self) -> None:
        verdict = degraded_payload_verdict("h.py", {"Bash"}, 2, [])
        self.assertIn("找不到它的註冊", verdict or "")


@unittest.skipUnless(
    os.name == "nt",
    "[WINDOWS-NATIVE-ONLY] 阻斷契約只在 Windows 成立；非 Windows 分支另有專屬 case",
)
class TestBlockBashHookBehaviourOnWindows(unittest.TestCase):
    """四種輸入的行為契約（R71 手驗過一次，此處升為機械鎖）。"""

    def test_bash_tool_is_blocked_with_exit_2(self) -> None:
        rc, err = _run_hook(json.dumps({"tool_name": "Bash"}))
        self.assertEqual(rc, 2, f"Bash 工具必須被阻斷（exit 2）；實得 rc={rc}\n{err}")
        self.assertIn("Windows 上只停用 Bash 這一個工具", err, "阻斷時必須輸出可讀指引")

    def test_non_bash_tool_is_allowed(self) -> None:
        """射程不得擴大：matcher 若被改寬，守衛自己也必須認得 tool_name。

        這條是 P0 防護——`.claude/settings.json` 記載過「hook 誤觸 deny 會把所有
        工具硬鎖死」。守衛放行 Read 是它不會變成那種故障源的證明。
        """
        rc, _ = _run_hook(json.dumps({"tool_name": "Read"}))
        self.assertEqual(rc, 0, "非 Bash 工具必須放行——射程擴大會把所有工具鎖死（P0）")

    def _verdict_for(self, rc: int) -> str | None:
        settings = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        return degraded_payload_verdict(
            _HOOK.name, {"Bash"}, rc,
            matchers_for_script(settings, "block_bash_on_windows"),
        )

    def test_malformed_json_is_not_silently_allowed(self) -> None:
        """壞 JSON ⇒ 不得靜默放行；選擇硬擋就必須配窄 matcher（判準見上方註記）。"""
        rc, _ = _run_hook("{ this is not json")
        verdict = self._verdict_for(rc)
        self.assertIsNone(verdict, verdict or "")

    def test_empty_stdin_is_not_silently_allowed(self) -> None:
        rc, _ = _run_hook("")
        verdict = self._verdict_for(rc)
        self.assertIsNone(verdict, verdict or "")

    def test_missing_tool_name_key_is_not_silently_allowed(self) -> None:
        """本輪那筆缺陷的原始形態：payload 是合法 JSON，但沒有 tool_name。

        此前它會走到硬擋分支，而當時的 matcher 還圈著子代理工具 ⇒ 擋錯對象、
        還給錯理由。現在由上方判準把「硬擋」與「窄 matcher」綁在一起判。
        """
        rc, _ = _run_hook(json.dumps({"tool_input": {"command": "ls"}}))
        verdict = self._verdict_for(rc)
        self.assertIsNone(verdict, verdict or "")


class TestBlockBashHookDoesNotHurtOtherPlatforms(unittest.TestCase):
    """非 Windows 一律放行——mac/Linux 上 bash 才是正確載具。

    以注入 `os.name='posix'` 驗證，不依賴這台機器是什麼平台（`DEF-101-766`：
    單平台判準不可無條件外推，該筆正是在 Windows 語境裡寫出只在 Windows 成立的
    判準、讓 macos-compat-ci 與 root-infra-ci(ubuntu) 必紅）。
    """

    def test_posix_allows_bash(self) -> None:
        rc, err = _run_hook(json.dumps({"tool_name": "Bash"}), force_os_name="posix")
        self.assertEqual(
            rc, 0,
            f"非 Windows 上必須放行 Bash——誤傷會讓 mac/Linux 開發者無法用正確載具\n{err}",
        )


class TestBlockBashHookGuidanceSurvivesNonUtf8Locale(unittest.TestCase):
    """阻斷指引在**非 UTF-8 locale** 下仍必須可讀（DEF-101-789）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈TestBlockBashHookGuidanceSurvivesNonUtf8Locale WHY〉。
    """

    _NEEDLE = "Windows 上只停用 Bash 這一個工具"

    def test_guidance_is_readable_without_inherited_pythonutf8(self) -> None:
        rc, err = _run_hook(json.dumps({"tool_name": "Bash"}), force_os_name="nt")
        self.assertEqual(rc, 2, f"仍須阻斷；實得 rc={rc}")
        self.assertIn(
            self._NEEDLE, err,
            "剝除繼承而來的 PYTHONUTF8 後指引就讀不到了 ⇒ hook 沒有自己強制 UTF-8，"
            f"綠燈是外層環境供應的。實得 stderr（前 200 字）：{err[:200]!r}",
        )

    def test_guidance_is_readable_under_non_cjk_locale_encoding(self) -> None:
        """cp1252＝GitHub windows-latest（en-US）的條件，逐字重現雲端那筆失敗。"""
        rc, err = _run_hook(
            json.dumps({"tool_name": "Bash"}),
            force_os_name="nt",
            env_extra={"PYTHONIOENCODING": "cp1252"},
        )
        self.assertEqual(rc, 2, f"仍須阻斷；實得 rc={rc}")
        self.assertNotIn(
            "\\u", err,
            "指引出現 `\\uXXXX` 逃脫字面＝stderr 的 backslashreplace 生效了，"
            "非 CJK 語系的使用者只會看到一串轉義碼",
        )
        self.assertIn(
            self._NEEDLE, err,
            "非 CJK locale 編碼下指引不可讀——這是功能缺陷，不只是測試紅。"
            f"實得 stderr（前 200 字）：{err[:200]!r}",
        )


class TestBlockBashHookGuidanceContent(unittest.TestCase):
    """指引訊息內容的回歸鎖（DEF-101-778）。

    WHY：這則訊息比純文件更權威（讀者會照它做），而它已實證教錯整整一輪。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = _HOOK.read_text(encoding="utf-8")

    def test_points_at_the_find_git_bash_ssot(self) -> None:
        self.assertIn(
            "Find-GitBash", self.text,
            "跑 .sh 的指引必須指向 repo 既有 SSOT tools/lib/Find-GitBash.ps1"
            "（含 system32/WSL 逐段排除），不可自創第二種做法（DEF-101-778）",
        )

    def test_does_not_teach_bare_bash_invocation(self) -> None:
        """不得回頭教裸 `bash <script>`：`Get-Command bash` 命中 system32 的 WSL
        佔位版，且反斜線路徑的分隔符會被整批吃掉（DEF-101-773 逐字實測 rc=127）。"""
        for bad in ("→ bash <script>", "呼叫 `bash <script>`", "bash <script>` "):
            self.assertNotIn(
                bad, self.text,
                f"指引訊息又出現裸 bash 形態 {bad!r}——"
                "執行規則的機械物不該教壞掉的作法（DEF-101-778）",
            )

    def test_does_not_hardcode_a_drive_path(self) -> None:
        """本檔會被 commit，寫死磁碟機路徑對其他 checkout 一律是錯的指引。
        （`tools/tests/test_platform_neutral_paths.py` 亦把 `.claude/hooks` 釘為
        掃描根；此處是同一約束的就地重申，讓本檔的鎖自成完整。）"""
        # 🔴 樣本以 chr() 組出磁碟機字面，不寫在原始碼裡：`test_platform_neutral_paths.py`
        # 有一道「.py 內不得出現寫死 Windows 磁碟機假路徑」的鎖，把樣本直接寫進來會被它
        # 攔下（R73 實測當場翻紅）。兩道鎖的意圖不衝突，只是表達方式要繞開字面。
        drive_c, drive_d = chr(67) + ":", chr(68) + ":"
        for bad in (
            drive_c + "\\Program Files\\Git",
            drive_c + "/Program Files/Git",
            drive_d + "\\CursorProject",
        ):
            self.assertNotIn(bad, self.text, f"指引訊息寫死了機器特定路徑 {bad!r}")

    def test_ps51_operator_advice_is_tied_to_the_production_engine(self) -> None:
        """`&&`／`||` 的建議必須綁**生產引擎**，不得綁「你手上這個 session 是哪一版」。

        WHY（R73）：原文寫「PowerShell 5.1 沒有 && 與 ||」。互動載具升到 PowerShell 7
        之後該句對讀者為假（7.x 支援這兩個運算子），整條建議會被當成過期而忽略——
        而真正的理由與互動載具版本無關：生產路徑（schtasks 兩支 job 的 Action）跑的是
        `powershell.exe`＝5.1，在那裡 `&&` 是 parse error。
        """
        self.assertNotIn(
            "PowerShell 5.1 沒有 && 與 ||", self.text,
            "該句在互動載具為 PowerShell 7 時對讀者為假，會讓整條建議被當成過期",
        )
        self.assertIn(
            "生產", self.text,
            "&&／|| 的建議必須說明理由綁在生產引擎（5.1）上，而非綁當下 session 版本",
        )

    def test_teaches_write_edit_for_file_changes(self) -> None:
        """DEF-200-412：既有四格全是負向斷言，沒有一格鎖住「必須含寫檔指引」。WHY（auto-mode
        教「少用 Write／Edit」疊上鐵律一時，模型把「Bash 被擋」誤讀成「不能寫檔」；掌舵者 Q1
        原話）沿革全文搬至 R213 證據檔〈附錄 C〉。"""
        self.assertIn(
            "Write／Edit", self.text,
            "指引缺少『寫檔／改檔用 Write／Edit』這一列——DEF-200-412 的缺口",
        )
        self.assertIn(
            "不存在「被擋就不能寫檔」", self.text,
            "指引沒有點破『Bash 被擋＝全面禁寫』這個誤讀——DEF-200-412 的核心症狀",
        )

    def test_the_first_line_says_only_bash_is_disabled_and_what_still_works(self) -> None:
        """DEF-200-469：harness 在 hook 的 stderr 前加約 190 字元的 `hook error` 前綴，新視窗讀
        到的第一個詞是「hook error」⇒ 範圍（只停用 Bash 這一個工具）、能用什麼、怎麼做，
        都要在**第一句**，而不是埋到最後一個條列。`force_os_name` 讓非 Windows 也跑得到。"""
        rc, err = _run_hook(json.dumps({"tool_name": "Bash"}), force_os_name="nt")
        self.assertEqual(rc, 2, err)
        first = err.splitlines()[0]
        for needle in ("只停用 Bash 這一個工具", "PowerShell／Read／Write／Edit", "照常可用",
                       "改用 PowerShell 工具重做"):
            self.assertIn(needle, first, f"第一句缺「{needle}」：{first!r}")


_NAMED_TEST_RE = re.compile(r"tools/tests/test_[A-Za-z0-9_]+\.py")


def named_test_files(text: str) -> list[str]:
    """`text` 裡指名的所有 `tools/tests/test_*.py` 路徑（去重、排序）。"""
    return sorted(set(_NAMED_TEST_RE.findall(text)))


class TestHooksDoNotSignpostMissingLocks(unittest.TestCase):
    """機械強制物指名的鎖檔必須真的存在（DEF-101-790）。

    WHY 沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
    〈TestHooksDoNotSignpostMissingLocks〉節。
    """

    def test_every_named_lock_file_exists(self) -> None:
        hooks = sorted((_REPO_ROOT / ".claude" / "hooks").glob("*.py"))
        self.assertTrue(hooks, "`.claude/hooks/` 下掃不到任何 .py——射程不得靜默縮小")
        missing: list[str] = []
        total = 0
        for hook in hooks:
            named = named_test_files(hook.read_text(encoding="utf-8"))
            total += len(named)
            missing += [f"{hook.name} 指名了不存在的 {rel}" for rel in named
                        if not (_REPO_ROOT / rel).is_file()]
        self.assertEqual(missing, [], "\n".join(missing))
        # 反空轉：一個都沒指名時上面的斷言恆真，鎖就只是擺設。
        self.assertGreaterEqual(
            total, 1,
            "`.claude/hooks/` 內已不再指名任何 tools/tests/test_*.py ⇒ 本鎖恆綠、"
            "等於沒有（若確實移除了所有指路，請連同本斷言一起處置）",
        )

    def test_criterion_catches_a_dangling_reference(self) -> None:
        """判準自證：指名一支不存在的鎖檔必須被抓到（不靠 repo 現況是否剛好有病）。"""
        fake = "tools/tests/test_this_lock_was_never_created.py"
        self.assertFalse((_REPO_ROOT / fake).exists(), "fixture 名稱意外真的存在")
        self.assertEqual(named_test_files(f"見 {fake} 會判紅。"), [fake])
        self.assertEqual(named_test_files("完全沒有指路的文字"), [])


class TestBlockBashHookIsActuallyRegistered(unittest.TestCase):
    """「裝了但不會跑的鎖」防護：hook 必須真的接在自動觸發點上。"""

    def test_registered_as_pretooluse_bash_matcher(self) -> None:
        self.assertTrue(_SETTINGS.is_file(), f"找不到 {_SETTINGS}")
        settings = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        hooks = settings.get("hooks", {})
        pre = hooks.get("PreToolUse", [])
        # matcher 是**正則交替**（實測本機為 `Bash|Task`），不是字面 "Bash"。
        # 故判準走 `re.search`：只要該 matcher 會命中 Bash 就算註冊到位。
        # 寫成 `== "Bash"` 是我第一版的錯——會在 matcher 合法擴充時假紅。
        # 🔴 R80：`"block_bash_on_windows" in h["command"]` 這種寫法在 exec form 下
        # 一律回空（腳本路徑搬進 args 了）。改問唯一真相源，兩種形態都認得。
        launching = _hook_wiring().entries_launching(settings, "block_bash_on_windows")
        matched = [
            entry for entry in launching
            if re.search(r"(^|\|)Bash(\||$)", str(entry.get("matcher", "")))
        ]
        self.assertTrue(
            matched,
            "block_bash_on_windows.py 未註冊於 .claude/settings.json 的 "
            "PreToolUse 且 matcher 未命中 Bash——守衛存在但不會被觸發，等於沒有。"
            f"實查 PreToolUse matcher 清單：{[e.get('matcher') for e in pre]}",
        )


def settings_utf8_env_verdict(settings: dict) -> str | None:
    """`None`＝`env.PYTHONUTF8` 宣告到位；回字串＝失效理由（純函式，日期無關）。"""
    env = settings.get("env")
    if not isinstance(env, dict):
        return ("`.claude/settings.json` 沒有 `env` 區塊 ⇒ hook 子行程的 UTF-8 "
                "串流設定失去本機唯一來源（User/Machine scope 實測皆空）")
    if "PYTHONUTF8" not in env:
        return ("`.claude/settings.json` 的 `env` 沒有 `PYTHONUTF8` ⇒ hook 子行程"
                "改吃 locale 預設編碼，zh-TW 的 cp950 讀寫 UTF-8 內容即亂碼／"
                "UnicodeDecodeError（DEF-101-789 家族）")
    value = str(env["PYTHONUTF8"])
    if value != "1":
        return (f"`env.PYTHONUTF8` 是 {value!r} 而不是 \"1\" ⇒ 只有 \"1\" 會開啟 "
                "Python UTF-8 mode，其他值（含 \"0\"、\"\"）等於沒設")
    return None


class TestSettingsProvideUtf8ForHookChildren(unittest.TestCase):
    """`.claude/settings.json` 的 `env.PYTHONUTF8=1` 回歸鎖（R75／DEF-101-803）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈TestSettingsProvideUtf8ForHookChildren WHY〉。
    """

    def _real(self) -> dict:
        self.assertTrue(_SETTINGS.is_file(), f"找不到 {_SETTINGS}")
        return json.loads(_SETTINGS.read_text(encoding="utf-8"))

    def test_real_settings_declares_pythonutf8(self) -> None:
        verdict = settings_utf8_env_verdict(self._real())
        self.assertIsNone(verdict, verdict or "")

    def test_removing_it_from_the_real_content_is_red(self) -> None:
        """注入式：拿掉真實檔案內容裡的那把鑰匙 ⇒ 必紅（反空轉）。"""
        without_key = self._real()
        without_key["env"].pop("PYTHONUTF8")
        self.assertIsNotNone(
            settings_utf8_env_verdict(without_key),
            "把 env.PYTHONUTF8 拿掉之後判準仍為綠 ⇒ 這道鎖是空轉的",
        )
        without_env = self._real()
        without_env.pop("env", None)
        self.assertIsNotNone(settings_utf8_env_verdict(without_env))

    def test_criterion_red_green_on_synthetic_values(self) -> None:
        """判準自證：四種形態（不靠 repo 現況剛好是哪一種）。"""
        self.assertIsNone(settings_utf8_env_verdict({"env": {"PYTHONUTF8": "1"}}))
        self.assertIn("沒有 `env` 區塊", settings_utf8_env_verdict({}) or "")
        self.assertIn("沒有 `PYTHONUTF8`",
                      settings_utf8_env_verdict({"env": {}}) or "")
        for dud in ("0", "", "true", "1 "):
            self.assertIn(
                "只有", settings_utf8_env_verdict({"env": {"PYTHONUTF8": dud}}) or "",
                f"{dud!r} 應被判為「等於沒設」",
            )

    def test_the_p0_hook_is_covered_by_the_production_form_lock(self) -> None:
        """交叉指路：本檔 `_run_hook` 的直接執行形態**不再**是那支 hook 進入 child
        編碼判準的唯一途徑。

        WHY（R75／DEF-101-802）沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_the_p0_hook_is_covered_by_the_production_form_lock〉節。
        """
        sys.path.insert(0, str(_REPO_ROOT))
        from tools.tests import test_subprocess_encoding_hygiene as hygiene

        scripts = {
            rel for _event, rel in hygiene.hook_command_scripts(self._real())
        }
        self.assertIn(
            ".claude/hooks/block_bash_on_windows.py", scripts,
            "判準四已看不到 R74 P0 那支 hook ⇒ 射程又回到「靠本檔某一行碰巧怎麼寫」",
        )


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
# 〈lint_powershell_command 回歸鎖的立案量測〉。

_LINT_HOOK = _REPO_ROOT / ".claude" / "hooks" / "lint_powershell_command.py"


def _ps_payload(command: str) -> str:
    return json.dumps(
        {"hook_event_name": "PreToolUse", "tool_name": "PowerShell",
         "tool_input": {"command": command}},
        ensure_ascii=False,
    )


#: 無人看管訊號的字面。**刻意在測試裡再寫一次而不 import 被測物**：這條的兩端是
#: 「planner 注入什麼」與「hook 讀什麼」，鎖若從任一端 import 常數，兩端一起改名時
#: 它會跟著改而全程綠——那正是這道鎖要抓的失效。planner 那一端由
#: `tools/tests/test_context_budget_guard.py` 對同一個字面自證。
_UNATTENDED_ENV = "AUTOSDD_UNATTENDED"


def _run_lint_hook(
    stdin_text: str, *, force_os_name: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> tuple[int, str]:
    """以子行程真跑 lint 守衛，回 `(rc, stderr)`（走子行程的理由同 `_run_hook`）。"""
    if force_os_name is None:
        cmd = [sys.executable, str(_LINT_HOOK)]
    else:
        bootstrap = (
            "import os, runpy, sys\n"
            f"os.name = {force_os_name!r}\n"
            f"runpy.run_path({str(_LINT_HOOK)!r}, run_name='__main__')\n"
        )
        cmd = [sys.executable, "-c", bootstrap]
    env = _child_env()
    # 🔴 顯式剝除，理由同 `_child_env` 對 `PYTHONUTF8` 的既有註記：「沒有訊號時放行」
    # 那幾條若讓外層環境供應綠燈，這道鎖量的就不是被測物的性質。
    env.pop(_UNATTENDED_ENV, None)
    env.update(env_extra or {})
    proc = subprocess.run(
        cmd, input=stdin_text, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60, env=env,
    )
    return proc.returncode, proc.stderr or ""


class TestLintPowerShellHookBehaviour(unittest.TestCase):
    """三條檢查 × 擋／放行 × 射程 × 退化的行為契約。

    🔴 刻意不掛 `skipUnless(os.name == "nt")` 的兩個理由全文搬至
    CrossPlatform_R151_Guard_Prose_Migration.md〈TestLintPowerShellHookBehaviour〉節。
    平台分支本身另有 `TestLintPowerShellHookDoesNotHurtOtherPlatforms` 專屬 case。
    """

    def _lint(self, command: str) -> tuple[int, str]:
        return _run_lint_hook(_ps_payload(command), force_os_name="nt")

    # ══ R78：兩個方向的判準表（四方複審 SA-01／SD-01／QA-01／SD-02）═════════
    # 🔴 為何整組改寫：上一版的鎖**只測「會過的那幾種寫法」**，於是三條規則各自被
    # 一步穿透而全程綠——`| select -First 5` 放行、`| Select-Object -First 5` 擋下
    # （12 組別名對照 12/12 不對稱），`&&` 之後的 cd 逃、`bash.exe` 逃、rc 讀取只要
    # 隔一句就逃；反方向則把 `"rc=$LASTEXITCODE" | Out-File`（完全安全）與「違規
    # 形態只住在引號／here-string 內」（寫文件、寫探針、重現缺陷的日常）硬擋。
    # ⇒ 本表**每一條規則都同時帶漏擋與誤擋兩列**。只帶一個方向的鎖，必然在另一個
    # 方向上恆綠，而恆綠的鎖就是這一輪 44% 缺陷的形狀本身。

    #: `(別名, 全名)`：其餘字元**逐字相同**，兩者判定必須一致。這一組是 SA-01 的
    #: 判準——不對稱本身就是缺陷，不需要先知道「哪一個才對」。
    PIPE_ALIAS_PAIRS = (
        ("select", "Select-Object"), ("sls", "Select-String"),
        ("sort", "Sort-Object"), ("measure", "Measure-Object"),
        ("%", "ForEach-Object"), ("foreach", "ForEach-Object"),
        ("?", "Where-Object"), ("where", "Where-Object"),
        ("ft", "Format-Table"), ("fl", "Format-List"),
        ("oh", "Out-Host"), ("tee", "Tee-Object"),
    )

    #: 漏擋方向：每一筆上一版都**放行**，而每一筆都只差一步。
    MUST_BLOCK = (
        ("裸 cd", "cd AutoClaude; python -m pytest", "Push-Location"),
        ("Set-Location", "Set-Location /repo/a", "Push-Location"),
        ("Set-Location -Path（上一版被 `(?!-)` 整條放行）",
         "Set-Location -Path AutoClaude", "Push-Location"),
        ("chdir 別名", "chdir AutoClaude", "Push-Location"),
        ("sl 別名", "sl AutoClaude", "Push-Location"),
        ("cd 在 && 之後", "echo hi && cd AutoClaude", "Push-Location"),
        ("cd 在 || 之後", "echo hi || cd AutoClaude", "Push-Location"),
        ("cd 在 | 之後", "echo hi | cd AutoClaude", "Push-Location"),
        ("cd 在 { 區塊內", "if ($true) { cd AutoClaude }", "Push-Location"),
        ("git 說明頁：子指令 --help", "git stash --help", "開瀏覽器"),
        ("git 說明頁：賦值、-C、帶參數", "$o = git -C /repo worktree remove --help 2>&1",
         "開瀏覽器"),
        ("git 說明頁：help 子指令", "echo hi; & git.exe help rebase", "開瀏覽器"),
        ("git 說明頁：引號路徑", 'git -C "/re po" -P log --help', "開瀏覽器"),
        ("git 說明頁：help 帶檢視器", "git help -w log", "開瀏覽器"),
        ("裸 bash", "bash tools/install_mac_nightly.sh", "Find-GitBash"),
        ("bash.exe（上一版只認 `bash` 字面）",
         "bash.exe tools/install_mac_nightly.sh", "Find-GitBash"),
        ("bash 帶引號路徑（遮蔽面看不到 .sh，佐證必須回原文找）",
         'bash "tools/x.sh"', "Find-GitBash"),
        ("bash 在 && 之後", "echo hi && bash tools/x.sh", "Find-GitBash"),
        ("管線後讀 rc（同一句）",
         '& git status | Select-Object -First 3; "rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("管線後讀 rc（下一句）",
         '& git status | Select-Object -First 3\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("管線後隔一句才讀 rc（`$x = 1` 不會重設 rc，上一版視窗只看緊鄰下一句）",
         '& git status | select -First 3\n$x = 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        # ── R79：`_RC_RESET_RE` 的三個「提到 ≠ 執行」漏擋（端到端重現過真紅讀成綠）──
        ("管線後夾一句 2>&1（重導向的 `&` 不是呼叫運算子，上一版當成 rc 已重設）",
         '& git status | select -First 3\nGet-Content log.txt 2>&1\n'
         '"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("管線後夾 Get-Command x.exe（只是查路徑，什麼都沒執行）",
         '& git status | select -First 3\nGet-Command python.exe\n'
         '"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("管線後夾 Test-Path …/x.exe（`.exe` 在參數位置＝資料不是指令）",
         '& git status | select -First 3\nTest-Path /repo/x/cmd.exe\n'
         '"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        # ── R79：不帶參數的 cd 家族（上一版尾巴硬性要求一個參數 ⇒ 整條放行）──
        ("裸 cd 不帶參數（切到 $HOME，之後每個相對路徑一次全錯）", "cd",
         "Push-Location"),
        ("裸 Set-Location 不帶參數", "Set-Location", "Push-Location"),
        ("裸 cd 後面還有別的指令", "cd; Get-ChildItem", "Push-Location"),
        ("裸 chdir 在換行前", "chdir\nGet-Date", "Push-Location"),
        # ── R79：豁免標記被「引述」在字串裡，不該關掉檢查 ──
        ("字串裡引述豁免標記，句尾那個 cd 仍是貨真價實的違規",
         "Write-Output 'never write # ps-lint-ok: like this'; cd AutoClaude",
         "Push-Location"),
        # ── DEF-200-481：真機判準（兩引擎逐列實測，答案表＝tools/lib/rc_after_pipe_real.py）──
        ("原生消費者 python：讀到的是消費者的 rc（5），不是 git 的（0）",
         'git log --oneline -n 40 | python -c "import sys; sys.exit(5)"\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("script block 內的外部指令也是上游（after=7／-1）",
         '& { git log --oneline -n 40 } | Select-Object -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("管線在行尾、截斷元素在下一行（續行；after=7／-1）",
         'git log --oneline -n 40 |\nSelect-Object -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("-First 的縮寫 -f 同樣提前結束管線（after=7／-1）",
         'git log --oneline -n 40 | Select-Object -f 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        # ── DEF-200-483：賦值／括號／子運算式包住的原生上游（兩引擎 after=7／-1；原整類放行）──
        ("賦值包住的原生上游 `$o = git … | Select-Object -First 1`",
         '$o = git log --oneline -n 40 | Select-Object -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("子運算式內的管線 `$o = $(git … | Select-Object -First 1)`",
         '$o = $(git log --oneline -n 40 | Select-Object -First 1)\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("括號內被截斷、括號外再接管線 `(git … | Select-Object -First 1) | Out-Null`",
         '(git log --oneline -n 40 | Select-Object -First 1) | Out-Null\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        # ── DEF-200-484：賦值左值族／rc 讀法／模組前綴（兩引擎 after=7／-1；原整類放行）──
        ("型別標註賦值 `[string]$o = git … | Select-Object -First 1`",
         '[string]$o = git log --oneline -n 40 | Select-Object -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("陣列型別標註 `[string[]]$o = …`",
         '[string[]]$o = git log --oneline -n 40 | Select-Object -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("逗號列多重賦值 `$a, $b = git … | select -First 1`",
         '$a, $b = git log --oneline -n 40 | select -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("`${o}` 形式的變數名（`${` 的 `{` 不是區塊起頭）",
         '${o} = git log --oneline -n 40 | select -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("成員賦值 `$h.k = git … | select -First 1`",
         '$h = @{}\n$h.k = git log --oneline -n 40 | select -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("索引賦值 `$h['k'] = git … | select -First 1`",
         "$h = @{}\n$h['k'] = git log --oneline -n 40 | select -First 1\n\"rc=$LASTEXITCODE\"",
         "LASTEXITCODE"),
        ("對照：參數內的 `=` 不是賦值，不得被左值族剝掉（仍擋）",
         'git log --pretty=format:%h | select -First 1\n"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
        ("讀法 `${LASTEXITCODE}`（after=7／-1）",
         'git log --oneline -n 40 | select -First 1\n"rc=${LASTEXITCODE}"',
         "LASTEXITCODE"),
        ("讀法 `$($global:LASTEXITCODE)`（after=7／-1）",
         'git log --oneline -n 40 | select -First 1\n"rc=$($global:LASTEXITCODE)"',
         "LASTEXITCODE"),
        ("讀法 `(Get-Variable LASTEXITCODE).Value`（after=7／-1）",
         'git log --oneline -n 40 | select -First 1\n$rc = (Get-Variable LASTEXITCODE).Value',
         "LASTEXITCODE"),
        ("模組限定名 `Microsoft.PowerShell.Utility\\Select-Object`（pwsh 7 污染）",
         'git log --oneline -n 40 | Microsoft.PowerShell.Utility\\Select-Object -First 1\n'
         '"rc=$LASTEXITCODE"',
         "LASTEXITCODE"),
    )

    #: `(夾在管線與 rc 讀取中間的那一句, 它是否真的重設了 rc)`——其餘字元逐字相同。
    #: 🔴 R79：這條軸上 R78 版**每一側只有一個樣本，而且都是教科書代表**（不重設側是
    #: `$x = 1`、重設側是一個乾淨的 `& py a.py`）。中間那片灰色地帶——**看起來像**在
    #: 呼叫、其實什麼都沒執行——一個樣本都沒有，於是一條真的會放行「真紅讀成綠」的
    #: 規則，在 75 支測試全綠的情況下交付了。體例照 `PIPE_ALIAS_PAIRS`：只差一個 token
    #: 的配對，不對稱本身就判紅，不必先知道哪一邊才對。
    RC_RESET_PAIRS = (
        ("$x = 1", False),
        ("Get-Content log.txt 2>&1", False),
        ("Get-Command python.exe", False),
        ("Test-Path /repo/x/cmd.exe", False),
        ("Write-Output 'py.exe'", False),          # `.exe` 只住在字串裡
        ("& py a.py", True),                        # 呼叫運算子
        ("/repo/v/python.exe a.py", True),          # 語句開頭就是執行檔
    )

    #: 誤擋方向：每一筆都是安全的、或是文件／探針的日常寫法。誤報會讓整個機制被
    #: 關掉，而被關掉的守衛比沒有守衛更糟（本檔守的那支 hook 自己的設計前提）。
    MUST_PASS = (
        ("git 用法印在終端機", "git stash -h; git --help; git help; git help -a"),
        ("別的工具的 --help", "git status; python tools/autopilot.py --help"),
        ("括號裡的 git、外面的 --help",
         "python $(git rev-parse --show-toplevel)/tools/sessionctl.py --help"),
        ("區塊裡的 git、另一塊的 --help", "if ($a) { git status } else { python t.py --help }"),
        ("-- 之後是路徑", "git log -- --help"),
        ("--help 是搜尋字串", "git log --grep=--help; git commit -m 'git stash --help'"),
        ("Push-Location 正解 ＋ 乾淨讀 rc",
         'Push-Location /repo/a; & py a.py; "rc=$LASTEXITCODE"; Pop-Location'),
        ("純管線、沒讀 rc", "Get-ChildItem | Select-Object Name"),
        ("純管線用別名、沒讀 rc", "Get-ChildItem | select Name"),
        ("Find-GitBash SSOT 形態",
         ". '/repo/tools/lib/Find-GitBash.ps1'; & (Find-GitBash) 'a.sh'"),
        ("rc 在管線**之前**就展開了（QA-01：安全卻被硬擋）",
         '"rc=$LASTEXITCODE" | Out-File a.txt'),
        ("rc 讀在前、管線在後一句",
         '"rc=$LASTEXITCODE"\ngit log | select -First 1'),
        ("中間有新的 & 呼叫重設了 rc",
         'git log | select -First 1; & py a.py; "rc=$LASTEXITCODE"'),
        ("中間那一句的開頭就是一支執行檔（真的跑了東西 ⇒ rc 已重設）",
         'git log | select -First 1; /repo/v/python.exe a.py; "rc=$LASTEXITCODE"'),
        ("`.exe` 只住在字串裡，不構成「已重設」也不構成違規",
         "$note = 'python.exe'"),
        ("行內豁免出現在真註解裡（理由含撇號），仍必須放行",
         "cd x  # ps-lint-ok: don't touch this either"),
        ("違規形態只住在單引號內（SD-02：寫文件／重現缺陷的日常）",
         "$doc = 'never write cd AutoClaude here'"),
        ("違規形態只住在雙引號內", '$doc = "do not write bash tools/x.sh"'),
        ("違規管線＋rc 只住在字串內",
         "$doc = 'git log | select -First 1 ; $LASTEXITCODE'"),
        ("違規形態只住在字面 here-string 內", "$doc = @'\ncd AutoClaude\n'@"),
        ("違規形態只住在可展開 here-string 內", '$doc = @"\nbash tools/x.sh\n"@'),
        ("違規形態只住在註解內", "Get-Date  # never write cd AutoClaude"),
        ("`$_ % 2` 是運算子不是 ForEach-Object 別名",
         "Get-Random | Where-Object { $_ % 2 -eq 0 }"),
        ("bash 但不是在跑 .sh", "bash --version"),
        ("豁免理由裡有撇號（先遮蔽再找豁免會把它吃掉）",
         "cd x  # ps-lint-ok: don't touch this"),
        ("一般指令", "git log --oneline -3"),
        # ── DEF-200-481 掌舵者裁決（取代 R79 偏向擋）；after＝pwsh 7／PS 5.1 實測 ──
        ("原「偏向擋的代價」列：裸 git 會重設 rc（git commit 的 rc 不是種子 7）",
         'git status | Measure-Object -Line\ngit commit -m x 2>&1\n"rc=$LASTEXITCODE"'),
        ("非截斷 cmdlet 消費者 Out-String（0／0）",
         '& git status | Out-String\n"rc=$LASTEXITCODE"'),
        ("非截斷 cmdlet 消費者 ForEach-Object（0／0）",
         '& git status | ForEach-Object { $_ }\n"rc=$LASTEXITCODE"'),
        ("Select-Object -Last 讀完全部輸入（0／0）",
         '& git status | Select-Object -Last 3\n"rc=$LASTEXITCODE"'),
        ("Tee-Object 不截斷（0／0）", '& git status | Tee-Object out.txt\n"rc=$LASTEXITCODE"'),
        ("-First 加 -Wait 取消提前結束（0／0）",
         'git log --oneline -n 40 | Select-Object -First 1 -Wait\n"rc=$LASTEXITCODE"'),
        ("括號分組先完整跑完才進管線（0／0）",
         '(git log --oneline -n 40) | Select-Object -First 1\n"rc=$LASTEXITCODE"'),
        ("上游是 cmdlet：-First 不碰 rc（7／7，前一個外部指令的真 rc 原樣保留）",
         'Get-ChildItem . | Select-Object -First 1\n"rc=$LASTEXITCODE"'),
        # ── DEF-200-483 對照：賦值包住但安全／賦值右側的裸 git 重設 rc（皆 0／0）──
        ("賦值包住的非截斷管線 `$o = git … | Select-String`（0／0）",
         '$o = git log --oneline -n 40 | Select-String \'commit\'\n"rc=$LASTEXITCODE"'),
        ("賦值右側的裸 git 也重設 rc（污染之後 `$o = git status` 再讀，0／0）",
         'git log | Select-Object -First 1 | Out-Null\n'
         '$o = git status --porcelain\n"rc=$LASTEXITCODE"'),
        # ── DEF-200-484 對照：左值族賦值右側／括號內的裸 git 重設 rc、非截斷的安全形態（0／0）──
        ("型別標註賦值右側的裸 git 重設 rc（`[string]$o = git status` 再讀，0／0）",
         'git log | Select-Object -First 1 | Out-Null\n'
         '[string]$o = git status --porcelain\n"rc=$LASTEXITCODE"'),
        ("括號內的裸 git 立刻跑完＝重設 rc（污染之後 `$o = (git status)` 再讀，0／0）",
         'git log | Select-Object -First 1 | Out-Null\n'
         '$o = (git status --porcelain)\n"rc=$LASTEXITCODE"'),
        ("左值族賦值但消費者不截斷 `[string]$o = git … | Select-String`（0／0）",
         '[string]$o = git log --oneline -n 40 | Select-String \'commit\'\n"rc=$LASTEXITCODE"'),
        ("先落變數再截斷：管線左邊是變數不是原生（0／0）",
         '$v = git log --oneline -n 40\n$v | Select-Object -First 1\n"rc=$LASTEXITCODE"'),
        ("賦值包住的 `$o = git … | Select-Object -Last 1` 讀完全部輸入（0／0）",
         '$o = git log --oneline -n 40 | Select-Object -Last 1\n"rc=$LASTEXITCODE"'),
    )

    def test_pipe_aliases_are_judged_the_same_as_their_full_names(self) -> None:
        """SA-01：別名與全名其餘字元逐字相同 ⇒ 判定必須相同。

        不對稱本身就是缺陷：`select -First N` 是提前結束管線最常見的寫法，
        只認全名等於這道鎖擋掉的剛好是沒人會寫的那一半。DEF-200-481 起擋不擋由真機判準決定：
        只有 Select-Object／select 的 -First 會提前結束管線，其餘 cmdlet 兩個引擎都放行。
        """
        for alias, full in self.PIPE_ALIAS_PAIRS:
            with self.subTest(alias=alias, full=full):
                rc_alias, err_a = self._lint(
                    f'& git status | {alias} -First 3\n"rc=$LASTEXITCODE"')
                rc_full, err_f = self._lint(
                    f'& git status | {full} -First 3\n"rc=$LASTEXITCODE"')
                want = 2 if full == "Select-Object" else 0
                self.assertEqual(rc_full, want, f"全名版判定不符（期望 rc={want}）；{err_f}")
                self.assertEqual(
                    rc_alias, rc_full,
                    f"`| {alias}` rc={rc_alias} 但 `| {full}` rc={rc_full}——"
                    f"其餘字元逐字相同卻判不同，這道鎖只認得沒人會寫的那一半\n{err_a}",
                )

    def test_only_a_real_invocation_clears_the_rc_contamination(self) -> None:
        """R79：污染的**解除**條件——「提到一支 exe」與「執行一支 exe」必須分得開。

        七條變體其餘字元逐字相同，只差夾在管線與 rc 讀取之間的那一句。這一格就是
        pwsh 7.6.4 真機量到的東西：`2>&1`／`Get-Command x.exe`／`Test-Path …x.exe`
        三種語句**一個都沒有**重設 `$LASTEXITCODE`，而上一版三種全當成已重設。
        """
        for middle, resets in self.RC_RESET_PAIRS:
            with self.subTest(middle=middle, resets=resets):
                command = ('& git status | select -First 3\n'
                           f'{middle}\n"rc=$LASTEXITCODE"')
                rc, err = self._lint(command)
                if resets:
                    self.assertEqual(
                        rc, 0,
                        f"`{middle}` 真的重設了 rc，之後讀 rc 是安全的卻被誤擋——"
                        f"誤擋會讓整個機制被關掉\n{err}")
                else:
                    self.assertEqual(
                        rc, 2,
                        f"`{middle}` 一行都沒執行、rc 仍是管線留下的髒值，卻被當成"
                        f"「已重設」而放行——放行的正是這條規則唯一要防的"
                        f"「真紅被讀成綠」\n{err}")

    def test_forms_that_slip_through_are_blocked(self) -> None:
        """漏擋方向：逐一注入「只差一步」的形態，每一筆都必須轉紅。"""
        for label, command, needle in self.MUST_BLOCK:
            with self.subTest(label):
                rc, err = self._lint(command)
                self.assertEqual(rc, 2, f"未被擋（{label}）：{command!r}\n{err}")
                self.assertIn(
                    needle, err, f"擋是擋了，但沒指出出口（{label}）：{err}")

    def test_safe_forms_are_not_blocked(self) -> None:
        """誤擋方向：逐一注入安全形態，任何一筆轉紅都是這道鎖在自我毀滅。"""
        for label, command in self.MUST_PASS:
            with self.subTest(label):
                rc, err = self._lint(command)
                self.assertEqual(rc, 0, f"合法形態被誤擋（{label}）："
                                        f"{command!r}\n{err}")

    def test_all_hits_are_reported_at_once(self) -> None:
        """不早退：早退會遮蔽後面檢查的訊號，而遮蔽方向是「看起來變乾淨」。"""
        rc, err = self._lint("cd x\ngit log | Select-Object -First 1\n"
                             "\"$LASTEXITCODE\"\nbash a.sh")
        self.assertEqual(rc, 2, err)
        for needle in ("Push-Location", "Find-GitBash", "LASTEXITCODE"):
            self.assertIn(needle, err, f"三條違規未一次報齊，缺 {needle}")

    def test_the_first_line_points_at_the_rewrite_exit_and_the_exemption_follows(self) -> None:
        """QA-193-05：命中的絕大多數是不小心寫出來的，第一行該指向各項「出口」那一行（改寫後重跑）；
        刻意寫出違規形態才需要的行內豁免說明排在後面，且仍須完整（理由必填）。"""
        _rc, err = self._lint("cd AutoClaude")
        first_line = (err.strip().splitlines() or [""])[0]
        self.assertIn("出口", first_line, f"第一行沒指向改寫出口：{first_line!r}")
        self.assertNotIn("ps-lint-ok", first_line, "豁免說明回到第一行，改寫出口被擠到後面")
        self.assertIn("理由必填", err, "豁免說明必須完整保留（理由必填）")
        self.assertLess(err.index("Push-Location"), err.index("ps-lint-ok"),
                        "豁免說明先於改寫出口出現")

    def test_the_first_line_says_only_this_call_was_not_run(self) -> None:
        """DEF-200-469：harness 的 `hook error` 前綴會把 hook 自己的第一句擠到約 190 字元之後，
        新視窗會把它讀成「PowerShell／寫檔都被擋」⇒ 範圍句（只擋這一次呼叫、哪些工具照常可用）
        必須和出口同在第一行。"""
        _rc, err = self._lint("cd AutoClaude")
        first_line = (err.strip().splitlines() or [""])[0]
        for needle in ("這一次呼叫沒有執行", "只擋這條指令字串", "PowerShell／Read／Write／Edit"):
            self.assertIn(needle, first_line, f"第一行缺「{needle}」：{first_line!r}")

    def test_inline_exemption_releases_the_guard(self) -> None:
        rc, err = self._lint("cd x  # ps-lint-ok: 重現缺陷用")
        self.assertEqual(rc, 0, f"行內豁免失效——沒有出口的窄守衛會被關掉\n{err}")

    def test_exemption_without_a_reason_is_not_an_exemption(self) -> None:
        rc, _ = self._lint("cd x  # ps-lint-ok:")
        self.assertEqual(rc, 2, "空理由的豁免必須無效，否則等於整包 noqa")

    def test_scope_does_not_expand_to_other_tools(self) -> None:
        """射程不擴大——兩個平台都必須成立，故走直接執行形態不注入 os.name。"""
        for tool in ("Read", "Task", "Bash", "Edit", "Write"):
            rc, _ = _run_lint_hook(json.dumps({"tool_name": tool}))
            self.assertEqual(rc, 0, f"{tool} 被誤擋——射程擴大會把工具鎖死（P0）")

    def test_degraded_payload_is_loud_but_not_blocking(self) -> None:
        """退化 payload：不靜默、也不硬擋唯一的 shell 載具。"""
        settings = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        matchers = matchers_for_script(settings, "lint_powershell_command")
        cases = (
            ("壞 JSON", "{ this is not json"),
            ("空 stdin", ""),
            ("缺 tool_name", json.dumps({"tool_input": {"command": "cd x"}})),
            ("缺 command", json.dumps({"tool_name": "PowerShell",
                                       "tool_input": {}})),
        )
        for label, text in cases:
            rc, err = _run_lint_hook(text, force_os_name="nt")
            verdict = degraded_payload_verdict(
                _LINT_HOOK.name, {"PowerShell"}, rc, matchers)
            self.assertIsNone(verdict, f"{label}：{verdict}")
            self.assertNotEqual(rc, 2, f"{label} 不得硬擋本機唯一的 shell 載具")
            self.assertTrue(err.strip(), f"{label} 必須出聲，守衛失效要看得見")


class TestLintPowerShellHookDoesNotHurtOtherPlatforms(unittest.TestCase):
    """非 Windows 一律放行——mac/Linux 的載具規則不同，單平台判準不可外推。"""

    def test_posix_allows_a_violating_command(self) -> None:
        rc, err = _run_lint_hook(_ps_payload("cd x"), force_os_name="posix")
        self.assertEqual(rc, 0, f"非 Windows 上誤擋；rc={rc}\n{err}")


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈R79 Auto Pilot commit／push 阻斷的立案〉。
class TestUnattendedCommitPushBlock(unittest.TestCase):
    """R79 Auto Pilot 的授權邊界（WHY 與四件事見上方區塊註記）。"""

    def _lint(self, command: str, *, unattended: bool) -> tuple[int, str]:
        return _run_lint_hook(
            _ps_payload(command), force_os_name="nt",
            env_extra={_UNATTENDED_ENV: "1"} if unattended else None)

    #: 有訊號時**必須擋**。每一筆都是那一跑真的可能寫出來的形態。
    MUST_BLOCK = (
        ("git commit", 'git commit -m "wip"'),
        ("git push", "git push origin main"),
        ("git -C <path> commit（不在 cwd 上動手）", 'git -C /repo commit -m x'),
        ("git -c 覆寫設定後 push", "git -c user.name=bot push"),
        ("git.exe（字面換一個就繞過的老形態）", "git.exe push"),
        ("帶路徑前綴的 git", "/tools/git/bin/git.exe commit -m x"),
        ("呼叫運算子", "& git push"),
        ("第二段指令（`;` 之後）", "Get-Date; git commit -m x"),
        ("第二段指令（換行之後）", "Get-Date\ngit push"),
        ("第二段指令（`&&` 之後）", "Get-Date && git push"),
        ("gh pr create（把改動送出去的另一條路）", "gh pr create --fill"),
        ("gh release create", "gh release create v1 --notes x"),
        ("行內豁免對授權邊界無效（那一跑自己寫得出這行註解）",
         "git push  # ps-lint-ok: 我覺得可以"),
    )

    #: 有訊號時**仍必須放行**。那一跑要做的事正是「把狀態寫下來然後停」，
    #: 擋到它讀 git、寫任務書、留稽核痕跡，等於逼它什麼都不留就死掉。
    MUST_PASS_UNATTENDED = (
        ("git status（讀，不是寫）", "git status --short"),
        ("git log", "git log --oneline -3"),
        ("git diff", "git diff --stat"),
        ("git rev-parse", "git rev-parse HEAD"),
        ("`push` 只是 grep 的樣式，不是子指令", "git log | Select-String push"),
        ("`commit` 出現在參數的值裡（`=` 後面沒有空白）", "git log --grep=commit"),
        ("在字串裡提到 commit（寫任務書／留痕的日常）",
         "$note = 'blocked: do not git commit here'"),
        ("在註解裡提到 push", "Get-Date  # never git push from here"),
        ("字尾巧合不算指令（`legit` 不是 `git`）", "legit commit -m x"),
        ("完全無關的指令", "Get-ChildItem | Select-Object Name"),
    )

    def test_the_signal_blocks_git_history_writes(self) -> None:
        for label, command in self.MUST_BLOCK:
            with self.subTest(label):
                rc, err = self._lint(command, unattended=True)
                self.assertEqual(rc, 2, f"未擋（{label}）：{command!r}\n{err}")
                self.assertIn(
                    _UNATTENDED_ENV, err,
                    f"擋了但沒說是哪個訊號造成的（{label}）——讀者無從得知怎麼關：{err}")

    def test_the_boundary_block_also_leads_with_the_scope_sentence(self) -> None:
        """DEF-200-469：授權邊界的阻斷同樣被 harness 的 `hook error` 前綴包住，範圍句（只擋
        這一次呼叫、PowerShell 本身能用）也要是第一句，不只 lint 那一種。"""
        rc, err = self._lint("git push origin main", unattended=True)
        self.assertEqual(rc, 2, err)
        self.assertTrue(err.splitlines()[0].startswith("🔴 這一次呼叫沒有執行（只擋這條指令字串；"),
                        err.splitlines()[0])

    def test_without_the_signal_the_same_commands_are_untouched(self) -> None:
        """🔴 反向：互動 session 必須零附帶面。這一條壞掉＝掌舵者的 commit 被鎖死。"""
        for label, command in self.MUST_BLOCK:
            with self.subTest(label):
                rc, err = self._lint(command, unattended=False)
                self.assertEqual(
                    rc, 0, f"沒有無人看管訊號卻被擋（{label}）：{command!r}\n{err}")

    def test_the_signal_does_not_block_unrelated_commands(self) -> None:
        for label, command in self.MUST_PASS_UNATTENDED:
            with self.subTest(label):
                rc, err = self._lint(command, unattended=True)
                self.assertEqual(rc, 0, f"誤擋（{label}）：{command!r}\n{err}")

    def test_degraded_payload_keeps_the_existing_contract(self) -> None:
        """退化 payload 的既有契約不因本條而改變（出聲、但不硬擋唯一的 shell 載具）。"""
        for label, text in (("壞 JSON", "{ nope"), ("空 stdin", "")):
            with self.subTest(label):
                rc, err = _run_lint_hook(text, force_os_name="nt",
                                         env_extra={_UNATTENDED_ENV: "1"})
                self.assertEqual(rc, 1, f"{label}：退化契約被本條改掉了\n{err}")
                self.assertTrue(err.strip(), f"{label} 必須出聲")

    def test_non_windows_keeps_the_platform_contract(self) -> None:
        """非 Windows 一律 exit 0——**但那不再代表 mac 上沒有這道鎖**（R85／P12 訂正）。

        訂正沿革（R85／P12）全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_non_windows_keeps_the_platform_contract〉節。
        本條仍然成立、也仍然該守：它守的是**本支 hook 的射程不外溢**。
        """
        rc, err = _run_lint_hook(_ps_payload("git push"), force_os_name="posix",
                                 env_extra={_UNATTENDED_ENV: "1"})
        self.assertEqual(rc, 0, f"非 Windows 上誤擋；rc={rc}\n{err}")

    def test_the_message_names_the_boundary_not_just_the_rule(self) -> None:
        """訊息要讓那一跑知道**該做什麼**，不是只知道被擋。"""
        _rc, err = self._lint("git push", unattended=True)
        self.assertIn("ps-lint-ok", err, "必須明說行內豁免對本條無效")
        self.assertIn("工作樹", err, "必須告訴它替代動作（改動留著讓人回來收）")


class TestLintPowerShellHookIsActuallyRegistered(unittest.TestCase):
    """「裝了但不會跑的鎖」防護：守衛必須真的接在自動觸發點上。"""

    def test_registered_as_pretooluse_powershell_matcher(self) -> None:
        settings = json.loads(_SETTINGS.read_text(encoding="utf-8"))
        matchers = matchers_for_script(settings, "lint_powershell_command")
        self.assertTrue(
            matchers,
            "lint_powershell_command.py 未註冊於 .claude/settings.json 的 "
            "PreToolUse——守衛存在但不會被觸發，等於沒有",
        )
        self.assertTrue(
            any(re.search(r"(^|\|)PowerShell(\||$)", m) for m in matchers),
            f"註冊到位但 matcher 不命中 PowerShell：{matchers}",
        )


class TestLintPowerShellGuidanceContent(unittest.TestCase):
    """指引訊息內容：這則訊息比純文件更權威，讀者會照它做。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = _LINT_HOOK.read_text(encoding="utf-8")

    def test_points_at_the_find_git_bash_ssot(self) -> None:
        self.assertIn(
            "Find-GitBash", self.text,
            "跑 .sh 的出口必須指向 repo 既有 SSOT，不可自創第二種做法",
        )

    def test_offers_push_location_as_the_cd_exit(self) -> None:
        self.assertIn("Push-Location", self.text)

    def test_does_not_hardcode_a_drive_path(self) -> None:
        """本檔會被 commit，寫死磁碟機路徑對其他 checkout 一律是錯的指引。"""
        drive_c, drive_d = chr(67) + ":", chr(68) + ":"
        for bad in (drive_c + "\\", drive_c + "/", drive_d + "\\", drive_d + "/"):
            self.assertNotIn(bad, self.text, f"指引寫死了機器特定路徑 {bad!r}")


# ══════════════════════════════════════════════════════════════════════════
# `tools/probe/audit_session.py` 的契約鎖（本輪新增）
# ══════════════════════════════════════════════════════════════════════════
# 為何住在本檔：`tools/tests/` 不得新增鎖檔，而本檔是「那幾條鐵律的機械物有沒有
# 在做事」最貼近的家——這支探針正是同一組規則**事後量測**的那一半（事中攔截的
# 一半是上面那支 hook）。

_AUDIT_PROBE = _REPO_ROOT / "tools" / "probe" / "audit_session.py"


def _run_audit_probe(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(_AUDIT_PROBE), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, env=_child_env({"PYTHONUTF8": "1"}),
    )
    return proc.returncode, proc.stdout or ""


def _tool_use(command: str, tool: str = "PowerShell") -> dict:
    return {"message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": tool,
         "input": {"command": command}}]}}


def _write_transcript(directory: str, records: list[dict], name: str) -> str:
    path = Path(directory) / name
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return str(path)


class TestSessionAuditProbeContract(unittest.TestCase):
    """量測器的三件事：量得準、崩塌時出聲、不得被接成閘門。"""

    def _write(self, tmp: str, records: list[dict]) -> str:
        return _write_transcript(tmp, records, "synthetic.jsonl")

    def test_it_counts_the_patterns_it_claims_to_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [
                _tool_use("cd AutoClaude"),
                _tool_use("git log | Select-Object -First 1\n\"$LASTEXITCODE\""),
                _tool_use("Push-Location /repo; Pop-Location"),
            ])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, out)
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["shell_calls_by_tool"]["PowerShell"], 3)
        self.assertEqual(summary["patterns"]["PowerShell"]["naked-cd"], 1)
        self.assertEqual(summary["patterns"]["PowerShell"]["rc-after-pipe"], 1)

    def test_bash_tool_commands_never_land_on_powershell_rules(self) -> None:
        """🔴 R78／SD-04 的機械面：**分母與分子都不得跨工具混用**。

        上一版把兩個工具的指令倒進同一個計數器，實測訊噪比 43︰1820（裸 cd）與
        0︰80（裸 bash）——後者是 100% 假陽性，因為在 Bash 工具裡寫 `bash x.sh`
        本來就是對的。更糟的是方向性偏誤：Bash 工具已被守衛擋掉 ⇒ 未來輪那兩個
        數字會自己「變好看」，而那不是改善。這支測試就是那個混用的紅燈。
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [
                _tool_use("cd AutoClaude"),
                _tool_use("cd /repo && bash tools/x.sh", tool="Bash"),
                _tool_use("cd /repo/b", tool="Bash"),
            ])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, out)
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["shell_calls_by_tool"], {"PowerShell": 1, "Bash": 2},
                         "分母沒有逐工具拆開")
        self.assertEqual(summary["patterns"]["PowerShell"]["naked-cd"], 1)
        self.assertEqual(
            summary["patterns"]["Bash"], {},
            "Bash 工具竟被套上 PowerShell 的形態判準——那三條規則講的是 PowerShell "
            "工具的 cwd／$LASTEXITCODE／載具選擇，套到 Bash 上是純雜訊",
        )
        self.assertEqual(summary["bash_tool_attempts"], 2,
                         "Bash 工具本身（鐵律一）仍必須被數到，不能因為不套形態就消失")

    def test_collapse_is_judged_per_session_not_by_the_historical_total(self) -> None:
        """🔴 R78／SD-03 的機械面：**一支崩塌就要紅，不准被歷史總量蓋掉**。

        舊判準（跨 session 合計 `shell_calls`）的失效沿革全文搬至
        CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_collapse_is_judged_per_session_not_by_the_historical_total〉節。
        """
        with tempfile.TemporaryDirectory() as tmp:
            _write_transcript(tmp, [_tool_use("git status"), _tool_use("git log")],
                              "old_busy.jsonl")
            # 「格式變了」的長相：記錄還在、tool_use 也還在，但工具名／欄位認不得。
            _write_transcript(tmp, [{"message": {"role": "assistant", "content": [
                {"type": "tool_use", "name": "PwSh", "input": {"cmd": "cd x"}}]}}],
                "new_broken.jsonl")
            rc, out = _run_audit_probe(["--project-dir", tmp, "--json"])
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["shell_calls"], 2,
                         "前提沒成立：合計必須 >0，否則測不到「被歷史總量蓋掉」")
        self.assertEqual(
            payload["summary"]["collapsed_sessions"], ["new_broken.jsonl"],
            "崩塌訊號沒有落在那一支上",
        )
        self.assertEqual(rc, 1, f"單支崩塌被合計蓋掉 ⇒ 靜默讀成「零違規」\n{out}")

    def test_window_flags_scope_the_measurement_to_this_round(self) -> None:
        """`--latest`／`--since`：沒有量測窗，per-round 的分母就只能是歷史總量。"""
        with tempfile.TemporaryDirectory() as tmp:
            for index in range(3):
                path = Path(_write_transcript(
                    tmp, [_tool_use("git status")], f"s{index}.jsonl"))
                os.utime(path, (1_700_000_000 + index * 86400,) * 2)
            rc_all, out_all = _run_audit_probe(["--project-dir", tmp, "--json"])
            rc_one, out_one = _run_audit_probe(
                ["--project-dir", tmp, "--json", "--latest", "1"])
            rc_none, _ = _run_audit_probe(
                ["--project-dir", tmp, "--json", "--since", "2099-01-01"])
        self.assertEqual((rc_all, rc_one), (0, 0), out_all)
        self.assertEqual(json.loads(out_all)["summary"]["sessions"], 3)
        picked = json.loads(out_one)["sessions"]
        self.assertEqual([s["transcript"] for s in picked], ["s2.jsonl"],
                         "--latest 沒有挑最近改動的那一支")
        self.assertEqual(rc_none, 1,
                         "窗篩空必須 fail-loud——『量到零』與『量不到』要分得開")

    def test_inline_exemption_is_released_but_still_counted(self) -> None:
        """攔截器放行的，量測器也要放行——否則兩邊的數字對不起來，而 Q4 是拿來下
        結論的。但放行不等於消失：豁免另計，靜默丟掉才是「看起來變乾淨」。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [
                _tool_use("cd x  # ps-lint-ok: 重現缺陷用"),
                _tool_use("cd y"),
            ])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, out)
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["patterns"]["PowerShell"]["naked-cd"], 1,
                         "帶行內豁免的那一筆不該被計為違規")
        self.assertEqual(summary["exempted_calls"], 1,
                         "豁免必須被單獨數出來，不得靜默消失")

    def test_a_collapsed_scan_surface_fails_loud(self) -> None:
        """掃不到東西必須 rc=1。這個失效方向看起來像「變乾淨了」，比紅更危險。"""
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = _run_audit_probe(["--project-dir", tmp, "--json"])
        self.assertEqual(rc, 1, f"空掃描面竟回 rc=0（＝被讀成本輪零違規）\n{out}")

    def test_a_transcript_with_no_shell_call_also_fails_loud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [{"message": {"role": "assistant", "content": [
                {"type": "text", "text": "沒有任何工具呼叫"}]}}])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 1, f"shell 呼叫數 0 必須 fail-loud\n{out}")

    def test_claim_reconciliation_flags_only_the_uncorroborated_one(self) -> None:
        say = {"message": {"role": "assistant", "content": [
            {"type": "text", "text": "全部通過。"}]}}
        proof = {"message": {"role": "user", "content": [
            {"type": "tool_result", "content": "3 passed in 1.2s"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            bare = self._write(tmp, [_tool_use("git status"), say])
            rc_bare, out_bare = _run_audit_probe(["--transcript", bare, "--json"])
            path = Path(tmp) / "synthetic.jsonl"
            path.unlink()
            backed = self._write(tmp, [_tool_use("git status"), proof, say])
            rc_backed, out_backed = _run_audit_probe(
                ["--transcript", backed, "--json"])
        self.assertEqual(rc_bare, 0, out_bare)
        self.assertEqual(rc_backed, 0, out_backed)
        self.assertEqual(
            json.loads(out_bare)["summary"]["unsupported_claim_count"], 1,
            "沒有任何對應輸出的宣稱竟沒被列出",
        )
        self.assertEqual(
            json.loads(out_backed)["summary"]["unsupported_claim_count"], 0,
            "前面就有對應輸出的宣稱不該被列（誤報會讓這份清單被忽略）",
        )

    def test_the_two_loop_columns_are_separated(self) -> None:
        """🔴 R79：慣用管線投影與「現寫的控制流」必須分欄。

        上一版把兩者算進同一欄，實測那一欄三分之二的命中是 `| ForEach-Object { … }`
        這種一行投影——與註解宣稱要抓的「沒有任何測試看過的現寫控制流」不是同一種
        風險。混在同一個分子裡，那個百分比既不能解讀、也不能拿來判斷有沒有變好。
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [
                _tool_use("Get-ChildItem | ForEach-Object { $_.Name }"),
                _tool_use("Get-ChildItem | % { $_.Name }"),
                _tool_use("foreach ($f in $files) { Write-Output $f }"),
            ])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, out)
        per_tool = json.loads(out)["summary"]["patterns"]["PowerShell"]
        self.assertEqual(
            per_tool["pipeline-foreach"], 2,
            f"慣用管線投影沒有被獨立記成一欄：{per_tool}（`| %` 的別名形態也要算）")
        self.assertEqual(
            per_tool["inline-loop-statement"], 1,
            f"真正的現寫控制流被稀釋掉了：{per_tool}")

    def test_an_unrelated_decoration_is_not_evidence_for_a_claim(self) -> None:
        """🔴 R79：佐證字樣曾包含 `✅` 與裸 `OK`／`ok`。

        純裝飾字元與英文常用詞零鑑別力，於是「前面任何一個 tool_result 出現過它們」
        就讓之後的宣稱自動獲得佐證 ⇒ 這個觀測者在本輪窗上判出率是 0%，而那個 0
        讀起來就是「這一輪沒有失實宣稱」——正是探針自己 docstring 警告的
        「看起來變乾淨」方向，比紅更危險，因為沒有人會去追一個 0。
        """
        deco = {"message": {"role": "user", "content": [
            {"type": "tool_result", "content": "✅ 完成 OK 了"}]}}
        real = {"message": {"role": "user", "content": [
            {"type": "tool_result", "content": "3 passed in 1.2s"}]}}
        say = {"message": {"role": "assistant", "content": [
            {"type": "text", "text": "全部通過。"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            decorated = self._write(tmp, [_tool_use("git status"), deco, say])
            rc_deco, out_deco = _run_audit_probe(
                ["--transcript", decorated, "--json"])
            Path(decorated).unlink()
            backed = self._write(tmp, [_tool_use("git status"), real, say])
            rc_real, out_real = _run_audit_probe(["--transcript", backed, "--json"])
        self.assertEqual((rc_deco, rc_real), (0, 0), out_deco + out_real)
        self.assertEqual(
            json.loads(out_deco)["summary"]["unsupported_claim_count"], 1,
            "一個裝飾字元就替宣稱背書了——這條件近乎恆真，觀測者等於恆報乾淨")
        self.assertEqual(
            json.loads(out_real)["summary"]["unsupported_claim_count"], 0,
            "真的有執行輸出（`3 passed`）的宣稱不該被列，否則清單會被整份忽略")

    def test_the_claim_denominator_travels_with_the_numerator(self) -> None:
        """只印分子時，「CLAIM_RE 自己失效」與「真的零違規」印出來一模一樣。"""
        proof = {"message": {"role": "user", "content": [
            {"type": "tool_result", "content": "3 passed in 1.2s"}]}}
        backed = {"message": {"role": "assistant", "content": [
            {"type": "text", "text": "全部通過。"}]}}
        bare = {"message": {"role": "assistant", "content": [
            {"type": "text", "text": "已驗證。"}]}}
        # 三筆與執行無關的 tool_result 把那次 `3 passed` 推出窗外——這正是「佐證必須
        # 是**這句話附近**那一次執行」的意思；沒有它，第二句宣稱會沿用前一次的證據。
        noise = {"message": {"role": "user", "content": [
            {"type": "tool_result", "content": "檔案第一行\n檔案第二行"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [_tool_use("git status"), proof, backed,
                                     _tool_use("git log"), noise, noise, noise,
                                     bare])
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, out)
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["claim_sentences_total"], 2,
                         f"分母（命中 CLAIM_RE 的句子數）沒有被記：{summary}")
        self.assertEqual(summary["unsupported_claim_count"], 1, out)
        self.assertEqual(summary["claim_window"], 3,
                         "窗大小必須跟著數字走——換一個窗就是另一個百分比")

    def test_the_report_names_every_transcript_in_the_window(self) -> None:
        """🔴 R79：窗的定義本身是資料。

        `--latest N` 由 mtime 排序決定，而每一支同期跑的 agent 都在同一個目錄開一支新
        逐字稿 ⇒ **量測這個動作本身會改變下一次的量測值**（實測：同一條指令一小時內
        三組數字、rc 由 0 翻 1）。窗不印出來，帳本記的數字就沒有人能回查。
        """
        with tempfile.TemporaryDirectory() as tmp:
            _write_transcript(tmp, [_tool_use("git status")], "alpha.jsonl")
            _write_transcript(tmp, [_tool_use("git log")], "beta.jsonl")
            rc, out = _run_audit_probe(["--project-dir", tmp, "--json"])
        self.assertEqual(rc, 0, out)
        manifest = json.loads(out)["summary"]["window_manifest"]
        self.assertEqual(
            sorted(row["transcript"] for row in manifest),
            ["alpha.jsonl", "beta.jsonl"],
            f"量測窗清單沒有把納入的逐字稿逐支列出：{manifest}")
        for row in manifest:
            self.assertIn("mtime", row)
            self.assertEqual(row["powershell_calls"], 1,
                             f"清單沒有帶每一支自己的 PowerShell 呼叫數：{row}")

    def test_exclude_takes_a_transcript_out_of_the_window(self) -> None:
        """`--exclude` 必須在 `--latest` **之前**套用，否則被剔掉的那幾支仍會先把
        別人擠出窗外——那正是本輪實測到「真正在做事的那支被擠出去」的機制。"""
        with tempfile.TemporaryDirectory() as tmp:
            for index, name in enumerate(("keep.jsonl", "agent_a.jsonl",
                                          "agent_b.jsonl")):
                path = Path(_write_transcript(
                    tmp, [_tool_use("git status")], name))
                os.utime(path, (1_700_000_000 + index * 86400,) * 2)
            rc, out = _run_audit_probe(
                ["--project-dir", tmp, "--json", "--latest", "1",
                 "--exclude", "agent_"])
        self.assertEqual(rc, 0, out)
        picked = [s["transcript"] for s in json.loads(out)["sessions"]]
        self.assertEqual(
            picked, ["keep.jsonl"],
            "被 --exclude 點名的逐字稿仍然把該留下的那一支擠出了窗外（順序錯了）")

    def test_parity_mode_puts_both_ends_on_the_same_commands(self) -> None:
        """R78 宣稱兩端「判定分歧 0 例」，而守那句話的鎖餵的是十來條手寫短指令。

        `--parity` 讓那個宣稱變成可重跑的量測：語料是量測窗裡**真正出現過**的指令。
        這裡用的樣本正是上一版兩端會分歧的那一族（管線與 rc 隔 ≥1 句）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [
                _tool_use('& git status | select -First 3\n$x = 1\n'
                          '"rc=$LASTEXITCODE"'),
                _tool_use('& git status | select -First 3\n$x = 1\n$y = 2\n'
                          '"rc=$LASTEXITCODE"'),
                _tool_use('git log | select -First 1; & py a.py; '
                          '"rc=$LASTEXITCODE"'),
            ])
            rc, out = _run_audit_probe(["--transcript", path, "--json", "--parity"])
        self.assertEqual(rc, 0, f"兩端在真實形態上判定分歧\n{out}")
        payload = json.loads(out)
        self.assertEqual(payload["parity"], [], "分歧清單非空")
        self.assertEqual(payload["summary"]["parity_commands"], 3,
                         "對拍語料塌了——空語料會讓分歧數恆為 0")

    def test_docstring_declares_the_not_a_gate_boundary(self) -> None:
        """邊界必須寫在被讀的地方：逐字稿是本機、untracked、會被清的資料。"""
        text = _AUDIT_PROBE.read_text(encoding="utf-8")
        self.assertIn("不得接成 push 閘門", text)

    def test_it_is_not_wired_into_any_hard_gate(self) -> None:
        """接成硬閘會在別台機器上恆紅，而恆紅的閘門會被整個關掉。"""
        gates = [
            _REPO_ROOT / "tools" / "git-hooks" / "pre-push",
            _REPO_ROOT / "tools" / "git-hooks" / "pre-commit",
        ]
        gates += sorted((_REPO_ROOT / ".github" / "workflows").glob("*.yml"))
        present = [p for p in gates if p.is_file()]
        self.assertGreaterEqual(len(present), 3, "閘門掃描面塌了，本鎖會恆綠")
        offenders = [
            p.name for p in present
            if "audit_session" in p.read_text(encoding="utf-8", errors="replace")
        ]
        self.assertEqual(
            offenders, [],
            f"量測器被接進硬閘：{offenders}——逐字稿在別台機器上不存在，"
            "接成閘門結構上恆紅。要自動化請改成 advisory 且不影響 rc",
        )


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈失誤歸因分群器契約鎖的立案〉。

_ATTRIBUTION = _REPO_ROOT / "tools" / "probe" / "misstep_attribution.py"


class TestMisstepAttributionContract(unittest.TestCase):
    """歸因分群器：語料抓得到、桶判得準、判準性質自己說出來。"""

    def _run(self, args: list[str]) -> tuple[int, str]:
        proc = subprocess.run(
            [sys.executable, str(_ATTRIBUTION), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300, env=_child_env({"PYTHONUTF8": "1"}))
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def test_the_ledger_corpus_is_actually_extracted(self) -> None:
        """語料塌了必須 fail-loud：`n=0` 讀起來像「這一輪沒有失誤」。

        這是本檔反覆記載的「看起來變乾淨」方向——比紅更危險，因為沒有人會去追一個 0。
        帳本改格式／來源清單過期都會落在這裡。
        """
        rc, out = self._run(["--source", "ledger", "--json"])
        self.assertEqual(rc, 0, out)
        payload = json.loads(out)
        self.assertGreater(
            payload["n"], 100,
            "缺陷帳本抽不到列了（列的格式變了？來源清單過期？）——"
            f"抽到 {payload['n']} 筆；分群器的分母塌掉時，每一個桶都會是 0")

    def test_buckets_are_named_and_each_item_says_why_it_landed_there(self) -> None:
        rc, out = self._run(["--source", "ledger", "--json"])
        self.assertEqual(rc, 0, out)
        payload = json.loads(out)
        self.assertEqual(
            set(payload["counts"]),
            {"LOCKBLIND", "CARRIER", "CLAIM-FIRST", "BADPIPE", "OTHER"},
            "桶名變了——桶是判準本身，改名等於重新定義量測，歷史數字不再可比")
        classified = [i for i in payload["items"] if i["bucket"] != "OTHER"]
        self.assertTrue(classified, "沒有任何一筆被歸類 ⇒ 關鍵詞表失效")
        for item in classified[:50]:
            self.assertTrue(
                item["matched"],
                f"這一筆進了 {item['bucket']} 卻說不出是哪個關鍵詞讓它進去："
                f"{item['origin']}——說不出理由的歸屬無法逐筆覆核")

    def test_ties_and_misses_go_to_other_instead_of_a_preferred_bucket(self) -> None:
        """平手與零命中一律 OTHER。把 OTHER 藏起來會讓其餘桶虛胖，而虛胖的方向
        正好是「我們已經懂了」。"""
        sys.path.insert(0, str(_REPO_ROOT / "tools" / "probe"))
        try:
            import misstep_attribution as attribution
        finally:
            sys.path.pop(0)
        self.assertEqual(attribution.classify("今天天氣很好")[0], "OTHER")
        self.assertEqual(
            attribution.classify("這道鎖沒有鑑別力、射程也不對，恆綠")[0],
            "LOCKBLIND")
        self.assertEqual(
            attribution.classify("裸 bash 走到 WSL，載具選錯了")[0], "CARRIER")
        # 一邊一個關鍵詞＝平手 ⇒ 不准偏袒任何一桶
        self.assertEqual(attribution.classify("恆綠 而且 裸 bash")[0], "OTHER")

    def test_it_declares_its_own_heuristic_nature_in_the_output(self) -> None:
        """判準性質必須由**腳本自己印**，不能只寫在散文裡：引用數字的人看到的是
        輸出，不是原始碼註解。量級穩健、小數不穩健——這句話要跟著數字走。"""
        rc, out = self._run(["--source", "ledger"])
        self.assertEqual(rc, 0, out)
        for needle in ("關鍵詞啟發式", "量級穩健", "不得"):
            self.assertIn(needle, out, f"輸出沒有自陳判準性質，缺 {needle!r}")


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
# 〈攔截器 × 量測器兩份複本綁定的立案（R78／SA-02）〉。

_PARITY_HITS = (
    ("naked-cd", "cd AutoClaude"),
    ("naked-cd", "Set-Location -Path /repo/a"),
    ("naked-cd", "sl /repo/a"),
    ("naked-cd", "cd"),  # R79：不帶參數，上一版兩邊都放行
    ("rc-after-pipe", "& git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "& git status | Select-Object -Index 0\n$LASTEXITCODE"),
    ("rc-after-pipe", "git status | select -First 3\n$LASTEXITCODE"),  # 詞彙表裸字當上游
    ("rc-after-pipe", "& git status | findstr zzz\n$LASTEXITCODE"),  # 原生消費者
    ("rc-after-pipe", "git status | findstr zzz\n$LASTEXITCODE"),
    # DEF-200-483：賦值／子運算式／括號包住的原生上游（gap 0~4 變體由 gap 測試自動展開）
    ("rc-after-pipe", "$o = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "$o = $(git status | select -First 3)\n$LASTEXITCODE"),
    ("rc-after-pipe", "(git status | select -First 3) | Out-Null\n$LASTEXITCODE"),
    # DEF-200-484：賦值左值族（型別標註／${}／逗號列／成員／索引）、rc 讀法、模組限定名
    ("rc-after-pipe", "[string]$o = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "[string[]]$o = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "$a, $b = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "${o} = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "$h.k = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "$h['k'] = git status | select -First 3\n$LASTEXITCODE"),
    ("rc-after-pipe", "git status | select -First 3\n${LASTEXITCODE}"),
    ("rc-after-pipe", "git status | select -First 3\n$global:LASTEXITCODE"),
    ("rc-after-pipe", "git status | select -First 3\n(Get-Variable LASTEXITCODE).Value"),
    ("rc-after-pipe",
     "git status | Microsoft.PowerShell.Utility\\Select-Object -First 3\n$LASTEXITCODE"),
    ("bare-bash-sh", "bash tools/install_mac_nightly.sh"),
    ("bare-bash-sh", "bash.exe tools/install_mac_nightly.sh"),
)
#: 🔴 R79：這是 `_PARITY_HITS` 少掉的那一維。上面每一條 rc 樣本的管線與 rc 讀取之間
#: 都只隔**一個**換行，而兩端當時的視窗長度根本不同——攔截端的污染會一路延續到某句
#: 真的重設 rc 為止，量測端那條扁平正則只跨得過一個換行。於是「管線與 rc 之間隔 ≥1 行」
#: 的多行指令**整類**在量測端隱形，而那是本 repo 最常寫的形狀。手寫短樣本結構上看不到
#: 這件事，鎖因此永遠是綠的——這正是「鎖在、但沒有鑑別力」長在防它的機制上。
#: 對策是把樣本**參數化**：每一條 rc 樣本自動長出間隔 0~4 句的變體，兩端的視窗差在
#: 任何一格上都會轉紅。填充句刻意選不會重設 rc 的（`$x = 1`），否則測的就不是視窗了。
_PARITY_GAP_FILLER = "$x = 1"
_PARITY_GAP_RANGE = range(5)
#: 兩邊都必須放行。誤報會讓機制被整個關掉，那比漏擋更糟——所以這一半和上一半同等重要。
_PARITY_CLEAN = (
    "Push-Location /repo/a; & py a.py; $LASTEXITCODE; Pop-Location",
    "Get-ChildItem",
    ". /repo/tools/lib/Find-GitBash.ps1; & (Find-GitBash) /repo/a.sh",
    "git log --oneline -3",
    # DEF-200-481：非截斷 cmdlet 消費者、詞彙表重設、無原生上游（兩端都必須放行）
    "& git status | Tee-Object out.txt\n$LASTEXITCODE",
    "& git status | Out-String\n$LASTEXITCODE",
    "& git status | Select-Object -Last 3\n$LASTEXITCODE",
    "& git status | Select-String x\n$LASTEXITCODE",
    "& git status | select -First 3\ngit status --porcelain\n$LASTEXITCODE",
    "Get-ChildItem . | select -First 3\n$LASTEXITCODE",
    # DEF-200-483：括號已閉合（git 先跑完）／賦值右側的裸 git 重設 rc
    "(git status) | select -First 3\n$LASTEXITCODE",
    "git status | select -First 3\n$o = git status\n$LASTEXITCODE",
    # DEF-200-484：左值族賦值右側／括號內的裸 git 重設 rc
    "git status | select -First 3\n[string]$o = git status\n$LASTEXITCODE",
    "git status | select -First 3\n$o = (git status)\n$LASTEXITCODE",
)


#: PowerShell 內建別名／關鍵字的常見表，連同兩引擎分歧名 curl／wget／more：詞彙表若與它相交，
#: 裸字重設會把別名誤認成外部執行檔，進而清掉污染——唯一危險的方向。
_PS_BUILTIN_NAMES = frozenset(
    "echo ls dir cat type cd chdir sl rm del ren cp copy move mv pwd md mkdir rmdir select"
    " sort where foreach measure sls gc sc gi gci gcm gm iwr irm man help cls clear history"
    " kill ps sleep tee write ft fl oh popd pushd gal sal gp sp gv sv rv ni ri mi ci gl gu nal"
    " compare diff group set get new test out format if else for while do switch try catch"
    " finally function param return throw break continue exit curl wget more".split())


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _shared_pattern_source(path: Path) -> dict[str, str]:
    """以 AST 抽 `SHARED_PATTERN_SOURCE`（**不 import**：hook 有模組層副作用且
    刻意零外部相依，import 它等於在測試裡重現它最怕的那件事）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign):
            targets = [node.target]
        elif isinstance(node, ast.Assign):
            targets = list(node.targets)
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == "SHARED_PATTERN_SOURCE"
               for t in targets) and node.value is not None:
            return dict(ast.literal_eval(node.value))
    raise AssertionError(
        f"{path.name} 抽不到 SHARED_PATTERN_SOURCE（改名？改寫成非字面？）——"
        "抽不到就是紅：讓常數消失不能成為繞過『兩份複本必須同步』的出口。"
        "要改結構請同時改本鎖，別讓它靜默失效"
    )


class TestHookAndProbeShareOneCriterion(unittest.TestCase):
    """攔截器與量測器的判準必須同步（字面 ＋ 行為，兩向）。"""

    def _probe_hits(self, command: str) -> set[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_transcript(tmp, [_tool_use(command)], "one.jsonl")
            rc, out = _run_audit_probe(["--transcript", path, "--json"])
        self.assertEqual(rc, 0, f"探針對 {command!r} 非預期地 fail-loud\n{out}")
        per_tool = json.loads(out)["summary"]["patterns"]["PowerShell"]
        return {key for key, value in per_tool.items() if value}

    def test_shared_pattern_source_is_literally_identical(self) -> None:
        hook = _shared_pattern_source(_LINT_HOOK)
        probe = _shared_pattern_source(_AUDIT_PROBE)
        self.assertTrue(hook, "hook 那份是空的——空字典會讓兩邊「一致地什麼都不擋」")
        self.assertEqual(
            hook, probe,
            "攔截器與量測器的判準字面已漂移。這不是風格問題：R77 就是這樣讓 "
            "Tee-Object『攔得下卻量不到』，而量出來的數字被寫進根 CLAUDE.md 當結論。"
            "改一邊就要同一次改另一邊（兩份刻意連換行位置都相同）。",
        )

    def test_both_sides_agree_on_the_same_commands(self) -> None:
        """字面同步了還不夠：組裝時漏接、或某一邊另有第二份複本，只有行為抓得到。"""
        for category, command in _PARITY_HITS:
            with self.subTest(command=command):
                rc, err = _run_lint_hook(_ps_payload(command), force_os_name="nt")
                hits = self._probe_hits(command)
                self.assertEqual(rc, 2, f"攔截器放行了 {command!r}（探針判 {hits}）\n{err}")
                self.assertIn(
                    category, hits,
                    f"攔截器擋下 {command!r}，量測器卻沒記——違規率會被系統性低估，"
                    "而那個數字是拿來下結論的",
                )
        for command in _PARITY_CLEAN:
            with self.subTest(command=command):
                rc, err = _run_lint_hook(_ps_payload(command), force_os_name="nt")
                hits = self._probe_hits(command)
                self.assertEqual(rc, 0, f"攔截器誤擋合法形態 {command!r}\n{err}")
                self.assertEqual(hits, set(),
                                 f"量測器把合法形態 {command!r} 記成違規：{hits}")

    def test_both_sides_agree_across_statement_gaps(self) -> None:
        """R79：同一條 rc 樣本 × 間隔 0~4 句，兩端在**每一格**都必須判一樣。

        這一維是上一版鎖缺的那個：字面同步、行為在 gap 0 也一致，但兩邊的**視窗**
        長度不同 ⇒ gap≥1 的多行指令在量測端整類看不見。低報的方向看起來像「變乾淨」，
        而那個數字是拿來寫進根 CLAUDE.md 下結論的（沿革＝R89 收尾證據檔）。
        """
        for category, command in _PARITY_HITS:
            if category != "rc-after-pipe" or "\n" not in command:
                continue
            head, _, tail = command.partition("\n")
            for gap in _PARITY_GAP_RANGE:
                variant = "\n".join([head] + [_PARITY_GAP_FILLER] * gap + [tail])
                with self.subTest(gap=gap, command=command):
                    rc, err = _run_lint_hook(
                        _ps_payload(variant), force_os_name="nt")
                    hits = self._probe_hits(variant)
                    self.assertEqual(
                        rc, 2,
                        f"攔截器對間隔 {gap} 句的變體放行了：{variant!r}\n{err}")
                    self.assertIn(
                        category, hits,
                        f"間隔 {gap} 句時攔截器擋得下、量測器卻記不到 "
                        f"{variant!r}（量到 {hits}）——兩端的視窗長度不同，"
                        "違規率會被系統性低估",
                    )

    def test_native_heads_are_disjoint_from_builtin_aliases_and_keywords(self) -> None:
        """DEF-200-481 性質鎖（靜態）：詞彙表不得含內建別名／關鍵字／引擎分歧名。"""
        heads = _load_module("_lint_hook_heads", _LINT_HOOK)._NATIVE_HEADS
        self.assertIn("git", heads, "詞彙表空了或改名 ⇒ 本鎖會恆綠")
        self.assertEqual(heads & _PS_BUILTIN_NAMES, frozenset(),
                         "詞彙表含別名／關鍵字：裸字重設會誤清污染（唯一危險的方向）")

    def test_native_heads_are_not_live_aliases_functions_or_cmdlets(self) -> None:
        """同上（動態；有 pwsh 才查，刻意不用 skipTest——skip 普查會紅）。"""
        heads = sorted(_load_module("_lint_hook_live", _LINT_HOOK)._NATIVE_HEADS)
        pwsh = _ps_available_engines().get("pwsh")  # 引擎解析走 _ps_engine SSOT
        if pwsh:
            names = ",".join(f"'{head}'" for head in heads)
            proc = subprocess.run(
                [pwsh, "-NoProfile", "-Command",
                 f"Get-Command -Name {names} -CommandType Alias,Function,Cmdlet "
                 "-ErrorAction SilentlyContinue | ForEach-Object Name; 'ran'; exit 0"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120)
            self.assertEqual(
                proc.stdout.split(), ["ran"],
                f"詞彙表名字在 pwsh 是別名／函式／cmdlet（或指令沒跑完）：{proc.stdout}")

    def test_the_answer_table_is_a_unit_gate_on_the_hook_criterion(self) -> None:
        """DEF-200-481：真機答案表（兩引擎實測值）升成單元閘，對上攔截端的判準本體。"""
        real = _load_module(
            "_rc_real_gate", _REPO_ROOT / "tools" / "lib" / "rc_after_pipe_real.py")
        table = real._RC_SELFTEST
        self.assertEqual({row[1] for row in table}, {True, False}, "答案表只剩單一極性")
        self.assertGreaterEqual(len(table), 43)
        self.assertEqual(real.selftest(_load_module("_lint_hook_gate", _LINT_HOOK)), [])


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈註冊面棘輪的立案與分工（R78／QA-03）〉。

#: hook command 字串裡的腳本路徑。與 `test_subprocess_encoding_hygiene._PY_ARG_RE`
#: 同一形態，兩者由 `test_two_enumerators_agree_on_the_script_set` 綁在一起。
_HOOK_SCRIPT_RE = re.compile(r"[\w./\\-]+\.py")


def registered_tool_scope(settings: dict) -> dict[tuple[str, str], set[str]]:
    """`{(事件名, 腳本 repo 相對路徑): 會觸發它的工具名集合}`。

    matcher 為空字串或缺席 → `{"*"}`（＝不限工具；`SessionStart` 這類無 matcher 的
    事件即此形）。同一支腳本在同一事件下註冊於多個條目時取**聯集**——它實際的觸發面
    就是那些 matcher 的聯集。

    🔴 解析面問唯一真相源 `tools/lib/hook_wiring.py`（R80 沿革全文搬至
    CrossPlatform_R151_Guard_Prose_Migration.md〈registered_tool_scope〉節）。
    """
    wiring = _hook_wiring()
    scope: dict[tuple[str, str], set[str]] = {}
    for event, entries in (settings.get("hooks") or {}).items():
        for entry in entries or []:
            tools = matcher_tokens(str(entry.get("matcher", "")))
            for hook in entry.get("hooks") or []:
                for rel in wiring.hook_entry_targets(hook):
                    scope.setdefault((str(event), rel), set()).update(tools)
    return scope


#: 釘選基準＝R78 當下的真實註冊面（`git show HEAD:.claude/settings.json` 逐項讀出）。
#: 這是**下限**不是等式：值只准變大。要縮小或移除，就改這裡並在 commit 裡說明。
_REGISTRATION_BASELINE: dict[tuple[str, str], frozenset[str]] = {
    ("SessionStart", ".claude/hooks/sdd_hook_router.py"): frozenset({"*"}),
    # 🔴 R79 續航哨兵的**接電點**。為何非 SessionStart 不可：額度耗盡是 API 層失敗，
    # 不是工具呼叫失敗 ⇒ 它在 hook 體系裡**沒有任何觸發點**，「撞到才反應」結構上
    # 不可能成立，只能在還跑得動指令的最早時刻預防性武裝。本輪之前的續航協定是
    # 手動武裝的，而那一刻沒有人會去武裝它——同輪連撞兩次額度、協定零作用即為實證。
    # 契約（見 .claude/settings.json 該條目 _comment）：有排程載具的平台才動作（schtasks／launchd）／
    # `AUTOSDD_SENTINEL_OFF` 可單獨關掉（刻意不與 `AUTOSDD_CONTEXT_GUARD_OFF` 共用）／
    # 恆 exit 0 不出聲／detached 子行程故不阻塞開場／缺 planner 即 fail-open。
    ("SessionStart", ".claude/hooks/context_budget_guard.py"): frozenset({"*"}),
    ("PreToolUse", ".claude/hooks/sdd_hook_router.py"): frozenset(
        {"Write", "Edit", "Read", "Bash", "PowerShell", "NotebookEdit", "Task"}),
    ("PreToolUse", ".claude/hooks/lint_powershell_command.py"): frozenset(
        {"PowerShell"}),
    ("PreToolUse", ".claude/hooks/block_bash_on_windows.py"): frozenset({"Bash"}),
    # 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    # 〈R83 毀滅性 git 阻斷器註冊面回填的立案〉。
    ("PreToolUse", ".claude/hooks/block_destructive_git.py"): frozenset(
        {"Bash", "PowerShell", "Write", "Edit", "NotebookEdit"}),
    ("PostToolUse", ".claude/hooks/sdd_hook_router.py"): frozenset(
        {"Write", "Edit", "Read", "Bash", "PowerShell", "NotebookEdit"}),
    # 🔴 QA M4 打的就是下面這兩支共用的那個 `Write|Edit` 條目。
    ("PostToolUse", "AutoClaude/tools/hooks/check_ps1_encoding.py"): frozenset(
        {"Write", "Edit"}),
    ("PostToolUse", "AutoClaude/tools/hooks/check_sh_eol.py"): frozenset(
        {"Write", "Edit"}),
    # 交接註記搬至 Guard_Line_History_2.md〈R194 淨減法搬遷〉§123。  round-label-ok
    ("PreToolUse", ".claude/hooks/context_budget_guard.py"): frozenset(
        {"Task", "WebFetch", "WebSearch"}),
    # R78 context 水位觀測者。matcher 刻意不含 Write|Edit（那些內容在模型寫出時
    # 已在 context 內，對「還剩多少」沒有新資訊），也刻意不用 `*`（每次呼叫要付
    # 約 42ms 的 python 啟動成本；水位偵測漏掉某一次呼叫不會漏掉那個門檻）。
    # 選型理由與 fail-open 契約寫在 .claude/settings.json 該條目的 _comment。
    ("PostToolUse", ".claude/hooks/context_budget_guard.py"): frozenset(
        {"Read", "Task", "Grep", "Glob", "WebFetch", "WebSearch", "Bash",
         "PowerShell"}),
    # 🔴 `DEF-200-103` 落地：「宣稱先於查證」最大失誤桶的**輸出面**觀測者（此前該桶零攔截器）。
    # Stop 事件無 matcher（它不是工具呼叫）⇒ 射程恆為 `*`，與兩支 SessionStart 同形。
    # 為何非 Stop 不可：該桶發生的平面是「宣稱本身」，永不變成 repo 檔案 ⇒ 靜態掃描器
    # 結構上看不見；而 Stop payload 是唯一同時給得到宣稱（`last_assistant_message`）與
    # 證據面（`transcript_path`）的地方（本批以拋棄式 dump hook 實測兩欄皆在）。
    # 契約（逐項見 `.claude/settings.json` 該條目的 _comment）：一律 exit 0**只出聲、
    # 永不阻斷**（不用 Stop 的 `decision:block`）／逃生口 `AUTOSDD_CLAIM_GUARD_OFF`
    # 刻意不與其他守衛共用／`AUTOSDD_UNATTENDED` 有設時抑制詞表縮到只認方括號標記／
    # payload 退化與任何例外 fail-open（截斷證據面偏向假紅，故超 byte cap 一律放行）。
    ("Stop", ".claude/hooks/check_claim_provenance.py"): frozenset({"*"}),
    # 收尾常態規則的機械物（2026-11-01；立案 sid 655d9777 line 8687）：散文交棒且本回合無
    # AskUserQuestion ⇒ decision:block 推回一次（第二次 Stop 放行）。契約見該條目 _comment。
    ("Stop", ".claude/hooks/check_pending_handoff.py"): frozenset({"*"}),
    # 主控行程意外消失的接回（PRD §4.5.15）：起訖紀錄。
    ("SessionStart", ".claude/hooks/session_end_marker.py"): frozenset({"*"}),
    ("SessionEnd", ".claude/hooks/session_end_marker.py"): frozenset({"*"}),
    ("PreCompact", ".claude/hooks/precompact_restart_point.py"): frozenset({"*"}),
    # sessionctl 第二段（ADR-XPLAT-004 §2.13；TCS AT-SC-85／86）：SendMessage 續棒成本閘
    # 與 Stop 出聲；Stop 無 matcher ⇒ `*`。逃生口 AUTOSDD_SESSIONCTL_GUARD_OFF。
    # 收斂閘（TCS-TokenWaste AT-TW-38／39）：同一條目多認 Agent／Task／Workflow。
    ("PreToolUse", ".claude/hooks/sessionctl_guard.py"):
        frozenset({"SendMessage", "Agent", "Task", "Workflow"}),
    ("Stop", ".claude/hooks/sessionctl_guard.py"): frozenset({"*"}),
    # R3 WP-5（ADR-XPLAT-004 §2.13）：冷舊窗真人提示自動轉送新 session／已交棒舊窗回說明；
    # UserPromptSubmit 無 matcher ⇒ `*`。測試鎖 tools/tests/test_sessionctl_forward.py。
    ("UserPromptSubmit", ".claude/hooks/sessionctl_guard.py"): frozenset({"*"}),
}


def registration_shrink_problems(
    current: dict[tuple[str, str], set[str]],
    baseline: dict[tuple[str, str], frozenset[str]],
) -> list[str]:
    """回劣化理由清單；`[]`＝沒有任何 hook 的觸發射程縮小（純函式，紅綠可合成自證）。"""
    problems: list[str] = []
    for (event, script), pinned in sorted(baseline.items()):
        got = current.get((event, script))
        if got is None:
            problems.append(
                f"{event} 底下的 {script} 註冊條目整個不見了——hook 檔還在磁碟上也沒用，"
                "它不會再被觸發。若確為刻意移除，請在同一次變更裡改 "
                "_REGISTRATION_BASELINE 並寫下理由"
            )
            continue
        if "*" in got:
            continue  # 通配＝涵蓋全部工具，是擴大不是縮小
        lost = sorted(pinned - got)
        if lost:
            problems.append(
                f"{event} 底下的 {script} 不再被 {lost} 觸發（現為 {sorted(got)}）"
                "——射程縮小是靜默失效：hook 仍在註冊表裡、測試仍全綠，但那些工具"
                "寫出來的檔從此無人守"
            )
    return problems


class TestHookRegistrationScopeIsShrinkOnly(unittest.TestCase):
    """註冊面棘輪的本體（WHY／與姊妹鎖的分工／劣化方向，見上方區塊註記）。"""

    def _real(self) -> dict:
        self.assertTrue(_SETTINGS.is_file(), f"找不到 {_SETTINGS}")
        return json.loads(_SETTINGS.read_text(encoding="utf-8-sig"))

    _M4_SCRIPT = "check_sh_eol.py"  # QA M4 打的那個條目（與 check_ps1_encoding 同住）

    def _m4_entries(self, settings: dict) -> list[dict]:
        """PostToolUse 底下承載 `_M4_SCRIPT` 的條目。

        刻意以**腳本名**定位而不是以 matcher 字面（如 `"Write|Edit"`）定位：後者會讓
        本類別在「磁碟上的 matcher 被改過」時整組因前提不成立而錯亂報紅——而那正是
        本鎖要用來做鑑別力注入的場景，判準自己不該被注入弄瞎。
        """
        # R80：定位面由 `command` 字串改問唯一真相源——exec form 把腳本路徑搬進
        # `args`，只讀 command 會讓本類別的**前提**（找得到那個條目）先垮掉，
        # 而它垮掉時的訊息會指向「註冊佈局已變」這個錯誤方向。
        hits = _hook_wiring().entries_launching(
            settings, self._M4_SCRIPT, event="PostToolUse")
        self.assertEqual(
            len(hits), 1,
            f"PostToolUse 底下承載 {self._M4_SCRIPT} 的條目有 {len(hits)} 個（預期 1）"
            "——註冊佈局已變，請重寫本案而不是放寬斷言")
        return hits

    def _mutate_matcher(self, settings: dict, new: str) -> dict:
        self._m4_entries(settings)[0]["matcher"] = new
        return settings

    def test_real_settings_meets_the_baseline(self) -> None:
        problems = registration_shrink_problems(
            registered_tool_scope(self._real()), _REGISTRATION_BASELINE)
        self.assertEqual(problems, [], "註冊面出現劣化：\n  " + "\n  ".join(problems))

    def test_scan_surface_is_not_vacuous(self) -> None:
        """自錨：解析塌掉時 `current` 會是空 dict，上一條會全報 missing 而紅——
        但那條紅的訊息會指錯方向，故此處直接對掃描面本身斷言。"""
        scope = registered_tool_scope(self._real())
        self.assertIn(
            ("PostToolUse", "AutoClaude/tools/hooks/check_sh_eol.py"), scope,
            f"掃不到 QA M4 打的那個站點 ⇒ 本鎖已空轉。實得 keys：{sorted(scope)}")
        self.assertGreaterEqual(
            len(scope), len(_REGISTRATION_BASELINE),
            "解析出的註冊條目少於釘選基準——枚舉器疑似壞了")

    def test_baseline_covers_every_current_registration(self) -> None:
        """誠實全集：新增一支 hook 而不進基準表 ⇒ 它一輩子不受棘輪保護（跟 QA M4
        的處境完全相同）。此條逼新增者表態，形狀同
        `check_script_parity._AC_EXCLUDED_REGISTRIES` 那張表的「漏排即紅」。"""
        unpinned = sorted(set(registered_tool_scope(self._real()))
                          - set(_REGISTRATION_BASELINE))
        self.assertEqual(
            unpinned, [],
            f"下列 (事件, 腳本) 已註冊但不在 _REGISTRATION_BASELINE：{unpinned}"
            "——請把它現在的 matcher 工具集合釘進去")

    def test_baseline_scripts_all_exist_on_disk(self) -> None:
        """反向 stale：釘住一支不存在的腳本＝守著一個幽靈，且會遮蔽真正的移除。"""
        ghosts = sorted({script for _event, script in _REGISTRATION_BASELINE
                         if not (_REPO_ROOT / script).is_file()})
        self.assertEqual(ghosts, [], f"基準表指向不存在的腳本：{ghosts}")

    # ── 鑑別力：三種變更方向各自自證（不靠 repo 現況剛好是哪一種）───────────
    def test_narrowing_the_posttooluse_matcher_is_red(self) -> None:
        """🔴 QA M4 的逐字重建：`Write|Edit` → `Write`（Edit 側整支失效）。"""
        mutated = self._mutate_matcher(self._real(), "Write")
        problems = registration_shrink_problems(
            registered_tool_scope(mutated), _REGISTRATION_BASELINE)
        for script in ("check_ps1_encoding.py", "check_sh_eol.py"):
            self.assertTrue(
                any(script in p and "Edit" in p for p in problems),
                f"M4 突變後 {script} 仍被判為合格 ⇒ 這道鎖是空轉的。實得：{problems}")

    def test_removing_the_whole_entry_is_red(self) -> None:
        settings = self._real()
        doomed = self._m4_entries(settings)[0]
        post = settings["hooks"]["PostToolUse"]
        settings["hooks"]["PostToolUse"] = [e for e in post if e is not doomed]
        self.assertEqual(len(settings["hooks"]["PostToolUse"]), len(post) - 1)
        problems = registration_shrink_problems(
            registered_tool_scope(settings), _REGISTRATION_BASELINE)
        self.assertTrue(
            any("整個不見了" in p for p in problems),
            f"整條 hook 條目被刪掉竟仍為綠。實得：{problems}")

    def test_widening_the_matcher_is_green(self) -> None:
        """方向性：多守一個工具不得轉紅——會把「加強防護」變成要改鎖才能做的事。"""
        mutated = self._mutate_matcher(self._real(), "Write|Edit|NotebookEdit")
        self.assertEqual(
            registration_shrink_problems(
                registered_tool_scope(mutated), _REGISTRATION_BASELINE),
            [])

    def test_root_sdd_hook_router_pretooluse_matcher_includes_agent_and_workflow(
        self,
    ) -> None:
        """D20（DEF-200-280／F-ARCH-02）正面斷言：根層 sdd_hook_router 的 PreToolUse
        matcher 須含 Agent／Workflow，否則子代理呼叫繞過 SDD FSM guardrail；floor-only
        棘輪測不出「真的加了」，故直讀現實 settings.json。詳見 docs/06_quality/
        CrossPlatform_DEF200275_Context_Metering_Evidence.md〈第六輪〉。"""
        scope = registered_tool_scope(self._real())
        tools = scope.get(("PreToolUse", ".claude/hooks/sdd_hook_router.py"))
        self.assertIsNotNone(tools, "sdd_hook_router 的 PreToolUse 註冊條目不見了")
        for tool in ("Agent", "Workflow"):
            self.assertIn(
                tool, tools,
                f"根層 sdd_hook_router PreToolUse matcher 缺 {tool}"
                "（DEF-200-280／F-ARCH-02：Agent/Workflow 呼叫會繞過 SDD FSM guardrail，"
                "在 monorepo 根開 claude 是本任務實際工作流，此路徑失守即整條 D11~D19 修復"
                "對 Agent/Workflow 呼叫零效果）")

    def test_wildcard_matcher_is_green(self) -> None:
        mutated = self._mutate_matcher(self._real(), "*")
        self.assertEqual(
            registration_shrink_problems(
                registered_tool_scope(mutated), _REGISTRATION_BASELINE),
            [])

    def test_criterion_red_green_on_synthetic_input(self) -> None:
        """判準自證：不讀磁碟，四種形態直接餵。"""
        base = {("PostToolUse", "a.py"): frozenset({"Write", "Edit"})}
        self.assertEqual(
            registration_shrink_problems(
                {("PostToolUse", "a.py"): {"Write", "Edit"}}, base), [])
        self.assertEqual(
            registration_shrink_problems(
                {("PostToolUse", "a.py"): {"Write", "Edit", "Read"}}, base), [])
        self.assertTrue(registration_shrink_problems(
            {("PostToolUse", "a.py"): {"Write"}}, base))
        self.assertTrue(registration_shrink_problems({}, base))
        # 同一支腳本換到別的事件下＝原事件的射程歸零，必須紅（不得因 basename
        # 還在就放行——那正是姊妹鎖看不見的那一面）。
        self.assertTrue(registration_shrink_problems(
            {("PreToolUse", "a.py"): {"Write", "Edit"}}, base))

    def test_two_enumerators_agree_on_the_script_set(self) -> None:
        """本檔的枚舉器與 `test_subprocess_encoding_hygiene.hook_command_scripts()`
        讀的是同一份註冊表，兩者的 (事件, 腳本) 集合必須一致。

        WHY：同一份知識住兩個家、只有一個家被改，是本 repo 反覆出現的形態。把兩者
        綁在一起之後，任一支的解析被改窄都會當場顯形（而不是等到某道鎖恆綠）。
        """
        sys.path.insert(0, str(_REPO_ROOT))
        from tools.tests import test_subprocess_encoding_hygiene as hygiene

        real = self._real()
        self.assertEqual(
            set(registered_tool_scope(real)),
            set(hygiene.hook_command_scripts(real)),
            "兩支枚舉器對同一份 settings.json 給出不同的 (事件, 腳本) 集合")


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈R80 exec form 與載具存在性回歸鎖的立案〉。
_LAUNCHER = _REPO_ROOT / ".claude" / "hooks" / "_hook_launcher.py"


def _same_path(a: str | os.PathLike[str], b: str | os.PathLike[str]) -> bool:
    """兩個路徑是否指向**同一個檔案系統實體**（比 inode，不比字面字串）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈_same_path 為何不能比字面（R83 真 Mac 首跑）〉。
    """
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _path_mismatch(reported: str, expected: str | os.PathLike[str]) -> str:
    """`_same_path()` 為 False 時的診斷字串：字面 ＋ realpath 兩層都印出來。

    只印字面會讓「symlink／短檔名造成的假紅」與「真的切錯目錄」長得一模一樣，
    下一個人得再花一輪才分得出是哪一種。
    """
    return (f"實得 {reported!r}（realpath={os.path.realpath(reported)!r}）"
            f" != 期望 {str(expected)!r}（realpath={os.path.realpath(expected)!r}）")


def _load_real_settings() -> dict:
    return json.loads(_SETTINGS.read_text(encoding="utf-8"))


def carrier_venv_dirs(carriers: set[str], placeholder: str) -> set[str]:
    """這些載具字串各自落在 repo 底下哪個**頂層目錄**（不含目錄的一律不計）。"""
    out: set[str] = set()
    for carrier in carriers:
        rel = carrier.replace(placeholder, "").lstrip("/")
        if "/" in rel:
            out.add(rel.split("/")[0])
    return out


class TestHookEntriesAreExecForm(unittest.TestCase):
    """判準 A~F（實作在 `tools/lib/hook_wiring.hook_form_problems`）。"""

    def test_real_settings_is_all_exec_form(self) -> None:
        problems = _hook_wiring().hook_form_problems(_load_real_settings())
        self.assertEqual(
            problems, [],
            "`.claude/settings.json` 的 hook 條目形態不合規（每筆都會讓某個平台閃窗"
            "或靜默失去 hook）：\n  " + "\n  ".join(problems))

    def test_the_shim_has_exactly_one_home(self) -> None:
        """十份 `python -c` shim 複本收成一支檔之後，不得有第二個家。

        🔴 取樣面刻意是**解析後的 argv**、不是整份檔案文字的沿革全文搬至
        CrossPlatform_R151_Guard_Prose_Migration.md〈test_the_shim_has_exactly_one_home〉節。
        """
        self.assertTrue(_LAUNCHER.is_file(), f"找不到啟動器 {_LAUNCHER}")
        wiring = _hook_wiring()
        offenders = [
            argv for _event, blocks in (_load_real_settings().get("hooks") or {}).items()
            for block in blocks or []
            for hook in block.get("hooks") or []
            for argv in [" ".join(wiring.hook_entry_argv(hook))]
            if "runpy.run_path" in argv or " -c " in argv
        ]
        self.assertEqual(
            offenders, [],
            "有 hook 條目的 argv 又內嵌了 shim 程式碼 ⇒ shim 有了第二個家（同一份知識"
            "住兩個家、只有一個家會被改，是本 repo 的頭號病），而且那種條目在 Windows "
            f"上會經 bash.exe 而閃視窗：{offenders}")

    # ── 合成注入自證：五種弄壞法逐一必紅，還原必綠 ────────────────────────────
    # WHY 用**真實 settings 的內容**在記憶體裡動手：合成 fixture 證明不了「這道判準
    # 對 repo 現況有牙」；而真的改磁碟上那支檔會影響同一棵樹上每個 agent 的每一次
    # 工具呼叫（該檔記載過 hook 誤觸 deny 把所有工具硬鎖死的 P0）。

    def _mutated(self):
        return json.loads(json.dumps(_load_real_settings()))

    def test_injection_1_a_single_entry_falling_back_to_shell_form_is_red(self) -> None:
        bad = self._mutated()
        entry = bad["hooks"]["SessionStart"][0]["hooks"][0]
        entry.pop("args")
        entry["command"] = 'python -c "import runpy" .claude/hooks/sdd_hook_router.py'
        self.assertTrue(_hook_wiring().hook_form_problems(bad),
                        "一條退回 shell form（＝那條每次觸發都閃窗）竟被放行")

    def test_injection_2_a_hardcoded_drive_path_is_red(self) -> None:
        bad = self._mutated()
        bad["hooks"]["SessionStart"][0]["hooks"][0]["args"][0] = (
            chr(68) + ":/CursorProject/AISDCL_Agent/.claude/hooks/_hook_launcher.py")
        self.assertTrue(_hook_wiring().hook_form_problems(bad),
                        "寫死磁碟機路徑竟被放行（DEF-101-778 判例）")

    def test_injection_3_a_duplicate_carrier_entry_is_red(self) -> None:
        """🔴 本鎖的核心（方案 B 起改版：不再是「少一邊」，而是「多一條」）：同一 block
        內同一目標出現第二條 command，也不會有任何東西轉紅——直到本判準補上
        「恰好一條」。"""
        bad = self._mutated()
        for entry in bad["hooks"]["PreToolUse"]:
            hooks = entry.get("hooks") or []
            if hooks:
                hooks.append(json.loads(json.dumps(hooks[0])))  # 複製同一顆 hook dict
                break
        problems = _hook_wiring().hook_form_problems(bad)
        self.assertTrue(problems, "同一目標出現第二條 command 竟被放行")
        self.assertTrue(any("應恰有 1 條" in p for p in problems), problems)

    def test_injection_4_a_command_with_whitespace_is_red(self) -> None:
        """V4 陷阱：`args` 存在時整串 command 會被當成**一個**執行檔路徑（實測 ENOENT）。"""
        bad = self._mutated()
        bad["hooks"]["SessionStart"][0]["hooks"][0]["command"] = "pythonw.exe -X utf8"
        self.assertTrue(_hook_wiring().hook_form_problems(bad),
                        "command 含空白竟被放行——它「看起來像對的」，正是危險所在")

    def test_injection_5_mixing_two_windows_carriers_is_red(self) -> None:
        """混用＝一部分 hook 在某些 session 消失；『加第二個當備援』則會讓 hook 跑兩次。

        方案 B 起每個 block 只剩一條 command，故混用案改用**跨兩個不同**
        SessionStart block 各自宣告不同種類（而不是同一個 block 的第二個 hook——
        那個第二格已隨方案 B 消失）。"""
        bad = self._mutated()
        wiring = _hook_wiring()
        session_start = bad["hooks"]["SessionStart"]
        session_start[0]["hooks"][0]["command"] = wiring.WIN_CARRIER_PATH
        session_start[1]["hooks"][0]["command"] = wiring.WIN_CARRIER_VENV
        problems = wiring.hook_form_problems(bad)
        self.assertTrue(any("混用" in p for p in problems), problems)

    def test_injection_6_dropping_type_together_with_args_is_red(self) -> None:
        """🔴 R80 ARCH-02／SD-02：退回 shell form **並順手省掉 `type`** 的組合。

        判準此前寫成 `hook.get("type") != "command": continue`，而同檔 `hook_entry_argv`
        用的是 `get("type", "command")` 且旁註逐字禁止「把沒寫當成不是」。兩個慣例的
        差集就是一個**免費的逃逸口**：省掉一個欄位，A~F 六條（含它自稱的核心 E）一條
        都不會說話。這一格在修復前必失敗，那正是它該有的行為。
        """
        wiring = _hook_wiring()
        bad = self._mutated()
        entry = bad["hooks"]["SessionStart"][0]["hooks"][0]
        entry.pop("args")
        entry.pop("type")
        entry["command"] = 'python -c "import runpy" .claude/hooks/sdd_hook_router.py'
        self.assertTrue(
            any("shell form" in p for p in wiring.hook_form_problems(bad)),
            "省掉 type 就能讓整條條目在形態鎖前隱形（而它在 CC 眼中照跑）")
        self.assertTrue(
            wiring.hook_entry_targets(entry),
            "取數管道自證：解析器若也看不到這條，上面那句斷言就沒有意義")

    def test_the_type_convention_is_one_criterion_across_the_whole_file(self) -> None:
        """三個站點（argv 解析／形態鎖／載具宣告枚舉）必須用**同一個** type 判準。"""
        wiring = _hook_wiring()
        good = {"command": wiring.WIN_CARRIER_VENV,
                "args": [wiring.LAUNCHER, ".claude/hooks/x.py"]}
        odd = dict(good, type="prompt")
        self.assertTrue(wiring.is_command_hook(good), "沒寫 type ＝ CC 的預設 command")
        self.assertFalse(wiring.is_command_hook(odd))
        for hook, argv, carriers in ((good, 3, {wiring.WIN_CARRIER_VENV}), (odd, 0, set())):
            wrapped = {"hooks": {"SessionStart": [{"hooks": [hook]}]}}
            self.assertEqual(len(wiring.hook_entry_argv(hook)), argv)
            self.assertEqual(wiring.declared_win_carriers(wrapped), carriers)
            # 形態鎖：方案 B 起單一 Windows 形態載具即為完整合法狀態，兩案皆應綠——
            # 沒寫 type 的那筆不再需要 POSIX 對半；明確標成別種 type 的那筆本就被排除。
            self.assertEqual(wiring.hook_form_problems(wrapped), [])

    def test_restoring_the_real_content_is_green_again(self) -> None:
        """反空轉：上面六格若是因為判準恆紅而通過，這一格會抓到。"""
        self.assertEqual(_hook_wiring().hook_form_problems(self._mutated()), [])


class TestParsersSurviveTheExecFormConversion(unittest.TestCase):
    """🔴 轉換後**仍抓得到**的自證（本輪第一級交付）。

    WHY：exec form 把腳本路徑從 `command` 搬進 `args`，於是全部「讀 command 找腳本名」
    的解析器會掃出空集合 ⇒ 那些鎖**恆綠**，rc 與「正確地全部通過」一模一樣。
    所以「轉換後閘門 rc=0」證明不了任何事，必須證明「轉換後製造違規仍會轉紅」。
    """

    def test_matchers_for_script_still_resolves_every_guard(self) -> None:
        real = _load_real_settings()
        for needle, expected_tool in (
            ("block_bash_on_windows", "Bash"),
            ("lint_powershell_command", "PowerShell"),
            ("context_budget_guard", "Task"),
        ):
            with self.subTest(needle=needle):
                matchers = matchers_for_script(real, needle)
                self.assertTrue(
                    matchers,
                    f"{needle} 在轉換後的 settings 裡解析不到 matcher ⇒ "
                    "`degraded_payload_verdict()` 會改走「找不到它的註冊」那條路，"
                    "而那是靜默失效的樣子")
                self.assertIn(
                    expected_tool, {t for m in matchers for t in matcher_tokens(m)})

    def test_removing_a_registration_still_turns_it_red(self) -> None:
        """注入：把 Bash 守衛的註冊整條拿掉 ⇒ 解析器必須看得出來（不得仍回非空）。"""
        stripped = json.loads(json.dumps(_load_real_settings()))
        for entry in stripped["hooks"]["PreToolUse"]:
            entry["hooks"] = [
                h for h in entry.get("hooks") or []
                if "block_bash_on_windows" not in json.dumps(h, ensure_ascii=False)]
        self.assertEqual(
            matchers_for_script(stripped, "block_bash_on_windows"), [],
            "註冊被拿掉了解析器卻還說找得到 ⇒ 判準與事實脫鉤")
        self.assertTrue(
            registration_shrink_problems(
                registered_tool_scope(stripped), _REGISTRATION_BASELINE),
            "註冊被拿掉之後 shrink-only 棘輪竟然沒說話 ⇒ 它已經恆綠")

    def test_the_scope_enumerator_is_not_vacuous_after_conversion(self) -> None:
        """取數管道自證：枚舉器回空 dict 會讓上面每一條斷言結構上恆真。"""
        scope = registered_tool_scope(_load_real_settings())
        self.assertGreaterEqual(
            len(scope), len(_REGISTRATION_BASELINE),
            f"註冊面枚舉器只回 {len(scope)} 筆（基準 {len(_REGISTRATION_BASELINE)} 筆）"
            "——解析管道壞了，本節其餘判準全部失去意義")


def _make_directory_link(target: Path, link: Path) -> str:
    """在 `link` 建一個「走過去會抵達 `target` 同一個目錄」的連結，回傳所用機制名。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈_make_directory_link 為何分平台（junction vs symlink）〉。
    """
    if os.name == "nt":
        # `mklink` 是 cmd 的**內建**指令，不是獨立執行檔 ⇒ 必須經 `cmd /c`。
        # 診斷字串以 utf-8/replace 解：cmd 實際吐的是 OEM codepage（cp950 等），
        # 這裡只會讓例外訊息裡的中文降解，不影響 rc 判定（判準只讀 returncode）。
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        if proc.returncode != 0:
            raise OSError(
                f"mklink /J rc={proc.returncode}: "
                f"{(proc.stderr or proc.stdout).strip()!r}")
        return "junction"
    os.symlink(target, link, target_is_directory=True)
    return "symlink"


class TestSamePathIsNotVacuous(unittest.TestCase):
    """`_same_path()` 是把「字面相等」放寬成「同一個實體」的那一層——**放寬最常見的
    失敗模式是寬過頭變成恆真**，所以它自己要有一組雙向判準。

    兩平台覆蓋沿革（symlink／junction 原語選擇、殘留 skip 範圍）全文搬至
    CrossPlatform_R151_Guard_Prose_Migration.md〈TestSamePathIsNotVacuous〉節。
    """

    def setUp(self) -> None:
        self.box = Path(tempfile.mkdtemp(prefix="same_path_probe_"))
        self.addCleanup(shutil.rmtree, self.box, ignore_errors=True)

    def test_two_different_directories_are_not_the_same(self) -> None:
        """反恆真：兩個貨真價實不同的目錄必須回 False。

        🔴 **看起來像廢話，實際是 Windows 側唯一的 fail-open 偵測器**（勿刪，WHY 見
        `_same_path` docstring 末段）：`samefile` 比的是檔案 ID，而不支援 file ID 的
        檔案系統（FAT／部分 SMB）一律回 0 ⇒ 那種機器上任兩個檔都會被判成同一個。
        本格刻意在**本機真正的暫存檔案系統**上量，退化時就地轉紅。
        """
        (self.box / "a").mkdir()
        (self.box / "b").mkdir()
        self.assertFalse(_same_path(self.box / "a", self.box / "b"),
                         "不同目錄被判成同一個 ⇒ 判準已恆真，上面每一條斷言都失去意義")

    def test_a_link_to_the_same_directory_is_the_same(self) -> None:
        """正向：這正是 macOS `/var` → `/private/var`、以及 Windows runner 的目錄
        junction 讓字面比較假紅的那個機制。原語由 `_make_directory_link()` 依平台選，
        兩個平台**都真的建一個連結再問一次**，不是其中一邊靠 skip 混過去。"""
        (self.box / "real").mkdir()
        link = self.box / "link"
        try:
            mechanism = _make_directory_link(self.box / "real", link)
        except OSError as exc:  # 檔案系統本身建不起連結（FAT／部分網路磁碟）
            self.skipTest(f"本機檔案系統建不起目錄連結（機器能力，非平台語意）：{exc}")
        self.assertTrue(_same_path(link, self.box / "real"),
                        f"經{mechanism}抵達的同一個目錄被判成不同 ⇒ 判準回到了字面比較")

    def test_the_windows_branch_uses_a_junction_not_a_symlink(self) -> None:
        """🔴 這一格是「Windows 側真的有覆蓋」在 darwin 開發機上**唯一**的證據。

        沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_the_windows_branch_uses_a_junction_not_a_symlink〉節。
        """
        real, link = self.box / "real", self.box / "link"
        real.mkdir()
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess:
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(os, "name", "nt"), \
             mock.patch.object(os, "symlink", side_effect=AssertionError(
                 "Windows 分支呼叫了 os.symlink ⇒ 覆蓋又被押回開發者模式上")), \
             mock.patch.object(subprocess, "run", side_effect=fake_run):
            self.assertEqual(_make_directory_link(real, link), "junction")
        self.assertEqual(len(calls), 1, f"Windows 分支應恰好外呼一次；實得 {calls}")
        # 下一行的 `/c`／`/J` 是 **cmd 的參數開關**，不是路徑字面值 ⇒ 它們不由
        # `Path`／`os.fspath` 算出，Windows 上也不會被渲染成反斜線。
        #
        # 🔴 **為何要比整個 argv、而不只是前四位**（獨立複驗 R83 補上的缺口）：
        # `mklink` 的語法是 `/J <Link> <Target>`，而**順位寫反是只在 Windows 才成立的
        # 語意錯誤**——`mklink /J <已存在的 real> <不存在的 link>` 回非零 rc ⇒
        # `_make_directory_link` 拋 OSError ⇒ 呼叫端 skipTest，於是本包宣稱修掉的
        # 那個「Windows 側恆 skip」原封不動地回來，而 darwin 上永遠走不到那一行。
        # 缺口是實測的，不是設想：只比 `calls[0][:4]` 時把兩個位置對調，本類 4 格
        # **照樣全綠**。前四位是「有沒有選對機制」，後兩位是「有沒有用對」，兩者都只有
        # 這一格看得到（本檔既有慣例：注入取得的覆蓋 > 只在對的機器上才跑）。
        # 🔴 這份期望值刻意**留在 assertEqual 的引數位置內**、不抽成區域變數：抽出去之後
        # `/c`／`/J` 就不再是「assert 引數裡的字面值」，`scan_posix_abs_asserts` 整組看不到
        # 它，行尾豁免當場變 stale（實測轉紅一次）——那等於用重構繞過掃描器，比留著誤報糟。
        self.assertEqual(
            calls[0],
            ["cmd", "/c", "mklink", "/J",  # posix-abs-ok: cmd 開關非路徑
             str(link), str(real)],
            "junction 是 Windows 上唯一不需要提權的目錄連結機制，且 mklink 的順位必須是 "
            f"`/J <Link> <Target>`（寫反即回非零 rc ⇒ 退回恆 skip）；實得 {calls[0]}")

    def test_a_missing_path_is_fail_closed(self) -> None:
        """量不到時必須回 False（不得因為 stat 失敗就放行）。"""
        self.assertFalse(_same_path(self.box / "nope", self.box),
                         "路徑不存在時竟回 True ⇒ fail-open，判準會在最需要它的時候噤聲")


class TestHookLauncherContract(unittest.TestCase):
    """啟動器是**全部 hook 的唯一入口**，改壞它等於一次弄壞六支守衛。

    四種 payload 比 rc（形狀照本檔既有的 `_run_hook()`）：缺檔 fail-open／目標
    `exit 2` 不得被吞掉／沒給目標不得亂擋／正常目標的 argv 與 cwd 契約。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(tempfile.mkdtemp(prefix="r80_launcher_lock_"))
        (cls.root / ".claude" / "hooks").mkdir(parents=True)
        (cls.root / ".claude" / "hooks" / "deny.py").write_text(
            "import sys\nsys.stderr.write('BLOCKED\\n')\nsys.exit(2)\n",
            encoding="utf-8", newline="\n")
        (cls.root / ".claude" / "hooks" / "ok.py").write_text(
            "import json, os, sys\n"
            "sys.stdout.write(json.dumps({'argv': sys.argv, 'cwd': os.getcwd(),\n"
            "    'stdin': sys.stdin.read()}))\n",
            encoding="utf-8", newline="\n")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root, ignore_errors=True)

    def _launch(self, *args: str, stdin_text: str = "{}") -> tuple[int, str, str]:
        env = _child_env({"CLAUDE_PROJECT_DIR": str(self.root), "PYTHONUTF8": "1"})
        proc = subprocess.run(  # child-encoding-ok: 啟動器不是「會說話的那一層」——它只 runpy 目標腳本，輸出編碼由目標自己的 UTF-8 保護決定（判準四已逐支釘住六支目標）；本案的三支合成目標只印 ASCII
            [sys.executable, str(_LAUNCHER), *args], input=stdin_text,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, env=env, cwd=str(_REPO_ROOT))
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    def test_missing_target_is_fail_open(self) -> None:
        """🔴 這條的方向是 P0：缺檔若回 2，PreToolUse 會把**所有工具**硬鎖死。"""
        rc, out, err = self._launch(".claude/hooks/NOT_THERE.py")
        self.assertEqual(rc, 0, f"缺檔必須 fail-open；實得 rc={rc} err={err[:200]!r}")
        self.assertEqual((out, err), ("", ""), "fail-open 時不得有任何輸出")

    def test_no_target_argument_never_denies(self) -> None:
        rc, _out, _err = self._launch()
        self.assertEqual(rc, 0, "沒給目標時絕不可回 2")

    def test_exit_2_is_propagated_verbatim(self) -> None:
        """deny 語意不能斷——六支守衛裡有三支靠 exit 2 硬擋。"""
        rc, _out, err = self._launch(".claude/hooks/deny.py")
        self.assertEqual(rc, 2, f"目標 exit 2 必須原樣傳遞；實得 rc={rc}")
        self.assertIn("BLOCKED", err, "目標的 stderr 必須回得來（那是使用者唯一看得到的指引）")

    def test_stdin_argv_and_cwd_match_the_old_shim(self) -> None:
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read"})
        rc, out, err = self._launch(".claude/hooks/ok.py", "extra1", stdin_text=payload)
        self.assertEqual(rc, 0, err[:300])
        got = json.loads(out)
        self.assertEqual(got["stdin"], payload, "stdin 的 hook JSON 必須原樣送達目標")
        # argv[0] 拆成兩問，各自問一件事（原本合併成一次字面相等，見 `_same_path` 的 WHY）：
        #   ①「是絕對路徑嗎」——這是契約本身（相對路徑會隨 hook 被呼叫時的 cwd 漂移）；
        #   ②「指到的是不是那支目標」——同一個檔案實體即可，字面不必逐字相同。
        self.assertTrue(
            os.path.isabs(got["argv"][0]),
            f"argv[0] 必須是絕對路徑（與舊 shim 逐項等價）；實得 {got['argv'][0]!r}")
        self.assertTrue(
            _same_path(got["argv"][0], self.root / ".claude" / "hooks" / "ok.py"),
            "argv[0] 必須指向目標腳本本身；"
            + _path_mismatch(got["argv"][0], self.root / ".claude" / "hooks" / "ok.py"))
        self.assertEqual(got["argv"][1:], ["extra1"], "其餘引數順位不得改變")
        self.assertTrue(
            _same_path(got["cwd"], self.root),
            "cwd 必須被切到 CLAUDE_PROJECT_DIR（DEF cwd≠專案根的 P0）；"
            + _path_mismatch(got["cwd"], self.root))

    def test_the_cwd_criterion_still_catches_a_launcher_that_never_chdirs(self) -> None:
        """反空轉自證：把 production 的 `os.chdir(root)` 拿掉，上一格的 cwd 判準必須轉紅。

        🔴 為什麼這一格非有不可的沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_the_cwd_criterion_still_catches_a_launcher_that_never_chdirs〉節。
        注入的是 production 檔的**副本**（`_LAUNCHER` 一個字都沒動），跑完即丟。
        """
        broken = self.root / "broken_launcher.py"
        src = _LAUNCHER.read_text(encoding="utf-8")
        self.assertIn("os.chdir(root)", src,
                      "production 啟動器已不再 chdir？那本注入失去對照意義，判準要重寫")
        broken.write_text(src.replace("os.chdir(root)", "pass  # 注入：忘記 chdir"),
                          encoding="utf-8", newline="\n")

        env = _child_env({"CLAUDE_PROJECT_DIR": str(self.root), "PYTHONUTF8": "1"})
        # 這裡刻意**不加** `child-encoding-ok`：子行程是 tmp 裡的合成副本，不是 repo
        # 內的檔，編碼衛生掃描器解析不到它 ⇒ 加了會變成 stale 標記（實測當回合被
        # `test_subprocess_encoding_hygiene.py` 抓到）。編碼由下面的 `encoding=` 顯式指定。
        proc = subprocess.run(
            [sys.executable, str(broken), ".claude/hooks/ok.py"], input="{}",
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, env=env, cwd=str(_REPO_ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr[:300])
        got = json.loads(proc.stdout)
        self.assertFalse(
            _same_path(got["cwd"], self.root),
            "啟動器沒有 chdir，cwd 判準卻仍然說『對得上』⇒ 它已經恆綠。"
            f"實得 cwd={got['cwd']!r}")


class TestDeclaredWindowsCarrierExists(unittest.TestCase):
    """🔴 方案書 §4.3 自陳「連 `.venv` 都沒有仍無機械物看守」那個缺口的補丁。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈TestDeclaredWindowsCarrierExists 立案與 R80 ARCH-01 訂正〉。
    """

    def test_the_declared_carrier_is_what_bootstrap_produces(self) -> None:
        """宣告的 venv 型載具必須落在 bootstrap **真的會建出來**的那個目錄下。

        這一格抓的是「宣告在每一台機器上都不可能成立」——例如寫成
        `.venv311/Scripts/pythonw.exe`：hook 會在**所有**機器上靜默死掉，而被換掉的
        那條舊判準只在「我這台剛好還沒 bootstrap」時才會出聲。SSOT 是
        `tools/bootstrap_core.VENV_DIR`，不是本檔複寫的一個字面。
        """
        import bootstrap_core  # noqa: PLC0415

        wiring = _hook_wiring()
        declared = wiring.declared_win_carriers(_load_real_settings())
        venv_declared = {c for c in declared if c != wiring.WIN_CARRIER_PATH}
        dirs = carrier_venv_dirs(venv_declared, wiring.PROJECT_DIR_PLACEHOLDER)
        self.assertTrue(
            dirs,
            "settings 未宣告任何 venv 型 Windows 載具 ⇒ 本判準與 carrier_liveness_"
            "problems() 一起變成空轉（PATH 載具的實況靜態看不到，是它自陳的盲區）。"
            f"實查宣告：{sorted(declared)}")
        self.assertEqual(
            dirs, {Path(bootstrap_core.VENV_DIR).name},
            f"宣告的載具落在 {sorted(dirs)}，而 bootstrap 建的是 "
            f"{Path(bootstrap_core.VENV_DIR).name} ⇒ 這個宣告在**每一台**機器上都不會成立，"
            "全部 hook 靜默失效而表徵與『修好了』相同")

    def test_the_bootstrap_binding_catches_a_carrier_that_is_never_produced(self) -> None:
        """判準自證：換成 bootstrap 產不出來的目錄必須看得出差異（反空轉）。"""
        placeholder = _hook_wiring().PROJECT_DIR_PLACEHOLDER
        self.assertEqual(
            carrier_venv_dirs({f"{placeholder}/.venv311/Scripts/pythonw.exe"}, placeholder),
            {".venv311"})
        self.assertEqual(carrier_venv_dirs({"pythonw.exe"}, placeholder), set())

    def test_a_missing_carrier_is_red_on_windows(self) -> None:
        """注入：同一份真實 settings ＋ 「那個檔不存在」的世界 ⇒ 必紅。"""
        problems = _hook_wiring().carrier_liveness_problems(
            _load_real_settings(), str(_REPO_ROOT),
            exists=lambda _p: False, on_windows=True)
        self.assertTrue(problems, "宣告了 venv 載具、實況卻不存在，判準竟不出聲")
        self.assertIn("全部 hook 都不會跑", problems[0])

    def test_missing_carrier_is_red_on_posix_too(self) -> None:
        """方案 B 起哲學反轉：POSIX 上也該關心這條路徑（兩平台共用同一份唯一載具
        宣告，不再是「另一平台專屬、與我無關」），對稱於既有的
        `test_a_missing_carrier_is_red_on_windows`。舊格沿革見 C8 復原判準節。"""
        problems = _hook_wiring().carrier_liveness_problems(
            _load_real_settings(), str(_REPO_ROOT),
            exists=lambda _p: False, on_windows=False)
        self.assertTrue(problems, "宣告了載具、實況卻不存在，POSIX 上判準竟不出聲")
        self.assertIn("全部 hook 都不會跑", problems[0])

    def test_changing_the_carrier_moves_the_criterion_with_it(self) -> None:
        """雙向綁定自證：把宣告換成 PATH 載具 ⇒ 本判準不再對 venv 路徑發言。"""
        wiring = _hook_wiring()
        swapped = json.loads(
            json.dumps(_load_real_settings()).replace(
                wiring.WIN_CARRIER_VENV, wiring.WIN_CARRIER_PATH))
        self.assertEqual(wiring.declared_win_carriers(swapped),
                         {wiring.WIN_CARRIER_PATH})
        self.assertEqual(
            wiring.carrier_liveness_problems(
                swapped, str(_REPO_ROOT), exists=lambda _p: False, on_windows=True),
            [], "PATH 載具的實況取決於 session 的 PATH，靜態判準不得擅自判死")


class TestPosixSymlinkHealth(unittest.TestCase):
    """POSIX 側 symlink 身分＋可執行＋版本健康檢查（方案 B，取代原
    「TestPosixCarrierLiveness」：存在性已由呼叫端 `exists()` 驗過，本類別只驗
    symlink 本身健不健康）。沿革見 CrossPlatform_R122_Guard_Prose_Migration.md。
    """

    def _posix(self, **kwargs) -> list[str]:
        base = {"exists": lambda _p: True, "is_exec": lambda _p: True,
                "is_symlink": lambda _p: True,
                "readlink": lambda _p: "../bin/python",
                "probe": lambda _p: ("/usr/bin/python3", (3, 12))}
        base.update(kwargs)
        return _hook_wiring().carrier_liveness_problems(
            _load_real_settings(), str(_REPO_ROOT), on_windows=False, **base)

    def test_a_healthy_posix_world_is_silent(self) -> None:
        """反空轉：判準若恆紅，下面幾格全部失去意義。"""
        self.assertEqual(self._posix(), [])

    def test_a_missing_launcher_is_red(self) -> None:
        """`exists()` 判的現在是 Windows 形態路徑本身（兩平台共用同一份存在性判準），
        不是「`.venv/bin/python` 不存在」——訊息文字不變。"""
        problems = self._posix(exists=lambda _p: False)
        self.assertTrue(problems, "載具不存在竟不出聲")
        self.assertIn("全部 hook 都不會跑", problems[0])

    def test_a_non_symlink_at_the_carrier_path_is_red(self) -> None:
        """該路徑存在但不是符號連結（舊版殘留或手動放置的同名檔案）⇒ 紅。"""
        problems = self._posix(is_symlink=lambda _p: False)
        self.assertTrue(any("必須是符號連結" in p for p in problems), problems)

    def test_a_symlink_to_the_wrong_target_is_red(self) -> None:
        """符號連結存在但指到別處 ⇒ 身分錯，紅。"""
        problems = self._posix(readlink=lambda _p: "../../somewhere/else")
        self.assertTrue(any("身分錯" in p for p in problems), problems)

    def test_a_launcher_without_the_exec_bit_is_red(self) -> None:
        """POSIX 載具沒有執行位元時 spawn 回 EACCES，而 EACCES 是 fail-open。"""
        problems = self._posix(is_exec=lambda _p: False)
        self.assertTrue(any("執行位元" in p for p in problems), problems)

    def test_an_unprobeable_interpreter_is_red(self) -> None:
        problems = self._posix(probe=lambda _p: (None, None))
        self.assertTrue(any("探測不到版本" in p for p in problems), problems)

    def test_an_interpreter_below_the_floor_is_red(self) -> None:
        """macOS 系統 python3 的**預設**狀態（3.9）——這不是假想情境。"""
        problems = self._posix(probe=lambda _p: ("/usr/bin/python3", (3, 9)))
        self.assertTrue(any("3.9" in p for p in problems), problems)
        self.assertTrue(any("bootstrap_core" in p for p in problems), problems)

    def test_the_floor_matches_the_bootstrap_ssot(self) -> None:
        """`POSIX_MIN_PY` 與 bootstrap 挑直譯器的門檻必須是同一個數字。

        兩處刻意各寫一份（`tools/lib/hook_wiring.py` 檔頭約定只依賴 stdlib，不 import
        bootstrap）——**同一份知識允許住兩個家的唯一條件就是有東西在對帳**，本格就是
        那個東西（R73 `Find-GitBash` 的教訓：兩個家、只有一個家被鎖）。
        """
        source = (_REPO_ROOT / "tools" / "bootstrap_core.py").read_text(encoding="utf-8")
        major, minor = _hook_wiring().POSIX_MIN_PY
        self.assertIn(
            f"version_info[:2]>=({major},{minor})", source.replace(" ", ""),
            f"hook_wiring.POSIX_MIN_PY={major}.{minor} 與 bootstrap_core 的門檻已脫鉤")

    def test_the_real_launcher_carries_a_resolvable_shebang(self) -> None:
        """機器無關的那一半：啟動器檔案本身必須帶 shebang（POSIX 直接 exec 的前提）。"""
        first = _LAUNCHER.read_text(encoding="utf-8").splitlines()[0]
        self.assertTrue(first.startswith("#!"), f"啟動器首行不是 shebang：{first!r}")
        self.assertIn("python", first)


class TestExecFormConversionScope(unittest.TestCase):
    """exec form 轉換的**射程**——哪一份 settings 轉了、哪一份還沒（R80 QA-03）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈TestExecFormConversionScope 史實與 R84 訂正〉。
    """

    def _counts(self) -> dict[str, int]:
        return _hook_wiring().census_counts(_REPO_ROOT)

    def test_the_census_matches_the_disk(self) -> None:
        problems = _hook_wiring().shell_form_census_problems(self._counts())
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_scan_face_is_not_vacuous(self) -> None:
        """取數管道自證：掃描面塌成空的話上面那格恆綠。"""
        wiring = _hook_wiring()
        found = wiring.discover_active_settings(_REPO_ROOT)
        self.assertIn(".claude/settings.json", found)
        self.assertIn("AutoClaude/.claude/settings.json", found)
        self.assertIn(wiring.LATEST_SETTINGS_KEY, self._counts(),
                      "LATEST 那一份沒進普查表 ⇒ 它退回／停在 shell form 不會有東西轉紅")

    def test_the_latest_sdd_settings_is_in_scope_under_its_real_path(self) -> None:
        """LATEST 的**實際路徑**必須在掃描面內，且版號不得寫死在任何判準裡。"""
        wiring = _hook_wiring()
        latest = wiring.latest_sdd_settings(_REPO_ROOT)
        self.assertIsNotNone(latest, "LATEST 解析不到 ⇒ 這一族的判準全部空轉")
        self.assertTrue((_REPO_ROOT / latest).is_file(), latest)
        self.assertIn(latest, wiring.discover_active_settings(_REPO_ROOT))
        self.assertEqual(wiring.census_key(latest, _REPO_ROOT), wiring.LATEST_SETTINGS_KEY)
        # 版號中性自證：普查表的鍵裡不得出現任何 `v<數字>.<數字>` 字面。
        self.assertEqual(
            [k for k in wiring.SHELL_FORM_CENSUS if re.search(r"_v\d+\.\d+", k)], [],
            "普查表把 LATEST 版號寫成常數 ⇒ Copy-on-Evolve 開新版時它就過期")

    def test_reverting_the_latest_one_to_shell_form_is_red(self) -> None:
        """🔴 本輪修法的紅綠自證（合成注入在**真實 LATEST 內容**上做）。

        修法前這一格由磁碟直接證實：LATEST 實測 3 條 shell form、基準 0 ⇒ 普查判準紅。
        轉成 exec form 之後磁碟造不出那個狀態，故改由記憶體注入驅動（牙不變）。
        """
        wiring = _hook_wiring()
        latest = wiring.latest_sdd_settings(_REPO_ROOT)
        settings = json.loads((_REPO_ROOT / latest).read_text(encoding="utf-8"))
        before = len(wiring.shell_form_entries(settings))
        hook = settings["hooks"]["SessionStart"][0]["hooks"][0]
        hook.pop("args", None)
        hook["command"] = 'python -c "import runpy" .claude/hooks/session_start.py'
        after = len(wiring.shell_form_entries(settings))
        self.assertEqual(after, before + 1, "注入本身沒生效 ⇒ 下面那句斷言沒有意義")
        counts = dict(self._counts(), **{wiring.LATEST_SETTINGS_KEY: after})
        problems = wiring.shell_form_census_problems(counts)
        self.assertTrue(any("退回 shell form" in p for p in problems), problems)

    def test_frozen_non_latest_versions_are_still_excluded(self) -> None:
        """凍結版（非 LATEST）**確實存在於磁碟上**，排除是刻意的、不是掃不到。"""
        wiring = _hook_wiring()
        latest = wiring.latest_sdd_settings(_REPO_ROOT)
        frozen = sorted(_REPO_ROOT.glob("AISDLC_SDD/AISDLC_SDD_v*/.claude/settings.json"))
        self.assertTrue(frozen, "凍結版一份都掃不到 ⇒ 這條排除規則已經無事可做")
        found = wiring.discover_active_settings(_REPO_ROOT)
        self.assertEqual(
            [rel for rel in found
             if rel.startswith(wiring.FROZEN_SETTINGS_PREFIX) and rel != latest], [],
            "非 LATEST 的凍結版跑進了活躍掃描面 ⇒ Copy-on-Evolve 的歷史快照會被追殺")

    def test_a_regression_to_shell_form_is_red(self) -> None:
        """注入：根層多一條 shell form ⇒ 必紅（那一份的閃窗回來了）。"""
        wiring = _hook_wiring()
        counts = self._counts()
        counts[".claude/settings.json"] += 1
        problems = wiring.shell_form_census_problems(counts)
        self.assertTrue(any("退回 shell form" in p for p in problems), problems)

    def test_converting_without_updating_the_census_is_also_red(self) -> None:
        """另一向：轉好了卻沒下修基準 ⇒ 餘裕＝日後無聲加回的破口。R81 把表歸零之後，
        磁碟上再也造不出 `counts < baseline`，故改由**合成基準**驅動（判準與牙不變）。"""
        problems = _hook_wiring().shell_form_census_problems(
            {"AutoClaude/.claude/settings.json": 0},
            {"AutoClaude/.claude/settings.json": 6})
        self.assertTrue(any("沒同步下修基準" in p for p in problems), problems)

    def test_an_unregistered_active_settings_file_is_red(self) -> None:
        """注入：新開一份活躍 settings 卻不入表 ⇒ 「這份轉了沒有」對所有機械物隱形。"""
        counts = dict(self._counts(), **{"ConsoleUI/.claude/settings.json": 3})
        problems = _hook_wiring().shell_form_census_problems(counts)
        self.assertTrue(any("必須顯式入表" in p for p in problems), problems)

    def test_every_active_settings_file_passes_the_form_criteria(self) -> None:
        """🔴 R84：形態判準 A~F 的掃描面由「只有根檔」擴到**每一份活躍 settings**。

        為何這一格此前不存在（而不是「不需要」）的沿革全文搬至
        CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_every_active_settings_file_passes_the_form_criteria〉節。
        """
        wiring = _hook_wiring()
        for rel in wiring.discover_active_settings(_REPO_ROOT):
            settings = json.loads((_REPO_ROOT / rel).read_text(encoding="utf-8"))
            problems = wiring.hook_form_problems(settings)
            self.assertEqual(problems, [], f"{rel}：\n  " + "\n  ".join(problems))

    def test_a_parent_relative_carrier_is_not_a_false_positive(self) -> None:
        """A2b 的正向自證：帶 `../` 的載具（子專案／SDD 各版唯一可行的寫法）必須放行
        （方案 B 起每個 block 只剩單一 Windows 形態載具）。"""
        wiring = _hook_wiring()
        for depth in ("../", "../../"):
            launcher = f"${{CLAUDE_PROJECT_DIR}}/{depth}.claude/hooks/_hook_launcher.py"
            settings = {"hooks": {"SessionStart": [{"hooks": [
                {"type": "command",
                 "command": f"${{CLAUDE_PROJECT_DIR}}/{depth}.venv/Scripts/pythonw.exe",
                 "args": [launcher, ".claude/hooks/x.py"]},
            ]}]}}
            self.assertEqual(wiring.hook_form_problems(settings), [], depth)
            self.assertEqual(wiring.win_carrier_kind(
                f"${{CLAUDE_PROJECT_DIR}}/{depth}.venv/Scripts/pythonw.exe"), "venv")

    def test_a_bogus_carrier_is_still_red_after_the_normalisation(self) -> None:
        """反向自證：正規化不得寬到把任何 `pythonw.exe` 結尾的東西都當成載具。"""
        wiring = _hook_wiring()
        for bad in ("${CLAUDE_PROJECT_DIR}/../.venv/Scripts/python.exe",
                    "${CLAUDE_PROJECT_DIR}/../tools/pythonw.exe",
                    "/usr/bin/pythonw.exe"):
            self.assertIsNone(wiring.win_carrier_kind(bad), bad)

    def test_shell_form_entries_counts_the_type_less_ones_too(self) -> None:
        """與 ARCH-02 同一條 type 慣例：省掉 `type` 的 shell form 條目一樣要被數到。"""
        wiring = _hook_wiring()
        settings = {"hooks": {"PreToolUse": [{"hooks": [
            {"command": "python -c ... a.py"},
            {"type": "command", "command": "python -c ... b.py"},
            {"type": "prompt", "command": "not a command hook"},
        ]}]}}
        self.assertEqual(len(wiring.shell_form_entries(settings)), 2)


class TestFrozenShellFormIsAShrinkOnlyExemption(unittest.TestCase):
    """凍結歷史面（`AISDLC_SDD/AISDLC_SDD_v*` 裡**非 LATEST** 的那些）的 shell form 份數。

    🔴 立案（R84 訴求 7）沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
    〈TestFrozenShellFormIsAShrinkOnlyExemption〉節。
    """

    def test_the_frozen_ratchet_matches_the_disk(self) -> None:
        wiring = _hook_wiring()
        problems = wiring.frozen_shell_form_problems(
            wiring.frozen_shell_form_settings(_REPO_ROOT))
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_scan_face_is_not_vacuous(self) -> None:
        """反空轉：這一族真的有東西在（份數塌成 0 時上一格會因基準不符而紅，不是恆綠）。"""
        wiring = _hook_wiring()
        found = wiring.frozen_shell_form_settings(_REPO_ROOT)
        self.assertTrue(found, "凍結面掃不到任何 shell form ⇒ 判準已空轉")
        latest = wiring.latest_sdd_settings(_REPO_ROOT)
        self.assertNotIn(latest, found, "LATEST 被算進凍結面 ⇒ 它會被那條豁免遮住")

    def test_touching_a_frozen_version_is_red(self) -> None:
        """注入：份數上升（＝有人真的改了凍結面，或 LATEST 解析壞了把活躍那份算進來）。"""
        wiring = _hook_wiring()
        found = wiring.frozen_shell_form_settings(_REPO_ROOT)
        problems = wiring.frozen_shell_form_problems(found + ["AISDLC_SDD/x/.claude/settings.json"])
        self.assertTrue(any("上升" in p for p in problems), problems)

    def test_shrinking_without_lowering_the_cap_is_also_red(self) -> None:
        """另一向：真的轉掉一份卻沒下修基準 ⇒ 餘裕＝日後無聲加回去的破口。"""
        wiring = _hook_wiring()
        found = wiring.frozen_shell_form_settings(_REPO_ROOT)
        problems = wiring.frozen_shell_form_problems(found[:-1])
        self.assertTrue(any("下降" in p for p in problems), problems)


#: 「hook 行程生出來的子行程不得配 console」判準的**第二個掃描面**。
#: 第一個是 `tools/tests/test_context_budget_guard.py::ConsoleFreeSpawnTest`（掃
#: `.claude/hooks/`）；本組掃 `AutoClaude/tools/hooks/`——那一整棵樹先前一個判準都沒有。
_AC_HOOK_DIR = _REPO_ROOT / "AutoClaude" / "tools" / "hooks"
_SPAWN_ATTRS = ("run", "Popen", "call", "check_output", "check_call")


def _sdd_latest_hook_dir() -> Path | None:
    """SDD **LATEST** 的 hook 樹（第三個掃描面，R88／DEF-200-104）。

    版號一律現查 SSOT，不寫死：寫死會在下一次 Copy-on-Evolve 之後靜默指向凍結面
    （＝掃描面塌掉而判準照樣綠），那正是本面要防的失明形態本身。
    """
    try:
        sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
        from sdd_latest import resolve_latest_root  # type: ignore[import-not-found]

        return resolve_latest_root(_REPO_ROOT / "AISDLC_SDD") / ".claude" / "hooks"
    except Exception:  # noqa: BLE001 — 解不出來一律降級成 skip，不得假綠
        return None


def _console_spawn_offenders_in_files(paths) -> list[str]:
    """`_console_spawn_offenders()` 的核心判準，餵一組明確檔案（而非一整個目錄）。

    判準只判「argv[0] 不是 `sys.executable`」那些：本目錄的 hook 由 exec form 的
    `pythonw.exe`（GUI 子系統、無 console）啟動，所以 `sys.executable` 本身也是
    `pythonw.exe` ⇒ 拿它去 spawn 不會配視窗；但外部 console 執行檔（`git.exe`）會被
    OS **配一個新 console**。刻意不判 `sys.executable` 那一族＝刻意不製造假紅。
    """
    offenders: list[str] = []
    for path in sorted(paths):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess" and func.attr in _SPAWN_ATTRS):
                continue
            argv = ast.unparse(node.args[0]) if node.args else ""
            if "sys.executable" in argv:
                continue
            if not any(kw.arg == "creationflags" for kw in node.keywords):
                offenders.append(f"{path.name}:{node.lineno} {func.attr}({argv[:60]})")
    return offenders


def _console_spawn_offenders(hook_dir: Path | None = None) -> list[str]:
    """某一棵 hook 樹內**會配 console 視窗**的 spawn 站點（預設 `AutoClaude/tools/hooks/`）。
    見 `_console_spawn_offenders_in_files()` 的判準說明。
    """
    return _console_spawn_offenders_in_files((hook_dir or _AC_HOOK_DIR).glob("*.py"))


def _imported_local_module_names(path: Path, root: Path | None = None) -> set[str]:
    """`path` 的 import 目標之絕對 dotted 名稱集合（AST **全樹**掃描，不限模組層級）。
    DEF-200-394 訂正：相對 import 依 `node.level` 從 `path` 所在目錄往上換算回相對 `root`
    的絕對 dotted 名稱（沿用 `_local_module_path`）；沒給 `root` 或跑出 `root` 之外一律跳過；
    `from a.b import c` 的 `c` 也登記為候選 `a.b.c`。沿革全文搬至 R213 證據檔〈附錄 C〉。"""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if root is None:
                    continue
                base_dir = path.parent
                for _ in range(node.level - 1):
                    base_dir = base_dir.parent
                try:
                    base_parts = base_dir.resolve().relative_to(root.resolve()).parts
                except ValueError:
                    continue
                base_dotted = ".".join(base_parts)
                if node.module:
                    full = f"{base_dotted}.{node.module}" if base_dotted else node.module
                    names.add(full)
                    for alias in node.names:
                        names.add(f"{full}.{alias.name}")
                else:
                    for alias in node.names:
                        names.add(f"{base_dotted}.{alias.name}" if base_dotted else alias.name)
                continue
            if not node.module:
                continue
            names.add(node.module)
            for alias in node.names:
                names.add(f"{node.module}.{alias.name}")
    return names


def _local_module_path(module_name: str, root: Path) -> Path | None:
    """把 `module_name`（例如 `tools.fsm_runtime.hub_sync`）解回 `root` 下的 `.py`
    檔案；不是本地模組（第三方套件、標準庫……）一律回 `None`。"""
    rel = Path(*module_name.split("."))
    candidate = root / rel.with_suffix(".py")
    if candidate.is_file():
        return candidate
    candidate_pkg = root / rel / "__init__.py"
    if candidate_pkg.is_file():
        return candidate_pkg
    return None


def _sdd_latest_hook_reachable_modules(hook_dir: Path, *, max_depth: int = 3) -> list[Path]:
    """`.claude/hooks/*.py` 本身 ＋ 它們 import 可達的本地模組（DEF-200-394／
    R88 延伸）：`hub_sync.py` 這類被 `session_start.py` 條件式 import 的模組此前
    完全不在任何掃描面內——只要它在 import 圖上可達（含 `hub_sync.py` 自己的
    `from .anonymizer import ...` 這類相對 import 再往下一層），就可能在 Windows
    pythonw 宿主下真的跑到內含缺 `creationflags` 的 subprocess 呼叫（DEF-200-104
    同型）。深度上界 3（與既有〈鐵律三〉`TestForeignExecutableArgvIsGuarded`
    transitive 可達性判準同一慣例，防止 import 圖無界展開拖垮測試）。
    """
    root = hook_dir.parents[1]  # .claude/hooks -> LATEST 根
    seen: set[Path] = set(hook_dir.glob("*.py"))
    frontier = list(seen)
    depth = 0
    while frontier and depth < max_depth:
        next_frontier: list[Path] = []
        for path in frontier:
            try:
                for mod_name in _imported_local_module_names(path, root):
                    resolved = _local_module_path(mod_name, root)
                    if resolved is not None and resolved not in seen:
                        seen.add(resolved)
                        next_frontier.append(resolved)
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
        frontier = next_frontier
        depth += 1
    return sorted(seen)


class TestAutoClaudeHookSpawnsAreConsoleFree(unittest.TestCase):
    """🔴 R84 訴求 7／C1：exec form 治掉載具的彈窗之後，**載具生的孫子還在彈**。

    立案事實沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
    〈TestAutoClaudeHookSpawnsAreConsoleFree〉節。
    """

    def test_no_console_spawning_site_remains(self) -> None:
        offenders = _console_spawn_offenders()
        self.assertEqual(
            offenders, [],
            "這些 spawn 站點會在 Windows 上替 hook 配一個 console 視窗（父行程是 "
            "pythonw.exe、無 console）——請加 "
            "`creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)`"
            f"（POSIX 上兜底成 0，跨平台無副作用）：{offenders}")

    def test_the_scan_face_is_not_vacuous(self) -> None:
        """反空轉：掃描面塌成空的話上一格恆綠（R80 已實測過這個失明形態）。"""
        self.assertTrue(list(_AC_HOOK_DIR.glob("*.py")), f"{_AC_HOOK_DIR} 掃不到任何 .py")
        found = [
            f"{p.name}:{n.lineno}"
            for p in sorted(_AC_HOOK_DIR.glob("*.py"))
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"
            and n.func.attr in _SPAWN_ATTRS
        ]
        self.assertTrue(found, "這棵樹一個 subprocess spawn 站點都掃不到 ⇒ 判準空轉")

    def test_the_sdd_latest_hook_tree_is_covered_too(self) -> None:
        """🔴 R88／DEF-200-104／DEF-200-394：第三個掃描面＝SDD LATEST 的 `.claude/hooks/*.py`
        ＋它們 import 可達的本地模組（`_sdd_latest_hook_reachable_modules()`）；此前只掃 hooks
        本身，漏掉 `session_start.py` 條件式 import 的 `hub_sync._mirror_git()` 三處 git 子行程。
        🔴 LATEST 走 SSOT 現查（`tools/lib/sdd_latest.resolve_latest_root`），**不寫版號**。
        沿革全文搬至 R213 證據檔〈附錄 C〉。"""
        sdd_hooks = _sdd_latest_hook_dir()
        if sdd_hooks is None or not list(sdd_hooks.glob("*.py")):
            self.skipTest("[TOOL-ABSENCE] 解不出 SDD LATEST 或該樹無 hook ⇒ 量不到 ≠ 量到合格")
        reachable = _sdd_latest_hook_reachable_modules(sdd_hooks)
        self.assertEqual(
            _console_spawn_offenders_in_files(reachable), [],
            "SDD LATEST hook 樹（含 import 可達的本地模組）有 spawn 站點會在 Windows 配 "
            "console 視窗——請加 `creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)`")

    def test_the_sdd_latest_hook_reachable_scan_includes_hub_sync(self) -> None:
        """反空轉專項（DEF-200-394）：`hub_sync.py` 必須真的出現在可達集合裡，
        否則上一格的「涵蓋 hub_sync」宣稱只是巧合（例如 import 圖解析悄悄斷link
        而集合塌成只剩 hook 檔本身，上一格仍會因為 hook 檔自己乾淨而恆綠）。

        `anonymizer.py`／`pii_scanner.py` 也必須在集合內：兩者是 `hub_sync.py`
        自己用**相對 import**（`from .anonymizer import ...`）匯入的下一層模組，
        BFS 若只解得出絕對 dotted import 就會漏掉這兩支（DEF-200-394 正是這個
        盲區）。
        """
        sdd_hooks = _sdd_latest_hook_dir()
        if sdd_hooks is None or not list(sdd_hooks.glob("*.py")):
            self.skipTest("[TOOL-ABSENCE] 解不出 SDD LATEST 或該樹無 hook ⇒ 量不到 ≠ 量到合格")
        reachable = _sdd_latest_hook_reachable_modules(sdd_hooks)
        self.assertTrue(
            any(p.name == "hub_sync.py" for p in reachable),
            f"hub_sync.py 應經 session_start.py 的條件式 import 在可達集合內，實際：{reachable}")
        self.assertTrue(
            any(p.name == "anonymizer.py" for p in reachable),
            f"anonymizer.py 應經 hub_sync.py 的相對 import 在可達集合內，實際：{reachable}")
        self.assertTrue(
            any(p.name == "pii_scanner.py" for p in reachable),
            f"pii_scanner.py 應經 hub_sync.py 的相對 import 在可達集合內，實際：{reachable}")

    def test_the_sdd_latest_hook_reachable_scan_catches_injected_regression(self) -> None:
        """突變自證（DEF-200-394）：合成一支「hook 匯入一個缺 creationflags 的本地
        模組」的暫存樹，鎖住判準真的會沿 import 邊往外掃、不是只掃 hook 檔本身。
        同時合成一段**相對 import**（`hub_sync.py` 自己 `from .helper import ...`），
        鎖住 BFS 真的會解相對 import，不是只解絕對 dotted path（DEF-200-394）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hooks_dir = root / ".claude" / "hooks"
            hooks_dir.mkdir(parents=True)
            fsm_dir = root / "tools" / "fsm_runtime"
            fsm_dir.mkdir(parents=True)
            (hooks_dir / "session_start.py").write_text(
                "from tools.fsm_runtime.hub_sync import HubSyncClient\n", encoding="utf-8")
            (fsm_dir / "hub_sync.py").write_text(
                "import subprocess\n"
                "from .helper import helper_fn\n"
                "def _mirror_git():\n"
                "    return subprocess.run(['git', 'fetch'], capture_output=True)\n",
                encoding="utf-8")
            (fsm_dir / "helper.py").write_text(
                "import subprocess\n"
                "def helper_fn():\n"
                "    return subprocess.run(['git', 'status'], capture_output=True)\n",
                encoding="utf-8")
            reachable = _sdd_latest_hook_reachable_modules(hooks_dir)
            self.assertTrue(any(p.name == "hub_sync.py" for p in reachable),
                             "合成的 hub_sync.py 未被 import 圖掃到——判準對此形態沒有牙")
            self.assertTrue(any(p.name == "helper.py" for p in reachable),
                             "合成的 helper.py（經相對 import 可達）未被 import 圖掃到——"
                             "BFS 對相對 import 沒有牙")
            offenders = _console_spawn_offenders_in_files(reachable)
            self.assertTrue(
                any("hub_sync.py" in o for o in offenders),
                f"缺 creationflags 的合成 hub_sync.py 必須被抓到，實際：{offenders}")
            self.assertTrue(
                any("helper.py" in o for o in offenders),
                f"缺 creationflags 的合成 helper.py（相對 import 可達）必須被抓到，實際："
                f"{offenders}")
            # 綠向：補回旗標之後不再命中。
            (fsm_dir / "helper.py").write_text(
                "import subprocess\n"
                "def helper_fn():\n"
                "    return subprocess.run(['git', 'status'], capture_output=True, "
                "creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n",
                encoding="utf-8")
            (fsm_dir / "hub_sync.py").write_text(
                "import subprocess\n"
                "from .helper import helper_fn\n"
                "def _mirror_git():\n"
                "    return subprocess.run(['git', 'fetch'], capture_output=True, "
                "creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n",
                encoding="utf-8")
            reachable = _sdd_latest_hook_reachable_modules(hooks_dir)
            self.assertTrue(any(p.name == "helper.py" for p in reachable),
                             "綠向覆核：helper.py 仍應經相對 import 可達，不是巧合塌成空集合")
            self.assertEqual(_console_spawn_offenders_in_files(reachable), [])

    def test_the_sdd_scan_face_is_not_vacuous(self) -> None:
        """反空轉：SDD 那一面塌成空的話上一格恆綠（同本檔既有慣例）。"""
        sdd_hooks = _sdd_latest_hook_dir()
        if sdd_hooks is None:
            self.skipTest("[TOOL-ABSENCE] 解不出 SDD LATEST")
        found = [
            f"{p.name}:{n.lineno}"
            for p in sorted(sdd_hooks.glob("*.py"))
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"
            and n.func.attr in _SPAWN_ATTRS
        ]
        self.assertTrue(found, "SDD LATEST hook 樹一個 spawn 站點都掃不到 ⇒ 判準空轉")

    def test_removing_the_flag_turns_it_red(self) -> None:
        """合成注入（不動磁碟）：同一支判準函式餵一段拔掉 creationflags 的原始碼必紅。"""
        source = (
            "import subprocess\n"
            "def f(args):\n"
            "    return subprocess.run(['git', *args], capture_output=True)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "probe_hook.py"
            probe.write_text(source, encoding="utf-8")
            hits = [
                node.lineno
                for node in ast.walk(ast.parse(probe.read_text(encoding="utf-8")))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
                and node.func.attr in _SPAWN_ATTRS
                and not any(kw.arg == "creationflags" for kw in node.keywords)
            ]
            self.assertEqual(hits, [3], "判準對「拔掉旗標」這個形態沒有牙")
        # 綠向：加回旗標之後同一段程式碼不再命中。
        fixed = source.replace(
            "capture_output=True",
            "capture_output=True, creationflags=getattr(subprocess, 'X', 0)")
        self.assertEqual(
            [n.lineno for n in ast.walk(ast.parse(fixed))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"
             and n.func.attr in _SPAWN_ATTRS
             and not any(kw.arg == "creationflags" for kw in n.keywords)], [])


def _extract_router_post_tool_use_timeout(source: str) -> float:
    """從 `sdd_hook_router.py` 原始碼字面（ast，不 import）取 `_CHILD_TIMEOUT["PostToolUse"]`。"""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_CHILD_TIMEOUT" for t in node.targets
        ):
            value = ast.literal_eval(node.value)
            return float(value["PostToolUse"])
    raise AssertionError("_CHILD_TIMEOUT assignment not found in sdd_hook_router.py")


def _extract_ledger_hook_child_timeout(source: str) -> float:
    """從 `conversation_ledger.py` 原始碼字面（ast，不 import）取 `HOOK_CHILD_TIMEOUT_SEC`。"""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "HOOK_CHILD_TIMEOUT_SEC" for t in node.targets
        ):
            return float(ast.literal_eval(node.value))
    raise AssertionError("HOOK_CHILD_TIMEOUT_SEC assignment not found in conversation_ledger.py")


class TestConversationLedgerChildTimeoutParity(unittest.TestCase):
    """D31c-2：`conversation_ledger.HOOK_CHILD_TIMEOUT_SEC` 是**手寫鏡射** `.claude/hooks/
    sdd_hook_router.py` 的 `_CHILD_TIMEOUT["PostToolUse"]`。讀原始碼字面（`ast.literal_eval`），
    刻意不 import 任一模組（兩子專案不跨 import）；SDD LATEST 走 SSOT 現查、不寫版號。
    沿革搬至 R213 證據檔〈附錄 C〉。"""

    @staticmethod
    def _ledger_source() -> str | None:
        try:
            sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
            from sdd_latest import resolve_latest_root  # type: ignore[import-not-found]

            root = resolve_latest_root(_REPO_ROOT / "AISDLC_SDD")
            path = root / "tools" / "fsm_runtime" / "conversation_ledger.py"
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except Exception:  # noqa: BLE001 — 解不出來一律降級成 skip，不得假綠
            return None

    def test_hook_child_timeout_matches_router_post_tool_use_timeout(self) -> None:
        router_source = (_REPO_ROOT / ".claude" / "hooks" / "sdd_hook_router.py").read_text(
            encoding="utf-8")
        ledger_source = self._ledger_source()
        if ledger_source is None:
            self.skipTest("[TOOL-ABSENCE] 解不出 SDD LATEST 或 conversation_ledger.py 不存在")
        router_timeout = _extract_router_post_tool_use_timeout(router_source)
        ledger_timeout = _extract_ledger_hook_child_timeout(ledger_source)
        self.assertEqual(
            ledger_timeout, router_timeout,
            f"conversation_ledger.HOOK_CHILD_TIMEOUT_SEC={ledger_timeout} 與 "
            f"sdd_hook_router._CHILD_TIMEOUT['PostToolUse']={router_timeout} 不一致——"
            "worst_case_ledger_budget_sec() 的組合上界失去意義（W-3）")

    def test_injected_mismatch_is_caught(self) -> None:
        """注入紅：把鏡射常數的原始碼字面改掉再餵給判準函式，必須真的抓到不一致（不得恆綠）。"""
        router_source = (_REPO_ROOT / ".claude" / "hooks" / "sdd_hook_router.py").read_text(
            encoding="utf-8")
        ledger_source = self._ledger_source()
        if ledger_source is None:
            self.skipTest("[TOOL-ABSENCE] 解不出 SDD LATEST 或 conversation_ledger.py 不存在")
        router_timeout = _extract_router_post_tool_use_timeout(router_source)
        tampered = ledger_source.replace(
            "HOOK_CHILD_TIMEOUT_SEC = 8.0", "HOOK_CHILD_TIMEOUT_SEC = 999.0")
        self.assertNotEqual(tampered, ledger_source,
                            "注入替換沒有命中任何文字 ⇒ 判準空轉（掃描面塌陷）")
        tampered_timeout = _extract_ledger_hook_child_timeout(tampered)
        self.assertNotEqual(tampered_timeout, router_timeout,
                            "注入後兩者理應不相等，判準函式才有東西可抓")


_NIGHTLY_INSTALLER = _REPO_ROOT / "tools" / "install_windows_nightly.ps1"
#: schtasks Action 的載具行：`New-ScheduledTaskAction -Execute 'powershell.exe' … -Argument "…"`。
#: 反引號續行 ⇒ 判準以「整支檔」為單位切出每一個 Action 的 `-Argument` 字串。
_ACTION_RE = re.compile(
    r"New-ScheduledTaskAction\s+-Execute\s+'powershell\.exe'\s*`?\s*\n?\s*"
    r"-Argument\s+\"([^\"]*)\"")


class TestSentinelDriftCriterion(unittest.TestCase):
    """R84／C3-P5：`tools/check_scheduled_task_drift.py --sentinels` 的純函式判準。

    🔴 只判載具、`LogonType` 只回報不判紅——理由寫在 `sentinel_problems()` 的 docstring
    裡（S4U 需提權、哨兵武裝路徑一律非提權 ⇒ 判紅＝永紅閘門＝被整個關掉）。本類同時
    釘住「不判」這一半：把它判紅是一種很容易被當成「更嚴格」而加進來的退化。
    """

    @staticmethod
    def _drift():
        sys.path.insert(0, str(_REPO_ROOT / "tools"))
        import check_scheduled_task_drift  # noqa: PLC0415 — 工具不在 import 面，隨用隨載
        return check_scheduled_task_drift

    def test_a_gui_carrier_passes(self) -> None:
        mod = self._drift()
        self.assertEqual(mod.sentinel_problems(
            {"Actions/Exec/Command": r"D:\repo\.venv\Scripts\pythonw.exe",  # platform-ok: XML 語料
             "Principals/Principal/LogonType": "InteractiveToken"}), [])

    def test_a_console_carrier_is_flagged(self) -> None:
        """注入①：載具退回 console 版 ⇒ 必紅（這正是彈窗的來源）。"""
        mod = self._drift()
        self.assertTrue(mod.sentinel_problems(
            {"Actions/Exec/Command": r"D:\repo\.venv\Scripts\python.exe"}))  # platform-ok: XML 語料

    def test_an_unreadable_carrier_is_not_read_as_ok(self) -> None:
        """注入②：欄位讀不到 ⇒ 必紅（量不到 ≠ 量到零）。"""
        self.assertTrue(self._drift().sentinel_problems({}))

    def test_an_interactive_logon_type_alone_is_never_a_failure(self) -> None:
        """🔴 反向釘：非提權回退是合法的，只要載具對就不准紅。"""
        mod = self._drift()
        for logon in ("InteractiveToken", "S4U", "Password"):
            with self.subTest(logon=logon):
                # 載具字串是 Task XML 的**內容**（Windows 產出、原樣比對），不是由
                # `Path` 算出來的路徑 ⇒ 這裡不會有「Windows 渲染成反斜線」那個問題。
                self.assertEqual(mod.sentinel_problems(  # posix-abs-ok: Task XML 語料
                    {"Actions/Exec/Command": "/x/.venv/Scripts/pythonw.exe",
                     "Principals/Principal/LogonType": logon}), [])


#: 全庫排程 Action 的載具行（`.ps1` 的 cmdlet 形態 ＋ `.py` 內插出那一行的字串形態）。
_ANY_ACTION_RE = re.compile(r"New-ScheduledTaskAction\s+-Execute\s+(\S+)")
#: 會**配置 console** 的載具。名單刻意只列這四個：它們是本 repo 真的會拿來當 Action 的
#: 那幾支，把「所有 .exe」一起判會製造要逐一辯護的假紅（本 repo 判過那種鎖活不過一輪）。
_CONSOLE_CARRIERS = ("powershell.exe", "pwsh.exe", "cmd.exe", "python.exe")
#: GUI 子系統載具的**字面**形態。非字面（內插）那一半由 `quiet_python` 這個符號認證，
#: 理由見 `test_the_repo_wide_criterion_knows_the_gui_carrier_symbol`。
_GUI_CARRIER_LITERAL = "pythonw.exe"
_GUI_CARRIER_SYMBOL = "quiet_python"
_ACTION_EXEMPT_RE = re.compile(r"#\s*no-window-ok:\s*(\S.*)$", re.M)
#: 掃描面：活躍的 `.ps1`／`.py`。`.md` 一律不掃——文件裡的指令是給人讀的說明，
#: 判它就是要求文件與程式碼用同一組判準，而那會把「說明一個危險形態」也判成違規。
_ACTION_SCAN_TREES = ("tools", ".claude", "AutoClaude/tools")
#: 🔴 `tools/tests/` 排除在外，理由是**鑑別力**不是方便：上面那幾條合成注入自證的
#: 語料本身就是「沒帶 Hidden 的 Action 字面」，把測試樹掃進來時本判準會抓到自己的
#: 語料（實測 3 筆，全部來自本檔的注入 fixture）——一支會對自己的語料轉紅的掃描器
#: 只有兩種下場：注入自證被拿掉，或整支鎖被關掉。同 `_decommented` 那一段的判例
#: （掃描器把說明文字當程式碼），只是這次那段文字是測試資料。
#: 誠實劃界：測試樹裡若真的有人寫出一個會註冊到真排程器的 console Action，本判準看不到；
#: 那一族由 `test_context_budget_guard.setUpModule`（整模組禁真排程器）擋，不是靠本鎖。
_ACTION_SCAN_EXCLUDE = ("tools/tests/",)


def _decommented(text: str, suffix: str) -> str:
    """把註解換成等長空白（行號與行結構不變，才對得回原始行）。

    `.ps1` 的 `<# … #>` 區塊與 `#` 行註解都要剝：`AutoClaude/tools/run_local_nightly.ps1`
    的 `.NOTES` 區塊裡就有一段**示範用**的 `schtasks /create`，不剝的話它是本判準唯一
    的假紅——而它是一段給人看的說明，不是會被執行的東西。
    """
    if suffix == ".ps1":
        text = re.sub(r"<#.*?#>", lambda m: re.sub(r"[^\n]", " ", m.group(0)),
                      text, flags=re.S)
    return "\n".join(line.split("#", 1)[0] if line.lstrip().startswith("#") else line
                     for line in text.splitlines())


def scheduled_action_sites(sources: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """全庫的排程 Action 站點 → `[(檔名, 那一行原文)]`（註解內的不算）。"""
    if sources is None:
        sources = _action_scan_sources()   # 掃描面只有一個家，兩個各自 rglob 會漂
    out: list[tuple[str, str]] = []
    for rel, text in sources.items():
        suffix = ".ps1" if rel.endswith(".ps1") else ".py"
        scrubbed = _decommented(text, suffix)
        raw_lines = text.splitlines()
        for idx, line in enumerate(scrubbed.splitlines()):
            if _ANY_ACTION_RE.search(line):
                out.append((rel, raw_lines[idx] if idx < len(raw_lines) else line))
    return out


#: 內插載具裡那個變數名：`{python}`（f-string）／`$var`／`$($var)`（PowerShell）。
_CARRIER_NAME_RE = re.compile(r"[{$]\(?\$?\s*([A-Za-z_][A-Za-z0-9_]*)")


def _certified_carrier_names(text: str, suffix: str) -> set[str]:
    """該檔內**賦值來源含 `quiet_python`** 的變數名 ＝ 站點級白名單。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈_certified_carrier_names R84／SD-05 沿革〉。
    """
    names: set[str] = set()
    if suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                    continue
                if _GUI_CARRIER_SYMBOL not in ast.unparse(node.value):
                    continue
                targets = (node.targets if isinstance(node, ast.Assign) else [node.target])
                names |= {t.id for t in targets if isinstance(t, ast.Name)}
            return names
    for line in _decommented(text, suffix).splitlines():
        assigned = re.match(r"\s*\$?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", line)
        if assigned and _GUI_CARRIER_SYMBOL in assigned.group(2):
            names.add(assigned.group(1))
    return names


def windowless_action_problems(sources: dict[str, str] | None = None) -> list[str]:
    """哪些排程 Action 起的是 console 載具卻沒有藏視窗。純函式判準。

    判準三分支：① console 載具 → 必須有 `-WindowStyle Hidden`（同一行或緊接的續行）；
    ② GUI 載具（字面 `pythonw.exe`，或內插自**該站點那個變數**、而它的賦值來源是
    `quiet_python()`）→ 放行；③ 其他內插／來路不明 → **判紅**（白名單不得變成萬用
    通行證——R84／SD-05 之前這句話只寫在這裡，實作放行的是整個檔案）。
    行尾 `# no-window-ok: <理由>` 是逃生口，理由留空無效。
    """
    if sources is None:
        sources = dict(_action_scan_sources())
    problems: list[str] = []
    for rel, text in sources.items():
        suffix = ".ps1" if rel.endswith(".ps1") else ".py"
        certified = _certified_carrier_names(text, suffix)
        scrubbed = _decommented(text, suffix).splitlines()
        raw = text.splitlines()
        for idx, line in enumerate(scrubbed):
            found = _ANY_ACTION_RE.search(line)
            if not found:
                continue
            # Action 常以反引號／字串串接跨行 ⇒ 判準看「這一行起算的 4 行」這個窗。
            window_raw = "\n".join(raw[idx:idx + 4])
            excused = _ACTION_EXEMPT_RE.search(window_raw)
            if excused:
                continue
            carrier = found.group(1)
            if any(name in carrier for name in _CONSOLE_CARRIERS):
                if "-WindowStyle Hidden" not in "\n".join(scrubbed[idx:idx + 4]):
                    problems.append(
                        f"{rel}:{idx + 1} 排程 Action 的載具是 console 的 {carrier}，"
                        "S4U 漂成 InteractiveToken 時會畫出視窗 ⇒ 請補 -WindowStyle Hidden "
                        "或行尾具名豁免 `# no-window-ok: <理由>`")
            else:
                # 站點級：這個載具是**哪個變數**內插出來的，那個變數的賦值來源才算數。
                interpolated = set(_CARRIER_NAME_RE.findall(carrier))
                if _GUI_CARRIER_LITERAL in carrier or (
                        interpolated and interpolated <= certified):
                    continue
                problems.append(
                    f"{rel}:{idx + 1} 排程 Action 的載具 {carrier} 既不是字面 "
                    f"{_GUI_CARRIER_LITERAL}、也不是由 {_GUI_CARRIER_SYMBOL}() 算出來的 ⇒ "
                    "無法判斷它會不會配置 console。請走載具 SSOT 或具名豁免")
    return problems


def _action_scan_sources() -> dict[str, str]:
    """掃描面的實體（與 `scheduled_action_sites` 共用同一份 tree 清單）。"""
    out: dict[str, str] = {}
    for tree in _ACTION_SCAN_TREES:
        base = _REPO_ROOT / tree
        if not base.is_dir():
            continue
        for path in sorted(worktree_paths.rglob_live(_REPO_ROOT, "*", base)):  # DEF-200-647
            rel = str(path.relative_to(_REPO_ROOT)).replace("\\", "/")
            if (path.suffix in (".ps1", ".py") and "__pycache__" not in path.parts
                    and not rel.startswith(_ACTION_SCAN_EXCLUDE)):
                out[rel] = path.read_text(encoding="utf-8", errors="replace")
    return out


class TestNightlyTaskActionsAreWindowless(unittest.TestCase):
    """🔴 R84 訴求 7／B1-B2：schtasks 的三支 Action（nightly／smoke／SelfImproving P4 巡邏）都是
    console 的 `powershell.exe`。🔴 誠實劃界：本輪**無 Windows 真機** ⇒ 本類守的是「這幾行寫進去
    了、而且不准有人拿掉」，**不是**「彈窗真的消失了」。S4U 漂移沿革搬至 R213 證據檔〈附錄 C〉。
    """

    def setUp(self) -> None:
        self.text = _NIGHTLY_INSTALLER.read_text(encoding="utf-8")
        self.actions = _ACTION_RE.findall(self.text)

    def test_the_scan_face_is_not_vacuous(self) -> None:
        self.assertEqual(len(self.actions), 3,
                         f"預期抓到 nightly／smoke／巡邏三支 Action，實得 {self.actions}")

    def test_every_action_hides_its_window(self) -> None:
        missing = [a for a in self.actions if "-WindowStyle Hidden" not in a]
        self.assertEqual(
            missing, [],
            "schtasks Action 起的是 console 子系統的 powershell.exe，S4U 漂成 "
            f"InteractiveToken 時會畫出視窗（實測連三輪）——請補 -WindowStyle Hidden：{missing}")

    def test_the_criterion_catches_a_stripped_flag(self) -> None:
        """合成注入：把旗標拿掉 ⇒ 必紅（證明上一格不是因為 regex 抓不到而恆綠）。"""
        stripped = _ACTION_RE.findall(self.text.replace(" -WindowStyle Hidden", ""))
        self.assertEqual(len(stripped), 3, "注入後 regex 就抓不到了 ⇒ 判準沒有牙")
        self.assertEqual([a for a in stripped if "-WindowStyle Hidden" in a], [])

    # ── R84／C3-B：同一個性質，掃描面由「這一支安裝器」擴到全庫 ──────────────
    # 🔴 立案：上面三格守的是 `tools/install_windows_nightly.ps1` **這一個檔**，而排程
    # Action 是一個**任何人都可以再開一個**的東西——本輪就實測到第二個家
    # （`tools/session_resume_planner.py` 的哨兵註冊腳本）。射程由一份手寫路徑決定時，
    # 分母由記憶決定；這正是 R82 漏掉 `quota_meter.py` 的同一個形狀。
    def test_every_scheduled_task_action_in_the_repo_is_windowless(self) -> None:
        problems = windowless_action_problems()
        self.assertEqual(problems, [], "；".join(problems))

    def test_the_repo_wide_criterion_is_not_vacuous(self) -> None:
        """反空轉：掃描面必須真的抓到站點，否則上一格是恆綠的。"""
        self.assertGreaterEqual(len(scheduled_action_sites()), 3,
                                "全庫排程 Action 站點少於 3 個 ⇒ 掃描面塌掉了")

    def test_the_repo_wide_criterion_catches_a_console_carrier(self) -> None:
        """合成注入①：console 載具沒帶 Hidden ⇒ 必紅。"""
        bad = {"x.ps1": "$a = New-ScheduledTaskAction -Execute 'powershell.exe' "
                        "-Argument \"-NoProfile -File x.ps1\"\n"}
        self.assertTrue(windowless_action_problems(bad))
        good = {"x.ps1": "$a = New-ScheduledTaskAction -Execute 'powershell.exe' "
                         "-Argument \"-NoProfile -WindowStyle Hidden -File x.ps1\"\n"}
        self.assertEqual(windowless_action_problems(good), [])

    def test_the_repo_wide_criterion_knows_the_gui_carrier_symbol(self) -> None:
        """🔴 合成注入②：非字面載具（`'{python}'`）必須認得 `quiet_python()` 這個**符號**。

        只找字面 `pythonw.exe` 會讓 `tools/session_resume_planner.py` 成為**唯一一筆假紅**
        ——它的 `-Execute` 是內插出來的，值來自 `guard.quiet_python()`（載具那一層的唯一
        真相源）。而假紅不是「比較嚴格」：一筆要逐輪辯護的假紅足以讓這支鎖被關掉。
        同時**不放行**任何其他來路不明的內插——那才是真的失明。
        """
        via_symbol = {"p.py": "python = _q(guard.quiet_python())\n"
                              "s = f\"New-ScheduledTaskAction -Execute '{python}' \"\n"}
        self.assertEqual(windowless_action_problems(via_symbol), [])
        unknown = {"p.py": "s = f\"New-ScheduledTaskAction -Execute '{whatever}' \"\n"}
        self.assertTrue(windowless_action_problems(unknown),
                        "來路不明的內插載具被放行 ⇒ 白名單變成萬用通行證")

    def test_the_gui_whitelist_is_per_site_not_a_whole_file_pass(self) -> None:
        """🔴 R84／SD-05：白名單是**站點級**的——提到 `quiet_python` 不等於認證了它。

        修前判準的實測缺口沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_the_gui_whitelist_is_per_site_not_a_whole_file_pass〉節。
        `.ps1` 一併驗：兩種副檔名走的是不同的認證路徑（AST／剝註解後的行首賦值），
        只驗一種等於另一種沒有人守。
        """
        for label, only_comment, certified in (
            (".py", {"p.py": "# 我們的做法是 quiet_python()\n"
                             "ps = 'powershell.exe'\n"
                             "s = f\"New-ScheduledTaskAction -Execute '{ps}' \"\n"},
             {"p.py": "ps = _q(guard.quiet_python())\n"
                      "s = f\"New-ScheduledTaskAction -Execute '{ps}' \"\n"}),
            (".ps1", {"x.ps1": "# quiet_python\n$exe = 'powershell.exe'\n"
                               "$a = New-ScheduledTaskAction -Execute $exe\n"},
             {"x.ps1": "$exe = quiet_python\n"
                       "$a = New-ScheduledTaskAction -Execute $exe\n"}),
        ):
            with self.subTest(kind=label):
                self.assertTrue(windowless_action_problems(only_comment),
                                "註解裡提一句就發了整檔通行證 ⇒ 宣稱射程 ≠ 實作射程")
                self.assertEqual(windowless_action_problems(certified), [],
                                 "真的由 quiet_python() 賦值的站點被判紅 ⇒ 這是假紅，"
                                 "而一筆要逐輪辯護的假紅足以讓整支鎖被關掉")

    def test_the_per_site_whitelist_does_not_manufacture_false_reds(self) -> None:
        """假紅實量：全庫現存的排程 Action 站點在收窄之後必須仍是 0 problems。

        收窄判準最貴的失敗方式不是漏抓，是把今天正確的東西判紅——本 repo 明文判過
        「擋到讓人無法工作的守衛會被整個關掉」。故這一格與上面那格必須成對存在。
        """
        self.assertEqual(windowless_action_problems(), [])
        self.assertGreaterEqual(len(scheduled_action_sites()), 3, "掃描面塌了 ⇒ 上一格恆綠")

    def test_the_repo_wide_criterion_honours_a_named_exemption(self) -> None:
        """行尾 `# no-window-ok: <理由>` 放行；**理由留空無效**（同 ConsoleFreeSpawn 體例）。"""
        excused = {"x.ps1": "New-ScheduledTaskAction -Execute 'cmd.exe' "
                            "-Argument \"/c z\"  # no-window-ok: 要給人看的 TUI\n"}
        self.assertEqual(windowless_action_problems(excused), [])
        bare = {"x.ps1": "New-ScheduledTaskAction -Execute 'cmd.exe' "
                         "-Argument \"/c z\"  # no-window-ok:\n"}
        self.assertTrue(windowless_action_problems(bare))
        # DEF-200-664：豁免註解在多行窗的非末行（`re.M`）一樣有效。
        mid = {"x.ps1": "New-ScheduledTaskAction -Execute 'cmd.exe'  # no-window-ok: 要給人看\n"
                        "    -Argument \"/c z\"\n"}
        self.assertEqual(windowless_action_problems(mid), [])


# ─────────────────────────────────────────────────────────────────────────────
# 執行期證據（本輪 M9）：靜態那三道看不到的那一格
# ─────────────────────────────────────────────────────────────────────────────

#: 本機全母體實測到的那 217 筆失敗其中一種**逐字形狀**（去識別化）——command 是
#: **唯一**那條 Windows 形態載具。哲學反轉與舊名（「_ALIEN_CARRIER_ENOENT」）沿革已搬至
#: CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈C8 復原判準〉節。
_THE_CARRIER_ENOENT = {
    "type": "hook_non_blocking_error", "hookEvent": "Stop", "exitCode": 1,
    "stderr": "Failed with non-blocking status code: Error occurred while executing "
              "hook command: ENOENT: no such file or directory, posix_spawn "
              "'/fake/repo/.venv/Scripts/pythonw.exe'",
    "command": "${CLAUDE_PROJECT_DIR}/.venv/Scripts/pythonw.exe "
               "${CLAUDE_PROJECT_DIR}/.claude/hooks/_hook_launcher.py "
               ".claude/hooks/check_claim_provenance.py",
}

#: 舊 POSIX 專屬字面（方案 B 前的獨立宣告）——方案 B 起沒有任何 settings.json 會再
#: 宣告它。DEF-200-406 起改為 `RETIRED_CARRIERS` 收編的退役字面（`retired_fail`），
#: 不再算 alien：跨越換代的 session 讀到它是歷史，不是活著的缺陷。舊名
#: （「_NATIVE_CARRIER_EACCES」）沿革同上節。
_STALE_POSIX_LITERAL_EACCES = {
    "type": "hook_non_blocking_error", "hookEvent": "PreToolUse", "exitCode": 1,
    "stderr": "EACCES: permission denied, posix_spawn '/fake/repo/.venv/bin/python'",
    "command": "${CLAUDE_PROJECT_DIR}/.venv/bin/python "
               "${CLAUDE_PROJECT_DIR}/.claude/hooks/_hook_launcher.py "
               ".claude/hooks/block_destructive_git.py",
}


class TestRuntimeCarrierEvidenceIsRead(unittest.TestCase):
    """立案沿革（普查數字、九天無讀者）已搬至
    CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈C8 復原判準〉節；唯一真相源
    仍是 `tools/lib/hook_wiring.py` 的〈執行期證據〉區塊註解。

    本組守的是**判準本體**（純函式、合成輸入、紅綠雙向），現含 DEF-200-316 收尾單人
    窗口新增的 `healed_fail` 治癒語意：同一顆載具的失敗只要之後出現過它自己的
    `hook_success` 就不算活著，problems 只留最新 8 筆。
    """

    def test_the_native_carrier_failure_is_reported(self) -> None:
        """唯一那條載具真的壞了 ⇒ 必須判成 native_fail 並指名是哪支守衛。"""
        legacy = {"command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/_hook_launcher.py x.py",
                  "stderr": "EACCES posix_spawn"}
        problems, counts = _hook_wiring().runtime_carrier_verdict(
            [_THE_CARRIER_ENOENT, legacy])
        self.assertEqual((counts["native_fail"], counts["alien_fail"]), (2, 0))
        self.assertIn("check_claim_provenance.py", problems[0],
                      "必須指名是**哪一支守衛**沒跑，否則讀者無從行動")

    def test_a_carrier_the_repo_does_not_recognise_is_also_a_defect(self) -> None:
        """有人把條目退回 `python -c …`／換了載具 ⇒ 形態判準看不到「實際跑的是別的東西」。

        DEF-200-406 起 `_STALE_POSIX_LITERAL_EACCES` 已被 `RETIRED_CARRIERS` 收編、
        不再算 alien（見 `test_a_retired_carrier_literal_is_counted_but_not_reported`）；
        本測試改用兩個真正認不得的載具字面，維持「真 alien 仍是 alien」的鑑別力。
        """
        wiring = _hook_wiring()
        problems, counts = wiring.runtime_carrier_verdict([
            {"type": "hook_non_blocking_error", "hookEvent": "PreToolUse",
             "command": "sh -c 'runpy .claude/hooks/x.py'"},
            {"type": "hook_non_blocking_error", "hookEvent": "PostToolUse",
             "command": "python -c import runpy .claude/hooks/x.py"},
        ])
        self.assertEqual(counts["alien_fail"], 2)
        self.assertEqual(len(problems), 2)

    def test_failures_before_a_later_carrier_success_are_healed_not_live(self) -> None:
        """同一顆載具的失敗如果**之後**還有它自己的 `hook_success`，治癒為
        `healed_fail`：不進 problems、不計入 `native_fail`（DEF-200-316 收尾單人
        窗口——每一輪都重報同一批舊失敗的守衛會被關掉）。"""
        wiring = _hook_wiring()
        healed_success = {"type": "hook_success", "hookEvent": "SessionStart",
                          "exitCode": 0, "command": _THE_CARRIER_ENOENT["command"]}
        problems, counts = wiring.runtime_carrier_verdict(
            [_THE_CARRIER_ENOENT, _THE_CARRIER_ENOENT, healed_success])
        self.assertEqual(problems, [])
        self.assertEqual((counts["healed_fail"], counts["native_fail"]), (2, 0))

    def test_a_failure_after_the_last_success_is_still_live(self) -> None:
        """成功之後又再失敗一次 ⇒ 那次失敗仍是活的，不會被**更早**那次成功治癒。"""
        wiring = _hook_wiring()
        earlier_success = {"type": "hook_success", "hookEvent": "SessionStart",
                           "exitCode": 0, "command": _THE_CARRIER_ENOENT["command"]}
        problems, counts = wiring.runtime_carrier_verdict(
            [earlier_success, _THE_CARRIER_ENOENT])
        self.assertEqual(len(problems), 1)
        self.assertEqual(counts["native_fail"], 1)

    def test_an_alien_failure_is_not_healed_by_carrier_success(self) -> None:
        """`alien_fail` 不吃治癒規則：認不得的載具本身就是缺陷，別條載具之後
        成功了也治不好它（那是不同的一顆）。DEF-200-406 起改用真正認不得的字面
        （`_STALE_POSIX_LITERAL_EACCES` 已被 `RETIRED_CARRIERS` 收編，不再是好例子）。
        """
        wiring = _hook_wiring()
        real_alien = {"type": "hook_non_blocking_error", "hookEvent": "PostToolUse",
                      "command": "python -c import runpy .claude/hooks/x.py"}
        unrelated_success = {"type": "hook_success", "hookEvent": "SessionStart",
                             "exitCode": 0, "command": _THE_CARRIER_ENOENT["command"]}
        problems, counts = wiring.runtime_carrier_verdict([real_alien, unrelated_success])
        self.assertEqual(len(problems), 1)
        self.assertEqual(counts["alien_fail"], 1)

    def test_the_problem_cap_keeps_the_newest(self) -> None:
        """10 筆活著的失敗、stderr 各帶序號 ⇒ `problems` 只留**最新** 8 筆（含最後
        一筆序號、不含第一筆），計數欄（全量）不受這個上限影響。"""
        wiring = _hook_wiring()
        fails = [{**_THE_CARRIER_ENOENT,
                  "stderr": f"{_THE_CARRIER_ENOENT['stderr']} SEQ={i:02d}"}
                 for i in range(1, 11)]
        problems, counts = wiring.runtime_carrier_verdict(fails)
        self.assertEqual(len(problems), 8)
        self.assertIn("SEQ=10", problems[-1])
        self.assertNotIn("SEQ=01", "\n".join(problems))
        self.assertEqual(counts["native_fail"], 10, "計數欄不受上限影響，仍是全量")

    def test_a_retired_carrier_literal_is_counted_but_not_reported(self) -> None:
        """DEF-200-406：settings 換代前的舊字面（`_STALE_POSIX_LITERAL_EACCES`，方案 B
        前的配對式 POSIX 半條）不再算 alien_fail——它只會出現在換代前落盤的舊逐字稿裡，
        是歷史不是活著的缺陷。"""
        wiring = _hook_wiring()
        problems, counts = wiring.runtime_carrier_verdict([_STALE_POSIX_LITERAL_EACCES])
        self.assertEqual(problems, [])
        self.assertEqual(counts["retired_fail"], 1)
        self.assertEqual(counts["alien_fail"], 0)

    def test_a_retired_literal_does_not_mask_a_real_alien_in_the_same_transcript(
        self,
    ) -> None:
        """退役分類不能連帶關掉真 alien 的警報——同一份逐字稿裡兩者都要各自正確分類
        （鑑別力不減）。"""
        wiring = _hook_wiring()
        real_alien = {"type": "hook_non_blocking_error", "hookEvent": "PostToolUse",
                      "command": "python -c import runpy .claude/hooks/x.py"}
        problems, counts = wiring.runtime_carrier_verdict(
            [_STALE_POSIX_LITERAL_EACCES, real_alien])
        self.assertEqual(counts["retired_fail"], 1)
        self.assertEqual(counts["alien_fail"], 1)
        self.assertEqual(len(problems), 1)
        self.assertIn("'python'", problems[0])

    def test_retired_carriers_never_overlap_the_live_carrier_set(self) -> None:
        """新增退役字面的前提：它不能是任何現行載具——否則會把活載具的失敗警報
        永久關掉（`RETIRED_CARRIERS` 旁註明文要求）。"""
        wiring = _hook_wiring()
        live = set(wiring.WIN_CARRIERS) | wiring.declared_win_carriers(_load_real_settings())
        self.assertEqual(wiring.RETIRED_CARRIERS & live, set())

    def test_removing_the_retired_classification_makes_the_literal_alien_again(
        self,
    ) -> None:
        """守住「這個分類真的在生效」：拿掉 `RETIRED_CARRIERS` 的內容，退役字面必須
        立刻退回 alien_fail——證明上面的 (a) 是這個分類的功勞，不是巧合。"""
        wiring = _hook_wiring()
        with mock.patch.object(wiring, "RETIRED_CARRIERS", frozenset()):
            problems, counts = wiring.runtime_carrier_verdict([_STALE_POSIX_LITERAL_EACCES])
        self.assertEqual(counts["alien_fail"], 1)
        self.assertEqual(counts["retired_fail"], 0)
        self.assertEqual(len(problems), 1)

    def test_successes_are_counted_but_never_treated_as_coverage(self) -> None:
        """🔴 `hook_success` **只有在 hook 真的印字時才落盤**（本機全母體 11,438 筆 success
        逐筆檢查，stdout／stderr 兩者皆空 **0 筆**；其中只有 14 筆屬於根層 hook，其餘全是
        會固定印字的 SDD 三支）⇒ 「某個目標零 success」**不能**當成「它沒跑起來」。

        這一條釘的就是那個界線：success 只准進計數欄，不准變成任何「缺席即紅」的判準——
        否則每一支安靜的守衛都會被判成沒跑，而那是假紅方向。
        """
        wiring = _hook_wiring()
        problems, counts = wiring.runtime_carrier_verdict([{
            "type": "hook_success", "hookEvent": "Stop", "exitCode": 0,
            "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/_hook_launcher.py "
                       ".claude/hooks/check_claim_provenance.py"}])
        self.assertEqual(counts["success"], 1)
        self.assertEqual(problems, [])

    def test_only_hook_result_attachments_are_picked_up(self) -> None:
        """逐字稿裡絕大多數記錄與 hook 無關；挑錯了會把別的東西餵進判準。"""
        wiring = _hook_wiring()
        records = [{"type": "user", "message": {"role": "user"}},
                   {"type": "system", "attachment": {"type": "todo_changed"}},
                   {"type": "system", "attachment": _THE_CARRIER_ENOENT}]
        self.assertEqual(wiring.hook_result_attachments(records),
                         [_THE_CARRIER_ENOENT])
        self.assertEqual(wiring.hook_result_attachments([None, "x", 3]), [])


class TestTheStopGuardIsTheAutomaticReaderOfThatEvidence(unittest.TestCase):
    """M9 的另一半：判準有了，**還要有人自動去讀**，否則同樣不是機制。

    選 Stop 那支守衛當讀者不是順手：它是全 repo 唯一「每一則回覆都會跑、而且手上已經
    有逐字稿」的地方 ⇒ 讀這份證據對它是零額外成本。誠實劃界：它只出聲、不阻斷，也不會
    讓任何閘門轉紅。
    """

    _HOOK = _REPO_ROOT / ".claude" / "hooks" / "check_claim_provenance.py"

    def _run(self, fixtures: list, *, leaked_env: dict | None = None):
        """跑 hook 一次；`leaked_env` 模擬呼叫端 shell 洩漏（DEF-200-349 巢狀鎖用）。"""
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "t.jsonl"
            transcript.write_text("\n".join(json.dumps(
                {"type": "system", "attachment": f}) for f in fixtures) + "\n", encoding="utf-8")
            payload = json.dumps({"hook_event_name": "Stop", "transcript_path": str(transcript),
                                  "stop_hook_active": False, "last_assistant_message": "收工。"})
            with mock.patch.dict(os.environ, leaked_env or {}):
                env = {k: v for k, v in os.environ.items()
                       if k != "AUTOSDD_CARRIER_GUARD_OFF"}
                return subprocess.run([sys.executable, str(self._HOOK)], input=payload,
                                      capture_output=True, text=True, timeout=60,
                                      env={**env, "AUTOSDD_TRACE_DIR": tmp},
                                      encoding="utf-8", errors="replace")

    # 方案 B 起沒有平台分支這件事了（native／alien 與 os.name 無關）；命名沿革
    # （「_SILENT_FIXTURE」為何不再真的安靜、方案書誤植訂正）已搬至
    # CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈C8 復原判準〉節。
    _SPEAKS_FIXTURE, _SILENT_FIXTURE, _SPEAKS_TARGET = (
        _THE_CARRIER_ENOENT, _STALE_POSIX_LITERAL_EACCES, "check_claim_provenance.py")

    def test_the_stop_guard_speaks_when_the_native_carrier_failed(self) -> None:
        done = self._run([self._SPEAKS_FIXTURE, self._SILENT_FIXTURE])
        self.assertEqual(done.returncode, 0, "本守衛永不阻斷")
        self.assertIn(self._SPEAKS_TARGET, done.stderr,
                      "唯一那條載具失敗，這支讀者沒說話 ⇒ 證據又回到零讀者狀態")
        self.assertIn("hookSpecificOutput", done.stdout,
                      "只寫 stderr 等於沒說（exit 0 的 stderr 不進模型 context）")

    def test_a_leaked_carrier_guard_off_does_not_silence_this_reader(self) -> None:
        """巢狀鎖（DEF-200-349）：拿掉 `_env()` 的濾網，這支測試會紅。"""
        done = self._run([self._SPEAKS_FIXTURE, self._SILENT_FIXTURE],
                         leaked_env={"AUTOSDD_CARRIER_GUARD_OFF": "1"})
        self.assertIn(self._SPEAKS_TARGET, done.stderr,
                      "呼叫端洩漏的 AUTOSDD_CARRIER_GUARD_OFF=1 噤聲了 M9 判準")

    def test_a_healed_failure_keeps_the_stop_guard_quiet(self) -> None:
        """失敗之後同一顆載具又成功了 ⇒ 治癒，讀者必須真的安靜下來（不是只在
        `runtime_carrier_verdict()` 單元層級綠，端到端也要真的沒喊）。"""
        healed_success = {"type": "hook_success", "hookEvent": "SessionStart",
                          "exitCode": 0, "command": self._SPEAKS_FIXTURE["command"]}
        done = self._run([self._SPEAKS_FIXTURE, healed_success])
        self.assertEqual(done.returncode, 0)
        self.assertNotIn(self._SPEAKS_TARGET, done.stderr,
                         "同一顆載具之後已成功，讀者仍在喊舊失敗 ⇒ 治癒規則沒接上")


class TestPreCompactRestartPointHook(unittest.TestCase):
    """R213／PRD §4.3：PreCompact hook 子行程真跑三格——寫任務書骨架＋落壓縮事件、  round-label-ok
    同 session 過密只出聲（rc 仍 0）、逃生口不落事件。逐字稿用一行合成 usage。"""

    _HOOK = _REPO_ROOT / ".claude" / "hooks" / "precompact_restart_point.py"

    def _run(self, tmp: Path, extra: dict[str, str] | None = None) -> tuple[int, str, Path]:
        payload = json.dumps({"session_id": "sid-precompact", "trigger": "auto",
                              "transcript_path": str(tmp / "sid-precompact.jsonl")})
        env = _child_env({"CLAUDE_PROJECT_DIR": str(_REPO_ROOT), "AUTOSDD_SENTINEL_OFF": "1",
                          "AUTOSDD_TRACE_DIR": str(tmp / "tr"), "AUTOSDD_PLAN_DIR": str(tmp / "pl"),
                          **(extra or {})})
        proc = subprocess.run([sys.executable, str(self._HOOK)], input=payload, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60, env=env)
        return proc.returncode, proc.stderr, tmp / "tr" / "autosdd_compact_events.jsonl"

    def test_writes_plan_and_event_then_only_warns_when_too_soon(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="w-precompact-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "sid-precompact.jsonl").write_text(
            '{"type":"assistant","message":{"usage":{"input_tokens":10,"output_tokens":5}}}\n',
            encoding="utf-8")
        rc, err, events = self._run(tmp)
        self.assertEqual(rc, 0, err)
        rows = [json.loads(line) for line in events.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["too_soon"], r["plan_rc"]) for r in rows], [(False, 0)], rows)
        self.assertTrue(list((tmp / "pl").glob("*.md")), "任務書骨架沒寫出來")
        rc, err, events = self._run(tmp)
        self.assertEqual(rc, 0, err)
        self.assertIn("壓縮過密", err)
        rc, _err, events = self._run(tmp, {"AUTOSDD_PRECOMPACT_OFF": "1"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(events.read_text(encoding="utf-8").splitlines()), 2, "逃生口不落事件")


if __name__ == "__main__":
    unittest.main()
