"""邊界成本換手 C 列的執行面（ADR-XPLAT-004 §2.20.1 D3；TCS-AutoSwitch §1.1.1 邊界×掛點矩陣）。

WHY：`switchplan.decide` 的 C 列只是純函式；沒有人在 hook 邊界呼叫它，判決就永遠只是一行 status。
本檔是**唯一**把 C 列判決變成動作的地方：四個掛點（PreToolUse 擋派工、Stop 推回封存、Stop 備援
spawn、UserPromptSubmit 轉送）都經 `verdict(payload, point)`，判準一律取 `decide`（不複製）。
模型只做不可取代的一步（寫主控層並 `--finalize`）；hook 不寫主控層（TH-1 理由續成立），封存後的
spawn 由 detached worker 執行（Stop timeout 15 秒，spawn 要等新逐字稿最多 30 秒，故不能同步）。
Stop 備援的判準自 DEF-200-703 起住 `sealhandover.py`（任何有效封存，不論起點）；本檔留薄委派。

八條安全邊界在各掛點的歸屬見 TCS §1.1.1：①②⑤⑥⑦⑧ 經 `decide`（G0／G1／D／k1／hold／quota／agents）；
③背景 shell、④工作樹只有備援 spawn 判（`roster._tasks`、`handoff.spawn_preflight`）。
`notify`（總開關或 `AUTOSDD_SWITCH_BOUNDARY_MODE`，非 Windows 一律）＝只出聲＋推回封存，
不擋派工、不 spawn；
`off`＝連出聲都不做。任何例外一律放行（fail-open，P0）。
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

from . import control, costmodel, handoff, roster, seal, switch, switchplan
from . import handoff_build as build

POINTS = ("pretool", "stop_push", "stop_note", "stop_fallback", "forward")
NOTIFY_LABEL = "邊界換手（僅提示）"
DRAIN_NOTE = "邊界換手已到期，待在飛代理交卷後的下一個邊界執行"
EV_EXEC = "switch_exec"
MAX_ATTEMPTS = 2  # 備援 spawn 同一包最多嘗試次數（失敗交轉送兜底，不在每次 Stop 重試）
_DISPATCH_KEYS = ("subagent_type", "model", "description", "prompt")
_SESSIONCTL = Path(__file__).resolve().parents[2] / "sessionctl.py"
_REPO = Path(__file__).resolve().parents[3]
_SEALED_OK = (control.SEAL_EFFECTIVE, control.SEAL_UNREADABLE)


@dataclass(frozen=True)
class Verdict:
    """`kind`：pass｜block（擋派工）｜push（Stop 推回）｜note（只附一行）｜due（轉送）｜spawn。"""

    kind: str = "pass"
    text: str = ""
    why: str = ""


PASS = Verdict()


# ───────────────────────────────────────────────────────────── switch_due 標記
def due_path(sid: str, base: Path | None = None) -> Path:
    return (base or endurance_env.trace_dir() / "switch") / f"{sid}.switch_due"


def read_due(sid: str, base: Path | None = None) -> dict | None:
    try:
        row = json.loads(due_path(sid, base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return row if isinstance(row, dict) else None


def write_due(sid: str, origin: str, base: Path | None = None, **fields) -> None:
    """記「C 已到期、等封存後執行」；寫不進去只失去備援（轉送仍兜底），不拋。"""
    row = {**(read_due(sid, base) or {}), "origin": origin, "at": datetime.now().astimezone()
           .isoformat(), **fields}
    try:
        path = due_path(sid, base)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8", newline="\n")
    except OSError:
        pass


def clear_due(sid: str, base: Path | None = None) -> None:
    """備援已開窗（到期標記已完成任務）⇒ 刪標記，免得殘留（sid 75c537aa 的檔就是實例）。"""
    try:
        due_path(sid, base).unlink(missing_ok=True)
    except OSError:
        pass


def keepwarm_skip(sid: str, env=None) -> bool:
    """封存且 C 到期 ∧ **備援真的會開窗** ⇒ keepwarm 不掛（REQ-AS-09；`skip_reason` 回
    `switch_due`）：
    有到期標記 ∧ 最新包的 `.sealed` 還在（續跑／自 ack 會刪 `.sealed`，標記即自動失效）∧
    `sealhandover.launch_gate` 為 ok（與 spawn 同一謂詞的靜態半邊：模式／平台／前置／attempts）。
    推回／notify／非 Windows／attempts 用盡時沒有叫醒源，保溫照掛（DEF-200-703 QA P2-2）。"""
    try:
        if read_due(sid) is None:
            return False
        row = seal.latest_package(sid, env)
        if row is None or not seal.sealed_path(row["path"]).exists():
            return False
        from . import sealhandover  # noqa: PLC0415 — lazy：它反向 import 本檔

        gate = sealhandover.launch_gate(Path(row["path"]), os.environ if env is None else env)
        return gate[0] == "ok"
    except Exception:  # noqa: BLE001
        return False


# ───────────────────────────────────────────────────────────── 判決
def _decide(payload, env, now, plan_fn):
    """回 `(sid, transcript, Inputs, Decision)`；任一前提不成立或 C 未到期 ⇒ `None`。
    先用便宜的前置（A、ctx 取自增量累積器）擋掉絕大多數呼叫，到期才付整張決策表的成本。"""
    if not isinstance(payload, dict) or env.get("AUTOSDD_UNATTENDED") \
            or switch.switch_mode(env) == "off" or costmodel.boundary_mode(env) == "off":
        return None
    sid, raw = roster._payload_sid(payload), payload.get("transcript_path")
    if not sid or not isinstance(raw, str) or not Path(raw).is_file():
        return None
    from . import controlfacts, switchfacts  # noqa: PLC0415 — lazy：避免與 keepwarm 成環

    if not costmodel.boundary_due(switchfacts.premium_of(sid, raw, env),
                                  switchfacts.ctx_of(raw), env):
        return None
    inputs, d = (plan_fn or controlfacts.plan)(payload, sid, env, now, trace=False)
    switchplan.trace_plan(sid, d)
    return sid, Path(raw), inputs, d


def _split(reason: str) -> tuple[str, bool]:
    return reason.removesuffix("(notify)"), reason.endswith("(notify)")


def _trace(sid: str, point: str, outcome: str, **fields) -> None:
    switch.trace(EV_EXEC, sid=sid, point=point, outcome=outcome, **fields)


def _alert(title: str, body: str) -> None:
    try:
        import quota_escalation  # noqa: PLC0415 — lazy

        quota_escalation.notify(title, body)
    except Exception:  # noqa: BLE001 — 告警盡力而為
        pass


def _write_dispatch(pkg: Path, payload: dict) -> Path:
    """被擋 `tool_input` 原文落 `<包 stem>.dispatch-<n>.json`（N16：新 session 重派用）。"""
    tool_in = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    n = 1
    while (path := pkg.with_name(f"{pkg.stem}.dispatch-{n}.json")).exists():
        n += 1
    doc = {"tool_name": payload.get("tool_name"), "at": datetime.now().astimezone().isoformat(),
           **{k: tool_in.get(k) for k in _DISPATCH_KEYS}}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return path


def _facts(inputs, env) -> str:
    total = costmodel.boundary_total(env)
    return (f"累計讀取溢價 {inputs.premium or 0:,.0f} ≥ 邊界成本 {total:,.0f}"
            f"（上下文 {inputs.ctx or 0:,}）")


def _seal_steps(pkg) -> str:
    cmd = "python tools/sessionctl.py handoff"
    return (f"把交接包主控層寫完 → {cmd} --finalize {pkg}"
            if pkg else f"{cmd} --build，再寫主控層 → {cmd} --finalize <包路徑>")


#: 封存後的出口（D-2）：封存本身不是叫醒源；沒有自主工作要用 park --done 明示，機械可見。
_WAIT_HUMAN = ("只等掌舵者、沒有自主工作 ⇒ "
               "python tools/sessionctl.py park --done --why \"<≥8 字>\"，不要靠結束回合")


def _after_seal(env, pkg) -> str:
    """封存之後怎麼出：只在 hook 真的會開窗（`switch.opens_window`）時才說「代為開新視窗」。"""
    if switch.opens_window(env):
        return f"封存後直接結束回合，hook 會代為開新視窗（須無背景任務在跑；{_WAIT_HUMAN}）。"
    return ("本平台／總開關模式下 hook 不會代為開窗：封存後請自己跑 python tools/sessionctl.py "
            f"handoff --spawn {pkg or '<包路徑>'}；{_WAIT_HUMAN}。")


def _escape(sid: str) -> str:
    return ("需要保留這段上下文：python tools/sessionctl.py hold --why \"<≥8 字>\"（下一則真人提示"
            "自動失效）；或把 AUTOSDD_SWITCH_BOUNDARY_MODE 設 notify。")


def _block(payload, env, inputs, sid, tp, ensure) -> Verdict:
    pkg = (ensure or handoff.ensure_mechanical)(sid, tp, env=env)
    side = _write_dispatch(Path(pkg), payload)
    write_due(sid, "dispatch", package=str(pkg), dispatch=str(side), tool=payload.get("tool_name"),
              attempts=0)
    _trace(sid, "pretool", "block", package=str(pkg), dispatch=str(side))
    done = inputs.sealed == control.SEAL_EFFECTIVE
    if done:
        todo = ("交接包已封存：請現在結束回合，hook 會在回合結束時代為開新視窗"
                f"（也可自己 --spawn）；{_WAIT_HUMAN}" if switch.opens_window(env)
                else _after_seal(env, pkg))
    else:
        todo = f"請這一回合：{_seal_steps(pkg)}。{_after_seal(env, pkg)}"
    return Verdict("block", (
        f"🔴 邊界換手：{_facts(inputs, env)}，現在是換手邊界（派工前），不再展開 "
        f"{payload.get('tool_name')}。只擋 Agent／Task／Workflow，讀、改、跑測試不擋。\n"
        f"被擋的派工原文已存 {side}（新 session 接手後照它重派）。\n{todo}\n"
        f"若有保溫／watch 背景 shell，先 TaskStop 它們。{_escape(sid)}\n"), "boundary")


def _push_text(inputs, env, sid, pkg, notify: bool) -> str:
    head = NOTIFY_LABEL if notify else "邊界換手"
    return (f"{head}（Stop）：{_facts(inputs, env)}，快取熱時續用每次請求仍多付讀取費。"
            f"現在結束回合是換手邊界——請這一回合封存：{_seal_steps(pkg)}。"
            + ("" if notify else _after_seal(env, pkg))
            + f"{_escape(sid)}（只推回這一次；第二次 Stop 放行。）")


def verdict(payload, point: str, env=None, *, now: datetime | None = None, plan_fn=None,
            ensure=None, launcher=None, preflight=None,
            platform_name: str | None = None) -> Verdict:
    """四個掛點的唯一入口；縫（全可注入）：`plan_fn`／`ensure`／`launcher`／`preflight`。"""
    env = os.environ if env is None else env
    try:
        if point not in POINTS or (point == "pretool" and isinstance(payload, dict)
                                   and payload.get("agent_id")):
            return PASS
        if point == "stop_fallback":  # 通用封存交棒完成閘（§2.20.7）：不再只認 dispatch 起點
            from . import sealhandover  # noqa: PLC0415 — lazy：它反向 import 本檔

            a = sealhandover.execute(payload, env, now=now, plan_fn=plan_fn, launcher=launcher,
                                     preflight=preflight, platform_name=platform_name)
            return Verdict("spawn", why=a.why) if a.kind == "spawn" else Verdict("pass", why=a.why)
        got = _decide(payload, env, now, plan_fn)
        if got is None:
            return PASS
        sid, tp, inputs, d = got
        base, notify = _split(d.reason)
        if base == "boundary_drain" and d.action == "STAY":
            return Verdict("note", DRAIN_NOTE, base)
        if base != "boundary" or d.action != "SWITCH_NOW":
            return PASS
        if point == "forward":
            return PASS if notify else Verdict("due", "", "boundary")
        if point == "pretool":
            if notify:
                return Verdict("note", f"{NOTIFY_LABEL}：{_facts(inputs, env)}；"
                               "notify 模式不擋派工，要換手請自行封存交接包。", "boundary(notify)")
            return _block(payload, env, inputs, sid, tp, ensure)
        if point == "stop_note":  # 附註掛點只認排空附註：不寫 due、不留 push 痕跡
            return PASS
        if read_due(sid) is None:  # 已有 dispatch 標記者保留其 origin（起點只進痕跡，M-SW3）
            write_due(sid, "stop")
        if inputs.sealed in _SEALED_OK:
            return PASS
        pkg = seal.latest_package(sid, env)
        text = _push_text(inputs, env, sid, pkg["path"] if pkg else None, notify)
        _trace(sid, "stop_push", "push", notify=notify)
        return Verdict("push", text, "boundary(notify)" if notify else "boundary")
    except Exception:  # noqa: BLE001 — hook 內任何例外一律放行
        return PASS


def stop_push(payload, env=None, **seams) -> str:
    """Stop 推回封存文字（`converge.stop_verdict` 的 C 分支）；不推回 ⇒ `""`。"""
    got = verdict(payload, "stop_push", env, **seams)
    return got.text if got.kind == "push" else ""


def stop_note(payload, env=None, **seams) -> str:
    """Stop 的「到期但有在飛代理」附註（不推回）；其餘 ⇒ `""`。"""
    got = verdict(payload, "stop_note", env, **seams)
    return got.text if got.kind == "note" else ""


def show_fields(reason: str) -> dict:
    """notify 推回需讓掌舵者在畫面上看到「僅提示」（E2E-AS-16）：回要併入 Stop 輸出的欄位。"""
    return {"systemMessage": reason.splitlines()[0]} if NOTIFY_LABEL in reason else {}


def forward_due(payload, env=None, now: datetime | None = None, **seams) -> bool:
    """UserPromptSubmit 轉送：C 到期（不論快取冷熱、非 K=1 待決〔`decide` 已含〕、非 notify）。"""
    return verdict(payload, "forward", env, now=now, **seams).kind == "due"


# ───────────────────────────────────────────────────────────── Stop 備援 spawn
def launch_worker(pkg, *, runner=None) -> int | None:
    """detached worker（CREATE_NO_WINDOW）跑 `handoff --spawn <包> --origin stop_fallback`。"""
    argv = [sys.executable, str(_SESSIONCTL), "handoff", "--spawn", str(pkg), "--origin",
            "stop_fallback"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    rc, _out, pid = (runner or build.default_runner)(argv, cwd=str(_REPO), env=dict(os.environ),
                                                      creationflags=flags, wait=False)
    return pid if rc == 0 else None


def stop_fallback(payload, env=None, **seams) -> Verdict:
    return verdict(payload, "stop_fallback", env, **seams)


def on_worker_result(pkg, rc: int, origin: str | None) -> None:
    """`handoff --spawn --origin stop_fallback` 結束後記帳；失敗 ⇒ 痕跡＋桌面告警（轉送兜底）。"""
    if origin != "stop_fallback" or rc == 0:
        return
    sid = handoff._sid_of(Path(pkg))
    _trace(sid, "stop_fallback", "worker_failed", rc=rc, package=str(pkg))
    from . import sealhandover  # noqa: PLC0415 — lazy：它反向 import 本檔

    sealhandover.worker_failed(pkg, rc)  # 同 attempt 失敗列：意圖立即失效，不等 TTL
    from . import no_main_window  # noqa: PLC0415 — lazy

    if rc != no_main_window.RC_NO_MAIN_WINDOW:  # 原主視窗不在：`handoff.spawn` 已通知過一次
        _alert("備援 spawn 失敗", f"rc={rc}，請手動 --spawn 或在舊視窗打字讓轉送兜底：{pkg}")


# ───────────────────────────────────────────────────────────── keepwarm 預封存（F′ 載具，TH-5）
def preseal_text(payload: dict, sid: str, ctx: int, pings: int, star: int, env) -> str:
    """保溫帳已達 n* ∧ c > F4 臨界 ∧ 未封存 ⇒ 推回預封存；否則 `""`。hold／K=1 待決不推。"""
    try:
        if ctx <= costmodel.fresh_ctx_threshold(env, followup=0):  # 主控在線：不計後續讀取
            return ""
        row = seal.latest_package(sid, env)
        raw = payload.get("transcript_path")
        if row is not None and isinstance(raw, str) and seal.effective(
                row["path"], Path(raw)) in _SEALED_OK:
            return ""
        from . import switchfacts  # noqa: PLC0415

        if switchfacts.hold_of(sid, raw) or switchfacts.k1_of(raw):
            return ""
        switch.trace(EV_EXEC, sid=sid, point="keepwarm", outcome="preseal", ctx=ctx, pings=pings)
        return (f"預封存（Stop）：保溫帳已達上限（{pings}／{star} 次），上下文 {ctx:,} 已超過"
                f" F4 臨界（{costmodel.fresh_ctx_threshold(env, followup=0):,.0f}），"
                "快取一冷續跑重寫比換新貴。"
                f"請現在預封存：{_seal_steps(row['path'] if row else None)}。"
                f"{_after_seal(env, row['path'] if row else None)}"
                "（只推回這一次；第二次 Stop 放行。）")
    except Exception:  # noqa: BLE001
        return ""
