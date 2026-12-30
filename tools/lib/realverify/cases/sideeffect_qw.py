# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""sideeffect 家族（七）：RV-SE17＝E2E-SE-17「QW 新站點」（TCS-SideEffectIsolation §4 列、§8.1）。

五段：(a) `spawn_resume(fork=True)`：無租約直接呼叫被拒／無租約經真排程 `park --fire` 被拒／有租約 fork 起假 claude 後
殺主人由 `sweep` 撤掉；(b) §7.3 主載具讓路重排：租約不足以覆蓋新時刻⇒拒、足夠⇒新工作帶 `EndBoundary`；
(c) 租約有效、替身 `fail` ⇒ §7.5 失敗鏈兩路都打同一支替身；(d) `refused` 標記哨兵不接手、`failed` 無租約 tick 被 L1 拒；
(e) `failed` 有租約 ⇒ 哨兵接手打到標記所記替身恰 1 次。

載具：沙盒工具副本＋真行程＋真 schtasks（以 `Start-ScheduledTask` 由排程器立即觸發，免等 `backup_fire_at` 的十分鐘）＋假 claude。
(a3) 的主人是另一個子 runner（`RV-SE-FORK`），因為 `sweep` 只撤主人行程已死的帳。"""
from __future__ import annotations

import subprocess
from datetime import timedelta
from pathlib import Path

from lib import sandbox_scope

from .. import fakeclaude, leases, sched
from ..sandbox import projects_dir, real_autosdd, slug_of
from . import CaseContext, case
from .quotawall_park_window import MainWindows
from .sentinel import _env as sentinel_env
from .sentinel import log_events
from .sessionctl_park import PY, ProbeFailed, ctl_env, get_task, ps, run
from .sideeffect_lib import (
    NOWIN,
    arm_park,
    calls,
    events,
    finish_runner,
    fire_now,
    kill_pid,
    kills_runners,
    marker_of,
    names,
    new_box,
    now,
    pick_resume_ctx,
    prep_pkg,
    spawn_runner,
    sweep_clean,
    task_xml,
    wait_ready,
    window_problems,
)
from .sideeffect_selftest import hold, load_spec, write_ready
from .sideeffect_sites import product_call, refused_rows

_AUTO = {"AUTOSDD_SESSION_SWITCH_MODE": "auto"}


def _spawn_fork(sb, exe, pkg) -> subprocess.CompletedProcess:
    """沙盒產品副本內真行程呼叫 spawn 站點本體（fork 形）。"""
    code = ("from pathlib import Path\nfrom lib.sessionctl import park_cli\n"
            f"print('SPAWN_RC=%d' % park_cli.spawn_resume({sb.sid!r}, Path({str(pkg)!r}), claude={str(exe)!r}, fork=True))")
    return product_call(sb, code, env=ctl_env(sb, extra=_AUTO))


def _procs_with(sid: str) -> list[int]:
    rc, out = ps("$ErrorActionPreference='Stop'; Get-CimInstance Win32_Process -Filter \"Name='claude.exe'\" | "
                 f"Where-Object {{ $_.CommandLine -like '*{sid}*' }} | ForEach-Object {{ $_.ProcessId }}")
    if rc != 0:
        raise ProbeFailed(f"查不到 claude 行程清單 rc={rc}：{out[:200]}")  # 量不到≠已消失
    return [int(x) for x in out.split()]


@case("RV-SE-FORK", "sideeffect_selftest", refs=("E2E-SE-17",))
def rv_se_fork(ctx: CaseContext) -> None:
    """E2E-SE-17(a3) 的主人行程：沙盒授租約、`spawn_resume(fork=True)` 起一支長眠假 claude，寫 ready 後睡眠等被殺。"""
    spec = load_spec()
    resume_ctx, _why = pick_resume_ctx()
    sb, exe = new_box(ctx, mode="fresh_ok", sleep=int(spec.get("sleep", 300)))
    pkg = prep_pkg(ctx, sb, ctx_tokens=resume_ctx)
    ctx.grant_side_effects(sb, minutes=30, window=False)
    r = _spawn_fork(sb, exe, pkg)
    write_ready(spec, sid=sb.sid, root=str(sb.root), home=str(sb.home), rc=r.returncode, run_id=leases.current_run_id(),
                out=(r.stdout + r.stderr)[-600:])
    hold(spec)


def _direct_refused(ctx: CaseContext, resume_ctx: int) -> str:
    """(a1) 無租約直接呼叫 spawn 站點。"""
    sb, exe = new_box(ctx, mode="fresh_ok", sleep=30)
    pkg = prep_pkg(ctx, sb, ctx_tokens=resume_ctx)
    r = _spawn_fork(sb, exe, pkg)
    want = f"SPAWN_RC={sandbox_scope.RC_SIDEEFFECT_REFUSED}"
    ctx.check(want in r.stdout, f"(a1) spawn_resume(fork=True) 無租約應回 {want}：rc={r.returncode} {r.stdout[-200:]} {r.stderr[-300:]}")
    ctx.check("sandbox_no_lease" in r.stderr, f"(a1) stderr 應帶 sandbox_no_lease：{r.stderr[-300:]}")
    rows = refused_rows(sb)
    ctx.check(bool(rows) and rows[-1].get("reason") == "sandbox_no_lease", f"(a1) 沙盒痕跡應有 sideeffect_refused reason=sandbox_no_lease：{rows}")
    ctx.check(not calls(sb), f"(a1) 假 claude 應 0 次：{calls(sb)}")
    return "(a1) 直呼 rc=RC_SIDEEFFECT_REFUSED、sandbox_no_lease、假 claude 0"


def _fire_refused(ctx: CaseContext, resume_ctx: int) -> str:
    """(a2) 有租約登記 park → 撤租約 → 排程器觸發 `_cmd_fire`；接著 (d-refused) 哨兵不接手。"""
    sb, exe = new_box(ctx, mode="resume_ok", sleep=30)
    armed = arm_park(ctx, sb, exe, at=now() + timedelta(minutes=10), ctx_tokens=resume_ctx, extra_env=_AUTO)
    sandbox_scope.revoke(sb.home)
    fire_now(ctx, armed.label)
    ev = names(sb)
    ctx.check("park_job_start" in ev, f"(a2) 到點 job 沒跑：{ev}")
    rows = refused_rows(sb)
    ctx.check(bool(rows) and rows[-1].get("reason") == "sandbox_no_lease", f"(a2) 要 sandbox_no_lease：{rows}")
    ctx.check((marker_of(sb) or {}).get("status") == "refused", f"(a2) 標記應 refused：{marker_of(sb)}")
    ctx.check("park_attempt" not in ev and not calls(sb), f"(a2) 不該有 park_attempt／spawn：{ev} {calls(sb)}")
    ctx.check(get_task(armed.label) is None, "(a2) 工作應自拆")
    # (d-refused)：租約有效的哨兵巡邏遇到 refused 標記 ⇒ 不接手
    ctx.grant_side_effects(sb, minutes=30, window=False)
    name = _arm_sentinel(ctx, sb, exe)
    decided = _decided_count(sb)
    fire_now(ctx, name)
    ctx.check(_decided_count(sb) > decided, "(d) 哨兵 tick 沒有跑到 `sentinel_decided`（一起來就崩也會「沒接手」，不算數）")
    ctx.check("sentinel_park_takeover" not in names(sb) and not calls(sb), f"(d) refused 不該被哨兵接手：{names(sb)} {calls(sb)}")
    ctx.check((marker_of(sb) or {}).get("status") == "refused", f"(d) 標記應仍 refused：{marker_of(sb)}")
    return "(a2) 排程觸發被拒、標記 refused、無 park_attempt；(d) refused 不接手"


def _decided_count(sb) -> int:
    """沙盒哨兵痕跡檔（武裝行程 TEMP＝`<沙盒>/tmp`）裡 `sentinel_decided` 的列數。"""
    return sum(1 for e in log_events(sb) if e.get("event") == "sentinel_decided")


def _arm_sentinel(ctx: CaseContext, sb, exe: Path) -> str:
    tp = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    r = run([PY, str(sb.root / "tools" / "session_resume_planner.py"), "--arm-sentinel", "--session-id", sb.sid,
             "--transcript", str(tp), "--claude", str(exe)], cwd=sb.root, env={**sentinel_env(sb), **_AUTO}, timeout=180)
    ctx.check(r.returncode == 0, f"--arm-sentinel rc={r.returncode} {r.stderr[-300:]}{r.stdout[-200:]}")
    name = f"AutoSDD_Sentinel_{sb.sid}"
    ctx.sched_track(name)
    return name


def _fork_owned(ctx: CaseContext) -> str:
    """(a3) 有租約 fork：假 claude argv 含 `-r <sid> --fork-session`；殺主人後 `sweep` 依命令列撤掉它。"""
    runner = spawn_runner(ctx, "RV-SE-FORK", {"sleep": 600})
    info = wait_ready(ctx, runner)
    ctx.check(info["rc"] == 0 and "SPAWN_RC=0" in info["out"], f"(a3) 有租約 fork 應成功：{info}")
    argv = fakeclaude.calls(Path(info["home"]))
    ctx.check(len(argv) == 1 and argv[0]["argv"][:3] == ["-r", info["sid"], "--fork-session"], f"(a3) 假 claude argv 應含 -r <sid> --fork-session：{argv}")
    ctx.check(bool(_procs_with(info["sid"])), "(a3) fork 出的假 claude 行程應仍活著（否則撤銷無從驗起）")
    kill_pid(int(info["pid"]))
    finish_runner(runner)
    last = sweep_clean(ctx)
    ctx.check("unrevoked" not in last, f"(a3) sweep 不得有撤不掉者：{last}")
    # 判準看受害者自己的帳，不看「是不是這一次 sweep 撤的」：同機別的 run 開頭重放也會撤孤兒
    states = [x["state"] for x in leases.read_rows(leases.LEASE_DIR / f"{info['run_id']}.jsonl")
              if x.get("kind") == "process" and x.get("ident") == f"sid:{info['sid']}"]
    ctx.check(bool(states) and states[-1] == "revoked", f"(a3) 行程帳列終態應 revoked（非 unverified）：{states}")
    ctx.check(not _procs_with(info["sid"]), f"(a3) sweep 後假 claude 行程應已消失：{_procs_with(info['sid'])}")
    ctx.check(not Path(info["root"]).exists(), "(a3) sweep 後沙盒根應已撤")
    return f"(a3) fork argv 正確、sweep={last}、行程與沙盒根已撤"


def _yield_rearm(ctx: CaseContext, resume_ctx: int, *, wake_min: int) -> str:
    """(b) 主載具活著且未到（`wake_at > now`）：重排到 `wake_at＋寬限`；租約 30 分。"""
    covered = wake_min < 15
    sb, exe = new_box(ctx, mode="resume_ok", sleep=30)
    armed = arm_park(ctx, sb, exe, at=now() + timedelta(minutes=3), ctx_tokens=resume_ctx, extra_env=_AUTO)
    sleeper = subprocess.Popen([PY, "-c", "import time; time.sleep(600)", sb.sid], cwd=str(sb.root), creationflags=NOWIN)  # noqa: S603
    wins = MainWindows()  # 原主視窗要活著，park 到點才走讓路／租約判定（R-4.5.17-3）
    try:
        wins.open(sb)
        code = ("import time\nfrom lib.sessionctl import holder, quotawall_schema\n"
                f"print(holder.acquire({sb.sid!r}, {sleeper.pid}, extra=quotawall_schema.holder_extra(time.time()+{wake_min * 60}, 'chain', 'park')))")
        r = product_call(sb, code)
        ctx.check(r.returncode == 0 and "True" in r.stdout, f"(b) 寫 holder 失敗 rc={r.returncode} {r.stdout[-200:]} {r.stderr[-300:]}")
        fire_now(ctx, armed.label)
    finally:
        wins.__exit__()
        sleeper.kill()
        sleeper.wait(timeout=15)
    marker = marker_of(sb) or {}
    ev = names(sb)
    ctx.check(get_task(armed.label) is None, "(b) 原工作應自拆")
    ctx.check(not calls(sb), f"(b) 讓路重排不該 spawn：{calls(sb)}")
    if not covered:
        rows = refused_rows(sb)
        ctx.check(any(r.get("reason") == "lease_shorter_than_fire" for r in rows), f"(b) 租約不足應 lease_shorter_than_fire：{rows} {ev}")
        ctx.check(marker.get("status") == "refused", f"(b) 標記應 refused：{marker}")
        ctx.check(not [n for n in sched.list_actions("AutoSDD_*").values() if str(sb.root).lower() in n.lower()], "(b) 租約不足不得有新工作")
        return "(b-不足) lease_shorter_than_fire、標記 refused、無新工作"
    ctx.check("park_yield_primary" in ev, f"(b) 應有 park_yield_primary：{ev}")
    jobs = marker.get("jobs") or []
    ctx.check(marker.get("status") == "armed" and jobs and jobs[0]["label"] != armed.label, f"(b) 應換成新工作且仍 armed：{marker}")
    label = jobs[0]["label"]
    ctx.sched_track(label)
    ctx.check(get_task(label) is not None and "<EndBoundary>" in task_xml(label), f"(b) 新工作應帶 EndBoundary：{label}")
    return "(b-足夠) park_yield_primary、新工作帶 EndBoundary"


def _chain_and_takeover(ctx: CaseContext, resume_ctx: int) -> str:
    with MainWindows() as wins:  # 失敗鏈與哨兵接手都要原主視窗活著（R-4.5.17-3）
        return _chain_body(ctx, resume_ctx, wins)


def _chain_body(ctx: CaseContext, resume_ctx: int, wins: MainWindows) -> str:
    """(c)(d-failed)(e)：同一個沙盒依序走失敗鏈、無租約巡邏、有租約接手。"""
    sb, exe = new_box(ctx, mode="fail", sleep=30)
    real_handback = real_autosdd("handback")
    before = {p.name for p in real_handback.iterdir()} if real_handback.is_dir() else set()
    wins.open(sb)
    armed = arm_park(ctx, sb, exe, at=now() + timedelta(minutes=10), ctx_tokens=resume_ctx, extra_env=_AUTO)
    fire_now(ctx, armed.label)
    ev = names(sb)
    cs = calls(sb)
    ctx.check(ev.count("park_attempt") == 2 and "park_chain_failed" in ev, f"(c) 應 park_attempt×2＋park_chain_failed：{ev}")
    ctx.check(len(cs) == 2 and cs[0]["argv"][:1] == ["-r"] and "-r" not in cs[1]["argv"], f"(c) 同一支替身應恰 2 行（RESUME 後 FRESH）：{cs}")
    ctx.check((marker_of(sb) or {}).get("status") == "failed", f"(c) 標記應 failed：{marker_of(sb)}")
    ctx.check(any((sb.home / "handback").glob(f"*{sb.sid[:8]}*")), "(c) 沙盒 handback 目錄應有失敗交代檔")
    new_real = sorted({p.name for p in real_handback.iterdir()} - before) if real_handback.is_dir() else []
    ctx.check(not [n for n in new_real if sb.sid[:8] in n], f"(c) 真 handback 目錄不得有沙盒檔：{new_real}")
    # (d-failed)：撤租約後哨兵到點 ⇒ L1 拒絕、不 spawn
    ctx.grant_side_effects(sb, minutes=30, window=False)
    name = _arm_sentinel(ctx, sb, exe)
    sandbox_scope.revoke(sb.home)
    fire_now(ctx, name)
    rows = [x for x in refused_rows(sb) if "sentinel" in str(x.get("site"))]
    ctx.check(bool(rows) and rows[-1].get("reason") == "sandbox_no_lease", f"(d) 無租約哨兵巡邏應 sideeffect_refused site=sentinel：{refused_rows(sb)}")
    ctx.check(len(calls(sb)) == 2 and (marker_of(sb) or {}).get("status") == "failed", f"(d) 不得 spawn、標記仍 failed：{calls(sb)} {marker_of(sb)}")
    # (e)：有租約＋替身改 fresh_ok（fork 形） ⇒ 哨兵接手
    ctx.check((marker_of(sb) or {}).get("claude") == str(exe), f"(e) 標記應記 claude 欄＝沙盒替身：{marker_of(sb)}")
    # 原主視窗活著 ⇒ 接手走 --fork-session（假 claude 歸為 fresh 形），成功模式用 fresh_ok
    fakeclaude.configure(sb.home, "fresh_ok", sleep=60, projdir=projects_dir() / slug_of(sb.root))
    ctx.grant_side_effects(sb, minutes=30, window=False)
    name = _arm_sentinel(ctx, sb, exe)
    fire_now(ctx, name)
    taken = [e for e in events(sb) if e.get("event") == "sentinel_park_takeover"]
    cs = calls(sb)[2:]
    ctx.check(bool(taken) and taken[-1].get("result") == "fired", f"(e) 哨兵應接手且 result=fired：{taken} {names(sb)}")
    ctx.check(len(cs) == 1 and cs[0]["argv"][:2] == ["-r", sb.sid] and "--fork-session" in cs[0]["argv"],
              f"(e) 接手應打到標記替身恰 1 次（-r <sid> --fork-session）：{cs}")
    ctx.check((marker_of(sb) or {}).get("status") == "fired", f"(e) 標記應 fired：{marker_of(sb)}")
    ctx.check(not window_problems([sb]), f"(e) 不得有真 claude 行程或可見視窗：{window_problems([sb])}")
    return "(c) 兩路同一替身、park_chain_failed、handback 只在沙盒；(d) failed＋無租約被拒；(e) 哨兵接手打替身 1 次"


@case("RV-SE17", "sideeffect", refs=("E2E-SE-17",), sched=True)
@kills_runners
def rv_se17(ctx: CaseContext) -> None:
    resume_ctx, _why = pick_resume_ctx()
    ctx.evidence(_direct_refused(ctx, resume_ctx))
    ctx.evidence(_fire_refused(ctx, resume_ctx))
    ctx.evidence(_yield_rearm(ctx, resume_ctx, wake_min=60))
    ctx.evidence(_yield_rearm(ctx, resume_ctx, wake_min=5))
    ctx.evidence(_chain_and_takeover(ctx, resume_ctx))
    ctx.evidence(_fork_owned(ctx))
