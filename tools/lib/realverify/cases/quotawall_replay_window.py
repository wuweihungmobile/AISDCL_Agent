# ruff: noqa: E501
"""quotawall 重放與量測面：真 harness／真行程映像三案。

RV-QW26＝E2E-QW-26（改名映像舊窗的跨 sid 關閉成功路徑）、RV-QW27＝E2E-QW-27（背景 keepwarm 結束叫醒 `claude -p` 主控，
依賴本性質的案例的前置）、RV-QW24＝E2E-QW-24（同性質的 4 小時長跑；`AUTOSDD_RV_QW24_TARGET_MIN` 下修只供縮時自驗，
下修時全部檢查通過後仍判 ENV，不入 PASS）。額度一律 T5 端點替身；模型 haiku。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

from ..driver import EnvMissing
from ..sandbox import REPO, Sandbox, projects_dir, slug_of
from . import CaseContext, case
from .prd_px_lib import T5Stub, ev, t5, t5_sandbox_env, usage_payload
from .quotawall_plan import SESSIONCTL
from .quotawall_replay_lib import LiveWindow, background_limits
from .sessionctl_oldwin import _events, _jsonl, _old_transcript
from .sessionctl_park import PY, ps, run
from .sessionctl_watch import BYPASS

TARGET_ENV = "AUTOSDD_RV_QW24_TARGET_MIN"
KEEPWARM_LOG = "keepwarm_background.log"
LONG_TARGET_MIN = 240
NOTIFICATION_RE = re.compile(r"<status>(\w+)</status>\\n<summary>([^<]*)</summary>")


# ═════════════════════════════════════════════════════════ E2E-QW-26
def _claude_pids() -> set[int]:
    script = "Get-Process -Name claude* -ErrorAction SilentlyContinue | ForEach-Object { $_.Id }"
    return {int(x) for x in ps(script)[1].split()}


@case("RV-QW26", "quotawall", refs=("E2E-QW-26",), sched=True)
def rv_qw26(ctx: CaseContext) -> None:
    """E2E-QW-26：沙盒 `claude.exe` 副本 `-p` 長回合、執行中改名 `claude.exe.old.<ts>.<pid>`、登記列標 sid A
    `entrypoint=cli`、交接包屬 A；以另一 sid B 真跑 `handoff --ack` ⇒ 改名行程消失、`oldwin_closed` 一列、
    全部痕跡無 `image_not_allowed`、其他 claude 行程一個都不少。"""
    sb = ctx.sandbox(probe_hooks=False)
    others_before = _claude_pids()
    live = LiveWindow(ctx, sb, sleep_s=900)
    pid, born = live.identity()
    old, new = live.sid, f"9ew{os.urandom(4).hex()}-bbbb-4bbb-8bbb-000000000026"
    home = sb.root / "home"
    registry = home / ".claude" / "sessions"
    registry.mkdir(parents=True)
    (registry / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": old, "procStart": born, "entrypoint": "cli", "status": "idle", "cwd": str(sb.root)}), encoding="utf-8")
    projects = home / ".claude" / "projects" / slug_of(REPO.resolve())
    _jsonl(projects / f"{old}.jsonl", _old_transcript(stopped=True))
    _jsonl(projects / f"{new}.jsonl", [{"type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": {"content": []}}])
    hdir = sb.root / "handoff"
    hdir.mkdir(exist_ok=True)
    pkg = hdir / f"{old}_20261121T000000Z.md"
    pkg.write_text(f"sid={old}\n", encoding="utf-8")
    sb.oldwin_prefix()
    env = sb.env({"USERPROFILE": str(home), "HOME": str(home), "AUTOSDD_HANDOFF_DIR": str(hdir), "CLAUDE_CODE_SESSION_ID": new,
                  "AUTOSDD_SESSION_SWITCH_MODE": "auto"})
    for key in ("AUTOSDD_UNATTENDED", "AUTOSDD_OLDWIN_AUTOCLOSE_OFF", "CLAUDE_CONFIG_DIR"):
        env.pop(key, None)
    ctx.check(live.alive(), "前置：改名後的長回合行程應仍在")
    ctx.evidence(f"改名映像 pid={pid} name={live.exe.name} sid_A={old[:8]} sid_B={new[:8]}")
    r = run([PY, str(REPO / "tools" / "sessionctl.py"), "handoff", "--ack", str(pkg)], cwd=sb.root, env=env, timeout=150)
    try:
        live.proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        pass
    trace = sb.root / "traces" / "oldwin" / "events.jsonl"
    text = trace.read_text(encoding="utf-8") if trace.is_file() else ""
    ctx.evidence(f"ack rc={r.returncode} out={r.stdout[-300:]!r} oldwin={text[-600:]!r}")
    ctx.check(r.returncode == 0, f"ack rc={r.returncode} {r.stderr[-300:]}")
    ctx.check(not live.alive(), f"改名行程應被關閉（pid={pid} 仍在）：{r.stdout[-400:]} {text[-600:]}")
    ctx.check(len(_events(sb, "oldwin_closed")) == 1, f"oldwin_closed 應恰一列：{text[-600:]}")
    ctx.check("image_not_allowed" not in text, "痕跡含 image_not_allowed")
    gone = others_before - _claude_pids()
    ctx.check(not gone, f"沙盒副本以外的 claude 行程消失了：{gone}")
    ev(ctx, "qw26_closed", f"pid={pid} image={live.exe.name}；oldwin_closed=1；其他 claude 行程 {len(others_before)} 個皆在")


# ═════════════════════════════════════════════════════════ E2E-QW-27／24
def _bg_keepwarm_turn(ctx: CaseContext, sb: Sandbox, stub: T5Stub, keepwarm_args: str, *, ceiling_ms: int,
                      timeout_s: int) -> tuple[str, list[str]]:
    """一個真 `claude -p`：以 run_in_background 掛 keepwarm，背景結束後回一個字。回 (逐字稿原文, 痕跡判決)。"""
    full = t5_sandbox_env(sb, stub, AUTOSDD_KEEPWARM_MIN_CTX_TOKENS="1")
    keys = ("HTTPS_PROXY", "SSL_CERT_FILE", "CLAUDE_CONFIG_DIR", "AUTOSDD_QUOTA_CACHE_DIR", "AUTOSDD_TRACE_DIR",
            "AUTOSDD_HANDOFF_DIR", "AUTOSDD_KEEPWARM_MIN_CTX_TOKENS")
    exports = "".join(f"$env:{k}='{full[k]}'; " for k in keys) + f"$env:CLAUDE_PROJECT_DIR='{sb.root}'; "
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    ceiling, limits = background_limits(ceiling_ms)
    cmd = f"{exports}& '{sys.executable}' '{SESSIONCTL}' keepwarm --sid {sb.sid} --projects-dir '{tr.parent}' {keepwarm_args} *> '{sb.root / KEEPWARM_LOG}'"
    prompt = (f"Make exactly one tool call: the PowerShell tool with run_in_background=true, timeout={ceiling} "
              f"and this exact command: {cmd}\nAfter it returns, end your turn immediately with the single word LAUNCHED. Never start any other "
              "command. When the background command later finishes, reply with the single word DONE.")
    r = ctx.run_claude(sb, prompt, extra_args=BYPASS, timeout_s=timeout_s,
                       env_extra=limits)
    ctx.check(r.rc == 0 and not r.timed_out, f"claude -p rc={r.rc} timed_out={r.timed_out} {r.stderr[-300:]}")
    text = tr.read_text(encoding="utf-8", errors="replace")
    ctx.check('"run_in_background":true' in text.replace('": ', '":'), "模型沒有以 run_in_background 呼叫工具（依賴模型行為，重跑）")
    if f'"timeout":{ceiling}' not in text.replace('": ', '":'):
        raise EnvMissing("模型沒替背景指令帶 timeout（依賴模型行為，重跑）")
    log = sb.root / "traces" / "autosdd_session_switch.jsonl"
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.is_file() else []
    return text, [str(x.get("verdict")) for x in rows if x.get("event") == "keepwarm_verdict"]


def _woken_after_notification(text: str) -> tuple[str, str, int]:
    """(完成通知 status, summary, 其後的 assistant 記錄數)；沒有通知 ⇒ ("", "", 0)。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = NOTIFICATION_RE.search(line)
        if m:
            after = sum(1 for x in lines[i + 1:] if x.startswith("{") and json.loads(x).get("type") == "assistant")
            return m[1], m[2], after
    return "", "", 0


def _assert_woken(ctx: CaseContext, label: str, text: str, verdicts: list[str]) -> str:
    status, summary, after = _woken_after_notification(text)
    ctx.evidence(f"{label} 完成通知 status={status!r} summary={summary!r} 其後 assistant 記錄={after} keepwarm 判決={verdicts}")
    ctx.check(status == "completed" and "exit code 0" in summary, f"{label} 沒有 completed (exit code 0) 通知：{status!r} {summary!r}")
    ctx.check(after >= 1, f"{label} 完成通知之後沒有新 assistant 記錄（主控沒被叫醒）")
    ctx.check(len(verdicts) == 1, f"{label} keepwarm_verdict 應恰 1 筆：{verdicts}")
    return f"{summary}；其後 assistant {after} 筆；判決 {verdicts[0]}"


@case("RV-QW27", "quotawall", refs=("E2E-QW-27", "REQ-QW-27"))
def rv_qw27(ctx: CaseContext) -> None:
    """E2E-QW-27：真 `claude -p --model haiku` 以 `run_in_background` 掛 `keepwarm --min 1`；逐字稿有
    `completed (exit code 0)` 完成通知，其後有新 assistant 記錄。"""
    sb = ctx.sandbox(probe_hooks=False)
    with t5(sb, lambda _n, _r: (200, {}, usage_payload(five_hour=(10.0, 200.0)))) as stub:
        text, verdicts = _bg_keepwarm_turn(ctx, sb, stub, "--min 1 --poll-sec 3", ceiling_ms=600_000, timeout_s=420)
    ev(ctx, "qw27_woken", _assert_woken(ctx, "RV-QW27", text, verdicts))


@case("RV-QW24", "quotawall", refs=("E2E-QW-24", "REQ-QW-25"), long=True, lease_minutes=270)
def rv_qw24(ctx: CaseContext) -> None:
    """E2E-QW-24（V-W1 長等待）：真 `claude -p`（背景上限 5 小時）掛 keepwarm single 目標現在＋4 小時（替身 100% 牆、
    reset＋2 分＝目標）；4 小時後 `resume` 且主控被叫醒。harness 提前收掉背景 ⇒ ENV。互動半不跑（不真開窗）。"""
    target = float(os.environ.get(TARGET_ENV) or LONG_TARGET_MIN)
    sb = ctx.sandbox(probe_hooks=False)
    reset_at = time.time() + (target - 2) * 60
    t0 = time.monotonic()
    with t5(sb, lambda _n, _r: (200, {}, usage_payload(five_hour=(100.0, (reset_at - time.time()) / 60)))) as stub:
        text, verdicts = _bg_keepwarm_turn(ctx, sb, stub, "--poll-sec 30", ceiling_ms=int((target + 60) * 60_000),
                                           timeout_s=int((target + 30) * 60))
    waited = time.monotonic() - t0
    if not verdicts:
        raise EnvMissing(f"harness 在 keepwarm 到點前就收掉背景（牆鐘 {waited:.0f}s，目標 {target * 60:.0f}s）")
    detail = _assert_woken(ctx, "RV-QW24", text, verdicts)
    ctx.check(verdicts[0] == "resume", f"期望判決 resume：{verdicts}")
    out = (sb.root / KEEPWARM_LOG).read_text(encoding="utf-8-sig", errors="replace")
    ctx.evidence(f"keepwarm 輸出={out[:300]!r}")
    ctx.check("mode=single" in out, f"keepwarm 首行不是 mode=single：{out[:300]!r}")
    ctx.check(waited >= target * 60 - 90, f"牆鐘 {waited:.0f}s 少於目標 {target * 60:.0f}s")
    ev(ctx, "waits_seconds", f"{waited:.0f}")
    ev(ctx, "qw24_long_wait", detail)
    if target < LONG_TARGET_MIN:
        raise EnvMissing(f"縮時自驗全項通過（目標 {target:g} 分、牆鐘 {waited:.0f}s、{detail}）；非正式 4 小時長跑，不入 PASS")


rv_qw24.MIN_WALL_SECONDS = LONG_TARGET_MIN * 60
rv_qw24.DESIGNED_WAIT_SECONDS = LONG_TARGET_MIN * 60
