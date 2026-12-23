# ruff: noqa: E501
"""quotawall 改名映像面：RV-QW14（改名的互動舊窗不受 park 到點影響、走 fork）、RV-QW17（映像家族判準與降級）。

載具：把本機 `claude.exe` 複製進沙盒、以 `-p`（haiku）起長回合、執行中改名為 `claude.exe.old.<ts>.<pid>`（自動更新的真實形態）。
🔴 只動自己起的行程與自己複製的檔；`~/.claude/sessions/<自己的 pid>.json` 只改寫本案例行程那一列。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..driver import EnvMissing, find_claude
from ..sandbox import REPO, claude_home, kill_tree, projects_dir, slug_of
from . import CaseContext, case
from .prd_px_lib import ev
from .quotawall_park_lib import sandbox_tree
from .sessionctl_oldwin import _events, _world, winapi
from .sessionctl_park import PY, axis, make_package, remove_tasks_like, run, write_quota
from .sideeffect_lib import calls, events, iso_at, marker_of, new_box, now, sessionctl

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _until(pred, timeout_s: float, step: float = 2.0):
    end = time.time() + timeout_s
    while time.time() < end:
        got = pred()
        if got:
            return got
        time.sleep(step)
    return pred()


def _copy_claude(sb) -> Path:
    """本機 claude 執行檔複製到 `<沙盒>/realcli/`（列入 git 排除，工作樹維持乾淨）。"""
    src = Path(find_claude())
    if src.suffix.lower() != ".exe" or sys.platform != "win32":
        raise EnvMissing(f"本案需要原生 claude.exe（拿到 {src}）")
    ex = sb.root / ".git" / "info" / "exclude"
    ex.write_text(ex.read_text(encoding="utf-8", errors="replace") + "\nrealcli/\n", encoding="utf-8")
    dest = sb.root / "realcli" / "claude.exe"
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(src, dest)
    return dest


def _start_long(ctx: CaseContext, sb, exe: Path, command: str) -> subprocess.Popen:
    """以複製出來的 claude 起 `-p` 長回合（背景 PowerShell 指令），回自己起的 Popen。"""
    prompt = ("Make exactly one tool call: the PowerShell tool with run_in_background=true, timeout=3600000 and this exact command: "
              f"{command}\nAfter it returns, reply with the single word LAUNCHED. When it later finishes, reply with the single word DONE. Never start any other command.")
    proc = subprocess.Popen(  # noqa: S603
        [str(exe), "-p", "--model", "haiku", "--session-id", sb.sid, "--dangerously-skip-permissions", "--debug-file", str(sb.root / "debug_realcli.log"), prompt],
        cwd=str(sb.root), env=sb.env({**dict.fromkeys(("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "BASH_DEFAULT_BACKGROUND_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS"), "3600000"), "DISABLE_AUTOUPDATER": "1"}), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    sb.procs.append(proc)
    sb.used_resume = True
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    got = _until(lambda: tr.is_file() and "LAUNCHED" in tr.read_text(encoding="utf-8", errors="replace").split('"type":"assistant"', 1)[-1], 180)
    ctx.check(bool(got) and proc.poll() is None, f"真 claude -p 沒有起長回合（rc={proc.poll()}）⇒ 本輪不判 PASS")
    return proc


def _rename(exe: Path, pid: int) -> Path:
    renamed = exe.parent / f"claude.exe.old.{int(time.time() * 1000)}.{pid}"
    try:
        os.rename(exe, renamed)
    except OSError as exc:  # 防毒／索引器握著剛複製的副本 ⇒ 環境因素，不是產品失敗
        raise EnvMissing(f"claude 副本改名失敗：{exc}") from exc
    return renamed


def _born(pid: int) -> int:
    api = winapi()
    handle = api.open(pid)
    born = api.created(handle)
    api.close(handle)
    return born


def _image(pid: int) -> str:
    api = winapi()
    handle = api.open(pid)
    name = api.image(handle)
    api.close(handle)
    return name


def _product(code: str, env: dict, cwd: Path) -> subprocess.CompletedProcess:
    """在子行程呼叫產品函式（不新增跨套件 import）。"""
    return run([PY, "-c", "import sys; sys.path.insert(0, " + repr(str(REPO / "tools")) + "); " + code], cwd=cwd, env=env, timeout=120)


def _end_stand_in(proc: subprocess.Popen) -> None:
    """結束本案例自己起的替身視窗：連子行程（ping 以沙盒為 cwd）一起砍，再放掉 Popen 的 handle。

    握著 handle 的已結束行程仍開得起來（產品會判 `image_not_allowed` 而非 `open_failed`）；
    只砍父行程則子行程留到沙盒收尾之後，沙盒刪不掉（WinError 32）。"""
    kill_tree(proc)
    proc.wait(timeout=20)
    handle = getattr(proc, "_handle", None)
    if handle is not None:
        handle.Close()


def _gone(pid: int) -> bool:
    api = winapi()
    handle = api.open(pid)
    api.close(handle)
    return handle is None


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ═════════════════════════════════════════════════════════ E2E-QW-14
@case("RV-QW14", "quotawall", refs=("E2E-QW-14", "REQ-QW-33", "REQ-QW-48"), long=True, sched=True, sched_scope="section")
def rv_qw14(ctx: CaseContext) -> None:
    """E2E-QW-14：改名映像的真 claude 行程掛長回合＋登記檔標為同 sid 的閒置 `cli` 窗；真 park 到點（假 claude `fresh_ok`）⇒
    走 RESUME 選路、fork：改名行程仍在（同 pid 同建立時刻）、無 `oldwin_close_*`、argv 含 `--fork-session`、`session_switch_spawned`
    `route=fork` 且 new_sid≠sid、原逐字稿位元組不變、包無 `.resumed`。另段：真 `claude -p -r <小 sid> --fork-session`。"""
    started = time.monotonic()
    sb, exe = new_box(ctx, mode="fresh_ok", sleep=8)
    row_path = None
    try:
        claude_exe = _copy_claude(sb)
        proc = _start_long(ctx, sb, claude_exe, "Start-Sleep -Seconds 2400")
        renamed = _rename(claude_exe, proc.pid)
        born = _born(proc.pid)
        ctx.evidence(f"claude pid={proc.pid} born={born} 改名={renamed.name} image={_image(proc.pid)}")
        sessions = claude_home() / "sessions"
        sessions.mkdir(exist_ok=True)
        row_path = sessions / f"{proc.pid}.json"
        row = {"pid": proc.pid, "sessionId": sb.sid, "procStart": born, "entrypoint": "cli", "status": "idle", "cwd": str(sb.root)}
        tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
        usage_ctx = 0
        for line in tr.read_text(encoding="utf-8", errors="replace").splitlines():
            use = (json.loads(line).get("message") or {}).get("usage") if line.startswith("{") else None
            if use:
                usage_ctx = use.get("input_tokens", 0) + use.get("cache_read_input_tokens", 0) + use.get("cache_creation_input_tokens", 0)
        pkg = make_package(ctx, sb)
        ctx.grant_side_effects(sb, minutes=45, window=False)
        with ctx.sched_section():
            at = now() + timedelta(minutes=8)  # 備援到點＝＋18 分：超過「有人在動」的 15 分窗、仍在 1 小時快取內
            r = sessionctl(sb, "park", "--session-id", sb.sid, "--at", iso_at(at), "--note", "rv qw14 renamed window", "--pkg", str(pkg), "--claude", str(exe))
        ctx.check(r.returncode == 0, f"park rc={r.returncode} {r.stdout[-300:]} {r.stderr[-300:]}")
        mk = marker_of(sb)
        ctx.sched_track(mk["jobs"][0]["label"])
        fire = datetime.fromisoformat(mk["fire_at"])
        while now() < fire - timedelta(seconds=60):
            ctx.check(proc.poll() is None, "fire 前 claude 行程已自行結束")
            time.sleep(10)
        row_path.write_text(json.dumps(row), encoding="utf-8")  # harness 可能改寫自己的列：到點前一分鐘再標一次
        sha = _sha(tr)
        ctx.evidence(f"原逐字稿 SHA-256={sha} 上下文={usage_ctx} fire_at={iso_at(fire)}")
        _until(lambda: (marker_of(sb) or {}).get("status") != "armed" or None, 600, 5.0)
        time.sleep(5)
        names = [e.get("event") for e in events(sb)]
        route = [e.get("route") for e in events(sb) if e.get("event") == "park_route"]
        spawned = [e for e in events(sb) if e.get("event") == "session_switch_spawned"]
        cc = calls(sb)
        ctx.evidence(f"status={marker_of(sb)['status']} route={route} spawned={spawned} argv={[c['argv'][:4] for c in cc]} events={names[-8:]}")
        ctx.check(route[-1:] == ["RESUME"], f"park_route 期望 RESUME（快取熱）、實得 {route}（不一致 ⇒ ENV 重跑，不判 PASS）")
        bad = []
        if proc.poll() is not None or _born(proc.pid) != born:
            bad.append("改名行程應仍在（同 pid、同建立時刻）")
        ol = sb.home / "traces" / "oldwin" / "events.jsonl"
        if ol.is_file() and "oldwin_close_" in ol.read_text(encoding="utf-8"):
            bad.append("不得有 oldwin_close_* 痕跡")
        if len(cc) != 1 or "--fork-session" not in cc[0]["argv"]:
            bad.append(f"假 claude argv 期望含 --fork-session：{[c['argv'][:4] for c in cc]}")
        if not spawned or not spawned[-1].get("ok") or spawned[-1].get("route") != "fork" or spawned[-1].get("new_sid") in (None, sb.sid):
            bad.append(f"session_switch_spawned 期望 ok、route=fork、new_sid≠sid：{spawned}")
        elif not (projects_dir() / slug_of(sb.root) / f"{spawned[-1]['new_sid']}.jsonl").is_file():
            bad.append("new_sid 對應的逐字稿不存在")
        if _sha(tr) != sha:
            bad.append("原 sid 逐字稿應未被寫入（SHA-256 改變）")
        if pkg.with_suffix(".resumed").exists():
            bad.append("包不得有 .resumed")

        # 另段：真 claude -p -r <小 sid> --fork-session（無頭、不開窗）
        small = ctx.sandbox(probe_hooks=False)
        seed = ctx.run_claude(small, "Remember the word kiwi7731. Reply with exactly: ok")
        ctx.check(seed.rc == 0, f"seed rc={seed.rc}")
        proj = projects_dir() / slug_of(small.root)
        original = proj / f"{small.sid}.jsonl"
        before = _sha(original)
        fork = ctx.run_claude(small, "ok", extra_args=("--fork-session",))
        others = [p for p in proj.glob("*.jsonl") if p.stem != small.sid]
        ctx.evidence(f"fork rc={fork.rc} 新逐字稿={[p.stem for p in others]} 原檔不變={_sha(original) == before}")
        if fork.rc != 0 or len(others) != 1 or "kiwi7731" not in others[0].read_text(encoding="utf-8") or _sha(original) != before:
            bad.append("--fork-session 期望新 sid 逐字稿含原歷史、原逐字稿位元組不變")
        ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-14 期望不符：\n" + "\n".join(bad))
        ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
        ev(ctx, "qw14_fork", "改名行程存活、fork 新 sid、原逐字稿不變")
    finally:
        if row_path is not None:
            row_path.unlink(missing_ok=True)
        remove_tasks_like(f"AutoSDD_HandoffSpawn_{sb.sid[:8]}_*")
        for p in (projects_dir() / slug_of(sb.root)).glob("*.jsonl"):
            remove_tasks_like(f"AutoSDD_Sentinel_{p.stem}")


rv_qw14.MIN_WALL_SECONDS = rv_qw14.DESIGNED_WAIT_SECONDS = 1080  # park 到點＝8 分＋10 分


# ═════════════════════════════════════════════════════════ E2E-QW-17
@case("RV-QW17", "quotawall", refs=("E2E-QW-17", "REQ-QW-45", "REQ-QW-46"), long=True, sched=True, sched_scope="section")
def rv_qw17(ctx: CaseContext) -> None:
    """E2E-QW-17：改名的真 claude（背景掛真 keepwarm single、3 分）與 `claude-x.exe` 兩行程；真 `winproc`／`procstop` 判映像
    （接受改名者、拒 `claude-x.exe`）；沙盒包跨 sid 關舊窗一次（目標 pid 已結束 ⇒ `open_failed`）⇒ `oldwin_close_degraded` 一列；
    改名行程的背景 keepwarm 結束後逐字稿出現新 assistant 記錄。另以真 `handoff --ack` 對映像不在家族的活行程降級一次。"""
    started = time.monotonic()
    sb = ctx.sandbox(probe_hooks=False)
    claude_exe = _copy_claude(sb)
    write_quota(sb, [axis("five_hour", 90, 1.0)])  # 判決 WAIT_RESET ⇒ 單跳到 reset＋2 分（約 3 分）
    cmd = (f"$env:AUTOSDD_QUOTA_CACHE_DIR='{sb.root / 'qcache'}'; $env:HTTPS_PROXY='http://127.0.0.1:9'; $env:AUTOSDD_KEEPWARM_MIN_CTX_TOKENS='1'; "
           f"& '{PY}' '{REPO / 'tools' / 'sessionctl.py'}' keepwarm --sid {sb.sid} --projects-dir '{projects_dir() / slug_of(sb.root)}' --poll-sec 3")
    proc = _start_long(ctx, sb, claude_exe, cmd)
    renamed = _rename(claude_exe, proc.pid)
    other = sb.root / "realcli" / "claude-x.exe"
    shutil.copyfile(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe", other)  # platform-ok: Windows 專屬真機載具
    stranger = subprocess.Popen([str(other), "/c", "ping -n 120 127.0.0.1 >nul"], cwd=str(sb.root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # noqa: S603
                                stderr=subprocess.DEVNULL, creationflags=NOWIN)
    sb.procs.append(stranger)
    time.sleep(1)
    img_new, img_x = _image(proc.pid), _image(stranger.pid)
    judge = _product(f"from lib.sessionctl import procstop; print([procstop.image_allowed({img_new!r}), procstop.image_allowed({img_x!r})])", sb.env(), sb.root)
    ctx.evidence(f"改名={renamed.name} QueryFullProcessImageNameW={img_new!r}／{img_x!r} 家族判準={judge.stdout.strip()} rc={judge.returncode}")
    bad = []
    if img_new != renamed.name.lower():
        bad.append(f"映像查詢應回改名後全名 {renamed.name}：{img_new!r}")
    if judge.stdout.strip() != "[True, False]":
        bad.append(f"家族判準期望接受改名者、拒 claude-x.exe：{judge.stdout.strip()} {judge.stderr[-200:]}")

    # 跨 sid 關舊窗（沙盒包；目標行程已結束 ⇒ open_failed ⇒ 降級出聲）
    w = _world(ctx, sb, stopped=True)
    born = json.loads(next((sb.root / "home" / ".claude" / "sessions").glob("*.json")).read_text(encoding="utf-8"))["procStart"]
    dead_pid = w["proc"].pid
    _end_stand_in(w["proc"])
    ctx.check(bool(_until(lambda: _gone(dead_pid), 20, 0.5)), f"替身行程 {dead_pid} 結束後仍可開啟")
    w["pkg"].with_suffix(".ack").write_text(f"{w['new']}\n", encoding="utf-8")
    ack = run([PY, str(REPO / "tools" / "sessionctl.py"), "handoff", "--ack", str(w["pkg"])], cwd=sb.root, env=w["env"], timeout=120)
    res = _product("import os, json; from lib.sessionctl import oldwin; "
                   f"r = oldwin.close_if_eligible({w['old']!r}, {w['new']!r}, {str(w['pkg'])!r}, env=os.environ, created_of=lambda pid: {born} if pid == {dead_pid} else None); "
                   "print(json.dumps({'closed': r['closed'], 'reason': r['reason']}))", w["env"], sb.root)
    degraded = _events(sb, "oldwin_close_degraded")
    ctx.evidence(f"ack rc={ack.returncode} close rc={res.returncode} out={res.stdout[-300:]} err={res.stderr[-300:]} degraded={degraded}")
    if len(degraded) != 1 or degraded[0].get("reason") != "open_failed":
        bad.append(f"oldwin_close_degraded 期望恰 1 列 open_failed：{degraded}")

    # 降級走真 `handoff --ack` 路徑（上一段直接呼叫 `close_if_eligible`，抓不到 `--ack` 接線斷掉）：
    # 登記列指向仍活著的 `claude-x.exe`（映像不在家族 ⇒ `image_not_allowed`，可降級且行程不得被殺）
    ww = _world(ctx, sb, stopped=True)
    sessions = sb.root / "home" / ".claude" / "sessions"
    (sessions / f"{ww['proc'].pid}.json").unlink()
    _end_stand_in(ww["proc"])
    (sessions / f"{stranger.pid}.json").write_text(json.dumps({"pid": stranger.pid, "sessionId": ww["old"], "procStart": _born(stranger.pid), "entrypoint": "cli",
                                                              "status": "idle", "cwd": str(sb.root)}), encoding="utf-8")
    ack2 = run([PY, str(REPO / "tools" / "sessionctl.py"), "handoff", "--ack", str(ww["pkg"])], cwd=sb.root, env=ww["env"], timeout=120)
    via_ack = [r for r in _events(sb, "oldwin_close_degraded") if r.get("old") == ww["old"]]
    ctx.evidence(f"ack 路徑 rc={ack2.returncode} out={ack2.stdout[-300:]!r} degraded={via_ack} claude-x 存活={stranger.poll() is None}")
    if ack2.returncode != 0 or len(via_ack) != 1 or via_ack[0].get("reason") != "image_not_allowed":
        bad.append(f"`handoff --ack` 路徑期望降級恰 1 列 image_not_allowed：rc={ack2.returncode} {via_ack}")
    if stranger.poll() is not None:
        bad.append("映像不在家族的行程不得被終止")
    remove_tasks_like(f"{sb.oldwin_prefix()}*")

    # 改名行程的背景任務結束後叫得醒
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    holder_trace = sb.root / "traces" / "autosdd_session_switch.jsonl"
    done = _until(lambda: proc.poll() is not None or None, 360, 5.0)
    rows = [json.loads(x) for x in holder_trace.read_text(encoding="utf-8").splitlines() if x.strip()] if holder_trace.is_file() else []
    verdict = [r for r in rows if r.get("event") == "keepwarm_verdict"]
    ctx.check(bool(verdict), f"keepwarm 沒有判決痕跡：{[r.get('event') for r in rows]} claude rc={proc.poll()} tree={sandbox_tree(sb, proc.pid)}")
    ended_at = datetime.fromisoformat(verdict[-1]["at"]).timestamp()
    after = []
    for line in tr.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("{"):
            rec = json.loads(line)
            if rec.get("type") == "assistant" and datetime.fromisoformat(str(rec["timestamp"]).replace("Z", "+00:00")).timestamp() > ended_at:
                after.append((rec["timestamp"], str((rec.get("message") or {}).get("content"))[:80]))
    ctx.evidence(f"claude 結束={bool(done)} rc={proc.poll()} keepwarm_verdict={verdict[-1]} 之後的 assistant 記錄={after[:3]}")
    if not after:
        bad.append("背景任務結束後逐字稿沒有新的 assistant 記錄（改名行程叫不醒）")
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-17 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw17_image", f"image={img_new}、claude-x 被拒、degraded open_failed、叫醒 {len(after)} 筆")


rv_qw17.MIN_WALL_SECONDS = rv_qw17.DESIGNED_WAIT_SECONDS = 180  # keepwarm 單跳＝reset 1 分＋2 分
