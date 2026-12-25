# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-SK2（KIND="soak"，由 OIR 驅動器走 soak 通道；真牆鐘＋真 schtasks 哨兵，不縮參數代跑）。"""  # noqa: E501

from __future__ import annotations

import json
import time
from datetime import datetime

from . import CaseContext, case
from .prd_px_lib import ev
from .prd_px_wake import limit_text, reset_in
from .sentinel import append_limit_event, arm
from .sessionctl_park import (
    axis,
    install_tools,
    seed_session,
    write_quota,
)
from .wp_soak import (
    LEASE_SEGMENT_MIN,
    SENTINEL_INTERVAL_S,
    LeaseKeeper,
    inject_standin_claude,
    real_log_events,
    refusals,
    soak_cleanup,
    standin_resumes,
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
    """每約 5 小時注入一筆真格式撞線記錄（reset＝now＋3～4 分），真哨兵＋真 schtasks 在 reset 後以
    `claude -p -r` 續跑沙盒替身（真 claude 不得被沙盒目標呼叫，D-18）；4 次續跑都打到原 session
    並在原逐字稿寫出新行，且每次距 reset ≤ 一個巡邏間隔；租約分段續。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
    secs, cycles = SECS, CYCLES
    with soak_cleanup(ctx, sb):  # 收尾（撤排程）才持鎖；25 小時等待不持鎖
        tp = seed_session(ctx, sb)
        inject_standin_claude(ctx, sb, tp)
        with ctx.sched_section():  # 只有武裝（建排程）在鎖內
            arm(ctx, sb, tp)
        lease = LeaseKeeper(sb)
        lease.renew()
        t0 = time.monotonic()
        gaps, resumed_after = [], []
        for i in range(cycles):
            due = t0 + i * (secs / cycles)
            while time.monotonic() < due:
                time.sleep(30)
                lease.renew()
            reset = reset_in(3)
            n0 = len(tp.read_text(encoding="utf-8").splitlines())
            append_limit_event(tp, datetime.now().astimezone(), limit_text(reset))

            def standin_line() -> datetime | None:
                for ln in tp.read_text(encoding="utf-8", errors="replace").splitlines()[n0:]:
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and d.get("type") == "fakeclaude":
                        return datetime.fromisoformat(d["at"].replace("Z", "+00:00"))
                return None

            deadline = time.monotonic() + (3 + 25) * 60
            got = None
            while time.monotonic() < deadline and got is None:
                time.sleep(20)
                lease.renew()
                got = standin_line()
            ctx.check(got is not None, f"第 {i + 1} 次 reset 後 {28} 分內逐字稿沒有續跑寫出的新行（哨兵沒續跑？）；事件={sorted({e.get('event') for e in real_log_events(sb.sid)})}；隔離拒絕={refusals(sb)[:3]}")  # noqa: E501
            gap = (got - reset.astimezone()).total_seconds()
            ctx.check(gap <= SENTINEL_INTERVAL_S, f"第 {i + 1} 次續跑距 reset {gap:.0f}s > 一個巡邏間隔 {SENTINEL_INTERVAL_S}s")
            gaps.append(gap)
            resumed_after.append(got.isoformat(timespec="seconds"))
            ctx.check(len(standin_resumes(sb)) > i, f"第 {i + 1} 次：替身沒收到帶 -r {sb.sid} 的續跑呼叫")
            touch_alive(tp)  # 替身寫的行不算對話記錄：補一筆合成回覆，哨兵才把它當續上的 session
        while time.monotonic() - t0 < secs:
            time.sleep(30)
            lease.renew()
        ctx.check(not refusals(sb), f"哨兵副作用被隔離層拒絕（鏈斷過）：{refusals(sb)[:3]}")
        ev(ctx, "resumes_written", f"{len(gaps)} 次續跑皆打到原 session 並寫出新行（沙盒替身）：{resumed_after}")
        ev(ctx, "gap_within_interval", f"各次距 reset 秒數={[round(g) for g in gaps]}（≤{SENTINEL_INTERVAL_S}）")
        ev(ctx, "waits_seconds", f"{time.monotonic() - t0:.0f}")
