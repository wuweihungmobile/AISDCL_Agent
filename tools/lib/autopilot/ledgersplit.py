"""帳本檔變更自各提交剝離、集中成尾端單一提交（APD §3.2 步 3、§4.3；AC-MG-01d）。

WHY：推送範圍淨額棘輪（§4.1）要靠「帳本只在尾端提交」才能前綴推送——修復本體先推（帳本在該點與
`<remote_sha>` 相同 ⇒ 淨額 0），尾端帳本提交留本地。做法是 plumbing（暫存 index＋`commit-tree`），
不碰任何工作樹、不用 `reset --hard`／`checkout --` 等毀滅形態（鐵律五）。
"""

from __future__ import annotations

import fnmatch
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from lib import temp_roots

from .carrier import Git

#: 三本帳（缺陷／外部阻塞／結構性長債）；SSOT＝`ledger_closing_guards` 的檔名常數。
LEDGER_GLOBS = (
    "docs/06_quality/AutoSDD_Defect_Log*.md",
    "docs/06_quality/AutoSDD_External_Blocked_Log.md",
    "docs/06_quality/AutoSDD_Structural_Debt_Log.md",
)
TAIL_SUBJECT = "chore(ledger): 帳本變更集中尾端提交（autopilot merge）"


def is_ledger(path: str) -> bool:
    return any(fnmatch.fnmatchcase(path, g) for g in LEDGER_GLOBS)


def _ident(git: Git, sha: str) -> dict[str, str]:
    fields = git.out("log", "-1", "--format=%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI", sha).split(
        "\0"
    )
    keys = (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_AUTHOR_DATE",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_COMMITTER_DATE",
    )
    return dict(zip(keys, fields, strict=True)) if len(fields) == len(keys) else {}


def split_ledger(git: Git, base: str, commits: Sequence[str]) -> tuple[str, dict[str, int]]:
    """以 `base` 為父、依序重建 `commits`（皆為 `base` 之後的線性提交）：每個提交的樹把帳本路徑
    換回 `base` 的版本，提交後樹與前一點相同者丟棄；最後把 `commits` 末端的完整帳本內容放進一個
    尾端提交。回 `(新 tip, {"dropped": n, "tail": 0|1})`。"""
    stats = {"dropped": 0, "tail": 0}
    if not commits:
        return base, stats
    base_tree = git.out("rev-parse", f"{base}^{{tree}}")
    prev, prev_tree = base, base_tree
    fd, idx = tempfile.mkstemp(
        prefix="autopilot-ledger-index-", dir=temp_roots.configured_tmp_root())
    os.close(fd)
    os.unlink(idx)  # 讓 git 自己建立空 index
    ienv = {"GIT_INDEX_FILE": idx}
    try:
        for c in commits:
            tree = git.out("rev-parse", f"{c}^{{tree}}")
            changed = [
                p
                for p in git.out(
                    "-c",
                    "core.quotepath=false",
                    "diff-tree",
                    "-r",
                    "--name-only",
                    "-z",
                    base_tree,
                    tree,
                ).split("\0")
                if p and is_ledger(p)
            ]
            if changed:
                git("read-tree", tree, env=ienv)
                for p in changed:
                    at_base = git.out("ls-tree", base, "--", p)
                    if at_base:
                        meta, _ = at_base.split("\t", 1)
                        mode, _kind, sha = meta.split()
                        git("update-index", "--add", "--cacheinfo", f"{mode},{sha},{p}", env=ienv)
                    else:
                        git("update-index", "--force-remove", "--", p, env=ienv)
                tree = git("write-tree", env=ienv).stdout.strip()
            if tree == prev_tree:
                stats["dropped"] += 1
                continue
            msg = git.out("log", "-1", "--format=%B", c) or "autopilot"
            prev = git(
                "commit-tree", tree, "-p", prev, input=msg + "\n", env=_ident(git, c)
            ).stdout.strip()
            prev_tree = tree
        tip_tree = git.out("rev-parse", f"{commits[-1]}^{{tree}}")
        if tip_tree != prev_tree:
            prev = git(
                "commit-tree",
                tip_tree,
                "-p",
                prev,
                input=TAIL_SUBJECT + "\n",
                env=_ident(git, commits[-1]),
            ).stdout.strip()
            stats["tail"] = 1
    finally:
        Path(idx).unlink(missing_ok=True)
    return prev, stats
