"""喚醒鏈 G1＋G2（權限姿態／交接可見性）的胖身體——argv 組裝＋A-PRE 預檢＋handback 判準面。

施工圖＝docs/04_planning/PRD_Amendment_R113_WakeChain_LastMile.md §3(a)（v2.1.13，
2026-08-31 落款）。立案＝2026-08-30 深夜實戰：哨兵四段全通、無頭續跑窗口卻被無人核准
權限牆擋住（Write 新檔全擋，含 scratchpad 任務書）⇒ 收不了尾。機械根因＝spawn argv
兩路（RESUME／FRESH）皆無 `--permission-mode`。

WHY 住這裡而不是 `tools/session_resume_planner.py`：planner 的 `guardrail_cli` LOC
餘裕動工當下只剩 1 行（現查 `python AutoClaude/tools/check_loc_budget.py --json`），
施工圖 §5 判例「胖身體一律下 lib、planner 只留最小接線」。

兩個消費端，同一份 argv 真相：
  · `choose_resume_route()`（planner）——RESUME／FRESH 兩路 argv 由本檔組裝，
    權限姿態旗標因此**結構上**不可能只補到其中一路；
  · `_run_resume()`（planner）——spawn 前呼叫 `preflight_problem()`（A-PRE 增格，
    出處＝PRD_Amendment_R112_WakeChain.md §2 P-3 的喚醒 preflight 節）。

旗標存在性非憑印象：`--permission-mode`（acceptEdits 為合法 choice）與 `--settings`
皆已以本機 `claude --help` 正面核對（複審二輪 SD 實查，施工圖 §3(a) 落點段）。

improving_113 W1（模型角色參數化）：喚醒窗口用哪個模型也由本檔組裝——主控模型旗標（`_posture_argv`
尾端）、子代理預設模型的子行程環境（`role_env`）、額度付費探針的 argv（`probe_argv`）。三者讀的
都是 `tools/lib/model_roles.py` 的同一份三角色；planner 只留接線（它的 LOC 餘裕近乎 0）。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path, PureWindowsPath

import endurance_env
import model_roles
import quota_pace  # §4.5.4：週窗長度的桶名文法（純函式、零 I/O）
import quota_policy  # 保險軸清單 `FALLBACK_KINDS`（零 I/O 判讀層）
import unattended_authz  # DEF-200-575：無人回合時間邊界（harness 背景等待上限／硬牆）的唯一家

_REPO_ROOT = Path(__file__).resolve().parents[2]

#: 無頭 spawn 專屬的權限姿態檔（三層白名單載體：L1 可寫／L2 可跑／L3 永遠禁止）。
#: 刻意**不動**主 `.claude/settings.json`——無頭姿態塞主檔會讓互動 session 一起變寬，
#: 方向錯（施工圖 §3(a) 鍵名草案前言）。僅由 spawn argv 以 `--settings <本檔>` 載入。
#: 🔴 2026-09-07 掌舵者裁決（SA＋SD 兩位獨立審查通過）：姿態檔**只有這一份**。
#: 此前 M-06 另有 `.claude/settings.unattended_first_window.json`（deny 多帶 `Task`／
#: `Agent`／`Workflow`）給「第一窗」用，配一支 `posture_settings_path(allow_followup=…)`
#: 選檔——連同 INV2／INV3 一併移除、檔案已刪。理由＝訂閱制風險模型下，主 agent 一旦確認
#: 喚醒即與互動 session 同等信任，不分窗次；額度風險由 `relay_machine.max_spawns()`
#: ＋牆鐘 timeout（`unattended_authz.RESUME_HARD_WALL_SECONDS`；DEF-200-575 起與 harness 背景等待
#: 上限同源，此前寫死 1 小時）＋INV4（無人回合一次沒進度就停）三層界住。
UNATTENDED_SETTINGS = _REPO_ROOT / ".claude" / "settings.unattended.json"


def handback_dir() -> Path:
    """持久交接目錄（施工圖 §3(b) L1 ②；姿態檔 additionalDirectories 指向它）。

    v2.1.13 G2 批 (b)：解析**委派** `endurance_env.handback_dir_status()`（單一定義不得
    雙軌）——逃生口 `AUTOSDD_HANDBACK_DIR`、唯讀／建不出來時退回系統暫存，壽命與逃生口
    紀律與 `~/.autosdd/traces` 同一份 SSOT（§3(b)1「共用」判決）。G1 原版在此自帶
    `Path.home()` 字面，那就是第二個家，本批結清。
    """
    return endurance_env.handback_dir_status()[0]


# ─────────────────── v2.1.13 G2 批 (b)（施工圖 §3(b) 判準 2／4）：handback 交接檔判準面
#: 內容四項的機器可驗 marker（§3(b)2）。planner 後檢與 SessionStart 偵測
#: （`tools/lib/sentinel_lifecycle.py::announce_handbacks`）共用這一份——判準只有一個家。
HANDBACK_MARKERS = ("## 做了什麼", "## 驗了什麼", "## 卡在哪", "## 下一步指令")

#: mtime 比對的寬容秒數。FAT/exFAT 的 mtime 粒度是 2 秒、spawn 時刻與檔案系統時鐘另有
#: 次秒級偏差；不帶寬容會把剛寫好的交接檔誤判成 stale——假警報會讓人把整條警告關掉
#: （本 repo 對「擋到讓人無法工作的守衛」有判例）。代價＝spawn 前 2 秒內寫的舊檔會被
#: 當成本窗產物，而真實續跑窗以分鐘計，方向可接受。
_MTIME_SLACK_SECONDS = 2.0


def handback_report(session_id: str) -> Path:
    """本次續跑窗口的交接檔路徑（§3(b)1：`<handback 目錄>/<sessionId>.md`）。"""
    return handback_dir() / f"{session_id}.md"


def heading_hit(line: str, marker: str) -> bool:
    """handback 標題比對的**唯一**規則：該行去掉行首空白後以 `marker` 開頭即算（允許帶後綴的標題）。

    `handback_verdict`（驗四節齊備）與 `relay_machine._section_text`（取節看未完項）共用；各自內嵌
    就會對同一份檔得出「四節齊備」與「沒有這節」兩個結論（DEF-200-516 順帶發現 7-A：真 handback
    的 `## 下一步指令（…）` 被 `resolve()` 誤判 DONE）。要求行首：子字串規則會讓前文某行只是「提到」
    標題字樣的那一行成為取節起點，讀到空節而有未完項卻判 DONE。誠實劃界：標題字樣之後不查邊界，
    共用前綴的另一個標題（如 `## 下一步指令集`）仍會命中；真 handback 2／2 零此形態，未擴大規則。
    """
    return line.lstrip().startswith(marker)


def handback_verdict(report: str, spawn_at: float) -> str:
    """planner 側後檢三值（§3(b)4）：`written`／`missing`／`stale`。

    `written`＝存在 ∧ mtime ≥ spawn 時刻（帶 `_MTIME_SLACK_SECONDS` 寬容）∧ 四 marker
    齊；不存在（或 stat／讀取炸掉——量不到往保守側收，同誠實劃界第 6 條方向）＝
    `missing`；其餘（舊檔冒充、或四節不齊）＝`stale`。
    """
    path = Path(report) if report else None
    if path is None or not path.is_file():
        return "missing"
    try:
        fresh = path.stat().st_mtime >= spawn_at - _MTIME_SLACK_SECONDS
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "missing"
    lines = text.splitlines()
    ok = fresh and all(any(heading_hit(ln, marker) for ln in lines) for marker in HANDBACK_MARKERS)
    return "written" if ok else "stale"


def handback_postcheck(route: dict, spawn_at: float, state: dict,
                       log, append_log, alert) -> str:
    """spawn 返回後的交接後檢（§3(b)4，**不依賴模型合作**）；回 verdict 供 `resumed` 記欄。

    非 `written` ⇒ resume log 落 `handback_missing` 事件＋`alert(..., loud=True)`——G2
    原事故形態＝交接只活在逐字稿與一則推播裡，人回來的終端零回饋（被消耗 9% 且不知情）。
    `append_log`／`alert` 由呼叫端注入：痕跡格式與叫人載體的家分別在 planner 與
    `quota_escalation`，本檔不抄第二份。
    """
    path = str(route.get("handback") or "")
    verdict = handback_verdict(path, spawn_at)
    if verdict != "written":
        append_log(log, "handback_missing", verdict=verdict, handback_path=path,
                   **alert(f"無頭續跑收窗但 handback 交接檔 {verdict}（{path}）——收窗前"
                           "必寫 handback 是 prompt 收尾義務（v2.1.13 G2），本窗交接不可見",
                           state, loud=True))
    return verdict


def _roles() -> model_roles.ModelRoles:
    """喚醒窗口的三角色（improving_113 W1）：讀行程環境——`.env` 的值已由 planner `main()` 的
    `apply_env_defaults` 填進來。壞值在這裡只退該鍵預設（無人窗口沒人看 stderr）；出聲在
    `--pace`／SessionStart 簡報，那兩處有人在場。"""
    return model_roles.load_model_roles(os.environ)[0]


def effort_argv(env=None, repo: Path | None = None) -> list[str]:
    """開主控視窗的 `--effort` 旗標：值自讀參數檔層（`repo` 的 env.shared → .env）、`env` 覆寫。
    自讀而不靠行程 env：換手、park、巡邏器、CI 修復這幾條路不一定跑過 `apply_env_defaults`。"""
    import quota_env_layers  # noqa: PLC0415 — lazy：同 weekly_why，不擴大 hook 鏈 import 面

    merged = {**quota_env_layers.merged_file_env(repo or _REPO_ROOT),
              **(os.environ if env is None else env)}
    return model_roles.effort_argv(model_roles.load_model_roles(merged)[0])


def role_env() -> dict[str, str]:
    """併進喚醒窗口子行程環境的鍵（子代理預設模型）；由 `spawn_env()` 併入，planner 不直接取用。"""
    return model_roles.child_env(_roles())


def spawn_env() -> dict[str, str]:
    """併進喚醒窗口子行程環境的**全部**鍵——planner `_run_resume` 的唯一接線點。

    `role_env()`（子代理預設模型）＋ harness 背景等待上限（DEF-200-575）：值＝
    `unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS` 換算毫秒。沒有這個鍵時 `claude -p` 在主
    agent 收尾回合 10 分鐘後把還在跑的子代理全部停掉（真機 stderr 逐字見該常數上方），無人窗口
    派出的任何長棒都活不過它。
    """
    return {**role_env(), unattended_authz.HARNESS_BG_WAIT_ENV:
            str(unattended_authz.RESUME_BG_WAIT_CEILING_SECONDS * 1000)}


def harness_bg_kill(stderr: str | None) -> bool:
    """spawn 返回後判「harness 因背景等待上限把扇出停掉」（stderr 逐字標記；缺席＝False）。"""
    return unattended_authz.HARNESS_BG_KILL_MARK in (stderr or "")


def weekly_forces_fresh(axes, converge_pct: float) -> str | None:
    """PRD §4.5.4「週軸已高 ⇒ 一律 FRESH」：任一週窗軸 `pct ≥ converge_pct` ⇒ 理由字串，否則 None。

    週軸＝窗長 ≥ 一週；窗長由 `quota_pace.windows()` 的桶名文法（含同 reset 鄰軸繼承）解，
    不寫桶名清單（同 `quota_policy` 檔頭紀律）；保險軸（`FALLBACK_KINDS`）不算——保險池不得一票
    否決主力。門檻是呼叫端傳入的載入後 `Policy.converge_pct`，本函式不持數字。量不到（`axes`
    空）⇒ `None`＝維持 RESUME：沒量到不等於「已高」。
    """
    axes, week = tuple(axes), quota_pace.window_minutes("weekly")
    wins = quota_pace.windows(tuple((a.kind, a.resets_at) for a in axes))
    hit = [a for a, win in zip(axes, wins) if win is not None and win >= week
           and a.pct >= converge_pct and a.kind not in quota_policy.FALLBACK_KINDS]
    if not hit:
        return None
    return (f"週軸 {'、'.join(f'{a.kind}={a.pct:g}%' for a in hit)} 已達 converge 帶"
            f"（≥{converge_pct:g}%）⇒ 省額度優先，不續接長對話")


def weekly_why() -> str:
    """§4.5.4 的取數接線：讀額度快取（零 token、不打網路）＋載入後政策值；`""`＝不強制 FRESH。"""
    import quota_gate  # noqa: PLC0415 — lazy：本檔被 hook 鏈 lazy import，模組層拖 quota_gate 會擴大 import 面

    policy = quota_gate.quota_policy.load_policy(quota_gate.policy_env())[0]
    state = quota_gate.read_quota(datetime.now().astimezone())
    return weekly_forces_fresh(state.axes, policy.converge_pct) or ""


def fresh_why(session_id: str, size: int | None, limit: int, weekly: str = "") -> str:
    """降級開全新 session 的原因（RESUME 條件不成立才會被問）：逐字稿三態優先，其後才是週軸理由。"""
    return ("session id 缺席" if not session_id else "逐字稿缺檔" if size is None else
            "逐字稿為空" if size == 0 else f"逐字稿 {size:,}B 超上限 {limit:,}B" if size > limit
            else weekly)


#: PRD R-4.5.10-1：付費探針單次牆鐘上限（秒）。次數上限 3 由結構保證：每次醒來只探測一次。
PROBE_WALL_SECONDS = 90


def probe_argv(claude: str, model: str | None = None) -> list[str]:
    """額度付費探針的 argv（搬自 planner）；`model` 缺席＝降級角色（`AUTOSDD_MODEL_DOWNGRADE`）。
    刻意不帶 `--effort`：只問通不通，拉高 effort 只燒額度。"""
    return [claude, "-p", "ok", "--model", model or _roles().downgrade, "--output-format", "json"]


def _posture_argv() -> list[str]:
    # 🔴 順序約束：這一段必須排在 prompt 之後、`--add-dir` 之**前**——
    # `--add-dir <directories...>` 是變長參數，其後只准剩目錄值（姊妹鎖
    # test_the_variadic_add_dir_does_not_swallow_the_prompt 釘住整條 argv 的尾端形狀）。
    # 2026-09-07：不再選檔（見 `UNATTENDED_SETTINGS` 上方裁決），兩路同一份姿態檔 ⇒
    # A-PRE 預檢（`preflight_problem()` 預設值）與 argv 實際指到的檔結構上必然同一份。
    # improving_113 W1：主控模型旗標接在姿態檔之後（仍在 `--add-dir` 之前）；空＝不帶旗標。
    return ["--permission-mode", "acceptEdits", *effort_argv(),
            "--settings", str(UNATTENDED_SETTINGS), *model_roles.model_argv(_roles())]


# v2.1.13 C5：settings 檔 `additionalDirectories` 的 `~` 展開 [需核對]（施工圖 §3(a)
# 草案註記②）——harness 是否展開 `~/.autosdd/handback` 這個字面無取證，且 handback
# 目錄的**實際**解析是動態的（`endurance_env.handback_dir_status()`：`AUTOSDD_HANDBACK_DIR`
# 逃生口覆寫／唯讀時退回系統暫存），靜態字面與動態現解可能分歧。修法（SD 複審建議）：
# spawn argv 組裝處**每次現解** `handback_dir()`，讓 L1② 不依賴 `~` 展開這個未經核對的
# harness 行為；settings 檔本身保留原樣字面（repo 檔不可寫死機器絕對路徑）。
# `--add-dir` 是變長參數，目錄值放同一個旗標之後（而不是開第二個 `--add-dir`）——
# 尾端仍是「一個旗標＋其後全部剩餘值」的形狀，姊妹鎖只需認得值的**個數**（現為 3）。
def _add_dir_argv(task_dir: Path) -> list[str]:
    # sessionctl 第二段：第三個值＝交接包目錄（FRESH 的新 session 要讀 `<sid>_<時戳>.md`）。
    return ["--add-dir", str(task_dir), str(handback_dir()), str(endurance_env.handoff_dir())]


def resume_argv(claude: str, session_id: str, prompt: str, add_dir: Path) -> list[str]:
    """SESSION_RESUME 的完整 argv（prompt 在變長旗標之前；尾端＝--add-dir＋任務書目錄
    ＋現解後的 handback 目錄，v2.1.13 C5）。

    🔴 2026-09-07 掌舵者裁決：**無人續跑一旦確認 spawn 成功即與互動 session 同等信任，
    不分窗次**。prompt 逐字就是呼叫端給的那一句，本檔不再往裡面加任何東西——
    此前的 `allow_followup` 參數（INV2／INV3 的 gate）與它控制的
    `workflow_resume_hint()` 注入已整支移除。

    移除注入而不是「恆注入」的理由（史料兩層）：DEF-200-270 ③ 原本**無條件**把
    `Workflow(resumeFromRunId)` 塞成第一句話 ⇒ 事故當日 headless 窗口一起手就重跑一個
    34-agent Workflow，撞無人核准權限牆前先燒掉一輪 token；2026-09-05 改成 gated；
    2026-09-07 連 gate 一起拆時，掌舵者裁決注入本身也移除——要不要用 Task／Agent／
    Workflow 交給醒來的主 agent 自己讀任務書／handback 判斷（與一般互動 session 同），
    系統不用提示句驅使特定工具呼叫。fanout 清單（`quota_escalation.fanout_path()`）仍
    照寫，那是磁碟上可讀的事實，不是 prompt 注入。
    """
    return [claude, "-p", "-r", session_id, prompt,
            *_posture_argv(), *_add_dir_argv(add_dir)]


def fresh_argv(claude: str, prompt: str, add_dir: Path) -> list[str]:
    """FRESH_SESSION_WITH_STATE 的完整 argv（不帶 `-r`，其餘形狀與 RESUME 路對稱）。

    2026-09-07 起兩路的權限姿態逐字相同（同一份 `UNATTENDED_SETTINGS`）；FRESH 路與
    RESUME 路的唯一差別仍只是 `-r <session_id>`——FRESH 是降級開的全新 session，
    runId 對它結構上無效（見 `quota_escalation` 檔頭劃界 ③）。
    """
    return [claude, "-p", prompt, *_posture_argv(), *_add_dir_argv(add_dir)]


def preflight_problem(settings: Path | None = None) -> str | None:
    """A-PRE 權限姿態預檢：回 `None`＝通過；回字串＝拒 spawn 理由（呼叫端 fail-loud）。

    判準照施工圖，只有兩條：姿態檔**存在** ∧ **JSON 可解析**。缺席／壞檔時 spawn
    出去的無頭窗口會退回無人核准權限牆（G1 原事故形態），寧可不 spawn、留任務書給人
    ——呼叫端須落 `resume_authz_preflight_failed` 痕跡＋rc≠0＋stderr 出聲。

    通過時順帶 `mkdir` handback 目錄（施工圖批 (b) L1 ② 的前置；姿態檔
    additionalDirectories 指向它）。mkdir 失敗同樣回拒 spawn 理由——這是實作面的
    保守裁量（施工圖未明列此格）：目錄建不出來＝L1 ② 斷、交接檔無處落，方向與
    誠實劃界第 6 條「量不到 ≠ 可以，保守向收斂」同向。
    """
    path = UNATTENDED_SETTINGS if settings is None else settings
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return (f"unattended settings 檔缺席：{path}"
                "（G1 權限姿態載體不在，spawn 出去的無頭窗口收不了尾）")
    except (OSError, ValueError) as exc:
        return f"unattended settings 檔壞掉（讀取／JSON 解析失敗）：{path}——{exc}"
    try:
        handback_dir().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return (f"handback 目錄建不出來：{handback_dir()}——{exc}"
                "（additionalDirectories 指向它，缺席＝交接檔無處落）")
    return None


# ─────────────── DEF-200-270：中斷的 Workflow 要跟著續跑（任務書／prompt 攜帶 resume 資訊）
# 資料來源皆磁碟可讀、零 token（佈局是**觀察到的**，故逐層 fail-soft）：
#   · `<sid>/workflows/scripts/<workflowName>-<runId>.js`＝scriptPath（啟動時就落地）；
#   · `<sid>/subagents/workflows/<runId>/journal.jsonl`＝進度：`{"type": started|result|failed,
#     "key": …}`，同一 key 會重複出現（本案 85/45/40 行）⇒ 以 key 去重；
#     **`started ∖ result ≠ ∅` ⇒ 未完成**。
# 🔴 `<sid>/workflows/wf_<runId>.json` 的 `status` **不可**當完成判準：本案該檔
# `status="completed"` 而 40 個 agent 失敗（它記的是 run 收尾了沒，不是每個 agent 成了沒）。
# 住本檔而不是 `quota_escalation`：那一支 377/400（現查 check_loc_budget），且這兩支判準
# 原是本檔「續跑 prompt 帶什麼」那條路的取數層。🔴 2026-09-07 訂正：prompt 注入已整支移除
# （見下方 `workflow_resume_hint` 移除註記）⇒ 唯一消費端只剩 `quota_escalation.
# snapshot_fanout()`（它對本檔走函式內 lazy import；本檔對它已無任何 import），依賴單向。
_JOURNAL_TYPES = ("started", "result", "failed")


def journal_counts(run_dir: Path) -> dict:
    """`<run>/journal.jsonl` 以 key 去重後的 `{started, result, failed, unfinished}`；讀不動＝全 0
    （量不到 ⇒ `unfinished=0` ⇒ 不會被判成 resume_ready——保守向：不憑空叫人重跑）。"""
    seen: dict[str, set] = {kind: set() for kind in _JOURNAL_TYPES}
    try:
        with (run_dir / "journal.jsonl").open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("type") in seen and record.get("key"):
                    seen[record["type"]].add(str(record["key"]))
    except OSError:
        pass
    counts = {kind: len(keys) for kind, keys in seen.items()}
    counts["unfinished"] = len(seen["started"] - seen["result"])
    return counts


def workflow_resume_facts(run_dir: Path, script_path: str) -> dict:
    """單一 run 的續跑事實：`script_path`／`journal`／`resume_ready`／`resume_call`。

    `resume_ready`＝有 scriptPath ∧ journal 有未完成 key。`resume_call` 是可直接貼進 prompt
    的 Workflow 呼叫字面（cache 回放已完成者、只重跑失敗者）；不 ready 時為空字串。
    🔴 前提待實測：`claude -p -r <sid>` 無頭窗口內 `resumeFromRunId` 是否真的命中 cache
    （本包禁 spawn claude；Workflow 文件只說「same script + same args ⇒ cache hit」）。

    🔴 F3-FIX2（複審必修，真 Windows bug）：`script_path` 在 Windows 上是 `str(WindowsPath)`
    ＝反斜線（例 `C:\\Users\\x\\wf_r-1.js`）。直接嵌進 JS 字串 `scriptPath: "..."` 後，`\\U`／
    `\\n` 會被當成 JS 字串跳脫 ⇒ 路徑 mangle ⇒ `resumeFromRunId` 的 scriptPath 精確比對
    cache-miss ⇒ 重跑整個 Workflow（正是要防的燒 token）。故嵌入前一律正規化成正斜線
    （正斜線在 JS 字串內無跳脫問題）。
    🔴 誠實劃界（一）用 `PureWindowsPath(...).as_posix()` 而非 `Path(...).as_posix()`：後者在
    **POSIX 直譯器**（本機 mac／CI）上不把反斜線當分隔符 ⇒ `as_posix()` 與 `str()` 對反斜線
    輸入**逐字相同**（已實測），釘死用的測試因此對此 bug 結構性失明（＝複審抓到的假綠）。
    `PureWindowsPath` 兩種分隔符都認、跨平台皆把反斜線收斂成正斜線，正斜線輸入原樣通過。
    邊界：POSIX 檔名裡合法的字面反斜線會被一起轉成正斜線——harness 產的 wf 腳本名不含它，可忽略。
    🔴 誠實劃界（二）Workflow cache 在 Windows 上究竟以哪種分隔符做 scriptPath 精確比對
    **待實測**（本包禁 spawn claude）；正斜線是 JS 字串內唯一無跳脫風險的形態，故取之。
    """
    journal = journal_counts(run_dir)
    ready = bool(script_path) and journal["unfinished"] > 0
    js_path = PureWindowsPath(script_path).as_posix() if ready else ""
    return {"script_path": script_path, "journal": journal, "resume_ready": ready,
            "resume_call": (f'Workflow({{scriptPath: "{js_path}", '
                            f'resumeFromRunId: "{run_dir.name}"}})') if ready else ""}


# 🔴 2026-09-07 掌舵者裁決：此處原有 `workflow_resume_hint(session_id)`——把 fanout 清單
# 裡 `resume_ready` 的 run 組成一句「**第一句話**就呼叫它們」附加到續跑 prompt 尾端。整支
# 移除（不是改成恆注入、也不是保留條件注入）：系統不該用提示句驅使醒來的主 agent 做特定
# 工具呼叫，那正是 DEF-200-270 ③ 燒掉一輪 token 的機制。判準面（`journal_counts`／
# `workflow_resume_facts`）保留——它們的消費端是 `quota_escalation.snapshot_fanout()`
# 寫出的磁碟清單，主 agent 要續跑 Workflow 時自己去讀那份清單即可。
# 附帶結論：本檔對 `quota_escalation` 的**函式內 lazy import 因此全數消失**（上方區塊註解
# 原寫「本檔對它亦然」已據實訂正）；單向依賴（`quota_escalation` → 本檔，走它那側的 lazy
# import）仍不成環。
