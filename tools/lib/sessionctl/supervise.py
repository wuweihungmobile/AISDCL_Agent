"""sessionctl 監督憑證與 Stop 監督閘（R3 WP-4B；ARCH §1.3／§1.4／§1.9；FR-W5～W9、FR-S4）。

WHY：主控派出背景子代理後直接結束回合、沒人看管（21 天 655 個區間）。`sessionctl watch`
（WP-4A）是看管程序；本檔補「沒掛就推回」。判準三處共用同一個 `credential`：
  · `stop_verdict`：Stop 推回（有在飛子代理 ∧ 憑證不是 valid，至多一次）；
  · `watching_text`：憑證 valid 時 Stop 出聲改字樣（FR-W7，由 `roster.stop_message` 薄呼叫）；
  · `status_line`：`status` 的一行（只能用心跳副證，status 沒有 payload）。
全部 fail-open：讀不動、例外一律當 valid／空字串——寧可漏推，不可擋死回合結束。
時鐘、讀心跳、pid 探測皆以參數注入（不為測試加環境變數）。
sessionctl 不得 import wastecensus；事件名常數由測試與量測端核對相等。
"""
from __future__ import annotations

import glob
import json
import os
import time
from datetime import datetime
from pathlib import Path

import endurance_env

from . import holder, procstop, roster, switch, watch, watchlock

EV_SUPERVISE_STOP_BLOCK = "supervise_stop_block"
# WHY 180 秒＝6 個輪詢間隔（watch.POLL_SECONDS＝30）：連 6 輪沒寫心跳才算卡死，
# 單次磁碟／排程抖動不誤判。
HEARTBEAT_FRESH_SECONDS = 180.0
WATCH_CMD = "python tools/sessionctl.py watch"
VALID, STUCK, NONE = "valid", "stuck", "none"
_BASE_CTX_NOTE = "子代理起步底盤約 8.4 萬 token，上下文預算＝底盤＋工作空間"


def _epoch_now(now) -> float:
    if now is None:
        return time.time()
    return now.timestamp() if isinstance(now, datetime) else float(now)


def read_heartbeat(sid: str) -> dict | None:
    """心跳內容（任一新鮮優先；W6-W2）：候選＝`<sid>.<pid>.json` 全部＋舊格式 `<sid>.json`；
    有「新鮮且 pid 活著」者取其中最新，其次新鮮者，否則取最新的一份（讓呼叫端判 stuck）。
    沒有任何檔 ⇒ `None`；只有讀不動／壞 JSON 的檔 ⇒ 拋（呼叫端 fail-open 當 valid）；
    有好檔時壞檔略過。"""
    base = watch.heartbeat_path(sid)
    # WHY 只收 `<sid>.<數字pid>.json`（OI-20261217-025）：同目錄還有 `<sid>.quota.json`／
    # `<sid>.rent.json` 等別種狀態檔；舊的 `<sid>.*.json` 通配把它們當心跳讀，心跳缺席時
    # 拿到無 heartbeat_at／pid 的假心跳 ⇒ status 判「卡死 pid None」、Stop 閘判 STUCK，
    # 與 duplicate（讀鎖）互相矛盾。
    cands = [base, *(p for p in sorted(base.parent.glob(f"{glob.escape(sid)}.*.json"))
                     if p.name[len(sid) + 1:-5].isdigit())]
    good: list[tuple[float, dict]] = []
    bad: Exception | None = None
    for path in cands:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("heartbeat is not an object")
        except (OSError, ValueError) as exc:
            bad = exc
            continue
        good.append((procstop.parse_iso(data.get("heartbeat_at")) or 0.0, data))
    if not good:
        if bad is not None:
            raise bad
        return None
    now = time.time()
    fresh = [g for g in good if now - g[0] <= HEARTBEAT_FRESH_SECONDS and g[0] > 0]
    live = [g for g in fresh if pid_alive(g[1].get("pid"))]  # 被殺者的殘檔在新鮮窗內也不算數
    return max(live or fresh or good, key=lambda g: g[0])[1]


pid_alive = holder.pid_alive  # 判活的唯一實作在 holder（保溫錨互斥同用，不各寫一份）


def live_watch(sid: str) -> dict | None:
    """本 sid 有活 watch ⇒ 回單例鎖記錄（pid／proc_start），否則 `None`。

    與 `watchlock.acquire`（duplicate 判決）同一份判準（`watchlock.live_other`＋`holder.is_live`）：
    Stop 閘、status、duplicate 三處對「有沒有活 watch」必須同答（OI-20261217-025）。"""
    try:
        return watchlock.live_other(sid, 0)
    except Exception:  # noqa: BLE001 — 讀不動 ⇒ 當沒有（心跳副證照舊）
        return None


def _fresh(beat: dict, now: float) -> bool:
    stamp = procstop.parse_iso(beat.get("heartbeat_at"))
    return stamp is not None and now - stamp <= HEARTBEAT_FRESH_SECONDS


# WHY 容忍腳本路徑後的引號：PowerShell／路徑含空白時命令是 `& 'py' 'C:\..\sessionctl.py' watch`
# （真機 RV-S2 2026-11-19 實證：字面子字串 `sessionctl.py watch` 比不到、憑證被誤判為無）。
_WATCH_CMD_RE = roster.WATCH_CMD_RE


def _main_proof(tasks: list[dict]) -> bool:
    return any(t.get("type") == "shell" and str(t.get("status") or "running") == "running"
               and _WATCH_CMD_RE.search(str(t.get("command") or "")) for t in tasks)


def credential(payload: dict, sid: str, now=None, *, heartbeat_reader=read_heartbeat,
               alive=pid_alive, lock_reader=live_watch) -> str:
    """監督憑證四態（ARCH §1.3）：`valid`／`stuck`／`none`；任何例外 ⇒ `valid`（fail-open）。

    主證＝payload `background_tasks` 內有 running 的 `sessionctl.py watch` shell（它結束才會叫醒
    主控；別的終端手跑的 watch 不算）。副證＝心跳檔新鮮。
    舊 harness 沒有該欄 ⇒ 只剩副證＋pid 活著。"""
    try:
        at = _epoch_now(now)
        tasks = roster._tasks(payload)
        beat = heartbeat_reader(sid)
        if tasks is None:
            ok = beat is not None and _fresh(beat, at) and alive(beat.get("pid"))
            if beat is None and lock_reader(sid) is not None:
                ok = True  # 單例鎖證明有活 watch（心跳尚未寫出），與 duplicate 判決同答
            return VALID if ok else NONE
        if not _main_proof(tasks):
            return NONE
        return STUCK if beat is not None and not _fresh(beat, at) else VALID
    except Exception:  # noqa: BLE001 — fail-open
        return VALID


def _agents(payload: dict) -> list[dict]:
    return [t for t in (roster._tasks(payload) or [])
            if t.get("type") == "subagent" and str(t.get("status") or "running") == "running"]


def _reason(cred: str, n: int) -> str:
    head = (f"監督閘（Stop）：還有 {n} 支背景子代理在跑，卻沒有有效的監督憑證——"
            "交卷／停滯／超時沒人叫醒你。\n")
    tail = "（只推回這一次；第二次 Stop 放行。）"
    if cred == STUCK:
        return (head + "監督程序看起來卡死了（心跳超過 3 分鐘沒更新）："
                "先 TaskStop 那個 watch 背景 shell，"
                f"再重掛：{WATCH_CMD}（run_in_background、輸出導檔）。" + tail)
    return (head + f"請現在掛上：{WATCH_CMD}"
            "（Bash／PowerShell 工具用 run_in_background、輸出導檔），"
            "它在代理停滯、超時、上下文過大、額度到線或快取快冷時結束，harness 會叫醒你"
            "（代理交卷由 harness 的完成通知叫醒你，watch 不重複叫醒）。" + tail)


def stop_verdict(payload: dict, env=None, now=None, *, heartbeat_reader=read_heartbeat,
                 alive=pid_alive) -> str:
    """Stop 監督閘：回 reason；不推回 ⇒ `""`。
    只看子代理（背景 shell／workflow／monitor 不觸發）。"""
    env = os.environ if env is None else env
    try:
        if not isinstance(payload, dict) or payload.get("stop_hook_active"):
            return ""
        if env.get("AUTOSDD_UNATTENDED") or switch.switch_mode(env) != "auto":
            return ""
        sid, agents = roster._payload_sid(payload), _agents(payload)
        if not sid or not agents:
            return ""
        cred = credential(payload, sid, now, heartbeat_reader=heartbeat_reader, alive=alive)
        if cred == VALID:
            return ""
        switch.trace(EV_SUPERVISE_STOP_BLOCK, sid=sid, n_agents=len(agents), credential=cred)
        return _reason(cred, len(agents))
    except Exception:  # noqa: BLE001 — fail-open
        return ""


def watching_text(payload: dict, sid: str, n_agents: int, now=None, *,
                  heartbeat_reader=read_heartbeat, alive=pid_alive) -> str:
    """憑證 valid 時 Stop 出聲的字樣（FR-W7）；不是 valid／例外 ⇒ `""`（呼叫端維持原字樣）。"""
    try:
        if credential(payload, sid, now, heartbeat_reader=heartbeat_reader, alive=alive) != VALID:
            return ""
        beat = heartbeat_reader(sid) or {}
        stamp = procstop.parse_iso(beat.get("keepwarm_at"))
        when = datetime.fromtimestamp(stamp).astimezone().strftime("%H:%M") if stamp else "未知"
        stall = beat.get("stall_min")
        gate = f"{stall:g} 分" if isinstance(stall, (int, float)) else "未知"
        return f"{n_agents} 支背景代理由監督程序看管中（下次叫醒最晚 {when}；停滯門檻 {gate}）。"
    except Exception:  # noqa: BLE001
        return ""


def dispatch_note(payload: dict, env=None, now=None, *, heartbeat_reader=read_heartbeat) -> str:
    """PreToolUse／Agent｜Task 放行時的一行附註（FR-W8）：只在 `run_in_background` 派工且沒有新鮮
    心跳才出；前景派工、子代理自己的呼叫、無人窗口、模式 off ⇒ 空字串。"""
    env = os.environ if env is None else env
    try:
        if not isinstance(payload, dict) or payload.get("tool_name") not in ("Agent", "Task"):
            return ""
        if payload.get("agent_id") or env.get("AUTOSDD_UNATTENDED"):
            return ""
        tin = payload.get("tool_input")
        if not (isinstance(tin, dict) and tin.get("run_in_background") is True):
            return ""  # 前景派工本回合就等得到交卷，不需要 watch（掛了反而讓 -p 拖到逾時）
        if switch.switch_mode(env) == "off":
            return ""
        sid = roster._payload_sid(payload)
        beat = heartbeat_reader(sid) if sid else None
        if beat is not None and _fresh(beat, _epoch_now(now)):
            return ""
        return (f"派工後同一回合掛監督：{WATCH_CMD}（run_in_background、輸出導檔）；"
                f"{_BASE_CTX_NOTE}")
    except Exception:  # noqa: BLE001
        return ""


def status_line(sid: str, now=None, *, heartbeat_reader=read_heartbeat, alive=pid_alive,
                lock_reader=live_watch) -> str:
    """`status` 的一行（FR-W9）。status 沒有 payload ⇒ 只能依心跳檔＋單例鎖判斷（字樣標明）。"""
    try:
        at = _epoch_now(now)
        beat = heartbeat_reader(sid)
        if beat is None:
            lock = lock_reader(sid)
            if lock is not None:
                return f"監督：有效（依單例鎖；watch pid {lock.get('pid')} 活著、心跳尚未寫出）"
            return "監督：無（依心跳檔；沒有 watch 在跑）"
        age = at - (procstop.parse_iso(beat.get("heartbeat_at")) or at)
        state = "有效" if _fresh(beat, at) and alive(beat.get("pid")) else "卡死"
        kw = procstop.parse_iso(beat.get("keepwarm_at"))
        kw_txt = datetime.fromtimestamp(kw).astimezone().strftime("%H:%M") if kw else "未知"
        return (f"監督：{state}（依心跳檔；pid {beat.get('pid')}、啟動 {beat.get('started_at')}、"
                f"keepwarm {kw_txt}、心跳距今 {int(age)} 秒、"
                f"門檻 {int(HEARTBEAT_FRESH_SECONDS)} 秒）")
    except Exception as exc:  # noqa: BLE001 — status 是唯讀診斷
        return f"監督：量不到（{type(exc).__name__}）"


def _crons_path(sid: str) -> Path:
    return endurance_env.trace_dir() / "watch" / f"{sid}.crons"


def record_crons(payload: dict, sid: str) -> None:
    """Stop 時記下 `session_crons` 是否非空（FR-S4）；payload 沒有該欄就不寫；不拋。"""
    try:
        if not isinstance(payload, dict) or "session_crons" not in payload or not sid:
            return
        path = _crons_path(sid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("1" if payload["session_crons"] else "0", encoding="utf-8", newline="\n")
    except OSError:
        pass


def crons_state(sid: str) -> bool | None:
    """讀 `record_crons` 的記錄：有排程 ⇒ True、無 ⇒ False、讀不到 ⇒ None。"""
    try:
        raw = _crons_path(sid).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return True if raw == "1" else False if raw == "0" else None
