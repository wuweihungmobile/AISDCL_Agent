"""`python tools/autopilot.py merge|push|ratchet`——自動駕駛合入／推送管線的指令入口（薄殼）。

  merge --branch <代理分支> [--base-at-dispatch <sha>] [--dry-run] [--linux-affected]
                                                                      末行 MERGE_VERDICT=
  linux-image build                                                   末行 LINUX_IMAGE_VERDICT=
  push [--dry-run] [--no-wait] [--branch <b>]                         末行 PUSH_VERDICT=
  ratchet                                                             pre-push 逐 ref 呼叫
  nightly-commit                                末行 NIGHTLY_COMMIT_VERDICT=（夜間工作呼叫）
  legs --files-from <檔|->                           末行 LEGS_VERDICT=（pre-push 呼叫）
  leg-run <pp:autoclaude_smoke>                      執行 workflow 內該腿的 pytest 步驟

判準與步驟全在 `tools/lib/autopilot/`（設計＝`Autopilot_Pipeline_Design.md` §3～§4）。
"""

from __future__ import annotations

import argparse
import functools
import os
import subprocess
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))
import _stdio_utf8  # noqa: E402, F401  # stdio UTF-8 唯一實作（import 期即生效）
from lib.autopilot import (  # noqa: E402
    carrier,
    cifail,
    cimap,
    cipreflight,
    container_legs,
    engine_bridge_leg,
    linuxleg,
    nightly_backfill,
    outcome,
    pushgate,
)
from lib.autopilot import merge as _merge  # noqa: E402
from lib.autopilot import repin as _repin  # noqa: E402


def _ci_wait(root: Path, sha: str):  # 前景等待與預算（互動 40／無人依 harness 上限）住 cifail
    return cifail.run_ci_wait(root, sha, emit=print)


def _heal_red(root: Path) -> str:
    """推送 CI 判綠後對 main 紅 run 重跑一次（`ciwait.heal` 直接呼叫、不另起子行程）。
    回 `CI_HEAL_VERDICT=` 的結局字；rc≠0 時附 `-rcN`，讀不到清單則回 `no-runs`。"""
    from lib.ciwait import core, heal

    verdicts: list[str] = []

    def _say(text: str) -> None:
        print(text)
        if text.startswith(heal.VERDICT_PREFIX):
            verdicts.append(text[len(heal.VERDICT_PREFIX) :].split()[0])

    rc = heal.heal_main_reds(
        since_days=14, branch="main", dry_run=False, run=core.default_runner, emit=_say
    )
    word = verdicts[-1] if verdicts else "unknown"
    return word if rc == 0 else f"{word}-rc{rc}"


def _toplevel()-> Path | None:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()
    return Path(out) if out else None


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
    p.add_argument(
        "--branch",
        default="main",
        help="推送目標分支（預設 main；E2E 載具推一次性 ci-e2e/<時戳> 分支，TCS §9.3）",
    )
    m.add_argument(
        "--linux-affected",
        action="store_true",
        help="本次合入強制啟用 Linux 腿（AUTOSDD_LINUX_LEG_MODE=off 時升為 observe）",
    )
    sub.add_parser("ratchet")
    sub.add_parser("nightly-commit", help="提交夜間工作回填的追蹤檔（核對過才提交、不推送）")
    lg = sub.add_parser("legs", help="由 workflow 檔推導本機該跑的 leg（末行 LEGS_VERDICT=）")
    lg.add_argument("--files-from", required=True, help="換行分隔的變更路徑檔；`-` 讀 stdin")
    lr = sub.add_parser("leg-run", help="逐字執行 workflow 內該執行者的 pytest 步驟")
    lr.add_argument("executor")
    li = sub.add_parser("linux-image", help="容器腿映像預建（Linux＋engine-bridge）")
    li.add_argument("action", choices=("build",))
    args = ap.parse_args(argv)
    root = _TOOLS.parent
    if args.cmd == "ratchet":  # hook 的 cwd＝被推送 repo 的工作樹頂層（linked worktree 亦然）
        return pushgate.ratchet_cli([], _toplevel() or root)
    if args.cmd == "nightly-commit":  # 作用在本工具所在的樹＝夜間工作寫入的那棵
        return nightly_backfill.commit(root)
    if args.cmd in ("legs", "leg-run"):  # 作用在被推送 repo 的工作樹（pre-push 的 cwd）
        tree = _toplevel() or root
        if args.cmd == "legs":
            return cimap.legs_cli(tree, args.files_from)
        return cimap.leg_run(tree, args.executor)
    # merge／push 作用在**主線工作樹**：從 linked worktree 執行時 `_TOOLS.parent` 是該 worktree，
    # 不是主線（DEF-200-671），故由 git-common-dir 推主樹
    root = carrier.main_root(root)
    if args.cmd == "linux-image":
        status, tag = linuxleg.build_image(root)
        eb_status, eb_tag = engine_bridge_leg.build_image(root)
        print(
            f"LINUX_IMAGE_VERDICT={status} tag={tag or 'none'} "
            f"engine_bridge={eb_status} engine_bridge_tag={eb_tag or 'none'}"
        )
        return 0 if {status, eb_status} <= {"built", "exists"} else 1
    if args.cmd == "merge":
        mode = linuxleg.resolve_mode(os.environ, force=args.linux_affected)
        res = _merge.merge(
            args.branch,
            main=root,
            base_at_dispatch=args.base_at_dispatch,
            dry_run=args.dry_run,
            repin=_repin.repin,
            linux_leg=functools.partial(container_legs.run_container_legs, mode=mode),
            ci_preflight=functools.partial(cipreflight.run, main=root),  # APD §21.14
        )
        for ln in res.detail:
            print(ln)
        print(res.line)
        return 0 if res.verdict in ("ok", "noop") else 1
    verdict, line = pushgate.push(
        main=root,
        remote_ref=args.branch,
        dry_run=args.dry_run,
        ci_fn=None if args.no_wait or args.dry_run else _ci_wait,
        ci_ctx=cifail.CiContext(branch=args.branch),
        emit=print,
        heal_fn=None if args.no_wait or args.dry_run else _heal_red,
        no_wait=args.no_wait,
    )
    print(line)
    return outcome.push_exit_code(verdict, line)


if __name__ == "__main__":
    raise SystemExit(main())
