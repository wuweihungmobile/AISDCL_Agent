# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（期 E ε）：舊視窗（oldwin）轉送／告知行為 RV-WP52／53／54（E2E-WP-52～54，REQ-WP-54～59、98、101）。

載具＝沙盒工具副本（`install_tools`）＋**替身舊視窗**（`cmd.exe` 複製成 `claude.exe.old.<數字>.<pid>` 並真的跑起來，
底下掛一支 ping 當背景 sleep；登記檔 `procStart` 取真實建立時刻），真 `handoff --ack`／`oldwin --sweep`／`status`／
`oldwin --retry` 入口與真 `sessionctl_guard.py` hook，**不開真 claude 視窗**。與 TCS 的差距（誠實列出）：
① 舊窗是替身行程、不是真互動 claude；② 重試排程「到點觸發」改為案例取排程動作的 Execute＋Arguments 在沙盒環境
手動呼叫一次（排程 job 的環境表不含 USERPROFILE，無法在不改產品的前提下指向沙盒家）；排程登記、NextRunTime、自刪都是真的；
③ 52(b) 只驗「同 sid 舊窗被關、任何取樣點活窗數 ≤1」，不驗 `claude -r S′` 新視窗（需真視窗）。
沙盒圍籬（TCS r4）：開始／結束各取登記檔與 claude／node 行程快照，非本案例的 cli 登記檔必須原樣仍在、
所有終止目標必須屬本案例建立的集合。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from ..sandbox import claude_home, slug_of
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_handoff import pid_alive
from .sessionctl_oldwin import IMAGE, _events, _fake_claude, _iso, _jsonl, _old_transcript, winapi
from .sessionctl_park import PY, ctl_env, get_task, install_tools, ps, run, tasks_like

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_QUIET_MIN = 1  # 沙盒行程環境內的 AUTOSDD_OLDWIN_QUIET_MINUTES（分）
_NOTICE_GONE = "未送出的文字不會保留"


# ───────────────────────── 沙盒世界 ─────────────────────────
def _born_of(pid: int) -> int:
    api = winapi()
    handle = api.open(pid)
    born = api.created(handle)
    api.close(handle)
    return int(born or 0)


def _child_pids(pid: int) -> list[int]:
    rc, out = ps(f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | Select-Object -ExpandProperty ProcessId) -join ','")
    return [int(x) for x in out.strip().split(",") if x.strip().isdigit()] if rc == 0 else []


def _box(ctx: CaseContext):
    """沙盒＋工具副本＋沙盒專屬重試排程前綴＋沙盒租約（舊窗重試排程登記站點需要）。回 (sb, env)。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    sb.oldwin_prefix()
    ctx.grant_side_effects(sb, minutes=30, window=False)
    home = sb.root / "home"
    env = ctl_env(sb, extra={"USERPROFILE": str(home), "HOME": str(home), "AUTOSDD_SESSION_SWITCH_MODE": "auto",
                             "AUTOSDD_OLDWIN_QUIET_MINUTES": str(_QUIET_MIN)})
    for key in ("AUTOSDD_UNATTENDED", "AUTOSDD_OLDWIN_AUTOCLOSE_OFF", "CLAUDE_CONFIG_DIR"):
        env.pop(key, None)
    return sb, env


def _world(ctx: CaseContext, sb, env: dict, *, status: str = "idle", prompt_age_s: float = 1800, stopped: bool = True) -> dict:
    """一套舊窗世界：替身舊窗（登記檔＋逐字稿）、新 session 逐字稿、交接包。cwd＝沙盒根（圍籬認得它是本案例建立）。"""
    old, new = f"0ld{os.urandom(4).hex()}-aaaa-4aaa-8aaa-000000000001", f"9ew{os.urandom(4).hex()}-bbbb-4bbb-8bbb-000000000002"
    # 同沙盒同時存在多個世界（RV-WP53 三個並存）：映像名必須各自唯一，否則第二次複製覆寫仍在跑的 exe ⇒ Windows 檔案鎖 PermissionError。
    # 仍合家族格式 claude.exe.old.<數字>.<數字>（procstop._IMAGE_FAMILY_RE）。
    image = f"{IMAGE.rsplit('.', 1)[0]}.{40000 + int.from_bytes(os.urandom(2), 'big') % 20000}"
    proc = _fake_claude(ctx, sb, image)
    time.sleep(0.5)
    born = _born_of(proc.pid)
    ctx.check(born > 0 and proc.poll() is None, "替身行程應活著且取得到建立時刻")
    home = sb.root / "home"
    sessions = home / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / f"{proc.pid}.json").write_text(json.dumps({"pid": proc.pid, "sessionId": old, "procStart": born, "entrypoint": "cli", "status": status, "cwd": str(sb.root)}), encoding="utf-8")
    projects = home / ".claude" / "projects" / slug_of(sb.root)
    recs = _old_transcript(stopped=stopped)
    recs[0]["timestamp"] = _iso(prompt_age_s / 60)
    old_tr = projects / f"{old}.jsonl"
    _jsonl(old_tr, recs)
    new_tr = projects / f"{new}.jsonl"
    _jsonl(new_tr, [{"type": "assistant", "timestamp": _iso(1), "message": {"content": []}}])
    hdir = sb.root / "handoff"
    hdir.mkdir(exist_ok=True)
    pkg = hdir / f"{old}_20261121T000000Z.md"
    pkg.write_text(f"sid={old}\n", encoding="utf-8")
    return {"proc": proc, "pid": proc.pid, "born": born, "t0": time.time(), "old": old, "new": new, "pkg": pkg, "old_tr": old_tr, "new_tr": new_tr,
            "kids": _child_pids(proc.pid), "env": {**env, "CLAUDE_CODE_SESSION_ID": new}}


def _ack(sb, w: dict, timeout: int = 150) -> subprocess.CompletedProcess:
    return run([PY, str(sb.root / "tools" / "sessionctl.py"), "handoff", "--ack", str(w["pkg"])], cwd=sb.root, env=w["env"], timeout=timeout)


def _ctl(sb, env: dict, *args: str) -> subprocess.CompletedProcess:
    return run([PY, str(sb.root / "tools" / "sessionctl.py"), *args], cwd=sb.root, env=env, timeout=150)


def _hook(sb, env: dict, sid: str, transcript: Path, prompt: str) -> str:
    """真跑沙盒內 `sessionctl_guard.py` 的 UserPromptSubmit；回其 stdout（出聲 JSON 或空）。"""
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": sid, "transcript_path": str(transcript), "prompt": prompt, "cwd": str(sb.root)}
    r = subprocess.run([PY, str(sb.root / ".claude" / "hooks" / "sessionctl_guard.py")], input=json.dumps(payload), cwd=str(sb.root), env=env,  # noqa: S603
                       capture_output=True, creationflags=_NOWIN, encoding="utf-8", errors="replace", timeout=90)
    return _decoded_hook_text(r.stdout)


def _decoded_hook_text(raw: str) -> str:
    """hook stdout 是 `json.dumps` 預設（中文成 `\\uXXXX`）；解析後把所有字串欄位（systemMessage／additionalContext…）
    以換行串回，案例才能直接比對中文。非 JSON（空或雜訊）原樣回傳。"""
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw
    out: list[str] = []

    def walk(node) -> None:
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(doc)
    return "\n".join(out)


def _product(sb, env: dict, code: str) -> subprocess.CompletedProcess:
    pre = f"import sys; sys.path[:0]=[{str(sb.root / 'tools')!r},{str(sb.root / 'tools' / 'lib')!r}]; import lib.sessionctl\n"
    return run([PY, "-c", pre + code], cwd=sb.root, env=env, timeout=150)


def _gone(w: dict, ctx: CaseContext, why: str, wait_s: float = 10) -> None:
    deadline = time.time() + wait_s
    while time.time() < deadline and any(pid_alive(p) for p in [w["pid"], *w["kids"]]):
        time.sleep(0.5)
    ctx.check(w["proc"].poll() is not None and not any(pid_alive(p) for p in [w["pid"], *w["kids"]]), f"{why}：替身舊窗（pid={w['pid']}）與其背景子行程 {w['kids']} 應全部消失")


# ───────────────────────── 沙盒圍籬（TCS r4） ─────────────────────────
def _fence_snapshot(sb) -> dict:
    sessions = claude_home() / "sessions"
    rows = {}
    for path in sessions.glob("*.json") if sessions.is_dir() else []:
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(row, dict) and str(sb.root).lower() not in str(row.get("cwd", "")).lower():
            rows[(row.get("pid"), row.get("procStart"))] = row.get("entrypoint")
    rc, out = ps("Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'claude.exe','node.exe' } | ForEach-Object { \"$($_.ProcessId):$($_.CreationDate.Ticks)\" }")
    return {"registry": rows, "procs": set(out.split()) if rc == 0 else set()}


def _fence_check(ctx: CaseContext, sb, before: dict, worlds: list[dict]) -> None:
    after = _fence_snapshot(sb)
    mine = {p for w in worlds for p in (w["pid"], *w["kids"])}
    targets = set()
    for rec in _events(sb, "oldwin_close_intent") + _events(sb, "oldwin_closed"):
        targets |= {int(rec[k]) for k in ("pid",) if isinstance(rec.get(k), int)} | {int(x) for x in rec.get("descendants", []) + rec.get("killed", []) if isinstance(x, int)}
    ctx.check(targets <= mine, f"(a) 終止目標必須全屬本案例建立的集合：多出 {sorted(targets - mine)}")
    lost = [k for k, v in before["registry"].items() if v == "cli" and k not in after["registry"]]
    ctx.check(not lost, f"(b) 外部互動視窗在案例期間變動，須重跑：{lost}")
    gone = {x for x in before["procs"] - after["procs"] if int(x.split(":")[0]) not in mine}
    ctx.check(not any(int(x.split(":")[0]) in targets for x in gone), f"(c) 非本案例行程消失且出現在終止目標：{sorted(gone)}")
    ev(ctx, "fence_clean", f"cli登記檔{len(before['registry'])}筆不變；非本案例消失行程{len(gone)}筆且不在終止目標")


# ───────────────────────── RV-WP52 ─────────────────────────
@case("RV-WP52", "workprogress", lease_minutes=30, refs=("E2E-WP-52", "REQ-WP-54", "REQ-WP-55", "REQ-WP-56", "REQ-WP-58"), sched=True)
def rv_wp52(ctx: CaseContext) -> None:
    """(a) 跨 sid：真 `handoff --ack` 後舊窗樹被關（`oldwin_close_intent` 早於 `oldwin_closed`、ack 輸出含 pid、背景 ping 子行程也消失）；
    (b) 同 sid：`close_if_eligible(same_sid=True)` 關舊窗，S′ 活窗數 1→0，任何取樣點 ≤1；(c) 舊窗 status＝busy：不關、仍只有 1 個活窗、重試排程 NextRunTime 非空。"""
    sb, env = _box(ctx)
    before = _fence_snapshot(sb)
    # (a)
    wa = _world(ctx, sb, env)
    ctx.check(bool(wa["kids"]), "替身舊窗底下應有背景 ping 子行程")
    r = _ack(sb, wa)
    ctx.check(r.returncode == 0, f"ack rc={r.returncode}\n{r.stdout[-400:]}{r.stderr[-400:]}")
    _gone(wa, ctx, "(a)")
    log = (sb.root / "traces" / "oldwin" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    kinds = [rec["event"] for rec in map(json.loads, filter(str.strip, log)) if rec.get("old") == wa["old"]]
    ctx.check("oldwin_close_intent" in kinds and "oldwin_closed" in kinds and kinds.index("oldwin_close_intent") < kinds.index("oldwin_closed"), f"(a) intent 必須早於終止完成：{kinds}")
    ctx.check(f"pid={wa['pid']}" in r.stdout, f"(a) ack 輸出應含舊窗 pid={wa['pid']}：{r.stdout[-300:]}")
    ev(ctx, "close_intent_then_tree_gone", f"intent<closed、pid={wa['pid']} 與子行程 {wa['kids']} 皆消失")
    ev(ctx, "ack_names_pid", f"pid={wa['pid']}")
    # (b)
    wb = _world(ctx, sb, env)
    code = ("import json,os; from lib.sessionctl import oldwin, procstop; "
            f"before=len(procstop.live_windows_of({wb['old']!r})); "
            f"res=oldwin.close_if_eligible({wb['old']!r},{wb['old']!r},{str(wb['pkg'])!r},same_sid=True,env=os.environ); "
            "print(json.dumps({'before':before,'closed':res['closed'],'reason':res['reason']}))")
    rb = _product(sb, wb["env"], code)
    ctx.check(rb.returncode == 0 and rb.stdout.strip().startswith("{"), f"(b) 呼叫失敗 rc={rb.returncode} {rb.stderr[-400:]}")
    got = json.loads(rb.stdout.strip().splitlines()[-1])
    ctx.check(got["before"] == 1 and got["closed"] is True, f"(b) 同 sid 應關閉（關前活窗 1）：{got}")
    _gone(wb, ctx, "(b)")
    after = int(pid_alive(wb["pid"]))  # 以行程是否真的結束計（案例端的 Popen 握把會讓登記檔比對仍認得已結束的行程）
    ctx.check(after == 0, f"(b) 關後 S′ 活窗數應為 0：{after}")
    ev(ctx, "same_sid_live_windows_le1", f"S′ 活窗數 {got['before']}→{after}（取樣點皆 ≤1）")
    # (c)
    wc = _world(ctx, sb, env, status="busy")
    rc_ = _ack(sb, wc)
    ctx.check(rc_.returncode == 0, f"(c) ack rc={rc_.returncode} {rc_.stderr[-300:]}")
    ctx.check(wc["proc"].poll() is None and pid_alive(wc["pid"]), "(c) busy 的舊窗不得被關")
    live = _product(sb, wc["env"], f"from lib.sessionctl import procstop; print(len(procstop.live_windows_of({wc['old']!r})))")
    ctx.check(live.stdout.strip().endswith("1"), f"(c) 同 sid 活窗應仍只有 1 個：{live.stdout[-100:]} {live.stderr[-200:]}")
    sched = [e for e in _events(sb, "oldwin_retry_scheduled") if e.get("old") == wc["old"]]
    ctx.check(len(sched) == 1, f"(c) 應登記 1 筆重試排程：{sched}")
    label = _label_of(ctx, sb, wc)
    task = get_task(label)
    ctx.check(task is not None and bool(task.get("next_run_time")), f"(c) 重試排程 NextRunTime 應非空：{task}")
    ev(ctx, "busy_not_closed_retry_armed", f"pid={wc['pid']} 仍活、活窗 1、排程 {label} NextRunTime={task['next_run_time']}")
    _fence_check(ctx, sb, before, [wa, wb, wc])


rv_wp52.CARRIER, rv_wp52.ASSERTS = "S＋R", ("close_intent_then_tree_gone", "ack_names_pid", "same_sid_live_windows_le1", "busy_not_closed_retry_armed", "fence_clean")


# ───────────────────────── RV-WP53 ─────────────────────────
# 三個世界的重試「手動觸發」順序。WHY（OI-20261207-004 第三輪）：三個世界共用同一沙盒前綴，而產品的
# `oldwin_sched.run_retry` 一啟動就 `sweep()`，`_is_stale` 依 DES §7.1／AT-WP-89 把「對應交接包已否決」
# 的工作判 stale 刪掉。W2 送過 `留：` 後，任何別的世界先跑重試都會把 W2 尚未觸發的排程掃掉（2026-12-16
# 真跑：W3 重試 13:48:13 掃掉 W2，13:48:29 取 W2 排程不存在）。TCS E2E-WP-53(v) 是單一世界「排程觸發後
# 才看否決」，所以否決世界必須第一個觸發；W1／W3 不是否決、未關閉、NextRunTime 非空 ⇒ pending，W2 的
# sweep 不會動它們。鎖：test_sessionctl_oldwin 的 RV-WP53 觸發順序測試以真 `sweep` 驗此順序。
RV_WP53_RETRY_ORDER = ("w2", "w3", "w1")


def _run_task_action(sb, env: dict, label: str) -> subprocess.CompletedProcess:
    """取排程動作的 Execute＋Arguments 在沙盒環境真跑一次（排程到點觸發的等價呼叫；env 見模組說明②）。"""
    task = get_task(label)
    if task is None:
        raise AssertionError(f"排程 {label} 已不存在")
    return subprocess.run(f'"{task["execute"].strip(chr(34))}" {task["arguments"]}', cwd=str(sb.root), env=env, capture_output=True,  # noqa: S602
                          creationflags=_NOWIN, encoding="utf-8", errors="replace", timeout=150)


def _label_of(ctx: CaseContext, sb, w: dict, nth: int = 0) -> str:
    """該舊窗現存的重試排程名（`<沙盒前綴><舊 sid 8 碼>_<HHmm>`；事件裡的 credential 是排程器自報的 NextRunTime 憑證，不是名字）。"""
    rows = [e for e in _events(sb, "oldwin_retry_scheduled") if e.get("old") == w["old"]]
    ctx.check(len(rows) > nth and bool(rows[nth].get("credential")), f"舊窗 {w['old'][:8]} 應登記第 {nth + 1} 筆重試排程：{rows}")
    names = tasks_like(f"{sb.oldwin_prefix()}{w['old'][:8]}_*")
    ctx.check(len(names) == 1, f"舊窗 {w['old'][:8]} 的重試排程應恰 1 個（同舊窗只留一個）：{names}")
    ctx.sched_track(names[0])
    return names[0]


@case("RV-WP53", "workprogress", lease_minutes=30, refs=("E2E-WP-53", "REQ-WP-55", "REQ-WP-57", "REQ-WP-98", "REQ-WP-101"), sched=True)
def rv_wp53(ctx: CaseContext) -> None:
    """三個舊窗世界共用一次安靜等待：W1 真人剛說過話 ⇒ ack 當下不關＋登記重試，重試後被關、新窗出聲含 pid 與「未送出的文字不會保留」；
    W2 排程待觸發時送 `留：先留著` ⇒ 否決檔＋`oldwin_keep_veto`，重試後仍活、排程自刪、新窗出聲一次；
    W3 ack 後舊窗再打一句 ⇒ 重試重判後不關。排程待觸發時另真跑 `status`／`oldwin --sweep`。"""
    sb, env = _box(ctx)
    before = _fence_snapshot(sb)
    w1, w2, w3 = (_world(ctx, sb, env, prompt_age_s=1) for _ in range(3))
    labels = {}
    for tag, w in (("w1", w1), ("w2", w2), ("w3", w3)):
        r = _ack(sb, w)
        ctx.check(r.returncode == 0, f"{tag} ack rc={r.returncode} {r.stderr[-300:]}")
        ctx.check(pid_alive(w["pid"]), f"{tag}：真人剛說過話（條件③）ack 當下不得關閉")
        labels[tag] = _label_of(ctx, sb, w)
        task = get_task(labels[tag])
        ctx.check(task is not None and bool(task.get("next_run_time")), f"{tag} 重試排程 NextRunTime 應非空：{task}")
    ev(ctx, "retry_registered", f"3 筆重試排程皆有 NextRunTime：{sorted(labels.values())}")
    # (w) 排程待觸發：status 列出、sweep 不刪 pending
    st = _ctl(sb, env, "status")
    ctx.check(all(lb in st.stdout for lb in labels.values()) and "NextRunTime" in st.stdout, f"(w) status 排程區應列出 3 個工作與 NextRunTime：{st.stdout[-600:]}")
    sw = _ctl(sb, env, "oldwin", "--sweep")
    ctx.check("OLDWIN_SWEEP" in sw.stdout and all(get_task(lb) is not None for lb in labels.values()), f"(w) sweep 不得刪 pending 工作：{sw.stdout[-300:]}")
    ev(ctx, "status_sweep_keeps_pending", f"status 列 3 工作；sweep 後 3 工作仍在（{sw.stdout.strip()[-80:]}）")
    # (v) W2 送「留：」；W3 再打一句
    _hook(sb, w2["env"], w2["old"], w2["old_tr"], "留：先留著")
    veto = sb.root / "traces" / "oldwin" / "veto" / f"{w2['pkg'].stem}.json"
    ctx.check(veto.is_file() and len([e for e in _events(sb, "oldwin_keep_veto") if e.get("sid") == w2["old"]]) == 1, "(v) 否決檔應存在且 oldwin_keep_veto 恰 1 筆")
    ev(ctx, "keep_veto_recorded", f"{veto.name} 存在、oldwin_keep_veto 1 筆")
    # 等 W1／W2 的安靜窗剛過（真人記錄寫入時刻＋quiet＋2 秒；仍早於排程自己的觸發時刻＝記錄＋quiet＋60 秒）
    time.sleep(max(0.0, max(w["t0"] for w in (w1, w2, w3)) + _QUIET_MIN * 60 + 2 - time.time()))

    def step_w2() -> None:
        r2 = _run_task_action(sb, w2["env"], labels["w2"])
        ctx.check(r2.returncode == 0 and pid_alive(w2["pid"]) and _born_of(w2["pid"]) == w2["born"], f"W2 否決後重試應不關（pid＋建立時間不變）：rc={r2.returncode} {r2.stdout[-200:]}")
        ctx.check(get_task(labels["w2"]) is None and not [t for t in tasks_like(f"{sb.oldwin_prefix()}{w2['old'][:8]}*")], "W2 重試排程應已自刪、該前綴 0 殘留")
        n1 = _hook(sb, w2["env"], w2["new"], w2["new_tr"], "繼續")
        n2 = _hook(sb, w2["env"], w2["new"], w2["new_tr"], "再來")
        ctx.check("掌舵者以『留：』保留舊窗" in n1 and "保留舊窗" not in n2, f"W2 新窗出聲應恰一次：{n1[-200:]} / {n2[-200:]}")
        ev(ctx, "veto_keeps_window_task_deleted", f"A pid={w2['pid']} 不變、排程自刪、新窗出聲一次")

    def step_w3() -> None:
        with w3["old_tr"].open("a", encoding="utf-8", newline="\n") as fh:  # W3：舊窗在重試前又打了一句
            fh.write(json.dumps({"type": "user", "timestamp": _iso(0), "origin": {"kind": "human"}, "message": {"role": "user", "content": "再補一句"}}, ensure_ascii=False) + "\n")
        r3 = _run_task_action(sb, w3["env"], labels["w3"])
        ctx.check(r3.returncode == 0 and pid_alive(w3["pid"]), f"W3 再打字後重判應不關：rc={r3.returncode} {r3.stdout[-200:]}")
        ev(ctx, "reprompt_not_closed", f"A pid={w3['pid']} 重判後仍活（重試帳 {len([e for e in _events(sb, 'oldwin_retry_scheduled') if e.get('old') == w3['old']])} 筆）")

    def step_w1() -> None:
        r1 = _run_task_action(sb, w1["env"], labels["w1"])
        ctx.check(r1.returncode == 0, f"W1 重試 rc={r1.returncode} {r1.stderr[-300:]}")
        _gone(w1, ctx, "W1 重試後")
        note = _hook(sb, w1["env"], w1["new"], w1["new_tr"], "繼續")
        ctx.check(f"pid={w1['pid']}" in note and _NOTICE_GONE in note, f"W1 新窗出聲應含 pid={w1['pid']} 與「{_NOTICE_GONE}」：{note[-400:]}")
        ev(ctx, "closed_after_retry_with_notice", f"A pid={w1['pid']} 重試後被關；新窗出聲含 pid 與「{_NOTICE_GONE}」")

    steps = {"w1": step_w1, "w2": step_w2, "w3": step_w3}
    for tag in RV_WP53_RETRY_ORDER:
        steps[tag]()
    ctx.check(not sb._disarm_oldwin_tasks() and not tasks_like(f"{sb.oldwin_prefix()}*"), "案例結束該沙盒前綴應 0 殘留")
    _fence_check(ctx, sb, before, [w1, w2, w3])


rv_wp53.CARRIER, rv_wp53.ASSERTS = "S＋R", ("retry_registered", "status_sweep_keeps_pending", "keep_veto_recorded", "closed_after_retry_with_notice", "veto_keeps_window_task_deleted", "reprompt_not_closed", "fence_clean")


# ───────────────────────── RV-WP54 ─────────────────────────
@case("RV-WP54", "workprogress", refs=("E2E-WP-54", "REQ-WP-56", "REQ-WP-59"))
def rv_wp54(ctx: CaseContext) -> None:
    """真行程：一支無關的真 python sleeper，pid 寫進沙盒 spawn 痕跡（`at` 早於其建立時間）與沙盒假登記檔（sessionId＝沙盒 sid、
    procStart 差 1）。真 `handoff._duplicate_refusals`（spawn 前置）不因該痕跡拒絕（對照組：`at` 緊貼建立時刻則拒絕，證明量測有效）；
    真 `oldwin.close_if_eligible` 因 ① 不成立而不砍、寫 `oldwin_close_refused`，sleeper 全程仍活。"""
    if sys.platform != "win32":
        from ..driver import EnvMissing  # noqa: PLC0415

        raise EnvMissing("本案例需要 Windows（舊視窗自動關閉只在 Windows 實作）")
    sb, env = _box(ctx)
    sleeper = popen_into(sb.procs, [PY, "-c", "import time; time.sleep(180)"], cwd=str(sb.root), stdin=subprocess.DEVNULL,  # noqa: S603
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NOWIN)
    time.sleep(0.5)
    born = _born_of(sleeper.pid)
    ctx.check(born > 0 and sleeper.poll() is None, "sleeper 應活著且取得到建立時刻")
    created = datetime.fromtimestamp((born - 116444736000000000) / 1e7, UTC)
    old, new = sb.sid, f"9ew{os.urandom(4).hex()}-bbbb-4bbb-8bbb-000000000002"
    sessions = sb.root / "home" / ".claude" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / f"{sleeper.pid}.json").write_text(json.dumps({"pid": sleeper.pid, "sessionId": old, "procStart": born + 1, "entrypoint": "cli", "status": "idle", "cwd": str(sb.root)}), encoding="utf-8")
    hdir = sb.root / "handoff"
    hdir.mkdir(exist_ok=True)
    pkg = hdir / f"{old}_20261121T000000Z.md"
    pkg.write_text(f"sid={old}\n", encoding="utf-8")
    trace = sb.root / "traces" / "autosdd_session_switch.jsonl"
    trace.parent.mkdir(parents=True, exist_ok=True)

    def refusals(at: datetime) -> list:
        rec = {"event": "session_switch_spawned", "handoff": str(pkg), "at": at.isoformat(), "pid": sleeper.pid}
        trace.write_text(json.dumps(rec) + "\n", encoding="utf-8", newline="\n")
        r = _product(sb, env, f"import json; from datetime import datetime; from lib.sessionctl import handoff; "
                              f"print(json.dumps(handoff._duplicate_refusals(__import__('pathlib').Path({str(pkg)!r}), datetime.now().astimezone(), handoff._alive), ensure_ascii=False))")
        ctx.check(r.returncode == 0, f"spawn 前置呼叫失敗 rc={r.returncode} {r.stderr[-400:]}")
        return json.loads(r.stdout.strip().splitlines()[-1])

    ctx.check(refusals(created - timedelta(hours=1)) == [], "pid 被重用（痕跡 at 早於 sleeper 建立 1 小時）時，spawn 前置不得拒絕")
    ctx.check(len(refusals(datetime.now(UTC) - timedelta(seconds=5))) == 1, "對照組：痕跡 at 緊貼建立時刻（5 秒前）應照舊拒絕")
    ev(ctx, "spawn_precheck_not_blocked", f"pid={sleeper.pid} 痕跡早於建立時間 ⇒ 不拒絕；對照組緊貼 ⇒ 拒絕")
    res = _product(sb, env, f"import json,os; from lib.sessionctl import oldwin; r=oldwin.close_if_eligible({old!r},{new!r},{str(pkg)!r},env=os.environ); print(json.dumps({{'closed':r['closed'],'reason':r['reason'],'cond':r['cond']}}))")
    ctx.check(res.returncode == 0, f"close_if_eligible 呼叫失敗 rc={res.returncode} {res.stderr[-400:]}")
    got = json.loads(res.stdout.strip().splitlines()[-1])
    ctx.check(got["closed"] is False and got["cond"] == 1, f"close 應因條件①（身分驗不到）不成立：{got}")
    ctx.check(sleeper.poll() is None and pid_alive(sleeper.pid) and _born_of(sleeper.pid) == born, "sleeper 必須仍活著（pid＋建立時間不變）")
    refused = [e for e in _events(sb, "oldwin_close_refused") if e.get("old") == old]
    ctx.check(len(refused) == 1 and not _events(sb, "oldwin_close_intent"), f"應寫 oldwin_close_refused 1 筆且無 intent：{refused}")
    ev(ctx, "sleeper_survives_close_refused", f"pid={sleeper.pid} 仍活；reason={got['reason']}；oldwin_close_refused 1 筆")


rv_wp54.CARRIER, rv_wp54.ASSERTS = "S", ("spawn_precheck_not_blocked", "sleeper_survives_close_refused")
