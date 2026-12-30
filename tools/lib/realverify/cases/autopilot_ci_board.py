# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息與突變錨點原文，折行會切斷句意或改掉錨點；E501 於本檔整體豁免。
"""RV-AP-CI30～36（TCS-Autopilot §9.13 (h)；E2E-CI-30～36；OI-20261209-006）：CI 非綠看板。

30／31／33／34 離線重放、35 在樹的複本上打突變：不連網、不寫 GitHub。32／36 會寫真 GitHub 或裝本機
排程，沒有明確旗標 `AUTOSDD_RV_CI_LIVE_WRITE=1` 一律判環境缺件（rc 2），不做任何事。
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DRIVER = REPO / "tools" / "probe" / "ciboard_replay_driver.py"
SNAPSHOT = REPO / "tools" / "tests" / "fixtures" / "ciboard" / "history_runs_20261223.json.gz"
FAMILY = "autopilot-ci"
LIVE_FLAG = "AUTOSDD_RV_CI_LIVE_WRITE"


def _child(ctx: CaseContext, argv: list[str], cwd: Path, timeout: float = 600) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               AUTOSDD_TRACE_DIR=str(ctx.tmpdir("rv_ci_board_")))
    return subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False, creationflags=NOWIN)


def _drive(ctx: CaseContext, spec: dict) -> dict:
    path = ctx.tmpdir("rv_ci_board_") / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    proc = _child(ctx, [sys.executable, str(DRIVER), str(REPO / "tools"), str(path)], REPO)
    line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT=")), "")
    ctx.check(bool(line), f"驅動沒有輸出 RESULT：rc={proc.returncode} {proc.stderr[-600:]}")
    return json.loads(line[len("RESULT="):])


def _rows() -> list[dict]:
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as fh:
        body = json.load(fh)
    return [dict(zip(body["cols"], r, strict=True)) for r in body["rows"]]


def _oracle() -> list[dict]:
    """獨立神諭：不 import `ciwait`，直接數快照裡「已完成且非 success」的列。"""
    return [r for r in _rows() if r["st"] == "completed" and r["con"] != "success"]


def _stuck() -> list[dict]:
    """神諭的另一半：排隊超過 6 小時的（看板自 v2.1.60 起也列；沒有結論，不進逐結論計數）。"""
    limit = datetime.now(UTC) - timedelta(hours=6)
    return [r for r in _rows() if r["st"] == "queued" and datetime.fromisoformat(r["up"].replace("Z", "+00:00")) < limit]


@case("RV-AP-CI30", FAMILY, refs=("E2E-CI-30",))
def ci30_full_history_replay_matches_oracle(ctx: CaseContext) -> None:
    """全歷史快照重放：看板逐筆 id 與獨立神諭差集為空。限制：沒有 jobs 錄製，只驗母體與可見，不驗取證。"""
    want = {r["id"] for r in _oracle() + _stuck()}
    got = _drive(ctx, {"mode": "items", "snapshot": str(SNAPSHOT)})
    ids = set(got["ids"])
    ctx.evidence(f"oracle={len(want)} board={len(ids)} states={got['states']} {got['summary']}")
    ctx.check(got["trust"], f"重放應可信：{got['reason']}")
    ctx.check(len(want) > 0 and not want - ids and not ids - want,
              f"差集：神諭有看板無 {sorted(want - ids)[:5]}；看板有神諭無 {sorted(ids - want)[:5]}")
    ctx.check(len(got["ids"]) == len(ids), "看板有重複列")


@case("RV-AP-CI31", FAMILY, refs=("E2E-CI-31",))
def ci31_recompute_counts_match_total_count(ctx: CaseContext) -> None:
    """`ci_wait --board --recompute`（重放的 GitHub）：逐結論計數與神諭相等；計數差一筆即 `unknown` rc 3。"""
    spec = {"mode": "cli", "snapshot": str(SNAPSHOT), "argv": ["--board", "--recompute"]}
    rows = _oracle()
    want = {"nongreen": len(rows), **{k: sum(r["con"] == k for r in rows) for k in ("failure", "cancelled", "skipped")}}
    good = _drive(ctx, spec)
    ctx.evidence(f"rc={good['rc']} {good['out'].strip()[-400:]}")
    ctx.check(good["rc"] == 0 and "CI_BOARD=ok" in good["out"], f"重算應可信：{good}")
    for key, n in want.items():
        ctx.check(re.search(rf"\b{key}={n}\b", good["out"]) is not None, f"{key} 應為 {n}：{good['out'][-400:]}")
    bad = _drive(ctx, {**spec, "count_skew": 1})
    ctx.evidence(f"skew rc={bad['rc']} {bad['out'].strip()[-300:]}")
    ctx.check(bad["rc"] == 3 and "CI_BOARD=unknown" in bad["out"], f"計數不符應 unknown rc 3：{bad}")


@case("RV-AP-CI33", FAMILY, refs=("E2E-CI-33",))
def ci33_back_to_back_pushes_cannot_cancel_or_skip(ctx: CaseContext) -> None:
    """連推不取消、不略過：以全部 workflow 的併發組與 job 條件靜態重放（不是真推三次；真推量測留給合入後）。"""
    proc = _child(ctx, [sys.executable, "-m", "unittest",
                        "test_workflow_permission_concurrency_lock.TestWorkflowsNeverCancelOrSkip"],
                  REPO / "tools" / "tests")
    tail = proc.stderr.strip().splitlines()[-4:]
    ctx.evidence(" | ".join(tail))
    ran = re.search(r"Ran (\d+) test", proc.stderr)
    ctx.check(proc.returncode == 0 and bool(ran) and int(ran.group(1)) > 0, f"併發／略過鎖未過：{proc.stderr[-800:]}")


@case("RV-AP-CI34", FAMILY, refs=("E2E-CI-34",))
def ci34_stale_board_is_announced_locally(ctx: CaseContext) -> None:
    """守護停擺超過 14 小時：本機 `--board` rc 1 且行尾帶 `stale=`；新鮮看板 rc 0（控制組）。"""
    for age, rc, stale in ((0.1, 0, False), (15.0, 1, True)):
        got = _drive(ctx, {"mode": "cli", "board_age_h": age, "argv": ["--board"]})
        ctx.evidence(f"age={age}h rc={got['rc']} {got['out'].strip()[-300:]}")
        ctx.check(got["rc"] == rc and ("stale=" in got["out"]) is stale, f"age={age}h 應 rc={rc} stale={stale}：{got}")


#: (名稱, `tools/lib/ciwait/` 下的檔, 原文, 突變)。原文必須恰好出現一次；改碼後錨點失效即轉紅。
MUTANTS = (
    ("X1 neutral 當綠", "population.py", 'f.status == "completed" and f.conclusion != "success"]', 'f.status == "completed" and f.conclusion not in ("success", "neutral")]'),
    ("X1b timed_out 當綠", "population.py", 'f.status == "completed" and f.conclusion != "success"]', 'f.status == "completed" and f.conclusion not in ("success", "timed_out")]'),
    ("X2 缺陷 Issue 清單讀失敗當空", "groups.py", 'found: dict[str, dict] = {}\n', 'found: dict[str, dict] = {}\n    rows = []\n'),
    ("X3 固定 Issue 寫失敗仍算成功", "board.py", 'warn(f"看板 Issue 更新失敗：{exc}")\n        return False', 'warn(f"看板 Issue 更新失敗：{exc}")\n        return True'),
    ("X4 一趟恆 rc 0", "tick.py", "return 0 if ok and (state.trust.ok or state.missed_why) else 3", "return 0"),
    ("X5 缺陷群同步失敗不算失敗", "tick.py", 'misses.append(f"缺陷群同步失敗：{exc}")\n        else:\n            ok = False', 'misses.append(f"缺陷群同步失敗：{exc}")'),
    ("X6 重跑在途從看板消失", "tick.py", '    facts += [r for r in runs if r.status != "completed" and r.id in tracked]\n', ""),
    ("X7 守護不清舊紀錄", "tick.py", "            prune.sweep(runs, meter, say, sleep=sleep)\n", ""),
    ("X8 attempt 變了不重新取證", "lastrun.py", "old.evidence.collected and old.run.attempt == fact.attempt\n                and old.evidence.attempt in (0, fact.attempt))", "old.evidence.collected)"),
    ("X9 看板沒收錄的紅也不補", "refresh.py", 'return f"看板沒收錄 run {fact.id}（{fact.workflow}）"', "continue"),
    ("X10 看板過期門檻拿掉", "local.py", "return age if age > STALE_HOURS else 0.0", "return 0.0"),
    ("X11 寫入衝突不重算", "tick.py", "for _pass in range(2):", "for _pass in range(1):"),
    ("X12 看板寫入例外當成功", "tick.py", "ok = ok and transient(exc)", "ok = ok"),
    ("X13 偶發信號永不更新", "tick.py", "signals = evidence.signals([r for r in runs if r.id not in red_inside], signals, run=meter,\n                               now=now, failed=unread)", "pass"),
    ("X14 修復證明不比對", "evidence.py", "MAX_LOG_JOBS, MAX_COMPARES, MAX_GREEN_CHECKS = 6, 30, 8", "MAX_LOG_JOBS, MAX_COMPARES, MAX_GREEN_CHECKS = 6, 0, 8"),
    ("X15 取證新舊順序反轉", "tick.py", "-fact.created_at.timestamp(), fact.id, fact", "fact.created_at.timestamp(), fact.id, fact"),
)
_SUITE = ("test_ciwait_actuate", "test_ciwait_board", "test_ciwait_decide", "test_ciwait_evidence", "test_ciwait_local",
          "test_ciwait_gate", "test_ciwait_population", "test_ciwait_proof", "test_ciwait_repair", "test_ciwait_tick", "test_ci_wait")


@case("RV-AP-CI35", FAMILY, refs=("E2E-CI-35",))
def ci35_every_mutant_is_killed(ctx: CaseContext) -> None:
    """獨立 QA 自擬的 16 個突變全部轉紅。在樹的複本上打，正本不動。"""
    root = ctx.tmpdir("rv_ci_board_") / "clone"
    cloned = _child(ctx, ["git", "clone", "-q", "--no-hardlinks", str(REPO), str(root)], REPO)  # HEAD 的已提交內容
    ctx.check(cloned.returncode == 0, f"複本建不起來：{cloned.stderr[-400:]}")
    suite = [sys.executable, "-m", "unittest", "-f", *_SUITE]
    base = _child(ctx, suite, root / "tools" / "tests")
    ctx.check(base.returncode == 0, f"未突變的複本就紅了，突變結果無意義：{base.stderr[-800:]}")
    survived, stale = [], []
    for name, rel, old, new in MUTANTS:
        path = root / "tools" / "lib" / "ciwait" / rel
        original = path.read_bytes()
        text = original.decode("utf-8").replace("\r\n", "\n")
        if text.count(old) != 1:  # 先把其餘的打完，最後一起判紅
            stale.append(f"{name}（錨點出現 {text.count(old)} 次）")
            ctx.evidence(f"{name}: STALE-ANCHOR")
            continue
        path.write_bytes(text.replace(old, new).encode("utf-8"))
        try:
            proc = _child(ctx, suite, root / "tools" / "tests")
        finally:
            path.write_bytes(original)
        ctx.evidence(f"{name}: {'RED' if proc.returncode else 'SURVIVED'}")
        if proc.returncode == 0:
            survived.append(name)
    ctx.check(not survived and not stale, f"存活突變：{survived}；錨點失效（程式已改，突變表要跟著改）：{stale}")


def _require_live() -> None:
    if os.environ.get(LIVE_FLAG) != "1":
        raise EnvMissing(f"本案例會寫真 GitHub 或裝本機排程；要跑請設 {LIVE_FLAG}=1")


def _gh(ctx: CaseContext, *args: str) -> str:
    proc = _child(ctx, ["gh", *args], REPO)
    ctx.check(proc.returncode == 0, f"gh {' '.join(args[:3])}：{proc.stderr[-300:]}")
    return proc.stdout


def _ci_wait(ctx: CaseContext, *args: str) -> subprocess.CompletedProcess:
    proc = _child(ctx, [sys.executable, str(REPO / "tools" / "ci_wait.py"), *args], REPO, timeout=2400)
    ctx.evidence(f"ci_wait {' '.join(args)} ⇒ rc={proc.returncode} {proc.stdout.strip()[-500:]}")
    return proc


def _load_board():
    """用看板自己的讀法：分支上是壓縮檔還是舊檔由它認。"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from ciwait import board, ghio  # noqa: PLC0415

    return board.load(ghio.default_runner)


@case("RV-AP-CI32", FAMILY, refs=("E2E-CI-32",))
def ci32_live_temp_branch_red_reaches_terminal(ctx: CaseContext) -> None:
    """真 GitHub。先由人推一支必紅的 `ci-preflight/*` 分支並設 `AUTOSDD_RV_CI32_BRANCH`，跑兩次：
    分支在＝一趟後該紅已歸缺陷群；分支刪掉後＝一趟後 ARCHIVED（never_landed）且缺陷群關閉。
    本案例唯一的寫入是 `--board-tick`（看板分支、Issue、重跑），不推、不刪分支、不刪 run。"""
    _require_live()
    branch = os.environ.get("AUTOSDD_RV_CI32_BRANCH", "")
    if not branch.startswith("ci-preflight/"):
        raise EnvMissing("設 AUTOSDD_RV_CI32_BRANCH=ci-preflight/<名>（已推且 CI 已紅）")
    runs = json.loads(_gh(ctx, "run", "list", "--branch", branch, "--json", "databaseId,conclusion", "--limit", "50"))
    red = {r["databaseId"] for r in runs if r["conclusion"] not in ("success", "")}
    ctx.check(bool(red), f"{branch} 上沒有非綠 run")
    alive = branch in [r["name"] for r in json.loads(_gh(ctx, "api", "--paginate", "repos/{owner}/{repo}/branches?per_page=100"))]
    _ci_wait(ctx, "--board-tick")
    board = _load_board()
    ctx.check(board is not None, "ci-board 上沒有看板")
    mine = [i for i in board.items if i.run.id in red]
    ctx.check(len(mine) == len(red), f"看板漏列：{sorted(red - {i.run.id for i in mine})}")
    issues = {i.evidence.issue for i in mine}
    ctx.evidence(f"branch_alive={alive} states={[i.state.value for i in mine]} issues={sorted(issues)}")
    ctx.check(all(issues), "尚有紅未歸缺陷群（重跑中的要等下一趟）")
    if not alive:
        ctx.check(all(i.state.value == "archived" and i.reason == "never_landed" for i in mine), "分支已刪，應封存為 never_landed")
        for n in issues:
            state = json.loads(_gh(ctx, "issue", "view", str(n), "--json", "state"))["state"]
            ctx.check(state == "CLOSED", f"缺陷群 #{n} 應已關閉：{state}")


def _ci36_problems(comments: list[str], state: str, ready: bool, handback: str) -> list[str]:
    bad = [] if ready else ["ci_repair_log.jsonl 沒有 fix_ready"]
    bad += [f"Issue 缺 {mark}" for mark in ("ci-claim:", "ci-repair-attempt:", "ci-repair-fix:")
            if not any(mark in c for c in comments)]
    bad += [] if state == "CLOSED" else [f"缺陷群未到終態（{state}）"]
    heads = [ln for ln in handback.splitlines() if ln.startswith("## ")]
    return bad + ([] if len(heads) >= 4 else [f"handback.md 節數 {len(heads)}<4"])


@case("RV-AP-CI36", FAMILY, refs=("E2E-CI-36",))
def ci36_unattended_window_fixes_a_real_defect(ctx: CaseContext) -> None:
    """真 GitHub＋本機排程（TCS §9.13 (h) 步驟 1～5）。第一次跑（沒給 Issue）：裝派修排程並回讀；
    閒置超過 2 小時、窗口交出修正檔，主控以 `ci_wait --board-fix <缺陷群號> apply` 套用、合入、推送並轉綠後，設
    `AUTOSDD_RV_CI36_ISSUE=<缺陷群號>` 再跑：唯讀驗五條通過判準並移除排程。"""
    _require_live()
    issue = os.environ.get("AUTOSDD_RV_CI36_ISSUE", "")
    env_trace = os.environ.pop("AUTOSDD_TRACE_DIR", None)  # 派修排程與痕跡一律用正式位置
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        import endurance_env  # noqa: PLC0415

        trace = endurance_env.trace_dir()
        if not os.environ.get("AUTOSDD_HEADLESS_AUTOSTART"):  # 預設拒絕（OI-20261229-003）
            proc = _ci_wait(ctx, "--board-dispatch-install")
            ctx.check(proc.returncode != 0 and "no_main_agent" in proc.stdout, f"門關著時安裝應被拒：rc={proc.returncode}")
            raise EnvMissing("無人修復窗口預設關閉：安裝已確認被拒；要驗完整窗口路徑須掌舵者同意放行開關")
        if not issue.isdigit():
            for verb in ("--board-dispatch-install", "--board-dispatch-status"):
                proc = subprocess.run([sys.executable, str(REPO / "tools" / "ci_wait.py"), verb], cwd=str(REPO), capture_output=True,
                                      encoding="utf-8", errors="replace", timeout=600, check=False, creationflags=NOWIN)
                ctx.evidence(f"{verb} rc={proc.returncode} {proc.stdout.strip()[-400:]}")
                ctx.check(proc.returncode == 0, f"{verb} 失敗：{proc.stderr[-300:]}")
            raise EnvMissing("排程已裝；閒置超過 2 小時、修正檔合入並轉綠後帶 AUTOSDD_RV_CI36_ISSUE 再跑一次")
        body = json.loads(_gh(ctx, "issue", "view", issue, "--json", "state,comments"))
        log = trace / "ci_repair_log.jsonl"
        text = log.read_text(encoding="utf-8") if log.is_file() else ""
        ready = any('"fix_ready"' in ln and re.search(rf"\b{issue}\b", ln) for ln in text.splitlines())
        backs = sorted((trace / "ci_repair").glob(f"{issue}-*/handback.md"))
        bad = _ci36_problems([c["body"] for c in body["comments"]], body["state"], ready,
                             backs[-1].read_text(encoding="utf-8") if backs else "")
        ctx.evidence(f"issue=#{issue} at={datetime.now(UTC).isoformat(timespec='seconds')} problems={bad}")
        ctx.check(not bad, "；".join(bad))
        _ci_wait(ctx, "--board-dispatch-remove")
    finally:
        if env_trace is not None:
            os.environ["AUTOSDD_TRACE_DIR"] = env_trace
