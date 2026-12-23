# ruff: noqa: E501
"""quotawall 家族：RV-QW38＝E2E-QW-11 的 (b)(c)（(a) 段住 `quotawall_watch.rv_qw11`；時長差太多故拆 id）。

(b) 事故逐字稿 T 截至 L926＋停滯子代理、讀數 100％ ⇒ 牆中無判決、心跳持續、保溫帳不變；複製 L927～L935
並把讀數改 40％ ⇒ 續接後「計畫重判週期（`watch_wake.PLAN_EVERY_SECONDS`）＋1 輪」內 `stall`。(c) watch 持保溫錨：reset ≤ 等待上限 ⇒
單跳、末跳 `resume`；reset > 等待上限 ⇒ chain，保溫點 `keepwarm`（E2E-QW-06 同一公式的中段）。
期望照 TCS §4 原文，(b) 時限照 §9.2 `E2E-QW-11″`；產品與期望不符＝如實 FAIL，不放寬。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta

from . import CaseContext, case
from .autoswitch_hand import watch_wake  # 套件邊界：經存量檔間接取用
from .prd_px_lib import ev, t5
from .quotawall_keepwarm import CTX_TOKENS, _Clock, _fresh_cache, _ledger
from .quotawall_keepwarm_early import ANCHOR_AGE_S, CHAIN_T_KW_MIN, R1_S
from .quotawall_plan import LOW_MIN_CTX
from .quotawall_replay_lib import append_records, incident_lines, replay_copy, retime
from .quotawall_watch import _Rig, _verdict_checks
from .sideeffect_lib import synth_transcript

T_CUT, T_RESUMED_LAST = 926, 935
STALL_AGE_S = 30 * 60  # 停滯子代理最後一筆距今（遠超 stall 下限 11 分）
ONE_ROUND_S = 2 + 10  # 一輪輪詢（--poll-sec 2）＋行程收尾餘裕
# TCS §9.2 E2E-QW-11″：牆解除要等計畫快取到期才重判，故時限＝重判週期現值＋1 輪
STALL_LIMIT_S = watch_wake.PLAN_EVERY_SECONDS + ONE_ROUND_S
SINGLE_RESET_S = 6 * 60  # (c) 單跳臂：reset ≤ 等待上限（45 分）
SKEW_S = 120.0


def _stalled_agent(sb, tr) -> None:
    """roster 可見、未交卷、靜默 30 分的合成子代理。"""
    sub = tr.parent / sb.sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    stamp = (datetime.now().astimezone() - timedelta(seconds=STALL_AGE_S)).isoformat()
    use = {"input_tokens": 1, "cache_read_input_tokens": 40_000, "cache_creation_input_tokens": 0, "output_tokens": 5}
    rec = {"type": "assistant", "timestamp": stamp, "message": {"id": "rv-qw38-0", "stop_reason": "tool_use", "usage": use}}
    (sub / "agent-rvqw38x0.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    (sub / "agent-rvqw38x0.meta.json").write_text(json.dumps({"agentType": "general-purpose", "description": "rv qw38 stalled"}), encoding="utf-8")


def _heartbeat_at(sb) -> str:
    for p in (sb.root / "traces" / "watch").glob(f"{sb.sid}.*.json"):
        if p.name.split(".")[-2].isdigit():  # `<sid>.<pid>.json`（排除 `<sid>.quota.json`）
            return json.loads(p.read_text(encoding="utf-8")).get("heartbeat_at", "")
    return ""


def _ledger_bytes(sb) -> bytes | None:
    p = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    return p.read_bytes() if p.is_file() else None


def _resume_problems(out: str, took: float) -> list[str]:
    """(b) 續接段判準：時限內判 `stall`；超過時限或根本沒判都要紅。"""
    bad = []
    if "WATCH_VERDICT=stall" not in out:
        bad.append(f"(b) 續接後期望 WATCH_VERDICT=stall：{out[-300:]!r}")
    if took > STALL_LIMIT_S:
        bad.append(f"(b) 期望續接後 ≤{STALL_LIMIT_S:.0f}s stall、實得 {took:.0f}s")
    return bad


def _wall_variant(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    reset = (datetime.now().astimezone() + timedelta(minutes=30)).replace(second=0, microsecond=0)
    tr = replay_copy(sb, T_CUT, wall_reset=reset)
    _stalled_agent(sb, tr)
    clock = _Clock()
    pct = {"v": 100.0}
    reset_abs = reset.timestamp() - clock.zero
    clock.fn = lambda _t: {"five_hour": (pct["v"], clock.reset_in(reset_abs))}
    before = _ledger_bytes(sb)
    with t5(sb, clock.responder()) as stub:
        rig = _Rig(ctx, stub, {}, sb, tr, dict(LOW_MIN_CTX))
        proc = rig._start()
        time.sleep(15)
        beat1 = _heartbeat_at(sb)
        time.sleep(15)  # 合計 30 秒＝10 輪以上
        beat2 = _heartbeat_at(sb)
        in_wall_alive, wall_ledger = proc.poll() is None, _ledger_bytes(sb)
        append_records(tr, [retime(ln, sb.sid, time.time()) for ln in incident_lines()[T_CUT:T_RESUMED_LAST] if ln.strip()])
        pct["v"] = 40.0
        _fresh_cache(sb)
        changed = time.monotonic()
        while proc.poll() is None and time.monotonic() - changed < STALL_LIMIT_S + 60:  # 多等是為了留下實際解除耗時
            time.sleep(1)
        took = time.monotonic() - changed
        if proc.poll() is None:
            proc.kill()
        out = proc.communicate()[0].decode("utf-8", errors="replace")
    ctx.evidence(f"(b) 牆中存活={in_wall_alive} 心跳 {beat1!r}→{beat2!r} 帳不變={wall_ledger == before} 續接後 {took:.0f}s 結束 輸出={out[-600:]!r}")
    if not in_wall_alive:
        bad.append("(b) 牆中不得有任何判決／結束")
    if not beat1 or not beat2 or beat2 <= beat1:
        bad.append(f"(b) 牆中心跳應持續更新：{beat1!r}→{beat2!r}")
    if wall_ledger != before:
        bad.append("(b) 牆中保溫帳應不變")
    bad += _resume_problems(out, took)


def _single_jump(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    clock = _Clock()
    clock.fn = lambda _t: {"five_hour": (93.0, clock.reset_in(SINGLE_RESET_S))}
    target = SINGLE_RESET_S + SKEW_S
    with t5(sb, clock.responder()) as stub:
        rig = _Rig(ctx, stub, {}, sb, tr, dict(LOW_MIN_CTX))
        _e, rc, text = rig.watch("c_quota", 150)
        b, _l = _verdict_checks(text, rc, "WAIT_RESET", "(c) 事件")
        bad += b
        ended, rc, text = rig.watch("c_resume", max(target - clock.since(), 0) + 60)
        end_at = clock.since()
    ctx.evidence(f"(c) 單跳：目標 {target:.0f}s、結束於 {end_at:.0f}s")
    if not ended or "WATCH_VERDICT=resume" not in text:
        bad.append(f"(c) 末跳期望 WATCH_VERDICT=resume：ended={ended} {text[-300:]!r}")
    if not target - 5 <= end_at <= target + 30:
        bad.append(f"(c) 末跳時刻期望 reset＋2 分（{target:.0f}s）、實得 {end_at:.0f}s")


def _chain_point(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    clock = _Clock()
    clock.fn = lambda _t: {"five_hour": (93.0, clock.reset_in(R1_S))}
    with t5(sb, clock.responder()) as stub:
        rig = _Rig(ctx, stub, {}, sb, tr, {**LOW_MIN_CTX, "AUTOSDD_KEEPWARM_MINUTES": str(CHAIN_T_KW_MIN)})
        _e, rc, text = rig.watch("c_park", 150)
        b, _l = _verdict_checks(text, rc, "PARK", "(c) 事件")
        bad += b
        synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=ANCHOR_AGE_S)  # 案例自有的時間操作：錨點推早，保溫點約 40 秒後
        started = clock.since()
        ended, rc, text = rig.watch("c_keepwarm", 150)
        took = clock.since() - started
    led = _ledger(sb)
    ctx.evidence(f"(c) chain：保溫點 {took:.0f}s、帳={led}")
    if not ended or "WATCH_VERDICT=keepwarm" not in text:
        bad.append(f"(c) chain 保溫點期望 WATCH_VERDICT=keepwarm：ended={ended} {text[-300:]!r}")
    if not 25 <= took <= 75:
        bad.append(f"(c) chain 叫醒時刻期望約 錨點＋T_kw（40s 後）、實得 {took:.0f}s")
    if led.get("pings") != 1:
        bad.append(f"(c) 保溫帳 pings 期望 1、實得 {led.get('pings')}")


@case("RV-QW38", "quotawall", refs=("E2E-QW-11", "REQ-QW-17", "REQ-QW-18", "REQ-QW-29"), long=True)
def rv_qw38(ctx: CaseContext) -> None:
    """E2E-QW-11 (b)(c)：真 `sessionctl watch --poll-sec 2`。(b) 牆中無判決、心跳持續、保溫帳不變，續接後重判週期＋1 輪內 `stall`；
    (c) 持保溫錨：chain 臂在保溫點 `keepwarm`、單跳臂末跳 `resume` 於 reset＋2 分。"""
    started = time.monotonic()
    bad: list[str] = []
    _wall_variant(ctx, bad)
    _chain_point(ctx, bad)
    _single_jump(ctx, bad)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-11 (b)(c) 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw38_watch_wall", "(b) 牆中無判決、重判週期＋1 輪內 stall；(c) keepwarm 保溫點、末跳 resume")


rv_qw38.MIN_WALL_SECONDS = rv_qw38.DESIGNED_WAIT_SECONDS = 480  # (c) 單跳目標＝reset 6 分＋2 分
