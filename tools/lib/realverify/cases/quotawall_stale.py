# ruff: noqa: E501
"""quotawall 家族：E2E-QW-29(c)(d)（r7 陳舊讀數；(a)(b) 在 `quotawall_plan.rv_qw29`，本檔供 (c)(d) 兩段）。

(c) 真 keepwarm chain（TCS r11 改寫列 (c)′：93％、reset+150、`--min 30`、錨點推早使第 1 個 chain ping 約 40 秒後到期）：
    第 1 次 ping 前把快取量測時戳改早、替身改回 95％ ⇒ `mode=chain`、該次 ping 的帳上讀數＝95、替身補量請求 +1。
(d) 真 `sessionctl_guard.py`（Stop）餵真 Stop payload＋真 keepwarm（holder 活、background_tasks 含 running shell）：
    第 1 次 95％ 閂鎖 block；快取改 86％ 且時戳早於閂鎖（閂鎖前 30 秒，仍在判決 TTL 內——TCS r11 澄清）＋替身 500
    ⇒ 第 2 次 `systemMessage`「備援缺席」無 block；
    負控：快取 86％、時戳晚於閂鎖 ⇒ 第 3 次 block。案例自有的快取操作（時戳、讀數值）與前後位元組一律記入證據檔。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta

from lib.proc_tree import popen_into

from ..sandbox import REPO, Sandbox
from . import CaseContext
from .autoswitch_hand import (
    quotawall_schema,  # REQ-QW-63 欄名常數；經存量檔間接取用（套件邊界鎖，同 983e8560）
)
from .prd_px_lib import ORG_HEADERS, t5, t5_sandbox_env, usage_payload
from .quotawall_plan import LOW_MIN_CTX, SESSIONCTL, _cache_path, age_cache_reading
from .sideeffect_lib import synth_transcript

CTX_TOKENS = 150_000
CHAIN_T_KW_MIN = 30  # (c)′：T_kw＝30 分 ⇒ k＝ceil((D＋s−idle)/T_kw) ≤ n*，93％ 付得起 ⇒ chain
CHAIN_ANCHOR_AGE_S = CHAIN_T_KW_MIN * 60 - 40  # 錨點（逐字稿末筆）推早到「第 1 個 chain ping 約 40 秒後到期」
HOOK = REPO / ".claude" / "hooks" / "sessionctl_guard.py"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _start_kw(sb: Sandbox, env: dict, tr_dir, *args: str) -> subprocess.Popen:
    proc = popen_into(sb.procs,  # noqa: S603
        [sys.executable, str(SESSIONCTL), "keepwarm", "--sid", sb.sid, "--projects-dir", str(tr_dir), "--poll-sec", "2", *args],
        cwd=str(sb.root), env={**env, "CLAUDE_PROJECT_DIR": str(sb.root)}, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN)
    return proc


def _wait_cache(sb: Sandbox, timeout_s: float = 40) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        if _cache_path(sb).is_file():
            return True
        time.sleep(0.5)
    return False


def _responder_for(state: dict):
    return lambda n, req: (500, {}, None) if state["axes"] is None else (200, dict(ORG_HEADERS), usage_payload(**state["axes"]))


def _set_cache(ctx: CaseContext, sb: Sandbox, pct: float, measured: datetime, tag: str) -> None:
    """案例自有操作（共通條例外）：改快取中短窗讀數值與量測時戳，補量名額戳記 mtime 同步推到該時刻；前後位元組記證據檔。"""
    path = _cache_path(sb)
    before = path.read_text(encoding="utf-8")
    body = json.loads(before)
    for ax in body.get("axes", []):
        if ax.get("kind") == "five_hour":
            ax["pct"] = pct
    body["measured_at"] = measured.isoformat(timespec="seconds")
    path.write_text(json.dumps(body), encoding="utf-8")
    ts = measured.timestamp()
    for stamp in (p for p in path.parent.iterdir() if p.is_file() and p != path):
        os.utime(stamp, (ts, ts))
    ctx.evidence(f"{tag}_cache_before {before[:300]}")
    ctx.evidence(f"{tag}_cache_after pct={pct} measured_at={body['measured_at']}（讀數值與時戳為案例自有操作）")


def stale_c(ctx: CaseContext) -> list[str]:
    """(c)：回不符清單。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=CHAIN_ANCHOR_AGE_S)
    state: dict = {"axes": {"five_hour": (93, 150)}}  # TCS r11 改寫列 E2E-QW-29(c)′：93％／reset+150 ⇒ close、來源 reset、chain（r10 起 reset ≤ 等待上限＝WAIT_RESET 只單跳不 ping）
    bad: list[str] = []
    with t5(sb, _responder_for(state)) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        proc = _start_kw(sb, env, tr.parent, "--min", str(CHAIN_T_KW_MIN), "--idle-min", "2")
        if not _wait_cache(sb):
            proc.kill()
            return ["(c) 40 秒內快取未出現（keepwarm 啟動未量額度）"]
        age_cache_reading(ctx, sb, 15, "c")
        state["axes"] = {"five_hour": (95, 150)}
        n0 = stub.count()
        try:
            out, _ = proc.communicate(timeout=200)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            bad.append("(c) keepwarm 200 秒內未結束")
        text = out.decode("utf-8", errors="replace")
        inc = stub.count() - n0
        ctx.evidence(f"c_keepwarm rc={proc.returncode} 末段={text[-400:]!r} 補量請求增量={inc}")
        led = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
        row = json.loads(led.read_text(encoding="utf-8")) if led.is_file() else {}
        ctx.evidence(f"c_ledger {row}")
        if "KEEPWARM_PLAN mode=chain" not in text or "KEEPWARM_VERDICT=ping" not in text:
            bad.append(f"(c) 期望真 chain 且 ping 一次、實得 {text[-300:]!r}")
        if row.get(quotawall_schema.LEDGER_LAST_PING_PCT) != 95:
            bad.append(f"(c) 該次 ping 的痕跡讀數期望 95、實得 {row.get(quotawall_schema.LEDGER_LAST_PING_PCT)!r}（帳 {row}）")
        if inc != 1:
            bad.append(f"(c) 替身補量請求增量期望 1、實得 {inc}")
    return bad


def _hook(sb: Sandbox, env: dict, payload: dict) -> tuple[int, dict, str]:
    r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), cwd=str(sb.root),  # noqa: S603
                       env={**env, "CLAUDE_PROJECT_DIR": str(REPO)}, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=90, creationflags=NOWIN)
    try:
        doc = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        doc = {}
    return r.returncode, doc, r.stderr


def stale_d(ctx: CaseContext) -> list[str]:
    """(d)：回不符清單。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    state: dict = {"axes": {"five_hour": (90, 6)}}  # 主載具 single（reset 距今 ≤ 等待上限才有目標）；起來後視窗漂移到 +150 分（同 E2E-QW-04(f) 漂移手法）才是 PARK
    bad: list[str] = []
    with t5(sb, _responder_for(state)) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        shutil.rmtree(sb.root / "qcache", ignore_errors=True)
        kw = _start_kw(sb, env, tr.parent, "--min", "1", "--idle-min", "2")
        time.sleep(8)
        state["axes"] = {"five_hour": (95, 150)}
        shutil.rmtree(sb.root / "qcache", ignore_errors=True)
        if kw.poll() is not None:
            return [f"(d) 載具 keepwarm 起不來：rc={kw.returncode}"]
        payload = {"hook_event_name": "Stop", "session_id": sb.sid, "transcript_path": str(tr), "cwd": str(sb.root),
                   "stop_hook_active": False,
                   "background_tasks": [{"id": "kw1", "type": "shell", "status": "running",
                                         "command": f'"{sys.executable}" tools/sessionctl.py keepwarm --sid {sb.sid} --min 30'}]}
        rc1, d1, e1 = _hook(sb, env, payload)
        ctx.evidence(f"d_stop1 rc={rc1} decision={d1.get('decision')} reason={str(d1.get('reason'))[:200]!r} err={e1[-120:]!r}")
        if d1.get("decision") != "block":
            bad.append(f"(d) 第 1 次 Stop 期望 block（缺 park）、實得 {d1}")
        latch_at = datetime.now().astimezone()
        state["axes"] = None
        _set_cache(ctx, sb, 86, latch_at - timedelta(seconds=30), "d2")  # 早於閂鎖、但在判決 TTL（180 秒）內：逾 TTL＋補量失敗＝QVD §3.2 第 6 列量不到（TCS r11 澄清）
        rc2, d2, e2 = _hook(sb, env, payload)
        ctx.evidence(f"d_stop2 rc={rc2} decision={d2.get('decision')} systemMessage={str(d2.get('systemMessage'))[:160]!r} err={e2[-120:]!r}")
        if d2.get("decision") == "block" or "備援缺席" not in str(d2.get("systemMessage") or ""):
            bad.append(f"(d) 第 2 次 Stop 期望 systemMessage「備援缺席」且無 block（早於閂鎖的 86 不算換窗）、實得 {d2}")
        _set_cache(ctx, sb, 86, datetime.now().astimezone() + timedelta(seconds=1), "d3")
        rc3, d3, e3 = _hook(sb, env, payload)
        ctx.evidence(f"d_stop3 rc={rc3} decision={d3.get('decision')} reason={str(d3.get('reason'))[:200]!r} err={e3[-120:]!r}")
        if d3.get("decision") != "block":
            bad.append(f"(d) 負控第 3 次 Stop 期望 block（讀數已降 ⇒ 換窗）、實得 {d3}")
        kw.kill()
    return bad
