# ruff: noqa: E501
"""RV-QW28＝E2E-QW-28：macOS 宿主的沙盒 park（launchd）＋keepwarm 心跳；到點不讓路 ⇒ `platform_unsupported`、零 spawn。

非 mac 宿主判 ENV（DES §17 OI-d 未結）。`AUTOSDD_RV_QW28_FAKE_LAUNCHCTL=1` 供非 mac 宿主自驗案例本體：同一組步驟與斷言，
`launchctl`／`plutil` 換成記憶體外的假替身、平台由產品既有的注入縫給 `darwin`（子行程跑沙盒工具副本，harness 原始碼見
`FAKE_HARNESS`）；全部檢查通過後仍判 ENV、不入 PASS。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from ..driver import EnvMissing
from ..sandbox import Sandbox, projects_dir, slug_of
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, ctl_env, install_tools, tree_clean, write_park_grade_quota
from .sideeffect_lib import events, marker_of, prep_pkg

FAKE_ENV = "AUTOSDD_RV_QW28_FAKE_LAUNCHCTL"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 假 launchctl（狀態檔＝<家>/bin/fake_launchd.json）＋以 darwin 注入縫跑沙盒產品碼。
# argv：<模式 park|keepwarm|fire|list> <參數 JSON>
FAKE_HARNESS = r'''
import json, os, plistlib, sys
root = os.environ["RV_QW28_ROOT"]
sys.path[:0] = [os.path.join(root, "tools", "lib"), os.path.join(root, "tools")]
import engine_resume_job as erj, schedule_backend as sb
state = os.path.join(root, "bin", "fake_launchd.json")
def load():
    return json.load(open(state, encoding="utf-8")) if os.path.exists(state) else {}
def fake_run(argv, *a, **k):
    jobs, verb = load(), argv[1] if len(argv) > 1 else ""
    if argv[0] == "plutil":
        return 0, "OK"
    if argv[0] != "launchctl":
        return 1, ""
    if verb == "bootstrap":
        body = plistlib.loads(open(argv[3], "rb").read())
        jobs[body["Label"]] = {"path": argv[3], "argv": body["ProgramArguments"], "cal": body.get("StartCalendarInterval") or {}}
    elif verb == "bootout":
        jobs.pop(argv[2].rsplit("/", 1)[-1], None)
    elif verb == "list":
        return 0, "PID\tStatus\tLabel\n" + "".join(f"-\t0\t{n}\n" for n in jobs)
    elif verb == "print":
        job = jobs.get(argv[2].rsplit("/", 1)[-1])
        if job is None:
            return 113, ""
        cal = "".join(f'\t\t"{k}" => {v}\n' for k, v in job["cal"].items())
        args = "".join(f"\t\t{x}\n" for x in job["argv"])
        return 0, (f"{argv[2]} = {{\n\tpath = {job['path']}\n\tstate = not running\n\targuments = {{\n{args}\t}}\n"
                   f"\tstream = com.apple.launchd.calendarinterval\n{cal}}}\n")
    json.dump(jobs, open(state, "w", encoding="utf-8"))
    return 0, ""
sb._run = fake_run
sb.LAUNCH_AGENTS_DIR = __import__("pathlib").Path(root) / "bin" / "LaunchAgents"
erj.endurance_env.warn_if_sleepy = lambda *_a, **_k: None
mode, args = sys.argv[1], json.loads(sys.argv[2])
if mode == "list":
    print(fake_run(["launchctl", "list"])[1])
    sys.exit(0)
if mode == "keepwarm":
    from lib.sessionctl import keepwarm
    sys.exit(keepwarm.run(args["sid"], args["transcript"], t_kw_min=1.0, poll_sec=2.0, heartbeat_min=1.0, platform_name="darwin"))
from lib.sessionctl import park_cli
backend = sb.LaunchdBackend()
seams = {"platform": "darwin", "backend": backend,
         "arm": lambda label, argv, cwd, fire, **_k: erj._arm_launchd(backend, label, argv, cwd, fire)}
if mode == "fire":
    argv = load()[args["label"]]["argv"]
    import endurance_env
    at = next(i for i, x in enumerate(argv) if x.endswith("sessionctl.py"))
    args["argv"] = endurance_env.apply_job_env_or_exit(argv[at + 1:])
sys.exit(park_cli.run(args["argv"], seams=seams))
'''


class _Driver:
    """mac 真機＝真 CLI＋launchd；自驗＝`FAKE_HARNESS`。兩者回傳形狀相同。"""

    def __init__(self, sb: Sandbox, fake: bool) -> None:
        self.sb, self.fake = sb, fake
        self.env = ctl_env(sb, extra={"RV_QW28_ROOT": str(sb.root), "PYTHONDONTWRITEBYTECODE": "1"})
        if fake:
            self.harness = sb.root / "bin" / "fake_darwin_harness.py"
            self.harness.parent.mkdir(exist_ok=True)
            self.harness.write_text(FAKE_HARNESS, encoding="utf-8", newline="\n")

    def _argv(self, mode: str, args: dict) -> list[str]:
        return [PY, str(self.harness), mode, json.dumps(args)]

    def park(self, argv: list[str]) -> subprocess.CompletedProcess:
        write_park_grade_quota(self.sb)
        cmd = self._argv("park", {"argv": argv}) if self.fake else [PY, str(self.sb.root / "tools" / "sessionctl.py"), *argv]
        return subprocess.run(cmd, cwd=str(self.sb.root), env=self.env, capture_output=True, text=True, encoding="utf-8",  # noqa: S603
                              errors="replace", timeout=180, creationflags=NOWIN)

    def keepwarm(self, transcript: Path, log: Path) -> subprocess.Popen:
        write_park_grade_quota(self.sb)
        cmd = (self._argv("keepwarm", {"sid": self.sb.sid, "transcript": str(transcript)}) if self.fake else
               [PY, str(self.sb.root / "tools" / "sessionctl.py"), "keepwarm", "--sid", self.sb.sid, "--projects-dir", str(transcript.parent),
                "--min", "1", "--poll-sec", "2", "--heartbeat-min", "1"])
        with log.open("wb") as out:
            proc = popen_into(self.sb.procs, cmd, cwd=str(self.sb.root), env=self.env, stdin=subprocess.DEVNULL, stdout=out,  # noqa: S603
                                    stderr=subprocess.STDOUT, creationflags=NOWIN)
        return proc

    def fire(self, label: str, deadline: datetime) -> str:
        """到點：自驗直接以登記的 argv 跑一次；真機等 launchd 自己點火（標記離開 armed）。"""
        if self.fake:
            r = subprocess.run(self._argv("fire", {"label": label}), cwd=str(self.sb.root), env=self.env, capture_output=True,  # noqa: S603
                               text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=NOWIN)
            return f"rc={r.returncode} out={r.stdout[-300:]!r} err={r.stderr[-400:]!r}"
        while datetime.now().astimezone() < deadline + timedelta(minutes=3):
            if (marker_of(self.sb) or {}).get("status") != "armed":
                break
            time.sleep(5)
        return "launchd"

    def job_labels(self) -> str:
        cmd = self._argv("list", {}) if self.fake else ["launchctl", "list"]
        return subprocess.run(cmd, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace",  # noqa: S603
                              timeout=60, creationflags=NOWIN).stdout


def _fake_claude_path(sb: Sandbox) -> Path:
    """記錄呼叫的 `claude` 替身（零 spawn 判準：`claude_calls.log` 不得出現）。"""
    (sb.root / "bin").mkdir(exist_ok=True)
    log = sb.root / "bin" / "claude_calls.log"
    if os.name == "nt":
        exe = sb.root / "bin" / "claude.cmd"
        exe.write_text(f'@echo %* >> "{log}"\r\n@exit /b 1\r\n', encoding="utf-8")
    else:
        exe = sb.root / "bin" / "claude"
        exe.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit 1\n', encoding="utf-8")
        exe.chmod(0o755)
    return exe


@case("RV-QW28", "quotawall", refs=("E2E-QW-28", "REQ-QW-38", "REQ-QW-61"), lease_minutes=30)
def rv_qw28(ctx: CaseContext) -> None:
    """E2E-QW-28：park 末行與 keepwarm 首行 `backup=absent(platform)`；keepwarm 心跳 ≥2 行；keepwarm 被殺後到點 ⇒
    attempts＝`platform_unsupported`、`status=failed`、handback／通知佇列寫入、零 spawn；`launchctl list` 沙盒前綴 0 殘留。"""
    fake = os.environ.get(FAKE_ENV) == "1"
    if sys.platform != "darwin" and not fake:
        raise EnvMissing("E2E-QW-28 只在 macOS 宿主可跑（DES §17 OI-d）；非 mac 自驗請設 AUTOSDD_RV_QW28_FAKE_LAUNCHCTL=1")
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    drv = _Driver(sb, fake)
    exe = _fake_claude_path(sb)
    pkg = prep_pkg(ctx, sb, ctx_tokens=150_000)
    ctx.check(not tree_clean(sb), f"沙盒工作樹不乾淨：{tree_clean(sb)[:200]}")
    ctx.grant_side_effects(sb, minutes=30, window=False)
    at = datetime.now().astimezone() + timedelta(minutes=4)
    r = drv.park(["park", "--session-id", sb.sid, "--at", at.isoformat(timespec="seconds"), "--note", "realverify QW28", "--pkg", str(pkg), "--claude", str(exe)])
    last = (r.stdout.strip().splitlines() or [""])[-1]
    ctx.evidence(f"park rc={r.returncode} last={last!r} err={r.stderr[-300:]!r}")
    ctx.check(r.returncode == 0, f"park rc={r.returncode}：{r.stderr[-400:]}")
    ctx.check(last.startswith("PARK_VERDICT=armed") and "backup=absent(platform)" in last, f"park 末行缺 backup=absent(platform)：{last}")
    label = marker_of(sb)["jobs"][0]["label"]
    ctx.check(label in drv.job_labels(), f"排程器查不到 {label}")
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    log = sb.root / "bin" / "keepwarm.log"
    proc = drv.keepwarm(tr, log)
    deadline = time.time() + 170
    while time.time() < deadline and proc.poll() is None and log.read_text(encoding="utf-8", errors="replace").count("KEEPWARM_HEARTBEAT") < 2:
        time.sleep(2)
    out = log.read_text(encoding="utf-8", errors="replace")
    alive = proc.poll() is None
    proc.kill()
    proc.wait(timeout=10)
    first = next((ln for ln in out.splitlines() if ln.startswith("KEEPWARM_PLAN")), "")
    beats = out.count("KEEPWARM_HEARTBEAT")
    ctx.evidence(f"keepwarm first={first!r} heartbeat={beats} alive_before_kill={alive}")
    ctx.check("backup=absent(platform)" in first, f"keepwarm 首行缺 backup=absent(platform)：{out[-300:]!r}")
    ctx.check(beats >= 2, f"心跳行數 {beats} < 2：{out[-300:]!r}")
    ctx.evidence(f"fire {drv.fire(label, datetime.fromisoformat(marker_of(sb)['fire_at']))}")
    mk = marker_of(sb)
    names = [e.get("event") for e in events(sb)]
    attempts = (mk.get("attempts") or (mk.get("outcome") or {}).get("attempts") or [])
    chain = next((e for e in events(sb) if e.get("event") == "park_chain_failed"), {})
    attempts = attempts or chain.get("attempts") or []
    ctx.evidence(f"marker status={mk['status']} attempts={attempts} events={names}")
    ctx.check(mk["status"] == "failed", f"標記期望 failed：{mk['status']}")
    ctx.check(bool(attempts) and all(a.get("reason") == "platform_unsupported" for a in attempts), f"attempts 期望 platform_unsupported：{attempts}")
    handbacks = [p.name for p in (sb.home / "handback").rglob("*") if p.is_file() and sb.sid in p.name]
    queued = [p for p in (sb.home / "traces").rglob("*queue*") if p.is_file() and sb.sid[:8] in p.read_text(encoding="utf-8", errors="replace")]
    ctx.check(bool(handbacks), "沒有寫 handback")
    ctx.check(bool(queued), "通知佇列沒有本 sid 的列")
    calls = sb.root / "bin" / "claude_calls.log"
    ctx.check(not calls.exists() and not {"park_spawned", "park_resumed"} & set(names), f"不得有任何 spawn：{names}")
    left = [ln for ln in drv.job_labels().splitlines() if sb.sid[:8] in ln]
    ctx.check(not left, f"launchctl list 沙盒前綴殘留：{left}")
    ev(ctx, "qw28_platform_unsupported", f"heartbeat={beats}；status=failed；handback={handbacks[0]}；零 spawn；排程 0 殘留")
    if fake:
        raise EnvMissing(f"假 launchctl 自驗全項通過（heartbeat={beats}、platform_unsupported、零 spawn）；非 mac 真機，不入 PASS（DES §17 OI-d）")
