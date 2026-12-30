# TCS-CtxThreshold-20261217：上下文線全面改成本判準（讀價係數單一家、子代理硬線＋租金叫醒、續棒閘、檢查點制）——需求＋驗收合一

> 角色：SD（AISDLC 第 3 棒；上游 Architect＝`docs/04_planning/ADR/ADR-XPLAT-004-token-endurance-protocol.md` §2.24（下稱 **ADR**），SA＝`docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md` v2.1.43 §4.5.15 R-4.5.15-1～7（下稱 **PRD**）；下游 Developer 依本檔實作、QA 獨立審查）。立案＝OI-20261217-017（掌舵者 2026-12-17 最高嚴重度：上下文 20 萬停代理、25 萬換 session＝自我閹割，主軸應是不讓快取過期）。版次 r1（2026-12-17）。
> 前綴：`REQ-CT-`、`AT-CT-`（單元／整合，縫注入）、`E2E-CT-`（真行程；RealVerify 家族 `ctxthreshold`，`RV-CT01`～`RV-CT12` 對應 `E2E-CT-01`～`12`）、`MU-CT-`（突變，必須讓指定測試轉紅）。計數：**REQ 15、AT 50（AT-CT-01～48 加 34b／34c）、E2E 12、MU 30**（機械重數法見 §8.3）。
> 🔴 掌舵者 2026-11-18：每個功能都要有真機 E2E（真行程／真 hook／真逐字稿重放才算），結果入 `docs/06_quality/RealVerify_Result_Ledger.md`，未入帳＝未結。🔴 本契約：**任何 E2E 不得需要人按鍵、不得真開窗、不燒真額度到撞牆**；必須由 AutoClaude 自己真跑（真 `sessionctl watch`／`waste_census`／hook 子行程＋合成或截取的真逐字稿），不得寫成要人目視。
> 測試慣例沿用 sessionctl／QuotaWall：時間注入 `now`、路徑圍籬 tmp（含 `trace_dir`）、不讀本機真實 `~/.claude`（E2E 重放真逐字稿除外，且只讀）、不開測試用環境變數鉤、禁用 skip。縫：`NOW`、`FS`（tmp 圍籬）、`ENV`、`TR`（合成逐字稿；`_rec(ctx, minutes_ago, model=…, id=…)` 一類工廠沿用 `test_sessionctl_cachegate.py`）、`POP`（凍結母體快照）、`PL`（hook payload）、`Q`（假額度判決）。

## 0. 模組落點表（先 Grep 現行程式；Developer 動手前以現查為準）

| 面 | 現況（檔:行） | 本契約要動的 |
|---|---|---|
| 讀價係數 | `costmodel.py:20` `W_CR, W_CC1, W_CC5 = 0.1, 2.0, 1.25`；`premium.py:32` `READ_WEIGHT = 0.1`；`keepwarm.py:47` `W_CR, W_CC1, P_FIX = 0.1, 2.0, 4500.0`（`:92-95` F1 `n*`）；`wastecensus/reader.py:24` `W_IN, W_OUT, W_CR, W_CC5, W_CC1`；`longwait.py:44` 註解 F2 `0.1c`（常數另查 `n_s*` 算式）；`qw_calc.py:46-48` 讀 `kw.W_CR`（ping 單價 `p(c)`） | `costmodel` 新增 `read_weight(model, ctx)`、`write_weight(model, ctx, ttl)`、`price_tier(model, ctx)`（純函式、係數表唯一家）；其餘五處改讀；`keepwarm.W_CR`、`premium.READ_WEIGHT`、`reader.W_CR` 常數刪除（不留別名，鐵律「單一家」） |
| watch | `watch.py:48` `ORDER`、`:60` `DISPOSAL`、`:79-85` `Cfg.ctx_max=200000`、`:113-136` `resolve_cfg`、`:148-195` `decide`、`:280` `run` | `ORDER` 加 `rent`、`Cfg` 改 `ctx_max=700000`（硬線）並加 `rent` 參數三鍵、`decide` 加 rent 判、`DISPOSAL` 改 `budget`、加 `rent` |
| 鍵與方向鎖 | `switch_thresholds.py:18,28,32`（`AGENT_TOKENS_KEY`、`WATCH_CTX_KEY`、`_DOWNWARD_ONLY`）；`quota_policy_env.py:159`（RESUME 150000）、`:187`（WATCH_AGENT_CTX 200000）；`.env.example` 生成物 | 退役 `AUTOSDD_WATCH_AGENT_CTX_TOKENS`；新增 `AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS`、`..._STEADY_CTX_TOKENS`、`..._REBUILD_UNITS`、`AUTOSDD_WATCH_AGENT_Q`；`AUTOSDD_RESUME_AGENT_TOKENS` 改語意 |
| 續棒閘 | `roster.py:357-400` `resume_gate`（`switch.threshold(AGENT_TOKENS_KEY)`；無人窗口不論冷熱擋；互動冷擋） | 先判冷熱再算成本（`cachestate.cache_state`） |
| C 列累積器 | `premium.py:59-63` `_step`（`a + READ_WEIGHT·max(0,c−steady)`）；`costmodel.py:123` `boundary_due` | `_step` 讀 `read_weight(model, c)`（逐呼叫帶模型） |
| 普查 | `wastecensus/{reader,annotate,sections_cuts,sections_keep}.py` 直接 import `W_CR`；`probe/waste_census.py` 入口；`--switch-metrics`、`--replay-switch-boundary`、`--calibrate-switch` 既有 | 新 `wastecensus/agent_rent.py`（M-CT1～M-CT5）、`waste_census --agent-rent-metrics`、`--ctx-line-audit`、`--agent-checkpoints` |
| 守衛面文件 | `.claude/agents/autosdd-specialist.md:28`（「到 15 萬 token 就停手…watch 在 20 萬會叫醒主控把你停掉」）；根 `CLAUDE.md`〈派工模型〉 | 檢查點制本文（**主控親套**）；任務書不寫數字 |

## 1. 需求（REQ）

| REQ | 內容 | PRD | ADR | WP |
|---|---|---|---|---|
| REQ-CT-01 | `costmodel.read_weight(model, ctx)`／`write_weight(model, ctx, ttl)`／`price_tier(model, ctx)` 純函式、係數表即官方價目：Opus 5.5／Sonnet 5.5 讀 0.05；Fable 5.x／Mythos 5.x 讀 0.025；Haiku 5.5 讀 0.1 且 `price_tier`＝ctx>100,000 時 5（`read_weight`／`write_weight` 已含 tier 乘數，以「該模型 tier-1 input 單價」為單位）；其他模型或量不到（`None`／空字串）＝0.1 並**每行程只出聲一次**「未知模型」；寫入 5 分鐘 1.25、1 小時 2.0（Opus／Sonnet／Haiku／Fable 同）；模型名以子字串家族比對（`opus-5-5`、`sonnet-5-5`…，大小寫不拘、含日期後綴）；`<synthetic>` 不計入 | R-4.5.15-2 | D1 | CT-1 |
| REQ-CT-02 | 單一家靜態鎖：`tools/lib/**/*.py` 以 AST 掃描，任何名稱（`W_CR`、`READ_WEIGHT`、`RC`、`READ_W*`…）被賦以讀價數值字面（0.1／0.05／0.025），或算式含「`0.1 *`／`* 0.1`」的讀價用法者列為違規；白名單＝`costmodel.py` 係數表一個區塊。其餘五處（premium、keepwarm、longwait、wastecensus/reader、qw_calc）改 import；`wastecensus` 可 import `sessionctl.costmodel`（反向仍禁，裁決 A-8） | R-4.5.15-2 ② | D1 | CT-1 |
| REQ-CT-03 | `AUTOSDD_WATCH_AGENT_CTX_TOKENS` 退役：出廠值移除、`ENV_SPEC` 不再有它、`resolve_cfg` 讀到有設值（任何值，含 150000、200000）只在 stderr 出一行「已退役、不生效」且**不拋、不影響 `ctx_max`**；舊 `.env` 不壞；`switch._DOWNWARD_ONLY`／`switch_thresholds.WATCH_CTX_KEY` 改為退役常數（只用於出聲） | R-4.5.15-1、-3① | D2 | CT-1 |
| REQ-CT-04 | 子代理品質硬線 `AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS`＝700,000（只准下修）：agent 上下文 ≥ 硬線 ⇒ `budget`（事件名沿用）；處置字面＝「代理接近模型窗（autocompact 會丟上下文）：TaskStop＋派新代理接它最後的 WIP 提交與報告」，不含「續下去每輪都更貴」；`--ctx-max` 只准下修（大於生效值退回並出聲）；env 設值大於 700,000 退回 700,000 並出聲 | R-4.5.15-3② | D2a | CT-2 |
| REQ-CT-05 | 租金事件 `rent`（只叫醒、不停）：`A_agent＝Σ_i read_weight(model_i, c_i)·max(0, c_i − S_sub)`（逐呼叫、`message.id` 去重、`<synthetic>` 不計），`A_agent ≥ R_sub·(1+q_sub)` ⇒ watch 以 `WATCH_VERDICT=rent` 結束；`S_sub`／`R_sub`／`q_sub` 取 `…_STEADY_CTX_TOKENS`＝100,000、`…_REBUILD_UNITS`＝500,000、`AUTOSDD_WATCH_AGENT_Q`＝1.0（非 >0 有限數退回出廠並出聲）；同代理以 `trace_dir()/watch/<sid>.rent.json` 閂鎖限一次（閂鎖損毀／不可寫 ⇒ 不重複叫醒也不拋，失效往少叫走）；量不到（無 usage）不判；處置字面含「預設是讓它做完」與兩種例外判準 | R-4.5.15-3③ | D2b | CT-2 |
| REQ-CT-06 | 事件先後固定 `ORDER＝(handed_over, quota, budget, stall, overrun, rent, resume, keepwarm, cap, idle)`；`decide` 同輪多事件只回先後第一個；額度（quota）永遠最先，rent 排 overrun 之後；watch 事件名集合與 `WATCH_VERDICT=` 對應表同步 | R-4.5.15-3④、-6① | D2 末 | CT-2 |
| REQ-CT-07 | `roster.resume_gate` 先判冷熱（`cachestate.cache_state`，子代理 5 分鐘）：**熱 ⇒ 一律放行（互動與無人窗口一致）**；冷 ⇒ 僅當 `write_weight(model,c,5m)·c > R_sub·(1+q_sub)`（出廠＝c > 800,000；Sonnet／Opus 5.5 同）才阻斷（無人窗口 rc 2 不可逃；互動 rc 2 可帶合格 `續棒理由：` 放行並落痕跡）；`AUTOSDD_RESUME_AGENT_TOKENS` 語意改為「冷續棒臨界上下文」，出廠值由公式導出（800,000）、只准下修；解析不到／例外一律 `(0,"")`（fail-open）；跨 session 舊代理一律不續屬**交接包硬規則（散文）**，現行程式面查無該代理即 fail-open，本棒不改（見 §9 疑義 D） | R-4.5.15-4 | D5 | CT-1 |
| REQ-CT-08 | 主控 C 列累積器 `premium` 逐呼叫以 `read_weight(model, c)` 累積；B（`AUTOSDD_SWITCH_STEADY_CTX_TOKENS`）、`q_b`、安全邊界八條、防抖、硬線 850,000、`KEEPWARM_MIN_CTX` 全不變；`premium` 狀態檔 `STATE_VERSION` 升版（舊累積值以舊係數算，不得與新係數混加 ⇒ 版本不符即重算）；凍結母體金標（M-K／M-SW）以新係數同 commit 重算 | R-4.5.15-1、-2③ | D6、D7 | CT-1 |
| REQ-CT-09 | 保溫 F1 上限 `n*＝floor(W_CC1·c/(2·rc·c+P_FIX))`（`keepwarm`／`sections_keep` 同式）與 `longwait` F2 分段上限 `n_s*＝floor(W_CC5·c/(rc·c+1500))` 的 `rc` 讀 `read_weight(model, c)`；`qw_calc.ping_unit(c)`＝`2·rc·c+P_FIX` 同源；c＝300,000 的 Opus 逐字稿 n* 由 0.1 時的 ⌊600000/(60000+4500)⌋＝9 升為 ⌊600000/(30000+4500)⌋＝17（以 `floor` 算，Developer 以現行 P_FIX 重算寫進 AT） | R-4.5.15-2 | D1、D8 | CT-1 |
| REQ-CT-10 | 量測 `waste_census --agent-rent-metrics`：M-CT1（被硬線／rent 後 TaskStop 的子代理件數與已付單位）、M-CT2（接手代理重建成本 R_sub 校準；以描述或任務書指向前代理 HB 配對）、M-CT3（越線後剩餘呼叫分佈：中位／p75／max）、M-CT4（rent 重放表：rc×R 的「換新划算件數／淨省」）、M-CT5（額度權重回歸：`quota_burn.jsonl` 五小時百分比增量對同窗加權單位，比較 rc＝0.05 與 0.1 兩組擬合度）；另輸出 `COEFF model=… rc=… wc5=… wc1=… tier=…` 每個見到的模型一行；`reader` 改讀 D1 後 M-K1～M-K9、M-SW1～5 金標同 commit 重算；無資料不拋、印「資料不足」 | R-4.5.15-6④、-7 | D10 | CT-0 |
| REQ-CT-11 | 專職代理檢查點制（SD 另立；R-4.5.15-5）：①`.claude/agents/autosdd-specialist.md` 本文不含「到 N 萬就停手」「watch 在 20 萬會叫醒主控把你停掉」字面；含「檢查點」「15 萬、30 萬、45 萬」「wip」「60 萬」「收尾交卷」；②`TestAutosddSpecialistAgentLock` 的 `_BODY_KEYS` 以 `"15 萬"`→`"檢查點"` 換鍵（`test_doc_loc_baseline_freshness_r60.py:7199,7239`）；③`waste_census --agent-checkpoints`（主控 2026-12-24 裁決改判準：提交時機以可驗收段落為準、不綁上下文數字）：改碼代理（Write／Edit 非報告非暫存目錄之檔，或有任何 `git commit`、含 `-F`）最後一次改碼之後須有提交、且有寫過報告／進度檔（全路徑含 report／報告／progress／進度）；唯讀代理只看報告；沒改碼又沒跨 15 萬者不受檢；跨 15／30／45 萬當下即不再呼叫工具且前述未做到＝`stopped`；到 60 萬後須出現收尾（交卷）訊息；輸出每支 `CHECKPOINT sid= agent= crossed=[…] wip=… report=… continued=… verdict=ok|miss|stopped`；④主控任務書不含上下文數字：靜態鎖掃根 `CLAUDE.md`〈派工模型〉與任務書範本字面不含「N 萬…停手」；census 抽樣近 14 天 Agent 任務書，列出含上下文停手數字者 | R-4.5.15-5 | D3、D4 | CT-3、CT-0 |
| REQ-CT-12 | 固定上下文線機械盤點（R-4.5.15-1 驗收）：`waste_census --ctx-line-audit` 掃 `tools/lib/**`（含 env 鍵、`ctx_tokens >= <字面或鍵>` 比較）、`.claude/agents/**`、根 `CLAUDE.md` 派工段，列出所有「上下文 ≥ N 即停／即換」；白名單＝`AUTOSDD_SWITCH_HARD_CTX_TOKENS`、`AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS` 與成本判準本身（`boundary_due`、`rent`、`resume_gate` 冷續臨界）；非白名單即違規（rc 1，指名檔:行）；同一函式亦供單元測試鎖（`tools/tests/test_ctxthreshold_*`） | R-4.5.15-1 | D2、D4 | CT-0 |
| REQ-CT-13 | 額度不變式：成本判準不放寬任何額度閘——①watch `quota` 優先（REQ-CT-06）；②配速床、park、HALT、`NODISPATCH` 擋派工、`overrun` 牆鐘、`QuotaVerdict` 既有行為與測試**不改且綠**（名單見 §7.3、回歸鎖 AT-CT-30）；③本契約新增的 `rent`／`budget`／`resume_gate` 分支不讀任何額度判決欄位、也不因「上下文便宜」讓額度閘放行；④quota 與 rent 同輪成立只出 quota | R-4.5.15-6①②③ | D9 | CT-2、CT-4 |
| REQ-CT-14 | 設定面：`ENV_SPEC` 退役 1 鍵、新增 4 鍵（`HARD_CTX`／`STEADY_CTX`／`REBUILD_UNITS`／`Q`）、`RESUME_AGENT_TOKENS` 說明改語意；`.env.example` 重生新鮮；`env.shared`／`.env` 若含退役鍵由主控手刪（不在本契約改檔）；舊鍵在 `.env.example` 不再出現 | R-4.5.15-3①、-4 | D2、D5 | CT-1 |
| REQ-CT-15 | 觀察期判讀（R-4.5.15-7）：`waste_census --agent-rent-metrics --switch-metrics --since-days 14` 末段印 `CT_OBSERVE_VERDICT=ok｜reopen`，附逐項：M-CT1 硬線停 ≤1、子代理越 20 萬完成率 ≥ 95%、主控 C 列到期中位 ≥ 450,000、M-K6 手動換手占比不升、額度 NODISPATCH 次數與週額度斜率不升；`reopen` 另列觸發條件（M-CT5 顯示額度權重 ≥ 0.1；任一子代理在硬線前被 harness autocompact；越線代理 QA 退件率顯著高於未越線者〔資料不足則標「未量」，不算觸發〕）；只判讀、不接任何閘 | R-4.5.15-7 | 2.24.5 | CT-0 |

## 2. PRD 追溯（R-4.5.15-x → REQ-CT）

| PRD | 內容 | REQ-CT | 備註 |
|---|---|---|---|
| R-4.5.15-1 | 原則：大小不是停／換理由；三種理由；機械盤點；M-CT1 ≤1 | 03、08、12（＋15 的 M-CT1 判讀） | PRD 驗收「靜態鎖」＝REQ-CT-12；「重放驗收」＝E2E-CT-07(b) |
| R-4.5.15-2 | 讀價係數單一家、依模型 | 01、02、08、09、10（COEFF 行） | Haiku 分級語意見 §9 疑義 A |
| R-4.5.15-3 | 子代理固定線退役、硬線、rent、事件先後 | 03、04、05、06、14 | PRD 建議對應 REQ-CT-03～06；SD 增 14（設定面） |
| R-4.5.15-4 | SendMessage 續棒閘 | 07 | 跨 session 舊代理現況＝散文規則，§9 疑義 D |
| R-4.5.15-5 | 檢查點制、任務書不寫數字 | **11（SD 新立）**、12（任務書靜態盤點的一半） | PRD 標註「SD 另立 REQ」 |
| R-4.5.15-6 | 額度不變式、M-CT5、再開條件 | 06、10（M-CT5）、13、15（reopen） | PRD 建議 06／10；SD 增 13 專責不變式 |
| R-4.5.15-7 | 追溯與撤回門檻 | 10、15 | 15 專責判讀行 |

## 3. 驗收測試（AT；每個 REQ ≥1 AT；測試檔皆新檔以避開既有棘輪檔，舊測試的改值見 §7.2）

測試檔：`tools/tests/test_ctxthreshold_coeff.py`（A 組）、`test_ctxthreshold_watch.py`（B 組）、`test_ctxthreshold_resume.py`（C 組）、`test_ctxthreshold_census.py`（D 組）、`test_ctxthreshold_agentdoc.py`（E 組）；測試名＝`test_at_ct_NN_<語意>`（下表 AT 號即測試名前綴）。

### 3.1 A 組：`test_ctxthreshold_coeff.py`（REQ-CT-01、02、08、09）

| AT | REQ | 輸入 | 預期 |
|---|---|---|---|
| AT-CT-01 | 01 | 表驅動：`claude-opus-5-5`／`claude-sonnet-5-5-20261001`／`CLAUDE-OPUS-5-5`（c＝1、300,000、900,000） | `read_weight` 全為 0.05；大小寫與日期後綴不影響 |
| AT-CT-02 | 01 | `claude-fable-5-2`、`claude-mythos-5-0` | 0.025 |
| AT-CT-03 | 01 | `claude-haiku-5-5`：c＝100,000／100,001 | `price_tier`＝1／5；`read_weight`＝0.1／0.5；`write_weight(…,5m)`＝1.25／6.25；`write_weight(…,1h)`＝2.0／10.0 |
| AT-CT-04 | 01 | 模型 `claude-foo-9`、`None`、`""`，連呼 3 次 | 皆 0.1；stderr 恰 1 行含「未知模型」及該名稱；`None`／`""` 另算同一次（量不到不單獨出聲兩次）；`<synthetic>` 回 0 貢獻、不出聲 |
| AT-CT-05 | 01 | `write_weight`：Opus／Sonnet 5m／1h | 1.25／2.0 |
| AT-CT-06 | 02 | 對真樹 `tools/lib/**/*.py` 跑 `ctx_line_audit.coefficient_literals()` | 空（違規 0）；白名單檔＝`costmodel.py` |
| AT-CT-07 | 02 | tmp 樹植入 `keepwarm.py` 副本含 `W_CR = 0.1`、`premium.py` 含 `READ_WEIGHT = 0.05`、`x.py` 含 `cost = 0.1 * c` | 三筆全被指名檔:行；非讀價名稱的 0.1（如 `COMPACT_RATIO = 0.6`、`timeout = 0.1`）不誤報 |
| AT-CT-08 | 02、09 | `import` 檢查：`keepwarm`、`premium`、`longwait`、`wastecensus.reader`、`qw_calc` 均不再有模組屬性 `W_CR`／`READ_WEIGHT`（改以 `costmodel.read_weight` 取） | 屬性不存在（`hasattr` 為假）；`wastecensus` 內無 `from ..sessionctl` 反向（`sessionctl` 不 import `wastecensus`）依裁決 A-8 的既有鎖仍綠 |
| AT-CT-09 | 08 | 同一合成主控逐字稿（Opus、c＝450,000×N 呼叫、B＝150,000）：rc 注入 0.1 與 0.05 | 累積器 A 相差正好 2 倍；`boundary_due` 到期呼叫序號不同（0.05 較晚） |
| AT-CT-10 | 08 | 舊版 `premium` 狀態檔（`STATE_VERSION` 舊值）＋新碼 | 不沿用舊累積值、重算；不拋 |
| AT-CT-11 | 08 | `boundary_due` 的 `AUTOSDD_SWITCH_STEADY_CTX_TOKENS`、`AUTOSDD_SWITCH_BOUNDARY_Q`＝2.0、`AUTOSDD_SWITCH_HARD_CTX_TOKENS`＝850,000、`KEEPWARM_MIN_CTX`＝30,000、`OBSERVED_AUTOCOMPACT_MIN`＝881,938 | 出廠值逐一等於 ADR D6／D7（不變式） |
| AT-CT-12 | 09 | c＝300,000 Opus：`keepwarm.n_star`（名稱以現行為準）、`sections_keep` F1、`qw_calc` 單價 | 三處 n* 相等、且等於 `floor(2.0·300000/(2·0.05·300000+4500))`；Sonnet 4.x（未知／舊世代）取 0.1 時值較小 |
| AT-CT-13 | 09 | `longwait` F2 分段上限 c＝300,000 | `floor(1.25·c/(rc·c+1500))` 與 rc＝0.05；c 大時趨近 25 而非舊註解的 12（改註解與算式同源） |

### 3.2 B 組：`test_ctxthreshold_watch.py`（REQ-CT-03～06、13、14）

| AT | REQ | 輸入 | 預期 |
|---|---|---|---|
| AT-CT-14 | 03 | `resolve_cfg({"AUTOSDD_WATCH_AGENT_CTX_TOKENS": "150000"})` | `ctx_max`＝700,000；stderr 含「已退役」；不拋 |
| AT-CT-15 | 03 | 合成子代理 ctx＝202,008，env 設 150000／200000／未設，`decide(…)` | 三者皆**不含** `budget` |
| AT-CT-16 | 03、14 | `ENV_SPEC` 內容 | 無 `AUTOSDD_WATCH_AGENT_CTX_TOKENS`；有新四鍵與出廠值 700000／100000／500000／1.0 |
| AT-CT-17 | 04 | ctx＝699,999／700,000／700,001 | 不觸發／觸發／觸發；明細含上下文數與代理標籤 |
| AT-CT-18 | 04 | `resolve_cfg({HARD:"900000"})`、`ctx_max=900_000` | 皆 700,000 並 stderr 一行；`{HARD:"500000"}`→500,000；`ctx_max=120_000`→120,000 |
| AT-CT-19 | 04 | `DISPOSAL["budget"]` 字面 | 含「autocompact」「WIP」；**不含**「每輪都更貴」 |
| AT-CT-20 | 05 | Sonnet 逐呼叫 c＝300,000（每呼叫貢獻 0.05·200,000＝10,000）：99／100 次 | `A_agent`＝990,000／1,000,000；rent 不觸發／觸發（門檻 500,000×(1+1.0)＝1,000,000，含等號） |
| AT-CT-21 | 05 | 同 message.id 重複列 100 筆、c≤S_sub 的呼叫、`<synthetic>`、無 usage | 皆不累積；全程不觸發 |
| AT-CT-22 | 05 | 未知模型（rc 0.1）c＝300,000 | 50 次即觸發（係數單一家驅動） |
| AT-CT-23 | 05 | 閂鎖：同 sid 同代理跨門檻後第二輪 `decide`；另一代理 B 跨門檻 | 第二輪不再出 rent；B 自己觸發一次；`<sid>.rent.json` 內含兩個代理鍵與觸發時戳；閂鎖檔損毀／唯讀目錄 ⇒ 不拋、不重複叫醒 |
| AT-CT-24 | 05 | env 非法值（`0`、`-5`、`abc`、`inf`）設 STEADY／REBUILD／Q | 各自退回出廠並 stderr 一行 |
| AT-CT-25 | 05 | `DISPOSAL["rent"]` | 含「預設是讓它做完」「30 次呼叫內收尾」「TaskStop＋拆小重派」 |
| AT-CT-26 | 06 | `watch.ORDER` | 恆等於 `("handed_over","quota","budget","stall","overrun","rent","resume","keepwarm","cap","idle")` |
| AT-CT-27 | 06、13 | 同輪：quota＋rent＋budget＋stall＋overrun 全成立，逐一拿掉最前者 | `decide` 依序回 quota→budget→stall→overrun→rent；rent 與 overrun 並存回 overrun；quota 與 rent 並存回 quota |
| AT-CT-28 | 13 | `rent`／`budget` 分支原始碼不 import `quota`／`quotawall`（AST 掃 `watch.py` 的 rent 判函式） | 無額度欄位讀取；rent 判式不含 `quota_hit` 參數 |
| AT-CT-29 | 14 | `.env.example` 新鮮度鎖（既有鎖，重生後） | 綠；檔內無 `AUTOSDD_WATCH_AGENT_CTX_TOKENS`；有新四鍵 |
| AT-CT-30 | 13 | 既有額度閘測試名單（§7.3）在新碼上原樣執行 | 不改、全綠（回歸鎖，列入交卷自查輸出） |

### 3.3 C 組：`test_ctxthreshold_resume.py`（REQ-CT-07）

沿用 `test_sessionctl_cachegate.py` 的 `_Fence`、`_rec(ctx, minutes_ago, …)`、`NOW`；快取冷熱邊界沿用 AT-TW（269 秒熱／270 秒冷）。

| AT | REQ | 輸入 | 預期 |
|---|---|---|---|
| AT-CT-31 | 07 | 熱（閒置 1 分）ctx 600,000：互動、無人窗口各一 | 皆 `(0,"")`（無人窗口舊行為「不論冷熱擋」已改） |
| AT-CT-32 | 07 | 冷（閒置 10 分）ctx 300,000：互動、無人窗口 | 皆 `(0,"")` |
| AT-CT-33 | 07 | 冷 ctx 800,000／800,001／850,000：互動、無人窗口 | 800,000 放行（1.25×800,000＝1,000,000 不大於）；800,001 與 850,000 皆 `(2, 訊息)`；訊息含上下文數、閒置分鐘、快取壽命 5m、改派新代理步驟 |
| AT-CT-34 | 07 | 冷 850,000＋`續棒理由：<≥8 字>`：互動／無人窗口 | 互動放行並落 `resume_gate_override`；無人窗口仍 rc 2（逃生口無效）；理由不足 8 字仍擋 |
| AT-CT-34b | 07 | `AUTOSDD_RESUME_AGENT_TOKENS`＝500,000／900,000；冷 ctx 600,000 | 500,000 時擋（只准下修生效）；900,000 時退回導出值 800,000 並出聲（600,000 放行） |
| AT-CT-34c | 07 | 目標代理不在目前 sid 的 roster（跨 session 舊代理）／meta 讀不動／例外 | `(0,"")`（characterization：現況行為不變，§9 疑義 D） |

### 3.4 D 組：`test_ctxthreshold_census.py`（REQ-CT-10、12、15）

凍結母體快照 `tools/tests/fixtures/ctxthreshold/agent_population_20261217.json`（由 CT-0 以 `waste_census` 掃描器自真逐字稿萃取：每支子代理的 sid、agent、model、峰值上下文、越線後剩餘呼叫數、下場 killed／completed／unknown、已付單位；內容為 ADR §2.24.1 (c)(d) 的 14 天母體摘要；**不含逐字稿原文**）。

| AT | REQ | 輸入 | 預期 |
|---|---|---|---|
| AT-CT-35 | 10 | 凍結母體 → M-CT1（舊線＝20 萬重放） | 14 天：越 20 萬 87 支、被停 21 支（ADR (c)）；已付單位與 ADR 表一致（以快照期望值鎖，差異寫進入帳列，不為湊數改口徑） |
| AT-CT-36 | 10 | 同母體 → 新判準重放（硬線 70 萬＋rent） | M-CT1（新）＝0 或 ≤1；列出被硬線停的件數與已付單位 |
| AT-CT-37 | 10 | M-CT4 表：rc∈{0.05,0.1}×R∈{150,000、500,000}，X＝20 萬、S1＝10 萬 | 與 ADR (d) 表：`rc=0.05,R=500000` 打平 100 次、划算 4／87、淨省 −27,825,000；`rc=0.05,R=150000` 37／87、+2,625,000；`rc=0.1,R=500000` 26／87、−12,150,000 |
| AT-CT-38 | 10 | M-CT3 | 越線後剩餘呼叫中位 24、p75 62、max 128（14 天快照） |
| AT-CT-39 | 10 | M-CT5 以假 `quota_burn.jsonl`（已知權重 0.1 生成）＋同窗加權單位 | 回歸偏向 0.1 組；以權重 0.05 生成則偏向 0.05；樣本 <N 印「資料不足」不拋 |
| AT-CT-40 | 10 | 合成逐字稿含 Opus、Sonnet、Haiku（c＝120,000）、未知模型 | `COEFF` 行每模型一行：0.05／0.05／0.5（tier 5）／0.1；未知模型 stderr 一次 |
| AT-CT-41 | 10 | 凍結 autoswitch 母體（`fixtures/autoswitch/population-20261205.golden.json`） | 金標重算後 M-K／M-SW 輸出等於新金標；舊金標值（含 0.1 的 F 校準中位 445,881）不再出現於輸出 |
| AT-CT-42 | 12 | `ctx_line_audit` 對真樹（`tools/lib/**`、`.claude/agents/**`、根 `CLAUDE.md` 派工段） | 非白名單固定線＝0；白名單內 `AUTOSDD_SWITCH_HARD_CTX_TOKENS`、`..._WATCH_AGENT_HARD_CTX_TOKENS` 被辨識為合法 |
| AT-CT-43 | 12 | tmp 植入：`if ctx_tokens >= 200000: stop()`；env 鍵 `AUTOSDD_FOO_CTX_TOKENS` 且被當停線；`.claude/agents/x.md`「到 15 萬就停手」 | 三筆全指名；白名單鍵不誤報 |
| AT-CT-44 | 15 | 合成觀察輸入（M-CT1 硬線停 2／完成率 90%／C 列中位 400,000／M-K6 升） | `CT_OBSERVE_VERDICT=reopen` 並逐項列未達；全達標 ⇒ `ok`；「QA 退件率」無資料標「未量」且不單獨觸發 reopen |

### 3.5 E 組：`test_ctxthreshold_agentdoc.py`（REQ-CT-11）

| AT | REQ | 輸入 | 預期 |
|---|---|---|---|
| AT-CT-45 | 11 | 真檔 `.claude/agents/autosdd-specialist.md` 本文 | 不含 `到 **15 萬** token 就停手`／「20 萬會叫醒主控」；含「檢查點」「30 萬」「45 萬」「wip」「60 萬」 |
| AT-CT-46 | 11 | 根 `CLAUDE.md` 〈派工模型〉段與任務書範本字面 | 不含 `N 萬…停手` 型字樣；含「上下文規則依專職代理本文（檢查點制）」 |
| AT-CT-47 | 11 | `--agent-checkpoints` 對合成專職逐字稿：①改碼、提交、報告齊且繼續做；②跨 15 萬後直接收尾交卷、無提交無報告；③沒提交沒報告但繼續做；④到 60 萬仍未收尾；⑤改碼後很多次呼叫才提交／其後又改碼未提交；⑥`git -C … commit -F`＋報告全路徑；⑦唯讀代理只寫報告、寫在暫存 work 目錄的檔不算改碼 | ① `ok`；② `stopped`；③ `miss`；④ `miss`；⑤ `ok`／`miss`；⑥ `ok`；⑦ `ok`（`role=reader`），小型唯讀不受檢；輸出行格式固定（末欄 `role=`）、rc：全 ok 0、有 miss／stopped 1 |
| AT-CT-48 | 11 | `TestAutosddSpecialistAgentLock` 換鍵後的既有三個突變（`name`／`body`／`root_md`） | 仍各自轉紅（`15 萬`→`檢查點` 換鍵後鎖力不降） |

> 計數說明：上表 AT 號含 `34b`／`34c` 兩個插入號與 AT-CT-35 的 14 天快照斷言；§8.3 以機械重數為準（交卷時 Developer 以實際測試名重數並回寫表頭，差異不得以刪 AT 補）。

## 4. 真機 E2E（每個 REQ ≥1 個；RealVerify 家族 `ctxthreshold`，案例檔 `tools/lib/realverify/cases/ctxthreshold.py`，id `RV-CT01`～`RV-CT10`；`RV-CT11`、`RV-CT12` 住 `ctxthreshold_c.py`；`RV-CT05`／`07`／`09` 住 `ctxthreshold_census.py`）

**共通**
- 全部真行程：`python tools/sessionctl.py watch …`、`python tools/probe/waste_census.py …`、真 PreToolUse hook 行程（`sessionctl_guard`，參考 `cases/sessionctl_gates.py:74` 的 SendMessage 案）；不 monkeypatch 被測模組、不改被測碼。
- 合成子代理逐字稿工廠仿 `cases/sessionctl_watch.py` RV-W7（`rv_w7`：`<projects>/slug/<sid>/subagents/agent-<id>.jsonl`＋`.meta.json`，`usage` 的 `cache_read_input_tokens` 撐上下文，`timestamp` 取當下）；每筆含 `message.id`、`message.model`（Opus／Sonnet／Haiku／未知）與遞增的 `message.id` 以供去重與逐呼叫累積。
- watch 案例一律 `--projects-dir <tmp>`、`--poll-sec 1`、`--stall-min 20`，沙盒 `trace_dir`（`sb` 提供）；**無判決的斷言**＝觀察心跳檔（`watch.heartbeat_path`）mtime 前進 ≥ 5 輪且輸出無 `WATCH_VERDICT=`，再由案例終止自己啟動的 watch pid（只停自己起的，不動別的行程）。
- 額度＝T5 端點替身（`cases/prd_px_lib.py`；`quotawall_watch.py` 的 `_rig` 沿用）；不燒真額度。
- 逐字稿重放（CT-05、CT-07）以案例自建合成檔為常態半；「真 14 天本機母體」半只讀 `~/.claude/projects`，缺檔／少於門檻樣本時判 ENV（不判 PASS、不判 FAIL），常態半恆可跑。
- 凡依賴真模型呼叫的步驟（CT-05(c) 真 `claude -p` 變體）先斷言逐字稿確有該 `tool_use`，沒有判 ENV；opt-in 才跑，未 opt-in ⇒ ENV。
- 結果入 `RealVerify_Result_Ledger.md`（主控寫）；PASS 條件＝每個子項（a）（b）… 皆過。

| E2E | REQ | 載具與步驟 | 斷言 |
|---|---|---|---|
| E2E-CT-01 | 03、04 | **202,008 不觸發 budget**。真 `sessionctl watch`。(a) 合成 Sonnet 子代理 ctx＝202,008（最新 timestamp＝當下），未設 env；(b) 同上、行程環境 `AUTOSDD_WATCH_AGENT_CTX_TOKENS=150000`；(c) 同上、`=200000` | 三者皆在 ≥5 輪輪詢內**無** `WATCH_VERDICT=budget`、心跳檔存在且 `ctx_max` 欄＝700000（(b)(c) 的 stderr 另見 CT-06）；案例結束終止 watch pid |
| E2E-CT-02 | 04、06 | **70 萬硬線**。真 watch，合成 Opus 子代理：(a) ctx＝699,999；(b) 700,000；(c) 700,000 但行程環境 `AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS=900000`；(d) ctx＝150,000 且帶 `--ctx-max 120000` | (a) 無判決；(b) rc 0、`WATCH_VERDICT=budget`、明細含 `700,000`、處置含「autocompact」「WIP」且不含「每輪都更貴」；(c) 退回出廠 ⇒ 同 (b) 且 stderr 一行「只准下修／退回」；(d)＝`budget`（處置同硬線版） |
| E2E-CT-03 | 05 | **rent 閂鎖一次**。真 watch，env 以出廠鍵縮小（`…_REBUILD_UNITS=2000`、`…_STEADY_CTX_TOKENS=100000`、`Q=1.0` ⇒ 門檻 4,000；Sonnet 每呼叫 c＝300,000 貢獻 10,000 ⇒ 1 呼叫即越）：(a) 代理 A 合成 1 筆；(b) 重掛同 sid watch（同代理 A 不增筆）；(c) 另放代理 B 合成 1 筆再掛；(d) 閂鎖檔 `trace_dir()/watch/<sid>.rent.json` 檢視 | (a) rc 0、`WATCH_VERDICT=rent`、處置含「預設是讓它做完」；(b) 不再出 rent（≥5 輪無判決，心跳存活）；(c) 出 rent 且明細只列 B；(d) 檔存在、含 A、B 兩鍵與觸發時戳；rent 判決的前一行含 A_agent 與門檻數 |
| E2E-CT-04 | 07 | **續棒熱放行／冷依成本**。真 hook 行程（`sessionctl_guard`，PreToolUse `SendMessage`；payload `to`＝合成代理，逐字稿放沙盒 projects）。(a) 熱（最新記錄＝1 分前）ctx 600,000，互動環境；(b) 同 (a) 但 `AUTOSDD_UNATTENDED=1`；(c) 冷（最新記錄＝10 分前）ctx 300,000，互動＋無人各一；(d) 冷 850,000，互動與無人各一；(e) (d) 互動＋`續棒理由：上一棒只差一個檔未寫完`；(f) 目標代理不在本 sid | (a)(b)(c) rc 0 且無輸出；(d) rc 2、訊息含「續棒成本閘」「改派新代理」「850,000」「5m」；(e) 互動 rc 0 並有 `resume_gate_override` 痕跡，無人窗口仍 rc 2；(f) rc 0（現況行為，§9 疑義 D）；hook 行程環境不含任何 `*_OFF` |
| E2E-CT-05 | 11 | **專職代理檢查點逐字稿重放**。(a) 案例自建三份合成專職逐字稿（合規：跨 15 萬後 `git commit -m "wip: …"` 的 Bash tool_use＋對報告檔 Edit＋後續仍有 tool_use；停手型；缺 wip 型），餵真行程 `waste_census --agent-checkpoints --projects-dir <tmp>`；(b) 真檔 `.claude/agents/autosdd-specialist.md` 與根 `CLAUDE.md` 派工段做同一行程的 `--ctx-line-audit`；(c)【opt-in、`long`、未 opt-in ⇒ ENV】沙盒真 `claude -p`（模型 haiku，`--agents` 帶專職代理本文）讀大檔撐上下文跨 15 萬後觀察 wip 提交與繼續工作 | (a) 合規 `verdict=ok` rc 0；停手型 `stopped`、缺 wip 型 `miss`，整體 rc 1 且各指名 agent；(b) 守衛面本文含檢查點、無舊停手字面，rc 0；(c) 逐字稿確有 `git commit` 且訊息含 `wip`、其後仍有 `tool_use`（ENV 分支依 §6 末段另列） |
| E2E-CT-06 | 03、14 | **舊 env 退役**。真 watch：(a) 行程環境 `AUTOSDD_WATCH_AGENT_CTX_TOKENS=200000`＋ctx＝300,000 子代理；(b) 真跑 `.env.example` 新鮮度檢查（既有檢查入口，Developer 現查）；(c) 真讀 `ENV_SPEC` 輸出（`python tools/…` 既有列印入口或 `quota_policy_env` 轉印；以現行入口為準） | (a) stderr 含「已退役」、無 `WATCH_VERDICT=budget`（行為同未設）、rc 同未設；(b) 綠且檔內無退役鍵；(c) 無舊鍵、四新鍵出廠值正確 |
| E2E-CT-07 | 08、10、15 | **讀價係數重放主控 C 列到期點＋M-CT1 重放**。真 `waste_census`。(a) 凍結母體（`fixtures/autoswitch/population-20261205`）`--replay-switch-boundary`：以 rc＝0.1（對照組，案例以環境鉤之外的既有旗標或舊係數表副本——Developer 定：`--read-weight` 覆寫旗標僅限 `--replay-*`、不進產品閘）與出廠（0.05）各跑；(b) 真 14 天本機母體 `--agent-rent-metrics --since-days 14`；(c) M-CT4 表；(d) `--agent-rent-metrics --switch-metrics` 末段判讀行 | (a) 0.05 組到期 session 數 ≤ 0.1 組且到期點中位 ≥ 450,000（ADR (e)：0.1→18 支／中位 330,057；0.05→2 支／中位 468,068，於凍結母體重釘期望值並在入帳列寫差異）；(b) 越線（20 萬）母體件數、被舊線停件數與 ADR (c) 表同量級，**案例自己獨立從逐字稿數出的「到硬線 700,000」子代理件數＝工具報的「硬線停」件數**（原判準「真母體 M-CT1 ≤ 1」撤除：那是營運數字，2026-12-30 實測 4 支為 12-24～25 全速期大任務、案例外獨立腳本複數相符，工具沒算錯；REQ-CT-15 本就寫只判讀、不接閘）；樣本不足判 ENV；(c) 與 ADR (d) 表三列一致；(d) 末行 `CT_OBSERVE_VERDICT=ok｜reopen` 存在且逐項帶判定；(e) 合成母體：到硬線 1 支印 `ok`、2 支印 `reopen`（≤1／＞1 兩側仍驗得到） |
| E2E-CT-08 | 06、13 | **quota 與 rent 並存只出 quota**。真 watch＋T5 額度替身（五小時 94%、reset 未來，使 quota 事件成立）＋rent 條件（同 CT-03 縮小參數）同輪成立。(a) 同輪 quota＋rent；(b) 同輪 quota＋budget（ctx＝700,000）；(c) 僅 rent（額度正常）；(d) 引用既有 `RV-QW11`、`RV-QW34` 在新碼上重跑 | (a)(b) 只出 `WATCH_VERDICT=quota`（先印 `QUOTAWALL_PLAN`），rent／budget 不單獨出現；(c) 出 rent；(d) 兩案 PASS（回歸，名單同 AT-CT-30） |
| E2E-CT-09 | 01、02、10、12 | **係數單一家與固定線盤點**。真 `waste_census`：(a) `--ctx-line-audit` 對真樹；(b) 案例複製真樹關鍵檔到 tmp 後植入違規（`W_CR = 0.1` 於 keepwarm 副本、`ctx_tokens >= 200000` 於 watch 副本、`.claude/agents` 副本「到 15 萬就停手」），對 tmp 樹跑 `--ctx-line-audit --root <tmp>`；(c) 合成 Opus／Haiku／未知模型逐字稿跑 `--agent-rent-metrics` 看 `COEFF` 行 | (a) rc 0、固定線 0；(b) rc 1、三處各被指名檔:行；(c) 四個模型各一行 `COEFF`（0.05／0.5／0.1），未知模型 stderr 恰一次「未知模型」 |
| E2E-CT-10 | 09 | **保溫 n* 隨係數**。(a) 真 `sessionctl keepwarm --sid <sid> --projects-dir <tmp> --min 1`（合成 Opus 主控逐字稿 c＝300,000，快取熱）：讀保溫帳 `trace_dir()/keepwarm/<sid>.json` 的 `n*`（欄名現查 `keepwarm.py` 帳模組，header 第 8 行述帳含 `n*`）；(b) 同 c 改未知模型（rc 0.1）；(c) 同行程 import `sections_keep.n_star`（c＝300,000，Opus／未知）比對 (a)(b)，並真跑 `waste_census --switch-metrics` 驗 rc 0＋含 M-K 段（WHY：census F1 段只印加權單位彙總、不印 n*，故 n* 同源改由同行程 import 斷言） | (a) `n*`＝`floor(2.0·300000/(2·0.05·300000+4500))`；(b) 較小且＝`floor(600000/(60000+4500))`；(c) 與 (a) 同式（census 與產品同源）；案例終止自己的 keepwarm pid |
| E2E-CT-11 | REQ-SS-12（OI-20261217-017 QA P1-1） | **同回覆串行前景等待**。真 PreToolUse hook（`sessionctl_guard`）＋仿實形子代理逐字稿（同一 `message.id` 的 thinking 與每個 tool_use 各占一行），回覆起於 173 秒前、兩個 `waitfor --max-sec 170`。(a) 第 2 個呼叫；(b) 第 1 個；(c) 第 2 個是短指令；(d) 回覆起於 5 秒前；(e) 主控；(f) 帶 `# keepwarm-ok:`；(g) 無人窗口帶豁免 | (a) rc 2、訊息含「一回合只發一個等待」、痕跡 `turn_wait`；(b)～(f) rc 0 且 stderr 空；(g) rc 2 |
| E2E-CT-12 | 04（OI-20261217-017 QA P2-2） | **主控 600,000 不因大小而動作**。真 hook：派工（PreToolUse `Agent`，兩支守衛）、Stop（封存閘）、出聲（PostToolUse 換窗線），窗 1,000,000。正對照同三處 860,000 | 600,000 三處皆不動作；860,000 三處皆動作（否則前者只是開關沒開） |

## 5. 突變（MU；每條必須讓指定測試轉紅；實跑輸出入證據檔）

| MU | 突變 | 必紅 |
|---|---|---|
| MU-CT-01 | `read_weight` 把 Opus／Sonnet 5.5 改回 0.1 | AT-CT-01、AT-CT-09、AT-CT-12、E2E-CT-07(a) |
| MU-CT-02 | Fable／Mythos 係數 0.025 改 0.05 | AT-CT-02 |
| MU-CT-03 | Haiku `price_tier` 門檻 `>100000` 改 `>=100000` 或乘數 5 改 1 | AT-CT-03、E2E-CT-09(c) |
| MU-CT-04 | 未知模型改拋例外或改 0.05 或每次出聲 | AT-CT-04 |
| MU-CT-05 | 在 `keepwarm.py` 重新寫 `W_CR = 0.1` | AT-CT-06、AT-CT-07、AT-CT-08、E2E-CT-09(b) |
| MU-CT-06 | `premium._step` 改回寫死 0.1 | AT-CT-09、E2E-CT-07(a) |
| MU-CT-07 | `premium.STATE_VERSION` 不升版（舊累積沿用） | AT-CT-10 |
| MU-CT-08 | `keepwarm` n* 的 rc 改常數 0.1／`sections_keep` 與 `keepwarm` 兩處不同源 | AT-CT-12、E2E-CT-10 |
| MU-CT-09 | `longwait` F2 分母改回 `0.1c` | AT-CT-13 |
| MU-CT-10 | `WATCH_AGENT_CTX_TOKENS` 有設時仍生效（`ctx_max`＝設定值） | AT-CT-14、AT-CT-15、E2E-CT-01、E2E-CT-06 |
| MU-CT-11 | 退役鍵被刪成「有設即拋」 | AT-CT-14（不拋斷言）、E2E-CT-06 |
| MU-CT-12 | 硬線出廠 700,000 改 200,000 | AT-CT-17、E2E-CT-01、E2E-CT-02 |
| MU-CT-13 | 硬線 `>=` 改 `>`（700,000 不觸發） | AT-CT-17、E2E-CT-02(b) |
| MU-CT-14 | 硬線 env 可上調（拿掉只准下修） | AT-CT-18、E2E-CT-02(c) |
| MU-CT-15 | `DISPOSAL["budget"]` 還原「續下去每輪都更貴」 | AT-CT-19、E2E-CT-02(b) |
| MU-CT-16 | rent 累積漏扣 `S_sub`（用 c 全額） | AT-CT-20、AT-CT-21、E2E-CT-03 |
| MU-CT-17 | rent 不以 `message.id` 去重 | AT-CT-21 |
| MU-CT-18 | rent 閂鎖不寫／同代理重複出 | AT-CT-23、E2E-CT-03(b)(d) |
| MU-CT-19 | rent 處置改「TaskStop」預設 | AT-CT-25、E2E-CT-03(a) |
| MU-CT-20 | `ORDER` 把 `rent` 排到 `overrun` 之前，或 `quota` 排到 `budget` 之後 | AT-CT-26、AT-CT-27、E2E-CT-08 |
| MU-CT-21 | `decide` 讓 rent 事件在 quota 成立時仍單獨出 | AT-CT-27、E2E-CT-08(a) |
| MU-CT-22 | `resume_gate` 無人窗口熱代理仍擋 | AT-CT-31、E2E-CT-04(b) |
| MU-CT-23 | `resume_gate` 冷判準仍用固定 150,000（不用成本公式） | AT-CT-32、AT-CT-33、E2E-CT-04(c)(d) |
| MU-CT-24 | 冷判準 `>` 改 `>=`（800,000 被擋）或係數用 0.1 | AT-CT-33 |
| MU-CT-25 | `resume_gate` 無人窗口 `續棒理由` 變有效 | AT-CT-34、E2E-CT-04(e) |
| MU-CT-26 | `AUTOSDD_RESUME_AGENT_TOKENS` 可上調 | AT-CT-34b |
| MU-CT-27 | 專職代理本文還原「到 15 萬就停手」 | AT-CT-45、AT-CT-48、E2E-CT-05(b) |
| MU-CT-28 | `--agent-checkpoints` 不判「之後仍有 tool_use」（停手型判 ok） | AT-CT-47、E2E-CT-05(a) |
| MU-CT-29 | `ctx_line_audit` 白名單過寬（放過非白名單固定線）或未掃 `.claude/agents` | AT-CT-42、AT-CT-43、E2E-CT-09(b) |
| MU-CT-30 | M-CT4 重放表仍以 rc 0.1 計、或 `CT_OBSERVE_VERDICT` 恆 ok、或 M-CT5 回歸恆回 0.05 | AT-CT-37、AT-CT-39、AT-CT-44、E2E-CT-07(c)(d) |

## 6. 逐功能 E2E 覆蓋表（每個 REQ ≥1 個真機 E2E）

| REQ | E2E | REQ | E2E | REQ | E2E |
|---|---|---|---|---|---|
| 01 | 09(c) | 06 | 02、08 | 11 | 05 |
| 02 | 09(a)(b) | 07 | 04 | 12 | 09(a)(b)、05(b) |
| 03 | 01、06 | 08 | 07(a) | 13 | 08 |
| 04 | 01、02 | 09 | 10 | 14 | 06(b)(c) |
| 05 | 03 | 10 | 07(b)(c)、09(c) | 15 | 07(d) |

覆蓋率 15／15；AT／MU 覆蓋：每個 REQ ≥1 AT、≥1 MU（逐表可查：01→MU-01～04、02→05、03→10～11、04→12～15、05→16～19、06→20～21、07→22～26、08→06～07、09→08～09、10→30、11→27～28、12→29、13→21、14→10、15→30）。

**ENV 可能分支與承接**（誠實揭露，同 TCS-QuotaWall §6 體例）：
- E2E-CT-05(c) 真 `claude -p` 檢查點變體：未 opt-in ⇒ ENV；常態半（(a)(b)）恆可跑，覆蓋 REQ-CT-11 的機械判準；(c) 未 PASS 時不得宣稱「真代理檢查點已驗」，PRD R-4.5.15-5 的行為半以 CT-0 `--agent-checkpoints` 對上線後真專職代理逐字稿的 14 天抽樣補（觀察期，不作結案條件）。
- E2E-CT-07(b) 14 天本機母體：本機樣本不足 ⇒ ENV；常態半（凍結母體 (a)(c)(d)）恆可跑。
- E2E-CT-04 為真 hook＋合成逐字稿，不是真 `SendMessage` 工具呼叫（真模型不可確定性觸發）；同型實證＝`cases/sessionctl_gates.py`。

## 7. 工作包與鎖持有面（鐵律七：每包列出要動的鎖的常數／史料／消費端住哪支檔；同持有面不並行；代理分支一律 `python tools/autopilot.py merge --branch <分支>`）

### 7.1 工作包表

| 序 | WP | 要動的檔（先 Grep 現查） | 鎖持有面（常數／史料／消費端） | 守衛面 | 並行 |
|---|---|---|---|---|---|
| ① | **CT-1 係數單一家＋env**（REQ-CT-01、02、07、08、09、14） | `tools/lib/sessionctl/{costmodel,premium,keepwarm,longwait,roster,qw_calc}.py`、`tools/lib/switch_thresholds.py`（`AGENT_TOKENS_KEY`、`WATCH_CTX_KEY` 退役、`_DOWNWARD_ONLY`）、`tools/lib/quota_policy_env.py`（`ENV_SPEC`：`:159` RESUME 語意、`:187` 退役、新四鍵）、`tools/lib/sessionctl/switch.py:25,33`（re-export）、`.env.example` 重生、`tools/lib/wastecensus/{reader,annotate,sections_cuts,sections_keep}.py`（只改 import 來源，**不含**新量測）、`tools/lib/realverify/cases/sessionctl_gates.py:74`（舊鍵案例改語意）、`tools/lib/wastecensus/report.py:168,181`（`M2b` 門檻說明） | **常數＝** `costmodel` 係數表（新唯一家）、`ENV_SPEC`、`switch_thresholds` 鍵集；**史料＝** ADR §2.18／§2.19／§2.20、TCS-SessionSwitch（n*、F2 數值）、TCS-AutoSwitch（REQ-AS-01 A 公式）、TCS-QuotaWall §3 S-3（`ping_pp` 以 `p(c)＝0.2c＋4500` 縮放，AT-QW-01／05／07 釘 c＝20 萬／30.9 萬數值）；**消費端＝** C 列（premium）、keepwarm、qw_calc、forward／park 文案、resume_gate、普查 reader。**先做** | **是**（`sessionctl/**`） | 先；與 CT-2 的 `watch.py` 不交集，但共用 `switch_thresholds`／`ENV_SPEC` ⇒ CT-2 須待 CT-1 合入 |
| ② | **CT-2 watch**（REQ-CT-03、04、05、06、13） | `tools/lib/sessionctl/{watch,watch_wake}.py`、`tools/tests/test_sessionctl_watch.py`（改值，§7.2）、`tools/lib/realverify/cases/sessionctl_watch.py`（RV-W4、RV-W7 改案）、新案例檔 `tools/lib/realverify/cases/ctxthreshold.py` 的 CT-01～03、06(a)、08 | **常數＝** `watch.ORDER`、`DISPOSAL`、`Cfg.ctx_max`（測試釘 200000 的鎖同 commit 改）、`rent` 閂鎖路徑常數；**史料＝** ADR §2.18 D1、根 `CLAUDE.md` 處置表、TCS-QuotaWall §4／§8（watch 事件文案）；**消費端＝** RealVerify watch 案例、主控 watch 處置表。CT-1 之後 | **是** | 與 CT-0 不交集可並行 |
| ③ | **CT-0 量測與盤點**（REQ-CT-10、12、15；REQ-CT-11 的 census 半） | `tools/lib/wastecensus/{agent_rent(新),ctx_line_audit(新),checkpoints(新)}.py`、`tools/probe/waste_census.py`（新旗標 `--agent-rent-metrics`／`--ctx-line-audit`／`--agent-checkpoints`；體例照既有 `--switch-metrics` 子指令）、`tools/tests/fixtures/ctxthreshold/`、`tools/tests/fixtures/autoswitch/population-20261205.golden.json`（金標重算）、`tools/tests/test_waste_census_*`（改值，§7.2）、`tools/lib/realverify/cases/ctxthreshold.py` 的 CT-05、07、09 | **常數＝** 金標（M-K／M-SW）、凍結母體快照；**史料＝** ADR §2.24.1 表、TCS-AutoSwitch 金標說明；**消費端＝** `test_waste_census_snapshot_v2.py`（`_gold()`）、`cases/sessionctl_switchcensus.py`（RV-SC1／SC2）。**在 CT-1 之後**（讀 D1 係數） | 否 | 與 CT-2 可並行（檔案不交集） |
| ④ | **CT-3 文件與守衛面**（REQ-CT-11 的文件半、D3／D4） | `.claude/agents/autosdd-specialist.md`（**主控親套**）、根 `CLAUDE.md`〈派工模型〉〈機械守衛總表〉sessionctl watch 列、`tools/tests/test_doc_loc_baseline_freshness_r60.py` `TestAutosddSpecialistAgentLock`（`:7199,7239` `15 萬`→`檢查點`）、任務書範本與記憶條目（主控處理）、`tools/tests/test_ctxthreshold_agentdoc.py` | 史料面全部；單人收尾窗口；**消費端＝** 每次派工的任務書 | **是**（`.claude/**`、`CLAUDE.md`） | 最後做；不與 ①②③ 並行（同持有面：文件） |
| ⑤ | **CT-4 QA**：獨立審查＋E2E-CT-01～10 入帳 | `tools/lib/realverify/`（讀）、`docs/06_quality/RealVerify_Result_Ledger.md`（**主控寫**） | 讀守衛面、不寫 | 否 | 最後 |

順序 CT-1 → CT-2／CT-0（可並行）→ CT-3 → CT-4。`tools/tests` 新增檔動前綴計數鎖、棘輪重釘、compat-ci paths 在**同一 commit** 收齊（見 §8.2）。

### 7.2 既有測試／金標中釘死舊值的地方（同 commit 改；改法一行）

| 檔:行 | 舊釘 | 改成 | WP |
|---|---|---|---|
| `tools/tests/test_sessionctl_watch.py:741-742` | `resolve_cfg({WATCH_CTX_KEY:"900000"}).ctx_max == 200_000`、`resolve_cfg({}, ctx_max=900_000).ctx_max == 200_000` | 退役鍵＋`HARD_CTX_KEY`，值 700,000（`ctx_max` 900_000 退回 700,000） | CT-2 |
| `…:743-746,753` | `WATCH_CTX_KEY:"150000"` 下修生效；`spec[WATCH_CTX_KEY]==Cfg().ctx_max`；`_DOWNWARD_ONLY` 含 `WATCH_CTX_KEY` | 150000 退役不生效；`spec[HARD_CTX_KEY]==Cfg().ctx_max`；`_DOWNWARD_ONLY` 含硬線鍵 | CT-2 |
| `…:73,807` | `WATCH_CTX_KEY` 在 ENV 表清單；心跳列 `row["ctx_max"]` 預期 | 換新鍵；心跳 `ctx_max` 欄語意＝硬線 | CT-2 |
| `…:197,343,372`（`ctx_max=700_000`／`=100`） | 已用顯式 `Cfg(ctx_max=…)`，數值不依賴出廠值 | 無須改（確認） | — |
| `tools/lib/realverify/cases/sessionctl_watch.py:345-366`（RV-W7） | 出廠門檻＋30 萬合成子代理 ⇒ `budget` | **反轉**：出廠門檻＋30 萬 ⇒ **不** budget；改名語意（保留 id `RV-W7`，refs 加 OI-20261217-017），30 萬→70 萬＋1 token 才 `budget` | CT-2 |
| `…:331-342`（RV-W4 `--ctx-max 1`） | `budget` 明細含 `token` | 處置字面改硬線版後重核 `"token" in got[1]` | CT-2 |
| `tools/tests/test_sessionctl_cachegate.py:25,175-220`（`LIMIT=150_000`、AT-TW-09～13） | 互動冷 150,000 擋、149,999 放行；訊息含 `150,000` | 冷臨界改 800,000（冷 800,001 擋；150,000 放行）；訊息數字隨之；無人窗口熱放行 | CT-1 |
| `tools/tests/test_sessionctl_hooks.py:148-152,246` | `AUTOSDD_RESUME_AGENT_TOKENS` 50000 調低生效／900000 被退回出廠 | 「出廠」＝導出值 800,000；其餘語意同 | CT-1 |
| `tools/tests/test_sessionctl_switch.py:56,278,303` | `AGENT_TOKENS_KEY` 上限 `150_000`、方向鎖鍵集合 | 上限 800,000；鍵集合更新 | CT-1 |
| `tools/lib/realverify/cases/sessionctl_gates.py:74` | `{"AUTOSDD_RESUME_AGENT_TOKENS": "1"}` 讓閘必擋 | 熱代理放行、冷代理依成本；案例改為冷代理＋該鍵調低（只准下修仍適用）以保持「閘會擋」的正控 | CT-1 |
| `tools/tests/test_sessionctl_costmodel.py:44-45` | `(costmodel.W_CR, W_CC1)==(keepwarm.W_CR, keepwarm.W_CC1)`、`(W_CR,W_CC1,W_CC5)==(0.1,2.0,1.25)` | 係數表測；`W_CC1`／`W_CC5` 保留常數（寫入係數各世代同值），`W_CR` 改函式 | CT-1 |
| `tools/tests/test_sessionctl_premium.py:48,65-91`（`0.1 *` 累積） | A＝Σ0.1·max(0,c−B) | 以模型為準（測試用 Opus ⇒ 0.05），並加 0.1 對照（未知模型） | CT-1 |
| `tools/tests/test_sessionctl_keepwarm.py:163` AT-SS-02 ／`test_sessionctl_keepwarm_q2.py` | `n*＝floor(W_CC1·c ÷ (2·W_CR·c＋P_FIX))` 的數值 | 同式、rc 取 `read_weight`；各 c 的 n* 重算 | CT-1 |
| `tools/tests/test_sessionctl_quotawall.py`＋TCS-QuotaWall AT-QW-01／05／07、MU-QW-02 | `ping_pp(c)＝0.5·max(1,p(c)/p(230,000))`、`p(c)＝0.2c＋4500`（V＝6～9、0.656、1.326 等） | **疑義 C**：若 `qw_calc.p(c)` 改讀 Opus 0.05 ⇒ `p(c)＝0.1c＋4500`，所有 V／L／k 數值移動；須 SA／主控裁決保持 0.2c（以「額度計量權重」未查證為由維持舊式）或隨動；本契約預設**隨動並重釘**，AT-CT-12 鎖同源 | CT-1（同 commit 重釘 TCS-QuotaWall 數值並加 r12 註記，由 SA 棒） |
| `tools/tests/test_waste_census_keep.py:250,277-278`；`test_waste_census_wall.py:194,367`（`keepwarm.W_CR` 符號） | `2*(0.1*100_000+1500)`；`reader.W_CR==costmodel.W_CR`；`keepwarm.W_CR` 屬性 | 改呼叫 `read_weight`；屬性斷言改為「不存在」鎖（AT-CT-08） | CT-1／CT-0 |
| `tools/tests/test_waste_census_metrics.py`（M-K／M-SW 期望）、`test_waste_census_ctl.py`、`test_waste_census_snapshot_v2.py` 與 `fixtures/autoswitch/population-20261205.golden.json`（`_gold()["A"/"B"]`）、`tools/lib/realverify/cases/sessionctl_switchcensus.py`（RV-SC1／SC2 期望） | M-K1～M-K9、M-SW1～5、F 校準中位 445,881、B 中位 138,792 以 0.1 計 | 以新係數同 commit 重算並在入帳列寫差異原因（不為湊 Architect 數字改口徑） | CT-0 |
| `tools/tests/test_doc_loc_baseline_freshness_r60.py:7199,7239` | `_BODY_KEYS` 含 `"15 萬"`；突變 `text.replace("15 萬","N 萬")` | 換鍵 `"檢查點"` | CT-3（主控親套 `.claude/**` 同 commit） |
| `tools/tests/test_context_budget_guard.py`（讀 ENV_SPEC／`.env.example` 鍵）、`test_quota_policy.py`、`test_quota_env_layers.py` | 引用退役鍵或其出廠值（現查） | 隨 `ENV_SPEC` 更新 | CT-1 |

### 7.3 額度閘既有測試名單（REQ-CT-13／AT-CT-30 回歸：不改且綠）

`tools/tests/test_sessionctl_quotawall.py`、`test_sessionctl_park_q3.py`、`test_quota_policy.py`（`decide` band／配速床／HALT）、`test_sessionctl_watch.py` 的 quota／overrun 事件案例、`test_sessionctl_converge.py`（Stop 推回）、RealVerify `RV-QW11`／`RV-QW34`（`quotawall_watch.py`）；`NODISPATCH` 擋派工路徑（`sessionctl_guard` PreToolUse）既有測試。以交卷時當回合全綠輸出為準。

## 8. 交卷判準與登記

### 8.1 交卷判準（Developer＋QA）
1. AT 全綠（本檔 §3）、MU 各自使指定測試轉紅（實跑輸出入證據檔，突變轉紅的 E2E 證據是 watch 行程判決改變或 hook rc 改變）。
2. E2E-CT-01～10 在 `RealVerify_Result_Ledger.md` 最近一次為 PASS（ENV 分支依 §6 末段另列，不算 PASS、不作整案 FAIL；其殘項登 OIR）。
3. 根層全套（runlong／waitfor，主控 merge 窗口）與 `ruff check tools/ .claude/hooks/` 綠；`.env.example` 新鮮度鎖綠；`python tools/sync_onboarding_baselines.py --check-snapshot` 綠。
4. QA 獨立審查 PASS，且以 2026-12-17 09:33 事件（202,008 子代理被停）為基準「修前紅、修後綠」：E2E-CT-01 在舊碼（`ctx_max=200000`）判紅、新碼判綠。
5. 觀察期 14 天（`CT_OBSERVE_VERDICT`）不作結案條件，屬 PRD R-4.5.15-7 的撤回門檻。

### 8.2 棘輪與計數鎖影響（Developer 交卷列出，不自行重釘）
- `tools/tests` 新增檔 5 個（`test_ctxthreshold_{coeff,watch,resume,census,agentdoc}.py`）⇒ 動 `test_adr_xplat001_c1c2_lock` 前綴計數鎖與其 `_TREE_FILE_FLOORS` 之 `tools/tests` 檔行數表（新檔入表、被改的 `test_sessionctl_{watch,cachegate,hooks,switch,costmodel,premium,keepwarm,keepwarm_q2}.py`、`test_waste_census_{keep,wall,metrics,ctl}.py` 行數若變動亦重釘）。
- `tools/lib/**` 新檔 3 個（`wastecensus/{agent_rent,ctx_line_audit,checkpoints}.py`）＋ `cases/ctxthreshold.py`：LOC tier（`python AutoClaude/tools/check_loc_budget.py --json` 現查）、`MIN_TESTS`、guard-total 視實況重釘。
- compat-ci paths：`.github/workflows` 觸發路徑若含 `tools/tests/test_sessionctl_*` 清單則加新檔；同 commit。

### 8.3 計數重數法
`grep -c '^| AT-CT-'`（§3 表列，含 34b／34c）、`grep -c '^| E2E-CT-'`、`grep -c '^| MU-CT-'`、REQ 以 §1 表第一欄去重；表頭計數與機械重數不一致時以重數為準並改表頭。

### 8.4 預登記錄（本棒）
- `docs/06_quality/RealVerify_Protocol/cases.json`：`RV-CT01`～`RV-CT10`（家族 `ctxthreshold`，`wp` `OI-20261217-017-planned`，`refs` 含 `E2E-CT-NN`＋所涵 REQ-CT；體例同 `RV-QW*`：先預登、`realverify list` 顯示 planned，實作後由 `cases/ctxthreshold.py` 自動發現）。
- `prd_population.json`：**本棒刻意不預登 `REQ-CT-01`～`15` 母體列**。實測（`test_realverify_prd_coverage`）加列即三紅：`test_population_covers_exactly_the_whitelisted_exceptions`（母體總數＝100＋REQ-WP＋REQ-QW＋REQ-SE，335≠320）、`test_pass_debt_ratchet`、`test_at97_…`（新條目未 PASS 又不在 pass_debt）。原因：`coverage_sources.TCS_*_GLOB` 目前只收 SessionSwitch／QuotaWall／SideEffectIsolation 三族，不含 `TCS-CtxThreshold*`，且 pass_debt 棘輪只縮不增。**承接（CT-4 或 CT-1 同 commit）**：照 TCS-QuotaWall §9.4 決策 A 把 `REQ-CT` 收編為第四個 coverage 母體——`coverage_sources` 加 `TCS_CT_GLOB`＋`tcs_req_ct`、`coverage_lock.source_problems` 加一列、`test_population_covers_…` 的 `want` 加 `len(tcs_req_ct)`、pass_debt 登記 15 條（隨 E2E 入帳逐條還）；母體列草稿（15 列，`class: normal`，`prd`＝`TCS-CtxThreshold REQ-CT-NN（PRD §4.5.15 R-4.5.15-x）`，`e2e` 取 §6 覆蓋表）已在 SD 交卷報告附上。
- 覆蓋表 `PRD_E2E_Coverage_Table.md`：本棒不動母體，重產後與現況位元組相同（`coverage --write` 後 git 無差異；`--check` 綠）。
- 案例預登只在 `cases.json`（已過 `coverage --check`＝`ok problems=0` 與 `test_realverify_prd_coverage` 40 綠）。

## 9. 疑義與代決（WHY）

- **A（Haiku 分級語意）**：PRD／ADR 說「Haiku 5.5 提示 >100,000 時整組 ×5」。**代決**：`price_tier` 回 1／5；`read_weight`／`write_weight` 回傳「以該模型 tier-1 input 單價為單位」的**含 tier 乘數**係數（Haiku 大上下文 read＝0.5）。WHY：下游累積器只要乘 token 即得單位，不必各處再乘 tier；不含乘數會讓 Haiku 長上下文被低估 5 倍。若 SA 認為跨模型要統一「Sonnet input 單價」單位，另加 `unit_price_ratio`，本契約不立。Haiku 30 天僅 20 次子代理呼叫（ADR 2.24.4），影響極小。
- **B（rent 參數是否只准下修）**：ADR D2b 未寫 `STEADY`／`REBUILD`／`Q` 的方向鎖。**代決**：只做「非 >0 有限數退回出廠並出聲」，不加方向鎖（它們是治理校準值，M-CT2 上線 14 天後要重校，需可上調）；硬線與 `RESUME_AGENT_TOKENS` 仍只准下修。WHY：方向鎖是為了「不准放寬品質／成本閘」，rent 只叫醒不停，調高只是少叫醒，風險可承。
- **C（`qw_calc.p(c)` 隨動）**：TCS-QuotaWall S-3 `p(c)＝0.2c＋4500`（由 `2·W_CR·c` 而來，來源＝`keepwarm.W_CR`＝0.1）。D1 後若主控 Opus 取 0.05，`p(c)＝0.1c＋4500`，額度牆的 `ping_pp`、V、L、k 全部移動；訂閱額度是否照價目比例計讀取**未查證**（ADR 2.24.1(f)、D9⑤ M-CT5）。**代決**：契約以 `qw_calc` 與 `keepwarm` 同源（AT-CT-12）為鎖，預設隨動並由 SA 棒在 TCS-QuotaWall 加 r12 註記重釘；但這是額度判準面，**請主控／SA 在 CT-1 派工前裁決**：①隨動（成本誠實）或②額度面暫維持 0.1（保守，待 M-CT5 查證）。若裁②，REQ-CT-09 的 `qw_calc` 子句改為「明列例外並以 M-CT5 為再開條件」，不改其他 REQ。
  - **主控裁決（2026-12-17，sid a830f4cc）＝②額度面暫維持 0.1**：`qw_calc.p(c)` 不隨動，REQ-CT-09 的 `qw_calc` 子句改為明列例外、以 M-CT5 為再開條件；AT-CT-12 改鎖「`qw_calc` 讀額度權重常數（0.1）且與成本面 `read_weight` 分開兩個具名來源」。WHY：PRD R-4.5.15-6 額度不變式要求「成本判準不放寬任何額度閘」；額度計量是否照價目比例計讀取未查證，降到 0.05 會讓額度牆少估讀取成本、等於放寬額度閘；維持 0.1 是高估方向（保守），且不必重釘 TCS-QuotaWall 數值。M-CT5 量到訂閱額度確實照價目比例計時再開。
  - **主控裁決 D＝照代決**：PRD R-4.5.15-4「跨 session 代理仍擋」由 CT-3 一併改為「維持散文規則、程式面不擋」。
- **D（跨 session 舊代理仍擋）**：PRD R-4.5.15-4 驗收寫「跨 session 代理仍擋」。實查 `roster.resume_gate`：代理在目前 sid 的 roster 查不到即 `(0,"")` fail-open，程式面**從未擋**；「不續舊代理」是交接包硬規則的**散文紀律**。**代決**：契約不改此行為，只以 characterization 測試鎖現況（AT-CT-34c、E2E-CT-04(f)）；PRD 該句建議 SA 改為「維持散文規則、程式面不擋」。WHY：為跨 session 加擋需要可靠辨識「舊代理」（`agentId` 與 sid 對照），屬新功能且與成本判準無關，擴大本棒範圍並可能誤擋合法續棒。
- **E（E2E-CT-01 的「真 `claude -p` 子代理」）**：ADR 骨架 E2E-CT-01 寫真 `claude -p` 撐大上下文。**代決**：改為合成子代理逐字稿＋真 `watch` 行程（RV-W7 同型）為常態半，不要求真模型撐到 20 萬。WHY：撐到 20 萬要付真額度與數十分鐘、結果不可確定；被測物是 watch 的判準而非模型，真行程＋合成逐字稿即真測；真模型半只保留在檢查點 E2E-CT-05(c)（opt-in，因為被測物＝模型是否遵守本文）。
- **F（M-CT1「≤1」的重放定義）**：舊線下 M-CT1＝被停件數；新判準下無固定線，M-CT1 定義為「新判準在同母體重放下會停（硬線）或 rent 叫醒後主控 TaskStop 的件數」，實際 TaskStop 者另列。重放用凍結母體，與 ADR 2.24.5 目標一致。
- **G（`agent_rent.py` 與既有 `--agent-rent-metrics` 命名）**：旗標 `--agent-checkpoints`、`--ctx-line-audit` 為 SD 新增，體例同 `--switch-metrics`（單一入口 `waste_census.py`、輸出行格式固定、rc 0／1）；不新增獨立 CLI。
- **H（F 重校）**：ADR D6 要求重校 `AUTOSDD_SWITCH_FRESH_COST_UNITS`（480,000）；本契約只要求 `--calibrate-switch` 改讀 D1 後可重跑（AT-CT-41 鎖輸出），**不**在 CT 內改該值；重校值與是否調整由主控依輸出裁決，列為 CT-0 交卷後續項。
- **I（觀察期 14 天重判，2026-12-30；OI-20261217-028）**：真母體（子代理 239 支、主控 C 列到期 17 支）重量，主控裁決**三項都不改值**：
  - ①`qw_calc` 額度讀取權重維持 0.1：M-CT5 區間 n=133，R² 0.05 組 0.9813、0.1 組 0.9724，差 0.0089，未達「差 ≥0.02」的再議門檻。
  - ②主控 C 列到期中位 567,107（n=17）≥ 450,000，達標；最小樣本數定為 10，低於 10 只報數、不判。
  - ③`AUTOSDD_SWITCH_FRESH_COST_UNITS` 維持 480,000：實測接手成本 n=33，p25 392,097／中位 566,303／p75 622,438，出廠值仍在 p25～p75 內；改成中位只讓選路臨界由約 28 萬移到約 32 萬。再議條件＝出廠值落到 p25～p75 之外。
  - 判讀印 `reopen`（M-CT1＝4＞1、越 20 萬完成率 91.1%＜95%），已重審：4 支都是 2026-12-24～25 掌舵者要求全速期間的 Opus 大任務，在 70 萬～73.2 萬被停，沒有任何一支在硬線前被自動壓縮。成因是任務切太大，不是線太低，**子代理硬線維持 700,000**；對策是任務書切小（派工規則），不是抬線。
