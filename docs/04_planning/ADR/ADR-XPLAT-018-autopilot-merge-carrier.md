# ADR-XPLAT-018：自動合入的驗證載具——獨立 clone＋`.venv` 連結＋每次自證；寫入者可用 harness 內建隔離（`baseRef: head`）

- **狀態**：**提案 v1.2**（SD-1 起草，SD-2 依 QA 複審 N-03 加 D5，SD-3 依 QA 第三輪 R-02 改 `.env` 為路徑覆寫、clone 去 `--local`，2026-11-25；隨 `docs/02_architecture/Autopilot_Pipeline_Design.md` v1.1 一併送 QA 複審，通過後由主控依〈凍結常態規則〉凍結為 Accepted）。本檔是設計文件，不含生產碼。
- **平台**：平台中立（Windows 11＋PowerShell 為主控機；POSIX 差異逐項寫在 §2）。
- **關聯**：`docs/02_architecture/Autopilot_Pipeline_Design.md` §3（合入管線）、`docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-MG-01～03、REQ-AP-WT-01）、PRD `docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md` 修訂表 v2.1.28 列（掌舵者 2026-11-25 立案原文）。
- **修訂對象**：**部分取代** [ADR-XPLAT-006](ADR-XPLAT-006-parallel-agent-snapshot-fanout.md) §7「已拒絕的方案」中兩列——「直接開 harness 內建隔離」與「linked worktree 當驗證者載具」——以及爭點 4 的裁決「不可直接開啟」。ADR-006 的其他決策（快照式唯讀驗證樹、Stage 2 放棄、Stage 3 擱置、爭點 5 的 `.pth` 事實）**全部維持**。ADR-006 原文不改；CLOSE 窗口在其 §7 表後加一行指向本檔（只增不改）。
- **立案證據**：QA-S 審查 F-04（sid `406454ea-91fc-4481-9c11-b28ed7d9e95f` scratchpad `qa_spec_report.md`）：Autopilot 設計 v1.0 §3.2 步 5 在 `%TEMP%` 的 linked worktree 跑 pre-push 全套；SD-0 與 SD-1 自己的 linked worktree 皆無 `.venv`（提交時 dispatcher 印「找不到 repo 根層 .venv 直譯器」、三層掃描未執行），即 ADR-006 §2.3 記載的「忘了帶 `PYTHONPATH` 就靜默測到主樹」與爭點 5「editable `.pth` 寫死主樹」在本案的再現。

---

## 1. 脈絡

掌舵者 2026-11-25 要求「真正的自動駕駛開發」。合入（把代理成果併回 main）原本由主控手工 cherry-pick，推送才發現紅（G4／G10）。Autopilot 設計要把它做成一支冪等指令，而那支指令必須**在合入結果上**跑 pre-push 同款全套——這裡的載具選擇就是 ADR-006 已經裁過的題目。ADR-006 的裁決對象是「並行 agent 的唯讀驗證樹」，本案多了兩個條件：(1) 驗證標的是**尚未存在於任何工作樹**的合入結果（rebase 之後才有）；(2) 寫入者（代理）已在使用 harness 內建隔離（本 ADR 撰寫時，SD-1 本身就在 `isolation: "worktree"` 內工作）。

## 2. 決定

### D1　驗證載具＝repo 外獨立 clone（不是 linked worktree）

`git clone --no-checkout <主樹路徑> <tempfile.gettempdir()/autopilot-<ts>>`，在 clone 內建拋棄式分支並套上代理提交、checkout。

**不帶 `--local`**（v1.2，SD-3 依 QA 第三輪 R-02 實測）：本地路徑來源下 git 預設就會「能硬連結就硬連結、不能就複製物件」；明寫 `--local` 反而把硬連結失敗變成致命錯誤。SD-3 當回合在主控機實測（暫存目錄 `C:`、來源 repo 在 `D:` 的拋棄式小 repo）：`git clone --local --no-checkout` ⇒ rc 128「fatal: failed to create link … Improper link」；同一對路徑不帶 `--local` ⇒ rc 0。v1.1 的寫法在主控機上連 clone 都建不起來。跨卷時物件改為複製，步驟 0 的空間檢查因此加計物件庫大小（見下表第 3 列）。

| ADR-006 §7 拒絕 linked worktree 的理由 | 獨立 clone 下的狀態 |
|---|---|
| 共用 `refs/stash` | **結構上不共用**：clone 有自己的 `.git`（`git rev-parse --git-common-dir` 指向 clone 自己）；`.git/config`、`.git/info/exclude` 同樣不共用（ADR-006 §8 第 10 點的附帶問題一併消失） |
| 無 `.venv`（忘了帶 `PYTHONPATH` 是靜默失效） | 由 D2 組裝；失效改為**大聲**（D3 自證 fail-closed） |
| 真實磁碟貴一個數量級 | 物件在同一卷時由 git 自動硬連結共享，跨卷時複製（v1.2：不帶 `--local`，見上）；工作樹在 Windows 全額佔碟（無 clonefile），合入步驟 0 先檢查可用空間 ≥ 2×已追蹤檔總大小，**暫存目錄與主樹不同卷時再加計物件庫大小**（`git count-objects -v` 的 `size-pack`＋`size`；同卷與否以兩路徑的 `os.stat().st_dev` 判），不足 ⇒ `no_space`（ADR-006 §2.3「每棵驗證樹全額佔碟、開樹前檢查餘裕」逐字沿用） |

為什麼不用 ADR-006 的整樹拷貝（`cp -c -R`／`robocopy`）：合入結果要先 rebase 才存在，整樹拷貝會把主樹的未提交狀態與 `.git` 一起帶過去，rebase 必須在拷貝內做、等於在一份含主樹 stash 與 config 的 `.git` 上寫——那正是 ADR-006 要避免的共用面；且 Windows 無 clonefile，整樹拷貝連 `.venv` 一起全額複製（數 GB）。獨立 clone 只帶已提交內容，符合「驗證標的＝合入的提交」。

### D2　`.venv`＝連結到主樹 `.venv`＋`PYTHONPATH` 指向 clone

- clone 根建 `.venv` 連結（Windows＝directory junction，POSIX＝symlink）指向主樹 `.venv`。WHY：`tools/git-hooks/pre-push` 的 `pick_repo_python` 只認 `$TOPLEVEL/.venv`（DEF-200-315，互動式入口不落回 PATH），沒有它 pre-push 全部 leg 在「找不到 python」上 fail-loud。
- 全套環境一律設 `PYTHONPATH=<clone>/AutoClaude<os.pathsep><clone>/tools`。WHY：ADR-006 爭點 5 已證 editable `.pth` 寫死主樹；`PYTHONPATH` 項在 `sys.path` 中排在 site-packages（含 `.pth` 加入的路徑）之前，`import autoclaude`／`import lib` 先解析到 clone。這正是 ADR-006 爭點 5 的指定處置（「絕對路徑直譯器＋明文設 `PYTHONPATH` 指向拷貝樹」），本 ADR 把它機械化，不再靠任務書記得。
- 與 ADR-006 §7「symlink 或複製 `.venv` 以求隔離」的關係：那一列拒絕的是「以為連結 venv 就隔離了」——本 ADR 不靠連結隔離（連結只為讓 pre-push 找得到直譯器），隔離靠 `PYTHONPATH`，且由 D3 每次驗證。
- 清理：只刪連結本身。刪前驗 `Path.is_junction()`（Windows，Python 3.12+；3.11 以 `os.readlink` 成功與否判）或 `is_symlink()`；驗不到即中止清理並記痕跡，不遞迴刪除（記憶 `cleanup-after-tests-convention`：指向 repo 的 junction 只刪連結本身）。

### D3　每次自證（fail-closed）＋紅綠自證測試

- 執行期自證（合入步驟 4.5）：以 clone 的 `.venv` 直譯器、全套同一份環境，在 clone 根執行 `import autoclaude, lib.quota_policy` 並印兩者 `__file__`；任一不在 clone 之下 ⇒ `MERGE_VERDICT=carrier_leak`，不跑全套。這把 ADR-006「失效是靜默的」那一格改成大聲。
- 測試期紅綠自證（TCS AC-MG-03b、E2E-AP-MG-03；執行期自證的 AT 是 AC-MG-03a）：在 clone 的 `tools/`、`AutoClaude/`、`AISDLC_SDD/<LATEST>/` 三個子樹各植一個會讓對應 leg 轉紅的突變（主樹不植）⇒ 全套必紅。主樹沒有這些突變，所以「必紅」本身就證明子行程鏈（pre-push → 子專案 hook → `local_ci_gate` → pytest）每一層都在測 clone、沒有在某一層丟掉 `PYTHONPATH` 而回頭測主樹（editable `.pth` 指向的正是主樹）——執行期自證只驗頂層，這條驗全鏈。對應突變 MU-MG-6：拿掉 `PYTHONPATH` 注入 ⇒ 這條 AT 必須轉紅（全套變綠＝測到主樹）。測試一律不改真主樹。

### D4　寫入者可用 harness 內建隔離，前提三條

ADR-006 爭點 4 的三項事實逐條處置：

| 爭點 4 事實 | 處置 | 機械物 |
|---|---|---|
| ① 從 `origin/main` 播種（看不到在途成果） | `.claude/settings.json` `worktree.baseRef: "head"`（官方設定鍵，SD-0 2026-11-25 查官方文件：「`"head"`: branch from your current local `HEAD`, so the worktree carries your unpushed commits」） | TCS AC-WT-01a（設定存在）、E2E-AP-WT-01（真 `claude -p` 派隔離子代理，斷言起點含未推送提交） |
| ② 建立具名分支（與「只用 main」抵觸） | 代理分支只存活到合入：合入步驟 6 `git branch -d` 收回；main 是唯一長存分支、唯一推送目標。「只用 main」的原意（不開長期 feature branch、不推非 main 分支）不受影響 | TCS AC-MG-01e（清理後 `git branch --list "worktree-agent-*"` 回到起始集合） |
| ③ 不回收（殘留分支落後 105 commit） | 合入步驟 6 `git worktree remove`（不帶 `--force`）；殘留普查鎖：合入痕跡判 ok／noop 的代理分支或 worktree 仍在 ⇒ 紅；`sessionctl status` 顯示殘留數 | TCS AC-WT-01c |

驗證**不在**代理的 linked worktree 內做（D1）；代理自己在 worktree 內跑的單元測試只是開發迴圈，不是合入閘。

### D5　機器本地狀態：白名單帶入＋基線對照（v1.1，QA 複審 N-03；接手 ADR-006 爭點 3「量測機器本地狀態的那一族另案處理」）

獨立 clone 只帶已提交內容，主樹的 ignored 機器本地狀態不在裡面。SD-2 當回合唯讀普查主樹（`git ls-files --others --ignored --exclude-standard --directory`）的現存項：`.env`（四層 env 鏈第三層）、`.dev_env_state.json`（`tools/dev_start.py` L54 寫、`tools/lib/dev_platform_provenance.py` 與 `tools/git-hooks/prepare-commit-msg` 讀）、`AISDLC_SDD/AISDLC_SDD_v0.01/arch-fitness.json`、`AISDLC_SDD/AISDLC_SDD_v0.01/build/reports/**`、`.hypothesis/`、`.act-runs/`、`.vscode/`、`.claude/worktrees/`、`.venv/`。缺了它們，clone 內的全套可能出現主樹推送不會有的紅（假紅：merge 永遠 `red`、自動駕駛卡死），或因 `.env` 缺席讀到出廠值而假綠。兩道處置：

1. **白名單帶入**（tools/lib/autopilot/carrier.py（實作階段新建）單一常數 `CARRIER_LOCAL_STATE`，每筆附 WHY；**預設不帶**，只有「全套會讀它當判定輸入、缺席會改變判定」者才入表）。初始成員與處置：

   | 項 | 處置 | WHY |
   |---|---|---|
   | `.env` | **不進 clone**（v1.2，R-02；取代 v1.1 的同卷硬連結）：clone 內不產生任何 `.env` 檔；全套子行程環境設路徑覆寫 `AUTOSDD_LOCAL_ENV_FILE=<主樹>/.env`，env 鏈的本機層讀者改從該路徑**唯讀**讀取（規則見表後〈`.env` 路徑覆寫〉） | 四層 env 鏈的本機層；缺席＝讀出廠值，可能假綠，所以必須讓 clone 讀到主樹那一份。v1.1 的硬連結有兩個問題：①主控機暫存目錄在 `C:`、repo 在 `D:`，硬連結必然跨卷失敗，每次合入都判 `carrier_divergence`（QA 第三輪 R-02 實測環境）；②硬連結與主樹是同一個檔，clone 內任何就地改寫都會改到主樹的機密檔。路徑覆寫兩個問題都沒有：不依賴卷，clone 裡沒有可寫的那一份 |
   | `.dev_env_state.json` | 帶入：複製（非機密、數百位元組） | 平台出處判準讀它；缺席會走「未跑 dev_start」分支而與主樹不同 |
   | `.venv/` | D2（連結） | — |
   | `arch-fitness.json`、`build/reports/**` | 不帶 | 全套的**產物**，不是輸入；clone 內重新產生 |
   | `.hypothesis/` | 不帶 | 快取；缺席只影響速度與範例重播，不改判定（重播差異由基線吸收） |
   | `.act-runs/`、`.vscode/`、`.claude/worktrees/` | 不帶 | 與全套無關 |

   **`.env` 路徑覆寫**（v1.2，R-02）：
   - **為什麼是路徑覆寫、不是把值注入子行程環境**（QA 建議 (b) 的兩個做法擇一）：env 鏈是「行程 env ＞ `AutoClaude/.env`（引擎三鍵）＞ 根 `.env` ＞ `env.shared` ＞ 出廠」（`tools/lib/quota_env_layers.py` 檔頭、`AutoClaude/autoclaude/utils/config.py` `_ENV_FILES`）。把 `.env` 的值灌進行程環境，等於把它從第三層抬到第一層：會蓋過 `AutoClaude/.env` 的引擎三鍵；`--env-doctor` 與讀 `os.environ` 的測試會看到來源變成 process；`.env` 裡的機密（API key、DB DSN）也會出現在每一個子行程的環境裡，而 `AutoClaude/autoclaude/execution/boot_self_check.py` 的 `permission_bypass_allowed_from_env()`（L360～L363）刻意只讀行程環境、不讀 `.env`（「這是安全閘，要由啟動方式明確注入」）——`.env` 若寫了那個旗標，注入會讓這道安全閘在 clone 內打開、在主樹不開，判定與主樹不同。路徑覆寫只換「第三層從哪個檔讀」，層序與來源標籤都不變。
   - **讀者**：根 `.env` 的讀者只有兩個家——harness 側 `quota_env_layers`（`merged_file_env()`、`diagnose()` 的本機層路徑）與引擎側 `config.py` 的 `_ENV_FILES` 第二項（根 `.env`）。兩者改為：`AUTOSDD_LOCAL_ENV_FILE` 有設，**且** `<repo 根>/.git/autopilot-clone` 標記存在（步驟 4.5 由載具寫入 clone 的 `.git/`，不在工作樹、不被追蹤），**且**呼叫端讀的是預設 repo 根（測試傳入的拋棄式 root 不受影響）⇒ 本機層改讀該路徑；三條件缺一 ⇒ 照舊讀 `<repo 根>/.env`。WHY 要標記：沒有它，任何行程設這個變數就能把本機層換成任意檔，等於多一條改額度門檻的路；只認 autopilot clone，主樹與一般 worktree 設了也無效。WP-MERGE 第一動作以 `git grep` 重查根 `.env` 的讀者，表外新讀者同 commit 納入。
   - **唯讀**：讀者只以讀取模式開檔。會寫本機層的 `python tools/lib/quota_policy.py --env-doctor --fix` 在覆寫生效時拒寫（rc 2，印「本機層由 AUTOSDD_LOCAL_ENV_FILE 指向主樹、唯讀」）；`tools/git-hooks/post-merge` 依其檔頭契約（advisory、一律 exit 0；既有鎖 `test_quota_env_layers.py::test_the_hook_is_tracked_executable_lf_and_only_ever_exits_zero` 不動）比照其 `AUTOSDD_UNATTENDED` 分支：覆寫生效時只體檢、不呼叫 `--fix`，印含「唯讀」的訊息後 exit 0（v1.3，QA 第四輪 R4-01）。
   - **驗證**（步驟 4.5，取代 v1.1 的「`.env` 存在且雜湊相等」）：主樹有 `.env` 時，①clone 根沒有 `.env`；②以 clone 的 `.venv` 直譯器、全套同一份環境，印出 harness 側本機層路徑與引擎側 `_ENV_FILES` 第二項，兩者都必須解析到主樹 `.env`；③載具讀主樹 `.env` 的內容雜湊入基線鍵。任一不符 ⇒ `carrier_divergence`（附哪一項），不跑全套。主樹沒有 `.env` ⇒ 不設覆寫、跳過並記痕跡（clone 同樣沒有，語意與主樹相同）。全套跑完若 clone 根出現 `.env`（某測試寫了它）⇒ 記痕跡 `clone_env_written`；它在覆寫下不被讀、隨 clone 刪除，主樹不受影響。

   WP-MERGE 第一動作以「同一 HEAD 的乾淨 clone 跑全套 vs 主樹 pre-push」逐 leg 對照，把普查中缺席會改變判定的項補進表（同一 commit 改本表）；之後新增 ignored 輸入檔＝改表。帶入後、跑全套前，**每筆白名單項在 clone 內必須存在且內容雜湊等於主樹**（主樹本身沒有該檔者跳過並記痕跡），否則 `MERGE_VERDICT=carrier_divergence`（附缺項），不跑全套。
   **主樹髒判準的例行帳本白名單**（v1.3 追記，DEF-200-672；首戰 B 棒真機揭露）：步驟 0／6 的「主樹須乾淨」不是 clone 載具白名單，而是另一張表 `carrier.ROUTINE_LOCAL_LEDGERS`——主樹上例行會被改的**已追蹤只增列檔**（現為 `docs/06_quality/SelfImproving_Event_Ledger.jsonl`，SI 巡邏每次執行追加一列）。只略過 ` M`（工作樹已修改）；新增／刪除／衝突一律仍算髒。不帶進 clone（clone 取自 HEAD，帳本內容與合入判定無關）；ff 時若合入內容也動同一檔，git 自己拒絕覆寫未提交變更 ⇒ `ff_refused`，大聲不靜默。**主樹根**（DEF-200-671）：由 `git rev-parse --git-common-dir` 的父目錄推，不從工具檔位置推（linked worktree 內執行時工具檔位置是 worktree）。
2. **基線對照**：同一 clone、同一環境，在套上代理提交**之前**（主樹本地 HEAD）先跑一次同款全套作基線；以 `(主樹 HEAD sha, CARRIER_LOCAL_STATE 內容雜湊, 主樹 .venv 直譯器路徑)` 為鍵快取於 `~/.autosdd/autopilot/baseline.jsonl`，同鍵且結果為綠者重用、不重跑（主樹 HEAD 不變時連續合入只付一次基線）。判定：基線綠＋候選紅 ⇒ `red`（代理的）；基線紅 ⇒ 候選的紅 leg 集合 ⊆ 基線紅 leg 集合 ⇒ `MERGE_VERDICT=carrier_divergence legs=<基線紅 leg>`（載具或主樹本身的問題，不算到代理頭上；產修復任務書，主控派修載具／主樹，不 ff）；候選多出基線沒有的紅 leg ⇒ `red`（只列多出的 leg）。
   - WHY 不用「最近一次主樹 pre-push 綠的痕跡」當基線：主樹 pre-push 跑在主樹、不跑在 clone，它證不出 clone 這個載具本身是否與主樹等價——正是要量的東西。
   - 誠實劃界：基線只吸收「主樹 HEAD 在 clone 內就紅」的載具差異；代理提交**與**機器本地狀態互動才出現的差異（代理新增一個讀 ignored 檔的測試），基線看不見，由白名單普查與 `carrier_divergence` 的缺項檢查承接；假綠方向（缺檔讓某 leg 變寬鬆）只由白名單帶入防。

## 3. 被拒絕的替代

| 方案 | 拒絕理由 |
|---|---|
| 維持 v1.0：`%TEMP%` 下 linked worktree 跑全套 | 無 `.venv` ⇒ pre-push fail-loud；補上 `.venv` 連結後仍共用 `refs/stash` 與 `.git/config`（ADR-006 §2.3） |
| 在主樹上 rebase＋跑全套 | 主樹常為髒（ADR-006 爭點 2 實測）；違反「主樹在 ff 之前從未被寫」的不留半套條件 |
| 每次合入建新 venv | 分鐘級＋需網路（ADR-006 §7 同列理由） |
| 設 `AUTOSDD_ALLOW_PATH_PYTHON=1` 讓 pre-push 落回 PATH python | 那是人為逃生口；由 Claude Code 衍生行程設定它等同模型自設逃生口（Autopilot 設計 §5 的同型問題） |
| 容器 | ADR-006 §7 同列理由（大量判準量測主機狀態） |

## 4. 後果

- 正面：合入閘測到的是合入樹，且這件事每次被驗；寫入者隔離與 main-only 原則並存；殘留分支有鎖；機器本地狀態的差異不會被算成代理的紅（D5 基線）。
- 負面（D5）：主樹 HEAD 每變一次多付一次基線全套（同鍵重用）。（v1.1 的「`.env` 跨卷時無法帶入」已由 v1.2 的路徑覆寫消除；代價是根 `.env` 的兩個讀者家各多一個條件分支，以及 `--fix` 在 clone 內拒寫、post-merge 在 clone 內只體檢不修。）
- 負面（D1，v1.2）：暫存目錄與主樹不同卷時，物件庫整份複製一次（時間與空間），步驟 0 已加計。
- 負面：Windows 每次合入一棵全額工作樹（數百 MB 等級，以 `df` 類工具量，不用 `du`，ADR-006 §2.3）；連結的建立與刪除是新的平台差異面（D2 已逐平台寫明）。
- 誠實劃界：執行期自證只驗兩個頂層套件的解析；以 `importlib` 動態載入或子行程清空環境的路徑，只有測試期紅綠自證（三子樹各一突變）看得到，且只對植了突變的那幾條 leg 有鑑別力。

## 5. 三問

1. 另一台機器會不會回來？junction／symlink 依平台分支、刪除前驗身分；`PYTHONPATH` 分隔符取 `os.pathsep`；自證每次執行；每台機器不同的 `.env`／`.dev_env_state.json` 由 D5 處置（`.env` 以路徑覆寫讀該機器主樹那一份、`.dev_env_state.json` 複製，逐筆驗）；暫存目錄與 repo 是否同卷因機器而異（主控機即不同卷），v1.2 起 clone 不帶 `--local`、`.env` 不靠硬連結，兩種配置走同一條路，只差空間檢查是否加計物件庫；其餘機器本地差異由同機基線對照吸收（基線鍵含主樹 HEAD 與白名單雜湊，跨機器不共用）。
2. 文件／座標是否一致？Autopilot 設計 §3、TCS、ADR-006 §7 後加的指向行（CLOSE）、根 CLAUDE.md 鐵律七檢查表第 4 條加註，同 commit 收齊。
3. 有沒有「之後再看」？無；Windows 佔碟是已知成本，已由步驟 0 的空間檢查處置；ADR-006 爭點 3 的機器本地狀態族由 D5 接手（白名單初始成員由 WP-MERGE 第一動作以逐 leg 對照補齊，屬實作步驟、不是延後）。

---

## 6. 增節（只增不改，2026-12-09，Architect 第 2 棒）：推送後 CI 紅閉環

- **狀態**：提案（隨 `docs/02_architecture/Autopilot_Pipeline_Design.md` §21 送 QA 獨立審查；PASS＋主控親驗無 P1／P2 後依〈凍結常態規則〉凍結）。§1～§5 原文一字不改。
- **上游**：PRD v2.1 §4.5.14（R-4.5.14-1～8＝REQ-AP-CI-02～09，修訂表 v2.1.38 列，提交 f20ed076）；掌舵者 2026-12-08 原話「CI 檢測與修復, 請寫入架構, 機械檢查……請確認以上功能都已經完備！」。
- **立案證據（非構造）**：①be02a8ed 三線紅，任務書 `~/.autosdd/autopilot/fix-20261208T142906221835Z.md` 只有 `sha=`，全 repo 無消費者；②OI-20261208-027 以人讀證據結案（OIR 帳 L564）後 CI 仍因同族紅（L577 手動立案、修復提交 eabcd3ce 仍標 027）；③bac716a5 的 macos-compat-ci run 48110959155 attempt 1：分片 3 job `147635525486` `conclusion=cancelled ∧ steps=0 ∧ runner_name="" ∧ 15.0 分`，annotation「The job was not acquired by Runner of type hosted even after multiple attempts」＋「Due to capacity constraints…」；下游彙總 job `147646536471` 因缺片 `failure` ⇒ **run 級 `conclusion=failure`**。現行 REQ-AP-CI-01 的 `queue_timeout_minutes()`（`tools/lib/ciwait/core.py` L177）在 run 級結論不是 `cancelled` 時直接回 None ⇒ 判 `other` ⇒ 不重跑；主控手動 `gh run rerun 48110959155 --failed`（Architect 2026-12-09 以 `gh api …/attempts/1/jobs` 與 `check-runs/147635525486/annotations` 唯讀現查）。結論：**CI-01 不涵蓋此型**，是缺口不是誤操作。

### D6　CI 紅閉環的骨幹＝「推送內加速＋OIR 承接」雙路，判準單一家在 `ciwait`

| REQ | 決定（機制落點） |
|---|---|
| CI-02 推送後必等 | `autopilot push` 保留前景 `ci_wait`（加速路）；**新增**：前景等待逾時（rc 3）或無人窗口預算不足時，一律開 OIR CI 項（`check={"ci": sha}`、狀態 pending）把控制交給 OIR 驅動器（承接路），`PUSH_VERDICT=ci_pending oi=<id>`。裸 `git push` 由 pre-push advisory（改為 `ci_wait --once` 逐 workflow）＋CI-09 普查（以 gh 真實紅 run 為母體、對 OIR 覆蓋）兩層覆蓋；不加守衛（無暴露證據，見 D10） |
| CI-03 自動立案＋擷取 | `ciwait` 新檔 `failures.py`：逐失敗 job `gh run view <run> --job <id> --log-failed`，以共用扁平檔 `tools/lib/failure_patterns.py`（自 `tools/lib/autopilot/failure_evidence.py` 抽出兩條 regex，兩套件各自 import 扁平檔，不跨套件 import）抽失敗測試名＋尾段；`classify.py` 依封閉集判類別（規則表，判不出＝`unknown`）。`ci_wait` 新旗標 `--failures-json <檔>` 落資料檔；`autopilot push` 讀該檔寫任務書、以子行程 `tools/openitems.py open --kind auto --check '{"ci":…}'` 立案（走資料與 CLI，守 `test_tools_lib_package_import_boundary.py`）。冪等鍵＝SHA |
| CI-04 雲端容量 | `ciwait` 新檔 `capacity.py`：判準改在 **job 級**——job `cancelled ∧ steps=0 ∧ runner_name=""` ∧（annotation 命中容量字樣表 ∨ 既有 14.5～16 分窗）；同 run 其餘非綠 job 必須全是「衍生失敗」（彙總 job 的 `--log-failed` 問題行**只有**缺片行，字樣常數 `MISSING_SHARD_PREFIX` 住 `tools/lib/suite_shard.py`，`shard_census` 與 `ciwait` 同源）；任一 job 是程式紅 ⇒ 整 run 不重跑（保守）。命中 ⇒ `gh run rerun <run> --failed`，同 SHA ≤2（沿用 `QUEUE_RERUN_MAX`），痕跡 `ci_rerun {run, attempt, rule, job}`。`wait` 與 `--once` 共用此判準 |
| CI-05 綠才結案 | OIR 新 check 子型 `{"ci": "<sha>", "workflows": [...]}`（比照既有 `{"realverify": …}` 子型）。判準＝**逐紅 workflow**：取 origin/main 上「是該 SHA 後代或本身」且有該 workflow run 的最新提交，其最新 attempt `success` 才算綠（WHY：workflow 有 `paths` 過濾，「最新 SHA 每條皆綠」會因該 workflow 沒跑而永遠 pending 或誤判）。CI 項 `convert`／`retire`／`close --by human` 一律拒；只准 `close --by check` 與驅動器結案 |
| CI-06 Linux 腿 | `autopilot` 新檔 `linuxleg.py`：clone 內算受影響 `tools/tests` 檔 → `docker run --rm` 固定映像（由已追蹤 Dockerfile 建、雜湊入 verdict）只跑受影響檔，於持有全機單套鎖期間、Windows 全套之後串行執行。模式 `observe`（預設：結果寫入 `MERGE_VERDICT linux=ok|red|skip`，不擋 ff）→ `gate`（擋 ff）；升級判準見 APD §21.6。docker／映像缺席 ⇒ `linux=skip reason=…`，永不偽綠。merge 期間不拉映像（無網路依賴） |
| CI-07 無人叫醒源 | OIR 驅動器（排程、session 外）。CI check 子型是零 token 的 gh 讀取 ⇒ **不受** interactive／quota／window_cap 延後；「仍紅／未完成」記 `attempt result=pending`，**不計入** `max_attempts`，以新參數 `ci_poll_minutes` 重排；開立逾 `ci_max_open_hours` 仍未綠 ⇒ `escalate reason=ci_stale`（失效可見、不無限） |
| CI-08 環境一致 | `autopilot` 新檔 `childenv.py`：clone 內全套子行程環境＝登記鍵（平台系統鍵＋`AUTOSDD_LOCAL_ENV_FILE` 等 D5 鍵＋測試鍵）白名單，其餘不繼承；實際鍵集合落 `merge.jsonl`。測試所需鍵的登記表與此同家；鎖測試以 AST 掃 `tools/tests` 的環境讀取，未登記即紅；缺鍵時測試自給可攜預設（不退深路徑） |
| CI-09 歸因普查 | （2026-12-24 已由 CI 非綠看板 `ci_wait --board --recompute` 取代，原模組與探針已刪）母體＝`gh run list` 的 main 紅 run，對 OIR CI 項，輸出類別計數、紅到綠時差、未覆蓋紅（含裸推）。唯讀、不接閘門 |

### D7　積壓可見：CI 項同時是「修復工作」

OIR `backlog`（第七類停的取數面）納入「`check.ci` 且最近一次結果為紅（非 pending、非 `cloud-capacity`）」的 auto 項，`claim` 對其放行；結案仍只走機械驗證。WHY：只開 `kind=auto` 而不進 backlog，主控不會被推去修（auto 項不在積壓清單）；另開一筆 `work` 又會出現可被人讀證據結案的旁路。單一項目兩種角色，避免兩筆帳不同步。sessionctl 不改：`idlework` 以子行程讀 `openitems.py backlog --json`，語意擴充在 openitems 內完成。

### D8　雲端容量用盡不派修復棒

`exhausted` 後 CI 項類別 `cloud-capacity`、題名標「非程式錯」、不進 backlog；它由「該 workflow 的下一個後代 SHA 跑綠」自然結案（D6 CI-05 判準），或逾 `ci_max_open_hours` 升級。連續 7 天每天 exhausted ⇒ 沿用 APD §6 的 `[COST]` 觸發條件（換付費 runner），不另訂。

### D9　E2E 用專屬探針 workflow，不在主線製造紅

新 workflow `.github/workflows/ci-e2e-probe.yml`：只在 push 到 `ci-e2e/**` 分支觸發，ubuntu、單一步驟跑已追蹤探針腳本（依分支內旗標檔決定紅／綠，紅時印 unittest 格式失敗標頭）。`ci_wait`／`autopilot push`／OIR CI 子型皆帶 `--branch`（預設 `main`），E2E 對一次性分支跑真推送、真 gh、真擷取、真驅動器結案，收尾刪分支並以 `close --by check` 正常結案（不以作廢繞過）。雲端容量無法誘發 ⇒ 以 run 48110959155 的錄製 gh 回應作重放夾具（非構造）。

### D10　守衛面

本增節全部落在 `tools/lib/{ciwait,autopilot,openitems}/`、`tools/lib/failure_patterns.py`、`tools/lib/suite_shard.py`（只加常數）、`tools/ci_wait.py`、`tools/autopilot.py`、`tools/openitems.py`、`tools/git-hooks/pre-push`、`tools/probe/`、`.github/workflows/ci-e2e-probe.yml`、`docs/06_quality/OpenItems_Protocol/params.json`——**皆不在**根 CLAUDE.md〈守衛面准入〉清單；不動 `.claude/**`、`tools/lib/sessionctl/**`。裸 `git push` 加 PreToolUse 擋、Stop「推了沒等 CI」閘：無暴露證據（本棒未找到裸推致紅無人看的逐字稿），登記〈理論洞清單〉P4，由 CI-09 普查的「未覆蓋紅」數量作症狀閘（>0 即為暴露證據，屆時再開）。

### 被拒絕的替代（本增節）

| 方案 | 拒絕理由 |
|---|---|
| 新開 `ciloop` 套件統籌 | 零件已在 `ciwait`／`autopilot`／`openitems`，新套件只多一層轉手與一條跨套件 import 例外（Rule 2） |
| `autopilot` 直接 `import openitems`／`ciwait` | 違反 SSOT §2 函式庫列「不得互相 import 對方套件」；改走 CLI 子行程與 `--failures-json` 資料檔 |
| CI 結案沿用 `kind=work`＋人讀證據 | 即 OI-027 暴露形態 |
| 「最新 SHA 每條 workflow 皆綠」當結案判準 | `paths` 過濾使紅 workflow 在後續 SHA 可能不跑 ⇒ 永遠 pending；或拿不相干 workflow 的綠誤結 |
| 擴大 `queue_job()` 窗或改看 run 級 `cancelled` 以吸收容量取消 | run 級結論會被衍生失敗蓋成 `failure`（本案實況）；放寬時間窗會把真取消吸收成重跑。改 job 級＋annotation＋衍生失敗判準 |
| 一律重跑紅 run（flaky 掩護） | 會吸收真程式紅；`flaky` 類只在「同 SHA 人工／容量重跑後翻綠且無程式變更」時事後標註，不觸發自動重跑 |
| `act` 跑整支 workflow 當 Linux 腿 | 跑全集，撞全機單套鎖（OI-20261207-017）；`.act-runs/ledger.json` 末筆 2026-08-06 rc=1，四個月未維護 |
| Linux 腿一開始就擋 ff | 容器內缺主機狀態的假紅率未量；先 observe 量 precision 再升級（§1～§5 拒絕「容器當載具」的理由在此仍成立，故它只是附加腿、不取代 clone 載具） |
| 推送 session 內長等 CI（拉長前景 timeout） | 無人窗口 print 模式背景上限與工具 timeout 結構上不足（DEF-200-575）；叫醒源必須在 session 外 |

### 後果

- 正面：CI 紅從「主控記得」變成程式立案＋機械結案；裸推的紅有普查兜底；雲端容量不再需要人工 rerun；積壓單一項目雙角色，不會帳不同步。
- 負面：OIR 驅動器多一類高頻（每 `ci_poll_minutes`）零 token 排程；`ciwait` 由 1 檔長成 5 檔；新增一支 workflow 與一個本機 docker 映像的維護面；`autopilot merge` 多一段數分鐘的 Linux 腿。
- 誠實劃界：Linux 腿抓不到 macOS 專屬（BSD 工具、`/private/var`）與 GitHub runner 映像漂移（py launcher 消失型），由 CI-05「綠才結案」兜底；類別判定是規則表，新型失敗落 `unknown`，靠 CI-09 普查的 `unknown` 計數促成規則補齊。

### 三問（本增節）

1. 另一台機器會不會回來？判準只吃 GitHub API 欄位、OIR 帳與 git 祖先關係；docker 缺席誠實 `skip`；環境白名單逐平台列系統鍵；排程沿用 OIR 驅動器的雙平台落點（schtasks／launchd）。
2. 文件／座標一致？PRD §4.5.14（上游）、本節、APD §21、TCS-Autopilot（SD 增 REQ-AP-CI-02～09）、SSOT §3 ciwait／autopilot／openitems 三列補檔名、根 CLAUDE.md 鐵律六 `ci_wait` 列與現查表、compat-ci `paths`、`params.json` 新參數，CLOSE 同 commit 收齊。
3. 「之後再看」？裸推守衛與 Stop 閘是登記的理論洞（有明確再開症狀：CI-09 未覆蓋紅 >0），Linux 腿 observe→gate 有數值升級判準，皆非延後。
