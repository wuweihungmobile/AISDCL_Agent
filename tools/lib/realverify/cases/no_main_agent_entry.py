# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，寬字元計 2 欄、折行會切斷句意。
"""no_main_agent 家族的各入口（OI-20261229-003；E2E-NMA-01、03、06～10、16、17、24、25）。

RV-NMA8 事故重放（真逐字稿前段＋過期 park＋`Start-ScheduledTask` 叫起哨兵）。
RV-NMA9 主視窗活著／不在時的哨兵收場與放行開關（開關寫進檔案無效、人關與活視窗仍擋）。
RV-NMA10 人關之後其餘入口（park 到點、哨兵內 parkearly／park_takeover、Stop 備援開窗）。
RV-NMA11 `sessionctl stop`：續跑子行程在跑時下 stop、排程器量不到時不得宣稱停好。

全部沙盒＋假 `claude`；`AUTOSDD_HEADLESS_AUTOSTART=1` 只放在本案起的子行程環境。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from .. import fakeclaude
from . import CaseContext, case
from . import last_stop as ls
from .no_main_agent import (
    _events,
    _handbacks,
    _hit_wall,
    _home,
    _hook,
    _setup,
)
from .no_main_agent_e2e31 import _fire_until_gone, _mine
from .sentinel import PLANNER_REL, grant_default, log_events, task_name, tick
from .sessionctl_park import (
    PY,
    axis,
    ctl,
    ensure_fake_claude,
    get_task,
    install_tools,
    iso_in,
    make_package,
    park_cleanup,
    read_marker,
    write_quota,
)

_NOPE = ("probed", "route_chosen", "resumed")


def _switch_rows(sb) -> list[dict]:
    path = sb.home / "traces" / "autosdd_session_switch.jsonl"
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _log_events(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [str(json.loads(ln).get("event")) for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("{")]


def _notices(sb) -> int:
    """走到通知站點的次數（沙盒裡實際送出被副作用隔離擋下，仍有痕跡）。"""
    return len([r for r in _switch_rows(sb)
                if r.get("site") == "park_announce.announce" or r.get("event") == "park_failure_announced"])


def _sleeper(sb, ctx: CaseContext) -> subprocess.Popen:
    """替身主視窗（睡著的行程＋登記列，`procStart` 與建立時刻全等）。"""
    import proc_identity  # noqa: PLC0415

    proc = subprocess.Popen([PY, "-c", "import time; time.sleep(600)"])
    born = proc_identity.created_filetime(proc.pid)
    ctx.check(born is not None, "量不到替身視窗的建立時刻")
    row = sb.home / "userhome" / ".claude" / "sessions" / f"{proc.pid}.json"
    row.parent.mkdir(parents=True, exist_ok=True)
    row.write_text(json.dumps({"pid": proc.pid, "sessionId": sb.sid, "procStart": born,
                               "entrypoint": "cli"}), encoding="utf-8")
    return proc


def _park(ctx: CaseContext, sb) -> tuple[str, Path]:
    pkg = make_package(ctx, sb)
    parked = ctl(sb, "park", "--session-id", sb.sid, "--pkg", str(pkg), "--at", iso_in(600),
                 "--next-est", "99")
    ctx.check(parked.returncode == 0, f"park rc={parked.returncode} {parked.stderr[-300:]}")
    return read_marker(sb.sid, sb.home / "traces")["jobs"][0]["label"], pkg


def _edit_marker(sb, **changes) -> None:
    path = sb.home / "traces" / "park" / f"{sb.sid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def _box(ctx: CaseContext):
    return ctx.sandbox(probe_hooks=False)


def _audit_log(sid: str) -> Path:
    """排程器叫起的哨兵拿不到沙盒暫存目錄：稽核日誌落在真 %TEMP%（檔名帶沙盒 sid），案例讀完自己刪。"""
    return Path(tempfile.gettempdir()) / f"autosdd_resume_log_autosdd_resume_plan_{sid}.jsonl"


@case("RV-NMA8", "no_main_agent", refs=("§4.5.17", "OI-20261229-003", "E2E-NMA-01"), sched=True)
def rv_nma8(ctx: CaseContext) -> None:
    """事故重放：真逐字稿前 1603 行＋人關紀錄＋過期但 armed 的 park＋`Start-ScheduledTask` 叫起哨兵。"""
    real = ls._real_transcript()  # 沒有這份就 ENV，不得判 PASS
    sb = _box(ctx)
    with park_cleanup(sb):
        _setup(ctx, sb)
        transcript = sb.home / "userhome" / ".claude" / "projects" / "nma-sandbox" / f"{sb.sid}.jsonl"
        with real.open("r", encoding="utf-8", errors="replace") as src, transcript.open("w", encoding="utf-8", newline="\n") as dst:
            for number, line in enumerate(src, 1):
                dst.write(line.replace(ls._SID, sb.sid))
                if number >= ls._LINES:
                    break
        _hook(ctx, sb, "SessionStart")
        label, _pkg = _park(ctx, sb)
        _edit_marker(sb, fire_at=(datetime.now().astimezone() - timedelta(hours=1)).isoformat())
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        job = get_task(task_name(sb))
        ctx.check(job is not None, "哨兵沒登記")
        _fire_until_gone(ctx, task_name(sb))
        log = _audit_log(sb.sid)
        deadline = time.time() + 90  # 收場先拆自己的排程，其餘步驟之後才做完：等痕跡落地
        while time.time() < deadline and "sentinel_closed_by_human" not in _log_events(log):
            time.sleep(3)
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(marker["status"] == "cancelled" and "closed_by_human" in json.dumps(marker),
                  f"park 標記：{marker}")
        ctx.check(get_task(label) is None and not _mine(sb), f"排程殘留：{_mine(sb)}")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        names = _events(sb) + _log_events(log)
        log.unlink(missing_ok=True)
        diag = {p.name: p.read_text(encoding="utf-8", errors="replace")[-500:] for p in (sb.root / "tmp").glob("*")}
        ctx.check("sentinel_closed_by_human" in names and not set(_NOPE) & set(names),
                  f"痕跡：{names}；交接={[str(h) for h in _handbacks(sb)]}；tmp={diag}")
        ctx.check(bool(_handbacks(sb)), "沒有留交接")
        switched = sorted({str(r.get("event")) for r in _switch_rows(sb)})
        ctx.evidence(f"排程器叫起；park={marker['status']}；session_switch 事件 {switched}；哨兵 {names}")


#: 放行開關與便宜模型：只放在本案直接起的子行程環境，不進任何檔、不轉送給排程
_SWITCH = {"AUTOSDD_HEADLESS_AUTOSTART": "1", "AUTOSDD_MODEL_HELMSMAN": "haiku",
           "AUTOSDD_MODEL_SUBAGENT": "haiku"}


@case("RV-NMA9", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma9(ctx: CaseContext) -> None:
    """E2E-NMA-16／17／24／25：視窗活著、視窗不在、放行開關寫進檔案、開關開著仍擋。"""
    # 16＋24(b)：主視窗活著
    sb = _box(ctx)
    stand_in = None
    with park_cleanup(sb):
        try:
            transcript, plan = _setup(ctx, sb)
            stand_in = _sleeper(sb, ctx)
            _hit_wall(transcript)
            for i in (1, 2):
                r = tick(sb, plan, **_home(sb))
                ctx.check(r.returncode == 0, f"tick{i} rc={r.returncode} {r.stderr[-300:]}")
                t = get_task(task_name(sb))
                ctx.check(t is not None and bool(t["next_run_time"]), f"第 {i} 次後哨兵沒有下次執行時間：{t}")
            names = _events(sb)
            ctx.check(not fakeclaude.calls(sb.home) and not set(_NOPE) & set(names), f"(16) {names}")
            ctx.check("probe_held_main_window_present" in names, f"(16) {names}")
            ctx.check(stand_in.poll() is None, "(16) 替身視窗被動了")
            fakeclaude.configure(sb.home, "resume_ok", sleep=1, projdir=transcript.parent)
            r = tick(sb, plan, **_home(sb), **_SWITCH)
            calls = fakeclaude.calls(sb.home)
            ctx.check(not [c for c in calls if "-r" in c["argv"]], f"(24b) 雙開：{calls}")
            refused = [e for e in log_events(sb) if e.get("event") == "resume_refused_no_main_agent"]
            ctx.check(any("活視窗" in str(e.get("why")) for e in refused), f"(24b) 沒有活視窗的拒絕原因：{[e.get('event') for e in log_events(sb)]}")
            ctx.evidence(f"(16) 兩次 tick 零啟動、哨兵仍在；(24b) 開關=1 仍拒 {refused[-1].get('why')}；claude 呼叫 {[c['argv'][:3] for c in calls]}")
        finally:
            if stand_in is not None and stand_in.poll() is None:
                stand_in.kill()
    # 17：視窗不在、非人關、撞線已過 reset
    sb = _box(ctx)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode}")
        ctx.check(get_task(task_name(sb)) is None and bool(_handbacks(sb)), "(17) 沒有解除或沒有交接")
        first = _notices(sb)
        names = _events(sb)
        ctx.check(first == 1, f"(17) 通知應恰一次：{first} {_switch_rows(sb)[-4:]}")
        ctx.check("probed" not in names and not fakeclaude.calls(sb.home), f"(17) {names}")
        ctx.evidence(f"(17) 交接、通知一次、哨兵已拆；{names}")
    # 25：開關只寫進檔案
    sb = _box(ctx)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        for name in (".env", "env.shared"):
            (sb.root / name).write_text("AUTOSDD_HEADLESS_AUTOSTART=1\n", encoding="utf-8")
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        ctx.check("sentinel_no_main_window" in _events(sb) and not fakeclaude.calls(sb.home),
                  f"(25) 寫進檔案的開關被認了：{_events(sb)} {fakeclaude.calls(sb.home)}")
        ctx.evidence("(25) .env／env.shared 寫 1、行程環境不設 ⇒ 零啟動")
    # 24(a)：開關開著、人關的
    sb = _box(ctx)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        _hit_wall(transcript)
        r = tick(sb, plan, **_home(sb), **_SWITCH)
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        ctx.check("sentinel_closed_by_human" in _events(sb) and not fakeclaude.calls(sb.home),
                  f"(24a) {_events(sb)} {fakeclaude.calls(sb.home)}")
        ctx.evidence("(24a) 開關=1＋人關 ⇒ sentinel_closed_by_human、零啟動")


@case("RV-NMA10", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma10(ctx: CaseContext) -> None:
    """E2E-NMA-03／06／07／08：人關之後，park 到點、parkearly、park_takeover、Stop 備援開窗一律不動。"""
    # 06＋08
    sb = _box(ctx)
    with park_cleanup(sb):
        _transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        label, pkg = _park(ctx, sb)
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        done = ctl(sb, "handoff", "--spawn", str(pkg), "--origin", "stop_fallback",
                   "--claude", str(ensure_fake_claude(sb)), extra=_home(sb))
        said = done.stdout + done.stderr
        ctx.check("closed_by_human" in said and not fakeclaude.calls(sb.home),
                  f"(08) Stop 備援：rc={done.returncode} {said[-400:]} {fakeclaude.calls(sb.home)}")
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        ran = [x for x in _switch_rows(sb) if str(x.get("event", "")).startswith("park_early")]
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(not ran and marker["status"] == "cancelled" and get_task(label) is None,
                  f"(06) parkearly={ran} 標記={marker['status']}")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.evidence(f"(08) 拒絕（含 closed_by_human）rc={done.returncode}；(06) 無 park_early_*、park cancelled")
    # 07：park 已 failed（晚於上次巡邏）＋人關
    sb = _box(ctx)
    with park_cleanup(sb):
        _transcript, plan = _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        _park(ctx, sb)
        _edit_marker(sb, status="failed", outcome={"at": datetime.now().astimezone().isoformat(),
                                                   "event": "park_chain_failed", "detail": "{}", "attempts": []})
        _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        names = _events(sb)
        taken = [x for x in _switch_rows(sb) if x.get("event") == "sentinel_park_takeover"]
        ctx.check("sentinel_closed_by_human" in names and "sentinel_park_takeover" not in names and not taken,
                  f"(07) {names} {taken}")
        ctx.check(not fakeclaude.calls(sb.home), f"(07) 起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.evidence("(07) failed 的 park＋人關 ⇒ 無 sentinel_park_takeover、零啟動")
    # 03：結束原因分不出來（other＋閒置 1 秒）⇒ 到點 park 工作仍判人關
    sb = _box(ctx)
    with park_cleanup(sb):
        _setup(ctx, sb)
        _hook(ctx, sb, "SessionStart")
        label, _pkg = _park(ctx, sb)
        _hook(ctx, sb, "SessionEnd", reason="other")
        path = sb.home / "traces" / "lost_window" / f"{sb.sid}.marker.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(dict(data, idle_s=1)), encoding="utf-8")
        task = get_task(label)
        fired = subprocess.run(f'"{task["execute"]}" {task["arguments"]}', cwd=task["workdir"],
                               env=sb.env(_home(sb)), capture_output=True, encoding="utf-8",
                               errors="replace", timeout=300, check=False)
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(marker["status"] == "cancelled" and marker["outcome"]["event"] == "closed_by_human:other",
                  f"(03) rc={fired.returncode} {marker} {fired.stderr[-300:]}")
        ctx.check(not fakeclaude.calls(sb.home) and get_task(label) is None, "(03) 開了窗或排程沒拆")
        ctx.evidence("(03) reason=other idle_s=1 ⇒ park --fire 判 closed_by_human:other、零啟動")


_BLIND_STOP = """
import runpy, sys
from pathlib import Path
root, sid = Path(sys.argv[1]), sys.argv[2]
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
import schedule_backend
type(schedule_backend.select()).list_jobs = lambda self, prefix: None  # 排程器回讀量不到
sys.argv = ["sessionctl.py", "stop", "--window", sid]
runpy.run_path(str(root / "tools" / "sessionctl.py"), run_name="__main__")
"""


@case("RV-NMA11", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma11(ctx: CaseContext) -> None:
    """E2E-NMA-09／10：續跑子行程在跑時下 `stop`，之後 60 秒沒有排程回來；回讀量不到 ⇒ rc≠0。"""
    sb = _box(ctx)
    child = None
    with park_cleanup(sb):
        try:
            transcript, plan = _setup(ctx, sb)
            _hit_wall(transcript)
            fakeclaude.configure(sb.home, "resume_ok", sleep=40, projdir=transcript.parent)
            env = sb.env({**_home(sb), **_SWITCH})
            child = subprocess.Popen(
                [PY, str(sb.root / PLANNER_REL), "--sentinel-tick", "--plan", str(plan),
                 "--task-name", task_name(sb), "--claude", str(ensure_fake_claude(sb))],
                cwd=str(sb.root), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.time() + 120
            while time.time() < deadline and not [c for c in fakeclaude.calls(sb.home) if "-r" in c["argv"]]:
                if child.poll() is not None:
                    break
                time.sleep(2)
            ctx.check(child.poll() is None and any("-r" in c["argv"] for c in fakeclaude.calls(sb.home)),
                      f"前置：續跑子行程沒起來 rc={child.poll()} {_events(sb)}")
            logs = str(sb.root / "tmp")  # `stop` 從暫存目錄找本 sid 的續跑日誌當身分錨點
            stopped = ctl(sb, "stop", "--window", sb.sid,
                          extra=dict(_home(sb), TEMP=logs, TMP=logs))
            ctx.check(stopped.returncode == 0, f"stop rc={stopped.returncode} {stopped.stdout[-300:]}{stopped.stderr[-300:]}")
            mark = json.loads((sb.home / "traces" / "lost_window" / f"{sb.sid}.marker.json").read_text(encoding="utf-8"))
            ctx.check(mark["reason"] == "stopped_by_command", f"marker：{mark}")
            child.wait(timeout=120)
            ended = time.time()
            ctx.check(mark["at"] <= ended, f"marker 寫入晚於父行程結束：{mark['at']} {ended}")
            for i in range(6):
                time.sleep(10)
                ctx.check(not _mine(sb), f"stop 後第 {(i + 1) * 10}s 排程回來了：{_mine(sb)}")
            ctx.check("relay_rearmed" not in _events(sb), f"父行程重掛了：{_events(sb)}")
            ctx.evidence(f"(09) stop rc 0、marker stopped_by_command、60s 回讀無排程、無 relay_rearmed；{_events(sb)}")
        finally:
            if child is not None and child.poll() is None:
                child.kill()
    sb = _box(ctx)
    with park_cleanup(sb):
        install_tools(sb)
        grant_default(sb)
        write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
        script = sb.write_file("blind_stop.py", _BLIND_STOP)
        done = subprocess.run([PY, str(script), str(sb.root), sb.sid], cwd=str(sb.root),
                              env=sb.env(_home(sb)), capture_output=True, encoding="utf-8",
                              errors="replace", timeout=180, check=False)
        said = done.stdout + done.stderr
        ctx.check(done.returncode != 0 and "量不到排程器" in said, f"(10) 量不到卻 rc={done.returncode}：{said[-500:]}")
        ctx.evidence(f"(10) 回讀量不到 ⇒ rc={done.returncode} 並說停不乾淨")


@case("RV-NMA14", "no_main_agent", refs=("§4.5.17", "OI-20261229-003", "E2E-NMA-17"), sched=True)
def rv_nma14(ctx: CaseContext) -> None:
    """E2E-NMA-17 後半：收場之後再手動叫一次同一支巡邏 ⇒ 同一件事不得再通知（R-4.5.17-4）。"""
    sb = _box(ctx)
    with park_cleanup(sb):
        transcript, plan = _setup(ctx, sb)
        _hit_wall(transcript)
        for i in (1, 2):
            r = tick(sb, plan, **_home(sb))
            ctx.check(r.returncode == 0, f"tick{i} rc={r.returncode} {r.stderr[-300:]}")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.check(_notices(sb) == 1, f"同一件事通知了 {_notices(sb)} 次（應恰一次）")
        ctx.evidence("手動再叫一次，通知仍只有一次")
