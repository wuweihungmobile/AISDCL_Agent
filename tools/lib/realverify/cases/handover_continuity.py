# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""handover_continuity 家族（2026-12-22；掌舵者第 5a 題「自動切換新 Session 關閉舊 Session、不遺漏」）：
RV-HC1 交棒即武裝＋新窗 0 次工具呼叫撞週牆仍到點續跑；RV-HC2 waiting 舊窗可關；RV-HC3 有代理在跑不關；
RV-HC4 快速重試用完新窗出聲並續試。

真 `sessionctl`／planner／Task Scheduler；「claude」一律是沙盒內替身（不燒額度、不開真 claude 視窗）。
行程與排程只碰沙盒自己建立的（完整沙盒 sid／沙盒前綴），絕不碰主控的哨兵、登記檔、行程。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from .. import fakeclaude
from ..driver import EnvMissing
from ..sandbox import REPO, kill_tree
from . import CaseContext, case
from .prd_px_lib import ev
from .sentinel import _env as sentinel_env
from .sentinel import append_limit_event, arm, grant_default, log_events, planner, task_name
from .sessionctl_handoff import fill_main_layer, finalize_reconciled
from .sessionctl_oldwin import IMAGE, _events, _iso, _jsonl, _world, winapi
from .sessionctl_park import PY, axis, get_task, park_cleanup, remove_tasks_like, run, write_quota
from .sideeffect_lib import new_box, prep_pkg
from .wp_e2e_oldwin import _ack as _sandbox_ack
from .wp_e2e_oldwin import _box as _retry_box
from .wp_e2e_oldwin import _decoded_hook_text
from .wp_e2e_oldwin import _world as _retry_world

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _wall(reset: datetime) -> str:
    """週額度撞牆的真字面（2026-12-18 69e6ab81 逐字稿形狀，日期換成本案例要的時刻）。"""
    clock = f"{reset.hour % 12 or 12}:{reset.minute:02d}{'am' if reset.hour < 12 else 'pm'}"
    return f"You've hit your weekly limit · resets {reset:%b} {reset.day}, {clock} · out of usage credits"


def _sentinel(sid: str) -> str:
    return f"AutoSDD_Sentinel_{sid}"


@case("RV-HC1", "handover_continuity", refs=("REQ-CTL-61", "REQ-CTL-66"), sched=True)
def rv_hc1(ctx: CaseContext) -> None:
    """舊窗有哨兵 → 真 `handoff --spawn`（替身新窗）⇒ 新哨兵存在且 NextRunTime 非空、舊哨兵已卸、痕跡
    `sentinel_relayed`。新窗 0 次工具呼叫即撞週牆 ⇒ 真 tick 判 `arm_reset`、排程改到重置時刻；
    重置時刻一過分兩半（OI-20261229-003）：預設（不帶放行開關、新窗已不在）tick 不探測、不起 `claude`，
    留交接並解除哨兵；重掛後開關打開的對照組 tick 判 `probe`、探測通、續跑。"""
    sb, exe = new_box(ctx, mode="fresh_ok", sleep=45)
    with park_cleanup(sb):
        pkg = prep_pkg(ctx, sb, ctx_tokens=None)
        fill_main_layer(pkg)  # 封存判準⑤要求〈下一步確切指令〉含指令
        grant_default(sb)
        from ..transcript import find_transcript  # noqa: PLC0415

        old_transcript = find_transcript(sb.sid)
        ctx.check(old_transcript is not None and pkg.is_file(), "沙盒舊逐字稿／交接包不存在")
        arm(ctx, sb, old_transcript)
        ctx.check(get_task(task_name(sb)) is not None, "交棒前舊 session 應有哨兵")
        rc, out, err = finalize_reconciled(sb, pkg)
        ctx.check(rc == 0, f"finalize rc={rc}｜{out[-400:]}{err[-300:]}".replace("\n", " / "))
        # WHY：本案例本體就是驗交棒接力真的武裝哨兵（沙盒租約＋替身 claude 兜底）
        env = sentinel_env(sb, AUTOSDD_SESSION_SWITCH_MODE="auto")
        new = ""
        try:
            r = run([PY, str(sb.root / "tools" / "sessionctl.py"), "handoff", "--spawn", str(pkg), "--claude", str(exe)], cwd=sb.root, env=env, timeout=200)
            ctx.check(r.returncode == 0, f"spawn rc={r.returncode}\n{r.stdout[-600:]}{r.stderr[-600:]}")
            fresh = [p for p in old_transcript.parent.glob("*.jsonl") if p.stem != sb.sid]
            ctx.check(len(fresh) == 1, f"替身新窗應恰好寫出一支新逐字稿：{fresh}")
            new, new_tp = fresh[0].stem, fresh[0]
            ctx.sched_track(_sentinel(new))
            t = get_task(_sentinel(new))
            ctx.check(t is not None and bool(t["next_run_time"]), f"新 session 哨兵應存在且 NextRunTime 非空：{t}\n{r.stdout[-400:]}{r.stderr[-400:]}")
            ctx.check(get_task(task_name(sb)) is None, "新哨兵成立後舊哨兵應卸除")
            ev(ctx, "new_sentinel_next_run", t["next_run_time"])
            ev(ctx, "old_sentinel_removed", task_name(sb))

            # 新窗 0 次工具呼叫即撞週牆：逐字稿只有交接提示與 harness 的撞線記錄
            # 須落在沙盒租約（30 分）內，且近於一個巡邏間隔（15 分）：更遠的 reset 哨兵只先睡一個間隔（OI-20261225-002 提早恢復）
            reset = (datetime.now().astimezone() + timedelta(minutes=10)).replace(second=0, microsecond=0)
            at = datetime.now().astimezone() - timedelta(seconds=30)
            new_tp.write_text(json.dumps({"type": "user", "uuid": "00000000-0000-4000-8000-0000000000a1", "sessionId": new, "cwd": str(sb.root), "timestamp": _iso(1), "message": {"role": "user", "content": "按交接包繼續"}}) + "\n", encoding="utf-8")
            append_limit_event(new_tp, at, _wall(reset))
            plan = next((sb.root / "tmp").glob(f"*{new}*.md"), None)
            ctx.check(plan is not None, "找不到新哨兵的任務書")
            write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
            tick = planner(sb, "--sentinel-tick", "--plan", str(plan), "--task-name", _sentinel(new), "--claude", str(exe), timeout=300)
            ctx.check("哨兵判定 arm_reset" in tick.stdout, f"應判 arm_reset：rc={tick.returncode}\n{tick.stdout[-700:]}{tick.stderr[-400:]}")
            t = get_task(_sentinel(new))
            due = datetime.fromisoformat(t["next_run_time"]) if t and t["next_run_time"] else None
            ctx.check(due is not None and timedelta(0) <= due - reset < timedelta(minutes=10), f"排程應改到重置時刻之後不遠：due={due} reset={reset}")
            ev(ctx, "rearmed_at_reset", f"reset={reset.isoformat()} next_run={t['next_run_time']}")

            # 重置時刻已過（把撞線記錄改成兩小時前、reset 一小時前）⇒ 到點探測並續跑
            # 替身換模式：探針（無 -r）依 rc=0 結束＝額度通；續跑（-r）往新 session 逐字稿追加一行
            fakeclaude.configure(sb.home, "resume_ok", rc=0, sleep=1, projdir=str(new_tp.parent))
            lines = new_tp.read_text(encoding="utf-8").splitlines()[:1]
            new_tp.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            past = (datetime.now().astimezone() - timedelta(hours=1)).replace(second=0, microsecond=0)
            append_limit_event(new_tp, past - timedelta(hours=1), _wall(past))
            write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
            before = len(fakeclaude.calls(sb.home))
            held = planner(sb, "--sentinel-tick", "--plan", str(plan), "--task-name", _sentinel(new), "--claude", str(exe), timeout=600)
            evs = log_events(sb)
            names = [e["event"] for e in evs]
            refused = [e for e in evs if e["event"] == "sentinel_no_main_window"]
            ctx.check(bool(refused) and refused[-1].get("why") == "no_main_window", f"預設應讀到拒絕收場：{names}\n{(held.stdout + held.stderr)[-600:]}")
            ctx.check(not ({"probed", "resumed"} & set(names)), f"預設不該探測／續跑：{names}")
            ctx.check(len(fakeclaude.calls(sb.home)) == before, f"預設起了 claude：{fakeclaude.calls(sb.home)[before:]}")
            ctx.check(any(sb.home.rglob(f"{new}_no_main_window.md")), "預設沒有留交接")
            ctx.check(get_task(_sentinel(new)) is None, "預設應解除新 session 的哨兵排程")
            ev(ctx, "refused_without_main", f"sentinel_no_main_window；替身呼叫 {before}→{before}；交接已寫、排程已拆")

            # 開關打開的對照組：同一個新 session 重掛哨兵，tick 只在本子行程環境帶開關
            armed = planner(sb, "--arm-sentinel", "--session-id", new, "--transcript", str(new_tp), "--claude", str(exe))
            ctx.check(armed.returncode == 0 and get_task(_sentinel(new)) is not None, f"重掛哨兵失敗 rc={armed.returncode}\n{armed.stdout[-400:]}{armed.stderr[-300:]}")
            plan = next((sb.root / "tmp").glob(f"*{new}*.md"))
            tick = planner(sb, "--sentinel-tick", "--plan", str(plan), "--task-name", _sentinel(new), "--claude", str(exe), timeout=600,
                           AUTOSDD_HEADLESS_AUTOSTART="1")
            names = [e["event"] for e in log_events(sb)]
            probed = [e for e in log_events(sb) if e["event"] == "probed"]
            resumed = [e for e in log_events(sb) if e["event"] == "resumed"]
            ctx.check("哨兵判定 probe" in tick.stdout, f"到點應判 probe：\n{tick.stdout[-600:]}")
            ctx.check(bool(probed) and probed[-1].get("quota_open") is True, f"探測應回額度通：{probed}")
            ctx.check(bool(resumed) and resumed[-1].get("rc") == 0, f"到點應續跑 rc 0：{resumed}｜{names}\n{tick.stdout[-500:]}")
            ev(ctx, "resumed_after_reset", f"rc=0 events={names[-6:]}")
        finally:
            if new:
                remove_tasks_like(_sentinel(new))


def _stand_in(ctx: CaseContext, sb, world: dict, *, child: list[str] | None) -> None:
    """把 `_world` 的替身換成「掛著等人」的形狀：`child=None`＝沒有子行程（ping 自己就是主體）；
    否則＝外殼 cmd → cmd → `child`（同 harness 背景 shell 的行程樹形狀）。登記檔 status=waiting。"""
    if sys.platform != "win32":
        raise EnvMissing("本案例需要 Windows")
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"  # platform-ok: Windows 專屬真機載具
    kill_tree(world["proc"])  # 連子行程一起收（留著會鎖住沙盒目錄）
    world["proc"].wait(timeout=10)
    exe = sb.root / f"stand-in-{world['old'][:11]}" / IMAGE
    exe.parent.mkdir(exist_ok=True)
    shutil.copyfile(system32 / ("PING.EXE" if child is None else "cmd.exe"), exe)
    argv = [str(exe), "-n", "300", "127.0.0.1"] if child is None else [str(exe), "/c", str(system32 / "cmd.exe"), "/c", *child]
    proc = popen_into(sb.procs, argv, cwd=str(sb.root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NOWIN)  # noqa: S603
    time.sleep(1.5)
    api = winapi()
    handle = api.open(proc.pid)
    born = api.created(handle)
    api.close(handle)
    sessions = sb.root / "home" / ".claude" / "sessions"
    for stale in sessions.glob("*.json"):
        stale.unlink()
    (sessions / f"{proc.pid}.json").write_text(json.dumps({"pid": proc.pid, "sessionId": world["old"], "procStart": born, "entrypoint": "cli", "status": "waiting", "cwd": str(sb.root)}), encoding="utf-8")
    world["proc"] = proc


def _ack(sb, world: dict) -> subprocess.CompletedProcess:
    return run([PY, str(REPO / "tools" / "sessionctl.py"), "handoff", "--ack", str(world["pkg"])], cwd=sb.root, env=world["env"], timeout=180)


@case("RV-HC2", "handover_continuity", refs=("REQ-CTL-64", "OI-20261218-018"), sched=True)
def rv_hc2(ctx: CaseContext) -> None:
    """舊窗登記 status=waiting（停在撞額度對話框）：①沒有子行程 ②子行程只有 `sessionctl.py watch`
    外殼 ⇒ 真 `handoff --ack` 後舊窗被關。"""
    sb = ctx.sandbox(probe_hooks=False)
    watch = [PY, "-c", "import time;time.sleep(300)", "tools/sessionctl.py", "watch"]
    for name, child in (("no_child", None), ("supervision_shell_only", watch)):
        world = _world(ctx, sb, stopped=True)
        _stand_in(ctx, sb, world, child=child)
        r = _ack(sb, world)
        ctx.check(r.returncode == 0, f"{name} ack rc={r.returncode}\n{r.stderr[-500:]}")
        try:
            world["proc"].wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        ctx.check(world["proc"].poll() is not None, f"{name}：waiting 舊窗應被關閉：{r.stdout[-600:]}｜{_events(sb, 'oldwin_not_eligible')[-1:]}")
        ev(ctx, f"closed_waiting_{name}", f"pid={world['proc'].pid}")


@case("RV-HC3", "handover_continuity", refs=("REQ-CTL-64",), sched=True)
def rv_hc3(ctx: CaseContext) -> None:
    """不誤殺：同樣 waiting，但①名冊有執行中子代理 ②行程樹有真在幹活的命令 ⇒ 不關、行程仍活。"""
    sb = ctx.sandbox(probe_hooks=False)
    work = [PY, "-c", "import time;time.sleep(300)", "tools/run_root_unittests.py"]
    for name, child, agent in (("running_agent", None, True), ("working_child", work, False)):
        world = _world(ctx, sb, stopped=True, preseed_retries=12)
        _stand_in(ctx, sb, world, child=child)
        if agent:
            projects = next((sb.root / "home" / ".claude" / "projects").iterdir())
            folder = projects / world["old"] / "subagents"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "agent-live.meta.json").write_text(json.dumps({"description": "仍在跑", "model": "sonnet"}), encoding="utf-8")
            _jsonl(folder / "agent-live.jsonl", [
                {"type": "user", "timestamp": _iso(3), "message": {"role": "user", "content": "任務書"}},
                {"type": "assistant", "timestamp": _iso(0.1), "message": {"model": "claude-sonnet", "usage": {"input_tokens": 1, "output_tokens": 1}, "content": [{"type": "tool_use", "id": "t1", "name": "PowerShell", "input": {}}]}}])
        r = _ack(sb, world)
        ctx.check(r.returncode == 0, f"{name} ack rc={r.returncode}\n{r.stderr[-500:]}")
        ctx.check(world["proc"].poll() is None, f"{name}：還在幹活的舊窗不得關：{r.stdout[-500:]}")
        last = _events(sb, "oldwin_not_eligible")[-1]
        ctx.check(last["cond"] == 2, f"{name}：應由條件②擋下：{last}")
        ev(ctx, f"kept_{name}", json.dumps(last["evidence"].get("2"), ensure_ascii=False))


@case("RV-HC4", "handover_continuity", refs=("REQ-CTL-65",), sched=True)
def rv_hc4(ctx: CaseContext) -> None:
    """快速重試 3 次用完：ack 輸出與新窗的 Stop 出聲（含確切關閉指令），且仍登記下一次放慢的重試
    （NextRunTime 非空）；舊窗仍活。"""
    sb, env = _retry_box(ctx)  # 工具副本＋沙盒排程前綴＋沙盒租約（重試排程登記站點需要）
    work = [PY, "-c", "import time;time.sleep(300)", "tools/run_root_unittests.py"]
    world = _retry_world(ctx, sb, env)
    _stand_in(ctx, sb, world, child=work)
    trace = sb.root / "traces" / "oldwin"
    trace.mkdir(parents=True, exist_ok=True)
    with (trace / "events.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
        for _ in range(3):
            fh.write(json.dumps({"event": "oldwin_retry_scheduled", "handoff": str(world["pkg"]), "old": world["old"], "new": world["new"]}) + "\n")
    r = _sandbox_ack(sb, world)
    ctx.check(r.returncode == 0 and world["proc"].poll() is None, f"ack rc={r.returncode}\n{r.stderr[-400:]}")
    said_by_ack = r.stdout[-500:].replace("\n", " / ")
    ctx.check(bool(_events(sb, "oldwin_retry_slowed")), f"缺 oldwin_retry_slowed：{said_by_ack}")
    scheduled = _events(sb, "oldwin_retry_scheduled")[-1]
    ctx.check("NextRunTime" in str(scheduled.get("credential")), f"放慢的重試應已排程（有憑證）：{said_by_ack}｜{scheduled}")
    payload = json.dumps({"hook_event_name": "Stop", "session_id": world["new"], "cwd": str(sb.root), "transcript_path": str(world["new_tr"])})
    hook = subprocess.run([PY, str(sb.root / ".claude" / "hooks" / "sessionctl_guard.py")], cwd=str(sb.root), env=world["env"], input=payload, capture_output=True, encoding="utf-8", errors="replace", timeout=120, creationflags=_NOWIN)  # noqa: S603
    said = _decoded_hook_text(hook.stdout) + hook.stderr
    command = f"sessionctl.py stop --window {world['old']}"
    ctx.check(command in said and "請手動關閉舊視窗" in said, f"新窗 Stop 應出聲並給確切指令：rc={hook.returncode} {said[-600:]}")
    ev(ctx, "new_window_said", command)
    ev(ctx, "slow_retry_credential", str(scheduled["credential"])[:120])


@case("RV-HC5", "handover_continuity", refs=("REQ-CTL-67", "REQ-CTL-68", "REQ-CTL-69"), sched=True)
def rv_hc5(ctx: CaseContext) -> None:
    """字面全改、記錄只剩結構欄位的撞牆：交棒開出的新窗（未 ack）⇒ 真 tick 判 `arm_reset` 到記錄的
    `resetsAt`、落 `limit_wording_unknown`，且撞牆前的舊窗（waiting、無代理）被關。"""
    sb = ctx.sandbox(probe_hooks=False)
    world = _world(ctx, sb, stopped=True)
    projects = next((sb.root / "home" / ".claude" / "projects").iterdir())
    world["new_tr"] = projects / f"{world['new']}.jsonl"
    world["pkg"].with_suffix(".ack").unlink(missing_ok=True)
    _stand_in(ctx, sb, world, child=None)
    traces = sb.root / "traces"
    traces.mkdir(exist_ok=True)
    with (traces / "autosdd_session_switch.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"event": "sentinel_relayed", "sid": world["old"], "new": [world["new"]]}) + "\n")
    reset = (datetime.now().astimezone() + timedelta(minutes=25)).replace(second=0, microsecond=0)
    _jsonl(world["new_tr"], [{"type": "assistant", "timestamp": _iso(0.5), "isApiErrorMessage": True,
                              "error": "rate_limit", "apiErrorStatus": 429, "apiError": "usage_limit_reached",
                              "quotaLimits": {"status": "rejected", "resetsAt": int(reset.timestamp())},
                              "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "Allowance used up"}]}}])
    probe = ("import json,sys,os\nfrom pathlib import Path\n"
             "sys.path[:0]=[os.path.join(sys.argv[1],'tools'),os.path.join(sys.argv[1],'tools','lib')]\n"
             "import quota_limits as q\nfrom lib.sessionctl import sentinel_relay as r\n"
             "import session_resume_planner as p\nfrom datetime import datetime\n"
             "t=Path(sys.argv[3]);e=r.on_patrol_event(sys.argv[2],q.unhandled_limit_event(t),t)\n"
             "d=p.sentinel_decide(e,'',5.0,datetime.now().astimezone())\n"
             "print('DECISION',d['action'],d['reset_at'].isoformat())\n")
    r = run([PY, "-c", probe, str(REPO), world["new"], str(world["new_tr"])], cwd=sb.root, env=world["env"], timeout=240)
    ctx.check(r.returncode == 0 and f"DECISION arm_reset {reset.isoformat()}" in r.stdout, f"rc={r.returncode}\n{r.stdout[-600:]}{r.stderr[-600:]}")
    try:
        world["proc"].wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    ctx.check(world["proc"].poll() is not None, f"撞牆新窗的舊窗應被關：{_events(sb, 'oldwin_not_eligible')[-1:]}")
    rows = (traces / "autosdd_session_switch.jsonl").read_text(encoding="utf-8")
    ctx.check("limit_wording_unknown" in rows and "oldwin_closed_successor_walled" in rows, rows[-600:])
    ev(ctx, "armed_at_record_reset", reset.isoformat())
    ev(ctx, "closed_predecessor", f"pid={world['proc'].pid}")
