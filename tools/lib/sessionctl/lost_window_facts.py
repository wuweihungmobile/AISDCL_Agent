"""主控視窗意外消失的事實蒐集與落盤（PRD §4.5.16；ADR-XPLAT-004；OI-20261226-019）。

立案（2026-12-26 14:56 真事故，sid 85bc85f9）：主控 `claude.exe` 被砍，哨兵其後三次巡邏都因
「逐字稿仍有更新」判 patrol，白停 45 分鐘——判準只看逐字稿靜止多久，從不看行程在不在。

本檔只回答事實問題，判定住 `lost_window.py`。兩個落盤檔都在 `trace_dir()/lost_window/`：
· `<sid>.state.json`：看過它活著（pid＋procStart）與每次死亡的處理結果。
· `<sid>.marker.json`：`SessionStart`／`SessionEnd` hook 落的起訖紀錄（人關的與被砍的靠它分辨）。
本模組頂層只依賴標準庫與 `endurance_env`：SessionEnd hook 的預算很短，重依賴一律函式內才 import。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import claude_session_registry
import endurance_env

FILETIME_EPOCH = 116444736000000000
END_HUMAN = ("prompt_input_exit", "logout", "clear", "resume",  # 這些一定是人（或指令）關的
             "stopped_by_command")  # `sessionctl stop` 砍行程前寫（砍掉的行程不會跑 SessionEnd）
_START_SKEW_SECONDS = 60.0  # SessionStart 紀錄可以早於行程建立時刻多少（時鐘粒度）


def state_dir(*, write: bool = False) -> Path:
    root = endurance_env.trace_dir() if write else endurance_env.trace_dir_peek()[0]
    return root / "lost_window"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def read_state(sid: str) -> dict:
    data = _read(state_dir() / f"{sid}.state.json")
    return {"sid": sid, "observed": data.get("observed") or [],
            "deaths": data.get("deaths") or {}, "resumes": data.get("resumes") or []}


def write_state(state: dict) -> bool:
    return _write(state_dir(write=True) / f"{state['sid']}.state.json", state)


def read_marker(sid: str) -> dict:
    return _read(state_dir() / f"{sid}.marker.json")


def record_start(sid: str, now: float | None = None) -> bool:
    """SessionStart：記「這一代的 hook 有接線」；同時清掉上一代的結束紀錄。"""
    return _write(state_dir(write=True) / f"{sid}.marker.json",
                  {"sid": sid, "started_at": time.time() if now is None else now})


def record_end(sid: str, reason: str, now: float | None = None,
               idle: float | None = None) -> bool:
    path = state_dir(write=True) / f"{sid}.marker.json"
    data = _read(path)
    data.update(sid=sid, reason=str(reason), at=time.time() if now is None else now,
                idle_s=user_idle_seconds() if idle is None else idle)
    return _write(path, data)


def start_epoch(proc_start) -> float | None:
    """登記檔 `procStart`（FILETIME）→ epoch 秒；看不懂回 None。"""
    try:
        return (int(proc_start) - FILETIME_EPOCH) / 1e7
    except (TypeError, ValueError):
        return None


def registry_readable(folder: Path | None = None) -> bool:
    try:
        next(iter((folder or claude_session_registry.sessions_dir()).iterdir()), None)
        return True
    except OSError:
        return False


def observe(sid: str, live: list[dict], now: float) -> None:
    """把看到的 cli 視窗寫進狀態檔（同一代只更新 `seen_at`；保留最近 8 代）。"""
    cli = [w for w in live if w.get("entrypoint") == "cli" and w.get("procStart")]
    if not cli:
        return
    state = read_state(sid)
    rows = {f"{r.get('pid')}:{r.get('procStart')}": r for r in state["observed"]}
    for w in cli:
        rows[f"{w['pid']}:{w['procStart']}"] = {
            "pid": w["pid"], "procStart": w["procStart"], "seen_at": now, "cwd": w.get("cwd")}
    state["observed"] = sorted(rows.values(), key=lambda r: int(r["procStart"]))[-8:]
    write_state(state)


def last_incarnation(sid: str, state: dict, rows: list[dict]) -> dict | None:
    """曾經活著的最新一代：自己看過的，加上登記檔殘留的 cli 死列（呼叫端已確認沒有活視窗）。"""
    seen = list(state["observed"])
    for row in rows:
        if row.get("sessionId") == sid and row.get("entrypoint") == "cli" and row.get("procStart"):
            seen.append({"pid": row.get("pid"), "procStart": row["procStart"],
                         "cwd": row.get("cwd")})
    seen = [r for r in seen if start_epoch(r.get("procStart")) is not None]
    return max(seen, key=lambda r: int(r["procStart"])) if seen else None


def boot_time() -> float | None:
    """**這次登入 Windows 的起點**（epoch 秒）：開機時刻與主控台登入工作階段的 LogonTime 取較晚者。

    快速啟動的關機再開機不重置 `GetTickCount64`（它仍回上一次完整冷開機），只看它會認為沒重開過
    ⇒ 哨兵自己開窗（QA-1 P1-2）。登出再登入也算新起點：舊視窗已隨登出消失。
    任一來源量不到 ⇒ None（走 `boot_unknown`：只通知、不開窗），不退回只看其中一個。"""
    if sys.platform != "win32":
        return None
    booted, logged_on = _tick_boot_time(), _console_logon_time()
    if booted is None or logged_on is None:
        return None
    return max(booted, logged_on)


def _tick_boot_time() -> float | None:
    """`GetTickCount64` 推得的開機時刻（快速啟動下是上一次完整冷開機）。"""
    try:
        import ctypes  # noqa: PLC0415

        ticks = ctypes.windll.kernel32.GetTickCount64
        ticks.restype = ctypes.c_ulonglong
        return time.time() - ticks() / 1000.0
    except (OSError, AttributeError):
        return None


def _wts_info_type():
    """`WTSINFOW`（固定寬度型別；216 bytes）。"""
    import ctypes  # noqa: PLC0415

    dword, wchar, ticks = ctypes.c_uint32, ctypes.c_uint16, ctypes.c_int64

    class WtsInfo(ctypes.Structure):
        _fields_ = [("State", ctypes.c_int32), ("SessionId", dword), ("IncomingBytes", dword),
                    ("OutgoingBytes", dword), ("IncomingFrames", dword),
                    ("OutgoingFrames", dword), ("IncomingCompressedBytes", dword),
                    ("OutgoingCompressedBytes", dword), ("WinStationName", wchar * 32),
                    ("Domain", wchar * 17), ("UserName", wchar * 21), ("ConnectTime", ticks),
                    ("DisconnectTime", ticks), ("LastInputTime", ticks), ("LogonTime", ticks),
                    ("CurrentTime", ticks)]

    return WtsInfo


def _console_logon_time() -> float | None:
    """目前主控台工作階段的登入時刻（免提權）；沒人登入、查不到、結構長度不符 ⇒ None。"""
    try:
        import ctypes  # noqa: PLC0415

        dword, pointer = ctypes.c_uint32, ctypes.c_void_p
        session_of = ctypes.windll.kernel32.WTSGetActiveConsoleSessionId
        session_of.restype = dword
        api = ctypes.WinDLL("wtsapi32", use_last_error=True)
        query = api.WTSQuerySessionInformationW
        query.argtypes = [pointer, dword, ctypes.c_int, ctypes.POINTER(pointer),
                          ctypes.POINTER(dword)]
        api.WTSFreeMemory.argtypes = [pointer]
        session, buf, size = session_of(), pointer(), dword()
        if session == 0xFFFFFFFF or not query(None, session, 24,  # 24＝WTSSessionInfo
                                              ctypes.byref(buf), ctypes.byref(size)):
            return None
        try:
            kind = _wts_info_type()
            if size.value < ctypes.sizeof(kind):
                return None
            logged_on = ctypes.cast(buf, ctypes.POINTER(kind)).contents.LogonTime
        finally:
            api.WTSFreeMemory(buf)
        return (logged_on - FILETIME_EPOCH) / 1e7 if logged_on > 0 else None
    except (OSError, AttributeError):
        return None


def user_idle_seconds() -> float | None:
    """使用者最後一次動鍵盤滑鼠距今幾秒；只在 Windows 量得到，量不到回 None。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes  # noqa: PLC0415

        info = (ctypes.c_uint * 2)(8, 0)  # LASTINPUTINFO：cbSize、dwTime
        if not ctypes.windll.user32.GetLastInputInfo(info):
            return None
        return ((ctypes.windll.kernel32.GetTickCount() - info[1]) & 0xFFFFFFFF) / 1000.0
    except (OSError, AttributeError):
        return None


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(str(path))) if path else ""


def _under(a: str, b: str) -> bool:
    return bool(a and b) and (a == b or a.startswith(b.rstrip(os.sep) + os.sep))


def unmeasurable(sid: str, rows: list[dict], platform: str, created_of, pid_alive) -> bool:
    """量不到判活：非 Windows（procStart 單位未現查），或本 sid 有 pid 活著卻取不到建立時刻。
    量不到不得當成已死。"""
    if platform != "win32":
        return True
    return any(r.get("sessionId") == sid and isinstance(r.get("pid"), int)
               and created_of(r["pid"]) is None and pid_alive(r["pid"]) for r in rows)


def other_windows(sid: str, rows: list[dict], roots, project: Path | None,
                  created_of, pid_alive) -> list[dict]:
    """同專案、別的 sid、仍活著的互動視窗（cwd 互相包含，或它的逐字稿在同一個專案目錄）。"""
    from . import procstop  # noqa: PLC0415

    out, wanted = [], [_norm(r) for r in roots if r]
    for row in rows:
        other, pid = str(row.get("sessionId") or ""), row.get("pid")
        shown = row.get("entrypoint") == "cli" or row.get("kind") == "interactive"  # 編輯器視窗也算
        if not other or other == sid or not shown or not isinstance(pid, int):
            continue
        born = created_of(pid)  # 取不到建立時刻而 pid 活著：保守算活（不開第二個窗）
        if not (procstop._stamp_matches(row, born, None)  # noqa: SLF001 — 判活單一家
                or (born is None and pid_alive(pid))):
            continue
        cwd = _norm(row.get("cwd"))
        if any(_under(cwd, r) or _under(r, cwd) for r in wanted) or (
                project is not None and (project / f"{other}.jsonl").is_file()):
            out.append({"sid": other, "pid": pid})
    return out


def midturn(transcript: Path) -> str:
    """最後一回合沒講完的原因（`tool_use`／`unanswered`）；講完或讀不到回空字串。"""
    import transcript_activity  # noqa: PLC0415

    from . import roster  # noqa: PLC0415

    for rec in reversed(list(roster._records(Path(transcript), tail=True))):  # noqa: SLF001
        kind = rec.get("type")
        if kind not in ("assistant", "user") or rec.get("isSidechain") or rec.get("isMeta"):
            continue
        message = rec.get("message") or {}
        content = message.get("content")
        if kind == "assistant":
            return "tool_use" if message.get("stop_reason") == "tool_use" else ""
        if isinstance(content, list) and any(
                isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return "tool_use"
        text = content if isinstance(content, str) else " ".join(
            str(b.get("text", "")) for b in content or () if isinstance(b, dict))
        if "[Request interrupted" in text:
            return ""
        return "unanswered" if transcript_activity.is_forwardable_prompt(text) else ""
    return ""


def open_agents(sid: str, transcript: Path, env, now: float) -> list[dict]:
    """沒收尾的背景代理（`running`／`quiet`；殘局不算）。"""
    from . import roster  # noqa: PLC0415

    snap = roster.snapshot(sid, projects_dir=Path(transcript).parent, env=env, full=False,
                           now=datetime.fromtimestamp(now).astimezone())
    return [a for a in snap["agents"] if a["state"] in ("running", "quiet")]


def agent_detail(sid: str, agent: dict, transcript: Path) -> dict:
    """提示用：代理最後一次工具呼叫與工作目錄（讀不到回空字串）。"""
    from . import roster  # noqa: PLC0415

    tool, cwd = "", ""
    path = Path(transcript).parent / sid / "subagents" / f"agent-{agent['id']}.jsonl"
    for rec in reversed(list(roster._records(path, tail=True))):  # noqa: SLF001
        cwd = cwd or str(rec.get("cwd") or "")
        content = (rec.get("message") or {}).get("content")
        for blk in content if isinstance(content, list) else ():
            if not tool and isinstance(blk, dict) and blk.get("type") == "tool_use":
                tool = str(blk.get("name") or "")
        if tool and cwd:
            break
    return dict(agent, last_tool=tool, cwd=cwd)
