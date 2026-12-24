"""交棒時的哨兵接力（ADR-XPLAT-004 §2.25；REQ-CTL-61～63）。

不變式＝**先武裝新的、驗到 NextRunTime，才卸舊的**，任何時刻至少有一支哨兵。
WHY（2026-12-18 10:45）：交棒當下就卸了舊哨兵，新視窗要累積 24 回合才武裝，62 秒後撞週額度牆
⇒ 重置時刻沒有任何排程。交棒本身就證明有工作 ⇒ 新 session 立刻武裝。

哨兵巡邏另經 `on_patrol_event` 處理撞線事件（REQ-CTL-67～69）。

三個呼叫點：`handoff.spawn`（spawn／Stop 備援／forward／park FRESH 都走它）、`handoff --ack`
（`ackhook.summarize_and_gc`，手動開窗接手）、哨兵巡邏的「已交棒」判準（`handed_over`）。
武裝不成立（拿不到憑證）＝**保留舊哨兵**並出聲，不靜默。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import handoff, park_register, procstop, switch

#: `AUTOSDD_SENTINEL_OFF`（人關掉哨兵）＝不武裝，舊哨兵照舊卸除。
_OFF = "AUTOSDD_SENTINEL_OFF"


def _task(sid: str) -> str:
    import sentinel_lifecycle  # noqa: PLC0415 — lazy

    return f"{sentinel_lifecycle.TASK_PREFIX}{sid}"


def _backend(S: dict):
    import schedule_backend  # noqa: PLC0415 — lazy

    return S.get("backend") or schedule_backend.select()


def arm_and_prove(sid: str, transcript, *, env, claude: str | None = None,
                  S: dict | None = None) -> str:
    """武裝 `sid` 的哨兵並取 `NextRunTime` 憑證。回空字串＝成立；否則＝不成立的原因。
    `S`＝`park_register.ensure_sentinel` 的測試縫字典。"""
    S = S or {}
    state, why = park_register.ensure_sentinel(sid, env, S, transcript=transcript, claude=claude)
    if state != "armed":
        return why
    return "" if _backend(S).verify_cli(_task(sid)) == 0 else "no_next_run_time"


def relay(old_sid: str, targets: list[tuple[str, Path]], *, env, disarm=None,
          claude: str | None = None, S: dict | None = None) -> bool:
    """`targets`＝新 session 的 `(sid, 逐字稿)`。全部武裝成立才卸 `old_sid` 的哨兵；回有沒有卸。"""
    failed = []
    if not env.get(_OFF):
        for sid, transcript in targets:
            why = arm_and_prove(sid, transcript, env=env, claude=claude, S=S)
            if why:
                failed.append(f"{sid[:8]}:{why}")
    if failed or not targets:
        reason = "、".join(failed) or "認不出新 session 的 sid"
        switch.trace("sentinel_relay_kept_old", sid=old_sid, reason=reason)
        print(f"⚠️ 新 session 的哨兵沒有武裝成立（{reason}）⇒ 保留舊哨兵 {old_sid[:8]} 續航。"
              "手動補武裝：`python tools/session_resume_planner.py --arm-sentinel "
              "--session-id <新 sid>`。", file=sys.stderr)
        return False
    (disarm or handoff._disarm_sentinel)(old_sid)
    switch.trace("sentinel_relayed", sid=old_sid, new=[sid for sid, _ in targets])
    return True


def new_targets(pid: int, fresh: list[str], projects: Path,
                sessions_dir: Path | None = None) -> list[tuple[str, Path]]:
    """剛開的視窗是哪個 sid：harness 登記檔（`<pid>.json`）說了算；讀不到就把新逐字稿全列
    （多武裝一支的哨兵閒置後會自己解除，漏掉真的那一支才是事故）。"""
    sids = [str(row["sessionId"]) for row in procstop.registry_rows(sessions_dir)
            if row.get("pid") == pid and row.get("sessionId")]
    sids = sids[:1] or sorted(Path(name).stem for name in fresh)
    return [(sid, projects / f"{sid}.jsonl") for sid in sids]


def after_spawn(old_sid: str, pid: int, fresh: list[str], projects: Path, *, env,
                disarm=None, S: dict | None = None, claude: str | None = None,
                sessions_dir: Path | None = None) -> None:
    """`handoff.spawn` 驗到新逐字稿之後。`disarm` 注入而 `S` 沒注入＝呼叫端在隔離測試裡，
    不得碰真排程器（同 `park_register.ensure_sentinel` 的圍籬）⇒ 只卸舊。"""
    if disarm is not None and S is None:
        disarm(old_sid)
        return
    targets = new_targets(pid, fresh, projects, sessions_dir)
    relay(old_sid, targets, env=env, disarm=disarm, claude=claude, S=S)


def after_ack(pkg, acker: str, env=None, *, projects_dir: Path | None = None,
              S: dict | None = None, disarm=None) -> bool:
    """手動開窗接手者 `--ack` 當下補武裝（重跑冪等）。回有沒有卸舊。沒有 acker 的逐字稿
    就什麼都不做：沒有它哨兵無從巡邏，舊哨兵原樣保留。任何例外只出聲，不改 ack 的 rc。"""
    env = os.environ if env is None else env
    try:
        old = handoff._sid_of(Path(pkg))
        if not acker or acker == old:
            return False
        projects = projects_dir or handoff._project_dir(handoff.repo_of(pkg))
        transcript = Path(projects) / f"{acker}.jsonl"
        if transcript.is_file():
            return relay(old, [(acker, transcript)], env=env, S=S, disarm=disarm)
    except Exception as exc:  # noqa: BLE001 — ack 已成功
        print(f"⚠️ ack 後哨兵接力失敗（不影響接手）：{type(exc).__name__}: {exc}",
              file=sys.stderr)
    return False


def walled_successor(sid: str) -> str:
    """`sid` 的工作已交給哪個「撞牆、還沒能 ack」的新窗（`walled_handover` 痕跡；沒有回空字串）。
    收舊窗、重試排程、舊哨兵讓路、maybe_arm 共用的同一份「已交出」事實。"""
    rows = [r for r in _rows("walled_handover") if r.get("sid") == sid]
    return str(rows[-1].get("new") or "") if rows else ""


def handed_over(sid: str, *, env=None, base: Path | None = None,
                S: dict | None = None) -> dict | None:
    """哨兵巡邏用：`sid` 的交接包已被**別的** session ack（或交給撞牆的新窗）且對方哨兵存在 ⇒
    回「已接手」判決
    （同 `switch.stale_verdict` 形狀），舊哨兵自我解除；不必等 24h 閒置。量不到一律 `None`。"""
    from . import oldwin, seal  # noqa: PLC0415 — lazy

    try:
        walled = walled_successor(sid)
        for row in reversed(handoff.list_handoffs(base, None, os.environ if env is None else env)):
            if row["sid"] != sid or (row["state"] != "acked" and not walled):
                continue
            if row["state"] != "acked" and oldwin.vetoed(row["path"]):
                continue  # 掌舵者「留：」保留舊窗 ⇒ 舊哨兵照常
            other = str(seal.acker_sid(row["path"]) or "") if row["state"] == "acked" else walled
            if not other or other == sid:
                continue
            jobs = _backend(S or {}).list_jobs(_task(other))
            if jobs and _task(other) in jobs:
                return {"action": "disarm", "at": None, "state": "superseded",
                        "superseded_by": other, "clear_halt": True,
                        "reason": f"本 session 已交棒給 {other[:8]} 且對方哨兵存在 ⇒ 自我解除"}
    except Exception:  # noqa: BLE001 — 量不到≠已接手
        return None
    return None


def _is_wall(event: dict) -> bool:
    """結構確認的額度牆或字面自帶 `resets`：暫時性限流不得睡到週重置，也不得收舊窗。"""
    return bool(event.get("wall") or "resets" in str(event.get("text") or "").lower())


def observe_limit(event: dict | None) -> dict | None:
    """撞線事件的兩項處置：字面認不得 ⇒ 落一列 `limit_wording_unknown`（同一筆只落一次）；
    重置時刻記錄與字面都給不出 ⇒ 向用量快取／端點要（`probe-verbatim`），仍無就原樣。"""
    import quota_limits  # noqa: PLC0415 — lazy
    import quota_meter  # noqa: PLC0415 — lazy

    if not event or event.get("kind") != quota_limits.LIMIT_SESSION:
        return event
    stamp = str(event.get("timestamp") or "")
    if event.get("wording_known") is False:
        _trace_once("limit_wording_unknown", "event_at", stamp,
                    text=str(event.get("text") or "")[:160])
    try:
        anchor = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return event
    if _is_wall(event) and quota_limits.event_reset_at(event, anchor) is None:
        when = (quota_limits.fallback_reset_at(quota_meter.read_cache(), anchor)
                or quota_limits.fallback_reset_at(quota_meter.refresh(), anchor))
        if when:
            return {**event, "resets_at": when.isoformat(), "reset_source": "probe-verbatim"}
    return event


def _rows(name: str) -> list[dict]:
    path = switch.endurance_env.trace_dir() / "autosdd_session_switch.jsonl"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        found = [json.loads(line) for line in lines if name in line]
    except (OSError, ValueError):
        return []
    return [row for row in found if row.get("event") == name]


def _trace_once(name: str, key: str, value: str, **fields) -> None:
    if not any(row.get(key) == value for row in _rows(name)):
        switch.trace(name, **{key: value}, **fields)


def _unacked_predecessor(sid: str, env) -> tuple[str, Path] | None:
    """`sid` 是哪一次交棒開出來、而且還沒人 ack：回 `(舊 sid, 交接包)`。只認「恰好開出這一個」
    的 `sentinel_relayed` 痕跡（認不準就不動舊窗），且它是舊 sid 最後一次交棒——較早的接班者
    已被取代，不得拿新交接包收窗或搶回 `walled_handover`（OI-20261223-019）。"""
    relayed = _rows("sentinel_relayed")
    olds = [str(r.get("sid")) for r in relayed if r.get("new") == [sid]]
    if not olds or olds[-1] == sid:
        return None
    if [r for r in relayed if r.get("sid") == olds[-1]][-1].get("new") != [sid]:
        return None
    packages = [r for r in handoff.list_handoffs(None, None, env) if r["sid"] == olds[-1]]
    if not packages or packages[-1]["state"] == "acked":
        return None
    return olds[-1], Path(packages[-1]["path"])


def on_patrol_event(sid: str, event: dict | None, transcript: Path, *, env=None,
                    closer=None) -> dict | None:
    """哨兵巡邏拿到未處理撞線事件時：`observe_limit`；若本 session 是交棒開出、撞了可等待的
    牆、還沒 ack（ack 要跑指令，撞牆後跑不了），舊視窗若也在等自動續接，重置時兩邊都會動
    ⇒ 視同已交棒，舊窗其餘安全條件全成立才關。關不掉下次巡邏再試；任何例外只出聲。"""
    event = observe_limit(event)
    if not sid or not event or event.get("kind") != "quota_session" or not _is_wall(event):
        return event
    try:
        env = dict(os.environ if env is None else env)
        found = _unacked_predecessor(sid, env)
        if found:
            from . import oldwin  # noqa: PLC0415 — lazy

            if not oldwin.vetoed(found[1]) and walled_successor(found[0]) != sid:
                switch.trace("walled_handover", sid=found[0], new=sid)
            done_events = ("oldwin_closed_successor_walled", "oldwin_walled_successor_no_window")
            if any(r.get("sid") == found[0] for n in done_events for r in _rows(n)):
                return event  # 舊窗已收掉（或永遠認不到）：只更新接班者，不再收

            # 排程 tick 自帶 AUTOSDD_UNATTENDED（擋無人看管的模型回合），這裡是確定性判準
            env.pop(handoff.UNATTENDED_ENV, None)
            done = (closer or oldwin.close_walled_predecessor)(
                found[0], sid, found[1], env=env, new_transcript=transcript)
            if done.get("closed"):
                switch.trace("oldwin_closed_successor_walled", sid=found[0], new=sid)
            elif done.get("reason") == "identity_unverified":  # 認不到舊窗＝永遠關不掉，不重試
                switch.trace("oldwin_walled_successor_no_window", sid=found[0], new=sid)
    except Exception as exc:  # noqa: BLE001 — 巡邏本業（排重置）不得被這裡拖垮
        print(f"⚠️ 撞牆新窗的舊視窗收尾失敗：{type(exc).__name__}: {exc}", file=sys.stderr)
    return event
