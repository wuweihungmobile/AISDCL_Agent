"""撞線後哨兵在等 reset 時，額度提前重置要能提早醒（OI-20261225-002）。

立案：`sentinel_decide` 的 `arm_reset` 把下一次叫醒直接排到原 reset 時刻，週軸可能是幾天後；
掌舵者提前重置額度後停工標記會作廢，卻沒有任何東西在那之前醒來。park 標記那一路已有
`parkearly`（每次巡邏量一次額度），本檔讓 `arm_reset` 那一路沿用同一套作法：
  ① `revise` 把叫醒時刻收到最多一個巡邏間隔（原 reset 時刻仍記在狀態塊，不改）；
  ② `look` 在等待中的巡邏量一次額度（讀快取，逾 TTL 補量一次額度端點，零 token），放行與否
     只問判決（`parkprobe.ruling_allows`，同 park 提前恢復），恢復 ⇒ 改判 `probe` 交既有續航機器。
     另收兩道只收緊的閘：(a) 任一軸（含模型分軌軸）仍滿 100% ⇒ 不算恢復——判決不帶模型、看不到分軌
     週限，會每兩個巡邏空轉一圈；代價是「撞的是五小時窗、它已重置、但別的模型滿」時寧可晚醒到原
     reset 時刻。(b) 停工標記帶撞線當時讀數 ⇒ 比照 park 路要求讀數下降（`parkprobe.evaluate`）。
任何例外一律吞掉並留痕——探針分支不得讓哨兵巡邏自己死掉。
"""
from __future__ import annotations

from datetime import datetime, timedelta

import quota_messages
import transcript_activity

from . import park, parkprobe, quotawall_schema, ruling_io, switch

EV_PROBE, EV_ERROR = "sentinel_early_probe", "sentinel_early_error"
RECOVERED_REASON = "額度提前恢復（原 reset 時刻未到）⇒ 現在就花一次探測確認，不再等原時刻"
#: 可改成 `probe` 的判定：等 reset、或停工標記剛作廢後落回的閒置續巡／解除。
_OVERRIDABLE = ("arm_reset", "patrol", "disarm")
#: 狀態塊裡的撞線當時讀數（取自停工標記；標記會在取數時作廢，故另記一份）。
HIT_PCT_KEY = "early_hit_pct"
#: 同一個 reset 時刻至多提早續跑幾次。端點說放行、實際仍撞線時（兩邊說法不一），沒有上限會約每半小時
#: 起一次窗口（獨立 QA s30）；用完就照舊等原 reset 時刻。
MAX_EARLY_TRIES, TRIES_KEY = 2, "early_tries"


def _spend(state: dict) -> bool:
    """還有提早續跑的額度就用掉一次；換了 reset 時刻重新計數。"""
    at, used = state.get(TRIES_KEY) or ("", 0)
    used = used if at == state.get("reset_at") else 0
    if used >= MAX_EARLY_TRIES:
        return False
    state[TRIES_KEY] = [state.get("reset_at"), used + 1]
    return True


def look(state: dict, sid: str, transcript, event: dict | None, now: datetime, *,
         gather=None) -> bool:
    """本哨兵正在等一個還很遠的 reset、而額度現在已經放行 ⇒ True。不在等待中 ⇒ 不取數。"""
    try:
        reset = quotawall_schema.parse_epoch(state.get("reset_at"))
        # harness 切斷通知那一路：視窗還開著、harness 到點自己續接，提早起第二個駕駛＝雙窗
        if (state.get("state") != "waiting" or reset is None
                or state.get("reset_source") == transcript_activity.RESET_SOURCE
                or reset - now.timestamp() < parkprobe.EARLY_MIN_WAIT_MIN * 60):
            if state.get("state") != "waiting":
                state.pop(HIT_PCT_KEY, None)  # 這一段等待結束 ⇒ 舊讀數不沿用到下一段
            return False
        marker = park.read_marker(sid)
        if marker is not None and park.yields(marker, now):
            return False  # park 排程待命中：提前恢復歸 `parkearly`
        snap = (gather or ruling_io.gather)(sid, transcript, now=now)
        if (hit_pct := getattr(snap, "hit_pct", None)) is not None:
            state[HIT_PCT_KEY] = hit_pct
        read = quotawall_schema.parse_epoch(snap.state.measured_at)
        hit = quotawall_schema.parse_epoch((event or {}).get("timestamp"))
        axes = getattr(snap.state, "axes", ())
        base = {parkprobe.MK_PARKED_PCT: state.get(HIT_PCT_KEY)}
        allowed = (parkprobe.evaluate(base, snap.state, snap.ruling, now)["recovered"]
                   if parkprobe.has_baseline(base) else parkprobe.ruling_allows(snap.ruling))
        recovered = (allowed and read is not None and all(a.pct < 100 for a in axes)
                     and (hit is None or read > hit))  # 撞線之前的低讀數不算恢復
        switch.trace(EV_PROBE, sid=sid, action=snap.ruling.action, vid=snap.ruling.vid,
                     recovered=recovered)
        return recovered
    except Exception as exc:  # noqa: BLE001
        switch.trace(EV_ERROR, sid=sid, error=type(exc).__name__)
        return False


def revise(decision: dict, recovered: bool, idle_seconds: float | None, now: datetime,
           interval: int, state: dict) -> dict:
    """`sentinel_decide` 的判定 → 實際要做的：恢復 ⇒ `probe`；仍在等 ⇒ 最晚一個巡邏間隔後再看。
    session 仍在動（靜止不足）、已被接手（superseded）與其他判定一律照舊，不起第二個駕駛。
    `state` 記提早續跑的次數，呼叫端交棒前要先寫回磁碟（接手的那支重讀檔案）。"""
    quiet = idle_seconds is not None and idle_seconds >= quota_messages.HALT_QUIESCE_SECONDS
    if (recovered and quiet and decision["action"] in _OVERRIDABLE
            and decision.get("state") != "superseded" and not decision.get("superseded_by")
            and _spend(state)):
        return {"action": "probe", "at": None, "reason": RECOVERED_REASON}
    soon = now + timedelta(seconds=interval)
    if decision["action"] != "arm_reset" or decision["at"] <= soon:
        return decision
    return {**decision, "at": soon,
            "reason": f"{decision['reason']}；等待期間每個巡邏間隔量一次額度（提前重置要能早醒）"}
