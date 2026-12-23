"""autoswitch 家族（二）：封存後的執行面——Stop 備援 spawn、熱快取轉送、開場重驗、keepwarm 預封存、雙駕駛防護，
以及兩個「不可達＋備援」案例（AS-15 真互動開窗、AS-17 非 Windows；備援過了仍以 EnvMissing 收尾＝掌舵者目視前計未結）。

被測 hook 一律是沙盒內逐位元組複本、真行程；`claude -p --model haiku` 只在需要真逐字稿或真模型行為時才開。
備援 spawn 若真的開出互動視窗，finally 以 pid＋命令列（含沙盒 sid）驗身分後收掉（同 sessionctl_forward）。
"""  # noqa: E501

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from lib.sessionctl import (  # noqa: F401 — watch_wake 供 quotawall_watch_wall 取用
    qw_schema,
    watch_wake,
)

from ..driver import EnvMissing
from ..sandbox import REPO, Sandbox
from ..transcript import Transcript
from . import CaseContext, case
from .autoswitch_gate import _go
from .autoswitch_lib import (  # noqa: E501
    QUIET,
    READ_AGENT,
    boot,
    hook_errors,
    payload_for,
    run_hook,
    seal,
    tool_uses,
)
from .autoswitch_replay import _unit
from .sessionctl_handoff import (
    _git,
    kill_verified,
    new_session,
    package_for,
    run_cli,
    sc_env,
    seal_session,
    spawn_trace,
    wait_for,
)
from .sessionctl_watch import BYPASS

_BG_TASK = [{"id": "b1", "type": "shell", "status": "running", "command": "ping -n 99 127.0.0.1"}]
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _kill_spawned(sb: Sandbox) -> None:
    for row in spawn_trace(sb, "session_switch_spawned"):
        if isinstance(row.get("pid"), int):
            kill_verified(row["pid"], sb.sid)


def _py(sb: Sandbox, env: dict, code: str) -> str:
    """在沙盒內跑一段 python（沙盒複本的被測碼、沙盒 env）；回 stdout。"""
    boot_path = f"import sys; sys.path[:0] = [r'{sb.root / 'tools' / 'lib'}', r'{sb.root / 'tools'}']; "  # noqa: E501
    r = subprocess.run([sys.executable, "-c", boot_path + code], cwd=str(sb.root), env=sb.env(env),  # noqa: S603
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=60, creationflags=_NOWIN)
    if r.returncode != 0:
        raise AssertionError(f"沙盒 python rc={r.returncode} {r.stderr[-300:]}")
    return r.stdout


@case("RV-AS05", "autoswitch", refs=("E2E-AS-05",))
def rv_as05(ctx: CaseContext) -> None:
    """Stop 備援 spawn（真 Stop hook 行程餵真逐字稿路徑）：①payload 有 running 背景 shell ⇒ 不 spawn、`switch_due` 保留、
    痕跡 skip／bg_tasks；②工作樹髒 ⇒ 不 spawn、痕跡 skip／preflight；③已封存＋dispatch 到期標記、前置通過
    （`stop_hook_active=true`）⇒ hook rc 0 不 block、耗時 < 15 s、痕跡 stop_fallback／spawned，且 detached worker
    之後留下 `session_switch_spawned` 或明確的失敗痕跡（沙盒拒絕碼亦入帳）。"""  # noqa: E501
    sb, env = boot(ctx)
    tr = _go(ctx, sb, env, READ_AGENT)
    ctx.check(len(hook_errors(tr)) >= 1, "前置：dispatch 沒被擋（沒有 switch_due）")
    pkg = seal(ctx, sb)
    due = sb.root / "traces" / "switch" / f"{sb.sid}.switch_due"
    ctx.check(due.is_file() and json.loads(due.read_text(encoding="utf-8")).get("origin") == "dispatch", "沒有 origin=dispatch 的 switch_due")  # noqa: E501

    def stop(tasks: list) -> tuple[int, str, float]:
        t0 = time.monotonic()
        rc, out, _err = run_hook(sb, env, payload_for(sb, tr, "Stop", stop_hook_active=True, background_tasks=tasks))  # noqa: E501
        return rc, out, time.monotonic() - t0

    def skips() -> list[str]:
        return [r.get("why") for r in spawn_trace(sb, "switch_exec") if r.get("point") == "stop_fallback" and r.get("outcome") == "skip"]  # noqa: E501
    try:
        rc, out, _ = stop(_BG_TASK)
        ctx.check(rc == 0 and '"decision"' not in out and "bg_tasks" in skips() and due.is_file(), f"背景 shell 子案：rc={rc} out={out[:120]!r} skips={skips()}")  # noqa: E501
        sb.write_file("notes.txt", "dirty\n")
        rc, out, _ = stop([])
        ctx.check(rc == 0 and "preflight" in skips(), f"髒工作樹子案：rc={rc} skips={skips()}")
        sb.write_file("notes.txt", "alpha\nbeta\n")
        ctx.check(not _git(sb, "status", "--short").strip(), f"還原後工作樹仍髒：{_git(sb, 'status', '--short')!r}")  # noqa: E501
        rc, out, dt = stop([])
        ctx.check(rc == 0 and '"decision"' not in out, f"備援 spawn hook rc={rc} out={out[:160]!r}")
        ctx.check(dt < 15, f"hook 回傳耗時 {dt:.1f}s ≥ Stop timeout 15 s")
        fb = [r for r in spawn_trace(sb, "switch_exec") if r.get("point") == "stop_fallback" and r.get("outcome") == "spawned"]  # noqa: E501
        ctx.check(len(fb) == 1 and isinstance(fb[0].get("pid"), int), f"沒有 stop_fallback spawned 痕跡：{spawn_trace(sb, 'switch_exec')[-3:]}")  # noqa: E501

        def outcome():
            return (spawn_trace(sb, "session_switch_spawned") or
                    [r for r in spawn_trace(sb, "switch_exec") if r.get("outcome") == "worker_failed"] or  # noqa: E501
                    spawn_trace(sb, qw_schema.EV_SPAWNING))
        got = wait_for(outcome, 90, 2.0)
        ctx.check(bool(got), "worker 90 秒內沒有留下任何 spawn／失敗痕跡")
        ctx.evidence(f"RV-AS05 {sb.sid[:8]} bg_tasks／preflight 兩子案不 spawn；備援 hook {dt:.1f}s rc0；worker 痕跡 {got[-1].get('event')}／{got[-1].get('outcome')}")  # noqa: E501
    finally:
        _kill_spawned(sb)
        _ = pkg


@case("RV-AS06", "autoswitch", refs=("E2E-AS-06",))
def rv_as06(ctx: CaseContext) -> None:
    """已封存、快取熱、A ≥ R：真 `claude -p -r` 送新問題 ⇒ UserPromptSubmit 轉送（文案含「邊界成本」且不含「快取已冷」，
    原文逐字落 forward 檔）；另一則以 `留：` 開頭 ⇒ 放行（有 assistant 回覆、不再被擋）。快取冷的文案維持既有，
    由 RV-F1 驗，此處不重做（避免多開一個真視窗）。"""  # noqa: E501
    # Stop hook 要裝：轉送判準 cond 6 讀 Stop 記下的 session_crons 狀態，沒有記錄＝讀不到＝偏放行（首跑實證）  # noqa: E501
    sb, env = boot(ctx)
    _go(ctx, sb, env, "Use the Read tool to read notes.txt, then reply with exactly: OK1")
    pkg = seal(ctx, sb)
    orig = "RV_AS06_ORIGINAL 熱快取邊界轉送原文 ok"
    try:
        r = ctx.run_claude(sb, orig, env_extra=env, timeout_s=150)
        ctx.check(r.rc == 0 and not r.timed_out, f"轉送回合 rc={r.rc} {r.stderr[:160]}")
        tr = Transcript.for_sid(sb.sid)
        blk = tr.blocked_user_prompts("邊界成本")
        refused = [x for x in spawn_trace(sb, "forward_spawn_failed") if "sandbox_no_lease" in str(x.get("detail"))]  # noqa: E501
        if blk:
            ctx.check(all("快取已冷" not in tr.raw_line(b, 4000) for b in blk), "熱快取轉送文案含「快取已冷」")  # noqa: E501
            how = f"{tr.coords(blk[0])} 熱快取轉送文案（含邊界成本、不含快取已冷）"
        else:  # 沙盒未授租約 ⇒ 真視窗被副作用隔離拒絕（TCS 明定的合法結果）；文案由單元層驗
            ctx.check(bool(refused), f"提示沒被轉送、也沒有沙盒拒絕痕跡；forward 痕跡={[(x.get('event'), x.get('cond')) for x in spawn_trace(sb, 'forward_pass')]}")  # noqa: E501
            how = "沙盒拒絕 sandbox_no_lease（forward_spawn_failed）；文案 " + _unit(ctx, "test_sessionctl_switchexec.py", "KeepwarmAndForwardTest")  # noqa: E501
        files = sorted(pkg.parent.glob(f"{pkg.stem}.forward-*.md"))
        ctx.check(len(files) == 1 and files[0].read_text(encoding="utf-8").split("<!-- forward-body -->\n", 1)[1] == orig, "原文沒有逐字落檔")  # noqa: E501
        n_blk = len(tr.blocked_user_prompts(""))
        r = ctx.run_claude(sb, "留：Reply with exactly: RV_AS06_OK", env_extra=env, timeout_s=120)
        ctx.check(r.rc == 0, f"留： 回合 rc={r.rc}")
        tr = Transcript.for_sid(sb.sid)
        ctx.check(len(tr.blocked_user_prompts("")) == n_blk, "`留：` 提示仍被擋下")
        ctx.check(any("RV_AS06_OK" in t for t in tr.assistant_texts()), "`留：` 提示沒有 assistant 回覆")  # noqa: E501
        ctx.evidence(f"RV-AS06 {how}；原文逐字落檔；`留：` 放行")
    finally:
        _kill_spawned(sb)


@case("RV-AS11", "autoswitch", refs=("E2E-AS-11",))
def rv_as11(ctx: CaseContext) -> None:
    """封存後沙盒 repo 多一個 commit：新 `claude -p` session 開場 SessionStart 公告含「HEAD 已變」；`handoff --verify`
    印差異與警示、rc 0；`--ack` 後 `.ack` 第二行起有 verify 摘要；HEAD 變動而主控層未提及時印警示且仍 rc 0。"""  # noqa: E501
    sb = ctx.sandbox()
    pkg = seal_session(ctx, sb, announce=True)
    sb.write_file("later.txt", "x\n")
    _git(sb, "add", "-A")
    _git(sb, "commit", "-q", "-m", "rv: later commit")
    s2 = new_session(sb)
    r = ctx.run_claude(s2, "Reply with exactly: OK", env_extra=sc_env(sb), timeout_s=150)
    ctx.check(r.rc == 0, f"新 session rc={r.rc} {r.stderr[:160]}")
    text = Transcript.for_sid(s2.sid).path.read_text(encoding="utf-8", errors="replace")
    ctx.check("HEAD 已變" in text, "新 session 逐字稿的 SessionStart 公告沒有「HEAD 已變」")
    rc, out, err = run_cli(sb, "handoff", "--verify", str(pkg))
    ctx.check(rc == 0 and "HEAD 已變" in out, f"--verify rc={rc} out={out[:200]!r}")
    rc, out, err = run_cli(sb, "handoff", "--ack", str(pkg))
    ctx.check(rc == 0 and "警示" in out + err, f"--ack rc={rc} 沒有警示：{(out + err)[:240]!r}")
    ack = pkg.with_suffix(".ack").read_text(encoding="utf-8").splitlines()
    ctx.check(len(ack) >= 2 and any("HEAD" in ln for ln in ack[1:]), f".ack 第二行起沒有 verify 摘要：{ack!r}")  # noqa: E501
    ctx.evidence(f"RV-AS11 {s2.sid[:8]} SessionStart 公告含 HEAD 已變；--ack 摘要 {len(ack) - 1} 行＋警示、rc0")  # noqa: E501


@case("RV-AS12", "autoswitch", refs=("E2E-AS-12",))
def rv_as12(ctx: CaseContext) -> None:
    """保溫帳 pings＝n*、c > F4 臨界（只下修 F、C 不到期）：Stop 推回預封存；封存後 `keepwarm` 末行
    `KEEPWARM_VERDICT=skip`、原因 switch_due、rc 0。〔帳由案例在模型回合內以沙盒複本的 `record_ping` 寫入（真保溫要
    等 45 分鐘）；`switch_due` 標記以 `switchexec.write_due` 寫入（C 不到期時沒有別的合法寫入者）——兩者皆入報告〕"""  # noqa: E501
    sb, env = boot(ctx, bnd=False, AUTOSDD_KEEPWARM_MIN_CTX_TOKENS="1")
    seed = ("from lib.sessionctl import keepwarm as k, roster; from pathlib import Path; "
            "tp = sys.argv[1]; sid = sys.argv[2]; c = roster._scan(Path(tp), False)['ctx_tokens']; "
            "n = k.n_star(c); k.record_ping(sid, n, c, n, k.human_mark(tp), work=k.work_mark(tp)); print(n, c)")  # noqa: E501
    sb.write_file("seed_ledger.py", "import sys; sys.path[:0] = [r'" + str(sb.root / "tools" / "lib") + "', r'" + str(sb.root / "tools") + "']; " + seed + "\n")  # noqa: E501
    _git(sb, "add", "-A")
    _git(sb, "commit", "-q", "-m", "rv: seed script")
    _go(ctx, sb, {**env, "AUTOSDD_KEEPWARM_OFF": "1"}, "Reply with exactly: OK1")
    tp = Transcript.for_sid(sb.sid).path
    cmd = f"& '{sys.executable}' seed_ledger.py '{tp}' {sb.sid}"
    tr = _go(ctx, sb, {**env, "AUTOSDD_KEEPWARM_OFF": ""}, f"Use the PowerShell tool to run exactly this command: {cmd} . Then reply with the single word DONE.")  # noqa: E501
    ledger = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    ctx.check(ledger.is_file(), "保溫帳沒有寫出（seed 指令沒跑）")
    row = json.loads(ledger.read_text(encoding="utf-8"))
    ctx.check(row["pings"] == row["n_star"] > 0, f"保溫帳不是 pings＝n*：{row}")
    from .sessionctl_handoff import blocking_texts  # noqa: PLC0415
    pre = [t for t in blocking_texts(tr, "Stop") if "封存" in t and "保溫" in t]
    ctx.check(len(pre) >= 1, f"Stop 沒有預封存推回；Stop 推回={[t[:80] for t in blocking_texts(tr, 'Stop')]}")  # noqa: E501
    seal(ctx, sb)
    _py(sb, env, f"from lib.sessionctl import switchexec; switchexec.write_due('{sb.sid}', 'stop')")
    r = subprocess.run([sys.executable, str(sb.root / "tools" / "sessionctl.py"), "keepwarm", "--sid", sb.sid,  # noqa: E501,S603
                        "--projects-dir", str(tp.parent), "--min", "1", "--poll-sec", "5"],
                       cwd=str(sb.root), env=sb.env({**env, "AUTOSDD_KEEPWARM_OFF": ""}), capture_output=True, text=True,  # noqa: E501
                       encoding="utf-8", errors="replace", timeout=120, creationflags=_NOWIN)
    last = [ln for ln in r.stdout.splitlines() if ln.startswith("KEEPWARM_VERDICT=")]
    ctx.check(r.returncode == 0 and bool(last) and "skip" in last[-1] and "switch_due" in r.stdout,
              f"keepwarm rc={r.returncode} 末行={last[-1:]!r} out={r.stdout[-200:]!r}")
    ctx.evidence(f"RV-AS12 {sb.sid[:8]} 帳 {row['pings']}/{row['n_star']} 預封存推回；封存後 {last[-1]}")  # noqa: E501


@case("RV-AS14", "autoswitch", refs=("E2E-AS-14",))
def rv_as14(ctx: CaseContext) -> None:
    """雙駕駛防護：spawn 成功紀錄＋存活 pid（替身長命行程，命令列含沙盒 sid）⇒ 真 UserPromptSubmit hook 對舊 sid 的提示
    擋下並說明「本視窗已交棒」、原文逐字落檔；舊 sid 逐字稿之後沒有任何新記錄（無非唯讀工具呼叫，M-SW4＝0）。"""  # noqa: E501
    sb = ctx.sandbox()
    pkg = seal_session(ctx, sb)
    env = sc_env(sb)
    stand = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", sb.sid],  # noqa: S603
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # noqa: E501
                             creationflags=_NOWIN)
    sb.procs.append(stand)
    row = {"event": "session_switch_spawned", "at": datetime.now().astimezone().isoformat(), "pid": stand.pid,  # noqa: E501
           "sid": sb.sid, "handoff": str(pkg), "ok": True}
    with (sb.root / "traces" / "autosdd_session_switch.jsonl").open("a", encoding="utf-8", newline="\n") as f:  # noqa: E501
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    tr = Transcript.for_sid(sb.sid)
    n_rec = len(tr.recs)
    text = "RV_AS14_ORIGINAL 交棒後又打的一句"
    rc, out, err = run_hook(sb, env, payload_for(sb, tr, "UserPromptSubmit", prompt=text))
    reason = (json.loads(out).get("reason", "") if out.strip().startswith("{") else "")
    ctx.check(rc == 0 and "本視窗已交棒" in reason, f"沒有擋下告知：rc={rc} out={out[:240]!r} err={err[:120]!r}")  # noqa: E501
    bodies = [p.read_text(encoding="utf-8").split("<!-- forward-body -->\n", 1)[-1] for p in pkg.parent.glob(f"{pkg.stem}.forward-*.md")]  # noqa: E501
    ctx.check(text in bodies, "原文沒有逐字落檔")
    ctx.check(len(Transcript.for_sid(sb.sid).recs) == n_rec and not tool_uses(Transcript.for_sid(sb.sid), "PowerShell")[1:], "舊 sid 在交棒後出現了新記錄")  # noqa: E501
    ctx.evidence(f"RV-AS14 {sb.sid[:8]} 已交棒告知＋原文落檔；舊 sid 逐字稿無新記錄（M-SW4＝0）")


@case("RV-AS15", "autoswitch", refs=("E2E-AS-15", "V-AS1"))
def rv_as15(ctx: CaseContext) -> None:
    """【human】備援（TCS E2E-AS-15 ②）：新 headless `claude -p` session 依 spawn 起步提示，前三個動作依序＝
    `handoff --verify` → 讀交接包 → `handoff --ack`。通過後仍以 EnvMissing 收尾：真互動開窗與舊視窗顯示已交棒
    （V-AS1）須掌舵者目視——備援通過不等於原案通過。一鍵目視法見報告〈human 案〉。"""  # noqa: E501
    sb = ctx.sandbox()
    pkg = seal_session(ctx, sb)
    py = sys.executable
    prompt = (f"按交接包繼續：讀 {pkg}。第一個動作：先用 PowerShell 執行 & '{py}' tools/sessionctl.py handoff --verify {pkg} ，"  # noqa: E501
              f"再用 Read 讀完交接包全文，最後用 PowerShell 執行 & '{py}' tools/sessionctl.py handoff --ack {pkg} 。完成後只回 DONE。")  # noqa: E501
    s2 = new_session(sb)
    r = ctx.run_claude(s2, prompt, extra_args=BYPASS, env_extra=sc_env(sb, **QUIET), timeout_s=240)
    ctx.check(r.rc == 0 and not r.timed_out, f"新 session rc={r.rc} {r.stderr[:160]}")
    tr = Transcript.for_sid(s2.sid)
    steps = []
    for rec in tr.recs:
        msg = rec.data.get("message")
        if rec.data.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):  # noqa: E501
            for b in msg["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    inp = json.dumps(b.get("input") or {}, ensure_ascii=False)
                    steps.append("verify" if "--verify" in inp else "ack" if "--ack" in inp else
                                 "read" if b.get("name") == "Read" and pkg.name in inp else "other")
    seq = [s for s in steps if s != "other"]
    ctx.check(seq[:3] == ["verify", "read", "ack"], f"前三個動作順序不對：{seq}")
    ctx.check(pkg.with_suffix(".ack").is_file(), "沒有 .ack")
    ctx.evidence(f"RV-AS15 備援 {s2.sid[:8]} verify→read→ack 依序")
    raise EnvMissing("HUMAN V-AS1：備援（headless 新 session 前三動作）已過；真互動開窗與舊視窗已交棒顯示須掌舵者目視（見報告〈human 案〉）")  # noqa: E501


@case("RV-AS17", "autoswitch", refs=("E2E-AS-17",))
def rv_as17(ctx: CaseContext) -> None:
    """【human】備援（TCS E2E-AS-17 ①）：`switchfacts.boundary_mode_of` 對 linux／darwin 一律 notify（off 維持 off，
    win32 維持 auto）。通過後仍以 EnvMissing 收尾：Mac 實機目視 notify 出聲（V-AS1b）未做前計未結。"""  # noqa: E501
    code = ("from lib.sessionctl import switchfacts as f; "
            "print(f.boundary_mode_of({}, 'linux'), f.boundary_mode_of({}, 'darwin'), "
            "f.boundary_mode_of({'AUTOSDD_SWITCH_BOUNDARY_MODE': 'off'}, 'linux'), f.boundary_mode_of({}, 'win32'))")  # noqa: E501
    r = subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = [r'{REPO / 'tools' / 'lib'}', r'{REPO / 'tools'}']; " + code],  # noqa: E501,S603
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=_NOWIN)  # noqa: E501
    ctx.check(r.returncode == 0 and r.stdout.split() == ["notify", "notify", "off", "auto"], f"boundary_mode_of：rc={r.returncode} {r.stdout!r} {r.stderr[-160:]!r}")  # noqa: E501
    ctx.evidence("RV-AS17 備援 boundary_mode_of：linux／darwin＝notify、off 不變、win32＝auto")
    raise EnvMissing("HUMAN V-AS1b：備援（platform 判準）已過；macOS 實機目視 notify 出聲須掌舵者在 Mac 上跑（見報告〈human 案〉）")  # noqa: E501


_ = (BYPASS, Path, package_for)
