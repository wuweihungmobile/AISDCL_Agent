"""`drive`：替 auto／observe 項目掛上驅動器（DES §5；REQ-WP-10／17／19）。

憑證判準（根 CLAUDE.md〈反「事後諸葛」取證規則〉）：註冊後**回讀排程器自己報的憑證**，
拿不到（空字串）⇒ 撤掉剛建的工作、**不寫** `drive` 事件、rc≠0（`DriveFailed`）。
整件事在 OIR 寫入鎖內做：選時槽
（錯開，§5.4-3）→註冊→回讀→追加事件，所以兩個行程不會同時搶到同一個時槽。
也放 `stale-pass`（REQ-WP-17，DEF 防永動規則）與案例中繼資料 `case_info`（牆鐘上限、soak 通道）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from lib import rv_case_catalog, rv_change_history, win_spawn
from lib.proc_tree import kill_tree

from . import evidence, requeue, schedcache, throttle
from . import ledger as oi_ledger
from . import params as oi_params
from .fold import fold

_TOOLS = Path(__file__).resolve().parents[2]
# `sched_isolation`／`endurance_env` 以頂層名 import 同層模組（planner 同款）：先把 tools/lib 放進
# sys.path；`apply_job_env`（入口）也要靠它 import `sandbox_scope`。
if str(_TOOLS / "lib") not in sys.path:
    sys.path.insert(0, str(_TOOLS / "lib"))
import sched_isolation  # noqa: E402  # RealVerify 副作用隔離（DES S3）：登記首判／job 環境搬運／OS 自毀

#: 案例沒宣告牆鐘時的預設（分鐘）：一般案例、long 案例（TCS AT-WP-29 的 180 分即 long 預設）。
#: 這是**預設值**不是案例的真實上限；案例模組宣告 `MIN_WALL_SECONDS`／
#: `DESIGNED_WAIT_SECONDS`／`WALL_SECONDS` 時一律以宣告為準（REQ-WP-99：E1 強制 long／soak）。
DEFAULT_WALL_MINUTES = {"normal": 60, "long": 180}
SOAK_DEFAULT_WALL_MINUTES = 25 * 60
DRIVE_LEAD_MINUTES = 2  # 排程器要未來的分鐘；期望時刻預設＝現在＋2 分


class DriveFailed(Exception):
    """排程沒有成立（載具缺、註冊失敗、憑證空）；帳本未變動。"""


class DriveRefused(DriveFailed):
    """副作用隔離的登記首判拒絕（沙盒租約／主人／存在性不成立，或 job 環境值不合法）。

    `rc` 是 `sched_isolation.register_gate` 的 rc（4 判準拒絕、2 job 環境值不合法）；理由已落
    痕跡與 stderr。"""

    def __init__(self, rc: int) -> None:
        super().__init__(f"副作用隔離拒絕登記（rc={rc}）")
        self.rc = rc


@dataclass(frozen=True)
class CaseInfo:
    family: str = ""
    long: bool = False
    kind: str = "normal"  # normal｜soak（模組常數 KIND）
    wall_minutes: int = DEFAULT_WALL_MINUTES["normal"]
    sources: tuple[str, ...] = ()
    # 延後性質（OI-20261209-011）：案例模組以同名常數宣告；沒宣告＝保守值（照舊會被延後）。
    needs_quiet_window: bool = True  # False＝不受「互動中」延後（只碰自己沙盒、不量帳號級數字）
    spends_claude_tokens: bool = True  # False＝不受 quota／window_cap 延後（零 token 不吃額度）


def case_info(case_id: str | None, registry: dict | None = None) -> CaseInfo:
    """RealVerify 案例的中繼資料；案例不存在或沒宣告者以預設補（不猜成別的案例）。"""
    if not case_id:
        return CaseInfo()
    if registry is None:
        got = rv_case_catalog.load().get(case_id, {}).get("info")
    else:
        case = registry.get(case_id)
        got = rv_case_catalog.describe_info(case) if case is not None else None
    if got is None:
        return CaseInfo()
    seconds, long = got["declared_wall_seconds"], got["long"]
    default = (SOAK_DEFAULT_WALL_MINUTES if got["kind"] == "soak"
               else DEFAULT_WALL_MINUTES["long" if long else "normal"])
    return CaseInfo(got["family"], long, got["kind"],
                    -(-seconds // 60) if seconds else default, tuple(got["sources"]),
                    got["needs_quiet_window"], got["spends_claude_tokens"])


def case_of(item: dict) -> str | None:
    check = item.get("check")
    return check.get("realverify") if isinstance(check, dict) else None


def budget_minutes(item: dict, info: CaseInfo, params: dict) -> int:
    """`start.budget_minutes`：observe＝`observe_timeout_minutes`；auto＝案例牆鐘上限＋margin。"""
    if item["kind"] == "observe":
        return params["observe_timeout_minutes"]
    return info.wall_minutes + params["run_budget_margin_minutes"]


def _round_up_minute(moment: datetime) -> datetime:
    floor = moment.replace(second=0, microsecond=0)
    return floor if floor == moment else floor + timedelta(minutes=1)


def action_argv(root: Path, item_id: str, task: str) -> list[str]:
    """排程要跑的指令；居所與行為開關經 `--job-env` 帶進引數（排程行程不繼承我們的環境；DES S3
    取代舊的 `--trace-dir`，入口仍相容舊旗標一版）。正式且無顯式 env ⇒ 沒有任何 `--job-env`。"""
    argv = [win_spawn.repo_quiet_python(), str(_TOOLS / "openitems.py"), "--root", str(root)]
    return [*argv, *sched_isolation.job_env_pairs(root, os.environ), "run-driver", item_id,
            "--task", task]


def task_name(params: dict, item_id: str, at: datetime) -> str:
    return f"{params['task_prefix']}{item_id}_{at.astimezone().strftime('%Y%m%d%H%M')}"


def drive_item(root: Path, params: dict, item_id: str, *, backend, now: datetime, by: str,
               at: datetime | None = None) -> dict:
    """掛上（或重掛）驅動器，回寫入的 `drive` 事件；失敗拋 `Reject`（不該掛）或 `DriveFailed`。"""
    if backend is None:
        raise DriveFailed("此平台沒有排程載具（只支援 Windows schtasks／macOS launchd）")
    registered: list[str] = []

    def make(events: list[dict]) -> list[dict]:
        folded = fold(events, params, now)
        item = folded.items.get(item_id)
        if item is None:
            raise oi_ledger.Reject([f"找不到 {item_id}"])
        if item["state"] in ("closed", "retired", "escalated", "listed") or item["kind"] not in (
                "auto", "observe"):
            raise oi_ledger.Reject([f"{item_id} 是 {item['state']}／{item['kind']}，不掛驅動器"])
        want = at
        if want is None:
            due = oi_ledger.parse_ts(item["due"]) if item["kind"] == "observe" else None
            soonest = now + timedelta(minutes=DRIVE_LEAD_MINUTES)
            want = max(due, soonest) if due is not None else soonest
        others = throttle.taken_slots(folded.items, item_id)
        slot = throttle.pick_slot(_round_up_minute(want), others, params["stagger_minutes"])
        task = task_name(params, item_id, slot)
        # DES S3 REQ-SE-12／18：登記前先判目標；拒絕＝不登記、帳本不變（沙盒才帶 OS 自毀）
        if (denied := sched_isolation.register_gate(root, os.environ, slot,
                                                    sched_isolation.jsonl_trace(),
                                                    "openitems.drive")):
            raise DriveRefused(denied)
        expire = sched_isolation.expire_for(root, now)
        credential = backend.register(task, slot, action_argv(root, item_id, task), str(root),
                                      **({"expire_at": expire} if expire is not None else {}))
        registered.append(task)
        if not credential:
            raise DriveFailed(f"排程已送出但回讀不到憑證（NextRunTime 空）：{task}")
        return [{"ev": "drive", "id": item_id, "by": by, "ts": now.isoformat(timespec="seconds"),
                 "task": task, "credential": credential,
                 "at": slot.isoformat(timespec="seconds")}]

    try:
        events, _bad = oi_ledger.read_events(oi_params.ledger_path(root))
        prior = (fold(events, params, now).items.get(item_id) or {}).get("drive")
        written = oi_ledger.append(root, make)
    except (DriveFailed, oi_ledger.Reject):
        for task in registered:  # 憑證回讀失敗或帳本拒收：撤掉剛建的工作，不留孤兒排程
            backend.unregister(task)
        raise
    dropped = None
    if prior and prior.get("task") not in (None, written[0]["task"]):
        # 重掛：舊工作作廢（best effort，殘留也只是 stale 排程）
        dropped = prior["task"] if backend.unregister(prior["task"]) else None
    # 寫入排程的這一方同步快取：否則 TTL 內的舊快取（登記前拍的）會讓新排程被完成閘判成不存在
    schedcache.note(params, backend, now, add={written[0]["task"]: written[0]["at"]}, drop=dropped)
    return written[0]


#: `kick` 只動這兩種讓路／額度造成的排隊；window_cap／busy／interrupted 是別的成因，不動
KICK_REASONS = ("interactive", "quota")


def queued_ids(events: list[dict], items: dict[str, dict]) -> list[str]:
    """排隊中（deferred）且成因∈`KICK_REASONS` 的 driven 項，依排隊鍵 `(open.ts, id)` 遞增。

    deferred 後 run-driver 會立刻重掛（新 `drive` 事件、`attempt` 被 fold 重置），所以「排隊」要從
    原始事件判：目前這個 `drive` 事件之前的最後一筆 `attempt` 是 deferred(KICK_REASONS)，
    且該 drive 之後沒有 `start`。"""
    last: dict[str, dict] = {}
    before_drive: dict[str, dict | None] = {}
    for ev in sorted(events, key=lambda e: (oi_ledger.parse_ts(e["ts"]), e["seq"])):
        if ev["ev"] == "attempt":
            last[ev["id"]] = ev
        elif ev["ev"] == "drive":
            before_drive[ev["id"]] = last.get(ev["id"])
    rows = []
    for item in items.values():
        prior = before_drive.get(item["id"])
        if (item["state"] == "driven" and item["drive"] and item["start"] is None
                and prior and prior.get("result") == "deferred"
                and prior.get("reason") in KICK_REASONS):
            rows.append(item)
    rows.sort(key=lambda i: (oi_ledger.parse_ts(i["opened"]), i["id"]))
    return [i["id"] for i in rows]


def kick(root: Path, params: dict, *, backend, now: datetime, by: str) -> int:
    """事件驅動讓出（REQ-WP-109）：把排隊項重排到 `now＋followup_grace_minutes` 起算的錯開時槽，
    回重排項數。只改「何時再試」：觸發後仍走 run-driver 的互動靜默／鎖／名額／額度全套判準。
    走 `drive_item` 同一條路（憑證回讀、錯開、隔離首判）；失敗拋 `DriveFailed`（已重排者保留）。"""
    requeued = requeue.requeue_all(root, params, now=now, by=by)  # R-4.5.13-6：擠出的升級項回 open
    events, _bad = oi_ledger.read_events(oi_params.ledger_path(root))
    items = fold(events, params, now).items
    ids = sorted({*queued_ids(events, items), *requeued},
                 key=lambda i: (oi_ledger.parse_ts(items[i]["opened"]), i))
    floor = now + timedelta(minutes=params["followup_grace_minutes"])
    want = floor
    for item_id in ids:
        ev = drive_item(root, params, item_id, backend=backend, now=now, by=by, at=want)
        want = max(floor, oi_ledger.parse_ts(ev["at"]))  # 後一項不早於前一項：保持排隊鍵順序
    return len(ids)


def _git_time(root: Path, sources: list[str]) -> datetime | None:
    """`sources` 最後一次**實質**提交（與覆蓋表同一判準，REQ-WP-125）；歷史不完整回 None。"""
    with rv_change_history.History(root) as history:
        hit = history.latest(sources) if history.status == "ok" else None
    return hit[0] if hit else None


def _case_sources(info: dict, derived: bool) -> tuple[str, ...]:
    """`info`＝`rv_case_catalog` 的案例宣告。`derived` 值只有 `catalog` 子行程算得出（推導在
    realverify 套件）；注入的登記表沒有推導結果，退回手寫 `SOURCES`。"""
    return tuple(info.get("derived_sources" if derived else "sources", info["sources"]))


def _family_last_pass(root: Path, family: str, case_ids: set[str]) -> datetime | None:
    best = None
    for row in evidence.trusted_pass_rows(root):  # 與 realverify_pass 同一份可信判準
        sel = re.sub(r"\s*\+long$", "", row.selection)
        ran = row.executed or set()
        if sel == f"family={family}" or sel in case_ids or ran & case_ids:
            best = row.ts if best is None or row.ts > best else best
    return best


def _case_last_pass(rows, case_id: str) -> datetime | None:
    """單一案例的最近 pass（列的認定同 `coverage_ledger`：新列看執行案例欄、舊列看選取）。"""
    return max((r.ts for r in rows if (case_id in r.executed if r.executed is not None
                                       else r.selection == case_id)), default=None)


def _family_outdated(root: Path, family: str, fam: dict, git_time) -> bool:
    """同家族任一案例的 PASS 早於它自己的 SOURCES；從沒 pass 過的家族只有手寫 `SOURCES` 才開列
    （推導出來的相依不得讓沒跑過的家族自動起跑）。"""
    every = sorted(set().union(*fam["sources"].values()))
    if not every:
        return False
    newest = git_time(root, every)
    if newest is None:
        return False
    family_last = _family_last_pass(root, family, set(fam["sources"]))
    if family_last is None:
        return bool(fam["declared"])
    if newest > family_last:
        return True
    rows = evidence.trusted_pass_rows(root)
    for cid, sources in fam["sources"].items():
        last = _case_last_pass(rows, cid) if sources else None
        changed = git_time(root, sorted(sources)) if last is not None else None
        if changed is not None and changed > last:
            return True
    return False


def stale_pass(root: Path, params: dict, now: datetime, *, registry: dict | None = None,
               git_time=_git_time, derived: bool = True) -> list[str]:
    """PASS 帳列早於案例 SOURCES 最後一次實質提交 ⇒ 為該家族開 auto 列（REQ-WP-17／113；
    DES §8-4 防永動：同家族已有 open／driven 列不重開；有 escalated／listed／retired 時
    改動時間必須晚於最晚的 escalate／retire／human 化 convert 才開）。
    `derived=False`＝只看手寫 `SOURCES`（`run-driver` 的自動觸發用）。回新開的 id。"""
    if registry is None:
        infos = {cid: e["info"] for cid, e in rv_case_catalog.load(derived).items()}
    else:
        infos = {cid: rv_case_catalog.describe_info(c) for cid, c in registry.items()}
    families: dict[str, dict] = {}
    for cid, info in infos.items():
        fam = families.setdefault(info["family"], {"sources": {}, "declared": set()})
        fam["sources"][cid] = set(_case_sources(info, derived))
        fam["declared"].update(_case_sources(info, False))
    opened: list[str] = []

    def make(events: list[dict]) -> list[dict]:
        folded = fold(events, params, now)
        out: list[dict] = []
        for family, fam in sorted(families.items()):
            if not _family_outdated(root, family, fam, git_time):
                continue
            t_src = git_time(root, sorted(set().union(*fam["sources"].values())))
            scope = f"realverify-family:{family}"
            rows = [i for i in folded.items.values() if i["scope"] == scope]
            if any(i["state"] in ("open", "driven") for i in rows):
                continue
            ids = {i["id"] for i in rows}
            gate = [oi_ledger.parse_ts(e["ts"]) for e in events if e["id"] in ids and (
                e["ev"] in ("escalate", "retire") or (e["ev"] == "convert" and e.get("kind") in (
                    "human", "k1")))]
            if gate and t_src <= max(gate):
                continue
            out.append({"ev": "open", "id": oi_ledger.next_id(events + out),
                        "by": "driver:stale-pass",
                        "title": f"stale-pass：{family} 家族原始檔晚於最後一筆 pass",
                        "source": "docs/06_quality/RealVerify_Protocol/cases.json", "scope": scope,
                        "kind": "auto", "check": {"argv": ["python", "tools/realverify.py", "run",
                                                           "--family", family], "pass": "rc0"}})
        opened.extend(e["id"] for e in out)
        return out

    oi_ledger.append(root, make)
    return opened


def console_run(argv: list[str], timeout_s: float, env: dict, cwd: Path) -> tuple[int, str]:
    """驅動器執行 check 的預設 runner：`python` 一律換成當前直譯器（排程行程的 PATH 沒有 venv）。"""
    argv = [throttle.console_python() if argv[0] in ("python", "python3") else argv[0], *argv[1:]]
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", env=env, cwd=str(cwd),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                start_new_session=os.name != "nt")  # POSIX：自成群組才砍得整棵
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, exc.__class__.__name__
    try:
        out, _err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # 只砍直接子行程會留下孫行程（claude／runlong）握著沙盒與鎖：整棵樹一起砍
        kill_tree(proc)
        proc.communicate()
        return 124, "timeout"
    except BaseException:  # 含 KeyboardInterrupt／SystemExit：不留孤兒子樹，重拋給 run_driver
        kill_tree(proc)
        raise
    return proc.returncode, out or ""


def console_run_watched(argv: list[str], timeout_s: float, env: dict, cwd: Path,
                        should_stop, poll_seconds: float = 5.0) -> tuple[int, str, bool]:
    """`console_run` 的可中止版（舵手引擎用，REQ-WP-65）：每 `poll_seconds` 問一次 `should_stop()`，
    真就整棵樹砍掉並回 `(124, 已收輸出, True)`；牆鐘到點回 `(124, "timeout", False)`。"""
    import time  # noqa: PLC0415

    argv = [throttle.console_python() if argv[0] in ("python", "python3") else argv[0], *argv[1:]]
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", env=env, cwd=str(cwd),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                start_new_session=os.name != "nt")
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, exc.__class__.__name__, False
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            try:
                out, _err = proc.communicate(timeout=poll_seconds)
                return proc.returncode, out or "", False
            except subprocess.TimeoutExpired:
                pass
            stop = bool(should_stop())
            if stop or time.monotonic() >= deadline:
                kill_tree(proc)
                out, _err = proc.communicate()
                return 124, (out or "") if stop else "timeout", stop
    except BaseException:  # 含 KeyboardInterrupt／SystemExit：不留孤兒子樹
        kill_tree(proc)
        raise
