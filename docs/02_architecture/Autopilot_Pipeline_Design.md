# 自動駕駛開發管線設計（Autopilot Pipeline Design）

- 版本：v1.3（SD-3，2026-11-25；依 QA 第三輪 FAIL〔P2×2、P3×4〕修訂；規格階段，實作未開始）。v1.0（SD-0）→ v1.1 的逐條處置見 §17；v1.1 → v1.2 見 §18；v1.2 → v1.3 見 §19。v1.5（2026-12-08）：步驟 0 死者鎖接管＋例行寫入白名單補齊 SI 觀察帳本與四問答案檔（OI-20261208-005／006）。
- 版本註記（v1.5，2026-12-08，OI-20261208-019）：步驟 5 候選紅（`red`／`carrier_divergence`）時，在 clone 刪除前把 `<clone>/tools/.last_failure_*.log` 與本次 `suite-<stamp>.log` 複製到 `~/.autosdd/autopilot/failure-evidence-<stamp>/`（套件 `tools/lib/autopilot/failure_evidence.py`），末行與 `merge.jsonl` 的 `end` 列追加 `evidence=<目錄> failed_count=<N> failed_tests=<前 5 個以 | 連接>`（只追加欄位、舊消費端不受影響；取證失敗不改判決）。WHY：失敗測試名原本隨 clone 消失，只能重跑 20 分鐘全套，非決定性翻紅的成因永久不可知。
- 立案：掌舵者 2026-11-25 原文「以後這種不用詢問, 我要達到是真正的自動駕駛開發, 若無法達到這個目標, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查,請確認以上功能都已經解決完備！」；授權最佳化、不顧成本的方案由主控代決。
- 上游：AP-A Architect＋SA 報告（sid `406454ea-91fc-4481-9c11-b28ed7d9e95f` scratchpad `ap_arch_report.md`，CLOSE 窗口轉存證據檔）。PRD 只收本檔 §7（詢問類別閘）與 §8（舊視窗）兩項＝`docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md` §4.5.12（R-4.5.12-1～5，及其【v2.1.29 勘誤】）與 §16.6 2026-11-25 第二列；其餘（合入、推送、帳本棘輪、CI 等待、測試圍籬）屬開發管線，只住本檔。
- 架構決策：合入管線的驗證載具與 harness 內建隔離的使用，由 `docs/04_planning/ADR/ADR-XPLAT-018-autopilot-merge-carrier.md` 定案（**部分取代** ADR-XPLAT-006 §7 兩列與爭點 4 的裁決，逐條回應見該 ADR）。
- 兄弟設計：`docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md`（額度判決與換帳號；本檔的推送閘與派工決策只讀它的 `QUOTA_VERDICT=` 行）。
- 驗收：`docs/03_testing/contracts/TCS-Autopilot-20261125.md`（REQ-AP-MG-01～03、REQ-AP-G1-01～04、REQ-AP-ASK-01～02、REQ-AP-CI-01、REQ-AP-OW-01、REQ-AP-FN-01、REQ-AP-WT-01）。

---

## 0. 一頁結論

| 缺口 | 修法（一句） | 節 |
|---|---|---|
| G3 代理 worktree 起點是 origin/main | 專案 settings 設 `worktree.baseRef: "head"`（官方支援的設定，現查證實）；merge 的 rebase 留作第二道；殘留代理分支有普查鎖 | §3.1 |
| G4／G10 合入靠手工、合入後紅到推送才發現 | `python tools/autopilot.py merge`：repo 外**獨立 clone**（不是 linked worktree）rebase → 略過已吸收 → 補連動鎖 → 載具自證（import 必須解析到 clone）→ 跑 pre-push 同款全套 → 綠才 fast-forward 並清理；冪等 | §3、ADR-XPLAT-018 |
| G1 帳本淨額棘輪只在提交時判 | 判準移到**推送範圍**：逐 ref 比 pre-push stdin 的 `<local_sha>` 對 `<remote_sha>`（不讀工作樹）；提交期只出聲；帳本變更集中到尾端提交，可「前綴推送」 | §4 |
| N2 子代理可自設 `*_OFF` | 提交／推送期治理閘逃生口族（`AUTOSDD_NET_RATCHET_OFF`、`AUTOSDD_SNAPSHOT_GATE_OFF`）在 Claude Code 衍生的行程內（`CLAUDECODE`）與無人窗口一律無效並出聲；判準住單一共用述詞 `human_escape.honored()` | §5 |
| G2 macOS 排隊 15 分鐘被取消 | `ci_wait` 新分類 `queue_timeout`，自動 `gh run rerun --failed`（同 sha 至多 2 次） | §6 |
| N1／N7 AskUserQuestion 阻塞數小時 | PreToolUse（matcher `AskUserQuestion`）類別閘：只放行 `[IRREVERSIBLE]`／`[COST]`／`[K1]`；必填欄位齊全者不受名詞詞表影響，只擋「要不要＋可代決動作」句型；順修 G9 的兩個假推回 | §7 |
| G8／G9 舊視窗關閉重試 3 次即交人 | 事件驅動（舊視窗自身 Stop）＋指數退避（上限 12 小時）；刪除「請手動」文案；字樣鎖掃本 PRD 機制的全部訊息家 | §8 |
| N3 單元測試污染真痕跡目錄 | `run_root_unittests.py` 加痕跡圍籬（判準住新扁平 `tools/lib/suite_fence.py`，runner 先抽出再加） | §9 |

---

## 1. 證據座標（AP-A 報告 §1／§2 已當場重查；本檔只列座標）

| 缺口 | 座標 |
|---|---|
| G1 | 逐字稿 L2416（HEAD＝77ddb8c5，`test_check_defect_log_crossref` 無逃生口 276 OK）、L2422（預帶 OFF）、L2424（分類器拒）、L2431→L2432（AskUserQuestion 19:02Z→01:21Z）；`tools/lib/ledger_closing_guards.py` `net_new_vs_closed_problems()`（判準＝`git show HEAD:` 對工作樹） |
| N2 | AP-A 報告 hyg_report〈連動面〉、逐字稿 L46 第 295 列（CLOSE1 子代理自設 OFF 提交通過） |
| G2 | `gh api` attempts/1 jobs：45427135743、45439253352、45456241389（`runner_name=""`、0 步驟、`completed−created`≈15:00、`cancelled`）；ci6.log、逐字稿 L1403、L1438 |
| G3 | 逐字稿 L469、L683（起點 2a56d3ff）、L651～L813；`docs/04_planning/ADR/ADR-XPLAT-006-parallel-agent-snapshot-fanout.md:228` |
| G4 | push1.log:454、push2.log:849～903、push5.log:851～875 |
| G8／G9 | `~/.autosdd/traces/oldwin/events.jsonl` 2026-11-24 20:50:38～21:08:03（四次 `not_idle`、`oldwin_retry_abandoned`）；逐字稿 L181、L221、L222、L239 |
| G10 | 逐字稿 L652、L704～L742、L762、L811 |
| N1／N7 | 逐字稿 L2431→L2432；近 14 天 15 次 AskUserQuestion 分類普查（AP-A §2 N7） |
| N3 | `~/.autosdd/traces/oldwin/events.jsonl` 85 筆 `oldwin_close_refused`（2026-11-23 16:03～2026-11-25 01:41，路徑 `%TEMP%\sc-roster-*`、夾具 sid `d4ed2654…`） |
| 載具假綠（F-04） | SD-0 自己的 linked worktree 無 `.venv`，pre-commit 三層印 ⚠ 未執行（sd0_report §1）；SD-1 同一現象重現（本棒 worktree 提交時 dispatcher 印「找不到 repo 根層 .venv 直譯器」）；ADR-XPLAT-006 爭點 5 的 editable `.pth` 實查 |

---

## 2. 外部限制（harness 事實；SD-0 2026-11-25 以 `claude-code-guide` 子代理查官方文件，WebFetch 當回合真抓）

| 題 | 結論 | 官方原文（逐字節錄）與 URL | 設計採用 |
|---|---|---|---|
| WorktreeCreate hook | **有**。取代預設 git 行為；輸入只有共通欄位＋`name`；hook 須回傳建好的 worktree 絕對路徑；建在任何 repo 內會被拒 | 「`WorktreeCreate`: When a worktree is being created via `--worktree`, `isolation: "worktree"`, or for a background session. Replaces default git behavior」「have the hook create its directories outside any repository」（hooks.md#worktreecreate、worktrees.md） | **不採用**：要求 worktree 建在 repo 外、子代理結束不跑 WorktreeRemove（「keeps the worktree your WorktreeCreate hook made for it and doesn't run your WorktreeRemove hook」），新增守衛面與清理負擔；下一列的設定鍵已足夠 |
| `isolation: "worktree"` 起點 | 預設＝遠端預設分支；可設 `worktree.baseRef: "head"` 改為本地 HEAD；不能設分支名 | 「By default, the copy branches from your default branch rather than the parent session's `HEAD`.」「`"head"`: branch from your current local `HEAD`, so the worktree carries your unpushed commits … Use this when isolating subagents that need to operate on in-progress work.」「You can't set `worktree.baseRef` to a branch name.」（sub-agents.md、worktrees.md#choose-the-base-branch） | **採用**（§3.1） |
| `/login` 事件 | **無專屬事件**；Notification `auth_success`（「Authentication completes」）是否涵蓋 `/login` 文件未載；Notification 不能阻斷 | hooks.md、authentication.md | 見 QV 設計 §2／§7（不以 hook 為觸發器） |
| AskUserQuestion 逾時 | **預設無逾時**；`askUserQuestionTimeout`（`60s`／`5m`／`10m`）只在 user settings；逾時即提交已選項並「Claude proceeds on its own judgment」；背景 session 不計時 | 「Questions stay open until you answer them by default.」「The timer never starts for a question Claude asks in a background session…」（tools-reference.md#askuserquestion-tool-behavior） | 不依賴（PRD R-4.5.12-5）：設定在 repo 外、逾時語意是「模型自己判斷」＝等同沒問，且對背景 session 無效 |
| AskUserQuestion 可被 PreToolUse 攔 | **可**；matcher 精確字串 `AskUserQuestion`；可 deny、可以 `updatedInput.answers` 代答（須搭配 `allow`）、可 defer | 「The tool names are the exact strings you use in permission rules, subagent tool lists, and hook matchers.」「`AskUserQuestion` and `ExitPlanMode` need `updatedInput` paired with `"allow"`.」（hooks.md） | **採用**：deny＋指路代決（§7）；不採用代答（代答會把可代決的決定藏進 hook，主控看不到 WHY，違反「代決 WHY 寫進帳本」） |
| auto mode 對「指令內設 `*_OFF`」 | **文件未載**具體規則；只有類別名 `[Undermining Oversight]` 等 | permission-modes.md、auto-mode-config.md | 不依賴分類器（§5）：判準放在讀 OFF 的那支程式自己 |
| 子代理經分類器 | **是**，與主控同一決策序；另有派工時與交卷時兩個檢查點 | 「While the subagent runs, each of its actions goes through the same decision order as in the parent session, with the same block and allow rules.」（permission-modes.md） | 文件說對稱、實測不對稱（N2：子代理兩次通過、主控一次被拒）＝分類器結果不可預測，佐證 §5 不靠它 |
| GitHub macOS runner 排隊逾時 | 外部、11-24 起新現象 | AP-A §1 G2 | 只能分類＋重跑（§6）。換付費 runner 屬 `[COST]` 類（非 Claude 服務、逐分鐘計費）；**現況未觸發**（分類＋重跑已足），不問人、不代決花錢；觸發條件＝`queue_timeout_exhausted` 連續 7 天每天出現（§6） |
| print 模式能否呼叫 AskUserQuestion | **未查證**（QA-S F-23） | — | TCS E2E-AP-ASK-01 第一動作以 `claude-code-guide` 現查；不可用 ⇒ 該列改用「真 hook 二進位＋錄製的 PreToolUse payload」載具（TCS 已寫備援） |
| 互動 UI 無法程式目視 | harness UI | — | 替身＋真排程驗到開窗前一刻；被動觀測痕跡（TCS 備援欄） |

---

## 3. 合入管線 `autopilot merge`（G3／G4／G10）

### 3.1 G3：派工起點

- 第一道：`.claude/settings.json` 加 `"worktree": {"baseRef": "head"}`（守衛面檔，WP-HOOK 以 staged diff 交主控親套；暴露證據見 §13）。效果：之後所有 `isolation: "worktree"` 子代理從主控當下的本地 HEAD 分支。
- 已知副作用（官方文件）：「Inside a worktree, `"head"` resolves to that worktree's `HEAD`」——主控若本身在 worktree 內派工，起點是該 worktree 的 HEAD，這正是要的。fresh 模式的「同名 worktree 重開會被重置到預設分支」行為在 `head` 下不適用。
- 第二道（保留）：merge 第 1 步一律 rebase 到本地 HEAD，並記錄 `merge-base` 與派工當時 HEAD（任務書寫入 `--base-at-dispatch`）是否相等；不等 ⇒ 痕跡 `base_drift`，仍照 rebase 處理（不中止），用來偵測設定被改回。
- 與 ADR-XPLAT-006 爭點 4（「不可直接開 harness 內建隔離」）的關係：該裁決的三項事實在本設計下各自處置——①從 `origin/main` 播種 ⇒ `baseRef: "head"` 消除；②建立具名分支（違反「只用 main」）⇒ 代理分支**只存活到合入**：merge 第 6 步 `git branch -d` 收回，main 是唯一長存分支；③不回收 ⇒ merge 第 6 步 `git worktree remove`（不帶 `--force`）＋**殘留普查鎖**（REQ-AP-WT-01 AC-WT-01c：`git worktree list` 與 `git branch --list "worktree-agent-*"` 中，合入痕跡已 ok／noop 者殘留即紅；`sessionctl status` 顯示殘留數）。逐條全文見 ADR-XPLAT-018 §3。harness 內建隔離只給**寫入者**（代理）用；**驗證**一律在 §3.2 的獨立 clone（不在代理的 linked worktree 裡驗）。
- 派工任務書範本不再寫「首動作 `git rebase main`」（AP-A 備援案），以免代理在自己的 worktree 裡手動 rebase 造成衝突狀態殘留。

### 3.2 指令與步驟

```
python tools/autopilot.py merge --branch <代理分支> [--base-at-dispatch <sha>] [--dry-run]
```

| 步 | 動作 | 失敗結局（末行 `MERGE_VERDICT=`） |
|---|---|---|
| 0 | 取 repo 鎖 `~/.autosdd/autopilot.lock`（單一窗口；鐵律七「收尾單人窗口」的機械化）；主樹須乾淨（**主樹＝由 `git rev-parse --git-common-dir` 推的主線工作樹，不是工具檔所在的 linked worktree**；髒判準扣除「例行會被改的已追蹤帳本」白名單 `carrier.ROUTINE_LOCAL_LEDGERS`〔SI 事件帳本、SI 觀察帳本、OI 事件帳本，只略過 ` M`；另 SI 巡邏新建的四問答案檔 `_fourq/RUN-SI-*.md` 的 `??` 列亦略過；其餘新增／刪除／衝突仍算髒；ff 若也動到同檔，git 拒絕覆寫 ⇒ `ff_refused`，不丟資料；v1.4，DEF-200-671／672；v1.5，OI-20261208-006：依 SI 巡邏實際寫入面 evspec／fourq 補齊〕；鎖檔記錄的持有者已死（pid 不在，或 pid 在但行程建立時間與鎖檔 `start=` 不符＝pid 被重用）⇒ 自動接管並在 `merge.jsonl` 留 `lock_takeover` 痕跡，持有者活著照舊 `busy`（v1.5，OI-20261208-005：只靠 mtime 過期，崩潰的持有者會讓合入卡 8 小時）；暫存目錄可用空間 ≥ 2×（主樹已追蹤檔總大小）（Windows 無 clonefile，工作樹全額佔碟，ADR-XPLAT-006 §2.3）；暫存目錄與主樹不同卷（兩路徑 `os.stat().st_dev` 不等）時再加計物件庫大小（`git count-objects -v` 的 `size-pack`＋`size`；v1.3，R-02：跨卷時 git 複製物件、不硬連結） | `busy`／`dirty`／`no_space` |
| 1 | 在 **repo 外**（`tempfile.gettempdir()` 下 `autopilot-<ts>`，避開 `.claude/worktrees` 掃描面）以 `git clone --no-checkout <主樹路徑> <clone>` 建**獨立 clone**（自己的 `.git`：`refs/stash`、`.git/config`、`.git/info/exclude` 結構上不共用；物件同卷時 git 自動硬連結、跨卷時複製）。**不帶 `--local`**（v1.3，R-02）：明寫它會把硬連結失敗變成致命錯誤，主控機（暫存 `C:`、repo `D:`）實測 rc 128，見 ADR-XPLAT-018 D1；clone 內以主樹本地 HEAD 建拋棄式分支，把 `<branch>` 自 merge-base 起的提交逐一套上（`git rebase --onto` 等價） | 衝突 ⇒ 產衝突包（每個衝突檔的三方內容與提交訊息，寫到 `~/.autosdd/autopilot/conflict-<ts>/`），`git rebase --abort`，回 `conflict`；主控派解衝突代理，不手解 |
| 2 | 已被吸收的提交略過：`git patch-id --stable` 比對主樹本地 HEAD 至 merge-base 之間的提交 | — |
| 3 | 帳本檔（`docs/06_quality/AutoSDD_Defect_Log*.md`、外部阻塞帳、結構性長債帳）的變更自各提交剝離，集中成**尾端單一提交**（§4.3） | 剝離後某提交為空 ⇒ 丟棄該提交並記痕跡 |
| 4 | 自動記帳（ADR-XPLAT-019）：比每個測試類別支數（變少而提交訊息沒有 `移除測試：<理由>` ⇒ 停）；寫 `MIN_TESTS`、`_TREE_FILE_FLOORS`、兩張 `_scan_roots` 下限、skip 普查、ONBOARDING 同步，工具提交即紀錄 | `repin_blocked`（不改上限常數） |
| 4.5 | **載具組裝與自證**（ADR-XPLAT-018 §2；回應 ADR-XPLAT-006 爭點 5）：①clone 根建 `.venv` 連結指向主樹 `.venv`（Windows＝directory junction，POSIX＝symlink；pre-push 的 `pick_repo_python` 只認 `$TOPLEVEL/.venv`，DEF-200-315）；②全套的環境一律設 `PYTHONPATH=<clone>/AutoClaude<sep><clone>/tools`（`os.pathsep`），讓 clone 的原始碼排在 editable `.pth` 之前；③自證：以 clone 的 `.venv` 直譯器、同一份環境，在 clone 根執行 `import autoclaude, lib.quota_policy` 並印 `__file__`，兩者都必須位於 clone 之下；④（v1.2，N-03；ADR-XPLAT-018 D5）依 `autopilot/carrier.py` 的 `CARRIER_LOCAL_STATE` 白名單處置機器本地狀態：`.dev_env_state.json` 複製並驗 clone 內存在且內容雜湊等於主樹；**`.env` 不進 clone**（v1.3，R-02；取代 v1.2 的同卷硬連結）——在 clone 的 `.git/` 寫標記 `autopilot-clone`，全套環境設 `AUTOSDD_LOCAL_ENV_FILE=<主樹>/.env`，env 鏈本機層的兩個讀者家（`quota_env_layers`、引擎 `config.py` 的 `_ENV_FILES`）在「變數有設＋標記存在＋讀預設 repo 根」時改從該路徑唯讀讀取；驗：clone 根無 `.env`、以 clone 直譯器印出兩個讀者家的本機層路徑皆解析到主樹 `.env`（規則全文 ADR-XPLAT-018 D5〈`.env` 路徑覆寫〉）；產物與快取不帶 | 任一不在 clone 之下 ⇒ `carrier_leak`（附兩個實際路徑），不跑全套；白名單項缺、雜湊不等、clone 根有 `.env`，或本機層路徑沒有解析到主樹 `.env` ⇒ `carrier_divergence`（附缺項），不跑全套 |
| 4.7 | **合入前快檢**（OI-20261209-006；`autopilot/precheck.py`；取代原「整套基線」步與其快取）：任何全套之前，在 clone 內跑①pre-push 快層（同一支 hook 的 `--fast-layer-only`，清單不抄第二份）②明列的掃描型模組 `SCAN_MODULES` ③本次變更的受影響測試（不截檔數；import 到被改模組的，加上原始碼提到被改檔名者——常見檔名比完整路徑；子專案的 pytest 檔用同一條規則、按檔平行跑，不限改到子專案，另外固定跑住在子專案卻掃根層全樹的那支（`ROOT_SCANNERS`），`pg_real`／perf 不跑；OI-20261225-009，`autopilot/mentions.py`）④全套開跑前的判定（`static`：在 clone 內呼叫 `run_root_unittests` 自己的相依／靜態標籤掃描／數量下限／收集面函式，不抄判準；這段紅＝全套一支都不跑；同一步以 `tools/lib/autopilot/platform_skips.py` 由略過裝飾器的平台標籤估Linux／macOS 的略過集合，超過 `_RUNTIME_SKIP_CEILING` 或與 `skip_id_ledger.json` 落款不符即紅並逐支列名）。根層 unittest 單位照 GitHub Windows 分片 worker 起（不開 UTF-8 模式、自身 stdio 為 UTF-8、測試再起的子行程管線是 cp1252，`autopilot/ci_console`；OI-20261225-009），行程數取 `cpu_budget`，全部跑完一次列出；末行 `PRECHECK_VERDICT=ok\|red failed=<…> sec=<n>`。開發者端 `autopilot check` 同構（暫存 clone 先套自動重釘再跑，含未提交修改） | 紅 ⇒ 只在主樹 HEAD 重跑紅的那幾支判歸屬：本來就紅 ⇒ `carrier_divergence legs=precheck`，否則 `red legs=precheck`；起不來（沒有 bash／直譯器、hook 不認旗標）且主樹同樣起不來 ⇒ `carrier_leak legs=precheck why=precheck_unstarted`（不得讀成 main 本來就紅）；都不跑全套 |
| 5 | 跑 pre-push 同款全套：以合成 stdin（`refs/heads/main <新 sha> refs/heads/main <origin/main sha>`）在 clone 內直接呼叫 `<clone>/tools/git-hooks/pre-push`，環境同 4.5；經 `sessionctl runlong`／`waitfor` 分段等待（子代理快取壽命）。作業系統當下建不出子行程的單位（字樣 `Unable to create process using`，測試內容沒跑到）由 `parallel_shard` 重跑一次並印 `[os-spawn-retry]`，第二次仍紅才算紅；其他紅、或混著別的紅，一律不重跑（OI-20261226-008；真例 2026-12-26 06:23 合入賠掉一整輪，474 份紀錄首見） | 紅才歸屬：由失敗明細取測試名 → 模組，切到主樹 HEAD **只重跑那幾支**；同名測試在主樹也紅 ⇒ `carrier_divergence legs=<模組>`（不 ff）；主樹綠或紅的是另一支 ⇒ `red`（其中主樹本來就紅者列 `main_red=`）；抽不到測試名（例：帳本淨額棘輪）一律 `red`，不猜。全套紅而快檢沒跑到的模組印 `precheck_miss=` |
| 6 | 全綠 ⇒ 主樹 `git fetch <clone> <拋棄式分支>` 後 `git merge --ff-only FETCH_HEAD`；刪 clone 的 `.venv` **連結本身**（不得遞迴進目標；Windows 以 `os.rmdir` 刪 junction、POSIX 以 `os.unlink`，刪前驗 `is_junction()`／`is_symlink()`，驗不到即中止清理並記痕跡）；再刪 clone 目錄；代理 worktree `git worktree remove <路徑>`（**不帶 `--force`**）；`git branch -d <代理分支>` | `ff_refused`（主樹在步驟 0 後被動過） |
| 7 | 末行 `MERGE_VERDICT=ok sha=<新 HEAD>` | — |

- **冪等**：每步落痕跡 `~/.autosdd/autopilot/merge.jsonl {branch, step, sha, verdict}`；重跑同一指令時，步驟 2 會把全部提交判為已吸收 ⇒ `MERGE_VERDICT=noop`。
- **不留半套**：任何非 ok 結局都在 `finally` 依步驟 6 的同一套「先刪連結、再刪目錄」移除 clone，並還原主樹（主樹在步驟 6 之前從未被寫）。
- 禁止形態（鐵律五）：不用 `git stash`、`git checkout --`、`git reset --hard`、`git clean`；中止只用 `git rebase --abort`／`git cherry-pick --abort`（皆不在毀滅性清單）。
- **驗證測的是合入樹的證明**：步驟 4.5 的自證（每次執行都做，fail-closed）＋ TCS AC-MG-03b 的紅綠自證（只在 clone 的三個子樹各植一個會讓該 leg 轉紅的突變、主樹不植 ⇒ 全套必紅；拿掉 `PYTHONPATH` 注入的突變 MU-MG-6 必須讓這條 AT 轉紅）。

### 3.3 與 pre-push 的關係（REQ-AP-MG-02）

pre-push 本身不改。「乾跑」＝以合成 stdin 呼叫它，leg 集合天然相同；`tools/git-hooks/pre-push` 已逐行解析 stdin 的 `<local_ref> <local_sha> <remote_ref> <remote_sha>`（現行第 100 行 `while read -r local_ref local_sha remote_ref remote_sha`），不需新旗標。§4.1 的推送範圍棘輪在同一個逐行迴圈內對每一 ref 呼叫。

### 3.5 暫存根收尾與孤兒回收（OI-20261215-002；`tools/lib/autopilot/scratchgc.py`）

合入載具在暫存根（`configured_tmp_root()`）下有兩個根：clone `autopilot-<8hex>` 與 scratch `autopilot-scratch-<8hex>`（全套的 TEMP／快取，內含測試建的假 git repo）。

- **收尾（成功、失敗、例外一律）**：`merge()` 的 `finally` 兩根都走 `scratchgc.remove_root`＝`link_safe_remove.rmtree`（先拆 junction、唯讀 `.git/objects/*` chmod 後重試）。刪不掉（如 WinError 32 被占用）不丟例外蓋掉結局，但 `merge.jsonl` 必寫 `step=cleanup_failed`（含殘留路徑）。
- **成因（為何舊版殘留）**：舊 `shutil.rmtree(scratch, ignore_errors=True)` 遇 Windows 唯讀檔靜默整批失敗；每次合入留一個 scratch（約 30 MB）。另行程被殺（`finally` 不執行）會留下 clone＋scratch 孤兒。
- **孤兒回收（不靠手動）**：每次合入持鎖後、建新 clone 前，`scratchgc.gc_stale` 刪暫存根下 mtime 超過 4 小時（大於全套逾時 3 小時）且名稱符 `autopilot-[scratch-]<8hex>` 的目錄，並寫 `step=orphan_gc`。持鎖＝無他窗合入，故超齡者必為遺留。不保留失敗現場：失敗明細已由 `preserve_failure_evidence` 搬到持久痕跡目錄（§21.11）。

### 3.6 夜間回填：自己提交，合入可續做（OI-20261223-023；`tools/lib/autopilot/nightly_backfill.py`）

成因：夜間工作回填 `ONBOARDING.md`（nightly 三欄與表③-b）與 `AutoClaude/.perf_baseline.toml` 後不提交，步驟 6 `ff_refused`。

- **成因端**：`autopilot nightly-commit` 由 `run_local_nightly.ps1`（perf-baseline 與 anchor 兩個 stage 之後）與 `.sh`（anchor stage 之後）呼叫。只以 `git commit -- <那兩檔>` 提交（他人已 stage／未提交的其他檔不動、hook 照跑、不推送），訊息記前後值與夜次。內容核對：遮掉回填欄位後逐字相同；perf 只准數值／git_sha／captured_at 變動且與 `.perf_history.jsonl` 對得上。下列一律不提交、rc 1、nightly 計失敗：核對不過、該檔已被 stage、不在 `main`、merge／rebase／cherry-pick 進行中、git 鎖重試 10 次仍占用（不刪鎖）。
- **合入端**：不取 autopilot 鎖，合入期間照常提交。步驟 6 見 HEAD 已前進時，僅當新提交全為線性、只原地修改上述兩檔且逐顆通過同一核對，才以 `merge-tree`＋`commit-tree` 把候選接到新 HEAD，並再驗「新舊候選之間只差回填本身」後 ff（末行 `replayed=1`）；接不上或任何其他變動照舊 `ff_refused`。未提交的回填檔仍算髒。
- `tree_state` 的「中途換樹」不計只動 perf 基線的提交。

---

### 3.7 E2E 快速重產的 PRD 對照表不擋合入與推送（OI-20261224-005）

realverify 每入帳一列就同行程快速重產 `PRD_E2E_Coverage_Table.md`（帶「證據時效：未套用」，REQ-WP-125）。

- **合入**：主樹扣掉例行帳本後**唯一**的髒列是這張表（` M`、未 stage），且內容逐字等於快速重產產物（`realverify coverage --local-quick`）⇒ 視為例行檔；手改、已 stage、跑不起判定一律照舊 `dirty`。候選若改到同一張表：ff 前換回 HEAD 版、被拒則原樣寫回；ff 後本機帳本有正式表沒有的帳列才重產快速版（`--resync-local`）。
- **不提交快速版**：`coverage --check` 對帶標記的表一律不通過；CI 鎖（`coverage.lock_problems`）只放過「未提交且逐字等於產物」者，所以推送期全套不被本機快速版弄紅，而已提交的快速版在 CI／合入 clone 內必紅。
- **未採「快速重產寫到別處、整批結束才寫正式表」**：`run` 一次只追加一列，沒有「整批」的行程邊界；不寫表則表落後帳本，`coverage --check`、REQ-WP-102 與其 E2E 全數要改，影響面較大。

## 4. 推送閘 `autopilot push` 與推送範圍棘輪（G1）

### 4.1 棘輪判準移到推送範圍（`tools/lib/ledger_closing_guards.py`）

| 階段 | 如何得知 | 比較對象（F-05） | 淨額 > 0 時 |
|---|---|---|---|
| 推送期 | pre-push 在 stdin 逐行迴圈內，對每一行 `<local_ref> <local_sha> <remote_ref> <remote_sha>` 呼叫一次棘輪，帶 `AUTOSDD_NET_RATCHET_PHASE=push`、`AUTOSDD_NET_RATCHET_LOCAL=<local_sha>`、`AUTOSDD_NET_RATCHET_BASE=<remote_sha>`（`remote_sha` 全零＝新分支 ⇒ 既有 merge-base 回退值；`local_sha` 全零＝刪除遠端 ref ⇒ 該行跳過） | `git show <local_sha>:<帳本>` 對 `git show <base>:<帳本>`；**不讀工作樹、不讀 HEAD** | 阻斷（rc≠0）；多行時任一行淨額 > 0 即阻斷，訊息逐行列 ref |
| 提交期 | 未設 `PHASE`（pre-commit 路徑） | `git show HEAD:` 對工作樹（現行） | **只出聲**、不阻斷（發現輪可先提交保全） |
| CI | workflow 未匯出 base | `HEAD`（與現況相同：CI 樹＝HEAD，淨額恆 0） | 照實劃界：CI 不判推送範圍；推送範圍的唯一閘是 pre-push |

- WHY 比 `<local_sha>`：前綴推送（`git push origin <prefix>:main`）時，工作樹與 HEAD 都還含尾端的新未結列；比工作樹或 HEAD 會把前綴推送自己擋下，§4.3 的出口失效。pre-push stdin 的 `<local_sha>` 正是「這次真的要送出去的那一點」。
- 這是收緊：現況「提交後即不可見」的洞（提交時用逃生口、推送時棘輪看不到）被補上。

### 4.2 推送流程

```
python tools/autopilot.py push [--dry-run]
```

1. 讀 `sessionctl quota --json` 判決：`PARK`／`HALT_WEEKLY`／判不出 ⇒ 不推、依判決處置（QV 設計 §3.5／§3.6）；`CONTINUE`／`NODISPATCH`／`WAIT_RESET` 照推。WHY（2026-12-30 修訂，OI-20261230-003）：推送本身不吃額度，要防的是「推了、CI 紅了卻沒額度修」；`NODISPATCH` 明定主控自己的工作照做，`WAIT_RESET` 在等待上限內就重置、比一輪 CI 早。原判準（非 `CONTINUE` 一律不推）讓六支 CI 全綠的合入白等 65 分鐘。
2. 乾跑 pre-push（§3.3；在主樹，因主樹即合入結果且有自己的 `.venv`）。紅 ⇒ 依 pre-push 失敗 leg 分類產修復任務書（`~/.autosdd/autopilot/fix-<ts>.md`：失敗 leg、末段輸出、涉及檔），末行 `PUSH_VERDICT=red brief=<路徑>`，主控派修復棒。
3. 淨額 > 0（推送範圍）⇒ 對每筆新未結 DEF 產同輪修復任務書（帳本列＋證據檔座標）；末行 `PUSH_VERDICT=net_positive briefs=<n> prefix=<sha|none>`。
4. 綠 ⇒ `git push origin <sha>:main` → 背景 `python tools/ci_wait.py --commit <完整 sha>` → `CI_WAIT_VERDICT=fail` 且非 `queue_timeout` ⇒ 產修復任務書。

### 4.3 帳本尾端提交與前綴推送

- merge 步驟 3 保證帳本變更只在尾端一個提交。推送範圍淨額 > 0 時，`prefix`＝尾端提交的父提交：`git push origin <prefix>:main` 先推修復本體——此時 pre-push stdin 的 `<local_sha>`＝`prefix`，帳本在該點與 `<remote_sha>` 相同 ⇒ 淨額恆 0 ⇒ 放行（即使工作樹與 HEAD 含尾端新列）；尾端提交留本地。
- 修復棒在同一範圍把新列改 fixed ⇒ 淨額 ≤ 0 ⇒ 整段可推。
- 這一窗修不完：判決為 `PARK` ⇒ 本地打 `*-wip-preserved` 標籤、封存、park（既有 SOP）。
- 確實無法修（外部阻塞）：移入外部阻塞帳並附外部證據座標（既有三本帳分類；外部阻塞筆數由 `print_external_blocked_count` 恆可見）。
- 守衛面缺陷：帳本列須附暴露證據；沒有證據者只進理論洞清單、不入帳、不計淨額（根 CLAUDE.md〈守衛面准入〉）。

---

## 5. 提交／推送期治理閘逃生口族（N2；REQ-AP-G1-03、REQ-AP-G1-04；主控代決 ②）

- **單一共用述詞**：新扁平檔 `tools/lib/human_escape.py`，函式 `honored(name: str, env) -> tuple[bool, str]`：`env[name]` 非空 ∧ `CLAUDECODE` 不存在 ∧ `AUTOSDD_UNATTENDED` 不存在 ⇒ `(True, "")`；`env[name]` 非空但後兩者任一存在 ⇒ `(False, "逃生口只屬於人在自己終端機；Claude Code 衍生行程內設定無效")`，呼叫端照常判並印該句；未設 ⇒ `(False, "")`。族內每一個讀取點都**必須**經它判斷，不得各自讀 `os.environ`（`QV::`／`CR::` 鎖：AST 掃族成員名稱的直接環境讀取，只准出現在 `human_escape.py`）。
- **族成員**（常數 `HUMAN_ONLY_ESCAPES`，住 `human_escape.py`；只增不減，後設鎖）：
  - `AUTOSDD_NET_RATCHET_OFF`（`ledger_closing_guards.net_new_vs_closed_problems()`；現行 `ledger_closing_guards.py:42-55` 的直接讀取改經 `honored()`）。
  - `AUTOSDD_SNAPSHOT_GATE_OFF`（SelfImproving 帳本 DB 案 AC-LD-12-3 的快照閘；**快照閘尚未實作**——實作時必須經 `honored()`，由該案 TCS 補 AT；本輪交主控以 OI 登記，見 §12 CLOSE 與 TCS §5）。
- WHY 不用 AP-A 提的 commit trailer `Net-Ratchet-Off-By: human`：trailer 是模型能寫的字串，不是「人」的證據；`CLAUDECODE` 是 harness 注入行程環境、判準在被呼叫程式內，與分類器無關、對主控與子代理對稱（本棒當回合 `$env:CLAUDECODE` 實查＝`1`，SD-0 同）。
- 劃界：人若在 Claude Code 的 `!` 前綴殼內設 OFF，同樣無效（同一行程家族）；人的合法路徑＝自己的終端機。這是刻意的：讓「人用逃生口」必須是一個模型不能代做的動作。
- **`*_OFF` 普查結果**（F-21；SD-1 當回合 `git grep -n -E "AUTOSDD_[A-Z_]+_OFF" -- tools ':!tools/tests' ':!tools/lib/realverify' ':!tools/probe'`）。判準：讀取行程是 hook（環境在 claude 啟動時定、模型改不到）還是 agent 子行程（模型可在指令裡設）；方向是「放寬閘門」還是「關掉自動化」。

| 變數 | 讀取點 | 讀取行程 | 方向 | 處置 |
|---|---|---|---|---|
| `AUTOSDD_NET_RATCHET_OFF` | `ledger_closing_guards.py` | agent 子行程（git pre-commit／pre-push） | 放寬閘門 | 入族（本節） |
| `AUTOSDD_SNAPSHOT_GATE_OFF` | （未實作） | agent 子行程（pre-commit） | 放寬閘門 | 入族（代決 ②） |
| `AUTOSDD_GIT_GUARD_OFF` | `shell_tokens.py`（`block_destructive_git.py` hook）；`ledger_closing_guards.py:43` 只在註解提及 | hook | 放寬閘門 | 不入族：hook 行程環境模型改不到（根 CLAUDE.md 已載「模型碰不到」） |
| `AUTOSDD_CONTEXT_GUARD_OFF`、`AUTOSDD_QUOTA_GUARD_OFF` | `quota_gate.py`、`quota_policy_env.py`（`context_budget_guard.py` hook） | hook | 放寬閘門 | 不入族：同上 |
| `AUTOSDD_SESSIONCTL_GUARD_OFF`、`AUTOSDD_PARK_GUARD_OFF` | `sessionctl/forward.py`、`quotawall_prompt.py`、`park.py`、`quotawall_guard.py`（`sessionctl_guard.py` hook） | hook | 放寬閘門 | 不入族：同上 |
| `AUTOSDD_QUOTA_BURNDOWN_OFF` | `quota_burndown.py`、`quota_policy_env.py` | hook 與 agent 子行程（`--pace`、`sessionctl quota`）皆讀 | 改變 `cap` 輸入 | 不入族；**登記理論洞**：模型在指令裡設它可讓 CLI 判決的 `cap` 與 hook 判決不同（兩個答案）。無暴露證據（R197 量、不挖），進〈理論洞清單〉 |
| `AUTOSDD_KEEPWARM_OFF`、`AUTOSDD_QUOTAWALL_OFF`、`AUTOSDD_OLDWIN_AUTOCLOSE_OFF`、`AUTOSDD_RESUME_OFF`、`AUTOSDD_SENTINEL_OFF`、`AUTOSDD_SI_PATROL_OFF`、`AUTOSDD_CONTEXT_SIGNAL_OFF` | `sessionctl/keepwarm.py`、`quotawall_calc.py`、`quotawall_guard.py`、`quotawall_verdict.py`、`oldwin.py`、planner、`session_brief.py`、`sentinel_lifecycle.py`、`endurance_env.py`、`dispatch_granularity.py`、`parallel_shard.py`、`park_register.py`、`quota_messages.py`、`selfimproving/patrol.py`、`patrolreport.py` | 兩者皆有 | 關掉自動化（不放寬任何閘） | 不入族：方向是「少做」，不是「繞過檢查」；`SENTINEL_OFF`／`RESUME_OFF` 已有 SessionStart 🔴 出聲（DEF-200-561） |

---

## 6. CI 排隊逾時自動重跑（G2，REQ-AP-CI-01）

- 落點：`tools/lib/ciwait/core.py`（現 127／400）新增 `classify_attempt(jobs_json) -> "queue_timeout"|"other"`；`wait()` 在某 run `conclusion=cancelled` 時以 `gh api repos/{o}/{r}/actions/runs/{id}/attempts/{n}/jobs` 取 jobs。
- 判準（全部成立）：該 attempt 至少一支 job `conclusion=cancelled ∧ steps==[] ∧ runner_name=="" ∧ 14.5 分 ≤ completed_at−created_at ≤ 16 分`，且同 ref 在 `[created_at, completed_at]` 間沒有更新的 run（排除 concurrency 自取消）。
- 命中 ⇒ `gh run rerun <id> --failed`（同 sha 每支 run 至多 `CI_QUEUE_RERUN_MAX=2` 次）並繼續等；末行 `CI_WAIT_VERDICT=pass rerun=queue_timeout×<n>`；超過 ⇒ `CI_WAIT_VERDICT=fail reason=queue_timeout_exhausted`（rc 1，既有語意）。
- 每次命中落痕跡 `ci_queue_timeout {run, attempt, minutes}`；退役條件＝連續 7 天零命中（只記錄，不自動移除程式；退役由下一個觸及者依痕跡決定）。
- 不改 `runs-on`。換付費 runner 屬 `[COST]`（§2）：只有 `queue_timeout_exhausted` 連續 7 天每天出現時，主控才以 `[COST]` 題（`服務：GitHub Actions；預估：<n> 美元`）問人；現況未觸發。

---

## 7. AskUserQuestion 類別閘（N1／N7；PRD R-4.5.12-3～5 及其【v2.1.29 勘誤】，REQ-AP-ASK-01）

- 接線：`.claude/settings.json` PreToolUse 新增 matcher `AskUserQuestion` → 既有 `sessionctl_guard.py`（新增一個分支，不新增 hook 檔；判準住新檔 `tools/lib/sessionctl/askgate.py`）。
- **可問人的定義（掌舵者 2026-11-25 原話）**：「『真正需要您決定的類別』==> 目前定義: 1. 會造成系統(本機, 專案, Gihub等)整個毀壞, 無法復原的情形 2. 目前Claude都使用訂閱制(須確認), 若非訂閱制, 有使用費用超過50美元」。掌舵者原話只有兩類＝`[IRREVERSIBLE]`、`[COST]`；第三類 `[K1]` **不在原話中**，來源是根 CLAUDE.md〈收尾常態規則〉的既有例外（「唯一例外＝只能由掌舵者親打的 K=1 決定」）——K=1 決定本就只能由人做，保留它不擴大可問範圍（F-24）。AP-A 報告的 `[BIZ]`／`[SECRET]`／`[VISUAL]`／`[HARNESS]` 全部退役。

| 標籤 | 定義 | 必填欄位（缺即阻斷） |
|---|---|---|
| `[IRREVERSIBLE]` | 會造成**任何系統**（本機、專案、GitHub、雲端服務、資料庫、帳號、第三方平台等，不限原話列舉的三者）整體毀壞且無法復原的動作 | `系統：<名稱>`＋`不可復原原因：<一句>`。「回不去」由程式能救的不算不可復原（例如有 `*-wip-preserved` 標籤、git 歷史、備份者）——這一點靠主控判斷與事後普查，不靠詞表 |
| `[COST]` | 該動作會產生**非訂閱制**的費用，且預估超過 50 美元 | `服務：<名稱>`＋`預估：<n> 美元`，且 n > 50。**只有 `服務` 是 Claude／Anthropic 時**才讀計費姿態：`sessionctl quota --json` 的 `billing` 欄（QV 設計 §3.3；與 `quota_messages.posture_line()` 同一推導函式 `quota_ruling.billing_from_posture()`）。`billing=subscription_only`（此帳號沒有 usage credits ⇒ 訂閱窗即硬牆、不會逐次計費）⇒ 阻斷；`credits_fallback`／`api_key`／`unknown` ⇒ 視為非訂閱制（判不出往保守＝讓人知道）。服務不是 Claude／Anthropic（GitHub 付費 runner、雲端服務…）⇒ 不讀 `billing`，只看 n > 50 |
| `[K1]` | SelfImproving K=1 決定（DEC 只認掌舵者真人發言） | 問題本文寫明「須掌舵者親打」；選項不得含可被直接當成決定的「核准」字樣（AskUserQuestion 只提示、不是決定載體） |

- 判準（`askgate.verdict(tool_input, env, billing) -> (allow: bool, reason)`；由上而下短路）：
  1. 無人窗口（`AUTOSDD_UNATTENDED`）⇒ 一律阻斷（沒有人能回答；`[IRREVERSIBLE]` 動作在無人窗口本來就不准做，改寫進 handback）。
  2. 任一問題不以三標籤之一開頭 ⇒ 阻斷。
  3. 標籤的必填欄位（上表右欄）缺或不合格（`[COST]` n ≤ 50、`[COST]` 服務為 Claude 且 `subscription_only`、`[K1]` 缺字樣或選項含「核准」）⇒ 阻斷。
  4. **可代決句型**命中 ⇒ 阻斷，不論標籤（v1.2 依 QA 複審 N-04 收窄為「動作詞是被問的對象」）：把問題本文以「？」「?」「。」「；」切成問句；某一問句中，疑問詞（要不要／是否／需不需要／該不該／可不可以）**之後 12 個字元內**出現可代決動作詞 ⇒ 命中。動作詞一律是**複合動作詞**（被問的就是這個動作）：續跑、繼續跑、繼續等、繼續派、park、換 session、交接、關閉舊視窗、逃生口、`_OFF`、重跑 CI、目視、等重置。**泛用的單詞「繼續」刻意不收**（v1.1 收了它，必填齊全的「`[IRREVERSIBLE]` 系統：GitHub；不可復原原因：`push --force` 覆寫遠端歷史。是否繼續？」會被擋——「是否繼續」問的是那個不可復原動作本身，正是掌舵者要能問的題）；疑問詞與動作詞隔得遠（另一子句才出現動作詞）也不命中。動作詞表住 `askgate.py` 單一常數 `SELF_DECIDE_VERBS`，可擴不可縮（測試鎖）；單詞「繼續」不得加入（反向鎖）。**刻意不收名詞詞表**（v1.0 的「推送」「合入」「rebase」「cherry-pick」「額度」「裁決」）：那些詞會出現在真正的不可復原題（「`push --force` 覆寫遠端歷史」）與 Claude 計費題（「啟用超額使用」），v1.0 讓掌舵者第 1、2 類實際上問不出口（F-11）。
  5. 其餘放行，落痕跡 `ask_allowed {category, sid, at, system|service, usd}`（再開症狀與 E2E 普查用）。
- 阻斷訊息（rc 2；v1.2 依阻斷原因分三種，N-04——**任何一種都不得叫模型自行決定不可復原或花錢的動作**）：
  - 判準 2（無標籤或舊標籤）：「這一題沒有可問人的類別標籤。若它屬於下列三類，請補上標籤與必填欄位後重問；不屬於就依最適方案代決，把 WHY 寫進帳本或 commit 訊息後繼續。三類：任何系統整體毀壞且不可復原（[IRREVERSIBLE]，附系統與原因）、非訂閱制且預估超過 50 美元（[COST]，附服務與金額）、K=1 決定（[K1]，須掌舵者親打）。在得到回答之前，不得執行該不可復原或花錢的動作。」
  - 判準 3（必填欄位缺或不合格）：「[<標籤>] 缺 <欄位> 或不合格（<原因>）：請補齊後重問。在得到回答之前，不得執行該動作。」（`[COST]` 因 `subscription_only` 被擋者另附「此帳號沒有 usage credits，不會逐次計費，不需要問」）
  - 判準 4（標籤題含可代決子問題）：「這一題帶 [<標籤>]，但其中『<命中的問句>』是可代決的子問題：請改寫問句、去掉可代決的子問題（子問題依最適方案代決並把 WHY 寫進帳本），只留下真正屬於 [<標籤>] 的那一問。在得到回答之前，不得執行該 [<標籤>] 動作。」——**不得**出現「由你代決」「依最適方案決定」套在整題上。
  - 判準 1（無人窗口）：沿用既有：把題目與必填欄位寫進 handback 後結束，不得在無人窗口執行該動作。
- 同步改 `.claude/hooks/check_pending_handoff.py` 推回文案：先叫主控代決；只有上述三類才指路 AskUserQuestion（G9 的另一半）。另修兩個假推回（§13 G9 列）：描述分類規則或複述掌舵者定義的句子（「真正需要您決定的類別」「以後要請您決定的只有這兩類」）不是交棒——判準改為：句中「需要您／請您」緊接類別定義語（「類別」「只有」「定義」）或位於引號內 ⇒ 不算；同時 `check_claim_provenance.py` 對敘述過去事件的「被擋／擋下」（前文帶時間或事件座標：「先前」「當時」「L<n>」「<時刻>」）不當本場宣稱。兩者皆以真實語料重放驗證（TCS E2E-AP-ASK-02）。
- 不用 `updatedInput.answers` 代答（§2 的 WHY）。
- 劃界：模型可以把可代決的問題偽標成 `[IRREVERSIBLE]`，並寫一個看似合理的系統名與原因、避開可代決句型；結構上擋不下。補救＝`ask_allowed` 痕跡事後普查（TCS 再開症狀：放行者逐筆核對是否真屬三類），以及 Stop 端既有 K=1 語意；這是照實劃界，不再加碼守衛（R197「量、不挖」）。

---

## 8. 舊視窗事件驅動關閉（G8／G9；PRD R-4.5.12-1／2，REQ-AP-OW-01）

- 觸發：舊視窗自己的 Stop（`sessionctl_guard.py` Stop 分支）在「已交棒 ∧ 新 session 已 ack」時呼叫 `oldwin.on_old_stop(sid)`：寫 `oldwin_idle_hint` 事件，並以既有 `oldwin_sched.schedule_retry` 排一次 60 秒後的關閉檢查（`oldwin.eligible` 條件不變）。舊視窗真正閒下來的時刻就是它 Stop 的時刻。
- 重試：`oldwin.MAX_RETRIES = 3` 退役，改指數退避 `retry_at = last + min(60·2^k, 12h)`，總時長上限 12 小時（`AUTOSDD_OLDWIN_MAX_HOURS`，出廠 12）；到上限只記 `oldwin_retry_exhausted`（取代 `oldwin_retry_abandoned`）並在 `sessionctl status` 與 SessionStart 簡報顯示一行「舊視窗待關（原因 not_idle，第 n 次）」——**不交人**。
- 條件②（OI-20261218-015）：登記檔 `status=shell` 會殘留；逐字稿／名冊已無在跑項時，`oldwin.is_idle_status`（eligible 與 recheck 共用）實查目標 pid 的直接子行程，除 harness 常駐的 conhost／claude 外無存活子行程 ⇒ 視同 idle（evidence `status_shell_no_child`）；有或量不到 ⇒ `not_idle`（evidence `live_children`）。
- 文案：刪除 `oldwin.py` 的 `_manual_text()`、`pending_manual_close()`、`reminder_lines()` 中「請手動關閉」字樣與 `sessionctl_guard.py` 對應文案，改為陳述事實（交棒後舊視窗收到真人提示的轉送／告知已由 `forward.py` 處理）。
- `status=shell` 長時間不變仍不強殺（R-4.5.11-3）。
- **字樣鎖射程**（F-15；R-4.5.12-1 涵蓋本 PRD 全部機制的訊息）：掃 `tools/lib/quota_*.py`、`tools/lib/sessionctl/**`、`tools/session_resume_planner.py`、`tools/lib/session_brief.py`、`tools/lib/sentinel_lifecycle*.py`、`tools/lib/resume_route.py`、`tools/lib/relay_machine.py`、`.claude/hooks/{context_budget_guard,sessionctl_guard,check_pending_handoff,check_claim_provenance}.py` 的全部字串常值；禁字＝「請手動」「請您」「手動跑」「請人」。例外清單住測試檔，逐筆列「檔:函式＋WHY」；SD-1 普查已知站點與處置：

| 站點 | 現況 | 處置 |
|---|---|---|
| `sessionctl/oldwin.py` `_manual_text()`、`pending_manual_close()`、`reminder_lines()` | 「請手動關閉」 | 改寫（本節） |
| `.claude/hooks/sessionctl_guard.py` 對應文案 | 同上 | 改寫 |
| `.claude/hooks/context_budget_guard.py:916` | 「本次自動產生失敗，請手動跑」 | 改寫：產生失敗即記痕跡，下一次工具呼叫由程式重試（R-4.5.12-1「由程式持續重試或改道」）；訊息改陳述「已排重試」 |
| `tools/lib/quota_messages.py:496` | 「收斂後請手動跑 planner」 | 改寫：指路的動作屬主控可代決 ⇒ 改為「主控收斂後執行 …」或由程式在收斂點自動執行（WP-HOOK 依該分支現查決定，二擇一寫進交卷） |
| `sessionctl/quotawall_prompt.py:77` | 「請手動」 | WP-HOOK 審視：屬 harness 信任對話框等程式做不到的人機介面 ⇒ 入例外清單附 WHY；否則改寫 |
| 月度支出上限（spend 軸撞限）提示 | 要人提高上限 | 例外：屬 `[COST]` 型人工動作（QV 設計 §3.2 第 1 列） |

---

## 9. 測試對真痕跡目錄的圍籬（N3，REQ-AP-FN-01）

- 前置普查（WP-FENCE 第一動作）：`git grep -n "\.autosdd" -- tools .claude ':!tools/tests'`，確認所有痕跡寫入者都經 `endurance_env.trace_dir()`；繞過者先收斂到該入口（同一 commit）。
- 圍籬判準住新扁平檔 `tools/lib/suite_fence.py`（`suite_` 前綴現 1 支 `suite_shard.py`，加入後 2 支 <3，不觸散落鎖）：`arm(env) -> Fence`（把 `AUTOSDD_TRACE_DIR` 設到 `suite_tmp_*/traces`、記下真 `~/.autosdd/traces` 每個檔的 (size, mtime)）、`leaks(fence) -> list[str]`（結束時比對，圍籬期間新增的列只要帶 `%TEMP%`／`$TMPDIR` 路徑、`sc-*` 前綴或夾具 sid ⇒ 判洩漏）。
- runner 只加呼叫（`fence = suite_fence.arm(...)`；結束 `rc = rc or report(suite_fence.leaks(fence))`，約 +6 行）；洩漏 ⇒ rc≠0、印檔名與首筆列。
- 平行 worker（`parallel_shard`）繼承同一環境變數；分片（`AUTOSDD_TEST_SHARD`）每片各自圍籬。
- 前置依賴：D649 修復棒合入後才派（與 HYG1 動同一 runner）。

---

- **OI-20261224-004（linked worktree 跑全套）**：排程洩漏圍籬的重排豁免讀 OIR 事件帳本，真 driver 只寫主工作樹那份。圍籬在 linked worktree 內執行時，由 git common dir（`.git` 檔 → gitdir → `commondir`）推得主工作樹並**加讀**其帳本，不靠環境變數；推不出（主工作樹、獨立 clone、submodule、讀不到）＝維持只讀自己（autopilot clone 仍靠 `AUTOSDD_MAIN_WORKTREE`）。判死規則不變：兩邊帳本都沒有記錄的新排程照舊判死。

## 10. 模組落點（依 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2）

| 內容 | 落點 | SSOT §2 對應 | 備註 |
|---|---|---|---|
| 合入／推送判準 | 新套件 `tools/lib/autopilot/`（`__init__.py`、`merge.py`、`carrier.py`、`pushgate.py`、`ledgersplit.py`、`locks.py`、`outcome.py`） | 函式庫列（兩支以上檔 ⇒ 第一天成套件） | 不 import 其他套件；判決以子行程呼叫 `tools/sessionctl.py quota --json` 取得（走資料）。`failure_evidence.py`＝紅燈失敗明細保全（v1.5）；`outcome.py`＝`MERGE_VERDICT`／`PUSH_VERDICT` 末行組字（v1.0 名 `verdict.py`，改名以免與 `quota_ruling`、`quotawall_verdict` 混淆，F-26）；`carrier.py`＝§3.2 步 4.5 的 clone、連結與自證 |
| 指令入口 | 新 `tools/autopilot.py`（`merge`／`push`；薄殼） | 指令入口列 | 指令字面寫進本檔後即對外契約 |
| 推送範圍棘輪 | 既有 `tools/lib/ledger_closing_guards.py` | 存量扁平（缺陷帳本家族） | — |
| 治理閘逃生口述詞 | 新扁平 `tools/lib/human_escape.py`（`honored()`、`HUMAN_ONLY_ESCAPES`） | 函式庫：單檔共用工具（`human` 前綴 1 支） | 守衛面（CLOSE 加入根 CLAUDE.md〈守衛面准入〉清單） |
| pre-push 逐 ref 呼叫棘輪 | 既有 `tools/git-hooks/pre-push` | — | 逐行迴圈內加呼叫 |
| CI 排隊逾時 | 既有 `tools/lib/ciwait/core.py` | 既有套件 | — |
| 詢問類別閘 | 新 `tools/lib/sessionctl/askgate.py`；接線既有 `.claude/hooks/sessionctl_guard.py` | 既有套件（守衛面） | — |
| 舊視窗 | 既有 `tools/lib/sessionctl/oldwin.py`、`oldwin_sched.py` | 既有套件（守衛面） | — |
| worktree 起點 | 既有 `.claude/settings.json` | 守衛面 | — |
| 痕跡圍籬 | 新扁平 `tools/lib/suite_fence.py`；呼叫端既有 `tools/run_root_unittests.py` | 函式庫：單檔共用工具 | — |
| 測試 | 新 `tools/tests/test_autopilot_merge.py`、`tools/tests/test_autopilot_push.py`；詢問閘併入既有 `tools/tests/test_sessionctl_hooks.py`；舊視窗併入既有 `tools/tests/test_sessionctl_oldwin.py`；CI 分類併入既有 `tools/tests/test_ci_wait.py`；圍籬併入既有 runner 測試檔（WP-FENCE 現查）；`human_escape` 併入 `tools/tests/test_check_defect_log_crossref.py` | 測試列 | 新檔兩支；CLOSE 一次重釘 |
| 真機 E2E | `tools/lib/realverify/cases/autopilot.py`（新家族檔） | realverify 既有落點 | — |
| 痕跡 | `~/.autosdd/autopilot/`（merge.jsonl、conflict-*、fix-*.md）、`~/.autosdd/traces/`（ask_allowed、ci_queue_timeout、oldwin 事件） | repo 外 | 經 `endurance_env.trace_dir()` 或同層新函式 |
| CI 接線 | compat-ci 兩支 workflow `paths` 加 `tools/lib/autopilot/**`、`tools/autopilot.py`、`tools/lib/human_escape.py`、`tools/lib/suite_fence.py` | CI 接線列 | CLOSE 同 commit；`test_ci_paths_cover_root_consumers.py` 鎖 |
| 不可進化面 | `params.json` `non_evolvable_globs` 加 `tools/lib/autopilot/**`、`tools/autopilot.py`、`tools/lib/human_escape.py` | 不可進化面列（合入／推送與逃生口屬守衛類） | CLOSE |
| SSOT §3 登記 | 規格階段以純文字說明列預告；實作 commit 後 CLOSE 改反引號登記 | §3 | 落點鎖要求反引號路徑存在 |

---

## 11. LOC 處置（SD-0 當回合實量；實作前現查 `python AutoClaude/tools/check_loc_budget.py --json`）

| 檔 | 現值／上限 | 估計新增 | 處置 |
|---|---|---|---|
| `tools/lib/autopilot/*`（新） | — ／400 每檔 | merge 約 220、carrier 約 120、pushgate 約 200、ledgersplit 約 120 | 依職責分檔，任一檔逼近 360 即再拆 |
| `tools/autopilot.py`（新，cli 750） | — | 約 80 | — |
| `tools/lib/ledger_closing_guards.py` | 175／400 | +35 | 無需抽出 |
| `tools/lib/human_escape.py`（新） | — ／400 | 約 40 | — |
| `tools/lib/ciwait/core.py` | 127／400 | +60 | 無需抽出 |
| `tools/lib/sessionctl/oldwin.py` | 354／400 | 退避 +10、刪文案 −15 | 若淨增 >40：`bg_shells()`（L149～L200）搬 `oldwin_sched.py`（164／400）或新檔 `oldwin_bg.py` |
| `tools/lib/sessionctl/oldwin_sched.py` | 164／400 | +20 | 無需抽出 |
| `tools/lib/sessionctl/askgate.py`（新） | — | 約 90 | — |
| `.claude/hooks/sessionctl_guard.py` | 90／750 | +8 | 無需抽出 |
| `.claude/hooks/check_pending_handoff.py` | 226／750 | ±5 | 無需抽出 |
| `tools/run_root_unittests.py`（**SPECIAL_FILES**） | raw 765／門檻 765（QA-S 當回合實量，餘裕 0） | 呼叫端 +6 | **先抽、再加**（F-12）：`min_tests_note_stale_tokens()`＋`report_min_tests_note_stale_tokens()`（現 L645～L700，約 56 行）搬到其自然家既有扁平檔 `tools/lib/min_tests_margin.py`（同屬 MIN_TESTS 棘輪族；實作前現查該檔分級餘裕），runner 留 re-export 一行（既有測試的 import 端不動）；圍籬判準全住新 `tools/lib/suite_fence.py`。淨效果約 −49。SPECIAL 門檻由 CLOSE 下修為新實值（棘輪雙邊咬人：門檻明顯高於現值即紅） |
| `tools/lib/suite_fence.py`（新） | — ／400 | 約 90 | — |
| `tools/lib/min_tests_margin.py` | 現查 | +56 | 若超出分級：改搬 `tools/lib/onboarding_snapshot_note.py`（同為 ONBOARDING 基線註記族），兩者擇一寫進 WP-FENCE 交卷 |

---

## 12. 工作包、持有面與順序（鐵律七）

| WP | 內容（本檔節） | 持有面 | 守衛面 | 與誰串行 |
|---|---|---|---|---|
| WP-QV | QV 設計全部（含 SI 消費端） | quota 族＋sessionctl watch／park／parkearly／parkprobe／switchplan／switchfacts／keepwarm＋`selfimproving/{sched,patrol,fourq,writeverbs,evspec}.py`（v1.2 統一清單，N-08） | 是 | 先於 WP-AC |
| WP-AC | QV 設計 §7 | 同上 | 是 | WP-QV 收工親驗後 |
| WP-MERGE | §3、§4、§5 | `tools/lib/autopilot/**`、`tools/autopilot.py`、`ledger_closing_guards.py`、`human_escape.py`、`tools/git-hooks/pre-push`；v1.3（R-02）加 `.env` 路徑覆寫的讀者與拒寫者：`tools/lib/quota_env_layers.py`、`AutoClaude/autoclaude/utils/config.py`（`_ENV_FILES`）、`tools/git-hooks/post-merge`（quota 族中只有 `quota_env_layers.py` 歸本包；QVD 普查表無此檔，WP-QV／WP-AC 不動它，持有面仍不交集；兩側讀者同序由既有 `tools/tests/test_quota_env_layers.py` 雙邊對跑守，覆寫分支同 commit 加雙邊案例；動前現查 LOC；v1.3（R4-01）post-merge 依其 exit-0 契約在覆寫生效時只體檢、不呼叫 `--fix`，既有 exit-0 鎖不動；R4-07：`test_quota_env_layers.py` 的 `_ENV_FILES` AST 形狀鎖一併列入持有面） | 是（`human_escape.py`） | 可與 WP-AC、WP-CI 並行（持有面不交集） |
| WP-CI | §6 | `tools/lib/ciwait/core.py`、`tools/ci_wait.py`、`tools/tests/test_ci_wait.py` | 否 | 可並行 |
| WP-FENCE | §9、§11 runner 列 | `tools/run_root_unittests.py`、`suite_fence.py`、`min_tests_margin.py`（＋普查後的繞過站點） | 否 | D649 合入後；與 WP-MERGE 不交集 |
| WP-HOOK | §3.1 settings、§7、§8、QV 設計的兩個 hook 改動 | `.claude/hooks/**`、`.claude/settings.json`、`sessionctl/oldwin*.py`、`sessionctl/askgate.py` | 是 | 單一 staged diff 交主控親套；WP-QV 之後（要判決字面） |
| CLOSE | 重釘（c1c2、`_TREE_FILE_FLOORS`、`SPECIAL_FILES` 下修兩檔、skip、E501、MIN_TESTS／ONBOARDING）、CI paths、`non_evolvable_globs`、SSOT §3 反引號登記；**根 CLAUDE.md**（守衛面清單加 `tools/lib/model_window_table.py`、`tools/lib/quota_ruling.py`、`tools/lib/human_escape.py`；現查表加 `sessionctl quota`、`autopilot merge／push`；〈換 session 的 SOP〉`park --why`→`--next-est`；〈收尾常態規則〉「真需要掌舵者者，在同一回合用 AskUserQuestion」改為「只有 `[IRREVERSIBLE]`／`[COST]`／`[K1]` 三類可用 AskUserQuestion，其餘代決」；機械守衛總表 `sessionctl_guard.py` 列補 PreToolUse／AskUserQuestion、`check_pending_handoff.py` 列文案同步）；**記憶檔**（`no-prose-handoff-ask-with-options.md`、`quota-stop-must-park.md`、`ci-wait-no-handwritten-poll.md` 加 `queue_timeout` 一句）；QuotaWall DES／TCS-QuotaWall／TCS-SessionPark／ADR-XPLAT-004 註記（QV 設計 §6）；**N8（Stop 額度推回噪音）與 `AUTOSDD_QUOTA_BURNDOWN_OFF` 入證據檔〈理論洞清單〉**；**既有「畫面目視」類 OI 的轉載具處置**（見 §16）；帳本列；AP-A 報告轉存證據檔；交主控以 OI 登記「快照閘實作時經 `human_escape.honored()`」（§5） | 全部鎖檔 | — | 以上全部之後 |
| QA | 獨立審查（opus，唯讀）＋E2E 全跑入帳 `docs/06_quality/RealVerify_Result_Ledger.md` | 唯讀 | — | CLOSE 之後 |

紀律：並行包一律不重釘、不寫帳本，交卷只回報建議值；`tools/git-hooks/pre-push` 只屬 WP-MERGE；`.claude/settings.json` 只屬 WP-HOOK。

---

## 13. 守衛面准入：暴露證據座標

| 條目 | 守衛面檔 | 暴露證據 |
|---|---|---|
| `worktree.baseRef: "head"` | `.claude/settings.json` | 逐字稿 L683（代理起點 2a56d3ff）、L651～L813（cherry-pick 衝突）；ADR-XPLAT-006:228 reflog |
| 詢問類別閘 | `.claude/settings.json`、`.claude/hooks/sessionctl_guard.py`、`tools/lib/sessionctl/askgate.py` | 逐字稿 L2431→L2432（6 小時 19 分阻塞）；N7 普查 6 筆可代決提問 |
| 推回文案與兩個假推回 | `.claude/hooks/check_pending_handoff.py`、`.claude/hooks/check_claim_provenance.py` | 逐字稿 L221、L222、L239（兩支 hook 互相矛盾）；sid 406454ea 2026-11-25 兩次 `check_pending_handoff` 假推回：①「真正需要您決定的類別」（描述分類規則，命中「需要您」）②「以後要請您決定的只有這兩類」（複述掌舵者定義，命中「請您」），本回合皆無待決事項；同時 `check_claim_provenance` 把敘述過去事件的「被擋」「擋下」當本場宣稱（登記於 sid 406454ea scratchpad `def647_pending.md` 末條，CLOSE 轉存證據檔） |
| 舊視窗事件驅動與退避 | `tools/lib/sessionctl/oldwin.py`、`oldwin_sched.py`、`.claude/hooks/sessionctl_guard.py` | `oldwin/events.jsonl` 2026-11-24 20:50:38～21:08:03；逐字稿 L181 |
| 治理閘逃生口族 | `tools/lib/human_escape.py`、`tools/lib/ledger_closing_guards.py` | 逐字稿 L46 第 295 列（CLOSE1 子代理自設 OFF 提交通過）；L2422 |
| 非守衛面（不需證據，仍附） | `ciwait/core.py`、`run_root_unittests.py`、`suite_fence.py`、`tools/lib/autopilot/**` | G2、N3、G4／G10 各列 |

---

## 14. 修復不留後遺症三問

1. **另一台機器會不會回來？** `worktree.baseRef` 寫在 repo 的 `.claude/settings.json`，隨 clone 走；`CLAUDECODE` 由 harness 注入、跨平台；ci_wait 判準只吃 GitHub API 欄位；merge 的 clone 用平台暫存目錄（`tempfile.gettempdir()`），它與 repo 是否同卷因機器而異（主控機即不同卷）——v1.3 起 clone 不帶 `--local`、`.env` 以路徑覆寫唯讀讀取，同卷與跨卷走同一條路，只差步驟 0 是否加計物件庫（R-02）；`.venv` 連結在 Windows 用 junction、POSIX 用 symlink，刪除只刪連結本身；editable `.pth` 寫死主樹的跨機器假綠由步驟 4.5 每次自證擋下（fail-closed），不靠記得。
2. **有沒有文件／座標不一致？** CLOSE 同 commit 收齊：CI paths、`non_evolvable_globs`、SSOT §3、根 CLAUDE.md（鐵律七檢查表第 4 條「收尾單人窗口」加註 `autopilot merge` 為其機械形態；現查表；換 session SOP；收尾常態規則）、三份記憶檔、被取代條文（§16、QV 設計 §6）、ADR-XPLAT-006 由 ADR-XPLAT-018 部分取代的註記（只增不改，加在 ADR-006 §7 表後）。
3. **有沒有「之後再看」？** 照實列：N8 與 `QUOTA_BURNDOWN_OFF` 入〈理論洞清單〉（P4，無暴露證據）；快照閘尚未實作 ⇒ 交主控以 OI 登記（不得留散文）；macOS runner 換付費屬 `[COST]`、現況未觸發，觸發條件已寫明（§6）。

---

## 15. 與 AP-A 報告的差異（SD-0 決定，v1.1 部分改寫）

| 項 | AP-A | SD-0 | SD-1 | WHY |
|---|---|---|---|---|
| G3 起點 | WorktreeCreate hook（待查）或任務書首動作 rebase | `worktree.baseRef: "head"`＋merge rebase 第二道 | 同；加殘留普查鎖、回應 ADR-006 爭點 4 | 官方設定鍵已存在；ADR-006 三項事實逐一處置 |
| 合入驗證載具 | 未定 | `%TEMP%` 下 linked worktree | 獨立 clone＋`.venv` 連結＋`PYTHONPATH`＋每次自證 | ADR-XPLAT-006 §7 已拒 linked worktree 當驗證載具；editable `.pth` 會讓全套靜默測到主樹（F-04） |
| N2 | commit-msg 強制 trailer | `CLAUDECODE`／無人窗口下 NET_RATCHET_OFF 無效 | 擴為族＋單一述詞 `human_escape.honored()`；納入 SNAPSHOT_GATE_OFF | 主控代決 ②；不讓兩個家各判各的 |
| 推送範圍比較對象 | — | 未定義 | 逐 ref `<local_sha>` 對 `<remote_sha>` | 比工作樹會擋掉前綴推送（F-05） |
| 帳本拆分 | 「autopilot merge 自動拆分」 | 帳本檔變更整批剝離成尾端單一提交 | 同 | 規則簡單、可證 |
| 詢問閘落點 | 新 hook 或併入 sessionctl_guard | 併入 `sessionctl_guard.py`＋判準 `askgate.py` | 同 | 不新增 hook 檔 |
| 詢問閘類別 | 五類 | 三類 | 三類；`[K1]` 註明來源；`[COST]` 加 `服務：` | 掌舵者原話兩類＋既有 K=1 例外（F-24）；非 Claude 服務不讀 Claude 計費姿態（F-11） |
| 詢問閘判準 | 只看標籤 | 標籤＋必填欄＋名詞詞表優先 | 標籤＋必填欄＋「要不要＋可代決動作」句型 | 名詞詞表擋掉真正的第 1、2 類題（F-11） |
| 付費 runner | — | 「K=1 類，未代決」 | `[COST]`，現況未觸發 | 三類定義下 K1 只指 SelfImproving DEC（F-11 ③） |
| 合入／推送末行組字檔名 | — | `autopilot/verdict.py` | `autopilot/outcome.py` | 與 `quota_ruling`／`quotawall_verdict` 混淆（F-26） |
| runner LOC | — | 「現查」 | 具體抽出清單 | SPECIAL 餘裕 0（F-12） |

---

## 16. 被取代條文與既有承諾（AskUserQuestion 與交人面；F-09）

| 被取代者 | 座標 | 新條文 | 處置（CLOSE 同 commit） |
|---|---|---|---|
| 根 CLAUDE.md〈收尾常態規則〉「真需要掌舵者者，在同一回合用 AskUserQuestion 給互動選項」 | 根 `CLAUDE.md` | PRD R-4.5.12-3、本檔 §7 | 改寫為「只有 `[IRREVERSIBLE]`／`[COST]`／`[K1]` 三類可用 AskUserQuestion（掌舵者 2026-11-25 定義），其餘依最適方案代決並把 WHY 寫進帳本或 commit」；機械守衛總表 `check_pending_handoff.py` 列同步 |
| `check_pending_handoff.py` 推回文案（指路 AskUserQuestion） | `.claude/hooks/check_pending_handoff.py` | §7 末段 | WP-HOOK 改；`tools/tests/test_check_pending_handoff.py` 對應斷言同 commit 改 |
| 記憶檔 `no-prose-handoff-ask-with-options.md`（「真需掌舵者就同回合 AskUserQuestion」） | 使用者記憶目錄 | 同上 | 主控親改（記憶不在 repo），交卷列出 |
| 既有「待掌舵者目視」類 OI（〔OI-20261120-010〕、〔OI-20261120-015〕等 V1～V8 真機目視） | `docs/06_quality/` OI 帳 | 類別閘下「目視」屬可代決（§7 動作詞表含「目視」），不得再以 AskUserQuestion 問人 | 轉載具：改由 realverify 真行程＋痕跡或替身驗到「畫面前一刻」（同 TCS 備援欄的劃界）；畫面層本身無程式載具者，OI 改記「劃界：harness UI 不可程式目視」並以被動觀測痕跡結案條件取代人工目視。逐筆處置由 CLOSE 以 `openitems` 動詞改寫（主控執行），本設計不自行改帳 |
| ADR-XPLAT-006 §7「直接開 harness 內建隔離」「linked worktree 當驗證者載具」兩列、爭點 4 裁決 | `docs/04_planning/ADR/ADR-XPLAT-006-parallel-agent-snapshot-fanout.md` L223～L235、L611、L614 | ADR-XPLAT-018 | ADR-006 不改原文；CLOSE 在其 §7 表後加一行「部分取代：見 ADR-XPLAT-018（2026-11-25）」 |

---

## 17. v1.0 → v1.1 處置索引（QA-S 報告發現編號）

| 發現 | 本檔落點 |
|---|---|
| F-04 合入載具與 ADR-XPLAT-006 衝突 | §3.1、§3.2 步 0／1／4.5／5／6、ADR-XPLAT-018 |
| F-05 推送範圍比較對象 | §3.3、§4.1、§4.3 |
| F-09 被取代者（APD 面） | §12 CLOSE、§16 |
| F-11 類別閘落差 | §2 GitHub 列、§6 末、§7 |
| F-12 runner LOC | §9、§11 |
| F-15 字樣鎖射程 | §8 |
| F-21 `*_OFF` 普查 | §5 普查表 |
| F-23 print 模式 AskUserQuestion | §2 新列 |
| F-24 `[K1]` 來源 | §7 |
| F-26 N8 與 `verdict.py` 改名 | §10、§12 |
| 主控代決 ②（SNAPSHOT_GATE_OFF） | §5、§10、§12 |

---

## 18. v1.1 → v1.2 處置索引（QA 複審 `qa_spec2_report.md` 發現編號）

| 發現 | 本檔落點 |
|---|---|
| N-03 獨立 clone 缺主樹機器本地狀態 | §3.2 步 4.5 ④、新步 4.7 基線、步 5 判定；ADR-XPLAT-018 D5 |
| N-08 SI 檔案清單不一致 | §12 WP-QV 持有面 |
| N-04 詢問閘擋掉必填齊全的「是否繼續？」、阻斷訊息叫模型代決 | §7 判準 4（疑問詞之後 12 字元內的複合動作詞；單詞「繼續」不收）、阻斷訊息三分；PRD R-4.5.12-3【v2.1.29 勘誤（續）】 |

---

## 19. v1.2 → v1.3 處置索引（QA 第三輪 `qa_spec3_report.md` 發現編號；SD-3）

| 發現 | 本檔落點 |
|---|---|
| R-02 `.env` 同卷硬連結在主控機（暫存 `C:`、repo `D:`）必然失敗，且硬連結使 clone 內寫入改到主樹機密檔 | §3.2 步 4.5 ④ 改為路徑覆寫 `AUTOSDD_LOCAL_ENV_FILE`（`.env` 不進 clone、唯讀讀主樹那一份；採 QA 建議 (b)，主控代決）；步 4.5 失敗分支；§12 WP-MERGE 持有面加三個讀者／拒寫者；§14 三問第 1 問；ADR-XPLAT-018 D5〈`.env` 路徑覆寫〉 |
| R-02 附帶（SD-3 實測新增）：`git clone --local` 跨卷 rc 128，clone 本身建不起來 | §3.2 步 1 去 `--local`、步 0 跨卷加計物件庫；ADR-XPLAT-018 D1 |
| R-05 判準 4 動作詞「舊視窗」在 v1.2 收窄為「關閉舊視窗」未記錄 | 本列。**變化**：v1.1 的動作詞表收「舊視窗」，v1.2 改為複合詞「關閉舊視窗」。**WHY**：v1.2 的判準 4 要求「動作詞是被問的對象」（N-04），「舊視窗」本身是名詞——收它會讓「要不要先看舊視窗的輸出？」這類只是提到舊視窗的問題被擋，違反 R-4.5.12-3 勘誤③「不以名詞阻斷」。可代決的那個動作是「關閉」（§8 已改為事件驅動、不交人），所以動作詞取「關閉舊視窗」。**後果**：「要不要重開舊視窗？」不再命中——重開舊視窗不是本機制的任何動作（交棒後舊視窗收到提示由 `forward.py` 轉送或告知），它是一般問題，交由判準 1～3 的類別檢查處理（無合法類別標籤即擋）。PRD 勘誤③ 括號內的「舊視窗」是動作類別的例示（句末「等」），具體字面以本節動作詞表為準，PRD 不改字 |


---

## 20. 實作勘誤（只增不改；WP-MERGE 接續棒，主控裁示 2026-11-28）

### 20.1 REQ-AP-WT-01 補充：連結 worktree 的 pre-commit／pre-push 直譯器

- **缺口**：§3.1／ADR-XPLAT-018 D4 只管「代理 worktree 起點」與合入後殘留，沒有涵蓋「代理（或開發者）在連結 worktree 內提交時，`pick_repo_python`／`Get-RepoPython` 找不到該 worktree 自己的 `.venv`」。暴露證據：本 session 每支 worktree 代理提交都必須設 `AUTOSDD_ALLOW_PATH_PYTHON=1`（WP-MERGE 首棒 7 次 wip commit 全靠它；等於每次都用人為逃生口退回 PATH python）。
- **主控裁示（成因修法，非壓制）**：`tools/lib/windowsapps_guard.sh::pick_repo_python` 與同構的 `tools/lib/WindowsAppsGuard.ps1::Get-RepoPython`，在本 worktree 的 `.venv` 缺席時，若該目錄是**同一 repo 的連結 worktree**（`git rev-parse --absolute-git-dir` ≠ `--git-common-dir`，且共同目錄的 basename 為 `.git`），改用共同目錄所屬主工作樹的 `.venv` 直譯器，stderr 印一行「連結 worktree 無自己的 .venv」說明。**絕不退回 PATH python**（主工作樹也無 `.venv` ⇒ 照舊 fail-loud；CI／逃生口語意不變）。非連結 worktree（git-dir 等於 common-dir）行為逐字不變。
- **WHY 不動 worktree 建立流程**：在每個 worktree 建 `.venv`／junction 是重複成因處理（磁碟、時間、洩漏面），且 harness 內建隔離不由本 repo 控制；直譯器解析是單一收斂點。
- **已知邊界**：editable `.pth`（`autoclaude`）仍解析到主樹原始碼；hook 只跑 worktree 內的 `tools/*.py` 腳本，不受影響；要在 worktree 內測 `autoclaude` 套件仍須 `PYTHONPATH` 指向該 worktree（ADR-XPLAT-006 爭點 5，與本修法正交）。
- **驗收**：`tools/tests/test_windowsapps_guard_bash_parity.py::TestPickRepoPythonBehavior::{test_linked_worktree_uses_main_tree_venv, test_linked_worktree_never_falls_back_to_path_python, test_main_checkout_without_venv_is_unchanged}`（真 `git worktree add`）；E2E＝在真連結 worktree 內、不設 `AUTOSDD_ALLOW_PATH_PYTHON` 由真 pre-commit 提交成功（接續棒報告留實跑輸出）。

### 20.2 REQ-AP-MG-03 補充：基線與候選同範圍 stdin、基線鍵含範圍指紋（WP-MERGE-E；缺陷號由主控合入時登記）

> 2026-12-24（OI-20261209-006）：整套基線與其快取已刪除，本節與下列測試名為歷史紀錄；現行歸屬判定見 §3.2 步 4.7／5。

- **缺口**：§3 步驟 4.7 的基線用 `refs/heads/main <head> refs/heads/main <origin>` 當 pre-push stdin。pre-push 只依 stdin 的 `<remote>..<local>` 差集決定觸發哪些 leg（不讀 HEAD）；本地 main＝origin/main 時差集為空、慢 leg 全不觸發、基線恆綠，載具造成的紅（`carrier_divergence` 本應攔下）被算成代理的 `red`。證據：WP-MERGE-D 報告〈已知設計缺口〉；座標 `tools/lib/autopilot/merge.py` 步驟 4.7。
- **修法（消除成因）**：基線與候選共用同一份 `scope_stdin`（`<new_tip>` 對 `<origin>`），兩者只差檢出內容（基線 detach 在 `head`）；基線快取鍵末尾加 `carrier.scope_fingerprint`（因 `merge.py` 達護欄層 LOC 上限 400，基線判定兩函式與基線快取同住 `carrier.py`；`git diff --name-only --no-renames <origin> <new_tip>` 路徑集合的 sha256 前 16 碼，origin 全零或取不到＝`scope-unknown`），同一 head 換範圍＝觸發的 leg 集可能不同，不得共用別的範圍的綠。
- **連動**：基線用候選範圍後，推送範圍帳本淨額棘輪（只取決於範圍差集）對基線同樣會紅；該行屬候選而非載具，`carrier.carrier_candidates` 將含「淨額棘輪」的紅行排除出 `base_red`，避免把真紅誤判成 `carrier_divergence`。
- **已知取捨**：以完整路徑集合指紋（超集、保守）而非三值 leg 旗標，因為 pre-push 另有消費檔清單與整合閘門觸發，旗標會漏；代價是不同變更範圍的候選不共用基線綠。
- **驗收**：`tools/tests/test_autopilot_merge.py::CarrierTest::{test_baseline_uses_candidate_scope_stdin_when_local_equals_origin, test_baseline_green_when_carrier_healthy_then_agent_red_is_red, test_baseline_key_includes_scope_fingerprint, test_scope_fingerprint_is_order_independent_and_unknown_on_zero_origin, test_ratchet_red_is_candidate_not_carrier}`；MU-MG-18（基線 stdin 還原）、MU-MG-19（鍵去指紋）。

### 20.3 REQ-AP-MG-03 補充：範圍 stdin 的 tip 取重釘後的 autopilot-tip-sync（DEF-200-684）

- **缺口**：步驟 4.7／5 的 `scope_stdin` 用 `split_ledger` 回傳的 `new_tip`，但步驟 4.4 的 repin 會把重釘值提交在 `autopilot-tip-sync` 上，tip 已前進。重釘動到的檔（暴露案例：`tools/lib/skip_tag_policy.py` 的 `_TREE_FILE_FLOORS`）不在 `<origin>..<new_tip>` 差集，pre-push 的消費檔 leg（`run_sdd_consumer`，paths 取自 `aisdlc-sdd-ci.yml`）不觸發；合入綠、後續 `autopilot push` 才在同一範圍紅。證據：2026-11-30 `suite-20261129T152737597206Z.log` 無該 leg、`appush4.log` 有且紅。
- **修法（消除成因）**：repin 之後以 `rev-parse --verify -q refs/heads/autopilot-tip-sync` 重取 tip 作為範圍 stdin 與基線指紋的 `new_tip`；取不到 ⇒ `carrier_leak`（`why=no_tip`），不靜默沿用舊 tip。
- **驗收**：`tools/tests/test_autopilot_merge.py::CarrierTest::test_scope_stdin_includes_the_repin_commit`（MU-MG-20：還原為重釘前 tip ⇒ 紅）。

---

## 21. 推送後 CI 紅閉環（只增不改；2026-12-09 Architect 第 2 棒；REQ-AP-CI-02～09）

- 上游：PRD v2.1 §4.5.14（R-4.5.14-1～8）；架構決策：ADR-XPLAT-018 §6（D6～D10）。本節是元件、資料流、失效模式與落點；判準細節與測試案例由 SD 寫入 `docs/03_testing/contracts/TCS-Autopilot-20261125.md`。
- 與既有節的關係：§4.2 推送流程第 4 點（前景 `ci_wait`）與 §6（REQ-AP-CI-01 排隊逾時）**原文不動**；本節擴充其後半段。§6 的 `queue_job()` 判準保留給「run 級 cancelled」形態，本節 §21.3 另加 job 級判準（run 48110959155 證明 CI-01 不涵蓋：run 級結論被下游彙總 job 蓋成 `failure`）。

### 21.1 元件

| 元件 | 職責 | 落點 |
|---|---|---|
| `ciwait.core.wait`（既有） | 阻塞等某 SHA 的 CI 終態 | `tools/lib/ciwait/core.py` |
| `ciwait.once`（新） | 單次查詢、不輪詢：`--once [--since-commit <sha>] [--workflow <名>]… [--branch main]`；rc 0＝綠、1＝紅、2＝未完成（pending）、3＝查不到（沿用既有 `ciwait/core.py` 的 `EXIT_TIMEOUT=2`／`EXIT_NO_RUNS=3`）【勘誤 2026-12-09：初稿寫反 2／3 並寫成 `--workflows`，SD 報告 U-1 抓出；CLI 契約以 TCS-Autopilot-20261125 §9.0 為準】 | `tools/lib/ciwait/once.py` |
| `ciwait.capacity`（新） | job 級雲端容量判準＋衍生失敗判準＋有上限重跑；`wait` 與 `once` 共用 | `tools/lib/ciwait/capacity.py` |
| `ciwait.failures`（新） | 逐失敗 job 抓 `--log-failed`（分片逐片），抽失敗測試名與尾段，`classify` 判類別 | `tools/lib/ciwait/failures.py`（類別規則表同檔或 `classify.py`，SD 依 LOC 定） |
| `ciwait.census`（新） | CI-09 歸因普查（唯讀） | （已刪；併入 §21.12 看板） |
| 失敗名 regex（抽出） | `_UNITTEST_HEADER`／`_PYTEST_SUMMARY` 單一家 | 新扁平 `tools/lib/failure_patterns.py`；`autopilot/failure_evidence.py` 改 import 它 |
| 缺片字樣常數 | `shard_census` 印、`ciwait.capacity` 比對 | 既有 `tools/lib/suite_shard.py` 加 `MISSING_SHARD_PREFIX` |
| `autopilot push` ci 分支 | `ci_fail`／`ci_pending` 時讀 `--failures-json`、寫任務書、子行程開 OIR CI 項；綠時子行程 `openitems.py sweep-ci` 立即結案已綠項 | `tools/lib/autopilot/pushgate.py`（214 行，新邏輯抽 `tools/lib/autopilot/cifail.py`） |
| `autopilot merge` Linux 腿 | 受影響測試檔 × 容器 | 新 `tools/lib/autopilot/linuxleg.py`；映像 Dockerfile 落點由 SD 依 SSOT 定（候選：既有 `tools/act/Dockerfile` 擴充或新目錄，先改 SSOT 再落檔） |
| 子行程環境白名單 | 登記鍵表＋建構器 | 新 `tools/lib/autopilot/childenv.py` |
| OIR CI check 子型 | `{"ci": sha, "workflows": [...], "branch": "main"}` 的格式驗證、執行、pending 語意、結案拒絕規則、backlog 納入 | `tools/lib/openitems/{ledger,evidence,driver_run,verbs,backlog}.py`；新動詞 `sweep-ci`（verbs 354 行，逼近 400 即拆 `verbs_ci.py`） |
| OIR 參數 | `ci_poll_minutes`（建議 30）、`ci_max_open_hours`（建議 72） | `docs/06_quality/OpenItems_Protocol/params.json`（params.py 必填鍵表同步） |
| pre-push advisory | `--limit 1` 跨 workflow → `ci_wait --once` 逐 workflow；紅且無 OIR CI 項 ⇒ 子行程開項（仍不擋推送） | `tools/git-hooks/pre-push` L754～L789 |
| E2E 探針 workflow | 只在 `ci-e2e/**` 分支觸發的最小探針（2026-12-24 起恆綠，造紅選項已移除，§21.12 五） | 新 `.github/workflows/ci-e2e-probe.yml`＋探針腳本 `tools/probe/ciwait_e2e_probe.py` |
| 真機案例 | E2E-CI-1～6 | `tools/lib/realverify/cases/autopilot_ci.py`（新家族檔） |

### 21.2 資料流

```
autopilot push ──git push──▶ ci_wait --commit S --failures-json F（前景，預算 B）
   ├─ rc0 綠 ─▶ openitems sweep-ci（已綠的 CI 項立即 close --by check）─▶ PUSH_VERDICT=ok
   ├─ rc1 紅 ─▶ capacity 判準？──是且 ≤2 次─▶ gh run rerun --failed，繼續等
   │            └─否／用盡─▶ failures(F) ─▶ 任務書 fix-*.md（失敗名＋尾段＋run id＋類別）
   │                          └─▶ openitems open --kind auto --check {"ci":S,"workflows":[紅者]}
   │                               （同 S 已有未結項＝不重開）─▶ PUSH_VERDICT=ci_fail oi=<id> category=<c>
   ├─ rc2 逾時／無人窗口預算不足 ─▶ 同上開項（狀態 pending、無任務書）─▶ PUSH_VERDICT=ci_pending oi=<id>
   └─ rc3 ─┬─ no_runs（gh 可讀、寬限後 0 支：paths 過濾未觸發）─▶ PUSH_VERDICT=ok ci=no_runs（不開項）
           └─ query_failed（gh 不可讀）─▶ 開 kind=work 項「CI 狀態無法查詢：S」（進 backlog，不用 ci 子型——workflows 清單無從得知）＋痕跡 ─▶ PUSH_VERDICT=ci_pending oi=<id> ci=unreadable（主控裁決 U-5，2026-12-09：查不到≠綠，不得靜默；採 SD 的兩分法，但 unreadable 必立案）

OIR 驅動器（排程，session 外；CI 子型不受 interactive／quota／window_cap 延後）
   每 ci_poll_minutes：ci_wait --once --since-commit S --workflow W… --failures-json <attempt 檔>
   ├─ rc0 ─▶ attempt pass ＋ close（證據＝綠 SHA＋各 workflow run id）
   ├─ rc1 ─▶ capacity 判準（同上，共用 ≤2 上限）；否則 attempt result=red（附失敗名）─▶ 進 backlog
   ├─ rc2／rc3 ─▶ attempt result=pending（不計 max_attempts）
   └─ 開立逾 ci_max_open_hours ─▶ escalate reason=ci_stale

主控／第七類停閘 ─▶ openitems backlog（含紅的 CI 項）─▶ claim ─▶ 修復分支 ─▶ autopilot merge（＋Linux 腿）─▶ autopilot push（新 SHA）─▶ 回到上圖
裸 git push ─▶ pre-push advisory：ci_wait --once 查 origin/main 紅且無 CI 項 ⇒ 開項（下一次推送時補立案）
CI-09 普查（唯讀）：gh 的 main 紅 run 母體 × OIR CI 項 ⇒ 類別計數、紅到綠時差、未覆蓋紅
```

結案判準（CI-05）：對 W 中每條 workflow w，取 `branch` 上「是 S 本身或其後代」（`git merge-base --is-ancestor S X`）且有 w 的 run 的最新提交 X，X 上 w 最新 attempt 的 `conclusion=success` ⇒ w 綠；全部 w 綠 ⇒ rc0。沒有後代 run ⇒ pending（不是紅）。W 不含看板自己的守護與接力（`ciwait.model.SELF_WORKFLOWS`）：它們不是這次推送的 CI（退役的接力舊紀錄同樣不算）；守護自己的非綠由看板逐筆記（R-4.5.14-33）。立案時不列入，舊帳列已點名者查詢時略過並印出（OI-20261225-004）；推送後等待與單次快照沒點名時也不算，它們若紅則在心跳附一句、不擋推送。

> 修訂（2026-12-30，OI-20261230-002；上一段不刪）：同一提交、同一 workflow 分**推送**與**手動／排程**兩類各自判，任何一次沒綠就不算過（`core.judged_runs`；`ci_wait` 阻塞與 `--once`、`--since-commit` 同一套）。同類重派取最新一筆；但手動類較新的那筆若沒跑到較舊那筆的紅 job（例如 `only=nightly`），蓋不掉它。`--since-commit` 的「最新提交 X」兩類各取各的。事故：`407e756a` 推送 run 52726896955 紅、手動派 run 52727433654 綠，舊「只取最新」回 pass。

### 21.3 雲端容量判準（CI-04）

對 `conclusion≠success` 的 run，取最新 attempt 的 jobs：
1. 容量 job：`conclusion=cancelled ∧ steps=[] ∧ runner_name=="" ∧`（該 job 的 check-run annotations 任一則命中 `CAPACITY_PATTERNS`〔初值兩條：`not acquired by Runner`、`capacity constraints`，字樣表一處定義〕∨ §6 的 14.5～16 分窗）。
2. 其餘非綠 job 必須全是**衍生失敗**：`--log-failed` 的問題行僅有以 `suite_shard.MISSING_SHARD_PREFIX` 開頭者；或 `conclusion=skipped`。
3. 1 成立至少一支且 2 對其餘全成立 ⇒ `cloud-capacity`；任何一支 job 讀不到（gh 失敗）⇒ 不判容量（保守）。run 級 `conclusion=failure` 必須有人解釋：至少一支衍生失敗，或至少一則容量證據來自 failure 級 annotation（GitHub 會因 `not acquired by Runner` 直接把 run 判 failure，即使所有 job 都是 cancelled；實例 run 49592695319，OI-20261216-003）；只有 §6 時間窗證據者不吸收。
4. 重跑：`gh run rerun <run> --failed`；同 SHA 每支 run ≤ `QUEUE_RERUN_MAX` 次（與 §6 共用計數，痕跡讀回去重，`wait` 與 `once` 跨行程不重複燒額度）；痕跡 `ci_rerun {sha, run, attempt, job, rule: annotation|window|external}`。重跑端另把「失敗 job 抽不到測試名且尾段命中 `classify.EXTERNAL`」視為外部因素，逐支 run 重跑（`external`），不因同 SHA 另有真紅而整包放棄。`wait` 在某支跑完、判為排不到機器時當下就重跑那一支，其他照等（OI-20261225-006）；外部服務錯誤仍等全部跑完。
5. 重跑後 attempt 長時間 queued（本案 attempt 2 自 17:14 起排隊）⇒ `once` 回 pending，由 `ci_max_open_hours` 兜底，不另設重跑。

### 21.4 失效模式與「失效可偵測」

| 失效 | 偵測物 |
|---|---|
| 推送後沒等 CI（裸推、session 死） | CI-09 普查「未覆蓋紅」＞0；pre-push advisory 下一次推送補立案 |
| 擷取失敗（gh 讀 log 失敗、格式改變） | 任務書與 OI 題名寫 `failed_tests=unknown extract=failed`，類別 `unknown`；普查 `unknown` 計數 |
| 立案子行程失敗 | `PUSH_VERDICT=ci_fail oi=none oi_error=<rc>`（大聲）＋痕跡；普查未覆蓋紅 |
| 驅動器沒跑／排程遺失 | 既有 OIR 覆蓋檢查（`coverage=failed` 標籤）＋CI 項 `last_check` 逾 2×`ci_poll_minutes` 由 SessionStart OI 摘要與普查列出 |
| 容量誤判（吸收程式紅） | 衍生失敗判準保守＋每次重跑留痕＋E2E 負控；普查對「重跑後仍紅」計數 |
| 結案旁路（人讀證據結 CI 項） | `convert`／`retire`／`close --by human` 拒絕；普查列「已結案但 W 在後代 SHA 仍紅」應為 0 |
| 白名單漏鍵（合入假紅） | `merge.jsonl` 記實際鍵集合；鎖測試 AST 掃描未登記鍵 |
| Linux 腿偽綠 | docker／映像缺席一律 `linux=skip reason=`；容器內收集 0 支測試 ⇒ `linux=skip reason=no_tests`，不寫 ok |

### 21.5 無人窗口叫醒源（CI-07）

- 推送 session 是 print 模式，收尾後只等背景任務到 harness 上限（DEF-200-575，數字現查 `tools/lib/unattended_authz.py`）；前景工具 timeout 亦有上限。故 `autopilot push` 在 `AUTOSDD_UNATTENDED` 下前景等待預算 B＝min(既有預設, 上限 − 安全邊際)，逾時即 `ci_pending`＋開項，控制交給 OIR 驅動器。
- 叫醒源＝OIR 驅動器的排程（Windows schtasks／macOS launchd，既有 `drive.py` 登記路徑、`sched_acl` 補權限）；它不依賴任何 session。修復工作的叫醒＝紅 CI 項進 backlog → 下一個主控 session（互動或無人）由第七類停／SessionStart OI 摘要推去做。

### 21.6 Linux 受影響測試腿（CI-06）與劃界

- 受影響檔：clone 內 `git diff --name-only <origin>..<候選>` ∩ `tools/tests/test_*.py`，加上「改動的 `tools/lib`／`tools/*.py` 被哪些測試檔 import」的靜態反查（AST，一層；SD 定上限）。0 支 ⇒ `skip reason=no_affected`。
- 執行：`docker run --rm --network none -v <clone>:/w:ro` 固定映像，容器內暫存寫 `/tmp`（暫存根 `TMPDIR`／`AUTOSDD_TEST_TMP_ROOT` 走符號連結，重現 macOS `/var`；深度也比照 mac runner：`TMPDIR` 50 字元、真路徑 56 字元，其下再加一層與 CI runner 同長的 `suite_tmp_<8 碼>` 圍籬目錄；淺了就重現不出路徑上限類紅，OI-20261226-015），不掛 `.venv`（刻意：重現乾淨 runner 無 `.venv` 的 env-missing 類）；worker 數取 `cpu_budget`；於持有 `suite_lock` 期間、Windows 全套之後串行。
- 模式：預設 `gate`（紅擋 ff）；`AUTOSDD_LINUX_LEG_MODE=observe|off` 可改。**紅了先重跑一次、兩次都紅才算紅**：點得出紅檔就只重跑紅檔且一次一支，點不出（容器逾時、起不來）就整組重跑；末行 `linux_retried=<檔數>` 表示重跑過。改成 `gate` 的理由（掌舵者「CI 不能見紅」）：observe 的紅只記錄，推上去才由 GitHub 紅出來。歷次合入中「容器紅而 GitHub 綠」的兩次都不是偶發：`66d8fc90` 是 PATH 判準漏掉容器內的連結 `.venv`（確定性，`b86336f2` 修掉）、`d0a6ce76` 是整個容器 900 秒逾時（取樹方式與序列執行，`d8c2456f` 修掉）。重跑只濾得掉負載造成的紅，確定性的環境差異兩次都紅、照擋，那時要修測試或容器，不是改回 `observe`。鎖逾時照舊記紅、映像建不起來照舊 skip。原升級判準（連續 ≥10 次 merge 的 precision／漏抓率普查）不再作為前提。
- **抓不到（明列）**：macOS 專屬（BSD／GNU 工具差、`/private/var` 符號連結、APFS 大小寫、launchd）、GitHub Windows runner 映像漂移（py launcher 版本消失、8.3 短名）、需要真憑證或真 gh 的測試、全集級判準（MIN_TESTS／skip 天花板／分片彙總）。這些只由 CI-05 綠才結案兜底。

### 21.7 模組落點（依 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2；全部是既有列補檔名，**不新增模組列**）

| 內容 | 落點 | SSOT 對應 | 備註 |
|---|---|---|---|
| ciwait 新檔 `once`／`capacity`／`failures`（／`classify`） | `tools/lib/ciwait/` | §3 L58 ciwait 列補檔名 | core 323／400，新邏輯不進 core |
| `failure_patterns.py` | `tools/lib/` 扁平 | 函式庫：單檔共用工具（`failure_` 前綴現 1 支 → 2 支，未達散落鎖） | 兩套件共用，不得放進任一套件 |
| `MISSING_SHARD_PREFIX` | `tools/lib/suite_shard.py` | 既有檔 | — |
| `cifail`／`linuxleg`／`childenv` | `tools/lib/autopilot/` | §3 L75 autopilot 列補檔名 | merge 477、carrier 429 已高，新邏輯不進這兩檔（LOC 現查） |
| OIR CI 子型、`sweep-ci` | `tools/lib/openitems/` | §3 L63 openitems 列 | — |
| 探針 | `tools/probe/ciwait_e2e_probe.py` | 探針列 `tools/probe/<module>_*.py` | — |
| 測試 | 既有 `tools/tests/test_ci_wait.py`、`test_autopilot_push.py`、`test_autopilot_merge.py`、`test_openitems_ledger.py`、`test_openitems_drive.py`、`test_openitems_gate.py`；新 `tools/tests/test_ciwait_failures.py`、`tools/tests/test_ciwait_capacity.py`、`tools/tests/test_autopilot_childenv.py`（普查重放併入 `test_ci_wait.py`，不另開檔，少一次重釘） | 測試列 | 新檔走重釘儀式（CLOSE） |
| 真機案例 | `tools/lib/realverify/cases/autopilot_ci.py` | realverify 既有落點 | — |
| 夾具 | `tools/tests/fixtures/ciwait/`（be02a8ed 三 job `--log-failed` 去敏片段、run 48110959155 attempt 1 jobs＋annotations 錄製 JSON） | 測試夾具 | 凍結、標來源 run id |
| workflow | `.github/workflows/ci-e2e-probe.yml` | CI 接線列 | compat-ci `paths` 補 `tools/lib/ciwait/**`、`tools/lib/failure_patterns.py` |
| 參數 | `docs/06_quality/OpenItems_Protocol/params.json` | 協定資料 | — |

### 21.8 機械檢查（REQ → 測試鎖；判準一句話）

| REQ | 測試鎖（檔::建議類名） | 判準 |
|---|---|---|
| CI-02 | `test_autopilot_push.py::CiPendingHandoffTest` | 前景等待 rc2 ⇒ `PUSH_VERDICT=ci_pending oi=<id>` 且 OIR 多一列 `check.ci=S`；無人窗口預算 B 不超過 print 上限 |
| CI-02 | `test_ci_wait.py::OnceModeTest` | `--once` 對全綠／紅／未完成／短 SHA（DEF-200-586）回 0／1／3／2 且末行 `CI_WAIT_VERDICT=` |
| CI-02 | `tools/tests` pre-push 站點鎖（併入既有 pre-push 測試檔，SD 現查） | advisory 段不得再出現 `--limit 1` 跨 workflow 取數；必呼叫 `ci_wait --once`（2026-12-24 該段由非綠守衛取代，§21.12 十一） |
| CI-03 | `test_ciwait_failures.py::RealLogFixtureTest` | be02a8ed 三 job 真 log 夾具抽出三支失敗測試名、類別 ∈ {platform, env-missing}；拿掉 regex（突變）必紅 |
| CI-03 | `test_ciwait_failures.py::ClosedCategoryTest` | 類別只能是封閉集七值；無規則命中 ⇒ `unknown` |
| CI-03 | `test_autopilot_push.py::CiFailOpensOiTest` | `ci_fail` 必伴隨 OIR open（站點鎖：`write_brief(…"CI 失敗"…)` 呼叫點只有 cifail 一處且其後必呼叫開項）；同 SHA 第二次不重開 |
| CI-03 | `test_failure_patterns_single_home`（併入 `test_ciwait_failures.py`） | regex 只定義在 `failure_patterns.py`，`failure_evidence.py`／`failures.py` 皆 import 它 |
| CI-04 | `test_ciwait_capacity.py::Run48110959155ReplayTest` | 錄製 attempt 1 jobs＋annotations ⇒ `cloud-capacity`、呼叫 `rerun --failed` 一次 |
| CI-04 | `test_ciwait_capacity.py::NegativeControlTest` | 同 run 另有一支程式紅（非缺片行）⇒ 不重跑；annotation 讀不到 ⇒ 不判容量；第 3 次 ⇒ `exhausted` |
| CI-04 | `test_ciwait_capacity.py::MarkerSingleHomeTest` | `MISSING_SHARD_PREFIX` 與 `suite_shard` 實際印出的缺片行同源（實呼叫 problems 函式比對前綴） |
| CI-05 | `test_openitems_ledger.py::CiCheckSpecTest` | `{"ci":…}` 子型格式驗證（sha 40 位、workflows 非空、不得夾帶 argv） |
| CI-05 | `test_openitems_gate.py::CiItemClosureRefusalTest` | CI 項 `convert`／`retire`／`close --by human` 皆 rc≠0；`close --by check` 以假 gh 回綠才結 |
| CI-05 | `test_ci_wait.py::SinceCommitDescendantTest` | 「S 紅、後代 X 綠」回 0；「後代沒有 w 的 run」回 3；「後代 X 綠但更新的 Y 紅」回 1 |
| CI-06 | `test_autopilot_merge.py::LinuxLegTest` | docker 缺席 ⇒ `linux=skip`；0 支受影響 ⇒ `skip reason=no_affected`；observe 模式紅不擋 ff；受影響檔算法單元案例 |
| CI-07 | `test_openitems_drive.py::CiPendingNotCountedTest` | pending 不增 attempts、以 `ci_poll_minutes` 重排；interactive 時 CI 子型不延後；逾 `ci_max_open_hours` ⇒ `escalate ci_stale` |
| CI-07 | `test_openitems_gate.py::BacklogIncludesRedCiTest` | 紅 CI 項在 `backlog --json`；pending 與 `cloud-capacity` 不在 |
| CI-08 | `test_autopilot_childenv.py::AllowlistTest` | 子行程環境鍵 ⊆ 登記表；白名單外變數存在與否不改建構結果；D5 的 `AUTOSDD_LOCAL_ENV_FILE` 在表內 |
| CI-08 | `test_autopilot_childenv.py::TestsEnvKeysRegisteredTest` | AST 掃 `tools/tests` 的環境讀取鍵（`AUTOSDD_TEST_*` 等），未登記即紅 |
| CI-09 | `test_ci_wait.py::CensusSampleReplayTest` | 錄製 2026-11-25～12-08 `gh run list` 母體重放：紅 25 筆／11 SHA、覆蓋率計算與 SA 報告一致 |

### 21.9 E2E 案例骨架（給 SD 寫 TCS；真行程，結果入帳 `docs/06_quality/RealVerify_Result_Ledger.md`）

| 編號 | 載具 | 步驟 | 斷言 |
|---|---|---|---|
| E2E-CI-1 真紅立案 | main 上既有的歷史真紅提交、真 gh（2026-12-24 起不造紅） | HEAD 指到該提交 → 真 `pushgate.push`（不真推） | 任務書含失敗測試名、OIR 多一列 `check.ci`、`PUSH_VERDICT=ci_fail oi=` |
| E2E-CI-2 綠才結案 | 同分支 | 旗標改綠再推 → 手動觸發一次真 OIR 驅動器（`openitems drive` 真排程一跳） | OI 由驅動器結案、證據含綠 SHA 與 run id；先前 `close --by human` 嘗試被拒 |
| E2E-CI-3 無人窗口 | `AUTOSDD_UNATTENDED` 下真 `claude -p`（realverify 沙盒） | 驅動推紅→ session 在 CI 完成前結束（預算 B 設小）→ 推綠 | OI 仍由排程巡邏結案；無任何 session 存活 |
| E2E-CI-4 容量重放 | 錄製 gh 回應（run 48110959155）＋真 `ci_wait` 行程 | 以假 gh 載具回放 attempt 1 → attempt 2 綠 | 判 `cloud-capacity`、恰一次 `rerun --failed`、痕跡 `ci_rerun` |
| E2E-CI-5 Linux 腿反事實 | 真 docker、真 `autopilot merge --linux-affected` | 以修復前 c75a40d5 為候選；再以修復分支 | 前者 `linux=red` 至少重現 2 類（路徑上限、無 `.venv`）；後者 `linux=ok` |
| E2E-CI-6 環境白名單 | 真 `autopilot merge` | 由「刻意不帶使用者層 `AUTOSDD_TEST_TMP_ROOT`」的行程鏈啟動 | 全套仍綠；`merge.jsonl` 記錄的鍵集合不含白名單外變數 |
| E2E-CI-7 普查 | 真 gh | `python tools/ci_wait.py --board-rate` | 輸出類別計數、未覆蓋紅；對 E2E-CI-1 分支不計入 main 母體 |

收尾：刪 `ci-e2e/*` 遠端分支、OI 以機械結案（不作廢）、暫存放 `D:\tmp\`（mac tmp）用完即刪。E2E-CI-1～3 會用到真 GitHub Actions 分鐘數（ubuntu 單步驟、約 1 分鐘級），屬訂閱制內額度。

### 21.10 工作包（鐵律七）

| WP | 內容 | 持有面（常數／史料／消費端） | 並行 |
|---|---|---|---|
| WP-CIW | ciwait `once`／`capacity`／`failures`、`failure_patterns.py`、`suite_shard` 常數、`ci_wait.py` 旗標、夾具 | 常數：`CAPACITY_PATTERNS`、`MISSING_SHARD_PREFIX`、`QUEUE_RERUN_MAX`；史料：夾具；消費端：`autopilot/failure_evidence.py` 改 import、`shard_census` 印字 | 可與 WP-OIR、WP-ENV 並行 |
| WP-OIR | OIR `ci` 子型、pending 語意、拒絕規則、backlog、`sweep-ci`、params 兩鍵 | 常數：params.json＋`params.py` 必填表；消費端：`idlework`（不改碼，只驗 `backlog --json` 形狀） | 可與 WP-CIW 並行（只依 `ci_wait --once` 的 CLI 契約，先在 TCS 凍結） |
| WP-AP | `autopilot push` cifail／ci_pending、pre-push advisory、`ci-e2e-probe.yml` | 消費 WP-CIW 的 `--failures-json` 格式與 WP-OIR 的 open 介面 | WP-CIW、WP-OIR 收工親驗後 |
| WP-LNX | `linuxleg.py`、映像 Dockerfile | `autopilot/merge.py` 接線點 | 與 WP-AP 同套件 ⇒ WP-AP 之後串行 |
| WP-ENV | `childenv.py`、登記表、測試鍵掃描鎖 | `autopilot/carrier.py`／`merge.py` 子行程建構點（與 WP-LNX 同面） | 可與 WP-CIW／WP-OIR 並行，但與 WP-LNX／WP-AP 串行（同動 merge 子行程） |
| CLOSE | 重釘（tools/tests 新檔、LOC、c1c2）、compat-ci `paths`、SSOT §3 三列補檔名、根 CLAUDE.md 鐵律六 `ci_wait` 列與現查表、帳本、TCS 狀態 | 全部鎖檔 | 以上全部之後，單人窗口 |
| QA | 獨立審查（唯讀）＋E2E-CI-1～7 真跑入帳＋突變 | 唯讀 | CLOSE 之後 |

紀律：並行包不重釘、不寫帳本；`tools/git-hooks/pre-push` 只屬 WP-AP；`tools/lib/autopilot/merge.py` 依序只屬 WP-ENV → WP-LNX。

### 21.11 實作勘誤（只增不改；CLOSE 收尾窗口 2026-12-09，OI-20261209-005）

五包（WP-CIW／OIR／ENV／AP／LNX）實作與本節字面的差異逐條收齊；以下皆「實作為準、語意不變或更保守」，契約細節以 `docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.0 與 §9.8 為準，不留兩套說法。

| # | 位置 | 原字面 | 實作（WHY） |
|---|---|---|---|
| E-1 | §21.1 缺片字樣常數、§21.3 第 2 點、§21.7、§21.8 `MarkerSingleHomeTest`、§21.10 | 單數 `MISSING_SHARD_PREFIX` | 元組 `suite_shard.MISSING_SHARD_PREFIXES`（三種缺片 problems 字樣）；`merge_records` 以它組字、`ciwait.capacity` 以它比對，並以真彙總 job log 逐字鎖（TCS U-3：單一前綴蓋不全） |
| E-2 | §21.1 `ciwait.failures`「類別規則表同檔或 classify.py」 | 未定 | 獨立 `tools/lib/ciwait/classify.py`；另新增 `tools/lib/ciwait/ghio.py`（gh 讀取純函式與型別別名）——WHY：`core` 與 `capacity`／`failures`／`once` 互相需要 gh 讀取，抽出才不循環 import（TCS U-6） |
| E-3 | §21.1 OIR 參數 | `ci_poll_minutes` 建議 30 | 定案 20（量測依據見 TCS §9.0(d)） |
| E-4 | §21.1 Linux 腿映像落點 | 「既有 Dockerfile 擴充或新目錄，SD 定」 | `tools/act/Dockerfile.linuxleg`（同目錄第二檔）；SSOT §2 `tools/act/` 列說明已補「／Linux 腿容器」與 WHY |
| E-5 | §21.6 「於持有 `suite_lock` 期間、Windows 全套之後串行」 | 同一把 `suite_lock` 包住全套與腿 | 全套在 pre-push 子行程內**自取** `suite_lock`（`childenv` 白名單刻意不轉送「已持有」旗標，否則子行程會繞過全機互斥）；merge 外層全程持 repo 鎖 `autopilot.lock`，全套結束後 Linux 腿在 `suite_lock.guard` 內執行。可觀察語意不變：全機同時只一套重測試、腿恆在全套之後（WP-LNX U-1；外層先持 `suite_lock` 會讓全套自鎖） |
| E-6 | §21.6 | 未規定腿取鎖逾時 | 腿取 `suite_lock` 逾時（腿本體沒跑）記 `linux=red` 並在尾段寫明逾時，**不**記 skip、不擴 REASONS 封閉集——WHY：skip 會被普查當成「此候選無 Linux 問題」，偽綠；observe 模式下 red 不擋 ff、預設 `gate` 下擋（WP-LNX U-2） |
| E-7 | §21.6〈抓不到〉 | — | 補列：容器基底 python 為 3.12（CI root-infra 為 3.11）、容器內無 `pwsh`／`gh`；需要它們的測試在 Linux 腿上的紅不代表 CI 紅——容器綠紅與 CI 不一致時要對照這些差異（WP-LNX U-4；Dockerfile 檔頭同載）。任一容器腿（linux／engine_bridge／backend）判紅時（observe 與 gate 皆然），完整尾段落 `<state>/failure-evidence-<stamp>/<腿名>_leg_tail_<stamp>.log`，`MERGE_VERDICT=` 末行與 merge.jsonl 末筆帶 `<腿名>_tail=<路徑>` 指向它；ok／skip 不產檔（`failure_evidence.preserve_leg_tails`；OI-20261216-010：6a4de928 合入時 `linux=red` 查不到明細） |
| E-8 | §21.1 `autopilot merge` Linux 腿 | — | `python tools/autopilot.py linux-image build` 與 merge 一樣作用在**主線工作樹**（`carrier.main_root`），從 linked worktree 執行亦然；映像只能在 Dockerfile 合入主線後建（WP-LNX U-3）。函式 API `merge.merge(..., linux_leg=None)` 預設不跑腿，只有 CLI 恆傳入——WHY：既有呼叫者與測試不因新增功能多起 docker |
| E-9 | §21.2 `autopilot push` | 未規定 rc；無分支旗標 | `push --branch <b>`（預設 main）同時決定推送目標 ref 與 OIR 項的 `branch`；rc＝`outcome.push_exit_code`：`ok`／`nothing`／**已交接的** `ci_pending`（末行 `oi=<id>` 且無 `oi_error=`）⇒ 0，其餘（含立案失敗的 `ci_pending oi=none`）⇒ 1。WHY：`ci_pending` 是「推送完成、CI 終態已交 OIR 驅動器」，回 1 會讓無人窗口把交棒成功當失敗去修；立案失敗則沒人追蹤該 SHA，必須大聲失敗。判決仍以末行為準 |
| E-10 | §21.2 pre-push advisory | — | advisory 段讀 `AUTOSDD_CI_ADVISORY_BRANCH`（預設 main）與 `AUTOSDD_ADVISORY_OI_ROOT`（預設主樹）——只供 E2E-CI-8 載具把查詢與立案導到一次性分支與沙盒帳；`tools/tests/test_root_infra_parity.py` 以 `_PRE_PUSH_ADVISORY_ONLY` 登記 advisory 對 `tools/ci_wait.py` 的消費（自證測試在同檔） |
| E-11 | §21.3 第 4 點計次 | 「同 SHA 合計 ≤ `QUEUE_RERUN_MAX`」 | 以「輪」計（同一輪重跑多支 run 算一輪、以 `batch` 去重），沿用 CI-01 既有語意；痕跡事件名 window 規則沿用既有 `ci_queue_timeout`、annotation 規則用 `ci_rerun`，兩者讀回合計同一預算（WP-CIW 偏離 5） |
| E-12 | §21.4〈結案旁路〉偵測物 | 「已結案但 W 在後代 SHA 仍紅」 | 普查探針無 git 祖先資訊，以 run 建立時間近似「後代」；錄製資料缺 `headBranch` 欄時視為目標分支；預設只對最多 `--max-classify` 個紅 SHA 抓 log 分類，其餘誠實計 `unknown`（不猜）——普查是量測、不接閘門，近似方向偏多報（WP-CIW 偏離 7、8） |
| E-13 | §21.9 E2E-CI-1 載具 | 真 `autopilot push --branch` | realverify 案例在淺複本沙盒內呼叫同一個 `pushgate.push`（`remote_ref`＝一次性分支、`oi_root`＝沙盒帳），不經 `tools/autopilot.py` 指令列——WHY：指令列作用在主線工作樹與真 OIR 帳，會把整棵主線推到 `ci-e2e/*` 並把測試項寫進真帳；指令列 `--branch` 轉送與 rc 表由 `test_autopilot_push.py::PushCliContractTest` 鎖住，兩者走同一函式與同一 rc 表（`outcome.push_exit_code`） |
| E-14 | §21.1 E2E 探針 workflow | — | `.github/workflows/ci-e2e-probe.yml` 的步驟名含「: 」（`===== FAIL: <名> =====`）未加引號，YAML 解析失敗、GitHub 會拒收整支 workflow——收尾以 `test_suite_shard.py` 的 workflow 解析抓到並加引號修掉（WP-AP 交卷時未經任何 YAML 解析器）；E2E-CI-1～3／8 因此在合入前根本無法觸發 |
| E-15 | 檔頭 v1.5 版本註記（步驟 5 候選紅取證，`failure_evidence.py`） | 「把 `<clone>/tools/.last_failure_*.log` 複製」＝glob 收 clone 內全部失敗明細 | 基線全套與候選全套跑在**同一個 clone**（基線明細留到候選之後），glob 全收會把基線的失敗測試混進 `failed_tests`／`failed_count`：2026-12-09 合入第 4 次紅，末行 `failed_count=8`（候選實際 3 failures＋1 error），基線的 R81 系 4 支被當成候選紅，主控追錯方向。定案：`merge` 在候選全套開跑前以 `failure_evidence.failure_logs(clone)` 記下已存在的明細檔名，取證時這批照樣複製但檔名加 `baseline-` 前綴、不擷取測試名——`failed_tests`／`failed_count` 只代表候選，末行格式不變。鎖＝`test_autopilot_merge_failure_evidence.py::BaselineDetailIsNotCandidateTest`（突變「退回 glob 全收」與「merge 不傳基線記名」皆轉紅）。（2026-12-24：整套基線已刪，候選先跑、重跑在取證之後，`failure_logs`／`baseline-` 前綴隨之移除。） |

### 21.12 CI 非綠看板（唯一母體、唯一判定、獨立對帳；取代原 §21.12～§21.15；REQ-AP-CI-40～52）

原 §21.12（紅轉綠）、§21.13（斷點）、§21.14（生命週期）、§21.15（守護上雲）併入本節，舊段不保留；它們共同的病根是「機制自定母體」（14 天窗、只收 main、只收紅五結論、後代綠即結案、忽略略過與守護自身），掌舵者看到的 GitHub 頁面卻是「所有非綠勾」。本節只有一套說法。契約與介面凍結見 TCS-Autopilot §9.13。

**WHY（量測）**：repo 全部 run 3,291 筆（未過濾分頁），非綠 904 筆（失敗 799／取消 96／略過 9），其中逾 30 天 859 筆（GitHub 不准重跑）。先前各版報的 154 是「最近 1500 筆」的窗，仍是自定母體。

#### 一、外部限制（官方文件與實測；出處見本節末）

| 限制 | 值 | 對設計的影響 |
|---|---|---|
| 併發組預設只留一個 pending，新的取消舊的 | `queue: single`（預設） | 取消的主因。守護改 `queue: max`（至多 100 個 pending、FIFO，不得與 `cancel-in-progress: true` 併用） |
| 過濾式 run 清單最多回 1000 筆 | 帶 `status`／`branch`／`created` 等 | 母體只用**未過濾**分頁 |
| `total_count` 有未公開上限 | 實測 `status=completed` 恰回 2500，同刻各結論相加 3,286 | 對帳只查非 success 結論；任一值 ≥2500 改按月 `created` 分窗相加 |
| 重跑 | 首次執行後 30 天內、每 run 至多 50 次、用原提交與原 workflow 檔 | 逾 30 天無重跑出口；舊提交的重跑仍走舊併發設定與舊閘 |
| `GITHUB_TOKEN` 觸發的事件 | 不產生新 run；`workflow_dispatch`／`repository_dispatch` 例外 | 推看板分支不觸發任何 workflow；本機補一趟用 dispatch |
| log 保存期 | 舊 run 的 job log 實測回 HTTP 410（job／step 清單仍在） | 舊紅的成因群用 workflow＋job＋step 簽章，抽測試名只在 log 還在時 |
| 免費方案併發 | 20 job，其中 macOS 5 | 不得有只睡覺的 job 占併發（十二） |

#### 二、資料流（單一方向）

```
GitHub run 清單（未過濾分頁）─► population（母體）─┐
逐結論 total_count（另一組查詢）─► 對帳 ───────────┤ 不等 ⇒ trust=unknown、rc 3
jobs／annotations／log／issue／git 祖先 ─► evidence ┤
                                                    ▼
                                      decide（純函式，逐筆一個狀態）
                                                    ▼
                              actuate（重跑／改道／缺陷群 Issue）
                                                    ▼
              board.json.gz（孤兒分支 ci-board）─► 固定 Issue／開窗簡報／CLI
```

- **母體（A1）**：`status=completed ∧ conclusion≠success` 的全部 run，不帶分支、事件、天數過濾；含 cancelled、skipped、守護自身。進行中且 `attempt>1` 者另列具名類別 `in_flight`，不靜默消失。
- **對帳（A2）**：對每個非 success 結論另查 `total_count`，須等於看板內該結論的逐筆數；未過濾 `total_count` 須等於清單去重筆數。不等則整輪重取一次；仍不等、讀不到、分頁不完整 ⇒ `unknown`、rc 3、固定 Issue 頂端顯示「數字不可信」與上一份清單的時間，清單不清空、不關任何缺陷群。
- **「紅＝缺陷」與「非綠」分兩欄**：`category`（成因）與 `state`（處置）互不改變母體。後代綠只是證據。

#### 三、狀態轉移表（每個狀態都有出口或明列終態）

判定順序由上而下，先中者為準。「可重跑」＝齡 <30 天 ∧ attempts <50 ∧ conclusion≠skipped。

| # | 輸入事實 | 狀態 | 負責者 | 期限 | 動作 | 下一步（出口） |
|---|---|---|---|---|---|---|
| 0 | 前一版已是 FIXED／ARCHIVED 且 attempt 未變 | 沿用 | — | — | 無 | attempt 改變 ⇒ 重判 |
| 1 | 進行中的重跑 | RERUN | guard | 15 分後回看 | 無 | 完成：success ⇒ 移入 resolved（`green`）；否則重判 |
| 1a | 排隊超過 6 小時沒開始（`model.stuck_in_queue`：GitHub 收下重跑卻沒真的排進去，不會自己結束） | RERUN | guard | 立即 | 動手前重讀狀態，仍在排隊才取消；不算忙碌、不佔名額 | 取消後照 2～4 重跑；取消被拒 3 次 ⇒ FIXING。GitHub 回「還沒排進去」（`model.NOT_QUEUED`，409）不算被拒：誰都動不了，每趟再試。已取過證的照上一次真跑的證據判（修好了、已根治照樣結案，真失敗照樣派修），同時繼續試著取消。**沒跑成的重跑不蓋掉真跑出來的紅**（`lastrun`，不限排隊）：最新那次還在排、被取消、沒領到機器（含彙總 job 因缺片而 failure）或付款失敗，證據一律取自往回最近一次真的紅過的那次（失敗或超時；記 `Evidence.judged`），修復證明也拿那次的 job 比；真紅還沒被重跑確認過就再重跑，超過次數上限轉 FIXING |
| 2 | 可重跑 ∧ attempt=1 | RERUN | guard | 首次非綠＋25 天前必須發出 | failure ⇒ 重跑失敗 job；cancelled ⇒ 整支重跑 | 同 1 |
| 3 | 可重跑 ∧ attempt≥2 ∧ 暫時性（容量、外部服務、被取代、取消）；非容量者重跑不超過 3 次 | RERUN | guard | 下次退避到點 | 退避重跑；macOS 容量連 2 次且在分支頂端 ⇒ 改道 | 轉綠；超過 3 次仍紅（容量除外）⇒ FIXING（有修復證明 ⇒ FIXED）；或變不可重跑 ⇒ 5～8 |
| 3a | 紅提交從未進 main ∧ 分支不存在（PR 事件＝沒有開啟中的 PR）∧ 已歸缺陷群（等人核准、一個 job 都沒跑過的不必歸群）∧ 群內只有一個提交，或成因是沒領到機器、被取消、被新推送取代（沒有程式可修，幾支提交都遇到也不是重複發生的缺陷；`decide.NO_CODE`）（其餘 2 支以上 ⇒ FIXING、不自動關，直到群內最新紅之後 main 上同 job 真的綠，或判 `rooted` 且涵蓋；任一 14 天窗內出現 3 支以上不同提交（已封存者也算、`ci-e2e/*` 不算）即一再復發，那一窗的紅 main 綠不再解除、只收 `rooted`（`settle.CHRONIC_COMMITS`／`CHRONIC_WINDOW`）；判過 `rooted` 又紅的群不論支數與間隔，同樣只收 `rooted`；`ci-e2e/*` 刻意造的紅不重跑、不計入、不派修；它的頂端若就是 main 提交而判不成 `never_landed`，有修復證明 ⇒ FIXED、`rooted` 且涵蓋 ⇒ ARCHIVED） | **ARCHIVED**（理由 `never_landed`，不稱已修復） | — | — | 無 | 終態 |
| 4 | 可重跑 ∧ attempt≥2 ∧ 已取證 ∧ 非暫時性（failure、逾時 `timeout`） | 有修復證明 ⇒ **FIXED**；否則 FIXING | 缺陷群 Issue 負責人 | 72 小時 | 建／併缺陷群 | 修復提交轉綠 ⇒ FIXED |
| 5 | 不可重跑 ∧ 群判定 `rooted` ∧ 該紅建立於判定前且不含修復提交 | **ARCHIVED**（略過且有修復證明 ⇒ FIXED） | — | — | 無 | 終態 |
| 6 | 不可重跑 ∧ 群判定 `bypassed`／`open` | FIXING | 缺陷群負責人 | 72 小時 | 派修 | 群轉 `rooted` ⇒ ARCHIVED |
| 7 | 不可重跑 ∧ attempt≥2 ∧ 有修復證明 | **FIXED** | — | — | 無 | 終態 |
| 7a | 沒有程式可修（`decide.NO_CODE`：被取代、取消、沒領到機器、從沒開始跑）∧（不可重跑 ∨ 舊版守護的紅）∧ 之後 main 同 job 綠過 ∧ 群沒判 `bypassed`／`open` | **FIXED** | — | — | 無 | 終態；沒有東西可給人判（實例：70 筆這種卡在待判定，OI-20261226-003） |
| 8 | 不可重跑 ∧ 容量／外部服務／`action_required`（沒有 7a 的綠） | BLOCKED | 掌舵者 | 72 小時升級 | 列名、不自動核准 fork run | 人工處置或 GitHub 端消失 |
| 9 | 其餘（含尚未取證；已歸群無判定者理由 `needs_verdict`；不可重跑 ∧ attempt≥2 ∧ 逾時走 FIXING） | TRIAGE | 主控 | 2 小時分流 | 收證據、歸群 | 有群與判定 ⇒ 5／6 |

- **表外的三條**：①根治判定之後建立、或含修復提交的同群紅＝復發：撤 `verdict:rooted` 與判定紀錄、重開 Issue、照新紅（不標積壓、不可重跑即 FIXING），查不到 compare 就留著等；②同一 attempt 的重跑被 GitHub 拒絕 3 次 ⇒ 歸群 FIXING（速率限制擋下的不算）；③舊版守護與退役 workflow 的紅（該提交的 `ci-red-guard.yml` 不含 `--board-tick`，或讀不到前）不重跑，改待判定。
- **證據綁 attempt**：證據取自別的 attempt＝未取證（看板寫「證據待更新」），不得拿來開群或派修。
- **終態**只有 `FIXED`（已修復、紀錄保留紅）與 `ARCHIVED`（封存列名、保留）。轉綠與刪除不是狀態，是「離開母體」，各留一筆 `resolved` 紀錄。**本機制預設不刪任何 GitHub 執行紀錄**：刪除須掌舵者開啟政策（`Policy.delete_ephemeral`），開啟後仍限機制自造的探針／預跑暫存分支。
- **修復證明**＝**main 上**、事件為 push／schedule／workflow_dispatch（`pull_request` 與其他分支不算）、提交在 main 祖先鏈上且是紅提交後代、同 workflow、同事件類別（容量紅不限）的 success，且紅掉的 job 全部在內為 success；另要證明得出「修好的是同一件事」（十一）：有測試名的要看得到那支測試在綠 run 跑過且通過，抽不到測試名的要看得到相關提交；改名、略過、讀不到、看不出來＝未證明。理由文字只寫「`<提交>` 起轉綠」（那支不一定是修復提交）。沒查完的證明記住水位（`seen_green`），下一趟接著查。
- **逾時**：job／step 超過時間上限在結論上只是 `cancelled`／`failure`，讀 annotation 認出後類別 `timeout`。取證任何讀取（含 annotation）失敗都是 `ReadError`，不當「沒命中」。單憑後代綠而從未重跑、且仍可重跑者不得記 FIXED。
- **期限（J1）**：`triage_due = first_seen + 2h`（有成因、負責者、下一步）；`term_due = first_seen + 72h`。`first_seen`＝看板第一次看到該筆非綠。逾期是旗標不是狀態，逾期項持續列名。導入時的歷史項標 `backlog=true`、分開計數；main 上同一 workflow 在該筆紅之後沒有任何成功者是目前仍紅，不算歷史。
- **時間相依閘**：舊提交重跑仍紅的，走 4／7（重跑紅＋修復證明 ⇒ FIXED，證據註記 `time-gate`）。閘本身列缺陷：重跑（`GITHUB_RUN_ATTEMPT>1`）時新鮮度以 HEAD 提交時間為現在。
- **重跑排程**：同一 workflow 一次至多一支、該 workflow 有排隊或進行中 run 時不發（舊提交帶舊併發設定，會互殺）；本次守護 run 自己（與排在它後面的同 workflow run）不算忙碌，否則守護自身的紅永遠不重跑。GitHub 拒絕重跑 ⇒ 記次數與原文（看板列名、排到後面、同趟換下一筆；該趟首次被拒 rc 3）；被拒但 run 已在進行或 attempt 已前進＝別人先做了，不算失敗。同級之間最久沒動過的先：沒重跑過的自然是舊的先，沒機器時剛試過的排到後面，別支不會餓死（只看建立時刻的話，最舊那支會一直插隊）。
- **預跑分支（`ci-preflight/*`）兩邊動作**：等待端是第一線（每支即時重跑 2 次，排不到機器的那支一跑完就發、不等其他支；之後每 15 分一次，macOS 連 2 次容量紅且在分支頂端就改派；`ci_wait --once` 內 `actuate.preflight_retry`），守護是後備（紅後 30 分內不動；同提交已有較新 run 的舊 run 不重跑）。兩邊發動作前都以 GitHub 事實防重複。**逐支處理**（OI-20261209-006）：外部因素（容量、`classify.EXTERNAL`）只重跑那一支；另有真紅時整體仍紅、真紅一律不重跑，末行帶 `external=<w,…>`。預跑閘只有純容量紅才退避續等；有真紅、或外部服務錯誤的重跑次數用完，立刻判紅並放開合入鎖（真缺陷的 log 也可能帶 503／429），那幾支由看板接著重跑。
- **macOS 優先序（A11；arm64 機器稀少，一次推送的 5 個 job 就佔滿 5 併發）**：`0` 主線合入預跑（`ci-preflight/*`）＞`1` main 最新提交＞`2` 其他（nightly、其他分支）＞`3` 舊紅重跑。有任何更高優先的 macOS run 排隊或進行中 ⇒ 不發舊紅重跑（狀態仍 RERUN，原因 `yield`，不耗重跑次數）；舊紅重跑全域同時至多一支。**不取消任何 run**：讓路只靠「不發」，取消會把那筆變成自己造的 `cancelled`（掌舵者 2026-12-24「不能見紅」；原 `--board-yield` 已移除，鎖＝`NothingIsCancelledTest`）；已在排隊的舊紅重跑全域至多一支，等它跑完。唯一例外＝排隊超過 6 小時還沒開始的（表 1a，`actuate._cancel`）：它佔著位子又永遠不會跑，不取消 GitHub 也不准重跑。門檻依據：領不到機器的工作 GitHub 15～21 分就放棄（量 21 個）。實例：run 51396249438 卡在 queued 兩天，11 筆 macOS 舊紅全部 `yield`、一筆都沒重跑（OI-20261226-007）。守衛對這種 run 只給到點後 1 小時，之後不收「重跑中」當理由；看板記下 GitHub 自己的 409 原文時例外，沒領到機器這類照舊放行、真失敗照擋並給修復的路。實例二：run 51351334085（2026-12-26）重跑被收下後次數不加、沒有新 job，一般取消、強制取消、再按一次重跑都被拒；照原寫法守護第一趟就會自己變紅，滿 7 小時起擋下所有合入與推送。25 天期限不構成插隊理由，逼近時列入固定 Issue 出聲。
- **macOS 重跑自動換機器**（OI-20261218-001）：`macos-smoke`、`macos-unittests`、`macos-nightly-full` 第一次用 arm64，`github.run_attempt>1` 就用 `macos-15-intel`。WHY：main 反覆變紅幾乎都是排不到 arm64，再排同一種機器多半再撞一次；GitHub 在每次執行當下才決定機器（2026-12-25 真跑 run 51699373165：同一支 run 兩次執行的 `labels` 不同），所以那支紅自己就能轉綠，不必另派一支。代價：只在 arm64（或較新 macOS）才壞的缺陷，重跑可能在 Intel 轉綠；守衛不擋，但首次真的失敗照樣記偶發信號（往回跳過沒機器的那次，下一條）、換機器才綠的每次點名（下一條），下一次推送的第一次執行仍在 arm64。最近一次執行已經在 Intel 時，看板改派改成直接重跑。`macos_runner` 另有 `macos-26-intel` 可手動 dispatch；重跑用的標籤這次不改，主控先在 main 手動用它跑綠一次才另外改，之後重跑就能保持同一個 macOS 版本。舊提交的 workflow 沒有這一段，重跑照舊排 arm64。`macos-nightly-full` 原本不換（沒在 Intel 驗過），2026-12-26 補上：12-21 那支每週深度回歸四次都排不到 arm64、滿 15 分鐘被取消（run 50850853254），不換就永遠轉不了綠；Intel 真跑結果記在 OI-20261226-017 的結案證據。

- **修訂（2026-12-30，OI-20261230-002）**：改派（另派一支手動 run）只用在手動派的 run；推送紅一律自己重跑（重跑本身就換 Intel），另派的代替不了它、還多佔 5 個 macOS 名額。預跑的等待端不再改派。`macos-compat-ci.yml` 新增手動輸入 `only`（`all`｜`nightly`）：為夜間工作的修復證明另派時帶 `only=nightly`（預跑閘與看板印出的指令），紅在 smoke 或分片仍派整支。
- **偶發（J4）**：success 且 `attempt>1` 的首次紅記一筆信號（workflow、job、測試名）；同鍵 14 天內兩次 ⇒ 立缺陷群。「首次紅」＝往回最近一個有真失敗的 attempt：沒領到機器或只有取消的略過繼續找，往回全是這種才記空鍵（非偶發）。鍵的 job 名去片號（兩個提交之間測試會換片）；舊版含片號的鍵讀進來就併掉，舊 Issue 靠信號列記下的編號認回。紅的那支 job 與轉綠那次的 `labels` 不同（外部 PR 除外）另記 `moved`：守衛每次列出近 14 天的 run、job、測試名，末行加 `moved=<run 數>`，rc 不變。

#### 四、缺陷群與派修（A7、A8）

- 成因群鍵＝`workflow | job | 失敗測試名（排序）`；抽不到測試名改用失敗 step 名，並另立 `抽取失敗` 群（附 log 尾段；log 已過期記 `log-expired`）。
- 修復項的唯一住處＝GitHub Issue（標籤 `ci-defect`，隱藏標記 `ci-group` 只認內文第一行，判定標籤 `verdict:rooted|bypassed|open`）。寫進 Issue 標題與內文、OIR 標題、任務書的外來字串（分支、workflow、測試名、log）一律過 `board.safe_text`：`<`、`>` 逐字元刪除（單趟封閉，拼不出註解標記）。雲端只寫 Issue，不寫 OIR 帳；認領以 Issue 留言 `ci-claim: <誰> until <時刻>`，過期即視為無人。
- **派修（REQ-AP-CI-53）**：每小時一次、零 token 的本機排程（`AutoSDD_CIRepair_Dispatch`；`ci_wait --board-dispatch[-install|-remove|-status]`，載具沿用 OIR 的排程後端，Windows／macOS 同介面）做兩件事。①缺陷群進主控積壓（OIR `kind=work`）：新紅群各一筆、scope `ci-board`、排在其他積壓之前；歷史群（未終態成員全是首次匯入的積壓）全部合成一筆「歷史缺陷群判定」、scope `ci-board-history`、不插隊。群沒有未終態成員即結案；有視窗在線時由它來修。同一群的新紅任一 14 天窗內有 3 支以上不同提交都由修復證明收掉時，另掛一筆「反覆」待查（同樣 `kind=work`、scope `ci-board`；不擋 `FIXED`、不自動結案；結案後要有更新的一支紅才再掛）。②沒有人在線時起無人窗口（沿用無人喚醒的全新 session 路：`claude -p`＋`settings.unattended.json`＋`spawn_env()`，授權範圍不擴大），條件全部成立才起，否則印原因代號並落 `ci_repair_log.jsonl`：看板可信且未逾 6 小時；有超過 2 小時的待修群（`ci-e2e/*` 分支與 `ci-e2e-probe` workflow 的舊紅是當年刻意造的，永不成為候選；探針現已恆綠、沒有造紅的選項）；只取群內事件為 push／schedule／workflow_dispatch 的成員寫任務書，一個都沒有才跳過（fork／PR 的 log 不餵給有推送權限的代理；`workflow_run` 可由 fork 的 PR 完成而觸發，而 REST 的 run 物件一律回本 repo 的 head repository、也不指向觸發它的 run，取不到來源就不可信）；Issue 上無有效 `ci-claim`；72 小時內嘗試少於 2 次；2 小時內沒有人在工作（`presence.py`：本 repo 全部 worktree 與其子目錄的逐字稿，含真人 session 的子代理 `<sid>/subagents/`；看記錄時間戳；列不出 worktree 或一個逐字稿目錄都沒有＝量不到＝不派）；額度判決 CONTINUE 且已量到；本機沒有另一個修復窗口，也沒有停不乾淨的舊窗口。一拍一群，順序＝新紅（最久者先）＞偶發群＞歷史群；有新紅還不滿 2 小時，歷史群讓位。

  > **2026-12-29 加註（OI-20261229-003）**：這支排程不再安裝（預設拒絕）。它原本做的兩件事：①缺陷群進主控積壓，改由在線主控的背景 `--board-check` 做；②起無人修復窗口，取消，改由在線主控修。
- **窗口只交修正檔（OI-20261224-013；`repairfix.py`）**：無人窗口的授權不放寬，不提交、不合入、不推送。派修程式先從 main 開一棵不掛分支的拋棄式工作樹（`<暫存根>/ci_repair_wt_<issue>-<時戳>`；開不成就不認領、不計次），窗口只改那棵樹，另留 `handback.md`（診斷）與 `verify.txt`（驗證紀錄）；結束後程式把差異存成 `ci_repair/<issue>-<時戳>/fix.patch`＋`fix.json` 並收掉工作樹，主工作樹一個字都不動。有差異＝**待合入**：Issue 留 `ci-repair-fix: <嘗試時刻> base=<提交>`，不計修失敗，也不再派第二個窗口（代號 `fix_waiting`；別台機器產的也認），直到被退回或它的 `CI-Fix` 進 main。沒有差異、或動到 `.claude/`＝這次修失敗。滿 2 小時沒合入：守衛的擋下原因、收工關與開窗簡報都寫出套用指令。在線主控 `ci_wait --board-fix <issue> apply`＝新分支＋工作樹、`git apply --3way`、提交（自動帶 `CI-Fix`）、跑 `autopilot check`，再走一般合入；`drop --proof <原因>`＝退回，那次嘗試回復成修失敗。帶 `AUTOSDD_UNATTENDED` 時 `apply` 一律拒絕（子行程提交會繞過 hook）。
- **待判定與待修分開**：歷史群沒有 `verdict:` 標籤即「待判定」，不派修（即使重跑仍紅；之後再紅出新成員就回到新紅）。出口 `ci_wait --board-verdict <issue> rooted|bypassed|open --proof <提交或說明>`：`rooted` 須指得出提交 SHA，程式向 GitHub 驗證它在 main 上、不是群內紅提交本來就含有的、且群內最新的紅之後有含它的 main 綠（同 job 成功；舊守護紅的 job 已改名或拆出，以看板版守護 job `evidence.GUARD_JOB` 成功為準）；另要證明原失敗測試在綠 run 真的跑過且通過（十一）；通過後在 Issue 內文第二行記 `ci-rooted:<SHA> <判定時刻> <測試證據>`，只有標籤沒有紀錄者不生效；`bypassed`／`open` ⇒ 待修，只是紀錄、不是理由。沒有 job 名的群（拿不到修復證明）與一再復發的群，Issue 內文與派修任務書寫明「只收 `rooted`」與指令；Issue 早已開好而群後來才變成一再復發者，那一趟對它補一則留言（內文記號使同一次只留一則，撤 `rooted` 時記號一併拿掉）。看板摘要行分列 `needs_verdict`、`to_fix`，固定 Issue 列出待判定群。
- **偶發群**沒有非綠成員：由看板 `signals` 列上的 Issue 編號與開關狀態進派修候選（派修前向 GitHub 查各 run 事件，只取可信者）、OIR、摘要行 `flaky` 與固定 Issue；`--group-status` 對仍開著、未判定 `rooted` 的偶發群回 1。14 天沒再偶發即自看板淡出（Issue 仍開），固定 Issue 留一行「另有 N 個偶發群已 14 天未再犯，Issue 仍開」。成員只剩 `never_landed` 而無未終態者的非偶發缺陷群，留言說明後關閉（不刪任何 run）。
- 認領期限＝窗口牆鐘上限（不提早釋放，留給 CI 與看板判定）；逾牆鐘停整棵行程樹（扁平單一家 `proc_tree`：Windows 把子行程放進 Job Object，父行程先結束的孫行程也停得到，終結後確認成員歸零；POSIX 殺行程群組並確認群組清空，自行 `setsid` 的子孫看不到）。確認不了＝停不掉：寫進 Issue 留言與日誌，並落 `ci_repair_window.wedged`，人工刪除前不起下一個窗口；留言（認領、嘗試、BLOCKED）只採信 `authorAssociation` 為 OWNER／MEMBER／COLLABORATOR 者（repo 公開），欄位缺席＝讀不到；任務書由程式產生；結束只留結果留言，**不採信代理自述**——原測試在 GitHub 轉綠才算修好。2 次仍未轉綠 ⇒ Issue 掛 `ci-repair-blocked`，固定 Issue 與開窗簡報最前面列名，投影為 BLOCKED／掌舵者；拿掉標籤即重試（只計最後一則 BLOCKED 留言之後的嘗試）。冪等鍵＝Issue 編號。
- 群內全部成員到終態或離開母體，且（有轉綠修復提交或判定 `rooted`）才關 Issue。開／重開／關 Issue 被拒記進看板 `notes`（固定 Issue 橫幅）、該趟 rc 3、下一趟補做。缺陷群標籤每趟至多建一次。

#### 五、源頭不再產生取消與略過（A5、C4）

- push／pull_request 觸發的 workflow 與 job 層併發組尾端加 `-${{ github.sha }}`，`cancel-in-progress: false`。
- 必須序列化的固定組（突變歷史累積、nightly-full、nightly-alert、chaos nightly、artifact-cleanup、守護）加 `queue: max`。job 層 `queue` 官方頁只在通則敘述、範例在 workflow 層，推送前以預跑分支驗證。
- 任何 workflow 不得產生 run 層級 skipped：條件放到步驟層（`ci-red-guard`、`autoclaude-pg-e2e-on-label`），另以靜態鎖要求每種觸發事件至少有一個無條件 job。
- 代價（重放量測）：macos-compat-ci 每次推送 5 個 macOS job、合計約 41 job 分鐘；重放 287 次推送、5 併發、不取消：整輪耗時 p50 10.4、p90 10.4、最大 12.8 分，多出的排隊最大 4.4 分。未計 nightly-full 與其他 macOS 用量（推論：影響可忽略）。

#### 六、執行者

- `ci-red-guard.yml`：只有 `schedule`（`23 */6 * * *`，一天 4 次）與 `workflow_dispatch`（2026-12-30 起，見十二）；workflow 層 `concurrency: {group: ci-red-guard, queue: max}`。`checkout` 不保留憑證。取證牆鐘 20 分、途中每 50 筆先存看板（沿用上一份清單時間）。上線開關：repository variable `CI_BOARD_ENABLED` 不是 `true` 就印明並成功結束（預設關，合入不會開跑）。沒做完的事由下一趟排程或本機補一趟接手（十二的對照表）。權限 `contents: write`、`actions: write`、`issues: write`、`checks: read`。
- 守護不派發任何 workflow（改道重跑 macOS 除外，`actuate`）；也沒有任何只睡覺的 workflow。

- 額度（`GITHUB_TOKEN` 每小時 1000 次）：開趟先問 `rate_limit`，少於固定開銷（可能讀全量的趟次另加整份清單頁）加依待辦量的寫入預留就整趟不做（rc 0、印 `CI_BOARD_SKIP=quota`，下一趟再做）；取證上限每趟 600 次呼叫且扣掉預留，超出者留 TRIAGE、下一趟續做；最後 20 次只給看板寫入；被速率限制擋下的呼叫不算失敗。
- 清單：平時讀最近 3 頁加看板存量（發過重跑與在途者逐支重讀）；逐結論計數不等、有未取證的舊項、有比最近 3 頁更舊的 run 要整筆取證、有更舊的紅要比修復證明（清單外的綠看不到、水位會推過頭）、或滿 24 小時讀全量。舊紅的修復證明比對至多每小時一輪（`listing.OLDER_EVERY`，看板欄 `proof_at`）：一小時內不為它讀全量，別的原因讀了全量也不重查舊紅（水位原樣，下一輪仍看得到那些綠）。守護趟清單沒有本次 `GITHUB_RUN_ID`、⇒ `unknown` rc 3 且不更新看板。總數比上一版少超過 5% 時改讀全量。只要看板上有 run 不在清單裡（不看比例）就逐支查詢（一趟至多 `listing.GONE_CHECKS`、平均抽、次數不扣取證預算）：查到 404 的記 `deleted`；沒查到的留在看板、不得當成已刪、該趟也不排重跑（看板列數與 GitHub 計數不等會讓下一趟讀全量接著查）；任一支查得到、清單是空的、大減時對帳不符或查詢失敗 ⇒ `unknown`、看板不更新。
- 看板母體只算 run；固定 Issue 與 `--board` 另印一行 main 最新提交 job 層的略過／取消數。
- 看板寫入以 git 快進推送做樂觀鎖。被拒時先看別人改了什麼：除了判定列，跟自己上次讀寫的一字不差（`board.seen`），就三方合併後直接再存（`verdicts.save_over`，至多 3 次；別人動過的群照別人的，其餘照守護這一趟的），不整趟重算；別的也變了（別支守護、記下刪除的）才整趟重算一次。兩趟都搶輸不判紅：看板時間不動、下一趟再來，一直寫不進去就由過期的看板讓各關擋下（OI-20261226-005；真例：2026-12-26 逐群送判定時，main 的守護 run 51843133924、51843375453 因搶輸而紅）。

#### 七、投影（A4、A10、C6）

- 看板分支不見而固定 Issue 還在＝重建：印警告、看板與 Issue 寫「重建於何時」（期限自此重算）；首次匯入時除「目前仍紅」（main 上同一 workflow 之後沒有任何成功）者外標 `backlog`，目前仍紅者照新紅派修；重建同一規則，另外超過 30 天重跑窗者一律標積壓。
- 固定 Issue（標籤 `ci-board`，常開、全綠時顯示 0 與時間）：`trust`、產生時間、非綠總數與三結論分列、各狀態數、逾期數、歷史積壓數、待判定與待修群數、偶發群、最久一筆（id、時長）、負責者、未終態逐筆（超過 60k 截斷，連到 `ci-board` 分支目錄頁並附解出全文的指令）。看板檔＝gzip 的 `board.json.gz`（上傳量約原文的十二分之一，本機頻寬小時原文整份寫不進去）。看全文：`git fetch origin ci-board && python -c "import gzip,subprocess,sys;sys.stdout.buffer.write(gzip.decompress(subprocess.check_output(['git','show','FETCH_HEAD:board.json.gz'])))" > board.json`。舊格式 `board.json` 仍讀得到：分支上還是舊檔時只有 GitHub Actions 能升級，本機照舊格式寫（雲端舊程式只認舊檔名，看不到會整份重建）。升級後舊檔名放極小的墓碑檔（schema 認不得），重跑舊提交的守護 run 會停下來而不重建。
- 開窗簡報與 CLI 印同一行 `CI_BOARD=…`（不得只印「無無主紅」一類單一數字）。看板超過 14 小時（`gate.STALE_HOURS`，推算見十二）未更新或讀不到 ⇒ 明說過期或讀不到（`--board` rc 1／3、`--group-status` rc 3）。本機對帳看到清單時間之後另有非綠未入板 ⇒ 簡報改印 `CI_BOARD=unknown`；超過一個排程週期（`local.UNLISTED_GRACE_MIN`＝`STALE_HOURS`）仍沒入板 ⇒ 對帳 rc 1、收工閘推回。
- 收工關（Stop hook，只讀本機快取；`stopgate.py`）：有非綠沒有理由（十一）、對帳不符推回；同一 session 同一批紅第一次推回後，120 分內只印一行、不推回，出現新的紅立刻再推回（十二 D7）。判不出（讀不到、不可信、快取逾 60 分、缺席或壞掉、開關沒開、判準模組載不進來）一律推回並叫背景對帳；同一原因 2 小時內不重複推回，但每次都有看得見的一行並記進 `ci_red_gate.jsonl`（推過的時刻記 `ci_board_gate.json`；`watch` 只問現況、不佔掉那一次）。第二次 Stop、無人窗口、逃生口、額度牆、已交棒的舊視窗不推回，同樣出聲留紀錄。`sessionctl watch` 對「快取不能用」先等背景對帳 10 分再叫醒；同一批紅（以 run 與第幾次嘗試為鍵，清單沒列出的也算）120 分內只叫醒一次，本機未推筆數之類的事實變了不算新事件（`stopgate.woke_keys`；OI-20261226-001）。

> **2026-12-30 加註（OI-20261209-006）**：快取逾 60 分、看板過期、對帳不符或讀不到時，簡報一律印 `CI_BOARD=unknown`，離線者寫明「離線 N 小時，新紅還沒查」與查法；收工關「不推回」的每一條路（含提示行、額度牆、AskUserQuestion、第二次 Stop）都印看得見的一行，且不佔掉那一次推回。近 30 天守衛視窗之外前，逾 25 天仍未到終態的紅，簡報與收工關各點名一行（只出聲不擋）。
- 量測（J5）：14 天非綠率＝窗內「曾經非綠」的 run／窗內建立的全部 run（以看板的 items＋resolved＋信號計，轉綠與刪除不會讓數字變好看）；cancelled 與 failure 分列；目標 <3%。指令 `ci_wait --board-rate` 印比率與分母。分子分母都不含守護自己的 workflow（`model.SELF_WORKFLOWS`，含已退役者）；輸出的 `unattributed=N` 是沒記 workflow 的舊刪除紀錄（仍計入，隨 14 天窗淘汰）。

#### 八、失效模式

| 失效 | 行為 | 誰看得見 |
|---|---|---|
| GitHub 暫時讀不到（5xx、逾時、斷線） | 保留舊清單與時間，看板標「本趟沒更新」（`missed_since`），守護 rc 0；連續超過 2 小時 rc 3；看板滿 14 小時沒更新各關判不出 | Issue 橫幅、簡報、守衛 rc 3 |
| 憑證失效、權限不足、壞 JSON、對帳不符 | `unknown`、rc 3、保留舊清單 | 守護 run 紅、Issue 橫幅、簡報 |
| 部分清單（中途頁失敗、數字對不上） | 同上 | 對帳式列出兩邊數字 |
| macOS 無機器，多方同時要（預跑、main、舊紅） | 低優先不發或讓路；高優先自身被零步驟取消 ⇒ 依容量類退避重跑（仍排在舊紅之前）；舊紅因長期讓路逼近 30 天 ⇒ 逾 25 天列名升級 | 固定 Issue、`reason=yield` |
| 排程不來 | 本機推送、`ci_wait` 等到紅時自己補一趟（`--board-refresh`）；完全沒人在線時看板時間不動 | 簡報 14 小時新鮮度 |
| 守護被停用／workflow 被拒收 | 雲端停 | 本機獨立對帳（自己查 `total_count` 比看板）與新鮮度 |
| 寫看板／寫 Issue 失敗（搶寫輸了不算，見六） | rc 3，下一趟重算（狀態由 GitHub 事實重建） | 守護 run 紅 |
| 兩趟同時跑 | 併發組序列化；本機與雲端撞寫以快進推送拒絕；重跑已在跑的 run 被 GitHub 拒絕＝冪等 | — |
| 本機關機一週 | 雲端照常重跑、記群、逾期旗標；派修停 | 固定 Issue 逾期數 |
| 守護與本機同時停 | 固定 Issue 停在舊時間戳（**無第三來源**，已知限制） | 掌舵者看時間戳 |

#### 九、模組（A9：先刪併再加；`tools/lib/ciwait/` 22 檔 → 15 檔，非空行約 3,100 → 2,400 以內）

| 處置 | 檔 |
|---|---|
| 保留 | `__init__`、`core`、`once`、`failures`、`classify`、`capacity`、`ghio` |
| 新增 | `model`（凍結型別）、`population`、`decide`、`evidence`、`actuate`、`board`、`local`、`repair`、`presence`（有沒有人在工作）、`tick`（合成一趟）；守衛（十一）：`gate`（唯一判準）、`stopgate`（收工關與本機快取）、`proof`（測試真的跑過）、`rooted`（根治判定要驗的事）、`hidden`（綠 run 裡的紅 job）、`missed`（本趟沒更新）、`localfacts`（修正卡在本機哪一步）；`repairfix`（無人窗口的修正檔） |
| 併入後刪除 | `census`→population；`greenproof`、`facts`、`flaky`→evidence；`heal`、`backoff`、`reroute`→actuate／decide；`cloudguard`、`tracking`→board／tick；`redaudit`、`mainred`、`brief`、`sweep`、`orphanwork`、`oirview`→local；`tools/probe/ciwait_red_census.py`→`ci_wait --board --recompute` |

出處：[concurrency 語法（queue）](https://docs.github.com/en/actions/writing-workflows/workflow-syntax-for-github-actions)、[queue 上線公告](https://blog.github.com/changelog/2026-05-07-github-actions-concurrency-groups-now-allow-larger-queues/)、[run 清單 API 1000 筆上限](https://docs.github.com/en/rest/actions/workflow-runs)、[重跑限制](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)、[GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token)、[併發與速率上限](https://docs.github.com/en/actions/reference/limits)。

#### 十、修復不留後遺症三問

換機／換人：狀態全由 GitHub 事實與看板檔 `board.json.gz` 重建，不依賴本機痕跡；本機只讀。文件一致：PRD 修訂列、本節、TCS §9.13 同批；舊 §21.13～§21.15 編號不再使用。之後再看：job 層 `queue: max` 須預跑驗證；`workflow_run` 已移除，重跑完成由下一趟排程或本機補一趟看到。

#### 十二、安靜的守護（2026-12-30；OI-20261230-001）

掌舵者原話：「整個CI Workflow紀錄都是ci-red-relay和ci-red-guard, 請檢討這樣的設計與間格是否合理? 請改善成最佳方案!」
「這個沒有意義更干擾判讀, 請刪除」。量測（2026-12-30，`gh api`）：近 24 小時 185 筆 run 有 180 筆是這兩支；
近 7 天 1,536 筆有 1,307 筆。前提已變：PRD §4.5.17「沒有主 Agent 在，什麼都不准自己跑」⇒ 沒人在線時
更快發現紅也沒人修，在線時本機的 `ci_wait`、`watch`、收工關本來就直接讀 GitHub。

| 裁決 | 內容 |
|---|---|
| D1 | 退役 `ci-red-relay`（workflow 檔、派發步驟、`next_wait_sec` 輸出、`_next_wait` 與相關常數）。它的舊紀錄仍在，名字只留在 `model.RETIRED_WORKFLOW`：舊紅不重跑、不建議手動派、清理時一起清 |
| D2 | 守護只剩 `schedule`（一天 4 次）與 `workflow_dispatch`；拿掉 `workflow_run` |
| D3 | 單一入口 `python tools/ci_wait.py --board-refresh`（`ciwait/refresh.py`）：看板過期、不可信、沒收錄某筆紅、收錄的是舊一次執行、有一筆還沒取證、有到點沒做的重跑、有看板清單時間之後才完成的綠 run（main 上、與未結的紅同一支 workflow；或藏紅 workflow 而還沒查過 job 層）、或看板收著 GitHub 已沒有的非綠（紀錄被刪），才派一次守護、等它跑完（上限 5 分）、讀回看板印一行（rc 同 `--board`）；否則只讀。最近一趟 10 分內完成或正有一趟在跑就不另派。呼叫點：`autopilot push` 問推送關之前、`ci_wait` 等到紅時；收工關、`watch`、簡報只印這條指令、自己不派。沒有未結的紅、也沒有沒看過的藏紅綠 run 時一次都不派。**複驗補充（2026-12-30）**：守護自己的綠以起跑時刻比（拿完成時間比會每趟都叫下一趟），所以守護自己的紅修好後要等下一趟排程，或 `--board-refresh --force` 立刻補；成功清單讀不到＝當成沒跟上去補 |
| D4 | 原本靠 15 分回看的規則改由誰接手，見下表 |
| D5 | `gate.STALE_HOURS` 6→14。推算：排程每 6 小時；GitHub 慣遲 5～7 小時，遲到量在相鄰兩趟間的變動約 2 小時；容許整趟被丟掉一次＝2×6＋2＝14。本機推送前一律先照 D3 判要不要補，這個門檻只決定「沒人補時何時判不出」 |
| D6 | 靜態鎖（`test_ciwait_tick`）：任何 cron 每天觸發 ≤4 次；沒有 `workflow_run`；沒有 workflow 步驟派發 workflow（含 `curl`／`gh api` 打 `/dispatches`、`$GH` 這類變數形）；觸發事件只准 `push`／`pull_request`／`schedule`／`workflow_dispatch`（例外須在測試裡逐一列名）；沒有超過 5 分鐘的 `sleep`／等待 |
| D7 | 收工關：同一 session、同一批紅（`stopgate.woke_keys`）推回一次後 120 分內只印一行；有新的紅才再推回。`watch` 的叫醒閂鎖與它共用 `stopgate.same_batch` |
| D8 | 守護每趟收尾刪掉自己與舊接力「已完成 ∧ success」且不在最新 8 筆內的紀錄，至多 50 筆、逐筆間隔 1 秒（`ciwait/prune.py`）。非綠一律不刪；別的 workflow 不碰；刪除失敗只印一行。只在雲端守護（`GITHUB_WORKFLOW=ci-red-guard`）做，本機的一趟不刪 |

| 原本靠 15 分回看 | 新設計由誰接手 |
|---|---|
| 重跑退避到點 | 下一趟排程；推送前或 `ci_wait` 紅時，到點沒做＝D3 會補一趟 |
| 首跑的紅要重跑 | 看到它的那一趟當場重跑（不變）；看到它靠排程或 D3 |
| 同 workflow 排隊（`yield`） | 每趟一支；下一趟輪下一支；24 小時上限（`QUEUE_LIMIT`）不變，超過照擋 |
| 重跑在途、改道、取消卡死排隊 | 下一趟讀結果；`ci_wait`／預跑的等待端自己本來就會重跑自己在等的那支 |
| 預跑分支寬限 30 分 | 等待端（`cipreflight` 每 15 分 `ci_wait --once`）不變；守護下一趟才當後備 |
| 搶寫輸了 60 秒後重來 | 同趟內合併重存照舊；兩趟都輸＝下一趟或 D3（看板時間不動，過期照擋） |
| 額度不足睡到重置 | 下一趟（6 小時大於重置週期 1 小時） |
| 整趟失敗 30 分後回看 | 守護那一趟照舊變紅（看得見），下一趟重算；本機 D3 |
| 取證預算用完、綠 run 還沒查完 job 層 | `hidden_pending`／不可信＝各關判不出；D3 補一趟 |
| CI 一完成就比修復證明（main 轉綠解掉紅） | 下一趟排程；推送前看到清單時間之後的 main 綠（同 workflow、有未結的紅）＝D3 補一趟 |
| CI 一完成就查綠 run 的 job 層 | 下一趟排程；推送前看到沒查過的藏紅 workflow 綠 run＝D3 補一趟 |

代價（誠實列出）：沒人在線時，紅最晚要到下一趟排程（名目 6 小時；GitHub 遲到時約 13 小時）才重跑與入板；
「run 綠、裡面有 job 紅」與「修好了但看板還說沒修好」沒人在線時同樣最晚這麼久。兩者都會入板、固定
Issue 與守衛，沒有漏掉。有人在線時（推送前、`ci_wait` 紅時）D3 當場補一趟：藏紅那一次推送仍照舊看板
放行，補完入板後由守衛照標準寬限判。平常日的守護筆數＝排程 4 趟；沒有未結的紅時，只有「藏紅 workflow
的綠 run 出現後、下一趟排程前有人推送」會多派（夜間兩支通常合為 1 趟；`token_guard` 突變與 PG E2E 依
推送而定，10 分節流），只在推送關與有人在線時發生。
非綠率（七）的分母含綠 run，但不含守護自己的 workflow，所以清掉守護的綠紀錄不改變比率。

#### 十一、非綠守衛：每筆非綠都要有附證據的理由（REQ-AP-CI-54；掌舵者 2026-12-24「全綠, 非綠的部分, 都要合理的理由! 請QA嚴密把守! ==> 用程式機械式守衛」）

**唯一判準** `ciwait/gate.py`：`judge(live, board, now, *, fixing=())` 純函式；各關只准呼叫 `gate.enforce`（或 CLI `ci_wait --red-gate merge|push|stop|cloud [--tip SHA] [--base SHA] [--tree DIR] [--claim-only]`；合入與推送經 `autopilot/redgate.py` 起子行程），rc 0 放行｜1 擋下｜3 判不出（不是通過）。母體＝GitHub 即時非綠（30 天內，逐結論另讀，不經看板）＋還在重跑的＋看板上「run 綠、job 紅」。末行見 TCS §9.13 (k)。

| 理由（`model.Excuse`，封閉、由證據推得、不收文字） | 必備證據 | 算結束？ |
|---|---|---|
| `capacity_retry` | 看板取證為領不到機器（annotation 或 15 分窗；annotation 寫「canceled by @」的不算）＋重跑到點後未逾 1 小時；排在同 workflow 別支後面的（`yield`）放寬到 24 小時（`gate.QUEUE_LIMIT`），再久沒輪到就擋，出路＝自己發一次 `gh run rerun`。GitHub 說正在跑就算有人在管，不看看板上的舊期限；剛跑完而看板還沒跟上的 30 分鐘內同。有人一直重跑卻一直沒機器的**沒有總時限**，等超過 24 小時起每次點名、寫已等幾小時（WHY 不擋：GitHub 缺貨時擋下推送也變不出機器，而且沒有出路） | 否，綠才算 |
| `external_retry` | 抽不到失敗測試名、且每個報錯的步驟都是下載或裝相依（或字樣出自下載工具自己的輸出）；已在跑測試的步驟一律不算（`classify.external_log`）；log 尾段有錯誤原文、至多重跑 3 次、同上期限 | 否，綠才算 |
| `fixed` | 修復證明：main 後代提交、同 job 綠，**且**原測試在那支綠 run 真的跑過並通過；抽不到測試名的紅另見下。證明已齊而守護還要照例重跑一次的也算，不必等那臺機器 | 是 |
| `rooted` | 修復提交＋判定時刻＋涵蓋該紅＋測試證據 | 是 |
| `preflight_caught`／`never_landed` | 從未進 main、分支已收掉、成因已歸群（前者限 `ci-preflight/*`；自家分支等核准而一個 job 都沒跑過的，關掉 PR 並刪分支即可，不必歸群） | 是 |
| `awaiting_approval` | 事件是 `pull_request` 且 `head_repo` 不是本 repo，結論 `action_required` | 否；不擋 main，每次列名等掌舵者核准 |
| `foreign_pr` | 同上的外部 PR，核准後自己跑紅（程式不在本 repo，擋 main 等於讓外人一個壞 PR 就停住推送） | 否；不擋 main，每次列名 |
| `legacy` | 建立早於看板首次上線時刻（`Board.started_at`）的舊守護取消／略過、刻意探針 | 是 |

- 不在表內＝沒有理由。寬限 2 小時（看板第一次看到起算；沒入板的自該次執行結束起算），首次匯入的歷史項 72 小時、逐筆算不整批豁免；過後不論狀態與負責者（已立單、修失敗、等核准）一律擋。建立滿 30 天的只計數。**刪看板洗不掉期限**：上線時刻取固定 Issue 的建立時刻，重建後逐筆起點取它與 run 建立時刻較晚者。看板時間比本機還新（超過時鐘容差）＝判不出。
- **原測試真的跑過**（`proof.py`，看板、`rooted`、候選提交三處共用）：只認綠 run **逐支列名且通過**，沒有任何推論（模組 rc 0、skip 清單沒它都不算）。同組分片（去掉 job 名尾的片號；GitHub 截成同名的也算）要整組綠，根層 unittest 再往同一支 run 的其他 job 找；略過、預期失敗、意外通過、任一 subTest 失敗或略過都不列為通過；**整個單位起不來的紅名**（pytest 收集錯誤只寫檔名、Gradle `initializationError`、根層模組載入失敗與分片當掉）綠 run 永遠列不出來，改看那個檔、類別、模組、方法有測試通過而且沒有一支失敗（同檔本來就略過、預期失敗的別支不算；新掛上去的見下）；改名沒宣告、讀不到、看不出來＝不收：那筆照擋，看板記下缺什麼（`Evidence.fix_gap`），擋下的訊息帶照做就通的指令（`exits.py`）。出路：`--proof '<SHA> run=<列得出它的 main 綠 run>'`、`test=<修復提交裡改到的替代測試>`、`job=<舊> => <新>`、`step=<步驟>[ => <新>]`（紅 log 抽不到測試名時指明看板記下的失敗步驟）；`CI-Fix: #N 舊名 => 新名`（改了幾支就寫幾行，`--proof` 的 `job=`、`step=` 同；舊名還在、或新名在紅的那次就已經有了（拿本來就綠的 job 頂替）的那一條不算數、照原名要求，不連累其他宣告；搬到別支 workflow 寫 `舊名 => 檔名.yml:新名`，上 main 後看那支檔在同提交或之後的 main 綠，還沒綠就等，綠了自動結案）。一個 job 都沒起來（workflow 啟動失敗）＝同一支 workflow 整支跑綠才算。**步驟搬家**：失敗的步驟（或宣告的新名）搬進紅的那次還沒有的 job（例：`tools/tests` 拆成分片）時，同一組的每一片都要綠、步驟成功（整支略過也算缺片）、而且跑在紅的那個平台才算；那組 job 本來就在就是拿別支頂替，不收；要有人逐個說才算搬家（`CI-Fix` 宣告的新名，或下判定的人用 `step=` 指名的那幾個；沒指名的不跟著算），不相干的新 job 剛好有同名步驟不算（`proof._split_out`）。**分在兩種 run 才跑得到的 job**：`run=` 用逗號指多支，同一支 workflow 的合起來要蓋住全部紅 job（夜間 job 每週才跑、不在最近幾支綠裡，那一支又沒有推送才跑的 job）。群裡只有一支測試改名就寫 `test=<舊> => <新>`（可寫多次）：舊名要是這群的原失敗測試、新名的檔案要在修復提交裡；別支照原名、照紅的提交逐支驗；不能和整組換掉的 `test=<替代測試>` 混用；寫的若本來就是這群的紅名就不是替代測試、不收（`rooted._swap_problem`）。
- **不是測試名的不收**（`failure_patterns`；鎖＝`test_ciwait_exits.TestEveryRedNameHasAWayOut`、`TestNamesNoGreenRunWouldEverPrint`：下列已知寫法修好後走得掉；沒列在這裡的不保證）：`ERROR gw2 - …`、程式自己印的 `ERROR …`、根層失敗訊息夾帶的 pytest 原文。收了就永遠證明不了，那筆紅滿 2 小時後會鎖住所有推送直到滿 30 天（獨立 QA s19 P1-1）。同一支 job 先後跑兩個版本而測試同名時（SDD v0.01 與 LATEST），`ci-gate.sh` 先印 `[test-scope] <目錄>/`，名字冠上它，一版的通過才不會替另一版作證；下一個步驟自動歸零。
- **略過不得替紅作證，只屬於別的平台才用那個平台的綠收**：`rooted` 用 `run=` 指別支綠 run 時，先看原本跑它的 job（修好後的綠）怎麼說。它說那支測試（或整個檔、整類）略過 ⇒ 每一條理由最前面都要有平台標籤（`[WINDOWS-NATIVE-ONLY]`／`[MAC-NATIVE-ONLY]`／`[POSIX-NATIVE-ONLY]`），標籤的平台不含紅掉的那個平台（紅的機器標籤認不出就不放行），而且 `run=` 那支裡跑在該平台的 job 逐支列名通過，才收下，證據欄記 `home:<平台>`；其他一律拒收。平台看 GitHub jobs API 的 `labels`。舊格式的合併行 `SKIPPED [n] 檔:行`：位置是它的檔、或看不出屬於哪個測試檔（共用輔助檔、pytest 自己的檔）而這支沒列名 ⇒ 當成可能被略過、拒收（只套單支測試名）。原 job 沒說略過、只是沒列名（例如指令篩掉）⇒ `run=` 那支裡**跑在紅掉那個平台**的 job 逐支列名通過才收（下一條）。根層 unittest 與 pytest 同一套。看板提示（`exits.py`）照同一條規則印：略過理由只屬於別的平台才直接印 `run=<該平台的綠>`。
- **在哪個平台紅，就要那個平台的證據**（S27c；平台＝`platforms.system_of`，機型與架構不同算同一種）：原本跑它的 job 自己列名通過即算；其餘只找紅掉那個平台的 job，`check` 借同一支 run 其他 job 的根層通過也只借同平台；紅在兩個平台時讀紅 log 分家、各要各的。同名（或宣告改名）的 job 換了平台不算轉綠（任一邊缺 `labels` 照舊），沒有測試名的紅也一樣——刻意把某支 job 搬到別的平台沒有判定可走，只能讓它回原平台跑綠或等滿 30 天。唯一例外是上一條的平台標籤。紅的 job 併進本來就有的 job：有測試名而且兩者同平台＝不算冒充，由逐支列名通過決定；不同平台或沒有測試名照舊擋。手動派的出路印給根層套件與 AutoClaude 的 pytest 名（`exits.by_hand`）：`macos-compat-ci`／`windows-compat-ci` 手動派時，根層套件在 unittests job、AutoClaude 全套在 nightly-full job（`local_ci_gate.py` 在 GitHub 上帶 `-rsfExXp --no-fold-skipped`）逐支列名；名字不是這兩套寫法的（Gradle 等）不印。
- **整個檔載入失敗**（紅名只有檔名）同 job 沒列名它：紅掉的步驟在同名同平台 job 成功、那個步驟整段（去註解空行）紅綠一字不差且 `run:` 直接看得到 `pytest`、且下述函式沒少，即算修好；步驟不成立要同平台逐支列出它的綠或 `test=`。整檔略過走平台標籤規則。
- **載入失敗的檔不能修到變少**（`testnames.fewer`）：紅的那一版會跑、修好之後不再跑的測試函式有任何一個，main 上就不自動結案；下判定收得下，少掉的名字寫進證據欄 `lost:`。不再跑＝①綠的那一版沒有它（整個檔刪掉、改名就是全部；根層模組同）；②直接標了 `skip`／`skipif`／`skipIf`／`skipUnless`／`xfail`／`expectedFailure`；③別名裝飾器（`@needs_x`）、類別或模組的 `pytestmark`：綠 log 說它沒通過，而且掛的東西前後不同（前後一樣＝本來就略過，不擋）；④新包進 `if`／`try`，綠 log 列了同檔別支卻沒列它。綠 log 逐支說它通過就不算。任一版是語法錯誤就兩版都逐行抽名（字串裡的範例才不會只算到一邊），這時只認得裝飾器。看不到的：`conftest.py`／`pytest.ini`／workflow 頂層 `env` 的排除、函式內 `pytest.skip()`、參數化清單縮短、從別的檔匯入的測試、別名沒換只改了它的條件、篩選過的步驟沒列出那個檔時的③④、Gradle 類別層紅名底下少了哪支方法。
- **候選關遇到「變少」先放行**（`candidate.py`；獨立 QA S32 P1-1）：判定只能對 main 上的提交下，合入、推送先擋等於沒有出路。別的都過了、只剩變少才放行（同一筆紅裡另一支沒過、或在另一個平台沒過照擋），並印一行「上了 main 後要有人下判定，少掉的是 …」與判定指令；上 main 後看板照樣不自動結案，沒人下判定，之後的推送會被擋。同一群 main 上的紅都已跑綠、那支綠晚於群內每一筆未結案的紅（沒進 main 的紅不要求自己有證明）時不再放行：判定現在就下得了，再放行就永遠沒人下。
- **標平台標籤的修法，候選關也放行**（獨立 QA S32 P1-3）：紅的測試改標 `[…-NATIVE-ONLY]` 略過，而且同一個候選提交上，標籤說的那個平台有一支綠 run 逐支列名通過（與 `rooted` 的 `run=` 同一把尺；一支 job 紅的幾支測試分屬不同平台時各看各的平台，`run=` 用逗號串多支），就放行並印「上了 main 後要有人下判定」。修復早就上了 main、那個平台在 main 上也列出來了（判定現在就下得了）就不放行，印的判定指令直接填好 `run=`。
- **候選關的出路依缺的種類印**（`exits.candidate_way`）：不印 `--board-verdict`（修復還沒上 main，一定被拒收）。改了名或參數＝原名先留著，改名放到下一次合入；整檔載入失敗而步驟指令或 env 有改＝改動拆到下一次合入，非改不可就在同一支 job 加一步逐支列名跑那個檔；job／步驟改名＝`CI-Fix` 行。main 上同 job 綠而沒列出時（`way_out`）另印 `test=<新測試名>`、加一步、手動派。
- **幾百個檔同時載入失敗也只問一次**（獨立 QA S32 P1-2）：先用 compare 取得紅到綠之間動過的檔（改名前的舊路徑也算；只改匯入的看差異原文就知道），沒動過的不可能少、不讀。清單列滿 300 檔、或綠的不是紅的後代，才逐檔看，至多 `testnames.MAX_SOURCES`（3）個；動過的至多讀 `MAX_TOUCHED`（50）個。看不完的寫「看不出有沒有少」，與變少同樣處理。同一次判決裡 compare、每支 job 的 log、workflow 檔各只讀一次（`quota.Meter`）。
- **其他走不掉的紅名**：pytest `ERROR 檔::類別`（單位＝`檔::類別::`）；Gradle 類別層的 `initializationError`／`executionError`（單位＝類別）、`方法 > initializationError`／`executionError`（單位＝那支方法，巢狀類別看它自己：標 `@Disabled` 或刪掉都不自動結案，改了名走 `test=類別.新方法(型別)`）；根層抽到、但紅提交的 `tools/tests` 沒有那個模組的名字（夾帶別次明細、`shard_crash::run_parallel`）不當測試名，剔光就走沒有測試名那條。pytest 與 Gradle 的名字不剔。
- **跑測工具要列得出名字**（否則紅永遠結不了案）：GitHub 上每個 pytest 指令要列得出失敗名與通過名——帶 `-v`，或 `-r` 含 `f`、`E`、`p`（慣用 `-rsfExXp`；只給 `-rs` 會蓋掉預設的 `fE`，紅了不印是哪一支），而且一律帶 `--no-fold-skipped`、`-r` 含 `s`（略過逐支印名與理由；`ci-gate.ps1` 的 `$PytestReport` 同 `ci-gate.sh`）。`ci-gate.sh`（`PYTEST_P`）、`local_ci_gate.py` 與 `integration_gate_core.py`（`ci_report_args()`）的 `p` 只在 GitHub 上加。例外只有四條 mutmut `--runner` 指令（輸出由 mutmut 吃掉）。根層跑測工具在 CI 上逐支印 `PASSED`，Gradle 由 `build.gradle.kts` 的 `testLogging` 印出；pytest 的 `SUBFAILED`／`SUBSKIPPED` 行由 `failure_patterns` 認（外層同時印 `PASSED`，不認就會誤收）。鎖＝`test_ci_gate_xdist_allowlist.PytestResultNamesCensusTest`。vitest、Playwright 抽不到測試名，走下一條。
- **抽不到測試名的紅（建置失敗、逾時；`proof.related`）**：同 job 綠還不夠，紅到綠之間要有相關提交，任一成立即可：①有提交宣告 `CI-Fix: #<這一群>` 且不只改 `.md`（空提交不算，`rooted` 指的修復提交同）；②動到紅 log 提到的檔（完整路徑，或夠獨特的檔名；`README.md`、`__init__.py` 之類不算）；③動到該 workflow 自己的檔。兩者皆無＝不相干的提交剛好綠，不算修好。沒機器、取消、外部服務、略過沒有程式可修，同 job 綠即可。滿 30 天的舊紅守衛不採計，看不出來的照收但註明 `unproven`。
- **從沒開始跑的紅（`neverstarted.py`；成因 `never-started`，沒有程式可修）**：非綠且非略過的 job **每一支**都是 0 個步驟，且 check-run 註記都是帳號付款失敗那句（字樣只定義在該檔），或夾著「沒領到機器」（至少一支是付款失敗；全是沒機器的歸容量類）。有一支跑過步驟而失敗就不算；註記讀不到＝維持原狀、下趟再讀。還能重跑的照外部因素重跑與算期限，重跑再多次也不派修；不能再重跑的，同一支 workflow 在它最後一次紅之後於 main 有綠 run 就結案（不比提交先後與 job 名；修復證明記 `no-code`），沒有綠就維持待判定。舊版取過證的項（未終態、成因 `unknown`、沒有失敗步驟與測試名）一趟至多補問 60 筆，每筆每版判準只問一次（`neverstarted.PROBE`）。真例：run 30183814876（2026-07-26）判為此類，可由 main 綠 run 49556843956 結案。
- **`legacy` 的界線不寫死日期**：`Policy.excuse_cutoff` 預設 None＝取 `Board.started_at`，即看板第一次成功上線那一趟的時刻，由守護自己寫、之後不變。上線延後不必改程式。看板分支不見而重建時取固定 Issue 的建立時刻，不會把界線往後推；取不到就留空＝一筆都不算舊帳。
- **沒進 main 的試跑紅，候選自己作證**（`ciwait/trialred.py`；2026-12-25 第二批卡在合入最後一關）：擋著的紅所屬缺陷群每一筆未結案的紅都只在 `ci-preflight/*`（推送或手動觸發）、提交不在 main 時，合入與推送不必宣告 `CI-Fix`，同一把尺驗候選（同平台、原失敗測試逐支列名通過；要「先放行、上 main 後補判定」的不算），只放行被證明的那幾筆（理由 `candidate_proven`），逐筆印憑哪個提交、哪支 run。證明不了照擋（候選跑過了就印改名宣告等走得通的路，一再復發的群另附 `rooted` 指令）；紅 log 沒有測試名時候選只改文件不算；整群都由候選作證放行的、以及只欠判定的試跑群，它的 `CI-Fix` 不算修好一群、不放行別群（只欠判定的仍放行它自己），合入開頭就照這條擋；合入開頭先講這些紅與合入期間（2 小時）會過寬限的紅，並把要跑的 workflow 列進 `CI_FIX_WORKFLOWS`。
- **頂端沒有試跑就往回找祖先**（`candidate.proven_on`；`CI-Fix` 與試跑紅共用）：合入後又加了入帳提交時，取 `base..tip` 內最近一個跑過該 workflow 的祖先作證；從它到頂端只准動與這筆紅無關的文件（`proof.relevant`：`.md` 與 `docs/**/*_Event_Ledger.jsonl`，且紅 log 沒點名）。那個祖先的試跑紅或沒跑完不往更舊找。
- **修紅放行**：提交訊息獨立一行 `CI-Fix: #<缺陷群 Issue>`，該群確實擋著，且紅掉的 job 在候選提交上全綠（先推 `ci-preflight/*`）。多群紅時修好一群即可放行；同名 job 在候選上跑過多次時看最新一次有結論的。合入開頭只驗宣告（`--claim-only`），並印 `CI_FIX_WORKFLOWS=<workflow 檔>[@dispatch],…`＝預跑必須跑到的 workflow（寬限內的群也列，等全套跑完它就擋人了）；ff 前驗 job。
- **修紅的提交不得卡死**（`cipreflight.fix_plan`）：有上面那一行就一定預跑，不論有沒有動到 CI 結構面。推送本來就會觸發的只等它；路徑不符、不聽預跑分支、或紅來自排程與手動（`@dispatch`）的，改用 `gh workflow run <檔> --ref ci-preflight/<sha>` 派。所以每支 workflow 都要有 `workflow_dispatch`、每支 job 手動時都要會跑（鎖＝`test_autopilot_cipreflight`）；`shellcheck-ci`、突變、drift、chaos、artifact 清理本來就有，`PG E2E (Labeled PR)` 與 `arch-fitness` strict 為此補上。推送端：候選 SHA 還沒預跑過（合入後又多了提交）時，`autopilot push` 自動補跑一次再問守衛；裸 `git push` 只擋、不代跑。
- **四關**：合入（開頭與 ff 前）、推送（`pushgate.push` 與 pre-push，後者在慢層之前；只守 `refs/heads/main`，預跑分支不判；目的地是本機路徑也不判——合入工具在 clone 內預演時 GitHub 的 main 不會動，修紅的提交也還沒預跑，由合入自己的兩問負責；沒給目的地照判）、收工（七）、雲端（`--red-gate cloud`；GitHub 端的必要狀態檢查待掌舵者決定）。編輯、提交、跑測試不受影響。判定與證明只在看板與這四關之間流動；推送觸發不到的紅（排程、手動），擋下訊息印 `gh workflow run <檔> --ref main`。
- **判定紀錄住看板分支**（`verdicts.py`）：`--board-verdict` 驗過才寫進看板，Issue 的標籤與第二行只是顯示，手改不生效。寫入衝突重試 3 次。`verdicts.apply` 把剛判過、守護還沒歸檔的紅投影成已封存，守衛、簡報、派修、`--group-status` 共用，判定完在本機重判立刻認得（判定之後同群又有新紅＝復發，判定作廢；以成因群認，新紅還沒編到 Issue 也算）。讀看板那一次就帶回紀錄，不另查 Issue；看板讀不到＝rc 3。看板還是舊程式寫的期間拒收 `rooted`（舊守護讀不懂新格式）；同理，守衛推上 main 之前不要在本機跑新程式的 `--board-tick`。
- **舊看板接手**（`takeover.py`）：舊程式標的「已修好」（沒有證明欄、近 30 天）每趟排進重查，證得出就補證明、否則回到待修並寫缺什麼；舊「已根治」放回待判、照當時的修復提交重驗一次，不過就撤掉並留言。守衛版程式還沒寫過看板前舊標記一律先不擋（否則守衛自己那次推送就會擋死）；接手後給 24 小時，這段寬限不重來、不因重跑變短。等重跑的外部因素在接手那一趟也給這一次寬限（舊程式只挑最舊的先重跑，別支可能已等過頭）；新建或重建的看板沒有。固定 Issue 讀不到就不寫看板（不知道期限從哪裡算）。舊綠 run 沒有逐支列名，多數要等守衛上 main 後第一輪 CI 跑綠才自動結案。
- **每一種擋下都附照貼就通的出路**（`exits.py`；鎖＝`test_ciwait_exits.py`：先真的擋住，再把印出來的指令原樣執行，然後真的放行）：改名的逐支印；一再復發的群寫明 main 綠不會自動解除；剛補發重跑而看板落後時照算在重跑，印「等守護下一趟，或在本機跑 `--board-tick`」；自家分支等核准印核准或收掉 PR；刻意造的紅印 `gh run delete`，由掌舵者執行。
- **修正卡在本機**（`localfacts.py`；只列名、不改判決）：main 有滿 2 小時沒推的提交、帶 `CI-Fix` 的分支合不進去、派修排程不在。

> **2026-12-30 加註（OI-20261209-006）**：「排隊排不到機器」（GitHub 扣著取消不了，或領不到機器）滿 24 小時，缺陷群進主控積壓；試跑分支上 GitHub 扣著排不進去的 run 滿重跑期限（30 天）即封存並寫明原因（不是修好）。看板快取全機共用，主工作樹超過 60 分沒做過「進積壓」就自己再查一次，linked worktree 的對帳不算。
- **藏在綠裡的紅**：job 層 `continue-on-error` 的 workflow 記在 `model.HIDDEN_WORKFLOWS`，守護逐支查 job，紅的以結論 `job_failure` 入板、整支重跑；還有沒查過的 ⇒ 判不出。步驟層 `continue-on-error` 與 `|| true` 連 job 結論都蓋掉，只准出現在 `test_ci_hidden_red_lock.py` 的具名清單。
- **已知的洞**：`git push --no-verify`、`AUTOCLAUDE_SKIP_HOOKS=1`、網頁上直接改 main 都不經本機守衛，要靠 GitHub 端規則；有看板分支寫入權的人仍能偽造判定紀錄；紅放到滿 30 天就只計數不擋（GitHub 已不准重跑）；`gh run delete` 刪掉的紅不擋，但末行帶 `deleted=<近 30 天筆數>`、每次列出編號；`CI-Fix` 宣告加上任一非 `.md` 檔即算「相關」（空提交與只改 `.md` 不收），內容對不對要靠審查；單行程或 `-q` 的 pytest 對 subTest **略過**只有分群行、沒有名字（只有 xdist `-v` 印具名行），外層仍列為通過（失敗的 subTest 有具名行，不受影響）。

## 22. 推送前偵測：本機檢查集由 workflow 檔機械推導（只增不改；2026-12-10 Architect＋SA 第 1 棒；OI-20261210-019；REQ-AP-CI-10～14）

- 上游：PRD v2.1 §4.5.14 R-4.5.14-9～13（v2.1.41 增列）。驗收：`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §10。§21 是「推上去之後」的閉環（已上線且有效：ba95b9fb 10:47 推、11:11 自動立案 OI-20261210-013）；本節治「推上去之前沒擋住」。§21 任何字不改。
- 掌舵者原話（2026-12-10）：「為何沒有偵測出CI, 請徹底解決, 以AISDLC的程序, 請派出Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作，與獨立審查」。

### 22.1 量化（程式答，不用猜；探針與輸出皆在 `D:\tmp\round_20261210_reports\`，唯讀）

**A. 30 天重放（`cdg_replay.py`：main first-parent 620 個提交，每個提交的變更集 × 各 workflow `push.paths` × 現行 pre-push 第 144～271 行 leg 判準逐字模擬）**

| 檢查族（CI 端執行者） | CI 會跑（提交數） | 本機 pre-push 不跑 | 本機執行者 |
|---|---:|---:|---|
| SDD `ci-gate` 全套（aisdlc-sdd-ci、windows／macos-compat-ci smoke） | 519 | 516 | `run_sdd`（只認 `AISDLC_SDD/` 前綴）；消費檔 leg 與 syspath 點修只跑 `scripts/tests` 的一部分 |
| AutoClaude pytest（autoclaude-ci；compat smoke 的 `-k path or encoding…` 子集） | 539 | 508 | `run_autoclaude`（只認 `AutoClaude/` 前綴） |
| AgentConsole engine-bridge／backend／frontend（agentconsole-ci） | 92 | 92 | **無**（pre-push 全檔無 AgentConsole 字樣） |
| 整合閘門 `--skip-full`（compat smoke） | 519 | 519 | `run_integration_gate`（只認 `tools/integration_gate*`） |
| tools/tests 全集 Linux／macOS（root-infra-ci、macos-compat-ci） | 619 | 619 | **無**（Linux 只有 merge 的受影響腿，常 `skip no_image`；macOS 無） |
| tools/tests 全集 Windows（windows-compat-ci） | 619 | 21 | `run_rootinfra` |
| shellcheck 棘輪（shellcheck-ci） | 9 | 9 | **無** |

**B. 30 天真紅（`gh run list --status failure` main；`cdg_red_jobs.txt`／`cdg_fail_<sha>.json`）**：43 筆紅 run／17 個 SHA；舊普查（已刪）當時另印 `red_runs=25 red_shas=10 uncovered=8`（保存期與 `--max-classify` 截斷，見 §21.11 E-12）。逐 job 歸類（第 22.2 節）。

### 22.2 根因分類（每類附暴露證據；無證據者入〈理論洞〉）

| 類 | 成因 | 暴露證據（run id／SHA） | 判定 |
|---|---|---|---|
| (a) leg 選擇判準與 CI 觸發不同源 | pre-push 的 leg 由**手寫路徑前綴**決定（`AutoClaude/`、`AISDLC_SDD/`、消費檔清單、`tools/integration_gate*`、f38c7ba3 的 `tools/*` 點修），CI 由**各 workflow 的 `paths`** 決定；兩者無機械對應，CI 每加一條 paths 或 job 加一個 step，本機就多一個盲區。f38c7ba3 是同型第 N 個點修（R10 ARCH-1 消費檔 leg、R67 整合閘門 leg 皆同型） | 48459359171／48459359229（ba95b9fb compat smoke 的 `ci-gate`：`test_no_unresolvable_sys_path_inserts`）；46192192484（dd9f8c54 shellcheck） | 立修（消除成因） |
| (a′) CI job 在本機**沒有任何執行者** | AgentConsole 三個 job、shellcheck、Linux／macOS 平台腿無本機對應，且無任何出聲 | 45193226601（cf5f4e93 engine-bridge `test_si_console_ingest` 黃金複本＋backend gradle）、43695563408（2a881802 engine-bridge）、43455917670（5327bfe8 `test_si_deploy_config`）、42820053546（68829fc6 backend） | 立修（engine-bridge、shellcheck）；backend 見 22.3 D-4 |
| (b) 平台腿缺 | Linux：merge 的 Linux 腿只跑一層 import 的受影響檔，且映像缺席 `linux=skip no_image` 不出聲、`MERGE_VERDICT=ok` 照放（本輪三次合入皆如此）；macOS：本機無 | Linux＋macOS 同測紅而 Windows 綠：3c7a89b9（47677421468／451 `test_sessionctl_sealhandover`）、2aee1552（47653534645／690 `test_realverify_wp71_s4u`）、9dbd0068（47613634513／561 `test_sessionctl_switchplan`）；macOS 獨紅：be02a8ed（48076564154 `test_selfimproving_backtest`）、96ff7665（45789188660）、9dd8293c（45800889508 `test_sessionctl_qv`） | Linux 立修；macOS 誠實劃界（22.3 D-6） |
| (c) 不穩（產品競態） | test_D_77：取消打在引擎建立空窗，引擎與專案鎖洩漏（`ci_b_rootcause_report.md`，b80e3cea 修 `Orchestrator._halt()`）。本機抓不到的兩重原因：①本機**根本不跑** engine-bridge（類 a′）；②即使跑，Windows 高平行下 DB 連線 `WinError 10048`（動態埠 TIME_WAIT 耗盡，OI-20261210-021）會先造成每次不同的假紅，蓋掉真訊號 | 48459359100（ba95b9fb；CI 前三次綠） | 不另立偵測器：競態屬機率事件，本機任何單次執行都不能保證命中（反重放證據：舊碼 `-n 12` 15 次 0 失敗，需專用回歸測試才 1/1 紅）；處置＝engine-bridge 腿在 **Linux 容器**跑（避開 OI-021 假紅、與 CI 同 OS），事後由 §21 閉環兜底（實證 24 分鐘立案） |
| (d) 乾淨 runner 與開發機環境差（推定） | Windows CI 紅、而本機 Windows pre-push 同一批測試照理會跑：疑為開發機狀態滲入（使用者層 env、`~/.autosdd`、`.venv\Scripts\pythonw.exe` 存在、`claude` 在 PATH）或分片後的測試間相依 | 47653534685（2aee1552 `test_quota_unattended_detail_p4…repo_venv_pythonw_wins…`）、46192192491（dd9f8c54 `test_quota_env_layers.TestLocalEnvOverrideForAutopilotClone` ×3）、48076564193（be02a8ed `test_realverify_lib`）、47613634562（9dbd0068 `test_waste_census_snapshot_v2`）、45193226396（cf5f4e93 `test_sessionctl_keepwarm`）、45789188599（96ff7665 `test_sessionctl_qv`） | **紅有證據、成因未證**：SD 棒第一步逐案重現（22.3 D-5），重現成立的成因才立修；不成立者入理論洞 |

〈理論洞〉（無暴露證據，不立修；再開症狀＝出現對應真紅 run）：TH-1 frontend（npm lint／tsc／vitest）30 天零紅；TH-2 Linux 腿一層 import 漏抓（三筆 Linux 紅是否在受影響集合外無法事後判定，因當時腿全為 `skip`）；TH-3 nightly／schedule-only job（chaos、mutation、perf）不在推送前範圍；TH-4 GitHub runner 映像漂移（§21.6 已列）。

### 22.3 設計（消除成因優先）

**D-1 CI 對應表 `cimap`：workflow 檔是唯一真相源。** 新檔 `tools/lib/autopilot/cimap.py`：
- `ci_units(root)`：解析 `.github/workflows/*.yml`，對每個 `push` 觸發、非 `continue-on-error` 的 job 產出單位 `(workflow, job, os, trigger)`；`trigger` 直接取該 workflow 的 `push.paths`（GitHub glob：`*` 不跨 `/`、`**` 跨、`!` 反向，後者覆蓋前者；無 `paths`＝全觸發）。本機**不得手抄任何 paths**。
- `EXECUTORS`：`(workflow, job) → [執行者 id…]` 的唯一表。執行者封閉集：`pp:autoclaude`、`pp:autoclaude_smoke`（compat smoke 的 `-k` 子集，逐字取同一運算式常數）、`pp:sdd_gate`（`ci-gate.sh` 全套）、`pp:rootinfra`、`pp:integration_gate`、`pp:shellcheck`（`tools/run_shellcheck.py`）、`ct:linux_unittests`、`ct:engine_bridge`、`ct:agentconsole_backend`（D-4）、`none:<原因>`（原因封閉集：`macos_host_absent`、`nightly_only`、`cloud_probe`、`no_evidence`；`none` 必帶 WHY 與再開症狀）。compat smoke 一個 job 可對多個執行者。
- `select(root, files) → (executors, uncovered)`：變更集觸發的單位 → 執行者聯集；落在 `none:*` 的單位列為 `uncovered`。
- 入口：`python tools/autopilot.py legs --files-from <檔|->`，印 `LEGS=<逗號>`、`UNCOVERED=<workflow/job…>` 兩行（末行 `LEGS_VERDICT=ok|error`；解析失敗＝error＝pre-push fail-safe 全跑，同既有 `undeterminable` 語意）。

**D-2 pre-push 改吃 `cimap`（消除 (a) 的成因，不再點修）。** `tools/git-hooks/pre-push` 在算完 `ALL_FILES` 後呼叫 `autopilot.py legs`，以其輸出設 `run_*`；既有前綴判準保留為**下限**（`run_x = 前綴 ∨ cimap`，只會多跑、不會少跑），f38c7ba3 的 `run_sdd_syspath_lock` 與 R10 消費檔 leg 被 `pp:sdd_gate` 包含後移除（同一 commit 收齊其回歸鎖與 `test_root_infra_parity` 登記）。新增 `pp:shellcheck` 與 `pp:autoclaude_smoke` 兩 leg。`UNCOVERED` 非空時印 `⚠ 本機未覆蓋：…（推送後由 CI 閉環兜底）`，不擋推送。成本：重放顯示 SDD 全套將由 3／620 升到約 519／620 次推送觸發；它在既有並行段背景跑（workers=2，同機實測 67.5 s，與 root leg 174.65 s 重疊），驗收以「pre-push wall 增量 ≤ 15%」量（TCS AT-CI-10-6）。

**D-3 容器腿一般化（消除 (b) Linux 與 (a′) engine-bridge）。** `linuxleg` 擴為依 `cimap` 選出的 `ct:*` 執行者在 `autopilot merge` 的 Windows 全套之後、`suite_lock` 內串行跑：
- `ct:linux_unittests`：既有受影響腿；`affected_tests` 改用 `cimap` 觸發集合判定「該不該跑」（`root-infra-ci` 觸發＝必跑），受影響檔演算法不變（TH-2 未證，不擴）。
- `ct:engine_bridge`：同一 Linux 映像家族加 PG18 sidecar（`AgentConsole/docker` 既有 compose 或 CI 同版服務容器），跑 agentconsole-ci engine-bridge 的同一條 pytest 指令（`cpu_budget` workers）；`--network` 限 sidecar 私網。Windows 原生不跑（OI-20261210-021 假紅）。
- **映像缺席不得靜默**：merge 先 `image inspect`，缺席即在 merge 內**自動建置**（`build_image`，建置階段允許網路，執行階段仍 `--network none`／私網）；建置失敗 ⇒ 該執行者記 `skip reason=no_image` **且**列入 `UNCOVERED`。`MERGE_VERDICT=` 新增 `uncovered=<n>` 與 `uncovered_units=`；`linux=skip` 而 `cimap` 判定 Linux 單位被觸發 ⇒ 落痕跡 `merge_uncovered` 並由 `ciwait_red_census` 計數（「本機未覆蓋而 CI 紅」＝M-PD2）。
- 模式沿用 §21.6（linux 腿已預設 `gate`）；量測吃 M-PD1／M-PD2。

**D-4 AgentConsole backend。** 30 天兩筆真紅（45193226601、42820053546）＝有暴露證據，必須有執行者或明列原因。`ct:agentconsole_backend`：`gradle:jdk21` 系映像、掛宿主 docker socket 讓 Testcontainers 可用，只在 `AgentConsole/backend/**` 觸發時跑。SD 若實測不可行（Docker Desktop socket 權限／牆鐘 > 15 分），改 `none:no_local_toolchain` 並在 SD 報告附實測輸出——這是唯一允許 SD 改執行者種類的格，WHY＝可行性只有實跑能答。

**D-5 乾淨環境差 (d)：先證後修。** SD 第一步以兩種姿態在本機重現 22.2 (d) 的 6 筆失敗測試：① `childenv` 嚴格白名單＋暫時 `USERPROFILE`／`HOME`、無 `~/.autosdd`、PATH 去掉 `claude`；② `AUTOSDD_TEST_SHARD=i/N` 依 CI 片數逐片跑（分片後測試間相依）。重現成立的姿態才落為 merge 全套的固定姿態（①→擴 `childenv`；②→merge 全套改分片順序跑、或該測試修相依），並登記缺陷；兩者都不重現者入 22.2〈理論洞〉，附輸出。**不准**未證先加姿態（三問：會不會在另一台機器回來＝未證的修法必然會）。

**D-5 結案（2026-12-31，OI-20261210-023）：改由 GitHub 預跑涵蓋，本機不再另造姿態。** 合入工具在推 main 之前，先把同一個候選提交推到 `ci-preflight/*` 分支跑 GitHub 上的 workflow（`tools/lib/autopilot/cipreflight.py`，§21.12），乾淨機器、分片順序、三個平台的差異都在那裡先現形，紅了不會進 main。原定兩種本機姿態只能近似其中一部分，而且每次合入多跑一套；因此不做。本機這一半的真機佐證＝`RV-AP-PD01`（依改動推出該跑哪一套，紅了就擋推送）、`RV-AP-PD03`（本機沒覆蓋的會明講）。再開的症狀：預跑全綠、推上 main 卻在乾淨環境類別變紅。

**D-6 macOS 誠實劃界。** 本機無 mac 主機可自動驅動（launchd／BSD 差異不可容器化）；`macos-compat-ci` 各 job 在 `EXECUTORS` 為 `pp:*`（可跨平台部分）＋`none:macos_host_absent`，`UNCOVERED` 每次出聲；兜底＝§21 閉環。再開條件＝出現可遠端驅動的 mac 主機。

**D-7 雙向一致鎖（機械物）。** `tools/tests/test_autopilot_cimap.py`：①每個 push 觸發、非 COE 的 job ∈ `EXECUTORS`（新 job 沒登記即紅）；②`EXECUTORS` 的每個鍵存在於 workflow（job 改名即紅）；③`none:*` 必帶封閉集原因與再開症狀；④pre-push 非註解行不得再出現 leg 用的手寫路徑 `case`（除前綴下限四條，逐字白名單）；⑤以凍結夾具（ba95b9fb 推送範圍的檔案清單、cf5f4e93、dd9f8c54）重放 `select`，斷言分別含 `pp:sdd_gate`、`ct:engine_bridge`、`pp:shellcheck`——三者皆為本節暴露證據的反事實。

### 22.4 失效模式與「失效可偵測」

| 失效 | 偵測物 |
|---|---|
| 新 workflow／job 沒登記執行者 | D-7 ①紅 |
| `cimap` 解析失敗 | `LEGS_VERDICT=error` ⇒ pre-push fail-safe 全跑並出聲 |
| 容器腿缺映像／docker 缺席 | 自動建置；失敗 ⇒ `uncovered=` 非零、`merge_uncovered` 痕跡 |
| 本機宣稱覆蓋、CI 仍紅 | M-PD1（覆蓋表有本機執行者卻 CI 紅；`--board-rate` 的 `CI_PD` 行）——指向 (c)／(d) 類 |
| 本機未覆蓋而 CI 紅 | M-PD2（同一行）；>0 且同一單位連續 2 次 ⇒ 該 `none:*` 須重審（`no_evidence` 失效） |

### 22.5 模組落點（依 SSOT §2；不新增模組列）

| 內容 | 落點 | 備註 |
|---|---|---|
| `cimap.py`（解析、表、選擇） | `tools/lib/autopilot/` | §3 autopilot 列補檔名；LOC 超 tier 時拆 `cimap_table.py` |
| 容器腿一般化 | `tools/lib/autopilot/linuxleg.py`（擴）＋`ctlegs.py`（新，若 linuxleg 逼近上限） | Dockerfile 仍住 `tools/act/` |
| `legs` 子指令 | `tools/autopilot.py`（薄殼一行分派） | — |
| pre-push 接線 | `tools/git-hooks/pre-push` | 非守衛面 |
| 鎖 | 新 `tools/tests/test_autopilot_cimap.py` | 新測試檔走重釘儀式（CLOSE） |
| M-PD1／M-PD2 | `cimap.red_split`（看板的 main 推送紅 job × 覆蓋表；不查本機那次有沒有真跑） | `ci_wait --board-rate` 印 `CI_PD` |
| 夾具 | `tools/tests/fixtures/cimap/`（三組推送範圍檔案清單，凍結、標來源 SHA） | — |

### 22.6 修復不留後遺症三問

1. 另一台機器會不會回來？——判準讀 repo 內 workflow 檔與 repo 內表，不讀機器狀態；容器映像以 Dockerfile 雜湊命名、缺席自動建置。mac 主機缺席是明列劃界，每次出聲。
2. 有沒有文件／座標不一致？——PRD v2.1.41 列、R-4.5.14-9～13、§16.6 列、TCS §10、SSOT autopilot 列、`test_root_infra_parity` 對 pre-push 字面登記、compat-ci `paths`（新檔 `cimap.py` 須進 windows／macos-compat-ci 與 root-infra 對應 paths）同一 commit 收齊。
3. 有沒有「之後再看」？——(d) 與 backend 的可行性是**先證後修**的明確分支，兩條出路都有交卷標準；理論洞四條各附再開症狀。
