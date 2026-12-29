"""喚醒鏈 v2.1.13 G3＋G4——配額內接力狀態機（§3(c)）＋哨兵 fire 後重掛（§3(d)）。

施工圖＝docs/04_planning/PRD_Amendment_R113_WakeChain_LastMile.md §3(c)/§3(d)（v2.1.13，
2026-08-31 落款）。立案：`_resume_tick()` 的 resume 分支此前是 fire-once——續跑一次即止，
剩餘工作明明有額度也不繼續（G3）；且收窗刪排程但**不清 arm stamp、不重掛哨兵**，喚醒鏈
就此斷線、要等人開下一個 session 才會被 SessionStart 清閂重評（G4）。

WHY 住這裡而不是 `tools/session_resume_planner.py`：`guardrail_cli` 餘裕動工當下實測
750/750（現查 `python AutoClaude/tools/check_loc_budget.py --json`），施工圖 §5 判例
「胖身體一律下 lib、planner 只留最小接線」——同 `resume_route.py`（G1/G2）沿用的判例。

依賴方向：本檔對 `session_resume_planner` 走**函式內 lazy import**（`_planner()`），
而不是模組層 `import`——planner 模組層已 `import relay_machine`，模組層互相 import
會成環；理由與手法逐字同 `tools/lib/sentinel_lifecycle.py::_planner_module()`。

判定序＝⓪→③→④→②→①（自上而下短路，施工圖 §3(c) 表列＋DEF-200-565 的第五判準⓪）：
  ⓪ 同一份逐字稿另有駕駛？—— `state["other_driver"]`＝`other_driver()`：spawn 之後出現 ≥2 條
     鏈頭（互動視窗也在寫同一份檔；`_run_resume` spawn 前閘拒 spawn 時亦置真）。真 ⇒ 一律
     OTHER_DRIVER_STOP（loud、不續棒、重掛哨兵）；`files_changed` 無從分辨是誰改的，不得單獨
     構成進度。判準本體＝`transcript_activity.chain_heads_after`（單一家，本檔只取數）。
  ③ 任務書仍有未完項？—— `resolve()` 讀 handback 交接檔（G2 批 (b) 落地的同一份文件）
     的「## 下一步指令」節；`handback_verdict != written`（含 REFUSE／rc=None／
     resume_failed 三種失敗態）保守回 `True`（無正面完工證據，不得判 DONE——量不到
     ≠ 量到零同一條紀律），`written` 時看該節是否非空（模型須**顯式清空**才算完工，
     判準收在「有沒有文字」這個值域，不猜文字語意）。
  ④ 連續零新進度是否已達 `AUTOSDD_RELAY_NO_PROGRESS_LIMIT` 窗？—— 新進度＝
     `handback_verdict=written ∧ files_changed>0`；`files_changed` 為 spawn 前後兩次
     `git status --porcelain` 快照的差集（`git_paths` SSOT，quotepath-safe）。
  ② `--pace` 現查 band 是否 ∈ {free, notice}？—— 走 `quota_gate.read_quota()` ＋
     `quota_policy.decide()` 同一份純讀取面（零 spawn 子行程，同 `quota_escalation.
     _idle_prepare_watch()` 既有手法）；`unmeasured` 視同不合格（保守向收斂）。
  ① `relay_seq < AUTOSDD_RELAY_MAX_SPAWNS`？

五個判準（⓪ 為假、其餘四個全真）⇒ RELAY_NEXT（重排下一窗）；否則依判定序落 DONE／
NO_PROGRESS_STOP／QUOTA_STOP／RELAY_EXHAUSTED／OTHER_DRIVER_STOP 五個停止次態之一——
**除「RELAY_NEXT 且排程成功」外，全部重掛哨兵**（G4 判準1，含失敗路徑；RELAY_NEXT 排程
失敗＝喚醒鏈斷線，視同停止次態同樣重掛，SD-4）：`_rearm_after_stop()` 沿用既有 PATROL_HANDBACK 手法
（`session_resume_planner._resume_tick` 內同型邏輯的第二個呼叫點，本檔不重寫第二份）。
重掛失敗 ⇒ 清 arm latch（`sentinel_lifecycle_arm.clear_arm_latch`）＋loud——讓下一次
SessionStart 的武裝評估重新來過，不留一個「宣稱已重掛」的假閂鎖（R112 §3-5 同型）。round-label-ok
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import endurance_env  # FIX3：無人續跑結局的持久記錄居所（stdlib-only，模組層 import 不成環）
import git_paths
import quota_policy
import resume_cost  # improving_113 W2：喚醒成本落帳（純函式模組；本檔是唯一接線點）
import resume_route  # DEF-200-516 7-A：handback 標題比對規則的唯一家（`heading_hit`）
import transcript_activity  # DEF-200-565：「另有駕駛」＝同一份逐字稿的鏈頭數（判準⓪的取數）
import unattended_authz  # INV1/INV4：無人看管旗標名的 SSOT（不在本檔開第三個字面家）

#: 每 reset 視窗 spawn 上限；出廠 2（施工圖 §3(c) 常數表）。
RELAY_MAX_SPAWNS_ENV = "AUTOSDD_RELAY_MAX_SPAWNS"
RELAY_MAX_SPAWNS_DEFAULT = 2
#: 連續無新進度停止閾；出廠 1＝對齊 R112「零推進即停」語意。round-label-ok
RELAY_NO_PROGRESS_LIMIT_ENV = "AUTOSDD_RELAY_NO_PROGRESS_LIMIT"
RELAY_NO_PROGRESS_LIMIT_DEFAULT = 1

#: 次態字面（狀態機表，施工圖 §3(c)）。
STATE_RELAY_NEXT = "RELAY_NEXT"
STATE_DONE = "DONE"
STATE_NO_PROGRESS_STOP = "NO_PROGRESS_STOP"
STATE_QUOTA_STOP = "QUOTA_STOP"
STATE_RELAY_EXHAUSTED = "RELAY_EXHAUSTED"
#: DEF-200-565：第五個停止次態——同一份逐字稿另有駕駛（互動視窗也在寫）。
STATE_OTHER_DRIVER_STOP = "OTHER_DRIVER_STOP"

#: band 判準②：`--pace` 現查 band 必須落在這兩帶才續燒（unmeasured／收緊皆不合格）。
#: QVD C12：續燒＝判決 CONTINUE；free／notice 兩個帶字面只留給既有重放探針與測試替身（同義）。
_BAND_OK = frozenset({"CONTINUE", quota_policy.BAND_FREE, quota_policy.BAND_NOTICE})

#: handback 交接檔（§3(b)）「還有未完項」的判準面：該節非空即視為未完項，模型須
#: 顯式清空才算完工。與 `resume_route.HANDBACK_MARKERS` 同一份文件，不同一個判準
#: （後者驗四節齊備、本檔只看其中一節的內容）。
_NEXT_STEP_HEADING = "## 下一步指令"

#: 停止次態 → 事件名／why／叫人與否／人話理由（施工圖 §4 V-c1：每個次態唯一一組）。
_STOP_EVENT = {STATE_DONE: "relay_done", STATE_NO_PROGRESS_STOP: "relay_stopped",
              STATE_QUOTA_STOP: "relay_stopped", STATE_RELAY_EXHAUSTED: "relay_stopped",
              STATE_OTHER_DRIVER_STOP: "relay_stopped"}
_STOP_WHY = {STATE_NO_PROGRESS_STOP: "no_progress", STATE_QUOTA_STOP: "band",
            STATE_RELAY_EXHAUSTED: "cap", STATE_OTHER_DRIVER_STOP: "other_driver"}
_STOP_REASON = {
    STATE_DONE: "接力工作已完成（handback「## 下一步指令」節已清空，判定無未完項）",
    STATE_NO_PROGRESS_STOP: "接力已連續無新進度達停止門檻，停止自動續跑",
    STATE_QUOTA_STOP: "額度帶已收緊（非 free/notice），交回哨兵巡邏",
    STATE_RELAY_EXHAUSTED: "接力已達每視窗 spawn 上限，停止自動續跑，留任務書給人",
    STATE_OTHER_DRIVER_STOP: "同一份逐字稿另有駕駛（互動視窗也在動）：本窗不續棒，交回哨兵巡邏，請確認誰在開車",  # noqa: E501
}
#: DEF-200-575：spawn 的 stderr 帶 harness 停扇出標記時，叫人的理由要點名成因——它在痕跡上與
#: 「主 agent 沒起來」的 no_progress 長得一樣，修法卻完全不同（派棒總預算 vs. 權限牆／任務書）。
HARNESS_KILL_NOTE = (
    "；🔴 這一窗的扇出是被 harness 的背景等待上限停掉的（spawn stderr 帶 "
    f"`{unattended_authz.HARNESS_BG_KILL_MARK}`）——主 agent 派出的棒總預算超過 spawn 環境注入的 "
    f"{unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS // 60} 分鐘上限，不是主 agent 沒起來")
#: 恰三個停止次態需要「叫人」（loud）：無新進度（故障訊號）、達 spawn 上限（人工決策）與同 session
#: 另有駕駛（雙駕駛，人得知道發生過）。DONE（正常結束）與 QUOTA_STOP（交回既有哨兵巡邏）不吵：
#: 仍呼叫 `escalation.alert()` 收超齡殘骸，但不點名本窗任務書（`settle_window` 隨後要寫它、哨兵要
#: 站在它上面；DEF-200-516 7-B）。
_LOUD_STATES = frozenset({STATE_NO_PROGRESS_STOP, STATE_RELAY_EXHAUSTED, STATE_OTHER_DRIVER_STOP})
#: FIX3(a)：持久結局檔記的 reason 字面（恰對應 _LOUD_STATES 三個「需要人知道」的停止次態）。
#: 刻意與 `_STOP_WHY` 分開（後者 exhausted＝"cap"；本檔結局檔對外語意用 "exhausted"）。
_OUTCOME_REASON = {STATE_NO_PROGRESS_STOP: "no_progress", STATE_RELAY_EXHAUSTED: "exhausted",
                   STATE_OTHER_DRIVER_STOP: "other_driver",
                   # sessionctl D7b（FR-SC-21）：每一窗收窗都記結局，非 loud 次態也有字面
                   STATE_DONE: "done", STATE_QUOTA_STOP: "quota_stop",
                   STATE_RELAY_NEXT: "relay_next"}


def _int_env(name: str, default: int) -> int:
    """壞值／缺席一律退回出廠預設（同 planner `_transcript_cap()` 既有紀律，下界 1）。"""
    raw = str(os.environ.get(name) or "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    return value if value >= 1 else default


def max_spawns() -> int:
    return _int_env(RELAY_MAX_SPAWNS_ENV, RELAY_MAX_SPAWNS_DEFAULT)


def no_progress_limit() -> int:
    """連續零新進度的停止門檻。

    🔴 INV4（掌舵者 2026-09-05 事故）：**無人看管回合一律夾到 1**——第一次沒進度（權限牆／
    沒起來／沒改檔 ⇒ `made_progress` 為假）就停，不得靠 `AUTOSDD_RELAY_NO_PROGRESS_LIMIT`
    放寬成多窗續燒。掌舵者原則「主 agent 沒成功，哪來的後續；沒起來就不要浪費 token」。
    互動回合（無旗標）仍讀 env（射程只在無人回合）。旗標名走 `unattended_authz` SSOT。

    🔴 R11X 縱深防禦：判準是鍵存在性（`in os.environ`），不是 Python 真值測試——同
    `session_resume_planner.probe_quota()` 那一側的理由：`AUTOSDD_UNATTENDED=""`
    （鍵存在但空字串）用真值測試會被誤判成「非無人模式」，讓這道煞車在邊界值上失效。
    """
    if unattended_authz.UNATTENDED_ENV in os.environ:
        return 1
    return _int_env(RELAY_NO_PROGRESS_LIMIT_ENV, RELAY_NO_PROGRESS_LIMIT_DEFAULT)


def current_band(now: datetime) -> str:
    """判準②現查（QVD §3.5 C12）：改讀**單一權威判決**——`ACTION == CONTINUE` 且非
    `deg=unmeasured` ⇒ `"CONTINUE"`（續燒）；其餘回判決動作字面（`band_ok` 為假＝不續燒；
    量不到沿用 relay 既有 fail-closed）。扁平檔不 import sessionctl：判決經呼叫端 planner 取。"""
    r = _planner().ruling_io.gather(now=now).ruling
    if r.action == "CONTINUE" and r.reserve_until:
        return "WEEKLY_RESERVE"  # 週保留段：無人續跑不燒（REQ-QW-92）
    return "CONTINUE" if r.action == "CONTINUE" and not r.degraded else r.action

def _resume_after_reserve(state: dict, band: str, now: datetime, outcome: dict):
    """週保留段只是「現在不燒」：除保留段外本來會接下一窗的，改排在解除時刻接回（REQ-QW-92）；
    不新增常駐。回 `(outcome, 解除時刻或 None)`。"""
    if band != "WEEKLY_RESERVE":
        return outcome, None
    later = resolve(state, "CONTINUE", max_spawns=max_spawns(),
                    no_progress_limit=no_progress_limit())
    try:
        ruling = _planner().ruling_io.gather(now=now).ruling
        until = datetime.fromisoformat(ruling.reserve_until).astimezone()
    except (TypeError, ValueError):
        return outcome, None
    if later["next_state"] != STATE_RELAY_NEXT or until <= now:
        return outcome, None
    return later, until


def band_ok(band: str) -> bool:
    return band in _BAND_OK


def _git_running() -> bool | None:
    """有沒有 git 行程在跑（可能持有 index.lock）：`True`／`False`；`None`＝查不出來。

    POSIX 走 `pgrep -x git`（rc 0＝有、1＝無、其餘＝查不出）；Windows 走 `tasklist`（查不到
    映像名即「無」）。**行程名精確比對**：`git-remote-https` 之類的幫手行程不算持鎖者。
    """
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # POSIX 上取 0＝不加旗標（鐵律三）
    try:
        if os.name == "nt":
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq git.exe", "/NH", "/FO", "CSV"],
                capture_output=True, encoding="utf-8", errors="replace", timeout=10,
                check=False, creationflags=flags)
            return "git.exe" in proc.stdout.lower() if proc.returncode == 0 else None
        proc = subprocess.run(["pgrep", "-x", "git"], capture_output=True, encoding="utf-8",
                              errors="replace", timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(proc.returncode)


def _git_dir(repo_root: Path) -> Path:
    """`.git` 目錄本體；worktree／submodule 的 `.git` 是檔（`gitdir: <路徑>`）⇒ 解出它指的目錄。"""
    dot = Path(repo_root) / ".git"
    text = _read_text(dot).strip() if dot.is_file() else ""
    if not text.startswith("gitdir:"):
        return dot
    return Path(repo_root) / text.removeprefix("gitdir:").strip()


def stale_index_lock(repo_root: Path, now: datetime, *, max_age_seconds: float = 600,
                     pgrep=None) -> dict | None:
    """PRD §8-3：`.git/index.lock` 陳舊檢查。無鎖、或鎖齡 ≤ `max_age_seconds` ⇒ `None`；否則回
    `{path, age_seconds, action, reason, moved_to}`。

    `action="removed"` 只在**確認無 git 行程**時發生，而且是**改名**成 `index.lock.stale-<時間戳>`
    （可逆，不 unlink）；有 git 行程、或查不出來（`pgrep()` 回 `None`）、或改名失敗 ⇒ `"kept"`
    ——量不到 ≠ 沒人持鎖。`pgrep` 是注入縫：零參數可呼叫，回 `True`／`False`／`None`
    （同 `_git_running()`）。本函式不拋例外（呼叫端是無人看管的續跑窗）。
    """
    lock = _git_dir(repo_root) / "index.lock"
    try:
        age = now.timestamp() - lock.stat().st_mtime
    except OSError:  # 沒有鎖（最常見）或讀不到：都沒有東西可處置
        return None
    if age <= max_age_seconds:
        return None
    info = {"path": str(lock), "age_seconds": round(age, 1), "moved_to": None}
    running = (pgrep or _git_running)()
    if running is not False:
        return {**info, "action": "kept", "reason": (
            "有 git 行程在跑，鎖可能仍有主" if running else "查不出 git 行程是否在跑（不動手）")}
    aside = lock.with_name(f"index.lock.stale-{now.strftime('%Y%m%dT%H%M%S%z')}")
    try:
        lock.rename(aside)
    except OSError as exc:
        return {**info, "action": "kept", "reason": f"改名失敗：{exc}"}
    return {**info, "moved_to": str(aside), "action": "removed",
            "reason": f"鎖齡 {age:.0f}s > {max_age_seconds:.0f}s 且無 git 行程 ⇒ 改名保留（可逆）"}


def git_status_snapshot(repo_root: Path) -> frozenset[str] | None:
    """`git status --porcelain` 一次快照（quotepath-safe，SSOT＝`git_paths`）。

    量不到（逾時／git 不可達／非零 rc）回 `None`——呼叫端（`files_changed()`）把它當
    保守值處理：量不到 ≠ 有改動，不得誤判成本窗有進度。
    """
    try:
        proc = git_paths.run(repo_root, "status", "--porcelain")
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return frozenset(line for line in proc.stdout.splitlines() if line)


def files_changed(before: frozenset[str] | None, after: frozenset[str] | None) -> int:
    """兩次快照的差集筆數（判準④「新進度」的取數）；任一快照量不到 ⇒ 0。

    差集而非計數变化：窗前既有髒污（〈可重啟點四條件〉的 `git stash create` 保全常態）
    留在 `before` 集合裡不會被算進本窗進度；窗內新增／狀態改變（如某檔從未追蹤變已
    暫存）的那一行在 `after` 集合裡是新字面，會被算進差集。
    """
    if before is None or after is None:
        return 0
    return len(after - before)


def snapshot_log_fields(snapshot: frozenset[str] | None, lock: dict | None = None) -> dict:
    """R115 修復 F3：把一次 porcelain 快照壓成稽核痕跡可負擔欄位（施工圖§3(c)判準④ round-label-ok
    「前快照落 resume log 痕跡」，此前只活在 `_run_resume()` 的行程記憶體，差集數字
    事後不可稽核）。回行數＋內容雜湊，**不灌 porcelain 全文**進 log——全文可能含使用者
    路徑／檔名且無上限成長，同誠實劃界第 8 條「量不到 ≠ 有改動」的保守紀律：`snapshot`
    為 `None`（量不到）時兩鍵誠實回 `None`，不得偽裝成「0 筆改動」。
    `lock`＝`stale_index_lock()` 的處置結果（PRD §8-3）：有才多帶 `index_lock` 欄，沒有就不帶鍵。
    """
    extra = {"index_lock": lock} if lock else {}
    if snapshot is None:
        return {"lines": None, "digest": None, **extra}
    return {"lines": len(snapshot), **extra,
            "digest": hashlib.sha256("\n".join(sorted(snapshot)).encode("utf-8")).hexdigest()}


def _section_text(text: str, heading: str) -> str:
    """取 `heading` 之後、下一個 `## ` 之前的內容（不含標題行；找不到標題回空字串）。

    切法同 `sentinel_lifecycle._section()`（同一份 handback 文件的段落格式），本檔獨立一份是因為
    那一支是私有名稱且射程鎖在 handback 四個標記的摘要輸出，不宜跨模組借用私有名稱做另一種用途。
    🔴 標題比對走 `resume_route.heading_hit`（與 `handback_verdict` 共用的唯一規則）：此前整行
    相等，帶後綴的「## 下一步指令（…）」被當成沒有這節 ⇒ 誤判 DONE（DEF-200-516 順帶發現 7-A）。
    """
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if resume_route.heading_hit(ln, heading)]
    if not starts:
        return ""
    start = starts[0] + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")),
               len(lines))
    return "\n".join(lines[start:end]).strip()


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def handback_next_steps(session_id: str) -> str:
    """武裝任務書時要填進 §3 的內容（DEF-200-567）：同 sid 的 handback 存在且「## 下一步指令」節
    非空 ⇒ 該節原文（前置一行來源與 handback mtime 的標註）；否則回 `""`（§3 留 TODO，呼叫端出聲）。

    喚醒 prompt 要 leg「照任務書第 3 節做」，而骨架的 §3 只有 `claude -r` 與 TODO——leg 只能讀
    記憶檔自救（2026-10-21 兩支 leg 的 handback 都這樣記）。取節沿用 `_section_text`（與
    `resolve()` 判未完項同一條規則）；不另立 SSOT：填進去的是 handback 這份文件**當下**的
    原文，下次武裝重填。
    """
    path = resume_route.handback_report(session_id)
    body = _section_text(_read_text(path), _NEXT_STEP_HEADING)
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return ""
    return (f"> 以下取自上一窗 handback（`{path}`，mtime {mtime.isoformat(timespec='seconds')}）"
            f"的「{_NEXT_STEP_HEADING}」節原文——宣稱不是證據，重啟後第一件事仍是重驗。\n\n{body}"
            ) if body else ""


def plan_has_remaining_work(handback_verdict: str, handback_text: str) -> bool:
    """判準③：`handback_verdict != "written"`（含三種失敗態）保守回 `True`；
    `"written"` 時看 handback 的「## 下一步指令」節是否非空。
    """
    if handback_verdict != "written":
        return True
    return bool(_section_text(handback_text, _NEXT_STEP_HEADING))


def made_progress(handback_verdict: str, files_changed_count: int) -> bool:
    """判準④用：本窗「新進度」＝ handback 寫成 ∧ 真有檔案改動。"""
    return handback_verdict == "written" and files_changed_count > 0


# 🔴 2026-09-07 掌舵者裁決（SA＋SD 兩位獨立審查通過）：此處原有 `followup_allowed(state)`
# ＝INV3 判準本體（`last_window_made_progress ∧ relay_seq≥1` 才准 fan-out），連同 INV2
# （第一無人視窗禁呼叫 Task／Agent／Workflow）一併**移除**。掌舵者原話：「若是主 Agent 是
# 活的，主 Agent 要執行啥都可以，要呼叫朋友的可以」——訂閱制帳號，額度風險已由
# `max_spawns()`（每視窗 spawn 上限）＋牆鐘 timeout（`unattended_authz.RESUME_HARD_WALL_SECONDS`）＋INV4（`no_progress_limit()` 在  # noqa: E501
# 無人回合夾到 1）三層界住，不需要再加一層分階段信任機制。
# 🔴 保留不動：INV1（無人等額度時零付費探測）與 INV4（一次沒進度就停）——後者的判準本體
# 就在上面的 `no_progress_limit()`，其「鍵存在性而非真值測試」的空字串繞過修補不得回退。
# `relay_seq` 因此只剩一個讀取點：`resolve()` 內的 `under_cap = seq < max_spawns`（spawn
# 上限，與已移除的 followup gate 完全獨立），該讀取點必須保留。

# ─────────────── INV5（掌舵者 2026-09-05）：單一擁有者——同 session 不得雙 job 各自探測
#: 續航兩族排程的工作名前綴（哨兵＝`AutoSDD_Sentinel_<sid>`；續跑＝`AutoSDD_SessionResume_<sid>`，
#: 見 `session_resume_planner.sentinel_task_name`／`resume_task_name`）。兩者皆 per-session。
#: 第三個 `AutoSDD_EngineResume_`＝引擎續跑族（`engine_resume_job.py`），**不是** per-session：
#: 尾段是 `<playbook 雜湊>_<觸發分鐘>`，這裡只登記家族前綴；抽出來的「id」不會與任何真 session
#: id 相等。
_JOB_PREFIXES = ("AutoSDD_Sentinel_", "AutoSDD_SessionResume_", "AutoSDD_EngineResume_")


def job_session(task_name: str) -> str:
    """從排程工作名抽出 session id（兩族前綴皆認）；認不出回 ""。"""
    name = str(task_name or "")
    for prefix in _JOB_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):]
    return ""


def other_owner_for_session(session_id: str, existing_jobs, my_task: str) -> str:
    """🔴 INV5：回同一 session 但**不同工作名**的既有排程（＝第二個會獨立探測/spawn 的
    做工者）；無則回 ""。存在 ⇒ 呼叫端不得再武裝第二個 prober（擇一擁有）。

    誠實劃界：**同名不算衝突**——schtasks 的 `Register-ScheduledTask -Force` 是原子覆蓋、
    launchd 的 bootout+bootstrap 亦冪等覆蓋，同名重掛本就是「確保已武裝」語意（哨兵正常
    重掛必須放行，否則自己擋死自己）。判準只認「不同工作名 × 同 session」。`existing_jobs`
    為 `None`（list_jobs 量不到）或空 ⇒ 回 ""（fail-open：呼叫端寧可多一支也不要沒有哨兵）。
    `session_id` 為空時一律回 ""（抽不出可比對的 session ⇒ 不誤判成衝突）。
    """
    sid = str(session_id or "")
    if not sid:
        return ""
    mine = str(my_task or "")
    for job in existing_jobs or ():
        candidate = str(job)
        if candidate and candidate != mine and job_session(candidate) == sid:
            return candidate
    return ""


#: M-13：`_register_and_record`／`--register-schtasks` 共用的「已被 INV5 擋下」信號。
#: 呼叫端須把它當「無事發生的成功」（不武裝、不誤報 armed），不得當一般憑證印出。
DEFERRED_CREDENTIAL = "deferred(single-owner)"


def single_owner_conflict(session_id: str, my_task: str, plan: Path) -> bool:
    """INV5 下沉（M-13，掌舵者 2026-09-05 事故續修）：`_arm_sentinel` 此前是**唯一**查
    `other_owner_for_session` 的一站；`_arm_endurance`（經 `_register_and_record`）與
    `--register-schtasks` 手動路徑完全不查，同一 session 兩支排程各自探測/spawn 的
    事故從這兩條手動路徑依然可以重現。

    真的有另一支（跨族）owner ⇒ 落 `sentinel_single_owner_deferred` 痕跡（與
    `_arm_sentinel` 既有痕跡同一個事件名）並回 `True`；`list_jobs` 量不到（`None`）
    ⇒ fail-open 回 `False`（寧可多一支也不要沒有哨兵，同 `_arm_sentinel` 既有紀律）。
    """
    planner = _planner()
    if why := _no_rearm_reason(str(session_id or "")):  # NMA R2／R6：人關／stop 後不掛排程
        planner.append_log(planner.endurance_log_path(plan), "register_refused_closed_by_human",
                           why=why, mine=my_task, session_id=str(session_id or ""))
        return True
    jobs = planner.schedule_backend.select().list_jobs("AutoSDD_")
    if jobs is None:
        return False
    owner = other_owner_for_session(str(session_id or ""), jobs, my_task)
    if not owner:
        return False
    planner.append_log(planner.endurance_log_path(plan), "sentinel_single_owner_deferred",
                       owner=owner, mine=my_task, session_id=str(session_id or ""))
    return True


def advance_no_progress_streak(streak: int, progressed: bool) -> int:
    """新 streak：本窗有進度歸零，否則 +1。"""
    return 0 if progressed else streak + 1


def no_progress_ok(streak: int, limit: int) -> bool:
    """判準④：streak 尚未達到連續零進度的停止門檻。"""
    return streak < limit


def other_driver(transcript: Path | None, spawn_at: float) -> bool:
    """判準⓪的取數：`spawn_at`（epoch 秒）之後，同一份逐字稿出現 ≥2 條鏈頭＝另有駕駛也在寫它
    （`transcript_activity.chain_heads_after`；DEF-200-565）。逐字稿缺席／讀不動 ⇒ `False`：量不到
    ≠ 有人，且無人看管的 spawn 後檢不得因此拋例外。"""
    return transcript is not None and (
        transcript_activity.chain_heads_after(transcript, spawn_at)
        >= transcript_activity.OTHER_DRIVER_HEADS)


def next_state(*, has_remaining: bool, streak_ok: bool, band_is_ok: bool,
               under_cap: bool, other_driver: bool = False) -> str:
    """接力狀態機的純判定（施工圖 §3(c) 表；判定序 ⓪→③→④→②→①，自上而下短路）。

    三十二格真值表的唯一入口：`other_driver` 為假（省略即假）的十六格逐格不變——僅全真格回
    `RELAY_NEXT`，其餘依序落四個停止次態之一；為真的十六格一律 `OTHER_DRIVER_STOP`（⓪ 排在
    ③ 之前：雙駕駛的事實比「已完工」「有進度」都優先，`files_changed` 無從分辨是誰改的）。
    """
    if other_driver:
        return STATE_OTHER_DRIVER_STOP
    if not has_remaining:
        return STATE_DONE
    if not streak_ok:
        return STATE_NO_PROGRESS_STOP
    if not band_is_ok:
        return STATE_QUOTA_STOP
    if not under_cap:
        return STATE_RELAY_EXHAUSTED
    return STATE_RELAY_NEXT


def resolve(state: dict, band: str, *, max_spawns: int, no_progress_limit: int) -> dict:
    """把 `state` 目前已知的本窗欄位（`handback_verdict`／`handback_path`／`files_changed`／
    `relay_seq`／`relay_no_progress_streak`／`other_driver`）換算成五個判準輸入，
    跑狀態機，回**要合併回 state 的欄位**（含 `next_state`，呼叫端 `pop()` 取用）。

    純函式（不寫檔、不呼叫排程器）：副作用（重排下一窗／重掛哨兵／寫痕跡）留給
    `settle_window()`，好讓判定本身可以在沒有 planner／schtasks 的情況下獨立測試。
    """
    verdict = str(state.get("handback_verdict") or "missing")
    hb_path = str(state.get("handback_path") or "")
    hb_text = _read_text(Path(hb_path)) if hb_path and verdict == "written" else ""
    remaining = plan_has_remaining_work(verdict, hb_text)
    changed = int(state.get("files_changed") or 0)
    other = bool(state.get("other_driver"))
    # DEF-200-565：有別的駕駛時 `files_changed` 無從分辨是誰改的 ⇒ 不得單獨構成進度。
    progressed = made_progress(verdict, changed) and not other
    seq = int(state.get("relay_seq") or 0)
    streak = advance_no_progress_streak(int(state.get("relay_no_progress_streak") or 0),
                                       progressed)
    outcome = next_state(has_remaining=remaining,
                        streak_ok=no_progress_ok(streak, no_progress_limit),
                        band_is_ok=band_ok(band), under_cap=seq < max_spawns,
                        other_driver=other)
    # 2026-09-07：`last_window_made_progress` 落盤鍵一併移除——它唯一的讀者是已拆除的
    # INV3 gate（`followup_allowed`）。`progressed` 本身仍在用：它是判準④（streak）的輸入。
    return {"next_state": outcome, "relay_no_progress_streak": streak, "files_changed": changed,
            "relay_seq": seq + 1 if outcome == STATE_RELAY_NEXT else seq}


def apply_reset_at(state: dict, new_reset_at: str) -> None:
    """R115 修復 F4：寫入新 `reset_at` 前先比對舊值（施工圖 §3(c)「計數持久化」—— round-label-ok
    「歸零邊界＝觀測到 `reset_at` 變更」此前只是散文，`_resume_tick` rearm 分支與
    `_sentinel_tick` arm_reset 分支各自就地改寫 `reset_at` 卻從未歸零 `relay_seq`／
    `relay_no_progress_streak`）。真的變更 ⇒ 兩個計數歸零，不得沿用上一個額度視窗的
    接力計數；未變更（如同一撞線事件的重複巡邏、或 transient 退避不動 reset_at）⇒
    保留既有計數。兩個呼叫站點共用同一份判準，不留第二個家。
    """
    if str(state.get("reset_at") or "") != str(new_reset_at or ""):
        state["relay_seq"] = 0
        state["relay_no_progress_streak"] = 0
    state["reset_at"] = new_reset_at


def reset_not_reached(state: dict, now: datetime, skew_seconds: int) -> dict | None:
    """DEF-200-516：PRD §4.5.2「早醒」判準——`now < reset_at＋skew` ⇒ 回 `{reset_at, due,
    remaining_seconds}`，否則 `None`（呼叫端照修前走）。「何時問」的唯一述詞；「答案是什麼」
    （`quota_open`）一個字不動。立案：launchd 續航 plist 同時掛 `StartInterval`（自我修復底盤）與
    `StartCalendarInterval`，interval 在 calendar 前 2h16m 叫醒 tick，而 tick 此前不看時間就探測、
    spawn、收尾拆掉一次性排程（reset 時刻零續跑）。

    `None`＝閘不適用或已到時間：`reset_at` 空／解不出（fail-open，行為同修前）；`kind=="sentinel"`
    （時間判斷已由 `sentinel_decide` 做過，且該狀態塊的 reset_at 可能是更早一次 arm_reset 的殘留）。
    整秒比較：`register_endurance` 的 `strftime` 截掉小數秒，Windows `-Once` 可能早 1 秒內觸發。
    """
    if state.get("kind") == "sentinel":
        return None
    try:
        reset_at = datetime.fromisoformat(str(state.get("reset_at") or "")).astimezone()
        due = reset_at + timedelta(seconds=skew_seconds)
        remaining = int(due.timestamp()) - now.timestamp()
    except (ValueError, OverflowError, OSError):  # 壞值＝閘不適用：不得讓新增的判準成為崩潰源
        return None
    return None if remaining <= 0 else {"reset_at": reset_at.isoformat(), "due": due,
                                       "remaining_seconds": round(remaining)}


#: `reset_source` 白名單：觀測值，或被誠實標示的宣稱；猜出來的 reset 不在內。消費端＝planner
#: 的 `relay_problems`。後兩個字面各自獨立（ADR-XPLAT-014 約束 2／3）：L0 不借 `operator`、
#: L1 不借 `transcript-verbatim`。史料見本輪證據檔〈九〉。
SOURCE_ASSERTED = "operator-asserted"  # L0：操作者顯式 --at 宣稱的時刻（不是觀測值）
SOURCE_AUTHORITATIVE = "endpoint-authoritative"  # L1：額度端點實測的 resets_at
#: DEF-200-562：harness 切斷通知自報的續接時刻是觀測值，不是猜的。
SOURCE_HARNESS_CUTOFF = "harness-cutoff-notice"
RESET_SOURCES = ("transcript-verbatim", "probe-verbatim", "operator", "halt-marker",
                 SOURCE_ASSERTED, SOURCE_AUTHORITATIVE, SOURCE_HARNESS_CUTOFF)


def manual_state(session_id: str, plan: Path, args, task: str, transcript: Path,
                 at: datetime | None) -> dict:
    """手動 `--register-schtasks` 寫進任務書的狀態塊（DEF-200-456）：骨架與武裝路徑同一份。

    `at`＝結構化時刻，只有缺 `--at`、取額度快取實測時才非 `None`（觸發時刻＝reset＋緩衝）
    ⇒ 端點權威值；顯式 `--at` 是操作者宣稱，`reset_at` 留空。
    """
    planner = _planner()
    state = planner._base_state(session_id, plan, args, "manual", task)
    state.update(transcript=str(transcript), reset_at="", reset_source=SOURCE_ASSERTED)
    if at is not None:
        skew = timedelta(seconds=planner.RESET_SKEW_SECONDS)
        state.update(reset_at=(at - skew).isoformat(), reset_source=SOURCE_AUTHORITATIVE)
    return state


def _planner():
    """lazy import `session_resume_planner`（同 `sentinel_lifecycle._planner_module()`
    既有理由：planner 模組層已 `import relay_machine`，模組層互相 import 會成環）。
    """
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import session_resume_planner as planner  # noqa: PLC0415 — 見 docstring（成環）

    return planner


def _remove_unless_self(planner, state: dict) -> int | None:
    """拆掉狀態塊記的那支排程——**除非它就是即將重掛的同名哨兵**（回 `None`＝原地重掛）。

    DEF-200-267 F2-①（與 `planner._resume_tick` PATROL_HANDBACK 同型）：mac 上 resume-tick
    就跑在哨兵 job 內（`_sentinel_tick` probe 分支直接委派），`state["task_name"]`＝哨兵
    自己。「先拆再武裝」＝延後 bootout ＋ 冪等 no-op 武裝 ⇒ 父退場後接班者被拆（喚醒鏈
    斷線、stamp 說謊）。同名 ⇒ 不拆，`_rearm_after_stop()` 的 `arm()` 本就是「確保已武裝」。
    Windows 的 `-Once` 續航排程名字不是哨兵 ⇒ 照舊拆（不得反過來永不釋放）。
    """
    task = str(state.get("task_name") or "")
    if task and task == planner.sentinel_task_name(str(state.get("session_id") or "")):
        return None
    return planner._schtasks_remove(task)


def _no_rearm_reason(sid: str) -> str | None:
    """不得掛排程／接力的原因；None＝照常。「人關的」（含 `sessionctl stop`）判準只有
    `lost_window.human_closed` 一個家。"""
    why = _planner().no_main_window.human_closed(sid)  # 本檔不 import sessionctl（AC-QV-10c）
    return why if isinstance(why, str) else None


def _rearm_after_stop(planner, args, state: dict, plan: Path, log: Path) -> int:
    """G4 判準1（fire 後重掛）：四個停止次態一律重掛哨兵，含失敗路徑（rc=None／
    resume_failed／REFUSE 依 §3(c) 失敗態歸屬同樣走到這裡）。

    命名歸位＋逐字稿解析沿用既有 PATROL_HANDBACK 手法（`_resume_tick` 內同型邏輯的
    第二個呼叫點）；重掛失敗 ⇒ 清 arm latch＋loud，讓下一次 SessionStart 的武裝評估
    重新來過，不留一個「宣稱已重掛」的假閂鎖。
    """
    if why := _no_rearm_reason(str(state.get("session_id") or "")):
        planner.append_log(log, "rearm_skipped", why=why)
        return 0
    raw = str(state.get("transcript") or "")
    seen = Path(raw) if raw else planner.resolve_transcript(state.get("session_id") or "")
    args.task_name = planner.DEFAULT_TASK_NAME
    rc = planner._arm_sentinel(args, seen, plan) if seen is not None else 1
    if rc != 0:
        import sentinel_lifecycle_arm  # noqa: PLC0415 — 只在失敗路徑才需要

        sentinel_lifecycle_arm.clear_arm_latch(str(state.get("session_id") or ""))
        planner.escalation.alert(
            f"重掛哨兵失敗（rc={rc}）：喚醒鏈斷線，已清 arm latch 供下次 SessionStart 重新評估",
            state, loud=True, plan=plan)
    return rc


def stop_reason(next_st: str, state: dict) -> str:
    """停止次態給人看的理由（純函式）：`state["harness_bg_kill"]` 為真時附 `HARNESS_KILL_NOTE`。"""
    return _STOP_REASON[next_st] + (HARNESS_KILL_NOTE if state.get("harness_bg_kill") else "")


def _record_outcome(state: dict, next_st: str, band: str, now: datetime) -> None:
    """sessionctl D7b：每窗收窗落一行持久結局（起訖、路線、五小時軸前後讀數、handback 路徑）。
    `endurance_env` 舊簽名（無新欄）時退回舊呼叫；永不拋（落帳失敗不得擋收窗）。"""
    sid, reason = str(state.get("session_id") or ""), _OUTCOME_REASON.get(next_st, str(next_st))
    base = {"reset_returned": band_ok(band), "handback_path": str(state.get("handback_path") or "")}
    extra = {"started_at": state.get("window_started_at"), "ended_at": now.isoformat(timespec="seconds"),  # noqa: E501
             "route": state.get("route_strategy"), "pct_before": state.get("pct_before"),
             "pct_after": state.get("pct_after"), "handback": base["handback_path"],
             "pct_note": resume_cost.pct_lost_note(state.get("pct_before"),
                                                   state.get("pct_after"))}
    with contextlib.suppress(Exception):
        try:
            endurance_env.record_unattended_outcome(sid, reason, **base, **extra)
        except TypeError:
            endurance_env.record_unattended_outcome(sid, reason, **base)


def settle_window(args, state: dict, plan: Path, log: Path, resume_rc: int | None) -> int:
    """v2.1.13 G3+G4：`_resume_tick()` resume 分支收尾——rc 落定＋handback 後檢之後，
    接力狀態機判定 → `RELAY_NEXT` 重排下一窗，或四個停止次態之一重掛哨兵。

    planner 端只有一個呼叫點（見 `_resume_tick` 「action == resume」分支），且刻意
    把整段流程收在這裡而不留在 planner——`guardrail_cli` 餘裕為 0，胖身體只能在這裡。

    🔴 `resume_rc`＝`_run_resume()` 的原始 rc，**停止次態的回傳值必須沿用它**
    （`resume_rc if resume_rc is not None else 1`，逐字同修改前 `_resume_tick` 共用尾段
    的既有契約，回歸鎖＝`ResumeTickWritesStateOnlyAfterConfirmingTest`）——重掛哨兵是
    G4 的旁支自癒動作，它自己的 rc 只進痕跡（`relay_rearmed`／`relay_rearm_failed`），
    不得覆蓋掉「claude 這次到底有沒有真的跑完」這個既有語意。`RELAY_NEXT` 是本批新增
    的次態、沒有既有契約要沿用，回傳排程 rc（同 `_resume_tick` 既有 `rearm`／
    `patrol_handback` 兩支的既有慣例：排出去的動作用它自己的 rc）。

    SD-4：`RELAY_NEXT` 排程失敗（`_register_and_record` rc≠0）**視同停止次態**——
    不記 `relay_spawned`（那是含憑證的成功痕跡）、改記 `relay_spawn_failed`＋loud、
    best-effort 拆自己的 -Once 排程、走 `_rearm_after_stop()`；回傳仍沿用排程 rc
    （rearm rc 不得覆蓋，同上段契約）。`relay_seq` 不回退：fail-safe 方向，失敗窗
    燒掉一格只會讓接力更早停。

    SD-8：主體自 `now = ...` 起整段 try/except——本函式由 pythonw 無 console 行程
    執行（stderr=None），未捕捉例外＝行程靜默消失：-Once 排程沒拆、哨兵沒重掛、
    arm latch 沒清、零痕跡。`_planner()` 留在 try 外：它壞掉時 handler 內也沒有
    任何可用的處置手段。災難 handler 的結構理由見 except 內註解。
    """
    planner = _planner()
    try:
        now = datetime.now().astimezone()
        # improving_113 W2：claude 真的跑過（state 為 resumed）才落帳，零喚醒＝痕跡不長；
        # 必須先於 resolve（relay_seq 仍是本窗自己的序號）；record_window 永不拋。
        if state.get("state") == "resumed":
            with contextlib.suppress(Exception):
                resume_cost.record_window(state, log=log)
        band = current_band(now)
        outcome = resolve(state, band, max_spawns=max_spawns(),
                          no_progress_limit=no_progress_limit())
        outcome, resume_at = _resume_after_reserve(state, band, now, outcome)
        next_st = outcome.pop("next_state")
        state.update(outcome)
        _record_outcome(state, next_st, band, now)  # sessionctl D7b：任何結局都落帳（含非 loud）
        if why := _no_rearm_reason(str(state.get("session_id") or "")):
            planner._schtasks_remove(str(state.get("task_name") or ""))
            state.update(state="disarmed", closed_reason=why, **planner._cleared_credentials())
            planner.write_relay(plan, state)
            planner.append_log(log, "relay_stopped_no_rearm", why=why)
            return resume_rc if resume_rc is not None else 1
        if next_st == STATE_RELAY_NEXT:
            # DEF-200-564：收窗時刻隨狀態塊落盤，下一窗 D5 閘以它為錨（前一棒自己的記錄不算別人）。
            state.update(planner._cleared_credentials(), relay_prev_end=now.isoformat())
            at = resume_at or now + timedelta(seconds=planner.RESET_SKEW_SECONDS)
            rc, moment = planner._register_and_record(plan, state, at, planner.RESUME_TICK)
            if rc == 0:
                planner.append_log(log, "relay_spawned", seq=state["relay_seq"], band=band,
                                   files_changed_prev=int(state.get("files_changed") or 0),
                                   credential=moment)
                return rc
            # SD-4：排程失敗＝喚醒鏈斷線，視同停止次態——不得留下含憑證的成功痕跡。
            planner.append_log(log, "relay_spawn_failed", seq=state["relay_seq"], band=band,
                               rc=rc, credential=moment)
            planner.escalation.alert(
                f"接力排程失敗（rc={rc}）：喚醒鏈斷線，拆 -Once 排程並重掛哨兵",
                state, loud=True, plan=plan)
            unregister_rc = _remove_unless_self(planner, state)
            rearm_rc = _rearm_after_stop(planner, args, state, plan, log)
            planner.append_log(log,
                               "relay_rearmed" if rearm_rc == 0 else "relay_rearm_failed",
                               rc=rearm_rc, unregister_rc=unregister_rc, next_state=next_st,
                               rearmed_inplace=unregister_rc is None)
            return rc  # 沿用排程 rc；rearm rc 不得覆蓋（docstring 既有契約）
        # DEF-200-516 順帶發現 7-B：不點名 `plan`——非 loud 的 `alert` 會 GC 點名的任務書，
        # 而本函式緊接著 `write_relay(plan)`，且重掛的哨兵要站在同一份任務書上（`arm` 拒絕
        # 註冊不存在的任務書）。這裡的非 loud `alert` 只收超齡殘骸，`gc_plans` 不再含本窗任務書。
        told = planner.escalation.alert(stop_reason(next_st, state), state,
                                        loud=next_st in _LOUD_STATES)
        planner.append_log(log, _STOP_EVENT[next_st], why=_STOP_WHY.get(next_st, ""),
                           band=band, harness_bg_kill=bool(state.get("harness_bg_kill")), **told)
        # FIX3(a)（原僅 loud 次態）：持久結局已在上方 `_record_outcome` 對每一窗落帳。
        state.update(planner._cleared_credentials())
        planner.write_relay(plan, state)
        unregister_rc = _remove_unless_self(planner, state)
        rearm_rc = _rearm_after_stop(planner, args, state, plan, log)
        planner.append_log(log, "relay_rearmed" if rearm_rc == 0 else "relay_rearm_failed",
                           rc=rearm_rc, unregister_rc=unregister_rc, next_state=next_st,
                           rearmed_inplace=unregister_rc is None)
        return resume_rc if resume_rc is not None else 1
    except Exception as exc:
        # SD-8 兜底：pythonw 行程 stderr=None，例外炸穿＝靜默消失。兩個 disposal
        # 呼叫裸放在最前——結構鎖 `test_the_settle_window_delegate_really_disposes`
        # 的支配演算法對 Try 給 handler 的 pre-seen 是空集，disposal 被窄 try 包住
        # 時它看不見（實測紅）；alert／落痕跡殿後、各自窄 try（alert 有 notify_rc=-2
        # 前科，二次例外不得讓回傳契約跑不到——disposal 已在其前跑完）。
        _remove_unless_self(planner, state)
        _rearm_after_stop(planner, args, state, plan, log)
        try:
            planner.escalation.alert(
                f"settle_window 崩潰（{exc!r}）：已拆 -Once 排程並重掛哨兵",
                state, loud=True, plan=plan)
        except Exception:
            pass  # 二次例外不得擋住落痕跡與回傳（見上方 WHY）
        try:
            planner.append_log(log, "relay_settle_crashed", error=repr(exc))
        except Exception:
            pass  # 同上：回傳契約優先
        return resume_rc if resume_rc is not None else 1
