# ruff: noqa: E501
"""quotawall 家族 B3 棒：E2E-QW-09 (c) 提前重置（S-19）與 (e) 反例的真 keepwarm chain 載具（由 `quotawall_keepwarm.rv_qw09` 呼叫）。

參數照 E2E-QW-29(c)′ 先例（TCS r11）：r10 起 reset ≤ 等待上限（45 分）＝判決 WAIT_RESET 只單跳不 ping，原文「讀數 90、目標 now＋6 分、
`--min 1`」不可能成 chain ⇒ 改 93％／reset＋150 分、`--min 30 --idle-min 2`、錨點推早使每個 chain ping 約 40 秒後到期（案例自有的時間操作，記證據檔）。
產品的 keepwarm 每個叫醒時刻（ping）即結束行程（`keepwarm_run.run` 判 ping 即 `finish`），「第 2 個叫醒時刻」＝主控重掛後的第二支行程：
第 1 支 ping 後在逐字稿補一筆主控 ping 回合（錨點後移），第 2 支 `begin` 讀到原窗（取參照）後替身才改讀數，期望照 TCS 原文。
"""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

from . import CaseContext
from .prd_px_lib import t5, t5_sandbox_env
from .quotawall_keepwarm import (
    CTX_TOKENS,
    _Clock,
    _fresh_cache,
    _Kw,
    _last_verdict,
    _ledger,
    _traces,
)
from .quotawall_plan import LOW_MIN_CTX
from .sideeffect_lib import synth_transcript

CHAIN_T_KW_MIN = 30
ANCHOR_AGE_S = CHAIN_T_KW_MIN * 60 - 40  # 錨點推早：第 1 個 chain ping 約 40 秒後到期（同 quotawall_stale (c)′）
R1_S = 150 * 60  # 原窗 reset＝零點後 150 分（> 等待上限 ⇒ 來源 reset、chain）


def _ping_turn(tr, age_s: float = ANCHOR_AGE_S) -> None:
    """主控 ping 回合：補一筆主鏈 assistant 記錄，時戳＝現在－ANCHOR_AGE_S（錨點後移、下一個 chain ping 約 40 秒後）。"""
    stamp = (datetime.now(UTC) - timedelta(seconds=age_s)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    use = {"input_tokens": 1, "cache_read_input_tokens": CTX_TOKENS - 1, "cache_creation_input_tokens": 0, "output_tokens": 5}
    rec = {"type": "assistant", "timestamp": stamp, "isSidechain": False,
           "message": {"id": "msg_rvqw09_ping", "role": "assistant", "model": "claude-haiku-4-5",
                       "content": [{"type": "text", "text": "ok ping"}], "usage": use}}
    with open(tr, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec) + "\n")


def _chain_pair(ctx: CaseContext, tag: str, after_first) -> dict:
    """兩支真 keepwarm chain；第 2 支 begin（印 KEEPWARM_PLAN）後替身讀數改為 `after_first(clock)`。回結果字典。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=ANCHOR_AGE_S)
    clock = _Clock()
    state = {"axes": {"five_hour": (93.0, None)}}
    clock.fn = lambda _t: {k: (p, clock.reset_in(R1_S) if m is None else m(clock)) for k, (p, m) in state["axes"].items()}
    args = ("--min", str(CHAIN_T_KW_MIN), "--idle-min", "2")
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw1 = _Kw(sb, env, tr.parent, clock, *args)
        kw1.wait_end(clock.since() + 150)
        kw1.kill()
        led1 = _ledger(sb)
        _ping_turn(tr)
        kw2 = _Kw(sb, env, tr.parent, clock, *args)
        until = time.time() + 40
        while kw2.find("KEEPWARM_PLAN") is None and kw2.proc.poll() is None and time.time() < until:
            time.sleep(0.5)
        switched_at = clock.since()
        state["axes"] = after_first(clock)
        _fresh_cache(sb)
        ended = kw2.wait_end(clock.since() + 150)
        end_at = clock.since()
        kw2.kill()
    verdicts = [r.get("verdict") for r in _traces(sb, "keepwarm_verdict")]
    res = {"kw1": kw1.text(), "kw2": kw2.text(), "led1": led1, "ended": ended, "end_at": end_at, "switched_at": switched_at,
           "verdicts": verdicts, "early": _traces(sb, "keepwarm_early_reset")}
    ctx.evidence(f"({tag}) kw1 輸出={res['kw1'][-400:]!r} 帳={led1}；kw2 於 {switched_at:.0f}s 改讀數、結束於 {end_at:.0f}s 輸出={res['kw2'][-400:]!r}；"
                 f"verdict 痕跡={verdicts} early 痕跡={len(res['early'])} 列（時間操作：錨點推早 {ANCHOR_AGE_S}s、ping 回合時戳同推早）")
    return res


def _first_leg(tag: str, r: dict) -> list[str]:
    bad = []
    for want in ("KEEPWARM_PLAN mode=chain", "target_source=reset", "early=on"):
        if want not in r["kw1"]:
            bad.append(f"({tag}) 第 1 支首行期望含 {want!r}、實得 {r['kw1'][:300]!r}")
    if not _last_verdict(r["kw1"]).startswith("KEEPWARM_VERDICT=ping k=1 "):
        bad.append(f"({tag}) 第 1 個叫醒時刻期望 ping k=1、實得 {_last_verdict(r['kw1'])!r}")
    return bad


def early_variants(ctx: CaseContext) -> list[str]:
    """(c) 與 (e)；回不符清單。"""
    bad: list[str] = []
    c = _chain_pair(ctx, "c", lambda clk: {"five_hour": (30.0, lambda k: k.reset_in(R1_S + 300 * 60))})
    bad += _first_leg("c", c)
    if not c["ended"] or _last_verdict(c["kw2"]) != "KEEPWARM_VERDICT=resume" or c["end_at"] >= R1_S:
        bad.append(f"(c) 第 2 個叫醒時刻期望即 resume（早於原目標 {R1_S + 120}s）、實得 ended={c['ended']} 於 {c['end_at']:.0f}s {_last_verdict(c['kw2'])!r}")
    if len(c["early"]) != 1 or c["verdicts"].count("ping") != 1:
        bad.append(f"(c) 期望 keepwarm_early_reset 一列、pings＝1、實得 early {len(c['early'])} 列、verdict {c['verdicts']}")
    e = _chain_pair(ctx, "e", lambda clk: {"five_hour": (95.0, lambda k: k.reset_in(R1_S + 70 * 60))})
    bad += _first_leg("e", e)
    if not e["kw2"] or not _last_verdict(e["kw2"]).startswith("KEEPWARM_VERDICT=ping") or e["early"]:
        bad.append(f"(e) 第 2 個叫醒時刻期望照常 ping、無 keepwarm_early_reset、實得 {_last_verdict(e['kw2'])!r}／early {len(e['early'])} 列")
    return bad
