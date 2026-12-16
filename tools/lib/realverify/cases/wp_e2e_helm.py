# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免（同 wp_e2e_drive）。
"""workprogress 家族（期 B helm；REQ-WP-60／66）：舵手前置檢查與翻預設資格的真 CLI 案例。
RV-WP31／32／33／34 需真引擎與 MiniMax 花費（REQ-WP-112 護欄），屬包 ζ，本檔不含。"""

from __future__ import annotations

import os
import re

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, run

_CLI = str(REPO / "tools" / "openitems.py")
_KEY_PATTERN = re.compile(r"(sk-[A-Za-z0-9_\-]{12,}|eyJ[A-Za-z0-9_\-]{20,})")


def _openitems(*args: str, timeout: int = 180):
    return run([PY, _CLI, *args], cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=timeout)


@case("RV-WP30", "workprogress", refs=("E2E-WP-30", "REQ-WP-60", "REQ-WP-61"))
def rv_wp30(ctx: CaseContext) -> None:
    """真根層 `.venv` 跑 `openitems helm-check`（出廠 yaml_only）：rc 0、含 import origin 與鍵名存在、
    alembic／容器只印資訊列、輸出不含金鑰值。金鑰鍵不存在 ⇒ 屬宿主缺件（ENV），不判程式錯。"""
    p = _openitems("helm-check")
    out = p.stdout + p.stderr
    if p.returncode == 2 and "MINIMAX_API_KEY" in p.stderr:
        raise EnvMissing("宿主無 MINIMAX_API_KEY 鍵（helm-check 正確回 rc 2）")
    ctx.check(p.returncode == 0, f"helm-check rc={p.returncode}：{out[-400:]}")
    ctx.check("engine import origin:" in out, f"缺 import origin 資訊列：{out[-300:]}")
    ctx.check("MINIMAX_API_KEY: present" in out, "缺鍵名存在資訊列")
    ctx.check("alembic_head:" in out and "autoclaude_pg_healthy:" in out, "alembic／容器應以資訊列印出")
    ctx.check(not _KEY_PATTERN.search(out), "輸出疑似含金鑰值")
    ev(ctx, "helm_check_ok", "helm-check rc 0；import origin、鍵名 present、alembic／容器資訊列俱在、金鑰值 0 命中")


@case("RV-WP36", "workprogress", refs=("E2E-WP-36", "REQ-WP-66"))
def rv_wp36(ctx: CaseContext) -> None:
    """真帳本跑 `openitems helm-status`：判準是印出資格＝是並列三筆真跑帳列（翻預設 commit 引用）。
    資格不足（B3 尚未累積三次真跑）⇒ FAIL，如實反映，不放寬。"""
    p = _openitems("helm-status")
    out = p.stdout
    ctx.check(p.returncode == 0, f"helm-status rc={p.returncode}：{p.stderr[-300:]}")
    m = re.search(r"OPENITEMS_HELM_STATUS=eligible=(yes|no)", out)
    ctx.check(m is not None, f"缺判決行：{out[-300:]}")
    ctx.check(m[1] == "yes", f"翻預設資格未達：{out.strip().splitlines()[-1]}")
    rows = [ln for ln in out.splitlines() if ln.startswith("helm-status row ")]
    ctx.check(len(rows) == 3, f"應並列三筆真跑帳列，實 {len(rows)}")
    ev(ctx, "helm_eligible", f"eligible=yes 並列 {len(rows)} 筆帳列：{' | '.join(rows)}")


rv_wp30.CARRIER, rv_wp30.ASSERTS = "S", ("helm_check_ok",)
rv_wp36.CARRIER, rv_wp36.ASSERTS = "S", ("helm_eligible",)
