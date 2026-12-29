"""沒有主視窗時，哨兵／`-Once`／park／開窗怎麼收場（NMA R2～R6；OI-20261229-003）。

事故（2026-12-29）：人親手關掉視窗，69 小時後哨兵仍把 41 萬 token 的舊 session 用無頭
`claude -p -r` 叫醒，11 分鐘燒掉五小時窗 21%，停掉之後 4 秒又把自己排回來。

本檔只做「問一次、收場」，「人關的」判準住 `lost_window.human_closed`（不另抄）：
· `retire_if_human_closed`：`crashguard.planner_tick` 在兩種 tick 進 body 之前問 ⇒ 寫終態、清 halt、
  取消 park、拆排程、留交接、痕跡一筆。
· `hold_probe_without_main`：`--resume-tick` 要花探測之前問——無人啟動的門關著就不探測：主視窗在 ⇒
  掛回巡邏；主視窗不在且剛當掉的接回也沒指望 ⇒ 機械層交接＋通知一次＋退場。門開著回 None。
· `resume_refusal`：無人續跑起 `claude -p` 之前（門、人關的、本 sid 有活視窗）。
· `park_refusal`：park 到點開窗之前——要有原主視窗活著才開。

`planner` 參數＝`session_resume_planner` 模組本身（排程叫起的 `__main__`，此處不重新 import）。
交接落在 handback 目錄，下次開 Claude 時 SessionStart 會出聲；同一事件鍵只寫一次。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import unattended_authz

EV_CLOSED = "sentinel_closed_by_human"
EV_ABSENT = "sentinel_no_main_window"
EV_HELD = "probe_held_main_window_present"
_HANDBACK_TAIL = "no_main_window"
_WHY_TEXT = {
    EV_CLOSED: "主控視窗是你（或指令、`sessionctl stop`）關掉的，之後的自動叫醒全部取消。",
    EV_ABSENT: "額度已經回來，但主控視窗不在、也接不回來；不會自己起無人視窗。",
}


def human_closed(sid: str) -> str | None:
    """扁平檔（`relay_machine`、`quota_escalation`）經注入取用的「人關的」判準；本體不另抄。"""
    from . import lost_window  # noqa: PLC0415

    return lost_window.human_closed(sid)


def retire_if_human_closed(planner, args, plan: Path, log: Path, *,
                           S: dict | None = None) -> int | None:
    """命中回 rc（已收乾淨）；沒事回 None。"""
    from . import lost_window, lost_window_facts  # noqa: PLC0415

    sid = plan.stem.removeprefix(planner.PLAN_PREFIX)
    why = lost_window.human_closed(sid, S=S)
    if why is None:
        return None
    key = f"closed:{lost_window_facts.read_marker(sid).get('at')}"
    return retire(planner, args, plan, log, sid, EV_CLOSED, why, key)


def window_alive(sid: str, *, S: dict | None = None) -> bool:
    """本 sid 有沒有活著的互動視窗行程（`sdk-cli` 無頭不算）。量不到（非 Windows）＝沒有。"""
    from . import procstop  # noqa: PLC0415

    S = S or {}
    live = procstop.live_windows_of(sid, folder=S.get("sessions_dir"),
                                    created_of=S.get("created_of"))
    return any(w.get("entrypoint") != "sdk-cli" for w in live)


def resume_refusal(sid: str, *, S: dict | None = None) -> str | None:
    """無人續跑起 `claude -p` 之前的拒絕原因；None＝放行。"""
    from . import lost_window, procstop  # noqa: PLC0415

    S = S or {}
    if why := unattended_authz.headless_autostart_refusal():
        return why
    if why := lost_window.human_closed(sid, S=S):
        return why
    if procstop.live_windows_of(sid, folder=S.get("sessions_dir"), created_of=S.get("created_of")):
        return "本 session 已有活視窗（不雙開）"
    return None


def refused_spawn(sid: str) -> bool:
    """自動續開原 session 之前：人關的 ⇒ 印手動做法並回 True（`park_cli.spawn_resume` 用）。"""
    from . import lost_window  # noqa: PLC0415

    why = lost_window.human_closed(sid)
    if why is None:
        return False
    print(f"❌ 不自動續跑：{why}。手動做法：在 repo 根執行 `claude -r {sid}`。", file=sys.stderr)
    return True


def park_refusal(sid: str, *, S: dict | None = None,
                 closed_by_us: bool = False) -> tuple[str, str] | None:
    """park 能不能開接手視窗：能 ⇒ None；否則 `(標記終態, 原因)`。`closed_by_us`＝呼叫端剛依
    卡死處置自己關了舊窗，此時只查人關。"""
    from . import lost_window  # noqa: PLC0415

    if why := lost_window.human_closed(sid, S=S):
        return "cancelled", why
    if not closed_by_us and not window_alive(sid, S=S):
        return "failed", "main_window_gone"
    return None


def close_park_refused(sid: str, pkg, marker: dict, status: str, why: str, *, attempts=None,
                       env=None, notify=None, repo=None) -> None:
    """park 到點／哨兵接手被拒的唯一收場：標記落終態（帶 `takeover`，哨兵不再重接、不重複通知）
    ＋通知；零 spawn。"""
    from . import park  # noqa: PLC0415

    park.write_marker(dict(marker, status=status, outcome={
        "at": datetime.now().astimezone().isoformat(), "event": why, "detail": "{}",
        "attempts": list(attempts or []), "takeover": f"refused:{why}"}))
    notify_park_refused(sid, pkg, marker, status, why, env=env, notify=notify, repo=repo)


def notify_park_refused(sid: str, pkg, marker: dict, status: str, why: str, *, env=None,
                        notify=None, repo=None) -> None:
    """只通知：park 到點沒有開窗（人關的不吵——他自己知道）。"""
    write_handback(sid, EV_CLOSED if status == "cancelled" else EV_ABSENT, why,
                   f"park:{marker.get('fire_at')}", None)
    if status == "cancelled":
        return
    from . import park_announce  # noqa: PLC0415

    park_announce.announce(
        sid, pkg, marker, [], env=env, notify=notify, repo=repo, tail="park_no_main_window",
        title="park 到點：主控視窗不在，沒有開接手視窗",
        body=(f"session {sid[:8]} 的主視窗已不在（{why}）；要接手請手動："
              f"python tools/sessionctl.py handoff --spawn {pkg}"),
        handback_text=(f"## 做了什麼\npark 到點時主控視窗不在（{why}），依規定不自己開窗。\n\n"
                       f"## 下一步指令\n`python tools/sessionctl.py handoff --spawn {pkg}`，"
                       f"或 `claude -r {sid}`。\n"))


def _present(planner, sid: str, transcript: Path, now: datetime, S: dict) -> bool:
    """主視窗在不在。非 Windows 量不到判活 ⇒ 改看對話靜止是否未達哨兵閒置門檻。"""
    from . import lost_window_facts  # noqa: PLC0415

    if window_alive(sid, S=S):
        return True
    platform = S.get("platform") or sys.platform
    if platform == "win32" and lost_window_facts.registry_readable(S.get("sessions_dir")):
        return False
    import transcript_activity  # noqa: PLC0415

    idle = transcript_activity.conversation_view(transcript, now)[0]
    return idle is not None and idle < planner.SENTINEL_IDLE_SECONDS


def hold_probe_without_main(planner, args, state: dict, plan: Path, log: Path, *,
                            S: dict | None = None) -> int | None:
    """門開著回 None；關著則不探測、不起任何 `claude`，回 rc。"""
    if unattended_authz.headless_autostart_refusal() is None:
        return None
    from . import lost_window  # noqa: PLC0415

    S = dict(S or {})
    sid = str(state.get("session_id") or "")
    raw = str(state.get("transcript") or "")
    transcript = Path(raw) if raw else planner.resolve_transcript(sid)
    now = (S.get("clock") or (lambda: datetime.now().astimezone()))()
    if transcript is not None and _present(planner, sid, transcript, now, S):
        return _patrol_again(planner, args, state, plan, log, transcript, EV_HELD)
    if (transcript is not None and transcript.is_file()
            and lost_window.still_recoverable(sid, transcript, os.environ, now, S)):
        return _patrol_again(planner, args, state, plan, log, transcript, "probe_held_recoverable")
    key = f"absent:{state.get('reset_at') or state.get('handled_through') or ''}"
    return retire(planner, args, plan, log, sid, EV_ABSENT, "no_main_window", key,
                  transcript=transcript, S=S)


def _patrol_again(planner, args, state: dict, plan: Path, log: Path, transcript: Path,
                  event: str) -> int:
    """主視窗在（或還接得回來）：不探測，回到零 token 巡邏。"""
    state.update(state="patrolling", **planner._cleared_credentials())  # noqa: SLF001
    planner._write_relay_best_effort(plan, state)  # noqa: SLF001
    task = str(state.get("task_name") or "")
    if task and task != planner.sentinel_task_name(str(state.get("session_id") or "")):
        planner._schtasks_remove(task)  # noqa: SLF001 — 續航排程讓位給哨兵
    args.task_name = planner.DEFAULT_TASK_NAME
    rc = planner._arm_sentinel(args, transcript, plan)  # noqa: SLF001
    planner.append_log(log, event, rearm_rc=rc)
    return rc


def retire(planner, args, plan: Path, log: Path, sid: str, event: str, why: str, key: str, *,
           transcript: Path | None = None, S: dict | None = None) -> int:
    """收場：拆排程 → 終態 → 清 halt →（人關的）取消 park →（不在）機械層交接與通知 → 痕跡。"""
    planner._schtasks_remove(args.task_name)  # noqa: SLF001 — 本次叫起我的那支，先拆
    state = None
    try:
        state = planner.parse_relay(plan.read_text(encoding="utf-8")) if plan.is_file() else None
    except (OSError, ValueError):
        pass
    if state is not None:
        state.update(state="disarmed", closed_reason=why,
                     **planner._cleared_credentials())  # noqa: SLF001
        planner._write_relay_best_effort(plan, state)  # noqa: SLF001
    cleared, park_rc = _clear_side_state(sid, why, cancel_park=event == EV_CLOSED)
    removed = remove_jobs(planner, sid, state)
    handback = write_handback(sid, event, why, key, state)
    if event == EV_ABSENT and transcript is not None and transcript.is_file():
        _announce_absent(sid, transcript, handback, S or {})
    planner.append_log(log, event, why=why, cleared_halt=cleared, park_rc=park_rc,
                       removed=removed, handback=str(handback or ""))
    print(f"哨兵收場（{event}）：{why}")
    return 0


def _announce_absent(sid: str, transcript: Path, handback: Path | None, S: dict) -> None:
    """機械層交接包＋佇列通知（同一事件只會走到一次：之後哨兵已拆）。通知沿用同一份交接檔
    （不另寫第二份）。失敗不得擋收場。"""
    from . import handoff, lost_window, park_announce, switch  # noqa: PLC0415

    try:
        repo = S.get("repo") or lost_window._REPO  # noqa: SLF001
        pkg = (S.get("ensure") or handoff.ensure_mechanical)(sid, transcript, env=os.environ,
                                                             repo=repo)
        text = handback.read_text(encoding="utf-8") if handback else None
        park_announce.announce(
            sid, pkg, {}, [], env=os.environ, notify=S.get("notify"), repo=repo,
            tail=_HANDBACK_TAIL, handback_text=text and f"{text}交接包：{pkg}\n",
            title="主控視窗不在（不自動開窗）",
            body=f"session {sid[:8]} 撞線後額度回來了，但主視窗不在；要接手請手動開。")
    except Exception as exc:  # noqa: BLE001
        switch.trace("no_main_window_notify_failed", sid=sid, error=type(exc).__name__)

def _clear_side_state(sid: str, why: str, *, cancel_park: bool) -> tuple[bool, int | None]:
    import sentinel_lifecycle_arm  # noqa: PLC0415

    from . import park, park_cli, switch  # noqa: PLC0415

    cleared, park_rc = False, None
    try:
        cleared = bool(sentinel_lifecycle_arm.clear_halt_marker(sid))
    except Exception:  # noqa: BLE001 — 清不掉不得擋收場
        pass
    if cancel_park:
        try:
            marker = park.read_marker(sid)
            if marker is not None and marker.get("status") == "armed":
                park_rc = park_cli.cancel_marker(sid, event=why)
        except Exception as exc:  # noqa: BLE001
            switch.trace("park_cancel_failed", sid=sid, error=type(exc).__name__)
    return cleared, park_rc


def remove_jobs(planner, sid: str, state: dict | None) -> list[str]:
    """拆本 sid 的其餘哨兵／續航排程（只動排程器現在列得出來的；量不到＝照名字都拆）。"""
    import schedule_backend  # noqa: PLC0415

    wanted = {planner.sentinel_task_name(sid), planner.resume_task_name(sid),
              str((state or {}).get("task_name") or "")} - {""}
    listed = schedule_backend.select().list_jobs("AutoSDD_")
    removed = sorted(wanted if listed is None else wanted & set(listed))
    for name in removed:
        planner._schtasks_remove(name)  # noqa: SLF001
    return removed


def write_handback(sid: str, event: str, why: str, key: str, state: dict | None) -> Path | None:
    """寫一份交接；同一事件鍵已寫過就不重寫（不重複通知）。寫不進去回 None。"""
    import resume_route  # noqa: PLC0415

    marker = f"事件鍵：{key}"
    try:
        path = resume_route.handback_report(f"{sid}_{_HANDBACK_TAIL}")
        if path.is_file() and marker in path.read_text(encoding="utf-8", errors="replace"):
            return path
        plan_line = str((state or {}).get("plan_path") or "")
        body = (f"## 做了什麼\n{_WHY_TEXT[event]}（{why}）\n\n"
                f"## 卡在哪\nsession {sid} 的自動喚醒已停；"
                f"任務書 {plan_line or '（無）'}。{marker}\n\n"
                f"## 下一步指令\n要接著做就在 repo 根執行 `claude -r {sid}`。\n")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="\n")
        path.with_suffix(".ack").unlink(missing_ok=True)  # 新事件：下次開場再出聲
        return path
    except OSError:
        return None
