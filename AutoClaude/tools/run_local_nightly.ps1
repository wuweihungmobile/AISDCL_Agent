<#
.SYNOPSIS
本地 nightly 排程腳本（SD_09 觀察期 #1/#2/#3 採集）

.DESCRIPTION
取代 GitHub Actions nightly cron job，於本地依序執行（7 stage）：
  - local_ci_gate 全套 + 根層 unittest（Stage L）
                                          — R9：push 空窗期每日全套訊號；本輪起同 stage
                                            內另跑 <monorepo>/tools/run_root_unittests.py
  - mutation-test (Docker / Linux mutmut) — 觀察期 #1（Docker 解 Windows 限制）
  - pg-e2e-nightly + AC4 collector        — 觀察期 #2（R9 含 PG contract；R10 recall rc [ref]）
  - perf-baseline-nightly                  — 補強信號；成敗看同機 A/B 閘（ADR-SD08-003 §2.10）
  - drift_log 被動掃描                     — 觀察期 #3
  - observability-snapshot                 — D-16 30 天取證
  - sdd-fsm-chaos                          — R10：Rule 9.9.4 本地補償（CI 停擺期間）
  - nightly-anchor-refresh                 — DEF-200-506：ONBOARDING §7 表③ 機械回填，寫回工作樹、須隨 commit 收

反向去向帳目（R59 DEF-101-517 補齊 — 本檔此前只列自己有什麼，從不記自己缺什麼）：
  mac 側 run_local_nightly.sh 的四 stage 早在 R11 就補了「七軌去向帳目」，逐軌交代
  哪幾軌它刻意不跑、由誰承載。**反方向從來沒有對應帳目**，而 ONBOARDING.md §8 又把
  兩平台框成「Windows 深度版完整可用／macOS 刻意非對等的薄聚合器」——在下列三項上
  方向其實是**相反**的（R59 逐項實測確認本檔對三者皆零呼叫）：
  1. **平台 smoke**：mac 的 [1/5] 每日自動跑 tools/macos_smoke_local.sh；Windows 對等物
     tools/windows_smoke_local.ps1 存在（PASS=12），**本檔對它零呼叫**（下述刻意解耦）。
     這是三項中最要緊的一項——該腳本正是 DEF-101-139 為「雲端 CI 帳務停擺」而生的
     Windows 側執行級補償控制。
     ⚠️ **R60 訂正（DEF-101-529）**：本段原寫「只能手動觸發／沒有自動觸發器就等於
     『補償控制自己沒有心跳』」——該敘述自 R60 起不再成立。現由
     tools/install_windows_nightly.ps1 註冊的**獨立 schtasks 任務**
     AutoClaude_WindowsSmoke 觸發（設計意圖：smoke 排在本檔 nightly **之前**，
     因為 smoke 是便宜的 tripwire〔R73 實測 88 秒〕、nightly 是深度回歸〔R73 實測
     5 分 38 秒〕；機器當晚只醒一小段時間時先跑完便宜那支才有意義）。
     🔴 **R73 訂正（DEF-101-779）**：本段原本寫死「每日 01:00／nightly 02:00 之前
     一小時」，兩個時刻都與實況不符（實測 smoke 23:30、nightly 22:30，順序還相反）。
     **時刻一律現查**，不要相信任何文件裡的數字：
       Get-ScheduledTask | Where-Object TaskName -like 'AutoClaude*' | Get-ScheduledTaskInfo
     觸發時刻現由 install_windows_nightly.ps1 的 -NightlyAt／-SmokeAt 參數決定。
     心跳查詢走
     Get-ScheduledTaskInfo，該安裝腳本的 -Status 對任務缺席回 exit 1。
     **「本檔零呼叫」這半句仍為真且刻意保留**：兩者解耦，smoke 的心跳由它自己的
     排程任務負責，不寄生在本檔上——理由見下方第 3 項後那段「為何補的是既有 stage
     內的第二道檢查」（動 stage 會連帶動到 summary 契約與 dev_start.py 的跨檔字面鎖）。
  2. **根層 unittest**：mac 的 [2/5] 每日跑 tools/run_root_unittests.py。
     ✅ **本輪起本檔亦跑**（R77-04）：掛在 Stage L 內（見該 stage 上方註解），與
     local_ci_gate.ps1 並列為該 stage 的第二道檢查，兩道 rc 各自留證、合併時真失敗
     優先於 WARN。本項自此**不再是缺口**。
     本檔的 local-ci-gate stage 另跑 AutoClaude/tools/local_ci_gate.ps1，範圍是
     pytest + check_loc_budget + lint-imports（**皆 AutoClaude scope**），不含根層 tools/tests
     ——這正是為什麼根層那批跨平台靜態掃描器需要第二道呼叫、而不是靠 gate 順帶。
  3. **SDD 完整閘門**：mac 的 [4/5] 每日跑 AISDLC_SDD/scripts/ci-gate.sh 雙軌全套；
     本檔只有 sdd-fsm-chaos（chaos 子集），不含 v0.01/LATEST 雙軌 pytest 與 10 道 lint 硬閘。
     ❌ 仍是缺口，本輪未補（第 1 項的 smoke 解耦亦刻意維持）。
  **為何補的是「既有 stage 內的第二道檢查」而不是第 8 個 stage**（DEF-101-517 的處置
  決定，非無謂延後）：新增 stage 需同步改動 summary 行、summary JSON、exit-decision
  清單與 Format-Rc 標籤共四處，而其中 summary 行被 tools/dev_start.py 的心跳哨兵以
  **跨檔字面正則**解析（見 DEF-101-263②／R25 的跨檔字面鎖）；掛進 Stage L 則四處全部
  不動。代價已明說：兩道檢查共用一個 summary 欄位，故 stage 內必須逐道印 rc。
  （DEF-200-506 起的 nightly-anchor 例外自成 stage：它寫回工作樹、失敗原因與回歸無關；
  四處同步點已照做，dev_start 的 END exit decision 正則對新標籤免改。）
  🔴 **R73 補記**（此段當初被列 backlog 的第二個前提，其失效紀錄保留供追溯）：
  「要等到半夜才知道排程結果」已不成立——`Start-ScheduledTask` 可隨選觸發並取得
  排程環境下的真實結果（R73 實測 smoke 88 秒完成、rc=0）。

容器策略：優先沿用既有 autoclaude_pg；若不存在才新建臨時 container。
既有 container 不在 Cleanup 中拆除。

對應 monorepo 根層 .github/workflows/autoclaude-ci.yml jobs，輸出與 CI artifact 同格式：
  .mutation_history.jsonl / .mutation_baseline.toml / mutation_backlog_token_guard.md
  .ac4_history.jsonl / .ac4_junit.xml
  perf_results.json / perf_regression_comment.md

執行紀錄寫入 logs/nightly_YYYY-MM-DD_HHMMSS.log（每次 run 獨立檔），
並 copy 至 logs/nightly_latest.log 供 retrieve；100% UTF-8 編碼。
Stage 失敗不中斷後續 stage（與 CI continue-on-error: true 一致）。

.NOTES
排程：由 tools/install_windows_nightly.ps1 建立（時刻走 -NightlyAt 參數）。等價的手動形態：
  schtasks /create /SC DAILY /ST <HH:mm> /TN "AutoClaude_Nightly" `
  /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -File <repo>\tools\run_local_nightly.ps1"
🔴 R73（DEF-101-779）：本行原本寫死 /ST 02:00，與實況（22:30）不符。現行時刻一律現查
  `Get-ScheduledTask -TaskName AutoClaude_Nightly | Get-ScheduledTaskInfo`，不要相信本段數字。
🔴 排程後務必執行（elevated）：tools/fix_nightly_catchup.ps1
  schtasks.exe /create 建出的任務預設 WakeToRun=false + StartWhenAvailable=false，
  機器睡眠/休眠或關機時排程到點不喚醒、不補跑 → 觀察期 idle 漏跑（improving_102）。
  fix_nightly_catchup.ps1 啟用「喚醒啟動 WakeToRun + 開機補跑 StartWhenAvailable +
  電池不擋」三項；若睡眠仍漏跑，依該腳本提示用 powercfg 開啟電源計畫的喚醒計時器。
觀察期完成日：mutation #1 → 2026-06-01；AC4 #2 → 2026-06-02；drift #3 → 2026-06-17。

SD_09 W0 zero-trust audit 修復清單（2026-05-20）：
  P0-1  mutation-test 透過 tools/run_mutmut_in_docker.sh 執行，避免 here-string 截斷
        + 強制驗證 log 含 mutmut 統計或標記失敗
  P0-3  所有 native command 輸出走 Out-File -Encoding utf8（不再用 *>> 預設 UTF-16）
  P1-1  log 檔名含 RunId（HHMMSS）+ logs/nightly_latest.log pointer
  P1-2  Stopwatch 改 'hh\:mm\:ss\.fff' + stage 失敗主動 log ERROR
  P1-3  AC4 collector 真實門檻（外移至 tools/ac4_nightly_collector.py）
  P1-4  alembic 預設用 sync DSN；asyncpg DSN 改成 stage 內 lazy 設
#>

# ── CLI 契約：param 宣告（DEF-101-810）────────────────────────────────────────
# 本檔在本輪之前**沒有任何頂層 param()**（第一個 param( 落在 Add-LogLineSafe 函式內），
# 於是 PowerShell 把使用者打的任何旗標整批丟進 $args 靜默丟棄，整支 7-stage nightly
# 照跑到底——會搶去重 Mutex、動 Docker、寫進 nightly_latest.log 心跳，讓一次「查說明」
# 被下游哨兵（tools/dev_start.py 的心跳三態）記成一輪真的 nightly。mac 側對等物
# run_local_nightly.sh 自 R67 起就有 print_usage()＋case 關卡（DEF-101-652），本檔是
# 雙平台不對稱剩下的那一邊。
# param 依 PowerShell 文法必須是腳本第一個**述句**（其前只能有註解／#Requires），
# 故宣告放這裡、關卡本體放在下方 console UTF-8 設定之後——用法文字含繁中，在 cp950
# 主控台下若先印再設編碼會直接輸出亂碼（同本檔 P0-C 修復要解的那個問題）。
# 關卡與第一個**磁碟／跨行程**副作用（Mutex 取得、logs 目錄與 log 檔建立）之間
# 沒有任何其他述句，此順序由 tests/tools/test_run_local_nightly_static.py 的
# CLI 契約鎖釘住。
param([switch]$Help)

$ErrorActionPreference = 'Continue'
# SD_09 W3 Round 3 audit P2-2 修復：啟用 StrictMode 防止未定義變數 / 屬性錯誤靜默通過。
# 採用 3.0（涵蓋未初始化變數 + 不存在屬性 + 函數參數錯誤）；Latest 對 here-string / array
# 索引過於嚴格，risk 破壞既有正常 stage 流程。
Set-StrictMode -Version 3.0
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# SD_09 W0 二次 audit P0-C 修復：強制 console + Python 子程序統一 UTF-8
# 解決：Python sys.stdout 在 PS pipeline 下用 cp950 編碼 → Out-String 解 → 繁體中文破壞
# （例：「比對結果」→ "��ﵲ�G�G"；「跳過 seed」→ "���L seed"）
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

# ── CLI 契約：關卡本體（DEF-101-810；WHY 見上方 param 宣告處）──────────────────
# 形狀刻意與 run_local_nightly.sh 的 print_usage()／case 關卡同構：
#   -Help（PowerShell 對開關做前綴比對 ⇒ --help／-h 同樣命中）→ 印用法、rc=0、零 stage
#   其餘任何引數（未綁定者一律落進 $args）→ 逐字指名、印用法、rc=2、零 stage
#   無引數 → 照常往下跑（鑑別力對照組：關卡不得把排程路徑一起擋掉）
$NIGHTLY_USAGE = @'
用法：powershell.exe -NoProfile -ExecutionPolicy Bypass -File AutoClaude\tools\run_local_nightly.ps1 [-Help]

  （無參數）   排程／正常模式：依序跑 7 stage
               local_ci_gate（含根層 unittest）／mutation／pg-e2e／perf／drift／obs／sdd-fsm-chaos／nightly-anchor
  -Help        印本說明後結束，不執行任何 stage（--help、-h 亦可）

本腳本不接受其他任何引數（打錯的旗標一律 rc=2，不會被靜默丟棄後照跑）。
log：AutoClaude/logs/nightly_<日期>_<時分秒>.log；latest 指標／心跳：AutoClaude/logs/nightly_latest.log
排程：tools\install_windows_nightly.ps1（觸發時刻一律現查 Get-ScheduledTaskInfo，勿相信文件內的數字）
Exit：0＝無失敗 stage；1＝任一 stage 失敗；2＝用法錯誤
'@
if ($Help) {
  Write-Output $NIGHTLY_USAGE
  exit 0
}
if ($args.Count -gt 0) {
  [Console]::Error.WriteLine("UNKNOWN-ARG 未知或多餘的引數：" + ($args -join ' '))
  [Console]::Error.WriteLine($NIGHTLY_USAGE)
  exit 2
}

# SD_09 W3 Round 19 audit P0-AUDIT-R18-1 修復史料（紀律 #14 schtasks PATH 補強）：
# 02:00 schtasks 第 14 跑（首次自動跑）pg-e2e stage 36ms 內 EXCEPTION crash：
#   「在此物件上找不到屬性 'Source'」(StrictMode 3.0 + $null.Source)
# 根因：schtasks 啟動的 powershell.exe 未經 pyenv 互動 hook → PATH 只含
#   `pyenv-win\shims` 但 shims 內無 alembic.bat → Get-Command alembic.exe 回 $null
#   → 後續 .Source 取屬性失敗。原修復＝偵測 pyenv-win 存在但 Scripts/ 不在 PATH
#   時自動補入；DEF-101-506（2026-07-27 真機事故）進一步發現「entry-point exe
#   等價」不夠，直譯器本身仍是誰啟動就用誰的，故再加一段「偵測已啟用 venv 就把
#   它的 Scripts 從本行程 PATH 剝除，使 PATH 解析退回 pyenv 全域」的正規化邏輯，
#   讓兩種啟動方式「殊途同歸」；隨後 DEF-101-522 又修過該正規化邏輯本身的斜線
#   比對死碼缺陷（史料見 git 歷史，本檔不再保留無程式碼可對照的死註解）。
#
# 🔴 DEF-200-302（掌舵者 2026-09-15 裁決 B 案，解除上述整套「殊途同歸」設計）：
# 「schtasks 與已啟用 venv 兩種啟動方式依賴集不同、需要正規化互相靠攏」這個前提
# 本身已失效——主控本場實測根層 .venv 的 pyvenv.cfg home 就是同一顆 pyenv-win
# 3.11.9 二進位，且 xdist／psycopg2／sqlalchemy／pgvector／asyncpg／alembic／
# pytest 七項在 pyenv 全域與根 .venv 兩邊皆 PRESENT（不再是「兩套互不受控、可能
# 分岔的依賴集合」）；2026-09-13 nightly 曾因 PATH 上的 pyenv 全域缺 xdist 而
# pytest rc=4，正是「第二套環境沒人專職維護」的真實代價。故不再「使兩者等
# 價」，反過來直接釘死根層 .venv 絕對路徑——不論 schtasks 或已啟用 venv 的終端
# 機／agent 觸發，nightly 一律使用同一顆直譯器，且與其餘工具鏈（pre-push、hook
# 載具）用的是同一顆；找不到就 fail-loud（exit 1），不再退化為 PATH 現場解析
# （那正是本輪要拔除的「沒人維護的第二套環境」）。mac 側 run_local_nightly.sh
# 原本只釘死主路徑，缺席時仍退回 `command -v python || command -v python3` 這條
# PATH 現場解析退路（`tools/macos_smoke_local.sh` 則只驗證 PATH 上的 python 是否
# 為 WindowsApps 空殼，未保證它就是根層 .venv 那一顆）；已於 2026-09-15 同輪
# （DEF-200-302 mac 側補齊）補上與本檔同款的絕對路徑釘死＋fail-loud，兩支 .sh
# 皆不再有 PATH 退路，本檔（.ps1）是同一輪的 Windows 側。
# WindowsAppsGuard SSOT 提前載入：下方健檢與行尾 $script:PyExe 解析都要用它，且
# 本檔全域禁止裸字面值 `python` 呼叫（test_windowsapps_guard_cross_consistency.py
# 的呼叫點層級判準——本區塊改用變數 $VenvPy／$script:PyExe，屬其認可的「變數替
# 換」安全形狀）。
. "$PSScriptRoot/../../tools/lib/WindowsAppsGuard.ps1"

$MonorepoRoot = Split-Path -Parent $RepoRoot
$VenvScripts = Join-Path $MonorepoRoot '.venv\Scripts'
# 字面值刻意與 tools/windows_smoke_local.ps1 同款單一相對字串（'.venv\Scripts\
# python.exe'）而非疊用 $VenvScripts 組出——兩檔同一段字面值是
# test_nightly_interpreter_determinism.py::TestWindowsInterpreterStaysPinned
# 的釘選對象，維持逐字一致比各自組合更利於機械比對與人工核對。
$VenvPy = Join-Path $MonorepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $VenvPy)) {
  Write-Host "[bootstrap] ERROR 根層 .venv 直譯器不存在：$VenvPy（DEF-200-302：nightly 釘死根層 .venv，不再退回 PATH 現場解析）— 修法：在 repo 根執行 tools/bootstrap.ps1 或 python tools/dev_start.py 建立 .venv" -ForegroundColor Red
  exit 1
}
$env:PATH = "$VenvScripts;$env:PATH"
$env:VIRTUAL_ENV = Join-Path $MonorepoRoot '.venv'
Write-Host "[bootstrap] 已釘死根層 .venv（DEF-200-302）：VIRTUAL_ENV=$env:VIRTUAL_ENV；已將 $VenvScripts 前置至本行程 PATH（供 alembic.exe 等 entry-point 解析，取代原 pyenv-win Scripts 補強）"

# DEF-101-228（R20 真 Windows 機器驗證）：mac 側 run_local_nightly.sh 已有 mkdir
# atomic lock，防「排程觸發與手動重跑時間重疊時重複跑一整套 gate」；Windows 側先前
# 完全無對等機制，只靠 Task Scheduler 對「同一個登記任務」的 MultipleInstances 設定
# （本機 Get-ScheduledTask 實測預設值＝IgnoreNew）防護——但 IgnoreNew 只管同一個
# Task Scheduler 任務自己跟自己重疊，管不到「使用者在終端機手動直接跑本腳本」與
# 排程觸發重疊的情境（與 mac 側鎖要防的情境同構）。Windows 原生慣用手法是具名
# Mutex（System.Threading.Mutex），不必像 bash 版土法煉刻意 mkdir 目錄；本腳本每次
# 呼叫皆為獨立 powershell.exe 行程，行程結束（含 exit N）時 OS 會自動回收 Mutex 擁有
# 權，不需要、也沒有機會顯式呼叫 ReleaseMutex()——真機實測確認：前一行程未釋放即
# 結束後，下一行程的 WaitOne() 仍可正常取得鎖（不會永久卡死）；同時實測確認前一
# 行程仍在跑（未結束）時，第二行程的 WaitOne(0) 正確回傳 False（非阻塞式互斥）。
# Global\ 命名空間確保跨 session 皆能互斥（排程任務與手動終端機可能在不同 session）；
# 真機實測非管理員一般使用者可正常建立 Global\ 具名 Mutex，無需特殊權限。
# SD/SA 四方一審建議（非阻斷，本輪落地）：只接 AbandonedMutexException 不夠——
# 罕見環境（例如跨權限層級 session 互開同一個 Global\ 具名物件撞
# UnauthorizedAccessException）會讓例外未被捕捉、直接讓整支 963 行 nightly 腳本
# 在任何 stage 執行前就崩潰。鎖機制本身是「防重複跑」的錦上添花，不該因為它自己
# 失敗就讓整晚的驗證訊號開天窗，故對其餘例外一律降級為警告並視同已取得繼續執行。
try {
  $NightlyMutex = New-Object System.Threading.Mutex($false, 'Global\AutoClaude_Nightly_Run')
  $NightlyMutexAcquired = $NightlyMutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
  $NightlyMutexAcquired = $true  # 前次持有者未正常釋放即結束——視同成功取得（本鎖本就靠行程終止自動回收，不主動釋放）
} catch {
  Write-Warning "去重鎖建立/取得時發生非預期例外（$($_.Exception.GetType().FullName)：$($_.Exception.Message)）——鎖機制本身失敗不應讓整套 nightly gate 開天窗，視同已取得繼續執行"
  $NightlyMutexAcquired = $true
}
if (-not $NightlyMutexAcquired) {
  Write-Output '另一個 nightly 行程持有去重鎖（Global\AutoClaude_Nightly_Run）——本輪跳過，避免排程觸發與手動重跑時間重疊造成重複執行整套 gate'
  exit 0
}

# ----- 日誌 -----
$LogDir = Join-Path $RepoRoot 'logs'
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
# R71：本輪實際起跑時刻（END trigger timing 用；與 $RunId 同一輪但取 DateTime 物件，
# 免得事後又要從檔名字串回推）。
$script:NightlyStart = Get-Date
$Today = Get-Date -Format 'yyyy-MM-dd'
$RunId = Get-Date -Format 'HHmmss'
$Log = Join-Path $LogDir ("nightly_{0}_{1}.log" -f $Today, $RunId)
$LatestLog = Join-Path $LogDir 'nightly_latest.log'

# 預先建立空檔（UTF-8，無 BOM）— 後續所有寫入均以 Out-File -Append -Encoding utf8 維持 UTF-8
[System.IO.File]::WriteAllText($Log, '', (New-Object System.Text.UTF8Encoding($false)))

# SD_09 W3 Round 2 audit P0-2 修復（紀律 #8 file locking）：
# Add-Content -Encoding utf8 內部以 FileShare.Read 開檔 → 與 tail -F / Less 同時讀取
# 時 Windows file lock 互卡 → 偶發「拋 IOException → ps1 stage crash」或「log 寫一半」。
# 改用 [System.IO.File]::Open + FileShare.ReadWrite + 5 次 retry（50/100/150/200/250ms
# 指數退避；上限 750ms）。失敗 stderr WARN 但不阻斷 stage rc。
function Add-LogLineSafe {
  param([string]$Path, [string]$Content)
  $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
  $maxRetries = 5
  for ($i = 0; $i -lt $maxRetries; $i++) {
    try {
      $fs = [System.IO.File]::Open(
        $Path,
        [System.IO.FileMode]::Append,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::ReadWrite
      )
      try {
        $bytes = $utf8NoBom.GetBytes($Content + "`n")
        $fs.Write($bytes, 0, $bytes.Length)
        return $true
      } finally {
        $fs.Dispose()
      }
    } catch [System.IO.IOException] {
      Start-Sleep -Milliseconds (50 * ($i + 1))
      continue
    } catch {
      # 非 IO 例外不重試（如 UnauthorizedAccess），印 WARN 即返回 false
      [Console]::Error.WriteLine("[Add-LogLineSafe] non-IO error: $_")
      return $false
    }
  }
  [Console]::Error.WriteLine("[Add-LogLineSafe] WARN giving up after $maxRetries retries: $Path")
  return $false
}

# R17 DEF-101-235③ 修復（紀律 #11 latest log pointer 完整 run — Windows file lock）：
# 原 Copy-Item 更新 nightly_latest.log pointer 失敗時僅於 try/catch 內降級為一行
# WARN，完全沒有重試——與上方 Add-LogLineSafe（逐行寫入）已有的 FileShare.ReadWrite
# + 退避重試機制處理同一類問題（tail -F / Less 等併發讀取造成的 Windows file lock
# 競態）卻做法不一致。沿用 Add-LogLineSafe 的重試次數（5）與退避間隔公式
# （50 * (i+1) ms）新增同款 wrapper；不直接改用 Add-LogLineSafe 本身——它以
# FileMode.Append 逐行寫入為語意，不適用於本處整檔覆蓋複製。
# 注意（R17 四方一審 SD+SA 交叉發現）：本 wrapper 最後一次（第 5 次）失敗後不再
# sleep 即返回（`if ($i -lt $maxRetries-1)` 守衛），真實累計退避上限為
# 50+100+150+200=**500ms**；Add-LogLineSafe 對每次失敗（含最後一次）皆 sleep，
# 真實累計上限是 50+100+150+200+250=750ms——兩者退避總時間**不對等**（僅重試
# 次數與間隔公式相同），本 wrapper 少一次收尾前的無意義 sleep 反而更省時，非缺陷。
function Copy-ItemWithRetry {
  param([string]$SourcePath, [string]$DestinationPath)
  $maxRetries = 5
  $lastError = $null
  for ($i = 0; $i -lt $maxRetries; $i++) {
    try {
      Copy-Item -Path $SourcePath -Destination $DestinationPath -Force -ErrorAction Stop
      return @{ Success = $true; Error = $null }
    } catch {
      $lastError = $_
      if ($i -lt ($maxRetries - 1)) {
        Start-Sleep -Milliseconds (50 * ($i + 1))
        continue
      }
    }
  }
  [Console]::Error.WriteLine("[Copy-ItemWithRetry] WARN giving up after $maxRetries retries: $SourcePath -> $DestinationPath : $lastError")
  return @{ Success = $false; Error = $lastError }
}

function Log {
  param([string]$Msg, [string]$Level = 'INFO')
  $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
  $line = "[$ts][$Level] $Msg"
  [void](Add-LogLineSafe -Path $Log -Content $line)
  Write-Host $line
}

# 將 native command 的 stdout + stderr 轉為文字流並 append 至 $Log（UTF-8）
# - 用 Out-String -Stream 把 record stream 攤平成字串，避免 NativeCommandError 物件被序列化成 UTF-16
# - SD_09 W3 Round 2 audit P0-2 修復：改 Add-LogLineSafe（FileShare.ReadWrite + retry）
function Invoke-Native {
  param([scriptblock]$Block)
  # SD_09 W2 audit P0-AUDIT-09 修復：保護 native exit code（紀律 #1）
  # PowerShell 5.1 pipeline 末段 cmdlet (Add-Content) 會覆寫 $LASTEXITCODE。
  # 解法：執行 block 後立刻 capture，跑完 pipeline 再寫回 $global:LASTEXITCODE。
  $output = & $Block 2>&1
  $capturedExitCode = $LASTEXITCODE
  $output | Out-String -Stream | ForEach-Object {
    if ($null -ne $_ -and $_ -ne '') {
      [void](Add-LogLineSafe -Path $Log -Content $_)
    }
  }
  # 還原 native 真實 exit code（不被 Add-Content 蓋掉）
  if ($null -ne $capturedExitCode) {
    $global:LASTEXITCODE = $capturedExitCode
  }
}

# R69 取證失真修復（S-1a）：.NET TimeSpan 的自訂格式 'hh' 是「小時分量 0-23」，
# **days 分量會被無聲丟棄**。2026-08-01 那輪 sdd-fsm-chaos 真實耗時 35.6 小時
# （8/1 10:23:20 起跑 → 機器 10:23:30 睡眠 → 8/2 21:52 才醒；pytest 自報
# `34 passed ... in 127828.28s (1 day, 11:30:28)`），卻被印成
# `elapsed=11:30:41.799`（logs/nightly_latest.log:487）——讀起來像 11 小時，
# 「整輪被睡眠凍住並跨日」這個 P0 事實在取證鏈上完全隱形，還連帶讓隔日 02:00
# 觸發被 MultipleInstances=IgnoreNew 擋掉（事件 322）卻無人察覺。
# 修法：TotalDays >= 1 時改用 'd\.hh\:mm\:ss\.fff' 顯式帶出天數分量；未滿一天
# 維持原格式（不動既有 log 形狀，避免無謂 diff）。
function Format-Elapsed {
  param([TimeSpan]$Span)
  if ($Span.TotalDays -ge 1) { return $Span.ToString('d\.hh\:mm\:ss\.fff') }
  return $Span.ToString('hh\:mm\:ss\.fff')
}

# R69（S-1c）：單一 stage 耗時上限告警門檻。正常整輪 5~8 分鐘、最慢的
# sdd-fsm-chaos 歷史約 3 分鐘，故 30 分鐘對任何單一 stage 都屬「明顯異常」
# （睡眠凍住 / 卡在互動提示 / 外部服務 hang），必須在取證鏈裡當場可見，
# 不能只靠人事後翻 elapsed 數字。刻意只印 WARN 不改 rc：stage 本身可能仍
# 正確完成（B-01 那輪 rc 就是 0），把它判成失敗會製造假紅。
$STAGE_SLOW_WARN_MINUTES = 30

function Invoke-Stage {
  param([string]$Name, [scriptblock]$Block)
  Log "===== Stage start: $Name ====="
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $rc = 0
  try {
    & $Block
    # SD_09 W3 Round 7 audit P2-B 修復（紀律 #1 防禦性語意）：
    # 原 `if ($LASTEXITCODE)` PS truthy 對負值（如 SKIP_RC=-1）為 true → 若未來內部
    # scriptblock 顯式設 $global:LASTEXITCODE=-1 會誤入 fail 分支；改 `-ne 0` 明示語意。
    if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { $rc = $LASTEXITCODE }
  } catch {
    Log "EXCEPTION in $Name : $_" 'ERROR'
    $rc = 99
  }
  $sw.Stop()
  $elapsed = Format-Elapsed $sw.Elapsed
  Log ("===== Stage end:   $Name (exit={0}, elapsed={1}) =====" -f $rc, $elapsed)
  if ($sw.Elapsed.TotalMinutes -gt $STAGE_SLOW_WARN_MINUTES) {
    Log ("Stage SLOW: name={0} elapsed={1} (> {2} min — 異常耗時；常見成因：執行中機器進入睡眠（本輪會跨日並讓隔日觸發被 MultipleInstances 擋掉）、卡在互動提示、外部服務 hang。rc 不受影響，僅取證告警)" -f $Name, $elapsed, $STAGE_SLOW_WARN_MINUTES) 'WARN'
  }
  # SD_09 W3 Round 2 audit P0-6 修復：rc=2 視為 WARN（不算 fail，但保留至 summary）
  # 區分真綠 (rc=0) / 觀察期等待 (rc=2 WARN) / 真實失敗 (rc=1 / rc>=3)
  if ($rc -eq 2) {
    Log ("Stage WARN: name={0} exit=2 (e.g. perf undersampled BLOCK->WARN downgrade)" -f $Name) 'WARN'
  } elseif ($rc -ne 0) {
    Log ("Stage failed: name={0} exit={1}" -f $Name, $rc) 'ERROR'
  }
  return $rc
}

# SD_09 W3 Round 4 audit P1-AUDIT-R3-2 修復（紀律 #1 / #5）：
#   SKIP 哨兵 -1（取代字串 'SKIP'）→ summary type 統一為整數，下游 parser 不需 cast 字串。
#   保留 ToLabel helper 給人類 log 仍印 'SKIP' 字面值。
$SKIP_RC = -1
function Format-Rc {
  param([int]$Rc)
  if ($Rc -eq $SKIP_RC) { return 'SKIP' }
  return [string]$Rc
}

# R44 二審修復（P1，SA 一審對抗式複審全面掃描發現）：前次 R44 一審只在 Stage 2
# alembic.exe 偵測 fallback 補了一處 WindowsApps guard，本檔其餘 mutation/
# pg-e2e/perf/drift/obs/chaos 等 stage 內至少 15+ 處裸 `python ...` 呼叫（含
# SA 點名的 perf-baseline stage `python -m pytest tests/perf/`）完全未經
# 可用性判斷；`.NOTES` 區塊明文本檔典型觸發方式為 schtasks 排程（無互動式已啟用
# venv 的 shell），此情境下 PATH 解析到 WindowsApps 空殼的風險與原始缺陷情境相同，
# 非理論性。修復比照 tools/bootstrap.ps1／tools/dev_start.ps1／
# AutoClaude/tools/local_ci_gate.ps1 既有 SSOT：腳本一開始統一驗證一次真 python，
# 全檔所有呼叫點一律改用 `& $script:PyExe`（不再逐處裸打 `python`）。找不到真
# python 時不在此處直接 exit——保留本檔既有「stage 失敗不中斷後續 stage」設計：
# 已在 Invoke-Stage try/catch 範圍內的呼叫點會自然拋例外 → rc=99 被判為 stage
# 失敗（沿用既有機制，無需額外程式碼）；唯一不在 Invoke-Stage 保護範圍內的呼叫點
# （Stage 4 drift Docker-不可用分支，見下方該處）另補顯式判斷，避免未捕捉例外
# 中止整支腳本、波及 Stage 5/6/Cleanup/summary。
# DEF-200-302：直譯器不再現場解析 PATH 上的裸字面值 'python'——上方已釘死
# 根層 .venv 絕對路徑（$VenvPy），找不到時已 fail-loud exit 1，執行到此處代表
# 該檔必然存在。仍保留 Test-IsRealPython 健檢（不裸接受）：$VenvPy 可能是磁碟上
# 損毀的殘骸，用既有 SSOT guard 做最後一道「非 WindowsApps 空殼、Get-Command
# 認得」的確認；健檢失敗則 $script:PyExe 維持 $null，交由既有 Invoke-Stage
# try/catch 判為 stage 失敗（沿用既有「stage 失敗不中斷後續 stage」降級哲學，
# 不在此處直接 exit）。
$script:PyExe = $null
if (Test-IsRealPython -CandidateName $VenvPy) { $script:PyExe = $VenvPy }
if (-not $script:PyExe) {
  Log "根層 .venv 直譯器健檢失敗：$VenvPy 存在但未通過 Test-IsRealPython（DEF-200-302）— 本檔幾乎所有相依 host-side python 的 stage 將被標記為失敗" 'ERROR'
} else {
  # DEF-101-506：舊版只印 `$script:PyExe`＝字面 token「python」，等於沒印——
  # 事後從 log 完全無法得知是哪一顆直譯器跑的，兩種啟動方式的 log 長得一模一樣。
  # 取證的最低要求是「解析後的絕對路徑 + 版本」，故此處固定印出（紀律 #3 精神：
  # 取證要能指認唯一真相，不接受概括表述）。取得失敗不阻斷（純取證強化）。
  # 兩步式取屬性（紀律 #14 後半：StrictMode 3.0 下 $null.Source 會拋
  # PropertyNotFoundException；本檔的 test_run_local_nightly_static.py 有機械鎖，
  # 本輪初稿正是寫成鏈式而被它當場攔下）。
  $pyCmd = Get-Command $script:PyExe -ErrorAction SilentlyContinue
  $pyResolved = if ($pyCmd) { $pyCmd.Source } else { '(路徑未解析)' }
  $pyVer = (& $script:PyExe -c "import sys; print(sys.version.split()[0])" 2>$null)
  $venvNote = "（DEF-200-302：釘死根層 .venv，VIRTUAL_ENV=$env:VIRTUAL_ENV）"
  Log "python 可用性驗證通過（非 WindowsApps 空殼）：$pyResolved [v$pyVer] $venvNote"
}

# SD_09 W2 nightly audit P0-1 修復（紀律 #1）：
# 原 `& git ... 2>&1 | Select-Object -First 1 -as [string]` 在 PS 5.1 觸發 NativeCommandError
# pipeline 物件 → 強制轉型 [string] 拿到空字串，導致 log header `branch=` `commit=` 全空 +
# .perf_history.jsonl 外層 git_sha 寫 "unknown"。
# 解法：stderr → $null（不走 2>&1 record stream），stdout via Out-String + Trim()。
try {
  $branch = (& git rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim()
} catch { $branch = '' }
try {
  $sha = (& git rev-parse --short HEAD 2>$null | Out-String).Trim()
} catch { $sha = '' }
$global:LASTEXITCODE = 0
Log "BEGIN nightly run host=$env:COMPUTERNAME branch=$branch commit=$sha run_id=$RunId log=$Log"
# 顯式驗證（修復後 branch / sha 應非空；空字串時印 WARN 便於人工排查）
if (-not $branch -or -not $sha) {
  Log "git context capture FAILED: branch='$branch' sha='$sha' — 請檢查 git 可用性 / PS 編碼" 'WARN'
} else {
  Log "git context: branch=$branch sha=$sha (verified non-empty)"
}

# ── 樣本效度戳記（本輪新增）──────────────────────────────────────────────────────
# 🔴 缺陷本體：排程在**收輪作業進行中**觸發時，量到的是一棵半成品樹，而這種紅
# **既不是缺陷也不是綠——它是無效樣本**，可是整條取證鏈裡沒有任何地方能表達這件事。
# 2026-08-06 22:30 那輪就是實例：HEAD=a1ee537，而該輪的收官 commit a7a3080 在
# 1.6 小時後才落地；工作樹上的 tools/check_script_parity.py 當時是 1635 行，
# 而**沒有任何一個 commit** 的該檔是 1635 行（a1ee537=1447、a7a3080=1460）
# ⇒ 那個 rc=1 量的是一個從未存在於版本史上的狀態。
# 回溯統計（2026-08-07 實測）：本機 17 份有 header 的 per-run log 中，13 份在跑完
# 6 小時內就有新 commit 落地 ⇒ 高度疑似中間態。而 .ac4_history.jsonl／
# .observability_history.jsonl 各 46 筆樣本**一個欄位都沒記樹狀態**，故 2026-07-27
# 以前的樣本連這個 proxy 都做不了——**回溯不可判定**，只能從今天起讓它可判定。
#
# 為何是「標記」而不是「髒樹就跳過不跑」：跳過會讓漏跑更嚴重，而漏跑正是 obs／drift
# 卡在 span 門檻的直接原因（見 tools/observability_ga_check.py 的 span 判準）。
# 樣本要照收，但必須自帶「這筆可不可信」的標籤。
#
# 指紋刻意**含內容**（不只 --porcelain 的狀態字母＋路徑）：只雜湊狀態列的話，
# 「對一支已在清單內的檔再改一次」對它完全不可見——同 MIN_TESTS 重釘紀律踩過的坑。
$treeDirtyCount = 0
$treeFingerprint = ''
try {
  $porcelain = (& git status --porcelain 2>$null | Out-String)
  $global:LASTEXITCODE = 0
  $treeDirtyCount = @($porcelain -split "`n" | Where-Object { $_.Trim() -ne '' }).Count
  $diffText = (& git diff HEAD 2>$null | Out-String)
  $global:LASTEXITCODE = 0
  $sha1 = [System.Security.Cryptography.SHA256]::Create()
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($porcelain + $diffText)
  $treeFingerprint = ([System.BitConverter]::ToString($sha1.ComputeHash($bytes)) -replace '-','').Substring(0, 12).ToLower()
  $sha1.Dispose()
} catch {
  Log "工作樹狀態取樣失敗（$_）——本輪樣本效度**未知**，不得當成乾淨" 'WARN'
  $treeDirtyCount = -1
}
$script:TreeState = if ($treeDirtyCount -eq 0) { 'clean' } elseif ($treeDirtyCount -lt 0) { 'unknown' } else { 'dirty' }
Log ("SAMPLE VALIDITY: tree_state={0} dirty_entries={1} tree_fingerprint={2} head={3}" -f `
     $script:TreeState, $treeDirtyCount, $treeFingerprint, $sha)
if ($script:TreeState -ne 'clean') {
  Log ("SAMPLE VALIDITY: 本輪在**非乾淨**工作樹上採集（{0} 筆未提交變更）⇒ 本輪任何紅燈都可能是「量到半成品」而非真缺陷，任何綠燈也不代表 HEAD 為綠；判讀本輪 log 前先確認上列指紋對應的是誰的作業" -f $treeDirtyCount) 'WARN'
}
# DEF-101-887：上面這份起跑態只活在本輪 log，三本觀察期帳本一個欄位都沒記。把它匯給子行程
# （原生子行程繼承 $env:）：三個 collector（ac4_nightly_collector／
# drift_log_snapshot／observability_snapshot）採樣當下經 tools/tree_state.capture() 讀
# 這個變數，連同當下的工作樹狀態一起寫進 record 的 `tree` 欄；判準端（ac4_progress_check／
# ga_window）算 streak 前據此剔除中間態樣本。格式 `<head>|<clean|dirty|unknown>`，由
# tools/tree_state.py --start-token 產出：與 capture() 同一套 dirty 判定（含 nightly 自寫檔
# AutoClaude/.perf_baseline.toml 的排除——perf-baseline stage 幾乎每晚回寫它、drift／obs
# collector 排在它後面；QA 以真實語料重現）。刻意不用上方 SAMPLE VALIDITY 的 $script:TreeState：
# 那一格看整棵樹、連自寫檔一起算，是給人讀的 WARN。python 取不到＝空字串＝無起跑態。
# 必須放在任何 stage 之前、且只在這裡設一次（起跑態不隨 stage 推進而變）。
$env:AUTOCLAUDE_NIGHTLY_TREE_START = $(if ($script:PyExe) { ((& $script:PyExe tools/tree_state.py --start-token 2>$null) | Out-String).Trim() } else { '' })
$global:LASTEXITCODE = 0

# SD_09 W3 Round 19 audit P1-AUDIT-R18-2 修復（紀律 #13 觀察期 jsonl 進度可見 + delta 取證）：
# 跑前 snapshot 各 jsonl 行數；跑後比對 delta，明示「本次 run 是否進帳」。
# 避免 stage exception 但 jsonl 凍結時，「END observation progress: ac4=4/14」誤導 user
# 以為進帳（實則 5/26 與 5/25 同筆 unchanged）。
function Get-JsonlCount {
  param([string]$Path)
  if (-not (Test-Path $Path)) { return 0 }
  return @(Get-Content -Path $Path -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -ne '' }).Count
}

# R10 SA-2（DEF-101-142）：mutation 軌自 ADR-SD09-011 起以 source_sha256 去重
# （同日多 sha 全計入、同 sha 留最新）——END 進度不可再拿原始列數對門檻。
#
# 🔴 R71 修復（G-1，本檔第二個「兩處門檻各寫各的」死鎖）：
# 前一版做了兩件都不對的事：
#   (a) 在本檔宣告一個 mutation unique-sha 門檻常數（值 7），把權威門檻抄成第二份
#       字面值——**註**：此處刻意不寫出那個常數名，靜態測試
#       test_mutation_gate_asks_the_authority_and_holds_no_threshold 的反向鎖連註解
#       都會抓（同 Format-Elapsed 反向鎖的做法：不留反例免得被複製走）；
#   (b) 分子由本檔自寫的整檔 unique-sha 計數器掃**整檔**算，
#       但權威 should_lock 只看 `history[-CONSECUTIVE_RUNS:]` 的 **tail 7 筆**——
#       射程根本不同（今天 history 恰為 7 筆才碰巧相等，一旦累積到第 8 筆就分岔）。
# 真實後果（2026-08-03 實測）：mutation_baseline_lock.should_lock 早在 2026-07-22
# 就回 `(True, 0.7071428571428572)`、`.mutation_baseline.toml` 也真的寫了
# `token_guard = 0.7071`，但 nightly 每晚照樣印 `[G0-NOT-READY] mutation unique-sha
# 未達 7`——因為 should_lock 的有效門檻是 **≥5**（`MAX_BACKWARD_COMPAT_MISSING=2`
# 允許 2 筆 R2 P0-5 修復前的 legacy 紀錄缺 sha），而本檔寫死 7。W1 於是被一個
# 「自己算的、算錯射程的、對著錯門檻比的」數字擋住。
#
# 修法（為什麼不是把 7 改成 5）：把 7 換成 5 只是把一個寫死的數字換成另一個寫死的
# 數字——`MAX_BACKWARD_COMPAT_MISSING` 之後只要調整，本檔又立刻落後。這裡改成
# **直接向權威實作提問**：以 `python -c` import `tools/mutation_baseline_lock`
# 並呼叫 `should_lock(history, module)`，判定值（locked）100% 由權威回傳，本檔
# 不再持有任何 mutation 門檻常數。連拒鎖原因都取權威自己寫到 stderr 的
# `[should_lock] reject ... reason=...` 標籤（暫時換掉 sys.stderr 收下來），
# 不在 ps1 端重新解讀。
#
# 為何不改 mutation_baseline_lock.py 加一個 `--check-lock` 子命令（更漂亮的做法）：
# 本輪射程只有本檔與其靜態測試，且該模組的 CLI 現況是「必帶 --log、且會 append
# 一筆新紀錄」——要做成唯讀查詢等於改它的 main()，屬跨檔契約變更，需另輪處理。
# 已將此列為建議後續（見回報）。inline 探測碼刻意**只用單引號、不含任何雙引號**：
# PS 5.1 重組原生指令命令列時會吃掉內嵌雙引號（本輪 DEF-101-760 同型事故）。
# 探測碼放在函式內而非 script 作用域，是為了讓函式**自足可抽取**——
# tests/tools/test_run_local_nightly_static.py 的行為測試是把函式本體整段抽出來
# 真跑的，依賴外部變數會讓抽出來的副本跑不起來。
#
# 三態語意（與 Get-Ac4Gate / Get-ObsGaPass / Get-DriftGaPass 同構）：
#   Ok=$true , Locked=$true   → 權威判定已鎖定（baseline 已寫入）
#   Ok=$true , Locked=$false  → 權威判定仍觀察中，Reject 帶權威自己的拒鎖原因
#   Ok=$false                 → **量不出來**（python 缺席／history 缺／無 JSON／
#                                rc≠0／解析失敗），Error 說明原因；絕不當成「未達標」
function Get-MutationLockGate {
  param([string]$HistoryPath, [string]$ToolsDir, [string]$Module = 'token_guard')
  $result = [pscustomobject]@{
    Ok = $false; Locked = $false; Baseline = ''; UniqueSha = -1; Tail = -1
    Records = -1; Reject = ''; Rc = -1; Error = ''
  }
  if (-not $script:PyExe) { $result.Error = 'python unavailable'; return $result }
  if (-not (Test-Path $HistoryPath)) { $result.Error = 'history missing'; return $result }
  try {
    # 同 Get-Ac4Gate / Get-ObsGaPass：函式作用域固定 'Continue'（理由見 Get-Ac4Gate
    # 內註解）——should_lock 拒鎖時**必定**往 stderr 寫 reason 標籤，'Stop' 下會炸。
    $ErrorActionPreference = 'Continue'
    $probe = "import sys,json,io;sys.path.insert(0,sys.argv[2]);from pathlib import Path;import mutation_baseline_lock as m;h=m.load_module_history(Path(sys.argv[1]),sys.argv[3]);t=h[-m.CONSECUTIVE_RUNS:];u=len(set(r.get('source_sha256') for r in t if r.get('source_sha256')));_e=sys.stderr;sys.stderr=io.StringIO();lk,bv=m.should_lock(h,sys.argv[3]);rj=sys.stderr.getvalue().strip().replace(chr(10),chr(59));sys.stderr=_e;print(json.dumps({'locked':lk,'baseline':bv,'unique_sha':u,'tail':m.CONSECUTIVE_RUNS,'records':len(h),'reject':rj}))"
    $raw = & $script:PyExe -c $probe $HistoryPath $ToolsDir $Module 2>&1 | Out-String
    # 必須緊接著原生呼叫取值：任何中間的 native 指令都會覆寫 $LASTEXITCODE。
    $rc = $LASTEXITCODE
    $result.Rc = $rc
    # R73（DEF-101-775）：見 Get-ObsGaPass 內同位置的完整 WHY——「見到第一個 `{` 後
    # 面全收」會把排在 JSON **之後**的 stderr 接到尾巴，ConvertFrom-Json 當場炸。
    $jsonLines = @()
    $jsonText = ''
    foreach ($line in ($raw -split "`n")) {
      if (-not ($line.Trim().StartsWith('{') -or $jsonLines.Count -gt 0)) { continue }
      $jsonLines += $line
      $candidate = ($jsonLines -join "`n")
      try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $jsonText = $candidate; break } catch { }
    }
    if ($jsonText -eq '') {
      $result.Error = "tool broken: no JSON could be parsed from output (rc=$rc)"
      return $result
    }
    if ($rc -ne 0) {
      # 有 JSON 但 rc≠0＝輸出與 rc 不同源（被 shim 攔截／輸出殘留），fail-closed。
      $result.Error = "tool broken: rc=$rc 但仍印出 JSON（探測碼契約為成功才 print）"
      return $result
    }
    $parsed = $jsonText | ConvertFrom-Json
    $result.Locked = [bool]$parsed.locked
    $result.Baseline = if ($null -eq $parsed.baseline) { 'n/a' } else { ('{0:N4}' -f [double]$parsed.baseline) }
    $result.UniqueSha = [int]$parsed.unique_sha
    $result.Tail = [int]$parsed.tail
    $result.Records = [int]$parsed.records
    $result.Reject = [string]$parsed.reject
    $result.Ok = $true
  } catch {
    $result.Error = "$_"
  }
  return $result
}
# ADR-SD09-011 §2.2 落地（R74）：mutation 軌「nightly 角色轉為監控」——**觸發邏輯**也要跟上。
#
# WHY 這是缺陷而不是效能優化：011 §2.2 明文寫「鎖定累積改由源碼變動觸發；nightly 角色
# 轉為監控，**不再充當鎖定計時器**」。但落地時只改了文件與去重鍵，**觸發端一行沒改**：
# 每晚照樣跑完整 mutmut（實測 2 分 54 秒 ~ 4 分 05 秒，佔整輪 53%），而 history 按
# source_sha256 去重 ⇒ 源碼沒動時那一輪的產出是「覆寫同一筆」，對退出判準的增益**精確為 0**
# （011 §1.3：mutation test 是確定性的，同源碼同測試 kill_rate 必然相同）。
# 也就是每晚燒 4 分鐘 Docker + 20 核，換到 0 筆新證據。
#
# 🔴 反作弊不得因此鬆動——跳過條件是**兩個都成立**才跳：
#   ① 權威 should_lock 已判定鎖定（baseline 已寫入）；且
#   ② 當前源碼 sha **已經在 history 裡量過**。
# 任一不成立就照跑。所以「源碼改了」永遠會重測（②不成立）、「還沒鎖定」永遠會重測
# （①不成立）——被省掉的只有「同一份源碼、已鎖定、再測一次」這個零資訊量的組合。
# 探測失敗（量不出來）時**一律照跑**：這裡的 fail-open 方向是「多驗一次」，
# 與 Get-MutationLockGate 的 fail-closed 方向相反是刻意的——那支在回答「達標了嗎」
# （不確定就不能算過），這支在回答「要不要再測」（不確定就測）。
#
# sha 與模組路徑都向權威模組現場提問（`_MODULE_PATHS`），本檔**不持有任何模組路徑常數**——
# 同 Get-MutationLockGate 不持有門檻常數的理由。讀私有名稱是刻意的取捨：它是該知識在
# repo 內的唯一家，在 ps1 再抄一份 `autoclaude/plugins/token_guard` 才是真正的漂移點。
function Get-MutationRetestNeeded {
  param([string]$HistoryPath, [string]$ToolsDir, [string]$Module = 'token_guard')
  $result = [pscustomobject]@{
    Ok = $false; Needed = $true; Locked = $false; Sha = ''; ShaAlreadyMeasured = $false
    Records = -1; Reason = ''; Error = ''
  }
  if (-not $script:PyExe) { $result.Error = 'python unavailable'; $result.Reason = 'python 缺席，照跑'; return $result }
  if (-not (Test-Path $HistoryPath)) { $result.Error = 'history missing'; $result.Reason = 'history 缺席，照跑'; return $result }
  try {
    # 同 Get-MutationLockGate：函式作用域固定 'Continue'（should_lock 拒鎖必寫 stderr）。
    $ErrorActionPreference = 'Continue'
    $probe = "import sys,json,io;sys.path.insert(0,sys.argv[2]);from pathlib import Path;import mutation_baseline_lock as m;h=m.load_module_history(Path(sys.argv[1]),sys.argv[3]);_e=sys.stderr;sys.stderr=io.StringIO();lk,bv=m.should_lock(h,sys.argv[3]);sys.stderr=_e;cur=m.compute_source_sha256(m._MODULE_PATHS[sys.argv[3]]);seen=cur in set(r.get('source_sha256') for r in h);print(json.dumps({'locked':lk,'sha':cur,'seen':seen,'records':len(h)}))"
    $raw = & $script:PyExe -c $probe $HistoryPath $ToolsDir $Module 2>&1 | Out-String
    $rc = $LASTEXITCODE
    $jsonLines = @()
    $jsonText = ''
    foreach ($line in ($raw -split "`n")) {
      if (-not ($line.Trim().StartsWith('{') -or $jsonLines.Count -gt 0)) { continue }
      $jsonLines += $line
      $candidate = ($jsonLines -join "`n")
      try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $jsonText = $candidate; break } catch { }
    }
    if ($jsonText -eq '' -or $rc -ne 0) {
      $result.Error = "probe broken (rc=$rc)"
      $result.Reason = '探測不到（量不出來）→ 照跑，不得因量不出來而省測'
      return $result
    }
    $parsed = $jsonText | ConvertFrom-Json
    $result.Locked = [bool]$parsed.locked
    $result.Sha = [string]$parsed.sha
    $result.ShaAlreadyMeasured = [bool]$parsed.seen
    $result.Records = [int]$parsed.records
    $result.Ok = $true
    if ($result.Locked -and $result.ShaAlreadyMeasured -and $result.Sha -ne 'unknown') {
      $result.Needed = $false
      $result.Reason = ('已鎖定且源碼 sha {0} 已量過 → 重測零增益（ADR-SD09-011 §2.2 監控角色）' -f $result.Sha)
    } elseif (-not $result.Locked) {
      $result.Needed = $true
      $result.Reason = '尚未鎖定 → 需要累積證據，照跑'
    } else {
      $result.Needed = $true
      $result.Reason = ('源碼 sha {0} 尚未量過（源碼有變動）→ 必須重測' -f $result.Sha)
    }
  } catch {
    $result.Error = "$_"
    $result.Reason = '探測異常 → 照跑'
  }
  return $result
}
# R69（S-1b，P0 假達標數字）：AC4 軌的 END 進度分子原本取 Get-JsonlCount 的**整檔
# 原始列數**（實測 41 筆）→ 印成 `ac4=41/14`，讀起來像超標三倍、像早就達標；但 AC4
# 的真實閘門是 tools/ac4_progress_check.py 的 `filter_recent()` **過去 14 日曆天滾動
# 窗口**，同日實測只有 `observation_days=7`、`ready_for_labeled_pr=false`。
# 方向性很重要：這個假數字偏向「看起來已達標」，比 S-1a 的耗時少印一天更危險
# （少印天數是漏報異常，假達標是誤導人去按下升級動作）。
# 修法：直接呼叫既有的 ac4_progress_check --json 取權威值，不在 ps1 內另造第二套
# 滾動窗口邏輯（否則就是第二個漂移點）。原始列數改以 records= 併印保留取證，語意
# 對齊 mutation 軌 R10 SA-2（DEF-101-142）已採用的「分子＝真實閘門值、原始列數併印」
# 形狀。解析方式刻意複用 Stage 2 F2 分支的「只收 `{` 起頭之後的行」濾法（stderr
# 的 `[ac4_progress_check] WARN:` 等警告行會混進 2>&1，不濾會讓 ConvertFrom-Json 炸）。
# 取不到值時回傳 Ok=$false，由呼叫端印出 `unavailable` 而**不是**退回原始列數——
# 退回原始列數就是把剛拔掉的假達標數字又裝回去。
# 🔴 ADR-SD09-012 L-6 落地（R74）：AC4 判準已由 PM 於 2026-08-03 拍板改為
# gap-tolerant green_streak（連續 14 **筆**綠紀錄），滾動 14 日曆天窗降為**資訊欄**。
# 本 helper 因此新增三件事：
#   ① Streak / Required — 真正的閘門值與門檻，兩者都由工具回報，本檔不持有門檻常數；
#   ② Status — 認得新的 `stale` 值。**不可只看 Ready**：ready=false 有兩種完全不同的
#      成因（還在累積 vs 採集器死了），印成同一句話會讓人繼續等一個不會到的日子
#      （同 A-2 對 obs 軌的「還沒到 vs 量不出來」處置）；
#   ③ Days 保留原義（滾動窗筆數，資訊欄）——L-4 (a) 語意凍結，故 END 進度行的
#      `ac4=N/14 rolling-window-days` 仍然如實，只是它已不是閘門，閘門值併印在同一行。
function Get-Ac4Gate {
  param([string]$HistoryPath)
  $result = [pscustomobject]@{
    Ok = $false; Days = -1; Ready = $false; Streak = -1; Required = -1
    Status = ''; Stale = $false; StalenessDays = -1; StalenessMax = -1; Error = ''
    # R75：ac4_progress_check 新增的兩個欄位。caveats＝「ready 成立但有保留」（例如
    # ready=True 而 50ms 觀察軌連續綠只有 1/14）；clock_anomaly＝最後一筆量測時間戳
    # 落在未來 ⇒ 新鮮度不可採信。兩者都只活在 JSON 深處的話，log 讀者會把 ready=True
    # 讀成「毫無保留達標」——那正是本檔 G0 段一直在防的假達標讀法。
    Caveats = @(); ClockAnomaly = $false
    # DEF-101-887：判準剔除的「非乾淨工作樹所採」樣本數（ac4_progress_check 的 excluded_dirty）。
    # 預設 $null＝沒讀到（舊版工具／helper 取不到值），印 n/a 而不是 0。
    ExcludedDirty = $null
  }
  if (-not $script:PyExe) { $result.Error = 'python unavailable'; return $result }
  if (-not (Test-Path $HistoryPath)) { $result.Error = 'history missing'; return $result }
  try {
    # 函式作用域內固定 'Continue'（不外洩、不依賴呼叫端）：PS 5.1 對 native 指令做
    # `2>&1` 時，每行 stderr 會變成 ErrorRecord 進入管線，若當下
    # $ErrorActionPreference='Stop' 就會被當成**終止性錯誤**拋出 → 本函式回 Ok=$false，
    # G0 判定於是永遠印 ERROR。本檔開頭目前是 'Continue'（run_local_nightly.ps1:77）
    # 所以現況不會炸，但那是「靠環境剛好對」而非函式自身不變量——探針以 'Stop' 實測
    # 確實重現該炸法（ac4_progress_check 的 legacy_lenient WARN、
    # observability_ga_check 的 legacy record WARN 都走 stderr，是常態不是例外）。
    $ErrorActionPreference = 'Continue'
    $raw = & $script:PyExe tools/ac4_progress_check.py --history $HistoryPath --json 2>&1 | Out-String
    # R73（DEF-101-775）：見 Get-ObsGaPass 內同位置的完整 WHY——「見到第一個 `{` 後
    # 面全收」會把排在 JSON **之後**的 stderr 接到尾巴，ConvertFrom-Json 當場炸。
    # 本支的 `ac4_progress_check` 已知會印 `[ac4_progress_check] WARN:` 到 stderr，
    # 目前排在 JSON 之前故僥倖未發火——順序是工具的實作細節，不該當契約依賴。
    $jsonLines = @()
    $jsonText = ''
    foreach ($line in ($raw -split "`n")) {
      if (-not ($line.Trim().StartsWith('{') -or $jsonLines.Count -gt 0)) { continue }
      $jsonLines += $line
      $candidate = ($jsonLines -join "`n")
      try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $jsonText = $candidate; break } catch { }
    }
    if ($jsonText -eq '') { $result.Error = 'no JSON could be parsed from output'; return $result }
    $parsed = $jsonText | ConvertFrom-Json
    $result.Days = [int]$parsed.observation_days
    $result.Ready = [bool]$parsed.ready_for_labeled_pr
    $result.Streak = [int]$parsed.green_streak
    $result.Required = [int]$parsed.green_streak_required
    $result.Status = [string]$parsed.status
    $result.Stale = ($result.Status -eq 'stale')
    if ($null -ne $parsed.staleness_days) { $result.StalenessDays = [int]$parsed.staleness_days }
    if ($null -ne $parsed.staleness_max_days) { $result.StalenessMax = [int]$parsed.staleness_max_days }
    # 兩者皆以 $null 檢查取值：舊版工具沒有這兩個欄位時維持預設（空清單／$false），
    # 不因為多讀了新欄位而讓整支 helper 回 Ok=$false（那會把 G0 判定變成 TOOL-ERROR）。
    if ($null -ne $parsed.caveats) { $result.Caveats = @($parsed.caveats) }
    if ($null -ne $parsed.clock_anomaly) { $result.ClockAnomaly = [bool]$parsed.clock_anomaly }
    # DEF-101-887：excluded_dirty 改以 PSObject.Properties 取值，不寫 `$parsed.excluded_dirty`：
    # 本檔是 StrictMode 3.0，讀不存在的屬性會直接拋 PropertyNotFoundException、進 catch 就讓整支
    # helper 回 Ok=$false（G0 判定變 TOOL-ERROR）。舊版工具沒有這個欄位時必須維持 $null。
    $exDirty = $parsed.PSObject.Properties['excluded_dirty']
    if ($null -ne $exDirty -and $null -ne $exDirty.Value) { $result.ExcludedDirty = [int]$exDirty.Value }
    $result.Ok = $true
  } catch {
    $result.Error = "$_"
  }
  return $result
}

# R69（S-4）：obs 軌的**真實 GA 判準**是 tools/observability_ga_check.py
# （green_streak >= 30 連續綠），不是 END 進度那個 `obs=N/30` 原始列數——兩者今天
# 剛好都是 41 純屬巧合（沒有中斷過），一旦中間出現一筆非綠就會分岔，屆時拿列數
# 當閘門會重演 S-1b 的假達標。
#
# 🔴 R71 修復（A-2，本包宗旨自打臉）：前一版只做 `$raw -match '\[PASS\]'` 且
# **完全不看退出碼**，於是「工具 rc≠0 但 stdout 裡出現 [PASS] 字樣」就回 Pass=$true
# → nightly 印出假的 [G0-READY]。這包存在的理由就是消滅假達標數字，結果自己在
# 活載體上種了一個。另一半同樣壞：工具真的壞掉（rc≠0、輸出裡沒有 [PASS]）時，
# 舊版仍回 Ok=$true/Pass=$false，被讀成「觀察期未達標」——「還沒到」與「量不出來」
# 是兩種完全不同的處置（前者等，後者要修工具），必須可區分。
#
# 修法（比照 Get-Ac4Gate 的 Ok/Error 三態）：改走 `--json` 取結構化 status，
# 而不是刮人類文字；再加一道 rc ↔ status 一致性檢查。observability_ga_check.py
# 的 main 是 `return 0 if passed else 1`（tools/observability_ga_check.py，行號會漂移故
# 不寫死；R76 訂正：該檔加了 staleness／sparse 兩個狀態，`passed` 的定義變嚴但
# **rc=0 ⟺ status='ready' 這個契約不變**，故本函式無需改動），
# 故 rc=0 ⟺ status='ready' 為工具的硬不變量；兩者對不上就代表輸出與 rc 不同源
# （被 shim/wrapper 攔截、工具被換掉、部分輸出遺失），一律判工具壞掉。
# 三態語意：
#   Ok=$true , Pass=$true   → GA 達標（status=ready 且 rc=0）
#   Ok=$true , Pass=$false  → 工具正常判定「觀察中」（status=observing 且 rc≠0）
#   Ok=$false               → **量不出來**（python 缺席／檔案缺／無 JSON／解析失敗／
#                              rc 與 status 不一致／no_history），Error 說明原因
# 注意：g0_gate_check.ps1:45（人工複查用的一次性腳本）仍以 `[PASS]` 文字判定，
# 本函式改走 --json 後兩者不再同源；該檔不在本輪射程，僅在此註記差異。
function Get-ObsGaPass {
  param([string]$HistoryPath)
  # R71（G-3）：新增 Streak / Window——END 進度的 `obs=N/30` 分子原本取整檔原始列數，
  # 分母卻是 GA 判準門檻，屬「分母是門檻、分子不是判準算出來的值」同型失真
  # （今天兩者恰好都是 42 純屬巧合：一次都沒斷過）。分子改取本函式的 green_streak，
  # 分母也改取工具回報的 window，兩端都不再由 ps1 自己持有。
  # 🔴 R76 複審 SD-01：新增 Reason／SpanDays 兩欄。缺陷本體＝工具早就算出了正確診斷
  # （`last_failure_reason`：「窗內不連續：last-30 筆橫跨 58 個日曆天 > 40」），而本函式的
  # 回傳物件沒有欄位承接它 ⇒ **最好的解釋在進 log 之前就被丟掉**，呼叫端只剩 Streak/Window
  # 可用，於是印出 `green_streak 44 < window 30` 這種數學上為假的句子（見下方 g0Gaps 段）。
  $result = [pscustomobject]@{
    Ok = $false; Pass = $false; Rc = -1; Status = ''; Streak = -1; Window = -1
    Reason = ''; SpanDays = -1; Error = ''
  }
  if (-not $script:PyExe) { $result.Error = 'python unavailable'; return $result }
  if (-not (Test-Path $HistoryPath)) { $result.Error = 'history missing'; return $result }
  try {
    # 同 Get-Ac4Gate：函式作用域固定 'Continue'，理由見該函式內註解（此處更關鍵——
    # observability_ga_check 每次都會印 legacy record WARN 到 stderr）。
    $ErrorActionPreference = 'Continue'
    $raw = & $script:PyExe tools/observability_ga_check.py --history $HistoryPath --json 2>&1 | Out-String
    # 必須緊接著原生呼叫取值：任何中間的 native 指令都會覆寫 $LASTEXITCODE。
    $rc = $LASTEXITCODE
    $result.Rc = $rc
    # 🔴 R73（DEF-101-775，本輪唯一活體 P0）：原濾法是「見到第一個 `{` 之後**後面全收**」，
    # 隱含假設 stderr 一律排在 JSON **之前**（上方註解也是這樣寫的）。該假設不成立——
    # `observability_ga_check.py` 的 legacy-record WARN 走 stderr、與 JSON 走 stdout，
    # `2>&1` 合流後**兩者的先後順序是非決定性的**（PS 分別讀兩個 stream）。當 WARN 落在
    # JSON 之後，它就被接到 JSON 尾巴 ⇒ ConvertFrom-Json 拋
    # 「Additional text encountered after finished reading JSON」⇒ 走 catch ⇒ Ok=$false。
    # 🔴 R73 二審訂正（SD）：本段初版寫成「WARN **排在** JSON 之後」＝把一次觀測寫成必然。
    # SD 二審在同一支工具上實測到**相反順序**（WARN 在前），舵手先前在 pwsh 7.6.4 下量到
    # WARN 在後、在 PS 5.1 下量到 stderr 被包成 ErrorRecord 排在最前。⇒ 這個缺陷是
    # **間歇性**的，log 上那個回歸點是順序運氣。修法「不依賴順序」因此比原本更必要，
    # 但不可把運氣寫成機制（否則下一個人會以為順序固定，再寫出依賴順序的碼）。
    #
    # 方向性（為何算 P0）：工具的真實答案是 `status=ready, green_streak=43, window=30`
    # ——obs GA **早已達標**——卻被自己的載具報成 `TOOL-ERROR`／`unavailable`。R71 那包
    # 自陳「存在的理由就是消滅假達標數字」，結果在同一個閘門上種了一個**假未達標**。
    # 回歸點：8/3 02:00 那輪 log 為 `obs_ga=True`，8/3 22:30（R71 落地後）起變 TOOL-ERROR。
    #
    # 修法＝「收到第一個能成功 parse 的 JSON 就停」：單行與 pretty-print 兩種形態皆成立，
    # 其後的 stderr 一律被排除；若 JSON 起了頭卻永遠 parse 不完（輸出被截斷）則回空字串
    # ⇒ fail-closed。六情境已在 **PS 5.1 生產引擎**實測（stderr 在後／在前／兩側夾殺／
    # pretty-print／無 JSON／JSON 截斷）全數正確。
    #
    # 🔴 刻意**逐支內聯、不抽共用函式**：行為測試會用 regex 抽出單一函式本體、丟給
    # `powershell.exe` 獨立真跑（`tests/tools/test_run_local_nightly_static.py::
    # TestObsGaPassBehavior`），抽成共用層後那支探針會找不到函式而失去鑑別力。
    # 四支同構複製由 `test_gate_helpers_share_three_state_contract` 綁著防「只改一邊」。
    $jsonLines = @()
    $jsonText = ''
    foreach ($line in ($raw -split "`n")) {
      if (-not ($line.Trim().StartsWith('{') -or $jsonLines.Count -gt 0)) { continue }
      $jsonLines += $line
      $candidate = ($jsonLines -join "`n")
      try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $jsonText = $candidate; break } catch { }
    }
    if ($jsonText -eq '') {
      $result.Error = "tool broken: no JSON could be parsed from output (rc=$rc)"
      return $result
    }
    $parsed = $jsonText | ConvertFrom-Json
    $status = [string]$parsed.status
    $result.Status = $status
    $result.Streak = [int]$parsed.green_streak
    $result.Window = [int]$parsed.window
    # 工具自己算出的診斷（`last_failure_reason`／`window_span_days`）——不承接就等於
    # 把最好的解釋丟掉，呼叫端只好拿 Streak/Window 硬湊一句話（R76 複審 SD-01）。
    # 🔴 以 PSObject.Properties 探詢而非直接取值：本檔跑在 `Set-StrictMode -Version 3.0`
    # 之下，直接讀不存在的屬性會**擲例外**（實測：舊版工具的 JSON 沒有這兩個鍵時，
    # 整支 helper 會掉進 catch 而回 Ok=$false ⇒ 把「未達標」誤報成「量不出來」）。
    $props = $parsed.PSObject.Properties
    if ($props['last_failure_reason'] -and $null -ne $props['last_failure_reason'].Value) {
      $result.Reason = [string]$props['last_failure_reason'].Value
    }
    if ($props['window_span_days'] -and $null -ne $props['window_span_days'].Value) {
      $result.SpanDays = [int]$props['window_span_days'].Value
    }
    $passed = ($status -eq 'ready')
    if (($rc -eq 0) -ne $passed) {
      $result.Error = "tool broken: rc=$rc 與 status='$status' 不一致（工具契約 rc=0 ⟺ status=ready）"
      return $result
    }
    if ($status -eq 'no_history') {
      $result.Error = "no usable history: status=no_history (rc=$rc)"
      return $result
    }
    $result.Pass = $passed
    $result.Ok = $true
  } catch {
    $result.Error = "$_"
  }
  return $result
}

# 🔴 R71 修復（G-2，drift 軌整條不在判定視野內）：
# `.drift_log_history.jsonl` 的**唯一權威判準**是 tools/drift_log_ga_check.py
# （green_streak >= window 連續綠），但它在本輪前是 **零 production caller**：
#   · 舊載體 g0_gate_check.ps1 的標籤寫 `#3 observability/drift`，實際只查 observability；
#   · 新載體 nightly 的 G0 判定是三軌（mutation / ac4 / obs），**根本不含 drift**；
#   · END 進度那個 `drift=N/30` 印的是整檔原始列數。
# 2026-08-03 實測：原始列數 35 → 印成 `drift=35/30` 看起來早就超標，權威值其實是
# `green_streak=26`（2026-06-02 有一筆 `drift_log_table_exists=false` 採集失敗打斷
# streak，那不是漂移事件、卻同樣讓 streak 歸零）。方向是「看起來已達標」，與 S-1b
# 同型、比漏報更危險。
#
# 本函式與 Get-ObsGaPass 刻意維持**逐行同構**（同樣的 --json、同樣的 rc↔status
# 一致性檢查、同樣的 Ok/Pass/Error 三態）：兩支工具的 main 契約完全一樣
# （`return 0 if passed else 1`；行號會漂移故不寫死。R76：兩支同步加了 staleness／sparse
# 兩個新狀態字，落在 Pass=$false／Ok=$true 那一格＝「工具正常判定尚未達標」，語意正確）。
# 不抽共用函式的理由：本檔的行為測試（TestObsGaPassBehavior 一族）是把單一函式本體
# 整段抽出來丟進 probe.ps1 真跑的，抽共用層會讓被抽出的副本缺相依而跑不起來；
# 兩份的契約一致性改由靜態測試 test_gate_helpers_share_three_state_contract 機械綁定。
function Get-DriftGaPass {
  param([string]$HistoryPath)
  # Reason／SpanDays 兩欄：見 Get-ObsGaPass 同位置的 WHY（R76 複審 SD-01，四支同源）。
  $result = [pscustomobject]@{
    Ok = $false; Pass = $false; Rc = -1; Status = ''; Streak = -1; Window = -1
    Reason = ''; SpanDays = -1; Error = ''
  }
  if (-not $script:PyExe) { $result.Error = 'python unavailable'; return $result }
  if (-not (Test-Path $HistoryPath)) { $result.Error = 'history missing'; return $result }
  try {
    # 同 Get-ObsGaPass：函式作用域固定 'Continue'（理由見 Get-Ac4Gate 內註解）。
    $ErrorActionPreference = 'Continue'
    $raw = & $script:PyExe tools/drift_log_ga_check.py --history $HistoryPath --json 2>&1 | Out-String
    # 必須緊接著原生呼叫取值：任何中間的 native 指令都會覆寫 $LASTEXITCODE。
    $rc = $LASTEXITCODE
    $result.Rc = $rc
    # R73（DEF-101-775）：見 Get-ObsGaPass 內同位置的完整 WHY——「見到第一個 `{` 後
    # 面全收」會把排在 JSON **之後**的 stderr 接到尾巴，ConvertFrom-Json 當場炸。
    # 本支的工具目前不在 JSON 後印 stderr，故尚未發火；同構修掉是為了不留下一顆
    # 「等工具哪天多印一行 WARN 就炸」的定時炸彈（四支同源，缺陷是共用的）。
    $jsonLines = @()
    $jsonText = ''
    foreach ($line in ($raw -split "`n")) {
      if (-not ($line.Trim().StartsWith('{') -or $jsonLines.Count -gt 0)) { continue }
      $jsonLines += $line
      $candidate = ($jsonLines -join "`n")
      try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $jsonText = $candidate; break } catch { }
    }
    if ($jsonText -eq '') {
      $result.Error = "tool broken: no JSON could be parsed from output (rc=$rc)"
      return $result
    }
    $parsed = $jsonText | ConvertFrom-Json
    $status = [string]$parsed.status
    $result.Status = $status
    $result.Streak = [int]$parsed.green_streak
    $result.Window = [int]$parsed.window
    # 同 Get-ObsGaPass：承接工具自己算出的診斷，不讓呼叫端硬湊（R76 複審 SD-01）。
    # 🔴 以 PSObject.Properties 探詢而非直接取值：本檔跑在 `Set-StrictMode -Version 3.0`
    # 之下，直接讀不存在的屬性會**擲例外**（實測：舊版工具的 JSON 沒有這兩個鍵時，
    # 整支 helper 會掉進 catch 而回 Ok=$false ⇒ 把「未達標」誤報成「量不出來」）。
    $props = $parsed.PSObject.Properties
    if ($props['last_failure_reason'] -and $null -ne $props['last_failure_reason'].Value) {
      $result.Reason = [string]$props['last_failure_reason'].Value
    }
    if ($props['window_span_days'] -and $null -ne $props['window_span_days'].Value) {
      $result.SpanDays = [int]$props['window_span_days'].Value
    }
    $passed = ($status -eq 'ready')
    if (($rc -eq 0) -ne $passed) {
      $result.Error = "tool broken: rc=$rc 與 status='$status' 不一致（工具契約 rc=0 ⟺ status=ready）"
      return $result
    }
    if ($status -eq 'no_history') {
      $result.Error = "no usable history: status=no_history (rc=$rc)"
      return $result
    }
    $result.Pass = $passed
    $result.Ok = $true
  } catch {
    $result.Error = "$_"
  }
  return $result
}

# R71（額外項）：把「本輪是在排定時刻起跑，還是事後補跑」變成 log 裡看得到的一行。
#
# WHY：本機 WakeToRun 實測失效（近 10 天 6 筆 Power-Troubleshooter 事件 1 的
# WakeSourceType 全為 0/Unknown）——機器睡著時 02:00 根本沒被喚醒，全靠人開機後
# StartWhenAvailable 補跑。這是韌體/BIOS 層問題，**腳本改不掉**；但腳本可以讓它
# 「不再靜默」。2026-08-01 的事故形態就是這樣長出來的：02:00 漏跑 → 10:17:53 補跑
# → 跑到一半機器睡著跨日 → 8/2 02:00 觸發被 MultipleInstances=IgnoreNew 擋掉 →
# 該日觀察期零紀錄。AC4 的閘門是**滾動 14 日曆天窗**，缺一天就順延，所以「補跑」
# 是空洞的**前兆指標**，值得每輪印一行。
#
# 🔴 刻意只做「描述」不做「歸因」：本函式回報的是時鐘事實（起跑時刻 vs 排定時刻
# 差幾分鐘），**不宣稱**這輪是排程觸發還是人工重跑。要區分那個得比對
# Get-ScheduledTaskInfo 的 LastRunTime，而該欄位是「啟動時寫入」還是「完成時寫入」
# 在本輪無法安全實測（要驗證就得真的觸發一次數小時的 nightly，且會污染觀察期
# jsonl）。與其種一個沒驗過的因果宣稱，不如印一個不會錯的事實——手動重跑同樣會
# 顯示 off-schedule，那是預期內的，因為這一行講的是時鐘不是成因。
# 取不到排程資訊時回 Ok=$false / Label='unknown'，**絕不**預設成 within-grace
# （預設成「準時」就是這包一路在拔的那種假綠）。
function Get-ScheduleOffsetMinutes {
  param([datetime]$ActualStart, [timespan]$ScheduledTimeOfDay)
  # 對齊到「起跑時刻之前最近的一次排定時刻」——問的是「這輪有沒有在它的時段起跑」，
  # 所以 01:30 起跑算成昨天 02:00 的 1410 分鐘遲到（而不是今天 02:00 的 -30 分鐘，
  # 那會被讀成「差不多準時」）。
  $sched = $ActualStart.Date.Add($ScheduledTimeOfDay)
  if ($ActualStart -lt $sched) { $sched = $sched.AddDays(-1) }
  return [int][math]::Round(($ActualStart - $sched).TotalMinutes)
}

function Get-NightlyScheduleTiming {
  param(
    [datetime]$ActualStart,
    [string]$TaskName = 'AutoClaude_Nightly',
    # 15 分鐘寬限：schtasks 實際啟動與排定時刻本來就有秒~分級誤差（服務啟動排隊、
    # 剛喚醒時 I/O 壅塞）。超過就不是誤差，是真的沒在排定時刻起跑。
    [int]$GraceMinutes = 15
  )
  $result = [pscustomobject]@{
    Ok = $false; Label = 'unknown'; Scheduled = ''; OffsetMinutes = -1; Error = ''
  }
  try {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    $timeTriggers = @($task.Triggers | Where-Object { $_.StartBoundary })
    if ($timeTriggers.Count -eq 0) {
      $result.Error = "scheduled task '$TaskName' 無時間觸發器"
      return $result
    }
    $tod = ([datetime]$timeTriggers[0].StartBoundary).TimeOfDay
    # 刻意用 -f 組字串，不走 TimeSpan 那個以小時分量起頭的自訂格式：後者正是
    # Format-Elapsed 反向鎖禁掉的整類寫法（連註解裡都不留反例，免得被複製走）。
    $result.Scheduled = ('{0:00}:{1:00}' -f $tod.Hours, $tod.Minutes)
    $offset = Get-ScheduleOffsetMinutes -ActualStart $ActualStart -ScheduledTimeOfDay $tod
    $result.OffsetMinutes = $offset
    $result.Label = if ($offset -le $GraceMinutes) { 'within-grace' } else { 'off-schedule' }
    $result.Ok = $true
  } catch {
    $result.Error = "$_"
  }
  return $result
}

# R71（G-1）：此處原有 R69 加入的 mutation unique-sha 門檻常數（值 7）已移除
# （常數名刻意不寫出，理由見 Get-MutationLockGate 上方註解的反向鎖說明）。
# 它宣稱自己「只用於印出綜合判定、不參與鎖定決策」——但 nightly 正是 G0 判定的
# **唯一活載體**，印出來的 [G0-NOT-READY] 就是實際擋住 W1 的東西，「只是印一下」
# 這個說法本身就是漏洞。門檻不再由本檔持有，改由 Get-MutationLockGate 向
# mutation_baseline_lock.should_lock 現場提問（見該函式上方註解）。
$script:PreMutationCount = Get-JsonlCount (Join-Path $RepoRoot '.mutation_history.jsonl')
$script:PreAc4Count = Get-JsonlCount (Join-Path $RepoRoot '.ac4_history.jsonl')
$script:PreObsCount = Get-JsonlCount (Join-Path $RepoRoot '.observability_history.jsonl')
$script:PreDriftCount = Get-JsonlCount (Join-Path $RepoRoot '.drift_log_history.jsonl')
Log ("BEGIN observation pre-snapshot: mutation={0} ac4={1} obs={2} drift={3} (jsonl records before this run; delta will be printed at END)" -f $script:PreMutationCount, $script:PreAc4Count, $script:PreObsCount, $script:PreDriftCount)

# ----- Stage L: local_ci_gate 全套（R9 複審 (b)；對齊 windows-compat-ci.yml 的
# windows-nightly-full job「執行 AutoClaude/tools/local_ci_gate.ps1」深度回歸步驟）-----
# 刻意放在最前：PG DSN / SD07_REAL_PG_E2E_ENABLED 等 env 於 Stage 0 之後才設，
# 此處環境等同開發者手動跑 tools/local_ci_gate.ps1，不受 nightly PG env 污染。
# 失敗不中斷後續 stage（Invoke-Stage 既有 continue-on-error 精神），rc 進
# summary 與終端 exit code。
#
# 本 stage 內含**兩道**檢查（R77-04；為何不開第 8 個 stage 見下）：
#   ① AutoClaude scope 深度回歸：tools/local_ci_gate.ps1（pytest + LOC + lint-imports）
#   ② 根層 tools/tests unittest 全套：<monorepo>/tools/run_root_unittests.py
#      ——含測試數量下限釘選，是全部跨平台靜態掃描器（路徑分隔符／子行程編碼／
#      PS 5.1 相容／行尾）在本機的唯一執行載體。
# WHY ② 必須在這裡：mac 側 run_local_nightly.sh 的 [2/5] 每日就跑它，Windows 側先前
# 完全不跑（本 stage 的 local_ci_gate 範圍全在 AutoClaude scope 內，不含根層 tools/tests）
# ⇒ 這台機器上那批掃描器的唯一執行機會是「push 剛好動到根層檔」。純子專案 push 不觸發
# pre-push 慢層，於是 Windows 開發時的跨平台落差要等 mac 那台或雲端才看得見，而雲端
# 帳務停擺期間連那條也沒有。
# WHY 掛在既有 stage 內、不新增 stage：新增 stage 要同步 summary 行／summary JSON／
# exit-decision 清單／Format-Rc 標籤共四處，而 summary 契約被 tools/dev_start.py 的
# 心跳哨兵以跨檔字面正則解析（DEF-101-263②／R25 跨檔字面鎖）。掛進本 stage 則四處
# 全部不動，代價是兩道檢查共用一個 rc 欄位——故下面**兩道各自的 rc 都要留證**。
# 🔴 rc 合併規則（不得讓任一道遮蔽另一道）：
#   · 兩道都跑，**不早退**——早退會讓後面那道的訊號消失，而消失的方向是「看起來變乾淨」。
#   · 真失敗（rc ∉ {0, 2}）優先於 WARN(2)：若 gate 回 2 而 unittest 回 1，stage 必須是 1，
#     否則一個真紅會被降級成觀察期 WARN 而不計入 exit decision。
$rcGate = Invoke-Stage 'local-ci-gate full (對齊 windows-nightly-full) + root unittests' {
  # DEF-200-302 step (e)：無人值守 nightly 呼叫加 -Unattended（PowerShell switch；
  # 薄殼 local_ci_gate.ps1 內部已轉發 --unattended 給核心 local_ci_gate.py，
  # DEF-200-303 訂正），讓 check_skip_census 對未登記剖面降級為真正的 advisory
  # （不進 rc）。
  Invoke-Native { powershell -NoProfile -ExecutionPolicy Bypass -File tools/local_ci_gate.ps1 -Unattended }
  $gateRc = [int]$LASTEXITCODE

  # $RepoRoot 是 AutoClaude/；根層 runner 住 monorepo 根的 tools/（同 :1521 的取法）。
  $rootUnittestsPy = Join-Path (Split-Path -Parent $RepoRoot) 'tools\run_root_unittests.py'
  $rootRc = 0
  if (-not $script:PyExe) {
    Log '[ROOT-UNITTESTS] python 不可用（見腳本開頭的可用性驗證）——量不出來，計入本 stage 失敗' 'ERROR'
    $rootRc = 1
  } elseif (-not (Test-Path $rootUnittestsPy)) {
    Log ("[ROOT-UNITTESTS] 執行器缺席（{0}）——改名／搬走／`$RepoRoot 上一層不是 monorepo 根；量不出來，計入本 stage 失敗" -f $rootUnittestsPy) 'ERROR'
    $rootRc = 1
  } else {
    # 零旗標契約（run_root_unittests.py 檔頭：任何引數一律 rc=2）——刻意不傳任何參數。
    # DEF-200-274 第八輪：比照三支 CI workflow 接上平行模式；跑完即還原，不外溢到後續 stage。
    $prevParallelEnv = $env:AUTOSDD_PARALLEL_TESTS
    $env:AUTOSDD_PARALLEL_TESTS = '1'
    try {
      Invoke-Native { & $script:PyExe $rootUnittestsPy }
      $rootRc = [int]$LASTEXITCODE
    } finally {
      $env:AUTOSDD_PARALLEL_TESTS = $prevParallelEnv
    }
  }
  Log ("[STAGE-L] 兩道檢查各自的 rc：local_ci_gate={0} root_unittests={1}（合併規則：真失敗優先於 WARN(2)）" -f $gateRc, $rootRc)
  if ($rootRc -ne 0) {
    Log ("[ROOT-UNITTESTS] 根層 unittest 未全綠 rc={0}——標記本 stage 失敗" -f $rootRc) 'ERROR'
  }
  $combinedRc = 0
  foreach ($subRc in @($gateRc, $rootRc)) {
    if ($subRc -ne 0 -and $subRc -ne 2) { $combinedRc = $subRc; break }
  }
  if ($combinedRc -eq 0 -and ($gateRc -eq 2 -or $rootRc -eq 2)) { $combinedRc = 2 }
  $global:LASTEXITCODE = $combinedRc
}

# ----- Stage 0: Docker / PG 準備（優先沿用既有 autoclaude_pg）-----
# SD_09 W3 Round 4 audit P1-AUDIT-R3-4 修復：所有跨 scope 變數統一 $script: 前綴。
# 避免未來重構為 function 時，內層 $script:DockerOK 寫入 vs 外層裸 $DockerOK 讀
# 取造成永遠 $false（mutation/pg-e2e/drift stage 全 SKIP 假象）。
$script:ExistingContainer = 'autoclaude_pg'   # AutoClaude 既有 staging container
$script:EphemeralContainer = 'autoclaude_nightly_pg'  # 找不到既有時的退路
$script:UsedContainer = $null
$script:ContainerOwned = $false   # 我們建的才能在 Cleanup 拆掉
$script:DockerOK = $false
$null = Invoke-Stage 'Docker-PG-bring-up' {
  Invoke-Native { docker info }
  if ($LASTEXITCODE -ne 0) {
    Log 'Docker daemon 未啟動；跳過 PG 相依 stage' 'WARN'
    $global:LASTEXITCODE = 0
    return
  }
  # SD_09 W2 nightly audit P2-B 修復：原本未走 Invoke-Native，stderr 沒入 log；
  # 改 try/catch + 2>$null 把 stdout 收進變數（stderr 落空，不污染回傳）。失敗時為空字串。
  # SD_09 W3 Round 7 audit P2-A 修復（紀律 #1 一致性）：補 $script: 前綴統一 Round 4 R3-4 修復範圍
  # （原 R3-4 只修 DockerOK/UsedContainer/ContainerOwned，漏 ExistingContainer/EphemeralContainer 唯讀變數
  # 7 處讀取點 → 違反「跨 scope 變數統一 $script: 前綴」一致性紀律，後續若抽 function 會壞）
  try {
    $running = (& docker ps --filter "name=^$($script:ExistingContainer)$" --format '{{.Names}}' 2>$null | Out-String).Trim()
  } catch { $running = '' }
  Log "docker ps existing container check: running='$running' (expect '$($script:ExistingContainer)')"
  if ($running -eq $script:ExistingContainer) {
    Log "沿用既有 container: $($script:ExistingContainer)"
    $script:UsedContainer = $script:ExistingContainer
  } else {
    Log "未偵測到 $($script:ExistingContainer) ；新建臨時 container $($script:EphemeralContainer)"
    Invoke-Native { docker rm -f $script:EphemeralContainer }
    Invoke-Native {
      docker run -d --name $script:EphemeralContainer `
        -e POSTGRES_USER=autoclaude `
        -e POSTGRES_PASSWORD=autoclaude `
        -e POSTGRES_DB=autoclaude `
        -p 5432:5432 `
        pgvector/pgvector:pg17
    }
    if ($LASTEXITCODE -ne 0) { Log 'docker run 失敗' 'ERROR'; return }
    $script:UsedContainer = $script:EphemeralContainer
    $script:ContainerOwned = $true
  }
  # SD_09 W2 audit P0-AUDIT-05 修復：保留 docker exec 失敗訊息（紀律 #1 / #9）
  # 原 `*> $null` 全吞 stderr+stdout — 30 次 retry 全失敗時看不到原因
  $lastPgError = ''
  for ($i = 0; $i -lt 30; $i++) {
    $pgOut = docker exec $script:UsedContainer pg_isready -U autoclaude -d autoclaude 2>&1
    if ($LASTEXITCODE -eq 0) { $script:DockerOK = $true; break }
    $lastPgError = ($pgOut | Out-String).Trim()
    Start-Sleep -Seconds 2
  }
  if (-not $script:DockerOK) {
    Log "PG 60 秒內未就緒；最後一次 pg_isready 輸出：$lastPgError" 'WARN'
  }
  $global:LASTEXITCODE = 0
}

# DSN 預設策略（P1-4 修復）：預設用 sync DSN，避免 alembic 第一次跑就 MissingGreenlet。
# pg-e2e stage 內 alembic 完成後再 swap 為 asyncpg DSN。
$env:AUTOCLAUDE_TEST_PG_DSN          = 'postgresql+asyncpg://autoclaude:autoclaude@localhost:5432/autoclaude'
$env:AUTOCLAUDE_DB_DSN               = 'postgresql://autoclaude:autoclaude@localhost:5432/autoclaude'
$env:AUTOCLAUDE_ALLOW_INSECURE_DB    = '1'
$env:SD07_REAL_PG_E2E_ENABLED        = 'true'
# Windows + Docker Desktop 連線 overhead ~50ms；nightly 採集允許 80ms（Linux CI 維持 50ms）
# SD_09 W2 audit P0-AUDIT-08 修復（紀律 #6）：採集寬鬆 + 升級嚴格雙軌 — 兩條獨立 env，不再 swap
# SD_09 W3 Round 12 P0-R12-1（ADR-SD09-008 v0.4 ACCEPTED 拍板實作落地，2026-05-25）：
#   升級門檻自 50ms 改為 60ms tolerant；原 strict 50ms 軌降為觀察軌指標
#   - 採集（pytest + ac4_nightly_collector）AUTOCLAUDE_COLLECTOR_P95_THRESHOLD_MS=80
#   - 升級判定（ac4_progress_check）AUTOCLAUDE_STRICT_P95_THRESHOLD_MS=60（ADR v0.4 ACCEPTED）
#   - 觀察軌指標（ac4_progress_check）AUTOCLAUDE_OBSERVATION_P95_THRESHOLD_MS=50（向上相容）
# pytest 透過共用 AUTOCLAUDE_TEST_P95_THRESHOLD_MS（採集寬鬆同值）；下游兩工具各自讀獨立 env。
$env:AUTOCLAUDE_TEST_P95_THRESHOLD_MS = '80'
$env:AUTOCLAUDE_COLLECTOR_P95_THRESHOLD_MS = '80'
$env:AUTOCLAUDE_STRICT_P95_THRESHOLD_MS = '60'
$env:AUTOCLAUDE_OBSERVATION_P95_THRESHOLD_MS = '50'

# ----- Stage 1: mutation-test (透過 Docker / Linux container 跑 mutmut) -----
# Reason: mutmut 3.x 不支援 Windows 原生 (issue #397) → 改在 Linux container 內跑。
# 解析: 容器內 pip install -e .[dev] + mutmut；本地 Python 跑 baseline_lock + analysis（不需 mutmut）。
# pip cache 掛載至宿主 ~/.cache/pip 避免每次重抓依賴。
# P0-1 修復：不再用 bash -c "<bashCmd>"（here-string 被截斷），改用獨立 shell script
#          + 結束時驗證 mutation_token_guard.log 是否含真實 mutmut 統計。
# Round 4 P1-AUDIT-R3-2 修復：SKIP 統一為整數哨兵 -1（避免字串混雜整數）
$rc1 = $SKIP_RC
# ADR-SD09-011 §2.2（R74）：先問「這一輪重測有沒有增益」，再決定要不要燒 4 分鐘。
# 判定與理由都由 Get-MutationRetestNeeded 產出並印進 log（取證：讓「今晚為何沒跑 mutation」
# 永遠有一行可 grep 的原因，而不是靜默消失）。
$mutRetest = Get-MutationRetestNeeded -HistoryPath (Join-Path $RepoRoot '.mutation_history.jsonl') -ToolsDir $PSScriptRoot
if ($script:DockerOK -and -not $mutRetest.Needed) {
  Log ("Skip mutation-test（監控角色，非失敗）：{0}；records={1} — 源碼一變動即自動恢復重測" -f `
    $mutRetest.Reason, $mutRetest.Records)
} elseif ($script:DockerOK) {
  Log ("mutation-test 本輪需要重測：{0}" -f $mutRetest.Reason)
  $PipCache = Join-Path $env:USERPROFILE '.cache\pip'
  if (-not (Test-Path $PipCache)) { New-Item -ItemType Directory -Force -Path $PipCache | Out-Null }
  $MutLog = Join-Path $RepoRoot 'mutation_token_guard.log'
  if (Test-Path $MutLog) { Remove-Item $MutLog -Force }
  $rc1 = Invoke-Stage 'mutation-test (Docker / Linux mutmut)' {
    Invoke-Native {
      docker run --rm `
        -v "${RepoRoot}:/workspace" -w /workspace `
        -v "${PipCache}:/root/.cache/pip" `
        -e LOG_FILE=mutation_token_guard.log `
        -e MODULE_PATH=autoclaude/plugins/token_guard `
        -e TESTS_DIR=tests/plugins/token_guard `
        python:3.11-slim bash /workspace/tools/run_mutmut_in_docker.sh
    }
    $dockerRc = $LASTEXITCODE
    # 驗證 mutmut log 真實性：呼叫 tools/validate_mutmut_log.py（可單元測試的 helper）。
    # graceful degradation：mutmut 全 survived 仍算真實 run（exit=0）；
    # 只有 log 全空 / 不存在 / 僅 help fallback / 0 mutant 時才算未跑（exit=2）。
    # 修補 SD_09 觀察期 #2 殘留缺陷：先前 regex 含 'mutmut' / 'to apply a mutant'
    # 過寬，會把 mutmut help fallback（90 bytes）誤判通過 → 假 pass。
    # TD-N02 修復（2026-06-12）：--require-version-marker — log 必須含
    # run_mutmut_in_docker.sh 版本守門通過標記（mutmut version OK: 2.4.3），
    # 防衛 mutmut 換版後輸出格式漂移仍假 pass（exit=3 取證可區分）。
    Invoke-Native { & $script:PyExe tools/validate_mutmut_log.py $MutLog --require-version-marker }
    $validateRc = $LASTEXITCODE
    if ($validateRc -ne 0) {
      # R10 QA-3（DEF-101-128）：原設 rc=2 與 Invoke-Stage「rc=2=WARN 不算 fail」及
      # R9 終端 exit 決策「rc=2 排除」相撞——「防假 pass 守門自身觸發」反而以 WARN
      # 綠出場（schtasks Last Result=0），正是 R9 修復要杜絕的形狀。log 驗證失敗＝
      # mutation 沒有真的跑＝真實失敗，改 rc=1。
      Log "mutation_token_guard.log 未含真實 mutmut 統計（validate_rc=$validateRc）— 標記 stage 失敗（避免假 pass）" 'ERROR'
      $global:LASTEXITCODE = 1
      return
    }
    Log "mutation_token_guard.log 通過真實性驗證（docker_rc=$dockerRc）"
    # SD_09 W1 QA #4：bitmask 判定改委派至 tools/mutmut_exit_code.py（SSOT），有完整單元測試。
    #   bit 0 (1) = exception / baseline crash（**真 fail**）
    #   bit 1 (2) = surviving > 0（預期）
    #   bit 2 (4) = surviving timeout > 0（容忍）
    #   bit 3 (8) = suspicious > 0（容忍）
    # 退出碼：0=正常結束 / 1=real_fail（bit0=1）
    Invoke-Native { & $script:PyExe tools/mutmut_exit_code.py classify $dockerRc }
    $exitClassifyRc = $LASTEXITCODE
    if ($exitClassifyRc -eq 1) {
      Log "mutmut 真實失敗（rc=$dockerRc，bit0=exception/baseline-crash）— 標記 stage fail" 'ERROR'
      $global:LASTEXITCODE = $dockerRc
      return
    }
    if ($dockerRc -ne 0) {
      Log "mutmut exit=$dockerRc 為 bitmask（survived/timeout/suspicious）— 屬觀察期預期狀態，不視為 stage fail"
    }
    # 清零避免 baseline_lock / analysis 後 stage rc 仍是非零被外層 Invoke-Stage 抓到當 fail
    $global:LASTEXITCODE = 0
    # SD_09 W3 Round 2 audit P1-2 修復（紀律 #7 cache fresh）：
    # require log mtime 在 1 小時內，避免讀到 stale mutation log（如前次 crash 殘留）
    Invoke-Native {
      & $script:PyExe tools/mutation_baseline_lock.py token_guard `
        --log mutation_token_guard.log `
        --history .mutation_history.jsonl `
        --baseline .mutation_baseline.toml `
        --require-log-mtime-within-seconds 3600
    }
    # SD_09 W2 nightly audit P0-2 修復：mutation_analysis.py 已移入 docker 內（mutmut 可用）
    # → 不再於 PS host 重複呼叫（Windows 上 subprocess "mutmut" FileNotFoundError → 全 "other"）。
    # backlog 由 docker container 產出，已寫入 mutation_backlog_token_guard.md。

    # SD_09 W3 Round 3 audit P2-4 修復：回流 mutation 5 行 counts 至主 nightly log。
    # SD_09 W3 Round 4 audit P0-AUDIT-R3-3 修復（紀律 #2 / #5）：
    #   原 `\([0-9]+\)` pattern 過寬 — 會抓 backlog 路徑（如 `compactor.py (13)`）+
    #   results 表頭 `Survived ?? (38)` → 主 log 回流 11 行雜訊污染統計。
    #   改用 marker section 擷取：以 `--- mutmut full counts (from cache; ...) ---` /
    #   `--- mutmut full counts (end) ---` 為邊界，僅擷取 5 行 Killed/Survived/...
    # SD_09 W1 ADR-SD09-010 §5 W1 修復（紀律 #4 SSOT 同構 + #5 跨工具對齊）：
    #   原 inline PowerShell 邏輯（4 分支 + regex marker section）改呼叫
    #   tools/mutmut_counts_parser.py Python helper（97 LOC + 7 case unit test 覆蓋）。
    #   helper 為 SSOT；本 ps1 區塊退化為 thin wrapper。任何邏輯變動同步更新 helper +
    #   重跑 tests/tools/test_mutmut_counts_parser.py（紀律 #4 鏡子被驗證）。
    if (Test-Path $MutLog) {
      $parserOutput = & $script:PyExe tools/mutmut_counts_parser.py $MutLog 2>&1
      $parserRc = $LASTEXITCODE
      foreach ($line in @($parserOutput)) {
        if ($null -ne $line -and "$line".Trim() -ne '') {
          if ("$line" -like '*WARN*' -or "$line" -like '*ERROR*') {
            Log "$line" 'WARN'
          } else {
            Log "$line"
          }
        }
      }
      if ($parserRc -ne 0) {
        Log "mutmut_counts_parser rc=$parserRc (non-zero)" 'WARN'
      }
      $global:LASTEXITCODE = 0
    }
  }
} else {
  Log 'Skip mutation-test（Docker 不可用）' 'WARN'
}

# ----- Stage 2: pg-e2e + AC4 collector (觀察期 #2) -----
# Round 4 P1-AUDIT-R3-2 修復：SKIP 統一為整數哨兵 -1
$rc2 = $SKIP_RC
if ($script:DockerOK) {
  $rc2 = Invoke-Stage 'pg-e2e + AC4 collector' {
    # SD_09 W3 Round 19 audit P0-AUDIT-R18-1 修復（紀律 #1 / #14 StrictMode 3.0 $null.Property）：
    # 原 `(Get-Command alembic.exe -ErrorAction SilentlyContinue).Source` 在 schtasks 自動跑
    # 場景下 PATH 不含 pyenv shims → Get-Command 回 $null → `.Source` 拋 PropertyNotFoundException
    # （StrictMode 3.0 對 $null.Property 嚴格）→ 整個 stage 36ms 內 crash。
    # 修復：兩步式拆解 — 先 Get-Command 賦值至變數，再 if 判斷後取 .Source。
    # 同 line 376 fallback path（-ErrorAction Stop）也對齊兩步式（避免 cmdlet exception 走 catch）。
    # DEF-200-689：alembic 一律走 `python -m alembic`（與 local_ci_gate／run_local_nightly.sh 同形），
    # 不再依賴 .venv\Scripts\alembic.exe 殼——根層 .venv 依 ONBOARDING §5 只裝 `.[dev,notifications]`、
    # 沒有 PG extras，exe 殼不存在是常態；舊寫法只印一行 ERROR 就往下撞 seed_kb 的 traceback，
    # 連 4 夜 LastTaskResult=1 卻看不出缺什麼。改為先 preflight 整條 PG 工具鏈（alembic／sqlalchemy／
    # psycopg2／asyncpg／pgvector），缺件即大聲印出補裝指令；nightly 的 cwd 是 AutoClaude/，
    # 其下 alembic/ 目錄無 __init__.py（namespace），不會遮蔽 site-packages 的正式套件（真機實測 -m 可跑）。
    $pgToolchainOk = $false
    if ($script:PyExe) {
      & $script:PyExe -c "import alembic.config, sqlalchemy, psycopg2, asyncpg, pgvector" 2>$null
      $pgToolchainOk = ($LASTEXITCODE -eq 0)
    }
    if ($pgToolchainOk) {
      # P1-4：DSN 預設已是 sync，alembic 跑完後 swap 為 asyncpg
      $syncDsn  = 'postgresql://autoclaude:autoclaude@localhost:5432/autoclaude'
      $asyncDsn = 'postgresql+asyncpg://autoclaude:autoclaude@localhost:5432/autoclaude'
      $env:AUTOCLAUDE_DB_DSN = $syncDsn
      Invoke-Native { & $script:PyExe -m alembic upgrade head }
      $env:AUTOCLAUDE_DB_DSN = $asyncDsn
    } else {
      Log "PG 工具鏈缺件（解譯器 $($script:PyExe) 無法 import alembic／sqlalchemy／psycopg2／asyncpg／pgvector）；跳過 alembic upgrade，本 stage 必紅。補裝：uv pip install --python <根層 .venv 的 python> 'sqlalchemy>=2.0,<2.1' 'asyncpg>=0.29' 'psycopg2-binary>=2.9' 'alembic>=1.13' 'mako<1.4' 'pgvector>=0.3'（清單同 AutoClaude/pyproject.toml 的 postgres＋pgvector extras）" 'ERROR'
    }
    # seed 100 筆 1024-dim mock 向量（idempotent；已有資料時自動跳過）
    $syncDsn = 'postgresql://autoclaude:autoclaude@localhost:5432/autoclaude'
    Invoke-Native { & $script:PyExe tools/seed_kb.py --mock-pg-seed --pg-dsn $syncDsn }
    # SD_09 W3 nightly audit P1-CACHE-1 修復（紀律 #7 cache fresh）：
    # 跑前移除舊 .ac4_junit.xml 避免 pytest 中途 crash 留下舊 junit →
    # ac4_nightly_collector 解出舊資料 → 假 pass
    if (Test-Path '.ac4_junit.xml') {
      Remove-Item '.ac4_junit.xml' -Force -ErrorAction SilentlyContinue
      Log '.ac4_junit.xml 移除（強制 fresh）'
    }
    # R10 QA-4（DEF-101-129）：recall pytest rc 以 [ref] 捕捉（D-10 模式）——原本其
    # rc 被 collector（main() 恆 return 0）/ progress_check（連續 ≥3 次未達綠線才
    # 非零）覆蓋，單日真紅 → stage rc=0 假綠；CI 對等 job 該 step 是當場硬紅。
    # DEF-200-274 D5/X1：本 stage 以下四個單檔／窄範圍 pytest 呼叫一律停用 xdist——
    # `pyproject.toml` 全域 addopts 帶 `-n auto --dist worksteal`，PG 在場時 conftest
    # 的 X1 守門會因非 loadgroup 分群直接 UsageError（與直譯器裝了什麼套件無關，
    # 純粹是「窄範圍單檔呼叫」與「全域 loadgroup 分群設定」的形狀衝突）。
    # 🔴 DEF-200-302 訂正：本段原句「且 Windows nightly 依 DEF-101-506 走 PATH 上的
    # pyenv 全域 python，該直譯器不保證裝了 xdist」已因 nightly 改為釘死根層 .venv
    # 而不再成立——根 .venv 與 pyenv 全域對 xdist 皆 PRESENT（同批修法實測）；但上面
    # 那條 X1 分群衝突才是本規則存在的主因，故 `-p no:xdist -o addopts=` 這兩個旗標
    # 仍然必要，不因直譯器換了就能拿掉。
    # `-p no:xdist` 與 `-o addopts=` 兩者缺一不可（ini 殘留 addopts 會讓 argparse
    # 認不得 -n/--dist 而報 unrecognized arguments；同 local_ci_gate.gate_pg() 理由）。
    $recallRcRef = [ref] 0
    Invoke-Native {
      & $script:PyExe -m pytest tests/integration/test_pgvector_real_recall.py `
        -v --tb=short -m pg_real --junitxml=.ac4_junit.xml -p no:xdist -o addopts=
    }
    $recallRcRef.Value = $LASTEXITCODE
    # DEF-101-856（2026-10-13）廢止了 `test_pgvector_hnsw_recall.py` 的 T1／T2 `[DEBT]` stub，
    # 推翻 R88 當年的「保留＋同輪建自動通道」：該檔現在只剩 5 個純單元 case（fake SQL、不連
    # 任何 DB），本呼叫保留為窄範圍單檔回歸，預期結果＝全綠（5 通過），不再是 skip。
    # 🔴 **刻意不併入上面那次 `-m pg_real` 呼叫**：本檔一個 `pg_real` marker 都沒有，
    #    併進去會被整檔 deselect ⇒ 一支都不跑（本 stage 已對 contract 測試踩過同一個坑，
    #    見下方 R9 複審那段）。
    # 🔴 **也不寫 .ac4_junit.xml**：那份 junit 是 AC4 觀察期的取證，非 recall／p95 的結果
    #    混入會讓 collector 誤降 status（同上，理由與 contract 那次逐字同一條）。
    # recall@10／p95 的真斷言住上面那次呼叫的 `test_pgvector_real_recall.py`（100 列 mock-1024
    # 語料；≥1k 列真實 BGE-M3 僅剩人工 release gate），本行只讓純單元 adapter 回歸被跑到。
    $hnswRcRef = [ref] 0
    Invoke-Native {
      & $script:PyExe -m pytest tests/integration/test_pgvector_hnsw_recall.py -v --tb=short -rs `
        -p no:xdist -o addopts=
    }
    $hnswRcRef.Value = $LASTEXITCODE
    # R9 複審 (a)：pg-e2e stage 補 PG contract 測試（AUTOCLAUDE_TEST_PG_DSN 於本
    # stage 前已設好）。刻意獨立呼叫、不併入上面的 recall pytest：① 該檔無
    # pg_real marker，併入 `-m pg_real` 會被整檔 deselect（假接線）；② 不寫
    # .ac4_junit.xml，避免 contract 結果污染 ac4_nightly_collector 的 AC4 觀察期
    # 取證（collector 對 junit 內任一 failure/skip 都會降級 status）。
    # rc 以 [ref] 捕捉（D-10 模式），stage 末端還原，不被 collector /
    # progress_check 的 rc 蓋掉（紀律 #1 真實 rc）。
    #
    # R77-05：選擇面自「一支檔」擴到「該支 ＋ tests/contract/test_alembic_*.py」。
    # WHY：本 stage 的 DSN 到這裡才就緒（Stage L 刻意跑在四個 env 之前，見 :1144-1149
    # 的 P1-4 說明；alembic 之後才 swap 成 asyncpg），而先前只跑一支檔 ⇒ 五支
    # migration 契約（0007/0008/0010/0011/0012）＋鏈完整性鎖每晚照樣以「需設定
    # AUTOCLAUDE_DB_DSN／AUTOCLAUDE_TEST_PG_DSN」被 skip 掉。它們在雲端的唯一通道是
    # autoclaude-ci 的 pg-contract job，而該通道在 Actions 帳務停擺期間一次都沒跑成
    # ⇒ 這批的實際覆蓋是 0。本輪實測邊際成本：1.69s → 2.12s（多跑 60 支）。
    # 🔴 用 Get-ChildItem 現場列舉、不寫 glob 字面：PowerShell **不**對原生命令做萬用
    # 字元展開，`tests/contract/test_alembic_*.py` 會被原樣交給 pytest 並當成不存在的
    # 路徑（＝靜默少跑）。列舉數低於下限即判本 stage 失敗，不讓選擇面靜默縮回一支檔。
    # 下限＝實測 6 支保留一支合法退場的餘裕；真要減檔請連同本常數一起下修並說明。
    $ALEMBIC_CONTRACT_FLOOR = 5
    $contractFiles = @('tests/contract/test_pg_state_repository_contract.py')
    $alembicContractFiles = @(
      Get-ChildItem -Path (Join-Path $RepoRoot 'tests\contract') -Filter 'test_alembic_*.py' `
        -File -ErrorAction SilentlyContinue | ForEach-Object { 'tests/contract/' + $_.Name }
    )
    $contractRcRef = [ref] 0
    if ($alembicContractFiles.Count -lt $ALEMBIC_CONTRACT_FLOOR) {
      Log ("[PG-CONTRACT] tests/contract 只列舉到 {0} 支 test_alembic_*.py（下限 {1}）——選擇面疑似靜默縮小（目錄改名／檔名不符），計入本 stage 失敗" -f $alembicContractFiles.Count, $ALEMBIC_CONTRACT_FLOOR) 'ERROR'
      $contractRcRef.Value = 1
    } else {
      $contractFiles += $alembicContractFiles
      Log ("[PG-CONTRACT] 本輪選擇面 {0} 支：{1}" -f $contractFiles.Count, ($contractFiles -join ' '))
      Invoke-Native {
        & $script:PyExe -m pytest @contractFiles -v --tb=short -rs -p no:xdist -o addopts=
      }
      $contractRcRef.Value = $LASTEXITCODE
    }
    Invoke-Native {
      & $script:PyExe tools/ac4_nightly_collector.py `
        --junit-xml .ac4_junit.xml `
        --history .ac4_history.jsonl
    }
    # SD_09 W2 audit P0-AUDIT-08 修復：不再 swap，progress_check 已綁定 AUTOCLAUDE_STRICT_P95_THRESHOLD_MS
    # 雙軌 env 在 ps1 開頭已分別設定（80 採集 / 50 升級）
    Invoke-Native {
      & $script:PyExe tools/ac4_progress_check.py `
        --history .ac4_history.jsonl --json
    }
    # SD_09 W3 zero-trust audit F2 修復（2026-05-24）：當 ready_for_labeled_pr 首次達標時，
    # 主動發告警提示需 PM 拍板啟用 AC4 workflow（autoclaude-pg-e2e-on-label.yml 雖技術上 active，
    # 但 PM approval ceremony 為議題 C 升級的硬性程序）。
    # 紀律 #3「PASS 聲稱必須引用 RunId log 行號」— 此告警同步寫入 nightly_latest.log 留下取證軌跡。
    try {
      # SD_09 W3 Round 8 audit P2-NEW-2 修復（紀律 #1 取證可見性）：
      # 原 `2>$null` 抑制 ac4_progress_check.py stderr → legacy_lenient 等 warning 被吃掉，
      # 違反「fallback 路徑必須留證」精神。改 `2>&1` 把 stderr 與 stdout 合流；
      # warning 行（非 JSON）被 ConvertFrom-Json 跳過前，先 Log 為 INFO 留入 nightly_latest.log。
      #
      # SD_09 W3 Round 9 audit P2-R9-1 修復（紀律 #4「驗證鏡子自身要被驗證」）：
      # 本區塊 F2 OK / F2 ALERT / F2 stderr / F2 WARN 4 條分支邏輯與
      # tools/ac4_nightly_alert_parser.py 同構（SSOT 樣板）。任一邏輯變動須同步：
      #   1. tools/ac4_nightly_alert_parser.py
      #   2. tests/tools/test_ac4_nightly_alert_parser.py（16 cases）
      # 否則 nightly 端與 helper 端 drift → audit 取證錯位。
      #
      # SD_09 W3 Round 10 audit P2-R10-1 修復（紀律 #4 SSOT 同構嚴格對齊）：
      # 原 `StartsWith('{') -or StartsWith('[')` 接受兩種 JSON 起點，但 helper 只接受 `{`
      # （理由：stderr warning 常以 `[ac4_progress_check] WARN:` 開頭，若接受 `[` 會誤判
      # 為 JSON array 起點 → ConvertFrom-Json 失敗走 catch → 假 F2 WARN）。
      # 現對齊 helper line 51：僅接受 `{` 為 JSON 起點；以 `[` 開頭的行進 stderr 攔截。
      # ac4_progress_check.py --json 永遠回 dict（非 list），故拒絕 `[` 不影響合法 JSON。
      #
      # R73（DEF-101-775）：「見到第一個 `{` 後面全收」在此處同樣成立——排在 JSON
      # **之後**的 stderr 會被接進 $ac4JsonLines（走不到 else 分支、不會進 [F2 stderr]
      # log），ConvertFrom-Json 炸掉後由 catch 印成「假 F2 WARN」，正是上方註解要防的
      # 那個結果、只是觸發方向相反。改為「收到第一個能成功 parse 的 JSON 就停」，
      # 其後的行照舊走 [F2 stderr] 記錄（此處刻意保留 else 分支，取證能力不減）。
      $ac4Raw = & $script:PyExe tools/ac4_progress_check.py --history .ac4_history.jsonl --json 2>&1 | Out-String
      $ac4Lines = $ac4Raw -split "`n"
      $ac4JsonLines = @()
      $ac4Out = ''
      foreach ($line in $ac4Lines) {
        $trim = $line.Trim()
        if ($trim -eq '') { continue }
        if ($ac4Out -ne '') { Log "[F2 stderr] $trim"; continue }
        if ($trim.StartsWith('{') -or $ac4JsonLines.Count -gt 0) {
          $ac4JsonLines += $line
          $candidate = ($ac4JsonLines -join "`n")
          try { $candidate | ConvertFrom-Json -ErrorAction Stop | Out-Null; $ac4Out = $candidate } catch { }
        } else {
          Log "[F2 stderr] $trim"
        }
      }
      if ($ac4Out -eq '') { throw "AC4 輸出無可解析 JSON（rc/輸出見上方 [F2 stderr] 行）" }
      $ac4Json = $ac4Out | ConvertFrom-Json
      if ($ac4Json.ready_for_labeled_pr -eq $true) {
        Log "[F2 ALERT] AC4 觀察期 #2 已達標 ready_for_labeled_pr=true (tolerant<60ms streak=$($ac4Json.tolerant_streak)/14 observation<50ms streak=$($ac4Json.observation_streak)/14; ADR-SD09-008 v0.4 ACCEPTED) — 需 PM 確認啟用 autoclaude-pg-e2e-on-label.yml workflow 並紀錄至 docs/06_quality/SD09_AC4_Activation_Approval.md" 'WARN'
      } else {
        Log "[F2 OK] AC4 觀察期 #2 累計中 status=$($ac4Json.status) tolerant<60ms streak=$($ac4Json.tolerant_streak) observation<50ms streak=$($ac4Json.observation_streak) days=$($ac4Json.observation_days) reasons=$($ac4Json.reasons -join '; ')"
      }
    } catch {
      Log "[F2 WARN] AC4 readiness 解析失敗：$_" 'WARN'
    }
    # R9 複審 (a)：contract 測試失敗必須反映到 stage rc（不被 F2 區塊尾端的
    # $LASTEXITCODE 蓋掉；紀律 #1 真實 rc）
    if ($contractRcRef.Value -ne 0) {
      Log "PG contract 測試失敗 rc=$($contractRcRef.Value) — 標記 stage fail" 'ERROR'
      $global:LASTEXITCODE = $contractRcRef.Value
    }
    # R10 QA-4（DEF-101-129）：recall 失敗同樣反映到 stage rc（單日真紅即翻紅，
    # 不再等 progress_check 連紅 3 天的間接訊號）
    if ($hnswRcRef.Value -ne 0) {
      Log "pgvector HNSW recall 測試失敗 rc=$($hnswRcRef.Value) — 標記 stage fail" 'ERROR'
      $global:LASTEXITCODE = $hnswRcRef.Value
    }
    if ($recallRcRef.Value -ne 0) {
      Log "pgvector recall 測試失敗 rc=$($recallRcRef.Value) — 標記 stage fail" 'ERROR'
      $global:LASTEXITCODE = $recallRcRef.Value
    }
  }
} else {
  Log 'Skip pg-e2e（Docker 不可用）' 'WARN'
}

# 回填後自己提交（OI-20261223-023）：寫追蹤檔的 stage 之後各呼叫一次（冪等），不併進 stage rc。
# 核對不過／git 鎖占用 ⇒ 不提交、記旗標，END 決策計失敗。
$script:BackfillCommitFailed = $false
function Invoke-NightlyBackfillCommit {
  $tool = Join-Path $MonorepoRoot 'tools\autopilot.py'
  if (-not $script:PyExe -or -not (Test-Path $tool)) {
    Log '[NIGHTLY-COMMIT] python 或 tools\autopilot.py 缺席——回填未提交' 'ERROR'
    $script:BackfillCommitFailed = $true
    return
  }
  Invoke-Native { & $script:PyExe $tool nightly-commit }
  if ($LASTEXITCODE -ne 0) {
    Log "[NIGHTLY-COMMIT] rc=$LASTEXITCODE——回填未提交，原因見上方 [nightly-commit]" 'ERROR'
    $script:BackfillCommitFailed = $true
  }
  $global:LASTEXITCODE = 0
}

# ----- Stage 3: perf-baseline-nightly -----
# OI-20261225-008：本 stage 的成敗只由同機 A/B 閘（tools/perf_ab_gate.py --local-state）決定，
# 判準與選基準都住 python（ADR-SD08-003 §2.10）。pytest 採樣與 perf_baseline_lock 照跑（季度
# 趨勢）；perf_regression_check 的絕對毫秒比對只印不判（2ms 量級抖動，常假紅）。
# SD_09 W2 audit P1-AUDIT-17 修復：紀律 #7 cache fresh
# 跑前移除舊 perf_results.json 避免「舊 results + 當次 crash → 老資料騙過驗證」
if (Test-Path 'perf_results.json') {
  Remove-Item -Path 'perf_results.json' -Force -ErrorAction SilentlyContinue
  Log 'perf_results.json 移除（強制 fresh）'
}
$rc3 = Invoke-Stage 'perf-baseline' {
  Invoke-Native { & $script:PyExe -m pytest tests/perf/ -v --tb=short -m perf -p no:xdist -o addopts= }
  # TD-N01 修復（2026-06-12，AutoClaude_Improving_012 Phase 0）：
  # 對齊 ci.yml「Verify perf_results.json present」step — pytest 跑完後強制驗證
  # perf_results.json 確實由 tests/perf/conftest.py pytest_sessionfinish hook 產出。
  # 缺檔 = 本次採集無效（紀律 #1 真實失敗，不可讓後續 regression check 的
  # 「baseline 或 results 不存在」WARN 分支把 stage 染綠）→ stage rc=1。
  if (-not (Test-Path 'perf_results.json')) {
    Log 'perf_results.json 缺失 — tests/perf/conftest.py pytest_sessionfinish hook 應產生此檔（對齊 ci.yml Verify perf_results.json present；TD-N01）— 標記 stage fail' 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  Log 'perf_results.json present（TD-N01 強制驗證通過）'
  # SD_09 W2 D-10 修復：使用 [ref] 變數 capture regression rc，避免 baseline_lock 跑完後 LASTEXITCODE 被覆蓋
  $regressionRcRef = [ref] 0
  $baselineLockRcRef = [ref] 0
  if ((Test-Path .perf_baseline.toml) -and (Test-Path perf_results.json)) {
    Invoke-Native {
      & $script:PyExe tools/perf_regression_check.py perf_results.json .perf_baseline.toml `
        --comment-out perf_regression_comment.md `
        --streak-file .perf_unmeasured_streak.json
    }
    $regressionRcRef.Value = $LASTEXITCODE
  } else {
    Log 'baseline 或 results 不存在；首次跑請手動 perf_baseline_lock' 'WARN'
  }
  # SD_09 W2-#1：samples=20 累積；連續 7 次達標自動 lock .perf_baseline.toml
  # 紀律 #1：baseline_lock 是觀察期工具（不影響 stage rc）
  if (Test-Path perf_results.json) {
    $shortSha = if ($sha) { $sha } else { 'unknown' }
    Invoke-Native {
      & $script:PyExe tools/perf_baseline_lock.py `
        --results perf_results.json `
        --history .perf_history.jsonl `
        --baseline .perf_baseline.toml `
        --git-sha $shortSha
    }
    $baselineLockRcRef.Value = $LASTEXITCODE
    # SD_09 W2 D-10 雙印佐證：明確 log 兩個 rc 來源，避免 nightly summary 之 perf=0 與內部 BLOCK 信號矛盾
    Log "[perf] regression_check_rc=$($regressionRcRef.Value)（只印不判）, baseline_lock_rc=$($baselineLockRcRef.Value)" 'INFO'
  }
  # 成敗：同機 A/B 閘。基準＝上次通過的提交，通過才更新（量的是已提交的 HEAD，不是工作樹）。
  Invoke-Native {
    & $script:PyExe tools/perf_ab_gate.py --local-state .perf_ab_local_base.json --report-dir perf_ab
  }
  $abGateRc = $LASTEXITCODE
  # 閘只回 0／1／3；2 是 argparse 或找不到腳本，Invoke-Stage 會把 2 當 WARN，改記 1。
  if ($abGateRc -eq 2) { $abGateRc = 1 }
  Log "[perf] ab_gate_rc=$abGateRc（本 stage 成敗依此；報告 AutoClaude/perf_ab/perf_ab_report.md）" 'INFO'
  $global:LASTEXITCODE = $abGateRc
}

Invoke-NightlyBackfillCommit

# ----- 觀察期 #3 drift_log 被動掃描（每次 < 1 sec）-----
# SD_09 W3 nightly audit P0-DRIFT-1 修復（紀律 #1 / #3 / 跨 stage 一致性）：
#   Docker 不可用時與 mutation/pg-e2e stage 模式對齊 — 外層先賦值 'SKIP'，僅
#   Docker 可用時才走 Invoke-Stage；不可用時 WARN log + 呼叫 drift_log_snapshot
#   寫一筆 table_missing=True 的 N/A record（passed=False，不計入觀察期 #3 天數）。
#   原本 Docker 不可用時 stage 跑 15ms 跳過 if 區塊 → rc=0 → summary `drift=0`
#   給人「綠燈 = 觀察期 #3 進帳一天」假象，違反紀律 #1（stage rc 必須區分真實
#   成功 vs 工具標準回報）+ 紀律 #3（PASS 必須引取證）。
# Round 4 P1-AUDIT-R3-2 修復：SKIP 統一為整數哨兵 -1
$rc4 = $SKIP_RC
if ($script:DockerOK) {
  $rc4 = Invoke-Stage 'drift_log-scan (觀察期 #3)' {
    # SD_09 W0 二次 audit P1-I 修復：先驗證 drift_log 表存在
    # SD_09 W2 audit P1-AUDIT-22 修復：保留 psql stderr（紀律 #1）
    $tableQuery = docker exec $script:UsedContainer psql -U autoclaude -d autoclaude -t -c `
      "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name='drift_log');" 2>&1
    $psqlRc = $LASTEXITCODE
    $tableExistsClean = ($tableQuery | Out-String).Trim()
    if ($psqlRc -ne 0) {
      Log "drift_log 表存在性查詢失敗 (rc=$psqlRc): $tableExistsClean — 標記 stage fail（紀律 #1）" 'ERROR'
      $global:LASTEXITCODE = $psqlRc
      return
    }
    if ($tableExistsClean -ne 't') {
      Log 'drift_log 表不存在（alembic_version 落後 0013_drift_log）— 標記 N/A 並回 rc=2 (WARN)，不計入觀察期 #3 天數' 'WARN'
      # SD_09 W2 nightly audit P1-5 修復：寫入 jsonl 持久化（table_missing=True → passed=False）
      Invoke-Native {
        & $script:PyExe tools/drift_log_snapshot.py --severity-count 0 --table-missing `
          --history .drift_log_history.jsonl
      }
      # SD_09 W3 Round 3 audit P1-3 修復：table_missing 不可回 rc=0（語意衝突 — snapshot 標
      # passed=False 但 stage 回綠 → summary 「drift=0」假象綠燈）。改回 rc=2 (WARN)，
      # Invoke-Stage rc=2 視為 WARN 不算 fail（紀律 #1 / line 145）。
      $global:LASTEXITCODE = 2
      return
    }
    $cntQuery = docker exec $script:UsedContainer psql -U autoclaude -d autoclaude -t -c `
      "SELECT COUNT(*) FROM drift_log WHERE severity != 'info';" 2>&1
    $cntRc = $LASTEXITCODE
    if ($cntRc -eq 0) {
      $n = ($cntQuery | Out-String).Trim()
      Log "drift_log severity!='info' rows = $n"
      if ([int]$n -gt 0) { Log "drift_log 非零！觀察期 #3 違反" 'ERROR' }
      # SD_09 W2 nightly audit P1-5 修復：持久化累計（紀律 #2 — 完整證據）
      # 觀察期 #3「30 天零事件」需 jsonl 累計可審計，不能只靠 ps1 log 末筆
      Invoke-Native {
        & $script:PyExe tools/drift_log_snapshot.py --severity-count $n `
          --history .drift_log_history.jsonl
      }
    } else {
      Log "drift_log 查詢失敗 (rc=$cntRc): $(($cntQuery | Out-String).Trim())" 'ERROR'
    }
    # 預期分支 → 清 $LASTEXITCODE 避免污染後續 stage rc
    $global:LASTEXITCODE = 0
  }
} else {
  Log 'Skip drift_log-scan（Docker 不可用）— 寫 N/A jsonl，不計入觀察期 #3 天數' 'WARN'
  # P0-DRIFT-1：Docker 不可用時也持久化一筆 table_missing record（passed=False），
  # 確保 .drift_log_history.jsonl 累計可審計 = mutation/pg-e2e SKIP 對稱語意。
  # R44 二審修復（P1）：此呼叫不在任何 Invoke-Stage try/catch 保護範圍內（本分支
  # 是 Docker-不可用 if/else 的頂層程式碼，不像其餘 python 呼叫點包在 Invoke-Stage
  # 的 scriptblock 裡）——若 $script:PyExe 為 $null，直接 `& $null` 會拋未捕捉例外，
  # 中止整支腳本（Stage 5/6/Cleanup/summary 全部不會執行），波及範圍遠大於單一
  # stage 失敗，故此處需顯式判斷而非仰賴 Invoke-Stage 既有的例外捕捉機制。
  if ($script:PyExe) {
    Invoke-Native {
      & $script:PyExe tools/drift_log_snapshot.py --severity-count 0 --table-missing `
        --history .drift_log_history.jsonl
    }
  } else {
    Log 'python 不可用，無法寫入 drift_log table_missing N/A 記錄（.drift_log_history.jsonl 本次不會新增記錄）' 'ERROR'
  }
  # SD_09 W3 Round 3 audit P1-3 修復：rc=0 → rc4 由 'SKIP' 變綠 → summary `drift=SKIP`
  # 已正確；無需改變外層 rc4='SKIP'（已在 line 425 設定）。本分支不寫入 rc，保持 SKIP 語意。
}

# ----- Stage 5: observability-snapshot（D-16 / W5 雙條件 (1a) 30 天取證）-----
# 每日寫 1 筆至 .observability_history.jsonl；同日去重；30 天起算 2026-05-22
$rc5 = Invoke-Stage 'observability-snapshot' {
  Invoke-Native { & $script:PyExe tools/observability_snapshot.py }
  $snapRc = $LASTEXITCODE
  if ($snapRc -ne 0) { return }   # 保留 snapshot 真實 rc（紀律 #1）
  # TD-N03 修復（2026-06-12，AutoClaude_Improving_012 Phase 0）：整合驗證 —
  # observability_snapshot.py 以 UTC ISO timestamp 寫入並同 UTC 日去重後 append 至末行，
  # 故 stage 成功後 .observability_history.jsonl 最後一筆 ts 的 UTC 日期必須等於今日；
  # 否則 snapshot「印 OK 但實際未落盤」假綠（紀律 #4 鏡子被驗證）→ stage rc=1。
  $histPath = Join-Path $RepoRoot '.observability_history.jsonl'
  if (-not (Test-Path $histPath)) {
    Log ".observability_history.jsonl 不存在 — snapshot 宣稱成功但未落盤 — 標記 stage fail（TD-N03）" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  # 已知接受風險：跨 UTC 午夜秒級窗口可能 false fail（fail-loud 方向，重跑即解）。
  $todayUtc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd')
  $lastDate = ''
  $lastTs = ''
  try {
    $obsLines = @(Get-Content -Path $histPath -ErrorAction Stop | Where-Object { $_.Trim() -ne '' })
    if ($obsLines.Count -gt 0) {
      $lastRecord = $obsLines[$obsLines.Count - 1] | ConvertFrom-Json
      # StrictMode 3.0：PSCustomObject 缺 ts 屬性會拋 PropertyNotFoundException → 由 catch 接住
      $lastTs = [string]$lastRecord.ts
      $lastDate = [datetime]::Parse($lastTs).ToUniversalTime().ToString('yyyy-MM-dd')
    }
  } catch {
    Log "observability 整合驗證：jsonl 末筆解析失敗：$_ — 標記 stage fail（TD-N03）" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  if ($lastDate -eq $todayUtc) {
    Log "observability 整合驗證通過：末筆 ts=$lastTs（UTC date=$lastDate = today）（TD-N03）"
    $global:LASTEXITCODE = 0
  } else {
    Log "observability 整合驗證失敗：末筆 UTC date='$lastDate' != today '$todayUtc'（ts='$lastTs'）— 標記 stage fail（TD-N03）" 'ERROR'
    $global:LASTEXITCODE = 1
  }
}

# ----- Stage 6: AISDLC_SDD FSM chaos（R10 QA-6 / DEF-101-131）-----
# CI 停擺（DEF-101-081）期間，aisdlc-sdd-fsm-chaos-nightly.yml（Rule 9.9.4「必跑、
# 連 3 日失敗鎖 main」）零本地補償——FSM runtime 只在 chaos 情境破壞有界停機的
# 迴歸，pre-push（-m "not chaos"）永遠測不到。本 stage 鏡射該 workflow 兩步
# （pytest -m chaos + 100 輪 chaos_runner sweep；範圍同該 workflow＝僅 v0.01；
# 2026-07-17 實測合計 <1 分鐘）。seed 用 UTC 日期（鏡射 CI date-seed，可重現）。
# 不依賴 Docker，恆跑。
$rcChaos = Invoke-Stage 'sdd-fsm-chaos (鏡射 aisdlc-sdd-fsm-chaos-nightly)' {
  $sddV001 = Join-Path (Split-Path -Parent $RepoRoot) 'AISDLC_SDD\AISDLC_SDD_v0.01'
  if (-not (Test-Path $sddV001)) {
    Log "找不到 $sddV001 — SDD chaos 補償無法執行" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  $chaosSeed = (Get-Date).ToUniversalTime().ToString('yyyyMMdd')
  Push-Location $sddV001
  try {
    # `-p no:xdist`：本樹無 addopts 強制平行，加此旗標只是把「本來就序列跑」
    # 的事實顯式化（零行為改變），供 pytest 呼叫站點普查鎖辨識為刻意序列。
    Invoke-Native { & $script:PyExe -m pytest tools/fsm_runtime/tests/ -m chaos -q -p no:xdist }
    $chaosPytestRc = $LASTEXITCODE
    Invoke-Native {
      & $script:PyExe -m tools.fsm_runtime.chaos_runner --rounds 100 --seed $chaosSeed --json |
        Out-File -Encoding utf8 chaos-report.json
    }
    $chaosSweepRc = $LASTEXITCODE
    # 鏡射 CI 的 bounded 摘要行（report 無效 JSON 時此步非零＝取證失敗）
    # 🔴 禁用 %-formatting（DEF-101-503，2026-07-27 Windows 實機根因）：$script:PyExe 解析到的
    # `python` 在 pyenv-win 下是 **python.bat** shim，batch 會先吃掉命令列裡的 `%`，
    # `'...%s...' % (...)` 到 Python 手上已變成 `'...'(...)` → SyntaxWarning
    # 'str' object is not callable + TypeError，parse_rc=1。chaos 測試本身 34 支
    # 全過（pytest_rc=0 sweep_rc=0），卻讓整個 sdd-fsm-chaos stage 恆紅、進而讓
    # 每天早上 dev_start 的心跳哨兵報「上一輪 nightly 失敗」，把真訊號淹掉。
    # 一律改用 .format()／f-string（不含 `%`），shim 與真 python.exe 皆正確。
    Invoke-Native {
      & $script:PyExe -c "import json; d=json.load(open('chaos-report.json', encoding='utf-8-sig')); print('chaos sweep bounded={}/{} avg_tokens={} max_steps={}'.format(d['bounded_rounds'], d['total_rounds'], d['avg_tokens'], d['max_steps']))"
    }
    $chaosParseRc = $LASTEXITCODE
    if ($chaosPytestRc -ne 0 -or $chaosSweepRc -ne 0 -or $chaosParseRc -ne 0) {
      Log ("SDD chaos 補償失敗：pytest_rc={0} sweep_rc={1} parse_rc={2}" -f $chaosPytestRc, $chaosSweepRc, $chaosParseRc) 'ERROR'
      $global:LASTEXITCODE = 1
    } else {
      $global:LASTEXITCODE = 0
    }
  } finally {
    Pop-Location
  }
}

# ----- Stage 6b: AISDLC_SDD FSM chaos — LATEST 軌（DEF-200-379，觀察期）-----
# 上方 Stage 6 只鏡射 aisdlc-sdd-fsm-chaos-nightly.yml 的凍結基線軌
# （AISDLC_SDD_v0.01）；雲端已於 DEF-200-379 加開獨立 `chaos-latest` job 覆蓋
# LATEST 演化版（觀察期：連續 7 次排程 run，失敗不計入 Rule 9.9.4「連 3 日鎖
# main」）。本機 nightly **沒有**鎖 main 機制，故本軌不需要對應的觀察期豁免
# ——失敗就照一般 stage 語意計入 exit（見下方 finalFailures，欄位名
# `sdd_chaos_latest` 與凍結基線軌 `sdd_chaos` 分開，讀者可分辨是哪一軌紅）。
# LATEST 版本號一律現查 `scripts/sdd_version.py`（AISDLC_SDD/CLAUDE.md〈版本
# 狀態〉），不寫死。LATEST 的 `tools/fsm_runtime/snapshot.py::
# save_abort_report()` 已改原子寫入，不受凍結基線那個共享 tmp 檔競態影響，
# 故帶 `-n auto --dist worksteal`（worker 數走 cpu_budget SSOT，鏡射
# ci-gate.sh／aisdlc-sdd-fsm-chaos-nightly.yml 的
# `[cpu_budget] broadcast workers=N source=cpu_budget` 可稽核字面；本機
# 2026-09-24 對 AISDLC_SDD_v0.30 連續 10 次實測全綠，rc=0、34 passed、
# wall 16.3~17.6s，見 DEF-200-379 回報）。
$rcChaosLatest = Invoke-Stage 'sdd-fsm-chaos-latest（DEF-200-379 觀察期）' {
  $monoRootChaos = Split-Path -Parent $RepoRoot
  $sddRootChaos = Join-Path $monoRootChaos 'AISDLC_SDD'
  $sddVersionScript = Join-Path $sddRootChaos 'scripts\sdd_version.py'
  if (-not $script:PyExe) {
    Log "python 不可用 — SDD chaos LATEST 軌無法執行" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  if (-not (Test-Path $sddVersionScript)) {
    Log "找不到 $sddVersionScript — SDD chaos LATEST 軌無法解析版本" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  # 同 Get-MutationLockGate 既有慣例：緊接原生呼叫捕捉 $LASTEXITCODE（R73「讀 rc
  # 禁接管線」——這裡的管線末端是 cmdlet Out-String 而非 Add-Content 一類會覆寫
  # $LASTEXITCODE 的 cmdlet，且捕捉點與呼叫點之間無其他原生指令插入）。
  $sddLatestRaw = & $script:PyExe $sddVersionScript 2>&1 | Out-String
  $sddLatestRc = $LASTEXITCODE
  $sddLatestName = $sddLatestRaw.Trim()
  # QA／SD 複審 P2：rc≠0（sdd_version.py **真的執行失敗**）與「rc=0 但輸出空白」
  # 前一版被合併成同一個 WARN-跳過分支——sdd_version.py 執行失敗（腳本壞掉／
  # 環境缺件）被靜默吞成「觀察期跳過」，讀者以為只是暫時沒有演化版可測，實際上
  # 是解析工具本身壞了都沒人知道。兩者拆開：
  #   rc≠0            ⇒ ERROR，本 stage 失敗（計入 finalFailures／
  #                     sdd_chaos_latest 欄位，見下方 END summary）
  #   rc=0 但輸出空白 ⇒ WARN 跳過——這是 `sdd_version.py` 目前唯一會在 rc=0 下
  #                     回空字串的合法情境（例如全新 clone、尚未建立任何
  #                     `AISDLC_SDD_v0.0N/` 演化版目錄），此時「僅凍結基線可測」
  #                     是正確、非異常的終態，不應計入失敗。
  # 觀察期（DEF-200-379）：LATEST 軌若能跑起來但 chaos 測試本身紅（下方
  # pytest_rc／sweep_rc／parse_rc 任一非 0），只在本機 nightly 出聲、不影響雲端
  # Rule 9.9.4「連 3 日鎖 main」（該規則只綁凍結基線 `chaos` job；本機 nightly
  # 本無鎖 main 機制，此處失敗一律計入本檔自身的一般 stage exit 語意，與
  # Rule 9.9.4 是兩件事——見本 stage 頂部「本機 nightly 沒有鎖 main 機制」註解）。
  if ($sddLatestRc -ne 0) {
    Log ("sdd_version.py 執行失敗（rc={0}）— SDD chaos LATEST 軌無法解析版本，非「無演化版可測」的正常終態（觀察期 DEF-200-379：本行是本機取證出聲，不影響雲端 Rule 9.9.4 判定）" -f $sddLatestRc) 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  if (-not $sddLatestName) {
    Log "sdd_version.py 回空字串（rc=0）— 尚無演化版目錄可測，SDD chaos LATEST 軌跳過（僅凍結基線可測；觀察期 DEF-200-379：跳過非失敗，不影響雲端 Rule 9.9.4）" 'WARN'
    $global:LASTEXITCODE = 0
    return
  }
  if ($sddLatestName -eq 'AISDLC_SDD_v0.01') {
    Log "LATEST（$sddLatestName）等於凍結基線，無獨立演化版可測，跳過 LATEST 軌" 'WARN'
    $global:LASTEXITCODE = 0
    return
  }
  $sddLatestDir = Join-Path $sddRootChaos $sddLatestName
  if (-not (Test-Path $sddLatestDir)) {
    Log "找不到 $sddLatestDir — SDD chaos LATEST 軌無法執行" 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  # 跨 leg CPU 預算廣播（DEF-200-289 同款鏈）：使用者已顯式設定其一則不覆寫；
  # 算不出來（cpu_budget.py 缺席或執行失敗）一律 fail-open、不擋本 stage
  # ——worker 數只影響快慢，不影響正確性。
  $cpuBudgetScript = Join-Path $monoRootChaos 'tools\lib\cpu_budget.py'
  if (-not $env:AUTOSDD_PARALLEL_TESTS_WORKERS -and -not $env:PYTEST_XDIST_AUTO_NUM_WORKERS) {
    if (Test-Path $cpuBudgetScript) {
      $cpuBudgetRaw = & $script:PyExe $cpuBudgetScript --legs 1 2>&1 | Out-String
      $cpuBudgetOut = $cpuBudgetRaw.Trim()
      if ($cpuBudgetOut -match '^\d+$') {
        $env:AUTOSDD_PARALLEL_TESTS_WORKERS = $cpuBudgetOut
        $env:PYTEST_XDIST_AUTO_NUM_WORKERS = $cpuBudgetOut
        Log "[cpu_budget] broadcast workers=$cpuBudgetOut source=cpu_budget"
      } else {
        Log "cpu_budget 廣播跳過：$cpuBudgetScript 執行失敗或輸出非整數（fail-open）" 'WARN'
      }
    } else {
      Log "cpu_budget 廣播跳過：$cpuBudgetScript 不存在（fail-open）" 'WARN'
    }
  } else {
    $cpuBudgetPreset = if ($env:AUTOSDD_PARALLEL_TESTS_WORKERS) { $env:AUTOSDD_PARALLEL_TESTS_WORKERS } else { $env:PYTEST_XDIST_AUTO_NUM_WORKERS }
    Log "[cpu_budget] broadcast skipped: workers=$cpuBudgetPreset source=env"
  }
  $chaosSeedLatest = (Get-Date).ToUniversalTime().ToString('yyyyMMdd')
  Push-Location $sddLatestDir
  try {
    # LATEST 版 `conftest.py` re-export 共用層的 `pytest_xdist_auto_num_workers`／
    # `pytest_xdist_setupnodes` hook（見 AISDLC_SDD/AISDLC_SDD_v0.30/conftest.py
    # DEF-200-353）：本呼叫會印 `[cpu_budget] xdist workers=<N> source=env` 與
    # `[cpu_budget] xdist nodes confirmed=<N>` 兩行可稽核字面，接住上方的
    # broadcast 鏈。
    Invoke-Native { & $script:PyExe -m pytest tools/fsm_runtime/tests/ -m chaos -q -n auto --dist worksteal }
    $chaosPytestRcLatest = $LASTEXITCODE
    Invoke-Native {
      & $script:PyExe -m tools.fsm_runtime.chaos_runner --rounds 100 --seed $chaosSeedLatest --json |
        Out-File -Encoding utf8 chaos-report.json
    }
    $chaosSweepRcLatest = $LASTEXITCODE
    # 禁用 %-formatting 理由同上方 Stage 6（DEF-101-503）。
    Invoke-Native {
      & $script:PyExe -c "import json; d=json.load(open('chaos-report.json', encoding='utf-8-sig')); print('chaos sweep (LATEST) bounded={}/{} avg_tokens={} max_steps={}'.format(d['bounded_rounds'], d['total_rounds'], d['avg_tokens'], d['max_steps']))"
    }
    $chaosParseRcLatest = $LASTEXITCODE
    if ($chaosPytestRcLatest -ne 0 -or $chaosSweepRcLatest -ne 0 -or $chaosParseRcLatest -ne 0) {
      Log ("SDD chaos LATEST（{0}）軌失敗：pytest_rc={1} sweep_rc={2} parse_rc={3}（觀察期 DEF-200-379：LATEST 軌紅＝出聲，不影響雲端 Rule 9.9.4「連 3 日鎖 main」——該規則只綁凍結基線 chaos job；此處失敗仍計入本檔自身的一般 stage exit／finalFailures，兩件事不要混為一談）" -f $sddLatestName, $chaosPytestRcLatest, $chaosSweepRcLatest, $chaosParseRcLatest) 'ERROR'
      $global:LASTEXITCODE = 1
    } else {
      $global:LASTEXITCODE = 0
    }
    # DEF-200-402 圍籬：chaos_runner 是演習載具，`telemetry_writeback_disabled()`
    # （AISDLC_SDD/AISDLC_SDD_v0.30/tools/fsm_runtime/fsm_runtime.py）應已封殺對
    # tracked governance/rules/*.yaml 的寫回——本圍籬是「萬一該防線未來被意外繞過」
    # 的第二道防線，不取代它。先把圍籬檢查前的 rc 存起來：`git status` 這個原生
    # 呼叫本身的 exit code 與本圍籬判準無關（--porcelain 髒／淨都回 0），不能讓它
    # 覆寫掉上面已經算出的真實測試結果。
    $rcBeforeRulesFence = $LASTEXITCODE
    $rulesDirtyLines = @(& git status --porcelain -- 'governance/rules' 2>$null)
    $rulesGitRc = $LASTEXITCODE
    $rulesDirty = ($rulesDirtyLines -join "`n").Trim()
    if ($rulesGitRc -ne 0) {
      # QA P3-2（DEF-200-402 複審）：git 自身失敗（非 git 目錄／PATH 無 git）時 stdout 必空，若只信空字串
      # 就會靜默讀成「乾淨」——圍籬無法判定也要 fail-loud，不得空洞通過。
      Log ("SDD chaos LATEST：governance/rules 圍籬無法判定——git status 自身 rc=$rulesGitRc（非 git 目錄或 git 不在 PATH）；空輸出不得讀成乾淨（DEF-200-402 圍籬 fail-loud）") 'ERROR'
      $global:LASTEXITCODE = 1
    } elseif ($rulesDirty -ne '') {
      Log ("SDD chaos LATEST：chaos_runner 弄髒了 governance/rules（不應發生——DEF-200-402 的 telemetry_writeback_disabled() 應已封殺此寫回）。這是 nightly 汙染、不是工作成果，請把下列檔案手動還原回追蹤版本：`n$rulesDirty") 'ERROR'
      $global:LASTEXITCODE = 1
    } else {
      $global:LASTEXITCODE = $rcBeforeRulesFence
    }
  } finally {
    Pop-Location
  }
}

# ----- nightly-anchor-refresh：ONBOARDING §7 表③ nightly 錨機械回填（DEF-200-506）-----
# 為何自成 stage、不掛進 Stage L：它是本檔唯一寫回工作樹的驗證外 stage（先例：perf-baseline 寫
# .perf_baseline.toml），失敗原因（gh 缺席／未登入／網路）與回歸無關；掛進 Stage L 會讓 local_ci_gate
# 欄位混入「gh 查詢失敗」。四個同步點（Format-Rc 標籤／summary 行／summary JSON／exit 決策）照
# sdd_chaos_latest 的先例補齊；tools/dev_start.py 只解析 `END exit decision`，新標籤落在 failed
# stages 清單內，正則免改。
# rc 語意：Invoke-Stage 把 rc=2 當 WARN，而本工具 rc=2＝用法錯誤、python 找不到檔也回 2
# ⇒ 本 stage 一律把 2 正規化成 1，工具缺席／用法錯誤不得被讀成 WARN。
$rcAnchor = Invoke-Stage 'nightly-anchor-refresh (ONBOARDING §7 表③ 機械回填)' {
  $anchorPy = Join-Path $MonorepoRoot 'tools\refresh_nightly_anchor.py'
  if (-not $script:PyExe) {
    Log '[NIGHTLY-ANCHOR] python 不可用（見腳本開頭的可用性驗證）——量不出來，計入本 stage 失敗' 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  if (-not (Test-Path $anchorPy)) {
    Log ('[NIGHTLY-ANCHOR] 回填工具缺席（{0}）——改名／搬走／RepoRoot 上一層不是 monorepo 根；計入本 stage 失敗' -f $anchorPy) 'ERROR'
    $global:LASTEXITCODE = 1
    return
  }
  Invoke-Native { & $script:PyExe $anchorPy --write }
  $anchorRc = [int]$LASTEXITCODE
  if ($anchorRc -eq 2) {
    Log '[NIGHTLY-ANCHOR] 工具回 rc=2（用法錯誤；Invoke-Stage 會把 2 當 WARN）——本 stage 不容許 WARN，改記 1' 'ERROR'
    $anchorRc = 1
  }
  $global:LASTEXITCODE = $anchorRc
}

Invoke-NightlyBackfillCommit

# ----- Cleanup（僅清掉本次新建的臨時 container；既有的不動）-----
# SD_09 W3 Round 21 audit QA P1-R21-2 修復（紀律 #1 真實 rc）：
#   舊版 `$global:LASTEXITCODE = 0` 強制清零會吞掉 docker rm 失敗的真實 rc，
#   下次跑可能因 port conflict 失敗但無告警。改為保留真實 rc 並印 WARN（不阻斷）。
$null = Invoke-Stage 'Cleanup' {
  if ($script:ContainerOwned -and $script:UsedContainer) {
    Invoke-Native { docker rm -f $script:UsedContainer }
    $rmRc = $global:LASTEXITCODE
    if ($rmRc -ne 0) {
      Log "已清除臨時 container 失敗 rc=$rmRc container=$script:UsedContainer（保留真實 rc 供取證；不阻斷後續 stage）" 'WARN'
    } else {
      Log "已清除臨時 container: $script:UsedContainer"
    }
  } else {
    Log "保留既有 container: $script:UsedContainer（非本腳本建立）"
    $global:LASTEXITCODE = 0
  }
}

# SD_09 W3 Round 4 audit P1-AUDIT-R3-2 修復（紀律 #5）：
#   人類可讀 summary 仍印 'SKIP' / 數字字面，但同時印 JSON 一行供下游 parser 解析。
#   SKIP 在 JSON 是整數 -1（type 統一）；下游不需處理字串混雜整數。
$rc1Label = Format-Rc $rc1
$rc2Label = Format-Rc $rc2
$rc3Label = Format-Rc $rc3
$rc4Label = Format-Rc $rc4
$rc5Label = Format-Rc $rc5
$rcGateLabel = Format-Rc $rcGate
$rcChaosLabel = Format-Rc $rcChaos
$rcChaosLatestLabel = Format-Rc $rcChaosLatest
$rcAnchorLabel = Format-Rc $rcAnchor
# R9 複審 (b)：local_ci_gate 欄位附加於既有五欄之後（不動既有欄位順序，下游以
# 具名欄位解析不受影響）；R10 QA-6：sdd_chaos 依同慣例再附加於其後。
# DEF-200-379：sdd_chaos_latest 依同慣例再附加於 sdd_chaos 之後——與凍結基線軌
# 分開列名，讀者不必猜「紅的是哪一軌」（LATEST 軌無 Rule 9.9.4 鎖 main 對應，
# 但本機 nightly 沒有鎖 main 機制，兩欄在本檔語意上對等，皆計入一般 stage 失敗）。
Log "END nightly summary: mutation=$rc1Label pg-e2e=$rc2Label perf=$rc3Label drift=$rc4Label obs=$rc5Label local_ci_gate=$rcGateLabel sdd_chaos=$rcChaosLabel sdd_chaos_latest=$rcChaosLatestLabel nightly_anchor=$rcAnchorLabel"
$summaryJson = ConvertTo-Json -Compress -InputObject @{
  mutation = [int]$rc1
  'pg-e2e' = [int]$rc2
  perf = [int]$rc3
  drift = [int]$rc4
  obs = [int]$rc5
  local_ci_gate = [int]$rcGate
  sdd_chaos = [int]$rcChaos
  sdd_chaos_latest = [int]$rcChaosLatest
  nightly_anchor = [int]$rcAnchor
  skip_sentinel = $SKIP_RC
}
Log "END nightly summary json: $summaryJson"

# SD_09 W3 Round 5 audit P1-2 修復（紀律 #3 取證可見性）：
#   印觀察期累計進度供人類即時判斷；讓 user 看到「N/門檻」避免「以為進帳實際被覆寫」失準。
# SD_09 W3 Round 19 audit P1-AUDIT-R18-2 修復（紀律 #13 觀察期 jsonl delta 取證）：
#   新增 pre/post delta 與 stage rc 對照，明示「本次 run 是否真進帳」。
#   例：ac4=4/14 (delta=0; stage=99 EXCEPTION) → stage crash, jsonl 凍結（首次自動跑 P0 BUG 場景）
# R10 SA-2（DEF-101-142）去重語意分軌：mutation 軌自 ADR-SD09-011 起按 source_sha256
#   去重（同日多 sha 全計入），原始列數以 records= 併印；ac4/obs/drift 三軌維持
#   same UTC-date dedup per M-05。（R10 當時是「unique-sha 對 7 門檻」，該門檻已於
#   R71 G-1 拔除——理由見 Get-MutationLockGate 上方註解。）
# 🔴 R71（G-1 / G-2 / G-3）：四軌分子**一律**取權威判準值，ps1 不自己算、不持有門檻。
#   mutation → mutation_baseline_lock.should_lock（布林判定，無分數；併印權威回報的
#              tail unique-sha 供人類判讀，但那**不是**判準本身）
#   ac4      → ac4_progress_check 滾動 14 日曆天窗（R69 S-1b 已修）
#   obs      → observability_ga_check green_streak / window（本輪修；原為整檔列數）
#   drift    → drift_log_ga_check green_streak / window（本輪接入；原為整檔列數）
# records= 一律保留為 jsonl 原始列數，僅供「本次是否進帳」的 delta 取證，**絕不當分子**。
$mutCount = Get-JsonlCount (Join-Path $RepoRoot '.mutation_history.jsonl')
$ac4Count = Get-JsonlCount (Join-Path $RepoRoot '.ac4_history.jsonl')
$obsCount = Get-JsonlCount (Join-Path $RepoRoot '.observability_history.jsonl')
$driftCount = Get-JsonlCount (Join-Path $RepoRoot '.drift_log_history.jsonl')
$mutDelta = $mutCount - $script:PreMutationCount
$ac4Delta = $ac4Count - $script:PreAc4Count
$obsDelta = $obsCount - $script:PreObsCount
$driftDelta = $driftCount - $script:PreDriftCount
# R69 S-1b：ac4 分子改取真實滾動 14 天窗（見 Get-JsonlCount 下方 Get-Ac4Gate 註解）。
$ac4Gate = Get-Ac4Gate (Join-Path $RepoRoot '.ac4_history.jsonl')
$ac4Numerator = if ($ac4Gate.Ok) { [string]$ac4Gate.Days } else { 'unavailable' }
# ADR-SD09-012 L-6：閘門值（green_streak / 門檻）與滾動窗資訊欄**併印**。
# 為何不是把 ac4 分子直接換成 green_streak：`ac4=N/14 rolling-window-days` 這個形狀
# 由 tests/tools/test_run_local_nightly_static.py 與紀律 #13 的 code fence 雙向鎖住
# （文件端不在本包所有權內）。分子換掉會讓兩邊契約瞬間漂移，而滾動窗計數本身
# **仍然是如實的**（14 是窗大小、不是門檻）——所以這裡的正解是把真正的閘門值
# 加印在同一行、而不是偷偷換掉一個被鎖住的欄位。文件側的收斂請見本輪回報的
# out_of_scope_requests（紀律 #13 fence 需追加 green_streak 閘門欄位）。
$ac4GateStreak = if ($ac4Gate.Ok) { [string]$ac4Gate.Streak } else { 'unavailable' }
$ac4GateRequired = if ($ac4Gate.Ok) { [string]$ac4Gate.Required } else { 'unavailable' }
# status 併入 ready 標籤：`stale`（採集停擺）與「還在累積」都會讓 ready=False，
# 但處置完全不同——前者要去修採集器，後者只要等。
# R75：clock_anomaly / caveats 併入同一行印出。ready=True 併著「觀察軌只有 1/14 綠」
# 這類保留事項時，讀 log 的人有權當場看到——把保留只留在 JSON 裡等於沒印。
$ac4ReadyLabel = if ($ac4Gate.Ok) {
  ('{0} (status={1}; staleness_days={2}/{3}{4}{5})' -f `
    $ac4Gate.Ready, $ac4Gate.Status, $ac4Gate.StalenessDays, $ac4Gate.StalenessMax, `
    $(if ($ac4Gate.ClockAnomaly) { '; clock_anomaly=True（最後一筆量測時間戳在未來，新鮮度不可採信）' } else { '' }), `
    $(if ($ac4Gate.Caveats.Count -gt 0) { '; caveats=' + ($ac4Gate.Caveats -join ' ; ') } else { '' }))
} else { "ERROR:$($ac4Gate.Error)" }
# R71 G-1：mutation 判定值直接來自 should_lock；取不到時印 unavailable，**不得**
# 退回任何本檔自算的數字（退回就是把剛拔掉的第二套門檻裝回去）。
$mutGate = Get-MutationLockGate -HistoryPath (Join-Path $RepoRoot '.mutation_history.jsonl') -ToolsDir $PSScriptRoot
$mutVerdict = if (-not $mutGate.Ok) { 'unavailable' } elseif ($mutGate.Locked) { 'locked' } else { 'observing' }
$mutUniqueLabel = if ($mutGate.Ok) { [string]$mutGate.UniqueSha } else { 'unavailable' }
$mutTailLabel = if ($mutGate.Ok) { [string]$mutGate.Tail } else { 'unavailable' }
# R71 G-3：obs / drift 分子改取權威 green_streak、分母改取工具回報的 window。
$obsGa = Get-ObsGaPass (Join-Path $RepoRoot '.observability_history.jsonl')
$driftGa = Get-DriftGaPass (Join-Path $RepoRoot '.drift_log_history.jsonl')
$obsNumerator = if ($obsGa.Ok) { [string]$obsGa.Streak } else { 'unavailable' }
$obsWindow = if ($obsGa.Ok) { [string]$obsGa.Window } else { 'unavailable' }
$driftNumerator = if ($driftGa.Ok) { [string]$driftGa.Streak } else { 'unavailable' }
$driftWindow = if ($driftGa.Ok) { [string]$driftGa.Window } else { 'unavailable' }
Log ("END observation progress: mutation={0} (should_lock 權威判定; tail unique-sha {1} of {2}; records={3}; delta={4}; stage={5}) ac4={6}/14 rolling-window-days (gate {21}/{22} green_streak; ready={7}; records={8}; delta={9}; stage={10}) obs={11}/{12} green_streak (records={13}; delta={14}; stage={15}) drift={16}/{17} green_streak (records={18}; delta={19}; stage={20}) — 四軌分子一律取權威判準值（mutation_baseline_lock.should_lock / ac4_progress_check 的 green_streak 閘門＋滾動 14 日曆天窗資訊欄 / observability_ga_check / drift_log_ga_check），records= 為 jsonl 原始列數僅供 delta 取證、絕不當分子；ac4 自 ADR-SD09-012 起閘門＝gate 那組 green_streak（滾動窗數字降為資訊欄，14 是窗大小不是門檻）；mutation 按 source_sha256 去重（ADR-SD09-011），obs/drift 維持 same UTC-date dedup per M-05; delta=0 with stage!=0 表示本次未進帳" -f `
  $mutVerdict, $mutUniqueLabel, $mutTailLabel, $mutCount, $mutDelta, $rc1Label, `
  $ac4Numerator, $ac4ReadyLabel, $ac4Count, $ac4Delta, $rc2Label, `
  $obsNumerator, $obsWindow, $obsCount, $obsDelta, $rc5Label, `
  $driftNumerator, $driftWindow, $driftCount, $driftDelta, $rc4Label, `
  $ac4GateStreak, $ac4GateRequired)
# DEF-101-887：AC4 判準剔除了幾筆「非乾淨工作樹所採」的中間態樣本。刻意另起一行、不併進上面
# 那條進度行（它有契約鎖：恰一處＋固定欄位，見 Nightly_Forensic_Discipline 紀律 #13）。
# 0 是常態；非 0 代表有幾筆樣本因 dirty／變動中的工作樹而不計入 streak。取不到值（舊版工具、
# helper 回 Ok=$false）印 n/a——不印 0，免得把「量不出來」讀成「沒有被剔除」。
Log ("AC4 SAMPLE VALIDITY: excluded_dirty={0}" -f $(if ($ac4Gate.Ok -and $null -ne $ac4Gate.ExcludedDirty) { [string]$ac4Gate.ExcludedDirty } else { 'n/a' }))

# R71（額外項）：桶位漂移可見化——本輪起跑時刻 vs 排定時刻（理由見
# Get-NightlyScheduleTiming 上方註解）。純取證，不影響 rc / exit code。
$schedTiming = Get-NightlyScheduleTiming -ActualStart $script:NightlyStart
$actualHm = ('{0:00}:{1:00}' -f $script:NightlyStart.Hour, $script:NightlyStart.Minute)
if ($schedTiming.Ok) {
  Log ("END trigger timing: {0} scheduled={1} actual={2} offset_min={3} — off-schedule 代表本輪不是在排定時刻起跑（本機 WakeToRun 實測失效：睡眠中 02:00 不喚醒，靠 StartWhenAvailable 事後補跑；人工重跑亦同）。連續 off-schedule 是觀察期桶位漂移／空洞的前兆：補跑若跨日，隔日觸發會被 MultipleInstances=IgnoreNew 擋掉而該日零紀錄（2026-08-01 事故形態），AC4 滾動 14 日曆天窗缺一天即順延" -f $schedTiming.Label, $schedTiming.Scheduled, $actualHm, $schedTiming.OffsetMinutes)
} else {
  Log ("END trigger timing: unknown actual={0} — 取不到排程資訊，**不代表準時**（不預設 within-grace）：{1}" -f $actualHm, $schedTiming.Error) 'WARN'
}

# R69（S-4）：SD_09 W0 G0 三軌綜合判定接到活載體。
# WHY：這段判定原本只活在一次性排程任務 AutoClaude_SD09_G0_GateCheck 裡——該任務的
# TimeTrigger 於 2026-06-29 觸發一次（結論 [G0-NOT-READY]）後 NextRunTime 就永遠空白，
# 此後 34 天零檢查，而三軌其實每晚都在動。把判定搬到每晚都會跑的 nightly，一次性
# 排程就不再是唯一載體（該任務於本輪移除，g0_gate_check.ps1 保留供人工複查。R76 訂正：
# 原寫「兩支腳本」，同伴檔 reschedule_g0_gatecheck.ps1 已刪＝真孤兒，每路徑停在 not found）。
# 🔴 R71（G-1 / G-2）：三軌 → **四軌**，且四軌判準全部改由權威實作回答：
#   mutation = mutation_baseline_lock.should_lock（原為本檔自算 unique-sha 對寫死的 7）
#   ac4      = ac4_progress_check 的 ready_for_labeled_pr（滾動 14 天窗）
#   obs      = observability_ga_check 的 status/rc
#   drift    = drift_log_ga_check 的 status/rc ← **本輪新接入**
# drift 軌為何一直缺席：觀察期 #3 的權威判準 drift_log_ga_check.py 在本輪前是零
# production caller——舊載體 g0_gate_check.ps1 的標籤寫「#3 observability/drift」但
# 實際只查 observability，新載體 nightly 的三軌也不含它。於是 #3 從來沒有被任何
# 自動載體判定過，只有 END 進度那個原始列數（35）看起來早就超標（權威值 26/30）。
# 判定不影響 exit code：G0 是「可以開始做 W0 動作清單了」的人工決策訊號，不是
# nightly 健康度；把它接進 finalFailures 會讓觀察期未滿的每一晚都紅，紀律 #1
# 「stage rc 必須反映真實失敗」正是要杜絕這種訊號污染。
# NOT-READY 走 INFO 不走 WARN：觀察期未滿是**預期中的穩定狀態**（會持續數週），
# 每晚一則 WARN 只會訓練人忽略 WARN；語意對齊 g0_gate_check.ps1 兩個分支都用同一個
# W() 印出的既有作法。
# 註：$mutGate / $obsGa / $driftGa 於上方 END 進度段已取得（各軌工具每輪只呼叫一次，
# 避免同一晚對同一份 jsonl 問兩次卻拿到兩個不同答案）。
$g0MutOk = ($mutGate.Ok -and $mutGate.Locked)
$g0Ac4Ok = ($ac4Gate.Ok -and $ac4Gate.Ready)
$g0ObsOk = ($obsGa.Ok -and $obsGa.Pass)
$g0DriftOk = ($driftGa.Ok -and $driftGa.Pass)
# R71（A-2）：gap 敘述必須區分「還沒到」與「量不出來」。閘門 helper 回 Ok=$false 時
# 代表工具/資料本身有問題（要去修工具），把它印成「觀察期未達標」會讓人繼續等一個
# 永遠不會到的日子——與 S-1b 假達標同一種取證失真，只是方向相反。
$obsGaLabel = if ($obsGa.Ok) {
  ('{0} (status={1}; rc={2}; green_streak={3}/{4})' -f `
    $(if ($obsGa.Pass) { '[PASS]' } else { 'not passed' }), $obsGa.Status, $obsGa.Rc, $obsGa.Streak, $obsGa.Window)
} else {
  "TOOL-ERROR:$($obsGa.Error)"
}
# 🔴 R74（C 項）：drift 軌「是否為 W1 入場阻塞項」有判準衝突——ADR-SD09-013 §7 當時記為
# 「歸屬待 PM 裁定」，而本活載體早已把它併入 [G0-READY] 的 AND 條件。**本輪擇一：以活載體
# （fail-closed）為現行權威**，理由三條：
#   ① 放寬一道閘門需要決策，維持它不需要——而該歸屬**尚未有人裁定**。拿一句「待裁定」
#      當作「所以不算阻塞」來放行，是把「沒人決定」讀成「決定不擋」，方向錯得最危險。
#   ② [G0-READY] 的語意是「SD_09 W0 四軌全數達標」，不是「W1 入場許可」。四軌全綠是
#      更強的陳述，把 drift 拿掉會讓這行字不再對應它自己的名字。
#   ③ drift 現在沒過的原因是**一筆真紅**（2026-06-02 採集失敗打斷 streak），不是缺口
#      ——它是鑑別力的正面證據。把唯一擋著的真紅移出 AND，等於為了讓燈變綠而拆燈。
# 對應處置：ADR-SD09-013 §7 已同步改記本裁定（fail-closed 為現行狀態、PM 可裁示放寬），
# 且本標籤明示「歸屬待 PM 裁示」，讓「這一項是不是該擋」在 log 上就看得見，而不是靠讀 ADR。
$driftGaLabel = if ($driftGa.Ok) {
  ('{0} (status={1}; rc={2}; green_streak={3}/{4}; W1 入場歸屬待 PM 裁示——本載體 fail-closed 視為阻塞)' -f `
    $(if ($driftGa.Pass) { '[PASS]' } else { 'not passed' }), $driftGa.Status, $driftGa.Rc, $driftGa.Streak, $driftGa.Window)
} else {
  "TOOL-ERROR:$($driftGa.Error)"
}
$mutGateLabel = if ($mutGate.Ok) {
  ('should_lock={0}; baseline={1}; tail unique-sha {2}/{3}; records={4}{5}' -f `
    $mutGate.Locked, $mutGate.Baseline, $mutGate.UniqueSha, $mutGate.Tail, $mutGate.Records, `
    $(if ($mutGate.Reject) { '; reject=' + $mutGate.Reject } else { '' }))
} else {
  "TOOL-ERROR:$($mutGate.Error)"
}
$g0Detail = ("mutation={0} ({1}) ac4={2} (ready={3}; gate {9}/{10} green_streak; {4}/14 rolling-window-days) obs_ga={5} ({6}) drift_ga={7} ({8})" -f `
  $g0MutOk, $mutGateLabel, `
  $g0Ac4Ok, $ac4ReadyLabel, $ac4Numerator, `
  $g0ObsOk, $obsGaLabel, `
  $g0DriftOk, $driftGaLabel, `
  $ac4GateStreak, $ac4GateRequired)
if ($g0MutOk -and $g0Ac4Ok -and $g0ObsOk -and $g0DriftOk) {
  Log ("[G0-READY] SD_09 W0 四軌全數達標：{0} — 需 PM 拍板執行 G0 動作清單（AutoSDD_improving_34.md §4；細節見 AutoClaude/tools/g0_gate_check.ps1 VERDICT 分支）" -f $g0Detail)
} else {
  $g0Gaps = @()
  if (-not $g0MutOk) {
    if (-not $mutGate.Ok) {
      $g0Gaps += ("mutation 閘門 TOOL-UNAVAILABLE（量不出來，非未達標——請修工具/資料）：{0}" -f $mutGate.Error)
    } else {
      # 拒鎖原因直接轉述 should_lock 自己寫到 stderr 的 reason 標籤，不在此重新詮釋。
      $g0Gaps += ("mutation baseline 未鎖定（權威 should_lock 拒鎖）：{0}" -f $(if ($mutGate.Reject) { $mutGate.Reject } else { '(權威未給 reason)' }))
    }
  }
  if (-not $g0Ac4Ok) {
    if (-not $ac4Gate.Ok) {
      $g0Gaps += ("AC4 閘門 TOOL-UNAVAILABLE（量不出來，非未達標——請修工具/資料）：{0}" -f $ac4Gate.Error)
    } elseif ($ac4Gate.Stale) {
      # ADR-SD09-012 L-7：stale ≠ 未達標。綠證據可能早就夠了，問題在採集器沒在跑——
      # 印成「還在累積」會讓人繼續等，而該等的事情永遠不會發生。
      $g0Gaps += ("AC4 證據過期（status=stale；最新一筆距今 {0} 天 > 上限 {1} 天）——這是**採集停擺**不是未達標，請查 pg-e2e stage 與 schtasks 是否還在跑" -f `
        $ac4Gate.StalenessDays, $ac4Gate.StalenessMax)
    } else {
      $g0Gaps += ('AC4 連續綠紀錄不足（green_streak {0}/{1} 筆；ADR-SD09-012 gap-tolerant，缺口不再順延、但遇紅歸零）' -f `
        $ac4Gate.Streak, $ac4Gate.Required)
    }
  }
  if (-not $g0ObsOk) {
    if (-not $obsGa.Ok) {
      $g0Gaps += ("observability GA TOOL-UNAVAILABLE（量不出來，非未達標——請修工具/資料）：{0}" -f $obsGa.Error)
    } else {
      # 🔴 R76 複審 SD-01：原文是 `green_streak {0} < window {1}`。R76 之前 `passed` 唯一
      # 的來源就是 `streak >= window`，那句話恆為真；R76 加了 staleness／sparse 之後它
      # **結構上可以為假，而且當場就是假的**（實測 status=sparse、green_streak=44、
      # window=30 ⇒ 印出「44 < 30」）。這一行是人判斷 G0 進度的日常介面，印一句自打
      # 嘴巴的話會把讀者指向錯誤的修法（「再等幾天湊滿 streak」），而真因是採集不連續。
      # 判準改為**印工具自己的 status 與診斷**，不由 ps1 自己推導不等式。
      $g0Gaps += ('observability GA 未達標（status={0}；green_streak {1}/{2}；span {3} 天）：{4}' -f `
        $obsGa.Status, $obsGa.Streak, $obsGa.Window, $obsGa.SpanDays, $obsGa.Reason)
    }
  }
  if (-not $g0DriftOk) {
    if (-not $driftGa.Ok) {
      $g0Gaps += ("drift_log GA TOOL-UNAVAILABLE（量不出來，非未達標——請修工具/資料）：{0}" -f $driftGa.Error)
    } else {
      # 同上（四支同源）：這一支今天的 28<30 恰好為真，但**歸因是錯的**（真因是 sparse），
      # 且 streak 一旦補到 30 而 span 仍過大就會與 obs 同樣說謊。
      $g0Gaps += ('drift_log GA 未達標（status={0}；green_streak {1}/{2}；span {3} 天）：{4}（採集失敗＝table_missing 也會打斷 streak，未必是真漂移事件）' -f `
        $driftGa.Status, $driftGa.Streak, $driftGa.Window, $driftGa.SpanDays, $driftGa.Reason)
    }
  }
  Log ("[G0-NOT-READY] {0} — gaps: {1}" -f $g0Detail, ($g0Gaps -join ' ; '))
}

# 🔴 R74（D 項）：四軌全綠時，除了印一行 log，必須留下**機器可讀的達標憑證**。
#
# WHY：在此之前 [G0-READY] 只是一行文字，沒有任何機制讓「該停了」這件事被下游偵測到
# ——它需要有人在對的那一晚剛好去讀 log。使用者問的「這測試測完了嗎、能不能結束」，
# 之所以問了三輪還沒答案，機械成因就是這個：**達標事件沒有留下任何可查詢的狀態**，
# 只留在一份 14 天後就會被輪替刪掉的 log 裡。
# 憑證讓判斷從「要記得去讀 log」變成「讀一個檔」，也讓後續要做自動降頻／自動退出的人
# 有一個穩定的輸入。**是否真的自動停排程仍是人工決策**（停錯了會讓驗證真空無聲發生），
# 故本段只產出憑證與建議指令，不動任何排程。
#
# 兩個刻意的設計選擇：
#   · **每輪都寫**（不只達標時寫）：只在達標時寫，就無法區分「還沒達標」與「nightly
#     根本沒跑」——後者才是真正危險的狀態（同 AC4 staleness 要防的病）。憑證帶
#     generated_at，讀的人可以自己判斷新鮮度。
#   · **不寫 BOM、行尾 LF**：這份檔的第一個消費者是 python（json.load 遇 BOM 會炸），
#     且它會被 diff／grep。PS 5.1 的 Set-Content -Encoding utf8 會寫 BOM，故走
#     UTF8Encoding($false) 並顯式正規化行尾。
$g0CertPath = Join-Path $RepoRoot '.g0_readiness.json'
try {
  $g0Cert = [ordered]@{
    schema_version = 1
    generated_at   = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    run_id         = $RunId
    ready          = [bool]($g0MutOk -and $g0Ac4Ok -and $g0ObsOk -and $g0DriftOk)
    tracks         = [ordered]@{
      mutation = [ordered]@{ ok = [bool]$mutGate.Ok; pass = [bool]$g0MutOk; detail = [string]$mutGateLabel }
      ac4      = [ordered]@{
        ok = [bool]$ac4Gate.Ok; pass = [bool]$g0Ac4Ok; status = [string]$ac4Gate.Status
        green_streak = [int]$ac4Gate.Streak; green_streak_required = [int]$ac4Gate.Required
        staleness_days = [int]$ac4Gate.StalenessDays; staleness_max_days = [int]$ac4Gate.StalenessMax
        # R75：pass=true 併著 caveats 非空時，憑證讀者才分得出「毫無保留達標」與
        # 「達標但有保留」；clock_anomaly 讓 staleness_days 這個數字的可信度一起可查。
        caveats = @($ac4Gate.Caveats); clock_anomaly = [bool]$ac4Gate.ClockAnomaly
      }
      obs      = [ordered]@{ ok = [bool]$obsGa.Ok; pass = [bool]$g0ObsOk; detail = [string]$obsGaLabel }
      drift    = [ordered]@{
        ok = [bool]$driftGa.Ok; pass = [bool]$g0DriftOk; detail = [string]$driftGaLabel
        w1_entry_ownership = 'pending-PM-ruling; carrier fail-closed treats it as blocking'
      }
    }
    gaps           = @($g0Gaps)
    recommended_action = if ($g0MutOk -and $g0Ac4Ok -and $g0ObsOk -and $g0DriftOk) {
      'PM 拍板執行 G0 動作清單，並評估把觀察期 stage 降頻／退場（ADR-SD09-012 §7 / SD_Improving_09 W0）'
    } else {
      '維持每晚採集；gaps 清空前不得降頻（降頻會讓觀察期永遠到不了）'
    }
  }
  $g0CertJson = ($g0Cert | ConvertTo-Json -Depth 6) -replace "`r`n", "`n"
  [System.IO.File]::WriteAllText($g0CertPath, $g0CertJson + "`n", (New-Object System.Text.UTF8Encoding($false)))
  Log ("[G0-CERT] 達標憑證已寫入 {0}（ready={1}）— 機器可讀，供降頻／退場判斷；不需有人記得去讀 log" -f `
    $g0CertPath, $g0Cert.ready)
} catch {
  # 憑證寫入失敗不影響 nightly 健康度判定（它是取證輸出，不是 stage）——但必須吵。
  Log ("[G0-CERT] 憑證寫入失敗（不影響本輪 exit 語意）：{0}" -f $_.Exception.Message) 'WARN'
}

# R10 QA-11（DEF-101-140）：Docker 長期不可用偵測——單次 SKIP 屬合理設計（Docker
# Desktop 未開），但連續 ≥3 次 SKIP 代表 mutation/pg-e2e/drift（含 PG contract 硬閘
# 本地對等）已多日零機械通道，CI 停擺期間即驗證真空。以 .docker_skip_streak 檔
# （gitignored）累計：Docker 可用即歸零清檔；連續 ≥3 次列入 finalFailures（exit 1，
# schtasks Last Result 翻紅）。
$skipStreakPath = Join-Path $RepoRoot '.docker_skip_streak'
$dockerSkipStreak = 0
if (-not $script:DockerOK) {
  if (Test-Path $skipStreakPath) {
    try {
      $dockerSkipStreak = [int](@(Get-Content $skipStreakPath -ErrorAction Stop)[0].Trim())
    } catch { $dockerSkipStreak = 0 }
  }
  $dockerSkipStreak += 1
  Set-Content -Path $skipStreakPath -Value $dockerSkipStreak -Encoding ascii
  if ($dockerSkipStreak -ge 3) {
    Log ("Docker 連續 {0} 次 nightly 不可用——mutation/pg-e2e/drift 多日 SKIP，驗證真空升級為失敗（QA-11）" -f $dockerSkipStreak) 'ERROR'
  } else {
    Log ("Docker 本次不可用（連續 {0} 次；累計 ≥3 次將升級為失敗）" -f $dockerSkipStreak) 'WARN'
  }
} elseif (Test-Path $skipStreakPath) {
  Remove-Item $skipStreakPath -Force -ErrorAction SilentlyContinue
}

# R9 複審 (c)：終端 exit code 帶訊號（schtasks Last Result 取證；原本恆 0）。
# 失敗判定與 Invoke-Stage 既有語意一致：SKIP（$SKIP_RC=-1，Docker 不可用等）與
# WARN（rc=2，見 Invoke-Stage 的 P0-6 註解「不算 fail」）不計失敗；其餘非零＝失敗。
# 判定先於 pointer 更新寫入 log（取證），實際 exit 置於 pointer 更新之後——
# 不破壞「stage 失敗不中斷後續 stage」設計（所有 stage 此時已跑完）。
# R10：清單加入 sdd_chaos（QA-6）；Docker 連續 SKIP ≥3 亦計失敗（QA-11）。
# 🔴 R74（E 項）：線上排程設定漂移偵測——把「已知缺陷連續三輪存活而沒東西轉紅」補上訊號。
# 偵測器本體的判準（非 Windows → SKIP rc=0；受管任務都不存在 → SKIP rc=0；讀不到設定
# → fail-closed rc=1）見該檔判準段，故沒安裝排程的開發機與 CI 不會無故翻紅。
#
# 🔴 R76 — DEF-101-794 的具名豁免**已退場**（解除條件達成，當輪即收回）：
#   史料（一句，勿再擴寫）：R75 曾把 status=drift 降級為「只印 WARN、不計失敗」，因為當時
#   報出的漂移修法需要系統管理員提權而該提權尚未執行，讓 nightly 在修好前沒有一晚會綠。
#   該豁免自己寫下的解除條件是「偵測器回報 status=ok 之後，本項應移回 finalFailures」。
#   2026-08-05 提權安裝器已由掌舵者執行，`tools/check_scheduled_task_drift.py` 實測
#   `status=ok` / rc=0（AutoClaude_Nightly 與 AutoClaude_WindowsSmoke 各 7 項全符期望）
#   ⇒ 條件成立，豁免於本輪移除：**此後任何 drift 都是回歸，一律計入 finalFailures**。
#
# 判定由 **$schedDriftStatus 單一變數**決定，白名單式 fail-closed——只有下面兩種狀態
# 不計失敗，其餘（含未來新增的狀態字）一律計失敗：
#   · status=ok / skip   ＝真正通過（設定全符 / 本機無受管任務或非 Windows）
#   · status=drift      ＝量出來了、有落差 ⇒ **計失敗**（標籤 schedule_drift_regression）。
#     修法＝以系統管理員身分重跑 tools/install_windows_nightly.ps1。刻意與 task_missing
#     分標籤：兩者修法雖同源，但「設定值漂了」與「任務整支不見」的診斷路徑不同。
#   · status=task_missing ＝受管任務整支不存在（R75 偵測器新增格）→ **計失敗**，且有
#     專屬訊息與專屬 finalFailures 標籤。不折進 drift 的理由見下方該分支註解。
#   · 其他一切（偵測器或 python 缺席 absent／輸出讀不出 status／status=error）
#     ＝**量不出來** → 計入 finalFailures。這一向與偵測器本體同向：該檔 fail-closed
#     的理由是「量不出來不得當成沒問題」，接線層不得把它反轉回 fail-open。
#     🔴 R75 二次訂正（SD 複審）：缺席那一向此前只印一行字、$schedDriftRc 留在 0，
#     於是 nightly 照樣 exit 0——**印的字與程式行為相反**，而觸發條件是真會發生的
#     （偵測器改名／搬走／$RepoRoot 上一層不是 monorepo 根）。現況＝缺席即 absent 計失敗。
#
# 🔴 立新豁免的規矩（R76 從本項學到的一般化教訓，下一個人請照做）：
#   任何「暫時不計失敗」的具名豁免，其解除條件必須①是偵測器輸出裡一個可機械讀取的值，
#   且②同時上一道會在該值出現當天轉紅的鎖。只留一行給人看的 WARN ＝ 永久豁免——本項
#   就是實證：解除條件（status=ok）達成後豁免仍在生效，而唯一的自檢是那行沒人讀的 WARN。
#   本項的退場鎖：tools/tests/test_install_windows_nightly.py::
#   TestNamedExemptionRetiresWhenItsUnlockConditionHolds（偵測器回 status=ok 時，本檔若
#   仍把 'drift' 留在不計失敗的白名單裡即轉紅）。
#   人工隨時可查（一行）：`& $PyExe tools\check_scheduled_task_drift.py` 後看輸出的 status=。
$monoRoot = Split-Path -Parent $RepoRoot
$schedDriftScript = Join-Path $monoRoot 'tools\check_scheduled_task_drift.py'
$schedDriftRc = 0
$schedDriftStatus = 'unmeasured'
if ($script:PyExe -and (Test-Path $schedDriftScript)) {
  # rc 不接管線讀取：本檔 Invoke-Native 已記載 PS 5.1 pipeline 末段 cmdlet 會覆寫
  # $LASTEXITCODE，先取 rc 再 Out-String，避免拿到管線的 rc（R73「讀 rc 禁接管線」）。
  $schedDriftRaw = & $script:PyExe $schedDriftScript 2>&1
  $schedDriftRc = $LASTEXITCODE
  $schedDriftOut = ($schedDriftRaw | Out-String)
  if ($schedDriftOut -match '\[schedule-drift\]\s+status=(\w+)') {
    $schedDriftStatus = $Matches[1]
  } elseif ($schedDriftOut -match '\[schedule-drift\]\s+SKIP') {
    $schedDriftStatus = 'skip'
  }
  foreach ($line in ($schedDriftOut -split "`n")) {
    if ("$line".Trim() -ne '') { Log ("[SCHED-DRIFT] {0}" -f "$line".TrimEnd()) $(if ($schedDriftRc -ne 0) { 'WARN' } else { 'INFO' }) }
  }
  if ($schedDriftStatus -eq 'drift') {
    Log '[SCHED-DRIFT] 上列漂移＝設定回歸，計入本輪失敗（R76：DEF-101-794 的具名豁免已隨 status=ok 達成而退場，drift 不再降級為 WARN）；修法＝以系統管理員身分重跑 tools/install_windows_nightly.ps1（並以 -Status 複查）' 'ERROR'
  } elseif ($schedDriftStatus -eq 'task_missing') {
    # R75：受管任務整支不存在。當時的重點是**不與 drift 共用那條具名豁免**（讓它搭便車
    # 等於把「漏跑」這個最強訊號從 exit code 上拿掉）。R76 豁免退場後兩者同為計失敗，
    # 但**標籤仍分開**：診斷路徑不同（任務不見 vs 設定值漂），END 那行要分得出來。
    Log '[SCHED-DRIFT] 受管排程任務缺席 ⇒ 該任務不可能觸發，計入本輪失敗；修法＝以系統管理員身分重跑 tools/install_windows_nightly.ps1（並以 -Status 複查）' 'ERROR'
  } elseif ($schedDriftRc -ne 0) {
    Log ('[SCHED-DRIFT] rc={0} 但讀不出 status（＝量不出來）——計入本輪失敗，fail-closed' -f $schedDriftRc) 'ERROR'
  }
  # R76：刻意不再有 status=ok 的專屬分支。它此前的職責是「提醒人把 drift 移回硬失敗」，
  # 而那個豁免已經沒了；上方的逐行 Log 迴圈本來就會印出偵測器的「全部 N 項設定符合期望」。
} else {
  # 缺席＝量不出來，**計入本輪失敗**（狀態字留在白名單外即可，見下方判定）。
  $schedDriftStatus = 'absent'
  Log '[SCHED-DRIFT] python 或偵測器缺席（偵測器改名／搬走／$RepoRoot 上一層不是 monorepo 根）——量不出來，計入本輪失敗；R76 起僅 status=ok／skip 不計失敗' 'ERROR'
}

$finalFailures = @()
foreach ($pair in @(
    @('local_ci_gate', $rcGate), @('mutation', $rc1), @('pg-e2e', $rc2),
    @('perf', $rc3), @('drift', $rc4), @('obs', $rc5), @('sdd_chaos', $rcChaos),
    @('sdd_chaos_latest', $rcChaosLatest), @('nightly_anchor', $rcAnchor))) {
  $stageRc = [int]$pair[1]
  if ($stageRc -ne $SKIP_RC -and $stageRc -ne 0 -and $stageRc -ne 2) {
    $finalFailures += ('{0}={1}' -f $pair[0], $stageRc)
  }
}
if ($script:BackfillCommitFailed) {
  $finalFailures += 'nightly_backfill_commit=1'
}
if ($dockerSkipStreak -ge 3) {
  $finalFailures += ('docker_skip_streak={0}' -f $dockerSkipStreak)
}
# 見上方 [SCHED-DRIFT] 段：白名單式 fail-closed。只有 ok/skip＝真正通過；其餘一切
# （drift／task_missing／absent／unmeasured／未知狀態字）一律計失敗——**判定不看 rc**：
# 缺席那一向根本沒有 rc 可看（曾因此靜默通過）。R76：'drift' 已移出白名單，理由見上段。
if ($schedDriftStatus -notin @('ok', 'skip')) {
  # 標籤分三種：task_missing（任務不見了＝會漏跑）／drift（設定值漂了）／unmeasured
  # （量不出來）處置雖同為計失敗，但診斷路徑不同，END 那行必須分得出是哪一種。
  $schedDriftFailLabel =
    if ($schedDriftStatus -eq 'task_missing') { 'schedule_drift_task_missing' }
    elseif ($schedDriftStatus -eq 'drift') { 'schedule_drift_regression' }
    else { 'schedule_drift_unmeasured' }
  $finalFailures += ('{0}=status={1}/rc={2}' -f $schedDriftFailLabel, $schedDriftStatus, $schedDriftRc)
}
if ($finalFailures.Count -gt 0) {
  Log ("END exit decision: exit=1 (failed stages: {0})" -f ($finalFailures -join ', ')) 'ERROR'
} else {
  Log 'END exit decision: exit=0 (no failed stages; SKIP/WARN 不計失敗)'
}

# P1-1：更新 latest pointer，並 echo 給人工 retrieve
# R17 DEF-101-235③ 修復：改用 Copy-ItemWithRetry（比照 Add-LogLineSafe 退避重試機制），
# 最終仍失敗時維持既有降級行為（WARN，不阻斷 exit code）。
$copyLatestResult = Copy-ItemWithRetry -SourcePath $Log -DestinationPath $LatestLog
if ($copyLatestResult.Success) {
  Log "Latest log pointer 已更新: $LatestLog"
} else {
  Log "Latest log pointer 更新失敗（已重試 5 次）：$($copyLatestResult.Error)" 'WARN'
}

# RunId log 輪替（R22 DEF-101-200 ARCH-R15-5 修復）：保留 14 天；pattern 只掃
# nightly_2*.log（時間戳家族，開頭必為年份數字），絕不觸及 nightly_latest.log
# （心跳指標檔，字首非數字）；對齊 mac 側 run_local_nightly.sh 既有 14 天政策
# （find ... -mtime +14 -delete）；刪除失敗（檔案鎖定等）不影響 exit 語意。
try {
  Get-ChildItem -Path $LogDir -Filter 'nightly_2*.log' -File -ErrorAction Stop |
    Where-Object { $_.Name -ne 'nightly_latest.log' -and $_.LastWriteTime -lt (Get-Date).AddDays(-14) } |
    Remove-Item -Force -ErrorAction Stop
} catch {
  Log "nightly log 14 天輪替清理失敗（不影響本次 exit 語意）：$($_.Exception.Message)" 'WARN'
}

Write-Host ("Nightly log: {0}" -f $Log)
Write-Host ("Nightly latest pointer: {0}" -f $LatestLog)
if ($finalFailures.Count -gt 0) { exit 1 }
exit 0
