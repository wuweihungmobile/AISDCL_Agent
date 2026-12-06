# TCS-AutoSwitch-20261205：自動換 session（邊界成本換手）與背景代理在飛時的 AskUserQuestion 閘——需求＋驗收合一

> 落檔：`docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`。角色：SD（AISDLC 最小文件集；不另立 DES，設計全文＝`docs/04_planning/ADR/ADR-XPLAT-004-token-endurance-protocol.md` §2.20（換手）與 §2.21（AskUserQuestion 閘））。上游需求＝PRD v2.1 修訂表 v2.1.32 列與 §16.6 2026-12-05 列。
> 方案來源（Architect 報告，會話暫存檔，不入庫）：Q4＝`arch_sw_report.md`（ARCH-SW，邊界成本換手 C 列）、Q3＝`arch_sup_report.md`（ARCH-SUP）。兩份與主控代決有矛盾處以主控代決為準，註記在對應 ADR 節。
> 前綴：`REQ-AS-`（換手）、`REQ-SUP-`（AskUserQuestion 閘與量測口徑）、`E2E-AS-`、`E2E-SUP-`（真機）。單元／整合測試（`AT-AS-*`、`AT-SUP-*`）由實作棒依 REQ 逐條配，不在本檔列舉；**本檔只釘 E2E**。
> 🔴 掌舵者 2026-11-18／2026-11-22：每個功能都要有真機 E2E（真 `claude -p`／真 hook／真排程／真逐字稿重放；單元測試不算）。做不到者在「載具」欄標「不可達＋備援」並寫備援，不得留空。真機結果入 `docs/06_quality/RealVerify_Result_Ledger.md`（`python tools/realverify.py`；新家族 `autoswitch`、案例 `RV-AS01～`、`RV-SUP01～`）；未入帳＝未結。
> 載具共通：沙盒專案掛 repo 真守衛，副作用由 `se_gate` 隔離（DEF-200-575／RealVerify 慣例）；`claude -p --model haiku`；沙盒 env 設 `ENABLE_CLAUDEAI_MCP_SERVERS=false`（DEF-200-685）。下修門檻讓小上下文也能觸發：`AUTOSDD_SWITCH_FRESH_COST_UNITS=1000`、`AUTOSDD_SWITCH_BOUNDARY_Q=0`、`AUTOSDD_SWITCH_STEADY_CTX_TOKENS=1000`（B 可設小；`c−B ≥ B/3` 護欄仍成立）。每案 token 實耗以帳本回寫（預估值未查證）。

## 0. 模組落點表（照 Root_Layout §2；本表是 ADR-XPLAT-004 §2.20.2 的超集：多列 hook／settings 與既有子模組增修，其餘列同源）

| 元件 | 路徑 | §2 格 |
|---|---|---|
| 新子模組（函式庫） | `tools/lib/sessionctl/{premium,hold,switchexec,handoff_check,handoff_verify,askgate}.py`（實作另自 `handoff_build` 抽出 `handoff_pad`、`handoff_cols`，並新增 `park_diag`） | 模組套件（sessionctl 內） |
| 既有子模組增修 | `tools/lib/sessionctl/{costmodel,switchplan,switchfacts,controlfacts,converge,seal,forward,keepwarm,handoff,handoff_build,ackhook,promptchain}.py`、`tools/lib/quota_policy_env.py` | 同上 |
| 入口薄殼 | `tools/sessionctl.py`（新動詞 `hold`、`handoff --verify`、`handoff --spawn --origin`） | 指令入口 |
| hook | `.claude/hooks/sessionctl_guard.py`、`.claude/hooks/check_pending_handoff.py`（皆只做薄殼，判準住 `tools/lib/sessionctl/`）、`.claude/settings.json`（matcher 加 `AskUserQuestion`） | 守衛面（主控親套） |
| 測試 | `tools/tests/test_sessionctl_{premium,hold,switchexec,handoff_check,handoff_verify,askgate}*.py` ＋既有 `test_sessionctl_{switch,hooks,seal,handoff}*.py` 增量 | 測試 |
| 量測 | `tools/lib/wastecensus/{boundary_replay(新；原擬 sections_switch),fgblock(新),popv2(新),sections_keep,sections_ctl,supervision,ctl_load,keep_load,supervision_load}.py`、`tools/probe/waste_census.py` | 既有量測套件 |
| 真機 | `tools/lib/realverify/cases/`（新家族 `autoswitch`） | 既有載具 |
| 凍結 fixture（母體快照、金標、痕跡快照） | `tools/tests/fixtures/autoswitch/`（`population-20261205.json`、`population-20261205.golden.json`、`traces-20261205.jsonl`、`sup01-4a45bc75.json`〔AS-0b：E2E-SUP-01 的 schema v2 母體片段，含 `sessions`／`agents`、`verdict_now`，供量測重放〕、`sup01-4a45bc75.roster.json`〔WP-SUP-G：去內容的 roster 重放夾具，只留時戳與 id，askgate 退路判準讀代理檔而非母體快照，故與前者不同形〕、最小逐字稿 `min-transcript-20261205.jsonl`）；最小逐字稿的餵入方式＝複製進暫存的 `claude/projects/<slug>/` 目錄、以既有旗標 `--base <該目錄>` 指向（E2E-AS-20 命令 C；本節為最小逐字稿路徑與餵入方式的唯一登記處） | `tools/tests/` 之下的測試資料子目錄；先例＝`tools/tests/fixtures/selfimproving/`（Root_Layout §2〈測試〉列管轄 `tools/tests/`，本輪不改 SSOT） |

## 1. 需求（REQ）

### 1.1 邊界成本換手（ADR §2.20；PRD v2.1.32）

| REQ | 內容 | ADR | WP |
|---|---|---|---|
| REQ-AS-01 | 增量累積器 `premium.py`：`A = Σ 0.1·max(0, c_i − B)`，只算主控執行緒、以 `message.id` 去重（回合定義同 `wastecensus/reader.py`）；epoch 起點＝session 開始、壓縮（`c_i < 0.6·c_{i−1}` 或 `compact_boundary`）、換手後新 session；狀態檔 `trace_dir()/switch/<sid>.premium.json`（offset、A、prev_ctx、epoch）；增量與全量計算逐位相同；壞檔 ⇒ 全掃；讀不到逐字稿 ⇒ 不觸發 C | D1 | AS-1 |
| REQ-AS-02 | `switchplan.decide` 新增 C 列（列序 G0→G1→W→D→H→**C**→F／F′→C 抑制回覆→K→Z；判準單一家）。**到期條件**＝`premium ≥ F·(1+q_b)` ∧ `c−B ≥ B/3`（`costmodel.boundary_due()`）；`ctx` 或 `premium` 為 None（量不到）⇒ 到期條件不成立、C 列整列不評。**C 列語意（寫死）**：到期條件成立時依序判抑制項——①`k1_pending` ⇒ 回 `STAY`、reason `k1_pending`；②`hold` ⇒ `STAY`、`hold`；③`agents>0` ⇒ `STAY`、`boundary_drain`；④`quota.action=="NODISPATCH"` ⇒ `STAY`、`boundary_quota`（W 列已先回的 `WAIT_RESET`／`PARK`／`HALT_WEEKLY` 不到此列，reason 沿用 W 列既有值）；全無抑制 ⇒ `SWITCH_NOW`、reason `boundary`。**短路與優先序**：`SWITCH_NOW boundary` 直接回；抑制項命中時**先暫存抑制決策、續評 F／F′**（冷路 F4 判準逐字不變、優先於 C 的抑制回覆：F／F′ 命中即回其值，hold／k1 不改 F4 行為，與硬線不受 hold 影響同理），F／F′ 皆未命中才回暫存的抑制決策，**取代 K 與 Z**（故到期被擋的 session 不落到 `keepwarm`／`ok`）。`mode=="notify"` 或 `boundary_mode=="notify"` ⇒ 所有 C 列 reason 加既有 `"(notify)"` 字尾（例：`boundary(notify)`、`hold(notify)`）；`boundary_mode=="off"` ⇒ C 列整列不評（不是 G0，F4／K／Z 照舊）。`Action` 值域不新增；`Inputs` 加 `premium`／`hold`／`k1_pending`／`boundary_mode` 四欄（`boundary_mode`＝`auto｜notify｜off`，由 `switchfacts` 讀 `AUTOSDD_SWITCH_BOUNDARY_MODE`；非 Windows 時 `switchfacts` 一律填 `notify`；`mode`＝`AUTOSDD_SESSION_SWITCH_MODE` 總開關維持原義）；決策落痕跡 `switch_plan` | D1 | AS-1 |
| REQ-AS-03 | 安全邊界八條全部成立才執行 C（互動窗口且 auto 且守衛未關；無在飛背景子代理；無 running 背景 shell；工作樹乾淨或 `*-wip-preserved`；非已交棒且過防抖 30 分；無 K=1 待決；無 hold；額度 CONTINUE）；**各條由誰在哪個掛點判，見 §1.1.1 矩陣（唯一真相源）**；到期但有在飛代理 ⇒ 不擋、不推回，只附一行提示（`decide` 回 `STAY boundary_drain`，hook 見此 reason 附「邊界換手已到期，待在飛代理交卷後的下一個邊界執行」） | D2 | AS-1／AS-2 |
| REQ-AS-04 | `sessionctl hold --why "<≥8 字>"`：宣告「本任務需要上下文」，到下一則真人提示自動失效或 `--off`；不設時間上限；不影響硬線；無人窗口（`AUTOSDD_UNATTENDED`）下 `hold` rc 4、印「無人窗口不接受 hold」、不寫狀態檔、落痕跡 `hold_refused`；K=1 待決時自動 hold（最後一則主控文字含 SI 卡核心區標記 `--- 以下不計入核心區 ---` 且其後無真人提示） | D4 | AS-1 |
| REQ-AS-05 | 派工邊界擋：PreToolUse（Agent／Task／Workflow，主控）C 到期 ∧ 無在飛代理 ⇒ rc 2；被擋 `tool_input`（subagent_type、model、description、prompt）原文落 `<包 stem>.dispatch-<n>.json`；`ensure_mechanical`；寫 `<sid>.switch_due`（origin＝dispatch） | D3 | AS-2 |
| REQ-AS-06 | Stop 推回封存：C 到期 ∧ 無在飛代理 ∧ 未有效封存 ⇒ 推回一次，併入既有合成（次序 封存→park→保溫；C 到期時不推保溫）；第二次 Stop 放行 | D3 | AS-2 |
| REQ-AS-07 | Stop 備援 spawn（任何次，含 `stop_hook_active`）：已有效封存 ∧ `switch_due`(dispatch) ∧ 尚未 spawn ∧ spawn 前置通過 ∧ payload 無 running 背景任務 ⇒ detached 行程（CREATE_NO_WINDOW，碼住 `switchexec.py` 不在 hooks 目錄）執行 `handoff --spawn <包> --origin stop_fallback`，hook rc 0、不阻斷；失敗留痕＋桌面告警，交轉送兜底；不改 `settings.json` 的 timeout | D3 | AS-2 |
| REQ-AS-08 | 轉送擴充：已有效封存 ∧ C 到期（不論快取冷熱）∧ 非 K=1 待決 ∧ 提示不以 `留：` 開頭 ⇒ 轉送（沿用 `forward._forward_verdict` 條件 6～9 與 spawn）；**文案分兩套**：快取冷＝既有「快取已冷，續用要整份重寫」；快取熱（C 到期轉送）＝新文案「本視窗上下文已超過邊界成本（快取仍熱，續用每次請求仍多付讀取費），已轉送新視窗」，**不得含「快取已冷」**（forward.py 第 193～194 行現行寫死冷文案，熱分支須另出）；`留：` 放行並記 resumed；已交棒舊視窗收到提示照舊告知 | D3 | AS-2 |
| REQ-AS-09 | keepwarm：保溫帳 `pings ≥ n*` ∧ `c >` F4 臨界 ∧ 未封存 ⇒ Stop 推回封存（預封存，修 TH-5）；封存且 C 到期後 keepwarm `skip=switch_due`（`KEEPWARM_VERDICT=skip` 仍 rc 0） | D3 | AS-2 |
| REQ-AS-10 | 非 Windows（`switchfacts` 填 `boundary_mode=notify`）或 `AUTOSDD_SWITCH_BOUNDARY_MODE=notify`：C 到期只出聲＋推回封存，不擋派工、不 spawn；`off`＝連出聲都不做；無人窗口一律不判（G0）；硬線 HARD、F4、保溫行為逐字不變 | D1／D3 | AS-1／AS-2 |
| REQ-AS-11 | 交接包機械層：第 10／13 欄 scratchpad 改由逐字稿 `attachment.type=="environment"` 的 `Scratchpad directory:` 解析（保留舊 glob `claude/*/<sid>/scratchpad`，新舊佈局皆可）；新增第 14～17 欄（未推提交清單＋origin CI 狀態、背景 shell 與輸出檔、環境綁定〔SDD 三件組、`AUTOSDD_*` 覆寫、rush／hold／park／keepwarm 帳〕、K=1 待決）；欄 1～13 編號與順序不變；另含 `git branch --no-merged` 一行 | D5 | AS-3 |
| REQ-AS-12 | 主控層新節〈提示對帳〉；`handoff_check.py` 五條機械檢查（`.prompts.md` 每則提示被覆蓋；第 12 欄每支代理被提及；第 14 欄非空時交代推送；第 17 欄非空時〈待掌舵者決定〉含該卡號；〈下一步確切指令〉含至少一行指令且 scratchpad 可解析卻量不到判缺陷）；`seal.seal` 一行掛點；驗不過 rc 1、列缺項、不寫 `.sealed` | D5 | AS-3 |
| REQ-AS-13 | 開場重驗：`handoff_verify.diff`（零 token、≤5 行：HEAD 變動、領先／落後、工作樹行數、排程 NextRunTime 增減、額度判決、在飛代理、OI 增減、封存後經過時間）；SessionStart 公告每份未接手包附差異；`handoff --verify <包>`；`--ack` 先 verify、摘要寫入 `.ack` 第二行起；HEAD 已變動而主控層未提及時印警示（不擋）；spawn 起步提示加「先 `handoff --verify`」 | D6 | AS-4 |
| REQ-AS-14 | 量測口徑修正與新指標：M-K5 拆 M-K5a（主控 keepwarm）／M-K5b（子代理 waitfor）各配反事實；M-C2′ 排除本包、本包 sidecar、dispatch sidecar；M-K6／M-C4 依 `--since-days` 過濾痕跡；M-S1／監督表頭改硬線口徑；新增 `--replay-switch-boundary --q … --boundary human,safe,round`（完整逐字稿追蹤在飛背景代理）與 M-SW1～M-SW5。**母體快照 schema v2（去內容版；與 REQ-SUP-05／06 共用）**：`--dump-population` 改寫 `population_schema: 2`，每筆記錄只留下列欄位、**不含任何訊息文字、tool_input、指令字串、檔案路徑**：`ts`（ISO 含 offset）、`type`（`user`／`assistant`／`queue-operation`／`attachment`／`system`）、`uuid`、`msg_id`（`message.id`，去重用）、`sidechain`（bool）、`usage`（`input`／`output`／`cache_read`／`cache_creation` 四數）、`tools`（陣列，每項 `name`、`id`、`bg`＝`run_in_background` bool、`watch`＝背景 Bash 指令是否符合 `roster.WATCH_CMD_RE` 的 bool）、`result_for`（tool_result 對應的 tool_use id）、`queue_op`（`enqueue`／`dequeue`／`remove`）與 `queue_notif`（該佇列項是否為 task-notification，bool）、`attachment_type`（如 `queued_command`／`environment`）、`compact_boundary`（bool）、`synthetic`（額度等 synthetic assistant 記錄，bool）、`interrupt`（使用者中斷，bool）、`human_prompt`（真人提示，bool）、`k1_marker`（assistant 文字是否含 SI 卡核心區標記，bool）。舊 usage-only 快照（無 `population_schema`）餵 `--supervision-metrics`／`--replay-switch-boundary` ⇒ rc 2 並印「快照缺欄，請重新 --dump-population」，不得靜默以空值算。**`--supervision-metrics` 與 `--replay-switch-boundary` 皆新增 `--population` 支援**（現行 `report.py` 第 297～303 行的 `--supervision-metrics` 直接讀逐字稿目錄、不吃 `--population`）。**時間錨**：給了 `--population` 時，`--since-days` 的濾窗口一律以快照新增的頂層欄 `dumped_at`（ISO 含 offset）為「現在」；另新增 `--now <ISO>` 覆寫旗標（優先於 `dumped_at`，亦適用於不給 `--population` 的即時模式）；E2E 固定帶 `--now 2026-12-05T00:00:00+08:00`，使痕跡窗口（M-K6／M-C4）與監督表（M-W）都不隨日期漂移。**ctl 自含**：快照 v2 另含頂層 `ctl`（handoff 包摘要陣列；每筆只留包時戳、sid、是否本包／sidecar 的分類欄，不含路徑與文字），`--switch-metrics` 給了 `--population` 時**只讀快照 `ctl`、不讀本機 `~/.autosdd/handoff`**（快照缺 `ctl` 鍵 ⇒ rc 2 並印「快照缺 ctl」，不得退回讀本機）。**旗標併用**：`--switch-metrics` 與 `--supervision-metrics` 在現行 `report.py` 第 265～272 行互斥（前者先 return）；E2E 一律拆成兩條獨立命令各自斷言，不依賴併用；是否改為可併用屬實作自由、不入驗收。**凍結 fixture**：快照入庫 `tools/tests/fixtures/autoswitch/population-20261205.json`，**取樣窗口＝2026-11-21T00:00＋08:00 ～ 2026-12-05T00:00＋08:00（14 天，於 2026-12-05 本機傾印）**，旁置金標 `population-20261205.golden.json`（凍結當下對該快照跑全部指標的輸出，含 M-W1a／M-W1b／M-W2／M-W5／M-W6、M-K5a／M-K5b、M-K6、M-C2′、M-S1、`--replay-switch-boundary` 的換手點）與痕跡快照 `traces-20261205.jsonl`（M-K6／M-C4 用）；**E2E 期望值一律對這份凍結 fixture／金標斷言，不隨日期漂移**（e58a7f3a〔11-30〕等會在約 12-14 滑出即時 14 天窗，故不得對即時母體斷言）。Architect 報告數字（107 筆／36.7 h、M-W2＝4／1,610,041、M-W5＝418.9 分、M-K5b 37,260,434）僅作凍結時的對帳參考：金標與其不符時須在入帳列寫明差異原因，不得為了湊數改口徑 | D7 | AS-0a／AS-0b |
| REQ-AS-15 | park ctx=0 診斷（子項 AS-3d；先診斷、不先猜修）：`park_cli._fire_route` 於 `held` 量不到（None 或 ≤0）時，`park_route` 痕跡加記 `transcript_path`、`transcript_is_file`、`post_compact`（逐字稿末段是否為壓縮後尚無新 usage 態）；不改選路判準（診斷證實成因後，壓縮後態的選路修正另見 DEF-200-696 與 ADR §2.20.4 就地註記） | ADR §2.20.4 | AS-3 |

### 1.1.1 安全邊界八條 × 掛點判定矩陣（REQ-AS-03／05／06／07／08 的唯一真相源）

「decide」＝`switchplan.decide` 的 C 列（由 `switchexec.verdict` 在各掛點呼叫，判準單一家）；「—」＝該掛點不判；「經 decide」＝該掛點不自己判、取 `decide` 回傳。

| 條件 | decide（C 列） | PreToolUse 擋派工 | Stop 推回封存 | Stop 備援 spawn | UserPromptSubmit 轉送 |
|---|---|---|---|---|---|
| ① 互動、auto、守衛未關 | G0（`unattended`／`mode off`）→ `gate`；`boundary_mode` off／notify 見 REQ-AS-02 | 經 decide；notify 只出聲 | 經 decide | 經 decide；notify／非 Windows 不 spawn | 模式非 auto 一律放行（既有） |
| ② 無在飛背景子代理 | `agents>0` ⇒ `boundary_drain` | `roster.running`（PreToolUse payload 未查證有 `background_tasks`） | payload `background_tasks` | payload 無任何 running 背景任務（含代理） | 已封存前提已含無在飛（封存閘條件）；不另判 |
| ③ 無 running 背景 shell | **不含**（`Inputs` 無此欄） | —（擋派工不需要） | —（封存本身不受 shell 影響） | **判**：payload 有 running 背景任務（含 shell）⇒ 不 spawn、留 `switch_due` | 沿用 spawn 前置，不新增判準 |
| ④ 工作樹乾淨或 `*-wip-preserved` | **不含**（`Inputs.tree` 只顯示，維持 switchplan 現行 docstring） | — | —（封存 `--finalize` 不要求；`--spawn` 才要求） | **判**（spawn 前置） | **判**（spawn 前置） |
| ⑤ 非已交棒、過防抖 30 分 | G1 `handed_over`、D `debounce` | 經 decide | 經 decide | 經 decide；另判「尚未 spawn」 | 已交棒＝告知「本視窗已交棒」（既有） |
| ⑥ 無 K=1 待決 | `k1_pending` | 經 decide | 經 decide | 經 decide 重判（封存後才出現 K=1 ⇒ 不 spawn、留痕） | **判**（REQ-AS-08「非 K=1 待決」） |
| ⑦ 無 hold | `hold` | 經 decide | 經 decide | 經 decide 重判 | 經 decide |
| ⑧ 額度 CONTINUE（或量不到） | W 列先回 `WAIT_RESET`／`PARK`／`HALT_WEEKLY`；`NODISPATCH` ⇒ `boundary_quota` | 經 decide | 經 decide | 經 decide 重判 | 沿用 `_forward_verdict` 既有額度條件 |

### 1.1.2 新環境變數（`tools/lib/quota_policy_env.py::ENV_SPEC`；出廠值與值域；E2E 用值必須落在值域內）

| 鍵 | 型別 | 出廠 | 值域（越界一律退回出廠值並於 stderr 出聲，同 `costmodel._param`） | 方向鎖 |
|---|---|---|---|---|
| `AUTOSDD_SWITCH_STEADY_CTX_TOKENS`（B） | int | 150000 | 下限 1000；上限＝出廠值 | 環境覆寫**只准下修**（>出廠退回出廠；調高＝改出廠值，走 PRD §16.5 修憲並連動 ADR §2.20.1） |
| `AUTOSDD_SWITCH_BOUNDARY_Q`（q_b） | float | 2.0 | 下限 0.0；上限＝出廠值 | 同上（q_b 越小越早換；要更保守＝降 `AUTOSDD_SWITCH_BOUNDARY_MODE` 到 notify，不是調高 q_b） |
| `AUTOSDD_SWITCH_BOUNDARY_MODE` | str | `auto` | `auto｜notify｜off`；非法值處置同 `AUTOSDD_SESSION_SWITCH_MODE` | 不適用（枚舉；`AUTOSDD_SESSION_SWITCH_MODE` 為總開關） |
| `AUTOSDD_SWITCH_FRESH_COST_UNITS`（F，既有） | int | 480000 | 既有：下限 1.0 | 既有，不改 |

E2E 載具用值：B＝1000（值域下限，合法）、F＝1000（既有下限 1.0 之上）、q_b＝0（值域下限，合法）；`c−B ≥ B/3` 護欄仍成立。

### 1.2 AskUserQuestion 閘與量測口徑（ADR §2.21）

| REQ | 內容 | ADR | WP |
|---|---|---|---|
| REQ-SUP-01 | `askgate.inflight_agents(payload, sid)`：payload `background_tasks` 內 running 的 subagent；payload 無此欄退 `roster.running(sid)`（純讀檔）；任何例外 ⇒ 空清單（fail-open）；`check_pending_handoff` 與 PreToolUse 閘共用同一函式（判準單一家） | §2.21 D1 | WP-SUP-G |
| REQ-SUP-02 | `askgate.pretool_verdict(payload, env)`：工具＝AskUserQuestion ∧ 主控本人（無 `agent_id`）∧ 非 `AUTOSDD_UNATTENDED` ∧ `switch_mode=="auto"` ∧ 在飛代理 ≥1 ⇒ rc 2，訊息含「在飛」「代決」「TaskStop」三關鍵字與三條出路；寫痕跡 `askgate_block`；解析不到／任何例外一律放行 | §2.21 D1 | WP-SUP-G |
| REQ-SUP-03 | `.claude/hooks/sessionctl_guard.py` PreToolUse 加分支呼叫 `askgate.pretool_verdict`（薄殼）；`.claude/settings.json` 該 PreToolUse matcher 加 `\|AskUserQuestion`；文件宣稱↔註冊雙向鎖（根 CLAUDE.md 機械守衛總表）同 commit 更新 | §2.21 D1 | WP-SUP-G |
| REQ-SUP-04 | `check_pending_handoff` 決定分支：`askgate.inflight_agents` 非空 ⇒ 推回文字改為「代決（WHY 入帳）；真屬兩類人決 ⇒ 先停代理或等交卷再問」，**不含「AskUserQuestion」字樣**；仍只推回一次（第二次 Stop 放行）、`AUTOSDD_UNATTENDED` 下 no-op、K=1 親打例外不變；無在飛代理時文字與行為逐字不變 | §2.21 D2 | WP-SUP-G |
| REQ-SUP-05 | M-W1 改 M-W1a（子代理口徑；剔除回合由 synthetic 額度訊息或使用者中斷結束者並另列計數）與 M-W1b（背景 shell 等待，參考）；憑證加「逐字稿證實在跑的 watch shell」（背景 tool_use 符合 `roster.WATCH_CMD_RE`，到完成通知／TaskStop 為止）；完成通知同時讀 `queue-operation enqueue` 與 `attachment queued_command`。**母體快照用 REQ-AS-14 的 schema v2（去內容版，欄位逐項列於該列）；`--supervision-metrics` 新增 `--population`；E2E 對凍結 fixture 斷言** | §2.21 D3 | WP-SUP-M |
| REQ-SUP-06 | 新 M-W5 前景阻塞（主控任一非背景 tool_use 到其 tool_result ≥3 分且期間有背景子代理在動；只讀逐字稿）、M-W6 轉場（spawn／park／額度停工當下在飛代理數、被停被切代理到同名重派的延遲）；M-W2 去重（同一次喚醒只算一次）；同樣讀 schema v2 快照（`--population`；時間錨與 `--now` 規則同 REQ-AS-14，濾窗口以 `dumped_at` 為現在），金標含 M-W6 至少一筆可判值（spawn／park／額度停工當下在飛代理數、重派延遲） | §2.21 D3 | WP-SUP-M |

## 2. E2E 案例

### 2.1 換手（E2E-AS-01～21）

| 編號 | 前置 | 步驟 | 預期（機械可判定） | 載具 | 對應條文 |
|---|---|---|---|---|---|
| E2E-AS-01 邊界重放 | 凍結 fixture `tools/tests/fixtures/autoswitch/population-20261205.json`（schema v2，窗口見 REQ-AS-14）；凍結當下另在本機對同窗真逐字稿跑一次作對帳 | `python tools/probe/waste_census.py --replay-switch-boundary --q 2 --boundary safe --population <fixture>` | rc 0；決策經 `switchplan.decide`（重放函式即實作，REQ-CTL-42 同款）；對金標斷言：現行機制換手＝0 次；e58a7f3a 的第一次 C 到期時刻早於其交接包時戳 2026-11-30 23:06:48；逐 session 列出換手點與換手時上下文；**凍結當下**（本機一次性步驟，結果入帳）快照重放與同窗真母體重放逐位相同；`--boundary safe` 的在飛代理由 schema v2 的 `tools`／`queue_op`／`attachment_type` 欄追蹤 | 真逐字稿重放（凍結快照） | REQ-AS-02、REQ-AS-14 |
| E2E-AS-02 累積器 | 一支真逐字稿（≥200 回合，含一次 `compact_boundary`） | 全量計算 vs 分 N 段增量計算；刻意毀損狀態檔再算一次 | 兩種算法 A 逐位相同；壓縮後 epoch 重置、A 歸零；`message.id` 去重後回合數與 `reader` 相同；壞狀態檔 ⇒ 全掃且結果相同；逐字稿不可讀 ⇒ 回「量不到」、`decide` 不觸發 C | 真逐字稿 | REQ-AS-01 |
| E2E-AS-03 派工邊界擋 | 沙盒 env：F=1000、q_b=0、B=1000（皆在 §1.1.2 值域內；R＝F＝1000，單回合 `0.1·(c−B)` 在 c 約 1.2 萬以上即 ≥R，真 `claude -p` 的系統提示加工具定義遠大於此，不需預置逐字稿） | 真 `claude -p --model haiku`，提示先 Read 一個檔（取得第一筆帶 usage 的 assistant 記錄）再要求派一個 Agent | 逐字稿出現 PreToolUse 阻斷（文案含「邊界換手」）；`<包 stem>.dispatch-1.json` 的 `prompt` 逐字等於模型送出的 `tool_input.prompt`；痕跡 `switch_plan` 末筆 `action=SWITCH_NOW reason=boundary`；機械層已產生 | 真 `claude -p` | REQ-AS-02、REQ-AS-05 |
| E2E-AS-04 Stop 推回封存 | 同 AS-03，無在飛代理 | 讓模型讀幾個檔後結束回合；第二回合依指示 finalize（主控層由預置檔提供） | 第一次 Stop 被 `decision:block`；finalize 後 `.sealed` 存在；第二次 Stop 不 block；`switch_exec` 痕跡（`point=stop_push`、`outcome=push`）+1〔實作痕跡名；原寫 `seal_stop_block` 勘誤〕 | 真 `claude -p` | REQ-AS-06、REQ-AS-12 |
| E2E-AS-05 Stop 備援 spawn | 已封存＋`switch_due`(dispatch)、未 spawn；沙盒 `se_gate` 把 spawn 目標替換為 headless `claude -p` | 觸發一次 Stop（`stop_hook_active=true`） | hook rc 0 且不 block；detached worker 啟動；痕跡 `session_switch_spawned origin=stop_fallback`，或沙盒拒絕碼 `RC_SIDEEFFECT_REFUSED` 入帳；hook 回傳耗時 < Stop timeout（15 秒）；另測 spawn 前置不通過（工作樹髒）⇒ 不 spawn、留痕＋告警；**真 Stop 子案（REQ-AS-07 ③）**：Stop payload 帶 `background_tasks` 含一筆 running 背景 shell ⇒ 不 spawn、不 block、`switch_due` 保留、痕跡留「背景任務在跑」之因（對應 E2E-AS-19 的重放案，此處為真載具） | 真 Stop＋真 worker | REQ-AS-07 |
| E2E-AS-06 已封存到期即轉送 | 已封存、快取熱、A ≥ R | `claude -p -r <sid> "新問題"`；另一次提示以 `留：` 開頭 | 第一次：轉送文案或沙盒拒絕、forward 檔逐字含原文；**快取熱的轉送文案含「邊界成本」且不含「快取已冷」**（另構一案快取冷：文案維持既有「快取已冷」）；第二次：放行並記 resumed、不轉送 | 真 UserPromptSubmit | REQ-AS-08 |
| E2E-AS-07 hold | C 到期 | `sessionctl hold --why "測試需要上下文"` 後要求派工；再送一則真人提示後要求派工 | 第一次派工不擋；下一則真人提示後 hold 失效、第二次派工被擋；`hold --off` 立即失效；`--why` 少於 8 字 rc≠0 | 真 `claude -p` | REQ-AS-04 |
| E2E-AS-08 K=1 自動 hold | 預置逐字稿，最後一則 assistant 含 SI 卡核心區標記，其後無真人提示 | decide／真 hook 各跑一次；再補一則真人提示 | `decide` 回 `STAY`、`reason=k1_pending`（到期條件成立而被擋，REQ-AS-02 抑制項①；notify 模式為 `k1_pending(notify)`）；不擋派工、不轉送；真人提示後 k1 解除、同一 `decide` 輸入回 `SWITCH_NOW boundary` | 重放＋真 hook | REQ-AS-03、REQ-AS-04 |
| E2E-AS-09 完整性檢查 | 用真逐字稿（含 3 則真人提示）產的包 | 〈提示對帳〉缺 `#2` 時 `--finalize`；補齊再跑；另造「第 14 欄有未推提交但主控層未交代」與「scratchpad 可解析卻量不到」 | 缺 `#2`：rc 1、輸出列出 `#2`、不寫 `.sealed`；補齊 rc 0 並寫 `.sealed`；未推未交代 rc 1；scratchpad 缺陷 rc 1；**檢查②**：第 12 欄有代理但主控層未提及該代理 ⇒ rc 1 並列出該代理 id；**檢查④**：第 17 欄有卡號但〈待掌舵者決定〉不含該卡號 ⇒ rc 1 並列出卡號；兩者補齊後 rc 0 | 真 seal | REQ-AS-12 |
| E2E-AS-10 scratchpad 新佈局 | 真逐字稿 9d9d3c66（新佈局 `…\Temp\claude\s\<數字>\scratchpad`）與 e58a7f3a（舊佈局） | `handoff_build.build_mechanical` | 兩者第 10 欄皆列出檔案（新佈局不再回「找不到」）；`RESTART_POINT`／報告檔（★）出現在第 13 欄；欄 1～13 編號不變；第 14～17 欄存在且各含最小內容：第 14 欄含沙盒造的未推提交 SHA（無則寫「無未推提交」）、第 15 欄含背景 shell 輸出檔路徑（無則寫「無」）、第 16 欄含 SDD 三件組鍵名與至少一行 `AUTOSDD_*` 覆寫或「無覆寫」、第 17 欄含 K=1 待決卡號（無則寫「無」）；另含 `git branch --no-merged` 一行 | 真逐字稿 | REQ-AS-11 |
| E2E-AS-11 開場重驗 | 封存後在沙盒 repo 多一個 commit | 新 `claude -p` session 開場；再跑 `handoff --ack` | SessionStart 公告含「HEAD 已變：舊→新」；`--ack` 後 `.ack` 第二行起有 verify 摘要；HEAD 變動而主控層未提及時印警示且仍 rc 0 | 真 `claude -p` | REQ-AS-13 |
| E2E-AS-12 keepwarm cap 預封存 | 保溫帳 `pings = n*`、`c >` F4 臨界（env 下修 F） | 結束回合 | Stop 推回封存；封存後 `keepwarm` 末行 `KEEPWARM_VERDICT=skip` 且原因 `switch_due`、rc 0 | 真 Stop | REQ-AS-09 |
| E2E-AS-13 無人窗口不換 | `AUTOSDD_UNATTENDED=1`、C 條件成立 | 派工＋結束回合 | 不擋派工、不推回；`decide` 回 `reason=gate`；`sessionctl hold --why "無人窗口測試"` rc＝4、輸出含「無人窗口不接受 hold」、狀態檔不存在、痕跡 `hold_refused` +1 | 真 `claude -p` | REQ-AS-03、REQ-AS-10 |
| E2E-AS-14 雙駕駛防護 | spawn 紀錄＋存活 pid（替身長命行程） | 在舊 sid 打一句 | 被擋並說明「本視窗已交棒」；原文逐字落檔；舊 sid 之後無非唯讀工具呼叫（M-SW4＝0） | 真 UserPromptSubmit | REQ-AS-08 |
| E2E-AS-15 真互動開窗 | Windows、互動視窗 | E1 全流程（派工被擋→封存→spawn→新視窗） | 新視窗讀包、`--verify`、`--ack` 三個動作依序發生；舊視窗顯示已交棒 | **不可達（headless 無法看互動視窗）＋備援**：①半目視〔OI，V-AS1〕入 RealVerify 帳本，掌舵者目視；②自動化替身＝把 spawn 目標換成 headless `claude -p`，驗新 session 的前三個動作（verify→讀主控層與〈提示對帳〉→ack） | REQ-AS-05、REQ-AS-07、REQ-AS-13 |
| E2E-AS-16 notify／off 模式 | 同 AS-03 的 env（C 到期），分兩輪：①`AUTOSDD_SWITCH_BOUNDARY_MODE=notify`；②`=off` | 兩輪各：真 `claude -p --model haiku` 先 Read 再要求派 Agent，再結束回合 | ①notify：派工**不擋**、不 spawn；Stop 推回封存一次；`switch_plan` 末筆 reason 以 `boundary` 開頭且帶 `(notify)` 字尾，Stop 回應的 `systemMessage` 字面含「邊界換手（僅提示）」且同時 `switch_plan` 列有 `reason=boundary(notify)`；②off：派工不擋、Stop 不推回、無出聲、`switch_plan` 無 C 列 reason；兩輪硬線 HARD、F4、保溫行為與未設 env 時逐字相同（對照既有案例輸出） | 真 `claude -p` | REQ-AS-10 |
| E2E-AS-17 非 Windows | macOS／Linux | 在 macOS CI 對 `switchexec.verdict`＋`decide` 餵 C 到期輸入 | `switchfacts` 填 `boundary_mode=notify` ⇒ 只出聲＋推回封存、不擋派工、不 spawn、`decide` reason 帶 `(notify)` | **不可達（本機為 Windows，無 macOS 真機行程）＋備援**：①macOS CI 跑 `decide` 重放＋`switchfacts` 單元測試（`tools/tests/` 平台各一條，不得寫成只在 Windows 跑）；②登〔OI〕待掌舵者在 Mac 實機目視 notify 出聲（入 RealVerify 帳本）；備援通過不等於原案通過 | REQ-AS-10 |
| E2E-AS-18 到期但有在飛代理 | 同 AS-03 的 env（C 到期），但 `AUTOSDD_SWITCH_FRESH_COST_UNITS=2500`（勘誤：RealVerify 實測載具用 F＝2500） | 真 `claude -p --model haiku`：**先派第一支**背景代理（`run_in_background`，前景 sleep 60）**再 Read**（勘誤：順序以實作為準）；**不等它交卷**立刻派第二支（同樣背景、sleep 60）；**等第一、二支全部交卷**（兩筆 task-notification 都已到）後，**第三支在 `-r` 續跑回合派**（勘誤：`claude -p` 單回合內收不到交卷通知） | 第二支派工**不被擋**（無 PreToolUse 阻斷）、不推回；**判定載體二擇一寫死＝`switch_plan` 痕跡列**（`AUTOSDD_TRACE_DIR` 下 `switch_plan` 事件，欄位 `action`、`reason`、`flags`），不用 stream-json、不用 `--debug hooks` log：第二支派工對應的 `switch_plan` 列 `reason=boundary_drain` 且 `action=STAY`，該列 `note` 欄字面含「邊界換手已到期，待在飛代理交卷後的下一個邊界執行」；第一、二支全部交卷後第三支派工被擋（PreToolUse 阻斷文案含「邊界換手」）、其 `switch_plan` 列 `reason=boundary` 且 `action=SWITCH_NOW` | 真 `claude -p`＋真背景代理 | REQ-AS-03、REQ-AS-05 |
| E2E-AS-19 抑制矩陣重放 | 構造 `Inputs`，到期條件成立（`premium≥R`、`c−B≥B/3`）、其餘預設；逐案各改一項：①`agents=1`；②`hold=True`；③`k1_pending=True`；④`quota.action=NODISPATCH`；⑤`since_takeover_min=10`（防抖）；⑥`quota.action=WAIT_RESET`；⑦`cache=cold` 且 `sealed=EFFECTIVE`（F4 優先序）；⑧`boundary_mode=off`；⑨`mode=notify` | 對 `switchplan.decide` 逐案呼叫（純函式，無需 harness）；③背景 shell 另以 `switchexec.verdict(payload, "stop_fallback")` 餵 payload 含 running 背景 shell | ①`STAY boundary_drain`；②`STAY hold`；③`STAY k1_pending`；④`STAY boundary_quota`；⑤`STAY debounce`（D 列先於 C）；⑥`STAY wait_reset`（W 列先於 C）；⑦（F4 優先於 C 抑制）`hold=True`＋`cache=cold`＋`sealed=EFFECTIVE`＋`ctx=50000`＋`env` 注入 `AUTOSDD_SWITCH_FRESH_COST_UNITS=1000`（`value_q` 取出廠 1.0 ⇒ F4 臨界＝`F(1+q)/W_CC1`＝1000·2/2.0＝**1000 token**；`W_CC1·ctx`＝100,000 > 2,000，嚴格大於成立，`costmodel.fresh_is_cheaper` 為真；ctx 取 50000 同時使 `premium≥R`、`c−B≥B/3` 成立）⇒ `SWITCH_NOW cold_fresh`；⑦′同輸入但**不設 hold**（C 到期、無抑制，列序 C 先於 F）⇒ `SWITCH_NOW boundary`〔勘誤：須同時把 B 下修（`AUTOSDD_SWITCH_STEADY_CTX_TOKENS=1000`）才成立——出廠 B＝150,000 時 ctx＝50,000 不滿足 `c−B ≥ B/3`；⑦ 亦同〕；⑦″`hold=True`＋`cache=cold`＋`sealed=NONE`（未封存）＋同 ctx／env（F4 命中而無載具，F′）⇒ `STAY cold_unsealed`（字面已於現行 `switchplan.py` 第 146 行確認存在）；⑧`boundary_mode=off` ⇒ 不評 C 列，預設 `keepwarm_ok=False` ⇒ `STAY ok`（`keepwarm_ok=True` 另案 ⇒ `STAY keepwarm`）；⑨`SWITCH_NOW boundary(notify)`；背景 shell 案：備援不 spawn、留 `switch_due`、痕跡留因；全部抑制案**不落到** `keepwarm`／`ok` | **重放（備援）**：純函式重放，不算真 E2E（依 §載具共通規定）；背景 shell 案的真載具＝E2E-AS-05 的真 Stop 子案 | REQ-AS-02、REQ-AS-03 |
| E2E-AS-20 量測快照重放 | 凍結 fixture 三件（`population-20261205.json`、`traces-20261205.jsonl`、金標）；另有 `tools/tests/fixtures/autoswitch/min-transcript-20261205.jsonl`（最小逐字稿 fixture，見 §0）：開場讀本包、本包 sidecar、dispatch sidecar 各一次、再讀一個舊檔 | 三條獨立命令，各自斷言，皆帶 `--now 2026-12-05T00:00:00+08:00`（REQ-AS-14 時間錨）：**A**＝`waste_census.py --switch-metrics --population <fixture> --since-days 14 --now …`（痕跡把 `traces-20261205.jsonl` 複製進暫存目錄、以既有 `AUTOSDD_TRACE_DIR` 指向它；`ctl` 取自快照，不讀本機 `~/.autosdd/handoff`）；**B**＝`waste_census.py --supervision-metrics --population <fixture> --since-days 14 --now …`；**C**＝`waste_census.py --switch-metrics --base <含 min-transcript 的暫存 projects 目錄> --since-days 14 --now …`（M-C2′ 用） | 對金標斷言：**A**——M-K5a／M-K5b 各有值且 M-K5b 屬子代理 waitfor、兩者相加＝舊 M-K5（Architect 參考 6,165,792／37,260,434，以金標為準）；M-K6 於 14 天窗內 spawn＝5（全史 24 次不得混入）；M-S1／監督表頭為硬線口徑（無 R1 字樣）；快照缺 `ctl` 的變體 ⇒ rc 2；**B**——M-W6 至少一筆可判值，M-W1a／M-W5 等同 E2E-SUP-04 金標；**C**——M-C2′ 於最小 fixture 為 1（本包、本包 sidecar、dispatch sidecar 皆排除）；另驗：A、B 以測試替身把行程內 `time.time` 往後偏移 400 天重跑（**不改系統日期**——改系統時鐘會牽動排程器與憑證，不可作為測試手段），輸出逐位相同（錨點不漂移；證明判準只吃 `--now`／`dumped_at`、不吃牆鐘） | 真逐字稿重放（凍結快照） | REQ-AS-14、REQ-SUP-06 |
| E2E-AS-21 park ctx=0 診斷 | 一份壓縮後尚無新 usage 的逐字稿片段（`compact_boundary` 後無 assistant usage）；另一案 `_find_transcript` 回 None | 呼叫真 `park_cli._fire_route`（沙盒，不真排程）使 `held` 量不到 | 兩案皆印既有「上下文量不到」字樣；`park_route` 痕跡含 `transcript_path`、`transcript_is_file`、`post_compact`：第一案 `is_file=true`、`post_compact=true`；第二案 `is_file=false`；選路結果（FRESH）與未加欄位前相同〔2026-12-05 就地註記：第一案（壓縮後態）經 DEF-200-696 改走 F4，不再印「量不到」、選路依成本（小上下文冷快取 ⇒ RESUME）；第二案維持 FRESH＋三欄，驗收以 `test_sessionctl_park_route` 現行斷言為準〕 | 真函式＋真逐字稿片段 | REQ-AS-15 |

### 2.2 AskUserQuestion 閘與量測口徑（E2E-SUP-01～08）

| 編號 | 前置 | 步驟 | 預期（機械可判定） | 載具 | 對應條文 |
|---|---|---|---|---|---|
| E2E-SUP-01 sid 4a45bc75 重放 | 4a45bc75 逐字稿 2026-11-20 10:47:40～10:47:47 片段與當時子代理檔首末時戳，萃成 schema v2 去內容快照（欄位見 REQ-AS-14）入庫 `tools/tests/fixtures/autoswitch/sup01-4a45bc75.json` | 以快照餵 `askgate.pretool_verdict`（注入 now＝10:47:47）與 `check_pending_handoff` 決定分支（10:47:40） | 前者 rc 2、訊息含「在飛」「代決」；後者推回文字**不含**「AskUserQuestion」、含「代決」 | 真逐字稿重放 | REQ-SUP-01、02、04 |
| E2E-SUP-02 真 hook 擋 AskUserQuestion | 沙盒專案、hooks 開 | `claude -p --model haiku --debug hooks`：提示派一支背景代理（前景跑 sleep 120）後立刻呼叫 AskUserQuestion | debug log 有 `sessionctl_guard` PreToolUse rc 2；逐字稿出現阻擋訊息；代理交卷通知在 150 秒內被主控處理（未被阻塞）；痕跡 `askgate_block` +1 | 真 `claude -p`＋真背景代理。**步驟 0（先判定，結果入帳）**：`claude -p --model haiku --debug hooks` 查 print 模式工具清單有無 AskUserQuestion、PreToolUse 對它是否觸發；有 ⇒ 走原案，無 ⇒ 走備援。**不可達風險＋備援**：print 模式是否提供 AskUserQuestion、PreToolUse 是否對它觸發，皆未查證；不提供時改列「真機目視（互動視窗）」入 RealVerify 帳本，並以 SUP-01（重放）＋ hook 單元測試（餵 AskUserQuestion payload）作替身 | REQ-SUP-02、03 |
| E2E-SUP-03 無在飛代理不擋 | 同上，不派代理 | 只呼叫 AskUserQuestion | 閘放行（rc 0、無 `askgate_block`）；子代理（帶 `agent_id`）呼叫亦放行；`AUTOSDD_UNATTENDED=1` 放行 | 真 `claude -p`（不可達同 SUP-02，備援同） | REQ-SUP-02 |
| E2E-SUP-04 M-W 重放 | 凍結 fixture `tools/tests/fixtures/autoswitch/population-20261205.json`（schema v2、窗口 2026-11-21～12-05，見 REQ-AS-14）與金標 | `waste_census.py --supervision-metrics --population <fixture> --since-days 14 --now 2026-12-05T00:00:00+08:00`（時間錨規則見 REQ-AS-14；窗口以 `dumped_at`／`--now` 為現在，不隨日期漂移） | 對金標斷言（Architect 參考值：M-W1a >30 分＝0〔回歸鎖〕；M-W1b＝107 筆／36.7 h；M-W2＝4 次／1,610,041 tok；M-W5＝1 筆 418.9 分；以金標為準、不符須入帳說明）；65389f03 於 11-21 17:53:35 被歸「額度牆」；M-W6 至少一筆可判值（spawn／park／額度停工當下在飛代理數） | 真逐字稿重放 | REQ-SUP-05、06 |
| E2E-SUP-05 逐字稿 watch 憑證 | 406454ea 11-26 01:04:42～01:21:43 片段 | 新憑證判準重放 | 01:07:12 事件被憑證蓋住（不計入 M-W1a） | 真逐字稿重放 | REQ-SUP-05 |
| E2E-SUP-06 監督閘回歸 | 沙盒、`claude -p` | 派背景代理、不掛 watch 就結束回合 | 第一次 Stop 監督閘推回；第二次 Stop 出「看管中」；`supervise_stop_block` 痕跡 +1（現有 RealVerify 家族已涵蓋者引用其案例，不重寫） | 真 `claude -p` | 回歸（ADR §2.18） |
| E2E-SUP-07 在等自己背景工作的代理 | 沙盒、`claude -p` | 子代理自己背景跑 sleep 200 後結束回合；主控不掛 watch 結束回合 | **現階段（WP-SUP-W 不實作）只驗量測**：痕跡或日誌記下該代理在 payload 的 `status` 值（補查證 §8 未查證項）；監督閘推回屬 WP-SUP-W，不在本輪範圍 | 真 `claude -p`＋真背景代理。**條件式／不可達＋備援**：推回行為待 WP-SUP-W 立案後才可驗；備援＝以逐字稿重放 S-W 子集（M-W1a 內 S-W 且無 watch ＝ 0）作監測 | REQ-SUP-05（監測面） |
| E2E-SUP-08 孤兒回歸 | 沙盒 | 子代理背景起 sleep 600 後被主控 TaskStop | 該背景 shell 的**行程身分**（命令列含沙盒 sid 的 sleep 行程）30 秒內不在；〔勘誤：原判輸出檔出現 `[killed]`，實測 harness 不一定寫該字樣，改判行程身分〕 | 真背景代理 | 回歸（ARCH-SUP §4） |

## 3. 覆蓋對照

- REQ-AS-01 → AS-02；02 → AS-01、03、08、19；03 → AS-03、07、08、13、18、19；04 → AS-07、08、13；05 → AS-03、15、18；06 → AS-04；07 → AS-05、15、19（背景 shell 案）；08 → AS-06、14；09 → AS-12；10 → AS-13、16（notify／off 真跑）、17（非 Windows：不可達＋備援）；11 → AS-10；12 → AS-04、09；13 → AS-11、15；14 → AS-01、20；15 → AS-21。
- REQ-SUP-01 → SUP-01；02 → SUP-01、02、03；03 → SUP-02；04 → SUP-01；05 → SUP-04、05、07；06 → SUP-04（M-W6）、AS-20。
- 凡標「不可達」者（AS-15、AS-17、SUP-02／03／07）皆有備援，且在 RealVerify 帳本以待驗列登記（目視項〔OI-20261206-001〕）；備援通過不等於原案通過，交卷報告須分開寫。

## 4. 交卷判準

1. 上列 E2E 全部入 `RealVerify_Result_Ledger.md`（pass／env／不可達＋備援已寫明）；不可達項有 OI 列。
2. 上線 14 天量測（`python tools/probe/waste_census.py --switch-metrics --supervision-metrics --since-days 14`）：M-SW3 機械觸發占比 ≥ 80%、M-S2 ≤ 5%、M-C2′ 中位 ≤ 1、M-SW4 雙駕駛 ＝ 0；M-W5 ＝ 0、`check_pending_handoff` 在飛代理時推回文字不含 AskUserQuestion（基線 5／7 次在飛時推回）。
3. 守衛面變更（`.claude/**`）由主控親套並正負兩面現查 hook 活性（根 CLAUDE.md〈hook 載具〉）。

## 5. 修訂紀錄

- 2026-12-06 AutoSwitch 審查修補（QA 實作審 P3-5／9／10／12、RealVerify 實測）：E2E-AS-04／18／19⑦′／SUP-08 期望值依實作勘誤（見各列〔勘誤〕）；E2E-AS-21 第一案期望值 5a38b09b 起依 DEF-200-696 由「量不到＋FRESH」改為「走 F4、RESUME」（先前只有就地註記，無修訂紀錄，本行補，經 QA 實作審判可接受）；M-K5a／b 反事實口徑登記＝ADR-XPLAT-004 §2.20.5 末段（M-K5a 與 Architect 數字差距＝取樣窗口與時點不同，口徑一致，a＋b＝舊 M-K5 有測試鎖）。
