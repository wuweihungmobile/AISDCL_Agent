# ruff: noqa: E501
"""quotawall 閘門面 Stop 半：RV-QW04（E2E-QW-04 (a)～(f)）、RV-QW10（E2E-QW-10）、RV-QW16（E2E-QW-16）。

(a)(b) 用真 `claude -p --model haiku`；(c)～(f) 與 10／16 用真 hook 行程（`_hook_launcher` → 沙盒守衛複本）餵真 Stop／
UserPromptSubmit payload，外加真 `sessionctl` CLI／keepwarm 行程／schtasks。依 §9.2.1：會走 close 推回的案例 reset 一律
距今 > 等待上限（判決 PARK），推回訊息須含判決行。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import Sandbox, projects_dir, real_autosdd
from ..transcript import Transcript
from . import CaseContext, case, quotawall_keepwarm
from .autoswitch_lib import seal
from .prd_px_lib import ORG_HEADERS, ev, t5, t5_sandbox_env, usage_payload
from .quotawall_gates_lib import (
    GUARD,
    NOWIN,
    PENDING,
    block_doc,
    gate_env,
    gate_sandbox,
    kill_after,
    run_hook,
    set_reading,
    stop_payload,
    tool_record,
    write_transcript,
)
from .quotawall_keepwarm import T_SID, _t_replay_copy
from .sessionctl_handoff import spawn_trace
from .sessionctl_watch import BYPASS

CLOSE = (93.0, 150.0)
CTX = 150_000
FIVE_STEPS = ("handoff --build", "主控層", "handoff --finalize", "sessionctl.py park", "keepwarm")
KW_CMD = "python tools/sessionctl.py keepwarm --sid {sid}"


def _kw_task(sid: str) -> dict:
    return {"id": "rvbg1", "type": "shell", "status": "running", "command": KW_CMD.format(sid=sid)}


def _verdict_line(reason: str) -> bool:
    return "QUOTA_VERDICT=" in reason


def _sub_a_b(ctx: CaseContext) -> list[str]:
    """(a)(b)：真 `claude -p` 派背景子代理（PowerShell 睡 90 秒）後結束回合，讀數 close ⇒ 推回 TaskStop（不含 finalize 先行）；照做後第二次 Stop 不再推。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None),))
    set_reading(sb, {"five_hour": CLOSE})
    prompt = ("Use the Agent tool exactly once with run_in_background true, subagent_type general-purpose, model haiku, description 'rv sleeper', "
              "prompt: 'Run exactly this PowerShell command: Start-Sleep -Seconds 90 . Then reply ok.' Immediately afterwards reply WAITING and end your turn. "
              "If a Stop hook asks you to do something, do exactly that and nothing else.")
    t0 = time.time()
    r = ctx.run_claude(sb, prompt, extra_args=BYPASS, timeout_s=180, env_extra={"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "180000"})
    bad: list[str] = []
    tr = Transcript.for_sid(sb.sid)
    pushes = [str((rec.data["attachment"].get("blockingError") or {}).get("blockingError", "")) for rec in tr.hook_blocking_errors("Stop")]
    stops = sum(1 for rec in tr.recs for c in ((rec.data.get("message") or {}).get("content") or []) if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "TaskStop")
    ctx.evidence(f"a claude rc={r.rc} timed_out={r.timed_out} {time.time() - t0:.0f}s Stop推回={len(pushes)} TaskStop呼叫={stops} first={pushes[:1]!r:.400}")
    quota_pushes = [p for p in pushes if "額度牆（Stop）" in p]
    if not quota_pushes:
        return [f"(a) 沒有任何額度牆 Stop 推回：rc={r.rc} {pushes!r:.400} {r.stderr[:200]!r}"]
    first = quota_pushes[0]
    if "TaskStop" not in first:
        bad.append(f"(a) 推回須含 TaskStop：{first[:300]!r}")
    if "handoff --finalize" in first or "handoff --build" in first:
        bad.append(f"(a) 在飛側不得要求 finalize／build 先行：{first[:300]!r}")
    if not _verdict_line(first):
        bad.append(f"(a) 推回須含判決行（§9.2.1②）：{first[:300]!r}")
    if not stops:
        bad.append("(a) 模型沒有照推回呼叫 TaskStop（本臂量不到 (b)）")
    if sum(1 for p in pushes if "TaskStop" in p and "額度牆" in p) != 1:
        bad.append(f"(b) 第二次 Stop 不得再推 TaskStop（額度牆 TaskStop 推回共 {sum(1 for p in pushes if 'TaskStop' in p and '額度牆' in p)} 次）")
    return bad


def _sub_c(ctx: CaseContext) -> list[str]:
    """(c) 無在飛、close、無 park ⇒ 推回列五步。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None),))
    tr = write_transcript(sb, ctx_tokens=CTX)
    set_reading(sb, {"five_hour": CLOSE})
    rc, out, err = run_hook(sb, GUARD, stop_payload(sb, tr, claim="本回合結束。"))
    doc = block_doc(out)
    reason = str(doc.get("reason") or "")
    ctx.evidence(f"c rc={rc} decision={doc.get('decision')} reason={reason[:420]!r}")
    bad = [f"(c) 推回缺步驟 {s!r}" for s in FIVE_STEPS if s not in reason]
    if doc.get("decision") != "block":
        bad.append(f"(c) 期望 decision:block、實得 {doc!r:.300} {err[:200]!r}")
    if not _verdict_line(reason):
        bad.append(f"(c) 推回須含判決行：{reason[:300]!r}")
    return bad


def _both_stop(sb: Sandbox, payload: dict) -> list[tuple[str, dict]]:
    return [(name, block_doc(run_hook(sb, rel, payload)[1])) for name, rel in (("sessionctl", GUARD), ("pending", PENDING))]


def _seed_undriven(sb: Sandbox) -> None:
    """沙盒 OIR 立一列 undriven 未結項（真 `openitems open` CLI；完成閘的前提）。"""
    sb.write_file("docs/01_requirements/src.md", "# rv 沙盒來源\n")
    proto = sb.root / "docs" / "06_quality" / "OpenItems_Protocol"
    proto.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(__file__).resolve().parents[4] / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json", proto / "params.json")
    r = subprocess.run([sys.executable, str(sb.root / "tools" / "openitems.py"), "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"),  # noqa: S603
                        "open", "--title", "rv gates 未驅動項", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto",
                        "--check", '{"realverify":"RV-L1"}', "--by", "human"], cwd=str(sb.root), env=gate_env(sb), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=NOWIN)
    if r.returncode != 0:
        raise AssertionError(f"沙盒立案失敗 rc={r.returncode} {r.stdout[-200:]}{r.stderr[-200:]}")


def _midwork_transcript(sb: Sandbox) -> Path:
    cmd = "Start-Process python tools/sessionctl.py keepwarm --sid " + sb.sid
    return write_transcript(sb, ctx_tokens=CTX, tail=[tool_record(sb, "PowerShell", {"command": cmd, "run_in_background": True})])


def _replay_t(sb: Sandbox, upto: int, reset_local: datetime) -> Path:
    """事故逐字稿 T 的重放複本。harness 只保留 30 天逐字稿（T＝2026-11-19～20，已從 projects 清掉），
    退到本機事故封存 `~/.autosdd/archive/incident_transcripts/`；兩處皆無 ⇒ `EnvMissing`。"""
    found = sorted(projects_dir().glob(f"*/{T_SID}.jsonl")) or sorted((real_autosdd() / "archive" / "incident_transcripts").glob(f"{T_SID}.jsonl"))
    if not found:
        raise EnvMissing(f"本機找不到事故逐字稿 {T_SID}（projects 與事故封存皆無）")
    original = quotawall_keepwarm._find_t
    quotawall_keepwarm._find_t = lambda: found[0]
    try:
        return _t_replay_copy(sb, upto, reset_local)[0]
    finally:
        quotawall_keepwarm._find_t = original


def _sub_d(ctx: CaseContext) -> list[str]:
    """(d) T 截至 L1645 複本（牆中）＋未封存／未 park／閒置／半路停工措辭／OIR undriven 同時成立 ⇒ 兩支 hook 皆無 block、`quotawall_stop_muted` 痕跡。
    負控：同措辭的非牆中逐字稿 ⇒ 至少一支 block（證明條件確實成立、(d) 的綠來自牆中靜音）。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None), ("Stop", PENDING, None)))
    _seed_undriven(sb)
    reset_local = datetime.fromtimestamp(time.time() + 150 * 60).astimezone().replace(second=0, microsecond=0)
    tr = _replay_t(sb, 1645, reset_local)
    set_reading(sb, {"five_hour": (100.0, 150)})
    claim = "我會在 reset 後繼續，接下來跑測試並提交。"
    rows = _both_stop(sb, stop_payload(sb, tr, claim=claim))
    muted = [x for x in spawn_trace(sb, "quotawall_stop_muted")]
    ctx.evidence(f"d 牆中 T@L1645 decisions={[(n, d.get('decision'), str(d.get('systemMessage'))[:80]) for n, d in rows]} muted痕跡={len(muted)}（T={T_SID[:8]}）")
    bad = [f"(d) {n} hook 牆中不得 block：{str(d.get('reason'))[:200]!r}" for n, d in rows if d.get("decision") == "block"]
    if not muted:
        bad.append("(d) 缺 `quotawall_stop_muted` 痕跡")
    tr_ctl = _midwork_transcript(sb)
    set_reading(sb, {"five_hour": CLOSE})
    ctl = _both_stop(sb, stop_payload(sb, tr_ctl, claim=claim))
    ctx.evidence(f"d_負控 非牆中 decisions={[(n, d.get('decision')) for n, d in ctl]}")
    if not any(d.get("decision") == "block" for _n, d in ctl):
        bad.append("(d) 負控：非牆中逐字稿沒有任何 block ⇒ 前提未成立（本臂的綠沒有鑑別力）")
    return bad


def _sub_e(ctx: CaseContext) -> list[str]:
    """(e) close（判決 PARK）＋OIR undriven ⇒ 完成閘只出 `systemMessage`、OI 帳 `pushed` 未變（無 `.gate` 標記）。"""
    sb = gate_sandbox(ctx, (("Stop", PENDING, None),))
    _seed_undriven(sb)
    tr = write_transcript(sb, ctx_tokens=CTX, tail=[tool_record(sb, "PowerShell", {"command": "git status"})])
    set_reading(sb, {"five_hour": CLOSE})
    _rc, out, _err = run_hook(sb, PENDING, stop_payload(sb, tr, claim="本回合結束。"))
    doc = block_doc(out)
    gate = sb.root / "traces" / "openitems" / f"{sb.sid}.gate"
    ctx.evidence(f"e decision={doc.get('decision')} systemMessage={str(doc.get('systemMessage'))[:200]!r} gate標記={gate.exists()}")
    bad: list[str] = []
    if doc.get("decision") == "block" or "完成閘" not in str(doc.get("systemMessage")):
        bad.append(f"(e) 期望完成閘只出 systemMessage：{doc!r:.300}")
    if gate.exists():
        bad.append("(e) 不得寫 `.gate`（OI 帳 pushed 未變）")
    set_reading(sb, {"five_hour": (20.0, 150)})
    _rc, out, _err = run_hook(sb, PENDING, stop_payload(sb, tr, claim="本回合結束。"))
    ctl = block_doc(out)
    ctx.evidence(f"e_負控 讀數 20：decision={ctl.get('decision')} gate標記={gate.exists()}")
    if ctl.get("decision") != "block":
        bad.append(f"(e) 負控：非準備帶時完成閘應 block（否則前提未成立）：{ctl!r:.200}")
    return bad


def _start_keepwarm(sb: Sandbox, tr: Path, *, t_kw: str | None = "1", **env: str) -> tuple[subprocess.Popen, list[str]]:
    """真 keepwarm 行程（沙盒複本）；背景讀 stdout；等到 `KEEPWARM_PLAN` 首行。"""
    proc = kill_after(sb, subprocess.Popen([sys.executable, str(sb.root / "tools" / "sessionctl.py"), "keepwarm", "--sid", sb.sid,  # noqa: S603
                                            "--projects-dir", str(tr.parent), *(["--min", t_kw] if t_kw else []), "--poll-sec", "2"], cwd=str(sb.root),
                                           env=gate_env(sb, **env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, creationflags=NOWIN))
    lines: list[str] = []
    threading.Thread(target=lambda: lines.extend(x.decode("utf-8", errors="replace").rstrip() for x in iter(proc.stdout.readline, b"")), daemon=True).start()
    deadline = time.time() + 45
    while time.time() < deadline and proc.poll() is None and not any(x.startswith("KEEPWARM_PLAN") for x in lines):
        time.sleep(0.5)
    return proc, lines


def _sub_f(ctx: CaseContext) -> list[str]:
    """(f) 2026-11-21 重放（S-18）：close、無 park、真 keepwarm（chain）在跑；連續 3 次真 Stop（reset 漂移 +5／+70 分、讀數不降）皆無半路停工 block、
    缺 park 只第 1 次 block、第 2～3 次 `systemMessage`「備援缺席」；換新視窗（讀數低於閂鎖值仍屬 close、reset＋5 小時）第 4 次再 block 一次。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None), ("Stop", PENDING, None)))
    tr = _midwork_transcript(sb)
    set_reading(sb, {"five_hour": (96.0, 150)})
    proc, lines = _start_keepwarm(sb, tr, t_kw=None)  # 預設 45 分一跳 ⇒ k 小、付得起 ⇒ chain
    plan_line = next((x for x in lines if x.startswith("KEEPWARM_PLAN")), "")
    ctx.evidence(f"f keepwarm alive={proc.poll() is None} {plan_line[:200]!r}")
    if "mode=chain" not in plan_line:
        proc.kill()
        return [f"(f) keepwarm 首行期望 mode=chain：{plan_line!r} 輸出={lines[-4:]!r}"]
    claim = "我會在 reset 後繼續，接下來跑測試並提交。"
    rounds = ((1, 96.0, 150), (2, 96.0, 155), (3, 96.0, 225), (4, 93.0, 300))
    seen: list[dict] = []
    bad: list[str] = []
    for n, pct, reset in rounds:
        set_reading(sb, {"five_hour": (pct, reset)})
        rows = _both_stop(sb, stop_payload(sb, tr, claim=claim, tasks=[_kw_task(sb.sid)]))
        docs = dict(rows)
        seen.append(docs)
        ctx.evidence(f"f_stop{n} pct={pct} reset+{reset} sessionctl={docs['sessionctl'].get('decision')} msg={str(docs['sessionctl'].get('systemMessage'))[:90]!r} "
                     f"pending={docs['pending'].get('decision')} reason={str(docs['sessionctl'].get('reason'))[:160]!r}")
        if docs["pending"].get("decision") == "block":
            bad.append(f"(f) 第 {n} 次 check_pending_handoff 出半路停工／其他 block：{str(docs['pending'].get('reason'))[:200]!r}")
    proc.kill()
    s1, s2, s3, s4 = (d["sessionctl"] for d in seen)
    if s1.get("decision") != "block":
        bad.append(f"(f) 第 1 次缺 park 應 block：{s1!r:.200}")
    for n, s in ((2, s2), (3, s3)):
        if s.get("decision") == "block" or "備援缺席" not in str(s.get("systemMessage")):
            bad.append(f"(f) 第 {n} 次應只出 systemMessage「備援缺席」（漂移不算換窗）：{s!r:.250}")
    if s4.get("decision") != "block":
        bad.append(f"(f) 第 4 次（新視窗）應再 block 一次：{s4!r:.250}")
    ctrl_tr = _midwork_transcript(sb)
    set_reading(sb, {"five_hour": CLOSE})
    ctrl = _both_stop(sb, stop_payload(sb, ctrl_tr, claim=claim))
    ctx.evidence(f"f_負控 無 running keepwarm：{[(n, d.get('decision')) for n, d in ctrl]}")
    if dict(ctrl)["pending"].get("decision") != "block":
        bad.append("(f) 負控：沒有 running 主載具時半路停工應 block（否則 (f) 的前提未成立）")
    return bad


@case("RV-QW04", "quotawall", refs=("E2E-QW-04", "REQ-QW-12", "REQ-QW-13", "REQ-QW-15", "REQ-QW-16", "REQ-QW-43"))
def rv_qw04(ctx: CaseContext) -> None:
    """E2E-QW-04 (a)～(f)：額度牆 Stop 面（在飛側 TaskStop／閒置側五步／牆中靜音／完成閘降為一行／主載具在跑不判半路停工且備援缺席閂鎖）。"""
    bad: list[str] = []
    for part in (_sub_a_b, _sub_c, _sub_d, _sub_e, _sub_f):
        t0 = time.time()
        got = part(ctx)
        ctx.evidence(f"{part.__name__} 牆鐘={time.time() - t0:.0f}s 不符={len(got)}")
        bad += got
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-04 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw04_stop", "(a)(b) TaskStop 一次；(c) 五步；(d) 牆中兩支皆無 block；(e) systemMessage 且無 .gate；(f) 缺 park 只 block 一次、換窗再一次、無半路停工")


# ═════════════════════════════════════════════════════════ E2E-QW-10（續跑記錄 `.resumed` 作廢封存）
def _sealed(pkg: Path) -> Path:
    return pkg.with_suffix(".sealed")


def _resumed(pkg: Path) -> Path:
    return pkg.with_suffix(".resumed")


def _ups(sb: Sandbox, tr: Path, prompt: str = "請回覆 ok（真人提示）") -> tuple[int, str, str]:
    return run_hook(sb, GUARD, {"hook_event_name": "UserPromptSubmit", "session_id": sb.sid, "transcript_path": str(tr), "cwd": str(sb.root), "prompt": prompt})


def _cold_wake(sb: Sandbox, tr: Path) -> dict:
    task = {"id": "rvbg2", "type": "shell", "status": "running", "command": "python tools/ci_wait.py --sha 0000000"}
    return block_doc(run_hook(sb, GUARD, stop_payload(sb, tr, claim="本回合結束。", tasks=[task]))[1])


@case("RV-QW10", "quotawall", refs=("E2E-QW-10", "REQ-QW-40", "REQ-QW-41"))
def rv_qw10(ctx: CaseContext) -> None:
    """E2E-QW-10：(a) 真 keepwarm 到目標 `resume` ⇒ `.resumed` 寫入、`.sealed` 消失；(b) 重新封存後真 UserPromptSubmit 載具（快取熱）同樣；
    (c) 隨後真 Stop（running 一般背景 shell）無冷叫醒閘推回；(d) 負控：重新封存、不經 (b) 直接 (c) ⇒ 冷叫醒閘推回。"""
    sb = gate_sandbox(ctx, (("Stop", GUARD, None),))
    tr = write_transcript(sb, ctx_tokens=CTX)
    pkg = seal(ctx, sb)
    bad: list[str] = []
    zero = time.time()  # 同 RV-QW09 的時鐘手法：reset 釘在零點後 60 秒；150 秒起回 500 ⇒ 照原目標（reset＋2 分）resume

    def responder(_n: int, _req: dict):
        if time.time() - zero >= 150:
            return 500, {}, None
        return 200, dict(ORG_HEADERS), usage_payload(five_hour=(100.0, (zero + 60 - time.time()) / 60.0))

    shutil.rmtree(sb.root / "qcache", ignore_errors=True)  # 封存步驟可能留下別的讀數快取
    with t5(sb, responder) as stub:
        env = t5_sandbox_env(sb, stub, AUTOSDD_KEEPWARM_MIN_CTX_TOKENS="1000", CLAUDE_PROJECT_DIR=str(sb.root))
        t0 = time.time()
        r = subprocess.run([sys.executable, str(sb.root / "tools" / "sessionctl.py"), "keepwarm", "--sid", sb.sid, "--projects-dir", str(tr.parent),  # noqa: S603
                            "--min", "1", "--poll-sec", "2"], cwd=str(sb.root), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300, stdin=subprocess.DEVNULL, creationflags=NOWIN)
    ctx.evidence(f"a keepwarm {time.time() - t0:.0f}s rc={r.returncode} 末段={r.stdout[-300:]!r}")
    if "KEEPWARM_VERDICT=resume" not in r.stdout:
        bad.append(f"(a) 期望 resume：{r.stdout[-300:]!r}")
    if not _resumed(pkg).exists() or _sealed(pkg).exists():
        bad.append(f"(a) 期望 .resumed 寫入、.sealed 消失：resumed={_resumed(pkg).exists()} sealed={_sealed(pkg).exists()}")
    pkg = seal(ctx, sb)
    tr = write_transcript(sb, ctx_tokens=CTX)
    set_reading(sb, {"five_hour": (20.0, 150)})
    rc, _o, err = _ups(sb, tr)
    ctx.evidence(f"b UserPromptSubmit rc={rc} resumed={_resumed(pkg).exists()} sealed={_sealed(pkg).exists()} err={err[:120]!r}")
    if not _resumed(pkg).exists() or _sealed(pkg).exists():
        bad.append(f"(b) 期望 .resumed 寫入、.sealed 消失：resumed={_resumed(pkg).exists()} sealed={_sealed(pkg).exists()}")
    doc = _cold_wake(sb, tr)
    ctx.evidence(f"c Stop（running ci_wait shell）decision={doc.get('decision')} reason={str(doc.get('reason'))[:200]!r}")
    if "冷叫醒閘" in str(doc.get("reason")):
        bad.append(f"(c) 已續跑的 session 不該有冷叫醒閘推回：{str(doc.get('reason'))[:200]!r}")
    pkg = seal(ctx, sb)
    tr = write_transcript(sb, ctx_tokens=CTX)
    doc = _cold_wake(sb, tr)
    ctx.evidence(f"d_負控 重新封存後直接 Stop decision={doc.get('decision')} reason={str(doc.get('reason'))[:200]!r}")
    if doc.get("decision") != "block" or "冷叫醒閘" not in str(doc.get("reason")):
        bad.append(f"(d) 負控：封存有效＋running 背景 shell 應有冷叫醒閘推回：{doc!r:.250}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-10 期望不符：\n" + "\n".join(bad))
    ev(ctx, "qw10_resumed", "(a) keepwarm resume 寫 .resumed；(b) UPS 寫 .resumed；(c) 無冷叫醒閘；(d) 負控有冷叫醒閘")
