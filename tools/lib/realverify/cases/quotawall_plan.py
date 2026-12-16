"""quotawall 家族（TCS-QuotaWall-20261120 §4／§9.6）：額度牆計畫判準的真 CLI 案例。

RV-QW01＝E2E-QW-01：沙盒合成逐字稿（上下文 c 在 MIN_CTX 與 23 萬之間）＋ T5 端點替身依序 8 組讀數，
每組真跑 `python tools/sessionctl.py quotawall --sid <沙盒 sid>` 與 `status`（純 CLI、零 token、無排程）。
期望照 TCS §4 原文（不為現況放寬）；產品與期望不符＝如實 FAIL。
"""
# ruff: noqa: E501
from __future__ import annotations

import re
import shutil
import subprocess
import sys

from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .prd_px_lib import ORG_HEADERS, ev, t5, t5_sandbox_env, usage_payload
from .sideeffect_lib import synth_transcript

SESSIONCTL = REPO / "tools" / "sessionctl.py"
LOW_MIN_CTX = {"AUTOSDD_KEEPWARM_MIN_CTX_TOKENS": "1000"}
CTX_TOKENS = 150_000  # 介於 MIN_CTX 與 23 萬之間（ping_pp＝0.5）
PLAN_RE = re.compile(r"^QUOTAWALL_PLAN=(.*)$", re.M)


def parse_plan(text: str) -> dict[str, str]:
    """取末一個 `QUOTAWALL_PLAN=` 行的 `鍵=值`；`stage=none reason=…` 也走同一解析。找不到 ⇒ 空 dict。"""
    hits = PLAN_RE.findall(text)
    if not hits:
        return {}
    return dict(p.split("=", 1) for p in hits[-1].split() if "=" in p)


def run_cli(sb: Sandbox, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SESSIONCTL), *args], cwd=str(sb.root), env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL, check=False)


def _group_cases() -> list[dict]:
    """TCS E2E-QW-01 的 8 組：替身讀數、額外環境、期望的 plan 欄位（逐字照 §4 表）。"""
    return [
        {"name": "five_hour 80% reset+150", "axes": {"five_hour": (80, 150)}, "env": {}, "want": {"stage": "free"}},
        {"name": "five_hour 88% reset+150", "axes": {"five_hour": (88, 150)}, "env": {},
         "want": {"stage": "nodispatch", "R": "12.0", "L": "12.50"}},
        {"name": "five_hour 93% reset+150", "axes": {"five_hour": (93, 150)}, "env": {},
         "want": {"stage": "close", "k": "3", "R": "7.0", "V": "7.50"}},
        {"name": "five_hour 94% reset+40 c<MIN_CTX", "axes": {"five_hour": (94, 40)},
         "env": {"AUTOSDD_KEEPWARM_MIN_CTX_TOKENS": "1000000"},
         "want": {"stage": "close", "k": "0", "V": "6.00", "R": "6.0"}},
        # 「單獨」＝只有週軸高、短窗低（AT-QW-12：seven_day 99％＋five_hour 40％）；短窗缺席是 `none`（REQ-QW-01）。
        {"name": "seven_day 99% 單獨（five_hour 40%）", "axes": {"seven_day": (99, 3000), "five_hour": (40, 150)},
         "env": {}, "want": {"stage": "free"}},
        {"name": "seven_day_opus 99% 單獨（five_hour 40%）",
         "axes": {"seven_day_opus": (99, 3000), "five_hour": (40, 150)}, "env": {},
         "want": {"stage": "free"}},
        {"name": "端點 500", "axes": None, "env": {}, "want": {"stage": "none"}},
        {"name": "five_hour 88% 三鍵使 V>=15",
         "axes": {"five_hour": (88, 150)},
         "env": {"AUTOSDD_QUOTAWALL_PP_PER_KUNIT": "1.0", "AUTOSDD_QUOTAWALL_BURN_PP_PER_MIN": "3.0",
                 "AUTOSDD_QUOTAWALL_AGENT_EST_PP": "5.0"},
         "want": {"stage": None, "invariant": "broken"}},
    ]


def group_mismatches(i: int, g: dict, q: subprocess.CompletedProcess, status_rc: int, plan: dict) -> list[str]:
    """單組讀數與 TCS 期望的差異清單（空＝全符）：rc、QUOTAWALL_PLAN 欄位、calibrated=、invariant stderr 一行。"""
    tag = f"第{i}組 {g['name']}"
    out: list[str] = []
    if q.returncode != 0 or status_rc != 0:
        out.append(f"{tag}：rc quotawall={q.returncode} status={status_rc}（期望皆 0）")
    if not plan:
        return [*out, f"{tag}：沒有 QUOTAWALL_PLAN= 行：{q.stdout[-300:]!r}"]
    for key, want in g["want"].items():
        if want is not None and plan.get(key) != want:
            out.append(f"{tag}：{key} 期望 {want!r}、實得 {plan.get(key)!r}（{plan}）")
    if plan.get("stage") != "none" and "calibrated" not in plan:
        out.append(f"{tag}：缺 calibrated= 欄")
    if g["want"].get("invariant"):
        warn = [ln for ln in q.stderr.splitlines() if "invariant=broken" in ln]
        if plan.get("invariant") != "broken" or len(warn) != 1:
            out.append(f"{tag}：invariant=broken 須配 stderr 恰一行：{plan.get('invariant')} stderr={q.stderr[-300:]!r}")
    return out


@case("RV-QW01", "quotawall", refs=("E2E-QW-01",))
def rv_qw01(ctx: CaseContext) -> None:
    """E2E-QW-01：`sessionctl quotawall` 判準 8 組讀數（free／nodispatch／close k=3／close k=0 V=6 等號邊界／
    seven_day 單獨 free／seven_day_opus 單獨 free／端點 500 none／invariant=broken＋stderr 一行）；
    每行含 `calibrated=`、全部 rc 0。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr_path = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    state: dict = {"axes": None}
    bad: list[str] = []

    def responder(n: int, req: dict):
        if state["axes"] is None:
            return 500, {}, None
        return 200, dict(ORG_HEADERS), usage_payload(**state["axes"])

    with t5(sb, responder) as stub:
        for i, g in enumerate(_group_cases(), 1):
            state["axes"] = g["axes"]
            shutil.rmtree(sb.root / "qcache", ignore_errors=True)  # 每組讀數須現取（TTL 內不重打）
            env = t5_sandbox_env(sb, stub, **{**LOW_MIN_CTX, **g["env"]})
            q = run_cli(sb, env, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr_path.parent))
            s = run_cli(sb, env, "status")
            plan = parse_plan(q.stdout)
            ctx.evidence(f"group{i}_raw {g['name']} rc={q.returncode}/{s.returncode} {PLAN_RE.findall(q.stdout)[-1:]}")
            miss = group_mismatches(i, g, q, s.returncode, plan)
            bad.extend(miss)
            ctx.evidence(f"group{i}_mismatch {miss}" if miss else f"group{i}_ok")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-01 期望不符：\n" + "\n".join(bad))
    for i, g in enumerate(_group_cases(), 1):
        ev(ctx, f"group{i}", g["name"])
