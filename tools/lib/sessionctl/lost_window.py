"""主控視窗意外消失 ⇒ 哨兵看得出來並自動接回（PRD §4.5.16；ADR-XPLAT-004；OI-20261226-019）。

判定是純函式 `decide()`（逐條證據、第一個不成立的條件就回原因代號；看不懂就不接手）：
曾經活著 → 現在不在 → 不是人關的 → 沒有別人接手 → 有事沒做完 → 沒有別的活視窗 → 對話已靜止
→ 額度准。事實蒐集與落盤住 `lost_window_facts.py`。
動作走 RESUME（`claude -r <sid>`，原上下文最完整）；開不起來才以機械層交接包走 FRESH。
呼叫點：`park_takeover.on_patrol`（哨兵每次巡邏）。任何例外只留痕跡，不得讓巡邏死掉。
已否決：只看逐字稿靜止秒數（事故當天誤判三次）、`.claude.json` 的 lastSessionId、直接走 FRESH。
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import lost_window_facts as facts

QUIET_SECONDS = 120.0
HUMAN_AWAY_SECONDS = 120.0  # 收尾當下超過這麼久沒人動鍵盤滑鼠 ⇒ 不是人關的
#: NODISPATCH 只限制派代理、主控自己能繼續做；它可能持續好幾天，等它的話哨兵會先因閒置解除。
RESUMABLE = ("CONTINUE", "NODISPATCH")
MAX_FAILURES = 3  # 同一次死亡開窗失敗幾次後告警停手
MAX_RESUMES_PER_DAY = 3  # 接回來又立刻死掉的迴圈上限
RECENT_DEATH_SECONDS = 2700.0  # 三個巡邏間隔內看到它還活著，才算「剛當掉」
#: 「只通知、不開窗」的理由（有事沒做完但主視窗早就不在或重開過機）。
NOTIFY_ONLY_SKIPS = ("death_time_unknown", "boot_unknown", "rebooted", "stale_death")
RESUME_OFF_ENV = "AUTOSDD_RESUME_OFF"
EV_SKIPPED, EV_RESUMED = "lost_window_skipped", "lost_window_resumed"
EV_FAILED, EV_GAVE_UP = "lost_window_failed", "lost_window_gave_up"
_REPO = Path(__file__).resolve().parents[3]


@dataclass
class Facts:
    """`decide` 的全部輸入。`thunk` 欄位在走到那一步才取值（取值有成本或副作用）。"""

    registry_ok: bool
    live: list  # 本 sid 目前活著的視窗（任何 entrypoint）
    incarnation: dict | None  # 曾經活著的最新一代
    marker: dict  # SessionStart／SessionEnd 紀錄
    boot: float | None
    handled: Callable[[], str]  # 已被別人接手的原因代號；空＝沒有
    pending: Callable[[], list]  # 沒做完的事（`代號` 字串列）
    others: Callable[[], list]  # 同專案別的活視窗
    quiet: Callable[[], float | None]  # 對話靜止秒數
    ruling: Callable[[], str]  # 額度判決動作
    unmeasurable: bool = False  # 這台機器／這個行程量不到判活
    now: float | None = None  # 判定時刻（epoch）；缺席＝現在


def end_verdict(marker: dict, start: float) -> str:
    """人關的回原因代號；意外回空字串。`start`＝死掉那一代的行程建立時刻（epoch）。

    有本代的結束紀錄時：人關原因 ⇒ 人關；收尾時超過 `HUMAN_AWAY_SECONDS` 沒人動鍵鼠 ⇒ 意外；
    其他（含量不到閒置秒數）⇒ 人關（分不出來往「不自動開窗」倒；NMA 2026-12-29）。「重開機過＝意外」
    已刪：人自己關機時剛動過滑鼠，卻會被判成意外。"""
    ended = marker.get("at")
    if isinstance(ended, (int, float)) and ended >= start:
        reason = str(marker.get("reason"))
        away = marker.get("idle_s")
        if reason not in facts.END_HUMAN and isinstance(away, (int, float)) \
                and away >= HUMAN_AWAY_SECONDS:
            return ""  # 沒人在電腦前（終端機掛掉、半夜自動重開機）
        return f"closed_by_human:{reason}"
    begun = marker.get("started_at")
    if not (isinstance(begun, (int, float)) and begun >= start - facts._START_SKEW_SECONDS):  # noqa: SLF001
        return "end_hook_unproven"  # 這一代沒有 hook 接線的證據 ⇒ 分不出人關的還是被砍的
    return ""

def human_closed(sid: str, *, S: dict | None = None) -> str | None:
    """本 sid 的主視窗是不是**人關掉的**（NMA R2 唯一判準家，OI-20261229-003）：命中回
    `closed_by_human:<原因>`，其餘回 None。tick 入口、掛排程、park 到點、開窗都問這一支，不得另抄。

    · 還有活視窗（重開了）⇒ None；沒看過它活著時以 hook 起始紀錄當下界；
    · 沒有 SessionEnd 紀錄（被砍、當掉）⇒ None（那是意外，走接回路）；
    · 任何讀取例外 ⇒ None（量不到不宣稱人關的；無人啟動門與「要有主視窗才開窗」兜住）。"""
    S = S or {}
    try:
        from claude_session_registry import registry_rows  # noqa: PLC0415

        from . import procstop  # noqa: PLC0415

        marker = facts.read_marker(sid)
        if not isinstance(marker.get("at"), (int, float)):
            return None
        folder = S.get("sessions_dir")
        created_of = S.get("created_of") or procstop.created_filetime
        if procstop.live_windows_of(sid, folder=folder, created_of=created_of):
            return None
        seen = facts.last_incarnation(sid, facts.read_state(sid), registry_rows(folder))
        start = facts.start_epoch(seen["procStart"]) if seen else marker.get("started_at")
        why = end_verdict(marker, start if isinstance(start, (int, float)) else 0.0)
        return why if why.startswith("closed_by_human") else None
    except Exception:  # noqa: BLE001 — 判準壞掉不得讓巡邏死掉
        return None


def _not_fresh_death(f: Facts) -> str:
    """只接回「剛當掉」的主視窗（NMA P6）：最後一次看到它活著在 45 分鐘內、之後沒重開機。
    任一量不到 ⇒ 也不接（只通知）。"""
    seen = (f.incarnation or {}).get("seen_at")
    if not isinstance(seen, (int, float)):
        return "death_time_unknown"
    if f.boot is None:
        return "boot_unknown"
    if f.boot > seen:
        return "rebooted"
    now = time.time() if f.now is None else f.now
    return "stale_death" if now - seen > RECENT_DEATH_SECONDS else ""


def decide(f: Facts) -> tuple[str, str, list]:
    """回 `(act, reason, pending)`；`act`＝`alive`｜`skip`｜`resume`。"""
    if not f.registry_ok:
        return "skip", "registry_unreadable", []
    if f.unmeasurable:
        return "skip", "liveness_unmeasurable", []
    if f.live:
        return ("alive", "", []) if any(w.get("entrypoint") == "cli" for w in f.live) \
            else ("skip", "another_driver", [])
    if f.incarnation is None:
        return "skip", "never_seen", []
    start = facts.start_epoch(f.incarnation.get("procStart"))
    if start is None:
        return "skip", "never_seen", []
    if why := end_verdict(f.marker, start):
        return "skip", why, []
    if why := f.handled():
        return "skip", why, []
    pending = f.pending()
    if not pending:
        return "skip", "nothing_pending", []
    if why := _not_fresh_death(f):
        return "skip", why, pending
    if f.others():
        return "skip", "other_window", pending
    quiet = f.quiet()
    if quiet is None or quiet < QUIET_SECONDS:
        return "skip", "not_quiet", pending
    if f.ruling() not in RESUMABLE:
        return "skip", "quota", pending
    return "resume", "lost", pending


def _handled(sid: str, transcript: Path, env, now: datetime) -> str:
    from . import park, seal, sentinel_relay  # noqa: PLC0415

    if seal.wake_package(sid, env, transcript) is not None:
        return "handed_over_or_sealed"
    if sentinel_relay.handed_over(sid):
        return "handed_over_or_sealed"
    marker = park.read_marker(sid)
    if marker is None or marker.get("status") not in ("armed", "failed"):
        return ""
    until = marker.get("valid_until")
    try:
        if until and now > datetime.fromisoformat(str(until).replace("Z", "+00:00")):
            return ""
    except (TypeError, ValueError):
        pass
    return "parked"


def _has_backlog(sid: str, transcript: Path, env, now: datetime, S: dict) -> bool:
    """有沒有可自主做的積壓。只用純判準 `judge`：`wake_verdict` 會記帳，跳過幾次就把次數吃光。"""
    from . import idlework  # noqa: PLC0415

    items = (S.get("backlog") or (lambda: idlework.fetch_backlog(env, sid=sid)))()
    if not items:
        return False
    ruling = idlework._ruling(sid, transcript, None, S.get("idle_ruling"), "Stop")  # noqa: SLF001
    return idlework.judge(sid, transcript, items, ruling, env, now=now).kind == "work"


def _pending(sid: str, transcript: Path, env, now: datetime, S: dict) -> list[str]:
    from . import oldwin  # noqa: PLC0415

    stamp = now.timestamp()
    out = [f"agent:{a['id']}" for a in facts.open_agents(sid, transcript, env, stamp)]
    out += [f"shell:{tid}" for tid in oldwin.bg_shells(transcript)[0]]
    if why := facts.midturn(transcript):
        out.append(f"midturn:{why}")
    if not out and _has_backlog(sid, transcript, env, now, S):
        out.append("backlog")
    return out


def gather(sid: str, transcript: Path | None, env, now: datetime, S: dict) -> Facts:
    import proc_identity  # noqa: PLC0415
    from claude_session_registry import registry_rows  # noqa: PLC0415

    from . import procstop  # noqa: PLC0415

    folder = S.get("sessions_dir")
    created_of = S.get("created_of") or procstop.created_filetime
    rows = registry_rows(folder)
    live = procstop.live_windows_of(sid, folder=folder, created_of=created_of)
    state = facts.read_state(sid)
    incarnation = facts.last_incarnation(sid, state, rows)
    stamp = now.timestamp()
    pid_alive = S.get("pid_alive") or proc_identity.pid_alive

    def quiet() -> float | None:
        import transcript_activity  # noqa: PLC0415

        return transcript_activity.conversation_view(transcript, now)[0]

    def ruling() -> str:
        if S.get("quota"):
            return S["quota"]()
        from . import ruling_io  # noqa: PLC0415

        return ruling_io.cached(sid, transcript, now=now).ruling.action

    def others() -> list:
        roots = [S.get("repo") or _REPO, (incarnation or {}).get("cwd")]
        return facts.other_windows(sid, rows, roots, transcript.parent, created_of, pid_alive)

    def handled() -> str:
        recent = [t for t in state["resumes"] if stamp - t < 86400]
        if len(recent) >= MAX_RESUMES_PER_DAY:
            return "resume_loop"
        return _handled(sid, transcript, env, now)

    return Facts(
        registry_ok=facts.registry_readable(folder), live=live, incarnation=incarnation,
        marker=facts.read_marker(sid), boot=(S.get("boot") or facts.boot_time)(),
        handled=handled, pending=lambda: _pending(sid, transcript, env, now, S),
        others=others, quiet=quiet, ruling=ruling, now=stamp,
        unmeasurable=facts.unmeasurable(sid, rows, S.get("platform") or sys.platform, created_of,
                                        pid_alive))


def _key(incarnation: dict) -> str:
    return f"{incarnation.get('pid')}:{incarnation.get('procStart')}"


#: 這些「這次不接」之後還可能成功，哨兵不能因此退場（仍受 45 分鐘「剛當掉」上限約束）。
RETRY_SKIPS = ("not_quiet", "quota", "other_window")


def still_recoverable(sid: str, transcript: Path, env, now: datetime,
                      S: dict | None = None) -> bool:
    """主視窗不在、但意外接回（或 park）之後還可能把它開回來 ⇒ True。判定沿用 `decide`。
    量不到（例外、或視窗三態為 `unknown`）⇒ True：寧可多巡一次（零 token），不提早退場。"""
    from . import no_main_window  # noqa: PLC0415 — lazy：反向呼叫本檔

    try:
        if no_main_window.window_state(sid, S=S) != no_main_window.GONE:
            return True
        f = gather(sid, transcript, env, now, dict(S or {}))
        act, reason, _pending_list = decide(f)
        if act == "skip":
            return reason in RETRY_SKIPS
        if act != "resume":
            return True
        death = facts.read_state(sid)["deaths"].get(_key(f.incarnation), {})
        return not (death.get("done") or death.get("fails", 0) >= MAX_FAILURES)
    except Exception:  # noqa: BLE001
        return True


def _trace(log, event: str, sid: str, **fields) -> None:
    """痕跡兩處：session switch 稽核檔；哨兵日誌（如實寫「主控行程已不在」）。"""
    from . import switch  # noqa: PLC0415

    switch.trace(event, sid=sid, **fields)
    try:
        with Path(log).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(
                {"event": event, "at": datetime.now().astimezone().isoformat(),
                 "note": "主控行程已不在", "sid": sid, **fields}, ensure_ascii=False) + "\n")
    except (OSError, TypeError):
        pass


def _announce(sid: str, pkg, env, S: dict, title: str, body: str) -> None:
    from . import park_announce, quotawall_schema  # noqa: PLC0415

    marker = {quotawall_schema.MK_DESKTOP_NOTIFY: str(env.get("AUTOSDD_DESKTOP_NOTIFY") or "")}
    park_announce.announce(
        sid, pkg, marker, [], claude=S.get("claude"), env=env, notify=S.get("notify"),
        repo=S.get("repo") or _REPO,
        title=title, body=body, tail="lost_window",
        handback_text=f"## {title}\n{body}\n\n手動做法：在 repo 根執行 `claude -r {sid}`。\n")


def resume_prompt(sid: str, transcript: Path, died_after: float | None, pending: list, env,
                  now: datetime) -> str:
    """給接回來的主控的白話提示：何時中斷、不是人關的、哪些代理跟著斷了、先核對再做。"""
    from . import switch  # noqa: PLC0415

    seen = datetime.fromtimestamp(died_after).astimezone().strftime("%m-%d %H:%M") \
        if died_after else "不明"
    lines = []
    for agent in facts.open_agents(sid, transcript, env, now.timestamp()):
        info = facts.agent_detail(sid, agent, transcript)
        lines.append(f"{info['id']}（{info['description']}；最後工具 {info['last_tool'] or '不明'}"
                     f"；工作目錄 {info['cwd'] or '不明'}）")
    agents = "；".join(lines) or "無"
    return (f"你上一個主控視窗意外中斷了（不是使用者關的；最後一次看到它還在是 {seen}）。"
            f"跟著斷掉的背景代理：{agents}。其他未完成跡象：{'、'.join(pending)}。"
            "先核對工作樹與各代理已提交的成果，再接著做；"
            "不要用 SendMessage 續舊代理，要做就重新派。"
            f"{switch.FRESH_HARD_RULES}")


def _fill_main_layer(pkg: Path, prompt: str) -> None:
    """機械層交接包沒有主控層（主控死了）⇒ 以事實陳述補上四節，FRESH 路才過得了 finalize。"""
    from . import handoff  # noqa: PLC0415

    if handoff.finalize(pkg)[0] == 0:
        return
    head = pkg.read_text(encoding="utf-8", errors="replace").split(handoff.MAIN_MARK)[0]
    filled = ("無（主控意外中斷，沒有主控層）", "見上方機械層與中斷說明", prompt,
              "不准 --no-verify；不得 SendMessage 續舊代理", "無", "無", "無")
    body = "\n\n".join(f"{h}\n{t}" for h, t in zip(handoff.SECTIONS, filled, strict=True))
    pkg.write_text(f"{head}{handoff.MAIN_MARK}\n\n{body}\n", encoding="utf-8", newline="\n")


def _prefer_fresh(transcript: Path, env, now: datetime) -> bool:
    """冷快取且 R7 公式說開新較省 ⇒ True（不續跑原視窗）。量不到 ⇒ False（保留上下文）。"""
    from . import cachestate, costmodel, roster  # noqa: PLC0415

    try:
        scan = roster._scan(Path(transcript), False)  # noqa: SLF001
        cold = bool(cachestate.cache_state(transcript, now).get("cold"))
        return costmodel.fresh_is_cheaper(scan.get("ctx_tokens"), cold=cold, env=env,
                                          model=scan.get("model"))
    except Exception:  # noqa: BLE001
        return False


def _open_window(sid: str, transcript: Path, pkg: Path, prompt: str, env, S: dict,
                 claude, flag_from_tick: bool) -> tuple[str, int]:
    """RESUME 開窗；確定沒起來才 FRESH。回 `(走的路, rc)`；行程起來了、只是沒等到逐字稿長大（大的
    session 載入慢、確認框）＝`<路>_unconfirmed`、rc 0——那時再開一個就是兩個主控做同一份工作。"""
    import proc_identity  # noqa: PLC0415

    from . import handoff, park_cli  # noqa: PLC0415

    base, pids = S.get("runner") or handoff.build.default_runner, []

    def runner(argv, **opts):
        got = base(argv, **opts)
        pids.extend([got[2]] if got[0] == 0 and got[2] is not None else [])
        return got

    def settle(route: str, rc: int) -> tuple[str, int]:
        up = rc != 0 and any(map(S.get("pid_alive") or proc_identity.pid_alive, pids))
        return (f"{route}_unconfirmed", 0) if up else (route, rc)

    kw = {"env": env, "claude": claude, "flag_from_tick": flag_from_tick, "runner": runner,
          "platform_name": S.get("platform")}
    route, rc = "resume", 0
    if not _prefer_fresh(transcript, env, datetime.now().astimezone()):
        route, rc = settle("resume", (S.get("resume") or park_cli.spawn_resume)(
            sid, pkg, prompt=prompt, **kw))
        if rc == 0:
            return route, 0
    try:
        _fill_main_layer(pkg, prompt)
    except OSError:
        return "resume", rc
    return settle("fresh", (S.get("spawn") or handoff.spawn)(pkg, origin="lost_window", **kw))


def _act_skip(sid: str, log, state: dict, f: Facts, reason: str, pending: list, env,
              S: dict) -> None:
    from . import oldwin  # noqa: PLC0415

    _trace(log, EV_SKIPPED, sid, reason=reason, pending=pending)
    if reason in NOTIFY_ONLY_SKIPS and f.incarnation is not None:
        _notify_once(sid, state, f, pending, env, S)
    if reason != "other_window" or f.incarnation is None:
        return
    death = state["deaths"].setdefault(_key(f.incarnation), {})
    if death.get("told"):
        return
    for other in f.others():
        oldwin.notice(other["sid"], f"同專案的主控 session {sid[:8]} 行程已意外消失，它還有未完成的"
                      f"工作（{'、'.join(pending)}）。因為本視窗開著，哨兵沒有自動接回；要接手請先"
                      "核對它的工作樹與代理成果。")
    death["told"] = True
    facts.write_state(state)


def _notify_once(sid: str, state: dict, f: Facts, pending: list, env, S: dict) -> None:
    """只通知不開窗（每一代死亡一次）：寫機械層交接＋佇列通知。"""
    from . import handoff  # noqa: PLC0415

    death = state["deaths"].setdefault(_key(f.incarnation), {})
    transcript = _transcript_of(sid, env, S)
    if death.get("told") or transcript is None:
        return
    pkg = (S.get("ensure") or handoff.ensure_mechanical)(sid, transcript, env=env,
                                                        repo=S.get("repo") or _REPO)
    _announce(sid, pkg, env, S, "主控視窗早就不在（不自動開窗）",
              f"session {sid[:8]} 的行程已不在，未完成：{'、'.join(pending)}。要接手請手動開。")
    death["told"] = True
    facts.write_state(state)


def _run(sid: str, log, transcript: Path, env, S: dict, now: datetime, claude,
         flag_from_tick: bool) -> str:
    from . import handoff, park, switch  # noqa: PLC0415

    # 哨兵自己補的無人旗標不是「無人窗口」：帶著它問積壓會永遠答沒有
    view = {k: v for k, v in env.items() if not (flag_from_tick and k == park.UNATTENDED_ENV)}
    S = dict(S, claude=claude)  # `_announce` 的通知站點要用同一個執行檔過 L1
    f = gather(sid, transcript, view, now, S)
    if f.live:
        facts.observe(sid, f.live, now.timestamp())
    act, reason, pending = decide(f)
    if act == "alive":
        return "alive"
    state = facts.read_state(sid)
    if act == "skip":
        _act_skip(sid, log, state, f, reason, pending, env, S)
        return f"skipped:{reason}"
    key = _key(f.incarnation)
    death = state["deaths"].setdefault(key, {})
    if death.get("done") or death.get("fails", 0) >= MAX_FAILURES:
        reason = "already_resumed" if death.get("done") else "gave_up"
        _trace(log, EV_SKIPPED, sid, reason=reason)
        return f"skipped:{reason}"
    pkg = (S.get("ensure") or handoff.ensure_mechanical)(sid, transcript, env=env,
                                                        repo=S.get("repo") or _REPO)
    off = str(env.get(RESUME_OFF_ENV, "")).strip().lower() not in ("", "0", "false", "no")
    if switch.switch_mode(env) != "auto" or off:  # 非 Windows 早在 liveness_unmeasurable 就停了
        _trace(log, EV_SKIPPED, sid, reason="notify_only", pending=pending)
        if not death.get("told"):
            _announce(sid, pkg, env, S, "主控視窗意外消失（不自動接回）",
                      f"session {sid[:8]} 的行程已不在，未完成：{'、'.join(pending)}。")
            death["told"] = True
            facts.write_state(state)
        return "skipped:notify_only"
    prompt = resume_prompt(sid, transcript, f.incarnation.get("seen_at"), pending, env, now)
    route, rc = _open_window(sid, transcript, Path(pkg), prompt, env, S, claude, flag_from_tick)
    if rc == 0:
        death.update(done=True, route=route)
        state["resumes"] = [t for t in state["resumes"] if now.timestamp() - t < 86400]
        state["resumes"].append(now.timestamp())
        facts.write_state(state)
        _trace(log, EV_RESUMED, sid, route=route, pending=pending, pid_lost=f.incarnation["pid"])
        if route.endswith("_unconfirmed"):
            _announce(sid, pkg, env, S, "主控視窗已接回，請看一眼",
                      f"session {sid[:8]} 的視窗已開，但還沒看到它開始工作（可能在載入或等確認）。")
        return "resumed"
    death["fails"] = death.get("fails", 0) + 1
    facts.write_state(state)
    _trace(log, EV_FAILED, sid, route=route, rc=rc, fails=death["fails"])
    if death["fails"] >= MAX_FAILURES:
        _trace(log, EV_GAVE_UP, sid, fails=death["fails"])
        _announce(sid, pkg, env, S, "主控視窗意外消失，自動接回失敗",
                  f"session {sid[:8]} 連續 {MAX_FAILURES} 次開窗失敗，已停手。")
    return "failed"


def on_patrol(sid: str, log, *, env=None, S: dict | None = None, clock=None, claude=None,
              flag_from_tick: bool = False) -> str | None:
    """哨兵每次巡邏呼叫一次；回結局字串。非 UUID 形狀的 sid／沒有逐字稿／任何例外 ⇒ None 或留痕。"""
    env, S = os.environ if env is None else env, dict(S or {})
    now = (clock or (lambda: datetime.now().astimezone()))()
    try:
        transcript = _transcript_of(sid, env, S)
        if transcript is None:
            return None
        return _run(sid, log, transcript, env, S, now, claude, flag_from_tick)
    except Exception as exc:  # noqa: BLE001 — 本分支不得讓哨兵巡邏死掉
        _trace(log, EV_SKIPPED, sid, reason=f"error:{type(exc).__name__}")
        return None


def _transcript_of(sid: str, env, S: dict) -> Path | None:
    from . import park_cli  # noqa: PLC0415

    found = (S.get("transcript") or (lambda s: park_cli._find_transcript(s, env)))(sid)  # noqa: SLF001
    return Path(found) if found and Path(found).is_file() else None


def status_lines(env=None, *, S: dict | None = None, now: datetime | None = None) -> list[str]:
    """`sessionctl status`：行程已死但代理沒收尾的 sid，各一行。量不到就不列。"""
    env, S = os.environ if env is None else env, dict(S or {})
    stamp = (now or datetime.now().astimezone()).timestamp()
    out: list[str] = []
    try:
        from claude_session_registry import registry_rows  # noqa: PLC0415

        from . import procstop  # noqa: PLC0415

        folder = S.get("sessions_dir")
        if not facts.registry_readable(folder) or (S.get("platform") or sys.platform) != "win32":
            return out  # 非 Windows 量不到判活，不得把活的講成死的
        created_of = S.get("created_of") or procstop.created_filetime
        sids = {p.name.removesuffix(".state.json") for p in facts.state_dir().glob("*.state.json")}
        sids |= {str(r.get("sessionId")) for r in registry_rows(folder)
                 if r.get("entrypoint") == "cli" and r.get("sessionId")}
        for sid in sorted(sids):
            if procstop.live_windows_of(sid, folder=folder, created_of=created_of):
                continue
            transcript = _transcript_of(sid, env, S)
            if transcript is None:
                continue
            agents = facts.open_agents(sid, transcript, env, stamp)
            if agents:
                ids = "、".join(a["id"][:8] for a in agents)
                out.append(f"lost: session {sid[:8]} 主控行程已不在，{len(agents)} 支背景代理"
                           f"沒收尾（{ids}）；手動接回 claude -r {sid}")
    except Exception:  # noqa: BLE001 — 診斷行不得讓 status 失敗
        return out
    return out
