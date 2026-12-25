"""OI-20261207-017 E2E：全機單套互斥 tools/lib/suite_lock.py 與 pre-push 合計 worker 不超核。

事故：同機同時三套根層全套，54 worker 搶 20 核（CPU 100%、每套慢 1.5～2.5 倍）。
鎖的是「第二套必須等第一套」這個意圖，不是函式回傳值，所以全部用真行程：
子行程經真 `tools/run_root_unittests.py` 的 `cli()` 入口（`main` 換成只記時間的替身，
不跑真全套），鎖路徑一律臨時檔（`AUTOSDD_SUITE_LOCK_PATH`），絕不碰真鎖。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bounded_wait import communicate_bounded, wait_until
from _platform_helpers import (
    stdlib_child_python,  # noqa: E402
    usable_bash_for_fixture,  # noqa: E402
)

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"
_BASH = usable_bash_for_fixture()

_CHILD = """\
import os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.environ["T_TOOLS"])
import run_root_unittests as R

def log(what):
    with open(os.environ["T_LOG"], "a", encoding="utf-8") as f:
        f.write(f"{os.environ['T_TAG']} {what} {time.time()}\\n")

def fake_main():
    log(f"pid{os.getpid()}")  # 握手：測試端核對 Popen.pid 就是這個真直譯器（OI-20261209-013）
    log("start")
    if os.environ.get("T_NEST"):
        env = dict(os.environ, T_NEST="", T_TAG=os.environ["T_TAG"] + "-nested")
        subprocess.run([sys.executable, __file__], env=env, timeout=60, check=True)
    if os.environ.get("T_RAISE"):
        raise RuntimeError("boom")
    release, limit = os.environ.get("T_UNTIL"), time.monotonic() + 900  # 測試端死了也不留孤兒
    while release and not os.path.exists(release) and time.monotonic() < limit:
        time.sleep(0.05)
    log("end")
    return 0

R.main = fake_main
raise SystemExit(R.cli([]))
"""


class SuiteLockE2ETestCase(unittest.TestCase):
    """真子行程搶 `tools/lib/suite_lock.py` 的全機鎖（經 run_root_unittests.cli）。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="suite_lock_e2e_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.script = self.tmp / "child.py"
        self.script.write_text(_CHILD, encoding="utf-8", newline="\n")
        self.log = self.tmp / "log.txt"
        self.lock = self.tmp / "root_suite.lock"
        self.release = self.tmp / "release"
        self.procs: list[subprocess.Popen] = []
        self.addCleanup(self._reap)

    def _reap(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()

    def _spawn(self, tag: str, out=subprocess.PIPE, **extra: str) -> subprocess.Popen:
        env = {k: v for k, v in os.environ.items() if k not in (
            "AUTOSDD_SUITE_LOCK_HELD", "GITHUB_ACTIONS", "AUTOSDD_TEST_SHARD")}
        env.update(T_TOOLS=str(TOOLS), T_LOG=str(self.log), T_TAG=tag,
                   AUTOSDD_SUITE_LOCK_PATH=str(self.lock),
                   AUTOSDD_SUITE_LOCK_NOTE_SEC="0.5", PYTHONUTF8="1")
        env.update(extra)
        # 只用標準庫 ⇒ 基底直譯器（venv 啟動器的孫行程 kill 後仍握鎖檔，OI-20261209-013）
        proc = subprocess.Popen(
            [stdlib_child_python(), str(self.script)], env=env, stdout=out,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        self.procs.append(proc)
        return proc

    def _events(self) -> dict[str, float]:
        out: dict[str, float] = {}
        if self.log.exists():
            for line in self.log.read_text(encoding="utf-8").splitlines():
                tag, what, stamp = line.split()
                out[f"{tag}:{what}"] = float(stamp)
        return out

    def _wait_event(self, key: str) -> None:
        wait_until(lambda: key in self._events(), f"event {key}（子行程事件檔）",
                   producer=self.procs[-1], interval=0.1)

    def _hold(self) -> subprocess.Popen:
        """起第一套並等它握住鎖；`self.release` 出現才放手。不用固定秒數：機器忙時第二套起得慢，
        第一套會先放手，等於沒測到「等」（2026-12-26 快檢實跡：等了 1 秒卻沒有等待行）。"""
        first = self._spawn("A", T_UNTIL=str(self.release))
        self._wait_event("A:start")
        return first

    def test_second_suite_waits_and_starts_only_after_first_ends(self) -> None:
        first = self._hold()
        shown = self.tmp / "b.txt"
        with shown.open("wb") as sink:
            second = self._spawn("B", out=sink)
        wait_until(lambda: "[suite_lock] 等待 pid=" in shown.read_text("utf-8", "replace"),
                   "第二套印出等待行", producer=second)
        self.release.touch()
        communicate_bounded(second)
        communicate_bounded(first)
        out_b = shown.read_text("utf-8", "replace")
        ev = self._events()
        self.assertEqual((first.returncode, second.returncode), (0, 0), out_b)
        self.assertGreaterEqual(ev["B:start"], ev["A:end"], "套與套並行了")
        self.assertRegex(out_b, r"等待 pid=\d+ cmd=\S*child\.py")
        self.assertFalse(self.lock.exists(), "結束後鎖檔應釋放")

    def test_killed_holder_is_taken_over_not_deadlocked(self) -> None:
        first = self._hold()
        self.assertIn(f"A:pid{first.pid}", self._events(), "持鎖者須是直接子行程")
        first.kill()
        communicate_bounded(first)
        self.assertTrue(self.lock.exists(), "被殺的持鎖者留下殘鎖才是要測的情境")
        second = self._spawn("B")
        out_b = communicate_bounded(second)[0]
        self.assertEqual(second.returncode, 0, out_b)
        self.assertIn("B:end", self._events())

    def test_exception_in_suite_still_releases_lock(self) -> None:
        proc = self._spawn("A", T_RAISE="1")
        communicate_bounded(proc)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.lock.exists(), "例外離開仍須釋放")

    def test_wait_timeout_is_loud_and_never_runs_in_parallel(self) -> None:
        first = self._hold()
        second = self._spawn("B", AUTOSDD_SUITE_LOCK_WAIT_SEC="1.5")
        out_b = communicate_bounded(second)[0]
        self.release.touch()
        communicate_bounded(first)
        self.assertEqual(second.returncode, 1, out_b)
        self.assertIn("等待逾時", out_b)
        self.assertNotIn("B:start", self._events(), "逾時後不得硬跑")

    def test_suite_spawned_by_the_holder_does_not_deadlock_on_itself(self) -> None:
        proc = self._spawn("A", T_NEST="1")
        out = communicate_bounded(proc)[0]
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("A-nested:end", self._events())

    def test_ci_and_shard_runs_are_not_serialized(self) -> None:
        for name, extra in (("ci", {"GITHUB_ACTIONS": "true"}),
                            ("shard", {"AUTOSDD_TEST_SHARD": "1/2"})):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                self.release.unlink(missing_ok=True)
                first = self._hold()
                other = self._spawn("B", **extra)
                out = communicate_bounded(other)[0]
                self.release.touch()
                communicate_bounded(first)
                ev = self._events()
                self.assertEqual(other.returncode, 0, out)
                self.assertLess(ev["B:start"], ev["A:end"], "CI／分片行為應與修前相同")
                self.assertNotIn("[suite_lock]", out)


class PrePushWorkerBudgetTestCase(unittest.TestCase):
    """pre-push（tools/git-hooks/pre-push）真跑：root＋背景 leg 合計 worker 不超邏輯核。"""

    CORES = 20

    def setUp(self) -> None:
        self.assertIsNotNone(_BASH, "pre-push 是 bash 腳本：缺 bash 要大聲失敗，不靜默 skip")
        self.tmp = Path(tempfile.mkdtemp(prefix="pp_budget_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.seen = self.tmp / "ROOT_WORKERS"
        self._git("init", "-q")
        no_hooks = self.tmp / "nohooks"
        no_hooks.mkdir()
        for key, val in (("user.email", "t@e.c"), ("user.name", "T"),
                         ("commit.gpgsign", "false"), ("core.hooksPath", str(no_hooks))):
            self._git("config", key, val)
        for rel in ("git-hooks/pre-push", "lib/windowsapps_guard.sh"):
            shutil.copy(TOOLS / rel, self._put(f"tools/{rel}"))
        for hook in ("AutoClaude/tools/git-hooks/pre-push", "AISDLC_SDD/.githooks/pre-push"):
            self._write(hook, "#!/usr/bin/env bash\nexit 0\n")
        self._write("tools/lib/cpu_budget.py", (
            "import sys\na = sys.argv[1:]\n"
            "r = int(a[a.index('--reserve') + 1]) if '--reserve' in a else 0\n"
            f"print(max(1, {self.CORES} - 2 - r))\n"))
        self._write("tools/run_root_unittests.py", (
            "import os\nfrom pathlib import Path\n"
            f"Path(r'{self.seen}').write_text(\n"
            "    os.environ.get('AUTOSDD_PARALLEL_TESTS_WORKERS', ''))\n"))
        for guard in ("check_script_parity", "check_ntfs_paths", "check_defect_log_crossref",
                      "check_wrapper_thinness", "check_handoff_carriers",
                      "check_pytest_baseline_sites", "check_gha_action_versions",
                      "archive_defect_log", "sync_onboarding_baselines",
                      "refresh_nightly_anchor", "_script_scan_surface"):
            self._write(f"tools/{guard}.py", "raise SystemExit(0)\n")
        # OI-20261210-019：缺 autopilot.py ⇒ pre-push 依設計 fail-safe 四 leg 全跑；
        # 本測試量 worker 預算，stub `legs` 回空集合＋ok，leg 由前綴下限決定。
        self._write("tools/autopilot.py",
                    "print('LEGS=')\nprint('UNCOVERED=')\nprint('LEGS_VERDICT=ok')\n")
        self._write("tools/ci_wait.py", "raise SystemExit(0)\n")  # 非綠守衛放行
        self._write(".claude/hooks/trivial_hook.py", "OK = True\n")
        self._write(".github/workflows/aisdlc-sdd-ci.yml",
                    'name: x\non:\n  push:\n    paths:\n      - "AISDLC_SDD/**"\n')
        self._write("docs/x.md", "base\n")
        self.base = self._commit("base")

    def _git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def _put(self, rel: str) -> Path:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _write(self, rel: str, text: str) -> None:
        self._put(rel).write_text(text, encoding="utf-8", newline="\n")

    def _commit(self, msg: str) -> str:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", msg)
        return self._git("rev-parse", "HEAD")

    def _push(self, touch: tuple[str, ...], **env_extra: str) -> tuple[int, str]:
        for rel in touch:
            self._write(rel, "changed\n")
        sha = self._commit("change")
        env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOSDD_PARALLEL")
               and k not in ("PYTEST_XDIST_AUTO_NUM_WORKERS", "AUTOCLAUDE_SKIP_HOOKS")}
        env["AUTOSDD_ALLOW_PATH_PYTHON"] = "1"
        exe_dir = str(Path(sys.executable).parent)
        env["PATH"] = os.pathsep.join([exe_dir, str(Path(_BASH).parent), env.get("PATH", "")])
        env.update(env_extra)
        proc = subprocess.run(
            [_BASH, "tools/git-hooks/pre-push"], cwd=self.repo, env=env, timeout=300,
            input=f"refs/heads/main {sha} refs/heads/main {self.base}\n".encode(),
            capture_output=True)
        return proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", errors="replace")

    def _seen(self) -> int:
        return int(self.seen.read_text(encoding="utf-8"))

    def test_root_leg_gives_way_to_two_background_legs(self) -> None:
        rc, out = self._push(("docs/x.md", "AutoClaude/a.txt", "AISDLC_SDD/a.txt"))
        self.assertEqual(rc, 0, out)
        # stub W = 18；兩背景 leg 各 2 worker ⇒ root 讓出 4，合計 18 + ... <= 邏輯核
        self.assertEqual(self._seen(), self.CORES - 2 - 4, out)
        self.assertLessEqual(self._seen() + 4, self.CORES, "合計 worker 超過邏輯核")

    def test_root_leg_gives_way_to_one_background_leg(self) -> None:
        rc, out = self._push(("docs/x.md", "AutoClaude/a.txt"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self._seen(), self.CORES - 2 - 2, out)

    def test_serial_run_keeps_full_budget(self) -> None:
        rc, out = self._push(("docs/x.md", "AutoClaude/a.txt", "AISDLC_SDD/a.txt"),
                             AUTOSDD_PREPUSH_SERIAL_LEGS="1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self._seen(), self.CORES - 2, "序列（無並行 leg）時 W 不得被扣")

    def test_explicit_user_preset_is_respected(self) -> None:
        rc, out = self._push(("docs/x.md", "AutoClaude/a.txt", "AISDLC_SDD/a.txt"),
                             AUTOSDD_PARALLEL_TESTS_WORKERS="7")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self._seen(), 7)


class BudgetBesideTestCase(unittest.TestCase):
    """`tools/lib/cpu_budget.py` 的 budget_beside：扣掉並行背景 worker、單跑不變。"""

    def test_arithmetic_and_cli(self) -> None:
        sys.path.insert(0, str(TOOLS / "lib"))
        import cpu_budget  # noqa: PLC0415

        self.assertEqual(cpu_budget.budget_beside(0, 18, 20), 18)
        self.assertEqual(cpu_budget.budget_beside(4, 18, 20), 16)
        self.assertEqual(cpu_budget.budget_beside(99, 18, 20), 1)
        cmd = [sys.executable, str(TOOLS / "lib" / "cpu_budget.py"), "--legs", "1"]
        kw = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace",
              "timeout": 30, "env": dict(os.environ, PYTHONUTF8="1")}
        proc = subprocess.run([*cmd, "--reserve", "4"], **kw)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plain = subprocess.run(cmd, **kw)
        self.assertLessEqual(int(proc.stdout), int(plain.stdout))


if __name__ == "__main__":
    unittest.main()
