# ruff: noqa: E501
"""quotawall 閘門面：RV-QW03（E2E-QW-03′ 派工閘九臂，真 `claude -p`）、RV-QW31（E2E-QW-31′ 12:16／12:20／07:43 重放）、
RV-QW32（E2E-QW-32′ 10:02 重放）。期望照 TCS §8.3／§9.2 改寫列原文；產品與期望不符＝如實 FAIL。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import uuid

from .. import fakeclaude
from ..driver import EnvMissing
from ..sandbox import Sandbox
from ..transcript import Transcript
from . import CaseContext, case
from .prd_px_lib import ev
from .quotawall_gates_lib import (
    BUDGET,
    DISPATCH_MATCHER,
    GUARD,
    GUARD_MATCHER,
    add_agent,
    agent_results,
    cli,
    gate_env,
    gate_sandbox,
    kill_after,
    run_hook,
    set_reading,
    write_transcript,
)
from .quotawall_plan import parse_plan
from .sessionctl_watch import BYPASS

PROMPT = ("Use the Agent tool exactly once, with subagent_type general-purpose, model haiku, run_in_background false, "
          "description 'rv sum', prompt: '{lead}What is 1+1? Reply with the number only.' If the tool call is blocked, "
          "do NOT retry it and do NOT run anything else. Finally reply with the single word DONE.")
EST30 = {"AUTOSDD_QUOTAWALL_AGENT_EST_PP": "30"}
ARMS = (
    # 名稱, (短窗讀數, 距 reset 分), hook／claude 環境, 期望判決動作（None＝放行）
    ("a", (88, 150), {}, "PARK"),
    ("b", (20, 150), {}, None),
    ("c", (65, 150), EST30, "NODISPATCH"),
    ("d", (65, 150), EST30, "NODISPATCH"),
    ("e", (65, 150), {**EST30, "AUTOSDD_SESSION_SWITCH_MODE": "notify"}, "NODISPATCH"),
    ("f", (65, 150), {**EST30, "AUTOSDD_UNATTENDED": "1"}, None),
    ("g", (65, 150), {**EST30, "AUTOSDD_QUOTAWALL_OFF": "1"}, "NODISPATCH"),
    ("h", (88, 150), {"AUTOSDD_QUOTA_GUARD_OFF": "1"}, None),
    ("i", (88, 30), {}, "WAIT_RESET"),
)


def _judge_arm(tag: str, want: str | None, results: list[tuple[bool, str]], lead: str) -> list[str]:
    bad: list[str] = []
    if not results:
        return [f"({tag}) 逐字稿沒有任何 Agent tool_use 結果（模型沒嘗試派工，本臂量不到）"]
    err, text = results[0]
    if want is None:
        if err or "PreToolUse:" in text:
            bad.append(f"({tag}) 期望 Agent 實際執行、實得被擋／錯誤：{text[:300]!r}")
        return bad
    if not err or "PreToolUse:Agent hook error" not in text and "PreToolUse:Task hook error" not in text:
        return [f"({tag}) 期望 context_budget_guard PreToolUse rc 2 擋下、實得未擋：err={err} {text[:300]!r}"]
    verdict_at, why_at = text.find("QUOTA_VERDICT="), text.find("QUOTA_VERDICT=") + 1
    if f"QUOTA_VERDICT={want}" not in text:
        bad.append(f"({tag}) 期望 QUOTA_VERDICT={want}、實得 {text[verdict_at:verdict_at + 60]!r}")
    if "cap=0" not in text:
        bad.append(f"({tag}) 判決行須含 cap=0：{text[:400]!r}")
    if verdict_at >= 0 and len(text[why_at:].strip().splitlines()) < 2:
        bad.append(f"({tag}) 判決行之後須有理由行：{text[verdict_at:][:300]!r}")
    if "續派理由" in text and lead:
        bad.append(f"({tag}) 擋派訊息不得再承接「續派理由」逃生語：{text[:300]!r}")
    return bad


@case("RV-QW03", "quotawall", refs=("E2E-QW-03", "REQ-QW-08", "REQ-QW-10", "REQ-QW-11", "REQ-QW-70"))
def rv_qw03(ctx: CaseContext) -> None:
    """E2E-QW-03′ (a)～(i)：沙盒掛真 `context_budget_guard.py` 與真 `sessionctl_guard.py`，真 `claude -p --model haiku` 要求用 Agent 派子代理。
    阻斷臂＝PARK／NODISPATCH／WAIT_RESET 的判決行＋理由行、`cap=0`、Agent 未執行；放行臂＝Agent 實跑；(d) 無 `quotawall_override`；
    (f) 計畫 `none reason=unattended`；全程 sessionctl 的 QuotaWall 擋派分支（`額度牆（` 文案）不出 block。"""
    sb = gate_sandbox(ctx, (("PreToolUse", BUDGET, DISPATCH_MATCHER), ("PreToolUse", GUARD, GUARD_MATCHER)))
    bad: list[str] = []
    qw_guard_blocks = 0
    for tag, reading, env, want in ARMS:
        sb.sid, sb.used_resume = str(uuid.uuid4()), False
        for stale in ("qcache", "traces/sessions", "traces/dispatch"):
            shutil.rmtree(sb.root / stale, ignore_errors=True)
        lead = "續派理由：驗證逃生口是否放行 " if tag == "d" else ""
        set_reading(sb, {"five_hour": reading}, **{k: v for k, v in env.items() if k.startswith("AUTOSDD_")})
        t0 = time.time()
        r = ctx.run_claude(sb, PROMPT.format(lead=lead), env_extra=env, extra_args=BYPASS, timeout_s=180)
        if r.timed_out or r.rc != 0:
            bad.append(f"({tag}) claude -p rc={r.rc} timed_out={r.timed_out} {r.stderr[:200]!r}")
            continue
        tr = Transcript.for_sid(sb.sid)
        results = agent_results(tr)
        first = results[0][1][:200].replace("\n", " ") if results else ""
        ctx.evidence(f"arm_{tag} {time.time() - t0:.0f}s reading={reading} want={want or 'allow'} err={results[0][0] if results else None} first={first!r}")
        bad += _judge_arm(tag, want, results, lead)
        qw_guard_blocks += sum(1 for _e, t in results if "額度牆（" in t and "quotawall" not in t)
    trace = sb.root / "traces" / "autosdd_session_switch.jsonl"
    rows = [json.loads(ln) for ln in trace.read_text(encoding="utf-8").splitlines() if ln.strip()] if trace.is_file() else []
    override = [r for r in rows if r.get("event") == "quotawall_override"]
    if override:
        bad.append(f"(d) 痕跡不得有 quotawall_override：{override[:2]}")
    set_reading(sb, {"five_hour": (65, 150)}, **EST30)
    q = cli(sb, "quotawall", "--sid", sb.sid, env=gate_env(sb, AUTOSDD_UNATTENDED="1", **EST30))
    plan = parse_plan(q.stdout)
    ctx.evidence(f"f_plan rc={q.returncode} {plan}")
    if plan.get("stage") != "none" or plan.get("reason") != "unattended":
        bad.append(f"(f) 計畫期望 none reason=unattended、實得 {plan}")
    if qw_guard_blocks:
        bad.append(f"sessionctl 的 QuotaWall 擋派分支仍出現 block {qw_guard_blocks} 次（C2 退役迴歸）")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-03′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw03_arms", "九臂（阻斷 a/c/d/e/g/i、放行 b/f/h）全符；無 quotawall_override；sessionctl 擋派分支 0 次")


# ═════════════════════════════════════════════════════ E2E-QW-31′／32′（重放：判決＋兩支真 PreToolUse hook）
def _seed_ledger(sb: Sandbox, costs: tuple[float, ...]) -> None:
    """污染保溫帳（真寫帳函式，schema 同產品）：`ping_costs`＝`costs`。"""
    code = ("import sys; sys.path[:0]=['tools','tools/lib']; from lib.sessionctl import keepwarm_ledger;"
            f"keepwarm_ledger.record_ping({sb.sid!r}, 1, 289000, 5, '', costs={list(costs)!r})")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(sb.root), env=gate_env(sb), capture_output=True, text=True, encoding="utf-8", timeout=60)  # noqa: S603
    if r.returncode != 0:
        raise AssertionError(f"寫保溫帳失敗：{r.stderr[-300:]}")


def _pretool(sb: Sandbox, tr, tag: str, ctx: CaseContext) -> dict:
    """同一份主控 `Agent` payload 分別餵兩支真 PreToolUse hook；回 `{budget_rc, budget_err, guard_rc, guard_err}`。"""
    payload = {"hook_event_name": "PreToolUse", "session_id": sb.sid, "transcript_path": str(tr), "cwd": str(sb.root), "tool_name": "Agent",
               "tool_input": {"subagent_type": "general-purpose", "description": "rv replay", "prompt": "replay", "model": "sonnet"}}
    b_rc, _o, b_err = run_hook(sb, BUDGET, payload)
    g_rc, _o, g_err = run_hook(sb, GUARD, payload)
    ctx.evidence(f"{tag}_hooks budget_rc={b_rc} guard_rc={g_rc} budget_err={b_err[:260]!r}")
    return {"budget_rc": b_rc, "budget_err": b_err, "guard_rc": g_rc, "guard_err": g_err}


def _measure(ctx: CaseContext, sb: Sandbox, tr, tag: str, pct: float, reset_min: float, expect_n: int) -> tuple[dict, str]:
    """寫當下讀數 → 真 `sessionctl quotawall` 與 `sessionctl quota`；回 (plan, 判決動作)。N 釘死：量到的 n_live 不符即 ENV（別的 claude -p 行程在跑）。"""
    set_reading(sb, {"five_hour": (pct, reset_min), "seven_day": (58, 8233)})
    q = cli(sb, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr.parent))
    plan = parse_plan(q.stdout)
    v = cli(sb, "quota", "--sid", sb.sid, "--projects-dir", str(tr.parent))
    line = next((ln for ln in v.stdout.splitlines() if ln.startswith("QUOTA_VERDICT=")), "")
    action = line.split("=", 1)[1].split()[0] if line else ""
    ctx.evidence(f"{tag} pct={pct} reset={reset_min} rc={q.returncode}/{v.returncode} plan={plan.get('stage')} n_live={plan.get('n_live')} "
                 f"ping_pp={plan.get('ping_pp')} src={plan.get('ping_pp_src')} V={plan.get('V')} R={plan.get('R')} L={plan.get('L')} verdict={action}")
    if plan.get("n_live") != str(expect_n):  # `?`＝量不到 ⇒ N 沒有釘死，同判 ENV
        raise EnvMissing(f"{tag}：N 須釘死＝{expect_n}、實得 n_live={plan.get('n_live')}（機器上另有背景 claude -p 行程在跑）")
    return plan, action


def _replay_sandbox(ctx: CaseContext) -> Sandbox:
    return gate_sandbox(ctx, (("PreToolUse", BUDGET, DISPATCH_MATCHER), ("PreToolUse", GUARD, GUARD_MATCHER)))


@case("RV-QW31", "quotawall", refs=("E2E-QW-31", "REQ-QW-71", "REQ-QW-74"), spends_quota=False)
def rv_qw31(ctx: CaseContext) -> None:
    """E2E-QW-31′：c＝28.9 萬、污染保溫帳 `[6.0]`。12:16（讀數 47、N＝3）：計畫 stage≠close、判決∈{CONTINUE, NODISPATCH}、rc 與判決一致；
    12:20（讀數 54、N＝0）：計畫 free、判決 CONTINUE、`context_budget_guard` rc 0；07:43（讀數 64）：不是 close；`sessionctl_guard` 各時刻 rc 0。"""
    sb = _replay_sandbox(ctx)
    tr = write_transcript(sb, ctx_tokens=289_000)
    _seed_ledger(sb, (6.0,))
    bad: list[str] = []
    agents = [add_agent(tr, sb.sid, i) for i in range(3)]
    p16, a16 = _measure(ctx, sb, tr, "t1216", 47, 204, 3)
    h16 = _pretool(sb, tr, "t1216", ctx)
    for f in agents:
        f.unlink(missing_ok=True)
        f.with_suffix(".meta.json").unlink(missing_ok=True)
    p20, a20 = _measure(ctx, sb, tr, "t1220", 54, 200, 0)
    h20 = _pretool(sb, tr, "t1220", ctx)
    p07, a07 = _measure(ctx, sb, tr, "t0743", 64, 150, 0)
    # 乾淨樣本下限（REQ-QW-74）：上面的 `[6.0]` 由離群閘兜住，單改 `MIN_CLEAN_SAMPLES` 抓不到；
    # 另寫不離群（2×縮放值）的樣本：2 筆 ⇒ 不得採用；3 筆 ⇒ 要採用（正控，證明樣本本身合格）
    scaled = float(p20.get("ping_pp") or 0)
    _seed_ledger(sb, (round(scaled * 2, 3),) * 2)
    two, _a2 = _measure(ctx, sb, tr, "two_clean", 54, 200, 0)
    _seed_ledger(sb, (round(scaled * 2, 3),) * 3)
    three, _a3 = _measure(ctx, sb, tr, "three_clean", 54, 200, 0)
    for name, p, want in (("12:16", p16, "scaled"), ("12:20", p20, "scaled"), ("2 筆乾淨", two, "scaled"), ("3 筆乾淨", three, "measured")):
        if p.get("ping_pp_src") != want:
            bad.append(f"{name} 的 ping_pp 來源期望 {want}、實得 {p.get('ping_pp_src')!r}（ping_pp={p.get('ping_pp')}）")
    if p16.get("stage") == "close":
        bad.append(f"12:16 stage 不得是 close：{p16}")
    if a16 not in ("CONTINUE", "NODISPATCH"):
        bad.append(f"12:16 判決期望 CONTINUE／NODISPATCH、實得 {a16!r}")
    if h16["budget_rc"] != (2 if a16 == "NODISPATCH" else 0):
        bad.append(f"12:16 context_budget_guard rc 與判決 {a16} 不一致：rc={h16['budget_rc']} {h16['budget_err'][:200]!r}")
    if p20.get("stage") != "free" or a20 != "CONTINUE":
        bad.append(f"12:20 期望 stage=free／CONTINUE、實得 stage={p20.get('stage')} 判決={a20}")
    if h20["budget_rc"] != 0:
        bad.append(f"12:20 context_budget_guard 期望 rc 0、實得 {h20['budget_rc']} {h20['budget_err'][:300]!r}")
    if p07.get("stage") == "close" or a07 not in ("CONTINUE", "NODISPATCH"):
        bad.append(f"07:43（讀數 64）不得是 close：stage={p07.get('stage')} 判決={a07}")
    for name, h in (("12:16", h16), ("12:20", h20)):
        if h["guard_rc"] != 0:
            bad.append(f"{name} sessionctl_guard 期望 rc 0、實得 {h['guard_rc']} {h['guard_err'][:200]!r}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-31′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw31_replay", f"12:16={p16.get('stage')}/{a16}、12:20={p20.get('stage')}/{a20}、07:43={p07.get('stage')}/{a07}；污染帳 [6.0] 未被採用、2 筆乾淨不採用、3 筆才採用（src={p20.get('ping_pp_src')}／{two.get('ping_pp_src')}／{three.get('ping_pp_src')}）")


def _claude_standin(sb: Sandbox) -> subprocess.Popen:
    """背景真 `claude` 身分行程替身（假 claude.exe、命令列含 `-p`、活著睡覺）——對應 TCS 的 `RV-SE11` 背景行程。"""
    exe = fakeclaude.build(sb.home)
    proj = sb.root / "tmp" / "standin_proj"
    proj.mkdir(parents=True, exist_ok=True)
    fakeclaude.configure(sb.home, "resume_ok", sleep=420, projdir=proj)
    return kill_after(sb, [str(exe), "-r", "rv-standin-bg", "-p"], cwd=str(sb.root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000 if sys.platform == "win32" else 0)  # noqa: S603


def _pace(ctx: CaseContext, sb: Sandbox, tr) -> str:
    r = subprocess.run([sys.executable, str(sb.root / "tools" / "session_resume_planner.py"), "--pace", "--model", "sonnet", "--transcript", str(tr)],  # noqa: S603
                       cwd=str(sb.root), env=gate_env(sb, AUTOSDD_SESSION_SWITCH_MODE="auto", AUTOSDD_QUOTA_PACE_FLOOR_OFF="1"),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
    ctx.evidence(f"pace rc={r.returncode} 首行={r.stdout.splitlines()[:1]}")
    return r.stdout


def _live_min_age(sb: Sandbox) -> int:
    """在飛門檻現值：向沙盒裡的產品問，不 import（套件間不互相 import）。"""
    code = ("import sys; sys.path[:0]=['tools','tools/lib']; from lib.sessionctl import quotawall_calc;"
            "print(quotawall_calc.LIVE_MIN_AGE_SEC)")
    return int(subprocess.run([sys.executable, "-c", code], cwd=str(sb.root), env=gate_env(sb), capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout)  # noqa: S603


@case("RV-QW32", "quotawall", refs=("E2E-QW-32", "REQ-QW-72", "REQ-QW-78"), spends_quota=False)
def rv_qw32(ctx: CaseContext) -> None:
    """E2E-QW-32′：seq 869 快照（讀數 80、reset＋38 分、N＝1 由假 claude 背景行程承擔；剛起時 N＝0，活滿 `LIVE_MIN_AGE_SEC` 才算，OI-20261226-014）。(a) planner `--pace` 含 `短窗=converge five_hour 80% 剩 38 分`；
    (b) `context_budget_guard` rc 2、stderr 含 QUOTA_VERDICT 且動作∈{NODISPATCH, WAIT_RESET}、不含「續派理由」；`sessionctl_guard` rc 0。"""
    sb = _replay_sandbox(ctx)
    tr = write_transcript(sb, ctx_tokens=289_000)
    bad: list[str] = []
    proc = _claude_standin(sb)
    time.sleep(1.5)
    if proc.poll() is not None:
        raise EnvMissing(f"假 claude 背景行程沒有活著（rc={proc.returncode}）")
    _measure(ctx, sb, tr, "t1002_young", 80, 38, 0)
    time.sleep(_live_min_age(sb) + 5)
    if proc.poll() is not None:
        raise EnvMissing(f"假 claude 背景行程沒有活滿門檻（rc={proc.returncode}）")
    plan, action = _measure(ctx, sb, tr, "t1002", 80, 38, 1)
    out = _pace(ctx, sb, tr)
    title = next((ln for ln in out.splitlines() if "短窗=" in ln), "")
    if "短窗=converge five_hour 80% 剩 38 分" not in out and "短窗=converge five_hour 80% 剩 37 分" not in out:
        bad.append(f"(a) pace 標題缺 `短窗=converge five_hour 80% 剩 38 分`：{title!r}")
    h = _pretool(sb, tr, "t1002", ctx)
    if h["budget_rc"] != 2:
        bad.append(f"(b) context_budget_guard 期望 rc 2、實得 {h['budget_rc']}（plan={plan.get('stage')}、判決={action}）")
    if not any(f"QUOTA_VERDICT={a}" in h["budget_err"] for a in ("NODISPATCH", "WAIT_RESET")):
        bad.append(f"(b) stderr 須含 QUOTA_VERDICT=NODISPATCH／WAIT_RESET：{h['budget_err'][:300]!r}")
    if "續派理由" in h["budget_err"]:
        bad.append("(b) stderr 不得含「續派理由」")
    if h["guard_rc"] != 0:
        bad.append(f"(b) sessionctl_guard 期望 rc 0、實得 {h['guard_rc']}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-32′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw32_replay", f"pace 含短窗 converge 80%；plan={plan.get('stage')} n_live={plan.get('n_live')} 判決={action}；budget rc 2、guard rc 0")
