# ruff: noqa: E501
"""RV-QW30＝E2E-QW-30（r7，E10 ②③縮時重放）：保溫帳歸零、chain 不因舊帳判 cap、ping 實測 Δ 抬高估值、periodic 的 cap。

載具：沙盒合成逐字稿＋T5 端點替身＋真 `sessionctl keepwarm`；重掛驅動器＝案例本身（每次 `ping` 後附加 T 的真實回合複本再重掛）。
載具調整（同 TCS §10.1 對 E2E-QW-29(c) 的理由；QVD §3.6 reset≤等待上限只單跳不 ping）：原文「reset＝now＋9 分、--min 2」
改為 reset＝now＋33 分、`--min 4 --idle-min 4`、等待上限下修 15 分、燒速鍵 1.5（使 92% 判 `close`，k＝8≤n*）。
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import datetime

from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .autoswitch_hand import quotawall_schema  # 套件邊界：經存量檔間接取用
from .prd_px_lib import ORG_HEADERS, ev, t5, t5_sandbox_env
from .quotawall_keepwarm import _Clock, _Kw, _last_verdict, _ledger, _traces
from .quotawall_plan import LOW_MIN_CTX, parse_plan, run_cli
from .quotawall_replay_lib import append_records, incident_lines, retime, sandbox_python
from .sideeffect_lib import synth_transcript

CTX = 150_000
T_AUTO_CONTINUE, T_WORK_TURN, T_REARM_TURN, T_LOG_TURN = 1656, 3012, 2931, 2906
CHAIN_ENV = {**LOW_MIN_CTX, "AUTOSDD_KEEPWARM_MINUTES": "15", "AUTOSDD_QUOTAWALL_BURN_PP_PER_MIN": "1.5"}
CHAIN_ARGS = ("--min", "4", "--idle-min", "4")
RESET_S = 33 * 60.0
TARGET_S = RESET_S + 120


def _turn(lines: list[str], number: int, sid: str, at: float) -> dict:
    """T 第 `number` 行的真實回合複本（當下時戳）。assistant 的 usage／model 換成沙盒 session 的（c＝150k、haiku）：
    T 原值 c≈50 萬會讓 ping_pp 與 n* 走另一組數，本案要驗的是回合「形狀」對保溫帳的影響（規格以 c 小、ping_pp 0.5 立題）。"""
    rec = retime(lines[number - 1], sid, at)
    if rec.get("type") == "assistant":
        rec["message"]["model"] = "claude-haiku-4-5"
        rec["message"]["usage"] = {"input_tokens": 1, "cache_read_input_tokens": CTX - 1, "cache_creation_input_tokens": 0, "output_tokens": 5}
    return rec


def _marks(sb: Sandbox, env: dict, tr) -> tuple[str, str, int]:
    """(human_mark, work_mark, n*)——用產品自己的函式在子行程算。"""
    code = ("import sys,json; from lib.sessionctl import keepwarm_ledger, keepwarm; "
            "print(json.dumps([keepwarm_ledger.human_mark(sys.argv[1]), keepwarm_ledger.work_mark(sys.argv[1]), keepwarm.n_star(int(sys.argv[2]), 'claude-haiku-4-5')]))")
    return tuple(json.loads(sandbox_python(sb, env, code, str(tr), str(CTX))))


def _preset(sb: Sandbox, pings: int, human: str, work: str, star: int) -> None:
    path = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": "autosdd.keepwarm/2", "sid": sb.sid, "pings": pings, "n_star": star, "ctx": CTX,
                                "human": human, "work": work, quotawall_schema.LEDGER_PING_COSTS: []}), encoding="utf-8")


def _plan_line(kw: _Kw, wait_s: float = 60) -> str:
    until = time.time() + wait_s
    while kw.find("KEEPWARM_PLAN") is None and kw.proc.poll() is None and time.time() < until:
        time.sleep(0.5)
    return (kw.find("KEEPWARM_PLAN") or (0, ""))[1]


def _pp_of(ping_costs: list) -> list:
    return [c.get("pp") if isinstance(c, dict) else c for c in ping_costs]


def _variant_acd(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX, age_s=0)
    clock, pct = _Clock(), [92.0]
    clock.fn = lambda t: {"five_hour": (pct[0], clock.reset_in(RESET_S))} if t < RESET_S else {"five_hour": (10.0, clock.reset_in(RESET_S + 5 * 3600))}
    lines = incident_lines()
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **CHAIN_ENV)
        human, work, star = _marks(sb, env, tr)
        _preset(sb, 6, human, work, star)
        append_records(tr, [_turn(lines, T_AUTO_CONTINUE, sb.sid, time.time() - 1), _turn(lines, T_WORK_TURN, sb.sid, time.time())])
        new_human, new_work, _ = _marks(sb, env, tr)
        if new_work == work:
            bad.append("(a) 附加的非重掛回合沒有改變 work_mark（歸零前提不成立）")
        before = _ledger(sb)
        kw = _Kw(sb, env, tr.parent, clock, *CHAIN_ARGS)
        first = _plan_line(kw)
        ctx.evidence(f"(a) 預寫帳={before} 首行={first!r} work {work!r}->{new_work!r} human 變={human != new_human}")
        if "mode=chain" not in first:
            bad.append(f"(a) 首行期望 mode=chain：{first!r}")
        verdicts, rearm_plans, bumps = [], [], 0
        while True:
            ended = kw.wait_end(TARGET_S + 120)
            verdicts.append(_last_verdict(kw.text()))
            if not ended or not verdicts[-1].startswith("KEEPWARM_VERDICT=ping"):
                break
            append_records(tr, [_turn(lines, T_REARM_TURN, sb.sid, time.time())])
            kw = _Kw(sb, env, tr.parent, clock, *CHAIN_ARGS)
            rearm_plans.append(_plan_line(kw))
            if bumps < 4:
                pct[0] += 1.0
                bumps += 1
            led = _ledger(sb)
            ctx.evidence(f"(c) 第 {len(verdicts)} 次 ping 後 帳 pings={led.get('pings')} ping_costs={led.get(quotawall_schema.LEDGER_PING_COSTS)} 重掛首行={rearm_plans[-1]!r} 替身→{pct[0]}")
            if len(verdicts) == 4:  # 第 4 次叫醒＝第 3 筆乾淨樣本已入帳
                q = run_cli(sb, env, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr.parent))
                plan = parse_plan(q.stdout)
                ctx.evidence(f"(c) quotawall={plan}")
                if (plan.get("ping_pp"), plan.get("ping_pp_src"), plan.get("calibrated")) != ("1.000", "measured", "no"):
                    bad.append(f"(c) 期望 ping_pp=1.000 ping_pp_src=measured calibrated=no：{plan}")
                costs = _pp_of(led.get(quotawall_schema.LEDGER_PING_COSTS) or [])
                if len(costs) < 3 or any(c != 1 for c in costs):
                    bad.append(f"(c) ping_costs 期望 ≥3 筆且皆 1（不得有 0）：{costs}")
        end_at = clock.since()
        kw.kill()
    pings = sum(1 for v in verdicts if v.startswith("KEEPWARM_VERDICT=ping"))
    ctx.evidence(f"(a/d) verdicts={verdicts} 結束於 {end_at:.0f}s ping={pings}")
    if not verdicts[0].startswith("KEEPWARM_VERDICT=ping k=1 "):
        bad.append(f"(a) 啟動後帳應歸零（首次 ping 應為 k=1）：{verdicts[0]!r}")
    if not 4 <= pings <= 8:
        bad.append(f"(a) ping 次數 {pings} 不在 [4, 8]")
    if verdicts[-1] != "KEEPWARM_VERDICT=resume" or _ledger(sb).get("pings") != 0:
        bad.append(f"(d) 期望到目標 resume 且帳 pings=0：{verdicts[-1]!r}／{_ledger(sb).get('pings')}")
    if not _traces(sb, "keepwarm_ping_cost"):
        bad.append("(c) 缺痕跡 keepwarm_ping_cost")


def _variant_b(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX, age_s=0)
    clock = _Clock()
    clock.fn = lambda _t: {"five_hour": (92.0, clock.reset_in(RESET_S))}
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **CHAIN_ENV)
        human, work, star = _marks(sb, env, tr)
        _preset(sb, star, human, work, star)
        kw = _Kw(sb, env, tr.parent, clock, *CHAIN_ARGS)
        first = _plan_line(kw)
        ended = kw.wait_end(400)
        kw.kill()
    ctx.evidence(f"(b) 帳預寫 pings=n*={star} 首行={first!r} 末行={_last_verdict(kw.text())!r}")
    if "mode=chain" not in first:
        bad.append(f"(b) 首行期望 mode=chain：{first!r}")
    if not ended or not _last_verdict(kw.text()).startswith("KEEPWARM_VERDICT=ping") or "VERDICT=cap" in kw.text():
        bad.append(f"(b) 期望照常 ping、無 cap：{_last_verdict(kw.text())!r}")


def _log_turn(lines: list[str], sb: Sandbox) -> dict:
    """T 的「讀輸出＋重掛」回合複本：路徑改寫為沙盒輸出檔，另加一個 `Read` 同一檔的 tool_use。"""
    rec = _turn(lines, T_LOG_TURN, sb.sid, time.time())
    log = sb.root / "keepwarm.log"
    block = next(b for b in rec["message"]["content"] if b.get("type") == "tool_use")
    block["input"]["command"] = f"Get-Content {log} -Encoding utf8 | Select-Object -Last 1; python tools/sessionctl.py keepwarm --sid {sb.sid} *> {log}"
    rec["message"]["content"].append({"type": "tool_use", "id": "toolu_rvqw30_read", "name": "Read", "input": {"file_path": str(log)}})
    return rec


def _variant_e(ctx: CaseContext, bad: list[str]) -> None:
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX, age_s=0)
    clock = _Clock()
    no_reset = {"five_hour": {"utilization": 50.0}}
    lines = incident_lines()
    args = ("--min", "2", "--idle-min", "3")
    with t5(sb, lambda _n, _r: (200, dict(ORG_HEADERS), no_reset)) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        human, work, star = _marks(sb, env, tr)
        _preset(sb, star - 2, human, work, star)
        kw = _Kw(sb, env, tr.parent, clock, *args)
        first = _plan_line(kw)
        kw.wait_end(clock.since() + 240)
        one = _last_verdict(kw.text())
        kw.kill()
        append_records(tr, [_log_turn(lines, sb)])
        kw2 = _Kw(sb, env, tr.parent, clock, *args)
        kw2.wait_end(clock.since() + 240)
        two, rc = _last_verdict(kw2.text()), kw2.proc.poll()
        kw2.kill()
    led = _ledger(sb)
    ctx.evidence(f"(e) n*={star} 首行={first!r} 第1次={one!r} 第2次={two!r} rc={rc} 帳={led}")
    if "mode=periodic" not in first:
        bad.append(f"(e) 首行期望 mode=periodic：{first!r}")
    if not one.startswith(f"KEEPWARM_VERDICT=ping k={star - 1} "):
        bad.append(f"(e) 第 1 次期望 ping k={star - 1}：{one!r}")
    if not two.startswith("KEEPWARM_VERDICT=cap") or rc != 0 or led.get("pings") != star:
        bad.append(f"(e) 期望 cap（rc 0）且帳 pings=n*={star}：{two!r} rc={rc} pings={led.get('pings')}")


def _env_shared_dirty() -> str:
    return subprocess.run(["git", "status", "--porcelain", "--", "env.shared"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout  # noqa: S603,S607


@case("RV-QW30", "quotawall", refs=("E2E-QW-30", "REQ-QW-23", "REQ-QW-65", "REQ-QW-66"), long=True)
def rv_qw30(ctx: CaseContext) -> None:
    """E2E-QW-30 (a)～(e)：三個沙盒並行（a/c/d、b、e）。"""
    bad: list[str] = []

    def guarded(fn) -> None:
        try:
            fn(ctx, bad)
        except Exception as exc:  # noqa: BLE001 — 子執行緒例外要回到主執行緒判 fail
            bad.append(f"{fn.__name__} 例外 {type(exc).__name__}: {exc}")

    started = datetime.now()
    threads = [threading.Thread(target=guarded, args=(f,)) for f in (_variant_acd, _variant_b, _variant_e)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if _env_shared_dirty():
        bad.append("env.shared 被改動")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-30 期望不符（牆鐘 {(datetime.now() - started).seconds}s）：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{(datetime.now() - started).total_seconds():.0f}")
    ev(ctx, "qw30_ledger", "歸零 k=1、chain 無 cap、Δ 皆 1 ⇒ measured、到目標帳歸 0、periodic 第 2 次 cap")


rv_qw30.MIN_WALL_SECONDS = rv_qw30.DESIGNED_WAIT_SECONDS = 2000  # chain 目標＝reset 33 分＋2 分
