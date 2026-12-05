"""DEF-200-702：`detach_links` 只拆連結本身、不進入目標（git worktree remove 會穿透 junction）。

WHY：已併入的代理 worktree 若含指向主 `.venv` 的 junction，`cleanup_merged_worktrees` 直接交給
git 會刪光主 `.venv`；先拆連結是唯一防線，拆壞（進入目標）＝事故重演。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from autoclaude.utils.link_safe import detach_links, is_link


def _link(target: Path, link: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link)


def test_detach_links_keeps_target(tmp_path: Path) -> None:
    venv = tmp_path / "fake_venv"
    (venv / "Lib").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("x", encoding="utf-8")
    wt = tmp_path / "wt" / "sub"
    wt.mkdir(parents=True)
    _link(venv, wt / ".venv")
    assert is_link(str(wt / ".venv"))
    assert detach_links(str(tmp_path / "wt")) == []
    assert not os.path.lexists(wt / ".venv")
    assert (venv / "pyvenv.cfg").is_file() and (venv / "Lib").is_dir()


def test_plain_tree_untouched_and_missing_ok(tmp_path: Path) -> None:
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "f.txt").write_text("x", encoding="utf-8")
    assert detach_links(str(tmp_path / "a")) == []
    assert (tmp_path / "a" / "b" / "f.txt").is_file()
    assert not is_link(str(tmp_path / "missing"))
    assert detach_links(str(tmp_path / "missing")) == []
