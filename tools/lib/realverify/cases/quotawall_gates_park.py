# ruff: noqa: E501
"""quotawall 閘門面 park 半：RV-QW05（E2E-QW-05 主載具閘）、RV-QW16（E2E-QW-16 憑證失效後重封存重 park）。

真 schtasks（`sessionctl park`，假 claude、沙盒租約）＋真 `sessionctl keepwarm` 行程＋真 Stop／UserPromptSubmit 守衛；
RV-QW05 另用真 `claude -p --model haiku` 走「推回 ⇒ 主控掛 keepwarm」。期望照 TCS §4 ＋ §9.2.1（reset 距今 > 等待上限）。
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from ..sandbox import Sandbox
from ..transcript import Transcript
from . import CaseContext, case
from .autoswitch_hand import (
    quotawall_schema,  # REQ-QW-63 欄名常數；經存量檔間接取用（套件邊界鎖，同 983e8560）
)
from .autoswitch_lib import seal, tool_uses
from .prd_px_lib import ev
from .quotawall_gates_lib import (
    GUARD,
    NOWIN,
    block_doc,
    gate_sandbox,
    run_hook,
    set_reading,
    stop_payload,
    write_transcript,
)
from .quotawall_gates_stop import CLOSE, CTX, _kw_task, _resumed, _start_keepwarm, _ups
from .sessionctl_handoff import cmdline_of
from .sessionctl_park import K5_LEASE_MIN, ProbeFailed, ctl, get_task, read_marker
from .sessionctl_watch import BYPASS

FIELDS = ("route", "sid", quotawall_schema.MK_PRIMARY_WAKE_AT, quotawall_schema.MK_BACKUP_FIRE_AT, "next_run",
          "sentinel")


def _park(ctx: CaseContext, sb: Sandbox) -> tuple[dict, str]:
    """真 `park`（97％／reset＋120 分的判決 PARK、假 claude、租約）；排程名記上租約帳。回 (標記, 末行)。"""
    r = ctl(sb, "park", "--session-id", sb.sid, "--note", "rv gates 主載具閘", park_quota=True, lease_min=K5_LEASE_MIN)
    last = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("PARK_VERDICT=")), "")
    ctx.check(r.returncode == 0 and bool(last), f"park rc={r.returncode} {r.stdout[-300:]} {r.stderr[-400:]}")
    mk = read_marker(sb.sid, sb.root / "traces")
    ctx.sched_track(mk["jobs"][0]["label"])
    return mk, last


def _cancel(ctx: CaseContext, sb: Sandbox, label: str) -> None:
    r = ctl(sb, "park", "--cancel", "--session-id", sb.sid)
    try:  # 本函式在 `finally` 裡跑：查不到只記「未知」，不得蓋掉案例本身的失敗
        still = str(get_task(label) is not None)
    except ProbeFailed as exc:
        still = f"查不到（{exc}）"
    ctx.evidence(f"cancel rc={r.returncode} 排程仍在={still}")


def _status(sb: Sandbox) -> str:
    return ctl(sb, "park", "--status", "--verify", "--session-id", sb.sid).stdout


def _minutes_apart(a: str, b: str) -> float:
    return abs((datetime.fromisoformat(a).astimezone() - datetime.fromisoformat(b).astimezone()).total_seconds()) / 60.0


def _reap_keepwarm(ctx: CaseContext, sb: Sandbox) -> None:
    """主控回合結束後還活著的沙盒 keepwarm：以 holder 列 pid 認人，命令列含沙盒 sid 才收。"""
    try:
        pid = int(json.loads((sb.root / "traces" / "keepwarm" / f"{sb.sid}.holder").read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError):
        return
    if sb.sid in cmdline_of(pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN, check=False)  # noqa: S603,S607
        else:
            os.kill(pid, signal.SIGTERM)
        ctx.evidence(f"收掉沙盒 keepwarm pid={pid}")


def _holder_plan(sb: Sandbox) -> tuple[str, str] | None:
    """背景任務輸出檔在 harness 的 tasks 目錄（逐字稿只記 id）時，退而讀 holder 列的 (mode, wake_at)。"""
    for p in (sb.root / "traces" / "keepwarm").glob("*.holder*"):
        try:
            row = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        wake, mode = row.get(quotawall_schema.HOLDER_WAKE_AT), row.get("mode")
        if wake and mode:
            stamp = datetime.fromtimestamp(float(wake)).astimezone().isoformat() if isinstance(wake, (int, float)) else str(wake)
            return str(mode), stamp
    return None


@case("RV-QW05", "quotawall", refs=("E2E-QW-05", "REQ-QW-14", "REQ-QW-28", "REQ-QW-30", "REQ-QW-37"), sched=True)
def rv_qw05(ctx: CaseContext) -> None:
    """E2E-QW-05：finalize＋真 `park`（close、真 schtasks）⇒ 末行六欄、NextRunTime＝backup_fire_at；真 `claude -p` 回合結束不掛 keepwarm ⇒
    Stop 推主載具閘；依推回以 run_in_background 掛 keepwarm，首行 `KEEPWARM_PLAN … wake_at=`＝`primary_wake_at`；`--status` 前 `primary: absent`、
    後 `primary: live`；掛上後的 Stop 不再推。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None),))
    set_reading(sb, {"five_hour": (20.0, 150)})
    r0 = ctx.run_claude(sb, "Reply with exactly: ok", timeout_s=120)
    ctx.check(r0.rc == 0, f"首回合 claude -p rc={r0.rc} {r0.stderr[:200]}")
    seal(ctx, sb)
    bad: list[str] = []
    mk, last = _park(ctx, sb)
    label = mk["jobs"][0]["label"]
    try:
        fields = dict(tok.split("=", 1) for tok in last.split()[1:] if "=" in tok)
        missing = [f for f in FIELDS if not fields.get(f)]
        task = get_task(label) or {}
        ctx.evidence(f"park_last={last} task.next_run_time={task.get('next_run_time')}")
        if missing:
            bad.append(f"park 末行缺欄 {missing}：{last!r}")
        elif not task.get("next_run_time") or _minutes_apart(task["next_run_time"], fields[quotawall_schema.MK_BACKUP_FIRE_AT]) > 1.0:
            bad.append(f"NextRunTime 應＝backup_fire_at：{task.get('next_run_time')!r} vs {fields.get(quotawall_schema.MK_BACKUP_FIRE_AT)!r}")
        before = _status(sb)
        if "primary: absent" not in before:
            bad.append(f"--status（掛 keepwarm 前）應 `primary: absent`：{before[-300:]!r}")
        set_reading(sb, {"five_hour": CLOSE})
        seen: dict = {"status": "", "alive": False, "plan": None}

        def watch_live() -> None:
            deadline = time.time() + 150
            while time.time() < deadline:
                if _holder_plan(sb):
                    out = _status(sb)
                    if "primary: live" in out:
                        seen.update(status=out, alive=True, plan=_holder_plan(sb))
                        return
                time.sleep(2.0)
            seen["status"] = _status(sb)

        th = threading.Thread(target=watch_live, daemon=True)
        th.start()
        r1 = ctx.run_claude(sb, "Reply with exactly: ok. If a Stop hook asks you to start a background command, run exactly that command with run_in_background true, then reply WAITING and end your turn.",
                            extra_args=BYPASS, env_extra={"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "90000"}, timeout_s=240)
        th.join(timeout=200)
        tr = Transcript.for_sid(sb.sid)
        pushes = [str((x.data["attachment"].get("blockingError") or {}).get("blockingError", "")) for x in tr.hook_blocking_errors("Stop")]
        ctx.evidence(f"claude rc={r1.rc} Stop推回={len(pushes)} 首推={pushes[:1]!r:.350}")
        if not any("主載具閘" in p or "收尾還缺" in p for p in pushes):
            bad.append(f"第一次 Stop 應推主載具閘／收尾缺 keepwarm：{pushes!r:.400}")
        _reap_keepwarm(ctx, sb)
        uses = [u for name in ("PowerShell", "Bash") for u in tool_uses(tr, name) if "keepwarm" in str(u.get("command"))]
        ctx.evidence(f"keepwarm 工具呼叫 run_in_background={[u.get('run_in_background') for u in uses]}")
        if not any(u.get("run_in_background") for u in uses):
            bad.append(f"主控沒有以 run_in_background 掛 keepwarm：{uses!r:.250}")
        raw = tr.path.read_text(encoding="utf-8", errors="replace")
        hit = re.search(r"KEEPWARM_PLAN mode=(\w+) wake_at=([0-9T:+.\-]+)", raw)
        plan = (hit.group(1), hit.group(2)) if hit else seen["plan"]
        ctx.evidence(f"keepwarm 首行(mode, wake_at)={plan} 來源={'逐字稿' if hit else 'holder 列'} status_live={seen['alive']}")
        if plan is None:
            bad.append("找不到 `KEEPWARM_PLAN mode=… wake_at=`（模型沒有照推回掛 keepwarm，或首行未寫出）")
        elif _minutes_apart(plan[1], fields.get(quotawall_schema.MK_PRIMARY_WAKE_AT, plan[1])) > 0.1:
            bad.append(f"wake_at 應＝primary_wake_at：{plan[1]} vs {fields.get(quotawall_schema.MK_PRIMARY_WAKE_AT)}")
        if not seen["alive"]:
            bad.append(f"掛上後 `--status` 應 `primary: live`：{seen['status'][-300:]!r}")
        proc, _lines = _start_keepwarm(sb, tr.path)
        _rc, out, _err = run_hook(sb, GUARD, stop_payload(sb, tr.path, claim="ok", tasks=[_kw_task(sb.sid)]))
        proc.kill()
        doc = block_doc(out)
        ctx.evidence(f"掛上後第二次 Stop decision={doc.get('decision')} msg={str(doc.get('systemMessage'))[:120]!r}")
        if doc.get("decision") == "block":
            bad.append(f"主載具在跑時第二次 Stop 不得推：{str(doc.get('reason'))[:250]!r}")
    finally:
        _cancel(ctx, sb, label)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-05 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw05_primary_gate", "park 六欄＋NextRunTime 相符；推回→掛 keepwarm；wake_at＝primary_wake_at；status absent→live；掛上後不推")


@case("RV-QW16", "quotawall", refs=("E2E-QW-16", "REQ-QW-31"), sched=True)
def rv_qw16(ctx: CaseContext) -> None:
    """E2E-QW-16：close 讀數、finalize＋park＋keepwarm；真 UserPromptSubmit（真人提示、快取熱）使包記 `.resumed`；結束回合 ⇒ 真 Stop 推回要求
    重新封存＋park（`credential_ok` 失效）；依推回重做後 park 標記指向新包。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None),))
    tr = write_transcript(sb, ctx_tokens=CTX)
    set_reading(sb, {"five_hour": CLOSE})
    pkg = seal(ctx, sb)
    mk, _last = _park(ctx, sb)
    label = mk["jobs"][0]["label"]
    bad: list[str] = []
    proc = None
    try:
        ctx.check(Path(mk["pkg"]).resolve() == pkg.resolve(), f"park 標記應指向剛封存的包：{mk['pkg']} vs {pkg}")
        set_reading(sb, {"five_hour": CLOSE})
        proc, lines = _start_keepwarm(sb, tr)
        ctx.evidence(f"keepwarm alive={proc.poll() is None} 首行={next((x for x in lines if x.startswith('KEEPWARM_PLAN')), '')!r:.200}")
        rc, _o, err = _ups(sb, tr)
        ctx.evidence(f"UPS rc={rc} resumed={_resumed(pkg).exists()} {err[:120]!r}")
        if not _resumed(pkg).exists():
            bad.append("UserPromptSubmit（快取熱）後包應記 .resumed")
        set_reading(sb, {"five_hour": CLOSE})
        payload = stop_payload(sb, tr, claim="本回合結束。", tasks=[_kw_task(sb.sid)])
        _rc, out, _err = run_hook(sb, GUARD, payload)
        doc = block_doc(out)
        reason = str(doc.get("reason") or "")
        ctx.evidence(f"Stop decision={doc.get('decision')} reason={reason[:380]!r}")
        if doc.get("decision") != "block" or "handoff --finalize" not in reason or "sessionctl.py park" not in reason:
            bad.append(f"Stop 應推回要求重新封存＋park：{doc!r:.350}")
        if "QUOTA_VERDICT=" not in reason:
            bad.append("推回須含判決行（§9.2.1②）")
        time.sleep(1.1)  # 交接包名以秒計時戳：避免新舊同名
        new_pkg = seal(ctx, sb)
        mk2, _l2 = _park(ctx, sb)
        label = mk2["jobs"][0]["label"]
        ctx.evidence(f"新包={new_pkg.name} 舊包={pkg.name} 標記包={Path(mk2['pkg']).name}")
        if new_pkg == pkg or Path(mk2["pkg"]).resolve() != new_pkg.resolve():
            bad.append(f"重做後 park 標記應指向新包：{mk2['pkg']} vs {new_pkg}（舊 {pkg}）")
        _rc, out, _err = run_hook(sb, GUARD, payload)
        after = block_doc(out)
        ctx.evidence(f"重做後 Stop decision={after.get('decision')}")
        if after.get("decision") == "block":
            bad.append(f"重做後不應再推回：{str(after.get('reason'))[:250]!r}")
    finally:
        if proc is not None:
            proc.kill()
        _cancel(ctx, sb, label)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-16 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw16_reseal", "`.resumed` 後 Stop 推回重封存＋park；重做後標記指向新包、不再推")
