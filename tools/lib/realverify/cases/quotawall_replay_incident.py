# ruff: noqa: E501
"""quotawall 重放與量測面：事故逐字稿 T 的兩個縮時重放（RV-QW23、RV-QW22）。

RV-QW23＝E2E-QW-23（撞線型：T 截至 L926、keepwarm 牆內不結束、L931 自動續接後 park job 讓路）。
RV-QW22＝E2E-QW-22（22:42 事件：T 截至 L2435、改名映像活窗；變體 A 主載具正常、變體 B 主載具被殺走 fork）。
排程為真 schtasks（沙盒工具副本＋假 claude）；額度一律 T5 端點替身。兩案都要等真的備援到點（`BACKUP_GRACE_MIN`）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from lib.sessionctl import quotawall_schema

from ..sandbox import Sandbox, claude_home
from . import CaseContext, case
from .prd_px_lib import ev, t5, t5_sandbox_env
from .quotawall_keepwarm import _Clock, _Kw, _last_verdict, _traces
from .quotawall_park_win import _product
from .quotawall_park_window import MainWindows
from .quotawall_plan import LOW_MIN_CTX, parse_plan, run_cli
from .quotawall_replay_lib import (
    SKEW_S,
    LiveWindow,
    append_records,
    incident_lines,
    last_main_assistant,
    replay_copy,
    retime,
)
from .sessionctl_handoff import fill_main_layer, finalize_reconciled
from .sessionctl_park import PY, make_package, run, tree_clean
from .sideeffect_lib import calls, events, marker_of, new_box, sessionctl

T_CUT, T_AUTO_CONTINUE, T_INCIDENT = 926, 931, 2435
WAIT_LIMIT_ENV = {"AUTOSDD_KEEPWARM_MINUTES": "15"}  # 只准下修：讓「reset＝now＋20 分」遠於等待上限（TCS §9.2.1）


def _wait_job(sb: Sandbox, timeout_extra_s: float = 150) -> dict:
    """等排程到點的 job 把標記結掉（`status≠armed`）；回最後讀到的標記。"""
    mk = marker_of(sb)
    deadline = datetime.fromisoformat(mk["fire_at"]) + timedelta(seconds=timeout_extra_s)
    while datetime.now().astimezone() < deadline:
        mk = marker_of(sb)
        if mk["status"] != "armed":
            break
        time.sleep(5)
    time.sleep(3)  # 讓 job 的收尾痕跡落盤
    return marker_of(sb)


def _skip_reasons(sb: Sandbox) -> list[str]:
    return [str(e.get("reason")) for e in events(sb) if e.get("event") == "handoff_spawn_skipped"]


# ═════════════════════════════════════════════════════════ E2E-QW-23
@case("RV-QW23", "quotawall", refs=("E2E-QW-23", "REQ-QW-61"), long=True, sched=True, sched_scope="section", lease_minutes=45)
def rv_qw23(ctx: CaseContext) -> None:
    """E2E-QW-23：T 截至 L926、替身 100% 牆（reset＝現在＋4 分）、沙盒 park（`--at` reset＋2 分）＋真 keepwarm single；
    reset＋100 秒把 T L931 自動續接附加到沙盒逐字稿 ⇒ keepwarm 牆內不結束、於 reset＋2 分 `resume`；
    叫醒後主控寫出一個 AI 回合 ⇒ park job 到點 `skip resumed`（記了續跑卻沒有回合時備援照常接手，RV-QW37）；無任何 spawn。"""
    started = time.monotonic()
    sb, exe = new_box(ctx, mode="resume_ok", sleep=1)
    reset = (datetime.now().astimezone() + timedelta(minutes=5)).replace(second=0, microsecond=0)
    tr = replay_copy(sb, T_CUT, wall_reset=reset)
    pkg = make_package(ctx, sb)
    ctx.check(not tree_clean(sb), f"沙盒工作樹不乾淨：{tree_clean(sb)[:200]}")
    ctx.grant_side_effects(sb, minutes=45, window=False)
    at = reset + timedelta(seconds=SKEW_S)
    wins = MainWindows()
    wins.open(sb)  # 主視窗在：「零 spawn」只能來自 skip resumed，不能是因為沒視窗（OI-20261229-003）；替身隨沙盒行程一起收
    with ctx.sched_section():
        r = sessionctl(sb, "park", "--session-id", sb.sid, "--at", at.isoformat(timespec="seconds"), "--note", "realverify QW23", "--pkg", str(pkg), "--claude", str(exe))
    ctx.check(r.returncode == 0, f"park rc={r.returncode} {r.stderr[-400:]}")
    ctx.sched_track(marker_of(sb)["jobs"][0]["label"])
    (sb.root / "qcache" / "autosdd_quota.json").unlink(missing_ok=True)  # 之後的讀數一律來自替身
    clock = _Clock()
    reset_abs = reset.timestamp() - clock.zero
    clock.fn = lambda t: {"five_hour": (100.0, clock.reset_in(reset_abs))} if t < reset_abs else {"five_hour": (10.0, clock.reset_in(reset_abs + 5 * 3600))}
    bad: list[str] = []
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **LOW_MIN_CTX)
        kw = _Kw(sb, env, tr.parent, clock)
        while clock.since() < reset_abs + 100 and kw.proc.poll() is None:
            time.sleep(1.0)
        alive_in_wall = kw.proc.poll() is None
        append_records(tr, [retime(incident_lines()[T_AUTO_CONTINUE - 1], sb.sid, time.time())])
        appended_at = clock.since()
        ended = kw.wait_end(reset_abs + SKEW_S + 90)
        end_at = clock.since()
        kw.kill()
        rec = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(), "sessionId": sb.sid, "uuid": str(uuid.uuid4()),
               "message": {"id": "msg_rv_qw23", "role": "assistant", "content": [{"type": "text", "text": "resumed"}]}}
        append_records(tr, [rec])  # 被叫醒的主控有動作（同 RV-QW12 (b)）
    out = kw.text()
    ctx.evidence(f"keepwarm 牆內存活={alive_in_wall} L{T_AUTO_CONTINUE} 附加於 {appended_at:.0f}s 結束於 {end_at:.0f}s（reset＋s＝{reset_abs + SKEW_S:.0f}）輸出={out[-600:]!r}")
    if not alive_in_wall:
        bad.append("keepwarm 在牆內（reset＋100 秒前）就結束")
    if "mode=single" not in out:
        bad.append(f"keepwarm 首行不是 mode=single：{out[:200]!r}")
    if not ended or _last_verdict(out) != "KEEPWARM_VERDICT=resume" or end_at < reset_abs + SKEW_S - 5 or end_at > reset_abs + SKEW_S + 75:
        bad.append(f"期望 reset＋2 分 resume：ended={ended} 於 {end_at:.0f}s {_last_verdict(out)!r}")
    mk = _wait_job(sb)
    wins.__exit__(None, None, None)
    reasons, names = _skip_reasons(sb), [e.get("event") for e in events(sb)]
    ctx.evidence(f"park job：marker={mk['status']} skip={reasons} 假 claude 呼叫={len(calls(sb))} events={names}")
    if reasons != ["resumed"]:
        bad.append(f"park job 期望 skip resumed：{reasons}（marker={mk['status']}）")
    if calls(sb) or {"park_resumed", "park_spawned", "session_switch_spawned", "park_attempt"} & set(names):
        bad.append(f"不得有任何 spawn：calls={len(calls(sb))} events={names}")
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-23 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw23_wall_resume", f"牆內不結束、{end_at:.0f}s resume；park skip resumed；零 spawn")


# ═════════════════════════════════════════════════════════ E2E-QW-22
def _register_window(live: LiveWindow, sb: Sandbox) -> tuple[int, int]:
    """把改名後活窗的 sessions 登記列改成「同 sid、entrypoint=cli」（只改自己那支副本的 `<pid>.json`）。"""
    pid, born = live.identity()
    path = claude_home() / "sessions" / f"{pid}.json"
    row = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    row.update(pid=pid, sessionId=sb.sid, procStart=born, entrypoint="cli", status="idle", cwd=str(sb.root))
    path.write_text(json.dumps(row), encoding="utf-8")
    return pid, born


def _register_before_fire(w: dict) -> str:
    """等到備援到點前 30 秒把活窗登記列重寫一次（替身視窗自己可能改寫回去）：park 到點要原主視窗活著（OI-20261229-003）。
    回重寫前登記列的 sessionId。"""
    fire_at = datetime.fromisoformat(marker_of(w["sb"])["fire_at"])
    while datetime.now().astimezone() < fire_at - timedelta(seconds=30):
        time.sleep(5)
    row = claude_home() / "sessions" / f"{w['pid']}.json"
    held = json.loads(row.read_text(encoding="utf-8")).get("sessionId") if row.is_file() else None
    _register_window(w["live"], w["sb"])
    return str(held)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reconcile(sb: Sandbox, pkg: Path) -> None:
    """T 有多則真人提示且沙盒沒有原 scratchpad：第一次 finalize 點名的兩件（提示對帳節、scratchpad 聲明）照它要求補上。"""
    rc, out, _err = finalize_reconciled(sb, pkg)
    found = re.search(r"本 session 有 (\d+) 則真人提示", out)
    if rc == 0 or not found:
        return
    rows = "\n".join(f"#{n} 已答 realverify 沙盒重放，無實際工作" for n in range(1, int(found[1]) + 1))
    pkg.write_text(pkg.read_text(encoding="utf-8") + f"\nscratchpad 不可用：realverify 沙盒重放\n\n## 提示對帳\n{rows}\n", encoding="utf-8", newline="\n")


def _setup_incident(ctx: CaseContext, mode: str) -> dict:
    """沙盒＋T 截至 L2435＋改名活窗＋finalize（封存）＋park（替身 90%、reset＝now＋20 分、不帶 `--at`）。"""
    sb, exe = new_box(ctx, mode=mode, sleep=1)
    tr = replay_copy(sb, T_INCIDENT)
    live = LiveWindow(ctx, sb)
    pid, born = _register_window(live, sb)
    pkg = make_package(ctx, sb)
    fill_main_layer(pkg)
    _reconcile(sb, pkg)
    rc, out, err = finalize_reconciled(sb, pkg)
    ctx.check(rc == 0 and pkg.with_suffix(".sealed").is_file(), f"finalize rc={rc} {' | '.join(out.split(chr(10)))[-900:]} {err[-200:]}")
    ctx.check(not tree_clean(sb), f"沙盒工作樹不乾淨：{tree_clean(sb)[:200]}")
    ctx.grant_side_effects(sb, minutes=60, window=False)
    return {"sb": sb, "exe": exe, "tr": tr, "live": live, "pid": pid, "born": born, "pkg": pkg}


def _ping_copy(tr: Path, sid: str) -> None:
    append_records(tr, [retime(last_main_assistant(tr), sid, time.time())])


def _run_variant(ctx: CaseContext, tag: str, w: dict, bad: list[str]) -> None:
    sb, tr = w["sb"], w["tr"]
    clock = _Clock()
    reset_abs = 20 * 60.0
    clock.fn = lambda _t: {"five_hour": (90.0, clock.reset_in(reset_abs))}
    with t5(sb, clock.responder()) as stub:
        env = t5_sandbox_env(sb, stub, **{**LOW_MIN_CTX, **WAIT_LIMIT_ENV, "PYTHONDONTWRITEBYTECODE": "1"})
        with ctx.sched_section():
            clock.zero = time.time()  # 等排程鎖可能很久：reset＝now＋20 分與逐字稿錨點（now−1 分）自取得鎖起算
            # 封存步驟以真憑證量過一次、寫進沙盒快取；不清掉，park 會在 TTL 內吃到真讀數（TCS 共通條「載具漏接」）
            shutil.rmtree(sb.root / "qcache", ignore_errors=True)
            append_records(tr, [retime(last_main_assistant(tr), sb.sid, time.time() - 60)])
            r = run([PY, str(sb.root / "tools" / "sessionctl.py"), "park", "--session-id", sb.sid, "--pkg", str(w["pkg"]), "--claude", str(w["exe"])],
                    cwd=sb.root, env=env)
        ctx.evidence(f"{tag} park rc={r.returncode} {r.stdout[-300:]!r} {r.stderr[-300:]!r}")
        if r.returncode != 0:
            bad.append(f"{tag} park rc={r.returncode}：{r.stderr[-300:]}")
            return
        mk = marker_of(sb)
        ctx.sched_track(mk["jobs"][0]["label"])
        if mk.get(quotawall_schema.MK_PRIMARY_SOURCE) != "reset":
            bad.append(f"{tag} 標記 primary_source 期望 reset：{mk.get(quotawall_schema.MK_PRIMARY_SOURCE)}")
        q = run_cli(sb, env, "quotawall", "--sid", sb.sid, "--projects-dir", str(tr.parent))
        plan = parse_plan(q.stdout)
        ctx.evidence(f"{tag} plan={plan}")
        if plan.get("stage") != "nodispatch" or plan.get("calibrated") != "no" or not 0.88 <= float(plan.get("ping_pp", 0)) <= 0.91:
            bad.append(f"{tag} quotawall 期望 nodispatch／ping_pp≈0.896／calibrated=no：{plan}")
        args = ("--min", "5", "--idle-min", "6")
        anchor = datetime.fromisoformat(json.loads(last_main_assistant(tr))["timestamp"].replace("Z", "+00:00")).timestamp()
        target = datetime.fromisoformat(mk[quotawall_schema.MK_PRIMARY_WAKE_AT]).timestamp() if isinstance(mk[quotawall_schema.MK_PRIMARY_WAKE_AT], str) else float(mk[quotawall_schema.MK_PRIMARY_WAKE_AT])
        want_k = max(0, -(-int(target - anchor - 6 * 60) // 300))
        kw = _Kw(sb, env, tr.parent, clock, *args)
        if tag == "B":
            while kw.find("KEEPWARM_PLAN") is None and kw.proc.poll() is None and clock.since() < 90:
                time.sleep(0.5)
            first = (kw.find("KEEPWARM_PLAN") or (0, ""))[1]
            kw.kill()
            _variant_b(ctx, w, first, _digest(tr), bad)
            return
        outs: list[str] = []
        while True:
            ended = kw.wait_end(reset_abs + SKEW_S + 120)
            outs.append(kw.text())
            if not ended or not _last_verdict(outs[-1]).startswith("KEEPWARM_VERDICT=ping"):
                break
            _ping_copy(tr, sb.sid)
            kw = _Kw(sb, env, tr.parent, clock, *args)
        end_at = clock.since()
        kw.kill()
        if _last_verdict(outs[-1]) == "KEEPWARM_VERDICT=resume":
            _ping_copy(tr, sb.sid)  # 叫醒後本視窗做了一回合；沒有回合時備援照常接手
    _variant_a(ctx, w, outs, want_k, end_at, reset_abs, bad)


def _variant_a(ctx: CaseContext, w: dict, outs: list[str], want_k: int, end_at: float, reset_abs: float, bad: list[str]) -> None:
    sb = w["sb"]
    first = next((ln for ln in outs[0].splitlines() if ln.startswith("KEEPWARM_PLAN")), "")
    pings = sum(1 for o in outs if _last_verdict(o).startswith("KEEPWARM_VERDICT=ping"))
    ctx.evidence(f"A first={first!r} 公式 k={want_k} pings={pings} 結束於 {end_at:.0f}s 末行={_last_verdict(outs[-1])!r}")
    for piece in ("mode=chain", "target_source=park", "early=on", f"k={want_k}"):
        if piece not in first:
            bad.append(f"A 首行缺 {piece}：{first!r}")
    if not want_k - 1 <= pings <= want_k:
        bad.append(f"A ping 次數 {pings} 不在 [{want_k - 1}, {want_k}]")
    if _last_verdict(outs[-1]) != "KEEPWARM_VERDICT=resume" or not reset_abs + SKEW_S - 65 <= end_at <= reset_abs + SKEW_S + 90:
        bad.append(f"A 期望 reset＋2 分 resume：{_last_verdict(outs[-1])!r} 於 {end_at:.0f}s")
    if not w["pkg"].with_suffix(".resumed").is_file():
        bad.append("A 交接包沒有寫 .resumed")
    ctx.evidence(f"A 到點前登記列 sessionId={_register_before_fire(w)}（本案登記的是 {sb.sid}）")
    mk = _wait_job(sb)
    reasons = _skip_reasons(sb)
    ctx.evidence(f"A park job：marker={mk['status']} skip={reasons} 假 claude={len(calls(sb))}")
    if len(reasons) != 1 or reasons[0] not in ("primary_woke", "live_driver", "resumed"):
        bad.append(f"A park job 期望 skip（primary_woke／live_driver／resumed）：{reasons}")
    if calls(sb):
        bad.append(f"A 假 claude 應 0 次呼叫：{calls(sb)}")
    _common(w, "A", bad)


def _variant_b(ctx: CaseContext, w: dict, first: str, sha: str, bad: list[str]) -> None:
    sb, tr = w["sb"], w["tr"]
    ctx.evidence(f"B keepwarm 首行={first!r}（印出後即殺）")
    if "mode=chain" not in first or "target_source=park" not in first:
        bad.append(f"B 首行期望 chain／park：{first!r}")
    ctx.evidence(f"B 到點前登記列 sessionId={_register_before_fire(w)}（本案登記的是 {sb.sid}）")  # 前提「同 sid 有活視窗」要在到點時成立
    mk = _wait_job(sb, 240)
    probe = f"from lib.sessionctl import procstop; print([x['entrypoint'] for x in procstop.live_windows_of({sb.sid!r})])"
    seen = _product(probe, sb.env(), sb.root).stdout.strip()  # 產品眼中的同 sid 活窗
    ctx.evidence(f"B job 到點後載具活窗 alive={w['live'].alive()} live_windows_of={seen}")
    rows = events(sb)
    route = next((e.get("route") for e in rows if e.get("event") == "park_route"), None)
    spawned = next((e for e in rows if e.get("event") == "session_switch_spawned"), {})
    argv = (calls(sb) or [{}])[-1].get("argv") or []
    ctx.evidence(f"B park job：marker={mk['status']} route={route} spawned={spawned} argv={argv} events={[e.get('event') for e in rows]}")
    if route != "RESUME":
        bad.append(f"B park_route 期望 RESUME：{route}")
    if not ("-r" in argv and sb.sid in argv and "--fork-session" in argv):
        bad.append(f"B 假 claude argv 期望 `-r <sid> --fork-session`：{argv}")
    if not (spawned.get("ok") and spawned.get("route") == "fork" and spawned.get("new_sid") not in (None, sb.sid)):
        bad.append(f"B 期望 session_switch_spawned ok／fork／新 sid：{spawned}")
    elif not (tr.parent / f"{spawned['new_sid']}.jsonl").is_file():
        bad.append(f"B 新 sid 逐字稿不存在：{spawned['new_sid']}")
    if quotawall_schema.EV_SPAWNING not in [e.get("event") for e in rows]:
        bad.append("B 缺 session_switch_spawning 意圖")
    if _digest(tr) != sha:
        bad.append("B 原 sid 逐字稿在殺 keepwarm 後被改寫")
    if w["pkg"].with_suffix(".resumed").exists():
        bad.append("B 不得寫 .resumed（fork 是交棒）")
    _common(w, "B", bad)


def _common(w: dict, tag: str, bad: list[str]) -> None:
    """兩變體共同：改名活窗同 pid 同建立時刻仍在、無 `oldwin_close_*`。"""
    live = w["live"]
    if not live.alive() or live.identity() != (w["pid"], w["born"]):
        bad.append(f"{tag} 改名活窗不在了（不得關窗）")
    rows = _traces(w["sb"], "oldwin_close_refused")
    log = w["sb"].root / "traces" / "oldwin" / "events.jsonl"
    text = log.read_text(encoding="utf-8") if log.is_file() else ""
    if rows or "oldwin_close" in text:
        bad.append(f"{tag} 出現 oldwin_close_*：{text[-300:]}")


@case("RV-QW22", "quotawall", refs=("E2E-QW-22", "REQ-QW-14", "REQ-QW-21", "REQ-QW-30", "REQ-QW-32", "REQ-QW-40", "REQ-QW-42", "REQ-QW-48", "REQ-QW-54", "REQ-QW-61"),
      long=True, sched=True, sched_scope="section", lease_minutes=60)
def rv_qw22(ctx: CaseContext) -> None:
    """E2E-QW-22：22:42 事件縮時重放，變體 A（主載具正常：chain、reset＋2 分 resume、park job 讓路、假 claude 0 次）與
    變體 B（主載具被殺：park job fork 出新 session、原逐字稿不變、舊窗不關）並行各跑一次。"""
    started = time.monotonic()
    worlds = {"A": _setup_incident(ctx, "resume_ok"), "B": _setup_incident(ctx, "fresh_ok")}
    bad: list[str] = []

    def guarded(tag: str) -> None:
        try:
            _run_variant(ctx, tag, worlds[tag], bad)
        except Exception as exc:  # noqa: BLE001 — 子執行緒例外要回到主執行緒判 fail
            bad.append(f"{tag} 例外 {type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=guarded, args=(t,)) for t in worlds]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ctx.check(not bad, f"{len(bad)} 項與 TCS E2E-QW-22 期望不符：\n" + "\n".join(bad))
    ev(ctx, "waits_seconds", f"{time.monotonic() - started:.0f}")
    ev(ctx, "qw22_incident_replay", "A：chain→resume、park 讓路、零 spawn；B：fork 新 sid、原逐字稿不變、改名活窗仍在")


rv_qw23.MIN_WALL_SECONDS = rv_qw23.DESIGNED_WAIT_SECONDS = 840  # 備援到點＝reset＋2＋10 分
rv_qw22.MIN_WALL_SECONDS = rv_qw22.DESIGNED_WAIT_SECONDS = 1800  # 備援到點＝reset 20 分＋2＋10 分
