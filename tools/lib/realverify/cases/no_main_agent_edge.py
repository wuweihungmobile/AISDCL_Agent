"""no_main_agent 家族的兩個邊界（OI-20261229-003；QA-1 P1-2／P1-3）。

RV-NMA5 快速啟動關機後重開機：用**真的** `boot_time()`（`GetTickCount64` 不重置，只有登入時刻
看得出重開過），時鐘撥到本次登入後 6 分 ⇒ 只通知、零開窗。
RV-NMA6 park 到點的讓路觀察期內關窗：真排程器登記、用排程 Action 的原命令列起真的 `park --fire`
行程，觀察中關掉替身視窗 ⇒ 標記 `cancelled`、零啟動。

全部在工具副本沙盒、沙盒 sid；不起任何真 claude。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

from .. import fakeclaude
from ..driver import EnvMissing
from . import CaseContext, case
from .no_main_agent import _home, _hook, _setup
from .sentinel import grant_default
from .sessionctl_park import (
    PY,
    ctl,
    get_task,
    install_tools,
    iso_in,
    make_package,
    park_cleanup,
    read_marker,
)

_PATROL_AFTER_LOGON = """
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
root, sid, log = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
from lib.sessionctl import lost_window, lost_window_facts as facts
logon = facts._console_logon_time()
seen, later = logon - 600, datetime.fromtimestamp(logon + 360).astimezone()
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
tx = root / "userhome" / f"{sid}.jsonl"
tx.parent.mkdir(exist_ok=True)
tx.write_text("".join(json.dumps(r) + "\\n" for r in [
    {"type": "user", "timestamp": iso(seen - 100), "message": {"content": "do"}},
    {"type": "assistant", "timestamp": iso(seen - 60), "message": {"stop_reason": "tool_use",
     "content": [{"type": "tool_use", "name": "Edit", "id": "t1"}]}}]), encoding="utf-8")
sessions = root / "userhome" / "no-windows"
sessions.mkdir(exist_ok=True)
born = int((seen - 600) * 1e7) + facts.FILETIME_EPOCH
facts.record_start(sid, now=seen - 600)
facts.write_state({"sid": sid, "deaths": {}, "resumes": [], "observed": [
    {"pid": 4242, "procStart": born, "seen_at": seen, "cwd": str(root)}]})
opened = []
S = {"sessions_dir": sessions, "created_of": lambda p: None, "pid_alive": lambda p: False,
     "transcript": lambda s: tx, "platform": "win32", "repo": root, "quota": lambda: "CONTINUE",
     "resume": lambda *a, **k: opened.append("resume") or 0,
     "spawn": lambda *a, **k: opened.append("spawn") or 0}
env = dict(os.environ, AUTOSDD_SESSION_SWITCH_MODE="auto")
got = [lost_window.on_patrol(sid, log, env=env, S=S, clock=lambda: later) for _ in range(2)]
trace = Path(os.environ["AUTOSDD_TRACE_DIR"]) / "autosdd_session_switch.jsonl"
reached = [r for r in map(json.loads, trace.read_text(encoding="utf-8").splitlines())
           if r.get("site") == "park_announce.announce" or r["event"] == "park_failure_announced"]
told = [d.get("told") for d in facts.read_state(sid)["deaths"].values()]
print(json.dumps({"got": got, "opened": opened, "told": told, "notices": len(reached),
                  "boot": facts.boot_time(),
                  "logon": logon, "ticks_boot": facts._tick_boot_time()}))
"""

_HOLD = """
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
from lib.sessionctl import holder
sys.exit(0 if holder.acquire(sys.argv[2], int(sys.argv[3])) else 1)
"""


def _python(ctx: CaseContext, sb, code: str, *args: str) -> str:
    done = subprocess.run([PY, "-c", code, str(sb.root), *args], capture_output=True,
                          encoding="utf-8", env=sb.env(_home(sb)), cwd=str(sb.root),
                          timeout=120, check=False)
    ctx.check(done.returncode == 0, f"子行程 rc={done.returncode} {done.stderr[-400:]}")
    return done.stdout


@case("RV-NMA5", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"))
def rv_nma5(ctx: CaseContext) -> None:
    """看到視窗活著之後重開過機（含快速啟動）⇒ 只通知一次、零開窗。"""
    if sys.platform != "win32":
        raise EnvMissing("登入時刻只在 Windows 量得到")
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    grant_default(sb)  # 沙盒租約：不給的話通知本身會被副作用隔離擋下
    out = _python(ctx, sb, _PATROL_AFTER_LOGON, sb.sid, str(sb.root / "userhome-patrol.jsonl"))
    got = json.loads(out.strip().splitlines()[-1])
    ctx.check(got["got"] == ["skipped:rebooted"] * 2, f"判定：{got}")
    ctx.check(got["opened"] == [], f"開了窗：{got}")
    # 沙盒租約下實際送出由副作用隔離擋住，仍數得到走到通知站點的次數（連巡兩次只一次）
    ctx.check(got["told"] == [True] and got["notices"] == 1, f"該通知恰一次：{got}")
    ctx.check(got["boot"] >= got["logon"], f"boot_time 早於登入時刻：{got}")
    ctx.evidence(f"RV-NMA5 {got}")


@case("RV-NMA6", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma6(ctx: CaseContext) -> None:
    """讓路觀察中關掉替身視窗 ⇒ `park --fire` 行程把標記改 cancelled、不起 claude、拆排程。"""
    from lib.sessionctl import procstop  # noqa: PLC0415

    sb = ctx.sandbox(probe_hooks=False)
    stand_in = None
    with park_cleanup(sb):
        try:
            _setup(ctx, sb)
            _hook(ctx, sb, "SessionStart")
            stand_in = subprocess.Popen([PY, "-c", "import time; time.sleep(600)"])
            born = procstop.created_filetime(stand_in.pid)
            ctx.check(born is not None, "量不到替身視窗的建立時刻")
            row = sb.home / "userhome" / ".claude" / "sessions" / f"{stand_in.pid}.json"
            row.write_text(json.dumps({"pid": stand_in.pid, "sessionId": sb.sid,
                                       "procStart": born, "entrypoint": "cli"}), encoding="utf-8")
            pkg = make_package(ctx, sb)
            parked = ctl(sb, "park", "--session-id", sb.sid, "--pkg", str(pkg), "--at",
                         iso_in(600), "--next-est", "99")
            ctx.check(parked.returncode == 0, f"park rc={parked.returncode} {parked.stderr[-300:]}")
            label = read_marker(sb.sid, sb.home / "traces")["jobs"][0]["label"]
            task = get_task(label)
            ctx.check(task is not None, f"park 排程查不到 {label}")
            _python(ctx, sb, _HOLD, sb.sid, str(stand_in.pid))  # 主載具在：到點要先觀察
            fire = subprocess.Popen(f'"{PY}" {task["arguments"]}', cwd=task["workdir"],
                                    env=sb.env(_home(sb)), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
            time.sleep(20)
            early = "" if fire.poll() is None else "".join(fire.communicate())
            ctx.check(fire.poll() is None,
                      f"fire 沒有停在觀察期：rc={fire.returncode} {early[-600:]}")
            _hook(ctx, sb, "SessionEnd", reason="prompt_input_exit")
            stand_in.kill()
            stand_in.wait(timeout=30)
            row.unlink()
            _out, err = fire.communicate(timeout=300)
            ctx.check(fire.returncode == 0, f"fire rc={fire.returncode} {err[-400:]}")
        finally:
            if stand_in is not None and stand_in.poll() is None:
                stand_in.kill()
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(marker["status"] == "cancelled", f"park 標記：{marker}")
        ctx.check(marker["outcome"]["event"] == "closed_by_human:prompt_input_exit",
                  f"原因：{marker['outcome']}")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.check(get_task(label) is None, f"park 排程還在：{label}")
        ctx.evidence(f"RV-NMA6 marker={marker['status']} event={marker['outcome']['event']} "
                     f"claude_calls=0")
