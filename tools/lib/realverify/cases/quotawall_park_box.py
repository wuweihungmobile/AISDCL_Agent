# ruff: noqa: E501
"""RV-QW13 的載具：真 `claude -p` 掛 keepwarm → 關窗 → 老化逐字稿 → 交接包 → 真 `park --at`（`quotawall_park_fire` 的行數分級拆出；本檔不登記案例）。"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from .. import interactive
from ..driver import find_claude
from ..sandbox import kill_tree, projects_dir, slug_of
from . import CaseContext
from .quotawall_park_lib import sandbox_tree
from .quotawall_park_win import _until
from .quotawall_plan import SESSIONCTL
from .sessionctl_park import PY, age_transcript, install_tools, make_package, ps, transcript_path
from .sideeffect_lib import iso_at, marker_of, new_box, now, sessionctl

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def _claude_with_keepwarm(ctx: CaseContext, sb) -> int:
    """真 `claude -p`（haiku）在背景掛真 keepwarm，確認 holder 建立後「關窗」（殺掉我們自己起的行程樹）；回 keepwarm pid。"""
    cmd = (f"$env:AUTOSDD_KEEPWARM_MIN_CTX_TOKENS='1'; $env:HTTPS_PROXY='http://127.0.0.1:9'; "
           f"& '{PY}' '{SESSIONCTL}' keepwarm --sid {sb.sid} --projects-dir '{projects_dir() / slug_of(sb.root)}' --min 30 --poll-sec 5")
    prompt = ("Make exactly one tool call: the PowerShell tool with run_in_background=true and this exact command: "
              f"{cmd}\nAfter it returns, reply with the single word LAUNCHED. Never start any other command.")
    log = sb.home / "debug_qw13.log"  # 家目錄：受信任 worktree 沙盒的工作樹要恆乾淨（一般沙盒 home＝root）
    proc = popen_into(sb.procs,  # noqa: S603
        [find_claude(), "-p", "--model", "haiku", "--session-id", sb.sid, "--dangerously-skip-permissions", "--debug-file", str(log), prompt],
        cwd=str(sb.root), env=sb.env({"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "3600000"}), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    sb.used_resume = True
    holder = sb.home / "traces" / "keepwarm" / f"{sb.sid}.holder"  # 痕跡目錄在家目錄（worktree 沙盒 root≠home）
    got = _until(holder.is_file, 150, 2.0)
    ctx.check(bool(got) and proc.poll() is None, f"真 claude -p 沒有掛起 keepwarm holder（rc={proc.poll()}）⇒ 本輪不判 PASS")
    kw_pid = json.loads(holder.read_text(encoding="utf-8"))["pid"]
    time.sleep(5)  # 讓 LAUNCHED 回合落盤
    tree = sandbox_tree(sb, proc.pid)
    kill_tree(proc)  # 模擬關窗：只砍本案例自己起的行程樹
    proc.wait(timeout=20)
    gone = _until(lambda: _alive(kw_pid) is False, 30, 1.0)
    ctx.evidence(f"claude pid={proc.pid} tree={tree} keepwarm pid={kw_pid} 殺後已死={bool(gone)}")
    ctx.check(bool(gone), f"關窗後 keepwarm pid={kw_pid} 仍活著（前提不成立）")
    return kw_pid


def _alive(pid: int) -> bool:
    rc, out = ps(f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'yes' }}")
    return "yes" in out


def _strip_usage(path: Path) -> None:
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            rows.append(line)
            continue
        if isinstance(rec.get("message"), dict):
            rec["message"].pop("usage", None)
        rows.append(json.dumps(rec, ensure_ascii=False))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")


def _qw13_box(ctx: CaseContext, mode: str, *, strip: bool, notify_site: bool = False):
    """工具副本沙盒 → 真 claude -p 掛 keepwarm → 關窗 → 老化逐字稿 → 交接包 → 真 `park --at`（假 claude）。"""
    if notify_site:
        # (g) 要看得到通知：park 拒開的通知站點（park_announce.announce）沒有收到 --claude，L1 以預設 "claude" 判，
        # 一般沙盒一律 "sandbox_real_exe"。受信任沙盒＋身分檔 window=true 才放行；job argv 仍帶假 claude
        sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
        install_tools(sb)
        exe = ctx.fake_claude(sb, mode, sleep=5, projdir=projects_dir() / slug_of(sb.root))
    else:
        sb, exe = new_box(ctx, mode=mode, sleep=5)
    _claude_with_keepwarm(ctx, sb)
    tr = transcript_path(sb)
    age_transcript(tr, 3700)  # 快取冷（1h 層）且不是「有人在動」
    if strip:
        _strip_usage(tr)
    pkg = make_package(ctx, sb)
    ctx.grant_side_effects(sb, minutes=45, window=notify_site)
    with ctx.sched_section():
        at = now() + timedelta(minutes=2)  # 拿到排程鎖才起算：等別道的區段超過 2 分鐘，--at 就落在過去
        r = sessionctl(sb, "park", "--session-id", sb.sid, "--at", iso_at(at), "--note", "rv qw13 closed window", "--pkg", str(pkg), "--claude", str(exe))
    ctx.check(r.returncode == 0, f"park rc={r.returncode} {r.stdout[-300:]} {r.stderr[-300:]}")
    mk = marker_of(sb)
    ctx.sched_track(mk["jobs"][0]["label"])
    return sb, exe, pkg, datetime.fromisoformat(mk["fire_at"]), mk
