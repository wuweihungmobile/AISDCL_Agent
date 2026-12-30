# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（A6g；驅動器真排程與真視窗類，自 wp_e2e_batch 拆出以守 LOC 分級）：以 TCS-WorkProgress 逐條 E2E-WP 補案例——真 CLI／真逐字稿／真 `claude -p`／真 git。
不開互動視窗、不登記任何排程。沙盒 OIR 走 `openitems --root <沙盒> --trace-dir <沙盒>/traces`。"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from lib import proc_identity
from lib.proc_tree import kill_pid_tree

from ..driver import EnvMissing
from ..sandbox import REPO, projects_dir
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, axis, get_task, ps, run, write_quota
from .wp_e2e_batch import _last
from .wp_oir import CLI, LEDGER_REL, oi, seed_docs

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ───────────────────────── E2E-WP-02：驅動器真排程（沙盒前綴） ─────────────────────────
@case("RV-WP02", "workprogress", refs=("E2E-WP-02", "REQ-WP-10", "REQ-WP-18"), sched=True)
def rv_wp02(ctx: CaseContext) -> None:
    """真 schtasks＋真 `drive`：載具＝`tools/probe/openitems_drive_e2e.py`（排程名一律沙盒前綴 `AutoSDD_OpenItemSbx_<8 碼>_`、
    finally 撤銷並斷言 0 殘留、前後各列一次真 `AutoSDD_OpenItem_*` 須相同）。逐列獨立回讀 NextRunTime 等於 `drive` 憑證；
    等排程真觸發後 start／每窗名額／重排。只認載具 `OPENITEMS_DRIVE_E2E=pass`；額度帶偏高時 pass 路徑被載具標 SKIP（屬 E2E-WP-03），
    本案例不宣稱它（記在 notes），E2E-WP-03 另案待額度空檔。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    p = subprocess.run([PY, str(REPO / "tools" / "probe" / "openitems_drive_e2e.py")], cwd=str(REPO), env={**os.environ, "PYTHONUTF8": "1"},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1500, creationflags=_NOWIN)
    out = p.stdout + p.stderr
    last = _last(out)
    m = re.match(r"OPENITEMS_DRIVE_E2E=(\w[\w-]*) checks=(\d+) failed=(\d+) skipped=(.*)", last)
    ctx.check(m is not None, f"載具末行格式不符（rc={p.returncode}）：{last!r}\n{out[-500:]}")
    fails = [ln for ln in out.splitlines() if ln.startswith("[FAIL]")]
    ctx.check(m[1] == "pass" and not fails, f"載具判 {m[1]}：{fails[:4]}")
    # 額度帶偏高時載具把 pass 路徑標 SKIP（驅動器讓路）——那是 E2E-WP-03 的內容，不是本案例（E2E-WP-02：憑證＝NextRunTime、可撤銷）的判準；如實寫進證據、不宣稱 pass 路徑
    if m[4].strip() != "[]":
        ctx.notes.append(f"載具 skipped={m[4]}（額度讓路；pass 路徑屬 E2E-WP-03，未在本案例宣稱）")
    ev(ctx, "drive_credential_and_cleanup", f"{m[0]}（獨立回讀 NextRunTime＝drive 憑證；沙盒前綴排程 0 殘留；真 AutoSDD_OpenItem_* 未碰）")


def mark_human_present(ctx: CaseContext, sb) -> None:
    """讓沙盒呈現「有真人在場」：OIR 的互動判準只認 `origin.kind=human` 提示（OI-20261209-011 D2），
    而真 `claude -p` 的逐字稿沒有 `origin`（entrypoint=sdk-cli），所以真回合之後補一筆真人提示記錄。"""
    path = ctx.transcript(sb).path
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    record = {"type": "user", "origin": {"kind": "human"}, "timestamp": stamp,
              "message": {"role": "user", "content": "RV 沙盒：真人提示（互動在場）"}}
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


# ───────────────────────── 驅動器讓路（真 run-driver 行程；沙盒前綴排程） ─────────────────────────
def _drive_setup(ctx: CaseContext, sb) -> str:
    """沙盒 OIR＋沙盒前綴；前綴寫進 `traces/oldwin/task_prefix`，讓 runner 的 `Sandbox.cleanup` 也會撤掉該前綴全部排程。"""
    import uuid  # noqa: PLC0415

    seed_docs(sb)
    prefix = f"AutoSDD_OpenItemSbx_{uuid.uuid4().hex[:8]}_"
    sb.write_file("traces/oldwin/task_prefix", prefix + "\n")
    pp = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg.update(task_prefix=prefix, stagger_minutes=0, retry_backoff_minutes=3, busy_backoff_minutes=3)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")
    return prefix


def _prefix_tasks(prefix: str) -> dict:
    from lib.openitems import schedcache  # noqa: PLC0415

    return schedcache.WindowsBackend().list_tasks(prefix) or {}


def oi_api():
    """`lib.openitems` 的 drive／ledger／params／throttle／fold 五個模組（命名空間）。要在行程內重演 OIR 判準的案例（RV-WP23）一律經此閘；
    openitems 越界 import 只開在本檔（存量已登記），別檔不另開（OI-20261208-017 套件邊界鎖）。"""
    from types import SimpleNamespace  # noqa: PLC0415

    from lib.openitems import drive, ledger, params, throttle  # noqa: PLC0415
    from lib.openitems.fold import fold  # noqa: PLC0415

    return SimpleNamespace(drive=drive, ledger=ledger, params=params, throttle=throttle, fold=fold)


def _prefix_next_runs(prefix: str) -> list:
    """前綴下各排程 NextRunTime（aware datetime，已排序）；解析判準與 OIR 帳本同一份（`lib.openitems.ledger.parse_ts`）。"""
    from lib.openitems.ledger import parse_ts  # noqa: PLC0415

    return sorted(parse_ts(v) for v in _prefix_tasks(prefix).values())


def _register_far_task(task: str, at, argv: list[str], cwd: str, expire_at):
    """真 `schedcache.WindowsBackend().register`（回讀的 NextRunTime 憑證；失敗回空）。openitems 越界 import 只開在本檔（存量已登記）。"""
    from lib.openitems import schedcache  # noqa: PLC0415

    return schedcache.WindowsBackend().register(task, at, argv, cwd, expire_at=expire_at)


def _disarm_prefix(prefix: str) -> list[str]:
    from lib.openitems import schedcache  # noqa: PLC0415

    be = schedcache.WindowsBackend()
    for name in list(_prefix_tasks(prefix)):
        be.unregister(name)
    return sorted(_prefix_tasks(prefix))


def _open_and_drive(sb) -> tuple[str, dict]:
    o = oi(sb, "open", "--title", "沙盒驅動列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto", "--check", '{"realverify":"RV-L1"}', "--by", "human")
    m = re.search(r"(OI-\d{8}-\d{3})", o.stdout + o.stderr)
    if o.returncode != 0 or m is None:
        raise AssertionError(f"立案失敗 rc={o.returncode} {o.stdout[-200:]}{o.stderr[-200:]}")
    d = oi(sb, "drive", m[1])
    if d.returncode != 0 or "OPENITEMS_DRIVE=ok" not in d.stdout:
        raise AssertionError(f"drive 失敗 rc={d.returncode} {d.stdout[-300:]}{d.stderr[-300:]}")
    rows = [json.loads(ln) for ln in (sb.root / LEDGER_REL).read_text(encoding="utf-8").splitlines() if ln.strip()]
    return m[1], [r for r in rows if r["ev"] == "drive" and r["id"] == m[1]][-1]


def _run_driver(sb, item: str, task: str, env_extra: dict | None = None):
    return run([PY, CLI, "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"), "run-driver", item, "--task", task], cwd=sb.root, env=sb.env(env_extra), timeout=300)


def _events_of(sb, item: str) -> list[dict]:
    rows = [json.loads(ln) for ln in (sb.root / LEDGER_REL).read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [r for r in rows if r["id"] == item]


@case("RV-WP24", "workprogress", refs=("E2E-WP-24", "REQ-WP-12"), sched=True)
def rv_wp24(ctx: CaseContext) -> None:
    """沙盒：真 `claude -p` 剛做完一回合（沙盒 slug 下有近期主控對話記錄）時，真 `run-driver` 行程觸發 ⇒ 讓路
    `attempt(deferred, interactive)`、失敗次數不變、重排新 drive（排程器現查 NextRunTime）。排程名一律沙盒前綴、finally 全撤並斷言 0 殘留。
    OI-20261229-003：預設（不帶放行開關）花 token 的項目不起跑、交主控（`convert`／`no_main_agent`）；讓路判準在開關打開的對照組驗。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # drive 需沙盒租約（sandbox_no_lease）
    try:
        r = ctx.run_claude(sb, "Reply with exactly: RV_WP24_BUSY", timeout_s=150)
        ctx.check(r.rc == 0, f"主控回合 rc={r.rc}")
        mark_human_present(ctx, sb)
        held, held_drv = _open_and_drive(sb)
        out0 = _run_driver(sb, held, held_drv["task"])  # 預設：不帶開關
        conv = [e for e in _events_of(sb, held) if e["ev"] == "convert"]
        ctx.check("OPENITEMS_DRIVER=handed_to_main" in _last(out0.stdout) and bool(conv) and "no_main_agent" in str(conv[-1].get("why")), f"預設應交主控：{_last(out0.stdout)!r} {conv} {out0.stderr[-200:]}")
        ctx.check(not [e for e in _events_of(sb, held) if e["ev"] in ("start", "attempt")], f"被拒的項目不得起跑或記次：{_events_of(sb, held)}")
        ctx.evidence(f"RV-WP24 預設（不帶開關）：{_last(out0.stdout)}；convert(work) no_main_agent、無 start／attempt")
        item, drv = _open_and_drive(sb)
        out = _run_driver(sb, item, drv["task"], {"AUTOSDD_HEADLESS_AUTOSTART": "1"})
        last = _last(out.stdout)
        ctx.check(out.returncode == 0 and "OPENITEMS_DRIVER=deferred" in last and "reason=interactive" in last, f"run-driver 應讓路 deferred(interactive)：rc={out.returncode} {last!r} {out.stderr[-200:]}")
        evs = _events_of(sb, item)
        att = [e for e in evs if e["ev"] == "attempt"]
        ctx.check(len(att) == 1 and att[0]["result"] == "deferred" and att[0].get("reason") == "interactive", f"attempt 應只有一筆 deferred(interactive)：{att}")
        drives = [e for e in evs if e["ev"] == "drive"]
        ctx.check(len(drives) == 2 and drives[-1]["task"] != drv["task"], f"應重排出新的 drive：{[d['task'] for d in drives]}")
        live = _prefix_tasks(prefix)
        ctx.check(drives[-1]["task"] in live and bool(live[drives[-1]["task"]]), f"排程器現查：新工作應存在且 NextRunTime 非空：{live}")
        ev(ctx, "deferred_interactive_redrive", f"run-driver 末行 {last}；attempt(deferred,interactive)×1、無 fail；重排新 drive {drives[-1]['task']} NextRunTime={live[drives[-1]['task']]}")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


@case("RV-WP25", "workprogress", refs=("E2E-WP-25", "REQ-WP-13"), sched=True, lease_minutes=300)
def rv_wp25(ctx: CaseContext) -> None:
    """沙盒：真 `run-driver` 行程環境把額度收斂門檻設為 1（`AUTOSDD_QUOTA_CONVERGE_PCT=1`、NOTICE=0；`quota_policy` 既有鍵）⇒
    `deferred(quota)`；重排時刻 ≥ 該行程觀測到的 reset（以同環境另跑 `--pace` 取短窗剩餘分鐘）。前綴排程 finally 全撤。
    OI-20261229-003：預設（不帶放行開關）花 token 的項目先交主控、不看額度；額度延後在開關打開的對照組驗。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # drive 需沙盒租約；重排到 reset 後，租約要蓋得到五小時窗
    envx = {"AUTOSDD_QUOTA_CONVERGE_PCT": "1", "AUTOSDD_QUOTA_NOTICE_PCT": "0"}
    try:
        held, held_drv = _open_and_drive(sb)
        out0 = _run_driver(sb, held, held_drv["task"], envx)  # 預設：不帶開關
        conv = [e for e in _events_of(sb, held) if e["ev"] == "convert"]
        ctx.check("OPENITEMS_DRIVER=handed_to_main" in _last(out0.stdout) and bool(conv) and "no_main_agent" in str(conv[-1].get("why")), f"預設應交主控：{_last(out0.stdout)!r} {conv} {out0.stderr[-200:]}")  # noqa: E501
        ctx.check(not [e for e in _events_of(sb, held) if e["ev"] in ("start", "attempt")], f"被拒的項目不得起跑或記次：{_events_of(sb, held)}")  # noqa: E501
        ctx.evidence(f"RV-WP25 預設（不帶開關）：{_last(out0.stdout)}；convert no_main_agent、無 start／attempt")
        envx["AUTOSDD_HEADLESS_AUTOSTART"] = "1"  # 對照組：原斷言
        # 沙盒額度快取放一筆可重現的讀數（短窗剩 240 分）：沙盒冷快取會去問真端點，429 時量不到、本案就無從判
        write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
        item, drv = _open_and_drive(sb)
        pace = run([PY, str(REPO / "tools" / "session_resume_planner.py"), "--pace"], cwd=REPO, env=sb.env(envx), timeout=120)
        mins = [float(x) for x in re.findall(r"kind=(?:session|five_hour) \d+% 剩 (\d+) 分鐘", pace.stdout)]
        ctx.check(bool(mins), f"--pace 取不到短窗剩餘分鐘：{pace.stdout[:200]}")
        t0 = datetime.now().astimezone()
        out = _run_driver(sb, item, drv["task"], envx)
        last = _last(out.stdout)
        ctx.check(out.returncode == 0 and "OPENITEMS_DRIVER=deferred" in last and "reason=quota" in last, f"應 deferred(quota)：rc={out.returncode} {last!r} {out.stderr[-200:]}")
        drives = [e for e in _events_of(sb, item) if e["ev"] == "drive"]
        ctx.check(len(drives) == 2, f"應重排新 drive：{len(drives)}")
        at = datetime.fromisoformat(drives[-1]["at"])
        floor = t0 + timedelta(minutes=min(mins)) - timedelta(minutes=2)  # --pace 兩次呼叫間的分鐘取整裕度
        ctx.check(at >= floor, f"重排時刻 {at.isoformat()} 應 ≥ 觀測 reset（約 {floor.isoformat()}）")
        ev(ctx, "deferred_quota_after_reset", f"{last}；重排 at={drives[-1]['at']} ≥ reset≈{(t0 + timedelta(minutes=min(mins))).isoformat(timespec='minutes')}（短窗剩 {min(mins):.0f} 分）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


# ───────────────────────── E2E-WP-03／04／05／46：驅動器外層載具（真排程觸發 run-driver；r5 REQ-WP-103／104） ─────────────────────────
_WAIT_TRIGGER_S = 480  # 排程器真觸發＋驅動器跑完的上界（一次性排程約 now＋1～2 分；retry_backoff 3 分）


def _wait_events(sb, item: str, pred, timeout_s: float = _WAIT_TRIGGER_S, poll_s: float = 2.0) -> list[dict]:
    """輪詢沙盒 OIR 帳本，直到該項事件滿足 `pred(events)`；逾時回最後一次事件（呼叫端斷言）。"""
    end = time.monotonic() + timeout_s
    evs = _events_of(sb, item)
    while time.monotonic() < end:
        evs = _events_of(sb, item)
        if pred(evs):
            break
        time.sleep(poll_s)
    return evs


def _open_item(sb, kind: str, check: dict, extra: tuple[str, ...] = ()) -> str:
    o = oi(sb, "open", "--title", "沙盒外層載具列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", kind,
           "--check", json.dumps(check), *extra, "--by", "human")
    m = re.search(r"(OI-\d{8}-\d{3})", o.stdout + o.stderr)
    if o.returncode != 0 or m is None:
        raise AssertionError(f"立案失敗 rc={o.returncode} {o.stdout[-200:]}{o.stderr[-200:]}")
    d = oi(sb, "drive", m[1])
    if d.returncode != 0 or "OPENITEMS_DRIVE=ok" not in d.stdout:
        raise AssertionError(f"drive 失敗 rc={d.returncode} {d.stdout[-300:]}{d.stderr[-300:]}")
    return m[1]


def _attempts(evs: list[dict]) -> list[dict]:
    return [e for e in evs if e["ev"] == "attempt"]


_SWITCH_SHIM = """import os
import runpy
import sys

os.environ["AUTOSDD_HEADLESS_AUTOSTART"] = "1"
sys.argv = sys.argv[1:]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _switch_on_tasks(sb, prefix: str) -> None:
    """對照組載具（排程器仍照原時刻真觸發）：前綴下尚未包裝的工作，Action 改為先經沙盒墊片設 `AUTOSDD_HEADLESS_AUTOSTART=1` 再跑原腳本。
    排程行程不繼承測試行程的環境、`--job-env` 也不轉送該開關。重排出的新工作要再呼叫一次；已包裝者略過。"""
    if not (shim := sb.root / "traces" / "headless_on.py").is_file():
        sb.write_file("traces/headless_on.py", _SWITCH_SHIM)
    lit = str(shim).replace("'", "''")
    rc, out = ps("$ErrorActionPreference='Stop'; "
                 f"Get-ScheduledTask -TaskName '{prefix}*' -ErrorAction SilentlyContinue | ForEach-Object {{ $a = $_.Actions[0]; "
                 "if ($a.Arguments -notlike '*headless_on.py*') { "
                 f"$n = New-ScheduledTaskAction -Execute $a.Execute -Argument ('\"{lit}\" ' + $a.Arguments) -WorkingDirectory $a.WorkingDirectory; "
                 "Set-ScheduledTask -TaskName $_.TaskName -Action $n | Out-Null } }")
    if rc != 0:
        raise AssertionError(f"包裝排程 Action 失敗 rc={rc}：{out[-300:]}")

def _expect_handed_to_main(ctx: CaseContext, sb, item: str) -> None:
    """OI-20261229-003 預設半：真排程觸發的 `run-driver` 不帶放行開關 ⇒ 花 token 的項目 `convert`（no_main_agent）、無 start／attempt。"""
    evs = _wait_events(sb, item, lambda e: any(x["ev"] in ("convert", "start") for x in e))
    conv = [e for e in evs if e["ev"] == "convert"]
    ctx.check(bool(conv) and "no_main_agent" in str(conv[-1].get("why")) and not [e for e in evs if e["ev"] in ("start", "attempt")], f"真排程到點應被拒交主控：{evs}")
    ev(ctx, "default_handed_to_main", "真排程觸發 run-driver：convert no_main_agent、無 start／attempt")


def _registered_driver_argv(ctx: CaseContext, sb, item: str, prefix: str) -> list[str]:
    """對照組載具：取該項最新 drive 在排程器登記的 Action 引數、撤掉排程；回子行程 argv。"""
    task = [e for e in _events_of(sb, item) if e["ev"] == "drive"][-1]["task"]
    registered = get_task(task)
    ctx.check(registered is not None, f"排程器查不到待跑工作 {task}：{_events_of(sb, item)}")
    args = [p.strip('"') for p in shlex.split(registered["arguments"], posix=False)]
    ctx.check("run-driver" in args and task in args, f"Action 引數不是本項的 run-driver：{args}")
    ctx.check(not _disarm_prefix(prefix), "撤不掉排程（到點的第二個行程會混進事件序）")
    return [PY, *args]


def _run_registered_driver(ctx: CaseContext, sb, item: str, prefix: str) -> str:
    """子行程帶放行開關直接跑完登記的 `run-driver`；回輸出。"""
    r = run(_registered_driver_argv(ctx, sb, item, prefix), cwd=sb.root, env=sb.env({"AUTOSDD_HEADLESS_AUTOSTART": "1"}), timeout=600)
    return r.stdout + r.stderr

@case("RV-WP03", "workprogress", lease_minutes=30, refs=("E2E-WP-03",), sched=True)
def rv_wp03(ctx: CaseContext) -> None:
    """E2E-WP-03：沙盒 OIR 一列 auto（check＝RV-L1）。OI-20261229-003 分兩半：預設（真排程觸發、不帶放行開關）花 token 的項目交主控、一次性排程自刪；
    對照組（子行程帶 `AUTOSDD_HEADLESS_AUTOSTART=1` 跑排程器登記的同一組 Action 引數）：執行中取樣一次（`start` 已落、尚無 attempt）
    排程器無待跑的下次時間、`openitems list` 仍判 driven；結束後帳本有 attempt(pass)＋close、證據引沙盒結果帳 RV-L1 pass 列。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約（sandbox_no_lease）
    try:
        held = _open_item(sb, "auto", {"realverify": "RV-L1"})
        _expect_handed_to_main(ctx, sb, held)
        time.sleep(5)
        ctx.check(not _prefix_tasks(prefix), f"一次性排程應自刪：{_prefix_tasks(prefix)}")
        ev(ctx, "task_self_deleted", "真排程觸發完成後前綴排程 0 殘留")
        write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])  # 對照組：沙盒冷額度快取不去問真端點
        item = _open_item(sb, "auto", {"realverify": "RV-L1"})
        argv = _registered_driver_argv(ctx, sb, item, prefix)
        with (sb.root / "driver_switch.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(argv, cwd=str(sb.root), env=sb.env({"AUTOSDD_HEADLESS_AUTOSTART": "1"}), stdout=log, stderr=subprocess.STDOUT, creationflags=_NOWIN)
            try:
                evs = _wait_events(sb, item, lambda e: any(x["ev"] == "start" for x in e) or bool(_attempts(e)), poll_s=0.3)
                ctx.check(any(x["ev"] == "start" for x in evs) and not _attempts(evs), f"取樣窗（已 start、尚無 attempt）沒抓到：{evs}")
                live = _prefix_tasks(prefix)
                lst = oi(sb, "list").stdout
                ctx.check(not any(live.values()) and re.search(re.escape(item) + r".*driven", lst) is not None and "undriven" not in lst.split(item)[-1].split("\n")[0],
                          f"執行中應 NextRunTime 為空且 list 判 driven：{live} / {lst[-300:]}")
                ev(ctx, "driven_during_run", f"start 已落、尚無 attempt 時取樣：排程 NextRunTime 為空、list 判 driven（{item}）")
                proc.wait(timeout=600)
            finally:
                if proc.poll() is None:
                    kill_pid_tree(proc.pid, proc_identity.created_filetime(proc.pid))
        evs = _wait_events(sb, item, lambda e: any(x["ev"] == "close" for x in e), timeout_s=60)
        att, closes = _attempts(evs), [e for e in evs if e["ev"] == "close"]
        ctx.check(att and att[-1].get("result") == "pass" and closes, f"應 attempt(pass)＋close：{[(e['ev'], e.get('result')) for e in evs]}（額度讓路時為 ENV，非功能失敗）")
        led = (sb.root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md")
        cited = json.dumps(closes[-1], ensure_ascii=False)
        # 內層 RV-L1 的結果帳寫在驅動器的 repo 根、不在沙盒根（_judge 的沙盒根分支）：證據認沙盒帳列，或內層 stdout 的 pass 判決末行
        sandbox_row = led.is_file() and "RV-L1" in led.read_text(encoding="utf-8")
        ctx.check("RV-L1" in cited and (sandbox_row or "REALVERIFY_VERDICT=pass" in cited), f"close 證據應引 RV-L1 pass（沙盒帳列或內層 pass 判決）：{cited[:200]}")
        ev(ctx, "close_cites_ledger", f"close 證據引 RV-L1 帳列：{json.dumps(closes[-1].get('evidence', ''), ensure_ascii=False)[:160]}")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")

rv_wp03.CARRIER, rv_wp03.ASSERTS = "S＋R", ("driven_during_run", "close_cites_ledger", "task_self_deleted")


@case("RV-WP04", "workprogress", lease_minutes=40, refs=("E2E-WP-04", "REQ-WP-05", "REQ-WP-15", "REQ-WP-103", "REQ-WP-104"), sched=True)
def rv_wp04(ctx: CaseContext) -> None:
    """E2E-WP-04 外層案例：沙盒 auto 列 check＝必敗夾具 RV-OI1（`role=fixture`）。
    OI-20261229-003 分兩半：預設（真排程觸發、不帶放行開關）花 token 的項目交主控、零起跑零記次零重排；
    對照組（子行程帶 `AUTOSDD_HEADLESS_AUTOSTART=1` 跑排程器登記的同一組 Action 引數）兩次：第 1 次 attempt(fail)＋新 drive（排程器查得到）；
    第 2 次 escalated；之後真 `claude -p` 於沙盒的 SessionStart 簡報含該 id。外層成立即 PASS（內層夾具維持必敗）。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約（sandbox_no_lease）
    try:
        held = _open_item(sb, "auto", {"realverify": "RV-OI1"})
        _expect_handed_to_main(ctx, sb, held)
        time.sleep(5)
        ctx.check(not _prefix_tasks(prefix), f"交主控後不得重排、一次性排程應自刪：{_prefix_tasks(prefix)}")
        write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])  # 對照組：沙盒冷額度快取不去問真端點
        item = _open_item(sb, "auto", {"realverify": "RV-OI1"})
        out = _run_registered_driver(ctx, sb, item, prefix)
        evs = _events_of(sb, item)
        a1 = _attempts(evs)
        ctx.check(a1 and a1[0].get("result") == "fail", f"第 1 次應 attempt(fail)：{[(e['ev'], e.get('result'), e.get('reason')) for e in evs]} {out[-300:]}")
        drives = [e for e in evs if e["ev"] == "drive"]
        ctx.check(len(drives) >= 2 and drives[-1]["task"] != drives[0]["task"],
                  f"第 1 次失敗後應重排新 drive：{[d['task'] for d in drives]}；事件={[(e['ev'], e.get('result'), e.get('reason')) for e in evs]} {out[-300:]}")
        live = _prefix_tasks(prefix)
        ctx.check(bool(live.get(drives[-1]["task"])), f"排程器現查：重排的工作應存在且 NextRunTime 非空：{live}")
        ev(ctx, "first_fail_redrive", f"attempt#1 fail；新 drive {drives[-1]['task']}")
        out = _run_registered_driver(ctx, sb, item, prefix)
        evs = _events_of(sb, item)
        esc = [e for e in evs if e["ev"] == "escalate"]
        ctx.check(len(_attempts(evs)) == 2 and esc, f"第 2 次失敗應 escalate：{[(e['ev'], e.get('result')) for e in evs]} {out[-300:]}")
        ev(ctx, "escalated", f"attempt×{len(_attempts(evs))} 後 escalate reason={esc[-1].get('reason')}")
        sb.add_repo_hook("SessionStart", ".claude/hooks/context_budget_guard.py")
        r = ctx.run_claude(sb, "Reply with exactly: ok", timeout_s=150)
        ctx.check(r.rc == 0, f"真 claude -p rc={r.rc} {r.stderr[:200]}")
        raw = ctx.transcript(sb).path.read_text(encoding="utf-8", errors="replace")
        ctx.check(item in raw, f"SessionStart 簡報應含 escalated 項 {item}")
        ev(ctx, "briefing_has_id", f"真 claude -p 的 SessionStart 簡報含 {item}")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")

rv_wp04.CARRIER, rv_wp04.ASSERTS = "S＋C＋R", ("first_fail_redrive", "escalated", "briefing_has_id")


def _census_base_args() -> list[str]:
    """`waste_census` 的逐字稿目錄：本 repo 的 slug 目錄；在 git worktree 內它不存在（逐字稿屬主 repo），改指主 repo 的 slug 目錄；
    都沒有＝環境缺件（不偽造）。回要附加的 argv 片段。"""
    def slug_dir(root) -> Path:
        return projects_dir() / re.sub(r"[^A-Za-z0-9]", "-", str(root))
    if slug_dir(REPO).is_dir():
        return []
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],  # noqa: S603, S607
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    main_root = Path(r.stdout.strip()).parent if r.returncode == 0 and r.stdout.strip() else None
    if main_root and slug_dir(main_root).is_dir():
        return ["--base", str(slug_dir(main_root))]
    raise EnvMissing(f"無真逐字稿目錄可供 waste_census 量測：{slug_dir(REPO)}")


@case("RV-WP05", "workprogress", lease_minutes=30, refs=("E2E-WP-05",), sched=True)
def rv_wp05(ctx: CaseContext) -> None:
    """E2E-WP-05：沙盒 observe 列 due＝現在，argv＝`waste_census --switch-metrics`；真排程觸發 ⇒ close，證據含量測輸出（路徑／內容）。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    base_args = _census_base_args()
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約（sandbox_no_lease）
    try:
        due = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat(timespec="seconds")
        check = {"argv": [PY, str(REPO / "tools" / "probe" / "waste_census.py"), "--switch-metrics", *base_args], "pass": "regex:."}
        item = _open_item(sb, "observe", check, ("--due", due))
        evs = _wait_events(sb, item, lambda e: any(x["ev"] in ("close", "escalate") for x in e) or bool(_attempts(e)))
        att = _attempts(evs)
        ctx.check(att and att[-1].get("result") == "pass", f"observe 應 attempt(pass)：{[(e['ev'], e.get('result'), e.get('reason')) for e in evs]}")
        evs = _wait_events(sb, item, lambda e: any(x["ev"] == "close" for x in e), timeout_s=60)
        closes = [e for e in evs if e["ev"] == "close"]
        ctx.check(bool(closes) and str(closes[-1].get("evidence", "")).strip() != "", f"close 應帶量測輸出證據：{closes}")
        ev(ctx, "close_has_metrics", f"observe 經真排程觸發 close；證據={str(closes[-1].get('evidence'))[:160]}")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp05.CARRIER, rv_wp05.ASSERTS = "S＋R", ("close_has_metrics",)


def _stop_gate_reason(sb) -> str:
    """真完成閘（`gate.load_state`＋`stop_verdict`）對沙盒根的推回理由；另起行程＋`sb.env()`，排程快取不落真家目錄。"""
    code = ("import sys; from pathlib import Path; sys.path[:0] = sys.argv[1:3]; from lib.openitems import gate; "
            "print(gate.stop_verdict(gate.load_state(Path(sys.argv[3])), {}, env={}, evidence=True))")
    r = subprocess.run([PY, "-X", "utf8", "-c", code, str(REPO / "tools"), str(REPO / "tools" / "lib"), str(sb.root)], cwd=str(sb.root), env=sb.env(),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=_NOWIN)
    return r.stdout if r.returncode == 0 else f"gate rc={r.returncode} {r.stderr[-300:]}"


@case("RV-WP46", "workprogress", lease_minutes=30, refs=("E2E-WP-46", "REQ-WP-03", "REQ-WP-08", "REQ-WP-103", "REQ-WP-104"), sched=True)
def rv_wp46(ctx: CaseContext) -> None:
    """E2E-WP-46 外層案例：真排程觸發 run-driver（check＝夾具 RV-OI1）；`start` 一落立即驗身分連樹砍驅動器行程樹（等同關機）⇒
    帳本末列為 start、`openitems list` 立即判 undriven(run_died)（r5 修訂：不等預算）。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)  # 副作用隔離圍籬：drive 需沙盒租約（sandbox_no_lease）
    try:
        # 預設（OI-20261229-003）：排程器起的 run-driver 不帶放行開關 ⇒ 花 token 的項目交主控、不起跑
        held = _open_item(sb, "auto", {"realverify": "RV-OI1"})
        hev = _wait_events(sb, held, lambda e: any(x["ev"] in ("convert", "start") for x in e))
        conv = [e for e in hev if e["ev"] == "convert"]
        ctx.check(bool(conv) and "no_main_agent" in str(conv[-1].get("why")) and not [e for e in hev if e["ev"] == "start"], f"真排程到點應被拒交主控：{hev}")
        ev(ctx, "default_handed_to_main", "真排程觸發 run-driver：convert no_main_agent、無 start")
        # 對照組：取排程器登記的 Action 引數、撤掉排程，子行程帶開關直接跑，再連樹砍
        item = _open_item(sb, "auto", {"realverify": "RV-OI1"})
        task = [e for e in _events_of(sb, item) if e["ev"] == "drive"][-1]["task"]
        registered = get_task(task)
        ctx.check(registered is not None, f"排程器查不到待跑工作 {task}：{_events_of(sb, item)}")
        args = [p.strip('"') for p in shlex.split(registered["arguments"], posix=False)]
        ctx.check("run-driver" in args and task in args, f"Action 引數不是本項的 run-driver：{args}")
        ctx.check(not _disarm_prefix(prefix), "撤不掉排程（到點的第二個行程會混進事件序）")
        with (sb.root / "driver_switch.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen([PY, *args], cwd=str(sb.root), env=sb.env({"AUTOSDD_HEADLESS_AUTOSTART": "1"}), stdout=log, stderr=subprocess.STDOUT, creationflags=_NOWIN)
            try:
                evs = _wait_events(sb, item, lambda e: any(x["ev"] == "start" for x in e), poll_s=0.3)
            finally:
                if not any(x["ev"] == "start" for x in _events_of(sb, item)):
                    proc.kill()
        starts = [e for e in evs if e["ev"] == "start"]
        ctx.check(bool(starts), "帶開關的 run-driver 應已起跑（帳本有 start）")
        pid = starts[-1].get("pid")
        ctx.check(isinstance(pid, int) and pid > 0, f"start 應帶 pid：{starts[-1]}")
        kill_pid_tree(pid, proc_identity.created_filetime(pid))
        time.sleep(1)
        last = _events_of(sb, item)[-1]
        ctx.check(last["ev"] == "start", f"殺後帳本末列應為 start（驅動器沒機會寫 attempt）：{last['ev']}")
        lst = oi(sb, "list", "--verify").stdout
        ctx.check("undriven(run_died)" in lst and item in lst, f"殺後 list 應立即判 undriven(run_died)：{lst[-400:]}")
        reason = _stop_gate_reason(sb)
        ctx.check(item in reason, f"殺後完成閘（Stop 推回）應列出 {item}：{reason[-400:]!r}")
        ev(ctx, "run_died_detected", f"連樹砍 pid={pid} 後 list 判 undriven(run_died)、帳本末列 start、完成閘列出該列（{item}）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp46.CARRIER, rv_wp46.ASSERTS = "S＋R", ("run_died_detected",)


# ───────────────────────── E2E-WP-35：AutoClaude 測試不污染 checkpoints ─────────────────────────
@case("RV-WP35", "workprogress", refs=("E2E-WP-35", "REQ-WP-62"), long=True)
def rv_wp35(ctx: CaseContext) -> None:
    """真跑 AutoClaude `tests/`（xdist，全套）：跑前跑後 `AutoClaude/checkpoints/` 檔數相同（REQ-WP-62：測試不得把 checkpoint 寫進真目錄）。
    全套 pytest 的 rc／摘要列入證據（不以 rc 取代檔數判準，但失敗一律揭露）。"""
    ck = REPO / "AutoClaude" / "checkpoints"

    def count() -> int:
        return sum(1 for p in ck.rglob("*") if p.is_file()) if ck.is_dir() else 0

    before = count()
    p = subprocess.run([PY, "-m", "pytest", "tests/", "-q", "--no-header", "--dist", "loadgroup", "-p", "no:cacheprovider"], cwd=str(REPO / "AutoClaude"),
                       env={**os.environ, "PYTHONUTF8": "1"}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3300, creationflags=_NOWIN)
    after = count()
    tail = _last(p.stdout) or _last(p.stderr)
    ev(ctx, "checkpoints_before_after", f"AutoClaude/checkpoints 檔數 {before}→{after}；pytest rc={p.returncode} 摘要：{tail}")
    ctx.check(before == after, f"跑全套後 checkpoints 檔數改變：{before}→{after}")
    ctx.check(p.returncode == 0, f"AutoClaude 全套 rc={p.returncode}（檔數判準已過，但全套非綠）：{tail}")


rv_wp35.SPENDS_CLAUDE_TOKENS = False  # 只跑 pytest（REQ-QW-94）；整包全套重載，仍要求安靜窗


# ───────────────────────── 互動視窗類（只經 interactive.trusted_sandbox；宿主未信任＝ENV） ─────────────────────────
def _new_window_transcript(sb, timeout_s: float = 240):
    from ..transcript import Transcript  # noqa: PLC0415
    from .wp_lib import other_transcript, wait_until  # noqa: PLC0415

    p = wait_until(lambda: other_transcript(sb), timeout_s, 3.0)
    return Transcript(p, None) if p else None


def _close_windows(sb, extra_pids=()) -> list[int]:
    from .sessionctl_handoff import kill_verified, pid_alive, spawn_trace  # noqa: PLC0415

    pids = sorted({*extra_pids, *(int(x["pid"]) for ev_ in ("session_switch_spawned", "forward_spawned") for x in spawn_trace(sb, ev_) if isinstance(x.get("pid"), int))})
    for p in pids:
        kill_verified(p, sb.sid)
    time.sleep(2)
    return [p for p in pids if pid_alive(p)]


@case("RV-WP13", "workprogress", refs=("E2E-WP-13", "REQ-WP-48", "V3"))
def rv_wp13(ctx: CaseContext) -> None:
    """（RV-H6）互動視窗：宿主 worktree 沙盒（信任鍵＝宿主，不跳信任框）封存後真 `handoff --spawn`：新視窗（haiku）自己的逐字稿出現
    SessionStart 公告「未接手的交接包」與 Read 該交接包路徑的工具記錄；不改任何全域設定（宿主信任由掌舵者一次性同意）。"""
    from .. import interactive  # noqa: PLC0415
    from .sessionctl_handoff import run_cli, seal_session, spawn_trace  # noqa: PLC0415
    from .wp_lib import reads_of, wait_until  # noqa: PLC0415

    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
    ctx.grant_side_effects(sb, window=True)  # 開真互動窗需沙盒租約（sandbox_no_lease，REQ-SE-03／50）
    pkg = seal_session(ctx, sb, announce=True)
    pids: list[int] = []
    try:
        rc, out, err = run_cli(sb, "handoff", "--spawn", str(pkg), timeout=120)
        rows = spawn_trace(sb, "session_switch_spawned")
        ctx.check(bool(rows), f"沒有 session_switch_spawned 痕跡：rc={rc} {err[:300]}")
        pids = [int(x["pid"]) for x in rows if isinstance(x.get("pid"), int)]
        tr = _new_window_transcript(sb)
        ctx.check(tr is not None, f"新視窗沒有在時限內產生自己的逐字稿（rc={rc} {err[:200]}）")
        ok = wait_until(lambda: reads_of(_reload(tr), pkg.name), 240, 5.0)
        tr = _reload(tr)
        blob = "\n".join(tr.raw_line(x, 100000) for x in tr.recs)
        ctx.check("未接手的交接包" in blob, "新視窗逐字稿沒有 SessionStart 公告「未接手的交接包」")
        ctx.check(bool(ok), f"新視窗沒有 Read 交接包 {pkg.name} 的工具記錄")
        ev(ctx, "new_window_read_package", f"新視窗逐字稿 {tr.path.name[:8]} 含公告與 Read {pkg.name}（spawn rc={rc}、pid={pids}）")
    finally:
        left = _close_windows(sb, pids)
    ctx.check(not left, f"視窗沒收乾淨：{left}")


def _reload(tr):
    from ..transcript import Transcript  # noqa: PLC0415

    return Transcript(tr.path, None)


@case("RV-WP62", "workprogress", refs=("E2E-WP-62", "REQ-WP-92", "V-F1"))
def rv_wp62(ctx: CaseContext) -> None:
    """（RV-F4）互動視窗：宿主 worktree 沙盒封存後，冷窗＋大上下文的真人提示 ⇒ UserPromptSubmit 轉送真開新視窗（haiku）；
    新視窗自己的逐字稿有 Read 該 `forward-*.md` 的工具記錄（原文逐字送到新 session）。視窗收尾依 pid＋命令列驗身分。"""
    from .. import interactive  # noqa: PLC0415
    from .sessionctl_handoff import (  # noqa: PLC0415
        backdate_transcript,
        sc_env,
        seal_session,
        set_ctx,
        spawn_trace,
    )
    from .wp_lib import reads_of, wait_until  # noqa: PLC0415

    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
    ctx.grant_side_effects(sb, window=True)  # 轉送開真互動窗需沙盒租約（sandbox_no_lease）
    pkg = seal_session(ctx, sb)
    pids: list[int] = []
    try:
        tp = ctx.transcript(sb).path
        set_ctx(tp, 600_000)
        backdate_transcript(tp, 3)
        r = ctx.run_claude(sb, "RV_F4_ORIGINAL 這是掌舵者原文，要逐字轉送", env_extra=sc_env(sb), timeout_s=180)
        ctx.check(r.rc == 0, f"轉送回合 rc={r.rc}")
        files = sorted(pkg.parent.glob(f"{pkg.stem}.forward-*.md"))
        ctx.check(len(files) == 1, f"原文應落檔 1 份：{files}")
        pids = [int(x["pid"]) for x in spawn_trace(sb, "session_switch_spawned") if isinstance(x.get("pid"), int)]
        tr = _new_window_transcript(sb)
        ctx.check(tr is not None, "轉送開出的新視窗沒有在時限內產生自己的逐字稿")
        ok = wait_until(lambda: reads_of(_reload(tr), files[0].name), 240, 5.0)
        ctx.check(bool(ok), f"新視窗沒有 Read {files[0].name} 的工具記錄")
        ev(ctx, "forward_file_read", f"新視窗逐字稿 {tr.path.name[:8]} Read {files[0].name}（pid={pids}）")
    finally:
        left = _close_windows(sb, pids)
    ctx.check(not left, f"視窗沒收乾淨：{left}")
