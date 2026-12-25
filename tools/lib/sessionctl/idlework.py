"""第七類停判準（DEF-200-706；ADR-XPLAT-004 §2.22；PRD R-4.5.13）：主控自認完成、積壓在、額度足。

WHY：2026-12-07 sid 8636385a 收尾列出「還沒結的」後 7 次 `KEEPWARM_VERDICT=ping` 空轉約 6 小時——
保溫閘只量快取成本、不量工作，ping 的處置字面又是「不做任何判斷」。本檔是單一判準，兩個接點共用：
  · `stop_verdict`：Stop 時推回「去做下一件」，在 `converge` 合成次序排在保溫閘之前並取代它；
  · `wake_verdict`：keepwarm／watch 到保溫點時先問一次，成立 ⇒ `KEEPWARM_VERDICT=work`、不重掛。
積壓清單以**參數**傳入（sessionctl 不 import openitems；hook 組合層讀 `backlog.load`，叫醒端走
`fetch_backlog` 子行程 `openitems.py backlog --json`，同 `openitems_kick` 先例）。
每項 `{id, title}`。判準看狀態不看措辭：判決 CONTINUE ∧ 可做積壓 ≥ 1 ∧ 非合法停；無人窗口 no-op。
防迴圈：每回合至多一次（`stop_hook_active`）、同項 `ITEM_CAP`、整 session `SESSION_CAP`、
真人提示歸零；帳寫不進去視為已達上限（失效往少推走）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import endurance_env
import quota_messages

from . import keepwarm_ledger, park, procstop, roster, seal, switch

EV_STOP, EV_WAKE, EV_IGNORED = "idlework_stop_block", "idlework_wake", "idlework_ignored"
ITEM_CAP, SESSION_CAP, LIST_LIMIT = 3, 10, 3  # 只准下修
FETCH_TIMEOUT = 30
_REPO = Path(__file__).resolve().parents[3]
CMD = "python tools/openitems.py"


@dataclass(frozen=True)
class Verdict:
    kind: str                # "work"｜""（不推）
    why_not: str = ""        # 不推的原因代號（落痕跡）
    top: tuple = ()          # 前 LIST_LIMIT 項 {id, title}
    n: int = 0


def _ledger(sid: str, *, write: bool = False) -> Path:
    root = endurance_env.trace_dir() if write else endurance_env.trace_dir_peek()[0]
    return root / "idlework" / f"{sid}.json"


def read_ledger(sid: str, transcript) -> dict:
    """`{pushes, total}`；真人提示標記變了＝歸零；缺檔／壞檔＝零。"""
    mark = keepwarm_ledger.human_mark(transcript) if transcript is not None else ""
    try:
        row = json.loads(_ledger(sid).read_text(encoding="utf-8"))
        if row.get("human") == mark and isinstance(row.get("pushes"), dict):
            return {"pushes": row["pushes"], "total": int(row.get("total") or 0), "human": mark}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return {"pushes": {}, "total": 0, "human": mark}


def record_push(sid: str, transcript, ids) -> bool:
    """推回／叫醒前記帳；寫不進去回 False（呼叫端不推：失效往少推走）。"""
    row = read_ledger(sid, transcript)
    for one in ids:
        row["pushes"][one] = int(row["pushes"].get(one, 0)) + 1
    row["total"] += 1
    try:
        path = _ledger(sid, write=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8", newline="\n")
    except OSError:
        return False
    return True


def human_stop(sid: str, transcript, now: datetime) -> bool:
    """掌舵者明示停：有效的 `park --done` 標記帶 `human_stop`、且晚於最後一則真人提示。"""
    marker = park.read_marker(sid)
    if not (marker and marker.get("route") == park.ROUTE_DONE and park.credential_ok(marker, now)[0]
            and str(marker.get("human_stop") or "").strip()):
        return False
    last = keepwarm_ledger.human_mark(transcript).split("|")[0] if transcript is not None else ""
    at, parked = procstop.parse_iso(last), procstop.parse_iso(marker.get("parked_at"))
    return not (at is not None and parked is not None and at > parked)


def ci_items(items) -> list:
    """積壓裡的 CI 真紅項（`ci.ci_state == "red"`，同 `openitems.gate` 判準；pending／容量紅不算）：
    保留段就是留給它們的。"""
    return [i for i in items or [] if (i.get("ci") or {}).get("ci_state") == "red"]


def human_recent(transcript, now: datetime) -> bool:
    """掌舵者在 `HALT_QUIESCE_SECONDS` 內打過字（同驅動器讓路判準）；量不到＝否。"""
    at = procstop.parse_iso(keepwarm_ledger.human_mark(transcript).split("|")[0]) if transcript else None  # noqa: E501
    return at is not None and now.timestamp() - at <= quota_messages.HALT_QUIESCE_SECONDS


def shells_running(payload: dict) -> bool:
    """payload `background_tasks` 內有 running 的背景 shell，且不是依設計掛著的 watch／keepwarm
    （DEF-200-706 補洞、OI-20261208-007：2026-12-08 02:12 sid ad3c5c9d 掛著 `runlong … autopilot
    merge` 與 310 秒叫醒計時兩支 running shell，結束時 harness 會叫醒主控，閘仍推回＝假紅）。
    WHY 不豁免 watch／keepwarm：keepwarm 正是第七類停之後才要掛的東西，它的叫醒（到保溫點）本身
    就是「閒置」；watch 無代理在飛時也只是監督，兩者都不是會帶工作回來的事件源。欄位缺席／例外
    ⇒ False（舊 harness 不判）。"""
    try:
        return any(t.get("type") == "shell" and str(t.get("status") or "running") == "running"
                   and not roster.is_supervision_shell(t) for t in roster._tasks(payload) or [])
    except Exception:  # noqa: BLE001 — 判不出＝當作沒有
        return False


def judge(sid: str, transcript, items, ruling, env, *, payload: dict | None = None,
          now: datetime) -> Verdict:
    """純判準（Stop 與叫醒共用）；次序見 ADR §2.22 D2，`why_not` 為落痕跡的原因代號。"""
    def no(why: str) -> Verdict:
        return Verdict("", why)

    if env.get("AUTOSDD_UNATTENDED"):
        return no("unattended")
    if switch.switch_mode(env) != "auto":
        return no("mode")
    if seal.handed_over(sid, env) is not None:
        return no("handed_over")
    if payload is not None and (seal.agents_running(payload, sid) or shells_running(payload)):
        return no("inflight")  # 交卷／背景 shell 結束的通知會叫醒主控
    ctx = roster._scan(Path(transcript), False)["ctx_tokens"] if transcript is not None else None
    if ctx is not None and ctx >= switch.threshold(switch.HARD_CTX_KEY, env)[0]:
        return no("hard_ctx")  # 封存閘負責；新 session 從 OIR 接
    if human_stop(sid, transcript, now):
        return no("done_marker")
    if ruling is None or getattr(ruling, "degraded", False):
        return no("unmeasured")  # 量不到不加派
    if getattr(ruling, "action", "") != "CONTINUE":
        return no(str(getattr(ruling, "action", "unknown")))
    if getattr(ruling, "reserve_until", ""):  # 週保留段：只推 CI 真紅（REQ-QW-92）
        items = ci_items(items)
        if not items:
            return no("reserve")
    if not items:
        return no("empty")
    ledger = read_ledger(sid, transcript)
    left = [i for i in items if ledger["pushes"].get(i["id"], 0) < ITEM_CAP]
    if not left or ledger["total"] >= SESSION_CAP:
        return no("capped")
    return Verdict("work", "", tuple(left[:LIST_LIMIT]), len(left))


def render(top) -> str:
    return "\n".join(f"- {i['id']}｜{i.get('title', '')}" for i in top)


def push_text(sid: str, v: Verdict, ruling) -> str:
    first = v.top[0]["id"]
    return (f"🔴 第七類停（自認完成、積壓在、額度足）：判決 CONTINUE（{ruling.line()}），OIR 還有 "
            f"{v.n} 項你可以自己做的工作：\n{render(v.top)}\n"
            f"現在做第一項：先 `{CMD} claim {first}`，做完 "
            f"`{CMD} close {first} --evidence <SHA>`。\n"
            f"真的不能做 ⇒ 逐項 `{CMD} snooze <id> --until <ISO> --why \"<WHY>\"`，或真屬人決 "
            f"`{CMD} convert <id> --kind human --human-reason <eyes|permission|irreversible|cost|"
            f"external>`；全部處置完再掛 `python tools/sessionctl.py keepwarm --sid {sid}`。"
            "掌舵者明示停 ⇒ `python tools/sessionctl.py park --done --why \"<WHY>\" "
            "--human-stop \"<sid> L<行>\"`。（只推回這一次；第二次 Stop 放行。）")


def _ruling(sid: str, transcript, payload, ruling_fn, event: str):
    if ruling_fn is not None:
        return ruling_fn(sid, transcript)
    from . import ruling_io  # noqa: PLC0415 — lazy：ruling_io 依賴 keepwarm

    return ruling_io.gather(sid, transcript, payload=payload, event=event).ruling


def stop_verdict(payload: dict, env=None, *, backlog=None, yield_oi: bool = False,
                 ruling_fn=None, now: datetime | None = None) -> str:
    """Stop 第七類停閘：回 reason；不推回 ⇒ `""`。`backlog is None`（讀不到）、`yield_oi`（完成閘本
    回合已推）、`stop_hook_active` ⇒ `""`；任何例外 `""`（fail-open）。"""
    env = os.environ if env is None else env
    try:
        if not isinstance(payload, dict) or payload.get("stop_hook_active") or backlog is None \
                or yield_oi:
            return ""
        sid, raw = roster._payload_sid(payload), payload.get("transcript_path")
        if not sid or not isinstance(raw, str) or not Path(raw).is_file():
            return ""
        now = now or datetime.now().astimezone()
        ruling = _ruling(sid, raw, payload, ruling_fn, "Stop")
        if getattr(ruling, "reserve_until", "") and not ci_items(backlog):
            backlog = fetch_backlog(env, sid=sid) or backlog  # hook 傳入的清單不帶 ci 鍵
        v = judge(sid, raw, backlog, ruling, env, payload=payload, now=now)
        if v.kind != "work":
            if v.why_not == "capped":
                switch.trace(EV_IGNORED, sid=sid, where="stop")
            return ""
        if not record_push(sid, raw, [i["id"] for i in v.top]):
            return ""
        switch.trace(EV_STOP, sid=sid, n=v.n, top=v.top[0]["id"])
        return push_text(sid, v, ruling)
    except Exception:  # noqa: BLE001 — hook 內任何例外一律放行
        return ""


def fetch_backlog(env=None, *, runner=None, sid: str = "") -> list | None:
    """叫醒端取數：子行程 `openitems.py backlog --json`（逾時 30 s）；失敗 ⇒ `None`。真行程才外呼
    （同 `openitems_kick`：測試給 `env` 字典時不碰真實 OIR，要驗就注入 `runner(argv)->(rc, out)`）。"""  # noqa: E501
    env = os.environ if env is None else env
    if runner is None and env is not os.environ:
        return None
    root = Path(env.get("CLAUDE_PROJECT_DIR") or _REPO)
    argv = [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(root),
            "backlog", "--json", *(["--sid", sid] if sid else [])]
    try:
        if runner is not None:
            rc, out = runner(argv)
        else:
            proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=FETCH_TIMEOUT, check=False,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            rc, out = proc.returncode, proc.stdout or ""
        # `backlog --json` 的 JSON 清單在倒數第二行，末行是 `OPENITEMS_BACKLOG=…` 判決行
        rows = json.loads(next((ln for ln in reversed(out.splitlines())
                                if ln.lstrip().startswith("[")), ""))
        ok = rc == 0 and isinstance(rows, list) and all(isinstance(r, dict) and r.get("id")
                                                        for r in rows)
        return rows if ok else None
    except Exception:  # noqa: BLE001 — 取數失敗＝退回 ping，不得讓叫醒壞掉
        return None


def done_refusal(env, stop: str, runner=None) -> str:
    """`park --done` 的第七類停檢查：有可自主積壓又沒有 `--human-stop` ⇒ 拒絕訊息；否則 `""`。
    取數讀不到＝不判（fail-open）。"""
    items = fetch_backlog(env, runner=runner)
    if not items or stop:
        return ""
    return (f"❌ park 拒絕：OIR 還有 {len(items)} 項可自主進行的積壓，不得自行宣告收工：\n"
            f"{render(items[:LIST_LIMIT])}\n"
            "先做完或 snooze／convert；若是掌舵者明示停，加 --human-stop \"<sid> L<行>\"（引用"
            "該則真人提示座標）。")


def wake_verdict(sid: str, transcript, env, now: datetime, *, backlog_fn=None, ruling_fn=None,
                 payload: dict | None = None) -> Verdict:
    """keepwarm／watch 到保溫點時問一次；成立（`kind=="work"`）即記帳並落痕跡。永不拋。"""
    try:
        items = (backlog_fn or (lambda: fetch_backlog(env, sid=sid)))()
        if items is None:
            return Verdict("", "unreadable")
        v = judge(sid, transcript, items, _ruling(sid, transcript, payload, ruling_fn, "Stop"),
                  env, payload=payload, now=now)
        if v.kind == "work" and not record_push(sid, transcript, [i["id"] for i in v.top]):
            return Verdict("", "ledger")
        if v.kind or v.why_not == "capped":
            switch.trace(EV_WAKE if v.kind else EV_IGNORED, sid=sid, why=v.why_not, n=v.n)
        return v
    except Exception:  # noqa: BLE001
        return Verdict("", "error")
