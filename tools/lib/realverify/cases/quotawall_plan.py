"""quotawall 家族（TCS-QuotaWall-20261120 §4／§9.6）：額度牆計畫判準的真 CLI 案例。

RV-QW01＝E2E-QW-01：沙盒合成逐字稿（上下文 c 在 MIN_CTX 與 23 萬之間）＋ T5 端點替身依序 8 組讀數，
每組真跑 `python tools/sessionctl.py quotawall --sid <沙盒 sid>` 與 `status`（純 CLI、零 token、無排程）。
期望照 TCS §4 原文（不為現況放寬）；產品與期望不符＝如實 FAIL。
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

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


# ═════════════════════════════════════════════════════════ 第二棒：E2E-QW-29（r7 陳舊讀數）、36′（--pace）、25（無人窗口）
def _cache_path(sb: Sandbox) -> Path:
    return sb.root / "qcache" / "autosdd_quota.json"


def age_cache_reading(ctx: CaseContext, sb: Sandbox, minutes: float, tag: str) -> float:
    """TCS §4 共通例外（r7）：只把快取中該讀數的量測時戳改早、讀數值不改；前後位元組記入證據檔。回改後的 epoch。"""
    path = _cache_path(sb)
    before = path.read_bytes()
    body = json.loads(before.decode("utf-8"))
    when = datetime.now().astimezone() - timedelta(minutes=minutes)
    body["measured_at"] = when.isoformat(timespec="seconds")
    path.write_text(json.dumps(body), encoding="utf-8")
    ctx.evidence(f"{tag}_cache_before bytes={len(before)} {before.decode('utf-8')[:400]}")
    ctx.evidence(f"{tag}_cache_after measured_at={body['measured_at']} bytes={path.stat().st_size}（只改 measured_at）")
    # 補量名額戳記（`claim_refresh_slot`，每 TTL 一次；住快取家）：時間若真的過了 15 分，它早已換屆——一併把 mtime 推到同一時刻，
    # 否則名額仍被前一次暖快取佔住、產品等不到贏家而判 unmeasured（案例自有的時間操作，記入證據檔）。
    for stamp in sorted(p for p in path.parent.iterdir() if p.is_file() and p != path):
        old_m = stamp.stat().st_mtime
        os.utime(stamp, (old_m - minutes * 60, old_m - minutes * 60))
        ctx.evidence(f"{tag}_slot_stamp {stamp.name} mtime 往前推 {minutes:g} 分")
    return when.timestamp()


def _quotawall_once(sb: Sandbox, env: dict, tr_path: Path) -> tuple[subprocess.CompletedProcess, dict]:
    q = run_cli(sb, env, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr_path.parent))
    return q, parse_plan(q.stdout)


def _stale_arm(ctx: CaseContext, sb: Sandbox, stub, state: dict, tr_path: Path, env: dict, *, minutes: float,
               after_axes, tag: str) -> tuple[subprocess.CompletedProcess, dict, int]:
    """(a)(b) 共用：替身 86％＋reset+150 ⇒ 真跑 quotawall 暖快取；改時戳；替身換成 `after_axes`；再真跑一次。回 (輸出, plan, 補量請求增量)。"""
    shutil.rmtree(sb.root / "qcache", ignore_errors=True)
    state["axes"] = {"five_hour": (86, 150)}
    q0, p0 = _quotawall_once(sb, env, tr_path)
    ctx.evidence(f"{tag}_warm rc={q0.returncode} {PLAN_RE.findall(q0.stdout)[-1:]} 請求數={stub.count()}")
    ctx.check(q0.returncode == 0 and _cache_path(sb).is_file(), f"{tag}：暖快取失敗 rc={q0.returncode} {q0.stderr[-200:]}")
    age_cache_reading(ctx, sb, minutes, tag)
    state["axes"] = after_axes
    n0 = stub.count()
    q1, p1 = _quotawall_once(sb, env, tr_path)
    ctx.evidence(f"{tag}_second rc={q1.returncode} {PLAN_RE.findall(q1.stdout)[-1:]} 補量請求增量={stub.count() - n0}")
    return q1, p1, stub.count() - n0


@case("RV-QW29", "quotawall", refs=("E2E-QW-29",))
def rv_qw29(ctx: CaseContext) -> None:
    """E2E-QW-29（r7，E10 ①重放；(c)(d) 在 quotawall_stale）：(a) 讀數量測時戳改 now−15 分、替身回 95％ ⇒ 第二次輸出 `stage=close`、`stale=no`、
    替身補量請求 +1；(b) 時戳 now−5 分、替身回 500 ⇒ `stage=nodispatch`、`stale=yes reading_age=` 300±5。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr_path = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    state: dict = {"axes": None}
    bad: list[str] = []

    def responder(n: int, req: dict):
        return (500, {}, None) if state["axes"] is None else (200, dict(ORG_HEADERS), usage_payload(**state["axes"]))

    with t5(sb, responder) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        _q, a, inc_a = _stale_arm(ctx, sb, stub, state, tr_path, env, minutes=15, after_axes={"five_hour": (95, 150)}, tag="a")
        for key, want in (("stage", "close"), ("stale", "no")):
            if a.get(key) != want:
                bad.append(f"(a) {key} 期望 {want!r}、實得 {a.get(key)!r}（{a}）")
        if inc_a != 1:
            bad.append(f"(a) 替身補量請求增量期望 1、實得 {inc_a}")
        _q, b, _inc = _stale_arm(ctx, sb, stub, state, tr_path, env, minutes=5, after_axes=None, tag="b")
        if b.get("stage") != "nodispatch":
            bad.append(f"(b) stage 期望 'nodispatch'、實得 {b.get('stage')!r}（{b}）")
        if b.get("stale") != "yes":
            bad.append(f"(b) stale 期望 'yes'、實得 {b.get('stale')!r}（{b}）")
        age = b.get("reading_age", "")
        try:
            if abs(float(age) - 300) > 5:
                bad.append(f"(b) reading_age 期望 300±5、實得 {age!r}")
        except ValueError:
            bad.append(f"(b) reading_age 不是數字：{age!r}")
    from .quotawall_stale import (  # noqa: PLC0415 — 兩檔互引（stale 用本檔的快取操作輔助），lazy 破環
        stale_c,
        stale_d,
    )

    bad += stale_c(ctx)
    bad += stale_d(ctx)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-29(a)～(d) 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw29_abcd", "(a) close/stale=no/補量+1；(b) nodispatch/stale=yes/age≈300；(c) ping 讀數 95/補量+1；(d) block／備援缺席／負控 block")


PACE_QCACHE_AXES = (("five_hour", 80, 38), ("seven_day", 58, 8233))


def pace_run(sb: Sandbox, *, quota: bool, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    """真跑 `session_resume_planner.py --pace`（沙盒快取＝10:00:02 讀數形；與 W11b2 單元同形）。"""
    real = datetime.now().astimezone()
    qdir = sb.root / "qcache"
    shutil.rmtree(qdir, ignore_errors=True)
    qdir.mkdir()
    if quota:
        axes = [{"kind": k, "pct": p, "via": "t", "resets_at": (real + timedelta(minutes=m)).isoformat(timespec="seconds")}
                for k, p, m in PACE_QCACHE_AXES]
        body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200,
                "measured_at": real.isoformat(timespec="seconds"), "axes": axes}
        (qdir / "autosdd_quota.json").write_text(json.dumps(body), encoding="utf-8")
    tr = sb.root / f"{sb.sid}.jsonl"
    tr.write_text(json.dumps({"type": "user", "sessionId": sb.sid, "timestamp": real.isoformat(),
                              "message": {"role": "user", "content": "hi"}}) + "\n", encoding="utf-8")
    tmp = sb.root / "tmp"
    tmp.mkdir(exist_ok=True)
    env = t5_sandbox_env(sb, None, creds=False, AUTOSDD_SESSION_SWITCH_MODE="auto", AUTOSDD_QUOTA_PACE_FLOOR_OFF="1",
                         **(extra_env or {}))
    return subprocess.run(  # noqa: S603
        [sys.executable, str(REPO / "tools" / "session_resume_planner.py"), "--pace", "--model", "sonnet",
         "--transcript", str(tr)], cwd=str(sb.root), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120, stdin=subprocess.DEVNULL, check=False)


@case("RV-QW36", "quotawall", refs=("E2E-QW-36", "E2E-QW-36p"))
def rv_qw36(ctx: CaseContext) -> None:
    """E2E-QW-36′（§9.2 改寫列）：沙盒快取＝10:00:02 讀數、真跑 planner `--pace`：判決區塊首行以 `QUOTA_VERDICT=` 起首、
    含 `短窗=converge five_hour 80%`、恰一行 `QUOTAWALL_PLAN=` 且不在首行；另一輪無快取＋UNATTENDED（量不到）無 QW 行、
    無 Traceback；兩輪 rc 0。"""
    sb = ctx.sandbox(probe_hooks=False)
    bad: list[str] = []
    r1 = pace_run(sb, quota=True)
    ctx.evidence(f"round1 rc={r1.returncode} 行數={len(r1.stdout.splitlines())} 首行={r1.stdout.splitlines()[:1]}")
    lines = r1.stdout.splitlines()
    first = next((i for i, ln in enumerate(lines) if ln.strip()), -1)
    if r1.returncode != 0:
        bad.append(f"第1輪 rc 期望 0、實得 {r1.returncode}：{r1.stderr[-300:]!r}")
    if first < 0 or not lines[first].startswith("QUOTA_VERDICT="):
        bad.append(f"第1輪判決區塊首行須以 QUOTA_VERDICT= 起首：{lines[first] if first >= 0 else None!r}")
    if "短窗=converge five_hour 80%" not in r1.stdout:
        bad.append("第1輪輸出缺 `短窗=converge five_hour 80%`")
    plan_idx = [i for i, ln in enumerate(lines) if ln.startswith("QUOTAWALL_PLAN=")]
    if len(plan_idx) != 1:
        bad.append(f"第1輪 QUOTAWALL_PLAN= 應恰一行、實得 {len(plan_idx)}")
    elif plan_idx[0] == first:
        bad.append("第1輪 QUOTAWALL_PLAN= 不得在判決區塊首行")
    r2 = pace_run(sb, quota=False, extra_env={"AUTOSDD_UNATTENDED": "1"})
    ctx.evidence(f"round2 rc={r2.returncode} QW行={'QUOTAWALL_PLAN=' in r2.stdout} Traceback={'Traceback' in r2.stderr}")
    if r2.returncode != 0:
        bad.append(f"第2輪 rc 期望 0、實得 {r2.returncode}：{r2.stderr[-300:]!r}")
    if "QUOTAWALL_PLAN=" in r2.stdout:
        bad.append("第2輪（量不到）不應出現 QUOTAWALL_PLAN=")
    if "Traceback" in r2.stderr or "Traceback" in r2.stdout:
        bad.append("第2輪出現 Traceback")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-36′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw36_pace", "兩輪 rc 0；首行 QUOTA_VERDICT；短窗=converge five_hour 80%；QW 行恰一且非首行；量不到輪無 QW 行")
