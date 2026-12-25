# ruff: noqa: E501
"""quotawall 保溫面：RV-QW06（chain 叫醒序列）、RV-QW07（四種情形不得 cap／退 single）、RV-QW08（行程凍結跨過目標）。

載具：沙盒＋T5 端點替身＋真 `sessionctl keepwarm` 行程；QW06 另用真 `claude -p --model haiku` 製造錨點。
🔴 與 TCS §4 原文的對齊（r10／QVD §3.6 之後原文參數不可達）：
判決 WAIT_RESET（reset 距今 ≤ 等待上限，下限 15 分）只單跳、不付費 ping；chain 只在 reset 距今 > 等待上限時成立，
所以本檔一律以 `AUTOSDD_KEEPWARM_MINUTES=15`（只准下修的合法值）把等待上限壓到 15 分，reset 取 16～20 分。
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from ..sandbox import REPO, projects_dir, slug_of
from . import CaseContext, case
from .autoswitch_hand import quotawall_schema  # 套件邊界：經存量檔間接取用
from .prd_px_lib import ev, t5, t5_sandbox_env
from .quotawall_keepwarm import CTX_TOKENS, _Clock, _Kw, _last_verdict, _ledger
from .quotawall_park_lib import resume, suspend, wait_plan
from .quotawall_plan import LOW_MIN_CTX
from .sessionctl_park import read_marker, trace_lines, write_park_grade_quota
from .sideeffect_lib import arm_park, calls, iso_at, new_box, now, synth_transcript

SKEW_S = 120.0
WAIT_LIMIT_MIN = 15  # AUTOSDD_KEEPWARM_MINUTES 的下限
WAIT_ENV = {"AUTOSDD_KEEPWARM_MINUTES": str(WAIT_LIMIT_MIN)}


def _main_record(sb, tr, text: str = "ok", ctx_tokens: int = CTX_TOKENS) -> None:
    """主控回合：補一筆主鏈 assistant 記錄（時戳＝現在），錨點後移。只動沙盒自己的逐字稿。"""
    use = {"input_tokens": 1, "cache_read_input_tokens": ctx_tokens - 1, "cache_creation_input_tokens": 0, "output_tokens": 5}
    rec = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(), "isSidechain": False, "sessionId": sb.sid,
           "message": {"id": f"msg_rv_{int(time.time() * 1000)}", "role": "assistant", "model": "claude-haiku-4-5",
                       "content": [{"type": "text", "text": text}], "usage": use}}
    with open(tr, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec) + "\n")


def _anchor_of(tr) -> float:
    """逐字稿最後一筆帶 usage 的主鏈 assistant 記錄時刻（與產品 `keepwarm.anchor` 同判準；案例獨立重算）。"""
    last = 0.0
    for line in tr.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        msg = rec.get("message")
        if rec.get("type") == "assistant" and not rec.get("isSidechain") and isinstance(msg, dict) \
                and msg.get("usage") and msg.get("model") != "<synthetic>":
            last = datetime.fromisoformat(str(rec["timestamp"]).replace("Z", "+00:00")).timestamp()
    return last


def _window_clock(clock: _Clock, pct: float, reset_abs: float) -> None:
    """替身：零點後 `reset_abs` 秒前是讀數 `pct`／固定 reset，之後翻成新窗（10％、reset＋5 小時）。"""
    clock.fn = lambda t: {"five_hour": (pct, clock.reset_in(reset_abs))} if t < reset_abs else {"five_hour": (10.0, clock.reset_in(reset_abs + 5 * 3600))}


# ═════════════════════════════════════════════════════════ E2E-QW-06
@case("RV-QW06", "quotawall", refs=("E2E-QW-06", "REQ-QW-22", "REQ-QW-23", "REQ-QW-27"), long=True)
def rv_qw06(ctx: CaseContext) -> None:
    """E2E-QW-06：真 `claude -p` 沙盒 session（讀大檔撐上下文）＋真 keepwarm 迴圈（`--min 3 --idle-min 4`），
    每次 `ping` 後以真 `claude -p -r <sid>` 製造新錨點再重掛，直到 `resume`。首行 chain、chain 臂每段 ≤ max(--min, --idle-min) 分、
    ping 次數＝chain 臂數、k 以各臂實際錨點重算、末次 ≥ reset＋2 分、resume 後那次 `-r` 首筆 cache_read ≥ 0.9× 上下文。
    對齊（原文 reset＝now＋9、讀數 85 在 r10 後恆為 WAIT_RESET 單跳）：reset＝now＋20 分、讀數 96、等待上限 15 分；
    重掛時距 reset ≤ 15 分的那一臂依 QVD §3.6 是單跳（到 reset＋2 分），該段上限＝等待上限＋2 分。"""
    started = time.monotonic()
    sb = ctx.sandbox(probe_hooks=False)
    sb.write_file("big.txt", "".join(f"line {i:05d} quota wall keepwarm cache anchor filler text block alpha beta gamma delta\n" for i in range(1100)))
    seed = ctx.run_claude(sb, "Use the Read tool to read big.txt completely, then reply with exactly: ok")
    ctx.check(seed.rc == 0 and not seed.timed_out, f"沙盒 claude -p rc={seed.rc} {seed.stderr[:200]}")
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    ctx.check(any('"name": "Read"' in json.dumps(r.data) for r in ctx.transcript(sb).recs), "逐字稿沒有 Read tool_use（模型沒照做）⇒ 本輪不判 PASS")
    clock = _Clock()
    reset_abs = 20 * 60.0
    _window_clock(clock, 96.0, reset_abs)
    target_epoch = clock.zero + reset_abs + SKEW_S
    bad, arms, t_kw, idle = [], [], 3, 4
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX, **WAIT_ENV)
        for n in range(8):
            anchor, start = _anchor_of(tr), clock.since()
            d_min = (reset_abs - start) / 60.0
            kw = _Kw(sb, env, tr.parent, clock, "--min", str(t_kw), "--idle-min", str(idle))
            plan = wait_plan(kw)
            ctx.check(plan is not None, f"第 {n + 1} 臂沒有 KEEPWARM_PLAN 首行：{kw.text()[-400:]!r}")
            chain_expected = d_min > WAIT_LIMIT_MIN + 0.2
            k_expected = max(0, math.ceil(((target_epoch - anchor) / 60.0 - idle) / t_kw)) if chain_expected else 0
            want = ("chain", "reset") if chain_expected else ("single", "ruling_wait_reset")
            ctx.check((plan["mode"], plan["source"]) == want, f"第 {n + 1} 臂（D={d_min:.1f} 分）期望 mode/source={want}、實得 {plan}")
            ctx.check(plan["mode"] != "chain" or plan["k"] == k_expected, f"第 {n + 1} 臂 k 期望 {k_expected}（公式以實際錨點重算）、實得 {plan['k']}")
            ctx.check(plan[quotawall_schema.HOLDER_WAKE_AT] is not None and abs(plan[quotawall_schema.HOLDER_WAKE_AT] - target_epoch) < 45, f"第 {n + 1} 臂 wake_at 期望≈reset＋2 分、實得 {plan}")
            bound = (WAIT_LIMIT_MIN * 60 + SKEW_S if plan["mode"] == "single" else max(t_kw, idle) * 60) + 1
            done = kw.wait_end(start + bound + 75)
            end = clock.since()
            kw.kill()
            out = kw.text()
            verdict = _last_verdict(out)
            seg = clock.zero + end - anchor
            arms.append((n + 1, round(start), round(end), plan["mode"], plan["k"], round(seg), verdict))
            ctx.evidence(f"arm{n + 1} D={d_min:.1f} plan={plan} 結束={end:.0f}s 距錨 {seg:.0f}s {verdict!r} 輸出尾={out[-200:]!r}")
            ctx.check(done, f"第 {n + 1} 臂超過上限 {bound:.0f} 秒未結束")
            if plan["mode"] == "chain" and seg > max(t_kw, idle) * 60 + 45:
                bad.append(f"第 {n + 1} 臂距錨 {seg:.0f} 秒 > {max(t_kw, idle) * 60} 秒（容啟動／輪詢 45 秒）")
            if not verdict.startswith("KEEPWARM_VERDICT=ping"):
                break
            r = ctx.run_claude(sb, "Reply with exactly: ok")
            ctx.check(r.rc == 0, f"ping 後 -r rc={r.rc} {r.stderr[:200]}")
    pings = [a for a in arms if a[6].startswith("KEEPWARM_VERDICT=ping")]
    chain_arms = [a for a in arms if a[3] == "chain"]
    if arms[-1][6] != "KEEPWARM_VERDICT=resume":
        bad.append(f"末臂期望 resume、實得 {arms[-1][6]!r}")
    if arms[-1][2] < reset_abs + SKEW_S - 5:
        bad.append(f"末次結束 {arms[-1][2]} 秒 < reset＋2 分（{reset_abs + SKEW_S:.0f}）")
    if len(pings) != len(chain_arms) or not pings:
        bad.append(f"ping 次數期望＝chain 臂數（≥1）：pings={len(pings)} chain 臂={len(chain_arms)}")
    before = len(ctx.transcript(sb).recs)
    last = ctx.run_claude(sb, "Reply with exactly: ok")
    ctx.check(last.rc == 0, f"resume 後 -r rc={last.rc}")
    usage = next((r.data["message"]["usage"] for r in ctx.transcript(sb).recs[before:]
                  if r.data.get("type") == "assistant" and isinstance(r.data.get("message"), dict) and r.data["message"].get("usage")), None)
    ctx.check(usage is not None, "resume 後 -r 沒有帶 usage 的 assistant 記錄")
    held = usage["input_tokens"] + usage.get("cache_read_input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
    ratio = usage.get("cache_read_input_tokens", 0) / max(held, 1)
    ctx.evidence(f"resume 後首筆 usage={usage} cache_read 占比={ratio:.3f}；arms={arms}")
    if ratio < 0.9:
        bad.append(f"resume 後 cache_read／上下文＝{ratio:.3f} < 0.9（快取已過期）")
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-06 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw06_sequence", f"arms={arms}；cache_read 占比 {ratio:.3f}")


rv_qw06.MIN_WALL_SECONDS = rv_qw06.DESIGNED_WAIT_SECONDS = 1320  # 末臂目標＝reset 20 分＋2 分


# ═════════════════════════════════════════════════════════ E2E-QW-07
def _ledger_full(sb, env, tr) -> int:
    """用產品寫帳函式把保溫帳預寫成 pings＝n*（human／work 標記＝當前）；回 n*。"""
    code = ("from lib.sessionctl import keepwarm, keepwarm_ledger\n"
            f"tr={str(tr)!r}; n=keepwarm.n_star({CTX_TOKENS}, keepwarm.model_of(tr))\n"
            f"assert keepwarm_ledger.record_ping({sb.sid!r}, n, {CTX_TOKENS}, n, keepwarm_ledger.human_mark(tr), work=keepwarm_ledger.work_mark(tr))\nprint(n)\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(REPO / "tools"), env=env, capture_output=True, text=True,  # noqa: S603
                       encoding="utf-8", timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise AssertionError(f"預寫保溫帳失敗：{r.stderr[-400:]}")
    return int(r.stdout.strip().splitlines()[-1])


@case("RV-QW07", "quotawall", refs=("E2E-QW-07", "REQ-QW-20", "REQ-QW-21", "REQ-QW-22", "REQ-QW-65", "REQ-QW-61"),
      long=True, sched=True, sched_scope="section")
def rv_qw07(ctx: CaseContext) -> None:
    """E2E-QW-07 四變體並行（各自沙盒、各自 T5 替身）：(a) R＝1 付不起 ⇒ single 到 reset＋s；(b) 上下文 < MIN_CTX ⇒ single；
    (c) 保溫帳預寫 pings＝n* ⇒ 仍 chain（S-24：歷史不計）、全程無 cap、末跳 resume；(d) 真 `park --at now+6` 後掛 keepwarm ⇒
    single、`wake_at`＝primary_wake_at、`target_source=park`，park job 到點（+10 分）skip、假 claude 0 次。
    對齊：等待上限壓到 15 分、(a)～(c) reset＝now＋16 分、`--min 4 --idle-min 5`（否則 idle 50 使 k＝0、single 恆真＝假綠）。"""
    started = time.monotonic()
    bad: list[str] = []
    reset_abs = 16 * 60.0
    run_args = ("--min", "4", "--idle-min", "5")
    stubs, kws = [], {}
    boxes: dict[str, tuple] = {}
    try:
        # (d) park 變體先建（工具副本＋park 要花一分多鐘）：(a)～(c) 的時鐘在它之後才起算，reset 距今才真的 > 等待上限
        dsb, dexe = new_box(ctx, mode="resume_ok", sleep=5)
        with ctx.sched_section():
            armed = arm_park(ctx, dsb, dexe, at=now() + timedelta(minutes=6), ctx_tokens=CTX_TOKENS, age_s=3, grant_minutes=40, why="rv qw07 weekly single hop")
        for tag, pct, min_ctx in (("a", 99.0, "1000"), ("b", 96.0, "1000000"), ("c", 96.0, "1000")):
            sb = ctx.sandbox(probe_hooks=False)
            tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=5)
            clock = _Clock()
            _window_clock(clock, pct, reset_abs)
            stub_cm = t5(sb, clock.responder())
            stub = stub_cm.__enter__()
            stubs.append(stub_cm)
            env = t5_sandbox_env(sb, stub, AUTOSDD_KEEPWARM_MIN_CTX_TOKENS=min_ctx, **WAIT_ENV)
            boxes[tag] = (sb, tr, clock, env)
        csb, ctr, cclock, cenv = boxes["c"]
        star = _ledger_full(csb, cenv, ctr)
        k_c = max(0, math.ceil(((cclock.zero + reset_abs + SKEW_S - _anchor_of(ctr)) / 60.0 - 5) / 4))
        ctx.check(star >= k_c > 0, f"(c) 前提 n*≥首段 k 不成立（n*={star}、k={k_c}）")

        d_wake = datetime.fromisoformat(armed.marker[quotawall_schema.MK_PRIMARY_WAKE_AT]).timestamp()
        dclock = _Clock()
        dclock.fn = lambda _t: {"five_hour": (97.0, dclock.reset_in(d_wake - dclock.zero))}
        dstub_cm = t5(dsb, dclock.responder())
        dstub = dstub_cm.__enter__()
        stubs.append(dstub_cm)
        denv = t5_sandbox_env(dsb, dstub, **LOW_MIN_CTX, **WAIT_ENV)
        write_park_grade_quota(dsb)
        dtr = armed.projdir / f"{dsb.sid}.jsonl"
        kws["d"] = _Kw(dsb, denv, dtr.parent, dclock, "--min", "4")
        for tag in ("a", "b", "c"):
            sb, tr, clock, env = boxes[tag]
            kws[tag] = _Kw(sb, env, tr.parent, clock, *run_args)
        plans = {t: wait_plan(kw) for t, kw in kws.items()}
        ctx.evidence(f"plans={plans} n*(c)={star} k(c)={k_c} primary_wake_at(d)={armed.marker[quotawall_schema.MK_PRIMARY_WAKE_AT]}")
        for tag in ("a", "b"):
            p, clock = plans[tag], boxes[tag][2]
            ctx.check(p is not None and p["mode"] == "single" and abs(p[quotawall_schema.HOLDER_WAKE_AT] - (clock.zero + reset_abs + SKEW_S)) < 45,
                      f"({tag}) 期望 single、wake_at≈reset＋2 分、實得 {p}")
        ctx.check(plans["c"] is not None and plans["c"]["mode"] == "chain" and plans["c"]["k"] == k_c, f"(c) 期望 chain k={k_c}、實得 {plans['c']}")
        ctx.check(plans["d"] is not None and plans["d"]["mode"] == "single" and plans["d"]["source"] == "park"
                  and abs(plans["d"][quotawall_schema.HOLDER_WAKE_AT] - d_wake) < 2, f"(d) 期望 single／park／wake_at＝primary_wake_at、實得 {plans['d']}")

        # (d) 主控在 park 目標時刻被叫醒後就要寫出記錄：park job 在目標＋10 分到點，比 (c) 的末跳早，不能等 (c) 跑完才寫
        def d_turn() -> None:
            kws["d"].wait_end(d_wake - dclock.zero + 180)
            _main_record(dsb, dtr, "rv main resumed")

        d_thread = threading.Thread(target=d_turn, daemon=True)
        d_thread.start()
        c_verdicts = []
        for _n in range(4):
            kw = kws["c"]
            kw.wait_end(cclock.since() + reset_abs + SKEW_S)
            v = _last_verdict(kw.text())
            c_verdicts.append(v)
            if not v.startswith("KEEPWARM_VERDICT=ping"):
                break
            _main_record(csb, ctr)
            kws["c"] = _Kw(csb, cenv, ctr.parent, cclock, *run_args)
        for tag in ("a", "b", "d"):
            kws[tag].wait_end(kws[tag].clock.since() + 240)
        for tag in ("a", "b"):
            out = kws[tag].text()
            if _last_verdict(out) != "KEEPWARM_VERDICT=resume" or "VERDICT=ping" in out:
                bad.append(f"({tag}) 期望 resume 且付費 ping 0、實得 {out[-300:]!r}")
        if c_verdicts[-1] != "KEEPWARM_VERDICT=resume" or any("cap" in v for v in c_verdicts) or not any("ping" in v for v in c_verdicts):
            bad.append(f"(c) 期望 ping 後末跳 resume、全程無 cap、實得 {c_verdicts}")
        ctx.evidence(f"(c) verdicts={c_verdicts} ledger={_ledger(csb)}")
        dout = kws["d"].text()
        if _last_verdict(dout) != "KEEPWARM_VERDICT=resume" or "VERDICT=ping" in dout:
            bad.append(f"(d) keepwarm 期望 resume、付費 ping 0、實得 {dout[-300:]!r}")
        d_thread.join(timeout=60)

        def d_events(name: str) -> list[dict]:
            return [e for e in trace_lines(dsb.home / "traces", "autosdd_session_switch.jsonl", dsb.sid) if e.get("event") == name]

        while now() < armed.fire_at + timedelta(seconds=60) and not d_events("park_job_start"):
            time.sleep(5)
        _main_record(dsb, dtr, "rv main still working")
        deadline = time.time() + 300
        while time.time() < deadline and not d_events("handoff_spawn_skipped"):
            time.sleep(5)
        skipped = d_events("handoff_spawn_skipped")
        mk = read_marker(dsb.sid, dsb.home / "traces")
        ctx.evidence(f"(d) job skip={skipped} marker.status={mk and mk.get('status')} fake_claude={len(calls(dsb))} fire_at={iso_at(armed.fire_at)}")
        if not skipped or skipped[-1].get("reason") not in ("primary_woke", "live_driver", "resumed"):
            bad.append(f"(d) park job 期望到點 skip（primary_woke／live_driver／resumed）、實得 {skipped}")
        if calls(dsb):
            bad.append(f"(d) 假 claude 不得被呼叫、實得 {len(calls(dsb))} 次")
    finally:
        for kw in kws.values():
            kw.kill()
        for cm in stubs:
            cm.__exit__(None, None, None)
    ctx.check(not bad, f"{len(bad)} 項與 E2E-QW-07 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw07_variants", "(a)(b) single→resume、(c) chain→ping→resume 無 cap、(d) single/park、job skip、假 claude 0")


rv_qw07.MIN_WALL_SECONDS = rv_qw07.DESIGNED_WAIT_SECONDS = 1080  # (a)～(c) 目標＝reset 16 分＋2 分


# ═════════════════════════════════════════════════════════ E2E-QW-08
@case("RV-QW08", "quotawall", refs=("E2E-QW-08", "REQ-QW-25"), long=True)
def rv_qw08(ctx: CaseContext) -> None:
    """E2E-QW-08：真 keepwarm（single，目標＝現在＋4 分；預設輪詢 60 秒）；目標前 150 秒以 `NtSuspendProcess` 凍結本案例自己的
    行程樹（先驗命令列含沙盒 sid；實際自目標前 150 秒起，涵蓋 TCS 窗），目標後 3 分恢復 ⇒ 恢復後 ≤65 秒結束、`resume`。整機睡眠變體（`AUTOSDD_RV_ALLOW_SUSPEND=1`）
    依主控裁示不開 ⇒ 該變體記 ENV。"""
    started = time.monotonic()
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    clock = _Clock()
    reset_abs = 2 * 60.0
    target = reset_abs + SKEW_S
    _window_clock(clock, 90.0, reset_abs)
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw = _Kw(sb, env, tr.parent, clock, "--poll-sec", "60")
        plan = wait_plan(kw)
        ctx.check(plan is not None and plan["mode"] == "single" and abs(plan[quotawall_schema.HOLDER_WAKE_AT] - (clock.zero + target)) < 45,
                  f"期望 single、wake_at≈零點＋{target:.0f} 秒、實得 {plan}")
        while clock.since() < target - 150:  # 早於 TCS「目標前 1 分」：凍結窗須跨過不只一個 60 秒輪詢，否則累計睡眠秒數當時鐘的錯法照樣 ≤65 秒結束
            time.sleep(1)
        pids = suspend(sb, kw.proc)
        frozen_at = clock.since()
        try:
            while clock.since() < target + 180:
                time.sleep(2)
            alive = kw.proc.poll() is None and not _last_verdict(kw.text())
        finally:
            resume(pids)
        resumed_at = clock.since()
        ctx.evidence(f"凍結 pid={pids} 於 {frozen_at:.0f}s、恢復於 {resumed_at:.0f}s（目標 {target:.0f}s）；凍結末刻仍無判決＝{alive}")
        ctx.check(alive, "凍結期間行程竟已結束或已印判決（凍結沒有生效）")
        done = kw.wait_end(resumed_at + 90)
        end = clock.since()
        kw.kill()
    ctx.evidence(f"結束於 {end:.0f}s（恢復後 {end - resumed_at:.0f} 秒）輸出={kw.text()[-300:]!r}")
    ctx.check(done and end - resumed_at <= 65, f"恢復後應 ≤65 秒結束、實得 done={done} 恢復後 {end - resumed_at:.0f} 秒")
    ctx.check(_last_verdict(kw.text()) == "KEEPWARM_VERDICT=resume", f"期望 resume、實得 {_last_verdict(kw.text())!r}")
    ctx.evidence("整機睡眠變體（SetSuspendState＋喚醒計時器）未開 ⇒ ENV（主控裁示）；行程凍結主案為本案判定")
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw08_frozen", f"凍結跨過目標後恢復 {end - resumed_at:.0f}s 內 resume")


rv_qw08.MIN_WALL_SECONDS = rv_qw08.DESIGNED_WAIT_SECONDS = 420  # 目標 4 分，之後再凍 3 分
