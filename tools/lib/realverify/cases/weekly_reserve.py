# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""quotawall 家族：週額度保留段與乾涸期零 token 佇列（TCS-QuotaWall E2E-QW-90／91）。

兩案皆零 claude token：額度走 T5 端點替身，Stop 走 repo 真 hook 行程，RV-QW91 走沙盒前綴的真 schtasks。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timedelta

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev, ok_responder, t5, t5_sandbox_env, usage_payload
from .sessionctl_park import PY, run
from .wp_e2e_drive import _disarm_prefix, _drive_setup, _events_of, _prefix_next_runs
from .wp_lib import wait_until
from .wp_oir import CLI, oi

_HOOK = REPO / ".claude" / "hooks" / "sessionctl_guard.py"
_DAYS5 = 5 * 1440  # 週軸距重置 5 天 ⇒ 保留量 min(12, 2×5)＝10pp，≥90% 進保留段


def _axes(week_pct: float):
    return lambda: usage_payload(five_hour=(10, 200), seven_day=(week_pct, _DAYS5))


def _stop(sb, env: dict, transcript) -> str:
    """真 Stop hook（repo 守衛行程）；回 `decision:block` 的 reason（放行＝空字串）。"""
    payload = {"hook_event_name": "Stop", "session_id": sb.sid, "transcript_path": str(transcript),
               "cwd": str(sb.root), "background_tasks": [], "stop_hook_active": False}
    proc = subprocess.run(  # noqa: S603
        [PY, str(_HOOK)], input=json.dumps(payload), cwd=str(sb.root), env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
    last = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("{")), "")
    return json.loads(last).get("reason", "") if last else ""


def _transcript(sb, name: str, human_minutes_ago: int):
    at = (datetime.now().astimezone() - timedelta(minutes=human_minutes_ago)).isoformat(timespec="seconds")
    row = {"type": "user", "origin": {"kind": "human"}, "timestamp": at, "message": {"role": "user", "content": "RV 沙盒：真人提示"}}
    path = sb.root / name
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return path


@case("RV-QW90", "quotawall", refs=("E2E-QW-90", "REQ-QW-91", "REQ-QW-92", "REQ-QW-93", "REQ-QW-96"))
def rv_qw90(ctx: CaseContext) -> None:
    """保留段（週 93%、距重置 5 天）下：真 Stop hook 不再推「做下一件」而推 park --at；剛打過字的真人不被推；
    額度足（50%）的對照組仍推「做下一件」（證明偵測面本身有效）。"""
    sb = ctx.sandbox(probe_hooks=False)
    _drive_setup(ctx, sb)
    o = oi(sb, "open", "--title", "RV 沙盒積壓", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "work", "--by", "human")
    ctx.check(o.returncode == 0, f"立案失敗：{o.stdout[-200:]}{o.stderr[-200:]}")
    old = _transcript(sb, "t_old.jsonl", 120)
    fresh = _transcript(sb, "t_fresh.jsonl", 1)
    results = {}
    for tag, pct, tr in (("control", 50, old), ("reserve", 93, old), ("typing", 93, fresh)):
        with t5(sb, ok_responder(_axes(pct))) as stub:
            env = t5_sandbox_env(sb, stub, CLAUDE_PROJECT_DIR=str(sb.root), AUTOSDD_QUOTA_CACHE_DIR=str(sb.root / f"qc_{tag}"))
            verdict = run([PY, str(REPO / "tools" / "sessionctl.py"), "quota"], cwd=sb.root, env=env, timeout=120).stdout
            results[tag] = (verdict, _stop(sb, env, tr))
    ctl_v, ctl = results["control"]
    rsv_v, rsv = results["reserve"]
    ctx.check("rsv_until=" not in ctl_v and "第七類停" in ctl, f"對照組應推「做下一件」：{ctl_v.strip()[:200]!r}／{ctl[:300]!r}")
    ev(ctx, "control_pushes_backlog", ctl.splitlines()[0][:80])
    ctx.check("QUOTA_VERDICT=CONTINUE" in rsv_v and "rsv_until=" in rsv_v, f"保留段判決應 CONTINUE＋rsv_until：{rsv_v[:300]!r}")
    ev(ctx, "reserve_verdict", rsv_v.splitlines()[0])
    ctx.check("週保留段" in rsv and "--at " in rsv and "第七類停" not in rsv, f"保留段 Stop 應推 park --at 而非做下一件：{rsv[:600]!r}")
    ev(ctx, "reserve_pushes_park", rsv.splitlines()[0][:80])
    _typing_v, typed = results["typing"]
    ctx.check("週保留段" not in typed and "第七類停" not in typed, f"剛打過字不得推 park／做下一件：{typed[:400]!r}")
    ev(ctx, "typing_human_not_pushed", f"reason 長度={len(typed)}")
    reset = (datetime.now().astimezone() + timedelta(days=5)).isoformat(timespec="seconds")
    sb.write_file("spend/quota_burn.jsonl", json.dumps({"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "pct": {"weekly_all": 60.0}, "resets_at": {"weekly_all": reset}}) + "\n")
    usage = {"input_tokens": 0, "output_tokens": 10, "cache_read_input_tokens": 100000}
    sb.write_file("spend/a.jsonl", json.dumps({"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"), "requestId": "r1", "message": {"id": "m1", "model": "claude-opus-5-6", "usage": usage}}) + "\n")
    report = run([PY, str(REPO / "tools" / "probe" / "waste_census.py"), "--weekly-spend", "--base", str(sb.root / "spend"),
                  "--burn-file", str(sb.root / "spend" / "quota_burn.jsonl")], cwd=sb.root, env=sb.env(), timeout=120)
    ctx.check(report.returncode == 0 and "claude-opus-5-6" in report.stdout and "自主工作進保留段" in report.stdout, f"週用量去向報表：rc={report.returncode} {report.stdout[-400:]}{report.stderr[-200:]}")
    ev(ctx, "weekly_spend_reported", report.stdout.splitlines()[-1].strip())


def _escalate_by_interaction(ctx: CaseContext, sb, env: dict) -> str:
    """造一筆「讓路用盡」升級項：上限調 1，沙盒 claude home 放一則剛打的真人提示，手動跑一次驅動器。"""
    params = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    params.write_text(json.dumps({**json.loads(params.read_text(encoding="utf-8")), "max_deferrals": 1}), encoding="utf-8", newline="\n")
    o = oi(sb, "open", "--title", "被擠出列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto",
           "--check", '{"argv":["python","-c","pass"],"pass":"rc0"}', "--by", "human")
    item = re.search(r"OI-\d{8}-\d{3}", o.stdout + o.stderr)[0]
    oi(sb, "drive", item)
    task = [r for r in _events_of(sb, item) if r["ev"] == "drive"][-1]["task"]
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(sb.root.resolve()))
    _transcript(sb, "t_present.jsonl", 0)
    target = sb.root / "claude_home" / "projects" / slug
    target.mkdir(parents=True, exist_ok=True)
    (sb.root / "t_present.jsonl").replace(target / "human.jsonl")
    out = run([PY, CLI, "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"), "run-driver", item, "--task", task], cwd=sb.root, env=env, timeout=300)
    ctx.check("OPENITEMS_DRIVER=escalated" in out.stdout, f"應讓路用盡升級：{out.stdout[-300:]}{out.stderr[-300:]}")
    return item


@case("RV-QW91", "quotawall", refs=("E2E-QW-91", "REQ-QW-94", "REQ-QW-95"), lease_minutes=30, sched=True)
def rv_qw91(ctx: CaseContext) -> None:
    """週額度用完（替身 seven_day 100%）：花額度的對照列被 run-driver 延後 quota；零 token 案例（RV-PX02，
    假端點、約 4 分）由**真排程**觸發跑完、判 pass 並入沙盒帳本。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約
    try:
        spend = oi(sb, "open", "--title", "花額度列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto",
                   "--check", '{"argv":["python","-c","pass"],"pass":"rc0"}', "--by", "human")
        free = oi(sb, "open", "--title", "零 token 列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto",
                  "--check", '{"realverify":"RV-PX02"}', "--by", "human")
        ids = []
        for proc in (spend, free):
            m = re.search(r"OI-\d{8}-\d{3}", proc.stdout + proc.stderr)
            ids.append(m[0] if m else "")
        ctx.check(all(ids), f"立案未取得 id：{spend.stdout[-200:]}{free.stdout[-200:]}")
        with t5(sb, ok_responder(lambda: usage_payload(five_hour=(10, 200), seven_day=(100, _DAYS5)))) as stub:
            env = t5_sandbox_env(sb, stub)
            dr = oi(sb, "drive", ids[0])
            drives = [r for r in _events_of(sb, ids[0]) if r["ev"] == "drive"]
            ctx.check(bool(drives), f"對照列沒掛上排程：id={ids[0]} {dr.stdout[-300:]}{dr.stderr[-300:]}")
            out = run([PY, CLI, "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"), "run-driver", ids[0], "--task", drives[-1]["task"]],
                      cwd=sb.root, env=env, timeout=300)
            last = next((ln for ln in reversed(out.stdout.splitlines()) if ln.startswith("OPENITEMS_DRIVER=")), "")
            ctx.check("deferred" in last and "reason=quota" in last, f"週額度用完時花額度列應 deferred(quota)：{last!r} {out.stderr[-300:]}")
            ev(ctx, "spending_deferred_quota", last)
            crowded = _escalate_by_interaction(ctx, sb, env)
        d = oi(sb, "drive", ids[1])
        ctx.check("OPENITEMS_DRIVE=ok" in d.stdout, f"零 token 列 drive 失敗：{d.stdout[-300:]}{d.stderr[-300:]}")
        ev(ctx, "scheduled_next_run", _prefix_next_runs(prefix)[0].isoformat(timespec="seconds"))
        rows = wait_until(lambda: [r for r in _events_of(sb, ids[1]) if r["ev"] == "attempt"] or None, 900, 15)
        ctx.check(bool(rows) and rows[-1]["result"] == "pass", f"零 token 列應由排程跑完 pass：{rows}")
        ctx.check(any(r["ev"] == "close" for r in _events_of(sb, ids[1])), "帳本缺 close")
        ev(ctx, "zero_token_ran_and_ledgered", f"attempt={rows[-1]['result']} {rows[-1].get('evidence', '')[:120]}")
        back = [r for r in _events_of(sb, crowded) if r["ev"] == "requeue"]
        ctx.check(back and back[0]["by"] == "driver:quiet-window", f"讓路用盡項應由安靜窗口重驅：{_events_of(sb, crowded)[-3:]}")
        ev(ctx, "quiet_window_requeued", f"{crowded} requeue by={back[0]['by']}")
    finally:
        left = _disarm_prefix(prefix)
        ctx.check(not left, f"沙盒排程未撤淨：{left}")


rv_qw90.CARRIER, rv_qw90.ASSERTS = "E＋H", ("control_pushes_backlog", "reserve_verdict", "reserve_pushes_park", "typing_human_not_pushed", "weekly_spend_reported")
rv_qw91.CARRIER, rv_qw91.ASSERTS = "E＋S", ("spending_deferred_quota", "scheduled_next_run", "zero_token_ran_and_ledgered", "quiet_window_requeued")
rv_qw91.SPENDS_CLAUDE_TOKENS = False
