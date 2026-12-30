# ruff: noqa: E501
"""RV-QW19＝E2E-QW-19：`waste_census --switch-metrics` 的 M-K8／M-K9 對實跑痕跡與真資料。

前半：本案自己真跑三段（chain＝ping 後提前重置 resume、single＝單跳 resume、yield＝park job 讓路給活著的 keepwarm），
把三個沙盒的痕跡併成一檔餵普查，chain／single／讓路次數須與實跑相符。
後半（唯讀真資料）：M-K9 須把 4a45bc75 2026-11-20 22:42 計 failed（原因含 `image_not_allowed`）。
「宣稱已排程但未續上」的判準見 `_not_resumed_check`。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..sandbox import REPO, Sandbox, projects_dir, real_autosdd, slug_of
from . import CaseContext, case
from .prd_px_lib import ev, t5, t5_sandbox_env
from .quotawall_keepwarm import _Clock, _Kw, _last_verdict
from .quotawall_keepwarm_early import _chain_pair
from .quotawall_park_window import MainWindows
from .quotawall_plan import LOW_MIN_CTX
from .quotawall_replay_lib import INCIDENT_SID, NOWIN, incident_lines
from .sessionctl_park import PY, ctl_env, run, write_park_grade_quota
from .sideeffect_lib import arm_park, marker_of, new_box, sessionctl, synth_transcript

FIRE_UTC = "2026-11-20T14:40:00"  # 22:42 那支 job 的 reset（痕跡 park_armed.reset_at）


def _census(base: Path, trace: Path, out: Path) -> str:
    r = subprocess.run([sys.executable, str(REPO / "tools" / "probe" / "waste_census.py"), "--switch-metrics", "--since-days", "400",  # noqa: S603
                        "--base", str(base), "--trace-file", str(trace), "--out", str(out)],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, creationflags=NOWIN)
    if r.returncode != 0:
        raise AssertionError(f"waste_census rc={r.returncode} {r.stderr[-300:]}")
    return r.stdout


def _number(text: str, pattern: str) -> int:
    m = re.search(pattern, text)
    if not m:
        raise AssertionError(f"census 輸出沒有 {pattern!r}：{text[-600:]!r}")
    return int(m[1])


def _single_run(ctx: CaseContext, bad: list[str]) -> Sandbox:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=150_000, age_s=30)
    clock = _Clock()
    clock.fn = lambda t: {"five_hour": (100.0, clock.reset_in(60.0))} if t < 60 else {"five_hour": (10.0, clock.reset_in(5 * 3600))}
    with t5(sb, clock.responder()) as stub:
        kw = _Kw(sb, t5_sandbox_env(sb, stub, **LOW_MIN_CTX), tr.parent, clock)
        kw.wait_end(300)
        kw.kill()
    if "mode=single" not in kw.text() or _last_verdict(kw.text()) != "KEEPWARM_VERDICT=resume":
        bad.append(f"single 段期望 mode=single → resume：{kw.text()[-300:]!r}")
    return sb


def _yield_run(ctx: CaseContext, bad: list[str]) -> Sandbox:
    sb, exe = new_box(ctx, mode="resume_ok", sleep=1)
    with ctx.sched_section():
        armed = arm_park(ctx, sb, exe, at=datetime.now().astimezone() + timedelta(minutes=12), ctx_tokens=150_000, age_s=1000, grant_minutes=45)  # >900 秒：避開 live_driver；< T_kw：keepwarm 尚未到期
    tr = projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl"
    write_park_grade_quota(sb)
    clock = _Clock()
    clock.fn = lambda _t: {"five_hour": (97.0, clock.reset_in(2 * 3600))}
    # 原主視窗活著，到點才走得到讓路判定（R-4.5.17-3）
    with t5(sb, clock.responder()) as stub, MainWindows() as wins:
        wins.open(sb)
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw = _Kw(sb, env, tr.parent, clock)
        until = time.time() + 60
        while kw.find("KEEPWARM_PLAN") is None and kw.proc.poll() is None and time.time() < until:
            time.sleep(0.5)
        mk = marker_of(sb)
        r = run([PY, str(sb.root / "tools" / "sessionctl.py"), "park", "--fire", "--job", armed.label, "--session-id", sb.sid, "--pkg", str(armed.pkg),
                 "--fire-at", mk["fire_at"], "--claude", str(exe)], cwd=sb.root, env=ctl_env(sb), timeout=300)
        alive = kw.proc.poll() is None
        kw.kill()
    after = marker_of(sb)
    ctx.evidence(f"yield 段 fire rc={r.returncode} keepwarm 活著={alive} 重排後 jobs={[j['label'] for j in after['jobs']]} status={after['status']}")
    for job in after["jobs"]:
        ctx.sched_track(job["label"])
    with ctx.sched_section():
        c = sessionctl(sb, "park", "--cancel", "--session-id", sb.sid)
    ctx.evidence(f"yield 段撤排程 rc={c.returncode}")
    traces = (sb.home / "traces" / "autosdd_session_switch.jsonl").read_text(encoding="utf-8")
    if traces.count('"park_yield_primary"') != 1:
        bad.append(f"yield 段期望 park_yield_primary 恰一列：rc={r.returncode} {r.stderr[-300:]!r}")
    return sb


def _sandbox_half(ctx: CaseContext, bad: list[str]) -> str:
    chain = _chain_pair(ctx, "qw19_chain", lambda clk: {"five_hour": (30.0, lambda k: k.reset_in(150 * 60 + 300 * 60))})
    sb_chain = ctx.sandboxes[-1]
    if chain["verdicts"] != ["ping", "resume"]:
        bad.append(f"chain 段期望 ping→resume：{chain['verdicts']}")
    boxes = [sb_chain, _single_run(ctx, bad), _yield_run(ctx, bad)]
    work = boxes[0].root / "census"
    base = work / "base"
    base.mkdir(parents=True)
    merged = work / "autosdd_session_switch.jsonl"
    text = ""
    for sb in boxes:
        text += (sb.home / "traces" / "autosdd_session_switch.jsonl").read_text(encoding="utf-8")
        shutil.copy2(projects_dir() / slug_of(sb.root) / f"{sb.sid}.jsonl", base / f"{sb.sid}.jsonl")
    merged.write_text(text, encoding="utf-8", newline="\n")
    out = _census(base, merged, work / "rows.jsonl")
    got = {"chain": _number(out, r"chain (\d+)／single"), "single": _number(out, r"／single (\d+)／"),
           "yield": _number(out, r"／讓路 (\d+)；")}
    ctx.evidence(f"M-K8 實跑期望 chain=1 single=1 yield=1；普查={got}")
    if got != {"chain": 1, "single": 1, "yield": 1}:
        bad.append(f"M-K8 與實跑不符：{got}")
    return f"M-K8 chain/single/yield＝{got['chain']}/{got['single']}/{got['yield']}"


def _lost(out: str) -> int:
    return _number(out, r"宣稱已排程但未續上 (\d+) 件")


def _not_resumed_check(ctx: CaseContext, bad: list[str], full_lost: int, work: Path, trace: Path) -> str:
    """TCS r7 原文「真資料 ≥1」與 REQ-QW-53 的定義（reset＋30 分內無任何 assistant 記錄）對不上：事故逐字稿
    顯示 22:52 有人手動續上（在窗內）。改驗三件，缺一即紅：①地面真值：窗內確有 assistant 記錄 ②真資料
    「未續上」恰為 0（多算＝誤報）③切掉 reset 之後記錄的對照複本（事故當下、無人續跑的樣子）須 ≥1（漏算）。"""
    lines = incident_lines()
    window = [ln for ln in lines if '"type":"assistant"' in ln and re.search(r'"timestamp":"2026-11-20T(14:[45]\d|15:0\d)', ln)]
    if not window:
        bad.append("地面真值不成立：事故逐字稿在 reset＋30 分窗內沒有 assistant 記錄")
    if full_lost != 0:
        bad.append(f"窗內有人續上，真資料「未續上」應為 0：{full_lost}")
    base = work / "cut_base"
    base.mkdir()
    cut = []
    for ln in lines:
        m = re.search(r'"timestamp":"([^"]+)"', ln)
        if ln.strip() and (not m or m[1] < FIRE_UTC):
            cut.append(ln)
    (base / f"{INCIDENT_SID}.jsonl").write_text("\n".join(cut) + "\n", encoding="utf-8", newline="\n")
    control = _lost(_census(base, trace, work / "cut_rows.jsonl"))
    ctx.evidence(f"真資料「未續上」={full_lost}（窗內 assistant 記錄 {len(window)} 筆＝22:52 人工續跑）；切掉 reset 之後記錄的對照＝{control}")
    if control < 1:
        bad.append(f"對照複本（無人續跑）普查仍算不出未續上：{control}")
    return f"未續上：真資料 {full_lost}（人工續跑）、對照 {control}"


def _real_half(ctx: CaseContext, bad: list[str]) -> str:
    sb = ctx.sandbox(probe_hooks=False)
    work = sb.root / "real"
    base = work / "base"
    base.mkdir(parents=True)
    (base / f"{INCIDENT_SID}.jsonl").write_text("\n".join(incident_lines()), encoding="utf-8", newline="\n")
    trace = real_autosdd("traces", "autosdd_session_switch.jsonl")
    out = _census(base, trace, work / "rows.jsonl")
    failed = [ln.strip() for ln in out.splitlines() if "failed：4a45bc75 2026-11-20T22:42" in ln]
    ctx.evidence(f"M-K9 真資料 failed 列={failed}")
    if len(failed) != 1 or "image_not_allowed" not in failed[0]:
        bad.append(f"M-K9 期望 4a45bc75 22:42 計 failed（image_not_allowed）：{failed}")
    return _not_resumed_check(ctx, bad, _lost(out), work, trace)


@case("RV-QW19", "quotawall", refs=("E2E-QW-19", "REQ-QW-51", "REQ-QW-53"), sched=True, sched_scope="section", lease_minutes=45)
def rv_qw19(ctx: CaseContext) -> None:
    """E2E-QW-19：M-K8 chain／single／讓路次數與實跑相符；M-K9 對真資料（見模組說明）。"""
    bad: list[str] = []
    real = _real_half(ctx, bad)
    sandbox = _sandbox_half(ctx, bad)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-19 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw19_census", f"{sandbox}；M-K9 22:42 failed image_not_allowed；{real}")
