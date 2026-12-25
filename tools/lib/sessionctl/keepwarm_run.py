"""`sessionctl keepwarm` 指令本體（R218 Q2；DES §5）：session 內背景等待＝主載具。

自 `keepwarm.py` 抽出（LOC 分級；`keepwarm.run` 是委派本檔的薄殼）。阻塞到叫醒時刻才結束，一律
rc 0、判決看末行 `KEEPWARM_VERDICT=`（DEF-200-622）。啟動時印首行
`KEEPWARM_PLAN mode=… wake_at=… k=… target_source=… early=…`（D-K 憑證之一），holder 列同步寫
`wake_at`／`mode`／`target_source`（只呼叫 `holder.acquire(extra=)`）。有目標（`wake_target`）時
`no_usage`／`small_ctx`／付不起都退成「單跳到目標、零付費」，不是不掛（D-C、REQ-QW-21）。
牆鐘輪詢：每輪 `sleep(min(POLL, due−now))`，`now` 取牆鐘 epoch，凍結／睡眠跨過截止後一輪內結束。
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path

from . import (
    holder,
    idlework,
    keepwarm_ledger,
    keepwarm_wake,
    openitems_kick,
    quotawall_calc,
    quotawall_schema,
    roster,
    seal,
    switch,
)


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


def live_backup(sid: str, env) -> dict | None:
    """本 sid 仍會動作的 park 備援標記：armed ∧ 指向的交接包 live；沒有 ⇒ `None`。"""
    from . import handoff, park  # noqa: PLC0415 — lazy：兩支都重

    marker = park.read_marker(sid)
    if marker is None or marker["status"] != "armed" or not marker.get("pkg"):
        return None
    pkg = Path(marker["pkg"])
    live = any(r["path"] == pkg and r["state"] == "live" for r in handoff.list_handoffs(env=env))
    return marker if live else None


def mark_resumed_if_owner(sid: str, env) -> bool:
    """DES §8 觸發 1／2：本 sid 未交棒 ⇒ 記續跑（作廢封存）。對象＝最新包（live ∧ 已封存）與
    park 備援指向的包（live；**不問封存**：備援到點只看包是不是 live，不記的話它會在原主人還在
    做事時另開一個視窗動同一棵工作樹）。回「該記的都記到了」；沒有對象 ⇒ False。"""
    try:
        if seal.handed_over(sid, env) is not None:
            return False
        row = seal.latest_package(sid, env)
        targets = set()
        if row and row["state"] == "live" and seal.sealed_path(row["path"]).exists():
            targets.add(Path(row["path"]))
        if backup := live_backup(sid, env):
            targets.add(Path(backup["pkg"]))
        return bool(targets) and all([seal.mark_resumed(p) for p in targets])
    except Exception:  # noqa: BLE001 — 記續跑失敗不得影響叫醒本身
        return False


def resume_note(sid: str, env, resumed: bool) -> str:
    """`resume` 處置列的後半句：照實講記了沒、備援還在不在（沒做到的事不得宣稱）。"""
    if resumed:
        from . import park  # noqa: PLC0415

        note = "交接包已記為續跑（DES §8）"
        try:
            marker = park.read_marker(sid)
        except Exception:  # noqa: BLE001 — 只影響這句附註
            return note + "；park 備援狀態量不到"
        if marker is None or marker["status"] != "armed":
            return note
        return note + "；park 備援到點時，本視窗之後有 AI 回合就讓路、沒有就照常接手"
    try:
        backup = live_backup(sid, env)
    except Exception as exc:  # noqa: BLE001 — 量不到就照實講量不到，不得當成沒有備援
        return (f"⚠️ 交接包沒有記為續跑，park 備援狀態量不到（{type(exc).__name__}）："
                "先 `python tools/sessionctl.py park --status`")
    if backup is None:
        return "本次沒有記任何交接包為續跑（沒有已封存的包，也沒有 park 備援）"
    return (f"⚠️ 交接包沒有記為續跑，park 備援仍在（到點 {backup.get('fire_at')}）：繼續之前先 "
            "`python tools/sessionctl.py park --cancel`，否則到點會另開視窗動同一棵工作樹")

def run(sid: str, transcript, *, t_kw_min: float, env=None, now_fn=time.time, sleep_fn=time.sleep,
        poll_sec: float | None = None, out=None, pid: int | None = None,
        idle_min: float | None = None, heartbeat_min: float | None = None, read_quota=None,
        refresh=None, platform_name: str | None = None, kick=None) -> int:
    """見檔頭。縫（全可注入，不開任何測試用環境變數）：`now_fn`／`sleep_fn`／`read_quota`
    （短窗讀數）／`refresh`（補量）／`platform_name`（darwin 心跳與 `backup=absent(platform)`）／
    `kick`（判 cap 時叫 `openitems kick` 的替身，簽名同 `openitems_kick.kick`）。"""
    from . import keepwarm  # noqa: PLC0415

    env, out = os.environ if env is None else env, out or sys.stdout
    poll = keepwarm.POLL_SECONDS if poll_sec is None else poll_sec
    plat = sys.platform if platform_name is None else platform_name
    idle = quotawall_calc.IDLE_LIMIT_MIN if idle_min is None else min(idle_min, quotawall_calc.IDLE_LIMIT_MIN)  # noqa: E501

    def finish(verdict: str, tail: str, detail: str, note: str = "", **fields) -> int:
        print(f"[{_stamp(now_fn())}] {verdict}：{detail}", file=out)
        print(f"處置：{keepwarm.DISPOSAL[verdict]}{note}", file=out)
        switch.trace(keepwarm.EV_VERDICT, sid=sid, verdict=verdict, **fields)
        if verdict == "cap":  # REQ-WP-109：保溫放手＝人和主控都要離開 ⇒ 讓排隊的 OI 驅動器提前跑
            (kick or openitems_kick.kick)("keepwarm_cap", env=env, err=out)  # 先於末行；不改判決
        print(f"KEEPWARM_VERDICT={verdict} {tail}".rstrip(), file=out, flush=True)
        return 0

    scan = roster._scan(Path(transcript), False) if transcript is not None else {}
    ctx, model = scan.get("ctx_tokens"), scan.get("model")
    why = "no_transcript" if transcript is None else keepwarm.skip_reason(sid, env, ctx=ctx)
    if why and (why in keepwarm_wake.HARD_SKIPS or why in ("no_transcript", "switch_due")):
        return finish("skip", f"reason={why}", f"不掛保溫（{why}）", reason=why)
    car = keepwarm_wake.begin(sid, transcript, env, now_fn(), t_kw_min, idle, soft=why,
                        read_quota=read_quota, refresh=refresh)
    if why and car.periodic:  # no_usage／small_ctx 且沒有目標：沒有東西值得等
        return finish("skip", f"reason={why}", f"不掛保溫（{why}）", reason=why)
    wall = getattr(car.plan, "wall", None) or {}
    if wall.get("wall"):  # E2E-QW-02／AT-QW-09：牆來源（cut／synthetic／quota）落痕跡
        switch.trace("keepwarm_wall", sid=sid, source=wall.get("source"))
    row, star = keepwarm_ledger.load_ledger(sid, transcript), keepwarm.n_star(ctx, model)
    if car.periodic and row["pings"] >= star:
        return finish("cap", f"k={star}", f"保溫帳已達上限 {star} 次", k=star, n_star=star)
    me = os.getpid() if pid is None else pid
    due = keepwarm_wake.next_due(car)
    # REQ-WP-31：同 sid 只准一個保溫持有者（watch 或另一個 keepwarm）；活著的別人持有 ⇒ 立即結束
    if not holder.acquire(sid, me, extra=keepwarm_wake.holder_extra(car, due)):
        return finish("skip", "reason=holder_running",
                      "同一 sid 已有保溫持有者（watch 或 keepwarm）在叫醒，不重複叫醒",
                      reason="holder_running")
    try:
        f = keepwarm_wake.plan_fields(car, due)
        print(f"KEEPWARM_PLAN mode={f['mode']} wake_at="
              f"{'none' if f['when'] is None else quotawall_schema.iso(f['when'])} k={f['k']} "
              f"target_source={f['source']} early={f['early']}"
              + ("" if plat == "win32" else " backup=absent(platform)"), file=out, flush=True)
        beat_every = min(heartbeat_min or quotawall_calc.MAC_HEARTBEAT_MIN, quotawall_calc.MAC_HEARTBEAT_MIN) * 60  # noqa: E501
        beat_at = now_fn()
        while True:
            due, now = keepwarm_wake.next_due(car), now_fn()
            if due is None:
                return finish("skip", "reason=no_usage", "逐字稿尾端找不到帶 usage 的記錄",
                              reason="no_usage")
            oc = None
            if now >= due:
                oc = keepwarm_wake.at_due(car, now, due)
                if oc.kind == "defer":
                    switch.trace(keepwarm_wake.EV_DEFER, sid=sid, reason=oc.detail, wake_at=car.target)  # noqa: E501
                    print(f"KEEPWARM_DEFER wake_at={quotawall_schema.iso(car.target)} {oc.detail}",
                          file=out, flush=True)
                    holder.acquire(sid, me, extra=keepwarm_wake.holder_extra(car, due))
                    continue
            else:
                oc = keepwarm_wake.poll_early(car, now)
            if oc is not None and oc.kind not in ("wait", "defer"):
                break
            if plat == "darwin" and now - beat_at >= beat_every:
                beat_at = now
                print(f"KEEPWARM_HEARTBEAT {_stamp(now)}", file=out, flush=True)
            # 已過截止卻還不能結束（牆內 reset 不明）⇒ 睡一整輪再判，不得空轉
            sleep_fn(poll if now >= due else max(min(poll, due - now), 0.0))
        return _conclude(sid, transcript, env, car, oc, now_fn(), finish, ctx, model)
    finally:
        holder.release(sid, me)


def _conclude(sid, transcript, env, car, oc, now, finish, ctx0, model0=None) -> int:
    from . import keepwarm  # noqa: PLC0415

    scan = roster._scan(Path(transcript), False)
    ctx, model = scan["ctx_tokens"] or ctx0, scan.get("model") or model0
    if oc.kind == "handed_over":  # 不計 pings、不呼叫 mark_resumed（S-13）
        return finish("handed_over", "", oc.detail, reason="handed_over")
    if oc.kind in ("early", "resume"):  # 視窗翻新：帳歸零、記原主人續跑（DES §8 觸發 1）
        if oc.kind == "early":
            switch.trace(keepwarm_wake.EV_EARLY_RESET, sid=sid, reset=getattr(oc.plan, "reset", None))  # noqa: E501
        keepwarm_ledger.clear(sid, transcript, ctx, keepwarm.n_star(ctx, model))
        resumed = mark_resumed_if_owner(sid, env)
        return finish("resume", "", oc.detail, note=f"；{resume_note(sid, env, resumed)}",
                      source=car.source, early=oc.kind == "early", resumed=resumed)
    work = idlework.wake_verdict(sid, transcript, env, datetime.now().astimezone())
    if work.kind == "work":  # 第七類停：有事做就做、不計保溫（DEF-200-706）
        top = work.top[0]["id"]
        return finish("work", f"n={work.n} top={top}", f"OIR 有 {work.n} 項可自主積壓",
                      n=work.n, top=top)
    star, row = keepwarm.n_star(ctx, model), keepwarm_ledger.load_ledger(sid, transcript)
    k = row["pings"] + 1
    last, costs, last_reset = keepwarm_wake.ping_cost(sid, row, oc.plan, now, transcript=transcript)
    saved = keepwarm_ledger.record_ping(sid, k, ctx, star, keepwarm_ledger.human_mark(transcript),
                                  work=keepwarm_ledger.work_mark(transcript), last=last, costs=costs,  # noqa: E501
                                  last_reset=last_reset)
    if (car.periodic and k >= star) or not saved:
        return finish("cap", f"k={star}", f"第 {k} 次、上限 {star}（寫帳成功＝{saved}）",
                      k=k, n_star=star, ctx=ctx)
    return finish("ping", f"k={k} n={star}",
                  f"距主控最後一筆記錄已 ≥ {car.t_kw:g} 分，第 {k}／{star} 次",
                  k=k, n_star=star, ctx=ctx)
