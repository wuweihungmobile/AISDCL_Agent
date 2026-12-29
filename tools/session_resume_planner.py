#!/usr/bin/env python3
"""把根 CLAUDE.md 的〈Token 將耗盡時的「無害暫停 → reset 後重啟」SOP〉變成可執行的東西。"""
# 用法、立案 WHY 與各項限制全部在下方的 `#` 註解區——**內容一字未刪，只是換了住處**：
# `count_loc` 計 docstring 行、不計註解行，說明文字寫成註解是 repo 既定作法
# （`AutoClaude/tools/check_loc_budget.py` 的 TIER-WARN 指引逐字如此），而本檔的
# `guardrail_cli` 餘裕曾只剩 1 行（R79 四方複審實測）。門檻一格都沒有調高。
# 🔴 R79 續航補洞包**再壓一次**（同一個手法、同樣一字未刪）：本輪新增預防性哨兵，
# 而本檔餘裕只剩 31 行。下面十幾支函式的長 WHY 一律由 docstring 搬成緊鄰其上的 `#`
# 註解區，每支只留一行摘要 docstring。**沒有調高任何門檻，也沒有刪任何一句理由。**
# WHY
# ---
# 那一節寫得很完整——三段式水位、「可重啟點」四條件、任務書必含四項、重啟指令、
# 反「事後諸葛」取證規則——但它**全部是散文**，零機械物。而它自己記載的立案事故正是
# 「散文擋不住」的實例：R59 撞 Token 99% 時用 `CronCreate` 排了 45 分鐘後續跑並向使用者
# 宣稱「會自動繼續」，時間到完全沒觸發（`CronList` 對它的標記就是 `[session-only]`），
# 整段工作停擺而使用者以為在推進。
#
# 本檔提供那一節要求、但目前只能靠人記得的事：
#   · `--check`：把「現在幾 %」變成一個可以現查的數字（水位判定與
#     `.claude/hooks/context_budget_guard.py` **共用同一份實作**，見下方 import 的 WHY）；
#   · `--check-autocompact`：harness 自己那一半的姿態現查（**autocompact 被關掉時 rc=1**）；
#   · 產出「可重啟點任務書」骨架，四項欄位齊備、無法自動得知的部分留 `TODO:` 佔位；
#   · `--print-schtasks-command`：**只印不執行**的離線排程指令 ＋ 它的取證指令；
#   · `--register-schtasks` ／ `--verify-schtasks` ／ `--remove-schtasks`：真的註冊／
#     取證／移除（R79 新增，理由見下一段）。
#
# 🔴 「只印不執行」限制已於 R79 以雙實測解除：subprocess 路（`claude -p`）rc=0 無死結；
# wexpect pty 路在巢狀 session 內仍掛住（DEF-101-913）。取證規則一字未放寬（拿不到
# `NextRunTime` 即非零 rc）。立案原文與兩組量測逐字已於 R95 一字未刪搬進
# docs/06_quality/CrossPlatform_R95_Resume_Strategy_Evidence.md §L-1。
#
# 🔴 任務書裡的「已驗證什麼」一律是 `TODO:`，本檔不代填
# ------------------------------------------------------
# 它沒有辦法知道你驗過什麼。自動填一句「已通過」就是憑空製造一則沒有 tool_result 支撐的
# 宣稱——那正是本 repo 反覆記載的頭號缺陷形態。骨架的價值在於「欄位在那裡、空著很刺眼」，
# 不在於幫人省下寫字。
#
# 用法
# ----
#     python tools/session_resume_planner.py --check              # 只印水位，不寫檔
#     python tools/session_resume_planner.py                      # 產任務書骨架
#     python tools/session_resume_planner.py --out <path>
#     python tools/session_resume_planner.py --session-id <id>
#     python tools/session_resume_planner.py --transcript <a.jsonl>
#     python tools/session_resume_planner.py --print-schtasks-command
#
# 測試：tools/tests/test_context_budget_guard.py（與被它共用的 hook 同一支鎖）
#
# 🔴 職責目前是兩件事（水位量測＋任務書 vs 續航編排），本輪只做壓縮不做拆分。
# 拆法與連動點已具名寫在 docs/04_planning/R79_HANDOFF.md §4.3，別在這裡再寫第二份。
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
# 🔴 R83／W2-A：`tools/lib` 顯式進 sys.path，而**不是**靠 `context_budget_guard` 在它的
# 模組層順手插的那一行。理由是模組身分（同本檔下面那段 Q2-01 的 WHY）：hook 那一側一律
# 以裸名 import `tools/lib/*`，本檔若改走 `from lib import schedule_backend`，同一份原始碼
# 在同一個行程裡會有兩個模組物件 ⇒ 測試 monkeypatch 其中一個不會影響另一個＝假綠。
# 顯式而不是靠別人的副作用：那個副作用只要有人重排 import 順序就會消失，而消失是靜默的。
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))
sys.path.insert(0, str(_REPO_ROOT / ".claude" / "hooks"))

# 🔴 依賴方向刻意是「tools → .claude/hooks」而不是反過來（本 repo 對「同一份知識住
# 兩個家」有反覆的判例，其中一次就長在專門防它的那一節自己身上）：「怎麼算水位／怎麼判
# window」的唯一實作住在 hook 裡，本檔是它的消費者。
# 🔴 R82（Q2-01）訂正本段的**理由**（方向不變，理由已為假故不逐字複述舊說法）：舊理由
# 掛在「那支 hook 不能 import 任何東西」上，而 R81 起 hook 自己就先 `sys.path.insert`
# 再 import 了 `tools/lib` 的三支模組——也就是說整條依賴方向的唯一論證，在它自己那一檔
# 裡有現成的反證。現行理由是**模組身分**：`tools/lib/*` 一律以裸名 import（hook 那一側
# 只有這條路走得通），本檔若改寫成 `from lib import quota_limits`，同一份原始碼在同一個
# 行程裡會有兩個模組物件，於是測試 monkeypatch 其中一個不會影響另一個＝假綠。
# 這條不變式由 `tools/tests/test_context_budget_guard.py::ModuleIdentityIsSingleTest` 守。
# 同理 `project_transcript_dir`（逐字稿目錄的 slug 推導）已有唯一實作在
# `tools/probe/audit_session.py`，本檔取用而不抄一份。
# （下面兩段被 ruff 的 isort 判為不同 section：`.claude/hooks` 不在其 src 內 ⇒ 視為
#   第三方；`tools/` 內的則是 first-party。分段是它要的形狀，不是隨手排的。）
import context_budget_guard as guard  # noqa: E402  # 水位判定唯一實作（見上方 WHY）
import endurance_env  # noqa: E402  # ⓿（ADR-XPLAT-014 §7.0）：autocompact 姿態的家（tools/lib）
import harness_feed  # noqa: E402  # D32b-2：狀態列 feed 合併／`--check` 旁註（tools/lib）
import quota_boot_check  # noqa: E402  # R102／R16：啟動自檢（H6／H7），見該檔檔頭 WHY  round-label-ok
import quota_escalation as escalation  # noqa: E402  # R81：叫人＋扇出清單（R84／ARCH-10：改裸名）
import quota_gate  # noqa: E402  # R84／SA-02：`--pace` 的內容產生者（額度判讀唯一入口）
import quota_limits  # noqa: E402  # DEF-200-266：探針三層判讀 `classify_probe_output`（裸名，同 hook；勿改 `from lib import`）
import quota_reconcile  # noqa: E402  # R100：`--reconcile` 的判準（輸入面出處守衛）
import relay_machine  # noqa: E402  # v2.1.13 G3+G4：接力狀態機＋哨兵自癒的家（tools/lib）
import resume_cost  # noqa: E402  # sessionctl D7c：_run_resume 前後五小時軸讀數（只讀快取）
import resume_route  # noqa: E402  # v2.1.13 G1：喚醒 argv 權限姿態＋A-PRE 預檢的家（tools/lib）
import sched_acl  # noqa: E402  # DEF-200-681：登記後補本人 FA（S4U 登記的工作擁有者是 BA）
import sched_isolation  # noqa: E402  # RealVerify 副作用隔離（DES S2）：登記首判／job 環境搬運／到點首判的接點
import schedule_backend  # noqa: E402  # R83：平台差異（schtasks／launchd）唯一收斂點
import sentinel_lifecycle  # noqa: E402  # R95 修3：哨兵活性欄（armed stamp vs 現查）
import session_brief  # noqa: E402  # DEF-200-231：觸發時刻解析＋--check 末行 FSM（lib）
import transcript_activity  # noqa: E402  # DEF-200-560／562：session 存活＝對話記錄（非 mtime）＋harness 寬限提示
import unattended_authz  # noqa: E402  # DEF-200-575：無人回合時間邊界（牆鐘／harness 背景等待上限）的家（tools/lib）

import _stdio_utf8  # noqa: E402,F401  # Windows 非 UTF-8 終端印中文／emoji 防崩潰
from lib.sessionctl import (  # noqa: E402,F401  # 選路/模型/park/QW/判決（modelmix／quotawall_cli 經 ruling_io.pace_block 的 deps 取用）
    modelmix,
    no_main_window,  # noqa: E402  # NMA R2／R3／R6
    parkearly,
    quotawall_cli,
    ruling_io,
    sentinel_early,
    sentinel_relay,
    switch,
)
from lib.sessionctl import park as sessionctl_park  # noqa: E402  # park 標記讓路（ADR §2.17 D7）
from lib.sessionctl import park_takeover as sessionctl_takeover  # noqa: E402  # QW §7.6
from probe.audit_session import project_transcript_dir  # noqa: E402

#: 任務書預設落點＝系統暫存。刻意不落在 repo 內：`tools/tests/test_platform_neutral_paths.py`
#: 有一道「repo 內不得有可寫暫存目錄」的判準，而任務書天生是 untracked 的機器本地產物。
PLAN_PREFIX = guard.PLAN_PREFIX

#: `--print-schtasks-command` 的四項補跑保護。**建構 cmdlet 的參數名與 Settings 物件的
#: 屬性名不同且極性相反**（DEF-101-249，真機實測）：物件屬性叫 DisallowStartIfOnBatteries／
#: StopIfGoingOnBatteries，而 New-ScheduledTaskSettingsSet 的參數叫 -AllowStartIfOnBatteries／
#: -DontStopIfGoingOnBatteries。抄錯只在真機非 -WhatIf 呼叫時才會拋 NamedParameterNotFound，
#: 語法解析與 CI 一律看不到 ⇒ 這裡逐字沿用 tools/install_windows_nightly.ps1 的既有寫法。
_SCHTASKS_SETTINGS = ("New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun "
                      "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries")

#: 🔴 R79 續修：與 `tools/install_windows_nightly.ps1` 的兩支既有工作對齊（該檔 R69
#: S-5 段）。S4U＝以該使用者身分跑但**不需登入、不存密碼**，工作落在 session 0 ⇒
#: 不會有視窗跳到使用者臉上。**但註冊 S4U 需要提權**（該檔已載明，本輪非提權真機
#: 複測：`Register-ScheduledTask ... -LogonType S4U` → 「存取被拒」，工作根本沒建），
#: 而哨兵的主要武裝路徑是 SessionStart hook＝一律非提權 ⇒ 只掛 S4U 會讓武裝整條斷掉。
#: 故採「S4U 優先、失敗回退預設 Principal」，**不彈視窗這件事改由載具保證**（見
#: `_no_console_python`）：兩層各自獨立成立，任一層在時都不彈。
_SCHTASKS_PRINCIPAL = ("New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" "
                       "-LogonType S4U -RunLevel Limited")


# 優先序：`--transcript` 顯式路徑 → `--session-id` 對應的 `<id>.jsonl` → 環境變數
# `CLAUDE_CODE_SESSION_ID`（DEF-200-431：多視窗時「最後修改」會是別人的）→ 專案目錄下
# **最後修改**的那一支（根 CLAUDE.md 對「當前 session」的既有判準，現為最後一階退用）。
# 判準本體住 `harness_feed.pick_transcript()`；這裡只多回一個「來源」標籤給呼叫端印出來。
def resolve_transcript_source(session_id: str | None = None, transcript: str | None = None,
                              repo_root: Path | None = None) -> tuple[Path | None, str]:
    """`(逐字稿或 None, 來源標籤)`；`None`＝找不到（呼叫端負責 fail-loud）。"""
    if transcript:
        candidate = Path(transcript)
        return (candidate if candidate.is_file() else None), harness_feed.SOURCE_TRANSCRIPT
    base = project_transcript_dir(repo_root or _REPO_ROOT)
    # DEF-200-471：本 slug 目錄可以不存在（只從子目錄啟動過）——跨 slug 的 sid 搜尋只需要上層
    # projects 目錄在；兩者皆無才是真的找不到。
    if not (base.is_dir() or base.parent.is_dir()):
        return None, ""
    return harness_feed.pick_transcript(base, session_id, os.environ)


def resolve_transcript(session_id: str | None = None, transcript: str | None = None,
                       repo_root: Path | None = None) -> Path | None:
    """定位本 session 的逐字稿；`None`＝找不到（呼叫端負責 fail-loud）。"""
    return resolve_transcript_source(session_id, transcript, repo_root)[0]


# 🔴 R79：window 的證據來源改由 `guard.window_evidence()` 一次收齊。本檔自己不重寫
# 一份判準——`measure()` 已抽到 `tools/lib/harness_feed.py`（D32b-2）：刻意不把
# `session_id` 轉給 `window_evidence()` 本身，那會連帶餵給 `known_model_windows_
# path()` 的 per-session 快取路徑（D27 為熱路徑 hook 設計的優化），在 `--check`
# 這種一次性呼叫上會寫一個從沒人要的快取檔，破壞既有的『`--check` 不寫檔』契約
# （`PlannerCliTest.test_check_prints_usage_and_writes_nothing`）。
def measure(transcript: Path) -> dict:
    """水位量測（純資料）。轉呼叫 `harness_feed.measure()`，`guard` 由此處注入。"""
    return harness_feed.measure(transcript, guard)


# 🔴 ⓿（ADR-XPLAT-014 §7.0-a/§7.0-b）：autocompact 姿態的三常數與三支函式
# （`autocompact_posture`／`autocompact_report`／`check_report`）已搬 `tools/lib/endurance_env.py`
# ——讓出本檔的 LOC 額度給缺陷① 的時刻解析階梯（本檔搬前 750/750、headroom 0）。它們與
# 續航／排程／額度三條主線無關（讀的是 harness 自己的 settings/env 與逐字稿水位），屬
# endurance_env 的主題「這台機器的環境姿態」。`guard` 由呼叫端注入（endurance_env 維持
# stdlib-only）。此處 re-export 常數供既有測試（`test_context_budget_guard.py` 讀
# `planner._AUTOCOMPACT_KILL_ENVS`）與呼叫端沿用，行為零變（同 quota_gate→quota_messages 先例）。
_AUTOCOMPACT_KILL_ENVS = endurance_env._AUTOCOMPACT_KILL_ENVS


#: 排程工作預設名。
DEFAULT_TASK_NAME = "AutoSDD_SessionResume"

#: 醒來要走哪一支的旗標字面。兩支 tick 的差別只有一件事：**要不要花額度**。
RESUME_TICK = "--resume-tick"
SENTINEL_TICK = "--sentinel-tick"

# ─────────────────────────────── Auto Pilot（R79；掌舵者逐字裁決「現在開，但禁止 commit/push」）
# 🔴 `--allow-resume` 的預設在本輪由**關**翻成**開**。關閉的唯一理由（headless
# `claude -p` 到底跑不跑本 repo 的 hooks？若不跑，那個無人看管的回合會是全 repo 唯一
# 沒有護欄的地方）已被兩個探針實證推翻：
#   · SessionStart 會跑——探針前 `AutoSDD_*` 排程工作數 0，跑一次 `claude -p` 之後
#     變 1（SessionStart hook 自己武裝了哨兵）。
#   · PreToolUse 會跑——`claude -p ... --allowed-tools "Bash"` 的 Bash 呼叫在執行前
#     被 `.claude/hooks/block_bash_on_windows.py` 攔下，`echo` 一次都沒跑到。
# ⇒ 那一跑受禁 Bash／禁裸 cd／禁接管線讀 rc／context 阻斷等全部既有護欄保護。
#
# **怎麼關掉**（兩個出口，任一即可，都不需要改 code）：
#   ① 手動路徑：`--no-allow-resume`（`BooleanOptionalAction` 自動產生的否定旗標）。
#   ② 排程／hook 路徑：設環境變數 `AUTOSDD_RESUME_OFF=1`。這一個才是實務上有用的
#      那一個——哨兵是由 SessionStart hook 武裝的，沒有人會去改它的參數，但環境變數
#      是模型改不到、人改得到的那一層（同 `AUTOSDD_SENTINEL_OFF` 的形態）。
#      🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：本鍵已補進 `quota_policy.ENV_SPEC`（白名單），repo 根 `.env` 現在也  # noqa: E501
#      算數（本檔 `main()` 開頭與 hook `main()` 一樣先跑 `apply_env_defaults`）——不必
#      再靠 Windows `[Environment]::SetEnvironmentVariable` 寫登錄檔＋整個重啟才生效。
#      🔴 射程誠實劃界：它只影響**武裝當下**寫進狀態塊的 `allow_resume`。已經武裝出去
#      的排程讀的是任務書裡那一格，事後設這個變數不會改變它——要收回已武裝的那一支，
#      改任務書狀態塊的 `allow_resume` 或直接 `--remove-schtasks`。
#
# 掌舵者開這一格的**條件**是「禁止 commit／push」，而那個條件不靠本檔自律：
# `_run_resume()` spawn 時注入 `AUTOSDD_UNATTENDED=1`，由 PreToolUse 守衛
# `.claude/hooks/lint_powershell_command.py` 在那一跑的每一次 PowerShell 呼叫上硬擋
# （exit 2，且不吃行內豁免）。訊號名住在這裡是因為**注入端是這裡**；hook 那一側是
# 消費者，兩邊的字面由 `tools/tests/test_check_hooks_liveness.py` 的注入證明綁在一起。
UNATTENDED_ENV = "AUTOSDD_UNATTENDED"
RESUME_OFF_ENV = "AUTOSDD_RESUME_OFF"
#: 「`--at` 缺席就假設 5 小時」的預設已整支刪除：`--at` 預設 `None`、`schtasks_command()`
#: 的 `at_expr` 無預設值；缺席時的觸發時刻取實測 reset，解不出即拒絕。史料見本輪證據檔〈九〉。

#: 探測重試上限。上界＝5 × 一次探測（本檔實測 31,847 tokens／$0.0176）≈ 16 萬 tokens，
#: 約等於主 session 醒來一次的 3/4。**這個數字是挑的、不是量出來的**，照實寫：它是
#: 「盡量救回來」與「別把剛回來的額度先吃掉一塊」之間的一個取捨點，要改就改這裡。
#: 有硬上限本身才是重點——沒有上限的重排在額度最緊的時候會持續燒。
MAX_PROBE_ATTEMPTS = 5

#: 觸發時刻相對 reset 時刻的安全邊際。reset 是滾動視窗，踩點觸發會在邊界上失敗。
RESET_SKEW_SECONDS = 120

#: 暫時性錯誤的重排間隔（不計入 `MAX_PROBE_ATTEMPTS`——壞的是別的東西，不是額度）。
TRANSIENT_RETRY_SECONDS = 300

#: 哨兵巡邏間隔。
#: 🔴 **R80 訂正本格的立案理由（結論不變、理由過期，照實寫）**。原文寫的是「全庫實測那
#: 一次真實撞線 08:44 撞、`resets 9am` ⇒ hit→reset 只有 16 分鐘，巡邏間隔必須小於它，
#: 才保證即使在**已觀測到的最短窗**裡也至少醒一次」。那句話的依據是**單一事件**；R80 以
#: 全庫 1,433 支逐字稿重量（`tools/probe/reset_window_distribution.py`，14 個相異 episode）
#: 得到最短窗是 **0.5 分鐘**、4/14 個 episode ≤16 分 ⇒ 900 秒**並不**小於最短觀測窗，
#: 原文在字面上已不成立，不能留著當現行說法。
#: 真正成立的性質：間隔決定「reset 之後最壞多久才會有人動作」。窗比間隔短時那一次走的是
#: `probe` 而非 `arm_reset` ⇒ **代價是一次探測，不是失效**。方向仍是「愈小愈好」，取捨與
#: 「為何不改成 50 分鐘」見 ADR-XPLAT-004 §2.7。
#: 為什麼可以取這麼密：每次巡邏是**讀檔，零 token**（`latest_limit_event` 掃逐字稿 ＋
#: 一次 `stat`），成本只有排程器喚醒與一次 python 啟動 ⇒ 這一側沒有需要權衡的東西。
#: 對照被否決的 `ScheduleWakeup` 接力：那個方案每醒一次要花一個模型回合（實測約 20.7 萬
#: tokens），所以它才被迫把間隔拉到 50 分鐘——成本結構不同，取值就不同。
SENTINEL_INTERVAL_SECONDS = 900

#: 自我解除門檻：逐字稿多久沒動就認定「工作已經結束了，哨兵可以下班」。
#: 取 6 小時的理由是它必須**大於一個完整的額度視窗**（5 小時）：等額度的那段期間逐字稿
#: 本來就不會更新，門檻若短於視窗，哨兵會在最需要它的時候把自己拆掉。加一小時邊際。
#: （實際上等待期間走不到這一格——那時有未處理事件，走的是前兩支。這個門檻守的是
#: 「人闔上筆電走了」那種真的結束，讓死哨兵不會永遠留在排程表裡當假訊號。）
SENTINEL_IDLE_SECONDS = 6 * 3600

#: 機器可讀狀態塊的字面 sentinel。刻意用「找 sentinel → `json.loads`」的子字串掃描，
#: **不解析 markdown**：任務書是給人看的，它的標題層級與表格排版會被人改，而狀態塊
#: 不該因為有人調了一個標題就讀不出來。一份檔、兩個面（人讀六節、機器讀這一塊），
#: 沒有第二個家——續航狀態與可重啟點任務書是同一個主題的兩半。
RELAY_BEGIN = "<!-- AUTOSDD-RELAY-BEGIN -->"
RELAY_END = "<!-- AUTOSDD-RELAY-END -->"
#: M2 第四分形（R95 修復包）：檔在但讀不動（IO/解碼失敗）≠ 沒有狀態塊——撕裂多位元組
#: 寫入是已觀測輸入形態；兩支 tick 共用同一句，痕跡 why 才對得起「分形可辨」。
READ_FAULT_WHY = "任務書讀不動（IO/解碼失敗：{kind}）"

#: 狀態塊必填鍵。缺一即 fail-loud，不靜默補預設——補出來的預設會讓「狀態檔壞掉」
#: 長得跟「狀態正常」一模一樣，而這份檔是整條續航鏈唯一的地板。
RELAY_REQUIRED = ("schema", "session_id", "plan_path", "state", "kind", "reset_at", "reset_source", "attempts", "max_attempts", "allow_resume", "task_name")  # noqa: E501
RELAY_SCHEMA = "autosdd.resume/1"

#: 取證指令。查排程一律用 `Get-ScheduledTask`——`schtasks /query` 在本機實測會回空
#: ＝假陰性（根 CLAUDE.md〈查詢載具自己也會騙人〉）。
#: `{task}` 一律先過 `_ps_single_quote`，理由見該函式。
_EVIDENCE_TEMPLATE = ( "Get-ScheduledTask -TaskName '{task}' | Get-ScheduledTaskInfo | " "Format-List TaskName,LastRunTime,LastTaskResult,NextRunTime" )  # noqa: E501


# PowerShell 單引號字串的跳脫：內部的單引號要寫成兩個，這是**唯一**的跳脫方式
# （單引號字串不吃反引號跳脫）。
# 🔴 為何需要：任務書落點與工作名都是外部輸入。`%TEMP%` 會帶使用者名（`O'Brien` 這種
# 姓氏在 Windows 完全合法，NTFS 也允許路徑含 `'`），`--task-name` 更是使用者直接給的。
# 未跳脫時整段註冊腳本會在那個字元提前結束字串 ⇒ 輕則語法錯誤，重則後面的字被當成
# 指令跑掉（注入），而且失效發生在 `powershell.exe` 那一端、本行程只看得到一個 rc。
# 射程誠實劃界：只處理單引號。雙引號不必處理——Windows 檔名不允許 `"`，而本檔所有
# 內插點都落在單引號字串裡。**`at_expr` 刻意不跳脫**：它按設計就是一段 PowerShell
# 運算式（例如人手打的 `--at (Get-Date).AddMinutes(30)`），跳脫會讓它失效；它的來源
# 是 `--at`（人手打的）或 `session_brief.schtasks_trigger()` 產的字面時間，不是路徑
# 那種外部字串。
def _ps_single_quote(text: str) -> str:
    return text.replace("'", "''")


# 🔴 印出來的與真的執行的必須是同一份字串（R78 立案理由：只有「印」這一條路時，
# 那段指令從未被任何人跑過，而「沒被跑過的指令」與「沒有指令」在可靠度上是同一件事）。
# R79 把它與續航路徑收成**同一個產生器**（`endurance_schtasks_script`）——此前這裡
# 另有一份把整份任務書內嵌進 `-Command` 當 prompt 的實作，那份有兩個獨立缺陷
# （任務書一長就撞命令列長度上限；骨架裡的 `TODO:` 佔位會被當成指令餵進去），
# 而且它與續航那份是同一件事的兩個家。
def schtasks_command(plan_path: str, task_name: str = DEFAULT_TASK_NAME, *,
                     at_expr: str, observed: bool) -> str:
    """`--print-schtasks-command` 的輸出：註冊腳本 ＋ 它沒有被執行的聲明。`observed`＝
    觸發時刻取自額度快取的實測 reset（`--at` 缺席）；標頭只說這次真的走的那條路，顯式
    `--at` 不得印「省略 --at＝…」。"""
    return (
        "# 🔴 以下指令本次**沒有執行**，也沒有建立任何排程（本旗標只印）。\n#    要真的註冊並當場取證：改用 --register-schtasks（同一份字串，不是另一份）。\n"  # noqa: E501
        "# 🔴 執行完**必須**貼出最後那道取證指令的輸出才准宣稱「已排程」——\n#    「我下了指令」不等於「它真的排進去了」（反『事後諸葛』取證規則）。\n"  # noqa: E501
        f"# 觸發時刻 {at_expr}：{session_brief.trigger_basis(observed)}。\n#    已撞線請改用 --arm-endurance（逐字稿原文，見 ADR-XPLAT-004 §2.1）；還沒撞線就想掛著請用 --arm-sentinel。\n"  # noqa: E501
        + endurance_schtasks_script(plan_path, task_name, at_expr))


# 🔴 刻意指名 5.1 而不是 pwsh 7：schtasks 兩支 job 的 Action 跑的就是它，排程相關
# 的東西要在**生產引擎**上驗（根 CLAUDE.md 鐵律一 R77 訂正）。
# 走 `-File` 加暫存檔而不是 `-Command` 加長字串：內嵌引號在跨行程傳遞時會被吃掉
# （本 repo 已有兩筆實測判例），而排程指令裡的引號正好是意義所在。
# 🔴 非 Windows 一律 fail-loud 而不是讓它去撞 `FileNotFoundError`（鐵律三：寫任何
# 東西都要自問「這在另一個平台是什麼值」）。`schtasks` 整條路本來就只在 Windows
# 成立，mac/Linux 的對等物是 `launchd`／`cron`，那是另一件事，不在本檔射程內——
# 此處明說做不到，不假裝。
def run_powershell(script: str) -> subprocess.CompletedProcess[str]:
    """把一段 PowerShell 丟給 **`powershell.exe`（5.1）** 跑。"""
    if os.name != "nt":
        return subprocess.CompletedProcess( args=["powershell.exe"], returncode=1, stdout="", stderr="❌ 本功能只在 Windows 成立（schtasks + powershell.exe）。" f"當前 os.name={os.name!r}。mac/Linux 請改用 launchd／cron，" "本檔刻意不假裝支援它。")  # noqa: E501
    holder = Path(tempfile.mkdtemp(prefix="autosdd_schtasks_")) / "run.ps1"
    # BOM ＋ CRLF：PS 5.1 對無 BOM 的 UTF-8 會以 ANSI codepage 誤讀（本 repo 的
    # check_ps1_encoding.py 立案理由），`.ps1` 行尾政策亦為 CRLF。
    # 🔴 前置 `guard.PS_UTF8_PRELUDE`：少了它，`NextRunTime` 裡的「下午」會以 cp950 寫出、
    # 被本函式的 `encoding="utf-8"` 讀成 `?`，而降解過的憑證**仍然非空** ⇒ 取證閘照樣判綠。
    holder.write_text(guard.PS_UTF8_PRELUDE + script, encoding="utf-8-sig", newline="\r\n")
    try:
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(holder)],
            capture_output=True, encoding="utf-8", errors="replace",
            # 父行程若是 pythonw（排程 Action 的載具，見 endurance_schtasks_script）
            # 就沒有 console，此時開一個 console 子行程會**新配置一個視窗**＝彈窗又
            # 回來了。旗標讓這一層獨立成立，不依賴 LogonType。
            # 🔴 R80：改取 `guard.NO_WINDOW`（唯一真相源住 hook 那一側，理由同本檔頂端
            # 「依賴方向刻意是 tools → .claude/hooks」那段——hook 結構上不能 import，
            # 只能是被 import 的那一方）。它比原本的裸 CREATE_NO_WINDOW 多帶
            # CREATE_NEW_PROCESS_GROUP，實測不影響 rc／stdout／stderr。
            timeout=120, check=False, creationflags=guard.NO_WINDOW)
    finally:
        try:
            holder.unlink()
            holder.parent.rmdir()
        except OSError:
            pass


# 這個函式就是「反事後諸葛」那條規則的可執行形態：呼叫端拿不到非空字串就**不准**
# 宣稱已排程，而且必須回非零 rc。
def next_run_time(text: str) -> str:
    """從取證輸出裡挑出 `NextRunTime` 那一行的值；找不到回空字串。"""
    for line in text.splitlines():
        if line.strip().lower().startswith("nextruntime"):
            _, _, value = line.partition(":")
            return value.strip()
    return ""


# ─────────────────────────────────────────────── 續航協定（R79；ADR-XPLAT-004）
# 一句話：**額度用完 → 從錯誤訊息觀測 reset 時刻 → 排一次性 schtasks → 到點探測 →
# 通了就續跑、沒通就從新訊息重排**。等待期間零 token、終端可關、機器可睡。


def render_relay(state: dict) -> str:
    """狀態塊的字串形態（人讀的任務書與機器讀的狀態是同一份檔）。"""
    body = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True)
    return f"{RELAY_BEGIN}\n```json\n{body}\n```\n{RELAY_END}\n"


# 🔴 兩者刻意都回 `None` 而**呼叫端必須靠 `has_relay()` 分辨**：「沒有續航武裝過」
# 與「武裝過但狀態壞了」是兩件事，後者要大聲，前者不必。這正是本 repo 反覆記載的
# 「量不到 ≠ 量到零」，只是換到狀態檔這一層。
def parse_relay(text: str) -> dict | None:
    """從任務書全文取回狀態塊；`None`＝沒有狀態塊 **或** 塊在但 JSON 壞掉。"""
    head = text.find(RELAY_BEGIN)
    tail = text.find(RELAY_END, head + 1) if head >= 0 else -1
    if head < 0 or tail < 0:
        return None
    body = text[head + len(RELAY_BEGIN):tail].strip()
    body = body.removeprefix("```json").removesuffix("```").strip()
    try:
        data = json.loads(body)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def has_relay(text: str) -> bool:
    """任務書裡有沒有狀態塊（不管它讀不讀得出來）。見 `parse_relay` 的 WHY。"""
    return RELAY_BEGIN in text and RELAY_END in text


def relay_problems(state: object) -> list[str]:
    """狀態塊的體檢清單（空＝健康）。純函式，紅綠由注入自證。"""
    if not isinstance(state, dict):
        return ["狀態塊不是物件"]
    # D23（SD-08）：`session_id` 存在但是空字串——`_sentinel_tick` 拿它餵
    # `quota_gate.read_halt_marker(sid)`，而該函式對假值 sid 直接靜默回 `None`（退化成
    # idle-based patrol，DEF-200-281 修復前的行為在這條窄路上悄悄重演）。體檢面補上，
    # 讓這種狀態塊被判為需要自癒，而不是悄悄放過（併進同一個 list 組出式省一行，本檔
    # `guardrail_cli` tier 餘裕為 0）。
    problems = [f"缺必填鍵 `{key}`" for key in RELAY_REQUIRED if key not in state] + (["session_id 是空字串 ⇒ read_halt_marker 會降級成 None（需要自癒）"] if not str(state.get("session_id") or "").strip() else [])  # noqa: E501
    if state.get("schema") != RELAY_SCHEMA:
        problems.append(f"schema 不是 {RELAY_SCHEMA}（讀到 {state.get('schema')!r}）")
    # 🔴 取證守衛：拿不到憑證就**不准**宣稱排程成立。這是「反事後諸葛」那條規則在狀態
    # 檔這一層的形態——Windows 側 rc 不是憑證、`NextRunTime` 這個**值**才是
    # （`Get-ScheduledTask` 對不存在的工作回 rc=0，只讀 rc 會是假綠）。
    # 🔴 R83／W2-A：mac 的憑證住**另一個鍵**（`schedule_credential`），不共用這一個。
    # 理由是誠實：`next_run_time` 這個鍵名在 mac 上是假話——launchd 從不報「下次幾點跑」
    # （`launchctl print` 的輸出裡 next／fire／due 全部不存在，本輪實測），把 launchd 憑證
    # 塞進這個欄位就是把「我們推算的」偽裝成「排程器回報的」。守衛強度一格都沒放鬆：
    # 判準是**兩鍵任一非空**，兩鍵皆空時 armed／waiting 一樣違規；而唯一會產出非空值的
    # 路徑是各後端 `arm()` 裡那道「回讀相符才發憑證」的閘。
    # 🔴 又一個例外＝DEF-200-526 的早退路徑：job 正在跑而呼叫者非 job 本體 ⇒ `arm()` 不重掛，
    # 回「此刻存在」的憑證（憑證自述本路徑未與請求比對），沒過那道閘；狀態仍記 armed，是因為
    # 哨兵 job 確實活著（launchd 自報 pid），且設計上由本體尾段自行重掛（本路徑不證明）。
    # 🔴 R83／F2-④：兩個鍵名一律走 `schedule_backend.CRED_KEY_*`。此處原先只有 mac 那一半
    # 用常數、Windows 那一半寫字面 `"next_run_time"`——**同一個判準的兩邊採用不同來源**，
    # 於是改鍵名時這一行會變成「只檢查得到一個鍵」，而它正是「沒有憑證不准宣稱已排程」
    # 這條守衛的本體。修前這是本檔第 4 個字面複本（任務書只點出 3 個）。
    live = state.get("state") in ("armed", "waiting")
    if live and not (str(state.get(schedule_backend.CRED_KEY_SCHTASKS) or "").strip()
                     or str(state.get(schedule_backend.CRED_KEY_LAUNCHD) or "").strip()):
        problems.append("state 已是 armed/waiting，但排程憑證是空的"
                        "（＝沒有憑證卻宣稱已排程）")
    # 🔴 猜出來的 reset 不得用來武裝：排程會成立、NextRunTime 也拿得到，取證規則照樣
    # 綠——但它醒在錯的時間。「憑證存在、但憑證不回答那個問題」是最難看見的一種假綠。
    # `operator` 是哨兵那一路：它的觸發時刻是巡邏間隔（人選的常數），**不是**在宣稱
    # 任何 reset 時刻，所以它不在「猜 reset」這個禁令的射程內。
    # DEF-200-281／F-2 端到端演練揪出：`halt-marker` 缺席時，`halt_verdict()` 的
    # `arm_reset` 分支寫回 `reset_source="halt-marker"`（DEF-200-278 INV-H2）的狀態塊在
    # 下一輪 tick 會被本判準判成「不是觀測值」⇒ 觸發不必要的 `_heal_relay()` 自癒——而
    # 自癒是**用當下 argv 重建 `_base_state()`**，會把操作者原本設定的 `allow_resume`
    # 靜默重置回預設值（見 `_heal_relay()`/`_base_state()`）。halt 標記的 `reset_at` 本身
    # 就是觀測值（`quota_gate.halt_marker_or_rejection()` 寫入前已驗證），故補上白名單。
    if live and state.get("reset_source") not in relay_machine.RESET_SOURCES:
        problems.append(f"reset_source={state.get('reset_source')!r} 不是觀測值 ⇒ "
                        "不准用來武裝（猜出來的時刻會讓它醒在錯的時間）")
    return problems


# **「觸發了但失敗」與「根本沒觸發」必須分得開**——後者的形狀正是 R59 那次事故
# （宣稱了、沒發生、沒有人知道）。
# 🔴 鍵一定是**任務書路徑**，不是 session id。被叫起來的那一跑要在讀任何東西之前
# 就先留下「我被叫起來了」——而那個時間點它手上唯一有的就是 `--plan`（session id
# 住在還沒讀的狀態塊裡）。本輪實測過拿 session id 當鍵的後果：開場那一行寫進
# `..._r79plan.jsonl`、其餘寫進 `..._r79probe.jsonl`，同一條稽核痕跡有兩個家，
# 而「早期失敗」那一行剛好落在沒有人會去看的那一個檔裡＝這道機制守的東西自己漏掉。
def endurance_log_path(plan: Path) -> Path:
    """每一次醒來的稽核痕跡（哨兵巡邏與續航探測共用同一支檔）。"""
    return (Path(tempfile.gettempdir())
            / f"autosdd_resume_log_{guard.session_id_of(plan)}.jsonl")


def append_log(path: Path, event: str, **fields: object) -> None:
    """append 一行 JSONL。寫不進去不得升級為失敗——最壞情況是這一跑沒有留下痕跡。"""
    # 🔴 `at`／`event` 兩個保留鍵**刻意寫在 `**fields` 之後**，讓呼叫端蓋不掉它們。
    # R79 補洞包的端到端實測抓到的真缺陷：呼叫端寫 `append_log(..., at=decision["at"])`
    # 時，那個 kwarg 直接覆寫了記錄自己的時間戳 ⇒ 痕跡上寫著一個**未來**的時刻
    # （實測：事件真的發生在 21:24，記錄寫成 23:26）。而「這件事何時發生」正是整條
    # 稽核痕跡唯一在回答的問題——讓「觸發了」與「沒觸發」分得開的那一格。
    # 同一次修復把呼叫端的參數改名為 `fire_at`（是「下次何時響」，不是「現在幾點」）。
    record = {**fields, "event": event,
              "at": datetime.now(UTC).astimezone().isoformat(timespec="seconds")}
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


# 🔴 探針必須真的花額度才有鑑別力（[[驗證載具要能觸發 bug]]）：不吃額度的探針對
# 「額度回來了沒」這個問題零判別力。成本以 `--model haiku` ＋ 空 cwd 壓到最低——
# （improving_113 W1：模型現由降級角色 `AUTOSDD_MODEL_DOWNGRADE` 決定、出廠仍是 haiku，
# argv 組裝搬到 `resume_route.probe_argv`；以下實測數字是出廠預設下量的。）
# 本檔實測一次 31,847 tokens／$0.0176，而主 session 醒來一次是它的六倍以上
# （成本正比於自己的 context，且會隨 session 長大；探針是常數）。
# 🔴 這也是**哨兵為什麼不用探測就能知道「撞了沒」**的對照組：探測回答的是「額度回來
# 了沒」，那件事只能問伺服器；而「撞了沒」寫在逐字稿裡，讀檔即可、成本為零。
# 失敗方向刻意 fail-closed：rc 非零而又分類不出來時回 `LIMIT_UNKNOWN` 且 `open=False`
# ——「不確定額度回來了沒」時當成沒回來，只會多等一輪；反過來會在沒額度時去跑續跑，
# 白燒一次主 session 的成本。
def probe_quota(claude: str = "claude", model: str | None = None) -> dict:
    """問「額度回來了沒」：L0 零成本端點先答（正向才算）；否則花**一次**最便宜的呼叫。
    回 `{open, kind, rc, text, source}`。R-4.5.10-1：牆鐘 ≤`PROBE_WALL_SECONDS`；每次醒來只探測
    一次（`tick_plan` 的 rearm 是下一次醒來），故次數上限 1 ≤ 3。"""
    # 🔴 DEF-200-266／ADR-XPLAT-005 §3.3（DEF-101-990(b)「至今未做」標注自此結清）：
    # 端點快取新鮮且每一軸 <100% ⇒ open、零 token；給不出正向結論才付費探測。
    if (l0 := quota_gate.endpoint_probe_verdict()) is not None:
        return l0
    # 🔴 INV1（掌舵者 2026-09-05 事故）：**無人看管**回合等額度＝零付費呼叫。免費端點給不出
    # 正向結論（None＝量不到／stale／某軸≥100%）時，**絕不** spawn 付費 `claude -p`（本機
    # 一次 ≈ 31,847 tokens）；當「還沒回來」處理即可。text 刻意不含 reset 字面 ⇒ `tick_plan`
    # 走 `PATROL_HANDBACK`（零成本巡邏兜底、繼續等），不猜時刻、不永眠。互動回合（無旗標）
    # 仍照舊付費探測（射程只在無人回合，否則會把 `--probe-quota` 也靜音）。
    # 🔴 R11X 縱深防禦：判準故意不用 Python 真值測試（`if os.environ.get(...):`）——那個
    # 寫法會把「鍵存在但空字串」誤判成「鍵不存在」，讓這道煞車在邊界值上失效（即使
    # `main()` 那一端已經改成強制覆寫，這裡仍要獨立擋住：任何未來忘記強制覆寫的呼叫
    # 路徑也不能靠這裡的判準漏過去）。改成鍵存在性判準：`AUTOSDD_UNATTENDED` 在本專案
    # 唯二的合法狀態是「完全不存在」（互動）或「存在＝無人模式」（`_run_resume`／`main()`
    # 一律寫字面 `"1"`），沒有第三種「存在但代表 off」的合法用法——邊界值（空字串等殘留）
    # 落在安全的那一側（視為無人模式），而不是落在會讓煞車失效的那一側。
    if UNATTENDED_ENV in os.environ:
        return {"open": False, "kind": guard.LIMIT_UNKNOWN, "rc": 0,
                "text": "無人模式：免費端點未給正向結論，依 INV1 不付費探測，維持零成本巡邏",
                "source": "endpoint/unattended-no-paid-probe"}
    workdir = Path(tempfile.mkdtemp(prefix="autosdd_probe_"))
    try:
        proc = subprocess.run(
            resume_route.probe_argv(claude, model), cwd=str(workdir),
            capture_output=True, encoding="utf-8", errors="replace", check=False,
            # 🔴 R80：這一站此前漏帶旗標。它由哨兵那一跑（pythonw ⇒ 無 console）呼叫，
            # 而 `claude.exe` 是 console 子系統應用 ⇒ 每一次真撞線後的探測都會彈一個視窗。
            timeout=resume_route.PROBE_WALL_SECONDS, creationflags=guard.NO_WINDOW)
        # 🔴 判讀三層（成功信封 ⇒ open／錯誤信封 ⇒ 字樣層／非 JSON ⇒ 字邊界字樣層，fail-closed）
        # 住 `quota_limits.classify_probe_output`：R100 止血 B 的「正向條件用專屬常數」原封保留，
        # 修的是正向憑證從字樣改成結構（成功信封裡 `duration_ms=3429` 的 `429` 曾判成未恢復）。
        return quota_limits.classify_probe_output(proc.returncode, proc.stdout or "", proc.stderr or "")  # noqa: E501
    except (OSError, subprocess.SubprocessError) as exc:
        return {"open": False, "kind": guard.LIMIT_UNKNOWN, "rc": 127, "text": str(exc), "source": "claude-p/spawn-failed"}  # noqa: E501
    finally:
        try:
            workdir.rmdir()
        except OSError:
            pass


#: R-4.5.10-2／R-4.5.10-4 的新結局：**確認失敗但刻意不終止**——掛回零成本巡邏。
#: 🔴 這個字面必須與 `sentinel_decide()` 既有的**五**個 action 全部不同
#: （`arm_reset`／`disarm`／`escalate`／`patrol`／**`probe`**）。缺的那一個是 `probe`，
#: 而它恰好是五個裡**唯一會花錢**的（`reset_at` 已過時花一次探測）⇒ 最不能撞名的一個。
#: 名字互斥由 `test_context_budget_guard.py::PatrolHandbackIsItsOwnOutcomeTest` 以 AST
#: 現查 `sentinel_decide()` 取集合來守（不得手抄清單——手抄就是第二個家，而本條立案的
#: 成因正是一份手抄清單漏了 `probe`）。
PATROL_HANDBACK = "patrol_handback"

# 回 `{action, reason, at, state}`，`action ∈ resume|rearm|stop|patrol_handback`。
def tick_plan(state: dict, verdict: dict, now: datetime) -> dict:
    """探測完之後**該做什麼**的唯一判定。純函式——整條續航鏈的大腦，必須可注入。

    🔴 R100／PRD §4.5.10（v2.1.8 修憲）：**「解不出 reset」與「探測次數用完」不再是終
    態。** 兩端此前都通往 `stop`／`abandoned`，而那個終點是**永眠**——伺服器永遠不報時
    刻就永遠不醒。新條文把兩件事分開：
      · 「不猜」保留（reset 只能觀測不能算，是本 repo 憲法）；
      · 「所以只能死」改掉——掛回既有的零成本巡邏（`--arm-sentinel` →
        `_sentinel_tick()` → `patrol_housekeeping()`，判定＝`sentinel_decide()`）。
    上限（`MAX_PROBE_ATTEMPTS`）的 WHY 逐字是「沒有硬上限的重排會在額度最緊的時候持續
    燒」——它要保護的是**不要再燒**，不是**要死掉**。巡邏只讀逐字稿 ＋ 一次 `stat`、
    **零 token** ⇒ 上限的目的達成，而永眠這個副作用消失。
    """
    kind, attempts = verdict["kind"], int(state.get("attempts") or 0)
    if verdict["open"]:
        return {"action": "resume", "reason": "探針通過＝額度已恢復", "at": None, "state": "resumed"}  # noqa: E501
    if kind == guard.LIMIT_SPEND:
        # 🔴 這一格是本協定最貴的誤判的解藥：月度支出上限等再久都不會回來。
        return {"action": "stop", "at": None, "state": "abandoned", "reason": "月度支出上限——等待無效，只有人去提額才會回來"}  # noqa: E501
    if kind == guard.LIMIT_TRANSIENT:
        # 壞的是別的東西，不計入 attempts（否則幾次 502 就把重試預算吃光）。
        return {"action": "rearm", "reason": "伺服器暫時性錯誤，短退避後再探",
                "at": now + timedelta(seconds=TRANSIENT_RETRY_SECONDS), "state": "waiting"}
    if attempts + 1 >= int(state.get("max_attempts") or MAX_PROBE_ATTEMPTS):
        # 🔴 `at=None` 是規範性的，不是省事：它保證這條路**此後不再產生任何付費探測**
        # （付費重排走的是 `rearm` ＋ 一個 `at`）。上限要的「不要再燒」因此仍然成立。
        return {"action": PATROL_HANDBACK, "at": None, "state": "patrolling", "reason": f"已探測 {attempts + 1} 次仍未恢復，達上限 ⇒ 停止付費探測，掛回零成本巡邏兜底"}  # noqa: E501
    fresh = guard.parse_reset_at(verdict["text"], now)
    if fresh is None:
        # 🔴 認不出新的 reset 時刻就**明說**，不准退回固定 5 小時（見 parse_reset_at）。
        # 🔴 R100：理由裡的「拒絕」一字不動（那是憲法那一半），改的只有**結局**。
        return {"action": PATROL_HANDBACK, "at": None, "state": "patrolling",
                "reason": "額度仍未恢復，且探針輸出裡解不出新的 reset 時刻 ⇒ "
                          "拒絕用猜的時間重排（猜出來的排程會醒在錯的時間）；"
                          "掛回零成本巡邏，由它偵測到可觀測的 reset 再轉續航排程"}
    return {"action": "rearm", "reason": f"額度仍未恢復，改依新觀測的 reset {fresh}",
            "at": fresh + timedelta(seconds=RESET_SKEW_SECONDS), "state": "waiting"}


# ─────────────────────────── 預防性哨兵（R79 補洞包；ADR-XPLAT-004 §2.6）
# 🔴 本段補的是 `--arm-endurance` 的**觸發層**缺口，不是它的判定層。
# `--arm-endurance` 要求「先觀測到 reset 時刻」，而額度耗盡的那一刻是 16 秒內全掛、
# 沒有任何人還在跑指令 ⇒ 它只在「已撞線且 reset 未到」那個很窄的窗裡有用，而那個窗
# 恰好是沒有人會去用它的時候。實測逐字：撞線後補跑它得到 rc=1「reset 已經過去 ⇒ 沒有
# 東西需要等」——判斷是對的，但那正說明它到得太晚。
# 🔴 讓預防性武裝變得可能的關鍵洞察：**探測是為了知道「額度回來了沒」；要知道
# 「額度撞了沒」根本不用探測——讀逐字稿就行，成本是零。** 於是哨兵可以在還沒撞線時
# 就掛上去，平時每次醒來只讀檔（零 token），只有真的撞線那一次才花一次探測。
# 額度耗盡在 Claude Code 的 hook 體系裡**沒有任何觸發點**（它是 API 層的失敗，不是
# 工具呼叫失敗，PreToolUse／PostToolUse 都不會被叫到）⇒ 預防性武裝是唯一的路。
#
# 🔴 **R80 訂正本段規格**：原規格把 `handled_through` 的立案理由掛在一個**恆真且與額度
# 無關**的推論上。原句只保存在 ADR-XPLAT-004 §2.6（那裡它是 P0 的根因原件），本處刻意
# **不複製**它——本 repo 判過「訂正註記逐字引述假話＝製造新假話」。
# 🔴 而本段自己就是那條紀律的又一個實例：R80 二審（NEW-ARCH-R80B-06）實測本註記的上一版
# 寫著「故不複述它」，緊接四行卻把整句抄了出來 ⇒ **自稱不複述本身變成一句假話，而被複述
# 的那句仍留在樹裡**，下一個 grep 到它的人會以為那是現行規格。
# 它為什麼不成立：武裝是一個純本機 subprocess、零 API 呼叫，額度早就見底時它照樣跑得動、
# 照樣把撞線標成已處理（實證：撞線後兩分鐘就被標成已解決，此後每次巡邏都合法地判 patrol，
# 哨兵整晚失明）。
# 那正是本輪 P0 的根因，而修法已經落地在別處：**「已處理」現在由 `guard.
# unhandled_limit_event()` 以「事件之後有沒有一則真的成功 API 回應」這個復原證據判定**
# （`type=assistant` ＋ 真 model ＋ 有 `message.usage`，讀檔即可、成本為零）。
# ⇒ `handled_through` 這個參數**已降為稽核欄位**：`_sentinel_tick` 傳空字串，
# production 走不到「被它擋下」那條分支。它保留在簽名裡只為了①狀態塊的可讀性、
# ②讓舊狀態塊仍能被讀。誰要是把它改回「唯一的已處理判準」，就是把 P0 裝回去。
# 誠實劃界：這個參數若真的被傳非空值，比較是 ISO-8601-Z 字串的字典序（harness 的格式
# 固定，故等價於時序）；兩邊都是空字串時走「未處理」那一側，交由復原證據那一層裁決。
#
# 🔴 R80 時區框架：`now` 的時區就是解讀 `resets 9am` 的框架（訊息自報時區時以它優先，
# 見 `guard.declared_zone`）。本函式**不讀機器的本地時區**——讀了就會讓同一份語料在
# 容器（UTC）與本機（UTC+8）給出相反的答案，那是 act 實跑抓到的兩個紅。
#
# 🔴 R82／HELM-01：`idle_seconds=None` 是**新的一種輸入**，語意是「狀態塊指的逐字稿
# 根本不存在」。它此前在 `_sentinel_tick` 那一側被硬編成 `escalate`（理由逐字是「哨兵
# 已瞎，自我解除並叫人」），而使用者三度收到的那個模態彈窗就是它——因為「開了沒做事
# 就結束的 session 不會產生 `.jsonl`」是**正常且常見**的情形，不是哨兵失明。
# ⇒ 它現在與「工作已結束」同樣走 `disarm`（靜默），只是**理由句子不同**：兩者在稽核
# 痕跡上仍分得開，而分得開本來就是當初把它做成 fail-loud 的唯一正當理由。
# 「叫人」的門檻同輪收緊成「有未處理撞線 **且** 有扇出待救」，落在 `escalation.alert`。
def sentinel_decide(event: dict | None, handled_through: object, idle_seconds: float | None,
                    now: datetime, halt: dict | None = None, superseded_by: dict | None = None, grace: dict | None = None, driver: dict | None = None, stale: dict | None = None, park: dict | None = None) -> dict:  # noqa: E501
    """哨兵醒來後的**五**分支判定。純函式——預防鏈的大腦，每一支都要能單獨注入。

    🔴 R100 訂正：此前逐字寫「四分支」而函式體實有 **5** 個相異 `action`
    （`arm_reset`／`disarm`／`escalate`／`patrol`／`probe`）。少算的那一個是 `probe`
    ——五個裡唯一**會花錢**的分支 ⇒ 照 docstring 去數的人會把新事件命名成 `probe`
    而撞名，正好摧毀「掛回巡邏 vs 終止在痕跡上一眼可辨」這件事。
    DEF-200-278／INV-H2：`halt`＝自願停機標記（見 `quota_gate.read_halt_marker`）。
    真的撞線事件（上面那支）優先於它；它自己又優先於下面的 idle-based patrol/disarm。
    標記在兌現時刻（reset＋skew）後仍有活動才過期；到點須靜止≥HALT_QUIESCE_SECONDS 才 probe。
    DEF-200-532：`superseded_by`＝同專案另一 session 已接手（見 `superseding_session`），交
    `halt_verdict` 判成 `disarm`＋清標記；撞線事件分支（上面那支）仍優先、語意不變。
    DEF-200-560／562：`idle_seconds` 一律是**對話**靜止秒數（`transcript_activity`，
    非檔案 mtime）；`grace`＝未處理的 harness 寬限提示（`unhandled_grace_note`）。優先序＝
    撞線事件 ＞ halt 標記 ＞ 寬限提示 ＞ idle；`grace=None` 時既有五分支逐位元組同行為。
    sessionctl WP2（D3）：`stale`＝本 session 已閒置逾 `STALE_SESSION_HOURS` 且同專案更新的
    session 於其後有真實活動（`switch.superseded_by`）；有 ⇒ 排在撞線分支**之前**（月度上限
    escalate 仍先；E2 那支 waiting 哨兵醒來時撞線事件仍「未處理」，排在後面永遠輪不到）判
    `disarm`＋`state=superseded`；`stale=None` 逐位元組同舊行為。
    DEF-200-564：`driver`＝撞線事件之後另一駕駛的對話記錄（`transcript_activity.live_driver`，
    一個巡邏間隔內仍有動靜）；有 ⇒ 撞線分支在 reset 判斷**之前**先 patrol（由它接手，不花探測、
    不 spawn 第二個駕駛）；月度上限仍 escalate（錢的事人才能解）；`driver=None` 逐位元組同舊行為。
    ADR §2.17 D7：`park`＝park 標記（`sessionctl.park.read_marker`）；armed 的 H 標記在有效窗內 ⇒
    patrol 讓路（排程待命，不搶駕駛；窗過後恢復原判準）；`LIMIT_SPEND` 仍先 escalate；
    `park=None` 逐位元組同舊行為。
    """
    if park is not None and not (event and event.get("kind") == guard.LIMIT_SPEND) and sessionctl_park.yields(park, now): return {"action": "patrol", "at": now + timedelta(seconds=SENTINEL_INTERVAL_SECONDS), "reason": sessionctl_park.YIELD_REASON}  # noqa: E501,E701 — park 讓路（ADR §2.17 D7）
    if event and str(event.get("timestamp") or "") > str(handled_through or ""):
        if event["kind"] == guard.LIMIT_SPEND:
            return {"action": "escalate", "at": None, "reason": "月度支出上限——等待無效，只有人去 claude.ai 提額才會回來"}  # noqa: E501
        if stale: return stale if "action" in stale else switch.stale_verdict(stale)  # noqa: E701 — sessionctl WP2：過期 session 不續跑（優先於撞線分支，LIMIT_SPEND 除外）
        if (v := transcript_activity.driver_verdict(event, driver, now)) is not None: return v  # noqa: E501,E701 — DEF-200-564
        reset_at = quota_limits.event_reset_at(event, local_time(event["timestamp"], now.tzinfo) or now)  # noqa: E501
        if reset_at is None:
            return {"action": "escalate", "at": None, "reason": f"偵測到撞線但訊息裡解不出 reset 時刻 ⇒ 拒絕用猜的重排（猜出來的會醒在錯的時間）。逐字：{event['text'][:80]}"}  # noqa: E501
        at = reset_at + timedelta(seconds=RESET_SKEW_SECONDS)
        if at > now:
            # 🔴 R83-B：這句話原本逐字寫「⇒ **重排到那個時刻**（本次零 token）」，而它在
            # mac 上是**假的**（`at_expr` 到不了 plist，四個相異值產出同一份 plist）。它的
            # 代價已經發生：本輪真實撞線語料裡同一個判定連印四次、`fire_at` 每次都是同一個
            # 時刻，掌舵者據此判「喚醒完全不 WORK」並開了一個 P0——**假話造成假診斷**。
            # 現在它只陳述**決策**（一個純函式唯一有資格陳述的東西），載具真的做到什麼由
            # 憑證講：同一筆 `sentinel_rearmed` 痕跡的 `credential` 欄就是那句話的家，而它
            # 在 mac 上會明說「有 / 沒有 StartCalendarInterval」與「重載是否仍待完成」。
            return {"action": "arm_reset", "at": at, "reset_at": reset_at, "reset_source": event.get("reset_source") or "transcript-verbatim", "reason": f"偵測到未處理的撞線；觀測 reset={reset_at} 尚未到 ⇒ " "要求排程器改在那個時刻醒（本次零 token；載具實際做到什麼" "看同一筆痕跡的 credential 欄）"}  # noqa: E501
        return {"action": "probe", "at": None, "reason": f"偵測到未處理的撞線；觀測 reset={reset_at} 已過 ⇒ " "花一次探測確認額度回來了沒"}  # noqa: E501
    if (v := ruling_io.sentinel_halt_verdict(halt, idle_seconds, now, superseded_by) or transcript_activity.grace_verdict(grace, idle_seconds, now)) is not None:  # noqa: E501 — QVD C11：halt 判讀住判決家
        return v
    if idle_seconds is not None and idle_seconds < SENTINEL_IDLE_SECONDS:
        return {"action": "patrol", "at": now + timedelta(seconds=SENTINEL_INTERVAL_SECONDS), "reason": f"無未處理撞線；逐字稿 {idle_seconds:.0f}s 前仍有更新 ⇒ " "續巡（本次零 token）"}  # noqa: E501
    why = ("從來沒有被建立出來（開了沒做事就結束的 session 是常態，不是哨兵失明）" if idle_seconds is None else f"已靜止 {idle_seconds:.0f}s（≥{SENTINEL_IDLE_SECONDS}s）⇒ 工作已結束")  # noqa: E501
    return {"action": "disarm", "at": None,
            "reason": f"無未處理撞線，且逐字稿{why} ⇒ 靜默解除，不叫人"}


# 哨兵是 **per-session** 的：共用一個工作名會讓新 session 靜默蓋掉舊 session 還在等的
# 那一支。顯式給了 `--task-name` 就聽人的（測試與人工操作都要能指定）。
# 🔴 R79 已知設計問題（headless 哨兵堆積，本輪不修）與三種候選處置的取捨，R95 一字未刪
# 搬進 docs/06_quality/CrossPlatform_R95_Resume_Strategy_Evidence.md §L-2。
def sentinel_task_name(session_id: str, given: str = DEFAULT_TASK_NAME) -> str:
    """哨兵的 schtasks 工作名。"""
    return given if given != DEFAULT_TASK_NAME else f"AutoSDD_Sentinel_{session_id}"


# 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：`--arm-endurance`／`--register-schtasks` 未顯式帶 `--task-name` 時此前共用  # noqa: E501
# 這支固定名字——`Register-ScheduledTask ... -Force` 對同名工作是覆蓋語意，兩個 session
# 平行武裝時後註冊的會靜默蓋掉先註冊的，且沒有任何警告。比照 `sentinel_task_name()` 走
# per-session 命名，但**不共用**它的前綴（`AutoSDD_Sentinel_`）：那個前綴是
# `sentinel_lifecycle.TASK_PREFIX`，GC／活性檢查專門用它篩「哨兵那一種」工作，共用會讓
# 續航排程被哨兵的 GC／`liveness_line()` 誤判。續航排程（`--arm-endurance`／
# `--register-schtasks`）的 schtasks 工作名——沒有獨立 docstring：說明已在本段
# WHY（`guardrail_cli` tier 對本檔的 LOC 預算餘裕實測為 0，同下方各處 noqa 手法）。
def resume_task_name(session_id: str, given: str = DEFAULT_TASK_NAME) -> str:
    return given if given != DEFAULT_TASK_NAME else f"{DEFAULT_TASK_NAME}_{session_id}"


# 🔴 R79 修的缺陷：舊寫法把**整份任務書內容**內嵌進 `-Command` 當 prompt。三個問題
# ——任務書一長就撞命令列長度上限；骨架裡的 `TODO:` 佔位會被當成指令餵給無人看管的
# 那一跑；而且它把「要不要續跑」這個決策交給了一個沒有判準的模型回合。改成叫回本檔
# 之後，醒來的第一段是**確定性的 Python**：先留痕、再判定、再動作。
# `tick` 選的是醒來要走哪一支：`--resume-tick`＝已撞線在等額度（醒來必探測）；
# `--sentinel-tick`＝預防性巡邏（醒來只讀檔，零 token）。兩者共用同一份註冊腳本。
def runner_action_argument(plan_path: str, task_name: str, tick: str = RESUME_TICK) -> str:
    """schtasks Action 的參數字串：叫**本檔**回來，不是叫一個模型回合。"""
    return (f'"{Path(__file__).resolve()}" {tick} '
            f'--plan "{plan_path}" --task-name "{task_name}"')


# 🔴 「任務書不存在就中止」寫在 **Action 自己**裡，不是寫在任務書裡——任務書不存在時
# 沒有人讀得到寫在它裡面的規則（`%TEMP%` 有清理策略，5 小時跨度真的會發生）。
def endurance_schtasks_script(plan_path: str, task_name: str, at_expr: str,
                              tick: str = RESUME_TICK) -> str:
    """續航／哨兵排程的註冊腳本。與手動路徑共用取證段，但 Action 指向 runner。"""
    # 🔴 R79 續修的**本體**（掌舵者當場回報：哨兵每 15 分鐘彈一個 console 視窗）。
    # 根因不在「醒來做了什麼」，而在**載具**：`sys.executable` 是 console 子系統的
    # `python.exe`，在 Interactive 登入類型下 Windows 必定替它開一個視窗。既有兩支
    # nightly 工作不彈，是因為它們是 S4U（跑在 session 0）——而 S4U 註冊需提權、
    # 哨兵的武裝路徑（SessionStart hook）拿不到（見 `_SCHTASKS_PRINCIPAL`）⇒ 只調
    # LogonType 治不了非提權那條路。`pythonw.exe` 是同一個直譯器的 GUI 子系統版本，
    # **不配置 console**，故不論 LogonType 為何都不彈。
    # 代價已查證：`sys.stdout`／`sys.stderr` 為 `None`。CPython 的 `print()` 對
    # `stdout is None` 是靜默 no-op（不拋例外），`_stdio_utf8` 亦已明文處理該情境；
    # 而本檔的稽核痕跡一律 `append_log()` 寫檔、不靠 stdout ⇒ 可觀測性零損失。
    # 🔴 R80：載具解析收斂到 `guard.quiet_python()`（唯一真相源住 hook 那一側，同本檔
    # 頂端「依賴方向刻意是 tools → .claude/hooks」那段）。此前這裡自己算一份 pythonw，
    # 與 hook 內兩處 spawn 各算各的＝同一份知識三個家。
    python = _ps_single_quote(guard.quiet_python())
    plan_q = _ps_single_quote(plan_path)
    task_q = _ps_single_quote(task_name)
    # DES S2：`--job-env`／OS 自毀由 `sched_isolation.carriage` 搬運；正式且無顯式 env ⇒ 空
    iso = sched_isolation.carriage(_REPO_ROOT, os.environ, datetime.now().astimezone(), at_expr)
    argument = _ps_single_quote(runner_action_argument(plan_path, task_name, tick) + iso.argument)
    return (
        "$ErrorActionPreference = 'Stop'\n"
        f"if (-not (Test-Path '{plan_q}')) {{ throw '任務書不存在，拒絕註冊：{plan_q}' }}\n"
        # 🔴 R80 P0 的第一層。`New-ScheduledTaskAction` 不給 `-WorkingDirectory` 時，
        # 排程起的行程 cwd ＝ `C:\\Windows\\System32`（實測：本機哨兵的 Action 那一格是
        # **空字串**）。後果不是「路徑不方便」而是**續跑那一跑結構上做不了任何事**：
        # 它起的 `claude -p -r` 把「本 session 允許的工作目錄」鎖在 system32，於是連
        # 任務書都讀不到（實測逐字：Read → 權限未授予；Get-Content → 「本 session 允許
        # 的工作目錄只有 C:\\WINDOWS\\system32」）。五段流程全部觸發成功，卻在最後一步
        # 空轉——正是本 repo 反覆判過的「機制蓋好沒接電」的下一個變體：接了電但踩空。
        # 值刻意由 `_REPO_ROOT`（＝`Path(__file__).resolve().parents[1]`）推導而**不寫死**：
        # 把一台機器的 checkout 路徑寫成常數是 DEF-101-778 的判例，`tools/tests/
        # test_platform_neutral_paths.py` 會逐行掃出來判紅。Action 的 Arguments 帶的是
        # 本檔的絕對路徑，所以這個推導在排程行程裡同樣成立（端到端已實證）。
        f"$action  = New-ScheduledTaskAction -Execute '{python}' "
        f"-Argument '{argument}' -WorkingDirectory '{_ps_single_quote(str(_REPO_ROOT))}'\n"
        f"$trigger = New-ScheduledTaskTrigger -Once -At {at_expr}\n{iso.trigger_ps}"
        f"$settings = {_SCHTASKS_SETTINGS}\n{iso.settings_ps}"
        f"$principal = {_SCHTASKS_PRINCIPAL}\n"
        f"$common = @{{TaskName='{task_q}'; Action=$action; Trigger=$trigger; "
        "Settings=$settings; Force=$true}\n"
        # 🔴 R84／C3-P1：回退分支**必須留痕跡**。S4U 註冊需提權而哨兵武裝路徑
        # （SessionStart hook）一律非提權 ⇒ 這個 catch 每一次都可能吃到，而回退後的
        # LogonType 是 InteractiveToken＝**有互動桌面**，載具那一層（pythonw）若同時
        # 也退回 console 版就會彈窗。兩層都失效時原本**零痕跡**：`_EVIDENCE_TEMPLATE`
        # 只印 TaskName/LastRunTime/LastTaskResult/NextRunTime，一個字都不提 Principal
        # ⇒「S4U 生效」與「已回退」在憑證上長得一模一樣。這正是本 repo 反覆判過的
        # 「失效與正常的表徵相同」。回退本身**合法**（不提權時它是唯一能成立的路），
        # 所以這裡只出聲、不 throw；判紅會讓非提權機器一律武裝不了。
        "try { Register-ScheduledTask @common -Principal $principal -EA Stop | Out-Null }\n"
        "catch { Register-ScheduledTask @common | Out-Null"
        "; Write-Output 'PRINCIPAL-FALLBACK=default-interactive' }\n"
        "\n"
        f"{sched_acl.grant_owner_ps(task_q)}"  # DEF-200-681：S4U 武裝殘骸本人刪不掉
        f"{_EVIDENCE_TEMPLATE.format(task=task_q)}\n"
        # 🔴 憑證第二段：實際生效的 Principal。刻意接在取證段**之後**——`next_run_time()`
        # 只認「行首是 nextruntime」的那一行，而 LogonType/RunLevel/UserId 三個欄名都不
        # 以它開頭 ⇒ 新增輸出不會污染本 repo 的排程憑證判準（弄壞它比彈窗嚴重得多，
        # 見根 CLAUDE.md〈反「事後諸葛」取證規則〉）。已由回歸鎖釘住。
        f"Get-ScheduledTask -TaskName '{task_q}' | Select-Object -ExpandProperty Principal | "
        "Format-List LogonType,RunLevel,UserId\n"
    )


# 🔴 R79 Auto Pilot：`--register-schtasks` 那條手動路徑此前在 `main()` 裡另存一份
# **逐字相同**的九行（跑腳本 → 取 `NextRunTime` → 拿不到就 rc=1）。同一份知識兩個家、
# 改一個另一個不會紅，是本 repo 反覆判過的形態；收成一處順帶把本檔騰出 LOC 餘裕。
# 🔴 R83／W2-A：本支的 schtasks body 搬進 `schedule_backend.SchtasksBackend.arm`，逐字
# 未改；這裡只剩分派。**seam 刻意選在這一層而不是上一層 `register_endurance`**：
# `at_expr` 這個參數本來就是「觸發運算式，以各排程器自己的語言表達」（schtasks 吃
# PowerShell 運算式；launchd 走重複觸發、根本不吃時刻，見該檔檔頭），而上一層做的
# 「先 astimezone 再 strftime」是與載具無關的時區收斂。把 seam 放上一層會讓既有回歸鎖
# `test_context_budget_guard.py::ResetFrameIsNotTheMachineClockTest` 在 mac 上失去落點
# ——那條鎖守的性質（送出去之前必須先換到本機框架）在兩個平台上都仍然為真。
# 🔴 R83-B：多帶一個**結構化**的 `at`。理由是實測出來的：`at_expr` 是「以排程器自己的語言
# 寫成的字串」，而 launchd 的語言裡沒有那個字串——它吃 plist 裡的 `StartCalendarInterval`
# ⇒ 那個引數在 mac 後端**結構上到不了 plist**（四個相異 `at_expr` 產出的 plist sha256 相同，
# 相異指紋數 1），而決策層同時在印「重排到那個時刻」。時區收斂與 `strftime` 仍留在
# `register_endurance`（見下方 R80 段與 `ResetFrameIsNotTheMachineClockTest` 的落點），
# 這裡只是把「時刻」這個語意本身也一起傳下去，讓吃得動它的後端吃得到。
def _register_at_expr(plan_path: str, task: str, at_expr: str, tick: str,
                      at: datetime | None = None) -> tuple[int, str]:
    """註冊排程並當場取證。回 `(rc, 憑證字串)`；拿不到憑證一律 rc=1。"""
    return schedule_backend.select().arm(plan_path, task, at_expr, tick, at)


# 🔴 R80：`at.astimezone()` 不是裝飾。`strftime` 會把 offset **無聲丟掉**，而
# `New-ScheduledTaskTrigger -At '<字串>'` 一律以**機器本地時區**解讀它 ⇒ `at` 若帶的是
# 別的時區（本輪的 reset 時刻現在可能來自訊息自報的時區），排程就會醒在錯的時刻，
# 而 `NextRunTime` 照樣拿得到＝取證規則全綠的假綠。先換算到本機框架再丟 offset，
# 才是「丟掉的那個資訊本來就已經被用掉了」。
# 🔴 R83：這一層與載具無關（時區收斂在哪個平台都要做），故**不**下沉到後端；下沉的是
# 「把運算式變成一支真的排程」那一層（見 `_register_at_expr`）。launchd 不吃時刻，它會
# 把這個字串忽略掉——那件事寫在後端檔頭，不是靜靜忽略。
def register_endurance(state: dict, at: datetime, tick: str = RESUME_TICK) -> tuple[int, str]:
    """註冊／重排並取證。回 `(rc, 憑證字串)`；拿不到憑證一律 rc=1。"""
    return _register_at_expr(state["plan_path"], state["task_name"],
                             f"'{at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}'", tick,
                             at.astimezone())


def write_relay(plan: Path, state: dict) -> None:
    """把狀態塊寫回任務書（有就替換、沒有就附加）。任務書仍是同一支檔。"""
    try:
        text = plan.read_text(encoding="utf-8")
    except ValueError:
        # M2 第四分形（R95 修復包）：撕裂多位元組的任務書讀不動，但自癒必須寫得回去——
        # 以 replace 落地保留仍可讀的部分（毀損位元組本來就救不回來；OSError 照舊上拋，
        # 呼叫端 `_heal_relay` 接住它並誠實回「自癒不了」）。
        text = plan.read_bytes().decode("utf-8", errors="replace")
    block = render_relay(state)
    if has_relay(text):
        head, tail = text.find(RELAY_BEGIN), text.find(RELAY_END) + len(RELAY_END)
        text = text[:head] + block.rstrip("\n") + text[tail:]
    else:
        text = text.rstrip("\n") + "\n\n## 6. 續航狀態（機器讀；人讀上面六節）\n\n" + block
    plan.write_text(text, encoding="utf-8", newline="\n")


# 無人巡邏行程（_resume_tick／_sentinel_tick 的終態分支）寫任務書失敗時不得整支崩潰——
# 後續清理動作（_schtasks_remove／escalation.alert／append_log）不依賴這次有沒有真的
# 寫進磁碟，一律照跑；同 _register_and_record／_heal_relay 既有的 except OSError 寬度。
def _write_relay_best_effort(plan: Path, state: dict) -> None:
    try:
        write_relay(plan, state)
    except OSError:
        pass


# 對抗式複審發現（規則6修復收尾）：_register_and_record／_arm_sentinel 失敗時只回傳
# rc!=0，「rearm」／「sentinel_rearmed」／PATROL_HANDBACK 三個分支此前只把它寫進同名
# log 事件就 return，不會清 arm latch、不會 loud alert——喚醒鏈在下一輪之前悄悄斷線，
# 沒人知道。同款正確復原已見 relay_machine._rearm_after_stop，這裡補齊同一份。
def _alert_on_rearm_failure(state: dict, plan: Path, rc: int, context: str) -> None:
    if rc == 0: return  # noqa: E701
    import sentinel_lifecycle_arm  # noqa: PLC0415 — 只在失敗路徑才需要

    sentinel_lifecycle_arm.clear_arm_latch(str(state.get("session_id") or ""))
    escalation.alert(f"{context}（rc={rc}）：喚醒鏈斷線，已清 arm latch 供下次 SessionStart 重新評估", state, loud=True, plan=plan)  # noqa: E501


def render_plan(data: dict, now: str, next_steps: str = "") -> str:
    """任務書骨架。四項欄位齊備；無法自動得知的一律 `TODO:`，本檔不代填。

    DEF-200-567：`next_steps`＝武裝時從同 sid 的 handback 取得的「下一步指令」原文
    （`relay_machine.handback_next_steps`）；有 ⇒ 填進 §3 的 TODO 位置（標明來源與 mtime，不是本檔
    自己生成的宣稱），沒有 ⇒ §3 仍是 TODO。
    """
    used = f"{data['used']:,}" if data["used"] is not None else "（量不到）"
    ratio = f"{data['ratio']:.1%}" if data["ratio"] is not None else "（量不到）"
    step3 = next_steps or "TODO: 重啟後要跑的第一組指令，**寫絕對路徑**（PowerShell 工具的 cwd 會跨呼叫持續，\n相對路徑會找錯地方）。"  # noqa: E501 — 無 handback 時與修前逐字相同
    return f"""# 可重啟點任務書 — session `{data['session_id']}`

> 由 `tools/session_resume_planner.py` 產生於 {now}。
> 🔴 **這是骨架，不是報告**。帶 `TODO:` 的欄位本工具**無法**自動得知，必須由當事人填。
> 本工具刻意不代填「已驗證」——憑空生出一則沒有 tool_result 支撐的宣稱，正是本 repo
> 反覆記載的頭號缺陷形態（`[[no-fabricated-tool-output]]`）。

## 0. 量測（本工具當場實測，非宣稱）

| 項目 | 值 |
| --- | --- |
| session id | `{data['session_id']}` |
| 逐字稿 | `{data['transcript']}` |
| context used | {used} |
| context window | {data['window']:,}〔{data['window_source']}〕 |
| 水位 | {ratio} |

## 1. 已驗證什麼（附實測數字與 rc）

TODO: 逐條列。每一條都必須附**當回合真跑的輸出 ＋ rc**；貼不出輸出的一律寫「未驗證」，
不要寫「應該會過」。範例格式：`python tools/run_root_unittests.py` → rc=0，Ran N tests。

## 2. 還沒做什麼

TODO: 逐條列，含「為什麼還沒做」（被什麼擋住／等誰）。

## 3. 下一步的確切指令

重啟本 session（唯一不依賴 session 存活的路）：

```powershell
claude -r {data['session_id']}
```

{step3}

## 4. 禁止事項

- 🔴 重啟後**第一件事是重驗**，不採信本檔任何「已通過」宣稱（對自己上一段也要 zero-trust）。
- 不准 `--no-verify`；不准設 `AUTOCLAUDE_SKIP_HOOKS`；不准設 `SDD_HOOKS_DISABLE`。
- 不准調高任何門檻／棘輪上限來換綠燈。
- Windows 側：不准用 Bash 工具（鐵律一）、不准裸 `cd`（鐵律二）、
  不准在接了管線的指令後讀 `$LASTEXITCODE`。
- 不准宣稱「已排程／會自動繼續」而沒有附排程器回報的 `NextRunTime`。
- TODO: 本輪特有的禁止事項（例如「不要動 X 檔，另一包正在上面作業」）。

## 5. 排程

🔴 **這一節不是真相源**：這份骨架產生時本工具還沒建立任何排程，而排程之後的實況
一律以底下〈續航狀態〉那個機器可讀區塊為準（沒有那個區塊＝沒有武裝過續航）。
把狀態抄成散文會讓同一份檔對同一件事有兩種說法，那正是本 repo 反覆判過的形態。

- 額度耗盡要自動續航：`python tools/session_resume_planner.py --arm-endurance`
  （從逐字稿觀測 reset 時刻、註冊一次性 schtasks、當場取證）。
- 只想拿指令自己跑：`--print-schtasks-command`。
- `CronCreate` 不是離線排程（`CronList` 標 `[session-only]`）；`ScheduleWakeup` 也不是
  （它不寫磁碟、沒有可查詢的登錄、沒有 NextRunTime ⇒ **沒有任何憑證**，事後無從得知
  它排到了沒有——那正是 R59 事故的形狀）。離線排程只有 `schtasks` 一條路。
"""


def build_parser() -> argparse.ArgumentParser:
    # `allow_abbrev=False`：前綴縮寫會「好心地」把打錯的旗標補全成合法旗標，
    # 那正是 R67-D20 實測到的假綠來源（`--check-snapsho` → `--check-snapshot`）。
    parser = argparse.ArgumentParser( prog="session_resume_planner.py", allow_abbrev=False, description="可重啟點任務書產生器 ＋ session context 水位現查", )  # noqa: E501
    parser.add_argument("--session-id", help="session id（逐字稿檔名去副檔名）")
    parser.add_argument("--transcript", help="直接指定逐字稿 .jsonl 路徑")
    parser.add_argument("--out", help="任務書落點（預設：系統暫存）")
    parser.add_argument("--check", action="store_true", help="只印當前 context 用量與百分比，不寫檔")  # noqa: E501
    # 🔴 R98：`--pace` 用的目標模型（模型分軌軸只有命中它才進 cap，見 quota_policy）；
    # DEF-200-420：不給時先從本 session 逐字稿自動推導（harness_feed.active_model_of，
    # 與 PreToolUse hook 同一組規則），解不出才落回「不進 cap 但仍出聲」
    # （見 quota_gate.pace_report 的 WHY）。
    parser.add_argument("--model", help="--pace 用：目標模型名（不給則先從逐字稿自動推導；解不出時模型分軌軸不進 cap、只出聲）")  # noqa: E501
    parser.add_argument("--check-autocompact", action="store_true", dest="check_autocompact", help="只印 harness 的 autocompact 姿態；**被關掉時 rc=1**" "（不需要逐字稿，可單獨跑）")  # noqa: E501
    parser.add_argument("--print-schtasks-command", action="store_true", dest="print_schtasks", help="只印離線排程指令與取證指令，**不執行、不註冊**" "（會一併產生任務書：排程起來的那一跑要吃它）")  # noqa: E501
    parser.add_argument("--register-schtasks", action="store_true", dest="register_schtasks", help="真的註冊排程並當場取證；拿不到 NextRunTime 一律 rc=1")  # noqa: E501
    parser.add_argument("--verify-schtasks", action="store_true", dest="verify_schtasks", help="只取證既有排程（Get-ScheduledTask + NextRunTime）")  # noqa: E501
    parser.add_argument("--remove-schtasks", action="store_true", dest="remove_schtasks", help="移除排程並驗證它真的不見了")  # noqa: E501
    parser.add_argument("--task-name", default=DEFAULT_TASK_NAME, help=f"排程工作名稱（預設 {DEFAULT_TASK_NAME}）")  # noqa: E501
    parser.add_argument("--at", default=None,
                        help="觸發時刻（PowerShell 運算式／時間字串）；省略＝取額度快取的實測 resets_at＋緩衝，解不出即拒絕")  # noqa: E501
    parser.add_argument("--arm-endurance", action="store_true", dest="arm_endurance", help="額度耗盡續航武裝：從逐字稿觀測 reset 時刻 → 寫任務書＋狀態塊 → " "註冊一次性 schtasks → 取證。月度支出上限一律拒絕武裝（等待無效）")  # noqa: E501
    parser.add_argument("--probe-quota", action="store_true", dest="probe_quota", help="花一次最便宜的呼叫問「額度回來了沒」；額度通時 rc=0、耗盡時 rc=1")  # noqa: E501
    parser.add_argument("--pace", action="store_true", help="**現在能派幾個 agent**（R84／6b）：一行印出 可派數／cap／band／" "最緊那一軸與它距 reset 幾分鐘。只讀額度快取＝零 token；" "快取不可用時每 TTL 至多補量一次（那個端點不是模型呼叫）")  # noqa: E501
    # 🔴 R100：**輸入面**的出處守衛（唯讀、零 token）。既有守衛全裝在輸出面（宣稱要出處），
    # 而一份外部貼進來的額度讀數此前沒有任何東西問它「這是現值嗎」——2026-08-23 22:53 的
    # 假陰性就是這樣來的。判準住 `tools/lib/quota_reconcile.py`（含誠實劃界）。
    parser.add_argument("--reconcile", help="外部宣稱讀數 vs 落款的相容性判別（唯讀）："
                        "`<kind>=<pct>%%,<分鐘>m`，例 session=2%%,180m。回 compatible／"
                        "incompatible／undecidable 三態；undecidable 不折進任一邊")
    parser.add_argument("--reconcile-at", dest="reconcile_at",
                        help="--reconcile 用：宣稱時刻（帶 offset 的 ISO 字串，預設＝現在）")
    parser.add_argument("--arm-sentinel", action="store_true", dest="arm_sentinel", help="**預防性**武裝：還沒撞線就掛一支哨兵。不需要已觀測的 reset 時刻，" "到點只讀逐字稿（零 token），偵測到撞線才自動轉成續航排程。" "這是 --arm-endurance 的觸發層")  # noqa: E501
    parser.add_argument("--sentinel-tick", action="store_true", dest="sentinel_tick",
                        help="**哨兵被叫起來的那一支**：留痕 → 讀檔判定 → 續巡／重排到 reset／"
                             "探測／自我解除。不該由人手動跑（除了驗證它）")
    parser.add_argument("--resume-tick", action="store_true", dest="resume_tick",
                        help="**schtasks 叫起來的那一支**：留痕 → 探測 → 續跑或重排。"
                             "不該由人手動跑（除了驗證它）")
    parser.add_argument("--plan", help="--resume-tick／--sentinel-tick 要讀的任務書絕對路徑")
    parser.add_argument("--allow-resume", action=argparse.BooleanOptionalAction,
                        dest="allow_resume", default=os.environ.get(RESUME_OFF_ENV) is None,
                        help="允許醒來那一跑真的執行 `claude -p -r` 續跑工作。**R79 起預設開啟**"
                             f"（掌舵者拍板）。要關：`--no-allow-resume` 或設 {RESUME_OFF_ENV}=1"
                             f"（排程／hook 路徑唯一有效的出口）。無人看管 ⇒ {UNATTENDED_ENV} 配 "
                             "PreToolUse 守衛硬擋 commit／push")
    parser.add_argument("--probe-command", "--claude", dest="probe_command", default="claude",
                        help="探針與續跑用的 claude 執行檔（`--claude` 為正名、`--probe-command` 為"
                             "相容別名；沙盒驗證與測試注入用）")
    return parser


# 🔴 R83／W2-A：這兩支的 body 搬到 `tools/lib/schedule_backend.py`，**逐字未改**，只是
# 前面多了一層「這台機器用哪個排程器」的分派。搬家的理由不是潔癖：mac 上這條路整條
# 缺席（`run_powershell` 在 posix 直接 fail-loud，而**整條指令 rc 仍是 0**），補 mac 支援
# 的另外兩種寫法都更糟——① 在這裡長 `if os.name == "nt"`：本檔已有一處、hook 有六處，
# 再補一個平台就是十幾處各自為政的平台判斷；② 另寫一支 mac 專用工具：那是同一份續航
# 協定的第二個家，而狀態塊／判定／稽核痕跡全都得跟著複製一份。
# 兩支旗標名保留 `--verify-schtasks`／`--remove-schtasks`（mac 上它們走 launchd）：改名
# 會動到既有取證指令與交棒書裡的字串，而本包的驗收條件之一是 Windows 側零行為改變。
def _schtasks_verify(task_name: str) -> int:
    return schedule_backend.select().verify_cli(task_name)


def _schtasks_remove(task_name: str) -> int:
    rc = schedule_backend.select().disarm(task_name)
    # ADR-XPLAT-014 C5'／C10'（DEF-200-269 併修）：拆哨兵必同步清 armed stamp——三條會拆哨兵的臂
    # 全經本漏斗，一次證完；非哨兵前綴（`-Once` 續航排程）`session_of` 回空 ⇒ 不動任何 stamp。
    if (sid := sentinel_lifecycle.session_of(task_name)):
        sentinel_lifecycle.clear_arm_latch(sid)
    return rc


# 必須換到「解讀 `resets 9am` 的那個框架」：那個字串是牆上時刻（括號裡就寫著
# `Asia/Taipei`），拿 UTC 的「現在」去解「下一個 9am」會整整差掉時差。
# 🔴 R80：`tz` 由參數傳入，**不再無條件讀機器的本地時區**。act 在 Linux 容器實跑抓到
# 的兩個紅（`arm_reset` != `probe`）根因就在這裡：錨點取機器時區、`now` 由呼叫端給，
# 同一份語料因此有**兩個框架**，容器（UTC）與本機（UTC+8）判定翻面。`tz=None` 沿用
# `datetime.astimezone()` 的既有語意（機器本地），所以既有呼叫端行為一字未變。
def local_time(stamp: str, tz: object = None) -> datetime | None:
    """逐字稿的 ISO-8601（UTC，`Z` 結尾）→ 指定時區（預設機器本地）；壞值回 `None`。"""
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz)
    except (TypeError, ValueError):
        return None


# 🔴 R83／F2-④：憑證鍵名的唯一的家＝`schedule_backend.CRED_KEY_*`，本檔**不留字面複本**。
# 修前這裡與三支終態路徑各自把 `next_run_time=""`／`schedule_credential=""` 當 kwarg 直接
# 寫出來（共 4 處），於是改鍵名時只會改到一個家，而後果不是崩潰：後端把憑證寫進新鍵、
# 終態清的是舊鍵 ⇒ 舊鍵殘留一個過期憑證，而 `relay_problems()` 判「兩鍵任一非空」
# ⇒ 一支**已經放棄**的續航被判成 armed／waiting 而繼續被信任（R59 事故同形），且全套照綠。
# 機械物：`tools/tests/test_mac_endurance_r83.py::CredentialKeyHasOneHomeTest`
# （planner 的**程式碼**裡出現任一鍵字面即紅；註解裡點名兩個鍵仍放行）。
def _cleared_credentials() -> dict:
    """把**兩個**憑證鍵一起清空。只清一個＝留下一個過期憑證仍被判成有效。"""
    return {schedule_backend.CRED_KEY_SCHTASKS: "", schedule_backend.CRED_KEY_LAUNCHD: ""}


# 狀態塊的共同骨架。三條路（續航武裝／哨兵武裝／哨兵重排）共用同一份鍵集合，
# 少一個鍵就會被 `relay_problems()` 判紅——那個判準只有在鍵真的來自同一個家時才對得上。
def _base_state(session_id: str, plan: Path, args, kind: str, task: str) -> dict:
    """武裝時寫進任務書的狀態塊骨架（各路再各自覆寫自己那幾格）。"""
    return {"schema": RELAY_SCHEMA, "session_id": session_id, "plan_path": str(plan), "state": "armed", "kind": kind, "reset_at": "", "reset_source": "operator", "attempts": 0, "max_attempts": MAX_PROBE_ATTEMPTS, "task_name": task, "allow_resume": bool(args.allow_resume), **_cleared_credentials(), "carrier": schedule_backend.select().name, "log_path": str(endurance_log_path(plan))}  # noqa: E501 — DEF-200-564／565：折成單行騰出 LOC（本檔 guardrail_cli 750／750 餘裕 0；鍵集合與順序一字未動）


# 武裝／重排的共同尾段。三條路走同一份，是因為「拿不到 `NextRunTime` 卻仍把 state
# 寫成 armed」這種假綠只要有一條路漏掉就等於沒有防；集中一處才有辦法一次證完。
def _register_and_record(plan: Path, state: dict, at: datetime | None, tick: str,
                         at_expr: str | None = None) -> tuple[int, str]:
    """寫狀態 → 註冊排程 → 取憑證 → 把憑證（或 abandoned）寫回狀態。

    `at_expr` 只有手動 `--register-schtasks` 帶（操作者給的觸發運算式；此時 `at` 可為
    `None`）：給了就以它註冊、`at` 原樣下傳；缺席＝由 `at` 推算（`register_endurance`）。

    🔴 M-13：INV5 單一擁有者檢查下沉到此（`_arm_sentinel` 自己另有一站更早的同款檢查，
    此站補的是 `_arm_endurance` 手動路徑此前完全不查的洞）。同 session 已有另一支
    （跨族）owner ⇒ 不真的武裝，回 `(0, relay_machine.DEFERRED_CREDENTIAL)`（呼叫端
    須辨識這個哨兵值，不得誤報 armed；`relay_machine.single_owner_conflict` 自己已經
    落痕跡，這裡不重寫第二份）。
    """
    if relay_machine.single_owner_conflict(state.get("session_id"), state.get("task_name"), plan):  # noqa: E501
        return 0, relay_machine.DEFERRED_CREDENTIAL
    # DES S2 登記首判：沙盒租約／主人／存在性不成立 ⇒ 不登記（rc 4；job env 值錯 rc 2）
    if (denied := sched_isolation.register_gate(_REPO_ROOT, os.environ, at, switch.trace, "_register_and_record")): return denied, ""  # noqa: E501,E701
    # 🔴 事故座標（2026-09-05 23:03）：任務書檔在等待期間消失（易失暫存目錄）⇒
    # write_relay() 的 read_text() 丟 FileNotFoundError（OSError 子類別，write_relay
    # 只接 ValueError）未捕捉往外拋，整支無人巡邏行程崩潰——呼叫端既有的
    # 「rc!=0 ⇒ 清 latch + loud alert」正確復原路徑因此完全沒機會執行到。與既有
    # _heal_relay（同檔）的 except OSError 同寬度：任何 I/O 層失敗都視為「這次
    # 武裝/重掛不算數」，不分成因。第一次失敗即短路，不繼續向 OS 排程器註冊，
    # 避免留下「job 活著、狀態卻寫不出來」的孤兒。
    try:
        write_relay(plan, state)
    except OSError:
        state["state"] = "abandoned"
        return 1, ""
    rc, moment = (_register_at_expr(str(plan), state["task_name"], at_expr, tick, at)
                  if at_expr is not None else register_endurance(state, at, tick))
    # 憑證寫進**該後端自己的鍵**（Windows＝next_run_time、mac＝schedule_credential）。
    # 兩者語意不同，共用一個鍵會讓「推算值」與「排程器回報值」在狀態檔裡分不開。
    state[schedule_backend.select().credential_key] = moment
    if rc != 0:
        state["state"] = "abandoned"
    try:
        write_relay(plan, state)
    except OSError:
        return 1, ""
    return rc, moment


def _arm_endurance(args, transcript: Path, plan: Path) -> int:
    """武裝續航：觀測 → 分類 → 算觸發時刻 → 註冊 → 取證。任何一步取不到憑證即 rc=1。"""
    event = sentinel_relay.observe_limit(guard.latest_limit_event(transcript))
    if event is None:
        print(f"❌ 逐字稿裡沒有任何額度／錯誤事件（`type=assistant` ＋ `model={guard.SYNTHETIC_MODEL}`）⇒ 沒有東西可以等，不武裝。\n   續航是**對已經發生的撞線**做的處置，不是預先掛著的定時器——要預防性的請用 --arm-sentinel（它不需要已觀測的 reset 時刻）。", file=sys.stderr)  # noqa: E501
        return 1
    kind = event["kind"]
    if kind == guard.LIMIT_SPEND:
        print(f"🔴 撞到的是**月度支出上限**，不是 session 額度——等待無效，排程等於白燒探測。\n   逐字：{event['text']}\n   請去 claude.ai 提額；提完再重跑本指令。\n", file=sys.stderr)  # noqa: E501
        return 1
    if kind != guard.LIMIT_SESSION:
        print(f"❌ 事件分類為 {kind}（非 session 額度），不武裝（fail-closed）。\n   逐字：{event['text']}\n", file=sys.stderr)  # noqa: E501
        return 1
    anchor = local_time(event["timestamp"]) or datetime.now().astimezone()
    reset_at = quota_limits.event_reset_at(event, anchor)
    if reset_at is None:
        print(f"❌ 訊息裡解不出 reset 時刻 ⇒ **拒絕退回「假設 5 小時」**。\n   逐字：{event['text']}\n   reset 是滾動視窗（全庫 7 個相異值沒有一個落在 5 小時格點上），猜出來的時刻會讓排程醒在錯的時間，而取證規則照樣是綠的。\n", file=sys.stderr)  # noqa: E501
        return 1
    now = datetime.now().astimezone()
    if reset_at + timedelta(seconds=RESET_SKEW_SECONDS) <= now:
        print(f"ℹ️  觀測到的 reset 時刻 {reset_at} 已經過去（現在 {now}）⇒ 額度應該早就回來了，沒有東西需要等。要確認就跑 --probe-quota。", file=sys.stderr)  # noqa: E501
        return 1
    # 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：per-session 命名（見 `resume_task_name` 的 WHY）——未顯式帶 `--task-name`  # noqa: E501
    # 時不得共用固定名字，否則多 session 平行武裝會靜默互踩覆蓋。
    state = _base_state(guard.session_id_of(transcript), plan, args, kind, resume_task_name(guard.session_id_of(transcript), args.task_name))  # noqa: E501
    state.update(reset_at=reset_at.isoformat(), reset_source=event.get("reset_source") or "transcript-verbatim", observed_at=event["timestamp"], observed_text=event["text"], transcript=str(transcript))  # noqa: E501
    rc, moment = _register_and_record(plan, state, reset_at + timedelta(seconds=RESET_SKEW_SECONDS), RESUME_TICK)  # noqa: E501
    if rc != 0:
        return rc  # 同 `_arm_sentinel`：不洗掉 DES S2 的拒絕碼
    if moment == relay_machine.DEFERRED_CREDENTIAL:
        print(f"ℹ️  INV5 單一擁有者：session {guard.session_id_of(transcript)} 已由其他排程巡邏/續跑，不重複武裝（擇一擁有，零重複探測）。")  # noqa: E501
        return 0
    append_log(endurance_log_path(plan), "armed", reset_at=reset_at.isoformat(), credential=moment, allow_resume=bool(args.allow_resume))  # noqa: E501
    print(schedule_backend.select().credential_line(moment))
    print(f"   觀測到的 reset：{reset_at}（來源：逐字稿原文，非推算）\n   任務書＋狀態塊：{plan}\n   稽核痕跡：{state['log_path']}（沒觸發＝這個檔不會長大，是可偵測的）")  # noqa: E501
    print(f"   ℹ️  醒來那一跑會自動續跑（Auto Pilot 預設開；禁 commit／push，由 {UNATTENDED_ENV} 配 PreToolUse 守衛硬擋）。" if args.allow_resume else  # noqa: E501
          f"   ℹ️  已關閉自動續跑（--no-allow-resume／{RESUME_OFF_ENV}）⇒ 醒來只探測＋留痕。")
    return 0


# 🔴 WP0（sessionctl，ADR-XPLAT-004 §2.13.1）：喚醒選路本體（RESUME／FRESH／REFUSE、逐字稿上限、
# `_RESUME_RULES`、R1～R4 成本規則）搬進 `tools/lib/sessionctl/switch.py`——本檔 `guardrail_cli` LOC
# 餘裕只剩 2 行，新判準不可能長在這裡。以下只留**同名委派**與公開名稱（測試與 probe 對
# `planner.choose_resume_route`／`planner.STRATEGY_*`／`planner._RESUME_RULES` 的引用不動）。
STRATEGY_RESUME = switch.STRATEGY_RESUME
STRATEGY_FRESH = switch.STRATEGY_FRESH
STRATEGY_REFUSE = switch.STRATEGY_REFUSE
RESUME_MAX_TRANSCRIPT_ENV = switch.RESUME_MAX_TRANSCRIPT_ENV
RESUME_MAX_TRANSCRIPT_DEFAULT = switch.RESUME_MAX_TRANSCRIPT_DEFAULT
_RESUME_RULES = switch.RESUME_RULES
_transcript_cap = switch._transcript_cap


def choose_resume_route(claude: str, session_id: str, transcript: Path | None,
                        plan_path: str, max_bytes: int | None = None, weekly: str = "") -> dict:
    """喚醒選路：回 `{strategy, reason, argv}`；REFUSE 時 argv=None。本體＝`switch.choose_resume_route`。
    FRESH 時另產交接包機械層（`handoff.ensure_mechanical`；缺席／失敗＝沿用任務書路徑）並重組 prompt。"""  # noqa: E501
    args = (claude, session_id, transcript, plan_path, max_bytes, weekly)
    route = switch.choose_resume_route(*args, guard=guard)
    if route["strategy"] != switch.STRATEGY_FRESH or not session_id:
        return route
    try:
        from lib.sessionctl import handoff  # noqa: PLC0415 — lazy：第二段另一支檔（缺席＝退任務書）
        return switch.choose_resume_route(*args, guard=guard, handoff_path=str(handoff.ensure_mechanical(session_id, transcript)))  # noqa: E501
    except Exception:  # noqa: BLE001 — 交接包是增益，失敗不得讓選路失敗
        return route


# 真的開一個無人看管的模型回合（R79 起**預設開啟**，見上方 Auto Pilot 區塊的 WHY 與
# 兩個關閉出口）。抽成函式是因為兩條路都會走到它：`--resume-tick` 的 resume 分支、
# 以及哨兵探測到額度回來的那一支。同一份知識不留兩個家——**注入無人看管訊號的站點
# 也因此只有一個**，這正是它抽出來的價值：漏注入是靜默的（護欄不會出聲說自己沒被
# 掛上），而只有一個站點的東西才有辦法一次證完。喚醒 argv 的組裝（含 RESUME→FRESH
# 降級）收在 `choose_resume_route`，本函式只負責 spawn 與留痕。
# 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：回傳 `int | None`——`None`＝`subprocess.run` 本身沒有跑成（例外，不是  # noqa: E501
# `claude` 自己的非零 rc；REFUSE 路徑仍照舊回 `1`，不在這個語意內）。呼叫端
# `_resume_tick` 必須據此判斷，`None` 時不得把狀態塊寫成 `"resumed"`。
def _run_resume(args, state: dict, log: Path) -> int | None:
    """額度回來且已授權時，真的把工作續跑起來（帶無人看管訊號）。"""
    sid = str(state.get("session_id") or ""); spawn_at = datetime.now().timestamp(); state["handback_verdict"], state["files_changed"], state["other_driver"] = "missing", 0, False  # noqa: E501,E702 — G2 後檢的 mtime 錨；v2.1.13 G3：本窗乾淨初值；DEF-200-565：`other_driver` 同為本窗事實（狀態塊跨窗持久，不得沿用上一窗的真值）
    if (why := unattended_authz.headless_autostart_refusal()) is not None: append_log(log, "resume_refused_no_main_agent", why=why); state["route_strategy"] = STRATEGY_REFUSE; return 1  # noqa: E501,E701,E702 — 掌舵者 2026-12-29：沒有主 Agent 在不起無人視窗
    transcript = (Path(str(state["transcript"])) if state.get("transcript")
                  else resolve_transcript(sid) if sid else None)
    route = choose_resume_route(args.probe_command, sid, transcript,
                                str(state.get("plan_path") or ""), weekly=resume_route.weekly_why())
    # 痕跡必記策略與原因：降級是靜默失效的高風險點，「走了哪條路」必須事後可稽核。
    append_log(log, "route_chosen", strategy=route["strategy"], why=route["reason"]); state["route_strategy"] = route["strategy"]; state["handback_path"] = str(route.get("handback") or "")  # noqa: E501,E702 — v2.1.13 G3：REFUSE 需可辨（見 _resume_tick）；R115 修復 F1：settle_window() 讀 state["handback_path"] 判準③，此前恆未寫入 state ⇒ 讀空文本 round-label-ok
    if route["argv"] is None:
        print(f"❌ {route['reason']}", file=sys.stderr); return 1  # noqa: E702 — ⓿ 瘦身（G2 挪 LOC 額度）
    # v2.1.13 G1／A-PRE 增格（出處＝PRD_Amendment_R112_WakeChain.md §2 P-3）：spawn 前檢
    # 「unattended settings 檔存在 ∧ JSON 可解析」，缺一拒 spawn——缺席時 spawn 出去的
    # 無頭窗口退回無人核准權限牆（2026-08-30 實戰 G1 形態：收不了尾還照燒額度）。
    # 判準本體住 tools/lib/resume_route.py（planner 只接線）；通過面順帶 mkdir handback。
    # 🔴 2026-09-07（INV2／INV3 拆除）：姿態檔只有一份 ⇒ 免參數呼叫（預設就是
    # `resume_route.UNATTENDED_SETTINGS`）。「驗過 A 檔、spawn 卻吃 B 檔」這個 M-06 憂慮
    # 隨第二份姿態檔一起消失——兩路的 `_posture_argv()` 與本預檢現在結構上同一份檔。
    if (bad := resume_route.preflight_problem()) is not None:
        append_log(log, "resume_authz_preflight_failed", strategy=route["strategy"], why=bad)
        print(f"❌ A-PRE 拒 spawn：{bad}", file=sys.stderr); state["route_strategy"] = STRATEGY_REFUSE; return 1  # noqa: E501,E702 — R115 修復 F2：A-PRE 拒絕視同 REFUSE，供 :1322 三元式判 resume_failed（拒絕≠跑過） round-label-ok
    # 🔴 DEF-200-565（RC-E，2026-10-21 14:02～14:23 事故）：spawn 前**最後一道**——此刻同 session
    # 另有駕駛（互動視窗一個巡邏間隔內仍在動；判準＝`transcript_activity.live_driver` 單一家，與
    # 哨兵撞線分支同一把尺）⇒ 不 spawn：兩個行程共用同一份逐字稿與工作樹，誰也分不清誰改了什麼。
    # 與 A-PRE 同型（REFUSE＋回 1，`_resume_tick` 現有三元式判 resume_failed）；`other_driver` 置真
    # ⇒ `settle_window` 以 OTHER_DRIVER_STOP 收窗（loud、不續棒、重掛哨兵），不誤記成 no_progress。
    # 這條路徑不經 `sentinel_decide`（`-Once` 續航排程與 relay 下一窗直接進 `_resume_tick`），
    # 所以這裡是它們唯一的閘。🔴 修復棒二（QA P2-1／P3-1）：閘要**帶錨**——relay 前一棒自己的
    # 記錄（下一窗在收窗後 120 s 起）與首棒撞線前緊貼限額記錄的最後一則真回應都不是另一駕駛；
    # 錨＝`relay_prev_end`＞未處理撞線事件時刻＞無（近期窗），見 `transcript_activity.spawn_anchor`
    anchor = transcript_activity.spawn_anchor(transcript, state)
    if (other := transcript_activity.live_driver(transcript, datetime.now().astimezone(), anchor)) is not None:  # noqa: E501
        append_log(log, "resume_refused_other_driver", strategy=route["strategy"], driver_after=other, anchor=anchor)  # noqa: E501
        print(f"❌ 拒 spawn：同 session 另有駕駛（{other['kind']}，{other['timestamp']}）", file=sys.stderr); state["route_strategy"], state["other_driver"] = STRATEGY_REFUSE, True; return 1  # noqa: E501,E702
    # 🔴 R80 P0 的第二層（兩層都補才算修好，缺任一層續跑那一跑都做不了事）。
    # · `cwd=_REPO_ROOT`：沒有它時 cwd 繼承自排程行程＝system32，而 Claude Code 用 cwd
    #   決定「本 session 允許的工作目錄」⇒ 續跑碰不到 repo 一個檔。**排程 Action 的
    #   `-WorkingDirectory` 不能取代它**：那一層管的是 planner 自己的 cwd，這一層管的是
    #   被 spawn 的 `claude` 的 cwd；今天兩層剛好同值，但只補上層等於把正確性寄託在
    #   「planner 從不改自己的 cwd」這個沒有人在守的假設上。cwd 同時也是 `-r` 找得到
    #   session 的條件（逐字稿住 `~/.claude/projects/<由 cwd 推出的 slug>/`）。
    # · `--add-dir`：任務書落在 `%TEMP%`（刻意不進 repo——repo 內不得有可寫暫存目錄，
    #   且未追蹤檔會漂進好幾道以 `git status`／`git ls-files` 為掃描面的鎖）。cwd 改成
    #   repo 根之後 `%TEMP%` 仍在允許目錄之外，所以必須顯式把它加進去。旗標實查
    #   `claude --help`：`--add-dir <directories...>  Additional directories to allow
    #   tool access to`（非憑印象）。傳**任務書所在目錄**而不是整個 `%TEMP%` 的父層，
    #   射程剛好一個目錄。
    #   🔴 **`prompt` 必須排在 `--add-dir` 前面**，這是 R80 端到端實測踩到的真缺陷：
    #   該旗標的值是**變長的**（`<directories...>`），放在 prompt 前面時它會把 prompt
    #   一起吃掉當成目錄 ⇒ `claude` 認為這一跑沒有 prompt，rc=1、stdout 全空、逐字
    #   `Error: No deferred tool marker found in the resumed session...Provide a prompt
    #   to continue the conversation.`。修前修後各實測一次（prompt 在後 rc=1／prompt
    #   在前 rc=0），順序由 `ConsoleFreeSpawnTest` 的姊妹鎖釘住。
    # · `creationflags`：見 `guard.NO_WINDOW`。少了它，無人看管的續跑會彈一個視窗。
    # 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：此前這裡沒有 try/except——本函式被無 console 的 pythonw 排程行程呼叫  # noqa: E501
    # （`sys.stderr is None`），`TimeoutExpired`／`FileNotFoundError` 會一路往上炸穿、
    # 整支行程消失，而呼叫端此前已經把狀態塊寫成 `"resumed"`、排程也刪了（謊稱成功、
    # 無法重試）。同 `probe_quota()` 既有的 except 寫法。
    state["window_started_at"] = datetime.now().astimezone().isoformat(timespec="seconds"); state["pct_before"], state["pct_before_at"] = resume_cost.five_hour_reading(quota_gate)  # noqa: E501,E702 — sessionctl D7b／D7c：本窗起點與五小時軸前讀數（各自帶量測時刻）
    try:
        lock = relay_machine.stale_index_lock(_REPO_ROOT, datetime.now().astimezone()); before = relay_machine.git_status_snapshot(_REPO_ROOT); append_log(log, "relay_snapshot_before", **relay_machine.snapshot_log_fields(before, lock)); proc = subprocess.run(route["argv"], capture_output=True, encoding="utf-8", errors="replace", timeout=unattended_authz.RESUME_HARD_WALL_SECONDS, check=False, creationflags=guard.NO_WINDOW, cwd=str(_REPO_ROOT), env={**os.environ, UNATTENDED_ENV: "1", **resume_route.spawn_env()})  # noqa: E501,E702 — v2.1.13 G3：spawn 前快照（判準④ files_changed 差集）；R115 修復 F3：前快照落 resume log（V-c3 半格，不灌 porcelain 全文）；§8-3：快照前先處置陳舊 index.lock（改名可逆）並留痕 round-label-ok；DEF-200-575：timeout 與 env 的 harness 背景等待上限同源（unattended_authz），不再寫死 3600、不再只帶 role_env
    except (OSError, subprocess.SubprocessError) as exc:
        append_log(log, "resume_spawn_failed", strategy=route["strategy"], error=str(exc))
        print(f"❌ 續跑呼叫本身失敗：{exc}", file=sys.stderr); return None  # noqa: E702
    # v2.1.13 G2 批 (b)：spawn 返回後的交接後檢（不依賴模型合作；判準本體住 resume_route，
    # 非 written ⇒ `handback_missing` 事件＋alert loud——痕跡與叫人載體由本檔注入）。
    state["pct_after"], state["pct_after_at"] = resume_cost.five_hour_reading(quota_gate)  # noqa: E501 — sessionctl D7c：spawn 後五小時軸讀數
    after = relay_machine.git_status_snapshot(_REPO_ROOT); state["files_changed"] = relay_machine.files_changed(before, after); state["other_driver"] = relay_machine.other_driver(transcript, spawn_at); state["harness_bg_kill"] = resume_route.harness_bg_kill(proc.stderr)  # noqa: E501,E702 — v2.1.13 G3：spawn 後快照；DEF-200-565：spawn 後逐字稿鏈頭 ≥2＝另有駕駛（判準⓪的取數）；DEF-200-575：harness 停扇出標記落 state（settle_window 叫人時點名成因）
    hbv = resume_route.handback_postcheck(route, spawn_at, state, log, append_log, escalation.alert); state["handback_verdict"] = hbv  # noqa: E501,E702 — v2.1.13 G3
    # 🔴 `err=` 是 R80 補的：此前只記 stdout，而上面那個 argv 缺陷的表現正好是
    # 「rc=1、stdout 全空」⇒ 稽核痕跡看得到「失敗了」卻看不到**為什麼**，我是靠手工
    # 重跑一次才找出原因的。無人看管的那一跑沒有人在看 stderr，它只有這一個家。
    append_log(log, "resumed", rc=proc.returncode, strategy=route["strategy"], handback_path=str(route.get("handback") or ""), handback_written=hbv == "written",  # noqa: E501 — G2 增欄
               bg_ceiling_kill=state["harness_bg_kill"], err=(proc.stderr or "")[:300], out=(proc.stdout or "")[:400])  # noqa: E501 — DEF-200-575：痕跡要分得開「主 agent 沒起來」與「扇出被 harness 停掉」
    print((proc.stdout or "")[:2000])
    return proc.returncode


# 🔴 R84／C3-P4a（三支 abort 分支＋哨兵那一支，同一個病、同一個修法，故只有一份實作）：
# abort 之前**必須先把自己的排程拆掉**。留著它＝一支永遠只會重跑這一段的排程，每個間隔
# 醒來一次、每次都彈一個視窗，而且**沒有任何人會來收**（收拾殘骸的 `gc()` 只認得「逐字稿
# 不見了」那一種孤兒，讀不出任務書的這一種它判不了）。這正是掌舵者看到的「黑框每 15 分鐘
# 閃一次」的**存活條件**：治彈窗的兩層（載具、Principal）都只讓它安靜，只有這一格讓它停。
# 🔴 工作名一律取 `args.task_name`（Action 自己帶進來的那一個），**不可**取
# `state["task_name"]`——走到這裡的定義就是「狀態讀不出來」，那個欄位結構上不可用。
def _abort_and_unregister(log: Path, task_name: str, why: str, event: str, message: str) -> int:
    """自我解除排程後留痕並印訊息；恆回 1（呼叫端一律 `return` 它）。"""
    rc = _schtasks_remove(task_name)
    append_log(log, event, why=why, task_name=task_name, unregister_rc=rc)
    print(f"{message}\n  已自我解除排程 {task_name}（rc={rc}）", file=sys.stderr)
    return 1


def _resume_tick(args) -> int:
    """**schtasks 叫起來的那一支**。第一件事就是留痕——讓「觸發了但失敗」與「沒觸發」分得開。"""
    plan = Path(args.plan or "unknown")
    log = endurance_log_path(plan)
    if (refused := sched_isolation.tick_gate(_REPO_ROOT, "_resume_tick", args.task_name, switch.trace)) is not None: _schtasks_remove(args.task_name); return refused  # noqa: E501,E701,E702 — DES S2 到點首判（沙盒租約過期／主人已死／家已刪 ⇒ 不探測、自拆、rc 10）；刻意在 `woken` 之前：留痕走 job 環境轉送的 TRACE_DIR（`sideeffect_refused`），`woken` 落系統暫存（job 沒有沙盒 TEMP）會把沙盒 sid 洩進真暫存
    append_log(log, "woken", plan=str(plan))
    if not plan.is_file():
        return _abort_and_unregister(log, args.task_name, "任務書不存在", "aborted", f"❌ 任務書不存在：{plan}（地板沒了，無法續跑）")  # noqa: E501
    try:
        text = plan.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:  # M2 第四分形：讀不動 ≠ 沒有狀態塊，走自癒不走解除
        why = READ_FAULT_WHY.format(kind=type(exc).__name__)
        healed = _heal_relay(plan, args, why)
        if healed is None:
            append_log(log, "heal_failed", why=why, **escalation.alert(f"任務書讀不動且自癒失敗（{why}）⇒ 解除排程，喚醒鏈斷線", {"session_id": plan.stem, "plan_path": str(plan), "log_path": str(log)}, loud=True, plan=plan))  # noqa: E501
            return _abort_and_unregister(log, args.task_name, why, "aborted", f"❌ {why}（已桌面告警）")  # noqa: E501
        append_log(log, "selfhealed", why=why, **escalation.alert(f"任務書被砸到讀不動（{why}），已自癒續跑——請查誰在覆寫任務書", healed, loud=True, plan=plan))  # noqa: E501
        text = plan.read_text(encoding="utf-8")  # 自癒剛把它寫回可讀形態
    state = parse_relay(text)
    if state is None:
        why = "狀態塊在但 JSON 壞掉" if has_relay(text) else "任務書裡沒有狀態塊"
        return _abort_and_unregister(log, args.task_name, why, "aborted", f"❌ {why} ⇒ 拒絕動作")  # noqa: E501
    log = Path(state.get("log_path") or log)
    problems = relay_problems(state)
    if problems:
        return _abort_and_unregister(log, args.task_name, "；".join(problems), "aborted", "❌ 狀態塊體檢不過：\n  - " + "\n  - ".join(problems))  # noqa: E501
    # sessionctl WP2（D3）：`-Once` 續航路不經 `sentinel_decide`——探測額度**之前**套同一個判準
    # （命中＝不探測、不 spawn）。
    if (stale := sentinel_relay.handed_over(str(state["session_id"])) or switch.stale_for(Path(str(state.get("transcript") or "")), str(state["session_id"]), datetime.now().astimezone(), project_transcript_dir(_REPO_ROOT))): return switch.settle_superseded(plan, state, stale if "action" in stale else switch.stale_verdict(stale), log, append_log, _schtasks_remove, _write_relay_best_effort, _cleared_credentials())  # noqa: E501,E701

    # DEF-200-516：被叫醒 ≠ 時刻已到（launchd 的 `StartInterval` 會早於 calendar 叫醒本 tick）。
    # reset 還沒到 ⇒ 不探測、不 spawn、不動計數，依 reset 重掛等待（PRD §4.5.10「去等一個事件」）。
    # 閘須在開場留痕之後、探測之前；不得純早退（每條 return 都要處置排程，見 `_TICK_DISPOSALS`）。
    if (early := relay_machine.reset_not_reached(state, datetime.now().astimezone(), RESET_SKEW_SECONDS)) is not None:  # noqa: E501
        due = early.pop("due"); rc, moment = _register_and_record(plan, state, due, RESUME_TICK)  # noqa: E702
        append_log(log, "resume_tick_early", due_at=due.isoformat(), rc=rc, credential=moment, **early)  # noqa: E501
        _alert_on_rearm_failure(state, plan, rc, "等待 reset 重掛失敗"); return rc  # noqa: E702

    if (refused := sched_isolation.tick_gate(_REPO_ROOT, "_resume_tick:probe", args.task_name, switch.trace, transcript=state.get("transcript") or None, exe=args.probe_command)) is not None: _schtasks_remove(args.task_name); return refused  # noqa: E501,E701,E702 — DES S2：探測／續跑（起 `claude`）前再判一次，帶逐字稿與執行檔（真 claude 不得被沙盒目標呼叫）
    if (held := no_main_window.hold_probe_without_main(sys.modules[__name__], args, state, plan, log)) is not None: return held  # noqa: E501,E701 — NMA R3：門關著不探測
    verdict = probe_quota(args.probe_command)
    # DEF-200-266 L4：`text`／`source` 必記（此前只記 rc/kind/open ⇒ 假陰性那次「哪個子字串命中」
    # 量不到）；rc=0 ∧ unknown ⇒ `probe_unclassified` loud alert 附輸出（仍掛回巡邏，不猜）。
    append_log(log, "probed", rc=verdict["rc"], kind=verdict["kind"], quota_open=verdict["open"], text=verdict.get("text", ""), source=verdict.get("source", ""), **escalation.probe_unclassified(verdict, state))  # noqa: E501
    decision = tick_plan(state, verdict, datetime.now().astimezone())
    print(f"探針 rc={verdict['rc']} kind={verdict['kind']} open={verdict['open']}")
    print(f"判定 {decision['action']}：{decision['reason']}")

    if decision["action"] == "stop":
        state["state"] = decision["state"]
        state.update(_cleared_credentials()); _write_relay_best_effort(plan, state)  # noqa: E702
        # 終態要把排程收掉。`-Once` 觸發器不會再響，但留著一支死工作會讓下一個人
        # 用 `Get-ScheduledTask` 查現況時看到一支「還在」的續航工作——而它其實已經
        # 放棄了。本 repo 對「查詢載具給出過期事實」有判例，這裡不留那個坑。
        # 🔴 R81 缺口 A 的另一半（`tick_plan` 的 stop 理由逐字寫著「硬停並**通知人**」／
        # 「只有人去提額才會回來」，而此前的「通知」只是一行 stderr——這一支由 schtasks
        # 以無 console 的 pythonw 起，那一行沒有任何終端收得到）。載體見 `escalation.alert`。
        append_log(log, "stopped", why=decision["reason"], unregister_rc=_schtasks_remove(state["task_name"]), **escalation.alert(decision["reason"], state))  # noqa: E501
        return 1
    if decision["action"] == PATROL_HANDBACK:
        # R-4.5.10-2：不轉終態、不再付費探測，把工作交回**既有**的零成本巡邏。
        # 🔴 排程要換一支：續航排程是 `-Once`（已觸發、不會再響），而哨兵是重複巡邏的
        # 那一支 ⇒ 先收掉這一支續航工作，再走 `_arm_sentinel()` 重新武裝。收不掉時
        # 仍然武裝（多一支死工作比沒有哨兵好，前者可見、後者是永眠）。
        state["state"] = decision["state"]
        # 憑證要跟著清：下一行就把那支續航工作刪掉了，留著它的 NextRunTime 就是讓
        # 查詢載具交出一個過期事實（本 repo 對此有判例）。`patrolling` 不在憑證閘的
        # 射程內（`armed`／`waiting` 才是），所以清空不會反過來造出一筆違規。
        state.update(_cleared_credentials())
        _write_relay_best_effort(plan, state)
        # 🔴 DEF-200-267 F2-①：`_sentinel_tick` 的 probe 分支直接 `return _resume_tick(args)`
        # ⇒ 這裡的 `state["task_name"]` 常是**哨兵自己**。同名時「先拆再武裝」在 launchd 上＝延後
        # bootout 拆掉剛被冪等路徑認證 `state = running` 的接班者（2026-09-05 18:12 實跡）⇒ 同名
        # 不拆只重掛（`arm()` 本就是「確保已武裝」語意：Windows `-Force` 覆蓋、
        # launchd 冪等或 relaunch）。
        inplace = state["task_name"] == sentinel_task_name(str(state.get("session_id") or ""))
        removed = 0 if inplace else _schtasks_remove(state["task_name"])
        # 逐字稿先吃狀態塊記的那一份（哨兵路寫得進去），退回 session id 反查；兩者都拿
        # 不到時**明說**——`_arm_sentinel()` 會對 `None` 拋 AttributeError，而在一支由
        # pythonw 起的無人看管行程裡，那個例外的表徵與「掛回去了」完全相同。
        raw = str(state.get("transcript") or "")
        seen = Path(raw) if raw else resolve_transcript(state.get("session_id") or "")
        # 🔴 命名必須交還給哨兵自己：`sentinel_task_name()` 只在 `--task-name` 是預設值
        # 時才套 `AutoSDD_Sentinel_` 前綴，而本路徑的 `args.task_name` 是**續航**工作的
        # 名字（schtasks Action 帶進來的）⇒ 不歸位的話新武裝的哨兵會掛在續航名下，
        # 而 `sentinel_lifecycle.TASK_PREFIX` 的 GC／`liveness_line()` 正是用那個前綴
        # 篩「哨兵那一種」工作 ⇒ 哨兵對活性檢查隱形＝R80 整晚失明的同一個形狀。
        # 這一行之後 `args.task_name` 不再被讀（移除用的是 state 裡那份，已先取好）。
        args.task_name = DEFAULT_TASK_NAME
        rc = _arm_sentinel(args, seen, plan) if seen is not None else 1
        if seen is None:
            print("❌ 掛回巡邏失敗：定位不到逐字稿 ⇒ 哨兵沒有可讀的檔。"
                  "請人工 `--arm-sentinel --transcript <路徑>`", file=sys.stderr)
        append_log(log, "patrol_handback", why=decision["reason"], transcript=str(seen or ""), unregister_rc=removed, rearm_rc=rc, rearmed_inplace=inplace)  # noqa: E501
        _alert_on_rearm_failure(state, plan, rc, "掛回巡邏失敗")
        return rc
    if decision["action"] == "rearm":
        state["state"] = decision["state"]
        if verdict["kind"] != guard.LIMIT_TRANSIENT:
            state["attempts"] = int(state.get("attempts") or 0) + 1
            state["reset_source"] = "probe-verbatim"
            relay_machine.apply_reset_at(state, (decision["at"] - timedelta(seconds=RESET_SKEW_SECONDS)).isoformat())  # noqa: E501 — R115 修復 F4：歸零邊界＝觀測到 reset_at 變更 round-label-ok
        rc, moment = _register_and_record(plan, state, decision["at"], RESUME_TICK)
        append_log(log, "rearmed", fire_at=decision["at"].isoformat(), credential=moment, attempts=state["attempts"])  # noqa: E501
        _alert_on_rearm_failure(state, plan, rc, "重掛哨兵失敗")
        return rc
    # action == resume。🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：狀態塊必須等 `_run_resume()` 真的跑完（不論成敗）才寫  # noqa: E501
    # ——此前先寫 "resumed"、排程也刪了，才呼叫它；它此前沒有 try/except，中途拋例外時
    # 整支行程消失，卻已經謊稱成功、排程已刪，無法重試。`rc=None` 專屬「沒真的跑成」。
    if state.get("allow_resume"):
        rc = _run_resume(args, state, log); state["state"] = "resume_failed" if (rc is None or state.get("route_strategy") == STRATEGY_REFUSE) else "resumed"  # noqa: E501,E702 — v2.1.13 G3：REFUSE 不得寫成 resumed
        return relay_machine.settle_window(args, state, plan, log, rc)  # noqa: E501 — v2.1.13 G3+G4：接力狀態機＋重掛哨兵
    rc, state["state"] = 0, "resumed"; append_log(log, "quota_back_no_resume")  # noqa: E702 — ⓿ 瘦身（v2.1.13 G3 讓出額度）
    print(f"✅ 額度已恢復。狀態塊記著 allow_resume=false（帶了 --no-allow-resume／{RESUME_OFF_ENV}，或它是 R79 之前武裝的）⇒ 人回來跑：claude -r {state['session_id']}")  # noqa: E501
    state.update(_cleared_credentials())
    _write_relay_best_effort(plan, state)
    _schtasks_remove(state["task_name"])  # noqa: E501 — -Once 已觸發、不會再響（relay 路徑已在 settle_window 內自行處理）
    return rc if rc is not None else 1


# 預防性武裝。與 `_arm_endurance` 的差別是**它不需要任何已觀測的 reset 時刻**：
# 觸發時刻是巡邏間隔（operator 選的常數），而不是一個被猜出來的 reset——所以
# `reset_source` 誠實記成 `operator`、`reset_at` 留空。這一點很重要：`relay_problems()`
# 禁止用猜出來的 reset 武裝，而哨兵**根本沒有在宣稱**任何 reset 時刻。
def _arm_sentinel(args, transcript: Path, plan: Path) -> int:
    """哨兵武裝：註冊一支一次性 schtasks，到點只讀檔（零 token）。"""
    session_id = guard.session_id_of(transcript)
    my_task = sentinel_task_name(session_id, args.task_name)
    # 🔴 INV5（掌舵者 2026-09-05 事故）：單一擁有者——同 session 已有**另一支**排程（跨族：
    # 續跑 job 或別名哨兵）在探測/spawn ⇒ 不武裝第二個 prober（事故當日 20:00~22:54 逐字稿
    # 成對 woken/probed＝雙 job 重複做工）。判準走 `relay_machine.other_owner_for_session`
    # （同名不算衝突：-Force／bootout 皆冪等覆蓋）；`list_jobs` 量不到（None）⇒ fail-open
    # （寧可多一支也不要沒有哨兵）。列舉經唯一提問點 `schedule_backend.select()`。
    jobs = schedule_backend.select().list_jobs("AutoSDD_")
    if jobs is not None and (owner := relay_machine.other_owner_for_session(session_id, jobs, my_task)):  # noqa: E501
        append_log(endurance_log_path(plan), "sentinel_single_owner_deferred", owner=owner, mine=my_task, session_id=session_id)  # noqa: E501
        print(f"ℹ️  INV5 單一擁有者：session {session_id} 已由 {owner} 巡邏/續跑，不重複武裝 {my_task}（擇一擁有，零重複探測）。")  # noqa: E501
        return 0
    # 🔴 R80：`handled_through` 改記「全域最後一次成功 API 回應」，不再記「最後一筆撞線」。
    # 舊寫法的立案理由是「我此刻跑得動武裝指令 ⇒ 額度是通的 ⇒ 既有撞線必然都已解決」——
    # 那句話**是假的**（武裝零 API 呼叫），而它正是哨兵整晚失明的主因。本欄現在只作稽核，
    # 真正的「已處理」判定在 `guard.unhandled_limit_event` 內以復原證據做。
    state = _base_state(session_id, plan, args, "sentinel", sentinel_task_name(session_id, args.task_name))  # noqa: E501
    state.update(transcript=str(transcript), handled_through=guard.latest_success_at(guard.session_transcripts(transcript)) if transcript.is_file() else "")  # noqa: E501
    at = datetime.now().astimezone() + timedelta(seconds=SENTINEL_INTERVAL_SECONDS)
    rc, moment = _register_and_record(plan, state, at, SENTINEL_TICK)
    append_log(endurance_log_path(plan), "sentinel_armed" if rc == 0 else "arm_failed", task=state["task_name"], credential=moment, handled_through=state["handled_through"])  # noqa: E501
    if rc != 0:
        return rc  # 1＝後端失敗；4／2＝DES S2 登記首判拒絕（rc 不被洗成 1，驗收斷言 reason）
    print(schedule_backend.select().credential_line(moment) + "\n"
          f"   哨兵 {state['task_name']}：每 {SENTINEL_INTERVAL_SECONDS}s 醒一次，平時只讀逐字稿＝零 token；只有真的撞線那一次才花一次探測。\n"  # noqa: E501
          f"   已處理到：{state['handled_through'] or '（本 session 尚無撞線事件）'}\n   任務書＋狀態塊：{plan}\n   稽核痕跡：{state['log_path']}（沒觸發＝這個檔不會長大，是可偵測的）")  # noqa: E501
    return 0


# 修2／R-4.5.6-4a（R95；ADR §2.9）：狀態塊讀不出 ≠ 哨兵該死。任務書是單檔雙寫者
# （修1 之後兩個寫者都保 RELAY，但「別人砸掉它」仍是可能輸入），而哨兵是「主 session
# 活著但帳號級撞線」那一格的**唯一**機械物——它自我解除的代價是整格失效（P0）。
# 重建材料＝呼叫端引數（task_name）＋任務書檔名（session id）＋既有 SSOT（逐字稿定位
# 走 resolve_transcript）。state 誠實記 "recovering" 而不是 "armed"：自癒瞬間拿不出
# 排程器憑證，寫 armed 會被 relay_problems 的憑證閘判紅（那道閘是對的）；本巡結尾的
# _register_and_record 會重新武裝並補上真憑證。
def _heal_relay(plan: Path, args, why: str) -> dict | None:
    """以呼叫端引數＋任務書檔名重建最小狀態塊並落盤；重建不了（檔不存在）回 `None`。"""
    if not plan.is_file():
        return None  # 地板沒了：沒有檔可以把狀態塊寫回去 ⇒ 自癒不了，交給解除路徑
    sid = plan.stem.removeprefix(PLAN_PREFIX)
    transcript = resolve_transcript(sid)
    state = _base_state(sid, plan, args, "sentinel", sentinel_task_name(sid, args.task_name))
    state.update(state="recovering", healed_from=why, handled_through="",
                 transcript=str(transcript) if transcript else "")
    try:
        write_relay(plan, state)
    except OSError:
        return None  # M2：IO 層寫不回去＝自癒不了，交給解除路徑（那一支必經 loud alert）
    return state


# 哨兵醒來。**第一件事是留痕**（與 `_resume_tick` 同一條紀律：讓「觸發了但早期失敗」
# 與「根本沒觸發」分得開），第二件事才是讀狀態。
def _sentinel_tick(args) -> int:
    """schtasks 叫起來的巡邏那一支：留痕 → 讀檔判定（讀不出先自癒）→ 四分支。"""
    plan = Path(args.plan or "unknown")
    log = endurance_log_path(plan)
    if (refused := sched_isolation.tick_gate(_REPO_ROOT, "_sentinel_tick", args.task_name, switch.trace)) is not None: _schtasks_remove(args.task_name); return refused  # noqa: E501,E701,E702 — DES S2 到點首判（巡邏只讀檔，exe 不判；探測分支交棒 `_resume_tick`，那裡帶 exe 再判）；在 `sentinel_woken` 之前，理由同 `_resume_tick`
    parkearly.tick(args); sessionctl_takeover.on_patrol(plan.stem.removeprefix(PLAN_PREFIX), log, claude=getattr(args, "probe_command", None), flag_from_tick=getattr(args, "flag_added_by_tick", False))  # noqa: E702,E501 — W6 park 提前恢復探針（tick_gate 之後、sentinel_decide 之前；LOC 餘裕 0 故併一行）；QW §7.6：先於 sentinel_woken（讀上次巡邏）
    append_log(log, "sentinel_woken", plan=str(plan))
    try:
        text, read_fault = (plan.read_text(encoding="utf-8") if plan.is_file() else ""), ""
    except (OSError, ValueError) as exc:  # M2 第四分形（UnicodeDecodeError ⊂ ValueError）
        text, read_fault = "", READ_FAULT_WHY.format(kind=type(exc).__name__)
    state = parse_relay(text)
    # 修2：四種讀不出分形（比照 `_resume_tick`）——事故當晚痕跡同形，驗屍只能靠推理。
    fault = (read_fault or ("" if state is not None else
             "任務書不存在" if not plan.is_file() else
             "狀態塊在但 JSON 壞掉" if has_relay(text) else "任務書裡沒有狀態塊"))
    problems = [fault] if fault else relay_problems(state)
    if problems:
        why = "；".join(problems)
        state = _heal_relay(plan, args, why)
        if state is None:
            # R-4.5.6-4b：解除必經桌面級告警——launchd／schtasks job 的 stderr 沒有人收，
            # 事故當晚那一行「已自我解除」正是寫給了不存在的讀者。
            append_log(log, "sentinel_heal_failed", why=why, **escalation.alert(f"哨兵狀態塊讀不出來且自癒失敗（{why}）⇒ 解除巡邏，喚醒鏈斷線", {"session_id": plan.stem, "plan_path": str(plan), "log_path": str(log)}, loud=True, plan=plan))  # noqa: E501
            return _abort_and_unregister(log, args.task_name, why, "sentinel_aborted",
                                         f"❌ 哨兵拒絕動作：{why}（已桌面告警）")
        append_log(log, "sentinel_selfhealed", why=why, **escalation.alert(f"哨兵狀態塊被砸（{why}），已自癒續巡——請查誰在覆寫任務書", state, loud=True, plan=plan))  # noqa: E501
    log = Path(state.get("log_path") or log)
    transcript = Path(str(state.get("transcript") or ""))
    now = datetime.now().astimezone()
    # 逐字稿不見了＝哨兵瞎了。刻意 fail-loud＋自我解除，而不是靜默當成「工作結束」
    # ——後者會讓一個瞎掉的哨兵與一個正常下班的哨兵留下完全相同的痕跡。
    # 🔴 R80 P0 修復點（哨兵整晚失明的那一格）。三處都換掉，理由全文在
    # `context_budget_guard.unhandled_limit_event` 上方那段：
    #  · 事件來源 `latest_limit_event` → `unhandled_limit_event`：前者只看**主逐字稿的
    #    最後一筆**，本次事故裡那一筆是 `quota_spend`，把更早、仍未解決的 `quota_session`
    #    整個蓋掉；後者掃主檔＋subagent，並以「全域復原證據」判未處理（實測假陽性 0.0%）。
    #  · `handled_through` 傳 `""`：那個欄位的立案理由（「我跑得動武裝指令 ⇒ 額度是通的」）
    #    **是假的**——武裝是零 API 呼叫的本機 subprocess。實證它把撞線後兩分鐘就標成已解決。
    #    「已處理」現在由復原證據判定，不再由一個推論判定。欄位保留只作稽核用。
    #  · 閒置秒數改用**全 session 最新**時刻（DEF-200-560 起是對話記錄，原為檔案 mtime——harness 的
    #    housekeeping 把 mtime 蓋成永遠活著）：扇出時主逐字稿可能很久沒被寫，只看它會把
    #    正在狂跑的 session 誤判成閒置，而閒置到門檻就會自我解除。
    # 🔴 R81 缺口 B：`event` 此前是內嵌實參、用完即棄，於是「哪一個 workflow run、哪幾個
    # agent 被這次撞線打死」這件**寫在磁碟上、讀檔即知、成本為零**的事從來沒有被記下來。
    # 記在這裡而不是各分支內，是因為三支會反應撞線的分支（arm_reset／probe／escalate）
    # 都要記——R80 四次撞線裡有三次走的是前兩支，只在 escalate 記等於漏掉主要情境。
    # 🔴 R82／HELM-01：`transcript.is_file()` 為 False 時此前硬編 `escalate`（＝叫人）。
    # 現在它只是把 `idle` 傳成 `None`，由 `sentinel_decide` 判成靜默 `disarm`——**唯一**
    # 還會叫人的路徑是「有未處理撞線」那三支，而敲不敲桌面再由扇出死者數決定（見
    # `escalation.alert` 的三層）。扇出快照提前到判定之前算，因為死者數現在是叫人的門檻。
    # 🔴 PRD §4.5.7／§4.5.8（v2.1.6／v2.1.7）：`snapshot_fanout()` 已由 `patrol_housekeeping()`
    # 取代呼叫——同一個字典，多帶了「主控閒置＋prepare 帶預防性提醒」與「武裝狀態漂移
    # 自癒」兩件事的稽核欄位。改在這裡接線是刻意的：這是**唯一**每次巡邏都會執行、且此刻
    # `state`／`now` 兩者皆已就緒的地方；三件事的實作全部住在 `quota_escalation.py`
    # （`tools/session_resume_planner.py` 本檔 loc 預算餘裕為 0，見 `check_loc_budget.py`
    # 的 `guardrail_cli` tier——新邏輯放不進本檔，只能在既有呼叫點換一個更胖的被呼叫端）。
    event = sentinel_relay.on_patrol_event(str(state.get("session_id") or ""), guard.unhandled_limit_event(transcript) if transcript.is_file() else None, transcript)  # noqa: E501 — REQ-CTL-67～69
    fan = escalation.patrol_housekeeping(transcript, event, now, state, SENTINEL_INTERVAL_SECONDS, SENTINEL_TICK, log, rule=lambda at: ruling_io.cached(now=at).ruling)  # noqa: E501 — QVD C15：判決注入（零 token 巡邏：只讀快取）
    idle, grace = transcript_activity.conversation_view(transcript, now); driver = transcript_activity.live_driver(transcript, now, event) if event else None  # noqa: E501,E702 — DEF-200-560／562；DEF-200-564：撞線事件之後另一駕駛（一個巡邏間隔內仍在動）
    early = sentinel_early.look(state, sid := state.get("session_id") or "", transcript, event, now)  # noqa: E501 — OI-20261225-002：須在讀 halt 標記之前（本步可能作廢它）
    halt = ruling_io.sentinel_halt(sid, transcript, now)  # noqa: E501 — QVD C11：讀判決（HALT_WEEKLY／PARK／無人 WAIT_RESET 維持等待）
    decision = sentinel_decide(event, "", idle, now, halt=halt, superseded_by=sentinel_lifecycle.superseding_session(transcript.parent if transcript.is_file() else project_transcript_dir(_REPO_ROOT), sid, halt), grace=grace, driver=driver, stale=sentinel_relay.handed_over(sid) or switch.stale_for(transcript, sid, now, project_transcript_dir(_REPO_ROOT)), park=sessionctl_park.read_marker(sid)); decision = sentinel_early.revise(decision, early and not driver, idle, now, SENTINEL_INTERVAL_SECONDS, state)  # noqa: E501,E702
    append_log(log, "sentinel_decided", action=decision["action"], reason=decision["reason"], grace_note_at=(grace or {}).get("timestamp", ""), conversation_idle_seconds=idle, driver_after=driver, anchor={"timestamp": event["timestamp"], "source": "limit_event"} if event else None, plan_in_temp=plan.parent.resolve() == Path(tempfile.gettempdir()).resolve(), **fan)  # noqa: E501 — DEF-200-566：修前武裝的哨兵任務書仍在系統暫存 ⇒ 痕跡出聲（不自動搬）
    print(f"哨兵判定 {decision['action']}：{decision['reason']}")
    if decision.get("state") == "superseded": return switch.settle_superseded(plan, state, decision, log, append_log, _schtasks_remove, _write_relay_best_effort, _cleared_credentials())  # noqa: E501,E701 — sessionctl WP2（D3）：過期 session 不續跑、自我解除
    if decision["action"] == "probe":
        # 🔴 交棒給既有的續航機器，不另寫一份：`--resume-tick` 已經有探測、`tick_plan`
        # 判定、重排／硬停、終態收掉排程的完整實作。它重排時掛的是 `--resume-tick`，
        # 那正確——一旦進入「等額度」模式，醒來就該探測而不是巡邏。
        _write_relay_best_effort(plan, state)  # 接手者重讀檔案；不寫回就忘了提早續跑幾次
        return _resume_tick(args)
    if decision["action"] in ("disarm", "escalate"):
        # 🔴 R81 缺口 A：兩支終態的差別**不是**要不要排程（兩支都不排），而是**要不要
        # 叫人**——`disarm` 是工作做完了正常下班，`escalate` 是「只有人做得到的事」。
        # 此前兩者的差別只有一行沒有人收得到的 stderr ⇒ 痕跡上完全同形。
        # 🔴 R82：`if loud else {}` 換成把 `loud` 傳進去——不吵的那一支現在有事情要做
        # （收掉自己的任務書殘骸，見 `escalation.gc_plans`），而「什麼都不做」正是
        # `%TEMP%` 累積 26 份任務書的原因。`**fan` 把扇出死者數帶進叫人的門檻。
        loud = decision["action"] == "escalate"
        state.update(state="abandoned" if loud else "disarmed", **_cleared_credentials())
        _write_relay_best_effort(plan, state)
        cleared = bool(decision.get("clear_halt") and sentinel_lifecycle.clear_halt_marker(sid))
        rc = _schtasks_remove(state["task_name"])
        told = escalation.alert(decision["reason"], state, loud=loud, plan=plan, **fan)
        append_log(log, "sentinel_" + decision["action"], unregister_rc=rc, why=decision["reason"], cleared_halt=cleared, **told)  # noqa: E501
        return 1 if loud else rc
    if decision["action"] == "arm_reset":
        relay_machine.apply_reset_at(state, decision["reset_at"].isoformat()); state.update(state="waiting", reset_source=decision["reset_source"])  # noqa: E501,E702 — R115 修復 F4：歸零邊界（同 _resume_tick rearm 分支） round-label-ok
    rc, moment = _register_and_record(plan, state, decision["at"], SENTINEL_TICK)
    append_log(log, "sentinel_rearmed", action=decision["action"], fire_at=decision["at"].isoformat(), credential=moment)  # noqa: E501
    _alert_on_rearm_failure(state, plan, rc, "哨兵重掛失敗")
    return rc


def main(argv: list[str]) -> int:
    # 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：`.env` 裡的 `AUTOSDD_RESUME_OFF`（與其他 `ENV_SPEC` 逃生口）必須在  # noqa: E501
    # `build_parser()` 之前套用——`--allow-resume` 的預設值是
    # `os.environ.get(RESUME_OFF_ENV) is None`，在 `add_argument()` 呼叫的那一刻就
    # 求值。同 hook `main()` 既有的前置填充（`.claude/hooks/context_budget_guard.py`），
    # 缺席才填、真環境變數仍然贏。
    quota_gate.apply_env_defaults(os.environ)
    # R16 啟動自檢（H6／H7；見 quota_boot_check.py 檔頭 WHY 落點）：越界即拒絕。
    if (r16 := quota_boot_check.validate_dynamic_pacing_invariants(
            quota_gate, SENTINEL_INTERVAL_SECONDS)):
        print("❌ R16 啟動自檢失敗：\n" + "\n".join(r16), file=sys.stderr)
        return 2
    args = build_parser().parse_args(endurance_env.apply_job_env_or_exit(argv))  # DES S2 job-env

    # 🔴 M-01（DEF-200-272）：排程器叫起的 tick 行程結構上沒有 AUTOSDD_UNATTENDED
    # （launchd plist EnvironmentVariables 只帶 PATH／schtasks -Once 同），於是 INV1 零付費
    # 探針（probe_quota 的 os.environ.get(UNATTENDED_ENV) 分支）與 INV4 no_progress_limit()
    # 夾 1 在**真喚醒路徑**上是死碼：免費端點答不出時 fall-through 到付費 claude -p、
    # no_progress 讀 env override 而非夾 1。tick＝排程自動路徑、無人看管本行程 ⇒ 在此把旗標
    # 補上。
    # 🔴 R11X（本輪對抗式稽核破洞）：此前用 `setdefault`（缺席才填）——若行程環境進來時
    # 已經帶著 `AUTOSDD_UNATTENDED=""`（鍵存在但空字串，例如上游 wrapper script 誤寫／
    # 殘留 shell profile），`setdefault` 不會覆寫，讀取端的真值測試又把空字串判成假 ⇒
    # INV1／INV4 兩道安全煞車同時失效。`main()` 分派 `--sentinel-tick`/`--resume-tick`
    # 這一刻本身就是「現在確定進入無人模式」的權威宣告，不該被任何預先存在、可能是
    # 殘留／誤寫的舊值蓋過 ⇒ 改成無條件強制設定。互動 --probe-quota 不經此分支 ⇒ 射程
    # 不外溢（付費探針仍為互動 session 保留）。
    if args.sentinel_tick or args.resume_tick:
        args.flag_added_by_tick = not os.environ.get(UNATTENDED_ENV); os.environ[UNATTENDED_ENV] = "1"  # noqa: E702,E501 — 先記「旗是不是自己補的」（OI-20261223-017：只有自己補的才准接手開窗）
    if args.sentinel_tick: return __import__("lib.sessionctl.crashguard", fromlist=["_"]).planner_tick("sentinel-tick", args, sys.modules[__name__])  # noqa: E501,E701 — WP-SW REQ-CTL-50：排程入口崩潰護欄（判準全在 crashguard，惰性 import 不佔 LOC）
    if args.resume_tick: return __import__("lib.sessionctl.crashguard", fromlist=["_"]).planner_tick("resume-tick", args, sys.modules[__name__])  # noqa: E501,E701
    if args.reconcile: return quota_reconcile.cli(args.reconcile, args.reconcile_at)  # noqa: E701,E501
    if args.probe_quota:
        if (refused := sched_isolation.tick_gate(_REPO_ROOT, "main:probe_quota", None, switch.trace, exe=args.probe_command)) is not None: return refused  # noqa: E501,E701 — DES S2：互動動詞同樣不得由沙盒工具副本呼叫真 `claude`
        verdict = probe_quota(args.probe_command)
        print(f"quota_open={verdict['open']}  kind={verdict['kind']}  rc={verdict['rc']}")
        print(verdict["text"][:600])
        return 0 if verdict["open"] else 1
    # 🔴 R84／SA-02：內容由 `tools/lib/quota_gate.py` 產（判讀與渲染同一個家），本檔只當
    # 人機入口。放在最前面那幾道之後、逐字稿解析之前：它**不需要逐字稿**，掛在需要逐字稿
    # 的路徑上會讓「這台機器上找不到 session」變成查不到額度（同 --check-autocompact 的理由）。
    if args.pace:  # QVD §9／C3：區塊抽到 ruling_io（首行＝QUOTA_VERDICT= 判決行）
        return ruling_io.pace_block(args, sys.modules[__name__])

    # 這三個模式不需要逐字稿，先處理（否則在找不到 session 的機器上連查姿態都做不到）。
    if args.check_autocompact:
        posture = endurance_env.autocompact_posture(guard); print(endurance_env.autocompact_report(posture, guard), end="")  # noqa: E501,E702 — ⓿：搬 endurance_env，guard 注入
        return 0 if posture["effective"] else 1
    if args.verify_schtasks and not args.register_schtasks: return _schtasks_verify(args.task_name)  # noqa: E701,E501
    if args.remove_schtasks:
        return _schtasks_remove(args.task_name)

    transcript, source = resolve_transcript_source(args.session_id, args.transcript)
    if transcript is None and args.arm_sentinel and args.transcript:
        # 🔴 唯一一個「路徑還不存在也接受」的入口，而且理由是結構性的：哨兵由
        # SessionStart 武裝，而那一刻逐字稿檔案往往還沒被建立出來。它不做量測、
        # 只把路徑記進狀態塊供巡邏時讀 ⇒ 綁錯 session 的風險為零（路徑是 harness
        # 在 payload 裡給的）。其餘入口一律維持 fail-loud。
        transcript = Path(args.transcript)
    if transcript is None:
        print(f"❌ 找不到逐字稿。依序試過：--transcript / --session-id / 環境變數 CLAUDE_CODE_SESSION_ID / {project_transcript_dir(_REPO_ROOT)} 下最後修改的 *.jsonl。\n   fail-loud 是刻意的：定位不到 session 時產出的任務書會綁錯 session id，而那個 id 正是重啟指令唯一的參數。", file=sys.stderr)  # noqa: E501
        return 1

    data = measure(transcript)

    if args.check:
        print(endurance_env.unattended_outcome_banner(), end="")  # noqa: E501 — FIX3(b)：無人續跑停下未讀結局，開頭主動印
        print(harness_feed.session_line(source, data["session_id"]))  # DEF-200-431：這份數字是誰的
        print(endurance_env.check_report(data, guard), end="")
        # D32-4／D32b-3：harness 旁註（分子交叉比對，或未採用時的 reason）一份判準
        # 給 CLI 與 hook 共用，見 `harness_feed.check_lines()`。
        for line in harness_feed.check_lines(data):
            print(line)
        # D23（SD-07）：本 sid 的 halt 標記未過期時多印一行，同 --pace 分支的短路邏輯
        # （純讀標記，不打 API）；先過 `_halt_marker_probe_path()` 的唯讀存在性檢查，
        # 標記真的在才呼叫會建目錄的 `read_halt_marker()`（見該函式 WHY）。單行 if
        # 沿用本檔 guardrail_cli tier 餘裕為 0 的既有慣例。
        if (halted := ruling_io.check_halted_line(data["session_id"], datetime.now().astimezone())): print(halted)  # noqa: E501,E701 — QVD C3：halted 行只在 HALT_WEEKLY 且同帳號標記
        print(session_brief.sdd_fsm_line())  # Q1 外驗證據：SDD FSM 現況（原值，不判阻斷）
        if (liveness := sentinel_lifecycle.liveness_line(data["session_id"])):  # 修3：同 --pace
            print(liveness, file=sys.stderr)
        if args.print_schtasks:
            print(
                "ℹ️  --check 不寫檔，故不印 schtasks 指令：那段指令要引用任務書的路徑，"
                "而任務書還沒產生。拿掉 --check 再跑一次。",
                file=sys.stderr,
            )
        return 0

    out = Path(args.out) if args.out else (
        endurance_env.plan_dir() / f"{PLAN_PREFIX}{data['session_id']}.md"
    )
    now = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
    try:
        # 修1／R-4.5.6-3 單檔雙寫者禁令（R95；ADR §2.9）：骨架重寫前先搶救既有 RELAY
        # 狀態塊、寫完骨架原樣回填。halt 動作的 plan_writer 走的就是這條預設路——
        # 2026-08-16 00:42 它整檔覆寫任務書砸掉哨兵狀態塊（事故時間線＝Resume 證據檔 §L-4）。
        relic = parse_relay(out.read_text(encoding="utf-8")) if out.is_file() else None
        out.parent.mkdir(parents=True, exist_ok=True)
        steps = relay_machine.handback_next_steps(data["session_id"]) if args.arm_sentinel or args.arm_endurance else ""  # noqa: E501 — DEF-200-567：武裝時把同 sid handback 的「下一步指令」填進 §3
        out.write_text(render_plan(data, now, steps), encoding="utf-8", newline="\n")
        if relic is not None:
            write_relay(out, relic)
    except (OSError, ValueError) as exc:
        # M2：relic 讀取的 UnicodeDecodeError ⊂ ValueError，修前直接 traceback 出場。
        print(f"❌ 任務書寫檔失敗：{out}（{exc}）", file=sys.stderr)
        return 1

    print(f"✅ 可重啟點任務書骨架已寫到：{out}")
    print("   🔴 帶 TODO: 的欄位本工具不代填——它不知道你驗過什麼。")
    print(f"   重啟指令（可直接複製）：claude -r {data['session_id']}")
    print(f"   {harness_feed.session_line(source, data['session_id'])}")  # DEF-200-431
    # 兩條武裝路的差別在被呼叫的那個函式，不在這個分派——合成一句是為了騰出 LOC
    # 餘裕（本檔 `guardrail_cli` tier 上限 750，門檻一格都沒有調高），語意不變：
    # `--arm-sentinel` 仍優先於 `--arm-endurance`。
    if args.arm_sentinel or args.arm_endurance:
        print()
        rc = (_arm_sentinel if args.arm_sentinel else _arm_endurance)(args, transcript, out)
        if rc == 0 and not steps: print(f"⚠️ 任務書 §3 仍是 TODO（沒有可用的 handback「下一步指令」）⇒ 喚醒窗只能靠 prompt 指引去讀 handback 與記憶檔〈可重啟點〉；有空先填：{out}")  # noqa: E501,E701 — DEF-200-567：憑證旁出聲
        return rc
    # 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：per-session 命名（同 `_arm_endurance`）——兩條路共用同一個算法，讓  # noqa: E501
    # `--print-schtasks-command` 印出的指令與 `--register-schtasks` 真的註冊的是同一份。
    if args.print_schtasks or args.register_schtasks:
        task = resume_task_name(data["session_id"], args.task_name)
        # 🔴 M-13：INV5 在此先查一站（與 `_arm_endurance` 共用同一個判準函式，不重寫第二份）；
        # `_register_and_record` 內另有同款一站（衝突回 DEFERRED_CREDENTIAL），走到時此站已先擋。
        # DEF-200-231①：INV5 先於時刻解析——同 session 已有排程時，結局不因解不出而改變。
        if args.register_schtasks and relay_machine.single_owner_conflict(data["session_id"], task, out):  # noqa: E501
            print(f"ℹ️  INV5 單一擁有者：session {data['session_id']} 已由其他排程巡邏/續跑，不重複武裝（擇一擁有，零重複探測）。")  # noqa: E501
            return 0
        # 🔴 DEF-200-231①：印出的與真註冊的共用同一個觸發時刻（`--at` 缺席 ⇒ 只取實測）。
        at_expr, at, refusal = session_brief.schtasks_trigger(args.at, quota_gate, skew_seconds=RESET_SKEW_SECONDS, snapshot=lambda at: ruling_io.cached(data["session_id"], now=at))  # noqa: E501 — QVD C10：時刻取判決
        if at_expr is None: print(refusal, file=sys.stderr); return 1  # noqa: E701,E702
        if args.print_schtasks: print("\n" + schtasks_command(str(out), task, at_expr=at_expr, observed=args.at is None), end="")  # noqa: E701,E501
        if args.register_schtasks:
            print()
            state = relay_machine.manual_state(data["session_id"], out, args, task, transcript, at)
            rc, moment = _register_and_record(out, state, at, RESUME_TICK, at_expr)
            if rc != 0: return rc  # noqa: E701 — 同上
            print(schedule_backend.select().credential_line(moment))
            print("   ℹ️  醒來那一跑" + (("會自動續跑。" if not unattended_authz.headless_autostart_refusal() else "不起無人視窗，只巡邏與留交接。") if args.allow_resume else "只探測＋留痕。"))  # noqa: E501
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
