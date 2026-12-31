"""realverify 命令列入口（薄殼：只組 argparse 與分派，判準全在 `lib/realverify/`）。

用法：
  python tools/realverify.py list
  python tools/realverify.py catalog              案例中繼資料 JSON（唯讀；openitems 的資料來源）
  python tools/realverify.py sweep [--dry-run]    重放租約帳＋發現式掃描，撤孤兒（末行 SWEEP_VERDICT，rc 0）
  python tools/realverify.py sweep --legacy [--apply]   DES §9 既有外洩物：只列／加 --apply 才刪
  python tools/realverify.py sweep --abandon <run_id> --why "<至少 8 字>"   人工出口：只把帳記 abandoned
  python tools/realverify.py snapshot --out <檔> | --diff <前> <後> [--tokens <檔>]   唯讀、rc 0
  python tools/realverify.py run --case RV-L1 | --family hooks | --all [--long]
  python tools/realverify.py run --pending [--workers N] [--sched-slots N] [--quota-slots N] [--dry-run]
  python tools/realverify.py run --all --workers N    同一份名單改成平行跑
  python tools/realverify.py coverage [--write | --check | --require-pass]   PRD 全功能 E2E 對照表（rc 0／1）
末行 `REALVERIFY_VERDICT=pass|fail [reason=orphans|leak] n=… fail=[…]`；rc
0＝全過、1＝有失敗、2＝環境缺件或孤兒拒跑（如找不到 claude，不算綠）、3＝用法錯誤。
`run --all` 不含 `sideeffect`／`sideeffect_selftest` 家族（只能 `--family`／`--case` 指名）。
CI 沒有 Claude 認證，本載具不進 CI（本機／nightly
跑）。設計＝docs/06_quality/CrossPlatform_R215_PendingVerification_Closure.md §4；副作用隔離＝
docs/02_architecture/RealVerify_SideEffect_Isolation_Design.md。
"""  # noqa: E501

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _stdio_utf8  # noqa: F401  # stdout／stderr 強制 UTF-8 的唯一實作
from lib.realverify import cli, coverage, pending, runner
from lib.realverify.driver import EnvMissing, find_claude
from lib.sessionctl import no_main_window


def _main_window_alive(sid: str) -> bool:
    """組合層把「主視窗活著」的唯一判準注入 runner（lib 套件之間不互相 import）。"""
    return no_main_window.window_state(sid) == no_main_window.ALIVE


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="realverify", description="真機自驗載具")
    sub = ap.add_subparsers(dest="verb", required=True)
    sub.add_parser("list", help="列出案例（ready／long／planned）")
    ct = sub.add_parser("catalog", help="案例中繼資料 JSON（唯讀）")
    ct.add_argument("--derived", action="store_true", help="另帶推導的 derived_sources")
    sw = sub.add_parser("sweep", help="重放租約帳＋發現式掃描，撤孤兒（沙盒根／排程／行程／逐字稿目錄）")  # noqa: E501
    sw.add_argument("--dry-run", action="store_true", help="只列出會處置什麼，不動")
    sw.add_argument("--legacy", action="store_true", help="列出 DES §9 既有外洩物（X1～X5、X7）")
    sw.add_argument("--apply", action="store_true", help="與 --legacy 併用才真的刪")
    sw.add_argument("--abandon", metavar="RUN_ID", help="人工出口：把該帳未完成列記 abandoned（不砍不刪）")  # noqa: E501
    sw.add_argument("--why", help="--abandon 的理由（至少 8 字）")
    sn = sub.add_parser("snapshot", help="真環境副作用快照（唯讀）")
    sn.add_argument("--out", help="寫快照到這個檔")
    sn.add_argument("--diff", nargs=2, metavar=("BEFORE", "AFTER"), help="比對兩份快照")
    sn.add_argument("--tokens", help="--diff 用：每行一個字樣的檔；給了只列含字樣的項")
    cv = sub.add_parser("coverage", help="PRD 全功能 E2E 對照表（產生／檢查／結案判準）")
    cv.add_argument("--write", action="store_true", help="產出 docs/06_quality/PRD_E2E_Coverage_Table.md")  # noqa: E501
    cv.add_argument("--check", action="store_true", help="母體／cases.json／TCS／對照表一致，rc 0／1")  # noqa: E501
    cv.add_argument("--require-pass", action="store_true", help="R217 結案判準：全部 normal 條目 PASS，rc 0／1")  # noqa: E501
    cv.add_argument("--local-quick", action="store_true", help="rc 0＝表是未提交的程式產物原樣（autopilot 用）")  # noqa: E501
    cv.add_argument("--resync-local", action="store_true", help="表落後本機帳本時重產快速版（autopilot 用）")  # noqa: E501
    cv.add_argument("--root", type=Path, help="改判這棵樹（預設本 repo）")
    rp = sub.add_parser("run", help="跑案例")
    g = rp.add_mutually_exclusive_group(required=True)
    g.add_argument("--case")
    g.add_argument("--family")
    g.add_argument("--all", action="store_true")
    g.add_argument("--pending", action="store_true", help="平行補跑待驗案例，失敗的單獨重跑")
    rp.add_argument("--long", action="store_true", help="含長等案例")
    rp.add_argument("--workers", type=int, default=None, help="同時幾案；--all 給了它就平行跑")
    rp.add_argument("--sched-slots", type=int, default=None, help="同時用真排程的案例上限")
    rp.add_argument("--quota-slots", type=int, default=None, help="同時燒額度的案例上限")
    rp.add_argument("--dry-run", action="store_true", help="只列會跑哪些，不實跑")
    a = ap.parse_args(argv)
    if a.verb == "list":
        print(runner.list_cases())
        return 0
    if a.verb == "catalog":
        return cli.catalog_cmd(derived=a.derived)
    if a.verb == "coverage":
        return coverage.main(write_=a.write, check=a.check, require_pass=a.require_pass,
                             local_quick=a.local_quick, resync=a.resync_local,
                             **({"root": a.root} if a.root else {}))
    if a.verb == "sweep":
        return cli.sweep(dry_run=a.dry_run, legacy=a.legacy, apply=a.apply, abandon=a.abandon, why=a.why)  # noqa: E501
    if a.verb == "snapshot":
        return cli.snapshot_cmd(out=a.out, diff=a.diff, tokens=a.tokens)
    limits = {"workers": a.workers, "sched": a.sched_slots, "quota": a.quota_slots}
    limited = any(v is not None for v in limits.values())
    if (a.case or a.family) and (a.dry_run or limited):  # 不支援就擋下，不能默默變成真跑
        print("✗ --dry-run 與名額上限只用在 --pending／--all")
        return 3
    if a.dry_run:
        return pending.main(**limits, long=a.long, every=a.all, dry_run=True)
    parallel = a.pending or limited
    try:
        find_claude()
    except EnvMissing as e:
        print(f"[ENV] {e}")
        print("REALVERIFY_VERDICT=fail n=0 fail=['env-missing:claude']")
        return 2
    if parallel:
        return pending.main(**limits, long=a.long, every=a.all)
    return runner.main_run(a.case, a.family, a.all, a.long, main_alive=_main_window_alive)


if __name__ == "__main__":
    sys.exit(main())
