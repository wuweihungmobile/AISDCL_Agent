"""哨兵生命週期 —— **武裝側**：session 累積到什麼程度才值得被判定為「該武裝一支哨兵」。

本檔是 `tools/lib/sentinel_lifecycle.py` 依內聚子功能拆出的一半（該檔 LOC 分級收斂：
guardrail_lib ≤400 行棘輪，見 `check_loc_budget.py` 的 `[ROOT-TOOLS-WARN]`）。下面是
武裝側完整的立案脈絡與門檻量測依據——**原文搬遷，未經改寫**；回收側（GC／
`schedule_backend` delegation／R83 複審 A-01）的設計討論仍留在 `sentinel_lifecycle.py`，
不在此複製第二份。`sentinel_lifecycle.py` 對本檔一律用 `import` 委派，公開函式的
簽章與行為完全不變。

WHY —— 立案（掌舵者當場截圖：工作排程器裡三支 `AutoSDD_Sentinel_*`，問「是正常的 JOB 嗎」）
---------------------------------------------------------------------------------------
`context_budget_guard.arm_sentinel()` 此前在 **SessionStart 無條件武裝**。那個形狀的代價
是量得到的（本輪開場實測，逐字稿目錄 `d--CursorProject-AISDCL-Agent`）：

  · 排程器裡 3 支哨兵，其中 **2 支屬於活了 5 秒與 12 秒的 session**；
  · `%TEMP%` 累積 30 份 `autosdd_resume_plan_*.md`、24 份 `autosdd_sentinel_boot_*.log`；
  · 那 24 份 boot log 對應 24 次武裝，而真正在做事的 session 只有個位數。

`tools/session_resume_planner.py` 的 `sentinel_task_name()` 上方早就把這件事寫成「R79 已知
設計問題（本輪不修）」，並列了三條候選處置。本檔是其中**第三條**的落地，且刻意不是前兩條：

  ✗「同一個 repo 只留一支」——會讓兩個真的在跑的 session 互相蓋掉對方的續航。
  ✗「對 headless `claude -p` 整個不武裝」——那條路把**續跑那一跑自己撞線**的續航能力
    一起關掉（原註記自己就寫了「是取捨不是純改善」）。
  ✓ **延後武裝**：不在 SessionStart 註冊，改在「這個 session 已經累積到值得續航的工作量」
    才註冊。它同時滿足兩邊——短命探針一支都不武裝，而**長跑的 headless 續跑仍然會**，
    因為判準問的是工作量，不是這個 session 是怎麼被啟動的。

🔴 為什麼判準不能長在 SessionStart 那一刻（這是設計的核心限制，不是實作偷懶）
-----------------------------------------------------------------------------
SessionStart 觸發時**逐字稿檔案往往還不存在**（`arm_sentinel` 的既有註解就是這樣寫的，
且 planner 的 `--arm-sentinel` 為此特別放行「檔案不存在也照樣武裝」）⇒ 那一刻手上沒有
任何可以量的東西。payload 的欄位也分不出來：本輪實測六支短命 session 的逐字稿與主
session **結構完全同形**（同樣 24 個 record key、第一筆同為 `queue-operation`、
`isSidechain` 全 0），差別只在**規模**。⇒ 唯一分得開的東西是「累積了多少」，而那要等。

判準與它的量測依據（🔴 這兩個門檻是量出來的，不是選出來的）
-------------------------------------------------------
本輪把該目錄下全部 **83 支**逐字稿逐支量了 `(assistant 回合數, 首尾時間跨度)`：

  · 掌舵者點名的六支短命 session：一律 **2 回合、跨度 ≤ 12 秒**（4/5/7/7/11/12s）。
  · 另有 13 支同族的探針／中止 session：4~15 回合。
  · 真正在做事的 session：**最少 38 回合 / 853 秒**，其餘一路到 1,046 回合。

⇒ 門檻取 `MIN_TURNS = 24`、`MIN_SPAN_SECONDS = 600`，**兩者皆須成立**（AND）。
  · 對六支元凶的邊際：回合數 12 倍、跨度 50 倍——不是踩線通過。
  · 那 13 支探針全數被回合數擋下（最大 15 < 24）。
  · 83 支裡被誤擋的真實 session 是 **1 支**（45 回合但只活了 504 秒）⇒ 誠實劃界：
    一個 8 分鐘就結束的 session 不會拿到續航。代價有界（它已經結束了），而反方向
    （為每一支 5 秒探針留一支每 15 分鐘醒來的排程）正是掌舵者當場回報的那個問題。
🔴 兩者取 AND 而不是 OR 是刻意的：OR 會讓「開著沒動 20 分鐘」與「3 分鐘內狂跑」各自
  單獨成立，而那兩種都不是「值得續航」的形狀。

成本：`maybe_arm()` 在**閂鎖已設**時只做一次 `Path.exists()`（武裝過的 session 走這條，
＝絕大多數呼叫）。未武裝時才掃一次逐字稿，而未武裝的 session 依定義都還很小
（元凶那六支是 18~20 KB）。

閂鎖為什麼是一個**檔案**而不是沿用 guard 的 tier 閂鎖
----------------------------------------------------
`context_budget_guard` 的 `remember_latch()` 只會**加鍵**、沒有刪鍵的路，而本主題需要
「SessionStart 時把它清掉」：`claude -r` 續接一個已下班（6 小時閒置自我解除）的 session
時，若閂鎖清不掉就再也不會重新武裝——那會把續航能力靜默弄丟。用獨立的 marker 檔可以
一行 `unlink`，而且它自己就是**可稽核痕跡**（裡面記了武裝當下量到的回合數與跨度，
回答「這一支為什麼會存在」）。
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

import endurance_env
from quota_limits import SYNTHETIC_MODEL

#: 值得續航的最小 assistant 回合數。取值依據見模組 docstring（實測分佈，非拍腦袋）。
MIN_TURNS = 24
#: 值得續航的最小存活跨度（秒）＝逐字稿首尾時間戳之差。
MIN_SPAN_SECONDS = 600.0

#: 武裝閂鎖的檔名前綴（放系統暫存，與其餘哨兵痕跡同一個家）。
ARM_MARKER_PREFIX = "autosdd_sentinel_armed_"

#: latched 分支「現查排程器」的節流間隔（秒）。DEF-200-269 F4：stamp 說已武裝、排程器現查
#: 卻沒有 ⇒ 互動 session 此前**不自癒**（`--pace` 紅字要有人跑；`_heal_armed_drift` 掛在已死
#: 的 tick 裡，而「job 消失型」漂移正是 tick 死掉的那一種）。列舉是一次外呼（`launchctl list`／
#: `Get-ScheduledTask`）⇒ 每 session 每 interval 最多一次；取哨兵巡邏同量級，不另立第二個
#: 週期常數的家（planner 的 `SENTINEL_INTERVAL_SECONDS` 是 CLI 側、本檔是 hook 鏈側，兩者
#: 刻意不互 import——成環）。
RELATCH_INTERVAL_SECONDS = 900.0


def session_evidence(transcript: Path, since: float | None = None) -> tuple[int, float]:
    """單趟掃逐字稿，回 `(assistant 回合數, 首尾跨度秒)`。掃不動一律回 `(0, 0.0)`。

    三個與 `guard.scan_transcript` 一致的紀律（同一份逐字稿、同一種壞行處置）：
      ① 以子字串預篩，絕大多數行不進 `json.loads`；
      ② 壞行跳過（逐字稿常有正在寫入的半截尾行），一行壞掉不得讓守衛崩潰；
      ③ `<synthetic>` 不算回合——那筆是 harness 在額度耗盡時寫進去的佔位，
         不是一次模型呼叫（`guard.scan_transcript` 對同一筆也是整筆退出）。
    DEF-200-532：`since`（epoch 秒）給定時，只計 `timestamp > since` 的記錄（回合數與首尾跨度
    皆然；時間戳缺席或解不出來＝無法證明在 `since` 之後 ⇒ 不計）。`None`＝與舊行為逐位元組相同。
    """
    turns = 0
    first = last = None
    try:
        with transcript.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"timestamp"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                stamp = _epoch_of(record.get("timestamp"))
                if since is not None and (stamp is None or stamp <= since):
                    continue
                if stamp is not None:
                    first = stamp if first is None or stamp < first else first
                    last = stamp if last is None or stamp > last else last
                if record.get("type") != "assistant":
                    continue
                message = record.get("message")
                if isinstance(message, dict) and message.get("model") != SYNTHETIC_MODEL:
                    turns += 1
    except OSError:
        return 0, 0.0
    span = (last - first) if (first is not None and last is not None) else 0.0
    return turns, max(0.0, span)


def _epoch_of(raw: object) -> float | None:
    """ISO 時間戳 → epoch 秒；認不出來回 `None`。

    🔴 只做**相減**（跨度），從不持久化：本 repo 有具名判準禁止持久化 naive 本地時間戳
    （跨 DST 相減實測差 3600 秒且完全靜默）。`Z` 手動換成 `+00:00` 是因為
    `datetime.fromisoformat` 在 3.11 之前不吃 `Z`，而本 repo 下限是 3.11——留著不花錢，
    去掉會讓這支在別人的舊直譯器上安靜地少算跨度。
    """
    if not isinstance(raw, str):
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def should_arm(turns: int, span_seconds: float, *, min_turns: int = MIN_TURNS,
               min_span: float = MIN_SPAN_SECONDS) -> bool:
    """純判準（紅綠由注入自證）：這個 session 累積到值得一支排程了嗎。"""
    return turns >= min_turns and span_seconds >= min_span


def superseding_session(project_dir: Path, own_sid: str, halt_marker: dict | None, *,
                        min_turns: int = MIN_TURNS,
                        min_span: float = MIN_SPAN_SECONDS) -> dict | None:
    """DEF-200-532：同專案是否有**別的** session 在 halt 標記之後累積了夠多活動（＝人已接手）。

    回 `{"sid", "turns", "span_seconds", "last_at"}`，否則 `None`。判準（全部成立才回非 `None`）：
      ① `halt_marker["at"]` 解得出來 ⇒ `since`（標記缺席／解不出 ⇒ `None`）；
      ② 只看 `project_dir` **直下**的 `*.jsonl`（`<sid>/subagents/` 是它的子代理、不是另一個
         session）、`stem != own_sid`、`st_mtime > since`（成本閘：沒動過的檔不開）；
      ③ 依 mtime 由新到舊逐支 `session_evidence(path, since=since)`，第一支過 `should_arm` 者即回；
      ④ 目錄不在／任何 `OSError` ⇒ `None`。
    🔴 量不到 ≠ 已接手：回非 `None` 的後果是拆哨兵＋清標記（不可逆），所以讀不動一律落回 `None`。
    門檻刻意沿用武裝門檻（24 回合且 600s）——同一把「這算不算一段真的工作」的尺：單次
    `claude -p "ok"` 這種 1 回合的無頭跑不會被當成接手。
    """
    since = _epoch_of(halt_marker.get("at")) if isinstance(halt_marker, dict) else None
    if since is None:
        return None
    return superseding_since(project_dir, own_sid, since, min_turns=min_turns, min_span=min_span)


def superseding_since(project_dir: Path, own_sid: str, since: float, *,
                      min_turns: int = MIN_TURNS,
                      min_span: float = MIN_SPAN_SECONDS) -> dict | None:
    """`superseding_session` 的掃描本體（sessionctl WP2 抽出 `since`，不留第二份掃描碼）：
    同專案是否有**別的** session 在 `since`（epoch 秒）之後累積了夠多活動。halt 版（`since`＝
    halt 標記的 `at`）與過期 session 版（`switch.superseded_by`，`since`＝本 session 最後對話
    記錄）共用它；判準與 fail 方向（讀不動一律 `None`）見 `superseding_session` 的 docstring。"""
    try:
        found = sorted(((p.stat().st_mtime, p) for p in project_dir.glob("*.jsonl")
                        if p.stem != own_sid), key=lambda row: row[0], reverse=True)
    except OSError:
        return None
    for mtime, path in found:
        if mtime <= since:
            break  # 由新到舊排序：後面的只會更舊
        turns, span = session_evidence(path, since=since)
        if should_arm(turns, span, min_turns=min_turns, min_span=min_span):
            return {"sid": path.stem, "turns": turns, "span_seconds": round(span, 1),
                    "last_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime))}
    return None


def clear_halt_marker(sid: str) -> bool:
    """DEF-200-532：哨兵判定「人已接手」後，把本 session 的 halt 標記清掉。回「有沒有真的刪到檔」。

    `sid` 空、檔不在、刪不掉一律回 `False`、不丟例外（同 `clear_arm_latch` 的紀律）。路徑唯一的家
    ＝`quota_gate.halt_marker_path`；lazy import 是為了不把整支 `quota_gate` 拖進每次 PostToolUse。
    """
    if not sid:
        return False
    import quota_gate  # noqa: PLC0415 — 見 docstring

    try:
        quota_gate.halt_marker_path(sid).unlink()
    except OSError:
        return False
    return True


def arm_marker_path(session_id: str, tmp_dir: str | None = None) -> Path:
    return Path(tmp_dir or tempfile.gettempdir()) / f"{ARM_MARKER_PREFIX}{session_id}.json"


def clear_arm_latch(session_id: str, tmp_dir: str | None = None) -> bool:
    """SessionStart 呼叫：把上一輪的武裝閂鎖清掉，讓 `claude -r` 續接時能重新評估。

    回「有沒有真的刪到檔」。刪不掉一律吞掉——閂鎖清不掉最多是少一次重新武裝，
    絕不可反過來變成 hook 的故障源（`.claude/settings.json` 記載過的 P0）。
    """
    try:
        arm_marker_path(session_id, tmp_dir).unlink()
    except OSError:
        return False
    return True


def _relatch_stamp(marker: Path) -> Path:
    """節流佔位檔（與 marker 同目錄；`claim_once` 的 O_EXCL 語意）。名字刻意**不帶** `.json`
    也不以 `ARM_MARKER_PREFIX` 開頭：GC 掃 `autosdd_sentinel_armed_<sid>.json` 那一格不會把
    它誤認成另一個 session 的 stamp。"""
    return marker.with_name(f"autosdd_sentinel_relatch_{marker.stem[len(ARM_MARKER_PREFIX):]}")


def _write_marker(marker: Path, session_id: str, transcript: Path, event: str, *,
                  tmp_dir: str | None = None, **fields: object) -> bool:
    record = json.dumps(
        {"session_id": session_id, "event": event,
         "armed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "transcript": str(transcript),
         **fields}, ensure_ascii=False)
    try:
        with marker.open("w", encoding="utf-8", newline="\n") as f:
            f.write(record)
    except OSError:
        return False
    # marker 只留最新一筆（relatch 會蓋掉首次武裝的 turns／span）⇒ 事件史另存追加式檔：呼叫端
    # 給了 `tmp_dir` 就跟 marker 同住（測試不污染真痕跡），否則住持久痕跡目錄。
    # 這是附加證據：寫不進去不得讓武裝本身失敗。史料見本輪證據檔〈九〉。
    try:
        base = Path(tmp_dir) if tmp_dir else endurance_env.trace_dir()
        with (base / f"autosdd_sentinel_events_{session_id}.jsonl").open(
                "a", encoding="utf-8", newline="\n") as f:
            f.write(record + "\n")
    except OSError:
        pass
    return True


def _relatch_if_vanished(marker: Path, transcript: Path, session_id: str, plan_path: str,
                         spawn, tmp_dir: str | None, list_jobs, interval: float) -> str:
    """DEF-200-269 F4：latched 分支節流現查排程器；stamp 說有、排程器說沒有 ⇒ 清閂＋重 spawn。

    三值紀律與 `sentinel_lifecycle.armed_but_missing` 同源：`jobs is None`（量不到）⇒ 維持
    `latched`，不得誤判成漂移（量不到 ≠ 沒有）。節流用 `quota_ledger.claim_once`（原子 TTL
    佔位；武裝當下即佔位——detached spawn 尚未把 job 註冊完成時立刻現查會得到假漂移）。
    重 spawn 成功 ⇒ marker 改記 `event=sentinel_relatched`（與首次武裝互異，事後可辨）。
    lazy import 兩支 sibling：`sentinel_lifecycle` 在模組層 import 本檔（成環）；
    `quota_ledger` 只有這條路才需要。
    """
    import quota_ledger  # noqa: PLC0415 — 見 docstring
    import sentinel_lifecycle  # noqa: PLC0415 — 見 docstring（成環）

    if not quota_ledger.claim_once(_relatch_stamp(marker), interval):
        return "latched"
    jobs = (sentinel_lifecycle.sentinel_task_names if list_jobs is None else list_jobs)()
    if not sentinel_lifecycle.armed_but_missing(sentinel_lifecycle.TASK_PREFIX + session_id, jobs):
        return "latched"
    clear_arm_latch(session_id, tmp_dir)
    if not spawn(str(transcript), plan_path):
        return "relatch-spawn-failed"
    return ("relatched" if _write_marker(marker, session_id, transcript, "sentinel_relatched",
                                         relatched_from="armed_but_missing", tmp_dir=tmp_dir)
            else "relatched-unlatched")


def _handed_over(session_id: str) -> bool:
    """與哨兵 tick 同一份判準（`sentinel_relay.handed_over`）；量不到 ⇒ False（照常武裝）。"""
    try:
        sys.path.append(str(Path(__file__).resolve().parents[1]))  # tools/：裸名會載到入口檔
        from lib.sessionctl import sentinel_relay  # noqa: PLC0415 — lazy（成環）

        return sentinel_relay.handed_over(session_id) is not None
    except Exception:  # noqa: BLE001
        return False


def maybe_arm(transcript: Path, session_id: str, *, plan_path: str, spawn,
              tmp_dir: str | None = None, min_turns: int = MIN_TURNS,
              min_span: float = MIN_SPAN_SECONDS, list_jobs=None,
              relatch_interval: float = RELATCH_INTERVAL_SECONDS) -> str:
    """PostToolUse 呼叫：夠格才武裝。回一個**理由字串**（供痕跡與測試斷言）。

    `spawn` 是注入點（production 傳 `guard.spawn_sentinel`）：單元測試因此驗得到整條
    決策，而不會在開發機上真的註冊一支排程——「驗證載具自己就是副作用來源」是本 repo
    判過的形態（`quota_escalation.gc_plans` 的 `root` 注入點同一條理由）。
    `list_jobs`／`relatch_interval`（DEF-200-269 F4）同為注入點：production 走
    `sentinel_lifecycle.sentinel_task_names`（載具現查）與 `RELATCH_INTERVAL_SECONDS`；
    hook 端呼叫點零改動（`.claude/hooks/context_budget_guard.py` 餘裕 0）。
    """
    if _handed_over(session_id):
        return "handed-over"  # 工作已交給接班視窗且其哨兵在 ⇒ 不（重）武裝（REQ-CTL-69）
    marker = arm_marker_path(session_id, tmp_dir)
    if marker.exists():
        return _relatch_if_vanished(marker, transcript, session_id, plan_path, spawn, tmp_dir,
                                    list_jobs, relatch_interval)
    turns, span = session_evidence(transcript)
    if not should_arm(turns, span, min_turns=min_turns, min_span=min_span):
        return f"below-threshold(turns={turns}/{min_turns},span={span:.0f}/{min_span:.0f}s)"
    if not spawn(str(transcript), plan_path):
        return "spawn-failed"
    import quota_ledger  # noqa: PLC0415 — 只為佔住第一個節流視窗（見 `_relatch_if_vanished`）

    quota_ledger.claim_once(_relatch_stamp(marker), relatch_interval)
    if not _write_marker(marker, session_id, transcript, "sentinel_armed",
                         turns=turns, span_seconds=round(span, 1), tmp_dir=tmp_dir):
        # 閂鎖寫不進去＝下一次工具呼叫會再武裝一次（`Force=$true`，冪等）。
        # 明說而不是靜默：兩者的痕跡必須分得開。
        return "armed-unlatched"
    return "armed"
