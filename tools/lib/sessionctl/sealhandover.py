"""封存交棒完成閘（ADR-XPLAT-004 §2.20.7；DEF-200-703）：封存之後，一定有人叫醒下一棒。

WHY（2026-12-06 sid 75c537aa）：主控依推回文字封存、結束回合，文字承諾「hook 會代為開新視窗」，但
Stop 備援只認 `switch_due` 起點為 dispatch 的標記，且不符就**靜默 PASS、不留痕跡**；無背景任務、
無 park、無 spawn ⇒ 舊視窗閒置 176 分、34 萬 token 的快取冷掉。規格三方假設不一致（推回文案、
keepwarm 在「封存且到期」時停掛、備援只認 dispatch）才是成因，改提示詞治不了。

結構正解：備援不問「C 當初怎麼到期的」，只問「封存已完成、有沒有人會接手」。`assess`（純函式、
不寫檔）回四種 `kind`：`none`（範圍外：無人窗口／模式非 auto／沒有 `.sealed`，不留痕）、
`skip`（合法不開窗，**必留痕**＋原因代號）、`push`（想開卻開不了，推回一次並指路）、
`spawn`（以 detached worker 開窗）。「沒有自主工作、只是等掌舵者」改由 `park --done --why` 明示
（機械可見），不再靠「封存後結束回合」的默契。起點（C／硬線／R2／手動 finalize）不再限制。
`AUTOSDD_SWITCH_BOUNDARY_MODE=notify`＝只出聲不開窗（掌舵者選的退出口，D-3）。
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from . import (
    control,
    handoff,
    park,
    park_chain,
    quotawall_schema,
    roster,
    seal,
    switch,
    switchexec,
)

#: 額度牆（W 列）判決的 reason 前綴：這些情況交 park／keepwarm 負責，不在這裡開窗。
#: 刻意是前綴集合、不重新比門檻（判準單一家＝`switchplan.decide`）。
QUOTA_WAIT = ("wait_reset", "spend_limit", "park", "halt_weekly", "boundary_quota")
EV_EXEC = switchexec.EV_EXEC
_MEMO: dict = {}


@dataclass(frozen=True)
class Assessment:
    kind: str  # none｜skip｜push｜spawn
    why: str = ""
    pkg: Path | None = None
    origin: str = ""  # dispatch｜stop｜seal（讀 switch_due；沒有 ⇒ seal）
    detail: str = ""


NONE = Assessment("none")


def _running(tasks) -> list:
    return [t for t in (tasks or []) if str(t.get("status") or "running") == "running"]


def _human_after(stamp: str | None, transcript) -> bool:
    """封存戳之後有沒有真人提示（人在窗前＝不得搶著換窗）。解不出時刻的提示不算。"""
    import transcript_activity  # noqa: PLC0415 — lazy

    try:
        floor = datetime.fromisoformat(str(stamp).strip().replace("Z", "+00:00")).timestamp()
        prompts = transcript_activity.all_human_prompts(Path(transcript))
    except (ValueError, TypeError, OSError):
        return False
    for prompt in prompts:
        try:  # 單筆壞時戳只略過該筆，不讓它吞掉後面真的有人說話的證據
            if datetime.fromisoformat(str(prompt["at"]).replace("Z", "+00:00")).timestamp() > floor:
                return True
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return False


def attempts(pkg) -> int:
    """本包已嘗試的備援 spawn 次數（以痕跡計：spawned／launch_failed，不靠到期標記欄位）。"""
    return sum(1 for r in park_chain.trace_rows(EV_EXEC)
               if r.get("point") == "stop_fallback" and r.get("package") == str(pkg)
               and r.get("outcome") in ("spawned", "launch_failed"))


def _quota_wait(decision) -> str:
    base = re.split(r"[(+]", str(decision.reason))[0]
    return str(decision.reason) if base in QUOTA_WAIT else ""


def _assess(payload, env, now, plan_fn, preflight, platform_name) -> Assessment:
    if not isinstance(payload, dict) or env.get("AUTOSDD_UNATTENDED"):
        return NONE  # 模式（auto／notify／off）不在範圍判準：封存＝交棒，只有「怎麼接手」看模式
    sid, tp = roster._payload_sid(payload), payload.get("transcript_path")
    if not sid or not isinstance(tp, str) or not tp.strip() or not Path(tp).is_file():
        return NONE
    row = seal.latest_package(sid, env)
    if row is None or not seal.sealed_path(row["path"]).exists():
        return NONE
    pkg, active = Path(row["path"]), bool(payload.get("stop_hook_active"))
    due = switchexec.read_due(sid)
    origin = str(due.get("origin")) if due and due.get("origin") else "seal"

    def out(kind: str, why: str = "", detail: str = "") -> Assessment:
        return Assessment(kind, why, pkg, origin, detail)

    def stuck(why: str, detail: str = "") -> Assessment:  # 想開卻開不了：第一次推回、其後跳過
        return out("skip" if active else "push", why, detail)

    if seal.handed_over(sid, env) is not None or seal._spawned(pkg):  # noqa: SLF001
        return out("skip", "handed_over")
    state = seal.effective(pkg, Path(tp))
    if state != control.SEAL_EFFECTIVE:  # invalidated＝主控在本窗續做；unreadable＝保守不判
        return out("skip", f"not_sealed:{state}")
    if _human_after(seal._stamp(pkg), tp):  # noqa: SLF001
        return out("skip", "human_after_seal")
    tasks = roster._tasks(payload)
    if tasks is None or _running(tasks):
        return out("skip", "no_tasks_field" if tasks is None else "bg_tasks",
                   f"running={len(_running(tasks))}")
    stamp_now = (now or datetime.now()).astimezone()
    marker = park.read_marker(sid)
    if park.credential_ok(marker, stamp_now)[0]:
        return out("skip", "park_done" if marker.get("route") == park.ROUTE_DONE else "park_armed")
    from . import controlfacts, switchfacts  # noqa: PLC0415 — lazy：避免與 keepwarm 成環

    if switchfacts.k1_of(tp):
        return out("skip", "k1_pending")
    if switchfacts.hold_of(sid, tp):
        return out("skip", "hold")
    waiting = _quota_wait((plan_fn or controlfacts.plan)(payload, sid, env, now, trace=False)[1])
    if waiting:
        return out("skip", f"quota:{waiting}")
    gate, why, detail = launch_gate(pkg, env, platform_name, preflight)
    if gate == "skip":
        return out("skip", why, detail)
    return stuck(why, detail) if gate == "stuck" else out("spawn")


def launch_gate(pkg, env, platform_name=None, preflight=None) -> tuple[str, str, str]:
    """「這包會不會被開窗」的無 payload 靜態半邊（`_assess` 與 `switchexec.keepwarm_skip` 共用，
    保溫停掛的前提＝本謂詞為 `ok`）。回 `(ok｜skip｜stuck, why, detail)`：次序 attempts → 總開關模式
    → 平台 → 前置。模式只看 `AUTOSDD_SESSION_SWITCH_MODE`（notify／off＝hook 不開窗）；
    `AUTOSDD_SWITCH_BOUNDARY_MODE` 只管 C 列要不要觸發換手，與封存交棒脫鉤（QA P2-1）。"""
    if env.get("AUTOSDD_UNATTENDED"):
        return "skip", "unattended", ""
    if attempts(pkg) >= switchexec.MAX_ATTEMPTS:  # QA2 P3-1：用盡也推回指路手動，不得只告警
        return "stuck", "attempts_exhausted", ""
    mode = switch.switch_mode(env)
    if mode != "auto":
        return "stuck", f"mode_{mode}", ""
    if (platform_name or sys.platform) != "win32":
        return "stuck", "platform", ""
    left = (preflight or handoff.spawn_preflight)(pkg)
    return ("stuck", "preflight", "；".join(left)[:300]) if left else ("ok", "", "")


def assess(payload, env=None, *, now: datetime | None = None, plan_fn=None, preflight=None,
           platform_name: str | None = None) -> Assessment:
    """純判準，不寫任何檔；任何例外 ⇒ `none`（fail-open）。縫：`plan_fn`／`preflight`／
    `platform_name`。"""
    try:
        return _assess(payload, os.environ if env is None else env, now, plan_fn, preflight,
                       platform_name)
    except Exception:  # noqa: BLE001 — hook 內任何例外一律放行
        return NONE


def _recall(payload, seams: dict) -> Assessment | None:
    """同一個 hook 行程內 `execute` 已判過同一份 payload ⇒ 沿用（git status／額度讀取只付一次）。"""
    real = any(v is not None for v in seams.values())  # converge 帶 `now=None` 不算真縫
    return _MEMO.get("assessment") if not real and _MEMO.get("payload") is payload else None


def _sid_of(payload) -> str:
    return roster._payload_sid(payload) if isinstance(payload, dict) else ""


def _text(a: Assessment) -> str:
    cmd = "python tools/sessionctl.py"
    manual = f"手動執行 `{cmd} handoff --spawn {a.pkg}`"
    done = f"沒有自主工作、只是在等掌舵者 ⇒ `{cmd} park --done --why \"<至少 8 字>\"`"
    why = {"platform": "本平台沒有已驗證的自動開窗載具（非 Windows），hook 不會代為開窗。"
                       f"請照實寫明需{manual}。",
           "mode_notify": "AUTOSDD_SESSION_SWITCH_MODE=notify＝只出聲不開窗，"
                          f"hook 不會代為開窗。請{manual}。",
           "mode_off": "AUTOSDD_SESSION_SWITCH_MODE=off＝換手機制關閉，hook 不會代為開窗，"
                       f"也不會再出聲。請{manual}。",
           "attempts_exhausted": "自動開窗已試到上限仍未成功（桌面已告警），hook 不會再試。"
                                 f"請{manual}。",
           "preflight": f"交接包已封存，但自動開窗的前置不過：{a.detail}。"
                        "修法：commit，或 `git stash create` ＋ tag `*-wip-preserved`，再結束回合，"
                        "hook 會代為開窗。"}.get(a.why, a.why)
    return (f"封存交棒（Stop）：{why}\n{done}。（只推回這一次；第二次 Stop 放行。）")


def execute(payload, env=None, *, now: datetime | None = None, plan_fn=None, launcher=None,
            preflight=None, platform_name: str | None = None) -> Assessment:
    """判準＋副作用：非 `none` 一律留痕；`spawn` ⇒ 先寫意圖、再起 detached worker、清到期標記。
    永不拋；rc 0、永不阻斷（推回文字由 `stop_push` 取）。"""
    env = os.environ if env is None else env
    a = assess(payload, env, now=now, plan_fn=plan_fn, preflight=preflight,
               platform_name=platform_name)
    try:
        sid = _sid_of(payload)
        if a.kind == "none" or not sid:
            _MEMO.update(payload=payload, assessment=a)
            return a
        fields = {"why": a.why, "origin": a.origin, "package": str(a.pkg),
                  **({"detail": a.detail} if a.detail else {})}
        if a.kind != "spawn":
            switchexec._trace(sid, "stop_fallback", "skip" if a.kind == "skip" else "push",  # noqa: SLF001
                              **fields)
            if a.why in ("preflight", "attempts_exhausted"):
                switchexec._alert("交接包無法自動 spawn", f"{a.why} {a.detail}"[:200])  # noqa: SLF001
        else:
            n = park_chain.next_attempt(a.pkg)
            # 意圖先於 spawn 呼叫，才沒有「窗已開、痕跡還沒落」的競態窗（轉送據此判已交棒）
            switch.trace(quotawall_schema.EV_SPAWNING, sid=sid, handoff=str(a.pkg),
                         **{quotawall_schema.SPAWN_ATTEMPT_KEY: n}, origin="stop_fallback")
            pid = (launcher or switchexec.launch_worker)(a.pkg)
            switchexec._trace(sid, "stop_fallback", "spawned" if pid else "launch_failed",  # noqa: SLF001
                              pid=pid, **fields)
            if pid:
                switchexec.clear_due(sid)
                a = replace(a, why="launched")
            else:
                _mark_failed(sid, a.pkg, n, "launch_failed")
                switchexec._alert("備援 spawn 啟動失敗", str(a.pkg))  # noqa: SLF001
                a = replace(a, kind="skip", why="launch_failed")
    except Exception:  # noqa: BLE001 — 備援壞了不得連累其他 Stop 閘
        pass
    _MEMO.update(payload=payload, assessment=a)
    return a


def _mark_failed(sid: str, pkg, attempt, rc) -> None:
    """同 attempt 的失敗列：`seal._spawned` 據此立即不算交棒（不必等 90 秒 TTL）。"""
    switch.trace(quotawall_schema.EV_SPAWNING, sid=sid, handoff=str(pkg), ok=False, rc=rc,
                 **{quotawall_schema.SPAWN_ATTEMPT_KEY: attempt}, origin="stop_fallback")


def worker_failed(pkg, rc: int) -> None:
    """detached worker 結束且 rc≠0：替本包最近一筆未失敗的備援意圖補同 attempt 失敗列。"""
    rows = [r for r in park_chain.trace_rows(quotawall_schema.EV_SPAWNING)
            if str(r.get("handoff")) == str(pkg) and r.get("origin") == "stop_fallback"]
    failed = {r.get(quotawall_schema.SPAWN_ATTEMPT_KEY) for r in rows if quotawall_schema.is_failure_row(r)}  # noqa: E501
    live = [r for r in rows if not quotawall_schema.is_failure_row(r)
            and r.get(quotawall_schema.SPAWN_ATTEMPT_KEY) not in failed]
    if live:
        _mark_failed(handoff._sid_of(Path(pkg)), pkg,  # noqa: SLF001
                     live[-1].get(quotawall_schema.SPAWN_ATTEMPT_KEY), rc)


def stop_push(payload, env=None, **seams) -> str:
    """`converge.stop_verdict` 的交棒分支：想開卻開不了 ⇒ 推回文字；其餘 `""`。"""
    a = _recall(payload, seams) or assess(payload, env, **seams)
    return _text(a) if a.kind == "push" else ""


def will_launch(payload, env=None, **seams) -> bool:
    """這次 Stop 備援會開窗嗎（`check_pending_handoff` 讓路用；與 `execute` 同一謂詞，Stop hook 並行
    時看不到 guard 是否已寫下意圖，所以各自用同一判準算）。"""
    return (_recall(payload, seams) or assess(payload, env, **seams)).kind == "spawn"
