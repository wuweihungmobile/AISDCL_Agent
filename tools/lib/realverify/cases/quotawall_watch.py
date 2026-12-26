# ruff: noqa: E501
"""quotawall 家族：RV-QW11（E2E-QW-11′ (a1)～(a4)）與 RV-QW34（E2E-QW-34′ ①～⑥）＝真 `sessionctl watch` 的額度事件。

沙盒＝合成逐字稿（c＝15 萬，≤ 23 萬）＋ T5 端點替身（讀數隨步驟換）；每步起一支真 watch（`--poll-sec 2`），
讀快取與判決的程式路徑與真機相同、不 monkeypatch。11′ 的 (a4) 另開第二個沙盒（新閂鎖檔）。
34′ 的「N 增加」＝在沙盒自己的 `<sid>/subagents/` 放合成在飛子代理逐字稿（roster 可見）。
期望照 TCS §4／§9.2 改寫列原文；產品與期望不符＝如實 FAIL。
"""
from __future__ import annotations

import contextlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from lib.proc_tree import popen_into

from ..sandbox import Sandbox
from . import CaseContext, case
from .autoswitch_hand import (
    quotawall_schema,  # noqa: F401  欄名常數經存量檔間接取用（套件邊界鎖，同 983e8560）
)
from .prd_px_lib import ORG_HEADERS, ev, t5, t5_sandbox_env, usage_payload
from .quotawall_plan import LOW_MIN_CTX, PLAN_RE, SESSIONCTL, parse_plan
from .sideeffect_lib import synth_transcript

CTX_TOKENS = 150_000
EST_PP30 = {"AUTOSDD_QUOTAWALL_AGENT_EST_PP": "30"}  # 03′(c) 的合法設定鍵：使 L ≥ R
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LATCH_SCHEMA = "autosdd.watch.quota/3"
VERDICT_RE = re.compile(r"^WATCH_VERDICT=quota action=(\w+) vid=(\S{8}) expires_at=(\S+) n=\d+$")
QUIET_SEC = 20  # 「不結束／不觸發」的觀察時間（10 輪以上的輪詢）


class _Rig:
    """一個沙盒＋替身＋合成逐字稿；`set_reading()` 換讀數，`run_to_event()`／`stays_quiet()` 起真 watch。"""

    def __init__(self, ctx: CaseContext, stub, state: dict, sb: Sandbox, tr: Path, extra_env: dict) -> None:
        self.ctx, self.stub, self.state, self.sb, self.tr = ctx, stub, state, sb, tr
        self.env = {**t5_sandbox_env(sb, stub, **{**LOW_MIN_CTX, **extra_env}), "CLAUDE_PROJECT_DIR": str(sb.root)}  # extra_env 可覆寫同名鍵

    def set_reading(self, pct: float, reset_min: float) -> None:
        self.state["axes"] = {"five_hour": (pct, reset_min)}
        shutil.rmtree(self.sb.root / "qcache", ignore_errors=True)  # 每步讀數須現取

    def add_agent(self, idx: int) -> None:
        """roster 加掛一支在飛子代理（合成逐字稿＋meta，無 finished；時間戳現在、上下文小）。"""
        sub = self.tr.parent / self.sb.sid / "subagents"
        sub.mkdir(parents=True, exist_ok=True)
        now = datetime.now().astimezone().isoformat()
        use = {"input_tokens": 1, "cache_read_input_tokens": 40_000, "cache_creation_input_tokens": 0, "output_tokens": 5}
        rec = {"type": "assistant", "timestamp": now, "message": {"id": f"rv-qw34-{idx}", "stop_reason": "tool_use", "usage": use}}
        (sub / f"agent-rvqw34x{idx}.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
        (sub / f"agent-rvqw34x{idx}.meta.json").write_text(json.dumps({"agentType": "general-purpose", "description": f"rv qw34 agent {idx}"}), encoding="utf-8")

    def latch(self) -> dict:
        p = self.sb.root / "traces" / "watch" / f"{self.sb.sid}.quota.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _start(self) -> subprocess.Popen:
        proc = popen_into(self.sb.procs,  # noqa: S603
            [sys.executable, str(SESSIONCTL), "watch", "--sid", self.sb.sid, "--poll-sec", "2",
             "--projects-dir", str(self.tr.parent.parent)],
            cwd=str(self.sb.root), env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, creationflags=NOWIN)
        return proc

    def watch(self, tag: str, timeout_s: float) -> tuple[bool, int, str]:
        """起 watch 最多等 `timeout_s` 秒；回 (自己結束了嗎, rc, 輸出)。逾時 ⇒ kill（rc＝-9）。"""
        proc = self._start()
        try:
            out, _ = proc.communicate(timeout=timeout_s)
            ended, rc = True, proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            ended, rc = False, -9
        text = out.decode("utf-8", errors="replace")
        self.ctx.evidence(f"{tag}_watch ended={ended} rc={rc} out={text[-900:]!r}")
        return ended, rc, text


@contextlib.contextmanager
def _rig(ctx: CaseContext, state: dict, extra_env: dict, *, seed: bool = False):
    """`seed=True`＝主控逐字稿由真 `claude -p` 產生（保溫錨點要真逐字稿）；額度讀數仍一律取替身。"""
    sb = ctx.sandbox(probe_hooks=False)
    if seed:
        ctx.check(ctx.run_claude(sb, "Reply with exactly: ok").rc == 0, "沙盒種子回合失敗")
        tr = ctx.transcript(sb).path
    else:
        tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    with t5(sb, lambda n, req: (500, {}, None) if state["axes"] is None else (200, dict(ORG_HEADERS), usage_payload(**state["axes"]))) as stub:
        yield _Rig(ctx, stub, state, sb, tr, extra_env)


def _verdict_checks(text: str, rc: int, want_action: str, label: str) -> tuple[list[str], str]:
    """事件輸出共通檢查：rc 0、末行 `WATCH_VERDICT=quota action=… vid=<8碼> expires_at=<ISO> n=…`、不含「快完成」。"""
    bad: list[str] = []
    last = next((ln for ln in reversed(text.splitlines()) if ln.startswith("WATCH_VERDICT=")), "")
    m = VERDICT_RE.match(last)
    if rc != 0:
        bad.append(f"{label}：rc 期望 0、實得 {rc}")
    if not m:
        bad.append(f"{label}：末行不合 `WATCH_VERDICT=quota action=… vid=<8 碼> expires_at=<ISO>`：{last!r}")
    else:
        if m.group(1) != want_action:
            bad.append(f"{label}：action 期望 {want_action}、實得 {m.group(1)}（{last!r}）")
        try:
            datetime.fromisoformat(m.group(3))
        except ValueError:
            bad.append(f"{label}：expires_at 不是 ISO 時刻：{m.group(3)!r}")
    if "快完成" in text:
        bad.append(f"{label}：輸出含「快完成」")
    return bad, last


def _event_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if re.match(r"^\[[^\]]+\] quota：", ln)]


def _disposal(text: str) -> str:
    return next((ln for ln in text.splitlines() if ln.startswith("處置：")), "")


@case("RV-QW11", "quotawall", refs=("E2E-QW-11", "REQ-QW-17", "REQ-QW-18", "REQ-QW-29"))
def rv_qw11(ctx: CaseContext) -> None:
    """E2E-QW-11′ (a)：真 `sessionctl watch --poll-sec 2`。(a1) 讀數 65／reset＋150／AGENT_EST_PP=30（同 03′(c)）⇒ 事件前
    `QUOTAWALL_PLAN=stage=nodispatch`、事件文案＝判決行、末行 `action=NODISPATCH vid expires_at`、rc 0；(a2) 重掛同讀數 ⇒ 20 秒內不結束；
    (a3) 讀數 88、reset＋150（> 等待上限）⇒ 再觸發 `action=PARK`、處置列含 `park` 與 `keepwarm`；(a4) 另一沙盒（新閂鎖檔）
    讀數 88、reset＋30（≤ 等待上限）⇒ `action=WAIT_RESET`、處置列含 `keepwarm` 不含 `park`；四者皆不含「快完成」。(b)(c) 見 RV-QW38（`quotawall_watch_wall`）。"""
    bad: list[str] = []
    state: dict = {"axes": None}
    with _rig(ctx, state, EST_PP30) as rig:
        rig.set_reading(65, 150)  # (a1)
        _e, rc, text = rig.watch("a1", 150)
        b, last = _verdict_checks(text, rc, "NODISPATCH", "(a1)")
        bad += b
        plan = parse_plan(text)
        if plan.get("stage") != "nodispatch":
            bad.append(f"(a1) 事件前 QUOTAWALL_PLAN 期望 stage=nodispatch、實得 {plan}（{PLAN_RE.findall(text)[-1:]}）")
        evl = _event_lines(text)
        if len(evl) != 1 or "NODISPATCH" not in evl[0]:
            bad.append(f"(a1) 事件文案須恰一句判決行（含 NODISPATCH）：{evl!r}")
        if "QUOTAWALL_PLAN=" in text and evl and text.index("QUOTAWALL_PLAN=") > text.index(evl[0]):
            bad.append("(a1) QUOTAWALL_PLAN= 行應在事件行之前")
        ended, _rc, t2 = rig.watch("a2", 30)  # (a2) 重掛、讀數不變：30 秒內不結束
        if ended:
            bad.append(f"(a2) 重掛同讀數 30 秒內不該結束（閂鎖應擋同窗同動作）：{t2[-300:]!r}")
        rig.set_reading(88, 150)  # (a3)
        _e, rc, text = rig.watch("a3", 150)
        b, last3 = _verdict_checks(text, rc, "PARK", "(a3)")
        bad += b
        how = _disposal(text)
        if "park" not in how or "keepwarm" not in how:
            bad.append(f"(a3) 處置列須含 park 與 keepwarm：{how!r}")
    with _rig(ctx, state, EST_PP30) as rig_b:  # (a4) 另一個沙盒＝新閂鎖檔
        rig_b.set_reading(88, 30)
        _e, rc, text = rig_b.watch("a4", 150)
        b, last4 = _verdict_checks(text, rc, "WAIT_RESET", "(a4)")
        bad += b
        how = _disposal(text)
        if "keepwarm" not in how or "park" in how:
            bad.append(f"(a4) 處置列須含 keepwarm、不含 park：{how!r}")
    ctx.evidence(f"a1_last={last} a3_last={last3} a4_last={last4}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-11′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw11_a", "(a1) NODISPATCH 判決行／(a2) 重掛不結束／(a3) PARK 含 park+keepwarm／(a4) WAIT_RESET 含 keepwarm 無 park；皆無「快完成」")


@case("RV-QW34", "quotawall", refs=("E2E-QW-34", "REQ-QW-75", "REQ-QW-76", "REQ-QW-77"))
def rv_qw34(ctx: CaseContext) -> None:
    """E2E-QW-34′：reset 固定 now＋120 分（> 等待上限）、c＝15 萬。①讀數 64、N＝0 ⇒ 不觸發；②讀數 80、N＝0 ⇒ 不觸發且無「已達 prepare」；
    ③加掛 1 支在飛子代理、讀數 80 ⇒ `action=NODISPATCH` 觸發一次；④讀數 88 ⇒ `action=PARK` 升級觸發；⑤再加掛 1 支（N 1→2）⇒ 再觸發；
    ⑥重掛、讀數與 N 不變 ⇒ 不觸發。每次事件文案＝判決行（一句）、末行 `WATCH_VERDICT=quota action=… vid=… expires_at=…`、rc 0；
    閂鎖檔 schema `autosdd.watch.quota/3`、列含 `acct`。"""
    bad: list[str] = []
    state: dict = {"axes": None}
    with _rig(ctx, state, {}) as rig:
        for tag, pct in (("1", 64), ("2", 80)):
            rig.set_reading(pct, 120)
            ended, rc, text = rig.watch(f"s{tag}", QUIET_SEC)
            if ended or "WATCH_VERDICT=" in text:
                bad.append(f"({tag}) 讀數 {pct}、N＝0 不該有事件：rc={rc} {text[-300:]!r}")
            if "已達 prepare" in text or "已達prepare" in text:
                bad.append(f"({tag}) 原始讀數 {pct} 未達 prepare，不得出現「已達 prepare」字樣：{text[-300:]!r}")
        rig.add_agent(1)  # ③ N 0→1，讀數不變
        _e, rc, text = rig.watch("s3", 150)
        b, _l = _verdict_checks(text, rc, "NODISPATCH", "(3)")
        bad += b
        evl = _event_lines(text)
        if len(evl) != 1 or "已達 prepare" in text:
            bad.append(f"(3) 事件文案須恰一句判決行、無「已達 prepare」：{evl!r}")
        rig.set_reading(88, 120)  # ④
        _e, rc, text = rig.watch("s4", 150)
        b, _l = _verdict_checks(text, rc, "PARK", "(4)")
        bad += b
        if len(_event_lines(text)) != 1:
            bad.append(f"(4) 事件文案須恰一句判決行：{_event_lines(text)!r}")
        rig.add_agent(2)  # ⑤ N 1→2，動作 ≥ NODISPATCH
        _e, rc, text = rig.watch("s5", 150)
        b, _l = _verdict_checks(text, rc, "PARK", "(5)")
        bad += b
        ended, rc, text = rig.watch("s6", QUIET_SEC)  # ⑥ 重掛、不變
        if ended or "WATCH_VERDICT=" in text:
            bad.append(f"(6) 重掛、讀數與 N 不變不該觸發：rc={rc} {text[-300:]!r}")
        row = rig.latch()
        ctx.evidence(f"latch_row={row}")
        if row.get("schema") != LATCH_SCHEMA:
            bad.append(f"閂鎖檔 schema 期望 {LATCH_SCHEMA}、實得 {row.get('schema')!r}")
        if "acct" not in row:
            bad.append(f"閂鎖列缺 acct 欄：{row}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-34′ 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw34_latch", "①64／②80 不觸發無已達 prepare／③NODISPATCH／④PARK 升級／⑤N 增再觸發／⑥重掛不觸發；閂鎖 schema /3 含 acct")
