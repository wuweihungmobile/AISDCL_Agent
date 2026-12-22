"""洩漏圍籬的工作歸屬（OI-20261218-013）：別的 worktree 種的不算本次全套洩漏。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import scheduled_job_origin as origin  # noqa: E402

MAIN, OTHER, MINE = r"D:\repo", r"D:\tmp\worktrees\other", r"D:\tmp\worktrees\mine"
ROOTS = [MAIN, OTHER, MINE]


def _action(command: str, arguments: str) -> str:
    return f"<Exec><Command>{command}</Command><Arguments>{arguments}</Arguments></Exec>"


class PlantedElsewhereTest(unittest.TestCase):
    def test_a_sandbox_job_spawned_by_another_worktree_is_foreign(self) -> None:
        xml = _action(rf"{OTHER}\.venv\Scripts\pythonw.exe", r'"C:\Temp\sbx\tools\sessionctl.py"')
        self.assertTrue(origin.planted_elsewhere(xml, MAIN, ROOTS))

    def test_our_own_tree_and_unattributable_jobs_stay_ours(self) -> None:
        for xml in (_action("pythonw.exe", rf'"{MINE}\tools\session_resume_planner.py"'),
                    _action(rf"{MAIN}\.venv\Scripts\pythonw.exe",  # 借主樹 venv 不構成證據
                            rf'"{MINE}\tools\sessionctl.py"'),
                    _action("cmd.exe", "/c echo"), ""):
            with self.subTest(xml=xml):
                self.assertFalse(origin.planted_elsewhere(xml, MINE, ROOTS))

    def test_the_shared_venv_alone_does_not_blame_the_main_tree(self) -> None:
        xml = _action(rf"{MAIN}\.venv\Scripts\pythonw.exe", r'"C:\Temp\sbx\tools\x.py"')
        self.assertFalse(origin.planted_elsewhere(xml, MINE, ROOTS))

    def test_an_unreadable_job_is_still_counted_as_leaked(self) -> None:
        with mock.patch.object(origin, "job_definition", return_value=""):
            self.assertEqual(origin.foreign_jobs(["AutoSDD_Sentinel_x"]), set())


if __name__ == "__main__":
    unittest.main()
