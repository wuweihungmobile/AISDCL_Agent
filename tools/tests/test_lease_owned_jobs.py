"""洩漏圍籬的歸屬判定（OI-20261218-013）：別人的活租約放行；自己種的、孤兒、無租約照舊判死。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import lease_owned_jobs as owned  # noqa: E402
import sandbox_scope  # noqa: E402
import sentinel_lifecycle  # noqa: E402
from _platform_helpers import ABS_FAKE_REPO, spawn_stdlib_sleeper  # noqa: E402

SBX = "AutoSDD_RealVerify_sbx_13798972"
JOB = "AutoSDD_HandoffSpawn_23ea2c7e_202612230226"
BOX = ABS_FAKE_REPO / "Temp" / SBX
XML = f'<Arguments>"{BOX / "tools" / "sessionctl.py"}" park --fire</Arguments>'


def _ledger(folder: Path, pid: int, started: str) -> None:
    row = {"kind": "sandbox_root", "ident": str(BOX), "state": "made",
           "owner_pid": pid, "owner_started": started}
    (folder / "run.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")


class LeaseAttributionTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.holder = spawn_stdlib_sleeper(600)
        self.addCleanup(self.holder.stdout.close)
        self.addCleanup(self.holder.wait)
        self.addCleanup(self.holder.kill)
        self.started = sandbox_scope.proc_probe(self.holder.pid)[1]
        _ledger(self.folder, self.holder.pid, self.started)

    def _foreign(self, **seams) -> set[str]:
        return owned.foreign_leased([JOB], self.folder, definition=lambda _l: XML, **seams)

    def test_another_live_holders_job_is_let_through(self) -> None:
        self.assertEqual(self._foreign(own=lambda _pid: False), {JOB})

    def test_a_job_planted_from_our_own_process_tree_is_still_judged(self) -> None:
        self.assertTrue(owned.in_own_tree(self.holder.pid), "真行程：子行程屬本行程樹")
        self.assertTrue(owned.in_own_tree(os.getpid()))
        self.assertEqual(self._foreign(), set())

    def test_the_parent_lookup_survives_the_entry_file_first_on_path(self) -> None:
        """WHY：`tools/` 排在前面時裸名 `sessionctl` 是入口檔 `tools/sessionctl.py`，不是套件。"""
        code = ("import os, sys\n"
                "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
                "import lease_owned_jobs as o\n"
                "print(o._parent_of(os.getpid()) == os.getppid())\n")
        tools = Path(__file__).resolve().parents[1]
        proc = subprocess.run([sys.executable, "-c", code, str(tools), str(tools / "lib")],
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=60, check=False)
        self.assertEqual(proc.stdout.strip(), "True", proc.stderr)

    def test_an_orphan_of_a_dead_holder_is_still_judged(self) -> None:
        self.holder.kill()
        self.holder.wait()
        self.assertEqual(self._foreign(own=lambda _pid: False), set())

    def test_a_reused_pid_or_an_unrelated_job_is_still_judged(self) -> None:
        _ledger(self.folder, self.holder.pid, "2020-01-01T00:00:00+08:00")
        self.assertEqual(self._foreign(own=lambda _pid: False), set())
        _ledger(self.folder, self.holder.pid, self.started)
        got = owned.foreign_leased(["AutoSDD_Sentinel_x"], self.folder, own=lambda _p: False,
                                   definition=lambda _l: "<Arguments>x.py</Arguments>")
        self.assertEqual(got, set())


class LeakFenceWiringTest(unittest.TestCase):
    """`sentinel_lifecycle.leak_fence` 真的接上了歸屬判定（假排程器、假逐字稿與帳本）。"""

    def _fence_rc(self, foreign: set[str]) -> int:
        jobs: list[str] = []

        class _Backend:
            name = "fake"

            def list_jobs(self, _prefix):
                return list(jobs)

            def evidence_hint(self):
                return ""

        def run() -> int:
            jobs.append(JOB)
            return 0

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp}), \
                mock.patch.object(sentinel_lifecycle.schedule_backend, "select",
                                  return_value=_Backend()), \
                mock.patch.object(owned, "foreign_leased", return_value=foreign):
            return sentinel_lifecycle.leak_fence(run, Path(tmp), Path(tmp) / "ledger.jsonl")

    def test_the_fence_lets_a_foreign_leased_job_through_and_fails_the_rest(self) -> None:
        self.assertEqual(self._fence_rc({JOB}), 0)
        self.assertEqual(self._fence_rc(set()), 1)


if __name__ == "__main__":
    unittest.main()
