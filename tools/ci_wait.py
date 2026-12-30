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
CI 非綠看板（REQ-AP-CI-40～53；`lib/ciwait/tick.py`）——任何狀態輸出都是 `CI_BOARD=` 那一行：
    --board-tick [--dry-run] [--budget N]   一趟（取證、缺陷群、重跑、寫看板與固定 Issue）；rc 0｜3
    --board-refresh [--force]               看板沒跟上（過期、漏紅、到點沒重跑）才派守護一趟、等至多
                                            5 分，再印 `CI_BOARD=`；rc 同 --board；等到紅燈時自動做
                                            --force＝自認沒落後也補（剛跑過仍不另派）
    --board [--recompute]                   讀看板（--recompute 重算不寫）；rc 0｜1 過期｜3
    --board-rate                            14 天非綠率與分母；rc 0｜1 過期｜3
    --board-check                           本機獨立對帳；rc 0｜1｜3
    --board-dispatch[-install|-remove|-status]   無人修復排程
    --board-fix <issue> apply|drop [--proof 原因]   在線主控套用無人窗口的修正檔（新分支＋提交＋
                                            `autopilot check`）或退回；rc 0｜1 拒絕或快檢紅｜3
    --red-gate merge|push|stop|cloud [--tip SHA] [--base SHA] [--tree DIR] [--claim-only]
                                            非綠守衛的唯一判準（`lib/ciwait/gate.py`）；rc 0 放行｜
                                            1 擋下｜3 判不出（不是通過）；末行 `CI_RED_GATE=`
    --board-retire <暫存分支>               只歸缺陷群、不刪 run（限 ci-preflight/*、ci-e2e/*）
    --group-status <issue>                  缺陷群解了沒；rc 0 已解｜1 未解｜3 讀不到或過期
    --board-verdict <issue> rooted|bypassed|open --proof <提交或說明>
                                            歷史缺陷群判定。rooted 的 --proof 寫
                                            `<修復提交> [run=<綠 run>] [test=<替代測試>]
                                            [job=<舊> => <新>] [step=<步驟>[ => <新>]]`
                                            （job=、step= 可寫多組）；
                                            修復提交在 main 上且動到 .md 以外的檔，原失敗測試要
                                            在綠 run 逐支列名通過（改名也可用提交訊息
                                            `CI-Fix: #<issue> 舊名 => 新名` 宣告）
契約全文＝`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.0。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import _stdio_utf8  # noqa: F401  # stdout／stderr 強制 UTF-8 的唯一實作，本檔不另寫
from lib.ciwait import core, once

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


def _pre_push_line(state, now, days: int = 14) -> str:
    """推送前偵測的兩個量（REQ-AP-CI-14）：窗內 main 推送紅的 job，本機有無執行者。"""
    from datetime import timedelta  # noqa: PLC0415

    from lib.autopilot import cimap  # noqa: PLC0415

    since = now - timedelta(days=days)
    reds = [(i.run.path, job) for i in state.items
            if i.run.branch == "main" and i.run.event == "push" and i.run.created_at >= since
            and i.run.conclusion in ("failure", "timed_out") for job in i.evidence.failed_jobs]
    got = cimap.red_split(Path(__file__).resolve().parents[1], reds)
    return "CI_PD " + " ".join(f"{k}={v}" for k, v in got.items()) + f" days={days}"


def _refresh_board(say, force: bool = False) -> None:  # noqa: ANN001
    """看板沒跟上就補一趟（APD §21.12 十二 D3）；測試與 CI 環境不派。"""
    from datetime import datetime  # noqa: PLC0415

    from lib.ciwait import ghio, refresh, stopgate  # noqa: PLC0415

    refresh.ensure(ghio.default_runner, say=say, may_dispatch=stopgate.may_spawn(),
                   force=force,
                   now=lambda: datetime.now().astimezone())


def _board(ns: argparse.Namespace) -> int | None:
    """看板子指令；不是看板指令回 None。"""
    from datetime import datetime  # noqa: PLC0415

    now = datetime.now().astimezone()
    if not (ns.board or ns.board_refresh or ns.board_tick or ns.board_check or ns.board_retire
            or ns.board_verdict or ns.board_fix or ns.board_rate or ns.red_gate
            or ns.group_status is not None):
        return None
    from lib.ciwait import actuate, board, gate, ghio, local, tick  # noqa: PLC0415
    from lib.ciwait.model import ReadError  # noqa: PLC0415

    run = ghio.default_runner
    if ns.red_gate:
        return gate.enforce(ns.red_gate, root=Path(ns.tree or Path.cwd()), tip=ns.tip, base=ns.base,
                            need_green=not ns.claim_only, run=run, now=now)
    if ns.board_tick:
        return tick.tick(run=run, now=now, dry_run=ns.dry_run, budget=ns.budget)
    if ns.board_check:
        from lib.ciwait import localfacts, stopgate  # noqa: PLC0415
        from lib.openitems import schedcache  # noqa: PLC0415

        rc, line = local.check(run, now, (lambda: localfacts.collect(
            Path(__file__).resolve().parents[1], now, schedcache.select_backend(), run))
            if stopgate.may_spawn() else list)
    elif ns.board_fix:
        from lib.ciwait import repair, repairfix, stopgate  # noqa: PLC0415

        number, verb = ns.board_fix
        if not number.isdigit() or verb not in ("apply", "drop"):
            return _usage("--board-fix 要給缺陷群 Issue 編號與 apply｜drop")
        trace, issue = stopgate.trace_dir(), int(number)
        rc, line = (repairfix.apply(issue, root=Path(__file__).resolve().parents[1], trace=trace)
                    if verb == "apply" else
                    repairfix.drop(issue, ns.proof, trace=trace,
                                   say=lambda text: repair._comment(issue, text, run)))  # noqa: SLF001
    elif ns.board_retire:
        return actuate.retire_branch(ns.board_retire, run=run, now=now)
    elif ns.board_verdict:
        number, verdict = ns.board_verdict
        if not number.isdigit():
            return _usage("--board-verdict 的第一個值是缺陷群 Issue 編號")
        try:
            state = board.load(run)
            if state is None:
                raise ReadError("看板不存在")
            rc, line = actuate.set_verdict(
                int(number), verdict, ns.proof, run=run,
                members=board.defect_groups(state.items).get(number, []))
        except ReadError as exc:
            rc, line = 3, f"CI_VERDICT=failed reason=看板讀不到：{' '.join(str(exc).split())}"
    elif ns.group_status is not None:
        rc, line = local.group_status(ns.group_status, run=run, now=now)
    elif ns.board_rate:
        rc, line = local.rate_line(run, now)
        if rc != 3:
            print(_pre_push_line(board.load(run), now))
    elif ns.recompute:
        return tick.tick(run=run, now=now, dry_run=True, budget=0)
    else:
        if ns.board_refresh:
            _refresh_board(lambda s: print(s, flush=True), ns.force)
            now = datetime.now().astimezone()
        rc, line = local.board_line(run, now)
    print(line)
    return rc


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
    ap.add_argument("--board-tick", action="store_true", help="看板一趟（雲端守護用）")
    ap.add_argument("--board", action="store_true", help="印 CI_BOARD= 一行")
    ap.add_argument("--board-refresh", action="store_true",
                    help="看板沒跟上才派守護一趟（至多等 5 分），再印 CI_BOARD=")
    ap.add_argument("--force", action="store_true",
                    help="（--board-refresh）看板自認沒落後也補一趟")
    ap.add_argument("--recompute", action="store_true", help="（--board）自 GitHub 重算，不寫")
    ap.add_argument("--board-rate", action="store_true", help="14 天非綠率與分母")
    ap.add_argument("--board-check", action="store_true", help="本機獨立對帳")
    ap.add_argument("--red-gate", default="", choices=("merge", "push", "stop", "cloud"),
                    help="非綠守衛：每筆非綠都要有附證據的理由，否則 rc 1；判不出 rc 3")
    ap.add_argument("--tip", default="", metavar="SHA", help="（--red-gate）候選提交，認 CI-Fix")
    ap.add_argument("--base", default="", metavar="SHA",
                    help="（--red-gate）`CI-Fix` 從哪裡之後找起（預設 origin/main）")
    ap.add_argument("--tree", default="", metavar="DIR",
                    help="（--red-gate）候選提交所在的樹（預設目前目錄；GitHub 仍問目前目錄的）")
    ap.add_argument("--claim-only", action="store_true",
                    help="（--red-gate merge）合入開頭用：先不要求紅掉的 job 已在候選上轉綠")
    ap.add_argument("--board-retire", default="", metavar="BRANCH", help="暫存分支收尾")
    ap.add_argument("--group-status", type=int, default=None, metavar="ISSUE")
    ap.add_argument("--board-verdict", nargs=2, default=None, metavar=("ISSUE", "VERDICT"))
    ap.add_argument("--board-fix", nargs=2, default=None, metavar=("ISSUE", "apply|drop"))
    ap.add_argument("--proof", default="",
                    help="（--board-verdict rooted）<修復提交> [run=…] [test=…] "
                         "[job=舊 => 新]… [step=…]…；bypassed／open 寫說明；"
                         "（--board-fix drop）退回原因")
    ap.add_argument("--budget", type=int, default=600, help="（--board-tick）API 呼叫上限")
    ap.add_argument("--dry-run", action="store_true",
                    help="（--board-tick）只列會做的事，不寫入")
    ns = ap.parse_args(argv)
    if (rc := _board(ns)) is not None:
        return rc
    if ns.dry_run:
        return _usage("--dry-run 只能與 --board-tick 併用")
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
        expect=ns.expect, **common), emit=emit, on_red=_refresh_board)


if __name__ == "__main__":
    sys.exit(main())
