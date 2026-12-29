# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""autoswitch 家族（五）：封存交棒完成閘（REQ-AS-16／17；E2E-AS-22～31；DEF-200-703／OI-20261206-002）。

載具：沙盒內逐位元組複本的真 `sessionctl_guard.py`／`check_pending_handoff.py` hook 行程、真 `sessionctl.py` CLI、
真 detached worker（`handoff --spawn --origin stop_fallback`）。逐字稿為合成（AS-22 用凍結的 75c537aa 真逐字稿 fixture），
不開真 `claude`、不燒額度；沙盒目標的 worker 經副作用隔離圍籬（`sandbox_real_exe`／`sandbox_no_lease`）**必拒絕**，
所以 worker 的「失敗鏈」是真行程真痕跡；「成功鏈」另以同一條 worker 指令加 `--claude <假替身>` 再跑一次（替身只建逐字稿檔、
絕不開真互動視窗）。hook 無法注入的縫（平台、額度牆）以沙盒複本的 python 子行程呼叫真函式，報告中逐案標明。
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from lib.sessionctl import quotawall_schema, switchexec

from .. import fakeclaude
from ..sandbox import REPO, Sandbox, projects_dir, slug_of
from . import CaseContext, case
from .autoswitch_hand import _BG_TASK, _kill_spawned, _py
from .autoswitch_lib import QUIET, run_hook
from .quotawall_park_window import MainWindows
from .sessionctl_handoff import (
    _git,
    fill_main_layer,
    finalize_reconciled,
    handoff_dir,
    install_sessionctl,
    run_cli,
    sc_env,
    spawn_trace,
    wait_for,
)
from .sideeffect_lib import synth_transcript

FIX = REPO / "tools" / "tests" / "fixtures" / "autoswitch" / "stop-origin-75c537aa" / "transcript.jsonl"
FIX_SID = "75c537aa-b413-491b-87eb-44a998fdaf65"
FIX_STAMP = "2026-12-06T18:03:27.652394+08:00"
K1_TEXT = "請決定。\n--- 以下不計入核心區 ---\n其餘說明"


class Scene:
    """已封存、無背景任務、工作樹乾淨的標準現場（每案只改動一個條件）。"""

    def __init__(self, sb: Sandbox, env: dict, sid: str, tp: Path, pkg: Path) -> None:
        self.sb, self.env, self.sid, self.tp, self.pkg = sb, env, sid, tp, pkg

    def payload(self, event: str = "Stop", **extra) -> dict:
        return {"hook_event_name": event, "session_id": self.sid, "transcript_path": str(self.tp),
                "cwd": str(self.sb.root), "background_tasks": [], **extra}

    def stop(self, *, env: dict | None = None, **extra) -> tuple[int, dict | None, str]:
        rc, out, err = run_hook(self.sb, {**self.env, **(env or {})}, self.payload(**extra))
        doc = json.loads(out) if out.strip().startswith("{") else None
        return rc, doc, err

    def rows(self) -> list[dict]:
        return [r for r in spawn_trace(self.sb, "switch_exec") if r.get("point") == "stop_fallback"]

    def outcomes(self) -> list[tuple[str, str]]:
        return [(str(r.get("outcome")), str(r.get("why"))) for r in self.rows()]

    def append(self, rec: dict) -> None:
        with self.tp.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"sessionId": self.sid, "uuid": str(uuid.uuid4()), "timestamp": _now(), **rec}, ensure_ascii=False) + "\n")

    def clear_trace(self) -> None:
        (self.sb.root / "traces" / "autosdd_session_switch.jsonl").write_text("", encoding="utf-8")

    def assess(self, env_extra: dict | None = None, body: str = "") -> dict:
        """沙盒複本真函式 `sealhandover.assess`（純判準，不寫檔）；`body` 可改寫呼叫引數。"""
        p = json.dumps(json.dumps(self.payload()))
        out = _py(self.sb, {**self.env, **(env_extra or {})},
                  "import json,os; from lib.sessionctl import sealhandover as s; "
                  f"a=s.assess(json.loads({p}), os.environ{body}); print(json.dumps([a.kind,a.why,a.origin]))")
        return json.loads(out.strip().splitlines()[-1])


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def scene(ctx: CaseContext, *, fixture: bool = False, sealed: bool = True, pre: dict | None = None, **env: str) -> Scene:
    sb = ctx.sandbox()
    sb.write_file("notes.txt", "alpha\n")
    install_sessionctl(sb)
    e = sc_env(sb, **{**QUIET, **env})
    sid = FIX_SID if fixture else sb.sid
    proj = projects_dir() / slug_of(sb.root)
    proj.mkdir(parents=True, exist_ok=True)
    tp = proj / f"{sid}.jsonl"
    if fixture:
        shutil.copyfile(FIX, tp)
    else:
        tp = synth_transcript(sb, ctx_tokens=20_000, age_s=600)
    sc = Scene(sb, e, sid, tp, handoff_dir(sb))
    if pre:  # 封存「之前」就在逐字稿裡的記錄（之後才有的非唯讀工作會使封存失效）
        sc.append(pre)
    if not sealed:
        return sc
    rc, out, err = run_cli(sb, "handoff", "--build", "--session-id", sid, env_extra=QUIET)
    ctx.check(rc == 0, f"handoff --build rc={rc} {out[:200]} {err[:200]}")
    sc.pkg = next(iter(sorted(handoff_dir(sb).glob(f"{sid}_*.md"))), None)
    ctx.check(sc.pkg is not None, "沒有交接包")
    fill_main_layer(sc.pkg)
    if fixture:  # 凍結逐字稿帶 4 則真人提示，主控層須逐則對帳（finalize 只點名缺節時不會補）
        with sc.pkg.open('a', encoding='utf-8', newline='\n') as f:
            f.write('\n\n## 提示對帳\n' + '\n'.join(f'#{i} 已答 realverify 重放，無實際工作' for i in range(1, 5)) + '\n')
    rc, out, err = finalize_reconciled(sb, sc.pkg)
    ctx.check(rc == 0 and sc.pkg.with_suffix(".sealed").is_file(), f"finalize rc={rc} " + (out + err)[:900].replace(chr(10), " | "))
    if fixture:
        sc.pkg.with_suffix(".sealed").write_text(FIX_STAMP + "\n", encoding="utf-8")
        due = sb.root / "traces" / "switch" / f"{sid}.switch_due"
        due.parent.mkdir(parents=True, exist_ok=True)
        due.write_text(json.dumps({"origin": "stop"}), encoding="utf-8")
    return sc


def _worker_failed(sc: Scene, n: int = 1) -> list[dict]:
    """等真 detached worker 結束並落 `worker_failed`（沙盒圍籬拒絕＝rc≠0）；回這些列。"""
    got = wait_for(lambda: [r for r in sc.rows() if r.get("outcome") == "worker_failed"] if len([r for r in sc.rows() if r.get("outcome") == "worker_failed"]) >= n else None, 90, 1.5)
    return got or []


def _spawning(sc: Scene) -> list[dict]:
    return spawn_trace(sc.sb, quotawall_schema.EV_SPAWNING)


# ───────────────────────────────────────────────────────────── AS-22／23／24
@case("RV-AS22", "autoswitch", refs=("E2E-AS-22", "REQ-AS-16"))
def rv_as22(ctx: CaseContext) -> None:
    """75c537aa 重放：真逐字稿 fixture＋真封存戳＋`switch_due={"origin":"stop"}` ⇒ 真 Stop hook 行程 spawn（rc0、不 block、
    痕跡 stop_fallback／spawned origin=stop＋session_switch_spawning attempt=1）；真 detached worker 被沙盒圍籬拒絕留下
    worker_failed；同一 worker 指令加 `--claude` 替身 ⇒ session_switch_spawned ok。負控：移除 `.sealed` ⇒ 同一 hook 零痕跡
    （舊碼對 origin≠dispatch 也是零痕跡，即事故本身；有無封存是 spawn 的唯一差別）。"""
    sc = scene(ctx, fixture=True)
    try:
        neg = sc.pkg.with_suffix(".sealed")
        keep = neg.read_text(encoding="utf-8")
        neg.unlink()
        rc, doc, err = sc.stop()
        ctx.check(rc == 0 and not sc.rows() and not _spawning(sc), f"負控（未封存）封存交棒閘應零痕跡（C 列邊界推回是另一道閘，不計）：rc={rc} doc={doc} rows={sc.outcomes()}")
        neg.write_text(keep, encoding="utf-8")
        rc, doc, err = sc.stop()
        ctx.check(rc == 0 and not (doc or {}).get("decision"), f"spawn 的 Stop 不得 block：rc={rc} doc={doc} err={err[-200:]}")
        spawned = [r for r in sc.rows() if r.get("outcome") == "spawned"]
        ctx.check(len(spawned) == 1 and spawned[0].get("origin") == "stop" and isinstance(spawned[0].get("pid"), int), f"沒有 origin=stop 的 spawned 痕跡：{sc.rows()}")
        ing = _spawning(sc)
        ctx.check(len(ing) >= 1 and ing[0].get("attempt") == 1 and ing[0].get("origin") == "stop_fallback", f"沒有 attempt=1 的 spawning 意圖：{ing}")
        failed = _worker_failed(sc)
        ctx.check(len(failed) == 1, f"真 worker 沒有落 worker_failed：{sc.outcomes()}")
        refusal = spawn_trace(sc.sb, "sideeffect_refused")
        ctx.check(len(refusal) >= 1, "沙盒圍籬沒有拒絕痕跡（worker 不該能開真視窗）")
        ctx.grant_side_effects(sc.sb, window=False)
        proj = projects_dir() / slug_of(sc.sb.root)
        exe = ctx.fake_claude(sc.sb, "fresh_ok", sleep=8, projdir=proj)
        with MainWindows() as wins:  # Stop 備援開窗前要原主視窗活著（R-4.5.17-3）
            wins.open(sc.sb, sc.sid)
            rc2, out2, err2 = run_cli(sc.sb, "handoff", "--spawn", str(sc.pkg), "--origin", "stop_fallback", "--claude", str(exe), env_extra=QUIET, timeout=150)
        ok = [r for r in spawn_trace(sc.sb, "session_switch_spawned") if r.get("ok") is True]
        ctx.check(rc2 == 0 and len(ok) == 1 and ok[0].get("origin") == "stop_fallback", f"同一 worker 指令＋替身應成功：rc={rc2} {out2[-200:]} {err2[-300:]} ok={ok}")
        ctx.check(len(fakeclaude.calls(sc.sb.home)) == 1, "替身 claude 應恰被呼叫 1 次")
        ctx.evidence(f"RV-AS22 {FIX_SID[:8]} fixture 重放：負控零痕跡；封存後 spawned origin=stop pid={spawned[0]['pid']}、attempt=1；真 worker 被圍籬拒絕（worker_failed×1、sideeffect_refused×{len(refusal)}）；同指令加 --claude 替身 spawned ok pid={ok[0].get('pid')}")
    finally:
        _kill_spawned(sc.sb)


@case("RV-AS23", "autoswitch", refs=("E2E-AS-23", "REQ-AS-16"))
def rv_as23(ctx: CaseContext) -> None:
    """背景任務鏈：Stop payload 帶 running shell ⇒ 真 hook 痕跡 skip／bg_tasks、零 spawn；同現場 `background_tasks=[]` ⇒ spawn。"""
    sc = scene(ctx)
    try:
        rc, doc, err = sc.stop(stop_hook_active=True, background_tasks=_BG_TASK)
        ctx.check(rc == 0 and ("skip", "bg_tasks") in sc.outcomes() and not _spawning(sc), f"背景任務不得 spawn：rc={rc} {sc.outcomes()}")
        rc, doc, err = sc.stop(stop_hook_active=True)
        ctx.check(rc == 0 and any(o == "spawned" for o, _ in sc.outcomes()), f"背景任務結束後的 Stop 應 spawn（負控）：rc={rc} {sc.outcomes()} {err[-200:]}")
        ctx.evidence(f"RV-AS23 {sc.sid[:8]} running shell ⇒ skip/bg_tasks 零 spawning；同現場 [] ⇒ spawned；痕跡序 {sc.outcomes()}")
    finally:
        _kill_spawned(sc.sb)


@case("RV-AS24", "autoswitch", refs=("E2E-AS-24", "REQ-AS-16"))
def rv_as24(ctx: CaseContext) -> None:
    """已交棒不重複：①痕跡有本包 `session_switch_spawned ok=True`；②TTL 內的 spawning 意圖 ⇒ 真 hook 皆 skip／handed_over、
    不新增意圖（launcher 未被呼叫）。負控：清掉兩種痕跡後同一 hook ⇒ spawn。"""
    sc = scene(ctx)
    trace = sc.sb.root / "traces" / "autosdd_session_switch.jsonl"
    at = datetime.now().astimezone().isoformat()
    try:
        for label, row in (("①spawned", {"event": "session_switch_spawned", "ok": True, "pid": 1}),
                           ("②spawning", {"event": quotawall_schema.EV_SPAWNING, "attempt": 1, "origin": "stop_fallback"})):
            trace.write_text(json.dumps({**row, "at": at, "sid": sc.sid, "handoff": str(sc.pkg)}) + "\n", encoding="utf-8")
            before = len(_spawning(sc))
            rc, doc, err = sc.stop(stop_hook_active=True)
            ctx.check(rc == 0 and ("skip", "handed_over") in sc.outcomes() and len(_spawning(sc)) == before and not any(o == "spawned" for o, _ in sc.outcomes()), f"{label}：應 skip/handed_over 且不新增意圖：{sc.outcomes()}")
        sc.clear_trace()
        rc, doc, err = sc.stop(stop_hook_active=True)
        ctx.check(rc == 0 and any(o == "spawned" for o, _ in sc.outcomes()), f"負控：清痕跡後應 spawn：{sc.outcomes()}")
        ctx.evidence(f"RV-AS24 {sc.sid[:8]} ①②皆 skip/handed_over 零新意圖；清痕跡後 spawned")
    finally:
        _kill_spawned(sc.sb)


# ───────────────────────────────────────────────────────────── AS-25／26
@case("RV-AS25", "autoswitch", refs=("E2E-AS-25", "REQ-AS-16"))
def rv_as25(ctx: CaseContext) -> None:
    """非 Windows（載具限制：hook 行程的平台恆 win32，改以沙盒複本 python 子行程呼叫真 `sealhandover.execute／stop_push`
    並帶 `platform_name=linux`）：非 active ⇒ push（推回文字含 `handoff --spawn` 與 `park --done`、不含「已代為開新視窗」）；
    active ⇒ skip/platform 並留痕、launcher 零呼叫。負控：同現場 win32 ⇒ assess＝spawn。"""
    sc = scene(ctx)
    marker = sc.sb.root / "launcher_called.txt"
    p = json.dumps(json.dumps(sc.payload()))
    pa = json.dumps(json.dumps(sc.payload(stop_hook_active=True)))
    code = ("import json,os; from lib.sessionctl import sealhandover as s; from pathlib import Path; "
            f"L=lambda pkg: Path(r'{marker}').write_text('x') or 1; "
            f"a=s.assess(json.loads({p}), os.environ, platform_name='linux'); t=s.stop_push(json.loads({p}), os.environ, platform_name='linux'); "
            f"b=s.execute(json.loads({pa}), os.environ, platform_name='linux', launcher=L); "
            "print(json.dumps([a.kind, a.why, t, b.kind, b.why]))")
    out = json.loads(_py(sc.sb, sc.env, code).strip().splitlines()[-1])
    ctx.check(out[:2] == ["push", "platform"] and "handoff --spawn" in out[2] and "park --done" in out[2] and "已代為開新視窗" not in out[2], f"linux 非 active 應 push 且文字誠實：{out}")
    ctx.check(out[3:] == ["skip", "platform"] and ("skip", "platform") in sc.outcomes() and not marker.exists(), f"linux active 應 skip/platform、launcher 零呼叫：{out} {sc.outcomes()}")
    ctx.check(sc.assess() [:2] == ["spawn", ""], f"負控：win32 應 spawn：{sc.assess()}")
    ctx.evidence(f"RV-AS25 {sc.sid[:8]} linux：push（文字含 --spawn／park --done、無「已代為開新視窗」）；active skip/platform 留痕；win32 負控 spawn")


@case("RV-AS26", "autoswitch", refs=("E2E-AS-26", "REQ-AS-16"))
def rv_as26(ctx: CaseContext) -> None:
    """合法停（真 hook 行程，逐字稿與 CLI 皆真）：`park --done`／`hold`／K=1／封存後真人提示／封存後非唯讀工作 ⇒ 依序痕跡
    skip 原因代號 park_done／hold／k1_pending／human_after_seal／not_sealed:invalidated，皆零 spawning；額度牆
    `quota:wait_reset` 以沙盒複本真函式＋plan 縫。每個條件解除後 `assess` 回 spawn（負控）。"""
    sc = scene(ctx)

    def hit(why: str, label: str) -> None:
        n = len(sc.rows())
        rc, doc, err = sc.stop(stop_hook_active=True)
        got = [(o, w) for o, w in sc.outcomes()[n:]]
        ctx.check(rc == 0 and got == [("skip", why)] and not _spawning(sc), f"{label}：應恰留 skip/{why}：rc={rc} {got} {err[-160:]}")

    def free(label: str) -> None:
        a = sc.assess()
        ctx.check(a[0] == "spawn", f"{label}解除後負控應回 spawn：{a}")
    rc, out, err = run_cli(sc.sb, "park", "--done", "--session-id", sc.sid, "--why", "realverify AS26 沒有自主工作", env_extra=QUIET)
    ctx.check(rc == 0, f"park --done rc={rc} {out[-200:]} {err[-200:]}")
    hit("park_done", "park --done")
    rc, out, err = run_cli(sc.sb, "park", "--cancel", "--session-id", sc.sid, env_extra=QUIET)
    free("park")
    rc, out, err = run_cli(sc.sb, "hold", "--sid", sc.sid, "--why", "realverify AS26 本任務需要上下文", env_extra=QUIET)
    ctx.check(rc == 0, f"hold rc={rc} {out[-200:]} {err[-200:]}")
    hit("hold", "hold")
    run_cli(sc.sb, "hold", "--sid", sc.sid, "--off", env_extra=QUIET)
    free("hold")
    sc.append({"type": "assistant", "message": {"role": "assistant", "id": "k1", "content": [{"type": "text", "text": K1_TEXT}]}})
    hit("k1_pending", "K=1")
    sc.append({"type": "assistant", "message": {"role": "assistant", "id": "k1b", "content": [{"type": "text", "text": "已收到決定"}]}})
    free("K=1")
    plan = "plan_fn=lambda p,sid,env,now,trace=False: (None, __import__('types').SimpleNamespace(reason='wait_reset'))"
    q = sc.assess(body=f", {plan}")
    ctx.check(q[:2] == ["skip", "quota:wait_reset"], f"額度牆：應 skip/quota:wait_reset：{q}")
    sc.append({"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": "掌舵者新提示"}})
    hit("human_after_seal", "封存後真人提示")
    sc.append({"type": "assistant", "message": {"role": "assistant", "id": "w1", "content": [{"type": "tool_use", "id": "t1", "name": "Write", "input": {"file_path": "x"}}]}})
    hit("not_sealed:invalidated", "封存後非唯讀工作")
    ctx.evidence(f"RV-AS26 {sc.sid[:8]} 痕跡序 {sc.outcomes()}；額度牆 {q[:2]}；每條件解除後 assess 回 spawn（park／hold／K=1）")


# ───────────────────────────────────────────────────────────── AS-27／28／29
@case("RV-AS27", "autoswitch", refs=("E2E-AS-27", "REQ-AS-16"))
def rv_as27(ctx: CaseContext) -> None:
    """前置不過（真 git）：沙盒工作樹髒且 HEAD 無 wip 標籤 ⇒ 真 hook 非 active 推回一次、列出缺項與修法；active ⇒ 留痕
    skip/preflight、不 spawn；commit 後同現場 ⇒ spawn（負控）。"""
    sc = scene(ctx)
    try:
        sc.sb.write_file("notes.txt", "dirty\n")
        rc, doc, err = sc.stop()
        why = (doc or {}).get("reason", "")
        ctx.check(rc == 0 and (doc or {}).get("decision") == "block" and "未提交" in why and "wip-preserved" in why and "park --done" in why, f"髒樹非 active 應推回並列缺項：rc={rc} doc={str(doc)[:300]} {err[-160:]}")
        rc, doc, err = sc.stop(stop_hook_active=True)
        ctx.check(rc == 0 and ("skip", "preflight") in sc.outcomes() and not _spawning(sc), f"active 應 skip/preflight 零 spawn：{sc.outcomes()}")
        _git(sc.sb, "add", "-A")
        _git(sc.sb, "commit", "-q", "-m", "rv: as27 fix")
        rc, doc, err = sc.stop(stop_hook_active=True)
        ctx.check(rc == 0 and any(o == "spawned" for o, _ in sc.outcomes()), f"commit 後應 spawn：{sc.outcomes()}")
        ctx.evidence(f"RV-AS27 {sc.sid[:8]} 髒樹：推回列缺項（含 wip-preserved、park --done）；active skip/preflight；commit 後 spawned")
    finally:
        _kill_spawned(sc.sb)


@case("RV-AS28", "autoswitch", refs=("E2E-AS-28", "REQ-AS-16"))
def rv_as28(ctx: CaseContext) -> None:
    """硬線起點：已封存、**無** `switch_due` 標記 ⇒ 真 hook spawn、origin=seal（不論起點）。負控：封存失效（後續非唯讀工作）⇒ 不 spawn。"""
    sc = scene(ctx)
    try:
        ctx.check(not (sc.sb.root / "traces" / "switch" / f"{sc.sid}.switch_due").exists(), "前置：不該有 switch_due")
        rc, doc, err = sc.stop()
        ok = [r for r in sc.rows() if r.get("outcome") == "spawned"]
        ctx.check(rc == 0 and len(ok) == 1 and ok[0].get("origin") == "seal", f"無標記應 spawn origin=seal：rc={rc} {sc.rows()} {err[-200:]}")
        sc.clear_trace()
        sc.append({"type": "assistant", "message": {"role": "assistant", "id": "w", "content": [{"type": "tool_use", "id": "t", "name": "Write", "input": {"file_path": "x"}}]}})
        rc, doc, err = sc.stop(stop_hook_active=True)
        ctx.check(rc == 0 and ("skip", "not_sealed:invalidated") in sc.outcomes() and not any(o == "spawned" for o, _ in sc.outcomes()), f"負控：封存失效不得 spawn：{sc.outcomes()}")
        ctx.evidence(f"RV-AS28 {sc.sid[:8]} 無 switch_due：spawned origin=seal；負控封存失效 ⇒ skip/not_sealed:invalidated")
    finally:
        _kill_spawned(sc.sb)


@case("RV-AS29", "autoswitch", refs=("E2E-AS-29", "REQ-AS-16"))
def rv_as29(ctx: CaseContext) -> None:
    """worker 失敗鏈（真 detached worker）：沙盒圍籬使 worker rc≠0 ⇒ 痕跡 worker_failed＋同 attempt 失敗列 ⇒ 沙盒真 `seal._spawned`
    立即回 False（不等 TTL）、下一次 Stop 可再試；連 `switchexec.MAX_ATTEMPTS`（2）次後下一次 Stop ⇒ attempts_exhausted：非 active 推回並指路手動
    `--spawn`、不再 spawn。負控：另一包寫一筆成功列 ⇒ `_spawned` 回 True。"""
    sc = scene(ctx)
    probe = ("import sys; from pathlib import Path; from lib.sessionctl import seal; "
             f"print(seal._spawned(Path(r'{sc.pkg}')))")
    try:
        for n in range(1, switchexec.MAX_ATTEMPTS + 1):
            rc, doc, err = sc.stop(stop_hook_active=True)
            ctx.check(rc == 0 and len([r for r in sc.rows() if r.get("outcome") == "spawned"]) == n, f"第 {n} 次 Stop 應 spawn：{sc.outcomes()} {err[-160:]}")
            ctx.check(len(_worker_failed(sc, n)) == n, f"第 {n} 次真 worker 沒落 worker_failed：{sc.outcomes()}")
            got = _py(sc.sb, sc.env, probe).strip().splitlines()[-1]
            ctx.check(got == "False", f"第 {n} 次失敗後 _spawned 應立即 False：{got}")
        rc, doc, err = sc.stop()
        ctx.check(rc == 0 and (doc or {}).get("decision") == "block" and "--spawn" in (doc or {}).get("reason", "") and len([r for r in sc.rows() if r.get("outcome") == "spawned"]) == switchexec.MAX_ATTEMPTS, f"第 {switchexec.MAX_ATTEMPTS + 1} 次應 attempts_exhausted 推回：rc={rc} doc={str(doc)[:260]} {sc.outcomes()}")
        ctx.check(("push", "attempts_exhausted") in sc.outcomes(), f"沒有 push/attempts_exhausted 痕跡：{sc.outcomes()}")
        good = {"event": "session_switch_spawned", "ok": True, "pid": 1, "at": datetime.now().astimezone().isoformat(), "sid": sc.sid, "handoff": str(sc.pkg)}
        with (sc.sb.root / "traces" / "autosdd_session_switch.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(good) + "\n")
        ctx.check(_py(sc.sb, sc.env, probe).strip().splitlines()[-1] == "True", "負控：成功列後 _spawned 應 True")
        ctx.evidence(f"RV-AS29 {sc.sid[:8]} {switchexec.MAX_ATTEMPTS} 次真 worker 皆 worker_failed 且 _spawned 立即 False；第 {switchexec.MAX_ATTEMPTS + 1} 次 push/attempts_exhausted；成功列負控 True")
    finally:
        _kill_spawned(sc.sb)


# ───────────────────────────────────────────────────────────── AS-30／31
@case("RV-AS30", "autoswitch", refs=("E2E-AS-30", "REQ-AS-16", "REQ-AS-17"))
def rv_as30(ctx: CaseContext) -> None:
    """Stop 互斥／midwork（兩支真 hook 行程餵同一 payload）：已封存可開窗、末句「接下來我會…」⇒ `check_pending_handoff`
    不推回（rc0、無 stdout），隨後 `sessionctl_guard` spawn；對照現場（未封存＝不會開窗）同一末句 ⇒ midwork 推回（舊版
    只靠「已封存」字樣整則豁免者，此時會放行）。"""
    claim = "交接包已封存，接下來我會跑測試。"
    tool = {"type": "assistant", "message": {"role": "assistant", "id": "b", "content": [{"type": "tool_use", "id": "tb", "name": "Bash", "input": {"command": "x"}}]}}
    sealed, bare = scene(ctx, pre=tool), scene(ctx, sealed=False, pre=tool)
    hooks = ".claude/hooks/check_pending_handoff.py"
    try:
        for sc in (sealed, bare):
            shutil.copy2(REPO / hooks, sc.sb.root / hooks)
            _git(sc.sb, "add", "-A")  # 工作樹要乾淨，封存現場才過 spawn 前置
            _git(sc.sb, "commit", "-q", "-m", "rv: pending-handoff hook")
        import subprocess  # noqa: PLC0415

        def pending(sc: Scene):
            r = subprocess.run([sys.executable, str(sc.sb.root / hooks)], input=json.dumps(sc.payload(last_assistant_message=claim)), cwd=str(sc.sb.root), env=sc.sb.env(sc.env), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            return r.returncode, (json.loads(r.stdout)["reason"] if r.stdout.strip() else "")
        rc_b, out_b = pending(bare)
        ctx.check(rc_b == 0 and "接下來" in out_b, f"對照（不會開窗）應被 midwork 推回：rc={rc_b} out={out_b[:200]}")
        ctx.check(sealed.assess()[0] == "spawn", f"前置：封存現場應判 spawn：{sealed.assess()}")
        rc_s, out_s = pending(sealed)
        ctx.check(rc_s == 0 and out_s == "", f"會開窗的封存現場不得被 midwork 推回：rc={rc_s} out={out_s[:200]}")
        rc, doc, err = sealed.stop(last_assistant_message=claim)
        ctx.check(rc == 0 and "decision" not in (doc or {}) and any(o == "spawned" for o, _ in sealed.outcomes()), f"同一 payload 的 guard 應 spawn 且不 block：rc={rc} doc={doc} {sealed.outcomes()}")
        ctx.check(bool((doc or {}).get("systemMessage")), f"spawn 的 Stop 應出 systemMessage：{doc}")
        ctx.evidence(f"RV-AS30 {sealed.sid[:8]} 封存可開窗：pending hook 放行（無輸出）、guard spawn＋systemMessage；對照未封存現場 midwork 推回")
        _worker_failed(sealed)  # detached worker 要自己結束（沙盒圍籬拒絕），清理時才不會撞到活行程
    finally:
        _kill_spawned(sealed.sb)
        _kill_spawned(bare.sb)


@case("RV-AS31", "autoswitch", refs=("E2E-AS-31", "REQ-AS-16", "REQ-AS-10"))
def rv_as31(ctx: CaseContext) -> None:
    """模式（真 hook 行程）：①總開關 `AUTOSDD_SESSION_SWITCH_MODE=notify`、②`=off`、已封存 ⇒ 第一次 Stop 推回並指路 `handoff --spawn`
    （off 也推回，不得無聲），active Stop 留痕 skip/mode_notify／mode_off，零 spawning；③`AUTOSDD_SWITCH_BOUNDARY_MODE=notify／off`
    （總開關 auto）與封存交棒脫鉤 ⇒ 照常 spawn（負控）。"""
    sc = scene(ctx)
    try:
        for mode in ("notify", "off"):
            e = {"AUTOSDD_SESSION_SWITCH_MODE": mode}
            rc, doc, err = sc.stop(env=e)
            ctx.check(rc == 0 and (doc or {}).get("decision") == "block" and "handoff --spawn" in (doc or {}).get("reason", ""), f"{mode}：非 active 應推回並指路 --spawn：rc={rc} doc={str(doc)[:260]} {err[-160:]}")
            rc, doc, err = sc.stop(env=e, stop_hook_active=True)
            ctx.check(rc == 0 and ("skip", f"mode_{mode}") in sc.outcomes() and not _spawning(sc), f"{mode}：active 應 skip/mode_{mode} 零 spawning：{sc.outcomes()}")
        for bmode in ("notify", "off"):
            sc.clear_trace()
            rc, doc, err = sc.stop(env={"AUTOSDD_SESSION_SWITCH_MODE": "auto", "AUTOSDD_SWITCH_BOUNDARY_MODE": bmode}, stop_hook_active=True)
            ctx.check(rc == 0 and any(o == "spawned" for o, _ in sc.outcomes()), f"邊界模式 {bmode} 不得影響封存交棒（應 spawn）：{sc.outcomes()} {err[-160:]}")
            _worker_failed(sc)
            sc.clear_trace()
        ctx.evidence(f"RV-AS31 {sc.sid[:8]} notify／off：推回含 --spawn、active 留痕 mode_notify／mode_off、零 spawning；邊界 notify／off 與總開關 auto：照常 spawned")
    finally:
        _kill_spawned(sc.sb)

