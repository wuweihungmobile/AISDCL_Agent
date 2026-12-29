# ruff: noqa: E501
"""quotawall 停工面（park 到點）：RV-QW12（讓路／卡死／交棒重判）、RV-QW13（關窗後失敗鏈三輪）、RV-QW15（失敗出聲＋哨兵接手）。

載具：工具副本沙盒＋假 `claude`（`fakeclaude`）＋真 schtasks park job＋真 keepwarm／真 `claude -p`；不開任何視窗。
OI-20261229-003 起 park 到點要原主視窗活著才開接手視窗：要驗讓路／失敗鏈的沙盒掛替身主視窗（`MainWindows`）；
同 sid 有活窗時 RESUME 一律 fork（`-r <sid> --fork-session`）。
變體各自一個沙盒、同時掛排程、共用一段等待（備援到點＝primary＋10 分是程式常數，照實等）。
"""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from lib import sandbox_scope
from lib.proc_tree import popen_into

from .. import interactive
from ..driver import find_claude
from ..sandbox import kill_tree, projects_dir, slug_of
from . import CaseContext, case
from .autoswitch_hand import quotawall_schema
from .prd_px_lib import ev, t5, t5_sandbox_env
from .quotawall_keepwarm import _Clock, _fresh_cache, _Kw, _last_verdict
from .quotawall_notify_sink import SINK_PATCH, argv_problems
from .quotawall_park_lib import resume, sandbox_tree, suspend, wait_plan
from .quotawall_park_win import _product
from .quotawall_park_window import MainWindows, refused_problems
from .quotawall_plan import LOW_MIN_CTX, SESSIONCTL
from .sentinel import _env as sentinel_env
from .sessionctl_park import (
    PY,
    age_transcript,
    get_task,
    install_tools,
    make_package,
    ps,
    remove_tasks_like,
    run,
    transcript_path,
)
from .sideeffect_lib import (
    Armed,
    arm_park,
    calls,
    events,
    iso_at,
    marker_of,
    new_box,
    now,
    pick_resume_ctx,
    prep_pkg,
    sessionctl,
)

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TRACE = "autosdd_session_switch.jsonl"


def _rows(sb, *names: str) -> list[dict]:
    return [e for e in events(sb) if e.get("event") in names]


def _epoch(text: str) -> float:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()


def _until(pred, timeout_s: float, step: float = 5.0):
    end = time.time() + timeout_s
    while time.time() < end:
        got = pred()
        if got:
            return got
        time.sleep(step)
    return pred()


def _new_sids(sb) -> list[str]:
    """本沙盒逐字稿目錄裡 stem ≠ 原 sid 的檔（替身新開的 session）。"""
    proj = projects_dir() / slug_of(sb.root)
    return [p.stem for p in proj.glob("*.jsonl") if p.stem != sb.sid] if proj.is_dir() else []


def _drop_tasks(sb) -> None:
    """撤本沙盒的 park／哨兵排程（含替身開出的新 sid 被武裝的哨兵）。"""
    remove_tasks_like(f"AutoSDD_HandoffSpawn_{sb.sid[:8]}_*")
    for sid in [sb.sid, *_new_sids(sb)]:
        remove_tasks_like(f"AutoSDD_Sentinel_{sid}")


def _arm(ctx: CaseContext, sb, exe, *, lead_min: float, ctx_tokens, age_s: float, lease: int, why: str) -> Armed:
    with ctx.sched_section():
        return arm_park(ctx, sb, exe, at=now() + timedelta(minutes=lead_min), ctx_tokens=ctx_tokens, age_s=age_s, grant_minutes=lease, why=why)


# ═════════════════════════════════════════════════════════ E2E-QW-12
# lease_minutes：(a) 讓路重排到「新 wake＋10 分」，未宣告時下方 lease=45 會被默默壓成 30 分
@case("RV-QW12", "quotawall", refs=("E2E-QW-12", "REQ-QW-32", "REQ-QW-42", "REQ-QW-61"), long=True, sched=True, sched_scope="section", lease_minutes=45)
def rv_qw12(ctx: CaseContext) -> None:
    """E2E-QW-12 四變體（各自沙盒、各自真 park job、假 claude）：(a) 到點時 keepwarm 因替身 reset 延後仍在等 ⇒
    `park_yield_primary`、新排程 NextRunTime＝新 wake＋10 分；(b) keepwarm 正常結束、主控寫出記錄 ⇒ skip、假 claude 0；
    (c) 凍住 keepwarm（S6）⇒ 觀察 180 秒後 RESUME，`session_switch_spawning` 早於假 claude 呼叫；
    (d) 凍住 keepwarm、到點走 FRESH（`fresh_ok`）開出新 session 後恢復 ⇒ ≤65 秒 `handed_over`、無 `.resumed`、`.sealed` 仍在。
    對齊：原文 (d) 接 (c)，但 DES §7.x 普通 `-r`（RESUME）不算交棒（`park_chain` 模組說明），交棒重判只對 FRESH／fork 成立，
    故 (d) 另用一套沙盒走 FRESH。"""
    started = time.monotonic()
    resume_ctx, _why = pick_resume_ctx()
    bad: list[str] = []
    boxes: dict[str, tuple] = {}
    kws: dict[str, _Kw] = {}
    frozen: dict[str, list[int]] = {}
    stubs = []
    wins = MainWindows()
    try:
        # (c) 的假 claude 用 fresh_ok：原主視窗活著 ⇒ RESUME 走 fork，替身只在 fork 形狀下寫出新逐字稿＝成功
        for tag, mode, ctx_tokens in (("a", "resume_ok", resume_ctx), ("b", "resume_ok", resume_ctx), ("c", "fresh_ok", resume_ctx), ("d", "fresh_ok", None)):
            sb, exe = new_box(ctx, mode=mode, sleep=5)
            wins.open(sb)
            armed = _arm(ctx, sb, exe, lead_min=3, ctx_tokens=ctx_tokens, age_s=1800, lease=45, why=f"rv qw12 {tag} yield check")
            fin = sessionctl(sb, "handoff", "--finalize", str(armed.pkg))
            ctx.evidence(f"({tag}) finalize rc={fin.returncode} fire_at={iso_at(armed.fire_at)} primary={armed.marker[quotawall_schema.MK_PRIMARY_WAKE_AT]}")
            clock = _Clock()
            wake = _epoch(armed.marker[quotawall_schema.MK_PRIMARY_WAKE_AT])
            state = {"reset": wake - 120.0, "pct": 90.0}
            clock.fn = lambda _t, s=state, c=clock: {"five_hour": (s["pct"], c.reset_in(s["reset"] - c.zero))}
            if tag == "a":  # 到目標時回 100％＋reset 延後 ⇒ keepwarm defer（wake_at 更新到新 reset＋2 分）
                clock.fn = (lambda t, c=clock, w=wake: {"five_hour": (100.0, c.reset_in(w + 18 * 60 - c.zero))}
                            if time.time() > w - 30 else {"five_hour": (90.0, c.reset_in(w - 120 - c.zero))})
            stub_cm = t5(sb, clock.responder())
            stub = stub_cm.__enter__()
            stubs.append(stub_cm)
            env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
            kws[tag] = _Kw(sb, env, armed.projdir, clock)
            boxes[tag] = (sb, armed, clock, env)
        for tag, kw in kws.items():
            plan = wait_plan(kw)
            ctx.check(plan is not None and plan["source"] == "park" and plan["mode"] == "single", f"({tag}) keepwarm 期望 single／park、實得 {plan}")
        for tag in ("c", "d"):
            frozen[tag] = suspend(boxes[tag][0], kws[tag].proc)
        ctx.evidence(f"凍結 pid={frozen}")
        sealed = {t: boxes[t][1].pkg.with_suffix(".sealed").exists() for t in ("d",)}
        ctx.check(sealed["d"], "(d) 前提：交接包應已封存（.sealed）")

        # (a)：目標時刻那次讀數要現取——快取 TTL 內的舊讀數（90%）會讓主載具照原目標 resume、不 defer
        asb, aarm = boxes["a"][0], boxes["a"][1]
        time.sleep(max(0.0, _epoch(aarm.marker[quotawall_schema.MK_PRIMARY_WAKE_AT]) - 20 - time.time()))
        _fresh_cache(asb)
        fire_max = max(b[1].fire_at for b in boxes.values())
        kws["b"].wait_end(kws["b"].clock.since() + 420)
        ctx.check(_last_verdict(kws["b"].text()) == "KEEPWARM_VERDICT=resume", f"(b) keepwarm 期望正常結束 resume：{kws['b'].text()[-300:]!r}")
        bsb, barm = boxes["b"][0], boxes["b"][1]

        def b_turn() -> None:
            tr = barm.projdir / f"{bsb.sid}.jsonl"
            rec = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(), "sessionId": bsb.sid, "uuid": str(uuid.uuid4()),
                   "message": {"id": "msg_rv_qw12b", "role": "assistant", "model": "claude-haiku-4-5", "content": [{"type": "text", "text": "resumed"}],
                               "usage": {"input_tokens": 1, "cache_read_input_tokens": resume_ctx, "cache_creation_input_tokens": 0, "output_tokens": 1}}}
            with open(tr, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(rec) + "\n")

        while now() < barm.fire_at - timedelta(seconds=60):
            time.sleep(10)
        b_turn()  # 主控被叫醒後寫出記錄
        _until(lambda: now() > fire_max + timedelta(seconds=5) or None, (fire_max - now()).total_seconds() + 30)

        # (a) 讓路重排
        yields = _until(lambda: _rows(asb, "park_yield_primary"), 120)
        ctx.check(bool(yields), f"(a) 沒有 park_yield_primary；痕跡={[e.get('event') for e in events(asb)]}")
        mk = marker_of(asb)
        holder = json.loads((asb.root / "traces" / "keepwarm" / f"{asb.sid}.holder").read_text(encoding="utf-8"))
        new_wake = quotawall_schema.holder_wake(holder).wake_at
        label = mk["jobs"][0]["label"]
        task = get_task(label)
        next_run = _epoch(task["next_run_time"]) if task and task["next_run_time"] else None
        ctx.evidence(f"(a) yield={yields[-1]} new_wake={new_wake} marker.fire_at={mk['fire_at']} 排程 {label} NextRunTime={task and task['next_run_time']}")
        if next_run is None or abs(next_run - (new_wake + 600)) > 60:
            bad.append(f"(a) 新排程 NextRunTime 期望≈新 wake＋10 分（{new_wake + 600:.0f}）、實得 {next_run}")
        if calls(asb):
            bad.append(f"(a) 讓路時假 claude 不得被呼叫、實得 {len(calls(asb))}")

        # (b) 正常結束＋主控有記錄 ⇒ skip
        skip_b = _until(lambda: _rows(bsb, "handoff_spawn_skipped"), 240)
        ctx.evidence(f"(b) skip={skip_b}")
        if not skip_b or skip_b[-1].get("reason") not in ("primary_woke", "live_driver", "resumed") or calls(bsb):
            bad.append(f"(b) 期望 skip primary_woke／live_driver／resumed 且假 claude 0、實得 {skip_b} calls={len(calls(bsb))}")

        # (c) 卡死 ⇒ 觀察 180 秒後 RESUME
        csb = boxes["c"][0]
        done_c = _until(lambda: _rows(csb, "park_resumed", "park_spawned", "park_chain_failed"), 420)
        start_c, spawn_c, route_c = _rows(csb, "park_job_start"), _rows(csb, quotawall_schema.EV_SPAWNING), _rows(csb, "park_route")
        cc = calls(csb)
        ctx.evidence(f"(c) job_start={start_c} route={route_c} spawning={spawn_c} attempts={_rows(csb, 'park_attempt')} calls={cc} done={done_c}")
        if not (done_c and spawn_c and cc and start_c):
            bad.append("(c) 期望 park job 在觀察期後開出假 claude，實得缺痕跡")
        else:
            observed = _epoch(spawn_c[0]["at"]) - _epoch(start_c[-1]["at"])
            if observed < 180:
                bad.append(f"(c) 觀察期應 ≥180 秒、實得 {observed:.0f} 秒")
            if _epoch(spawn_c[0]["at"]) > _epoch(cc[0]["at"]):
                bad.append("(c) session_switch_spawning 應早於假 claude 呼叫時戳")
            if not route_c or route_c[-1].get("route") != "RESUME":
                bad.append(f"(c) park_route 期望 RESUME、實得 {route_c}")
            if not _rows(csb, "park_attempt"):
                bad.append("(c) 缺 park_attempt")
            if not ("-r" in cc[0]["argv"] and csb.sid in cc[0]["argv"] and "--fork-session" in cc[0]["argv"]):
                bad.append(f"(c) 原主視窗活著 ⇒ argv 期望 -r <sid> --fork-session：{cc[0]['argv'][:4]}")

        # (d) FRESH 開出新 session 後恢復舊 keepwarm
        dsb, darm = boxes["d"][0], boxes["d"][1]
        done_d = _until(lambda: _rows(dsb, "park_spawned", "park_chain_failed"), 420)
        ctx.evidence(f"(d) route={_rows(dsb, 'park_route')} done={done_d} calls={calls(dsb)} new_sids={_new_sids(dsb)}")
        ctx.check(bool(done_d) and done_d[-1]["event"] == "park_spawned", f"(d) 期望 park_spawned：{[e.get('event') for e in events(dsb)]}")
        t0 = time.time()
        resume(frozen.pop("d"))
        ended = kws["d"].wait_end(kws["d"].clock.since() + 65)
        ctx.evidence(f"(d) 恢復後 {time.time() - t0:.0f}s ended={ended} 輸出={kws['d'].text()[-300:]!r}")
        if not ended or _last_verdict(kws["d"].text()).split()[0:1] != ["KEEPWARM_VERDICT=handed_over"]:
            bad.append(f"(d) 期望 ≤65 秒 handed_over、實得 ended={ended} {_last_verdict(kws['d'].text())!r}")
        if darm.pkg.with_suffix(".resumed").exists() or not darm.pkg.with_suffix(".sealed").exists():
            bad.append("(d) 包不得有 .resumed、.sealed 不得被刪")
        for tag, (sb, _a, _c, _e) in boxes.items():
            if (sb.root / "traces" / "oldwin" / "events.jsonl").is_file() and "oldwin_close" in (sb.root / "traces" / "oldwin" / "events.jsonl").read_text(encoding="utf-8"):
                bad.append(f"({tag}) 全程不得有任何行程被終止（oldwin_close 痕跡出現）")
    finally:
        for pids in frozen.values():
            resume(pids)
        wins.__exit__(None, None, None)
        for kw in kws.values():
            kw.kill()
        for cm in stubs:
            cm.__exit__(None, None, None)
        for sb, *_ in boxes.values():
            _drop_tasks(sb)
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-12 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw12_yield", "(a) 讓路重排、(b) skip、(c) 觀察 180s 後 RESUME、(d) FRESH 後舊 keepwarm handed_over")


rv_qw12.MIN_WALL_SECONDS = rv_qw12.DESIGNED_WAIT_SECONDS = 780  # park 到點＝primary 3 分＋10 分


# ═════════════════════════════════════════════════════════ E2E-QW-13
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


@case("RV-QW13", "quotawall", refs=("E2E-QW-13", "REQ-QW-33", "REQ-QW-34", "REQ-QW-39", "REQ-QW-44", "REQ-QW-61"), long=True, sched=True, sched_scope="section")
def rv_qw13(ctx: CaseContext) -> None:
    """E2E-QW-13：真 `claude -p` 沙盒 session 掛 keepwarm 後殺掉行程樹（主載具死了），真 park 到點（假 claude）。
    OI-20261229-003 起分兩組：
    原主視窗活著（替身主視窗）⇒ (a) `fail`：RESUME（fork）＋FRESH 兩次皆經同一替身、attempts 兩列、`status=failed`、
    `park_chain_failed`；(b)（F4＝RESUME ⇒ fork）與 (f)（逐字稿無 usage ⇒ FRESH）正控；(c) 到點前撤租約 ⇒ L1 拒絕
    `refused`、無嘗試。
    視窗已關 ⇒ (g) 只有行程沒了：不開窗、`failed／main_window_gone`、通知一次；(h) 另有 SessionEnd 紀錄（人關的）：
    `cancelled／closed_by_human:*`、不通知。兩者假 claude 0 次。"""
    started = time.monotonic()
    bad: list[str] = []
    boxes = {}
    wins = MainWindows()
    try:
        for tag, mode, strip in (("a", "fail", False), ("b", "fresh_ok", False), ("f", "fresh_ok", True), ("c", "resume_ok", False),
                                 ("g", "fresh_ok", False), ("h", "fresh_ok", False)):
            boxes[tag] = _qw13_box(ctx, mode, strip=strip, notify_site=tag == "g")
            if tag not in ("g", "h"):
                wins.open(boxes[tag][0])
        hsb = boxes["h"][0]
        ended = _product(f"from lib.sessionctl import lost_window_facts as f; print(f.record_start({hsb.sid!r}), f.record_end({hsb.sid!r}, 'prompt_input_exit'))", hsb.env(), hsb.root)
        ctx.check(ended.stdout.strip() == "True True", f"(h) 寫不進視窗結束紀錄：{ended.stdout[-200:]} {ended.stderr[-300:]}")
        sandbox_scope.revoke(boxes["c"][0].home)  # (c) 到點時沒有租約
        fire_max = max(b[3] for b in boxes.values())
        ctx.evidence("fire_at=" + " ".join(f"{t}={iso_at(b[3])}" for t, b in boxes.items()))
        while now() < fire_max:
            time.sleep(10)
        for tag, (sb, *_r) in boxes.items():
            _until(lambda s=sb: (marker_of(s) or {}).get("status") != "armed" or None, 420)
        for tag, (sb, exe, pkg, _f, _m) in boxes.items():
            mk, cc = marker_of(sb), calls(sb)
            attempts = (mk.get("outcome") or {}).get("attempts") or []
            names = [e.get("event") for e in events(sb)]
            route = [r.get("route") for r in _rows(sb, "park_route")]
            ctx.evidence(f"({tag}) status={mk['status']} route={route} attempts={attempts} calls={[c['argv'][:4] for c in cc]} events={names[-8:]}")
            if tag == "g":
                bad += refused_problems(sb, tag, "failed", "main_window_gone")
            elif tag == "h":
                bad += refused_problems(sb, tag, "cancelled", "closed_by_human")
            elif tag == "a":
                if not (len(cc) == 2 and len(attempts) == 2 and mk["status"] == "failed" and "park_chain_failed" in names):
                    bad.append(f"(a) 期望 2 次呼叫／attempts 2／failed／park_chain_failed、實得 calls={len(cc)} attempts={len(attempts)} {mk['status']}")
                elif not (sb.sid in cc[0]["argv"] and "--fork-session" in cc[0]["argv"] and "-r" not in cc[1]["argv"]):
                    bad.append(f"(a) argv 期望 RESUME（-r sid --fork-session）後 FRESH：{[c['argv'][:4] for c in cc]}")
            elif tag in ("b", "f"):
                want = "RESUME" if tag == "b" else "FRESH"  # 產品痕跡與 TCS 同為大寫
                if not route or route[-1] != want:
                    bad.append(f"({tag}) park_route 期望 {want}、實得 {route}（不一致 ⇒ ENV 重跑，不判 PASS）")
                event = "park_resumed" if tag == "b" else "park_spawned"
                if mk["status"] != "fired" or event not in names or len(cc) != 1:
                    bad.append(f"({tag}) 期望 fired／{event}／呼叫 1 次、實得 {mk['status']} calls={len(cc)}")
                elif tag == "b" and ("-r" not in cc[0]["argv"] or sb.sid not in cc[0]["argv"] or "--fork-session" not in cc[0]["argv"] or not _new_sids(sb)):
                    bad.append(f"(b) argv 期望 -r <sid> --fork-session 且替身寫出新逐字稿：{cc[0]['argv'][:4]} new={_new_sids(sb)}")
                elif tag == "f" and (str(pkg) not in " ".join(cc[0]["argv"]) or not _new_sids(sb)):
                    bad.append(f"(f) argv 期望含交接包路徑且替身寫出新逐字稿：{cc[0]['argv']} new={_new_sids(sb)}")
            else:
                left = list((sb.home / "traces").rglob("*park_failed*.md"))
                queue = sb.home / "traces" / "autosdd_notify_queue.json"
                if not (mk["status"] == "refused" and "sideeffect_refused" in names and not cc and not left and not queue.exists()
                        and "park_attempt" not in names and "park_yield_primary" not in names):
                    bad.append(f"(c) 期望 refused／sideeffect_refused／無 attempt／無 handback／佇列 0／呼叫 0、實得 {mk['status']} calls={len(cc)} handback={left}")
    finally:
        wins.__exit__(None, None, None)
        for sb, *_ in boxes.values():
            _drop_tasks(sb)
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-13 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw13_chain", "(a) fail 兩次→failed、(b) RESUME→fork／FRESH 正控、(c) refused、(g) main_window_gone、(h) closed_by_human")


rv_qw13.MIN_WALL_SECONDS = rv_qw13.DESIGNED_WAIT_SECONDS = 720  # park 到點＝2 分＋10 分


# ═════════════════════════════════════════════════════════ E2E-QW-15
def _qw15_register_env(sb, tag: str) -> dict:
    """登記行程環境。開通知輪（on）不得帶通知鍵：沙盒預設的空字串會經 `--job-env` 轉送成 job 端的
    關閉值，`notify_enabled` 因此恆假、sink 恆 0 則；開啟值又會讓登記被拒（TCS：改寫標記而非環境）。"""
    env = sentinel_env(sb)
    if tag == "on":
        env.pop("AUTOSDD_DESKTOP_NOTIFY", None)
    return env


def _qw15_box(ctx: CaseContext, resume_ctx: int, tag: str):
    """工具副本沙盒（通知出口重導到 sink 並納入基線）＋假 claude fail＋交接包；park 時武裝沙盒哨兵。"""
    sb, exe = new_box(ctx, mode="fail", sleep=1)
    target = sb.root / "tools" / "lib" / "quota_escalation.py"
    with open(target, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(SINK_PATCH)
    for args in (["add", "-A"], ["commit", "-q", "-m", "rv notify sink"]):
        subprocess.run(["git", *args], cwd=str(sb.root), check=True, capture_output=True, creationflags=NOWIN)
    pkg = prep_pkg(ctx, sb, ctx_tokens=resume_ctx, age_s=1800)
    ctx.grant_side_effects(sb, minutes=60, window=False)
    name = f"AutoSDD_Sentinel_{sb.sid}"
    ctx.sched_track(name)
    from .sessionctl_park import write_park_grade_quota  # noqa: PLC0415

    with ctx.sched_section():
        # WHY（D-25）：本案要驗「park 失敗後哨兵接手」，故 park 這一次刻意開沙盒哨兵
        write_park_grade_quota(sb)  # 拿到鎖才寫：等鎖超過快取 TTL 會去打真端點，量不到就掛不上
        at = now() + timedelta(minutes=2)  # 同 `_qw13_box`：拿到鎖才起算
        r = run([PY, str(sb.root / "tools" / "sessionctl.py"), "park", "--session-id", sb.sid, "--at", iso_at(at), "--note", "rv qw15 notify", "--pkg", str(pkg), "--claude", str(exe)],
                cwd=sb.root, env=_qw15_register_env(sb, tag), timeout=240)
    ctx.check(r.returncode == 0, f"park rc={r.returncode} {r.stdout[-300:]} {r.stderr[-300:]}")
    mk = marker_of(sb)
    ctx.sched_track(mk["jobs"][0]["label"])
    ctx.check(get_task(name) is not None, f"沙盒哨兵沒有武裝：{r.stdout[-400:]}")
    return sb, exe, pkg, datetime.fromisoformat(mk["fire_at"])


def _hook(sb, name: str, payload: dict) -> str:
    r = subprocess.run([PY, str(sb.root / ".claude" / "hooks" / name)], input=json.dumps(payload), cwd=str(sb.root), env=sb.env({"CLAUDE_PROJECT_DIR": str(sb.root)}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=NOWIN)
    return r.stdout + r.stderr


@case("RV-QW15", "quotawall", refs=("E2E-QW-15", "REQ-QW-34", "REQ-QW-35", "REQ-QW-36", "REQ-QW-44", "REQ-QW-49"), long=True, sched=True, sched_scope="section")
def rv_qw15(ctx: CaseContext) -> None:
    """E2E-QW-15 兩輪（`desktop_notify` 空／1，兩個沙盒）：假 claude fail 的失敗鏈 ⇒ attempts 實際 rc、handback、佇列一列、
    通知 sink 0／1 則；真 SessionStart 含 handback、UserPromptSubmit 第一次注入提示第二次無；哨兵仍在，觸發其真巡邏 ⇒
    `sentinel_park_takeover`、接手的 FRESH 確有替身記錄、`failed_final`、全部同一替身。
    偏差：桌面通知出口在沙盒工具副本改寫成 sink（TCS 說的 SE 重導機制不存在）；哨兵巡邏用 `Start-ScheduledTask` 觸發真登記的工作。"""
    started = time.monotonic()
    resume_ctx, _why = pick_resume_ctx()
    bad: list[str] = []
    boxes = {}
    wins = MainWindows()
    try:
        for tag in ("off", "on"):
            boxes[tag] = _qw15_box(ctx, resume_ctx, tag)
            wins.open(boxes[tag][0])  # 失敗鏈與哨兵接手都要原主視窗活著（OI-20261229-003）
        on_sb = boxes["on"][0]
        path = on_sb.home / "traces" / "park" / f"{on_sb.sid}.json"
        mk = json.loads(path.read_text(encoding="utf-8"))
        mk[quotawall_schema.MK_DESKTOP_NOTIFY] = "1"  # 案例自有的標記操作（記入證據）
        path.write_text(json.dumps(mk, ensure_ascii=False), encoding="utf-8", newline="\n")
        ctx.evidence("(on) 登記後把標記 desktop_notify 改寫為 '1'")
        fire_max = max(b[3] for b in boxes.values())
        while now() < fire_max:
            time.sleep(10)
        for tag, (sb, exe, pkg, _f) in boxes.items():
            _until(lambda s=sb: (marker_of(s) or {}).get("status") == "failed" or None, 420)
            mk = marker_of(sb)
            ctx.check(mk["status"] == "failed", f"({tag}) 期望 failed：{mk['status']} events={[e.get('event') for e in events(sb)]}")
            time.sleep(10)  # announce 收尾
            attempts = mk["outcome"]["attempts"]
            raw = (sb.home / "traces" / "park" / f"{sb.sid}.json").read_text(encoding="utf-8")
            handback = list(sb.home.rglob(f"{sb.sid}_park_failed.md"))
            queue_path = sb.home / "traces" / "autosdd_notify_queue.json"
            queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.is_file() else []
            sink_path = sb.home / "traces" / "notify_sink.jsonl"
            sink = sink_path.read_text(encoding="utf-8").splitlines() if sink_path.is_file() else []
            ctx.evidence(f"({tag}) attempts={attempts} handback={handback} queue={queue} sink={len(sink)} calls={len(calls(sb))}")
            if len(attempts) != 2 or any(a.get("rc") in (None, 0) for a in attempts) or "spawn_rc" in raw:
                bad.append(f"({tag}) attempts 期望兩列實際 rc、無 spawn_rc 字面：{attempts}")
            if not _rows(sb, "park_chain_failed") or len(queue) != 1:
                bad.append(f"({tag}) 期望 park_chain_failed 且佇列 1 列、實得 {len(queue)}")
            if not handback or TRACE not in handback[0].read_text(encoding="utf-8"):
                bad.append(f"({tag}) handback 期望存在且指向痕跡：{handback}")
            want = 1 if tag == "on" else 0
            if len(sink) != want:
                bad.append(f"({tag}) 通知 sink 期望 {want} 則、實得 {len(sink)}")
            bad += argv_problems(sink, tag)
            start = _hook(sb, "context_budget_guard.py", {"hook_event_name": "SessionStart", "session_id": str(uuid.uuid4()), "cwd": str(sb.root), "source": "startup"})
            if f"{sb.sid}_park_failed" not in start:
                bad.append(f"({tag}) SessionStart 輸出應含該 handback：{start[-400:]!r}")
            sid2 = str(uuid.uuid4())
            ups = {"hook_event_name": "UserPromptSubmit", "session_id": sid2, "cwd": str(sb.root), "prompt": "hello"}
            first, second = _hook(sb, "sessionctl_guard.py", ups), _hook(sb, "sessionctl_guard.py", ups)
            ctx.evidence(f"({tag}) SessionStart 尾={start[-200:]!r} UPS1={first[-300:]!r} UPS2={second[-200:]!r}")
            if "park_failed" not in first or "park_failed" in second:
                bad.append(f"({tag}) UPS 期望第一次注入 park 失敗提示、第二次無：{first[-300:]!r}／{second[-200:]!r}")
        for tag, (sb, exe, pkg, _f) in boxes.items():
            name = f"AutoSDD_Sentinel_{sb.sid}"
            task = get_task(name)
            if not task or not task["next_run_time"]:
                bad.append(f"({tag}) 失敗鏈結束後哨兵排程應仍在且有 NextRunTime：{task}")
                continue
            before = len(calls(sb))
            rc, out = ps(f"Start-ScheduledTask -TaskName '{name}'")
            ctx.check(rc == 0, f"({tag}) 觸發哨兵失敗 {out[:200]}")
            got = _until(lambda s=sb: _rows(s, "sentinel_park_takeover"), 240)
            time.sleep(10)
            mk = marker_of(sb)
            cc = calls(sb)
            ctx.evidence(f"({tag}) takeover={got} status={mk['status']} outcome={mk.get('outcome')} calls={len(cc)}（接手前 {before}）")
            if not got or got[-1].get("result") != "failed_final" or len(cc) <= before:
                bad.append(f"({tag}) 期望 sentinel_park_takeover result=failed_final 且接手有替身記錄：{got} calls={len(cc)}")
            if not any("-r" not in c["argv"] for c in cc[before:]):
                bad.append(f"({tag}) 接手應含 FRESH 嘗試（未被 dedup 拒）：{[c['argv'][:2] for c in cc[before:]]}")
    finally:
        wins.__exit__(None, None, None)
        for sb, *_ in boxes.values():
            _drop_tasks(sb)
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-15 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw15_notify", "兩輪失敗鏈出聲（sink 0／1、佇列 1）、哨兵接手 failed_final")


rv_qw15.MIN_WALL_SECONDS = rv_qw15.DESIGNED_WAIT_SECONDS = 720  # park 到點＝2 分＋10 分
