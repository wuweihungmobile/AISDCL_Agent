"""真機案例「平行補跑」：自己挑出該跑的案例、同時跑、失敗的單獨再跑一次、印總表。

四條規則（本檔的全部契約；別處不得有第二份）：
  1. **同時跑的上限**：同時執行中的不超過 `workers` 個；用真排程的不超過 `sched` 個、
     會花額度的不超過 `quota` 個。三個名額各自獨立地擋；放不下就等有人結束，不得卡住。
  2. **失敗單獨重跑**：第一輪沒過的案例（含異常結束），全部跑完後**一次一個**單獨再跑一次，
     以第二次為準（第一次失敗常只是被同批的別人干擾）。rc=2（環境缺件）也重跑一次：同批的沙盒
     一起問額度端點會被限流（429），「量不到額度」常是我們自己造成的。**偵測到洩漏的不重跑**
     （`leak`、`sched_leak`）：東西真的留在機器上，重跑過不等於沒發生，直接判失敗。其他成因
     （`orphans`、`residue`）重跑通過算通過，但兩次的成因取聯集、留在最後的判決行。
  3. **有兩種案例單獨跑**（`SOLO_CASES`／`SOLO_FAMILIES`，等平行段結束後一次一個）：會再跑別的
     案例的，和別人同時跑等於疊好幾套；會跑真全套的（真 `git push`），會把整台機器的核心吃滿、害
     同時在跑的別人逾時。其中 RV-SE03 會把全部案例平行跑一遍、各自入帳，所以要補它時先跑它，再重新
     挑剩下的。
  4. **不改案例判定**：通過／失敗／環境缺件由 `lib/realverify/runner.py` 與結果帳決定，
     本檔只決定「跑哪些、什麼時候跑」。
"""

from __future__ import annotations

import os
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from lib import endurance_env, proc_tree, rv_coverage_ledger

from . import cases, coverage, runner
from .sandbox import REPO
from .sched import SLOTS_MAX

#: 沒有耗時紀錄時的預估秒數（只影響排序與預估分鐘，不影響案例判定）。
DEFAULT_SECS = 120.0
#: 名額預設值（`main` 收到 None 時用這兩個）。
DEFAULT_SCHED, DEFAULT_QUOTA = 3, 2
#: 真排程鎖的名額環境變數（真排程鎖改成多個名額時由本檔帶下去）。
SCHED_SLOTS_ENV = "REALVERIFY_SCHED_SLOTS"
#: 單獨跑的案例與家族（WHY 見檔頭第 3 條）。
FULL_SWEEP = "RV-SE03"
SOLO_CASES = frozenset({FULL_SWEEP, "RV-SE11"})
SOLO_FAMILIES = frozenset({"autopilot-pd"})
#: 子行程回報的洩漏：案例層的字樣與批次層的 `reason=`。
LEAK, LEAK_MARK = "leak", "SIDE-EFFECT LEAK"
#: 這幾種成因不重跑（WHY 見檔頭第 2 條）。
NO_RERUN = frozenset({LEAK, "sched_leak"})
#: rc → 結果字（0 通過、1 失敗、2 環境缺件）。
_STATUS = {0: "pass", 2: "env"}


@dataclass(frozen=True)
class Item:
    id: str
    sched: bool  # 用真排程
    quota: bool  # 會花 Claude 額度
    secs: float  # 上次耗時（秒），沒紀錄＝120.0
    solo: bool = False  # 不進平行段、單獨跑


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
    reasons: tuple[str, ...] = ()  # 子行程回報的全部成因（排序、不重複；含重跑前那一次）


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


def _item(cid: str, case, rows: list) -> Item:
    return Item(cid, bool(case.uses_sched), bool(case.spends_quota), _median_secs(rows, cid),
                cid in SOLO_CASES or case.family in SOLO_FAMILIES)


def _longest_first(items) -> list[Item]:
    return sorted(items, key=lambda it: (-it.secs, it.id))


def choose_all(root: Path, *, long: bool = False) -> list[Item]:
    """`run --all [--long]` 的同一份名單（不含 sideeffect 家族），改成平行跑。"""
    rows = load_rows(root)
    chosen = runner.select(discover(), case_id=None, family=None, all_=True, long=long)
    return _longest_first(_item(c.id, c, rows) for c in chosen)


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
            if not (ok or (case.long and not long)):
                picked[cid] = _item(cid, case, rows)
    return _longest_first(picked.values())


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
def _judgement(log: Path) -> list[str]:
    """子行程 log 的判決行，照印給人看；整批判準（RV-SE03）也靠它們看有沒有洩漏或孤兒拒跑。"""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [ln[:400] for ln in lines if re.match(r"\[(PASS|FAIL|ENV )\s*\] ", ln)
            or (ln.startswith("REALVERIFY_VERDICT=") and " reason=" in ln)]


# `start(item, alone)` 回一個把手：有 `poll()`（結束回 rc）、`log`（Path）、`kill()`。
def run(root: Path, items: list[Item], limits: Limits, *,
        start, sleep=time.sleep, clock=time.monotonic, out=print) -> list[Result]:
    """依名額跑完平行段，單獨跑的與失敗的再一次一個跑；回每個案例最終的結果。"""
    total = len(items)
    waiting = [i for i in items if not i.solo]
    running: list = []  # (案例, 把手, 開跑時刻)
    results: list[Result] = []
    done = 0
    alone_now: list = []  # 正在單獨跑的把手

    def finish(item: Item, handle, began: float, alone: bool, label: str) -> Result:
        lines = _judgement(handle.log)
        why = {w for ln in lines for w in re.findall(r" reason=(\w+)", ln)}
        if any(LEAK_MARK in ln for ln in lines):
            why.add(LEAK)
        res = Result(item.id, handle.poll(), max(0.0, clock() - began), handle.log, alone,
                     tuple(sorted(why)))
        out(f"[{label}] {res.id} {_STATUS.get(res.rc, 'fail')} {res.secs:.1f}s")
        for ln in lines:
            out(ln)
        return res

    try:
        while waiting or running:
            for job in list(running):
                if job[1].poll() is None:
                    continue
                running.remove(job)
                done += 1
                results.append(finish(*job, False, f"{done}/{total}"))
            while (nxt := next_item(waiting, [j[0] for j in running], limits)) is not None:
                waiting.remove(nxt)
                running.append((nxt, start(nxt, False), clock()))
            if not running:
                break  # 沒人可跑又沒人跑得完：不死鎖
            sleep(1.0)
        # 一次一個：先跑該單獨跑的，再把沒過的重跑一次（洩漏不重跑）
        by_id = {i.id: i for i in items}
        todo = [(i, None) for i in items if i.solo]
        todo += [(by_id[r.id], r) for r in results if r.rc != 0 and not NO_RERUN & set(r.reasons)]
        for n, (item, first) in enumerate(todo, start=1):
            began = clock()
            alone_now.append(handle := start(item, True))
            while handle.poll() is None:
                sleep(1.0)
            alone_now.remove(handle)
            res = finish(item, handle, began, first is not None, f"單獨 {n}/{len(todo)}")
            if first is None:
                results.append(res)
            else:
                res.reasons = tuple(sorted({*first.reasons, *res.reasons}))
                results[results.index(first)] = res
    except BaseException:  # 不只 Ctrl-C：起到一半出錯時，先起的也不能留在背後繼續跑
        for handle in [j[1] for j in running] + alone_now:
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
         quota: int | None = None, long: bool = False, dry_run: bool = False,
         every: bool = False) -> int:
    """`run --pending`（`every`＝`run --all --workers N`）的入口：挑案 → 跑 → 重產對照表 → 印總表；
    回 0／1／2／3。"""
    limits = Limits(workers if workers is not None else default_workers(),
                    sched if sched is not None else DEFAULT_SCHED,
                    quota if quota is not None else DEFAULT_QUOTA)
    if min(limits.workers, limits.sched, limits.quota) < 1 or limits.sched > SLOTS_MAX:
        print(f"✗ 名額上限必須 ≥ 1、真排程至多 {SLOTS_MAX}（workers={limits.workers} "
              f"sched={limits.sched} quota={limits.quota}）")
        return 3
    try:
        items = choose_all(root, long=long) if every else choose(root, long=long)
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

    def start(item: Item, alone: bool) -> _Proc:
        return spawn(root, item, limits, logdir, alone)

    results, unknown = [], 0
    if sweep := [i for i in items if i.id == FULL_SWEEP]:
        results = run(root, sweep, limits, start=start)
        try:
            items = [i for i in choose(root, long=long) if i.id != FULL_SWEEP]
            print(f"{FULL_SWEEP} 已把全部案例跑過一遍；重新挑剩下的 {len(items)} 案")
        except RuntimeError as exc:  # 判不出還剩誰要跑：總表照出，但不能算全過
            print(f"[ENV] {exc}")
            items, unknown = [], 1
    results += run(root, items, limits, start=start)
    wall = time.monotonic() - t0
    for res in results:
        if res.rc != 0:
            how = "單獨重跑仍失敗" if res.alone else "、".join(res.reasons) or "沒有重跑"
            print(f"✗ {res.id} {_STATUS.get(res.rc, 'fail')}（{how}） log={res.log}")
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
    n_env += unknown
    interfered = sum(1 for r in results if r.alone and r.rc == 0)
    why = "".join(f" reason={r}" for r in sorted({w for r in results for w in r.reasons}))
    verdict, rc = (("fail", 1) if n_fail or table != "ok"
                   else ("env", 2) if n_env else ("ok", 0))
    print(f"PENDING_VERDICT={verdict}{why} n={len(results)} pass={n_pass} fail={n_fail} "
          f"env={n_env} interfered={interfered} wall={wall:.1f} table={table}")
    return rc
