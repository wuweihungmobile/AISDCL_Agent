# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（期 E 包 γ；sched 型）：E2E-WP-47（扇出上界）、E2E-WP-48（完成閘零子行程、N＝50）、E2E-WP-56（先進先出、
排隊不 escalate）、E2E-WP-73（sched 鎖縮範圍）；E2E-WP-73 的兩個夾具 RV-T-soak／RV-T-sched 也住這支檔（設計 §12）。
沙盒 OIR 走 `openitems --root <沙盒> --trace-dir <沙盒>/traces`；排程一律沙盒前綴 `AutoSDD_OpenItemSbx_<8 碼>_`（案例 finally 撤銷並斷言 0 殘留）。
本檔案例都是 sched 型：主控串行真跑，排程洩漏偵測會誤判同機並行的別批。"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .. import leases, sched
from ..driver import EnvMissing
from ..ledger import LEDGER
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_oldwin import winapi
from .sessionctl_park import PY, install_tools
from .wp_e2e_drive import (
    _disarm_prefix,
    _drive_setup,
    _expect_handed_to_main,
    _open_item,
    _prefix_next_runs,
    _prefix_tasks,
    _register_far_task,
    _switch_on_tasks,
    oi_api,
)
from .wp_e2e_gate import _iso, _ledger_append
from .wp_oir import CLI, LEDGER_REL

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PARAMS_REL = "docs/06_quality/OpenItems_Protocol/params.json"
_POWERSHELL = ("powershell.exe", "pwsh.exe")


# ───────────────────────── 共用小工具 ─────────────────────────
def _need_windows() -> None:
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")


def _tune_params(sb, **overrides: object) -> None:
    """改沙盒 `params.json`（須在 `_drive_setup` 之後、開列之前）。"""
    path = sb.root / _PARAMS_REL
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg.update(overrides)
    path.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")


CELL_NEED_MIN = 12  # 4 列觸發（stagger 2 分：0／2／4／6 分）＋ 2 次真跑耗時 ＋ 餘裕，須全落在同一個 cap_window 格內


def cell_wait_seconds(reset_in_min: float | None, span_min: int, need_min: int = CELL_NEED_MIN) -> float:
    """OIR 每窗上限以 reset 為錨、每 `span_min` 分一格（`throttle.window`）。量到距 reset `reset_in_min` 分時，
    當前格尚餘 `reset_in_min mod span`（整除＝整格）；餘量不足 `need_min` 就等到下一格起點後 1 分再開列，
    使全部觸發必落同一格（不放寬斷言，只移動起跑點）；量不到 reset ＝滾動窗，無格界，不必等。"""
    if span_min < need_min + 1:
        raise ValueError(f"cap_window {span_min} 分裝不下 {need_min} 分觸發跨度")
    if reset_in_min is None:
        return 0.0
    left = reset_in_min % span_min or span_min
    return 0.0 if left >= need_min else (left + 1) * 60.0


def _align_to_cap_cell(span_min: int, *, measure=None, sleep=time.sleep, max_rounds: int = 4) -> float:
    """真量短窗 reset，餘量不足就睡到下一格起點後 1 分，**睡完重量**（睡過真 reset 時錨會換、格相位全變，
    所以不能只量一次）；直到餘量足夠才回。回累計等待秒數（供證據）；`max_rounds` 輪仍不穩就拋 EnvMissing（不放行）。"""
    if measure is None:
        throttle = oi_api().throttle  # 經存量閘門取產品真 throttle（格錨與 `throttle.window` 同一真相；OI-20261216-006 根治前不另開越界）


        def measure():
            pace = throttle.read_pace(datetime.now().astimezone())
            return pace.short_reset_min if pace.ok else None

    total = 0.0
    for _ in range(max_rounds):
        wait = cell_wait_seconds(measure(), span_min)
        if not wait:
            return total
        sleep(wait)
        total += wait
    raise EnvMissing(f"連續 {max_rounds} 輪仍對不齊 cap_window {span_min} 分格（短窗 reset 一直在變）：ENV，不放行")


def _all_events(sb) -> list[dict]:
    path = sb.root / LEDGER_REL
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _by_id(events: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in events:
        out.setdefault(e["id"], []).append(e)
    return out


def _rl1_rows() -> int:
    """真 RealVerify 帳裡含 RV-L1 的列數（內層被驅動案例每跑一次落一列）。"""
    if not LEDGER.is_file():
        return 0
    return sum(1 for ln in LEDGER.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("|") and "RV-L1" in ln)


def _real_driver_tasks() -> set[str]:
    """真的 `AutoSDD_OpenItem_*` 排程名（前後各列一次，證明沙盒案例沒碰到真排程）。"""
    return set(_prefix_tasks("AutoSDD_OpenItem_"))


def _pid_table() -> tuple[object, list[tuple[int, int]]]:
    api = winapi()
    return api, api.snapshot()


def _live_driver_count(events: list[dict]) -> int:
    """帳本末列仍是 `start`（尚未寫 attempt）且該 pid 還活著的驅動器數；以帳本 pid 計，免被 venv 啟動器的父子對重複計入。"""
    last: dict[str, dict] = {}
    for e in events:
        if e["ev"] in ("start", "attempt", "close", "escalate"):
            last[e["id"]] = e
    pids = {int(e["pid"]) for e in last.values() if e["ev"] == "start" and isinstance(e.get("pid"), int)}
    if not pids:
        return 0
    _api, rows = _pid_table()
    return len(pids & {pid for pid, _ppid in rows})


def _run_watched(argv: list[str], *, cwd, env: dict, stdin_text: str | None = None, timeout: float = 180) -> tuple[int, str, str, float, set[int]]:
    """跑一個行程並以 Toolhelp 快照（每 10 毫秒）收集它整棵後代樹中出現過的 powershell 行程 pid；回 (rc, stdout, stderr, 秒數, powershell pid 集)。"""
    api, _ = _pid_table()
    proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,  # noqa: S603
                            text=True, encoding="utf-8", errors="replace", creationflags=_NOWIN)
    seen: set[int] = set()
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            rows = api.snapshot()
            kids: dict[int, list[int]] = {}
            for pid, ppid in rows:
                kids.setdefault(ppid, []).append(pid)
            frontier, desc = [proc.pid], set()
            while frontier:
                for child in kids.get(frontier.pop(), []):
                    if child not in desc:
                        desc.add(child)
                        frontier.append(child)
            for pid in desc - seen:
                handle = api.open(pid)
                try:
                    if handle is not None and api.image(handle) in _POWERSHELL:
                        seen.add(pid)
                finally:
                    api.close(handle)
            stop.wait(0.01)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    try:
        out, err = proc.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise
    finally:
        stop.set()
        thread.join(5)
    return proc.returncode, out, err, time.perf_counter() - t0, seen


# ───────────────────────── E2E-WP-47：扇出上界（互斥／每窗上限／錯開） ─────────────────────────
@case("RV-WP47", "workprogress", lease_minutes=60, refs=("E2E-WP-47", "REQ-WP-19"), sched=True)
def rv_wp47(ctx: CaseContext) -> None:
    """沙盒 OIR 4 列 auto（check＝RV-L1）、`max_runs_per_window`＝2、`stagger_minutes`＝2，真 schtasks：4 個排程的 NextRunTime 兩兩相距 ≥stagger；
    每 5 秒取樣驅動器行程數恆 ≤1；窗內真跑 2 次，其餘 2 列帳本為 deferred(window_cap)；RealVerify 帳只多 2 列。
    OI-20261229-003 分兩半：預設先開 1 列（不帶放行開關）到點交主控、不起跑；上述 4 列是對照組，排程 Action 打開開關後仍由排程器真觸發。"""
    _need_windows()
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    stagger = 2
    _tune_params(sb, stagger_minutes=stagger, max_runs_per_window=2, cap_window_minutes=60)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約（sandbox_no_lease）
    try:
        _expect_handed_to_main(ctx, sb, _open_item(sb, "auto", {"realverify": "RV-L1"}))
        rows_before = _rl1_rows()
        waited = _align_to_cap_cell(60)  # 4 列觸發必落同一個 60 分格（量到 reset 才有格界；餘量不足就等下一格起點）
        ctx.evidence(f"cap_window 60 分格對齊：開列前等待 {waited:.0f} 秒（0＝當前格餘量已足 {CELL_NEED_MIN} 分或滾動窗）")
        ids = [_open_item(sb, "auto", {"realverify": "RV-L1"}) for _ in range(4)]
        _switch_on_tasks(sb, prefix)
        live = _prefix_tasks(prefix)
        ctx.check(len(live) == 4 and all(live.values()), f"4 列 drive 後前綴應有 4 個帶 NextRunTime 的排程：{live}")
        times = _prefix_next_runs(prefix)
        gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False)]
        ctx.check(all(g >= stagger * 60 for g in gaps), f"NextRunTime 相鄰間距應 ≥{stagger * 60} 秒（錯開）：{gaps}")
        ev(ctx, "stagger_gaps", f"4 個排程 NextRunTime 排序後相鄰間距（秒）{gaps} ≥ stagger_minutes×60＝{stagger * 60}")
        peak, deadline = 0, time.monotonic() + 25 * 60
        while time.monotonic() < deadline:
            events = _all_events(sb)
            peak = max(peak, _live_driver_count(events))
            per = _by_id(events)
            closed = [i for i in ids if any(e["ev"] == "close" for e in per.get(i, []))]
            capped = [i for i in ids if any(e["ev"] == "attempt" and e.get("result") == "deferred" and e.get("reason") == "window_cap" for e in per.get(i, []))]
            if len(closed) >= 2 and len(capped) >= 2:
                break
            _switch_on_tasks(sb, prefix)  # 讓路／名額重排出的新工作同樣打開開關
            time.sleep(5)
        events = _all_events(sb)
        per = _by_id(events)
        closed = [i for i in ids if any(e["ev"] == "close" for e in per.get(i, []))]
        capped = [i for i in ids if any(e["ev"] == "attempt" and e.get("result") == "deferred" and e.get("reason") == "window_cap" for e in per.get(i, []))]
        summary = {i: [(e["ev"], e.get("result"), e.get("reason")) for e in per.get(i, [])] for i in ids}
        ctx.check(peak <= 1, f"驅動器行程數取樣峰值應 ≤1（全域互斥鎖）：{peak}")
        ev(ctx, "single_driver", f"每 5 秒取樣驅動器行程數峰值＝{peak}（≤1）")
        ctx.check(len(closed) == 2 and len(capped) == 2 and not set(closed) & set(capped),
                  f"窗內應真跑 2 列（close）、其餘 2 列 deferred(window_cap)：closed={closed} capped={capped}；事件={summary}（額度讀不到時為 deferred(quota)，屬 ENV）")
        ctx.check(not any(e["ev"] == "escalate" for e in events), f"排隊不得 escalate：{summary}")
        ev(ctx, "window_cap_two_runs", f"窗內真跑 2 次（close {closed}）、其餘 deferred(window_cap)（{capped}）")
        added = _rl1_rows() - rows_before
        ctx.check(added == 2, f"RealVerify 帳含 RV-L1 的列只應多 2 列（被排除的 2 列沒有真跑）：+{added}")
        ev(ctx, "ledger_two_rows", f"RealVerify 帳 RV-L1 列 {rows_before}→{rows_before + added}（+2）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp47.CARRIER, rv_wp47.ASSERTS = "S＋R", ("stagger_gaps", "single_driver", "window_cap_two_runs", "ledger_two_rows")


# ───────────────────────── E2E-WP-48：完成閘零子行程（N＝50） ─────────────────────────
_FIFTY = 50
_HOOK_RUNS = 5


def _seed_driven_rows(sb, prefix: str, n: int) -> list[str]:
    """沙盒 OIR 放 n 列 driven：每列一個真排程（觸發時刻在 2 天後、OS 自毀雙保險）＋對應 drive 事件（憑證＝排程器回讀的 NextRunTime）。"""
    day = datetime.now().astimezone().strftime("%Y%m%d")
    base = (datetime.now().astimezone() + timedelta(days=2)).replace(second=0, microsecond=0)
    ids: list[str] = []
    for k in range(n):
        oid = f"OI-{day}-{k + 1:03d}"
        at = base + timedelta(minutes=k)
        task = f"{prefix}{oid}_{at:%Y%m%d%H%M}"
        credential = _register_far_task(task, at, [PY, "-c", "pass"], str(sb.root), at + timedelta(minutes=10))
        if not credential:
            raise AssertionError(f"註冊 {task} 後回讀不到 NextRunTime")
        _ledger_append(sb, [
            {"ev": "open", "id": oid, "ts": _iso(30), "by": "human", "title": f"沙盒 driven 列{k}", "source": "docs/01_requirements/src.md",
             "scope": "REQ-X", "kind": "auto", "check": {"realverify": "RV-L1"}},
            {"ev": "drive", "id": oid, "ts": _iso(1), "by": "human", "task": task, "credential": credential, "at": at.isoformat(timespec="seconds"), "seq": 1}])
        ids.append(oid)
    return ids


def _hook_env(sb) -> dict:
    env = sb.env({"CLAUDE_PROJECT_DIR": str(sb.root)})
    for key in ("AUTOSDD_UNATTENDED", "AUTOSDD_HANDOFF_GUARD_OFF"):  # 這兩個會讓 hook 一開頭就 return 0，量到的不是真路徑
        env.pop(key, None)
    return env


def _time_hook(sb, tag: str) -> list[tuple[float, set[int], int]]:
    """真 hook 載具（`_hook_launcher` → `check_pending_handoff.py`，真 Stop payload）跑 `_HOOK_RUNS` 次；回每次 (牆鐘秒, powershell pid 集, rc)。"""
    transcript = sb.write_file(f"tmp/stop_{tag}.jsonl", "{}\n")
    payload = json.dumps({"session_id": sb.sid, "transcript_path": str(transcript), "cwd": str(sb.root), "hook_event_name": "Stop",
                          "stop_hook_active": False, "last_assistant_message": "已完成。"})
    argv = [PY, str(sb.root / ".claude" / "hooks" / "_hook_launcher.py"), ".claude/hooks/check_pending_handoff.py"]
    out = []
    for _ in range(_HOOK_RUNS):
        rc, _stdout, _err, secs, ps = _run_watched(argv, cwd=sb.root, env=_hook_env(sb), stdin_text=payload, timeout=60)
        out.append((secs, ps, rc))
    return out


@case("RV-WP48", "workprogress", lease_minutes=30, refs=("E2E-WP-48", "REQ-WP-26"), sched=True)
def rv_wp48(ctx: CaseContext) -> None:
    """沙盒 `task_prefix`＝`AutoSDD_OpenItemSbx_<8 碼>_`，建 50 個該前綴的真排程（遠期）＋50 列 driven；真 `list --verify` 一次；
    真 hook 載具在 0 列與 50 列帳本下各跑 5 次計時。`list --verify` 期間 powershell 子行程恰 1 個；hook 期間 0 個；hook 每次 ≤15 秒、兩種帳本中位數差 ≤2 秒；
    前後各列一次真 `AutoSDD_OpenItem_*` 須相同；結束撤銷後前綴 0 殘留。"""
    _need_windows()
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)
    install_tools(sb)  # 沙盒內的 hook／lib 複本（`_hook_launcher` 以 CLAUDE_PROJECT_DIR 找目標腳本）
    real_before = _real_driver_tasks()
    try:
        empty = _time_hook(sb, "empty")  # 0 列：帳本檔還不存在
        ids = _seed_driven_rows(sb, prefix, _FIFTY)
        live = _prefix_tasks(prefix)
        ctx.check(len(live) == _FIFTY, f"前綴應有 {_FIFTY} 個真排程：{len(live)}")
        argv = [PY, CLI, "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"), "list", "--verify"]
        rc, out, err, secs, ps = _run_watched(argv, cwd=sb.root, env=sb.env(), timeout=240)
        ctx.check(rc == 0 and ids[0] in out, f"list --verify rc={rc}：{out[-300:]}{err[-200:]}")
        ctx.check(len(ps) == 1, f"list --verify 期間 powershell 子行程應恰 1 個（批次列舉一次）：{sorted(ps)}")
        ev(ctx, "list_verify_one_powershell", f"真 list --verify（{_FIFTY} 列、{secs:.1f} 秒）期間 powershell 子行程 pid 集合大小＝{len(ps)}")
        full = _time_hook(sb, "full")
        for label, runs in (("0 列", empty), ("50 列", full)):
            ctx.check(all(rc_ == 0 for _s, _p, rc_ in runs), f"hook（{label}）rc 應全為 0：{[r[2] for r in runs]}")
            ctx.check(all(not p for _s, p, _r in runs), f"hook（{label}）期間 powershell 子行程應為 0：{[sorted(r[1]) for r in runs]}")
            ctx.check(all(s <= 15 for s, _p, _r in runs), f"hook（{label}）牆鐘每次應 ≤15 秒：{[round(r[0], 2) for r in runs]}")
        ev(ctx, "hook_zero_powershell", f"hook 載具 0 列／50 列各 {_HOOK_RUNS} 次，期間 powershell 子行程皆 0")
        med0, med50 = statistics.median(s for s, _p, _r in empty), statistics.median(s for s, _p, _r in full)
        ctx.check(abs(med50 - med0) <= 2, f"50 列與 0 列的 hook 牆鐘中位數差應 ≤2 秒：{med0:.2f} vs {med50:.2f}")
        ev(ctx, "hook_wall_flat", f"hook 牆鐘每次 ≤15 秒（最大 {max(s for s, _p, _r in (*empty, *full)):.2f}）；中位數 0 列 {med0:.2f}／50 列 {med50:.2f}（差 ≤2）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")
    real_after = _real_driver_tasks()
    ctx.check(real_before == real_after, f"案例前後真 AutoSDD_OpenItem_* 應相同（沒碰到真排程）：{sorted(real_before ^ real_after)}")
    ev(ctx, "no_residue_real_untouched", f"前綴 {prefix} 0 殘留；真 AutoSDD_OpenItem_* 前後相同（{len(real_before)} 個）")


rv_wp48.CARRIER, rv_wp48.ASSERTS = "S＋R", ("list_verify_one_powershell", "hook_zero_powershell", "hook_wall_flat", "no_residue_real_untouched")


# ───────────────────────── E2E-WP-56：先進先出、排隊不 escalate ─────────────────────────
@case("RV-WP56", "workprogress", lease_minutes=60, refs=("E2E-WP-56",), sched=True)
def rv_wp56(ctx: CaseContext) -> None:
    """沙盒 OIR 6 列 auto（check＝RV-L1），`max_runs_per_window`＝2、`cap_window_minutes`＝6、`stagger_minutes`＝2，真 schtasks：
    約 3 個窗內 6 列全 closed、0 列 escalated；依 `start` 事件先後的 id 順序＝排隊鍵 `(open.ts, id)` 順序；帳本 `deferrals`（interactive 讓路次數）全 0。
    OI-20261229-003 分兩半：預設先開 1 列（不帶放行開關）到點交主控、不起跑；上述 6 列是對照組，排程 Action 打開開關後仍由排程器真觸發。"""
    _need_windows()
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    _tune_params(sb, stagger_minutes=2, max_runs_per_window=2, cap_window_minutes=6)
    ctx.grant_side_effects(sb, window=False)
    try:
        _expect_handed_to_main(ctx, sb, _open_item(sb, "auto", {"realverify": "RV-L1"}))
        ids = []
        for _ in range(6):
            ids.append(_open_item(sb, "auto", {"realverify": "RV-L1"}))
            _switch_on_tasks(sb, prefix)  # 逐列包裝：6 列開完前第一列可能已到點
        deadline = time.monotonic() + 45 * 60
        while time.monotonic() < deadline:
            per = _by_id(_all_events(sb))
            if all(any(e["ev"] == "close" for e in per.get(i, [])) for i in ids) or any(e["ev"] == "escalate" for evs in per.values() for e in evs):
                break
            _switch_on_tasks(sb, prefix)
            time.sleep(10)
        events = _all_events(sb)
        per = _by_id(events)
        summary = {i: [(e["ev"], e.get("result"), e.get("reason")) for e in per.get(i, [])][-6:] for i in ids}
        ctx.check(not any(e["ev"] == "escalate" for e in events), f"排隊不得 escalate：{summary}")
        ctx.check(all(any(e["ev"] == "close" for e in per.get(i, [])) for i in ids), f"6 列應全 closed：{summary}（額度讀不到時為 deferred(quota)，屬 ENV）")
        ev(ctx, "all_closed_none_escalated", f"6 列全 closed、0 列 escalated；共 {sum(1 for e in events if e['ev'] == 'attempt' and e.get('reason') == 'window_cap')} 次 window_cap 排隊")
        start_order: list[str] = []
        for e in events:
            if e["ev"] == "start" and e["id"] not in start_order:
                start_order.append(e["id"])
        opens = {e["id"]: e["ts"] for e in events if e["ev"] == "open"}
        queue_order = sorted(ids, key=lambda i: (opens[i], i))
        ctx.check(start_order == queue_order, f"start 先後應等於排隊鍵 (open.ts, id) 順序：start={start_order} 排隊鍵={queue_order}")
        ev(ctx, "fifo_start_order", f"首次 start 順序 {start_order} ＝ 排隊鍵順序")
        interactive = [e for e in events if e["ev"] == "attempt" and e.get("result") == "deferred" and e.get("reason") == "interactive"]
        ctx.check(not interactive, f"deferrals（interactive 讓路）應全 0：{interactive}")
        ev(ctx, "zero_deferrals", "interactive 讓路次數＝0（window_cap 排隊不計 deferrals，D-11）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp56.CARRIER, rv_wp56.ASSERTS = "S＋R", ("all_closed_none_escalated", "fifo_start_order", "zero_deferrals")


# ───────────────────────── E2E-WP-73：sched 鎖縮範圍（夾具 RV-T-soak／RV-T-sched） ─────────────────────────
SOAK_WAIT_S = 90  # 不持鎖的長等待（須 > 注入的取鎖逾時，才能區分「整案持鎖」與「區段持鎖」）
LOCK_TIMEOUT_INJECTED_S = 30
_ENV_SYNC_DIR, _ENV_TAG, _ENV_HOLD = "RV_T_SYNC_DIR", "RV_T_TAG", "RV_T_SOAK_HOLD_WHOLE"
_MARKER = "soak_waiting"


def _fixture_env() -> tuple[Path, str]:
    raw, tag = os.environ.get(_ENV_SYNC_DIR), os.environ.get(_ENV_TAG)
    if not raw or not tag:
        raise EnvMissing("RV-T-soak／RV-T-sched 是 E2E-WP-73 的內層夾具（role=fixture），只在 RV-WP73 的子行程環境下執行；一般執行不得算綠")
    return Path(raw), tag


def _fixture_register(ctx: CaseContext, name: str) -> str:
    run_at = (datetime.now().astimezone() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:00")
    ctx.check(bool(ctx.sched_register(name, run_at, "-c pass")["next_run_time"]), f"{name} 註冊後沒有 NextRunTime")
    return sched.rv_name(name)


@case("RV-T-soak", "workprogress", refs=(), sched=True, sched_scope="section")  # role=fixture（cases.json）：夾具不是任何 E2E 的載具，refs 必為空
def rv_t_soak(ctx: CaseContext) -> None:
    """E2E-WP-73 夾具（soak 通道角色）：先短暫持鎖建一個沙盒前綴排程，再 `SOAK_WAIT_S` 秒**不持鎖**等待（標記檔通知對手），最後持鎖撤銷。
    環境 `RV_T_SOAK_HOLD_WHOLE=1`＝對照組：把建、等、撤整段包在同一把鎖內（修前的整案持鎖行為）。"""
    sync_dir, tag = _fixture_env()
    hold = os.environ.get(_ENV_HOLD) == "1"
    name = f"RV_T_soak_{tag}"
    if hold:
        with ctx.sched_section():
            _fixture_register(ctx, name)
            (sync_dir / _MARKER).write_text("hold-whole\n", encoding="utf-8")
            time.sleep(SOAK_WAIT_S)
            ctx.check(leases.revoke_sched(name), f"{name} 撤銷後仍在")
    else:
        with ctx.sched_section():
            _fixture_register(ctx, name)
        (sync_dir / _MARKER).write_text("lock-free\n", encoding="utf-8")
        time.sleep(SOAK_WAIT_S)
        with ctx.sched_section():
            ctx.check(leases.revoke_sched(name), f"{name} 撤銷後仍在")
    ctx.evidence(f"RV-T-soak 等待 {SOAK_WAIT_S} 秒（{'整段持鎖' if hold else '不持鎖'}）後撤銷 {name}")


@case("RV-T-sched", "workprogress", refs=(), sched=True, sched_scope="section")  # role=fixture（cases.json）
def rv_t_sched(ctx: CaseContext) -> None:
    """E2E-WP-73 夾具（一般通道角色）：等 RV-T-soak 進入不持鎖等待後，持鎖建／撤一個沙盒前綴排程；取鎖逾時由環境 `REALVERIFY_SCHED_LOCK_TIMEOUT_S` 注入。"""
    sync_dir, tag = _fixture_env()
    deadline = time.monotonic() + 120
    while not (sync_dir / _MARKER).is_file():
        ctx.check(time.monotonic() < deadline, "等不到 RV-T-soak 進入等待期的標記檔")
        time.sleep(0.5)
    name = f"RV_T_sched_{tag}"
    with ctx.sched_section():  # 逾時＝TimeoutError（整案持鎖對照組的預期結果）
        _fixture_register(ctx, name)
        ctx.check(leases.revoke_sched(name), f"{name} 撤銷後仍在")
    ctx.evidence(f"RV-T-sched 在 RV-T-soak 等待期內取鎖建／撤 {name}（未逾時）")


_CHILD_CODE = ("import sys; sys.path.insert(0, sys.argv[1]); "
               "from lib.realverify import runner; from lib.realverify.cases import discover; "
               "cs = discover(); sys.exit(runner.run(sys.argv[2], [cs[sys.argv[2]]], write_ledger=False))")


def _spawn_fixture(case_id: str, sync_dir: Path, tag: str, *, hold: bool, lock_timeout_s: int | None) -> subprocess.Popen:
    env = {**os.environ, "PYTHONUTF8": "1", _ENV_SYNC_DIR: str(sync_dir), _ENV_TAG: tag}
    env.pop(sched.LOCK_TIMEOUT_ENV, None)
    env.pop(_ENV_HOLD, None)
    # 全域排程鎖落在 TEMP：兩支夾具共用同一個私有 TEMP ⇒ 彼此照樣搶同一把鎖（本案要量的就是這個），
    # 但不與同機別的 realverify 共用（別人持鎖時夾具會等到逾時，紅的不是被測物）
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(sync_dir)
    if hold:
        env[_ENV_HOLD] = "1"
    if lock_timeout_s is not None:
        env[sched.LOCK_TIMEOUT_ENV] = str(lock_timeout_s)
    return subprocess.Popen([PY, "-c", _CHILD_CODE, str(REPO / "tools"), case_id], cwd=str(REPO), env=env, stdout=subprocess.PIPE,  # noqa: S603
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=_NOWIN)


def _pair(tag: str, *, hold: bool) -> tuple[int, str, int, str]:
    """並行起 soak 與 sched 夾具（各自一個 realverify 行程，不寫帳）；只有 sched 夾具帶取鎖逾時注入。回 (soak rc, soak 輸出, sched rc, sched 輸出)。"""
    sync_dir = Path(tempfile.mkdtemp(prefix=f"rv_wp73_sync_{tag}_"))
    try:
        soak = _spawn_fixture("RV-T-soak", sync_dir, tag, hold=hold, lock_timeout_s=None)
        sch = _spawn_fixture("RV-T-sched", sync_dir, tag, hold=hold, lock_timeout_s=LOCK_TIMEOUT_INJECTED_S)
        try:
            out_soak = soak.communicate(timeout=SOAK_WAIT_S + 300)[0]
            out_sch = sch.communicate(timeout=300)[0]
        finally:
            for proc in (soak, sch):
                if proc.poll() is None:
                    proc.kill()
        return soak.returncode, out_soak, sch.returncode, out_sch
    finally:
        shutil.rmtree(sync_dir, ignore_errors=True)


@case("RV-WP73", "workprogress", lease_minutes=30, refs=("E2E-WP-73", "REQ-WP-110"), sched=True, sched_scope="section")
def rv_wp73(ctx: CaseContext) -> None:
    """E2E-WP-73：兩個 `uses_sched` 夾具並行（各一個 realverify 行程）。修復版：RV-T-sched 以 `REALVERIFY_SCHED_LOCK_TIMEOUT_S`＝30 取鎖，
    在 RV-T-soak 90 秒不持鎖等待期間仍不逾時、兩者皆 PASS；對照組（RV-T-soak 改回整段持鎖 90 秒 > 30）：RV-T-sched 取鎖逾時失敗，證明本案例能觸發 bug；
    結束後夾具前綴排程 0 殘留。本案例自己不持鎖（兩個夾具要取同一把鎖，整案持鎖會互鎖）。
    偏離 TCS：夾具不經 OIR 驅動器通道（`--job-env` 白名單載不了逾時變數、案例模組 KIND 是模組級），直接以兩個 realverify 子行程並行。"""
    _need_windows()
    tag = uuid.uuid4().hex[:8]
    try:
        rc_soak, out_soak, rc_sch, out_sch = _pair(tag, hold=False)
        ctx.check(rc_soak == 0 and "REALVERIFY_VERDICT=pass" in out_soak, f"修復版 RV-T-soak 應 PASS：rc={rc_soak}\n{out_soak[-600:]}")
        ctx.check(rc_sch == 0 and "REALVERIFY_VERDICT=pass" in out_sch, f"修復版 RV-T-sched（取鎖逾時 {LOCK_TIMEOUT_INJECTED_S} 秒）應在 soak 的 {SOAK_WAIT_S} 秒等待期內取到鎖：rc={rc_sch}\n{out_sch[-600:]}")
        ctx.check("等不到 schtasks 全域鎖" not in out_sch, f"修復版不得有取鎖逾時：{out_sch[-300:]}")
        ev(ctx, "fixed_no_lock_timeout", f"修復版兩夾具皆 PASS（soak rc={rc_soak}、sched rc={rc_sch}）；sched 逾時注入 {LOCK_TIMEOUT_INJECTED_S} 秒 < soak 不持鎖等待 {SOAK_WAIT_S} 秒，仍未逾時")
        ctl_soak, ctl_out_soak, ctl_sch, ctl_out_sch = _pair(tag, hold=True)
        ctx.check(ctl_sch != 0 and "等不到 schtasks 全域鎖" in ctl_out_sch, f"對照組（整段持鎖 {SOAK_WAIT_S} 秒 > {LOCK_TIMEOUT_INJECTED_S} 秒）RV-T-sched 應取鎖逾時失敗：rc={ctl_sch}\n{ctl_out_sch[-600:]}")
        ctx.check(ctl_soak == 0, f"對照組 RV-T-soak 自己應 PASS（它是持鎖的一方）：rc={ctl_soak}\n{ctl_out_soak[-400:]}")
        ev(ctx, "control_lock_timeout", f"對照組 RV-T-sched rc={ctl_sch} 取鎖逾時（證明案例能觸發 bug）；RV-T-soak rc={ctl_soak}")
        leftovers = [n for n in sched.list_rv() if tag in n]
        ctx.check(not leftovers, f"夾具前綴排程應 0 殘留：{leftovers}")
        ev(ctx, "fixture_schedules_cleared", f"標籤 {tag} 的夾具排程 0 殘留（修復版與對照組各一輪）")
    finally:
        for name in [n for n in sched.list_rv() if tag in n]:
            leases.revoke_sched(name)


rv_wp73.CARRIER, rv_wp73.ASSERTS = "S＋R", ("fixed_no_lock_timeout", "control_lock_timeout", "fixture_schedules_cleared")
