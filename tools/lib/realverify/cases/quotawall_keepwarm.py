# ruff: noqa: E501
"""quotawall 家族 B3 棒（keepwarm 牆內行為族）：RV-QW33（E2E-QW-33 ping 實測 Δ）、RV-QW02（E2E-QW-02 事故逐字稿重放）、
RV-QW09（E2E-QW-09 defer／提前重置）。

載具：沙盒＋T5 端點替身（讀數隨**時鐘**變：`_Clock` 以案例開始時刻為零點）＋真 `sessionctl keepwarm` 行程（`--poll-sec 2`）。
在飛子代理用沙盒 `<sid>/subagents/` 的合成逐字稿＋meta（roster 可見，不起真 claude、不花 token）。
期望照 TCS E2E-QW-02／09／33 原文；產品與期望不符＝如實 FAIL，不放寬。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from ..driver import EnvMissing
from ..sandbox import REPO, Sandbox, projects_dir, real_autosdd, slug_of
from . import CaseContext, case
from .autoswitch_hand import (
    quotawall_schema,  # REQ-QW-63 欄名常數；經存量檔間接取用（套件邊界鎖，同 983e8560）
)
from .prd_px_lib import ORG_HEADERS, ev, t5, t5_sandbox_env, usage_payload
from .quotawall_plan import LOW_MIN_CTX, PLAN_RE, SESSIONCTL, parse_plan, run_cli
from .sideeffect_lib import synth_transcript

CTX_TOKENS = 150_000
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SKEW_S = 120.0  # HALT_RESET_SKEW_SECONDS（reset＋s 的 s）
T_SID = "4a45bc75-afdb-4e86-82de-be508230e99b"  # 事故逐字稿 T（2026-11-19～20 真本機）
T_CUT_LINE = 926


class _Clock:
    """替身讀數＝時鐘函式：`fn(t_since_zero_s) -> {kind: (pct, 距 reset 分鐘)} | None（500）`。"""

    def __init__(self) -> None:
        self.zero = time.time()
        self.fn = lambda _t: None

    def since(self) -> float:
        return time.time() - self.zero

    def responder(self):
        def respond(_n: int, _req: dict):
            axes = self.fn(self.since())
            return (500, {}, None) if axes is None else (200, dict(ORG_HEADERS), usage_payload(**axes))
        return respond

    def reset_in(self, abs_s: float) -> float:
        """絕對時刻（零點後 abs_s 秒）距現在幾分鐘（供替身把 reset 釘成固定時刻）。"""
        return (self.zero + abs_s - time.time()) / 60.0


class _Kw:
    """一支真 keepwarm 行程；背景執行緒逐行收輸出並打時戳（`lines`＝[(零點後秒, 行)]）。"""

    def __init__(self, sb: Sandbox, env: dict, tr_dir: Path, clock: _Clock, *args: str) -> None:
        self.clock, self.lines = clock, []
        self.proc = popen_into(sb.procs,  # noqa: S603
            [sys.executable, str(SESSIONCTL), "keepwarm", "--sid", sb.sid, "--projects-dir", str(tr_dir), "--poll-sec", "2", *args],
            cwd=str(sb.root), env={**env, "CLAUDE_PROJECT_DIR": str(sb.root)}, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN)
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()

    def _pump(self) -> None:
        for raw in iter(self.proc.stdout.readline, b""):
            self.lines.append((self.clock.since(), raw.decode("utf-8", errors="replace").rstrip()))

    def wait_end(self, deadline_s: float) -> bool:
        """等到零點後 `deadline_s` 秒；回行程是否已結束（逾時不殺，由呼叫端決定）。"""
        while self.proc.poll() is None and self.clock.since() < deadline_s:
            time.sleep(1.0)
        self._t.join(timeout=5)
        return self.proc.poll() is not None

    def text(self) -> str:
        return "\n".join(line for _, line in self.lines)

    def find(self, prefix: str) -> tuple[float, str] | None:
        return next(((t, ln) for t, ln in self.lines if ln.startswith(prefix)), None)

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()


def _traces(sb: Sandbox, event: str) -> list[dict]:
    path = sb.root / "traces" / "autosdd_session_switch.jsonl"
    rows = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(ln)
            except ValueError:
                continue
            if row.get("event") == event:
                rows.append(row)
    return rows


def _ledger(sb: Sandbox) -> dict:
    p = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _last_verdict(text: str) -> str:
    return next((ln for ln in reversed(text.splitlines()) if ln.startswith("KEEPWARM_VERDICT=")), "")


def _fresh_cache(sb: Sandbox) -> None:
    shutil.rmtree(sb.root / "qcache", ignore_errors=True)  # 每步讀數須現取（同 quotawall_plan／quotawall_stale 的手法）


# ═════════════════════════════════════════════════════════ E2E-QW-33（ping 實測 Δ：在飛區間不入帳、MIN_CLEAN_SAMPLES、離群）
def _add_agent(tr: Path, sid: str) -> list[Path]:
    """roster 加掛一支在飛子代理（合成逐字稿＋meta、無 finished；同 quotawall_watch 的手法）。回建立的檔（供撤除）。"""
    sub = tr.parent / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    use = {"input_tokens": 1, "cache_read_input_tokens": 40_000, "cache_creation_input_tokens": 0, "output_tokens": 5}
    rec = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(), "message": {"id": "rv-qw33-0", "stop_reason": "tool_use", "usage": use}}
    log, meta = sub / "agent-rvqw33x0.jsonl", sub / "agent-rvqw33x0.meta.json"
    log.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    meta.write_text(json.dumps({"agentType": "general-purpose", "description": "rv qw33 agent"}), encoding="utf-8")
    return [log, meta]


@case("RV-QW33", "quotawall", refs=("E2E-QW-33", "REQ-QW-73", "REQ-QW-74"))
def rv_qw33(ctx: CaseContext) -> None:
    """E2E-QW-33：真 keepwarm 行程逐次叫醒（`--min 1`、逐字稿老 ⇒ 立即到期＝縮時），替身讀數單調升且 reset 固定（同窗）。
    R1 基準；R2 區間內有在飛子代理（合成）⇒ Δ 不入帳、痕跡 `clean=false`；撤代理後 R3 仍不乾淨（上一端點有在飛）；R4、R5 乾淨 ⇒ 2 筆，
    `quotawall` 的 `ping_pp_src`≠measured；R6 第 3 筆乾淨 ⇒ `measured`；R7 Δ 離群 ⇒ 痕跡 `ping_cost_outlier`、`ping_pp_src` 回 scaled。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=3600)
    clock = _Clock()
    pcts: dict = {"v": 40.0}
    reset_abs = 150 * 60.0  # 同一視窗：reset 釘在零點後 150 分
    clock.fn = lambda _t: {"five_hour": (pcts["v"], clock.reset_in(reset_abs))}
    bad: list[str] = []

    def ping_round(tag: str, pct: float) -> str:
        pcts["v"] = pct
        _fresh_cache(sb)
        kw = _Kw(sb, env, tr.parent, clock, "--min", "1")
        if not kw.wait_end(clock.since() + 90):
            kw.kill()
            bad.append(f"{tag} keepwarm 90 秒內未結束")
        out = kw.text()
        ctx.evidence(f"{tag}_keepwarm pct={pct} 末段={out[-300:]!r}")
        if "KEEPWARM_VERDICT=ping" not in out:
            bad.append(f"{tag} 期望判決 ping、實得 {_last_verdict(out)!r}（{out[-200:]!r}）")
        return out

    def plan_src() -> str:
        _fresh_cache(sb)
        q = run_cli(sb, env, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr.parent))
        plan = parse_plan(q.stdout)
        ctx.evidence(f"plan rc={q.returncode} ping_pp={plan.get('ping_pp')} ping_pp_src={plan.get('ping_pp_src')} {PLAN_RE.findall(q.stdout)[-1:]}")
        return plan.get("ping_pp_src", "")

    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        ping_round("r1", 40.0)
        files = _add_agent(tr, sb.sid)
        ping_round("r2_inflight", 46.0)
        for f in files:
            f.unlink(missing_ok=True)
        ping_round("r3_after_agent", 46.5)
        ping_round("r4_clean", 47.5)
        ping_round("r5_clean", 48.5)
        src2 = plan_src()
        ping_round("r6_clean", 49.5)
        led6 = _ledger(sb)
        src3 = plan_src()
        ping_round("r7_outlier", 59.5)
        led7 = _ledger(sb)
        src4 = plan_src()
    costs = [(r.get("delta"), r.get("clean")) for r in _traces(sb, "keepwarm_ping_cost")]
    ctx.evidence(f"ping_cost_traces(delta,clean)={costs}")
    ctx.evidence(f"ledger_after_r6={led6}")
    ctx.evidence(f"ledger_after_r7={led7}")
    outliers = _traces(sb, "ping_cost_outlier")
    ctx.evidence(f"ping_cost_outlier_traces={outliers}")
    clean_flags = [c for _d, c in costs]
    if clean_flags[:1] != [False]:
        bad.append(f"R2（區間內有在飛代理）的 Δ 痕跡期望 clean=false、實得 {costs[:1]}")
    if clean_flags != [False, False, True, True, True, True]:
        bad.append(f"各筆 Δ 的 clean 旗標期望 [F,F,T,T,T,T]（R2 在飛、R3 上端點在飛、R4～R7 乾淨）、實得 {clean_flags}")
    costs6 = quotawall_schema.ping_costs(led6) if led6 else []
    if len(costs6) != 3:
        bad.append(f"R6 後帳上乾淨樣本期望 3 筆（在飛區間 Δ 不入帳）、實得 {costs6}")
    if src2 == "measured":
        bad.append(f"乾淨 < 3 筆時 ping_pp 來源不得為 measured、實得 {src2!r}")
    if src3 != "measured":
        bad.append(f"≥3 筆乾淨且合理時 ping_pp 來源期望 measured、實得 {src3!r}")
    if not outliers:
        bad.append("離群一筆後期望痕跡 ping_cost_outlier、實得無")
    if src4 == "measured":
        bad.append(f"離群時 ping_pp 來源不得為 measured（整批改採縮放值）、實得 {src4!r}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-33 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw33_clean_flags", f"{clean_flags}；src 2筆={src2}／3筆={src3}／離群後={src4}；outlier 痕跡 {len(outliers)} 列")


# ═════════════════════════════════════════════════════════ E2E-QW-02（事故逐字稿 T 截至 L926 重放＋全檔 census）
WALL_CLOCK_TEXT = "resets 5:40am (Asia/Taipei)"  # T 的牆通知自報的續接鐘點（本機時區絕對鐘點；時戳平移後不再對得上現在）
CUT_CLOCK_TEXT = "continuing automatically at 5:40am"  # L858 切斷通知自報的續接鐘點（同上，一併改寫）


def _find_t() -> Path:
    # 先找 ~/.claude/projects；harness 清掉舊逐字稿後退到主控歸檔（~/.autosdd/archive/incident_transcripts/）
    kept = real_autosdd("archive", "incident_transcripts", f"{T_SID}.jsonl")
    found = sorted(projects_dir().glob(f"*/{T_SID}.jsonl")) or ([kept] if kept.is_file() else [])
    if not found:
        raise EnvMissing(f"事故逐字稿 {T_SID} 不在 {kept} 也不在 ~/.claude/projects（E2E-QW-02 重放要它）")
    return found[0]


def _iso_z(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _t_replay_copy(sb: Sandbox, upto: int, reset_local: datetime) -> tuple[Path, str]:
    """T 的前 `upto` 行複本放沙盒 slug：每筆頂層 `timestamp` 統一平移，使末筆＝現在－20 秒（保持間隔）；`sessionId` 換成沙盒 sid；
    牆通知自報的續接鐘點 `resets 5:40am` 改寫為 `reset_local` 的鐘點（案例自有的時間操作：平移後原鐘點會落在明天，與替身 reset 對不上；記入證據檔）。"""
    hhmm = reset_local.strftime('%I:%M%p').lstrip('0').lower()
    clock_txt = f"resets {hhmm} (Asia/Taipei)"
    raw = _find_t().read_text(encoding="utf-8", errors="replace")
    rows = raw.replace(WALL_CLOCK_TEXT, clock_txt).replace(CUT_CLOCK_TEXT, f"continuing automatically at {hhmm}").split("\n")[:upto]
    recs = [json.loads(r) for r in rows if r.strip()]
    stamps = [quotawall_schema.parse_epoch(r.get("timestamp")) for r in recs if r.get("timestamp")]
    shift = (time.time() - 20) - max(s for s in stamps if s is not None)
    for rec in recs:
        at = quotawall_schema.parse_epoch(rec.get("timestamp")) if rec.get("timestamp") else None
        if at is not None:
            rec["timestamp"] = _iso_z(at + shift)
        if "sessionId" in rec:
            rec["sessionId"] = sb.sid
    proj = projects_dir() / slug_of(sb.root)
    proj.mkdir(parents=True, exist_ok=True)
    path = proj / f"{sb.sid}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8", newline="\n")
    return path, clock_txt


def _wall_source_by_req_qw_05(path: Path) -> str:
    """最後一筆切斷通知之後沒有任何真 usage（主鏈、非 `<synthetic>`）⇒ `cut`，否則 `synthetic`（案例自己的判讀）。"""
    after_cut = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("{"):
            continue
        rec = json.loads(line)
        if rec.get("type") == "system" and "continuing automatically at" in str(rec.get("content")):
            after_cut = False
        msg = rec.get("message")
        if after_cut is False and not rec.get("isSidechain") and isinstance(msg, dict) and msg.get("usage") and msg.get("model") != "<synthetic>":
            after_cut = True
    return "cut" if after_cut is False else "synthetic"


def _census(ctx: CaseContext, sb: Sandbox, base: Path, tag: str) -> str:
    r = subprocess.run([sys.executable, str(REPO / "tools" / "probe" / "waste_census.py"), "--switch-metrics", "--base", str(base),  # noqa: S603
                        "--since-days", "400", "--trace-file", str(sb.root / "traces" / "autosdd_session_switch.jsonl")],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, creationflags=NOWIN)
    ctx.check(r.returncode == 0, f"{tag} waste_census rc={r.returncode} {r.stderr[-200:]}")
    return r.stdout


def _mk(out: str, key: str) -> tuple[int, int]:
    m = re.search(rf"{key} [^\n]*?：(\d+) 件／([\d,]+) tok", out)
    if not m:
        raise AssertionError(f"census 輸出沒有 {key} 列：{out[:300]!r}")
    return int(m[1]), int(m[2].replace(",", ""))


@case("RV-QW02", "quotawall", refs=("E2E-QW-02", "REQ-QW-05", "REQ-QW-24", "REQ-QW-50"))
def rv_qw02(ctx: CaseContext) -> None:
    """E2E-QW-02：T 截至 L926 複本（時戳平移到現在）放沙盒，替身 five_hour 100％、reset＝現在＋4 分，真 `keepwarm --min 1`：
    reset＋2 分前不結束（每分鐘記行程存活）、結束 `KEEPWARM_VERDICT=resume`、保溫帳位元組不變；再對 T 全檔複本真跑
    `waste_census --switch-metrics`：M-K7＝2 件 486,057 tok；M-K1 不含 L935／L1665（截斷對照：逐字稿多收 L935 或 L1665 一行，
    M-K7 恰多一件、M-K1 不動）。"""
    sb = ctx.sandbox(probe_hooks=False)
    clock = _Clock()
    reset_local = (datetime.now().astimezone() + timedelta(minutes=4)).replace(second=0, microsecond=0) + timedelta(minutes=1)  # 牆通知只有分鐘解析度：取 ≥ 現在＋4 分的整分
    reset_abs = reset_local.timestamp() - clock.zero
    tr, clock_txt = _t_replay_copy(sb, T_CUT_LINE, reset_local)
    ctx.evidence(f"replay 複本：牆通知鐘點改寫 {WALL_CLOCK_TEXT!r} -> {clock_txt!r}；替身 reset＝零點後 {reset_abs:.0f} 秒（{reset_local.isoformat(timespec='seconds')}）；到點後換新窗（10％、reset＋5 小時）")
    clock.fn = lambda t: {"five_hour": (100.0, clock.reset_in(reset_abs))} if t < reset_abs else {"five_hour": (10.0, clock.reset_in(reset_abs + 5 * 3600))}
    led_path = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    before = led_path.read_bytes() if led_path.is_file() else None
    bad: list[str] = []
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw = _Kw(sb, env, tr.parent, clock, "--min", "1")
        alive: list[tuple[int, bool]] = []
        in_wall: list[bytes | None] = []  # 牆內（reset＋s 之前）每分鐘取樣的保溫帳位元組
        for minute in range(1, 9):
            while clock.since() < minute * 60 and kw.proc.poll() is None:
                time.sleep(1.0)
            if clock.since() < reset_abs + SKEW_S - 5:
                in_wall.append(led_path.read_bytes() if led_path.is_file() else None)
            alive.append((minute, kw.proc.poll() is None))
            if kw.proc.poll() is not None:
                break
        ended = kw.wait_end(reset_abs + SKEW_S + 90)
        end_at = clock.since()
        if not ended:
            kw.kill()
    out = kw.text()
    ctx.evidence(f"keepwarm 每分鐘行程存活={alive} 結束於零點後 {end_at:.0f} 秒（reset＋s＝{reset_abs + SKEW_S:.0f} 秒）輸出={out[-500:]!r}")
    after = led_path.read_bytes() if led_path.is_file() else None
    ctx.evidence(f"ledger before={before!r} after={after!r}")
    if end_at < reset_abs + SKEW_S - 5:
        bad.append(f"keepwarm 在 reset＋2 分前就結束（存活表 {alive}、結束於 {end_at:.0f} 秒 < {reset_abs + SKEW_S:.0f}）")
    if _last_verdict(out) != "KEEPWARM_VERDICT=resume":
        bad.append(f"期望末行 KEEPWARM_VERDICT=resume、實得 {_last_verdict(out)!r}")
    if any(b != before for b in in_wall):  # REQ-QW-24：牆內不得 record_ping（MU-QW-05）
        bad.append(f"牆內保溫帳位元組應不變、實得 before={before!r} 取樣={in_wall!r}")
    # reset 邊界之後只允許 REQ-QW-65（r7，晚於 §4 本列）的「視窗翻新歸零」：pings＝0、無 last_ping、無乾淨樣本
    led_after = _ledger(sb)
    if after != before and (led_after.get("pings") != 0 or quotawall_schema.ping_costs(led_after) or quotawall_schema.last_ping(led_after)):
        bad.append(f"reset 後保溫帳只能是歸零帳（REQ-QW-65）、實得 {led_after}")
    ctx.evidence(f"traces(keepwarm_verdict)={_traces(sb, 'keepwarm_verdict')}")
    all_rows = [json.loads(ln) for ln in (sb.root / "traces" / "autosdd_session_switch.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()] \
        if (sb.root / "traces" / "autosdd_session_switch.jsonl").is_file() else []
    # 牆來源的期望由複本資料依 REQ-QW-05 獨立推得，不照抄 §4 的字面 cut：事故檔在 L858 切斷通知之後
    # 還有真 usage（收尾回合），條件①不成立 ⇒ 由條件② synthetic 判牆
    want = _wall_source_by_req_qw_05(tr)
    walls = [r.get("source") for r in all_rows if r.get("event") == "keepwarm_wall"]
    ctx.evidence(f"REQ-QW-05 依複本推得牆來源={want}；keepwarm_wall 痕跡={walls}")
    if walls != [want]:
        bad.append(f"期望 keepwarm_wall 痕跡恰一列 source={want}、實得 {walls}")
    # ── census：T 全檔複本（時戳不動）；M-K1 是否含牆後重寫用「截斷對照」證
    base = sb.root / "census_base"
    base.mkdir(exist_ok=True)
    rows = _find_t().read_text(encoding="utf-8", errors="replace").split("\n")

    def census_upto(n: int | None, tag: str) -> tuple[tuple[int, int], tuple[int, int]]:
        folder = base / tag
        folder.mkdir(exist_ok=True)
        (folder / f"{T_SID}.jsonl").write_text("\n".join(rows if n is None else rows[:n]) + "\n", encoding="utf-8", newline="\n")
        o = _census(ctx, sb, folder, tag)
        return _mk(o, "M-K7"), _mk(o, "M-K1")

    k7, k1 = census_upto(None, "full")
    ctx.evidence(f"census 全檔 M-K7={k7} M-K1={k1}")
    if k7 != (2, 486_057):
        bad.append(f"M-K7 期望 2 件 486,057 tok、實得 {k7}")
    for line_no in (935, 1665):
        k7_a, k1_a = census_upto(line_no - 1, f"upto{line_no - 1}")
        k7_b, k1_b = census_upto(line_no, f"upto{line_no}")
        ctx.evidence(f"census L{line_no - 1}→L{line_no}：M-K7 {k7_a}→{k7_b}、M-K1 {k1_a}→{k1_b}")
        if k7_b[0] - k7_a[0] != 1 or k1_b != k1_a:
            bad.append(f"L{line_no} 應只計入 M-K7（+1 件）而不動 M-K1：M-K7 {k7_a}→{k7_b}、M-K1 {k1_a}→{k1_b}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-02 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw02_replay", f"keepwarm 於 {end_at:.0f}s 結束（resume）、帳不變；M-K7={k7}、M-K1={k1}；L935／L1665 只入 M-K7")


# ═════════════════════════════════════════════════════════ E2E-QW-09（牆內 defer；(defer)＋500 兩個變體。(c)(d)(e) 見案例說明）
#: 零點後幾秒重置。目標＝它＋s（120 秒）＝195 秒，要大於補量名額的壽命（180 秒，每窗只准量一次）：原本 60＋120 剛好等於 180，
#: 起跑快一秒，到點時名額就還沒到期、量不到新讀數，案例便隨機變紅（2026-12-31 RV-QW09）。
_SINGLE_RESET_S = 75.0


def _single_variant(ctx: CaseContext, at_target, wait_s: float) -> dict:
    """真 keepwarm（single，目標＝零點後 `_SINGLE_RESET_S`＋s）；零點後 150 秒起替身讀數由 `at_target(t, clock)` 給。回結果字典。"""
    sb = ctx.sandbox(probe_hooks=False)
    tr = synth_transcript(sb, ctx_tokens=CTX_TOKENS, age_s=30)
    clock = _Clock()
    clock.fn = lambda t: {"five_hour": (100.0, clock.reset_in(_SINGLE_RESET_S))} if t < 150 else at_target(t, clock)
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw = _Kw(sb, env, tr.parent, clock)
        ended = kw.wait_end(wait_s)
        end_at = clock.since()
        kw.kill()
    out = kw.text()
    return {"sb": sb, "ended": ended, "end_at": end_at, "out": out, "defer": kw.find("KEEPWARM_DEFER"), "target": _SINGLE_RESET_S + SKEW_S,
            "defer_traces": _traces(sb, "keepwarm_defer")}


@case("RV-QW09", "quotawall", refs=("E2E-QW-09", "REQ-QW-26"))
def rv_qw09(ctx: CaseContext) -> None:
    """E2E-QW-09 前兩變體（真 keepwarm single，目標＝零點後約 3 分）：(defer) 替身在目標時刻回 100％＋reset＝零點後 5 分 ⇒ `KEEPWARM_DEFER` 一行、
    痕跡 `keepwarm_defer`、在新 reset＋2 分才 `resume`；(500) 第二變體在目標時刻回 500 ⇒ 照原目標 `resume`、無 defer。
    (c) 提前重置與 (e) 反例見 `quotawall_keepwarm_early`（兩支真行程＝主控重掛；參數照 29(c)′ 先例）。(d) park 變體與 (e) 末段「原目標 resume」見 RV-QW37。"""
    bad: list[str] = []
    new_reset = 300.0
    # 替身照 TCS 原文只給「目標時刻 100％＋reset＝零點後 5 分」，之後不換新窗（換窗會在 defer 輪觸發 S-19 提前重置，屬 (c) 的範圍；第 1 次真跑 362 秒即 early resume）
    d = _single_variant(ctx, lambda _t, c: {"five_hour": (100.0, c.reset_in(new_reset))}, new_reset + SKEW_S + 100)
    ctx.evidence(f"defer 結束於 {d['end_at']:.0f} 秒（原目標 {d['target']:.0f}、新目標 {new_reset + SKEW_S:.0f}）DEFER={d['defer']} 輸出={d['out'][-400:]!r} 痕跡={len(d['defer_traces'])} 列")
    if not d["ended"] or _last_verdict(d["out"]) != "KEEPWARM_VERDICT=resume":
        bad.append(f"(defer) 期望 resume 且行程自己結束、實得 ended={d['ended']} {_last_verdict(d['out'])!r}")
    if d["defer"] is None or len(d["defer_traces"]) != 1:
        bad.append(f"(defer) 期望一行 KEEPWARM_DEFER 與一列 keepwarm_defer 痕跡、實得 {d['defer']}／{len(d['defer_traces'])} 列")
    if d["end_at"] < new_reset + SKEW_S - 5:
        bad.append(f"(defer) 在新 reset＋2 分前就結束（{d['end_at']:.0f} < {new_reset + SKEW_S:.0f}）")
    e = _single_variant(ctx, lambda _t, _c: None, 180 + SKEW_S + 100)
    ctx.evidence(f"500 結束於 {e['end_at']:.0f} 秒（原目標 {e['target']:.0f}）輸出={e['out'][-300:]!r} defer 痕跡={len(e['defer_traces'])} 列")
    if not e["ended"] or _last_verdict(e["out"]) != "KEEPWARM_VERDICT=resume" or abs(e["end_at"] - e["target"]) > 40:
        bad.append(f"(500) 期望照原目標（{e['target']:.0f} 秒）resume、實得 ended={e['ended']} 於 {e['end_at']:.0f} 秒 {_last_verdict(e['out'])!r}")
    if e["defer_traces"] or "KEEPWARM_DEFER" in e["out"]:
        bad.append("(500) 不得有 defer")
    from .quotawall_keepwarm_early import (
        early_variants,  # noqa: PLC0415 — 拆檔（LOC 分級）；該檔回頭 import 本檔
    )
    bad += early_variants(ctx)
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-09 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw09_defer_500", f"defer：{d['end_at']:.0f}s resume（DEFER 一行、痕跡一列）；500：{e['end_at']:.0f}s 照原目標 resume")
