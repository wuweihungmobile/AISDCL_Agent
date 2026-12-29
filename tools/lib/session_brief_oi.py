"""SessionStart 簡報的三段附註（R217 A5＋W3）：OIR 目視清單、舊窗關閉出聲、sessionctl 殘局公告。

從 `session_brief.py` 抽出（根層護欄層 LOC 分級：該檔逼近上限）。與主檔同紀律：唯讀、零子行程、
任何例外＝不印，簡報失敗不得反過來擋 SessionStart。兩個來源各住自己的套件（openitems／sessionctl），
本檔只是組合點，兩套件彼此不互 import。
"""
from __future__ import annotations

import contextlib
import functools
import io
import os
import sys
from collections.abc import Callable
from pathlib import Path


def _tools_on_path() -> None:
    tools = str(Path(__file__).resolve().parent.parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)


def _open_work(repo: Path) -> tuple[int, list[str]] | None:
    """未結工作項的摘要：判準住 `openitems`、排版住 `sessionctl`，兩個套件在這裡接起來。"""
    from lib.openitems import gate  # noqa: PLC0415
    from lib.sessionctl import last_stop_todo  # noqa: PLC0415

    state = gate.load_state(repo)
    return last_stop_todo.backlog_summary(None if state is None else state.work)


@functools.lru_cache(maxsize=4)
def _last_stop_texts(raw: str, sid: str, resume: bool, repo: str) -> tuple[str, str]:
    """`(給模型, 給人)`；同一個 hook 行程只算一次。任何失敗說「量不到」，不靜默、不擋開場。"""
    try:
        _tools_on_path()
        with contextlib.redirect_stderr(io.StringIO()):
            from lib.sessionctl import last_stop  # noqa: PLC0415

            path = Path(raw)
            if resume:
                hint = last_stop.resume_hint(path)
                return hint, hint.strip()
            return last_stop.brief(path.parent, sid, repo=Path(repo) if repo else None,
                                   backlog=_open_work)
    except Exception as exc:  # noqa: BLE001
        text = f"📌 上次停工資訊量不到（{type(exc).__name__}）。"
        return f"\n{text}\n", text


def _last_stop(payload: dict) -> tuple[str, str]:
    raw = payload.get("transcript_path")
    if payload.get("source") == "compact" or not isinstance(raw, str) or not raw.strip():
        return "", ""  # 壓縮後重注不說
    repo = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""
    return _last_stop_texts(raw, str(payload.get("session_id") or Path(raw).stem),
                            payload.get("source") == "resume", str(repo))


def lead(payload: dict) -> str:
    """簡報最前面：上次停在哪（新開視窗）／重開舊視窗的成本提示。邏輯在 `sessionctl/last_stop`。"""
    return _last_stop(payload)[0]


def human(payload: dict, note: str | None = None) -> str | None:
    """畫面上給人看的 `systemMessage`：停工短版在前、呼叫端原句 `note` 在後；都沒有 ⇒ `None`。"""
    return "\n".join(x for x in (_last_stop(payload)[1], note) if x) or None


def openitems_line() -> str:
    """掌舵者目視清單（DES §5.3）：`listed`＋`escalated` 前 `human_cap` 項＋「另 k 項」。"""
    try:
        _tools_on_path()
        from lib.openitems import gate  # noqa: PLC0415 — 呼叫當下才付 import 成本
        lines = gate.human_lines(gate.load_state())
    except Exception:  # noqa: BLE001 — fail-open
        return ""
    return f" 掌舵者目視清單（OIR）：{'；'.join(lines)}。" if lines else ""


def oldwin_line(sid: str | None) -> str:
    """舊窗關閉出聲（DES §7.1）：本 session 未讀 notice（讀過即標已讀）＋「只提醒」的舊窗 pid。"""
    try:
        _tools_on_path()
        from lib.sessionctl import oldwin  # noqa: PLC0415
        parts = ([oldwin.take_unread_notice(sid)] if sid else []) + oldwin.reminder_lines()
    except Exception:  # noqa: BLE001 — fail-open
        return ""
    text = " ".join(" ".join(p.split()) for p in parts if p)
    return f" {text}" if text else ""


def ctl_line(sid: str | None) -> str:
    """sessionctl 殘局／被切公告（W3；邏輯在 `sessionctl/briefline`，沙盒專案不公告）。"""
    try:
        _tools_on_path()
        from lib.sessionctl import briefline  # noqa: PLC0415
        return briefline.lines(sid)
    except Exception:  # noqa: BLE001 — fail-open
        return ""


def ci_red_note(transcript: object, line: Callable[[], str] | None = None) -> str:
    """CI 非綠看板那一行（`ciwait/local.py`；REQ-AP-CI-48）：只在真實 session 出聲，不擋開窗。"""
    try:
        if line is None:
            _tools_on_path()
            from lib.ciwait import local  # noqa: PLC0415 — 延遲：非真實 session 不付成本
            line = local.brief_line if local.is_real_session(str(transcript or "")) else str
        text = line()
    except Exception as exc:  # noqa: BLE001 — fail-open，但要看得見量不到
        text = f"CI_BOARD=unknown reason=簡報量不到（{type(exc).__name__}）"
    return f" {text}" if text else ""


def si_waiting(obj: dict) -> str:
    """OI-20261229-003：巡邏不起無人視窗；排程到期而本格沒跑時，開場簡報要讓主控看到。"""
    sched = obj.get("schedule") or {}
    last = sched.get("last_skip") or {}
    if last.get("reason") != "no-main-agent" or sched.get("ran_this_cell"):
        return ""
    return "｜🔴 本格排程到期未跑（不起無人視窗），由主控依 SOP 開運轉"


def ruling_snapshot(sid: str | None, transcript=None, model: str | None = None, now=None):
    """SessionStart 額度行的判決（QVD C10；只讀快取、零網路）：判準與取數住 `sessionctl/ruling_io`，
    簡報只呈現（`quota_ruling.brief_line`）。失敗往上拋，由 `session_brief.quota_line` 照實說。"""
    _tools_on_path()
    from lib.sessionctl import ruling_io  # noqa: PLC0415
    return ruling_io.cached(sid or "", transcript, model=model, now=now)


def dispatch_rule(state, decision, now, payload: dict, model=None):
    """派工閘（QVD C1）的注入依賴：hook 把它交給 `quota_gate(rule=…)`（扁平 hub 不 import 套件）。
    組判決失敗回 `None`＝派工閘退回既有 band 判讀（fail-open 不得帶走煞車：halt 帶照舊擋）。"""
    try:
        _tools_on_path()
        from lib.sessionctl import ruling_io  # noqa: PLC0415
        return ruling_io.rule_from_decision(state, decision, now, payload, model)
    except Exception:  # noqa: BLE001 — 見 docstring
        return None


def extra(sid: str | None, openitems: Callable[[], str] | None = None,
          oldwin: Callable[[str | None], str] | None = None,
          ctl: Callable[[str | None], str] | None = None, transcript: object = None,
          ci_red: Callable[[], str] | None = None) -> str:
    """四段附註串接（注入縫給測試；缺席＝真取數）。"""
    return (ci_red_note(transcript, ci_red) + (openitems or openitems_line)()
            + (oldwin or oldwin_line)(sid) + (ctl or ctl_line)(sid))
