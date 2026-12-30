"""ctxthreshold 家族：上下文線全面改成本判準（OI-20261217-017；TCS-CtxThreshold §4）。

本檔 CT-2 部分＝watch 四案：RV-CT01（202,008 不觸發 budget）、RV-CT02（70 萬硬線）、RV-CT03
（rent 閂鎖一次）、RV-CT08（quota 與 rent／budget 並存只出 quota）。全部真 `tools/sessionctl.py
watch` 子行程＋合成子代理逐字稿（仿 RV-W7）；額度＝T5 端點替身（仿 quotawall_watch，不燒真額度）；
不 monkeypatch 被測模組、不改被測碼。「無判決」＝心跳檔 `heartbeat_at` 前進 ≥ 5 輪且輸出無
`WATCH_VERDICT=`，再由案例終止自己起的 watch pid。

CT-0 量測與盤點三案（RV-CT05／07／09）住 `ctxthreshold_census.py`（LOC 分級拆出）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from lib.proc_tree import popen_into

from ..sandbox import Sandbox
from . import CaseContext, case
from .quotawall_watch import EST_PP30, _rig
from .sessionctl_watch import NO_QUOTA, SESSIONCTL, _check_verdict, _watch

SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: rent 縮小參數：門檻＝2000×(1+1.0)＝4,000；Sonnet c＝300,000 每呼叫貢獻 0.05×200,000＝10,000。
RENT_SMALL = {"AUTOSDD_WATCH_AGENT_REBUILD_UNITS": "2000",
              "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS": "100000", "AUTOSDD_WATCH_AGENT_Q": "1.0"}
QUIET_BEATS = 5


def _put_agent(slug_dir: Path, sid: str, agent_id: str, model: str, ctx_tokens: int,
               calls: int = 1):
    """`<slug_dir>/<sid>/subagents/agent-<id>.jsonl`＋meta：`calls` 筆遞增 `message.id` 的 assistant
    記錄，各自 `ctx_tokens` 上下文（cache_read 撐起）、時間戳＝當下。"""
    sub = slug_dir / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone().isoformat()
    use = {"input_tokens": 1, "cache_read_input_tokens": ctx_tokens - 1,
           "cache_creation_input_tokens": 0, "output_tokens": 5}
    rows = [{"type": "assistant", "timestamp": now,
             "message": {"id": f"{agent_id}-{i}", "model": model, "stop_reason": "tool_use",
                         "usage": use}} for i in range(calls)]
    (sub / f"agent-{agent_id}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    (sub / f"agent-{agent_id}.meta.json").write_text(
        json.dumps({"agentType": "general-purpose", "description": f"rv {agent_id}"}),
        encoding="utf-8")


def _beat_files(sb: Sandbox) -> set[str]:
    """沙盒 watch 心跳目錄現有的 `<sid>.*.json` 檔名（起新 watch 前先拍快照）。"""
    return {p.name for p in (sb.root / "traces" / "watch").glob(f"{sb.sid}.*.json")}


def _heartbeats(sb: Sandbox, before: set[str]) -> list[dict]:
    """讀「起新 watch 之後才出現」的心跳檔（先前被 kill 的 watch 留下的舊檔不算）。

    WHY 不用 `Popen.pid` 拼檔名：Windows venv 的 `python.exe` 是啟動器，`Popen.pid` ≠ watch 自己的
    `os.getpid()`，檔名 `<sid>.<watch pid>.json` 永遠對不上。改以快照差集＋本文 `pid` 欄還原檔名
    （自然排除 `.quota.json`／`.crons`／`.lock`），同 `sessionctl_watch._heartbeat` 的作法。"""
    rows = []
    d = sb.root / "traces" / "watch"
    for path in sorted(d.glob(f"{sb.sid}.*.json"), key=lambda p: p.stat().st_mtime):
        if path.name in before:
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (isinstance(row, dict) and "heartbeat_at" in row
                and path.name == f"{sb.sid}.{row.get('pid')}.json"):
            rows.append(row)
    return rows


def _quiet_watch(ctx: CaseContext, sb: Sandbox, projects: Path, *extra: str,
                 env_extra: dict | None = None, label: str) -> tuple[str, dict | None]:
    """起真 watch，觀察心跳 ≥ `QUIET_BEATS` 輪前進且輸出無判決，然後終止自己的 watch pid。回
    (輸出, 最後一筆心跳)。中途自己結束（出了判決）⇒ check 失敗。"""
    out_path = ctx.tmpdir("AutoSDD_RealVerify_ct_") / "watch.out"
    handle = out_path.open("wb")
    before = _beat_files(sb)
    proc = popen_into(sb.procs,  # noqa: S603
        [sys.executable, str(SESSIONCTL), "watch", "--sid", sb.sid, "--projects-dir", str(projects),
         "--stall-min", "20", "--poll-sec", "1", *extra], cwd=str(sb.root),
        env=sb.env({**NO_QUOTA, **(env_extra or {})}), stdin=subprocess.DEVNULL, stdout=handle,
        stderr=subprocess.STDOUT, creationflags=NOWIN)
    stamps: set[str] = set()
    last = None
    # WHY 兩段期限：冷啟動（import、首輪心跳）不該吃掉觀察窗；寬限 90 秒等第一筆心跳，
    # 之後從第一筆起算 45 秒收 ≥ QUIET_BEATS 輪。
    start_by = time.monotonic() + 90
    deadline = start_by
    try:
        while time.monotonic() < deadline and len(stamps) < QUIET_BEATS + 1:
            if proc.poll() is not None:
                break
            beats = _heartbeats(sb, before)
            if beats and deadline == start_by:
                deadline = time.monotonic() + 45
            if beats:
                last = beats[-1]
                stamps.add(str(last.get("heartbeat_at")))
            time.sleep(0.5)
    finally:
        ended = proc.poll() is not None
        if not ended:
            proc.kill()
        proc.wait(timeout=20)
        handle.close()
    text = out_path.read_text(encoding="utf-8", errors="replace")
    ctx.check(not ended and "WATCH_VERDICT=" not in text,
              f"{label}：不該有判決（watch 自己結束了？）：{text[-400:]!r}")
    ctx.check(len(stamps) >= QUIET_BEATS,
              f"{label}：心跳只前進 {len(stamps)} 輪（要 ≥ {QUIET_BEATS}）")
    return text, last


def _verdict_text(text: str) -> tuple[str, str]:
    """(事件行之後到『處置：』前的明細, 處置行)。"""
    head, _, rest = text.partition("處置：")
    return head, rest.splitlines()[0] if rest else ""


@case("RV-CT01", "ctxthreshold", refs=("E2E-CT-01", "REQ-CT-03", "REQ-CT-04", "OI-20261217-017"))
def rv_ct01(ctx: CaseContext) -> None:
    """202,008 的 Sonnet 子代理：(a) 未設 env、(b) 設退役鍵 150000、(c) 設 200000 ⇒ 三者皆 ≥ 5 輪無
    `WATCH_VERDICT=budget`，心跳 `ctx_max`＝700000；(b)(c) stderr 出「已退役」。這就是 2026-12-17
    09:33 事件（202,008 子代理被舊 20 萬線停掉）的修前紅／修後綠案例。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct01_")
    _put_agent(tmp / "slug", sb.sid, "rvct01a", SONNET, 202_008)
    for tag, env in (("a", {}), ("b", {"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "150000"}),
                     ("c", {"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "200000"})):
        text, beat = _quiet_watch(ctx, sb, tmp, env_extra=env, label=f"CT01({tag})")
        ctx.check(beat is not None and beat.get("ctx_max") == 700000,
                  f"CT01({tag})：心跳 ctx_max 要 700000：{beat!r}")
        if tag != "a":
            ctx.check("已退役" in text, f"CT01({tag})：stderr 沒有「已退役」：{text[-300:]!r}")
    ctx.evidence("RV-CT01 三案 202,008 皆無 budget、心跳 ctx_max=700000、退役鍵出聲不生效")


@case("RV-CT02", "ctxthreshold", refs=("E2E-CT-02", "REQ-CT-04", "REQ-CT-06"))
def rv_ct02(ctx: CaseContext) -> None:
    """70 萬品質硬線：(a) Opus 699,999 無判決；(b) 700,000 ⇒ budget（明細含 700,000、處置含
    autocompact 與 WIP、不含「每輪都更貴」）；(c) 700,000＋env HARD=900000（只准下修⇒退回
    出廠）同 (b) 且 stderr 出聲；(d) 150,000＋`--ctx-max 120000` ⇒ budget。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct02_")
    _put_agent(tmp / "slug", sb.sid, "rvct02a", OPUS, 699_999)
    _quiet_watch(ctx, sb, tmp, label="CT02(a)")
    last = ""
    for tag, ctx_tokens, args, env in (
            ("b", 700_000, (), {}),
            ("c", 700_000, (), {"AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS": "900000"}),
            ("d", 150_000, ("--ctx-max", "120000"), {})):
        _put_agent(tmp / "slug", sb.sid, "rvct02a", OPUS, ctx_tokens)
        got = _watch(sb, "--projects-dir", str(tmp), "--stall-min", "20", "--poll-sec", "1",
                     *args, env_extra=env, timeout_s=60)
        last = _check_verdict(ctx, got, "budget", f"CT02({tag})")
        head, how = _verdict_text(got[1])
        if tag != "d":
            ctx.check("700,000" in head, f"CT02({tag})：明細沒有 700,000：{head[-300:]!r}")
        ctx.check("autocompact" in how and "WIP" in how and "每輪都更貴" not in how,
                  f"CT02({tag})：處置字面不符：{how!r}")
        if tag == "c":
            ctx.check("AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS" in got[1] and "下修" in got[1],
                      f"CT02(c)：stderr 沒有只准下修的出聲：{got[1][:400]!r}")
    ctx.evidence(f"RV-CT02 (a) 699,999 無判決；(b)(c)(d) budget；末行 {last}")


@case("RV-CT03", "ctxthreshold", refs=("E2E-CT-03", "REQ-CT-05"))
def rv_ct03(ctx: CaseContext) -> None:
    """rent 閂鎖一次：env 縮小（門檻 4,000，Sonnet c＝300,000 一呼叫貢獻 10,000）。(a) 代理 A 一筆
    ⇒ rent、處置含「預設是讓它做完」；(b) 重掛同 sid（A 不增筆）⇒ ≥ 5 輪無判決；(c) 加代理 B
    ⇒ rent、
    明細只列 B；(d) 閂鎖檔 `<sid>.rent.json` 含 A、B 與觸發時戳；明細行含 A_agent 與門檻 4,000。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct03_")
    args = ("--projects-dir", str(tmp), "--stall-min", "20", "--poll-sec", "1")
    _put_agent(tmp / "slug", sb.sid, "rvct03aaaa", SONNET, 300_000)
    got = _watch(sb, *args, env_extra=RENT_SMALL, timeout_s=60)
    _check_verdict(ctx, got, "rent", "CT03(a)")
    head, how = _verdict_text(got[1])
    ctx.check("預設是讓它做完" in how, f"CT03(a)：處置沒有「預設是讓它做完」：{how!r}")
    ctx.check("rvct03aaaa" in head and "A_agent" in head and "4,000" in head,
              f"CT03(a)：明細沒有代理標籤／A_agent／門檻 4,000：{head[-400:]!r}")
    _quiet_watch(ctx, sb, tmp, env_extra=RENT_SMALL, label="CT03(b)")
    _put_agent(tmp / "slug", sb.sid, "rvct03bbbb", SONNET, 300_000)
    got = _watch(sb, *args, env_extra=RENT_SMALL, timeout_s=60)
    _check_verdict(ctx, got, "rent", "CT03(c)")
    head, _how = _verdict_text(got[1])
    ctx.check("rvct03bbbb" in head and "rvct03aaaa" not in head,
              f"CT03(c)：明細只該列 B：{head[-400:]!r}")
    latch = sb.root / "traces" / "watch" / f"{sb.sid}.rent.json"
    try:
        row = json.loads(latch.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        row = {}
    agents = row.get("agents") or {}
    ctx.check(set(agents) == {"rvct03aaaa", "rvct03bbbb"} and all(agents.values()),
              f"CT03(d)：閂鎖檔須含 A、B 與觸發時戳：{row!r}")
    ctx.evidence(f"RV-CT03 閂鎖檔 agents={agents!r}")


@case("RV-CT08", "ctxthreshold", refs=("E2E-CT-08", "REQ-CT-06", "REQ-CT-13"))
def rv_ct08(ctx: CaseContext) -> None:
    """quota 與 rent／budget 並存只出 quota（T5 額度替身；真 watch）。(a) quota＋rent 同輪 ⇒ 末行
    `WATCH_VERDICT=quota`（先印 QUOTAWALL_PLAN）；(b) quota＋budget（700,000）⇒ 同；(c) 僅 rent
    （額度正常）⇒ rent。(d) 既有 RV-QW11／RV-QW34 的新碼回歸另行真跑（見交卷輸出）。"""
    for tag, ctx_tokens, reading, extra, want in (
            ("a", 300_000, 88, {**EST_PP30, **RENT_SMALL}, "quota"),
            ("b", 700_000, 88, EST_PP30, "quota"),
            ("c", 300_000, 5, RENT_SMALL, "rent")):
        state: dict = {"axes": None}
        with _rig(ctx, state, extra) as rig:
            rig.set_reading(reading, 150)
            _put_agent(rig.tr.parent, rig.sb.sid, f"rvct08{tag}", SONNET, ctx_tokens)
            ended, rc, text = rig.watch(f"ct08{tag}", 120)
            last = next((ln for ln in reversed(text.splitlines())
                         if ln.startswith("WATCH_VERDICT=")), "")
            ctx.check(ended and rc == 0 and last.startswith(f"WATCH_VERDICT={want} "),
                      f"CT08({tag})：要末行 WATCH_VERDICT={want}，實得 ended={ended} rc={rc} "
                      f"{last!r}")
            if want == "quota":
                ctx.check("QUOTAWALL_PLAN=" in text, f"CT08({tag})：沒有 QUOTAWALL_PLAN 行")
                ctx.check(text.count("WATCH_VERDICT=") == 1, f"CT08({tag})：判決行不只一行")
    ctx.evidence("RV-CT08 (a)(b) quota 先於 rent／budget；(c) 僅 rent")
