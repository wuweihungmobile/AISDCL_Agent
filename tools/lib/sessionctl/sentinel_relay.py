"""交棒時的哨兵接力（ADR-XPLAT-004 §2.20；REQ-CTL-61～63）。

不變式＝**先武裝新的、驗到 NextRunTime，才卸舊的**，任何時刻至少有一支哨兵。
WHY（2026-12-18 10:45）：交棒當下就卸了舊哨兵，新視窗要累積 24 回合才武裝，62 秒後撞週額度牆
⇒ 重置時刻沒有任何排程。交棒本身就證明有工作 ⇒ 新 session 立刻武裝。

三個呼叫點：`handoff.spawn`（spawn／Stop 備援／forward／park FRESH 都走它）、`handoff --ack`
（`ackhook.summarize_and_gc`，手動開窗接手）、哨兵巡邏的「已交棒」判準（`handed_over`）。
武裝不成立（拿不到憑證）＝**保留舊哨兵**並出聲，不靜默。
"""
from __future__ import annotations

import os
import sys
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
                disarm=None, arm=None, claude: str | None = None,
                sessions_dir: Path | None = None) -> None:
    """`handoff.spawn` 驗到新逐字稿之後。`disarm` 注入而 `arm` 沒注入＝呼叫端在隔離測試裡，
    不得碰真排程器（同 `park_register.ensure_sentinel` 的圍籬）⇒ 只卸舊。"""
    if disarm is not None and arm is None:
        disarm(old_sid)
        return
    targets = new_targets(pid, fresh, projects, sessions_dir)
    S = {"arm_sentinel": arm} if arm is not None else None
    relay(old_sid, targets, env=env, disarm=disarm, claude=claude, S=S)


def after_ack(pkg, acker: str, env=None, *, projects_dir: Path | None = None,
              S: dict | None = None, disarm=None) -> None:
    """手動開窗接手者 `--ack` 當下補武裝（spawn 開的窗重跑一次是冪等的）。沒有 acker 的逐字稿
    就什麼都不做：沒有它哨兵無從巡邏，舊哨兵原樣保留。任何例外只出聲，不改 ack 的 rc。"""
    env = os.environ if env is None else env
    try:
        old = handoff._sid_of(Path(pkg))
        if not acker or acker == old:
            return
        projects = projects_dir or handoff._project_dir(handoff.repo_of(pkg))
        transcript = Path(projects) / f"{acker}.jsonl"
        if transcript.is_file():
            relay(old, [(acker, transcript)], env=env, S=S, disarm=disarm)
    except Exception as exc:  # noqa: BLE001 — ack 已成功
        print(f"⚠️ ack 後哨兵接力失敗（不影響接手）：{type(exc).__name__}: {exc}",
              file=sys.stderr)


def handed_over(sid: str, *, env=None, base: Path | None = None,
                S: dict | None = None) -> dict | None:
    """哨兵巡邏用：`sid` 的交接包已被**別的** session ack 且對方的哨兵存在 ⇒ 回「已接手」判決
    （同 `switch.stale_verdict` 形狀），舊哨兵自我解除；不必等 24h 閒置。量不到一律 `None`。"""
    from . import seal  # noqa: PLC0415 — lazy

    try:
        for row in reversed(handoff.list_handoffs(base, None, os.environ if env is None else env)):
            if row["sid"] != sid or row["state"] != "acked":
                continue
            other = str(seal.acker_sid(row["path"]) or "")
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
