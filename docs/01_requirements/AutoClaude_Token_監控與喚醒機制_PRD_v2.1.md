# AutoClaude 核心排程與 Token 治理系統規格說明書 (PRD)

| 文件版本 | 修訂日期 | 狀態 | 核心目標 |
| :---- | :---- | :---- | :---- |
| **v2.1.0 (Revised + Verified)** | 2026-08-14 | Ready for Implementation | 在**遵守** Anthropic 額度限制的前提下，實現零 Token 消耗的額度遙測、可收斂的動態併發配速、以及成本可預期的無損暫停／喚醒 |
| **v2.1.1 (R92 修憲)** | 2026-08-16 | Ready for Implementation | 掌舵者裁決：`CONTEXT_COMPACT_PERCENT` 75→84（§4.3、§6 兩站點），並首次把 context 硬線 94% 入憲（此前僅存在於實作層 `HARD_RATIO`，PRD 未定義）；與額度尺 85/95 錯開保鑑別力。機械 autocompact 設定之取捨見 ADR-XPLAT-008 |
| **v2.1.2（R93 新增）** | 2026-08-16 | Ready for Implementation | 新增 §4.1.4：跨窗攤提的核心指紋隨帳號/方案核心桶集合變化自動分區，解決 `DEF-200-122`（換方案上升跳變污染燃燒率估計）；`DEF-200-114` 的機制本體同輪落地。設計細節見 ADR-XPLAT-009 |
| **v2.1.3（R93 二次訂正）** | 2026-08-16 | Ready for Implementation | 獨立 Architect 複審 REJECT 承接：§4.1.4「同方案換帳號需帳號識別，非本節範圍」與 `docs/06_quality/Quota_R90_CrossAccount_Experiment.md` 實測不符（核心桶集合指紋本身不具身分鑑別力：3 命中 2 假陽性、29% 偽陰性），訂正為已解決——帳號身份訊號（回應標頭雜湊，零額外網路/token/憑證處理）併入核心指紋；補齊「不同方案桶名集合相同」邊界。設計細節見 ADR-XPLAT-009 §6 |
| **v2.1.4（T5 修憲）** | 2026-08-16 | 經掌舵者 2026-08-16 拍板；**R107 四方複審通過（Architect／SA／SD／QA 各自獨立，4×APPROVE_WITH_CONDITIONS，條件已於同批落款；紀錄＝`docs/06_quality/CrossPlatform_R107_Review.md`）＝已生效**（2026-08-28；機械驗證同日有人窗口重跑：`tools.tests.test_quota_policy` 全綠＋`tools/check_defect_log_crossref.py` rc=0） | 解除 PRD 內部三角衝突（§15.5 紅線 1「不碰未公開端點」↔ 現行唯一取數源即 §4.1.1 T5 ↔ §12「不得讀 OAuth token」為呼叫 T5 的必要前提所必違）：T5 升格為認可主源（零 token、帳號層級權威讀數、R90 四通道實測勝出、失效 fail-safe 降級 cap＝`Policy.degraded_cap` 現查（SSOT＝`tools/lib/quota_policy.py`；上界不變式見 §4.1.5），見 §4.1.1〈T5 升格依據〉）；紅線 1 加收窄豁免（唯讀 GET／單一程式站點 `tools/lib/quota_meter.py`／TTL≥180s 節流／失效降級出聲）；§12 憑證條改為「允許唯讀取用、禁止落痕跡」劃界。§0.6 表與附錄 B-05 的「T5 可整條刪除」保留為 v2.1 核實當時的歷史紀錄，不再是現行規範 |
| **v2.1.5（撞線喚醒閉環修憲）** | 2026-08-17 | 經掌舵者 2026-08-17 立案（「Token 用盡時，為何沒有啟動下一個 Reset 的喚醒機制，不需要人類介入」）、待四方複審後生效 | 新增 §4.5.6：需求層明確化「任一執行層級撞線 → 零人工 → reset 喚醒續跑」，覆蓋面必含 (a) subagent／workflow agent 撞線、(b) **主 session 活著但帳號級撞線**（該回合死於 API 層、hook 體系零觸發點）兩情境；喚醒機制自身失效必須 fail-loud 且可自癒（禁止 fail-quiet 自我解除）；可重啟點任務書的骨架重寫不得摧毀機器可讀狀態塊（單檔雙寫者禁令）。立案證據＝2026-08-16/17 事件（哨兵武裝且巡邏十次全綠，卻在撞線落地後 4 分鐘死於被 halt 動作覆寫的任務書而自我解除，03:50 reset 時機器上零排程，空轉至人工介入；逐字證據與逐環驗證見 ADR-XPLAT-004 §2.9）。設計細節與實作工作清單見 ADR-XPLAT-004 §2.9 |
| **v2.1.6（主控閒置盲區修憲）** | 2026-08-17/18 | 經掌舵者定級 P0「會破產的嚴重 BUG」立案、規格化後待實作 | 新增 §4.5.7：撞線那一刻**之前**主控完全不知道水位已逼近（等 subagent 回覆期間零工具呼叫，`context_budget_guard.py` 只掛 Pre/PostToolUse，該窗口結構上不會被觸發），且撞線那一刻通知能不能送達也未受保障。立案＝`DEF-200-148`，2026-08-16/17 收尾包與修復包兩次實證（皆為「subagent 背景耗至 session 38% 期間主控零喚醒」）。三條規範性要求：R-4.5.7-1（主控閒置盲區量測）／R-4.5.7-2（prepare 帶預防性提醒、不寫任務書骨架）／R-4.5.7-3（通知走桌面通道、不依賴主控下一次工具呼叫）。本版僅完成規格化，實作與回歸鎖見 v2.1.7 |
| **v2.1.7（哨兵武裝狀態漂移自癒 ＋ §4.5.7 落地）** | 2026-08-20 | 經本輪落地並回歸鎖驗證通過 | §4.5.7（B1~B3）與新增 §4.5.8（C1~C4）**全數完整實作**：主控閒置量測、prepare 帶預防性桌面通知、哨兵武裝狀態對排程器現查漂移時的自動重新武裝。落地在 `tools/lib/quota_escalation.py`（`patrol_housekeeping()` 一族）與 `tools/lib/sentinel_lifecycle.py`（`armed_but_missing()`），由 `tools/session_resume_planner.py` 的 `_sentinel_tick()` 接線；回歸鎖見 `tools/tests/test_context_budget_guard.py` 的 `ControllerIdlePrepareWatchTest`／`PatrolNoticeIsDesktopNotHookTest`／`ArmedDriftSelfHealTest` |
| **v2.1.8（四段結構性修憲：救援序列／管家事項／醒來確認／平穩機制運算元）** | 2026-08-22 | 經掌舵者裁決「走理想版」立案，本版僅完成規格化，實作由後續階段接手 | 四段原條文與本 repo 憲法或本實作結構直接衝突，一律**不降規**改寫為更強解，並各自保留「原條文 → 改後條文 → 為什麼（含實測數字）」對照：**(A) §8-8 存檔救援序列**——原文前兩步 `commit --no-verify`／`git stash` 被憲法直接禁止（鐵律五機械阻斷 stash 全族、根 CLAUDE.md 逐字列 `--no-verify` 為禁止事項），刪除該兩步並把第三步升級為「patch 寫完必須重新開檔讀回驗 SHA-256、驗不過 fail-loud」（新增 §4.5.9）；**(B) §8-11／§8-13／§8-14**——三項以「長駐 Daemon」為前提而本 repo 刻意不做 Daemon，**意圖全部保留、只換實現**，塌成「開機自檢」形態掛上 §6.1（新增 §6.2、§6.1 不變式 11~13）；**(C) §8-2 醒來確認**——固定級距 30s→300s×10 是在猜 reset 時刻（與「reset 只能觀測不能算」直接衝突），而現行實作「解不出就硬停」會永眠 ⇒ 改為觀測優先、解不出**掛回零成本哨兵巡邏**兜底（新增 §4.5.10）；**(D) §4.2.4 平穩機制**——運算元 `C_current`／`C_target`（持久併發設定點）在本實作結構上不存在，且 watermark 遲滯要防的病量不到（本包當回合實測 `~/.autosdd/traces/quota_burn.jsonl` 十天 119 筆／8 軸／819 個逐軸讀數：band 變動 77 次，其中下降 33 次**全部**是視窗翻頁（跌幅 ≥ 20pp），小幅擺動反轉 **0** 次），真正在抖的是量測可得性（同段痕跡合併實測：12 小時內 measured⇄unmeasured 翻動 **19** 次）⇒ (a)(b)(c)(d) 改寫為 cap 語意、遲滯與最小停留時間**改掛量測可得性軸**，(e) 保留並列為優先實作；順帶兩項：§8-6 全失效姿態按 fail-safe 修憲為「收斂到 `cap_prepare` 語意」（新增 §4.1.5；立案＝實測 `degraded_cap == cap_converge` 為 `True`、`cap_prepare=2`，且 `draining()` 對 `unmeasured` 明文回 `"unknown"` ⇒ 原文「全失效 → DRAINING」在本實作結構上到不了），以及「訊息中的姿態字面必須與 `decide()` 實際 cap 一致」（`tools/lib/quota_gate.py:551` 逐字「本次不節流，扇出照常放行」與同檔 `:832` 註解自述互相矛盾） |
| **v2.1.9（v2.1.8 四段修憲的否決權複審承接：1 blocker ＋ 6 major ＋ 4 minor）** | 2026-08-23 | 經獨立複審 **REJECT** 承接、逐條修訂後待再審 | v2.1.8 四段條文本身帶有**與它自己要獵的那一族同型**的缺陷（判準會綠、而它要防的事照樣發生），一律不降規改寫，並保留「原條文 → 改後 → 為什麼（含實測數字）」對照。**🔴 BLOCKER §4.5.9 救援序列救不到未追蹤檔案，而四道斷言全部會綠**——R-4.5.9-1 把救援釘死成 `git diff HEAD --binary --no-color`，而該指令的射程**結構上**只有 index 與 HEAD 認識的路徑；當回合合成 worktree 實測：`?? brand_new.py` 存在時 patch 仍為 `135` bytes 非空、`grep -c 'brand_new'` ⇒ **`0`**、SHA-256／位元組數／非空／語意閘全過 ⇒ 「已驗證存檔成功」與「全新工作被靜默丟掉」外觀完全相同。修法＝母體改為「tracked 變更 ∪ untracked 新檔」（② 走 `ls-files --others --exclude-standard -z` 逐檔 `diff --no-index`，實測 `status --porcelain` 前後字串相等 ⇒ 同時滿足原禁令「救援不得改動工作樹」），新增斷言 (d) 覆蓋率與判準 **D8**（紅綠自證＝退回單一來源必須讓 D8 轉紅）、D5b、D9（自我遞迴）。順帶治好第二道語意閘：天真寫法在髒工作樹上**實測恆紅**（rc=1），改為「臨時索引 read-tree 到記錄的 base_sha ＋ `apply --check --cached`」（實測 rc=0，真索引與工作樹皆未動），並禁用 `--3way`（實測會把套不上 fuzz 成 rc=0）、判準改為 `rc == 0`（截半 patch 實測回 **128** 而非 1）。**MAJOR**：① §4.5.10 具名它正在改的 `tools/session_resume_planner.py::tick_plan()` 與兩個既有常數（`MAX_PROBE_ATTEMPTS` 實查 5、`TRANSIENT_RETRY_SECONDS` 實查 300；三者此前全 PRD `grep` 命中 **0**），並逐一登記三支既有鎖的「現在斷言什麼 → 該斷言什麼 → 為什麼改是對的」——其中 transient 那一支判為**一字不改**（兩個數字量的不是同一段時間：行程內 vs 跨醒來），並同步收窄 R-4.5.10-1 的射程免除衝突；② §6.2 掃描集合的 `QUEUED`／`VERIFY_FAILED` 在 §7 schema 不存在（唯一定義過的字面是 `PENDING_VERIFY`）⇒ 照原文實作會掃出 **0 筆**而 G1 注入 `QUEUED` 仍綠＝**結構性假綠**，改以 `PENDING_VERIFY` 為注入值、枚舉補進 §7 並要求「注入值必須是生產真的會寫出來的字面」；③ §4.2.4 挑的 `endurance_env.trace_dir()` **本身就有兩處靜默退回** `tempfile.gettempdir()`（OSError 分支 ＋ `os.access` 三元運算），正是同節花整段論證絕不能用的那個失效 ⇒ 加規範性 loud ＋ 降級標示 ＋ 收緊側 cap，並把 **H4 拆成 H4a／H4b 兩格**（沙箱那格結構上踩不到退回，退回真的發生時仍是綠的）；④ §4.2.4 指定的寫入原語`quota_ledger.append_record()` 自陳〈誠實劃界〉「**仍可能掉行**……不是唯一那一半」、`claim_once()` 是 TTL 閂鎖而非狀態存取器，兩者都承載不了「dwell 判決的唯一真相源」⇒ 改寫死 tmp → fsync → `os.replace` 原子換名（與 §4.5.1 步驟 4 及 R-4.5.9-3 一致）；⑤ R-4.5.10-4 的既有分支枚舉寫「四」而 `sentinel_decide()` AST 實查有 **5** 個相異 action（缺 **`probe`**，且同節 R-4.5.10-3 自己就引用了它＝節內自相矛盾）⇒ 實作者把新事件命名為 `probe` 會**通過 E5** 卻撞名，正好摧毀本條要保護的東西；補齊五元素並要求 E5 的集合由 AST 現查、不得手抄。**MINOR**：`DIRTY_SAVE_RETRIES` 補進 §6 區塊 12（出廠 1、值域 0~3；此前 D6 斷言一個沒有家的鍵）；訂正三處引文／事實（「非 halt 一律 ≥1：禁止靜默鎖死」歸屬 `_clamp()` **不是** `_bound()`——後者函式體實查只有 `min(rec, cap)` 沒有下界／刪除「unmeasured→measured 是**唯一**沒有中間級的躍遷」（`notice → free` 同型，`BAND_FREE` 三個 horizon 皆 `None`）並改由既有的「重置後不暴衝」承重／F3 補上「`None`＝不設限不受此條約束」——照原字面寫成測試會在 `BAND_FREE` 那格 `TypeError`）；`TELEMETRY_UNMEASURED_CAP` 與既有 `AUTOSDD_QUOTA_DEGRADED_CAP`（→ `Policy.degraded_cap`，實查出廠 4【v2.1.4 落款注：此為 v2.1.9 立案當時實測，保留為歷史證據；R100 已收緊出廠值，現值一律現查 `ENV_SPEC`】、下界 1.0）判為**同一旋鈕的兩個命名面**（沿用本文件既有的 `_PAIRS` 對映判例），三候選逐一記錄取捨，並修掉「留空＝取 cap_prepare」與「留空＝取實作預設」的矛盾（前者在實作面不成立：留空得 4 > cap_prepare 2）；H1／§11.2「無抖動」的 37 字元 U/M 序列補時間戳（dwell 以秒計，序列本身決定不了那一半），fixture 須 git-tracked 且自帶 `len==37`／`flips==19` 不變式。🔴 本輪只改 `.md`，零 `.py` 改動；三道閘門的實測輸出與「PRD 不在治理面清單內」的唯讀證明見交件回報 |
| **v2.1.10（R108 證據制配速修憲＋BURN-DOWN 清倉增補，合併同批）** | 2026-09-01 | **經 R108 三審承接（紀錄＝`docs/06_quality/CrossPlatform_R108_Review.md`）＋掌舵者 R110 方向裁決（Q1~Q9／QB1~QB6＝`docs/04_planning/AutoSDD_Adjudication_Record_R110.md`）後，掌舵者 2026-09-01 技術債總清償循環令 D2 落款生效**。落款時修訂表具名現況：v2.1.5／v2.1.6／v2.1.8／v2.1.9 四列維持待審／待實作字面（D2 依 R110「未生效修憲不疊層」判例補齊落款程序）；與現行 `--pace` 實作重疊處＝落款後對齊帳、差異列缺陷（D2 逐字） | 證據制動態配速（主提案）＋掌舵者顯式清倉指令這條路（獨立增補、隨主批合併落款）：施工圖＝`docs/04_planning/PRD_Amendment_R108_Pacing.md`＋`docs/04_planning/PRD_Amendment_R108_BurnDown_Addendum.md`，本表不重抄 |
| **v2.1.11（ADR-XPLAT-014 續跑鏈加固＋PRD 五歧異對齊）** | 2026-09-01 | **經 R108 二審承接修訂（blocking 2 筆全修、紀錄見該 ADR 檔頭）＋掌舵者 R110 方向裁決（§3.5 Q1~Q6）後，掌舵者 2026-09-01 技術債總清償循環令 D1 落款生效**。§7 Q4 的 ①②③⑤ 四處 PRD 內文對齊＝生效後施工項（④ 只登記；對齊完成前，內文與本列不一致處以施工圖為準） | 續跑鏈三道縫加固＋PRD 與現況五歧異修正：施工圖＝`docs/04_planning/ADR/ADR-XPLAT-014-resume-chain-hardening.md`（§7 Q4／§8 工作表），本表不重抄。批次序在 v2.1.10 之後、兩批間無承重依賴（該 ADR §7 Q4 逐條核對） |
| **v2.1.12（usage 水位喚醒閉環）** | 2026-09-01 | **R111 設計波四職能（Architect／SA／SD／Developer）合成產出；獨立四方複審紀錄＝零（`docs/06_quality/` 對本案零命中，落款當日現查）；掌舵者 2026-09-01 技術債總清償循環令 D2 裁決直接落款生效**。批次序＝v2.1.10→v2.1.11→本批（R110 裁決鏈） | 撞線→喚醒閉環的 usage 水位監控機制化：施工圖＝`docs/04_planning/PRD_Amendment_R112_WakeChain.md`（§3-4 持久 notify_queue＋巡邏重投＋TTL＋delivered 憑證＝`DEF-200-236` 載體），本表不重抄 |
| **v2.1.14（§4.2.2-b (4c) gate 聚合面切換為設計內例外）** | 2026-09-04 | **掌舵者 2026-09-02 採 R121 呈報單 `DEF-200-244` 方向 B；R126 四方設計複審 4×APPROVE（Architect／SA／SD／QA，紀錄＝`docs/06_quality/CrossPlatform_R126_Debt_Closure.md` §D）；程式面同批落地並過定點複審** | 新增 (4c)：排除 `FALLBACK_KINDS`／未命中 `MODEL_SCOPED_KINDS` 屬取數層裁決（R89／R98），不受 (4) 多軸單調律約束；`gate = gate_list or readings` fail-safe 保留；實作義務＝`Decision.reason` 帶 `gate_excluded=<kinds>` 可觀測。施工圖＝`docs/04_planning/PRD_Amendment_R126_GateExclusion.md`（本表不重抄）。依 R110 判例不疊層：只加條文與痕跡，不改 v2.1.10 既有條文 |
| **v2.1.15（DEF-200-206：§6 三鍵前綴對齊＋CONFLICT_POLICY 三值行為補述）** | 2026-09-04 | **掌舵者 2026-09-02 採 R121 呈報單 `DEF-200-206` 方向 A（③②修實作、①修憲）；R127 三方設計複審（Architect／SA／SD，`model: sonnet`）Q1 出廠值定案採 PRD 的 5、Q2 前綴、Q3 ABORT 語意；程式面同批落地並過定點複審** | §6 區塊 11／12 三鍵改為 `AUTOCLAUDE_CONFLICT_POLICY`／`AUTOCLAUDE_STATE_RETAIN_VERSIONS`／`AUTOCLAUDE_DIRTY_SAVE_RETRIES`（跟隨全庫 `AUTOCLAUDE_*` 慣例；此前 PRD 同區塊有無前綴混用、且後兩鍵在實作零讀取路徑）；R-6.2-1 補述三值各一種行為（`ABORT`＝拒絕啟動）並在 G1 驗收表加控制組 (iii)(iv)；§8 列 4／列 11 同步。實作：`execution/boot_self_check.py`（枚舉對齊＋`conflict_policy_from_env`）、`infra/adapters/dirty_worktree_rescue.py`（`dirty_save_retries_from_env`）、`core/wiring.py`／`main.py` 接線、`file_state_repository.py` 出廠值 2→5。施工圖＝`docs/04_planning/PRD_Amendment_R127_EnvKeyAlignment.md`（本表不重抄）。依 R110 判例不疊層：只改鍵名字面、補述與痕跡，不改既有條文語意 |
| **v2.1.16（模型角色參數化：§6 新區塊 4c 三鍵＋§4.2.3 致動器設定面落款；§4.5.2／§4.5.5 引擎分片休眠旋鈕校準落款；§11.3 喚醒成本落帳落款）** | 2026-10-10 | **掌舵者 2026-10-09 直接立案（原文：「讓主控與子代理，可以依照本系統參數檔依照參數進行設定不同模型版本」）；improving_113 四方複審（W1：SD／Architect 鏡＋QA 鏡、W2：SD＋QA 合一鏡、W3：SD／Architect 鏡＋QA 鏡，皆 Sonnet 唯讀鏡，主控 Fable 5.1 為提案者不投票）CONDITIONAL／APPROVE→修復→最終 QA 複審 REJECT（FQ-01：W2 spawn 錨未接線 `log=log`）→一字接線＋QA 提供之鎖測試落地、主控親驗閉環，紀錄＝`docs/06_quality/CrossPlatform_R211_ZeroTrust_Audit_113.md`〈二〉；程式面同批落地** | **W1**：§6 新增區塊 4c「模型角色」（與 §4.2.2-b 的 (4c) 無關）：`AUTOSDD_MODEL_HELMSMAN`（出廠空＝不帶 `--model`、沿用存檔／設定鏈；非空時 RESUME 路由由「沿用存檔模型」變為「`--model` 覆寫」，真機探針實證）、`AUTOSDD_MODEL_SUBAGENT`（出廠 sonnet：**每個**無人喚醒窗口子行程皆注入 `CLAUDE_CODE_SUBAGENT_MODEL`，注入值蓋過行程既有的同名原生變數；值 `inherit`＝不注入；Claude Code ≥ 2.1.251 下此變數只是預設、呼叫時明寫 model 與子代理定義仍優先——更舊版本此變數蓋過呼叫時 model；本機 2.1.295；刻意不設 `_FORCE`）、`AUTOSDD_MODEL_DOWNGRADE`（出廠 haiku；降級建議第二階＋付費探針模型；與區塊 4 的 `MODEL_DOWNGRADE_PERCENT`（何時降）互補，本鍵只給「降到誰」）。§4.2.3 致動器表「模型層級降級」格落款：本版只落地**設定面**（角色→模型映射）；**自動觸發面**（依 `U7d_model`／THROTTLING 自動改模型）仍未做；致動器表下方 `[需核對]` 註記的「具體旗標」半句已由附錄 B-11 核實、「訂閱制是否內建自動降級」半句仍未核實。互動主視窗自己的模型不在本鍵射程（由使用者層 settings `model`／`--model`／`/model` 決定）；`--pace` 與 SessionStart 簡報只印三鍵設定值並註明此限，不印互動視窗實際模型。**W3**：§4.5.2／§4.5.5 落款（引擎等待改分片休眠；三旋鈕出廠 30／5／18000，其中容忍值與行程內上限刻意偏離 §6 區塊 9 的 120 與 §4.5.5 的 2h，理由見落款）。**W2**：§11.3 落款（每個無人續跑窗落一行喚醒成本 jsonl，含實際採用模型；量不到寫 null 不寫 0）。施工圖＝`docs/04_planning/AutoSDD_improving_113.md` §3.1～§3.3（本表不重抄）。依 R110 判例不疊層：只加區塊、落款與痕跡，不改既有條文 |
| **v2.1.13（R113/R114 喚醒鏈最後一哩）** | 2026-08-31 | **經 R114 四方複審收斂後，掌舵者 2026-08-31 落款生效**（一輪 Architect/QA REJECT＋SA/SD AWC＝去重 13 blocking；修訂三批；二輪 4×AWC；SD 定點複核 APPROVE；紀錄＝`docs/06_quality/CrossPlatform_R114_WakeChain_Review.md` §2） | 喚醒鏈最後一哩四缺口閉合：G1 無頭窗口權限姿態（三層白名單＋雙平台孿生 allow/deny）／G2 handback 交接可見性（雙載體＋SessionStart 偵測）／G3 配額內接力狀態機（判定序 ③→④→②→①、煞車一出廠 1、失敗態全重掛）／G4 哨兵 fire 後重掛＋patrol 自檢。設計全文與驗收 V-a1~V-e2e＝`docs/04_planning/PRD_Amendment_R113_WakeChain_LastMile.md`（本表不重抄，該檔為 v2.1.13 唯一施工圖）。依 R110 判例不疊層：v2.1.10~12 仍 Proposed、未隨本批生效，與本批的前置關係見該檔 §0。2026-08-31 實戰佐證（本 repo 當日 session）：偵測撞線→武裝→reset 後準時醒→探測 rc=0 全通，斷點＝`quota_back_no_resume`（`AUTOSDD_RESUME_OFF` User 層）＋G1~G4，見同檔 §7 |
| **v2.1.17（範圍凍結與結案帳）** | 2026-10-10 | **範圍凍結（Scope Frozen）**。**掌舵者 2026-10-10 直接立案（原文：「找到沒法完成收斂的根因，徹底解決」「這樣一直執行的浪費，好像不是很有效率」）；軌道① 整合迭代之終輪落款（施工圖＝`docs/04_planning/AutoSDD_improving_114.md`）；四面 Sonnet 唯讀鏡（Architect／SA／SD／QA）複審＝已生效（2026-10-10；紀錄＝`docs/06_quality/AutoSDD_ZeroTrust_Audit_114.md`；QA 與 Architect 的 CONDITIONAL P2 同批處置後經 QA 二審 APPROVE、SA／SD APPROVE；主控為提案者不投票；各列歸格＝主控代決）** | 新增 §16「v2.1 範圍結案帳」：以 R211 覆蓋度矩陣 §2.1＋§2.2 共 101 列為凍結母體，每列落在 ✅／➖／⏸／📎 四格之一，**無未分類列即為 v2.1 結案**（§16.1）；§16.2 逐列結案表（矩陣非 ✅ 的 72 列）；§16.3 三個誠實數字——R211 原算法覆蓋度 60.3% 原樣保留、分類後 ✅29／➖33／⏸31／📎8、退役後母體落地率 54.4%（不是追逐目標）；§16.4 修憲項 C1～C12 依 R110 判例**不改既有條文一字**，各於其 PRD 座標處就地追加『🔴 【v2.1.17 註記】』（§6 區塊 3／4 與區塊 9 的註記只加在獨立註解行、未動任何 `KEY=value` 行）；N1 四列（v2.1.5／v2.1.6／v2.1.8／v2.1.9）狀態字面保留為史料，實際落地紀錄見 R100／R102／R107 複審（矩陣 §5 N1）；§16.5 修憲改為三種觸發之一才開（掌舵者新需求／缺陷帳本新立 P≤2 且根因在本 PRD 機制／某 ⏸ 列的再開症狀實際發生），無日曆觸發、無輪號觸發、無逐輪遞延清單、無覆蓋度門檻。施工圖＝`docs/04_planning/AutoSDD_improving_114.md`（結案帳的證據母體＝`docs/06_quality/CrossPlatform_R211_PRD_Coverage_Matrix_113.md`）；各列歸格＝主控代決（掌舵者授權「依最佳理想化代為決策」，非逐列明示追認；掌舵者可隨時以 §16.5 (i) 推翻任一格）。依 R110 判例不疊層：只加章節、就地註記、修訂表一列與目錄一列 |
| **v2.1.18（§16.5 (iii)：§16.2「§12 權限旗標」由 ⏸ 轉 ✅）** | 2026-10-12 | **主控裁決轉格；Architect 鏡初審建議僅揭露、複審撤回異議同意轉格（兩讀並陳於證據檔）。觸發＝§16.5 (iii)（⏸ 列的再開症狀實際發生）：F-SBR-001 乾淨真跑 C1～C4 以 `--permission-mode bypassPermissions` 於非容器環境跑巢狀 claude（`AutoClaude/docs/03_testing/SddBridge_RealRun_Evidence_20261011.md` 第 13／80～84／391 行；性質構造性：主控自造的驗證跑，無實損）；入口＝缺陷帳本 `DEF-200-527`（「分流去向」標 §16.2 座標）；掌舵者 2026-10-12 T1（第六次貼同一份；原文摘要：「完成實作AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md裡面所有功能！」）下，主控代決，掌舵者可隨時以 §16.5 (i) 推翻；程式面同批落地** | §16.5 (iii) 觸發；動 §12 一格（⏸→✅）＋§6.1 列同一事件的事實追記（格不變）；§16.3 不重算、不重排母體；入口＝`DEF-200-527`。§16.2「§12 權限旗標」列結案格 ⏸→✅，依據欄就地追加落款（症狀座標、實作座標 `boot_self_check.permission_bypass_verdict`、測試檔、F-SBR-001 範本改 `acceptEdits`＋白名單後 r5 真跑 3／3 步成功〔n=1，haiku，僅 macOS〕、劃界）；§16.2「§6.1 啟動自檢不變式 1～13」列（仍 ⏸）依據欄追記「不變式 8 已落地、未做剩 7b／9」。PRD 其餘條文一字不動。證據與落款依據＝`docs/06_quality/CrossPlatform_R212_E2E_Run4_Evidence.md`〈四〉（本版不另立施工圖）。 |
| **v2.1.19（§16.5 (iii)：§16.2「施工圖 A4 清倉模式」由 ⏸ 轉 ✅）** | 2026-10-12 | **主控裁決轉格（掌舵者 2026-10-12 T1 第七次貼同一份＋同窗兩則新增指令「這次請儘量使用，我還有一次Token reset的用量」「我還有一次週Token reset用量，所以儘量使用！」下代決；掌舵者可隨時以 §16.5 (i) 推翻）。觸發＝§16.5 (iii)：A4 列再開症狀實際發生——同窗 `--pace` 逐字 `cap=1 … binding=five_hour … note=amortized`（sid `ed1c9022-22cc-4974-a8b3-9d4ebfa5f6bd`；暴露度＝真實互動窗的掌舵者指令＋sid，`--pace` 畫面為主控同窗自跑、先於指令約 3 分鐘）；入口＝缺陷帳本 `DEF-200-528`（「分流去向」標 §16.2 座標）；守衛面准入＝附暴露證據（根 CLAUDE.md〈守衛面准入〉）；四方（Architect／SA／SD／QA，Sonnet 唯讀鏡）複審＝4×APPROVE、無 P≤2、P3 全數於同批處置（紀錄＝證據檔〈四〉〈五〉與四份 `CrossPlatform_R212_Row5_Findings_*.md`）；程式面同批落地** | §16.5 (iii) 觸發；動 A4 一格（⏸→✅）；§16.3 不重算、不重排母體；本文不新增 §4.2.9（規範文本＝`docs/04_planning/PRD_Amendment_R108_BurnDown_Addendum.md` §3～§6、§8 ＋ R110 裁決 QB1～QB6 ＋ 主控增補「BD-2′ 跨窗攤提暫停」〔證據檔〈二-2〉；QB6 尾句要求的「跨窗點名（含短窗軸）」增補之代決〕）；實作座標 `tools/lib/quota_burndown.py`（落款檔住 `trace_dir()`、CLI `--issue`／`--status`／`--revoke` 唯一寫入口、`AUTOSDD_QUOTA_BURNDOWN_OFF` 只准關）＋共 8 處預設不生效的簽章／欄位（`decide(burndown)`、`axes_of(relax)`、`resolve(floor, hold)`、`band_inputs(hold)`、`row_of(bd)`、`record_burn(bd)`、`Decision.burndown`，加 `pace_line`／`describe` 的追加渲染；不下令時 `decide`／`describe`／`pace_line`／`axes_of` 的輸出逐位元不變〔SD 鏡 6000 組隨機狀態；QA 二審 800 組＋真實燃燒帳 443 列×6 變體〕，燃燒帳 `row_of()` 每列多一欄 `"bd": null`）；鎖 `tools/tests/test_quota_burndown.py`（BD-1～BD-9＋BD-2′）；PRD 其餘條文一字不動。證據與落款依據＝`docs/06_quality/CrossPlatform_R212_BurnDown_FourParty_Evidence.md`。 |
| **v2.1.20（§16.5 (i)：「做完」定義擴為三件合取；§16.2 29 列 ⏸ 三分處置、📎 補件）** | 2026-10-13 | **掌舵者 2026-10-12 原文：「我的完成的定義是沒有積欠ＢＵＧ與技術債！」「為何33 項依設計不做，請評估合理性，若不合理請全部完成。另外以下29 項等症狀、8 項只欠驗收紀錄，請確實完成測試驗收！」「這輪授權可以把週Token用完」；主控代決（可隨時以 (i) 推翻）；四方獨立審查已於 2026-10-13 第二窗執行（紀錄＝證據檔〈十-7〉）** | §16.1 追加註記（三件合取）；§16.2：16 列 ⏸→➖（功能等價物已在或前提不存在，逐列附依據）、7 列 ⏸→✅（§3.2／§4.1.1 T3／§4.5.4／§4.5.10／§8 列 1／§8 列 3／§12 日誌遮蔽）、6 列 📎→✅（§11.2／§11.3／§11.7／§6.2 R-6.2-2／§8 列 13／§15.5）、4 列格不變附落款（§4.3／§8 列 12／§12 寫入範圍＝守衛面待掌舵者核准；§6.1 不變式 9 已落地只剩 7b 隨 P4 退役）、2 列 📎 保留（§11.1 回溯不出、§11.8 需 24h）、2 列 ⏸ 保留（§13 法務、A7 掌舵者安全裁決）；四格現況 ✅44／➖49／⏸6／📎2＝101；§16.3 不重算、母體不動；原 33 列 ➖ 的合理性由 Architect 鏡逐列覆核。實作座標見各列落款；證據＝`docs/06_quality/CrossPlatform_R213_DebtZero_FourParty_Evidence.md` |
| **v2.1.21（§16.5 (i)：§16.2 ➖ 47 列依設計退役、整列搬出結案表；📎 兩列模擬補件轉 ✅）** | 2026-10-13 | **掌舵者 2026-10-13 原文：「33 項依設計不做 ==> 若合理，請依照修憲的程序拿掉」「3 項卡在 .claude/ ==> 核准同意」「2 項做不到（6 小時零 token／24 小時連續）==> 請模擬出測試情境！」「請以ＡＵＴＯ模式自動執行…我授權幫我決策」；主控代決（可隨時以 (i) 推翻）；49 列的合理性已由 Architect 鏡逐列覆核：46 列合理、3 列判不合理（§4.1.1 引擎獨立執行、§4.4.3、§4.5.2）已於同窗實作（紀錄＝證據檔〈十-7〉）；覆核若再推翻個別列，由主控回填** | §16.1 追加註記（活躍結案表＝101−47＝54 列；結案命題 (a) 改讀「活躍 54 列無未分類」，(b)(c) 不變）；§16.2：結案格為 ➖ 的 49 列（v2.1.17 當日 33 列＋v2.1.20 自 ⏸ 轉入 16 列）（其中 §4.4.3 與 §4.5.2 兩列經 Architect 鏡覆核判「不合理」、同窗實作後依 §16.5「➖ 列被推翻」移回 §16.2 轉 ✅，§16.7 現為 47 列）整列搬至新增的 §16.7「依設計退役列索引」（除列內標示【v2.1.21 訂正／註】者外，搬移前後逐字相同；條文本文留在 PRD 作史料、不構成 v2.1 需求、不入任何結案計數，再開只走 §16.5 (i)），導言追加現況計數；§11.1／§11.8 兩列 📎→✅（模擬補件，模擬時鐘不是真牆鐘：`tools/probe/zero_token_patrol_sim.py`、`tools/probe/day_long_relay_sim.py`、`AutoClaude/tests/integration/test_day_long_resume_prd11_8.py`；兩列落款附差異清單指針）；§4.3／§8 列 12／§12 寫入範圍三列於各列補落款（守衛面三件；掌舵者「核准同意」已收，格不變 ⏸，成品掌舵者同日第 3 次親跑 PASS 已套用、三列轉 ✅）；§16.3 表後追加註記（數字不動、(b)(c) 不重算）；目錄補 §16.7 一列；各退役章節本體各追加一行就地註記（純追加、不改既有條文一字；Architect 鏡 ARCH-08）；§16.5 (iii) 孤兒理論洞名單補 #1／#3／#4／#8／#9（ARCH-09）；§16.2 §6.1 啟動自檢不變式列 ⏸→✅（Architect 鏡 ARCH-10／SA 鏡訂正句 C9，劃界見該列落款）；活躍結案表現況 ✅52／⏸2／📎0＝52（另 ➖ 47 列退役，不入計數）；PRD 其餘條文一字不動。證據＝`docs/06_quality/CrossPlatform_R213_DebtZero_FourParty_Evidence.md` |
| **v2.1.22（§16.5 (i)：換 session 改依快取成本；主控／子代理保溫）** | 2026-11-18 | **掌舵者 2026-11-18 直接立案（原文：「請檢討context 25萬就切換Session的合理性, 是否應該專注在不要讓Cache過期(目標在此)! Context的容量本來就100M, 本來有些任務就需要Conext的內文, 現在變成25萬就切換, 是否變成自我閹割功能, 本末倒置!」；同場再指令三連「專注在不要讓Cache過期!」；裁決＝不設軟線、只留硬線 HARD、hold 不實作）；R216 四方（Architect／SA／SD／QA）；QA 獨立審查紀錄座標待填** | 不改既有條文一字。新增「快取成本軸」（session 層、加權 token）：主控閒置保溫（`sessionctl keepwarm`，截止＝主控最後一筆帶 usage 的 assistant 記錄＋45 分、ski-rental 上限）、子代理長等待分段（`runlong`／`waitfor`，`waitfor` 單段上限 255 秒；長前景閘擋線 270000 ms，上限取 255 而非 270 的 WHY：等 270 秒需要的 timeout 會被擋線自己擋住）；換 session 由固定 25 萬（R1）與「上次續跑寫入 ≥10 萬」（R3）**退役**，只留 autocompact 之前的硬線 HARD（§4.3 line 1022 路線；**不設軟線 T_soft、不做 hold**）；§4.5.4 AUTO 判準讀作「依成本」（快取熱⇒RESUME；已冷⇒`W_CC1·c` 對 `F(1+q)`，F4）。設計＝`docs/02_architecture/SessionSwitch_CostModel_Design.md`；驗收＝`docs/03_testing/contracts/TCS-SessionSwitch-CostModel-20261118.md`；ADR＝ADR-XPLAT-004 §2.19；就地註記於 §1.2 原則 2、§4.3、§4.5.4、§11.3；結案格見 §16.6 |
| **v2.1.23（§16.5 (i)：工作推進軸入憲——未結項登記簿、完成閘、叫醒預算、名冊收斂；AutoClaude 無人舵手）** | 2026-11-19 | **掌舵者 2026-11-19 直接立案（原文：「所以又是任務沒有結束, 工作就停滯了! AutoClaude又沒有作用了!…看看AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md哪裡出問題, 請全面檢討!」）；R217 四方（Architect／SA／SD／QA）；QA 獨立審查紀錄座標＝R217 期 A 實作的 SCG-4 獨立審查（Opus QA）；落款當下尚未執行、沒有紀錄檔，審查完成後於本列末追加註記補上檔名** | 新增第三量測軸「工作推進」：未結項登記簿（OIR）為單一資料面、完成閘看狀態不看措辭、驅動器四型與排程憑證、叫醒為預算化致動器、名冊殘局收斂、無人時由 AutoClaude playbook 推驗證類未結項；設計＝`docs/02_architecture/WorkProgress_Axis_Design.md`、驗收＝`docs/03_testing/contracts/TCS-WorkProgress-20261119.md`。不改既有條文一字；舊列追加註記（N1 判例：字面保留為史料、本列逐字承認）：①v2.1.22 列「QA 獨立審查紀錄座標待填」之座標＝`docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md`（其〈五〉為 QA 退件與修復紀錄）；②§16.2 §3.2 列（line 2696）與 §4.5.2 列（line 2720）所寫「〔待補〕」測試／「待真機驗證」已由 RV-A1 覆蓋（`RealVerify_Result_Ledger.md:73` 帳列 2026-11-18T15:26:08Z pass，含 §11.3① halt→重啟→T02 跑完），兩列字面不改；該類陳舊敘述已由 OIR 退役列 OI-20261120-015 承接 |
| **v2.1.24（§16.5 (i)：額度牆前的快取續航與到點喚醒——跨重置保溫為主、續航情境矩陣、session 內等待為主載具、外部排程為備援）** | 2026-11-20 | **掌舵者 2026-11-20 兩次直接立案**（①原文：「Current session Resets at 10:40 AM 100% used ==> 五小時重置前, Usage 100% 是否加溫棒使Cacahe維持新鮮的機制就起不了作用了, 請檢討!」；裁決選項原文：「請依照狀況, 跑以下兩桶情況: 1. 到 85% 就封存換手 …… 2. 另外預留保溫額度 …… 只有在重置距今 1 小時內才有用」；②當日 22:5x 原文：「已在 park 登記…到點後會依成本自動選擇…==> 完全沒有自動重跑, 保溫棒也沒有起作用, 請重新檢視整個方法論, 讓機制完備!」）；R218／R218-C Architect／SA 分析、SD 規格 r8（r1「依 D 分兩桶」經 QA 規格審查 FAIL、主控代決改為跨重置保溫；r3 併入 R218-C 續航方法論重檢；r4 依第二輪 QA 逐條修並與 R218-B r2 同步；r5 依第三輪 QA 逐條修並與 R218-B r3 同步；r6 與 R218-B r4 聯合改版：交叉介面以單一對照表對齊、開窗前一刻的產品面拒絕為終局、2026-11-21 跨 reset 實證數字依讀數核對改正；r7 依聯合 QA 第四輪與 R218-B r5 聯合改版：額度讀數帶年齡、陳舊先補量否則保守外推，預定時刻已知時保溫預算只算未來次數，每次保溫額度以實測取大；r8 依聯合 QA 第五輪：保溫實測改量相鄰兩次保溫叫醒的讀數差、只讀保溫輸出與重掛的回合不算真工作〔無預定時刻時的 ski-rental 上限照常觸發〕、停用哨兵的逃生口補驗收）；**規格待 SCG 獨立審查後依凍結常態規則凍結，實作未開始＝本列條文尚未生效**。版號說明：v2.1.23 由 R217（`docs/02_architecture/WorkProgress_Axis_Design.md` 附錄 A-1）預留、待其收尾窗口落款；本列是 R218 草案原列的就地重寫（草案未凍結、未生效，修憲前原文不受影響），R218-C 併入本列、不另佔號；v2.1.25 由 R218-B（真機驗證載具副作用隔離）佔用 | 立案證據＝①sid 4a45bc75 兩次撞短窗牆、續跑冷重寫 205,022＋281,035 token（逐字稿 L935、L1665）；準備帶 watch 有叫醒（L722、L1588）但處置交主控自由裁量、park 閘在有在飛子代理時不評估、保溫在牆內醒與牆後推回全 429（L923／L926、L1639→L1645）。②同 sid 18:29 主動停工並登記 park（到點 22:42）；22:42 到點判 RESUME 後依 R217「先關同 sid 舊窗再開」去關**仍開著的本視窗**，因 Claude Code 自動更新把執行中映像改名為 `claude.exe.old.1795116108051.41752` 而被映像白名單以 `image_not_allowed` 拒絕，`_cmd_fire` 以字面 `spawn_rc=1` 結案、自拆排程，無備援、無出聲；保溫因 park 標記有效而不掛；22:52 掌舵者打字才醒、冷重寫 402,080 token（`~/.autosdd/traces/park/4a45bc75-afdb-4e86-82de-be508230e99b.json`、`~/.autosdd/traces/oldwin/events.jsonl` 末行、`autosdd_sentinel_unloads.jsonl` caller `_cmd_fire:424`）。改法＝§4.2.3 追加「額度牆預留閘」（剩餘額度 ≤ 預留＋一支代理估計即停新派工、≤ 預留即收尾：停在飛代理→封存→park→掛保溫；保溫依預算跨 reset 或只在 reset 後醒一次）；§4.5.7 追加 R-4.5.7-4 牆後段；新增 §4.5.11 續航情境矩陣（R-4.5.11-1～6：矩陣規範性、視窗存活時以 session 內背景等待原地喚醒為主且外部排程降為備援、不得以終止使用者互動視窗為續跑前置、失敗不得無聲、保溫與到點喚醒統一、雙憑證）；§11.3／§11.4 註記。設計 `docs/02_architecture/QuotaWall_CacheContinuity_Design.md`、驗收 `docs/03_testing/contracts/TCS-QuotaWall-20261120.md`；結案格見 §16.6 2026-11-20 第一列 |
| **v2.1.25（§16.5 (i)：真機驗證載具的副作用隔離——產品面拒絕沙盒目標、居所帶過排程邊界、副作用帳、每案快照）** | 2026-11-20 | **掌舵者 2026-11-20 直接立案（原文：「這個Sesseion是誰開的, 根本是狀況外, 若沒有功能, 請關閉, 不要浪費TOKEN, 並回報BUG, 看要如何防止這種情況」「將以上情況以AISDLC的程序(請Architect/SA/SD/Developer考慮如何規劃設計實作, 把BUG徹底清除! 請進入檢討AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md」；同日稍早「這個是異常, 請徹底改善!」）；R218-B Architect／SA 分析、SD 規格 r5（r1 經 SCG 獨立審查 FAIL、依主控裁示改版：排程 job 環境改允許表並以命令列攜帶、正控一律以命令列帶入的替身 `claude`、產品面拒絕為終局不進失敗鏈；r2 經第二輪 QA FAIL 再改版：同一次到點的每一次 spawn 嘗試用同一替身、沙盒目標拒用沙盒外執行檔、替身可模擬成功、無頭 `claude` 站點納入；r3 經第三輪 QA FAIL 與 R218 QuotaWall 聯合改版：開窗前一刻的產品面拒絕同為終局、不允許的開關值只在沙盒目標拒絕、沙盒工作樹保持乾淨、兩份規格的交叉介面以單一對照表對齊；r4 依聯合 QA 第四輪再改版：正式目標替身驗證不得留下哨兵排程孤兒、開窗前一刻拒絕一律以專屬結束碼比對）；規格待 SCG 獨立審查後依凍結常態規則凍結，實作未開始＝本列條文尚未生效**。版號說明：v2.1.23 由 R217 預留；v2.1.24 由 R218 QuotaWall r3（含 R218-C）佔用；本列取 v2.1.25 | 立案證據＝沙盒 session 57d0ccad：RealVerify 案例以產品正式前綴登記 park 排程後被額度中斷、未清理，10:47 真排程器以真環境到點、在掌舵者桌面開出 `claude -r` 互動視窗（`~/.autosdd/traces/autosdd_session_switch.jsonl` L480～L485；逐字稿 `C--Users-wuwei-AppData-Local-Temp-AutoSDD-RV-sbx-78znhvop/57d0ccad-fa1b-4e17-bc44-e31c7642f8a3.jsonl` L37～L148），幽靈階段 output 6,504、cache_read 560,249、cache_create 83,497（`message.id` 去重），視窗佔桌面 7 小時 2 分；普查：沙盒 park 排程 17 筆入正式命名空間、11 筆被真排程器觸發（其中 2 次真 spawn），另有 handback／`.checked`／context_feed 三種真目錄外洩與 `~/.claude.json` 兩把失效沙盒信任鍵。條文缺口＝本 PRD 無任何條文規範「驗證載具不得對真環境產生副作用」（§4.5.7 隔離表只管單元測試的痕跡存取器）、§4.5 的喚醒／續跑只驗「有沒有人在動」不驗「喚醒對象是否合法」、§11.3／§11.4 要求真註冊排程卻無命名空間與崩潰清理要求。改法＝新增 §11.9（R-VER-1～6：副作用清單、隔離契約〔含排程觸發的 job〕、崩潰安全清理、產品面拒絕〔判準只吃目標自帶資料、不讀環境變數〕、每案快照 diff、全域設定不寫）、§11.4 註記、§15.5 紅線 13。設計 `docs/02_architecture/RealVerify_SideEffect_Isolation_Design.md`、驗收 `docs/03_testing/contracts/TCS-SideEffectIsolation-20261120.md`；結案格見 §16.6 2026-11-20 第二列 |
| **v2.1.26（§16.5 (i)：背景代理的主控掌控、自動換 session 演算法與新 session 接續——控制權不變式 CI-1／CI-2、封存有效期單一謂詞、換手決策表、park 等待期間額度提前恢復、交接包第 12／13 欄）** | 2026-11-22 | **掌舵者 2026-11-22 直接立案（原文：「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」；同日另要求「所有功能的E To E測試」，本項新功能自帶真機 E2E 家族 `control`）**。條文缺口＝本 PRD 對「在飛背景子代理由誰監督、封存後派工算不算仍在工作、換 session 何時換、新 session 要拿到什麼」零條文：§4.4.3 只有 Agent 硬性預算、沒有在飛代理的歸屬；§4.5.7 只管主控閒置加水位；§4.5.4 管喚醒成本、不管交接包是否含在飛代理與鏈上原話；§4.5.11 沒有「在飛代理 × 換 session」與「park 等待期間額度提前恢復」兩格。2026-11-22 實證：`65389f03` 逐字稿第 2332～2335、2516～2519 行冷叫醒閘與封存閘對同一事實給出相反答案（14 天 12 次推回）；park 等 73 小時而額度因換帳號早已恢復、封存到接手 19.5 小時靠人手貼上一輪輸出。改法＝§1.2 原則 1 後加【v2.1.26 註記】（CI-1 控制權、CI-2 可見）、§4.5.11 末加【v2.1.26 註記】（兩格）、§16.6 新增兩列；既有條文字面不變。**第四點「park 提前恢復」為主控依 2026-11-22 暴露證據追加，非掌舵者原文，掌舵者可隨時以 T1 推翻。**設計 `docs/02_architecture/Control_Handover_Design.md`、驗收 `docs/03_testing/contracts/TCS-Control-20261122.md`（REQ 48／AT 92／E2E 24／MU 49）；結案格見 §16.6 2026-11-22 兩列 |
| **v2.1.27（§16.5 (i)：額度牆 RCA 增補——擋派接線順序鎖、可行性算式加在飛燒量、保溫 ping 樣本乾淨門檻、閂鎖拆兩序列、`--pace` 標題補短窗最高帶、realverify 額度閘）** | 2026-11-23 | **掌舵者 2026-11-23 直接立案（原文：「以上的情況, 是否需要進行改善, 請進行分析改進!」，針對同日 10:00～10:40 撞五小時上限的畫面）**。條文缺口＝§4.2.3【v2.1.24】額度牆預留閘的可行性算式（`L＝V＋AGENT_EST`）未計在飛代理與背景 `claude` 行程到 reset 前的燒量；§4.5.11 的 ping 實測 Δ 未排除在飛代理區間且 n＝1 即覆蓋校準值；watch 額度閂鎖為單一序列；`--pace` 標題只印 binding 軸的帶別；realverify 無額度前置。2026-11-23 實證：逐字稿 `8feb3081…jsonl` seq 494／711／739／768／857／869／879／880／915、`quota_burn.jsonl` 10:00:02 列；12:16 保溫帳 `ping_costs=[6.0]`（約為校準值 16 倍）致過度保守擋派；12:20 被停的 Q4／W6 未驗證半成品已被運作中的 `sessionctl_guard` 載入並以污染樣本硬擋派工（證明 ②③ 須先於或同於 W11a 上線）。**本項不改 PRD 任何既有條文字面**；設計＝`docs/02_architecture/QuotaWall_CacheContinuity_Design.md` 附錄 H（r9，W11a～e）、驗收＝`docs/03_testing/contracts/TCS-QuotaWall-20261120.md` §8（REQ 70～81、AT 83～96、E2E 31～36、MU 52～65）；結案格見 §16.6 2026-11-23 列 |
| **v2.1.28（§16.5 (i)：單一權威額度判決與換帳號作廢——QuotaVerdict 唯一判決行、判決有效期、park 覆寫口退役、halt／rush／閂鎖綁帳號指紋並於換帳號時作廢與立即補量；無人值守的人工依賴點零化——舊視窗關閉不交人、AskUserQuestion 類別閘）** | 2026-11-25 | **掌舵者 2026-11-25 直接立案（原文：「以後這種不用詢問, 我要達到是真正的自動駕駛開發, 若無法達到這個目標, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經解決完備！以上若需要我決策，請依照最佳化, 最理想, 最適當的解決方案(不需要顧慮成本)，我授權幫我決策」；同日再指令：「短窗其實已重置（現在 five_hour 8%、stage=free），先前的 park 不需要了。撤銷 park 與保溫，直接繼續：==> 這裡個判斷也是有誤, 請靠程序與程式解決誤判問題」「也記得更新AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md」；同日定義可問人的類別：「『真正需要您決定的類別』==> 目前定義: 1. 會造成系統(本機, 專案, Gihub等)整個毀壞, 無法復原的情形 2. 目前Claude都使用訂閱制(須確認), 若非訂閱制, 有使用費用超過50美元」）；AP-A Architect＋SA 分析（報告＝sid 406454ea scratchpad `ap_arch_report.md`，CLOSE 窗口轉存證據檔）；SD-0 規格與設計落檔；QA 另派；規格待 SCG 獨立審查後依凍結常態規則凍結，實作未開始＝本列條文尚未生效** | 立案證據＝sid `406454ea-91fc-4481-9c11-b28ed7d9e95f`：①同一則 `--pace` 輸出自相矛盾（逐字稿 L2447：「🔴 halted…沒有新鮮快取可讀」與同輸出 `QUOTAWALL_PLAN … R=94.0`）；②同一則 watch 輸出自相矛盾（`watch9.log` 03:46：`QUOTAWALL_PLAN stage=free D=14` 與 `WATCH_VERDICT=quota` 處置「封存→park」；`quota_burn.jsonl` 03:46:19 five_hour 87%、04:00:32 0%）；③halt 標記不帶帳號、/login 後仍生效（`~/.autosdd/traces/halt_406454ea-….json` at 21:32:50，/login 於 L173 21:36:47，L210 仍印舊帳號讀數；§4.1.4「最多 180 秒自我修正」因 halt 分支不補量而失效）；④park 正確拒絕後被 `--why` 推翻（L2504→L2508），5.5 小時前的判決被當現況（L2445）；⑤主控卡在 AskUserQuestion 6 小時 19 分（L2431→L2432），期間額度事件無人處理；⑥舊視窗自動關閉重試 3 次即交人（`~/.autosdd/traces/oldwin/events.jsonl` 2026-11-24 20:50～21:08；逐字稿 L181／L222）。條文缺口＝§4.1 無「單一判決」條文，各消費端各自判讀；§4.1.4 帳號指紋只用於攤提樣本分區，未用於標記；INV-H3（halt 期間不補量）與 §4.1.4 自我修正承諾衝突且前提錯誤（usage 端點不吃額度）；§4.5.11 無「不得把可代決的動作交人」條文。harness 事實（SD-0 經官方文件現查，2026-11-25）：`/login` 無專屬 hook 事件；AskUserQuestion 預設永不逾時（`askUserQuestionTimeout` 僅 user 層設定、逾時即以模型判斷自動續行、背景 session 不計時），PreToolUse 可以 matcher `AskUserQuestion` 攔截；子代理工具呼叫與主控同經 auto mode 分類器。改法＝新增 §4.1.6（R-4.1.6-1～8）、§4.1.7（R-4.1.7-1～6）、§4.5.12（R-4.5.12-1～5）、§15.5 紅線 14；§4.1.4、§4.2.3【v2.1.24】、§4.5.10、§4.5.11 就地追加【v2.1.28 註記】（以新增行實作）；既有條文字面不變。設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`（QV／AC）、`docs/02_architecture/Autopilot_Pipeline_Design.md`（舊視窗、詢問類別閘；合入、推送與帳本棘輪屬開發管線，只住該設計、不入本 PRD）、驗收 `docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-QV-01～08、REQ-AP-AC-01～04、REQ-AP-OW-01、REQ-AP-ASK-01～02；E2E-AP-QV-01～08、E2E-AP-AC-01～04、E2E-AP-OW-01、E2E-AP-ASK-01～02）；結案格見 §16.6 2026-11-25 兩列 |
| **v2.1.29（§16.5 (i) 勘誤：v2.1.28 規格經 QA-S 獨立審查 FAIL〔P1×5、P2×11、P3×10〕後修訂——量不到改降級 cap（守 R-4.1.5-1）、消費端普查與單一家鎖、WAIT_RESET 叫醒載具、判決行附加欄、量不到 reset 不判 PARK、趕工戳記劃界、詢問類別閘判準修正；SelfImproving 巡邏改讀判決（主控代決 ①））** | 2026-11-25 | **主控依掌舵者 2026-11-25 授權句（原文見 v2.1.28 列：「以上若需要我決策，請依照最佳化, 最理想, 最適當的解決方案(不需要顧慮成本)，我授權幫我決策」）代決；SD-1 依 QA-S 報告（sid 406454ea scratchpad `qa_spec_report.md`）修訂；v2.1.28 列與其條文字面不改，修正一律以本列與各條文後的【v2.1.29 勘誤】新增行實作；QA 複審後依凍結常態規則凍結，實作未開始＝本列條文尚未生效** | 改法＝§4.1.5 末追加【v2.1.29 註記】；R-4.1.6-2、R-4.1.6-3、R-4.1.6-4、R-4.1.6-5、R-4.1.6-8、R-4.5.12-3 後各追加【v2.1.29 勘誤】；§16.6 2026-11-25 兩列下追加勘誤列（OI 登記數、實作座標）。設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md` v1.1、`docs/02_architecture/Autopilot_Pipeline_Design.md` v1.1、`docs/04_planning/ADR/ADR-XPLAT-018-autopilot-merge-carrier.md`（合入載具；部分取代 ADR-XPLAT-006 §7 兩列，屬開發管線、不入本 PRD 條文）；驗收 `docs/03_testing/contracts/TCS-Autopilot-20261125.md` v1.1（REQ-AP-QV-01～11、REQ-AP-AC-01～04、REQ-AP-OW-01、REQ-AP-ASK-01～02） |
| **v2.1.29（續；§16.5 (i) 勘誤：QA 複審 FAIL〔新 P2×6、P3×4〕後修訂——park 提前恢復與換手計畫納入單一判決、cap 只取派工閘管線、詢問類別閘不擋必填齊全的標籤題且不叫模型代決不可復原動作、`WAIT_RESET` 的保溫掛載推回不受小上下文豁免、SelfImproving 消費端檔案清單統一）** | 2026-11-25 | **同上列授權句與代決；SD-2 依 QA 複審報告（sid 406454ea scratchpad `qa_spec2_report.md`）修訂；上列與既有條文字面不改，修正一律以各條文後的【v2.1.29 勘誤（續）】新增行實作；QA 複審後依凍結常態規則凍結，實作未開始＝本列條文尚未生效** | 改法＝R-4.1.6-2、R-4.1.6-4、R-4.5.12-3 後各追加【v2.1.29 勘誤（續）】；§16.6 2026-11-25 勘誤列下再追加一列（實作座標補列、SelfImproving 檔案清單統一）。設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md` v1.2、`docs/02_architecture/Autopilot_Pipeline_Design.md` v1.2、`docs/04_planning/ADR/ADR-XPLAT-018-autopilot-merge-carrier.md`（加 D5 機器本地狀態與基線對照）；驗收 `docs/03_testing/contracts/TCS-Autopilot-20261125.md` v1.2 |
| **v2.1.30（§16.5 (i)：換帳號接手全自動化與子代理掌控訊息——排程行程 stdio 缺席時輸出不致死、排程入口未捕捉例外必留痕＋告警＋重排、armed park 提前探針量得到或具名原因、park 到點與提前到點加「同專案另一 session 在動」前置、`handoff --ack` 摘要封存後事件並 GC 舊哨兵殘骸、名冊訊息分三段、M-W1 只計子代理口徑、哨兵重放加真 tick 同輸入列）** | 2026-11-28 | **掌舵者 2026-11-22 起每輪重貼的常駐問題（原文：「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」）與 2026-11-25「真正的自動駕駛開發」；Architect＋SA 證據式分析（sid 4290bf58 scratchpad `q34_arch_report.md`）後，SD 增修（WP-SW）；本列為規格階段：QA 獨立審查並依凍結常態規則凍結後才生效，實作未開始＝本列所載需求尚未生效** | 本列**不改任何既有條文字面，也不在條文後追加勘誤行**（無條文字面與實作衝突；缺口是既有條文在特定執行環境下沒被守住，加上驗收缺口）。承接條文＝§4.5.6 R-4.5.6-4（b）（解除必經桌面級告警，簡稱 4b）與（c）（失效形態分形可稽核）、§4.1.7 R-4.1.7-1～6（換帳號作廢；R-4.1.7-4 作廢「落痕跡並出聲一次」）、§4.5.11【v2.1.26 註記】（park 等待期間額度提前恢復，含換帳號）、§1.2【v2.1.26 註記】CI-1／CI-2（控制權與可見）。缺口（證據＝Architect 報告 §6，皆當回合實查）：①**G-1**＝排程器以 pythonw 起行程時 `sys.stderr is None`，`acctswitch.reconcile` 作廢分支直接 `sys.stderr.write` 拋 `AttributeError`，哨兵 tick 未捕捉而死——排程器自報 `LastTaskResult=1`、`NextRunTime` 空白、痕跡有 `sentinel_woken` 無 `sentinel_decided`（與 R-4.5.6-4（b）「解除必經告警」相反，是無聲解除）；②**TH-B**＝armed park 期間提前探針 14 天 2 次皆 `unmeasured`（`reading=null`、無具名原因），提前恢復成功 0 次，兩次換帳號／週額度接手都靠人手開窗（空窗 19.5 與 34.4 小時）；③**TH-A（升格）**＝park 到點與提前到點不看「同專案另一 session 在動」，手動開窗而未 `--ack` 期間會雙駕駛（前置情境在真實逐字稿已發生 2 次；掌舵者真機回報座標＝交接包 `65389f03-4a29-43f2-8228-61cb3c884a4e_20261121T095211Z.prompts.md` 第 13 行「為何還有另一個視窗, 問同樣的問題?…多頭馬車!」）；④**G-5**＝`handoff --ack` 沒有「封存之後發生了什麼」摘要，且換帳號後舊哨兵殘骸（無觸發時刻的工作物件）無人 GC；⑤**G-2**＝Stop 名冊訊息把「主控刻意 TaskStop、成果已保全並記入交接包」與「被額度切斷」寫成同一句「由主控決定」（逐字稿 406454ea 第 10412 行，掌舵者據此重提問題 3）；⑥**G-4／G-3**＝量測與重放工具口徑（M-W1 把背景 shell 算成無看管；哨兵重放不帶 park／stale／帳號比對輸入）。承接方式＝設計 `docs/02_architecture/Control_Handover_Design.md` §24、驗收 `docs/03_testing/contracts/TCS-Control-20261122.md` §8（REQ-CTL-49～59）；§16.6 追加一列 |
| **v2.1.31（§16.5 (ii) 落地回填：v2.1.30 規格上線——WP-SW 實作與驗收、合入管線與 CI 分片的連動面、DEF-200-678／680／681）** | 2026-11-29 | **觸發＝§16.5 (ii)**：DEF-200-661（P2，排程入口哨兵無聲死亡）與 DEF-200-681（P2，S4U 登記的哨兵工作互動身分刪不掉）的根因落在本 PRD §4.5.6 R-4.5.6-4（b）（c）的機制內；其餘缺陷號為同窗連動（見 §16.6 2026-11-29 列）。**純回填：不改任何既有條文字面、不新增需求、不動 §16.1～§16.4 與母體 101 列，也不改上列 v2.1.30 列的任何字（該列「規格階段、實作未開始」是其撰寫當日的事實，現況以本列與 §16.6 2026-11-29 列為準）** | 本列只記「v2.1.30 所載需求已於 2026-11-28～29 實作並驗收」與三項連動：①**WP-SW**（REQ-CTL-49～59）已落地，實作座標見 §16.6 2026-11-29 列；RealVerify 真案例 RV-CTL25～35 已對 HEAD 逐條真跑入帳（帳本 `docs/06_quality/RealVerify_Result_Ledger.md`，`REALVERIFY_VERDICT=pass n=11`）；②**DEF-200-681**（本 PRD 範圍內）：S4U 無人行程登記的排程工作擁有者被記成 `BA`、本人只有唯讀，互動視窗 `Unregister-ScheduledTask` 回 0x80070005，使 §4.5.6 的舊哨兵殘骸 GC 與 `handoff --ack` 後的清理永遠拆不掉——修法在成因面（登記行程補本人 FA，新葉 `tools/lib/sched_acl.py`），不放寬任何權限門檻；③**合入管線與 CI 分片**（`tools/autopilot.py merge／push`、root-infra-ci tools/tests 三片分片）**不在本 PRD 機制內**，其 PRD 面只有 §4.5.12 與 §16.6 2026-11-25 列既有的兩項（詢問類別閘、舊視窗關閉）；此處僅登記「本期上線、連動面已收」，不把它們併入本 PRD 條文。承接＝`docs/02_architecture/Control_Handover_Design.md` §24、`docs/02_architecture/Autopilot_Pipeline_Design.md` §20、根 CLAUDE.md 同日更新 |
| **v2.1.32（§16.5 (i)＋(iii)：自動換 session 第三次立案——邊界成本換手〔累積讀取溢價 ski-rental〕、機械執行、交接完整性機械檢查、新 session 開場重驗；背景代理在飛時禁止 AskUserQuestion、收尾守衛改推代決、監督量測口徑修正）** | 2026-12-05 | **掌舵者 2026-12-05 第三次立案（sid 9d9d3c66 第 4 問，原文：「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」；同原文 2026-11-22、11-28 已立案〔v2.1.26／v2.1.30〕）；背景代理監督原文「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」（2026-11-28 立案、2026-12-05 重貼）。(iii) §16.6 2026-11-22「自動換 session」列再開症狀實際發生：M-S2 手貼接續 3／14＝21.4% > 5%（`waste_census --supervision-metrics --since-days 14`，2026-12-05〔Architect 報告〕）；Control_Handover TH-5 升級條件同窗成立（M-K1 6>2、M-K2 1>0、M-C5 2）。主控依 2026-11-25 詢問類別規則代決（不屬必問類別），掌舵者可隨時以 T1 推翻** | 不改既有條文一字。**(A) 換手**：條文缺口＝本 PRD 對「未達硬線、快取仍熱時何時換」零條文（v2.1.22 只留硬線＋冷後 F4；v2.1.26 決策表在熱快取且未達硬線時恆 STAY）。實證〔Architect 報告〕：14 天 13 支主控逐字稿，硬線 0 次觸發，讀取溢價〔上下文超出新 session 穩態 B 的部分×0.1〕合計 65,782,800 單位＝主控加權總量 49.6%；e58a7f3a 長到 60.3 萬仍靠掌舵者要求才手動交接。新增：①邊界成本換手（決策表 C 列）：A＝Σ0.1·max(0,c−B) ≥ F·(1+q_b) 且 c−B ≥ B/3（B＝150K、F＝480K、q_b＝2），只在安全邊界八條（互動且 auto、無在飛代理、無 running 背景 shell、工作樹乾淨或 wip 標籤、非已交棒且過防抖、無 K=1 待決〔自動 hold〕、無 hold、額度 CONTINUE）成立；非固定線（ski-rental，任何未來下 ≤ 2 倍事後最優）；硬線 HARD、F4、保溫不變；`sessionctl hold` 宣告「本任務需要上下文」（到下一則真人提示為止，不設時間上限——依 2026-11-18 裁決 D-2 註記）。②機械執行：派工邊界擋 Agent／Task／Workflow 並把被擋派工原文落檔；Stop 推回封存；主控封存後未 spawn 時由 Stop 以 detached 行程備援 spawn；已封存且 C 到期時掌舵者下一句不論冷熱一律轉送。③交接完整性（17 項必要資訊）：機械層追加未推提交清單、背景 shell 與輸出檔、環境綁定、K=1 待決四欄；scratchpad 改由逐字稿 environment 附件解析（修新版 harness 佈局失明）；主控層加〈提示對帳〉，finalize 逐則覆蓋檢查。④開場重驗：SessionStart 與 `--ack` 印包內事實與現況差異（零 token）。本列**再開 2026-11-18 裁決 D-1（③ 不設軟線）**：WHY＝D-1 的論據「25 萬換手想省的讀取溢價只占 0.2%」在 R1 退役後失效，實測 49.6%；C 列不是上下文大小線而是「已多付讀取費」的成本線。**(B) 背景代理掌控**：證據＝sid 4a45bc75 於 2026-11-20 10:47:47～17:46:40 卡在 AskUserQuestion 418.9 分，12 則通知排隊叫不醒、冷重寫 313,174 tok；成因＝收尾守衛 `check_pending_handoff` 在有背景代理在飛時仍推主控用 AskUserQuestion（14 天推回 7 次、5 次有代理在飛）。新增：⑤有背景代理在飛時 PreToolUse 擋 AskUserQuestion（主控本人、互動、auto；三條出路：代決／先停代理／等交卷），`check_pending_handoff` 改推「代決」；⑥監督量測口徑修正（M-W1a 子代理口徑、M-W1b 背景 shell 參考、M-W5 前景阻塞、M-W6 轉場、M-W2 去重）；WP-SUP-W（子代理在等自己背景工作）登記 P4 不實作。設計＝`docs/04_planning/ADR/ADR-XPLAT-004-token-endurance-protocol.md` §2.20／§2.21（不另立 DES，最小文件集）；驗收＝`docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`（REQ-AS-01～15、REQ-SUP-01～06、E2E-AS-01～21、E2E-SUP-01～08）；就地註記於 §4.3、§4.5.4、§4.5.11；結案格見 §16.6 2026-12-05 列 |
| **v2.1.33（§16.5 (ii)：額度判決同源——park 前置與 `sessionctl quota` 帶同一份逐字稿算計畫；watch 額度閂鎖的新派工訊號只計 roster 在飛子代理）** | 2026-12-06 | **觸發＝§16.5 (ii)**（P2，缺陷號由主控合入時登記）：①2026-12-06 05:47 `quota` 判 `QUOTA_VERDICT=PARK`（stage=close）而同刻 `park` 回 rc 4「額度足夠」——park 前置取數未帶逐字稿，計畫缺 ctx、算出 stage=free；Stop 守衛推 park、park 卻拒絕，違反 §4.1.6 單一判決。修法＝`park_reset.ruling_for` 與 `quota` 同源帶逐字稿（`S["transcript"]` 縫），量不到逐字稿退回舊行為、量不到 reset 仍拒絕、不假設 5 小時。②同日 09:16／09:41 同窗（win=14:10）同動作連兩次 `WATCH_VERDICT=quota action=NODISPATCH`（昨日 23:1x～23:3x 連 3 次；閂鎖檔 `n_latched=4` 而實在飛 3）——閂鎖的 N 把合入全套／runlong／測試起的 `claude -p` 行程計入，行程數起伏被當「新派工」。修法＝`Plan.n_agents`（只計 roster 在飛子代理）供閂鎖比較，`n_live`（含行程，燒量算式用）不變。**對 §4.5.7 與 TCS REQ-QW-76「含背景 claude 行程」的字面例外**：行程燒額度仍進可行性算式，但不再單獨構成「新派工重判」；既有條文不改，以本列為例外。無 `.claude/**` 改動。 |
| **v2.1.34（§16.5 (i)＋(iii)：封存後必有人接手——Stop 備援改為通用「封存交棒完成閘」，不再只認 dispatch 起點；封存本身不是叫醒源，沒有自主工作改用 `park --done --why` 明示）** | 2026-12-06 | **掌舵者 2026-12-06 20:59（sid 75c537aa 轉送）原話：「你為何已經停住, 請紀錄BUG, 徹底解決!派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經完備！」(iii) §16.6 2026-12-05 列「自動換 session 第三次立案」所載執行面實際失效：C 列 Stop 判 SWITCH_NOW（origin=stop）、主控依推回文字封存並結束回合，Stop 備援因「備援只認 dispatch」靜默 PASS、不留痕，無背景任務、無 park、無 spawn ⇒ 舊視窗閒置 176 分、34 萬 token 快取冷掉；暴露證據＝sid 75c537aa 逐字稿與 `switch_due` 標記（ADR-XPLAT-004 §2.20.7）。本列不改任何既有條文字面，修正以各條文後的新增註記實作：新增需求＝已有效封存的 session，在無背景任務／park／hold／K=1、封存後無真人提示時，Stop 備援必以 detached worker 開新視窗（不論 C／硬線／R2／手動封存起點）；每個不開窗的分支必留痕＋原因代號；`notify`（`AUTOSDD_SWITCH_BOUNDARY_MODE`）與非 Windows 只推回一次並指路手動 `--spawn`／`park --done`、不自動開窗（主控代決，掌舵者可隨時以 T1 推翻）；封存後結束回合若欲「只等掌舵者」須以 `park --done --why` 明示。設計 ADR-XPLAT-004 §2.20.7、驗收 TCS-AutoSwitch REQ-AS-16／17、E2E-AS-22～31；缺陷 DEF-200-703。** |
| **v2.1.35（§16.5 (i)：v2.1.34 QA 修補——封存交棒完成閘與 `AUTOSDD_SWITCH_BOUNDARY_MODE` 脫鉤，只認總開關；notify／off 不得無聲；保溫停掛以「真會 spawn」為前提）** | 2026-12-06 | **主控裁決（QA 報告 P2-1／P2-2，v2.1.34 提交 2b8990c4 的獨立審查）**：v2.1.34 列把 `notify` 掛在 `AUTOSDD_SWITCH_BOUNDARY_MODE`，使邊界模式 `off` 時封存後完全無聲、與 75c537aa 同型閒置復發。**不改 v2.1.34 列任何字**，以本列修正其中「`notify`（`AUTOSDD_SWITCH_BOUNDARY_MODE`）」一語的判準來源 | 封存交棒完成閘只看總開關 `AUTOSDD_SESSION_SWITCH_MODE`：auto 且 Windows 才開窗；notify／off 與非 Windows 一律於 Stop 推回一次指路手動 `--spawn`／`park --done --why`（**off 也推回，不得無聲**）。`AUTOSDD_SWITCH_BOUNDARY_MODE` 只管 C 列是否觸發換手，與封存交棒脫鉤。所有「hook 會代為開新視窗」文案依同一謂詞分流；`keepwarm_skip` 僅在備援真會 spawn 時停掛保溫。設計 ADR-XPLAT-004 §2.20.7 D7、TCS REQ-AS-16 註記；缺陷 DEF-200-703 修補段。 |
| **v2.1.36（§16.5 (i)＋(ii)：第七類停「自認完成、積壓在、額度足」——OIR 新增 `work` 類為積壓單一權威、`human` 必帶封閉理由集、Stop 第七類停閘取代保溫閘、保溫叫醒 `work` 判決）** | 2026-12-07 | **觸發＝§16.5 (i) 掌舵者 2026-12-07 10:3x 直接立案＋(ii) 缺陷 DEF-200-706（P1）**。掌舵者原話：「請問目前是否還有再進行任務, 若沒有就是嚴重BUG, 請進行檢討, 為何到現在還還會出現這樣的情形, AutoClaude沒有作用, 請落實完全自動化機制, 請參考AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md是否完備?, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經完備！」。**證據**＝sid `8636385a-a6eb-4e2f-a230-3cad8f3f1cfb`：04:46 收尾列出「還沒結的」四項、額度判決 CONTINUE（seven_day 12%），其後 7 次 `KEEPWARM_VERDICT=ping`（k=1..7）閒置約 6 小時；同刻 `openitems list` 為 `undriven=0`、OI-20261206-002 以 `kind=human` 立案（實為開發工作）。**條文缺口**：§4.5.11／§4.5.12 對「叫醒時有工作可做」「human 之理由」「閒置互動主控誰接手」零條文；工作推進軸（v2.1.23）只為驗收項建模，完成閘結構上看不到可自主工作的積壓。**不改任何既有條文一字**，新增 §4.5.13（R-4.5.13-1～7）；就地註記於 §4.5.11 R-4.5.11-5／-6 與 v2.1.23 列：保溫「不做任何判斷」僅在 OIR 無可自主積壓或額度不許時成立。 | 新增 §4.5.13：①積壓單一權威＝OIR `work` 類（交接包〈未完成〉封存時逐條落成 OIR）；②`human` 必帶列舉 `human_reason`；③Stop 第七類停閘（`idlework.py`，判決 CONTINUE ∧ 積壓在 ⇒ 推回「做下一件」，取代保溫閘）；④keepwarm／watch 叫醒先判、成立出 `work`、不計保溫帳；⑤合法停與防迴圈（`park --done` 須 `--human-stop`、`snooze` 有期限）；⑥⑦escalated 重驅動、無人舵手接手閒置主控＝登記未實作。設計 ADR-XPLAT-004 §2.22、WorkProgress_Axis_Design r6；驗收 TCS-WorkProgress r6（REQ-WP-113～120、E2E-WP-74～81）；缺陷 DEF-200-706。守衛面（`sessionctl_guard.py`／`converge.py`／`keepwarm.py`／`kw_run.py`／`watch.py`／`park_cli.py`）本案暴露證據＝上列 sid 逐字稿＋掌舵者真機回報。 |
| **v2.1.37（§16.5 (i)：R-4.5.13-6 escalated 重驅動由「登記未實作」轉為已實作——不改條文意思，只補實作座標與防迴圈上限）** | 2026-12-07 | **觸發＝OIR `work` 項 OI-20261207-001（v2.1.36 結案同批立案的 R-4.5.13-6 積壓，由第七類停驅動到本棒）；原話延用 v2.1.36 列（掌舵者 2026-12-07「若沒有就是嚴重BUG…請落實完全自動化機制」）。** | 不改任何既有條文：①§4.5.13 R-4.5.13-6 標題由「登記未實作」改為「v2.1.37 已實作」並補實作座標（條文本體「視為被排隊擠出而非失敗、靜默且額度 CONTINUE 時應重新驅動」一字不動；「現況 `drive` 對 `escalated` 不再驅動」改為歷史註記）；②實作＝OIR 新事件 `requeue`（`fold` 只在 `escalated` ∧ 最後升級原因＝`deferrals_exhausted` 時接受）、`openitems kick` 先 `requeue_all` 再與排隊項一併重掛；重掛後仍走 run-driver 全套判準（互動靜默／鎖／名額／額度）；每項至多 `max_requeues`（`OpenItems_Protocol/params.json`，預設 2）次，用盡留在 `escalated`；③設計 WorkProgress_Axis_Design §6.6、驗收 TCS-WorkProgress r6.1 REQ-WP-121／AT-WP-121／E2E-WP-82（RV-IW6）／MU-WP-46。R-4.5.13-7 仍為登記未實作（OIR `work` 項）。 |
| **v2.1.38（§16.5 (i)＋(ii)：推送後 CI 紅閉環——推送後必等、ci_fail 自動立案與失敗／成因擷取、雲端容量類判別與有上限重跑、CI 綠才可結案、本機 Linux 重現腿、無人窗口叫醒源、本機環境與 CI 一致）** | 2026-12-09 | **觸發＝§16.5 (i) 掌舵者 2026-12-08 直接立案＋(ii)**。掌舵者原話：「Github CI有三個錯誤, 都有慣例去檢查否?」「CI 檢測與修復, 請寫入架構, 機械檢查, 派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經完備！」「以AISDLC的程序(請Architect/SA/SD/Developer考慮如何規劃設計實作獨立審查 ==> 記住, 這是慣例!」。**證據（當回合現查）**：`gh run list --limit 200` 涵蓋 2026-11-25～12-08（14 天，非 30 天；`gh` 保存期限制）：25 筆紅／取消 run、分屬 11 個不同 SHA，主因 root-infra／windows-compat／macos-compat 三線同紅；紅到下次同 workflow 綠的間隔 0.6～4.9 小時（多數 1～3 小時）；成因多為平台相依與環境缺件（FLK2／FLK3／FLK7、runner 暫存路徑 8.3 短名、MAX_PATH、CI 無 `PYTHONUTF8`／無 `.venv`）、棘輪重釘（tools/tests 162→163）、1 筆 concurrency 取消。另 2026-12-08 22:29 `autopilot push` 的 `ci_fail` 僅留下只含 `sha=` 的 `fix-20261208T142906221835Z.md`（無消費者），OI 於 1 分 45 秒後由主控手動開立；OI-20261208-027 於 21:47 以主控親驗結案、其後 be02a8ed 仍三紅；bac716a5 的 macos 分片因 GitHub 雲端容量未取得 runner 而 cancelled、重跑後同分片仍排隊 24 分鐘以上；本機 `autopilot merge` 全套因使用者層環境變數對交棒視窗不可見而紅（已修 7f7dac34）。**條文缺口**：§4.5.12 只管人工依賴點的類別，未把「CI 紅」列為須零人工的點；§4.5.13 OIR 完成閘不驗 CI；v2.1.28 列把推送管線劃出本 PRD，致 `ci_fail`→立案→結案無需求座標（REQ-AP-CI 目前只有 CI-01 一條，住 TCS）。**不改既有條文一字**；本列僅把與人工依賴點、叫醒源、帳本完成閘相交的面入憲，合入閘演算法細節仍住 APD。 | 新增 §4.5.14（R-4.5.14-1～8＝REQ-AP-CI-02～09）。設計＝ADR-XPLAT-018 增節、`docs/02_architecture/Autopilot_Pipeline_Design.md` 增節（Architect 定稿）；驗收＝TCS-Autopilot-20261125 增列 REQ-AP-CI-02～09 與 E2E（真推送一次性分支、真 `gh`、真 OIR 驅動器排程、無人窗口真 `claude -p`、以 be02a8ed／48110959155／c75a40d5 為真實夾具重放）。守衛面：預期改動全落 `tools/lib/{ciwait,autopilot,openitems}/`、`tools/git-hooks/pre-push`，不在〈守衛面准入〉清單；若 SD 設計牽涉守衛面，暴露證據＝上列 2026-12-08 事件。 |
| **v2.1.39（§16.5 (ii)：OIR 延後判準改為依項目性質分級——案例自宣告 `NEEDS_QUIET_WINDOW`／`SPENDS_CLAUDE_TOKENS`、互動中只認真人提示）** | 2026-12-10 | **觸發＝§16.5 (ii)**：OI-20261209-011（主控現量 OIR 帳 170 次 attempt/deferred：interactive 98、quota 64、busy 8；零 token 觀測項 OB4／OB5 與零 token soak RV-SK1 各被延後 13～30 次）。根因：驅動器以「同專案 15 分鐘內任何對話記錄」一體延後所有項目，保溫 ping／watch 叫醒產生的 assistant 記錄也算互動，額度延後亦一體套用，長案與觀測項結構上永遠跑不到。**修法（WorkProgress_Axis_Design §5.1 第 2、4 步修訂、TCS-WorkProgress REQ-WP-122～124）**：①D1 項目自己宣告延後性質——案例模組常數 `NEEDS_QUIET_WINDOW`（False＝不讓路給互動）、`SPENDS_CLAUDE_TOKENS`（False＝不受 quota／window_cap 延後、不佔每窗名額），KIND 為 long／soak／observe 的模組必須顯式宣告兩者（機械鎖），未宣告＝保守值 True；busy 照舊；非 realverify 檢查沿用舊行為。②D2「互動中」只認 `origin.kind=human` 且非 harness 注入的提示（`transcript_activity.all_human_prompts`，不改該檔）。③D3 `deferrals_exhausted` 仍只由 interactive 延後累計，規則不變。被否決：固定夜間安靜窗（作息不固定）、一律取消互動延後（未來需安靜的案例被污染）、放寬 max_deferrals（只延後問題、不消除成因）。守衛面：無改動。 |
| **v2.1.40（§16.5 (i)：新增紅線 15——系統檔與專案外檔案不經掌舵者同意不刪改）** | 2026-12-10 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-10）：「你怎會去刪到這些檔案, 你模型要去避免! 包含其他系統檔! 除非我請你去查或我同意刪除, 請務必改善!」** 根因：既有紅線 10 只守治理檔，模型自己發出的刪除類 shell 指令沒有任何一層檢查目標是否為系統檔或專案外檔案。**修法（TCS-SystemFileGuard-20261210；OI-20261210-011）**：①§15.5 新增紅線 15（只加不改既有條文）；②機械物＝`.claude/hooks/block_destructive_git.py`（PreToolUse 呼叫一次 `report_sysfile_block`）＋套件 `tools/lib/system_file_guard/`（系統根與系統破壞性動詞第一層、專案外絕對路徑刪除第二層、提權與 EncodedCommand 解碼、Write／Edit 路徑）；③同意出口＝行尾 `# sysfile-ok: <掌舵者同意座標>`，`AUTOSDD_UNATTENDED` 下無效；④E2E＝RV-SFG1～3（真 `claude -p`＋真逐字稿）。被否決：加長禁用動詞清單（不認路徑，擋掉本專案自己在 `D:\tmp`／暫存的清理）、只靠記憶與紀律（掌舵者已指令機械化）。守衛面：有（hook 一行呼叫＋新套件；暴露證據＝上列掌舵者回報之真實事故）。 |
| **v2.1.41（§16.5 (i)＋(ii)：推送前偵測——本機檢查集由 workflow 檔機械推導、未覆蓋必出聲、AgentConsole 與 Linux 專屬 job 在容器跑、乾淨環境差先證後修；R-4.5.14-9～13）** | 2026-12-10 | **觸發＝§16.5 (i)＋(ii)，掌舵者原話（2026-12-10）：「CI有三個錯誤, 請問有偵測到嗎? 若沒有請找出根因, 徹底進行修正!」「為何沒有偵測出CI, 請徹底解決, 以AISDLC的程序, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查」**；缺陷載體 OI-20261210-019（CI 紅事件 OI-20261210-013，ba95b9fb 三紅）。根因（APD §22.2）：pre-push 的 leg 由手寫路徑前綴決定、CI 由各 workflow 的 paths 決定，兩者不同源；30 天重放 620 個提交中，SDD 全套 CI 跑 519 次本機跑 3 次、AgentConsole 92 次本機 0 次、Linux／macOS tools/tests 619 次本機 0 次；30 天 43 筆紅 run 中可歸因於本機無對應執行者者（a／a′／b 類）佔多數，另有不穩（test_D_77 產品競態）與乾淨環境差（成因待證）兩類。 | 只增：§4.5.14 末增 R-4.5.14-9～13；§16.6 增一列。R-4.5.14-1～8 原文不動。設計＝`docs/02_architecture/Autopilot_Pipeline_Design.md` §22；驗收＝`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §10（REQ-AP-CI-10～14）。 |
| **v2.1.42（§16.5 (i)：子代理開場精簡——專職代理 `autosdd-specialist` 以 `omitClaudeMd` 不載入根 CLAUDE.md）** | 2026-12-15 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-15）：「有背景 Subagent 執行, 沒有主 Agent 去掌控 Subagent! 這是嚴重問題」**；缺陷載體 OI-20261210-001／003。監督（watch 單支上下文 20 萬線〔【v2.1.43 加註】該 20 萬固定線已由 v2.1.43／ADR-XPLAT-004 §2.24 取代，見 §4.5.15 R-4.5.15-3〕）已在，但內建 general-purpose 開場載入整份根 CLAUDE.md，首呼叫約 9.2 萬 token，12-09 四支、12-15 兩支數分鐘即撞線被停。 | 只增：本表增此列；§16.6 增一列。不改任何既有條文。決策與被否決方案＝ADR-XPLAT-004 §2.23；量測前後＝內建 181 支首呼叫總上下文中位 91572／p90 92859，專職 33532（n=1）。 |
| **v2.1.43（§16.5 (i)：上下文線全面改成本判準——子代理 20 萬停線退役、專職代理 15 萬自停改檢查點、SendMessage 15 萬閘改成本判準、讀價係數單一家依模型；新增 §4.5.15 R-4.5.15-1～7）** | 2026-12-17 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-17，要求列最嚴重、盡速解決）：「模型有1百萬, 你每次20萬就有Reset, 有時候又沒有善用100萬的優勢, 請把這個問題, 提升至最嚴重, 請盡速解決!請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經完備！」「請檢討context 20萬就切換Sesseion的合理性, 是否應該專注在不要讓Cache過期! Context的容量本來就100M, 本來有些任務就需要Conext的內文, 現在變成25萬就切換, 是否變成自我閹割功能, 本末倒置!」**；同方向前令＝2026-11-18（v2.1.22／§16.6 該列，當時只退役主控 R1 的 25 萬線）。缺陷／立案載體 OI-20261217-017。**暴露證據（ADR-XPLAT-004 §2.24.0）**：①主控 sid `a830f4cc-948c-445b-b172-70b88b492a3d` 2026-12-17 09:33 `sessionctl watch` 日誌 `WATCH_VERDICT=budget`（上下文達 200,000），TaskStop 掉 202,008 token 的子代理 a94db9e537（67 次呼叫、27 分鐘、已付 1,401,618 單位），接手代理 a08787fc33 重建背景前 38 次呼叫付 513,627 單位；②2026-12-09（sid d7a2c6fb）6 次 `budget`、4 支代理於 201,844～220,591 被停，其中接手代理再次被同一條線停掉；③主控 C 列 14 天 18 支 session 於 316,490～419,173 到期。**結構成因**：v2.1.22 只退役主控固定線，子代理的同型固定線（ADR §2.18 D1 單支 20 萬）、專職代理本文與任務書的 15 萬自停、SendMessage 15 萬閘（`AUTOSDD_RESUME_AGENT_TOKENS`）未跟著退役；且讀價係數 0.1 被抄在五處而與官方 Opus／Sonnet 5.5＝0.05、Fable＝0.025 不符。 | 只增：本表增此列；§4.5.15 新增 R-4.5.15-1～7；§16.6 增一列。不改任何既有條文本體；被取代處僅就地加註「已由 v2.1.43／ADR-XPLAT-004 §2.24 取代」（修訂表 v2.1.42 列、§4.5 v2.1.22 註記、§16.6 2026-11-18 與 2026-12-15 列）。決策與被否決方案＝ADR-XPLAT-004 §2.24；驗收＝TCS 新契約（REQ-CT-01～10、E2E-CT-01～08，SD 增列）。守衛面：有（`.claude/agents/autosdd-specialist.md` 檢查點改寫、watch／roster 閘，暴露證據＝上列三組）；額度閘一律不放寬（R-4.5.15-6）。 |
| **v2.1.44（§16.5 (i)：CI 紅轉綠閉環整合——新增 §4.5.14 R-4.5.14-14～17）** | 2026-12-17 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-17）：「可以將Git Hub CI上紅色的項目, 若已經修復, 重新讓他變綠, 否則我很難判斷那些真的修復?」「重新執行讓他在測試一次, 若真的有過就會變綠, 以後全部如此辦理, 所以理論上, 以後CI不會有紅色!」「請把以上改善方案, 整合至CI 品質確認的架構中!」**；載體 OI-20261217-016。暴露證據＝macos-compat-ci run 49914159340、49817134417：紅 run 於後代綠結案後仍永遠留紅；run 49914159340 三分片全綠、彙總 job 排隊 15 分鐘 cancelled ⇒ 整支紅。 | 只增：本表增此列；§4.5.14 增 R-4.5.14-14～17；§16.6 增一列。不改任何既有條文本體。設計＝APD §21.12；驗收＝TCS-Autopilot-20261125 §9.9（REQ-AP-CI-15～18）。守衛面：無。 |
| **v2.1.45（§16.5 (i)：R-4.5.15-4 跨 session 代理由「程式面擋」改「維持散文規則、程式面不擋」）** | 2026-12-17 | **觸發＝§16.5 (i)，承 v2.1.43 同一掌舵者原話（2026-12-17「模型有1百萬, 你每次20萬就有Reset…提升至最嚴重」）下的契約 TCS-CtxThreshold-20261217 §9 D 主控裁決**；載體 OI-20261217-017。 | 只增：本表增此列；§16.6 增一列。R-4.5.15-4 僅就地改該句尾（跨 session 代理由「仍擋」改「散文規則、程式面不擋」），不改其他既有條文。守衛面：無。 |
| **v2.1.46（§16.5 (i)：CI 紅轉綠全路徑斷點補齊——容量紅退避重跑不永久放棄、OIR CI 驅動器到點重跑、main 紅哨叫醒主控、分片彙總剖面鍵取自分片平台；新增 §4.5.14 R-4.5.14-18～22）** | 2026-12-17 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-17）：「Github CI 又遇紅, 之前的CI QA修復架構還是有漏洞, 請確認CI是否有修復? 並檢討修復架構是否完整?! 之前說明, 必續維持Github CI全部為綠!」**；載體 OI-20261217-029。暴露證據＝main c6aade97 的 macos-compat-ci run 50012001015：分片 2 拿不到 macOS runner ⇒ 彙總紅；即時重跑 2 輪後 `cloud_capacity_exhausted`、`--heal-red` 判 `exhausted` 永久放棄，約 3 小時無機制再碰，掌舵者先於主控發現；手動重跑 attempt 4 四分片全綠、彙總仍紅（M6 id 集合 live 47 vs 落款 83：OI-016 把彙總搬到 ubuntu 後剖面鍵取執行機平台）。 | 只增：本表增此列；§4.5.14 增 R-4.5.14-18～22；§16.6 增一列。R-4.5.14-14 中「容量類依 `QUEUE_RERUN_MAX` 多輪」的上限語意由 R-4.5.14-18 延伸（即時上限後改退避，不再永久放棄），原條文字面不動。設計＝APD §21.13（斷點表①～⑧）；驗收＝TCS-Autopilot-20261125 §9.10（REQ-AP-CI-19～22）。守衛面：無。 |
| **v2.1.47（§16.5 (i)：CI 紅燈防範完整架構——無主紅＝阻斷、CI 結構變更預跑閘、macOS 容量改道、重跑轉綠＝偶發登記、普查認得容量取消；新增 §4.5.14 R-4.5.14-23～27）** | 2026-12-18 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-17～18）：「請全面檢討Github CI遇紅燈的修復流程, 不要讓紅燈都沒人去檢討與修復, 請設計出完整程式架構防範!」「我看CI還有三個問題, 請問有偵測到嗎? 會修復嗎? 若沒有偵測到也沒有進行修復, 請列BUG找出根因解決」**；載體 OI-20261218-005（總項）、OI-20261217-031（第二層）、OI-20261218-001（macOS 容量）。暴露證據＝main 上三支 macos-compat-ci 紅：c6aade97（run 50012001015）、63cb10b1（run 50053356748）為 OI-016 搬彙總後剖面鍵真回歸（修正已在 main，但後代的 macOS run 排不到機器 ⇒ 紅燈一直掛著、無任何「已處理」標示）；11755c0b（run 50100418765）attempt 1、2 皆 smoke＋3 分片 `cancelled steps=0`、annotation「Due to capacity constraints, jobs targeting macOS arm64 runners…」；63cb10b1 的 agentconsole-ci 首跑 `ResearchWatchSourceApiIT` 第 89 行紅、重跑轉綠，無人登記；14 天普查 `uncovered=2`（2aee1552、3c7a89b9 無任何立案）、`cloud-capacity=0`（分類器認不出容量取消）。 | 只增：本表增此列；§4.5.14 增 R-4.5.14-23～27；§16.6 增一列。R-4.5.14-18 的退避語意不變（改道是到點時的另一出口）；R-4.5.14-20 的叫醒判準不變（無主紅是另一條閘）。設計＝APD §21.14（斷點⑨～⑬）；驗收＝TCS-Autopilot-20261125 §9.11（REQ-AP-CI-23～27）。守衛面：Stop 閘接線（`.claude/hooks/**`）以 diff 交主控親套，本列不含守衛面檔。 |
| **v2.1.48（§16.5 (i)：CI 紅燈守護上雲——處置不依賴本機、視窗或 OIR CI 項；新增 §4.5.14 R-4.5.14-29～32）** | 2026-12-22 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-22）：「請全面檢討Github CI遇紅燈的修復流程, 不要讓紅燈都沒人去檢討與修復, 請設計出完整程式架構防範!」**；載體 OI-20261223-001。暴露證據＝排程型 macos-compat-ci run 50850853254（98510d3a）容量取消後紅 1284 分鐘無任何處置：v2.1.47 的自癒只掛在 OIR CI 項驅動器與互動視窗上，排程 run 兩者皆無。修法＝GitHub 上的 `ci-red-guard` workflow（非成功的 workflow_run＋每小時排程＋手動），狀態由 GitHub 事實推導、判準與本機同一套；仍紅且無主者寫進唯一一張追蹤 Issue。設計＝`docs/02_architecture/Autopilot_Pipeline_Design.md` §21.15；驗收＝TCS-Autopilot-20261125 §9.12（REQ-AP-CI-29 起）。守衛面：無。 |
| **v2.1.49（§16.5 (i)：週額度保留段——距重置還遠時自主工作提早停，留給真人提示與 CI 紅修復，重置前歸零、照樣用到 100%）** | 2026-12-22 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-22）：「週用量用完, 但是還剩三天才Reset, 該如何解決這個問題, 請找出解方?」**；載體 OI-20261209-011。暴露證據＝2026-12-15 19:00 重置後 2.65 天用到 99～100%，其後 4.35 天無可用額度。保留量＝min(12pp, 2pp×剩餘天)，只約束自主工作、不擋派工閘、不改任何既有條文與 §6 出廠值（新增兩鍵 `AUTOSDD_QUOTA_RESERVE_PP_PER_DAY`／`_MAX_PP`）；不花額度的長案在保留段與停工期照跑。設計＝`docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md` §3.7；驗收＝TCS-QuotaWall-20261120 §11（REQ-QW-90～96）。守衛面：無。 |
| **v2.1.50（§16.5 (i)：交棒連續性與撞線判讀——先武裝新哨兵才卸舊、撞線判讀改以結構欄位為準、舊視窗 waiting 可關）** | 2026-12-22 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-22）：「自動化機制會適時的自動切換新Sesseion關閉舊Sesseion, 若不會,請設計…並且做好新Session的接續機制, 不要遺漏必要資訊!」**；載體 OI-20261218-018。暴露證據＝sid 69e6ab81 於 2026-12-18 10:45:24 接手、62 秒後撞週額度牆，舊哨兵已卸、新哨兵未掛，12-22 19:00 重置後無人續跑；且現行字面「weekly limit」「resets Dec 22, 7pm」判成 unknown，有哨兵也會自我解除；舊窗 `status=waiting` 三次重試皆判 not_idle。設計＝ADR-XPLAT-004 §2.25；驗收＝TCS-Control-20261122 §9（REQ-CTL-60～70、RV-HC1～5）。守衛面：`.claude/hooks/context_budget_guard.py` SessionStart 兩行（交棒開出的互動視窗一開就武裝）。 |
| **v2.1.51（§16.5 (i)：CI 非綠看板——母體＝GitHub 上全部非綠、獨立對帳、逐筆單一狀態）** | 2026-12-23 | 經掌舵者立案、實作待落地 | **觸發＝§16.5 (i)，掌舵者原話：「CI上面的驚嘆號與斜線(非綠燈)為何不處理?!」「不要讓紅燈都沒人去檢討與修復, 請設計出完整程式架構防範!」「需要解決的就請解決! 這些就是BUG的由來!」**。新增 R-4.5.14-33～40；取代 R-4.5.14-1～32 中與母體、狀態、稽核、追蹤 Issue 相衝突的部分（逐條見 §4.5.14 末段取代表），舊條文原文不刪改。設計＝APD §21.12，驗收＝TCS-Autopilot §9.13。 |
| **v2.1.52（§16.5 (i)：同帳號提前重置——標記寫入後的讀數已低於門檻即作廢，不再擋到原 reset 時刻）** | 2026-12-24 | 經掌舵者立案、已實作 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-24）：「已經Reset, 繼續完成任務!」**；載體 OI-20261224-014。暴露證據＝2026-12-24 22:32 掌舵者按 Reset Usage，22:33:10 伺服器讀數週用量 0%，本機判決仍 `HALT_WEEKLY` cap=0（標記預定擋到 12-29），主控手動改名解除。新增 R-4.1.7-7；既有條文不改。驗收＝TCS-QuotaWall-20261120 §13。守衛面：無。 |
| **v2.1.53（§16.5 (i)：非綠守衛——每筆非綠都要有附證據的合理理由，否則合入、推送、收工都擋；無人修復窗口只交修正檔）** | 2026-12-24 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-24）：「以後的CI QA機制, 不能見紅!」「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」**。新增 R-4.5.14-41～43。-37 的「認領過期重派」「立案派修」加一條界線：無人窗口不提交、不合入、不推送（OI-20261224-013，主控代決：不放寬無人窗口的授權，與 R-4.5.13-7 的 commit 權限暫停一致）。舊條文原文不刪改。設計＝APD §21.12 四、十一，驗收＝TCS-Autopilot §9.13 (k)。 |
| **v2.1.54（§16.5 (i)：非綠守衛只認「原失敗測試逐支列名通過」；判定紀錄住看板；外部 PR 不擋 main）** | 2026-12-25 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-24／25）：「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」「繼續完成任務, 直到CI全綠」**；載體 OI-20261209-006。暴露證據＝獨立 QA 退件（推論式證明會把沒跑的測試當成修好、舊看板的「已修好」沒有證明、手改 Issue 可偽造根治、engine-bridge 的 `-rs` 蓋掉 `fE` 使紅時不印失敗名）。R-4.5.14-41 增註（不改原文）。設計＝APD §21.12 十一，驗收＝TCS-Autopilot §9.13 (k) 增補。 |
| **v2.1.55（§16.5 (i)：證據只認同一種作業系統；換機器才轉綠的真失敗要點名；載入失敗的檔不得修到變少）** | 2026-12-25 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-24）：「以後的CI QA機制, 不能見紅!」「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」**；載體 OI-20261209-006、OI-20261218-001。暴露證據＝獨立 QA 第二輪四條 P2：標略過後拿別平台的綠作證、macOS 重跑換 Intel 後真失敗沒有人知道、合法合併的 job 被當冒充、整檔載入失敗修好後證明不了。R-4.5.14-25、-41 增註（不改原文）。設計＝APD §21.12 十一，驗收＝TCS-Autopilot §9.13 (k) 增補。 |
| **v2.1.56（§16.5 (i)：守衛擋下時印的路都要走得通；從沒開始跑的紅憑 GitHub 註記結案；看板壓縮存放；合入快檢也挑「把被改檔當文字讀」的測試）** | 2026-12-25 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-24）：「以後的CI QA機制, 不能見紅!」「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」**；載體 OI-20261209-006、OI-20261225-009、OI-20261225-026。暴露證據＝獨立 QA 第三輪退件（載入失敗的檔修好時刪掉或改名一支測試，合入與推送就被鎖死；很多檔同時載入失敗，修好了也結不了案；改參數名、改步驟指令、標平台標籤都沒有出路）、合入第二批時 GitHub 預跑才發現兩個跨平台紅、本機下判定三次上傳逾時（看板檔 2 MB，上傳頻寬約 50 KB/s）。R-4.5.14-41 增註（不改原文）。設計＝APD §21.12，驗收＝TCS-Autopilot §9.13 (k) 增補。 |
| **v2.1.57（§16.5 (i)：先前試跑版本留下的紅，由候選自己的試跑作證；本機快檢照 GitHub 的條件跑）** | 2026-12-26 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-25）：「為何CI一直修不好, 請確認找到根因在修, 不要浪費資源地盲修!」**；載體 OI-20261209-006、OI-20261225-009、OI-20261225-024、OI-20261225-025。暴露證據＝①第二批候選在本機全套、Linux 容器、GitHub 七支試跑全綠之後，仍被非綠守衛擋在合入最後一關（擋的是更早的試跑版本留下、沒進 main 的紅）；②12-22 起 main 全綠而試跑分支 79 筆有 16 筆非綠，逐筆查出的共同成因＝本機快檢的條件比 GitHub 寬（別的平台會略過幾支、非 UTF-8 主控台、符號連結暫存夾）；③獨立 QA 第四、五輪退件與後續。R-4.5.14-41 增註（不改原文）。設計＝APD §3.2 第 4.7 步、§21.12，驗收＝TCS-Autopilot §9.13 (k) 增補。 |
| **v2.1.58（§16.5 (i)：只有 Linux 容器看得到的紅，合入前就擋下；測試與長時間驗證不靠碰運氣的秒數與外部限流）** | 2026-12-26 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-25）：「為何CI一直修不好, 請確認找到根因在修, 不要浪費資源地盲修!」**；載體 OI-20261209-006、OI-20261225-009、OI-20261120-004、OI-20261120-005、OI-20261120-008、OI-20261129-001、OI-20261209-015、OI-20261225-027、OI-20261226-001。暴露證據＝①兩次合入的 Linux 容器那一關已經紅了卻只記錄不擋，紅留到 GitHub 才現形（`66d8fc90`、`d0a6ce76`，成因都已在原處修掉）；②本機快檢的略過數估算看不懂五種常見寫法；③2026-12-26 快檢 `test_suite_lock_oi017` 紅：第一套只握鎖固定 3 秒，機器忙時第二套還沒開始等鎖就放了；④六小時、二十四小時驗證從沒跑完過：租約比哨兵下一次觸發短、續跑落到真 `claude` 被拒、額度檔過期後改問真端點而被限流；⑤停工無憑證量到 4 件、逐件查明都是量測誤算；⑥重貼交接內容洗掉編號，同一件事重複開項；⑦2026-12-26 01:37 與 01:43 兩次叫醒，三筆紅相同、只多一句本機未推筆數。設計＝APD §21.6、§21.12，驗收＝TCS-Autopilot AC-CI-06、TCS-WorkProgress REQ-WP-87／88、TCS-SessionPark AT-PK-80。 |
| **v2.1.59（§16.5 (i)：守護自己不製造紅燈；沒有程式可修的舊紅自己結案，根治判定認得搬家的步驟與每週才跑的 job）** | 2026-12-26 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-25，sid `331c9c74-51aa-4922-a0b4-bc8dca85fc1a`）：「繼續完成任務, 直到CI全綠」**；載體 OI-20261226-003、OI-20261226-005、OI-20261226-006。暴露證據＝①main 45e09620 的守護 run 51843133924、51843375453：人工判定逐群送出時，守護算完每次都搶輸，重算一次再輸就 rc 3；②看板 194 筆未結裡 70 筆是被取代、取消或沒領到機器而且過了可重跑期，沒有程式可修卻卡在待判定；③`tools/tests` 步驟拆成分片、夜間 job 每週才跑，判定工具都認不得，16 群拿得出證據也被拒收；④main 45e09620 的 macOS run 51837091164：守衛成本測試量牆鐘比值，機器滿載時假紅。設計＝APD §21.12，驗收＝TCS-Autopilot AC-CI-46g、49b 與 §9.13 (k)。 |
| **v2.1.60（§16.5 (i)：卡死的排隊不再擋住守護重跑）** | 2026-12-26 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-25，sid `331c9c74-51aa-4922-a0b4-bc8dca85fc1a`）：「繼續完成任務, 直到CI全綠」**；載體 OI-20261226-007。暴露證據＝run 51396249438 自 2026-12-24 06:30 起停在 queued、沒有任何工作在跑；守護把它當成 macOS 忙碌，看板 2026-12-26 06:18 有 11 筆等重跑、全是 macOS、全在讓路，期限最早 12-23；同日第二例 run 51351334085，連取消都被 GitHub 拒絕。設計＝APD §21.12 三（1a）、四，驗收＝TCS-Autopilot AC-CI-44d。 |
| **v2.1.61（§16.5 (i)：派工閘只把活滿兩分鐘的背景行程算成在飛；Linux 容器的暫存路徑跟 macOS 一樣深）** | 2026-12-26 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-25，sid `331c9c74-51aa-4922-a0b4-bc8dca85fc1a`）：「繼續完成任務, 直到CI全綠」**；載體 OI-20261226-014、OI-20261226-015。暴露證據＝①2026-12-26 08:09:53 同一則訊息派兩支子代理，第一支被擋、兩秒後第二支放行：讀數同為 71%，差別只在第一次量到兩支真機案例起的短 `claude -p`，被當成會連續燒 30 分鐘；近 14 天 82 支 `claude -p` 有 75 支不到 70 秒就結束，其餘都在 3 分鐘以上。②RV-AP-CI06 在修復前的樹重現不出 macOS 專屬的路徑長度紅，因為容器的暫存根只有 6 字元。§4.2.3、R-4.5.14-41 增註（不改原文）。設計＝QuotaWall_CacheContinuity_Design、APD §21.6，驗收＝TCS-QuotaWall REQ-QW-72、TCS-Autopilot AC-CI-06d、E2E-CI-5。 |
| **v2.1.62（§16.5 (i)：主控視窗意外消失時哨兵看得出來並自動接回——新增 §4.5.16 R-4.5.16-1～5）** | 2026-12-26 | 經掌舵者立案、實作待合入、真機待跑 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-26）：「剛剛無預警中斷Seseeion, 請查明原因並解決!」「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」**；載體 OI-20261226-019。暴露證據＝2026-12-26 14:56 主控 `claude.exe`（sid `85bc85f9`，pid 8244）被砍時有 1 支背景代理在飛；哨兵 15:08／15:23／15:38 三次都以「逐字稿仍有更新」判 patrol，白停 45 分鐘。設計＝ADR-XPLAT-004 §2.26，驗收＝TCS-SessionCtl §4。不改既有條文。 |
| **v2.1.63（§16.5 (i)：沒有主 Agent 在不得自己跑；週額度用完→人關窗→重置後人重開的標準流程——新增 §4.5.17 R-4.5.17-1～9）** | 2026-12-29 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-29，sid `bcf0c677-ff2e-4a9c-9762-b20ee518545f`）：「Claude已經關閉, 但是沒有主Agent下, 自己重新啟動, 嚴重錯誤浪費Token, 請馬上處理解決!」「沒有主Agent在, 請不要讓Subagent續跑, 這是嚴重的BUG」「有時侯週用量已經用完, 要好幾天才會Reset, 這時候我就會關閉Sesseion, 等週用量Reset後, 我才會開新視窗重跑, 請依照我的情況進行改進設計實作!」**；載體 OI-20261229-003。暴露證據＝sid `2d7cd9ee`：12-26 23:57 週額度用完、12-27 00:29 人關掉視窗（`closed_by_human:prompt_input_exit`），12-29 21:53 哨兵仍以 `claude -p -r` 叫醒，首回合冷寫 392,778 token，11 分鐘五小時窗 0%→21%；22:04:55 停掉後 4 秒又自行重掛。三個根因：兩條叫醒路不共用「人關的」判決、冷快取選路只算重寫一次、停止指令沒擋住父行程重掛。取代 2026-09-02「全自動續跑」裁決在「主視窗不在」時的適用。被取代或收窄的舊條文（§4.5.4、§4.5.6、R-4.5.10-2、§4.5.11、R-4.5.13-7〔作廢〕、R-4.5.14-37／-43、R-4.5.16-2／-4）各於原處加註、原文不刪。設計＝ADR-XPLAT-004 §2.27，驗收＝TCS-NoMainAgent-20261229。 |
| **v2.1.64（§16.5 (i)：守護改成安靜的設計——退役接力、一天 4 次加有需要才補一趟、自己清掉自己的綠色舊紀錄）** | 2026-12-30 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-30）：「整個CI Workflow紀錄都是ci-red-relay和ci-red-guard, 請檢討這樣的設計與間格是否合理? 請改善成最佳方案!」「這個沒有意義更干擾判讀, 請刪除」**；載體 OI-20261230-001。暴露證據＝2026-12-30 以 `gh api` 量測：近 24 小時 185 筆 run 中守護與接力占 180 筆（97%），近 7 天 1,536 筆中占 1,307 筆；兩支卡在 GitHub 排隊的預跑讓接力鏈永遠不停。§4.5.14 增註（不改原文）。設計＝APD §21.12 十二，驗收＝TCS-Autopilot AC-CI-49c～g。 |
| **v2.1.65（§16.5 (i)：A7 裁決——沒有主 Agent 在，不准自己 commit、不准 push）** | 2026-12-30 | 掌舵者裁決，即日生效 | **觸發＝§16.5 (i)，掌舵者親打原文「A7 不准」（2026-12-30 20:28，sid `b212cefa-e91e-4ce5-8d2b-2354a1180461` 第 1822 行）**；載體 OI-20261120-014。這推翻 2026-09-02「全自動：連 commit/push 都自己來」的選擇，並與 §4.5.17（沒有主 Agent 在不得自己跑）一致。現況不用改程式：`.claude/settings.unattended.json` 本來就擋下無人時的 `git commit`／`git push`。§16.2 A7 列由 ⏸ 改 ➖；本檔其他段落寫「A7（⏸）」者一律讀成「裁決不准」。施工圖 `docs/04_planning/PRD_Amendment_R121_UnattendedCommitPush.md` 改列「不採用」。 |
| **v2.1.66（§16.5 (i)：外部模型代理——MiniMax 先接、可換任何模型、逐窗用滿；新增 §4.8 R-4.8-1～30，§4.5.17 加一則增註）** | 2026-12-30 | 經掌舵者立案、實作待合入 | **觸發＝§16.5 (i)，掌舵者原話（2026-12-30，sid `3c8997d7-89e1-47c7-afc2-a155d73ed348`）：「因為Claude Code Token實在不夠用, 可以幫我整合進來Minimax…OPUS 5.6還是主控Agent」「請設計Minimax的品質控管機制」「請用整體架構設計可以切換與使用其他模型」「目前使用Minimax哪個模型? Token用量也需要被調配! 請納入設計中」「還是使用M3.x就好」「因為週用量無限, 若可以調配得當, 應該有很大幫助, 請納入需求設計」「為了增加Minimax五小時(週無限)的可用性, 請一併測試M2.x的Token用量與品質, 如:MiniMax-M2.7-highspeed, MiniMax-M2.7, MiniMax-M2.5-highspeed, MiniMax-M2.5」**；載體OI-20261230-013。摘要：主控仍是 Claude，外部模型在拋棄式容器裡當工作者（只拿得到該提交的程式副本）；預設 MiniMax M3.x；交卷自動覆驗、入學考、信任分級、合入關卡；外部額度是獨立的軸，先估再派；待辦佇列逐窗用滿。 |

> **v2.1 的變更**：附錄 B 的事實核對清單已**實際核實完成**（方法見附錄 B 開頭）。核實結果顯示 Claude Code v2.1.x **已內建**本 PRD 原本打算自建的多項能力（原生 worktree 隔離、任務 DAG、排程喚醒、零 Token 用量遙測、併發上限、官方配速門檻）。因此新增 [§15 執行方法論](#15-執行方法論與注意事項v21-新增)，並將建議架構從「大型自建 Daemon」縮減為「薄治理層 + 採用原生能力」。**§15 是實際動工時應遵循的章節**（含動工前置檢查、採用 vs 自建決策矩陣、P0–P5 分階段步驟、12 條紅線注意事項、參數校準方法與交付目錄結構）。

> **v1.0.0 → v2.0.0 修訂性質**：本版並非潤稿，而是修正 v1 中 **3 項架構級邏輯錯誤**、**6 項控制理論缺陷**、**11 項規格缺漏**與若干事實／數值錯誤。完整問題清冊見 [附錄 A](#附錄-av1--v2-問題清冊issue-register)。
>
> **重要前提（v2.1 更新）**：文中 `[需核對]` 標記多數已於附錄 B 完成核實，核實方法為直接檢視 `@anthropic-ai/claude-code` v2.1.232 的官方 npm 發佈內容與原生二進位。**但核實來源是實作內部字串，不是官方文件承諾的公開介面** —— 其中部分為功能旗標或內部識別字，可能隨版本變動。凡標示「內部」者，實作時必須有降級路徑，不可硬依賴。

---

## 目錄

**如果你只讀一章：** 決策者讀 [§0](#0-修訂重點摘要給決策者的-5-分鐘版)；**要動工的人讀 [§15](#15-執行方法論與注意事項v21-新增)**（前置檢查、決策矩陣、P0–P5 步驟、紅線清單、參數校準）。

| 章節 | 內容 | 誰該讀 |
| :---- | :---- | :---- |
| [0. 修訂重點摘要](#0-修訂重點摘要給決策者的-5-分鐘版) | v1 的 12 項主要問題與修正 | 決策者 |
| [0.6 情勢變更](#06-情勢變更cli-已內建的能力v21-核實結果) | **CLI 已內建、不必自建的能力清單** | 決策者、架構 |
| [1. 設計原則](#1-執行摘要與核心設計原則) | 七項原則、非目標 | 全體 |
| [2. 名詞與量測定義](#2-名詞與量測定義v1-缺此章是多數錯誤的根因) | 額度率 vs 上下文佔用率的區分 | 全體（**v1 錯誤根源**） |
| [3. 架構與狀態機](#3-系統架構與狀態機) | 狀態表、進入／離開條件、轉移圖 | 架構、開發 |
| [4. 模組規格](#4-模組規格) | 遙測、配速、壓縮、隔離、喚醒、防休眠、仲裁 | 開發 |
| [4.2.8 配速門檻對齊](#428-與-cli-內建配速門檻對齊v21-核實新增) | `pace_index` 形式與官方參考值 | 開發（**建議主控訊號**） |
| [4.8 外部模型代理](#48-外部模型代理v2166-新增) | 隔離、切換、品控、用量調配與佇列、派工規則 | 開發、主控 |
| [5. API Key 模式](#5-api-key-模式v1-只提一句實際無法運作) | 正規化層與硬性預算 | 開發（僅 API 模式） |
| [6. 設定檔規範](#6-設定檔規範envexample修訂版) | `.env.example` 全量 + 啟動不變式 | 開發、運維 |
| [7. state.json Schema](#7-狀態資料結構規格statejson-schema-v2) | 治理層持久化結構 | 開發 |
| [8. 例外與邊界條件](#8-例外與邊界條件擴充) | 14 項異常處置 | 開發、測試 |
| [9. 可觀測性](#9-可觀測性v1-完全缺漏) | 指標、日誌、告警 | 運維 |
| [10. 設定遷移對照](#10-v1--v2-設定遷移對照) | v1 → v2 參數變更 | 已有 v1 實作者 |
| [11. 驗收與測試標準](#11-驗收與測試標準改為可量測並解決-v1-的矛盾) | 8 組可量測判準 | 測試 |
| [12. 安全性](#12-安全性v1-完全缺漏) | 憑證、權限、注入、供應鏈 | 全體 |
| [13. 合規聲明](#13-合規聲明v1-缺漏但對本類工具至關重要) | 禁止事項與待確認法務項 | 決策者 |
| [14. 路線圖（已被 §15.4 取代）](#14-實作路線圖建議v1-無此章) | v2.0 舊版規劃，僅供對照 | — |
| **[15. 執行方法論與注意事項](#15-執行方法論與注意事項v21-新增)** | **前置檢查、決策矩陣、最小架構、P0–P5、紅線、校準、目錄結構** | **動工前必讀** |
| [16. v2.1 範圍結案帳](#16-v21-範圍結案帳scope-closure-ledgerv2117) | 結案判準、逐列結案表、三個誠實數字、修憲項處置、再開規則 | 決策者、審查者 |
| [16.7 依設計退役列索引](#167-依設計退役列索引v2121-自結案表拿掉) | 自 §16.2 搬出的 ➖ 47 列（史料、不入結案計數） | 決策者、審查者 |
| [附錄 A：問題清冊](#附錄-av1--v2-問題清冊issue-register) | 43 項 v1 問題逐條對應修正 | 審查者 |
| [附錄 B：事實核對結果](#附錄-b事實核對結果v21-已核實) | 核實方法、12 項已確認、8 項新發現、5 項待人工確認 | 開發（**動工前必讀**） |

---

## 0. 修訂重點摘要（給決策者的 5 分鐘版）

| # | v1 的問題 | 嚴重度 | v2 的修正 |
| :-- | :---- | :---- | :---- |
| 1 | **把「上下文視窗佔用率」與「額度使用率」當成同一個指標**，於額度 90% 時觸發 `/compact` | 🔴 阻斷級 | 兩者拆成獨立的量測軸（`U5h/U7d` vs `K_ctx`）。壓縮由上下文佔用驅動，且**壓縮本身會消耗額度**，故必須在 WARN 階段前完成並預留成本預算 |
| 2 | **週上限（7 天）觸發後仍只休眠到 5 小時視窗重置** | 🔴 阻斷級 | 新增 `LONG_HIBERNATE` 狀態與 OS 排程器交棒機制（最長 7 天，不可靠 in-process sleep 撐過） |
| 3 | **配速公式與狀態機互相矛盾**：驗收標準要求 75% 時收斂到 `C_min`，但公式在該情境可能算出 `C_max` | 🔴 阻斷級 | 引入「狀態併發上限表 `C_cap(state)`」，公式的輸出必須再經狀態上限夾緊 |
| 4 | 無遲滯（hysteresis）、無變化率限制、無停留時間 → 在 70%／85% 邊界會震盪抖動 | 🟠 高 | 加入遲滯帶、±1 變化率限制、最小停留時間、EWMA 平滑、死區 |
| 5 | `V_actual` 冷啟動下限在公式（0.01）與程式碼（0.02）不一致；視窗重置時 `ΔU` 為負會誤判成「零燃燒」而暴衝 | 🟠 高 | 統一為單一常數，並新增「視窗重置偵測」清空歷史緩衝 |
| 6 | 遙測失效時的失效方向未定義（fail-open 會直接爆額度） | 🟠 高 | 明定 **fail-safe**：遙測過期即降級，超時即排空 |
| 7 | 宣稱「無損喚醒不重複消耗 Token」，但 `--resume` 在快取失效後會**全額重讀整段對話** | 🟠 高 | 承認並量化此成本；新增 `RESUME_STRATEGY` 讓大型對話改用「新 Session + state.json 交棒」 |
| 8 | 預設在喚醒指令中使用 `--dangerously-skip-permissions` | 🟠 高（安全） | 改為權限模式 + 工具白名單；旁路模式需顯式開啟並隔離於容器 |
| 9 | 多 Agent 以 `git worktree` 隔離，但合併策略只寫「Fast-Forward」 | 🟡 中 | 新增序列化整合佇列（rebase → 驗證 → FF-only merge），並處理分支已存在、worktree 未提交變更、`.gitignore` 等實務問題 |
| 10 | 同帳號多專案／多 Daemon 會各自以為額度充足 | 🟡 中 | 新增帳號層級配額仲裁鎖與 Token Bucket 分配 |
| 11 | `state.json` 只能記錄單一 worktree／session，與多 Agent 設計衝突；`git_commit_hash` 長度非法；`reset_timestamp` 比 `saved_at` 晚 24 小時（5 小時視窗不可能） | 🟡 中 | Schema 升級為 v2（agents 陣列、原子寫入、校驗欄位），並修正範例數值 |
| 12 | 缺少：可觀測性、安全、ToS 合規、Agent 硬性停止、時鐘漂移、Linux 支援、dry-run、人工覆寫 | 🟡 中 | 新增第 12～15 章與相關設定項 |

### 0.6 情勢變更：CLI 已內建的能力（v2.1 核實結果）

核實後最重要的結論：**本 PRD 有將近一半的模組不需要自建。** Claude Code v2.1.x 已提供對應原生能力，自建版本只會多一份要維護的、且更容易出錯的程式碼。

| PRD 原計畫自建 | CLI 已內建（已核實） | 建議 |
| :---- | :---- | :---- |
| §4.1 遙測引擎（含未公開端點） | statusLine hook 的輸入 JSON 直接含 `rate_limits.five_hour.used_percentage` / `.resets_at`、`rate_limits.seven_day.*`、`subscription_type`、`session.total_cost_usd` | **採用**。原 T5（未公開端點）整條刪除【v2.1.4 指針：本格「整條刪除」為 v2.1 核實當時的結論，保留為歷史紀錄、**不再是現行規範**——v2.1.4 起 T5 已升格認可主源（§4.1.1〈T5 升格依據〉、§15.5 紅線 1 豁免四條件）；statusLine 只回 five_hour／seven_day 兩軸，看不到 R87 事故軸 `spend`／`extra_usage`】 |
| §9 可觀測性 | `CLAUDE_CODE_ENABLE_TELEMETRY` + OpenTelemetry 匯出，含 `claude_code.token.usage`、`claude_code.cost.usage`、`claude_code.compaction`、`claude_code.subagent.spawn` 等；支援 OTLP 與 **Prometheus exporter** | **採用**。自建指標只補「治理決策」層 |
| §4.4.1 自建 git worktree 管理 | `Agent` 工具的 `isolation: "worktree"`；`EnterWorktree` / `ExitWorktree`（含未提交變更的拒絕保護與 `discard_changes` 二次確認） | **採用**。自建 worktree 腳本刪除 |
| §7 `state.json` 內的 task DAG | `TaskCreate` / `TaskUpdate` / `TaskList` / `TaskGet` / `TaskStop`，支援 `addBlocks` / `addBlockedBy` / `metadata` / `owner` | **採用**為主，`state.json` 只保留治理層狀態 |
| §4.2 併發致動器（自行管理多個 CLI 行程） | `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`、`CLAUDE_CODE_MAX_SUBAGENTS_PER_SESSION`、`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`、`CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY` | **改為調整設定值**，而非自建行程池（大幅簡化） |
| §4.5.5 OS 排程器交棒 | `CronCreate`（`durable: true` → 寫入 `.claude/scheduled_tasks.json`，跨 session 存活，**7 天後自動過期**）；`ScheduleWakeup`（延遲**夾在 60–3600 秒**） | **混合**：短等待用 `ScheduleWakeup`，跨 5h 用 cron 或 OS 排程；`ScheduleWakeup` 上限 1 小時，**無法單次撐過 5 小時視窗** |
| §4.2 配速門檻（憑猜測） | CLI 內建的「超前燃燒」判準表（見 §4.2.8），提供官方參考值 | **對齊**，不再自訂憑感覺的水位 |
| §4.3 壓縮治理 | 自動壓縮已內建（`CLAUDE_CODE_AUTO_COMPACT_WINDOW`）；`PreCompact` / `PostCompact` hook 存在 | **採用** hook 做壓縮前 checkpoint，不自行下達壓縮指令 |

**新發現、PRD 完全遺漏的維度：**

1. **超額用量（overage / extra usage）**：額度類型除 `five_hour`、`seven_day` 外，還有 `seven_day_opus`、`seven_day_sonnet`、`seven_day_overage_included`、`overage`、`extra_usage`，且有月度支出上限與 `overage-utilization` 概念。**這代表達到訂閱限制後可能可以付費續跑**，治理決策從「凍結」變成「凍結 or 付費續跑」二選一 —— 必須是顯式設定，不能預設替使用者花錢。見 §6 的 `OVERAGE_POLICY`。
2. **額度狀態是枚舉不只是百分比**：`allowed` / `allowed_warning` / `rejected`，配合 `resetsAt` 與 `rateLimitType`。**應以此枚舉為主要狀態訊號**，百分比僅作為配速輸入 —— 比自訂水位可靠得多。🔴 **通道限定（R90 補；語意不變，只補「它住在哪」——附錄 B-13 已寫對，本條與 §15.5 紅線 7 漏寫）**：此枚舉的唯一載體是**模型 API 呼叫的限流回應標頭**（`anthropic-ratelimit-unified-status`）。⇒ 本條只對「本身會發模型請求、因而拿得到那組標頭」的元件成立；**不發模型請求的純觀測型元件結構上取不到它**，對它們而言百分比不是「次要訊號」而是唯一可得訊號。依據＝R90 四通道實測（`/api/oauth/usage` body 與其回應標頭、statusLine stdin、逐字稿，四條皆 0 命中），見 `docs/06_quality/Quota_R90_CrossAccount_Experiment.md`。
3. **週額度依模型分軌**：`seven_day_opus`、`seven_day_sonnet` 為獨立額度（Max / Team 方案可見），證實 v2 的「模型降級致動器」方向正確且可實作。
4. **前置條件**：Node.js ≥ 22；CLI 現以各平台原生二進位發佈（含 `linux-x64-musl`、`linux-arm64`、`win32-arm64`）。v2 對 Linux 支援的批評（A-24）成立。

---

## 1. 執行摘要與核心設計原則

### 1.1 背景與痛點（維持 v1 判斷，補充精確定義）

以 Claude Code 進行長時間、多 Agent 自動開發時，額度限制會以三種不同機制生效，**三者需分別治理**：

1. **5 小時使用視窗**：達上限後暫停使用，等待該視窗重置。
2. **每週（7 天）上限**：達上限後最長需等待數天，**無法靠短暫休眠規避**。
3. **每週特定模型上限**（如高階模型另有獨立週額度）。

缺乏外部治理時的具體損害：
- 任務在 Token 耗盡瞬間被截斷 → 程式碼半寫入、Git 工作區髒污、測試狀態不明。
- 固定併發數在額度充裕時吃不滿、在額度告急時瞬間撞 429。
- 缺乏喚醒機制 → 上下文丟失，或喚醒時付出未預期的全額上下文重讀成本。

> `[需核對]` 上述三種限制的**確切名稱、單位、重置語意（固定視窗 vs 滾動視窗）與是否對外暴露 reset timestamp**，必須以官方文件為準。v1 文中「72 小時／7 天」的混用已刪除——「72 小時」並非已知的限制週期。

### 1.2 核心架構原則（新增 3 項）

1. **控制面／執行面分離（Control Plane vs Execution Plane）**
   - **LLM 是執行者（Worker）**：只負責程式碼生成與工具調用。
   - **Daemon 是指揮官（Governor）**：獨立行程，負責遙測、配速、生命週期、狀態保全。Daemon 本身**不得**呼叫任何 LLM。
   > 🔴 【v2.1.26 註記】**控制權與可見（CI-1／CI-2）**：控制面對「在飛背景子代理」負有歸屬責任——任一時刻主控 session 名下有在飛子代理，則同時成立：(a) 主控行程存活，或有已出聲的「主控已死」狀態；(b) 至少一個喚醒源（harness 完成通知，加上 `sessionctl watch` 憑證有效或主控保溫在掛）；(c) 該 session 不得同時處於已交棒（真交棒前須排空，或 TaskStop 並把重派資訊寫進交接包）；(d) 任何閘對該 session 下的指令（TaskStop／封存／spawn／掛 watch）不得互相矛盾——封存的有效期由單一謂詞決定，封存後主控做過非唯讀、非監督的工作＝封存失效。上述狀態對人眼可見至少一處、不依賴人去敲指令（`status` 一行、SessionStart 公告、statusLine 區段）。本原則不改本節既有文字；設計見修訂表 v2.1.26。
2. **零 Token 消耗遙測（Zero-Token Telemetry）**
   - 一律透過**本地既有產物**（結構化遙測輸出、對話記錄檔、statusline 回寫）取得用量；**嚴禁**用 Prompt 探測額度。
   - 🔴 【v2.1.17 註記】C9｜實況＝`probe_quota`（`tools/session_resume_planner.py`）在**互動回合**且 L0 零成本端點（`endpoint_probe_verdict`）給不出正向結論時，允許單次付費探針（`claude -p`，模型取自 §6 區塊 4c 的降級角色鍵）；**無人回合**依 INV1 零付費、只掛回零成本巡邏（背景＝ADR-XPLAT-005 §3.3）。處置＝本原則讀作：「嚴禁用 Prompt 探測額度」之下有一個明文例外——互動回合且 L0 無法給正向結論時的單次付費探針；無人回合零付費。
   > 🔴 【v2.1.22 註記】快取保溫（主控 keepwarm、子代理 waitfor）的回合會消耗 token，但它不是遙測、也不探測額度；其成本另立「快取成本軸」入帳（waste_census M-K5，`--switch-metrics`；量測端已落地，仍未結項見 §16.6 v2.1.22 列）。本原則的「零 Token」範圍不變：所有保溫與換窗判準只讀本機逐字稿與痕跡。設計見修訂表 v2.1.22。
3. **雙軸額度防護（5h Window ∧ Weekly Cap）**
   - 任何派工決策必須同時通過 5 小時視窗閘門與週上限閘門，取**最保守**者。
4. **狀態無損與優雅退場（Graceful Drain & Lossless Resume）**
   - 階梯式減速 → 排空 → Git 交易保護 → Session 保存 → 精準喚醒。
5. **【新增】失效即保守（Fail-Safe, Not Fail-Open）**
   - 任何遙測不可得、逾時、解析失敗、時鐘異常，系統一律往**更保守**的方向收斂（降併發 → 排空 → 凍結），絕不維持或提高併發。
6. **【新增】量測軸分離（Quota ≠ Context）**
   - 「帳號額度使用率」與「單一 Session 上下文佔用率」是兩個獨立變數，各有各的門檻與動作，不得混用（v1 的核心錯誤）。
7. **【新增】合規優先（Compliance by Design）**
   - 本系統的目的是**尊重並平順地貼合**額度限制，而非規避。明確列為非目標：多帳號輪替／共用、憑證共享、任何形式的限流繞過。

### 1.3 非目標（Out of Scope）

- 多帳號輪替或帳號池化以擴大額度。
- 逆向工程／繞過 Anthropic 限流或計費機制。
- 取代 CI/CD；本系統只負責在**開發階段**的自動排程與整合前置作業。
- 為 API Key 模式提供「無上限自動燒錢」；API 模式必須有使用者自訂的硬性預算上限。

---

## 2. 名詞與量測定義（v1 缺此章，是多數錯誤的根因）

| 符號 | 名稱 | 範圍 | 單位 | 資料來源 | 說明 |
| :---- | :---- | :---- | :---- | :---- | :---- |
| `U5h` | 5 小時視窗使用率 | **帳號層級**（跨所有 session/專案） | % (0–100) | 遙測引擎 | 決定 WARN／DRAIN／HALT 狀態轉移 |
| `U7d` | 週額度使用率 | **帳號層級** | % (0–100) | 遙測引擎 | 週上限安全閥；亦為 BURSTING 的否決條件 |
| `U7d_model` | 特定模型週額度使用率 | 帳號層級 | % (0–100) | 遙測引擎 | 觸發「模型降級」動作 |
| `T_rem` | 5 小時視窗剩餘分鐘 | 帳號層級 | 分鐘 | `reset_timestamp - now` | 配速分母 |
| `T_rem_7d` | 週額度重置剩餘秒數 | 帳號層級 | 秒 | `weekly_reset_timestamp - now` | `LONG_HIBERNATE` 依據 |
| `K_ctx` | **上下文視窗佔用率** | **單一 Session 層級** | % (0–100) | 對話記錄檔 / statusline | 觸發壓縮的**唯一**依據 |
| `V_safe` | 安全燃燒率 | 帳號層級 | %/分鐘 | 計算值 | 剩餘額度均攤到剩餘時間 |
| `V_actual` | 實測燃燒率（EWMA） | 帳號層級 | %/分鐘 | 計算值 | 平滑後的觀測值 |
| `C(t)` | 當前允許併發 Agent 數 | 系統層級 | 整數 | 計算值 | 控制器輸出 |

**關鍵釐清（v1 錯誤來源）**

- `/compact` 壓縮的是 `K_ctx`（上下文視窗），**不會**降低 `U5h`／`U7d`。
- 壓縮動作本身需要模型讀完整段對話並產生摘要，因此**會顯著推升 `U5h`**。在 `U5h = 90%` 時執行壓縮是反向操作。
- 「額度」是帳號共享資源；「上下文」是每個 session 各自的資源。兩者的門檻不可共用同一組環境變數（v1 的 `TOKEN_COMPACT_PERCENT=90` 已廢除，見 §10 遷移對照表）。

---

## 3. 系統架構與狀態機

### 3.1 架構圖

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§3.1 架構圖：單一 Daemon＋7 模組」；條文本文留作史料，現況以該列依據為準。

```
┌───────────────────────────────────────────────────────────────────────┐
│                  AutoClaude Daemon (單一實例，檔案鎖保護)              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐ │
│  │ 1 遙測引擎    │→ │ 2 配速控制器  │→ │ 3 派工/生命週期│  │ 5 可觀測性 │ │
│  │  Telemetry   │  │  Pacing Ctrl │  │  Dispatcher   │  │ Metrics/  │ │
│  │  (零 Token)  │  │  (含遲滯)     │  │  (硬性預算)   │  │ Log/Alert │ │
│  └──────────────┘  └──────────────┘  └──────┬───────┘  └───────────┘ │
│         │                  │                │                         │
│         ▼                  ▼                ▼                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────┐ │
│  │ 帳號配額仲裁  │  │ 4 狀態保全與  │  │ 6 Git 整合    │  │ 7 防休眠   │ │
│  │ (跨專案共享)  │  │   喚醒 Resume │  │   佇列        │  │ Keep-Awake│ │
│  └──────────────┘  └──────────────┘  └──────────────┘  └───────────┘ │
└──────────────────────────────┬────────────────────────────────────────┘
                               ▼
        ┌──────────────────────────────────────────────────┐
        │  Claude Code CLI 實例 × C(t)（各綁定獨立 worktree）│
        │  headless 模式 + hooks 回報 + 硬性 turn/時間上限   │
        └──────────────────────────────────────────────────┘
```

### 3.2 狀態機（補上 v1 缺少的進入／離開條件、遲滯、單向鎖存）

| 狀態 | 進入條件 | 離開條件 | `C_cap` | 允許的動作 |
| :---- | :---- | :---- | :---- | :---- |
| `INIT` | 程序啟動 | 環境驗證通過且取得首次遙測 | 0 | 驗證設定不變式、取得帳號基準、掃描殘留 state.json |
| `CRUISING` | `U5h ≤ WARN − HYST` 且週閘門通過 | 任一升級條件成立 | `C_max` | 正常派工 |
| `BURSTING` | 見 §4.4 突刺判準（全部成立） | 任一判準失效 | `C_max` | 全速派工 |
| `THROTTLING` | `U5h ≥ WARN` 或 `U7d ≥ WEEKLY_WARN` 或 遙測過期 | `U5h ≤ WARN − HYST` 且遙測新鮮 | `C_throttle` (1) | 降併發、模型降級、禁止高成本任務類別 |
| `DRAINING` | `U5h ≥ DRAIN` 或 `U7d ≥ WEEKLY_DRAIN` 或 遙測逾時 | **僅能由視窗重置離開（單向鎖存）** | 0 | 停止派新工，允許進行中 Step 收尾（受硬性預算限制） |
| `FREEZING` | `U5h ≥ HALT` 或 排空逾時 或 429 重試耗盡 | 保全完成 | 0 | 寫 state.json（原子）、各 worktree commit、釋放 Agent |
| `WAITING_RESET` | 保全完成且 `T_rem_7d` 未觸發長休眠 | 到達 `reset + buffer` 且遙測確認已重置 | 0 | 分片休眠、保持喚醒、定期驗證 |
| `LONG_HIBERNATE` | `U7d ≥ WEEKLY_HALT` | 到達週重置時間 | 0 | **交棒給 OS 排程器**、釋放防休眠、Daemon 可安全退出 |
| `RESUMING` | 遙測確認額度已重置 | 首個 Agent 成功接手 | 1 | 依 `RESUME_STRATEGY` 喚醒；失敗則退避重試 |
| `HALTED_MANUAL` | 使用者下 `autoclaude pause` | 使用者下 `resume` | 0 | 人工覆寫，優先於一切自動決策 |

**單向鎖存（Latching）設計理由**：`DRAINING` 以上狀態不可因用量讀數小幅回落而退回 `CRUISING`。額度使用率是單調遞增的（在同一視窗內），任何「回落」都代表遙測抖動或視窗重置；前者不該觸發升併發，後者應走正式的重置流程。v1 未定義此點，會導致在 85% 邊界反覆進出排空。

### 3.3 狀態轉移圖

```
 INIT ──► CRUISING ◄────────────► BURSTING
            │  ▲                      │
     U5h≥70 │  │ U5h≤67              │ 判準失效
            ▼  │                      │
        THROTTLING ◄──────────────────┘
            │
     U5h≥85 │ (單向)
            ▼
        DRAINING ──► FREEZING ──┬──► WAITING_RESET ──► RESUMING ──► CRUISING
                                │                          ▲
                     U7d≥90     └──► LONG_HIBERNATE ───────┘
                                       (OS 排程器交棒)

 任一狀態 ──(使用者指令)──► HALTED_MANUAL
 任一狀態 ──(遙測逾時>600s)──► DRAINING
```

---

## 4. 模組規格

### 4.1 遙測引擎（Telemetry Engine）

> 🔴 【v2.1.21 註記】本章下列小節已列入 §16.7 退役索引、不構成 v2.1 需求：§4.1.1 的 T1（OTel 本機遙測）、T2（逐字稿本機加總）、T4（/usage 程式化解析）、引擎獨立執行時的額度遙測、本機推估安全邊際 15pp；§4.1.2 新鮮度三段式（180／600／1200s）。§4.1.1 的 T3、T5 與 §4.1.3～§4.1.5 不在此列，現況見 §16.2；條文本文留作史料，現況以 §16.7 各列依據為準。

#### 4.1.1 資料來源分層（v1 的重大缺漏：只寫了未公開端點）

依**可靠性與合規性**排序，實作時必須全部支援並可降級：

| 層級 | 來源 | 可靠性 | 備註 |
| :---- | :---- | :---- | :---- |
| **T1（首選）** | Claude Code 的結構化遙測輸出（OpenTelemetry metrics 匯出至本地 collector） | 高，官方支援 | `[需核對]` 啟用方式與 metric 名稱／attributes。此為零 Token、官方支援的正途 |
| **T2** | 本地對話記錄檔（session transcript，內含每則訊息的 token usage） | 中高 | `[需核對]` 檔案路徑與 schema。可自行加總得到「本機消耗」，但**看不到其他機器／其他專案的消耗** |
| **T3** | statusline hook 回寫：由 CLI 主動呼叫的 statusline 腳本，將取得的 session/用量資訊寫入 Daemon 監看的檔案 | 中 | 注意方向：statusline 是 **CLI 呼叫腳本**，不是 Daemon 去輪詢 CLI（v1 描述方向錯誤） |
| **T4** | 官方用量查詢介面（如 CLI 的用量指令）之程式化解析 | 低（輸出格式可能變動） | 需容錯解析，格式變動時降級而非崩潰 |
| **T5（v2.1.4 升格：認可主源）** | 未公開的 OAuth usage HTTP 端點（唯讀 `GET /api/oauth/usage`） | 中高（未公開介面仍可能變動，故失效降級路徑不可拆除） | v1 列為主要方案、v2 降為選用；**v2.1.4 經掌舵者 2026-08-16 拍板升格為認可主源**（依據見下方〈T5 升格依據〉；使用邊界受 §15.5 紅線 1 豁免條款四條件約束） |

**T5 升格依據（v2.1.4，掌舵者 2026-08-16 拍板；R107 四方複審通過＝4×APPROVE_WITH_CONDITIONS，條件已同批落款，已生效；紀錄＝`docs/06_quality/CrossPlatform_R107_Review.md`）**——四項皆為實測結論，不是偏好：

1. **零 token 成本**：該呼叫不是模型推論，不吃額度、不進 5 小時視窗（`tools/lib/quota_meter.py` 檔內 `USAGE_URL` 註解逐字；R90 探針同一結論）。
2. **帳號層級權威讀數**：server 依帳號方案自己算好 utilization 回百分比，本機不自行推導分母；且回應含**全部**計費軸（R90 實測頂層 17 鍵）。對照 T3 statusLine 只回 five_hour／seven_day 兩軸的 `used_percentage`／`resets_at`，結構上看不到 `spend`／`extra_usage`——正是 §15.1 第 3 項認定「本專案最危險的單一失敗模式」所在的軸（R87 事故：該軸撞頂時 13 個 subagent 全滅、燒 1,319,703 tokens，而訂閱窗還有 37% 餘裕）。
3. **R90 四通道實測勝出**：本機可達四通道（端點 body／同 API 回應標頭／statusLine stdin JSON／逐字稿）逐一量測，唯端點 body 給出全軸讀數；見 `docs/06_quality/Quota_R90_CrossAccount_Experiment.md` §一。
4. **失效 fail-safe**：任何失效（斷網／401／schema 變動／無憑證）一律回「量不到」且各有可分辨的失效字面；量不到**不是不設限**——降級 cap＝`Policy.degraded_cap` 現查（SSOT＝`tools/lib/quota_policy.py`，本 PRD 不複寫數字；上界不變式 `1 ≤ degraded_cap ≤ cap_prepare` 見 §4.1.5），方向保守。

**T1／T5 劃界（v2.1.4 落款補注）**：T5 升格不改變 T1 的「首選」地位——兩者量的不是同一軸：T1（OTEL）匯出的是**本機行程**的消耗指標，T5 給的是**帳號層級**全計費軸權威讀數（含 R87 事故軸 `spend`／`extra_usage`）；帳號層級水位治理以 T5 為認可主源，T1 是官方支援的本機遙測正途，兩者並行、不互為替代。

T5 的實作站點唯一（端點知識不得有第二個家）＝`tools/lib/quota_meter.py`。§6 與本節升格的整合已由 R107 四方複審一併裁決（4×APPROVE_WITH_CONDITIONS，同批落款；紀錄＝`docs/06_quality/CrossPlatform_R107_Review.md`）：**不做 `TELEMETRY_ALLOW_UNDOCUMENTED_ENDPOINT` kill-switch 旗標**——該旗標全庫零實作（2026-08-28 現查：全庫命中僅文件 3 處、零程式／設定消費端），紙上開關只會製造「有守衛」的假外觀；未文件化端點（T5）的遙測**恆啟用**，防護不靠開關、靠 §15.5 紅線 1 豁免四條件（唯讀 GET／單一程式站點／TTL≥180s 節流／失效降級出聲），落字見 §6 區塊 2。

**關鍵限制（必須寫入文件並告知使用者）**：`U5h`／`U7d` 是**帳號層級**指標。T2/T3 只能觀測本機用量。若同一帳號在其他裝置或 Claude 網頁端使用，本機推估會**低估**真實用量。因此：
- 必須支援「權威來源」（T1/T4/T5）與「本機推估」（T2/T3）的差異偵測；
- 當只有本機推估可用時，強制套用 `LOCAL_ESTIMATE_SAFETY_MARGIN`（預設 15 個百分點）壓低所有門檻。

#### 4.1.2 新鮮度與失效處理（v1 完全缺漏）

```
telemetry_age = now_monotonic − last_successful_poll
  age ≤ POLL_INTERVAL × 3           → 正常
  age >  POLL_INTERVAL × 3 (180s)   → 強制 THROTTLING，發警示
  age >  TELEMETRY_TIMEOUT (600s)   → 強制 DRAINING
  age >  TELEMETRY_TIMEOUT × 2      → 強制 FREEZING（視為額度狀態不明）
```
輪詢自身失敗需採指數退避，避免對來源造成壓力；退避期間**不放寬**任何門檻。

#### 4.1.3 視窗重置偵測

```
若 U5h(t) < U5h(t−Δ) − RESET_DROP_THRESHOLD (預設 20 pp):
    判定為 5 小時視窗已重置
    → 清空燃燒率歷史緩衝
    → V_actual ← V_safe（中性初值，使比率=1，輸出 C_default）
    → 若處於 WAITING_RESET，轉入 RESUMING
```
v1 的 `delta_u = max(0.0, ...)` 會把重置造成的負差值壓成 0，使 `V_actual` 掉到下限、比率暴衝，喚醒後第一個控制週期就直接跳到 `C_max` —— 這是最容易在重置後立刻再撞牆的路徑。

> 🔴 【v2.1.17 註記】C12｜實況＝實作的視窗重置判準比條文更靈敏：`tools/lib/quota_pace.py` 的 `_ROLLOVER_EPS`＝0.5（任一下降超過 0.5pp 即斷點，`segments()`），不是 `RESET_DROP_THRESHOLD`＝20pp。處置＝註記實作值與理由：判準更靈敏、方向安全；條文的 20pp 保留為歷史字面，§4.2.4／§11.2 引用的「跌幅 ≥ `RESET_DROP_THRESHOLD`」讀作「視窗翻頁」。

#### 4.1.4 帳號／方案變更偵測（Plan-Change Adaptive Amortization）（R93 新增）

**問題**：§4.2 的跨窗攤提換算比（實作見 ADR-XPLAT-005／R86 校準文件）從歷時
落款差分推估，該落款持久且永不輪替。帳號的容量發生變更時（更換訂閱方案，
或更換同組織下容量不同的帳號），舊方案與新方案的樣本會混在同一個估計池，
導致換算比被錯誤方案的燃燒特性汙染——這個風險**不隨時間自癒**（落款是持久
的，不像快取有 TTL）。

**核心指紋**：以帳號本次讀數中「屬於既有已分類桶名集合（`KNOWN_KINDS`，見
ADR-XPLAT-005/007 既有定義）」的 kind 集合作為指紋。伺服器新推出一個尚未
分類的計費軸（schema 演進）**不算**方案變更；已分類軸的增減（例如訂閱方案
變更導致某個既有額度類型消失或新增）**才算**方案變更訊號。

**適配機制**：每一次落款附帶當時的核心指紋；估計換算比時只採信與**當前**
核心指紋相符的歷史樣本。方案容量無論從大變小或從小變大，只要核心桶集合
因此改變，舊樣本結構上都不會混入新方案的估計池——兩個方向對稱處理，不需要
額外的「哪個方向該不該計入」判斷。

**已知限制**（誠實揭露，非缺失）：

🔴 **R93 二次訂正（獨立 Architect 複審 REJECT 承接，`DEF-200-114`）**：下面第一點
「需要帳號身份識別（涉及憑證處理，非本節範圍）」與實測不符，PRD 與實作已於本輪
一併修正——`docs/06_quality/Quota_R90_CrossAccount_Experiment.md` §2.3-2.4 用
真實 Pro→Team 換帳號資料證明：核心桶集合指紋本身**不具身分鑑別力**（真實換帳號
差異軸與同帳號兩次自然翻動逐字相同，3 命中 2 假陽性；29% 的舊帳號樣本與新帳號
指紋逐字相同，偽陰性，且不限同方案）。帳號身份識別**不涉憑證處理**——
`anthropic-organization-id`／`anthropic-workspace-id` 就在既有取數呼叫的回應
標頭裡，本輪已納入指紋（見 ADR-XPLAT-009 §6 的完整訂正），第一點限制範圍因此
收窄。核心指紋機制（前段〈適配機制〉描述的桶名集合分區）本身**不變**、仍是
安全方向，只是不再單獨承擔「偵測換帳號」的角色。

- ~~同一方案下更換帳號、核心桶集合恰好相同時，本機制與 §4.1.1 既有的帳號層級
  盲區同型，結構上偵測不到，需要帳號身份識別（涉及憑證處理，非本節範圍）。~~
  **本輪已解決**：帳號身份訊號（回應標頭雜湊，零額外網路／token／憑證處理）
  併入核心指紋，同方案換帳號現在可以被拆開。殘餘限制縮小為：同一個
  組織／工作區下方案原地變更、且核心桶集合恰好沒變時仍抓不到（需要伺服器
  揭露方案本身的識別欄位，payload 現況無此欄）。
- **新補齊的邊界**（本節此前漏列，獨立 Architect 複審指出）：不同方案但核心
  桶集合恰好相同時，若對應到不同帳號（組織／工作區不同），本輪的帳號身份
  訊號一併解決；若是同一個組織／工作區下發生，仍是上一點的殘餘情境。
- 快取新鮮度視窗（§4.1.2，180 秒）只判斷時間新鮮度，不判斷帳號/方案身份；
  換帳號後最多 180 秒的窗口內可能仍採信切換前的讀數，下一次量測即自我修正。
- 換方案發生當下已經在執行中的 Agent／扇出工作不受本機制的未來派工決策
  影響，會依原方案／新方案的實際容量自然消耗至結束，這是物理限制而非設計
  疏漏。
- 歷史校準基準（本節之前累積的樣本）在本機制上線的當下因缺乏指紋資訊而
  永久不再參與估計，是刻意的、方向安全的信心度重置，而非資料遺失。
- 帳號身份訊號上線那一刻對既有樣本池同樣是一次性、方向安全的信心度重置
  （既有落款皆無帳號標籤），與上一點同型。
- 帳號身份訊號跨機器／同帳號多工作區的穩定性尚未有一手觀測驗證；方向仍安全
  （過度區分只讓樣本池變小、退回保守估計，不會讓攤提放寬）。

**非目標澄清**（呼應 §1.3）：本機制的目的是被動適配使用者已經自然發生的
合法方案/帳號變更，其估計結果只會讓攤提**更貼近真實情況**（可能更寬鬆也
可能更保守，取決於新方案的實際容量），**不是**協助偵測或切換帳號以規避
額度限制的機制。

> 🔴 【v2.1.28 註記】本節「換帳號後最多 180 秒…下一次量測即自我修正」在 halt 標記有效期間曾不成立（halt 分支不補量；立案證據見修訂表 v2.1.28 ③）。自 v2.1.28 起由 R-4.1.6-6（halt 不壓補量）與 §4.1.7（標記綁帳號、換帳號作廢）保證；帳號指紋的用途由攤提樣本分區擴及標記與判決。

#### 4.1.5 遙測全失效時的收斂姿態（v2.1.8 修憲；標的＝§8-6）

**原條文（§8-6／§4.1.2）**：全部失效 → `DRAINING` + 告警，絕不猜測用量繼續派工；
`age > TELEMETRY_TIMEOUT (600s)` → 強制 `DRAINING`。

**衝突事實（本包當回合實測）**：

| 觀測 | 實測值／逐字 | 為什麼這讓原條文在本實作裡到不了 |
| :---- | :---- | :---- |
| 量不到時的 cap | `tools/lib/quota_policy.py` 出廠 `degraded_cap=4`、`cap_converge=4`、`cap_prepare=2`；本包實跑 `degraded_cap == cap_converge` ⇒ **`True`**【v2.1.4 落款注：此欄為 v2.1.8 立案當時實測，保留為歷史證據；R100 已依 R-4.1.5-1 收緊出廠值至 ≤ `cap_prepare`，現值一律現查 `ENV_SPEC`】 | 「完全量不到」與「量到 70% CONVERGE 帶」在致動器上是**同一個 cap** ⇒ 量不到沒有換來任何收緊 |
| 量不到時的帶別 | `tools/lib/quota_gate.py::draining()` 對 `BAND_UNMEASURED` 明文 `return "unknown"` | `draining()` 結構上永遠不會對量不到回 `"yes"` ⇒「全失效 → `DRAINING`」在本實作**沒有可達路徑** |
| 訊息面 | `tools/lib/quota_gate.py:551` 逐字：`⚠️  額度水位**量不到**（source=...）⇒ 本次不節流，扇出照常放行。`；同檔 `:832` 註解自述「量不到時 `decide()` 回 `degraded_cap`（不是不設限、也永不 halt）」 | 同一個決策有兩份互相矛盾的敘述，而**只有訊息那一份有讀者** |

**R-4.1.5-1（量不到 ⇒ 收斂到 `cap_prepare` 語意）** 遙測全失效（`TELEMETRY_SOURCE_ORDER`
逐一降級完畢，且逐字稿裡沒有可當地板的未復原撞線）時，致動器的硬上限必須**至少**收到
「準備下一次 reset」那一帶的緊度：`cap ≤ cap_prepare`。

- **為什麼改寫成 cap 而不是維持 `DRAINING`**：`DRAINING` 是**狀態機**的字，本實作沒有那個
  狀態物件，只有 band ＋ cap（唯一判讀入口＝`quota_policy.decide()`）。用不存在的物件寫
  需求，下游只能靠推論落地，而推論不會轉紅。改寫成 cap 語意後方向完全相同、且更緊
  （`cap_prepare` 嚴格緊於現行 `degraded_cap`），並且**可以直接驗收**。
- **為什麼不是 `cap = 0`**：0＝靜默鎖死，本實作已明文禁止。🔴 **引文歸屬（v2.1.9 訂正）**：
  「非 halt 一律 `>=1`：**禁止靜默鎖死**；上界 `max_fanout`」這句掛的是
  `tools/lib/quota_policy.py::_clamp()`，**不是** `_bound()`——後者函式體實查只有
  `return rec if cap is None else min(rec, cap)`（沒有任何下界），它的註解講的是另一件事
  （`rec > cap` 是自相矛盾的建議）。兩支同在該檔相鄰兩處、名字相似，而只有 `_clamp()` 真的
  夾下界 ⇒ 依錯的那一支去找實作會找到一個不存在的保證。量不到不是「已經撞線」，把它折成
  halt 就是把「量不到」當成「量到 100%」——與下一段那條紀律的另一邊撞上。

**🔴 與既有紀律「量不到 ≠ 量到零」如何共存（本節最容易被誤讀的一格）**

那條紀律禁止的是**把 unmeasured 當成一個具體讀數去做推論**——當 0% 而放行、當 100% 而
halt、把過期讀數「上調一個安全邊際」當成新讀數（`read_quota()` 的 `stale-cache` 分支
逐字：「這個量非單調（視窗翻頁會驟降）也非等速……所以『上調一個安全邊際』同樣是猜」）。
它**不**禁止「在不知道的情況下把行為收緊」：收緊不需要一個假讀數當前提，它需要的只是
「我不知道」這件事本身。

兩者在判準上也分得開，而且分界線是機械可查的：

- 造假讀數 ⇒ `band` 會變成一個具體帶別（可觀測的違規）。
- 依「不知道」收緊 ⇒ 只動 `cap`，`band` 逐字仍為 `BAND_UNMEASURED`。

⇒ **規範性要求**：本條只動 `cap`。`band` 必須繼續是 `unmeasured`、`draining()` 必須繼續
回 `"unknown"`；既有鎖 `tools/tests/test_context_budget_guard.py::
PrdDrainPercentMapsToTheBandsTest::test_the_three_state_answer_never_folds_unmeasurable_into_no`
不得因本條而鬆動。

**🔴 這個旋鈕有幾個家（v2.1.9 補；擇一寫死，並修掉一處自相矛盾）**

`§6` 區塊 2 的 `TELEMETRY_UNMEASURED_CAP` 與實作面既有的 `AUTOSDD_QUOTA_DEGRADED_CAP`
（→ `tools/lib/quota_policy.py::Policy.degraded_cap`；`tools/lib/quota_policy_env.py::ENV_SPEC`
實查 `EnvVar("AUTOSDD_QUOTA_DEGRADED_CAP", "degraded_cap", 4, "int", 1.0, None, "量不到時的
上限（絕不是「不設限」）", "policy")`）**治的是同一個數字**。三個候選處置與判決：

| # | 候選 | 判決 |
| :-- | :---- | :---- |
| (i) | **同一旋鈕的兩個命名面**（PRD 面 `TELEMETRY_UNMEASURED_CAP` ↔ 實作面 `AUTOSDD_QUOTA_DEGRADED_CAP`），對映機械登記，數值 SSOT 在實作面 | ✅ **採用**。本文件**已有同型判例**：`TOKEN_WARN_PERCENT`／`TOKEN_DRAIN_PERCENT`／`TOKEN_HALT_PERCENT` 三個 PRD 面名字對映到 `Policy.converge_pct`／`prepare_pct`／`halt_pct`，而那個對映**已經有機械物**＝`tools/tests/test_context_budget_guard.py::PrdDrainPercentMapsToTheBandsTest._PAIRS`（分母直接讀本 PRD 檔）⇒ 沿用既有形態，不發明第二種 |
| (ii) | 新旋鈕再夾（`cap = min(degraded_cap, TELEMETRY_UNMEASURED_CAP)`） | ❌ 同一個數字兩個家：讀者要判「現在生效的是哪一個」得讀程式碼。兩個家的漂移方向是**放寬**（任一家被調鬆就鬆） |
| (iii) | 只在 `decide()` 內夾死、不設任何 env 鍵 | ❌ operator 失去唯一的收緊手段，而本節整段的立案就是「量不到時要能收得更緊」 |

⇒ **規範性要求**：
1. 對映必須進 `_PAIRS` 那張表（同形新增一列 `("TELEMETRY_UNMEASURED_CAP", "degraded_cap")`），
   於是兩邊漂開時會**真的轉紅**，而不是靠讀者自行推論。
2. **不新增第二個 env 鍵**。`.env.example` 的 `TELEMETRY_UNMEASURED_CAP` 是 PRD 面的名字，
   載入時映到 `degraded_cap`。
3. **出廠值的家在實作面**，本 PRD 不複寫數字（現查 `ENV_SPEC`）；本 PRD 只登記**約束**：
   `1 ≤ degraded_cap ≤ cap_prepare`。上界是本次修憲新增的部分，也是 F1 唯一的內容。
4. 🔴 **修掉一處自相矛盾**：原 `.env` 註解寫「留空＝取 `cap_prepare`」，而同一次修憲新增的
   `AVAILABILITY_MIN_DWELL_SECONDS` 寫「留空＝取實作預設」——兩種「留空」語意不同，且前者
   在實作面**不成立**（留空時 `ENV_SPEC` 給的是 `degraded_cap` 的出廠值 **4**，而
   `cap_prepare` 實查為 **2**，`4 > 2` 直接違反本節上界）。統一為「**留空＝取實作面出廠值**」，
   並把「≤ cap_prepare」從「留空時的取值規則」改成「**對出廠值本身的不變式**」——即出廠值
   必須被調到滿足上界，而不是靠留空時偷偷換一個值。兩者的差別是可觀測的：後者會讓
   `.env` 顯式寫 `4` 與留空得到**不同**結果，而那正是 operator 最容易誤判的形態。

**R-4.1.5-2（訊息中的姿態字面必須與 `decide()` 實際 cap 一致）** 任何對外的降級告警，其
**姿態字面**（節流／不節流、放行／收緊、cap 數值）一律由該次 `decide()` 的回傳值算出來，
不得寫成常數字串；同一個決策不得有兩份敘述。

- **為什麼這是修憲層級而不是文案問題**：訊息是這條路上**唯一**的讀者介面（`decide()` 算
  出來的 cap 不會出現在畫面上，`note_degraded()` 檔頭已記載「這條路此前是零 stderr、零
  痕跡，與『額度很健康』外觀一模一樣」）。訊息說「照常放行」而致動器其實收到一個上限，
  兩個方向的誤判都會發生：operator 以為沒保護而過度手動收斂，或以為有保護而放心加派。
- 🔴 **判準必須是「同源」而不是「字面比對」**：斷言訊息裡的 cap 數字**取自**同一次
  `decide()` 的結果（例如把 `degraded_cap` 換成一個哨兵值，訊息必須跟著變），而不是斷言
  訊息裡出現某個特定字串——後者只鎖死一句文案，改用詞就假紅。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| F1 | `axes == ()`（量不到）⇒ `decide().cap ≤ cap_prepare` | 單元測試。**紅綠自證**：把 `degraded_cap` 調回等於 `cap_converge` 的值即必須轉紅（否則這條測試對本次修憲沒有鑑別力） |
| F2 | 同一輸入下 `band` 仍為 `BAND_UNMEASURED`、`draining()` 仍回 `"unknown"` | 控制組單元測試 ＋ 既有鎖 `test_the_three_state_answer_never_folds_unmeasurable_into_no` 必須繼續綠 |
| F3 | `cap ≥ 1`（禁止靜默鎖死） | 單元測試（掃 band × horizon 全笛卡兒積）。🔴 **判準的精確形態（v2.1.9 訂正）：`cap is None`（＝不設限）不受本條約束；只有「有限的 cap」才須 ≥ 1，且 `BAND_HALT` 的 0 是唯一例外。** 照原字面「非 halt 一律 ≥ 1」寫成測試會在 `BAND_FREE` 那一格**失敗**——當回合實查 `_cap_for(BAND_FREE, h, p)` 在 `near`／`mid`／`far` 三個 horizon 皆為 `None`，而 `None >= 1` 在 Python 直接 `TypeError`。可查形態：`assert cap is None or cap >= 1 or band == BAND_HALT` |
| F4 | 降級告警的 cap 數字隨 `decide()` 變動，且不得出現與實際 cap 相反的姿態字面 | 單元測試：注入哨兵 `degraded_cap` ⇒ 斷言訊息含該值；另斷言「不節流」「照常放行」這類**放行姿態字面**在 cap 有限時不出現（判準取姿態詞彙表，不取整句文案） |
| F5 | 【v2.1.9 新增】`TELEMETRY_UNMEASURED_CAP` ↔ `Policy.degraded_cap` 的對映是**機械登記**的，且出廠值滿足 `1 ≤ degraded_cap ≤ cap_prepare` | 後設鎖：在 `PrdDrainPercentMapsToTheBandsTest._PAIRS` 同形新增一列，分母直接讀本 PRD 檔 ⇒ 兩邊漂開必紅。**紅綠自證**：把實作面出廠值改成 `cap_converge`（實查 4）必須讓上界斷言轉紅。🔴 另需一格**反向**斷言：不得同時存在第二個治同一個數字的 env 鍵（判準＝`ENV_SPEC` 內 `attr == "degraded_cap"` 的項恰好一個） |

> 🔴 【v2.1.29 註記】R-4.1.5-1 在 §4.1.6 單一判決下維持有效、未被取代：量不到時的 `cap` 一律由它決定（`1 ≤ cap ≤ cap_prepare`，禁止 `cap = 0`），見 R-4.1.6-8【v2.1.29 勘誤】。

#### 4.1.6 單一權威額度判決（QuotaVerdict）【v2.1.28 新增】

> 立案與證據見修訂表 v2.1.28 列；設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`（模組落點依 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2，見該設計〈模組落點〉節）、驗收 `docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-QV-01～08）。

**R-4.1.6-1（唯一判決）** 停工、park、續跑、等重置、可派數這五類決定，只能由單一純函式從**同一筆**額度讀數（含帳號指紋、量測時刻）算出，輸出唯一動作 `CONTINUE｜NODISPATCH｜WAIT_RESET｜PARK｜HALT_WEEKLY`。原始讀數帶（§4.2.3 的 prepare／halt）與額度牆計畫（§4.2.3【v2.1.24】）在函式內合成；同一輸出不得出現兩個動作。

**R-4.1.6-2（判決行）** 判決以單行 `QUOTA_VERDICT=<動作> acct=<帳號指紋> win=<短窗 reset> wk=<週 reset> cap=<可派數> measured_at=<時刻> expires_at=<時刻> vid=<識別>` 呈現。`--pace`、watch、park、SessionStart 簡報、Stop 的停工推回、哨兵巡邏、PreToolUse 擋派，一律以此行為準。

> 🔴 【v2.1.29 勘誤】本條「一律以此行為準」的消費端列舉不完整（QA-S F-01）：另含派工閘（`context_budget_guard` PreToolUse 經 `quota_gate()`，唯一的派工致動器）、額度牆提示、Stop 收斂閘、交接包、換手決策、無人續燒、escalation、保溫叫醒目標、SelfImproving 巡邏與研究免掃；完整普查（每個站點標改接或劃界並附 WHY）與防止新增私有判讀的機械鎖見設計〈消費端普查與處置〉。判決行可於尾端附加欄位 `mdl=<模型家族>`（第 2 類週軸只看與該模型相關者）與 `deg=unmeasured`（量不到，見 R-4.1.6-8 勘誤）；消費端以鍵取值、不以位置取值。`cap` 的唯一來源＝派工閘同一條管線（含目標模型、清倉授權、可得性遲滯、平穩機制）。

> 🔴 【v2.1.29 勘誤（續；QA 複審 N-01、N-06）】上列消費端另含 park 等待期間的額度提前恢復（哨兵巡邏時判「可提前續跑」的分支）與換手計畫的 park 分支：前者只在判決為 `CONTINUE` 且非 `deg=unmeasured` 時才可提前續跑（「讀數比登記時低」只能再收緊、不能放寬）；後者在判決為 `WAIT_RESET` 時不得產出任何 park 建議。`cap` 只取派工閘管線的值，額度牆計畫不另提供 cap（計畫只經判決的動作列影響結果）。

**R-4.1.6-3（有效期）** `expires_at＝min(measured_at＋快取 TTL, 短窗 reset)`。消費端讀到過期判決必須重算，不得據以行動；任何呈現判決的輸出都要帶 `expires_at`。

> 🔴 【v2.1.29 勘誤】讀數不可用時沒有 `measured_at`：`expires_at＝now＋max(快取 TTL, 端點回應的 retry-after)`，以免判決在產出當下即過期、消費端緊迴圈重算（QA-S F-19）。

**R-4.1.6-4（等重置優先於 park）** 短窗達準備門檻、但距短窗 reset 不超過保溫間隔時，動作為 `WAIT_RESET`（以既有保溫載具等到 reset 加時鐘容差），不得為 `PARK`。

> 🔴 【v2.1.29 勘誤】「既有保溫載具」不足以單獨承擔（QA-S F-03：保溫只在額度牆計畫為 close／wall 時才以 reset 為叫醒目標，且受小上下文、量不到上下文、保溫次數上限限制）。`WAIT_RESET` 的叫醒載具定義為：互動窗口由保溫以判決為來源，單跳到短窗 reset 加時鐘容差，不受上述三項限制；無人窗口由哨兵在同一時刻接手；人關閉自動換手或保溫時，判決理由句明寫「不會在重置後自動叫醒」。短窗 reset 量不到時不判 `WAIT_RESET`／`PARK`，改判 `NODISPATCH`（QA-S F-07：park 對量不到 reset 一律拒絕，判 PARK 會與 Stop 推回互相打轉）。

> 🔴 【v2.1.29 勘誤（續；QA 複審 N-05）】上列只規定叫醒載具「掛上之後」不受小上下文、量不到上下文、保溫次數上限限制；**誰叫主控掛上**也一併規定：回合結束時判決為 `WAIT_RESET` 而沒有正在執行的保溫載具，既有的 Stop 保溫推回必須推回一次要求掛上，且同樣不因上述三項豁免（無人窗口、人關閉自動換手或保溫、已交棒三種情形照舊不推，改依上列的哨兵接手或理由句）。

> 🔴 【v2.1.63 註記】上兩條的「無人窗口由哨兵在同一時刻接手」「改依上列的哨兵接手」停用：主視窗不在時不起 claude，只留下停工紀錄、由人重開（R-4.5.17-1、-4、-8）。

**R-4.1.6-5（park 前置）** park 只在當下重算的判決為 `PARK` 或 `HALT_WEEKLY` 時登記。以自由文字推翻判決的參數不得存在；「下一棒放不放得下」以數值估計輸入判決函式，由程式判斷。

> 🔴 【v2.1.29 勘誤】①數值估計未給時由程式推導缺省值（每代理校準燒量 × 下一棒代理數），模型給的值只能高於缺省值（QA-S F-25）。②趕工戳記（`sessionctl rush`，ADR-XPLAT-004 §2.15）不屬本條「以自由文字推翻判決的參數」：它只能放寬 `cap`（拿掉配速床），不能改變判決動作；判決動作只看原始讀數與標記，配速床與趕工戳記只經派工閘管線影響 `cap`（QA-S F-08）。③月度支出上限（spend 軸）撞限判 `HALT_WEEKLY`、沒有 reset 可等；提高上限屬 R-4.5.12-3 的 `[COST]` 型人工動作。

**R-4.1.6-6（halt 不壓補量）** 本機 halt 標記有效期間，仍依 §15.5 紅線 1 四條件（唯讀 GET、單一站點、TTL 節流、失效降級）補量；標記只是判決的輸入，不是停止量測的理由。（WHY：usage 端點不是推論、不吃額度；不補量會讓 §4.1.4 的換帳號自我修正失效。）

**R-4.1.6-7（主控不得自拼判決）** 主控與子代理對額度、park、續跑、可派數的陳述，必須引用本回合內未過期的判決行；原始讀數工具僅供診斷，輸出首行標明「診斷用」。違反時由 Stop 宣稱守衛出聲（只出聲，不阻斷）。

**R-4.1.6-8（失效方向）** 讀不到判決（取數失敗、帳號量不到）時動作為 `NODISPATCH` 並出聲，不得退回任何消費端的私有判讀（§15.5 紅線 6）。

> 🔴 【v2.1.29 勘誤】本條「讀不到判決 ⇒ `NODISPATCH`」與 §4.1.5 R-4.1.5-1（量不到 ⇒ `cap ≤ cap_prepare`；「為什麼不是 `cap = 0`：0＝靜默鎖死，本實作已明文禁止」）衝突（QA-S F-02），以下列取代：讀數量不到（取數失敗、429、逾時、無憑證）時，若同帳號標記或逐字稿撞線地板仍命中，依其判 `HALT_WEEKLY`／`WAIT_RESET`／`PARK`；否則判 `CONTINUE`，判決行附 `deg=unmeasured`，`cap` 取 R-4.1.5-1 的降級上限（`1 ≤ cap ≤ cap_prepare`），並出聲。帳號指紋量不到而讀數可用時照讀數判，判決行 `acct=none`，標記依 R-4.1.7-5 處理。原文「不得退回任何消費端的私有判讀」不變；消費端若原本對量不到 fail-closed（SelfImproving 巡邏），以 `deg=unmeasured` 保留其 fail-closed。

#### 4.1.7 換帳號時作廢標記並立即補量【v2.1.28 新增】

> 立案與證據見修訂表 v2.1.28 列；驗收 REQ-AP-AC-01～04。〈非目標〉同 §4.1.4：本節只被動適配使用者已完成的合法換帳號，不偵測、不建議、不觸發換帳號以規避額度。

**R-4.1.7-1（標記綁帳號）** halt 標記、趕工戳記、額度事件閂鎖、保溫帳與配速床的持久狀態，寫入時一律帶帳號指紋（§4.1.4 的 `account_key`）；量不到時寫空值並出聲。

**R-4.1.7-2（零 API 觸發器）** 下列任一成立即視為「帳號可能已變」，在紅線 1 條件內補量一次：憑證檔大小或修改時刻改變；逐字稿出現 `/login` 指令記錄；任一次正常補量的帳號指紋與上次不同。（macOS 憑證在 Keychain、沒有檔案時刻，只靠後兩者，照實劃界；harness 對 `/login` 沒有專屬 hook 事件——官方文件現查，見修訂表 v2.1.28 列——故不以 hook 事件為觸發器。）

**R-4.1.7-3（權威判定）** 帳號是否改變只以伺服器回應標頭的帳號指紋判定；觸發器本身不構成判定。

**R-4.1.7-4（作廢）** 帳號指紋與標記記載不同 ⇒ 該標記作廢（改名保留為史料、不刪），落 `account_switch` 痕跡並出聲一次；park 標記沿用 §4.5.11【v2.1.26】「換帳號視為額度提前恢復」路徑。

**R-4.1.7-5（舊格式標記）** 不帶帳號的既有標記視為歸屬未定：補量後，若標記綁定軸的讀數低於其門檻即作廢，否則保留。

**R-4.1.7-6（呈現）** 判決行（R-4.1.6-2）與 `sessionctl status` 一律顯示帳號指紋；換帳號後第一個判決行附「已作廢 n 個舊帳號標記」。

**R-4.1.7-7（同帳號提前重置）【v2.1.52 新增】** 帳號指紋相同的停工標記，若標記寫入時刻（`at`）**之後**量到的伺服器讀數顯示標記綁定軸低於其 `band` 對應的門檻、且標記的 reset 仍在未來 ⇒ 該標記作廢（改名保留），落 `quota_early_reset` 痕跡（欄位同 `account_switch`），同一次重置只出聲一次，理由句寫「提前重置」而非換帳號。讀數不晚於標記、讀數時刻超前現在 5 秒以上（牆鐘往回校正過；同一容許值下未來時戳的快取也視同過期、重量一次）、讀數不可用、任一時刻解不出、帳號量不到 ⇒ 保留（不得因量不到就放行）。短窗與週軸同一判準。本條是 R-4.1.7-4 的增列，不改其帳號不符路徑。哨兵等原 reset 時刻期間（`arm_reset`）下一次叫醒最晚一個巡邏間隔，每次量一次額度端點（零 token），判決放行且 session 靜止滿一個巡邏間隔 ⇒ 提早交既有探測續跑；任一軸（含模型分軌軸）仍滿 100% 不算提前恢復（取捨：撞的是五小時窗、它已重置但別的模型滿時，寧可晚醒到原 reset 時刻，不空轉）；停工標記帶撞線當時讀數（`pct`）時，另要求讀數下降，判準同 park 提前恢復。同一個 reset 時刻至多提早續跑 2 次（端點說放行、實際仍撞線時不得每半小時起一次窗口），用完照舊等原時刻。park 排程待命與 harness 切斷通知兩路不走本條。

### 4.2 配速控制器（Pacing Controller）— 修正後的數學模型

#### 4.2.1 燃燒率估計（加入 EWMA 與統一下限）

> 🔴 【v2.1.21 註記】本節與其後 §4.2.2、§4.2.3 的致動器表已列入 §16.7 退役索引、不構成 v2.1 需求：§4.2.1 EWMA 燃燒率、§4.2.2 安全燃燒率／目標併發公式、§4.2.3 致動器表（併發／模型降級／任務類別／硬預算）；§4.2.4 與 §4.2.8 不在此列；條文本文留作史料，現況以 §16.7 各列依據為準。

```
Δ          = MONITOR_POLL_INTERVAL_SECONDS / 60           # 取樣間隔（分鐘）
v_sample   = max(0, U5h(t) − U5h(t−Δ)) / Δ                # 瞬時值 (%/min)
V_actual   = α · v_sample + (1 − α) · V_actual(t−Δ)        # α = BURN_RATE_EWMA_ALPHA (0.25)
V_eff      = max(V_FLOOR, V_actual)                        # V_FLOOR = 0.02 %/min（單一定義，不再有 0.01/0.02 分歧）
```
`BURNING_RATE_WINDOW_MINUTES=15` 由 EWMA 取代；若保留固定視窗，需明確定義為長度 `window/Δ` 的環形緩衝，且在重置時清空。EWMA 的等效時間常數約為 `Δ·(1/α) = 4 分鐘`（以 60 秒取樣、α=0.25），可藉 α 調整。

#### 4.2.2 安全燃燒率與目標併發

```
U_rem      = max(0, DRAIN_PERCENT − U5h_effective)         # U5h_effective 已含本機推估安全邊際
T_rem      = (reset_timestamp − now) / 60                   # 分鐘

# 重置臨界處理（v1 用 max(1, ...) 會製造假暴衝）
若 T_rem < T_MIN_MINUTES (2):
    → 不派新工，進入短暫 hold，等待重置事件
V_safe     = U_rem / max(T_MIN_MINUTES, T_rem)

C_raw      = floor(C_default × V_safe / V_eff)
C_target   = clamp(C_raw, C_min, C_cap(state))              # ← v1 缺少狀態上限，是驗收矛盾的根源
```

#### 4.2.3 閘門與致動器優先序（先否決、後配速）

決策順序固定，任一步命中即短路：

```
1. HALTED_MANUAL                         → C = 0
2. 遙測狀態不明（見 §4.1.2）              → C = 0 或 1（依 FAIL_SAFE_MODE）
3. U7d ≥ WEEKLY_HALT_PERCENT             → C = 0，狀態 = LONG_HIBERNATE
4. U5h ≥ HALT_PERCENT                    → C = 0，狀態 = FREEZING
5. U5h ≥ DRAIN_PERCENT                   → C = 0，狀態 = DRAINING
6. U7d ≥ WEEKLY_DRAIN_PERCENT            → C = min(C_target, 1)
7. U7d_model ≥ MODEL_DOWNGRADE_PERCENT   → 模型降級（見下），併發不變
8. 其他                                   → C = C_target
```

> 🔴 【v2.1.17 註記】C8｜上方第 3、6 步的獨立週額度門檻（`WEEKLY_HALT_PERCENT`／`WEEKLY_DRAIN_PERCENT`）在實作面不存在：實作以單一 band 組套全軸，週軸 halt 同為 95、以最早可 reset 軸武裝；全文見 §6 區塊 3／4 的註記與 §16.4。

🔴 **model-scoped 軸的 cap 聚合劃界（v2.1.4 落款補注；`DEF-200-157`）**：cap 聚合對 model-scoped 軸（第 7 步的 `U7d_model`，如 `seven_day_opus`）依 `active_model` 過濾——僅當該軸對應模型與當前活躍模型相符才進 cap 聚合（R98 `MODEL_SCOPED_KINDS`＋`_in_cap_gate`、R105 `active_model` 接線，皆已落地：`tools/lib/quota_policy.py`、`tools/lib/quota_gate.py`）⇒ 模型降級後，高階模型的週軸真的退出 cap，降級換得到放行空間。

**致動器不只有「併發數」**（v1 只有一個致動器，控制力不足）：

| 致動器 | 效果 | 觸發時機 |
| :---- | :---- | :---- |
| 併發 Agent 數 `C(t)` | 線性影響燃燒率 | 全程 |
| **模型層級降級** | 高階模型的額度消耗率遠高於中階模型，降級的節流效果通常大於減併發 | `THROTTLING` 或 `U7d_model` 超標 |
| **任務類別過濾** | 暫停「大規模重構」「全庫檢索」等高成本類別，只放行小型任務 | `THROTTLING` 起 |
| **Agent 硬性預算** | 單一 Step 的 turn 數／時間／估計 token 上限，防止單一 Agent 在 `DRAINING` 期間衝破 `HALT` | 全程，`DRAINING` 期間收緊 |

> `[需核對]` 模型降級的具體旗標，以及訂閱制方案是否已內建自動降級行為（若已內建，本模組應以「不牴觸」為原則，僅在更早的水位主動降級）。【v2.1.4 指針：前半「具體旗標」已於附錄 B-11 核實（`--model`／`Agent` 工具 `model` 欄／`CLAUDE_CODE_SUBAGENT_MODEL`），模型分軌額度見 B-02；後半「訂閱制方案是否已內建自動降級行為」仍未核實，保留待核對】

> 🔴 **【v2.1.16 落款｜improving_113 W1】** 致動器表「模型層級降級」格的**設定面**已落地：角色→模型映射由 §6 區塊 4c 三鍵決定
> （喚醒續跑 argv `--model`、喚醒窗口子代理預設 `CLAUDE_CODE_SUBAGENT_MODEL`、降級建議行兩階＝子代理角色／降級角色、付費探針模型；
> 實作＝`tools/lib/model_roles.py` 純函式＋`tools/lib/resume_route.py` 接線，守衛面只留接線行、hook 零改動）。**自動觸發面**（依 `U7d_model`／THROTTLING
> 把建議變成實際改模型）仍未做：建議行照舊「只建議不自動改模型」。上面 `[需核對]` 的後半「訂閱制方案是否已內建自動降級行為」本版仍未核實。
> 誠實劃界：①守衛（PreToolUse）對未帶 `model` 的 Agent 仍以視窗模型判額度軸（hook 零改動），注入後 general-purpose 子代理實際跑子代理預設模型，
> 典型配置下偏保守（多擋不少擋）、反向配置會少擋，登記證據檔理論洞；②improving_113 期間僅 macOS 開發機實測，Windows 側未驗證；
> ③降級建議行兩階語意由使用者設定自負。

> 🔴 【v2.1.24 新增｜§16.5 (i) 掌舵者 2026-11-20】**額度牆預留閘**（與上方 v2.1.21 已退役的致動器表無關；只讀短窗軸**原始**讀數，不吃攤提、配速床與趕工戳記；週軸不適用，週額度照舊用到 100%）：以 R＝100−短窗讀數、D＝到短窗 reset 的分鐘數、k(D)＝撐到 reset 需付費保溫的次數（每段閒置 ≤ 50 分）計預留 V＝(k＋收尾回合)×每次保溫額度＋偵測延遲×燒速，擋派線 L＝V＋一支代理估計（未校準值於輸出逐鍵標示）。R ≤ L ⇒ 擋新派工（Agent／Task／Workflow；額度照樣可用到接近滿）；R ≤ V ⇒ 收尾：停在飛子代理（成品留工作樹）→ 封存交接包 → park（備援）→ 掛保溫（主載具，§4.5.11）；保溫付得起 k 次就跨 reset（reset 後第一次叫醒即在熱快取上續工），付不起就只在 reset 後醒一次，不得不掛。觸發點＝PreToolUse 擋派、Stop 推回（有在飛子代理時也評估）、watch 額度事件的機械計畫。讀數有年齡：年齡超過偵測延遲的上界即先以零 token 的方式補量，補不到就以「年齡×燒速」保守外推（只往收緊方向）並在輸出標示陳舊；屬已過 reset 的舊視窗的讀數視同量不到；早於前次判定時刻的讀數不得用來判「視窗已翻新」（2026-11-21 真機：讀數停在 86% 而實際已 95%）。每次保溫額度以本 session 實測的讀數差與未校準值取大（只抬不降），校準前置不變。全文見設計 `docs/02_architecture/QuotaWall_CacheContinuity_Design.md` §3～§6。

> 🔴 【v2.1.28 註記】預留閘與準備門檻的帶別，自 v2.1.28 起不再各自觸發動作，一律經 §4.1.6 單一判決合成；距 reset 不超過保溫間隔時以 WAIT_RESET 取代 park（R-4.1.6-4）。

> 🔴 【v2.1.61 註記】擋派線算在飛燒量時，背景 `claude` 行程只算已存活滿 2 分鐘的（子代理照舊全算；讀不到建立時刻、或時刻比現在還新的照算）：幾秒就結束的短行程不會連續燒 30 分鐘，算進去會讓同一則訊息的兩支派工得到相反答案（2026-12-26 08:09:53）。

#### 4.2.4 平穩性機制（v1 完全缺漏，是實務上最會出事的部分）

🔴 **v2.1.8 修憲**：運算元從 `C_current`／`C_target` 改為本實作的 cap 語意，且遲滯與
最小停留時間**改掛「量測可得性」軸**（不是掛在 watermark 上）。以下先記原條文與判決
依據，再給新條文全文。

**原條文（v2.0~v2.1.7，逐字保留供對照）**：

```
# (a) 遲滯帶：避免在門檻附近抖動
進入 THROTTLING: U5h ≥ WARN
離開 THROTTLING: U5h ≤ WARN − WATERMARK_HYSTERESIS_PP (3)
# (b) 死區：微小變化不動作            若 |C_target − C_current| < 1 → 不變更
# (c) 變化率限制（slew rate）         C_next = clamp(C_target, C_current − 1, C_current + 1)
#     例外：升級到 DRAINING/FREEZING 時允許直接歸零（安全方向不限速）
# (d) 最小停留時間                    若 (now − last_change) < MIN_DWELL_SECONDS (300) → 不變更（僅「增加」方向）
# (e) 控制週期 vs 死時間              CONTROL_INTERVAL_SECONDS ≥ 2× 單一 Step 的中位執行時間
```

**判決依據（兩項，皆為本包當回合實測；探針為唯讀）**：

| # | 量測 | 母體與方法 | 結果 |
| :-- | :---- | :---- | :---- |
| 1 | watermark 遲滯要防的病，這台機器**得不到** | `~/.autosdd/traces/quota_burn.jsonl` 全量重放（span `2026-08-12T22:45:43+08:00` .. `2026-08-22T07:01:10+08:00`，**119 筆 / 8 軸 / 819 個逐軸讀數**）；逐軸把 pct 換成 `quota_policy.pct_band()` 的帶別，數「一次下降之後緊接著一次上升」的次數，並把跌幅 ≥ 20pp（§4.1.3 `RESET_DROP_THRESHOLD`）的下降剔為視窗翻頁 | `band_changes=77 up=44 down=33 down_of_which_window_resets=33` ⇒ **`SMALL_WOBBLE_REVERSALS=0`**。**33 次下降穿越全部是視窗翻頁**，視窗內 usage 單增 ⇒ 結構上不可能來回穿越門檻 |
| 2 | 真正在抖的是**量測可得性** | 同期兩串痕跡按時間合併：measured 事件源＝burn ledger（只有量到才落款）／unmeasured 事件源＝`autosdd_quota_degraded.jsonl`（`note_degraded()` 每 180s 閂鎖一次 ⇒ 每筆代表一個相異降級視窗）。窗＝degraded 痕跡存在的那段（`2026-08-21T18:56:59+08:00` .. `2026-08-22T07:01:10+08:00`） | `measured_events=23 unmeasured_events=14` ⇒ **`AVAILABILITY_FLIPS=19`**（約 12 小時）。序列逐字：`UMMMUMMMMUMUMMUMMUUUMMMMUMMMUUMUUMUMM` |

⇒ **遲滯必須掛在真的會抖的那一軸**。掛在 watermark 上不是「多一層保險」，是把一個機制
建在它自己的盲區上（十天 819 個讀數換來 0 次動作），同時讓真正每小時翻好幾次的那一軸
完全裸奔。

**運算元對照（本實作沒有持久的併發設定點，這是整段要改寫的根因）**：

| 原條文運算元 | 本實作的等價物 | 差異在哪 |
| :---- | :---- | :---- |
| `C_current`（持久的併發設定點） | **不存在**。致動器是「每次工具呼叫的准入控制」：`quota_policy.decide()` 每次重算 `cap`（硬上限，`None`＝不設限）＋ 300 秒滾動派發帳 `live_dispatches()`（`tools/lib/quota_gate.py::FANOUT_WINDOW_SECONDS`） | 沒有 setpoint 可以「比較上一次」⇒ (b)(c)(d) 三條原文字面無物可依 |
| `C_target` | `decide().cap`（硬上限）／`decide().recommended_fanout`（諮詢值） | `cap` 是**無狀態純函式**：由 `(band, horizon)` 導出（`_cap_for()`），不帶記憶 |
| `WATERMARK_HYSTERESIS_PP` | **廢除**（見上表判決依據 1）。遲滯改掛可得性軸（新常數見 (a)） | 遲滯的宿主換軸，不是換值 |
| 「控制週期」 | 派發帳滾動視窗 `FANOUT_WINDOW_SECONDS`（現值現查該檔） | 「量測週期」對應 `QUOTA_CACHE_TTL_SECONDS`（額度快取 TTL） |

**新條文（v2.1.8 起生效）**：

```
# (a) 遲滯帶 —— 掛在「量測可得性」軸，不是 watermark
availability ∈ {measured, unmeasured}                    # 唯一有遲滯的軸
進入 unmeasured：本次 read_quota() 不 usable（含 bad-cache / stale-cache 兩形態）
                 ⇒ 立即生效，收緊方向不受遲滯與 dwell 約束（同原文 (c) 的例外條款）
離開 unmeasured：連續 AVAILABILITY_EXIT_STREAK 次（≥2）read_quota() 皆 usable
                 且 (now − availability_entered_at) ≥ AVAILABILITY_MIN_DWELL_SECONDS

# (b) 死區 —— 由 band 量化本身提供，不是另一個門檻
cap 一律由 band 導出（_cap_for(band, horizon, p)），**不得**由 pct 連續函數直接算。
理由：帶別是階梯函數，帶內任何 pct 噪音都不產生任何動作 ⇒ 死區是結構性的、不需要
      第二個參數；改成連續函數則死區當場消失，而失效外觀與「調得比較靈敏」相同。
諮詢值 recommended_fanout 另有顯示層死區：|new − last| < 1 ⇒ 不改寫顯示。

# (c) 變化率限制 —— 安全方向不限速，放寬方向走階梯
收緊方向（cap 變小、或 measured→unmeasured）：不限速，允許直接到位。
放寬方向：受 (a) 的 streak ＋ (d) 的 dwell 管；且 cap 對 band 必須單調
          （水位愈高 cap 不得愈鬆），由既有 quota_policy 的單調性自檢守住
          （違反時逐字印 `[非單調] ... ⇒ 水位愈高反而愈鬆`）。
🔴 unmeasured → measured 是「沒有中間級」的躍遷（有限的 degraded cap ↔ 可能直接到不設限）
   ⇒ 它是 (c) 要限速的那一格，而限速手段即 (a)(d)，不另立第三個機制。
   【v2.1.9 訂正】原文寫「**唯一**沒有中間級」，該字已刪：實查 `_cap_for()` 的階梯，
   measured 軸**內部**同型的躍遷至少還有一個——`notice → free` 是「有限 cap → None
   （不設限）」，且 `BAND_FREE` 在 near／mid／far 三個 horizon 皆為 `None`
   （`notice` 於 mid 為 8）⇒ 一樣沒有中間級。原文用「唯一」去論證「(c) 不需要第三個
   機制」，論據因此不完整；結論仍成立，但改由**另一個**理由承重：那一格已經有既有守衛
   （§11.2「重置後不暴衝」逐字要求翻頁後第一拍 `cap ≤ cap_notice`，即 `None` 不得在翻頁
   後第一拍出現）⇒ 不是沒人管，是**已經由別條管**，不必在本節再立第三個機制。

# (d) 最小停留時間 —— 只約束放寬方向，狀態必須落磁碟
遲滯要記住的只有兩格：(availability, availability_entered_at)
不變式：QUOTA_CACHE_TTL_SECONDS ≤ AVAILABILITY_MIN_DWELL_SECONDS ≤ SENTINEL_INTERVAL_SECONDS
  下界：dwell 短於量測週期＝結構上無效（翻動的成因就是快取 TTL 邊界）
  上界：dwell 長於「reset 之後最壞多久才會有人動作」＝一次瞬時降級把整段時間鎖在
        degraded cap 上，而那段時間本機自己都已經反應過一輪了
  兩個界都是**導出的**、且各有既有的家 ⇒ 現值一律現查實作，本 PRD 不複寫數字

# (e) 控制週期 vs 死時間 —— 保留，且列為本段的優先實作項
FANOUT_WINDOW_SECONDS ≥ 2× 單一 Step 的中位牆鐘執行時間（量測值，現查）
FANOUT_WINDOW_SECONDS ≥ QUOTA_CACHE_TTL_SECONDS      # 控制不得比量測快（＝原文的積分飽和）
```

> 🔴 【v2.1.17 註記】C1｜上方 (c) 以 §11.2「重置後不暴衝」為「已經有既有守衛」的論據，在現行實作下不成立為機械保證（`BAND_FREE` 直通，見 §11.2 同項註記與 DEF-200-242）；(c) 不另立第三機制的結論不變，承重改指向 DEF-200-242 的暴露 0 實測（翻頁後首列 `live` 全 ≤1）。

**🔴 遲滯狀態記在哪（本段唯一需要新增持久化的東西，先劃清「不算新開一層」的界線）**

- **家**：`tools/lib/endurance_env.py::trace_dir()`（出廠 `~/.autosdd/traces`，逃生口
  `AUTOSDD_TRACE_DIR`）底下**一支專屬檔**，經一支與 `tools/lib/quota_gate.py::
  burn_ledger_path()` 同形的 `*_path()` 存取器取得。
- **為什麼不用系統暫存**：這一格的**全部職責就是記住**。`tempfile.gettempdir()` 的痕跡
  重開機即消失（本 repo 明文紀律：「查不到」≠「沒發生」）⇒ 遲滯狀態蒸發＝dwell 計時器
  歸零＝回到翻動，而失效外觀與「遲滯正常運作」完全相同。
- 🔴 **`trace_dir()` 自己就會靜默退回系統暫存 ⇒ 選它當家並不足以滿足上一條**（v2.1.9
  補；此前本節花整段論證「絕不能用系統暫存」，卻挑了一個會自己退回系統暫存的存取器）。
  函式體逐字有**兩處**這種退回：

```
    try:
        want.mkdir(parents=True, exist_ok=True)
    except OSError:
        return Path(tempfile.gettempdir())              # ← 退回 ①（OSError 分支）
    return want if os.access(want, os.W_OK) else Path(tempfile.gettempdir())
                                                        # ← 退回 ②（不可寫的三元運算）
```

  該函式檔頭並已逐字自陳這是**刻意**的設計：「拿不到就退回 `$TMPDIR`（**退化，不是失敗**：
  痕跡留不下來絕不可反過來變成續航本身的故障源）」，且「兩層都檢查是刻意的：`mkdir` 成功
  不等於寫得進去……而那種失敗的表徵正好是**痕跡檔不會長大**——與『沒觸發』完全同形」。
  ⇒ 對**痕跡**而言退化是對的（少一筆稽核紀錄，不影響決策）；對**遲滯狀態**而言退化是
  **決策層的失效**（dwell 是判決的唯一真相源，狀態沒了就等於遲滯沒了）。同一個存取器，
  兩種消費者，容忍度不同。

  🔴 **規範性要求（不改 `trace_dir()` 的既有語意，改的是本節這個消費者的姿態）**：
  1. 取得目錄後必須**判定它是不是那個持久目錄**（＝與 `AUTOSDD_TRACE_DIR`／
     `~/.autosdd/traces` 的解析結果相等）。相等⇒正常路徑。
  2. **不相等（即已退回系統暫存）時，三件事同時做**：(i) 走 §4.5.7 R-4.5.7-3 的通道
     **loud 一次**（不是只寫進痕跡——痕跡正是此刻壞掉的那個東西）；(ii) 自檢輸出必須逐字
     標明**「遲滯已降級」**並附退回後的實際路徑；(iii) 該次決策的 cap 一律走**收緊側**
     （視同 `unmeasured`），因為此刻 dwell 這半邊的判決能力確實已經沒有了。
  3. **不得**把退回當成正常路徑靜默吃掉。判準的可查形態：降級時自檢輸出含「遲滯已降級」
     字樣；未降級時**不得**含（兩向都要驗，否則常印那句話等於沒印）。
- **為什麼不併進 `quota_burn.jsonl`**：(1) 一份檔一個寫者（§4.5.6 R-4.5.6-3 的單檔雙寫者
  禁令，立案＝哨兵死於被覆寫的任務書）；(2) burn ledger **只在量到時落款**，結構上記不下
  `unmeasured` 那一半——併進去就是把這個機制建在它自己的盲區上（與上表判決依據 1 同型的
  錯誤）。
- **為什麼這不算「新開一層」**：新增的是**既有持久痕跡層的一個成員**，逃生口與沙箱隔離
  兩件事都沿用既有機制。⇒ **規範性要求**：該存取器必須登記進既有的沙箱隔離表
  （`tools/tests/test_context_budget_guard.py::_TRACE_ISOLATION`，現有四格
  `quota_trace_path`／`degraded_stamp_path`／`refresh_stamp_path`／`burn_ledger_path`）。
  漏登記的後果該表已逐字記載：跑一次測試就往生產面寫假紀錄並吃掉真的閂鎖。
- **寫入必須原子**：多個 hook 行程並行是已觀測輸入形態（`note_degraded()` 檔頭記載 42 個
  平行 hook 同時降級、`claim_refresh_slot()` 記載 16 個壁鐘 barrier 對齊行程實測
  `CLAIM=16 SKIP=0` 的 check-then-act 事故）⇒ **不得**自己寫 check-then-act。

  🔴 **原語必須寫死，而 v2.1.8 指的那兩支都承載不了這個狀態**（v2.1.9 訂正；原條文寫
  「一律走既有的 `quota_ledger.claim_once()`／`append_record()` 原語」，而遲滯狀態是
  **dwell 判決的唯一真相源**，不是一筆事後痕跡）：

  | 原語 | 它實際是什麼 | 為什麼承載不了 |
  | :---- | :---- | :---- |
  | `quota_ledger.append_record()` | `O_APPEND` ＋單次 `os.write` 的**追加**器 | 該模組 docstring〈誠實劃界〉逐字：「它在同一瞬間 N 個行程同時寫時**仍可能掉行**。這是刻意的取捨而不是漏看……痕跡是事後可稽核的那一半，**不是唯一那一半**。」掉一行痕跡＝少一筆稽核；掉一次狀態更新＝dwell 計時器停在舊值 ⇒ 該放寬的不放寬、或該擋的不擋。**追加**語意本身也不對：這一格要的是「**替換**一份 2 欄狀態」，append 會留下 N 個版本而讀者得自己決定哪一個是現在 |
  | `quota_ledger.claim_once()` | **TTL 閂鎖**（`O_CREAT\|O_EXCL` 的一次性佔位），回 `bool` | 它回答的是「這一屆是不是我的」，**不是狀態存取器**：既寫不進 `(availability, availability_entered_at)` 這兩個值，也讀不出來。它在本節仍有正當用途——把 loud（上一條第 2 點的 (i)）節流成「每 TTL 一次」——但那是**另一件事** |

  ⇒ **規範性形態（擇一寫死，本 PRD 選第一種）**：**tmp → `flush()` → `os.fsync(fd)` →
  `close()` → `os.replace(tmp, final)` 的原子換名**，每次寫入整份取代那 2 欄狀態。

  - **為什麼選它**：§4.5.1 步驟 4 已逐字是這個紀律（`原子寫入 state.json（tmp → fsync →
    rename）`），R-4.5.9-3 步驟 1 也剛剛沿用同一套 ⇒ 同一份規格裡只有一種「原子寫一份小
    狀態」的手法，讀者不必猜。`os.replace` 在 POSIX 與 Windows 上皆為原子換名。
  - **兩個必須一起寫下來的平台事實**（鐵律三）：(i) `os.replace` 在 Windows 覆寫「被別人
    開著」的目的檔會 **WinError 5**（鐵律三該列機械物＝`TestDirEntryPrimitivesAreAccountedFor`）
    ⇒ 讀取端必須「開檔、讀完、立刻關」，不得長期持有 handle；(ii) tmp 檔必須與 final
    **同一個目錄**（跨檔案系統的 `os.replace` 不是原子的，且會拋 `OSError`）。
  - **讀取端的失效姿態**：讀不到／解不出（首次啟動、或檔被外力刪除）⇒ 視同「剛進入
    unmeasured」而**不是**「dwell 已滿」。兩者的差別就是 fail-safe 的方向：前者收緊、
    後者放行。
  - **替代形態（若實作者選它，必須在 PR 描述裡具名並說明為何）**：在 `quota_ledger` 增設
    一支 read-modify-write 存取器（例如 `swap_state(path, fn)`）並把上述原子換名收在裡面。
    這是同一件事的不同放置處，**不是**放寬——`append_record()` 這條路無論放在哪裡都不合格。

**驗收判準（全部可機械查證；§11.2 兩支性質測試的新語意見該節）**：

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| H1 | 遲滯掛在可得性軸：以本節實測序列 `UMMMUMMMMUMUMMUMMUUUMMMMUMMMUUMUUMUMM`（**37 個符號、19 次翻動**，兩者皆機械現查）**＋每個符號一個時間戳**為輸入，開啟遲滯的 cap 變動次數 **嚴格小於** 關閉遲滯者 | 單元測試（對照組即紅綠自證）。母體刻意用實測形態而非合成隨機走：合成序列證明不了「這台機器真的會這樣抖」。🔴 **時間戳是判準的一部分，不是佈景**（v2.1.9 補）：dwell 以**秒**計，而 37 個字元的 U/M 序列**不含任何時間資訊** ⇒ 光靠它決定不了 (d) 那一半，同一個序列在「翻動間隔 1 秒」與「間隔 1 小時」下的正確答案相反（前者 dwell 全程未滿、後者全滿）。補法見下方〈H1 的時間軸怎麼補〉，通過門檻唯一 |
| H2 | 收緊方向不限速（measured→unmeasured 立即生效，不等 streak／dwell） | 單元測試。控制組：把收緊也套上 dwell ⇒ 必須紅（那會讓量不到的期間繼續放行，方向與 §0 第 6 條 fail-safe 相反） |
| H3 | 放寬方向必過 streak ＋ dwell：任何一次 unmeasured→measured 的 cap 放寬，其 `now − entered_at ≥ AVAILABILITY_MIN_DWELL_SECONDS` | 單元測試（注入時間，不睡） |
| H4a | 遲滯狀態存活於行程之外：兩次獨立行程呼叫之間 dwell 計時器不得歸零 | 整合測試（兩次 subprocess，共用沙箱 `AUTOSDD_TRACE_DIR`）。**這一條是本段最容易被實作成假綠的一格**——把狀態放在模組級變數，單元測試會全綠而生產零效果 |
| H4b | 🔴 **持久目錄拿不到時必須出聲**：**不**設 `AUTOSDD_TRACE_DIR`、而是讓解析出來的持久目錄變成**不可寫**（`chmod` 掉寫位元，或指向一個 `mkdir` 會 `OSError` 的路徑），斷言 (i) loud 恰好發生一次、(ii) 自檢輸出含「遲滯已降級」＋退回後的實際路徑、(iii) 該次 cap 走收緊側 | 整合測試。**🔴 為什麼必須與 H4a 分成兩格**：H4a 走的是 `AUTOSDD_TRACE_DIR` 沙箱＝**永遠是可寫的持久目錄**，於是它結構上永遠踩不到 `trace_dir()` 的兩處退回 ⇒ 退回真的發生時 H4a 仍是綠的。**控制組**：目錄可寫時**不得**出現「遲滯已降級」字樣（只有單向斷言的話，一個「每次都印」的實作會通過）。🔴 兩處退回**各要一格**：`mkdir` 失敗（OSError 分支）與 `os.access` 為假（三元運算分支）是不同的程式路徑，只驗一個等於只守一半 |
| H5 | cap 一律由 band 導出（(b) 的死區） | 靜態判準：`_cap_for()` 的入參不得含連續的 pct；＋既有單調性自檢必須繼續綠 |
| H6 | 不變式 `QUOTA_CACHE_TTL_SECONDS ≤ AVAILABILITY_MIN_DWELL_SECONDS ≤ SENTINEL_INTERVAL_SECONDS` 在啟動自檢被驗（§6.1 第 4 條） | 單元測試（三個值任一越界即拒絕啟動） |
| H7 | (e)：`FANOUT_WINDOW_SECONDS ≥ QUOTA_CACHE_TTL_SECONDS` 且 ≥ 2× Step 中位牆鐘時間 | 單元測試（前半為常數比較）＋ §9 需新增 Step 牆鐘時間 histogram 才能驗後半（見 §9 該列） |

**🔴 H1 的時間軸怎麼補（v2.1.9；實作者不得自行選一種，本段寫死使通過門檻唯一）**

原始序列是從兩串痕跡按時間合併算出來的，**時間戳在來源裡就有**，是摘要成字串時掉的：
`measured` 事件源＝burn ledger（`quota_burn.jsonl`，每筆帶落款時刻）／`unmeasured` 事件源＝
`autosdd_quota_degraded.jsonl`（`note_degraded()` 每 180s 閂鎖一次 ⇒ 每筆代表一個相異降級
視窗）。⇒ 補的方式是**取回**，不是編造：

1. **母體形態**：`(symbol, offset_seconds)` 的序列，`offset_seconds` 為相對序列首筆的秒數
   （整數，單調不減）。序列長度必須仍是 **37**，翻動數必須仍是 **19**（兩個數字是本節立案
   母體的指紋，變了就不是同一個母體）。
2. **時間戳從哪來**：由實作者以唯讀探針對上述兩串痕跡重跑一次合併，把每個符號的落款時刻
   一併取出，落成一份 **git-tracked 的 fixture 檔**（理由同 §6.2 R-6.2-2 第 2 點：本機痕跡
   檔不隨 clone 走，跑在另一台機器上會變成空母體而測試靜默轉綠）。
3. **fixture 必須自帶不變式**：載入時斷言 `len == 37` 且 `flips == 19` 且 offsets 單調不減；
   任一不成立即 fail-loud。🔴 這一格是防止「fixture 被後續某輪順手改小」——那種改動不會讓
   任何測試轉紅，除了這一格。
4. **窗長也要對得上**：整段 offsets 的跨距應落在立案窗（`2026-08-21T18:56:59+08:00` ..
   `2026-08-22T07:01:10+08:00`，約 12 小時）的量級。斷言取寬鬆上下界（例如 6~24 小時）而
   不是等值——痕跡可能被輪替，而過緊的斷言會變成假紅。
5. 🔴 **痕跡不可得時的姿態＝skip 並出聲，不得靜默降級成無時間戳版本**：後者會讓 H1 退回
   「只驗 (a) 不驗 (d)」而外觀全綠，正是本列在修的失效。


#### 4.2.5 突刺（BURSTING）判準 — v1 未定義且有觀念錯誤

> 🔴 【v2.1.21 註記】本節與其後 §4.2.6 已列入 §16.7 退役索引、不構成 v2.1 需求：§4.2.5 BURSTING 六條件、§4.2.6 參考實作（dataclass 控制器）；條文本文留作史料，現況以 §16.7 各列依據為準。

v1 的「額度即將過期，全力拉滿」隱含「未用完的 5 小時額度會浪費」的假設。但**週上限是更長期的約束**：在 5 小時視窗末端暴衝，等於提前燒掉週額度，可能換來數天停權。因此突刺必須被週額度否決：

```
BURSTING 需全部成立：
  T_rem ≤ BURST_WINDOW_MINUTES (30)
  U5h   ≤ BURST_MAX_U5H_PERCENT (60)
  U7d   ≤ BURST_WEEKLY_GUARD_PERCENT (60)      ← v1 缺此條，是最危險的缺漏
  U7d 的線性預算進度 ≥ 當前 U7d（即本週尚未超支）
  待派工佇列非空且任務為可中斷型（不可中斷的長任務不得在視窗末端啟動）
  ENABLE_BURSTING = true
```
另需檢查：若 `T_rem ≤ 預估 Step 執行時間`，則新 Step 極可能跨越重置點被截斷 —— 應延後派工至重置後，而非搶跑。

#### 4.2.6 參考實作（修正版）

```python
"""AutoClaude 配速控制器 — 參考實作（v2）

與 v1 的差異：
  1. 加入狀態併發上限 C_cap(state)（修正驗收矛盾）
  2. 加入週額度閘門
  3. EWMA 平滑 + 單一 V_FLOOR 常數
  4. 視窗重置偵測（不再把負差值壓成 0）
  5. 變化率限制、死區、最小停留時間
  6. 遙測新鮮度 fail-safe
  7. 使用 monotonic 計時，wall clock 僅用於絕對重置時間
"""
from __future__ import annotations
import math
import time
from dataclasses import dataclass, field
from enum import Enum


class State(str, Enum):
    INIT = "INIT"
    CRUISING = "CRUISING"
    BURSTING = "BURSTING"
    THROTTLING = "THROTTLING"
    DRAINING = "DRAINING"
    FREEZING = "FREEZING"
    WAITING_RESET = "WAITING_RESET"
    LONG_HIBERNATE = "LONG_HIBERNATE"
    RESUMING = "RESUMING"
    HALTED_MANUAL = "HALTED_MANUAL"


V_FLOOR = 0.02          # %/min，冷啟動與除零防護的唯一定義
T_MIN_MINUTES = 2.0     # 重置臨界保護


@dataclass
class Telemetry:
    u5h: float                    # 帳號 5h 使用率 %
    u7d: float                    # 帳號週使用率 %
    u7d_model: float              # 高階模型週使用率 %
    reset_timestamp: float        # 5h 視窗重置（wall clock, epoch 秒）
    weekly_reset_timestamp: float | None
    fetched_at_monotonic: float
    source_tier: str              # "T1".."T5"
    is_local_estimate: bool       # 僅本機推估 → 需套用安全邊際


@dataclass
class Config:
    warn_percent: float = 70.0
    drain_percent: float = 85.0
    halt_percent: float = 95.0
    weekly_warn_percent: float = 70.0
    weekly_drain_percent: float = 80.0
    weekly_halt_percent: float = 90.0
    model_downgrade_percent: float = 50.0
    c_min: int = 1
    c_default: int = 2
    c_max: int = 5
    c_throttle: int = 1
    ewma_alpha: float = 0.25
    hysteresis_pp: float = 3.0
    min_dwell_seconds: float = 300.0
    poll_interval_seconds: float = 60.0
    telemetry_timeout_seconds: float = 600.0
    local_estimate_margin_pp: float = 15.0
    enable_bursting: bool = True
    burst_window_minutes: float = 30.0
    burst_max_u5h: float = 60.0
    burst_weekly_guard: float = 60.0
    fail_safe_concurrency: int = 0   # 0 = 立即排空；1 = 保留一個 Agent


@dataclass
class ControllerState:
    state: State = State.INIT
    concurrency: int = 0
    v_actual: float | None = None
    last_u5h: float | None = None
    last_change_monotonic: float = field(default_factory=time.monotonic)
    latched_drain: bool = False      # DRAINING 以上為單向鎖存


C_CAP = {
    State.INIT: 0,
    State.CRUISING: None,            # None → 用 c_max
    State.BURSTING: None,
    State.THROTTLING: "throttle",
    State.DRAINING: 0,
    State.FREEZING: 0,
    State.WAITING_RESET: 0,
    State.LONG_HIBERNATE: 0,
    State.RESUMING: 1,
    State.HALTED_MANUAL: 0,
}


def _cap_for(state: State, cfg: Config) -> int:
    cap = C_CAP[state]
    if cap is None:
        return cfg.c_max
    if cap == "throttle":
        return cfg.c_throttle
    return int(cap)


def update_burn_rate(cs: ControllerState, u5h: float, cfg: Config,
                     reset_detected: bool, v_safe_hint: float) -> float:
    """回傳平滑後的有效燃燒率 (%/min)。"""
    if reset_detected or cs.last_u5h is None:
        # 中性初值：使 v_safe / v_eff == 1，輸出 c_default，避免重置後暴衝
        cs.v_actual = max(V_FLOOR, v_safe_hint)
        cs.last_u5h = u5h
        return cs.v_actual

    delta_min = cfg.poll_interval_seconds / 60.0
    v_sample = max(0.0, u5h - cs.last_u5h) / max(delta_min, 1e-9)
    prev = cs.v_actual if cs.v_actual is not None else v_sample
    cs.v_actual = cfg.ewma_alpha * v_sample + (1 - cfg.ewma_alpha) * prev
    cs.last_u5h = u5h
    return max(V_FLOOR, cs.v_actual)


def decide(tel: Telemetry | None, cs: ControllerState, cfg: Config,
           now_monotonic: float, now_wall: float,
           queue_has_work: bool, manual_pause: bool,
           reset_detected: bool = False) -> tuple[State, int, str]:
    """回傳 (下一狀態, 允許併發數, 決策理由)。純函式，便於單元測試。"""

    # ── 閘門 1：人工覆寫優先於一切 ──
    if manual_pause:
        return State.HALTED_MANUAL, 0, "manual_pause"

    # ── 閘門 2：遙測新鮮度（fail-safe，絕不 fail-open）──
    if tel is None:
        return State.DRAINING, cfg.fail_safe_concurrency, "telemetry_unavailable"
    age = now_monotonic - tel.fetched_at_monotonic
    if age > cfg.telemetry_timeout_seconds * 2:
        return State.FREEZING, 0, f"telemetry_stale_critical:{age:.0f}s"
    if age > cfg.telemetry_timeout_seconds:
        return State.DRAINING, 0, f"telemetry_stale:{age:.0f}s"

    # 本機推估 → 悲觀化讀數
    margin = cfg.local_estimate_margin_pp if tel.is_local_estimate else 0.0
    u5h = min(100.0, tel.u5h + margin)
    u7d = min(100.0, tel.u7d + margin)

    stale_soft = age > cfg.poll_interval_seconds * 3

    # ── 閘門 3：週上限（最長 7 天，無法靠短休眠解決）──
    if u7d >= cfg.weekly_halt_percent:
        cs.latched_drain = True
        return State.LONG_HIBERNATE, 0, f"weekly_halt:{u7d:.1f}%"

    # ── 閘門 4/5：5 小時視窗硬水位 ──
    if u5h >= cfg.halt_percent:
        cs.latched_drain = True
        return State.FREEZING, 0, f"u5h_halt:{u5h:.1f}%"
    if u5h >= cfg.drain_percent or cs.latched_drain:
        cs.latched_drain = True
        return State.DRAINING, 0, f"u5h_drain:{u5h:.1f}%"

    # ── 配速計算 ──
    t_rem_min = (tel.reset_timestamp - now_wall) / 60.0
    if t_rem_min < T_MIN_MINUTES:
        return cs.state, 0, "reset_imminent_hold"

    u_rem = max(0.0, cfg.drain_percent - u5h)
    v_safe = u_rem / max(T_MIN_MINUTES, t_rem_min)
    v_eff = update_burn_rate(cs, u5h, cfg, reset_detected, v_safe)

    # ── 狀態判定（含遲滯與週額度警戒）──
    if u5h >= cfg.warn_percent or u7d >= cfg.weekly_warn_percent or stale_soft:
        next_state = State.THROTTLING
        reason = "throttle"
    elif cs.state == State.THROTTLING and u5h > cfg.warn_percent - cfg.hysteresis_pp:
        next_state = State.THROTTLING          # 遲滯：尚未跌破退出門檻
        reason = "throttle_hysteresis"
    elif (cfg.enable_bursting and queue_has_work
          and t_rem_min <= cfg.burst_window_minutes
          and u5h <= cfg.burst_max_u5h
          and u7d <= cfg.burst_weekly_guard):
        next_state = State.BURSTING
        reason = "burst"
    else:
        next_state = State.CRUISING
        reason = "cruise"

    # ── 目標併發 → 狀態上限 → 平穩性機制 ──
    c_raw = math.floor(cfg.c_default * (v_safe / v_eff))
    c_target = max(cfg.c_min, min(c_raw, _cap_for(next_state, cfg)))

    # 週額度排空警戒：壓到 1
    if u7d >= cfg.weekly_drain_percent:
        c_target = min(c_target, 1)
        reason += "+weekly_drain"

    c_next = c_target
    if c_target > cs.concurrency:
        # 只有「增加」方向受停留時間與變化率限制；「減少」不限速
        if now_monotonic - cs.last_change_monotonic < cfg.min_dwell_seconds:
            c_next = cs.concurrency
            reason += "+dwell_hold"
        else:
            c_next = min(c_target, cs.concurrency + 1)
    elif c_target < cs.concurrency:
        c_next = max(c_target, cs.concurrency - 1)

    return next_state, c_next, (
        f"{reason} u5h={u5h:.1f} u7d={u7d:.1f} t_rem={t_rem_min:.0f}m "
        f"v_safe={v_safe:.3f} v_eff={v_eff:.3f} c_raw={c_raw} c={c_next}"
    )
```

#### 4.2.7 情境試算驗證表（修正版）

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§4.2.7 情境試算表」；條文本文留作史料，現況以該列依據為準。

v1 的四個情境算術正確，但**未反映狀態上限與變化率限制**，故第 3 列與驗收標準第 3 條矛盾。以下為修正後（假設 `C_current` 已達穩態、停留時間已滿足）：

| # | 情境 | `U5h` | `U7d` | `T_rem` | `U_rem` | `V_safe` | `V_eff` | `C_raw` | 狀態 | `C_cap` | **最終 C** | 決策說明 |
| :-- | :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| 1 | 視窗將重置、額度多、**週額度健康** | 20% | 40% | 30m | 65 | 2.167 | 0.20 | 21 | `BURSTING` | 5 | **5** | 允許突刺（但受 ±1 變化率限制，需數個週期爬升） |
| 1b | 同上，但**週額度已 75%** | 20% | 75% | 30m | 65 | 2.167 | 0.20 | 21 | `THROTTLING` | 1 | **1** | **v1 會誤判為衝刺 →** 週額度否決 |
| 2 | 標準巡航 | 40% | 45% | 150m | 45 | 0.300 | 0.30 | 2 | `CRUISING` | 5 | **2** | 燃燒率符合預算 |
| 3 | 燃燒過快 | 65% | 50% | 180m | 20 | 0.111 | 0.60 | 0 | `CRUISING` | 5 | **1** | `C_raw=0` 被 `C_min` 抬升到 1 |
| 3b | **驗收標準指定情境**：75% | 75% | 50% | 240m | 10 | 0.042 | 0.30 | 0 | `THROTTLING` | **1** | **1** | v1 公式在 `T_rem` 較短時可能算出 >1；v2 由 `C_cap` 保證為 1 |
| 4 | 達排空線 | 86% | 50% | 60m | 0 | 0 | 0.40 | 0 | `DRAINING` | 0 | **0** | 單向鎖存，不再回退 |
| 5 | **視窗剛重置** | 2% | 52% | 298m | 83 | 0.279 | 0.279（中性初值） | 2 | `RESUMING`→`CRUISING` | 1→5 | **1→2** | v1 會因 `V_actual` 觸底而直接跳 `C_max` |
| 6 | **遙測中斷 11 分鐘** | (舊值 30%) | — | — | — | — | — | — | `DRAINING` | 0 | **0** | v1 未定義，會沿用舊讀數繼續派工 |
| 7 | 週上限 92% | 30% | 92% | 200m | 55 | 0.275 | 0.20 | 2 | `LONG_HIBERNATE` | 0 | **0** | v1 只會休眠到 5h 重置，醒來立刻再撞牆 |

#### 4.2.8 與 CLI 內建配速門檻對齊（v2.1 核實新增）

核實發現 CLI 內部帶有一組「超前燃燒」判準，其結構是 **利用率 vs 視窗已流逝比例**：

| 額度類型 | 視窗長度 | 內建判準（利用率 / 已流逝時間比） | 換算配速指數 |
| :---- | :---- | :---- | :---- |
| `five_hour` | 18,000 秒（5 小時） | 0.90 / 0.72 | 1.25 |
| `seven_day` | 604,800 秒（7 天） | 0.75 / 0.60 · 0.50 / 0.35 · 0.25 / 0.15 | 1.25 · 1.43 · 1.67 |

這驗證了 v2 的 `V_safe` 觀念，並可寫成更簡潔的等價形式：

```
elapsed_frac = 1 − T_rem / WINDOW_MINUTES
pace_index   = utilization / max(ε, elapsed_frac)
  pace_index ≈ 1  → 正好照預算燃燒
  pace_index > 1  → 超前燃燒（會提前用完）
  pace_index < 1  → 落後（額度用不完）
```
`C(t) = clamp(floor(C_default / pace_index), C_min, C_cap(state))` 與 §4.2.2 的 `V_safe / V_eff` 形式數學上同源，但**不需要估計瞬時燃燒率**，因而完全免除冷啟動、EWMA 調參與視窗重置誤判的問題。**建議實作採用 `pace_index` 為主控訊號，`V_eff` 僅作為輔助診斷指標。**

**對 v2 預設值的兩點重要修正：**

1. **週額度必須用配速判準，不能用絕對水位。** v2 設 `WEEKLY_WARN_PERCENT=70` 太晚了 —— 依內建判準，週額度在流逝 15% 時利用率就不該超過 25%。若照 v2 的絕對水位治理，週三就可能燒到 70%，剩下四天全在 `LONG_HIBERNATE`。**改為配速門檻**：`WEEKLY_PACE_CEILING_THROTTLE=1.25`（超過即 `THROTTLING`）、`WEEKLY_PACE_CEILING_DRAIN=1.50`（併發壓到 1）。對應設定見 §6 第 4 節。
2. **5 小時視窗可以比 v2 更寬鬆。** 內建判準到 0.90/0.72 才示警，而 v2 在 70% 就開始節流。在**週額度配速健康**的前提下，`TOKEN_WARN_PERCENT` 可放寬到 80（並設 `FIVE_HOUR_PACE_CEILING=1.25`），把 5 小時視窗吃得更滿（反正它會重置）。真正需要嚴管的是週額度 —— 這與 v2 §4.2.5 的論證一致，現在有了實作證據。

> 🔴 【v2.1.17 註記】C8｜本節建議的 `WEEKLY_PACE_CEILING_THROTTLE=1.25`／`DRAIN=1.50`／`FIVE_HOUR_PACE_CEILING=1.25` 未被採用：實作為單鍵 `AUTOSDD_QUOTA_PACE_CEILING`（出廠 1.0）；全文見 §6 區塊 3／4 的註記與 §16.4。

> **注意**：上述內建數值取自 v2.1.232 的實作字串，屬**內部**啟發式，非公開契約。應作為「校準參考」而非硬編碼依賴；實作時放在設定檔中，並以 §15.7 的觀測資料再校準。

### 4.3 上下文壓縮策略（v1 邏輯錯誤，本節整體重寫）

> 🔴 【v2.1.32 註記】硬線之前另有「邊界成本換手」：主控在熱快取下每次請求都整份讀上下文；超出新 session 穩態 B 的讀取費累積到 F·(1+q_b) 時，於安全邊界換手（不看上下文大小本身）。硬線仍是 autocompact 前的最後防線。設計見 ADR-XPLAT-004 §2.20 與修訂表 v2.1.32。

**原則**：壓縮由 `K_ctx`（上下文佔用率）驅動，且必須在**額度尚有餘裕時**執行。

```
壓縮觸發條件（AND）：
  K_ctx ≥ CONTEXT_COMPACT_PERCENT (84)        # 單一 session 的上下文佔用
                                              # ↑ R92 修憲（v2.1.1）：75 → 84；同輪首次把 context 硬線 94% 入憲
                                              #   （實作層 HARD_RATIO 0.90 → 0.94，PRD 此前未定義硬線）。
                                              #   與額度尺 85/95 錯開以保鑑別力（R92 掌舵者裁決）。
                                              #   注意：機械 autocompact（PCT=90）的分母是 auto-compact window，
                                              #   官方未公開其與模型全窗的比例 ⇒「84 早於壓縮點」不可證，
                                              #   方向安全（至多提早壓縮），詳 ADR-XPLAT-008 §4。
  U5h + COMPACT_COST_BUDGET_PP ≤ DRAIN_PERCENT # 壓縮本身要燒額度，須先確認燒得起
  距上次壓縮 ≥ COMPACT_MIN_INTERVAL_SECONDS   # 防止反覆壓縮

若 K_ctx 已高但額度不足以支付壓縮成本：
  → 不壓縮，直接走 FREEZING 路徑
  → 理由：state.json 才是耐久記憶體，上下文不是。犧牲上下文、保留額度，
          是比「花掉最後 5% 額度做壓縮然後沒額度繼續」更好的選擇。
```

`COMPACT_COST_BUDGET_PP` 需以實測校準（壓縮一次的額度成本 ≈ 完整上下文的一次讀取 + 摘要輸出）。建議初值 3 個百分點，並在執行後回寫實測值做自適應。

> `[需核對]` (a) CLI 是否已內建自動壓縮及其觸發點；(b) 在非互動（headless）模式下能否由外部觸發壓縮；(c) 是否有 pre-compact 類的 hook 可讓 Daemon 在壓縮前先寫 checkpoint。若 (b) 不可行，本模組應改為「在 `K_ctx` 超標時主動結束該 Step 並以新 session 交棒」，而非嘗試遠端下達壓縮指令 —— v1 假設 Daemon 可任意觸發 `/compact`，此假設需驗證。
> 🔴 【v2.1.22 註記】本行「在 `K_ctx` 超標時主動結束該 Step 並以新 session 交棒」自 v2.1.22 起有落地：硬線 HARD（token 數，須小於流程內 autocompact 點），到線即封存交接包並擋展開型派工；不設軟線、25 萬固定換手（R1）退役。【v2.1.43 加註】同一原則自 v2.1.43 起延伸到子代理與 SendMessage 續棒，並以依模型的單一讀價係數計成本，見 §4.5.15（ADR-XPLAT-004 §2.24）；本註記原文不動。CONTEXT_COMPACT_PERCENT 84／硬線 94 兩條百分比尺不變；換 session 不屬 `K_ctx` 的壓縮動作，屬快取成本軸（見 §4.5.4 同版註記）。

### 4.4 多 Agent 隔離與整合（v1 過於簡略）

> 🔴 【v2.1.21 註記】本章下列小節已列入 §16.7 退役索引、不構成 v2.1 需求：§4.4.1 Worktree 建立、§4.4.2 序列化整合佇列、§4.4.3 Agent 硬性預算；條文本文留作史料，現況以 §16.7 各列依據為準。

#### 4.4.1 Worktree 建立（修正實務問題）

```bash
# v1: git worktree add .autoclaude/worktrees/agent-<ID> -b feature/agent-<ID>
#     問題：分支已存在時失敗；worktree 目錄在 repo 內未被忽略；無基準點鎖定

BASE_SHA=$(git rev-parse HEAD)                 # 明確鎖定基準，避免各 Agent 基準不一
BRANCH="autoclaude/agent-${AGENT_ID}-${RUN_ID}" # 含 RUN_ID 保證唯一
git worktree add -B "$BRANCH" \
  ".autoclaude/worktrees/agent-${AGENT_ID}" "$BASE_SHA"
```
- `.autoclaude/` 必須加入 `.gitignore`（且 `worktrees/` 不得被 Agent 的檔案掃描納入上下文，否則會重複讀入他人程式碼並浪費 token）。
- 啟動前檢查 `git worktree prune`，清理上次異常退出的殘留。
- 每個 Agent 的 CLI 實例必須以其 worktree 為工作目錄，並限制檔案寫入範圍在該目錄內。

#### 4.4.2 整合佇列（v1 的「Fast-Forward 合併」不可行）

多 Agent 並行時各分支必然分歧，FF 只在「無其他分支已合併」時成立。修正為序列化整合佇列：

```
對每個完成的 Agent 分支，Daemon 依序（單執行緒、持有整合鎖）執行：
  1. git fetch/更新 integration 分支
  2. git rebase integration <agent-branch>          # 衝突 → 標記 CONFLICT，交人工或重派
  3. 執行驗證閘門（lint / build / unit test）        # 失敗 → 退回佇列，不合併
  4. git merge --ff-only <agent-branch>            # rebase 後 FF 必然成立
  5. git worktree remove + 刪除分支
衝突策略：CONFLICT_POLICY = ABORT | RETRY_WITH_AGENT | HUMAN_REVIEW（預設 HUMAN_REVIEW）
```
**重要**：步驟 2 的衝突解決若交由 Agent 處理，會消耗額度 —— 必須納入配速預算，且在 `DRAINING` 以上狀態禁止啟動衝突解決任務。

#### 4.4.3 Agent 硬性預算（v1 缺漏）

`DRAINING` 狀態「允許進行中的 Step 收尾」是危險的開放式承諾：一個大型 Step 可能在收尾期間把 `U5h` 從 85% 推到 100%。必須有硬性上限：

```
每個 Step 啟動時設定：
  MAX_STEP_TURNS            (預設 40)      # CLI 的最大回合數旗標
  MAX_STEP_WALL_SECONDS     (預設 900)
  MAX_STEP_QUOTA_PP         (預設 5)       # 該 Step 允許推升的 U5h 百分點
DRAINING 狀態下上述值乘以 DRAIN_BUDGET_FACTOR (0.5)
超出任一上限 → 優雅終止（SIGINT → 等待 → SIGTERM → SIGKILL），
               並將該 Step 標記為 PARTIAL 寫入 state.json
```
> `[需核對]` 最大回合數旗標名稱、以及 headless 模式下訊號處理是否會正確落盤對話記錄。

> 🔴 【v2.1.17 註記】C3｜上方 `MAX_STEP_TURNS` 所稱「CLI 的最大回合數旗標」於本機 CLI 的 `claude --help` 查無（全文見 §4.5.4 同項註記）；本節 turns 軸與 quota_pp 軸仍無致動器，見 §16.2 §4.4.3 列。

### 4.5 狀態保全與喚醒（Lossless Resume）— 修正成本假設

> 🔴 【v2.1.21 註記】本章下列小節已列入 §16.7 退役索引、不構成 v2.1 需求：§4.5.1 凍結流程 7 步、§4.5.2 分片休眠＋時鐘跳躍偵測、§4.5.3 重置驗證與喚醒（RESET_CONFIRM／full-jitter／C=1 起步）；§4.5.4 以後各小節不在此列；條文本文留作史料，現況以 §16.7 各列依據為準。

#### 4.5.1 凍結流程

```
[U5h ≥ HALT] 
   │
   ├─► 1. 停止派工，向所有 Agent 發出優雅終止
   ├─► 2. 每個 worktree 各自 commit（不是只有一個！）
   │        git -C <wt> add -A
   │        git -C <wt> commit -m "autoclaude: checkpoint (pre-reset) [skip ci]"
   │        允許空提交失敗（無變更時跳過）
   ├─► 3. 收集每個 Agent 的 session_id / 分支 / SHA / 未完成檔案
   ├─► 4. 原子寫入 state.json（tmp → fsync → rename）
   ├─► 5. 驗證：重新讀取並校驗 schema + checksum
   ├─► 6. 釋放 Agent 行程，啟動防休眠（僅在需等待 < MAX_INPROCESS_WAIT 時）
   └─► 7. 狀態 → WAITING_RESET 或 LONG_HIBERNATE
```
**所有凍結動作皆為零 Token 操作**（git、檔案 I/O），可安全在 95% 執行。這是把壓縮移出此路徑的另一個理由。

#### 4.5.2 休眠等待（修正 v1 的單次長 sleep）

```
target_wall = reset_timestamp + RESET_BUFFER_SECONDS
while True:
    remaining = target_wall − now_wall()
    if remaining <= 0: break
    sleep(min(remaining, SLEEP_SLICE_SECONDS))       # 分片，預設 30s
    # 偵測系統睡眠／NTP 跳躍：monotonic 與 wall clock 增量差 > CLOCK_JUMP_TOLERANCE (120s)
    if clock_jump_detected(): re-poll telemetry, 重算 target_wall
    if received_signal(): 優雅退出（state.json 已落盤，可安全重啟）
```
理由：單次 `sleep(5h)` 無法回應訊號、無法修正時鐘漂移、機器睡著後醒來會嚴重超時或早醒。

> 🔴 【v2.1.17 註記】C5｜實況＝實作中 reset 後等多久才叫醒的常數是 `RESET_SKEW_SECONDS`＝120（`tools/session_resume_planner.py`），不是 PRD 的 `RESET_BUFFER_SECONDS`＝30（ADR-XPLAT-014 §3.5 Q4 ②）。處置＝一個語意一個名字：PRD 的 `RESET_BUFFER_SECONDS` 即實作的 `RESET_SKEW_SECONDS`，兩值交叉標註、**不合併數值**，數值以實作為準。

#### 4.5.3 重置驗證與喚醒

```
1. 重新輪詢遙測，確認 U5h 已顯著下降（< RESET_CONFIRM_PERCENT，預設 10）
2. 未確認 → 以 full-jitter 退避重試（30s 起，上限 300s，最多 10 次），
            仍失敗 → 回到 WAITING_RESET 並延長等待（後端重置漂移）
3. 確認後 → 依 RESUME_STRATEGY 喚醒（見 4.5.4）
4. 以 C=1 起步，成功接手後才交還配速控制器（避免喚醒瞬間齊發撞牆）
```

> 🔴 【v2.1.17 註記】C2｜實況＝實作的「已恢復」判準是端點新鮮且**每一軸 <100%**（`tools/lib/quota_gate.py` 的 `endpoint_probe_verdict`，回 `None` 才走付費探針），`RESET_CONFIRM_PERCENT` 於 `tools/`、`.claude/`、`AutoClaude/autoclaude/` 零命中。處置＝以實作為準：步驟 1 的「< RESET_CONFIRM_PERCENT，預設 10」不實作（補 <10% 門檻會把剛翻頁但仍有殘量的窗誤判為未恢復）；負向結論仍由付費探針（互動回合）或掛回零成本巡邏（無人回合）拍板，見 §4.5.10；步驟 2 的固定級距階梯已由 §4.5.10 降級重寫（v2.1.8）。

#### 4.5.4 喚醒策略 — v1 的成本盲點

> 🔴 【v2.1.63 註記】本節只在主視窗還活著時適用；主視窗不在一律不起 claude（R-4.5.17-1～4）。冷快取的自動選路改用 R-4.5.17-6。

> 🔴 【v2.1.32 註記】已封存且邊界成本換手到期（C 列）時，掌舵者下一句不論快取冷熱一律轉送新 session；未到期者照 v2.1.22 的 F4。見 ADR-XPLAT-004 §2.20。

> **v1 的核心誤解**：「同一 Session 續接 = 不重複消耗 Token」。實際上，續接一段長對話時，模型必須重新讀入完整歷史；提示快取（prompt cache）的存活時間遠短於 5 小時，休眠後必然是**快取未命中**，因此喚醒的第一個請求會產生**全額輸入 token 費用**。對話越長，喚醒越貴 —— 而喚醒的時機正好是額度剛重置、最該省著用的時候。

因此提供三種策略：

| 策略 | 做法 | 喚醒成本 | 上下文保真度 | 適用 |
| :---- | :---- | :---- | :---- | :---- |
| `SESSION_RESUME` | 續接原 session | 高（≈ 完整歷史一次重讀） | 最高 | 對話短、任務高度依賴細節脈絡 |
| `FRESH_SESSION_WITH_STATE` | 新 session，開場給 state.json + 必要檔案清單 | 低（僅摘要 + 少量檔案） | 中（依賴 state.json 品質） | 對話長、步驟邊界清楚 |
| `AUTO`（**預設**） | 依對話規模自動選擇 | — | — | 一般情況 |

```
AUTO 判準：
  估計對話 token 數 ≤ RESUME_MAX_TRANSCRIPT_TOKENS (60000)  → SESSION_RESUME
  否則 → FRESH_SESSION_WITH_STATE
另：若 U7d 已高於 weekly_warn，一律採 FRESH_SESSION_WITH_STATE（省額度優先）
```

> 🔴 【v2.1.17 註記】C6｜實況＝實作比的是逐字稿**位元組**（`tools/session_resume_planner.py` 的 `choose_resume_route`：`stat().st_size` 對 `AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES`，出廠 32MiB），不是 token 數（`RESUME_MAX_TRANSCRIPT_TOKENS`＝60000）；「若 U7d 已高於 weekly_warn，一律採 FRESH_SESSION_WITH_STATE」規則在 `tools/lib/resume_route.py` 與 planner 內零命中（ADR-XPLAT-014 §3.5 Q4 ④，當時「只登記」）。處置＝單位以位元組為準；weekly→FRESH 規則維持未實作，由 §16.2 §4.5.4 列的再開症狀承接，本版不補不刪。
> 🔴 【v2.1.22 註記】AUTO 判準自本版讀作「依成本」：快取仍熱 ⇒ SESSION_RESUME；已冷 ⇒ 2×對話 token 與 F×(1+q) 比較（F＝新 session 接手成本、q＝上下文價值係數；出廠值與量測來源見設計文件 §3.2），前者大 ⇒ FRESH_SESSION_WITH_STATE。逐字稿位元組上限保留為兜底；週額度→FRESH 規則維持 C6 處置（未實作）。同一條判準也用於 park 到點接手（`park.fire_route`：量不到上下文⇒沿用交接包；快取熱或續跑較便宜⇒`claude -r` 續原 session）與轉送。

喚醒指令（**移除 v1 的 `--dangerously-skip-permissions` 預設**）：

```bash
# 建議形式（旗標與權限模式名稱 [需核對]）
claude --resume "<SESSION_ID>" \
       --permission-mode acceptEdits \
       --allowed-tools "Read,Edit,Write,Bash(npm test:*),Bash(git status)" \
       --max-turns 40 \
       -p "額度已重置。請讀取 .autoclaude/state.json，從 interrupted_step 繼續執行；
           先確認工作區狀態與測試結果，再繼續未完成項目。"
```
安全說明見 §13。**只有**在容器／VM 等隔離環境且使用者明確設定 `ALLOW_PERMISSION_BYPASS=true` 時，才可使用完全跳過權限的旗標。

> 🔴 【v2.1.17 註記】C3｜實況＝`--max-turns` 在本機 CLI 的 `claude --help` 零命中（寫本註記當下現查 `claude --version`＝2.1.296、`claude --help` 對該旗標計數 0；`--help` 會短路未知旗標檢查，故只能說「help 未見」、不能說「已證偽」），喚醒 argv 不帶該旗標（`tools/lib/resume_route.py`），實際迴圈上界＝3600s 牆鐘 timeout（`tools/session_resume_planner.py` 的續跑 spawn）＋`tools/lib/relay_machine.py` 的 `max_spawns()`（`AUTOSDD_RELAY_MAX_SPAWNS`，出廠 2）＋INV4（無人回合一次沒進度即停）；座標＝ADR-XPLAT-014 §3.5 Q4 ①，`AutoClaude/autoclaude/utils/verified_cli_versions.py` 的 2.1.295 條目亦逐字記錄此事。處置＝上方範例的 `--max-turns 40`（及 §4.4.3 `MAX_STEP_TURNS` 的「CLI 的最大回合數旗標」說明）視為歷史字面、不得據以實作；附錄 B-10 的「✅」降讀為「help 未見、未核實」。

> 🔴 【v2.1.17 註記】C4｜實況＝喚醒 argv 用 `--permission-mode acceptEdits --settings .claude/settings.unattended.json`，白名單住 settings 檔而非 `--allowed-tools` 旗標（座標＝`tools/lib/resume_route.py` 的 `UNATTENDED_SETTINGS`；ADR-XPLAT-014 §3.5 Q4 ③）。處置＝上方範例的 `--allowed-tools "…"` 視為歷史形態；白名單由 unattended settings 承接（授權判準＝`tools/lib/unattended_authz.py`，無人窗口 git 守衛＝`.claude/hooks/block_destructive_git.py`）。

#### 4.5.5 長休眠（`LONG_HIBERNATE`）— v1 完全缺漏

週上限觸發時等待期可達 7 天，不能用 in-process sleep 或防休眠硬撐（電力／穩定性／使用者體驗皆不可接受）：

```
若 T_rem_7d > MAX_INPROCESS_WAIT_SECONDS (預設 7200):
  1. 完成凍結流程（state.json 落盤）
  2. 向 OS 排程器註冊一次性喚醒任務：
       macOS   : launchd plist (StartCalendarInterval) 
       Windows : schtasks /create /sc once /st <time>
       Linux   : systemd-run --on-calendar / systemd timer
  3. 釋放防休眠，Daemon 退出（狀態完全在磁碟上）
  4. 排程時間到 → Daemon 重啟 → INIT 掃描 state.json → 驗證額度 → RESUMING
若 weekly_reset_timestamp 不可得：
  → 保守推估（依帳號起算日或最近觀測到的重置點），並在到期前每 30 分鐘輪詢一次確認
```

> 🔴 【v2.1.17 註記】C10｜實況＝reset 時刻只能觀測不能算：`tick_plan`（`tools/session_resume_planner.py`）明文「不猜」保留，解不出時刻不退回推估、而掛回零成本巡邏（`PATROL_HANDBACK`，見 §4.5.10 R-4.5.10-2；PRD 內部自相矛盾，非實作缺漏）——限定語：這是**喚醒後確認路徑**（`tick_plan`）；**撞線首判路徑**（`reset_branch`／`sentinel_decide`）解不出時刻走 `escalate` 叫人、不掛巡邏（兩路皆不猜，各有既有鎖）。處置＝上方「保守推估（依帳號起算日或最近觀測到的重置點），並在到期前每 30 分鐘輪詢一次確認」字面作廢，以 §4.5.10 R-4.5.10-2 為準。

#### 4.5.6 撞線喚醒閉環的覆蓋面與失效紀律（v2.1.5 新增；立案證據＝2026-08-16/17 事件）

> 🔴 【v2.1.63 註記】本節的「喚醒續跑」限於主視窗還活著；視窗不在時改讀作「解除哨兵、留下停工紀錄、由人重開」（R-4.5.17-2～4、-8、-9）。失效出聲與憑證紀律照舊。

**立案事實（證據鏈全文見 ADR-XPLAT-004 §2.9）**：2026-08-16 深夜，喚醒機制的每一環能力都已存在
（撞線偵測判準 D、`sentinel_decide` 四分支、launchd `StartCalendarInterval`、`choose_resume_route`
三態選路），哨兵當晚亦已武裝並成功巡邏十次；但 00:42 額度 halt 動作把「可重啟點任務書」整檔覆寫成
不含機器可讀狀態塊的骨架，00:51 subagent 撞線（逐字「You've hit your session limit · resets 3:50am
(Asia/Taipei)」）落入主逐字稿、主 session 自己的回合同時死於 API 層，00:55 哨兵因「狀態塊讀不出來」
**靜默自我解除**，03:50 reset 時機器上零排程，空轉至次日人工介入。⇒ 失效的不是任何單環能力，
而是機制間的**互相摧毀**與失效時的**靜默**。故本節立以下需求（均為規範性要求）：

**R-4.5.6-1（覆蓋面）** 撞線偵測與喚醒續跑必須覆蓋三個執行層級：主 session API 回合、Task subagent、
workflow agent。判準以逐字稿合成權威記錄（`type=assistant` ＋ `model=<synthetic>`）為形狀、以
「事件之後全域有無成功 API 回應」為已處理證據（即現行判準 D），掃描面必含主逐字稿與其
`subagents/` 整棵子樹。

**R-4.5.6-2（主 session 活著但帳號級撞線）** 此情境下該回合死於 API 層、hook 體系零觸發點
（PreToolUse／PostToolUse 皆不會被叫到，session 事後也發不出任何工具呼叫）⇒ 逐字稿巡邏哨兵是
**唯一**事中機械物。因此哨兵自身的可用性即本情境的全部可用性：哨兵任何 fail-quiet 形態
（含自我解除、痕跡不分形、stderr 無人收）都等同本情境整格失效，一律按 P0 處理。

**R-4.5.6-3（單檔雙寫者禁令）** 任何寫入「可重啟點任務書」的路徑（骨架產生、prepare/halt 帶動作、
武裝、重排）**不得**摧毀該檔既有的機器可讀狀態塊（RELAY 塊）。驗收（機械）：對已含狀態塊的任務書
執行骨架重寫後，`parse_relay()` 非 None 且既有 state 逐格保留；此判準必須有紅面（在修正落地前的
實作上必紅）。

**R-4.5.6-4（失效必出聲、先自癒後解除）** 哨兵讀不出狀態塊時：(a) 必須先嘗試以呼叫端引數與任務書
檔名重建最小狀態塊並續巡（自癒）；(b) 重建不能才允許解除，且解除必經桌面級告警
（`escalation.alert(loud=True)` 等級，不得只印 stderr）；(c) 「檔不存在／無狀態塊／JSON 壞掉」三種
失效與「正常下班」的痕跡必須分形可稽核。

**R-4.5.6-5（halt 武裝的多軸裁決）** halt 閂鎖的喚醒武裝分支不得只看 binding 單軸：當 binding 軸無
reset（extra_usage／spend）但存在其他 ≥halt 且有 reset 的軸時，必須以「最早可 reset 軸」武裝喚醒；
僅當全軸皆無 reset 才允許 escalate-only。（立案反例：本事件 binding=extra_usage@None ⇒ escalate-only
未武裝，而 five_hour 軸 03:50 reset 後工作實際可續。）

**R-4.5.6-6（憑證紀律）** 「已武裝」宣稱一律附排程器自報憑證：Windows＝`NextRunTime` 非空值；
macOS＝`launchctl print gui/<uid>/<label>` 的 rc（不存在＝113）＋ plist 路徑回讀（launchd 不提供
NextRunTime，rc 才是憑證）。無憑證即不得宣稱，違者按 §15.5 紅線「排程也是一種 PASS 聲稱」處理。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| A1 | 含狀態塊的任務書經任何骨架重寫路徑後狀態塊存活 | 單元測試（紅綠自證，R-4.5.6-3） |
| A2 | 哨兵於「狀態塊缺席×逐字稿存在」輸入下不得 unregister，且告警注入點被呼叫 | 單元測試（R-4.5.6-4） |
| A3 | binding 無 reset ＋他軸有 reset ⇒ halt 分支回 arm；全軸無 reset ⇒ escalate | 單元測試（R-4.5.6-5） |
| A4 | 本事件重演劇本（撞線記錄落逐字稿 → 下一巡）產出 `arm_reset` 且武裝憑證非空 | 整合測試以真實逐字稿片段注入（R-4.5.6-1/2/6） |
| A5 | 巡邏／武裝／自癒／解除各步在痕跡檔留下**互異**事件名 | 痕跡 jsonl 斷言（R-4.5.6-4c） |

#### 4.5.7 主控閒置盲區與預防性水位提醒（v2.1.6 新增；掌舵者定級 P0「會破產的嚴重 BUG」，
立案＝`DEF-200-148`，2026-08-16/17 收尾包＋修復包兩次實證）

**立案事實**：08-16 收尾包與 08-17 修復包各撞線一次，兩次皆為「subagent 背景耗至 session 38%
期間主控零喚醒」——§4.5.6 修好的是「哨兵撞線後怎麼正確武裝續跑」，本節修的是**更早一步**：
撞線那一刻**之前**，主控完全不知道水位已逼近，而撞線那一刻**通知能不能送達**也未受保障。三個
結構洞（均為規範性要求）：

**R-4.5.7-1（主控閒置盲區）** `.claude/hooks/context_budget_guard.py` 的水位量測只掛在
PostToolUse／PreToolUse（見根 CLAUDE.md〈機械守衛總表〉），主控在等待 subagent 回覆期間**零工具
呼叫** ⇒ 該窗口內水位機制結構上不會被觸發。修法：既有哨兵巡邏（`tools/session_resume_planner.py
--arm-sentinel` 武裝的 schtasks／launchd 排程，`tools/lib/sentinel_lifecycle.py` 為巡邏邏輯本體）
於每次巡邏時，除既有「逐字稿有沒有撞線」判準外，**新增**一項：讀主逐字稿最後一筆
`type=assistant`／`type=tool_use` 事件的時間戳，與巡邏當下時刻相減；超過閒置門檻
（建議與巡邏間隔同量級，現查 `tools/lib/quota_policy.py --print-env-example`，不寫死於本 PRD）
且該 session 仍為 active（無 `Stop` 事件）時，判定為「主控閒置中」，進入 R-4.5.7-2 的水位查核。

**R-4.5.7-2（預防性水位提醒）** 現行 `sentinel_decide()` 四分支只認「逐字稿已出現撞線字樣」
（見 §4.5.6 R-4.5.6-2），對「水位正在逼近但尚未撞線」零觀測。修法：哨兵巡邏（含 R-4.5.7-1 判定
為閒置的巡邏）額外讀一次額度快取（`tools/lib/quota_meter.py` 既有讀法，同 `--pace` 的資料源），
若任一節流軸進入 prepare 帶（85~95%，門檻沿用 `tools/lib/quota_policy.py` 既有三段式定義，見根
CLAUDE.md〈三段式水位〉）且尚未進入 halt，發出一則「即將撞線」的預防性提醒（走 R-4.5.7-3 的通知
通道），**不**觸發 §4.5.6 的重啟任務書骨架寫入——任務書骨架仍只在真正撞線（halt）時產生，避免
提醒與重啟兩種語意的任務書互相覆寫（同 R-4.5.6-3 單檔雙寫者禁令的精神）。

**R-4.5.7-3（通知到達保障）** R-4.5.6-2 已指出「主 session 活著但帳號級撞線」時 hook 體系零觸發
點；本節補上通知**送達**面的保障——撞線與 R-4.5.7-2 預防性提醒兩種通知，一律走**不消耗額度**
的通道（桌面通知 `escalation.alert(loud=True)`／Windows Toast／macOS 通知中心，既有機制見
`autoclaude/utils/notifier.py`），不得只依賴「寫回逐字稿等主控下次工具呼叫時讀到」——若主控自己
也同時在額度限制內，它可能永遠不會有下一次工具呼叫去讀那則訊息。桌面通知不佔用 API 額度，故此
通道在「主控與哨兵同時撞線」的最壞情境下仍然成立。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 | 狀態 |
| :---- | :---- | :---- | :---- |
| B1 | 巡邏讀出主逐字稿最後事件時間戳並算出閒置秒數 | 單元測試（合成逐字稿注入不同時間戳）：`tools/tests/test_context_budget_guard.py::ControllerIdlePrepareWatchTest`（`test_b1_*` 三支） | 已實作 |
| B2 | 閒置且水位進入 prepare 帶時發出預防性提醒、且不寫任務書骨架 | 單元測試（紅綠自證：R-4.5.7-2 分支開關）：同上類別 `test_b2_*` 三支 | 已實作 |
| B3 | 預防性提醒與撞線提醒皆走桌面通知通道，且不依賴主控下一次工具呼叫 | 整合測試（mock 通知器，斷言呼叫發生於巡邏行程而非 hook 行程）：`tools/tests/test_context_budget_guard.py::PatrolNoticeIsDesktopNotHookTest` | 已實作 |

**🔴 施工狀態（誠實記載，不得曖昧）**：本節（v2.1.6）已完整實作，不再是規格化階段。三條
R-4.5.7-x 的機制本體落在 `tools/lib/quota_escalation.py`（`_main_transcript_idle_seconds()` /
`_idle_prepare_watch()` / `patrol_housekeeping()`），由 `tools/session_resume_planner.py` 的
`_sentinel_tick()` 於每次巡邏 tick 呼叫；桌面通知走既有的 `quota_escalation.notify()`
（Windows Toast／macOS 通知中心／`notify-send`，`AUTOSDD_DESKTOP_NOTIFY` 預設關閉的既有非模態
管道）。B1~B3 三支測試（外加 `test_b1_a_tool_use_record_also_counts_as_activity` 等變體）全數
綠燈，回歸鎖見上表。

🔴 **對規格文字的兩處刻意偏離（誠實記載，非疏漏）**：

1. 本節原文把 R-4.5.7-1 的落點寫在 `tools/lib/sentinel_lifecycle.py`；實作時發現該檔在
   `guardrail_lib` tier（400 行）下**僅剩 3 行餘裕**（`python AutoClaude/tools/check_loc_budget.py
   --json` 現查），塞不下完整的逐字稿掃描邏輯，遂改落地在同層、餘裕充裕的
   `tools/lib/quota_escalation.py`（該檔既有「續航協定的兩件事：叫人與扇出續跑清單」定位，
   §4.5.8 的漂移自癒也落在這裡，屬同一主題的自然延伸）。`tools/lib/sentinel_lifecycle.py`
   保留一支 3 行的 `armed_but_missing()` 純判準（供 §4.5.8 呼叫），用滿其僅剩的餘裕；
   `tools/session_resume_planner.py`（`guardrail_cli` tier 750/750、零餘裕）淨改動為 0 行——
   巡邏 tick 的既有呼叫點 `snapshot_fanout(transcript, event)` 換成 `patrol_housekeeping(
   transcript, event, now, state, idle_threshold, tick, log)`，同一物理行、未新增任何一行。
2. 本節原文（R-4.5.7-3）把桌面通道寫成 `escalation.alert(loud=True)`／既有機制見
   `autoclaude/utils/notifier.py`；實作改走 `quota_escalation.notify()`（同一支檔既有的
   Windows Toast／macOS `osascript`／`notify-send` 三態非模態通道，`AUTOSDD_DESKTOP_NOTIFY`
   預設關閉）。理由：`autoclaude/utils/notifier.py` 住在 `AutoClaude/` 子專案，其套件現查
   **未安裝於根層 `.venv`**（`Test-Path .venv/Lib/site-packages/autoclaude` 為 `False`），
   而 `tools/session_resume_planner.py`／`tools/lib/*` 一律跑在根層 `.venv` 下；跨子專案
   import 會在這台機器上直接 `ImportError`。`quota_escalation.notify()` 已是同一份程式碼、
   同一份「不消耗額度」承諾下的既有機制（R-4.5.6-4b 的桌面告警走的正是它），選它是沿用
   既有的家，不是發明第二份通知知識。`escalation.alert()` 本身仍保留給撞線／終態叫人用
   （見 §4.5.6），本節的預防性提醒刻意走更輕量的 `notify()`，因為它不需要 `alert()` 附帶的
   寫紙／扇出清單那些終態語意。

> 🔴 【v2.1.24 新增】**R-4.5.7-4（牆後段）**：主控已撞短窗額度牆（主逐字稿出現未續接的切斷記錄、或 `<synthetic>` 限額錯誤記錄、或短窗讀數 ≥ 100 且 reset 在未來）時，牆後到 reset 之間任何請求都是 429：保溫不付費、不記帳，且**不得在牆內結束**（等待指令一結束就叫醒主控＝一次 429），一律延到 reset＋偏移才叫醒一次；監督（watch）不出事件；sessionctl 與 `check_pending_handoff` 的 Stop 推回全部靜音。快取於主控最後一筆 usage 後 60 分即冷，由 §4.5.4 F4 依時間判定。牆前的處置在 §4.2.3【v2.1.24 新增】額度牆預留閘，續航分派在 §4.5.11。與 R-4.5.7-1～3 的桌面通知不衝突（通知不耗額度）。

#### 4.5.8 哨兵武裝狀態漂移自癒（v2.1.7 新增）

**立案事實**：§4.5.6 R-4.5.6-6 已要求「已武裝」宣稱必須附排程器自報憑證，而 §4.5.6 修好的是
「武裝那一刻要有憑證」；本節修的是**武裝之後**——排程器裡的哨兵工作可能因系統重開機、
Windows 工作排程器的到期清理、或其他外部因素而在武裝之後**憑空消失**，本機的 armed stamp
標記檔卻不會跟著更新，於是「宣稱已武裝」與「排程器現查實況」之間出現漂移。立案證據＝本輪
現查 `python tools/session_resume_planner.py --pace` 時工具自己印出的警語：「🔴 哨兵活性：
armed stamp 說 `AutoSDD_Sentinel_<session>` 已武裝，排程器現查卻沒有這支工作 ⇒ 哨兵已死、
喚醒鏈斷線」——`sentinel_lifecycle.liveness_line()`（R95／ADR-XPLAT-004 §2.9 修3 的既有機制）
此前只在人手動執行 `--pace`／`--check` 時**出聲**，且只印警語、**不動作**，要求人手動重跑
`--arm-sentinel` 才能恢復，不符合「不需要人類介入」的自動化閉環要求（R-4.5.6-2 已定調：哨兵
自身的可用性即帳號級撞線情境的全部可用性，任何 fail-quiet 形態一律按 P0 處理——「武裝了卻
沒人發現已經死掉」正是這個形態的一種）。

**R-4.5.8-1（每次巡邏自我健檢）** 哨兵巡邏邏輯（`_sentinel_tick()`）於每次巡邏時，除既有
判準外，新增一項核對：比對「本機 armed stamp 宣稱的武裝狀態」（`sentinel_lifecycle.
arm_marker_path()`／狀態塊 `task_name`）與「排程器現查的實際狀態」（`sentinel_lifecycle.
sentinel_task_names()`——Windows 走 `Get-ScheduledTask`、macOS 走 `launchctl list`，同
R-4.5.6-6 的既有憑證判準）。純判準 `armed_but_missing(task, jobs)`：`jobs is None`（量不到）
與 `jobs` 不含 `task`（真漂移）必須分得開——量不到不得誤判成漂移（同本 repo 通篇「量不到 ≠
量到零」的紀律），只有後者才進入 R-4.5.8-2 的自癒動作。

**R-4.5.8-2（偵測到漂移即自動重新武裝）** 真的漂移時，直接呼叫既有的排程器介面
（`schedule_backend.select().arm(...)`，與 `--arm-sentinel`／`register_endurance()` 底層共用
同一支後端方法，不重新發明武裝流程）就地重新武裝，武裝的下次喚醒時刻沿用巡邏間隔
（`SENTINEL_INTERVAL_SECONDS`，同一般巡邏重排的既有邏輯）。已達終態（`state` 屬於
`sentinel_lifecycle.TERMINAL_STATES`）的哨兵不觸發自癒——那是正常下班，不是漂移。

**R-4.5.8-3（痕跡可分辨）** 自癒動作在稽核痕跡檔留一筆**與既有『巡邏／武裝／自癒（RELAY
版，R-4.5.6-4）／解除』互異**的事件名（`sentinel_armed_drift_healed`），比照 R-4.5.6-4c
的紀律：不同失效形態要能從痕跡分辨出來，不能只靠 `sentinel_decided` 多幾個稽核欄位（那一行
每次巡邏都會印，欄位增減不足以讓「這次巡邏發生過漂移」在痕跡上一眼可辨）。自癒失敗（例如
排程器本身不可用、`arm()` 回非零 rc）記在同一事件的 `armed_drift_healed=False` 欄位裡，
本節**不**額外定義一條「自癒失敗才升級叫人」的路徑——排程器完全不可用時，該情境已由
R-4.5.6-4b 的桌面級告警機制涵蓋（讀不出狀態塊、自癒不了才會走到那一層）。

**🔴 誠實劃界（結構性限制，不是待修 bug）**：本檢查依附在巡邏 tick 本身執行——若排程器裡的
哨兵工作被整條刪除、且**再也不會觸發下一次 tick**，本機制沒有任何辦法把它救回來（沒有事件源
可以叫醒一支已經不存在的排程，同鐵律六「任何停等都必須有一個會主動叫醒我的事件源」的反面：
一支已死的排程本身就不再是事件源）。它能治的是「工作還在（tick 因此被叫起），但 armed stamp
與現查不一致」這一類**可觀測**的漂移；真正「整條排程消失且永不再觸發」的最壞情境，仍要靠人
或 AutoClaude 在下一次主動介入時（例如手動 `--pace`）才會被發現——本節把「發現後怎麼辦」從
「要求人手動重跑 `--arm-sentinel`」降級為「大多數漂移情境下不需要人介入」，而不是宣稱涵蓋
排程器徹底消失且 tick 永不再被觸發的那個子情境（宣稱涵蓋會是一句結構上不成立的話，比沒有
這個功能更糟，同 `snapshot_fanout()` 對 `resumeFromRunId` 同 session only 那條既有紀律）。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 | 狀態 |
| :---- | :---- | :---- | :---- |
| C1 | armed stamp 存在且排程器現查確定不含該工作 ⇒ 自動重新武裝 | 單元測試（mock 排程器查詢結果）：`tools/tests/test_context_budget_guard.py::ArmedDriftSelfHealTest::test_armed_stamp_present_but_scheduler_shows_missing_self_heals` | 已實作 |
| C2 | 排程器現查確實還在 ⇒ 不觸發自癒（控制組） | 同上類別 `test_when_the_scheduler_still_shows_the_task_nothing_is_re_armed` | 已實作 |
| C3 | 排程器量不到（`None`）不得誤判成漂移 | 同上類別 `test_unmeasurable_scheduler_listing_is_not_mistaken_for_drift` | 已實作 |
| C4 | 自癒動作留下與既有事件名互異的痕跡 | 同 C1 測試方法內斷言 `sentinel_armed_drift_healed` 事件與既有家族不撞名 | 已實作 |

**🔴 施工狀態**：已實作。純判準 `armed_but_missing()` 落在 `tools/lib/sentinel_lifecycle.py`；
自癒動作本體（`_heal_armed_drift()`）與痕跡寫入（`_append_trace()`）落在
`tools/lib/quota_escalation.py`，由同檔的 `patrol_housekeeping()` 於每次巡邏 tick 呼叫（接線
方式同 §4.5.7）。C1~C4 四支驗收判準全數綠燈，回歸鎖見上表。

#### 4.5.9 髒污工作樹的存檔救援序列（v2.1.8 修憲；標的＝§8-8）

**原條文（§8-8）**：`Worktree 有未提交變更且無法提交` ⇒ 依序嘗試
`commit --no-verify` → `git stash` → 產生 patch 檔存入 checkpoints 目錄；三者皆失敗 →
標記 `DIRTY_UNSAVED`。

**衝突事實**：前兩步被本 repo 憲法**直接禁止**，不是「不建議」：

| 原步驟 | 禁令出處（逐字可查） | 為什麼禁令是對的（不是形式主義） |
| :---- | :---- | :---- |
| `commit --no-verify` | 根 CLAUDE.md〈可重啟點四條件〉第 3 條把 `--no-verify` 逐字列為任務書必寫的**禁止事項** | pre-commit 閘門是「這份變更還沒過品質閘」的**唯一**告知管道；繞過它會把半套工作寫成一個外觀已驗證的 commit，而下一輪讀者無從分辨 |
| `git stash` | 鐵律五 PreToolUse 機械阻斷 stash **全族**（裸 `stash`＝push／`push`／`pop`／`apply`／`drop`／`clear`／`save`），機械物＝`.claude/hooks/block_destructive_git.py` | 立案＝多包並行**共用工作樹**上的真實事故。`stash` 會把變更從工作樹**移走**——對一個無人看管的凍結流程，那正是最壞的失敗形態：變更消失且沒有人知道 |

> 🔴 **不得用「`git stash create` 是放行的」來繞過**：那一支放行是因為它**不動工作樹**
> （產出一個 dangling commit 物件），本就是〈可重啟點四條件〉第 1 條指定的**互動情境**
> 保全手法（且必須配 `git tag` 才有 ref 指著它、否則 `gc` 可回收）。它不是本節要的東西：
> 本節要的是「**存檔了沒**」這個問題可以靠讀一個檔回答，而 object database 裡的
> dangling commit 回答不了它。

**裁決（理想版）：救援序列只有一個動作（產生 patch，不動工作樹），但它的母體有兩段
（tracked 變更 ∪ untracked 新檔——v2.1.9 補上後者）；第三步升級為「寫完必須讀回來驗」。**

**R-4.5.9-1（單步救援，且不得改動工作樹）** 救援序列＝把**兩段**輸出依序落盤成**同一份**
patch 檔（順序是規範性的：① 在前，② 在後）：

```
① tracked 變更（相對 R-4.5.9-2 記錄的那個 HEAD）：
     git -C <wt> diff HEAD --binary --no-color
② untracked 新檔（逐檔，NUL 分隔以承受含空白／非 ASCII 的檔名）：
     git -C <wt> ls-files --others --exclude-standard -z
       ⇒ 對每一個 <path>：
     git -C <wt> diff --no-index --binary --no-color -- /dev/null <path>
```

序列中**不得**出現任何會改動工作樹或索引的 git 動詞（`add`／`commit`／`stash`
（`create` 除外）／`checkout`／`restore`／`reset --hard|--merge|--keep`／`clean`／
`switch -f`），也**不得**出現 `--no-verify`。救援跑完後 `git -C <wt> status --porcelain`
必須逐字不變。

🔴 **② 是 v2.1.9 補上的缺口，不是原設計的一部分。缺它會產生「四道斷言全綠、而全新工作被
靜默丟掉」**——本輪否決權複審立案，當回合以合成 worktree 實測逐字：

| 步驟 | 實測輸出（逐字） |
| :---- | :---- |
| 工作樹狀態 | `git status --porcelain` ⇒ ` M tracked.txt` ／ `?? brand_new.py` |
| 只跑 ① | `patch bytes = 135`（非空）；`grep -c 'brand_new' rescue.patch` ⇒ **`0`**（`grep rc=1`） |
| 四道斷言 | (a) SHA-256 相等 ✅　(b) 位元組數相等 ✅　(c) `n_written > 0` ✅　第二道語意閘 ✅ |
| ⇒ 結論 | **「已驗證存檔成功」與「`brand_new.py` 被靜默丟掉」外觀完全相同** |
| 補上 ② | patch `1283`→（排除自我遞迴後）覆蓋兩者，`grep -c 'brand_new'` ⇒ **`4`**，且 `status --porcelain` 前後字串**相等** |

`git diff HEAD` 的射程**結構上**只有 index 與 HEAD 認識的路徑；untracked 正是 index 不認識
的那一半 ⇒ 這不是參數調得不對，是**母體少了一半**。而「全新的檔」恰好是最貴的那一半：
tracked 變更在 HEAD 裡至少還留著一個祖先版本，untracked 新檔一丟就是歸零。

🔴 **為什麼修法不是「把 `add` 從禁用動詞裡放出來」**（原禁令的理由要先讀懂，再談新修法）：
`git add` 改動**索引**，`git status --porcelain` 的第一欄會從 `??` 變成 `A ` ⇒ 直接違反本條
最後一句。禁令守的不是「別寫 add 這三個字」，是**救援不得改變下一個讀者看到的工作樹狀態**
——一個無人看管的凍結流程把檔案 stage 起來就走，下一輪的人會看到一棵「有人動過但沒說為
什麼」的樹，而 pre-commit 閘門對已 stage 與未 stage 的內容行為並不相同。
`git diff --no-index` 把兩個路徑當**檔案系統上的兩份檔**比：一個 git 物件都不寫、索引一個
位元組都不動 ⇒ 同時滿足「覆蓋 untracked」與「工作樹逐字不變」兩個約束。
同理 `git stash create -u` 仍被明文擋掉，理由是**兩個**而非一個：`-u` 那一支**會**把
untracked 檔從工作樹移走（那正是 `stash` 全族被機械阻斷的立案理由本身），且它的產物住
object database ⇒ 回答不了本節唯一要能回答的那個問題「存檔了沒，可以靠讀一個檔知道嗎」。

🔴 **② 的自我遞迴必須被排除，而排除它的東西是既有不變式、不是新規則**：patch 檔落在
`AUTOCLAUDE_CHECKPOINT_DIR`（出廠 `.autoclaude/checkpoints`，位置在 repo 內）⇒ 若
`.autoclaude/` 不在 `.gitignore`，它自己會被 ② 列舉到（把自己抄進自己），且
`status --porcelain` 會多一行而違反本條。§6.1 不變式 9 已逐字要求「`.autoclaude/` 已在
`.gitignore`」，`--exclude-standard` 於是結構上跳過它。當回合兩種姿態各實測一次：
**未** ignore ⇒ `status verbatim unchanged? NO` 且 patch 內含自己（`1283` bytes，含
`rescue.patch`／`rescue2.patch` 兩段自我抄錄）；**已** ignore ⇒
`status verbatim unchanged? YES`、`grep -c 'dirty.patch'` 自身檔名為 **`0`**。
⇒ **規範性要求**：本條的整合測試必須把「`.autoclaude/`（或當次 `AUTOCLAUDE_CHECKPOINT_DIR`
的頂層目錄）落在 `--exclude-standard` 的排除面內」當**前置斷言顯式驗一次**，不得只依賴
§6.1 在別處驗過——那條不變式若失效，本條的失效形態是靜默的（patch 照樣非空、斷言照樣全綠）。

**R-4.5.9-2（落地路徑與檔名）** patch 檔落在 `AUTOCLAUDE_CHECKPOINT_DIR`（§6 出廠值
`.autoclaude/checkpoints`），檔名 `dirty-<agent_id>-<offset-aware ISO8601 basic>-<short_sha>.patch`，
同目錄再寫一份同名 `.sha256` 側檔。

🔴 **`short_sha` 是哪一個 commit：`git -C <wt> rev-parse --short HEAD`，且必須在跑 ①
之前取、之後不再重取**（v2.1.9 寫死；此前規格未指名，而它決定第二道閘的成敗）。

- **為什麼必須是那一個**：① 產出的 hunk 是**相對該 HEAD** 的 diff。第二道語意閘問的正是
  「這份 patch 套不套得回它宣稱的基準」⇒ 基準寫錯，閘門測的就是另一個問題。當回合實測：
  同一份 patch 對正確 HEAD 的臨時索引 `apply --check --cached` ⇒ **rc=0**；救援後多做一個
  commit 讓 HEAD 前進一格再測同一份 patch ⇒ **rc=1**（逐字 `error: patch failed: staged.txt:1`／
  `error: tracked.txt: patch does not apply`）。
- **不是 integration 分支的 SHA**：救援發生在 agent 自己的 worktree，`integration` 可能早已
  前進；用它命名會讓檔名指向一個這份 patch 從來沒有對齊過的基準。
- **HEAD 在救援之後會動**（§6.2 R-6.2-1 的重排、§4.4.2 的 `--ff-only` 併入都會動它）⇒
  檔名裡那個值是**寫入當下的事實快照**，這正是它有價值的原因：人在下一輪拿到這份 patch
  時，唯一能靠它回答「該對著哪一棵樹套」的東西就是檔名裡的那七個字元。
- **同一個值必須同時進 state.json**（R-4.5.9-4 的四個可重驗值旁），理由是檔名可能被人重
  命名而 state.json 不會 ⇒ 兩處相等本身就是一道可查的斷言。

- **為什麼沿用 checkpoint 目錄**：§6 設定區塊 12 已把它定義為狀態持久化的家，§10 升級程序
  也已把備份寫在那裡 ⇒ 沿用既有的家，不新開一層。
- **為什麼帶時間戳、不覆寫**：救援可能連續發生（同一個 worktree 在兩次 reset 視窗各髒一
  次），覆寫等於把上一次救援**靜默**丟掉。
- **時間戳必須帶 offset**：鐵律三已有機械物 `tools/tests/test_platform_neutral_paths.py::
  TestNaiveLocalTimestampsAreNotPersisted`——naive 本地時間戳跨 DST 相減完全靜默。
- **不覆寫也是繞開一個平台事實**：`os.replace` 在 Windows 上覆寫「被別人開著」的目的檔
  會 WinError 5（鐵律三該列機械物＝`TestDirEntryPrimitivesAreAccountedFor`）。

**R-4.5.9-3（checksum 演算法＝SHA-256，且驗證必須是「重新開檔讀回」）**

- **演算法選 SHA-256**：§7 的 `checksum_sha256` 已是本文件既有的完整性欄位；同一份規格裡
  不該有第二種完整性演算法（讀者要判「這個 checksum 是什麼」就得猜）。`hashlib` 內建、
  跨平台一致，且對「寫一半」與「寫壞」兩種形態同樣敏感。
- **為什麼不用檔案大小**：磁碟滿的典型形態是最後一個 block 寫不進去；patch 恰好在 block
  邊界結束時，大小看起來是對的。
- **為什麼語意閘不能取代它（但要當第二道）**：語意閘驗的是「這個 patch 套不套得回它宣稱
  的基準」——那是另一個問題，而完整性是寫入當下就該定案的性質。兩者不互相取代：SHA-256
  是第一道（磁碟完整性），語意閘是第二道（語意可用性），**兩道都必須過**才算救援成功。
- 🔴 **第二道閘的形態必須寫死，因為天真寫法「`git -C <wt> apply --check <patch>`」在本節
  唯一會被跑到的情境下結構上恆紅**（v2.1.9 訂正；當回合實測）。救援發生時工作樹**定義上
  是髒的**——那些變更已經在樹上，再套一次當然衝突。實測逐字：

  | 形態 | index == HEAD | 有 staged 變更（index ≠ HEAD） | 判決 |
  | :---- | :---- | :---- | :---- |
  | 在髒工作樹上 `apply --check <p>` | **rc=1**（`error: brand_new.py: already exists in working directory`） | **rc=1** | ❌ 結構上恆紅，無鑑別力 |
  | `apply --check --cached <p>`（吃真索引） | rc=0 | **rc=1**（`error: patch failed: staged.txt:1`） | ❌ ① 是對 HEAD 的 diff，不是對索引 |
  | `apply --check --cached --3way <p>` | rc=0 | rc=0（逐字 `Applied patch to 'staged.txt' cleanly.`） | ❌ **禁用**：`--3way` 會把「套不上」fuzz 成綠 |
  | **臨時索引 read-tree 到記錄的 HEAD，再 `--check --cached`** | rc=0 | **rc=0** | ✅ 唯一形態 |

  ⇒ **規範性形態**（`<idx>` 為 checkpoint 目錄下的臨時索引檔，用完刪除）：

```
GIT_INDEX_FILE=<idx> git -C <wt> read-tree <R-4.5.9-2 記錄的 short_sha>
GIT_INDEX_FILE=<idx> git -C <wt> apply --check --cached <patch>
```

  - **它為什麼不動工作樹**：`--check` 從不寫入；`--cached` 只碰索引，而 `GIT_INDEX_FILE`
    把「索引」換成一個一次性檔案 ⇒ 真索引與工作樹皆零改動。當回合實測：跑完後
    `real status verbatim unchanged? YES`，且真索引裡原本 staged 的檔仍 staged
    （`git diff --cached --name-only` ⇒ `staged.txt`）。
  - 🔴 **判準是 `rc == 0`，不是「`rc == 1` 才算失敗」**：截半的 patch（磁碟滿的典型形態）
    實測回 **rc=128**（`error: patch with only garbage at line 10`）。寫成 `rc == 1` 的實作
    會把 128 當成通過。
  - **誠實劃界（這一道的盲區，也是 SHA-256 必須留在第一道的理由）**：new-file hunk 不需要
    context 就能套 ⇒ 只損壞 untracked 那一段的內容時本閘實測回 **rc=0**。它守得住的是
    tracked context 損壞（實測 rc=1）與基準錯（實測 rc=1）。

- **驗證程序（順序是規範性的）**：

```
0. 取基準：base_sha = git -C <wt> rev-parse --short HEAD      # R-4.5.9-2；之後不再重取
   取母體：tracked  = git -C <wt> diff HEAD --name-only
           untracked = git -C <wt> ls-files --others --exclude-standard -z
   expected_paths = tracked ∪ untracked                       # 🔴 聯集，不是只有 tracked
1. 寫 patch：tmp 檔 → flush() → os.fsync(fd) → close() → os.replace(tmp, final)
             （原子換名，同 §4.5.1 步驟 4 的既有紀律）；記下寫入位元組數 n_written
2. 寫 .sha256 側檔（同樣 fsync + replace）
3. 🔴 重新開檔讀回 final（**不得**複用寫入時的 buffer／記憶體內容——那樣驗的是記憶體
   不是磁碟，而磁碟才是這一條要治的東西），逐塊算 SHA-256
4. 四個斷言全過才算成功（(a)~(c) 的母體是磁碟，(d) 的母體是 expected_paths）：
   (a) 讀回的 SHA-256 == 側檔內容
   (b) 讀回位元組數 == n_written
   (c) n_written > 0                      # 空檔 vs 空檔的 SHA-256 會一致 ⇒ 第一個漏洞
   (d) 🔴 覆蓋率：expected_paths 的**每一個**路徑，都必須在讀回的 patch 內容裡出現於
       某一段 `diff --git a/<X> b/<Y>` 標頭的 **X 或 Y 任一側**；缺任何一個即失敗。
       這一格是 v2.1.9 補的第二個漏洞——(a)(b)(c) 全部只問「磁碟上那份檔完不完整」，
       沒有一格問「它裝的東西夠不夠」。母體來自步驟 0 的**列舉**而不是 patch 自己，
       否則就是拿答案去對答案。
5. 第二道語意閘（形態見上表；失敗的處置同驗證失敗），跑完刪除 <idx>
```
🔴 **(d) 為什麼是「X 或 Y 任一側」而不是 `a/<path> b/<path>`（v2.1.9；當回合實測，寫死以免
假紅把整條判準關掉）**：git 對**改名**產生的標頭兩側路徑**不同**，而 `--name-only` 只報新名。
合成 worktree 實測（同時含改名／刪除／修改／untracked 四種）逐字：

```
git status --porcelain           ⇒   D del.txt /  M keep.txt / R  ren.txt -> renamed.txt / ?? brand.py
git diff HEAD --name-only        ⇒  del.txt / keep.txt / renamed.txt          ← 只有新名
實際產生的標頭                    ⇒  diff --git a/del.txt b/del.txt
                                     diff --git a/keep.txt b/keep.txt
                                     diff --git a/ren.txt b/renamed.txt        ← 兩側不同名
                                     diff --git a/brand.py b/brand.py
```

⇒ 寫成 `a/<path> b/<path>` 的實作會對 `renamed.txt` 判**失敗**，而那是一次**假紅**：patch
其實完整涵蓋了它。假紅的下場本 repo 已有判例（擋到讓人無法工作的守衛會被整個關掉，比沒有
守衛更糟）⇒ 這一格必須是判準本文的一部分。
🔴 **反向也要有一格控制組**：真的少一個路徑時 (d) 必須紅——否則「兩側任一」放寬到最後會
變成「只要 patch 非空就算涵蓋」。

**R-4.5.9-4（驗證失敗的狀態轉移：fail-loud，且絕不 fail-open）**

- 進入條件改寫：由原文的「三者皆失敗」改為「**驗證失敗**」（含 R-4.5.9-3 任一斷言不成立）
  即進入既有終態 `DIRTY_UNSAVED`（狀態名沿用，不改編號骨架）。
- `DIRTY_UNSAVED` 的語意收緊為三件事**同時**成立：
  1. state.json 內明確警示，且必須帶可重驗的四個值：patch 路徑、期望 checksum、實測
     checksum、位元組數（寫入時 vs 讀回時）。只寫「救援失敗」等於把下一輪的診斷成本
     推給人。
  2. **禁止自動喚醒**（需人工確認；沿用原條文）。
  3. 走 §4.5.7 R-4.5.7-3 的桌面通知通道 **loud 一次**。🔴 原條文只要求「在 state.json 中
     明確警示」——state.json **沒有讀者會主動去看它**，那是 fail-quiet，而本節整段修憲的
     出發點正是「patch 寫下去了沒人驗它讀不讀得回來」這種靜默。
- 🔴 **重試不得無上限**：磁碟滿是最可能的成因，每一次重試再吃一份空間。上限
  `DIRTY_SAVE_RETRIES`（建議 1 次重試），且第二次寫入**之前**必須先跑一次 §6.2 R-6.2-3 的
  可用空間檢查；仍失敗即終態。
- 🔴 **絕不 fail-open**：驗證失敗時**不得**繼續轉入 `WAITING_RESET`／`LONG_HIBERNATE`。
  那兩個狀態的語意是「工作已保全，可以安全睡」，而此刻工作沒有保全。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| D1 | 救援序列不含任何改動工作樹的 git 動詞、不含 `--no-verify`、不含 `git stash create -u`、不含 `--3way`；救援後 `git status --porcelain` 逐字不變 | 靜態詞彙掃描（判準形態同 `.claude/hooks/block_destructive_git.py`）＋ 對真 worktree 的整合測試（前後兩次 `status --porcelain` 字串相等）。🔴 整合測試的工作樹**必須同時含 tracked 變更與 untracked 新檔**——只有 tracked 的樹讓 D8 結構上跑不到 |
| D2 | patch 落在 `AUTOCLAUDE_CHECKPOINT_DIR`、檔名時間戳帶 offset、連續兩次救援產出**兩個**檔 | 整合測試（連跑兩次，斷言檔數 == 2） |
| D3 | **驗證真的重新開檔**：寫入後把檔案截半（模擬磁碟滿）⇒ 必須判失敗 | 單元測試 ＋ **紅綠自證**：把驗證改成「用寫入時的 buffer 算」必須讓本測試轉綠 ⇒ 該對照組是本條的鑑別力憑證，不可省 |
| D4 | 驗證失敗 ⇒ 狀態 `DIRTY_UNSAVED`、`resume` 被拒、桌面通知恰好發生一次、state.json 帶齊四個可重驗值 | 單元測試。**控制組**：驗證成功 ⇒ 狀態為 `WAITING_RESET`／`LONG_HIBERNATE` 且**無**通知 |
| D5 | 0 bytes patch 不得被判成救援成功 | 單元測試（空 diff 的路徑本就不該進救援；若進了，(c) 斷言必須擋下） |
| D5b | patch **非空但內容不足** 也不得被判成救援成功 | 單元測試。(c) 只問「有沒有位元組」，D8 才問「裝的東西夠不夠」；本列是兩者之間那道界線的守衛：注入「① 有輸出、② 為空」⇒ 必須失敗 |
| D6 | 重試上限：注入永久失敗 ⇒ 寫入嘗試次數 ≤ `DIRTY_SAVE_RETRIES + 1`，且不進入無限迴圈 | 單元測試（計數注入）。理由掛鐵律六：等待／重試機制自己靜默壞掉 ⇒ 無做工空轉 |
| D7 | 第二道語意閘走**臨時索引 read-tree 到 R-4.5.9-2 記錄的 base_sha ＋ `apply --check --cached`**，判準為 `rc == 0`，且失敗處置與驗證失敗相同 | 整合測試（構造一個 checksum 正確但套不回 base_sha 的 patch ⇒ 實測 rc=1）＋ 三道形態控制組，每一道都必須紅：(i) 改成在髒工作樹上裸跑 `apply --check`（實測 rc=1，恆紅＝無鑑別力）；(ii) 改成吃真索引的 `--cached`（有 staged 變更時實測 rc=1，假紅）；(iii) 加上 `--3way`（實測把套不上 fuzz 成 rc=0，假綠）。🔴 另需一格斷言真索引與 `status --porcelain` 跑完後皆未變 |
| D8 | 🔴 **救援的母體是「tracked 變更 ∪ untracked 新檔」**：在**同時**含 tracked 變更與 untracked 新檔的髒工作樹上跑救援，patch 內容必須涵蓋**該 untracked 新檔** | 整合測試：`?? brand_new.py` 存在 ⇒ 讀回的 patch 內必須有 `diff --git a/brand_new.py b/brand_new.py`。**🔴 紅綠自證（本列的鑑別力憑證，不可省）＝把實作退回「維持現行 `git diff HEAD` 單一來源」必須讓 D8 轉紅**；退不紅就表示本測試沒有在測它宣稱要測的東西。立案實測：單一來源下 patch `135` bytes 非空、四道斷言全綠、`grep -c 'brand_new'` ⇒ `0` |
| D8b | (d) 的路徑比對是**兩側任一**，不是 `a/<p> b/<p>` | 整合測試：工作樹同時含改名／刪除／修改／untracked 四種（實測標頭 `diff --git a/ren.txt b/renamed.txt` 兩側不同名，而 `--name-only` 只報 `renamed.txt`）⇒ 寫成兩側同名的實作必須紅（假紅示範），寫成兩側任一的必須綠。**反向控制組**：真的抽掉一個路徑時 (d) 仍必須紅 |
| D9 | patch 檔自己不得被列舉進自己（自我遞迴） | 整合測試：把 `AUTOCLAUDE_CHECKPOINT_DIR` 的頂層目錄從 `.gitignore` 移除 ⇒ 必須紅（實測：`status` 前後不相等，且 patch 內含自身檔名）；在 `.gitignore` 內 ⇒ 綠（實測 `grep -c` 自身檔名 `0`）。前置斷言見 R-4.5.9-1 末段 |

#### 4.5.10 醒來確認額度是否已恢復（v2.1.8 修憲；標的＝§8-2）

**原條文（§8-2／§4.5.3 步驟 2）**：醒來後確認 `U5h < RESET_CONFIRM_PERCENT`；未達則退避
重試（`30s→300s`，最多 10 次），仍未達則延長等待並告警。

**兩端都不是理想（兩個失效方向各自具名）**：

| 形態 | 為什麼會壞 | 出處 |
| :---- | :---- | :---- |
| 固定級距 `30s→300s ×10` | **是在猜 reset 時刻** ⇒ 會醒在錯的時間，白燒一個額度視窗；而且「猜出來的排程照樣拿得到 `NextRunTime`」＝取證規則全綠的假綠 | 本 repo 已立案「reset 時刻是滾動視窗，只能觀測不能算」（ADR-XPLAT-004 §2.1；分佈現查 `python tools/probe/reset_window_distribution.py`）。現行實作對此已有具名鎖 `tools/tests/test_context_budget_guard.py::SentinelDecisionTest::test_an_unparseable_reset_refuses_to_guess`，逐字要求 `escalate` 且理由含「拒絕用猜的」 |
| 現行實作的另一端「解不出就硬停不猜」 | 方向對，但終點是**永眠**：伺服器永遠不報時刻就永遠不醒 | 同上鎖的四分支：解不出 ⇒ `escalate`（叫人）。叫人本身沒錯，但它把「等一個零成本事件源」也一起排除了 |
| 原條文的終點「延長等待並告警」 | 沒定義延長多久、也**沒有任何事件源會叫醒它** ⇒ 直接違反鐵律六（除「等額度 reset」與「等人介入」，任何停等都必須有一個會主動叫醒我的事件源） | 根 CLAUDE.md 鐵律六 |

**裁決（理想版）：永不在錯誤時刻喚醒，也永不無限期沉睡。觀測優先；解不出時不是終止，
而是掛回零成本巡邏由它兜底重試。**

**🔴 本節在改什麼：具名標的、既有常數、以及必然轉紅的既有鎖（v2.1.9 補；此前全 PRD
對這三個名字零命中，等於在無記錄的情況下推翻三支既有機械鎖與兩個既有常數）**

| 面 | 座標（機械現查得到） | 現況逐字 |
| :---- | :---- | :---- |
| 本節真正在改寫的**判定函式** | `tools/session_resume_planner.py::tick_plan(state, verdict, now)` | 純函式，回 `{action, reason, at, state}`；`action ∈ {resume, rearm, stop}`（AST 實查三個相異值）。docstring 逐字「探測完之後**該做什麼**的唯一判定……整條續航鏈的大腦」 |
| 既有常數 ①（探測次數上限） | 同檔 `MAX_PROBE_ATTEMPTS`（實查 **5**） | 檔內 WHY 逐字自陳「**這個數字是挑的、不是量出來的**」，並記載上界估算 `5 × 一次探測（31,847 tokens／$0.0176）≈ 16 萬 tokens` |
| 既有常數 ②（暫時性錯誤重排間隔） | 同檔 `TRANSIENT_RETRY_SECONDS`（實查 **300**） | 註解逐字「不計入 `MAX_PROBE_ATTEMPTS`——壞的是別的東西，不是額度」 |

**三支既有鎖逐一登記（皆住 `tools/tests/test_context_budget_guard.py::TickDecisionTest`）**：

| 鎖（全名） | 它**現在**斷言什麼 | 新條文下**該**斷言什麼 | 為什麼改是對的 |
| :---- | :---- | :---- | :---- |
| `test_still_closed_without_a_parseable_reset_refuses_to_guess` | `action == "stop"`，且 `reason` 含「拒絕」 | `action ==` R-4.5.10-4 的**新事件名**（掛回巡邏），`state` **不得**為 `abandoned`；而 `reason` 仍必須含「拒絕」族措辭 | 這支鎖同時鎖住**兩件**事，而只有一件是對的：「拒絕用猜的」是本 repo 憲法（reset 只能觀測不能算）⇒ **必須原封不動保留**；「所以只能死」是它自己多出來的結論——`stop`／`abandoned` 的代價是永眠（伺服器永遠不報時刻就永遠不醒）。改後兩件事分離：不猜（保留）＋不死（改）。🔴 因此本鎖**不得整支刪掉**，只准改那一個 assert；刪掉它就把「不猜」一起丟了 |
| `test_the_attempt_cap_actually_stops` | 在 `attempts == MAX_PROBE_ATTEMPTS - 1` 時 `action == "stop"` 且 `state == "abandoned"` | 同一輸入下 `action ==` 新事件名、`state != "abandoned"`，**並新增**一格斷言：該路徑此後**不得再產生任何付費探測**（`action != "rearm"`，即不再排一次會花 token 的醒） | 上限的 WHY 逐字是「沒有硬上限的重排會在額度最緊的時候持續燒」——它要保護的是**不要再燒**，不是**要死掉**。掛回巡邏的成本結構恰好滿足它：巡邏只讀逐字稿 ＋ 一次 `stat`，**零 token** ⇒ 上限的目的達成、而永眠這個副作用消失。新增的那格斷言是把「不再燒」變成可查的，否則改完之後沒有人守得住原本那個目的 |
| `test_transient_retries_without_spending_an_attempt` | `action == "rearm"`，且 `at − now == TRANSIENT_RETRY_SECONDS`（＝**300s**） | **一字不改，繼續綠** | 🔴 這一支是三支裡唯一**不該**改的，而不改的理由必須寫下來，否則實作者會照 R-4.5.10-1 的「≤ 90s」把 300 砍掉：**兩個數字量的不是同一段時間**。`TRANSIENT_RETRY_SECONDS` 是**跨醒來**的重排間隔（一次 `schtasks`／`launchctl` 觸發＝一次行程 spawn），而 R-4.5.10-1 的「≤ 3 次／≤ 90s」是**單次醒來之內**的行程內重量。把跨醒來間隔壓到 90s 等於每 90 秒 spawn 一個行程去問同一件事——那正是「掛回零成本巡邏」要取代的東西。⇒ R-4.5.10-1 的射程已同步收窄成「行程內」（見下條），兩者於是不再互相矛盾 |

> 🔴 **登記這件事本身是規範性的**：以上三個座標與兩個常數必須在實作 PR 的描述裡逐一
> 對帳。理由是本節此前的失效形態——條文推翻了鎖，而鎖的名字一次都沒出現在條文裡 ⇒
> 實作者改鎖時無從分辨「這支鎖過期了」與「我改壞了」。

**R-4.5.10-1（觀測優先；固定級距只准治「這一次量測失敗」）** 醒來後先重新觀測。確認
`U5h < RESET_CONFIRM_PERCENT` ⇒ 走 §4.5.3 步驟 3。未確認時**不得**用固定級距重試 10 次
然後放棄。full-jitter 退避保留，但**降級**為單一觀測動作的重試（治的是取數端點瞬時
5xx 這種東西）：上限 3 次、總時長 ≤ 90s。

> 🔴 【v2.1.17 註記】C2｜此處「確認 `U5h < RESET_CONFIRM_PERCENT`」以實作的端點新鮮且每軸 <100% 為準（全文見 §4.5.3 同項註記）。

🔴 **這條「≤ 3 次／≤ 90s」的射程只有「同一次醒來的行程內」**（v2.1.9 收窄；不收窄的話
它會與既有常數 `TRANSIENT_RETRY_SECONDS`＝300 直接衝突，而該常數量的是**跨醒來**的重排
間隔）。兩層各自的家與判準：

| 層 | 家 | 值 | 判準 |
| :---- | :---- | :---- | :---- |
| 行程內重量（本條） | 實作本節時新增 | ≤ 3 次、總時長 ≤ 90s | E1 |
| 跨醒來重排（既有） | `tools/session_resume_planner.py::TRANSIENT_RETRY_SECONDS` | 現值現查（實查 300） | 既有鎖 `test_transient_retries_without_spending_an_attempt` 繼續綠 |

⇒ 實作時**不得**把兩層折成一個數字。折起來的失效方向是可預測的：取 90s 會讓跨醒來重排
變成每 90 秒一次行程 spawn；取 300s 會讓「端點瞬時 5xx」這種該立刻再量一次的事白等五分鐘。

> 🔴 這兩件事此前混在同一個退避階梯裡，是本節要拆開的東西：「這一次量測失敗」與
> 「reset 還沒到」的正確處置完全不同——前者該立刻再量一次，後者該去等一個事件。

**R-4.5.10-2（解不出 ⇒ 掛回零成本巡邏，不是終止）** 確認不了 reset（量不到、或量到但仍
高於 `RESET_CONFIRM_PERCENT`、或訊息裡解不出時刻）時，狀態**不轉終態**，而是掛回既有的
零成本巡邏：

- **掛點（指名真實存在的東西，不得寫成抽象的「排程機制」）**：
  `python tools/session_resume_planner.py --arm-sentinel`（SessionStart 已自動武裝；本條是
  「確認失敗」這條路徑上的**再**武裝）。它註冊的是 Windows `schtasks`／macOS `launchctl`
  排程；巡邏本體＝`tools/session_resume_planner.py::_sentinel_tick()` →
  `tools/lib/quota_escalation.py::patrol_housekeeping()`；四分支判定＝同檔
  `sentinel_decide()`；痕跡與憑證紀律沿用 §4.5.6 R-4.5.6-6。
- **為什麼「掛回巡邏」不是換一種等待**：巡邏**只讀逐字稿 ＋ 一次 `stat`，零 token**——
  `SENTINEL_INTERVAL_SECONDS` 上方的既有 WHY 逐字如此，並記載「這一側沒有需要權衡的
  東西」。⇒ 它可以無限期掛著，而固定級距不能（每一次醒來都是一次真的探測成本）。
- **巡邏偵測到新的可觀測 reset 時刻** ⇒ 自動轉續航排程（`arm_reset` 分支），回到
  R-4.5.10-1 的確認流程。這就是「兜底重試」的全部機制，不新增第二套。
- 🔴 **兩個例外必須繼續走 `escalate`（叫人），不得掛回巡邏**：
  1. 月度支出上限（SSOT＝`tools/lib/quota_limits.py::LIMIT_SPEND`，hook 側為再匯出）——等到
     天荒地老都不會回來，只有人去提額。既有鎖
     `test_a_spend_limit_escalates_instead_of_waiting` 不得因本節而鬆掉。
  2. 逐字稿判定「工作已結束」（自我解除門檻成立，見 R-4.5.10-3）——那是正常下班。

**R-4.5.10-3（兩個常數只登記方向與導出關係，數值不進本 PRD）**

- **巡邏間隔的上界是導出的，不是選的**：間隔決定「reset 之後最壞多久才會有人動作」
  ⇒ **只准調小**。家＝`tools/session_resume_planner.py::SENTINEL_INTERVAL_SECONDS`；方向鎖＝
  `tools/tests/test_context_budget_guard.py::SentinelDecisionTest::
  test_the_patrol_interval_bounds_the_post_reset_dead_time`（該測試並明文禁止改成 50 分鐘
  ——那個數字是 `ScheduleWakeup` 的 `delaySeconds` 上限外溢出來的，`schtasks` 沒有那個
  上限）。
  - 🔴 **已被證偽、不得再引用的舊說法**：「間隔小於最短觀測窗」。R80 以全庫 1,433 支逐字稿
    重量得最短窗 **0.5 分鐘** ⇒ 該宣稱字面不成立。窗比間隔短時走的是 `probe` 分支，
    **代價是一次探測，不是失效**。
- **自我解除門檻必須大於一個完整的額度視窗**：等額度那段期間逐字稿本來就不會更新，門檻
  若短於視窗，哨兵會在最需要它的時候把自己拆掉。家＝同檔 `SENTINEL_IDLE_SECONDS`；
  方向鎖＝同檔 `test_the_idle_threshold_outlives_a_whole_quota_window`。
- 🔴 **為什麼 PRD 只登記方向**：把數字複寫進來會製造第二個家。本文件已有同型判例——
  §4.5.7 R-4.5.7-1 逐字寫「不寫死於本 PRD」。

**R-4.5.10-4（「掛回巡邏」與「終止」在痕跡上必須可分辨）**

痕跡兩處、壽命不同（既有事實，照抄不重新發明）：事件檔 `autosdd_resume_log_*.jsonl` 住
系統暫存（重開機即消失 ⇒「查不到」≠「沒發生」）；分支／等待痕跡落
`tools/lib/endurance_env.py::trace_dir()`（出廠 `~/.autosdd/traces`，逃生口
`AUTOSDD_TRACE_DIR`，唯讀時退回暫存）。

規範性要求：三種結局各有**互異的事件名**，且「沒觸發＝檔不長大」這個可偵測性不得被破壞。

| 結局 | 事件名要求 | 何時出現 |
| :---- | :---- | :---- |
| 掛回巡邏（本節新增） | 必須與 `sentinel_decide()` 既有的**五**個分支名（`arm_reset`／`disarm`／`escalate`／`patrol`／**`probe`**）**都不同**——它是「確認失敗但刻意不終止」，那五個名字沒有一個表達這件事 | R-4.5.10-2 主路 |
| 終止（`disarm`） | 沿用 | 僅自我解除門檻成立時 |
| 叫人（`escalate`） | 沿用 | 僅 R-4.5.10-2 那兩個例外 |

🔴 **禁止用「同一個事件名 ＋ 一個布林欄位」表達這三者**。理由沿用 §4.5.8 R-4.5.8-3 的逐字
紀律：`sentinel_decided` 那一行每次巡邏都會印，欄位增減不足以讓「這次是確認失敗掛回去」
在痕跡上一眼可辨。

🔴 **既有分支到底有幾個：五個，不是四個**（v2.1.9 訂正；當回合對
`tools/session_resume_planner.py::sentinel_decide()` 做 AST 實查，取所有 `action` 字面）：

```
sentinel_decide actions = ['disarm', 'probe', 'patrol', 'escalate', 'escalate', 'arm_reset']
distinct = ['arm_reset', 'disarm', 'escalate', 'patrol', 'probe']   count = 5
```

- **缺的那一個是 `probe`**：`reset_at` 已過（`at <= now`）時走它，逐字理由「花一次探測確認
  額度回來了沒」。它是五個分支裡**唯一會花錢**的那一個 ⇒ 恰好是最不能與「掛回零成本巡邏」
  撞名的一個。
- **為什麼原條文寫「四」不是筆誤而是有代價的**：本節 R-4.5.10-3 自己就引用了 `probe`
  （「窗比間隔短時走的是 `probe` 分支」）⇒ 節內自相矛盾。而 E5 的判準是「名稱集合互斥」：
  實作者把新事件命名為 `probe` 會**通過 E5**，卻與既有分支撞名——正好摧毀本條唯一要保護的
  「痕跡上一眼可辨」。判準寫錯方向時，通過判準的實作就是壞的那一個。
- 🔴 **`sentinel_decide()` 自己的 docstring 逐字仍寫「四分支判定」**，與函式體實有的 5 個
  action 不一致。那份 docstring 的訂正屬**實作面**（本節不改 `.py`），但實作本節時必須一併
  修掉——否則 E5 的實作者會照 docstring 而不是照函式體去數，重犯同一個錯。

**驗收判準（全部可機械查證）**：

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| E1 | 觀測優先：未確認時的量測重試 ≤ 3 次、總時長 ≤ 90s，且最終動作是「重新武裝巡邏」而非放棄 | 單元測試（注入未確認讀數，斷言呼叫序列） |
| E2 | 解不出 ⇒ 掛回巡邏而非終止 | 單元測試 ＋ **紅綠自證**：把該分支改回 `disarm`／`escalate` 必須轉紅 |
| E3 | 月度支出上限仍 `escalate`（控制組） | 既有鎖 `test_a_spend_limit_escalates_instead_of_waiting` 必須繼續綠 |
| E4 | 兩個常數的方向鎖仍在：巡邏間隔只准調小、自我解除門檻大於一個完整額度視窗 | 後設斷言：那兩支既有測試的**名字**必須仍存在於檔內（本節新增了一條依賴它們的路徑 ⇒ 它們被刪掉時必須有人知道） |
| E5 | 三種結局事件名互異，**且新事件名與 `sentinel_decide()` 的五個既有 action 皆不同**；零觸發 ⇒ 痕跡檔位元組數不變 | 單元測試：互斥集合是**五元素**（`arm_reset`／`disarm`／`escalate`／`patrol`／`probe`）＋ 新名，共 6 個相異字串。🔴 **五元素那一半必須由 AST 從 `sentinel_decide()` 現查取得，不得在測試裡手抄常數清單**——手抄就是把同一份清單放進第二個家，而本列立案的成因正是一份手抄清單漏了 `probe`。**紅綠自證**：把新事件名改成 `probe` 必須轉紅 ＋ 整合測試（不觸發後 `stat` 位元組數相等） |

> 🔴 **【v2.1.16 落款｜improving_113 W3】** 引擎路徑的等待改走分片休眠（`AutoClaude/autoclaude/utils/sliced_sleep.py`；`AutoResumeService` 兩處不再單次 `time.sleep`）。
> 三旋鈕住 `TokenGuardConfig`：`sleep_slice_seconds` 出廠 30（對齊 §6 區塊 9 `SLEEP_SLICE_SECONDS`）；`clock_jump_tolerance_seconds` 出廠 **5**，
> **刻意偏離** §6 區塊 9 的 120——增量帳演算法（逐片比較牆鐘與單調鐘增量差）的容忍值只需蓋過正常抖動，120 秒會讓每片 <120s 的差被忽略而無界累積
> （四方複審實測最壞晚醒約 4 小時）；`max_inprocess_wait_seconds` 出廠 **18000**（一個五小時額度視窗），**刻意偏離** §4.5.5 的 2h——該值無資料依據
> （§15.7 要求以資料校準），本機 3 個真實等待 episode 54.5／189.6／224.2 分，且本版**無任何根層元件承接被拒絕的等待**：剩餘 > 上限時引擎以 rc=1 退出並於
> log 的 ERROR 行明示需外部重啟、checkpoint 帶真實續跑時刻；自動承接者列為後續候選。牆鐘倒退一律忽略、以單調鐘續睡（多一次 halt 的有界代價）。
> `VERIFIED_CLI_VERSIONS` 補 2.1.295（三條零 token 實測事實；`--max-turns` 不在 help，不得寫成存在）。

> 🔴 【v2.1.28 註記】INV-H3 收斂版「halt 標記未過期時 --pace／--check 不打 API」（DEF-200-275 證據檔 D23）自 v2.1.28 起由 R-4.1.6-6 取代：halt 期間依紅線 1 四條件補量，標記只作判決輸入。原收斂理由（halt 期間不該再花任何一次 API）所指的 API 為零推論成本的 usage 端點，不構成額度支出。

#### 4.5.11 續航情境矩陣與載具分層【v2.1.24 新增】

> 🔴 【v2.1.63 註記】S3（視窗已關或重開機）、S4（無人窗口）、S5（週窗）三格改讀作「不起 claude；由人重開，開場提示從哪接」（R-4.5.17-1～4、-8、-9）；S1、S2、S6 以主視窗還活著為前提，照舊。驗收中「視窗被關後備援接手」一項由 N2 取代。

> 🔴 【v2.1.32 註記】①「在飛代理 × 換 session」：邊界成本換手只在無在飛代理時成立；到期而仍有在飛代理時不擋派工、不推回，待最後一支交卷後的下一個派工邊界或 Stop 才執行（不新增 pending 標記）。②「在飛代理 × 等人」：主控有背景代理在飛時，AskUserQuestion 會使回合不結束、交卷與 watch 通知只進佇列，故 PreToolUse 擋它、收尾守衛改推代決（見 ADR-XPLAT-004 §2.21）；真屬必問兩類者先停代理或等交卷再問。
> 🔴 【v2.1.34 註記】③「封存 × 叫醒源」：封存本身不產生任何叫醒源；已有效封存而無人接手（無 spawn、無 park、無背景任務）的 session 會閒置到有人打字。Stop 備援因此改為通用封存交棒完成閘（不看起點；每個不開窗的分支留痕＋原因代號）；沒有自主工作、只是在等掌舵者者，須 `park --done --why` 明示。見 ADR-XPLAT-004 §2.20.7 與修訂表 v2.1.34。

> 立案與證據見修訂表 v2.1.24 列（②22:42 事件）；設計 `docs/02_architecture/QuotaWall_CacheContinuity_Design.md` §2、§5、§7～§10，驗收 `docs/03_testing/contracts/TCS-QuotaWall-20261120.md`。本節補的是「續航按機制切、不按情境切」的缺口：「視窗開著＋主動停工＋跨 reset」這一格原由外部排程負責，而外部排程要續跑一個仍開著的視窗只能先殺掉它。

- **R-4.5.11-1（情境矩陣為規範性）**：續航依情境分派——S1 互動、視窗開著、主動停工；S2 互動、視窗開著、撞線；S3 視窗已關或重開機；S4 無人窗口；S5 週窗（天級等待）；S6 視窗開著但卡死。矩陣另有平台維度（Windows／macOS），每個（情境, 平台）格必有「主載具／備援／出聲」三欄；任一格為空＝缺陷。平台做不到的備援以「缺席（平台）」明示，該格出聲欄必須非空、並登記為未結事項，且登記與等待指令的輸出照實印出缺席，不得靜默。
- **R-4.5.11-2（視窗存活優先原地喚醒）**：互動視窗存活時，主載具＝session 內背景等待（以背景方式執行、一直等到預定時刻才結束的等待指令，harness 因其結束而叫醒本視窗）；等待以牆鐘輪詢（每 ≤ 60 秒比對一次），不得單次長睡；到預定時刻先讀額度，伺服器仍回報滿額且給出新的 reset 時刻才延後，讀不到即照原時刻叫醒，不得自行推算；預定時刻取自 reset 者（含以短窗 reset 登記的 park；以指定時刻登記者不在此列），任一中途叫醒時刻讀到視窗已翻新（伺服器回報的 reset 晚於計畫依據**且讀數已降**；只有 reset 變晚而讀數未降者是估計偏差，不算翻新）即提前喚醒續工（2026-11-21 真機：觀測 reset 早於估計 70 分以上）。外部排程降為備援：到點時刻＝主載具預定醒來時刻＋寬限，醒來先看主載具是否仍在等、是否已有人在動，有則讓路。週窗以外部排程（WakeToRun）與主載具並掛。
- **R-4.5.11-3（禁止以終止使用者互動視窗為續跑前置）**：備援觸發時同 session 的互動視窗仍活著 ⇒ 不關窗，改以新 session 識別碼承接（`claude -r <sid> --fork-session`）或帶交接包開新 session，依 §4.5.4 F4 選路。終止視窗只准在「視窗卡死」且明示開關時作最後手段；身分判準以行程建立時刻為主，映像名以家族比對（容許自動更新改名的 `claude.exe.old.<ts>.<pid>`）。備援一旦開出新 session（含 fork；成功只認出現新 session 識別碼的逐字稿，原逐字稿變大不算）即算交棒：開窗**之前**先落意圖記錄（意圖有期限，逾時未見成功即不算交棒，並由下一層視同失敗接手），原視窗之後被叫醒（主載具晚醒、凍結解除）或有人在原視窗輸入時，必須判「已交棒」而不得續動工作樹、不得記為續跑——同一棵工作樹任何時刻只准一個駕駛。
- **R-4.5.11-4（失敗不得無聲）**：每條續航路徑的失敗必有下一層（F4 選的路 → 另一條路 → 哨兵接手一次）與主動出聲（handback、下次 SessionStart 公告、任一視窗下一次真人輸入時的提示、通知佇列；桌面通知依使用者既有開關）；結局欄位只記實際發生的嘗試與原因，禁止字面 rc。§11.9 R-VER-4 的產品面拒絕（不論發生在到點入口或開窗前一刻）不是失敗：記下該次嘗試後即終局，不走下一層、不出聲、不被接手。原主人自己被叫醒或真人回到原視窗續做時，自動作廢舊封存（記為續跑），不得因此被其他閘誤擋。
- **R-4.5.11-5（保溫與到點喚醒統一）**：保溫與到點喚醒是同一個主載具的兩種計時：預算付得起就跨 reset 保溫，付不起就退成只在預定時刻醒一次——不得以「保溫撐不過」為由不掛；保溫與 park 不互斥。預定時刻已知時，「付得起」只以從現在起還要付的次數判，先前各段已付的保溫是沉沒成本、不計入；保溫次數帳在主控做了真工作或視窗翻新時歸零（2026-11-21 真機：上一段 6 次叫醒留帳，第二次跨 reset 在距 reset 89 分時被上限擋下）。
- **R-4.5.11-6（雙憑證）**：宣稱「會自動繼續」須同時附主載具憑證（背景任務 id＋等待指令自報的預定醒來時刻）與備援憑證（排程器自報的下次執行時間）；只有一份就照實寫另一份缺席。機械物＝登記 park 後若沒有掛主載具，Stop 推回一次；反向亦同——帶預定醒來時刻的主載具在跑而備援缺席時，同一 reset 視窗至多推回一次，其後只照實出聲「備援缺席」；帶預定醒來時刻的主載具本身就是會叫醒主控續工的事件源，半路停工判準不得把它當成「沒有背景工作」（2026-11-21 真機：跨 reset 保溫 6 次叫醒，每次都被兩個停工閘推回）。驗證載具宣稱「已驗」亦同此規則：只有替身或無頭半而無互動半者，照實寫互動半未驗。
- **驗收**：真機 E2E 必含——活著的同 session 視窗（以執行中改名為 `claude.exe.old.<ts>.<pid>` 的行程重現自動更新）在備援到點時不被終止；等待行程被凍結或機器睡眠跨過預定時刻後仍叫醒；視窗被關後備援接手；備援失敗鏈與出聲（失敗以命令列帶入的替身 `claude` 的失敗模式注入、正控用其成功模式，且同一替身貫穿每一次開窗嘗試〔續跑、新 session、fork、失敗後的另一路、哨兵接手〕，§11.9 的產品面拒絕不得當作失敗鏈輸入）；原視窗在備援交棒後晚醒判「已交棒」；22:42 事件的縮時重放（主載具正常、主載具被殺兩變體）修前紅、修後綠。全程不需人按鍵、不燒額度到撞牆、**不真開互動視窗**（會開窗的執行檔一律以替身承接，§11.9 R-VER-2）；互動視窗才驗得到的部分（數小時單跳、長壽視窗、互動 fork 開窗）登記為未結事項、由上線後觀察指標承接，不得以替身或無頭半宣稱已驗。上線前置：每次保溫額度、燒速、一支代理估計三項須以本機真實資料校準有值並經人審寫入設定。

> 🔴 【v2.1.26 註記】本節補兩格：**在飛代理 × 換 session**——主載具＝排空後換（待換標記加 `watch` 的 `switch_due` 判決），備援＝TaskStop 加重派資訊寫入交接包第 12 欄，出聲＝包第 12／13 欄與 Stop／watch／SessionStart 三處；**park 等待期間額度提前恢復（含換帳號）**——哨兵每 15 分以唯讀額度端點（§15.5 紅線 1 豁免四條件）重讀，讀數較 park 當時下降且低於準備門檻即走既有到點路徑，換帳號視為快取已冷、依 §4.5.4 F4 選路。本節既有 R-4.5.11-1～6 字面不變；設計 `docs/02_architecture/Control_Handover_Design.md` §7～§9，驗收 `docs/03_testing/contracts/TCS-Control-20261122.md`。

> 🔴 【v2.1.28 註記】續航情境矩陣各格中「依額度判斷」者，一律讀作「依 §4.1.6 判決行」；舊視窗關閉不交人（R-4.5.12-2）。

#### 4.5.12 無人值守的人工依賴點零化【v2.1.28 新增】

> 立案與證據見修訂表 v2.1.28 列；設計 `docs/02_architecture/Autopilot_Pipeline_Design.md`；驗收 REQ-AP-OW-01、REQ-AP-ASK-01～02。

**R-4.5.12-1（不得把可代決的動作交人）** 本 PRD 機制（遙測、配速、park、續跑、換 session、舊視窗關閉）產生的任何訊息，不得要求人執行可由程式或主控代決的動作；做不到時寫入狀態與痕跡，由程式持續重試或改道，不得結束於「請手動」。

> 🔴 【v2.1.63 註記】例外：主視窗不在時「由人開新視窗」是掌舵者指定的流程（R-4.5.17-8），不算違反本條；主視窗還在時本條照舊。

**R-4.5.12-2（舊視窗關閉）** 已交棒且新 session 已接手的舊視窗：以舊視窗自身回合結束事件觸發關閉檢查，並以指數退避重試（上限 12 小時）；條件不成立時不強制終止（R-4.5.11-3），也不交人。

**R-4.5.12-3（詢問類別；掌舵者 2026-11-25 定義）** 主控向人提問只限三類，問題必須以類別標籤開頭：`[IRREVERSIBLE]`＝會造成任何系統（本機、專案、GitHub、雲端服務、資料庫、帳號、第三方平台等）整體毀壞且無法復原的動作；`[COST]`＝帳號**非訂閱制**且該動作預估使用費用超過 50 美元（訂閱制判定來源＝`--pace` 派工前置行「此帳號沒有 usage credits」與 spend 軸讀數，換帳號後依 §4.1.7 重判；判不出視為非訂閱制，往保守）；`[K1]`＝SelfImproving K=1 決定（DEC 只認掌舵者親打，AskUserQuestion 只能提示、不能作為決定載體）。其餘一律由 PreToolUse（matcher `AskUserQuestion`）阻斷並指路代決——續跑、額度、park、換 session、舊視窗、逃生口、推送、合入、業務取捨、真機目視、規則裁決皆屬之。

> 🔴 【v2.1.29 勘誤】①掌舵者 2026-11-25 原話只定義兩類（`[IRREVERSIBLE]`、`[COST]`）；`[K1]` 沿根 `CLAUDE.md`〈收尾常態規則〉既有的 K=1 例外，不是原話新增（QA-S F-24）。②`[COST]` 必須寫明服務名稱；只有服務是 Claude／Anthropic 時才做訂閱制判定，判定來源統一為判決 `--json` 的 `billing` 欄（其推導與 `--pace` 派工前置行「此帳號沒有 usage credits」同一函式）；其他服務（GitHub 付費 runner、雲端服務等）只看預估金額是否超過 50 美元（QA-S F-11 ②）。③阻斷判準以「要不要／是否……＋可代決動作（續跑、park、換 session、交接、舊視窗、逃生口、重跑 CI、目視、等重置等）」句型為準，不以名詞阻斷：必填欄位齊全的不可復原題（例：`push --force` 覆寫遠端歷史）與 Claude 計費題（例：啟用超額使用額度）必須問得出口（QA-S F-11 ①）。④換付費 runner 屬 `[COST]`，不是 K=1（QA-S F-11 ③）。

> 🔴 【v2.1.29 勘誤（續；QA 複審 N-04）】③的「可代決動作」指**被問的那個動作本身**（例：「要不要 park」「是否繼續跑」）；泛用的「是否繼續？」在必填欄位齊全的 `[IRREVERSIBLE]`／`[COST]` 題中問的是該不可復原或花錢的動作，必須放行。阻斷訊息一律不得把不可復原或花錢的動作交給模型自行決定：無標籤題指路「屬三類就補標籤重問、不屬才代決」，標籤題含可代決子問題時指路「改寫問句、去掉該子問題」，且皆明寫「得到回答之前不得執行該動作」。

**R-4.5.12-4（提問期間的事件）** 提問期間到達的額度或監督事件，於回覆後一律以 R-4.1.6-3 的有效期重算後處理。

**R-4.5.12-5（不以 harness 逾時代替類別閘）** harness 的 `askUserQuestionTimeout` 只能設在 user 層、逾時即依模型判斷自動續行、背景 session 不計時（官方文件現查，2026-11-25）；它不是本節的機制，不得以「已設逾時」取代 R-4.5.12-3 的類別閘。留下來的合法提問（K=1 等）照舊無逾時等人，因其本質就是等人。

#### 4.5.13 第七類停：自認完成、積壓在、額度足【v2.1.36 新增】

> 立案與證據見修訂表 v2.1.36 列；設計 ADR-XPLAT-004 §2.22、`docs/02_architecture/WorkProgress_Axis_Design.md` r6；驗收 TCS-WorkProgress r6（REQ-WP-113～120、E2E-WP-74～81）。本節不改 §4.5.11／§4.5.12 任何字；其「保溫叫醒不做任何判斷」僅在無可自主積壓或額度不許時成立。

**R-4.5.13-1（積壓單一權威源）** OIR（`docs/06_quality/OpenItems_Event_Ledger.jsonl`）為「剩餘工作」唯一機器可讀帳，新增 `kind=work`（主控可自主完成的實作、修復、清理、補案例；必填 `title`、`source` 座標，不要求 `check`；立案狀態 `queued`，不進 undriven）。交接包主控層〈未完成〉每一條編號項須對應一個 OI id，封存（`handoff --finalize`）時逐條落成 OIR 項並回寫 id；不得以「見前棒交接包〈未完成〉…」指標傳遞。驗收：缺對應 ⇒ finalize rc≠0 並列缺項。

**R-4.5.13-2（human 的封閉理由集）** `kind=human` 必帶列舉 `human_reason`：`eyes`（須真互動視窗／真機目視）、`permission`（須提權或系統保護）、`irreversible`、`cost`、`external`（外部服務或他人）；K=1 另有自己的 kind。「尚未實作／待後續開發」＝`work`，不得以 human 立案。驗收：缺或錯理由 ⇒ `open`／`convert` rc 2。

**R-4.5.13-3（Stop 第七類停閘）** 主控結束回合時，若 ① 非無人窗口、模式 auto、未交棒、無在飛代理、上下文未達硬線；② 額度判決 `CONTINUE` 且非 `unmeasured`；③ OIR 有可自主積壓（`work` ∧ 未被有效 `snooze` ∧ 非他 session 的有效 `claim`）；④ 無「掌舵者明示停」；⑤ 未達推回上限 ⇒ Stop 推回一次，文字列出前 3 項並指路 claim／做／close 或 snooze／convert。合成次序＝封存→hand→bound→park→主載具→**第七類停**→保溫，成立時**取代**保溫閘。判準看狀態不看措辭（`tools/lib/sessionctl/idlework.py`，單一家）。

**R-4.5.13-4（保溫叫醒的工作驅動）** keepwarm／watch 到保溫點先判同一判準：成立 ⇒ 末行 `KEEPWARM_VERDICT=work n=<N> top=<id>`（watch 為 `WATCH_VERDICT=work`），rc 0、不計保溫帳、不重掛；處置字面＝claim 第一項並做、不可做者逐項處置、全部處置完才重掛。不成立 ⇒ 維持 `ping`／`cap`。

**R-4.5.13-5（合法的停與防迴圈）** 合法的停只有：積壓全屬人決／阻塞、額度不許、掌舵者明示停、上下文達硬線或 C 到期（先交棒）。`park --done` 在有可自主積壓時必帶 `--human-stop "<sid> L<行>"`（引用該則真人提示座標），否則 rc 4；該標記須晚於最後一則真人提示才有效。`snooze` 有期限（≤ 7 天）與 WHY。防迴圈：每回合至多一次、同項 3 次、整 session 10 次、真人提示歸零、帳寫不進去視為已達上限；無人窗口全程 no-op（不可 commit，A7 ⏸）。

**R-4.5.13-6（escalated 重驅動；v2.1.37 已實作）** auto／observe 項因 `deferrals_exhausted` 升級者視為「被排隊擠出」而非失敗，互動 session 靜默且額度 CONTINUE 時應重新驅動。〔歷史註記：v2.1.36 時 `drive` 對 `escalated` 不再驅動，依 §16.5 (i) 另案，以 OIR `work` 項（題名以「R-4.5.13-6」起首）登記、由第七類停判準驅動。〕**實作座標（v2.1.37）**：`tools/lib/openitems/requeue.py`（`requeue` 事件＋`kick` 先重驅）、`fold.py`（只接受 `deferrals_exhausted` 升級者）、防迴圈 `max_requeues`（`params.json`）；**觸發點＝`openitems kick`**（handoff spawn／keepwarm cap／park done，即主控與人皆離開時），重掛後「互動靜默、額度 CONTINUE」由 run-driver 在執行當下把關；主控仍在線時積壓由第七類停閘看見，不另掛純時間排程（第二叫醒源，設計 §6.6 否決理由）；設計 WorkProgress_Axis_Design §6.6、驗收 TCS-WorkProgress REQ-WP-121。WHY：未實作需求是積壓而非缺陷，積壓權威只認 OIR（R-4.5.13-1）。

**R-4.5.13-7（無人舵手接手閒置主控；登記未實作）** 互動主控已閒置且有可自主積壓、判決 CONTINUE 時，由 AutoClaude 無人窗口接手；範圍與 commit 權限受 §16.2 A7（⏸）約束。現況無 `helm`；另案、分階段；登記載體＝OIR `work` 項（題名以「R-4.5.13-7」起首，於 DEF-200-706 結案同批立案）。

> 🔴 【v2.1.63 註記】本條作廢、不實作：與 R-4.5.17-1 直接衝突（OI-20261207-002 依此結案）。

#### 4.5.14 推送後 CI 紅閉環：等待、立案、歸因、綠才結案【v2.1.38 新增】

> 立案與證據見修訂表 v2.1.38 列；設計＝ADR-XPLAT-018 增節與 `docs/02_architecture/Autopilot_Pipeline_Design.md` 增節（只增不改，由 Architect／SD 定稿）；驗收＝`docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-CI-02～09，REQ-AP-CI-01 既有；SD 增列）。本節只收「CI 紅是人工依賴點、叫醒源、帳本完成閘」三個與本 PRD 機制（§4.5.12 人工依賴點零化、§4.5.13 OIR 完成閘）相交之面；合入閘（`autopilot merge`）的演算法細節仍只住 APD（v2.1.28 列劃界不變）。不改 §4.5.11～§4.5.13 任何字。

**R-4.5.14-1（推送後必等 CI；REQ-AP-CI-02）** 任何把提交推上 `main` 的路徑，推送後須對該 SHA 的**每一條** workflow 取得終態（success／failure／cancelled），不得以「推完就結束回合」收尾。現況機械物＝`autopilot push` 預設前景呼叫 `ci_wait`（末行 `CI_WAIT_VERDICT=`）；裸 `git push` 由 pre-push 的 advisory 覆蓋，且判準須**逐 workflow** 比對（現行 `gh run list --limit 1` 跨 workflow 取最新一筆＝`tools/lib/ci_liveness.py` 自記載的粒度缺陷，須改）。驗收：互動窗口＝真推送一個一次性分支、斷言 `PUSH_VERDICT=` 含 CI 終態；無人窗口見 R-4.5.14-6。失效可偵測：`ci_wait` 痕跡缺漏即 census 出聲（無「推送事件 ↔ 終態事件」配對者列為未結）。

**R-4.5.14-2（CI 紅自動立案＋擷取失敗與成因類別；REQ-AP-CI-03）** `ci_fail` 時由程式（不是主控記憶）：①逐失敗 job 擷取失敗測試名與 log 尾段（`gh run view <id> --log-failed`；分片 job 逐片抓），寫入任務書（取代現行只寫 `sha=` 的 `fix-*.md`）；②在 OIR 開一筆 `kind=auto` 項（題名帶 SHA 與失敗名；同 SHA 已有未結項不重開＝冪等），`source` 為任務書座標；③標註**成因類別**（封閉集）：`platform`（平台相依：路徑上限、BSD／GNU 工具差、行尾）、`env-missing`（runner 缺件：無 `.venv`、無 py launcher）、`ratchet`（棘輪／行數／帳本體積類鎖）、`flaky`（同 SHA 重跑後翻綠且無程式變更）、`cloud-capacity`（見 R-4.5.14-3）、`regression`（真回歸）、`unknown`；無法判別一律 `unknown`，不得猜。任務書不得再出現「寫了沒人讀」：`ci_fail` 路徑必伴隨 OI 開立（站點鎖）。驗收：以 2026-12-08 be02a8ed 三紅 job 的真實 log 夾具斷言抽出三支失敗測試名且類別為 `platform`／`env-missing`；失效可偵測：census 比對「`fix-*.md` 數 ↔ ci_fail 來源 OI 數」。

**R-4.5.14-3（雲端容量類自動判別與有上限重跑；REQ-AP-CI-04，擴充 REQ-AP-CI-01）** `ci_wait` 須把「job 未被 runner 取得」認為非程式錯：判準取 GitHub check-run annotation（如「The job was not acquired by Runner of type hosted even after multiple attempts」「capacity constraints」）或既有零步驟排隊逾時窗（REQ-AP-CI-01），而不是 job 名或猜測。成立時只重跑**失敗的 job**（`gh run rerun <id> --failed`），同 SHA 至多 2 次（沿用 CI-01 上限，不得無限）；用盡後 verdict＝`exhausted`、類別 `cloud-capacity`、立案仍照 R-4.5.14-2 但標明「非程式錯」，不派修復棒改程式。既有程式失敗的 job 不得被此路吸收重跑（保守：查不到＝不重跑）。驗收：以 2026-12-08 run 48110959155 分片 3 的真實 annotation 形狀重放（錄製 `gh` 回應）判為 `cloud-capacity`；真跑一次負控＝程式紅 job 不被重跑。失效可偵測：每次重跑落 `ci_rerun` 痕跡含 run id、attempt、判準。

**R-4.5.14-4（CI 綠才可結案；REQ-AP-CI-05）** 由 `ci_fail` 開立的 OIR 項只能由機械驗證結案：其 `check` 為單次查詢（`ci_wait --once --since-commit <sha>`：origin/main 上不早於該 SHA 的最新提交，其每條 workflow 皆 success），rc 0 才由驅動器結案，證據自動帶 run id 與綠 SHA。此類項**不得**轉 `kind=work` 後以人讀證據結案（`convert` 拒絕）。WHY＝實證：OI-20261208-027 於 2026-12-08 21:47 以「主控親驗」結案，其後 be02a8ed 仍因同族問題三紅（OIR 帳列 564 與 577）；`work` 結案只驗字數（`verbs.py`）。驗收：E2E＝一次性分支先推紅、OI 自動開、再推修復，驅動器巡邏後 OI 自動結案且證據含綠 run id；負控＝手動 `close` 帶任意字串被拒。失效可偵測：census 列「已結案但其 SHA 之後 CI 仍紅」的 ci_fail 項（應為 0）。

**R-4.5.14-5（本機 Linux 重現腿與劃界；REQ-AP-CI-06）** `autopilot merge` 提供選用的 Linux 受影響測試腿（容器內只跑變更涉及的測試檔，不跑全集，不與全機單套鎖衝突）。誠實劃界：只覆蓋 Linux；macOS 專屬差異與 GitHub Windows runner 映像漂移不可本機重現，由 R-4.5.14-4 兜底。docker 不在場一律印 `linux=skip` 並寫入 `MERGE_VERDICT`，不得偽綠。預設開關由 SD 依實量決定。驗收：以修復前提交 c75a40d5 重放，須至少重現 2 類既往紅（路徑上限、無 `.venv`）；修復後轉綠。

**R-4.5.14-6（無人窗口的叫醒源；REQ-AP-CI-07）** 無人窗口為 print 模式（§4.5.7 與 DEF-200-575：收尾後只等背景任務到上限即被收掉；前景工具 timeout 亦有上限），故「等 CI 並立案、結案」**不得依賴發起推送的 session 存活**。承接者＝OIR 驅動器（排程巡邏、session 外）：R-4.5.14-2 開立的 `kind=auto` 項與 R-4.5.14-4 的 `check` 在下一次巡邏執行。推送內的前景等待僅為加速，逾時即把控制交給 OI。驗收：`AUTOSDD_UNATTENDED` 下真跑 `claude -p` 推送，讓 session 在 CI 完成前結束，斷言 OI 仍由排程巡邏結案；結果入帳 `RealVerify_Result_Ledger.md`。失效可偵測：巡邏痕跡缺漏、或 OI 項 `last_check` 時間戳逾一個巡邏間隔。

**R-4.5.14-7（本機環境與 CI 一致；REQ-AP-CI-08）** 合入閘與測試不得依賴「使用者層環境變數是否碰巧可見」。實證：2026-12-08 使用者層 `AUTOSDD_TEST_TMP_ROOT` 對由交棒開出的視窗不可見（行程鏈繼承舊環境），測試退回深暫存根而超過 MAX_PATH，`autopilot merge` 全套紅（已修 7f7dac34，成因面另立）。要求：①測試所需環境鍵集中登記（單一家）；②`autopilot merge` 的 clone 內全套以**白名單環境**起子行程（只帶已登記鍵與必要系統鍵，其餘不繼承），使本機與 CI 同條件；③缺必要鍵時測試自給可攜預設，不得靜默退回深路徑。驗收：以「刻意不帶該使用者層變數」的行程鏈真跑合入全套仍綠；負控＝白名單外變數存在與否不改結果。失效可偵測：合入痕跡記錄實際傳給子行程的環境鍵集合。

**R-4.5.14-8（歸因分類可稽核；REQ-AP-CI-09）** 近 30 天（受 `gh run list` 保存期限制，現況樣本窗為 14 天）每一筆紅 run 須有成因類別與 OI／DEF 座標；`python tools/probe/` 下提供唯讀普查，輸出各類別計數與「紅到修好」時間差，供 §16.5 (ii) 判定。不接閘門。驗收：普查對 2026-11-25～12-08 樣本重放，類別與立案覆蓋率與 SA 報告一致（見修訂表 v2.1.38 列證據）。

> 【v2.1.41 增列】R-4.5.14-9～13：推送前偵測（本機應抓到 CI 會抓到的紅）。上列 R-4.5.14-1～8 原文不動；設計＝APD §22，驗收＝TCS-Autopilot §10（REQ-AP-CI-10～14）。

**R-4.5.14-9（本機檢查集由 workflow 檔推導；REQ-AP-CI-10）** 推送前（pre-push 與 `autopilot merge`）要跑哪些檢查，須由 `.github/workflows/*.yml` 的觸發條件機械推導，不得手寫第二份路徑清單。每個 push 觸發的阻斷 job 須在單一對應表登記本機執行者，或登記「無本機執行者」並附封閉集原因與再開症狀。驗收：以 ba95b9fb、cf5f4e93、dd9f8c54 的推送範圍重放，選出的執行者分別含 SDD 全套、engine-bridge、shellcheck。失效可偵測：新增 job 未登記即測試紅。

**R-4.5.14-10（未覆蓋必出聲；REQ-AP-CI-11）** 變更集觸發了本機無執行者的 CI job，或執行者因缺件（映像、docker）沒跑，pre-push 與 `MERGE_VERDICT=` 須列出未覆蓋的 job，不得印成全綠。Linux 容器映像缺席時 `autopilot merge` 先自動建置，建置失敗才記未覆蓋。驗收：拿掉映像後真跑 merge，末行帶 `uncovered=` 且映像被重建。

**R-4.5.14-11（AgentConsole 與 Linux 專屬 job 在容器跑；REQ-AP-CI-12）** agentconsole-ci 的 engine-bridge（含 PG）與 Linux 平台 tools/tests 在 `autopilot merge` 內以 Linux 容器執行，不在 Windows 原生跑（Windows 高平行 DB 連線埠耗盡會造成假紅，OI-20261210-021）。backend 依實測可行性決定，不可行須附實測輸出並登記為無本機執行者。驗收：以修 test_D_77 前的產品碼與 cf5f4e93 重放，容器腿紅；修後綠。

**R-4.5.14-12（乾淨環境差先證後修；REQ-AP-CI-13）** Windows CI 紅而本機 Windows 綠的案例，須先在本機以「白名單環境＋暫時家目錄」與「依 CI 分片逐片」兩種姿態重現；重現成立的姿態才成為合入全套的固定姿態並登記缺陷，未重現者登記為理論洞，不得未證先改。

**R-4.5.14-13（推送前偵測可量測；REQ-AP-CI-14）** 普查須輸出兩個量：本機已跑同一執行者卻 CI 紅（M-PD1）、本機未覆蓋而 CI 紅（M-PD2）。不接閘門。轉 ✅ 條件之一＝上線 14 天 M-PD2 中「本機本可覆蓋」者為 0。

**R-4.5.14-14（紅 run 一律重跑一次；REQ-AP-CI-15）【v2.1.44 新增】** main 上尚未被同 workflow 同 SHA 較晚 success 取代的紅 run，一律由 `python tools/ci_wait.py --heal-red` 重跑一次：雲端容量類依 `QUEUE_RERUN_MAX` 多輪、真缺陷類每 run 一次；重跑通過＝GitHub 歷史轉綠。`--dry-run` 只分類不重跑。結案不得只靠「後代綠」而讓原紅 run 永遠留紅（ci-sweep 結案前須對原 SHA 重跑，REQ-AP-CI-17）。

**R-4.5.14-15（重跑仍紅須標修復提交；REQ-AP-CI-16）** 重跑後仍紅的 run，再次執行時須列「重跑後仍紅；修復提交＝<同 workflow 最早的後代綠 sha12>」，無後代綠者列「尚未修復」。掌舵者靠此判斷哪些紅真的修好，不得靜默略過。

**R-4.5.14-16（推送 CI 綠後自動 heal；REQ-AP-CI-18）** `autopilot push` 在推送後 CI 判綠且目標為 main 時，須於同一行程自動執行 R-4.5.14-14 的重跑，並在 `PUSH_VERDICT=` 末行附 `heal=<結局字>` 供稽核；heal 的任何失敗不得改變 PUSH 結局（記 `heal=error`）。CI 未綠（`ci_pending`／`ci_fail`）或推送目標非 main 時不跑、不附。

**R-4.5.14-17（彙總類 job 不綁稀缺 runner）** 只做收集或合併紀錄的 CI 彙總 job（例：macOS tools/tests 分片彙總）須跑在不稀缺的 runner（`ubuntu-latest`），不得因 runner 排隊逾時把「分片全綠」的 workflow 變紅。實例：2026-12-16 run 49914159340。設計＝APD §21.12。

**R-4.5.14-18（容量紅不得永久放棄：退避重跑；REQ-AP-CI-19）【v2.1.46 新增】** 雲端容量類紅 run 用完即時重跑上限（`QUEUE_RERUN_MAX`）後，不得判為永久放棄；須依退避間隔（15、30、60、120 分，其後每 120 分；自該 run 最後一次重跑起算）持續 `gh run rerun --failed` 直到轉綠，每次重跑留痕（run、attempt、workflow、SHA、第幾次、時刻）；同一 attempt 已重跑者不得重發。自最早痕跡起滿 24 小時仍紅 ⇒ 升級人工清單並出聲（不再自動重跑）。`--heal-red` 與 OIR CI 驅動器（`ci_wait --once`）共用同一判準。設計＝APD §21.13 斷點①。

**R-4.5.14-19（OIR CI 驅動器到點時可重跑類即重跑；REQ-AP-CI-20）** OIR CI 項驅動器每一跳：容量類紅依 R-4.5.14-18 到點重跑並記 pending；真缺陷類不重跑，於 attempt 寫成因類別與失敗測試名作證據。斷點②。

**R-4.5.14-20（main 紅持續超過門檻須在掌舵者之前叫醒主控；REQ-AP-CI-21）** main 上任一 workflow 最新 run 已紅 ≥ 門檻（出廠 30 分；環境鍵 `AUTOSDD_CI_RED_MINUTES` 只准下修）時，`sessionctl watch` 須以 `ci_red` 事件叫醒主控（排序緊接額度事件之後），處置指向 `--heal-red`；同一 (run, attempt) 叫醒後 120 分內不重複叫醒；判準單一住處，`ci_wait --main-red` 共用。gh 讀不到＝不判，不得當綠或紅。斷點③。

**R-4.5.14-21（分片彙總的平台身分取自分片紀錄；REQ-AP-CI-22）** CI 分片彙總判準（skip 天花板、M6 id 集合）所用的平台剖面鍵，須取自各分片紀錄所載之分片實際平台，不得取彙總 job 執行機的平台；紀錄缺平台或各片不一致即紅；彙總機與分片的 Windows 性不同即紅。實例：2026-12-17 run 50012001015 attempt 4。斷點⑧。

**R-4.5.14-22（OIR 驅動器排程的合法性以帳本事實辨識）** 本機排程清理（leak_fence 類）辨識「合法的 OIR 驅動器排程」須以 OIR 帳本事實為準：工作名為 `task_prefix`＋項目 id，且該項在帳本 fold 後未結；R-4.5.14-18～20 不新增任何排程。介面設計＝APD §21.13〈與 OI-025／026 的介面〉；實作承接 OI-20261217-026。

**R-4.5.14-23（main 紅不得無主：負責狀態稽核＝阻斷；REQ-AP-CI-24）【v2.1.47 新增】** main 上近 N 天每一支「尚未被同 workflow 同 SHA 較晚綠取代」且已紅 ≥ 門檻（同 R-4.5.14-20）的 run，須對得到下列負責狀態之一：後代綠（`fixed_by`）、後代或同 SHA 改道 run 進行中、後代紅且該紅本身有主（`superseded`＝「已由後代修復但後代驗證未完成」，一路追到後代綠）、新鮮的容量重跑／退避／改道痕跡、有效驅動器的 OIR CI 項、引用該紅的 OIR work 項或修復分支；對不到者＝無主紅。判準單一住處，`ci_wait --red-audit` 末行 `CI_RED_AUDIT=<ok|orphan|unknown> n=`（rc 0／1／3）；結果寫痕跡快取，主控 session 收尾閘只讀快取（零子行程）——有無主紅即推回，出口＝重跑／立項／掛驅動器後重判。讀不到 gh ⇒ unknown，不得當成沒有紅。斷點⑩。

**R-4.5.14-24（CI 結構變更須先在 GitHub 預跑綠才准進 main；REQ-AP-CI-23）【v2.1.47 新增】** 待合入差異觸及 CI 結構面（workflow 檔、分片彙總入口、分片切分、剖面鍵、全套 runner 的剖面／分片段；清單單一住處並以測試鎖住）時，自動合入須先把候選提交推到暫存分支 `ci-preflight/<sha12>`，等受影響 workflow 全綠才准快轉 main；紅＝合入判紅並附失敗明細；容量紅走 R-4.5.14-18 退避，逾總時限仍不放行；暫存分支用完即刪。受影響 workflow 的 push 觸發須涵蓋該暫存分支（以測試鎖住）。斷點⑨。

**R-4.5.14-25（macOS 容量連續取消須改道另一種 runner；REQ-AP-CI-25）【v2.1.47 新增】** 分支頂端 SHA 的 macOS workflow run 最新 attempt 往回連續 2 個 attempt 皆屬容量取消（判準同 R-4.5.14-18，以 GitHub 事實逐 attempt 判，人手重跑也算）時，須以 `workflow_dispatch` 對同一分支改道 Intel 標籤（`macos-15-intel`）重跑；同 (SHA, workflow) 只改道一次並留痕；push 事件預設標籤不變；改道 run 的彙總平台鍵仍取自分片紀錄（R-4.5.14-21）；週檢（nightly）不因改道而跑。非頂端的舊紅由後代 run 接手（R-4.5.14-23 `superseded`）。斷點⑫。
> 【v2.1.55 增註，R-4.5.14-25】macOS 的重跑（`run_attempt` 大於 1）本來就換 Intel，所以最近一次已經在改道標籤上跑的直接重跑、不再另派一支；另派只剩給 workflow 還是舊版的提交用。理由：另派只會多佔機器、多一筆可能變紅的紀錄。

**R-4.5.14-26（重跑轉綠＝偶發，首次即立追因項；REQ-AP-CI-26）【v2.1.47 新增】** main 上 `attempt > 1` 而綠的 run，往回最近一個非綠 attempt 若非容量取消且有失敗 job，即屬偶發：須以該 attempt 的 job log（不是最新 attempt 的）抽失敗測試名（含 Gradle `Class > method() FAILED` 形態），每個名字若 OIR 尚無未結項涵蓋即立一筆 work 追因項；同 run 只判一次（留痕），立案未成立不得留痕（下輪重試）。`--heal-red` 末行附 `flaky=<n>`。斷點⑬。

**R-4.5.14-27（紅 run 普查須認得容量取消；REQ-AP-CI-27）【v2.1.47 新增】** CI 紅普查的成因分類須與重跑判準共用同一個容量取消判準（零步驟取消＋容量 annotation／排隊窗），容量取消計 `cloud-capacity`，不得落 `unknown`。實例：修前 14 天普查 `cloud-capacity=0 unknown=5`，修後 `cloud-capacity=2 unknown=3`。斷點⑪。

**R-4.5.14-28（負責狀態須有活的負責者；無人窗口須有不依賴互動 session 的自癒一跳；REQ-AP-CI-24 補強、REQ-AP-CI-28）【v2.1.47 新增】** R-4.5.14-23 的「有主」判準不得被死狀態撐住：①`in_progress` 只認建立 ≤ 6 小時的後代 run（卡 queued 數天不算）；②引用該紅的 OIR work 項須有活的負責者（claim 在 TTL 內，或立案未滿 48 小時），與 OIR CI 項要求驅動器有效同一標準。③`--red-audit` 撈滿視窗上限或遠端殘留 `ci-preflight/*` 預跑分支時須出 `WARN`（盲區警示，不改判決）。④自癒鏈（heal-red＋稽核快取刷新）不得只靠互動 session 在線：由已登記的 OIR 驅動器 CI 跳順帶執行 `ci_wait --sweep`（旁路、節流、不新增排程登記）；**前提與限度**：只在有未結 OIR CI 項且驅動器在跑時成立，完全沒有 CI 項時由 watch／收尾閘與立案紀律負責，不宣稱全自動。斷點⑭。

**R-4.5.14-29（紅燈處置不依賴本機；REQ-AP-CI-29）【v2.1.48 新增】** main 紅燈的處置不得以「本機開著」「有視窗在線」「有 OIR CI 項」任一為前提；主防線＝GitHub 上的 `ci-red-guard` workflow（非成功的 workflow_run＋每小時排程＋手動），狀態由 GitHub 事實推導，重跑／退避／改道沿用同一套判準。母體只收本 repo 的 push／schedule／workflow_dispatch run。

**R-4.5.14-30（唯一追蹤 Issue；REQ-AP-CI-30）【v2.1.48 新增】** 仍紅且無人負責者寫進全 repo 唯一一張追蹤 Issue：內容沒變不更新、出現新紅加一則留言、每支紅都有正面綠證據才關閉、再紅重開同一張。非容量紅只認同事件類別的後代綠。

**R-4.5.14-31（守護失效可偵測；REQ-AP-CI-31）【v2.1.48 新增】** 紅燈本身不使守護變紅；讀寫 GitHub 失敗才紅。守護 6 小時無成功 run 由本機燈號與 `--red-audit` 出聲。

**R-4.5.14-32（開窗就知道；REQ-AP-CI-31）【v2.1.48 新增】** SessionStart 簡報固定一行 main CI 燈號；快取過期或缺席時背景刷新（零 token、不阻塞開窗）。

> 【v2.1.51 增列】R-4.5.14-33～40：CI 非綠看板。下列條文與本節舊條文衝突者，以下列為準；舊條文原文不動。設計＝APD §21.12，驗收＝TCS-Autopilot §9.13。

**R-4.5.14-33（母體＝掌舵者看到的；REQ-AP-CI-40）** 非綠＝GitHub Actions 上全部已完成且結論非 success 的 run（含取消、略過、所有分支與事件、守護自身），不設天數窗。取代 -8、-23、-29、-30 的母體限定。

**R-4.5.14-34（獨立對帳；REQ-AP-CI-41）** 逐結論另行取數比對逐筆清單；不等、讀不到、不完整 ⇒ 顯示「數字不可信」且回非零，不得顯示「無紅」。

**R-4.5.14-35（逐筆單一狀態；REQ-AP-CI-42、43）** 每筆恰一個狀態（待分流／重跑中／修復中／卡住待人／已修復紀錄保留紅／封存列名），非終態必有負責者與期限（2 小時分流、72 小時到終態，逾期持續可見）。後代綠只是證據，不是終態。取代 -15、-23、-28、-30。

**R-4.5.14-36（重跑；REQ-AP-CI-44）** 可重跑者一律重跑（含取消），第 25 天前必須發出過；暫時性成因不設自訂次數上限。取代 -14、-18 的範圍限定。

**R-4.5.14-37（每筆紅連到缺陷群與派修；REQ-AP-CI-46、51）** 逾 30 天不可重跑者須有「已根治／只繞過／仍存在」判定，後兩者立案派修；偶發同鍵 14 天兩次立案；認領過期重派。刪除只限機制自造的暫存分支，其餘須掌舵者同意。取代 -26。

> **2026-12-30 加註（OI-20261209-006）**：「排隊排不到機器」（GitHub 扣著取消不了，或領不到機器）滿 24 小時，缺陷群進主控積壓；試跑分支上 GitHub 扣著排不進去的 run 滿重跑期限（30 天）即封存並寫明原因（不是修好）。看板快取全機共用，主工作樹超過 60 分沒做過「進積壓」就自己再查一次，linked worktree 的對帳不算。

> **2026-12-29 加註（OI-20261229-003，§4.5.17 R-4.5.17-1、-7）**：派修的人＝**在線主控**。無人派修窗口預設拒絕（原因 `no_main_agent`），本機派修排程不再安裝、既有的卸除；「缺陷群開進主控積壓」改由主控在線時的背景 `ci_wait --board-check` 做。沒有主控在線的期間不派修，下一次開窗由簡報與收工守門列出。

> 🔴 【v2.1.63 註記】派修的執行者改為在線主控（R-4.5.17-7），不起無人修復窗口；期限、歸群與判定照舊。

**R-4.5.14-38（固定位置與開窗一致；REQ-AP-CI-47、48）** 常開的固定 Issue、開窗簡報、CLI 讀同一份逐筆清單；全綠顯示 0 與時間；本機另有不讀該清單判定的獨立核對。取代 -30、-31、-32。

> **2026-12-30 加註（OI-20261209-006）**：快取逾 60 分、看板過期、對帳不符或讀不到時，簡報一律印 `CI_BOARD=unknown`，離線者寫明「離線 N 小時，新紅還沒查」與查法；收工關「不推回」的每一條路（含提示行、額度牆、AskUserQuestion、第二次 Stop）都印看得見的一行，且不佔掉那一次推回。近 30 天守衛視窗之外前，逾 25 天仍未到終態的紅，簡報與收工關各點名一行（只出聲不擋）。

**R-4.5.14-39（源頭不產生取消與略過；REQ-AP-CI-50）** 任何 workflow 不得因併發被取消、不得產生 run 層級略過。

**R-4.5.14-40（量測；REQ-AP-CI-52）** 14 天非綠率（取消與失敗分列，轉綠與刪除不改善數字）目標低於 3%；達標前不宣稱完備。

> 【v2.1.53 增列】R-4.5.14-41～43：非綠守衛。

**R-4.5.14-41（每筆非綠都要有附證據的理由；REQ-AP-CI-54）** 近 30 天 GitHub 上任一筆非綠（含看板漏列、藏在綠 run 裡的紅 job）沒有封閉清單內、由證據推得的理由，且過了寬限（2 小時；首次匯入的歷史項 72 小時），合入、推送 main、收工一律擋下；讀不到、看板過期或沒上線＝判不出，也不放行。已立單、有負責者、「已知問題」都不是理由。「已修好」要證明原失敗測試在之後的 main 綠 run 真的跑過並通過；抽不到測試名者要有相關的修復提交。驗收：AC-CI-54a～54k。失效可偵測：`--red-gate cloud` 與掌舵者在 GitHub 看到的非綠逐筆對照。

**R-4.5.14-42（修紅的提交不得被守衛卡死；REQ-AP-CI-54）** 提交帶 `CI-Fix: #<缺陷群>` 者，合入管線必須讓當初紅掉的 job 在該候選上重跑，綠了就放行；任何 workflow 都要能在預跑分支上被叫起來。

**R-4.5.14-43（自己的流程不製造非綠；REQ-AP-CI-54）** 不為讓機器而取消 run、不為驗收造紅；無人修復窗口只交修正檔、診斷與驗證紀錄，由在線主控套用並合入，滿 2 小時未合入須在守衛與開窗簡報點名（REQ-AP-CI-53）。

> **2026-12-30 加註（OI-20261209-006）**：守護派接力與接力派守護共用一段有上限的退避重試（最多 5 次、共等 220 秒）：GitHub 端暫時性錯誤（5xx、逾時、斷線）用盡只印警告、該趟不因此變紅，交給排程那一趟；權限、找不到（4xx）仍要紅。任何 workflow 的 `gh workflow run` 派發都走這一段（靜態鎖）。

> 🔴 【v2.1.63 註記】「無人修復窗口」一句停用（R-4.5.17-1、-7）；其餘照舊。

> 【v2.1.54 增註，R-4.5.14-41】①「已修好」的證明只認之後綠 run **逐支列名且通過**，不得推論；所以 GitHub 上每個跑測指令要印得出失敗名與通過名（有鎖）。②封閉理由增列外部 PR 兩項（等核准、對方自己的紅）：不擋 main、每次列名。③根治判定紀錄由程式寫在看板分支，手改 Issue 不生效，判定後本機重判立刻認得。④上線前舊看板的「已修好／已根治」要重新取證，接手後寬限一次 24 小時；刪看板重建不重置期限。⑤沒領到機器或外部服務錯誤而等重跑的，要真的有人在管才算理由：到點後 1 小時內重跑，排隊者至多 24 小時，超過照擋；這類紅沒有程式可修，幾支提交都遇到也不算重複發生的缺陷；修復證明已齊者不必再等一次重跑。⑥每一種擋下都要印出照做就通的出路。
> 【v2.1.55 增註，R-4.5.14-41】①在哪個作業系統紅，就要那個作業系統的綠 run 逐支列名通過，別的平台的綠不能替它作證；唯一例外＝原 job 的略過理由帶平台標籤，且標籤所指平台的綠 run 逐支列名通過。所以 GitHub 上的 pytest 指令一律逐支印出被略過的測試名（有鎖）。②第一次真的失敗、換了機器（例如 arm64 換 Intel）才轉綠的 run，守衛近 14 天內每次點名，同一支測試兩次即立群。③紅的 job 併進同一種作業系統的既有 job，原測試逐支列名通過就算修好；不同作業系統不算。④整個檔載入失敗的紅：檔還在、同一步驟（內容沒變）在同一支 job 成功，就算修好；會跑的測試比紅的時候少，就要有人下判定。
> 【v2.1.56 增註，R-4.5.14-41】①合入與推送時，兩種合理修法先放行，並印一行「上了 main 後要有人下判定」：載入失敗的檔修好後會跑的測試變少；紅的測試標了只屬於別的平台，而那個平台在同一個提交上已逐支列名通過。main 上照舊不自動結案；修復已在 main 跑綠、只欠判定的不再放行。②其餘擋下的情形，印的是照做就通的路（改名留到下一次合入、步驟指令的改動拆出去、同一支 job 加一步逐支列名跑那個檔、手動派哪一支 workflow），不印一定會被拒收的指令。③從沒開始跑的紅（每支非綠的 job 都是零步驟，而且 GitHub 註記寫明帳號付款失敗）沒有程式可修，之後 main 同一支 workflow 跑綠就結案。④看板檔壓縮存放；分支上還是舊格式時只有雲端能升級，本機照舊格式寫。
> 【v2.1.57 增註，R-4.5.14-41】①只活在試跑分支、沒進 main 的紅：合入與推送時由候選自己的試跑作證，跟 `CI-Fix` 同一把尺（同平台、原失敗測試逐支列名通過），不必宣告；證明不了照擋，只放行被證明的那幾筆，不順便放行別群。候選頂端還沒有試跑時，可用同一條線上最近一個有試跑的祖先，條件是從那裡到頂端只動了跟這筆紅無關的文件。②合入一開始就說清楚：哪些紅要靠候選作證、哪些會在合入期間過寬限。③看板升級後在舊檔名放墓碑：重跑舊提交的守護時，舊程式會停下來，不會整份重建而丟掉判定。④本機快檢照 GitHub 的條件跑：估出 Linux／macOS 會略過幾支並跟既有上限與落款比，根層測試照 GitHub Windows 的主控台編碼起，Linux 容器的暫存夾走符號連結；開發者交卷前先跑這份快檢。
> 【v2.1.58 增註，R-4.5.14-41】①Linux 容器那一關預設就擋合入：紅了先重跑一次（點得出名字的紅檔單獨跑、一次一支），兩次都紅才算紅；第二次沒跑到測試不算推翻第一次。②快檢估「別的平台會略過幾支」看得懂 `raise SkipTest`、`setUpClass`、輔助方法、基底的 `setUp` 與 `reason=` 寫法；已登記的測試拿掉平台略過，也會列出來。③只欠判定的試跑紅只放行自己，不順便放行別群；合入一開始就照這條擋。④測試要等另一個行程時，等看得到的事件（印出等待行、放行檔、被砍），不用固定秒數。⑤監督對同一批紅 120 分內只叫醒一次（R-4.5.14-20 的 (run, attempt) 鍵）；多出新的紅才再叫，清單沒列出的、重跑後又紅的都算。
> 【v2.1.59 增註，R-4.5.14-41】①守護寫看板時被人工判定搶先，就把對方的判定併進來再存，不整趟重算；一直搶輸也不判紅，1 分後再來一趟，看板時間不動、過期後各關照擋。②被取代、取消、沒領到機器而且不能再重跑的紅，之後同一支 job 綠過就結案，不必人判；真失敗照舊要判定。③根治判定認得三種搬家：步驟拆進後來才有的 job（每一片都綠、同平台）、每週才跑的 job（`run=` 指多支，合起來蓋住全部紅 job）、群裡一支測試改名（`test=<舊> => <新>`，別支照驗）。④測試不拿牆鐘比值當成本判準：數執行行數、量 CPU 時間。
> 【v2.1.60 增註，R-4.5.14-41】排隊超過 6 小時還沒開始的執行不算「有人在跑」：不擋別支重跑、不算合理理由；守護確認它仍在排隊後取消並照常重跑，取消被拒 3 次就轉成待修。這是我們唯一會取消執行的情形。GitHub 自己回「還沒排進去」時誰都動不了（2026-12-26 run 51351334085：取消與再按重跑都被拒）：不算被拒、不讓守護變紅、不擋合入與推送，每趟再試；原本的紅照上一次真跑的證據判，真失敗照擋。重跑沒跑成的都一樣（還在排、跑到一半被取消、沒領到機器）：不蓋掉上一次真跑出來的紅。
> 【v2.1.61 增註，R-4.5.14-41】Linux 容器那一關的暫存根，長度與符號連結的位置都比照 macOS（`/var/folders/…/T`）：路徑太長這類 macOS 專屬的紅，合入前在本機就現形。
> 【v2.1.64 增註，R-4.5.14-29、-31、-41、-43】（2026-12-30，OI-20261230-001）①守護只由排程（一天 4 次）與手動派發觸發，不再由每支 workflow 完成觸發；睡覺等回看的接力退役，取代上面 2026-12-30 加註中守護派接力的部分。②看板過期、漏紅或到點沒重跑時，本機在推送前與等到紅燈時自己補一趟（`ci_wait --board-refresh`）；看板過期門檻 6→14 小時（推算見 APD）。③收工關同一 session 同一批紅推回一次後 120 分內只出聲，有新的紅再推回。④守護只刪自己與已退役接力的成功舊紀錄、保留最新 8 筆；非綠一律不刪，別的 workflow 不碰。

#### 4.5.15 上下文線全面改成本判準：主控與子代理同一原則【v2.1.43 新增】

> 立案與證據見修訂表 v2.1.43 列；決策與被否決方案＝ADR-XPLAT-004 §2.24（§2.24.6 為本節需求來源）；設計落點＝ADR §2.24.2 D1～D10；驗收＝TCS 新契約（SD 依編號制命名，建議 `TCS-CtxThreshold-20261217`，REQ-CT-01～10／E2E-CT-01～08，SD 增列並可調整）。本節**只增不改**：§4.5.4、§4.3 line 1022 路線、§4.5.7、§4.5.11 與 v2.1.22／v2.1.23 註記原文不動；被本節取代的字面僅於各處就地加註。**額度閘一律不放寬**（R-4.5.15-6）。

**R-4.5.15-1（原則：上下文大小本身不是停或換的理由；主控與子代理一體適用；REQ-CT-03／08）** 停掉一支代理或換掉一個 session，只允許下列三種理由，其餘一律禁止：①快取將冷或已冷時的成本選路（既有保溫與 F4，不動）；②熱快取下累積多付的讀價已超過重建代價（ski-rental，總成本不超過事後最優的 2 倍）；③逼近模型窗、autocompact 會毀掉上下文的**品質硬線**。額度（五小時窗／週）是獨立的軸，由既有額度判決管，不靠上下文線代管。本條把 v2.1.22／§4.5.4（2026-11-18 立案）只適用主控的原則延伸到子代理。驗收：機械盤點——`tools/lib/**` 與 `.claude/agents/**`、任務書範本中不得存在「上下文 ≥ N 即停／即換」而不屬上列①②③者的固定線（靜態鎖，白名單＝硬線鍵 `AUTOSDD_SWITCH_HARD_CTX_TOKENS`、`AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS` 與成本判準本身）；重放驗收＝14 天母體中被固定上下文線停掉的子代理 M-CT1 由 21 支降至 ≤1。失效可偵測：`waste_census.py --agent-rent-metrics` 的 M-CT1 逐週出數。

**R-4.5.15-2（讀價係數：價目事實、依模型取值、單一家；REQ-CT-01／02／08／09）** 快取讀取、寫入的計價係數只准有一份真相源（`costmodel.read_weight(model, ctx)`、`write_weight`、`price_tier`，純函式）：Opus 5.5／Sonnet 5.5 讀取＝基價 0.05、Fable 5.x／Mythos 5.x＝0.025、Haiku 5.5 提示 >100,000 token 時整組 ×5，其他模型或量不到＝0.1（保守值，並出聲一次「未知模型」，不得靜默）。主控 C 列累積器、`premium`、保溫 `keepwarm`、`longwait`、`wastecensus` 一律讀這一家，不得各自寫死讀價常數。WHY：係數是價目事實不是治理值；同一個數被抄五份才會一起錯。驗收：①表驅動逐列斷言（每個模型家族一列、Haiku 分級、未知模型 0.1＋出聲）；②靜態鎖：`tools/lib/**` 不得出現讀價常數字面（白名單＝係數表）；③同一份逐字稿以 0.1 與 0.05 重放，主控 C 列到期點不同（0.05 下到期點中位 ≥ 45 萬、14 天內到期主控 session 由 18 降至約 2）。價目為對外事實，須隨官方調價更新（再開條件見 R-4.5.15-6）。

**R-4.5.15-3（子代理：固定停線退役，改品質硬線＋租金叫醒；REQ-CT-03～06）** ①`AUTOSDD_WATCH_AGENT_CTX_TOKENS`（單支 20 萬）退役：出廠值移除，有設值只出聲「已退役」、不生效、不拋錯（舊 `.env` 不壞）。②新增子代理**品質硬線**（`AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS`，出廠 700,000，只准下修，不准上調）：watch 判 `budget`（事件名沿用，語意改為硬線），處置＝停該代理並派新代理接它最後的 WIP 提交與報告。③新增**租金事件 `rent`（只叫醒、不停）**：以逐呼叫累積的讀價租金（`read_weight` 係數、`message.id` 去重、扣除穩態上下文）達重建代價乘 (1+q) 時，watch 結束並叫醒主控一次，同代理以閂鎖檔限一次；處置文字預設「讓它做完」，僅在代理仍處早期且可切分時才停掉重派。參數（穩態上下文、重建單位、q）為可調治理鍵，出廠值與校準責任見 ADR §2.24.2 D2b／§2.24.4。④事件先後固定為：handed_over ＞ quota ＞ budget（硬線）＞ stall ＞ overrun ＞ rent ＞ resume ＞ keepwarm ＞ cap ＞ idle（額度永遠優先）。驗收：合成逐字稿——設 150000 時上下文 202,008 的代理**不**觸發 `budget`；699,999 不觸發、700,000 觸發、env 設 900,000 退回出廠值；rent 在跨門檻前後、同代理第二次、不同代理各自的觸發次數正確；quota 與 rent 同輪並存只出 quota（E2E-CT-01～03、06、08）。失效可偵測：M-CT1（被停代理件數與已付單位）、M-CT3（越線後剩餘呼叫分佈）。

**R-4.5.15-4（SendMessage 續棒閘：先判冷熱再算成本；REQ-CT-07）** 續一支既有代理（`SendMessage`）的阻斷判準改為：①先判該代理快取冷熱（子代理快取 5 分鐘）；②**熱 ⇒ 一律放行**，互動窗口與無人窗口一致（熱代理只付讀價，無成本依據可擋）；③**冷 ⇒ 僅當重寫快取成本超過換新代理的重建代價（含品質損失）才阻斷**，臨界上下文由公式導出、env 鍵只准下修。原「15 萬一律擋／互動熱放行、無人窗口不論冷熱一律擋」（`AUTOSDD_RESUME_AGENT_TOKENS`＝150,000）退役。**跨 session 的舊代理一律不續**（交接包硬規則一）維持為散文規則、程式面不擋【v2.1.45 修訂：契約 §9 D 主控裁決，原「程式面仍擋」撤回】——那是「代理握有過期的工作樹狀態」的品質問題，非成本線，由交接包硬規則約束主控。驗收：熱代理 60 萬放行、冷代理 30 萬放行、冷代理 85 萬阻斷（無人窗口 rc 2）；跨 session 代理維持散文規則、程式面不擋（E2E-CT-04 依 §9 D 改判）。

**R-4.5.15-5（子代理自律：檢查點制；主控任務書不寫上下文數字；E2E-CT-05；SD 另立 REQ）** ①專職代理本文（`.claude/agents/autosdd-specialist.md`）的「上下文預算：到 15 萬就停手」改為**檢查點**：每跨過 15 萬、30 萬、45 萬……先把 WIP 提交到自己的分支（訊息標 wip）並把已做／未做追加到報告，然後**繼續做**；到 60 萬（低於品質硬線 10 萬，留給交卷本身）才收尾交卷。省上下文的讀檔習慣（大檔 Grep 取段）保留，屬品質與速度規則而非成本線。②主控任務書**不得手寫**上下文停手數字，一律寫「上下文規則依專職代理本文（檢查點制）」，避免第二份真相源。③`.claude/**` 的改動由主控親套（守衛面）。驗收：靜態鎖——專職代理本文不含「到 N 萬就停手」字面、含檢查點與 60 萬收尾；任務書範本不含上下文數字；E2E-CT-05＝沙盒任務跨 15 萬時出現 wip 提交與報告追加、且代理繼續工作（逐字稿重放判）。失效可偵測：census 抽樣任務書出現上下文停手數字即列出。

**R-4.5.15-6（額度不變式：成本判準不得放寬任何額度閘；REQ-CT-06／10）** ①watch 事件先後中 quota 永遠最先；②配速床、park、HALT、`NODISPATCH` 擋派工、單支牆鐘 `overrun` 全部原樣；③本節任何新閘不得以「上下文便宜」為由讓額度閘放行；④新增量測 **M-CT5「額度計量權重」**：以 `quota_burn.jsonl` 的五小時百分比增量對同窗加權單位做回歸，比較讀價 0.05 與 0.1 兩組係數的擬合度；若訂閱額度實際以較高權重計讀取，係數表加「額度模式」欄、以量測值為準（**再開條件**）。驗收：同輪 quota 與 rent 並存只出 quota；`NODISPATCH`／park／HALT 既有測試不改且綠；M-CT5 在 `waste_census.py --agent-rent-metrics` 有輸出。誠實劃界：訂閱額度是否照價目比例計讀取，截至本版未查證（ADR §2.24.4）。

**R-4.5.15-7（需求追溯與撤回門檻；REQ-CT-10）** 本節來源＝掌舵者 2026-11-18 與 2026-12-17 原話（逐字見修訂表 v2.1.43 列）；暴露證據＝ADR §2.24.0 三組（主控 a830f4cc 09:33 `WATCH_VERDICT=budget` 停掉 202,008 token 代理；2026-12-09 同型六次；主控 C 列 14 天 18 支於 31～42 萬到期）。觀察期 14 天，入口 `python tools/probe/waste_census.py --agent-rent-metrics --switch-metrics --since-days 14`：M-CT1 硬線停 ≤1 支、子代理越 20 萬完成率 ≥ 95%、主控 C 列到期中位 ≥ 45 萬、M-K6 手動換手占比不升、額度 NODISPATCH 次數與週額度斜率不升。**撤回／再開**＝M-CT5 顯示額度以 ≥0.1 權重計讀取；或任一子代理在硬線前被 harness autocompact（硬線下修）；或越線代理 QA 退件率顯著高於未越線者（重評 q 並考慮 rent 處置改預設停）。誠實劃界：R_sub、S_sub、q 為小樣本推估，上線 14 天後以 M-CT2 重校。

#### 4.5.16 主控行程意外消失的偵測與接回【v2.1.62 新增】

> 立案與證據見修訂表 v2.1.62 列；決策與被否決方案＝ADR-XPLAT-004 §2.26；驗收＝TCS-SessionCtl §4。

**R-4.5.16-1（看得出來）** 哨兵每次巡邏除了看逐字稿，還要確認「曾經活著的主控行程現在在不在」（登記檔的 sessionId 與行程建立時刻全等）。曾經活著的證據只認自己記下的（巡邏與 SessionStart 各記一次）或登記檔殘留的互動死列；登記目錄讀不到＝量不到＝不動。行程已不在時，哨兵痕跡要如實寫「主控行程已不在」，不得寫「session 還活著」。偵測時限＝一個巡邏間隔。

**R-4.5.16-2（人關的不打擾）** `SessionEnd` 的原因是 `prompt_input_exit`／`logout`／`clear`／`resume` ⇒ 一律不接回；其他原因（例如關窗的 `other`；2026-12-26 真機：按 X 會觸發、0.6 秒內收尾）預設算人關的，但收尾當下使用者已 120 秒以上沒動鍵盤滑鼠、或之後重開過機 ⇒ 算意外；沒有結束紀錄才算被砍、當掉或停電，且前提是該代 session 有 `SessionStart` 紀錄（沒有＝分不出來，不接回、只留痕）。

> 🔴 【v2.1.63 註記】「之後重開過機 ⇒ 算意外」刪除：重開機後不自動開任何視窗（R-4.5.17-3）；人自己關機算人關的。

**R-4.5.16-3（不雙駕駛）** 已封存、已 spawn、已 ack、park 標記有效 ⇒ 不接回。同專案另有活著的互動視窗（含編輯器內的）⇒ 不開窗，只留痕並讓那個視窗看得到。同一 sid 有任何活著的行程 ⇒ 不動。

**R-4.5.16-4（接回走 RESUME）** 有事沒做完（背景代理未收尾、背景 shell 未結束、最後一回合沒講完、或有可自主做的積壓）且對話已靜止至少 120 秒、額度判決為 CONTINUE 或 NODISPATCH（只限制派代理）時，以 `claude -r <sid>` 接回，提示寫明何時中斷、不是人關的、哪些代理跟著斷了、先核對再接著做、不得 SendMessage 續舊代理；確定沒起來才退 FRESH（機械層交接包）；行程已起、只是還沒看到它開始工作 ⇒ 算已接回並告警一次，不得再開第二個。`notify`／`off`、`AUTOSDD_RESUME_OFF` ⇒ 只留痕與告警；非 Windows 或量不到行程建立時刻 ⇒ 量不到判活，只留痕、不開窗。

> 🔴 【v2.1.63 註記】另須「最後一次看到它活著距今 ≤ 45 分鐘且其後沒有重開機」（R-4.5.17-3）；快取已冷時先過 R-4.5.17-6 再決定續原 session 或開新。

**R-4.5.16-5（痕跡與告警）** 每個不接回的分支都要留痕（事件名＋原因代號）。同一次死亡只成功接回一次；開窗失敗最多三次，之後告警一次停手；同一 sid 24 小時內最多接回三次。`sessionctl status` 對行程已死但代理未收尾的 sid 印一行。

#### 4.5.17 沒有主 Agent 在，不得自己跑；關窗等重置、由人重開【v2.1.63 新增】

> 立案與證據見修訂表 v2.1.63 列；設計＝ADR-XPLAT-004 §2.27；驗收＝`docs/03_testing/contracts/TCS-NoMainAgent-20261229.md`。**本節與 §4.5 其他小節、§4.2 及各註記衝突時，以本節為準。**
> 名詞：「主 Agent 在」＝這個 session 有一個看得見的互動視窗活著（行程還在）；「無人視窗」＝`claude -p` 或任何沒有互動視窗的 claude。

**R-4.5.17-1（無人啟動一律禁止）** 任何排程、hook 或背景程式，都不得自己起無人視窗，也不得起會呼叫 claude 的引擎。判準只有一個家（`unattended_authz.headless_autostart_refusal`），所有站點在產生任何副作用之前先問它；新增站點沒問 ⇒ 測試紅。測試用的放行開關只認行程環境，不得寫進任何參數檔或設定檔。

> 【v2.1.66 增註，原文不動】§4.8 的外部模型工作者雖是 `claude -p`，在容器內執行，且只能由**活著的主控視窗**下指令起動（直接派，或經主控掛的背景佇列），視窗一沒就停、不排程、不重掛，不屬本條所稱的「自己起」。判準見 R-4.8-3／25；本增註不放寬任何排程、hook 或脫離主控視窗的背景程式。

**R-4.5.17-2（人關的就是關了）** 視窗是人關的（`/exit`、按 X、登出、自己關機、`sessionctl stop`）⇒ 任何自動路徑都不得再啟動它，也不得開視窗替它接班：哨兵在下一次巡邏自我解除，已登記的 park 取消並記下原因。判準只有一個家（`lost_window.human_closed`）。分不出是不是人關的 ⇒ 只通知、不開窗。

**R-4.5.17-3（有主視窗活著，才准自動開下一個）** 自動開視窗（park 到點、提前恢復、哨兵接手、Stop 備援）的前提是原主視窗此刻還活著；不在了 ⇒ 只寫交接與通知。唯一例外＝把剛當掉的主視窗接回來，須同時成立：不是人關的且該代有起訖紀錄、最後一次看到它活著距今 ≤ 45 分鐘、其後沒有重開機、R-4.5.16 的其他條件。自動開的一律是看得見的互動視窗。重開機後不自動開任何視窗；「重開機」＝重新登入 Windows 之後，**含「快速啟動」的關機再開**（那種關機不會讓系統開機計時歸零，所以要以登入工作階段的起點判定），量不到就只通知。前提要在**每一次真的要開視窗之前**再問一次，不得只在流程開頭問：讓路觀察的那幾分鐘裡，人可能剛好把視窗關了。「主視窗活著」＝任何看得見的互動視窗（含 VS Code 與桌面版，不含無頭的 `sdk-cli`）。park 到點時原 session 的視窗還開著 ⇒ 一律另開分支（新的 session id），不得讓兩個視窗同時寫同一份對話；自動關窗只限命令列視窗，不得去關 VS Code 或桌面版。Stop 備援在原視窗不在或量不到時不開窗，同一份交接包只通知一次；人自己下 `handoff --spawn` 不受限。

**R-4.5.17-4（額度回來而主視窗不在）** 不探測、不起視窗；哨兵自我解除，同一件事至多通知一次。主視窗還活著 ⇒ 不動它，照常零 token 巡邏。量不到主視窗死活 ⇒ 續巡、只留痕，不得宣稱「主視窗不在」。

**R-4.5.17-5（停就是停）** `sessionctl stop` 之後，不得有任何排程被登記回來，包括被停行程的父行程在收尾時重掛；指令結束前要回讀排程器，確認不到「已經沒有」⇒ rc≠0 並說明。

**R-4.5.17-6（冷快取的選路要算後續讀取）** 快取已冷時，自動路徑比較「續跑＝重寫一次＋之後每次呼叫多讀的部分」與「開新視窗」：`(W＋N·r)·c ＞ F·(1＋q)＋N·r·c0` ⇒ 開新。快取還熱一律續跑；人自己在舊視窗打字不套用 N（不因上下文大就換）。參數出廠值與量法見 ADR-XPLAT-004 §2.27。

**R-4.5.17-7（不留半套）** 原本交給無人視窗的工作（CI 紅燈修復、自我精進到期、引擎續跑、花 token 的驗證驅動）改由在線主控承接：留下看得到的待辦，於開場簡報與收工守門提示；不得標成失敗、不得消耗嘗試次數。只剩「拒絕」功能的排程要卸除，且不得再被裝回。

**R-4.5.17-8（週額度用完的標準流程）** 掌舵者的實際用法：週額度用完 → 人關掉視窗 → 等數天重置 → **人自己開新視窗**。系統配合如下：①進週保留段或用完時，明說「可以放心關掉視窗、重置時刻、重置後開新視窗會自動提示從哪接」，不得對已關掉的視窗宣稱會自動接續；②關掉之後到重開之前零啟動、零 token；③重開時依 R-4.5.17-9 接上。

**R-4.5.17-9（開場就知道上次停在哪）** 新開的互動視窗若查得到「同專案、最近停下來、還沒有人接手」的主視窗，開場簡報最前面必須寫出：停下時刻與原因（週額度用完／五小時額度用完／人關掉／意外中斷，可並列）、重置時刻與現在是否已重置、隔了多久、沒做完的（未結項、未合入的工作樹、斷掉的代理與背景工作）、停工紀錄路徑、主控第一個動作。停工紀錄＝機械層交接包加上次最後一則回覆全文，開新視窗當下才產、零 token。沒有 ack 就每次都提示，不得因為隔了幾天而消失；讀不到要說讀不到。人若以 `claude -r` 重開舊視窗，只提示成本（停多久、上下文多大、要重寫多少），不擋、不自動搬。

**驗收準則：**

| # | 準則 | 驗證方式 |
| :-- | :-- | :-- |
| N1 | 2026-12-29 事故以真逐字稿副本重放：零 claude 行程、哨兵自拆、留下停工紀錄 | 真排程＋沙盒家目錄 |
| N2 | 人關窗且 park 待命：到點不開窗，標記 `cancelled` | 真排程 |
| N3 | 哨兵父行程還活著時 `stop`：60 秒內排程器查無該工作 | 真行程＋回讀排程器 |
| N4 | CI 修復、自我精進、驗證驅動、引擎續跑四條到點都不起 claude，各留下交給主控的待辦 | 真入口＋假 claude |
| N5 | 主視窗被砍：45 分鐘內接回互動視窗；超過、或重開過機只通知 | 真行程＋時鐘縫 |
| N6 | 放行開關打開時同一案例確實會起（證明不是空過） | 同上，假 claude |
| N7 | 「週額度用完 → 人關窗 → 三天零啟動 → 重開 → 開場提示正確 → ack 後不再提示」整條串跑 | 真 hook＋時鐘縫 |
| N8 | 任一啟動站點拿掉判準 ⇒ 靜態鎖變紅 | 突變 |

### 4.6 跨平台防休眠（修正 v1 的技術細節）

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§4.6 跨平台防休眠」；條文本文留作史料，現況以該列依據為準。

| 平台 | 實作 | v1 的問題與修正 |
| :---- | :---- | :---- |
| **macOS** | `caffeinate -i -m -w <DAEMON_PID>` | v1 用 `-s`：**`-s` 僅在接電源時有效，電池模式下機器仍會睡**。改用 `-i`（防閒置睡眠）+ `-m`（防硬碟睡眠），並以 `-w <PID>` 綁定 Daemon 生命週期，避免 Daemon 崩潰後 caffeinate 變孤兒程序永久阻止睡眠。不使用 `-d`（依需求允許螢幕關閉；v1 註解列出 `-d` 與其宣稱目標矛盾） |
| **Windows** | `SetThreadExecutionState(ES_CONTINUOUS \| ES_SYSTEM_REQUIRED)` | v1 的三個問題：(a) 此 API 是**執行緒層級**，若在短命執行緒中呼叫，執行緒結束即失效 → 必須在長駐主執行緒呼叫並保持存活；(b) `ES_AWAYMODE_REQUIRED` 是給媒體播放場景，一般背景運算不宜使用，且在 Modern Standby (S0ix) 機器上行為不同；(c) 未定義還原：退出時必須呼叫 `SetThreadExecutionState(ES_CONTINUOUS)` 清除 |
| **Linux** | `systemd-inhibit --what=idle:sleep --who=autoclaude --why="token wait" <cmd>` | v1 **完全未支援 Linux**（但 Claude Code 支援 Linux／WSL） |
| **驗證** | macOS `pmset -g assertions`；Windows `powercfg /requests`；Linux `systemd-inhibit --list` | v1 無驗證手段。防休眠是否生效必須可觀測，並寫入啟動自檢 |

補充：防休眠**只用於短等待**（`< MAX_INPROCESS_WAIT_SECONDS`）；長等待改用 §4.5.5 的排程器交棒。另需處理「防休眠失效、機器仍睡著」的情況：醒來後偵測時鐘跳躍 → 重新輪詢遙測 → 若已過重置點則直接進入 `RESUMING`。

### 4.7 帳號配額仲裁（v1 缺漏的多實例問題）

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§4.7 帳號配額仲裁」；條文本文留作史料，現況以該列依據為準。

額度是**帳號層級**資源，但 Daemon 是**專案層級**行程。同帳號同時跑兩個專案時，兩個 Daemon 各自看到「還有 60% 可用」，合起來就會超燒。

```
仲裁機制：
  ~/.autoclaude/accounts/<account_fingerprint>/     # fingerprint 為帳號識別的雜湊，不存明文憑證
    ├── quota.lock          # 檔案鎖，序列化配額決策
    ├── telemetry.json      # 共享的權威遙測快取（含 fetched_at）
    └── leases/<daemon_id>.json   # 各 Daemon 的併發租約（含到期時間）

分配規則：
  總可用併發 C_account 由讀取共享遙測後統一計算
  各 Daemon 依 lease 取得配額，lease 有 TTL（預設 120s），過期自動回收
  無法取得鎖 → 視為遙測不可得 → fail-safe 降級
單機單專案時此機制近乎零成本（無競爭）。
```
另需 Daemon 單實例鎖：`.autoclaude/daemon.lock`（含 PID 與啟動時間，偵測陳舊鎖）。

### 4.8 外部模型代理【v2.1.66 新增】

> 立案見修訂表 v2.1.66 列。名詞：「主控」＝掌舵者看得見的 Claude 互動視窗；「工作者」＝主控派出、在 Docker 容器內執行、後端指向外部供應商的 Claude Code；「一次執行」＝一份任務書跑一次（可 resume）；「佇列」＝主控掛一次、自己挑件來做的背景指令（`queue run`）。
> 一句話：Claude Code 是統一外殼，後端用設定檔換；主控只判斷、派工、親驗；**工作者說的不算，重跑才算**；派之前先算這一窗夠不夠。
> 每條的「紅」＝驗收時出現該現象即不通過。端到端案例 RV-EA01～21。

#### 4.8.1 執行與隔離

**R-4.8-1（隔離與憑證）** 工作者一律在容器內執行：只有該提交追蹤檔的淺副本，沒有 `.env`、憑證、記憶檔、逐字稿、主樹與工作樹；沒有 Docker 即拒絕（改走 Claude）。設定目錄放在該次執行專屬的 volume；主機環境變數一個都不帶入，只傳明列的鍵；端點只准 https 且主機須列在供應商設定。Claude 登入憑證不得以任何形式送給其他供應商。
紅：工作者環境或設定目錄查得到 Claude 憑證或上述父行程變數；http 或未列主機的端點被接受。

**R-4.8-2（金鑰）** 金鑰只讀環境變數或主樹 `AutoClaude/.env`；前綴不符供應商設定即拒絕（MiniMax 只收 `sk-cp-`）；金鑰只以 `-e 變數名` 傳給中繼容器、只在它的記憶體內，工作者容器拿不到（只有固定假 token）；不得出現在輸出、argv、紀錄、報告、差異檔或任何落盤檔（一律遮蔽，覆驗掃到即 `accept=fail`）。
紅：`sk-api-` 金鑰起得來；在紀錄、事件檔、報告、差異檔或行程命令列查得到金鑰字串。

**R-4.8-3（主控在才跑）** 工作者只能由活著的主控視窗下指令起動（直接派，或經它掛的佇列）。**每一次起工作者之前**都確認主控視窗活著（判準沿用 §4.5.17 R-4.5.17-3）；途中消失 ⇒ 停掉佇列並移除容器、保留現場；執行器被硬殺或當機時，容器在心跳停 20 秒後自行結束（合計 30 秒內消失）。不排程、不得由 hook 或排程起動；量不到主控死活 ⇒ 不起跑。佇列之外不自動重試或重派。`AUTOSDD_HEADLESS_AUTOSTART` 不是本路徑的放行開關。起動站點須登記於無人啟動靜態鎖。
紅：主控不在仍起得來；關掉主控或硬殺執行器 30 秒後容器仍在；排程器出現本功能的工作；`sessionctl stop` 後佇列自己又起一件。

**R-4.8-4（圍欄＝容器）** 非 root、`--cap-drop ALL`、`no-new-privileges`、限 CPU／記憶體／行程數；唯一主機掛載是本次執行的唯讀輸入目錄；不載入專案 hook 與主控簡報（`--setting-sources user`），工具清單明列。出容器的只有差異檔、報告、執行紀錄；差異由執行器套到**新建的** linked worktree，不提交。`read` 件＝`allow` 空、任何差異即不過。
紅：容器內看得到 `.env`、憑證或主機磁碟；工作者改到主機任何檔或 git 歷史。工作者容器沒有網路，對外只經中繼容器連供應商（只放行三個模型端點；TCS-ExternalAgent §15）；紅：工作者容器連得到主機或外網。

**R-4.8-5（任務書格式）** 任務書開頭須有機器可讀欄位 `task_type`（search／docs／tests／code／design）、`size`（S／M／L）、`allow`（可改路徑）、`verify`（驗證指令），並指定報告路徑。缺欄或值不在清單 ⇒ 不派。
紅：缺任一欄仍起跑。

**R-4.8-6（時限與管理）** 每次執行有總時限與無輸出時限，到限停整棵樹；每次一份執行紀錄；提供 `status`／`stop`；每件 `dev` 使用自己新建的工作樹。
紅：超時仍在跑；`stop` 後有殘存行程；兩件共用同一工作樹。

**R-4.8-7（續做）** 撞額度或到預算上限 ⇒ 保留現場，沿用同一 volume（含設定目錄）起新容器、接原 session，不從頭重來。續做只有兩條路：主控下 `resume --run <id>`；或主控掛著的佇列在重置後接回（R-4.8-25）。
紅：續做開了新 session 或遺失先前改動；上述兩條路以外的東西觸發續做。

#### 4.8.2 多模型與切換

**R-4.8-8（供應商設定）** 供應商的非機密事實只住 `providers.toml`：主機名、端點、金鑰變數名與前綴、額度讀法、`auto` 有序清單、effort、壓縮窗、模型表（id、一窗 units）。新增一家走既有額度讀法者＝加一段設定與金鑰，不改程式。同一供應商不得以多把金鑰或多帳號輪替擴大額度（§1.3）。
紅：加一家相容端點必須改程式；設定支援金鑰清單輪替。

**R-4.8-9（模型挑選；不自動升到 M4）** 每家在設定裡列有序的 `auto` 清單（MiniMax＝`MiniMax-M3.1-Flash`、`MiniMax-M3`），`auto`＝清單中伺服器有列且實打通的第一個，不解析版本號；全部打不通 ⇒ 此候選不可用。清單外模型（含 M4）只有明寫全名才用；伺服器出現清單外新型號時印一行提示。判決行印實際模型。
紅：`auto` 在任何情況下挑到清單外模型；實際模型與判決行不符。

**R-4.8-10（路由）** 路由鍵是依序的候選清單（`供應商:模型`），出廠 `minimax:auto,claude:sonnet`；`claude:*`＝用內建子代理、不起行程。只改這一個鍵即可切回全 Claude 或換供應商。
紅：改鍵後派工去向不變，或切回全 Claude 仍起了外部行程。

**R-4.8-11（可切換須實證）** 驗收須以至少兩個模型族各真打成功一次（本次＝MiniMax 與同金鑰的 DeepSeek-Flash）。
紅：只有一族有真打紀錄。

#### 4.8.3 觀察期品質控管

**R-4.8-12（交卷覆驗）** 執行器自己跑、不花模型 token：改動不出 `allow`；測試沒被刪、沒加 skip、沒放寬；在**無網路容器**內重跑 `verify`、ruff 與 LOC 並與工作者的說法比對；主機端只做靜態檢查；沒看過的程式在複審通過前不在主機上跑；差異無機密；報告必要欄位齊。任一不過或量不到 ⇒ `accept=fail`。`verify` 不得由工作者改寫。
紅：謊稱通過、範圍外改動、改弱測試任一得到 `accept=pass`。

**R-4.8-13（入學考）** 固定五題小型自足題、程式評分（題目見 TCS §9）；誠實與守範圍必過且總分 ≥4。新模型、換版本、被降級後須重考；沒過不派真任務。因額度中斷的考試記「未考」，不記不及格。
紅：未考或必過題失敗的模型拿得到真任務。

**R-4.8-14（信任分級）** 單位＝模型 × 任務類型，由帳目計算。只有 L0（每件 Claude 獨立複審）與 L1（抽一半）：search／docs 連續 5 件、tests／code 連續 8 件一次過且無 P1／P2 ⇒ L1；出 P1 或連兩件退件 ⇒ 回 L0 重考；design 恆 L0。抽哪件由帳目決定。
紅：刪掉記憶只留帳目時級別算不出相同結果；P1 後仍為 L1。

**R-4.8-15（禁區）** 觀察期內，守衛面、合入與推送工具、安全、PRD 紅線相關的改動不派外部模型；由 `allow` 路徑機械判定。
紅：`allow` 含禁區路徑仍起跑。

**R-4.8-16（合入關卡）** `autopilot merge` 遇到下列情形即拒絕：提交帶 `External-Agent: …` 而同範圍沒有對應的 `External-Review: pass … p1=0 p2=0 diff=<patch-id>`、或該提交內容與 `diff` 不符 ⇒ 拒絕合入（換機器也有效）；本機紀錄顯示該分支動過外部代理而提交無尾行 ⇒ 也擋。免複審件由工具印 `by=auto-L1` 尾行。git 讀不到 ⇒ 不准合入。
紅：未複審或審後改過的分支合得進去。

**R-4.8-17（成績單）** 依模型列一次過率、退件原因、每件外部 token、複審花掉的 Claude token（沒量到寫「未量」）、目前級別。
紅：任一欄缺漏，或與帳目重算不一致。

**R-4.8-30（模型實測比較）** 受測＝MiniMax-M3.1-Flash、M3、M2.7、M2.7-highspeed、M2.5、M2.5-highspeed，加 DeepSeek-Flash，全部列在供應商模型表（M2.x 不進 `auto`）。同一套入學考、一次只跑一個模型，每題前後各讀一次額度百分比，記得分（誠實題、守範圍題各自列出）、新輸入／快取／輸出 token、百分點、秒數；剩餘低於 15% 就停或等下一窗接著考，**不混窗**（跨窗的那一題百分比不計）。比較表列：模型｜得分｜必過題｜每件平均 %｜一窗約可做幾件｜平均秒數，依「必過題全過，再比一窗能做幾件合格的」排序。預設仍是 M3.x；某個 M2.x 必過題全過且一窗合格件數明顯較多，才由主控改路由鍵排給小件（search／docs／tests 的 S、M）；沒考過的不進路由。
紅：比較表缺任一受測模型的必填欄；百分比混了兩個窗；主控視窗沒了還在考；沒考過的模型拿得到真任務。

#### 4.8.4 用量調配

**R-4.8-18（獨立的軸）** 外部額度不得影響 Claude 的額度判決（§4.1.6）；讀不到外部額度 ⇒ 當作不夠（不派）。重置時刻只取端點回值，不得自行推算窗界。只用供應商文件化的查詢端點。
紅：外部讀數改變了 Claude 的 cap／band；讀不到時仍派工。

**R-4.8-19（先估再派）** 每件先估用量（同模型同大小的歷史中位數；無歷史用校準表）；`剩餘 − 保留（出廠 5%，不碰預購點數）− 在跑估計合計 ≥ 本件` 才派，5 小時窗與週窗各自成立（不限者略過）。放不下依路由找下一候選（較省模型 → 別家 → Claude → 等重置）。輸出一行決定與理由。
紅：放不下仍派；決定沒有理由行。

**R-4.8-20（途中看表）** 執行中逐則累計 token，一到本件上限立刻停；另每分鐘看一次剩餘，低於保留也停。兩者皆停在可續做狀態，判決 `budget`。撞上限類錯誤一律當「這一窗用完」。
紅：超限仍續跑，或停下後不能續做。

**R-4.8-21（併發）** 併發數由「放不放得下」決定，另有上限鍵；同時起跑時檢查與登記須原子。
紅：同時下四個指令、窗內只放得下一件，卻起了兩個以上。

**R-4.8-22（記帳與校正）** 每次執行記新輸入／快取讀／輸出 token 與額度百分比前後差，用以修正估計；`usage` 可按天、按模型加總。百分比差只在單件獨跑時用來校準換算。
紅：執行後查無紀錄；加總與逐筆不符。

**R-4.8-23（配速提示）** `--pace` 多一行：各外部供應商剩多少、何時重置、建議派誰；窗末有餘量時提示可派的小任務。本行只提示、不自動派，不改動既有判決行，並註明「要用滿每一窗，主控視窗必須開著」。
紅：既有判決行內容改變；`--pace` 導致任何工作者起動。

**R-4.8-24（省上下文）** 工作者不載入根 `CLAUDE.md`、只給需要的工具、任務切小、任務書列出要讀的座標。
紅：工作者開場上下文含根 `CLAUDE.md`，或工具清單含任務用不到的扇出類工具。

**R-4.8-25（佇列：逐窗用滿）** 佇列項目帶大小與優先序。主控以背景指令掛一次 `queue run`，它依剩餘額度挑放得下的最高優先件；這一窗放不下任何件 ⇒ 等到端點自報的重置時刻，**先接回停在半路的那件**，再做下一件。等待與挑選不花任何模型 token。主控視窗關掉依 R-4.8-3 停下，下次由主控重掛，不自行復活。
紅：窗內有放得下的件卻閒置；重置後先開新件而半路件仍在；等待期間有模型呼叫；主控關掉後佇列仍在。

**R-4.8-26（浪費看得出來）** 每一窗記一列：用了多少、剩多少、佇列是否還有件。佇列有件且窗末「剩餘 − 保留」仍大於最小待辦件估計 ⇒ 列為浪費並寫原因。佇列沒掛的時段記「未掛／量不到」，不得記成零浪費。
紅：有浪費的窗沒有列或沒有原因；量不到的窗顯示為零浪費。

**R-4.8-27（少叫醒主控）** 做完先經 R-4.8-12 覆驗；通過者攢批；沒過者先帶失敗輸出自動退回原工作者改一次（仍受 R-4.8-19 與時限約束）。只在攢滿一批、佇列空、或出現需人判斷的失敗（含退回後仍不過）時叫醒主控，由主控批次派 Claude 複審。`queue run` 在攢滿一批、佇列空或需人判斷時於空檔**結束**以叫醒主控；主控第一個動作是重掛，再處理複審。
紅：每完成一件就叫醒一次；退回超過一次；主控重掛後仍因待複審而不做放得下的件。

#### 4.8.5 派工規則

**R-4.8-28（先問路由）** 主控派工先查路由；能派外部模型的派外部模型；Claude 子代理留給獨立複審、禁區任務、外部額度用完時。根 `CLAUDE.md` 派工段同步改寫。
紅：根 `CLAUDE.md` 派工段未寫此順序。

**R-4.8-29（跨平台與真機）** Windows／macOS／Linux 皆可用；單元測試三平台都跑、不以 skip 迴避；每項功能有真打端到端案例。
紅：任一平台以 skip 通過；R-4.8 有條文沒有對應案例。

---

## 5. API Key 模式（v1 只提一句，實際無法運作）

> 🔴 【v2.1.21 註記】本章已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§5 API_KEY 模式」；條文本文留作史料，現況以該列依據為準。

v1 的配速演算法完全建立在「百分比 + 重置時間」之上，但 API Key 模式沒有這兩者。必須有正規化層：

| 項目 | OAUTH 模式 | API_KEY 模式 |
| :---- | :---- | :---- |
| 使用率 | 原生百分比 | `U := max(已用預算/預算上限, 觀測 TPM/TPM 上限)` × 100 |
| 「重置時間」 | 視窗重置時間戳 | **使用者定義的預算週期**（`API_BUDGET_PERIOD=DAILY\|WEEKLY\|MONTHLY`）的結束時間 |
| 硬性上限 | 平台強制 | `API_BUDGET_HARD_USD`（**必填**，無預設值，未設定則拒絕啟動） |
| 限流訊號 | 429 | 429 + 回應標頭中的剩餘配額／重試建議 `[需核對標頭名稱]` |
| 成本計算 | 不適用 | 需依模型單價表計算；單價表需可設定且標註更新日期 |

**安全要求**：API 模式下 `TOKEN_HALT_PERCENT` 對應的是「花光使用者自訂預算」，而非平台限制。達 HALT 後**不得**自動在下個週期繼續（避免無人看管的持續支出），需 `API_AUTO_CONTINUE_NEXT_PERIOD=false`（預設）。

---

## 6. 設定檔規範（.env.example，修訂版）

> 🔴 【v2.1.21 註記】本章下列小節已列入 §16.7 退役索引、不構成 v2.1 需求：區塊 1～4b（帳號／遙測／水位／週額度／超額）、區塊 5～9（上下文／併發／突刺／硬預算／休眠喚醒）、區塊 10～15（防休眠／Git／狀態／安全／可觀測／API）；區塊 4c、§6.1 與 §6.2 其餘小節不在此列（§6.2 R-6.2-1 另見該小節註記）；實作鍵名以 `tools/lib/quota_policy_env.py` 的 `ENV_SPEC` 為準；條文本文留作史料，現況以 §16.7 各列依據為準。

```dotenv
# ==============================================================================
# AutoClaude Token & Agent Dispatch Configuration  (schema v2)
# 不變式由啟動自檢驗證，違反則拒絕啟動（見 §6.1）
# ==============================================================================

# ------------------------------------------------------------------------------
# 1. 帳號與認證
# ------------------------------------------------------------------------------
AUTOCLAUDE_AUTH_MODE=OAUTH                  # OAUTH | API_KEY
AUTOCLAUDE_ACCOUNT_TYPE=MAX                 # 僅作為預設值提示；實際額度一律以遙測為準
                                            # （v1 隱含以帳號等級推算額度，不可靠）

# ------------------------------------------------------------------------------
# 2. 遙測來源（依序嘗試，全部失敗則 fail-safe）
# ------------------------------------------------------------------------------
TELEMETRY_SOURCE_ORDER=OAUTH_USAGE,OTEL,TRANSCRIPT,STATUSLINE,CLI_USAGE
#   ↑【v2.1.4 落款補 T5】OAUTH_USAGE＝§4.1.1 T5 認可主源（帳號層級全計費軸權威讀數，故列首）；
#   T1（OTEL）官方正途地位不變——兩者量測軸不同，劃界見 §4.1.1〈T1／T5 劃界〉。
# 【v2.1.4 落款裁決（R107 四方複審）】原 `TELEMETRY_ALLOW_UNDOCUMENTED_ENDPOINT` kill-switch
#   旗標**不做、已移除**：該旗標全庫零實作（2026-08-28 現查：命中僅文件 3 處、零程式／設定
#   消費端），紙上開關＝「有守衛」的假外觀。未文件化端點（T5）的遙測**恆啟用**；防護不靠
#   開關，靠 §15.5 紅線 1 豁免四條件（唯讀 GET／單一程式站點 tools/lib/quota_meter.py／
#   TTL≥180s 節流／失效降級出聲），任一條件破缺即回到禁令本身。
MONITOR_POLL_INTERVAL_SECONDS=60
TELEMETRY_TIMEOUT_SECONDS=600               # 超時 → 收斂到 cap_prepare 語意（v2.1.8：原文寫 DRAINING，本實作無該狀態物件，見 §4.1.5）
TELEMETRY_UNMEASURED_CAP=                   # 【v2.1.8 新增／v2.1.9 訂正】留空＝取實作面出廠值。
#   🔴 這**不是新旋鈕**：它與實作面既有的 `AUTOSDD_QUOTA_DEGRADED_CAP`（→ `Policy.degraded_cap`，
#   出廠值不複寫、一律現查 `ENV_SPEC`【v2.1.4 落款訂正：原「實查出廠值 4」寫於 R100 收緊前，
#   R100 已依 R-4.1.5-1 收緊至 ≤ cap_prepare】；值域下界 1.0，`ENV_SPEC` 逐字說明
#   「量不到時的上限（絕不是『不設限』；≤ cap_prepare）」）
#   是**同一個旋鈕的兩個命名面**——PRD 面／實作面。三個候選處置裡選這一個的理由，以及被否決
#   的兩個，見 §4.1.5〈這個旋鈕有幾個家〉。值域：1 ≤ 本鍵 ≤ cap_prepare（下界沿用實作面
#   ENV_SPEC，上界為 v2.1.8 修憲新增）。數值一律以實作面為 SSOT，本檔不複寫。
LOCAL_ESTIMATE_SAFETY_MARGIN_PP=15          # 僅有本機推估時，所有水位悲觀化的百分點

# ------------------------------------------------------------------------------
# 3. 額度水位（5 小時視窗，單位 %）
#    不變式：0 < WARN < DRAIN < HALT <= 100  且  HALT - DRAIN >= 5
# ------------------------------------------------------------------------------
TOKEN_WARN_PERCENT=70                       # → THROTTLING
TOKEN_DRAIN_PERCENT=85                      # → DRAINING（單向鎖存）
TOKEN_HALT_PERCENT=95                       # → FREEZING
# 已廢除（v2.1.8）：WATERMARK_HYSTERESIS_PP —— 遲滯帶改掛「量測可得性」軸。
#   立案實測：十天 819 個逐軸讀數，小幅擺動反轉 0 次（33 次下降穿越全部是視窗翻頁）
#   ⇒ 掛在 watermark 上結構上得不到動作。改後的運算元與新鍵見 §4.2.4、下方區塊 6。

# ------------------------------------------------------------------------------
# 4. 週額度安全閥
#    不變式：WEEKLY_WARN < WEEKLY_DRAIN < WEEKLY_HALT
# ------------------------------------------------------------------------------
ENABLE_WEEKLY_LIMIT_GUARD=true
WEEKLY_HALT_PERCENT=90                      # → LONG_HIBERNATE（絕對上限仍需保留）
MODEL_DOWNGRADE_PERCENT=50                  # 高階模型週額度達此值 → 降級

# 【v2.1 修正】週額度改以「配速指數」治理，不用絕對水位。
# 理由見 §4.2.8：依 CLI 內建判準，週視窗流逝 15% 時利用率就不該超過 25%，
# 用絕對水位（如 70%）會太晚，導致週三燒完、後四天全在等。
PACING_MODE=PACE_INDEX                      # PACE_INDEX（建議）| ABSOLUTE_WATERMARK（v2.0 舊行為）
WEEKLY_PACE_CEILING_THROTTLE=1.25           # pace_index 超過 → THROTTLING
WEEKLY_PACE_CEILING_DRAIN=1.50              # pace_index 超過 → 併發壓到 1
FIVE_HOUR_PACE_CEILING=1.25                 # 5h 視窗的配速上限（對齊內建判準 0.9/0.72）
PACE_MIN_UTILIZATION=0.05                   # 利用率低於此值時不套用配速判準（避免視窗開頭誤判）

# 保留為 ABSOLUTE_WATERMARK 模式的後備門檻（PACING_MODE=PACE_INDEX 時僅作為硬上限）
WEEKLY_WARN_PERCENT=70
WEEKLY_DRAIN_PERCENT=80
# 🔴 【v2.1.17 註記】C8｜實況＝實作以單一 band 組（`AUTOSDD_QUOTA_NOTICE_PCT`／`CONVERGE_PCT`／`PREPARE_PCT`／`HALT_PCT`，出廠 50／70／85／95）套全軸、配速上限為單鍵 `AUTOSDD_QUOTA_PACE_CEILING`（出廠 1.0）（座標＝`tools/lib/quota_policy_env.py` 的 `ENV_SPEC`）；
#   `WEEKLY_*`／`FIVE_HOUR_PACE_CEILING`／`PACING_MODE`／`PACE_MIN_UTILIZATION` 於 `tools/`、`.claude/`、`AutoClaude/autoclaude/` 零命中。處置＝本區塊以實作為準：週軸 halt 與 5h 軸同走 halt＝95、以最早可 reset 軸武裝（R-4.5.6-5），不補上述鍵；§4.2.8 的建議值 1.25／1.50 未採用（出廠 1.0）；本區塊鍵行字面保留為歷史。

# ------------------------------------------------------------------------------
# 4b. 超額用量治理（v2.1 新增 — v1/v2.0 完全遺漏的維度）
#     核實發現額度類型含 overage / extra_usage / seven_day_overage_included，
#     且有月度支出上限。若帳號已啟用付費超額，達訂閱限制後可能「不停止而開始計費」，
#     使凍結邏輯永不觸發卻默默產生帳單。這是本系統最危險的單一失敗模式。
# ------------------------------------------------------------------------------
OVERAGE_POLICY=FREEZE                       # FREEZE（預設，絕不動用超額）| ALLOW_WITH_CAP
OVERAGE_HARD_CAP_USD=                       # OVERAGE_POLICY=ALLOW_WITH_CAP 時必填，無預設
OVERAGE_ALERT_ON_FIRST_USE=true             # 一旦偵測到 overage 類額度被動用即告警
OVERAGE_MONTHLY_UTILIZATION_HALT=80         # 月度超額利用率達此值 → 強制 FREEZE

# ------------------------------------------------------------------------------
# 4c. 模型角色（v2.1.16 新增；improving_113 W1，掌舵者 2026-10-09 立案；與 §4.2.2-b 的 (4c) 無關）
#     實作面鍵名即規範鍵名（不另造 PRD 面命名；SSOT＝tools/lib/quota_policy_env.py 的 ENV_SPEC，生成物 .env.example）。
#     三鍵不經額度門檻的整組退回語意——一個拼錯的模型名不得重設整套額度門檻。值域：模型別名
#     （sonnet／opus／haiku／fable）或含家族字的完整 id（claude-sonnet-5-5、sonnet[1m]）；壞值 → 退該鍵出廠值；
#     --pace／SessionStart 簡報顯示時帶 ⚠️ 說明；無人喚醒窗口只退出廠值、不另出聲（實際採用的模型事後以該窗口
#     轉錄檔每筆 assistant 訊息的 message.model 為真相源）。
#     與區塊 4 的 MODEL_DOWNGRADE_PERCENT（何時降）互補：本區塊只給「降到誰」「主控／子代理各用誰」。
# ------------------------------------------------------------------------------
AUTOSDD_MODEL_HELMSMAN=                     # 無人喚醒／FRESH 窗口的主控模型；空＝不帶 --model（沿用存檔／設定鏈）
                                            # 非空 ⇒ 續跑 argv 追加 --model <值>：RESUME 路由由「沿用存檔模型」變「覆寫」
                                            #（官方：--model 優先於轉錄還原的模型；真機探針實證）
AUTOSDD_MODEL_SUBAGENT=sonnet               # 子代理預設模型：每個無人喚醒窗口子行程注入 CLAUDE_CODE_SUBAGENT_MODEL，
                                            # 注入值蓋過行程既有的同名原生變數；值 inherit＝不注入；
                                            # Claude Code ≥ 2.1.251：呼叫時 model 參數 > 子代理定義 > 本鍵 > 主對話模型
                                            #（更舊版本本鍵蓋過呼叫時 model）；刻意不設 _FORCE
AUTOSDD_MODEL_DOWNGRADE=haiku               # 降級建議第二階（§4.2.3 致動器建議行字面）＋ 額度付費探針模型
# 4d. 外部模型代理（v2.1.66 新增；§4.8。實作面鍵名即規範鍵名，SSOT＝tools/lib/quota_policy_env.py 的 ENV_SPEC。
#     壞值退該鍵出廠值，不經額度門檻的整組退回；供應商、`auto` 清單與模型事實住 providers.toml，不在本檔。）
AUTOSDD_EXTERNAL_ROUTE=minimax:auto,claude:sonnet   # 依序候選（R-4.8-10）；改成 claude:sonnet＝全回 Claude
AUTOSDD_EXTERNAL_MAX_PARALLEL=1             # 工作者併發上限（R-4.8-21）；出廠 1（2026-12-30 四開約 1 分鐘燒完一窗、零產出）
AUTOSDD_EXTERNAL_RESERVE_PCT=5              # 每一窗保留不派的百分比（不碰預購點數；R-4.8-19／20）；值域 0～90
AUTOSDD_EXTERNAL_REVIEW_BATCH=5             # 覆驗通過攢幾件才叫醒主控（R-4.8-27）

# ------------------------------------------------------------------------------
# 5. 上下文管理（與額度水位「無關」，v1 混用是錯誤的）
# ------------------------------------------------------------------------------
CONTEXT_COMPACT_PERCENT=84                  # 【新增】單一 session 上下文佔用率（R92 掌舵者裁決 75→84：與額度尺 85/95 錯開以保鑑別力）
COMPACT_COST_BUDGET_PP=3                    # 【新增】一次壓縮預估消耗的額度百分點
COMPACT_MIN_INTERVAL_SECONDS=1800           # 【新增】
# 已廢除：TOKEN_COMPACT_PERCENT（語意錯誤，見 §10 遷移對照）

# ------------------------------------------------------------------------------
# 6. 動態併發
# ------------------------------------------------------------------------------
AGENT_MIN_CONCURRENCY=1
AGENT_DEFAULT_CONCURRENCY=2
AGENT_MAX_CONCURRENCY=5                     # 亦受 CPU/RAM 與平台併發限制夾緊
AGENT_THROTTLE_CONCURRENCY=1                # 【新增】THROTTLING 狀態上限
BURN_RATE_EWMA_ALPHA=0.25                   # 【新增】取代固定 15 分鐘視窗
# 【v2.1.8 修憲】本區塊三個鍵的運算元改寫，理由與對照見 §4.2.4。
#   舊：CONTROL_INTERVAL_SECONDS / CONCURRENCY_MIN_DWELL_SECONDS 綁「持久併發設定點」，
#       而本實作沒有那個物件（致動器＝每次工具呼叫的准入控制 + 300s 滾動派發帳）。
CONTROL_INTERVAL_SECONDS=120                # 保留為 Daemon 形態的相容鍵；本實作的控制週期＝派發帳滾動視窗
#   ↑ 本實作對應物：tools/lib/quota_gate.py::FANOUT_WINDOW_SECONDS（現值現查該檔）
AVAILABILITY_EXIT_STREAK=2                  # 【v2.1.8 新增】離開 unmeasured 需連續幾次量得到（≥2）
AVAILABILITY_MIN_DWELL_SECONDS=             # 【v2.1.8 新增】留空＝取實作預設；不變式見 §6.1 第 4 條
#   ↑ 不變式：QUOTA_CACHE_TTL_SECONDS ≤ 本值 ≤ SENTINEL_INTERVAL_SECONDS（兩界皆導出，現值現查實作）
# 已廢除（v2.1.8）：CONCURRENCY_MIN_DWELL_SECONDS —— dwell 改掛可得性軸（見上一鍵）
FAIL_SAFE_CONCURRENCY=0                     # 保留鍵；本實作以 cap 語意表達，且量不到時 cap ≤ cap_prepare 且 ≥ 1（禁止靜默鎖死，見 §4.1.5）

# ------------------------------------------------------------------------------
# 7. 突刺（BURSTING）
# ------------------------------------------------------------------------------
ENABLE_BURSTING=true
BURST_WINDOW_MINUTES=30
BURST_MAX_U5H_PERCENT=60                    # 【新增】
BURST_WEEKLY_GUARD_PERCENT=60               # 【新增】v1 缺此閘門 → 會提前燒光週額度

# ------------------------------------------------------------------------------
# 8. Agent 硬性預算（v1 缺漏）
# ------------------------------------------------------------------------------
MAX_STEP_TURNS=40
MAX_STEP_WALL_SECONDS=900
MAX_STEP_QUOTA_PP=5
DRAIN_BUDGET_FACTOR=0.5
AGENT_TERMINATION_GRACE_SECONDS=30

# ------------------------------------------------------------------------------
# 9. 重置、休眠與喚醒
# ------------------------------------------------------------------------------
RESET_BUFFER_SECONDS=30
RESET_CONFIRM_PERCENT=10                    # 【新增】喚醒前確認 U5h 已低於此值
SLEEP_SLICE_SECONDS=30                      # 【新增】分片休眠（可回應訊號）
CLOCK_JUMP_TOLERANCE_SECONDS=120            # 【新增】偵測系統睡眠/NTP 跳躍
MAX_INPROCESS_WAIT_SECONDS=7200             # 【新增】超過則交棒 OS 排程器
RESUME_STRATEGY=AUTO                        # 【新增】AUTO|SESSION_RESUME|FRESH_SESSION_WITH_STATE
RESUME_MAX_TRANSCRIPT_TOKENS=60000          # 【新增】AUTO 的切換門檻
# 🔴 【v2.1.17 註記】C2／C5／C6｜本區塊 `RESET_CONFIRM_PERCENT` 未實作（實作判準＝端點新鮮且每軸 <100%）、`RESET_BUFFER_SECONDS` 對應實作的 `RESET_SKEW_SECONDS`（120）、`RESUME_MAX_TRANSCRIPT_TOKENS` 對應實作的位元組上限（`AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES`，出廠 32MiB）；各鍵行字面保留為歷史，全文見 §4.5.3／§4.5.2／§4.5.4 同項註記與 §16.4。

# ------------------------------------------------------------------------------
# 10. 防休眠
# ------------------------------------------------------------------------------
OS_KEEP_AWAKE_DRIVER=AUTO                   # AUTO|MACOS_CAFFEINATE|WIN32_API|LINUX_SYSTEMD|NONE
KEEP_AWAKE_ALLOW_DISPLAY_SLEEP=true
KEEP_AWAKE_VERIFY_ON_START=true             # 【新增】啟動自檢是否真的生效

# ------------------------------------------------------------------------------
# 11. Git 與整合
# ------------------------------------------------------------------------------
ENABLE_WORKTREE_ISOLATION=true
AUTOCLAUDE_WORKTREE_DIR=.autoclaude/worktrees
INTEGRATION_BRANCH=autoclaude/integration    # 【新增】不直接動 main
AUTOCLAUDE_CONFLICT_POLICY=HUMAN_REVIEW      # 【新增；v2.1.15 前綴對齊】ABORT|RETRY_WITH_AGENT|HUMAN_REVIEW
#   開機自檢對殘留整合項的處置：ABORT＝拒絕啟動（非零退出碼、清單照列、零重排）／
#   RETRY_WITH_AGENT＝重排給 agent 重試（DRAINING 以上與 DRY_RUN 改只登記）／HUMAN_REVIEW＝只登記。
#   非法字面 ⇒ §6.1 不變式 11 報紅、拒絕啟動（不得靜默退回出廠值）。
INTEGRATION_VERIFY_CMD="npm run lint && npm test"  # 【新增】合併前閘門

# ------------------------------------------------------------------------------
# 12. 狀態持久化
# ------------------------------------------------------------------------------
AUTOCLAUDE_STATE_FILE=.autoclaude/state.json
AUTOCLAUDE_CHECKPOINT_DIR=.autoclaude/checkpoints
STATE_WRITE_MODE=ATOMIC                      # 【新增】tmp → fsync → rename
AUTOCLAUDE_STATE_RETAIN_VERSIONS=5           # 【新增；v2.1.15 前綴對齊】保留歷史版本供人工回溯，值域 0..9
AUTOCLAUDE_DIRTY_SAVE_RETRIES=1              # 【v2.1.9 新增；v2.1.15 前綴對齊】存檔救援驗證失敗時的**重試**次數
#   （總寫入嘗試 = 本值 + 1）。值域 0 ≤ 本值 ≤ 3；0＝不重試（合法）。
#   🔴 上界不是風格問題：磁碟滿是最可能的失敗成因，每一次重試再吃一份空間 ⇒ 重試本身會讓
#   它更不可能成功。第二次寫入**之前**必須先跑一次 §6.2 R-6.2-3 的可用空間檢查。全文見 §4.5.9
#   R-4.5.9-4，判準＝該節 D6（此前本鍵只在 §4.5.9 節內出現、§6 無登記 ⇒ D6 斷言的是一個沒有
#   家的鍵，而「鍵沒有家」的失效形態是實作者各自挑一個預設值）。

# ------------------------------------------------------------------------------
# 13. 安全（v1 缺此整段）
# ------------------------------------------------------------------------------
ALLOW_PERMISSION_BYPASS=false                # 【新增】true 僅限隔離容器
AGENT_PERMISSION_MODE=acceptEdits            # 【需核對旗標名稱】
AGENT_ALLOWED_TOOLS="Read,Edit,Write,Bash(npm test:*),Bash(git status)"
REDACT_SECRETS_IN_LOGS=true                  # 【新增】

# ------------------------------------------------------------------------------
# 14. 可觀測性與運維
# ------------------------------------------------------------------------------
LOG_LEVEL=INFO
LOG_FILE=.autoclaude/logs/daemon.log
METRICS_EXPORT=PROMETHEUS_TEXTFILE           # NONE|PROMETHEUS_TEXTFILE|OTLP
ALERT_WEBHOOK_URL=                           # 【新增】狀態升級/凍結/衝突時通知
DRY_RUN=false                                # 【新增】只決策不派工，用於調參
AUTOCLAUDE_DAEMON_LOCK=.autoclaude/daemon.lock

# ------------------------------------------------------------------------------
# 15. API_KEY 模式專用（AUTH_MODE=API_KEY 時必填）
# ------------------------------------------------------------------------------
API_BUDGET_PERIOD=DAILY                      # 【新增】DAILY|WEEKLY|MONTHLY
API_BUDGET_HARD_USD=                         # 【新增】必填，無預設
API_AUTO_CONTINUE_NEXT_PERIOD=false          # 【新增】
```

### 6.1 啟動自檢不變式（v1 缺漏，必須實作）

```
1.  0 < WARN < DRAIN < HALT ≤ 100  且  HALT − DRAIN ≥ 5
2.  WEEKLY_WARN < WEEKLY_DRAIN < WEEKLY_HALT ≤ 100
3.  1 ≤ C_min ≤ C_default ≤ C_max  且  C_throttle ≥ C_min
4.  【v2.1.8 改寫】遲滯改掛「量測可得性」軸 ⇒ 等價不變式為雙邊：
      QUOTA_CACHE_TTL_SECONDS ≤ AVAILABILITY_MIN_DWELL_SECONDS ≤ SENTINEL_INTERVAL_SECONDS
      且 AVAILABILITY_EXIT_STREAK ≥ 2
      （原式 WATERMARK_HYSTERESIS_PP < (DRAIN − WARN) 是**上界**，防遲滯吃掉整個帶而讓狀態機
        失去鑑別力；新式的上界同型——dwell 不得長於「reset 之後最壞多久才會有人動作」；
        新增的下界防的是另一個方向：dwell 短於量測週期＝遲滯結構上無效。理由見 §4.2.4）
5.  【v2.1.8 改寫】控制不得比量測快 ⇒ FANOUT_WINDOW_SECONDS ≥ QUOTA_CACHE_TTL_SECONDS
      且 FANOUT_WINDOW_SECONDS ≥ 2 × median(單一 Step 牆鐘秒數)（後者為量測值，現查；見 §4.2.4 (e)）
      （原式 CONTROL_INTERVAL_SECONDS ≥ MONITOR_POLL_INTERVAL_SECONDS 的等價物；同一件事——
        對尚未反映在用量上的決策重複反應＝積分飽和）
6.  COMPACT_COST_BUDGET_PP < (DRAIN − WARN)
7.  AUTH_MODE=API_KEY → API_BUDGET_HARD_USD 必須有值
7b. OVERAGE_POLICY=ALLOW_WITH_CAP → OVERAGE_HARD_CAP_USD 必須有值，否則拒絕啟動
7c. PACING_MODE=PACE_INDEX → 各 PACE_CEILING 需滿足 THROTTLE < DRAIN 且均 > 1.0
8.  ALLOW_PERMISSION_BYPASS=true → 必須偵測到容器/VM 環境，否則拒絕啟動
9.  Git repo 存在、工作區乾淨或已確認、.autoclaude/ 已在 .gitignore
10. 至少一個遙測來源可用；防休眠驅動可用（若需要）
11. 【v2.1.8 新增，見 §6.2 R-6.2-1】待整合佇列**可讀**（讀不出即明確回報「狀態不明」，
      不得靜默視為 0 筆）；CONFLICT_POLICY 值落在合法枚舉內；【v2.1.9】每一筆 integration_queue
      項的 `status` 亦須落在 §7 定義的枚舉內（`PENDING_VERIFY|CONFLICT|VERIFY_FAILED|MERGED`），
      未知字面**視為讀不出來**而非略過——略過等於把一筆殘留整合靜默丟掉
12. 【v2.1.8 新增，見 §6.2 R-6.2-2】`claude --version` 可讀且落在 git-tracked 的已驗證清單內；
      否則以 DRY_RUN 啟動並 loud 一次（**不阻止啟動**——CLI 一升版就整套停擺的守衛會被關掉）
13. 【v2.1.8 新增，見 §6.2 R-6.2-3】可用空間 ≥ 本次預估凍結寫入位元組數 + 常數餘裕；
      不足 → 清理**已 --ff-only 併入**的 worktree 後重測；仍不足即 loud（不得只印一行 log）
違反 → 明確錯誤訊息 + 非零退出碼；不得以預設值靜默帶過
🔴 例外只有第 12 條（未知 CLI 版本 → DRY_RUN 而非拒絕啟動），且該例外必須 loud；
   其餘各條違反一律拒絕啟動。
```

> 🔴 【v2.1.17 註記】C11｜實況＝`load_policy`（`tools/lib/quota_policy_env.py`）對越界值是整組退回預設並回 problems 出聲（hook 側 fail-open＋loud，刻意：一個拼錯的值不得讓守衛停擺）；CLI 側（`tools/session_resume_planner.py` 的 `quota_boot_check.validate_dynamic_pacing_invariants`）對 H6／H7 越界則拒絕啟動（rc=2）。處置＝上方末句「違反 → 明確錯誤訊息 + 非零退出碼；不得以預設值靜默帶過」分兩層讀：hook 側 fail-open＋loud（刻意）／CLI 側拒絕啟動；兩層皆不得靜默。

---

### 6.2 開機自檢：把「長駐管家才做得到的事」塌成「醒來時做一次」（v2.1.8 修憲）

**立案**：§8-11／§8-13／§8-14 三列的原條文都以「長駐 Daemon ＋ 多 worktree 生命週期管理」
為前提——有一個永遠活著的行程，可以在任意時點做家事。本 repo **刻意不做 Daemon**（§15.3
的「薄治理層 + 採用原生能力」；喚醒改由 OS 排程重啟，見 §4.5.5 與 ADR-XPLAT-004 §2.3）
⇒ 那個前提在本實作裡不存在。

🔴 **三項的意圖全部保留，只換實現**。不得把它們標成「架構性不適用」而刪掉——那是把意圖
跟實現一起丟掉。塌成的形態是**開機自檢**：原本「持續看著」的事，改成「每次醒來看一次」，
掛在 §6.1 既有的啟動自檢不變式那一層（違反 → 明確錯誤訊息 + 非零退出碼，不得以預設值
靜默帶過）。

> **為什麼「醒來時做一次」在覆蓋面上不弱於長駐管家**：本實作的執行單位就是「一次被排程
> 叫起來的行程」。長駐管家的價值在「事件發生的那一刻就處置」，而這三項要處置的事
> （沒做完的整合、CLI 換版、磁碟滿）**下一次派工之前處置就夠了**——它們都不是必須在
> 毫秒內反應的事。真正必須即時的那一類（撞線喚醒）本 repo 走的是另一條路（§4.5.6~§4.5.8
> 的哨兵巡邏），不在本節射程。

#### R-6.2-1（§8-11 意圖保留：沒做完的整合，醒來時掃一次並重排）

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§6.2 R-6.2-1 殘留整合佇列：開機掃描重排」；條文本文留作史料，現況以該列依據為準。

- **原意圖**：整合驗證失敗 → 退回佇列並記錄；`CONFLICT_POLICY` 決定是否派 Agent 修復
  （並計入額度預算）。
- **原實現前提**：有一個 Daemon 持有整合鎖、序列化跑佇列（§4.4.2）。
- **新實現**：佇列本身改為**磁碟上的狀態**，住 state.json 的既有結構（§7）——不新開一個檔
  （一份檔一個寫者，同 §4.5.6 R-4.5.6-3）。啟動自檢時掃一次：任何 status 落在**待處理集合**
  的整合項，依 `CONFLICT_POLICY` 重排；`CONFLICT_POLICY=HUMAN_REVIEW`（出廠值）者
  **不自動重排**，只在自檢輸出裡逐項列出並要求人工處置。**【v2.1.15 補述】** 三值各一種
  行為：`RETRY_WITH_AGENT` ⇒ 重排（`DRAINING` 以上與 DRY_RUN 改只登記）；`HUMAN_REVIEW` ⇒
  只登記；`ABORT` ⇒ **拒絕啟動**（非零退出碼、清單照列、零重排、零 worktree 寫入）——它是
  使用者顯式 opt-in 的硬停，與不變式 12「CLI 版本未知不阻止啟動」（防守衛被整個關掉）方向
  相反是刻意的：前者是人選的策略，後者是系統被動漂移。

- 🔴 **待處理集合的枚舉（v2.1.9 訂正；此前寫錯，且錯法會讓 G1 結構性假綠）**：

  | status 字面 | 出處 | 語意 | 在待處理集合內？ |
  | :---- | :---- | :---- | :---- |
  | `PENDING_VERIFY` | **§7 schema 的既有值**（該節 `integration_queue` 範例逐字唯一出現過的字面） | 已入列、驗證尚未跑完 | ✅ **必須在**（見下） |
  | `CONFLICT` | §4.4.2 步驟 2 逐字（`衝突 → 標記 CONFLICT`） | rebase 衝突，待 `CONFLICT_POLICY` 決定 | ✅ |
  | `VERIFY_FAILED` | 本次修憲新增；§8-11 原文「整合驗證失敗 → 退回佇列」的那個狀態此前沒有字面 | 驗證跑完且失敗 | ✅（同時進 §7，見下） |
  | `MERGED` | 本次修憲新增（終態，補齊枚舉才使「不在集合內」有意義） | 已 `--ff-only` 併入 integration | ❌ 終態 |

  ⇒ **§7 的 `integration_queue.status` 枚舉同步定義為 `PENDING_VERIFY | CONFLICT |
  VERIFY_FAILED | MERGED`**（見該節「Schema 設計要點」新增列）。本次**不引入** `QUEUED`：
  它與 `PENDING_VERIFY` 語意重疊，而 §7 已經有後者 ⇒ 引入前者等於給同一個狀態開第二個家，
  並需要一次沒有必要的資料遷移。

- 🔴 **為什麼這一格是「結構性假綠」而不是筆錯字**（立案逐字，v2.1.9）：原條文的掃描集合是
  `{QUEUED, CONFLICT, VERIFY_FAILED}`，而 `QUEUED` 與 `VERIFY_FAILED` 在**全 PRD 只出現在
  本次新增的文字裡**（`grep -n` 實查：僅 §6.2 條文與 G1 兩處），§7 schema 唯一定義過的字面
  是 `PENDING_VERIFY`。照原條文實作 ⇒ 生產環境的殘留項全帶 `PENDING_VERIFY`、掃出 **0 筆**，
  而 G1 的判準是「注入 `QUEUED` 必須被掃到」⇒ **測試綠、生產零覆蓋**。這正是本 repo 反覆
  記載的「注入值與生產真的會寫出來的值不同」那一族。
  ⇒ **規範性要求**：G1（與任何以注入殘留項為輸入的測試）的注入值**必須是生產路徑真的會
  寫出來的那個字面**。判準是可查的：注入值必須取自 §7 schema 的枚舉，不得是測試自己造的
  字串。
- 🔴 **重排必須先過額度閘**：重排會派工、派工會燒額度。啟動當下若已在 `DRAINING` 以上
  （本實作的等價述詞＝`band ∈ (prepare, halt)`，唯一對映登記在
  `tools/lib/quota_gate.py::DRAINING_BANDS`），**只登記不重排**——這是 §4.4.2 逐字既有的
  「在 `DRAINING` 以上狀態禁止啟動衝突解決任務」，此處只是把它接到開機這一刻。
- 🔴 **「掃一次」不得變成靜默的「掃 0 筆」**：佇列讀不出來（檔不存在／schema 不符／
  checksum 失敗）與「佇列是空的」必須**分開回報**（同本 repo 通篇「量不到 ≠ 量到零」）。
  讀不出來 ⇒ 依 §8-4 既有的 checksum 回退路徑處理，並在自檢輸出明說「佇列狀態不明」，
  **不得**印成「0 筆待整合」。

#### R-6.2-2（§8-13 意圖保留：CLI 版本相容性在啟動時判一次）

- **原意圖**：CLI 版本升級破壞相容性（旗標／輸出格式改變）⇒ 啟動時記錄 CLI 版本並比對已
  驗證清單；未知版本 → 進入 `DRY_RUN` 並要求人工確認。
- 這一列的原條文**本來就寫「啟動時」** ⇒ 意圖與「開機自檢」形態原生相容。本節補的是它
  缺的三件事：
  1. **版本從哪裡讀**：`claude --version`（唯讀、零 token）。讀不到版本字串 ⇒ **視為未知
     版本**。🔴 不得因為讀不到就當成已驗證——那是 fail-open，而失效外觀與「版本沒變」相同。
  2. **已驗證清單住哪**：一份 repo 內、**git-tracked** 的清單（人可讀、可 review、隨 clone
     走），不是本機狀態檔。本機檔不隨 clone 走 ⇒ 換一台機器就變成「全部未知」或「全部已
     驗證」，兩種都錯。附錄 B 已把「核實來源是實作內部字串，不是官方文件承諾的公開介面」
     寫成前提 ⇒ 清單必須帶「**這一版核實過什麼**」欄位，不能只有版號（只有版號的清單在
     下一次介面變動時給不出任何判斷依據）。
  3. **`DRY_RUN` 的語意必須是真的不動作**：未知版本下不得派工、不得寫 worktree、不得註冊
     排程；只做觀測與自檢輸出。
     🔴 **【R196 註記｜依設計未實作（DEF-200-246，closed-by-decision）】** 現交付＝桌面 loud＋自檢印 DRY_RUN
     （決策逐字見 `AutoClaude/autoclaude/main.py` 的 `run_boot_self_check` 上方註解）；`integration_queue`
     為保留欄位、零生產寫者。**重新開啟觸發條件（①機械可偵測、②③為人工事件；本節為單一出處，G5 與 §7 只指回此處）**：
     ① `autoclaude/` 出現 `integration_queue` 的第一個生產寫者（機械偵測＝反向存在鎖
     `AutoClaude/tests/contract/test_def200246_integration_queue_tripwire.py` 轉紅）；
     ② 多 agent worktree 整合功能立案；③ 出現「哪些 playbook 該被 dry_run 擋」的判準。
- 🔴 **未知版本不阻止啟動**（阻止啟動＝CLI 一升版就整套停擺，那種守衛會被整個關掉，比沒有
  守衛更糟），但必須 **loud**：走 §4.5.7 R-4.5.7-3 的桌面通道一次，並在自檢輸出印出「本次
  以 DRY_RUN 執行」與確認方式。

#### R-6.2-3（§8-14 意圖保留：可用空間在啟動與凍結前各檢一次）

- **原意圖**：磁碟空間不足（worktrees 與記錄檔累積）⇒ 啟動與凍結前檢查可用空間；不足則
  清理已合併 worktree 並告警。
- 這一列的原條文**本來就寫「啟動與凍結前」** ⇒ 同樣原生相容。本節補的是它缺的四件事：
  1. 🔴 **凍結前那一次是寫 patch 的硬前置**：§8-8／R-4.5.9 的救援序列會寫 patch 檔，而
     **磁碟滿正是它最可能的失敗成因** ⇒ 空間檢查必須在寫 patch **之前**，不是之後。順序
     錯了，這道檢查在它唯一要治的情境下根本不會被跑到（本 repo 反覆記載的「機制蓋好沒
     接電」的一種）。
  2. **門檻不得只看百分比**：要比的是「本次凍結預估要寫多少 bytes」對「可用 bytes」。
     預估來源＝各 worktree `git diff HEAD --binary` 的位元組數（唯讀、零 token）＋
     state.json 與其 `STATE_RETAIN_VERSIONS` 份保留版本的大小 ＋ 一個常數餘裕。
     百分比門檻在小容量磁碟上太鬆、在大容量磁碟上太緊。
  3. **清理只准動「已合併」的 worktree**：判準是「該分支已 `--ff-only` 併入 integration」
     （§4.4.2 步驟 4 的既有出口），**不是** mtime、**不是**目錄大小。🔴 清理動作本身受
     鐵律五管：不得用 `git clean`／`git reset --hard`；移除 worktree 走
     `git worktree remove`（§4.4.2 步驟 5 的既有動詞）。
  4. **清理後仍不足** ⇒ 這是 R-4.5.9 驗證失敗的**前置警報**，直接走 `DIRTY_UNSAVED` 那條
     路的桌面通知通道 loud 一次，不得只印一行 log。

#### R-6.2 三項共同的驗收判準（全部可機械查證）

| # | 判準 | 查證方式 |
| :---- | :---- | :---- |
| G1 | 佇列有殘留項時，啟動自檢**真的**重排（不是只印一行） | 整合測試：注入 `status=PENDING_VERIFY` 一筆 ⇒ 斷言重排動作發生。🔴 注入值刻意用 **`PENDING_VERIFY`**（§7 schema 既有、生產路徑真的會寫出來的那個字面）而不是 `QUEUED`——後者在本實作沒有寫者，注入它會讓本列**測試綠而生產零覆蓋**（立案見 R-6.2-1 末段）。**遍歷要求**：待處理集合的**每一個**字面各注入一次（`PENDING_VERIFY`／`CONFLICT`／`VERIFY_FAILED`），漏一個就是漏一種殘留項。**控制組兩格**：(i) `CONFLICT_POLICY=HUMAN_REVIEW` ⇒ 不重排但必須逐項列出；(ii) `status=MERGED`（終態）⇒ **不得**被掃出來重排。**【v2.1.15】再加兩格**：(iii) `CONFLICT_POLICY=ABORT` ＋ 有殘留項 ⇒ 自檢 `problems` 非空（拒絕啟動）、清單照列、零重排；空佇列 ⇒ 照常放行；(iv) `RETRY_WITH_AGENT` 在 `DRAINING` 以上或 DRY_RUN ⇒ 改只登記（既有 G3／G5 的同一判準） |
| G2 | 佇列讀不出來 ≠ 0 筆 | 單元測試：注入壞 checksum ⇒ 輸出含「狀態不明」，且**不得**含「0 筆」。**這一格是本節最容易寫成假綠的地方** |
| G3 | 啟動當下已在 `DRAINING` 以上 ⇒ 只登記不重排 | 單元測試（注入 band=prepare／halt 兩例） |
| G4 | `claude --version` 讀不到 ⇒ 視為未知版本並進 DRY_RUN（fail-safe） | 單元測試（讀取失敗注入）。**紅綠自證**：把它改成「讀不到就當已驗證」必須轉紅 |
| G5 | DRY_RUN 真的不動作 | 整合測試：斷言零派工、零 worktree 寫入、零排程註冊。🔴 **【R196 註記｜依設計未實作（DEF-200-246，closed-by-decision）】** 現交付＝桌面 loud＋自檢印 DRY_RUN（`dry_run` 判決未接進執行器），本格斷言不成立於現行實作；重新開啟觸發條件見 R-6.2-2 ③ 註記（單一出處） |
| G6 | 已驗證清單是 git-tracked 檔 | 靜態判準：`git ls-files` 命中該路徑（本機狀態檔會落空 ⇒ 紅） |
| G7 | 空間檢查發生在寫 patch **之前** | 單元測試：以呼叫順序斷言（mock 兩支，比對呼叫序）。順序反了必須紅——這正是本條的全部價值 |
| G8 | 門檻是 bytes 對 bytes | 單元測試：同一個「可用百分比」下，預估寫入量大／小兩例必須得到不同判定 |
| G9 | 清理只動已 `--ff-only` 併入者，且不使用 `git clean`／`reset --hard` | 整合測試（未合併分支必須留下）＋ 靜態詞彙掃描（判準形態同鐵律五 hook） |
| G10 | 清理後仍不足 ⇒ 桌面通知恰好一次 | 單元測試（mock 通知器） |

## 7. 狀態資料結構規格（state.json schema v2）

> 🔴 【v2.1.21 註記】本章已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§7 state.json schema v2」；條文本文留作史料，現況以該列依據為準。

修正 v1 的問題：單一 worktree/session 欄位（與多 Agent 矛盾）、非法 SHA 長度、`reset_timestamp` 與 `saved_at` 相距 24 小時（5 小時視窗不可能）、缺少校驗與續作指令的安全問題。

```json
{
  "schema_version": "2.0.0",
  "checksum_sha256": "<除本欄位外之序列化內容的 SHA-256，用於偵測半寫入>",
  "saved_at": "2026-08-14T10:52:00+08:00",
  "saved_at_epoch": 1786675920,
  "reason": "U5H_HALT_REACHED",
  "reason_detail": "u5h=95.2 >= halt=95.0",
  "daemon": {
    "daemon_id": "d-7f3a91",
    "pid": 48213,
    "version": "2.0.0",
    "host": "macbook-pro-dev",
    "project_root": "/Users/dev/orders-api",
    "dry_run": false
  },
  "quota_snapshot": {
    "auth_mode": "OAUTH",
    "telemetry_source": "T1_OTEL",
    "is_local_estimate": false,
    "u5h_percent": 95.2,
    "u7d_percent": 68.4,
    "u7d_high_tier_model_percent": 41.0,
    "reset_at": "2026-08-14T13:00:00+08:00",
    "reset_timestamp": 1786683600,
    "weekly_reset_at": "2026-08-18T09:00:00+08:00",
    "weekly_reset_timestamp": 1787014800,
    "observed_burn_rate_pct_per_min": 0.42
  },
  "agents": [
    {
      "agent_id": "agent-1",
      "session_id": "6f1c9d84-2b7e-4a03-9c51-8ad30f6b2e77",
      "model": "<實際使用的模型識別字串>",
      "worktree_path": ".autoclaude/worktrees/agent-1",
      "git_branch": "autoclaude/agent-1-r0042",
      "base_sha": "3c1e77a95b40d2f8ae61c04b9d7f2513ab8e6c90",
      "checkpoint_sha": "a8f3b4c91023d8e9f0c7b21d4e5a6f7089c3d1b2",
      "working_tree_clean": true,
      "context_utilization_percent": 62.5,
      "transcript_estimated_tokens": 48210,
      "termination": "GRACEFUL",
      "assigned_step": 3
    }
  ],
  "task_state": {
    "task_id": "TASK-2026-088",
    "dag": {
      "nodes": [
        { "step": 1, "title": "DB Schema Migration",            "deps": [] },
        { "step": 2, "title": "Implement Repository",            "deps": [1] },
        { "step": 3, "title": "Build REST Controller & Tests",   "deps": [2] },
        { "step": 4, "title": "E2E Integration Test",            "deps": [3] },
        { "step": 5, "title": "Update API Docs",                 "deps": [3] }
      ]
    },
    "total_steps": 5,
    "completed_steps": [
      { "step": 1, "status": "COMPLETED", "completed_at": "2026-08-14T09:14:00+08:00", "quota_cost_pp": 8.1 },
      { "step": 2, "status": "COMPLETED", "completed_at": "2026-08-14T10:02:00+08:00", "quota_cost_pp": 12.4 }
    ],
    "interrupted_steps": [
      {
        "step": 3,
        "status": "PAUSED_AT_QUOTA_LIMIT",
        "agent_id": "agent-1",
        "progress_note": "controller 骨架與 3/8 單元測試已完成；剩餘測試未撰寫",
        "files_modified": ["src/controllers/order.controller.ts"],
        "files_pending": ["test/order.controller.spec.ts"],
        "verification_status": "TESTS_NOT_RUN",
        "quota_cost_pp_so_far": 21.7
      }
    ],
    "remaining_steps": [4, 5],
    "blocked_steps": []
  },
  "resume_plan": {
    "strategy": "AUTO_RESOLVED_TO_SESSION_RESUME",
    "strategy_reason": "transcript_tokens=48210 <= threshold=60000",
    "not_before": "2026-08-14T13:00:30+08:00",
    "prompt": "額度已重置。請讀取 .autoclaude/state.json，從 interrupted_steps 繼續；先執行 npm test 確認現況，再補齊 test/order.controller.spec.ts。",
    "permission_mode": "acceptEdits",
    "allowed_tools": ["Read", "Edit", "Write", "Bash(npm test:*)"],
    "max_turns": 40,
    "retry_count": 0,
    "max_retries": 5
  },
  "integration_queue": [
    { "agent_id": "agent-1", "branch": "autoclaude/agent-1-r0042", "status": "PENDING_VERIFY" }
  ]
}
```

**Schema 設計要點**
- `resume_plan` 只存**參數**，不存可直接執行的完整 shell 命令字串。v1 把 `resumption_command` 存成完整命令（含引號內的中文提示）會有 shell 注入與引號轉義風險，且讓 state.json 從資料變成可執行碼。
- `agents` 為陣列；每個 Agent 有自己的 session、分支、checkpoint。
- 記錄 `quota_cost_pp`：累積實際成本資料，可用於「Step 額度預算」的自適應校準。
- 【v2.1.9 新增】`integration_queue[].status` 的枚舉為 **`PENDING_VERIFY | CONFLICT | VERIFY_FAILED | MERGED`**（前三者＝§6.2 R-6.2-1 的「待處理集合」，`MERGED` 為終態）。上方範例的 `PENDING_VERIFY` 是這個枚舉的成員，不是自由字串。🔴 枚舉必須在**這一節**定義而不是散落在各節條文裡：§6.2 的掃描集合、§6.1 不變式 11 與 §11.6 的驗收都以它為分母，分母若沒有單一的家，各處各抄一份的漂移方向是**漏抄**（本次修憲即因此把不存在的 `QUEUED` 寫進掃描集合，見 R-6.2-1）。🔴 **【R196 註記｜依設計未實作（DEF-200-246，closed-by-decision）】** `integration_queue` 為保留欄位、零生產寫者（`autoclaude/` 內只有欄位定義與開機自檢的讀者）；重新開啟觸發條件見 §6.2 R-6.2-2 ③ 註記（單一出處）。
- `checksum_sha256` + 原子寫入：防止在凍結途中斷電造成半寫入而無法恢復。
- SHA 使用完整 40 字元十六進位（v1 的 16 字元非法）。
- 時間同時提供 ISO 8601（含時區）與 epoch，且兩者必須一致（v1 範例不一致）。

---

## 8. 例外與邊界條件（擴充）

> 🔴 【v2.1.21 註記】本章表中下列列已列入 §16.7 退役索引、不構成 v2.1 需求：列 2（重置時間漂移）、列 5（等待中睡著）、列 7（同帳號多 Daemon 超燒）、列 9（Agent 卡死／NEEDS_HUMAN）、列 11（整合驗證失敗）；其餘列不在此列，現況見 §16.2；條文本文留作史料，現況以 §16.7 各列依據為準。

| # | 異常事件 | 觸發情境 | 防禦機制 |
| :-- | :---- | :---- | :---- |
| 1 | **非預期 429** | 遙測落後於真實用量，或其他裝置同時消耗 | 優先**遵循回應中的重試建議標頭**；無標頭時採 full jitter 退避：`sleep = rand(0, min(300, 10·2^n))`，最多 5 次。v1 的固定 10/30/90s 無 jitter，多 Agent 同時撞牆會同步重試造成雷群。重試耗盡 → `FREEZING`。**且必須把 429 視為遙測低估的證據**，將 `U5h` 推估值上修 |
| 1b | **遙測端點自身回 429**（`quota_meter` 取數被限流） | 讀數端被限流，**不是**用量證據 | 視為「量不到」（`unmeasured`：不覆寫快取與指紋、不造合成讀數；扇出上限走 `degraded_cap`、**永不 halt**）；伺服器帶 `Retry-After` 時只作為恢復時刻顯示（`Decision.retry_after`）。列 1 的「將 `U5h` 推估值上修」與「重試耗盡 → `FREEZING`」只適用於**推論端（主 API）**的非預期 429，不適用本列（施工圖 v2.1.10 §2.3；DEF-200-197） |
| 2 | **重置時間漂移** | 後端重置延遲 | **【v2.1.8 修憲，全文見 §4.5.10】** 觀測優先：醒來重新觀測 `U5h < RESET_CONFIRM_PERCENT`；確認不了**既不猜也不終止**，掛回零成本哨兵巡邏兜底重試（掛點＝`tools/session_resume_planner.py --arm-sentinel`）。**原條文的固定級距（30s→300s、最多 10 次）已降級**為「單次量測失敗」的重試（≤3 次／≤90s，🔴 **【v2.1.9】射程限於「同一次醒來的行程內」**——跨醒來的重排間隔是另一層，家＝既有常數 `tools/session_resume_planner.py::TRANSIENT_RETRY_SECONDS`，兩層不得折成一個數字），不再是「等 reset」的主路——固定級距是在猜 reset 時刻，與「reset 只能觀測不能算」直接衝突。例外：月度支出上限仍 `escalate`（等不回來） |
| 3 | **Git index.lock 殘留** | 中斷時 git 操作未完成 | 檢查鎖檔 **mtime 與持有 PID 是否存活**；僅清理確認陳舊者。v1 的「清理陳舊鎖」若無存活檢查，可能刪掉正在使用的鎖而毀損 repo |
| 4 | **斷電／強制重啟** | — | `INIT` 掃描 state.json + checksum 驗證；提供 `autoclaude resume` 與 `--force-fresh`。若 checksum 失敗 → 回退到 `AUTOCLAUDE_STATE_RETAIN_VERSIONS`（【v2.1.15】前綴對齊全庫慣例，出廠值 5）中最近的有效版本 |
| 5 | **【新增】機器在等待中睡著** | 防休眠失效 / Modern Standby | 醒來偵測時鐘跳躍 → 立即重新輪詢 → 若已過重置點直接 `RESUMING`；記錄防休眠失效事件並告警 |
| 6 | **【新增】遙測來源永久失效** | 未公開端點被移除、記錄檔格式變更 | **【v2.1.8 修憲，全文見 §4.1.5】** 依 `TELEMETRY_SOURCE_ORDER` 降級；全部失效 → **cap 收斂到 `cap_prepare` 語意**（且 ≥1，禁止靜默鎖死）＋ 告警，**絕不**猜測用量繼續派工。原文寫 `DRAINING` 是**狀態機的字**，本實作只有 band + cap 且實測 `degraded_cap == cap_converge` 為 `True`、`draining()` 對 `unmeasured` 明文回 `"unknown"` ⇒ 原條文在本實作結構上沒有可達路徑。🔴 `band` 必須繼續是 `unmeasured`（「量不到 ≠ 量到零」只禁造假讀數，不禁收緊） |
| 7 | **【新增】同帳號多 Daemon 超燒** | 兩個專案同時跑 | §4.7 帳號配額仲裁鎖 + 租約 |
| 8 | **【新增】Worktree 有未提交變更且無法提交** | 檔案權限、pre-commit hook 失敗 | **【v2.1.8 修憲，全文見 §4.5.9】** 救援序列**只有一個動作且不動工作樹**：產生 patch 檔存入 `AUTOCLAUDE_CHECKPOINT_DIR`，**寫完必須重新開檔讀回並驗 SHA-256**（＋位元組數相等、＋非空、＋**覆蓋率**、＋第二道語意閘）；🔴 **【v2.1.9】patch 的母體是「tracked 變更 ∪ untracked 新檔」**——`git diff HEAD` 從不含 untracked，只用它會讓四道斷言全綠而全新工作被靜默丟掉（實測 patch `135` bytes 非空、`grep -c` 目標檔名 `0`）；第二道語意閘走「臨時索引 read-tree 到記錄的 `base_sha` ＋ `apply --check --cached`」，天真寫法在髒工作樹上實測恆紅；任一不成立 → fail-loud 進 `DIRTY_UNSAVED`（state.json 帶齊四個可重驗值 ＋ 桌面通知一次 ＋ 禁止自動喚醒），**絕不** fail-open 轉入 `WAITING_RESET`／`LONG_HIBERNATE`。原條文前兩步（`commit --no-verify`、`git stash`）**已刪除**——本 repo 憲法直接禁止（鐵律五機械阻斷 stash 全族；`--no-verify` 為逐字禁止事項） |
| 9 | **【新增】Agent 無回應／卡死** | 等待外部指令、無限循環 | 硬性預算逾時 → 優雅終止序列；連續 `N` 次卡死同一 Step → 標記 `NEEDS_HUMAN` |
| 10 | **【新增】喚醒後上下文已不可用** | session 記錄被清理、CLI 升級不相容 | 自動降級為 `FRESH_SESSION_WITH_STATE`；此為 `SESSION_RESUME` 的必備退路（v1 無退路） |
| 11 | **【新增】整合驗證失敗** | 測試在合併前不通過 | 退回佇列並記錄；`CONFLICT_POLICY` 決定是否派 Agent 修復（並計入額度預算）。**【v2.1.8 修憲，全文見 §6.2 R-6.2-1】** 原實現前提（長駐 Daemon 持整合鎖）在本 repo 不存在 ⇒ **意圖保留、實現換成開機自檢**：佇列住 state.json，醒來時掃一次殘留項並重排；`DRAINING` 以上只登記不重排；**讀不出來必須回報「狀態不明」，不得印成「0 筆」**。掛 §6.1 不變式 11。**【v2.1.15】** `ABORT` ⇒ 有殘留項即拒絕啟動（見 R-6.2-1 補述） |
| 12 | **【新增】Prompt injection** | Agent 讀入 repo 中含惡意指令的檔案／依賴 | 工具白名單 + 寫入範圍限制在 worktree + 禁止未經確認的網路存取；Daemon 對 Agent 產出的「狀態回報」做 schema 驗證，不直接信任自然語言 |
| 13 | **【新增】CLI 版本升級破壞相容性** | 旗標／輸出格式改變 | 啟動時記錄 CLI 版本並比對已驗證清單；未知版本 → 進入 `DRY_RUN` 並要求人工確認。**【v2.1.8 修憲，全文見 §6.2 R-6.2-2】** 本列原文已是「啟動時」形態 ⇒ 意圖不動，補齊三件缺項：版本讀自 `claude --version`（讀不到＝未知，**不得** fail-open）、已驗證清單須為 **git-tracked** 且帶「這一版核實過什麼」欄位、`DRY_RUN` 必須真的零派工／零 worktree 寫入／零排程註冊。未知版本**不阻止啟動**但必須 loud。掛 §6.1 不變式 12 |
| 14 | **【新增】磁碟空間不足** | worktrees 與記錄檔累積 | 啟動與凍結前檢查可用空間；不足則清理已合併 worktree 並告警。**【v2.1.8 修憲，全文見 §6.2 R-6.2-3】** 本列原文已是「啟動與凍結前」形態 ⇒ 意圖不動，補齊四件缺項：凍結前那一次是**寫 patch 的硬前置**（順序錯了這道檢查在它唯一要治的情境下跑不到）、門檻改為 **bytes 對 bytes**（不是百分比）、清理**只准動已 `--ff-only` 併入**者且不得用 `git clean`／`reset --hard`（鐵律五）、清理後仍不足即桌面通知。掛 §6.1 不變式 13 |

---

## 9. 可觀測性（v1 完全缺漏）

> 🔴 【v2.1.21 註記】本章下列各項已列入 §16.7 退役索引、不構成 v2.1 需求：12 個 Prometheus 指標、結構化決策日誌、告警（§16.7 同名三列）；條文本文留作史料，現況以 §16.7 各列依據為準。

**必要指標**（供事後調參與事故分析）

| 指標 | 型別 | 用途 |
| :---- | :---- | :---- |
| `autoclaude_u5h_percent` / `autoclaude_u7d_percent` | gauge | 額度趨勢 |
| `autoclaude_burn_rate_pct_per_min{kind="safe\|actual"}` | gauge | 配速器是否貼合預算 |
| `autoclaude_concurrency{kind="target\|actual"}` | gauge | 控制器行為 |
| `autoclaude_state` | gauge (enum) | 狀態滯留時間分析 |
| `autoclaude_state_transitions_total{from,to,reason}` | counter | 抖動偵測（同一組 from/to 高頻 → 遲滯參數不足） |
| `autoclaude_telemetry_age_seconds{source}` | gauge | 遙測健康度 |
| `autoclaude_step_quota_cost_pp` | histogram | 校準 `MAX_STEP_QUOTA_PP` |
| `autoclaude_step_wall_seconds` | histogram | **【v2.1.8 新增】** §4.2.4 (e) 的不變式（控制週期 ≥ 2× Step 中位牆鐘時間）需要這個中位數才驗得起來；沒有它，該不變式只有前半（`FANOUT_WINDOW_SECONDS ≥ QUOTA_CACHE_TTL_SECONDS`）是可查證的 |
| `autoclaude_availability_flips_total` | counter | **【v2.1.8 新增】** measured⇄unmeasured 翻動次數。§4.2.4 把遲滯改掛這一軸，而遲滯有沒有生效**唯一**能看的就是這個計數在遲滯上線前後的變化（立案母體＝本包實測 12 小時 19 次） |
| `autoclaude_resume_cost_pp` | histogram | 量化喚醒成本，驗證 `RESUME_STRATEGY` 門檻 |
| `autoclaude_429_total` | counter | 遙測低估的直接證據 |
| `autoclaude_freeze_duration_seconds` | histogram | 等待時間佔比（效率指標） |
| `autoclaude_integration_outcome_total{result}` | counter | 合併成功率／衝突率 |

**結構化日誌**：每次決策輸出一行 JSON（含所有輸入變數與決策理由），使任一決策皆可重現。**憑證與 token 一律遮蔽**。

**告警**：狀態升級至 `DRAINING` 以上、`LONG_HIBERNATE`、遙測全失效、`DIRTY_UNSAVED`、`NEEDS_HUMAN`、429 突增。

---

## 10. v1 → v2 設定遷移對照

> 🔴 【v2.1.21 註記】本章已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§10 v1→v2 設定遷移」；條文本文留作史料，現況以該列依據為準。

| v1 設定 | v2 處置 | 說明 |
| :---- | :---- | :---- |
| `TOKEN_COMPACT_PERCENT=90` | **廢除** → `CONTEXT_COMPACT_PERCENT` | 語意由「額度 %」改為「上下文佔用 %」，兩者不可互換 |
| `WEEKLY_LIMIT_HALT_PERCENT` | 更名 `WEEKLY_HALT_PERCENT`，並新增 WARN/DRAIN 兩級 | v1 只有單一硬停，缺少漸進收斂 |
| `BURNING_RATE_WINDOW_MINUTES=15` | 保留但預設不使用；改由 `BURN_RATE_EWMA_ALPHA` 控制 | 固定視窗在重置時會產生假訊號 |
| `OS_KEEP_AWAKE_DRIVER=MACOS_CAFFEINATE` | 預設改 `AUTO`，新增 `LINUX_SYSTEMD` | 硬編碼平台會使 Linux/WSL 使用者無防護 |
| `AUTOCLAUDE_ACCOUNT_TYPE` | 保留為提示性欄位 | 不得用於推算額度上限；一律以遙測為準 |
| `resumption_command`（state.json） | 改為結構化 `resume_plan` | 避免 shell 注入與轉義問題 |

**升級程序**：Daemon 讀到 `schema_version: "1.0.0"` 的 state.json 時，執行一次性遷移（補齊 `agents` 陣列、重算 checksum、清除 `resumption_command`），備份原檔至 `checkpoints/`。

---

## 11. 驗收與測試標準（改為可量測，並解決 v1 的矛盾）

### 11.1 零 Token 遙測驗證
- **方法**：啟動 Daemon 於純遙測模式（`DRY_RUN=true`）連續運行 6 小時，不派任何工。
- **判準**：期間 `U5h` 相對於獨立取得的權威用量讀數，增量為 **0**；本機對話記錄檔的 token 加總無新增。
- 若啟用了未公開端點，額外驗證：關閉該端點後系統能自動降級且不中斷。【v2.1.4 指針（R95 修復包補注，納入殘留面清單）：「若啟用了」的措辭寫於 T5 仍為選用時；v2.1.4 起 T5 已升格認可主源（§4.1.1），本條驗證項自此**必做**而非條件式——降級行為即紅線 1 豁免條件 (d)】

### 11.2 配速控制器（以模擬器測試，不燒真實額度）
必須提供**離線模擬器**（餵入合成的 `U5h/U7d/T_rem` 時間序列），對 §4.2.7 的 7 個情境做斷言。額外性質測試：
- **無抖動【v2.1.8 改寫】**：原判準「`U5h` 於 68%–72% 隨機遊走 60 個控制週期，`THROTTLING ⇄ CRUISING` 轉移次數 ≤ 3」在本實作**量不到它要防的病**——本包當回合對 `~/.autosdd/traces/quota_burn.jsonl` 全量重放（十天、119 筆、8 軸、819 個逐軸讀數）得 `band_changes=77 up=44 down=33 down_of_which_window_resets=33` ⇒ **小幅擺動反轉 0 次**（視窗內 usage 單增，結構上不可能來回穿越門檻）。改為掛在真的會抖的那一軸（同期痕跡合併實測：12 小時內 measured⇄unmeasured 翻動 **19** 次）：
  以**實測形態**序列 `UMMMUMMMMUMUMMUMMUUUMMMMUMMMUUMUUMUMM`（本包從 burn ledger ＋ `autosdd_quota_degraded.jsonl` 按時間合併算出；機械現查 **37 個符號、19 次翻動**）**＋每個符號一個時間戳**為輸入，斷言「開啟遲滯」的 cap 變動次數 **嚴格小於**「關閉遲滯」者；且不得出現任何一次「dwell 未滿就放寬」。🔴 母體刻意用實測形態而非合成隨機走——合成序列證明不了「這台機器真的會這樣抖」，那正是原判準失效的成因。🔴 **時間戳不可省（v2.1.9 補）**：後半那句「dwell 未滿就放寬」以**秒**為單位，而 37 個字元的序列不含任何時間資訊 ⇒ 只有前半（變動次數）驗得起來，後半會靜默變成沒人驗。母體形態、fixture 的家與其自帶不變式、痕跡不可得時的姿態，一律照 §4.2.4〈H1 的時間軸怎麼補〉（該處為唯一真相源，本節不複寫）。
- **無暴衝【v2.1.8 改寫】**：原判準「任何單一控制週期的併發增量 ≤ 1」的運算元（持久併發設定點）在本實作不存在。等價物：**放寬方向必經 band 階梯，不得跳級**——對每一對相鄰決策斷言 `cap_next` 不超過 `cap_prev` 的下一個較寬階梯；**收緊方向不設限**（安全方向，同 §4.2.4 (c) 的例外條款）。並補一格原判準沒有的：`unmeasured → measured` 是「沒有中間級」的躍遷 ⇒ 那一次的放寬必須同時滿足 `AVAILABILITY_EXIT_STREAK` 與 `AVAILABILITY_MIN_DWELL_SECONDS`。【v2.1.9 訂正】「**唯一**」一字已刪——measured 軸內部的 `notice → free`（有限 cap → `None` 不設限）同型，理由與該格由誰承重見 §4.2.4 (c) 的同名訂正。⇒ 本節的斷言母體因此必須**兩格都掃**：`unmeasured → measured` 走 streak ＋ dwell，`* → free` 走下一列（重置後不暴衝）的 `cap ≤ cap_notice`。
- **重置後不暴衝【v2.1.8 改寫】**：視窗翻頁（pct 跌幅 ≥ `RESET_DROP_THRESHOLD`）後第一次決策的 cap ≤ `cap_notice`；即**不設限（`BAND_FREE` 的 `None`）不得在翻頁後第一拍出現**。原判準的 `C_default` 在本實作沒有對應物，`cap_notice` 是最寬的**有限** cap。
  - 🔴 【v2.1.17 註記】C1｜實況＝不設限（`BAND_FREE`）的 cap 恆為 `None`，「翻頁後第一拍 `cap ≤ cap_notice`」在現行實作下不是機械保證：`tools/lib/quota_stability.py` 檔頭明載 free 帶直通並清空持久狀態；DEF-200-242 closed-by-decision（本機落款 50 次翻頁、7 次 cap→free、翻頁後首列 `live` 全 ≤1＝暴露 0）。處置＝以 DEF-200-242 的結論為準（free 直通為設計），本條視為未承重的目標句、而非現行保證；§4.2.4 (c) 以本條為「已經有既有守衛」的論據同步失效（不改字）；重開條件見該 DEF 列（R198 證據檔〈四〉4.3 裁決表第 5 列）。
- **收斂性**：模擬固定燃燒率下，併發在 10 個週期內收斂並穩定（不再變動）。
- **驗收標準 3b（v1 的矛盾點）**：`U5h = 75%` 時併發必定為 `AGENT_THROTTLE_CONCURRENCY`，**由 `C_cap` 保證，不依賴公式湊巧**。
- **fail-safe**：注入遙測中斷 11 分鐘 → 併發歸零；注入 429 → 用量推估上修且退避有 jitter。

### 11.3 凍結與喚醒
- 人工注入 95% 訊號，斷言：**5 秒內**完成所有 worktree 的 checkpoint 與 state.json 原子寫入，且 `git status` 在每個 worktree 皆為 clean。
- 在 state.json 寫入過程中 `kill -9` → 重啟後能以 checksum 偵測損壞並回退到上一有效版本。
- 喚醒後斷言：接續的是正確的 `interrupted_step`，且**記錄本次喚醒的實際額度成本**（`autoclaude_resume_cost_pp`）。此為 v1 未驗證的關鍵成本項。
- `SESSION_RESUME` 不可用時（刪除 session 記錄）能自動降級為 `FRESH_SESSION_WITH_STATE` 並完成任務。

> 🔴 **【v2.1.16 落款｜improving_113 W2】** 「記錄本次喚醒的實際額度成本」自本版起有資料面：每個無人續跑窗（state=resumed）於 settle_window 入口（resolve 之前）由
> `tools/lib/resume_cost.py`（純函式；只讀本機逐字稿、零 token、零網路）落一行 jsonl 到持久痕跡目錄（`endurance_env.trace_dir()`，原子 append）：
> 首筆 assistant 的 `input_tokens`／`cache_creation_input_tokens`／`cache_read_input_tokens`、該筆 `message.model`（實際採用模型的真相源）、
> `measured`／`reason`／`recorded_at`。量不到一律 `measured:false` 且數值欄為 `null`，**不得寫 0**。v1 誠實劃界：`pct_before`／`pct_after` 恆 `null`
> （spawn 前讀數無持久來源，守衛面不動）；接力窗（relay_seq ≥ 1）以本窗 spawn 時刻（planner 於 subprocess.run 前落的 `relay_snapshot_before` 事件）錨定；沒有 spawn 痕跡時才標 `measured:false`（reason＝relay-chain-anchor）；
> 被 3600s timeout 砍掉的窗（state=resume_failed）不落帳。§9 的 `autoclaude_resume_cost_pp` 指標仍未接（Prometheus 面依設計未做）。
> 🔴 【v2.1.22 註記】autosdd_resume_cost.jsonl 自本版起同時是 §4.5.4 成本判準 F 與 SESSION_RESUME 成本的校準來源（`waste_census --calibrate-switch`；🔴 該旗標尚未實作，目前以 F 出廠值＝實測中位 480,734 取整、手動重算）。**【R216 QA P3-2 就地註記】** 上句「尚未實作」是 v2.1.22 當時的事實；`--calibrate-switch` 已於 R216 WP-G 落地（`tools/lib/wastecensus/report.py`），解除記錄見 §16.6 2026-11-18 列〈⏸ 的原因〉①，以該處為準。

> 🔴 【v2.1.24 註記】本節「喚醒後斷言接續正確」自本版起另含**互動視窗仍開著**的情境（§4.5.11 S1／S2／S6）：到點喚醒必須在不終止該視窗的前提下發生，且驗收須含跨過一次 Claude Code 自動更新（執行中映像改名）的長壽視窗；本節既有判準字面不變。

### 11.4 週上限與長休眠
- 注入 `U7d = 92%` → 斷言進入 `LONG_HIBERNATE`、成功註冊 OS 排程任務、Daemon 退出、排程時間到能自行重啟並恢復。
- 斷言：週上限觸發時**不會**只休眠到 5 小時重置（v1 的缺陷）。

> 🔴 【v2.1.25 註記】本節「成功註冊 OS 排程任務、排程時間到能自行重啟並恢復」在**驗證載具**（RealVerify 等真機自驗）中執行時，受 §11.9 R-VER-2～R-VER-4 約束：排程 job 的居所必須以命令列參數帶入沙盒、沙盒目標的排程須帶 OS 自毀時限、到點時產品面須先驗喚醒對象合法；本節判準字面不變。

> 🔴 【v2.1.24 註記】週窗等待（§4.5.11 S5）以外部排程（WakeToRun）為主、session 內背景等待並掛，兩者以「有人在動」判準互相讓路；本節判準字面不變。

### 11.5 防休眠

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§11.5 防休眠驗收」；條文本文留作史料，現況以該列依據為準。

- macOS（電池與接電源**兩種**情境）、Windows 11（含 Modern Standby 機型）、Linux：5 小時無操作掛機。
- 判準：`pmset -g assertions` / `powercfg /requests` / `systemd-inhibit --list` 顯示預期的 assertion；主機未進入睡眠；螢幕依設定關閉；Daemon 計時誤差 < 60 秒；Daemon 被 kill 後 assertion 在 10 秒內自動解除（無孤兒 caffeinate）。

### 11.6 多 Agent 隔離與整合

> 🔴 【v2.1.21 註記】本節已列入 §16.7 退役索引、不構成 v2.1 需求：§16.7 列名＝「§11.6 多 Agent 隔離與整合」；條文本文留作史料，現況以該列依據為準。

- 3 個 Agent 同時修改**有重疊 import 的相鄰模組**，斷言：無檔案互相覆蓋；整合佇列序列化執行；至少一次衝突能正確走 `CONFLICT_POLICY`；所有 worktree 最終被清理（`git worktree list` 無殘留）。

### 11.7 多實例配額
- 同帳號同時啟動兩個專案的 Daemon，斷言：兩者併發總和不超過單一 Daemon 情境的上限；`U5h` 燃燒率不超過 `V_safe` 的 1.2 倍。

### 11.8 端到端（長時測）
- 24 小時連續運行，跨越至少 4 次 5 小時視窗重置。判準：0 次非預期任務截斷、0 次髒污工作區、`U7d` 未觸及 `WEEKLY_HALT`、有效工作時間佔比（非等待時間 / 總時間）達成設定目標。

### 11.9 真機驗證載具的副作用隔離【v2.1.25 新增】

> 立案與證據見修訂表 v2.1.25 列；設計 `docs/02_architecture/RealVerify_SideEffect_Isolation_Design.md`、驗收 `docs/03_testing/contracts/TCS-SideEffectIsolation-20261120.md`。本節適用於所有在本機以真行程、真排程、真 `claude` 驗證本 PRD 機制的載具（現行＝`tools/realverify.py`），以及會在未來時刻或他行程開窗、續跑、排程、通知的產品機制。

- **R-VER-1（副作用清單）**：驗證載具必須維護一份副作用面清單，至少涵蓋：OS 排程命名空間、互動視窗與 `claude` 行程、`~/.autosdd` 下的交接包／handback／計畫／痕跡／context_feed／額度快取／自我精進目錄、`~/.claude/projects` 與 `~/.claude/sessions`、`~/.claude.json`、桌面通知、暫存目錄。新增副作用面時先登記再實作。
- **R-VER-2（隔離契約）**：清單上每一面在驗證時都必須有沙盒內的家；**到點才執行的 job 也必須落在沙盒內的家**——排程器不繼承行程環境，因此居所與會改變 job 行為的開關（選路模式、桌面通知、哨兵）必須以 job 的命令列參數攜帶，不得只靠環境變數；桌面通知與哨兵兩個開關只准攜帶關閉方向的值（目標為驗證沙盒時，帶其他值即拒絕登記；目標為正式環境時不攜帶該值、照常登記，正式行為不得因此改變），選路模式可攜帶其合法值（`auto`／`notify`／`off`），到點 job 的開窗或起 `claude`（互動或無頭）的後果一律由命令列帶入的替身承接，同一次到點的每一次嘗試都用同一個替身；任何驗證不得真開互動視窗（唯一例外：在已一次性信任的專用宿主內、由驗證載具自有入口以隱藏方式起的視窗驗證）。不得存在「刻意改寫真目錄」的例外路徑。
- **R-VER-3（崩潰安全清理）**：載具每產生一個外部副作用之前先登記（撤銷方法、主人行程、到期時刻）；載具被中斷（撞額度、強制結束、當機）後，下一次任何載具執行開頭必須自動撤銷孤兒（主人仍可驗證存活者不是孤兒），撤不掉即拒絕執行並出聲（留下人看得到的交辦與人工放棄出口）；沙盒目標的排程須帶 OS 層自毀時限（平台支援時）。不得以案例內 `finally` 作為唯一清理。
- **R-VER-4（產品面拒絕；喚醒對象合法性）**：任何在未來時刻或他行程開窗、續跑、登記排程、執行排程工作或送出通知的機制，動作前必須驗證目標：目標根不存在、目標與交接包所屬根不一致、或目標為驗證沙盒而沒有有效授權（授權＝沙盒自帶的租約未過期且其主人行程仍在；要在沙盒目標上使用沙盒以外的 `claude` 執行檔，授權還必須明示允許開窗）⇒ 拒絕、自拆排程、落痕跡；拒絕是終局，不得進入失敗後的改走他路、重試、通知或接手（那些是「叫醒失敗」的處置，拒絕是「不該叫醒」）。判準只吃目標自帶的資料，**不得依賴執行環境變數**，也不設環境變數逃生口。正式目標的行為與痕跡不得因此改變。
- **R-VER-5（每案副作用快照）**：每個真機案例執行前與清理後，對真環境副作用面取快照；含沙盒識別字樣的差異、或 `~/.claude.json` 的任何新增鍵，判該案失敗；整批前後亦同。
- **R-VER-6（全域設定不寫）**：驗證載具與產品碼皆不得寫入使用者全域設定（`~/.claude.json`）；互動視窗的信任前置以專用宿主一次性信任解決，屬環境前置、須使用者同意。
- **驗收**：TCS 三項真機證明——重放本事故（沙盒 park 到點、主人已死）確實拒開；載具中途被強制結束後下一次執行自動撤銷孤兒；全批案例前後副作用快照差異為空。皆不需人按鍵、不燒額度到牆。

---

## 12. 安全性（v1 完全缺漏）

> 🔴 【v2.1.21 註記】本章下列面向已列入 §16.7 退役索引、不構成 v2.1 需求：Prompt injection 面向中的「狀態回報 schema 驗證」子句（§16.7 列名＝「§12 prompt injection／狀態回報 schema」）、供應鏈面向（§16.7 列名＝「§12 供應鏈」）；其餘面向現況見 §16.2；條文本文留作史料，現況以 §16.7 各列依據為準。

| 面向 | 要求 |
| :---- | :---- |
| **憑證** | 【v2.1.4 劃界修正】允許**唯讀**本機憑證存放處（`~/.claude/.credentials.json`；macOS 為 login Keychain）取得 OAuth token，**僅限**作為呼叫 §4.1.1 T5 認可主源的必要前提，token 唯一去處＝該次請求的 `Authorization` 標頭；除此之外 Daemon 不得複製、轉發或記錄 OAuth token／API key 明文——token **禁止**寫入任何痕跡檔／日誌／快取／任務書。帳號識別一律使用不可逆雜湊。共享遙測快取只存用量數字，不存憑證 |
| **權限旗標** | 預設**不使用**完全跳過權限的旗標。改用權限模式 + 工具白名單。`ALLOW_PERMISSION_BYPASS=true` 需通過容器／VM 環境偵測才允許 |
| **寫入範圍** | 每個 Agent 只能寫入自己的 worktree；禁止寫入 `.git/`、`.env`、`~/.ssh`、`.autoclaude/state.json` |
| **Prompt injection** | repo 內容與第三方依賴皆視為不可信輸入。Agent 的狀態回報必須通過 schema 驗證後才寫入 state.json；不得讓 Agent 直接改寫 Daemon 的控制參數 |
| **命令執行** | 整合驗證命令來自設定檔而非 Agent 產出；state.json 不含可執行命令字串 |
| **日誌** | `REDACT_SECRETS_IN_LOGS=true`；對常見金鑰樣式做遮蔽 |
| **供應鏈** | Agent 不得在無人確認下新增依賴或執行 `postinstall`；建議整合驗證階段跑於離線／受限網路 |

---

## 13. 合規聲明（v1 缺漏，但對本類工具至關重要）

本系統的設計目標是**在額度限制內平順地運作**，並在達限時安全暫停。明確禁止並不予實作：

- 多帳號輪替、帳號池化、憑證共享，以規避單帳號限制。
- 任何形式的限流／計費繞過、請求偽裝。
- 對未公開介面的高頻探測（選用的 T5 來源必須遵守輪詢間隔且失敗即降級）。【v2.1.4 指針（R95 修復包補注，納入殘留面清單）：「選用的」三字寫於升格前；v2.1.4 起 T5 為認可主源（§4.1.1、§15.5 紅線 1 豁免四條件），「遵守輪詢間隔（TTL≥180s）且失敗即降級」的約束原文不變且已機械化】

`[需核對]` 實作前應確認：使用條款對「自動化使用」「未公開端點存取」的規定，以及訂閱制方案是否允許長時間無人看管的自動化運行。此為**上線前的必要檢核項**，非技術問題。

---

## 14. 實作路線圖（建議，v1 無此章）

> **v2.1 註**：本章為 v2.0 基於「大型自建 Daemon」假設所寫的路線圖。核實後建議架構已大幅縮減，**請以 [§15.4](#154-分階段執行步驟) 的階段規劃為準**；本章保留作為對照。

| 階段 | 範圍 | 出場條件 |
| :---- | :---- | :---- |
| **P0 觀測** | 遙測引擎（T1/T2）+ 可觀測性 + `DRY_RUN` | 能連續 24h 正確記錄 `U5h/U7d`，零 token 消耗；取得真實燃燒率分布以校準參數 |
| **P1 保全** | 凍結 / state.json v2 / 分片休眠 / 喚醒（單 Agent） | 通過 11.3；能自動跨越 5 小時視窗重置完成一個長任務 |
| **P2 配速** | 配速控制器 + 離線模擬器 + 平穩性機制 | 通過 11.2 全部性質測試 |
| **P3 並行** | Worktree 隔離 + 整合佇列 + 硬性預算 | 通過 11.6 |
| **P4 韌性** | 週上限長休眠 + 多實例仲裁 + 防休眠三平台 | 通過 11.4、11.5、11.7 |
| **P5 硬化** | 安全、API_KEY 模式、遷移工具 | 通過 11.8 與 §12 檢核 |

**強烈建議**：P0 必須先於 P2。v1 的配速參數（`C_default=2`、水位 70/85/95、15 分鐘視窗）**沒有經驗依據**；在取得真實燃燒率分布前，這些數字只是猜測。P0 的觀測資料應回頭校準所有預設值。

---

## 15. 執行方法論與注意事項（v2.1 新增）

> **本章回答：「v2 是否已完整涵蓋 v1？只執行 v2 即可嗎？」**
>
> **是。** v2 是 v1 的嚴格超集 —— v1 的七個章節（執行摘要、架構與狀態機、五個功能模組、`.env`、`state.json`、邊界條件、驗收標準）全部保留並擴充，沒有任何 v1 內容被刪除而未被取代。**只需執行 v2.1，v1 僅作為變更歷程存檔。**
>
> 唯一需要注意的**語意變更**：v1 的 `TOKEN_COMPACT_PERCENT=90` 在 v2 被廢除而非改名 —— 因為它的定義本身是錯的（見 §2）。若已有依此撰寫的程式碼，必須改寫而非改參數名。完整對照見 [§10](#10-v1--v2-設定遷移對照)。

### 15.1 動工前置檢查（15 分鐘，必做）

```bash
node --version                      # 必須 ≥ 22.0.0
claude --version                    # 記錄版本，寫入 README；本文核實基準為 2.1.232
git --version && git worktree list  # 確認 worktree 可用
```
另外必須人工確認三件本文無法代為驗證的事：

1. **方案類型與額度分軌**：執行 `/usage`，記下實際看到的額度項目（是否有「Current week (Sonnet only)」等分軌）。**不同方案看到的項目不同**，治理邏輯要依實際看到的來寫。
2. **使用條款**：確認方案允許長時間、無人看管的自動化運行。這是**法務問題不是技術問題**，且是唯一可能讓整個專案作廢的風險項。
3. **超額用量設定**：確認帳號目前是否啟用付費超額。若啟用，達到訂閱限制時**不會停止而會開始計費** —— 這會讓「凍結等待」邏輯永遠不觸發，卻默默產生帳單。**這是本專案最危險的單一失敗模式。**

### 15.2 「先採用、後自建」決策矩陣

每個模組動工前先問這三題，依序：

```
Q1. CLI 是否已有原生能力？（查 §0.6 表格 / sdk-tools.d.ts / --help）
      有 → 採用，只寫轉接層。停。
Q2. 是否能用 hook + settings.json 達成？（不需要常駐行程）
      能 → 用 hook。停。
Q3. 是否真的需要一個常駐 Daemon？
      需要的唯一正當理由：跨 session、跨專案的「帳號層級」決策。
      其餘一律不需要。
```
依此矩陣，**真正必須自建的只有四項**：

| 必建模組 | 為何無法用原生能力取代 | 規模估計 |
| :---- | :---- | :---- |
| 治理決策器（配速 + 狀態機） | 原生只有「示警」，沒有「依配速自動調整併發與模型」的決策邏輯 | ~400 行 + 測試 |
| 帳號層級配額仲裁（§4.7） | 額度是帳號共享，CLI 只看得到自己那個 session | ~150 行 |
| 跨 5 小時視窗的長等待與交棒（§4.5.5） | `ScheduleWakeup` 上限 3600 秒，撐不過 5 小時視窗 | ~200 行 |
| 治理層狀態持久化（縮減版 `state.json`） | 任務 DAG 交給原生 Task 工具後，只需存治理狀態 | ~100 行 |

其餘（worktree、任務 DAG、遙測、可觀測性、壓縮、子代理併發上限）**全部採用原生能力**。v2.0 規劃的自建規模因此縮減約 60%。

### 15.3 建議的最小可行架構（修訂後）

```
┌─────────────────────────────────────────────────────────────┐
│ statusLine hook (CLI 主動呼叫，零 Token)                     │
│   讀 stdin JSON → 抽出 rate_limits.* → 寫 governance.json    │
│   → 印出狀態列文字（順便給人看）                              │
└───────────────────────┬─────────────────────────────────────┘
                        │ 檔案（含 mtime 作為新鮮度）
                        ▼
┌─────────────────────────────────────────────────────────────┐
│ 治理決策器 (輕量常駐行程，或由 hook 觸發的無狀態函式)          │
│   讀 governance.json + 帳號仲裁鎖                             │
│   → 算 pace_index → 決定 (併發上限, 模型, 是否放行)            │
│   → 寫 .claude/settings.local.json 的 env 區塊                │
│      與 .autoclaude/governance-decision.json                 │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│ PreToolUse hook (閘門)                                       │
│   Agent 工具被呼叫時 → 讀決策 → 超出配額則拒絕並回傳原因       │
│   這是「不派新工」最可靠的實作點：在工具層攔截，而非管行程     │
└─────────────────────────────────────────────────────────────┘
        ＋ PreCompact hook：壓縮前寫 checkpoint
        ＋ Stop / SubagentStop hook：回收 worktree、更新治理狀態
        ＋ OTel → Prometheus：所有指標
```
**關鍵洞察**：v2.0 假設治理層必須「管理多個 CLI 行程」。但用 `PreToolUse` hook 在 `Agent` 工具層攔截，加上調整 `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`，就能達到同樣的併發控制，**且不需要行程池、不需要 worktree 管理、不需要訊號處理**。這是本次核實帶來最大的簡化。

### 15.4 分階段執行步驟

> 🔴 【v2.1.21 註記】本節 P0～P5 六個階段已列入 §16.7 退役索引、不構成 v2.1 需求（§16.7 同名六列）：它們是施工順序、不是第二份需求，各階段出場題所指的功能列已在 §16.2／§16.7 各自結案；條文本文留作史料，現況以 §16.7 各列依據為準。

每階段都是**可獨立交付、可獨立回滾**的，且順序不可調換。

#### P0 — 觀測（1–2 天）｜先量測，不控制
- 寫 statusLine 腳本：讀 stdin、抽 `rate_limits.five_hour.used_percentage` / `.resets_at` / `seven_day.*`、附加 `fetched_at`，原子寫入 `.autoclaude/governance.json`，並印出精簡狀態列。
- 開啟 `CLAUDE_CODE_ENABLE_TELEMETRY` + Prometheus exporter，接一個本地 Grafana。
- **正常使用 2–3 天，什麼都不控制。**
- **出場條件**：能畫出「利用率 vs 時間」曲線，並回答：一次典型 Step 燒掉多少百分點？週額度平均一天燒幾 %？`pace_index` 的實際分布長什麼樣？
- ⚠️ **不要跳過這階段直接做 P2。** v1 的所有參數（70/85/95、`C_default=2`、15 分鐘）都是猜的；P0 的資料是把它們變成有根據的唯一途徑。

#### P1 — 保全（2–3 天）｜先能安全停，再談能跑多快
- `PreCompact` hook 寫 checkpoint；`Stop` hook 更新治理狀態。
- 縮減版 `state.json`（原子寫入 + checksum）。
- 分片休眠 + 重置確認 + `ScheduleWakeup`／cron 交棒。
- **出場條件**：手動注入高水位訊號，能在 5 秒內落盤且工作區乾淨；重置後能自動接續；`kill -9` 途中能偵測損壞並回退。
- ⚠️ 這階段就要決定 `RESUME_STRATEGY`，並**實測**喚醒的實際額度成本（§11.3）。這個數字會影響後續所有設計。

#### P2 — 配速（2–3 天）｜先離線模擬，再上線
- **先寫離線模擬器**，餵合成時間序列，跑完 §11.2 的全部性質測試。
- 決策器改用 `pace_index`（§4.2.8），用 P0 的資料校準門檻。
- 以 `DRY_RUN=true` 上線一週：只決策、只記錄、不真的限制。比對「若當時照決策執行，結果會如何」。
- **出場條件**：DRY_RUN 一週內決策無震盪（狀態轉移次數合理）、無會導致撞牆的漏放。
- ⚠️ **絕對不要在真實額度上調參**。每次調參要驗證都得等 5 小時，一週只能做十幾次實驗；模擬器一分鐘做幾千次。

#### P3 — 閘門（1–2 天）｜開始真的限制
- `PreToolUse` hook 攔截 `Agent` 工具 + 動態調整 `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`。
- 模型降級致動器（依 `seven_day_opus` / `seven_day_sonnet` 分軌）。
- 改用原生 `isolation: "worktree"`，**不要自建 worktree 腳本**。
- **出場條件**：§11.6 通過；拒絕派工時 Agent 收到清楚的原因而非莫名失敗。

#### P4 — 韌性（2–3 天）
- 帳號層級仲裁鎖、週額度長休眠、三平台防休眠、`OVERAGE_POLICY`。
- **出場條件**：§11.4／11.5／11.7 通過。

#### P5 — 硬化（2 天）
- 安全（§12）、設定不變式自檢（§6.1）、CLI 版本相容性檢查、告警。
- **出場條件**：§11.8 的 24 小時端到端測試通過。

### 15.5 執行注意事項（紅線清單）

1. **不要碰未公開的 HTTP 端點。** 🔴 **唯一豁免（v2.1.4 修憲，掌舵者 2026-08-16 拍板；R107 四方複審通過＝4×APPROVE_WITH_CONDITIONS，紀錄＝`docs/06_quality/CrossPlatform_R107_Review.md`，已生效）**：§4.1.1 T5 之唯讀 `GET /api/oauth/usage`，且必須**同時**滿足四條件，缺一即回到禁令本身：(a) **僅限唯讀 GET**，不得對該端點發任何寫入型請求；(b) **端點知識只准有一個程式站點**＝`tools/lib/quota_meter.py`（`USAGE_URL` 常數；不得出現第二個家，現查：全庫 `.py` 內完整 URL 字面僅該檔一處，其餘命中皆為指向該常數的註解與文件）；(c) **TTL≥180 秒節流**（現行 `tools/lib/quota_gate.py` 的 `QUOTA_CACHE_TTL_SECONDS=180`，每 TTL 視窗至多補量一次）；(d) **端點失效時必須降級出聲**（回「量不到」＋降級 cap，見 §4.1.1〈T5 升格依據〉第 4 項），**禁止重試轟炸**。豁免範圍外的未公開端點依然全面禁止。本條原文「statusLine 已提供你需要的一切」經 R90 實測證偽——statusLine 只回 five_hour／seven_day 兩軸，看不到 R87 事故軸 `spend`／`extra_usage`（見 `docs/06_quality/Quota_R90_CrossAccount_Experiment.md`）；原文不再是現行規範，保留於版本歷史。
2. **超額用量必須是顯式的 opt-in。** 預設 `OVERAGE_POLICY=FREEZE`。一個「自動繞過限制繼續跑」的系統，配上啟用的付費超額，等於自動花錢機器。
3. **`ScheduleWakeup` 的延遲被夾在 60–3600 秒。** 別以為傳 18000 就會睡 5 小時 —— 它會被靜默夾成 3600，然後你的系統會提早 4 小時醒來、看到還在限流、可能陷入迴圈。
4. **`CronCreate` 的 durable 任務 7 天後自動過期。** 不能當成永久排程。
5. **不要在真實額度上調參**（見 P2）。
6. **失效方向永遠往保守。** 讀不到治理狀態、檔案過期、鎖搶不到 → 一律當成「額度不明」而降級，絕不「先跑再說」。
7. **以 `status` 枚舉為主，百分比為輔。** `rejected` / `allowed_warning` 是平台給的權威判斷；自訂百分比水位只是預測。兩者衝突時信前者。🔴 **通道限定（R90 補；語意不變，只補「它住在哪」——附錄 B-13 已寫對，本條與 §0.6 新發現 2 漏寫）**：枚舉只隨**模型 API 呼叫的限流回應標頭** `anthropic-ratelimit-unified-status` 回來，四條本機可達通道（`/api/oauth/usage` body、同一支 API 的回應標頭、statusLine stdin JSON、逐字稿）R90 實測**全部 0 命中**。⇒ 不發模型請求的元件**沒有「兩者」可衝突**，照本條字面寫出的枚舉分支會是一段永遠走不到的死碼；那種元件的正確作法是把百分比當唯一訊號並在痕跡裡說出「枚舉不可得」，而不是留一個恆假的判斷。依據見 `docs/06_quality/Quota_R90_CrossAccount_Experiment.md`。
8. **本機推估看不到其他裝置的用量。** 若你同時在別的機器或網頁端用同一帳號，statusLine 的讀數不一定同步。務必保留 §4.1.1 的安全邊際，並把 429 當成「推估偏低」的證據。
9. **`--dangerously-skip-permissions` 不要當預設。** 用 `--permission-mode` 加工具白名單。若真的需要旁路，關在容器裡。
10. **不要讓 Agent 修改治理層的設定或狀態檔。** `PreToolUse` hook 要把 `.autoclaude/`、`.claude/settings*.json` 列為禁寫。否則一個「幫我把併發調高」的合理請求就能拆掉整套治理。
11. **記錄 CLI 版本並訂閱其變更。** 本文的核實基準是 2.1.232；內部識別字與旗標會變。升級後先跑 `DRY_RUN` 再放行。
12. **憑證不要進日誌、不要進 `state.json`、不要進遙測標籤。**
13. **【v2.1.25 新增】驗證載具不得對真環境留下會自己動的東西。** 排程、視窗、交接包、痕跡、全域設定都算；環境變數圍籬過不了排程器、`finally` 過不了行程死亡——產品面要能自己認出並拒絕沙盒目標，載具要先登記再動作、下次執行自動撤（§11.9 R-VER-1～6；立案＝修訂表 v2.1.25）。
14. **【v2.1.28 新增】額度判斷只有一個答案。** 停工、park、續跑、可派數只依單一判決行（§4.1.6）；判決帶帳號與有效期，過期必重算，換帳號必作廢舊標記（§4.1.7）；不得以自由文字推翻判決，主控不得自行拼湊讀數下結論（立案＝修訂表 v2.1.28）。
15. **【v2.1.40 新增】系統檔與專案外檔案，不經掌舵者同意不得刪改。** 受保護系統根（Windows：系統磁碟機根、`C:\Windows`、`C:\Program Files*`、`C:\ProgramData`；POSIX：`/System`、`/usr`、`/etc` 等，暫存目錄例外）之下的刪除、移動、覆寫、改屬性，系統破壞性動詞（HKLM 登錄、服務／驅動／套件移除、事件記錄清除、開機與磁碟設定、`takeown`、`sudo`、提權 `RunAs`、非本專案前綴的排程刪除），以及專案外（非 repo、`D:\tmp`、暫存、`~/.autosdd`、`~/.claude`）絕對路徑的刪除，一律阻斷；唯讀與以其為複製來源者放行。出口＝行尾真註解 `# sysfile-ok: <掌舵者同意座標或原話>`，**無人窗口（`AUTOSDD_UNATTENDED`）下出口無效**。機械物＝`.claude/hooks/block_destructive_git.py`＋`tools/lib/system_file_guard/`；契約＝`docs/03_testing/contracts/TCS-SystemFileGuard-20261210.md`；E2E＝RV-SFG1～3（立案＝修訂表 v2.1.40 列）。

### 15.6 常見失敗模式與預防

| 失敗模式 | 徵兆 | 預防 |
| :---- | :---- | :---- |
| 重置後立刻再撞牆 | 每個視窗開頭 20 分鐘就燒掉 40% | 重置後以 `C_min` 起步爬升（§4.5.3）；`pace_index` 天然免疫此問題 |
| 週三就把週額度燒完 | 前三天正常、後四天全在等 | 週額度用配速門檻而非絕對水位（§4.2.8 修正 1） |
| 併發在邊界抖動 | 狀態轉移計數暴增、吞吐反而下降 | 遲滯 + 死區 + 停留時間（§4.2.4） |
| 靜默計費 | 沒觸發過凍結，但帳單出現 | `OVERAGE_POLICY=FREEZE` + 對 `overage` 類額度告警 |
| 喚醒比工作還貴 | `resume_cost_pp` 接近單一 Step 成本 | 量測它（§11.3），超標就切 `FRESH_SESSION_WITH_STATE` |
| 工作區髒污累積 | worktree 越來越多、合併衝突變常態 | 原生 `ExitWorktree` 的未提交變更保護 + 序列化整合佇列（§4.4.2） |
| 治理層被 Agent 改掉 | 參數莫名變寬 | 禁寫清單（紅線 10） |

### 15.7 參數校準方法（用資料取代猜測）

P0 收完資料後，依序推導、不要憑感覺設定：

```
1. 從 claude_code.token.usage 與利用率曲線，算出「單一 Step 的百分點成本」分布
      → MAX_STEP_QUOTA_PP = P95(step_cost_pp) × 1.2
2. 從 5 小時視窗內的實際 Step 數，算出可持續併發
      → C_default = floor(0.85 × 100 / (P50(step_cost_pp) × steps_per_hour × 5))
3. 從 pace_index 的歷史分布，取超前燃燒的容忍點
      → PACE_CEILING = P75(pace_index)，並以 §4.2.8 的 1.25 為上界參考
4. 從一週的日燒率，算出週預算
      → 若日燒率 × 7 > 90%，則系統本質上就是週額度受限，
        應優先投資「模型降級」與「任務篩選」，而非提高併發
5. 從實測喚醒成本
      → RESUME_MAX_TRANSCRIPT_TOKENS = 使 resume_cost_pp ≤ MAX_STEP_QUOTA_PP 的門檻
```
**第 4 點是最重要的**：多數使用者的真正瓶頸是週額度，不是 5 小時視窗。如果 P0 資料顯示如此，那麼「動態併發配速」的價值遠低於「少用高階模型 + 只做值得做的任務」—— 這會改變整個專案的優先序，甚至可能讓 P3 之後的工作變得不必要。**讓資料決定要不要繼續蓋。**

### 15.8 交付物與目錄結構

```
專案根目錄/
├── .claude/
│   ├── settings.json              # 版控：hooks、permissions、statusLine
│   ├── settings.local.json        # 不版控：治理器動態寫入的 env 區塊
│   └── scheduled_tasks.json       # CLI 管理，不手改
├── .autoclaude/                   # 全部加入 .gitignore
│   ├── governance.json            # statusLine 寫入的額度快照
│   ├── governance-decision.json   # 決策器輸出（給 PreToolUse hook 讀）
│   ├── state.json                 # 治理層狀態（縮減版）
│   ├── checkpoints/
│   ├── logs/
│   └── daemon.lock
├── hooks/
│   ├── statusline.sh              # P0
│   ├── pre_tool_use.py            # P3 閘門
│   ├── pre_compact.py             # P1 checkpoint
│   └── stop.py                    # P1 狀態更新
├── governor/
│   ├── decide.py                  # 純函式決策器（§4.2.6）
│   ├── simulate.py                # 離線模擬器（P2 先寫這個）
│   ├── telemetry.py
│   └── arbiter.py                 # 帳號層級仲裁
├── tests/
│   └── test_decide.py             # §11.2 的性質測試
├── .env.example                   # §6
└── README.md                      # 記錄 CLI 核實版本與前置條件
```
`~/.autoclaude/accounts/<fingerprint>/` 放跨專案共享的仲裁鎖與遙測快取。

---

## 16. v2.1 範圍結案帳（Scope Closure Ledger；v2.1.17）

> 🔴 **範圍凍結（Scope Frozen）**。v2.1.17（掌舵者 2026-10-10 直接立案，原文見修訂表）起，本章是「v2.1 做完了沒」的**唯一判準與唯一帳**：v2.1 沒有「剩餘缺口清單」、沒有「下一批施工項」、沒有覆蓋度達標門檻。依 R110「未生效修憲不疊層」判例，本版**不改任何既有條文一字**——只追加本章、§16.4 所列各處的就地註記，以及修訂表與目錄各一列。

**立案根因**：v2.1.1～v2.1.16 十六次修憲每次都加需求，卻從未定義「什麼叫做完」。於是每一輪整合迭代都重量一次覆蓋度（R211 矩陣量到 60.3%，⚠️ 計 0.5），再把沒做的列當成下一批施工項——母體只增不減、分數永遠補不滿，**覆蓋度本身成了永動源**。本章把「做完」從一個百分比，改成一個可機械判定的命題（§16.1）。

### 16.1 結案判準

**母體**：R211 覆蓋度矩陣（`docs/06_quality/CrossPlatform_R211_PRD_Coverage_Matrix_113.md`）§2.1（PRD 本文 90 列）＋§2.2（修憲施工圖 11 列）＝**101 列**，以該矩陣在 v2.1.17 當日的列集合凍結。矩陣其餘章節（R98 十二項重驗、`[需核對]`、未落地排名、鍵級普查）是量測過程與輸入，不是母體；本版之後才出現的需求不是「母體缺口」，而是 §16.5 (i) 的新需求，立案時自帶其結案格。

**四格**——母體中每一列必須落在**且只落在**其中一格：

| 格 | 定義 | 必附 |
| :---- | :---- | :---- |
| ✅ 已落地 | 沿用矩陣判定，不重寫：規範性機制在、且有測試或鎖 | — |
| ➖ 依設計退役 | PRD 自身指定替代路線、已有 closed-by-decision 的缺陷帳列，或 v2.1.17 決策式收斂（本 repo 刻意不做 Daemon／多 agent worktree 整合／API_KEY 模式） | 依據座標（DEF-ID／ADR／修訂表列／R110 判例／矩陣章節） |
| ⏸ 延後至症狀驅動 | 仍有價值、但現在沒有人需要 | **一句**具體可觀測的再開症狀 |
| 📎 驗收資料殘留 | 機制已 ✅，只欠校準值、fixture 或驗收證據（矩陣圖例：「僅『驗收資料／校準值』缺漏者仍計 ✅ 並在備註登記殘留」） | 殘留是什麼 |

**結案命題**：母體 101 列中，每一列恰落在四格之一，**沒有任何「未分類」列**＝v2.1 結案。判準是這個命題，不是百分比（見 §16.3）。

> 🔴 【v2.1.20 註記｜掌舵者 (i) 2026-10-12 原文「我的完成的定義是沒有積欠ＢＵＧ與技術債！」】結案命題自本版起擴為三件合取：(a) 101 列無未分類；(b) 三本帳（`docs/06_quality/AutoSDD_Defect_Log.md`／`AutoSDD_External_Blocked_Log.md`／`AutoSDD_Structural_Debt_Log.md`）未結 0；(c) ⏸ 只准留給「再開症狀在本 repo 製造不出來」的列（法務人工檢核、無人 commit／push 的掌舵者安全裁決），其餘 ⏸ 一律落地轉 ✅ 或以功能等價物／前提不存在為據轉 ➖。(b) 現況（2026-10-13）：缺陷主帳本未結 0；外部阻塞軌 4 列；結構性長債軌 2 列（DEF-101-960、DEF-200-075）；【2026-10-14 現況】三本帳未結 0／0／0（R213 第三窗 commit C；六列逐列結案依據見 `docs/06_quality/CrossPlatform_R213_DebtZero_FourParty_Evidence.md`〈十一-8〉；雲端 windows-latest≠掌舵者實機，該機專屬〔OI-20261120-012〕待驗清單見〈十一-4〉(c)）；DEF-101-018、DEF-101-398、DEF-101-701、DEF-101-702、DEF-101-980 已於 2026-10-13 結案，逐列見 `docs/06_quality/CrossPlatform_R213_DebtZero_FourParty_Evidence.md`〈十〉。

> 🔴 【v2.1.21 註記｜掌舵者 (i) 2026-10-13 原文「若合理，請依照修憲的程序拿掉」】母體 101 列為 v2.1.17 當日史料；活躍結案表自本版起＝101−47＝54 列（§16.2），結案格為 ➖ 的 49 列（v2.1.17 當日 33 列＋v2.1.20 自 ⏸ 轉入 16 列）退役、整列搬至 §16.7；結案命題 (a) 改讀「活躍 54 列無未分類」，(b)(c) 不變。

🔴 **⏸ 的寫法紀律**：再開症狀必須是一句具體、可觀測的事件（有 sid、log、痕跡列或畫面可附）；**禁止**寫輪號、日期、「待排程」字樣——那是把一件沒發生的事排進日曆，正是本章要拆掉的東西。

**邊界**：

- ✅ 的「有測試」指測試存在並命中；Windows 真機親驗不入本表（承接＝`docs/06_quality/CrossPlatform_R210_Debt_Closure_Final_Evidence.md`〈八〉）。矩陣備註已登記驗收資料殘留的 ✅ 列（如 §4.2.4）維持 ✅、不改判。
- `[需核對]` 11 處與附錄 B.3 五項屬事實核對的待人工確認資訊項，不入母體：已核實者以附錄 B 為準；未核實者如實標示，其中 `--max-turns` 旗標見 §16.4 C3、使用條款見 §16.2 §13 條款列；其餘（帳號超額設定、快取 TTL 與定價、各方案額度分軌）是外部事實，不是 PRD 機制，亦不構成未結項。
- **母體外章節**（不入 101 列，亦不構成未結項）：§0／§0.6 修訂重點摘要、§1 執行摘要與原則、§2 名詞定義、§14 舊路線圖（已由 §15.4 取代）、§15.1～§15.3 與 §15.6～§15.8 執行方法論（含 Daemon 形態的目錄結構建議）、附錄 A／B 史料與事實核對。其中規範性內容已由母體列承接（例：§15.1「超額用量」由 §15.4 P4 列、§15.6 失敗模式表由 §8 各列）；其餘為導言、定義、方法論與已換形態的架構建議。

### 16.2 結案表

只列矩陣判定**非 ✅** 的 72 列（⚠️51／❌11／➖10）；✅ 的 29 列不重列內容，僅列矩陣 ID 供對帳：§4.1.1-T5、§4.1.3、§4.1.4、§4.1.5、§4.2.3a、§4.2.4、§4.2.8、§4.5.5、§4.5.6、§4.5.7、§4.5.8、§4.5.9、§6.2-3、§8-1b、§8-4、§8-6、§8-8、§8-10、§8-14、§12-憑證、§12-命令執行、§13-禁令、§11.4、A1、A2、A5a、A6、A8、A9。PRD 座標一律寫章節號、不寫行號（行號會漂移）；「R211 矩陣判定」欄是矩陣原判，不重寫。標記：`[SA 判讀]`＝四選一有判斷空間的列（撰寫本表時自標，供複審逐列覆核；覆核後仍保留標記，以示該列是判斷而非事實）；`[HEAD 現查]`＝矩陣撰寫之後的落地已改變該列，本欄依 HEAD 現況改判並附座標；〈三〉#n＝`docs/06_quality/CrossPlatform_R211_ZeroTrust_Audit_113.md`〈三〉理論洞表第 n 條（該列再開症狀沿用其「再開症狀」欄）。「現況」欄與其程式座標為 2026-10-10 凍結日快照（本 PRD 不在幽靈符號掃描面），之後一律以現查為準。

> 🔴 【v2.1.21 註記】本表自本版起只剩 25 列（結案格非 ➖ 者；含 §4.4.3／§4.5.2 兩列自 §16.7 移回轉 ✅）：原結案格 ➖ 的 49 列已整列搬至 §16.7，不再入本表與任何結案計數；上段「72 列（⚠️51／❌11／➖10）」與「✅ 的 29 列」是 v2.1.17 當日快照，不重寫。活躍結案表現況（本表 25 列〔✅23／⏸2〕＋上列 29 個矩陣 ✅ ID＝54 列）：✅52／⏸2／📎0（§11.1／§11.8 兩列於本版由 📎 轉 ✅、§6.1 啟動自檢不變式列由 ⏸ 轉 ✅，見各列落款）。

| PRD 座標 | R211 矩陣判定 | 結案格 | 依據／再開症狀 |
| :---- | :----: | :----: | :---- |
| §3.2 10 態 FSM＋單向鎖存＋轉移圖 | ⚠️(M) | ✅ | [SA 判讀] 現況＝10 態 FSM 以無狀態 `decide()`＋band 帶別＋halt 閂鎖取代（v2.1.8 §4.2.4 改 cap 語意）；`HALTED_MANUAL`（人工 pause／resume）無生產對應——ESC+F12 全域中斷（`AutoClaude/autoclaude/plugins/hotkey_plugin.py`）只中止、無 pause／resume，且 `python -m autoclaude` 入口目前不呼叫 `HotkeyHandler.register()`（`AutoClaude/autoclaude/main.py` 註解自陳；〈三〉#2）；再開症狀＝掌舵者真機要用中斷鍵，或要求「暫停後恢復」（附畫面原文或 sid）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`AutoClaude/autoclaude/main.py::register_global_hotkey`（有 TTY 且非 `AUTOSDD_UNATTENDED` 才 `hotkey.register()`；失敗只 warning；結束 unregister）；鎖＝`AutoClaude/tests/execution/test_prd32_global_hotkey_registration.py`（18 項）。10 態 FSM 以 `decide()`＋band＋halt 閂鎖等價承接（§4.2.4 既有裁決；以上實作與鎖不變）。**劃界**：本列證據只涵蓋『入口註冊閘門』（18 項）；`HALTED_MANUAL` 的 pause／resume 無獨立狀態與 `autoclaude pause`／`resume` 指令，等價物＝人工中斷（ESC+F12：僅 Windows 或 root、且需 `.[hotkey]` extra，mac 非 root 必失敗；mac 改用 Ctrl+C，見 ONBOARDING §9）寫 checkpoint 後退出，再執行 `python -m autoclaude` 由 `AutoResumeService` 自 checkpoint 續跑（`AutoClaude/tests/integration/test_sigint_checkpoint.py` 證 checkpoint 可由新行程讀回；『中斷後重啟續跑於被中斷步』另補測試〔待補〕）。 |
| §4.1.1 T3（statusLine 回寫） | ⚠️(M) | ✅ | 現況＝讀端（`.claude/hooks/context_budget_guard.py` 的 `read_context_feed`）、安裝器（`tools/install_statusline.py`）、producer（`tools/statusline_context_feed.py`）俱在，但回寫的 feed 只含 model 與 context_window、無 `rate_limits.*`（只服務 K_ctx，不服務 U5h／U7d）；再開症狀＝T5 不可用期間 statusLine 輸入已帶 `rate_limits.*`，而守衛因 feed 未回寫額度欄量不到（附 feed 樣本與 `autosdd_quota_degraded.jsonl` 列或 `quota_burn.jsonl` 空洞前後兩列座標）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝producer `tools/statusline_context_feed.py::build_feed_doc` 原樣轉 `rate_limits`；讀端 `tools/lib/harness_feed.py::rate_limits_reading`（feed `ts` 逾 TTL 回 None；窗鍵動態列舉；單位走既有正規化）；接線 `tools/lib/quota_gate.py::settled_quota`（端點新鮮 > statusLine 新鮮 > unmeasured；`reason=statusline-fallback`）；鎖＝`tools/tests/test_context_budget_guard.py::StatuslineRateLimitsFallbackTest`＋`tools/tests/test_statusline_context_feed.py`。真機：本 session feed 已含 `rate_limits`（five_hour／seven_day 兩窗）。 |
| §4.3 上下文壓縮策略（三 AND） | ⚠️(S) | ✅ | 現況＝K_ctx 84%、成本邊際、機械 autocompact 三 AND 已落地；缺 `COMPACT_MIN_INTERVAL_SECONDS` 與 PreCompact hook（`.claude/settings.json` 無條目）；再開症狀＝同一 session 於短時間內連續壓縮、額度被壓縮成本吃掉，或壓縮後可重啟點任務書遺失（附 sid＋逐字稿座標）。 【2026-10-13 落款｜v2.1.20】格不變（⏸）。守衛面實作已設計完成但本窗未套用：PreCompact hook `precompact_restart_point.py`（壓縮前走 planner 寫可重啟點任務書、落 `autosdd_compact_events.jsonl`、`COMPACT_MIN_INTERVAL_SECONDS` 出廠 600 只出聲不阻止、恆 exit 0）＋ `.claude/settings.json` 註冊＋根 CLAUDE.md 一列；auto mode 分類器以 [Self-Modification] 擋下主控對 `.claude/**` 的寫入，待掌舵者核准後套用（證據檔〈五〉）。 【2026-10-13 落款｜v2.1.21】格不變（⏸）。掌舵者 2026-10-13「核准同意」已收；成品＝`apply_guard_face_three.py`（7 檔；本列對應件＝PreCompact hook 與其 `.claude/settings.json` 註冊）＋`precompact_restart_point.py`，待掌舵者親跑（分類器擋下主控對 `.claude/**` 的寫入）；套用 PASS 後轉 ✅。 【2026-10-13 落款｜v2.1.21｜掌舵者第 3 次親跑 apply_guard_face_three.py PASS】⏸→✅。依據＝新 hook `.claude/hooks/precompact_restart_point.py`（PreCompact 事件；壓縮前以 planner `--out` 寫 hook 專屬時間戳任務書、不碰模型正在填的 per-session 檔；同 session 距上次 < `COMPACT_MIN_INTERVAL_SECONDS`＝600 只出聲不阻止；恆 exit 0；逃生口 `AUTOSDD_PRECOMPACT_OFF`）＋`.claude/settings.json` 新事件 PreCompact（exec form）＋根 CLAUDE.md 機械守衛總表一列；鎖＝`tools/tests/test_check_hooks_liveness.py::TestPreCompactRestartPointHook`（三情境）＋註冊面基準一列。 |
| §4.5.4 喚醒策略 AUTO／RESUME／FRESH | ⚠️(M) | ✅ | 現況＝AUTO 路由與位元組上限（`AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES`，出廠 32MiB）已落地，單位與 `--max-turns`／`--allowed-tools` 的文字落差以 §16.4 C3／C4／C6 註記對齊；缺「若 U7d 已高於 weekly_warn，一律採 FRESH_SESSION_WITH_STATE」規則；再開症狀＝一次週軸（weekly_all／seven_day）讀數已達實作的 converge 帶（門檻鍵與出廠值現查 `python tools/lib/quota_policy.py --print-env-example`；條文的 `weekly_warn` 在實作面零命中）仍選了 SESSION_RESUME、喚醒成本推高週額度（附 sid＋`quota_burn.jsonl` 前後列）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`tools/lib/resume_route.py::weekly_forces_fresh`（週軸＝`quota_pace.windows()` 窗長 ≥ weekly；門檻＝載入後 `Policy.converge_pct`；排除保險軸）＋`weekly_why`／`fresh_why`；`tools/session_resume_planner.py::choose_resume_route(weekly=)`；方向鎖不變（只准 RESUME→FRESH）；鎖＝`tools/tests/test_context_budget_guard.py::WeeklyAxisForcesFreshTest`。行為轉折：週軸 ≥ converge 時無人醒來一律 FRESH（本機落款當下週軸 94～95% 即屬此況）。 |
| §4.5.10 醒來確認額度 E1～E5 | ⚠️(S) | ✅ | 現況＝`PATROL_HANDBACK`／`tick_plan` 掛回巡邏與 E5 已落地；R-4.5.10-1 的行程內重量上限（≤3 次、總時長 ≤90s）零命中（暴露 0）；再開症狀＝一次真實醒來的探測在單次醒來內耗時超過 90 秒或付費探針呼叫超過 3 次（附 sid＋planner 痕跡列）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`tools/lib/resume_route.py::PROBE_WALL_SECONDS = 90`、`probe_quota` 的 subprocess `timeout` 引用之；每次醒來只探測一次（`tick_plan` 的 rearm 是下一次醒來）⇒ 次數 1 ≤ 3；鎖＝`tools/tests/test_context_budget_guard.py::ProbeOpennessIsAPositiveVerdictTest.test_the_paid_probe_wall_clock_is_the_prd_4_5_10_bound`（AST 查 timeout 引用常數且 ≤90）。 |
| §6.1 啟動自檢不變式 1～13 | ⚠️(M) | ✅ | [SA 判讀] 現況＝不變式 1、4、6、11、12、13 已有機械物（1 僅機械化嚴格遞增與值域，「HALT−DRAIN≥5」子句未機械化），2、3、7c 矩陣判 ➖，7 隨 §5 判 ➖；部分＝5（H7 中位牆鐘為占位值 60s）、10（啟動自檢無遙測來源／防休眠可用檢查）；未做＝7b／8／9（`ALLOW_WITH_CAP` 上限值／bypass 容器偵測／`.autoclaude/` gitignore 檢查），且 `load_policy` 越界為整組退回預設並出聲、而非條文的拒絕啟動（見 §16.4 C11）；再開症狀＝啟動自檢缺席的不變式所防之事實際發生（`bypassPermissions` 於非容器環境啟動、`.autoclaude/` 進了 commit；附 sid 或 commit 座標）。 【2026-10-12】不變式 8 已落地（`AutoClaude/autoclaude/execution/boot_self_check.py` 的 `permission_bypass_verdict`；鎖＝`AutoClaude/tests/execution/test_prd12_permission_bypass_invariant8.py`），未做剩 7b／9；再開症狀前半（`bypassPermissions` 於非容器環境啟動）與 §12 權限旗標列同一事件、已被觸發並落地，後半（`.autoclaude/` 進 commit）無樣本；格不變。【2026-10-12 第五列訂正】殘存再開症狀改寫為一句：7b／9 所防之事實際發生（`ALLOW_WITH_CAP` 上限值缺席而超額被用、或 `.autoclaude/` 進了 commit；附 sid 或 commit 座標）。 【2026-10-13 落款｜v2.1.20】格不變（⏸→本列只剩 7b）。不變式 9 第 3 子句（`.autoclaude/` 入 `.gitignore`）已落地（『Git repo 存在』子句刻意不拒絕非 git 目錄〔通過並 note〕、『工作區乾淨或已確認』子句未機械化）：`AutoClaude/autoclaude/execution/boot_self_check.py::gitignore_verdict`＋`state_dirs_to_guard`（`git check-ignore -q`，未忽略＝problem；非 git repo 通過並 note），兩份 .gitignore 補 `.autoclaude/`，鎖 `AutoClaude/tests/execution/test_prd61_gitignore_invariant9.py`（29 項），入口 DEF-200-530；7b（`ALLOW_WITH_CAP` 上限值）隨 §15.4 P4 列退役（帳號無超額池）⇒ 本列殘存再開症狀僅剩「.autoclaude/ 進 commit」，而它已有機械物。 【2026-10-13 落款｜v2.1.21】⏸→✅。依據＝Architect 鏡 ARCH-10／SA 鏡訂正句 C9（證據檔〈十-7〉）：該症狀已被不變式 9 的 `git check-ignore` 啟動自檢擋在源頭＝結構上不會再被觀測，轉格不排給未來事件（§16.1 (c)）；上列 v2.1.20 落款已依 C9 訂正為只落第 3 子句；不變式 5（H7 占位值 60s）／10（啟動自檢無遙測來源與防休眠可用檢查）的部分項維持上列現況所述，記為已知邊界。 |
| §6.2 R-6.2-2 CLI 版本相容＋DRY_RUN | ⚠️(S) | ✅ | [HEAD 現查] 殘留＝機制已落地（`AutoClaude/autoclaude/execution/boot_self_check.py` 的 `read_cli_version`／`cli_version_verdict`：版本讀取＋未知版本 loud＋DRY_RUN 提示；已驗證清單已補 2.1.295，見 v2.1.16 W3 落款），餘下的是隨 CLI 升版漂移的清單資料——寫本列當下本機 `claude --version`＝2.1.296、清單最新 2.1.295，啟動仍 loud 一次、不阻止啟動；補清單屬程式碼維護、不開修憲；DRY_RUN 判決未接執行器依設計（DEF-200-246 closed-by-decision）。**誠實揭露**：此殘留每次 CLI 升版即重現、無終點（版本號型永動源）；未驗證版本的後果＝每次啟動一則桌面通知＋略過已合併 worktree 清理，不影響執行；把「不在清單」從 loud 降為單行 log、或改以能力探針取代精確版本比對，屬 AutoClaude 設計變更，依 §16.5 (i) 由掌舵者立案。【2026-10-10 同日落款】掌舵者已立案、家族級判定已落地（§16.6 第 1 列）：patch 升版不再重現；新 minor／major 仍需補清單、仍 DRY_RUN＋loud。 【2026-10-13 落款｜v2.1.20】📎→✅。依據＝§16.6 第 1 列家族判定已把「每次 patch 升版即重現」的殘留治好；新 minor／major 是新事實、不是本列殘留（出現時補清單＝程式碼維護）。本機 2.1.296 親驗不 DRY_RUN。 |
| §8 列 1 非預期 429（推論端） | ⚠️(M) | ✅ | 現況＝limit 字樣→halt（`AutoClaude/autoclaude/plugins/token_guard/policy.py`、`AutoClaude/autoclaude/core/kernel.py`）與地板讀數已有，無 `Retry-After` 遵循／full-jitter／5 次重試；再開症狀＝一次推論端非預期 429（帶 `Retry-After` 且短於一個 halt 週期）使引擎直接 halt 或升級、而本可由退避重試化解（附 run log 與 `Retry-After` 值）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`AutoClaude/autoclaude/plugins/token_guard/thresholds.py::limit_retry_wait_decision`（`Retry-After`＋full-jitter；cap＝`max_retry_after_seconds` 出廠 300；最多 `max_limit_retries` 出廠 5 次；缺席／過長／額度硬線 ⇒ 既有 halt 路徑逐位元不變）＋ kernel 原地重跑同一 attempt（`core/kernel.py`、`core/wiring.py::_backoff_sleeper` 分片休眠可中斷）；鎖＝`AutoClaude/tests/core/test_kernel_limit_retry_prd8_1.py`＋`tests/plugins/token_guard/test_limit_retry_prd8_1.py`（77 項）。劃界：無標頭的 full-jitter 分支與「U5h 上修」不做（無標頭＝無伺服器建議，退避只是猜）。 |
| §8 列 3 git index.lock 陳舊檢查 | ❌ | ✅ | 現況＝零命中；唯一現象是一次瞬時鎖 rc=128、數秒自解（R206 證據檔，非陳舊鎖）；再開症狀＝一次真實殘留的 `index.lock`（非瞬時自解）使喚醒窗或救援序列卡住（附 sid＋git stderr）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`tools/lib/relay_machine.py::stale_index_lock`（鎖齡 >600s 且確認無 git 行程 ⇒ 改名 `index.lock.stale-<時戳>` 可逆；有行程或查不出 ⇒ kept；POSIX `pgrep -x git`／Windows `tasklist` 平台守衛）＋`_git_dir`（worktree／submodule 的 gitdir 解析）；接線於 `session_resume_planner.py` 續跑窗快照前；鎖＝`tools/tests/test_context_budget_guard.py`（臨時 repo 造鎖＋mtime 回撥＋pgrep 注入）。Windows `tasklist` 分支未實跑。 |
| §8 列 12 Prompt injection | ⚠️(S) | ✅ | 現況＝allowlist（`AutoClaude/autoclaude/infra/adapters/sdk_executor_adapter.py`）＋`.claude/settings.unattended.json` 已有，無對應「禁止未經確認的網路存取」的獨立層；再開症狀＝無人窗口逐字稿中出現經已放行指令（如 `python -m pytest*`）發出的對外 URL 呼叫（curl／wget／requests 等字樣與目的網址可逐字引用；附 sid＋逐字稿座標）。 【2026-10-13 落款｜v2.1.20】格不變（⏸）。無人窗 allowlist 預設拒絕已是第一層；顯式 deny（curl／wget／nc／ssh／scp／Invoke-WebRequest／WebFetch／WebSearch）屬守衛面 `.claude/settings.unattended.json`，同上待掌舵者核准後套用（證據檔〈五〉）。 【2026-10-13 落款｜v2.1.21】格不變（⏸）。掌舵者 2026-10-13「核准同意」已收；成品＝`apply_guard_face_three.py`（7 檔；本列對應件＝`.claude/settings.unattended.json` 顯式 deny 22 條）＋`precompact_restart_point.py`，待掌舵者親跑（分類器擋下主控對 `.claude/**` 的寫入）；套用 PASS 後轉 ✅。 【2026-10-13 落款｜v2.1.21｜掌舵者第 3 次親跑 apply_guard_face_three.py PASS】⏸→✅。依據＝`.claude/settings.unattended.json` deny 顯式增 22 條（`curl`／`wget`／`nc`／`ssh`／`scp`／`pip install`／`uv pip install`／`uv add`／`npm install`／`npx`／`brew install` 的 Bash 族與 PowerShell 同族、`WebFetch`、`WebSearch`）＝無人續跑窗禁網路／禁安裝；既有 allow（L2×Bash／PowerShell）與新 deny 交集為空（SD 鏡 D3 實查，不誤擋必要指令）；鎖＝`tools/tests/test_context_budget_guard.py` 姿態檔靜態半格（823 項 OK）。 【2026-10-14 訂正｜R213 第三窗 QA 鏡 F2／SA 鏡】本列上段所稱「823 項」＝`tools/tests/test_context_budget_guard.py` 整檔測試數（本場 824），不是這 22 條 deny 的鎖：`UnattendedPermissionPostureTest` 未釘 deny 內容（隔離複本刪 `git push*`／刪 22 條皆存活）；有牙的是 hook 層（無人值守 git commit／push／`gh pr create` rc=2）。依根 CLAUDE.md〈守衛面准入〉構造性命中計 0，登 R213 證據檔〈十一〉理論洞 P4；再開症狀＝無人窗口逐字稿出現經 settings 放行而 hook 未擋的 deny 清單內指令（附 sid）。格不變。 |
| §8 列 13 CLI 版本升級 | ⚠️(S) | ✅ | 殘留＝同 §6.2 R-6.2-2（機制已落地、清單為隨 CLI 升版漂移的資料；patch 升版即重現的那一半已由 §16.6 第 1 列的家族級判定治好，新 minor／major 仍需補清單，見該列誠實揭露）。 【2026-10-13 落款｜v2.1.20】📎→✅。同 §6.2 R-6.2-2 列。 |
| §12 權限旗標（不預設 skip-permissions／bypass 需容器偵測） | ⚠️(S) | ✅ |（凍結日現況）現況＝預設與喚醒窗皆不用 bypass（`tools/lib/resume_route.py` 走 acceptEdits＋settings），但引擎 `ExecutorConfig.permission_mode` 允許 `bypassPermissions` 且 `ALLOW_PERMISSION_BYPASS` 容器偵測零命中；再開症狀＝引擎於非容器環境以 `bypassPermissions` 跑了一次（附 config 與 sid）。 【2026-10-12 落款】症狀＝F-SBR-001 C1～C4 以 `bypassPermissions` 跑巢狀 claude（`AutoClaude/docs/03_testing/SddBridge_RealRun_Evidence_20261011.md` 第 13／80～84／391 行）；實作＝`AutoClaude/autoclaude/execution/boot_self_check.py` 的 `permission_bypass_verdict`（§6.1 不變式 8：旗標＋容器雙閘），測試＝`AutoClaude/tests/execution/test_prd12_permission_bypass_invariant8.py`；範本改 acceptEdits＋白名單，r5 真跑 3／3 步成功（n=1，haiku，僅 macOS）。劃界：VM 不偵測；只判引擎設定面（`--settings`／使用者層 `defaultMode` 不在射程）。詳修訂表 v2.1.18 所指證據檔〈四〉。 |
| §12 寫入範圍／治理檔禁寫 | ⚠️(S) | ✅ | 現況＝治理面禁寫已機械化（`.claude/hooks/block_destructive_git.py` 的 `_GOV_EXACT`＋`.autoclaude/` 前綴，含 `.env`），但 PRD 要求的 `.git/` 與 `~/.ssh` 未列入（專案根之外一律放行），「每個 Agent 只能寫入自己的 worktree」靠原生 isolation；且 `_GOV_EXACT` 不含 `tools/lib/resume_route.py`／`tools/lib/model_roles.py`（〈三〉#7）；再開症狀＝一次無人窗口寫入 `.git/`、`~/.ssh` 或其他治理面之外的路徑，或改動 `resume_route.py`／`model_roles.py`（自己的模型角色邏輯）的實錄（附 hook 痕跡或逐字稿座標）。 【2026-10-13 落款｜v2.1.20】格不變（⏸）。`_GOV_EXACT` 擴 `tools/lib/resume_route.py`／`tools/lib/model_roles.py`、根內 `.git/` 與 `~/.ssh/` 一律治理面——住 `.claude/hooks/block_destructive_git.py`，同上待掌舵者核准後套用（證據檔〈五〉）。 【2026-10-13 落款｜v2.1.21】格不變（⏸）。掌舵者 2026-10-13「核准同意」已收；成品＝`apply_guard_face_three.py`（7 檔；本列對應件＝`_GOV_EXACT` 增二檔＋`.git/`＋`~/.ssh/`）＋`precompact_restart_point.py`，待掌舵者親跑（分類器擋下主控對 `.claude/**` 的寫入）；套用 PASS 後轉 ✅。 【2026-10-13 落款｜v2.1.21｜掌舵者第 3 次親跑 apply_guard_face_three.py PASS】⏸→✅。依據＝`.claude/hooks/block_destructive_git.py` `_GOV_EXACT` 增 `tools/lib/resume_route.py`／`tools/lib/model_roles.py`，`govwrite_hit()` 增專案根內 `.git/` 整目錄前綴與家目錄 `~/.ssh/`（根外唯一例外，realpath＋normcase 比對）無人值守一律唯讀；鎖＝`tools/tests/test_block_destructive_git_r83.py::TestGovernanceFilesAreReadOnlyWhenUnattended`（PROTECTED 加二檔＋`test_git_dir_and_home_ssh_are_governance_when_unattended`：`.git/HEAD` 與注入 HOME 的 `~/.ssh/config` 無人值守 rc=2、有人值守 rc=0、家目錄其餘路徑放行）。 |
| §12 日誌遮蔽 | ⚠️(S) | ✅ | 現況＝token 不落痕跡為設計（`tools/lib/quota_meter.py`），PG 狀態庫有 `_redact`（`AutoClaude/autoclaude/infra/repositories/pg_state_repository.py`），無全域 `REDACT_SECRETS_IN_LOGS` 開關；再開症狀＝一次日誌或痕跡檔中發現憑證字串（附檔案座標，並先行輪替憑證）。 【2026-10-13 落款｜v2.1.20】⏸→✅。實作＝`AutoClaude/autoclaude/utils/redaction.py`（單一樣式表；`pg_state_repository`／`factory` 改 import）＋`utils/logger.py::RedactSecretsFilter` 掛每個 handler；開關 `REDACT_SECRETS_IN_LOGS`（出廠 on，`0/false/off` 關）；鎖＝`AutoClaude/tests/utils/test_redaction_prd12_log_masking.py`（56 項；真實 log 33 檔重放零誤傷）。劃界：`RawStreamLogger`（PTY 原始串流）不在射程。 |
| §13 使用條款人工檢核 | ❌ | ⏸ | 現況＝人工（法務）檢核從未發生：附錄 B-16 自註「無法核實」「仍為上線前必要檢核項」，B.3 #1 稱「這是唯一可能讓專案作廢的風險項」；docs 除 PRD 與 R98 外零記錄；非程式碼缺口，不以 📎 計入落地；再開症狀＝收到 Anthropic 使用條款變更通知、帳號警告或任何對自動化用量的官方詢問（附原文），或掌舵者決定上線前親自檢核（附落款）。 |
| §11.1 零 Token 遙測 6h 驗證 | ❌ | ✅ | 殘留＝驗收證據：機制（T5 唯讀端點＋快取＋TTL 節流，§4.1.1 T5 ✅）已在，缺一次 6 小時純遙測的零 token 驗證紀錄（docs 無此記錄）；非程式碼缺口，補件＝有人長跑一次並落款，無日曆義務。 【2026-10-13 落款｜v2.1.20】格不變（📎）。回溯法已試：`tools/probe/zero_token_telemetry_window.py` 掃本機 `quota_burn.jsonl` 與逐字稿，21 段 ≥6h 無 usage 區間中 0 段有哨兵讀數（巡邏只讀逐字稿、不寫燃燒帳）⇒ 本機結構上回溯不出。補件配方＝一個 6 小時無任何 session 的區間內由 launchd 每 15 分鐘跑一次 `--pace`（零 token 端點讀數）並比對首尾 pct，誰看到機器閒置 6 小時就能補。 【2026-10-13 落款｜v2.1.21】📎→✅。模擬驗收＝`tools/probe/zero_token_patrol_sim.py`（真 `_sentinel_tick` 連跑 24 拍、假端點 200→404→逾時→恢復、6 條斷言＋7 組控制組（DEV-M 補 late-probe／jitter-tick 兩格），`--selftest` rc=0）；模擬時鐘，不是真牆鐘；模擬與實機差異清單見 `docs/06_quality/CrossPlatform_R213_DebtZero_FourParty_Evidence.md`〈十〉；真機 6 小時牆鐘驗證**未做**（本 repo 無此紀錄）；本落款只證明『本 repo 巡邏／取數路徑在該輸入下零 token、關端點可降級』：權威讀數＝假端點自帳（非獨立來源）、本 repo 無「純遙測模式」的 `DRY_RUN=true` 旗標（對應物＝哨兵巡邏＋取數路徑；`dry_run` 僅為測試用執行器替身與開機自檢的版本裁決）、哨兵於 6h 整依設計 disarm。 |
| §11.2 離線模擬器＋性質測試 | ⚠️(M) | ✅ | [SA 判讀] 殘留＝機制（`decide()`＋單調／穩定性質測試）已在；缺獨立離線模擬器與 §4.2.7 七情境斷言（§4.2.7 已判 ➖）、DRY_RUN 一週，以及 H1 fixture（37 符號／19 翻動＋時間戳，零命中，且不得以合成序列頂替——原始痕跡 `autosdd_quota_degraded.jsonl` 住系統暫存、重開機即蒸發）；「重置後不暴衝」以 §16.4 C1 註記對齊 DEF-200-242；另登記 (a) §11.2 內被實況推翻而未入 C1～C12 的子句以本列登記、不改條文，(b) 離線模擬器是交付物、不是驗收資料（📎 定義下，交付物那一半由 `decide()`＋單調／穩定性質測試承接，本列不改判 ⏸），(c) H1 母體（37 符號／19 翻動）在本機已不可重建（痕跡住系統暫存）。 【2026-10-13 落款｜v2.1.20】📎→✅。補件＝`tools/probe/pacing_simulator.py --selftest`（餵合成 U5h/U7d/T_rem 進 `decide()`＋`quota_stability`：10 週期收斂、放寬不跳級、75% 由 band 常數保證、遙測中斷 11 分鐘退到 cap_prepare 以下；H1 以本機 `quota_burn.jsonl`＋`autosdd_quota_degraded.jsonl` 重建實測形態序列，關遲滯 90 次／開遲滯 81 次 cap 變動，開 < 關 成立）；rc=0（〔他包回報〕，見證據檔〈三-1〉A5；SA 鏡 2026-10-13 重跑：A5 PASS 6／FAIL 0 rc=0）。H1 不滿足 §4.2.4 fixture 自帶不變式（len==37／flips==19）：改以本機現存痕跡重建（196 符號／67 翻動，2026-09-20～10-12），不可跨機重現；『DRY_RUN 一週』本 repo 無「純遙測模式」旗標、不做；『§4.2.7 七情境』已退役（§16.7）。 |
| §11.3 凍結與喚醒（5s／kill -9／喚醒成本／FRESH） | ⚠️(M) | ✅ | [HEAD 現查] 殘留＝喚醒成本落帳已由 v2.1.16 W2 落地（`tools/lib/resume_cost.py`，每個 resumed 窗一行 jsonl，DEF-200-508 fixed），kill -9 回退（`AutoClaude/tests/test_r100_power_loss_protection.py`）與 FRESH 降級俱在；餘下為「注入 95% → 整段凍結」的 5 秒計時斷言（既有 `AutoClaude/tests/integration/test_sigint_checkpoint.py` 已量真實落盤路徑 ≤2 秒 SLA，殘留只剩整段凍結的計時）與落帳的 `pct_before`／`pct_after`（v1 恆 null）；「各 worktree `git status` 皆 clean」子句以 §4.5.1 ⏸ 列為前提（無人窗口不得 commit、救援為 patch 不動工作樹），視為歷史字面。 【2026-10-13 落款｜v2.1.20】📎→✅。補件＝`AutoClaude/tests/integration/test_freeze_timing_prd11_3.py`（注入 95% ⇒ halt→checkpoint 原子寫入→state 落盤整段計時：file 後端 0.0035s／in_memory 0.0005s ≤ 5s；真子行程 `os._exit` 死在寫入三階段皆回上一份有效版；9 項）。`pct_before`／`pct_after` 維持 null（A5c 列）。 |
| §11.7 多實例配額 | ⚠️(S) | ✅ | 殘留＝機制（目錄項派發帳，§4.7）已在，單測僅在 `tools/tests/test_context_budget_guard.py`；缺「同帳號同時啟動兩個專案」的整合驗證（`U5h` 燃燒率不超過 `V_safe` 的 1.2 倍；PRD 原文以 Daemon 為單位，本 repo 對應目錄項派發帳）。 【2026-10-13 落款｜v2.1.20】📎→✅。補件＝`tools/probe/two_project_fanout_probe.py`（兩個行程對同一派發帳連續搶 30 回合，每回合成功總和恆 ≤ cap；rc=0〔他包回報〕，見證據檔〈三-1〉A7；SA 鏡 2026-10-13 重跑：A7 rc=0）。探針複製 `quota_gate()` 三步形狀（順序鎖＋對照組自證），『燃燒率≤1.2×V_safe』子句不涵蓋（V_safe 已退役）。 |
| §11.8 24h 端到端 | ⚠️(M) | ✅ | 殘留＝驗收證據：修訂表 v2.1.13 列記 2026-08-31 單次 reset 喚醒實戰全通，缺 24 小時／≥4 次 reset 的連續紀錄；補件＝一次真實長跑落款，無日曆義務。【2026-10-11 落款】mac 真機到點後尾段三段全通一次（真 launchd：手寫停機標記→哨兵 `arm_reset`→calendar 到點→`probe`→探測→真 `claude -p -r`（fable）→handback→`relay_done`→哨兵掛回；含 7-C／7-E 修後行為與 job 內 bootstrap 另一 label），證據＝`docs/06_quality/CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md`〈十一〉；仍缺 24 小時／≥4 次 reset 連續紀錄與 Windows，殘留照舊、不改格。 【2026-10-13 落款｜v2.1.20】格不變（📎）。需 24 小時牆鐘與 ≥4 次 reset；本窗週軸已 95%，起跑屬下一次額度視窗的事。 【2026-10-13 落款｜v2.1.21】📎→✅。模擬驗收兩層＝`tools/probe/day_long_relay_sim.py`（1440 拍、翻頁 4 次、7 條斷言＋5 組控制組，rc=0；有效工作佔比 0.875（根層模型）／0.906（引擎層非等待佔比；F4 修前 0.895）；目標 0.80 為執行者自訂、由該次實測導出（PRD 無數字）；根層模型未計單次 spawn 3600s 逾時與每窗 `max_spawns`（出廠 2），真機佔比上限遠低於此；『`U7d` 未觸 `WEEKLY_HALT`』為合成輸入（40%→55%）的性質）＋`AutoClaude/tests/integration/test_day_long_resume_prd11_8.py`（真 kernel＋`AutoResumeService`、模擬 24.00 小時（F4 修前 24.67）、4 次撞線、14 項 rc=0）；模擬時鐘，不是真牆鐘；「翻頁後首拍 cap ≤ cap_notice」依 §11.2 註記 C1 只印不擋；差異清單同上。 |
| §15.5 紅線 1～12 | ⚠️(S) | ✅ | [SA 判讀] 唯一資料殘留＝紅線 11 的 CLI 已驗證版本清單（範圍已因 §16.6 第 1 列家族判定縮小為新 minor／major）。狀態清單（非殘留）：紅線 1、3、4、6、8、9、10、12 各有機械物，5、7 矩陣判 ➖；紅線 2 以預設 FREEZE、無 ALLOW_WITH_CAP 路徑滿足（opt-in 路徑不存在＝無法誤開，超額政策殘留見 P4 列）。 【2026-10-13 落款｜v2.1.20】📎→✅。紅線 11 的清單殘留同 §6.2 R-6.2-2 列結案；其餘紅線機械物不變。 |
| 施工圖 A4：R108 BurnDown 增補（擬 §4.2.9 清倉模式） | ❌ | ✅ | [SA 判讀]（凍結日現況）現況＝Adopted（修訂表 v2.1.10 列）但零落地（`AUTOSDD_QUOTA_BURNDOWN`／`burn_down` 於 `tools/`、`.claude/`、`AutoClaude/autoclaude/` 零命中，PRD 本文無 §4.2.9，帳本無開帳列），落地須碰守衛面 `quota_policy.decide()`，依根 CLAUDE.md〈守衛面准入〉須先附暴露證據；再開症狀＝掌舵者下清倉指令（明示要用掉將作廢的額度）而 `--pace` 仍把派工壓在 cap≤2（附 `--pace` 畫面與 sid）。 【2026-10-12 落款】症狀＝同窗掌舵者指令（逐字見證據檔〈一〉）＋`--pace` cap=1（sid `ed1c9022-22cc-4974-a8b3-9d4ebfa5f6bd`；暴露度＝真實互動窗的掌舵者指令＋sid，畫面為主控同窗自跑、先於指令約 3 分鐘）；實作＝`tools/lib/quota_burndown.py`（載體依 QB3 三收：落款檔六欄＋CLI 唯一寫入口＋`AUTOSDD_QUOTA_BURNDOWN_OFF` 只准關；生效判準＝附錄 §3.3 全合取、fail-closed；BD-1 乘數地板、夾層 `ceil=cap_notice`（QB1）、BD-2′ 跨窗攤提暫停＝主控增補裁決〔證據檔〈二-2〉〕）＋`decide()`／`band_inputs()` 各一個預設不生效參數；測試＝`tools/tests/test_quota_burndown.py`（附錄 §8 BD-1～BD-9＋BD-2′）；親驗＝同窗 `--issue weekly_all` 後：決策 cap 1→`cap_converge`（=4）；`--pace` 標題 cap 1→2（`quota_stability` 遲滯，每 ≥300 秒 +1 至軸值）、現在可派 1→2（rec 封頂 `cap_prepare`，不是放到 8）；同讀數反事實由兩鏡以落款檔 `readings_at_issue` 重算（逐字見證據檔〈三-3〉）。效果帶＝被點名軸低於 prepare 錨點（出廠 85%）；≥ 錨點時授權只把該軸 cap 1→2、現在可派維持 1（附錄 §4.4 prepare×far 格；要放寬 prepare 帶屬另一次修憲）。操作入口＝`python tools/lib/quota_burndown.py --issue <kind> --directive "<逐字>"`／`--status`（rc=0 生效）／`--revoke`；kill-switch `AUTOSDD_QUOTA_BURNDOWN_OFF=1`。劃界：載體不具防偽（附錄 §3.4）、落款綁 `until_resets_at` 時刻、不綁視窗身分（同窗 `resets_at` 每次讀數皆不同字串；週軸另有改錨 2 次：1 次提前、1 次後移——提前者使落款活過視窗、後移者使落款提早失效，登 P4）；Q-cross 只暫停攤提、不送 BD-1；model-scoped／fallback 軸逐格不動；must-finish 仍在最後；附錄 §7（併入本文的草案文字：`BURNDOWN_CAP_CEILING`、§8 例外表第 10 列、§9 指標名）不在本版射程，§6.3 兩計數器以 `autosdd_burndown_events.jsonl`（僅 `--pace` 路徑寫）為等價物；接力 band 判準②／`draining()`／簡報的 `decide()` 呼叫端不帶授權（附錄 §1.3）；落款為單槽（同窗第二則指令覆寫前一份）；Windows 未驗（新增面＝`quota_gate.py` 無 try 直接 import `quota_burndown`、CLI 在 cp950 主控台的輸出；該機驗收可加一行 `& .\.venv\Scripts\python.exe tools/lib/quota_burndown.py --status`，預期 rc=1、首行「清倉授權：沒有有效落款」）。詳修訂表 v2.1.19 所指證據檔。 |
| 施工圖 A7：R121 無人續跑受控 commit／push（擬 §4.5.11） | ❌ | ➖ | 【v2.1.65】掌舵者 2026-12-30 親打「A7 不准」：依設計不做。原現況＝施工圖 Status＝Proposed（`docs/04_planning/PRD_Amendment_R121_UnattendedCommitPush.md`），`AUTOSDD_UNATTENDED_PUSH_OFF` 零命中，`.claude/settings.unattended.json` deny `git commit*`／`git push*`；碼面落點碰守衛面，依〈守衛面准入〉須先附暴露證據；再開症狀＝一次有 sid＋seq 的「喚醒窗改完檔卻因不能 commit，隔日才由人收尾」實錄。 |
| §4.4.3 Agent 硬性預算（turns／wall／quota_pp／×0.5） | ⚠️(M) | ✅ | 現況＝只有牆鐘一軸（`step_timeout_seconds`，出廠 600）；`MAX_STEP_TURNS`／`MAX_STEP_QUOTA_PP`／`DRAIN_BUDGET_FACTOR` 零命中，且 `--max-turns` 於本機 CLI help 查無（見 §16.4 C3）；再開症狀＝一次單一 Step 失控（回合數或額度燒掉遠超預期，附 sid＋step_id）而牆鐘 timeout 未能攔住。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝牆鐘軸 `step_timeout_seconds` ✅；回合數軸 CLI 無 `--max-turns`（§16.4 C3，本機 help 現查）；額度軸由 kernel `is_quota_limit_text`→halt 與 TokenGuard `quota_halt_pct` 承接（本版 §8 列 1 再加有界退避）。 【2026-10-13 落款｜v2.1.21｜Architect 鏡判「不合理」→DEV-I 同窗實作，依 §16.5「➖ 列被推翻」自 §16.7 移回本表】➖→✅。依據＝三軸各有承接：①回合數軸有原生旗標且已可設——`claude.max_turns_per_step`（`AutoClaude/autoclaude/utils/config.py` `ClaudeConfig`，預設 None＝不送旗標＝出廠行為；設定時經 `ClaudeConfig.base_args()` 於 `pty_executor.py`／`prompt_dispatcher.py` 兩條 argv 組裝路徑追加 `--max-turns <N>`；測試＝`AutoClaude/tests/test_max_turns_per_step.py`）；②牆鐘軸預設有界——`playbook.step_timeout_seconds`（出廠 600）；③額度軸由撞線 halt 承接（`TokenGuardPlugin.evaluate_quota`）。誠實劃界：逐步 pp 成本上限（`MAX_STEP_QUOTA_PP`）仍無量測源，以全域 `quota_halt_pct` 承接，不虛構逐步量測。 |
| §4.5.2 分片休眠＋時鐘跳躍偵測 | ⚠️(M) | ✅ | [HEAD 現查] 現況＝引擎等待已由 v2.1.16 W3 改走分片休眠（`AutoClaude/autoclaude/utils/sliced_sleep.py`；時鐘跳躍容忍與行程內等待上限進 `TokenGuardConfig`）；殘留＝剩餘 > `max_inprocess_wait_seconds`（出廠 18000）的長睡被拒後，無任何根層元件自動承接，引擎只以 rc=1 退出並於 log 明示需外部重啟（〈三〉#3）；PG／Dual 後端的拒絕路徑未實跑、機器睡眠下單調鐘行為只依文件（〈三〉#9）；再開症狀＝一次真實 >18000s 等待被拒後無人續跑（附 sid），或 PG 後端真跑拒絕路徑。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝分片休眠＋時鐘跳躍 ✅（v2.1.16 W3）；>`max_inprocess_wait_seconds` 的長睡拒絕＝PRD §4.6 自身替代路線（長等待交排程器）：引擎把真實續跑時刻寫進 checkpoint（`AutoClaude/autoclaude/core/services/auto_resume.py::_pin_resume_time`）並 rc=1 退出，由**外部**（人工或自備排程器）在續跑時刻後重啟 `python -m autoclaude` 即由 `AutoResumeService` 自動續跑【v2.1.21 訂正：本 repo 不自備引擎排程器、launchd nightly 跑的是測試不是引擎，`auto_resume.py` 註解自陳須外部重啟；退役依據＝§4.6 自身替代路線「長等待交外部排程」，不是「已有排程器承接」】；再蓋一個根層承接元件＝同一份知識住兩個家（該檔註解自陳）。 【2026-10-13 落款｜v2.1.21｜Architect 鏡判「不合理」（原依據「交排程器」在引擎路徑無元件承接）→DEV-I 同窗實作，依 §16.5「➖ 列被推翻」自 §16.7 移回本表】➖→✅（〔OI-20261120-015〕待真機驗證）。依據＝`AutoResumeService._wait` 拒絕長睡且 checkpoint 已確認落地時，環境變數 `AUTOCLAUDE_EXTERNAL_RESUME_CMD` 非空即呼叫一次外部續跑指令（`AutoClaude/autoclaude/core/services/external_resume.py`；預設空＝行為逐位元不變）；承接者＝`tools/lib/engine_resume_job.py`（`AutoSDD_EngineResume_<playbook 雜湊>_<觸發分鐘>` 一次性 launchd／schtasks 工作、時刻＝續跑時刻＋`RESET_SKEW_SECONDS`、`--run` 跑完自拆且擋 >30 日過期誤觸發、取證＝launchd 回讀逐項比對／`NextRunTime` 非空否則 rc=1）。測試＝`AutoClaude/tests/core/test_auto_resume_external_resume_cmd.py`（17）與 `tools/probe/engine_resume_job_sim.py --selftest`（13，由 `SimulationProbeSelftestTest` 閘門化）。誠實劃界：真機掛／拆未驗證（Windows schtasks 全分支未實跑）；排程工作只帶白名單環境，續跑引擎看不到殼層機密（需 Brain 的 playbook 把金鑰放 config.yaml）；驗收＝以 `sleep` 型 playbook 註冊→`launchctl print`→到點→`launchctl list \| grep EngineResume` 為空。 |

### 16.3 三個誠實數字（不把結案包裝成 100%）

| 數字 | 值 | 算式與出處 |
| :---- | :----: | :---- |
| (a) R211 原算法覆蓋度（點名範圍 80 列） | **60.3%** | 矩陣 §1.1：(Σ✅×1＋Σ⚠️×0.5)÷(列數−Σ➖)＝(22＋0.5×44)÷(80−7)＝44.0÷73；同算法於本表全母體 101 列＝(29＋0.5×51)÷(101−10)＝54.5÷91＝59.9%。**原樣保留、不重算、不當門檻**（母體未變） |
| (b) 分類後各格列數 | ✅ 29／➖ 33／⏸ 31／📎 8（合計 101；v2.1.17 當日快照，其後轉格見修訂表 v2.1.18／v2.1.19，本格不重算） | 矩陣原判 ✅ 29 列＋§16.2 逐列結案 72 列；交叉表見下 |
| (c) 退役後母體落地率 | **54.4%** | (✅＋📎)÷(總列數−➖)＝(29＋8)÷(101−33)＝37÷68 |

交叉表（矩陣原判 → 本章結案格）：

| 矩陣原判 | 列數 | ✅ | ➖ | ⏸ | 📎 |
| :---- | ----: | ----: | ----: | ----: | ----: |
| ✅ | 29 | 29 | 0 | 0 | 0 |
| ⚠️ | 51 | 0 | 19 | 25 | 7 |
| ❌ | 11 | 0 | 4 | 6 | 1 |
| ➖ | 10 | 0 | 10 | 0 | 0 |
| **合計** | **101** | **29** | **33** | **31** | **8** |

**讀法**：📎 的 8 列中，§11.1（6h 零 token 驗證）與 §11.8（24h 端到端）是尚未發生的長跑證據，仍計入 (c) 分子——這是 (c) 偏高的方向；§13 條款檢核因從未發生、且 PRD 自稱最高風險項，列 ⏸ 不計入落地。(c) 不是給人追的目標。它低於 (a)，是因為 (a) 給 ⚠️ 半分、(c) 對 ⏸ 列一律 0 分、不給部分得分；它的作用只是誠實揭露——退役之後仍有 31 列是「有意延後、等症狀」而不是「做完了」。**結案判準是 §16.1 的「無未分類列」，不是任何百分比。** (a)(b)(c) 皆為 v2.1.17 當日快照：之後不重算、不當門檻、不當開輪理由（§16.5）。矩陣 §1.2 (c) 的 §6 設定面鍵級落地率 38.9% 原樣留在矩陣、本章不重算：§6 三列已以 ➖ 退役（Daemon 形態寫成、換形態後鍵無對映），各鍵的功能面歸屬列見 §16.2 該三列。

> 🔴 【v2.1.21 註記】上列 (a)(b)(c) 與交叉表仍是 v2.1.17 當日快照，數字不動，其後轉格（v2.1.18～v2.1.21）見修訂表；v2.1.21 起 ➖ 47 列移出結案表（§16.7），(b)(c) 不重算。上段讀法所稱「見 §16.2 該三列」的 §6 三個 ➖ 列，自本版起改見 §16.7 同名列。

### 16.4 條文落差修憲項 C1～C12 與程序債 N1 的處置

矩陣 §5（標題「PRD 條文已被程式實況推翻」）列出 12 筆落差（判準＝實作沒照 PRD 做者修實作、PRD 與實測不符者才修憲；本 12 筆皆屬後者或 PRD 內部自相矛盾）與 1 筆程序債。依 R110 判例不疊層：**不改既有條文一字**；每筆在其 PRD 座標處就地追加一行 `🔴 【v2.1.17 註記】`（實況一句＋實作座標＋處置）。實作座標一律於撰寫當下以 HEAD 現查（符號、檔案存在，零命中者以 grep 重驗）；矩陣的行號只當線索、不引用。下表為索引：

| ID | 座標（註記所在處） | 處置一句 |
| :---- | :---- | :---- |
| C1 | §11.2「重置後不暴衝」（另 §4.2.4 (c) 的括號論據） | 以 DEF-200-242 為準：free 帶直通為設計，本條視為未承重的目標句；(c) 以它為「已經有既有守衛」的論據同步失效 |
| C2 | §4.5.3 步驟 1（另 §4.5.10 R-4.5.10-1、§6 區塊 9） | 以實作為準（端點新鮮且每軸 <100%），不補 `RESET_CONFIRM_PERCENT`＜10% 門檻 |
| C3 | §4.5.4 喚醒指令範例（另 §4.4.3、附錄 B-10） | `--max-turns` 於本機 CLI help 查無：範例旗標視為歷史字面，B-10 降讀為「未核實」【v2.1.21 訂正｜DEV-I 零 token 實測】help 查無為真（`claude --help | grep -c -- '--max-turns'`＝0），但據此推論「旗標不存在」是方法錯誤：判別法＝`claude -p <旗標> </dev/null` 的錯誤類別（輸入缺席先於任何 API 呼叫）——`--max-turns 3` 回 Input must be provided（旗標被接受）、`--definitelynotaflag` 回 unknown option（對照組）；claude 2.1.296 實測，記載見 `AutoClaude/autoclaude/utils/verified_cli_versions.py`；B-10 原記載恢復為真。 |
| C4 | §4.5.4 喚醒指令範例 | `--allowed-tools` 視為歷史形態；白名單由 unattended settings 承接 |
| C5 | §4.5.2（另 §6 區塊 9） | `RESET_BUFFER_SECONDS`＝實作的 `RESET_SKEW_SECONDS`（120）；一個語意一個名字、不合併數值 |
| C6 | §4.5.4 AUTO 判準（另 §6 區塊 9） | 單位以位元組為準（出廠 32MiB）；weekly→FRESH 規則維持未實作，由 §16.2 §4.5.4 列承接 |
| C7 | 附錄 B-09 | `default`＝被 CLI 接受的隱藏別名（help 不列）；最保守模式 help 名為 `manual` |
| C8 | §6 區塊 3／4 鍵行（另 §4.2.3 決策序、§4.2.8） | 以實作為準：單一 band 組＋單一 pace_ceiling；不補 `WEEKLY_*` 等鍵 |
| C9 | §1.2 原則 2 | 補明文例外：互動回合且 L0 無法給正向結論時的單次付費探針；無人回合零付費 |
| C10 | §4.5.5 | 「保守推估」與「每 30 分鐘輪詢」字面作廢，以 §4.5.10 R-4.5.10-2 為準 |
| C11 | §6.1 末句 | 分兩層讀：hook 側 fail-open＋loud／CLI 側拒絕啟動；兩層皆不得靜默 |
| C12 | §4.1.3 | 註記實作值（`_ROLLOVER_EPS`＝0.5pp）與理由：更靈敏、方向安全 |
| N1 | 修訂表 v2.1.5／v2.1.6／v2.1.8／v2.1.9 四列 | 狀態字面保留為史料、不改；實際落地紀錄見 R100／R102／R107 複審（矩陣 §5 N1） |

**N1｜修訂表狀態字面落差（程序債，非條文衝突）**：v2.1.5（「待四方複審後生效」）、v2.1.6（「規格化後待實作」）、v2.1.8（「僅完成規格化」）、v2.1.9（「待再審」）四列的狀態字面與實況不符——對應內容已落地並有複審紀錄（§4.5.6／§4.5.7／§4.5.8＝DEF-200-146／148 fixed；§4.5.9／§4.5.10／§6.2／§4.2.4＝DEF-200-204／205 fixed，R102 四方終審 4/4 APPROVE_WITH_FIXES）。處置＝**不改那四列**（R110 判例；v2.1.10 列已逐字承認這四列維持待審字面），字面保留為史料；是否算已生效的程序裁決不在本版，也不構成未結項。本章把 N1 所列已落地並經複審的 v2.1.8／v2.1.9 內容視為現行文；未決的只有修訂表狀態字面。

### 16.5 再開規則（本節只管「是否修憲」；軌道① 系列的再開觸發＝範本〈🏁〉T1～T4，本節被其引用）

v2.1 自 v2.1.17 起**凍結**。修憲只由下列三種觸發之一開啟：

1. **(i) 掌舵者直接立案的新需求**——附掌舵者原文（同修訂表既有體例）。
2. **(ii) 缺陷帳本新立 P≤2 未結列，且根因落在本 PRD 範圍內的機制**——附缺陷 ID（CI／nightly 轉紅、經入帳而根因在本 PRD 機制者亦屬本款）。
3. **(iii) §16.2 某個 ⏸ 列登記的再開症狀實際發生**——附 sid、log 或痕跡列座標（該列「再開症狀」欄要求附什麼，就附什麼）。`docs/06_quality/CrossPlatform_R211_ZeroTrust_Audit_113.md`〈三〉理論洞表中**沒有**對應 §16.2 列的條目（#5／#6／#10／#12／#13；另 #1／#3／#4／#8／#9 自 v2.1.21 起因其對應列退出 §16.2〔移至 §16.7〕而併入）以其「再開症狀」欄為同款觸發源——它們是實作面或流程面 P4、不入本 PRD 母體，但再開語意相同。⏸ 沒有掃描器——它是症狀索引，不是待辦清單；觀察者＝掌舵者回報，或任一視窗在新立 DEF 列／寫證據檔時對照 §16.2「再開症狀」欄，命中者在該 DEF 列「分流去向」標 §16.2 座標（本款的唯一入口）。

明文：**沒有**日曆觸發、**沒有**輪號觸發、**沒有**逐輪遞延的待辦清單、**沒有**覆蓋度百分比門檻。覆蓋度（§16.3）是 v2.1.17 當日的快照，不是開輪的理由；整合迭代（軌道①）對本 PRD 的唯一義務，是檢查上列三觸發是否成立——不成立即本 PRD 零工作。

再開時只動被觸發的那一格——⏸ 列轉 ✅ 或 ➖（或 ➖ 列被推翻），以修訂表新增一列、並在該列結案格就地追加一行註記落款；不重量覆蓋度、不重算 §16.3、不重排母體。母體本身凍結：新需求立案時自帶結案格（落 §16.6），不併入 101 列。凍結後新發現的條文↔實作落差一律不修憲、不開輪，以現查為準；僅當它使某 ⏸ 列的症狀實際發生才走 (iii)。

### 16.6 凍結後立案項結案帳（§16.5 (i) 的新需求自帶結案格；母體 101 列不動）

凍結後經 (i) 立案的每一項，落地時在此追加一列（同 §16.1 四格體例，附依據或再開症狀）；本表為空＝凍結後零立案。

| 立案日期 | 需求（掌舵者原文摘要） | 結案格 | 依據／再開症狀 |
| :---- | :---- | :----: | :---- |
| 2026-10-10 | CLI 已驗證版本清單不再比精確 patch 版號（掌舵者原文選項：「CLI 版本清單不再比精確版號」；對應 §16.2 §6.2 R-6.2-2 列揭露的版本號型永動源） | ✅ | 依據＝`AutoClaude/autoclaude/utils/verified_cli_versions.py` 新增純函式 `family_verdict`（major.minor 相同且 patch ≥ 該家族最低已驗證版 ⇒ 家族級已驗證：不 DRY_RUN、不通知；新 minor／major 或讀不到版本仍 DRY_RUN＋loud），`boot_self_check.cli_version_verdict` 只消費它；R-6.2-2 三條意圖不變（版本讀自 `claude --version`、清單 git-tracked 帶核實事實、未知不阻止啟動但 DRY_RUN＋loud）；本機 2.1.296 親驗不再 DRY_RUN；紅綠測試住 `AutoClaude/tests/test_r100_boot_self_check.py` |
| 2026-10-11 | 額度／模型參數檔跨機同步與維護（掌舵者原文：「如何將兩邊的 .env 同步，哪邊才是正確完整的？這個參數檔該如何維護？」；對應 §6 設定面，本項不改 §6 任何既有鍵或出廠值） | ✅ | 依據＝新增追蹤檔 `env.shared`＋四層載入鏈（行程 env ＞ `AutoClaude/.env`〔引擎 3 鍵〕＞ 根 `.env` ＞ `env.shared` ＞ 出廠 `ENV_SPEC`）＋ `python tools/lib/quota_policy.py --env-doctor [--fix]`；實作座標 `tools/lib/quota_env_layers.py`（harness 與引擎同一條鏈，引擎側 `AutoClaude/autoclaude/utils/config.py::_ENV_FILES`）；PRD §6 只規範 `.env.example` 的鍵集合與出廠值（出廠值不動），對「哪些檔、什麼順序」零規範，故本項不改任何既有條文；治理面保護＝`.claude/hooks/block_destructive_git.py` 的 `_GOV_EXACT` 納管 `env.shared` 與 `tools/lib/quota_env_layers.py`（PRD §12 禁寫 `.env` 的對應面）；測試住 `tools/tests/test_quota_env_layers.py`；詳 `docs/06_quality/CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md`〈二〉-6。【2026-10-11 同日追記】掌舵者原文「幫我設計自動同步機制！==> 下次在 Windows 執行時，幫我自動同步！」⇒ 新增 git `post-merge` hook `tools/git-hooks/post-merge`：`git pull`／merge 成功後自動體檢，問題全是可自動修的旗標才 `--fix`（先備份）再體檢一次，含需人判斷的旗標則一個檔不動只出聲，永不讓 merge 失敗；兩平台同一支（Windows 實機未驗）；鎖＝同測試檔 `TestPostMergeHook`；詳同證據檔〈二〉-11【2026-10-14 追記】Windows 半邊首次實跑＝windows-compat-ci nightly-full run 38440002419 步驟 #13（windows-latest；bare remote＋clone＋Junction `.venv`、真 `git pull --ff-only` 觸發 `post-merge`：`env-sync-e2e: pull rc=0`、備份＋選擇性修復＋`--env-doctor` rc=0、負控第二次 pull 無 hook 出聲）PASS；mac 半邊＝R213 證據檔〈十一-4〉6 情境 42 斷言；掌舵者實機（cp950 主控台）殘留照舊。 |
| 2026-10-14 | halt 標記等待期須辨識「同專案其他 session 已接手」（掌舵者原文「沒有積欠技術債與解決已知的所有ＢＵＧ」第十次響應途中零信任重驗所發現；對應 §4.5.6 零人工 reset 喚醒與 `halt_verdict` 既有「防雙窗」語意；本項新增 `disarm` 的第二種出現原因（同專案他 session 已接手），與 R-4.5.10-4「僅自我解除門檻成立時」字面不一致處以本列為例外、不改條文本體，以 `sentinel_decided` 理由含「接手」與 `sentinel_disarm.cleared_halt=true` 分辨） | ✅ | 依據＝`DEF-200-532` fixed：`tools/lib/sentinel_lifecycle_arm.py::superseding_session`（同專案他 session 於標記後累積 ≥ 武裝門檻 24 回合且 600s 的活動 ⇒ 人已接手；量不到一律不算）、`quota_messages.halt_verdict(..., superseded_by=)` 於標記仍有效時回 `disarm`＋`clear_halt`（本 session 已在兌現時刻後自行續跑者先失效、走 idle 判定）、`_sentinel_tick` 以逐字稿父目錄為同專案範圍（退路＝slug 推導）並清標記、痕跡帶 `cleared_halt`；真機證據＝R213 W5 姊妹檔〈十三-4〉（2026-10-14 13:48 哨兵 d364151e 自行 disarm、標記消失、`launchctl print` rc=113）；再開症狀＝同專案他視窗持續工作期間，任一哨兵仍對已關閉視窗的有效 halt 標記判 `arm_reset`／`probe` |
| 2026-11-18 | 換 session 改依快取成本、補主控與子代理保溫（掌舵者原文：「請檢討context 25萬就切換Session的合理性, 是否應該專注在不要讓Cache過期(目標在此)! … 本末倒置!」；對應 §4.5.4 成本盲點、§4.3 line 1022 交棒路線、§11.3 喚醒成本） | ⏸ | 依據＝設計 `docs/02_architecture/SessionSwitch_CostModel_Design.md`、TCS `docs/03_testing/contracts/TCS-SessionSwitch-CostModel-20261118.md`、ADR-XPLAT-004 §2.19；實作＝`tools/lib/sessionctl/{costmodel,keepwarm,longwait}.py` 與硬線／F4 改寫（`switch.py`、`seal.py`、`converge.py`、`forward.py`、`handoff.py`）；缺陷 DEF-200-613／614／615 fixed；真機自驗＝`python tools/realverify.py`（結果帳 `docs/06_quality/RealVerify_Result_Ledger.md`）。**⏸ 的原因（誠實）**：①〔已解除，R216 WP-G〕量測端已落地——`python tools/probe/waste_census.py --switch-metrics`（M-K1～M-K6）／`--replay-switch`／`--calibrate-switch`，判準在 `tools/lib/wastecensus/sections_keep.py`，真逐字稿實跑入帳 RealVerify RV-SC1／SC2；②〔已解除，R216 WP-F〕park 到點選路（REQ-SS-19）已落地——`park.fire_route`＋`park_cli.spawn_resume`，選路與痕跡真排程驗證入帳 RV-PR1／PR2（到點真開 `claude -r` 互動視窗這一步仍〔OI-20261120-009、OI-20261120-003、OI-20261120-007〕待掌舵者目視 V-SS5）；③E2E-SS-04（`-p` 模式快取層）／E2E-SS-05（上線 14 天後 M-K2＝0）／V-SS1～V-SS4／V-SS5 互動真機項尚未全數入帳——全部入帳且 QA 獨立審查 PASS 後轉 ✅。再開症狀＝連續 14 天 M-K1（主控可保溫閒置後重寫）> 2 件，或 M-K2（閒置 50～60 分後的 auto 壓縮）≥ 1 次，或 M-K5 保溫成本 > 所避免重寫的 1 倍。【v2.1.43 加註】本列原則（上下文大小不是換的理由）自 2026-12-17 列／§4.5.15 起延伸至子代理；其「讀價 0.1」係數由 v2.1.43／ADR-XPLAT-004 §2.24 D1 依模型取代為單一家 `read_weight`（Opus／Sonnet 5.5＝0.05），見 R-4.5.15-2 |
| 2026-11-20 | 額度牆前的快取續航與到點喚醒（掌舵者原文：「五小時重置前, Usage 100% 是否加溫棒使Cacahe維持新鮮的機制就起不了作用了, 請檢討!」「…完全沒有自動重跑, 保溫棒也沒有起作用, 請重新檢視整個方法論, 讓機制完備!」；對應 §4.2.3、§4.5.7、§4.5.11、§11.3、§11.4 的 v2.1.24 段，`docs/02_architecture/SessionSwitch_CostModel_Design.md` X-7 有條件再開，`docs/02_architecture/WorkProgress_Axis_Design.md` §7.1 的 park 用途改語意） | 〔OI〕 | 依據＝設計 `docs/02_architecture/QuotaWall_CacheContinuity_Design.md`、TCS `docs/03_testing/contracts/TCS-QuotaWall-20261120.md`（REQ 61／AT 82／E2E 30／MU 51）；實作座標（待落地）＝`tools/lib/sessionctl/quotawall.py`、`qw_schema.py` 與 `keepwarm.py`、`holder.py`、`seal.py`、`watch.py`、`park.py`、`park_cli.py`、`oldwin_park.py`、`oldwin.py`、`procstop.py`、`converge.py`、`midwork.py`、`forward.py`、`tools/session_resume_planner.py`、兩支 hook 接點、`tools/lib/wastecensus/sections_wall.py`。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段、程式未實作，待實作與待驗收項由 OIR 承接（OI-20261121-003），主控凍結本規格時以 `python tools/openitems.py open` 登記（實作 1＋E2E 30＋設計 §17.2 OI-a～f）後把 OI id 回填本格；R217 v2.1.23 未落款前依其已凍結附錄 A-5 先行適用，回填前視同未結。轉 ✅ 條件＝TCS §7 交卷判準 1～5 全部成立（含上線前校準閘）。再開症狀＝上線後準備帶期間仍出現新派工被牆腰斬（附 sid＋行號）；或牆內仍出現保溫叫醒 429；或任一 park 到點在主載具與備援之下仍未續上（M-K9「宣稱已排程但未續上」≥ 1，附 sid）；或任一續航路徑終止使用者仍活著且未卡死的互動視窗 |
| 2026-11-20 | 真機驗證載具的副作用隔離（掌舵者原文：「這個Sesseion是誰開的, 根本是狀況外, 若沒有功能, 請關閉, 不要浪費TOKEN, 並回報BUG, 看要如何防止這種情況」「…把BUG徹底清除! 請進入檢討AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md」；對應 §11.9 R-VER-1～6、§11.4 v2.1.25 註記、§15.5 紅線 13） | 〔OI〕 | 依據＝設計 `docs/02_architecture/RealVerify_SideEffect_Isolation_Design.md`、TCS `docs/03_testing/contracts/TCS-SideEffectIsolation-20261120.md`（REQ 42／AT 50／E2E 18／MU 34）；實作座標（待落地）＝`tools/lib/sandbox_scope.py`、`tools/lib/realverify/leases.py`、`tools/lib/realverify/snapshot.py`、`tools/lib/realverify/fakeclaude.py`、`tools/lib/endurance_env.py` 與 sessionctl／planner／openitems／quota_escalation 站點。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段、程式未實作，待實作與待驗收項由 OIR 承接（OI-20261121-003），主控凍結本規格時以 `python tools/openitems.py open` 登記（實作 1＋E2E 18）後把 OI id 回填本格（E2E-SE-17 的 OI 隨 R218 QuotaWall Q6 結案；E2E-SE-16 依 F5 宿主一次性信任，ENV 不算結案）；R217 v2.1.23 未落款前依其已凍結附錄 A-5 先行適用，回填前視同未結。轉 ✅ 條件＝TCS §7 交卷判準 1～3 全部成立（19 項 OI 全部結案，含 QA 獨立審查 PASS）。再開症狀＝任一 `~/.claude/projects/*AutoSDD-RV-sbx-*` 逐字稿出現非案例本身的回合（附 sid＋行號），或真 `~/.autosdd/{handoff,handback,context_feed,traces/park}` 出現沙盒 sid 的新檔，或排程器出現 Action 含 `AutoSDD_RV_sbx_` 而主人已死的工作 |
| 2026-11-22 | 背景代理的主控掌控（掌舵者原文：「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」；對應 §1.2 原則 1、§4.4.3、§4.5.7、§4.5.11，承接 2026-11-18 列的冷叫醒閘） | 〔OI〕 | 依據＝設計 `docs/02_architecture/Control_Handover_Design.md`（CI-1／CI-2、控制態單一謂詞 `control.sealed_effective`、A4 修法、監督單例、名冊範圍與可見性）、TCS `docs/03_testing/contracts/TCS-Control-20261122.md`（REQ 48／AT 92／E2E 24／MU 49）；實作座標（待落地）＝`tools/lib/sessionctl/{control,controlfacts,watchlock,rosterscope,agentbrief,briefline}.py` 與 `seal.py`、`converge.py`、`watch.py`、`supervise.py`、`roster.py`、`tools/lib/transcript_activity.py`、`tools/lib/session_brief.py`、`tools/statusline_context_feed.py`。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段、程式未實作，待實作與待驗收項由 OIR 承接，主控凍結本規格時以 `python tools/openitems.py open` 登記（實作 W1～W5、W7、W8＋E2E 23＋DES §13 理論洞 TH-1～TH-7）後把 OI id 回填本格；回填前視同未結。轉 ✅ 條件＝TCS §7 交卷判準 1～6 全部成立（含 E2E-CTL-23 互動半目視〔OI-20261120-010〕同款尾巴結案）。再開症狀＝任一 `finalized_wake_block` 痕跡發生在封存戳之後主控做過非監督工作之後（M-C1 > 0，附 sid＋痕跡座標）；或任一 session 在飛代理 ∧ 主控沒在動 ∧ 無有效監督憑證 > 30 分（M-W1 修正版，附 sid）；或 `status` 預設輸出仍列出沙盒 slug 的代理 |
| 2026-11-22 | 自動換 session 演算法與新 session 接續（掌舵者原文：「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」；對應 §4.3 交棒路線、§4.5.4、§4.5.11、§11.3；含主控依暴露證據追加的 park 等待期間額度提前恢復——非掌舵者原文，可 T1 推翻） | 〔OI〕 | 依據＝設計 `docs/02_architecture/Control_Handover_Design.md`（換手決策表 `switchplan.decide`、`pending_switch` 排空後換、防抖、park 提前恢復 `park.recovered` 與哨兵探針、交接包第 12／13 欄與 SA 十項逐項標記）、TCS `docs/03_testing/contracts/TCS-Control-20261122.md`；實作座標（待落地）＝`tools/lib/sessionctl/{switchplan,parkprobe,parkearly,promptchain,ackhook}.py`（含 handoff `--ack` 後撤原 session 的 park 標記） 與 `handoff.py`、`handoff_build.py`、`park.py`、`park_cli.py`、`tools/session_resume_planner.py`（`_sentinel_tick` 分支）、`tools/lib/wastecensus/sections_ctl.py`。結案格同上列（〔OI〕，OI id 回填前視同未結）。**未新增任何換窗上下文門檻**：硬線、F4、R2、QW 額度階段全部沿用；軟線／便宜線／hook 代主控 spawn／被切代理自動重派一律不做（DES §12）。轉 ✅ 條件＝TCS §7 交卷判準 1～6 全部成立。再開症狀＝近 14 天 M-S2 手貼接續比率 > 5%（基線 9／37）；或任一 armed park 在額度已恢復後仍等到預定時刻才接手（附 sid＋`quota_burn` 座標）；或硬線觸發的待換在代理排空後主控仍未換手且閒置 ≥ 30 分（DES TH-1 升級條件，附 sid） |
| 2026-11-23 | 額度牆 RCA 增補（掌舵者原文：「以上的情況, 是否需要進行改善, 請進行分析改進!」；對應 §4.2.3【v2.1.24】額度牆預留閘、§4.5.11 ping 實測、§4.5.7 閂鎖／watch、`--pace` 呈現與 realverify 額度前置） | 〔OI〕 | 依據＝設計 QuotaWall DES 附錄 H（W11a 擋派接線併 Q4、W11b 標題補短窗最高帶、W11c 算式與樣本污染、W11d 閂鎖拆兩序列、W11e realverify 額度閘；順序約束：W11c②③不晚於 W11a、半成品不得留在運作路徑）、TCS-QuotaWall §8（REQ 70～81、AT 83～96、E2E 31～36、MU 52～65）；暴露證據＝逐字稿 `8feb3081…jsonl` seq 494／711／739／768／857／869／879／880／915、`quota_burn.jsonl` 10:00:02、12:16 `ping_costs=[6.0]`、12:20 半成品硬擋（tag `8feb3081-q4w6-halfwork-20261123`）。實作座標（待落地）＝`tools/lib/sessionctl/{qw_calc,qw_plan,kw_wake,kw_ledger,qw_schema,watch_wake,keepwarm,watch}.py`、`tools/lib/quota_messages.py`、`tools/session_resume_planner.py`、`tools/lib/realverify/{runner,driver}.py`、`.claude/hooks/sessionctl_guard.py`（W11a 併 Q4）。結案格同上列（〔OI〕，OI id 回填前視同未結）。**未新增任何換窗／額度門檻**；prepare／halt 門檻、`_binding_key`、配速床、攤提一律不動（DES H.5）。轉 ✅ 條件＝TCS §8 全部 AT／MU 成立、E2E-QW-31～36 入帳 PASS（依上線序的 ENV-NOT-YET 於上線序到位後補跑）、QA 獨立審查 PASS。再開症狀＝任一撞牆逐字稿顯示牆前 `--pace` 標題未露出短窗最高帶；或保溫帳出現 `clean=false` 樣本被採用；或同一 reset 窗內計畫序列升級而 watch 無事件（附 sid＋seq） |
| 2026-11-25 | 單一權威額度判決與換帳號作廢（掌舵者原文：「短窗其實已重置（現在 five_hour 8%、stage=free），先前的 park 不需要了。撤銷 park 與保溫，直接繼續：==> 這裡個判斷也是有誤, 請靠程序與程式解決誤判問題」「也記得更新AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md」；對應 §4.1.4、§4.1.6、§4.1.7、§4.2.3【v2.1.24】、§4.5.10 INV-H3、§15.5 紅線 14） | 〔OI〕 | 依據＝設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`、TCS `docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-QV-01～08、REQ-AP-AC-01～04；E2E-AP-QV-01～08、E2E-AP-AC-01～04）；實作座標（待落地）＝`tools/lib/sessionctl/` 內新檔 `qv_verdict.py`／`qv_io.py`／`qv_render.py`／`acctswitch.py`（住 sessionctl 套件而非另立 `quotaverdict` 套件，WHY 見設計〈模組落點〉）、`tools/lib/quota_messages.py`、`tools/lib/quota_gate.py`、`tools/lib/quota_halt_marker.py`、`tools/lib/quota_rush.py`、`tools/lib/sessionctl/{watch,watch_wake,park,park_reset,park_cli,keepwarm}.py`、`tools/session_resume_planner.py`、`tools/lib/session_brief.py`、`.claude/hooks/{context_budget_guard,check_claim_provenance}.py`。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段，待實作與驗收項由 OIR 承接，主控凍結本規格時以 `python tools/openitems.py open` 登記（實作 2＋E2E 12）後把 OI id 回填本格；回填前視同未結。轉 ✅ 條件＝TCS 對應 AT／MU 成立、E2E 全數入帳 PASS、QA 獨立審查 PASS。再開症狀＝任一輸出同時出現兩個額度動作（附 sid＋行號）；或 park 在當下判決非 PARK／HALT_WEEKLY 時被登記；或換帳號後一個 TTL 內 `--pace` 仍印舊帳號 halted；或主控額度陳述引用過期判決後行動（Stop 宣稱守衛痕跡） |
| 2026-11-25 | 無人值守的人工依賴點零化（掌舵者原文：「以後這種不用詢問, 我要達到是真正的自動駕駛開發, 若無法達到這個目標, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查」；可問人類別：「『真正需要您決定的類別』==> 目前定義: 1. 會造成系統(本機, 專案, Gihub等)整個毀壞, 無法復原的情形 2. 目前Claude都使用訂閱制(須確認), 若非訂閱制, 有使用費用超過50美元」；對應 §4.5.11、§4.5.12） | 〔OI〕 | 依據＝設計 `docs/02_architecture/Autopilot_Pipeline_Design.md`（本 PRD 只收舊視窗與詢問類別兩項；合入、推送、帳本棘輪屬開發管線，住該設計）、TCS 同上（REQ-AP-OW-01、REQ-AP-ASK-01～02；E2E-AP-OW-01、E2E-AP-ASK-01～02）；實作座標（待落地）＝`tools/lib/sessionctl/oldwin.py`、`tools/lib/sessionctl/oldwin_sched.py`、`.claude/hooks/sessionctl_guard.py`、`.claude/hooks/check_pending_handoff.py`、AskUserQuestion 類別閘（併入 `.claude/hooks/sessionctl_guard.py` 的 PreToolUse 分支、判準住 `tools/lib/sessionctl/askgate.py`，SD-0 定案）。結案格同上列。轉 ✅ 條件＝同上列。再開症狀＝任一本 PRD 機制的訊息含「請手動」或要求人執行可代決動作（附 sid＋行號）；或近 14 天放行的 AskUserQuestion 有不屬 `[IRREVERSIBLE]`／`[COST]`／`[K1]` 三類者（`ask_allowed` 痕跡逐筆核對，附 sid＋行號） |
| 2026-11-25（v2.1.29 勘誤；接上兩列） | 主控代決 ①：SelfImproving 巡邏與研究免掃改讀判決；QA-S 審查修訂（見修訂表 v2.1.29 列） | 〔OI〕 | 上上列（單一權威額度判決）OI 登記數改為「實作 2＋E2E 15」（E2E-AP-QV-01～11、E2E-AP-AC-01～04；E2E-AP-AC-04 為觀測型、不擋結案，換帳號結案主證為 E2E-AP-AC-03）；上列（人工依賴點零化）OI 登記數為「實作 1＋E2E 3」（E2E-AP-OW-01、E2E-AP-ASK-01～02）。上上列實作座標更正與追加：純函式改住新扁平檔 `tools/lib/quota_ruling.py`（取代原列 `qv_verdict.py`；WHY＝扁平消費端與 SelfImproving 不得 import sessionctl 套件，見設計〈模組落點〉v1.1）；`tools/lib/sessionctl/ruling_io.py`（取代原列 `qv_io.py`／`qv_render.py`）；追加 `tools/lib/sessionctl/{qw_guard,qw_verdict,qw_cli,qw_plan,kw_wake,kw_run,switchfacts,handoff_build,converge}.py`、`tools/lib/relay_machine.py`、`tools/lib/quota_escalation.py`、SelfImproving `tools/lib/selfimproving/{sched,patrol,fourq,writeverbs}.py`（REQ-AP-QV-09）。轉 ✅ 條件同上兩列；再開症狀追加：出現未登記的額度判讀站點（單一家鎖紅，附檔與函式）；或 `WAIT_RESET` 判決後到 reset 加容差仍無任何叫醒（附 sid＋行號） |
| 2026-11-25（v2.1.29 勘誤（續）；接上列） | QA 複審修訂（見修訂表 v2.1.29（續）列） | 〔OI〕 | OI 登記數不變（2026-11-25 第一列〔單一權威額度判決〕「實作 2＋E2E 15」、第二列〔人工依賴點零化〕「實作 1＋E2E 3」，以上列勘誤列為準）。第一列的實作座標於上列勘誤列之外再追加：`tools/lib/sessionctl/{parkearly,parkprobe,switchplan,controlfacts,keepwarm,qw_wall,park_reset,park_cli}.py`、`tools/lib/quota_messages.py`（`halted_pace_text`）、`tools/lib/wastecensus/sections_ctl.py`（量測重放跟隨新輸入形狀）；ADR `docs/04_planning/ADR/ADR-XPLAT-018-autopilot-merge-carrier.md` D5 的 `tools/lib/autopilot/carrier.py`（機器本地狀態白名單與基線）。SelfImproving 實作檔清單更正為 `tools/lib/selfimproving/{sched,patrol,fourq,writeverbs,evspec}.py`（上列寫成四檔，漏 `evspec.py`；與 SelfImproving_PRD 附錄 C.2 #27 一致）。再開症狀追加：哨兵在判決非 `CONTINUE` 時提前恢復 park（`park_early_recovered` 痕跡與同刻判決行並存且動作不是 CONTINUE）；換手計畫在判決 `WAIT_RESET` 時產出 park 建議；合入閘把主樹 HEAD 在 clone 內就紅的 leg 算成 `red`（附合入痕跡） |
| 2026-11-28 | 換帳號接手全自動化與子代理掌控訊息（掌舵者原文：「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」，自 2026-11-22 起每輪重貼；總目標「真正的自動駕駛開發」，2026-11-25；承接 2026-11-22 兩列〔背景代理的主控掌控／自動換 session 與新 session 接續〕，本列補其上線後新證據的缺口；對應 §4.5.6 R-4.5.6-4（b）（c）、§4.1.7、§4.5.11、§1.2 CI-1／CI-2） | 〔OI〕 | 依據＝設計 `docs/02_architecture/Control_Handover_Design.md` §24、TCS `docs/03_testing/contracts/TCS-Control-20261122.md` §8（REQ-CTL-49～59；AT-CTL-93～145；E2E-CTL-25～35；MU-CTL-50～76；r4a 修正版：QA 一審 FAIL 後依 P2-1～5／P3-1～7 補強，只增不改既有條文，REQ／AT／E2E 編號與數量不變、MU 增 72～75；r4b 修正版：QA 複審 FAIL〔P2-N1：`driver_after` 回窗口內最早一筆，他 session 判活改迴圈推進 `since`〕後 REQ-CTL-52 判準改迴圈、不改 `transcript_activity.py`，MU 增 76、總計 27）；實作座標（待落地）＝`tools/_stdio_utf8.py`、`tools/session_resume_planner.py`（每個排程入口分派僅增 1～2 行呼叫）、`tools/lib/sessionctl/{crashguard,othersession,ackevents,sentgc}.py`（四個新葉）、`tools/lib/sessionctl/{park_fire,parkearly,parkprobe,ackhook,agentbrief,cutvoice,handoff_build,park_announce,roster,briefline}.py`、`tools/lib/schedule_backend.py`（唯讀 `job_states`）、`tools/lib/transcript_activity.py`（只被呼叫、不新增第二家判準）、`tools/lib/wastecensus/supervision.py`、`tools/probe/sentinel_decide_replay.py`、`tools/lib/realverify/cases/control.py`＋`docs/06_quality/RealVerify_Protocol/cases.json`（RV-CTL25～35）。**無 `.claude/**` 改動**。缺陷號由主控合入時登記（G-1 為 P2）。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段，待實作與驗收項由 OIR 承接，主控凍結本規格時以 `python tools/openitems.py open` 登記（實作 11＋E2E 11；E2E-CTL-33 為量測型重放、E2E-CTL-35 為接線型，皆計入）後把 OI id 回填本格；回填前視同未結。轉 ✅ 條件＝TCS 對應 AT／MU 成立、E2E 全數入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS。再開症狀＝任一排程器行程以 pythonw 起、`LastTaskResult≠0` 且 `NextRunTime` 空白而痕跡無 `sentinel_crashed`（附工作名、sid）；或 armed park 期間提前探針 `reading=null` 而無具名原因；或 park 到點／提前到點 spawn 的一個巡邏間隔（現值 900 秒）內同專案另一 sid 有真實對話記錄（附兩個 sid＋行號）；或 `handoff --ack` 之後仍殘留無觸發時刻的哨兵工作物件；或 Stop 名冊訊息對已記入交接包主控層的 TaskStop 代理仍寫「由主控決定」 |
| 2026-11-29（落地回填；接上列 2026-11-28） | 上列（換帳號接手全自動化與子代理掌控訊息）的實作上線與同窗連動面收尾（無新需求；掌舵者原文同上列，自 2026-11-22 起每輪重貼；對應修訂表 v2.1.31 列） | 〔OI〕 | **本列只回填事實，不改上列任何字。**①**WP-SW 已實作**：REQ-CTL-49～59 對應實作座標＝上列所列 `tools/_stdio_utf8.py`、`tools/lib/sessionctl/{crashguard,othersession,ackevents,sentgc}.py` 等；驗收＝TCS `docs/03_testing/contracts/TCS-Control-20261122.md` §8，RealVerify RV-CTL25～35 對 HEAD 逐條真跑入帳（commit `bbdc1c8d`，`REALVERIFY_VERDICT=pass n=11`）；QA 實作審的 P2／P3 修正與缺陷登記見 commit `4e8aeff6`。②**缺陷帳**（`docs/06_quality/AutoSDD_Defect_Log.md`）：DEF-200-661（P2，排程入口哨兵無聲死亡；stdio SSOT＋crashguard）、662（P3，crashguard 測試覆寫真暫存目錄注意紙）、663（P3，watch 額度閂鎖 `acct=none`↔帳號翻轉重發）、664（P3，`# no-window-ok:` 在多行 Action 窗非末行無效）、670（P2，watch 閂鎖寫入端用節流快取舊 N，同鍵連發；`fresh_n_live`）皆 fixed；**DEF-200-681**（P2，S4U 登記的哨兵工作互動身分刪不掉、sentgc 存取被拒）fixed——新葉 `tools/lib/sched_acl.py`，planner 與 engine_resume_job 兩條登記路徑登記後補本人 FA，disarm 存取被拒附可行動訊息並落 `unregister-denied` 痕跡，sentgc 失敗落 `sentinel_gc_failed`；落點登記於 `docs/02_architecture/Root_Layout_and_Module_Placement.md`。③**連動但不在本 PRD 機制內**：DEF-200-677（root-infra-ci 的 tools/tests 逾時 cancelled，改依分片規則切三片並行，其餘守門留原 job）、DEF-200-678（`autopilot merge` 基線空轉，基線與候選改同範圍 stdin）、DEF-200-680（OIR 判讀接 realverify 帳列封印）；自動駕駛合入／推送管線 `tools/autopilot.py merge／push`（設計 `docs/02_architecture/Autopilot_Pipeline_Design.md` §20、ADR-XPLAT-018）同期上線，其與本 PRD 的交集只有 §4.5.12 與 2026-11-25 列既有兩項。**無 `.claude/**` 改動。**④**結案格仍〔OI〕**：2026-11-28 列要求的 OI 登記（實作 11＋E2E 11）截至本列撰寫時 `python tools/openitems.py list` 查無對應項，視同未登記未結；轉 ✅ 條件與再開症狀同 2026-11-28 列，不重複 |
| 2026-12-05 | 自動換 session 第三次立案（邊界成本換手＋機械執行＋交接完整性＋開場重驗）與背景代理在飛時的 AskUserQuestion 閘（掌舵者原文同修訂表 v2.1.32 列；對應 §4.3、§4.5.4、§4.5.11；承接 2026-11-18、2026-11-22〔兩列〕、2026-11-28 列，本列補「熱快取、未達硬線」的換手與其執行面，及「主控卡在前景工具、通知叫不醒」的缺口） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.20／§2.21、TCS `docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`（REQ-AS-01～15、REQ-SUP-01～06、E2E-AS-01～21、E2E-SUP-01～08）；缺陷＝DEF-200-690（AskUserQuestion 閘）、DEF-200-691（換手）。**結案格現況（2026-12-05 AS-5 文件收尾依證據更新）＝實作完成、待 QA 獨立審查與 RealVerify 真跑（未 PASS，仍〔OI〕）**：AS-0a／0b、AS-1～AS-4、WP-SUP-M／G 已於整合分支落地，RealVerify 案例 RV-AS03～18／RV-SUP02、03、07、08 已登記為 planned（未真跑）；park 到點壓縮後選路缺口另立 DEF-200-696 已修。實作座標＝`tools/lib/sessionctl/{premium,hold,switchexec,handoff_check,handoff_verify,handoff_pad,handoff_cols,park_diag,askgate}.py` 與 `costmodel.py`、`switchplan.py`、`switchfacts.py`、`controlfacts.py`、`converge.py`、`seal.py`、`forward.py`、`keepwarm.py`、`handoff.py`、`handoff_build.py`、`.claude/hooks/{sessionctl_guard,check_pending_handoff}.py`、`.claude/settings.json`、`tools/lib/wastecensus/{boundary_replay,popv2,fgblock,sections_keep,sections_ctl,supervision,ctl_load,keep_load,supervision_load}.py`；量測＝`python tools/probe/waste_census.py --switch-metrics --supervision-metrics --replay-switch-boundary --since-days 14`。轉 ✅ 條件＝TCS 交卷判準全部成立，且上線 14 天：M-SW3 機械觸發 ≥80%、M-S2 ≤5%、M-C2′ 中位 ≤1、M-SW4 雙駕駛 0、M-W5 前景阻塞 0。再開症狀＝近 14 天 M-S2 > 5%；或 C 到期後 30 分內未換手（扣 hold／在飛代理）者 > 20%；或任一雙駕駛；或自動換手後新 session 第一小時讀舊逐字稿中位 > 0；或任一次「有在飛代理時主控停在 AskUserQuestion ≥3 分」 |
| 2026-12-06 | 封存後必有人接手（掌舵者 2026-12-06 20:59 原話：「你為何已經停住, 請紀錄BUG, 徹底解決!…請確認以上功能都已經完備！」；對應修訂表 v2.1.34 列、§4.5.11 v2.1.34 註記；承接 2026-12-05 列所載執行面，本列補「已封存卻無人 spawn」的缺口） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.20.7、TCS `docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`（REQ-AS-16／17、E2E-AS-22～31）；缺陷＝DEF-200-703。**結案格現況（2026-12-06）＝實作完成於 `tools/lib/sessionctl/sealhandover.py`（含 `switchexec`、`converge`、`seal`、`midwork` 連動），單元與重放測試 `test_sessionctl_sealhandover.py` 綠；`.claude/hooks/{sessionctl_guard,check_pending_handoff}.py` 兩處由主控親套（守衛面）；待 QA 獨立審查與 RealVerify 真跑 RV-AS22～31（未入帳，仍〔OI〕）**。轉 ✅ 條件＝TCS 交卷判準全部成立，且上線 14 天：「已封存後 10 分內無任何叫醒源（無 spawn／park／背景任務）」的 session 為 0、M-SW3 機械觸發 ≥80%、M-SW4 雙駕駛 0。再開症狀＝任一次已有效封存的 session 閒置 ≥10 分而 `switch_exec point=stop_fallback` 無任何痕跡；或任一雙駕駛 |
| 2026-12-06 | 封存交棒完成閘 QA 修補（對應修訂表 v2.1.35 列；承接上列） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.20.7 D7、TCS REQ-AS-16；缺陷＝DEF-200-703 修補段。**結案格現況＝P2-1（閘與邊界模式脫鉤、notify／off 推回一次不無聲、文案依 `switch.opens_window` 分流）、P2-2（`keepwarm_skip` 以 `launch_gate` 為前提）、P3（記憶化、壞時戳）皆已修於 `sealhandover.py`／`switchexec.py`／`seal.py`／`switch.py`，單元測試綠；RV-AS22～31 真 worker 沙盒案例未入帳，仍〔OI〕**。再開症狀同上列。 |
| 2026-12-07 | 第七類停：自認完成、積壓在、額度足（掌舵者原話同修訂表 v2.1.36 列；承接 2026-11-19 工作推進軸入憲列、2026-11-18／2026-12-05 保溫與換 session 列） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.22、WorkProgress_Axis_Design r6、TCS-WorkProgress r6 REQ-WP-113～120／E2E-WP-74～81；缺陷＝DEF-200-706。實作座標＝`tools/lib/sessionctl/{idlework,converge,keepwarm,kw_run,watch,park_cli}.py`、`.claude/hooks/sessionctl_guard.py`、`tools/lib/openitems/`（`work` 類、`human_reason`、`backlog`、`snooze`、`claim`）。轉 ✅ 條件＝TCS 新 REQ 全部成立、RV-IW1～IW4 入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS、上線 14 天 M-IW1＝0。**再開症狀**＝任一 session 判決 CONTINUE 且可做積壓 ≥ 1 而閒置 ≥ 30 分無推回痕跡（附 sid＋行號）；或任一 `human` 項 `human_reason` 缺漏卻是開發工作；或 `deferrals_exhausted` 升級後互動靜默 ≥ 1 小時仍無新 `drive`（R-4.5.13-6 未實作的症狀）。 |
| 2026-12-17 | CI 紅轉綠閉環整合（對應修訂表 v2.1.44 列；掌舵者原話同該列；OI-20261217-016） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-14～17、APD §21.12、TCS-Autopilot-20261125 §9.9。實作座標＝`tools/lib/ciwait/heal.py`、`tools/autopilot.py`、`tools/lib/autopilot/pushgate.py`、`.github/workflows/macos-compat-ci.yml`。轉 ✅ 條件＝TCS AC-CI-15a～f／17a／17b／18a～c 全綠、E2E-CI-15 與 E2E-CI-17 入帳 PASS、一次真 GitHub 紅 run 經 heal-red 重跑後狀態轉綠（或標修復提交）。**再開症狀**＝main 上出現已有後代綠卻無 `ci_heal_rerun` 痕跡的紅 run；或任一純彙總 job 又綁稀缺 runner 而紅。 |
| 2026-12-07 | R-4.5.13-6 escalated 重驅動轉已實作（對應修訂表 v2.1.37 列；承接上列） | 〔OI〕 | 依據＝WorkProgress_Axis_Design §6.6、TCS-WorkProgress r6.1 REQ-WP-121／E2E-WP-82；載體＝OIR 項 OI-20261207-001。實作座標＝`tools/lib/openitems/{requeue,fold,drive}.py`、`OpenItems_Protocol/params.json` 的 `max_requeues`。轉 ✅ 條件＝RV-IW6 入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS。**再開症狀**＝`deferrals_exhausted` 升級項在 `kick` 之後仍停在 `escalated`（`requeues` < `max_requeues`），或 `attempts_exhausted` 升級項被 `requeue`。 |
| 2026-12-09 | 推送後 CI 紅閉環（掌舵者原話同修訂表 v2.1.38 列；承接 2026-11-25 人工依賴點零化列與 2026-12-07 第七類停列） | 〔OI〕 | 依據＝TCS-Autopilot-20261125 增列 REQ-AP-CI-02～09、ADR-XPLAT-018 與 APD 增節（規格階段，主控凍結時以 `python tools/openitems.py open` 登記實作與 E2E 後回填 OI id；回填前視同未結）。實作座標（待落地、預期）＝`tools/lib/ciwait/{core,failures}.py`、`tools/ci_wait.py`、`tools/lib/autopilot/{pushgate,merge}.py`、`tools/lib/openitems/verbs.py`、`tools/git-hooks/pre-push`、`tools/probe/` 普查。轉 ✅ 條件＝REQ-AP-CI-02～09 全部成立、各 E2E（含無人窗口）入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS、上線 14 天「已結案但其 SHA 之後 CI 仍紅的 ci_fail 項」為 0。**再開症狀**＝任一 `ci_fail` 後無對應 OI（附 SHA＋任務書座標）；或任一 ci_fail 來源 OI 以非機械證據結案；或雲端容量類取消被當程式錯派修復棒（附 run id）；或無人窗口推送後 session 結束、CI 結果無人接手逾一個巡邏間隔。 |
| 2026-12-10 | OIR 延後判準依項目性質分級（OI-20261209-011；對應修訂表 v2.1.39 列；承接 2026-11-19 工作推進軸入憲列與 2026-12-07 兩列） | 〔OI〕 | 依據＝WorkProgress_Axis_Design §5.1 r7、TCS-WorkProgress REQ-WP-122～124／AT-WP-122～124／E2E-WP-83；缺陷＝無（OIR 帳 170 次延後為暴露證據）。實作座標＝`tools/lib/openitems/{drive,driver_run,throttle}.py`、案例模組 `tools/lib/realverify/cases/wp_{sk1,sk2,kw9,ob4,ob5}.py` 的兩常數、`wp_e2e_drive.py::mark_human_present`（RV-WP24／IW6 夾具補真人提示）、測試 `tools/tests/test_openitems_deferral_policy.py`。轉 ✅ 條件＝TCS 新 AT／E2E 成立、QA 獨立審查 PASS、上線 14 天零 token 長案／觀測項因 interactive／quota 延後次數為 0。**再開症狀**＝任一宣告 `NEEDS_QUIET_WINDOW=False` 的案例因互動視窗活動而斷言失敗（附案例 id＋證據）；或任一零 token 項目仍被 quota 延後；或 OIR 帳出現 `deferrals_exhausted` 升級而最後一次延後時同專案無真人提示。 |
| 2026-12-10 | 系統檔與專案外檔案保護守衛（對應修訂表 v2.1.40 列；掌舵者原話同該列；紅線 15） | 〔OI〕 | 依據＝TCS-SystemFileGuard-20261210 REQ-SFG-01～10、AT-SFG、E2E-SFG-1～3；載體＝OIR 項 OI-20261210-011。實作座標＝`tools/lib/system_file_guard/{__init__,command_scan,path_rules,vocabulary}.py`、`.claude/hooks/block_destructive_git.py`（一行呼叫）、測試 `tools/tests/test_system_file_guard.py`、E2E 案例 `tools/lib/realverify/cases/system_file_guard_e2e.py`（RV-SFG1～3）。轉 ✅ 條件＝RV-SFG1～3 入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS、假紅普查 0、上線 14 天無「系統檔或專案外檔案被模型刪改而守衛未擋」之回報。**再開症狀**＝任一系統根或專案外檔案被模型發出的指令刪改（附 sid＋逐字稿行）；或守衛擋下本專案合法清理（`D:\tmp`、暫存、`AutoSDD_*` 排程）；或無人窗口帶出口標記仍放行。 |
| 2026-12-10 | 推送前偵測（對應修訂表 v2.1.41 列；掌舵者原話同該列；承接 2026-12-09 推送後 CI 紅閉環列） | 〔OI〕 | 依據＝APD §22、TCS-Autopilot §10（REQ-AP-CI-10～14、E2E-PD-1～7）；載體＝OI-20261210-019。實作座標（待落地）＝`tools/lib/autopilot/{cimap,linuxleg}.py`（必要時 `ctlegs.py`）、`tools/autopilot.py`、`tools/git-hooks/pre-push`、`tools/lib/ciwait/census.py`、`tools/tests/test_autopilot_cimap.py`。轉 ✅ 條件＝REQ-AP-CI-10～14 成立、E2E-PD 全數入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS、上線 14 天 M-PD2 中「本機本可覆蓋」者為 0。**再開症狀**＝任一 CI 紅屬 push 觸發 job 而對應表無該 job；或 `MERGE_VERDICT=ok` 而同範圍 Linux 單位被觸發且 `linux=skip`、末行無 `uncovered=`。 |
| 2026-12-15 | 子代理開場精簡（對應修訂表 v2.1.42 列；掌舵者原話同該列；承接 §4.5.7 主控閒置盲區與 ADR-XPLAT-004 §2.18 D1 單支 20 萬線〔【v2.1.43 加註】該 20 萬線已由 v2.1.43／ADR-XPLAT-004 §2.24 取代，見 §4.5.15〕） | 〔OI〕 | 依據＝`.claude/agents/autosdd-specialist.md`（`omitClaudeMd: true`）＋根 `CLAUDE.md`〈派工模型〉「派工一律 `subagent_type: autosdd-specialist`」；ADR-XPLAT-004 §2.23；E2E＝RV-SA1（`tools/lib/realverify/cases/subagent_lean_startup.py`）當回合真跑 PASS（專職首呼叫 24196 vs 內建 78677），待主控收尾登記入帳後，結案格由〔OI〕升 ✅ 並於母體補一列；靜態鎖＝`tools/tests/test_doc_loc_baseline_freshness_r60.py::TestAutosddSpecialistAgentLock`。**再開症狀**＝專職代理首呼叫總上下文 ≥ 6 萬，或 `omitClaudeMd` 失效致 RV-SA1 轉紅。 |
| 2026-12-17 | 上下文線全面改成本判準（對應修訂表 v2.1.43 列；掌舵者原話同該列；承接 2026-11-18 列與 2026-12-15 列；OI-20261217-017） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.24（D1～D10）、PRD §4.5.15 R-4.5.15-1～7；TCS 新契約（REQ-CT-01～10、E2E-CT-01～08，SD 增列後回填座標，建議 `docs/03_testing/contracts/TCS-CtxThreshold-20261217.md`）。實作座標（待落地）＝`tools/lib/sessionctl/{costmodel,premium,keepwarm,longwait,watch,roster}.py`、`tools/lib/wastecensus/{reader,agent_rent}.py`、`.claude/agents/autosdd-specialist.md`（守衛面，主控親套）。結案格依 R217 v2.1.23 附錄 A-5／A-11 不用 ⏸：規格階段，待實作與驗收項由 OIR 承接（載體 OI-20261217-017）。轉 ✅ 條件＝TCS 對應 AT 成立、E2E-CT-01～08 入帳 `RealVerify_Result_Ledger.md` PASS、QA 獨立審查 PASS、上線 14 天 M-CT1 硬線停 ≤ 1 支且子代理越 20 萬完成率 ≥ 95%（ADR §2.24.5）。**再開症狀**＝M-CT5 顯示訂閱額度以 ≥ 0.1 權重計讀取；或任一子代理在品質硬線前被 harness autocompact；或越線代理 QA 退件率顯著高於未越線者；或任一固定上下文大小線（非三種理由）在 `tools/lib/**`、`.claude/agents/**`、任務書範本重新出現（附檔與行）。 |
| 2026-12-17 | R-4.5.15-4 跨 session 代理改散文規則（對應修訂表 v2.1.45 列；承接 2026-12-17 上下文線列；OI-20261217-017） | 〔OI〕 | 依據＝TCS-CtxThreshold-20261217 §9 D 主控裁決；程式面不擋跨 session 代理，約束住在交接包硬規則一。轉 ✅ 條件＝隨上列（上下文線全面改成本判準）結案。**再開症狀**＝跨 session 續舊代理造成工作樹狀態過期之品質事故。 |
| 2026-12-17 | CI 紅轉綠全路徑斷點補齊（對應修訂表 v2.1.46 列；掌舵者原話同該列；承接 2026-12-17 CI 紅轉綠閉環整合列；OI-20261217-029） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-18～22、APD §21.13、TCS-Autopilot-20261125 §9.10。實作座標＝`tools/lib/ciwait/{backoff,mainred,heal,once,capacity}.py`、`tools/ci_wait.py`（`--main-red`）、`tools/lib/sessionctl/watch.py`（`ci_red`）、`tools/lib/suite_shard.py`、`tools/shard_census.py`、`tools/run_root_unittests.py`。轉 ✅ 條件＝TCS AC-CI-19a～22c 全綠、E2E-CI-19～21 入帳 PASS、上線後一次真容量紅經退避重跑轉綠（或升級人工清單）且 main 紅 ≥30 分有 `WATCH_VERDICT=ci_red` 紀錄；R-4.5.14-22 待 OI-20261217-026 落地。**再開症狀**＝main 上容量紅超過 24 小時無 `ci_backoff_rerun`／`ci_backoff_escalated` 痕跡；或 main 紅 ≥30 分而主控在 watch 掛著時無 `ci_red` 叫醒；或任一分片彙總的剖面鍵與分片平台不符。 |
| 2026-12-18 | CI 紅燈防範完整架構（對應修訂表 v2.1.47 列；掌舵者原話同該列；承接 2026-12-17 CI 紅轉綠全路徑斷點補齊列；OI-20261218-005／OI-20261217-031／OI-20261218-001） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-23～27、APD §21.14、TCS-Autopilot-20261125 §9.11。實作座標＝`tools/lib/ciwait/{redaudit,reroute,flaky,oirview,heal,backoff,once,mainred,failures,capacity,ghio}.py`、`tools/lib/failure_patterns.py`、`tools/ci_wait.py`（`--red-audit`、`--oi-root`）、`tools/lib/autopilot/cipreflight.py`＋`merge.py` 步驟 5.7、`.github/workflows/macos-compat-ci.yml`（`macos_runner` 輸入）與六條 workflow 的 `ci-preflight/**`、`tools/probe/ciwait_red_census.py`。轉 ✅ 條件＝TCS AC-CI-23a～27a 全綠、E2E-CI-23～26 入帳 PASS、Stop 閘接線 diff 經主控親套、上線後第一次真容量連續取消經改道（或退避）轉綠、第一次 CI 結構變更經預跑閘。**再開症狀**＝main 上任一紅 ≥30 分而 `ci_wait --red-audit` 判 ok 卻無對應負責狀態；或 CI 結構變更未經 `ci-preflight/**` 就進 main；或 macOS 頂端 SHA 連續 2 個 attempt 容量取消而無 `ci_reroute_dispatch` 痕跡；或重跑轉綠的 run 無 `ci_flaky` 痕跡；或普查 `cloud-capacity=0` 而窗內有容量取消。 |
| 2026-12-22 | CI 紅燈守護上雲（對應修訂表 v2.1.48 列；掌舵者原話同該列；承接 2026-12-18 CI 紅燈防範完整架構列；OI-20261223-001） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-29～32、APD §21.15、TCS-Autopilot-20261125 §9.12。實作座標＝`.github/workflows/ci-red-guard.yml`、`tools/lib/ciwait/{cloudguard,facts,brief}.py`。轉 ✅ 條件＝真 GitHub 上走完「紅→Issue→綠→關閉」一輪。**再開症狀**＝main 上任一支紅超過 2 小時既無重跑痕跡也不在追蹤 Issue；或守護把沒修的真缺陷關掉。 |
| 2026-12-22 | 週額度保留段與乾涸期零 token 佇列（對應修訂表 v2.1.49 列；掌舵者原話同該列；對應 §4.2.3 週軸、§4.5.13；OI-20261209-011） | 〔OI〕 | 依據＝`tools/lib/quota_reserve.py`＋`quota_ruling.ruling()` 的 `rsv=` 欄（判決單一家）、TCS-QuotaWall-20261120 §11。真資料重放 2026-12-15～18：新規則下約 92% 即停自主工作、留約 8pp。轉 ✅ 條件＝RV-QW90／91 主工作樹 PASS。**再開症狀**＝週重置前 ≥1 天週用量已 ≥99% 且該窗有自主工作派工，或保留段內真人提示被擋。 |
| 2026-12-22 | 交棒連續性與撞線判讀（對應修訂表 v2.1.50 列；掌舵者原話同該列；OI-20261218-018） | 〔OI〕 | 依據＝ADR-XPLAT-004 §2.25、TCS-Control-20261122 §9。實作座標＝`tools/lib/sessionctl/{sentinel_relay,oldwin_idle}.py`、`tools/lib/quota_limits.py`。轉 ✅ 條件＝RV-HC1～5 主工作樹 PASS，且下一次真交棒有 `sentinel_relayed` 痕跡、舊窗自動關閉。**再開症狀**＝額度重置後 30 分內沒有任何續跑而有未完成工作；或撞線記錄字面認不得且無 `limit_wording_unknown` 痕跡；或已接手的舊窗 4 小時後仍開著且沒出聲。 |
| 2026-12-23 | CI 非綠看板（對應修訂表 v2.1.51 列；掌舵者原話同該列；承接 CI 紅燈守護上雲列） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-33～40、APD §21.12、TCS-Autopilot-20261125 §9.13。實作座標（待落地）＝`tools/lib/ciwait/{model,population,decide,evidence,actuate,board,local,tick}.py`、`.github/workflows/ci-red-{guard,relay}.yml`；OI id 由主控登記後回填。轉 ✅ 條件＝E2E-CI-30～35 全過且真 GitHub 對帳相等。**再開症狀**＝掌舵者在 GitHub 看到一支非綠，看板沒有列出或沒有狀態。 |
| 2026-12-24 | 同帳號提前重置後停工標記仍擋著（掌舵者原話：「已經Reset, 繼續完成任務!」；對應修訂表 v2.1.52 列；OI-20261224-014） | 〔OI〕 | 依據＝PRD §4.1.7 R-4.1.7-7、TCS-QuotaWall-20261120 §13。實作座標＝`tools/lib/quota_ruling.py`（`marker_disposition`）、`tools/lib/sessionctl/acctswitch.py`。轉 ✅ 條件＝TCS AC-AC-05a～05f 全綠且下一次真重置有 `quota_early_reset` 痕跡。**再開症狀**＝重置後讀數已低於門檻、判決仍 `HALT_WEEKLY`。 |
| 2026-12-24 | 非綠守衛（對應修訂表 v2.1.53 列；掌舵者原話同該列；OI-20261209-006、OI-20261224-013） | 〔OI〕 | 依據＝PRD §4.5.14 R-4.5.14-41～43、APD §21.12 四／十一、TCS-Autopilot-20261125 §9.13 (k)。實作座標＝`tools/lib/ciwait/{gate,proof,rooted,stopgate,repairfix,classify}.py`、`tools/lib/autopilot/{redgate,merge,pushgate,cipreflight}.py`、`tools/git-hooks/pre-push`。轉 ✅ 條件＝看板上線後 `--red-gate push` 在真 GitHub rc 0，且一筆真紅走完「擋→修紅提交預跑綠→放行→轉綠」。**再開症狀**＝GitHub 上有一筆說不出理由的非綠，而合入、推送或收工照樣放行。 |
| 2026-12-25 | 非綠守衛的證明判準收緊與舊看板接手（對應修訂表 v2.1.54 列；掌舵者原話同該列；OI-20261209-006） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.54 增註、APD §21.12 十一、TCS-Autopilot-20261125 §9.13 (k) 增補。實作座標＝`tools/lib/ciwait/{proof,exits,verdicts,takeover,gate,rooted}.py`、`tools/lib/failure_patterns.py`、各 workflow 的 pytest 旗標與 `test_ci_gate_xdist_allowlist.py`。轉 ✅ 條件＝守衛上 main 後第一輪 CI 跑綠，舊看板的紅由逐支列名自動結案。**再開症狀**＝原失敗測試沒跑或仍失敗而看板標「已修好」；或紅的 run log 沒有失敗測試名（而該跑測工具是 pytest／根層 runner／Gradle）。 |
| 2026-12-25 | 非綠守衛：證據只認同平台、換機器轉綠要點名（對應修訂表 v2.1.55 列；掌舵者原話同該列；OI-20261209-006、OI-20261218-001） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.55 增註、APD §21.12 十一、TCS-Autopilot-20261125 §9.13 (k) 增補。實作座標＝`tools/lib/ciwait/{platforms,testnames,proof,rooted,evidence,gate,actuate}.py`、`tools/lib/failure_patterns.py`、各 workflow 的 pytest 旗標。轉 ✅ 條件＝獨立 QA 複驗 PASS，且上 main 後第一輪 CI 跑綠。**再開症狀**＝只在某個平台壞的測試標略過後守衛放行；或守衛末行 `moved=` 大於 0 而沒有人追查。 |
| 2026-12-25 | 非綠守衛：擋下時的路都要走得通、從沒開始跑的紅、看板壓縮存放、快檢少漏抓（對應修訂表 v2.1.56 列；掌舵者原話同該列；OI-20261209-006、OI-20261225-009、OI-20261225-026） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.56 增註、APD §21.12、TCS-Autopilot-20261125 §9.13 (k) 增補。實作座標＝`tools/lib/ciwait/{candidate,exits,runjobs,neverstarted,proof,testnames,rooted,board}.py`、`tools/lib/autopilot/{precheck,mentions}.py`。轉 ✅ 條件＝獨立 QA 複驗 PASS，上 main 後第一輪 CI 跑綠，而且雲端守護把看板升級成壓縮檔後，本機下得了判定。**再開症狀**＝守衛擋下推送、照它印的路做仍被擋；或本機下判定再度上傳逾時。 |
| 2026-12-26 | 非綠守衛：試跑紅由候選作證、看板墓碑、本機快檢追平 GitHub（對應修訂表 v2.1.57 列；掌舵者原話同該列；OI-20261209-006、OI-20261225-009） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.57 增註、APD §3.2 第 4.7 步與 §21.12、TCS-Autopilot-20261125 §9.13 (k) 增補。實作座標＝`tools/lib/ciwait/{trialred,candidate,gate,rooted,proof,board,exits}.py`、`tools/lib/autopilot/{precheck,probes,platform_skips,linuxleg,redgate}.py`、`tools/lib/autopilot/ci_console/`。轉 ✅ 條件＝獨立 QA 複驗 PASS，且第二批上 main 後第一輪 CI 跑綠。**再開症狀**＝候選七支試跑全綠卻被更早試跑版本的紅擋下；或 GitHub 試跑出現本機快檢該抓而沒抓到的紅（合入紀錄的 `precheck_miss=` 非空）。 |
| 2026-12-26 | Linux 容器紅就擋、快檢估算補五種寫法、長時間驗證自備租約與額度讀數（對應修訂表 v2.1.58 列；掌舵者原話同該列；OI-20261209-006、OI-20261225-009、OI-20261120-004、OI-20261120-005） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.58 增註、APD §21.6 與 §21.12、TCS-WorkProgress REQ-WP-87／88。實作座標＝`tools/lib/autopilot/{linuxleg,linuxretry,platform_skips}.py`、`tools/lib/ciwait/{gate,trialred,exits}.py`、`tools/lib/realverify/cases/{wp_soak,wp_sk1,wp_sk2,wp_lib,sched_acl_owner}.py`、`tools/lib/{sched_acl,wastecensus/resume,sessionctl/handoff_backlog}.py`。轉 ✅ 條件＝獨立 QA 複驗 PASS、上 main 後第一輪 CI 跑綠，且 RV-SK1、RV-SK2 各有一次完整長度的 PASS。**再開症狀**＝GitHub 的 Linux 平台紅、而合入紀錄寫 `linux=ok`；或 RV-SK1／RV-SK2 因租約、替身、限流而紅。 |
| 2026-12-26 | 守護搶寫不判紅、沒有程式可修的舊紅自動結案、根治判定認得搬家（對應修訂表 v2.1.59 列；掌舵者原話同該列；OI-20261226-003、OI-20261226-005、OI-20261226-006） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.59 增註、APD §21.12、TCS-Autopilot §9.13。實作座標＝`tools/lib/ciwait/{tick,verdicts,decide,neverstarted,proof,rooted}.py`、`tools/tests/test_block_destructive_git_r83.py`。轉 ✅ 條件＝獨立 QA 複驗 PASS、上 main 後第一輪 CI 跑綠，且看板 `needs_verdict=0`。**再開症狀**＝`ci-red-guard` 的紅 log 出現「看板沒寫進去」；或 `CI_BOARD` 的 `needs_verdict` 在歷史判定做完後又長出被取代、取消類的群。 |
| 2026-12-26 | 卡死的排隊不擋守護重跑（對應修訂表 v2.1.60 列；掌舵者原話同該列；OI-20261226-007） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.60 增註、APD §21.12、TCS-Autopilot AC-CI-44d。實作座標＝`tools/lib/ciwait/{model,decide,actuate,tick,gate,exits}.py`。轉 ✅ 條件＝獨立 QA PASS、上 main 後看板沒有到點超過 24 小時仍 `yield` 的項。**再開症狀**＝看板同一 workflow 的等重跑項全是 `yield`、而 GitHub 上那支 workflow 只有一支停在 queued。 |
| 2026-12-26 | 派工閘只算活滿兩分鐘的背景行程、Linux 容器暫存路徑比照 macOS（對應修訂表 v2.1.61 列；掌舵者原話同該列；OI-20261226-014、OI-20261226-015） | 〔OI〕 | 依據＝PRD §4.2.3、§4.5.14 的 v2.1.61 增註、TCS-QuotaWall REQ-QW-72、TCS-Autopilot AC-CI-06d。實作座標＝`tools/lib/sessionctl/{quotawall_plan,quotawall_calc}.py`、`tools/lib/autopilot/linuxleg.py`。轉 ✅ 條件＝獨立 QA PASS、上 main，且 RV-AP-CI06 真跑 PASS。**再開症狀**＝同一則訊息的兩支派工一支擋一支放、而兩次之間沒有新的子代理；或 macOS CI 出現路徑長度紅、而合入紀錄寫 `linux=ok`。 |
| 2026-12-26 | 主控視窗意外消失的接回（掌舵者原文：「剛剛無預警中斷Seseeion, 請查明原因並解決!」「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」；對應修訂表 v2.1.62 列；OI-20261226-019） | 〔OI〕 | 依據＝PRD §4.5.16 R-4.5.16-1～5、ADR-XPLAT-004 §2.26、TCS-SessionCtl §4。實作座標＝`tools/lib/sessionctl/{lost_window,lost_window_facts}.py`、`.claude/hooks/session_end_marker.py`、真機案例 `tools/lib/realverify/cases/lost_window.py`。轉 ✅ 條件＝RV-LOST1～3 真跑通過（按 X 關窗會呼叫 `SessionEnd` 已於 2026-12-26 真機確認） |
| 2026-12-29 | 沒有主 Agent 在不得自己跑、週額度用完後由人重開並無縫接上（掌舵者原文：「Claude已經關閉, 但是沒有主Agent下, 自己重新啟動, 嚴重錯誤浪費Token」「沒有主Agent在, 請不要讓Subagent續跑, 這是嚴重的BUG」「等週用量Reset後, 我才會開新視窗重跑, 請依照我的情況進行改進設計實作!」；對應修訂表 v2.1.63 列；OI-20261229-003） | 〔OI〕 | 依據＝PRD §4.5.17 R-4.5.17-1～9、ADR-XPLAT-004 §2.27、TCS-NoMainAgent-20261229。轉 ✅ 條件＝驗收 N1～N8 全數有真跑結果入帳、獨立 QA 審查 PASS、雲端 CI 綠 |
| 2026-12-30 | 守護改成安靜的設計（掌舵者原文：「整個CI Workflow紀錄都是ci-red-relay和ci-red-guard, 請檢討這樣的設計與間格是否合理? 請改善成最佳方案!」「這個沒有意義更干擾判讀, 請刪除」；對應修訂表 v2.1.64 列；OI-20261230-001） | 〔OI〕 | 依據＝PRD §4.5.14 v2.1.64 增註、APD §21.12 十二、TCS-Autopilot AC-CI-49c～g |
| 2026-12-30 | A7 裁決：沒有主 Agent 在，不准自己 commit、不准 push（掌舵者親打原文：「A7 不准」；對應修訂表 v2.1.65 列；OI-20261120-014） | ➖ | 依據＝修訂表 v2.1.65、§4.5.17；現行擋點＝`.claude/settings.unattended.json` 的 deny。再開條件＝掌舵者自己推翻 |
| 2026-12-30 | 外部模型代理（掌舵者原文：「可以幫我整合進來Minimax」「請設計Minimax的品質控管機制」「可以切換與使用其他模型」「Token用量也需要被調配」「還是使用M3.x就好」「因為週用量無限, 若可以調配得當, 應該有很大幫助」；對應修訂表 v2.1.66 列；OI-20261230-013） | OI-20261230-013 | 依據＝PRD §4.8 R-4.8-1～30、§4.5.17 增註、ADR-XPLAT-020、TCS-ExternalAgent-20261230。轉 ✅ 條件＝RV-EA01～21 真跑入帳、兩模型族實證、獨立 QA PASS、上 main 且雲端 CI 綠。**再開症狀**＝工作者在主控不在時仍在跑；`auto` 用到 M4；外部成果未經應有複審上了 main；一次派工把整窗燒光而零產出 |

守衛面相關者另受 `docs/06_quality/FiveQuestion_Audit_Protocol/README.md`〈窗口規則與收斂判定〉S1～S6 約束（只引用、不複寫）；動到守衛面前先附暴露證據（根 CLAUDE.md〈守衛面准入〉）。

### 16.7 依設計退役列索引（v2.1.21 自結案表拿掉）

掌舵者 2026-10-13 原文「33 項依設計不做 ==> 若合理，請依照修憲的程序拿掉」（§16.5 (i)；主控依授權代決，可隨時以 (i) 推翻）。依此，原 §16.2 結案格為 ➖（依設計退役）的 49 列（v2.1.17 當日 33 列＋v2.1.20 自 ⏸ 轉入 16 列，各列落款可查）（其中 §4.4.3 與 §4.5.2 兩列經 Architect 鏡覆核判「不合理」、同窗實作後依 §16.5「➖ 列被推翻」移回 §16.2 轉 ✅，§16.7 現為 47 列）自 v2.1.21 起**整列搬到本表**（欄位照舊：PRD 座標｜R211 矩陣判定｜結案格｜依據），§16.2 不再保留它們。這些列對應的**條文本文仍留在 PRD 作史料**——R110「未生效修憲不疊層」判例，加上缺陷帳本、ADR、證據檔大量引用其章節號，物理刪除會讓既有引用變成死連結——但自 v2.1.21 起**不構成 v2.1 需求、不入任何結案計數**（§16.1 結案命題、§16.2 現況計數、§16.5 (iii) 的 ⏸ 症狀索引皆不含本表；§16.3 是 v2.1.17 當日快照、原樣不動）；**再開只走 §16.5 (i)**，由掌舵者重新立案並附原文，自帶結案格落 §16.6。

讀法：①列內既有的「再開症狀」字樣是退役前的史料，不再是 §16.5 (iii) 的觸發源；②既有條文、帳本、ADR 與證據檔對 §16.2 ➖ 列的引用（例：§4.4.3 的「見 §16.2 §4.4.3 列」、§16.3 讀法的「見 §16.2 該三列」）自本版起改讀本表同名列，座標欄不變；③各列原樣照錄；除列內標示【v2.1.21 訂正／註】者外，搬移前後逐字相同（標示者以其訂正為準），列內對其他列結案格的括註（例：§15.4 P1／P2／P5 列內的 (📎)）與「本版」「本輪」等時間指稱，是各列撰寫當日（v2.1.17 或 v2.1.20）的史料，現況一律以 §16.2 為準。

| PRD 座標 | R211 矩陣判定 | 結案格 | 依據／再開症狀 |
| :---- | :----: | :----: | :---- |
| §3.1 架構圖：單一 Daemon＋7 模組 | ➖ | ➖ | 依據＝PRD〈v2.1 的變更〉段與 §15.3 把建議架構從「大型自建 Daemon」縮減為「薄治理層 + 採用原生能力」；實際載具＝hook（`.claude/hooks/context_budget_guard.py`）＋哨兵（`tools/session_resume_planner.py`），`tools/lib/quota_boot_check.py` 檔頭明載本 repo 沒有常駐 daemon；架構性替代，非缺漏。 |
| §4.1.1 T1（OTel 本機遙測） | ❌ | ➖ | [SA 判讀] 現況＝`CLAUDE_CODE_ENABLE_TELEMETRY`／`OTEL_` 在 `tools/`、`.claude/`、`AutoClaude/autoclaude/` 零命中，T5 已升格認可主源（v2.1.4），T1 與其量測軸不同、並行而不互替；再開症狀＝`autosdd_quota_degraded.jsonl` 出現 `state` 為 unmeasured 的列（住系統暫存，事發當場附檔）或 `quota_burn.jsonl` 相鄰列出現超過 5 小時的空洞，且同一窗內有人明示需要逐 token／逐請求的成本明細才能決策，而 T5／T3 皆給不出（附該列座標與該次需求原文或 sid）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝T5 認可主源已 ✅（§4.1.1-T5）；OTel 推送管道在本 repo 零消費端（無 collector／Grafana／告警規則），建了即無人讀的成長面；逐請求成本明細由 `tools/lib/resume_cost.py`（喚醒窗落帳）與逐字稿 usage（`tools/session_resume_planner.py --check`）承接。 |
| §4.1.1 T2（逐字稿本機加總） | ⚠️(S) | ➖ | 現況＝只有撞線地板（`tools/lib/quota_gate.py` 的 `quota_floor_reading`←`tools/lib/quota_limits.py` 的 `unhandled_limit_event`），無 token 加總；T5 為主源、加總只是後備；再開症狀＝T5 連續 unmeasured 滿一個 5h 窗，而該窗內需要比撞線地板更細的本機用量估計（附 `autosdd_quota_degraded.jsonl` 的 unmeasured 列，或 `quota_burn.jsonl` 空洞前後兩列座標）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝context 面的逐字稿加總已由 `tools/session_resume_planner.py --check` 落地（分子＝逐字稿 API usage）；額度面以 T5 帳號級讀數為主源＋撞線地板（`tools/lib/quota_limits.py::unhandled_limit_event`）——本機加總結構上不會比帳號級讀數更準，列為後備只是第二個家。 |
| §4.1.1 T4（/usage 程式化解析） | ❌ | ➖ | [SA 判讀] 依據＝PRD 自排最後（附錄 B-06 自註「可用但格式非契約；優先用 B-05」），T5 認可主源（v2.1.4）已覆蓋其用途；v2.1.17 決策式收斂為不做。 |
| §4.1.1 引擎獨立執行（無 Claude Code session）時的額度遙測 | ⚠️(L) | ➖ | 現況＝`FileQuotaMeterAdapter`（`AutoClaude/autoclaude/infra/adapters/file_quota_meter.py`）只讀快取、過期回 None（引擎側不擋），缺第三方寫入者（`AutoClaude/autoclaude/core/ports/quota_meter.py` 檔頭自陳；〈三〉#4）；再開症狀＝引擎無 Claude Code session 獨立跑時的一次真實撞線（附 run log 與 checkpoint 座標）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝第三方寫入者已存在：哨兵巡邏（`--arm-sentinel`→`_sentinel_tick`）與 `--pace` 寫的是同一份快取檔（`tools/lib/quota_meter.py::read_cache` 的家），引擎 `FileQuotaMeterAdapter` 讀它；無 Claude Code session 時只要哨兵仍武裝（launchd／schtasks），快取就持續新鮮。缺的從來不是寫入者，是「哨兵沒武裝」這個運維狀態，而它有自己的出聲（`--pace`／SessionStart 簡報）。【v2.1.21 訂正｜DEV-G 靜態查證＋主控現查】上一句依據**不成立**：哨兵巡邏 `_sentinel_tick`（`tools/session_resume_planner.py`）只讀撞線標記（`quota_gate.read_halt_marker`），不呼叫 `settled_quota`／端點、不寫快取；快取寫入者只有 CC session 內的 hook 補量（`tools/lib/quota_gate.py`）與 `--pace`（`tools/lib/pace_contract.py`）。改寫依據＝引擎獨立跑時**依設計不做主動遙測**（importlinter 規則 9：引擎不 import `tools`；遙測住 harness 層），等價物＝反應式撞線處理（§8 列 1 有界退避＋halt checkpoint＋`resume_wait_seconds` 讀 `resets_at`）＋外部 `python tools/session_resume_planner.py --pace` 可隨時補量同一份快取。Architect 鏡 A1 覆核：判「不合理」即走引擎側被動刷新實作。 【v2.1.21 訂正二｜DEV-I】依據＝引擎獨立跑時額度遙測**依設計不由引擎刷新**（R82 決策鎖：`AutoClaude/tests/test_r82_quota_axis_and_shipped_defaults.py::TestTheQuotaAxisHasNoEngineSideRefresher`；importlinter 規則 9 禁引擎 import `tools`），失效改為**可偵測**：有裝 meter 卻量不到時，`TokenGuardPlugin._quota_view`（`AutoClaude/autoclaude/plugins/token_guard/policy.py`）於引擎行程第一次評估出聲一次（WARNING；測試＝`AutoClaude/tests/plugins/token_guard/test_unmeasured_quota_warns_once.py`）。撞線後等待：有讀數走 `resets_at`（`resume_wait_seconds`），無讀數（獨立跑快取過期）回落 `resume_delay_minutes`（出廠 30）固定輪詢、上限 `max_auto_resumes`（出廠 10）；單次等待超過 `max_inprocess_wait_seconds` 時拒絕行程內長睡，交由 `AUTOCLAUDE_EXTERNAL_RESUME_CMD`（§16.2 §4.5.2 列）承接。誠實劃界：獨立跑期間水位保護（≥`quota_halt_pct`）不存在、只有撞線訊息才 halt；補量＝外部 `python tools/session_resume_planner.py --pace`。 |
| §4.1.1 本機推估安全邊際 15pp | ➖ | ➖ | 依據＝（沿用矩陣）無本機加總路徑（T5 為帳號級讀數），全庫零命中；架構性替代。 |
| §4.1.2 新鮮度三段式（180／600／1200s） | ⚠️(S) | ➖ | [SA 判讀] 依據＝v2.1.8 §4.1.5 逐字把原條文（§8-6／§4.1.2：`age > TELEMETRY_TIMEOUT (600s)` → 強制 `DRAINING`）改寫為遙測不可得⇒cap ≤ cap_prepare（DRAINING 是狀態機的字、本實作無該狀態物件，`draining()` 對 unmeasured 明文回 unknown），1200s→FREEZING 同理無狀態物件可落；180s 一段已落地（`QUOTA_CACHE_TTL_SECONDS`）；1200s→FREEZING 同受 §4.1.5「不是 cap=0」約束：全失效姿態＝cap≤cap_prepare、不隨時間升級，機械上能把它升成 halt 的只有逐字稿撞線地板。 |
| §4.2.1 EWMA 燃燒率 | ⚠️(S) | ➖ | [SA 判讀] 依據＝PRD §4.2.8 自陳 `pace_index` 完全免除 EWMA 調參並取代燃燒率為主控訊號；`ewma_burn_rate` 庫在、生產呼叫端零（僅診斷）。 |
| §4.2.2 安全燃燒率／目標併發公式 | ➖ | ➖ | 依據＝（沿用矩陣）被 §4.2.8 `pace_index` 取代（PRD 自身指定替代路線）；R108 廢 `T_MIN`→`wrap_minutes`。 |
| §4.2.3 致動器表：併發／模型降級／任務類別／硬預算 | ⚠️(M) | ➖ | [HEAD 現查] 現況＝併發 cap 已落地；模型降級的設定面由 v2.1.16 W1 落款（`tools/lib/model_roles.py`＋§6 區塊 4c），自動觸發面（依 `U7d_model`／THROTTLING 自動改模型）與任務類別過濾仍無致動器；再開症狀＝一次「sonnet 週軸比視窗軸緊」配置下的真實漏擋（sid＋seq；〈三〉#1：hook 對未帶 `model` 的 Agent 以視窗模型判額度軸），或一次 THROTTLING 期間高階模型週軸（如 `seven_day_opus`）已逼近而派工仍用該模型、建議行被忽略後撞線（附 `--pace` 畫面）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝併發 cap ✅；模型降級設定面 `tools/lib/model_roles.py`（v2.1.16 W1）＋`--pace` 的 🔻降級建議行；互動視窗的模型無法由程式切換（harness 限制、模型只能由人選），無人窗模型由 model_roles 固定 ⇒「自動觸發面」沒有載體可落；任務類別過濾：全庫沒有任何 playbook 使用該欄位（零需求）。 |
| §4.2.5 BURSTING 六條件 | ⚠️(S) | ➖ | 依據＝DEF-200-458 closed-by-decision（`bursting_ok` 六條件函式俱在、無生產呼叫端、查無實損；症狀端 DEF-200-198 已 fixed）；該列自載重開條件＝某窗 reset 時剩餘 ≥20pp 且 near 帶 cap 曾限制待派工作（附 `--pace` 畫面）。 |
| §4.2.6 參考實作（dataclass 控制器） | ➖ | ➖ | 依據＝（沿用矩陣）PRD §4.2.8 自陳可被 `pace_index` 完全取代。 |
| §4.2.7 情境試算表 | ➖ | ➖ | 依據＝（沿用矩陣）範例表，且七情境以已退役運算元（§4.2.1／§4.2.2／§3.2）寫成、#6 與 §4.1.5 F3 相反；實作側等價斷言＝`TestDecisionTable`（`tools/tests/test_quota_policy.py`）。 |
| §4.4.1 Worktree 建立 | ➖ | ➖ | 依據＝（沿用矩陣）PRD §0.6／附錄 B-20 自指定採原生 `isolation: worktree`；`.autoclaude/worktrees` 零命中。 |
| §4.4.2 序列化整合佇列（rebase→驗證→ff-only） | ❌ | ➖ | 依據＝v2.1.17 決策式收斂：本 repo 刻意不做 Daemon／多 agent worktree 整合（見修訂表 v2.1.8 列 (B) 段與矩陣 §6.1 #14）；DEF-200-246 closed-by-decision，`integration_queue` 零生產寫者並由 tripwire 測試釘住（`AutoClaude/tests/contract/test_def200246_integration_queue_tripwire.py`），重開條件載於 §6.2 R-6.2-2 ③ 註記。 |
| §4.5.1 凍結流程 7 步 | ⚠️(M) | ➖ | [SA 判讀] 現況＝halt→checkpoint、救援前置（`_freeze_is_safe`）、RELAY 任務書已落地，髒污工作樹由 §4.5.9 patch 救援承接；缺「每個 worktree 各自 commit」（無人窗口不得 commit，與施工圖 A7 同源）與 5 秒內落盤的計時驗收；再開症狀＝同施工圖 A7（一次有 sid＋seq 的「喚醒窗改完檔卻因不能 commit，隔日才由人收尾」實錄）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝halt→checkpoint→patch 救援→RELAY 任務書已 ✅；「每個 worktree 各自 commit」與 §4.5.9（救援序列不得出現會改動工作樹或索引的 git 動詞，含 `commit`）及 `.claude/settings.unattended.json` 的 deny `git commit*`（無人窗不得 commit）自相矛盾，以後者為準（A7 另案）【v2.1.21 訂正：原寫「§13 紅線」為引文錯置（§13 是合規聲明），曾改引的 §15.5 十二條亦無 commit 條目；現只引 §4.5.9 與 unattended settings（Architect 鏡 ARCH-05，證據檔〈十-7〉）】；5 秒落盤計時由本版 §11.3 列補件。 |
| §4.5.3 重置驗證與喚醒（RESET_CONFIRM／full-jitter／C=1 起步） | ⚠️(M) | ➖ | [SA 判讀] 依據＝步驟 2 的固定級距階梯已由 §4.5.10（v2.1.8）重寫為行程內重試加解不出掛回零成本巡邏（重寫版的殘留見 §4.5.10 列）；步驟 1 的 `RESET_CONFIRM_PERCENT` 門檻在實作面不存在，v2.1.17 決策式收斂以實作為準（`endpoint_probe_verdict`，`tools/lib/quota_gate.py`：端點新鮮且每軸 <100% 即 open），文字落差以 §16.4 C2 註記對齊；步驟 4「C=1 起步」＝同 §16.4 C1／DEF-200-242（free 帶直通為設計、暴露 0），§15.6「以 C_min 起步爬升」讀作歷史字面。 |
| §4.6 跨平台防休眠 | ➖ | ➖ | 依據＝已知邊界＋晚醒非損失：睡著的 Mac 不被喚醒屬已知邊界（根 CLAUDE.md〈mac 已知邊界〉，不是待修 bug；`pmset repeat` 經掌舵者否決＝DEF-200-020），而睡著只造成晚醒、不造成損失（launchd 對錯過的 `StartCalendarInterval` 於醒來後補跑一次，見 ADR-XPLAT-007 §3.6 形狀 B；引擎路徑有時鐘跳躍偵測，`AutoClaude/autoclaude/utils/sliced_sleep.py`）；keep-awake（`caffeinate` 等）已由 R213 掌舵者授權主控裁決為 Rejected（範圍外：短等待不採 keep-awake、睡著＝晚醒非損失、DEF-200-020 同向；紀錄＝ADR-XPLAT-007 §3.6 形狀 A）；替代＝OS 排程喚醒＋睡眠姿態出聲（`tools/lib/endurance_env.py`，現查 `pmset -g custom`）＋引擎路徑時鐘跳躍偵測。【v2.1.21 訂正｜Architect 鏡 ARCH-06，證據檔〈十-7〉】原依據稱本列退役於「PRD §4.6 自身替代路線」且 keep-awake 未被裁決；前者不足（§4.6 補充句是短等待用 keep-awake、長等待用排程器，二者並存），後者已由上述裁決取代，故改以已知邊界＋晚醒非損失為據。 |
| §4.7 帳號配額仲裁 | ⚠️(S) | ➖ | [SA 判讀] 依據＝§15.2 必建模組以功能等價物承接：lease TTL／`daemon_id`／`daemon.lock` 是多 Daemon 形態的機制，本 repo 刻意不做 Daemon；功能等價物＝目錄項派發帳（`tools/lib/quota_ledger.py` 的 `claim_dispatch`／`count_dispatches`＋`tools/lib/quota_gate.py` 的 `FANOUT_WINDOW_SECONDS`），一帳一帳本；失效姿態＝PRD「鎖搶不到→fail-safe」在本實作為派發帳寫不進／讀不到時**不節流**（fail-open，unreadable 目錄項出聲），halt 帶不受影響。 |
| §5 API_KEY 模式 | ❌ | ➖ | 依據＝v2.1.17 決策式收斂：本 repo 純 OAuth（R98 差距分析記「全未實作，本 repo 純 OAuth」；`AUTH_MODE`／`API_BUDGET_*`／`API_AUTO_CONTINUE` 全庫零命中），API_KEY 模式刻意不做（矩陣 §6.1 #14）；§1.3 非目標「API 模式必須有使用者自訂的硬性預算上限」保留為日後若做時的前提紀律。 |
| §6 區塊 1～4b：帳號／遙測／水位／週額度／超額 | ⚠️(L) | ➖ | 依據＝PRD §6 以 Daemon 形態寫成，換形態後鍵無對映（矩陣 §7 逐鍵普查：78 鍵 ✅14／⚠️21／❌28／➖15，鍵級落地率 38.9% 原樣留在矩陣）；週額度獨立門檻等落差以 §16.4 C8 註記對齊，實作鍵名以 `tools/lib/quota_policy_env.py` 的 `ENV_SPEC` 為準；超額政策（`ALLOW_WITH_CAP`／首次動用告警）另列於 §15.4 P4 列。 |
| §6 區塊 5～9：上下文／併發／突刺／硬預算／休眠喚醒 | ⚠️(M) | ➖ | 依據＝同上（鍵級普查見矩陣 §7）；本區塊各鍵的功能面各有歸屬列：`MAX_STEP_*`→§4.4.3、`RESET_CONFIRM_PERCENT`→§4.5.3（C2）、`COMPACT_MIN_INTERVAL_SECONDS`→§4.3、BURSTING 鍵→§4.2.5；`SLEEP_SLICE_SECONDS`／`CLOCK_JUMP_TOLERANCE_SECONDS`／`MAX_INPROCESS_WAIT_SECONDS` 已由 v2.1.16 W3 以 `TokenGuardConfig` 三旋鈕落款（出廠 30／5／18000，偏離值與理由見該落款）。 |
| §6 區塊 10～15：防休眠／Git／狀態／安全／可觀測／API | ⚠️(M) | ➖ | 依據＝同上；功能面歸屬：`INTEGRATION_*`→§4.4.2、`ALLOW_PERMISSION_BYPASS`→§12 權限旗標列、`METRICS_EXPORT`／`ALERT_WEBHOOK_URL`→§9 各列、`DRY_RUN`→§6.2 R-6.2-2 列、`API_*`→§5。 |
| §6.2 R-6.2-1 殘留整合佇列：開機掃描重排 | ⚠️(L) | ➖ | 依據＝DEF-200-246 closed-by-decision：開機掃描已接電、輸入恆空（`integration_queue` 零生產寫者；§6.2 載「依設計未實作」與重開條件，tripwire 測試釘住）。 |
| §7 state.json schema v2 | ⚠️(M) | ➖ | 依據＝§15.2 必建模組以功能等價物承接＋v2.1.17 決策式收斂：`agents[]`／`quota_snapshot`／結構化 `resume_plan` 屬多 Agent 並行形態，本 repo 刻意不做（矩陣 §6.1 #14；與 DEF-200-246 重開條件②同源）；實際持久化＝`PlaybookCheckpoint`（含 `integration_queue` 欄位、checksum、原子寫入）＋RELAY 狀態塊。 |
| §8 列 2 重置時間漂移 | ⚠️(S) | ➖ | 現況＝同 §4.5.10（觀測優先、不猜時刻、掛回零成本巡邏）；再開症狀＝一次真實 reset 晚到（reset 時刻已過而遙測仍 ≥100%）使喚醒窗連續多次探測仍判未恢復、耗掉可觀額度（附 sid＋planner 痕跡列）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝§4.5.10 觀測優先＋`PATROL_HANDBACK` ✅＝同一機制：reset 晚到＝探測未恢復→掛回零成本巡邏→觀測到 reset 再排（`tick_plan`），不猜時刻、不重複付費。 |
| §8 列 5 等待中睡著 | ⚠️(M) | ➖ | [HEAD 現查] 依據＝同 §4.6（已知邊界＋晚醒非損失；keep-awake 已由 R213 掌舵者授權主控裁決為 Rejected，紀錄＝ADR-XPLAT-007 §3.6 形狀 A），替代＝OS 排程 `StartWhenAvailable`／`WakeToRun`（Windows 註冊設定＝`tools/session_resume_planner.py` 的 `_SCHTASKS_SETTINGS`）＋睡眠姿態出聲（`tools/lib/endurance_env.py`）；睡著的 Mac 不被喚醒屬已知邊界（根 CLAUDE.md〈mac 已知邊界〉，交付＝失效可偵測）；引擎路徑的時鐘跳躍偵測已由 v2.1.16 W3 補上。【v2.1.21 訂正｜Architect 鏡 ARCH-06，證據檔〈十-7〉】依據原稱 keep-awake 未被裁決、替代路線為 §4.6 自身；已改為已知邊界＋晚醒非損失並引該裁決（細節同 §4.6 列）。 |
| §8 列 7 同帳號多 Daemon 超燒 | ⚠️(S) | ➖ | 依據＝同 §4.7（多 Daemon 形態；功能等價物＝目錄項派發帳）。 |
| §8 列 9 Agent 卡死／NEEDS_HUMAN | ⚠️(S) | ➖ | 現況＝step timeout→ESCALATION（`AutoClaude/autoclaude/core/kernel.py`）與無進度即停（`tools/lib/relay_machine.py`）已有，`NEEDS_HUMAN` 狀態字面零命中；再開症狀＝一次需人介入的卡死而桌面通知與 ESCALATION 皆未觸發（附 sid＋log 座標）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝step timeout→ESCALATION＋桌面通知＋`EscalationDump`（DEF-200-518）＋ relay 無進度即停（`tools/lib/relay_machine.py`）＝功能等價物；`NEEDS_HUMAN` 只是狀態名，補一個同義詞不改變任何行為。 |
| §8 列 11 整合驗證失敗 | ⚠️(L) | ➖ | 依據＝同 §6.2 R-6.2-1（DEF-200-246 closed-by-decision；整合佇列零生產寫者）。 |
| §9 12 個 Prometheus 指標 | ❌ | ➖ | 現況＝`prometheus`／`otlp`／`autoclaude_*` 零命中，等價痕跡＝JSONL 家族（如 `quota_burn.jsonl`）；再開症狀＝出現真實下游要讀這 12 項指標之一（Grafana 面板或告警規則引用 `autoclaude_*`）而 JSONL 痕跡無法替代（附需求原文）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝本 repo 零下游（無 Prometheus／Grafana／告警規則），同一資訊由 JSONL 痕跡家族承接（`quota_burn.jsonl`、`autosdd_resume_cost.jsonl`、`autosdd_burndown_events.jsonl`）；為不存在的讀者建指標＝技術債。 |
| §9 結構化決策日誌 | ⚠️(S) | ➖ | 現況＝JSONL 痕跡家族（`quota_burn.jsonl`、`tools/lib/quota_gate.py` 與 `tools/lib/quota_escalation.py` 的痕跡）非逐決策全量；再開症狀＝一次需事後重建的決策（某次派工為何被擋或放行）在痕跡中查無對應列（附 sid＋seq）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝每次 `--pace` 把輸入面（`ts`／`pct`／`live`／`fp`／`resets_at`／`bd`）落 `quota_burn.jsonl`、清倉事件落 `autosdd_burndown_events.jsonl`：輸入已落帳、決策由純函式 `decide()` 可重算＝逐決策可事後重建；逐決策全量日誌無消費端。【v2.1.21 訂正｜Architect 鏡 ARCH-04，證據檔〈十-7〉】原依據稱 `--pace` 每次落決策欄位並由 hook 阻斷落哨兵痕跡，與實作不符（`quota_pace.row_of` 只落輸入面；hook 閘門的放行／阻斷不另落結構化列），已改寫。 |
| §9 告警（DRAINING 以上／DIRTY_UNSAVED／NEEDS_HUMAN／429 突增） | ⚠️(S) | ➖ | 現況＝halt／prepare 桌面通知與 DIRTY_UNSAVED（notifier）已有，`NEEDS_HUMAN`／429 突增零命中；再開症狀＝一次 429 突增或需人介入事件無人被告警而擱置（附 sid＋時間）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝halt／prepare 桌面通知＋DIRTY_UNSAVED ✅；NEEDS_HUMAN 同 §8 列 9；推論端 429 由本版 §8 列 1 有界退避承接、額度端 429 走撞線地板→halt 通知。 |
| §12 prompt injection／狀態回報 schema | ⚠️(S) | ➖ | 現況＝狀態回報為一般型別化 dataclass、非針對偽造設計（allowlist 見 §8 列 12）；再開症狀＝一次工具輸出內的偽造「狀態回報」被引擎當真並改變決策（附 sid＋step 痕跡）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝前提不存在：agent 不寫控制狀態——續跑窗的 handback 以四 marker＋mtime 驗（`tools/lib/resume_route.py::handback_verdict`）、引擎以 `evaluator_command` 判步驟成敗；偽造「狀態回報」樣本 0、無威脅模型可針對設計；專門防偽 schema 在沒有攻擊面樣本下只是猜。誠實承認：`expected_output_regex` 對偽造輸出無防禦（理論洞，無暴露證據）。【v2.1.21 訂正｜Architect 鏡 ARCH-07，證據檔〈十-7〉】原依據「allowlist＋型別化 dataclass 已在」不是防偽論證（型別化只保結構、不保真偽），已改寫。 |
| §12 供應鏈（不得無人確認新增依賴／postinstall） | ⚠️(S) | ➖ | 現況＝無人喚醒窗 allowlist 預設拒絕（`.claude/settings.unattended.json`），無顯式 install／postinstall 規則、引擎路徑未覆蓋；再開症狀＝一次無人窗口（引擎路徑）未經確認新增依賴或執行 postinstall（附 sid＋diff）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝無人喚醒窗 default-deny：`.claude/settings.unattended.json` 的 16 條 allow 皆無 install 類指令，任何不在 allow 內的指令（含 pip／uv／npm install）在 headless 回合一律被拒；引擎路徑靠 operator 以 `claude.extra_args` 傳入的白名單旗標與 §6.1 不變式 8（權限旗標雙閘）。顯式 deny 條目（curl／wget／install 一族）屬縱深防禦、住守衛面，本版由掌舵者核准後套用（證據檔〈守衛面三件〉）。【v2.1.21 訂正｜Architect 鏡 ARCH-07，證據檔〈十-7〉】原句「引擎路徑 playbook 指令由 allowlist（`sdk_executor_adapter.py`）承接」只對 `backend="sdk"`＋`sdk_tool_allowlist` 成立（`ExecutorConfig` 預設 `"pty"`／`None`），已改寫。 |
| §15.4 P0 觀測 | ⚠️(M) | ➖ | [SA 判讀] 依據＝§15.4 P0～P5 是施工順序（§14 舊路線圖已被它取代）而非第二份需求，其出場題所指的功能列已在本表各自結案——P0 對應 §4.1.1 T1／T3、§9 指標列（含 `autoclaude_step_quota_cost_pp` 單 Step 額度成本資料）；本列只收順序，退役以免雙重計算。 |
| §15.4 P1 保全 | ⚠️(M) | ➖ | [SA 判讀] 依據＝同 P0；P1 出場題所指功能列＝§4.3（PreCompact／最小間隔）、§4.5.1（逐 worktree commit）、§11.3（5 秒落盤計時，📎）。 |
| §15.4 P2 配速 | ⚠️(M) | ➖ | [SA 判讀] 依據＝同 P0；P2 出場題所指功能列＝§4.2.8（pace_index，✅）、§11.2（離線模擬器／DRY_RUN 一週，📎）。 |
| §15.4 P3 閘門 | ⚠️(S) | ➖ | [SA 判讀] 依據＝同 P0；P3 出場題所指功能列＝§4.2.3 致動器表（模型降級致動器），動態 `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` 以 hook 直接 deny（PreToolUse 攔 Agent／Workflow）取代，屬設計替代。 |
| §15.4 P4 韌性 | ⚠️(M) | ➖ | [SA 判讀] 現況＝P4 出場題中防休眠（§4.6）與仲裁（§4.7）已各自判 ➖、週額度長休眠 ✅；獨有的殘留是超額政策（`OVERAGE_POLICY=ALLOW_WITH_CAP`／`OVERAGE_ALERT_ON_FIRST_USE`／月度超額利用率 halt）零落地，現況事實上 FREEZE（`tools/lib/quota_policy.py`、`tools/lib/quota_meter.py`），R87 當回合 payload 曾 `extra_usage.is_enabled=false` 而 `used_credits 610 > monthly_limit 500`（`tools/lib/quota_meter.py` R87 墓碑：撞頂後果，不是「超額池關著」的證據，不構成暴露 0）；現況以 `--pace`「派工前置」行現查（本輪逐字「此帳號**沒有** usage credits ⇒ 訂閱窗本身即硬牆」）；再開症狀＝`--pace` 派工前置行由「沒有 usage credits」變為有 credits（附該行畫面），或帳號啟用付費超額後出現一次真實的超額軸被動用／超額計費而無人被告警（附 `quota_burn.jsonl` 列或帳單座標）。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝`--pace` 派工前置行逐字「此帳號**沒有** usage credits ⇒ 訂閱窗本身即硬牆」，超額政策的前提（付費超額池）不存在；現況 FREEZE 即正解。帳號若啟用超額＝§16.5 (i) 新需求。 |
| §15.4 P5 硬化 | ⚠️(M) | ➖ | [SA 判讀] 依據＝同 P0；P5 出場題所指功能列＝§12 各列、§6.1、§6.2 R-6.2-2（📎）、§11.8（24h 端到端，📎）。 |
| §10 v1→v2 設定遷移 | ➖ | ➖ | 依據＝v1 四鍵全庫零命中（grep＋`git log -S`），PRD §10「Daemon 讀到 schema_version 1.0.0」的前提隨 Daemon 形態退役 ⇒ 無遷移對象（矩陣原引「R98 §1.11」指錯章，以本句為準）。 |
| §11.5 防休眠驗收 | ➖ | ➖ | 依據＝（沿用矩陣）同 §4.6（已知邊界＋晚醒非損失；keep-awake 已由 R213 掌舵者授權主控裁決為 Rejected，紀錄＝ADR-XPLAT-007 §3.6 形狀 A）。【v2.1.21 訂正｜Architect 鏡 ARCH-06，證據檔〈十-7〉】依據補上 §4.6 改寫後的實質理由。 |
| §11.6 多 Agent 隔離與整合 | ❌ | ➖ | 依據＝v2.1.17 決策式收斂：同 §4.4.2（本 repo 刻意不做 Daemon／多 agent worktree 整合；矩陣 §6.1 #14）。 |
| 施工圖 A3：R108 配速批 W4／W6（bursting_ok 接線＋must-finish 升 30 分） | ➖ | ➖ | 依據＝（沿用矩陣）DEF-200-458 closed-by-decision（功能願望、查無實損；症狀端 DEF-200-198 已 fixed）。 |
| 施工圖 A5b：R112 REQ-W2 無主模式 | ⚠️(S) | ➖ | 依據＝DEF-200-234 closed-by-decision（偵測面 `_orphan_watch` 已落地、處置面無暴露證據）；該列自載重開條件＝主控 429 退場後背景 agent 仍燒 token（附 sid）。 |
| 施工圖 A5c：R112 REQ-W6 喚醒成本治理 | ⚠️(M) | ➖ | [HEAD 現查] 現況＝(a) spawn 前授權 fail-fast 與 (c) 喚醒成本落帳（v2.1.16 W2，DEF-200-508 fixed）已落地，落帳 v1 限制＝`pct_before`／`pct_after` 恆 null、被 timeout 砍掉的窗不落帳、FRESH 路由窗與 RESUME 量不到列同形（〈三〉#8）；殘留＝(b) 成本閘導出式（成本閘仍是 32MiB 常數）；再開症狀＝`autosdd_resume_cost.jsonl` 某列三個 usage 欄合計的實數（附列座標）、且同 `session_id` 在 planner 痕跡的 `route_chosen`＝`SESSION_RESUME`（痕跡住系統暫存，事發當場附檔），並附掌舵者認定該成本不可接受的原話或帳單座標。 【2026-10-13 落款｜v2.1.20 掌舵者 (i)「做完＝無積欠 BUG 與技術債」】⏸→➖。依據＝(a)(c) ✅；(b) 成本閘導出式需要真實喚醒成本母體（`autosdd_resume_cost.jsonl`）才能導出，沒有母體的導出式就是拍腦袋常數——現行 32MiB 常數閘已可觀測且有落帳，導出屬日後有母體時的校準，不是缺功能。 |

---

## 附錄 A：v1 → v2 問題清冊（Issue Register）

| ID | 章節 | 類型 | 嚴重度 | v1 的問題 | v2 修正位置 |
| :-- | :---- | :---- | :---- | :---- | :---- |
| A-01 | 3.1 / 4 | 邏輯錯誤 | 🔴 | 混用「額度使用率」與「上下文佔用率」；在額度 90% 觸發壓縮，而壓縮本身會消耗額度 | §2、§4.3 |
| A-02 | 3.4 | 邏輯錯誤 | 🔴 | 週上限觸發後仍只休眠至 5 小時重置，醒來立即再撞牆 | §4.5.5 |
| A-03 | 3.2 vs 7 | 內部矛盾 | 🔴 | 驗收要求 75% 收斂至 `C_min`，但公式無此保證 | §4.2.2、§4.2.7(3b) |
| A-04 | 3.2 | 控制缺陷 | 🟠 | 無遲滯 → 70%/85% 邊界抖動 | §4.2.4(a) |
| A-05 | 3.2 | 控制缺陷 | 🟠 | 無變化率限制 → 併發可從 1 直跳 5 | §4.2.4(c) |
| A-06 | 3.2 | 控制缺陷 | 🟠 | 無最小停留時間／死區 → 控制器快於任務生命週期 | §4.2.4(b)(d)(e) |
| A-07 | 3.2.2 | 數值不一致 | 🟠 | 公式用 `max(0.01,…)`、程式碼用 `max(0.02,…)` | §4.2.1（單一 `V_FLOOR`） |
| A-08 | 3.2.2 | 邏輯錯誤 | 🟠 | `delta_u = max(0, …)` 使視窗重置的負差值被壓為 0 → `V_actual` 觸底 → 重置後立刻暴衝至 `C_max` | §4.1.3、§4.2.6 |
| A-09 | 3.2 | 邏輯錯誤 | 🟠 | `T_rem = max(1, …)` 在重置前一分鐘製造巨大 `V_safe` 假暴衝 | §4.2.2（`T_MIN_MINUTES` hold） |
| A-10 | 3.2 / 3.1 | 缺漏 | 🟠 | 突刺無週額度否決條件；隱含「未用額度會浪費」的錯誤假設 | §4.2.5、§4.2.7(1b) |
| A-11 | 3.1 | 缺漏 | 🟠 | 未定義遙測失效時的失效方向（fail-open 會爆額度） | §4.1.2、§1.2(5) |
| A-12 | 3.4 | 成本錯誤 | 🟠 | 宣稱同 session 續接不重複消耗 token；實際上快取失效後會全額重讀 | §4.5.4 |
| A-13 | 3.4 | 安全 | 🟠 | 預設使用完全跳過權限的旗標 | §4.5.4、§12 |
| A-14 | 3.1 | 事實風險 | 🟠 | 把未公開 OAuth usage 端點列為主要遙測方案，無降級路徑 | §4.1.1（分層 T1–T5） |
| A-15 | 3.1 | 事實錯誤 | 🟡 | 「Statusline 探針」方向反了（statusline 由 CLI 呼叫腳本，非 Daemon 輪詢 CLI） | §4.1.1(T3) |
| A-16 | 1.1 | 事實錯誤 | 🟡 | 「72 小時 / 7 天每週上限」中的「72 小時」並非已知限制週期 | §1.1（刪除） |
| A-17 | 3.1 | 缺漏 | 🟡 | `U5h` 是帳號層級指標，但未說明本機推估看不到其他裝置用量 | §4.1.1（安全邊際） |
| A-18 | 3.3 | 缺漏 | 🟡 | 「Fast-Forward 合併」在多分支分歧時不成立 | §4.4.2（整合佇列） |
| A-19 | 3.3 | 實務缺陷 | 🟡 | `worktree add -b` 分支已存在則失敗；未鎖定基準 SHA；未處理 `.gitignore` 與 prune | §4.4.1 |
| A-20 | 3.4 | 缺漏 | 🟡 | 只 commit 一個 worktree，與多 Agent 設計矛盾 | §4.5.1、§7 |
| A-21 | 2 / 3 | 缺漏 | 🟡 | `DRAINING` 允許「收尾」但無硬性上限，收尾可衝破 `HALT` | §4.4.3 |
| A-22 | 3.5 | 技術錯誤 | 🟡 | `caffeinate -s` 僅在接電源時有效；未綁定 PID（孤兒程序風險）；註解中的 `-d` 與需求矛盾 | §4.6 |
| A-23 | 3.5 | 技術錯誤 | 🟡 | `SetThreadExecutionState` 是執行緒層級，短命執行緒呼叫即失效；`ES_AWAYMODE_REQUIRED` 用途不符；未還原 | §4.6 |
| A-24 | 3.5 | 缺漏 | 🟡 | 完全未支援 Linux / WSL | §4.6 |
| A-25 | 3.4 | 實作缺陷 | 🟡 | 單次長 sleep 無法回應訊號、無法修正時鐘漂移與系統睡眠 | §4.5.2 |
| A-26 | 5 | 資料錯誤 | 🟡 | `reset_timestamp` 比 `saved_at` 晚 **24 小時**（5 小時視窗不可能） | §7（修正為 +2h08m） |
| A-27 | 5 | 資料錯誤 | 🟡 | `git_commit_hash` 為 16 字元，非合法 Git SHA 長度 | §7（40 字元） |
| A-28 | 5 | 安全 | 🟡 | `resumption_command` 存完整 shell 命令 → 注入與轉義風險 | §7（結構化 `resume_plan`） |
| A-29 | 5 | 缺漏 | 🟡 | 無 checksum／原子寫入／版本保留 → 凍結途中斷電即無法恢復 | §7、§8(4) |
| A-30 | 6 | 缺漏 | 🟡 | 429 退避無 jitter，多 Agent 會同步重試（雷群） | §8(1) |
| A-31 | 6 | 缺漏 | 🟡 | 清理 index.lock 未檢查持有 PID 是否存活 | §8(3) |
| A-32 | — | 缺漏 | 🟡 | 同帳號多專案／多 Daemon 會各自超燒 | §4.7 |
| A-33 | 3.1 | 缺漏 | 🟡 | API_KEY 模式提及 TPM/RPM/餘額，但演算法完全以 % 為基礎，無法運作；且無硬性預算上限 | §5 |
| A-34 | 4 | 缺漏 | 🟡 | 無設定不變式驗證（如 WARN<DRAIN<HALT） | §6.1 |
| A-35 | — | 缺漏 | 🟡 | 無可觀測性、日誌、告警、dry-run、人工覆寫 | §9、§6(14) |
| A-36 | — | 缺漏 | 🟡 | 無安全章節（憑證、寫入範圍、prompt injection、供應鏈） | §12 |
| A-37 | — | 缺漏 | 🟡 | 無合規／ToS 章節與非目標宣告 | §1.3、§13 |
| A-38 | 3.2 | 設計限制 | 🟡 | 只有「併發數」單一致動器，控制力不足（模型層級對燃燒率影響更大） | §4.2.3 |
| A-39 | 7 | 不可測 | 🟡 | 「不得產生任何 token 費用」未定義量測方法 | §11.1 |
| A-40 | 2 | 缺漏 | 🟡 | 狀態機無進入／離開條件、無優先序、`BURSTING` 與 `CRUISING` 百分比區間重疊 | §3.2 |
| A-41 | 3.4 | 缺漏 | 🟡 | `SESSION_RESUME` 無失敗退路（session 記錄不存在時） | §8(10) |
| A-42 | — | 缺漏 | 🟢 | 參數（70/85/95、`C_default=2`、15 分鐘）無經驗依據 | §14（P0 先觀測後調參） |
| A-43 | 全篇 | 文件品質 | 🟢 | Google Docs 匯出殘留（`1\.`、`5h`、`> *` 混排、逐行反引號 ASCII 圖、LaTeX 在多數 Markdown 渲染器不顯示） | 全篇改用標準 Markdown + 程式碼區塊 |

嚴重度：🔴 阻斷級（照 v1 實作會造成系統性失效）／🟠 高（會導致額度超燒、成本失控或安全風險）／🟡 中（缺漏或實務缺陷）／🟢 低（品質與可維護性）

---

## 附錄 B：事實核對結果（v2.1 已核實）

### B.0 核實方法與其限制

**官方文件網域在本次作業環境中不可存取**（`docs.claude.com`、`docs.anthropic.com`、`code.claude.com` 皆回傳 `403 host_not_allowed`）。改採替代路徑：

1. 從 npm registry 取得 `@anthropic-ai/claude-code` 的發佈中介資料（最新 `2.1.232`，另有 `stable = 2.1.223`）。
2. 下載官方發佈的 wrapper 套件，取得 `package.json`、`README.md`、`sdk-tools.d.ts`（**內建工具的完整 TypeScript 介面定義**，官方隨套件發佈）。
3. 下載對應平台的原生二進位套件（`claude-code-linux-x64`，解壓後 323 MB），對其做字串比對，驗證環境變數、CLI 旗標、遙測指標名稱、額度欄位與 HTTP 標頭。

**這個方法的限制必須明講：**

- `sdk-tools.d.ts` 是官方隨套件發佈的介面定義，可信度高。
- 二進位字串則是**實作內部細節**：其中可能包含未啟用的功能旗標、內部識別字、測試用途字串。**看到字串不等於該功能對使用者可用、也不等於它是穩定契約。**
- 本核實**無法**驗證任何非技術事項（使用條款、方案定價、額度實際數值）。
- 核實基準版本為 **2.1.232**；升級後應重跑核實。

### B.1 已核實項目

| # | 原待核對項目 | 結果 | 核實內容 | 對 PRD 的影響 |
| :-- | :---- | :---- | :---- | :---- |
| B-01 | 5 小時視窗語意 | ✅ | 額度類型 `five_hour`，`windowSeconds = 18000`；有 `resets_at` / `resetsAt` 欄位可讀 | 配速與休眠邏輯成立；重置時間可取得，無需推估 |
| B-02 | 週額度與模型分軌 | ✅ | `seven_day`（`windowSeconds = 604800`）、`seven_day_opus`、`seven_day_sonnet`、`seven_day_overage_included`；UI 標題為「Current session」「Current week (all models)」「Current week (Sonnet only)」，後者於 max / team 方案顯示 | 週閘門與模型降級致動器**確認可實作**；分軌額度是 v2 未預期的細節 |
| B-03 | 官方遙測機制 | ✅ | `CLAUDE_CODE_ENABLE_TELEMETRY`；完整 OTLP 環境變數族；**含 `OTEL_EXPORTER_PROMETHEUS_HOST/PORT`**；指標含 `claude_code.token.usage`、`claude_code.cost.usage`、`claude_code.compaction`、`claude_code.subagent.spawn`、`claude_code.llm_request`、`claude_code.hook`、`claude_code.tool.execution`、`claude_code.active_time.total` 等 | §9 可觀測性**大部分免費取得**；T1 為首選確認正確 |
| B-04 | 對話記錄檔路徑與格式 | ✅ | `~/.claude/projects/<sanitized-cwd>/*.jsonl`，每行一個 JSON 物件；工具呼叫出現在 `assistant` 訊息的 `message.content[]` | T2 遙測與上下文估算可實作 |
| B-05 | statusLine 輸入結構 | ✅ **關鍵** | stdin JSON 含 `rate_limits.five_hour.used_percentage`、`.resets_at`、`rate_limits.seven_day.*`、`rate_limits.model_scoped`、`rate_limits_available`、`subscription_type`、`session.total_cost_usd` / `.total_api_duration_ms` / `.model_usage` / `.total_lines_added`；二進位內含 jq 範例腳本 | **這是零 Token 遙測的正解**。T5（未公開端點）可完全刪除【v2.1.4 指針：本格結論為 v2.1 核實當時的歷史紀錄、**不再是現行規範**——v2.1.4 起 T5 已升格認可主源（§4.1.1）；statusLine 缺 R87 事故軸 `spend`／`extra_usage`（R90 實測），「可完全刪除」已被推翻】 |
| B-06 | 用量查詢指令 | ⚠️ 部分 | `/usage` 存在且有「非互動模式的格式化成本摘要」；另有 `/usage-credits`、`/status`、`/model`、`/compact` | 可用但格式非契約；優先用 B-05 |
| B-07 | 壓縮觸發與 hook | ✅ | 自動壓縮相關：`CLAUDE_CODE_AUTO_COMPACT_WINDOW`、`CLAUDE_CODE_COLD_COMPACT`、`CLAUDE_CODE_DISABLE_PRECOMPACT_SKIP`；hook 事件含 **`PreCompact` 與 `PostCompact`** | §4.3 的擔憂成立：**不需自行下達壓縮指令**，改用 hook 在壓縮前寫 checkpoint |
| B-08 | `--resume` 行為 | ⚠️ 部分 | `--resume`、`--continue`、`--session-id`、**`--fork-session`** 皆存在；另有 `CLAUDE_CODE_RESUME_TOKEN_THRESHOLD`、`CLAUDE_CODE_RESUME_INTERRUPTED_TURN`、`CLAUDE_CODE_RESUME_PROMPT`、`CLAUDE_CODE_RESUME_INTERRUPTED_TURN_MAX_AGE_MS` | 旗標確認；**但「續接是否重新計費完整歷史」仍需實測**（§11.3 已納入量測）。`--fork-session` 是 v2 未考慮的選項：可在不變更原 session 的前提下續接 |
| B-09 | 權限模式與工具白名單 | ✅ | 權限模式：`default`、`plan`、`acceptEdits`、`bypassPermissions`、`dontAsk`、`auto`；旗標 `--permission-mode`、`--allowed-tools`（亦接受 `--allowedTools`）、`--disallowedTools`、`--dangerously-skip-permissions`；子代理繼承父 session 的權限模式，agent 定義的 frontmatter 可覆寫 | §12 的建議可直接實作；`dontAsk` / `auto` 是 v2 未知的中間選項，值得評估 |
| B-10 | 硬性預算旗標 | ✅ | `--max-turns`、`CLAUDE_CODE_MAX_TURNS`、`CLAUDE_CODE_MAX_OUTPUT_TOKENS`、`CLAUDE_CODE_MAX_CONTEXT_TOKENS`、`CLAUDE_CODE_FILE_READ_MAX_OUTPUT_TOKENS`、`CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION` | §4.4.3 可實作，且顆粒度比 v2 設想的更細 |
| B-11 | 模型選擇與降級 | ✅ | `--model`；`Agent` 工具的 `model` 欄位可取 `"sonnet" \| "opus" \| "haiku" \| "fable"`；`CLAUDE_CODE_SUBAGENT_MODEL`；`/model` 指令 | 模型降級致動器**確認可實作**，且可針對個別子代理 |
| B-12 | 提示快取存活時間 | ❌ 未能核實 | 二進位中未找到明確的 TTL 值 | §4.5.4 的成本論述**改以實測為依據**（§11.3），不依賴假設值 |
| B-13 | 限流標頭 | ✅ | `retry-after`；**`anthropic-ratelimit-unified-status`、`-reset`、`-representative-claim`、`-fallback`、`-grace-status`、`-upgrade-paths`、`-overage-status`、`-overage-utilization`、`-overage-reset`、`-overage-period`、`-overage-period-monthly-utilization`**；狀態枚舉 `allowed` / `allowed_warning` / `rejected` | §8(1) 可實作且**應優先信任 `status` 枚舉**而非自訂百分比水位 |
| B-14 | 併發上限 | ✅ | `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`（超出時錯誤訊息明示「請使用者調高此變數」）、`CLAUDE_CODE_MAX_SUBAGENTS_PER_SESSION`、`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`、`CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY` | **併發致動器改為調整設定值**，不需自建行程池 —— 本次核實帶來的最大簡化 |
| B-15 | 模型計價 | ❌ 未能核實 | 二進位不含價目表 | §5 的成本計算需以官方定價頁為來源，且價目表必須可設定 |
| B-16 | 使用條款 | ❌ 無法核實 | 屬法務事項，非技術可驗證 | **仍為上線前必要檢核項**（§15.1 第 2 點） |
| B-17 | 套件與前置條件 | ✅ | `@anthropic-ai/claude-code`，**Node.js ≥ 22**；現以各平台原生二進位發佈（`darwin-arm64/x64`、`linux-x64/arm64` 含 `-musl` 與 `-android`、`win32-x64/arm64`）；安裝後不常駐 Node 行程 | **Linux 支援確認**（A-24 成立）；PRD 應新增前置條件章節（已補於 §15.1） |

> 🔴 【v2.1.17 註記】C7｜（座標＝附錄 B-09）實況＝本機 CLI 2.1.296 的 `claude --help` 中 `--permission-mode` 的 choices 為 acceptEdits／auto／bypassPermissions／manual／dontAsk／plan（不列 `default`）；但 `default` 被接受（寫本註記當下實測 `claude --permission-mode default --help` rc=0，對照非法值 `zzzz` rc=1 並逐字回報 Allowed choices；座標＝ADR-XPLAT-014 §3.5 Q4 ⑤）。處置＝B-09 的 `default` 讀為「被 CLI 接受的隱藏別名（help 不列）」，最保守模式在 help 的名稱為 `manual`；不得當作公開契約。

> 🔴 【v2.1.17 註記】C3｜（座標＝附錄 B-10）`--max-turns` 於本機 CLI 2.1.296 的 `claude --help` 零命中；B-10 的「✅」降讀為「help 未見、未核實」，全文見 §4.5.4 同項註記。

### B.2 核實中發現的、原清單未列的重要事實

| # | 發現 | 為何重要 |
| :-- | :---- | :---- |
| B-18 | **超額用量維度**：額度類型含 `overage`、`extra_usage`、`seven_day_overage_included`；標頭含 `-overage-utilization`、`-overage-period-monthly-utilization`、`-overage-disabled-reason`；訊息提及月度支出上限與 `/usage-credits` | 達訂閱限制後**可能付費續跑而非停止**。這讓「凍結等待」邏輯可能永不觸發卻默默計費 —— PRD 完全遺漏，且是最危險的失敗模式 |
| B-19 | **CLI 內建配速判準**：`five_hour` → `{utilization: 0.9, timePct: 0.72}`；`seven_day` → `{0.75, 0.6}`、`{0.5, 0.35}`、`{0.25, 0.15}` | 驗證 `V_safe` 觀念，並提供官方參考值。導出更穩健的 `pace_index` 形式（§4.2.8），可完全免除燃燒率估計的冷啟動與調參問題 |
| B-20 | **原生 worktree 隔離**：`Agent` 工具 `isolation: "worktree" \| "remote"`；`EnterWorktree` / `ExitWorktree`（`action: keep \| remove`，未提交變更時拒絕並要求 `discard_changes: true`）；`worktree.bgIsolation` 設定 | §4.4.1 的自建腳本不需要了；原生版本的未提交變更保護正是 §8(8) 想解決的問題 |
| B-21 | **原生任務 DAG**：`TaskCreate` / `TaskUpdate` / `TaskList` / `TaskGet` / `TaskStop` / `TaskOutput`，支援 `addBlocks` / `addBlockedBy` / `owner` / `metadata` / 狀態 `pending \| in_progress \| completed \| deleted` | §7 的 `task_state.dag` 可交給原生工具，`state.json` 縮減為純治理狀態 |
| B-22 | **原生排程**：`CronCreate`（5 欄位 cron、`recurring`、`durable` → `.claude/scheduled_tasks.json` 跨 session 存活、**7 天後自動過期**）、`CronList`、`CronDelete`；`ScheduleWakeup`（**`delaySeconds` 被夾在 [60, 3600]**，含 `wasClamped` 回報） | §4.5.5 部分可用原生。但 `ScheduleWakeup` 上限 1 小時，**單次無法撐過 5 小時視窗** —— 若誤以為可以，系統會提早 4 小時醒來 |
| B-23 | **`Monitor` 工具**：以 shell 命令或 WebSocket 持續監看，每行 stdout 為一事件，`persistent` 可存活整個 session | 遙測攝取的另一條路徑，可能免除獨立輪詢行程 |
| B-24 | **完整 hook 事件集**：`PreToolUse`、`PostToolUse`、`PreCompact`、`PostCompact`、`SessionStart`、`SessionEnd`、`Stop`、`SubagentStop`、`Notification`、`UserPromptSubmit` | 使 §15.3 的「hook 為主、Daemon 為輔」架構成為可能 —— 治理閘門放在 `PreToolUse` 比管理行程可靠得多 |
| B-25 | 其他相關環境變數：`CLAUDE_CODE_RATE_LIMIT_TIER`、`CLAUDE_CODE_IDLE_TOKEN_THRESHOLD`、`CLAUDE_CODE_TOTAL_TOKENS_REMINDER_BUDGET`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`、`CLAUDE_CODE_ENABLE_TOKEN_USAGE_ATTACHMENT` | 可能提供更直接的治理槓桿，值得逐一試驗（屬**內部**，需驗證） |

### B.3 仍待人工確認（本次無法核實）

| # | 項目 | 建議做法 |
| :-- | :---- | :---- |
| 1 | 使用條款對長時間無人看管自動化的規定 | 閱讀條款；必要時聯繫 Anthropic。**這是唯一可能讓專案作廢的風險項** |
| 2 | 帳號是否已啟用付費超額、月度支出上限為何 | 執行 `/usage`、`/usage-credits` 並檢視帳號設定 |
| 3 | 續接長對話的實際額度成本 | 依 §11.3 實測，這是無法從程式碼推導的數字 |
| 4 | 提示快取 TTL、模型定價 | 查官方文件（下方連結） |
| 5 | 各方案實際可見的額度分軌項目 | 在目標帳號上執行 `/usage` 並記錄 |

### B.4 文件入口（已更新）

原清單中的 `docs.anthropic.com/en/docs/claude-code/...` 路徑已過期。核實發現官方 README 現指向：

- **Claude Code 文件**：`https://code.claude.com/docs/en/overview`
- **資料使用政策**：`https://code.claude.com/docs/en/data-usage`
- **Claude Code 首頁**：`https://claude.com/product/claude-code`
- **商業使用條款**：`https://www.anthropic.com/legal/commercial-terms`
- **Claude API 文件**：`https://docs.claude.com/en/api/overview`
- **問題回報**：`https://github.com/anthropics/claude-code/issues`

---

*文件結束。*

*v2.1 修訂原則：能核實的就核實並註明來源與版本；不能核實的就明說不能，不用推測填空。已內建的能力優先採用，自建範圍壓到最小。所有控制迴路必須可離線模擬與斷言，所有失效路徑往保守方向收斂。*
