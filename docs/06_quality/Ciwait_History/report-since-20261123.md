# 30 天內仍紅的 CI 執行逐筆追 BUG（B3 棒，2026-12-24）

母體：`ci_nongreen_now.json` 中 2026-11-23 以後的 failure 33、cancelled 8，**合計 41 筆，41 筆全部歸因**；查不出 0。
逐筆對照：`recent-red-root-causes\runs.jsonl`（41 列，產生腳本斷言與母體逐一相符）。
依每筆的主群判定：**仍存在 5｜已根治 36**。本棒**沒有改任何程式碼**（worktree HEAD 仍是 `a84e77fd`，`git status` 乾淨），無重釘。

## 1. 仍存在

### C01 macOS 託管 runner 領不到機器（主群 5 筆，另 1 筆首跑帶到）
- run：51327656968、51241091714、50850853254、50053356748、50012001015；45427135743 第 1 次嘗試也是此型。
- 原文：`The job was not acquired by Runner of type hosted even after multiple attempts`。job 步驟數 0、排 15 分鐘後取消；分片彙總 job 因缺片（`分片紀錄不完整或 N 不一致`）把整個 run 蓋成 failure。
- **今天仍發生**：母體外的 main 推送 51381879304（`41a59a8b`，2026-12-23T16:28Z）同型；之後 dispatch 51389004042 全綠。
- 修復提交：無（GitHub 側容量）。census 的 `proven_fixed_by`（`e1e8cc4a`、`11755c0b`）只是後代綠，不是修復。
- 既有緩解：`tools/lib/ciwait/capacity.py` 已認得這型（含彙總衍生失敗），`702d4746` 讓預跑分支改道到自己的分支。
- 給 CI 看板（屬 `tools/lib/ciwait/**`，本棒未碰）：缺陷群判定請沿用 `capacity.py`，不要把彙總 job 的 failure 算成程式缺陷。驗收＝用 51381879304 當輸入，分類結果為容量而非程式紅（本棒未實跑分類器，屬待驗；OI-20261218-001）。

## 2. 已根治 36 筆（依首跑成因）

「本機」＝本回合在 `a84e77fd` 的 worktree 真跑該失敗測試。「CI」＝`41a59a8b` 的雲端綠：root-infra 51381887991、windows 51381879252、macOS dispatch 51389004042、agentconsole 51381879417；shellcheck 只到 51298808216（`e1e8cc4a`）。`a84e77fd` 尚無 CI 結果。
run 欄只列末 5 碼；「筆」＝主群筆數，括號內是另外帶到該成因的 run。

| 群 | 筆 | run | 成因 | 修復 | 今日 |
|---|---|---|---|---|---|
| C02 | 1 | 91702 | 預跑分支的拋棄式 clone 沒有 `main` ref（`fatal: invalid reference: main`） | `702d4746` | 本機 engine-bridge＋拋棄式 PG18：3 passed |
| C03 | 2 | 59229、59171 | `sys.path.insert` 無法靜態解析（鎖本身抓到） | `41a31a87`、`f38c7ba3` | 本機 50 passed |
| C04 | 3 | 64202、64193、64154 | backtest 路徑 262 字元、realverify 依賴 `.venv`、worktree 守衛非 Windows 放行 | `7f7dac34`、`ec755bd2`、`200f402e` | 本機＋CI |
| C05 | 2 | 21468、21451 | 推回文案測試未釘平台 | `34c5e14f` | 本機＋CI |
| C06 | 1 | 21507 | Windows 並行 obs-add 共享違規（時序，產品缺陷） | `c76e4239`（行程內鎖，非重試） | 本機加負載 |
| C07 | 2 | 34690、34645 | RV-WP71 平台閘擋掉案例、成功時也呼叫排程器 | `37e2ced1` | 本機＋CI |
| C08 | 1 | 34685 | 8.3 短名期望值 | `37e2ced1` | 本機＋CI |
| C09 | 3 | 34562、34561、34513 | 測試把 Windows＋UTC+8 當常數 | `b3460f5b` | 本機＋CI |
| C10 | 1 | 98605 | root-infra 單一 job 超過 20 分鐘 | `146166ea`（切片，非加長逾時） | 現在 46 秒／上限 20 分；最長分片約 6.5 分 |
| C11 | 6 | 65675、65634、65581、92630、92569、92491 | 真載具 E2E 依賴本機 `.venv` 整類 skip，撞落款集合／天花板 | `9289799f`、`7a9e1fd5`（讓它真跑） | CI |
| C12 | (2) | 92630、92569 | POSIX 用 rmdir 清 symlink | `36f1d6f5` | 本機＋CI |
| C13 | (2) | 92569、92491 | quota override 比較未 resolve | `bc10b125` | 本機＋CI |
| C14 | 1 | 92484 | shellcheck 基線過期 | `d91a47fa` | 本機 rc=0（9／9） |
| C15 | 2 | 89508、88660 | 換帳號測試假設宿主平台 | `26b9cba7` | 本機＋CI |
| C16 | 2 | 88599、37270 | E2E 子行程未強制 UTF-8 | `9dd8293c` | 本機（帶 PYTHONUTF8）＋CI |
| C17 | 1 | 58602 | 清理斷言用子字串比對 | `f0ecf9cc` | 本機＋CI |
| C18 | 1 | 35743 | 沙盒 git 背景維護撞 teardown（時序） | `0885ea3f` | 本機加負載 |
| C19 | 1 | 17458 | SpawnTest 讀到真行程表 | `5bf381b4` | 本機加負載 |
| C20 | 2 | 17375、17257（26385、26379） | 三支 E2E 整類 `skipUnless(win32)` 撞天花板 | `5bf381b4`、`2a56d3ff`（POSIX 改真跑） | CI |
| C21 | 1 | 26601 | engine-bridge CLI 匯入閉包缺三模組 | `99018a3c` | 本機 2 passed |
| C22 | 3 | 26396、26385、26379 | 跨平台假設五件（含一件產品順序錯：沙盒判準晚於平台判準） | `99018a3c` | 本機＋CI |

看過提交訊息與改檔清單，上表沒有以加長逾時、重試、跳過帶過者（推論：只對部分提交看了 diff，其餘依訊息與改檔清單）。

## 3. 今日驗證（本回合真跑）
- 根層歷史失敗測試 43 個 id／23 模組：全部 `OK`（最多 4 行程；含 `test_doc_loc_baseline_freshness_r60` 5 案 295 秒）。
- engine-bridge：`test_research_int_p1` 兩型 3 passed、`test_si_console_ingest` 2 passed。
- `AISDLC_SDD/scripts/tests/test_ci_paths_cover_root_consumers.py` 50 passed；`tools/run_shellcheck.py` rc=0。
- 時序類加負載：見下一行。
- 加負載重現：3 個自起空轉行程下，C06／C18／C19 與 longwait、keepwarm 相關類別重複 10 輪，每輪 `Ran 50 tests` `OK`，0 紅。修前版本未重跑，故這只證明「現在沒紅」，不證明負載條件有鑑別力（`c76e4239` 訊息自述本機單跑修前也 0 命中）。
- 未驗：Linux／macOS 只有 CI 證據；skip 天花板與 M6 落款集合要全套才判得出（本棒不跑全套），只有 CI 證據。

## 4. 首跑與重跑的差異（看板用）
重跑舊 sha 後「多紅」的三類，都不是新缺陷，`runs.jsonl` 記在 `rerun_only_failed_tests`：
1. `TestR74CloudCiStatusIsRecorded`：ONBOARDING 的 `nightly-checked-at` 超過 14 天即紅（`tools/refresh_nightly_anchor.py`），舊 sha 必紅。
2. `TestR67R3NoUnstatedPlatformAssumption{Win32,Linux,Darwin}`：內層任一紅就跟著紅（此處由第 1 類帶出，推論）。
3. 分片彙總 job：某片紅或缺片就報 `分片機制自檢失敗`，是衍生紅。

時間閘預告：main 目前錨 `nightly-checked-at=2026-12-21T14:56:26+00:00`，推算約 **2027-01-05** 起未回填即轉紅（設計如此，不是缺陷）。

## 5. 母體外順帶看到
- macOS dispatch 51091163876（`98510d3a`，第 3 次嘗試）紅：`test_dev_start.TestMacNightlyPlistCapabilityTable.test_degenerate_plist_flags_every_broken_capability`。`41a59a8b` 的 dispatch 51389004042 全綠；修復提交**未追**。

## 6. 三問
- 換機器／換人會回來嗎：C01 會（外部容量）；其餘群的平台假設型修法是把平台／時區當輸入或讓案例真跑，未見靠本機狀態帶過。
- 文件、座標、設定不一致：本棒未改碼，無新增。
- 「之後再看」：第 3 節未驗項與第 5 節修復提交未追。

需主控做的事：無帳本登記、無重釘、無守衛面 diff。C01 交 CI 看板依第 1 節處理。
