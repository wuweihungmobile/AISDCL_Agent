"""推送後等 GitHub CI：阻塞到那個提交的 workflow 全部跑完，並以**四種互不相同的結束碼**回報。

立案事故（掌舵者真機回報，sid 680d8411-58ac-4adb-9e23-521f6a7bb557，
2026-11-14 20:52～22:10 +08:00）：主控手寫背景輪詢 `do { sleep; gh run list --commit <短 SHA>
… } while (未完成數 -gt 0 -or 筆數 -lt 6)`；
`gh run list --commit <短 SHA>` 回 `[]` 且 rc=0（要完整 40 碼才列得出），所以結束條件永遠不成立，
CI 約 20 分鐘全綠卻沒被偵測到，主控閒置 78 分鐘。根因兩層：
① 結束條件分不出「還沒跑完」與「查詢本身查不到東西」——憑證該是**值**（有幾支 run、各自什麼狀態），
不是 rc；② 手寫迴圈沒有自己的截止時間。本工具把兩件事做成契約：先把 rev 解成完整 SHA 才查、
並核對每筆的 headSha；查到 0 支超過寬限就大聲失敗；自帶硬截止時間。

結束碼（`CI_WAIT_VERDICT=` 行與之一一對應；`--once` 另見 `once.py`，其 rc 2 的 verdict 名是
`pending`）：
  0 pass     全部 completed，conclusion 皆 success／skipped／neutral
             （GitHub 把 skipped、neutral 當通過；required check 同此語意）
  1 fail     有 workflow 失敗、被取消、逾時、需動作等（列名稱與 `gh run view <id> --log-failed`）
  2 timeout  到截止時間仍有未完成（列出還在跑的）
  3 no-runs  查不到 run、查詢持續失敗、gh 缺席、SHA 解不出、usage 錯誤

同一提交、同一支 workflow，推送觸發的那次與手動派／排程的那次**各自判**，任何一次沒綠就不算過
（OI-20261230-002：推送紅、手動派綠曾被「只取最新」蓋成 pass）。同一類裡重派取最新一筆；但較新的
那次只跑了一部分（例如只跑夜間），蓋不掉它沒跑的紅 job（`judged_runs`）。

本次等待中看過的 workflow（或它較新的那筆 run）後來沒被列出＝查詢不完整（OI-20261223-021）：
算一次查詢失敗，不據以判 pass／fail／no-runs。
剛推送時清單可能只列出一部分 workflow：沒指定 `--workflow`／`--expect` 時，全綠要「連續兩次
清單相同（workflow→run）且距開始已過寬限（截止較短取截止）」才判 pass。寬限與「查不到任何
run」共用同一個假設（GitHub 在寬限內建齊 run）；連兩次相同擋掉剛補出新支的那一次。等待中就
已列齊的正常情形，完成當次即判，不多等。紅燈照舊立即判。

排不到機器的那支一跑完就重跑、其他照等（OI-20261225-006），不陪整批跑完才處理。
雲端容量取消的判準與有上限重跑住 `capacity.py`（本檔與 `once.py` 共用，重跑指令只在那裡）。
所有外部依賴（執行外部指令、時鐘、睡眠、輸出）皆可注入，測試不外呼、不真睡。
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from . import capacity, failures
from .capacity import (  # noqa: F401  # 舊介面（測試與外部引用）沿用原名
    QUEUE_RERUN_MAX,
    QUEUE_WINDOW_MIN,
    has_newer_run,
    queue_job,
)
from .ghio import (  # noqa: F401
    CALL_TIMEOUT_SEC,
    Runner,
    default_runner,
    fetch_jobs,
    run_key,
)
from .model import SELF_WORKFLOWS

EXIT_PASS, EXIT_FAIL, EXIT_TIMEOUT, EXIT_NO_RUNS = 0, 1, 2, 3
VERDICTS = {EXIT_PASS: "pass", EXIT_FAIL: "fail", EXIT_TIMEOUT: "timeout", EXIT_NO_RUNS: "no-runs"}
#: `failures.OVERALLS` 的對應（`--failures-json` 的 overall）：timeout／pending 都是「還沒結論」。
OVERALL_OF_RC = {EXIT_PASS: "pass", EXIT_FAIL: "fail", EXIT_TIMEOUT: "pending",
                 EXIT_NO_RUNS: "no-runs"}

#: GitHub 把這三種 conclusion 當通過（skipped／neutral 不擋 required check）。
PASS_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})
#: 連續幾次查詢失敗就放棄。WHY：偶發網路抖動要容忍，但 gh 未登入／無權限是永久性的，
#: 無限重試會重演事故的「結束條件永不成立」；5 次 × 預設 60 秒＝最多 5 分鐘內大聲失敗。
MAX_CONSECUTIVE_QUERY_FAILURES = 5
#: 還在等別支時，同一個 (run, attempt) 至多提早判幾次。WHY：真紅每輪重讀 job 與 log 是白花額度，
#: 只判一次又會被一次讀取失敗永久跳過；用完的留到全部跑完照舊判。
EARLY_JUDGE_TRIES = 3
_SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_JSON_FIELDS = ("databaseId,workflowName,status,conclusion,headSha,headBranch,attempt,"
                "createdAt,event")
#: 手動派與排程的事件歸同一類（互相重派可取代）；其餘（推送、PR、沒給事件）是另一類，兩類互不取代。
HAND_EVENTS = frozenset({"workflow_dispatch", "schedule"})
#: 一個提交最多列幾筆 run（gh 自動分頁，真有那麼多筆才會多查）。看板守護跑在 main 頂端；上限太小時
#: 真 CI 被擠出清單，會判成沒有 CI 或誤判綠。
RUNS_PER_COMMIT = "1000"

#: 舊名（測試／外部引用）：持久痕跡寫入函式與 (run, attempt) 鍵。
_trace_default = capacity.trace_to_file
_run_key = run_key


def resolve_sha(rev: str, run: Runner) -> tuple[str | None, str]:
    """rev → 完整 SHA。`gh run list --commit` 只認完整 SHA（短 SHA 回 `[]` 且 rc=0），
    所以任何查詢之前都必須先走這一步。回 (sha, 錯誤說明)。"""
    if not rev or rev.startswith("-"):
        return None, f"rev 不合法：{rev!r}"
    try:
        rc, out, err = run(["git", "rev-parse", "--verify", f"{rev}^{{commit}}"])
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"無法執行 git：{exc}"
    sha = out.strip().lower()
    if rc != 0 or not _SHA_RE.match(sha):
        return None, f"解不出提交 {rev!r}（git rc={rc}）：{err.strip() or out.strip()}"
    return sha, ""


def query_runs(sha: str, run: Runner) -> tuple[list[dict] | None, str, bool]:
    """查該提交的 workflow run。回 (runs, 錯誤, fatal)；fatal＝重試也不會好（gh 缺席）。

    不相信 gh 的過濾：每筆都核對 headSha 等於完整 SHA，不符一律丟掉。"""
    argv = ["gh", "run", "list", "--commit", sha, "--json", _JSON_FIELDS, "--limit",
            RUNS_PER_COMMIT]
    try:
        rc, out, err = run(argv)
    except FileNotFoundError:
        return None, "找不到 gh 執行檔（未安裝或不在 PATH）", True
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"gh 執行失敗：{exc}", False
    if rc != 0:
        return None, f"gh rc={rc}（未登入、無權限或網路問題）：{err.strip()}", False
    try:
        data = json.loads(out)
    except ValueError:
        return None, f"gh 輸出不是 JSON：{out[:120]!r}", False
    if not isinstance(data, list):
        return None, f"gh 輸出不是陣列：{out[:120]!r}", False
    return [d for d in data if isinstance(d, dict) and d.get("headSha") == sha], "", False


def base_name(row: dict) -> str:
    """run 的 workflow 名（`judged_runs` 的鍵可能帶事件後綴，點名比對一律用這個）。"""
    return str(row.get("workflowName", "?"))


def lane(row: dict) -> str:
    """`hand`＝手動派或排程；`push`＝其餘。"""
    return "hand" if row.get("event") in HAND_EVENTS else "push"


def _rid(row: dict) -> int:
    return int(row.get("databaseId") or 0)


def _passed(row: dict) -> bool:
    return row.get("status") == "completed" and row.get("conclusion") in PASS_CONCLUSIONS


def _covers(newer: dict, older: dict, run: Runner) -> bool:
    """`older` 沒過的 job，`newer` 是否全部跑綠。任一邊 job 清單讀不到＝蓋不掉。"""
    old, new = fetch_jobs(older, run), fetch_jobs(newer, run)
    if old is None or new is None:
        return False
    ran = {j.get("name") for j in new if j.get("conclusion") == "success"}
    return all(j.get("name") in ran for j in old if j.get("conclusion") not in PASS_CONCLUSIONS)


def judged_runs(runs: list[dict], run: Runner) -> dict[str, dict]:
    """要逐一判的 run（鍵＝顯示名）。每支 workflow 的每一類各取最新一筆；手動類的最新一筆是綠的，
    但沒跑到較舊那筆的紅 job，較舊那筆照樣列入。"""
    lanes: dict[tuple[str, str], list[dict]] = {}
    for r in runs:
        lanes.setdefault((base_name(r), lane(r)), []).append(r)
    out: dict[str, dict] = {}
    for (name, kind), rows in lanes.items():
        rows.sort(key=_rid, reverse=True)
        top, split = rows[0], kind == "hand" and (name, "push") in lanes
        out[f"{name}@{top.get('event')}" if split else name] = top
        if kind == "hand" and _passed(top):
            for old in rows[1:]:
                if not _passed(old) and not _covers(top, old, run):
                    out[f"{name}@{old.get('event')}#{_rid(old)}"] = old
    return out


def watched(runs: list[dict], asked: Iterable[str],
            run: Runner = default_runner) -> dict[str, dict]:
    """要等的 run（`judged_runs`）。看板自己的（含已退役者）不算（除非點名）：它不是這次推送的
    CI，算進去會讓等待被它拖住（2026-12-25 推送後等到逾時，macOS 沒人重跑）。"""
    names = set(asked)
    return judged_runs([r for r in runs if (base_name(r) in names if names
                                            else base_name(r) not in SELF_WORKFLOWS)], run)


def board_reds(runs: list[dict], waited: Iterable[str]) -> str:
    """看板自己的工作紅了：附在心跳後的一句。不擋推送（看板會逐筆處理），但推送的人要當場看到。"""
    red = sorted(n for n, r in latest_per_workflow(runs).items()
                 if n in SELF_WORKFLOWS and n not in waited and r.get("status") == "completed"
                 and r.get("conclusion") not in PASS_CONCLUSIONS)
    return f"｜看板自己的工作有紅（不擋）：{'、'.join(red)}" if red else ""


def latest_per_workflow(runs: list[dict]) -> dict[str, dict]:
    """每支 workflow 只取 databaseId 最大的一筆。只給看板自己工作的提示用；**不得**拿來判過不過
    （它會讓手動派的綠蓋掉推送的紅，判定走 `judged_runs`）。"""
    best: dict[str, dict] = {}
    for r in runs:
        name = base_name(r)
        if name not in best or _rid(r) > _rid(best[name]):
            best[name] = r
    return best


def _tok(value: str) -> str:
    """末行 token 值的轉義：空白、逗號、等號、百分號會破壞 `key=value` 以空白分隔的格式。"""
    return quote(value, safe="-_.~/:@()[]'+")


def run_tokens(rows: Iterable[tuple[str, dict]]) -> str:
    """`<w>=<run_id>@<sha12>,…`（綠／紅清單；w 轉義）。"""
    return ",".join(f"{_tok(n)}={int(r.get('databaseId') or 0)}@{str(r.get('headSha', ''))[:12]}"
                    for n, r in rows)


def format_verdict(verdict: str, *, sha: str, runs: int, reason: str = "", category: str = "",
                   rerun: str = "", mode: str = "", branch: str = "", green: str = "",
                   red: str = "", external: Iterable[str] = ()) -> str:
    """末行 `CI_WAIT_VERDICT=…`（欄位順序與可選欄位＝TCS-Autopilot §9.0(a)；
    消費端一律以 key 取值）。"""
    parts = [f"CI_WAIT_VERDICT={verdict}"]
    for key, val in (("reason", reason), ("category", category), ("rerun", rerun)):
        if val:
            parts.append(f"{key}={val}")
    parts += [f"sha={sha}", f"runs={runs}"]
    ext = ",".join(_tok(n) for n in sorted(external))  # 紅裡屬外部因素、仍可重跑的 workflow
    for key, val in (("mode", mode), ("branch", branch), ("green", green), ("red", red),
                     ("external", ext)):
        if val:
            parts.append(f"{key}={val}")
    return " ".join(parts)


@dataclass
class Options:
    sha: str
    timeout_min: float = 40.0
    interval_sec: float = 60.0
    grace_min: float = 5.0
    expect: int = 0
    workflows: tuple[str, ...] = ()
    failures_json: str = ""
    branch: str = "main"


def _newest_ids(cur: dict[str, dict]) -> dict[tuple[str, str], int]:
    """`(workflow, 類)` → 列出的最大 run id。"""
    out: dict[tuple[str, str], int] = {}
    for r in cur.values():
        key = (base_name(r), lane(r))
        out[key] = max(out.get(key, 0), _rid(r))
    return out


def _vanished(seen: dict[tuple[str, str], int], cur: dict[str, dict]) -> list[str]:
    """看過、這次卻沒列出（或只剩較舊 run）的 workflow 名。"""
    ids = _newest_ids(cur)
    return sorted({k[0] for k, rid in seen.items() if ids.get(k, -1) < rid})


def _summary(cur: dict[str, dict]) -> str:
    return "、".join(f"{n}={r.get('conclusion') or r.get('status')}"
                    for n, r in sorted(cur.items()))


def write_failures(opts: Options, rc: int, bad: dict[str, dict], ledger: capacity.RerunLedger,
                   run: Runner, now: Callable[[], datetime],
                   capacity_names: Iterable[str]) -> tuple[bool, str]:
    """依終態寫 `--failures-json`；回 (寫成功, 整體類別字串)。未指定路徑＝不寫、類別空。"""
    if not opts.failures_json:
        return True, ""
    flows = failures.collect(bad, run, capacity_runs=capacity_names) if rc == EXIT_FAIL else []
    rows = [{"run": r.get("run"), "attempt": r.get("attempt"), "job": r.get("job"),
             "rule": r.get("rule") or "window"} for r in ledger.rows(opts.sha)]
    report = failures.build_report(sha=opts.sha, branch=opts.branch, overall=OVERALL_OF_RC[rc],
                                   flows=flows, reruns=rows, now=now())
    try:
        failures.write_report(opts.failures_json, report)
    except OSError:
        return False, ""
    return True, failures.overall_category(flows) or ""


def wait(opts: Options, *, run: Runner = default_runner,
         now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
         sleep: Callable[[float], None] | None = None,
         emit: Callable[[str], None] = print,
         trace: Callable[[dict], None] = capacity.trace_to_file,
         on_red: Callable[[Callable[[str], None]], None] | None = None) -> int:
    """阻塞到 CI 跑完或到截止時間；回結束碼（最後一行印 `CI_WAIT_VERDICT=…`）。

    外部因素（APD §6、§21.3，判準住 `capacity.py`）：排不到機器的那支跑完當下、外部服務錯誤的
    那幾支在全部完成後，`gh run rerun <id> --failed` 並繼續等（每支至多 `QUEUE_RERUN_MAX` 次、
    跨行程計次）；其餘紅（真紅）不重跑，外部那幾支跑完後整體仍判 fail。
    判 fail 時在末行之前呼叫 `on_red(say)`（CLI 用來補一趟看板）。"""
    import time as _time
    sleep = sleep or _time.sleep
    start = now()
    deadline = timedelta(minutes=opts.timeout_min)
    grace = timedelta(minutes=opts.grace_min)
    failures_seen = 0
    cur: dict[str, dict] = {}
    seen: dict[tuple[str, str], int] = {}  # (workflow, 類) → 本次等待中列出過的最新 run id
    ledger = capacity.RerunLedger(None if trace is capacity.trace_to_file else trace)
    sent: Counter[int] = Counter()  # run id → 本次等待中發過幾次重跑
    judged: Counter[tuple[int, int]] = Counter()  # (run, attempt) → 提早判過幾次
    rules: set[str] = set()

    def say(msg: str) -> None:
        stamp = now().astimezone(UTC).isoformat(timespec="seconds")
        emit(f"[{stamp}] ci_wait sha={opts.sha[:12]} {msg}")

    def handle(bad: dict[str, dict], **kw) -> capacity.Decision:
        decision = capacity.handle(bad, sha=opts.sha, run=run, ledger=ledger, now=now, say=say,
                                   **kw)
        if decision.verdict == "rerun":
            sent.update(decision.sent)
            rules.update(decision.rules)
        return decision

    def finish(rc: int, msg: str, reason: str = "", *, bad: dict[str, dict] | None = None,
               capacity_names: Iterable[str] = (), external: Iterable[str] = ()) -> int:
        say(msg)
        rounds = max(sent.values(), default=0)
        wrote, category = write_failures(opts, rc, bad or {}, ledger, run, now, capacity_names)
        if not wrote:
            rc, reason, category = EXIT_NO_RUNS, "failures_json_unwritable", ""
        elif rc == EXIT_FAIL and reason == "cloud_capacity_exhausted":
            category = category or "cloud-capacity"
        if rc == EXIT_FAIL and on_red:
            on_red(say)
        emit(format_verdict(
            VERDICTS[rc], sha=opts.sha, runs=len(cur), reason=reason, category=category,
            rerun=(f"{capacity.rerun_label(rules)}×{rounds}" if rounds and not reason else ""),
            external=external if rc == EXIT_FAIL else ()))
        return rc

    while True:
        runs, err, fatal = query_runs(opts.sha, run)
        elapsed = now() - start
        listed: dict[str, dict] = {}
        if runs is not None:
            listed = watched(runs, opts.workflows, run)
            if gone := _vanished(seen, listed):
                runs, err = None, f"清單不完整，看過的 workflow 沒列出：{'、'.join(gone)}"
        if runs is None:
            failures_seen += 1
            if fatal or failures_seen >= MAX_CONSECUTIVE_QUERY_FAILURES:
                return finish(EXIT_NO_RUNS,
                              f"查詢失敗且不再重試（連續 {failures_seen} 次）：{err}",
                              "query_failed")
            say(f"查詢失敗（連續 {failures_seen}/{MAX_CONSECUTIVE_QUERY_FAILURES}）：{err}")
        else:
            failures_seen = 0
            cur = listed
            prev, seen = seen, _newest_ids(cur)
            flows = {base_name(r) for r in cur.values()}
            missing = [w for w in opts.workflows if w not in flows]
            short = max(0, opts.expect - len(flows)) if opts.expect else 0
            pending = {n: r for n, r in cur.items() if r.get("status") != "completed"}
            done = len(cur) - len(pending)
            say(f"完成 {done}/{len(cur)}：{_summary(cur) or '（尚無 run）'}"
                f"{board_reds(runs, flows)}")
            incomplete = bool(missing) or short > 0 or not cur
            if incomplete and elapsed >= grace:
                why = (f"缺少指定 workflow：{'、'.join(missing)}" if missing
                       else f"只有 {len(flows)} 支，少於 --expect {opts.expect}" if short
                       else "查不到任何 run：可能這個提交沒有觸發 workflow、SHA 不對、或 gh 未登入")
                return finish(EXIT_NO_RUNS, f"超過寬限 {opts.grace_min:g} 分鐘仍不齊：{why}")
            if (incomplete or pending) and elapsed < deadline:
                red = {n: r for n, r in cur.items() if r.get("status") == "completed"
                       and r.get("conclusion") not in PASS_CONCLUSIONS
                       and judged[_run_key(r)] < EARLY_JUDGE_TRIES}
                if red:
                    moved = handle(red, external_errors=False).rerun_names
                    judged.update(_run_key(r) for n, r in red.items() if n not in moved)
            if not incomplete and not pending:
                bad = {n: r for n, r in cur.items() if r.get("conclusion") not in PASS_CONCLUSIONS}
                decision = None
                if not bad:
                    named = bool(opts.workflows or opts.expect)
                    if named or (prev == seen and elapsed >= min(grace, deadline)):
                        return finish(EXIT_PASS, f"全部通過（{len(cur)} 支）")
                    say("全綠，等清單連續兩次相同且過寬限才判 pass")
                else:
                    decision = handle(bad)
                if decision is not None and decision.verdict != "rerun":
                    hint = "；".join(
                        f"{n}={r.get('conclusion')}"
                        f"（gh run view {r.get('databaseId')} --log-failed）"
                        for n, r in sorted(bad.items()))
                    exhausted = decision.verdict == "exhausted"
                    return finish(EXIT_FAIL, f"有 workflow 未通過：{hint}",
                                  decision.exhausted_reason if exhausted else "", bad=bad,
                                  capacity_names=decision.capacity_names(bad),
                                  external=decision.external)
        if elapsed >= deadline:
            if not seen:
                return finish(EXIT_NO_RUNS, f"到截止時間 {opts.timeout_min:g} 分鐘仍沒看到任何 run")
            running = "、".join(sorted(n for n, r in cur.items() if r.get("status") != "completed"))
            left = running or "（清單未齊或尚未確認穩定）"
            return finish(EXIT_TIMEOUT, f"到截止時間 {opts.timeout_min:g} 分鐘仍有未完成：{left}")
        sleep(min(opts.interval_sec, (deadline - elapsed).total_seconds()))
