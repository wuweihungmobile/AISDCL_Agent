# 逾 30 天 CI 非綠逐筆追 BUG（B 棒，2026-12-23）

母體：`ci_nongreen_now.json` 中早於 2026-11-23 者 **104 筆**（failure 41、cancelled 63），與任務書相符。
逐筆對照：`old-red-root-causes\runs.jsonl`（104 列，腳本驗過無重複、無漏列）。
判定合計：**仍存在 61｜只繞過 2｜已根治 40｜非缺陷 1（人工取消）**。測試已不存在 0、查不出 0。
本棒**沒有改任何程式碼**（無分支、無 worktree、無需重釘）；理由見第 1 節各項。run id 下面只列末 5 碼，完整值在 jsonl。

## 1. 仍存在／只繞過（要派工的放這裡）

### S1 推送互相取消 — 61 筆 — **仍存在**（歸 CI 重設計持有面）
- 成因 log 原文：`Canceling since a higher priority waiting request for windows-compat-ci-smoke-refs/heads/main exists`（61 筆 annotation 全數逐筆斷言過，例 run 42959487680）。
- 現況：`windows-compat-ci.yml` 第 1284／1915／2024 行仍 `cancel-in-progress: true`（其他 workflow 同型）。
- 建立到被取消：61 筆中位數 10.8 分；<10 分 27、10–20 分 20、20–30 分 9、≥30 分 5。相異 sha 35 個（中位數 17.7 分）。
- 取消前的 log 沒有任何測試失敗字樣（掃過 0 筆；unittest 失敗要到步驟結束才印，所以這**不能**證明被取消的提交是好的）。
- 可派工：檔＝`.github/workflows/*.yml`。修法＝main 的 push 群組改排隊不取消（或本機端併推，推送前查有無同分支 in_progress）；保留 PR／預跑分支的取消。驗收＝連推兩次，兩次 run 皆非 cancelled；14 天 cancelled 數前後量測。注意 GitHub 同群組只保留 1 個 pending，排隊制仍會取消中間的 pending，故併推較徹底（此句是依 GitHub 行為的推論，未實測）。

### T1 `rehypePrismLinear` 複雜度測試逾時 — 1 筆（05687938）— **只繞過**（測試面）
- 原文：`Error: Test timed out in 5000ms.`（rehypePrismLinear.test.ts:221）。
- 修復 `9f94e68a`：該 it 逾時 5 s→60 s，比值斷言 `<10` 未動。依「加長逾時＝繞過」判只繞過。
- 今日：負載 80–100% 下 vitest 3 輪皆過，該案 2.6–2.8 s；同型名稱在快取 log 內 10-31 後無再紅。
- 我的看法（推論）：5 s 是 vitest 預設值、不是產品需求，60 s 沒有遮住任何缺陷；建議掌舵者接受。若不接受：檔同上，改成 2,000/8,000 行改 1,000/4,000 行（比值仍 4 倍），驗收＝拿掉線性化修正時比值仍轉紅、單案 <2 s。

### T2 探針自證逾時 — 1 筆（76650712，同 run 另含 F15 型 sandbox 紅）— **只繞過**
- 原文：`subprocess.TimeoutExpired: ... day_long_relay_sim.py --selftest' timed out after 300 seconds`。
- 修復 `2b2b0b3d`：300 s→900 s（`test_context_budget_guard.py:16243`）。
- 今日真跑：滿載（CPU 100%，他包全套同時在跑）`rc=0 sec=322`，**仍超過原本的 300 s**；同時段單次 simulate 量得 wall 21.1 s／cpu 8.8 s。
- 熱點（cProfile，單次 simulate）：`io.open` 8.1 s（4835 次）、`fsync` 4.4 s（2415 次）、`nt.replace` 1.7 s、`mkdir` 1.6 s。selftest 跑 6 次 simulate ≈1.45 萬次 fsync（6×2415，推算）。成因是模擬器每一拍走真的落盤路徑，屬測試載具 I/O，不是產品邏輯錯。
- 可派工：檔＝`tools/probe/pacing_simulator.py`（`Pipeline`，`day_long_relay_sim.py` 共用）。修法＝模擬期間把 quota_availability／quota_stability 的狀態讀寫換成記憶體（或至少 fsync no-op，實測占比只有約 2 成，單靠它不夠）。驗收＝同機滿載 selftest <90 s、5 組控制組仍各自轉紅、之後把 900 s 收回 300 s。本棒未改：只關 fsync 不算根治，換儲存層要決定「模擬器還要不要驗落盤」。

## 2. 已根治 40 筆＋非缺陷 1 筆（共 41 筆）

今日欄：「本機」＝本回合在 Windows 主工作樹真跑；「CI」＝只靠 main `e1e8cc4a` 的雲端綠（agentconsole 51298808195 三 job、windows 51298808096、macos 51305270291、root 51298808142、AutoClaude 51298808016）。

| 群 | 筆 | run（末5） | 成因（log 要點） | 修復 | 今日 |
|---|---|---|---|---|---|
| S2 job 超過 35m0s | 1 | 85501209 | `exceeded the maximum execution time of 35m0s`（單一 job 太大） | `39a122f0` 分片 | CI：smoke 6.9 分、分片最長 21.9／上限 35（macOS 26.1） |
| S3 人工取消 | 1 | 49403508 | `canceled by <帳號擁有者>` | — | 非缺陷 |
| F01 engine-bridge 閉包缺模組 | 1 | 95563408 | `No module named 'quota_pace_floor'` | `6a229fe4`＋結構鎖 `4298daad` | 本機：鎖檔 3 OK、ingest 通過 |
| F02 skip 天花板 | 3 | 13506477、13506421、61349494 | skip 84>83；tool-absence 2>0 | `03217d4e`、`3e126efe`（讓測試真跑，沒調高上限） | CI |
| F03 推送守門跨平台 | 3 | 55917614、55917561、55917553 | p7_push 多案紅（macOS ps 無 etimes、hooksPath 別名） | `4a973ff5` | 本機：4 類 75 OK（749 s，CPU 100%） |
| F04 compose 展開差異 | 1 | 55917670 | `KeyError: 'create_host_path'` | `4a973ff5` | 本機通過 |
| F05 迷你 Bridge 遲到寫入 | 1 | 20053546 | `ResearchWatchSourceApiIT:89`；12-17 復發過一次 | `3a0d285d`（閘＋負向回歸案） | CI 綠僅 1 次；Java 本機未跑 |
| F06 非 Windows 跑安裝器 -WhatIf | 2 | 25196512、25196435 | `Windows Principal ... not supported` | `c454473f` | 本機通過 |
| F07 schema 版本斷言落後 | 1 | 12880863 | `assert (22 == 21)` | `ea978443` | CI（本機缺 PG 略過） |
| F08 Java↔Bridge↔前端契約漂移 | 5 | 09068089、07568225、02666431、89560321、45809674 | BridgeShape／Reasons／fixture 缺檔／checkstyle | `dab5a4f9`、`42b23c28`、`c738d31a` | CI |
| F09 藏 gh 連 git 一起藏 | 1 | 49076392 | `FileNotFoundError: 'git'` | `f76ff860` | 本機通過 |
| F10 pause/stop 競態 | 1 | 75428483 | 第二次 stop 回 409 `CANCELLED` | `8216fa9b`（兩種合法結果都驗） | 本機 3 輪（滿載） |
| F11 Mermaid 畫布晚一拍 | 1 | 71658644 | `expected null not to be null` | `392fd486`、`fdac86f1`（waitFor） | 本機 vitest 3 輪；waitFor 仍用預設 1 s |
| F12 import-linter 未釘版 | 1 | 56824694 | `Module ..._runner_internals does not exist` | `81d7dd00`（守衛改由契約測試） | 本機 8 kept |
| F13 ArchUnit 負控綁字面 | 1 | 63691014 | `BackupArchTest.java:503` | `6dd910f0` | CI |
| F14 sleep mock 誤當按鍵 | 2 | 84357343、73658567 | `按鍵之後不得再睡第二片`；第一次修只修半套，10-20 復發 | `8f41cc0c`＋`cbc5bc79` | 本機 18 passed×3 |
| F15 mac 夾具環境 | 1 | 76650744 | 孤兒排程沒 bootout；TEMP 短檔名 | `2b2b0b3d` | sandbox 本機過；orphan 只有 CI mac |
| F16 git 背景 gc 撞 copytree | 1 | 37579123 | `maintenance.lock` ENOENT | `0f2f070d` | 本機通過 |
| F17 SSE／落盤競態 | 2 | 53332867、50115532 | `'NoneType' ... subscriptable`；`run-reason` 找不到 | `1132a039`、`da375066` | sdd_run 本機 4 輪；Playwright 只有 CI（10-31 後 agentconsole 綠 80 次、同名無再紅） |
| F18 xdist 參數 id 含位址 | 1 | 40003095 | `Different tests were collected` | `45b74056` | 本機通過 |
| F19 目錄連結 POSIX 差異 | 2 | 30659639、30659648 | `DocTooLargeError 4096>32`（產品）；`NotADirectoryError` | `e19814b4`（產品）、`f466a569` | 本機 39 passed＋ebridge 通過 |
| F20 ONBOARDING 快照過期 | 2 | 30659684、60860511 | `presumed stale` | 回填＋pre-push `--check-snapshot` | 本機 rc=0 |
| F21 workflow paths 漏列 | 1 | 60860708 | `quota_burndown.py` 未列入 paths | `9010feae` | 本機 50 passed |
| F22 前端 reason 常數漂移 | 2 | 80885959、74330147 | 契約附錄 B 缺常數 | `9c5f556e` | 本機 vitest 3 輪 |
| F23 殭屍行程判活 | 1 | 90440855 | `assert not True`（pid_alive） | `0bba9b1c`＋`6240fdf4` | 本機 3 輪（滿載） |
| F24 超長 prompt argv 上限 | 1 | 21708871 | `'FAILED' == 'COMPLETED'` | `aa538d77` 改測試；產品端另有 `StepPrompt.MAX_LENGTH=20000`（422） | 本機通過 |
| F25 cp1252 列印崩潰 | 1 | 53121596 | `cpu_budget.py: UnicodeEncodeError` | `2403f9fd` | 本機 cp1252 `--legs 2` rc=0 |

（已根治 40 筆＝S2 1 筆＋F01–F25 共 39 筆；另 S3 非缺陷 1 筆。）

## 3. 給重設計棒的觀察（不在本母體內）
- 同名測試近 30 天仍有復發紅：`NoUnstatedPlatformAssumption*`（12-06～12-08，屬「任一內層測試紅就跟著紅」的總檢型，成因各異）、`test_si_console_ingest`（11-23，閉包又缺三模組，`99018a3c`）。
- 天花板／快照類（F02、F20、F21）本機只量得到自己平台，Linux／macOS 的份只在 CI 才轉紅（推論）。
- F 群失敗多為「首次推送即紅」：跨平台沒先在本機或預跑分支驗（`99018a3c` 訊息自述「推送前未跑 Linux 容器」）。

## 4. 未驗／限制
- Java（F05／F08／F13）、Playwright（F17 半）、mac 專屬（F15 半）、PG 相依（F07）本機未跑，只有 CI 綠。
- 「CI 之後無同名再紅」的搜尋範圍＝清單內 10-31 起五支 workflow 的 53 筆失敗（log 快取全齊）；更早的不在清單。
- 本機時序驗證時 CPU 80–100%（他包全套並行＋我另起 20 個空轉行程於一輪，已自行結束）。
