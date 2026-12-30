"""收工關與本機看板快取（APD §21.12 七、十一；REQ-AP-CI-48）。

收工關（Stop hook、`sessionctl watch`）只讀 `ci_wait --board-check` 寫下的快取、零 gh 呼叫；快取裡的
判決由 `gate.judge` 算好，這裡只決定「推回、還是只出聲」：
- 有非綠沒有理由、對帳不符：推回；同一 session 同一批紅推回一次後 `REWAKE_MIN` 分內只出聲，有新的
  紅立刻再推回（APD §21.12 十二 D7）。
- 判不出（讀不到、過期、開關沒開、這台機器沒有快取）：一律推回；同一原因 `REWAKE_MIN` 分內不重複
  推回，但**每次都有看得見的一行**，並記進 `ci_red_gate.jsonl`。沒有任何一條路徑是無聲放行。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

CACHE_FILE, MARK_FILE, LOG_FILE = "ci_board_cache.json", "ci_board.spawned", "ci_board_check.log"
CACHE_FRESH_MIN, SPAWN_GAP_MIN, REWAKE_MIN = 60, 10, 120
STALE_HEAD = "看板快取"
#: 哪個「判不出」原因何時推過；每一次出聲或推回的紀錄。
GATE_FILE, TRACE_FILE = "ci_board_gate.json", "ci_red_gate.jsonl"
_TOOLS = Path(__file__).resolve().parents[2]
#: 本程式所在的工作樹。
ROOT = _TOOLS.parent


# ---------------------------------------------------------------- 快取
def trace_dir() -> Path:
    import endurance_env  # noqa: PLC0415 — tools/lib 由套件 __init__ 補進 sys.path
    return endurance_env.trace_dir()


def read_json(name: str) -> dict:
    try:
        body = json.loads((trace_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return body if isinstance(body, dict) else {}


def write_json(name: str, body: dict) -> None:
    try:
        (trace_dir() / name).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8",
                                        newline="\n")
    except (OSError, ImportError) as exc:
        print(f"{name} 寫不進去：{exc}", file=sys.stderr)


def write_cache(**fields: object) -> None:
    """只覆寫有給的鍵：這次讀不到看板時，上一份清單那一行原樣保留。"""
    write_json(CACHE_FILE, {**read_json(CACHE_FILE), **fields})


def number(value: object) -> float:
    """快取欄位壞掉一律當 0（缺席），不讓型別錯誤被 hook 的 fail-open 吞掉。"""
    return value if isinstance(value, (int, float)) else 0  # noqa: UP038 — hook 可能由 3.9 載入


def may_spawn() -> bool:
    """測試（痕跡目錄被覆寫）與 CI 不得背景打真 GitHub。"""
    return not (os.environ.get("AUTOSDD_TRACE_DIR") or os.environ.get("GITHUB_ACTIONS"))


def refresh(now: float) -> str:
    """背景起一支對帳；回這次刷新的下落（給閘的那一行用）。"""
    if not may_spawn():
        return "本環境不背景查詢"
    if now - number(read_json(MARK_FILE).get("at")) < SPAWN_GAP_MIN * 60:
        return "背景查詢已派出、尚未回來"
    flags = {"start_new_session": True} if os.name != "nt" else {
        "creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        trace = trace_dir()
        (trace / MARK_FILE).write_text(json.dumps({"at": now}), encoding="utf-8")
        with (trace / LOG_FILE).open("w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, str(_TOOLS / "ci_wait.py"), "--board-check"],
                             cwd=str(_TOOLS.parent), stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1"},
                             **flags)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"看板背景查詢起不來：{exc}", file=sys.stderr)
        return f"背景查詢起不來：{type(exc).__name__}"
    return "已派背景查詢"


def sync_owed(cache: dict, now: float) -> bool:
    """看板快取全機共用，但「缺陷群進積壓」只有主工作樹能做：linked worktree 剛對過帳不算數。
    主工作樹超過 `CACHE_FRESH_MIN` 分沒做過（`synced`，`localfacts.collect` 記）＝還要查一次。"""
    return (ROOT / ".git").is_dir() and now - number(cache.get("synced")) > CACHE_FRESH_MIN * 60


# ---------------------------------------------------------------- 收工關
@dataclass(frozen=True)
class StopGate:
    """`block`＝要推回的文字；`note`＝不推回時仍要讓人看見的一行。兩者皆空＝全部有理由。"""
    block: str = ""
    note: str = ""


def _usable(cache: dict) -> bool:
    red = cache.get("red_gate")
    return bool(number(cache.get("at")) and isinstance(cache.get("rc"), int)
                and isinstance(red, dict) and red.get("rc") in (0, 1, 3)
                and isinstance(red.get("work"), list))


def _findings(now: float, fresh_min: float) -> tuple[list[tuple[str, str]], list[str]]:
    """`([(原因代號, 判不出的說明)], [每次都要推回的事])`。"""
    cache = read_json(CACHE_FILE)
    if not _usable(cache):
        why = "這台機器還沒有看板快取，或快取壞掉" if not cache.get("at") else "快取缺欄位"
        known = ([f"看板與 GitHub 獨立對帳不符：{cache.get('check')}"] if cache.get("rc") == 1
                 else [])
        return [("missing", f"{STALE_HEAD}缺席或壞掉（{why}；{refresh(now)}）")], known
    unsure: list[tuple[str, str]] = []
    red, at = cache["red_gate"], number(cache.get("at"))
    if now - at <= fresh_min * 60 and sync_owed(cache, now):
        refresh(now)
    if now - at > fresh_min * 60:
        unsure.append(("stale", f"{STALE_HEAD}過期（上次對帳 "
                                f"{datetime.fromtimestamp(at):%m-%d %H:%M}；{refresh(now)}）"))
    if red["rc"] == 3 or cache["rc"] == 3:
        why = str(red.get("reason") or cache.get("check"))
        unsure.append((re.sub(r"\d+", "#", why), f"看板讀不到或不可信：{why}"))
    work = [str(x) for x in red["work"]]
    if cache["rc"] == 1:
        work.append(f"看板與 GitHub 獨立對帳不符：{cache.get('check')}")
    return unsure, work


def facts_line() -> str:
    """修正卡在本機哪一步（只列名；由背景對帳算好）。"""
    facts = read_json(CACHE_FILE).get("facts")
    return "；".join(map(str, facts)) if isinstance(facts, list) else ""


def aging_line() -> str:
    """快要掉出守衛視窗還沒結案的紅（`local.check` 算好；只出聲不擋）。"""
    return str(read_json(CACHE_FILE).get("aging") or "")


def woke_keys(text: str) -> set[str]:
    """`watch` 叫醒閂鎖的鍵：每一筆擋著的紅（run 與第幾次嘗試；推回文字沒列出的也算）、對帳缺的
    編號；其餘原因去掉數字。本機事實那一行不算：筆數與時刻一直變，拿整段文字當鍵會把同一批紅
    當成新事件（OI-20261226-001：7 分鐘內叫醒兩次）。"""
    red = read_json(CACHE_FILE).get("red_gate")
    ids = red.get("ids") if isinstance(red, dict) else None
    keys = {str(x) for x in (re.findall(r"\brun (\d+)", text) if ids is None else ids)}
    quiet = {f"- {facts_line()}", f"- {aging_line()}"}
    for line in text.splitlines():
        if line not in quiet and not re.match(r"- (run|另有) \d+", line):
            keys.update(re.findall(r"(?:missing|unlisted)=\S+", line)
                        or [re.sub(r"\d+", "#", line)])
    return keys


def same_batch(last: dict, keys: set[str], now: float) -> bool:
    """`last`＝上一次叫醒或推回的 `{at, keys}`：`REWAKE_MIN` 分內且沒有多出新的紅（`watch` 與收工關
    共用的判準）。"""
    return (now - number(last.get("at")) < REWAKE_MIN * 60
            and keys <= set(last.get("keys") or ()))


def _pushed_this_batch(session: str, text: str, now: float) -> bool:
    """這個 session 剛為同一批紅推回過＝True；否則記下這一次。不知道 session 就照推。"""
    if not session:
        return False
    body = read_json(GATE_FILE)
    seen = body.get("sessions")
    seen = {k: v for k, v in (seen.items() if isinstance(seen, dict) else ())
            if isinstance(v, dict) and now - number(v.get("at")) < REWAKE_MIN * 60}
    keys = woke_keys(text)
    if session in seen and same_batch(seen[session], keys, now):
        return True
    write_json(GATE_FILE, {**body, "sessions": {**seen,
                                                session: {"at": now, "keys": sorted(keys)}}})
    return False


def _told_lately(kinds: list[str], now: float) -> bool:
    """這些原因全都在 `REWAKE_MIN` 分內推過＝True；否則記下這一次。"""
    told = read_json(GATE_FILE).get("told")
    told = {k: v for k, v in (told.items() if isinstance(told, dict) else ())
            if now - number(v) < REWAKE_MIN * 60}
    if all(k in told for k in kinds):
        return True
    write_json(GATE_FILE, {**read_json(GATE_FILE),
                           "told": {**told, **dict.fromkeys(kinds, now)}})
    return False


def record(event: str, text: str, now: float) -> None:
    """每一次推回或只出聲都留一列；寫不進去不影響判定。"""
    try:
        with (trace_dir() / TRACE_FILE).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"at": now, "gate": "stop", "event": event,
                                     "text": text[:600]}, ensure_ascii=False) + "\n")
    except (OSError, ImportError) as exc:
        print(f"守衛紀錄寫不進去：{exc}", file=sys.stderr)


def stop_gate(now: float, fresh_min: float = CACHE_FRESH_MIN, *,
              remember: bool = True, session: str | None = None) -> StopGate:
    """收工關判決。`remember=False`＝只問現況：不佔掉那一次推回、不留紀錄（`watch` 用）。
    `session`＝收工的 session id（沒給取環境變數）；兩者皆無就不節流。"""
    unsure, work = _findings(now, fresh_min)
    facts, aging = facts_line(), aging_line()
    if not unsure and not work:
        note = "；".join(f"🟡 {x}" for x in (facts and f"CI 修正卡在本機：{facts}", aging) if x)
        if note and remember and not _told_lately(["facts"], now):
            record("note", note, now)
        return StopGate(note=note)  # 不推回，但每次收工都看得見
    body = "\n".join(f"- {x}" for x in [*(text for _k, text in unsure), *work,
                                        *(x for x in (facts, aging) if x)])
    text = (f"🔴 CI 非綠看板：\n{body}\n沒有無人修復窗口，由在線主控處理（自己修或派子代理）。"
            "出口：`python tools/ci_wait.py --board-refresh`（看板沒跟上才補一趟）後用 `--board` 看"
            "逐筆；修好後 `python tools/ci_wait.py --board-check` 重判。")
    if not remember:
        return StopGate(block=text)
    if not work and _told_lately([k for k, _t in unsure], now):
        note = f"🔴 CI 守衛判不出（不算通過）：{'；'.join(t for _k, t in unsure)}"
        record("note", note, now)
        return StopGate(note=note)
    if work:
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "") if session is None else session
        batch = "\n".join([*(f"- {x}" for x in work), *(k for k, _t in unsure)])
        if _pushed_this_batch(sid, batch, now):
            note = f"🔴 CI 非綠同一批 {len(work)} 項已推回過（不再推回；有新的紅會再推）"
            record("note", note, now)
            return StopGate(note=note)
    record("block", text, now)
    return StopGate(block=text)


def gate_reason(now: float | None = None, fresh_min: float = CACHE_FRESH_MIN, *,
                remember: bool = True) -> str:
    """只要推回文字的呼叫端用（`watch`、舊 hook）。"""
    return stop_gate(time.time() if now is None else now, fresh_min, remember=remember).block
