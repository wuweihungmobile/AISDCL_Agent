# ruff: noqa: E501
"""quotawall 家族：RV-QW37＝E2E-QW-09 的 (d) 有 park 的提前重置與 (e) 末段「原目標 resume」
（前兩變體與 (c)(e 中段) 住 `quotawall_keepwarm.rv_qw09`）。

(d) 沙盒交接包＋真 `park`（不帶 `--at`、真排程）＋真 keepwarm chain：第 1 次 ping 後替身改回 30％＋新的未來
reset ⇒ 立即 `resume`、寫包 `.resumed`；park job 到點 skip（resume 後本視窗要有 AI 回合）。封存與未封存各跑一次。排程到點在 162 分後，案例以手動 `park --fire`
代替等待（時間操作，記證據）。(e) 末段：單跳行程期間替身回「讀數未降、reset 延後」，目標時刻回 30％ ⇒
仍在原目標 `resume`。期望照 TCS §4 原文；產品與期望不符＝如實 FAIL。
"""
from __future__ import annotations

import time

from ..sandbox import projects_dir, slug_of
from . import CaseContext, case
from .autoswitch_hand import quotawall_schema  # 套件邊界：經存量檔間接取用
from .prd_px_lib import ev, t5, t5_sandbox_env
from .quotawall_keepwarm import CTX_TOKENS, _Clock, _fresh_cache, _Kw, _last_verdict
from .quotawall_keepwarm_early import ANCHOR_AGE_S, CHAIN_T_KW_MIN, R1_S, _ping_turn
from .quotawall_park_lib import wait_plan
from .quotawall_plan import LOW_MIN_CTX
from .sessionctl_park import PY, axis, ctl_env, get_task, run, trace_lines, write_quota
from .sideeffect_lib import calls, marker_of, new_box, prep_pkg, sessionctl, synth_transcript

SKEW_S = 120.0
TAIL_RESET_S = 6 * 60  # (e) 末段：reset ≤ 等待上限 ⇒ 單跳到 reset＋2 分
NEW_RESET_S = R1_S + 300 * 60  # (d) 提前重置後的新窗 reset
#: (d) 的 park 不帶 `--at`，到點由額度 reset（R1_S）推出（再加備援偏移）；沙盒租約須涵蓋 fire，
#: 否則 `lease_shorter_than_fire`（REQ-SE-18），故由 reset 推導而非寫死。
PARK_LEASE_MIN = R1_S // 60 + 30


def _traces(sb, event: str) -> list[dict]:
    return [r for r in trace_lines(sb.home / "traces", "autosdd_session_switch.jsonl", sb.sid) if r.get("event") == event]


def _park_early(ctx: CaseContext, bad: list[str], sealed: bool) -> None:
    """`sealed=False`＝只有 park、沒有封存（OI-20261224-006 的缺陷路徑：續跑記錄只能靠備援標記找到包）。"""
    d = "(d)" if sealed else "(d′ 未封存)"
    sb, exe = new_box(ctx, mode="resume_ok", sleep=1)
    pkg = prep_pkg(ctx, sb, ctx_tokens=CTX_TOKENS, age_s=ANCHOR_AGE_S)
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    ctx.grant_side_effects(sb, minutes=PARK_LEASE_MIN, window=False)
    if sealed:
        fin = sessionctl(sb, "handoff", "--finalize", str(pkg))  # E2E-QW-09 (d)：「沙盒交接包 finalize」＝封存（.sealed）
        ctx.check(fin.returncode == 0 and pkg.with_suffix(".sealed").exists(), f"finalize rc={fin.returncode} {fin.stdout[-300:]} {fin.stderr[-300:]}")
    clock = _Clock()
    state = {"axes": (93.0, float(R1_S))}
    clock.fn = lambda _t: {"five_hour": (state["axes"][0], clock.reset_in(state["axes"][1]))}
    with ctx.sched_section():
        write_quota(sb, [axis("five_hour", 93.0, clock.reset_in(float(R1_S)))])  # 拿到排程鎖後才寫：等鎖超過快取 TTL 會去讀真額度而判 CONTINUE
        r = sessionctl(sb, "park", "--session-id", sb.sid, "--note", "rv qw37 park early reset", "--pkg", str(pkg), "--claude", str(exe))
    ctx.check(r.returncode == 0, f"park rc={r.returncode} {r.stdout[-300:]} {r.stderr[-300:]}")
    ctx.check(pkg.with_suffix(".sealed").exists() is sealed, f"{d} park 之後封存戳期望 {sealed}")
    mk = marker_of(sb)
    label = mk["jobs"][0]["label"]
    ctx.sched_track(label)
    if mk.get(quotawall_schema.MK_PRIMARY_SOURCE) != "reset":
        bad.append(f"{d} 標記 primary_source 期望 reset、實得 {mk.get(quotawall_schema.MK_PRIMARY_SOURCE)!r}")
    args = ("--min", str(CHAIN_T_KW_MIN), "--idle-min", "2")
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        _fresh_cache(sb)
        kw1 = _Kw(sb, env, tr.parent, clock, *args)
        kw1.wait_end(clock.since() + 150)
        kw1.kill()
        _ping_turn(tr)
        kw2 = _Kw(sb, env, tr.parent, clock, *args)
        wait_plan(kw2, 40)
        switched = clock.since()
        state["axes"] = (30.0, float(NEW_RESET_S))
        _fresh_cache(sb)
        ended = kw2.wait_end(clock.since() + 150)
        kw2.kill()
    _ping_turn(tr, age_s=0)  # 叫醒後本視窗做了一回合（沒有回合時備援照常接手，見 TCS E2E-QW-09 (d)）
    first, second = kw1.text(), kw2.text()
    early = _traces(sb, "keepwarm_early_reset")
    ctx.evidence(f"{d} kw1={first[-400:]!r} kw2 於 {switched:.0f}s 改讀數={second[-400:]!r} early={len(early)} 列")
    for want in ("mode=chain", "target_source=park", "early=on"):
        if want not in first:
            bad.append(f"{d} 第 1 支首行期望含 {want!r}：{first[:300]!r}")
    if not _last_verdict(first).startswith("KEEPWARM_VERDICT=ping k=1 "):
        bad.append(f"{d} 第 1 個叫醒時刻期望 ping k=1、實得 {_last_verdict(first)!r}")
    if not ended or _last_verdict(second) != "KEEPWARM_VERDICT=resume":
        bad.append(f"{d} 第 2 個叫醒時刻期望即 resume：ended={ended} {_last_verdict(second)!r}")
    if len(early) != 1:
        bad.append(f"{d} keepwarm_early_reset 期望一列、實得 {len(early)}")
    if not pkg.with_suffix(".resumed").exists():
        bad.append(f"{d} 交接包 .resumed 應寫入")
    if "交接包已記為續跑" not in second:  # 輸出的宣稱須與實際記錄一致
        bad.append(f"{d} resume 處置列應講明已記為續跑：{second[-300:]!r}")
    with ctx.sched_section():
        fired = run([PY, str(sb.root / "tools" / "sessionctl.py"), "park", "--fire", "--job", label, "--session-id", sb.sid, "--pkg", str(pkg),
                     "--fire-at", mk["fire_at"], "--claude", str(exe)], cwd=sb.root, env=ctl_env(sb), timeout=300)
    skipped = _traces(sb, "handoff_spawn_skipped")
    after = marker_of(sb)
    left = get_task(label)
    ctx.evidence(f"{d} 手動 park --fire（代替等到 {mk['fire_at']}）rc={fired.returncode} skip={skipped} status={after['status']} 假 claude={len(calls(sb))} 排程殘留={left}")
    if not skipped or skipped[-1].get("reason") != "resumed":
        bad.append(f"{d} park job 期望 skip（本視窗已續做，reason=resumed）：{skipped}")
    if calls(sb):
        bad.append(f"{d} 假 claude 不得被呼叫、實得 {len(calls(sb))} 次")
    if left is not None:
        bad.append(f"{d} 排程沙盒前綴應 0 殘留：{left}")


def _tail_original_target(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    clock = _Clock()
    state = {"axes": (93.0, float(TAIL_RESET_S))}
    clock.fn = lambda _t: {"five_hour": (state["axes"][0], clock.reset_in(state["axes"][1]))}
    target = TAIL_RESET_S + SKEW_S
    with t5(sb, clock.responder()) as stub:
        kw = _Kw(sb, t5_sandbox_env(sb, stub, **LOW_MIN_CTX), tr.parent, clock)
        plan = wait_plan(kw)
        state["axes"] = (95.0, float(TAIL_RESET_S + 70 * 60))  # 讀數未降、reset 延後 70 分
        _fresh_cache(sb)
        while clock.since() < target - 30:
            time.sleep(1)
        state["axes"] = (30.0, float(TAIL_RESET_S + 70 * 60))
        _fresh_cache(sb)
        ended = kw.wait_end(target + 90)
        end_at = clock.since()
        kw.kill()
    early = [r for r in trace_lines(sb.root / "traces", "autosdd_session_switch.jsonl", sb.sid) if r.get("event") == "keepwarm_early_reset"]
    ctx.evidence(f"(e) 末段 plan={plan} 目標 {target:.0f}s 結束於 {end_at:.0f}s 輸出={kw.text()[-300:]!r}")
    if plan is None or plan["mode"] != "single" or plan["early"] != "on":
        bad.append(f"(e) 末段首行期望 single／early=on、實得 {plan}")
    if not ended or _last_verdict(kw.text()) != "KEEPWARM_VERDICT=resume" or not target - 5 <= end_at <= target + 40:
        bad.append(f"(e) 期望在原目標（{target:.0f}s）resume、實得 ended={ended} 於 {end_at:.0f}s {_last_verdict(kw.text())!r}")
    if early or "VERDICT=ping" in kw.text():
        bad.append(f"(e) 不得有 early reset 或付費 ping：early={len(early)}")


@case("RV-QW37", "quotawall", refs=("E2E-QW-09", "REQ-QW-26"), long=True, sched=True, sched_scope="section", lease_minutes=PARK_LEASE_MIN)
def rv_qw37(ctx: CaseContext) -> None:
    """E2E-QW-09 (d)：有 park 時提前重置 ⇒ 立即 `resume`＋`.resumed`、park job skip、假 claude 0、排程 0 殘留；
    (e) 末段：讀數未降只延 reset ⇒ 仍在原目標 `resume`。"""
    started = time.monotonic()
    bad: list[str] = []
    _park_early(ctx, bad, sealed=True)
    _park_early(ctx, bad, sealed=False)
    _tail_original_target(ctx, bad)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-09 (d)(e) 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw37_park_early", "(d) 封存與未封存兩變體：early resume＋.resumed＋park skip(resumed)；(e) 原目標 resume")


rv_qw37.MIN_WALL_SECONDS = rv_qw37.DESIGNED_WAIT_SECONDS = 480  # (e) 目標＝reset 6 分＋2 分
