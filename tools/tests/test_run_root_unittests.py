"""run_root_unittests.py — 數量下限釘選的回歸鎖（R10 QA-2，DEF-101-127）。

WHY（測意圖非僅行為）：`python -m unittest discover` 對 0 個測試回 rc=0，
「跑了 0 個測試也算 PASS」是結構性 fail-open——本測試鎖住包裝器的兩條語意：
(1) 低於下限＝紅燈且不執行；(2) 達下限＝執行並回傳真實結果。
並以真 repo 斷言下限釘選對當前樹成立（防 MIN_TESTS 與現況脫節）。
"""
from __future__ import annotations

import ast
import contextlib
import ctypes
import fnmatch
import functools
import importlib
import importlib.util
import inspect
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import threading
import time
import types
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_root_unittests  # noqa: E402, I001
from lib import windows_skip_tags  # noqa: E402  # R72：skip 標籤家族的 SSOT（見該檔頭）
# console_qa 事故輪：`import run_root_unittests`（上一行）的模組層副作用已把
# `tools/lib` 插進 `sys.path`（該檔 L129），故直接裸名 import 即可拿到**同一個**
# 模組物件（同 `min_tests_margin` 那句註解的判斷——`from lib import X` 會是第二副本）。
import console_orphan_census  # noqa: E402
import pace_contract  # noqa: E402  # DEF-200-444：TempFenceTest 的字面相等鎖對端
import quota_meter  # noqa: E402  # DEF-200-445：圍籬要隔離的快取目錄變數名 SSOT
import unattended_authz  # noqa: E402  # DEF-200-574：runner 姿態圍籬 `posture_fence` 的家
from _bounded_wait import join_bounded, wait_until  # noqa: E402

#: DEF-200-170：刻意取 **runner 手上的那一個** module 物件。`tools/lib` 同時也在 `sys.path`
#: 上（runner 自己插的），改寫成 `from lib import min_tests_margin` 會拿到**第二個副本**，
#: 於是「測試驗的常數」與「runner 讀的常數」是兩個物件、日後任何 patch 都會靜默失效——
#: 同 `test_hints_and_tag_are_shared_with_the_runtime_lock_not_copied` 已付過學費的形態。
min_tests_margin = run_root_unittests.min_tests_margin


class RatchetDriftWarningTest(unittest.TestCase):
    """R57 新增：下限 ratchet 過期提醒（`ratchet_drift_message`）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§76。"""

    def test_no_warning_within_ratio(self) -> None:
        self.assertIsNone(run_root_unittests.ratchet_drift_message(100, 100))
        self.assertIsNone(run_root_unittests.ratchet_drift_message(110, 100))

    def test_warns_beyond_ratio_and_names_the_new_value(self) -> None:
        msg = run_root_unittests.ratchet_drift_message(111, 100)
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("111", msg, "提醒必須直接給出該重釘的數字，否則還要人自己算")
        self.assertIn("MIN_TESTS", msg)

    def test_warn_layer_fires_before_stale_layer_blocks(self) -> None:
        """兩層門檻必須真的不同（R57 round 1 ARCH-06）：若 WARN 與紅線同值，
        「只 WARN 不 fail」就是假的——WARN 一響閘門同時已紅，緩衝區為空。
        本測試鎖住 [WARN, STALE] 之間存在非空區間，且該區間內只提醒不阻擋。"""
        self.assertLess(
            run_root_unittests.RATCHET_WARN_RATIO,
            run_root_unittests.RATCHET_STALE_RATIO,
            "WARN 倍數必須嚴格小於紅線倍數，否則 WARN 層無存在意義",
        )
        between = int(100 * run_root_unittests.RATCHET_WARN_RATIO) + 1
        self.assertIsNotNone(
            run_root_unittests.ratchet_drift_message(between, 100),
            "緩衝區下緣應已提醒",
        )
        self.assertIsNone(
            run_root_unittests.ratchet_drift_message(
                between, 100, run_root_unittests.RATCHET_STALE_RATIO
            ),
            "緩衝區內不得讓閘門變紅——那就退化成單一門檻",
        )

    def test_current_pin_is_not_already_stale(self) -> None:
        """本 repo 當下的 MIN_TESTS 不得已過期到**紅線**（`RATCHET_STALE_RATIO`）
        ——純 WARN 會被當背景噪音無視（正是 R15 起連續 11 輪沒人重釘的心理機制），
        必須有一道會紅的線。刻意用紅線倍數而非 WARN 倍數：在 [WARN, STALE] 這段
        緩衝區內只該被提醒、不該被擋（見 run_root_unittests 的兩層設計註解）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§77。"""
        count = run_root_unittests.discover_suite(
            run_root_unittests._TESTS_DIR
        ).countTestCases()
        self.assertIsNone(
            run_root_unittests.ratchet_drift_message(
                count, run_root_unittests.MIN_TESTS, run_root_unittests.RATCHET_STALE_RATIO
            ),
            f"MIN_TESTS={run_root_unittests.MIN_TESTS} 相對實況 {count} 已過期到紅線，"
            "請重釘（R57 起本斷言即為 ratchet 的機械保鮮期）",
        )

    def test_current_pin_still_has_zero_dep_discrimination_headroom(self) -> None:
        """🔴 DEF-200-170：真正會先響的那道紅線——綁的是**零相依餘裕**，不是比例。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§78。"""
        suite = run_root_unittests.discover_suite(run_root_unittests._TESTS_DIR)
        self.assertIsNone(
            min_tests_margin.headroom_message(
                suite.countTestCases(),
                run_root_unittests.MIN_TESTS,
                run_root_unittests.suite_modules(suite),
                min_tests_margin.HEADROOM_STALE_FRACTION,
            ),
            "↑ 這則訊息本身就是修法（含該重釘成多少）。它出現＝零相依鑑別力餘裕已剩不到"
            "四分之一，再放著就會輪到 ZeroDepEnvironmentDiscriminationTest 用錯的歸因先炸",
        )

    def test_the_absolute_gap_criterion_reds_a_pin_that_lags_too_far(self) -> None:
        """紅綠自證（合成注入，不依賴當回合實況）＋兩條門檻的相對位置。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§79。"""
        self.assertLess(
            min_tests_margin.ABSOLUTE_GAP_FRACTION,
            run_root_unittests.RATCHET_STALE_RATIO - 1.0,
            "絕對餘裕軸的容忍度必須嚴格緊於比例紅線，否則它永遠輪不到說話＝沒有牙",
        )
        allowed = int(1000 * min_tests_margin.ABSOLUTE_GAP_FRACTION)
        self.assertIsNone(
            min_tests_margin.absolute_gap_message(1000, 1000 - allowed),
            "剛好用完容忍額度就判紅＝緩衝帶為空，合法的單輪成長會被誤傷",
        )
        msg = min_tests_margin.absolute_gap_message(1000, 1000 - allowed - 1)
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("1000", msg, "提醒必須直接給出該重釘的數字，否則還要人自己算")
        self.assertIn("MIN_TESTS", msg)

    def test_current_pin_gap_is_within_the_absolute_tolerance(self) -> None:
        """棘輪本體（實況面）：`實跑收集數 − MIN_TESTS` 不得吃掉超過實跑數的容忍比例。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§80。"""
        count = run_root_unittests.discover_suite(
            run_root_unittests._TESTS_DIR
        ).countTestCases()
        self.assertIsNone(
            min_tests_margin.absolute_gap_message(count, run_root_unittests.MIN_TESTS),
            "↑ 這則訊息本身就是修法（含該重釘成多少）。它出現＝MIN_TESTS 已被實跑數"
            "甩開太遠，地板的鑑別力被榨乾，請重釘那個常數而不是放寬本容忍度",
        )


class RunRootUnittestsTest(unittest.TestCase):
    def _make_fixture(self, tmp_name: str, n_tests: int) -> Path:
        from _temp_scope import tempfile

        d = Path(tempfile.mkdtemp(prefix=tmp_name))
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        # 模組名帶 fixture 前綴唯一化：同名模組已在 sys.modules（來自另一個 tmp 目錄）
        # 時，unittest discover 會判 "Start directory is not importable"。
        mod_name = f"test_fixture_{tmp_name.rstrip('_')}"
        self.addCleanup(lambda: sys.modules.pop(mod_name, None))
        body = "\n".join(
            f"    def test_{i}(self):\n        self.assertTrue(True)" for i in range(n_tests)
        )
        (d / f"{mod_name}.py").write_text(
            textwrap.dedent(
                """\
                import unittest


                class Dummy(unittest.TestCase):
                """
            )
            + body
            + "\n",
            encoding="utf-8",
        )
        return d

    def test_below_floor_fails_without_running(self):
        d = self._make_fixture("rru_below_", 2)
        rc = run_root_unittests.run_with_floor(d, min_tests=5)
        self.assertEqual(rc, 1, "低於下限必須 exit 1（0-test fail-open 的同構防護）")

    def test_at_floor_runs_and_passes(self):
        d = self._make_fixture("rru_at_", 3)
        # R100：真表非空，隔離它避免合成樹被 stale 自檢誤判 rc=1。
        with mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
            rc = run_root_unittests.run_with_floor(d, min_tests=3)
        self.assertEqual(rc, 0)

    def test_real_repo_meets_pinned_floor(self):
        """真樹鎖：當前 tools/tests 發現數必須 >= MIN_TESTS（釘選與現況不脫節）。"""
        suite = run_root_unittests.discover_suite(run_root_unittests._TESTS_DIR)
        self.assertGreaterEqual(suite.countTestCases(), run_root_unittests.MIN_TESTS)

    def test_main_is_wrapped_by_the_leak_fence(self) -> None:
        """M-03：`main()` 的最終 `return` 必須是
        `console_orphan_census.wrap(lambda: sentinel_lifecycle.leak_fence(...))`——外層孤兒 console
        普查與底線防護 `leak_fence` 兩層都不得漏接。走 AST 而非字串比對：字串比對對格式重排敏感。
        """
        tree = ast.parse(Path(run_root_unittests.__file__).read_text(encoding="utf-8"))
        main_fn = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "main")
        last_stmt = main_fn.body[-1]
        self.assertIsInstance(
            last_stmt, ast.Return,
            "main() 最後一句不是 return（結構被改了，先讀懂新結構再改本測試）")
        outer_call = last_stmt.value
        self.assertIsInstance(outer_call, ast.Call, "main() 的最終 return 不是函式呼叫")
        self.assertEqual(getattr(outer_call.func, "attr", None), "wrap",
                         f"main() 的最終 return 沒有呼叫 console_orphan_census.wrap(...)："
                         f"{ast.dump(outer_call.func)}")
        self.assertEqual(getattr(getattr(outer_call.func, "value", None), "id", None),
                         "console_orphan_census",
                         "外層呼叫的不是 console_orphan_census.wrap")
        # wrap() 包住的內層仍必須是 sentinel_lifecycle.leak_fence(...)——本輪只是多包
        # 一層孤兒 console 普查，不是把底線防護換掉。
        inner_calls = [
            n for n in ast.walk(outer_call)
            if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "leak_fence"
        ]
        self.assertTrue(inner_calls,
                        "console_orphan_census.wrap(...) 內層找不到 "
                        "sentinel_lifecycle.leak_fence(...) 呼叫——底線防護漏接了")
        self.assertEqual(getattr(getattr(inner_calls[0].func, "value", None), "id", None),
                         "sentinel_lifecycle",
                         "內層呼叫的不是 sentinel_lifecycle.leak_fence")


class ConsoleOrphanCensusTest(unittest.TestCase):
    """`tools/lib/console_orphan_census.py`（console_qa 事故輪任務 4(c)）：全套層孤兒
    console 普查——advisory（只出聲、不判 rc），假紅風險評估見該檔模組 docstring。
    本類只測**判斷邏輯**（純函式、可注入），不觸碰真實 Windows 行程列舉。
    """

    def test_wrap_returns_the_inner_rc_unchanged(self) -> None:
        """`wrap()` 是 advisory 外掛，內層 `fn()` 的 rc 必須原樣穿透。"""
        with mock.patch.object(console_orphan_census, "snapshot", return_value=None):
            self.assertEqual(console_orphan_census.wrap(lambda: 1), 1)
            self.assertEqual(console_orphan_census.wrap(lambda: 0), 0)

    def test_report_delta_is_silent_when_nothing_grew(self) -> None:
        """沒有新增孤兒 ⇒ 不印 ❌（常亮輸出會退化成背景雜訊，同本 repo 既有紀律）。"""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = console_orphan_census.report_delta({("OpenConsole.exe", 1)},
                                                     {("OpenConsole.exe", 1)})
        self.assertEqual(rc, 0)
        self.assertNotIn("❌", buf.getvalue())

    def test_report_delta_prints_a_zero_growth_line_instead_of_going_fully_silent(
        self,
    ) -> None:
        """零增長不等於「這段根本沒被執行」——log 必須留一行分得出兩者，且不含
        ❌（advisory 語意不變，見上一格既有測試）。"""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = console_orphan_census.report_delta({("OpenConsole.exe", 1)},
                                                     {("OpenConsole.exe", 1)})
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertNotIn("❌", out)
        self.assertTrue(out.strip(), "零增長時仍必須留下至少一行輸出，不得完全靜默")

    def test_report_delta_flags_growth_but_stays_advisory(self) -> None:
        """注入自證：全套執行期間新增了孤兒 console ⇒ 必須印 ❌ 點名 PID，但 rc 仍是 0
        （advisory——理由見模組 docstring 的假紅風險評估：使用者自己開新分頁也會撞上
        同一個訊號，判紅會讓與本輪修復無關的操作把 pre-push／CI 全部擋下）。
        """
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = console_orphan_census.report_delta(
                {("OpenConsole.exe", 1)},
                {("OpenConsole.exe", 1), ("OpenConsole.exe", 2), ("conhost.exe", 3)})
        self.assertEqual(rc, 0, "本判準刻意 advisory，不得讓 rc 變紅")
        out = buf.getvalue()
        self.assertIn("❌", out)
        self.assertIn("2", out)  # 新增了 2 個

    def test_report_delta_skips_when_either_side_is_none(self) -> None:
        """非 Windows（`snapshot()` 回 `None`）時整段判準必須閉嘴——不得對著 `None`
        減集合而炸例外，也不得印出任何東西（POSIX 上這個概念不存在）。"""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = console_orphan_census.report_delta(None, {("OpenConsole.exe", 1)})
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue(), "")


class TempFenceTest(unittest.TestCase):
    """DEF-200-444／445：全套曾實測改寫**真實** %TEMP% 與 quota 快取目錄下的 autosdd_pace*.json。
    家族級修法＝`sentinel_lifecycle.temp_fence`：全套期間 TEMP／TMP／TMPDIR、快取目錄與
    `tempfile.tempdir` 指向專屬隔離根（含 worker 與孫行程）、跑完清掉，並比對真實契約目錄下配速
    契約檔的前後雜湊。本類只對**合成的假真實目錄**動手，絕不碰這台機器真的 %TEMP% 與家目錄。"""

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ)  # 圍籬若壞了，汙染不得帶進同行程的其他測試
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(setattr, tempfile, "tempdir", tempfile.tempdir)
        self.real = Path(tempfile.mkdtemp(prefix="tf_real_"))
        self.addCleanup(shutil.rmtree, self.real, ignore_errors=True)
        self.fence = run_root_unittests.sentinel_lifecycle.temp_fence

    def _fenced(self, run):
        """在假真實 TEMP 上跑圍籬並收 stdout；回 `(rc, 輸出)`。正常（後進先出）的出場不得出聲。"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.fence(run, real_tmp=self.real)
        self.assertNotIn("亂序", err.getvalue(), "正常出場不得有亂序警告（會變成被無視的雜訊）")
        return rc, out.getvalue()

    def test_in_process_child_and_contract_path_resolve_inside_the_isolated_root(self) -> None:
        """修前必紅：沒有圍籬時前兩者是真實 TEMP、契約目錄是真實快取目錄。先讓 `tempfile` 快取落地
        ＝最壞情形（Python 只在第一次 `gettempdir()` 讀環境變數，只改 env 對已快取的行程無效）。"""
        tempfile.gettempdir()
        seen: dict[str, str] = {}

        def _run() -> int:
            seen["root"] = tempfile.gettempdir()
            seen["contract"] = str(pace_contract.contract_path().parent)
            probe = subprocess.run(
                [sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"],
                capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                check=False)
            seen["child"] = probe.stdout.strip()
            seen["existed"] = str(Path(seen["root"]).is_dir())
            return 0

        rc, _ = self._fenced(_run)
        root = Path(seen["root"])
        self.assertEqual(rc, 0)
        self.assertEqual(root.parent, self.real, "隔離根必須建在（假）真實 TEMP 底下")
        self.assertEqual(seen["existed"], "True", "跑的當下隔離根必須真的存在")
        self.assertEqual(Path(seen["child"]), root,
                         "子行程看到的 TEMP 不是隔離根 ⇒ worker／孫行程仍會寫真實 TEMP")
        self.assertEqual(Path(seen["contract"]), root,
                         "配速契約寫入端 contract_path() 仍指向真實契約目錄（快取目錄）")

    def test_the_quota_cache_dir_follows_the_fence_so_the_pace_contract_lands_in_the_root(
            self) -> None:
        """DEF-200-445：配速契約住 quota 快取目錄、不在 TEMP——圍籬只改 TEMP 一族時，全套照樣
        寫引擎真的會讀的那一份。修前必紅：快取目錄變數沒被改 ⇒ 契約落回真實（家）目錄。"""
        os.environ.pop(quota_meter.CACHE_DIR_ENV, None)  # 最壞情形：開發者沒設，預設落家目錄
        seen: dict[str, str] = {}

        def _run() -> int:
            seen["root"] = tempfile.gettempdir()
            seen["env"] = os.environ.get(quota_meter.CACHE_DIR_ENV, "")
            seen["meter"] = str(quota_meter.cache_path().parent)
            seen["contract"] = str(pace_contract.contract_path().parent)
            return 0

        self._fenced(_run)
        root = Path(seen["root"])
        self.assertEqual(Path(seen["env"]), root, "快取目錄環境變數沒指向隔離根")
        self.assertEqual(Path(seen["meter"]), root, "quota 快取目錄沒落在隔離根")
        self.assertEqual(Path(seen["contract"]), root, "配速契約寫入端落在隔離根之外")
        self.assertNotIn(quota_meter.CACHE_DIR_ENV, os.environ, "跑完沒還原成「沒設」")

    def test_a_write_bypassing_the_fence_into_the_real_cache_dir_is_named(self) -> None:
        """DEF-200-445：不注入 `real_tmp`（生產路徑）時比對面＝`quota_meter.cache_path().parent`，
        不是 TEMP——繞過圍籬直接寫真實快取目錄的契約檔必須被點名（修前比對面是 TEMP，這種繞過
        隱形）；開發者預先設定的快取目錄跑完必須原值還原。"""
        os.environ[quota_meter.CACHE_DIR_ENV] = str(self.real)  # 假的「真實快取目錄」
        (self.real / "autosdd_pace_fable.json").write_text("{}", encoding="utf-8")

        def _escape() -> int:  # 某個測試寫死真實快取目錄、完全繞過圍籬
            (self.real / pace_contract.CONTRACT_NAME).write_text("{}", encoding="utf-8")
            return 0

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.fence(_escape)
        self.assertEqual(rc, 0)
        self.assertIn("❌", out.getvalue())
        self.assertIn(f"{pace_contract.CONTRACT_NAME}（新增）", out.getvalue())
        self.assertNotIn("autosdd_pace_fable.json", out.getvalue(), "沒變動的兄弟檔不得被點名")
        self.assertEqual(os.environ[quota_meter.CACHE_DIR_ENV], str(self.real),
                         "預先設定的快取目錄沒有原值還原")

    def test_the_isolated_root_is_built_under_real_temp_never_under_the_watched_dir(self) -> None:
        """DEF-200-445：比對面搬到快取目錄（預設＝家目錄）後，隔離根仍必須建在真實 TEMP 下——
        建進比對面會讓全套每個暫存檔都變成「契約目錄的新增內容」，清不掉時污染的是家目錄。"""
        real_tmp = Path(__import__("temp_roots").fence_parent())  # OI-20261208-029
        os.environ[quota_meter.CACHE_DIR_ENV] = str(self.real)
        seen: dict[str, Path] = {}

        def _run() -> int:
            seen["root"] = Path(os.environ[quota_meter.CACHE_DIR_ENV])
            return 0

        with contextlib.redirect_stdout(io.StringIO()):
            self.fence(_run)
        root = seen["root"]
        self.assertEqual(root.parent, real_tmp, "隔離根不在真實 TEMP 之下")
        self.assertNotEqual(root, self.real, "快取目錄沒被改指到隔離根")
        self.assertNotIn(self.real, root.parents, "隔離根被建進比對面（真實快取目錄）之下")

    def test_an_unresolvable_home_never_crashes_the_fence(self) -> None:
        """量測器故障不得反過來變成全套跑不完的故障源：`Path.home()` 解析不出來（沒有 HOME 的
        容器）時比對面退回、`run()` 照跑、rc 原樣穿透。"""
        with mock.patch.object(quota_meter, "cache_path", side_effect=RuntimeError("no home")), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = self.fence(lambda: 9)
        self.assertEqual(rc, 9)

    def test_environment_and_cache_are_restored_and_the_root_is_removed(self) -> None:
        names = ("TEMP", "TMP", "TMPDIR", quota_meter.CACHE_DIR_ENV)
        for name in ("TMPDIR", quota_meter.CACHE_DIR_ENV):  # 原本沒設的，結束後必須回到「沒設」
            os.environ.pop(name, None)  # 而不是空字串
        before = {n: os.environ.get(n) for n in names}
        cache = tempfile.tempdir
        seen: dict[str, Path] = {}

        def _run() -> int:
            seen["root"] = Path(tempfile.gettempdir())
            if seen["root"].parent != self.real:  # 圍籬沒生效：不得替它把垃圾寫進真實 TEMP
                return 0
            leaf = seen["root"] / "deep" / "er"
            leaf.mkdir(parents=True)
            readonly = leaf / "ro.txt"
            readonly.write_text("x", encoding="utf-8")
            os.chmod(readonly, stat.S_IREAD)  # Windows 唯讀檔（git 物件同形態）會擋 rmtree
            return 0

        self._fenced(_run)
        self.assertEqual(seen["root"].parent, self.real, "圍籬沒生效：TEMP 沒指向隔離根")
        self.assertEqual({n: os.environ.get(n) for n in names}, before)
        self.assertEqual(tempfile.tempdir, cache, "tempfile 快取沒還原")
        self.assertFalse(seen["root"].exists(), "跑完隔離根沒清掉（含巢狀目錄與唯讀檔）")

    def test_a_raising_run_still_restores_and_cleans_then_propagates(self) -> None:
        before = dict(os.environ)
        seen: dict[str, Path] = {}

        def _boom() -> int:
            seen["root"] = Path(tempfile.gettempdir())
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            self._fenced(_boom)
        self.assertEqual(dict(os.environ), before)
        self.assertFalse(seen["root"].exists())

    def test_nested_fences_restore_each_layer_and_clean_each_root(self) -> None:
        """DEF-200-446：runner 圍籬在外、模組圍籬在內是真實形態——內層必須建在外層隔離根之下，
        各還各的：內層出場時外層仍在，外層出場才回到原本（含原本沒設的快取變數）。"""
        lifecycle = run_root_unittests.sentinel_lifecycle
        os.environ.pop(quota_meter.CACHE_DIR_ENV, None)
        outer = lifecycle.fence_enter(self.real)
        inner = lifecycle.fence_enter()
        outer_root, inner_root = Path(outer["root"].name), Path(inner["root"].name)
        self.assertEqual(inner_root.parent, outer_root, "內層沒建在外層隔離根之下")
        lifecycle.fence_exit(inner)
        self.assertEqual(Path(os.environ[quota_meter.CACHE_DIR_ENV]), outer_root)
        self.assertEqual(Path(tempfile.gettempdir()), outer_root, "內層出場把外層也拆了")
        self.assertFalse(inner_root.exists())
        lifecycle.fence_exit(outer)
        self.assertNotIn(quota_meter.CACHE_DIR_ENV, os.environ)
        self.assertFalse(outer_root.exists())

    def test_the_fence_also_pins_the_durable_trace_dir_so_unload_records_stay_inside(self) -> None:
        """DEF-200-455 複審鏡 A D-01：`record_unload` 刻意以 passwd 家目錄落點、不吃隔離 HOME，
        圍籬因此必須顯式把持久痕跡目錄指進隔離根，否則 fixture 的卸載列會寫進真實 traces。
        紅面＝退回只釘快取的舊清單時，痕跡目錄逃出隔離根。"""
        lifecycle = run_root_unittests.sentinel_lifecycle
        env_name = lifecycle.endurance_env.TRACE_DIR_ENV
        os.environ.pop(env_name, None)
        handle = lifecycle.fence_enter(self.real)
        try:
            root = Path(handle["root"].name)
            traces = root / "traces"  # 與 TEMP 分住：讀取端第二候選 gettempdir() 不得讀到痕跡
            self.assertEqual(Path(os.environ[env_name]), traces, "圍籬沒把持久痕跡目錄指進隔離根")
            inside = lifecycle.endurance_env.uid_trace_dir()
            self.assertEqual(inside, traces, f"卸載痕跡目錄 {inside} 不在隔離根內")
            self.assertTrue(lifecycle.endurance_env.record_unload(
                "bootout", "AutoSDD_Sentinel_fence_probe", reason="fence-probe"))
            self.assertTrue((traces / lifecycle.endurance_env.UNLOAD_TRACE_NAME).exists())
        finally:
            lifecycle.fence_exit(handle)
        self.assertNotIn(env_name, os.environ)
        handle = lifecycle.fence_enter(self.real)
        try:
            os.environ.pop(env_name, None)  # 圍籬內測試常清空環境：靠行程 tempdir 仍認得隔離根
            self.assertEqual(lifecycle.endurance_env.uid_trace_dir(),
                             Path(handle["root"].name) / "traces",
                             "環境被清掉時痕跡目錄逃出隔離根（tempdir 前綴偵測失效）")
        finally:
            lifecycle.fence_exit(handle)
        # 紅面＝兩道保護都不在（圍籬沒釘痕跡目錄 ＋ 沒有 tempdir 前綴後備）⇒ 痕跡逃出隔離根
        with mock.patch.object(lifecycle.endurance_env, "FENCE_PREFIX", "zz_never_"):
            handle = lifecycle.fence_enter(self.real)
            try:
                os.environ.pop(env_name, None)  # 模擬「圍籬沒釘」
                escaped = lifecycle.endurance_env.uid_trace_dir()
                self.assertNotIn(Path(handle["root"].name), (escaped, *escaped.parents),
                                 "紅面失效：兩道保護都拿掉竟也關得住")
            finally:
                lifecycle.fence_exit(handle)

    def test_an_out_of_order_exit_is_named_and_never_strands_the_environment(self) -> None:
        """後進先出被打破（外層先出場）不得靜默：⚠️ 點名「亂序」；內層之後才出場也不得把環境
        寫回已被外層一併刪掉的目錄——最終仍回到最初值。"""
        names = ("TEMP", "TMP", "TMPDIR", quota_meter.CACHE_DIR_ENV)
        before, cache = {n: os.environ.get(n) for n in names}, tempfile.tempdir
        lifecycle = run_root_unittests.sentinel_lifecycle
        outer, inner = lifecycle.fence_enter(self.real), lifecycle.fence_enter()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lifecycle.fence_exit(outer)
            lifecycle.fence_exit(inner)
        self.assertIn("亂序", err.getvalue())
        self.assertEqual({n: os.environ.get(n) for n in names}, before)
        self.assertEqual(tempfile.tempdir, cache)

    def test_drifted_real_pace_files_are_named_with_their_kind_and_rc_is_untouched(self) -> None:
        changed = self.real / pace_contract.CONTRACT_NAME
        untouched = self.real / "autosdd_pace_fable.json"
        vanished = self.real / "autosdd_pace_sonnet.json"
        for path in (changed, untouched, vanished):
            path.write_text('{"cap": 4}', encoding="utf-8")

        def _escape() -> int:  # 模擬某個測試繞過隔離、直接動真實 TEMP
            changed.write_text('{"cap": 0}', encoding="utf-8")
            (self.real / "autosdd_pace_opus.json").write_text("{}", encoding="utf-8")
            vanished.unlink()
            return 7

        rc, out = self._fenced(_escape)
        self.assertEqual(rc, 7, "圍籬是 advisory：內層 rc 必須原樣穿透")
        self.assertIn("❌", out)
        self.assertIn(f"{changed.name}（變更）", out)
        self.assertIn("autosdd_pace_opus.json（新增）", out)
        self.assertIn(f"{vanished.name}（消失）", out)
        self.assertNotIn(untouched.name, out, "沒變動的兄弟檔不得被點名")
        self.assertIn("真實 session", out, "『也可能是真 session 自己跑了 --pace』那句不得被刪")

    def test_a_clean_run_prints_one_green_line_and_ignores_unwatched_files(self) -> None:
        (self.real / "autosdd_pace.json").write_text('{"cap": 4}', encoding="utf-8")

        def _quiet() -> int:  # 真 session 本來就會動 quota 快取：不在判準射程，不得報
            (self.real / "autosdd_quota.json").write_text("{}", encoding="utf-8")
            return 0

        rc, out = self._fenced(_quiet)
        self.assertEqual(rc, 0)
        self.assertNotIn("❌", out)
        self.assertIn("✅", out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)

    def test_an_uncreatable_root_degrades_to_unfenced_with_a_warning(self) -> None:
        before = dict(os.environ)
        seen: list[dict[str, str]] = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = self.fence(lambda: seen.append(dict(os.environ)) or 3,
                            real_tmp=self.real / "no_such_dir")
        self.assertEqual(rc, 3, "量測器故障不得改變 run() 的 rc")
        self.assertEqual(seen, [before], "建不起隔離根時不得半套改環境")
        self.assertIn("⚠️", err.getvalue())

    def test_a_root_that_survives_cleanup_is_reported_and_not_claimed_clean(self) -> None:
        class _Stuck:  # 清不掉的隔離根（殘存行程握著檔案的替身）：cleanup 是空的
            def __init__(self, **kwargs: str) -> None:
                self.name = tempfile.mkdtemp(prefix="stuck_", dir=kwargs["dir"])

            def cleanup(self) -> None:
                pass

        with mock.patch.object(tempfile, "TemporaryDirectory", _Stuck):
            rc, out = self._fenced(lambda: 0)
        self.assertEqual(rc, 0, "清不乾淨只出聲，不改 rc")
        self.assertIn("⚠️", out)
        self.assertNotIn("已建立並清除", out, "沒清乾淨卻宣稱已清除＝說謊的綠燈")

    def test_parallel_workers_inherit_the_fenced_temp(self) -> None:
        """worker 由 `run_parallel()` 以 `dict(os.environ)` 複本 Popen：圍籬須在其之前改環境。
        哪天 `child_env` 改成白名單本格即紅——否則 worker 靜默回寫真實 TEMP。"""
        parallel_shard = run_root_unittests.parallel_shard

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        ok_payload = json.dumps({"testsRun": 1, "skipped": [], "errors": [], "failures": [],
                                 "unexpectedSuccesses": []})
        inner = _fake_shard_procs(["never"], "", ok_payload)
        envs: list = []

        def fake_popen(argv, **kwargs):
            envs.append(kwargs.get("env"))
            return inner(argv, **kwargs)

        def _run() -> int:
            with mock.patch.object(parallel_shard, "worker_count", return_value=1), \
                    mock.patch.object(parallel_shard.subprocess, "Popen",
                                      side_effect=fake_popen):
                result = parallel_shard.run_parallel(
                    unittest.TestSuite([_Case("test_ok")]),
                    Path(__file__).resolve().parent, {"tests.mod_ok": 1})
            return 0 if result.wasSuccessful() else 1

        rc, _ = self._fenced(_run)
        self.assertEqual(rc, 0)
        self.assertEqual(len(envs), 1, "worker 沒被 Popen 出來")
        for name in ("TEMP", "TMP", "TMPDIR", quota_meter.CACHE_DIR_ENV):
            self.assertEqual(Path(envs[0][name]).parent, self.real,
                             f"worker 的 {name} 不在隔離根 ⇒ 圍籬到不了 worker")

    def test_main_runs_the_suite_inside_temp_fence_inside_leak_fence(self) -> None:
        """接線鎖（AST，同 `test_main_is_wrapped_by_the_leak_fence`）：`temp_fence` 包住
        `run_with_floor` 且在 `leak_fence` **內層**——`leak_fence` 的 `$TMPDIR` 新增差集量真實
        TEMP，圍籬生效時該為零；放外層量的是隔離根，會把每個測試寫的檔誤報成新增。"""
        tree = ast.parse(Path(run_root_unittests.__file__).read_text(encoding="utf-8"))
        main_fn = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == "main")
        last = main_fn.body[-1]
        self.assertIsInstance(last, ast.Return, "main() 最後一句不是 return（結構被改了）")

        def _calls(root: ast.AST, attr: str) -> list[ast.Call]:
            return [n for n in ast.walk(root)
                    if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == attr]

        leak = _calls(last, "leak_fence")
        self.assertTrue(leak, "main() 找不到 leak_fence(...) 呼叫")
        fence = _calls(leak[0], "temp_fence")
        self.assertTrue(fence, "temp_fence 不在 leak_fence 內層——全套沒被圍籬包住（DEF-200-444）")
        self.assertEqual(getattr(getattr(fence[0].func, "value", None), "id", None),
                         "sentinel_lifecycle")
        self.assertTrue(
            any(getattr(n.func, "id", None) == "run_with_floor"
                for n in ast.walk(fence[0]) if isinstance(n, ast.Call)),
            "run_with_floor 沒被 temp_fence 包住")

    def test_watch_glob_matches_the_pace_contract_names_but_not_staging_files(self) -> None:
        """字面相等鎖：`pace_contract.CONTRACT_NAME` 改名而圍籬沒跟上，比對面就靜默瞎掉，
        而失敗表徵與「零變動」的 ✅ 完全相同。"""
        glob = run_root_unittests.sentinel_lifecycle.REAL_TEMP_WATCH_GLOB
        canonical = Path(pace_contract.CONTRACT_NAME)
        for name in (canonical.name, f"{canonical.stem}_fable{canonical.suffix}"):
            self.assertTrue(fnmatch.fnmatch(name, glob), f"{name} 不在圍籬的比對面")
        self.assertFalse(fnmatch.fnmatch(f"{canonical.name}.4242.tmp", glob),
                         "`write()` 的 staging 暫存檔（.tmp）不得被當成契約檔")


#: DEF-200-446：會碰配速契約寫端的 `(模組, 函式)`；模組名只比點分名的最後一段（容許相對匯入）。
_PACE_WRITERS = {("quota_gate", "pace_report"), ("ruling_io", "pace_report"),
                 ("quota_gate", "run_pace"),
                 ("quota_gate", "main"), ("pace_contract", "write"),
                 ("quota_meter", "write_cache"), ("session_resume_planner", "main")}


def _calls_pace_writer(source: str) -> bool:
    """`source` 有沒有一個**呼叫**解析到 `_PACE_WRITERS`：先以 import 表還原別名（`import X as Y`
    ⇒ Y:X；`from X import f as g` ⇒ g:X.f），再取點分呼叫目標的最後兩段比對。

    盲區：子行程腳本字串、`getattr`／`runpy`／`importlib` 動態取用、經 helper 拿到的模組物件
    （`m = _meter(); m.write_cache()`）、實例屬性轉手都看不見；docstring／註解／字串常數提到
    這些名字不算（算了，本鎖自己的名單與自證原始碼會把本檔判成寫端）。"""
    tree, alias = ast.parse(source), {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            alias.update({a.asname: a.name for a in n.names if a.asname})
        elif isinstance(n, ast.ImportFrom):  # 相對匯入的 `module` 可為空，取尾兩段時無妨
            alias.update({a.asname or a.name: f"{n.module or ''}.{a.name}" for a in n.names})
    calls = (ast.unparse(n.func).partition(".") for n in ast.walk(tree) if isinstance(n, ast.Call))
    return any(tuple(".".join(filter(None, (alias.get(head, head), rest))).split(".")[-2:])
               in _PACE_WRITERS for head, _, rest in calls)


def _module_fence_problems(source: str, name: str) -> list[str]:
    """寫端模組必須定義 `setUpModule`（體內**呼叫** `fence_enter`）與 `tearDownModule`（體內
    **呼叫** `fence_exit`）；非寫端回 `[]`。只引用不呼叫（`x = SL.fence_enter`）不算；只認頂層
    `def`：以別名或賦值掛上的 fixture 看不見。"""
    if not _calls_pace_writer(source):
        return []
    fixtures = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
    return [f"{name}: 寫端模組缺 {fixture}（體內須呼叫 {primitive}）"
            for fixture, primitive in (("setUpModule", "fence_enter"),
                                       ("tearDownModule", "fence_exit"))
            if fixture not in fixtures or not any(
                isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] == primitive
                for n in ast.walk(fixtures[fixture]))]


class TestWriterModulesDeclareTheModuleFence(unittest.TestCase):
    """DEF-200-446：`temp_fence` 只罩經 runner 的全套，單模組直跑不經它——一小時內三次把真實
    配速檔改寫成夾具值，而 DEF-200-445 修後引擎在 TTL 內真的讀得到。家族鎖綁的是「會碰配速
    契約寫端」這個性質（不是今天有沒有真的寫出去）：該類模組必須在模組層自帶
    `setUpModule`／`tearDownModule`，並與全套共用 `sentinel_lifecycle` 的進出原語。"""

    _WRITER = "import quota_gate as qg\n\n\ndef test_x():\n    qg.pace_report(1)\n\n\n"
    _ENTER = "def setUpModule():\n    {}\n\n\n"
    _EXIT = "def tearDownModule():\n    SL.fence_exit(HANDLES.pop())\n"

    def test_fixtures_must_call_the_fence_primitives(self) -> None:
        """對照組（接好圍籬＝乾淨）加三種注入：缺 `setUpModule`／有它卻不呼叫原語（真實的坑：
        模組早有 `setUpModule` 釘別的東西）／只引用不呼叫（`kept = SL.fence_enter`）＝都沒進場。"""
        for label, enter, expected in (
                ("接好", self._ENTER.format("HANDLES.append(SL.fence_enter())"), 0),
                ("只釘別的", self._ENTER.format("pin()"), 1),
                ("只引用", self._ENTER.format("kept = SL.fence_enter"), 1), ("缺 setUp", "", 1)):
            with self.subTest(label):
                problems = _module_fence_problems(self._WRITER + enter + self._EXIT, "m")
                self.assertEqual(len(problems), expected, problems)
                self.assertTrue(all("setUpModule" in p for p in problems), problems)

    def test_writer_detection_resolves_aliases_and_ignores_text_and_homonyms(self) -> None:
        """別名不得逃過判準（`planner.main(["--pace"])` 正是 cbg 現行寫法）；反向：同名別名指向
        別的模組、docstring／字串提到寫端名字都不是寫端——判準看解析後的 `(模組, 函式)` 呼叫。"""
        for source, is_writer in (
                ("import session_resume_planner as planner\nplanner.main(['--pace'])\n", True),
                ("import pace_contract as pc\npc.write(1)\n", True),
                ("from quota_gate import pace_report as pr\npr()\n", True),
                ("import other as qg\nqg.pace_report()\n", False),
                ('"""說明 pace_report( 與 PC.write( 。"""\nNAME = "qg.main("\n', False)):
            with self.subTest(source=source):
                self.assertIs(_calls_pace_writer(source), is_writer)

    def test_every_writer_module_on_disk_declares_the_fence(self) -> None:
        """現況：全部 `tools/tests` 模組。寫端清單另釘＝已知十支（不多不少）：認不出任何寫端
        （分母 0）時不得以「零問題」假綠，多認出的也要被看見而不是默默多一支。"""
        problems, writers = [], set()
        for path in sorted(Path(__file__).resolve().parent.glob("test_*.py")):
            source = path.read_text(encoding="utf-8")
            problems += _module_fence_problems(source, path.name)
            if _calls_pace_writer(source):
                writers.add(path.name)
        self.assertEqual(problems, [], "寫端測試模組沒接模組級圍籬 ⇒ 單模組直跑改寫真實配速契約。"
                         "修法：模組層加 setUpModule／tearDownModule，以後進先出的 handle 堆疊"
                         "呼叫 sentinel_lifecycle 的 fence_enter／fence_exit"
                         "（範本見 test_quota_policy.py）")
        self.assertEqual(writers, {"test_context_budget_guard.py", "test_quota_policy.py",
                                   "test_wake_chain_halt_r278.py", "test_quota_reconcile_gap.py",
                                   "test_sentinel_tick_e2e_r145.py", "test_quota_burndown.py",
                                   "test_sessionctl_watch.py",  # DEF-200-607：watch 預種額度快取
                                   "test_sched_isolation.py",  # R218-B：呼叫 planner.main，已接圍籬
                                   "test_sessionctl_watchlock.py",  # 已接模組級圍籬
                                   "test_sessionctl_qv.py"},  # WP-QV：寫配速契約，已接圍籬
                         "偵測器認出的寫端不是已知十支（認不出＝分母 0 假綠；多認出＝先看是不是"
                         "誤判，真的新寫端接好圍籬後把檔名加進本集合）")


class ParallelFallbackToSequentialTest(unittest.TestCase):
    """DEF-200-274：`worker_count()` 算出 1（如 `AUTOSDD_PARALLEL_TESTS_WORKERS=1` 或單核心預設）
    時走 subprocess 架構零平行效益、純損耗——鎖住『此時退回序列路徑、不呼叫 `run_parallel()`』，
    不管 `parallel_mode()` 是什麼（判斷式見 `ShouldRunParallelDecisionTest`）。"""

    def test_worker_count_one_never_calls_run_parallel(self) -> None:
        mod_name = "test_fixture_parallel_fallback"
        self.addCleanup(lambda: sys.modules.pop(mod_name, None))
        with tempfile.TemporaryDirectory(prefix="rru_fallback_") as td:
            d = Path(td)
            (d / f"{mod_name}.py").write_text(
                "import unittest\n\n\n"
                "class Dummy(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            ps = run_root_unittests.parallel_shard
            with mock.patch.object(ps, "worker_count", return_value=1), \
                 mock.patch.object(
                     ps, "run_parallel",
                     side_effect=AssertionError(
                         "run_parallel 不該在 worker_count()==1 時被呼叫——零平行效益、純損耗")
                 ) as mocked_run_parallel, \
                 mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
                rc = run_root_unittests.run_with_floor(d, min_tests=1)
        mocked_run_parallel.assert_not_called()
        self.assertEqual(rc, 0, "序列路徑（TextTestRunner）應正常執行單一通過測試並回傳 0")


class WorkerCountFormulaTest(unittest.TestCase):
    """直接呼叫真正的 `worker_count(cpu_count=N)` 斷言公式（DEF-200-274 第八輪：此前全被
    mock 掉、零覆蓋）；DEF-200-289 起 headless 不再 `-1`，故每支顯式拔掉兩個 env 走互動分支；
    DEF-200-327 起 setUp 釘死 `_detect_physical_count()` 回 None，維持既有斷言語意。
    史料：CrossPlatform_Guard_Line_History.md〈WorkerCountFormulaTest WHY（2026-09-19 搬遷）〉。"""

    def setUp(self) -> None:
        ps = run_root_unittests.parallel_shard
        patcher = mock.patch.object(ps.cpu_budget, "_detect_physical_count", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _force_interactive_env(self) -> None:
        """把 `GITHUB_ACTIONS`／`AUTOSDD_CPU_HEADLESS` 拔掉，確保走互動公式分支。"""
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ.pop("AUTOSDD_CPU_HEADLESS", None)

    def test_formula_across_cpu_counts(self) -> None:
        ps = run_root_unittests.parallel_shard
        # cap 現查 tools/lib/cpu_budget.py（本檔不複寫數字）。
        cases = {0: 1, 1: 1, 2: 1, 9: 8, 10: 9, 100: 18}  # 100 案例被 CAP=18 夾住
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ps._ENV_WORKERS, None)  # 清掉本機 shell profile 可能殘留的覆寫
            self._force_interactive_env()
            for cpu, expected in cases.items():
                self.assertEqual(
                    ps.worker_count(cpu_count=cpu), expected,
                    f"cpu_count={cpu} 應得 {expected}（互動公式 max(1, min(CAP, cpu-1))）")

    def test_workers_env_override_wins_over_formula(self) -> None:
        ps = run_root_unittests.parallel_shard
        with mock.patch.dict(os.environ, {ps._ENV_WORKERS: "3"}, clear=False):
            self.assertEqual(
                ps.worker_count(cpu_count=100), 3,
                "合法正整數覆寫應勝過公式，即使公式本會算出更大的值")

    def test_invalid_override_values_fall_back_to_formula(self) -> None:
        ps = run_root_unittests.parallel_shard
        for bad in ("0", "-5", "abc"):
            with mock.patch.dict(os.environ, {ps._ENV_WORKERS: bad}, clear=False):
                self._force_interactive_env()
                self.assertEqual(
                    ps.worker_count(cpu_count=9), 8,
                    f"非法覆寫值 {bad!r} 應退回互動預設公式，不應讓平行模式整支炸掉")

    def test_none_cpu_count_uses_real_os_cpu_count_within_bounds(self) -> None:
        """`cpu_count=None` 時走真的 `os.cpu_count()`——不斷言精確值（該值隨執行機器
        核心數而變），只斷言落在公式的值域 `[1, CAP]` 內（cap 現查 cpu_budget.py，
        本檔不複寫數字；headless／互動兩分支的 cap 相同，此處無需固定分支）。"""
        ps = run_root_unittests.parallel_shard
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ps._ENV_WORKERS, None)
            result = ps.worker_count(cpu_count=None)
        self.assertGreaterEqual(result, 1)
        self.assertLessEqual(result, ps.cpu_budget._CAP)


class ShouldRunParallelDecisionTest(unittest.TestCase):
    """DEF-200-274 第九輪 D1：`parallel_shard.should_run_parallel()` 三條件的真值表
    ——P1 根治的機械化：`test_synthetic_tree_always_sequential_regardless_of_mode`
    是核心斷言（合成樹無論 mode 為何一律序列，即使殼層殘留 `AUTOSDD_PARALLEL_
    TESTS=1`）。"""

    def _real_and_synthetic(self):
        ps = run_root_unittests.parallel_shard
        real = run_root_unittests._TESTS_DIR
        synthetic = real.parent  # tools/ 本身必不等於 tools/tests
        return ps, real, synthetic

    def test_off_forces_sequential_even_on_real_tree_with_many_workers(self) -> None:
        ps, real, _synthetic = self._real_and_synthetic()
        with mock.patch.dict(os.environ, {ps._ENV_ON: "0"}, clear=False):
            self.assertFalse(ps.should_run_parallel(real, real, workers=8))

    def test_on_and_auto_agree_on_real_tree_with_many_workers(self) -> None:
        ps, real, _synthetic = self._real_and_synthetic()
        for raw in (None, "1", "garbage"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {}, clear=False):
                    if raw is None:
                        os.environ.pop(ps._ENV_ON, None)
                    else:
                        os.environ[ps._ENV_ON] = raw
                    self.assertTrue(
                        ps.should_run_parallel(real, real, workers=8),
                        f"raw={raw!r} 應與顯式 '1' 收斂成 True（auto 與 on 一致）")

    def test_synthetic_tree_always_sequential_regardless_of_mode(self) -> None:
        """P1 核心斷言：合成樹無論 `AUTOSDD_PARALLEL_TESTS` 為何值都必須序列。"""
        ps, _real, synthetic = self._real_and_synthetic()
        for raw in ("1", None):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {}, clear=False):
                    if raw is None:
                        os.environ.pop(ps._ENV_ON, None)
                    else:
                        os.environ[ps._ENV_ON] = raw
                    self.assertFalse(
                        ps.should_run_parallel(synthetic, run_root_unittests._TESTS_DIR, workers=8),
                        f"raw={raw!r} 時合成樹仍必須被判為序列——這正是 P1 的核心修復")

    def test_workers_le_1_forces_sequential_regardless_of_mode(self) -> None:
        ps, real, _synthetic = self._real_and_synthetic()
        for raw in ("1", None):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {}, clear=False):
                    if raw is None:
                        os.environ.pop(ps._ENV_ON, None)
                    else:
                        os.environ[ps._ENV_ON] = raw
                    self.assertFalse(ps.should_run_parallel(real, real, workers=1))


class RunWithFloorNeverParallelizesSyntheticTreeTest(unittest.TestCase):
    """端到端：`run_with_floor()` 對合成目錄、即使殼層設了
    `AUTOSDD_PARALLEL_TESTS=1`，也不觸發 `run_parallel()`（P1 根治的整合驗證，
    補上 `ShouldRunParallelDecisionTest` 的純函式覆蓋）。"""

    def test_synthetic_tree_with_env_forced_on_never_calls_run_parallel(self) -> None:
        mod_name = "test_fixture_p1_synthetic_guard"
        self.addCleanup(lambda: sys.modules.pop(mod_name, None))
        with tempfile.TemporaryDirectory(prefix="rru_p1_") as td:
            d = Path(td)
            (d / f"{mod_name}.py").write_text(
                "import unittest\n\n\nclass Dummy(unittest.TestCase):\n"
                "    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            ps = run_root_unittests.parallel_shard
            with mock.patch.dict(os.environ, {ps._ENV_ON: "1"}, clear=False), \
                 mock.patch.object(ps, "worker_count", return_value=8), \
                 mock.patch.object(
                     ps, "run_parallel",
                     side_effect=AssertionError("run_parallel 不該被合成樹觸發"),
                 ) as mocked, \
                 mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
                rc = run_root_unittests.run_with_floor(d, min_tests=1)
        mocked.assert_not_called()
        self.assertEqual(rc, 0)


class ReportWindowsNativeSkipsTest(unittest.TestCase):
    """R43 Architect P1（DEF-101-348 方向①）：`[WINDOWS-NATIVE-ONLY]` 標籤的 skip
    必須從一般 `skipped=N` 摘要中被獨立點名，不能混在裡面看不出來。"""

    def _run_fixture(self, tagged_condition: bool, plain_condition: bool):
        class _Dummy(unittest.TestCase):
            @unittest.skipUnless(tagged_condition, "[WINDOWS-NATIVE-ONLY] 僅原生 Windows 才具驗證價值")
            def test_tagged(self):
                pass

            @unittest.skipUnless(plain_condition, "本機缺某工具，一般性 skip")
            def test_plain(self):
                pass

            def test_always_runs(self):
                self.assertTrue(True)

        suite = unittest.TestLoader().loadTestsFromTestCase(_Dummy)
        result = unittest.TestResult()
        suite.run(result)
        return result

    def test_tagged_skip_is_singled_out(self):
        result = self._run_fixture(tagged_condition=False, plain_condition=True)
        tagged_ids = run_root_unittests.windows_native_skips(result)
        self.assertEqual(len(tagged_ids), 1)
        self.assertIn("test_tagged", tagged_ids[0])

    def test_plain_skip_is_not_flagged(self):
        result = self._run_fixture(tagged_condition=True, plain_condition=False)
        tagged_ids = run_root_unittests.windows_native_skips(result)
        self.assertEqual(tagged_ids, [], "一般性 skip（無標籤）不應被誤標為 Windows 專屬未驗證")

    def test_no_skips_reports_empty(self):
        result = self._run_fixture(tagged_condition=True, plain_condition=True)
        tagged_ids = run_root_unittests.windows_native_skips(result)
        self.assertEqual(tagged_ids, [])

    # ── DEF-101-510：反方向的可見度 ───────────────────────────────────
    # 上面三支鎖的是「標籤 skip 要被獨立點名」；真 Windows 11 實機量到 11 支 skip 全部無標籤，
    # 其中兩支是真正的覆蓋損失——故補鎖「未標籤的 skip 也必須連理由一起被印出來」。

    def test_reporters_are_actually_wired_into_run_with_floor(self):
        """QA-R59-02：單元測了但**沒接線**是本 repo 最常見的假綠形狀。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§81。"""
        src = inspect.getsource(run_root_unittests.run_with_floor)
        for fn in ("report_windows_native_skips(result)", "report_all_skips(result)"):
            self.assertIn(
                fn, src,
                f"run_with_floor 未呼叫 {fn}——reporter 存在但沒接線，"
                f"等於沒有（DEF-101-510／QA-R59-02）",
            )

    def test_all_skips_includes_untagged_with_reason(self):
        result = self._run_fixture(tagged_condition=False, plain_condition=False)
        entries = run_root_unittests.all_skips(result)
        self.assertEqual(len(entries), 2, "全部 skip 都要在清單裡（含未標籤者）")
        by_reason = {tid: reason for tid, reason in entries}
        plain = [t for t in by_reason if "test_plain" in t]
        self.assertEqual(len(plain), 1, "未標籤的一般性 skip 必須被納入")
        self.assertIn(
            "本機缺某工具", by_reason[plain[0]],
            "必須連 skip 理由一起回傳——只有 id 無法判斷是平台語意還是環境降級",
        )

    def test_report_all_skips_prints_untagged_entries(self):
        result = self._run_fixture(tagged_condition=True, plain_condition=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            entries = run_root_unittests.report_all_skips(result)
        out = buf.getvalue()
        self.assertEqual(len(entries), 1)
        self.assertIn("test_plain", out, "未標籤 skip 的 id 必須出現在輸出裡")
        self.assertIn("本機缺某工具", out, "未標籤 skip 的理由必須出現在輸出裡")
        self.assertIn("[未標籤]", out, "須標示該筆未帶 WINDOWS-NATIVE-ONLY 標籤")

    def test_report_all_skips_is_silent_when_nothing_skipped(self):
        """零 skip 時不得產生噪音——常亮輸出會退化成背景雜訊（同 MIN_TESTS
        兩層門檻設計對「常亮警告」的既有判斷）。"""
        result = self._run_fixture(tagged_condition=True, plain_condition=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            entries = run_root_unittests.report_all_skips(result)
        self.assertEqual(entries, [])
        self.assertEqual(buf.getvalue(), "")

    def test_all_skips_is_pure_no_stdout(self):
        """比照 `windows_native_skips` 的既有紀律（R43 二審 SA）：純函式不得有列印
        副作用，否則本檔自測時會把 fixture 的假 id 印進真實終端混淆複審者。"""
        result = self._run_fixture(tagged_condition=False, plain_condition=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_root_unittests.all_skips(result)
        self.assertEqual(buf.getvalue(), "")



class UntaggedWindowsLikeSkipsTest(unittest.TestCase):
    """R67-F11：`[WINDOWS-NATIVE-ONLY]` **標籤完整性**前瞻鎖。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈UntaggedWindowsLikeSkipsTest WHY（低報 33% 的實測）〉。
    """

    def _result_with_skips(self, *skips: tuple[str, str]) -> unittest.TestResult:
        """用 `_ErrorHolder` 之外的最小假物件組出 `result.skipped`（不跑真測試）。"""
        class _T:
            def __init__(self, tid: str) -> None:
                self._tid = tid

            def id(self) -> str:
                return self._tid

        result = unittest.TestResult()
        result.skipped = [(_T(tid), reason) for tid, reason in skips]
        return result

    def test_untagged_windows_reason_is_flagged_with_the_matched_keyword(self) -> None:
        result = self._result_with_skips(
            ("m.C.test_x", "PATHEXT 解析語意與 Git for Windows bin\\bash.exe 僅在 Windows 重現"),
        )
        offenders = run_root_unittests.untagged_windows_like_skips(result, on_windows=False)
        self.assertEqual(len(offenders), 1, f"應抓到 1 筆漏標，實得：{offenders}")
        test_id, hit, reason = offenders[0]
        self.assertEqual(test_id, "m.C.test_x")
        self.assertIn(hit, run_root_unittests._WINDOWS_LIKE_SKIP_HINTS)
        self.assertIn("PATHEXT", reason, "必須連理由一起回報，否則讀者無從判斷該不該補標籤")

    def test_tagged_reason_is_not_flagged(self) -> None:
        """對照組：帶標籤者必須放行——否則補完標籤仍然紅，這道鎖就無法被滿足。"""
        result = self._result_with_skips(
            ("m.C.test_x", f"{run_root_unittests.WINDOWS_NATIVE_SKIP_TAG} 具名 Mutex 是 Windows 語意"),
        )
        self.assertEqual(
            run_root_unittests.untagged_windows_like_skips(result, on_windows=False), []
        )

    def test_unrelated_skip_is_not_flagged(self) -> None:
        """不得誤殺：與平台無關的一般性 skip 不能被要求補 Windows 標籤。"""
        result = self._result_with_skips(("m.C.test_x", "本機缺 docker daemon，一般性 skip"))
        self.assertEqual(
            run_root_unittests.untagged_windows_like_skips(result, on_windows=False), []
        )

    def test_on_windows_the_check_is_silent(self) -> None:
        """在原生 Windows 上必須整組閉嘴。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§82。"""
        result = self._result_with_skips(
            ("m.C.test_posix_only", "Windows 無 symlink 權限（WinError 1314），此測試僅 POSIX 有意義"),
        )
        self.assertEqual(
            run_root_unittests.untagged_windows_like_skips(result, on_windows=True), [],
            "Windows 平台上本檢查必須回空集合（反方向可見度由 report_all_skips 承接）",
        )
        self.assertEqual(
            len(run_root_unittests.untagged_windows_like_skips(result, on_windows=False)), 1,
            "同一份輸入在非 Windows 上必須被抓到——否則上一條斷言只是恆真",
        )

    def test_named_exemption_suppresses_a_false_positive(self) -> None:
        """逃生門：確實不是 Windows 專屬者可具名豁免（不接受整批略過的通用開關）。"""
        result = self._result_with_skips(("m.C.test_x", "需要 Windows 主開發機才有的 docker"))
        with mock.patch.dict(
            run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT,
            {"m.C.test_x": "測試用：本機 docker 供給問題，非平台語意"},
            clear=False,
        ):
            self.assertEqual(
                run_root_unittests.untagged_windows_like_skips(result, on_windows=False), []
            )

    def test_detector_is_pure_no_stdout(self) -> None:
        """比照 `windows_native_skips`／`all_skips` 既有紀律：純函式不得有列印副作用。"""
        result = self._result_with_skips(("m.C.test_x", "僅在 Windows 重現"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            run_root_unittests.untagged_windows_like_skips(result, on_windows=False)
        self.assertEqual(buf.getvalue(), "")

    def test_reporter_prints_offender_and_the_fix_instruction(self) -> None:
        result = self._result_with_skips(("m.C.test_x", "PATHEXT 語意僅在 Windows 成立"))
        buf = io.StringIO()
        # 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§83。
        with mock.patch.object(windows_skip_tags, "running_on_windows", lambda: False):
            with contextlib.redirect_stderr(buf):
                offenders = run_root_unittests.report_untagged_windows_like_skips(result)
        out = buf.getvalue()
        self.assertEqual(len(offenders), 1)
        self.assertIn("m.C.test_x", out, "必須逐支點名，否則讀者不知道要改哪一支")
        self.assertIn(run_root_unittests.WINDOWS_NATIVE_SKIP_TAG, out, "訊息須指出要補哪個標籤")
        self.assertIn("_WINDOWS_SKIP_TAG_EXEMPT", out, "訊息須指路逃生門，否則誤判時無路可走")

    def test_check_is_wired_into_run_with_floor_and_reds_the_run(self) -> None:
        """接線鎖 ＋ rc 鎖：單元測了但沒接線、或接線了但不改 rc，都是假綠。

        WHY 兩者都要驗：只 grep 原始碼（比照上面 `test_reporters_are_actually_wired_
        into_run_with_floor` 的既有手法）擋不住「有呼叫但回傳值被丟掉」；只驗 rc
        又無法指出是哪一段沒接。故兩條並列。
        """
        src = inspect.getsource(run_root_unittests.run_with_floor)
        self.assertIn(
            "report_untagged_windows_like_skips(result)", src,
            "run_with_floor 未呼叫漏標檢查——reporter 存在但沒接線，等於沒有",
        )
        self.assertIn(
            "not untagged", src,
            "漏標檢查的結果必須真的參與 rc 收斂，否則印了紅字卻照樣 rc=0（fail-open）",
        )

    def test_real_run_with_floor_reds_on_an_untagged_windows_skip(self) -> None:
        """端到端：合成一棵樹、內含一支未標籤的 Windows-only skip ⇒ `run_with_floor`
        必須 rc=1；補上標籤後同一棵樹 rc=0。**這就是常駐的缺陷注入對照組**。"""
        base = Path(tempfile.mkdtemp(prefix="rru_untagged_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        mod = "test_fixture_untagged_win_skip"
        self.addCleanup(lambda: sys.modules.pop(mod, None))
        template = textwrap.dedent(
            """\
            import unittest


            class Dummy(unittest.TestCase):
                def test_skipped(self):
                    self.skipTest("__REASON__")

                def test_ok(self):
                    self.assertTrue(True)
            """
        )
        untagged = "PATHEXT 解析語意僅在 Windows 重現"
        (base / f"{mod}.py").write_text(
            template.replace("__REASON__", untagged), encoding="utf-8"
        )
        # R72 起 `untagged_windows_like_skips` 住 `tools/lib/windows_skip_tags.py`，平台閘讀的是該
        # 模組的判定：patch 該模組的平台判定，不 patch 行程全域 `os.name`（pytest 載具下會讓合成樹
        # import 失敗、兩次 `run_with_floor` 都回 1）；真表自 R100 起非空，隔離它避免 stale 自檢誤
        # 判。沿革搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§49。  round-label-ok
        with mock.patch.object(windows_skip_tags, "running_on_windows", lambda: False), \
             mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc_untagged = run_root_unittests.run_with_floor(base, min_tests=2)
            sys.modules.pop(mod, None)
            (base / f"{mod}.py").write_text(
                template.replace(
                    "__REASON__", f"{run_root_unittests.WINDOWS_NATIVE_SKIP_TAG} {untagged}"
                ),
                encoding="utf-8",
            )
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc_tagged = run_root_unittests.run_with_floor(base, min_tests=2)
        self.assertEqual(rc_untagged, 1, "未標籤的 Windows-only skip 必須讓整輪 rc=1")
        self.assertEqual(rc_tagged, 0, "補上標籤後同一棵樹必須轉綠——否則本鎖無法被滿足")


class WindowsSkipTagExemptionSelfCheckTest(unittest.TestCase):
    """本輪：具名豁免表 `_WINDOWS_SKIP_TAG_EXEMPT` 的 stale／格式自檢。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§84。"""

    def _result_with_skips(self, *skips: tuple[str, str]) -> unittest.TestResult:
        class _T:
            def __init__(self, tid: str) -> None:
                self._tid = tid

            def id(self) -> str:
                return self._tid

        result = unittest.TestResult()
        result.skipped = [(_T(tid), reason) for tid, reason in skips]
        return result

    def test_an_exemption_that_suppresses_nothing_is_stale(self) -> None:
        """注入：豁免指向的站點**在本平台真的 skip 了**，卻在「當表是空的」重掃裡
        根本不會被判違規 ⇒ 必紅（reason 改寫／已補標籤，豁免已無壓制對象）。"""
        problems = windows_skip_tags.exemption_problems(
            {"m.C.test_gone": "R70 起改走別的路，暫時豁免"},
            flagged_without_exempt={},
            skipped_here={"m.C.test_gone"},
        )
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("stale", problems[0])

    def test_an_exemption_that_still_suppresses_something_is_accepted(self) -> None:
        """對照組：仍在壓住真違規的豁免必須放行，否則本鎖無法被滿足。"""
        self.assertEqual(
            windows_skip_tags.exemption_problems(
                {"m.C.test_x": "R70 複查：本機 docker 供給問題，非平台語意"},
                flagged_without_exempt={"m.C.test_x": "需要 Windows 主開發機才有的 docker"},
                skipped_here={"m.C.test_x"},
            ),
            [],
        )

    def test_an_exemption_is_not_stale_where_its_test_actually_ran(self) -> None:
        """🔴 DEF-200-233 迴歸鎖（macos-compat-ci 連續紅的真因，方向鎖不是門檻鎖）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§85。"""
        self.assertEqual(
            windows_skip_tags.exemption_problems(
                {"m.C.test_ran_here": "R100：reason 只是拿 Windows 做比較性陳述"},
                flagged_without_exempt={},          # 本平台沒 skip ⇒ 不可能在重掃結果裡
                skipped_here=set(),                 # ← 判準的分水嶺：它這次真的跑了
                known_ids={"m.C.test_ran_here"},    # 收集面仍有它 ⇒ 也不是改名／刪除
            ),
            [],
            "測試在本平台跑掉了不等於豁免過期——這正是 macos-compat-ci 那 7 筆假紅",
        )

    def test_an_exemption_whose_test_left_the_tree_is_stale_on_every_platform(self) -> None:
        """🔴 DEF-200-233 補位鎖：收窄 stale 面之後，「測試改名／刪除」不得因此變成永久豁免。

        這一面刻意**不分平台**（連 Windows 都說話，修前那裡整組早退），故豁免表的
        「只進不出」防線射程比修前更大，不是被放寬。
        """
        problems = windows_skip_tags.exemption_problems(
            {"m.C.test_renamed_away": "R100：曾經需要豁免"},
            known_ids={"m.C.test_something_else"},
        )
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("stale", problems[0])
        self.assertIn("收集面", problems[0], "訊息須說清楚是哪一種過期，否則讀者無從下手")

    def test_the_vanished_face_is_off_when_the_caller_has_no_collection_surface(self) -> None:
        """對照組：拿不到收集面（合成樹呼叫端）時消失面不判——否則整片假紅。"""
        self.assertEqual(
            windows_skip_tags.exemption_problems({"m.C.test_x": "R100：理由"}), [])

    def test_an_exemption_without_a_handover_round_is_flagged(self) -> None:
        """格式面：沒寫承接輪次的豁免＝沒有人負責拿掉它。"""
        problems = windows_skip_tags.exemption_problems(
            {"m.C.test_x": "本機 docker 供給問題，非平台語意"},
            flagged_without_exempt={"m.C.test_x": "需要 Windows 的 docker"},
        )
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("承接輪次", problems[0])

    def test_the_stale_face_is_off_when_the_detector_is_silent(self) -> None:
        """🔴 Scan-H⑥ 互鎖：偵測器在 Windows 上整組早退，此時不得判 stale。

        沒有這一條，Windows 上每一筆合法豁免都會被判 stale ＝整片假紅，而那個早退
        本身是對的（見 `untagged_windows_like_skips` 的 WHY）。
        """
        self.assertEqual(
            windows_skip_tags.exemption_problems(
                {"m.C.test_x": "R70 複查：非平台語意"}, flagged_without_exempt=None),
            [],
        )

    def test_the_live_table_passes_its_own_check(self) -> None:
        """現況自檢：活體表（讀 assert 當下的模組屬性，不快照）必須合格。"""
        self.assertEqual(
            windows_skip_tags.exemption_problems(
                windows_skip_tags._WINDOWS_SKIP_TAG_EXEMPT), [])

    def test_the_check_is_wired_into_the_runner_and_reds_the_run(self) -> None:
        """接線鎖 ＋ rc 鎖：單元測了卻沒接線、或接線了不改 rc，都是假綠。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§86。"""
        # R100：`clear=True`——真表非空，`clear=False` 會讓既有筆數疊進 `problems`。
        # DEF-200-233：注入的豁免必須指向**本次真的 skip 掉**的那一支，否則新判準（正確地）
        # 判它「本平台沒話可說」而回空——接線鎖會退化成恆綠。
        result = self._result_with_skips(("m.C.test_x", "一般性 skip，與平台無關"))
        buf = io.StringIO()
        with mock.patch.object(windows_skip_tags, "running_on_windows", lambda: False), \
             mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT,
                             {"m.C.test_x": "R70 暫時豁免"}, clear=True), \
             contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            problems = run_root_unittests.report_windows_skip_tag_exemption_problems(result)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("m.C.test_x", buf.getvalue(), "必須逐筆點名，否則讀者不知道刪哪一筆")

    def test_real_run_with_floor_reds_on_a_bad_exemption(self) -> None:
        """端到端常駐對照組：合成樹本身乾淨，只有豁免表壞掉 ⇒ rc 必須由 0 變 1。

        沒有這一支，「印了紅字卻照樣 rc=0」這種 fail-open 不會被任何東西看見。
        注入的是**格式面**（沒有承接輪次）——它不分平台，故本支在三個平台都說話。
        """
        base = Path(tempfile.mkdtemp(prefix="rru_exempt_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        mod = "test_fixture_clean_for_exempt"
        self.addCleanup(lambda: sys.modules.pop(mod, None))
        (base / f"{mod}.py").write_text(
            textwrap.dedent(
                """\
                import unittest


                class Dummy(unittest.TestCase):
                    def test_a(self):
                        self.assertTrue(True)

                    def test_b(self):
                        self.assertTrue(True)
                """
            ),
            encoding="utf-8",
        )
        # R100：真表自本輪起非空，隔離它避免合成樹被 stale 自檢誤判 rc=1。
        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), \
             mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
            rc_clean = run_root_unittests.run_with_floor(base, min_tests=2)
            with mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT,
                                 {"m.C.test_x": "沒有承接者的理由"}, clear=False):
                rc_bad = run_root_unittests.run_with_floor(base, min_tests=2)
        self.assertEqual(rc_clean, 0, "乾淨樹必須 rc=0——否則下一條比較沒有意義")
        self.assertEqual(rc_bad, 1, "豁免表壞掉時 rc 仍為 0 ⇒ 判準沒有接進 rc（fail-open）")

    def test_run_with_floor_really_hands_the_collection_surface_to_the_check(self) -> None:
        """🔴 DEF-200-233 接線鎖：`known_ids` 是消失面的**唯一**輸入，沒傳等於那一面不存在。

        判別力來源：注入的豁免指向一個**收集面裡沒有**的 id，而它同時**沒有** skip
        （合成樹根本不認識它）⇒ 只有拿到收集面的判準說得出話。runner 若漏傳
        `known_ids`，本支恆綠——那正是收窄 stale 面之後最容易靜默出現的退化。
        """
        base = Path(tempfile.mkdtemp(prefix="rru_exempt_known_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        mod = "test_fixture_clean_for_known_ids"
        self.addCleanup(lambda: sys.modules.pop(mod, None))
        (base / f"{mod}.py").write_text(
            textwrap.dedent(
                """\
                import unittest


                class Dummy(unittest.TestCase):
                    def test_a(self):
                        self.assertTrue(True)

                    def test_b(self):
                        self.assertTrue(True)
                """
            ),
            encoding="utf-8",
        )
        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), \
             mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT,
                             {"m.C.test_never_collected": "R108 複查：注入用"}, clear=True):
            rc = run_root_unittests.run_with_floor(base, min_tests=2)
        self.assertEqual(
            rc, 1,
            "豁免指向一個不在收集面裡的 test id，rc 仍為 0 ⇒ runner 沒把收集面傳給判準",
        )


class UnregisteredSkipTagVocabularyTest(unittest.TestCase):
    """本輪：`ALL_SKIP_TAGS` 的**成員檢查**（R76 §3 finding F3，當輪未修）。

    WHY：該常數此前只被用來「比對已知標籤」，沒有任何機械物反向問「這個看起來像
    標籤的字面有沒有登記過」⇒ 發明一個新標籤是零成本的，而後果是人看起來有標籤、
    機器看起來沒標籤，同一支 skip 在兩份報表上分類不一致。
    """

    def test_an_unregistered_tag_beyond_the_ratchet_is_flagged(self) -> None:
        """語料含存量那一筆（讓它對帳），另加一個未登記標籤 ⇒ 只該多出一筆問題。"""
        problems = windows_skip_tags.unregistered_tag_problems(
            ["[CARRIER-NO-DISCRIMINATION] 存量那一筆", "[TOOL-MISSING] ruff 不在 PATH"])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("[TOOL-MISSING]", problems[0])
        self.assertIn(windows_skip_tags.TOOL_ABSENCE_SKIP_TAG, problems[0],
                      "訊息須給出可行動的替代標籤，否則作者只能再發明一個")

    def test_registered_tags_and_untagged_reasons_are_accepted(self) -> None:
        """對照組：已登記標籤與完全沒有標籤的 reason 都不歸本判準管。"""
        self.assertEqual(
            windows_skip_tags.unregistered_tag_problems(
                [f"{tag} 說明" for tag in windows_skip_tags.ALL_SKIP_TAGS]
                + ["本機缺 docker daemon"]
                + ["句中提到 [SOME-MARKER] 但不在開頭"]
                + ["[CARRIER-NO-DISCRIMINATION] 存量那一筆"]),
            [],
        )

    def test_clearing_the_debt_also_speaks(self) -> None:
        """棘輪雙向：存量清掉而沒下修，訊息必須指名要改哪一個常數。"""
        problems = windows_skip_tags.unregistered_tag_problems([])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("_UNREGISTERED_TAG_DEBT", problems[0])

    def test_nonliteral_reasons_are_recovered_for_the_vocabulary_lock(self) -> None:
        """R79 的**非字面 reason** 抽取面（`nonliteral_skip_reason_prefixes`）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§87。"""
        source = textwrap.dedent(
            """\
            import unittest


            class C(unittest.TestCase):
                def test_a(self):
                    self.skipTest(f"[TOOL-MISSING] {tool} 不在 PATH")

                def test_b(self):
                    self.skipTest("[PG-CORPUS-STALE] " + why)

                def test_c(self):
                    self.skipTest("[TOOL-ABSENCE] 字面值，由另一面承接")
            """
        )
        got = windows_skip_tags.nonliteral_skip_reason_prefixes({"m.py": source})
        self.assertEqual(
            sorted(got), ["[PG-CORPUS-STALE] ", "[TOOL-MISSING] "],
            "f-string／串接的開頭標籤沒被抽出來（或字面值被重複計入）——"
            "前者讓已知違規繼續隱形，後者會污染另一面的對帳",
        )

    def test_the_two_populations_keep_separate_ledgers(self) -> None:
        """非字面那一面用**自己的**存量帳；新的未登記標籤照樣當場紅。

        WHY 分兩張帳：兩者是不同的量測母體，併表會讓其中一面的站點增減污染另一面的
        對帳（落地當回合實測：併表當場弄紅本類上面那三支合成語料測試）。
        """
        self.assertEqual(
            windows_skip_tags.unregistered_tag_problems(
                ["[TOOL-MISSING] x"], debt={"[TOOL-MISSING]": 1}),
            [],
        )
        problems = windows_skip_tags.unregistered_tag_problems(
            ["[TOOL-MISSING] x", "[BRAND-NEW-TAG] y"], debt={"[TOOL-MISSING]": 1})
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("[BRAND-NEW-TAG]", problems[0])


class StaticWindowsSkipTagScanTest(unittest.TestCase):
    """R72：`[WINDOWS-NATIVE-ONLY]` 標籤完整性的**靜態、跨平台**鎖。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈StaticWindowsSkipTagScanTest WHY（三道閘門同一個瞎點）〉。
    """

    _WIN_PRED = 'os.name == "nt"'

    @staticmethod
    def _real_tree_sources() -> dict[str, str]:
        """真實掃描面。pattern 刻意取 `run_root_unittests._PATTERN`（＝閘門的 discovery
        pattern）而非在測試裡另寫一份字面值——第二份字面值就是下一次漂移。"""
        return windows_skip_tags.read_test_sources(
            run_root_unittests._TESTS_DIR, run_root_unittests._PATTERN)

    def _src(self, decorator: str, condition: str, reason: str) -> dict[str, str]:
        """合成一份**最小可解析**的測試模組原始碼（不落磁碟、不執行）。"""
        return {
            "test_synthetic.py": textwrap.dedent(
                f"""\
                import os
                import unittest


                class Dummy(unittest.TestCase):
                    @unittest.{decorator}({condition}, {reason!r})
                    def test_x(self):
                        pass
                """
            )
        }

    def test_skipunless_windows_predicate_without_tag_is_flagged(self) -> None:
        offenders = windows_skip_tags.untagged_windows_skip_decorators(
            self._src("skipUnless", self._WIN_PRED, "PATHEXT 解析語意僅在 Windows 重現")
        )
        self.assertEqual(len(offenders), 1, f"應抓到 1 筆漏標，實得：{offenders}")
        label, hit, reason = offenders[0]
        self.assertIn("test_synthetic.py", label)
        self.assertIn("test_x", label, "必須點名到被裝飾者，否則讀者不知道要改哪一支")
        self.assertIn(hit, windows_skip_tags._WINDOWS_LIKE_SKIP_HINTS)
        self.assertIn("PATHEXT", reason, "必須連理由一起回報，否則無從判斷該不該補標籤")

    def test_skipif_windows_predicate_is_not_flagged(self) -> None:
        """🔴 本鎖的核心鑑別力：方向相反者**不得**被抓。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§88。"""
        self.assertEqual(
            windows_skip_tags.untagged_windows_skip_decorators(
                self._src("skipIf", self._WIN_PRED,
                          "Windows 無 symlink 權限，此測試僅 POSIX 有意義")
            ),
            [],
        )

    def test_tagged_reason_is_not_flagged(self) -> None:
        """對照組：補上標籤後必須轉綠——否則這道鎖無法被滿足。"""
        self.assertEqual(
            windows_skip_tags.untagged_windows_skip_decorators(
                self._src(
                    "skipUnless", self._WIN_PRED,
                    f"{windows_skip_tags.WINDOWS_NATIVE_SKIP_TAG} 具名 Mutex 是 Windows 語意",
                )
            ),
            [],
        )

    def test_unrelated_predicate_is_not_flagged(self) -> None:
        """不得誤殺：條件不是 Windows 述詞時，reason 提到 Windows 也不該被要求補標籤
        （那是「缺工具」類 skip，不是平台語意）。"""
        self.assertEqual(
            windows_skip_tags.untagged_windows_skip_decorators(
                self._src("skipUnless", "shutil.which('docker')",
                          "需要 docker daemon（作者的 Windows 開發機上才有）")
            ),
            [],
        )

    def test_non_literal_reason_is_skipped_not_guessed(self) -> None:
        """reason 取不到字面值時略過而**不猜**——判準邊界要可預期，不能靠推測。"""
        self.assertEqual(
            windows_skip_tags.skip_decorator_sites(
                {"test_synthetic.py": textwrap.dedent(
                    """\
                    import os
                    import unittest

                    REASON = "僅在 Windows 重現"


                    class Dummy(unittest.TestCase):
                        @unittest.skipUnless(os.name == "nt", REASON)
                        def test_x(self):
                            pass
                    """
                )},
            ),
            [],
        )

    def test_hints_and_tag_are_shared_with_the_runtime_lock_not_copied(self) -> None:
        """判準面必須與 runtime 那道鎖**共用同一份常數**，不是各抄一份。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§89。"""
        for name in ("WINDOWS_NATIVE_SKIP_TAG", "_WINDOWS_LIKE_SKIP_HINTS",
                     "_WINDOWS_SKIP_TAG_EXEMPT"):
            self.assertIs(
                getattr(run_root_unittests, name), getattr(windows_skip_tags, name),
                f"{name} 在兩個模組是不同物件 ⇒ 再匯出退化成複製，既有 mock.patch 會靜默失效",
            )
        src = self._src("skipUnless", self._WIN_PRED, "此測試依賴 zzsentinel 語意")
        self.assertEqual(windows_skip_tags.untagged_windows_skip_decorators(src), [])
        with mock.patch.object(
            windows_skip_tags, "_WINDOWS_LIKE_SKIP_HINTS", ("zzsentinel",)
        ):
            self.assertEqual(
                len(windows_skip_tags.untagged_windows_skip_decorators(src)), 1,
                "換掉共用關鍵詞面後判定未改變 ⇒ 靜態掃描抄了一份自己的字面關鍵詞",
            )

    def test_unregistered_windows_like_predicate_is_flagged(self) -> None:
        """fail-open 封口：述詞沒登記 ⇒ 方向判不出來 ⇒ 該站點靜默不報。

        這是本掃描唯一的靜默失效路徑，必須自己有人看守。反向對照（已登記者不得被
        點名）同時驗，否則上一條斷言可能只是「什麼都報」。
        """
        unknown = windows_skip_tags.unregistered_windows_like_predicates(
            self._src("skipUnless", "_brand_new_windows_probe()", "需要 Windows")
        )
        self.assertEqual(len(unknown), 1, f"未登記述詞未被點名：{unknown}")
        self.assertIn("_brand_new_windows_probe()", unknown[0][1])
        self.assertEqual(
            windows_skip_tags.unregistered_windows_like_predicates(
                self._src("skipUnless", self._WIN_PRED, "需要 Windows")
            ),
            [],
            "已登記的述詞不得被點名，否則本封口只是噪音",
        )

    def test_detector_is_pure_no_stdout(self) -> None:
        """比照 `windows_native_skips`／`all_skips` 既有紀律：純函式不得有列印副作用。"""
        src = self._src("skipUnless", self._WIN_PRED, "僅在 Windows 重現")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            windows_skip_tags.untagged_windows_skip_decorators(src)
            windows_skip_tags.unregistered_windows_like_predicates(src)
            windows_skip_tags.skip_decorator_sites(src)
        self.assertEqual(buf.getvalue(), "")

    def test_scan_surface_is_not_silently_empty(self) -> None:
        """掃描面自檢：掃到 0 份（或明顯縮水）必須紅而非靜默通過。

        同 `test_schedule_capability_parity.TestUnittestDiscoverConformance` 的既有
        慣例——一道鎖若能因為「什麼都沒掃到」而全綠，它就是 fail-open 本身。
        """
        sources = self._real_tree_sources()
        self.assertGreaterEqual(
            len(sources), 40,
            f"tools/tests/ 只讀到 {len(sources)} 份 test_*.py——掃描面疑似靜默縮小",
        )
        self.assertGreater(
            len(windows_skip_tags.skip_decorator_sites(sources)), 20,
            "整棵樹抽不到足量 skip decorator 站點——AST 抽取器疑似與現行寫法脫節",
        )

    def test_real_tree_is_clean_on_every_platform(self) -> None:
        """活體鎖：本 repo 現況不得有漏標，也不得有未登記述詞。

        **無平台條件**正是本測試的全部價值：Windows 上跑得到的判定，就是 macOS／
        Linux 上跑得到的同一個判定。
        """
        sources = self._real_tree_sources()
        self.assertEqual(
            windows_skip_tags.unregistered_windows_like_predicates(sources), [],
            "有 skip 條件看起來像 Windows 述詞卻未登記於 _WINDOWS_SKIP_PREDICATE_MARKERS"
            "——這些站點的方向判不出來，會靜默漏掉漏標",
        )
        self.assertEqual(
            windows_skip_tags.untagged_windows_skip_decorators(sources), [],
            f"有 skipUnless(<Windows 述詞>) 的 skip 未帶 "
            f"{windows_skip_tags.WINDOWS_NATIVE_SKIP_TAG}",
        )

    def test_check_is_wired_into_main_and_reds_the_run(self) -> None:
        """接線鎖 ＋ rc 鎖：單元測了但沒接線、或接線了但不改 rc，都是假綠
        （Scan-H 判準⑤：「可重跑但沒有任何閘門看它的 rc」＝不可重跑）。

        兩條並列的理由同 `test_check_is_wired_into_run_with_floor_and_reds_the_run`：
        只 grep 原始碼擋不住「有呼叫但回傳值被丟掉」，只驗 rc 又指不出哪一段沒接。
        """
        src = inspect.getsource(run_root_unittests.main)
        self.assertIn(
            "report_untagged_windows_skip_decorators(_TESTS_DIR, _PATTERN)", src,
            "main() 未呼叫靜態標籤掃描——掃描器存在但沒接線，等於沒有",
        )
        # 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§90。
        self.assertRegex(
            src,
            r"if report_untagged_windows_skip_decorators\(_TESTS_DIR, _PATTERN\):"
            r"\s*\n\s*return (?:1|_bail\()",
            "掃描結果必須真的參與 rc 收斂，否則印了紅字卻照樣 rc=0（fail-open）",
        )
        # 牙齒沒放鬆：走 `_bail` 那條路時，實際回傳值必須仍是非零。
        if "return _bail(" in src:
            self.assertEqual(
                run_root_unittests._bail("靜態標籤掃描（不分平台）"), 1,
                "_bail() 必須回非零，否則早退靜默 fail-open（本鎖真正標的）",
            )

    def test_reporter_reds_on_a_synthetic_offending_tree(self) -> None:
        """端到端：造一棵含漏標的合成樹 ⇒ reporter 回非空並印出指路；補上標籤後轉綠。
        **這就是常駐的缺陷注入對照組**（同上方 runtime 版的既有慣例）。"""
        base = Path(tempfile.mkdtemp(prefix="rru_static_tag_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        body = self._src("skipUnless", self._WIN_PRED, "__REASON__")["test_synthetic.py"]
        target = base / "test_synthetic.py"
        untagged = "PATHEXT 解析語意僅在 Windows 重現"
        target.write_text(body.replace("__REASON__", untagged), encoding="utf-8")
        pattern = run_root_unittests._PATTERN
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            problems = windows_skip_tags.report_untagged_windows_skip_decorators(base, pattern)
        self.assertEqual(len(problems), 1, f"合成漏標未被抓到：{problems}")
        out = buf.getvalue()
        self.assertIn("test_synthetic.py", out, "必須逐支點名，否則讀者不知道要改哪一支")
        self.assertIn(windows_skip_tags.WINDOWS_NATIVE_SKIP_TAG, out, "訊息須指出要補哪個標籤")
        target.write_text(
            body.replace("__REASON__",
                         f"{windows_skip_tags.WINDOWS_NATIVE_SKIP_TAG} {untagged}"),
            encoding="utf-8",
        )
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(
                windows_skip_tags.report_untagged_windows_skip_decorators(base, pattern), [],
                "補上標籤後同一棵樹必須轉綠——否則本鎖無法被滿足",
            )

    def test_empty_scan_surface_is_fail_closed(self) -> None:
        """掃描面為空時 reporter 必須回報問題，而不是「沒發現違規」的綠燈。"""
        base = Path(tempfile.mkdtemp(prefix="rru_static_empty_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        with contextlib.redirect_stderr(io.StringIO()):
            problems = windows_skip_tags.report_untagged_windows_skip_decorators(
                base, run_root_unittests._PATTERN)
        self.assertEqual(len(problems), 1, "空掃描面必須 fail-closed")
        self.assertIn("掃描面為空", problems[0])


class ProblemReportItemizationTest(unittest.TestCase):
    """R83：「表頭報 N 筆，明細只印其中兩類」的回歸鎖（舵手當回合實測到的 2 行輸出）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈ProblemReportItemizationTest 修前實況〉。
    """

    @staticmethod
    def _producer_keys() -> set[str]:
        """以 AST 讀出生產端那個 dict literal 的鍵。

        刻意用靜態讀取而非「跑一次掃描看回傳了哪些前綴」：後者只看得到**本次真的觸發**
        的類別，而本鎖要抓的正是「原始碼裡多了一鍵、但那一鍵這次沒觸發」。
        """
        src = inspect.getsource(
            windows_skip_tags.report_untagged_windows_skip_decorators)
        calls = [
            node for node in ast.walk(ast.parse(textwrap.dedent(src)))
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "_ordered_buckets"
        ]
        assert len(calls) == 1, f"生產端入口不是恰好一個 `_ordered_buckets(...)`：{calls}"
        literal = calls[0].args[0]
        assert isinstance(literal, ast.Dict), "生產端必須是 dict literal，否則本鎖讀不到鍵"
        return {k.value for k in literal.keys if isinstance(k, ast.Constant)}

    def test_every_message_is_itemized_including_unregistered_categories(self) -> None:
        """不變量①②：每一筆明細都被印出，且表頭數字＝明細行數。

        合成的 `尚未登記的新類別` 就是「下一個人新增一類卻忘了登記」的注入對照組：
        它必須**照印並被點名**，而不是靜默消失——靜默消失正是修前那個病的極端形。
        """
        buckets = {
            name: [f"{name}-合成第一筆", f"{name}-合成第二筆"]
            for name in windows_skip_tags._PROBLEM_CATEGORY_WHY
        }
        buckets["尚未登記的新類別"] = ["合成：未登記類別的唯一一筆"]
        lines = windows_skip_tags.render_problem_report(buckets)
        blob = "\n".join(lines)
        for category, msgs in buckets.items():
            for msg in msgs:
                self.assertIn(
                    msg, blob,
                    f"類別 `{category}` 的明細沒有被印出來——讀者會看到一個報了 N 筆卻"
                    f"列不出 N 筆的清單，然後去找一個不存在的問題（修前實況）",
                )
        self.assertIn(
            "沒有登記在", blob,
            "未登記的類別必須被點名（fail-loud）：漏登記本身是缺陷，但不得因此吃掉問題本文",
        )
        itemized = [line for line in lines if line.startswith("   - ")]
        total = sum(len(msgs) for msgs in buckets.values())
        self.assertEqual(
            len(itemized), total,
            f"印出 {len(itemized)} 行明細、實際有 {total} 筆問題——兩者一旦不等，"
            f"表頭那個數字就是在替看不見的東西背書",
        )
        self.assertIn(
            f"發現 {total} 個問題", lines[0],
            "表頭數字必須與明細同源（修前是 len(總和) vs 只涵蓋兩類的迴圈）",
        )

    def test_extra_detail_is_never_silently_dropped(self) -> None:
        """補充明細（逐站點理由／修法指路）自己也受同一條不變量管轄。

        它沒有自己的計數，所以「鍵名打錯 ⇒ 整段消失」不會讓任何數字對不上——這正是
        同型缺陷的第二個入口，故歸屬不到 bucket 的補充明細一律照印並點名。
        """
        lines = windows_skip_tags.render_problem_report(
            {"漏標": ["合成：某支測試漏標"]},
            {"漏標": ["       · 合成的逐站點理由"], "鍵名打錯了": ["       · 合成的孤兒明細"]},
        )
        blob = "\n".join(lines)
        self.assertIn("合成的逐站點理由", blob)
        self.assertIn(
            "合成的孤兒明細", blob,
            "歸屬不到任何類別的補充明細被靜默丟掉 ⇒ 沒有任何計數會對不上，永遠不會被發現",
        )

    def test_producer_keys_and_the_registry_are_the_same_set(self) -> None:
        """不變量③：雙向相等。多一鍵沒登記＝紅；登記了卻沒有生產者（死類別）＝也紅。

        單向（只查「登記的都有人生產」）擋不住本輪這個缺陷的復發形態——新增一鍵才是
        危險的那個方向。反向也判是因為死類別會讓這張表變成「說了不算」的散文。
        """
        self.assertEqual(
            self._producer_keys(), set(windows_skip_tags._PROBLEM_CATEGORY_WHY),
            "生產端的類別鍵與 `_PROBLEM_CATEGORY_WHY` 不一致：多的那一鍵沒有 WHY 可印"
            "（讀者只會看到一行「這個類別沒有登記」），少的那一鍵是死類別",
        )

    def test_the_returned_problems_are_derived_only_from_the_buckets(self) -> None:
        """封住旁路：問題只能經 buckets 出去。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_the_returned_problems_are_derived_only_from_the_buckets 三形態與 R83 補款〉。
        """
        fn = ast.parse(textwrap.dedent(inspect.getsource(
            windows_skip_tags.report_untagged_windows_skip_decorators))).body[0]
        collectors: set[str] = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                collectors.add(node.target.id)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"append", "extend"}
                    and isinstance(node.func.value, ast.Name)):
                collectors.add(node.func.value.id)
        self.assertNotIn(
            "problems", collectors,
            "reporter 又出現扁平的 `problems` 累積器 ⇒ 有問題不經 buckets ⇒ 印列面看不到它。"
            "請改成在那個 dict literal 內多一鍵，並到 `_PROBLEM_CATEGORY_WHY` 登記",
        )
        returns = [node for node in ast.walk(fn) if isinstance(node, ast.Return)]
        self.assertTrue(returns, "reporter 沒有 return——本鎖無從取值")
        for node in returns:
            if isinstance(node.value, ast.List) and not node.value.elts:
                continue  # 「沒有問題」的那條路徑，回空 list 是對的
            self.assertIn(
                "buckets", ast.dump(node.value),
                f"第 {node.lineno} 行的 return 不是從 `buckets` 展開的 ⇒ 回傳的問題可能"
                f"從來沒有被印出來（表頭數字與明細再度脫鉤）",
            )
            merged = [n for n in ast.walk(node.value)
                      if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)]
            starred = [n for n in ast.walk(node.value) if isinstance(n, ast.Starred)]
            self.assertEqual(
                (len(merged), len(starred) > 1), (0, False),
                f"第 {node.lineno} 行的 return 把 buckets 展開的結果與**另一個來源**併接"
                f"（`+` 或多個 `*` 展開）⇒ 那一半不經 `render_problem_report`、永遠不會被"
                f"印出來，而 `buckets` 仍出現在同一條 return 裡故上一道判準放行（獨立複審"
                f"注入 case G 實測）。新問題請進那個 dict literal，不要在 return 上併接",
            )

    def test_empty_scan_surface_is_itemized_not_merely_counted(self) -> None:
        """端到端注入（**修前必紅**的那一支）：空掃描面是七類中唯一沒人印的那一類。

        修前輸出＝只有一行「發現 1 個問題：」，之後空無一物（舵手實測形態）。
        """
        base = Path(tempfile.mkdtemp(prefix="rru_report_empty_"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            problems = windows_skip_tags.report_untagged_windows_skip_decorators(
                base, run_root_unittests._PATTERN)
        out = buf.getvalue()
        self.assertEqual(len(problems), 1, f"空掃描面必須 fail-closed：{problems}")
        self.assertIn("掃描面為空", out, "類別名必須出現，否則讀者不知道紅在哪一層")
        for problem in problems:
            self.assertIn(
                problem.split("：", 1)[1], out,
                "回傳了問題卻沒有印出它的明細——讀者只會看到一個空清單",
            )

    def test_the_live_gate_prints_every_problem_it_returns(self) -> None:
        """活體鎖：真 repo 這一棵樹上，回傳的每一筆都必須印得出來。

        兩個分支都有斷言（刻意不寫成「有問題才檢查」的空轉鎖）：有問題時驗逐筆覆蓋，
        沒問題時驗「什麼都不該印」——後者是修前另一半的對稱風險（替空清單印表頭）。
        """
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            problems = windows_skip_tags.report_untagged_windows_skip_decorators(
                run_root_unittests._TESTS_DIR, run_root_unittests._PATTERN)
        out = buf.getvalue()
        if not problems:
            self.assertEqual(out, "", "沒有問題卻印了東西＝表頭在替一個空清單背書")
            return
        self.assertIn(f"發現 {len(problems)} 個問題", out, "表頭數字必須是回傳的筆數")
        for problem in problems:
            self.assertIn(
                problem.split("：", 1)[1], out,
                f"閘門回報了 `{problem}` 卻沒印出它的明細——讀者會去找一個看不到的問題",
            )


class DumpFailureDetailTest(unittest.TestCase):
    """R57 round 3 ARCH-R57R3-03：非決定性翻紅（1/14）當時無失敗明細可查，落檔補上。"""

    def _result_with(self, failures=(), errors=()):
        class _T:
            def __init__(self, tid): self._tid = tid
            def id(self): return self._tid
        r = unittest.TestResult()
        r.failures = [(_T(t), tb) for t, tb in failures]
        r.errors = [(_T(t), tb) for t, tb in errors]
        return r

    def test_unexpected_successes_are_named(self) -> None:
        """R57 round 4 SA-R57R4-01：`wasSuccessful()` 對 unexpectedSuccesses 亦回
        False，若明細不含它們就會出現「rc=1 但明細不指名任何測試」的空落檔。"""
        class _T:
            def id(self): return "m.C.test_unexpected"
        r = unittest.TestResult()
        r.unexpectedSuccesses = [_T()]
        self.assertFalse(r.wasSuccessful(), "前提失效：unexpectedSuccesses 應使執行判為失敗")
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "f.log"
            run_root_unittests.dump_failure_detail(r, target)
            text = target.read_text(encoding="utf-8")
        self.assertIn("m.C.test_unexpected", text, "unexpectedSuccesses 未被指名＝空明細")
        self.assertIn("1 unexpected successes", text, "標頭未計入 unexpectedSuccesses")

    def test_writes_test_ids_and_tracebacks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "f.log"
            run_root_unittests.dump_failure_detail(
                self._result_with(
                    failures=[("m.C.test_a", "AssertionError: boom")],
                    errors=[("m.C.test_b", "RuntimeError: kaboom")],
                ),
                target,
            )
            text = target.read_text(encoding="utf-8")
        for expected in ("m.C.test_a", "AssertionError: boom", "m.C.test_b", "RuntimeError: kaboom"):
            self.assertIn(expected, text, f"失敗明細未含 {expected!r}——落檔對診斷無用")

    def test_failure_detail_is_also_printed_to_stderr(self) -> None:
        """DEF-200-274 CI 事故：平行模式曾只把明細落檔、從未印到 console（CI 落檔目錄隨 job 銷毀、
        也無 upload-artifact），主控台看不到任何 FAIL:/ERROR:/Traceback。鎖住修法：落檔內容必須
        同時印到 stderr，與序列模式 `TextTestRunner` 內建 `printErrors()` 的行為對等。"""
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "f.log"
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                run_root_unittests.dump_failure_detail(
                    self._result_with(
                        failures=[("m.C.test_a", "AssertionError: boom")],
                        errors=[("m.C.test_b", "RuntimeError: kaboom")],
                    ),
                    target,
                )
        printed = stderr.getvalue()
        expected_all = (
            "m.C.test_a", "AssertionError: boom",
            "m.C.test_b", "RuntimeError: kaboom",
        )
        for expected in expected_all:
            self.assertIn(expected, printed,
                          f"失敗明細未印到 stderr（{expected!r} 缺席）——CI 主控台仍會看不到內容")

    def test_write_failure_does_not_raise(self) -> None:
        """診斷輔助不得反過來變成新的失敗來源（寫檔失敗只印警告、不拋）。"""
        unwritable = Path(tempfile.gettempdir()) / "r57_no_such_dir" / "sub" / "f.log"
        run_root_unittests.dump_failure_detail(self._result_with(failures=[("m.C.t", "tb")]), unwritable)

    def test_only_called_when_run_is_unsuccessful(self) -> None:
        """全綠時不得落檔（否則每次成功執行都留下誤導性的 .last_failure.log）。"""
        src = inspect.getsource(run_root_unittests.run_with_floor)
        self.assertIn("if not result.wasSuccessful():", src)
        self.assertIn("dump_failure_detail(result)", src)
        guard_at = src.index("if not result.wasSuccessful():")
        self.assertLess(guard_at, src.index("dump_failure_detail(result)"),
                        "落檔呼叫必須在 wasSuccessful 守衛之內")


class CollectionIntegrityTest(unittest.TestCase):
    """R60 Pkg-P8：收集面完整性——「有檔沒被收到」必須紅，且不得被 MIN_TESTS 漏掉。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈CollectionIntegrityTest WHY（894／906／916 三個時間切片）〉。
    """

    _seq = 0

    def _sandbox(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="p8_collect_"))
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        return d

    def _unique_stem(self) -> str:
        CollectionIntegrityTest._seq += 1
        # 模組名唯一化：同名模組殘留在 sys.modules（來自另一個 tmp 目錄）時，
        # discover 會誤判 "Start directory is not importable"（沿用本檔既有慣例）。
        stem = f"test_p8fx{CollectionIntegrityTest._seq}"
        self.addCleanup(lambda: sys.modules.pop(stem, None))
        return stem

    def _write_raw(self, d: Path, body: str) -> str:
        stem = self._unique_stem()
        (d / f"{stem}.py").write_text(body, encoding="utf-8")
        return stem

    def _write_tests(self, d: Path, n: int) -> str:
        methods = "\n".join(
            f"    def test_{i}(self):\n        self.assertTrue(True)" for i in range(n)
        )
        return self._write_raw(
            d,
            textwrap.dedent(
                """\
                import unittest


                class Dummy(unittest.TestCase):
                """
            )
            + methods
            + "\n",
        )

    @staticmethod
    def _quiet_run(start_dir: Path, min_tests: int) -> tuple[int, str]:
        """跑 run_with_floor 並吞掉輸出——fixture 的假檔名不該印進真實終端混淆複審者
        （沿用本檔 `windows_native_skips` 一系列測試已建立的紀律）。

        R100：真表非空，隔離它避免合成樹被 stale 自檢誤判 rc=1；失敗明細目錄同理（OBS-SI-208）。
        """
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
             tempfile.TemporaryDirectory(prefix="p8_flog_") as flog, \
             mock.patch.object(run_root_unittests, "_FAILURE_LOG_DIR", Path(flog)), \
             mock.patch.dict(run_root_unittests._WINDOWS_SKIP_TAG_EXEMPT, {}, clear=True):
            rc = run_root_unittests.run_with_floor(start_dir, min_tests=min_tests)
        return rc, out.getvalue() + err.getvalue()

    # ── ① 鑑別力注入：磁碟上有檔、卻一支測試都沒被收集 ──────────────────────
    def test_gap_detected_when_a_file_contributes_zero_tests(self) -> None:
        d = self._sandbox()
        self._write_tests(d, 3)
        orphan = self._write_raw(d, "PLACEHOLDER = 1  # 符合 test_*.py 但無任何 TestCase\n")
        suite = run_root_unittests.discover_suite(d)
        self.assertEqual(
            run_root_unittests.collection_gaps(suite, d),
            [orphan],
            "磁碟上有 test_*.py 卻零貢獻＝收集面缺口，必須被指名",
        )

    def test_no_gaps_when_every_file_contributes(self) -> None:
        d = self._sandbox()
        self._write_tests(d, 2)
        self._write_tests(d, 1)
        suite = run_root_unittests.discover_suite(d)
        self.assertEqual(run_root_unittests.collection_gaps(suite, d), [])

    def test_run_with_floor_reds_on_gap_although_count_clears_the_floor(self) -> None:
        """本包的核心斷言：**下限通過**但收集面有缺口時，閘門必須紅。

        修復前的行為（構造證明缺口真實存在）：`count(3) >= min_tests(1)` 成立 ⇒
        舊 `run_with_floor` 只看這一個條件就印 ✅ 並回 0，缺的那支檔全程無聲。
        """
        d = self._sandbox()
        self._write_tests(d, 3)
        orphan = self._write_raw(d, "NOTHING_HERE = True\n")
        count = run_root_unittests.discover_suite(d).countTestCases()
        self.assertGreaterEqual(count, 1, "前提：本 fixture 的總數確實高於下限")
        rc, output = self._quiet_run(d, min_tests=1)
        self.assertEqual(rc, 1, "下限之上的收集面缺口必須讓閘門變紅，否則就是靜默通過")
        self.assertIn(orphan, output, "必須指名是哪一支檔沒被收集，否則無法定位")

    def test_uncollected_file_is_invisible_in_every_skip_channel(self) -> None:
        """「靜默」的核心：沒被收集 ≠ 被 skip。前者不在 `skipped=N`、不在
        `all_skips()` 明細，完全不留痕跡——這正是 MIN_TESTS 之外必須另設一層的理由。"""
        d = self._sandbox()
        self._write_tests(d, 2)
        orphan = self._write_raw(d, "X = 0\n")
        suite = run_root_unittests.discover_suite(d)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual(result.testsRun, 2, "orphan 檔完全沒被交給 runner")
        self.assertEqual(
            run_root_unittests.all_skips(result), [],
            "沒被收集的檔案不會產生任何 skip 記錄——證明它在既有輸出通道裡完全隱形",
        )
        self.assertIn(orphan, run_root_unittests.collection_gaps(suite, d))

    def test_exempt_entry_suppresses_the_gap(self) -> None:
        """例外必須**具名**才生效（不提供整批略過的開關）。"""
        d = self._sandbox()
        self._write_tests(d, 1)
        orphan = self._write_raw(d, "Y = 1\n")
        suite = run_root_unittests.discover_suite(d)
        self.assertEqual(
            run_root_unittests.collection_gaps(suite, d, exempt=frozenset({orphan})), []
        )
        self.assertEqual(
            run_root_unittests._COLLECTION_EXEMPT, frozenset(),
            "現況不該有任何合法例外；真要加必須逐檔具名並註明理由",
        )

    # ── ② discovery 佔位測試：N 支塌成 1 支，計數靜默減少 ────────────────────
    def test_module_level_skiptest_collapses_module_and_is_named(self) -> None:
        """`ModuleSkipped` 是真正的 fail-open：整支模組覆蓋消失而 **rc 仍為 0**。"""
        d = self._sandbox()
        self._write_tests(d, 2)
        collapsed = self._write_raw(
            d,
            "import unittest\n\nraise unittest.SkipTest('模組層 skip')\n\n\n"
            "class Dummy(unittest.TestCase):\n"
            + "\n".join(f"    def test_{i}(self):\n        pass" for i in range(9))
            + "\n",
        )
        suite = run_root_unittests.discover_suite(d)
        placeholders = run_root_unittests.discovery_placeholders(suite)
        self.assertEqual(
            placeholders, [(collapsed, "ModuleSkipped")],
            "模組層 SkipTest 讓 9 支測試塌成 1 支佔位測試，必須被點名",
        )
        self.assertEqual(
            suite.countTestCases(), 3,
            "前提：9 支塌成 1 支（2+1），總數靜默少 8 支而下限完全沒感覺",
        )
        rc, output = self._quiet_run(d, min_tests=1)
        self.assertEqual(rc, 1, "覆蓋整份消失卻回 0＝fail-open，必須改判為紅")
        self.assertIn(collapsed, output)

    def test_import_error_placeholder_is_named(self) -> None:
        d = self._sandbox()
        self._write_tests(d, 1)
        broken = self._write_raw(d, "import a_module_that_does_not_exist_p8\n")
        suite = run_root_unittests.discover_suite(d)
        self.assertEqual(
            run_root_unittests.discovery_placeholders(suite), [(broken, "_FailedTest")]
        )
        rc, output = self._quiet_run(d, min_tests=1)
        self.assertEqual(rc, 1)
        self.assertIn(broken, output, "必須指名是哪一支檔 import 失敗")

    def test_synthetic_failures_never_touch_the_real_failure_log_dir(self) -> None:
        """OBS-SI-208：合成失敗的明細不得寫進真目錄（輪替 keep=8 會擠掉真明細）。"""
        d = self._sandbox()
        self._write_raw(d, "import a_module_that_does_not_exist_p8\n")
        real = run_root_unittests._FAILURE_LOG_DIR
        before = sorted(real.glob(".last_failure_*.log"))
        _, output = self._quiet_run(d, min_tests=1)
        self.assertIn("p8_flog_", output, "明細須落在隔離目錄，否則本鎖空轉")
        self.assertEqual(sorted(real.glob(".last_failure_*.log")), before, "真明細被動到")

    def test_placeholder_run_still_yields_traceback(self) -> None:
        """佔位測試刻意**不**提早 return：提早 return 會丟掉唯一的 ImportError
        traceback（R57 建立 `.last_failure.log` 機制的整個目的就是留下可歸因資訊）。"""
        src = inspect.getsource(run_root_unittests.run_with_floor)
        run_at = src.index("TextTestRunner")
        self.assertLess(
            src.index("report_discovery_placeholders(suite)"), run_at,
            "佔位測試須在執行前就先點名（長時間跑完才說太晚）",
        )
        self.assertIn("not placeholders", src, "佔位測試必須影響最終 rc")

    # ── ③ 主修：盤存指紋讓跨次數字可比較 ───────────────────────────────────
    def test_fingerprint_differs_when_a_file_grows_though_filecount_is_equal(self) -> None:
        """對症 R60 真正的根因：檔數不變、某支檔變胖 ⇒ 收集數本來就會變。
        指紋必須能把這件事和「同一棵樹量到不同數字」分開。"""
        d = self._sandbox()
        stem = self._write_tests(d, 2)
        before = run_root_unittests.inventory_fingerprint(d)
        self.assertEqual(
            before, run_root_unittests.inventory_fingerprint(d), "同一棵樹指紋必須穩定"
        )
        (d / f"{stem}.py").write_text(
            (d / f"{stem}.py").read_text(encoding="utf-8")
            + "    def test_added(self):\n        pass\n",
            encoding="utf-8",
        )
        after = run_root_unittests.inventory_fingerprint(d)
        self.assertEqual(before[0], after[0], "檔數相同——單看檔數分辨不出樹變了")
        self.assertNotEqual(before[1], after[1], "指紋必須改變，否則無法識破『樹變了』")

    def test_fingerprint_is_printed_by_run_with_floor(self) -> None:
        """QA 紀律：單元測了但沒接線是本 repo 最常見的假綠形狀（比照
        `test_reporters_are_actually_wired_into_run_with_floor`）。"""
        d = self._sandbox()
        self._write_tests(d, 2)
        _, fingerprint = run_root_unittests.inventory_fingerprint(d)
        rc, output = self._quiet_run(d, min_tests=1)
        self.assertEqual(rc, 0)
        self.assertIn(fingerprint, output, "指紋必須真的印出來，否則跨次比較無從進行")

    # ── ④ 真樹鎖 ────────────────────────────────────────────────────────────
    def test_real_repo_has_no_collection_gaps(self) -> None:
        """真樹鎖：tools/tests 底下每一支 test_*.py 都必須至少貢獻一支測試。
        比 `MIN_TESTS` 強得多——它抓「有檔沒被收到」，不是「總數掉太多」。"""
        tests_dir = run_root_unittests._TESTS_DIR
        suite = run_root_unittests.discover_suite(tests_dir)
        self.assertEqual(
            run_root_unittests.collection_gaps(suite, tests_dir), [],
            "有 test_*.py 檔案零貢獻——測試靜默消失，且總數下限抓不到",
        )
        self.assertEqual(
            run_root_unittests.discovery_placeholders(suite), [],
            "真樹不得有 discovery 佔位測試（import 失敗／模組層 SkipTest）",
        )

    def test_real_repo_module_count_matches_disk_file_count(self) -> None:
        tests_dir = run_root_unittests._TESTS_DIR
        suite = run_root_unittests.discover_suite(tests_dir)
        on_disk = {p.stem for p in tests_dir.glob("test_*.py")}
        self.assertEqual(
            set(run_root_unittests.suite_modules(suite)), on_disk,
            "收集到的模組集合必須與磁碟上的 test_*.py 集合完全相等",
        )


class ExecutionGapTest(unittest.TestCase):
    """R60 Pkg-P8：**收集數 ≠ 執行數**——下限守門結構性看不到的一整類覆蓋損失。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§91。"""

    @staticmethod
    def _suite_with_class_fixture(n: int, exc: Exception | None):
        class WholeClass(unittest.TestCase):
            @classmethod
            def setUpClass(cls) -> None:
                if exc is not None:
                    raise exc

        for i in range(n):
            setattr(WholeClass, f"test_{i}", lambda self: None)
        return unittest.TestLoader().loadTestsFromTestCase(WholeClass)

    def _run(self, n: int, exc: Exception | None):
        suite = self._suite_with_class_fixture(n, exc)
        collected = suite.countTestCases()
        result = unittest.TestResult()
        suite.run(result)
        return collected, result

    def test_setupclass_skip_hides_whole_class_from_execution(self) -> None:
        collected, result = self._run(9, unittest.SkipTest("環境缺工具"))
        self.assertEqual(collected, 9, "收集數不受 setUpClass skip 影響——下限守門結構性失效")
        self.assertEqual(result.testsRun, 0, "整個類別一支都沒跑")
        self.assertTrue(result.wasSuccessful(), "前提：rc 仍為 0，這正是 fail-open 之處")
        self.assertEqual(
            len(result.skipped), 1,
            "只多一筆 skip——`skipped=N` 完全不提這一筆吃掉了 9 支",
        )

    def test_execution_gap_is_reported_with_the_count_and_the_culprit(self) -> None:
        collected, result = self._run(9, unittest.SkipTest("環境缺工具"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            gap = run_root_unittests.report_execution_gap(collected, result)
        out = buf.getvalue()
        self.assertEqual(gap, 9)
        self.assertIn("9", out, "必須把「幾支沒跑」這個數字印出來")
        self.assertIn("setUpClass", out, "必須點名是哪個 fixture 吃掉了它們")

    def test_no_gap_is_silent(self) -> None:
        """零差額不得產生噪音（同 report_all_skips 對常亮輸出的既有判斷）。"""
        collected, result = self._run(3, None)
        self.assertEqual((collected, result.testsRun), (3, 3))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(run_root_unittests.report_execution_gap(collected, result), 0)
        self.assertEqual(buf.getvalue(), "")

    def test_method_level_skip_does_not_create_a_gap(self) -> None:
        """鑑別力邊界：方法層 skip **會**計入 testsRun（`TestCase.run` 先
        `startTest()` 才判 skip），故不該被誤報成執行差額——只有 fixture 層才會。"""

        class MethodSkip(unittest.TestCase):
            @unittest.skipUnless(False, "方法層 skip")
            def test_skipped(self) -> None: ...

            def test_ran(self) -> None: ...

        suite = unittest.TestLoader().loadTestsFromTestCase(MethodSkip)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual(
            run_root_unittests.report_execution_gap(suite.countTestCases(), result), 0,
            "方法層 skip 不是執行差額，誤報會讓這道守門變成背景噪音",
        )

    def test_fixture_entries_distinguish_holder_from_real_testcase(self) -> None:
        _, result = self._run(4, RuntimeError("setUpClass 炸了"))
        self.assertEqual(len(run_root_unittests.fixture_level_entries(result)), 1)
        self.assertIn("setUpClass", run_root_unittests.fixture_level_entries(result)[0])

        _, clean = self._run(2, None)
        self.assertEqual(
            run_root_unittests.fixture_level_entries(clean), [],
            "正常執行不得產生 fixture 層條目",
        )

    def test_unexplained_gap_reds_but_attributable_gap_does_not(self) -> None:
        """設計取捨的鑑別力：可歸因的差額只點名（避免缺工具機器假紅），
        無法歸因的差額（如 `result.stop()` 中途中止）必須判紅。"""
        src = inspect.getsource(run_root_unittests.run_with_floor)
        self.assertIn("unexplained_gap", src, "執行差額必須影響最終 rc")
        self.assertIn("fixture_level_entries(result)", src, "判紅前必須先嘗試歸因")

        _, attributable = self._run(5, unittest.SkipTest("可歸因"))
        with contextlib.redirect_stdout(io.StringIO()):
            gap = run_root_unittests.report_execution_gap(5, attributable)
        self.assertTrue(
            gap > 0 and bool(run_root_unittests.fixture_level_entries(attributable)),
            "此情境為『有差額但可歸因』⇒ 依設計只點名不判紅",
        )


# 沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈R68 零相依環境鑑別力鎖的立案與模擬手法〉。
_ZERO_DEP_PROBE = '''\
import faulthandler, json, sys


def _stage(name):
    print("[probe] stage=" + name, file=sys.stderr, flush=True)


# 快逾時前把各執行緒堆疊印到 stderr（親行程逾時時連同 stage 一起帶出，回答卡在哪一步）
faulthandler.dump_traceback_later(float(sys.argv[4]))
_blocked = set(json.loads(sys.argv[1]))


class _Blocker:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.partition(".")[0] in _blocked:
            raise ModuleNotFoundError("No module named %r" % fullname, name=fullname)
        return None


sys.meta_path.insert(0, _Blocker())
sys.path.insert(0, sys.argv[3])
_stage("import-runner")
import run_root_unittests as R

_stage(sys.argv[2])
if sys.argv[2] == "collect":
    # DEF-200-170：**只 discover、不執行任何測試**的收集面快照（秒級），回答「沙箱裡哪幾支
    # 模組塌了、各留幾支」——`min_tests_margin` 唯一的釘選面就靠它保鮮，不靠靜態猜測。
    _s = R.discover_suite(R._TESTS_DIR)
    print(json.dumps({"count": _s.countTestCases(), "mods": R.suite_modules(_s),
                      "placeholders": [m for m, _k in R.discovery_placeholders(_s)]}))
    sys.exit(0)
if sys.argv[2] == "main":
    sys.exit(R.main())
# "floor"：刻意繞過 main() 的 fail-fast，直接叩下限守門本身——證明**即使**前置
# 檢查被拿掉，下限層在零相依環境下仍然判紅（鑑別力不靠 fail-fast 撐著）。
_rc = R.run_with_floor(R._TESTS_DIR, R.MIN_TESTS)
_stage("done")
sys.exit(_rc)
'''


#: `floor` 模式的探針會在**本套件內部**再把整棵真實樹跑一次（`run_with_floor` 會 discover
#: 並執行）。逾時沿革（R74 兩支 TimeoutExpired、為何不是調大常數、真正主因是遞迴、
#: 結構性修法已登記 DEF-101-803）全文搬至
#: docs/06_quality/CrossPlatform_Guard_Line_History.md〈DEF-101-803 floor 探針沿革〉節。
#: 正解是斷遞迴——子行程帶 `_ZERO_DEP_PROBE_ENV` 旗標，本類別見到旗標即自我 skip，
#: 於是子行程只跑一層（零相依下收集本就會塌縮，該層很快）；同參數只跑一次（見下方快取）。
_ZERO_DEP_PROBE_ENV = "RRU_IN_ZERO_DEP_PROBE"
_ZERO_DEP_PROBE_TIMEOUT = 600


def _zero_dep_child_env() -> dict[str, str]:
    """斷『平行』遞迴（與 `_ZERO_DEP_PROBE_ENV` 斷『skip 掃描』遞迴的精神一致，但是兩件獨立的
    事）。探針子行程對真樹整套重跑時，不管外層 `AUTOSDD_PARALLEL_TESTS` 是什麼值（未設／"1"／zshrc
    殘留）一律強制序列，不被「未設＝auto」的新語意捲入而疊加在外層 fan-out 上。DEF-200-274 第九輪
    P0 史料搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§50。  round-label-ok
    """
    child_env = {**os.environ, _ZERO_DEP_PROBE_ENV: "1"}
    child_env[run_root_unittests.parallel_shard._ENV_ON] = "0"
    return child_env


@functools.cache
def _zero_dep_probe_cached(
    mode: str, blocked_key: tuple[str, ...]
) -> subprocess.CompletedProcess[str]:
    tools_dir = str(Path(run_root_unittests.__file__).resolve().parent)
    child_env = _zero_dep_child_env()
    # 輸出落檔而非管線：探針匯入期若生出長命孫行程，管線會被它握住，探針早已結束親行程卻
    # 等到逾時。stdin 接空裝置：任何互動提示立即 EOF 而不是乾等。
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        probe = Path(tmp) / "zero_dep_probe.py"
        probe.write_text(_ZERO_DEP_PROBE, encoding="utf-8")
        out, err = Path(tmp) / "out.txt", Path(tmp) / "err.txt"
        argv = [sys.executable, str(probe), json.dumps(list(blocked_key)), mode, tools_dir,
                str(_ZERO_DEP_PROBE_TIMEOUT * 0.9)]

        def read(path: Path) -> str:
            return path.read_text(encoding="utf-8", errors="replace")

        with out.open("wb") as fout, err.open("wb") as ferr:
            try:
                rc = subprocess.run(
                    argv, stdin=subprocess.DEVNULL, stdout=fout, stderr=ferr, cwd=tools_dir,
                    timeout=_ZERO_DEP_PROBE_TIMEOUT,
                    env={**child_env, "PYTHONIOENCODING": "utf-8"}).returncode
            except subprocess.TimeoutExpired as exc:
                raise AssertionError(
                    f"零相依探針（{mode}）{_ZERO_DEP_PROBE_TIMEOUT} 秒未結束；卡在哪一步見下"
                    f"（stage＋堆疊）：\n{read(err)[-4000:]}\nstdout 尾：{read(out)[-500:]}"
                ) from exc
        return subprocess.CompletedProcess(argv, rc, read(out), read(err))


class ZeroDepProbeForcesSequentialChildEnvTest(unittest.TestCase):
    """DEF-200-274 第九輪 P0：即使外層環境要求平行，探針子行程必須強制序列，
    否則 D1 的 auto 預設會讓 DEF-101-803 的遞迴熱點在每次全套執行時重演。"""

    def test_child_env_forces_off_even_when_parent_env_requests_parallel(self) -> None:
        R = run_root_unittests
        with mock.patch.dict(os.environ, {R.parallel_shard._ENV_ON: "1"}, clear=False):
            child_env = _zero_dep_child_env()
        self.assertEqual(child_env[R.parallel_shard._ENV_ON], "0",
                          "探針子行程必須無條件強制序列，不得繼承外層的平行請求")

    def test_child_env_forces_off_when_parent_env_unset(self) -> None:
        R = run_root_unittests
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(R.parallel_shard._ENV_ON, None)
            child_env = _zero_dep_child_env()
        self.assertEqual(child_env[R.parallel_shard._ENV_ON], "0",
                          "D1 之後「未設」會被判成 auto——這支測試釘住探針層不能被 auto 捲入")


def _run_zero_dep_probe(mode: str, blocked: list[str]) -> subprocess.CompletedProcess[str]:
    """同一組 (mode, blocked) 只真的跑一次。

    探針是**唯讀**的（子行程只讀樹、不寫回），故重用結果不會讓任一斷言失去鑑別力；
    而它每跑一次的代價是整套時間，兩支測試各跑一次是純粹的浪費。
    """
    return _zero_dep_probe_cached(mode, tuple(blocked))


def _blocked_prereqs() -> list[str]:
    return [imp for imp, _pip in run_root_unittests._THIRD_PARTY_PREREQS]


def _zero_dep_collect() -> dict:
    """零相依沙箱的**收集面**快照（`collect` 模式：只 discover、不執行任何測試）。

    與 `floor`／`main` 的差別是代價：那兩個會把整棵樹再跑一次，這個是秒級 ⇒
    「拿真沙箱當保鮮看守」對每一次全套執行都負擔得起。
    """
    proc = _run_zero_dep_probe("collect", _blocked_prereqs())
    if proc.returncode != 0:  # fail-loud：探針壞掉時不得讓依賴它的斷言靜默通過
        raise AssertionError(
            f"零相依 collect 探針 rc={proc.returncode}——依賴它的保鮮鎖失去取值面。\n"
            f"stderr 尾段：{proc.stderr[-1200:]}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


@unittest.skipIf(
    os.environ.get(_ZERO_DEP_PROBE_ENV) == "1",
    "本類別與 ZeroDepEnvironmentDiscriminationTest 同樣會 spawn 零相依探針；在探針**內部**"
    "再跑一次就會遞迴生出孫探針（DEF-101-803 實測：整套牆鐘 823s→3813s 且仍逾時）。"
    "此 skip 是**斷遞迴**，不是放棄覆蓋——外層那一次照跑，本組斷言全部在外層被驗證。",
)
class MinTestsMarginCriterionTest(unittest.TestCase):
    """🔴 DEF-200-170 的回歸鎖：`MIN_TESTS` 的重釘提醒改綁**零相依餘裕**這根軸。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈MinTestsMarginCriterionTest 四個方向〉。
    """

    @staticmethod
    def _live_suite_modules() -> dict[str, int]:
        return run_root_unittests.suite_modules(
            run_root_unittests.discover_suite(run_root_unittests._TESTS_DIR)
        )

    def test_the_criterion_speaks_before_the_environment_check_dies(self) -> None:
        """① 可達性：在環境判準失效的**前一支**，新判準必須已經開口、舊判準必須還沒。

        判準刻意寫成「叩真的那兩個函式」而不是在測試裡重算一次門檻公式——第二份公式
        就是下一次漂移（本 repo 對「鎖抄一份自己的判準」已有多次判例）。
        """
        min_tests = run_root_unittests.MIN_TESTS
        mods = self._live_suite_modules()
        loss = min_tests_margin.collapse_loss(mods)
        self.assertGreater(
            loss, 0,
            "本 repo 的零相依沙箱竟然一支模組都不塌 ⇒ 整個判準不適用，"
            "請先確認 _THIRD_PARTY_PREREQS 與 PREREQ_DEPENDENT_MODULES 是否已失實",
        )
        dead = min_tests_margin.discrimination_lost_count(min_tests, loss)
        self.assertIsNotNone(
            min_tests_margin.headroom_message(dead - 1, min_tests, mods),
            f"收集數 {dead - 1}（環境判準失效的前一支）時新判準還不說話 ⇒ "
            "換了公式但沒換到「先說話」這件事，DEF-200-170 沒被修掉",
        )
        self.assertIsNone(
            run_root_unittests.ratchet_drift_message(dead - 1, min_tests),
            f"舊比例 WARN 在收集數 {dead - 1} 就已經說話了？那 DEF-200-170 的前提"
            "（緩衝帶結構上到不了）已經改變，本鎖的對照組失效，請重新驗算再改判準",
        )
        for label, fraction in (
            ("WARN", min_tests_margin.HEADROOM_WARN_FRACTION),
            ("STALE", min_tests_margin.HEADROOM_STALE_FRACTION),
        ):
            with self.subTest(layer=label):
                self.assertLess(
                    min_tests_margin.first_speaking_count(min_tests, loss, fraction), dead,
                    f"{label} 層第一次說話的收集數不早於環境判準失效點 ⇒ 又是一個死判準",
                )

    def test_growth_into_the_warn_band_says_repin_not_environment(self) -> None:
        """② 「成長到該 WARN、但還沒到 FAIL」的情境：判準要說話，且說的是重釘。

        合成輸入（不動真樹）：一支宣告內的模組貢獻 201 支 ⇒ `collapse_loss` 為 200。
        """
        min_tests, mods = 1000, {"test_gha_action_versions": 201}
        self.assertEqual(min_tests_margin.collapse_loss(mods), 200)
        count = min_tests_margin.first_speaking_count(
            min_tests, 200, min_tests_margin.HEADROOM_WARN_FRACTION)
        msg = min_tests_margin.headroom_message(count, min_tests, mods)
        self.assertIsNotNone(msg, "成長進 WARN 帶卻一個字都沒說＝這一層又是死的")
        assert msg is not None
        self.assertIn("MIN_TESTS", msg)
        self.assertIn("重釘", msg)
        self.assertIn(
            str(count), msg,
            "訊息必須直接給出「該重釘成多少」，否則讀者還要自己算——"
            "而那正是五輪都沒有人動手的原因之一",
        )
        self.assertNotIn(
            "環境問題", msg,
            "新判準的歸因不得與環境判準混用同一句話：`report_floor_failure` 的"
            "「環境問題」是另一件事，兩邊講同一句就等於沒有修掉歸錯因",
        )
        self.assertIsNone(
            min_tests_margin.headroom_message(
                count, min_tests, mods, min_tests_margin.HEADROOM_STALE_FRACTION),
            "WARN 帶內紅線層就開口 ⇒ 緩衝區為空、退化成單一門檻"
            "（R57 round 1 ARCH-06 判過的那個形態，換一根軸也不准復發）",
        )
        self.assertIsNone(
            min_tests_margin.headroom_message(count - 1, min_tests, mods),
            "帶下緣之前一支就開口 ⇒ 常亮警告會退化成背景噪音，等於沒有",
        )

    def test_a_genuinely_incomplete_environment_stays_the_environment_checks_job(self) -> None:
        """③ 環境真的不完整時：新判準必須閉嘴，環境判準必須照樣說得出「環境問題」。

        沒有這一支，最可能的退化是「新判準把兩件事都攬過去講」——那不是修好歸錯因，
        是把錯歸因換一個方向再犯一次。
        """
        sandbox = {name: 1 for name in min_tests_margin.PREREQ_DEPENDENT_MODULES}
        sandbox["test_not_dependent_on_third_party"] = 900
        self.assertEqual(
            min_tests_margin.collapse_loss(sandbox), 0,
            "沙箱形狀（每支已塌成一支佔位測試）下 collapse loss 必須為 0＝判準不適用",
        )
        self.assertIsNone(
            min_tests_margin.headroom_message(5000, 1000, sandbox),
            "相依真的缺席時新判準竟然開口 ⇒ 它搶走了環境判準的歸因，製造第二個錯方向",
        )
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            run_root_unittests.report_floor_failure(
                Path("/fake/tests"), 900, 1000,
                [("test_gha_action_versions", "_FailedTest")], [("yaml", "pyyaml")],
            )
        out = buf.getvalue()
        self.assertIn("環境問題", out, "環境判準被新判準蓋掉了——那一面的覆蓋不得有淨損失")
        self.assertIn("pyyaml", out, "環境歸因仍必須給得出可直接複製的安裝指令")

    def test_the_runner_does_not_cry_repin_on_real_sandbox_counts(self) -> None:
        """③ 的真資料半格：餵**真沙箱量到的**逐模組收集數給提醒層，不得喊重釘。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§92。"""
        sandbox_mods = _zero_dep_collect()["mods"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_root_unittests.warn_ratchet_drift(
                99999, run_root_unittests.MIN_TESTS, sandbox_mods)
        self.assertNotIn(
            "零相依沙箱的鑑別力餘裕", buf.getvalue(),
            "相依缺席的環境裡竟然喊重釘 ⇒ 新判準搶走了環境判準的歸因，"
            "那是把 DEF-200-170 的錯歸因換個方向再犯一次",
        )
        self.assertIn(
            "環境問題", _run_zero_dep_probe("floor", _blocked_prereqs()).stderr,
            "沙箱裡該說話的仍然是環境判準——它的覆蓋不得因為本輪新增判準而有淨損失",
        )

    def test_the_declared_collapsing_set_matches_the_real_sandbox(self) -> None:
        """④ 唯一釘選面的保鮮：宣告的「會塌模組集合」必須逐字等於真沙箱量到的那一組。

        這是本模組敢只釘集合、不釘支數的前提。落地當回合實測過反例：改用 top-level
        import 靜態掃描會漏掉 `test_ntfs_trailing_space_device_name`（**間接**拉進相依）
        ⇒ 猜測面不可信，只有真沙箱能當保鮮看守。
        """
        got = set(_zero_dep_collect()["placeholders"])
        want = set(min_tests_margin.PREREQ_DEPENDENT_MODULES)
        self.assertEqual(
            got, want,
            f"宣告集合與真沙箱不符（沙箱多出 {sorted(got - want)}／宣告多出 {sorted(want - got)}）"
            "⇒ collapse loss 算錯 ⇒ 餘裕與兩層門檻全部失真。"
            "修法：把 min_tests_margin.PREREQ_DEPENDENT_MODULES 改成沙箱實測的那一組",
        )

    def test_the_loss_arithmetic_matches_the_real_sandbox(self) -> None:
        """④ 的第二半：`collapse_loss` 的「減掉模組數」修正項必須對得上真沙箱。

        刻意逐模組比對而**不**比兩邊總數：總數是跨行程的兩次量測，並行包在那幾秒內動樹
        就會讓真鎖變 flaky（DEF-101-886 判例）。而本判準的內容就是「集合 ＋ 每支塌成 1」，
        逐模組比對正好等價。
        """
        sandbox_mods = _zero_dep_collect()["mods"]
        live = self._live_suite_modules()
        for name in sorted(min_tests_margin.PREREQ_DEPENDENT_MODULES):
            with self.subTest(module=name):
                self.assertEqual(
                    sandbox_mods.get(name), 1,
                    "沙箱裡必須恰好塌成一支佔位測試——不是 1 就代表 collapse_loss 的"
                    "「−模組數」修正項用錯了模型",
                )
                self.assertGreater(
                    live.get(name, 0), 1,
                    "相依齊備時它必須貢獻不只一支，否則把它列進宣告集合毫無意義",
                )

    def test_the_criterion_is_wired_into_the_runner_not_just_unit_tested(self) -> None:
        """接線鎖：單元測了卻沒接線是本 repo 最常見的假綠形狀（比照本檔既有數處手法）。

        兩條缺一不可：漏傳逐模組收集數 ⇒ `collapse_loss` 恆為 0 ⇒ 新判準永遠閉嘴而
        本檔其餘合成斷言照樣全綠；接了參數卻仍只叩舊比例判準 ⇒ 換了模組沒換判準。
        """
        self.assertIn(
            "warn_ratchet_drift(count, min_tests, suite_modules(suite))",
            inspect.getsource(run_root_unittests.run_with_floor),
            "runner 沒把逐模組收集數交給判準 ⇒ collapse loss 恆為 0 ⇒ 新判準永遠不說話",
        )
        self.assertIn(
            "min_tests_margin.headroom_message",
            inspect.getsource(run_root_unittests.warn_ratchet_drift),
            "第一層仍是舊比例判準 ⇒ 模組建好了但沒有人叩它，等於沒有",
        )

    def test_the_ratio_layers_remain_as_the_outer_fallback(self) -> None:
        """不適用的樹（loss 為 0：合成樹、探針內部）必須由外層後備接手，不得整個啞掉。

        這是「把第一層換掉」與「把提醒整個拆掉」的分界線——沒有這一支，
        用一個恆回 None 的新判準取代舊層也會全綠。
        """
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            msg = run_root_unittests.warn_ratchet_drift(1000, 100, {})
        self.assertIsNotNone(msg, "loss 為 0 時後備層也不說話 ⇒ 這棵樹上完全沒有提醒了")
        self.assertIn("MIN_TESTS", msg or "")
        self.assertIn("1000", buf.getvalue(), "後備層同樣必須印出該重釘成多少")

    def test_the_new_layer_takes_precedence_when_both_apply(self) -> None:
        """兩層都適用時，說話的必須是新判準——否則讀者拿到的仍是量錯分母的那個數字。"""
        mods = {"test_gha_action_versions": 201}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_root_unittests.warn_ratchet_drift(5000, 1000, mods)
        out = buf.getvalue()
        self.assertIn("零相依", out, "印出來的不是零相依餘裕那一層")
        self.assertNotIn(
            "下限的鑑別力只剩", out,
            "印出來的是舊比例判準的訊息 ⇒ 優先序寫反，新判準被後備蓋掉",
        )


class ThirdPartyPrereqDeclarationTest(unittest.TestCase):
    """`_THIRD_PARTY_PREREQS` 是「`MIN_TESTS` 得以成立的前提」的宣告（R68）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§93。"""

    def test_declared_prereqs_are_present_in_this_environment(self) -> None:
        """宣告面的**真實性**：清單裡的每一個都必須真的裝得到。

        本測試能執行本身就蘊含相依齊備（否則 `main()` 早已 fail-fast），故它擋的是
        「宣告了一個根本沒人裝的模組」——那會讓 runner 在所有環境永久 fail-fast。
        """
        self.assertEqual(
            run_root_unittests.missing_third_party_prereqs(), [],
            "宣告的第三方相依在本環境找不到——清單可能寫錯 import 名",
        )

    def test_missing_detection_reports_pip_name_for_install(self) -> None:
        """偵測到缺漏時必須連 **pip 名**一起回報：import 名與 pip 名不一定同字
        （`yaml` 的 pip 名是 `pyyaml`），只印 import 名等於讓人自己猜安裝指令。"""
        fake = (("definitely_not_installed_xyz", "some-pip-name"),)
        missing = run_root_unittests.missing_third_party_prereqs(fake)
        self.assertEqual(missing, [("definitely_not_installed_xyz", "some-pip-name")])

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            run_root_unittests.report_missing_third_party_prereqs(missing)
        msg = buf.getvalue()
        self.assertIn("some-pip-name", msg, "訊息必須給得出可直接複製的安裝指令")
        self.assertIn("不是「測試消失」", msg, "必須當場否定掉那個錯誤診斷")


class FloorFailureAttributionTest(unittest.TestCase):
    """下限失敗訊息必須**分辨**「環境不完整」與「測試真的消失」（R68）。

    WHY（測意圖非僅行為）：舊訊息只有一種說法，把讀者指往「目錄改名／pattern 不符／
    路徑錯」三條路；三個 CI 平台實際撞上的卻是第四種原因。訊息本身就是這道閘門的
    產品——它錯了，閘門即使正確判紅也沒有價值（實證：連續多輪沒人循著它找到根因）。
    """

    def _message(self, placeholders, missing) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            run_root_unittests.report_floor_failure(
                Path("/fake/tests"), 1240, 1362, placeholders, missing,
            )
        return buf.getvalue()

    def test_placeholders_present_blames_environment_and_names_modules(self) -> None:
        msg = self._message([("mod_a", "_FailedTest")], [("yaml", "pyyaml")])
        self.assertIn("mod_a", msg, "必須點名是哪個模組沒載入，否則無從查起")
        self.assertIn("環境問題", msg)
        self.assertIn("pyyaml", msg, "既然知道缺什麼，就必須直接給安裝指令")
        self.assertNotIn(
            "真的大規模消失", msg,
            "有佔位測試時仍宣稱『測試消失』＝把讀者指往錯的方向，正是本輪缺陷本體",
        )

    def test_no_placeholders_still_blames_real_disappearance(self) -> None:
        """反方向：**沒有**佔位測試時，原本那個診斷仍然要講——鑑別力不可只往一邊倒。
        修完之後「測試真的大量消失」必須照樣被抓到並被正確歸因。"""
        msg = self._message([], [])
        self.assertIn("真的大規模消失", msg)
        self.assertIn("MIN_TESTS", msg, "刻意刪減時仍須指路到下修下限")

    def test_placeholders_but_all_prereqs_present_points_at_new_dependency(self) -> None:
        """第三種情形（未來的復發形態）：有模組載入失敗、但宣告清單全都在 ⇒ 多半是
        **新增**了一個沒登記的第三方相依。訊息必須指向「把它加進清單並同步 CI」，
        否則下一個人只會看到一份無從解釋的佔位測試清單。"""
        msg = self._message([("mod_b", "_FailedTest")], [])
        self.assertIn("mod_b", msg)
        self.assertIn("_THIRD_PARTY_PREREQS", msg)


@unittest.skipIf(
    os.environ.get(_ZERO_DEP_PROBE_ENV) == "1",
    "本類別自己會 spawn 一個把整棵樹再跑一次的探針；若在探針**內部**也跑本類別，"
    "就會遞迴生出孫探針、曾孫探針，只被逾時值截斷（DEF-101-803 實測：整套牆鐘 823s→3813s "
    "且仍 TimeoutExpired）。此 skip 是**斷遞迴**，不是放棄覆蓋——外層那一次照跑，"
    "本組的斷言全部在外層被驗證。",
)
class ZeroDepEnvironmentDiscriminationTest(unittest.TestCase):
    """零相依環境（＝三支 CI 的等價環境）下的鑑別力鎖（R68）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§94。"""

    def test_blocked_prereqs_reproduce_collection_collapse(self) -> None:
        """模擬手法的**保真度**自檢：擋掉宣告的相依後，真實樹的收集數必須真的掉到
        下限以下且產生佔位測試。若哪天這條不成立，代表本組其餘測試在測空氣。"""
        blocked = [imp for imp, _ in run_root_unittests._THIRD_PARTY_PREREQS]
        proc = _run_zero_dep_probe("floor", blocked)
        self.assertEqual(
            proc.returncode, 1,
            f"零相依環境下 run_with_floor 必須判紅（stdout={proc.stdout[-500:]!r}）",
        )
        # DEF-101-803 方向 B：守門真的失守（數量下限竟然通過、整棵樹被跑起來）時，
        # 要變成這一條具名 fail，而不是難以歸因的 TimeoutExpired error。
        self.assertNotIn("unittest 數量下限釘選通過", proc.stdout,
                         "floor 探針在零相依環境下竟通過數量下限 ⇒ 整棵真實樹被跑起來了")

    def test_zero_dep_message_says_environment_not_disappearance(self) -> None:
        """本輪缺陷的**直接**回歸鎖：在 CI 的等價環境下，閘門印的必須是「環境不完整」
        而不是「測試疑似大規模靜默消失」。"""
        blocked = [imp for imp, _ in run_root_unittests._THIRD_PARTY_PREREQS]
        proc = _run_zero_dep_probe("floor", blocked)
        self.assertIn("環境問題", proc.stderr)
        self.assertNotIn("真的大規模消失", proc.stderr)
        self.assertNotIn("unittest 數量下限釘選通過", proc.stdout,
                         "同上（DEF-101-803）：守門失守須轉為具名 fail")
        for import_name, _pip in run_root_unittests._THIRD_PARTY_PREREQS:
            self.assertIn(import_name, proc.stderr, "必須點名缺哪一個相依")

    def test_main_fails_fast_with_actionable_message(self) -> None:
        """`main()` 必須在跑滿整套之前就 fail-fast——把一次 110 秒的誤診縮成一則
        0.5 秒的正確指路。同時證明零相依環境**不會**被放行（無 fail-open）。"""
        blocked = [imp for imp, _ in run_root_unittests._THIRD_PARTY_PREREQS]
        proc = _run_zero_dep_probe("main", blocked)
        self.assertEqual(proc.returncode, 1, "零相依環境必須判紅")
        self.assertIn("pip install", proc.stderr, "必須給得出可直接複製的修法")
        self.assertNotIn(
            "unittest 數量下限釘選通過", proc.stdout,
            "fail-fast 必須發生在下限守門之前，否則等於又跑了一輪才誤診",
        )


class ZeroDepProbeFlagIsNotAFailOpenTest(unittest.TestCase):
    """上一組的自我 skip 是 **fail-open**，本組是它唯一的看守者。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈ZeroDepProbeFlagIsNotAFailOpenTest WHY（fail-open 看守者）〉。
    """

    def test_probe_flag_implies_dependencies_really_blocked(self) -> None:
        """旗標與「相依真的被擋掉」必須同真同假——旗標本身不足以自證身在探針內。

        這是「注入該變數即紅」的那條斷言：正常環境（相依齊備）只要旗標為 1，左右不等即紅。
        判準刻意取旗標**之外的獨立訊號**（`find_spec` 找不找得到宣告相依）——只看旗標的話，
        「真的在探針內」與「旗標漏進外層」在觀測上完全一樣，而那正是這個缺陷藏身的地方。
        """
        flag_set = os.environ.get(_ZERO_DEP_PROBE_ENV) == "1"
        missing = run_root_unittests.missing_third_party_prereqs()
        self.assertEqual(
            flag_set, bool(missing),
            f"{_ZERO_DEP_PROBE_ENV}={os.environ.get(_ZERO_DEP_PROBE_ENV)!r} 與「宣告相依是否"
            f"真的取不到」不一致（缺漏={[imp for imp, _ in missing]}）。\n"
            f"  · 旗標為 1 但相依都在 ⇒ 該變數**漏進了外層環境**："
            f"{ZeroDepEnvironmentDiscriminationTest.__name__} 三支鑑別力鎖會全部自我 skip，"
            f"而 unittest 把 skipped 計入 `Ran N tests` ⇒ MIN_TESTS 看不出來、閘門照綠。"
            f"處置：把該變數從環境中移除（它只該由 _zero_dep_probe_cached() 傳給子行程）。\n"
            f"  · 旗標未設但相依取不到 ⇒ 環境不完整（非本組職責，main() 會 fail-fast 判紅）。",
        )

    def test_group_is_skipped_exactly_when_the_probe_flag_is_set(self) -> None:
        """釘住 skip 的**接線**：條件必須恰好是那個旗標，不寬不窄。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§95。"""
        in_probe = os.environ.get(_ZERO_DEP_PROBE_ENV) == "1"
        skipped = bool(getattr(ZeroDepEnvironmentDiscriminationTest, "__unittest_skip__", False))
        self.assertEqual(
            skipped, in_probe,
            f"{ZeroDepEnvironmentDiscriminationTest.__name__} 的 skip 狀態（{skipped}）與"
            f"「是否在探針子行程內」（{in_probe}）不符。skip 只准為了斷遞迴而發生；"
            f"在正常環境被 skip ＝ 那三支零相依鑑別力鎖沒跑，而下限守門對此失明。",
        )


# `tools/tests/` 的**外部可執行檔**前置宣告（SSOT）——`(命令名, pip 名)`。
#
# WHY：`ruff check tools/` 接進 pre-push 快層後，`test_pre_push_dispatcher.py` 有數支測試隱性要求
# PATH 上有 ruff，而三支跑 runner 的 workflow 只有 root-infra-ci 裝它 ⇒ 同一批測試在三個平台有兩種
# 結果。解法是三支都補裝、不是缺 ruff 就 skip；SSOT 放測試檔而非 `run_root_unittests.py`
# （SPECIAL_FILES 行數棘輪），缺工具時由下方 `ExternalToolPrereqDeclarationTest` 點名真因。沿革全
# 文搬至 Guard_Line_History_2.md〈R186 淨減法搬遷〉§51。  round-label-ok
_EXTERNAL_TOOL_PREREQS: tuple[tuple[str, str], ...] = (
    ("ruff", "ruff"),
)


class CiPrereqInstallLockTest(unittest.TestCase):
    """CI 安裝步驟鎖：跑本 runner 的每個 CI job 都必須先裝齊宣告的相依（R68）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
    〈CiPrereqInstallLockTest WHY 與判準邊界〉。
    """

    _WORKFLOWS = Path(run_root_unittests.__file__).resolve().parents[1] / ".github" / "workflows"
    # job key＝2 空格縮排的映射鍵。`on:` 底下的 `push:` 等也符合此形，但它們一律
    # 出現在 `jobs:` 之前，故「往回找最近一個」對 job 內的 step 永遠命中真正的 job。
    _JOB_KEY_RE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
    _RUNNER_RE = re.compile(r"run:.*run_root_unittests\.py")
    _PIP_INSTALL_RE = re.compile(r"pip install\b(.*)$")

    def _runner_call_sites(self) -> list[tuple[Path, int, list[str]]]:
        """回傳 `(workflow 檔, 呼叫行號, 該 job 內此行之前的所有行)`。"""
        sites: list[tuple[Path, int, list[str]]] = []
        for path in sorted(self._WORKFLOWS.glob("*.yml")):
            lines = path.read_text(encoding="utf-8").splitlines()
            job_start = 0
            for idx, line in enumerate(lines):
                if self._JOB_KEY_RE.match(line):
                    job_start = idx
                elif self._RUNNER_RE.search(line):
                    sites.append((path, idx + 1, lines[job_start:idx]))
        return sites

    def test_every_ci_job_running_the_runner_installs_all_prereqs(self) -> None:
        sites = self._runner_call_sites()
        # 下限釘選（比照本 repo 既有慣例）：抽不到任何呼叫點時本鎖會**空轉全綠**，
        # 那正是它要防的失效模式的極端形——workflow 改名或 step 改寫都會走到這裡。
        self.assertGreaterEqual(
            len(sites), 3,
            f"抽不到足夠的 run_root_unittests.py CI 呼叫點（找到 {len(sites)} 個）——"
            f"抽取 pattern 或 workflow 結構疑似漂移",
        )
        required = {pip for _imp, pip in run_root_unittests._THIRD_PARTY_PREREQS}
        for path, lineno, before in sites:
            installed: set[str] = set()
            for line in before:
                m = self._PIP_INSTALL_RE.search(line)
                if m:
                    installed.update(m.group(1).split())
            self.assertEqual(
                required - installed, set(),
                f"{path.name}:{lineno} 在同 job 內跑 run_root_unittests.py，但該 step 之前"
                f"沒有安裝 {sorted(required - installed)}——零相依環境下這些相依所屬的測試"
                f"模組會 import 失敗、整份覆蓋塌成佔位測試而**靜默不跑**（R68：三支 CI 因此"
                f"連續多輪全紅）。請在該 step 前補 pip install，清單 SSOT＝"
                f"run_root_unittests._THIRD_PARTY_PREREQS",
            )

    @staticmethod
    def _installed_package_names(before: list[str]) -> set[str]:
        """把 job 內出現過的 `pip install` 目標正規化成「套件名」集合（R69）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§96。"""
        names: set[str] = set()
        for line in before:
            m = CiPrereqInstallLockTest._PIP_INSTALL_RE.search(line)
            if not m:
                continue
            for token in m.group(1).split():
                token = token.strip("'\"")
                if token.startswith("-"):  # --quiet / --disable-pip-version-check 等旗標
                    continue
                names.add(re.split(r"[=<>!~\[]", token, maxsplit=1)[0].lower())
        return names

    def test_every_ci_job_running_the_runner_installs_all_external_tools(self) -> None:
        """外部**執行檔**相依（`_EXTERNAL_TOOL_PREREQS`）也必須在每一支 workflow 裝齊。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_every_ci_job_running_the_runner_installs_all_external_tools〉。
        """
        sites = self._runner_call_sites()
        self.assertGreaterEqual(
            len(sites), 3,
            f"抽不到足夠的 run_root_unittests.py CI 呼叫點（找到 {len(sites)} 個）——"
            f"抽取 pattern 或 workflow 結構疑似漂移",
        )
        required = {pip.lower() for _cmd, pip in _EXTERNAL_TOOL_PREREQS}
        self.assertNotEqual(required, set(), "_EXTERNAL_TOOL_PREREQS 為空 ⇒ 本鎖恆真空轉")
        for path, lineno, before in sites:
            installed = self._installed_package_names(before)
            self.assertEqual(
                required - installed, set(),
                f"{path.name}:{lineno} 在同 job 內跑 run_root_unittests.py，但該 step 之前"
                f"沒有安裝外部工具 {sorted(required - installed)}——這批工具是 tools/tests "
                f"的隱性前置（pre-push dispatcher 真跑鎖需要 PATH 上有 ruff），少裝的平台"
                f"會得到一批**歸因錯誤**的紅字（看起來像分流壞了，其實是環境缺工具）。"
                f"請在該 step 前補安裝，清單 SSOT＝tools/tests/test_run_root_unittests.py "
                f"的 _EXTERNAL_TOOL_PREREQS",
            )


class ExternalToolPrereqDeclarationTest(unittest.TestCase):
    """外部工具宣告的**真實性**與缺工具時的**歸因**（R69）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§97。"""

    def test_declared_tools_are_present_and_name_the_real_cause_when_not(self) -> None:
        missing = [(cmd, pip) for cmd, pip in _EXTERNAL_TOOL_PREREQS if shutil.which(cmd) is None]
        self.assertEqual(
            missing, [],
            "🔴 PATH 上缺少 tools/tests 需要的外部工具："
            f"{'、'.join(cmd for cmd, _ in missing)}。\n"
            "這**不是** dispatcher 分流壞了：test_pre_push_dispatcher.py 會在 tmp repo 內"
            "真跑 pre-push dispatcher，而其 root-infra 快層對缺 ruff 是 fail-loud（刻意不"
            "軟跳過），於是那 5 支測試會以「rc 1 != 0」失敗、把你指往分流邏輯這條錯路。\n"
            "修法："
            + "python -m pip install " + " ".join(f"'{pip}'" for _, pip in missing) + "\n"
            "若在 CI 撞到：跑 run_root_unittests.py 的 job 少了安裝 step——該綁定由 "
            "CiPrereqInstallLockTest::test_every_ci_job_running_the_runner_installs_"
            "all_external_tools 機械看守，請一併檢查它為何沒紅。",
        )

    def test_the_declaration_is_not_vacuous(self) -> None:
        """反空轉：清單為空時上面那道與 CI 安裝鎖都會恆真全綠（本檔多處在治的形態）。"""
        self.assertNotEqual(
            _EXTERNAL_TOOL_PREREQS, (),
            "_EXTERNAL_TOOL_PREREQS 為空 ⇒ 兩道鎖同時失去鑑別力；要移除最後一項前，"
            "請先確認 tools/tests 真的不再需要任何外部執行檔（含 pre-push 快層那條路）",
        )


# ── 載具一致性（R82／複審 SA B-1）─────────────────────────────────────────────
#: 兩個載具子行程的逾時上限。刻意與本檔零相依探針同值：`DEF-101-803` 的事故正是
#: 「逾時被放寬」把 823s 放大成 3813s，故這個數字只准往下、不准再加。
_CARRIER_TIMEOUT_S = 300


def _is_mock_patch_call(func: ast.expr) -> bool:
    """被呼叫端是不是 `mock.patch` 家族（`patch`／`patch.object`／`patch.dict`）。"""
    parts: list[str] = []
    node: ast.AST = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    parts.reverse()
    return len(parts) >= 2 and parts[0] == "mock" and parts[1] == "patch"


def classes_that_monkeypatch(source: str) -> list[str]:
    """純函式：原始碼裡會 monkeypatch 模組屬性的**頂層測試類別**名（排序、去重）。

    這是「這一類鎖」的**機械定義**，不是一份手寫清單——日後任何人新寫一個會 patch
    模組屬性的類別，就自動落進載具一致性的射程，不必有人記得把它加進某張表。
    """
    out: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef) and any(
            isinstance(sub, ast.Call) and _is_mock_patch_call(sub.func)
            for sub in ast.walk(node)
        ):
            out.add(node.name)
    return sorted(out)


def carrier_parity_problems(label: str, rc_unittest: int, rc_pytest: int) -> list[str]:
    """純函式：同一組測試在兩個載具下的**判決**不一致即紅（回空＝一致）。

    判的是判決（rc 是否為 0）而不是 rc 的字面值：`1` 與 `2` 都是「紅」，那不是分歧；
    `0` 對上 `5`（pytest 的「一支都沒收到」）則是分歧，而且是最該被抓的那一種。
    """
    if (rc_unittest != 0) == (rc_pytest != 0):
        return []
    return [
        f"[載具分歧] {label}：unittest rc={rc_unittest}、pytest rc={rc_pytest}"
        "——同一份原始碼、同一棵樹，兩個載具給出相反的判決。"
        "🔴 這比單純的紅更危險：push 閘門走的是 unittest，所以**只有 unittest 那一側**"
        "的判決會被人看見；另一側是紅是綠沒有人知道。已知成因（`DEF-101-996`）＝測試把"
        "行程全域的東西 monkeypatch 掉（例：`mock.patch.object(<任何模組>.os, \"name\", …)`"
        "改的是 stdlib 那一個 `os` 模組物件），而兩個載具在那段期間跑的程式碼並不相同"
        "（pytest 的 `AssertionRewritingHook` 會對每一支新 import 的模組呼叫 `Path()`）。"
        "修法是把注入接縫收回**自己模組層的名字**，不要動行程全域。"
    ]


class CarrierVerdictParityTest(unittest.TestCase):
    """🔴 同一組測試在 `unittest` 與 `pytest` 兩個載具下的判決必須一致（R82／SA B-1）。

    沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md〈CarrierVerdictParityTest WHY 與射程〉。
    """

    _SELF = "CarrierVerdictParityTest"

    def _carrier_rc(self, argv: list[str], cwd: Path) -> tuple[int, str]:
        """跑一個載具子行程，回 `(rc, 合併輸出)`。"""
        proc = subprocess.run(
            [sys.executable, *argv], cwd=str(cwd),
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=_CARRIER_TIMEOUT_S, check=False,
        )
        return proc.returncode, proc.stdout + proc.stderr

    def _both_carriers(self, tests_dir: Path, module: str,
                       classes: list[str]) -> tuple[int, int, str]:
        """同一組類別各跑一次 unittest 與 pytest，回 `(rc_u, rc_p, 診斷文字)`。"""
        rc_u, out_u = self._carrier_rc(
            ["-m", "unittest", *(f"{module}.{c}" for c in classes)], tests_dir)
        rc_p, out_p = self._carrier_rc(
            ["-m", "pytest", "-q", "-p", "no:cacheprovider",
             *(f"{module}.py::{c}" for c in classes)], tests_dir)
        return rc_u, rc_p, f"--- unittest ---\n{out_u[-2000:]}\n--- pytest ---\n{out_p[-2000:]}"

    def test_the_parity_judgment_is_red_only_on_divergence(self) -> None:
        """判準本體的紅綠（純函式、構造輸入）：只有「一邊綠一邊紅」才算分歧。"""
        self.assertEqual(carrier_parity_problems("X", 0, 0), [])
        self.assertEqual(carrier_parity_problems("X", 1, 1), [],
                         "兩邊都紅是同一個判決，不是載具分歧——判紅會製造假紅")
        self.assertEqual(carrier_parity_problems("X", 1, 2), [],
                         "rc 字面值不同但判決相同 ⇒ 不是分歧")
        for pair in ((0, 1), (1, 0), (0, 5)):
            with self.subTest(pair=pair):
                problems = carrier_parity_problems("X", *pair)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(str(pair[0]), problems[0])
                self.assertIn(str(pair[1]), problems[0])

    def test_the_scope_extractor_discriminates(self) -> None:
        """射程抽取器必須真的在分辨，而不是「全抓」或「全不抓」（否則鎖是空轉的）。"""
        source = textwrap.dedent(
            """\
            class PatchesAModuleAttr(unittest.TestCase):
                def test_a(self):
                    with mock.patch.object(mod, "flag", False):
                        pass


            class PatchesADict(unittest.TestCase):
                def test_b(self):
                    with mock.patch.dict(mod.TABLE, {}):
                        pass


            class TouchesNothing(unittest.TestCase):
                def test_c(self):
                    self.assertTrue(True)
            """
        )
        self.assertEqual(classes_that_monkeypatch(source),
                         ["PatchesADict", "PatchesAModuleAttr"])

    def test_the_live_scope_is_not_empty_and_excludes_this_class(self) -> None:
        """對本檔實跑抽取器：射程非空（空＝下面那道恆真），且**不含本類**。

        排除本類不是潔癖：本類會 spawn 子行程去跑射程內的每一個類別，把自己算進去
        就是無限遞迴。它沒有用 `mock.patch`，所以今天本來就不在射程內——這條斷言
        是把「今天剛好不在」升級成「不准進來」。
        """
        live = classes_that_monkeypatch(Path(__file__).read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(live), 2, f"射程只有 {live}——抽取器疑似壞了")
        self.assertNotIn(self._SELF, live,
                         "本類進入自己的射程 ⇒ 子行程會再 spawn 子行程（無限遞迴）")
        self.assertIn("UntaggedWindowsLikeSkipsTest", live,
                      "本鎖的立案標的不在射程內 ⇒ 它守不到讓它誕生的那個缺陷")

    def _synth(self, prefix: str, module: str, body: str) -> tuple[int, int, str]:
        """把一支合成測試模組落到暫存樹，兩個載具各跑一次。"""
        base = Path(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        (base / f"{module}.py").write_text(
            textwrap.dedent(body), encoding="utf-8", newline="\n")
        return self._both_carriers(base, module, ["Synth"])

    def test_a_synthesized_carrier_divergence_is_caught(self) -> None:
        """🔴 合成注入（**紅**這一半）：判決取決於「誰在跑」的模組必須被抓出來。

        沿革已搬至 CrossPlatform_R122_Guard_Prose_Migration.md
        〈test_a_synthesized_carrier_divergence_is_caught 注入體選型〉。
        """
        rc_u, rc_p, diag = self._synth(
            "carrier_parity_red_", "test_carrier_injected",
            """\
            import sys
            import unittest


            class Synth(unittest.TestCase):
                def test_the_verdict_depends_on_who_is_running_it(self):
                    # 合成分歧：判決取決於載具而不是被判的東西——那正是載具分歧的定義。
                    self.assertNotIn("pytest", sys.modules)
            """,
        )
        self.assertEqual(
            len(carrier_parity_problems("injected", rc_u, rc_p)), 1,
            f"合成注入沒有製造出載具分歧（rc_u={rc_u} rc_p={rc_p}）"
            f"——本鎖已失去鑑別力：\n{diag}",
        )

    def test_a_synthesized_clean_module_agrees_and_is_green(self) -> None:
        """合成注入（**綠**這一半）：同一份形狀、判決不依賴載具 ⇒ 判準必須回空。

        沒有這一條，上面那支只證明了「本判準會說話」，沒證明「它不是恆紅」。
        """
        rc_u, rc_p, diag = self._synth(
            "carrier_parity_green_", "test_carrier_clean",
            """\
            import sys
            import unittest

            ON_WINDOWS = True


            class Synth(unittest.TestCase):
                def test_a_module_local_seam_is_carrier_neutral(self):
                    me = sys.modules[__name__]
                    from unittest import mock
                    with mock.patch.object(me, "ON_WINDOWS", False):
                        self.assertFalse(me.ON_WINDOWS)
                    self.assertTrue(me.ON_WINDOWS)
            """,
        )
        self.assertEqual(rc_u, 0, f"對照組在 unittest 下就不是綠的：\n{diag}")
        self.assertEqual(rc_p, 0, f"對照組在 pytest 下就不是綠的：\n{diag}")
        self.assertEqual(carrier_parity_problems("clean", rc_u, rc_p), [])

    def test_the_live_monkeypatching_locks_agree_across_carriers(self) -> None:
        """活體：本檔所有會 monkeypatch 的類別，兩個載具的判決必須一致。

        刻意判「一致」而不是「都綠」：別的並行包把樹弄紅時兩邊會一起紅，那不是本鎖
        要說的事（判成紅就是把別人的紅記到本鎖頭上，這種鎖活不過一輪）。
        """
        tests_dir = Path(__file__).resolve().parent
        module = Path(__file__).stem
        targets = [c for c in classes_that_monkeypatch(
            Path(__file__).read_text(encoding="utf-8")) if c != self._SELF]
        rc_u, rc_p, diag = self._both_carriers(tests_dir, module, targets)
        self.assertEqual(
            carrier_parity_problems("／".join(targets), rc_u, rc_p), [],
            f"{diag}",
        )


class ParallelShardMergeSmokeTest(unittest.TestCase):
    """DEF-200-274 AC8：JSON 彙總協定的純函式驗證——**不**真的 spawn subprocess

    （那會測到 Popen 本身而非彙總邏輯）。直接餵兩份手造 shard payload 給
    `merge_results`，斷言 testsRun 加總正確、fixture 筆 isinstance 為 False、
    非 fixture 筆為 True 且 id 相符。恆跑、不用 skip/skipUnless。
    """

    def test_two_shards_merge_counts_and_fixture_flag_correctly(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        case = _Case("test_ok")
        known = {case.id(): case}
        shard_a = {
            "testsRun": 3,
            "skipped": [[case.id(), "只在 CI 跑", False]],
            "errors": [],
            "failures": [],
            "unexpectedSuccesses": [],
        }
        shard_b = {
            "testsRun": 2,
            "skipped": [],
            "errors": [["setUpClass (mod.Cls)", "boom", True]],
            "failures": [],
            "unexpectedSuccesses": [],
        }
        merged = parallel_shard.merge_results([shard_a, shard_b], known)

        self.assertEqual(merged.testsRun, 5, "兩個 shard 的 testsRun 未正確加總")
        self.assertEqual(len(merged.skipped), 1)
        skipped_test, skipped_reason = merged.skipped[0]
        self.assertIsInstance(skipped_test, unittest.TestCase)
        self.assertEqual(skipped_test.id(), case.id())
        self.assertEqual(skipped_reason, "只在 CI 跑")

        self.assertEqual(len(merged.errors), 1)
        error_test, error_detail = merged.errors[0]
        self.assertNotIsInstance(error_test, unittest.TestCase)
        self.assertEqual(str(error_test), "setUpClass (mod.Cls)")
        self.assertEqual(error_detail, "boom")
        self.assertFalse(merged.wasSuccessful(), "有 1 筆 error ⇒ 不應判為成功")


def _fake_shard_procs(crash_shard: list[str], crash_stderr: str, ok_payload: str):
    """建一個 `subprocess.Popen` 替身：命中 `crash_shard` 的呼叫回崩潰態
    （rc=1、空 stdout），其餘一律回 `ok_payload` 這份合法 JSON。"""

    class _CrashProc:
        returncode = 1

        def communicate(self):
            return "", crash_stderr

    class _OkProc:
        returncode = 0

        def communicate(self):
            return ok_payload + "\n", ""

    def fake_popen(argv, **_kwargs):
        return _CrashProc() if argv[3:] == crash_shard else _OkProc()

    return fake_popen


class OsSpawnRefusalIsRetriedOnceTest(unittest.TestCase):
    """作業系統當下建不出子行程（2026-12-26 合入：啟動器 rc 101，測試內容沒跑到卻賠掉整輪）：只重跑
    那個單位一次並印出來；別的紅、或混著別的紅，一律不重跑（重跑會把真的偶發失敗藏掉）。"""

    REFUSED = "101 != 4 : Unable to create process using python.exe"

    def launches(self, *answers: tuple[int, list[str], str]) -> tuple[bool, int, str]:
        """每個答案＝一次啟動的 `(rc, 紅的訊息, stderr)`；回 `(整套成功, 啟動次數, 印出的字)`。"""
        shard, left = run_root_unittests.parallel_shard, list(answers)

        def popen(_argv, **_kw):
            rc, red, err = left.pop(0)
            body = json.dumps({"testsRun": 1, "skipped": [], "errors": [],
                           "unexpectedSuccesses": [],
                               "failures": [[f"m.T.t{n}", why, True] for n, why in enumerate(red)]})
            return types.SimpleNamespace(returncode=rc,
                                         communicate=lambda: ("" if rc else body, err))

        out = io.StringIO()
        with (mock.patch.object(shard, "worker_count", return_value=1),
              mock.patch.object(shard.subprocess, "Popen", side_effect=popen),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO())):
            result = shard.run_parallel(unittest.TestSuite(), Path(__file__).parent, {"m": 1})
        return result.wasSuccessful(), len(answers) - len(left), out.getvalue()

    def test_only_a_pure_os_refusal_is_rerun_and_only_once(self) -> None:
        refused, green = (0, [self.REFUSED], ""), (0, [], "")
        for label, answers, want in (
                ("一次就好", (refused, green), (True, 2)),
                ("第二次仍紅", (refused, refused, green), (False, 2)),
                ("工作行程自己沒起來", ((101, [], self.REFUSED), green), (True, 2)),
                ("普通的紅", ((0, ["boom"], ""), green), (False, 1)),
                ("混著別的紅", ((0, [self.REFUSED, "boom"], ""), green), (False, 1)),
                ("別種崩潰", ((1, [], "MemoryError"), green), (False, 1))):
            with self.subTest(label):
                ok, started, out = self.launches(*answers)
                self.assertEqual((ok, started), want, out)
                self.assertEqual(out.count("[os-spawn-retry]"), started - 1)
                self.assertEqual(out.count("第一次的原文"), started - 1)


class ParallelShardCrashDoesNotRaiseTest(unittest.TestCase):
    """DEF-200-274：shard 崩潰時 `run_parallel()` 不得 `raise SystemExit(1)`——它會穿透
    `sentinel_lifecycle.leak_fence()` 的 `rc = run()`（無 try/except）而讓收尾快照／洩漏比對整段
    不執行；改記一筆 `errors` 條目正常 return，`wasSuccessful()` 為 False、呼叫方 rc 仍非零。
    """

    def test_shard_crash_returns_failed_result_instead_of_raising(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        ok_payload = json.dumps({
            "testsRun": 1, "skipped": [], "errors": [], "failures": [],
            "unexpectedSuccesses": [],
        })
        stderr = "boom: shard interpreter crashed"
        fake_popen = _fake_shard_procs(["mod.crash"], stderr, ok_payload)
        module_counts = {"mod.crash": 1, "tests.mod_ok": 1}

        with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            try:
                result = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, module_counts,
                )
            except SystemExit as exc:  # 這正是本測試要鎖住的回歸
                self.fail(f"run_parallel() 仍以 SystemExit 中斷呼叫鏈：{exc}")

        self.assertFalse(
            result.wasSuccessful(),
            "崩潰的 shard 沒有讓彙總結果判為失敗——rc 會被靜默蓋成綠燈",
        )
        self.assertEqual(len(result.errors), 1)
        crashed_test, reason = result.errors[0]
        self.assertNotIsInstance(crashed_test, unittest.TestCase)
        self.assertIn("mod.crash", str(crashed_test))
        self.assertIn(stderr, reason, "崩潰診斷（stderr）沒有被帶進彙總結果")


class ParallelShardCrashLeakFenceIntegrationTest(unittest.TestCase):
    """端到端：把一個會 shard 崩潰的 `run_parallel()` 呼叫真的包進
    `sentinel_lifecycle.leak_fence()`，斷言收尾快照／洩漏比對確實跑完，不是被
    `SystemExit` 中斷。假排程後端只認 `list_jobs()` 呼叫次數：兩次（收尾前後
    各一次）即證明 `rc = run()` 那一行沒有被例外打斷。
    """

    def test_leak_fence_completes_its_teardown_when_a_shard_crashes(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        sentinel_lifecycle = run_root_unittests.sentinel_lifecycle

        class _FakeBackend:
            name = "fake-carrier"

            def __init__(self) -> None:
                self.calls = 0

            def list_jobs(self, _prefix: str) -> list[str]:
                self.calls += 1
                return []

            def evidence_hint(self) -> str:
                return "（假後端：本測試不對真載具取證）"

        backend = _FakeBackend()

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        ok_payload = json.dumps({
            "testsRun": 1, "skipped": [], "errors": [], "failures": [],
            "unexpectedSuccesses": [],
        })
        fake_popen = _fake_shard_procs(["mod.crash"], "boom", ok_payload)
        captured: list = []

        def _run() -> int:
            result = parallel_shard.run_parallel(
                suite, Path(__file__).resolve().parent,
                {"mod.crash": 1, "tests.mod_ok": 1},
            )
            captured.append(result)
            return 0 if result.wasSuccessful() else 1

        tmp = Path(tempfile.mkdtemp(prefix="leak-fence-shard-crash-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        trace_env = sentinel_lifecycle.endurance_env.TRACE_DIR_ENV

        with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(sentinel_lifecycle.schedule_backend, "select",
                                  return_value=backend), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                mock.patch.dict(os.environ, {trace_env: str(tmp)}):
            try:
                rc = sentinel_lifecycle.leak_fence(_run)
            except SystemExit as exc:  # 這正是本測試要鎖住的回歸
                self.fail(f"leak_fence() 的 rc = run() 被 SystemExit 打斷：{exc}")

        self.assertEqual(len(captured), 1, "run() 沒有被 leak_fence 真的呼叫到")
        self.assertFalse(captured[0].wasSuccessful())
        self.assertEqual(rc, 1, "run() 判失敗卻沒有傳遞到 leak_fence() 的 rc")
        self.assertEqual(
            backend.calls, 2,
            "leak_fence 前後兩次真排程器快照沒有都執行——"
            "代表 rc = run() 那行被例外打斷，收尾沒跑完",
        )
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        self.assertTrue(trace.is_file(), "leak_fence 沒有落痕跡——收尾沒跑完")


def _unlink_with_bytecode(path: Path) -> None:
    """合成測試模組的清理：.py 與 worker 子行程 import 時寫出的 __pycache__ .pyc 一起刪
    （OI-20261207-007：只刪 .py 會讓 .pyc 每跑一次全套累積，pid 命名使其永不覆寫）。"""
    path.unlink(missing_ok=True)
    for pyc in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
        pyc.unlink(missing_ok=True)


def _scratch_shard_tree(case: unittest.TestCase) -> tuple[types.ModuleType, Path]:
    """真子行程的合成模組一律建在臨時樹裡（runner 一起複製過去），不落真實 `tools/tests/`：
    同時在跑的掃描器列得到、讀的時候檔已被刪（OI-20261229-002，2026-12-26 合入快檢實紅）。
    回（受測 `tools/lib/parallel_shard.py` 的副本, 臨時 tests 目錄）；它只認 `parents[1]/tests`"""
    tmp = tempfile.TemporaryDirectory(prefix="shard_tree_")
    case.addCleanup(tmp.cleanup)
    real, tools = Path(__file__).resolve().parents[1], Path(tmp.name).resolve() / "tools"
    shutil.copytree(real / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(real / "_stdio_utf8.py", tools)
    (tools / "tests").mkdir()
    spec = importlib.util.spec_from_file_location(
        "parallel_shard_scratch", tools / "lib" / "parallel_shard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, tools / "tests"


class SyntheticModuleBytecodeCleanupTest(unittest.TestCase):
    """OI-20261207-007：清理 helper 必須連 .pyc 一起移除，且三組合成模組都改用它。"""

    def test_helper_removes_pyc_written_by_a_real_import_subprocess(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="bytecode_probe_")
        self.addCleanup(tmp.cleanup)
        tests_dir = Path(tmp.name)
        mod = tests_dir / f"_zzz_bytecode_cleanup_probe_{os.getpid()}.py"
        mod.write_text("X = 1\n", encoding="utf-8")
        self.addCleanup(_unlink_with_bytecode, mod)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        subprocess.run([sys.executable, "-c", f"import {mod.stem}"], cwd=tests_dir,
                       env=env, check=True)
        pycs = list((tests_dir / "__pycache__").glob(f"{mod.stem}.*.pyc"))
        self.assertTrue(pycs, "探針前提：子行程 import 應寫出 .pyc")
        _unlink_with_bytecode(mod)
        self.assertFalse(mod.exists())
        self.assertEqual(list((tests_dir / "__pycache__").glob(f"{mod.stem}.*.pyc")), [])

    def test_every_synthetic_module_cleanup_uses_the_bytecode_helper(self) -> None:
        src = Path(__file__).read_text(encoding="utf-8")
        for name in ("_slow_path", "_loud_path", "_mixed_path", "_loud_stderr_path",
                     "_loud_stdout_stderr_path"):
            self.assertIn(f"addCleanup(_unlink_with_bytecode, self.{name})", src, name)
        self.assertIn("addCleanup(_unlink_with_bytecode, p)", src)
        self.assertFalse([s for s in src.splitlines() if "addCleanup(p." "unlink" in s])


class ParallelShardStderrBackpressureRegressionTest(unittest.TestCase):
    """DEF-200-274 第三輪複審 Problem 1：stderr backpressure 真實子行程回歸測試。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§98。"""

    _SLOW_MODULE = f"_zzz_backpressure_repro_a_slow_{os.getpid()}"
    _LOUD_MODULE = f"_zzz_backpressure_repro_z_loud_{os.getpid()}"
    _SLEEP_SECONDS = 2.5
    _PAYLOAD_BYTES = 5_000_000

    def setUp(self) -> None:
        self._shard, self._tests_dir = _scratch_shard_tree(self)
        fd, result_path = tempfile.mkstemp(prefix="backpressure_elapsed_", suffix=".txt")
        os.close(fd)
        self._result_path = Path(result_path)
        self._slow_path = self._tests_dir / f"{self._SLOW_MODULE}.py"
        self._loud_path = self._tests_dir / f"{self._LOUD_MODULE}.py"
        self._slow_path.write_text(
            "import time\n"
            "import unittest\n\n\n"
            "class SlowTest(unittest.TestCase):\n"
            f"    def test_sleep(self):\n        time.sleep({self._SLEEP_SECONDS})\n",
            encoding="utf-8",
        )
        self._loud_path.write_text(
            "import sys\n"
            "import time\n"
            "import unittest\n"
            "from pathlib import Path\n\n\n"
            f"_RESULT = Path({str(self._result_path)!r})\n\n\n"
            "class LoudTest(unittest.TestCase):\n"
            "    def test_write_big_stderr(self):\n"
            "        start = time.monotonic()\n"
            f"        sys.stderr.write('X' * {self._PAYLOAD_BYTES})\n"
            "        sys.stderr.flush()\n"
            "        _RESULT.write_text(str(time.monotonic() - start), encoding='utf-8')\n",
            encoding="utf-8",
        )
        self.addCleanup(_unlink_with_bytecode, self._slow_path)
        self.addCleanup(_unlink_with_bytecode, self._loud_path)
        self.addCleanup(self._result_path.unlink, missing_ok=True)

    def test_loud_shard_stderr_write_does_not_block_on_slow_shard_sleep(self) -> None:
        parallel_shard = self._shard
        module_counts = {self._SLOW_MODULE: 1, self._LOUD_MODULE: 1}
        suite = unittest.TestSuite()

        with mock.patch.object(parallel_shard, "worker_count", return_value=2):
            merged = parallel_shard.run_parallel(suite, self._tests_dir, module_counts)

        self.assertTrue(
            merged.wasSuccessful(),
            f"合成 shard 應該全部通過：errors={merged.errors} failures={merged.failures}",
        )
        self.assertEqual(merged.testsRun, 2)
        elapsed = float(self._result_path.read_text(encoding="utf-8"))
        self.assertLess(
            elapsed, self._SLEEP_SECONDS / 2,
            f"LOUD shard 的 stderr write() 耗時 {elapsed:.3f}s 過於接近 SLOW shard 的"
            f" sleep（{self._SLEEP_SECONDS}s）——stderr backpressure 回歸復發",
        )


class LoadBalancingRegressionTest(unittest.TestCase):
    """DEF-200-274 第四輪：證明動態工作竊取真的達成負載平衡，不靠測試方法數這個
    權重估計準不準。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§99。"""

    _TRIVIAL_MODULE = f"_zzz_loadbalance_repro_trivial_{os.getpid()}"
    _SLOW_MODULE_A = f"_zzz_loadbalance_repro_slow_a_{os.getpid()}"
    _SLOW_MODULE_B = f"_zzz_loadbalance_repro_slow_b_{os.getpid()}"
    _SLEEP_SECONDS = 2.5

    def setUp(self) -> None:
        self._shard, self._tests_dir = _scratch_shard_tree(self)
        self._paths: list[Path] = []

        trivial_path = self._tests_dir / f"{self._TRIVIAL_MODULE}.py"
        methods = "\n\n".join(f"    def test_{i}(self):\n        pass" for i in range(10))
        trivial_path.write_text(
            f"import unittest\n\n\nclass TrivialTest(unittest.TestCase):\n{methods}\n",
            encoding="utf-8",
        )
        self._paths.append(trivial_path)

        for name in (self._SLOW_MODULE_A, self._SLOW_MODULE_B):
            slow_path = self._tests_dir / f"{name}.py"
            # 每支慢模組把自己的起訖時刻寫進同名 .span：判準看「兩段是否重疊」而非總耗時，
            # 機器滿載（pre-push 並行 leg）只會拉長兩段、不會讓真並行變成不重疊。
            slow_path.write_text(
                "import time\n"
                "import unittest\n"
                "from pathlib import Path\n\n\n"
                "class SlowTest(unittest.TestCase):\n"
                "    def test_sleep(self):\n"
                "        start = time.time()\n"
                f"        time.sleep({self._SLEEP_SECONDS})\n"
                "        Path(__file__).with_suffix('.span').write_text(\n"
                "            f'{start} {time.time()}', encoding='utf-8')\n",
                encoding="utf-8",
            )
            self._paths.extend((slow_path, slow_path.with_suffix(".span")))

        for p in self._paths:
            self.addCleanup(_unlink_with_bytecode, p)

    def test_two_slow_modules_run_concurrently_not_sequentially(self) -> None:
        parallel_shard = self._shard
        module_counts = {
            self._TRIVIAL_MODULE: 10,
            self._SLOW_MODULE_A: 1,
            self._SLOW_MODULE_B: 1,
        }
        suite = unittest.TestSuite()

        # worker_count=3（＝模組數）：3 個模組在啟動瞬間各自被 1 條 thread 一次
        # 認領到位，全程零佇列競爭，避免「TRIVIAL 完成後回頭偷認領第二個 SLOW」
        # 這種會疊加兩次 Popen 啟動延遲的複合效應（見上方 docstring 的 Architect
        # finding 段落）。
        with mock.patch.object(parallel_shard, "worker_count", return_value=3):
            merged = parallel_shard.run_parallel(suite, self._tests_dir, module_counts)

        self.assertTrue(
            merged.wasSuccessful(),
            f"合成模組應該全部通過：errors={merged.errors} failures={merged.failures}",
        )
        self.assertEqual(merged.testsRun, 12)
        # 原判準「總耗時 < 1.6×單支」是負載相依的牆鐘門檻：2026-11-18 pre-push 滿載時 pytest
        # 載具量到 4.516s 翻紅（DEF-200-608）。改判兩段時間是否重疊——序列執行必不重疊。
        a_start, a_end = (float(x) for x in (self._tests_dir / f"{self._SLOW_MODULE_A}.span")
                          .read_text(encoding="utf-8").split())
        b_start, b_end = (float(x) for x in (self._tests_dir / f"{self._SLOW_MODULE_B}.span")
                          .read_text(encoding="utf-8").split())
        self.assertTrue(
            a_start < b_end and b_start < a_end,
            f"兩個慢模組時段不重疊（A {a_start:.3f}～{a_end:.3f}、B {b_start:.3f}～{b_end:.3f}）"
            "——動態負載平衡疑似失效，兩個慢模組被綁進同一條 thread 序列執行",
        )


class ParallelShardMergeResultsMissingKeyStillRaisesTest(unittest.TestCase):
    """DEF-200-274 第三輪複審 Problem 2 基準：`merge_results()` 本身維持嚴格、不做
    `.get()` 防護——防護移到呼叫端 `run_parallel()`（見下一支測試）。本測試釘住這個
    現況，證明修復前後 `merge_results()` 對缺鍵 payload 的行為沒有改變：改的是呼叫端
    有沒有把這個例外接住，不是把它吞掉。
    """

    def test_merge_results_raises_keyerror_on_missing_testsrun(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        with self.assertRaises(KeyError):
            parallel_shard.merge_results(
                [{"skipped": [], "errors": [], "failures": [], "unexpectedSuccesses": []}], {},
            )


class ParallelShardRunParallelExceptionSafetyTest(unittest.TestCase):
    """DEF-200-274：`merge_results()` 對缺鍵 payload 拋的 `KeyError` 不是 `SystemExit`，一樣會穿透
    `sentinel_lifecycle.leak_fence()` 的 `rc = run()`（無 try/except）而讓收尾整段不執行；
    `run_parallel()` 必須把任何例外都轉成一筆 `errors` 條目、正常 return。
    """

    def test_a_payload_missing_required_keys_does_not_raise_out_of_run_parallel(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        # 故意缺 "testsRun" 鍵——merge_results() 對它會 KeyError。
        bad_payload = json.dumps(
            {"skipped": [], "errors": [], "failures": [], "unexpectedSuccesses": []}
        )

        class _OkProc:
            returncode = 0

            def communicate(self):
                return bad_payload + "\n", ""

        def fake_popen(argv, **_kwargs):
            return _OkProc()

        with mock.patch.object(parallel_shard, "worker_count", return_value=1), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            try:
                result = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, {"mod.bad": 1},
                )
            except KeyError as exc:
                self.fail(f"run_parallel() 讓 merge_results() 的 KeyError 穿透，未被攔截：{exc}")

        self.assertFalse(result.wasSuccessful(), "缺鍵 payload 應被記成失敗而非靜默通過")
        self.assertEqual(len(result.errors), 1)
        _, reason = result.errors[0]
        self.assertIn("KeyError", reason)


class ParallelShardMergeExceptionLeakFenceIntegrationTest(unittest.TestCase):
    """端到端：`merge_results()` 因缺鍵 payload 拋出 `KeyError` 的情境，真的包進
    `sentinel_lifecycle.leak_fence()`，斷言收尾快照／洩漏比對確實跑完——與既有的
    `ParallelShardCrashLeakFenceIntegrationTest`（shard crash 情境）成對，涵蓋
    Problem 2 指出的「例外而非 SystemExit」這條穿透路徑。
    """

    def test_leak_fence_completes_its_teardown_when_merge_results_raises(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        sentinel_lifecycle = run_root_unittests.sentinel_lifecycle

        class _FakeBackend:
            name = "fake-carrier"

            def __init__(self) -> None:
                self.calls = 0

            def list_jobs(self, _prefix: str) -> list[str]:
                self.calls += 1
                return []

            def evidence_hint(self) -> str:
                return "（假後端：本測試不對真載具取證）"

        backend = _FakeBackend()

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        bad_payload = json.dumps(
            {"skipped": [], "errors": [], "failures": [], "unexpectedSuccesses": []}
        )

        class _OkProc:
            returncode = 0

            def communicate(self):
                return bad_payload + "\n", ""

        def fake_popen(argv, **_kwargs):
            return _OkProc()

        captured: list = []

        def _run() -> int:
            result = parallel_shard.run_parallel(
                suite, Path(__file__).resolve().parent, {"mod.bad": 1},
            )
            captured.append(result)
            return 0 if result.wasSuccessful() else 1

        tmp = Path(tempfile.mkdtemp(prefix="leak-fence-merge-exc-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        trace_env = sentinel_lifecycle.endurance_env.TRACE_DIR_ENV

        with mock.patch.object(parallel_shard, "worker_count", return_value=1), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(sentinel_lifecycle.schedule_backend, "select",
                                  return_value=backend), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(tmp)), \
                mock.patch.dict(os.environ, {trace_env: str(tmp)}):
            try:
                rc = sentinel_lifecycle.leak_fence(_run)
            except KeyError as exc:
                self.fail(f"leak_fence() 的 rc = run() 被 KeyError 打斷：{exc}")

        self.assertEqual(len(captured), 1, "run() 沒有被 leak_fence 真的呼叫到")
        self.assertFalse(captured[0].wasSuccessful())
        self.assertEqual(rc, 1, "run() 判失敗卻沒有傳遞到 leak_fence() 的 rc")
        self.assertEqual(
            backend.calls, 2,
            "leak_fence 前後兩次真排程器快照沒有都執行——"
            "代表 rc = run() 那行被例外打斷，收尾沒跑完",
        )
        trace = tmp / sentinel_lifecycle.LEAK_FENCE_LOG_NAME
        self.assertTrue(trace.is_file(), "leak_fence 沒有落痕跡——收尾沒跑完")


class ParallelShardPopenFailureKillsAlreadyStartedProcsTest(unittest.TestCase):
    """DEF-200-274：`Popen()` 啟動到一半失敗時，已啟動的子行程不得被放生成孤兒——`run_parallel()`
    必須 `kill()`＋`wait()` 它們，再把失敗併入統一例外路徑（合成一筆 `errors`、正常 return）。
    """

    def test_a_later_popen_failure_kills_already_started_procs(self) -> None:
        """DEF-200-274：動態佇列下 Popen 由多條 worker thread 併發呼叫、先後不確定——假 Popen 改依
        argv 的模組名決定成敗（`mod.b` 恆失敗、`mod.a` 恆成功），斷言不依賴 thread 排程順序。"""
        parallel_shard = run_root_unittests.parallel_shard

        class _FakeProc:
            def __init__(self) -> None:
                self.killed = False
                self.waited = False
                # 本 mock 原本漏了 `returncode`（成功 Popen 的分支一定會存取它）：舊版只取第一筆
                # 例外 raise，讓 mod.b 的 OSError 蓋過意外的 AttributeError、mod.a 從未被獨立驗證。
                self.returncode = 0

            def kill(self) -> None:
                self.killed = True

            def wait(self, timeout=None) -> None:
                self.waited = True

            def communicate(self):
                return "", ""

        started: list = []
        started_lock = threading.Lock()

        def fake_popen(argv, **_kwargs):
            module = argv[3]
            if module == "mod.b":
                raise OSError("boom: mod.b Popen failed")
            proc = _FakeProc()
            with started_lock:
                started.append(proc)
            return proc

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])

        with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            try:
                result = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, {"mod.a": 1, "mod.b": 1},
                )
            except OSError as exc:
                self.fail(f"run_parallel() 讓 Popen() 失敗的例外穿透，未被攔截：{exc}")

        self.assertEqual(len(started), 1, "應該只成功啟動 mod.a 這個子行程")
        self.assertTrue(
            started[0].killed,
            "mod.b 的 Popen 失敗時，已啟動的 mod.a 子行程沒有被 kill()——孤兒子行程",
        )
        self.assertFalse(result.wasSuccessful())


class ParallelShardMultipleThreadFailuresAreAllReportedTest(unittest.TestCase):
    """DEF-200-274 第四輪 Architect 複審阻斷條件：`run_parallel()` 此前只用
    `thread_errors.get_nowait()` 取**第一筆**例外就 `raise`，兩條以上 worker thread
    幾乎同時失敗時，其餘例外物件永遠留在佇列裡、從未被印出——診斷資訊真的遺失。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§100。"""

    def test_three_simultaneous_popen_failures_all_surface_in_the_error_text(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        def fake_popen(argv, **_kwargs):
            module = argv[3]
            raise OSError(f"boom: {module} Popen failed")

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        modules = {"mod.x": 1, "mod.y": 1, "mod.z": 1}

        with mock.patch.object(parallel_shard, "worker_count", return_value=3), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            try:
                result = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, modules,
                )
            except OSError as exc:
                self.fail(f"run_parallel() 讓 Popen() 失敗的例外穿透，未被攔截：{exc}")

        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.errors), 1, "run_parallel() 本身的例外合成一筆 errors 條目")
        _, reason = result.errors[0]
        for module in modules:
            self.assertIn(
                f"{module} Popen failed",
                reason,
                f"合併後的例外訊息裡看不到 {module} 那一筆失敗——多筆例外只留了其中幾筆，"
                "回到修復前『只取第一筆就 raise』的靜默漏失",
            )


class ParallelShardWorkerThreadBaseExceptionDoesNotEscapeTest(unittest.TestCase):
    """DEF-200-274 Architect finding 1(a)：worker thread 內拋出非 `Exception` 的 `BaseException`
    （如 `SystemExit`）不得穿透 `run_parallel()`——`_crash_fallback()` 直接收尾、不靠外層
    `except Exception` 篩型別。刻意用 `SystemExit` 而非 `OSError`：後者換不出這個型別缺口。
    """

    def test_worker_thread_system_exit_is_captured_not_propagated(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        def fake_popen(argv, **_kwargs):
            raise SystemExit("boom: simulated non-Exception BaseException")

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])

        with mock.patch.object(parallel_shard, "worker_count", return_value=1), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            try:
                result = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, {"mod.exit": 1},
                )
            except SystemExit as exc:
                self.fail(f"run_parallel() 讓 worker thread 的 SystemExit 穿透，未被攔截：{exc}")

        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.errors), 1)
        _, reason = result.errors[0]
        self.assertIn("simulated non-Exception BaseException", reason)


class ParallelShardRealSubprocessProtocolIntegrationTest(unittest.TestCase):
    """DEF-200-274 第三輪複審 Problem 3：涵蓋 `run_parallel()`/`_worker_main()` JSON
    協定通道本身的真實子行程整合測試，刻意**不** mock `subprocess.Popen`。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§101。"""

    _MIXED_MODULE = f"_zzz_protocol_repro_a_mixed_{os.getpid()}"
    _LOUD_STDERR_MODULE = f"_zzz_protocol_repro_b_loud_stderr_{os.getpid()}"
    _LOUD_STDOUT_STDERR_MODULE = f"_zzz_protocol_repro_c_loud_stdout_stderr_{os.getpid()}"
    _SLEEP_SECONDS = 2.0
    _PAYLOAD_BYTES = 5_000_000
    _HARD_TIMEOUT_SECONDS = _SLEEP_SECONDS + 15

    def setUp(self) -> None:
        self._shard, self._tests_dir = _scratch_shard_tree(self)

        fd_b, result_path_b = tempfile.mkstemp(prefix="protocol_loud_b_elapsed_", suffix=".txt")
        os.close(fd_b)
        fd_c, result_path_c = tempfile.mkstemp(prefix="protocol_loud_c_elapsed_", suffix=".txt")
        os.close(fd_c)
        self._result_path_b = Path(result_path_b)
        self._result_path_c = Path(result_path_c)

        self._mixed_path = self._tests_dir / f"{self._MIXED_MODULE}.py"
        self._loud_stderr_path = self._tests_dir / f"{self._LOUD_STDERR_MODULE}.py"
        self._loud_stdout_stderr_path = self._tests_dir / f"{self._LOUD_STDOUT_STDERR_MODULE}.py"

        self._mixed_path.write_text(
            "import time\n"
            "import unittest\n\n\n"
            "class MixedResultsTest(unittest.TestCase):\n"
            f"    def test_a_sleep(self):\n        time.sleep({self._SLEEP_SECONDS})\n\n"
            "    def test_b_pass(self):\n        pass\n\n"
            "    def test_c_fail(self):\n"
            "        self.assertEqual(1, 2, 'deliberate failure for protocol test')\n\n"
            "    def test_d_error(self):\n"
            "        raise RuntimeError('deliberate error for protocol test')\n\n"
            "    def test_e_skip(self):\n"
            "        self.skipTest('deliberate skip for protocol test')\n\n"
            "    @unittest.expectedFailure\n"
            "    def test_f_unexpected_success(self):\n        pass\n",
            encoding="utf-8",
        )
        self._loud_stderr_path.write_text(
            "import sys\n"
            "import time\n"
            "import unittest\n"
            "from pathlib import Path\n\n\n"
            f"_RESULT = Path({str(self._result_path_b)!r})\n"
            "_start = time.monotonic()\n"
            f"sys.stderr.write('Y' * {self._PAYLOAD_BYTES})\n"
            "sys.stderr.flush()\n"
            "_RESULT.write_text(str(time.monotonic() - _start), encoding='utf-8')\n\n\n"
            "class LoudStderrTest(unittest.TestCase):\n"
            "    def test_pass(self):\n        pass\n",
            encoding="utf-8",
        )
        self._loud_stdout_stderr_path.write_text(
            "import sys\n"
            "import time\n"
            "import unittest\n"
            "from pathlib import Path\n\n\n"
            f"_RESULT = Path({str(self._result_path_c)!r})\n"
            "_start = time.monotonic()\n"
            f"sys.stdout.write('Z' * {self._PAYLOAD_BYTES})\n"
            "sys.stdout.flush()\n"
            f"sys.stderr.write('Z' * {self._PAYLOAD_BYTES})\n"
            "sys.stderr.flush()\n"
            "_RESULT.write_text(str(time.monotonic() - _start), encoding='utf-8')\n\n\n"
            "class LoudStdoutStderrTest(unittest.TestCase):\n"
            "    def test_pass(self):\n        pass\n",
            encoding="utf-8",
        )
        self.addCleanup(_unlink_with_bytecode, self._mixed_path)
        self.addCleanup(_unlink_with_bytecode, self._loud_stderr_path)
        self.addCleanup(_unlink_with_bytecode, self._loud_stdout_stderr_path)
        self.addCleanup(self._result_path_b.unlink, missing_ok=True)
        self.addCleanup(self._result_path_c.unlink, missing_ok=True)

    def test_real_subprocess_protocol_channel_and_stderr_backpressure(self) -> None:
        parallel_shard = self._shard
        module_counts = {
            self._MIXED_MODULE: 6,
            self._LOUD_STDERR_MODULE: 1,
            self._LOUD_STDOUT_STDERR_MODULE: 1,
        }
        suite = unittest.TestSuite()
        result_holder: dict = {}

        def _call() -> None:
            result_holder["merged"] = parallel_shard.run_parallel(
                suite, self._tests_dir, module_counts,
            )

        said = io.StringIO()
        with mock.patch.object(parallel_shard, "worker_count", return_value=3), \
                mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), \
                contextlib.redirect_stdout(said):
            thread = threading.Thread(target=_call, daemon=True)
            thread.start()
            thread.join(timeout=self._HARD_TIMEOUT_SECONDS)

        self.assertFalse(
            thread.is_alive(),
            f"run_parallel() 逾時 {self._HARD_TIMEOUT_SECONDS}s 未返回——"
            "疑似 stderr backpressure 死鎖復發，真實子行程被 pipe buffer 卡死",
        )
        # 非綠守衛只認逐支列名（APD §21.12 十一）：CI 上只有真的通過的才印
        named = [ln.split(" ", 1)[1] for ln in said.getvalue().splitlines()
                 if ln.startswith("PASSED ")]
        self.assertEqual(sorted(n.split(".", 1)[1] for n in named), [
            "LoudStderrTest.test_pass", "LoudStdoutStderrTest.test_pass",
            "MixedResultsTest.test_a_sleep", "MixedResultsTest.test_b_pass"])
        self.assertIn("merged", result_holder, "run_parallel() 沒有正常回傳結果")
        merged = result_holder["merged"]

        # (a) 協定通道本身：三個真實 subprocess 各自印出的一行 JSON 都被正確
        # json.loads 並經 merge_results() 彙總成數量與型別正確的結果。
        self.assertEqual(merged.testsRun, 8)
        self.assertFalse(merged.wasSuccessful())
        self.assertEqual(len(merged.skipped), 1, f"skipped={merged.skipped}")
        self.assertIn("test_e_skip", merged.skipped[0][0].id())
        self.assertEqual(len(merged.errors), 1, f"errors={merged.errors}")
        self.assertIn("test_d_error", merged.errors[0][0].id())
        self.assertEqual(len(merged.failures), 1, f"failures={merged.failures}")
        self.assertIn("test_c_fail", merged.failures[0][0].id())
        self.assertEqual(
            len(merged.unexpectedSuccesses), 1, f"unexpectedSuccesses={merged.unexpectedSuccesses}"
        )
        self.assertIn("test_f_unexpected_success", merged.unexpectedSuccesses[0].id())

        # (b) stderr 管線行為：兩個「LOUD」shard 各自寫入遠超過 OS pipe buffer
        # （常見 64KB）的內容，量到的耗時應與 SLOW shard 的 sleep 秒數無關
        # （近乎瞬間完成），而非被卡到 SLOW shard 的 communicate() 完成才解除。
        elapsed_b = float(self._result_path_b.read_text(encoding="utf-8"))
        elapsed_c = float(self._result_path_c.read_text(encoding="utf-8"))
        self.assertLess(
            elapsed_b, self._SLEEP_SECONDS / 2,
            f"LOUD(stderr) shard 的寫入耗時 {elapsed_b:.3f}s 過於接近 SLOW shard 的"
            f" sleep（{self._SLEEP_SECONDS}s）——stderr backpressure 回歸復發",
        )
        self.assertLess(
            elapsed_c, self._SLEEP_SECONDS / 2,
            f"LOUD(stdout+stderr) shard 的寫入耗時 {elapsed_c:.3f}s 過於接近 SLOW shard 的"
            f" sleep（{self._SLEEP_SECONDS}s）——stderr backpressure 回歸復發",
        )


class ParallelTimingCacheLoadHintsTest(unittest.TestCase):
    """DEF-200-274 第九輪 D2：`tools/lib/parallel_timing_cache.py` 的
    `read_json()`／`load_hints()` 純函式紅綠自證。"""

    def _ptc(self):
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_read_json_missing_file_returns_empty(self) -> None:
        # R69：不得用 POSIX 絕對路徑字面值斷言（Windows 上會渲染成反斜線、字面值
        # 必然落空）——改用「存在的暫存目錄 + 保證不存在的檔名」表達同一件事。
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_missing_") as td:
            missing = Path(td) / "no-such-file-xyz.json"
            self.assertEqual(ptc.read_json(missing), {})

    def test_read_json_invalid_json_returns_empty(self) -> None:
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_") as td:
            bad = Path(td) / "bad.json"
            bad.write_text("{not valid json", encoding="utf-8")
            self.assertEqual(ptc.read_json(bad), {})

    def test_read_json_non_dict_returns_empty(self) -> None:
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_") as td:
            arr = Path(td) / "arr.json"
            arr.write_text("[1, 2, 3]", encoding="utf-8")
            self.assertEqual(ptc.read_json(arr), {})

    def test_read_json_filters_non_numeric_and_bool_values(self) -> None:
        """第九輪批評 D2-BOOL-COERCED-AS-TIMING 回歸鎖：bool 是 int 子類別，
        `{"mod": true}` 不得被 `float()` 轉成 1.0 秒。"""
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_") as td:
            mixed = Path(td) / "mixed.json"
            mixed.write_text(
                json.dumps({"a": 1.5, "b": "nope", "c": True, "d": False, "e": 2}),
                encoding="utf-8",
            )
            self.assertEqual(ptc.read_json(mixed), {"a": 1.5, "e": 2.0})

    def test_load_hints_prefers_live_over_seed_and_filters_by_keys(self) -> None:
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_") as td:
            seed = Path(td) / "seed.json"
            live = Path(td) / "live.json"
            seed.write_text(json.dumps({"mod.a": 10.0, "mod.b": 20.0}), encoding="utf-8")
            live.write_text(json.dumps({"mod.a": 99.0}), encoding="utf-8")
            with mock.patch.object(ptc, "SEED_PATH", seed), \
                 mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                hints = ptc.load_hints({"mod.a", "mod.b", "mod.c"})
        self.assertEqual(hints, {"mod.a": 99.0, "mod.b": 20.0},
                          "活體快取應覆蓋種子；不在 keys 內或缺席的鍵不應出現")


class ParallelTimingCacheOrderDispatchUnitsTest(unittest.TestCase):
    """`order_dispatch_units()`：`hints={}` 時與舊排序位元級相同（零回歸承諾）；
    已知鍵優先於未知鍵；已知鍵之間依秒數遞減。"""

    def _ptc(self):
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_empty_hints_matches_legacy_test_count_ordering(self) -> None:
        ptc = self._ptc()
        units = {"a": 3, "b": 1, "c": 2}
        legacy = sorted(units, key=lambda m: (-units[m], m))
        self.assertEqual(ptc.order_dispatch_units(units, {}), legacy)

    def test_known_keys_come_before_unknown_keys(self) -> None:
        ptc = self._ptc()
        units = {"known": 1, "unknown": 100}
        hints = {"known": 5.0}
        self.assertEqual(ptc.order_dispatch_units(units, hints), ["known", "unknown"])

    def test_known_keys_sorted_by_seconds_descending(self) -> None:
        ptc = self._ptc()
        units = {"a": 1, "b": 1, "c": 1}
        hints = {"a": 10.0, "b": 30.0, "c": 20.0}
        self.assertEqual(ptc.order_dispatch_units(units, hints), ["b", "c", "a"])


class ParallelTimingCacheSaveLiveCacheTest(unittest.TestCase):
    """`save_live_cache()`：成功寫入可被 `read_json()` 讀回；寫入失敗只印 warning。"""

    def _ptc(self):
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_save_then_read_round_trips(self) -> None:
        """觀測到的鍵原樣寫回；帶點鍵額外回填父前綴（`mod.a`+`mod.b` 加總
        寫入 `mod`，見 `save_live_cache()` docstring〈WHY 父鍵需要每輪回填〉）。
        """
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_save_") as td:
            live = Path(td) / "live.json"
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                ptc.save_live_cache({"mod.a": 1.25, "mod.b": 2.5})
                readback = ptc.read_json(live)
        self.assertEqual(readback, {"mod": 3.75, "mod.a": 1.25, "mod.b": 2.5})

    def test_write_failure_prints_warning_and_does_not_raise(self) -> None:
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_save_fail_") as td:
            live = Path(td) / "live.json"
            buf = io.StringIO()
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live), \
                 mock.patch.object(Path, "write_text", side_effect=OSError("boom")), \
                 contextlib.redirect_stderr(buf):
                ptc.save_live_cache({"mod.a": 1.0})
        self.assertIn("寫入失敗", buf.getvalue())


class ParallelTimingCacheSaveLiveCacheMergePruneTest(unittest.TestCase):
    """DEF-200-363 第十五輪：`save_live_cache()` 從整檔覆寫改為
    read-merge-prune-write——受測模組 `tools/lib/parallel_timing_cache.py`。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§102。"""

    def _ptc(self):
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_disjoint_key_sets_across_two_saves_both_survive(self) -> None:
        """(a) 不相交鍵集合皆保留：`m_a`（父鍵）與 `m_a.C1`（子鍵）先後被觀測
        後皆存活；`m_a` 的值在第二輪回填為子鍵 `m_a.C1` 的加總（2.0），取代
        第一輪的舊值（1.0）——回填會**改寫**父鍵的值，不是單純保留舊值。
        """
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_merge_") as td:
            live = Path(td) / "live.json"
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                ptc.save_live_cache({"m_a": 1.0})
                ptc.save_live_cache({"m_a.C1": 2.0})
                readback = ptc.read_json(live)
        self.assertEqual(readback, {"m_a": 2.0, "m_a.C1": 2.0})

    def test_dead_module_key_is_pruned_live_module_key_backfills_from_child(
        self,
    ) -> None:
        """(b) 死鍵剪枝＋活鍵回填：`dead_mod` 這輪未被任何鍵（直接或透過子鍵）
        觀測到 ⇒ 剪掉；`live_mod` 這輪透過子鍵 `live_mod.C` 被間接觀測到 ⇒
        回填為子鍵的值（1.0），取代第一輪凍結的舊值（3.0）——這正是本次修法
        要的行為：父鍵持續追蹤『這一輪子鍵測出來的真實總和』，不再凍結在
        歷史某一刻（見 `save_live_cache()` docstring〈WHY 父鍵需要每輪回填〉）。
        """
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_prune_") as td:
            live = Path(td) / "live.json"
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                ptc.save_live_cache({"dead_mod": 5.0, "live_mod": 3.0})
                ptc.save_live_cache({"live_mod.C": 1.0})
                readback = ptc.read_json(live)
        self.assertNotIn("dead_mod", readback)
        self.assertIn("live_mod", readback)
        self.assertIn("live_mod.C", readback)
        self.assertEqual(
            readback["live_mod"], 1.0,
            "應回填為本輪子鍵 live_mod.C 的值，取代第一輪凍結的舊值 3.0")
        self.assertEqual(readback["live_mod.C"], 1.0)

    def test_module_key_survives_split_round_and_candidate_still_flagged(self) -> None:
        """端到端：模組鍵在被自動細分成 class 鍵的那一輪觀測後仍存活於活體快取（不退回種子檔的
        舊數字），值回填為本輪 class 鍵加總（100.0+123.0=223.0，取代舊值 150.0），且下一輪
        `auto_class_level_candidates()` 仍判定該模組需細分。模組名用本檔 `__name__`（已知可
        import、無 setUpModule/tearDownModule），避免真的 import 重量級測試檔。"""
        ptc = self._ptc()
        target = __name__
        with tempfile.TemporaryDirectory(prefix="ptc_e2e_") as td:
            seed = Path(td) / "seed.json"
            live = Path(td) / "live.json"
            seed.write_text(json.dumps({target: 46.7}), encoding="utf-8")
            fillers = {f"_filler_{i}": 1.0 for i in range(12)}
            with mock.patch.object(ptc, "SEED_PATH", seed), \
                    mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                # 第 N 輪：模組級觀測。
                ptc.save_live_cache({target: 150.0, **fillers})
                # 第 N+1 輪：該模組被自動細分成 class 鍵觀測，模組級鍵本身
                # 未出現在這次的 module_timings 裡。
                ptc.save_live_cache(
                    {f"{target}.A": 100.0, f"{target}.B": 123.0, **fillers})
                hints = ptc.load_hints({target, *fillers})
                all_hints = ptc.load_hints(
                    {target, f"{target}.A", f"{target}.B", *fillers})
            self.assertEqual(
                hints[target], 223.0,
                "模組鍵應回填為本輪 class 鍵（.A+.B）的加總，不退回種子檔的"
                "舊數字（46.7），也不凍結在被拆分前的舊模組值（150.0）")
        dg = run_root_unittests.dispatch_granularity
        candidates = dg.auto_class_level_candidates(all_hints, worker_count=13)
        self.assertIn(target, candidates)

    def test_save_live_cache_merge_prune_survives_three_level_keys(self) -> None:
        """D1：類別鍵被細分成方法鍵的那一輪，類別鍵與模組鍵雖不在 `module_timings` 裡，仍因模組前綴
        在 `observed_modules` 而存活，且回填為本輪三個方法鍵加總（20.0+24.0+22.0=66.0，取代舊值
        150.0；見 `save_live_cache()` docstring〈WHY 父鍵需要每輪回填〉），三層鍵不互相誤剪。"""
        ptc = self._ptc()
        target = __name__
        with tempfile.TemporaryDirectory(prefix="ptc_method_merge_") as td:
            live = Path(td) / "live.json"
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                # 第 N 輪：類別級觀測（尚未被自動細分到方法級）。
                ptc.save_live_cache({f"{target}.C": 150.0})
                # 第 N+1 輪：該類別被自動細分成方法鍵觀測，類別級鍵本身未出現
                # 在這次的 module_timings 裡。
                ptc.save_live_cache({
                    f"{target}.C.m1": 20.0, f"{target}.C.m2": 24.0,
                    f"{target}.C.m3": 22.0,
                })
                readback = ptc.read_json(live)
        self.assertEqual(
            readback.get(target), 66.0,
            "模組鍵應回填為本輪三個方法鍵的加總，追蹤真實現況")
        self.assertEqual(
            readback.get(f"{target}.C"), 66.0,
            "類別鍵應回填為本輪三個方法鍵的加總，取代第 N 輪的舊值 150.0，"
            "不因方法級細分被剪或凍結")
        self.assertEqual(readback.get(f"{target}.C.m1"), 20.0)
        self.assertEqual(readback.get(f"{target}.C.m2"), 24.0)
        self.assertEqual(readback.get(f"{target}.C.m3"), 22.0)

    def test_method_level_key_survives_split_round_and_candidate_still_flagged(
        self,
    ) -> None:
        """D1 版（`test_module_key_survives_split_round_and_candidate_still_flagged` 的類別級
        姊妹）：連續兩輪決策一致、不因快取結構改變而震盪——方法鍵加總 20.0×3=60.0（刻意與舊值
        相同，驗『守恆時數字不變』），下一輪 `auto_method_level_candidates()` 仍判同類別為候選。"""
        ptc = self._ptc()
        dg = run_root_unittests.dispatch_granularity
        cls = _TopLevelDispatchFixtureMultiMethod
        class_key = f"{__name__}.{cls.__qualname__}"
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        fillers = {f"_ml_filler_{i}": 5.0 for i in range(20)}
        with tempfile.TemporaryDirectory(prefix="ptc_ml_e2e_") as td:
            live = Path(td) / "live.json"
            with mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                # 第 N 輪：類別級觀測（尚未被自動細分到方法級）。
                ptc.save_live_cache({class_key: 60.0, **fillers})
                # 第 N+1 輪：該類別被自動細分成方法鍵觀測，類別級鍵本身未出現
                # 在這次的 module_timings 裡。
                ptc.save_live_cache({
                    f"{class_key}.test_a": 20.0, f"{class_key}.test_b": 20.0,
                    f"{class_key}.test_c": 20.0, **fillers,
                })
                class_hints = ptc.load_hints({class_key, *fillers})
            self.assertEqual(
                class_hints[class_key], 60.0,
                "類別鍵應回填為本輪三個方法鍵的加總（20+20+20），與第 N 輪的"
                "舊值恰好相同（總量守恆），不因方法級細分而消失或歸零")
        candidates = dg.auto_method_level_candidates(tests, class_hints, worker_count=5)
        self.assertIn(
            (cls.__module__, cls.__qualname__), candidates,
            "下一輪仍應判定該類別為方法級候選——決策不因快取結構改變而震盪")


class ParallelTimingCacheStalenessReportTest(unittest.TestCase):
    """`staleness_report()`：重疊率高於門檻回 `None`；低於門檻回訊息且含
    `refresh_parallel_timing_seed.py`；任一邊為空回 `None`。"""

    def _ptc(self):
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_high_overlap_returns_none(self) -> None:
        ptc = self._ptc()
        data = {f"mod.{i}": float(100 - i) for i in range(20)}
        self.assertIsNone(ptc.staleness_report(data, dict(data)))

    def test_low_overlap_returns_message_naming_the_refresh_tool(self) -> None:
        ptc = self._ptc()
        seed = {f"seed.{i}": float(100 - i) for i in range(20)}
        live = {f"live.{i}": float(100 - i) for i in range(20)}
        msg = ptc.staleness_report(seed, live)
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("refresh_parallel_timing_seed.py", msg)

    def test_either_side_empty_returns_none(self) -> None:
        ptc = self._ptc()
        self.assertIsNone(ptc.staleness_report({}, {"a": 1.0}))
        self.assertIsNone(ptc.staleness_report({"a": 1.0}, {}))

    def test_current_staleness_report_is_none_right_after_a_refresh(self) -> None:
        """DEF-200-386（a）：`current_staleness_report()` 直接讀磁碟上的 `SEED_PATH`／
        `LIVE_CACHE_PATH`——剛跑完 `refresh_parallel_timing_seed.py`（live 原樣寫成 seed）那一刻
        兩邊逐鍵相同、重疊率必為 100%，不得回報過期；鎖住『讀磁碟』這個修法本身。"""
        ptc = self._ptc()
        with tempfile.TemporaryDirectory(prefix="ptc_current_report_") as td:
            seed = Path(td) / "seed.json"
            live = Path(td) / "live.json"
            data = {f"mod.{i}": float(100 - i) for i in range(20)}
            seed.write_text(json.dumps(data), encoding="utf-8")
            live.write_text(json.dumps(data), encoding="utf-8")
            with mock.patch.object(ptc, "SEED_PATH", seed), \
                    mock.patch.object(ptc, "LIVE_CACHE_PATH", live):
                self.assertIsNone(ptc.current_staleness_report())


class RunParallelPersistsLiveCacheOnlyForLargeRunsTest(unittest.TestCase):
    """第九輪批評 D2-TEST-MOCK-TARGET-WRONG 接受並修正：mock 目標必須是
    `parallel_shard.parallel_timing_cache.save_live_cache`（`parallel_shard` 模組
    本身透過 `import parallel_timing_cache` 把該模組物件掛在自己的命名空間下）。
    <20 個派工單位的既有合成測試不觸發寫入；>=20 個才觸發。
    """

    @staticmethod
    def _fake_popen_factory():
        class _FakeProc:
            returncode = 0

            def communicate(self):
                return (
                    json.dumps({
                        "testsRun": 1, "skipped": [], "errors": [], "failures": [],
                        "unexpectedSuccesses": [],
                    }) + "\n",
                    "",
                )

        def fake_popen(argv, **_kwargs):
            return _FakeProc()

        return fake_popen

    def test_small_run_does_not_persist_live_cache(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        suite = unittest.TestSuite()
        modules = {f"mod.{i}": 1 for i in range(3)}
        with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                mock.patch.object(parallel_shard.subprocess, "Popen",
                                   side_effect=self._fake_popen_factory()), \
                mock.patch.object(parallel_shard.parallel_timing_cache, "save_live_cache") as saved:
            parallel_shard.run_parallel(suite, Path(__file__).resolve().parent, modules)
        saved.assert_not_called()

    def test_large_run_persists_live_cache(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        suite = unittest.TestSuite()
        modules = {f"mod.{i}": 1 for i in range(25)}
        with mock.patch.object(parallel_shard, "worker_count", return_value=4), \
                mock.patch.object(parallel_shard.subprocess, "Popen",
                                   side_effect=self._fake_popen_factory()), \
                mock.patch.object(parallel_shard.parallel_timing_cache, "save_live_cache") as saved:
            parallel_shard.run_parallel(suite, Path(__file__).resolve().parent, modules)
        saved.assert_called_once()

    def test_every_finished_unit_prints_a_flushed_progress_line(self) -> None:
        """WHY：全套輸出導檔時 Python 整塊緩衝，跑完前檔案是 0 bytes——2026-11-15 掌舵者看到
        「沒有續跑」其實是還在跑。每完成一個派工單位必須即時印一行且 `flush=True`；拿掉 flush
        或少印任何一個單位，這條就紅。"""
        parallel_shard = run_root_unittests.parallel_shard
        modules = {f"mod.{i}": 1 for i in range(5)}
        with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                mock.patch.object(parallel_shard.subprocess, "Popen",
                                   side_effect=self._fake_popen_factory()), \
                mock.patch("builtins.print") as printed:
            parallel_shard.run_parallel(
                unittest.TestSuite(), Path(__file__).resolve().parent, modules)
        lines = [(c.args[0], c.kwargs) for c in printed.call_args_list if c.args]
        progress = [(t, k) for t, k in lines if str(t).startswith("[progress] ")]
        self.assertEqual(sorted(t.split()[1] for t, _ in progress),
                         [f"{i}/5" for i in range(1, 6)])
        self.assertEqual({t.split()[2] for t, _ in progress}, set(modules))
        self.assertTrue(all(k.get("flush") is True for _, k in progress), progress)
        workers = [k for t, k in lines if str(t).startswith("[cpu_budget] root-unittest")]
        self.assertEqual([k.get("flush") for k in workers], [True])


class RunParallelStalenessAdvisoryCiSymmetryTest(unittest.TestCase):
    """DEF-200-274 第十輪 D2：`run_parallel()` 的種子過期 advisory 與 `report_dispatch_imbalance()`
    對稱——CI 上（`GITHUB_ACTIONS=true`）也多印一行 `::warning::`，非 CI 維持純文字不變。"""

    _STALE_MSG = (
        "⚠️ 平行派工計時種子檔可能已過期：種子與活體快取的 Top-8 熱點重疊率僅 "
        "0%（門檻 50%）——考慮執行 `python tools/refresh_parallel_timing_seed.py` "
        "重新產生種子檔"
    )

    @staticmethod
    def _fake_popen_factory():
        class _FakeProc:
            returncode = 0

            def communicate(self):
                return (
                    json.dumps({
                        "testsRun": 1, "skipped": [], "errors": [], "failures": [],
                        "unexpectedSuccesses": [],
                    }) + "\n",
                    "",
                )

        def fake_popen(argv, **_kwargs):
            return _FakeProc()

        return fake_popen

    def _run_with_stale_seed(self) -> str:
        """真跑一次涵蓋 >= `_CACHE_PERSIST_MIN_UNITS` 個模組的 `run_parallel()`，
        mock `staleness_report()` 直接回傳過期訊息——`staleness_report()` 判準
        本身已由既有 `ParallelTimingCache*Test` 獨立鎖住，這裡只驗
        `run_parallel()` 收到非 None 訊息之後的列印分支。
        """
        parallel_shard = run_root_unittests.parallel_shard
        suite = unittest.TestSuite()
        modules = {f"mod.{i}": 1 for i in range(25)}
        buf = io.StringIO()
        with mock.patch.object(parallel_shard, "worker_count", return_value=4), \
                mock.patch.object(parallel_shard.subprocess, "Popen",
                                   side_effect=self._fake_popen_factory()), \
                mock.patch.object(parallel_shard.parallel_timing_cache, "save_live_cache"), \
                mock.patch.object(parallel_shard.parallel_timing_cache, "staleness_report",
                                   return_value=self._STALE_MSG), \
                contextlib.redirect_stdout(buf):
            parallel_shard.run_parallel(suite, Path(__file__).resolve().parent, modules)
        return buf.getvalue()

    def test_stale_seed_on_ci_prints_warning_annotation(self) -> None:
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False):
            output = self._run_with_stale_seed()
        warning_lines = [ln for ln in output.splitlines() if ln.startswith("::warning::")]
        self.assertEqual(
            len(warning_lines), 1,
            f"CI 上種子過期 advisory 應恰印 1 行 ::warning:: annotation，實際：{warning_lines}")
        self.assertIn("過期", warning_lines[0])

    def test_stale_seed_off_ci_has_no_warning_annotation(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GITHUB_ACTIONS", None)
            output = self._run_with_stale_seed()
        self.assertNotIn("::warning::", output)
        self.assertIn("過期", output)


class RunParallelStalenessAdvisoryReadsMergedLiveCacheTest(unittest.TestCase):
    """DEF-200-386（b）回歸鎖：`run_parallel()` 的過期 advisory 必須比對 `save_live_cache()` 合併
    寫回磁碟後的活體快取，不是本輪原始 `module_timings`（未經 `kept_previous` 合併）。場景：只派工
    `pkgNN.Fresh`，活體快取預放不會被重新觀測的舊 class 鍵 `pkgNN.Old`，種子檔＝本輪應合併出的完整
    圖像；退回舊行為則比較面漏掉 `pkgNN.Old`／`pkgNN` 兩層 40 個鍵、重疊率跌破門檻而誤印過期。
    """

    _N_GROUPS = 20
    _DELAY_STEP_SEC = 0.01  # 遠大於一般排程抖動，讓 i 越小 elapsed 越大這個排序可靠成立。

    @classmethod
    def _fake_popen_factory(cls, tls: threading.local):
        class _FakeProc:
            returncode = 0

            def __init__(self, delay: float):
                self._delay = delay

            def communicate(self):
                tls.v = getattr(tls, "v", 0.0) + self._delay
                return (
                    json.dumps({
                        "testsRun": 1, "skipped": [], "errors": [], "failures": [],
                        "unexpectedSuccesses": [],
                    }) + "\n",
                    "",
                )

        def fake_popen(argv, **_kwargs):
            module = argv[-1]  # 形如 "pkg07.Fresh"
            i = int(module.split(".", 1)[0][3:])
            delay = (cls._N_GROUPS - i) * cls._DELAY_STEP_SEC
            return _FakeProc(delay)

        return fake_popen

    def test_hidden_retained_sibling_keys_do_not_trigger_a_false_stale_warning(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        ptc = parallel_shard.parallel_timing_cache
        n = self._N_GROUPS
        modules = {f"pkg{i:02d}.Fresh": 1 for i in range(n)}

        with tempfile.TemporaryDirectory(prefix="ptc_hidden_sibling_") as td:
            seed_path = Path(td) / "seed.json"
            live_path = Path(td) / "live.json"
            pre_existing_live = {f"pkg{i:02d}.Old": 0.0 for i in range(n)}
            live_path.write_text(json.dumps(pre_existing_live), encoding="utf-8")
            seed = dict(pre_existing_live)
            for i in range(n):
                value = float(n - i)
                seed[f"pkg{i:02d}"] = value
                seed[f"pkg{i:02d}.Fresh"] = value
            seed_path.write_text(json.dumps(seed), encoding="utf-8")

            buf = io.StringIO()
            tls = threading.local()
            real_monotonic = time.monotonic
            with mock.patch.object(ptc, "SEED_PATH", seed_path), \
                    mock.patch.object(ptc, "LIVE_CACHE_PATH", live_path), \
                    mock.patch.object(parallel_shard, "worker_count", return_value=4), \
                    mock.patch.object(
                        parallel_shard.time, "monotonic",
                        side_effect=lambda: real_monotonic() + getattr(tls, "v", 0.0)), \
                    mock.patch.object(parallel_shard.subprocess, "Popen",
                                       side_effect=self._fake_popen_factory(tls)), \
                    contextlib.redirect_stdout(buf):
                parallel_shard.run_parallel(
                    unittest.TestSuite(), Path(__file__).resolve().parent, modules)
            output = buf.getvalue()
            self.assertNotIn(
                "過期", output,
                f"合併後活體快取應與種子檔高度重疊，不該印過期警告，實際輸出：{output}")
            # 白盒複查：確認磁碟活體快取真的把 Old 舊鍵留下來了，否則上面「不印
            # 過期」有可能只是巧合，不是真的在測 kept_previous 合併語意。
            merged_live = ptc.read_json(live_path)
            for i in range(n):
                self.assertIn(f"pkg{i:02d}.Old", merged_live,
                               "save_live_cache() 的 kept_previous 應保留同前綴的舊 class 鍵")


class ParallelMergeResultSkipCensusParityTest(unittest.TestCase):
    """DEF-200-274 第十輪 SA-01：`merge_results()` 的 `_MergedResult` 餵給 `report_skip_census()`
    （連帶 `report_windows_skip_tag_exemption_problems()`）的語意，必須與序列
    `unittest.TextTestRunner` 的原生結果一致。worker 只為真 tools/tests 設計（`start_dir` 斷言），
    故手造 per-worker payload：同批合成測試真跑一次，以 `_entries()` 序列化再交 `merge_results()`。
    """

    def setUp(self) -> None:
        self._tmpdir = tempfile.mkdtemp(prefix="parallel_skip_census_parity_")
        self.addCleanup(shutil.rmtree, self._tmpdir, ignore_errors=True)
        module_src = textwrap.dedent("""
            import unittest


            class SampleCases(unittest.TestCase):
                def test_normal(self):
                    self.assertTrue(True)

                @unittest.skip("plain skip")
                def test_decorator_skip(self):
                    pass

                def test_runtime_skip(self):
                    self.skipTest("runtime skip")
        """)
        (Path(self._tmpdir) / "test_sample_module.py").write_text(module_src, encoding="utf-8")
        self.addCleanup(sys.modules.pop, "test_sample_module", None)

    def _load_suite(self) -> unittest.TestSuite:
        # 用 discover(start_dir=top_level_dir=合成暫存目錄) 取代 `sys.path.insert(self._tmpdir)`：
        # 後者的執行期路徑對 `test_ci_paths_cover_root_consumers.py` 的 `_eval_path_expr()` 靜態
        # 掃描器不可解析（`test_no_unresolvable_sys_path_inserts` 真紅）；
        # discover() 內部的插入不在射程。
        return unittest.TestLoader().discover(
            start_dir=self._tmpdir, top_level_dir=self._tmpdir)

    def test_merged_result_skip_ids_and_census_output_match_sequential(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        sequential_result = unittest.TextTestRunner(
            stream=io.StringIO(), verbosity=0).run(self._load_suite())

        # 平行語意重建：parent 端在**跑之前**建 known_tests_by_id（真 run_parallel()
        # 的既有做法：`known_tests_by_id = {t.id(): t for t in _flatten(suite)}`）。
        parent_suite = self._load_suite()
        known_tests_by_id = {
            t.id(): t for t in parallel_shard._flatten(parent_suite)
        }
        # worker 端獨立跑一次（模擬子行程內的真跑），用 worker 同款序列化打包成 payload。
        worker_result = unittest.TextTestRunner(
            stream=io.StringIO(), verbosity=0).run(self._load_suite())
        payload = {
            "testsRun": worker_result.testsRun,
            "skipped": parallel_shard._entries(worker_result.skipped),
            "errors": parallel_shard._entries(worker_result.errors),
            "failures": parallel_shard._entries(worker_result.failures),
            "unexpectedSuccesses": [
                t.id() if hasattr(t, "id") else str(t)
                for t in worker_result.unexpectedSuccesses
            ],
        }
        merged = parallel_shard.merge_results([payload], known_tests_by_id)

        self.assertEqual(merged.testsRun, sequential_result.testsRun)
        seq_ids = {test.id() for test, _ in sequential_result.skipped}
        merged_ids = {test.id() for test, _ in merged.skipped}
        self.assertEqual(
            merged_ids, seq_ids,
            "merge_results() 重建出的 skip id 集合必須與序列真跑逐一對上",
        )

        synth_dir = Path(self._tmpdir)
        buf_seq = io.StringIO()
        with contextlib.redirect_stdout(buf_seq):
            rc_seq = run_root_unittests.report_skip_census(sequential_result, synth_dir)
        buf_merged = io.StringIO()
        with contextlib.redirect_stdout(buf_merged):
            rc_merged = run_root_unittests.report_skip_census(merged, synth_dir)

        self.assertEqual(rc_seq, rc_merged)
        self.assertEqual(
            buf_seq.getvalue(), buf_merged.getvalue(),
            "同一批 skip 語意餵 report_skip_census()：序列與平行合併結果的輸出"
            "必須逐字相同（start_dir 傳合成目錄本身，讓 M6 集合面對非真"
            " tools/tests 樹早退、不誤判——理由見 report_skip_census docstring）",
        )


class ParallelShardSigtermCleanupTest(unittest.TestCase):
    """DEF-200-274 第九輪 D4：主執行緒收到真的 SIGTERM 時，(a) `KeyboardInterrupt`
    從 `run_parallel()` 冒出、(b) 所有已啟動的（即使是在清理快照之後才登記的）
    子行程都被 `kill()`、(c) 舊的 SIGTERM handler 事後被還原。"""

    def test_sigterm_during_join_kills_all_started_procs_and_restores_handler(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard
        started: list = []
        started_lock = threading.Lock()

        class _FakeProc:
            def __init__(self):
                self.killed = threading.Event()

            def kill(self):
                self.killed.set()

        # Windows：`os.kill(pid, SIGTERM)`＝TerminateProcess，沒有 handler 可攔（windows-compat-ci
        # 實測 rc=15、整個 worker 被殺）⇒ 此平台只驗 (c) handler 掛上／還原，(a)(b) 由 POSIX 承擔。
        on_windows = sys.platform.startswith("win")

        def fake_popen(argv, **_kwargs):
            proc = _FakeProc()
            with started_lock:
                idx = len(started)
                started.append(proc)

            def _communicate():
                if idx == 0 and not on_windows:
                    os.kill(os.getpid(), signal.SIGTERM)
                if not on_windows:  # 被砍才結束：固定 0.3 秒在機器忙時會搶在清理之前跑完
                    wait_until(proc.killed.is_set, "子行程被 kill()", ceiling=120)
                return "", ""

            proc.communicate = _communicate
            return proc

        old_handler = signal.getsignal(signal.SIGTERM)

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        modules = {f"mod.{i}": 1 for i in range(4)}

        with mock.patch.object(parallel_shard, "worker_count", return_value=4), \
                mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
            if on_windows:
                parallel_shard.run_parallel(suite, Path(__file__).resolve().parent, modules)
            else:
                with self.assertRaises(KeyboardInterrupt):
                    parallel_shard.run_parallel(suite, Path(__file__).resolve().parent, modules)

        self.assertEqual(signal.getsignal(signal.SIGTERM), old_handler,
                          "run_parallel() 結束後必須還原原本的 SIGTERM handler")
        if on_windows:
            return
        with started_lock:
            snapshot = list(started)
        self.assertTrue(snapshot)
        for proc in snapshot:
            self.assertTrue(proc.killed.is_set(), "已啟動的子行程必須被 kill()，不得放生成孤兒")


class ParallelShardSigtermIgnoredOffMainThreadTest(unittest.TestCase):
    """非主執行緒呼叫 `run_parallel()` 不因為掛 SIGTERM handler 而 `ValueError`。"""

    def test_run_parallel_called_off_main_thread_does_not_raise_valueerror(self) -> None:
        parallel_shard = run_root_unittests.parallel_shard

        class _FakeProc:
            def kill(self):
                pass

        def fake_popen(argv, **_kwargs):
            proc = _FakeProc()
            proc.communicate = lambda: (
                json.dumps({
                    "testsRun": 1, "skipped": [], "errors": [], "failures": [],
                    "unexpectedSuccesses": [],
                }) + "\n",
                "",
            )
            proc.returncode = 0
            return proc

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        suite = unittest.TestSuite([_Case("test_ok")])
        result_holder: dict = {}

        def _call() -> None:
            with mock.patch.object(parallel_shard, "worker_count", return_value=2), \
                    mock.patch.object(parallel_shard.subprocess, "Popen", side_effect=fake_popen):
                result_holder["result"] = parallel_shard.run_parallel(
                    suite, Path(__file__).resolve().parent, {"mod.a": 1, "mod.b": 1})

        t = threading.Thread(target=_call)
        t.start()
        join_bounded(t)
        self.assertIn("result", result_holder, "非主執行緒呼叫不該因 ValueError 而整段沒完成")


class ParallelShardKillOnCloseJobTest(unittest.TestCase):
    """DEF-200-313：win32 Job Object（KILL_ON_JOB_CLOSE）＝父行程任何死法子孫必死。
    非 win32 恆 no-op；win32 分支以假 `ctypes.WinDLL`（打樁 `sys.platform`）驗呼叫序／結構體
    佈局／失敗不拋，刻意不寫 win32-only skip。真機證據＝windows-compat-ci 的 orphan-probe。"""

    def setUp(self) -> None:
        self.ps = run_root_unittests.parallel_shard
        # 隔離冪等全域：Windows 上先前的 run_parallel 測試可能已真的採用過 job。
        patcher = mock.patch.object(self.ps, "_kill_job_handle", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _adopt_as_win32(self, **dll_kwargs):
        err = io.StringIO()
        with mock.patch("sys.platform", "win32"), \
                mock.patch("ctypes.WinDLL", create=True, **dll_kwargs), \
                mock.patch("ctypes.get_last_error", create=True, return_value=5), \
                contextlib.redirect_stderr(err):
            return self.ps.adopt_kill_on_close_job(), err.getvalue()

    @staticmethod
    def _k32(fail: str | None = None) -> mock.Mock:
        """假 kernel32：API 全回成功值；`fail` 指名者回 0（Win32 的失敗值）。"""
        k32 = mock.Mock(**{
            "CreateJobObjectW.return_value": 0x1234, "GetCurrentProcess.return_value": -1,
            "SetInformationJobObject.return_value": 1, "AssignProcessToJobObject.return_value": 1,
        })
        if fail:
            getattr(k32, fail).return_value = 0
        return k32

    def test_non_win32_is_a_silent_noop_returning_false(self) -> None:
        for plat in ("darwin", "linux"):
            with self.subTest(plat=plat):
                err = io.StringIO()
                with mock.patch("sys.platform", plat), \
                        mock.patch("ctypes.WinDLL", create=True) as win_dll, \
                        contextlib.redirect_stderr(err):
                    self.assertIs(self.ps.adopt_kill_on_close_job(), False)
                win_dll.assert_not_called()
                self.assertEqual((err.getvalue(), self.ps._kill_job_handle), ("", None))

    def test_run_parallel_adopts_exactly_once_before_any_worker_spawns(self) -> None:
        events: list[str] = []
        payload = {"testsRun": 1, "skipped": [], "errors": [], "failures": [],
                   "unexpectedSuccesses": []}

        def fake_popen(argv, **_kwargs):
            events.append("popen")
            out = {"communicate.return_value": (json.dumps(payload), "")}
            return mock.Mock(returncode=0, **out)

        with mock.patch.object(self.ps, "adopt_kill_on_close_job",
                               side_effect=lambda: events.append("adopt") or False), \
                mock.patch.object(self.ps, "worker_count", return_value=2), \
                mock.patch.object(self.ps.subprocess, "Popen", side_effect=fake_popen):
            self.ps.run_parallel(
                unittest.TestSuite(), Path(__file__).resolve().parent, {"mod.a": 1, "mod.b": 1})
        self.assertEqual(events, ["adopt", "popen", "popen"],
                         "採用 Job 必須恰一次（不是每模組一次）且早於任何 worker 子行程")

    def test_win32_builds_a_kill_on_close_job_and_adopts_self_once(self) -> None:
        k32 = self._k32()
        self.assertEqual(self._adopt_as_win32(return_value=k32), (True, ""))
        calls = [c[0] for c in k32.method_calls if c[0] != "GetCurrentProcess"]
        self.assertEqual(
            calls, ["CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject"])
        job, info_class, ref, size = k32.SetInformationJobObject.call_args.args
        info = ref._obj  # byref() 包住的 JOBOBJECT_EXTENDED_LIMIT_INFORMATION 實例
        self.assertEqual((job, info_class), (0x1234, 9), "9＝JobObjectExtendedLimitInformation")
        self.assertEqual(info.BasicLimitInformation.LimitFlags, 0x2000, "KILL_ON_JOB_CLOSE")
        k32.AssignProcessToJobObject.assert_called_once_with(0x1234, -1)  # -1＝GetCurrentProcess()
        vp = ctypes.c_void_p  # HANDLE 在 x64 是 64 位：預設 restype／argtypes（c_int）會截斷
        self.assertEqual((k32.CreateJobObjectW.restype, k32.GetCurrentProcess.restype), (vp, vp))
        handles = [k32.SetInformationJobObject.argtypes[0], *k32.AssignProcessToJobObject.argtypes]
        self.assertEqual(handles, [vp, vp, vp])
        if sys.maxsize > 2**32:  # 型別層自檢＝MSDN 的 x64 佈局（32 位元直譯器不在支援面）
            base = type(info.BasicLimitInformation)
            self.assertEqual(
                (size, type(info).IoInfo.offset, type(info).ProcessMemoryLimit.offset,
                 base.LimitFlags.offset, base.Affinity.offset, base.SchedulingClass.offset),
                (144, 64, 112, 16, 48, 60))
        # 冪等：第二次回 True 不重建；handle 永不關（行程一死核心才替它關、子孫陪葬）
        self.assertEqual(self._adopt_as_win32(return_value=k32), (True, ""))
        self.assertEqual(k32.CreateJobObjectW.call_count, 1)
        k32.CloseHandle.assert_not_called()
        self.assertEqual(self.ps._kill_job_handle, 0x1234)

    def test_win32_failures_are_fail_open_with_exactly_one_stderr_line(self) -> None:
        for api in ("CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject"):
            with self.subTest(api=api):
                rc, err = self._adopt_as_win32(return_value=self._k32(fail=api))
                self.assertIs(rc, False)
                self.assertEqual(
                    err, f"[parallel_shard] job-object adopt failed: {api} winerror=5\n")
                self.assertIsNone(self.ps._kill_job_handle, "失敗不得留下『已採用』的半套狀態")
        # kernel32 根本載不進來（例外）同樣 fail-open
        self.assertEqual(self._adopt_as_win32(side_effect=OSError("no kernel32")),
                         (False, "[parallel_shard] job-object adopt failed: no kernel32\n"))


class _TopLevelDispatchFixtureA(unittest.TestCase):
    """DEF-200-274 第六輪：供 `DispatchGranularity*Test` 使用的頂層 fixture 類別。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§103。"""

    def test_ok(self) -> None:
        pass


class _TopLevelDispatchFixtureMultiMethod(unittest.TestCase):
    """D1（方法級自動細分）測試用頂層 fixture：無 `setUpClass`／`tearDownClass`
    覆寫、本模組無 `setUpModule`／`tearDownModule`、方法數 >= 2——通過全部安全
    網，用於驗證「安全的離群類別會被拆成方法鍵」正向路徑。
    """

    def test_a(self) -> None:
        pass

    def test_b(self) -> None:
        pass

    def test_c(self) -> None:
        pass


class _TopLevelDispatchFixtureWithSetUpClassOverride(unittest.TestCase):
    """安全網①負向樣本：覆寫 `setUpClass`，永遠不該成為方法級候選。"""

    @classmethod
    def setUpClass(cls) -> None:
        pass

    def test_a(self) -> None:
        pass

    def test_b(self) -> None:
        pass


class _TopLevelDispatchFixtureSingleMethod(unittest.TestCase):
    """安全網③負向樣本：只有一個方法，拆分沒有意義。"""

    def test_only(self) -> None:
        pass


class _TopLevelDispatchFixtureStaticmethodSetUpClass(unittest.TestCase):
    """P0 邊界樣本：`setUpClass` 寫成 `@staticmethod`——`cls.setUpClass` 解出的是沒有 `.__func__`
    的裸函式物件。"""

    @staticmethod
    def setUpClass() -> None:
        pass

    def test_a(self) -> None:
        pass

    def test_b(self) -> None:
        pass


class DispatchGranularityDispatchKeyTest(unittest.TestCase):
    """DEF-200-274 第六輪四方獨立複審（Architect/SA/SD/QA）共同點名的缺口：
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§104。"""

    def test_non_whitelisted_module_stays_at_module_granularity(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity

        class _Case(unittest.TestCase):
            def test_ok(self):
                pass

        case = _Case("test_ok")
        key = dispatch_granularity.dispatch_key(case)
        self.assertEqual(key, type(case).__module__, "非白名單模組不該被細分")

    def test_whitelisted_module_top_level_class_is_split_by_class(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        case = _TopLevelDispatchFixtureA("test_ok")
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES", frozenset({__name__}),
        ):
            key = dispatch_granularity.dispatch_key(case)
        self.assertEqual(
            key, f"{__name__}.{_TopLevelDispatchFixtureA.__qualname__}",
            "白名單模組的頂層類別應被細分成 module.ClassName",
        )

    def test_nested_class_in_whitelisted_module_falls_back_to_module(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity

        class _NestedCase(unittest.TestCase):
            def test_ok(self):
                pass

        case = _NestedCase("test_ok")
        self.assertIn(
            "<locals>", type(case).__qualname__, "本測試前提：受測類別須為巢狀類別")
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES", frozenset({__name__}),
        ):
            key = dispatch_granularity.dispatch_key(case)
        self.assertEqual(
            key, __name__, "巢狀類別必須 fail-closed 退回模組粒度，不得誤判為可細分")

    def test_unresolvable_qualname_falls_back_to_module(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        # 用 type() 現造一個一次性類別、`__qualname__` 從一開始就設成模組上不存在
        # 的名字——刻意不對既有共用 fixture 類別做 mock.patch.object(cls,
        # "__qualname__", ...)：`__qualname__` 是 dunder slot，mock 的清理階段對它
        # 呼叫 delattr 會拋 TypeError（immutable type），且若真的清理失敗會讓
        # 汙染跨測試殘留（本測試曾實際踩過這個坑，見本行的存在理由）。
        fixture_cls = type(
            "_UnresolvableQualnameFixture", (unittest.TestCase,), {
                "test_ok": lambda self: None,
                "__qualname__": "NameThatIsNotOnTheModule",
                "__module__": __name__,
            },
        )
        case = fixture_cls("test_ok")
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES", frozenset({__name__}),
        ):
            key = dispatch_granularity.dispatch_key(case)
        self.assertEqual(
            key, __name__, "getattr(module, qualname) 解不回同一個類別物件時必須 fail-closed")

    def test_placeholder_test_is_never_split_even_if_its_module_name_is_whitelisted(
        self,
    ) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        placeholder = unittest.loader._FailedTest(
            "some_module_that_failed_to_import", ImportError("boom"))
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES",
            frozenset({"some_module_that_failed_to_import"}),
        ):
            key = dispatch_granularity.dispatch_key(placeholder)
        self.assertEqual(key, "some_module_that_failed_to_import")


class DispatchGranularityPlaceholderConstantStaysInSyncTest(unittest.TestCase):
    """`dispatch_granularity.py` 為避免與 `run_root_unittests.py` 循環 import 而
    獨立持有一份 `_PLACEHOLDER_MODULE`／`_module_of()` 複本（見該檔頭 WHY）。
    本測試是那份 WHY 的機械兌現：任一邊獨立改掉這個值都會讓本測試變紅，而不是
    悄悄漂移到下一次有人手動比對才發現。
    """

    def test_placeholder_module_constant_matches(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        self.assertEqual(
            dispatch_granularity._PLACEHOLDER_MODULE,
            run_root_unittests._PLACEHOLDER_MODULE,
            "兩份 _PLACEHOLDER_MODULE 複本已經漂移——dispatch_key() 對 placeholder "
            "測試的判斷會悄悄跑偏",
        )

    def test_module_of_behaviour_matches_on_a_real_placeholder(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        placeholder = unittest.loader._FailedTest("some_module", ImportError("boom"))
        self.assertEqual(
            dispatch_granularity._module_of(placeholder),
            run_root_unittests._module_of(placeholder),
            "兩份 _module_of() 複本對同一筆 placeholder 測試算出不同結果",
        )


class DispatchGranularityWhitelistHasNoModuleLevelFixturesTest(unittest.TestCase):
    """DEF-200-274 第六輪四方獨立複審 Architect finding：白名單機制目前完全依賴
    人工核實『類別間無隱性共享狀態依賴』，最容易被忽略、後果最隱蔽的違反方式是
    未來有人替白名單模組新增 `setUpModule`／`tearDownModule`（原本整檔在同一個
    subprocess 跑一次，細分成 (module, class) 後每個 class 各自的 subprocess 都
    會重跑一次）。本測試把這條最低限度的前提轉成機械不變量。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§105。"""

    def test_no_whitelisted_module_defines_module_level_fixtures(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        problems = []
        for module_name in sorted(dispatch_granularity.CLASS_LEVEL_DISPATCH_MODULES):
            if module_name in dispatch_granularity._MODULE_FIXTURE_SAFE_EXCEPTIONS:
                continue
            module = importlib.import_module(module_name)
            for fixture_name in ("setUpModule", "tearDownModule"):
                if hasattr(module, fixture_name):
                    problems.append(f"{module_name} 定義了 {fixture_name}")
        self.assertEqual(
            problems, [],
            "白名單模組出現模組層 fixture，細分成 (module, class) 派工後會被重複"
            "執行、破壞其『整檔只跑一次』的假設，且未登記在已核實安全的例外名單"
            "裡：\n  " + "\n  ".join(problems),
        )

    def test_module_fixture_safe_exceptions_are_a_subset_of_the_whitelist(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        self.assertLessEqual(
            dispatch_granularity._MODULE_FIXTURE_SAFE_EXCEPTIONS,
            dispatch_granularity.CLASS_LEVEL_DISPATCH_MODULES,
            "例外名單存在的意義是『白名單裡哪些模組的模組層 fixture 被人工核實"
            "過安全』——不是獨立於白名單之外的第二份名單，登記了卻不在白名單裡"
            "沒有任何效果",
        )


class DispatchGranularityAutoSplitCandidatesTest(unittest.TestCase):
    """DEF-200-274 第九輪 D2：`auto_class_level_candidates()` 自動細分候選——
    倍率判準沿用 `dispatch_imbalance.detect_imbalance()`，只保留通過安全網
    （頂層、非 placeholder、模組未定義 setUpModule/tearDownModule）的候選。
    用本測試檔自己（`__name__`，已知無 setUpModule/tearDownModule）當天然樣本。
    """

    def _dg(self):
        return run_root_unittests.dispatch_granularity

    def test_module_over_fair_share_and_safe_is_selected(self) -> None:
        dg = self._dg()
        hints = {__name__: 100.0, "other.mod": 1.0}
        candidates = dg.auto_class_level_candidates(hints, worker_count=2)
        self.assertIn(__name__, candidates)

    def test_already_class_level_key_is_not_a_candidate(self) -> None:
        dg = self._dg()
        key = f"{__name__}.SomeClass"
        hints = {key: 100.0, "other.mod": 1.0}
        candidates = dg.auto_class_level_candidates(hints, worker_count=2)
        self.assertEqual(candidates, frozenset())

    def test_known_module_is_excluded(self) -> None:
        dg = self._dg()
        hints = {__name__: 100.0, "other.mod": 1.0}
        candidates = dg.auto_class_level_candidates(
            hints, worker_count=2, known_modules=frozenset({__name__}))
        self.assertNotIn(__name__, candidates)

    def test_module_with_module_level_fixture_is_excluded(self) -> None:
        dg = self._dg()
        fake_name = "test_fixture_autosplit_fixture_module"
        fake_module = types.ModuleType(fake_name)
        fake_module.setUpModule = lambda: None
        sys.modules[fake_name] = fake_module
        self.addCleanup(sys.modules.pop, fake_name, None)
        hints = {fake_name: 100.0, "other.mod": 1.0}
        candidates = dg.auto_class_level_candidates(hints, worker_count=2)
        self.assertNotIn(fake_name, candidates)

    def test_unimportable_module_is_excluded_without_raising(self) -> None:
        dg = self._dg()
        hints = {"no_such_module_xyz_9999": 100.0, "other.mod": 1.0}
        candidates = dg.auto_class_level_candidates(hints, worker_count=2)
        self.assertEqual(candidates, frozenset())

    def test_auto_split_follows_fair_share_not_module_size(self) -> None:
        """DEF-200-327（SD-06 觀察）：同一份耗時，w=14 時 fair_share 高於重模組 ⇒ 正當不
        細分（第十四輪 w=14 實測 test_dev_start 152s／fair_share 160s 即此象限）；w=19 時
        fair_share 降到其下 ⇒ 該模組（無模組層 fixture）成為候選。門檻隨 worker 數移動，非漏接。"""
        hints = {"test_dev_start": 152.0, **{f"_a5_filler_{i}": 10.0 for i in range(207)}}
        dg = self._dg()
        self.assertNotIn("test_dev_start", dg.auto_class_level_candidates(hints, worker_count=14))
        self.assertIn("test_dev_start", dg.auto_class_level_candidates(hints, worker_count=19))


class DispatchGranularityMethodLevelDispatchKeyTest(unittest.TestCase):
    """D1（方法級自動細分）：`dispatch_key()` 第三級（方法級）派工鍵——見
    `DispatchGranularityDispatchKeyTest`（模組／類別兩級）的姊妹類別。
    """

    def test_method_level_key_round_trips_through_loadTestsFromName(self) -> None:
        dispatch_granularity = run_root_unittests.dispatch_granularity
        cls = _TopLevelDispatchFixtureMultiMethod
        case = cls("test_a")
        pair = (__name__, cls.__qualname__)
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES", frozenset({__name__}),
        ), mock.patch.object(
            dispatch_granularity, "METHOD_LEVEL_DISPATCH_CLASSES", frozenset({pair}),
        ):
            key = dispatch_granularity.dispatch_key(case)
        expected_key = f"{__name__}.{cls.__qualname__}.test_a"
        self.assertEqual(key, expected_key, "方法級派工鍵格式應為 module.Class.method")
        loaded = list(unittest.TestLoader().loadTestsFromName(key))
        self.assertEqual(len(loaded), 1, "方法級鍵必須恰好載回一個 test")
        self.assertEqual(
            loaded[0].id(), case.id(),
            "loadTestsFromName 載回的 test 必須與原始 test 是同一支")

    def test_class_not_in_method_level_whitelist_stays_at_class_granularity(self) -> None:
        """`METHOD_LEVEL_DISPATCH_CLASSES` 未含該 `(module, qualname)` 時，即使
        `class_level_modules` 有它，仍只細分到類別級，不下探到方法級（預設空
        集合下的既有行為）。"""
        dispatch_granularity = run_root_unittests.dispatch_granularity
        cls = _TopLevelDispatchFixtureMultiMethod
        case = cls("test_a")
        with mock.patch.object(
            dispatch_granularity, "CLASS_LEVEL_DISPATCH_MODULES", frozenset({__name__}),
        ):
            key = dispatch_granularity.dispatch_key(case)
        self.assertEqual(
            key, f"{__name__}.{cls.__qualname__}",
            "METHOD_LEVEL_DISPATCH_CLASSES 預設為空，不該下探到方法級")


class DispatchGranularityAutoMethodLevelCandidatesTest(unittest.TestCase):
    """D1（方法級自動細分）：`auto_method_level_candidates()` 五條安全網——
    倍率判準沿用 `dispatch_imbalance.detect_imbalance()`（`ratio_threshold=1.0`，
    語意見 D0.3：一旦耗時超過公平份額，排程救不了，只能靠細分）。
    """

    def _dg(self):
        return run_root_unittests.dispatch_granularity

    @staticmethod
    def _real_move_subset_fixture():
        """天然樣本：`test_archive_defect_log` 的 `TestMoveSubsetSelectionIsNamedAndTraceable`——
        7 支方法、無 `setUpClass`、每方法自帶獨立 `tempfile.TemporaryDirectory()` 沙箱。`hints` 用
        真實活體快取記錄的 166.6s ＋ 20 個 filler 鍵湊出總量 `S=2381.0s`，讓 `worker_count=13`／`16`
        兩個交叉點兩側的 ratio 精確對齊設計稿的 0.91×／1.12×。"""
        importlib.import_module("test_archive_defect_log")
        module = sys.modules["test_archive_defect_log"]
        cls = module.TestMoveSubsetSelectionIsNamedAndTraceable
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        key = f"{cls.__module__}.{cls.__qualname__}"
        hints = {key: 166.6, **{f"_real_fixture_filler_{i}": 110.72 for i in range(20)}}
        return cls, tests, hints

    def test_class_with_setUpClass_override_is_never_a_method_split_candidate(self) -> None:
        dg = self._dg()
        cls = _TopLevelDispatchFixtureWithSetUpClassOverride
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        key = f"{__name__}.{cls.__qualname__}"
        hints = {key: 100.0, "_su_filler": 1.0}
        candidates = dg.auto_method_level_candidates(tests, hints, worker_count=2)
        self.assertEqual(
            candidates, frozenset(), "覆寫 setUpClass 的類別永遠不該被拆成方法級")

    def test_staticmethod_setupclass_does_not_crash_and_is_excluded(self) -> None:
        """P0：`setUpClass` 寫成 `@staticmethod` 時裸函式沒有 `.__func__`——例外不得外洩而拖垮整個
        候選迴圈，且該類別因『視同覆寫了 setUpClass』被 fail-closed 排除在候選之外。"""
        dg = self._dg()
        cls = _TopLevelDispatchFixtureStaticmethodSetUpClass
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        key = f"{__name__}.{cls.__qualname__}"
        hints = {key: 100.0, "_static_su_filler": 1.0}
        candidates = dg.auto_method_level_candidates(tests, hints, worker_count=2)
        self.assertEqual(
            candidates, frozenset(),
            "staticmethod 形式的 setUpClass 應被視為覆寫，fail-closed 排除，"
            "且評估過程不得拋出例外")

    def test_class_with_fewer_than_two_methods_is_never_a_candidate(self) -> None:
        dg = self._dg()
        cls = _TopLevelDispatchFixtureSingleMethod
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        key = f"{__name__}.{cls.__qualname__}"
        hints = {key: 100.0, "_sm_filler": 1.0}
        candidates = dg.auto_method_level_candidates(tests, hints, worker_count=2)
        self.assertEqual(candidates, frozenset(), "只有一個方法，拆分沒有意義")

    def test_units_below_spawn_overhead_floor_are_not_split(self) -> None:
        dg = self._dg()
        cls = _TopLevelDispatchFixtureMultiMethod
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        key = f"{__name__}.{cls.__qualname__}"
        # 3 個方法、耗時 10.0s → 平均每方法 3.33s，低於 5.0s（0.5×10）地板。
        hints = {key: 10.0, "_floor_filler": 0.1}
        candidates = dg.auto_method_level_candidates(tests, hints, worker_count=2)
        self.assertEqual(candidates, frozenset(), "低於啟動成本地板不該拆")

    def test_a_safe_imbalanced_class_is_split_into_its_methods(self) -> None:
        cls, tests, hints = self._real_move_subset_fixture()
        self.assertEqual(len(tests), 7, "前提：本類別應恰有 7 支測試方法")
        dg = self._dg()
        candidates = dg.auto_method_level_candidates(tests, hints, worker_count=16)
        self.assertIn(
            (cls.__module__, cls.__qualname__), candidates,
            "W=16 時 fair_share（148.8s）已低於這個離群類別的耗時（166.6s），該被拆")

    def test_raising_worker_count_lowers_fair_share_and_exposes_new_split_candidates(
        self,
    ) -> None:
        """D0.3 耦合鏈的機械驗證：同一份 hints，`worker_count` 從 13 升到 16，
        `fair_share` 隨之下降，越過門檻的候選集合自動變大——不需要重新接線。
        `fair_share(13)=183.2s > 166.6s` 不該抓；`fair_share(16)=148.8s < 166.6s`
        該抓（見 D0.3 的交叉點分析，數字逐字對齊）。
        """
        cls, tests, hints = self._real_move_subset_fixture()
        dg = self._dg()
        pair = (cls.__module__, cls.__qualname__)
        self.assertNotIn(
            pair, dg.auto_method_level_candidates(tests, hints, worker_count=13),
            "W=13 時 ratio=0.91×，未過門檻，不該被抓")
        self.assertIn(
            pair, dg.auto_method_level_candidates(tests, hints, worker_count=16),
            "W=16 時 ratio=1.12×，越過門檻，該被抓")


class DispatchGranularityAutoSuiteDispatchUnitsTest(unittest.TestCase):
    """`auto_suite_dispatch_units()`：無快取時與 `suite_dispatch_units(tests)` 逐位元
    相同（零回歸）；有 hints 命中安全、非白名單模組時回傳的 dict 含 `module.Class` 鍵。
    """

    def _dg(self):
        return run_root_unittests.dispatch_granularity

    @staticmethod
    def _ptc():
        # 第九輪：`dispatch_granularity.auto_suite_dispatch_units()` 對
        # `parallel_timing_cache` 是**函式內延遲 import**（見該函式 docstring），
        # 該名字不是 `dispatch_granularity` 模組本身的屬性——`mock.patch.object`
        # 必須對準真正掛著這個函式的模組物件（`sys.modules` 裡只有一份，
        # `parallel_shard` 頂層 `import parallel_timing_cache` 恰好持有同一份引用）。
        return run_root_unittests.parallel_shard.parallel_timing_cache

    def test_no_hints_matches_plain_suite_dispatch_units(self) -> None:
        dg = self._dg()
        tests = [_TopLevelDispatchFixtureA("test_ok")]
        with mock.patch.object(self._ptc(), "load_hints", return_value={}):
            auto = dg.auto_suite_dispatch_units(tests, worker_count=4)
        self.assertEqual(auto, dg.suite_dispatch_units(tests))

    def test_hints_hitting_a_safe_non_whitelisted_module_splits_by_class(self) -> None:
        dg = self._dg()
        tests = [_TopLevelDispatchFixtureA("test_ok")]
        fake_hints = {__name__: 100.0, "other.mod": 1.0}
        with mock.patch.object(self._ptc(), "load_hints", return_value=fake_hints):
            auto = dg.auto_suite_dispatch_units(tests, worker_count=2)
        expected_key = f"{__name__}.{_TopLevelDispatchFixtureA.__qualname__}"
        self.assertIn(expected_key, auto)

    def test_env_zero_matches_module_class_level_only_result_bit_for_bit(self) -> None:
        """D1 逃生口：`AUTOSDD_DISPATCH_METHOD_LEVEL=0` 時，方法級偵測整段跳過，
        結果必須與『只做模組/類別層自動偵測』（本輪之前的既有行為）位元級相同。
        """
        dg = self._dg()
        tests = [_TopLevelDispatchFixtureA("test_ok")]
        fake_hints = {__name__: 100.0, "other.mod": 1.0}
        with mock.patch.object(self._ptc(), "load_hints", return_value=fake_hints), \
                mock.patch.dict(os.environ, {"AUTOSDD_DISPATCH_METHOD_LEVEL": "0"}):
            disabled = dg.auto_suite_dispatch_units(tests, worker_count=2)
        class_candidates = dg.auto_class_level_candidates(
            fake_hints, worker_count=2, known_modules=dg.CLASS_LEVEL_DISPATCH_MODULES)
        expected = dg.suite_dispatch_units(tests, extra_class_level_modules=class_candidates)
        self.assertEqual(
            disabled, expected,
            "env=0 時的結果必須與『只做模組/類別層』的既有行為位元級相同")

    def test_method_level_candidates_are_applied_end_to_end_and_message_is_printed(
        self,
    ) -> None:
        """D1 兩層自動偵測串接的端到端驗證：模組先升級成類別鍵，類別鍵接著被
        偵測為方法級候選並真的拆成方法鍵，且拆分訊息被印出（供真機執行時人工
        辨識拆了哪個類別）。"""
        dg = self._dg()
        cls = _TopLevelDispatchFixtureMultiMethod
        tests = list(unittest.TestLoader().loadTestsFromTestCase(cls))
        class_key = f"{__name__}.{cls.__qualname__}"

        def fake_load_hints(keys):
            keys = set(keys)
            if __name__ in keys:
                return {__name__: 100.0, "other.mod": 1.0}
            if class_key in keys:
                return {class_key: 60.0, "other.mod": 1.0}
            return {}

        buf = io.StringIO()
        with mock.patch.object(self._ptc(), "load_hints", side_effect=fake_load_hints), \
                contextlib.redirect_stdout(buf):
            auto = dg.auto_suite_dispatch_units(tests, worker_count=2)
        for method_name in ("test_a", "test_b", "test_c"):
            self.assertIn(
                f"{class_key}.{method_name}", auto,
                "方法級候選應被套用，keys_now 應含三個方法鍵")
        self.assertNotIn(class_key, auto, "類別鍵拆完後不該再殘留原始類別鍵")
        self.assertIn("🔬 方法級自動細分", buf.getvalue())
        self.assertIn(class_key, buf.getvalue())


class DispatchImbalanceDetectionTest(unittest.TestCase):
    """DEF-200-274：`dispatch_imbalance.py` 純函式的紅綠自證（自動偵測新熱點，不再靠人眼）；
    印出接線本身見下方 `ReportDispatchImbalanceTest`。"""

    def test_balanced_timings_flag_nothing(self) -> None:
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        # 4 個單位、worker=4，每個單位恰好等於公平均分基準 → 倍率=1.0，不觸發。
        timings = {"a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0}
        self.assertEqual(dispatch_imbalance.detect_imbalance(timings, worker_count=4), [])

    def test_single_dominant_unit_is_flagged_with_correct_ratio(self) -> None:
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        # 總耗時 130s／worker=4 → 公平均分基準 32.5s；"hot" 耗時 100s → 倍率
        # ≈3.08，遠超預設門檻 1.5，其餘三個各 10s（倍率 <1）不該出現。
        timings = {"hot": 100.0, "a": 10.0, "b": 10.0, "c": 10.0}
        flagged = dispatch_imbalance.detect_imbalance(timings, worker_count=4)
        self.assertEqual(len(flagged), 1, f"只有 hot 該被標記，實際：{flagged}")
        key, elapsed, ratio = flagged[0]
        self.assertEqual(key, "hot")
        self.assertEqual(elapsed, 100.0)
        self.assertAlmostEqual(ratio, 100.0 / 32.5, places=6)

    def test_multiple_flagged_units_sorted_by_ratio_descending(self) -> None:
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        timings = {"mid_hot": 60.0, "hottest": 100.0, "cold": 5.0}
        # 公平均分基準 = 165/4 = 41.25；60/41.25≈1.45（未過門檻）、100/41.25≈2.42（過）。
        # 刻意讓其中一個落在門檻附近但不過，驗證「只標超過門檻的」而非「全部排序」。
        flagged = dispatch_imbalance.detect_imbalance(timings, worker_count=4)
        keys = [item[0] for item in flagged]
        self.assertEqual(keys, ["hottest"], f"mid_hot 倍率未過門檻不該被標記，實際：{flagged}")

    def test_empty_timings_returns_empty(self) -> None:
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        self.assertEqual(dispatch_imbalance.detect_imbalance({}, worker_count=4), [])

    def test_non_positive_worker_count_returns_empty(self) -> None:
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        timings = {"hot": 100.0, "a": 1.0}
        self.assertEqual(dispatch_imbalance.detect_imbalance(timings, worker_count=0), [])
        self.assertEqual(dispatch_imbalance.detect_imbalance(timings, worker_count=-1), [])

    def test_fewer_units_than_workers_and_balanced_flags_nothing(self) -> None:
        """派工單位數 < worker_count 時分母須用 `min(worker_count, len(module_timings))`：完全均衡的
        資料（QA 合成：3 個耗時皆 20.0、worker_count=8）在任何 worker_count 下都不該被標記。"""
        dispatch_imbalance = run_root_unittests.dispatch_imbalance
        timings = {"a": 20.0, "b": 20.0, "c": 20.0}
        for worker_count in (2, 3, 4, 8, 50):
            with self.subTest(worker_count=worker_count):
                self.assertEqual(
                    dispatch_imbalance.detect_imbalance(timings, worker_count), [],
                    f"3 個完全均衡的單位在 worker_count={worker_count} 下不該被標記",
                )


class ReportDispatchImbalanceTest(unittest.TestCase):
    """`dispatch_imbalance.report_dispatch_imbalance()` 的印出接線：序列模式
    （無 `module_timings`）與「有均衡資料但無不均」皆不印；有不均時印出可執行的
    建議（不是只印數字，讓讀者不必再自己推導該做什麼）。
    """

    class _FakeResult:
        def __init__(self, module_timings=None):
            if module_timings is not None:
                self.module_timings = module_timings

    def test_sequential_result_without_module_timings_prints_nothing(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(
                self._FakeResult(), worker_count=4,
            )
        self.assertEqual(buf.getvalue(), "")

    def test_balanced_module_timings_prints_nothing(self) -> None:
        buf = io.StringIO()
        result = self._FakeResult({"a": 10.0, "b": 10.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=2)
        self.assertEqual(buf.getvalue(), "")

    def test_imbalanced_module_timings_prints_flagged_key_and_suggestion(self) -> None:
        buf = io.StringIO()
        result = self._FakeResult({"hot": 100.0, "a": 1.0, "b": 1.0, "c": 1.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        self.assertIn("hot", output)
        self.assertIn(
            "dispatch_granularity.py", output,
            "建議文字必須指向現成的白名單機制，不能只丟數字給讀者",
        )

    def test_github_actions_env_adds_warning_annotation(self) -> None:
        """DEF-200-274 第八輪：CI 上（`GITHUB_ACTIONS=true`）額外印一行 GitHub
        Actions 原生 `::warning::` annotation，讓不均訊號直接上 run 摘要頁面，
        不需要人工捲動冗長 log 中段。"""
        buf = io.StringIO()
        result = self._FakeResult({"hot": 100.0, "a": 1.0, "b": 1.0, "c": 1.0})
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=False), \
             contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        lines = buf.getvalue().splitlines()
        warning_lines = [ln for ln in lines if ln.startswith("::warning::")]
        self.assertEqual(
            len(warning_lines), 1,
            f"預期恰 1 行 ::warning:: annotation（一個熱點），實際：{warning_lines}")
        self.assertIn("hot", warning_lines[0])

    def test_non_ci_env_has_no_warning_annotation(self) -> None:
        """未設 `GITHUB_ACTIONS` 時維持原本純 print 行為，不多印 `::warning::`。"""
        buf = io.StringIO()
        result = self._FakeResult({"hot": 100.0, "a": 1.0, "b": 1.0, "c": 1.0})
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GITHUB_ACTIONS", None)
            with contextlib.redirect_stdout(buf):
                run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(
                    result, worker_count=4)
        self.assertNotIn("::warning::", buf.getvalue())


class _FakeParallelResult:
    """DEF-200-274 第九輪 D3：`ReportDispatchImbalanceOverFairShareBandTest`／
    `ReportDispatchImbalanceWallClockLossTest` 共用的假結果——比既有
    `ReportDispatchImbalanceTest._FakeResult` 多支援 `wall_clock`／
    `module_finish_times` 兩個可選欄位（不設時該屬性根本不存在，
    `getattr(result, "...", None)` 回 `None`，與序列模式／舊呼叫端同構）。
    """

    def __init__(self, module_timings=None, wall_clock=None, module_finish_times=None):
        if module_timings is not None:
            self.module_timings = module_timings
        if wall_clock is not None:
            self.wall_clock = wall_clock
        if module_finish_times is not None:
            self.module_finish_times = module_finish_times


class ReportDispatchImbalanceOverFairShareBandTest(unittest.TestCase):
    """DEF-200-274 第九輪 D3：1.0~1.5 倍率帶——排程救不了，需細分，去重後只印一次
    （不重複既有 1.5 熱點門檻那組）。"""

    def test_unit_between_1_0_and_1_5_is_printed_with_warn_prefix(self) -> None:
        # 公平份額 = 130/4 = 32.5；"mid" 40.0 倍率 ≈1.23（1.0~1.5 之間）。
        buf = io.StringIO()
        result = _FakeParallelResult({"mid": 40.0, "a": 30.0, "b": 30.0, "c": 30.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        self.assertIn("⚠️", output)
        self.assertIn("mid", output)
        self.assertNotIn("🚨", output, "倍率未過 1.5 熱點門檻不該出現在 🚨 那組")

    def test_unit_over_1_5_is_not_duplicated_in_the_over_share_band(self) -> None:
        buf = io.StringIO()
        result = _FakeParallelResult({"hot": 100.0, "a": 1.0, "b": 1.0, "c": 1.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        # 只數 bullet 行：CI（GITHUB_ACTIONS=true）多印的 ::warning:: annotation 不算重複
        self.assertEqual(output.count("- hot:"), 1, "hot 已在 🚨 組出現，不該在 1.0~1.5 帶重複列出")
        self.assertNotIn("⚠️ 以下派工單位耗時超過公平份額", output,
                          "唯一超標的 hot 已被 🚨 組吸收，1.0~1.5 帶去重後應無殘留可印")

    def test_all_units_at_or_below_fair_share_prints_neither_band(self) -> None:
        buf = io.StringIO()
        result = _FakeParallelResult({"a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        self.assertEqual(buf.getvalue(), "")


class ReportDispatchImbalanceWallClockLossTest(unittest.TestCase):
    """DEF-200-274 第九輪 D3：整體排程效率 `wall/ideal`——`wall_clock` 屬性不存在
    （既有 5 支 `ReportDispatchImbalanceTest` 皆用此形狀）時該區塊不印，回歸鎖。
    """

    def test_loss_at_or_below_threshold_prints_nothing_extra(self) -> None:
        # ideal = max(sum/eff_workers, max_unit) = max(40/4, 10) = 10；wall=11 → loss=1.1<=1.15。
        buf = io.StringIO()
        result = _FakeParallelResult(
            {"a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0}, wall_clock=11.0)
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        self.assertNotIn("🐢", buf.getvalue())

    def test_loss_above_threshold_prints_efficiency_and_last_finishers(self) -> None:
        # ideal=10；wall=15 → loss=1.5>1.15。
        buf = io.StringIO()
        result = _FakeParallelResult(
            {"a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0}, wall_clock=15.0,
            module_finish_times={"a": 15.0, "b": 5.0, "c": 8.0, "d": 3.0},
        )
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        self.assertIn("🐢", output)
        self.assertIn("loss=", output)
        self.assertIn("最後完工", output)
        # 依 finish_at 遞減排序：a(15) 應排在 c(8) 之前，c 應排在 b(5) 之前。
        self.assertLess(output.index(" - a:"), output.index(" - c:"))
        self.assertLess(output.index(" - c:"), output.index(" - b:"))

    def test_no_wall_clock_attribute_prints_nothing_extra(self) -> None:
        """回歸鎖：既有 `ReportDispatchImbalanceTest._FakeResult` 皆無 `wall_clock`
        屬性，本區塊必須整段不印、不拋例外——即既有 5 支測試不受影響。"""
        buf = io.StringIO()
        result = ReportDispatchImbalanceTest._FakeResult({"hot": 100.0, "a": 1.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=2)
        self.assertNotIn("🐢", buf.getvalue())

    def test_missing_finish_times_prints_efficiency_line_without_finisher_list(self) -> None:
        buf = io.StringIO()
        result = _FakeParallelResult(
            {"a": 10.0, "b": 10.0, "c": 10.0, "d": 10.0}, wall_clock=15.0)
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        self.assertIn("🐢", output)
        self.assertNotIn("最後完工", output, "缺一個可選欄位不該讓整段不印，但也不該憑空造清單")


class ReportDispatchImbalanceSummaryLineTest(unittest.TestCase):
    """D4（cpu80 設計稿）：`📊 派工摘要` 一行——無條件印出（不看既有 🐢 區塊的
    1.15 loss 門檻），明確標示 `S/W-bound` 或 `max_unit-bound`；`wall_clock`／
    `workers_used` 任一缺席即整段不印（零特判、零例外）。
    """

    def test_s_over_w_bound_prints_correct_label(self) -> None:
        # S=20, workers_used=2 → fair_share=10.0；最長單位=5.0 <= fair_share
        # → S/W-bound（4 個單位搶 2 個 worker，總工作量本身才是瓶頸）。
        buf = io.StringIO()
        result = _FakeParallelResult(
            {"a": 5.0, "b": 5.0, "c": 5.0, "d": 5.0}, wall_clock=12.0)
        result.workers_used = 2
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=2)
        output = buf.getvalue()
        self.assertIn("📊 派工摘要", output)
        self.assertIn("worker=2", output)
        self.assertIn("S/W-bound", output)
        self.assertNotIn("max_unit-bound", output)

    def test_max_unit_bound_prints_correct_label(self) -> None:
        # S=65, workers_used=4 → fair_share=16.25；最長單位=50.0 > fair_share
        # → max_unit-bound（單一離群單位本身就是瓶頸，排程救不了）。
        buf = io.StringIO()
        result = _FakeParallelResult(
            {"a": 50.0, "b": 5.0, "c": 5.0, "d": 5.0}, wall_clock=55.0)
        result.workers_used = 4
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=4)
        output = buf.getvalue()
        self.assertIn("📊 派工摘要", output)
        self.assertIn("max_unit-bound", output)
        self.assertNotIn("S/W-bound", output)

    def test_sequential_result_without_workers_used_prints_no_summary_line(self) -> None:
        """序列模式的 plain `TestResult` 沒有 `workers_used` 屬性——即使
        `wall_clock` 存在，兩者任一缺席就不印，不得憑空造一個 worker 數。"""
        buf = io.StringIO()
        result = _FakeParallelResult({"a": 10.0, "b": 10.0}, wall_clock=11.0)
        with contextlib.redirect_stdout(buf):
            run_root_unittests.dispatch_imbalance.report_dispatch_imbalance(result, worker_count=2)
        self.assertNotIn("📊 派工摘要", buf.getvalue())


class ReportModuleTimingsPrintsWorkerCountTest(unittest.TestCase):
    """DEF-200-274 第九輪 D3 SA-09：標題行印實際 worker 數。"""

    class _FakeResult:
        def __init__(self, module_timings, workers_used=None):
            self.module_timings = module_timings
            if workers_used is not None:
                self.workers_used = workers_used

    def test_workers_used_present_shows_worker_count(self) -> None:
        buf = io.StringIO()
        result = self._FakeResult({"a": 1.0}, workers_used=6)
        with contextlib.redirect_stdout(buf):
            run_root_unittests.report_module_timings(result)
        self.assertIn("worker=6", buf.getvalue())

    def test_workers_used_absent_shows_worker_none_without_raising(self) -> None:
        buf = io.StringIO()
        result = self._FakeResult({"a": 1.0})
        with contextlib.redirect_stdout(buf):
            run_root_unittests.report_module_timings(result)
        self.assertIn("worker=None", buf.getvalue())


class UnattendedPostureFenceTest(unittest.TestCase):
    """DEF-200-574：無人視窗（哨兵 `claude -p` 喚醒，行程環境 `AUTOSDD_UNATTENDED=1`）跑全套
    必七紅（ProbeOpenness 六支＋AT_140_1_E_1 的 `card` 拒收）；同一樹有人視窗／CI 綠。runner 在
    `console_orphan_census.wrap` 之內、`leak_fence` 之外包 `unattended_authz.posture_fence`：
    全套的期望姿態＝有人／CI，要測無人行為的測試本就自己 `patch.dict` 設值。"""

    _KEY = unattended_authz.UNATTENDED_ENV

    def test_the_fence_strips_the_key_for_the_run_and_restores_it_after(self) -> None:
        seen: dict[str, object] = {}

        def _run() -> int:
            seen["inside"] = self._KEY in os.environ
            return 7

        with mock.patch.dict(os.environ, {self._KEY: "1"}):
            self.assertEqual(unattended_authz.posture_fence(_run), 7, "rc 必須原樣穿透")
            self.assertEqual(os.environ.get(self._KEY), "1", "離開圍籬後原值要還原")
        self.assertFalse(seen["inside"], "圍籬內仍看得到無人姿態鍵 ⇒ 全套還是會七紅")

    def test_the_fence_is_a_no_op_when_the_key_was_never_set(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop(self._KEY, None)
            self.assertEqual(unattended_authz.posture_fence(lambda: 0), 0)
            self.assertNotIn(self._KEY, os.environ, "沒設過的鍵不得被圍籬無中生有")

    def test_the_fence_restores_even_when_the_run_raises(self) -> None:
        def _boom() -> int:
            raise RuntimeError("x")

        with mock.patch.dict(os.environ, {self._KEY: ""}):
            with self.assertRaises(RuntimeError):
                unattended_authz.posture_fence(_boom)
            self.assertEqual(os.environ.get(self._KEY), "",
                             "空字串值也要原樣還原（無人判準是鍵存在性）")

    def test_main_wraps_the_fenced_suite_in_the_posture_fence(self) -> None:
        """接線鎖（AST，同 `test_main_is_wrapped_by_the_leak_fence`）：`posture_fence` 在
        `console_orphan_census.wrap` 之內、`leak_fence` 之外——剝鍵要發生在任何測試模組被
        import 之前。"""
        tree = ast.parse(Path(run_root_unittests.__file__).read_text(encoding="utf-8"))
        main_fn = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == "main")
        last = main_fn.body[-1]
        fences = [n for n in ast.walk(last) if isinstance(n, ast.Call)
                  and getattr(n.func, "attr", None) == "posture_fence"]
        self.assertTrue(fences, "main() 的最終 return 找不到 unattended_authz.posture_fence(...)")
        self.assertEqual(getattr(getattr(fences[0].func, "value", None), "id", None),
                         "unattended_authz")
        self.assertTrue(
            any(isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "leak_fence"
                for n in ast.walk(fences[0])),
            "leak_fence 必須在 posture_fence 內層（剝鍵要先於任何測試模組的 import）")

    def test_the_selfimproving_fixture_strips_the_key_at_setup(self) -> None:
        """乙案的 selfimproving 那一半：`SiTestCase.setUp` 的 `_STRIP` 含該鍵（`run_main()` 同行程
        叩 `selfimproving.main()`，繼承值會讓 `card` 等動詞直接拒收）。"""
        import _selfimproving_fixtures as fx  # noqa: PLC0415 — 只在本測試需要，隨用隨載
        self.assertIn(self._KEY, fx._STRIP)


class GitSandboxFenceTest(unittest.TestCase):
    """DEF-200-648：沙盒 git 的背景自動維護與 teardown rmtree 競速（macOS CI run 45427135743，
    `.git/objects/maintenance.lock` FileNotFoundError）。受測模組 `tools/lib/git_sandbox_fence.py`：
    runner 在全套期間設 `GIT_TEMPLATE_DIR`，新建 repo 的 `.git/config` 一出生就帶
    `maintenance.auto=false`／`gc.auto=0`（不用 `GIT_CONFIG_COUNT`：SelfImproving 推送守門把任何
    `GIT_CONFIG_*` 環境變數視為注入而拒絕）。WHY 這道鎖要在：55 處站點各抄一份 `-c` 擋不住下一個
    新站點，而且「旗標寫了沒」在 commit 之前看不出來。"""

    _KEY = "GIT_TEMPLATE_DIR"

    @staticmethod
    def _git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args], capture_output=True, encoding="utf-8", errors="replace",
            timeout=60, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _fresh_local(self, repo: Path, key: str) -> str | None:
        cp = self._git("-C", str(repo), "config", "--local", "--get", key)
        return cp.stdout.strip() if cp.returncode == 0 else None

    def test_a_repo_born_inside_the_fence_has_background_maintenance_off(self) -> None:
        """真 `git init`：圍籬內建的 repo，local 設定就帶兩個鍵；圍籬外建的沒有（對照組，證明
        夾具真的能分出有無修法——兩邊都 None／都有值的鎖是空轉）。"""
        import git_sandbox_fence  # noqa: PLC0415 — 隨用隨載，與 runner 同一個 sys.path
        with tempfile.TemporaryDirectory(prefix="gsf-") as td:
            outside, inside = Path(td) / "out", Path(td) / "in"
            with mock.patch.dict(os.environ):
                os.environ.pop(self._KEY, None)
                self.assertEqual(self._git("init", "-q", str(outside)).returncode, 0)

                def _run() -> int:
                    return self._git("init", "-q", str(inside)).returncode

                self.assertEqual(git_sandbox_fence.fence(_run), 0)
            self.assertIsNone(self._fresh_local(outside, "maintenance.auto"), "對照組不該已有該鍵")
            self.assertEqual(self._fresh_local(inside, "maintenance.auto"), "false")
            self.assertEqual(self._fresh_local(inside, "gc.auto"), "0")

    def test_the_fence_sets_the_template_for_the_run_and_restores_the_environment(self) -> None:
        import git_sandbox_fence  # noqa: PLC0415
        seen: dict[str, str] = {}

        def _run() -> int:
            seen["tpl"] = os.environ[self._KEY]
            seen["cfg"] = (Path(seen["tpl"]) / "config").read_text(encoding="utf-8")
            return 7

        with mock.patch.dict(os.environ):
            os.environ.pop(self._KEY, None)
            self.assertEqual(git_sandbox_fence.fence(_run), 7, "rc 必須原樣穿透")
            self.assertNotIn(self._KEY, os.environ, "沒設過的鍵不得被圍籬留下")
        self.assertIn("auto = false", seen["cfg"])
        self.assertFalse(Path(seen["tpl"]).exists(), "模板暫存目錄用完必須刪掉")

    def test_a_caller_template_is_kept_as_the_base_and_restored_after(self) -> None:
        import git_sandbox_fence  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix="gsf-user-") as td:
            user = Path(td)
            (user / "hooks").mkdir()
            (user / "hooks" / "pre-x").write_text("#!/bin/sh\n", encoding="utf-8")
            (user / "config").write_text("[core]\n\tsymlinks = false\n", encoding="utf-8")
            seen: dict[str, str] = {}

            def _run() -> int:
                tpl = Path(os.environ[self._KEY])
                seen["hook"] = str((tpl / "hooks" / "pre-x").is_file())
                seen["cfg"] = (tpl / "config").read_text(encoding="utf-8")
                return 0

            with mock.patch.dict(os.environ, {self._KEY: str(user)}):
                git_sandbox_fence.fence(_run)
                self.assertEqual(os.environ[self._KEY], str(user), "呼叫端原值要還原")
        self.assertEqual(seen["hook"], "True", "呼叫端模板的內容被吞掉了")
        self.assertIn("symlinks = false", seen["cfg"])
        self.assertIn("maintenance", seen["cfg"], "疊加而不是取代：兩邊的設定都要在")

    def test_the_fence_restores_even_when_the_run_raises(self) -> None:
        import git_sandbox_fence  # noqa: PLC0415

        def _boom() -> int:
            raise RuntimeError("x")

        with mock.patch.dict(os.environ, {self._KEY: "keep"}):
            with self.assertRaises(RuntimeError):
                git_sandbox_fence.fence(_boom)
            self.assertEqual(os.environ[self._KEY], "keep")

    def test_main_wraps_the_suite_in_the_git_sandbox_fence(self) -> None:
        """接線鎖（AST，同 `test_main_wraps_the_fenced_suite_in_the_posture_fence`）：圍籬必須在
        `run_with_floor` 之外（建 repo 的測試跑起來之前就要生效）、`temp_fence` 之內（暫存模板的
        建與刪都落在 TEMP 圍籬的觀察窗內）。runner 是 pre-push／nightly／三支 CI 的共同入口，
        接線掉了＝55 處站點全部回到修前。"""
        tree = ast.parse(Path(run_root_unittests.__file__).read_text(encoding="utf-8"))
        main_fn = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == "main")
        last = main_fn.body[-1]

        def _calls(node: ast.AST, attr: str) -> list[ast.Call]:
            return [n for n in ast.walk(node) if isinstance(n, ast.Call)
                    and getattr(n.func, "attr", None) == attr]

        fences = _calls(last, "fence")
        self.assertTrue(fences, "main() 的最終 return 找不到 git_sandbox_fence.fence(...)")
        self.assertEqual(getattr(getattr(fences[0].func, "value", None), "id", None),
                         "git_sandbox_fence")
        self.assertTrue(_calls(fences[0], "run_with_floor") or any(
            isinstance(n, ast.Name) and n.id == "run_with_floor" for n in ast.walk(fences[0])),
            "run_with_floor 必須在圍籬內層")
        self.assertTrue(any(fences[0] is c or any(fences[0] is d for d in ast.walk(c))
                            for c in _calls(last, "temp_fence")),
                        "git_sandbox_fence.fence 必須在 temp_fence 內層")


if __name__ == "__main__":
    unittest.main()
