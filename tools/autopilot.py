"""`python tools/autopilot.py merge|push|ratchet`——自動駕駛合入／推送管線的指令入口（薄殼）。

  merge --branch <代理分支> [--base-at-dispatch <sha>] [--dry-run]   末行 MERGE_VERDICT=
  push [--dry-run] [--no-wait]                                        末行 PUSH_VERDICT=
  ratchet                                                             pre-push 逐 ref 呼叫

判準與步驟全在 `tools/lib/autopilot/`（設計＝`Autopilot_Pipeline_Design.md` §3～§4）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))
import _stdio_utf8  # noqa: E402, F401  # stdio UTF-8 唯一實作（import 期即生效）
from lib.autopilot import carrier, pushgate  # noqa: E402
from lib.autopilot import merge as _merge  # noqa: E402
from lib.autopilot import repin as _repin  # noqa: E402


def _ci_wait(root: Path, sha: str) -> int:
    return subprocess.run(
        [sys.executable, str(root / "tools" / "ci_wait.py"), "--commit", sha], cwd=root
    ).returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="autopilot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--branch", required=True)
    m.add_argument("--base-at-dispatch")
    m.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("push")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-wait", action="store_true")
    sub.add_parser("ratchet")
    args = ap.parse_args(argv)
    root = _TOOLS.parent
    if args.cmd == "ratchet":  # hook 的 cwd＝被推送 repo 的工作樹頂層（linked worktree 亦然）
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        ).stdout.strip()
        return pushgate.ratchet_cli([], Path(top) if top else root)
    # merge／push 作用在**主線工作樹**：從 linked worktree 執行時 `_TOOLS.parent` 是該 worktree，
    # 不是主線（DEF-200-670／D-1），故由 git-common-dir 推主樹
    root = carrier.main_root(root)
    if args.cmd == "merge":
        res = _merge.merge(
            args.branch,
            main=root,
            base_at_dispatch=args.base_at_dispatch,
            dry_run=args.dry_run,
            repin=_repin.repin,
        )
        for ln in res.detail:
            print(ln)
        print(res.line)
        return 0 if res.verdict in ("ok", "noop") else 1
    verdict, line = pushgate.push(
        main=root,
        dry_run=args.dry_run,
        ci_fn=None if args.no_wait or args.dry_run else _ci_wait,
        emit=print,
    )
    print(line)
    return 0 if verdict in ("ok", "nothing") else 1


if __name__ == "__main__":
    raise SystemExit(main())
