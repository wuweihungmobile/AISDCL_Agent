"""固定時限鎖（OI-20261217-027／OI-20261218-002）：`tools/tests` 不得再用固定秒數判「真行程壞了」。

為什麼重要：推送與合入都要先過本機全套；固定時限在全套高負載下偶發紅一次就整套重來，上 GitHub
就是紅燈。等待一律走 `_bounded_wait`；時限本身就是被測行為的站點，在該行註明理由
（`# 時限即被測行為：…`）才放行。
"""
from __future__ import annotations

import ast
import subprocess
import sys
import threading
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

import _bounded_wait
import _platform_helpers
from _platform_helpers import spawn_stdlib_sleeper, stdlib_child_python

TESTS_DIR = Path(__file__).resolve().parent
MARKER = "# 時限即被測行為："
RUN_FLOOR_SECONDS = 60
DEADLINE_CEILING_SECONDS = 600
_CLOCKS = ("time.monotonic()", "time.time()", "time.perf_counter()")
_SPAWNS = ("Popen(", "subprocess.run(", "run_bounded(")
_QUOTA_SEEDS = ("_seed_low_quota", "calm_quota_env", "write_cache")


def _number(node: ast.AST | None) -> float | None:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    return None


def _clock_in(node: ast.AST, names: set[str]) -> bool:
    text = ast.unparse(node)
    return any(c in text for c in _CLOCKS) or any(
        isinstance(n, ast.Name) and n.id in names for n in ast.walk(node))


def _call_problem(node: ast.Call) -> str:
    if not isinstance(node.func, ast.Attribute):
        return ""
    attr = node.func.attr
    timeout = next((k.value for k in node.keywords if k.arg == "timeout"), None)
    if attr in {"wait", "join", "communicate"}:
        first = node.args[0] if node.args and attr != "communicate" else None
        if _number(timeout) is not None or _number(first) is not None:
            return f"固定時限 .{attr}()：改用 _bounded_wait"
    if attr in {"run", "check_output", "check_call", "call"}:
        value = _number(timeout)
        if value is not None and value < RUN_FLOOR_SECONDS:
            return f"子行程 timeout={value} 太短：改用 _bounded_wait.run_bounded"
    return ""


def _scope_problems(func: ast.AST) -> list[tuple[ast.AST, str]]:
    """一個函式內：固定期限迴圈，以及拿牆鐘量差做的斷言。"""
    deadlines: set[str] = set()
    elapsed: set[str] = set()
    for node in ast.walk(func):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp)):
            continue
        op, left = node.value.op, ast.unparse(node.value.left)
        names = {t.id for t in node.targets if isinstance(t, ast.Name)}
        if isinstance(op, ast.Add) and left in _CLOCKS:
            budget = _number(node.value.right)
            if budget is None or budget < DEADLINE_CEILING_SECONDS:
                deadlines |= names
        elif isinstance(op, ast.Sub) and left in _CLOCKS:
            elapsed |= names
    found = []
    for node in ast.walk(func):
        if isinstance(node, ast.While) and _clock_in(node.test, set()):
            fixed = any(isinstance(n, ast.Name) and n.id in deadlines
                        for n in ast.walk(node.test))
            since = any(
                isinstance(n, ast.Compare) and isinstance(n.left, ast.BinOp)
                and isinstance(n.left.op, ast.Sub) and _number(n.comparators[0]) is not None
                for n in ast.walk(node.test))
            if fixed or since:
                found.append((node, "固定期限輪詢迴圈：改用 _bounded_wait.wait_until"))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr in {"assertLess", "assertLessEqual"} and node.args
              and _clock_in(node.args[0], elapsed)):
            found.append((node, "牆鐘量差斷言：負載下偶發紅，改判事件／結果／CPU 時間"))
    return found


def scan(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    lines = source.splitlines()
    found = [(node, why) for node in ast.walk(tree) if isinstance(node, ast.Call)
             for why in [_call_problem(node)] if why]
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found += _scope_problems(func)
    return sorted({(node.lineno, why) for node, why in found
                   if not any(MARKER in ln for ln in lines[node.lineno - 1:node.end_lineno])})


def unseeded_watch_classes(source: str) -> list[str]:
    """起真 `sessionctl watch` 子行程卻沒種「低額度快取」的測試類別。

    沒種 ⇒ watch 去問真用量端點，本機五小時窗見底時立即結束 ⇒ 與程式無關的假紅。
    """
    found, lines = [], source.splitlines()
    for node in ast.parse(source).body:
        if not isinstance(node, ast.ClassDef):
            continue
        body = "\n".join(lines[node.lineno - 1:node.end_lineno])
        argv_has_watch = any(
            isinstance(n, ast.List)
            and any(isinstance(e, ast.Constant) and e.value == "watch" for e in n.elts)
            for n in ast.walk(node))
        if (argv_has_watch and any(s in body for s in _SPAWNS)
                and not any(seed in body for seed in _QUOTA_SEEDS)):
            found.append(node.name)
    return found


class RealWatchQuotaSeedLockTest(unittest.TestCase):
    def test_every_real_watch_process_is_given_a_seeded_quota_cache(self) -> None:
        offenders = [f"{path.name}::{name}" for path in sorted(TESTS_DIR.glob("test_*.py"))
                     if path != Path(__file__).resolve()
                     for name in unseeded_watch_classes(path.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [], "真 watch 會問真端點；"
                         "比照 RealProcessSmoke._seed_low_quota")

    def test_the_seed_scanner_has_teeth(self) -> None:
        bad = 'class T:\n def t(self):\n  subprocess.Popen([ctl, "watch"])\n'
        self.assertEqual(unseeded_watch_classes(bad), ["T"])
        self.assertEqual(unseeded_watch_classes(bad + "  self._seed_low_quota()\n"), [])


class FixedDeadlineLockTest(unittest.TestCase):
    def test_no_fixed_deadline_on_real_processes_in_tools_tests(self) -> None:
        offenders = [f"{path.name}:{line} {why}"
                     for path in sorted(TESTS_DIR.glob("*.py")) if path != Path(__file__).resolve()
                     for line, why in scan(path.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_the_scanner_has_teeth(self) -> None:
        bad = {
            "def f(p):\n p.wait(120)\n": "wait",
            "def f(p):\n p.communicate(timeout=60)\n": "communicate",
            "def f(t):\n t.join(5)\n": "join",
            "def f(s):\n s.run([1], timeout=15)\n": "timeout",
            "def f(x):\n d = time.monotonic() + 8\n while time.monotonic() < d:\n  x()\n": "迴圈",
            "def f(x, t):\n while time.time() - t < 5:\n  x()\n": "迴圈",
            "def f(s):\n t0 = time.monotonic()\n s.assertLess(time.monotonic() - t0, 2)\n": "量差",
        }
        for source, word in bad.items():
            with self.subTest(source=source):
                hits = scan(source)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(word, hits[0][1])
        good = ("def f(p, s):\n p.wait()\n ', '.join('ab')\n s.run([1], timeout=60)\n"
                f" p.wait(2)  {MARKER}驗逾時分支\n")
        self.assertEqual(scan(good), [])


class BoundedWaitBehaviourTest(unittest.TestCase):
    """helper 自身：事件到就放行，只有觀察得到的卡死才紅。"""

    def test_an_idle_tree_is_a_hang_and_gets_killed(self) -> None:
        proc = spawn_stdlib_sleeper(600)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        with self.assertRaises(subprocess.TimeoutExpired):
            _bounded_wait.wait_for_exit(proc, stall=1.0)
        self.assertIsNotNone(proc.poll(), "卡死的行程樹須已砍掉")

    def test_a_busy_child_outlives_the_stall_window(self) -> None:
        busy = ("import time\nend = time.process_time() + 2\n"
                "while time.process_time() < end:\n    pass\nprint('done')")
        done = _bounded_wait.run_bounded([stdlib_child_python(), "-c", busy], stall=1.0,
                                         capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "done")

    def test_a_caller_may_still_communicate_after_the_bounded_collect(self) -> None:
        with subprocess.Popen([stdlib_child_python(), "-c", "print('x')"], text=True,
                              encoding="utf-8", errors="replace",
                              stdout=subprocess.PIPE) as proc:
            self.assertEqual(_bounded_wait.communicate_bounded(proc)[0].strip(), "x")
            proc.communicate()  # 清理路徑常見：再收一次不得拋「讀已關閉的檔」

    def test_wait_until_fails_fast_when_the_producer_is_gone(self) -> None:
        proc = subprocess.Popen([stdlib_child_python(), "-c", "pass"])
        missing = Path(tempfile.gettempdir()) / "autosdd_never_written.flag"
        with self.assertRaisesRegex(AssertionError, "產出者已結束"):
            _bounded_wait.wait_until(missing.exists, "旗標檔", producer=proc)

    def test_wait_until_and_join_report_the_ceiling(self) -> None:
        release = threading.Event()
        thread = threading.Thread(target=release.wait, daemon=True)
        thread.start()
        self.addCleanup(release.set)
        with self.assertRaisesRegex(AssertionError, "絕對上限"):
            _bounded_wait.join_bounded(thread, ceiling=0.2)
        with self.assertRaisesRegex(AssertionError, "絕對上限"):
            _bounded_wait.wait_until(lambda: False, "永不發生", ceiling=0.2)

    def test_without_psutil_only_the_ceiling_applies(self) -> None:
        with mock.patch.dict(sys.modules, {"psutil": None}):
            self.assertIsNone(_bounded_wait._tree_progress(1))


class ProcessTreeIdentityTest(unittest.TestCase):
    """OI-20261210-020：pid 重用不得把無關行程算進自己的行程樹（假行程表，確定性重現）。"""

    def test_an_older_orphan_behind_a_reused_parent_pid_is_not_a_descendant(self) -> None:
        # 100＝本測試開的根；200＝它的子；200 這個號碼先前屬於別人，其孤兒 300 仍記著 parent=200
        rows = [(200, 100), (300, 200), (400, 200), (500, 100)]
        born = {100: 1000, 200: 1100, 300: 50, 400: 1200, 500: None}
        self.assertEqual(sorted(_platform_helpers.tree_from_table(100, rows, born.get)),
                         [200, 400])

    def test_orphans_of_an_already_reaped_root_are_still_found(self) -> None:
        self.assertEqual(_platform_helpers.tree_from_table(7, [(8, 7)], {8: 5}.get), [8])


if __name__ == "__main__":
    unittest.main()
