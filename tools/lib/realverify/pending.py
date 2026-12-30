"""真機案例「平行補跑」：自己挑出該跑的案例、同時跑、失敗的單獨再跑一次、印總表。

三條規則（本檔的全部契約；別處不得有第二份）：
  1. **同時跑的上限**：同時執行中的不超過 `workers` 個；用真排程的不超過 `sched` 個、
     會花額度的不超過 `quota` 個。三個名額各自獨立地擋；放不下就等有人結束，不得卡住。
  2. **失敗單獨重跑**：第一輪沒過的案例（含異常結束），全部跑完後**一次一個**單獨再跑一次，
     以第二次為準（第一次失敗常只是被同批的別人干擾）。rc=2（環境缺件）不重跑。
  3. **不改案例判定**：通過／失敗／環境缺件由 `lib/realverify/runner.py` 與結果帳決定，
     本檔只決定「跑哪些、什麼時候跑」。
"""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from lib import endurance_env, proc_tree, rv_coverage_ledger

from . import cases, coverage
from .sandbox import REPO

#: 沒有耗時紀錄時的預估秒數（只影響排序與預估分鐘，不影響案例判定）。
DEFAULT_SECS = 120.0
#: 名額預設值（`main` 收到 None 時用這兩個）。
DEFAULT_SCHED, DEFAULT_QUOTA = 3, 2
#: 真排程鎖的名額環境變數（真排程鎖改成多個名額時由本檔帶下去）。
SCHED_SLOTS_ENV = "REALVERIFY_SCHED_SLOTS"
#: rc → 結果字（0 通過、1 失敗、2 環境缺件）。
_STATUS = {0: "pass", 2: "env"}


@dataclass(frozen=True)
class Item:
    id: str
    sched: bool  # 用真排程
    quota: bool  # 會花 Claude 額度
    secs: float  # 上次耗時（秒），沒紀錄＝120.0


@dataclass(frozen=True)
class Limits:
    workers: int
    sched: int
    quota: int


@dataclass
class Result:
    id: str
    rc: int  # 0 通過、1 失敗、2 環境缺件
    secs: float
    log: Path
    alone: bool = False  # True＝這是單獨重跑的結果


# ------------------------------------------------------------------ 接縫（測試可替換）
def discover() -> dict:
    """案例登記表；接縫（真的實作在 `cases.discover`）。"""
    return cases.discover()


def load_rows(root: Path) -> list:
    """結果帳的列；接縫（真的實作在 `rv_coverage_ledger.load_rows`）。"""
    return rv_coverage_ledger.load_rows(root)


# ------------------------------------------------------------------ 選案
def default_workers(cpu: int | None = None) -> int:
    """同時跑幾個：一個案例要吃好幾個核 ⇒ 每三個核才配一個案例。"""
    n = cpu if cpu is not None else (os.cpu_count() or 1)
    return max(2, min(6, n // 3))


def _median_secs(rows: list, cid: str) -> float:
    """這案上次「只跑這一案而且通過」的耗時中位數；沒有這種紀錄就用預設值。"""
    def only_this(row) -> bool:
        return (set(row.executed) == {cid} if row.executed is not None
                else row.selection == cid)
    vals = sorted(r.seconds for r in rows if r.result == "pass" and only_this(r))
    return statistics.median(vals) if vals else DEFAULT_SECS


def choose(root: Path, *, long: bool) -> list[Item]:
    """挑出該跑的案例：證據過期、判失敗、或根本沒紀錄的。"""
    entries, verdicts, aged = coverage._entry_rows(root)
    if aged[0] == "unknown":
        raise RuntimeError(f"證據時效無法判定：{aged[1]}（判不出來就不能說不用跑）")
    registry, rows = discover(), load_rows(root)
    stale = aged[2] or {}
    picked: dict[str, Item] = {}
    for row in entries:
        entry = row["entry"]
        if entry.get("class") != "normal":
            continue
        for cid in entry.get("e2e", []):
            case = registry.get(cid)
            if case is None or cid in picked:
                continue
            ok = (verdicts.get(cid) or {}).get("result") == "pass" and cid not in stale
            if ok or (not long and getattr(case, "long", False)):
                continue
            sched = getattr(case, "uses_sched", getattr(case, "sched", False))
            quota = getattr(case, "spends_quota", getattr(case, "quota", False))
            picked[cid] = Item(cid, bool(sched), bool(quota), _median_secs(rows, cid))
    return sorted(picked.values(), key=lambda it: (-it.secs, it.id))


# ------------------------------------------------------------------ 名額
def next_item(waiting: list[Item], running: list[Item], limits: Limits) -> Item | None:
    """`waiting` 裡第一個放得下的案例；都放不下回 None（純函式）。"""
    if len(running) >= limits.workers:
        return None
    n_sched = sum(1 for r in running if r.sched)
    n_quota = sum(1 for r in running if r.quota)
    for item in waiting:
        if (item.sched and n_sched >= limits.sched) or (item.quota and n_quota >= limits.quota):
            continue
        return item
    return None


# ------------------------------------------------------------------ 跑
# `start(item, alone)` 回一個把手：有 `poll()`（結束回 rc）、`log`（Path）、`kill()`。
def run(root: Path, items: list[Item], limits: Limits, *,
        start, sleep=time.sleep, clock=time.monotonic, out=print) -> list[Result]:
    """依名額跑完所有案例，失敗的再單獨重跑一次；回每個案例最終的結果。"""
    total = len(items)
    waiting, running = list(items), []  # running: (案例, 把手, 開跑時刻)
    results: list[Result] = []
    done = 0
    solo: list = []
    try:
        while waiting or running:
            for job in list(running):
                rc = job[1].poll()
                if rc is None:
                    continue
                running.remove(job)
                done += 1
                results.append(res := Result(job[0].id, rc, max(0.0, clock() - job[2]),
                                             job[1].log))
                out(f"[{done}/{total}] {res.id} {_STATUS.get(rc, 'fail')} {res.secs:.1f}s")
            while (nxt := next_item(waiting, [j[0] for j in running], limits)) is not None:
                waiting.remove(nxt)
                running.append((nxt, start(nxt, False), clock()))
            if not running:
                break  # 沒人可跑又沒人跑得完：不死鎖
            sleep(1.0)
        # 失敗的單獨再跑一次（一次一個；rc=2 環境缺件不重跑）
        by_id = {i.id: i for i in items}
        todo = [r for r in results if r.rc not in _STATUS]
        for redo, res in enumerate(todo, start=1):
            item = by_id[res.id]
            began = clock()
            solo.append(handle := start(item, True))
            while handle.poll() is None:
                sleep(1.0)
            rc = handle.poll()
            solo.remove(handle)
            again = Result(item.id, rc, max(0.0, clock() - began), handle.log, True)
            results[results.index(res)] = again
            out(f"[重跑 {redo}/{len(todo)}] {again.id} {_STATUS.get(rc, 'fail')} {again.secs:.1f}s")
    except KeyboardInterrupt:
        for handle in [j[1] for j in running] + solo:
            handle.kill()
        raise
    return results


@dataclass
class _Proc:
    """真的子行程的把手：`poll()` 回 rc、`log` 是檔案路徑、`kill()` 砍掉整棵樹。"""
    proc: object  # 真的子行程（subprocess.Popen）
    log: Path

    def poll(self) -> int | None:
        return self.proc.poll()

    def kill(self) -> None:
        proc_tree.kill_tree(self.proc)


def spawn(root: Path, item: Item, limits: Limits, logdir: Path, alone: bool) -> _Proc:
    """真的起一個子行程跑這一個案例；stdout／stderr 都進 `logdir` 下的檔。"""
    logdir.mkdir(parents=True, exist_ok=True)
    log = logdir / f"{item.id}{'.alone' if alone else ''}.log"
    cmd = [sys.executable, "-X", "utf8", str(Path(root) / "tools" / "realverify.py"),
           "run", "--case", item.id]
    env = dict(os.environ)
    env[SCHED_SLOTS_ENV] = "1" if alone else str(limits.sched)
    with log.open("w", encoding="utf-8") as handle:
        proc = subprocess.Popen(cmd, cwd=str(root), stdin=subprocess.DEVNULL, stdout=handle,
                                stderr=subprocess.STDOUT, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return _Proc(proc, log)


# ------------------------------------------------------------------ 入口
def main(root: Path = REPO, *, workers: int | None = None, sched: int | None = None,
         quota: int | None = None, long: bool = False, dry_run: bool = False) -> int:
    """`run --pending` 的入口：挑案 → 跑 → 重產對照表 → 印總表；回 0／1／2／3。"""
    limits = Limits(workers if workers is not None else default_workers(),
                    sched if sched is not None else DEFAULT_SCHED,
                    quota if quota is not None else DEFAULT_QUOTA)
    if limits.workers < 1 or limits.sched < 1 or limits.quota < 1:
        print(f"✗ 名額上限必須 ≥ 1（workers={limits.workers} sched={limits.sched} "
              f"quota={limits.quota}）")
        return 3
    try:
        items = choose(root, long=long)
    except RuntimeError as exc:
        print(f"[ENV] {exc}")
        return 2
    if dry_run:
        for item in items:
            print(f"{item.id} {item.secs:.1f}s 排程={'是' if item.sched else '否'} "
                  f"額度={'是' if item.quota else '否'}")
        span = max(sum(i.secs for i in items if i.sched) / limits.sched,
                   sum(i.secs for i in items if i.quota) / limits.quota,
                   sum(i.secs for i in items) / limits.workers)
        print(f"待跑 {len(items)} 案，預估 {span / 60:.1f} 分鐘"
              f"（workers={limits.workers} sched={limits.sched} quota={limits.quota}）")
        return 0
    if not items:
        print("PENDING_VERDICT=ok n=0 pass=0 fail=0 env=0 interfered=0 wall=0.0")
        return 0
    logdir = endurance_env.trace_dir() / "realverify" / "pending" / time.strftime("%Y%m%dT%H%M%S")
    logdir.mkdir(parents=True, exist_ok=True)
    print(f"log 目錄：{logdir}")
    t0 = time.monotonic()
    results = run(root, items, limits,
                  start=lambda item, alone: spawn(root, item, limits, logdir, alone))
    wall = time.monotonic() - t0
    for res in results:
        if res.rc != 0:
            print(f"✗ {res.id} {_STATUS.get(res.rc, 'fail')}"
                  f"（{'單獨重跑仍失敗' if res.alone else '第一次失敗'}） log={res.log}")
    table = "ok"
    try:
        coverage.write(root)
    except (OSError, RuntimeError, ValueError) as exc:
        # 結果都已入帳；重產失敗不能讓跑了幾小時的判決看不到，但也不能算全過
        table = "failed"
        print(f"✗ 對照表重產失敗（另跑 coverage --write）：{type(exc).__name__}: {exc}")
    n_pass = sum(1 for r in results if r.rc == 0)
    n_env = sum(1 for r in results if r.rc == 2)
    n_fail = len(results) - n_pass - n_env
    interfered = sum(1 for r in results if r.alone and r.rc == 0)
    verdict, rc = (("fail", 1) if n_fail or table != "ok"
                   else ("env", 2) if n_env else ("ok", 0))
    print(f"PENDING_VERDICT={verdict} n={len(results)} pass={n_pass} fail={n_fail} "
          f"env={n_env} interfered={interfered} wall={wall:.1f} table={table}")
    return rc
