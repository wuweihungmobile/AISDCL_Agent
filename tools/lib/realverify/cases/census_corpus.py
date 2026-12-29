"""量測類真機案例（RV-SC1／SC2／QW20）的逐字稿母體來源。

本機有夠量的主 checkout 真逐字稿 ⇒ 用真的（worktree 的路徑 slug 對不上，一律指主 checkout）；沒有
（新機器、保存期限清光）⇒ 寫凍結合成母體，讓案例在任何機器都能跑。用了哪一種由呼叫端寫進證據。
"""  # noqa: E501
from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..sandbox import main_checkout_root, projects_dir, slug_of

#: 真母體下限（近 14 天的主控逐字稿數）；不足就量不出分位數，改用合成母體。
MIN_REAL_SESSIONS = 20
_SESSIONS = 6


def census_base(tmp: Path) -> tuple[Path, str]:
    """回 `(--base 目錄, 來源字樣)`。"""
    real = projects_dir() / slug_of(main_checkout_root())
    cutoff = time.time() - 14 * 86400
    fresh = sum(p.stat().st_mtime >= cutoff for p in real.glob("*.jsonl")) if real.is_dir() else 0
    if fresh >= MIN_REAL_SESSIONS:
        return real, "真逐字稿"
    base = tmp / "synthetic_projects"
    _write_corpus(base)
    return base, "合成母體（本機真逐字稿不足）"


def _turn(mid: str, ts: datetime, *, ctx: int, write: int = 2000,
          tool: str | None = None) -> dict:
    use = {"type": "tool_use", "id": f"toolu_{mid}", "name": tool, "input": {}}
    usage = {"input_tokens": 10, "cache_creation_input_tokens": write,
             "cache_read_input_tokens": ctx - write - 10, "output_tokens": 400}
    message = {"id": mid, "role": "assistant", "model": "claude-sonnet-4-5",
               "content": [use] if tool else [], "usage": usage}
    return {"type": "assistant", "timestamp": ts.isoformat(), "message": message}


def _user(ts: datetime, text: str, origin: str) -> dict:
    return {"type": "user", "timestamp": ts.isoformat(), "origin": {"kind": origin},
            "message": {"role": "user", "content": text}}


def _write_corpus(base: Path) -> None:
    """`_SESSIONS` 支主控（交接包開場；含一段額度續跑的冷寫入與一段保溫空檔），各帶一支子代理。"""
    base.mkdir(parents=True, exist_ok=True)
    start = datetime.now(UTC) - timedelta(days=2)
    for n in range(_SESSIONS):
        sid = f"5c000000-0000-4000-8000-{n:012d}"
        t0 = start + timedelta(hours=5 * n)
        rows = [_user(t0, "讀交接包後接手", "human")]
        rows += [_turn(f"m{n}_{i}", t0 + timedelta(minutes=i + 1), ctx=150_000 + 5_000 * i)
                 for i in range(12)]
        rows.append(_user(t0 + timedelta(minutes=74), "continue", "human"))
        rows.append(_turn(f"m{n}_kw", t0 + timedelta(minutes=75), ctx=220_000, write=200_000))
        rows.append(_user(t0 + timedelta(hours=3), "continue", "auto-continuation"))
        later = t0 + timedelta(hours=3, minutes=1)
        rows.append(_turn(f"m{n}_qr", later, ctx=230_000, write=220_000))
        _dump(base / f"{sid}.jsonl", rows)
        sub = [_turn(f"a{n}_0", t0 + timedelta(minutes=2), ctx=60_000, tool="Bash"),
               _turn(f"a{n}_1", t0 + timedelta(minutes=14), ctx=65_000, write=62_000, tool="Bash"),
               _turn(f"a{n}_2", t0 + timedelta(minutes=15), ctx=70_000, tool="SubagentHandback"),
               _user(t0 + timedelta(minutes=40), "再做一件事", "coordinator"),
               _turn(f"a{n}_3", t0 + timedelta(minutes=41), ctx=75_000, write=72_000)]
        _dump(base / sid / "subagents" / f"agent-{n:016x}.jsonl",
              [{**r, "isSidechain": True} for r in sub])


def _dump(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 緊湊分隔符＝真逐字稿形狀（量測工具有以 `"type":"user"` 子字串預篩的路徑）
    body = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    path.write_text(body, encoding="utf-8", newline="\n")
