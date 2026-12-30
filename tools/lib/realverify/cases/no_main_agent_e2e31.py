# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，寬字元計 2 欄、折行會切斷句意。
"""no_main_agent 家族 E2E-NMA-31 整串（OI-20261229-003）：週額度用完 → 人關窗 → 3 天 → 重開。

沙盒裡真的登記哨兵、park、引擎續跑、舊版 CI 派修四種排程（SI 沒有安裝動詞，直接叫它的巡邏行程）：
① 真 `SessionEnd` hook（人關）② 各排程各叫起一次 ③ 重置之後再叫一次還在的 ④ 時鐘撥到 3 天後、
新 sid 跑真 `SessionStart` hook ⑤ `handoff --ack` ⑥ 再跑一次 hook ⑦ 真 `claude -p --model haiku`
一次，證明模型看得到停工時刻。①～⑥ 只有沙盒假 `claude`，被叫到就判失敗。時間用注入，不改系統時間。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .. import fakeclaude, sched
from .. import sandbox as sandbox_mod
from ..sandbox import REPO, Sandbox, write_excludes
from . import CaseContext, case
from . import last_stop as ls
from .lost_window import _hook
from .no_main_agent import _events
from .sentinel import append_limit_event, arm, grant_default, task_name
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
    ps,
    read_marker,
    run,
    task_gone,
    write_quota,
)
from .sideeffect_lib import iso_at

_LEGACY_CI = """
import sys
from datetime import datetime
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
from lib.ciwait import repair
from lib.openitems import schedcache
repair.TASK_NAME = sys.argv[2]  # 不碰真機那支 AutoSDD_CIRepair_Dispatch
rc, line = repair.schedule(sys.argv[3], schedcache.select_backend(), root,
                           datetime.now().astimezone())
print(line)
sys.exit(rc)
"""


def _work_transcript(sb: Sandbox, at: datetime) -> Path:
    """沙盒主控逐字稿：做過真工作（Edit）＋最後一則回覆，放在產品會找的專案目錄。"""
    path = ls._project(sb) / f"{sb.sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    base = {"sessionId": sb.sid, "cwd": str(sb.root), "isSidechain": False, "entrypoint": "cli",
            "timestamp": at.isoformat()}
    usage = {"input_tokens": 100, "output_tokens": 10, "cache_read_input_tokens": 1000}
    say = {"role": "assistant", "model": "claude-opus-5-6", "usage": usage}
    rows = [dict(base, type="user", uuid="u1", message={"role": "user", "content": "接著做 NMA"}),
            dict(base, type="assistant", uuid="a1", message=dict(
                say, id="m1", stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}])),
            dict(base, type="user", uuid="u2", message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}),
            dict(base, type="assistant", uuid="a2", message=dict(
                say, id="m2", stop_reason="end_turn",
                content=[{"type": "text", "text": "改好了，下一步跑測試。"}]))]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8", newline="\n")
    return path


def _mine(sb: Sandbox) -> list[str]:
    root = str(sb.root).lower()
    return sorted(n for n, a in sched.list_actions("AutoSDD_*").items()
                  if sb.sid in n or root in a.lower())


def _fire_until_gone(ctx: CaseContext, name: str, seconds: float = 180) -> None:
    import time  # noqa: PLC0415

    rc, out = ps(f"Start-ScheduledTask -TaskName '{name}' -ErrorAction Stop")
    ctx.check(rc == 0, f"叫不起排程 {name}：{out[:200]}")
    deadline = time.time() + seconds
    while time.time() < deadline and not task_gone(name):
        time.sleep(3)
    ctx.check(task_gone(name), f"叫起後 {seconds:.0f}s 沒有自拆：{name}")


def _fire_legacy_ci(ctx: CaseContext, sb: Sandbox, name: str) -> str:
    """CI 派修用排程器記下的 Action 原命令列、帶沙盒環境起（直接叫排程器會寫到真痕跡目錄）。"""
    task = get_task(name)
    ctx.check(task is not None, f"舊 CI 派修排程不在：{name}")
    done = subprocess.run(f'"{task["execute"]}" {task["arguments"]}', cwd=task["workdir"],
                          env=ls._env(sb), capture_output=True, encoding="utf-8",
                          errors="replace", timeout=180, check=False)
    return f"rc={done.returncode} {done.stdout.strip()[-160:]}"


def _session_start(ctx: CaseContext, sb: Sandbox, sid: str, now: datetime) -> str:
    """以新 sid 跑一次真 `SessionStart` hook，回進模型的文字。"""
    wrapper = sb.write_file("run_session_start.py", ls._WRAPPER)
    payload = {"session_id": sid, "hook_event_name": "SessionStart", "source": "startup",
               "cwd": str(sb.root), "transcript_path": str(ls._project(sb) / f"{sid}.jsonl")}
    env = dict(ls._env(sb), CLAUDE_CODE_SESSION_ID=sid)
    done = subprocess.run([PY, str(wrapper), str(REPO), now.isoformat(), str(ls._HOOK)],
                          input=json.dumps(payload), text=True, encoding="utf-8",
                          capture_output=True, env=env, cwd=str(sb.root), timeout=90,
                          check=False)
    ctx.check(done.returncode == 0, f"SessionStart rc={done.returncode} {done.stderr[-300:]}")
    rows = [json.loads(ln) for ln in done.stdout.splitlines() if ln.startswith("{")]
    return "\n".join(str((r.get("hookSpecificOutput") or {}).get("additionalContext") or "")
                     for r in rows)


def _haiku_sees(ctx: CaseContext, transcript: Path, stopped: str) -> None:
    """⑦ 真 haiku 一次：停工時刻進得到模型看得到的地方。"""
    sb = Sandbox.create(probe_hook=False)
    ctx.sandboxes.append(sb)
    sb.add_repo_hook("SessionStart", ".claude/hooks/context_budget_guard.py")
    seeded = str(uuid.uuid4())
    path = sandbox_mod.projects_dir() / sandbox_mod.slug_of(sb.root) / f"{seeded}.jsonl"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(transcript, path)
        ls._marker(sb, seeded)
        marker = sb.home / "traces" / "lost_window" / f"{seeded}.marker.json"
        data = json.loads(marker.read_text(encoding="utf-8"))
        data["at"] = os.path.getmtime(path)
        marker.write_text(json.dumps(data), encoding="utf-8")
        got = ctx.run_claude(sb, "你的開場資訊裡有一段以 📌 開頭的話。原樣抄出那一行，不要用任何工具。")
        ctx.check(got.rc == 0 and not got.timed_out, f"claude rc={got.rc} {got.stderr[-200:]}")
        ctx.evidence(f"⑦ haiku 回覆：{got.stdout.strip()[:300]}")
        ctx.check("上次停在" in got.stdout and stopped in got.stdout,
                  f"模型沒抄出停下時刻 {stopped}：{got.stdout[:400]!r}")
    finally:
        path.unlink(missing_ok=True)


@case("RV-NMA7", "no_main_agent", refs=("§4.5.17", "OI-20261229-003", "E2E-NMA-31"),
      sched=True, spends_quota=True)
def rv_nma7(ctx: CaseContext) -> None:
    """E2E-NMA-31：週額度用完→關窗→各排程叫起→3 天後重開，全程零啟動且開場接得上。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    write_excludes(sb.root, ("/home/", "/docs/", "/legacy_ci.py", "/pb.yaml", "/run_session_start.py"))
    (sb.home / "handoff").mkdir(exist_ok=True)
    (sb.root / "home" / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "docs" / "06_quality", sb.root / "docs" / "06_quality",
                    dirs_exist_ok=True)
    exe = ensure_fake_claude(sb)
    fakeclaude.configure(sb.home, "fail")
    grant_default(sb)
    ci_name = f"AutoSDD_RVNMA_CIRepair_{sb.sid[:8]}"
    legacy = sb.write_file("legacy_ci.py", _LEGACY_CI)
    with park_cleanup(sb):
        now = datetime.now().astimezone()
        transcript = _work_transcript(sb, now - timedelta(minutes=30))
        write_quota(sb, [axis("five_hour", 20, 240), axis("seven_day", 100, 3 * 1440)])
        _hook(ctx, sb, "SessionStart", sb.sid)
        arm(ctx, sb, transcript)
        sentinel = task_name(sb)
        pkg = make_package(ctx, sb)
        parked = ctl(sb, "park", "--session-id", sb.sid, "--pkg", str(pkg), "--at", iso_in(600),
                     "--next-est", "99")
        ctx.check(parked.returncode == 0, f"park rc={parked.returncode} {parked.stderr[-300:]}")
        park_job = read_marker(sb.sid, sb.home / "traces")["jobs"][0]["label"]
        pb = sb.write_file("pb.yaml", "name: rv-nma31\nsteps: []\n")
        engine = run([PY, str(sb.root / "tools" / "lib" / "engine_resume_job.py"), "--playbook",
                      str(pb), "--at", iso_at(now + timedelta(minutes=10)), "--cwd",
                      str(sb.root)], cwd=sb.root, env=ls._env(sb), timeout=180)
        ctx.check(engine.returncode == 0, f"引擎續跑登記 rc={engine.returncode} {engine.stderr[-300:]}")
        ctx.sched_track(ci_name)
        made = run([PY, str(legacy), str(sb.root), ci_name, "install"], cwd=sb.root,
                   env=dict(ls._env(sb), AUTOSDD_HEADLESS_AUTOSTART="1"), timeout=180)
        ctx.check(made.returncode == 0, f"舊 CI 派修登記：rc={made.returncode} {made.stdout[-300:]}")
        before = _mine(sb)
        ctx.check({sentinel, park_job, ci_name} <= set(before) and len(before) == 4,
                  f"應登記四支（哨兵／park／引擎／CI）：{before}")
        engine_job = next(n for n in before if n not in (sentinel, park_job, ci_name))
        append_limit_event(transcript, now - timedelta(minutes=2), _wall_text(now))
        os.utime(transcript)
        _hook(ctx, sb, "SessionEnd", sb.sid, reason="prompt_input_exit")  # ① 人關窗
        closed = datetime.now().astimezone()
        _fire_until_gone(ctx, engine_job)  # ② 各叫起一次
        said = _fire_legacy_ci(ctx, sb, ci_name)
        _fire_until_gone(ctx, park_job)
        if not task_gone(sentinel):
            _fire_until_gone(ctx, sentinel)
        left = _mine(sb)
        ctx.check(left == [ci_name], f"② 之後只該剩舊 CI 排程：{left}")
        marker = read_marker(sb.sid, sb.home / "traces")
        ctx.check(marker["status"] == "cancelled", f"park 標記：{marker}")
        ctx.check("sentinel_closed_by_human" in _events(sb) or "closed_by_human" in
                  str(marker.get("outcome")), f"沒有人關的判定：{_events(sb)}")
        si = run([PY, str(sb.root / "tools" / "selfimproving.py"), "patrol", "--repo",
                  str(sb.root), "--now", (now + timedelta(days=3)).isoformat(timespec="seconds"),
                  "--dry-run", "--claude", str(exe)], cwd=sb.root,
                 env=dict(ls._env(sb), AUTOSDD_SI_DIR=str(sb.home / "si")), timeout=300)
        ctx.check(si.returncode == 0 and "run-open" not in si.stdout,
                  f"SI 巡邏：rc={si.returncode} {si.stdout[-400:]}{si.stderr[-200:]}")
        write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 4 * 1440)])  # ③ 已重置
        said2 = _fire_legacy_ci(ctx, sb, ci_name)
        ctx.check(not fakeclaude.calls(sb.home), f"①～③ 起了 claude：{fakeclaude.calls(sb.home)}")
        gone = run([PY, str(legacy), str(sb.root), ci_name, "remove"], cwd=sb.root,
                   env=ls._env(sb), timeout=180)
        ctx.check(gone.returncode == 0 and not _mine(sb), f"卸除舊 CI 排程：{gone.stdout}{_mine(sb)}")
        ctx.evidence(f"②③ 排程四支叫起後全數收掉；CI 兩次 {said}｜{said2}；claude 0 次")
        later = now + timedelta(days=3, hours=1)
        new_sid = str(uuid.uuid4())
        block = ls._block(_session_start(ctx, sb, new_sid, later))  # ④
        ctx.evidence(f"④ 停工塊：{block}")
        stopped = ls._local(now - timedelta(minutes=2))
        needles = [stopped, "週額度用完", "已重置", "您關掉視窗", ls._local(closed)[:5], "3 天",
                   "沒做完", "last-stop", "handoff --ack"]
        missing = [n for n in needles if n not in block]
        ctx.check(not missing, f"④ 簡報缺 {missing}\n{block}")
        fresh = dict(ls._env(sb), CLAUDE_CODE_SESSION_ID=new_sid)  # 重開的是新視窗
        out = ctl(sb, "last-stop", extra=fresh)
        ctx.check("LAST_STOP=found" in out.stdout, f"last-stop：{out.stdout[-300:]}{out.stderr[-300:]}")
        record = Path(out.stdout.split("停工紀錄：")[1].splitlines()[0])
        acked = ctl(sb, "handoff", "--ack", str(record), extra=fresh)  # ⑤
        ctx.check(acked.returncode == 0, f"ack rc={acked.returncode} {acked.stderr[-200:]}")
        again = ls._block(_session_start(ctx, sb, str(uuid.uuid4()), later))  # ⑥
        ctx.check(not again, f"⑥ ack 後仍出現：{again!r}")
        ctx.check(not fakeclaude.calls(sb.home), f"起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.check(not _mine(sb), f"殘留排程：{_mine(sb)}")
        _haiku_sees(ctx, transcript, stopped)  # ⑦


def _wall_text(now: datetime) -> str:
    reset = now + timedelta(days=3)
    hour = f"{(reset.hour % 12) or 12}{'am' if reset.hour < 12 else 'pm'}"
    return f"You've hit your weekly limit · resets {reset:%b} {reset.day}, {hour}"
