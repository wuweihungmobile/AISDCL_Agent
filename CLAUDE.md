# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **🔴 回覆語言**：本 workspace 下所有對話回覆**必須使用繁體中文**（專有名詞如 AISDLC、SDD、API、Docker、pytest 保持原文）。兩個子專案的 CLAUDE.md 皆以此為 override 級規範，絕不可用英文／簡體／日韓文回覆。

---

## 雙專案 monorepo

monorepo 根目錄（`AISDCL_Agent/`，各機器 checkout 路徑不同）＝**三個獨立子專案（第三個 AgentConsole 自 2026-10-15 起）＋ 一層根整合層**（根 `docs/`，承載兩者深度整合的迭代計畫，見〈三條改進軌道〉，勿與子專案內部的改進系列混淆）。

| 子目錄 | 性質 | 權威指引 |
|--------|------|---------|
| [AutoClaude/](AutoClaude/) | Python 3.11+ 應用程式 — Claude Code 多步驟 Playbook 自動執行引擎（微核心 + Plugin 體系 + DAL 三後端） | [AutoClaude/CLAUDE.md](AutoClaude/CLAUDE.md) |
| [AISDLC_SDD/](AISDLC_SDD/) | 規格先行（Spec-First）SDLC 框架 — Markdown 模板／Agent／Workflow + FSM runtime（Python）+ TLA+ 形式化驗證 | [AISDLC_SDD/CLAUDE.md](AISDLC_SDD/CLAUDE.md) |
| [AgentConsole/](AgentConsole/) | Agent Console UI（2026-10-15 起，落地 `docs/01_requirements/Agent_ConsoleUI_PRD.md`）— Next.js 16 前端 ＋ Spring Boot 4.1／Java 21 後端 ＋ FastAPI Engine Bridge（包 AutoClaude 與 AISDLC_SDD 兩引擎）＋ Docker 全棧（PG18 備援／pgBackRest） | [AgentConsole/CLAUDE.md](AgentConsole/CLAUDE.md) |

🔴 **進入任一子專案前的第一動作＝先讀該子專案的 `CLAUDE.md`**。兩份皆宣告其指令 OVERRIDE Claude Code 預設行為，內含大量「違反即停機」禁令（尤其 AISDLC_SDD 的 Rule 9 自動化閉環防護）。本根檔只負責導航與跨專案鐵律，不重複子專案細則。

### 路徑陷阱

- 子專案 CLAUDE.md 內的相對路徑**相對於該子專案目錄**，不是相對於 monorepo 根；AISDLC_SDD 的 CLAUDE.md 把根稱為 `d:/CursorProject/AISDLC_SDD/`，實際對應本 repo 的 `AISDLC_SDD/`。
- 跑指令前讓工作目錄落在正確子專案——但 **Windows 側禁用裸 `cd`**（鐵律二）：改絕對路徑，或 `Push-Location <絕對路徑>` … `Pop-Location` 在**同一次呼叫內**成對。
- 🔴 **AISDLC_SDD 數十個版本目錄中只有 LATEST 可原地改**（掌舵者裁決）：`AISDLC_SDD_v0.01`（ci-gate 凍結基線）與其後到 LATEST 之間的中間歷史版一律**不可原地改**（ci-gate 只測「凍結基線 + LATEST」兩軌）。**LATEST 是哪一版一律現查** `python AISDLC_SDD/scripts/sdd_version.py`（本檔刻意不寫版號）。Copy-on-Evolve（`AISDLC_SDD/scripts/copy_on_evolve.sh`）**只**在需要保留可回歸對照快照時開新版，不是每次改動都開新版。

### 🔴 根層模組落點（掌舵者 2026-10-19 指令：新模組不得到處散落）

- SSOT＝[docs/02_architecture/Root_Layout_and_Module_Placement.md](docs/02_architecture/Root_Layout_and_Module_Placement.md)（全 repo 目錄地圖、落點表、既有模組登記表、新模組檢查表）；本節只導航，不複寫規則。
- 根層新模組一律：函式庫成套件 `tools/lib/<module>/`（兩支以上函式庫檔或已排定後續階段者，第一天就成套件）、指令入口薄殼 `tools/<module>.py`、探針 `tools/probe/<module>_*.py`、測試 `tools/tests/test_<module>_*.py`、執行期協定資料 `docs/06_quality/<Module>_Protocol/`、帳本 `docs/06_quality/<Module>_*_Ledger.md`、規格依編號制（PRD→01、TCS→03/contracts、SOP→05、審查／RTM→06）。
- PRD §9 元件表**必附模組落點表**（照 SSOT §2 填）；落點對不上就先改 SSOT（含 WHY）再落檔。compat-ci `paths`、`non_evolvable_globs`、CI paths 覆蓋鎖在同一個 commit 收齊。
- 子專案內的模組不往根層放（AutoClaude 走〈新增 Plugin 的 SOP〉、AISDLC_SDD 走 Rule 2、AgentConsole 走其 Architecture.md）；根層只放跨專案治理工具。
- 首例：SelfImproving 於 2026-10-19 自 `tools/lib/si_*.py` 搬成 `tools/lib/selfimproving/`（入口 `tools/selfimproving.py` 不變）。

---

## 🔴 三條改進軌道（動工前先用本表對齊「本輪在哪一柱（A/B/C）、下一份檔名」；系列休眠時「下一份」欄無義務）

| 軌道 | 計畫文件（驅動器） | 性質 / scope | 下一份 |
|------|------------------|-------------|--------|
| **① 整合迭代**（範本唯一驅動器） | 根層 [docs/04_planning/AutoSDD_improving_NN.md](docs/04_planning/) | 三柱對齊北極星：**A 軌**＝雙向協作橋接（SDD→Playbook）；**B 軌**＝手腳框架 dogfooding v0.0X 並回流缺陷；**C 軌**＝指揮官 AutoClaude 自身能力。由 [docs/04_planning/AutoSDD_Iteration_Prompt_Template.md](docs/04_planning/AutoSDD_Iteration_Prompt_Template.md) 驅動，每輪四件套（improving_NN + ZeroTrust_Audit_NN + Defect_Log 累積 + 框架改進落 `v0.0(X+1)/`） | `docs/04_planning/` 現存最大號＋1（動工前以 `ls` 實查；本欄不快照號次——快照必 stale）；系列休眠時本欄無義務，先查範本〈🏁〉T1～T4 |
| **② 框架內部 RFC**（AISDLC_SDD 自身演進） | `AISDLC_SDD/AISDLC_SDD_v0.01/build/planning/active/SDD_improving_Automation_NN.md` | ①B 軌缺陷回流路徑之一；迭代的**下游帳本，不是驅動器** | 隨缺陷回流產生（非定期遞增） |
| **③ AutoClaude 內部能力**（＝① 的 **C 軌工作流帳本**） | `AutoClaude/docs/04_planning/AutoClaude_Improving_0NN.md` + `SD_Improving_NN.md` | 2026-06-15 起納入①範本 C 軌統籌驅動；本欄檔案為 C 軌工作流帳本（沿用 AutoClaude 自身 docs/ 編號與 G0~G6 Gate） | 以 `AutoClaude/docs/04_planning/` 現存最大號實查 |
| **（附）跨平台整合輪 R 系列**（帳本驅動，不屬 ①②③ 任一計畫書） | 交棒書 `docs/04_planning/R<N>_HANDOFF.md` ＋ 證據檔 `docs/06_quality/CrossPlatform_R<N>_*.md`；驅動器＝ [docs/06_quality/AutoSDD_Defect_Log.md](docs/06_quality/) 未結列與 [docs/04_planning/TechDebt_Paydown_Cycle_Prompt.md](docs/04_planning/TechDebt_Paydown_Cycle_Prompt.md) | 跨平台／護欄層的掃描—修復—結案輪（本 repo 實際運轉的主線）；輪號獨立遞增。DEF-200-172 ③ 補列：此前三軌表未收它，讀者無從把 `CrossPlatform_R*` 對上任何一軌 | `python tools/check_handoff_carriers.py` 首行 `[census] 當前輪＝R<N>`（檔名鐘 `current_round()`）＋1；交棒書非每輪必有，`R*_HANDOFF.md` 最大號只作參考（**數字排序**；`Sort-Object Name` 會把 R124 排在 R90 前）；R 系列同樣只由事件驅動（帳本未結列／五問 S1～S6），不是休眠的後門 |

**鐵律**：
- 要「推進整合／開新一輪迭代」→ **走軌道①**：複製範本、續 `AutoSDD_improving_NN`。**絕不**把 `SDD_improving_Automation_NN`（軌道②）當迭代計畫。 🔴 軌道① 系列可**休眠**（2026-10-10 掌舵者授權主控代決、非明示追認，掌舵者可隨時以 T1 推翻；improving_114 終輪）：開輪前先看範本〈🏁 終止條件・休眠・再開〉的 T1～T4 有無成立，都不成立就不開輪、不產四件套，直接做產品工作。
- 軌道② 只在 ①B 軌發現框架缺陷時作回流 RFC 帳本；缺陷先入根層累積帳本 [docs/06_quality/AutoSDD_Defect_Log.md](docs/06_quality/)。
- 軌道③ 由①範本 C 軌統籌；三柱同源不代表可混指，動工前先對齊本表。
- 三軌的 `docs/` 各自獨立編號（01~08）：軌道① 用**根層** `docs/`、軌道②③ 用各**子專案**的 `docs/`（見〈路徑陷阱〉）。

---

## 兩專案共通的工程紀律

1. **繁體中文回覆**（見頂部）。
2. **開發-編譯-測試循環（強制）**：每完成一支程式立即編譯＋跑單元測試，**絕不累積開發**；編譯／測試失敗立即停下修復，禁止跳過或註解掉失敗測試。
3. **文檔目錄編號制**：產出文件寫入 `docs/0[1-8]_*/`（01_requirements ～ 08_deployment）對應子目錄，不可亂放。
4. **規格先行**：寫程式前先有規格／通過閘門（AISDLC_SDD 的 SCG-0~6；AutoClaude 的 G0~G6 Gate）。
5. 🔴 **修復不留後遺症**（掌舵者 2026-10-19 直接指令，原文：「任何修復BUGS或架構修改, 請都以確實不會留後遺症的方式修復, 請嚴密記住!」）：修法順序＝**消除成因 ＞ 型別／結構層正解 ＞ 有文件依據的明確決策**（寫進規格或架構文件、他機可重現）**＞ 壓制**（只在成因確定是誤報且附 WHY，並當成設計決策記錄）。交卷前三問，任一答「是」＝未修完：這個修法在另一台機器／另一個人身上會不會回來？有沒有任何文件、座標、凍結 digest、設定因此變得不一致？有沒有留下「之後再看」？架構變更的連動面（規格、TCS、帳本、CI paths、落點表、CLAUDE.md）**同一個 commit 收齊**，不分批留尾巴；框架層缺口要立案修、不只登記。
6. 🔴 **系統檔與專案外檔案不經掌舵者同意不刪不改**（掌舵者 2026-12-10：「除非我請你去查或我同意刪除」；機械物＝`block_destructive_git.py` 的系統檔保護，TCS-SystemFileGuard）。

> hook 射程結論：根 session 生效的守衛見下方〈機械守衛總表〉；`enforce_docs_path.py`／`loc_budget_check.py`／`check_lang.py`／`claude_md_freshness.py` 四支僅 AutoClaude 子專案 session 生效，在根 session 一行都不會跑。

### 🔴 派工模型與凍結常態規則（掌舵者 2026-10-20 直接指令，sid `d6dfce97-92bd-4d34-b7d3-73cf5feaa23d` line 13）

- **🔴 沒有主 Agent 在，不准任何代理自己跑（掌舵者 2026-12-29 直接指令，sid `bcf0c677-ff2e-4a9c-9762-b20ee518545f`，原文「沒有主Agent在, 請不要讓Subagent續跑, 這是嚴重的BUG」；PRD v2.1 §4.5.17、ADR-XPLAT-004 §2.27）**：任何排程／hook／背景程式不得自己起 `claude -p` 或會起 claude 的引擎（單一門＝`tools/lib/unattended_authz.py::headless_autostart_refusal`，新站點漏接 ⇒ `tools/tests/test_headless_autostart_gate.py` 紅）；人關掉的視窗任何自動路徑都不得再啟動或替它接班（單一判準＝`tools/lib/sessionctl/lost_window.py::human_closed`）；原主視窗還活著才准自動開下一個，唯一例外＝剛當掉的接回。**掌舵者的標準用法＝週額度用完就關窗、重置後自己開新視窗**：開場簡報會寫上次停在哪，主控第一個動作＝讀停工紀錄、重驗、`handoff --ack`、接著做，不要求掌舵者重貼背景。本條取代本檔其他段落中「視窗不在仍自動續跑」的說法。
- **主控職責（掌舵者 2026-11-18 直接指令，sid `89c354d9-be79-44b2-9446-c57f4ce051e2`，原文「切記，你是負責全盤的舵手，掌控全局，負責目標與任務的成敗，請專業下精準的Prompt派專職專業的SubAgent進行作業, 請專業下精準的Prompt, 讓專職專業的Agent了解全貌很重要, 這才是品質的基石, 你的責任」）**：主控＝舵手，對目標與任務成敗負全責；非瑣碎工作派專職子代理（Architect／SA／SD／QA，需要時四方齊出），主控自己只做判斷、派工、親驗。每份任務書必含：①**全貌**（掌舵者目標原話、已查證事實與座標、本棒在流程中的位置與上下游）；②**專職範圍**（要做什麼、不准碰什麼、鎖持有面，見鐵律七）；③**交卷標準**（逐項通過判準、當回合真跑輸出、修復不留後遺症三問）；④模型（見下條）。任務書寫不出全貌＝主控自己還沒想清楚，先查證再派。**每個功能都要附端到端（E2E）測試案例、不得遺漏**（掌舵者同日指令「請將所有功能都寫好完整的E To E測試案例,不要遺漏任何一個!」；真行程／真排程／真 `claude -p` 子行程／真逐字稿重放才算，單元測試不算）；帳本〔OI-20261120-016〕「fixed 但帶待真機尾巴」、AutoClaude 自己驗不完的項目算未完成（同日原文「若AutoClaude沒有辦法執行完任務, 應算BUG」）。

- **模型角色**：主控＝互動視窗啟動時選的模型（掌舵者原文「Fable當用則用」；型號版號會隨 Claude Code 預設變動——2.1.321 起 Fable 預設改指 5.2——本檔不寫版號，現查 statusLine 末段；額度分軌以家族字比對、不綁版號，`.claude/hooks/context_budget_guard.py::model_family`；OBS-SI-375）；**子代理預設 Sonnet；主控可依任務判斷改用 Opus（架構、安全審查、疑難根因）或 Haiku（機械查找清點）**（掌舵者 2026-10-20 原文「請派Subagent時, 使用Sonnet 5！」，2026-11-11 與 2026-11-13 兩次再指令改為「請派Subagent時, 使用Sonnet 5.5 or Opus 5.5 or Haiku 5.5(你判斷使用哪種適當)」；選用準則：Haiku＝機械查找清點、Sonnet＝實作／測試／規格／QA 鏡〔預設〕、Opus＝架構／安全審查／疑難根因，主控自己只做判斷、派工、親驗）。機械物＝`.claude/settings.json` 的 `env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet`（Claude Code 官方環境變數，**不設** `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`；官方優先序＝呼叫明寫的 `model` ＞ agent frontmatter ＞ `CLAUDE_CODE_SUBAGENT_MODEL` ＞ 主對話模型，故未明寫 `model` 的 Agent 呼叫落 Sonnet、需要別的模型時呼叫處明寫即可覆蓋，掌舵者不必每輪重述；無人喚醒窗口另由 `env.shared` 的 `AUTOSDD_MODEL_SUBAGENT` 經 `tools/lib/model_roles.py` 注入同一變數，要換模型改這兩處；**無人喚醒窗口的主控＝Sonnet**（掌舵者 2026-10-31 裁決，`env.shared` `AUTOSDD_MODEL_HELMSMAN=sonnet`；ADR-XPLAT-004 §7 第 9 項；2026-12-29 起無人窗口預設不啟動，PRD §4.5.17），互動視窗主控不受影響）。主控派工時一律**明寫 `model`**（預設 `sonnet`；依上列準則改 `opus`／`haiku`）作第二道（官方文件對 `inherit` 值與逐次參數的優先序有爭議紀錄，不賭）；掌舵者明示某一棒要用哪個模型時從其指示。🔴 **不用 `subagent_type: fork`**：fork 一律跑主控模型、`model` 覆寫被忽略（Agent 工具說明逐字；OBS-SI-293），要續棒用 SendMessage、要給上下文就寫進任務書。🔴 **派工一律 `subagent_type: autosdd-specialist`**（`.claude/agents/autosdd-specialist.md`：`omitClaudeMd: true`，開場不載入本檔、只帶子代理必要規則；內建 general-purpose 會載入整份根 CLAUDE.md，開場約 9 萬 token，2026-12-09 四支代理因此 3～16 分鐘就撞上下文線被停，OI-20261210-001；官方前置欄位，Claude Code ≥2.1.271）；Explore 等內建唯讀代理本來就不載本檔，可照用。
- **外部模型先問路由（OI-20261230-013；PRD §4.8）**：派實作／清點／文件／測試件給子代理前，照下列四條（任務書開頭要有 `task_type`／`size`／`allow`／`verify`）。
  1. 先問 `python tools/external_agent.py route --brief <任務書>`：給外部候選就 `run`（單件）或 `queue add`＋背景 `queue run`；回 `use_claude`／`refused` 才派 Claude 子代理。
  2. 預設 MiniMax M3.x，**不自動用 M4**（要用須明寫全名）。
  3. 外部成果要覆驗**加 Claude 複審**才能合入：`review --pass` 印出的兩行尾行，一件一個提交貼上；之後才在主機跑測試。
  4. 主控視窗要開著，佇列才會跑；`queue run` 結束叫醒你時，第一件事是重掛它，再複審。
- **子代理上下文規則（OI-20261217-017，掌舵者原話「模型有1百萬, 你每次20萬就有Reset…提升至最嚴重」）**：子代理上下文規則依專職代理本文（檢查點制）；任務書不寫上下文停手數字。上下文大小本身不是停手理由；watch 事件 `rent`＝只叫醒不停（預設讓它做完），`budget`＝硬線（TaskStop＋派新代理接 WIP）。數字一律現查 `python tools/lib/quota_policy.py --print-env-example`，本檔不寫死。
- **凍結常態規則**（原文「若SelfImproving.prd各方驗證都沒問題, 即可凍結實作! ==> 改成常態規則」；此前兩輪是逐輪預先核准）：SDD 流程（BRIDGE §8）的 `spec-frozen` 人工閘，在「該階段 SCG／QA 獨立審查 PASS，且主控親驗（指令 rc 真跑）無 P1／P2 未結」時由主控代執行，`--approver` 填 `掌舵者（常態規則 2026-10-20，sid d6dfce97-92bd-4d34-b7d3-73cf5feaa23d line 13；主控執行）`、`--reason` 引該審查報告座標與親驗摘要；掌舵者可隨時以 T1 推翻或要求回問；範圍＝整個 SDD 流程（三個子專案），掌舵者 2026-10-26 以互動選項確認（OBS-SI-240）。**不適用**（仍只准人解）：ESCALATION／ESCALATION_FINAL 的恢復（R-9.5、禁令 6）、守衛面准入、SelfImproving 的 K=1 PROP 決定（DEC 只認掌舵者真人發言）。
- **收尾常態規則（不得散文交棒）**（掌舵者 2026-10-31 直接指令，sid `655d9777-cfd0-4478-b2b3-b8245313b24c` line 12，原文「以上若需要我決策或沒有標註到，請依照最佳化, 最理想, 最適當的解決方案(不需要顧慮成本)，我授權幫我決策, 若真需要我決定, 請以最簡單的解釋, 讓我互動選項決策」；立案事故 2026-11-01 02:18 同 sid line 8657：主控把刪三份多餘稽核檔的決定與 V2 真機目視寫成「人工決定」就結束回合——額度 02:00 已重置、六小時零中斷事件、哨兵巡邏 rc 0 但無撞線可續，整套續航架構把「主控結束回合」當成「沒事可做」，閒置到掌舵者 08:20 回來（line 8687）；續航協定只守撞額度／壓縮／session 死亡三類停，「主控自認做完、決定還掛在人身上」是第四類）：回合結束時凡有待掌舵者的決定或動作，主控只有兩條路——可代決者依最適方案代決並把 WHY 寫進帳本或 commit；真需要掌舵者者，在**同一回合**用 AskUserQuestion 給互動選項（最簡單解釋、建議選項排第一）。兩者皆無而結束回合＝未完成。**有背景代理在飛時不用 AskUserQuestion**（會讓回合不結束、代理交卷通知與 watch 叫醒全部排隊，2026-11-20 sid `4a45bc75-afdb-4e86-82de-be508230e99b` 卡 418.9 分鐘、DEF-200-690）：一律代決並把 WHY 寫進帳本或 commit；真屬兩類人決者先 TaskStop 在飛代理或等交卷再問（機械物＝`sessionctl_guard.py` 的 AskUserQuestion 閘與 `check_pending_handoff.py` 的在飛改推代決，見機械守衛總表）。**第五類停＝額度自願停工**（2026-11-16 事故，sid `798a7bf1-a991-4a08-8ab8-d0736296f823`：短窗 98%、未撞線就停工並請掌舵者回舊視窗說繼續，reset 後閒置 294 分、醒來冷寫 18.8 萬 token）：因額度要停時先跑 `python tools/sessionctl.py park` 並把排程憑證貼進回覆，不得叫人回舊視窗接手（流程見〈換 session 的 SOP〉；機械物＝`sessionctl_guard.py` 的 Stop 分支，ADR-XPLAT-004 §2.17）。**第六類停＝半路停工**（2026-11-17 事故，sid `16496139-2bf1-43a1-bb3d-5b6650fa8273`：主控收完子代理交卷、親驗通過後寫「現查額度後派下一棒」就結束回合，沒有任何背景工作會叫醒它、工作樹有未提交檔，閒置約 6.8 小時、醒來整份重寫約 20 萬 token；掌舵者原話「請繼續完成任務! 應該又浪費Token了, 請改善這個問題!」）：說了接下來要做事就當回合做；真要停就先封存＋`--spawn`／`park`，或同回合 AskUserQuestion；**封存本身不是叫醒源**（2026-12-06 sid `75c537aa-b413-491b-87eb-44a998fdaf65` 封存後結束回合、舊視窗閒置 176 分，DEF-200-703）：封存後結束回合由 Stop 備援代為開新視窗，只等掌舵者、沒有自主工作者須 `park --done --why`。機械物＝`check_pending_handoff.py` 的半路停工判準（判準住 `tools/lib/sessionctl/midwork.py`，見機械守衛總表）。**第七類停＝自認完成、積壓在、額度足**（2026-12-07 事故，sid `8636385a-a6eb-4e2f-a230-3cad8f3f1cfb`：收尾列出「還沒結的」、判決 CONTINUE，7 次 keepwarm ping 閒置約 6 小時；掌舵者原話「請問目前是否還有再進行任務, 若沒有就是嚴重BUG」）：可自主積壓的權威＝OIR `work` 類（`python tools/openitems.py backlog`）；判決 CONTINUE 且積壓在時，主控做下一件，不可做者逐項 `snooze` 或 `convert --kind human --human-reason <列舉>`，掌舵者明示停才 `park --done --why … --human-stop "<sid> L<行>"`（有積壓時無此旗標會被拒）。機械物＝`sessionctl_guard.py` Stop 的第七類停閘（判準單一家 `tools/lib/sessionctl/idlework.py`，取代保溫閘那一則；防迴圈每回合 1、同項 3、每 session 10、真人提示歸零；無人窗口 no-op）與 keepwarm／watch 的 `work` 判決（ADR-XPLAT-004 §2.22、PRD v2.1.36 §4.5.13）。唯一例外＝只能由掌舵者親打的 K=1 決定（DEC 只認真人發言，AskUserQuestion 不是載體），句內寫明「須掌舵者親打」。機械物＝`check_pending_handoff.py`（Stop；見機械守衛總表：推回主控一次、第二次 Stop 放行、`AUTOSDD_UNATTENDED` 下 no-op）；撞額度／API 中斷時，視窗還開著由 harness auto-continuation 續跑（同場 20:33 撞 5 小時窗、21:00 自動續跑實證）；視窗關了就等人重開（PRD §4.5.17），兩者是不同的停。**收尾格式**（掌舵者 2026-11-01 再指令，同 sid，原文「每輪結束後, 請回答該回答的問題與言簡意賅的總結!」；起因＝RELEASE 完整報告之後、context 壓縮續跑只補了一句 CI 結果就結束回合，掌舵者看到的最後一則像停在半路）：每輪最後一則回覆必須自成一體——先逐項回答本輪掌舵者問的問題，再給言簡意賅的總結（做了什麼、commit／push／CI 狀態、有無未結）；事後才到的結果（CI、背景任務、子代理回報）一律併進完整收尾重寫，不得單獨一句話成為最後一則。

---

## 🔴 機械守衛總表（根 session；SSOT＝`.claude/settings.json`，總表一律現查）

| Hook | 事件／matcher | 作用 | 逃生口 |
|------|--------------|------|--------|
| `sdd_hook_router.py` | SessionStart；PreToolUse（Write／Edit／Read／Bash／PowerShell／NotebookEdit／Task／Agent／Workflow）；PostToolUse（Write／Edit／Read／Bash／PowerShell／NotebookEdit） | SDD 治理橋接：`SDD_ACTIVE_VERSION` 未設＝休眠 no-op。整合輪 116 G-116-17／DEF-200-551：兩格皆已納入 PowerShell（PostToolUse `d75a38a0`；PreToolUse 於 2026-10-18 收尾補齊——首次 Edit 被 auto mode 分類器拒，次日新 session 同一 Edit 放行，見〈權限姿態〉）。此前根 session 的 PowerShell 呼叫既不受阻塞態守門也不入 SDD 帳本；LATEST 自身的 settings 早已含它；真機驗收證據在帳本列與 liveness 註冊下限表 | `SDD_ROUTER_QUIET=1` 靜音 |
| `block_bash_on_windows.py` | PreToolUse／Bash | Windows 上禁用 Bash 工具（鐵律一）；非 Windows 一律 exit 0 | 無（掌舵者直接指令） |
| `lint_powershell_command.py` | PreToolUse／PowerShell | 擋「上游原生指令 × 提前結束的管線（`Select-Object`／`select` 的 `-First`／`-Index`）或原生消費者 × 之後讀 `$LASTEXITCODE`」（DEF-200-481 精準化：裸原生指令會重設 rc、函式／別名定義時停用重設；非截斷 cmdlet 消費者不再被擋；真機答案表＝`tools/lib/rc_after_pipe_real.py`；DEF-200-483 補洞：元素頭先剝賦值前綴、左段只取最近未閉合括號之後——`$o = git …`／`$(…)`／`(…)` 包住的上游一樣擋，已閉合分組 `(git x) | select -First 1` 放行；DEF-200-484 封閉左值族：型別標註／`${}`／逗號列／成員／索引賦值一樣剝、`${LASTEXITCODE}`／`$global:` 讀法與模組限定 `Select-Object` 一樣認、括號／`$( )` 內的裸原生視為重設 rc）、行首裸 `cd`／`Set-Location`（不論帶絕對／相對路徑或不帶參數；`Push-Location`／`Pop-Location` 不在此列）、裸 `bash` + `.sh`（鐵律一、二）、`git <子指令> --help`／`git help <子指令>`（會開瀏覽器；改 `-h`） | 行尾 `# ps-lint-ok: <WHY>`（獨立註解行無效） |
| `block_destructive_git.py` | PreToolUse／Bash、PowerShell、Write、Edit、NotebookEdit | 毀滅性 git 形態阻斷（鐵律五）＋等待壞形態 `waitform_hits()`（鐵律六）＋治理檔禁寫（PRD §15.5 紅線 10：`AUTOSDD_UNATTENDED` 下保護面唯讀）＋系統檔與專案外檔案保護（TCS-SystemFileGuard：判準住 `tools/lib/system_file_guard/`） | `AUTOSDD_SYSFILE_GUARD_OFF`／行內 `# sysfile-ok: <掌舵者同意座標>`（無人窗口無效）；`AUTOSDD_GIT_GUARD_OFF`（模型碰不到，須在啟動 claude 前設）；`AUTOSDD_GOVWRITE_GUARD_OFF`（治理面唯讀專屬，與 git 族開關互不相通）；行內 `# git-guard-ok: <理由>`／`# waitform-ok: <WHY>`（`AUTOSDD_UNATTENDED` 有設時行內豁免無效） |
| `context_budget_guard.py` | SessionStart（清哨兵閂鎖＋真實水位簡報；武裝延後到 PostToolUse 累積夠工作量）；PostToolUse（Read／Task／Grep／Glob／WebFetch／WebSearch／Bash／PowerShell：水位出聲）；PreToolUse（Task／WebFetch／WebSearch／Agent／Workflow：高水位**真的擋下**展開型工具） | context 三段式水位的機械物（見下節）；SessionStart 簡報末段另帶自我精進 `si status` 摘要（`tools/lib/session_brief.py::si_status_line`，唯讀、≤0.5 s、只出聲不開迴圈；有啟動事件時由主控依 Operations SOP〈啟動條件〉`run-open`；掌舵者 2026-10-26 問題 3「如何自動啟動」）；**PreToolUse** matcher 刻意不含 Read／Edit／PowerShell——收斂本身需要它們；額度 halt 帶的 PostToolUse 只提醒一次（非錯誤樣式），Agent／Task 帶 `model` 時依目標模型判額度軸；PostToolUse 另在換 session 條件（上下文達硬線 HARD、或壓縮次數 R2；R1 25 萬與 R3 已於 R216 退役）成立時出聲一次並產交接包機械層（`switch_advice`→`tools/lib/sessionctl/handoff.py::advise_once`，見〈換 session 的 SOP〉；`AUTOSDD_SESSION_SWITCH_MODE=off` 不出聲） | `AUTOSDD_CONTEXT_GUARD_OFF`（context 阻斷）／`AUTOSDD_SENTINEL_OFF`（額度哨兵）——**刻意兩個開關**，關掉的是不同的東西 |
| `check_claim_provenance.py` | Stop | 鐵律四的機械物：量化判決宣稱（`N passed`／`rc=N`…）必須在本場自己的 tool_result 出現過；**只出聲、永不阻斷**；轉述別包交件標 `[他包回報]` | `AUTOSDD_CLAIM_GUARD_OFF`；`AUTOSDD_UNATTENDED` 有設時詞表縮到只認方括號標記 |
| `check_pending_handoff.py` | Stop | 〈收尾常態規則〉的機械物：最後一則回覆把決定／待辦留給掌舵者（交棒詞表；引號內、緊鄰否定、權限核准、K=1 親打、已述互動選項者不算）而本回合沒有 AskUserQuestion ⇒ `decision:block` 推回主控一次（第二次 Stop 放行＝每回合至多一個額外回合；這是 Stop 守衛裡唯一會阻斷的一支，因為它治的是「工作沒做完」而非「話講太滿」）；`AUTOSDD_UNATTENDED` 下 no-op；**另判「半路停工」**（第六類停）：最後一則回覆自述「接下來還要做事」（進行式詞表，引號內、緊鄰否定、他人負責〔掌舵者／新 session…〕、假設句、已含合法換手標記〔`handoff --spawn`、`park`、已交棒；封存本身不算——它不產生叫醒源〕者不算；已封存而本次 Stop 備援會代為開窗〔`sealhandover.will_launch`〕者亦不推回，DEF-200-703）∧ Stop payload 的 `background_tasks` 欄位存在且沒有任何 running 項（欄位缺席＝舊 harness 不判）∧ 狀態佐證（本回合做過非唯讀工具，或 `git status` 髒）⇒ 同樣推回一次；判準住 `tools/lib/sessionctl/midwork.py`，普查 `python tools/probe/handoff_census.py --midwork`；**有背景代理在飛時推回文字改為「代決＋WHY 入帳」、不再指路 AskUserQuestion**（判準單一家＝`tools/lib/sessionctl/askgate.py::inflight_agents`，與 `sessionctl_guard.py` 的 AskUserQuestion 閘同一 commit；ADR-XPLAT-004 §2.21 D2、DEF-200-690；無在飛代理時文字不變）；逐字稿讀不到一律 fail-open；真實面普查 214 回合命中 14（2026-11-16 補「你」字系列後；「請你」「等你」造成 3 回合假紅故不收；重跑 `tools/probe/handoff_census.py`） | `AUTOSDD_HANDOFF_GUARD_OFF`；句內寫明「須掌舵者親打」（K=1 DEC） |
| `session_end_marker.py` | SessionStart；SessionEnd | 落「這一代起訖」紀錄（`trace_dir()/lost_window/<sid>.marker.json`），讓哨兵分得出人關的與意外中斷；人關的（含 `sessionctl stop`）任何自動路徑不得再啟動（PRD §4.5.16、§4.5.17）；`claude -p` 不記；缺起訖紀錄的 session 不自動接回；恆 exit 0、不出聲 | 無（只寫紀錄；接回本身由 `AUTOSDD_SESSION_SWITCH_MODE`／`AUTOSDD_RESUME_OFF` 控制） |
| `check_ps1_encoding.py` | PostToolUse／Write、Edit | `.ps1` 寫入當下就地補回 CRLF（橋接自 AutoClaude tools/hooks） | 無 |
| `check_sh_eol.py` | PostToolUse／Write、Edit | `.sh`／`.bash` 行尾守門（非 `.sh`／`.bash` → exit 0；橋接自 AutoClaude tools/hooks） | 無 |
| `precompact_restart_point.py` | PreCompact | 壓縮前把可重啟點任務書骨架寫到磁碟（PRD §4.3；零 token、只讀逐字稿）＋持久痕跡目錄落一行壓縮事件；同 session 距上次壓縮 < 600s 只出聲不阻止；恆 exit 0 | `AUTOSDD_PRECOMPACT_OFF` |
| `sessionctl_guard.py` | Stop；UserPromptSubmit；PreToolUse／SendMessage、Agent、Task、Workflow、PowerShell、Bash | Stop 三閘（每閘至多推回一次，`stop_hook_active` 為真即放行、不寫閂鎖；判準住 `tools/lib/sessionctl/converge.py` 合成）：①**封存閘**——無在飛背景代理 ∧ 主控上下文達硬線 HARD（`AUTOSDD_SWITCH_HARD_CTX_TOKENS`，數字現查；R216 起 R1 退役、不再 25 萬換手；直接量逐字稿，不看 `.advised`）∧ 尚未交棒 ∧ 沒有有效封存（沒有 `.sealed`，或封存戳之後主控做過非唯讀工作；只讀檔答追問不算）⇒ 推回並要求寫主控層後跑 `handoff --finalize`（`--finalize` 即封存：重建機械層、全文真人提示落 `.prompts.md`、通過才寫 `.sealed`）；與短窗額度 park 判準、第七類停（`idlework`，DEF-200-706：判決 CONTINUE ∧ OIR 有可自主 `work` 積壓 ⇒ 推回「做下一件」並**取代**保溫閘那一則，掌舵者明示停〔`park --done --human-stop`〕、額度不許、`ITEM_CAP`／`SESSION_CAP` 達上限時不推）、保溫閘同時成立時合併成一則（次序 封存→hand→bound→park→主載具→第七類停→保溫）；②**冷叫醒閘**（DEF-200-588；E-HD-1／E-CW-1 修）——交接包已封存（`.sealed`）、已 spawn 或已被**別的** session ack（原主人自續跑〔park RESUME／自己 `--ack`〕改記 `.resumed`、封存作廢，不算交棒；ADR-XPLAT-004 §2.19 D7），卻仍有執行中的背景任務 ⇒ 推回並要求 TaskStop（背景任務結束會把已交棒的 session 叫醒、整份上下文重寫；只寫完主控層、未封存者不算，免得叫人砍掉做到一半的代理；只封存、尚未交棒者，`sessionctl.py keepwarm` shell 豁免——它就是要叫醒這個 session 保溫，醒來讀熱快取）；③**監督閘**（`supervise.py`）——有在飛背景子代理卻沒有有效監督憑證（payload `background_tasks` 內有 running 的 `sessionctl.py watch` shell 為主證、心跳新鮮為副證；背景 shell／workflow／monitor 不觸發）⇒ 推回並要求掛 `sessionctl watch`；有效憑證時改出「看管中」`systemMessage`（rc 0、不阻斷；只剩依設計掛著的 `sessionctl watch`／`keepwarm` shell 時 Stop 不出聲，不得出「仍有背景任務在跑…TaskStop」警告語，DEF-200-623）；在飛側冷叫醒閘優先於監督閘；④**保溫閘**（R216；`keepwarm.stop_verdict`）——無任何 running 背景任務 ∧ 非「不掛的情形」（無人窗口／模式非 auto／`AUTOSDD_KEEPWARM_OFF`／已交棒／park 標記有效／上下文低於 `AUTOSDD_KEEPWARM_MIN_CTX_TOKENS`）∧ 保溫帳 `pings < n*` ⇒ 推回一次並要求掛 `sessionctl keepwarm`（保溫點＝主控最後一筆帶 usage 的 assistant 記錄＋`AUTOSDD_KEEPWARM_MINUTES`，現查）。短窗額度的**原始百分比**達準備門檻而本 session 沒有續航憑證（armed 的 park 標記或 `park --done`）⇒ 推回一次並指路 `python tools/sessionctl.py park`（判準 `park.stop_verdict`：只吃短窗軸、不吃攤提／配速床墊高後的帶，量不到 reset 或無人窗口不判；ADR-XPLAT-004 §2.17）。PreToolUse／SendMessage：目標代理快取「熱」放行不出聲、「冷」且上下文超過 `AUTOSDD_RESUME_AGENT_TOKENS` 則互動與無人皆 rc 2 阻斷並要求改派新代理＋短任務書（互動逃生口＝訊息本文寫 `續棒理由：<WHY>`；無人窗口不論冷熱照舊阻斷）。PreToolUse／Agent、Task、Workflow：主控上下文達硬線（不再要求「已出聲」）⇒ rc 2 擋展開型派工（`/compact` 或交接換手後自動放行）；**AS-2 邊界成本換手（C 列；ADR-XPLAT-004 §2.20）**：同一擋點另併判 C 到期（`switchexec.verdict`→`switchplan.decide`）∧ 無在飛代理 ⇒ rc 2，被擋 `tool_input` 原文落 `<包 stem>.dispatch-<n>.json`；Stop 封存推回併入 C 到期；**封存交棒完成閘**（DEF-200-703；ADR-XPLAT-004 §2.20.7；判準住 `sealhandover.py`）：已有效封存 ∧ 未交棒 ∧ 無背景任務／park／hold／K=1 ∧ 封存後無真人提示 ⇒ 在 `stop_hook_active` 短路之前由 detached 行程執行備援 `handoff --spawn --origin stop_fallback`（**不論起點**；hook rc 0、不阻斷；決定 spawn 的那次 Stop 只出 `systemMessage`、略過其他推回；每個不開窗的分支留痕＋原因代號；非 Windows／總開關 `AUTOSDD_SESSION_SWITCH_MODE`＝notify 或 off（`AUTOSDD_SWITCH_BOUNDARY_MODE` 與本閘脫鉤；off 也推回、不得無聲）／前置不過 ⇒ 推回一次並指路手動 `--spawn`／`park --done`，不自動開窗）；封存本身不是叫醒源，只等掌舵者、沒有自主工作 ⇒ `park --done --why`；`AUTOSDD_SWITCH_BOUNDARY_MODE=notify／off`、非 Windows、無人窗口降級為只出聲或不判；解析不到一律放行（fail-open）；Agent／Task 放行時若本 session 沒有新鮮監督心跳，附一行「派工後同一回合掛 `sessionctl watch`」提醒（子代理自己的呼叫、無人窗口、模式 off 不附）。**PreToolUse／PowerShell、Bash＝長前景閘**（R216；`longwait.pretool_verdict`，主控呼叫第一個判斷即放行）：**子代理**（payload 帶 `agent_id`）的前景呼叫、非背景、`timeout` 超過長前景擋線（現查 `longwait.LONG_FG_MS`）⇒ rc 2 並指路 `sessionctl runlong`／`waitfor`（子代理快取壽命 5 分鐘，前景等超過它下一回合整份重寫）；行內 `# keepwarm-ok: <WHY>` 豁免（`AUTOSDD_UNATTENDED` 下無效）；解析不到一律放行。**PreToolUse／AskUserQuestion＝AskUserQuestion 閘**（`askgate.pretool_verdict`；ADR-XPLAT-004 §2.21 D1、DEF-200-690）：主控本人在背景代理在飛（payload `background_tasks` 的 running subagent，缺席退 roster 讀檔）⇒ rc 2，訊息給三條出路（代決入帳／先 TaskStop 或等交卷再問／K=1 親打照舊）並落痕跡 `askgate_block`；無人窗口、模式非 auto、子代理自己的呼叫、解析不到一律放行（理由：AskUserQuestion 讓回合不結束，harness 不交付代理完成通知、watch 也叫不醒，2026-11-20 sid 4a45bc75 卡 418.9 分鐘）。**UserPromptSubmit＝轉送**（`forward.py`，判準零散落於 hook）：已封存且快取已冷的舊視窗收到可轉送的真人提示（`<task-notification>` 等機器注入永不擋；`<pasted_content` 長貼可轉）⇒ 擋下該則、原文逐字落檔（`<包 stem>.forward-*.md`）、補寫 prompts sidecar、`handoff.spawn` 開新 session 帶原文；快取熱則留原地、有 `session_crons`／讀不到／非 Windows／模式非 auto／spawn 失敗一律放行（偏放行，寧可多付快取也不吞輸入）；**已交棒**（已 spawn／已 ack）的舊視窗收到真人提示 ⇒ 告知「本視窗已交棒，請到新視窗」並存原文（M-F3 暴露證據：交棒後 2.7～7.4 分鐘內舊視窗又被打了 4 句；不上鎖）；以 `留：`（全形或半形冒號）開頭的提示一律原文送進本視窗。判準在 `tools/lib/sessionctl/`（`cachestate.py`、`converge.py`、`seal.py`、`supervise.py`、`watch.py`、`forward.py`、`roster.py`、`park.py`），設計全文 ADR-XPLAT-004 §2.13／§2.14／§2.17／§2.18；真機驗證（互動畫面是否顯示 block 理由、真 spawn 新視窗是否讀到轉送檔）仍〔OI-20261120-010〕待掌舵者目視 | `AUTOSDD_SESSIONCTL_GUARD_OFF`（同時關掉全部分支）；`AUTOSDD_PARK_GUARD_OFF`（只關額度停工推回）；`AUTOSDD_KEEPWARM_OFF`（只關保溫閘與 keepwarm 指令）；`AUTOSDD_SESSION_SWITCH_MODE=notify／off`（非 auto 不推回、不轉送）；提示前綴 `留：`（只放行該則轉送） |

文件宣稱 ↔ 註冊實況由 `tools/tests/test_doc_loc_baseline_freshness_r60.py::TestR74RootClaudeMdHookClaimsMatchRegistration` 與 `tools/tests/test_doc_loc_baseline_freshness_r60.py::TestR79EveryRegisteredHookIsNamedInClaudeMd` 雙向＋第三向機械釘住（已註冊未點名、未註冊卻寫成會跑，皆紅）。

### 權限姿態（harness 層，不是 hook；R196 裁決）

- 互動視窗自 Claude Code 2.1.283 起**內建起始模式＝auto**（changelog 原文：2.1.283 先限第三方供應商／關閉遙測者，2.1.284 擴及所有方案與供應商；R197 文件查證）。官方文件（permission-modes#protected-paths）：auto 下寫入 `.claude/**` 等受保護路徑一律交分類器、`permissions.allow` 不能預先放行；分類器不可用時**拒絕而非詢問**。這不是 hook 阻斷——拒絕文字開頭是 `Permission for this action was denied by the Claude Code auto mode classifier`。
- **常態維持 auto**（唯一能無人看管的互動姿態）。要套 `.claude/` 批次（hook／settings）時：Shift+Tab 兩下切到 acceptEdits、在 `.claude` 詢問框選「allow … .claude folder for this session」，套完切回 auto；auto 下被拒一次 ⇒ `/permissions` → Recently denied → 按 `r` 人工核准重試（需 Claude Code ≥ 2.1.307：更早版本 Recently denied 不顯示被拒的 shell 指令，分類器重試時也忽略該處核准；`claude --version` 現查；OBS-SI-285）。**不要**改派子代理或換路徑繞過；子代理成品一律 staged 到 scratchpad 交主控。
- 否決兩案：寫 hook 對 `.claude/hooks/**` 回 allow（守衛層自己改自己，正是分類器 `[Self-Modification]` 要擋的事）；專案 `settings.json` 設 `defaultMode`（改變全隊預設姿態，且設 auto／bypassPermissions 不生效）。本機母體（近 21 天 41 個互動視窗、6,613 次呼叫）的 98 筆 `toolDenialKind`：hook 90／路徑保護 6／分類器 2，分類器 2 筆皆為主控改 `.claude/` 時。
- **mods 會繞過 PreToolUse 守衛**（官方 permissions 文件，OBS-SI-288 查證 2026-10-31）：機器沒有 managed settings、且 session 不是 Team／Enterprise 的 `/login` 憑證時，mod 可核准被 deny 規則或 PreToolUse hook 擋下的呼叫；mods 自 v2.1.287 預設開啟。本機無 managed settings ⇒ **不得安裝任何 mod／plugin**（`~/.claude/plugins/installed_plugins.json` 出現即為再開症狀），`disableAllHooks` 不是防護（會把本 repo 全部守衛一起關掉）。
- **不要在 auto mode 的「首次讀工作目錄外」提示選「No, and block reads outside…」**（OBS-SI-292 查證）：那會把 `permissions.blockReadsOutsideWorkingDirectories=true` 寫進 user settings，之後 Read／Grep／Glob 讀 `~/.autosdd/`、`~/.claude/projects/<slug>/` 一律被拒，且 repo 的 `Read(~/.autosdd/...)` allow 規則依文件字面**不在解除清單**；已設者解法＝移除該鍵，或在 user 層 `additionalDirectories` 加 `~/.autosdd` 與 `~/.claude/projects/<slug>`（repo 層不算）。

### 守衛面准入（R197 裁決：量、不挖）

- 守衛面＝`.claude/hooks/**`、`.claude/settings*.json`（含 permissions.allow）、`tools/lib/{session_brief,quota_messages,harness_feed,quota_gate,quota_halt_marker,quota_pace_floor,quota_policy,quota_rush,quota_stability,sentinel_lifecycle,transcript_activity}.py`、`tools/session_resume_planner.py`、`tools/lib/sessionctl/**`（2026-11-14 起；續跑選路與過期判準自 planner 搬入）。**新增任何一行守衛碼或鎖的前提＝暴露證據**（`docs/06_quality/FiveQuestion_Audit_Protocol/severity.md`〈暴露度〉三取一：掌舵者真機回報 sid＋seq 或畫面字樣／非構造性逐字稿實際發生／真實語料非探針種子 ≥1 命中）；沒有就登記證據檔〈理論洞清單〉（P4）、不立輪、不同輪修。
- 審查角色「量、不挖」：跑既有指標與重測（Q1′～Q4′、答案表兩引擎、語料重放），不構造變體去找新缺陷；構造性命中 NEW_P_LE_2 計 0。WHY：R179～R196 十八輪有 17 輪守衛面淨增（合計 +10,139 行）、74/80 筆缺陷同輪修，審查對擴張中的面做對抗搜尋 ⇒ 發現率約 0.8 P2／輪、結構上無不動點（DEF-200-481→483→484 連三輪即此型：後兩者在 9,646 筆真實指令自然寫法命中 0）。
- 收斂宣告看症狀閘、不看發現率：判定式與指令住 `docs/06_quality/FiveQuestion_Audit_Protocol/README.md`〈窗口規則與收斂判定〉；家族計數降為資訊欄。再評（再開四方）的觸發條件以上述 README〈窗口規則與收斂判定〉的 S1～S6（症狀驅動）為唯一真相源、本檔只引用；時間型的 T3／T7／兜底已於 R207 退役；守衛面准入的反轉（README S5）照舊：動到守衛面 ⇒ 先附暴露證據，而不是擴大搜尋。

### hook 載具（鐵律一之二：exec form）

- 根層 hook 條目一律 **exec form**（帶 `args`）；每支 hook **只有一條** command（Windows 形態載具 `.venv\Scripts\pythonw.exe`），POSIX 由 `tools/lib/hook_carrier_symlink.py` 在 dev_start 建立的符號連結解析到 `.venv/bin/python`。2026-09-17 掌舵者裁決（DEF-200-316，方案 B）：此前是「每支 hook 兩條、各平台各自失敗一條、CC fail-open 吞掉失敗」的配對設計，改為單一載具後**任何 ENOENT 都是真的壞了**，不再有「另一半本來就該失敗」這種噪音。`args[0]` 皆為同一支啟動器 `_hook_launcher`，住 `.claude/hooks/`——shell form 在 Windows 每觸發一次就閃一個 console 視窗。首次 clone 到 dev_start 建好符號連結前，POSIX 上 hook 仍 fail-open（設計上刻意接受的視窗，不是要消滅它）。
- 🔴 **不對稱風險**：exec form 載具解析不到時 Claude Code **fail-open**（只記 ERROR、工具照跑）⇒ 全部守衛靜默失效，表徵與「修好了」完全相同。**「不閃窗了」永遠不算驗收通過**，正負兩面一起看（平台各一條，不要照抄另一邊）；POSIX 上另補一句 symlink 身分現查（`readlink` 應印 `../bin/python`）：

```powershell
Test-Path (Join-Path $env:CLAUDE_PROJECT_DIR '.venv\Scripts\pythonw.exe')   # 載具在不在，必須 True
claude -p --model haiku --debug hooks --debug-file h.log "ok"
Select-String -Path h.log -Pattern 'Hook SessionStart.*success'             # 正面現查：有 success 才算活著
```
```bash
test -x "$CLAUDE_PROJECT_DIR/.venv/bin/python" && echo carrier-ok            # mac：載具在不在
readlink "$CLAUDE_PROJECT_DIR/.venv/Scripts/pythonw.exe"                    # 應印 ../bin/python（symlink 身分現查）
claude -p --model haiku --debug hooks --debug-file h.log "ok"; grep 'Hook SessionStart.*success' h.log
```

- 佈線解析唯一真相源＝`tools/lib/hook_wiring.py`（`SHELL_FORM_CENSUS` 登記「哪一份 settings 還剩幾條沒轉」，相等判準：退回 shell form 紅、轉好沒回來改表也紅；凍結歷史面走 `FROZEN_SHELL_FORM_MAX` shrink-only 豁免）。格數與值一律現查該檔。
- `AISDLC_SDD/<LATEST>/.claude/settings.json`（真的會被載入的活躍檔）已轉 exec form，以版本中性鍵進普查表（LATEST 走 SSOT `tools/lib/sdd_latest.py` 現查）。誠實劃界：形態判準 A~F 與載具存在性的掃描面**只有根檔**，其餘各份只被 shell form 條目數守著。
- 機械物：`tools/tests/test_check_hooks_liveness.py`（形態判準 A~F ＋ 啟動器契約 ＋ 載具存在性，含紅綠自證；不斷言機器狀態）；`tools/check_hooks_liveness.py`＝開發機上會出聲的那一層（CI 刻意跳過：CI 從不執行 Claude Code hook）。

---

## 🔴 Token 將耗盡時的「無害暫停 → reset 後重啟」SOP

### 三段式水位（context 尺）

| Token 水位 | 動作 |
|-----------|------|
| ~84% | 收斂前置訊號。機械 autocompact 已由 repo settings 釘在 auto-compact window 的 90%（`autoCompactEnabled: true` ＋ `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=90`，不靠人記得 `/compact`）。此時仍可開新工作 |
| ~94% | 「壓縮沒發生」失效警報＋停止開新戰場，收斂到「可重啟點」（見下）並寫任務書。**只做收斂，不做展開** |
| 撞上限 | 記下 CLI 印出的 **reset 時間**＋**本 session ID**；視窗還開著由 harness 自動接續；關掉就等人重置後開新視窗，開場簡報會寫上次停在哪、從哪接（PRD §4.5.17） |

🔴 **這張表量 context 水位；額度是另一把尺**：額度四道門檻（注意／收斂／準備／停止）住 `tools/lib/quota_policy.py`，**百分比一律現查** `python tools/lib/quota_policy.py --print-env-example`，本檔不複寫數字。兩者分母不同、守衛不同，**不要互相換算**（兩把尺不得同值，有測試釘住）。「準備」帶會動作：進帶後第一次工具呼叫出聲一次＋把可重啟點任務書寫到磁碟，一個 reset 視窗只做一次、不改 rc。機械物＝`context_budget_guard.py`（見機械守衛總表）。
🔴 **窗內配速床（2026-11-15；ADR-XPLAT-004 §2.15）**：窗內用量超過「允許線」（時間比例＋突發額度）時，把餵給門檻判定的水位墊高到收斂／準備帶（只抬不降），超前不再只出聲、真的收緊 cap；只作用於短窗軸、週軸不套用。允許線與步距參數住 `tools/lib/quota_policy.py`、判準住 `tools/lib/quota_pace_floor.py`，數字一律現查 `python tools/lib/quota_policy.py --print-env-example`。唯一逃生口＝**趕工戳記**：`python tools/sessionctl.py rush --hours <H> --why "<WHY>"`（`--off` 解除、`--status` 現查；自帶到期、有上限、無人窗口無效、讀不到一律當無戳記），判準住 `tools/lib/quota_rush.py`。

### 額度哨兵（額度尺；設計全文 ADR-XPLAT-004 §2.6／§2.7）

- **額度 ≠ context 水位**：撞額度那一刻水位可能很低，context 守衛全數放行。「額度耗盡」是 API 層失敗，**hook 體系沒有可阻斷的觸發點**（官方文件查證 2026-10-31，OBS-SI-282：`StopFailure` 事件 v2.1.78 起於 API 錯誤結束回合時觸發、`error` 值含 `rate_limit`，但輸出與 rc 一律被忽略、是否涵蓋訂閱額度撞線**文件未載**；claude.ai 用量上限另走互動流程的 Notification `quota_auto_resume_*`（v2.1.234 起），兩者都只能記錄／告警，不能攔住那一回合）⇒ 只能**預防性**武裝：SessionStart 清閂鎖、PostToolUse 累積夠工作量即自動 `--arm-sentinel`（Windows schtasks／macOS launchd，巡邏**只讀逐字稿、零 token**；讀到未處理撞線才轉續航排程）。「撞了沒」寫在逐字稿裡讀檔即知；「額度回來了沒」只能問伺服器——這個不對稱是哨兵成立的原因。
- **reset 時刻是滾動視窗，只能觀測不能算**：解不出時刻一律**拒絕武裝**，不准退回「假設 5 小時」；分佈現查 `python tools/probe/reset_window_distribution.py`。
- **哨兵的「session 還活著」判準＝對話記錄（`assistant`／人類或 `auto-continuation` 的 `user` 記錄時間戳），不是檔案 mtime**（DEF-200-560：harness 的 `away_summary`／每小時 `cost-state` 會讓 mtime 一直在動，2026-10-21 哨兵因此空巡 16 次）；harness 2.1.303 的寬限提示（`usageLimitNote:"wrap_up"`；其後的 `"release"` 是續接訊號、不是提示）／切斷通知（`continuing automatically at`）／`auto-continuation` 記錄由 `tools/lib/transcript_activity.py` 辨識（DEF-200-562）：自願收尾後靜止一個巡邏間隔即判定（主視窗不在時不探測、不起回合，PRD §4.5.17）、被切斷且視窗仍開時由 harness 自己續接（例外：電腦睡眠逾約 30 分＝官方 Notification `quota_auto_resume_stale`，harness 改等 Enter、不自動續跑，此時沒有續接記錄，由 `transcript_activity.grace_verdict` 的 probe 分支兜底；OBS-SI-283）；`AUTOSDD_RESUME_OFF`／`AUTOSDD_SENTINEL_OFF` 有設時 SessionStart 簡報與 `--pace` 會印 🔴（DEF-200-561）。設計全文 ADR-XPLAT-004 §2.10。
- **雙駕駛（DEF-200-564／565，ADR-XPLAT-004 §2.11）**：harness 自動續接記錄（`auto-continuation`／`release`）＝撞線事件已處理；一個巡邏間隔內另有人在動 ⇒ 哨兵 patrol、`_run_resume` 拒 spawn；spawn 後同一份逐字稿 ≥2 條鏈頭 ⇒ relay `OTHER_DRIVER_STOP`。判準單一家＝`tools/lib/transcript_activity.py`；重放＝`tools/probe/sentinel_decide_replay.py --sid <sid> --now <ISO>`。
- **park 讓路（ADR-XPLAT-004 §2.17）**：本 session 有 armed 且仍在有效窗內的 park 標記（主控因額度自願停工時掛的一次性換手排程）時，哨兵一律 patrol、不搶駕駛（`LIMIT_SPEND` 仍先 escalate）；窗過後恢復原判準。判準＝`tools/lib/sessionctl/park.py::yields`。
- **排程行程的三件事（2026-11-28／29；DEF-200-661／681，設計 `docs/02_architecture/Control_Handover_Design.md` §24）**：①排程器以 pythonw 起的入口 `sys.stderr` 是 `None`，直接 `.write` 會 AttributeError、哨兵無聲死亡（`LastTaskResult=1`、`NextRunTime` 空）——排程入口一律過 `tools/lib/sessionctl/crashguard.py`（未捕捉例外留痕＋告警＋重排，連續崩潰有上限）與 `_stdio_utf8` 的 stdio SSOT，新入口要登記進 `crashguard.ENTRIES`，不得自己寫 stderr；②S4U 無人行程（SI 巡邏）登記的排程工作，擁有者會被記成 `BA`、本人只有唯讀，互動視窗 `Unregister-ScheduledTask` 回 0x80070005——任何新的排程登記路徑，登記後都要經 `tools/lib/sched_acl.py` 補本人 FA（現有兩條：planner、engine_resume_job），否則舊哨兵永遠拆不掉；③舊哨兵殘骸 GC 只掛在 `handoff --ack` 成功之後（`sentgc.sweep`），`status` 維持唯讀、不得順手 GC。另：`watch` 的額度閂鎖把「帳號量不到」視為與已知帳號相容，只有兩個已知帳號不同才算換帳號（DEF-200-663），`acct=none`↔帳號的翻轉不是新事件、不會重發叫醒。
- **無人窗口預設不啟動（PRD §4.5.17）；測試以行程環境放行時，它是 print 模式（DEF-200-575，ADR-XPLAT-004 §2.12）**：`claude -p` 在主 agent 收尾回合後只等背景任務到 `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`（harness 預設 10 分鐘）就把子代理與背景 shell 全部停掉並結束行程——2026-10-31 兩支 QA 鏡第 23 分鐘被殺、五小時窗燒 20pp 零落地。spawn 環境由 `resume_route.spawn_env()` 注入上限，牆鐘與 macOS 延後 bootout 上界同源，數字一律現查 `tools/lib/unattended_authz.py`（本檔不複寫）；無人窗口派棒總預算必須小於它、每棒邊做邊把成果寫進 handback 目錄；全套在無人窗口一律經 runner 的姿態圍籬（DEF-200-574），不得自己清變數繞路。
- **續跑選路量成本、過期 session 不續跑（2026-11-14；ADR-XPLAT-004 §2.13；`tools/lib/sessionctl/switch.py`）**：無人續跑原本只比逐字稿檔案大小，20 MB（約 60 萬 token）也判續跑；現改為依成本：R2 壓縮次數（品質訊號）與 F4（快取**已冷**後，續跑重寫 `2×上下文` 大於換新代價 `F×(1+q)` 才改開新 session〔FRESH〕；快取仍熱不判）；R216 起 R1（25 萬）與 R3 已退役（ADR-XPLAT-004 §2.19），門檻只准下修，數字一律現查 `python tools/lib/quota_policy.py --print-env-example`（本檔不複寫）。撞線等待中的哨兵若本 session 已閒置逾 `AUTOSDD_STALE_SESSION_HOURS` 且同專案另有 session 於其後做過真實工作，一律不續跑、自我解除、狀態記 `superseded` 並留 handback（`sentinel_decide` 與 `_resume_tick` 兩處同一判準）；讀不到其他逐字稿時不判（續航優先）。洩漏圍籬對「圍籬期間活著的互動 session 合法武裝的哨兵」只出聲不判死（ADR §2.13.11）。第二段已落地（2026-11-14）：交接包（`handoff.py`）、背景代理名冊與無人窗口停止（`roster.py`／`procstop.py`，停止先驗行程身分、驗不到不砍）、SendMessage 成本閘與 Stop 出聲（`sessionctl_guard.py`）、無人窗口每窗結局與 `pct_before`／`pct_after`、`--pace` 的模型平衡建議（`modelmix.py`）；入口 `python tools/sessionctl.py`，落地狀態表與實作事實見 ADR §2.13 與 §2.13.13。🔴 互動畫面是否顯示 Stop 的 `systemMessage` 與 TCS-SessionCtl §3 的真機驗證 V1～V8 〔OI-20261120-010、OI-20261120-015〕仍待真機目視。
- 兩條閾值的方向鎖具名測試：`test_the_patrol_interval_bounds_the_post_reset_dead_time`（巡邏間隔＝reset 後最壞死等時間的上界，只准調小）／`test_the_idle_threshold_outlives_a_whole_quota_window`（自我解除門檻須大於一個完整額度視窗）。註冊面與四分支判定＝`tools/tests/test_context_budget_guard.py::SentinelWiringTest`／`tools/tests/test_context_budget_guard.py::SentinelDecisionTest`。
- 現查哨兵（**平台各一條，不要照抄另一邊**）：Windows 用 `Get-ScheduledTask`（見下方取證規則，憑證＝NextRunTime 值）；macOS 用 `launchctl list` 過濾 AutoSDD_Sentinel_（**憑證是 rc，不是時間值**——launchd 從不報下次幾點跑）。
- 痕跡兩處、壽命不同：事件檔 `autosdd_resume_log_*.jsonl` 住系統暫存（重開機即消失，「查不到」≠「沒發生」）；分支／等待痕跡落持久目錄 `~/.autosdd/traces`（逃生口 `AUTOSDD_TRACE_DIR`，唯讀時退回暫存；SSOT＝`tools/lib/endurance_env.py`）。兩處皆「沒觸發＝檔不長大」，可偵測。
- 🔴 **mac 已知邊界（不是待修 bug）**：睡著的 Mac 不會被喚醒；`pmset repeat` 需 sudo、本專案刻意不碰。交付的是「失效可偵測」：武裝路徑現查 `pmset -g custom`，任一電源段睡眠設定不是「永不睡」即在 stderr 出聲並落痕跡。該值不在 repo、不隨 clone 走，**一律現查、不得寫成常數**。機械物＝`tools/lib/endurance_env.py`＋`tools/tests/test_mac_endurance_r83.py::MacSleepPostureIsSaidOutLoudTest`。

### 「可重啟點」四條件（缺一就不算安全暫停）

1. **工作樹狀態確定**：要嘛已 commit 且閘門全綠，要嘛 `git stash create` ＋ `git tag <輪次>-wip-preserved` 保全。**絕不留半套 edit 就走**。
2. **任務書落在磁碟**（對話會被 compact、session 會換）：正式的寫 `docs/04_planning/` 或缺陷帳本；臨時的放 scratchpad 並在回覆中給出**絕對路徑**。
3. **任務書必含四項**：已驗證什麼（附實測數字與 rc）／還沒做什麼／下一步的**確切指令**／**禁止事項**（例：不准 `--no-verify`、不准 `AUTOCLAUDE_SKIP_HOOKS=1`）。
4. **重啟後第一件事是重驗**，不採信任務書裡任何「已通過」宣稱（zero-trust 雙向，對自己上一段的宣稱亦然）。

### 重啟指令（`claude --help` 實查）

```bash
claude -r <sessionId>   # 帶回完整 context 續跑 ← 推薦：高風險動作（commit/push）仍有人在
claude -c               # 續接最近一次對話
```

- session ID＝環境變數 `CLAUDE_CODE_SESSION_ID`（工具內可讀；`--check`／`--pace` 首行「session 來源＝…」印出實際採用哪一個）；缺席才退用 `~/.claude/projects/<專案 slug>/` 下**最後修改**的那支 `.jsonl` 檔名（多視窗時常是別的視窗）。**暫停前務必寫進任務書**。
- 不加任何會自己起 `claude` 的 OS 排程（掌舵者 2026-12-29；PRD §4.5.17）。`claude -p` 這種非互動 subprocess spawn 在 `CLAUDECODE=1` 下可於 session 內驗；仍掛住的是 wexpect pty spawn 那一條（DEF-101-913，見 `docs/06_quality/CrossPlatform_R79_Debt_Audit.md`）。

### 換 session 的 SOP（sessionctl 第二段；ADR-XPLAT-004 §2.13.4／§2.13.5）

- **何時該換**（掌舵者 2026-11-18：「專注在不要讓 Cache 過期」；ADR-XPLAT-004 §2.19）：**主軸是不讓快取過期，不是上下文大小**——25 萬固定換手（R1）已退役，上下文大不是換窗理由。只有三種情況換：①上下文到**硬線**（`AUTOSDD_SWITCH_HARD_CTX_TOKENS`，autocompact 前的最後防線，PostToolUse 出聲「建議換 session」，一個 session 只出聲一次並產交接包機械層）或壓縮次數達 R2；②快取已冷之後依 F4 算帳選路（續跑重寫比換新貴才換，見〈續跑選路量成本〉）；③**邊界成本換手**（2026-12-05 起，ADR-XPLAT-004 §2.20；成本線不是大小線）：超過穩態上下文 B 的累積讀取溢價已達 F·(1+q_b) 且到了安全邊界（無在飛代理、無 K=1 待決、無 `hold`）才換，需要上下文的任務先 `python tools/sessionctl.py hold --why "<WHY>"`；常數與模式（`AUTOSDD_SWITCH_STEADY_CTX_TOKENS`／`AUTOSDD_SWITCH_BOUNDARY_Q`／`AUTOSDD_SWITCH_BOUNDARY_MODE`）不在此複寫。數字現查 `python tools/lib/quota_policy.py --print-env-example`。久等 reset 前、換帳號前仍先換（長 session 重寫快取吃額度）。現況查 `python tools/sessionctl.py status`。
- **流程**：到〈可重啟點〉四條件成立 → `python tools/sessionctl.py handoff --build`（機械層，零 token；出聲時已產則補寫主控層即可）→ 在交接包「主控層」六節寫完（已驗證／未完成／下一步確切指令／禁止事項／已代決事項與 WHY／待掌舵者決定，不得留 `TODO:`）→ `python tools/sessionctl.py handoff --finalize <交接包路徑>`（**`--finalize` 即封存**〔`seal.py`，ADR-XPLAT-004 §2.18〕：驗不過 rc≠0 並列缺項、**不寫**封存戳；通過才重建機械層〔主控層原文逐字保留〕、把本 session 全部真人提示全文寫進 `<包 stem>.prompts.md`、最後寫 `<包 stem>.sealed`；封存戳是 Stop 封存閘、冷叫醒閘與 UserPromptSubmit 轉送共用的判準輸入）→ `python tools/sessionctl.py handoff --spawn <交接包路徑>`（Windows 才會開新互動視窗；前置：finalize 過、工作樹乾淨或 HEAD 有 `*-wip-preserved` 標籤、本 session 無執行中的背景代理；macOS／Linux 只印手動指令；同一交接包不重複 spawn，已 ack 者拒絕）。`--spawn` 成功後**本回合就收尾**，舊 session 不得再動工作樹。**封存不是叫醒源**（DEF-200-703）：finalize 之後沒自己 `--spawn` 也沒 park、無背景任務就結束回合，Stop 備援會代為開新視窗（`sealhandover.py`，不論起點）；只等掌舵者、沒有自主工作 ⇒ `python tools/sessionctl.py park --done --why "<至少 8 字>"`（封存後有真人提示者備援不搶窗）。**無人窗口不出聲、不開互動視窗**（`AUTOSDD_UNATTENDED` 有設時 `--spawn` 一律拒絕；無人續跑的換 session 由 planner 的 FRESH 路負責）。
- **新 session 第一動作＝重驗**：SessionStart 會公告未接手的交接包；讀完交接包後先 `git status`／HEAD 與包內每一條「已通過」宣稱重跑一遍，確認接手後 `python tools/sessionctl.py handoff --ack <路徑>`（只有這條指令寫接手憑證）。猝死時沒有主控層，機械層加逐字稿尾段仍可重建。
- **收斂閘與硬線（2026-11-15；R216 改寫，ADR-XPLAT-004 §2.14／§2.19）**：上下文達**硬線**（`AUTOSDD_SWITCH_HARD_CTX_TOKENS`，只准下修、須低於流程內 autocompact 最小點；**不再要求「已出聲」**；數字現查 `python tools/lib/quota_policy.py --print-env-example`，本檔不複寫），`Agent`／`Task`／`Workflow` 派工會被 `sessionctl_guard.py` 擋下（對**已交棒**的 session 訊息改為「已交棒，請到新視窗」、不再叫它 build）；回合結束的推回由**封存閘**負責（ADR-XPLAT-004 §2.18 D2、§2.19 D1：上下文達硬線且尚未封存／交棒即推回）；PreToolUse 派工擋的出口只有三條：做完交接包主控層 → `handoff --finalize` → `--spawn`、`/compact`、或把模式設 notify。續棒看快取冷熱：熱放行、冷且上下文大則阻斷，互動逃生口是訊息本文寫 `續棒理由：<WHY>`。浪費帳現查 `python tools/probe/waste_census.py --since-days 14`。
- **換不換自己決定，交棒後不留會叫醒自己的東西**（掌舵者 2026-11-15 指令，原文「這個不是你可以自己決定處理嗎? 然後你還要問我? 等我來了, 又浪費Token了」；DEF-200-588）：條件成立就直接 finalize → `--spawn`，不用互動選項問掌舵者要不要換（在大上下文裡等人回來，快取過期後整份重寫）；finalize 之後、結束回合之前先 TaskStop 本 session 所有背景任務（等 CI 的結果由新 session 用完整 SHA 重查），否則任務結束時 harness 會把舊 session 冷叫醒。機械物＝`sessionctl_guard.py` 的冷叫醒閘（前提是已封存／已 spawn／已 ack；只寫完主控層不算）。
- **派背景代理＝同一回合掛監督；封存後的轉送（R3，2026-11-17；ADR-XPLAT-004 §2.18）**：派出背景子代理的**同一回合**就掛 `python tools/sessionctl.py watch --sid <sid> --stall-min 20`（`run_in_background`、輸出導檔；它在全部交卷／停滯／單支逾時／單支上下文逾硬線（事件 `budget`＝硬線，TaskStop 後派新代理接 WIP）／單支租金到點（事件 `rent`＝只叫醒不停，預設讓它做完；硬線與租金門檻不寫死，現查 `python tools/lib/quota_policy.py --print-env-example`）／短窗原始讀數到準備門檻／保溫點〔最後一筆主控 usage 記錄＋`AUTOSDD_KEEPWARM_MINUTES`，錨點與分鐘數住 `keepwarm.py`〕任一成立時結束；額度事件同一 reset 窗同一帶只觸發一次（閂鎖，重掛不會立刻再判 quota），harness 因此叫醒主控，末行 `WATCH_VERDICT=<事件>` 後印處置表對應列（🔴 **判決一律 rc 0、事件只看末行**：harness 把背景指令任何非 0 結束都顯示成「failed」，正常叫醒不得長得像錯誤，DEF-200-622；非 0 只留給真錯誤）；喚醒後依該列處置，需要時重掛）；沒掛會被 Stop 監督閘推回、派工時 PreToolUse 也附提醒。上下文達硬線的回合收尾前一定封存（`--finalize`，Stop 封存閘會推）；封存後人隔一段時間回到**快取已冷**的舊視窗打字，會被 UserPromptSubmit 轉送到新 session（原文逐字落檔、自動開窗）；快取熱則照舊留原視窗。**已交棒**的舊視窗收到提示會被告知「本視窗已交棒」；要強制留在目前視窗，提示以 `留：` 開頭。轉送與告知的真機畫面顯示〔OI-20261120-010〕待掌舵者目視（V-F1）。
- **不讓快取過期：主控保溫、子代理分段等待（R216，2026-11-18；ADR-XPLAT-004 §2.19；設計 `docs/02_architecture/SessionSwitch_CostModel_Design.md`）**：①**主控閒置要掛保溫**——主控無背景工作、人離開時，Stop 保溫閘會推回要求掛 `python tools/sessionctl.py keepwarm --sid <sid>`（`run_in_background`、輸出導檔）；它在「主控最後一筆帶 usage 的 assistant 記錄＋45 分」（`AUTOSDD_KEEPWARM_MINUTES`，現查）叫醒主控，末行 `KEEPWARM_VERDICT=ping|cap|skip|work`（皆 rc 0——harness 把非 0 的背景指令顯示成「failed」，保溫越運作畫面越像在報錯，DEF-200-622）：`work`＝第七類停（DEF-200-706）：叫醒時程式先判 OIR 可自主積壓 ∧ 判決 CONTINUE，成立即**不重掛、不計保溫帳**，先 `python tools/openitems.py backlog`、claim 第一項並做，不可做者逐項 snooze／convert，處置完才重掛；`ping`＝程式已判過無可自主工作、用同一條指令重掛、本回合輸出 ≤50 token；`cap`＝已到損益點（ski-rental 上限，約 9～10 次）不重掛、直接結束回合；`skip`＝不需保溫。真人提示一出現保溫帳歸零。原因：閒置約 55 分鐘 harness 會自動壓縮大上下文（14 天 17 次中 9 次），保溫同時擋掉重寫與壓縮。②**子代理等超過 5 分鐘的指令**——子代理快取壽命只有 5 分鐘，前景 `timeout` 超過長前景擋線會被 PreToolUse 擋（rc 2）；改用 `python tools/sessionctl.py runlong --out <檔> -- <argv…>`（`run_in_background` 跑，結束寫 `<檔>.done`）加迴圈 `python tools/sessionctl.py waitfor --done <檔>.done --max-sec <S>`（前景分段等，預設 240、上限 255〔WHY 不是 270：等 270 秒需要 timeout 超過擋線，會被自己的閘擋〕；完成印尾端 40 行與 `WAITFOR_VERDICT=done rc=<被等指令的 rc>`、還沒好印 `WAITFOR_VERDICT=pending` 再叫一次；兩者自身皆 rc 0，判決看末行不看 rc）。真的無法分段才在行尾加 `# keepwarm-ok: <WHY>`。③`sessionctl_guard.py` 的 PreToolUse 現同時涵蓋 PowerShell／Bash（只判子代理）。軟線與 hold 戳記依掌舵者裁決**不實作**（DES §11）。真機結果入帳 `docs/06_quality/RealVerify_Result_Ledger.md`（`python tools/realverify.py`），未入帳＝未結。
- **因額度停工走 park（2026-11-16；ADR-XPLAT-004 §2.17）**：短窗額度到準備門檻、這一窗做不完時，不結束回合等人——到〈可重啟點〉→ `handoff --build`、寫主控層、`--finalize` → `python tools/sessionctl.py park`。它登記一次性排程（`AutoSDD_HandoffSpawn_<sid8>_<時刻>`；到點時原視窗還活著才開接手視窗，人關掉即取消，PRD §4.5.17），到 reset 後若這個 session 沒有人在動（看對話記錄，不看檔案 mtime）就接手（R216 起依 F4 選路：快取仍熱、或冷了但續跑重寫比接手便宜 ⇒ `claude -r` 續原 session，否則開新 session 帶交接包；量不到上下文 ⇒ 交接包；`park.fire_route`），有人在動就跳過；末行 `PARK_VERDICT=armed …` 與排程憑證（Windows＝NextRunTime 值、macOS＝rc）貼進回覆。真的沒有剩餘工作＝`park --done --why "<至少 8 字>"`；撤銷＝`park --cancel`；短窗未到準備門檻但判斷下一棒這一窗放不下＝`park --why "<至少 8 字>"`（reset 仍取短窗觀測值）；週額度這類長等待＝`park --at <ISO> --why "<WHY>"`。量不到 reset 時刻、無人窗口、模式非 auto 一律拒絕（rc 4），不假設 5 小時。換手判準是**成本**（冷掉的大上下文一開口整份重寫）不是容量百分比。**主載具與雙憑證**（TCS-QuotaWall REQ-QW-62；設計 `docs/02_architecture/QuotaWall_CacheContinuity_Design.md`）：額度牆前以 session 內等待為主載具（`run_in_background` 掛 `sessionctl keepwarm`，首行 `KEEPWARM_PLAN … wake_at=`），park 是備援；宣稱「會自動繼續」須同時貼兩份憑證——主載具的背景任務 id＋`wake_at`、備援的 `PARK_VERDICT=armed … next_run=`（Windows NextRunTime 值；macOS rc），缺一照實寫「主載具缺席」或「備援缺席」（現查 `python tools/sessionctl.py park --status`）。
- **不能做**：不以 SendMessage 續舊 session 的代理（一律派新代理＋短任務書；無人窗口不論冷熱、互動在快取已冷時，皆會被 `sessionctl_guard.py` 擋下）；不在 spawn 前後同時讓兩個視窗動同一棵工作樹；`AUTOSDD_SESSION_SWITCH_MODE=notify` 只出聲不開窗、`off` 連出聲都不做（唯一例外：已有效封存者，Stop 仍推回一次指路手動 `--spawn`，不得無聲）。

### 工具選型（別再選錯）

| 需求 | 工具 | 邊界 |
|------|------|------|
| **Token reset 後重啟** | **人開新視窗**：開場簡報寫上次停在哪 → 讀停工紀錄 → `handoff --ack` | 不依賴 session 存活、不背舊的大上下文 ← 本節主線；`claude -r` 只在快取仍熱或非要原上下文不可時用 |
| session 開著、人離開一下要它自己做完 | `/loop`／`ScheduleWakeup` | 同 session、同一個 Token 池；單次上限 1 小時、終端全程不能關；🔴 **沒有任何憑證**（不寫磁碟、無登錄、拿不到 NextRunTime）⇒ 失效是靜默的，**不是 token reset 的方案** |
| 開工前先掛額度哨兵 | `python tools/session_resume_planner.py --arm-sentinel` | SessionStart 只清閂鎖，PostToolUse 累積夠工作量後自動武裝；此列是手動補武裝／驗證用。憑證同為 NextRunTime |
| **派工前問「現在能派幾個 agent」** | `python tools/session_resume_planner.py --pace` | 零 token。🔴 值是 (水位%, 距 reset) 的函式——**每次派工前現查，不得記住上次的值**；另依當前模型分軌（別家模型的專屬週額度不算進來） |
| 跨 session／機器會睡的定時工作 | `schtasks`（照 `tools/install_windows_nightly.ps1` 的 `New-ScheduledTaskSettingsSet` 建法；該安裝器住 monorepo 根層 `tools/`） | 四項設定缺一即漏跑：`WakeToRun=True`／`StartWhenAvailable=True`／`DisallowStartIfOnBatteries=False`／`StopIfGoingOnBatteries=False`（cmdlet 參數名與物件屬性名**不同**，見該檔檔頭 DEF-101-249） |
| 因額度自願停工（還沒撞線、這一窗做不完） | `python tools/sessionctl.py park` | 前置＝交接包已 finalize；憑證＝排程器自報的下次執行時間；到點由新 session 帶交接包接手，不叫人回舊視窗 |
| ❌ 不要用 | `CronCreate` | `CronList` 印 `[session-only]`＝session 關掉就沒了，**不是離線排程** |

### 🔴 反「事後諸葛」取證規則

- **宣稱「已排程／會自動繼續」的同一則回覆裡，必須貼出排程器自己回報的下次執行時間實測輸出**；貼不出來就不准宣稱，只能說「我做不到，請你改用 X」。排程也是一種 PASS 聲稱。
- 🔴 **憑證是 `NextRunTime` 這個「值」，不是指令的 rc**：`Get-ScheduledTask` 對不存在的工作回 rc=0（非終止錯誤）。工具側已機械化：`next_run_time()` 取不到非空字串即回非零 rc；`relay_problems()` 禁止空 NextRunTime 寫成 armed／waiting。
- 查排程一律用 `Get-ScheduledTask`（`schtasks /query /fo CSV` 實測假陰性）；工作清單是會漂移的量測值，一律現查：

```powershell
Get-ScheduledTask | Where-Object TaskName -like 'AutoClaude*' | Select-Object TaskName,State
Get-ScheduledTask -TaskName '<名稱>' | Get-ScheduledTaskInfo |
  Select-Object TaskName,LastRunTime,LastTaskResult,NextRunTime   # NextRunTime 就是憑證
Get-ScheduledTask | Where-Object TaskName -like 'AutoSDD_Sentinel_*' | Get-ScheduledTaskInfo
```

- 排出去的 job 必須留下可稽核痕跡（log 檔＋時間戳），讓「沒觸發」是**可偵測**而非靜默假設。

---

## 🔴 Windows 側單一載具原則（鐵律一～七；五～七平台無關）

> 失誤歸因是量測值不是常數：每輪重跑 `python tools/probe/misstep_attribution.py`（輸出可 diff 的 `.jsonl`），百分比不得引用為常數。結構性根因＝雙 shell 決策負荷＋鎖射程失明＋宣稱先於查證，三層各有機械物（見各鐵律）。

### 鐵律一：Windows 上**禁用 Bash 工具**，一律走 PowerShell 工具

> 掌舵者 2026-08-03 直接指令（原文：「只使用 PowerShell 5.1, 不用 Git Bash ==> 請遵守」）。「兩個載具擇優」這個選項已被移除——擇優本身就是要付注意力的決策。機械物＝`block_bash_on_windows.py`（見機械守衛總表；非 Windows 一律 exit 0，mac/Linux 上 bash 才是正確載具）。

- **引擎差異**：PowerShell 工具跑的是 pwsh 7.x（Core）；凡標的是 **PS 5.1 語意**者（`tools/windows_smoke_local.ps1`、`tools/install_windows_nightly.ps1`、任何 schtasks Action）**一律顯式外呼** `powershell.exe -NoProfile -ExecutionPolicy Bypass -File <絕對路徑>`。
- **讀 rc 不接管線**：提前結束管線的元素會污染 `$LASTEXITCODE`，且污染值隨引擎而異（pwsh 7.x 保留前值＝真紅讀成綠；5.1 寫入 -1）——沒有一個方向可以靠記憶避開。要看輸出就先接到變數，或讓 Python 用 `subprocess.run(...).returncode` 取。機械物＝`lint_powershell_command.py`。
- **執行 `.sh`**：PowerShell 內用 repo SSOT 解析 Git Bash ＋ 正斜線路徑：`. "$(git rev-parse --show-toplevel)/tools/lib/Find-GitBash.ps1"; & (Find-GitBash) '<正斜線腳本路徑>'`。❌ 不可帶 bash 的 `-n` 旗標（noexec＝只檢查語法不執行，rc=0 是假綠——本檔曾教錯此形態，2026-09-01 實測踩坑後訂正）；❌ 不可裸 `bash <script>`（`Get-Command bash` 解析到 system32 的 WSL 佔位版、反斜線分隔符會被吃掉）；❌ 不可寫死安裝路徑（一台機器的偶然事實不得成為本檔常數，`Find-GitBash` 才是 SSOT）。
- **讀檔／搜尋／算行數用 Read／Grep 工具**，不經 shell：編碼邊界**雙向**都會出錯（CP950↔UTF-8 兩向皆有實證假數字）；要在 shell 內讀就必須指名 `-Encoding utf8`；原生指令輸出含中文要落檔時，由 Python 以 `encoding="utf-8"` 自己寫，或同一次呼叫內先 `[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)` 再重導向；不要靠 `>`／`Out-File`（它們只管寫出端，管不到先前已依主控台 codepage 解碼成亂碼的字串；OBS-SI-305）。

### 鐵律二：一律絕對路徑，禁用裸 `cd`

PowerShell 工具的 cwd **跨呼叫持續**。✅ 絕對路徑；✅ `Push-Location <絕對路徑>; …; Pop-Location` 同呼叫成對；❌ 裸 `Set-Location`（不論本次帶的是絕對或相對路徑——風險在**下一次**呼叫的相對路徑，這一次擋不到就晚了）。機械物＝`lint_powershell_command.py`（行首裸 `cd`／`Set-Location`，不論路徑形態一律當場擋下；`Push-Location`／`Pop-Location` 不在此列；行尾豁免 `# ps-lint-ok: <WHY>`）。框架自產的 ESCALATION 恢復指令（`recovery_hint.py`）PowerShell 形態已改 `Push-Location …; & …; Pop-Location`，跨專案鎖＝`tools/tests/test_recovery_hint_passes_ps_lint.py`（DEF-200-340）。事後量測的另一半＝`tools/probe/audit_session.py`（不接任何閘門的 rc）。

### 鐵律三：寫跨平台程式碼時，強制自問「**這在另一個平台是什麼值？**」

觸發清單（出現任一就必須自問）：`$env:*` 讀取／副檔名判斷／路徑分隔符／`Get-Command` 解析／console 編碼／行尾／大小寫敏感度／`$IsWindows` 這類 PS 6+ 專屬自動變數（5.1 恆 `$null`，需 `# ps7-ok: <WHY>` 行尾豁免，**獨立註解行無效**）。

> 下游消費者：`AISDLC_SDD/<LATEST>/agent/core/05.sd-architect-zh.yaml` 的 ADR 自動觸發清單以**本表**為單一真相源；SD agent 端不得自行維護第二份清單。

🔴 哪幾項有掃描器**一律以下表為準**（本段不複寫覆蓋數字，判準讀的就是這張表本身）：

| 觸發項 | 機械物 | 違反時什麼會紅 |
|--------|--------|----------------|
| 路徑分隔符 | `tools/tests/test_platform_neutral_paths.py` | 根層 unittest 閘門 |
| console 編碼 | `tools/tests/test_subprocess_encoding_hygiene.py` | 同上 |
| 行尾（`.sh`／`.bash` 方向） | `tools/tests/test_pre_commit_dispatcher_sigpipe.py::TestPreCommitBlocksCrOnShellScripts` ＋ `AutoClaude/tools/hooks/check_sh_eol.py`（射程**只有** `.sh`／`.bash`，非此二者 → exit 0） | 同上 ＋ PostToolUse hook |
| 行尾（**`.ps1` 方向**，政策要求工作樹為 CRLF） | `AutoClaude/tools/hooks/check_ps1_encoding.py`（PostToolUse，寫入當下就地補回 CRLF）＋ `tools/tests/test_platform_neutral_paths.py::TestWorktreeEolMatchesPolicy`（事後兜底） | 同上 ＋ PostToolUse hook。CI 那道結構上恆綠（checkout 必定重新 smudge），只有本機工作樹看得到漂移 |
| 行尾（**`.py` 方向**，`.gitattributes` 宣告 `text eol=lf`） | `tools/tests/test_platform_neutral_paths.py::TestActiveSourceEolIsRatchetedSeparatelyFromTheFrozenSurface`（活躍面止血：新漂移必紅；凍結面只登記不判） | 根層 unittest 閘門。`git status` 與 CI 對此漂移結構上看不見 |
| `#!` shebang ＋ 非 LF 行尾（`\r` 會黏進直譯器名） | `tools/tests/test_platform_neutral_paths.py::TestShebangImpliesLfLineEndings` | 根層 unittest 閘門。判準取「shebang × CRLF × exec bit」的交集（兩個各自正確的動作合起來才炸） |
| naive 本地時間戳被持久化（不帶 offset 的 ISO 字串） | `tools/tests/test_platform_neutral_paths.py::TestNaiveLocalTimestampsAreNotPersisted` | 根層 unittest 閘門。跨 DST 的 naive 相減完全靜默；本機時區不實施 DST ⇒ 本機結構上重現不了 |
| `shell=True` 的原生殼差異（Windows 走 `cmd.exe`、POSIX 走 `/bin/sh`） | `AutoClaude/tests/execution/test_shell_portability_contract_r85.py`（執行期診斷 ＋ 兩個執行面的射程普查 ＋ 以真實 playbook 為母體的假紅普查） | AutoClaude pytest 閘門。判準刻意只出聲不阻擋。🔴 兩個看似正確的修法已被實測否決：`shell=False`＋argv（CONDITIONAL 慣用 shell builtin，殼在這條路上承重）；改白名單語意（那是 Gap-046 資安過濾器，兩軸一起壞） |
| hook 行程生出來的子行程配到 console 視窗（`subprocess` spawn 外部 console 執行檔） | `tools/tests/test_context_budget_guard.py::ConsoleFreeSpawnTest`（掃 `.claude/hooks/`）＋ `tools/tests/test_check_hooks_liveness.py::TestAutoClaudeHookSpawnsAreConsoleFree`（掃 `AutoClaude/tools/hooks/`） | 根層 unittest 閘門。與「hook 條目形態」是兩件事：exec form 治載具視窗；載具 spawn `git.exe` 時 OS 另配新 console。判準只判「argv[0] 不是 `sys.executable`」那些，避免假紅 |
| exec bit／git 索引檔案模式 | `tools/tests/test_platform_neutral_paths.py::TestExecBitIsGovernedViaTheGitIndex` | 根層 unittest 閘門。誠實劃界：Windows Git Bash 的 `[ -x ]` 是檔首內容猜測，判準只守 tracked 100755 檔的檔首形態，安裝產物那一半仍無人守 |
| Windows 檔案鎖：會改動目錄項的原語（`os.replace`／`rename`／`move`） | `tools/tests/test_platform_neutral_paths.py::TestDirEntryPrimitivesAreAccountedFor` | 根層 unittest 閘門。換一個原語（`os.replace` 覆寫被開著的目的檔 → WinError 5）就整片失明，不只 `unlink`／WinError 32 |
| `$IsWindows` 等 PS 6+ 專屬 | `tools/tests/test_ps51_compat.py` | 根層 unittest 閘門 |
| `$env:*` 讀取 | `tools/tests/test_platform_neutral_paths.py::TestPowerShellPlatformSensitiveSites`（站點級：`$env:TEMP`／`$env:TMP` 的讀取逐檔登記，新增即紅）＋ `tools/tests/test_platform_neutral_paths.py::TestPathextReadsAreePlatformGuarded`（`PATHEXT` 專屬） | 根層 unittest 閘門。判準刻意只判這兩個變數：全判會製造大批要逐一辯護的假紅，那種鎖活不過一輪 |
| 副檔名判斷 | **無機械物** | 同上（DEF-101-766 的另一半）。缺的是**寫入面**判準：存量已近乎清空，今天蓋存量掃描會回 0 命中而給假安心 |
| `Get-Command` 解析 | `tools/tests/test_platform_neutral_paths.py::TestPowerShellPlatformSensitiveSites`（站點級：裸 `Get-Command bash` 只能出現在 SSOT `tools/lib/Find-GitBash.ps1`，別處寫出即紅）＋ `tools/tests/test_find_git_bash_parity.py` | 根層 unittest 閘門。裸解析拿到 system32 的 WSL 佔位版（DEF-101-617/618） |
| 大小寫敏感度 | `tools/check_ntfs_paths.py`（tracked 路徑正規化鍵 NFC→lowercase 的大小寫碰撞判準）＋ `tools/git-hooks/pre-commit`（同一判準的 commit 期版本） | pre-commit hook ＋ 四支 CI workflow 皆呼叫該腳本 |
| `git 路徑列舉`（非 ASCII 引號化） | `tools/lib/git_paths.py`（取數層 SSOT）＋ `tools/tests/test_platform_neutral_paths.py::TestGitPathEnumerationIsQuotepathSafe`（新站點漏帶 `-c core.quotepath=false`／`-z` 即紅，行尾豁免出口 `quotepath-ok:`） | 根層 unittest 閘門。判準不依賴本機 `.git/config`（那個檔不隨 repo 走） |
| BSD/GNU `coreutils` 分歧 | `tools/tests/test_bash32_compat.py`（`.sh`／git-hooks 六棵樹）＋ 同檔 `::TestWorkflowInlineRunIsBsdSafe`（workflows 的 inline `run:`，以 `runs-on` 當判準輸入） | 根層 unittest 閘門。macos-capable workflow 零容忍；ubuntu/windows-only 走 shrink-only 棘輪 |
| 單平台專屬**外部執行檔的 argv[0] 字面**（`powershell.exe`／`osascript`／`launchctl`／`taskkill`…） | `tools/tests/test_platform_neutral_paths.py::TestForeignExecutableArgvIsGuarded`（詞彙表 SSOT＝`tools/probe/xplat_hazard_census.py`；含 transitive 可達性，深度上界 3） | 根層 unittest 閘門。與下一列**不是同一族**：外部執行檔名不是 Python 符號。transitive 刻意不回頭套到下一列（那張債表是雙向精確比對） |
| 單平台專屬 API 詞彙表（`os`／`signal`／`ctypes`／`subprocess`／`preexec_fn`） | `tools/tests/test_platform_neutral_paths.py::TestForeignPlatformApiIsGuarded`（站點級守衛五種罩法）＋ 同檔 `::TestForeignApiVocabularyOnlyGrows`（表驅動 owner／attr 數只准上升的後設鎖） | 根層 unittest 閘門。刻意不判 `creationflags=` kwarg 本身：現行站點一律傳 `getattr` 兜底常數＝正解，判它就是整批假紅 |
| 排序鍵影響雜湊（`sorted(Path)` 的平台相依序） | `tools/tests/test_platform_neutral_paths.py::TestDigestSortKeyIsPlatformNeutral`（`for … in sorted(<glob/rglob/iterdir>)` 且迴圈體餵 digest 卻沒帶 `key=` 即紅） | 根層 unittest 閘門。判準刻意只判「餵 digest」形態：全面判是上百筆假紅 |
| 文字模式檔案 I/O 的預設編碼（`open`／`read_text`／`write_text`） | `tools/tests/test_platform_neutral_paths.py::TestTextIoDeclaresEncoding`（AST 判準＋`_ENCODING_DEBT_RATCHET` shrink-only 存量棘輪） | 根層 unittest 閘門。與「console 編碼」列不同軸——那一列的射程是 subprocess 與 stdio |

上表由 `tools/tests/test_doc_loc_baseline_freshness_r60.py::TestR74IronLawMechanismAccounting` 釘住：**分子（有機械物列數）與分母（已登記危害類數）皆只准上升**，floor 落後現值超過容忍即紅；「還有幾類沒人守」＝分母−分子，刻意不設上限（誠實登記新危害不得有代價）。補了掃描器改該列機械物欄（不刪列）；表內每個具名檔案必須存在且**真的在守該列主題**（`TestR75IronLawMechanismSubstance` 關鍵詞實質判準）；自陳「無機械物」的列必須登記證偽探針（`tools/tests/test_platform_neutral_paths.py::TestIronLaw3NoMechanismClaimsAreFalsifiable`）。

🔴 動這張表（合併／刪除鎖檔）有「跨檔參照稅」：git-tracked 缺檔的 fail-loud 只有 `git rm`／stage 能消除，而並行包禁止 git 操作 ⇒ **淨減法只能由收尾單人窗口做**（鐵律七的同型結論）。

### 鐵律四：宣稱先於查證是最大失誤桶——**任何「已驗證／已達標／零損失」宣稱都要附當回合真跑的輸出**

貼不出來就改寫成「未驗證」。機械物＝`check_claim_provenance.py`（Stop 事件，見機械守衛總表）：判準收在**值域**上——量化判決數字必須在本場自己的 tool_result 出現過；自己跑的必然對得上，轉述別包標 `[他包回報]`。誠實劃界：**不帶值**的判決（「全綠」「已驗證」「零損失」）本 hook 結構上看不見，那一面由事後量測器 `tools/probe/audit_session.py` 覆蓋（依其檔頭自述不得接成閘門）。

### 🔴 鐵律五：毀滅性 git 指令已由 PreToolUse 阻斷（平台無關）

立案＝共用工作樹上的 `git stash` 事故 ⇒ **列舉毀滅形態**機械阻斷。機械物＝`block_destructive_git.py`（PreToolUse／Bash、PowerShell），回歸鎖 `tools/tests/test_block_destructive_git_r83.py`。

| | 形態 |
|---|---|
| **擋** | `git stash`（含裸 stash＝push／`push`／`pop`／`apply`／`drop`／`clear`／`save`）／`git checkout -- <path>`／`git checkout -f`／`git restore <path>`／`git reset --hard`｜`--merge`｜`--keep`／`git clean`／`git switch -f`｜`--discard-changes` |
| **放行** | 🔴 `git stash create`（〈可重啟點四條件〉第 1 條**指定**的保全手法）／`git stash list`｜`show`／`git reset`（mixed）與 `--soft`／`git restore --staged`（只動 index）／`git clean -n`／純切分支（`-b`／`-c`／不帶 `--` 路徑）／所有唯讀查詢 |

- 判準必須精準是設計約束：擋到讓人無法工作的守衛會被整個關掉，比沒有守衛更糟。假紅普查一律現跑 `python tools/probe/shell_command_corpus.py --summary`；🔴 **兩個母體不能互相替代**——hook 類判準的假紅普查一律以 `--corpus transcripts`（真實輸入面）為母體，tracked 面只回答「repo 內寫死的腳本會不會被擋」。
- 逃生口兩個、刻意分層且不與既有變數共用：`AUTOSDD_GIT_GUARD_OFF`（模型碰不到——hook 讀自己行程的環境，指令字串裡寫 `VAR=1 git stash` 無效；須在啟動 claude 前設）；行內 `# git-guard-ok: <理由>`（理由必填、須住真註解；`AUTOSDD_UNATTENDED` 有設時無效）。
- **擋不到什麼的唯一真相源＝該 hook 檔頭的〈誠實劃界〉節**（本檔刻意不複寫清單），現查：`grep -n "擋不到" .claude/hooks/block_destructive_git.py`。
- 射程外：`git rm`｜`branch -D`｜`push --force`。
- 🔴 結束行程樹禁 `taskkill /T`（只看父行程編號，會砍到無關視窗）：走 `proc_tree.kill_pid_tree`。
- 🔴 **Windows `git worktree remove` 會穿透 `.venv` junction 刪掉主 `.venv`**（DEF-200-702，2026-12-06 05:12 真實事故：主 `.venv` 只剩被占用的 `Scripts\`，全部 hook fail-open）：程式碼收 worktree 一律走 `tools/lib/link_safe_remove.py`（`remove_worktree`／`rmtree` 先拆連結再刪）；手動收 worktree 先 `cmd /c rmdir <wt>\.venv`（只拆連結本身）再 `git worktree remove`（不帶 `--force`；分兩次呼叫，PreToolUse 看的是執行前狀態）。本 hook 已擋此形態（OI-20261207-006；暴露證據＝DEF-200-702）：Windows 上目標樹內有 junction／symlink 時，`git worktree remove` 帶不帶 `--force` 一律 rc 2（判準 `worktree_paths.worktree_link_hazard` → `link_safe_remove.first_link`；非 Windows、路徑不存在、解析不到放行）。

### 🔴 鐵律六：等待／確認機制自己靜默壞掉 ⇒ 無做工空轉（平台無關；DEF-200-044）

**總則（掌舵者 2026-08-11 直接要求）**：除了「等額度 reset」與「等人介入」兩種合法停等，任何停等都必須有一個**會主動叫醒我的事件源**；掛不掛得上是**派工前**就要決定的事，掛不上就換形態派工。

| | 形態 | 為什麼 |
|---|---|---|
| ✅ | `run_in_background: true` 搭一個**會阻塞到真的做完**的指令 | 有契約的事件源：Bash 工具說明逐字寫 `it keeps running across turns and re-invokes you when it exits` ⇒ 該行程必須一直活到工作真的做完 |
| ✅ | 掛 Monitor／until-loop，且**條件的比對面不含自己**（字元類自我否定）：`until ! pgrep -f 'run_root[_]unittests'; do …; done` | 只否定自己、不減損鑑別力 |
| ❌ | `nohup <cmd> > log 2>&1 &` | 工作脫離 harness 的完成追蹤：外層殼 0 秒返回 rc=0，通知講的是外層殼 |
| ❌ | 裸 `pgrep -f <字面>`／`pgrep -f "python.*X"` | 兩支並行時兄弟互匹 ⇒ `until ! …` 永不退出；單支試跑永遠是綠的，死鎖只在並行時現形 |
| ❌ | 手寫迴圈輪詢 `gh run list`／`view`／`watch` 等 CI（DEF-200-586：短 SHA 查無資料回 `[]` 且 rc=0，條件永不成立，CI 全綠後閒置 78 分鐘） | 手寫迴圈沒有自己的截止時間、分不出「未跑完」與「查不到」；連 `# waitform-ok:` 都擋不住它（判準⑤不吃豁免） |
| ✅ | `python tools/ci_wait.py --commit <rev>`，`run_in_background: true`、輸出導檔 | 自帶硬截止時間（`--timeout-min`，須小於背景工具 timeout）、先解完整 SHA、查無 run 大聲失敗（rc 0／1／2／3，末行 `CI_WAIT_VERDICT=`）；單次查詢 `--once`（不輪詢不睡眠、rc 2＝未完成）＋`--since-commit <rev> --workflow <名>…`（S 或其後代綠才算綠，OIR 驅動器結案用）、`--failures-json <檔>` 寫失敗明細與成因類別（契約 TCS-Autopilot §9.0） |
| ❌ | 讀 rc 時接管線 | 真 rc 被吃掉（接 `tail -1` → rc=0）。mac 工具殼是 zsh：`${PIPESTATUS[0]}` 回空字串、要寫 `${pipestatus[1]}`——機制與修法住 `useMacWin.md` §C，本節不複寫 |

- 機械物＝`block_destructive_git.py` 的 `waitform_hits()`（行內豁免 `# waitform-ok: <WHY>`）。**判準有哪幾條、各判什麼，唯一真相源＝該函式 docstring**（本段刻意不複寫條列），現查：`sed -n "/^def waitform_hits/,/\"\"\"$/p" .claude/hooks/block_destructive_git.py`。
- 誠實劃界：攔截器接得住「寫出壞形態」，接不住「該掛的沒掛」（Monitor 掛沒掛不在任何指令字串裡）；「讀 rc 接管線」在 Bash 側自 DEF-200-086 起由 `waitform_hits()` 判準④守「rc 遮蔽型濾器（`tail`／`head`／`tee`…）接 `$?`」形態——`grep` 這類 rc 有語意的濾器刻意不判，小寫 `pipestatus`／`pipefail`／`# waitform-ok:` 豁免，大寫 `PIPESTATUS` 只在非 zsh 殼豁免（zsh 下讀大寫＝空字串，改判命中；DEF-200-467）——DEF-200-086；PowerShell 側另由 `lint_powershell_command.py` 守。逐筆座標見 [docs/06_quality/AutoSDD_Defect_Log.md](docs/06_quality/) 的 DEF-200-044／045／086。

### 🔴 鐵律七：並行派工前，先切「鎖的持有面」（平台無關；DEF-200-049）

一道機械鎖的**常數／史料／消費端**常住在不同檔；切給不同的包，那件事在任何單包手上都做不完，該包只能回報 `not_done`。**派工紀律**（與「並行修復波先對配額做預算」並列的前置檢查）：任務書要對每個包列出「你要動的鎖，其常數／史料／消費端分別住哪幾支檔」；三者不在同一持有面時不得派給並行包——淨減法只能由收尾單人窗口做。

#### 並行派工防互踩檢查表（掌舵者 2026-09-01 D3 裁決明文化＝DEF-101-886 的檢查表形態解）

派工前逐格勾，任一格不成立＝改單人串行或換形態派工（機械物＝`tools/tests/test_doc_loc_baseline_freshness_r60.py` 的 `TestParallelDispatchChecklistIsPinnedInClaudeMd`）：

1. **結案單線**：三本帳（缺陷／外部阻塞／結構性長債）的結案編修只准單一窗口做；並行包一律禁寫帳本。
2. **修復棒串行**：動同一鎖持有面的修復包不得並行——前一棒收工且主控親驗後才派下一棒。
3. **複審唯讀**：複審鏡全程唯讀＋禁自起背景長任務；審查期間主控不動工作樹（審查 agent 的背景子任務未確認全部結束前，視同審查窗口未關——同 session 實測：窗口誤判一次換來流程性 REJECT）。
4. **收尾單人窗口**：淨減法（刪檔／合併鎖檔／`git rm`）只准收尾單人窗口做。

🔴 **代理分支回主線一律走 `python tools/autopilot.py merge --branch <代理分支>`，不手工 merge／cherry-pick**（掌舵者 2026-11-25「真正的自動駕駛開發」；設計 `docs/02_architecture/Autopilot_Pipeline_Design.md` §3、ADR-XPLAT-018）。它在 repo 外獨立 clone 內 rebase 並跑與 pre-push 同款的全套，綠才 fast-forward 回主線；末行 `MERGE_VERDICT=`，紅就修分支後重跑（冪等）。為什麼不能只信代理交卷：代理自稱綠、卻沒跑到的守門（LOC 超限、tools/tests 過長行棘輪、帳本單列體積、缺陷號引用完整性）一律在這一步才現形——2026-11-29 同日四類全撞過。推送走 `python tools/autopilot.py push`（末行 `PUSH_VERDICT=`；推送範圍淨額棘輪逐 ref 判、帳本變更集中到尾端提交，設計 §4）；兩者從 linked worktree 執行時作用在主線工作樹。

---

## AutoClaude — 快查（完整見 [AutoClaude/CLAUDE.md](AutoClaude/CLAUDE.md)；指令在 `AutoClaude/` 下執行）

### 安裝 / 執行

> 🔴 `uv` 建的 `.venv` **內部沒有 `pip` 模組** ⇒ 一律用 `uv pip install`；extras 一律加單引號 `'.[...]'`（zsh 會對未引號的 `.[dev,notifications]` 做 filename generation 而中止整條指令）。雷區對照見 [ONBOARDING.md](ONBOARDING.md) §5。

```bash
uv pip install -e '.[dev,notifications]'   # 開發環境；另有 '.[lint]'、'.[postgres,pgvector]'
python -m autoclaude <playbook.yaml> [--config config.yaml] [--fresh]
```

### 測試 / Lint

```bash
python -m pytest tests/ -q      # 全套（🔴 基線數字唯一出處＝根層 ONBOARDING.md §7，本檔不重複數字）
PYTHONUTF8=1 lint-imports        # import-linter（契約條數 SSOT＝AutoClaude/.importlinter 的 name = 行；rc=0 即全 kept）
ruff check <改到的檔>            # 規則集 SSOT＝AutoClaude/pyproject.toml 的 [tool.ruff]；只 lint 改到的檔（整棵樹有存量債，另案）
python -m pytest tests/ -m pg_real   # 真 PG e2e（需 SD07_REAL_PG_E2E_ENABLED=true + PG DSN）
```

- 🔴 上列為 bash 形態。PowerShell **沒有** `VAR=value <指令>` 前綴語法，Windows 須寫 `$env:PYTHONUTF8=1; lint-imports`（雙平台對照見 [ONBOARDING.md](ONBOARDING.md) §7；DEF-101-513）。

### 本機 CI 對等 / Nightly（push 前全綠）

```powershell
powershell -ExecutionPolicy Bypass -File tools/install_git_hooks.ps1   # 裝 git hooks（根層 dispatcher，兩子專案閘門同時生效）
powershell -ExecutionPolicy Bypass -File tools/local_ci_gate.ps1       # 一鍵本機 CI 閘門
powershell -ExecutionPolicy Bypass -File tools/run_local_nightly.ps1   # nightly 7 stage
docker compose -f docker-compose.ci.yml up -d                          # CI 對等 PG＝第一步
python -m alembic upgrade head                                         # 🔴 第二步，缺它等同沒起 PG
```

- macOS/Linux 對等腳本已存在（`tools/local_ci_gate.sh` 等；完整雙平台對照見 [ONBOARDING.md](ONBOARDING.md) §6）。CI workflows 全數住根層 `.github/workflows/`（對照見 ONBOARDING.md §6.1）；`claude-md-budget` 閘**僅指 `AutoClaude/CLAUDE.md`**（≤400 行＋snapshot 新鮮度），根層與 AISDLC_SDD 兩份不受此閘。
- 🔴 **容器 healthy ≠ DB 已 migrate**：容器是 tmpfs，每次重建都要再 migrate，漏了時 PG 測試整批 skip、表徵近似「沒起 PG」。**憑證＝`local_ci_gate.pg_autodetect()` 回出 DSN，不是 `docker ps` healthy**；失效會在 pytest 摘要印醒目段（SSOT＝`AutoClaude/tools/local_ci_gate.py` 的 `PG_UNMIGRATED_HINT`）。

### 🔴 GitHub CI/CD 一律多 CPU 模式（掌舵者 2026-10-11 直接指令：「github CI/CD 都要使用多 CPU 模式」）

- **規則**：根層 `.github/workflows/` 每一支 workflow 的測試步驟都走平行（pytest xdist／`tools/run_root_unittests.py` 的 `parallel_shard`），**不得退回序列**；worker 數的唯一算法來源＝`tools/lib/cpu_budget.py`（headless 公式取 CI runner 核數；數字一律現查 `python tools/lib/cpu_budget.py --legs 1`，本檔不複寫），各 leg 以 `[cpu_budget] broadcast workers=N`／`[cpu_budget] xdist workers=N` 字面可稽核。本機閘門（`AISDLC_SDD/scripts/ci-gate.sh`／`.ps1`、`tools/git-hooks/pre-push`、`local_ci_gate`、nightly、`run_root_unittests.py`）吃同一份 SSOT，CI 與本機不得各算各的（DEF-200-274／289 系列）。
- **接線現況（改 workflow 前現查）**：`autoclaude-ci` 吃 `AutoClaude/pyproject.toml` 全域 addopts `-n auto --dist worksteal`＋conftest 的 `pytest_xdist_auto_num_workers`；`root-infra-ci` 以 `AUTOSDD_PARALLEL_TESTS=1` 跑 `run_root_unittests.py`，其 tools/tests 一步自 DEF-200-677 起搬到 job `root-infra-unittests`（matrix 分片，片數取 `strategy.job-total`）＋`root-infra-unittests-census`（`shard_census.py` 彙總）兩個與原 job 並行的 job，其餘輕量守門留原 job；`aisdlc-sdd-ci` 經 `ci-gate.sh` 匯出 `AUTOSDD_PARALLEL_TESTS_WORKERS`；`aisdlc-sdd-fsm-chaos-nightly` 先廣播 cpu_budget 再 `-n auto --dist worksteal`（同一 step 內設 env）；compat 兩支經 `local_ci_gate`／nightly 腳本同源。
- **唯一允許的序列例外**（各自在 workflow 內寫明 WHY，帶 `-p no:xdist -o addopts=`）：真 PG 單一資料庫的 `pg_real`、mutmut 突變（hash 衝突）、perf 量測、凍結基線 snapshot（`ci-gate.sh` xdist 允許清單只開 LATEST）。PG 在場的平行跑一律 `--dist loadgroup`（DEF-200-274 X1）。新增 job 若要序列：先在 workflow 註解寫 WHY、再登缺陷帳本，不得默默拿掉 `-n`。
- **分片規則（2026-11-15，DEF-200-593）**：單機多 CPU 吃滿後仍逼近 job 上限者（windows-compat-ci 的 tools/tests 一步原本 45 分鐘以上；root-infra-ci 的同一步於 DEF-200-677 逼近 20 分鐘 job 上限而逾時 cancelled，同規則續用，兩支 workflow 共用一套判準與一份彙總腳本），用環境變數 `AUTOSDD_TEST_SHARD=i/N` 把 `tools/run_root_unittests.py` 的派工單位切到 N 台 runner（matrix，N 取 `strategy.job-total`），每片仍 `AUTOSDD_PARALLEL_TESTS=1` 並印 `[cpu_budget] root-unittest workers=N`。切分判準（確定性 LPT、只讀 git 追蹤的種子檔）與全集級判準的處置全在 `tools/lib/suite_shard.py`：`MIN_TESTS`／收集面每片都對全集做；skip 天花板／M6 id 集合／豁免表 stale 延後到彙總 job `tools/shard_census.py` 對合併紀錄判，不得拿掉。本機 pre-push／`local_ci_gate`／nightly **不分片**（未設變數＝行為逐字不變）。新增或改名分片 job 時，workflow 鎖（`test_suite_shard.py`）要求 concurrency group 含 `matrix.shard`、彙總 job 與各片同條件收集；先讀該鎖再動 workflow。不得為縮短時間而減測試、放寬門檻或調 skip 上限；機械物＝`tools/tests/test_suite_shard.py`。macos-compat-ci 的同一步自 OI-20261208-015 起也分片（job `macos-unittests`＋`macos-unittests-census`，同一套判準與彙總腳本）；三條 workflow 的片數一律現查各自的 `matrix.shard`（本檔不複寫）。`test_suite_shard.py::NoCiLegRunsTheFullSuiteOnOneRunnerTest` 鎖住「任何 CI step 不得在單 runner 跑全集」；最重那片越過錨點時（GrowthTripwireTest）處置只有加片數、不得調高錨點。
- **本機全套全機互斥（OI-20261207-017）**：`tools/run_root_unittests.py` 全套（含 pre-push、`autopilot merge／push` 內的那一套）會取全機單套鎖 `tools/lib/suite_lock.py`，第二套印 `[suite_lock] 等待` 排隊，這是設計，不是卡住；pre-push 各 leg 合計 worker 經 `cpu_budget --reserve` 扣減、不超過核數。派並行代理時只准一支跑全套，其餘只跑受影響測試檔。
- 機械物：`tools/tests/test_cpu_budget.py`（SSOT 算法＋GAP-E：pyproject 的 `-n auto --dist worksteal` 必須存在）、`tools/tests/test_ci_gate_xdist_allowlist.py`（ci-gate 允許清單＋三處 orchestrator 的 cpu_budget 匯出段接線）。

### 架構大圖（約束）

**Hexagonal／微核心**：`core/`（Kernel + EventBus + HookSpec + `ports/`）只依賴 ports；`infra/adapters/` 具體實作；`infra/repositories/`＝DAL 三後端（File／InMemory／Pg + Dual）；`plugins/` 彼此**不可互 import**（協作走 EventBus）；`execution/playbook_runner.py` 是無業務邏輯 thin facade。Plugin／Port 清單與計數一律見 AutoClaude/CLAUDE.md 的機械生成 `[Architecture Snapshot]`（本檔不重複數字）。
狀態機閉環：INIT → PRE_RUN_VALIDATE → EXECUTE(step) →（Token Guard：≥80% `/compact`、≥90% checkpoint）→ EVALUATE →（CORRECTION／ESCALATION → 自演化）→ DONE → GOAL_SYNTHESIS。

- 架構約束以 `.importlinter` contract 機械強制（條數現查該檔）＋ LOC 分級政策：**分級表與絕對紅線唯一真相源＝`AutoClaude/tools/check_loc_budget.py`**（`LOC_TIERS`／`ABSOLUTE_LIMIT`），現查 `python AutoClaude/tools/check_loc_budget.py --json`；機械物＝`tools/tests/test_adr_xplat001_c1c2_lock.py::TestLocTierTableHasOnlyOneHome`。
- 🔴 根層護欄層（`tools/` ＋ `.claude/hooks/`）另有**自己一套分級**（SSOT 同檔：`ROOT_TOOLS_TIERS`／`SPECIAL_FILES`／hub tier，hub 成員清單只縮不長）；`SPECIAL_FILES` 棘輪雙邊咬人（門檻明顯高於現值即阻塞並要求重釘為現值）。根層 `tools/tests/` 不受 LOC 分級管轄、也不記行數帳（ADR-XPLAT-019）：某個測試類別支數變少時，提交訊息寫一行 `移除測試：<理由>`，`MIN_TESTS` 等數字由 `tools/autopilot.py merge` 寫。數字一律現查，本檔不複寫。

### 新增 Plugin 的 SOP

1. 建 `autoclaude/plugins/<feature>_plugin.py`（繼承 HookSpec，PascalCase 類別）；2. 實作對應 hook；3. 加入 `wiring._REGISTER_ORDER`，相依走 constructor 注入 ports（**禁止直接 import infra**）；4. 寫 `tests/plugins/test_<feature>.py`（coverage ≥ 90%）；5. 遵守 LOC 分級；6. Plugin 間禁止互相 import（走 EventBus）。

---

## AISDLC_SDD — 快查（完整見 [AISDLC_SDD/CLAUDE.md](AISDLC_SDD/CLAUDE.md)；使用框架前必讀 [AISDLC_SDD/AISDLC_SDD_v0.01/AISDLC_SDD_INIT.md](AISDLC_SDD/AISDLC_SDD_v0.01/AISDLC_SDD_INIT.md)）

~85% Markdown（模板／Agent／Workflow／治理規則）＋ ~15% Python runtime；各版目錄結構同構。🔴 **具體版本號與各類資產計數一律見唯一真相源 [AISDLC_SDD/FRAMEWORK_STATUS.md](AISDLC_SDD/FRAMEWORK_STATUS.md)**（機械生成、ci-gate `--check` 守新鮮），本檔不重複數字。

- 🔴 **用 SDD 流程開發子專案自身**（AutoClaude／AgentConsole／根層當 SDD 外部專案；整合輪 116）：單一 SOP＝LATEST 的 `workflow/sdd-autoclaude-bridge/SDD_AUTOCLAUDE_BRIDGE.md` §8——三件組 `SDD_ACTIVE_VERSION`／`SDD_STATE_DIR`／`SDD_PROJECT` 缺一不可、一功能一鍵（`<sub>-<slug>`）、一律從 monorepo 根啟動 claude（子目錄啟動則根 router 靜默 fail-open）、一個 hooks-ON 視窗同時只綁一個功能（規格檔 deny 看路徑子字串，會擋全 repo 的 `docs/01～03`）；阻塞態逃生口＝第二終端跑 `resume-from-escalation`，或關視窗清 `SDD_ACTIVE_VERSION`。預設 hooks-OFF（§7 三徑判準）。

### 測試 / 形式化驗證 / 本機 CI 閘門

```bash
# 在 AISDLC_SDD/ 目錄下（bash 形態；Windows 禁裸 cd，改 Push-Location … Pop-Location 同呼叫成對）：
bash scripts/ci-gate.sh              # 本機 CI 閘門：pytest(not chaos) + arch_fitness --strict
bash scripts/ci-gate.sh --full-tlc   # 另跑五軌 TLA+/TLC（需 Java）
cd AISDLC_SDD_v0.01                  # pytest.ini 位於此（僅 mac/Linux 可裸 cd）
python -m pytest tools/fsm_runtime/tests/ -m "not chaos" -q   # PR 閘門
python -m pytest tools/fsm_runtime/tests/ -m chaos            # nightly（chaos 全套）
bash tools/fsm_runtime/formal/run_tlc.sh                      # TLA+/TLC（自動下載 tla2tools.jar）
```

- pytest markers：`chaos`（PR 排除、nightly 必跑）、`tlc`（需 `SDD_RUN_TLC=1` + Java）。CI 依賴鎖版於 `AISDLC_SDD_v0.01/requirements-ci.txt`。

### 框架大圖（約束）

**FSM 驅動的閉環治理**：`tools/fsm_runtime/` 是 `SDD_FSM_ENGINE.md` 的可執行狀態機；`governance/` 的 `R-*.yaml` 規則依 FSM 狀態 lazy-load；`.claude/`（hooks + skills，含 `session_start.py`、`context_ledger_pre/post.py`、`post_commit_drift.py`）在 session／tool／commit 各層守門。違反規則＝破壞 FSM invariant → ESCALATION 或被 hook 攔下。五軌 TLA+/TLC 形式化證明有界停機；**改 `_HAPPY_PATH` 必須同步 `formal/SDD_FSM.tla` 並重跑 TLC**。
**SDD 三支柱與 SCG-0~6 閘門**：Spec-First／Design-as-Doc／Contract-Driven；標 🔴 的人工確認點不可自動跳過。
**模板規則**：`docs_template/sdd/` 的模板**不可直接改**；複製到 `docs/` 對應編號子目錄後再填寫。

---

## 現查指令速查表（本檔不複寫數字的統一出口；數字都是量測值）

| 主題 | 現查方式 |
|------|---------|
| SDD LATEST 版本 | `python AISDLC_SDD/scripts/sdd_version.py` |
| 額度門檻百分比 | `python tools/lib/quota_policy.py --print-env-example` |
| context 水位 | `python tools/session_resume_planner.py --check` |
| session 掌控現況（背景代理名冊、監督狀態、無人窗口、排程、未接手交接包、過期哨兵） | `python tools/sessionctl.py status`（唯讀；停無人窗口 `stop --window <sid>`、交接包 `handoff --list`） |
| 派背景代理後的監督（交卷／停滯／超時／額度／保溫叫醒；門檻現查 `--print-env-example`） | `python tools/sessionctl.py watch --sid <sid> --stall-min 20`（`run_in_background`、輸出導檔；末行 `WATCH_VERDICT=`；設計 ADR-XPLAT-004 §2.18） |
| 監督與轉送指標（M-W／M-F／M-S 系列；量測、不接閘門） | `python tools/probe/waste_census.py --supervision-metrics --since-days 14`（判準在 `tools/lib/wastecensus/supervision.py`） |
| 主控閒置保溫（人離開、無背景工作時掛；門檻與分鐘數現查 `--print-env-example`） | `python tools/sessionctl.py keepwarm --sid <sid>`（`run_in_background`、輸出導檔；末行 `KEEPWARM_VERDICT=`；設計 ADR-XPLAT-004 §2.19） |
| 子代理等超過 5 分鐘的指令 | `python tools/sessionctl.py runlong --out <檔> -- <argv…>` 加 `python tools/sessionctl.py waitfor --done <檔>.done --max-sec 240`（上限 255；末行 `WAITFOR_VERDICT=`） |
| 真機自驗（真 `claude -p`／真排程／真逐字稿；結果入帳） | `python tools/realverify.py list`／`run --family <家族>`（載具在 `tools/lib/realverify/`，結果帳 `docs/06_quality/RealVerify_Result_Ledger.md`） |
| 配速床趕工戳記（是否生效、剩多久） | `python tools/sessionctl.py rush --status`（開／關：`rush --hours <H> --why "<WHY>"`／`rush --off`） |
| harness autocompact 姿態 | `python tools/session_resume_planner.py --check-autocompact`（關閉時 rc=1） |
| 可派 agent 數（每次派工前） | `python tools/session_resume_planner.py --pace` |
| reset 後自動重啟排程 | `python tools/session_resume_planner.py --register-schtasks`／`--verify-schtasks`／`--remove-schtasks`（手動路徑自 DEF-200-456 修復起同樣寫續航狀態塊、醒來依 `allow_resume` 續跑；預防性武裝仍用 `--arm-sentinel`、已撞線用 `--arm-endurance`） |
| reset 視窗分佈 | `python tools/probe/reset_window_distribution.py` |
| 失誤歸因分群 | `python tools/probe/misstep_attribution.py` |
| shell 指令母體普查 | `python tools/probe/shell_command_corpus.py --summary` |
| session 違規率（事後量測，不接閘門） | `tools/probe/audit_session.py` |
| LOC 分級／絕對紅線 | `python AutoClaude/tools/check_loc_budget.py --json` |
| hook 佈線／shell form 普查 | `tools/lib/hook_wiring.py`（`SHELL_FORM_CENSUS`／`FROZEN_SHELL_FORM_MAX`） |
| hook 活性（開發機出聲層） | `tools/check_hooks_liveness.py`；正面現查 `claude -p --debug hooks`（見〈hook 載具〉） |
| 代理分支合入主線／自動駕駛推送 | `python tools/autopilot.py merge --branch <代理分支>`（末行 `MERGE_VERDICT=`）／`python tools/autopilot.py push [--dry-run]`（末行 `PUSH_VERDICT=`）；套件 `tools/lib/autopilot/`，設計 `docs/02_architecture/Autopilot_Pipeline_Design.md`（見〈鐵律七〉合入段） |
| 推送後等 CI | `python tools/ci_wait.py --commit <rev>`（背景跑、輸出導檔；不要手寫 `gh run` 輪詢迴圈，鐵律六判準⑤會擋；預設逾時 40 分，短於主控 1 小時快取壽命）；單次查詢 `--once [--since-commit <rev> --workflow <名>…]`、失敗明細 `--failures-json <檔>`；CI 非綠看板 `python tools/ci_wait.py --board [--recompute]`（唯讀） |
| 推送前閘門順序（pre-push） | `tools/git-hooks/pre-push` 先跑快層（十一支守門＋ruff），**快層任一紅即不啟動慢層與子專案 leg**，修完再推；快層全綠才並行跑慢層與各 leg（慢層內部仍累積多項失敗一次列出） |
| Token 浪費帳（量測，不接閘門） | `python tools/probe/waste_census.py --since-days 14`（零 token、只讀逐字稿；判準在 `tools/lib/wastecensus/`；收斂門檻重放 `--replay-hard-ctx`） |
| 換 session 成本量測（M-K1～M-K6、把新判準重放回真逐字稿、F／B／P_fix 校準；零 token、不接閘門） | `python tools/probe/waste_census.py --switch-metrics`（`--replay-switch`、`--calibrate-switch` 可併用；`--dump-population <json>`／`--population <json>` 存取母體快照；判準在 `tools/lib/wastecensus/sections_keep.py`，設計 `docs/02_architecture/SessionSwitch_CostModel_Design.md` §2／§7） |
| 邊界成本換手：宣告「本任務需要上下文」（到下一則真人提示自動失效；無人窗口拒絕） | `python tools/sessionctl.py hold --why "<至少 8 字>"`（`--off` 解除；判準 `tools/lib/sessionctl/hold.py`，設計 ADR-XPLAT-004 §2.20） |
| 邊界成本換手重放（把 C 列判準重放回真逐字稿；M-SW1～M-SW5；零 token、不接閘門） | `python tools/probe/waste_census.py --replay-switch-boundary --boundary human,safe,round`（`--population <快照.json>` 改吃去內容母體快照 schema v2、`--now <ISO>` 固定時間錨；判準 `tools/lib/wastecensus/boundary_replay.py`、`popv2.py`；凍結 fixture `tools/tests/fixtures/autoswitch/`） |
| 額度停工續航（park 標記、排程憑證、續航量測） | `python tools/sessionctl.py park --status`（加 `--verify` 才問排程器）；量測 `python tools/probe/waste_census.py --resume-metrics --since-days 14`（M-R1～M-R4，判準在 `tools/lib/wastecensus/resume.py`） |
| 破壞性 git 擋不到什麼 | `grep -n "擋不到" .claude/hooks/block_destructive_git.py` |
| 等待形態判準條列 | `sed -n "/^def waitform_hits/,/\"\"\"$/p" .claude/hooks/block_destructive_git.py` |
| mac 睡眠姿態 | `pmset -g custom`（不隨 clone 走，不得寫成常數） |
| AISDLC_SDD 版本／資產計數 | [AISDLC_SDD/FRAMEWORK_STATUS.md](AISDLC_SDD/FRAMEWORK_STATUS.md) |
| AutoClaude Plugin／Port 計數 | AutoClaude/CLAUDE.md 的 `[Architecture Snapshot]` |
| CI／本機 xdist worker 數（多 CPU 預算） | `python tools/lib/cpu_budget.py --legs 1`（SSOT＝`tools/lib/cpu_budget.py`；見〈GitHub CI/CD 一律多 CPU 模式〉） |
| 自我精進（SelfImproving）啟動事件——迴圈只由五類事件啟動、沒有排程 | `python tools/selfimproving.py status`（視窗開場那次由 SessionStart 簡報機械代跑、收尾由主控手跑一次；印「無事件」＝不開運轉；有事件＝依 `docs/05_development/SelfImproving_Operations_SOP.md`〈啟動條件〉判定後 `run-open`；帳本現況 `python tools/selfimproving.py check`） |

---

## 各專案權威文件快查

| 主題 | 文件 |
|------|------|
| AutoClaude 開發規範 / 模型欄位 / Architecture Snapshot | [AutoClaude/CLAUDE.md](AutoClaude/CLAUDE.md) |
| AutoClaude Sprint 脈絡 / ADR / Nightly 取證紀律 | `AutoClaude/docs/05_development/sprint_history.md`、`AutoClaude/docs/04_planning/ADR/`、`AutoClaude/docs/06_quality/Nightly_Forensic_Discipline.md` |
| AISDLC_SDD 框架入口 / 目錄規則 | [AISDLC_SDD/AISDLC_SDD_v0.01/AISDLC_SDD_INIT.md](AISDLC_SDD/AISDLC_SDD_v0.01/AISDLC_SDD_INIT.md)、`AISDLC_SDD/AISDLC_SDD_v0.01/FILE_DIRECTORY_RULES.md` |
| AISDLC_SDD 治理規則總覽（條數見 FRAMEWORK_STATUS.md） | `AISDLC_SDD/AISDLC_SDD_v0.01/governance/RULES_INDEX.md` |
| AgentConsole 架構／ADR／需求追溯矩陣／實作進度 | `AgentConsole/docs/02_architecture/Architecture.md`、`AgentConsole/docs/02_architecture/ADR-001-TechStack-Lock.md`、`AgentConsole/docs/06_quality/RTM.md`、`AgentConsole/docs/04_planning/Implementation_Plan.md` |

---

## 12-Rule Template（全域工作規則）

These rules apply to every task in this project unless explicitly overridden.

Bias: caution over speed on non-trivial work. Use judgment on trivial tasks.

### Rule 1 — Think Before Coding
- State assumptions explicitly. If uncertain, proceed with the most reasonable assumption and surface it — never guess silently.
- Present multiple interpretations when ambiguity exists, then pick one and say why.
- Push back when a simpler approach exists.

### Rule 2 — Simplicity First
- Minimum code that solves the problem. Nothing speculative.
- No features beyond what was asked. No abstractions for single-use code.
- Test: would a senior engineer say this is overcomplicated? If yes, simplify.

### Rule 3 — Surgical Changes
- Touch only what you must. Clean up only your own mess.
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor what isn't broken. Match existing style.

### Rule 4 — Goal-Driven Execution
- Define success criteria. Loop until verified.
- Don't follow steps. Define success and iterate.
- Strong success criteria let you loop independently.

### Rule 5 — Use the model only for judgment calls
- Use me for: classification, drafting, summarization, extraction.
- Do NOT use me for: routing, retries, deterministic transforms.
- If code can answer, code answers.

### Rule 6 — Token budgets are declared per task, not fixed constants
- 預算（回合・牆鐘・token）由**任務書宣告**；任務書沒宣告＝不另設 token 硬上限，但仍受 `python tools/session_resume_planner.py --pace` 的額度帶節制，實耗於交卷揭露。（OBS-SI-012：原本寫死的「每任務 4,000／每 session 30,000 tokens」與文獻查證、四方審查結構性不相容，2026-10-26 改為宣告制。）
- If approaching the declared budget, summarize and start fresh.
- Surface the breach. Do not silently overrun.

### Rule 7 — Surface conflicts, don't average them
- If two patterns contradict, pick one (more recent / more tested).
- Explain why. Flag the other for cleanup.
- Don't blend conflicting patterns.

### Rule 8 — Read before you write
- Before adding code, read exports, immediate callers, shared utilities.
- "Looks orthogonal" is dangerous. If unsure why code is structured a way, ask.

### Rule 9 — Tests verify intent, not just behavior
- Tests must encode WHY behavior matters, not just WHAT it does.
- A test that can't fail when business logic changes is wrong.

### Rule 10 — Checkpoint after every significant step
- Summarize what was done, what's verified, what's left.
- Don't continue from a state you can't describe back.
- If you lose track, stop and restate.

### Rule 11 — Match the codebase's conventions, even if you disagree
- Conformance > taste inside the codebase.
- If you genuinely think a convention is harmful, surface it. Don't fork silently.

### Rule 12 — Fail loud
- "Completed" is wrong if anything was skipped silently.
- "Tests pass" is wrong if any were skipped.
- Default to surfacing uncertainty, not hiding it.
