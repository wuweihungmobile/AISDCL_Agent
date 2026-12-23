"""子代理「同一回合串行累加的前景等待」判準（OI-20261217-017 QA P1-1；長前景閘的第二條）。

真實資料（本機子代理逐字稿近 7 天）：一則回覆一次發出多個前景等待（每個約 170～200 秒），單一
呼叫都在長前景閘之下，harness 依序執行，5.7～31 分鐘才回到模型，快取（5 分鐘）冷掉、整份上下文
重寫。實例 sid 5886bfae 的 agent-a748e4c683bc9ece7：2026-12-23T16:21:22Z 一則回覆 8 個 waitfor，
16:38:51Z 重寫 329,405 token。

PreToolUse 當下拿得到什麼（2026-12-24 查證）：
  · payload 有 `tool_use_id`、`transcript_path`、`agent_id`（官方 hooks 文件的輸入欄位）。
    子代理自己的逐字稿在 `<主逐字稿去副檔名>/subagents/agent-<id>.jsonl`。
  · 同一 `message.id` 的每個 tool_use 各占一行、帶 timestamp；上例第 2 個呼叫的 PreToolUse
    （16:24:15）時，8 行 tool_use（16:21:22～28）與前一個 tool_result 都已落檔。
  · shell 呼叫依序執行（上例 tool_result 每 171 秒一筆）。
  · 官方文件明寫逐字稿是非同步寫入、可能落後 ⇒ 找不到本呼叫那一行就放行。回覆裡第一個呼叫
    常在串流中就開跑，本來也不判。
判準：本呼叫是明確的等待（`sessionctl waitfor`／`Start-Sleep`／`sleep`／`Wait-*`），同一則回覆
在它之前已有別的工具呼叫，且「回覆開始到現在的實際秒數 ＋ 本呼叫預計等的秒數」超過擋線。
不加總 timeout：短指令沒寫 timeout 是 120 秒，實際幾秒就回。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

#: 只讀逐字稿尾端這麼多位元組（一則回覆的 tool_use 與結果遠小於此）。
TAIL_BYTES = 2_000_000
#: 工具沒寫 timeout 時的預設秒數（超過就被砍，等不了更久）。
DEFAULT_TIMEOUT_SEC = 120.0
_WAITFOR = re.compile(r"sessionctl(?:\.py)?[\"']?\s+waitfor\b([^\n;|]*--done[^\n;|]*)")
_MAX_SEC = re.compile(r"--max-sec[=\s]+(\d+(?:\.\d+)?)")
_AT_CMD = r"(?:^|[;&|({\n])[ \t]*"
_SLEEP = re.compile(_AT_CMD + r"(?:start-sleep|sleep)[ \t]+(-[a-z]+[ \t]+)?(\d+(?:\.\d+)?)"
                    r"([smhd]?)(?![\w.])", re.IGNORECASE)
_BLOCKING = re.compile(_AT_CMD + r"wait-(?:process|job|event)\b", re.IGNORECASE)
_LOOP = re.compile(_AT_CMD + r"(?:while|until|for|foreach|do)\b", re.IGNORECASE)
_UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def expected_wait_sec(command: str, timeout_ms, waitfor_default: float) -> float:
    """這個前景呼叫「宣告要等」幾秒；不是明確的等待回 0。上限＝呼叫自己的 timeout。"""
    cap = timeout_ms / 1000 if timeout_ms and timeout_ms > 0 else DEFAULT_TIMEOUT_SEC
    total = 0.0
    for tail in _WAITFOR.findall(command):
        hit = _MAX_SEC.search(tail)
        total += float(hit.group(1)) if hit else waitfor_default
    sleeps = _SLEEP.findall(command)
    for flag, num, unit in sleeps:
        scale = 0.001 if flag.lower().startswith("-m") else _UNIT[unit.lower()]
        total += float(num) * scale
    if _BLOCKING.search(command) or ((sleeps or total) and _LOOP.search(command)):
        total = cap  # 迴圈／Wait-*：單次秒數代表不了總長，只有 timeout 是上界
    return min(total, cap)


def agent_transcript(transcript_path: str, agent_id: str) -> Path:
    main = Path(transcript_path)
    if main.stem == f"agent-{agent_id}":
        return main
    return main.with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl"


def _records(path: Path):
    with path.open("rb") as fh:
        size = fh.seek(0, 2)
        fh.seek(max(size - TAIL_BYTES, 0))
        data = fh.read()
    for line in data.decode("utf-8", errors="replace").splitlines():
        if '"assistant"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "assistant":
            yield row


def turn_elapsed_sec(path: Path, tool_use_id: str, now: float) -> float | None:
    """本呼叫所屬回覆從第一行到現在幾秒；本呼叫之前沒有別的工具呼叫、或找不到 ⇒ `None`。"""
    started: dict[str, float] = {}
    calls: dict[str, int] = {}
    for row in _records(path):
        msg = row.get("message")
        mid = msg.get("id") if isinstance(msg, dict) else None
        if not mid:
            continue
        if mid not in started:
            stamp = str(row.get("timestamp") or "").replace("Z", "+00:00")
            started[mid] = datetime.fromisoformat(stamp).timestamp()
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                if block.get("id") == tool_use_id:
                    return now - started[mid] if calls.get(mid) else None
                calls[mid] = calls.get(mid, 0) + 1
    return None
