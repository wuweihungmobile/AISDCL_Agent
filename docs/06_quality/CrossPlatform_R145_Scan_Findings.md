# CrossPlatform R145 — DEF-200-275 第六輪四方複審 REJECT→D17～D25 修復→修後複審 APPROVE；DEF-200-279／280 結案、DEF-200-283 新立：護欄層淨額記帳

- **輪籤**：R145（2026-09-12，macOS；主控 Fable 5.1 只裁決，Architect／SA／SD／QA 四方複審與 Dev-A～D／A2／D2／Trim 修復包皆 Sonnet 5 並行子 agent，
  主控收尾單人窗口 commit）。
- **體例**：不使用前瞻輪號句型；數字皆主控親跑（`--print-guard-lines`）或各包 `[他包回報]` 標記。
- **上承**：R144（DEF-200-275 第五輪＋DEF-200-281／282 收尾，見 `CrossPlatform_R144_Scan_Findings.md`）。
  本輪非開新一輪 CrossPlatform 掃描輪四件套，僅為 DEF-200-275 第六輪四方複審收斂（掌舵者三問：新視窗被擋／不用真實數據／
  數字與 /context 不符）＋ DEF-200-279／280 結案＋ DEF-200-283 新立附帶的護欄層淨額記帳延伸。

---

## §1 護欄層淨額承認

<!-- guard-total:R145 --> R145 護欄層累積淨額＝ 97488 → 98236（+748＝+48 test_adr_xplat001_c1c2_lock＋18 test_check_hooks_liveness＋79 test_claim_provenance_r86＋48 test_context_budget_guard＋215 test_root_guard_known_model_r145＋141 test_sentinel_tick_e2e_r145＋199 test_wake_chain_halt_r278；分軌＝回歸鎖軌 392〔含本檔記帳 48〕＋功能軌 356〔兩支新判準能力鎖檔〕，回歸鎖軌超上限 309 走 `_REGRESSION_LANE_APPROVED_OVERAGE`、功能軌熄滅款(11)[只升不降] 走 `_REPIN_APPROVED_ROUND_OVERAGE` 第三格〔上限 2→3〕，皆四方記帳複審核准，見 §3）——
逐項見下方 §2；證據見 `docs/06_quality/CrossPlatform_DEF200275_Context_Metering_Evidence.md`〈第六輪〉節；缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-275／DEF-200-279／DEF-200-280／DEF-200-283。此附記為 doc-total 對帳（≥2 站點）
另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R144 寄居體例。round-label-ok

## §2 逐檔清單

| 檔 | 前 | 後 | 淨額 | 歸類 |
|---|---|---|---|---|
| `test_adr_xplat001_c1c2_lock.py` | 7855 | 7903 | +48 | 回歸鎖軌（記帳誠實度：主表 R145 列、到期兌現列 (145, 543)、重新武裝註解、軌表列、兩張名冊列、MAX_ENTRIES 上修註解、前綴鏈列） |
| `test_check_hooks_liveness.py` | 3296 | 3314 | +18 | 回歸鎖軌（D20 sdd_hook_router matcher 含 Agent／Workflow 正面斷言） |
| `test_claim_provenance_r86.py` | 936 | 1015 | +79 | 回歸鎖軌（D24 佐證窗口本回合＋前一回合） |
| `test_context_budget_guard.py` | 11861 | 11909 | +48 | 回歸鎖軌（D21 查表收斂佈線＋D22 原子 latch 儲存） |
| `test_root_guard_known_model_r145.py` | 0 | 215 | +215 | **功能軌**（新檔；D21 根層 known_model 查表收斂三階＋fail-open stderr——全新判準能力，同 R135 D15 判例；Architect 記帳複審指名） |
| `test_sentinel_tick_e2e_r145.py` | 0 | 141 | +141 | **功能軌**（新檔；D23 _sentinel_tick 端到端消費 halt 標記——Dev-C 自陳對修前碼亦綠＝覆蓋補強非結案證據；Architect 記帳複審指名） |
| `test_wake_chain_halt_r278.py` | 492 | 691 | +199 | 回歸鎖軌（D22 prepare 閂鎖鍵補 sid／原子 latch＋D23 halt 顯示、relay 空 session_id 體檢） |

SDD 子專案側（`AISDLC_SDD/AISDLC_SDD_v0.30/`）的 hook／runtime／測試改動（D17～D19／SA-04／D25／ARCH-R6-01 修復／chaos 舊債補修、
新檔 `test_settings_matcher_r145.py`／`test_escalation_provenance_r6.py`）計入該子專案自身的 LOC 政策，不落本檔棘輪射程；逐檔見證據檔
〈第六輪〉§修法逐檔與§複審修復波。

## §3 分軌申報與一次性例外（四方記帳複審核准紀錄）

- 本輪 tools/tests 淨額 +748 分軌申報：**回歸鎖軌 392**（`_REGRESSION_LANE_LOG` R145 列＝結案回歸鎖 `test_wake_chain_halt_r278`
  +199／`test_claim_provenance_r86` +79／`test_context_budget_guard` +48／`test_check_hooks_liveness` +18＋本檔自身記帳 +48）、
  **功能軌 356**（`test_root_guard_known_model_r145.py` 215＋`test_sentinel_tick_e2e_r145.py` 141——Architect 記帳複審指名：前者是
  根層全新查表收斂能力（同 R135 D15「新判準＝功能軌」判例），後者 Dev-C 自陳對修前碼亦綠、屬覆蓋補強非結案證據）。主控初版曾
  「全額 733 歸回歸鎖軌」，被 Architect 以「客觀效果是悄悄熄滅為此而設的 [只升不降] 警報」駁回，改為現行誠實分法。
- 回歸鎖軌 392 > 上限 309：Dev-Trim 已搬 87 行史料進證據檔（不砍 assert／夾具／邏輯下的可搬遷上限，[他包回報]）仍超額 ⇒
  `_REGRESSION_LANE_APPROVED_OVERAGE["R145"] = (392, …)`（此前空表，MAX_ENTRIES=1 未動）。
- 功能軌 356 > 0 ⇒ R143／R144／R145 連續三輪正成長觸發款(11) `[只升不降]`；合法出口＝本輪淨減法（刪／合併等量舊鎖檔，需另開淨減法輪）
  或主表名冊 ⇒ `_REPIN_APPROVED_ROUND_OVERAGE["R145"] = (356, …)`，名冊已滿（R101／R129）故 `MAX_ENTRIES` **2→3 可見上修**
  （`test_the_registry_stays_a_one_time_exception` 先紅逼出；理由欄誠實寫明「本筆熄滅的是 [只升不降]」；理論下限 0，下一次淨減法輪落地
  時應下修並移除失效列）。`net_cap_for_round()`／`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS`／`lane_split_problems()`／
  `_REGRESSION_LANE_ROUND_CAP` 判準邏輯與門檻數字本輪一個字未動（SD 逐 hunk 核實）。
- 到期義務兌現：`_REPIN_NET_CAP_SCHEDULE` 加 `(145, 543)`（cap 544→543），同輪重新武裝 `_REPIN_NET_CAP_DUE_ROUND=147`／
  `_REPIN_NET_CAP_DUE_TARGET=542`；凍結前綴鏈 `_FROZEN_PREFIX_REWRITE_LEDGER` 接一列（846054db5d7e→現值，DEF-200-275）。
- `prose` 分桶 4182→4512（+330）：兩支新檔 docstring 的指針字面使整檔依 `BUCKET_PRIORITY` 落 prose 桶（歸桶副作用；另一出口＝拔掉
  指針改落 guard_self，同為 shrink-only，成長只會換桶）。`_TREE_FILE_FLOORS` `tools/tests` 56→58、LATEST fsm tests 62→64。

### §3.1 四方記帳複審判決（皆 Sonnet 5、唯讀；對初版「全額 733 回歸鎖軌」版本審）

| 方 | overall | 要點 |
|---|---|---|
| SD | **APPROVE**（六項全過） | 逐 hunk 核實六個判準函式零改動；方向鎖（cap 只降、floor 只升、MAX_ENTRIES 未預先放寬、since 未追溯）成立；名冊使用落在款 4 自己宣告的第二出口，形狀與 R101／R129 先例同形；算術 215+141+199+18+79+48+33=733 與 `--print-guard-lines` 對帳 |
| SA | **APPROVE** | 逐檔前／後值 vs `git show HEAD` 逐字相符；`_FROZEN_GUARD_LINES` 求和 98221＝`GLC_LINES`；兩站點標記行逐字元相同；prose 4512 為現量測值；Dev-Trim 87 行史料已核實貼入證據檔（302 行逐字相同）；DEF-200-279 狀態欄已誠實揭露「track_id 接線另案」非過度宣稱；三支帳本鎖 rc=0 |
| QA | **APPROVE** | 獨立重算 +733 逐檔相符；反向注入自證：刪名冊 R145 格 ⇒ `[回歸鎖軌超上限] …+733 超過上限 309` 真紅；刪 `(145, 543)` 列 ⇒ `[到期未下修] …仍是 544、高於到期目標 542` 真紅——守衛仍有牙 |
| Architect | **REJECT（部分：(b) 申報寬度）** | (a)(c)(d) APPROVE；(b) 356 行（root_guard_known_model 215＋sentinel_tick_e2e 141）依框架定義與 R135 判例應歸功能軌，「全額回歸鎖軌」的客觀效果是熄滅 [只升不降] 警報；替代方案＝回歸鎖軌 377（＋記帳）、功能軌 356 走主表名冊同型一次性例外並誠實寫明理由 |

**收尾窗口處置**：採 Architect 替代方案（見上 §3 現行分法：392／356、兩張名冊、MAX_ENTRIES 2→3）；修正後請 Architect 快速複核 diff
（判決見下 §3.2）。

### §3.2 Architect 修正後複核

> Architect 複核（修正版）：**APPROVE**。392／356 分法誠實（§3.1 原 REJECT 理由已被此分法解決：移出的正是抽查標記的兩支檔；392＝377＋本檔自身因第二張名冊列與 `MAX_ENTRIES` 註解多長的 15 行，同 R131～R135「本檔自身漂移全額歸本軌」慣例）；主表名冊第三格與 `MAX_ENTRIES` 2→3 對照 R101／R129 先例合規（指名輪號＋精確淨額＋≥20 字理由、理由誠實寫明熄滅款(11)、上修為可見一次性動作且承諾下限 0）；SD 所稱「六個判準函式零改動」核實屬實；實測 `Ran 192 tests OK`／`GLC_LINES=98236`／淨額 +0（重跑一度受同機背景 `run_root_unittests.py` 行程的 `_zzz_*` 暫存鎖檔干擾——同型於「並行 agent 透過測試副作用互蓋」教訓，該行程結束後重跑乾淨）。可 commit。[他包回報]

## §4 本輪摘要

詳見 `CrossPlatform_DEF200275_Context_Metering_Evidence.md`〈第六輪〉：觸發（掌舵者三問原話）、四方判決表（4/4 REJECT）、裁決 D17～D26、
修法逐檔（Dev-A／B／C／D）、修後複審（Architect／SA／QA REJECT、SD APPROVE；阻斷 ARCH-R6-01／SA-F2／QA-R6-01）、複審修復波
（Dev-A2／Dev-D2）、迷你複審（Architect／SA 皆 APPROVE）、實測、把握程度、未做事項（含掌舵者「這個我要如何解決」四項）。

## §5 未做事項（另案）

- D26 Models API 種子值刷新需 `ANTHROPIC_API_KEY`（SOP 見證據檔〈未做事項〉第 1 項）。
- Windows 真機驗證（push 後看 `windows-compat-ci`；exec form 載具／schtasks／O_EXCL 於 NTFS／`psutil` 分支）。
- DEF-200-279 的「刻意並行多 track」情境（`FSMRuntime.bootstrap(track_id=…)` 接線既有 `load_track_state`）需 mini-ADR 定範圍。
- `record_escalation()` 直寫 `current` 使 decision_trace `from` 欄對 6 個站點成為 ESCALATION 自迴圈（Architect 迷你複審 P3，既有行為擴大，
  現有兩個消費者只看 `to`）。
- `state_loader.save_state()` 併發 `.bak` 輪替 FileNotFoundError 被既有 try/except 吞（SD-RR-01，P2 非阻斷）。
- `endurance_env.trace_dir()` 唯讀路徑仍會 mkdir 的同型風險（Dev-C 只在 planner 內繞開）。
- LOC 餘裕：`quota_gate.py` 499/500、`session_resume_planner.py` 750/750、`context_budget_guard.py` 1089/1089。

## 第七輪附記（R146；DEF-200-275 第七輪收尾單人窗口 Dev-C7）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為 DEF-200-275 第七輪（package A／B 修復＋Dev-Trim7 散文搬遷）
  造成的護欄層逐檔漂移收斂記帳，寄居本檔（同 R141～R145「單一缺陷收尾附帶記帳」寄居體例，不另開新檔）。

<!-- guard-total:R146 --> R146 護欄層累積淨額＝ 98236 → 98195（-41＝-25 前段＋（本輪續）-16 DEF-200-287／288 收尾；-25 分解＝-40 主表 15 檔逐檔漂移＋15 本檔自身（test_adr_xplat001_c1c2_lock.py）自含式漂移；[淨減法輪]，不受款(9)`[未附刪除清單]` 約束）——
成因：package A（D27 根層 context_budget_guard.py 補查表收斂⑥階＋`tools/lib/sdd_latest.py` per-session 快取）／
package B（D28 SDD telemetry writeback 守衛，v0.30 三支 hook＋fsm_runtime.py＋新檔
`test_rule_telemetry_requires_hook_r7.py`〔屬 AISDLC_SDD 子專案自身 LOC 政策，不落本檔棘輪射程〕）對
`test_context_window_parity.py`／`test_context_budget_guard.py`／`test_root_guard_known_model_r145.py` 的合法新增，
加上 Dev-Trim7 十二支既有測試檔 docstring／模組頂端敘事搬遷抵銷（原文逐字保全於
`CrossPlatform_DEF200275_Context_Metering_Evidence.md`〈第七輪 史料搬遷（Dev-Trim7）〉節）。
逐項見下表；證據見 `docs/06_quality/CrossPlatform_DEF200275_Context_Metering_Evidence.md`〈第七輪〉節；
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-275／DEF-200-284／DEF-200-285／DEF-200-286。
此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R145 寄居體例。round-label-ok

| 檔 | 前 | 後 | 淨額 |
|---|---|---|---|
| `test_block_destructive_git_r83.py` | 2288 | 2285 | -3 |
| `test_context_budget_guard.py` | 11909 | 11950 | +41 |
| `test_context_window_parity.py` | 145 | 229 | +84 |
| `test_dev_start_ps1_lastexitcode.py` | 548 | 521 | -27 |
| `test_doc_env_prefix_platform_parity_r60.py` | 340 | 331 | -9 |
| `test_doc_loc_baseline_freshness_r60.py` | 7155 | 7145 | -10 |
| `test_gha_action_versions.py` | 703 | 681 | -22 |
| `test_no_invalid_escape_sequences.py` | 339 | 315 | -24 |
| `test_ntfs_trailing_space_device_name.py` | 760 | 759 | -1 |
| `test_platform_utils_dedup.py` | 1112 | 1078 | -34 |
| `test_root_guard_known_model_r145.py` | 215 | 227 | +12 |
| `test_sanitize_component_frozen_sdd_versions_lock.py` | 340 | 317 | -23 |
| `test_skip_discoverability_r83.py` | 744 | 742 | -2 |
| `test_smoke_ci_sync.py` | 1399 | 1397 | -2 |
| `test_windowsapps_guard_bash_parity.py` | 973 | 953 | -20 |
| `test_adr_xplat001_c1c2_lock.py`（本檔自身，自含式） | 7903 | 7918 | +15 |

主表 15 檔合計 -40；加上本檔自身自含式漂移 +15（`_GUARD_LINES_REPIN_LOG` 新增本輪兩列＋`_REPIN_LOG_FROZEN_PREFIX_LEN`
172→174＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列，反覆覆核收斂至此），本輪總淨額 -25。淨額為負，`repin_log_problems()`
款(9) `[未附刪除清單]` 僅在淨額為正時判定，本輪不觸發；`repin_growth_problems()` 款(11) `[只升不降]` 的連續正成長計數
因本輪淨額 ≤0 而歸零（R143～R145 三輪連續正成長已結束）。

### 第七輪附記續（R146 續；Dev-D8 收尾單人窗口，2026-09-12）

**體例**：延續上段同一輪（R146）記帳，非開新一輪。承接上表終點 98211，收尾 DEF-200-287（windows-compat-ci
#220／#221 Windows 稽核帳本檔案鎖競態，三棒修復 D31／D31b／D31c；三輪複審 W／C REJECT→C APPROVE／W REJECT
（W-4 P0）→W／C 皆 APPROVE，C-1 P3 登記不修）與 DEF-200-288（status line harness 進料，D32／D32b 兩棒；
兩鏡首輪 REJECT→S8b 全修→final:architect／qa 兩鏡最終複審皆 APPROVE，各登記 P2 不修）造成的逐檔漂移收斂，
詳見證據檔〈第七輪追加 A／B〉節。

| 檔 | 前 | 後 | 淨額 |
|---|---|---|---|
| `test_archive_defect_log.py` | 3839 | 3767 | -72 |
| `test_bash32_compat.py` | 1020 | 985 | -35 |
| `test_bash_probe_spec_contract.py` | 867 | 859 | -8 |
| `test_check_hooks_liveness.py` | 3314 | 3397 | +83 |
| `test_check_script_parity.py` | 2098 | 2051 | -47 |
| `test_check_wrapper_thinness.py` | 1234 | 1185 | -49 |
| `test_context_budget_guard.py` | 11950 | 12160 | +210 |
| `test_context_window_parity.py` | 229 | 281 | +52 |
| `test_find_git_bash_parity.py` | 1326 | 1306 | -20 |
| `test_install_windows_nightly.py` | 1385 | 1347 | -38 |
| `test_negative_existence_claims_r82.py` | 380 | 370 | -10 |
| `test_platform_neutral_paths.py` | 5762 | 5781 | +19 |
| `test_pre_commit_dispatcher_sigpipe.py` | 964 | 936 | -28 |
| `test_ps_engine_ssot.py` | 960 | 905 | -55 |
| `test_run_root_unittests.py` | 3716 | 3648 | -68 |
| `test_subprocess_encoding_hygiene.py` | 1609 | 1582 | -27 |
| `test_windows_forbidden_filename_parity.py` | 1025 | 1003 | -22 |
| `test_windowsapps_guard_cross_consistency.py` | 2183 | 2051 | -132 |
| `test_workflow_permission_concurrency_lock.py` | 1417 | 1406 | -11 |
| `test_statusline_context_feed.py`（新檔，D32／D32b 功能軌鎖檔） | 0 | 204 | +204 |
| `test_adr_xplat001_c1c2_lock.py`（本檔自身，自含式） | 7918 | 7956 | +38 |

上列 19 支既有檔（Dev-Trim8 十五支散文搬遷抵銷＋D31／D32 系列回歸鎖擴充）合計 -258；加上新檔
`test_statusline_context_feed.py` +204（功能軌，D32 status line harness 進料鎖檔）；加上本檔自身自含式
漂移 +38（本節新增 `_GUARD_LINES_REPIN_LOG` 本輪續多列＋`_FROZEN_GUARD_LINES` 兩次更新＋
`_REPIN_LOG_FROZEN_PREFIX_LEN` 174→181＋`_REPIN_LOG_HISTORY_SHA256` 重釘＋`_FROZEN_PREFIX_REWRITE_LEDGER`
接鏈列，反覆覆核收斂至此）。三者合計 -258+204+38 = -16，本輪續總淨額 -16（98211 → 98195）。分軌：
功能軌＝`test_statusline_context_feed.py`＋`test_context_budget_guard.py` 的 `HarnessFeedStageTest`＋
`test_context_window_parity.py` 的 `HarnessStageParityTest`；回歸鎖軌＝`test_check_hooks_liveness.py` 的
`TestConversationLedgerChildTimeoutParity`（DEF-200-287 W-3）；不使用任何例外配額（`_REGRESSION_LANE_APPROVED_OVERAGE`／
`_REPIN_APPROVED_ROUND_OVERAGE` 皆未動）。累計本輪（R146 前段＋續）總淨額 98236 → 98195（-41）。

## 第九輪附記（R147；DEF-200-274 第九輪收尾單人窗口）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為 DEF-200-274 第九輪（預設自動多核心＋LPT＋
  自動細分＋不均偵測 v2＋SIGTERM 清理＋P1 zshrc 假紅根治＋AutoClaude／AISDLC_SDD 接 pytest-xdist）造成的
  護欄層逐檔漂移收斂記帳，寄居本檔（同 R141～R146「單一缺陷收尾附帶記帳」寄居體例，不另開新檔）。

<!-- guard-total:R147 --> R147 護欄層累積淨額＝ 98195 → 98943（+748）——內容成長 +638（`test_run_root_unittests.py`
3648→4258 ＋610：`ShouldRunParallelDecisionTest`／`RunWithFloorNeverParallelizesSyntheticTreeTest`／
`_zero_dep_child_env()`＋`ZeroDepProbeForcesSequentialChildEnvTest`＝P1/P0 zshrc 假紅根治回歸鎖 119 行；
`ParallelTimingCacheLoadHintsTest`（快取壞檔容錯＋bool 誤判計時回歸）／`ParallelShardSigtermCleanupTest`／
`ParallelShardSigtermIgnoredOffMainThreadTest`＝既有缺陷修復回歸鎖 151 行；LPT 排序／保存／過期回報／
大批持久化＋自動細分＋不均偵測 v2＋worker 數印出＋既有 cap 8→9 調整＝功能軌 340 行；同輪追加：主控 CI
複驗修正 4258→4268 ＋10（Windows 上 SIGTERM 測試改為不自殺的平台分支＋CI 多印 `::warning::` 的計數
修正，功能軌）；`test_pre_push_dispatcher.py` 686→704 ＋18：compileall 遷移語法偵測回歸鎖，功能軌）＋
本檔（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移收斂 +110（`_GUARD_LINES_REPIN_LOG` 本輪多列＋
`_FROZEN_GUARD_LINES` 反覆更新＋`_REGRESSION_LANE_LOG` 新列＋`_REPIN_NET_CAP_SCHEDULE` 到期兌現
（cap 543→542）與重新武裝＋`_PHASE2_REVIEW_LOG` 新列＋U9 具名展延 147→152＋
`_REPIN_LOG_FROZEN_PREFIX_LEN` 181→204＋`_REPIN_LOG_HISTORY_SHA256`／`_FROZEN_PREFIX_REWRITE_LEDGER`
重釘＋E501 存量債棘輪折行，反覆覆核收斂至此）。分軌：回歸鎖軌 270（119+151，全額歸本軌，未使用任何一次
性例外名冊）＋功能軌餘額 478（＝內容成長 368〔340+18+10〕＋本檔自身記帳漂移 110，本輪刻意不把自身記帳
漂移歸入回歸鎖軌以保留回歸鎖軌 cap 309 的餘裕），皆未超各自上限（回歸鎖軌 cap 309／功能軌 cap 542）。
詳細背景複審發現、設計裁決與逐項驗證數字見
`docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第九輪〉節；缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-274。

## 第十輪附記（R148；DEF-200-274 第十輪收尾單人窗口）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為 DEF-200-274 第十輪（四方獨立審查第九輪
  產出＋5 包並行修復＋收尾單人窗口收斂）造成的護欄層逐檔漂移收斂記帳，寄居本檔（同 R129～R147
  「單一缺陷收尾附帶記帳」寄居體例，不另開新檔）。

<!-- guard-total:R148 --> R148 護欄層累積淨額＝ 98943 → 99419（+476）——內容成長 +407，逐檔：
`test_run_root_unittests.py` 4268→4443（+175：D2 兩支平行回歸鎖 `RunParallelStalenessAdvisoryCiSymmetryTest`／
`ParallelMergeResultSkipCensusParityTest`，驗 staleness advisory 與既有 dispatch_imbalance 的 CI
`::warning::` 對稱、以及 `merge_results()` 重建的 skip 語意與序列真跑一致）；
`test_doc_loc_baseline_freshness_r60.py` 7145→7206（+61：D1 把 139.9s 單一測試方法拆成 Darwin／Linux／
Win32 三個具名平台子類別＋一支類別集合一致性回歸鎖，讓 `dispatch_granularity` 的類別級白名單能各自
分開派工）；`test_wake_chain_halt_r278.py` 691→727（+36：包 C 三支近界回歸鎖，驗
`HALT_MARKER_ACTIVITY_SKEW_SECONDS=10` 容忍窗的邊界內／邊界外／恰等三案）；新檔
`test_ci_gate_xdist_allowlist.py`（0→121：修 2 鎖住 `ci-gate.sh` 的 `XDIST_ARGS` 判準必須是允許清單
`VER == LATEST`、姊妹段落 `scripts/tests/` 呼叫恆帶 xdist，原生於 `AISDLC_SDD/scripts/tests/`、因該樹是
ONBOARDING 指紋樹而遷入本樹，同 D32 status line 先例）。四者皆回歸鎖軌，全額計入，非淨減法輪，
已補 `_REGRESSION_LANE_LOG` R148 列 393（分軌申報，見 `lane_split_problems()`）；淨額 393 超過
軌上限 309，四方獨立審查核准一次性例外（`_REGRESSION_LANE_APPROVED_OVERAGE` 新增 R148 列，
`_REGRESSION_LANE_APPROVED_OVERAGE_MAX_ENTRIES` 1→2，同 R145 判例：一次性收斂優於放寬上限
本體或虛報分類）。另 +11 全套第三次驗證跑時四方複審再發現：`test_doc_loc_baseline_freshness_r60.py`
的 `python_symbol_index()`／`collect_symbol_claims()` 對 `glob()` 快照後才 `read_text()`，D1 拆分後
平台模擬類別數增加、與 `LoadBalancingRegressionTest` 平行寫刪合成檔的既有競態暴露機率上升，補
`try/except FileNotFoundError` 兩處硬化（全額歸功能軌，非回歸鎖，`test_doc_loc_baseline_freshness_r60.py`
7206→7217）。另 +3 全套第四次驗證跑時四方複審再發現：`TestR81GhostPathClaims._FLIP_PROBE` 是固定
檔名，D1 拆分後多個平行 worker 行程各自跑一次 sibling suite 時互撞對方的建檔／刪檔；改帶
`os.getpid()` 隔離（同 `LoadBalancingRegressionTest` 既有慣例，全額歸功能軌，
`test_doc_loc_baseline_freshness_r60.py` 7217→7220）。
另 +69 本檔（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移收斂（主表新增列＋本軌新增列＋
`_FROZEN_PREFIX_REWRITE_LEDGER` 追加列＋`_REGRESSION_LANE_LOG` 追加列＋
`_REGRESSION_LANE_APPROVED_OVERAGE` 追加列＋逐列補 CrossPlatform 逐檔清單指標所造成的行數漂移，
`--print-guard-lines` 反覆覆核收斂到本行本身也計入為止，同既有體例；凍結前綴
`_REPIN_LOG_FROZEN_PREFIX_LEN` 204→213、`_REPIN_LOG_HISTORY_SHA256`／`_FROZEN_PREFIX_REWRITE_LEDGER`
同步重釘）——DEF-200-274 第十輪：
掌舵者要求四方獨立審查（Architect／SA／SD／QA，各自不共享上下文分別跑）覆核第九輪 24 條發現，19 條
成立、5 條駁回、1 條未驗；其中 SA-04（`halt_verdict()` 判「標記過期」用零容忍嚴格比較，hook 落盤 `at`
與逐字稿真實 mtime 之間天生的毫秒級時序雜訊會被誤判成「已續跑」，commit c4a7e00 當輪只把測試治具的
mtime 撥早規避現象、生產碼本身未動）、SD-06（種子過期 advisory 與既有 `dispatch_imbalance` 的
`::warning::` 待遇不對稱）、SD-02／SA-01（139.9s 單一測試方法過長、無法被 `dispatch_granularity` 類別級
白名單再細分）三項判定為需修復的真缺陷；5 包並行修復：包 A（CI workflow perf-baseline／pg-e2e／
nightly-full 的 xdist 開關调整）、包 B（`ci-gate.sh` xdist 判準排除清單改允許清單，因 `_atomic_write_text`
競態修法僅存在於 LATEST、中間歷史版依規則不可原地補）、包 C（`HALT_MARKER_ACTIVITY_SKEW_SECONDS=10`
生產面根治＋三支近界回歸鎖）、D1（139.9s 測試拆三平台具名子類別）、D2（staleness advisory CI
`::warning::` 對稱化＋`merge_results()` skip 語意平行回歸鎖）→ 四方複審 3 APPROVE／1 REJECT（一次性例外
未逐字附刪除清單，退回補正）→ 收尾單人窗口修復收斂、SD／QA 二審 APPROVE。誠實劃界：Windows／macOS
物理機親驗待補；本輪修復的自動細分候選層在真實全套從未被觸發過（本機 9／CI 3／2 worker 皆不達公平
份額門檻）；跨 leg CPU 預算協調層缺口（DEF-200-289）與 root-infra-ci nightly-full 新鮮度守衛只判天數、
不判〔OI-20261120-018〕待驗變更是否已被涵蓋（DEF-200-290）留為未結項。詳細背景複審發現、設計裁決與逐項驗證數字見
`docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第十輪〉節；缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-274／DEF-200-289／DEF-200-290。

## 第十一輪附記（R149；DEF-200-293/294/295 root-infra 收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為 DEF-200-293／294／295 三筆
  root-infra leg 缺陷收尾造成的護欄層逐檔漂移記帳，寄居本檔（同 R129～R148「單一缺陷收尾
  附帶記帳」寄居體例，不另開新檔）。

<!-- guard-total:R149 --> R149 護欄層累積淨額＝ 99419 → 99726（+307）——內容成長 +277：
`test_pre_push_dispatcher.py` 704→981（DEF-200-293 census 通道改餵檔案路徑非 stdin／
DEF-200-294 AutoClaude 子 hook 直譯器候選鏈根層優先＋健康探針／DEF-200-295 `--dist
loadgroup` 判準改問 SSOT 三筆缺陷的回歸鎖與 fake-repo stub：`_autoclaude_leg_stub`／
`_census_stub` 兩支專屬 stub＋`TestAutoClaudeSubHookInterpreterChain`（4 測試）／
`TestAutoClaudeSubHookPytestDistDecision`（4 測試）兩個純文字判準測試類別＋兩支 fake-repo
整合測試，含 E501 存量債棘輪折行 +29）；另 +30 本檔（`test_adr_xplat001_c1c2_lock.py`）
自身逐檔漂移收斂（主表新增列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 追加列所造成的行數漂移，
`--print-guard-lines` 反覆覆核收斂到本行本身也計入為止，同既有體例；凍結前綴
`_REPIN_LOG_FROZEN_PREFIX_LEN` 維持 217（本輪新增列全部涵蓋在內）、
`_REPIN_LOG_HISTORY_SHA256`／`_FROZEN_PREFIX_REWRITE_LEDGER` 同步重釘）。全額歸回歸鎖軌
（`_REGRESSION_LANE_LOG` R149 列 307，未超軌上限 309，未使用任何一次性例外名冊）；
款(12) 到期義務同輪兌現（`_REPIN_NET_CAP_SCHEDULE` 追加 `(149, 541)`，
重新武裝 `_REPIN_NET_CAP_DUE_ROUND=151`／`_REPIN_NET_CAP_DUE_TARGET=540`）。逐項見
`tools/tests/test_pre_push_dispatcher.py`；缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md`
DEF-200-293／DEF-200-294／DEF-200-295。此附記為 doc-total 對帳（≥2 站點）另一站點寄居
`AutoSDD_improving_112.md`，同 R129～R148 寄居體例。round-label-ok

## 第十二輪附記（R150；DEF-200-297／298／299／300 單一 .venv 收斂＋perf 跨環境 provenance 收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為四筆缺陷收尾造成的護欄層逐檔漂移
  記帳，寄居本檔（同 R129～R149「單一缺陷收尾附帶記帳」寄居體例，不另開新檔）。

<!-- guard-total:R150 --> R150 護欄層累積淨額＝ 99726 → 99845（+119）——內容成長 +99：
`test_pre_push_dispatcher.py` 981→1016（+35，DEF-200-297：兩支子 hook 候選鏈**零**子專案 venv
候選的文字鎖＋根 dispatcher ruff 候選不含 `AutoClaude/.venv` 鎖＋修復前 fallback 片段反向自證）／
`test_dev_start.py` 6529→6576（+47，DEF-200-297：`TestStrayVenvScan` 4 測試——`pyvenv.cfg` 標記偵測、
根 `.venv`／`.venv-cache-*` 排除、平台對應刪除指令、`%TEMP%` cleanvenv 殘留）／
`test_context_budget_guard.py` 12160→12177（+17，DEF-200-299：`claim_once` 以 `os.utime` 構造 age<0
的確定性測試）；另 +20 本檔（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移收斂（主表新增列＋
`_REGRESSION_LANE_LOG`／`_FROZEN_PREFIX_REWRITE_LEDGER` 追加列，凍結前綴
`_REPIN_LOG_FROZEN_PREFIX_LEN` 217→219、`_REPIN_LOG_HISTORY_SHA256` 同步重釘）。全額歸回歸鎖軌
（`_REGRESSION_LANE_LOG` R150 列 119，未超軌上限 309，未使用任何一次性例外名冊）。DEF-200-298
（perf 基線跨環境比對降 advisory）／DEF-200-300（toml 寫出 CRLF）的修復全在 AutoClaude 側
（`tools/perf_regression_check.py`／`tools/perf_baseline_lock.py`／`autoclaude/utils/perf_baseline.py`／
`.perf_baseline.toml`／ADR-SD08-003 v1.2），不計護欄層。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md`
DEF-200-297／DEF-200-298／DEF-200-299／DEF-200-300。此附記為 doc-total 對帳（≥2 站點）另一站點寄居
`AutoSDD_improving_112.md`，同 R129～R149 寄居體例。round-label-ok

## 第十三輪附記（R151；DEF-200-301～306 單一 .venv 徹底收斂＋nightly 12 連紅死結解除收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為六筆缺陷收尾造成的護欄層逐檔漂移
  記帳，寄居本檔（同 R129～R150 寄居體例，不另開新檔）。本輪為**淨減法輪**（款(11) 連兩輪上升後
  的第三輪必須 ≤0，本輪兌現），並同輪兌現 cap 到期義務 541→540、重新武裝下一段 153／539。

<!-- guard-total:R151 --> R151 護欄層累積淨額＝ 99845 → 99812（-33）——內容成長：兩支新鎖檔
`test_single_venv_identity.py`（DEF-200-301 hook 載具單一 .venv 身分鎖）／`test_clean_venv_carrier.py`
（DEF-200-306 乾淨 venv 載具）、`test_nightly_interpreter_determinism.py` 278→309（DEF-200-302：刪 PATH 剝除
A／D 兩類、增釘死根層 .venv 的 E 類與大括號感知 fail-loud 判準）、`test_skip_ceiling_ratchet_direction.py`
706→724（DEF-200-303 re-key 後方向鎖改走 `legacy_profile()`）；抵銷＝Dev-Trim 兩棒對 tools/tests 鎖檔的
史料散文搬遷（`test_doc_loc_baseline_freshness_r60.py` −97／`test_ntfs_trailing_space_device_name.py` −61／
`test_platform_neutral_paths.py` −60／`test_check_hooks_liveness.py` −59／`test_archive_defect_log.py` −43／
`test_dev_start.py` −38／`test_check_defect_log_crossref.py` −27／`test_check_script_parity.py` −26／
`test_pre_push_dispatcher.py` −21／`test_context_budget_guard.py` −20／`test_wake_chain_halt_r278.py` −11／
`test_smoke_ci_sync.py` −9），逐字保全於 `CrossPlatform_R151_Guard_Prose_Migration.md`；本檔
（`test_adr_xplat001_c1c2_lock.py`）自身重釘漂移（主表兩新檔登記＋R151 列＋cap 排程列與接鏈列、
凍結前綴 `_REPIN_LOG_FROZEN_PREFIX_LEN` 219→220）含於同一列，未使用任何一次性例外名冊。分桶棘輪同輪
重釘：`prose` 桶與 `guard_self` 桶皆只降（值以 `guard_layer_bucket_census.py --grain chunk` 現查為準）。
DEF-200-304／305 的修復全在 AutoClaude 側，不計護欄層。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md`
DEF-200-301～DEF-200-306。此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，
同 R129～R150 寄居體例。round-label-ok

## 第十四輪附記（R152；DEF-200-307～310 單一 .venv 四方審查殘餘收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為四筆缺陷收尾造成的護欄層逐檔漂移
  記帳，寄居本檔（同 R129～R151 寄居體例，不另開新檔）。本輪**非淨減法輪**（R151 淨減法輪已把
  款(11) 連續上升 streak 歸零，本輪可為正）；cap 到期輪 R153 尚未到，本輪維持 540 不動。

<!-- guard-total:R152 --> R152 護欄層累積淨額＝ 99812 → 100211（+399）——內容成長 +249：
`test_nightly_interpreter_determinism.py` 312→384（+72，DEF-200-307：mac nightly／smoke 釘死
根層 .venv 的 F 項斷言）／`test_dev_start.py` 6540→6649（+109，DEF-200-308：雜散 venv 全樹
遞迴掃描＋`step_venv` 擋下）／`test_clean_venv_carrier.py` 199→262（+63，DEF-200-309：clean_venv_
carrier 建立失敗必清理）三筆缺陷的回歸鎖，全額歸回歸鎖軌；`test_windowsapps_guard_cross_
consistency.py` 2051→2052（+1，DEF-200-310：過期字面訂正折行）性質非回歸鎖，全額歸功能軌、
不計入回歸鎖軌淨額；`test_find_git_bash_parity.py` 1306→1310（+4，DEF-200-312：釘死根層 .venv 後
首晚 nightly 真跑抓到 schtasks 最高權限下 `_real_shim` symlink venv launcher ⇒ rc=106，改 Windows 一律
shebang 包裝）同輪追加、歸回歸鎖軌。另 +37 本檔（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移收斂（主表新增
列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列＋`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 到期義務
具名展延 152→157〔鐵律七：真拆屬獨立重構持有面，非本輪並行包能做完，展延理由逐字寫在檔內〕
＋同輪追加列所造成的行數漂移，`--print-guard-lines` 反覆覆核收斂到本行本身也計入為止，同
既有體例；凍結前綴 `_REPIN_LOG_FROZEN_PREFIX_LEN` 220→224、`_REPIN_LOG_HISTORY_SHA256`／
`_FROZEN_PREFIX_REWRITE_LEDGER` 同步重釘），全額歸回歸鎖軌。回歸鎖軌淨額合計 285
（`_REGRESSION_LANE_LOG` R152 列，244＋4＋37 自身漂移，未超軌上限 309，未使用任何一次性例外
名冊；DEF-200-310 的 +1 明文排除於本軌淨額之外）。分桶棘輪同輪重釘：`prose` 桶與 `guard_self`
桶皆與上輪相同、未變動（值以 `guard_layer_bucket_census.py --grain chunk` 現查為準）。缺陷
帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-307～DEF-200-310。此附記為 doc-total
對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R151 寄居體例。

**R152 沿用追加**（+113，累計兩批）：第一批 +71——DEF-200-314（mac launchd nightly
三症狀修復）新增 `test_nightly_interpreter_determinism.py` G 項兩支斷言（+58，先紅
後綠實證：mac 對稱 `--unattended` 呼叫、Homebrew bin 存在性探測）＋本檔（`test_adr_
xplat001_c1c2_lock.py`）自身逐檔漂移收斂（+13）。第二批 +42——四方複審四項非阻斷
修正：Homebrew append-only 位置鎖三支斷言＋run_stage 3 整行 unattended 鎖＋
docstring「四件事」訂正為「五件事」（`test_nightly_interpreter_determinism.py`
+29，先紅後綠實證：對 HEAD 舊版與修前的往前插版各驗一次紅）＋本檔自身逐檔漂移收斂
（+13，凍結前綴 `_REPIN_LOG_FROZEN_PREFIX_LEN` 226→228、`_REPIN_LOG_HISTORY_SHA256`／
`_FROZEN_PREFIX_REWRITE_LEDGER` 同步重釘）。兩批皆全額歸功能軌（`[全額功能軌]` 標記，
非回歸鎖）。
逐項見 `CrossPlatform_R152_DEF200314_MacNightly_Evidence.md`；缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-314～DEF-200-316。round-label-ok

## 第十五輪附記（R153；DEF-200-289／290／292／317／318 多 CPU 四方審查收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為五筆缺陷收尾造成的護欄層逐檔漂移
  記帳，寄居本檔（同 R129～R152 寄居體例，不另開新檔）。本輪**非淨減法輪**；R152／R153 已連續
  兩輪上升（`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2` 名額用罄）⇒ **R154 必須是淨減法輪**（淨額
  ≤0），否則款(11) 當場紅。cap 到期義務同輪兌現：`_REPIN_NET_CAP_SCHEDULE` 追加 `(153, 539)`、
  重新武裝 `_REPIN_NET_CAP_DUE_ROUND=155`／`_REPIN_NET_CAP_DUE_TARGET=538`。

<!-- guard-total:R153 --> R153 護欄層累積淨額＝ 100211 → 100695（+484）——內容成長 +445：
`test_cpu_budget.py` 新檔 158（DEF-200-289 跨 leg CPU 預算 SSOT 的公式／cap／floor／per_leg／CLI
契約鎖；DEF-200-317 AutoClaude `pyproject.toml` addopts `-n auto --dist worksteal` 讀 toml 斷言寄居
其中）——新判準能力鎖檔，**全額歸功能軌**（GAP-E 鎖保守不計入回歸鎖軌）；`test_ci_gate_xdist_
allowlist.py` 121→213（+92：`CiGatePs1FallbackXdistTest` 鎖住 DEF-200-318「fallback 只跑凍結基線
故**不加** xdist」判讀＋`CpuBudgetExportWiringTest` 鎖 pre-push／ci-gate.sh／ci-gate.ps1 三處匯出段）
歸回歸鎖軌；`test_run_root_unittests.py` 4443→4458（+15：`WorkerCountFormulaTest` 三支顯式拔掉
`GITHUB_ACTIONS`／`AUTOSDD_CPU_HEADLESS`，避免本機綠 CI 紅）歸回歸鎖軌；`test_workflow_permission_
concurrency_lock.py` 1406→1580（+174＝DEF-200-292 告警 label 自癒＋開單不吞錯的三支鎖與兩支 helper
共 105 歸回歸鎖軌＋DEF-200-290 headSha 涵蓋 advisory 三支新判準鎖 69 歸功能軌）；`test_dev_start.py`
6649→6655（+6：DEF-200-319 pre-push 第二次實跑抓到 SIGINT 兩支同型測試 pidfile TOCTOU，改等 pid 文字）歸回歸鎖軌。另 +39 本檔
（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移收斂（主表新增兩列＋`_REGRESSION_LANE_LOG` 同輪列＋
`_REPIN_NET_CAP_SCHEDULE` 兌現列＋`_PHASE2_REVIEW_LOG` 同輪 `[提案]` 列〔體例同 R141 那筆：非對 (c)
方向新判斷，僅因稽核痕跡推進到 R153 觸發 §6 五輪時效且 R147 的「維持觀察」名額已用罄〕＋
`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 `_REPIN_LOG_FROZEN_PREFIX_LEN` 228→230、
`_REPIN_LOG_HISTORY_SHA256` 同步重釘），全額歸回歸鎖軌。回歸鎖軌淨額合計 257（`_REGRESSION_LANE_LOG`
R153 那筆＝92＋15＋105＋6＋39 自身漂移，未超軌上限 309、未使用任何一次性例外名冊；功能軌 227＝158＋69）。
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-289／290／292／317／318／319；四方審查與實作
證據見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第十二輪〉。此附記為 doc-total 對帳
（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R152 寄居體例。round-label-ok

## 第十六輪附記（R154；DEF-200-319 第三支補硬化／DEF-200-320 nightly-full 接 SSOT 四方複審收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為兩筆缺陷收尾造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R153 寄居體例）。本輪為 **淨減法輪**（R152／R153 連續兩輪上升名額用罄，
  `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2` ⇒ 本輪淨額必須 ≤0）。cap 到期義務未到（武裝 155／538 不動）；
  `_PHASE2_REVIEW_LOG` 五輪時效未到，本輪無新登記。

<!-- guard-total:R154 --> R154 護欄層累積淨額＝ 100695 → 100691（-4）——內容 -2：`test_dev_start.py`
6655→6653（DEF-200-319：三處同型 pidfile 輪詢抽成模組層 `_wait_pid_text(path, timeout)`，兩支已修者改呼叫、
第三支 `test_lock_stays_busy_via_killpg_while_any_grandchild_alive_then_clears` 同輪補硬化並移除 `time.sleep(0.3)`
權宜緩衝）；`test_ci_gate_xdist_allowlist.py` 213→213（DEF-200-320：`CpuBudgetExportWiringTest` 三支重複方法合併為
`test_orchestrators_export_cpu_budget`，`subTest` 五目標涵蓋兩支 nightly-full workflow）。本檔
（`test_adr_xplat001_c1c2_lock.py`）-2：新增主表列與 `_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列（+8 級）以
`repin_growth_problems()` docstring 兩段史料（ADR-XPLAT-013 Phase2 (b) 分軌 WHY、DEF-200-208 例外名冊 WHY）搬遷
`CrossPlatform_Guard_Line_History.md`〈repin_growth_problems 分軌與例外名冊 WHY〉節抵銷（程式碼內各留一句摘要＋指針）；
凍結前綴 `_REPIN_LOG_FROZEN_PREFIX_LEN` 230→231、`_REPIN_LOG_HISTORY_SHA256` 同步重釘。母項為負 ⇒ 不申報
`_REGRESSION_LANE_LOG`（同 R146／R151 體例），款(9) 不適用、款(11) 連續計數歸零。缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-319／320；四方複審與實作證據見
`CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第十三輪〉。此附記為 doc-total 對帳（≥2 站點）另一站點寄居
`AutoSDD_improving_112.md`，同 R129～R153 寄居體例。round-label-ok

## 第十七輪附記（R155；DEF-200-315 互動式入口釘死根層 .venv＋DEF-200-321～323 四方審查收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為四筆缺陷收尾造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R154 寄居體例）。本輪為**非淨減法輪**（R154 淨額 -4 已使連續上升計數歸零，
  本輪為連升第 1 輪，≤ 上限 2）。cap 到期義務本輪兌現：`(155, 538)` 落地，重新武裝
  `_REPIN_NET_CAP_DUE_ROUND` 155→157、`_REPIN_NET_CAP_DUE_TARGET` 538→537；`_PHASE2_REVIEW_LOG`
  五輪時效未到（R153 [提案] 起算），本輪無新登記。

<!-- guard-total:R155 --> R155 護欄層累積淨額＝ 100691 → 101532（+841）——DEF-200-315（互動式入口
改經 `pick_repo_python`／`Get-RepoPython` SSOT 化：本機缺席 fail-loud、CI／`AUTOSDD_ALLOW_PATH_PYTHON=1`
容許 PATH）／DEF-200-321（root-infra-ci never-started jq 判準排除 `conclusion=="skipped"`）／
DEF-200-322（雜散 venv 守衛四處補洞：`.venv-cache-*` 根層限定剪枝／pre-commit CLI 閘／symlink
`pyvenv.cfg` 查探）／DEF-200-323（`uv sync`／`uv run` 第二顆 venv：dev_start 兩殼 export
`UV_PROJECT_ENVIRONMENT`）四筆收尾的新增測試涵蓋：`test_nightly_interpreter_determinism.py` +349
（H 項新判準能力鎖：本機缺席 fail-loud／CI 容許 PATH／逃生口三情境）、
`test_windowsapps_guard_cross_consistency.py` +126、`test_dev_start.py` +105、
`test_windowsapps_guard_bash_parity.py` +89、`test_pre_commit_dispatcher_sigpipe.py` +33、
`test_workflow_permission_concurrency_lock.py` +32、`test_find_git_bash_parity.py` +26、
`test_clean_venv_carrier.py` +19、`test_git_hooks_install_common.py` +18、
`test_ci_gate_xdist_allowlist.py` +8、`test_pre_push_dispatcher.py` +7（合計 +812）；本檔
（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移 +29（新增主表兩列〔內容＋收斂〕、
`_REGRESSION_LANE_LOG` 同輪新列、`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列與重新武裝、
`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 231→233、`_REPIN_LOG_HISTORY_SHA256` 同步重釘）。
分軌：`_REGRESSION_LANE_LOG` R155 列申報 309（貼齊上限，同 R131 體例，優先納入 DEF-200-322／323 的
`test_dev_start.py`／`test_pre_commit_dispatcher_sigpipe.py`／`test_clean_venv_carrier.py` 段、
DEF-200-321 的 `test_workflow_permission_concurrency_lock.py` 段、DEF-200-315 的 windowsapps_guard
兩支三情境行為測試段；`test_nightly_interpreter_determinism.py` 的 H 項與逾額片段保守歸主軌），
主軌淨額 841−309＝532 ≤ cap 538。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md`
DEF-200-315／321／322／323；四方審查與實作證據見 `CrossPlatform_R152_DEF200314_MacNightly_Evidence.md`
〈收尾（R155）〉。此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，
同 R129～R154 寄居體例。round-label-ok

## 第十八輪附記（R156；DEF-200-324 pre-push 整合閘門 `--dist loadgroup` 修復）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為單一缺陷修復造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R155 寄居體例）。**另起本輪**（判例＝R132／R136：R155 主軌額度僅剩
  538−532＝6 行，不足容納本次新增，故不續記 R155 而另起）。本輪為非淨減法輪，且是連續第 2 輪
  淨額為正（R155 主軌 +532、本輪主軌 +22）——`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2` 已到頂，
  **R157 必須淨額 ≤0**。cap 到期義務未到（`_REPIN_NET_CAP_DUE_ROUND=157` 尚未觸及，武裝不動）；
  `_PHASE2_REVIEW_LOG` 五輪時效未到，本輪無新登記。

<!-- guard-total:R156 --> R156 護欄層累積淨額＝ 101532 → 101607（+75）——DEF-200-324
（`tools/integration_gate_core.py` 的 `sec_bridge()`／`sec_rollback()` 兩處 AutoClaude pytest 呼叫
零 `--dist loadgroup` 判準，PG 在場即撞 DEF-200-274 X1 守門 rc=4；只在動到閘門本體時 pre-push
才實跑此 leg，故潛伏已久直到近期改動 `integration_gate.sh` 才曝光，擋下一次真實 push）修復：
新增 `_pg_dist_args()` 純函式（問 `AutoClaude/tools/local_ci_gate.py` 的 `pg_autodetect()`／
`pg_dsn_in_effect()` SSOT，同 DEF-200-295 判例，探針失敗保守加）並接進兩處呼叫點；
`test_pre_push_dispatcher.py` 新增 `TestIntegrationGateCorePgDistArgs` 四支行為測試 +53
（PG 在場／缺席／探針失敗三情境＋兩呼叫點接線突變自證）；本檔（`test_adr_xplat001_c1c2_lock.py`）
自身逐檔漂移 +22（新增主表兩列〔內容＋收斂〕、`_REGRESSION_LANE_LOG` 同輪新列、
`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 233→235、`_REPIN_LOG_HISTORY_SHA256` 同步重釘）。
分軌：`_REGRESSION_LANE_LOG` R156 列申報 53（`test_pre_push_dispatcher.py` 新增測試全額為
DEF-200-324 缺陷回歸鎖），本檔自身漂移保守全額歸主軌，主軌淨額 75−53＝22 ≤ cap 538。真機驗證：
`bash tools/integration_gate.sh --skip-full`（PG 在場）rc=0，`[3/5]`／`[4/5]` 皆 PASS（22 passed／
2 passed）。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-324；證據見
`CrossPlatform_R152_DEF200314_MacNightly_Evidence.md`〈收尾（R155）〉#### R156 追記。此附記為
doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R155 寄居體例。
round-label-ok

## 第十九輪附記（R157；多 CPU 第十四輪＋DEF-200-325 對話框根治＋DEF-200-326～331 收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為單一收尾窗口造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R156 寄居體例）。前兩輪（R155／R156）主軌淨額連續為正、
  `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2` 已到頂 ⇒ 本輪主表扣除回歸鎖軌後必須 ≤0：本輪申報
  回歸鎖軌 62（＝同輪主表淨額，子集不得大於母項；raw 回歸鎖行數 +75，餘 13 由史料搬遷抵銷），
  主軌 62−62＝0。cap 到期義務兌現：`(157, 537)`，同輪重新武裝 `_REPIN_NET_CAP_DUE_ROUND=159`／
  `_REPIN_NET_CAP_DUE_TARGET=536`；`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 具名展延 157→162；
  `_PHASE2_REVIEW_LOG` 五輪時效未到，本輪無新登記。

<!-- guard-total:R157 --> R157 護欄層累積淨額＝ 101607 → 101669（+62）——內容 +32（
`test_windowsapps_guard_cross_consistency.py` 2178→2174：DEF-200-325 文字鎖 +13、docstring 訂正搬遷 −17；
`test_ci_gate_xdist_allowlist.py` 213→207：DEF-200-326 路徑鎖 +34、DEF-200-318 fallback 鎖改寫 −15、
模組 docstring 搬遷 −25；`test_cpu_budget.py` 154→183：DEF-200-327 實體核公式鎖 +29；
`test_run_root_unittests.py` 6653→6660：WorkerCountFormulaTest.setUp +5、自動細分門檻鎖 +9、
類別 docstring 搬遷 −11；本檔 `_zzz_` 暫態排除 +6）＋本檔自身漂移 +30（主表兩列、回歸鎖軌新列、
cap 到期兌現列與重新武裝、接鏈列、舊尺技術債展延；凍結前綴 235→237、`_REPIN_LOG_HISTORY_SHA256`
同步重釘）。史料逐字保全於 `CrossPlatform_Guard_Line_History.md`〈R157 WorkerCountFormulaTest WHY〉
與〈R157 test_ci_gate_xdist_allowlist 模組 WHY〉。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md`
DEF-200-325～331；證據見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第十四輪〉。此附記為
doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R156 寄居體例。
round-label-ok

<!-- guard-total:R158 --> R158 護欄層累積淨額＝ 101669 → 102515（+846）——收尾單人窗口：
新增三支回歸鎖 `test_install_statusline.py`（297）／`test_sdd_hook_router_r158.py`
（189）／`test_session_brief.py`（220）＋`test_context_budget_guard.py` +117／
`test_platform_neutral_paths.py` +4（`tools/tests`／`tools` 兩桶腐化上界重釘
64→79、27→36）／`test_mac_endurance_r83.py` +3（P6 行為變更同步訂正既有測試）／
本表自身 +16。回歸鎖軌申報 309（router 189＋context_budget_guard 117＋
mac_endurance_r83 3，子集不得大於母項，貼齊 `_REGRESSION_LANE_ROUND_CAP`），
主軌 846−309＝537，貼齊該輪上限。前綴重寫鏈接
DEF-200-333。缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md`；證據見
`CrossPlatform_R158_SessionGate_Statusline_Evidence.md`。此附記為 doc-total 對帳
（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R157 寄居體例。
round-label-ok

## 第二十輪附記（R159；多 CPU 第十五輪＋DEF-200-345～348 四方獨立審查覆核收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為單一收尾窗口造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R158 寄居體例）。上一輪（R158）主軌淨額為正、本輪主軌再為正 ⇒ 連續上升第二輪，
  `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2` 到頂：**下一輪主表扣除回歸鎖軌後必須 ≤0**（或以史料搬遷抵銷）。
  本輪申報回歸鎖軌 180（A 包 `test_check_defect_log_crossref` +42／`test_context_budget_guard` +78、C 包
  `test_ci_gate_xdist_allowlist` +25、B 包 `DetectPhysicalCountTest` +35；平台解析／分派鎖 +118 依既有 cpu_budget
  判例（本檔第十五輪附記）歸功能軌），主軌 327−180＝147。cap 到期義務兌現：`(159, 536)`，同輪重新武裝 `_REPIN_NET_CAP_DUE_ROUND=161`／
  `_REPIN_NET_CAP_DUE_TARGET=535`；`_PHASE2_REVIEW_LOG` 五輪時效到期，本輪登記『維持觀察』一列
  （上一列為提案，連續計數為一）；`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND=162` 未到期。

<!-- guard-total:R159 --> R159 護欄層累積淨額＝ 102515 → 102842（+327）——多 CPU 第十五輪收尾單人窗口：
`test_cpu_budget.py` 187→340（DEF-200-347 免 psutil 實體核偵測：DetectPhysicalCountTest +35、ParseIntLineTest +49、
PlatformPhysicalCountDispatchTest +44、CountProcessorCoresTest +14、ParseProcCpuinfoTest +11）；
`test_context_budget_guard.py` 12274→12355（DEF-200-346 `foreign_trace_growth_problems`＋五支鎖 +78、複審劃界
docstring +3）；`test_check_defect_log_crossref.py` 3864→3906（DEF-200-345 `_pop_leaked_net_ratchet_env` 整班隔離＋
巢狀鎖 +42）；`test_ci_gate_xdist_allowlist.py` 215→240（DEF-200-348 廣播文字鎖 +25）；本表自身 8405→8431
（主表五格、回歸鎖軌新列、cap 到期兌現＋重新武裝、接鏈列、`_PHASE2_REVIEW_LOG` 到期列、凍結前綴 238→239、
`_REPIN_LOG_HISTORY_SHA256` 同步重釘）。回歸鎖軌申報 180，主軌 147。缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-345～348；證據見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`
〈第十五輪〉。此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R158 寄居體例。
round-label-ok

## 第二十一輪附記（R163；多 CPU 第十九輪 DEF-200-354～356 四方獨立審查覆核收尾）

- **體例**：本節非開新一輪 CrossPlatform 掃描輪四件套，僅為單一收尾窗口造成的護欄層逐檔漂移記帳，
  寄居本檔（同 R129～R159 寄居體例）。上一輪（R159）主軌淨額為正、連續上升第二輪已到頂
  （`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS=2`）：本輪主軌淨額歸零，streak 重置。
  本輪申報回歸鎖軌全額 72（`test_wake_chain_halt_r278.py` 模組級 `setUpModule` ENV_SPEC pin＋
  `EnvSpecLeakIsolationTest` 兩支巢狀鎖 +53＋本表自身漂移 +19），主軌 72−72＝0。cap 到期義務兌現：
  `(163, 535)`，同輪重新武裝 `_REPIN_NET_CAP_DUE_ROUND=165`／`_REPIN_NET_CAP_DUE_TARGET=534`；
  `_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 具名展延 162→168（非 root-tools 重構持有面，真拆待獨立窗口）。

<!-- guard-total:R163 --> R163 護欄層累積淨額＝ 102842 → 102914（+72）——多 CPU 第十九輪
DEF-200-354～356 四方獨立審查覆核收尾單人窗口：`test_wake_chain_halt_r278.py` 模組級 ENV_SPEC 隔離
（`setUpModule` pin 消費 `quota_policy.ENV_SPEC` 全鍵＋`EnvSpecLeakIsolationTest` 兩支巢狀鎖，純史料
一段搬 R86 §G）+53；本表自身漂移 +19（R163 新列＋`_REGRESSION_LANE_LOG` 同輪列、cap 到期兌現
`(163, 535)` 並重新武裝 165／534、`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 展延 162→168、凍結前綴
239→240、`_REPIN_LOG_HISTORY_SHA256` 同步重釘）。回歸鎖軌申報 72（全額），主軌 0。缺陷帳本見
`docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-354／355／356；證據見
`CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`〈第十九輪〉。此附記為 doc-total 對帳（≥2 站點）
另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R159 寄居體例。
round-label-ok

### 〈DEF-200-358 附記（R164）〉dev_start [1/7] git 平台 provenance（2026-09-22，Windows 側單人窗口） round-label-ok

<!-- guard-total:R164 --> R164 護欄層累積淨額＝ 102914 → 103490（+576）——DEF-200-358（dev_start [1/7]
在雙 clone 拓撲下把 gitignored 本機狀態檔 `.dev_env_state.json` 當「專案上次開發平台」回報，掌舵者當場
指出上次實在 mac）結案回歸鎖：`tools/tests/test_dev_platform_provenance.py` 新檔 +554
（`tools/git-hooks/prepare-commit-msg`＋`commit-msg` 寫端行為：一般／`--no-verify`／amend replace／
`AUTOCLAUDE_SKIP_HOOKS`／互動式編輯器（四方複審 P1：樣板 subject 空白時先插 trailer 會黏成同段，改由
commit-msg 在最終訊息補）／`--allow-empty-message`／Co-Authored-By 保留／python 主路徑（沙盒建真 venv，
複審 P2：原 43 支全走 uname 退回分支）；`tools/lib/dev_platform_provenance.py` 讀端：trailer 決定性、
同鍵多列取最後一列（複審 P2）、ONBOARDING 平台錨與 perf `environment` 內容啟發式、矛盾／未知誠實回報；
`apply_trailers` 純函式；dev_start [1/7] 三行報告；`HOOK_FILENAMES` 兩處常數交叉鎖）；本表自身漂移
+19（R164 新列＋`_REGRESSION_LANE_LOG` 同輪列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、凍結前綴
240→241、`_REPIN_LOG_HISTORY_SHA256` 同步重釘）＋`test_windowsapps_guard_bash_parity.py` 呼叫者名冊
登記新 hook +2＋`test_dev_start.py` HOOK_FILENAMES 常數鎖改讀 SSOT +1。回歸鎖軌申報 309（＝軌上限；
新檔全為結案回歸鎖，超出上限的 245 與名冊、常數鎖、自身漂移一併誠實歸主軌＝267，不申請一次性例外），
主軌 267 > 0：連續上升第一輪（前一輪 R163 主軌 0）。其餘 tools/tests 檔逐檔淨額 0
（`test_check_hooks_liveness.py`／`test_git_hooks_install_common.py` 皆為同行數改寫；
`test_bash32_compat.py` 下限改動已撤回）。
分桶：`InferRecentPlatformTests` 初判 prose 獨佔 +71，經在 class docstring 指名受測模組
`tools/lib/dev_platform_provenance.py` 後正確歸 mixed，prose 4469／guard_self 3163 皆未動。
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-358；實作與親驗數字見該 commit 訊息。
此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R163 寄居體例。
round-label-ok

### 〈DEF-200-359 附記（R165）〉WindowsSmoke [3/9] 逃生口缺失根治（2026-09-22，Windows 側單人窗口） round-label-ok

<!-- guard-total:R165 --> R165 護欄層累積淨額＝ 103490 → 103705（+215）——DEF-200-359（`tools/windows_smoke_local.ps1`
Test-WorktreeReject 同行程呼叫安裝器且無 `AUTOSDD_ALLOW_PATH_PYTHON` 逃生口，`tools/lib/GitHooksInstallCommon.ps1` 頂層
`[Environment]::Exit(1)` 帶走整支 smoke，09-20 起每晚無彙總行 rc=1；[7/9] 與 mac 3b/3d 同型空洞通過——rc=1 來自 .venv 守衛，
探針證實）結案回歸鎖：`tools/tests/test_smoke_ci_sync.py` +108（`TestWorktreeRejectProbesAreNotHollow`：ps1／sh 標記字面對齊
SSOT 常數、ps1 兩函式體與 sh 3b/3d 區塊剝註解後須含逃生口／捕捉／同行標記斷言、Test-WorktreeReject 不得再含裸同行程呼叫、
Pass 恰一、紅綠自證；`_code_only` 加剝 `<# … #>` 區塊註解（四方複審 SD））；`tools/tests/test_git_hooks_install_common.py` +74
（`TestAssertNotLinkedWorktreeMarker`：真 temp repo＋`git worktree add` 直呼 python CLI 三分支、cp950 round-trip＋isascii
（四方複審 QA 訂正 docstring 因果）；git 缺席不 skip——初版帶 skipTest 撞根層 runner「站點分類普查」早退，依
skip_tag_policy 判例改讓測試真的跑）；本表自身漂移 +33（R165 新列＋`_REGRESSION_LANE_LOG` 同輪列＋cap 到期兌現 `(165, 534)`
並重新武裝 167／533＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、凍結前綴 241→242、`_REPIN_LOG_HISTORY_SHA256` 同步重釘、
`_PHASE2_REVIEW_LOG` 五輪視窗到期新列 `(165, "[提案]")`——前一筆（第一五九輪）為維持觀察且連續上限 1，僅剩提案／落地兩出路，
體例同 R141／R153：登記 R129 既存提案未決、非新判斷）。
回歸鎖軌全額申報 215（結案鎖與記帳誠實度分類，同 R163 先例），主軌 0：連續上升歸零（前一輪 R164 主軌 267）。
生產面改動（不計護欄行數）：`tools/git_hooks_install_common.py` 新常數 `LINKED_WORKTREE_REJECT_MARKER`（僅 linked-worktree
分支印於 stderr 首行、ASCII 跨 cp950 可比對）；ps1 兩探針子行程化＋逃生口＋rc／標記雙斷言（`-notmatch [regex]::Escape`，
與 sh 側 `grep -qF` 語意對齊，四方複審 Architect）；sh 3b/3d 同型；`GitHooksInstallCommon.ps1` .NOTES 補呼叫端契約。
親驗（主控本場 tool_result）：修前重現 rc=1 無彙總行；修後（75cf7a5）smoke UTF-8 主控台與 cp950 主控台（`codepage=950`，
與排程環境同形）皆「===== 彙總：PASS=12 FAIL=0 =====」rc=0，[3]／[4]／[7] 三處「rc=1 且拒絕標記命中」、零「找不到 repo 根層
.venv」。四方設計審查（Spec v0 D1～D8）與四方實作審查（DEF-200-359 三鏡 ACCEPT_WITH_FIXES／SA ACCEPT，零被駁宣稱）皆
Sonnet 唯讀；D5（CI yml 四個 worktree 拒絕 step 同步加標記斷言）2:2 由主控裁決延後：CI 因 `GITHUB_ACTIONS=true` 從未踩進
觸發條件、yml 無法 import 常數、只能 push 後驗——列後續項。後續項另有：逃生口 save／restore 樣板在 smoke 內四份重複可抽
helper（Architect P3）。缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-359；本附記為 doc-total 對帳（≥2 站點）
另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R164 寄居體例。
round-label-ok

### 〈DEF-200-360 附記（R166）〉dev_start [1/7] fetch-aware 前沿判定（2026-09-22，Windows 側單人窗口） round-label-ok

<!-- guard-total:R166 --> R166 護欄層累積淨額＝ 103705 → 104013（+308）——DEF-200-360（`tools/lib/dev_platform_provenance.py`
`report_env_detection` 以預設 rev="HEAD" 掃本機 HEAD，而 dev_start [1/7] 早於 [2/7] 唯一 fetch 點 ⇒ 雙 clone 拓撲剛切機、
未先人工 fetch＋ff-only 時三行仍全印 Now；DEF-200-358 的親驗在 merge 之後做、遮掉缺口——四方（Architect／SA／SD／QA，Sonnet 唯讀）
一致 CONFIRMED，Architect 與 QA 各自沙盒重現）結案回歸鎖：`tools/tests/test_dev_platform_provenance.py` +290
（`ResolveFrontierTests`：真 git bare origin＋mac_sim／win_sim 雙 clone——落後掃 origin／領先／同步／分叉兩側各判與宣告行／
`--no-sync` 零 subprocess／fetch 失敗快取／無 origin／detached／新分支／計數失敗／單次 fetch 沿用／`_run_git_raw` 例外語意；
`DevStartFetchWiringTests` 接線靜態鎖；既有 `ReportEnvDetectionTests` 補「未 fetch」後綴與分叉宣告行斷言）；本表自身漂移 +18
（R166 新列＋`_REGRESSION_LANE_LOG` 同輪列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、凍結前綴 242→243、`_REPIN_LOG_HISTORY_SHA256`
同步重釘）。回歸鎖軌全額申報 308（結案鎖與記帳誠實度分類，同 R165 先例），主軌 0（前一輪 R165 主軌 0）。
生產面改動（不計護欄行數）：`resolve_frontier()`／`Frontier`（含 `compared` 旗標）／`fetch_or_reuse()`／`consume_prefetch()`／
`_run_git_raw()`（例外語意逐字比照 `dev_start._git`）；`report_env_detection(fetch=…)` 第三行維持單一物理行、分叉多印遠端側行與
遠端側宣告行、摘要句對未 fetch／未比對兩種情境帶警語；`tools/dev_start.py` 只原地改三行（[1/7] 傳 `fetch=not args.no_sync`、
`step_sync` 改 `fetch_or_reuse` 沿用、檔頭說明），實際 1950 行不變（SPECIAL_FILES 不重釘）；`MIN_TESTS` 4371→4543（discovery 實測）。
文件：ONBOARDING §2.1 ①／雙 clone 段改寫為「① 先 fetch 再判定、② 沿用」；useMacWin 第 1 步 d 與回報行補 [1/7] 自帶 fetch 與
「未 fetch」警語的關係。親驗（主控本場 tool_result）：`test_dev_platform_provenance.py` Ran 72 OK、`test_dev_start.py` Ran 285 OK
（skipped=38）、ruff／E501 三檔綠、`check_loc_budget` 零違規；QA 在真 repo 走生產路徑 `fetch=True` 一次（「已 fetch；本機 HEAD 與
origin/main 同步」、rc=0）；四方實作審查 ACCEPT_WITH_FIXES ×4、零 REJECT，P1（分叉遠端側宣告行）＋P2×4 全數當場採納（SD-1 由主控改裁
為「仍宣告遠端側切換、摘要加註本機側無法判定」）。另：21:30 排程 `AutoClaude_WindowsSmoke` 首次在生產排程環境（`interactive=False`、
`codepage=950`）rc=0、PASS=12 FAIL=0，DEF-200-359 由排程器自證。後續項：DEF-200-361（CI 四個 worktree 拒絕 step 補標記斷言，獨立 open 列）。
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-360／361；本附記為 doc-total 對帳（≥2 站點）另一站點寄居
`AutoSDD_improving_112.md`，同 R129～R165 寄居體例。
round-label-ok

### 〈DEF-200-362 附記（R167）〉跨機切換摘要句漏套 _note_unfetched（2026-09-23，Windows 側單人窗口） round-label-ok

<!-- guard-total:R167 --> R167 護欄層累積淨額＝ 104013 → 104151（+138）——DEF-200-362（掌舵者要求四方覆核
DEF-200-360：核心修法確認正確，但摘要句過去只有兩個「無切換」分支套 `_note_unfetched`，「跨機切換」分支漏套——
離線／detached／無 origin/<branch> 分支時第三行已有警語，摘要卻乾淨地說「跨機切換」，誤導成「已與 origin
比對過」；另 [1/7] fetch 最長 120 秒零進度提示、體感像當機；ONBOARDING／useMacWin 缺分叉多印遠端側行與第二種
警語（未與 origin 比對）說明）逐項：Q1（`report_env_detection` 的 git_label 分支與分叉分支補套
`_note_unfetched(…, fr)`）；A1（新增 `FETCH_TIMEOUT_S = 120` 常數取代 `resolve_frontier`／`fetch_or_reuse`
兩處字面 120，`fetch=True` 時 is_repo 分支呼叫 `resolve_frontier` 前先印一行進度）；S3（`resolve_frontier`
docstring「零 subprocess」訂正為「本函式零 subprocess（`infer_recent_platform` 仍會跑本機唯讀 git，只是不打
網路）」）；D1～D4（既有測試補斷言、新增 `_note_unfetched` 直接鎖、`ResolveFrontierTests` 補三情境
subTest：detached HEAD／fetch 失敗／本機新分支，各自驗第三行與摘要句的警語一致；`test_dev_start.py` 新增
`TestStepSyncRealGitRepo.test_report_env_detection_then_step_sync_fetches_only_once`——真實接線序列
`report_env_detection(fetch=True)` → `step_sync` 用計數 wrapper 證明整次只打一次 `git fetch`，且印出的行含
「[1/7] 已 fetch 過則沿用那次結果」與「已是最新」）。結案回歸鎖：`test_dev_platform_provenance.py`／
`test_dev_start.py` 兩檔＋本表自身漂移 +26（本列＋回歸鎖軌列＋接鏈列＋凍結前綴 243→244＋sha＋cap 到期兌現：
`_REPIN_NET_CAP_DUE_ROUND=167` 本輪剛好到期，`_REPIN_NET_CAP_SCHEDULE` 追加 `(167, 533)`，同輪重新武裝下
一段目標 532）。回歸鎖軌全額申報 138（結案鎖與記帳誠實度分類，同 R166 先例），主軌 0：維持歸零（前輪 R166
亦 0）。
生產面改動（不計護欄行數）：`tools/lib/dev_platform_provenance.py`（`FETCH_TIMEOUT_S` 常數、`_note_unfetched`
兩處補套、fetch 進度提示行、docstring 訂正），`tools/dev_start.py` 一行未動（SPECIAL_FILES 餘裕刻意留白，
唯讀覆核明令）。文件：ONBOARDING §2.1 ①段補分叉多印行／第二種警語／fetch 進度時長，雙 clone 拓撲段補
「另一台機器有 commit 尚未 push 時本機看不到屬正確、不是 bug」；useMacWin 第 1 步 d 與回報行同步補齊。
親驗（主控本場 tool_result）：`test_dev_platform_provenance.py` Ran 76 OK；`test_dev_start.py` Ran 286 OK
（skipped=38，較上輪 285 多 1）；`test_adr_xplat001_c1c2_lock.py` 全套綠、`--print-guard-lines` 淨額
104151→104151 (+0)、逐檔漂移 0 支；根層全套 4548 tests rc=0（下限 4543）；ruff 4 檔／crossref／LOC 皆 rc=0；
dev_start 真跑 [1/7] 在第三行前印出進度行、[2/7] 沿用同一次 fetch。複審鏡（Sonnet，唯讀對抗驗修）：ACCEPT、
零 P1/P2——突變 m1（拆跨機切換分支的 `_note_unfetched` 包裝）令 4 支測試紅、m2（刪 fetch 進度行）令 1 支紅，
兩者皆有鑑別力；真 git 沙盒 (a)～(e) 五案全 PASS。兩則 P3 觀察登記於此、刻意不為它們再動 tools/tests（避免第二次
棘輪重釘）：F1＝「分叉」分支的 `_note_unfetched` 包裝在 `other_rev ⇒ compared=True` 不變式下恆為 no-op，保留為
防禦性一致性包裝；F2＝`_note_unfetched` 的「未與 origin 比對」分支只由四支整合測試（detached／本機新分支／計數
失敗／Q1 三情境）間接覆蓋、無直接單元鎖。
🔴 誠實劃界：mac 側本輪仍未真機驗（新碼只用 git plumbing、無平台分支，理論上零風險，但未實測）；A2（
`resolve_frontier` 硬編 `origin/<branch>` 而非 `@{upstream}`，與既有 `step_sync` 同構）刻意不在本輪單邊改
——兩者必須同時改否則 [1/7]／[2/7] 判定會不一致，列為已知邊界、非本輪缺陷；DEF-200-361（CI 四個
linked-worktree 拒絕 step 補標記斷言）仍 open，與本輪無關；上一輪（DEF-200-360）修復前全套 rc=1 的來源經
本輪確認為額度哨兵 leak_fence 假紅（[他包回報]），本輪重跑未重現。
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-362；本附記為 doc-total 對帳（≥2 站點）另一站點
寄居 `AutoSDD_improving_112.md`，同 R129～R166 寄居體例。
round-label-ok

## 多 CPU 第二十輪附記（R168）

<!-- guard-total:R168 --> R168 護欄層累積淨額＝ 104151 → 104276（+125）——DEF-200-363（`tools/lib/parallel_timing_cache.py`
`save_live_cache` 整檔覆寫造成自動細分隔輪震盪）與 DEF-200-366（`cpu_budget` win32 ctypes 分支只有 mock、無真機鎖）
收尾單人窗口（2026-09-23，Windows 11 真機首次覆核）。逐檔：
- `test_run_root_unittests.py` 4465 → 4538（+73）：`ParallelTimingCacheSaveLiveCacheMergePruneTest` 三支——鍵集不相交兩次
  寫回皆存活／死模組鍵剪枝而活模組鍵存活／震盪端到端（先以模組級 150 寫回、再寫類別鍵集，`load_hints` 對模組鍵仍讀到
  150 而非種子 46.7，`auto_class_level_candidates` 在 13 worker 下仍把它標記為候選）。紅綠：改回整檔覆寫 ⇒ 兩支紅；
  拿掉剪枝 ⇒ 只有剪枝鎖紅。
- `test_cpu_budget.py` 340 → 368（+28）：`test_live_smoke_returns_none_or_plausible_core_count` 強化為
  `test_live_platform_branch_agrees_with_independent_oracle`——不 mock、直呼平台分支本體 `_platform_physical_count()`，
  有 psutil 時逐值交叉比對（本機 win32 ctypes 14 ＝ psutil 14）、無 psutil 退回弱判準 `[1, cpu_count]`；win32 不得回
  None。刻意不新增 skipUnless（不擾動三平台 skip 普查天花板）。
- `test_adr_xplat001_c1c2_lock.py` 8546 → 8570（+24）：本表自身漂移（R168 稽核列、回歸鎖軌列、接鏈列、凍結前綴
  244→245、sha、`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 具名展延 168→173——非 root-tools 重構持有面，真拆待獨立窗口）。
回歸鎖軌全額申報 125、主軌 0（連續歸零）。同輪另兩筆缺陷（DEF-200-364 SDD `docker_available()` 13 路併發探測失準、
DEF-200-365 mutation kill_rate CI 解析缺口）的鎖落在 AISDLC_SDD v0.30 與 AutoClaude 樹，不在根層護欄層計價面。
缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-363～366；證據見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence.md`
〈第二十輪〉；本附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R167 寄居體例。
round-label-ok

## 多 CPU 第二十一輪附記（R169）

掌舵者兩問（「CPU 只到 34%？」「請讓它用到 80%」）觸發的量測歸因＋方法級細分＋W 政策校準輪。逐檔改動：
- `tools/lib/dispatch_granularity.py`：新增方法級自動細分（五安全網＋`try/except` fail-closed 兜底）；白名單新增
  `test_context_budget_guard`／`test_run_root_unittests`／`test_platform_neutral_paths`；新增
  `_MODULE_FIXTURE_SAFE_EXCEPTIONS` 兜底 `@staticmethod` 形式 `setUpClass`（對抗複審 P0 發現並修正）。
- `tools/lib/dispatch_imbalance.py`：新增 `📊 派工摘要` 輸出行（worker／S／ideal／瓶頸類型／loss／slot 利用率／
  最長單位）。
- `tools/lib/cpu_budget.py`：互動式預算公式改 `(實體核−1)+(邏輯−實體)//2`（本機 14P/20L：13→16；M1 Max
  10P/10L 仍 9；headless／CI 路徑不變）。
- `tools/lib/parallel_timing_cache.py`：`save_live_cache` 補父模組前綴加總回填，止住隔輪震盪的殘餘（門檻附近反
  覆翻轉）。
- `tools/lib/parallel_shard.py`：新增 `[cpu_budget] root-unittest workers=N source=…` 標籤行，供三平台 CI 同一
  grep 對帳。
- `tools/tests/test_run_root_unittests.py` +416 行；`tools/tests/test_cpu_budget.py` +31 行。

五缺陷一句話：DEF-200-368（計時快取父鍵不回填 ⇒ 細分決策隨 S 漂移翻轉）／DEF-200-369（互動 CPU 預算「實體核
−1」低估 SMT 機器可派工數）／DEF-200-370（派工粒度止於類別 ⇒ 單一類別成 makespan 天花板、無瓶頸可觀測性）／
DEF-200-371（根層 runner 缺 `source=` 標籤、三平台 CI 無法同一 grep 對帳）／DEF-200-372（`mutation-on-change` 連兩輪 `runs=1/7`：upload-artifact v6 預設 include-hidden-files: false 讓點檔
`.mutation_history.jsonl` 從未上傳，五處 upload step 補旗標；push 後兩次 dispatch 驗到 artifact 出現與「已還原 history：1 筆」，fixed）。

雲端驗收摘要（commit `ff91997`）：root-infra／windows-compat／macos-compat 根層 unittest 4551 個測試（下限
4543）worker=4／4／3 皆見 `source=cpu_budget`；aisdlc-sdd-ci v0.30 `1962 passed, 5 skipped`（前次 `1949
passed, 8 skipped`，+13＝10 支新測試＋3 支 docker 測試 skip→pass）；`mutation-on-change` run `35861043538`
marker 段 `Killed (107)`／`Survived (59)` ⇒ `kill_rate=64.46%`（前次 `0.00%`）；三平台 CI 皆未裝 `psutil` ⇒
DEF-200-366 win32 ctypes 分支雲端仍走弱判準 `[1, cpu_count]`。誠實劃界：整輪平均 CPU 63.5%（W=13）／最佳點
W=16 時 74.0%（穩態 88.9%），皆未達字面 80%；W=14/15/17/18 未測；三 leg 並行（D3）與動態 ρ 回饋機制（D2）本
輪皆未落地，defer 理由與下一輪候選詳見證據檔。

缺陷帳本見 `docs/06_quality/AutoSDD_Defect_Log.md` DEF-200-368～372；證據見
`CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈第二十一輪〉（第一冊已逼近 Read 工具上限，自本輪起續
於第二冊）；本附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R168 寄居體例。 round-label-ok
<!-- guard-total:R169 --> R169 護欄層累積淨額＝ 104276 → 104746（+474）——多 CPU 第二十一輪掌舵者兩問「CPU 只到 34%」「請讓它用到 80%」收尾單人窗口（2026-09-23，Windows 11 真機）：`test_run_root_unittests.py` +416（方法級自動細分五安全網＋staticmethod 兜底負向鎖／三層鍵回填與不震盪／候選隨 worker 數翻轉／📊 摘要行兩種 bound 標籤／[cpu_budget] 標籤行／白名單無模組 fixture 或在例外名冊）＋`test_cpu_budget.py` +31（SMT 半信用公式四類機器值＋headless 不變）＋本表自身漂移 +23（新列、回歸鎖軌列、接鏈列、凍結前綴 245→246、sha、cap 到期兌現 `(169, 532)` 並重新武裝 171／531）；回歸鎖軌申報 309（＝軌上限）、主軌 161（三輪歸零後首次上升，streak 1／2）。逐檔清單見本節；量測與雲端驗收見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈第二十一輪〉。 round-label-ok
<!-- guard-total:R170 --> R170 護欄層累積淨額＝ 104746 → 105179（+433）——多 CPU 第二十二輪（cpu_budget worker 公式改 logical−ceil(logical/physical)＋CAP 由既有值上修為 18＋pytest 站點普查鎖）與 pre-push 三 leg 並行鎖收尾窗口：`test_ci_gate_xdist_allowlist.py` +149、`test_cpu_budget.py` +29、`test_windowsapps_guard_bash_parity.py`（TMPDIR flake 修法）+15、`test_pre_push_dispatcher.py`（AutoClaude／SDD leg 背景並行、root-infra leg 前景吃滿 W）+126＝319，全額計入主軌（不申報回歸鎖軌）＋本表自身收斂與 `_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈漂移。QA-2 全套與對抗複審修復批（同輪追加）：`test_pre_push_dispatcher.py`（INT/TERM trap 補 `rm -rf` 並行 log 暫存目錄回歸鎖）+22＋本表自身補齊既有稽核列 round-label-ok 註解與收斂 +33＋本表自身收斂再延伸 +6（凍結前綴 246→264，sha 前後共八次重釘）。本輪非收尾單人窗口，實際 DEF-ID 待帳本補登時回填，暫以 DEF-200-372 當接續錨點。逐檔清單見本節；本行為 doc-total 對帳第二站點，另一站點寄居 `AutoSDD_improving_112.md`。 round-label-ok

## 附記（R171；系列收斂後四方重驗收尾單人窗口）

<!-- guard-total:R171 --> R171 護欄層累積淨額＝ 105179 → 105860（+681）——系列收斂後四方重驗收尾單人窗口（2026-09-25，Windows）：`test_workflow_permission_concurrency_lock.py`（`TestFsmChaosNightlyStreakReadsJobLayer`，chaos-latest job 層連敗隔離回歸鎖，DEF-200-379）＋`test_archive_defect_log.py`（穩定快照自證與正樣本，DEF-200-382）＋`test_dev_start.py`／`test_platform_neutral_paths.py`／`test_doc_loc_baseline_freshness_r60.py`（效能熱點回歸鎖，DEF-200-383）＋`test_ci_gate_xdist_allowlist.py`（普查掃描面補站，DEF-200-384）＋`test_block_destructive_git_r83.py`（cwd 密封回歸鎖 `TestResultDoesNotDriftWithCallerCwd`，DEF-200-385，另補兩支既有 prose 分類類別的受測模組指名訂正）＝625，全額計入主軌＋本表自身收斂、`_REGRESSION_LANE_LOG`／`_REPIN_APPROVED_ROUND_OVERAGE`／`_REPIN_NET_CAP_SCHEDULE` 到期兌現（171/531，重新武裝 173/530）／`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈／`_PHASE2_REVIEW_LOG` 新列（`[維持觀察]`）／E501 存量債折行造成的漂移 +56（凍結前綴 270→275，sha 前後共四次重釘）。回歸鎖軌申報 309（＝軌上限，同 R152／R169 先例）、主軌 372（R169／R170 已連續兩輪為正，本輪為第三輪，經掌舵者核准一次性例外，款(11) 判準邏輯與門檻數字一個字未動）。逐檔清單見缺陷帳本 DEF-200-379～385；量測與四方複審見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈系列收斂後四方重驗〉。 round-label-ok

## 附記（R172；console_qa 事故輪收尾單人窗口重釘）

<!-- guard-total:R172 --> R172 護欄層累積淨額＝ 105860 → 106240（+380）——console_qa 事故輪收尾單人窗口重釘（2026-09-25，Windows）：`test_context_budget_guard.py`（`ConsoleFreeSpawnTest` 掃描面擴大到 pythonw 可達模組＋`spec_from_file_location_problems()` 新規則＋`PlannerCheckIsConsoleFreeTest`／`NoWindowBehaviourTest` 行為鎖與 STARTUPINFO(SW_HIDE) 負對照，DEF-200-389／390）+252＋`test_run_root_unittests.py`（`console_orphan_census.wrap()` 接線與三支自證測試，DEF-200-391）+65＝317，全額計入主軌＋本表自身收斂、`_REGRESSION_LANE_LOG` 同輪列、`_FROZEN_PREFIX_REWRITE_LEDGER` 三次接鏈（凍結前綴 275→281，sha 前後共四次重釘）造成的漂移 +32。同輪追加（收尾單人窗口修復棒 H，DEF-200-393）：`test_context_budget_guard.py` -1（`PlannerCheckIsConsoleFreeTest` 改合成逐字稿＋顯式 `--transcript`，移除對真逐字稿存在與否的依賴）、`test_skip_ceiling_ratchet_direction.py` +6（修復棒 G 三方 CI 復紅修復＋skip ceiling 天花板同步，DEF-200-392）＝+5，＋本表自身收斂（含 `_FROZEN_PREFIX_REWRITE_LEDGER` 兩次接鏈列造成的漂移，凍結前綴 281→289，sha 前後共三次重釘）+26。回歸鎖軌申報 309（＝軌上限，同 R152／R169／R171 先例）、主軌 40（R171 經掌舵者核准一次性例外使 streak 歸零，本輪為新 streak 第一輪）。逐檔清單見缺陷帳本 DEF-200-389～393；證據見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈Windows console 洩漏事故（2026-09-25）〉〈f901721 雲端驗收與後續修補〉；本行為 doc-total 對帳第二站點，另一站點寄居 `AutoSDD_improving_112.md`。 round-label-ok

## 附記（R173；DEF-200-386 種子過期警告根治＋v0.30 console 洩漏 audit 擴面收尾單人窗口）

<!-- guard-total:R173 --> R173 護欄層累積淨額＝ 106240 → 106664（+424）——DEF-200-386（根層 runner「計時種子可能過期」警告與 `refresh_parallel_timing_seed.py` 判定矛盾）根治收尾單人窗口（2026-09-26，Windows）：`tools/lib/parallel_timing_cache.py` 新增 `current_staleness_report()`（讀磁碟 SEED vs 磁碟 LIVE 單一比較面）＋`tools/lib/parallel_shard.py`（`run_parallel()` 改走該 SSOT）＋`tools/refresh_parallel_timing_seed.py`（同步收斂）＝三處單一真相源化。同輪 DEF-200-389 家族擴面（Windows console 洩漏 audit）：`.claude/hooks/closure_evidence_verify.py` 可達的 AISDLC_SDD_v0.30 `tools/fsm_runtime/closure_evidence.py`／`hub_sync.py`／`sandbox_runner.py`／`tlc_runner.py` 七處子行程（四處 git、兩處 docker、一處 TLC java）補 `CREATE_NO_WINDOW`（`test_check_hooks_liveness.py` 掃描面擴大為 hook 可達 import 模組深度 3 BFS，同批新增兩支測試；DEF-200-394）；`tools/lib/console_orphan_census.py` 零增長時改印確認行而非全靜默；`test_context_budget_guard.py` 負對照擴充為武裝 WMI 事件監看並斷言零筆 OpenConsole／WT 建立事件；`tools/install_windows_nightly.ps1` 呼叫端 `test_install_windows_nightly.py` 四處 `subprocess.run` 補 timeout 與 WhatIf 斷言補強。同輪修復棒覆審收尾（DEF-200-394／395／396）：BFS 補解相對 import＋UnicodeDecodeError 兜底、WMI 監看 deadline 與量測解耦。結案回歸鎖：`test_run_root_unittests.py` +124（`ParallelTimingCacheStalenessReportTest`＋`RunParallelStalenessAdvisoryReadsMergedLiveCacheTest` 突變自證）、`test_check_hooks_liveness.py` +187、`test_context_budget_guard.py` +57、`test_install_windows_nightly.py` +11＝379＋本表自身漂移 45（新列、回歸鎖軌列、cap 到期兌現列、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列與反覆覆核收斂，凍結前綴 289→291，sha 前後共七次重釘）＝424，母項超出軌上限 ⇒ 部分申報 309（＝軌上限，同 R152／R169／R171／R172 先例），餘額 115 歸主軌（R172 起新一輪連續上升，本輪為 streak 第二輪，未觸 `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS`）。同輪兌現 `_REPIN_NET_CAP_SCHEDULE` 到期義務 (173, 530) 並重新武裝 175／529；`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 具名展延 173→178（鐵律七，非 root-tools 重構持有面）。逐檔清單見本節；本行為 doc-total 對帳第二站點，另一站點寄居 `AutoSDD_improving_112.md`。 round-label-ok

## 附記（R174；DEF-200-398 tlc_runner 逾時保護收尾單人窗口）

<!-- guard-total:R174 --> R174 護欄層累積淨額＝ 106664 → 106966（+302）——DEF-200-398（LATEST `tlc_runner.py` subprocess.run 無 timeout）收尾單人窗口（2026-09-26，mac，Apple M1 Max）：`test_tlc_runner_timeout.py` 新檔 +292（ast 靜態鎖／TimeoutExpired bytes 與 None 形狀→exit=2／預設值路徑／inf 與 nan 拒絕／真子行程端對端；兩面複審三輪後 docstring 史料搬證據檔 359→292）＋本表自身漂移 +10（新列、回歸鎖軌同輪列、接鏈列）。全額申報回歸鎖軌（236 ≤ 軌上限 309），主軌 0、連續上升計數不接續。逐項見 CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈收斂後複驗 II——mac 親驗輪〉。

## 附記（R175；DEF-200-399 macOS CI 雲端假紅根治收尾單人窗口）

<!-- guard-total:R175 --> R175 護欄層累積淨額＝ 106966 → 106985（+19）——DEF-200-399 （macOS CI 雲端假紅根治）收尾單人窗口（2026-09-26，mac，Apple M1 Max）：`test_run_root_unittests.py` 的 `RunParallelStalenessAdvisoryReadsMergedLiveCacheTest` 改執行緒區域假時鐘取代真 sleep（macOS runner 3 核負載排序被打亂致假紅，重疊率 36%／43%）＋本表自身漂移。全額申報回歸鎖軌（236 ≤ 軌上限 309），主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R175）〉。

## 附記（R176；DEF-200-316 方案 B D1 落地與 C8 healed_fail 收尾單人窗口）

<!-- guard-total:R176 --> R176 護欄層累積淨額＝ 106985 → 107216（+231）——DEF-200-316 方案 B 收尾單人窗口（2026-09-26，mac，Apple M1 Max）：新檔 `tools/tests/test_hook_carrier_symlink.py`（P3-2 `hook_carrier_symlink.ensure()` dangling symlink fail-loud 修復的回歸鎖，六支測試含目標缺席情境）全額歸本軌＋主控裁決 C8（掌舵者直接指令：徹底解決 Stop hook 每輪重複回報同一批舊 ENOENT 的問題）帶來的 `test_check_hooks_liveness.py` 回歸鎖（`runtime_carrier_verdict()` 新增 `healed_fail` 治癒語意：同一顆載具的失敗只要之後出現過它自己的 `hook_success` 就不算活著；新增覆蓋治癒／未治癒仍活著／alien 不被治癒／問題清單只留最新八筆四情境＋ Stop guard 端到端安靜測試；同輪把本檔命名沿革與方案書誤植訂正等純歷史散文壓縮成指向本節與 `CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈C8 復原判準〉節的 pointer，原文逐字保全於該節）＋既有 D2b/D2c 鎖檔逐檔漂移（`test_block_destructive_git_r83.py`／`test_mac_readiness_r82.py`／`test_platform_neutral_paths.py`／`test_single_venv_identity.py`）＋既 C8 之後主控親跑 `tools/run_root_unittests.py` 抓到的 C9（`test_mac_endurance_r83.py::HookWiringReachesThisPlatformTest` 讀真實 settings.json 斷言 POSIX 半邊條目存在，方案 B 下前提消失，設計書 D2c 漏盤第三支；改為單一載具種類斷言＋symlink 健康合成注入判準，新增負向格保留鑑別力，原斷言原文逐字保全於證據檔）＋本表自身漂移（新列、回歸鎖軌同輪列、反覆覆核收斂）。未超軌上限（236 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。逐檔清單見本節；量測與兩鏡複審見 `CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md`〈D1 落地與兩鏡複審（主控收尾）〉〈C8 復原判準〉與〈C9 續航鏈載具鑑別力〉；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R175 寄居體例。round-label-ok

## 附記（R177；掌舵者五問四方審查／DEF-200-340 結案、DEF-200-401 新立收尾單人窗口）

<!-- guard-total:R177 --> R177 護欄層累積淨額＝ 107216 → 107452（+236）——掌舵者五問四方審查收尾單人窗口（2026-09-27，mac，Apple M1 Max）：新檔 `tools/tests/test_recovery_hint_passes_ps_lint.py`（103 行；DEF-200-340 結案跨專案鎖：AISDLC_SDD LATEST `recovery_hint.py::recovery_command(shell="powershell")` 的 `Push-Location …; & …; Pop-Location` 產物餵根層 `lint_powershell_command.py::lint_command()` 零命中＋舊 `Set-Location` 模板命中非空的負向自證）全額歸本軌＋`test_session_brief.py` +101（DEF-200-401 結案回歸鎖：statusLine 已安裝／未安裝／查不到三格、feed reason 一格、stale-cache 追加／不追加兩格，先紅再綠 12 支；既有五支 `SessionstartBriefTest` 補注入固定替身 `check_statusline`）＋本表自身漂移 +34（主列、漂移列、`_REGRESSION_LANE_LOG` 同輪列、`_REPIN_NET_CAP_SCHEDULE` 到期兌現列 (177, 528) 與重新武裝 179／527、`_FROZEN_PREFIX_REWRITE_LEDGER` 新列、`_PHASE2_REVIEW_LOG` 到期 [提案] 列）。未超軌上限（236 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。量測、四方分析、八位反駁、兩鏡複審與 QA 探針見 `CrossPlatform_R177_SessionGate_Recovery_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R176 寄居體例。round-label-ok

## 附記（R178；Windows 切換啟動輪——DEF-200-402 chaos_runner 治理 yaml 寫回根治、DEF-200-403 新立、DEF-200-404 結案收尾單人窗口）

<!-- guard-total:R178 --> R178 護欄層累積淨額＝ 107452 → 107560（+108）——Windows 切換啟動輪收尾單人窗口（2026-09-27，Windows，Koala-MSI）：`tools/tests/test_hook_carrier_symlink.py` +22（DEF-200-404 結案回歸鎖：cdae902 新增的三支 POSIX symlink 測試在無 symlink 權限的 Windows 本機 2 FAIL＋1 ERROR〔WinError 1314〕，改走 SSOT `_platform_helpers.create_symlink_or_skip` 探針，無權限 ⇒ `[ENV-DISABLED]` skip、POSIX 斷言零弱化、`TestEnsurePosixCreation` 以共用 `setUp` 探一次權限）全額歸本軌＋本表自身漂移 +21（主列、收斂列、`_REGRESSION_LANE_LOG` 同輪列、`_FROZEN_PREFIX_REWRITE_LEDGER` 新列、`_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND` 到期具名展延 178→183）＋`tools/tests/test_check_hooks_liveness.py` +51（DEF-200-406 結案回歸鎖：`hook_wiring.runtime_carrier_verdict()` 新增 `RETIRED_CARRIERS` 退役載具分類——settings 換代前配對式 POSIX 半條 `${CLAUDE_PROJECT_DIR}/.venv/bin/python` 的歷史失敗計入 `retired_fail`、不再判 alien 永久重報；四格新測試：退役字面不進問題清單、同份逐字稿真 alien 仍紅、退役表與現行載具零交集、拿掉分類即紅；既有兩支 alien 測試改用真 alien 字面；本 session 真實逐字稿修前 `alien_fail=7` → 修後 `retired_fail=7`）＋本表自身第二次收斂 +14（第三列、第二收斂列、lane 列改寫含 E501 折行、第二接鏈列；凍結前綴 299→303，sha 鏈 `8f0be6de014b`→`81d395774077`→見接鏈列末筆）。同輪 `tools/lib/skip_group_policy.py` 的 `tools/tests@win32` 兩張表 `env-disabled` 2→4 依收尾單人窗口親跑 `tools/run_root_unittests.py` 印出的 census 逐字重釘（`共 46 支：platform=42／env-disabled=4`；推算值本是 5、實測 4）、`tools/lib/skip_tag_policy.py` LATEST `fsm_runtime/tests` 掃描面下限 64→65（DEF-200-402 新增測試檔使該樹 80→82 支）；這兩支與 `tools/lib/hook_wiring.py`（+9，SPECIAL_FILES 棘輪 782 剛好吃滿）、`.claude/hooks/check_claim_provenance.py`（+6）皆不在本淨額射程內。未超軌上限（108 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。DEF-200-402（nightly `sdd-fsm-chaos-latest` 的裸 CLI chaos_runner 把 fire_count 寫回 19 支 tracked governance yaml）的根治、Architect／SA／SD／QA 四方與紅綠自證見 `CrossPlatform_R178_ChaosRunner_Governance_Writeback_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R177 寄居體例。round-label-ok

## 附記（R180；掌舵者五問第二次四方覆核——DEF-200-411 新立即結、DEF-200-410 結案收尾單人窗口）

<!-- guard-total:R180 --> R180 護欄層累積淨額＝ 107560 → 107709（+149）——掌舵者五問第二次四方覆核收尾單人窗口（2026-09-28，Windows，Koala-MSI）：`tools/tests/test_install_statusline.py` +80（DEF-200-411 結案回歸鎖 `DesiredInterpreterIsRepoVenvTest` 四格：statusLine 期望值釘根層 `.venv`、換兩個假 `sys.executable` 結果相同、無 `.venv` 退回並以 `python_basis` 標明、`status()` 帶該鍵；複審 should-fix 後助手模組改取本檔自己的 `tools/lib`，主控以不預先 import 的合成 root 探針親驗）＋`tools/tests/test_archive_defect_log.py` +44（DEF-200-410 結案回歸鎖 `TestLockTargetIsExemptFromMigration` 五格：鎖標的併入判準⑥ 居所宣稱、拿掉 `LOCK_TARGETS` 即回可搬、`--plan` 子行程同印兩個 ID）＋`tools/tests/test_subprocess_encoding_hygiene.py` +1（該子行程使 child 編碼站點 67→68 過腐化上界，`_CHILD_SITE_FLOOR` 54→65 依判準逐字重釘，收緊）＋本表自身漂移 +24（主列、收斂列、`_REGRESSION_LANE_LOG` 同輪列、`_REPIN_NET_CAP_SCHEDULE` 到期兌現列 (180, 527) 與重新武裝 182／526、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 303→305，sha 鏈 `cd02c8559b6c`→`747baab09344`）。同輪 `tools/lib/defect_ledger_index.py` +17、`tools/statusline_context_feed.py` +47、`tools/install_statusline.py` +4、`tools/archive_defect_log.py` 淨 0（SPECIAL_FILES 1507 零餘裕）、`tools/lib/governance_docs.py` +4 皆不在本淨額射程內。未超軌上限（149 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。四方審查、反駁鏡、批評者與修法紅綠見 `CrossPlatform_R180_SessionGate_Windows_Recheck2_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R178 寄居體例。round-label-ok
<!-- guard-total:R181 --> R181 護欄層累積淨額＝ 107709 → 107796（+87）——掌舵者五問第三次四方覆核／DEF-200-341 重開結案、DEF-200-412 新立即結收尾單人窗口（2026-09-28，Windows，Koala-MSI）：`tools/tests/test_check_hooks_liveness.py` +20（DEF-200-412 回歸鎖 `TestBlockBashHookGuidanceContent.test_teaches_write_edit_for_file_changes` 正向斷言：指引必含「寫檔／改檔→Write／Edit」與「不存在「被擋就不能寫檔」」）＋`tools/tests/test_session_brief.py` +49（`Rc2ClarifyTest` 兩格：Windows 版指路 PowerShell／Write／Edit 且不含「／Bash／」、POSIX 版逐字等於 `_RC2_CLARIFY`；`SessionstartBriefTest.setUp` 釘 `is_windows=False` 讓既有逐字斷言不隨 runner 平台漂移＋Windows 版文案一格）＋本表自身漂移 +18（主列、收斂列、`_REGRESSION_LANE_LOG` 同輪列、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 305→307，sha 鏈 `747baab09344`→`69ba8e55b356`（第一次 `b182d12b5256` 因兩條新列 E501 就地縮短而接鏈重算）；`_REPIN_NET_CAP_SCHEDULE` 下一到期輪 182 本輪未到）。同輪 `tools/lib/session_brief.py` +40/-4、`.claude/hooks/block_bash_on_windows.py` +4、`tools/lib/governance_docs.py` +4 不在本淨額射程；DEF-200-341 的 `RealDeletePendingTests`（+169）住 `AISDLC_SDD/AISDLC_SDD_v0.30/tools/fsm_runtime/tests/`，亦不在射程。未超軌上限（87 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。四方審查、反駁鏡、批評者與修法紅綠見 `CrossPlatform_R181_SessionGate_Windows_Recheck3_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R180 寄居體例。round-label-ok

## 附記（R182；掌舵者五問第四次四方覆核——DEF-200-413／414／415 新立即結收尾單人窗口）

<!-- guard-total:R182 --> R182 護欄層累積淨額＝ 107796 → 108070（+274）——掌舵者五問第四次四方覆核／DEF-200-413／414／415 新立即結收尾單人窗口（2026-09-28，Windows，Koala-MSI；同輪第二個修法包 DEF-200-417 見本段末）：`tools/tests/test_context_budget_guard.py` +42（DEF-200-413 回歸鎖 `HaltConvergentClarificationPlatformTest` 四格：Windows 版含 PowerShell 與「鐵律一 hook 停用」且無「／Bash／」、POSIX 版逐字等於舊常數、patch `is_windows` 為 True／False 時 `quota_halt_repeat_message()` 輸出跟著切換；既有 `test_the_repeated_halt_message_still_says_convergent_tools_are_unaffected` 斷言改同源期望值 `qm.halt_convergent_clarification()`）＋`tools/tests/test_session_brief.py` +15（DEF-200-414 回歸鎖 `StatuslineLineTest` 三格→四格：`installed=True, matches_current_checkout=False` 必回「已安裝但與本 checkout 不符」＋缺鍵預設 True 一格）＋`tools/tests/test_install_statusline.py` +53（DEF-200-415 回歸鎖 `ConfigDirOverrideTest` 五格：env 覆寫勝出／顯式 home 勝出／未設回退／純空白視同未設／子行程 `--status` path 落在該目錄；`_run_cli()` 先剔除繼承的 `CLAUDE_CONFIG_DIR` 並新增 `extra_env`）＋本表自身漂移 +23（主列、收斂列、`_REGRESSION_LANE_LOG` 同輪列、`_REPIN_NET_CAP_SCHEDULE` 到期兌現列 `(182, 526)` 與重新武裝 184／525、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列；凍結前綴 307→309，sha 鏈 `69ba8e55b356`→`400ca9669d68`）。同輪 `tools/lib/quota_messages.py` +38/-2、`tools/lib/session_brief.py` +15/-4、`tools/install_statusline.py` +18/-6、`tools/lib/governance_docs.py` +4 皆不在本淨額射程內。未超軌上限（110 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0。**同輪第二個修法包（掌舵者回報「剛剛好像有閃黑框」歸因，DEF-200-417）**：`tools/tests/test_context_budget_guard.py` 12705→12828（+123：`ConsoleSpawnAttributionTest` 四格＝`CONSOLE_IMAGES` 含 WindowsTerminal／OpenConsole、短命父行程由 pid 表回補、表中缺席歸無法歸因、無標記父命令列仍 foreign；`FlashWatchReportTest` 三格＝只算可見白名單 class、缺檔說量不到、非 Windows 回 0）＋本表自身第二次漂移 +18（第三列、第二收斂列、`_REGRESSION_LANE_LOG` 同輪第二列、接鏈列；凍結前綴 309→311，第二次接鏈 sha 見 `_FROZEN_PREFIX_REWRITE_LEDGER` 末列）；同輪 `tools/probe/console_spawn_watch.py` +77/-9 與新檔 `tools/probe/flash_watch.py` 不在本淨額射程。第二包亦未超軌上限（123 ≤ 309）⇒ 全額申報回歸鎖軌，主軌 0；本輪合計 110＋23＋123＋18＝274。四方審查、反駁鏡、批評者與修法紅綠見 `CrossPlatform_R182_SessionGate_Windows_Recheck4_Evidence.md`（黑框歸因見其〈十〉）；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R181 寄居體例。round-label-ok

## 附記（R187；掌舵者五問 Mac 驗證輪——DEF-200-445／446 新立即結、DEF-200-447 登記 open 收尾單人窗口）

<!-- guard-total:R187 --> R187 護欄層累積淨額＝ 110201 → 110508（+307）——掌舵者五問 Mac 驗證輪（第九次四方覆核）／DEF-200-445／446 新立即結、DEF-200-447 登記 open 收尾單人窗口（2026-10-01，macOS，Mac Studio）：`tools/tests/test_run_root_unittests.py` +198（第一棒 +73：`TempFenceTest` 快取變數隨圍籬、繞過寫入被點名、隔離根建在真實 TEMP、家目錄解析不出不炸；第二棒 +96：`TestWriterModulesDeclareTheModuleFence` 與巢狀進出；第三棒 +29：import 表別名解析自證、亂序出場格、折行）＋`tools/tests/test_quota_policy.py` +80（第一棒 +50：`TestPaceContractLivesBesideTheQuotaCache` 四格；第二棒 +12：模組級圍籬接線；第三棒 +18：覆寫目錄不存在先建、家目錄解析不出 fail-soft）＋`tools/tests/test_context_budget_guard.py` +7（`_isolated_env` 補 `AUTOSDD_QUOTA_CACHE_DIR` token、模組級圍籬 LIFO 堆疊接線）＋`tools/tests/test_wake_chain_halt_r278.py` +7（模組級圍籬接線）＋本表自身 +15（重釘列、回歸鎖軌同輪列、接鏈列 `fab77716902f`→`46d7412f002f`；凍結前綴 317→318）。回歸鎖軌申報 307（全額，≤ 軌上限 309；餘裕 2 行），主軌 0 ≤ 0。四方審查、三棒修法與兩鏡複審見 `CrossPlatform_R187_SessionGate_Mac_Verification_Evidence.md`〈四〉〈六〉。

## 附記（R188；掌舵者五問 Mac 再驗證輪／DEF-200-447 結案、449／450 新立即結；主控親驗見 CrossPlatform_R188_SessionGate_Hook_Voice_Evidence.md〈六〉）

<!-- guard-total:R188 --> R188 護欄層累積淨額＝ 110508 → 110563（+55）——掌舵者五問 Mac 再驗證輪（第十次四方覆核）／DEF-200-447 結案、DEF-200-449／450 新立即結（2026-10-01，macOS，Mac Studio）：`tools/tests/test_block_destructive_git_r83.py` +42（結束碼鎖母體改由 `hook_wiring.discover_active_settings()`＋`settings_targets()` 導出、各 settings 以自己的專案根解析且缺檔 fail-loud、刪 `_BRIDGES` 手列、合成母體自證一格、docstring 誠實劃界改寫）＋`tools/tests/test_adr_xplat001_c1c2_lock.py` +13（重釘列、回歸鎖軌同輪列、接鏈列 `46d7412f002f`→`a2fe4b152479`、凍結前綴 318→319、到期義務 (188,523) 兌現並下修 DUE 190／522、U9 舊尺債具名展延 188→193）。回歸鎖軌申報 55（全額），主軌 0 ≤ 0。四方審查、兩棒修法與兩鏡複審見 `CrossPlatform_R188_SessionGate_Hook_Voice_Evidence.md`〈四〉〈六〉。

## 附記（R189；掌舵者五問家族級結構鎖審計輪／DEF-200-451／452／453／454／086／231 結案回歸鎖收尾單人窗口；主控親驗見 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈六〉）

<!-- guard-total:R189 --> R189 護欄層累積淨額＝ 110563 → 111383（+820）——掌舵者五問家族級結構鎖審計輪（第十一次四方覆核；硬上限輪）／DEF-200-451／452／453／454／086／231 結案回歸鎖收尾單人窗口（2026-10-02，macOS，Mac Studio）：`tools/tests/test_block_destructive_git_r83.py` +188（DEF-200-086 判準④ rc 遮蔽型濾器回歸鎖與線性成本比值鎖，已扣收尾棒搬遷）＋`tools/tests/test_context_budget_guard.py` +163（DEF-200-451／452／453 額度補量名額輸家誤判、unmeasured 措辭、降級通報措辭回歸鎖，已扣收尾棒搬遷）＋`tools/tests/test_session_brief.py` +167（簡報安裝指令與 SDD FSM 行）＋`tools/tests/test_wake_chain_halt_r278.py` +275（DEF-200-231① 手動 `--register-schtasks` 時刻只取實測、時區收斂鎖）＋`tools/tests/test_windowsapps_guard_cross_consistency.py` +4（`_ZERO_GUARD_BARE_PY_SITES` 登記 `tools/lib/session_brief.py` 的顯示用提示字串，全套紅燈的唯一一筆）＋`tools/tests/test_adr_xplat001_c1c2_lock.py` +23（重釘列、回歸鎖軌同輪列、接鏈列 `a2fe4b152479`→`c326e2f45237`、`_PHASE2_REVIEW_LOG` 到期輪 R188 兌現新列、凍結前綴 319→320）。收尾棒同輪把 docstring／註解史料 451 行原文搬進 `CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md`〈九-F〉（原位各留一行指針，淨減 371 行；搬遷部分 AST 比對零可執行改動）。回歸鎖軌申報 309（＝軌上限），主軌 511 ≤ 523（款(11) 連續上升第 1 輪）。四方審查、四棒修法與兩鏡複審見 `CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md`〈四〉〈六〉〈九〉。

## 附記（R190；掌舵者五問修復輪／DEF-200-197／198／199／203／455／456／457 結案回歸鎖收尾單人窗口；證據見 CrossPlatform_R190_FixRound_Evidence.md〈六〉〈九-F〉）

<!-- guard-total:R190 --> R190 護欄層累積淨額＝ 111383 → 112168（+785）——掌舵者五問修復輪（第十二次四方覆核）／DEF-200-197／198／199／203／455／456／457 結案回歸鎖收尾單人窗口（2026-10-02，macOS，Mac Studio）：`tools/tests/test_quota_policy.py` +392（DEF-200-197／198／199 額度配速回歸鎖：429 視為未量測、cap 只煞車不加速、T-wrap 必須收尾、REC 單軸跟隨，已扣收尾棒搬遷）＋`tools/tests/test_block_destructive_git_r83.py` +268（DEF-200-457 `mask_inert` 引號失同步與差分自證的八個新類別，已扣收尾棒搬遷）＋`tools/tests/test_mac_endurance_r83.py` +147（DEF-200-455 卸載痕跡漏斗與事件史追加式鎖，已扣收尾棒搬遷）＋`tools/tests/test_sentinel_tick_e2e_r145.py` +156（DEF-200-456 手動註冊後醒來續跑 e2e）＋`tools/tests/test_quota_reconcile_gap.py` +145（新檔；DEF-200-203 落款斷層判準）＋`tools/tests/test_context_budget_guard.py` +96（429 非地板與 pace 出口接線補鎖，已扣收尾棒搬遷）＋`tools/tests/test_session_brief.py` +66（SessionStart 額度行未量測附註）＋`tools/tests/test_run_root_unittests.py` −151（圍籬家族鎖補一格並納入持久痕跡目錄，已扣收尾棒搬遷）＋`tools/tests/test_wake_chain_halt_r278.py` −1＋`tools/tests/test_adr_xplat001_c1c2_lock.py` −359（重釘列、回歸鎖軌同輪列、接鏈列 `c326e2f45237`→`7747db3fd2bc`、到期義務兌現與重新武裝 522→521、凍結前綴 320→321，已扣收尾棒搬遷）。收尾棒同輪把 docstring／註解史料 922 行原文搬進 `CrossPlatform_R190_FixRound_Evidence.md`〈九-F〉與 `CrossPlatform_Guard_Line_History_2.md`〈R190 收尾棒〉（原位各留一行指針，淨減 806 行；搬遷部分 AST 比對零可執行改動）。回歸鎖軌申報 309（＝軌上限），主軌 450 ≤ 522（款(11) 連續上升第 2 輪）。四方審查、四棒修法與兩鏡複審見 `CrossPlatform_R190_FixRound_Evidence.md`〈四〉〈六〉〈九〉。

## 附記（R191；掌舵者五問驗證輪／DEF-200-460／461／462 結案回歸鎖收尾單人窗口；證據見 CrossPlatform_R191_FiveQuestion_Verification_Evidence.md〈六〉〈九〉）

<!-- guard-total:R191 --> R191 護欄層累積淨額＝ 112168 → 112344（+176）——掌舵者五問驗證輪（第十三次四方覆核；家族級結構審計＋同輪根因修復）／DEF-200-460／461／462 結案回歸鎖收尾單人窗口（2026-10-03，macOS，Mac Studio）：`tools/tests/test_context_budget_guard.py` +61（DEF-200-462 `emit_to_model` systemMessage 位元組對照與 SessionStart 端到端鎖＋DEF-200-460 `SentinelReapVerdictTest._apply_once` 夾具同步）＋`tools/tests/test_session_brief.py` +51（DEF-200-461 `verify_hint(windows)` 兩平台安全形態鎖＋DEF-200-462 `statusline_system_message` 三格）＋`tools/tests/test_mac_endurance_r83.py` +42（DEF-200-460 哨兵 GC 所有權證明：對照組改寫、③ 狀態閘、隔離 HOME e2e 三形狀 subTest）＋`tools/tests/test_block_destructive_git_r83.py` +9（DEF-200-461 hook ④ 一行解法置前鎖）＋`tools/tests/test_adr_xplat001_c1c2_lock.py` +13（重釘列、回歸鎖軌同輪列、接鏈列 `22765c3a1d2f`→`e5dd2c337e82`、凍結前綴 321→322）。回歸鎖軌申報 176（全額 ≤ 軌上限 309，R188 先例），主軌 0 ≤ 0（款(11) 連續上升歸零；R189／R190 為第 1／2 輪）。四方審查、兩棒修法與兩鏡複審見 `CrossPlatform_R191_FiveQuestion_Verification_Evidence.md`〈四〉〈六〉〈九〉。逐項見 `CrossPlatform_R145_Scan_Findings.md`〈附記（R191）〉；此附記為 doc-total 對帳（≥2 站點）寄居本 improving 檔，同 R129～R190 寄居體例。
<!-- guard-total:R192 --> R192 護欄層累積淨額＝ 112344 → 112937（+593）——判準②′ 生效第 1 輪（第十四次四方覆核；DEF-200-467 zsh 漏攔根因修、②′ 機械化、丙案）收尾單人窗口（2026-10-03，macOS，Mac Studio）：`tools/tests/test_session_brief.py` +378（469 單一導出鎖＋T3 唯讀退路鎖＋丙案 `SessionGateAcceptanceTest` 10 格）＋`tools/tests/test_block_destructive_git_r83.py` +153（467 zsh 殼判定與大寫讀取偵測、Δ1／Δ3 字面）＋`tools/tests/test_claim_provenance_r86.py` +37（470 跨軸綁定 4 格）＋`tools/tests/test_context_budget_guard.py` +9（464 圍籬還原）＋本表自身漂移；回歸鎖軌申報 309、主軌 ≤ 521。
<!-- guard-total:R193 --> R193 護欄層累積淨額＝ 112937 → 113731（+794）——掌舵者五問首次 Windows 執行輪（第十五次四方覆核；DEF-200-463／466／471／472 結案、②′ 協定一次修正重啟窗口、鏡 B 訂正上輪文字）收尾單人窗口（2026-10-03，Windows 11，Koala-MSI）：`tools/tests/test_claim_provenance_r86.py` +317（475 量測器 12 格）＋`tools/tests/test_quota_policy.py` +151（466 年齡上限與訊息同源 12 格＋464 兩處圍籬）＋`tools/tests/test_block_destructive_git_r83.py` +141（463 雙向鎖、472 遞迴語料鎖、469 範圍句平台鎖）＋`tools/tests/test_context_budget_guard.py` +110（471 跨 slug 48 格矩陣）＋`tools/tests/test_check_hooks_liveness.py` +28（hook 首行鎖）＋`tools/tests/test_session_brief.py` +12（476 澄清句兩平台鎖）＋`tools/tests/test_sentinel_tick_e2e_r145.py` +11（480 對機器 .env 密封）＋`tools/tests/test_mac_endurance_r83.py` +3（464 殘留）＋本表自身漂移；回歸鎖軌申報 309、主軌 485 ≤ 521（款(11) 連升第 2 輪，R194 須 ≤ 0）。

## 附記（R186；掌舵者五問第八次四方覆核——DEF-200-435～444 新立即結、DEF-200-427 結案收尾單人窗口）

<!-- guard-total:R186 --> R186 護欄層累積淨額＝ 109396 → 110201（+805）——掌舵者五問第八次四方覆核／DEF-200-435～444 新立即結、DEF-200-427 結案收尾單人窗口（2026-09-30 輪，Windows 11，Koala-MSI）：`tools/tests/test_context_budget_guard.py` +580（DEF-200-435／436／437 回歸鎖：`HaltNoticeTest` halt 提醒只說一次且 PreToolUse 阻斷稱「沒有執行」、遲滯維持的 cap 不稱「好幾天」；`QuotaGateDecidesOnTheDispatchTargetModelTest` 派工依目標模型判額度軸、目標造成的 halt 不落 session 級標記；`--pace` 不改變守衛執法值、Fable halt 不污染 Opus 視窗）＋`tools/tests/test_quota_policy.py` +376（DEF-200-437／438／441：遲滯狀態鍵（模型家族, 尺）、`pace_contract` 家族兄弟檔、攤提與守衛同尺、`family_key` 與 hook `model_family()` parity、分軌軸家族包含比對）＋`tools/tests/test_run_root_unittests.py` +175（DEF-200-444 `TempFenceTest`：根層 runner 隔離 TEMP／TMP／TMPDIR 並比對真實 pace 檔）＋`tools/tests/test_block_destructive_git_r83.py` +170（DEF-200-440：治理檔提醒與 stash 哨兵提醒改 rc=0＋additionalContext、`TestHookExitCodesAreZeroOrTwoExceptDegradedPayload` 家族結構鎖）＋`tools/tests/test_context_window_parity.py` +44（DEF-200-427 `SettingsChainParityTest`：`CLAUDE_CONFIG_DIR` 鏈與 SDD 孿生對等）＋`tools/tests/test_platform_utils_dedup.py` +36（DEF-200-427 `claude_json_path()` 形態、站點與消費端鎖）＋`tools/tests/test_statusline_context_feed.py` +17（DEF-200-442 首回覆前 `ctx n/a` 自解釋文案）＋`tools/tests/test_wake_chain_halt_r278.py` +15（既有兩格隨 DEF-200-435 halt 改提醒、DEF-200-427 隔離真實家目錄）＋`tools/tests/test_root_guard_known_model_r145.py` +13（DEF-200-439 窗表補 5.5 世代）＋本表自身 +14（重釘列 +9、回歸鎖軌同輪列 +4、接鏈列 +1；`(186, 524)` 與到期重新武裝 188／523 皆同行原位改寫、零新增行）；其餘淨減檔（相對 HEAD 基準）合計 −635，由 Trim 棒同輪動作造成——自報刪 1078 行純史料註解（原文逐字搬進新第二冊 `CrossPlatform_Guard_Line_History_2.md`、各留指針）與刪 61 行本輪新增散文，AST 去 docstring 指紋修前後全同。凍結前綴 316→317，sha 鏈 `61ea6814f294`→`fab77716902f`。回歸鎖軌申報 309（＝軌上限、≤ 主表淨額 805），主軌 496 ≤ 524（款(11) 連續上升第 2 輪，R185 為第 1 輪；R187 主軌必須 ≤ 0）。款(12) 到期義務本輪兌現：`(186, 524)`、到期輪 188／目標 523。逐項見 `CrossPlatform_R186_SessionGate_Windows_Recheck8_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R185 寄居體例。

## 附記（R185；掌舵者五問第七次四方覆核——DEF-200-428～433 結案、434 登記 open 收尾單人窗口）

<!-- guard-total:R185 --> R185 護欄層累積淨額＝ 108591 → 109396（+805）——掌舵者五問第七次四方覆核／DEF-200-428～433 結案、DEF-200-434 登記 open 收尾單人窗口（2026-09-30，Windows 11，Koala-MSI）：`tools/tests/test_block_destructive_git_r83.py` +97（DEF-200-429 回歸鎖 `TestDef200429CallOperatorIsNotABackgroundAmp`：呼叫運算子各位置放行、後綴 `&` 在 PowerShell／Bash 仍擋、引號佔位視圖、兩視圖切段一致、stdin JSON 端到端；複審補 `exec 3<&0`／`nohup make |& tee log` 兩格 good）＋`tools/tests/test_claim_provenance_r86.py` +166（DEF-200-428／430 回歸鎖 `TestTheBlockClaimEvidenceReadsStructuredDenials`：toolDenialKind 結構證據、is_error 行首 hook error／denied by 備援、一般文字不套備援、SessionStart 簡報不進證據面、其他 hook 通知仍算、怪形狀不拋例外、旗標不可列印）＋`tools/tests/test_context_budget_guard.py` +475（DEF-200-431 `PlannerSessionResolutionTest`／432 `StartModelOfTest`＋`SessionStartBriefIsModelAwareTest`／433 `ActiveModelFallsBackToFeedInTheGuardTest`＋H5 一格＋複審 SF1 非 UTF-8 feed 一格）＋`tools/tests/test_session_brief.py` +174（DEF-200-432 `QuotaLineActiveModelTest`／`SessionstartBriefActiveModelTest`）＋本表自身 −107（重釘列 +14、同輪刪 121 行純史料註解——`_REPIN_NET_CAP_SCHEDULE` 逐列註解、`_BASELINE_WAIVERS` 表內 R74 刪登記沿革、R60 兩列理由——原文搬進 `CrossPlatform_Guard_Line_History.md`〈R185 淨減法搬遷〉節、各留一行指針；凍結前綴 315→316，sha 鏈 `d5cf66772eef`→`61ea6814f294`）。Trim 棒先把四檔散文由 +989 壓到 +912（AST 去 docstring 指紋四檔不變），再以史料搬遷抵銷。回歸鎖軌申報 309（＝軌上限、≤ 主表淨額 805），主軌 496 ≤ 525（款(11) 連續上升第 1 輪，R184 歸零後重新起算）。四方審查、修法、兩位複審、Trim 棒與收尾親驗見 `CrossPlatform_R185_SessionGate_Windows_Recheck7_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R184 寄居體例。

## 附記（R184；掌舵者五問第六次四方覆核——DEF-200-423／424／425 新立即結、426 closed-by-decision、427／428 登記 open 收尾單人窗口）

<!-- guard-total:R184 --> R184 護欄層累積淨額＝ 108294 → 108591（+297）——掌舵者五問第六次四方覆核／DEF-200-423／424／425 新立即結、DEF-200-426 closed-by-decision、DEF-200-427／428 登記 open 收尾單人窗口（2026-09-29，Windows 11，Koala-MSI）：`tools/tests/test_claim_provenance_r86.py` +208（DEF-200-423 回歸鎖 `TestTheTurnBoundaryIgnoresHarnessGeneratedUserRecords` 十二格：通知／peer／isMeta 展開不算回合邊界、程序層靜音、操作者 human／sdk 仍為邊界、無出處欄位維持形態判定、未知 origin.kind 不算邊界、`<task-notification>` 前綴備援、Stop 自身警報不算佐證、非 Stop 通知仍算、正控出聲且指路含 `--pace`、slash 回聲與續接摘要不算邊界、怪形狀不拋例外、Stop 的 `hook_blocking_error` 仍算佐證）＋`tools/tests/test_context_budget_guard.py` +141（DEF-200-424 回歸鎖：`HarnessFeedStageTest` feed `model.id` 退用三格＋`PaceAutoDerivesActiveModelTest` 端到端一格與 `setUp` feed 目錄隔離；DEF-200-425 回歸鎖：`fresh_window` 判定表七格、`check_report` ℹ️／❌ 兩格、planner 接線鎖、第三分支兩成因；複審 should_fix：negative 清單對齊 `BLOCK_EVIDENCE_RE`、`test_pace_prints_the_banner` 補 feed 目錄隔離）＋本表自身漂移 −52（主列、收斂列、`_REGRESSION_LANE_LOG` 同輪列、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、`_REPIN_NET_CAP_SCHEDULE` 到期兌現列 `(184, 525)` 與重新武裝 186／524 共 +27，同輪刪 79 行純史料註解——U9 具名展延沿革 R121～R178 與到期義務兌現沿革 R113～R182 原文搬進 `CrossPlatform_Guard_Line_History.md`〈R184 淨減法搬遷〉節、各留一行指針；凍結前綴 313→315，sha 鏈 `bd1f875e0ceb`→見鎖檔 `_FROZEN_PREFIX_REWRITE_LEDGER` 末列）。結案回歸鎖淨額 349 超過軌上限 309；同輪史料搬遷抵銷後主表淨額 297 ⇒ 回歸鎖軌依「子項不得大於母項」申報 297（＝主表淨額），本輪主軌淨額 0 ≤ 0（款(11) 連續上升計數歸零：R182 主軌 41、R183 主軌 30 之後第三輪必須 ≤0，本輪即以搬遷兌現，不走一次性例外名冊）。同輪 `.claude/hooks/check_claim_provenance.py` +~85/-19、`tools/lib/harness_feed.py` +~60/-3、`tools/lib/endurance_env.py` +12/-1、`tools/lib/governance_docs.py` +4 皆不在本淨額射程內。四方審查、修法、兩位複審與收尾親驗見 `CrossPlatform_R184_SessionGate_Windows_Recheck6_Evidence.md`；此附記為 doc-total 對帳（≥2 站點）另一站點寄居 `AutoSDD_improving_112.md`，同 R129～R183 寄居體例。

## 附記（R183；掌舵者五問第五次四方覆核——DEF-200-420／421／422 新立即結、418 第一步收尾單人窗口）

<!-- guard-total:R183 --> R183 護欄層累積淨額＝ 108070 → 108294（+224）——掌舵者五問第五次四方覆核／DEF-200-420／421／422 新立即結、DEF-200-418 第一步收尾單人窗口（2026-09-29，Windows，Koala-MSI）：`tools/tests/test_context_budget_guard.py` +108（DEF-200-420 回歸鎖 `PaceAutoDerivesActiveModelTest` 三格：`--pace` 未帶 `--model` 時自動推導的判定四欄＝顯式 `--model fable`、顯式覆蓋逐字稿模型、無 model 欄仍排除；`HarnessFeedStageTest` 的 `active_model_of()` 三格：None／缺檔→None、有 model 欄＝`guard.model_family()`、無 model 欄→None；DEF-200-418 第一步 `ConsoleFreeSpawnTest._sources()` 策展式納 `tools/probe` 四個檔＋掃描面四行 assertIn）＋`tools/tests/test_platform_utils_dedup.py` +64（DEF-200-421 回歸鎖 `TestClaudeHome` 六格：顯式 home／env 覆寫／未設回退／純空白視同未設／`audit_session.project_transcript_dir()` 消費端前綴／五個消費端站點級靜態鎖）＋`tools/tests/test_install_statusline.py` +16（`settings_path()` 退回分支釘同 SSOT 語意一格）＋`tools/tests/test_doc_loc_baseline_freshness_r60.py` +6（防污染檢查的第五站點改接 `claude_home()`）＋本表自身漂移 +30（含接鏈列、U9 到期輪具名展延 183→188 與 Phase2 `[維持觀察]` 到期列，凍結前綴 311→313）。全額申報回歸鎖軌（194 ≤ 軌上限 309），主軌 0。四方審查、反駁鏡、批評者與兩位複審見 `CrossPlatform_R183_SessionGate_Windows_Recheck5_Evidence.md`。
<!-- guard-total:R194 --> R194 護欄層累積淨額＝ 113731 → 114002（+271）——掌舵者五問第十六次四方覆核（DEF-200-476 permissions.allow、DEF-200-481 lint 規則①精準化、DEF-200-482 ②′ 協定批次修訂）收尾單人窗口（2026-10-03，Windows 11，Koala-MSI）：`tools/tests/test_claim_provenance_r86.py` +223（477 簡報錨點 T1～T5＋482 量測器靜止閘／最小母體／selftest 語意鎖）＋`tools/tests/test_check_hooks_liveness.py` +79（481 新判準行為鎖＋答案表單元閘＋詞彙表性質鎖）＋`tools/tests/test_session_brief.py` +54（476 RepoSettingsReadOnlyAllowTest）＋`tools/tests/test_quota_policy.py` +48（479 第一段）＋`tools/tests/test_context_budget_guard.py` +20／`test_mac_endurance_r83.py` +6（464 殘餘圍籬鎖）；Trim 棒淨減法搬遷 −189 行純史料至 CrossPlatform_Guard_Line_History_2.md〈R194 淨減法搬遷〉§82～§136＋本表自身漂移；回歸鎖軌申報 271（＝主表淨額）、主軌 0 ≤ 0（款(11) 連升第 2 輪後兌現）；到期義務 (194, 520) 兌現並重新武裝 196／519。
<!-- guard-total:R195 --> R195 護欄層累積淨額＝ 114002 → 114140（+138）——掌舵者五問第十七次四方覆核（真實 auto mode 新視窗首筆樣本；DEF-200-483 lint 規則①賦值／括號漏攔根治、DEF-200-478 兩個「哪一支是我」讀者收斂、簡報前置句與 halt 訊息措辭）收尾單人窗口（2026-10-04，Windows 11，Koala-MSI）：`tools/tests/test_context_budget_guard.py` +55（478 黃金向量 P-a＋三讀者 24 格矩陣 P-b＋claude_home 三態 P-c）＋`tools/tests/test_session_brief.py` +33（Windows 前置句、守衛主語、單一導出清單鎖；SD-195 P3 批次）＋`tools/tests/test_check_hooks_liveness.py` +23（483 MUST_BLOCK／MUST_PASS、parity 命中與清白形態、答案表下限 18→29）＋本表自身漂移 +27（重釘列、回歸鎖軌同輪列、接鏈列、Phase 2 §6 到期的『維持觀察』列、E501 折行）；回歸鎖軌申報 78（478＋483）、主軌 60 ≤ 520（款(11) 連升第 1 輪）；到期義務 (196, 519) 未到。
<!-- guard-total:R196 --> R196 護欄層累積淨額＝ 114140 → 114350（+210）——掌舵者五問第十八次四方覆核（DEF-200-484 lint 規則①左值族封閉、DEF-200-479 第二段 R3 fail-open、DEF-200-465 互釘、DEF-200-246 closed-by-decision、權限姿態裁決）收尾單人窗口（2026-10-04，Windows 11，Koala-MSI）：`tools/tests/test_check_hooks_liveness.py` +63（484 MUST_BLOCK／_PARITY_HITS、答案表下限 29→43）＋`tools/tests/test_quota_policy.py` +63（479 R3 五支＋接線鎖）＋`tools/tests/test_context_budget_guard.py` +31（465 互釘 25＋SSOT 句鎖 6）＋`tools/tests/test_claim_provenance_r86.py` +35（ARCH-196-03 評估式邊界）＋本表自身漂移 +18（重釘列、回歸鎖軌同輪列、到期兌現列、接鏈列）；回歸鎖軌申報 151（484＋479＋465）、主軌 59 ≤ 519（款(11) 連升第 2 輪，R197 須 ≤ 0）；到期義務 (196, 519) 兌現並重新武裝 198／518。
<!-- guard-total:R208 --> R208 護欄層累積淨額＝ 114350 → 114659（+309）——DEF-200-506 結案輪（ONBOARDING §7 表③ nightly 錨機械回填；本機 nightly 現查 GitHub 寫回工作樹）：`tools/tests/test_refresh_nightly_anchor.py` +305（新鎖檔、19 支）＋`tools/tests/test_pre_push_dispatcher.py` +7（夾具替身）＋`tools/tests/test_doc_loc_baseline_freshness_r60.py` −30（常數與掃描函式搬進新工具）＋本表自身漂移 +27（重釘列、回歸鎖軌同輪列、到期兌現列、U9 展延、Phase 2 新列、接鏈列）；回歸鎖軌申報 309、主軌 0 ≤ 0（款(11) 連升歸零）；到期義務 (208, 518) 兌現並重新武裝 210／517；U9 到期輪展延 213。
<!-- guard-total:R209 --> R209 護欄層累積淨額＝ 114659 → 114790（+131）——技術債結案輪（未結 28→1：23 筆以決策／現況結案、2 筆移外部阻塞軌、4 筆修復）：`tools/tests/test_smoke_ci_sync.py` +78（DEF-101-675 zsh 證物檔結構鎖＋DEF-200-361 標記雙斷言同步鎖）＋`tools/tests/test_workflow_permission_concurrency_lock.py` +65（DEF-200-381 納入：集合比對、needs、真 jq 行為鎖、ubuntu CI 缺 jq 即 fail）＋`tools/tests/test_check_defect_log_crossref.py` −26（DEF-200-129 接線鎖改寫、對照組改合成帳本）＋本表自身漂移 +14（重釘列、回歸鎖軌同輪列、接鏈列）；回歸鎖軌申報 131、主軌 0 ≤ 0（款(11) 連升維持歸零）；無到期義務（cap 到期輪 210、U9／Phase 2 到期輪 213 皆未到）。
<!-- guard-total:R210 --> R210 護欄層累積淨額＝ 114790 → 114811（+21，全額歸回歸鎖軌）——技術債結案終輪收尾單人窗口：DEF-200-207 帳本時鐘改源的結案回歸鎖（test_check_defect_log_crossref.py +78）、未結歸 0 終態鎖（test_archive_defect_log.py +7）、ADR-XPLAT-013 §9.5 四方決議退役 U9 到期輪機制（本檔 −80）、本檔自身漂移（重釘列、回歸鎖軌同輪列、到期兌現 (210, 517) 並重新武裝 212／516、接鏈列）；主軌 0。逐檔見 CrossPlatform_R210_Debt_Closure_Final_Evidence.md〈二〉〈七〉。

<!-- guard-total:R211 --> R211 護欄層累積淨額＝ 114811 → 115633（+822，回歸鎖軌申報 309、主軌 513 ≤ 517，款(11) 連升第 1 輪；improving_114 終輪同輪第二列 −9、T1 立案第三列 +3、DEF-200-509 第四列 +35、DEF-200-517 第五列 +6 併計）——improving_113（軌道①）PRD 剩餘收斂輪收尾單人窗口：W1 模型角色參數化的鎖 test_model_roles.py 573、W2 喚醒成本落帳的鎖 test_resume_cost.py 197（含最終 QA 提供的 spawn 錨鎖）、attr=None 讀者鎖 +2，加本表自身漂移（重釘列、回歸鎖軌同輪列、接鏈列 DEF-200-507）。逐檔清單見 CrossPlatform_R211_ZeroTrust_Audit_113.md〈二〉〈五〉。
<!-- guard-total:R212 --> R212 護欄層累積淨額＝ 115633 → 116429（+796，回歸鎖軌申報 309、主軌 487 ≤ 516，款(11) 連升第 2 輪；R213 起主−軌必須 ≤ 0；同輪第二列 −24、第三列 +81 併計）——DEF-200-516 家族五缺陷（A-1 時間閘／7-A／7-B／7-C／7-E）與 DEF-200-520（env.shared 額度參數檔分層）收尾單人窗口：`tools/tests/test_quota_env_layers.py` 新鎖檔、`test_context_budget_guard.py`／`test_mac_endurance_r83.py`／`test_sentinel_tick_e2e_r145.py`／`test_wake_chain_halt_r278.py` 回歸鎖擴充、`test_block_destructive_git_r83.py` +2（D-1 測試半），加本表自身漂移（重釘列、回歸鎖軌同輪列、到期兌現列、接鏈列）；同輪第二列（env.shared pull 後自動同步 `tools/git-hooks/post-merge`）：`test_quota_env_layers.py` 再 +121（含 QA 複審後補的分類鎖與存活鎖）、`test_windowsapps_guard_bash_parity.py` +1、本檔接鏈列旁註搬遷 −155、加本列與接鏈列自身；同輪第三列（DEF-200-525 現查入口鎖以 cp1252 再敲一次＋敲擊接線自證；DEF-200-526 `arm()` 不殺在跑的 job）：`test_doc_loc_baseline_freshness_r60.py` +14、本檔史料搬遷 −25 與新列／接鏈列 +6（本檔淨 −19）、`test_mac_endurance_r83.py` +82（526 回歸鎖五支＋pid fixture）、`test_quota_env_layers.py` +4（post-merge hook 行為鎖補洞）。逐檔清單見 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈二〉。
<!-- guard-total:R213 --> R213 護欄層累積淨額＝ 116429 → 128203（+11774＝第一列 +308：回歸鎖軌申報 306（≤ 軌上限 309），主軌 0 ≤ 0；款(11) 不計連升——DEF-200-528 清倉模式回歸鎖：test_quota_burndown.py +297＋test_context_budget_guard.py +1＋本檔 +10，逐檔清單見 CrossPlatform_R212_BurnDown_FourParty_Evidence.md〈三〉；第二列 −2：PRD §16.2 ⏸ 列落地的新鎖以史料搬遷抵銷至淨減，逐檔清單見 CrossPlatform_R213_DebtZero_FourParty_Evidence.md〈三-5〉；第三列 +2219：SelfImproving P0 實作收尾（掌舵者預先核准；TCS Stage-2 已凍結，digest 6c4e28ed…；QA 預審二審 PASS），回歸鎖軌補申報至軌上限 309（同輪合計），主軌淨額走一次性例外名冊 R213 列（款(10)(11)，名冊上限 4→5 為可見上修；精確淨額第三列後 2216、第四列後 2318）——逐檔清單即本行：`tools/tests/test_selfimproving_check.py` +2196（新鎖檔，TCS 的 AT 全集；各受測模組 `tools/lib/si_*.py` 的 docstring 使散文桶零成長）、本檔自身漂移 +23（凍結表新列、本列、回歸鎖軌同輪列、名冊 R213 列、接鏈列），`tools/lib/skip_tag_policy.py` 檔數下限 72→73 與 `tools/tests/test_platform_neutral_paths.py` 的 `_tmpdir_scan_roots` 75→89 為同批鎖檔微調（後者淨行 0）；接鏈列借用 DEF-200-208（一次性例外名冊機制）：本批無專屬缺陷列，帳本不在本窗口射程；第四列 +102：SCG-4 一審修復（F-03～F-05、F-07；QA 的 SCG-4 報告）——`tools/tests/test_selfimproving_check.py` +93（補斷言與誘餌檔：R18 (c) 路徑逃逸、R3 文字形態逐行解析、[warn]／NE 字樣、守衛面 P2 暴露無、引言不比對對照、os.system 攔截、模組暫存目錄改 setUpModule）、本檔自身漂移 +9（本列、名冊 R213 列文字、接鏈列）；`tools/lib/si_refs.py` 為生產碼不計入護欄層；回歸鎖軌已滿上限 309 ⇒ 餘額全歸主軌，名冊 R213 列精確淨額由 2216 改為 2318，接鏈列同借用 DEF-200-208；目錄搬遷（掌舵者 2026-10-19 裁決「現在就搬」，本輪不開新列）：`tools/lib/si_*.py` 七支搬成套件 `tools/lib/selfimproving/`（前文的 si_*.py 即其舊名，新檔名去掉 si_ 前綴），`tools/tests/test_selfimproving_check.py` 淨 ±0（docstring 路徑改新路徑、靜態掃描檔案集合收成 `si_sources()`、AST 本地模組規則改認 `lib`）、鎖檔未動，護欄層總量與逐檔表不變故無須重釘）；第五列 +7670：SelfImproving P1 實作收尾（鍵 monorepo-si-p1-propose；TCS Stage-2 digest d7555681…、QA 預審 PASS、headless hooks-ON Sonnet Developer 交卷後主控親驗），回歸鎖軌已滿上限 309 ⇒ 全額歸主軌，名冊 R213 精確淨額由 2318 改為 9988——逐檔清單即本行：新鎖檔 `tools/tests/test_selfimproving_capability.py` 465、`test_selfimproving_events.py` 1861、`test_selfimproving_export_status.py` 618、`test_selfimproving_props.py` 1422、`test_selfimproving_research_scan.py` 1440、`test_root_module_layout.py` 336（FR-SI-34 落點鎖）、夾具 `_selfimproving_fixtures.py` 1489（P1 測試類別與夾具 chunk 由主控補 class／def docstring 指名受測模組 `tools/lib/selfimproving/<x>.py`，分桶自 prose 歸 mixed＝正確分類）；既有鎖檔 `test_selfimproving_check.py` +11（R67 五處同步）、`test_platform_neutral_paths.py` +4（腐化上界）、`test_windows_forbidden_filename_parity.py` +3（NTFS 錨站點登記）；本檔自身漂移 +21（凍結表新列、本列、名冊 R213 的理由文字與精確淨額、接鏈列）；分桶棘輪 prose 4311→4350（+39＝守 Operations SOP 字面的 TestResearcherAndTemplateArticles +75 減既有微調 −36）、guard_self 3176→3149（下修）；接鏈列同借用 DEF-200-208；根層 runner MIN_TESTS 5326→5542、`skip_tag_policy.py` 檔數下限 tools/tests 73→78／AutoClaude/tests 242→243 為同批微調；第六列 +720：SelfImproving P1 SCG-4 一審 FAIL 修復棒（TCS 勘誤一 digest 5f22134c…；DEF-200-556／557／558 碼修＋22 個新 AT 的測試；commit ed4a6f9a）——逐檔清單即本行：`tools/tests/test_selfimproving_events.py` +309、`test_selfimproving_research_scan.py` +176、`test_selfimproving_export_status.py` +123、`test_selfimproving_props.py` +72、`test_root_module_layout.py` +18、`_selfimproving_fixtures.py` +11、本檔自身漂移 +11（本列、名冊 R213 的理由文字與精確淨額、接鏈列 DEF-200-556）；回歸鎖軌仍滿 ⇒ 全額歸主軌，名冊 R213 精確淨額 9988→10708；分桶棘輪 prose 4350／guard_self 3149 實測未動；第七列 +482：SelfImproving P1 SCG-4 二審 FAIL 修復棒二（TCS 勘誤二 digest 8bce1978…；DEF-200-556／557 殘留碼修＋9 個新 AT 的測試；commit 605de382）——逐檔清單即本行：`tools/tests/test_selfimproving_events.py` +296、`test_selfimproving_research_scan.py` +74、`test_selfimproving_props.py` +55、`_selfimproving_fixtures.py` +38、`test_selfimproving_export_status.py` +7、`test_root_module_layout.py` +1、本檔自身漂移 +11（本列、名冊 R213 的理由文字與精確淨額、接鏈列 DEF-200-557）；回歸鎖軌仍滿 ⇒ 全額歸主軌，名冊 R213 精確淨額 10708→11190；分桶 prose 4350／guard_self 3149 實測未動；第八列 +178：SelfImproving P1 SCG-4 三審 FAIL 修復棒三（TCS 勘誤三 digest 5acae9f9…；DEF-200-556 殘留碼修（`fetch._open` 建構式與 `fetch_source` 的 parse_url 納入例外歸類、Content-Length 只認 ASCII 十進位）＋R43 host 字元判準（空白／控制字元）與超長連接埠視同無連接埠＋4 個新 AT 與 AT-130-2-E-5 擴充的測試；commit 7d441704）——逐檔清單即本行：`tools/tests/test_selfimproving_research_scan.py` +167、`test_selfimproving_props.py` +1、本檔自身漂移 +11（本列、名冊 R213 的理由文字與精確淨額、接鏈列 DEF-200-556）；回歸鎖軌仍滿 ⇒ 全額歸主軌，名冊 R213 精確淨額 11190→11368；分桶 prose 4350／guard_self 3149 實測未動；第九列 +97：SelfImproving P1 SCG-4 四審 FAIL 修復棒四（掌舵者裁決 A 恢復；TCS 勘誤四 digest 5e4766a9…；DEF-200-556 殘留碼修＝`_open` request 階段 except 加 ValueError＋AT-130-2-E-8／E-9 兩個新 AT 的測試；commit 8f86d0c3）——逐檔清單即本行：`tools/tests/test_selfimproving_research_scan.py` +88、本檔自身漂移 +9（本列、名冊 R213 的理由文字與精確淨額、接鏈列 DEF-200-556）；回歸鎖軌仍滿 ⇒ 全額歸主軌，名冊 R213 精確淨額 11368→11465；分桶 prose 4350／guard_self 3149 實測未動）。
<!-- guard-total:R214 --> R214 護欄層累積淨額＝ 128203 → 234686（+106483＝第二百零一列 +2887（OI-20261229-003、OI-20261230-001、OI-20261209-006 沒有主 Agent 在不起 claude、CI 守護安靜設計、停工接續與看板修正的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 103287→106174；[非淨減法輪]）＋第二百列 +40（OI-20261226-021 全 repo 搜尋改用固定字串的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 103247→103287；[非淨減法輪]）＋第一百九十九列 +608（OI-20261226-018、OI-20261226-019 連樹砍驗身分與掃描鎖、主控意外消失接回的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 102639→103247；[非淨減法輪]）＋第一百九十八列 +34（OI-20261223-022、OI-20261226-017 git 說明頁不開瀏覽器、舊測試目錄回收、夜間測試換機器的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 102605→102639；[非淨減法輪]）＋第一百九十七列 +744（OI-20261226-007、OI-20261226-012、OI-20261226-013、OI-20261226-016 卡死排隊不擋守護、牆鐘上限改數外呼、孤兒依逐字稿判死活、漏關運轉補關、改名的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 101861→102605；[非淨減法輪]）＋第一百九十六列 +286（OI-20261226-003、OI-20261226-005、OI-20261226-006 守護搶寫不判紅、沒程式可修的自己結案、判定認搬家、成本測試數行數的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 101575→101861；[非淨減法輪]）＋第一百九十五列 +496（OI-20261209-006、OI-20261225-009、OI-20261225-027 容器紅重跑再擋、估算補寫法、試跑紅只放行自己、交接不重複開項的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 101079→101575；[非淨減法輪]）＋第一百九十四列 +3888（OI-20261209-006、OI-20261218-001、OI-20261224-006、OI-20261225-002 守衛證據只認同一種作業系統、備援不多開視窗、哨兵提早醒有上限的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 97191→101079；[非淨減法輪]）＋第一百九十三列 +3279（OI-20261209-006、OI-20261224-013 非綠守衛（每筆非綠都要有附證據的理由，否則擋合入、推送、收工）的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 93912→97191；[非淨減法輪]）＋第一百九十二列 +107（OI-20261209-006、OI-20261225-004 看板自己的守護與接力不蓋掉、不擠掉真 CI的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 93805→93912；[非淨減法輪]）＋第一百九十一列 +607（OI-20261209-006、OI-20261224-014 合入快檢、外部紅逐支重跑、提前重置標記與 effort 參數的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 93198→93805；[非淨減法輪]）＋第一百九十列 +665（OI-20261224-007、OI-20261209-006 CI 看板上線後修兩輪與 Linux 腿逾時修成因的回歸鎖，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 92533→93198；[非淨減法輪]）＋第一百八十九列 +2904（OI-20261209-006 CI 非綠看板整合：新增看板各模組回歸鎖、刪除舊紅燈處置鎖檔，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md；全額歸主軌，名冊列 89629→92533；[非淨減法輪]）＋第一百八十八列 +675（OI-20261208-029、OI-20261217-017、OI-20261224-001、OI-20261223-023 第六批整合收尾：新檔 test_autopilot_nightly_backfill.py 297、_temp_scope.py 25、test_temp_roots.py +207、test_sessionctl_longwait.py +78、test_selfimproving_p7_push.py +32、test_ctxthreshold_census.py +23、test_check_defect_log_crossref.py -1、test_windowsapps_guard_cross_consistency.py +4、test_sessionctl_qv.py +1，加本檔 11019→11028；全額歸主軌，名冊列 88954→89629；[非淨減法輪]）＋第一百八十七列 +513（OI-20261121-003、OI-20261208-018、OI-20261223-014 第五批整合收尾：新檔 test_realverify_coverage_freshness.py 233、test_realverify_wp_rest_cases.py 199、test_tools_lib_package_import_boundary.py +46、test_realverify_se_criteria.py +18、test_openitems_helm.py +6、test_sessionctl_handoff.py +2，加本檔 11010→11019；全額歸主軌，名冊列 88441→88954；[非淨減法輪]）＋第一百八十六列 +474（OI-20261217-003、OI-20261121-003 第四批整合收尾：新檔 test_realverify_se_criteria.py 326、test_realverify_lib.py +90、test_sched_isolation.py +37、test_sessionctl_quotawall_q4.py +11、test_realverify_prd_coverage.py +2，加本檔 11002→11010；全額歸主軌，名冊列 87967→88441；[非淨減法輪]）＋第一百八十五列 +360（OI-20261223-021、OI-20261209-006 第三批整合收尾：test_ciwait_cloudguard.py +249、test_ci_wait.py +47、test_autopilot_push.py +29、test_sessionctl_sentinel_relay.py +15、test_lease_owned_jobs.py +13，加本檔 10995→11002；全額歸主軌，名冊列 87607→87967；[非淨減法輪]）＋第一百八十四列 +89（OI-20261223-016 第二批整合最後收尾：test_openitems_helm.py +16、test_ci_wait.py +31、test_sessionctl_sentinel_relay.py +35，加本檔 10988→10995；全額歸主軌，名冊列 87518→87607；[非淨減法輪]）＋第一百八十三列 +307（OI-20261223-016／017／018 第二批整合收尾：哨兵接手開窗、燒速拆兩量、收窗與真機前置的回歸鎖與 park 面 long 案例下界；全額歸主軌，名冊列 87211→87518；[非淨減法輪]）＋第一百八十二列 +649（OI-20261217-003、OI-20261218-002／013 整合收尾：有界等待鎖、洩漏圍籬歸屬、舊窗與哨兵接力回歸鎖；本檔 10968→10980；全額歸主軌，名冊列 86562→87211；[非淨減法輪]）＋第一百八十一列 +1212（OI-20261218-005／018、OI-20261209-011、OI-20261223-001 整合收尾：紅燈守護上雲、週額度保留段、交棒連續性回歸鎖；本檔 10952→10968；全額歸主軌，名冊列 85350→86562；[非淨減法輪]）＋第一百八十列 +45（OI-20261218-015 舊窗 status=shell 殘留判不閒置根因修復：test_sessionctl_oldwin.py 1358→1395，加本檔自身漂移 +8；全額歸主軌，名冊列 85305→85350；[非淨減法輪]）＋第一百七十九列 +791（OI-20261217-031／20261218-001 紅燈防範完整架構＋OI-20261218-012：test_ciwait_redaudit.py 新檔 541、test_autopilot_cipreflight.py 新檔 155、test_gha_action_versions.py 676→723、test_openitems_drive.py 1507→1531、test_sched_isolation.py 495→504，加本檔自身漂移 +14；全額歸主軌，名冊列 84514→85305；[非淨減法輪]）＋第一百七十八列 +44（OI-20261217-026 舊窗關閉重試排程 leak_fence 放行：test_context_budget_guard.py 16275→16311，加本檔自身漂移 +8；全額歸主軌，名冊列 84470→84514；[非淨減法輪]）＋第一百七十七列 +148（OI-20261217-025／026／027 整合：test_sessionctl_supervise.py 324→431、test_context_budget_guard.py 16264→16275、test_openitems_run_died.py 464→472、test_sessionctl_oldwin.py 1348→1358，加本檔自身漂移 +12；全額歸主軌，名冊列 84322→84470；[非淨減法輪]）＋第一百七十六列 +307（OI-20261217-029 容量紅退避重跑與 main 紅哨 ci_red：test_ciwait_capacity.py 509→739 +230、test_ctxthreshold_watch.py 290→301 +11、test_sessionctl_watch.py 990→1045 +55，加本檔自身漂移 +11；全額歸主軌，名冊列 84015→84322；[非淨減法輪]）＋第一百七十五列 +71（OI-20261217-029 P0 分片彙總剖面鍵取自分片紀錄平台：test_suite_shard.py 877→938 +61，加本檔自身漂移 +10；全額歸主軌，名冊列 83944→84015；[非淨減法輪]）＋第一百七十四列 +41（OI-20261217-017 CT-5 QA 退件修復：test_ctxthreshold_census.py 517→548 +31，加本檔自身漂移 +10；全額歸主軌，名冊列 83903→83944；[非淨減法輪]）＋第一百七十三列 +23（OI-20261217-017 E501 折行與 agentdoc 改 import 命名空間：test_ctxthreshold_census.py 506→517、test_ctxthreshold_agentdoc.py 81→83，加本檔自身漂移 +10；全額歸主軌，名冊列 83880→83903；[非淨減法輪]）＋第一百七十二列 +602（OI-20261217-017 CT-0／CT-3：新增 test_ctxthreshold_census.py 506、test_ctxthreshold_agentdoc.py 81，test_waste_census_keep.py 404→405、test_waste_census_snapshot_v2.py 380→381，加本檔自身漂移 +13；_oi_ci_fake.py +7 為基準過時、本列未再動；全額歸主軌，名冊列 83278→83880；[非淨減法輪]）＋第一百七十一列 +41（OI-20261217-016 ci-arch：test_autopilot_push.py 672→708 +36、test_smoke_ci_sync.py 1699→1695 −4，加本檔自身漂移 +9；全額歸主軌，名冊列 83237→83278；[非淨減法輪]）＋第一百七十列 +821（OI-20261217-017 CT-1／CT-2＋OI-20261217-003 kw_wake：新增 test_ctxthreshold_coeff／resume／watch 三檔 +721、sessionctl 等十檔舊值鎖改新值 +85，加本檔自身漂移 +13、折行 +2；全額歸主軌，名冊列 82416→83237；[非淨減法輪]）＋第一百六十九列 +124（OI-20261217-016 已修復紅 CI 重跑轉綠 ci-heal：test_ciwait_capacity.py 395→509 +114、test_ci_wait.py 841→842 +1，加本檔自身漂移 +9；全額歸主軌，名冊列 82292→82416；[非淨減法輪]）＋第一百六十八列 +10（OI-20261217-003 qw-b2 第二棒：test_sessionctl_qv.py 1700→1701 +1，加本檔自身漂移 +9；全額歸主軌，名冊列 82282→82292；[非淨減法輪]）＋第一百六十七列 +61（OI-20261217-003 TCS-QuotaWall qw-b1 首棒 RV-QW01：test_realverify_lib.py 1045→1089 +44、test_sessionctl_qv.py 1692→1700 +8，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十六列 +550（OI-20261215-002／OI-20261217-001／OI-20261217-002 三支整合單次重釘：test_openitems_helm.py 新檔 +414、test_autopilot_merge.py 1765→1853 +88、test_realverify_prd_coverage.py 669→702 +33、test_windowsapps_guard_cross_consistency.py 2149→2153 +4（helm.py 判準字串登記裸 python 站點），加本檔自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十五列 +54（OI-20261216-003 ci_wait 容量 annotation 解釋 run 級 failure：test_ciwait_capacity.py 350→395 +45，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十四列 +21（OI-20261207-009 RV-WP71 S4U 錯開補量節流：test_realverify_wp71_s4u.py 373→385 +12，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十三列 +56（OI-20261216-010 容器腿紅尾段落檔：test_autopilot_merge_failure_evidence.py 161→208 +47，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十二列 +77（OI-20261216-009 鄰案 RV-WP47 窗格對齊與 window_cap 窗錨定：test_openitems_drive.py 1486→1507 +21、test_realverify_lib.py 998→1045 +47，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十一列 +67（OI-20261216-009／OI-20261207-004 RV-WP72 租約 45→75 分與 RV-WP53 否決世界先觸發：test_realverify_lib.py 985→998 +13、test_sessionctl_oldwin.py 1303→1348 +45，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百六十列 +22（OI-20261216-009 鄰案 RV-WP47／56：test_realverify_se_leases.py 605→619 +14，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十九列 +63（OI-20261207-009 RV-WP71 證據保全：test_realverify_wp71_s4u.py 318→373 +55，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十八列 +27（OI-20261216-008 watch 假 overrun：test_sessionctl_roster.py 980→999 +19，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R214 名冊列承接；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十七列 +109（期 E P2＋θ：RV-WP03／04／05／46 外層案例登記，test_realverify_prd_coverage.py 569→669 +100，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十六列 +13（WP-PD-3 容器腿合入修：test_windowsapps_guard_cross_consistency.py 2145→2149、test_autopilot_merge.py 1764→1765，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十五列 +304（WP-PD-3 容器腿：test_autopilot_merge.py 1468→1764＝+296，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十四列 +110（OI-20261210-001／003：精簡開場專職子代理靜態鎖 test_doc_loc_baseline_freshness_r60.py +58、主線 autopilot smoke 腿修復 test_autopilot_cimap.py +43，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十三列 +16（OI-20261210-019 合入修：test_suite_lock_oi017.py 293→297、test_windowsapps_guard_cross_consistency.py 2141→2145，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十二列 +347（OI-20261210-019：CI 偵測缺口 cimap——新測試檔 test_autopilot_cimap.py 263 行、test_pre_push_dispatcher.py 1430→1510＝+80、test_root_infra_parity.py 465→460＝-5，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十一列 +568（OI-20261210-011：系統檔保護守衛新測試檔 test_system_file_guard.py 559 行，加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百五十列 +139（OI-20261210-008：SI 觀察帳本歸檔機制＋首次歸檔——test_selfimproving_console_obs.py 1464→1595＝+131，加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十九列 +49（OI-20261210-002 續：合入後重跑 11 案分診載具修復——test_realverify_lib.py +37（ParkBackupGraceCarrierTest），加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）；第一百四十八列 +451（OI-20261209-011／013、OI-20261210-002：三支收尾分支合併後單次重釘——OIR 延後判準分級的鎖 test_openitems_deferral_policy.py 新檔、venv 啟動器孫行程輔助與 AST 鎖（_platform_helpers.py +91、test_platform_neutral_paths.py +90）、E2E 批 1 載具修復（test_realverify_lib.py +35）及其餘改到的測試檔，加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十七列 +48（OI-20261209-023：呼叫 handoff.ack 的測試把 oldwin.on_ack 換成空操作並補模組圍籬，免以執行者真 sid sweep 真排程、寫真痕跡：`test_sessionctl_roster.py` +18、`test_sessionctl_handoff.py` +5、`test_sessionctl_handoff_verify.py` +13（回歸鎖），加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十六列 +15（OI-20261209-022 QA 獨立審查 F2：完成通知 text 區塊列與前導空白兩個邊界：`test_sessionctl_oldwin.py` +3，加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十五列 +82（OI-20261209-022：舊窗與名冊認得 user 型完成通知、已結束背景 shell 不再擋舊視窗關閉：`test_sessionctl_oldwin.py` +56、`test_sessionctl_roster.py` +9；合入前修正 `test_temp_roots.py` +5（圍籬測試隔離 runner 圍籬、磁碟機根測試各平台都跑），加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十四列 +308（OI-20261208-029／OI-20261209-012／014：第一波三包整合——暫存根導向、交接積壓指路句誤登記、watch 子代理上下文門檻 70 萬→20 萬）：新檔 `test_temp_roots.py` +158、`test_sessionctl_handoff_check.py` +86、`test_sessionctl_watch.py` +50、`test_autopilot_merge.py` +1，加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；[非淨減法輪]，證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md）＋第一百四十三列 +16（OI-20261209-005：額度圍籬測試隔離真名冊在飛數、不再因主控有背景代理在飛而假紅擋推送：`test_sessionctl_quota_fence.py` +4，加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌）＋第一百四十二列 +22（OI-20261209-005：switchplan 邊界測試以額度縫注入低水位、不再依賴執行當下真實額度：`test_sessionctl_switchplan.py` +10，加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌）＋第一百四十一列 +20（OI-20261209-005：CI 紅閉環合入前修復：`test_autopilot_merge_failure_evidence.py` +46、`test_openitems_gate.py` +16、`test_sessionctl_watch.py` +9、`test_autopilot_childenv.py` +4、`test_pre_push_dispatcher.py` -1、`test_autopilot_merge.py` -66（RealLinuxLegE2ETest 移往 RV-AP-CI06），加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌）＋第一百四十列 +2618（OI-20261209-005：推送後 CI 紅閉環 REQ-AP-CI-02～09 收尾單人窗口：新檔 `test_ciwait_capacity.py` +350、`test_ciwait_failures.py` +225、`test_autopilot_childenv.py` +178、`_ciwait_replay.py` +105、`_oi_ci_fake.py` +70，既有檔 `test_autopilot_merge.py` +395、`test_ci_wait.py` +376、`test_autopilot_push.py` +334、`test_openitems_drive.py` +170、`test_openitems_gate.py` +161、`test_openitems_ledger.py` +119、`test_pre_push_dispatcher.py` +109、`test_root_infra_parity.py` +7，加本檔自身漂移 +19；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十九列 +50（OI-20261208-027／028／033：CI 三紅與舊視窗關閉修復：`test_sessionctl_ackevents.py` +20、`test_sessionctl_oldwin.py` +13、`test_selfimproving_backtest.py` +3，加本檔自身漂移 +14；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十八列 +47（OI-20261208-027：CI 才現形的三個測試平台假設：`_selfimproving_p6_fixtures.py` +17、`test_realverify_lib.py` +14、`test_link_safe_remove.py` +3，加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十七列 +40（OI-20261208-026：重釘草稿前綴長度不多算一列：`test_adr_xplat001_c1c2_lock.py` 新增 repin_prefix_len_after_append 與回歸鎖，自身漂移 +40；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十六列 +73（OI-20261208-024：waste_census 空母體：新增 `test_waste_census_cuts_empty.py` +63、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十五列 +6（OI-20261208-018：解除 wastecensus 越界：套件越界鎖 _BASELINE 刪 3 行存量列（test_tools_lib_package_import_boundary −3）、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十四列 +125（OI-20261208-019：autopilot merge 紅燈保全失敗明細：新增 test_autopilot_merge_failure_evidence +115、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十三列 +28（OI-20261208-014 測試隔離：`test_context_budget_guard.py` +19、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十二列 +212（OI-20261208-017 套件越界鎖：新增 `test_tools_lib_package_import_boundary.py` +202、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十一列 +123（OI-20261208-005 鎖死者接管：`test_autopilot_merge.py` +114、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百三十列 +235（OI-20261208-007／013：第七類停認在飛背景 shell、洩漏圍籬認 park 排程：新增 `test_sessionctl_idlework_shells.py` +224、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十九列 +68（DEF-200-706：C1 派工閘接線，hook 對 quota_gate 傳 rule=：`test_sessionctl_qv.py` +58、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十八列 +298（OI-20261207-017：全機單套互斥 suite_lock＋pre-push 合計 worker 不超核：新增 `test_suite_lock_oi017.py` +287、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十七列 +79（OI-20261207-006：DEF-200-702 block_destructive_git 擋含連結的 git worktree remove：`test_link_safe_remove.py` +69、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十六列 +73（OI-20261207-001：R-4.5.13-6 escalated 重驅動，讓路用盡升級項由 openitems kick 重驅：`test_openitems_drive.py` +63、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十五列 +134（OI-20261208-015：macos-compat-ci 的 tools/tests 一步改 matrix 分片：`test_suite_shard.py` +71、`test_smoke_ci_sync.py` +53、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十四列 +139（DEF-200-706 真實額度洩入測試圍籬：新增 `_quota_fence.py` +34、新增 `test_sessionctl_quota_fence.py` +82、`test_sessionctl_converge.py`／`test_sessionctl_sealhandover.py`／`test_sessionctl_switchexec.py` 各 +4、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十三列 +48（DEF-200-706 OI-20261207-011：Stop 的 WAIT_RESET 推回認 running 的 watch 為保溫持有者：`test_sessionctl_qv.py` +40、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十二列 +51（OI-20261207-010：realverify 沙盒 hook 載具驗存在、linked worktree 退主工作樹直譯器：`test_realverify_lib.py` +47、`test_windowsapps_guard_cross_consistency.py` -6、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十一列 +42（OI-20261207-007：合成測試模組 __pycache__ .pyc 殘留清理：`test_run_root_unittests.py` +34、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第一百二十列 +88（DEF-200-706 QA 修補：watch work 分支單元測試、交接包〈未完成〉自動登記只收頂層條列項、handoff: 人決來源整組形狀鎖：`test_sessionctl_watch.py` +21、`test_openitems_backlog.py` +20、`test_sessionctl_handoff_check.py` +38、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十九列 +307（DEF-200-706 第七類停：OIR work 類積壓、idlework 判準與 keepwarm work 判決：`test_sessionctl_keepwarm.py` +128、新增 `test_openitems_backlog.py` 114、`test_sessionctl_handoff_check.py` +43、`test_openitems_ledger.py` +6、`test_windowsapps_guard_cross_consistency.py` +4、`test_openitems_drive.py` +2、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十八列 +23（DEF-200-705 交接包第 10 欄單一懸空 junction 致整欄量不到，handoff_pad 逐目錄容錯：`test_sessionctl_handoff_check.py` +15、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十七列 +93（DEF-200-703 QA 修補：封存交棒閘與邊界模式脫鉤、保溫停掛前提、記憶化與壞時戳：`test_sessionctl_sealhandover.py` +49、`test_sessionctl_switchexec.py` +30、`test_windowsapps_guard_cross_consistency.py` +4、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十六列 +445（DEF-200-703 封存交棒完成閘，REQ-AS-16／17：新增 `test_sessionctl_sealhandover.py` 384、`test_check_pending_handoff.py` +31、`test_sessionctl_switchexec.py` +10、`test_sessionctl_hooks.py` +10、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十五列 +331（RV-WP71 S4U 無人身分額度取數真排程載具，E2E-WP-71／REQ-WP-108：新增 `test_realverify_wp71_s4u.py` 318、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十四列 +371（P4 無人行程額度取數具名原因與權杖過期恢復，REQ-WP-108 r5.1：新增 `test_quota_unattended_detail_p4.py` 342、`test_openitems_drive.py` +16、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十三列 +667（E2E 基礎修復整合 P1／P3a／P3b，REQ-WP-105／106／109／110：`test_openitems_drive.py` +464、`test_realverify_lib.py` +159、`test_realverify_prd_coverage.py` -18、`test_sessionctl_park_route.py` +23、`test_sessionctl_keepwarm.py` +19、`test_sessionctl_handoff.py` +10、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +10；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十二列 +47（AutoSwitch 測試跨平台正確性：平台與時區改成測試輸入、非 Windows 預設 notify 與本地時區輸出各由斷言釘住：`test_sessionctl_handoff_verify.py` +9、`test_sessionctl_switchexec.py` +6、`test_sessionctl_switchplan.py` +5、`test_waste_census_snapshot_v2.py` +14、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十一列 +42（額度判決同源：park 前置帶逐字稿、watch 閂鎖新派工訊號只計 roster 子代理：`test_sessionctl_qv.py` +20、`test_sessionctl_watch.py` +11、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌）＋第一百一十列 +76（DEF-200-691 交接封存量測 repo 根可注入：封存／重驗改量交接包檔頭記的 repo 根、`--build --repo` 可指向沙盒，三支真行程測試不再依賴本機真 repo 的未推提交數：`_platform_helpers.py` +24（沙盒 git repo 夾具）、`test_sessionctl_handoff_check.py` +39、`test_sessionctl_handoff_verify.py` +2、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11；回歸鎖軌已滿上限、全額歸主軌）＋第一百零九列 +21（land-int 合入全套唯一紅：`test_windowsapps_guard_cross_consistency.py` +10（零守衛裸 python 站點登記 `tools/lib/sessionctl/switchexec.py` 與 `tools/lib/realverify/cases/sessionctl_handoff.py` 兩筆非呼叫顯示用提示字串）、`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11（本列、回歸鎖軌同輪列、名冊列、接鏈列）；回歸鎖軌已滿上限、全額歸主軌）＋第一百零八列 +12（fix-venv-wipe 三修補與 autoswitch-land 整合 squash：兩分支各自重釘的本檔列、名冊、lane 列與接鏈列合併後，`test_adr_xplat001_c1c2_lock.py` 自身漂移 +11、`test_waste_census_snapshot_v2.py` +1（改逐行判定）；回歸鎖軌已滿上限、全額歸主軌）＋第一百零七列 +86（Q-E 額度牆 n_live 與真額度測試圍籬：`_platform_helpers.py` +51（共用圍籬）、`test_sessionctl_park.py` +5、`test_sessionctl_qv.py` +6、`test_sessionctl_switchplan.py` +3、`test_openitems_gate.py` +5、`test_sessionctl_quotawall.py` +3、`test_sessionctl_keepwarm.py`／`watch.py`／`watchlock.py` 各 +2、加本檔自身漂移 +7；回歸鎖軌已滿上限、全額歸主軌）＋第一百零六列 +123（DEF-200-690／691 AutoSwitch 審查修補：`test_realverify_lib.py` +37、`test_sessionctl_hooks.py` +39、`test_sessionctl_park_route.py` +11、`test_sessionctl_switchexec.py` +9、`test_sessionctl_supervise.py` +8、`test_sessionctl_watch.py` +7、`test_check_pending_handoff.py` +3、加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百零五列 +681（DEF-200-691 AutoSwitch AS-3／AS-4 交接完整性與開場重驗：新鎖檔 `test_sessionctl_handoff_check.py` +366、`test_sessionctl_handoff_verify.py` +264、`test_sessionctl_park_route.py` +31、加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌）＋第一百零四列 +363（DEF-200-691 AutoSwitch AS-2 執行面：新鎖檔 `test_sessionctl_switchexec.py` +354、加本檔自身漂移 +9；回歸鎖軌已滿上限、全額歸主軌）＋第一百零三列 +286（DEF-200-690 WP-SUP-G AskUserQuestion 閘：新鎖檔 `test_sessionctl_askgate.py` +227、`test_check_pending_handoff.py` +47、加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌）＋第一百零二列 +377（DEF-200-690 AutoSwitch AS-0b 邊界重放、快照 schema v2 與凍結 fixture：新鎖檔 `test_waste_census_snapshot_v2.py` +365、`test_waste_census_keep.py` +3、加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第一百零一列 +555（DEF-200-691 AutoSwitch AS-1 邊界成本換手決策核心：test_sessionctl_hold／test_sessionctl_premium 新鎖檔、test_sessionctl_switchplan／test_sessionctl_costmodel 增補 C 列矩陣與新三鍵案，加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌；與 WP-SUP-M 合流重釘由收尾單人窗口依實測重算）＋第一百列 +239（DEF-200-690 WP-SUP-M／AS-0a 浪費帳量測口徑：`test_waste_census_supervision.py` +163、`test_waste_census_keep.py` +52、`test_waste_census_ctl.py` +16、加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第九十九列 +178（DEF-200-702 主 .venv 遭 junction 穿透刪除：`test_link_safe_remove.py` +166 真 git＋真連結行為與站點鎖、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌）＋第九十八列 +34（leak_fence 豁免讀主工作樹 OI 帳本：`test_context_budget_guard.py` +25、`test_autopilot_merge.py` +1、加本檔自身漂移 +8；回歸鎖軌已滿上限、全額歸主軌）＋第九十七列 +56（DEF-200-688 補量名額範圍對齊快取家：`test_context_budget_guard.py` +45 名額戳記範圍回歸鎖，加本檔自身漂移 +12；回歸鎖軌申報 0、全額歸主軌）＋第九十六列 +144（DEF-200-685 RV-W6 沙盒連接器賽跑、DEF-200-686 等待口徑與 DEF-200-687 滿載載具——test_realverify_kw8_w6_fixes +115、test_selfimproving_sandbox +2、test_selfimproving_verify +13、加本檔自身漂移 +14；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十五列 +129（DEF-200-682 RV-KW8／RV-W6 案例缺陷修復——test_realverify_kw8_w6_fixes +116、加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十四列 +39（DEF-200-684 合入範圍 stdin 漏 repin 提交——test_autopilot_merge +27、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十三列 +138（DEF-200-681 S4U 補 FA 真寫入驗收案例——test_realverify_sched_acl_owner +125、加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十二列 +78（DEF-200-681 舊哨兵 GC 存取被拒——test_sessionctl_sentgc +65、test_sessionctl_park +1、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十一列 +74（OIR 判讀接 realverify 帳列封印——test_openitems_ledger +55、test_openitems_drive +7、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第九十列 +602（WP-E1：全功能 E2E 覆蓋率機制——test_realverify_prd_coverage +587（含過長行折行）、加本檔自身漂移 +15；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十九列 +94（WP-MERGE-E：合入管線基線空轉修復——test_autopilot_merge +83、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十八列 +84（FLK10：DEF-200-677 root-infra-ci 單 runner 逾時改 ubuntu 分片——test_suite_shard +50、test_root_infra_parity +21、加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十七列 +63（FLK9：DEF-200-670 watch 額度閂鎖同鍵連發——test_sessionctl_watch +51、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十六列 +204（WP-MERGE-D：DEF-200-671～676 合入管線首戰缺陷——test_autopilot_merge +114（主樹根／例行帳本／真行程從 worktree 執行／自證替身同形／載具目錄名）、test_autopilot_push +35、test_autopilot_repin +40、test_quota_env_layers +2、加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十五列 +48（FLK8：DEF-200-669 真載具 E2E 依賴機器本地 .venv、CI 結構上必 skip——test_autopilot_merge +37、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十四列 +25（FLK7：DEF-200-668 run_died 真行程 E2E 殺序競態——test_openitems_run_died +14、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十三列 +1694（WP-MERGE：自動駕駛合入管線，DEF-200-665／666／667——新鎖檔 test_autopilot_hooks 262、merge 756、push 303、repin 247，加 test_quota_env_layers +61、test_windowsapps_guard_bash_parity +39、test_windowsapps_guard_cross_consistency +5、test_check_defect_log_crossref +2，加本檔自身漂移 +19；回歸鎖軌已滿上限、全額歸主軌；主控 sid 4290bf58 核准；證據 CrossPlatform_R218_TestHygiene_Evidence.md M 項）；第八十二列 +28（WP-SW 合入窗口：DEF-200-663／664 修復鎖，test_sessionctl_watch.py +8、test_check_hooks_liveness.py +4、test_dev_start.py +4（效能護欄改倍數）、加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）；第八十一列 +79（WP-SW 第四棒：REQ-CTL-59 連動面 AT-CTL-142～145 補進 test_sessionctl_crashguard.py（+68）加本檔自身漂移（+11）；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）、第八十列 +1630（WP-SW：換帳號接手全自動化與子代理掌控，REQ-CTL-49～59——四支新鎖檔 test_sessionctl_ackevents／crashguard／othersession／sentgc 與 test_stdio_utf8、test_waste_census_ctl、parkprobe、agentbrief、ackhook、oldwin 的 AT 加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md）、第七十九列 +44（FLK5 二次：DEF-200-659 的瞬間探針與 git apply 也吃 2 s 而先逾時——test_selfimproving_verify.py +32（只有被測探針吃 2 s、瞬間步驟改吃寬限）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md K 項）、第七十八列 +45（FLK5：DEF-200-659 逾時砍樹測試的心跳觀測跟 2 s 牆鐘賽跑——test_selfimproving_verify.py +33（砍樹閘門、起得晚的回歸鎖）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md K 項）、第七十七列 +239（WP-CI：DEF-200-658 ci_wait 把 GitHub 排隊逾時取消當真紅——`test_ci_wait.py` +227（排隊逾時分類與重跑上限、真行程重放回歸鎖）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md J 項）、第七十六列 +44（FLK4：DEF-200-657 macOS 上 T① 缺席分支與 stderr 資訊行使兩支測試依宿主平台而紅——`test_sessionctl_qv.py` +32（T① 顯式平台、`--json` 判決只讀 stdout、stderr 尾行回歸鎖一案）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md I 項）、第七十五列 +30（FLK3：DEF-200-656 E2E 子行程 stderr 依 locale 碼頁寫中文致 None——`test_sessionctl_qv.py` +18（子行程強制 UTF-8 環境、回歸鎖一案）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 CrossPlatform_R218_TestHygiene_Evidence.md H 項）、第七十四列 +334（WP-AC：DEF-200-655 換帳號後舊帳號 halt 標記仍生效致唯一判決誤判——`test_sessionctl_qv.py` +322（AcctSwitchTest 十一案與真標記、真 /login 記錄逐字重放）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；規格 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`）、第七十三列 +125（FLK2：DEF-200-654 FRESH 選路交接包以真憑證補量、真讀數汙染模組共用快取——`test_context_budget_guard.py` +113（交接包模組圍籬、兩支 `_run_resume` 類專屬空快取、回歸鎖一類三案）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md`）、第七十二列 +1376（WP-QV 額度唯一權威判決：新鎖檔 `test_sessionctl_qv.py` 與 quota／sessionctl／SI 消費端改接的既有鎖檔同步、加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌；規格 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`）、第七十一列 +44（CLOSE3：DEF-200-651 AT-749-9-2 砍樹前先等到觀測孫行程、DEF-200-652 switch-plan smoke 設定目錄圍到 tmp——`test_selfimproving_p7_push.py` +25（砍樹閘與 hook 晚於牆鐘回歸鎖一案）、`test_sessionctl_switchplan.py` +6 加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md`）、第七十列 +64（FLK1：DEF-200-650 statusline smoke 斷言綁產品 150 ms 牆鐘預算而在並行全套間歇紅——`test_sessionctl_visibility.py` +52（run_statusline 載具只換區段時限、慢機器回歸鎖一案）加本檔自身漂移 +12；回歸鎖軌已滿上限、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md`）、第六十九列 +79（D649：DEF-200-649 leak_fence 真 driver 同時段重排豁免——`test_context_budget_guard.py` +66（LeakFenceTest 三案）加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md`）、第六十八列 +242（HYG1：DEF-200-647／648 測試衛生——`test_worktree_paths.py` +108、`test_run_root_unittests.py` +113、另四支掃描器測試（`test_python_c_percent_shim.py` +3、`test_check_hooks_liveness.py` +2、`test_mac_endurance_r83.py` +1、`test_platform_neutral_paths.py` +1）加本檔自身漂移 +14；回歸鎖軌已滿上限、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md`）、第六十七列 +56（W5FIX：W5 合入後 pre-push 三紅修復——`test_sessionctl_switchplan.py` +27、`test_waste_census_ctl.py` +13（整份檔斷言缺席改 AST 判定、E501 折行）、`test_quota_rush.py` +2（站點釘表）加本檔自身漂移；回歸鎖軌已滿上限、全額歸主軌）、第六十六列 +1040（W5：換手決策表與 M-C 量測——新鎖檔 `test_sessionctl_switchplan.py` 697（決策表逐列向量、≥500 向量與現行三閘＋F4 一致、pending 作廢矩陣與閂鎖解耦、封存閘觸發條件不變的負向）與 `test_waste_census_ctl.py` 326（M-W1 雙口徑、M-C1～M-C6、決策重放表）加本檔自身漂移 +17；回歸鎖軌已滿上限、全額歸主軌）、第六十五列 +141（CLOSE2：W11b 後半 --pace 印 QUOTAWALL_PLAN 行——新鎖檔 `test_pace_quotawall_line_w11b2.py` 127 加本檔自身漂移 +14；回歸鎖軌已滿上限、全額歸主軌；查證 `_ps_engine.py` 無漂移）、第六十四列 +660（W6：park 等待期間額度提前恢復到點——新鎖檔 `test_sessionctl_parkprobe.py` 647（提前恢復判準、前置、負控與到點子行程契約）加本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）、第六十三列 +45（W20-FIX6：CI 6b043a7b 的 skip 天花板與 Windows handoff spawn 測試修正——`test_sched_isolation.py` +27（三支 E2E 改各平台真跑）、`test_sessionctl_handoff.py` +5（pid 建立時刻決定性補丁）、本檔自身漂移 +13；回歸鎖軌已滿上限、全額歸主軌）、第六十二列 +106（W11b 短窗判準自 quota_messages 抽出（LOC）的新鎖檔 `test_quota_short_window_w11b.py` 69 與 FIX5 跨平台測試修正——`test_se_s3_sites.py` +13、`test_openitems_run_died.py` +3、`test_sessionctl_keepwarm.py` +3、`test_sandbox_scope.py` +2、`test_sessionctl_park.py` +2，加本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md`）、第六十一列 +28（DEF-200-645 修復：測試沙箱把交接包與痕跡居所圍進暫存的防回歸鎖——既有 `test_model_roles.py` +16 與本檔自身漂移 +12；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md`）、第六十列 +9706（R218 本批收尾單人窗口：額度牆續航、背景代理掌控、副作用隔離與真機驗證家族的回歸鎖——新鎖檔 `test_sessionctl_quotawall.py`、`test_sessionctl_keepwarm_q2.py`、`test_sessionctl_park_q3.py`、`test_sessionctl_control.py`、`test_se_s3_sites.py`、`test_realverify_se_locks.py` 等與既有測試檔的回歸鎖，E501 折行與本檔自身漂移；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md`）、第五十九列 +467（R218-B 副作用隔離 S2：新鎖檔 `test_sched_isolation.py`＋本檔自身漂移，DEF-200-632）、第五十八列 +231（R218-B 副作用隔離 S5：新鎖檔 `test_realverify_leases.py`＋本檔自身漂移）、第五十七列 +608（R218-B 副作用隔離 S1：新鎖檔 `test_sandbox_scope.py`＋tools/tests 掃描面下限重釘＋本檔自身漂移，DEF-200-632）；第五十六列 +4348（R217 工作推進軸期 A 收尾單人窗口：既有 `test_realverify_lib.py`、`test_sessionctl_roster.py`、`test_sessionctl_watch.py`、`test_sessionctl_keepwarm.py`、`test_waste_census_metrics.py`（併入 A7 量測鎖）、`test_sessionctl_hooks.py` 的回歸鎖，新鎖檔 `test_openitems_*.py` 五支與 `test_sessionctl_oldwin.py`，E501 折行與本檔自身漂移（含接鏈列）；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R217_WorkProgress_Closure_Evidence.md`）＋第五十五列 +74（監督／保溫的正常結果不得呈現成錯誤，DEF-200-622／623：既有 `test_sessionctl_watch.py` +32、`test_sessionctl_hooks.py` +24、`test_sessionctl_longwait.py` +6、`test_sessionctl_keepwarm.py` +4、本檔自身漂移 +8；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md`）＋第五十四列 +180（複審 P3 三條收尾，DEF-200-619～621：既有 `test_sessionctl_seal.py` +13、`test_sessionctl_handoff.py` +18、`test_sessionctl_keepwarm.py` +4、`test_context_budget_guard.py` +32、`test_realverify_lib.py` +103、本檔自身漂移 +10；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md`）＋第五十三列 +172（QA 退件：同 session 自續跑不算交棒，DEF-200-617／618：既有 `test_sessionctl_seal.py` +70、`test_sessionctl_handoff.py` +35、`test_sessionctl_keepwarm.py` +30、`test_sessionctl_converge.py` +25、`test_sessionctl_park_route.py` +3、本檔自身漂移 +9；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md`）＋第五十二列 +631（換 session 成本模型 park 到點選路與量測端，DEF-200-616：新鎖檔 `test_sessionctl_park_route.py` 248、`test_waste_census_keep.py` 348，既有 `test_context_budget_guard.py` +24（閂鎖鍵時鐘回歸）、本檔自身漂移 +11；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md`）＋第五十一列 +1523（換 session 依快取成本、主控保溫與子代理分段等待的回歸鎖，DEF-200-612～615：新鎖檔 	est_sessionctl_costmodel.py 158、	est_sessionctl_keepwarm.py 460、	est_sessionctl_longwait.py 318、	est_realverify_lib.py 227，既有 	est_sessionctl_watch.py +113、_hooks.py +59、_handoff.py +45、_forward.py +41、_switch.py +29、_cachegate.py +24、_roster.py +36、_supervise.py +16、_converge.py −30、	est_windowsapps_guard_cross_consistency.py +10、	est_context_budget_guard.py +1、E501 折行＋鎖檔自身 +16）＋第五十列 +10（DEF-200-610：AT-217-1-1 改量主行程 CPU 秒數）＋第四十九列 +65（DEF-200-609：冷窗轉送前置排除 SI 巡邏寫入）＋第四十八列 +16（DEF-200-608：負載平衡測試的牆鐘門檻在 pre-push 滿載時翻紅，改判兩支慢模組執行時段重疊，`test_run_root_unittests.py` +10＋鎖檔自身 +6）＋第四十七列 +20（DEF-200-607 收尾：watch 測試寫額度快取＝寫端，補模組級圍籬並登記為第七支寫端、E501 折行，`test_sessionctl_watch.py` +11、`test_run_root_unittests.py` +1＋鎖檔自身 +8）＋第四十六列 +27（DEF-200-606 E-TS-1：名冊認 harness 的 TaskStop killed 通知，`test_sessionctl_roster.py` +20＋鎖檔自身 +7）＋第四十五列 +15（nightly 2026-11-17 暴露的測試不密閉：watch CLI 測試改為隔離額度快取預種低水位讀數，`test_sessionctl_watch.py` +8＋鎖檔自身 +7）＋第四十四列 +1841（背景子代理監督、封存、轉送與半路停工的回歸鎖，DEF-200-597～605，追加為獨立列：新鎖檔 `test_sessionctl_seal.py` 304、`test_sessionctl_watch.py` 332、`test_sessionctl_supervise.py` 279、`test_sessionctl_forward.py` 327、`test_waste_census_supervision.py` 170，既有 `test_check_pending_handoff.py` +133、`test_sessionctl_converge.py` +115、`test_sessionctl_handoff.py` +35、`test_waste_census_metrics.py` +33、`test_sessionctl_hooks.py` +16、`test_sessionctl_roster.py` +8、`test_check_hooks_liveness.py` +3、跨檔鎖重釘站點與 E501 折行漂移、本檔自身漂移 +22；回歸鎖軌申報 0、全額歸主軌；證據 `docs/03_testing/contracts/TCS-SessionCtl-20261113.md`）、第四十三列 +1211（額度自願停工續航 park 的回歸鎖，DEF-200-594～596，含全套進度落檔測試與未達門檻帶 why 停工的 AT-PK-46b，追加為獨立列：新鎖檔 `test_sessionctl_park.py` 985、`test_waste_census_metrics.py` +100、`test_sessionctl_hooks.py` +48、`test_check_pending_handoff.py` +30、`test_run_root_unittests.py` +21、`test_sessionctl_converge.py` +4、既有名冊登記新檔 `test_windowsapps_guard_cross_consistency.py` +4 與 `test_quota_rush.py` +3、本檔自身漂移 +16；回歸鎖軌申報 0、全額歸主軌；證據 `docs/03_testing/contracts/TCS-SessionPark-20261116.md`）、第四十二列 +42（DEF-AC-041：read profile 放行 Bridge safe.directory 三變數恰合形態的測試，追加為獨立列：`test_selfimproving_p7_push.py` +31、本檔自身漂移 +11；回歸鎖軌申報 0、全額歸主軌；證據 `AgentConsole/docs/04_planning/Implementation_Plan.md` 的 DEF-AC-041）、第四十一列 +838（tools/tests 跨機分片的回歸鎖，DEF-200-593，含兩份獨立審查條件的修正，追加為獨立列：新鎖檔 `test_suite_shard.py` 756，既有 `test_smoke_ci_sync.py` +59、`test_platform_neutral_paths.py` +2（tools 樹下限重釘）、`test_selfimproving_p7_push.py` +5（E_8 改假時鐘）、本檔自身漂移 +16；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/AutoSDD_Defect_Log.md` 的 DEF-200-593）、第四十列 +365（額度閘三缺陷修復回歸鎖，DEF-200-590／591／592，追加為獨立列：新鎖檔 `test_ci_paths_cover_root_consumers.py` 222，既有 `test_context_budget_guard.py` +46、`test_quota_rush.py` +62、`test_tlc_runner_timeout.py` +21（時序偶發修復）、本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌；證據 `docs/06_quality/AutoSDD_Defect_Log.md` 的 DEF-200-590／591／592）、第三十九列 +48（獨立 QA 存活突變補測，追加為獨立列：`test_sessionctl_cachegate.py` +25、`test_quota_pace_floor.py` +8、本檔自身漂移 +15；回歸鎖軌申報 0、全額歸主軌；證據 `docs/03_testing/contracts/TCS-TokenWaste-20261114.md`）、第三十八列 +1122（額度配速：窗內配速床、趕工戳記，DEF-200-589，追加為獨立列：新鎖檔 `test_quota_pace_floor.py` 330、`test_quota_rush.py` 415，既有 `test_quota_policy.py` +314、`test_platform_neutral_paths.py` +2、`test_sessionctl_converge.py` +36、`test_sessionctl_hooks.py` +8、本檔自身漂移 +17；回歸鎖軌申報 0、全額歸主軌；證據 `docs/03_testing/contracts/TCS-TokenWaste-20261114.md`）、第三十七列 +1178（Token 浪費：續棒冷熱閘、收斂閘、回合結束推回、pre-push 快層先行、浪費帳探針，DEF-200-587，追加為獨立列：新鎖檔 `test_sessionctl_converge.py` 368、`test_waste_census_metrics.py` 303、`test_sessionctl_cachegate.py` 243，既有 `test_sessionctl_hooks.py` +120、`test_pre_push_dispatcher.py` +117、`test_check_hooks_liveness.py` +2、`test_sessionctl_switch.py` +1、`test_ci_wait.py` +4、本檔自身漂移 +20；回歸鎖軌申報 0、全額歸主軌；證據 `docs/03_testing/contracts/TCS-TokenWaste-20261114.md`）、第三十六列 +317（ciwait 等待工具與鐵律六判準⑤，DEF-200-586，追加為獨立列：新鎖檔 `test_ci_wait.py` 234、`test_block_destructive_git_r83.py` +72、本檔自身漂移 +11；回歸鎖軌申報 0、全額歸主軌）、第三十五列 +2237（sessionctl 第二段：新鎖檔 `test_sessionctl_handoff.py` 1097、`test_sessionctl_roster.py` 662、`test_sessionctl_hooks.py` 331、`test_sessionctl_modelmix.py` 94，`test_context_budget_guard.py` +18、`test_check_hooks_liveness.py` +4、`test_bash_probe_spec_contract.py` +3、`test_selfimproving_schedule_advance.py` +1、`test_windowsapps_guard_cross_consistency.py` +5、`test_quota_reconcile_gap.py` +1、本檔自身漂移 +21；回歸鎖軌申報 0、全額歸主軌）、第三十四列 +81（CI 根因修復與獨立 QA 缺口補測：`test_selfimproving_p7_push.py` +24、`test_sessionctl_switch.py` +43、本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌）、第三十三列 +699（sessionctl 第一段與第一波推送守門跨平台修復：新鎖檔 `test_sessionctl_switch.py` 519、`test_context_budget_guard.py` +120、`test_selfimproving_p7_push.py` +45、本檔自身漂移 +15；回歸鎖軌申報 0、全額歸主軌）、第三十二列 +258（SelfImproving P7 收斂輪 TCS-P7 勘誤 E-65～E-71：網址限定 http 鍵、送出前復驗 repo 狀態、單點斷言補強，`test_selfimproving_p7_push.py` +245、本檔自身漂移 +13；回歸鎖軌申報 0、全額歸主軌）、第三十一列 +474（SelfImproving P7 安全複審 R3 修復 TCS-P7 勘誤 E-53～E-62：替換物件與 repo 狀態偵測、git 子行程環境允許清單、credential.*／filter.*／屬性來源納管、絕對路徑 git 結構鎖，`test_selfimproving_p7_push.py` +438、夾具與既有 SI 測試檔同步漂移 +17、本檔自身漂移 +15；回歸鎖軌申報 0、全額歸主軌）、第三十列 +123（SelfImproving P7 勘誤 E-48～E-52 對號：git 設定甲乙丙三類鍵、乙類鍵 arm 時記錄 config_pins、正控 AT-749-5-9 與負控 AT-749-5-E-9，`test_selfimproving_p7_push.py` +104、`test_selfimproving_p7_report.py` +5、本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌）、第二十九列 +1036（SelfImproving P7 資安複審與 SCG-4 修復收尾 TCS-P7 勘誤三 E-29～E-47：補齊 31 條新 AT、突變判別測試與夾具綁定事件雜湊，`test_selfimproving_p7_push.py` +915、`test_selfimproving_p7_report.py` +44、`test_selfimproving_p7_memory.py` +25、`_selfimproving_p7_fixtures.py` +38、本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌）、第二十八列 +961（SelfImproving P7 資安審查修復收尾 TCS-P7 勘誤三：補齊 26 條新 AT、能力登記 78→79 等同步站點，`test_selfimproving_p7_push.py` +923、本檔自身漂移 +14；回歸鎖軌申報 0、全額歸主軌）、第一列 +449、第二列 +424、第三列 +7731（SelfImproving P2 第二段，回歸鎖軌申報 0）、第四列 +24（P2 收尾單人窗口：ruff／E501 存量行修、QA 複審 R2 一格拆行、R214 名冊列與名冊上限 5→6 的可見上修、本檔自身漂移）、第五列 +110（P2 收尾修復棒一：AT-240-2-E-3 的 CLI 16 格抽樣與 OBS-SI-261 的 export 測試，`test_selfimproving_events_p2.py` +98、本檔自身漂移 +12）、第六列 +371（SCG-4 一審修復棒二：D-01～D-10 修復與 verify --json 拒收 JSON 化，七支測試檔 +358、本檔自身漂移 +13）、第七列 +8（push 後收斂：AT-235-1-E-2 (c) 執行緒競態子案改 ThreadPoolExecutor 使例外可見，`test_selfimproving_console_obs.py` −3、本檔自身漂移 +11）、第八列 +3793（SelfImproving P3 實作＋SCG-4 修復棒：TCS Stage-2 digest f7150d4a…、QA 一審 FAIL→修復棒→二審 PASS；新鎖檔 `_selfimproving_p3_fixtures.py` +518、`test_selfimproving_measure.py` +746、`test_selfimproving_measure_verb.py` +551、`test_selfimproving_measure_probe.py` +514、`test_selfimproving_capacity_retire.py` +621、`test_selfimproving_p3_meta.py` +423，既有 SI 測試 R134 同步站點 `test_selfimproving_console_obs.py` +219、`test_selfimproving_capability.py` +121、`_selfimproving_fixtures.py` +20、`test_selfimproving_export_status.py` +4、`test_selfimproving_props.py` +4、`test_selfimproving_check.py` +2、`test_selfimproving_events.py` +2、`test_selfimproving_p2_meta.py` +2，本檔自身漂移 +25（本列、回歸鎖軌同輪列、名冊列、接鏈列）、`test_platform_neutral_paths.py` 重釘註解 +4、`test_smoke_ci_sync.py` CI 步驟登記 +17（windows-compat-ci 舊直譯器兩步）；證據檔 SCG4-REVIEW-SelfImproving-P3-20261024.md）、第九列 +62（SelfImproving 收尾單人窗口 2026-10-25：完備性稽核 G-01／G-02／G-06／G-12 修法，P2 TCS 勘誤三；`test_selfimproving_sandbox.py` +28（G-06 回歸鎖 test_d20、跨磁碟機 test_d21）、`test_selfimproving_decide.py` +5（AT-212-1-E-2 sdk-no-origin、AT-212-4-E-1 區塊清單對照）、`test_selfimproving_verify.py` +13（夾具改提案者判準、跨磁碟機 test_d22；P2 TCS 勘誤四），本檔自身漂移 +16（本列、回歸鎖軌同輪列、名冊列、接鏈列）；證據檔 SCG4-REVIEW-SelfImprovingDecide-P2b-20261024.md〈真機驗證結果〉）、第十列 +221（掌舵者 2026-10-26 T1 收尾單人窗口：問題三「開場偵測機械化」與問題五「帳本歸零」的根層修法；`test_session_brief.py` +180（SiStatusLineTest 十二格與 setUpModule 替身隔離）、`test_selfimproving_check.py` +19（Git creationflags 鎖）、`test_run_root_unittests.py` +12（OBS-SI-208 失敗明細目錄隔離鎖）、`test_doc_loc_baseline_freshness_r60.py` −7（OBS-SI-206 表③標頭前提及不算鎖 +11，四段方法 WHY 搬至 CrossPlatform_Guard_Line_History.md −18 以抵銷分桶棘輪 prose 桶成長）、本檔自身漂移 +21（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 12663→12884）；證據＝commit 7498133d／9793ac23 與 docs/06_quality/SelfImproving_Observation_Ledger.md 的 OBS-SI-206／208 列）、第十一列 +2336（議題中心階段一＋二 2026-10-27 收尾單人窗口：兩支新測試檔入基準表 `test_selfimproving_issues.py` 1985、`test_selfimproving_issuemap.py` 173（PRD Issue_Center_PRD.md v1.0、TCS-IssueCenter-20261027；SCG-4 一審 FAIL→修復棒補斷言→二審 PASS）、同步鎖 `test_selfimproving_export_status.py` +156（匯出形狀釘與 PYTHONHASHSEED 差分）、`test_selfimproving_capability.py` +3（CAPABILITY 51 鍵）、本檔自身漂移 +19（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 12884→15220）；證據＝docs/06_quality/SCG4-REVIEW-IssueCenter-20261027.md 與 docs/06_quality/RTM-IssueCenter-20261027.md）、第十二列 +563（帳本改 DB P0 收尾單人窗口 2026-10-31：新測試檔入基準表 `test_selfimproving_ledgerdb_p0.py` 550（TCS-SelfImprovingLedgerDb-P0 Stage-2 已凍結、十二份規格階段文件已先行 commit；DT 全集＝文件結構謂詞與判準函式自證）、本檔自身漂移 +13（本列、名冊句、接鏈列）；回歸鎖軌不申報（TCS §5.9 #3）、全額歸主軌（R214 名冊列精確淨額 15220→15783）；證據＝docs/06_quality/SelfImproving_LedgerDb_P0_Baseline.md）、第十三列 +197（無人續跑扇出被 harness 停掉 2026-10-31（DEF-200-574／575）：`test_context_budget_guard.py` +83（PrintModeBgCeilingTest 六條：spawn 環境注入上限、三上界方向鎖、planner timeout／env 同源 AST、stderr 標記、prompt 預算句、stop_reason 點名；ProbeOpenness setUp／_probe 自釘＋hermetic 案）、`test_run_root_unittests.py` +62（UnattendedPostureFenceTest 五條：剝鍵／還原／例外還原／AST 接線／fixtures _STRIP）、`test_mac_endurance_r83.py` +4（牆鐘同源參照）、`_selfimproving_fixtures.py` +1（_STRIP 加鍵）、`test_selfimproving_ledgerdb_p0.py` +26（P0 SCG-4 一審 F-06／F-07：生效階段值域、案文檢查器反例）、本檔自身漂移 +21（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 15783→15980）；證據＝docs/04_planning/ADR/ADR-XPLAT-004-token-endurance-protocol.md §2.12 與帳本 DEF-200-574／575）、第十四列 +228（收尾常態規則的機械物 2026-11-01：新 Stop 守衛 `check_pending_handoff.py` 的鎖檔 `test_check_pending_handoff.py` 206 入基準表、`test_check_hooks_liveness.py` +3（登記基準一格）、本檔自身漂移 +19（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 15980→16208）；證據＝根 CLAUDE.md〈收尾常態規則〉與 .claude/hooks/check_pending_handoff.py 檔頭立案段）、第十五列 +3541（SelfImproving P4 自動演化排程實作收尾 2026-11-09：新鎖檔 `test_selfimproving_schedule_model.py` 603、`test_selfimproving_schedule_gate.py` 1160、`test_selfimproving_schedule_patrol.py` 678、`test_selfimproving_schedule_advance.py` 655 與夾具 `_selfimproving_p4_fixtures.py` 312 入基準表（105 個 AT 全集）、`test_install_windows_nightly.py` +50（三層鎖逐任務）、`test_selfimproving_capability.py` +27、`test_selfimproving_check.py` +11、`test_selfimproving_console_obs.py` +1、`test_selfimproving_issues.py` +1、`test_platform_neutral_paths.py` +2（掃描面下限重釘註解），加本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句、基準表新列）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 16208→19749）；證據＝docs/06_quality/SCG0-REVIEW-SelfImprovingSchedule-20261109.md 與 TCS-SelfImproving-P4-20261109 §7.1 D-IMP-1～6）、第十六列 +50（SelfImproving P4 收尾單人窗口 2026-11-09 根層全套實跑：P4 新增面與既有護欄鎖互撞的修法 D-IMP-7 與 SCG-4 一審 B-1 夾具修法 D-IMP-8，TCS-SelfImproving-P4-20261109 §7.1——逐檔清單即本行：`_selfimproving_p4_fixtures.py` +5（STUB 常數，三處 `/stub/claude` 字面改引用）、`test_selfimproving_schedule_gate.py` +4（AT-436-4-2 改巡邏 Action `-Argument` 逐旗標判在場）、`test_selfimproving_schedule_patrol.py` +1（`communicate` 缺席改逐行判定、註解行放行）、`test_selfimproving_schedule_advance.py` +4（AT-439-1-1 夾具五份稽核檔 audit_ref 遞減、time 遞增，殺掉「排序鍵只看 audit_ref」突變）、`test_windowsapps_guard_cross_consistency.py` +6（`_ZERO_GUARD_BARE_PY_SITES` 登記 `schedarm.py` 的 venv 路徑片段）、`test_check_script_parity.py` +4（AC 釘選 47→48 與 WHY；`_SINGLE_SIDED_EXEMPT` 加 `tools/si_patrol_tick.ps1` tier3、`_TIER34_FLOOR` 10→11 為生產碼不計入護欄層）、本檔自身漂移 +26（Scan-H 凍結對 AC 47→48 註解、本列、回歸鎖軌同輪列、接鏈列、名冊句）；`test_check_hooks_liveness.py` 改認三支 Action 與 `test_selfimproving_schedule_advance.py` 改逐行判定皆淨 ±0；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 19749→19799）；分桶 prose 5253／guard_self 3353 實測未動）、第十七列 +67（SelfImproving P4 OS 任務真機首跳 2026-11-09 的修法，TCS-SelfImproving-P4-20261109 §7.1 D-IMP-9——逐檔清單即本行：`test_selfimproving_schedule_patrol.py` +16（`test_D_IMP_9_real_verbs_find_the_entry_whatever_the_path_order`：tools/lib 在前的路徑序重現每心跳入帳 AttributeError）、`test_selfimproving_schedule_advance.py` +16（`test_D_IMP_9_m_class_asks_for_memory_dir_only_when_a_step_is_pending`：已晉升無待回滾的 M 類不得每心跳要人給 --memory-dir）、`test_selfimproving_schedule_gate.py` +7（AT-436-4-3：假 python 印中文、載具複本主控台字碼頁 437、tick.log 須原樣保留）、`test_install_windows_nightly.py` +11（`test_fresh_install_reads_as_neither_drift_nor_stale`：匯出 XML 省略的選填元素取結構預設、never_ran 的 1999 哨兵不算 stale）、本檔自身漂移 +17（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 19799→19866））、第十八列 +20（議題中心效能 AT 的 2 秒估計量改為子行程自己的 CPU 秒數 2026-11-09，TCS-IssueCenter-20261027 勘誤五 5-1——逐檔清單即本行：`test_selfimproving_issues.py` +6（`_CPU_WRAP` 包裝在 `runpy.run_path` 跑入口前後取 `time.process_time()`、`TestPerformanceAndEncoding.timed_export` 讀 stderr 末行 `CPU=`；移除不再使用的 `import time`）、本檔自身漂移 +14（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 19866→19886）；證據＝OBS-SI-371）、第十九列 +1446（SelfImproving P5 頂尖專家四問審視實作 2026-11-10，TCS-SelfImproving-P5-20261110——逐檔清單即本行：新鎖檔 `test_selfimproving_fourq_model.py` +549、`test_selfimproving_fourq_gate.py` +699 與夾具 `_selfimproving_p5_fixtures.py` +172 入基準表，既有同步站點漂移 `_selfimproving_fixtures.py` +3、`test_selfimproving_capability.py` +2、`test_selfimproving_check.py` +1、`test_selfimproving_export_status.py` +1、`test_selfimproving_p2_meta.py` +1，本檔自身漂移 +18（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 19886→21332）；證據＝TCS-SelfImproving-P5-20261110 與 CrossPlatform_R145_Scan_Findings.md）、第二十列 +63（SelfImproving P4 真機缺陷 2026-11-10，TCS-P4 D-IMP-11：巡邏器無人時額度帶量不到，改以 sched.measured_state 補量——逐檔清單即本行：`test_selfimproving_schedule_model.py` +32、`test_selfimproving_schedule_patrol.py` +17 回歸測試，本檔自身漂移 +14（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 21332→21395）；證據＝CrossPlatform_R145_Scan_Findings.md）、第二十一列 +66（首個真實無人運轉 RUN-SI-006 揭露的研究來源副本修正 2026-11-10，TCS-P4 D-IMP-12，以及 AT-445-1-1 常駐不變式，TCS-P5 勘誤十一——逐檔清單即本行：`test_selfimproving_schedule_patrol.py` +43、`_selfimproving_p4_fixtures.py` +7、`test_selfimproving_fourq_gate.py` +1，本檔自身漂移 +15（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 21395→21461）；證據＝CrossPlatform_R145_Scan_Findings.md）、第二十二列 +2084（P6 研究來源單一化與歷史缺陷反事實回測，TCS-P6——逐檔清單即本行：新增 `_selfimproving_p6_fixtures.py` 687、`test_selfimproving_registry.py` 891、`test_selfimproving_netfetch.py` 571、`test_selfimproving_backtest.py` 802 入基準表，`test_selfimproving_research_scan.py` −984（研究來源測試搬出），`test_selfimproving_schedule_gate.py` +35、`test_selfimproving_fourq_gate.py` +27、`test_selfimproving_capability.py` +9、`test_selfimproving_events.py` +7、`test_selfimproving_events_p2.py` +5、`test_selfimproving_p3_meta.py` +5、`test_selfimproving_sandbox.py` +4、`test_selfimproving_export_status.py` +3、`test_selfimproving_p2_meta.py` +3，本檔自身漂移 +19（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 21461→23545）；證據＝CrossPlatform_R145_Scan_Findings.md）、第二十三列 +43（SCG-4 一審 P2 修正：expand 非 UTF-8 拒收新 AT、範圍守衛允許集合補同步站點與重釘檔——逐檔清單即本行：`test_selfimproving_netfetch.py` +26、`test_selfimproving_backtest.py` +4，本檔自身漂移 +13（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 23545→23588）；證據＝TCS-SelfImproving-P6-20261110.md 與 CrossPlatform_R145_Scan_Findings.md）、第二十四列 +22（推送閘門 ruff 修正：P6 新檔 import 排序（I001）、未用 import（F401）、fetch.py 文件字串折行；行數漂移——逐檔清單即本行：`test_selfimproving_registry.py` +10、`test_selfimproving_netfetch.py` −1，本檔自身漂移 +13（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 23588→23610）；證據＝TCS-SelfImproving-P6-20261110.md 與 CrossPlatform_R145_Scan_Findings.md）、第二十五列 +25（OBS-SI-383／382 修正：回測稽核排除 harness 回報工具、範本補 400 字元上限——逐檔清單即本行：`test_selfimproving_backtest.py` +13，本檔自身漂移 +12（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 23610→23635）；證據＝TCS-SelfImproving-P6-20261110.md 勘誤 E-8）、第二十六列 +62（OBS-SI-384 修正：回測收尾判準認交卷 tool_result、交卷不計讀取、Read 錯鍵取 path——逐檔清單即本行：`test_selfimproving_backtest.py` +49，本檔自身漂移 +13（本列、回歸鎖軌同輪列、接鏈列、名冊句）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 23635→23697）；證據＝TCS-SelfImproving-P6-20261110.md 勘誤 E-9）、第二十七列 +4161（SelfImproving P7 核准流程 UI 化第一波收尾，TCS-P7：新增 `_selfimproving_p7_fixtures.py` 與 `test_selfimproving_p7_report.py`／`_memory.py`／`_push.py` 入基準表，既有 SI 測試檔的同步站點漂移，本檔自身漂移 +19（本列、回歸鎖軌同輪列、接鏈列、名冊句、基準表新增四列）；回歸鎖軌申報 0、全額歸主軌（R214 名冊列精確淨額 23697→27858）；證據＝TCS-SelfImproving-P7-20261111.md）；回歸鎖軌申報 309、主軌 12663＞515 走一次性例外名冊 R214 列（款(10)，精確淨額 12663；主控依凍結常態規則裁定），款(11) 連升第 1 輪；R213 名冊列使連升歸零）——哨兵自願停機後不續跑三根因（DEF-200-560～562）：`tools/tests/test_context_budget_guard.py` +199（新 class HarnessUsageLimitSignalsTest（含 release 續接訊號三條）、白名單 pin 6→7 格、四處夾具改對話 timestamp）、`test_wake_chain_halt_r278.py` +185（ConversationActivityReplayTest、PaceReportSaysTheEscapeHatchesTest）、`test_session_brief.py` +43（EscapeHatchNoteTest）、`test_sentinel_tick_e2e_r145.py` +2（夾具記錄補 timestamp），加本檔自身漂移 +20（本列、回歸鎖軌同輪列、到期兌現列 (214, 515) 並重新武裝 216／514、_PHASE2_REVIEW_LOG 新列、接鏈列）。逐檔清單即本行；證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。第二列 +422：哨兵雙駕駛（DEF-200-564／565，RC-D／RC-E）回歸鎖＋QA 修復棒二（D5 錨點、tick 近期窗接線、D9 兩目錄分離）——逐檔清單即本行：`tools/tests/test_context_budget_guard.py` +358（續接記錄判準、單一活性判準與鏈頭、真值表 ⓪ 格、`_run_resume` 兩道閘與錨、任務書 §3 填入、hook／CLI 任務書同目錄鎖）、`test_sentinel_tick_e2e_r145.py` +56（真 tick 的另一駕駛與限額記錄負控），加本檔自身漂移 +8（本列、回歸鎖軌同輪列、接鏈列）；回歸鎖軌申報至軌上限 309、餘額歸主軌（超額 47 不調任何上限常數，由主控收尾單人窗口走 `_REPIN_APPROVED_ROUND_OVERAGE`）；證據檔〈八〉。
