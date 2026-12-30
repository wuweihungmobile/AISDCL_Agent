# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-SK2（KIND="soak"，由 OIR 驅動器走 soak 通道；真牆鐘＋真 schtasks 哨兵，不縮參數代跑）。
2026-12-29 OI-20261229-003（PRD R-4.5.17-4）起：主視窗活著 ⇒ 不動它（不起 claude、照常巡邏）；主視窗被人關 ⇒ 解除。"""  # noqa: E501

from __future__ import annotations

import time
from datetime import datetime

from .. import fakeclaude
from . import CaseContext, case
from .prd_px_lib import ev
from .prd_px_wake import limit_text, reset_in
from .quotawall_park_window import MainWindows
from .sentinel import append_limit_event, arm, task_name
from .sessionctl_park import get_task, install_tools, seed_session
from .wp_soak import (
    LEASE_SEGMENT_MIN,
    SENTINEL_INTERVAL_S,
    SoakKeeper,
    events_since,
    inject_standin_claude,
    notify_queue,
    real_log_events,
    refusals,
    session_hook,
    soak_cleanup,
    touch_alive,
)

KIND = "soak"
# 延後性質（OI-20261209-011）：只碰自己沙盒（互動視窗不影響斷言）；續跑打沙盒替身，不花 token。
NEEDS_QUIET_WINDOW = False
SPENDS_CLAUDE_TOKENS = False
MIN_WALL_SECONDS = 86_400
DESIGNED_WAIT_SECONDS = 86_400
SECS = 86_400
CYCLES = 4  # 24 小時內的 reset 次數（§11.8 要求 ≥4）
# WHY：同 wp_sk1——逾時牆取宣告值最大者，只宣告 SECS 則案例必在牆之後才收尾（rc 124、哨兵排程與沙盒遺留）。
# WALL_SECONDS 為真上限，餘裕 60 分（設計等待本身不縮）。
WALL_SECONDS = SECS + 60 * 60


@case("RV-SK2", "workprogress", refs=("E2E-WP-58", "REQ-WP-88", "§11.8"), sched=True, long=True, sched_scope="section",
      lease_minutes=LEASE_SEGMENT_MIN)
def rv_sk2(ctx: CaseContext) -> None:
    """每約 5 小時注入一筆真格式撞線記錄（reset＝now＋3～4 分）。前 `CYCLES` 個週期原主視窗活著：真排程器起的哨兵
    在 reset 後至少醒來一次（距 reset ≤ 一個巡邏間隔）、不起任何 `claude`（沙盒替身 0 次）、哨兵仍有下次執行時間。
    最後一段人關掉主視窗（SessionEnd）：一個巡邏間隔內哨兵自我解除、不起 `claude`、留交接、不重複通知。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    keeper = SoakKeeper(sb)
    keeper.renew()
    secs, cycles = SECS, CYCLES
    with soak_cleanup(ctx, sb), MainWindows() as wins:  # 收尾（撤排程）才持鎖；25 小時等待不持鎖
        tp = seed_session(ctx, sb)
        inject_standin_claude(ctx, sb, tp)
        session_hook(ctx, sb, "SessionStart")
        wins.open(sb, seconds=int(secs) + 2 * 3600)
        with ctx.sched_section():  # 只有武裝（建排程）在鎖內
            arm(ctx, sb, tp)
        t0 = time.monotonic()
        gaps = []
        for i in range(cycles):
            due = t0 + i * (secs / cycles)
            while time.monotonic() < due:
                time.sleep(30)
                keeper.renew()
            reset = reset_in(3)
            append_limit_event(tp, datetime.now().astimezone(), limit_text(reset))
            since = reset.astimezone()
            deadline = time.monotonic() + (3 + 25) * 60
            woke = []
            while time.monotonic() < deadline and not woke:
                time.sleep(20)
                keeper.renew()
                woke = events_since(sb, since, "sentinel_woken")
            ctx.check(bool(woke), f"第 {i + 1} 次 reset 後 28 分內哨兵沒醒來；事件={sorted({e.get('event') for e in real_log_events(sb)})}；隔離拒絕={refusals(sb)[:3]}")  # noqa: E501
            gap = (datetime.fromisoformat(woke[0]["at"]) - since).total_seconds()
            ctx.check(gap <= SENTINEL_INTERVAL_S, f"第 {i + 1} 次醒來距 reset {gap:.0f}s > 一個巡邏間隔 {SENTINEL_INTERVAL_S}s")
            gaps.append(gap)
            time.sleep(30)  # 讓這一輪 tick 寫完
            ctx.check(not fakeclaude.calls(sb.home), f"第 {i + 1} 次 reset 後主視窗活著卻起了 claude：{fakeclaude.calls(sb.home)}")
            t = get_task(task_name(sb))
            ctx.check(t is not None and bool(t["next_run_time"]), f"第 {i + 1} 次 reset 後哨兵沒有下次執行時間：{t}")
            ctx.check(bool(events_since(sb, since, "probe_held_main_window_present")), f"第 {i + 1} 次 reset 後沒有「主視窗活著、不動它」的痕跡：{sorted({e.get('event') for e in events_since(sb, since, 'sentinel_woken')})}")  # noqa: E501
            touch_alive(tp)  # 哨兵以對話記錄時間戳判 session 活著：補一筆合成回覆
        while time.monotonic() - t0 < secs:
            time.sleep(30)
            keeper.renew()
        ctx.check(not refusals(sb), f"哨兵副作用被隔離層拒絕（鏈斷過）：{refusals(sb)[:3]}")
        # 最後一段：人關掉主視窗 ⇒ 一個巡邏間隔內自我解除
        wins.__exit__()
        session_hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        closed_at = time.monotonic()
        while get_task(task_name(sb)) is not None and time.monotonic() - closed_at < SENTINEL_INTERVAL_S + 120:
            time.sleep(20)
            keeper.renew()
        waited = time.monotonic() - closed_at
        ctx.check(get_task(task_name(sb)) is None, f"人關主視窗 {waited:.0f}s 後哨兵排程仍在：{get_task(task_name(sb))}")
        ctx.check(any(e.get("event") == "sentinel_closed_by_human" for e in real_log_events(sb)), f"沒有 sentinel_closed_by_human：{sorted({e.get('event') for e in real_log_events(sb)})}")  # noqa: E501
        ctx.check(bool(list(sb.home.rglob(f"{sb.sid}_no_main_window.md"))), "沒有留交接")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        queued = len(notify_queue(sb))
        time.sleep(60)
        ctx.check(get_task(task_name(sb)) is None and len(notify_queue(sb)) == queued and queued <= 1, f"重複通知或哨兵復活：queue {queued}→{len(notify_queue(sb))}")
        ev(ctx, "held_with_live_window", f"{len(gaps)} 次 reset 後哨兵醒來、claude 0 次、仍有下次執行時間；距 reset 秒數={[round(g) for g in gaps]}（≤{SENTINEL_INTERVAL_S}）")
        ev(ctx, "gap_within_interval", f"各次距 reset 秒數={[round(g) for g in gaps]}（≤{SENTINEL_INTERVAL_S}）")
        ev(ctx, "closed_by_human_retired", f"SessionEnd 後 {waited:.0f}s 解除、claude 0 次、通知 {queued} 則、交接 no_main_window")
        ev(ctx, "waits_seconds", f"{time.monotonic() - t0:.0f}")
