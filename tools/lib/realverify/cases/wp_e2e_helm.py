# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免（同 wp_e2e_drive）。
"""workprogress 家族（期 B helm；REQ-WP-60／66）：舵手前置檢查與翻預設資格的真 CLI 案例。
RV-WP31／32／33／34 需真引擎與 MiniMax 花費（REQ-WP-112 護欄），屬包 ζ，本檔不含。"""

from __future__ import annotations

import os
import re

from ..coverage_ledger import load_rows
from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, run
from .wp_oir import seed_docs

_CLI = str(REPO / "tools" / "openitems.py")
_KEY_PATTERN = re.compile(r"(sk-[A-Za-z0-9_\-]{12,}|eyJ[A-Za-z0-9_\-]{20,})")
_SENTINEL_KEY = "rv-sentinel-not-a-real-key-7f3a91c2d4e6"  # 假值；只用來抓「輸出印出金鑰值」
_PG_ITEMS = ("alembic_head", "autoclaude_pg_healthy")


def _openitems(*args: str, timeout: int = 180):
    return run([PY, _CLI, *args], cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=timeout)


def _helm_check(root, env: dict):
    return run([PY, _CLI, "--root", str(root), "helm-check"], cwd=REPO, env=env, timeout=180)


def _missing_names(stderr: str) -> set[str]:
    return set(re.findall(r"helm-check 缺件：(\S+)", stderr))


@case("RV-WP30", "workprogress", refs=("E2E-WP-30", "REQ-WP-60", "REQ-WP-61"))
def rv_wp30(ctx: CaseContext) -> None:
    """真根層 `.venv` 跑 `openitems helm-check`，三臂：
    （a）出廠設定（沙盒根只放版控的 `AutoClaude/config.yaml`，引擎仍是本 repo 那份）＋哨兵金鑰值 ⇒ rc 0、storage.mode＝yaml_only、
    alembic／容器只印資訊列、哨兵值 0 命中；（b）同根拿掉金鑰 ⇒ rc 2 且缺件點名鍵名（擋「永遠 ok」）；
    （c）真根（宿主可用 `config.local.yaml` 覆寫 storage.mode）⇒ rc 與缺件清單一致，PG 兩項只在 storage.mode≠yaml_only 時可列缺件。"""
    sb = ctx.sandbox(probe_hooks=False)
    seed_docs(sb)
    sb.write_file("AutoClaude/config.yaml", (REPO / "AutoClaude" / "config.yaml").read_text(encoding="utf-8"))
    base = {**os.environ, "PYTHONUTF8": "1"}
    base.pop("MINIMAX_API_KEY", None)

    p = _helm_check(sb.root, {**base, "MINIMAX_API_KEY": _SENTINEL_KEY})
    out = p.stdout + p.stderr
    ctx.check(p.returncode == 0, f"出廠設定 helm-check rc={p.returncode}：{out[-400:]}")
    ctx.check("OPENITEMS_HELM_CHECK=ok missing=-" in out, f"缺 ok 判決行：{out[-300:]}")
    ctx.check("engine import origin:" in out, f"缺 import origin 資訊列：{out[-300:]}")
    ctx.check("MINIMAX_API_KEY: present" in out, "缺鍵名存在資訊列")
    ctx.check("storage.mode: yaml_only" in out, f"出廠 storage.mode 應為 yaml_only：{out[-300:]}")
    for name in _PG_ITEMS:
        ctx.check(re.search(rf"helm-check {name}: (ok|not_ok)（資訊", out) is not None, f"{name} 應以資訊列印出：{out[-300:]}")
    ctx.check(_SENTINEL_KEY not in out and not _KEY_PATTERN.search(out), "輸出含金鑰值")
    ev(ctx, "helm_check_ok", "出廠設定 rc 0；import origin、鍵名 present、yaml_only、alembic／容器資訊列俱在、哨兵金鑰值 0 命中")

    p = _helm_check(sb.root, base)
    ctx.check(p.returncode == 2 and _missing_names(p.stderr) == {"MINIMAX_API_KEY"},
              f"無金鑰應 rc 2 且只缺鍵名：rc={p.returncode} {p.stderr[-300:]}")
    ev(ctx, "missing_key_refused", "拿掉金鑰 ⇒ rc 2、缺件僅 MINIMAX_API_KEY")

    p = _openitems("helm-check")
    out = p.stdout + p.stderr
    missing = _missing_names(p.stderr)
    if "MINIMAX_API_KEY" in missing:
        raise EnvMissing("宿主無 MINIMAX_API_KEY 鍵（helm-check 正確回缺件）")
    mode = re.search(r"storage\.mode: (\S+)", p.stdout)
    ctx.check(mode is not None, f"缺 storage.mode 資訊列：{out[-300:]}")
    ctx.check(p.returncode == (2 if missing else 0), f"rc 與缺件清單不一致：rc={p.returncode} 缺件={sorted(missing)}")
    allowed = set() if mode[1] == "yaml_only" else set(_PG_ITEMS)
    ctx.check(missing <= allowed, f"storage.mode={mode[1]} 不該有缺件 {sorted(missing - allowed)}：{out[-300:]}")
    ctx.check(not _KEY_PATTERN.search(out), "輸出疑似含金鑰值")
    ev(ctx, "host_consistent", f"真根 storage.mode={mode[1]} rc={p.returncode} 缺件={sorted(missing) or '-'}")


def _expected_eligibility() -> tuple[bool, list[str], bool]:
    """不經產品 `helm.eligibility`、自己從結果帳重算 D-10：回（資格, 尾端三筆真跑 pass 的時間, DRY_RUN 是否已過）。"""
    rows = sorted((r for r in load_rows(REPO) if r.trusted), key=lambda r: r.ts)
    real = [r for r in rows if "RV-WP32" in (r.executed or {r.selection})]
    fails = [i for i, r in enumerate(real) if r.result != "pass"]
    streak = real[fails[-1] + 1 if fails else 0:]
    dry = [r for r in rows if r.result == "pass" and "RV-WP31" in (r.executed or {r.selection})]
    ok = len(streak) >= 3 and bool(dry) and dry[0].ts <= streak[-3].ts
    return ok, [r.ts_text for r in streak[-3:]], bool(dry)


@case("RV-WP36", "workprogress", refs=("E2E-WP-36", "REQ-WP-66"))
def rv_wp36(ctx: CaseContext) -> None:
    """真帳本跑 `openitems helm-status`：判決行與並列帳列須等於本案例自行重算的結果（產品算錯即紅），且資格＝yes、並列三筆
    真跑帳列（翻預設 commit 引用）。資格不足（B3 尚未累積三次真跑）⇒ FAIL，如實反映，不放寬。"""
    want_ok, want_rows, want_dry = _expected_eligibility()
    p = _openitems("helm-status")
    out = p.stdout
    ctx.check(p.returncode == 0, f"helm-status rc={p.returncode}：{p.stderr[-300:]}")
    m = re.search(r"OPENITEMS_HELM_STATUS=eligible=(yes|no) dry_run=(ok|none) streak=(\d+)/3", out)
    ctx.check(m is not None, f"缺判決行：{out[-300:]}")
    rows = re.findall(r"^helm-status row (\S+) RV-WP32 pass$", out, re.M)
    got = (m[1] == "yes", rows, m[2] == "ok", int(m[3]))
    want = (want_ok, want_rows, want_dry, len(want_rows))
    ctx.check(got == want, f"helm-status 與結果帳重算不一致：CLI={got} 重算={want}")
    ctx.check(want_ok, f"翻預設資格未達：dry_run={want_dry} 尾端連續真跑 pass={len(want_rows)}/3")
    ev(ctx, "helm_eligible", f"eligible=yes 並列 {len(rows)} 筆帳列（與結果帳重算一致）：{' | '.join(rows)}")


rv_wp30.CARRIER, rv_wp30.ASSERTS = "S", ("helm_check_ok", "missing_key_refused", "host_consistent")
rv_wp36.CARRIER, rv_wp36.ASSERTS = "S", ("helm_eligible",)
