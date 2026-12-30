# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族：RV-WP74（`run --pending` 平行補跑）。沙盒 repo 副本（含真 `tools/`）裡真下指令，
案例是只存在於副本的替身；帳本、對照表、痕跡目錄與排程鎖檔都在沙盒，不碰真的那一份。"""

from __future__ import annotations

import json
import re

from ..sandbox import _git
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, run
from .wp_e2e_cov import _clone, _env, _table, _tail

_DUE = ("RV-T-p1", "RV-T-p2", "RV-T-solo")
_STUB = '''"""替身案例（只存在於沙盒副本）：p1／p2 要同時拿到排程鎖、看到對方才會過；solo 第一次失敗、單獨跑才會過。"""
import time

from ..sandbox import REPO
from . import case
from .prd_px_lib import ev

MEET = REPO / "traces" / "meet"


def _meet(ctx, me, other):
    MEET.mkdir(parents=True, exist_ok=True)
    (MEET / me).write_text("1", encoding="utf-8")
    end = time.monotonic() + 120
    while not (MEET / other).is_file():
        ctx.check(time.monotonic() < end, f"等不到 {other}：兩案沒有同時跑")
        time.sleep(0.2)
    time.sleep(2)
    (MEET / me).rename(MEET / f"{me}.done")
    ev(ctx, "met", other)


@case("RV-T-p1", "rvtp", sched=True)
def p1(ctx):
    (MEET / "p2").is_file() or _meet(ctx, "p1", "p2")
    ev(ctx, "met", "p2")


@case("RV-T-p2", "rvtp", sched=True)
def p2(ctx):
    _meet(ctx, "p2", "p1")


@case("RV-T-solo", "rvtp")
def solo(ctx):
    flag = MEET.parent / "solo.first"
    again = flag.is_file()
    flag.parent.mkdir(exist_ok=True)
    flag.write_text("1", encoding="utf-8")
    ctx.check(again, "第一次故意失敗（模擬被同批的別人干擾）")
    ctx.check(not [p for p in ("p1", "p2") if (MEET / p).is_file()], "單獨重跑時旁邊還有人在跑")
    ev(ctx, "met", "alone")


for f in (p1, p2, solo):
    f.ASSERTS, f.CARRIER = ("met",), "R"
'''


def _rows(sb) -> list[list[str]]:
    p = sb.root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    return [[c.strip() for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))] for ln in text.splitlines() if ln.startswith("| 20")]


@case("RV-WP74", "workprogress", refs=("E2E-WP-74", "REQ-WP-126", "REQ-WP-127"))
def rv_wp74(ctx: CaseContext) -> None:
    """沙盒副本真下 `realverify run --pending`：①`--dry-run` 只列三個該跑的、長案不列、帳本不動；②兩個用排程鎖的案例真的同時跑
    （`--sched-slots 2`，各自要看到對方才會過）、第一次失敗的那案單獨重跑通過 ⇒ `interfered=1`、rc 0，四列帳封印都吻合、對照表該條 PASS；
    ③再下一次 ⇒ 沒有要跑的、rc 0、帳本不增。"""
    from lib import rv_coverage_ledger  # noqa: PLC0415

    sb = ctx.sandbox(probe_hooks=False)
    _clone(sb, population=[{"id": "X1", "prd": "§X1", "class": "normal", "e2e": list(_DUE), "why": "w"},
                           {"id": "X2", "prd": "§X2", "class": "normal", "e2e": ["RV-T-b"], "why": "長案不在一般補跑範圍"}])
    sb.write_file("tools/lib/realverify/cases/rvt_pending.py", _STUB)
    sb.write_file("docs/06_quality/RealVerify_Protocol/cases.json", json.dumps({"cases": {i: {"family": "rvtp", "refs": []} for i in (*_DUE, "RV-T-b")}}))
    # 時效判定要有提交歷史；先提交、後通過，證據才算新鮮
    _git(["add", "-f", "tools/lib/realverify/cases/rvt_pending.py"], sb.root)
    _git(["-c", "user.name=rv", "-c", "user.email=rv@example.invalid", "commit", "-qm", "stub"], sb.root)
    tmp = sb.root / "tmp"
    tmp.mkdir(exist_ok=True)
    # 痕跡目錄與暫存根都指到沙盒：log 不寫進真家目錄，排程鎖檔也不和真案例搶名額
    env = {**_env(), "AUTOSDD_TRACE_DIR": str(sb.root / "traces"), "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp)}

    def pending(*args: str, timeout: int = 600):
        return run([PY, str(sb.root / "tools" / "realverify.py"), "run", "--pending", *args], cwd=sb.root, env=env, timeout=timeout)

    dry = pending("--dry-run")
    listed = [ln.split()[0] for ln in dry.stdout.splitlines() if ln.startswith("RV-T-")]
    ctx.check(dry.returncode == 0 and sorted(listed) == sorted(_DUE) and not _rows(sb), f"--dry-run 應只列 {_DUE} 且不動帳本：rc={dry.returncode} {listed} {_tail(dry)}")
    ev(ctx, "dry_run_lists_due_only", f"列出 {listed}、長案 RV-T-b 不列、帳本 0 列")

    first = pending("--workers", "3", "--sched-slots", "2")
    last = _tail(first)
    ctx.check(first.returncode == 0 and re.match(r"PENDING_VERDICT=ok n=3 pass=3 fail=0 env=0 interfered=1 ", last) is not None, f"補跑判決不符：rc={first.returncode} {last}\n{first.stdout[-800:]}")
    rows = _rows(sb)
    ran = sorted((r[1], r[2]) for r in rows)
    want = sorted([("RV-T-p1", "pass"), ("RV-T-p2", "pass"), ("RV-T-solo", "fail"), ("RV-T-solo", "pass")])
    ctx.check(ran == want, f"帳列不符：{ran}")
    ctx.check(all(r[8] == rv_coverage_ledger.seal_of(r) for r in rows), "有帳列的封印不符（同時寫入互相蓋掉）")
    ev(ctx, "ran_together_and_solo_rerun", f"{last[:120]}；p1／p2 各自看到對方、四列帳封印吻合")
    table = _table(sb)
    x1, x2 = (next(ln for ln in table.splitlines() if ln.startswith(f"| {x} ")) for x in ("X1", "X2"))
    ctx.check(x1.rstrip().endswith("| PASS |") and "未PASS" in x2, f"對照表不符：{x1}｜{x2}")

    again = pending()
    ctx.check(again.returncode == 0 and "PENDING_VERDICT=ok n=0 " in again.stdout and len(_rows(sb)) == 4, f"都有效時應沒有要跑的：rc={again.returncode} {_tail(again)}")
    ev(ctx, "second_run_nothing_left", _tail(again)[:120])


rv_wp74.CARRIER = "R"
rv_wp74.ASSERTS = ("dry_run_lists_due_only", "ran_together_and_solo_rerun", "second_run_nothing_left")
