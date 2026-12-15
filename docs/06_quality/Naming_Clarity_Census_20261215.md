# naming-census 報告（唯讀普查，2026-12-15）

任務：掌舵者第 7 問「每支程式命名都要確實明確（長度適當）、不要語意不詳難以追查的名稱，如：短暫程序」。本報告只普查，**未改任何檔**。
範圍：`tools/**`、`.claude/hooks/**`、`AutoClaude/tools/**`。計數方法：PowerShell `Select-String -SimpleMatch`，逐檔計行數（Bash 工具被鐵律一停用，故未用 grep）。「tests」＝路徑含 `\tests\` 的行數；「other」＝其餘（含 `docs/`、各類腳本）。

## 一、含糊名稱（依影響面由小到大）

| # | 目前名稱 | 類別 | 檔:行（出現處） | 是什麼 | 為何含糊 | 建議新名（≤32） | 影響面（tests / other 行數） |
|---|---|---|---|---|---|---|---|
| 1 | `ap_ci_failures_` | 暫存目錄前綴 | `tools/lib/autopilot/cifail.py:121` | autopilot 把 CI 失敗明細寫進的暫存目錄 | `ap` 未展開，看不出是 autopilot | `autopilot_ci_failures_` (21) | 0 / 1 |
| 2 | `corr_loop_` | 暫存目錄前綴 | `AutoClaude/tools/correction_loop_verify.py:106` | self-correction 閉環驗證載具的暫存工作目錄 | `corr` 縮寫；與檔名不一致 | `autoclaude_correction_loop_` (27) | 0 / 1 |
| 3 | `handoff_done_` / `handoff_exempt_` | 暫存目錄前綴 | `tools/check_handoff_carriers.py:585`、`:607` | 交接包 carrier 普查的兩個臨時目錄（done 狀態／exempt 豁免） | 語意可猜但未點明是普查用 | `handoff_census_done_` / `handoff_census_exempt_` | 0 / 1 each |
| 4 | `rv-switch-replay-` / `rv-switch-calibrate-` | 暫存目錄前綴 | `tools/lib/realverify/cases/sessionctl_switchcensus.py:52`、`:93` | 換 session 成本重放／校準的沙盒目錄 | `rv` 是 realverify 縮寫，全域未展開 | `realverify-switch-replay-`／`realverify-switch-calibrate-` | 0 / 1 each |
| 5 | `autosdd_rvprobe_` | 暫存目錄前綴 | `tools/probe/sandbox_scope_endboundary.py:76` | 沙盒終點邊界探針的目錄 | 同上 `rv` | `autosdd_realverify_probe_` (25) | 0 / 1 |
| 6 | `AutoSDD_RVunacct_` | 排程工作名前綴（測試自證用） | `tools/lib/realverify/cases/sideeffect_selftest.py:87` | 刻意不入帳的排程（自證「未帳殘留」偵測） | `unacct` 縮寫；僅在真排程器可見 | `AutoSDD_RealVerify_unacct_` (26) | 0 / 1 |
| 7 | `AutoSDD_RVout_` | 暫存目錄前綴 | `tools/lib/realverify/fakeclaude.py:27`（+ `:195` docstring） | 家外替身 claude 的輸出目錄（刻意不含沙盒前綴） | `RVout` 是 realverify 縮寫；`out` 不指明用途 | `AutoSDD_RealVerify_out_` (23) | 0 / 6 |
| 8 | `AutoSDD_RVctl_` 與 `AutoSDD_RV_ctl_` | 暫存目錄前綴（**兩種寫法並存**） | `sideeffect_selftest.py:6` docstring；`tools/lib/realverify/cases/sideeffect_lib.py:47` | 父案例與子 runner 交換控制檔的目錄 | 同一概念兩種拼法（`RVctl_` vs `RV_ctl_`），搜尋即漏 | 統一為 `AutoSDD_RealVerify_ctl_` (25) | 0 / 2 + 2（兩式合計） |
| 9 | `AutoSDD_RVleak_` | 排程工作名前綴（自證用） | `tools/lib/realverify/cases/sideeffect_selftest.py:113` | 刻意留殘的排程，供 L1 偵測 | `RVleak` 縮寫 | `AutoSDD_RealVerify_leak_` (24) | 0 / 5 |
| 10 | `oi_ci_` | 暫存目錄前綴 | `tools/lib/openitems/ci_check.py:118` | OIR CI 檢查的暫存目錄 | `oi` 為 OpenItem 縮寫，未在名稱展開 | `openitems_ci_` (13) | 8 / 3 |
| 11 | `replay-r113-<子案例>-`（`heartbeat`/`g2`/`chain`/`noprog`/`quota`/`done`/`refuse`/`postcheck`/`real-run-resume`） | 暫存目錄前綴 | `tools/probe/replay_r113_lastmile_driver.py:210,262,289,322,413,451,473,494,519` | 第 113 輪末里程重放的各子情境目錄 | 子情境代號 `g2`、`hb`、`chain` 無法從名稱看出測什麼；輪號嵌入前綴 | `replay-r113-heartbeat-`、`replay-r113-gate2-`、`replay-r113-chain-`…（逐個展開） | 0 / 11 |
| 12 | `ap-ts` / `ap-full` | 暫存 git 分支（clone 內） | `tools/lib/autopilot/merge.py:289,315,316,323,325,360,389`（`ap-ts` 12 行、`ap-full` 2 行）；`repin.py:3` | 合入前 clone 內的整合分支（全套 tip／同步 tip） | `ap` 未展開；`ts` 不知是 tip、sync 還是 timestamp | `autopilot-full-run`（18）、`autopilot-tip-sync`（18） | ap-ts 1 / 12；ap-full 1 / 2 |
| 13 | `oi_kick.py`、`oi_kick` 模組 | 模組名 | `tools/lib/sessionctl/oi_kick.py` | 人與主控都離開時叫一次 `openitems kick` | 縮寫 `oi`＋`kick` 需讀 docstring | `openitems_kick.py` | 9 / 13 |
| 14 | `se_gate.py`（`se_` 縮寫） | 模組名 | `tools/lib/sessionctl/se_gate.py` | sessionctl 站點的 L1 副作用隔離接線 | `se`＝side effect，名稱不可解 | `side_effect_gate.py` | 約 8 檔引用（逐行 41） |
| 15 | `rv_orphans.py` | 模組名 | `tools/lib/sessionctl/rv_orphans.py` | status 的「realverify 孤兒」一行 | `rv`＝realverify | `realverify_orphans.py` | 17 / 6 |
| 16 | `kw_run.py` / `kw_wake.py` / `kw_ledger.py` | 模組名（keepwarm 家族） | `tools/lib/sessionctl/kw_*.py`（kw_run 8/24；kw_ledger 讀寫量 45 行 13 檔；kw_wake 3 檔） | 保溫（keepwarm）的指令本體／叫醒判準／保溫帳 | `kw` 是 keepwarm 縮寫，未展開；僅 docstring 點明 | `keepwarm_run.py`／`keepwarm_wake.py`／`keepwarm_ledger.py` | kw_run 8 / 24；kw_ledger 合計約 45 行 |
| 17 | `qw_latch/wall/matrix/calc/guard/verdict/plan/prompt/cli/schema` | 模組名（QuotaWall 家族，10 支） | `tools/lib/sessionctl/qw_*.py` | QuotaWall 續航判準各切片 | `qw` 縮寫；10 支同前綴，單看檔名無用途 | `quotawall_<用途>.py`（例 `quotawall_latch.py`） | qw_latch 6 / 18；qw_schema 引用約 29 檔（最大） |
| 18 | `mea*` / `bt*`（selfimproving） | 模組名 | `tools/lib/selfimproving/meacheck.py`、`meastat.py`、`meaplan.py`、`meawrite.py`；`btcases.py`、`btscore.py`、`btwrite.py`、`btrecord.py` | 採納後量測（mea＝measurement）；反事實回測（bt＝backtest） | `mea`、`bt` 不可由名稱解讀 | `measure_check.py`／`measure_stat.py`…；`backtest_cases.py`／`backtest_score.py`… | 每群約 2～4 檔引用 |
| 19 | `prd_px_*.py` 與 `wp_*.py`（realverify cases；`prd_px_lib`＝「RV-PX 家族」） | 模組名（家族代號） | `tools/lib/realverify/cases/prd_px_*.py`（34 檔引用 prd_px_lib，142 行）；`wp_*.py`（wp_lib 3 檔） | 真機驗證案例的家族分組 | `px`、`wp` 是家族代號，需讀 docstring 才知道 | 若改：`prd_proxy_*`／`workprogress_*`（大量引用，單獨立案） | prd_px_lib 0 / 43；wp_lib 0 / 3 |
| 20 | `ac4_*.py`、`c6_staging_validator.py`（AutoClaude/tools） | 模組名（sprint 代號） | `AutoClaude/tools/ac4_nightly_alert_parser.py`、`ac4_nightly_collector.py`、`ac4_progress_check.py`；`c6_staging_validator.py` | AutoClaude 各 sprint 的專屬工具 | `ac4`／`c6` 是 sprint 代號，名稱不含用途 | 依用途改名（如 `nightly_alert_parser.py`、`staging_validator.py`）；ac4 另需評估 | ac4_ 合計 123 行（含 docs）；c6 1 / 10 |
| 21 | `AutoSDD_RV_` 排程工作名前綴（**最大影響面**） | 排程工作名 | `tools/lib/realverify/sched.py:22`（`PREFIX`）、`sched.py:23` LOCK_PATH `AutoSDD_RV_sched.lock`；全 repo 209 行 | realverify 真排程工作的唯一前綴；Task Scheduler 介面可見 | `RV` 在 Windows 工作排程器裡無法辨識是 realverify | `AutoSDD_RealVerify_`（19） | tests 101 / other 108（45 檔） |

## 二、已修復（不需再改）

- `aps-`（OI-20261208-023）：`tools/lib/autopilot/carrier.py:118` 已改為 `autopilot-scratch-<8 hex>`；全 repo 殘留只剩 `docs/06_quality/AutoSDD_Defect_Log.md:180`（DEF-200-676 的歷史敘述，不是執行期名稱）。**結案建議**：OI-20261208-023 的程式面已完成，只需確認 carrier 既有 GC 能回收舊 `aps-` 殘留（若有）。

## 三、可接受、不需改（摘要）

- 排程名：`AutoSDD_Sentinel_<sid>`、`AutoSDD_HandoffSpawn_<sid8>_<時刻>`、`AutoSDD_SessionResume_`、`AutoSDD_EngineResume_<雜湊>_<分鐘>`、`AutoSDD_OldWinClose_`、`AutoSDD_OpenItem_` 與沙盒 `AutoSDD_OpenItemSbx_`、`AutoSDD_SI_Patrol`／`AutoSDD_SI_Push`、`AutoClaude_Nightly`、`AutoClaude_WindowsSmoke`（皆含子系統＋用途）。
- 暫存與 clone：`autopilot-<branch>`（clone 目錄）、`autopilot-ledger-index-`、`autosdd_git_template_`、`autosdd_probe_`、`autosdd_schtasks_`、`autosdd_spawnwatch_`、`autosdd_quota_availability_degraded.stamp`、`autosdd_quota_refresh.stamp`、`autosdd_sentinel_boot_/bootout_/launchd_*.log`、`autosdd_engine_resume_<label>.log`、`autosdd_sentinel_*`。
- 容器／映像：`autosdd-linuxleg-<8 hex>`（容器）、`autosdd-linuxleg:<Dockerfile sha12>`（映像，`linuxleg.py:37`）。
- 落檔：`driver_<id>.log`（OIR driver）、`patrol.log`、`<檔>.done` 標記（runlong／waitfor）、`.sealed`、`.prompts.md`、`suite_tmp_`（`endurance_env.FENCE_PREFIX`，測試圍籬根；全 repo 13 行／10 檔，名稱可辨識）、`suite_lock/root_suite.lock`。
- 探針／沙盒：`day_long_sim_`、`pacing_sim_`、`patrol_sim_`、`decide_replay_`、`two_project_fanout_`、`wakechain_selftest_`、`engine_resume_job_sim_`、`realverify_leases_e2e_`、`openitems_drive_e2e_`（皆有 sim／e2e 用途字）；`autoclaude_act_empty_`（`act`＝nektos act 工具名，可接受）。
- 標準函式庫慣例、`_hook_launcher.py`、`_stdio_utf8.py`、`_cli_flags.py`、`sessionctl/park*`（`park` 為文件定義的術語，ADR 有定義）、`oldwin_sched`（old window＝舊視窗，有 ADR 定義）：可接受。

## 四、檔名層級的其他觀察（未列入含糊表）

- `tools/lib/**/*.py` 與 `tools/*.py` 用 Glob 逐一掃過：無 2 字母以下的孤立檔名；名稱帶 `misc`／`temp_roots`／`platform_utils` 的檔（`prd_px_misc.py`、`sideeffect_misc.py`、`wp_e2e_misc.py`、`sections_misc.py`）語意偏泛，但各有 docstring 劃界，本表不列。
- 未發現 `短暫程序`／`tmp_job`／`helper_run` 一類的排程或行程名字面。

## 五、建議執行順序（給後續 Developer）

1. 先做 #1、#2、#3、#4、#5、#10、#11、#12（影響面 ≤ 16 行，多數只有 0～1 個測試引用）。
2. 再做 #6～#9（realverify 自證用排程與控制目錄，需同步 `control_real*.py`、`sideeffect_*` 的沙盒前綴守衛，注意 `AutoSDD_RVctl_` 與 `AutoSDD_RV_ctl_` 統一時要連同 docstring）。
3. #13～#18 為模組更名（需同步 import、tests、`tools/lib/**` 的 LOC 分級表與落點表 `docs/02_architecture/Root_Layout_and_Module_Placement.md`；屬大改動，建議單獨一輪）。
4. #19、#20 屬家族代號，建議先在 docs 補縮寫表，不急著改檔名。
5. #21 `AutoSDD_RV_` → `AutoSDD_RealVerify_`：影響 101 個測試行與 108 個非測試行；Windows 工作排程器既有 `AutoSDD_RV_*` 殘留需先用 `tools/lib/realverify/leases_undo.py` 的 SAFE_NAME_MARKERS 機制處理（新舊前綴同時識別一段時間），最後統一改，並以 `schedule_backend`／`sched_acl` 的前綴守衛同 commit 收齊。

## 六、需主控處理

- 本報告不涉及帳本寫入、不涉及棘輪；改名落地時，`tools/tests` 行數與 `_TREE_FILE_FLOORS` 可能需要重釘（改名通常不增行，但 #13～#18 改模組名會改 import 行的長度）——交給 Developer 時列入「需重釘檔」清單。
- OI-20261208-023：程式面已修（見二），建議主控依 OIR 規則檢視後結案。
- 本報告未配 DEF 號；若要立案，#21 與 #13～#18 建議各立一筆 OI，#1～#12 可合併為一筆「暫存與試驗目錄前綴統一」。
