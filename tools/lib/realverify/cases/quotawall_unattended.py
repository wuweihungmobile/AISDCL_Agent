# ruff: noqa: E501
"""quotawall 家族：RV-QW25＝E2E-QW-25（UNATTENDED 行程環境下 keepwarm／park／quotawall／planner `--resume-tick` 的行為）。

沙盒＝工具副本居所＋SE 假 claude（`mode=fresh_ok`）；排程走沙盒前綴、案例結束 `park_cleanup` 撤並確認 0 殘留。
期望照 TCS §4 E2E-QW-25 原文：keepwarm `skip reason=unattended`；park rc 4；quotawall `stage=none reason=unattended`；
planner 行為與既有 FRESH 路一致（痕跡事件名不變）。
2026-12-29 OI-20261229-003 起：FRESH 路要行程環境帶 `AUTOSDD_HEADLESS_AUTOSTART=1` 才走得到；不帶＝拒絕收場。產品與期望不符＝如實 FAIL。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from . import CaseContext, case
from .prd_px_lib import ev
from .prd_px_wake import fresh_quota, limit_text
from .quotawall_plan import PLAN_RE, parse_plan
from .sentinel import append_limit_event, arm, held_without_main, planner, task_name
from .sessionctl_park import park_cleanup
from .sideeffect_lib import calls, new_box, sessionctl, synth_transcript

UNATTENDED = {"AUTOSDD_UNATTENDED": "1"}


def _event_names(sb) -> list[str]:
    """沙盒 `autosdd_resume_log_*.jsonl` 的事件名（planner 痕跡）。"""
    out: list[str] = []
    for p in sorted((sb.root / "tmp").glob("autosdd_resume_log_*.jsonl")):
        for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(ln).get("event", ""))
            except ValueError:
                continue
    return out

SWITCH = {"AUTOSDD_HEADLESS_AUTOSTART": "1"}  # 只放在直接起的子行程環境（OI-20261229-003）


def _resume_tick_once(ctx: CaseContext, sb, exe, tp, extra: dict, check=None) -> tuple[int, list[str], int]:
    """撞線植入→真武裝哨兵→真 planner `--resume-tick` 一次（假 claude）；回 (rc, 痕跡事件名, 假 claude 呼叫數)。
    `check(ctx, sb, 完成的子行程)`＝排程被 `park_cleanup` 撤掉之前要驗的事。"""
    with park_cleanup(sb):
        target = (datetime.now().astimezone() - timedelta(minutes=100)).replace(minute=0, second=0, microsecond=0)
        append_limit_event(tp, target - timedelta(minutes=30), limit_text(target))
        plan_md = arm(ctx, sb, tp)
        fresh_quota(sb)
        pr = planner(sb, "--resume-tick", "--plan", str(plan_md), "--task-name", task_name(sb), "--claude", str(exe), timeout=300, **extra)
        if check:
            check(ctx, sb, pr)
        return pr.returncode, _event_names(sb), len(calls(sb))

@case("RV-QW25", "quotawall", refs=("E2E-QW-25",), sched=True)
def rv_qw25(ctx: CaseContext) -> None:
    """E2E-QW-25：行程環境 `AUTOSDD_UNATTENDED=1`：真跑 `keepwarm`（skip reason=unattended）、`park`（rc 4）、
    `quotawall`（`stage=none reason=unattended`），以及真 planner `--resume-tick` 一次（假 claude；FRESH 路、痕跡事件名同既有）。"""
    sb, exe = new_box(ctx, mode="fresh_ok", sleep=1)
    bad: list[str] = []
    tp = synth_transcript(sb, ctx_tokens=None, age_s=3 * 3600)  # 無 usage ⇒ 量不到 ⇒ F4 FRESH
    r = sessionctl(sb, "keepwarm", "--sid", sb.sid, "--projects-dir", str(tp.parent), "--min", "1", extra_env=UNATTENDED, timeout=60)
    ctx.evidence(f"keepwarm rc={r.returncode} out={r.stdout[-300:]!r} err={r.stderr[-200:]!r}")
    if "skip" not in r.stdout or "reason=unattended" not in r.stdout:
        bad.append(f"keepwarm 期望輸出 `skip … reason=unattended`、實得 {r.stdout[-300:]!r}（rc={r.returncode}）")
    at = (datetime.now().astimezone() + timedelta(minutes=30)).isoformat(timespec="seconds")
    r = sessionctl(sb, "park", "--session-id", sb.sid, "--at", at, "--note", "qw25 unattended 負控", "--claude", str(exe), extra_env=UNATTENDED, timeout=60)
    ctx.evidence(f"park rc={r.returncode} out={r.stdout[-200:]!r} err={r.stderr[-300:]!r}")
    if r.returncode != 4:
        bad.append(f"park 期望 rc 4（拒）、實得 rc={r.returncode}：{r.stderr[-200:]!r}")
    r = sessionctl(sb, "quotawall", "--sid", sb.sid, "--projects-dir", str(tp.parent), extra_env=UNATTENDED, timeout=60)
    plan = parse_plan(r.stdout)
    ctx.evidence(f"quotawall rc={r.returncode} {PLAN_RE.findall(r.stdout)[-1:]}")
    if plan.get("stage") != "none" or plan.get("reason") != "unattended":
        bad.append(f"quotawall 期望 `stage=none reason=unattended`、實得 {plan}（rc={r.returncode}）")
    # 預設（不帶放行開關）：不探測、不起 claude，交接＋解除（PRD §4.5.17）
    rc_d, names_d, calls_d = _resume_tick_once(ctx, sb, exe, tp, UNATTENDED, check=held_without_main)
    ctx.evidence(f"resume_tick 預設（不帶開關）rc={rc_d} events={names_d} fake_calls={calls_d}")
    if rc_d != 0 or calls_d != 0:
        bad.append(f"預設拒絕那一半應 rc 0、假 claude 0 次：rc={rc_d} calls={calls_d} {names_d}")
    # 對照組（開關打開）：原本的 UNATTENDED vs 基準比對
    sbu, exeu = new_box(ctx, mode="fresh_ok", sleep=1)
    tpu = synth_transcript(sbu, ctx_tokens=None, age_s=3 * 3600)
    rc_u, names_u, calls_u = _resume_tick_once(ctx, sbu, exeu, tpu, {**UNATTENDED, **SWITCH})
    sb2, exe2 = new_box(ctx, mode="fresh_ok", sleep=1)
    tp2 = synth_transcript(sb2, ctx_tokens=None, age_s=3 * 3600)
    rc_b, names_b, calls_b = _resume_tick_once(ctx, sb2, exe2, tp2, SWITCH)
    ctx.evidence(f"resume_tick UNATTENDED rc={rc_u} events={names_u} fake_calls={calls_u}")
    ctx.evidence(f"resume_tick 基準（無 UNATTENDED，既有 FRESH 路）rc={rc_b} events={names_b} fake_calls={calls_b}")
    if (rc_u, names_u, calls_u) != (rc_b, names_b, calls_b):
        bad.append(f"planner --resume-tick 行為與既有 FRESH 路不一致：UNATTENDED rc={rc_u} {names_u} calls={calls_u}；基準 rc={rc_b} {names_b} calls={calls_b}")
    if "route_chosen" not in names_u:
        bad.append(f"planner 痕跡缺 route_chosen：{names_u}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-25 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw25_unattended", "keepwarm skip／park rc4／quotawall none／planner tick 預設拒絕；開關=1 時事件名不變")
