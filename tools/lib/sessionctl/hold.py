"""hold：「本任務需要上下文」的宣告，以及 K=1 待決的自動 hold（ADR-XPLAT-004 §2.20.1 D2⑥⑦／D4；
TCS-AutoSwitch REQ-AS-04）。

WHY：C 列（邊界成本換手）只看成本，看不到「這個大上下文正是眼前任務要用的」。`sessionctl hold
--why "<≥8 字>"` 讓主控明說這件事；hold 只擋 C 列（不影響硬線 HARD、F4、保溫），到**下一則真人
提示**自動失效（判準＝逐字稿裡 hold 之後出現新的真人提示），或 `hold --off`；不設時間上限。
**無人窗口不接受 hold**（`AUTOSDD_UNATTENDED`；無人看管時沒有人可以接手一個被擱置的換手）：
rc 4、印「無人窗口不接受 hold」、不寫狀態檔、落痕跡 `hold_refused`——此檢查排在 `--why` 長度檢查
之前（無人窗口一律先拒）。

K=1 自動 hold：主控最後一則文字含 SelfImproving 卡的核心區標記，且其後沒有真人提示 ⇒ 這個 session
正等掌舵者在**本視窗**親打決定（DEC 只認本視窗真人發言，轉走即失效），不能換。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import endurance_env
import transcript_activity

from . import switch
from .control import EV_HOLD_EXPIRED, EV_HOLD_OFF, EV_HOLD_REFUSED, EV_HOLD_SET

MIN_WHY_CHARS = 8
UNATTENDED_ENV = "AUTOSDD_UNATTENDED"
REFUSED_RC = 4
USAGE_RC = 2
K1_MARKER = "--- 以下不計入核心區 ---"


def state_path(sid: str, base: Path | None = None) -> Path:
    return (base or endurance_env.trace_dir() / "switch") / f"{sid}.hold.json"


def _load(path: Path) -> dict | None:
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(row, dict) and isinstance(row.get("since"), str)
    return row if ok else None


def _after(prompt_at: str, since: str) -> bool:
    try:
        return datetime.fromisoformat(prompt_at) > datetime.fromisoformat(since)
    except ValueError:
        return False  # 時戳缺／壞：不當成「之後」，偏保持 hold（只擋 C 列，代價小）


def active(sid: str, transcript, base: Path | None = None) -> bool:
    """本 session 有有效的 hold。hold 之後出現新的真人提示 ⇒ 失效（刪檔＋落 `hold_expired`）。
    讀不到逐字稿 ⇒ 無法判斷有沒有新提示，保持 hold（量不到偏續跑）。"""
    path = state_path(sid, base)
    row = _load(path)
    if row is None:
        return False
    path_t = Path(transcript) if transcript is not None else None
    if path_t is not None and path_t.is_file() and any(
            _after(p["at"], row["since"]) for p in transcript_activity.all_human_prompts(path_t)):
        path.unlink(missing_ok=True)
        switch.trace(EV_HOLD_EXPIRED, sid=sid, why=row.get("why"))
        return False
    return True


def _text_of(rec: dict) -> str:
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    return " ".join(str(b.get("text", "")) for b in content or []
                    if isinstance(b, dict) and b.get("type") == "text")


def k1_pending(transcript) -> bool:
    """主控最後一則文字含 K=1 卡核心區標記，且其後沒有真人提示。讀不到／沒有標記 ⇒ False。"""
    path = Path(transcript) if transcript is not None else None
    if path is None or not path.is_file():
        return False
    last_text = None  # (行號, 是否含標記)
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            if not any(K1_MARKER in line for line in handle):
                return False  # 快路徑：整份逐字稿沒有標記，不必逐行解析
            handle.seek(0)
            for number, line in enumerate(handle, 1):
                if '"assistant"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if (not isinstance(rec, dict) or rec.get("type") != "assistant"
                        or rec.get("isSidechain") is True):
                    continue
                if text := _text_of(rec).strip():
                    last_text = (number, K1_MARKER in text)
    except OSError:
        return False
    if last_text is None or not last_text[1]:
        return False
    return not any(p["line"] > last_text[0] for p in transcript_activity.all_human_prompts(path))


# ───────────────────────────────────────────────────────── 指令（`sessionctl hold`）
def cli(args: list[str], env=None, now: datetime | None = None) -> int:
    env = os.environ if env is None else env

    def opt(flag: str) -> str | None:
        return args[args.index(flag) + 1] if flag in args[:-1] else None

    sid = opt("--sid") or str(env.get("CLAUDE_CODE_SESSION_ID", "")).strip()
    if "--status" not in args and str(env.get(UNATTENDED_ENV) or "").strip():
        sys.stdout.write("無人窗口不接受 hold（無人看管時沒有人可以接手被擱置的換手）\n")
        switch.trace(EV_HOLD_REFUSED, sid=sid or None, why=opt("--why"))
        return REFUSED_RC
    if not sid:
        sys.stderr.write("hold：缺 --sid 且 CLAUDE_CODE_SESSION_ID 未設 ⇒ 無法判斷\n")
        return USAGE_RC
    path = state_path(sid)
    if "--off" in args:
        had = path.exists()
        path.unlink(missing_ok=True)
        switch.trace(EV_HOLD_OFF, sid=sid, had=had)
        sys.stdout.write("HOLD=off\n")
        return 0
    if "--status" in args:
        row = _load(path)
        sys.stdout.write(f"HOLD=on since={row['since']} why={row.get('why')}\n" if row
                         else "HOLD=off\n")
        return 0
    why = (opt("--why") or "").strip()
    if len(why) < MIN_WHY_CHARS:
        sys.stderr.write(f"hold：--why 至少 {MIN_WHY_CHARS} 字（說明為何本任務需要這份上下文）\n")
        return USAGE_RC
    row = {"since": (now or datetime.now()).astimezone().isoformat(), "why": why}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8", newline="\n")
    except OSError as exc:
        sys.stderr.write(f"hold：寫不進狀態檔（{type(exc).__name__}）⇒ 未生效\n")
        return 1
    switch.trace(EV_HOLD_SET, sid=sid, why=why)
    sys.stdout.write(f"HOLD=on since={row['since']}（到下一則真人提示自動失效；--off 立即解除）\n")
    return 0
