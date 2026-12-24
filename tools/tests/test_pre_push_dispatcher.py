#!/usr/bin/env python3
"""tools/git-hooks/pre-push dispatcher 的功能性回歸鎖（R10 QA-1 / DEF-101-126）。

WHY（Rule 9 — 測試鎖的是意圖，不只是行為）：分流邏輯一旦被重構改壞，症狀全都是
「push 照樣全綠放行」、沒有任何紅燈，正是最危險的無聲復發；立案沿革（R9 P1／R10 ARCH-1
兩道防線先前零自動化測試）全文搬至
CrossPlatform_R151_Guard_Prose_Migration.md〈test_pre_push_dispatcher.py 模組 docstring〉節。
本檔以 tmp fake repo「真跑」dispatcher（非 mock），逐情境鎖住：
  1. 純根層變更 → 只跑 root-infra leg（R9 P1 的存在理由）
  2. 僅 AutoClaude/ 變更 → 只分流 AutoClaude 子 hook（不多跑）
  3. 空 stdin → fail-safe 全部 leg 都跑（寧可多跑不可漏跑）
  4. 根層消費檔變更 → 補跑 AISDLC_SDD/scripts/tests 回歸鎖（R10 ARCH-1）
  5. 刪除遠端分支（local_sha 全零）→ 明確跳過、不觸發 fail-safe
  6. 子 hook 缺失 → fail-loud rc=1（hooks 體系損壞不得靜默放行）
  7. 整合層閘門本體變更 → 實跑 tools/integration_gate.sh --skip-full（R67-C18：該閘門
     在整個自動化層零呼叫端，唯二執行者是已停擺的兩支 compat-CI ⇒ 實質已死）
  8. 整合閘門實跑失敗 → rc=1 擋 push（接線不等於閘門：rc 沒接上就只是裝飾）
  9. 整合閘門檔缺失 → fail-loud rc=1（閘門蒸發不得以全綠偽裝正常）

執行：python -m unittest discover -s tools/tests -p test_pre_push_dispatcher.py -v
（亦由 tools/run_root_unittests.py discover 納入 pre-push root-infra leg 與
root-infra-ci / windows-compat-ci / macos-compat-ci 對應 step）
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from _temp_scope import drop_tree, tempfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
DISPATCHER = REPO_ROOT / "tools" / "git-hooks" / "pre-push"
ZERO_SHA = "0000000000000000000000000000000000000000"

# 🔴 R80 S5-03：本檔原本自帶一份 `_usable_bash()`，理由欄寫的是「獨立重寫回歸鎖，
# 其獨立性本身就是鑑別力來源」。實測推翻了那個理由——本檔、
# `test_git_hooks_install_common.py`、`test_windows_forbidden_filename_parity.py`
# 三份在**剝除 docstring 後的 AST 逐字相同**（正規化雜湊皆 `9797b0251822`，量法見
# `docs/06_quality/CrossPlatform_R80_Subtraction_Evidence.md`）。逐字相同的複本共享
# 100% 盲點 ⇒ 沒有任何一份會在另一份漏掉時轉紅，「獨立重寫」這條理由對它們不成立
# （那條慣例的正當射程見同一份證據檔的 S5-04 節：它守的是「跨語言／跨子專案邊界的
# 真獨立實作」，不是純函式的複製貼上）。三份收斂為 `_platform_helpers` 的既有 SSOT，
# 該 SSOT 的候選蒐集是三份複本的**嚴格超集**（多含 POSIX 佈局子路徑）。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bounded_wait import run_bounded  # noqa: E402
from _platform_helpers import usable_bash_for_fixture  # noqa: E402

# DEF-200-324：`_pg_dist_args()` 判準鎖（TestIntegrationGateCorePgDistArgs）需要真的
# import 本檔（非文字判準）——手法同 test_find_git_bash_parity.py:57/65。
sys.path.insert(0, str(REPO_ROOT / "tools"))
import integration_gate_core  # noqa: E402

_IGC_PATH = REPO_ROOT / "tools" / "integration_gate_core.py"

# CI 對應替身（OI-20261210-019）：合成樹沒有 autopilot 套件，`tools/autopilot.py` 以此替身回應。
# FAKE_LEGS＝直接回的 LEGS 字串（預設空＝只剩前綴下限）；"error"＝回報 error；"REAL"＝委派真 cimap
# 對合成樹內的 workflow 檔判定（AT-CI-10-7 的端到端形態）。
_FAKE_AUTOPILOT = """\
import os
import sys
from pathlib import Path

cmd = sys.argv[1] if len(sys.argv) > 1 else ""
marker_dir = Path(os.environ["FAKE_MARKER_DIR"])
if cmd == "ratchet":
    raise SystemExit(0)
if cmd == "leg-run":
    (marker_dir / "MARKER_AC_SMOKE").write_text(sys.argv[2], encoding="utf-8")
    raise SystemExit(0)
if cmd == "legs":
    mode = os.environ.get("FAKE_LEGS", "")
    if mode == "REAL":
        sys.path.insert(0, os.environ["REAL_TOOLS_DIR"])
        from lib.autopilot import cimap
        raise SystemExit(cimap.legs_cli(Path.cwd(), "-"))
    sys.stdin.read()
    if mode == "error":
        print("LEGS=\\nUNCOVERED=\\nLEGS_VERDICT=error")
        raise SystemExit(2)
    print("LEGS=" + mode)
    print("UNCOVERED=" + os.environ.get("FAKE_UNCOVERED", ""))
    print("LEGS_VERDICT=ok")
    raise SystemExit(0)
raise SystemExit(9)
"""


_BASH = usable_bash_for_fixture()


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def _bash_marker_stub(marker: Path) -> str:
    """子 hook stub：留下 marker 檔證明真的被執行到（比照 SIGPIPE 測試手法）。"""
    return f'#!/usr/bin/env bash\n: > "{marker.as_posix()}"\nexit 0\n'


def _autoclaude_leg_stub(marker: Path) -> str:
    """AutoClaude 子 hook 專屬 stub（DEF-200-293：census 通道吃真實 stdout，
    不可為空，故不與 `_bash_marker_stub()` 共用）。"""
    return (
        f'#!/usr/bin/env bash\n: > "{marker.as_posix()}"\n'
        'echo "AC_LEG_STUB_OUTPUT_7f3c"\nexit 0\n'
    )


def _census_stub(marker: Path) -> str:
    """`local_ci_gate.py --census-only <path>` fake-repo 替身：只驗餵了檔案路徑
    （DEF-200-293），argv 形狀錯→rc 7、stdin 形態→rc 8、bytes 數寫進 marker
    （>0→rc 0，0→rc 6）。"""
    return (
        "import sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        'if len(argv) != 2 or argv[0] != "--census-only":\n'
        "    raise SystemExit(7)\n"
        'if argv[1] == "-":\n'
        "    raise SystemExit(8)\n"
        "data = Path(argv[1]).read_bytes()\n"
        f'Path("{marker.as_posix()}").write_text(str(len(data)), encoding="utf-8")\n'
        "raise SystemExit(0 if data else 6)\n"
    )


def _py_marker_stub(marker: Path) -> str:
    """python stub：寫 marker 後 exit 0（供 run_root_unittests 替身用）。"""
    return (
        "from pathlib import Path\n"
        f'Path("{marker.as_posix()}").write_text("ran", encoding="utf-8")\n'
        "raise SystemExit(0)\n"
    )


@unittest.skipIf(_BASH is None, "pre-push dispatcher 為 bash 腳本，需可用 bash（非 WSL 佔位）")
class TestPrePushDispatcher(unittest.TestCase):
    """在 tmp fake repo 內真跑本 repo 的 pre-push dispatcher，鎖住分流語意。"""

    def setUp(self) -> None:
        self.assertTrue(DISPATCHER.is_file(), f"dispatcher 不存在：{DISPATCHER}")

        self.tmp = Path(tempfile.mkdtemp(prefix="pp_dispatcher_"))
        self.addCleanup(drop_tree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        init = _git("init", "-q", cwd=self.repo)
        self.assertEqual(init.returncode, 0, init.stderr)

        # 隔離本機組態：中和全域 hooks（fixture commit 不得誤觸本機真 hook）與
        # gpg 簽章（無 key 的環境 commit 會炸）。
        no_hooks = self.tmp / "no-hooks"
        no_hooks.mkdir()
        for key, value in (
            ("user.email", "test@example.com"),
            ("user.name", "Test"),
            ("commit.gpgsign", "false"),
            ("core.hooksPath", str(no_hooks)),
        ):
            cfg = _git("config", key, value, cwd=self.repo)
            self.assertEqual(cfg.returncode, 0, cfg.stderr)

        # 受測物：本 repo 的「真」dispatcher copy 進 fake repo 對應位置。
        # dispatcher 以 `git rev-parse --show-toplevel` 定位樹根 → 必須於
        # fake repo cwd 執行，才會對 fake 樹分流，而非真 repo 的樹。
        hooks_dir = self.repo / "tools" / "git-hooks"
        hooks_dir.mkdir(parents=True)
        shutil.copy(DISPATCHER, hooks_dir / "pre-push")
        os.chmod(hooks_dir / "pre-push", 0o755)

        # R43 Scan-B（DEF-101-353）：dispatcher 現以 `. "$TOPLEVEL/tools/lib/
        # windowsapps_guard.sh"` 載入共用 guard，fake repo 樹需同步備有此檔，
        # 否則 source 失敗、guard 函式未定義，兩處 leg 判斷會誤判「找不到 python」。
        guard_lib_dir = self.repo / "tools" / "lib"
        guard_lib_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(
            REPO_ROOT / "tools" / "lib" / "windowsapps_guard.sh",
            guard_lib_dir / "windowsapps_guard.sh",
        )

        # marker 檔（tmp 層、repo 外）：各 leg 真的執行到的鐵證。
        self.marker_autoclaude = self.tmp / "MARKER_AUTOCLAUDE_SUBHOOK"
        self.marker_sdd = self.tmp / "MARKER_SDD_SUBHOOK"
        self.marker_rootinfra = self.tmp / "MARKER_ROOTINFRA_UNITTESTS"
        # R69：root-infra 快層（八支跨專案守門工具）的執行鐵證，與慢層
        # （run_root_unittests／py_compile）分開量測——快慢分層的整個意義就在
        # 「同一次 push 裡兩層可以有不同答案」，用同一個 marker 量不出來。
        self.marker_rootinfra_guards = self.tmp / "MARKER_ROOTINFRA_GUARDS"
        self.marker_integration_gate = self.tmp / "MARKER_INTEGRATION_GATE"
        # CI 對應（OI-20261210-019）：新增兩 leg 的執行鐵證
        self.marker_shellcheck = self.tmp / "MARKER_SHELLCHECK"
        self.marker_ac_smoke = self.tmp / "MARKER_AC_SMOKE"
        # DEF-200-293：census 收到「有內容的檔案路徑」的鐵證（bytes 數，供斷言 > 0）。
        self.marker_census_bytes = self.tmp / "MARKER_CENSUS_BYTES"

        # 兩個子 hook stub；AutoClaude 子 hook 用專屬 stub（見 _autoclaude_leg_stub）。
        self._write(
            "AutoClaude/tools/git-hooks/pre-push", _autoclaude_leg_stub(self.marker_autoclaude)
        )
        os.chmod(self.repo / "AutoClaude" / "tools" / "git-hooks" / "pre-push", 0o755)
        self._write("AISDLC_SDD/.githooks/pre-push", _bash_marker_stub(self.marker_sdd))
        os.chmod(self.repo / "AISDLC_SDD" / ".githooks" / "pre-push", 0o755)
        # census 消費端替身：真檔缺席時 dispatcher 會跳過 census，fake repo 須備有它。
        self._write("AutoClaude/tools/local_ci_gate.py", _census_stub(self.marker_census_bytes))

        # 最小 root-infra 面：py_compile 目標（tools/ + .claude/hooks/，驗 R10
        # 範圍擴充不炸）、run_root_unittests 替身（寫 marker）、七支守門 stub
        # （R13 增 check_pytest_baseline_sites；R55 增 check_gha_action_versions；
        # R60 增 archive_defect_log --check，隨 pre-push leg ③ 清單同步）。
        self._write("tools/ok.py", "OK = True\n")
        self._write("tools/run_root_unittests.py", _py_marker_stub(self.marker_rootinfra))
        # check_script_parity 這支刻意改寫 marker（其餘維持純 SystemExit(0)）：
        # 迴圈是「逐支跑完累積」，第一支就寫 marker 即足以證明整個快層有被進入。
        self._write(
            "tools/check_script_parity.py",
            "from pathlib import Path\n"
            f'Path("{self.marker_rootinfra_guards.as_posix()}").write_text("ran", encoding="utf-8")\n',
        )
        for guard in (
            "check_ntfs_paths",
            "check_defect_log_crossref",
            "check_wrapper_thinness",
            "check_pytest_baseline_sites",
            "check_gha_action_versions", "check_handoff_carriers",
        ):
            self._write(f"tools/{guard}.py", "raise SystemExit(0)\n")
        # R60：leg ③ 守門項可帶子指令（`archive_defect_log.py --check`，靠不加引號分詞）。
        # 本 stub 刻意檢查 argv：少了 `--check` 即非零，使本測試成為分詞機制的端到端驗證。
        self._write(
            "tools/archive_defect_log.py",
            "import sys\n"
            'raise SystemExit(0 if "--check" in sys.argv else 3)\n',
        )
        # R60 round 3：leg ③ 第 8 支＝`sync_onboarding_baselines.py --check-snapshot`
        # （ONBOARDING §7 表② 指紋觸發器，DEF-101-563）。同上檢查 argv，子指令與前一支不同。
        self._write(
            "tools/sync_onboarding_baselines.py",
            "import sys\n"
            'raise SystemExit(0 if "--check-snapshot" in sys.argv else 4)\n',
        )
        # leg ③ 第 11 支＝`refresh_nightly_anchor.py --check-head`（ONBOARDING 表③ nightly 錨的
        # HEAD 判準，離線）。同上以 argv 檢查當 stub，讓「子指令被吃掉」不可能靜默通過。
        self._write(
            "tools/refresh_nightly_anchor.py",
            "import sys\n"
            'raise SystemExit(0 if "--check-head" in sys.argv else 6)\n',
        )
        # R79：leg ③ 第 9 支＝`_script_scan_surface.py --list --suffix .ps1
        # --with-latest --check-floors`（`.ps1` 掃描面 SSOT 的 per-tree 檔數下限，
        # 對齊 root-infra-ci.yml 第 2 道——該道自 R79 起改向本 SSOT 取掃描面）。
        # 同上以 argv 檢查當 stub，且這一支帶**四個**旗標：前兩支各只帶一個子指令，
        # 證明不了「多旗標項目的分詞」，而那正是把長指令塞進迴圈時最容易壞掉的地方。
        self._write(
            "tools/_script_scan_surface.py",
            "import sys\n"
            'need = {"--list", "--suffix", ".ps1", "--with-latest", "--check-floors"}\n'
            "raise SystemExit(0 if need <= set(sys.argv) else 5)\n",
        )
        self._write(".claude/hooks/trivial_hook.py", "OK = True\n")

        # R67-C18：整合閘門 leg 受測面。薄殼委派由 test_find_git_bash_parity.py 的
        # TestIntegrationGateShellDelegation 實跑覆蓋；本檔只驗 dispatcher 有沒有在對的
        # push 範圍叫起它（marker stub），`--skip-full` 透傳以 argv 檢查（同 leg ③ 手法）。
        self._write(
            "tools/integration_gate.sh",
            "#!/usr/bin/env bash\n"
            'case " $* " in *" --skip-full "*) ;; *) exit 9 ;; esac\n'
            f': > "{self.marker_integration_gate.as_posix()}"\n'
            "exit 0\n",
        )
        os.chmod(self.repo / "tools" / "integration_gate.sh", 0o755)
        self._write("tools/integration_gate_core.py", "OK = True\n")

        # CI 對應替身（OI-20261210-019）：autopilot.py 依 FAKE_LEGS 回 legs；預設空＝前綴下限。
        self._write("tools/autopilot.py", _FAKE_AUTOPILOT)
        self._write("tools/run_shellcheck.py", _py_marker_stub(self.marker_shellcheck))

        self._write("docs/x.md", "# base\n")

        self.base_sha = self._commit_all("base")

    # ------------------------------------------------------------------ helpers

    def _write(self, relpath: str, content: str) -> Path:
        """寫 UTF-8 + LF（bash stub 若被翻成 CRLF，\\r 會混進 marker 檔名）。"""
        p = self.repo / relpath
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="\n")
        return p

    def _commit_all(self, msg: str) -> str:
        add = _git("add", "-A", cwd=self.repo)
        self.assertEqual(add.returncode, 0, add.stderr)
        commit = _git("commit", "-q", "-m", msg, cwd=self.repo)
        self.assertEqual(commit.returncode, 0, commit.stderr)
        head = _git("rev-parse", "HEAD", cwd=self.repo)
        self.assertEqual(head.returncode, 0, head.stderr)
        return head.stdout.strip()

    def _python_dir(self) -> str:
        """回傳含 `python` 可執行檔的目錄（dispatcher 以 `command -v python` 探測）。

        venv 內天然有 python(.exe)；系統直譯器只有 python3 別名時（ubuntu CI
        常見）以 symlink shim 補上，symlink 建不了再退回複製。
        """
        exe_dir = Path(sys.executable).parent
        name = "python.exe" if os.name == "nt" else "python"
        if (exe_dir / name).exists():
            return str(exe_dir)
        shim = self.tmp / "pyshim"
        shim.mkdir(exist_ok=True)
        link = shim / "python"
        if not link.exists():
            try:
                link.symlink_to(Path(sys.executable))
            except OSError:
                shutil.copy2(sys.executable, link)
        return str(shim)

    def _run_dispatcher(
        self, stdin_text: str, extra_env: dict[str, str] | None = None
    ) -> tuple[int, str, str]:
        """於 fake repo cwd 以探測到的 bash 真跑 dispatcher，回傳 (rc, stdout, stderr)。

        `extra_env`（多 CPU 平衡負載第二十二輪新增）：測試並行段的逃生口
        `AUTOSDD_PREPUSH_SERIAL_LEGS` 等場景專屬覆寫，預設 None 不影響既有呼叫點。
        """
        env = dict(os.environ)
        # 外層若帶跳過旗標（如開發者 shell 殘留），dispatcher 會直接 exit 0，全部斷言失真。
        env.pop("AUTOCLAUDE_SKIP_HOOKS", None)
        # 外層若帶此縮限旗標，AutoClaude leg 會跳過 census，census 斷言全數失真。
        env.pop("AUTOCLAUDE_PUSH_PYTEST_ARGS", None)
        # DEF-200-315（2026-09-19）：dispatcher 改優先釘死 fake repo 根層 .venv，
        # 但本 fixture 是沙盒（`self.repo` 天生沒有真 .venv，python 只經下方
        # `_python_dir()` PATH shim 供應）——與 `AISDLC_SDD/scripts/tests/
        # test_ci_gate_version_resolution.py` 的處置同理，補人為逃生口而非造假
        # `.venv`（本測試鎖的是分流路由邏輯，不是直譯器挑選邏輯本身，後者已由
        # `test_windowsapps_guard_bash_parity.py` 的行為測試覆蓋）。
        env["AUTOSDD_ALLOW_PATH_PYTHON"] = "1"
        env.pop("FAKE_LEGS", None)
        env.pop("FAKE_UNCOVERED", None)
        env["FAKE_MARKER_DIR"] = str(self.tmp)
        env["REAL_TOOLS_DIR"] = str(REPO_ROOT / "tools")
        # production 下 git 會幫 hook 把自家 usr/bin（GNU find/sed/sort/grep）prepend
        # 進 PATH；直接 spawn bash.exe 時 Windows 會把 find/sort 解析到 System32 版、
        # sed/grep 直接缺席（本機實測）→ 比照 git 行為 prepend bash 所在目錄。
        # 另 prepend 當前直譯器目錄：dispatcher 內 `command -v python` 必須解析到
        # 「正在跑本測試的直譯器」（消費檔 leg 的 pytest 住在它的環境裡）。
        env["PATH"] = os.pathsep.join(
            [self._python_dir(), str(Path(_BASH).parent), env.get("PATH", "")]
        )
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            [_BASH, "tools/git-hooks/pre-push"],
            cwd=str(self.repo),
            # bytes 餵 stdin：text 模式會把 \n 翻成 os.linesep（Windows=\r\n），
            # \r 黏進 sha 欄位 → git diff 失敗 → 誤觸 fail-safe，測試全面失真。
            input=stdin_text.encode("utf-8"),
            capture_output=True,
            env=env,
            timeout=300,
        )
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", errors="replace"),
            proc.stderr.decode("utf-8", errors="replace"),
        )

    @staticmethod
    def _push_line(local_sha: str, remote_sha: str) -> str:
        """組一行 git 餵給 pre-push 的 stdin：<local_ref> <local_sha> <remote_ref> <remote_sha>。"""
        return f"refs/heads/main {local_sha} refs/heads/main {remote_sha}\n"

    # ------------------------------------------------------------------- tests

    def test_root_only_change_triggers_rootinfra_leg_only(self) -> None:
        """情境 1：純根層變更（docs/）→ root-infra leg 必跑、兩子 hook 必不跑。

        WHY：R9 P1 的核心承諾——純根層 push 不再零閘門。此分支被改壞的症狀
        是 push 照樣全綠放行、無任何紅燈，唯一防線就是本測試。
        """
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("root only change")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("push 範圍含根層檔", out)
        self.assertTrue(
            self.marker_rootinfra.exists(),
            "root-infra leg 未執行（run_root_unittests 替身 marker 不存在）——"
            "純根層 push 再次零閘門（R9 P1 回歸）",
        )
        self.assertFalse(self.marker_autoclaude.exists(), "純根層變更不應觸發 AutoClaude 子 hook")
        self.assertFalse(self.marker_sdd.exists(), "純根層變更不應觸發 AISDLC_SDD 子 hook")
        self.assertFalse(
            self.marker_integration_gate.exists(),
            "docs/ 未動到整合閘門本體，不應付整合閘門的執行成本（R67-C18 路徑範圍觸發）",
        )

    def test_autoclaude_only_change_routes_to_autoclaude_only(self) -> None:
        """情境 2：僅 AutoClaude/ 變更 → 只分流 AutoClaude 子 hook，root-infra 不多跑。

        WHY：分流的「不多跑」面向——root-infra leg 誤觸發會讓每次子專案 push
        都付整套根層閘門成本，開發者遲早用 --no-verify 繞過，防線形同虛設。
        """
        self._write("AutoClaude/x.txt", "x\n")
        sha = self._commit_all("autoclaude only change")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("push 範圍含 AutoClaude/", out)
        self.assertTrue(
            self.marker_autoclaude.exists(),
            "AutoClaude 子 hook 未被執行——分流靜默漏跑",
        )
        self.assertFalse(self.marker_sdd.exists(), "未涉 AISDLC_SDD/ 不應觸發 SDD 子 hook")
        self.assertFalse(
            self.marker_rootinfra.exists(),
            "未涉根層檔不應觸發 root-infra **慢層**（py_compile + run_root_unittests，"
            "同機實測 111.89s）——那正是「pre-push 變慢到沒人用」的路",
        )
        self.assertFalse(
            self.marker_integration_gate.exists(),
            "僅 AutoClaude/ 變更不應觸發整合閘門 leg——那正是「pre-push 變慢到沒人用」的路",
        )
        self.assertNotIn("push 範圍含根層檔", out)

    def test_subproject_only_change_still_runs_root_guard_fast_tier(self) -> None:
        """情境 2b（R69；R68-63/65 未修）：純子專案 push 也必須跑 root-infra **快層**。

        WHY 沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_subproject_only_change_still_runs_root_guard_fast_tier〉節。
        """
        self._write("AutoClaude/x.txt", "x\n")
        sha = self._commit_all("autoclaude only change")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(
            self.marker_rootinfra_guards.exists(),
            "純子專案 push 未跑 root-infra 快層守門——跨專案守門靜默漏跑"
            f"（R68-63/65 的缺口）：\nstdout={out}\nstderr={err}",
        )
        self.assertFalse(
            self.marker_rootinfra.exists(),
            "快層不得順手把慢層（run_root_unittests，111.89s）一起拖進來——"
            "那會讓每次子專案 push 都變慢，開發者改用 --no-verify 繞過即全線蒸發",
        )

    def test_root_guard_fast_tier_failure_blocks_push(self) -> None:
        """快層守門失敗必須擋 push（rc=1）——只跑不看 rc 等於沒跑。

        🔴 壞掉的守門先獨立 commit 並當作**比較基準**，讓被 push 的 diff 只含
        AutoClaude/：否則 `tools/` 本身就是根層變更、會把慢層一起叫起來，本測試
        就變成在驗舊路徑（實測確認過這個假綠：直接改 tools/ 再 push 時 rc=1 是
        慢層給的，與快層是否接線無關）。
        """
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(1)\n")
        broken_base = self._commit_all("break a root guard (not part of pushed diff)")
        self._write("AutoClaude/x.txt", "x\n")
        sha = self._commit_all("autoclaude change with failing root guard")
        rc, out, err = self._run_dispatcher(self._push_line(sha, broken_base))
        self.assertEqual(rc, 1, f"快層守門失敗必須阻擋 push：\nstdout={out}\nstderr={err}")
        self.assertIn("check_ntfs_paths.py 失敗", out + err)

    def test_syntax_error_under_tools_fails_the_rootinfra_leg(self) -> None:
        """DEF-200-274 第九輪 D7（`PrePushCompileallCatchesSyntaxErrorTest`）：
        leg① 由 `find -exec py_compile` 改 `compileall -j0` 後，語法錯誤情境的
        偵測能力不得倒退——既有 fake-repo 測試只覆蓋合法檔案（`tools/ok.py`），
        沒有一支驗證語法錯誤真的會被抓到。刻意寫進**既有** `TestPrePushDispatcher`
        （而非另開子類別繼承）：子類別會連同繼承 13 支既有 `test_*` 方法一起
        重跑，徒增執行時間與 MIN_TESTS 計數，對本測試意圖毫無貢獻。
        """
        self._write("tools/bad_syntax.py", "def f(:\n")
        # 快層先行後 ruff 會先抓到語法錯誤並短路，py_compile 永遠輪不到；本測試要鎖的是
        # 「compileall 本身偵測不倒退」，故讓 ruff 排除該檔（只剩 compileall 看得到）。
        self._write("tools/ruff.toml", 'extend-exclude = ["bad_syntax.py"]\n')
        sha = self._commit_all("introduce a syntax error under tools/")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(
            rc, 1,
            f"tools/ 下的語法錯誤必須擋下 push（compileall -j0 取代 py_compile 後"
            f"偵測能力不得倒退）：\nstdout={out}\nstderr={err}",
        )
        self.assertIn("root-infra：根層 Python py_compile 失敗", out + err)

    def test_empty_stdin_failsafe_runs_all_legs(self) -> None:
        """情境 3：空 stdin → fail-safe 全部 leg 都跑（寧可多跑不可漏跑）。

        WHY 沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_empty_stdin_failsafe_runs_all_legs〉節。
        """
        rc, out, err = self._run_dispatcher("")
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("fail-safe", out)
        self.assertTrue(self.marker_autoclaude.exists(), "fail-safe 應執行 AutoClaude 子 hook")
        self.assertTrue(self.marker_sdd.exists(), "fail-safe 應執行 AISDLC_SDD 子 hook")
        self.assertTrue(self.marker_rootinfra.exists(), "fail-safe 應執行 root-infra leg")
        self.assertTrue(
            self.marker_integration_gate.exists(),
            "fail-safe 應執行整合閘門 leg——無法判定範圍時該 push 可能正好動到閘門本體，"
            "「寧可多跑不可漏跑」對這一 leg 同樣適用（R67-C18）",
        )

    # ------------------------------- CI 對應（OI-20261210-019；TCS §10 AT-CI-10-7／11-1）

    def _seed_real_workflows(self) -> None:
        """把本 repo 真的 workflow 檔放進合成樹並設為新基準（REAL 模式讓真 cimap 判定）。"""
        real_wf = REPO_ROOT.joinpath(".github", "workflows")
        shutil.copytree(real_wf, self.repo.joinpath(".github", "workflows"))
        self.base_sha = self._commit_all("seed real workflows")

    def test_at_ci_10_7_tools_only_change_starts_sdd_leg_via_cimap(self) -> None:
        """只改 tools/check_ntfs_paths.py（不在 AISDLC_SDD/ 下）：前綴判準只跑 root-infra；
        CI 的 windows-smoke 會跑 ci-gate ⇒ SDD leg 必須啟動。

        WHY：2026-12-10 ba95b9fb 的 compat smoke 因 tools/ 變動而紅在雲端，本機 SDD leg 不會跑
        （手寫前綴只認 AISDLC_SDD/）。本測在合成樹以真 cimap＋真 workflow 重現該反事實。
        """
        self._seed_real_workflows()
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(0)  # changed by test\n")
        sha = self._commit_all("tools-only change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha), {"FAKE_LEGS": "REAL"}
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("CI 對應：LEGS=", out)
        self.assertIn("pp:sdd_gate", out)
        self.assertTrue(self.marker_sdd.exists(), "cimap 判 pp:sdd_gate 但 SDD leg 沒啟動")

    def test_at_ci_11_1_uncovered_units_are_said_aloud_and_do_not_change_rc(self) -> None:
        """變更集觸發 macos-compat-ci ⇒ 印「⚠ 本機未覆蓋」指名 macOS 單位，rc 不因此變。"""
        self._seed_real_workflows()
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(0)  # changed by test\n")
        sha = self._commit_all("tools-only change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha), {"FAKE_LEGS": "REAL"}
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("⚠ 本機未覆蓋：", out)
        self.assertIn("macos-compat-ci/macos-smoke", out)

    def test_cimap_legs_alone_start_a_leg_the_prefix_floor_would_not(self) -> None:
        """前綴下限之外的 leg 完全由 legs 輸出決定（docs 變更＋pp:sdd_gate ⇒ 只多跑 SDD）。"""
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha),
            {"FAKE_LEGS": "pp:sdd_gate", "FAKE_UNCOVERED": "wf/job"},
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_sdd.exists())
        self.assertFalse(self.marker_autoclaude.exists())
        self.assertIn("⚠ 本機未覆蓋：wf/job", out)

    def test_legs_error_failsafe_runs_all_four_legs(self) -> None:
        """AT-CI-10-7：legs 回 error ⇒ 四 leg 全跑並出聲（寧可多跑不可漏跑）。"""
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha), {"FAKE_LEGS": "error"}
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("fail-safe", out)
        markers = (self.marker_autoclaude, self.marker_sdd, self.marker_rootinfra)
        for m in (*markers, self.marker_integration_gate):
            self.assertTrue(m.exists(), f"fail-safe 漏跑 {m.name}")

    def test_legs_command_absent_failsafe_runs_all_four_legs(self) -> None:
        """legs 指令缺席（autopilot.py 不在）同 error：fail-safe 全跑，不得退回純前綴。"""
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        (self.repo / "tools" / "autopilot.py").unlink()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("fail-safe", out)
        self.assertTrue(self.marker_autoclaude.exists() and self.marker_sdd.exists())

    def test_shellcheck_and_autoclaude_smoke_legs_run_when_cimap_says_so(self) -> None:
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha), {"FAKE_LEGS": "pp:shellcheck,pp:autoclaude_smoke"}
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_shellcheck.exists(), "pp:shellcheck 沒有實跑")
        self.assertEqual(self.marker_ac_smoke.read_text(encoding="utf-8"), "pp:autoclaude_smoke")

    def test_autoclaude_smoke_is_skipped_when_the_full_autoclaude_leg_runs(self) -> None:
        """smoke 子集 ⊂ AutoClaude 全套：全套已跑就免重複（沒有 PYTEST_ARGS 縮限時）。"""
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha), {"FAKE_LEGS": "pp:autoclaude,pp:autoclaude_smoke"}
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_autoclaude.exists())
        self.assertFalse(self.marker_ac_smoke.exists())

    def test_failing_shellcheck_leg_blocks_push(self) -> None:
        self._write("tools/run_shellcheck.py", "raise SystemExit(1)\n")
        base = self._commit_all("break shellcheck stub (not part of pushed diff)")
        self._write("docs/x.md", "# changed\n")
        sha = self._commit_all("docs change")
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, base), {"FAKE_LEGS": "pp:shellcheck"}
        )
        self.assertEqual(rc, 1, f"stdout={out}\nstderr={err}")
        self.assertIn("shellcheck 棘輪未通過", out + err)

    def test_branch_deletion_runs_no_legs(self) -> None:
        """情境 5：刪除遠端分支（local_sha 全零）→ 所有 leg 不跑、且不落入 fail-safe。

        WHY：刪分支無東西可驗證，是「已判定的明確跳過」而非「無法判定」。
        此語意邊界被改壞的兩種方向都危險：歸成 fail-safe＝刪分支付全套閘門
        成本；parsed 判定壞掉＝正常 push 反而可能被當 0 行處理而漏跑。
        """
        rc, out, err = self._run_dispatcher(self._push_line(ZERO_SHA, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertNotIn("fail-safe", out)
        self.assertNotIn("→ 執行", out)
        self.assertFalse(self.marker_autoclaude.exists(), "刪分支不應觸發 AutoClaude 子 hook")
        self.assertFalse(self.marker_sdd.exists(), "刪分支不應觸發 AISDLC_SDD 子 hook")
        self.assertFalse(self.marker_rootinfra.exists(), "刪分支不應觸發 root-infra leg")
        self.assertFalse(
            self.marker_rootinfra_guards.exists(),
            "刪分支無東西可驗證，root-infra 快層守門亦不應觸發（R69 快慢分層不得擴散"
            "到已判定的明確跳過情境）",
        )
        self.assertFalse(
            self.marker_integration_gate.exists(), "刪分支不應觸發整合閘門 leg"
        )

    def test_missing_subhook_fails_loud(self) -> None:
        """情境 6：分流命中 AutoClaude 但子 hook 檔缺失 → rc=1 fail-loud。

        WHY：子 hook 應存在卻缺失＝hooks 體系損壞（安裝腳本壞掉／檔案被搬移）；
        若被改成「檔案不在就跳過」的軟處理，壞掉的體系會以全綠偽裝正常，
        永遠沒人發現閘門早已蒸發。
        """
        self._write("AutoClaude/y.txt", "y\n")
        sha = self._commit_all("autoclaude change with missing subhook")
        (self.repo / "AutoClaude" / "tools" / "git-hooks" / "pre-push").unlink()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"子 hook 缺失必須 rc=1 拒絕放行：\nstdout={out}\nstderr={err}")
        self.assertIn("子 hook 缺失", out + err)
        self.assertFalse(self.marker_autoclaude.exists(), "子 hook 已缺失不可能留下 marker")

    def test_integration_gate_change_runs_the_gate(self) -> None:
        """情境 7：變更整合閘門本體（tools/integration_gate_core.py）→ 實跑該閘門。

        WHY（R67-C18）沿革全文搬至 CrossPlatform_R151_Guard_Prose_Migration.md
        〈test_integration_gate_change_runs_the_gate〉節。
        """
        self._write("tools/integration_gate_core.py", "OK = True  # changed by test\n")
        sha = self._commit_all("integration gate core change")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertIn("push 涉整合層閘門本體", out)
        self.assertTrue(
            self.marker_integration_gate.exists(),
            "整合閘門未被實跑（marker 不存在）——閘門本體被改動時仍零活體驗證"
            "（R67-C18 回歸）",
        )
        self.assertFalse(self.marker_autoclaude.exists(), "未涉 AutoClaude/ 不應觸發其子 hook")

    def test_integration_gate_failure_blocks_push(self) -> None:
        """情境 8：整合閘門實跑失敗 → rc=1 擋 push。

        WHY：這一條才是「leg 是閘門」而非「leg 是裝飾」的定義。接線只保證它「被叫到」，
        rc 沒接上的症狀是閘門紅字照印、push 照樣放行——本 repo 已在 R60 對帳本保全
        稽核踩過同一形狀（「可重跑但沒有任何閘門看它的 rc」）。
        """
        self._write("tools/integration_gate.sh", "#!/usr/bin/env bash\nexit 1\n")
        os.chmod(self.repo / "tools" / "integration_gate.sh", 0o755)
        sha = self._commit_all("integration gate turns red")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(
            rc, 1, f"整合閘門失敗必須擋 push：\nstdout={out}\nstderr={err}"
        )
        self.assertIn("整合閘門未通過", out + err)

    def test_missing_integration_gate_fails_loud(self) -> None:
        """情境 9：閘門檔應存在卻缺失 → rc=1 fail-loud（同子 hook 缺失語意）。

        WHY：閘門被刪掉／搬走時若軟跳過，「閘門蒸發」會以全綠偽裝正常——正是本輪
        在治的病（整合閘門已經因為載具死亡而實質蒸發多輪沒人發現）。
        """
        self._write("tools/integration_gate_core.py", "OK = True  # changed by test\n")
        sha = self._commit_all("integration gate core change with gate removed")
        (self.repo / "tools" / "integration_gate.sh").unlink()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"閘門缺失必須 rc=1：\nstdout={out}\nstderr={err}")
        self.assertIn("整合閘門缺失", out + err)

    def test_autoclaude_leg_feeds_census_a_file_path_with_real_bytes(self) -> None:
        """DEF-200-293：census 須拿到有內容的檔案路徑（修復前 stdin 重導向被轉呼叫鏈
        吞掉，488 bytes 讀成 0，永遠擋下 push）；判準＝`_census_stub` 收到的 bytes 數
        > 0。"""
        self._write("AutoClaude/x.txt", "x\n")
        sha = self._commit_all("autoclaude change feeds census a real file path")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(
            self.marker_census_bytes.exists(),
            f"census stub（local_ci_gate.py 替身）未被呼叫到：\nstdout={out}\nstderr={err}",
        )
        n = int(self.marker_census_bytes.read_text(encoding="utf-8"))
        self.assertGreater(
            n, 0,
            "census 收到的檔案 bytes 數為 0——DEF-200-293 的病灶（stdin 重導向被"
            "轉呼叫鏈吞掉）可能已經復發",
        )

    def test_census_stub_rejects_stdin_form_directly(self) -> None:
        """反向測試（可證偽）：census stub 對 `-`（stdin 形態，修復前病灶）須自報
        rc=8，不必靠完整 fake-repo push 才查得到。"""
        proc = run_bounded(
            [
                sys.executable,
                str(self.repo / "AutoClaude" / "tools" / "local_ci_gate.py"),
                "--census-only", "-",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(
            proc.returncode, 8,
            f"census stub 對 `-` 沒有回報 rc=8：stdout={proc.stdout}\nstderr={proc.stderr}",
        )

    # ── 多 CPU 平衡負載第二十二輪（Developer B）：AutoClaude leg／SDD leg 背景並行 ──

    def _commit_autoclaude_and_sdd_change(self) -> str:
        """兩子專案同時各有一行變更、不觸及任何根層檔 → run_autoclaude=1、
        run_sdd=1、run_rootinfra=0（僅快層），三者之和＝2，恰好觸發並行段。"""
        self._write("AutoClaude/parallel_probe.txt", "x\n")
        self._write("AISDLC_SDD/parallel_probe.txt", "x\n")
        return self._commit_all("autoclaude + sdd change (no root file)")

    def test_two_legs_trigger_parallel_segment_with_headers_and_marker_line(self) -> None:
        """(a) AutoClaude leg + SDD leg 同時觸發 ⇒ 走並行段：兩份 log 各自的
        背景標頭行、`[cpu_budget] parallel legs:` 憑證行皆須出現，且兩支子 hook
        都確實被執行到（marker 存在）、rc=0。

        WHY：這是本輪最核心的承諾——序列時兩支重 leg 疊在一起付出時間，並行後
        應同時起跑。沒有本測試，「有沒有真的背景並行」只能靠人工計時分辨。
        """
        sha = self._commit_autoclaude_and_sdd_change()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_autoclaude.exists(), "並行段下 AutoClaude 子 hook 未執行")
        self.assertTrue(self.marker_sdd.exists(), "並行段下 AISDLC_SDD 子 hook 未執行")
        self.assertIn(
            "AutoClaude leg（背景並行 workers=2", out,
            f"缺 AutoClaude leg 背景標頭行：\nstdout={out}\nstderr={err}",
        )
        self.assertIn(
            "AISDLC_SDD leg（背景並行 workers=2", out,
            f"缺 AISDLC_SDD leg 背景標頭行：\nstdout={out}\nstderr={err}",
        )
        self.assertIn(
            "[cpu_budget] parallel legs: root=0 autoclaude=2 sdd=2 wall=", out,
            f"並行憑證行缺或 leg 標示不符實況（DEF-200-387）：\nstdout={out}\nstderr={err}",
        )
        # 兩份 log 的實際內容必須被回放進來，不是只印個標頭就交差。
        self.assertIn("AC_LEG_STUB_OUTPUT_7f3c", out, "AutoClaude leg log 未被回放")

    def test_one_background_leg_failure_is_named_and_blocks_push(self) -> None:
        """(b) 背景 leg 之一（AISDLC_SDD）rc≠0 ⇒ 整體 rc≠0，且該 leg 被具名點出
        （不得匿名淹沒在回放的 log 內文裡），另一支背景 leg（AutoClaude）仍如常
        回報 rc=0。"""
        self._write(
            "AISDLC_SDD/.githooks/pre-push",
            f'#!/usr/bin/env bash\n: > "{self.marker_sdd.as_posix()}"\nexit 1\n',
        )
        sha = self._commit_autoclaude_and_sdd_change()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"背景 leg 失敗必須擋 push：\nstdout={out}\nstderr={err}")
        self.assertIn(
            "❌ AISDLC_SDD leg（背景並行）失敗（rc=1）", out + err,
            f"失敗的背景 leg 未被具名點出：\nstdout={out}\nstderr={err}",
        )
        self.assertIn(
            "AutoClaude leg（背景並行 workers=2，wall", out,
            "另一支健康的背景 leg 的標頭行不應消失",
        )
        self.assertIn("rc=0）", out.split("AutoClaude leg（背景並行")[1][:40])

    def test_serial_escape_hatch_disables_parallel_segment(self) -> None:
        """(c) `AUTOSDD_PREPUSH_SERIAL_LEGS=1` ⇒ 強制走序列路徑：兩支子 hook
        依然都要被執行到（逃生口只關並行形態，不關 leg 本身），但並行段的標頭行
        與憑證行必須全數消失。"""
        sha = self._commit_autoclaude_and_sdd_change()
        rc, out, err = self._run_dispatcher(
            self._push_line(sha, self.base_sha),
            extra_env={"AUTOSDD_PREPUSH_SERIAL_LEGS": "1"},
        )
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_autoclaude.exists(), "逃生口不應連 leg 本身都跳過")
        self.assertTrue(self.marker_sdd.exists(), "逃生口不應連 leg 本身都跳過")
        self.assertNotIn("背景並行", out, "AUTOSDD_PREPUSH_SERIAL_LEGS=1 時不應出現並行標頭")
        self.assertNotIn(
            "[cpu_budget] parallel legs:", out,
            "AUTOSDD_PREPUSH_SERIAL_LEGS=1 時不應出現並行憑證行",
        )

    def test_single_leg_trigger_has_no_parallel_segment(self) -> None:
        """(d) 只有 AutoClaude leg 觸發（未涉 AISDLC_SDD/、也未涉根層檔，root-infra
        僅快層）⇒ 三者之和為 1，維持原序列路徑，不應出現任何並行段標頭或憑證行。
        """
        self._write("AutoClaude/parallel_probe_single.txt", "x\n")
        sha = self._commit_all("autoclaude only change (single leg)")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        self.assertTrue(self.marker_autoclaude.exists())
        self.assertNotIn("背景並行", out, "單 leg 觸發不應進入並行段")
        self.assertNotIn(
            "[cpu_budget] parallel legs:", out, "單 leg 觸發不應印並行憑證行"
        )

    # ---------------------------------------------------- 快層先行（浪費帳 G4）

    def _commit_three_leg_change(self) -> str:
        """AutoClaude／SDD／根層檔各一行 ⇒ 兩子專案 leg＋慢層三者全觸發（事故形態）。"""
        self._write("AutoClaude/fl_probe.txt", "x\n")
        self._write("AISDLC_SDD/fl_probe.txt", "x\n")
        self._write("docs/x.md", "# changed for fast-layer test\n")
        return self._commit_all("three legs change")

    def _all_leg_markers(self) -> dict[str, Path]:
        return {
            "autoclaude": self.marker_autoclaude,
            "sdd": self.marker_sdd,
            "rootinfra_slow": self.marker_rootinfra,
        }

    def test_at_tw_40_red_fast_layer_launches_no_slow_leg(self) -> None:
        """tools/git-hooks/pre-push：快層紅 ⇒ 慢層與兩子專案 leg 一個都不啟動（AT-TW-40）。

        WHY：這是事故形態——快層（ruff／守門）秒級、慢層數十分鐘；舊序快層在最後，
        一紅則前面全白跑。若順序被改回去，三個 marker 會存在、輸出會有並行標頭。
        """
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(1)\n")
        sha = self._commit_three_leg_change()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"stdout={out}\nstderr={err}")
        self.assertIn("check_ntfs_paths.py 失敗", out + err)
        self.assertIn("修完再推", out + err)
        for name, marker in self._all_leg_markers().items():
            self.assertFalse(marker.exists(), f"快層紅時不得啟動 {name}：\n{out}\n{err}")
        self.assertNotIn("背景並行", out + err)
        self.assertNotIn("push 範圍含 AutoClaude/", out + err)
        self.assertIn("本次 push 被擋下", err)

    def test_at_tw_41_green_fast_layer_runs_before_every_leg(self) -> None:
        """tools/git-hooks/pre-push：快層全綠 ⇒ 三條慢 leg 皆跑，快層標頭行先於它們（AT-TW-41）。

        WHY：守的是「先」而不只是「有」——快層被誤刪或排回慢層之後，仍可能 rc 0
        且 marker 俱全，只有輸出順序（字串 index）才看得出來。
        """
        sha = self._commit_three_leg_change()
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 0, f"stdout={out}\nstderr={err}")
        for name, marker in self._all_leg_markers().items():
            self.assertTrue(marker.exists(), f"快層全綠後 {name} 必須跑：\n{out}\n{err}")
        fast_at = out.index("root-infra 快層守門先行")
        for later in ("push 範圍含 AutoClaude/", "push 範圍含 AISDLC_SDD/",
                      "push 範圍含根層檔", "[cpu_budget] parallel legs:"):
            self.assertIn(later, out)
            self.assertLess(fast_at, out.index(later), f"快層必須先於「{later}」：\n{out}")
        self.assertTrue(self.marker_rootinfra_guards.exists())

    def test_at_tw_42_red_fast_layer_blocks_pure_subproject_push_leg(self) -> None:
        """tools/git-hooks/pre-push：純子專案 push、快層紅 ⇒ AutoClaude leg 不啟動（AT-TW-42）。

        WHY：既有 test_root_guard_fast_tier_failure_blocks_push 只斷言 rc 與訊息，
        不斷言「慢層未啟動」——順序缺陷因此能通過全部既有鎖；本案補這個洞。
        """
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(1)\n")
        broken_base = self._commit_all("break a root guard (not part of pushed diff)")
        self._write("AutoClaude/x.txt", "x\n")
        sha = self._commit_all("autoclaude change with failing root guard")
        rc, out, err = self._run_dispatcher(self._push_line(sha, broken_base))
        self.assertEqual(rc, 1, f"stdout={out}\nstderr={err}")
        self.assertFalse(self.marker_autoclaude.exists(), f"快層紅不得先啟動子專案 leg：\n{out}")
        self.assertFalse(self.marker_census_bytes.exists(), "census 屬 AutoClaude leg，也不得跑")

    def test_at_tw_43_fast_layer_accumulates_all_reds_before_stopping(self) -> None:
        """tools/git-hooks/pre-push：快層多支同紅 ⇒ 兩支皆被列出，只在快層出口短路（AT-TW-43）。

        WHY：判準是「快層全跑完再決定停」而非「第一支紅就停」——否則修一個再推又紅
        另一個，多一輪。
        """
        self._write("tools/check_ntfs_paths.py", "raise SystemExit(1)\n")
        self._write("tools/check_wrapper_thinness.py", "raise SystemExit(1)\n")
        sha = self._commit_all("two red guards")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"stdout={out}\nstderr={err}")
        self.assertIn("check_ntfs_paths.py 失敗", out + err)
        self.assertIn("check_wrapper_thinness.py 失敗", out + err)
        self.assertFalse(self.marker_rootinfra.exists(), "快層紅後慢層不得啟動")

    def test_at_tw_44_slow_layer_still_accumulates_internally(self) -> None:
        """tools/git-hooks/pre-push：快層綠、慢層雙紅 ⇒ 兩者都印（AT-TW-44）。

        WHY：取捨只動「快→慢」之間的短路；慢層內部「失敗累積進 rc、不中斷」紀律不得
        被順手改掉。
        """
        self._write("tools/bad_syntax.py", "def f(:\n")
        self._write("tools/ruff.toml", 'extend-exclude = ["bad_syntax.py"]\n')  # 讓快層綠
        self._write("tools/run_root_unittests.py", "raise SystemExit(1)\n")
        sha = self._commit_all("slow layer double red")
        rc, out, err = self._run_dispatcher(self._push_line(sha, self.base_sha))
        self.assertEqual(rc, 1, f"stdout={out}\nstderr={err}")
        self.assertIn("py_compile 失敗", out + err)
        self.assertIn("tools/tests unittest 失敗", out + err)
        self.assertNotIn("修完再推", out + err, "快層是綠的，不應走短路出口")


class TestParallelLegsWaitFormLock(unittest.TestCase):
    """多 CPU 平衡負載第二十二輪（鐵律六，DEF-200-044）：`wait` 只能以帶 pid 的
    形式出現，不得有裸 `wait`（無參數 wait 會等「所有」子行程，讀到的離開碼是
    最後一個子行程的，等於把兩支背景 leg 各自的 rc 攪成一團、read 到錯的那個）。
    純文字判準，非 fake-repo 執行——「有沒有真的 wait 到正確的 pid」已由
    `TestPrePushDispatcher` 的 (a)(b) 兩支背景失敗定位測試覆蓋。
    """

    def test_wait_only_appears_with_a_pid_argument(self) -> None:
        lines = DISPATCHER.read_text(encoding="utf-8").splitlines()
        non_comment = [ln for ln in lines if not ln.strip().startswith("#")]
        with_pid = [ln for ln in non_comment if 'wait "$pid' in ln]
        self.assertGreaterEqual(
            len(with_pid), 2,
            f"預期至少兩處 `wait \"$pid...\"`（AutoClaude／SDD 兩支背景 leg 各一），"
            f"實際：{with_pid}",
        )
        bare_wait = [
            ln for ln in non_comment
            if re.search(r"(?:^|[;&|]|\bthen\b|\belse\b|\bdo\b)\s*wait\s*(?:#.*)?$", ln)
        ]
        self.assertEqual(
            bare_wait, [],
            f"發現裸 `wait`（無 pid 參數）：{bare_wait}——鐵律六：等待必須有明確的"
            "事件源，裸 wait 會把多支背景 leg 的離開碼攪在一起",
        )

    def test_fast_layer_call_precedes_every_leg_launch(self) -> None:
        """tools/git-hooks/pre-push：快層呼叫點的文字位置先於所有 leg 啟動點（AT-TW-41 靜態對應）。

        WHY：fake-repo 測試在無 bash 的環境會 skip；順序缺陷（快層排到慢層之後）必須
        有一條不依賴 bash 的形態鎖。呼叫點＝`if ! _run_rootinfra_fast_layer`。
        """
        text = "\n".join(_non_comment_lines(DISPATCHER.read_text(encoding="utf-8")))
        call = text.index("if ! _run_rootinfra_fast_layer")
        for launch in ("_run_autoclaude_leg || rc=1", "_run_sdd_leg || rc=1",
                       "_run_autoclaude_leg\n", "python tools/run_root_unittests.py",
                       '"$PY" tools/run_root_unittests.py',
                       "tools/integration_gate.sh --skip-full"):
            if launch in text:
                self.assertLess(call, text.index(launch), f"快層呼叫必須先於 {launch!r}")
        self.assertIn('exit "$rc"', text[call:call + 600], "快層紅必須就地 exit，不得落入慢層")

    def test_int_term_trap_kills_pids_and_removes_the_log_dir(self) -> None:
        """QA-2 V5 ③：INT/TERM trap 只 kill 沒有 `rm -rf` 並行 log 暫存目錄，Ctrl-C
        中斷路徑會洩漏該目錄——中斷路徑沒有任何執行期測試覆蓋（fake-repo 測試不會
        真的送訊號），只能靠形態鎖：trap 字串必須同時含 `kill` 與
        `rm -rf "$_prepush_log_dir"`。"""
        text = DISPATCHER.read_text(encoding="utf-8")
        trap_lines = [
            ln for ln in _non_comment_lines(text)
            if ln.strip().startswith("trap '") and "INT TERM" in ln
        ]
        self.assertEqual(
            len(trap_lines), 1,
            f"預期恰一行 INT/TERM trap（並行段防孤兒／防洩漏）：{trap_lines}",
        )
        trap_line = trap_lines[0]
        self.assertIn("kill", trap_line, "trap 遺失 kill——背景 leg 防孤兒失效")
        self.assertIn(
            'rm -rf "$_prepush_log_dir"', trap_line,
            "trap 遺失 `rm -rf \"$_prepush_log_dir\"`——Ctrl-C 中斷路徑會洩漏並行 "
            "log 暫存目錄（QA-2 V5 ③）",
        )


_AUTOCLAUDE_SUBHOOK = REPO_ROOT / "AutoClaude" / "tools" / "git-hooks" / "pre-push"
_AUTOCLAUDE_PRECOMMIT_SUBHOOK = REPO_ROOT / "AutoClaude" / "tools" / "git-hooks" / "pre-commit"

# 根層變數（$_MONO／$TOPLEVEL）或子專案變數（$ROOT）開頭的 venv python 候選字面。
_VENV_PY_LITERAL_RE = re.compile(
    r"\$(_MONO|TOPLEVEL|ROOT)(?:/\.\.)?[^\"'\s]*\.venv/(?:bin/python|Scripts/python\.exe)"
)


def _non_comment_lines(text: str) -> list[str]:
    """去除整行註解，不做行內 `#` 剝離——本檔受測字面皆不落在同行邊界情境內。"""
    return [ln for ln in text.splitlines() if not ln.strip().startswith("#")]


# 四方審查第二棒 C7：兩支 hook 逐字同源但探針字面刻意不同，共用會讓其中一支永遠測不到。
_HOOK_HEALTH_PROBE_LITERAL: dict[Path, str] = {
    _AUTOCLAUDE_SUBHOOK: "import pytest, xdist",
    _AUTOCLAUDE_PRECOMMIT_SUBHOOK: "PYTHON_GE_MIN_PROBE",
}

# 修復前兩支子 hook 共通的 `$ROOT/.venv` fallback 迴圈舊形狀，供反向自證用。
_PRE_FIX_A1_ROOT_FALLBACK_LOOP_SNIPPET = (
    'if [ -z "$PY" ]; then\n'
    '  for _py_cand in "$ROOT/.venv/bin/python" "$ROOT/.venv/Scripts/python.exe"; do\n'
    '    if [ -x "$_py_cand" ]; then\n'
    '      PY="$_py_cand"\n'
    "      break\n"
    "    fi\n"
    "  done\n"
    "fi\n"
)

# 修復前 pre-commit 候選鏈舊文字（僅 `$ROOT/.venv`、零健康探針），供反向自證用。
_PRECOMMIT_PRE_FIX_SNIPPET = (
    'if [ -x "$ROOT/.venv/bin/python" ]; then\n'
    '  PY="$ROOT/.venv/bin/python"\n'
    'elif [ -x "$ROOT/.venv/Scripts/python.exe" ]; then\n'
    '  PY="$ROOT/.venv/Scripts/python.exe"\n'
    "else\n"
    "  if is_real_python_candidate python; then\n"
    "    PY=python\n"
    "  elif is_real_python_candidate python3; then\n"
    "    PY=python3\n"
    "  else\n"
    "    exit 1\n"
    "  fi\n"
    "fi\n"
)


class TestAutoClaudeSubHookInterpreterChain(unittest.TestCase):
    """DEF-200-294：子 hook 直譯器候選鏈根層優先＋健康探針（純文字判準，非
    fake-repo 執行）；WHY＝2026-09-13 事故舊候選鏈撿到無 xdist 的陳舊 venv 致
    pytest rc=4；四方審查第二棒 C7 起兩支 hook（pre-push／pre-commit）各跑一次。
    誠實劃界：看不到「順序對但被 if 包成永不執行」，需真跑 shell 才驗得到。"""

    _HOOKS = (_AUTOCLAUDE_SUBHOOK, _AUTOCLAUDE_PRECOMMIT_SUBHOOK)

    @staticmethod
    def _lines(path: Path) -> list[str]:
        return _non_comment_lines(path.read_text(encoding="utf-8"))

    def test_no_root_venv_fallback_loop_remains(self) -> None:
        """(a) 徹底移除鎖（DEF-200-297）：不得再有以 `$ROOT/.venv` 為候選的
        `for _py_cand` 迴圈——子專案 venv 永不成候選（只出聲，見 (c)）。"""
        for hook in self._HOOKS:
            with self.subTest(hook=hook.name):
                text = hook.read_text(encoding="utf-8")
                self.assertNotRegex(
                    text,
                    r"for _py_cand in \"\$ROOT/\.venv",
                    f"{hook.name} 仍殘留以 $ROOT/.venv 為候選的 for _py_cand "
                    "迴圈——子專案 venv 不應再進候選鏈（DEF-200-297）",
                )
                first_var = None
                for ln in self._lines(hook):
                    m = _VENV_PY_LITERAL_RE.search(ln)
                    if m:
                        first_var = m.group(1)
                        break
                self.assertIsNotNone(
                    first_var,
                    f"{hook.name} 內找不到任何 `.venv/bin/python`／"
                    "`.venv/Scripts/python.exe` 候選字面——候選鏈本體可能被"
                    "整段刪除或改寫成別的形態",
                )
                self.assertIn(
                    first_var, ("_MONO", "TOPLEVEL"),
                    f"{hook.name} 第一個出現的 venv python 候選由 ${first_var} "
                    "開頭而非 $_MONO／$TOPLEVEL——根層優先序被破壞，陳舊子專案 "
                    "venv 會再度被第一順位撿到（2026-09-13 事故重演：無 xdist "
                    "的直譯器讓 pytest rc=4，表徵與程式碼壞掉無法區分）",
                )

    def test_health_probe_literal_present(self) -> None:
        """(b) 健檢鎖：各自的探針字面（`_HOOK_HEALTH_PROBE_LITERAL`）須存在，
        否則缺相依套件的直譯器會被選中。"""
        for hook in self._HOOKS:
            with self.subTest(hook=hook.name):
                probe = _HOOK_HEALTH_PROBE_LITERAL[hook]
                self.assertTrue(
                    any(probe in ln for ln in self._lines(hook)),
                    f"{hook.name} 未見健康探針字面 `{probe}`——候選鏈可能已"
                    "退化回『存在即用，不驗健康』的舊行為",
                )

    def test_subproject_venv_presence_warns_to_stderr(self) -> None:
        """(c) 出聲鎖：須含 `>&2` ＋「歷史遺留」／「子專案 venv」字樣，否則陳舊
        venv 長期存在無人知曉。"""
        for hook in self._HOOKS:
            with self.subTest(hook=hook.name):
                self.assertTrue(
                    any(
                        ">&2" in ln and ("歷史遺留" in ln or "子專案 venv" in ln)
                        for ln in self._lines(hook)
                    ),
                    f"{hook.name} 未見『偵測到子專案 venv 存在即出聲警告』的 "
                    "stderr 訊息——DEF-200-294 的『只出聲不擋』設計可能已被刪除",
                )

    def test_root_dispatcher_ruff_candidates_include_windows_layout(self) -> None:
        """(d) 根層 dispatcher 的 ruff 候選須含 Windows 佈局
        `.venv/Scripts/ruff.exe`，缺這筆 Windows 候選鏈只剩 PATH 一條路。"""
        dispatcher_lines = _non_comment_lines(DISPATCHER.read_text(encoding="utf-8"))
        self.assertTrue(
            any(".venv/Scripts/ruff.exe" in ln for ln in dispatcher_lines),
            "根層 dispatcher 的 ruff 候選鏈未見 Windows 佈局 "
            "`.venv/Scripts/ruff.exe`——未裝 PATH ruff 的 Windows 開發者候選鏈"
            "會全數落空",
        )

    def test_delete_commands_present_and_ruff_chain_excludes_subproject_venv(self) -> None:
        """(e)(f) DEF-200-297：警告含可複製刪除指令（PowerShell／bash 各一）；
        根 dispatcher 的 ruff 候選鏈不再含 `AutoClaude/.venv`。"""
        for hook in self._HOOKS:
            with self.subTest(hook=hook.name):
                lines = self._lines(hook)
                self.assertTrue(any("Remove-Item -Recurse -Force" in ln for ln in lines))
                self.assertTrue(any("rm -rf" in ln for ln in lines))
        dispatcher_lines = _non_comment_lines(DISPATCHER.read_text(encoding="utf-8"))
        self.assertFalse(any("AutoClaude/.venv" in ln for ln in dispatcher_lines))

    def test_pre_fix_fallback_snippet_would_fail_the_no_fallback_lock(self) -> None:
        """反向自證：修復前 `$ROOT/.venv` fallback 迴圈舊形狀須被 (a) 的 regex
        抓到，否則該鎖對修復前的形態無鑑別力。"""
        self.assertRegex(_PRE_FIX_A1_ROOT_FALLBACK_LOOP_SNIPPET, r"for _py_cand in \"\$ROOT/\.venv")

    def test_precommit_pre_fix_snippet_would_fail_order_lock(self) -> None:
        """反向自證（四方審查第二棒 C7 第二點）：把修復前舊 snippet 套進 (a)(b)
        同一套判準必須判紅，否則本鎖不具鑑別力（不還原磁碟檔案，見
        memory: git-checkout-mutation-revert-hazard）。"""
        old_lines = _non_comment_lines(_PRECOMMIT_PRE_FIX_SNIPPET)
        first_var = None
        for ln in old_lines:
            m = _VENV_PY_LITERAL_RE.search(ln)
            if m:
                first_var = m.group(1)
                break
        self.assertEqual(
            first_var, "ROOT",
            "舊 snippet 的第一個 venv python 候選預期由 $ROOT 開頭（修復前的"
            "『子專案優先』設計）——若這裡不是 ROOT，snippet 本身已經失真，"
            "反向自證不成立",
        )
        self.assertNotIn(
            first_var, ("_MONO", "TOPLEVEL"),
            "舊 snippet 不應通過 (a) 的根層優先判準——若通過，代表 (a) 判準對修復前的形態沒有鑑別力",
        )
        probe = _HOOK_HEALTH_PROBE_LITERAL[_AUTOCLAUDE_PRECOMMIT_SUBHOOK]
        self.assertFalse(
            any(probe in ln for ln in old_lines),
            f"舊 snippet 不應含健康探針字面 `{probe}`——若含有，代表 (b) 判準"
            "對修復前的形態沒有鑑別力",
        )


# ── DEF-200-295：--dist loadgroup 該不該加，判準只問 SSOT（修復前舊形狀，反向自證用）──
_PRE_FIX_X1_ENV_ONLY_SNIPPET = (
    'if [ -n "${AUTOCLAUDE_TEST_PG_DSN:-}" ] || [ -n "${AUTOCLAUDE_DB_DSN:-}" ]; then\n'
    '  PYTEST_ARGS="${PYTEST_ARGS} --dist loadgroup"\n'
    "fi\n"
)

# bash 的 `[ -n ...]`／`[[ -n ...]]` 測試字面（`-n` 前面緊接左中括號，容許空白）。
_BASH_DASH_N_TEST_RE = re.compile(r"\[\s*-n\b")


class TestAutoClaudeSubHookPytestDistDecision(unittest.TestCase):
    """DEF-200-295：`--dist loadgroup` 該不該加，判準只問 SSOT（純文字判準，非
    fake-repo 執行）；WHY＝hook 只看環境變數會與 conftest 的 `pg_autodetect()`
    判斷不一致，(c)(d) 另釘住舊病灶形狀不得復發。誠實劃界：看不到「探針呼叫了
    但回傳值被忽略」，需真跑 shell 才驗得到。"""

    @staticmethod
    def _lines() -> list[str]:
        return _non_comment_lines(_AUTOCLAUDE_SUBHOOK.read_text(encoding="utf-8"))

    def test_probes_the_ssot_pg_profile_functions(self) -> None:
        """(a) 必須問 `pg_autodetect` 與 `pg_dsn_in_effect`，少了任一個代表
        hook 又退回自己算一套。"""
        lines = self._lines()
        for literal in ("pg_autodetect", "pg_dsn_in_effect"):
            with self.subTest(literal=literal):
                self.assertTrue(
                    any(literal in ln for ln in lines),
                    f"pre-push 未見 `{literal}` 字面——DEF-200-295 的『問 SSOT』"
                    "修法可能已被回退成自己看環境變數",
                )

    def test_still_adds_dist_loadgroup(self) -> None:
        """(b) 修復不得連 `--dist loadgroup` 本身都一併移除。"""
        self.assertTrue(
            any("--dist loadgroup" in ln for ln in self._lines()),
            "pre-push 未見 `--dist loadgroup` 字面——DEF-200-274 X1 的追加行為"
            "可能已在本輪修法中被誤刪",
        )

    def test_no_env_var_only_decision_shape_remains(self) -> None:
        """(c) 不得再出現「只憑環境變數決定 loadgroup」的舊形態（修復前第 178 行形狀）。"""
        offending = [
            ln for ln in self._lines()
            if "AUTOCLAUDE_TEST_PG_DSN" in ln and _BASH_DASH_N_TEST_RE.search(ln)
        ]
        self.assertEqual(
            offending, [],
            "pre-push 復發『只看環境變數決定 --dist loadgroup』的舊形態："
            f"{offending}——DEF-200-295 修法可能已被回退",
        )

    def test_pre_fix_snippet_would_fail_this_lock(self) -> None:
        """(d) 反向自證：把修復前第 174～180 行的舊形狀套進 (c) 同一套判準必須
        判紅，否則不具鑑別力。"""
        old_lines = _non_comment_lines(_PRE_FIX_X1_ENV_ONLY_SNIPPET)
        offending = [
            ln for ln in old_lines
            if "AUTOCLAUDE_TEST_PG_DSN" in ln and _BASH_DASH_N_TEST_RE.search(ln)
        ]
        self.assertNotEqual(
            offending, [],
            "舊形狀本應被 (c) 判準抓到卻沒有——判準對修復前的形態沒有鑑別力，"
            "反向自證不成立",
        )


# ── 指名鎖檔必須存在（R67 round 2，QA-R67-03）──────────────────────────────────
# WHY：曾有註解指名一支從未存在的鎖檔當守門者——指向不存在的容器＝讀者現查時無法驗證，還會讓下一輪
# 誤判「這層守門沒落地」而重做；本 repo 對「指名不存在的容器」已有明文硬規則，本鎖把同一形態在程式
# 碼註解上機械化。R67 round 2 實測與立案沿革搬至
# Guard_Line_History_2.md〈R186 淨減法搬遷〉§45。  round-label-ok
#
# 掃描面（為何不只掃本檔與 pre-push）：同一形態在 `tools/tests/` 其他鎖檔一樣會發生，
# 而成本只是一次 rglob；掃描面取兩者聯集。
_CARRIER_REF_RE = re.compile(r"tools/tests/(test_[A-Za-z0-9_]+\.py)")

# 具名登記：**刻意指向不存在檔名**的引用（＝反事實敘述，不是死信）。
# 兩筆的共同形狀：作者明說「本應為它新增一支專屬鎖檔，但 DEF-101-561③ 棘輪禁止新增鎖檔，
# 故改擴充進既有檔」——那個檔名是**被否決的方案名**，不是承諾存在的容器，讀者不會照著去
# 找（也因此它們寫成路徑形態並不算錯，只是需要在此表態）。登記本身帶 stale 自檢：
# 一旦這些檔案真的被建出來，本表就過期 ⇒
# 下面的相等斷言會紅並要求刪掉該筆登記（豁免不能因為「沒人記得回收」而永久存在）。
_COUNTERFACTUAL_CARRIER_REFS: dict[str, str] = {
    "test_sdd_latest.py":
        "tools/lib/sdd_latest.py 的專屬鎖檔——被 DEF-101-561③ 檔數棘輪否決，判準改擴充進 "
        "test_component_sanitizer_shared_layer_lock.py／"
        "test_sanitize_component_frozen_sdd_versions_lock.py，兩處引用皆明說『本應…但…』",
    "test_windowsapps_verdict_parity.py":
        "WindowsApps guard 行為表 parity 的專屬鎖檔——同被 DEF-101-561③ 否決，判準併入 "
        "test_windowsapps_guard_cross_consistency.py，該處引用亦明說『原本寫成獨立檔…被擋下』",
    "test_ci_scan_anchors.py":
        "R79 ARCH **退場**的鎖檔（連同 tools/tests/_ci_scan_anchors.py 共 866 行）——"
        "它偵測的是「.ps1 掃描面三份獨立實作是否同步」，而該輪讓兩個非 Python 站點改為"
        "呼叫 tools/_script_scan_surface.py 的 --list CLI，複本消失後那件事在結構上"
        "不可能發生。唯一引用在 test_script_scan_surface_ssot.py，逐字寫的是「舊形狀…"
        "已退場」的沿革，不是承諾存在的容器。**沿革不可改寫成不提檔名**：那 866 行的"
        "退場理由（含它自承的三種逃逸形態）是下一輪不要重啟軍備競賽的唯一依據。"
        "stale 自檢照常生效：哪天有人把該檔建回來，本筆會紅並要求刪掉登記",
    "test_this_lock_was_never_created.py":
        "R74（DEF-101-787 家族）新增的『指路死信偵測』本身的 fixture 名——它是**刻意造的、"
        "永遠不該存在**的檔名，用來驗證該判準在遇到不存在的鎖檔時真的會紅。"
        "取這個名字是為了不把任何**真實**的死檔名寫進樹裡：真死名一旦留下，下一個人 grep 到"
        "會以為那是待建的容器（本輪修的 DEF-101-787 就含這個形態）。見 "
        "tools/tests/test_check_hooks_liveness.py 的 TestHooksDoNotSignpostMissingLocks",
    **{
        name: "test_autopilot_merge.py 的 Linux 腿（tools/lib/autopilot/linuxleg.py）受影響檔"
              "算法案例，在拋棄式 git repo 內合成的測試檔路徑——算法只認 "
              "tools/tests/test_*.py 形態，故必須寫成路徑；它們只存在於暫存 repo，不是本樹的"
              "守門容器（CI 紅閉環 CLOSE 登記；容器真跑案例已移往 RV-AP-CI06，TCS §9.8 T-16）"
        for name in ("test_x.py", "test_d.py", "test_gone.py")
    },
}


class TestNamedCarrierFilesActuallyExist(unittest.TestCase):
    """`tools/git-hooks/*` 與 `tools/tests/*.py` 內形如 `tools/tests/test_*.py` 的引用
    必須指向真實存在的檔案，否則就是死信。

    Rule 9（測意圖）：本鎖要的不是「檔名拼對」，而是「被當成守門依據引用的容器真的在」
    ——論證的可驗證性。刻意的反事實引用（明說『本應新增但被棘輪擋下』）走具名登記，
    且登記本身有 stale 自檢。
    """

    @staticmethod
    def _scan() -> dict[str, list[str]]:
        surface = sorted(
            p for p in list((REPO_ROOT / "tools" / "git-hooks").glob("*"))
            + list((REPO_ROOT / "tools" / "tests").glob("*.py"))
            if p.is_file() and not p.name.startswith("_zzz_")  # 平行測試合成暫存模組（第五輪）
        )
        dangling: dict[str, list[str]] = {}
        for path in surface:
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), 1):
                for name in _CARRIER_REF_RE.findall(line):
                    if not (REPO_ROOT / "tools" / "tests" / name).exists():
                        dangling.setdefault(name, []).append(
                            f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}"
                        )
        return dangling

    def test_no_unregistered_dangling_carrier_reference(self) -> None:
        """雙向斷言：掃到的死信集合必須**逐字等於**具名登記。

        · 多出來（新的死信、或本輪修好的那兩處退化回去）⇒ 紅。
        · 少了（某筆登記的檔案真的被建出來）⇒ 也紅，並要求刪掉該筆登記——豁免只能因為
          「條件還沒補」存在，不能因為「沒人記得回收」存在（`_PENDING_MIGRATION_SITES`
          的同型教訓）。
        """
        dangling = self._scan()
        unregistered = {
            k: v for k, v in dangling.items() if k not in _COUNTERFACTUAL_CARRIER_REFS
        }
        self.assertEqual(
            unregistered, {},
            "有引用指向不存在的鎖檔（死信）：\n  "
            + "\n  ".join(f"{k} ← {v}" for k, v in sorted(unregistered.items()))
            + "\n改法：指向真正的守門檔（必要時附類別名）；若是刻意的反事實敘述，"
              "請登記進 _COUNTERFACTUAL_CARRIER_REFS 並寫明理由。",
        )
        stale = sorted(k for k in _COUNTERFACTUAL_CARRIER_REFS if k not in dangling)
        self.assertEqual(
            stale, [],
            f"下列登記已過期（檔案已存在，或引用已被刪除）：{stale}——請刪掉該筆登記",
        )

    def test_the_scanner_is_not_vacuous(self) -> None:
        """正控：掃描面必須真的掃到東西，且對合成死信會說話。

        列舉器一旦寫壞（回空集合／正則失效），上面那支會恆真通過＝靜默失效。這裡以
        「本檔自己被引用到」與「合成不存在檔名必被判為 dangling」雙向釘住。
        """
        text = DISPATCHER.read_text(encoding="utf-8")
        self.assertIn(
            "tools/tests/test_find_git_bash_parity.py", text,
            "pre-push 註解不再指名整合閘門的守門鎖檔——QA-R67-03 訂正被回退？",
        )
        self.assertTrue(
            _CARRIER_REF_RE.findall(text), "正則對 pre-push 抽不到任何鎖檔引用"
        )
        # 合成檔名以字串拼接寫出：整支路徑形態不得以字面值出現在本檔源碼裡，否則本檔
        # 自己就成了掃描面上的一筆死信（實測：初版直接寫字面值，上面那支當場紅——
        # 這也順帶證明了掃描器對「新出現的死信」是會說話的）。
        ghost_name = "test_this_file_never_existed.py"
        ghost = "tools/tests/" + ghost_name
        self.assertEqual(_CARRIER_REF_RE.findall(ghost), [ghost_name])
        self.assertFalse((REPO_ROOT / "tools" / "tests" / ghost_name).exists())


def _function_body(source: str, name: str) -> str:
    """`name` 函式定義到下一個頂層 `def ` 或 EOF 之間的原始碼片段（naive 但夠用：
    `tools/integration_gate_core.py` 函式間無巢狀 def）。"""
    m = re.search(rf"^def {re.escape(name)}\(.*?\n(?=^def |\Z)", source, re.M | re.S)
    if not m:
        raise AssertionError(f"找不到函式 {name}()")
    return m.group(0)


class TestIntegrationGateCorePgDistArgs(unittest.TestCase):
    """DEF-200-324：`tools/integration_gate_core.py` 的 `_pg_dist_args()` 是否問對
    `AutoClaude/tools/local_ci_gate.py` 的 SSOT（`pg_autodetect`／`pg_dsn_in_effect`，
    同 DEF-200-295 判例）——PG 在場而零判準時，本檔兩處 pytest 呼叫零 `--dist
    loadgroup`，撞 DEF-200-274 X1 守門 rc=4（一次真實 push 因此被擋下的根因）。"""

    def test_pg_in_effect_adds_loadgroup(self) -> None:
        """探針印 `PG_IN_EFFECT=1` ⇒ 必須加 `--dist loadgroup`。"""
        fake = mock.Mock(stdout="PG_IN_EFFECT=1\n")
        with mock.patch("integration_gate_core.subprocess.run", return_value=fake):
            self.assertEqual(
                integration_gate_core._pg_dist_args(Path(".")), ["--dist", "loadgroup"])

    def test_no_pg_adds_nothing(self) -> None:
        """探針印 `PG_IN_EFFECT=0` ⇒ 不加任何旗標。"""
        fake = mock.Mock(stdout="PG_IN_EFFECT=0\n")
        with mock.patch("integration_gate_core.subprocess.run", return_value=fake):
            self.assertEqual(integration_gate_core._pg_dist_args(Path(".")), [])

    def test_probe_failure_is_conservative(self) -> None:
        """探針行程本身炸掉（`OSError`）⇒ 保守加 `--dist loadgroup`（對無 PG 跑法無害）。"""
        with mock.patch("integration_gate_core.subprocess.run", side_effect=OSError("boom")):
            self.assertEqual(
                integration_gate_core._pg_dist_args(Path(".")), ["--dist", "loadgroup"])

    def test_both_pytest_sites_consume_the_helper(self) -> None:
        """兩個呼叫點都要接 `_pg_dist_args(cwd)`；拿掉任一處即翻紅（突變自證）。"""
        source = _IGC_PATH.read_text(encoding="utf-8")
        for name in ("sec_bridge", "sec_rollback"):
            with self.subTest(fn=name):
                self.assertIn("_pg_dist_args(cwd)", _function_body(source, name))
        mutated, n = re.subn(r"\s+\+ _pg_dist_args\(cwd\),", ",", source, count=1)
        self.assertEqual(n, 1, "突變 regex 未命中——判準與實際格式脫節")
        self.assertNotIn("_pg_dist_args(cwd)", _function_body(mutated, "sec_bridge"))


_ADV_FAKE_GH_SITE = '''\
import json, os, subprocess
_real = subprocess.run


def _fake(argv, *a, **kw):
    if argv and argv[0] == "gh":
        mode, sha = os.environ["FAKE_MODE"], os.environ["FAKE_SHA"]
        if mode == "broken" or argv[1:3] != ["run", "list"]:
            return subprocess.CompletedProcess(argv, 1, "", "fake gh: not available")
        row = {"databaseId": 4242, "workflowName": "windows-compat-ci", "headSha": sha,
               "status": "completed", "attempt": 1,
               "conclusion": "success" if mode == "green" else "failure"}
        return subprocess.CompletedProcess(argv, 0, json.dumps([row]), "")
    return _real(argv, *a, **kw)


subprocess.run = _fake
'''


class AdvisoryOnceTest(unittest.TestCase):
    """`tools/git-hooks/pre-push` 的雲端 CI advisory 段（AC-CI-02f；REQ-AP-CI-02）＋受測
    `tools/lib/autopilot/cifail.py::advise`。意圖：逐 workflow 看（不是 `--limit 1` 跨 workflow
    取最新一筆），紅且無 CI 項就補立案，且永遠不擋推送。"""

    def _section(self) -> str:
        text = DISPATCHER.read_text(encoding="utf-8")
        return text.split("# ci-advisory-begin\n")[1].split("# ci-advisory-end")[0]

    def test_source_uses_once_and_not_limit_one(self) -> None:
        """AC-CI-02f（MU-CI-9）：原始碼不再含 `gh run list --limit 1`；含 `ci_wait.py` `--once`。"""
        text = DISPATCHER.read_text(encoding="utf-8")
        self.assertEqual([], [ln for ln in text.splitlines() if "gh run list --limit 1" in ln])
        self.assertIn("python tools/ci_wait.py --once", text)
        self.assertRegex(self._section(), r'ci_wait\.py" --once --commit')

    def _run(self, mode: str, *, preexisting: bool = False) -> tuple[int, str, list[dict]]:
        sys.path.insert(0, str(REPO_ROOT / "tools"))
        from lib.openitems import ledger, params  # noqa: PLC0415

        tmp = Path(tempfile.mkdtemp(prefix="pp_adv_"))
        self.addCleanup(drop_tree, tmp)
        (tmp / "site").mkdir()
        (tmp / "site" / "sitecustomize.py").write_text(_ADV_FAKE_GH_SITE, encoding="utf-8")
        oi = tmp / "oi"
        (oi / params.PARAMS_REL).parent.mkdir(parents=True)
        shutil.copyfile(REPO_ROOT / params.PARAMS_REL, oi / params.PARAMS_REL)
        branch = f"ci-adv-test-{os.getpid()}-{mode}-{int(preexisting)}"
        ref = f"refs/remotes/origin/{branch}"
        subprocess.run(["git", "-C", str(REPO_ROOT), "update-ref", ref, "HEAD"], check=True)
        self.addCleanup(subprocess.run, ["git", "-C", str(REPO_ROOT), "update-ref", "-d", ref])
        sha = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", ref], check=True,
                             capture_output=True, text=True, encoding="utf-8").stdout.strip()
        fwd = lambda p: Path(p).as_posix()  # noqa: E731
        prelude = "\n".join([
            f"TOPLEVEL='{fwd(REPO_ROOT)}'", f"PY='{fwd(sys.executable)}'",
            "gh() { return 0; }",  # `command -v gh` 只需要它存在；真呼叫由 sitecustomize 攔截
            f"export PYTHONPATH='{fwd(tmp / 'site')}' FAKE_MODE='{mode}' FAKE_SHA='{sha}'",
            "export PYTHONUTF8=1",
            f"export AUTOSDD_CI_ADVISORY_BRANCH='{branch}' AUTOSDD_ADVISORY_OI_ROOT='{fwd(oi)}'",
            f"export AUTOSDD_AUTOPILOT_HOME='{fwd(tmp / 'home')}' AUTOSDD_TRACE_DIR='{fwd(tmp)}'",
            "set -uo pipefail", ""])
        script = tmp / "adv.sh"
        script.write_text(prelude + self._section() + "\necho ADV_RC=$?\n", encoding="utf-8",
                          newline="\n")
        times = 2 if preexisting else 1
        outs = [subprocess.run([_BASH, fwd(script)], cwd=REPO_ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=300, check=False)
                for _ in range(times)]
        events = ledger.read_events(oi / params.LEDGER_REL)[0]
        return outs[-1].returncode, outs[-1].stdout + outs[-1].stderr, events

    def test_red_without_item_opens_one_and_never_blocks(self) -> None:
        """AC-CI-02f：該 SHA 紅且無 CI 項 ⇒ 補立案（OIR 多一列 `check.ci=<sha>`）、hook 段 rc 0。"""
        rc, out, events = self._run("red")
        self.assertEqual(rc, 0, out)
        opened = [e for e in events if e["ev"] == "open"]
        self.assertEqual(len(opened), 1, out)
        self.assertEqual(opened[0]["check"]["workflows"], ["windows-compat-ci"])
        self.assertIn("ADV_RC=0", out)

    def test_second_push_does_not_duplicate_the_item(self) -> None:
        """AC-CI-02f：已有 CI 項時再推 ⇒ 不重開（輸出指出既有項）。"""
        rc, out, events = self._run("red", preexisting=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([e for e in events if e["ev"] == "open"]), 1)
        self.assertIn("已有 CI 項", out)

    def test_green_opens_nothing(self) -> None:
        """AC-CI-02f：綠 ⇒ 不開項。"""
        rc, out, events = self._run("green")
        self.assertEqual((rc, [e for e in events if e["ev"] == "open"]), (0, []), out)

    def test_unreadable_gh_stays_exit_zero(self) -> None:
        """AC-CI-02f：gh 讀不到（所有呼叫失敗）⇒ 靜默降級，仍 exit 0、不開項、不擋推送。"""
        rc, out, events = self._run("broken")
        self.assertEqual((rc, [e for e in events if e["ev"] == "open"]), (0, []), out)
        self.assertIn("ADV_RC=0", out)


if __name__ == "__main__":
    unittest.main()
