"""推送後等 GitHub CI（薄殼：只組 argparse；判準全在 `lib/ciwait/`）。

用法（背景跑、輸出導檔；**不要**手寫 `gh run list` 輪詢迴圈，那個形態會被守衛擋下）：
    python tools/ci_wait.py --commit <rev> > ci_wait.log 2>&1      # 阻塞等到跑完
    python tools/ci_wait.py --once --commit <rev>                   # 單次快照，不睡眠
    python tools/ci_wait.py --once --since-commit <rev> --branch main \
        --workflow <名> [--workflow …]                              # 結案判準：S 或其後代綠

結束碼：0＝全部通過｜1＝有 workflow 失敗或被取消｜2＝未完成（wait＝到截止時間仍有未完成；
once＝pending）｜3＝查不到 run、查詢持續失敗、gh 缺席、SHA 解不出、fetch 失敗、孤兒 SHA、
**usage 錯誤**（argparse 預設的 exit 2 會與「未完成」撞碼，故覆寫成 3）。最後一行恆為
`CI_WAIT_VERDICT=<pass|fail|timeout|pending|no-runs> [reason=…] [category=…] [rerun=…]
sha=<完整 SHA> runs=<n> [mode=once] [branch=…] [green=…] [red=…]`
（key=value，以 key 取值，不依賴位置）。
`--failures-json <檔>` 在結束前把失敗明細寫成 schema v1（綠也寫；原子寫；寫失敗 rc 3）。
`--timeout-min` 是硬上限，須小於背景工具自己的 timeout，讓本工具自己結束而不是被收掉。
紅轉綠：`--heal-red [--since-days N] [--dry-run]` 對 main 上尚未轉綠的紅 run 發 `gh run rerun
--failed`（容量類沿用 QUEUE_RERUN_MAX、用完改退避重跑，其餘每 run 一次）；末行 `CI_HEAL_VERDICT=…`。
main 紅哨：`--main-red` 各 workflow 最新 run 已紅 ≥ 門檻分鐘者（同 watch `ci_red` 判準）；末行
`CI_MAIN_RED_VERDICT=<ok|red|unknown>`，rc 0（讀不到 3）。
無主紅稽核：`--red-audit [--since-days N]` main 窗內每支紅須有負責狀態（退避重跑／改道、有效 OIR
CI 驅動器、work 項／修復分支、後代進行中或綠）；末行 `CI_RED_AUDIT=<ok|orphan|unknown> n=…`，
rc 0｜1 無主｜3 讀不到。`--heal-red` 另把「重跑轉綠」登記為偶發（末行 `flaky=<n>`）。
無人窗口自癒：`--sweep` ＝ `--heal-red` 後接 `--red-audit`（快取夠新則略過），由 OIR 驅動器的 CI
跳順帶呼叫；末行 `CI_RED_SWEEP=<ok|orphan|unknown|skipped>`，rc 恆 0。
雲端守護：`--cloud-guard [--dry-run]`（`ci-red-guard.yml` 用；狀態全由 GitHub 事實推導，維護唯一
追蹤 Issue）；末行 `CI_CLOUD_GUARD=<ok|open|pending|unknown> …`，rc 0（有紅也是 0）｜3 讀寫失敗。
workflow 以環境變數傳觸發結論與接力段數：`CI_GUARD_TRIGGER`、`CI_GUARD_ASSIGNEE`、
`CI_GUARD_RELAY_HOP`；需要回看時寫 `GITHUB_OUTPUT` 的 `next_wait_sec`／`relay_hop`。
契約全文＝`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.0。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import _stdio_utf8  # noqa: F401  # stdout／stderr 強制 UTF-8 的唯一實作，本檔不另寫
from lib.ciwait import cloudguard, core, heal, mainred, once, redaudit, sweep

_USAGE_RC = core.EXIT_NO_RUNS


class _Parser(argparse.ArgumentParser):
    """usage 錯誤一律 rc 3＋`reason=usage` 末行（argparse 預設 exit(2)，會與「未完成」撞碼）。"""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise SystemExit(_usage(message))


def _usage(message: str) -> int:
    print(f"ci_wait: {message}", file=sys.stderr)
    print("CI_WAIT_VERDICT=no-runs reason=usage sha=? runs=0")
    return _USAGE_RC


def _board_dispatch(argv: list[str]) -> int:
    """`--board-dispatch`（每小時排程）與其 `-install`／`-remove`／`-status`（REQ-AP-CI-53）。"""
    from datetime import datetime  # noqa: PLC0415

    import quota_gate  # noqa: PLC0415 — tools/lib 由 lib.ciwait 套件補進 sys.path

    from lib.ciwait import board, ghio, local, repair  # noqa: PLC0415
    from lib.ciwait.model import ReadError  # noqa: PLC0415
    from lib.openitems import schedcache  # noqa: PLC0415
    from lib.sessionctl import control, crashguard  # noqa: PLC0415

    root = Path(__file__).resolve().parents[1]
    now = datetime.now().astimezone()
    verb = argv[0].removeprefix("--board-dispatch").lstrip("-")
    if verb:
        rc, line = repair.schedule(verb, schedcache.select_backend(), root, now)
        print(line)
        return rc

    def body() -> int:
        quota_gate.apply_env_defaults(os.environ)  # 主控模型（env.shared）與額度政策
        deps = repair.default_deps(root, ignore=control.is_supervision_call)
        try:
            loaded = board.load(ghio.default_runner)
            if loaded is None:
                raise ReadError("看板不存在")
            local.dispatch(loaded, root=root, run=ghio.default_runner, now=now, deps=deps)
        except ReadError as exc:
            out = repair.Outcome("dispatch_failed", detail=str(exc)[:200])
            repair.log(deps.trace, out, now)
            print(out.line())
            return 3
        return 0

    return crashguard.run("ci-board-dispatch", body)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("--board-dispatch", "--board-dispatch-install",
                            "--board-dispatch-remove", "--board-dispatch-status"):
        return _board_dispatch(args)
    ap = _Parser(
        description="等某個提交的 GitHub workflow 全部跑完。結束碼：0 全過｜1 有失敗或取消｜"
                    "2 未完成｜3 查不到 run／查詢持續失敗／SHA 解不出／usage 錯誤。",
        epilog="--timeout-min 是硬上限，必須小於背景工具的 timeout。")
    ap.add_argument("--commit", default=None, help="提交（預設 HEAD；一律先解成完整 SHA）")
    ap.add_argument("--timeout-min", type=float, default=40.0, help="硬截止時間（分鐘，預設 40）")
    ap.add_argument("--interval-sec", type=float, default=60.0, help="輪詢間隔（秒，預設 60）")
    ap.add_argument("--grace-min", type=float, default=5.0,
                    help="超過這段時間仍查到 0 支 run 就明確失敗（分鐘，預設 5）")
    ap.add_argument("--expect", type=int, default=0, help="至少要有幾支 workflow（選填）")
    ap.add_argument("--workflow", action="append", default=[],
                    help="只等這幾支（可重複；每支都必須出現）")
    ap.add_argument("--once", action="store_true", help="單次查詢：不輪詢、不睡眠")
    ap.add_argument("--since-commit", default=None, metavar="REV",
                    help="（僅 --once）結案判準：REV 或其後代的最新提交上，每條 --workflow 皆綠")
    ap.add_argument("--branch", default="main", help="後代判準取 origin/<branch>（預設 main）")
    ap.add_argument("--failures-json", default="", metavar="FILE",
                    help="結束前把失敗明細寫成 schema v1 JSON（綠也寫）")
    ap.add_argument("--heal-red", action="store_true",
                    help="紅轉綠：對 main 上尚未轉綠的紅 run 發 gh run rerun --failed（末行 "
                         "CI_HEAL_VERDICT=）")
    ap.add_argument("--since-days", type=int, default=14, help="（--heal-red）往回看幾天")
    ap.add_argument("--dry-run", action="store_true",
                    help="（--heal-red／--cloud-guard）只分類列出，不重跑、不寫 Issue")
    ap.add_argument("--cloud-guard", action="store_true",
                    help="雲端守護一趟：自癒重跑＋稽核＋同步唯一追蹤 Issue（末行 CI_CLOUD_GUARD=）")
    ap.add_argument("--main-red", action="store_true",
                    help="main 紅哨：各 workflow 最新 run 已紅 ≥ 門檻分鐘者（末行 "
                         "CI_MAIN_RED_VERDICT=）")
    ap.add_argument("--red-audit", action="store_true",
                    help="無主紅稽核：main 窗內每支紅 run 須對得到負責狀態（末行 CI_RED_AUDIT=；"
                         "rc 0 ok｜1 orphan｜3 讀不到）")
    ap.add_argument("--sweep", action="store_true",
                    help="無人窗口自癒一跳：--heal-red＋--red-audit（快取新於 --min-interval-min "
                         "分則略過；末行 CI_RED_SWEEP=）")
    ap.add_argument("--min-interval-min", type=float, default=sweep.DEFAULT_MIN_INTERVAL_MIN,
                    help="（--sweep）快取新於這麼多分鐘就略過")
    ap.add_argument("--oi-root", default=None, metavar="DIR",
                    help="（--heal-red／--red-audit／--sweep）OIR 根（預設本 repo；沙盒 E2E 用）")
    ns = ap.parse_args(argv)
    oi_root = {"oi_root": Path(ns.oi_root)} if ns.oi_root else {}
    if ns.cloud_guard:
        hop = os.environ.get("CI_GUARD_RELAY_HOP", "")
        return cloudguard.run_guard(since_days=ns.since_days, branch=ns.branch,
                                    run=core.default_runner, dry_run=ns.dry_run,
                                    trigger=os.environ.get("CI_GUARD_TRIGGER", ""),
                                    assignee=os.environ.get("CI_GUARD_ASSIGNEE", ""),
                                    relay_hop=int(hop) if hop.isdigit() else 0,
                                    emit=lambda s: print(s, flush=True))
    if ns.sweep:
        return sweep.sweep_main(since_days=ns.since_days, branch=ns.branch,
                                run=core.default_runner, emit=lambda s: print(s, flush=True),
                                min_interval_min=ns.min_interval_min,
                                oi_root=Path(ns.oi_root) if ns.oi_root else None)
    if ns.red_audit:
        return redaudit.cli_main(since_days=ns.since_days, branch=ns.branch,
                                 run=core.default_runner, emit=lambda s: print(s, flush=True),
                                 **({"root": Path(ns.oi_root)} if ns.oi_root else {}))
    if ns.main_red:
        return mainred.cli_main(branch=ns.branch, run=core.default_runner,
                                emit=lambda s: print(s, flush=True))
    if ns.heal_red:
        return heal.heal_main_reds(since_days=ns.since_days, branch=ns.branch,
                                   dry_run=ns.dry_run, run=core.default_runner,
                                   emit=lambda s: print(s, flush=True), **oi_root)
    if ns.dry_run:
        return _usage("--dry-run 只能與 --heal-red／--cloud-guard 併用")
    if ns.since_commit is not None:
        if not ns.once:
            return _usage("--since-commit 只能與 --once 併用")
        if ns.commit is not None:
            return _usage("--since-commit 與 --commit 互斥")
        if not ns.workflow:
            return _usage("--since-commit 至少要一個 --workflow")
    rev = ns.since_commit if ns.since_commit is not None else (ns.commit or "HEAD")
    sha, err = core.resolve_sha(rev, core.default_runner)
    if sha is None:
        print(err, file=sys.stderr)
        print("CI_WAIT_VERDICT=no-runs sha=? runs=0")
        return _USAGE_RC
    emit = lambda s: print(s, flush=True)  # noqa: E731
    common = {"sha": sha, "workflows": tuple(ns.workflow), "failures_json": ns.failures_json,
              "branch": ns.branch}
    if ns.once:
        return once.run_once(once.OnceOptions(since=ns.since_commit is not None, **common),
                             emit=emit)
    return core.wait(core.Options(
        timeout_min=ns.timeout_min, interval_sec=ns.interval_sec, grace_min=ns.grace_min,
        expect=ns.expect, **common), emit=emit)


if __name__ == "__main__":
    sys.exit(main())
