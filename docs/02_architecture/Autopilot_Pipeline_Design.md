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
| 4 | 補連動鎖（只套工具算出、在既有上限內的值）：`--print-guard-lines` 建議值、`_TREE_FILE_FLOORS`、E501 存量、skip 普查、`MIN_TESTS`＋ONBOARDING 同步；`repin_growth_problems()` 非空 ⇒ 停 | `repin_blocked`（不改上限常數） |
| 4.5 | **載具組裝與自證**（ADR-XPLAT-018 §2；回應 ADR-XPLAT-006 爭點 5）：①clone 根建 `.venv` 連結指向主樹 `.venv`（Windows＝directory junction，POSIX＝symlink；pre-push 的 `pick_repo_python` 只認 `$TOPLEVEL/.venv`，DEF-200-315）；②全套的環境一律設 `PYTHONPATH=<clone>/AutoClaude<sep><clone>/tools`（`os.pathsep`），讓 clone 的原始碼排在 editable `.pth` 之前；③自證：以 clone 的 `.venv` 直譯器、同一份環境，在 clone 根執行 `import autoclaude, lib.quota_policy` 並印 `__file__`，兩者都必須位於 clone 之下；④（v1.2，N-03；ADR-XPLAT-018 D5）依 `autopilot/carrier.py` 的 `CARRIER_LOCAL_STATE` 白名單處置機器本地狀態：`.dev_env_state.json` 複製並驗 clone 內存在且內容雜湊等於主樹；**`.env` 不進 clone**（v1.3，R-02；取代 v1.2 的同卷硬連結）——在 clone 的 `.git/` 寫標記 `autopilot-clone`，全套環境設 `AUTOSDD_LOCAL_ENV_FILE=<主樹>/.env`，env 鏈本機層的兩個讀者家（`quota_env_layers`、引擎 `config.py` 的 `_ENV_FILES`）在「變數有設＋標記存在＋讀預設 repo 根」時改從該路徑唯讀讀取；驗：clone 根無 `.env`、以 clone 直譯器印出兩個讀者家的本機層路徑皆解析到主樹 `.env`（規則全文 ADR-XPLAT-018 D5〈`.env` 路徑覆寫〉）；產物與快取不帶 | 任一不在 clone 之下 ⇒ `carrier_leak`（附兩個實際路徑），不跑全套；白名單項缺、雜湊不等、clone 根有 `.env`，或本機層路徑沒有解析到主樹 `.env` ⇒ `carrier_divergence`（附缺項），不跑全套 |
| 4.7 | **基線**（v1.2，N-03；ADR-XPLAT-018 D5 第 2 點）：同一 clone、同一環境，在主樹本地 HEAD（未套代理提交）上跑一次步驟 5 的同款全套——clone 內 `git switch --detach <主樹 HEAD sha>` 跑、跑完 `git switch <拋棄式分支>` 切回（clone 工作樹乾淨，皆非鐵律五毀滅形態；同鍵命中快取時不切換）；以 `(主樹 HEAD sha, 白名單內容雜湊, 主樹 .venv 直譯器路徑)` 為鍵快取於 `~/.autosdd/autopilot/baseline.jsonl`，同鍵綠者重用 | 基線紅本身不中止：記下紅 leg 集合交步驟 5 判定 |
| 5 | 跑 pre-push 同款全套：以合成 stdin（`refs/heads/main <新 sha> refs/heads/main <origin/main sha>`）在 clone 內直接呼叫 `<clone>/tools/git-hooks/pre-push`，環境同 4.5；經 `sessionctl runlong`／`waitfor` 分段等待（子代理快取壽命） | 與 4.7 基線對照：基線綠＋候選紅 ⇒ `red`（附失敗 leg 與末段 40 行）；候選紅 leg ⊆ 基線紅 leg ⇒ `carrier_divergence legs=<…>`（載具或主樹本身的問題，不算代理的；產修復任務書、不 ff）；候選多出基線沒有的紅 leg ⇒ `red`（只列多出者） |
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

1. 讀 `sessionctl quota --json` 判決：非 `CONTINUE` ⇒ 不推、依判決處置（QV 設計 §3.5／§3.6）。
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
| `AUTOSDD_SESSIONCTL_GUARD_OFF`、`AUTOSDD_PARK_GUARD_OFF` | `sessionctl/forward.py`、`qw_prompt.py`、`park.py`、`qw_guard.py`（`sessionctl_guard.py` hook） | hook | 放寬閘門 | 不入族：同上 |
| `AUTOSDD_QUOTA_BURNDOWN_OFF` | `quota_burndown.py`、`quota_policy_env.py` | hook 與 agent 子行程（`--pace`、`sessionctl quota`）皆讀 | 改變 `cap` 輸入 | 不入族；**登記理論洞**：模型在指令裡設它可讓 CLI 判決的 `cap` 與 hook 判決不同（兩個答案）。無暴露證據（R197 量、不挖），進〈理論洞清單〉 |
| `AUTOSDD_KEEPWARM_OFF`、`AUTOSDD_QUOTAWALL_OFF`、`AUTOSDD_OLDWIN_AUTOCLOSE_OFF`、`AUTOSDD_RESUME_OFF`、`AUTOSDD_SENTINEL_OFF`、`AUTOSDD_SI_PATROL_OFF`、`AUTOSDD_CONTEXT_SIGNAL_OFF` | `sessionctl/keepwarm.py`、`qw_calc.py`、`qw_guard.py`、`qw_verdict.py`、`oldwin.py`、planner、`session_brief.py`、`sentinel_lifecycle.py`、`endurance_env.py`、`dispatch_granularity.py`、`parallel_shard.py`、`park_register.py`、`quota_messages.py`、`selfimproving/patrol.py`、`patrolreport.py` | 兩者皆有 | 關掉自動化（不放寬任何閘） | 不入族：方向是「少做」，不是「繞過檢查」；`SENTINEL_OFF`／`RESUME_OFF` 已有 SessionStart 🔴 出聲（DEF-200-561） |

---

## 6. CI 排隊逾時自動重跑（G2，REQ-AP-CI-01）

- 落點：`tools/lib/ciwait/core.py`（現 127／400）新增 `classify_attempt(jobs_json) -> "queue_timeout"|"other"`；`wait()` 在某 run `conclusion=cancelled` 時以 `gh api repos/{o}/{r}/actions/runs/{id}/attempts/{n}/jobs` 取 jobs。
- 判準（全部成立）：該 attempt 至少一支 job `conclusion=cancelled ∧ steps==[] ∧ runner_name=="" ∧ 14.5 分 ≤ completed_at−created_at ≤ 16 分`，且同 ref 在 `[created_at, completed_at]` 間沒有更新的 run（排除 concurrency 自取消）。
- 命中 ⇒ `gh run rerun <id> --failed`（同 sha 至多 `CI_QUEUE_RERUN_MAX=2` 次）並繼續等；末行 `CI_WAIT_VERDICT=pass rerun=queue_timeout×<n>`；超過 ⇒ `CI_WAIT_VERDICT=fail reason=queue_timeout_exhausted`（rc 1，既有語意）。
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
| `sessionctl/qw_prompt.py:77` | 「請手動」 | WP-HOOK 審視：屬 harness 信任對話框等程式做不到的人機介面 ⇒ 入例外清單附 WHY；否則改寫 |
| 月度支出上限（spend 軸撞限）提示 | 要人提高上限 | 例外：屬 `[COST]` 型人工動作（QV 設計 §3.2 第 1 列） |

---

## 9. 測試對真痕跡目錄的圍籬（N3，REQ-AP-FN-01）

- 前置普查（WP-FENCE 第一動作）：`git grep -n "\.autosdd" -- tools .claude ':!tools/tests'`，確認所有痕跡寫入者都經 `endurance_env.trace_dir()`；繞過者先收斂到該入口（同一 commit）。
- 圍籬判準住新扁平檔 `tools/lib/suite_fence.py`（`suite_` 前綴現 1 支 `suite_shard.py`，加入後 2 支 <3，不觸散落鎖）：`arm(env) -> Fence`（把 `AUTOSDD_TRACE_DIR` 設到 `suite_tmp_*/traces`、記下真 `~/.autosdd/traces` 每個檔的 (size, mtime)）、`leaks(fence) -> list[str]`（結束時比對，圍籬期間新增的列只要帶 `%TEMP%`／`$TMPDIR` 路徑、`sc-*` 前綴或夾具 sid ⇒ 判洩漏）。
- runner 只加呼叫（`fence = suite_fence.arm(...)`；結束 `rc = rc or report(suite_fence.leaks(fence))`，約 +6 行）；洩漏 ⇒ rc≠0、印檔名與首筆列。
- 平行 worker（`parallel_shard`）繼承同一環境變數；分片（`AUTOSDD_TEST_SHARD`）每片各自圍籬。
- 前置依賴：D649 修復棒合入後才派（與 HYG1 動同一 runner）。

---

## 10. 模組落點（依 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2）

| 內容 | 落點 | SSOT §2 對應 | 備註 |
|---|---|---|---|
| 合入／推送判準 | 新套件 `tools/lib/autopilot/`（`__init__.py`、`merge.py`、`carrier.py`、`pushgate.py`、`ledgersplit.py`、`locks.py`、`outcome.py`） | 函式庫列（兩支以上檔 ⇒ 第一天成套件） | 不 import 其他套件；判決以子行程呼叫 `tools/sessionctl.py quota --json` 取得（走資料）。`failure_evidence.py`＝紅燈失敗明細保全（v1.5）；`outcome.py`＝`MERGE_VERDICT`／`PUSH_VERDICT` 末行組字（v1.0 名 `verdict.py`，改名以免與 `quota_ruling`、`qw_verdict` 混淆，F-26）；`carrier.py`＝§3.2 步 4.5 的 clone、連結與自證 |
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
| 合入／推送末行組字檔名 | — | `autopilot/verdict.py` | `autopilot/outcome.py` | 與 `quota_ruling`／`qw_verdict` 混淆（F-26） |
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

- **缺口**：§3 步驟 4.7 的基線用 `refs/heads/main <head> refs/heads/main <origin>` 當 pre-push stdin。pre-push 只依 stdin 的 `<remote>..<local>` 差集決定觸發哪些 leg（不讀 HEAD）；本地 main＝origin/main 時差集為空、慢 leg 全不觸發、基線恆綠，載具造成的紅（`carrier_divergence` 本應攔下）被算成代理的 `red`。證據：WP-MERGE-D 報告〈已知設計缺口〉；座標 `tools/lib/autopilot/merge.py` 步驟 4.7。
- **修法（消除成因）**：基線與候選共用同一份 `scope_stdin`（`<new_tip>` 對 `<origin>`），兩者只差檢出內容（基線 detach 在 `head`）；基線快取鍵末尾加 `carrier.scope_fingerprint`（因 `merge.py` 達護欄層 LOC 上限 400，基線判定兩函式與基線快取同住 `carrier.py`；`git diff --name-only --no-renames <origin> <new_tip>` 路徑集合的 sha256 前 16 碼，origin 全零或取不到＝`scope-unknown`），同一 head 換範圍＝觸發的 leg 集可能不同，不得共用別的範圍的綠。
- **連動**：基線用候選範圍後，推送範圍帳本淨額棘輪（只取決於範圍差集）對基線同樣會紅；該行屬候選而非載具，`carrier.carrier_candidates` 將含「淨額棘輪」的紅行排除出 `base_red`，避免把真紅誤判成 `carrier_divergence`。
- **已知取捨**：以完整路徑集合指紋（超集、保守）而非三值 leg 旗標，因為 pre-push 另有消費檔清單與整合閘門觸發，旗標會漏；代價是不同變更範圍的候選不共用基線綠。
- **驗收**：`tools/tests/test_autopilot_merge.py::CarrierTest::{test_baseline_uses_candidate_scope_stdin_when_local_equals_origin, test_baseline_green_when_carrier_healthy_then_agent_red_is_red, test_baseline_key_includes_scope_fingerprint, test_scope_fingerprint_is_order_independent_and_unknown_on_zero_origin, test_ratchet_red_is_candidate_not_carrier}`；MU-MG-18（基線 stdin 還原）、MU-MG-19（鍵去指紋）。

### 20.3 REQ-AP-MG-03 補充：範圍 stdin 的 tip 取重釘後的 ap-ts（DEF-200-684）

- **缺口**：步驟 4.7／5 的 `scope_stdin` 用 `split_ledger` 回傳的 `new_tip`，但步驟 4.4 的 repin 會把重釘值提交在 `ap-ts` 上，tip 已前進。重釘動到的檔（暴露案例：`tools/lib/skip_tag_policy.py` 的 `_TREE_FILE_FLOORS`）不在 `<origin>..<new_tip>` 差集，pre-push 的消費檔 leg（`run_sdd_consumer`，paths 取自 `aisdlc-sdd-ci.yml`）不觸發；合入綠、後續 `autopilot push` 才在同一範圍紅。證據：2026-11-30 `suite-20261129T152737597206Z.log` 無該 leg、`appush4.log` 有且紅。
- **修法（消除成因）**：repin 之後以 `rev-parse --verify -q refs/heads/ap-ts` 重取 tip 作為範圍 stdin 與基線指紋的 `new_tip`；取不到 ⇒ `carrier_leak`（`why=no_tip`），不靜默沿用舊 tip。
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
| `ciwait.census`（新） | CI-09 歸因普查（唯讀） | `tools/lib/ciwait/census.py`＋探針 `tools/probe/ciwait_red_census.py` |
| 失敗名 regex（抽出） | `_UNITTEST_HEADER`／`_PYTEST_SUMMARY` 單一家 | 新扁平 `tools/lib/failure_patterns.py`；`autopilot/failure_evidence.py` 改 import 它 |
| 缺片字樣常數 | `shard_census` 印、`ciwait.capacity` 比對 | 既有 `tools/lib/suite_shard.py` 加 `MISSING_SHARD_PREFIX` |
| `autopilot push` ci 分支 | `ci_fail`／`ci_pending` 時讀 `--failures-json`、寫任務書、子行程開 OIR CI 項；綠時子行程 `openitems.py sweep-ci` 立即結案已綠項 | `tools/lib/autopilot/pushgate.py`（214 行，新邏輯抽 `tools/lib/autopilot/cifail.py`） |
| `autopilot merge` Linux 腿 | 受影響測試檔 × 容器 | 新 `tools/lib/autopilot/linuxleg.py`；映像 Dockerfile 落點由 SD 依 SSOT 定（候選：既有 `tools/act/Dockerfile` 擴充或新目錄，先改 SSOT 再落檔） |
| 子行程環境白名單 | 登記鍵表＋建構器 | 新 `tools/lib/autopilot/childenv.py` |
| OIR CI check 子型 | `{"ci": sha, "workflows": [...], "branch": "main"}` 的格式驗證、執行、pending 語意、結案拒絕規則、backlog 納入 | `tools/lib/openitems/{ledger,evidence,driver_run,verbs,backlog}.py`；新動詞 `sweep-ci`（verbs 354 行，逼近 400 即拆 `verbs_ci.py`） |
| OIR 參數 | `ci_poll_minutes`（建議 30）、`ci_max_open_hours`（建議 72） | `docs/06_quality/OpenItems_Protocol/params.json`（params.py 必填鍵表同步） |
| pre-push advisory | `--limit 1` 跨 workflow → `ci_wait --once` 逐 workflow；紅且無 OIR CI 項 ⇒ 子行程開項（仍不擋推送） | `tools/git-hooks/pre-push` L754～L789 |
| E2E 探針 workflow | 只在 `ci-e2e/**` 分支觸發的最小紅／綠探針 | 新 `.github/workflows/ci-e2e-probe.yml`＋探針腳本 `tools/probe/ciwait_e2e_probe.py` |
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

結案判準（CI-05）：對 W 中每條 workflow w，取 `branch` 上「是 S 本身或其後代」（`git merge-base --is-ancestor S X`）且有 w 的 run 的最新提交 X，X 上 w 最新 attempt 的 `conclusion=success` ⇒ w 綠；全部 w 綠 ⇒ rc0。沒有後代 run ⇒ pending（不是紅）。

### 21.3 雲端容量判準（CI-04）

對 `conclusion≠success` 的 run，取最新 attempt 的 jobs：
1. 容量 job：`conclusion=cancelled ∧ steps=[] ∧ runner_name=="" ∧`（該 job 的 check-run annotations 任一則命中 `CAPACITY_PATTERNS`〔初值兩條：`not acquired by Runner`、`capacity constraints`，字樣表一處定義〕∨ §6 的 14.5～16 分窗）。
2. 其餘非綠 job 必須全是**衍生失敗**：`--log-failed` 的問題行僅有以 `suite_shard.MISSING_SHARD_PREFIX` 開頭者；或 `conclusion=skipped`。
3. 1 成立至少一支且 2 對其餘全成立 ⇒ `cloud-capacity`；任何一支 job 讀不到（gh 失敗）⇒ 不判容量（保守）。run 級 `conclusion=failure` 必須有人解釋：至少一支衍生失敗，或至少一則容量證據來自 failure 級 annotation（GitHub 會因 `not acquired by Runner` 直接把 run 判 failure，即使所有 job 都是 cancelled；實例 run 49592695319，OI-20261216-003）；只有 §6 時間窗證據者不吸收。
4. 重跑：`gh run rerun <run> --failed`；同 SHA 合計 ≤ `QUEUE_RERUN_MAX`（與 §6 共用計數，痕跡讀回去重，`wait` 與 `once` 跨行程不重複燒額度）；痕跡 `ci_rerun {sha, run, attempt, job, rule: annotation|window}`。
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
- 執行：`docker run --rm --network none -v <clone>:/w:ro` 固定映像，容器內暫存寫 `/tmp`，不掛 `.venv`（刻意：重現乾淨 runner 無 `.venv` 的 env-missing 類）；worker 數取 `cpu_budget`；於持有 `suite_lock` 期間、Windows 全套之後串行。
- 模式：`observe`（預設）→ `gate`。升級判準：普查連續 ≥10 次 merge 中，`linux=red` 皆在其後 CI 對應 workflow 紅（precision=1），且 `linux=ok` 而 CI Linux 紅的漏抓率 ≤20%；達標由主控依普查輸出改參數（代決，WHY 入帳）。
- **抓不到（明列）**：macOS 專屬（BSD／GNU 工具差、`/private/var` 符號連結、APFS 大小寫、launchd）、GitHub Windows runner 映像漂移（py launcher 版本消失、8.3 短名）、需要真憑證或真 gh 的測試、全集級判準（MIN_TESTS／skip 天花板／分片彙總）。這些只由 CI-05 綠才結案兜底。

### 21.7 模組落點（依 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2；全部是既有列補檔名，**不新增模組列**）

| 內容 | 落點 | SSOT 對應 | 備註 |
|---|---|---|---|
| ciwait 新檔 `once`／`capacity`／`failures`（／`classify`）／`census` | `tools/lib/ciwait/` | §3 L58 ciwait 列補檔名 | core 323／400，新邏輯不進 core |
| `failure_patterns.py` | `tools/lib/` 扁平 | 函式庫：單檔共用工具（`failure_` 前綴現 1 支 → 2 支，未達散落鎖） | 兩套件共用，不得放進任一套件 |
| `MISSING_SHARD_PREFIX` | `tools/lib/suite_shard.py` | 既有檔 | — |
| `cifail`／`linuxleg`／`childenv` | `tools/lib/autopilot/` | §3 L75 autopilot 列補檔名 | merge 477、carrier 429 已高，新邏輯不進這兩檔（LOC 現查） |
| OIR CI 子型、`sweep-ci` | `tools/lib/openitems/` | §3 L63 openitems 列 | — |
| 探針 | `tools/probe/ciwait_red_census.py`、`tools/probe/ciwait_e2e_probe.py` | 探針列 `tools/probe/<module>_*.py` | — |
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
| CI-02 | `tools/tests` pre-push 站點鎖（併入既有 pre-push 測試檔，SD 現查） | advisory 段不得再出現 `--limit 1` 跨 workflow 取數；必呼叫 `ci_wait --once` |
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
| E2E-CI-1 真紅立案 | 真 `git push` 到 `ci-e2e/<ts>`、真 gh、`ci-e2e-probe.yml` | 旗標檔設紅 → `autopilot push --branch ci-e2e/<ts>` | 任務書含探針失敗測試名、OIR 多一列 `check.ci`、`PUSH_VERDICT=ci_fail oi=` |
| E2E-CI-2 綠才結案 | 同分支 | 旗標改綠再推 → 手動觸發一次真 OIR 驅動器（`openitems drive` 真排程一跳） | OI 由驅動器結案、證據含綠 SHA 與 run id；先前 `close --by human` 嘗試被拒 |
| E2E-CI-3 無人窗口 | `AUTOSDD_UNATTENDED` 下真 `claude -p`（realverify 沙盒） | 驅動推紅→ session 在 CI 完成前結束（預算 B 設小）→ 推綠 | OI 仍由排程巡邏結案；無任何 session 存活 |
| E2E-CI-4 容量重放 | 錄製 gh 回應（run 48110959155）＋真 `ci_wait` 行程 | 以假 gh 載具回放 attempt 1 → attempt 2 綠 | 判 `cloud-capacity`、恰一次 `rerun --failed`、痕跡 `ci_rerun` |
| E2E-CI-5 Linux 腿反事實 | 真 docker、真 `autopilot merge --linux-affected` | 以修復前 c75a40d5 為候選；再以修復分支 | 前者 `linux=red` 至少重現 2 類（路徑上限、無 `.venv`）；後者 `linux=ok` |
| E2E-CI-6 環境白名單 | 真 `autopilot merge` | 由「刻意不帶使用者層 `AUTOSDD_TEST_TMP_ROOT`」的行程鏈啟動 | 全套仍綠；`merge.jsonl` 記錄的鍵集合不含白名單外變數 |
| E2E-CI-7 普查 | 真 gh | `python tools/probe/ciwait_red_census.py --since-days 14` | 輸出類別計數、未覆蓋紅；對 E2E-CI-1 分支不計入 main 母體 |

收尾：刪 `ci-e2e/*` 遠端分支、OI 以機械結案（不作廢）、暫存放 `D:\tmp\`（mac tmp）用完即刪。E2E-CI-1～3 會用到真 GitHub Actions 分鐘數（ubuntu 單步驟、約 1 分鐘級），屬訂閱制內額度。

### 21.10 工作包（鐵律七）

| WP | 內容 | 持有面（常數／史料／消費端） | 並行 |
|---|---|---|---|
| WP-CIW | ciwait `once`／`capacity`／`failures`／`census`、`failure_patterns.py`、`suite_shard` 常數、`ci_wait.py` 旗標、夾具 | 常數：`CAPACITY_PATTERNS`、`MISSING_SHARD_PREFIX`、`QUEUE_RERUN_MAX`；史料：夾具；消費端：`autopilot/failure_evidence.py` 改 import、`shard_census` 印字 | 可與 WP-OIR、WP-ENV 並行 |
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
| E-6 | §21.6 | 未規定腿取鎖逾時 | 腿取 `suite_lock` 逾時（腿本體沒跑）記 `linux=red` 並在尾段寫明逾時，**不**記 skip、不擴 REASONS 封閉集——WHY：skip 會被普查當成「此候選無 Linux 問題」，偽綠；observe 模式下 red 不擋 ff（WP-LNX U-2） |
| E-7 | §21.6〈抓不到〉 | — | 補列：容器基底 python 為 3.12（CI root-infra 為 3.11）、容器內無 `pwsh`／`gh`；需要它們的測試在 Linux 腿上的紅不代表 CI 紅——這是預設 `observe`、升級 `gate` 需普查 precision=1 的理由之一（WP-LNX U-4；Dockerfile 檔頭同載）。任一容器腿（linux／engine_bridge／backend）判紅時（observe 與 gate 皆然），完整尾段落 `<state>/failure-evidence-<stamp>/<腿名>_leg_tail_<stamp>.log`，`MERGE_VERDICT=` 末行與 merge.jsonl 末筆帶 `<腿名>_tail=<路徑>` 指向它；ok／skip 不產檔（`failure_evidence.preserve_leg_tails`；OI-20261216-010：6a4de928 合入時 `linux=red` 查不到明細） |
| E-8 | §21.1 `autopilot merge` Linux 腿 | — | `python tools/autopilot.py linux-image build` 與 merge 一樣作用在**主線工作樹**（`carrier.main_root`），從 linked worktree 執行亦然；映像只能在 Dockerfile 合入主線後建（WP-LNX U-3）。函式 API `merge.merge(..., linux_leg=None)` 預設不跑腿，只有 CLI 恆傳入——WHY：既有呼叫者與測試不因新增功能多起 docker |
| E-9 | §21.2 `autopilot push` | 未規定 rc；無分支旗標 | `push --branch <b>`（預設 main）同時決定推送目標 ref 與 OIR 項的 `branch`；rc＝`outcome.push_exit_code`：`ok`／`nothing`／**已交接的** `ci_pending`（末行 `oi=<id>` 且無 `oi_error=`）⇒ 0，其餘（含立案失敗的 `ci_pending oi=none`）⇒ 1。WHY：`ci_pending` 是「推送完成、CI 終態已交 OIR 驅動器」，回 1 會讓無人窗口把交棒成功當失敗去修；立案失敗則沒人追蹤該 SHA，必須大聲失敗。判決仍以末行為準 |
| E-10 | §21.2 pre-push advisory | — | advisory 段讀 `AUTOSDD_CI_ADVISORY_BRANCH`（預設 main）與 `AUTOSDD_ADVISORY_OI_ROOT`（預設主樹）——只供 E2E-CI-8 載具把查詢與立案導到一次性分支與沙盒帳；`tools/tests/test_root_infra_parity.py` 以 `_PRE_PUSH_ADVISORY_ONLY` 登記 advisory 對 `tools/ci_wait.py` 的消費（自證測試在同檔） |
| E-11 | §21.3 第 4 點計次 | 「同 SHA 合計 ≤ `QUEUE_RERUN_MAX`」 | 以「輪」計（同一輪重跑多支 run 算一輪、以 `batch` 去重），沿用 CI-01 既有語意；痕跡事件名 window 規則沿用既有 `ci_queue_timeout`、annotation 規則用 `ci_rerun`，兩者讀回合計同一預算（WP-CIW 偏離 5） |
| E-12 | §21.4〈結案旁路〉偵測物 | 「已結案但 W 在後代 SHA 仍紅」 | 普查探針無 git 祖先資訊，以 run 建立時間近似「後代」；錄製資料缺 `headBranch` 欄時視為目標分支；預設只對最多 `--max-classify` 個紅 SHA 抓 log 分類，其餘誠實計 `unknown`（不猜）——普查是量測、不接閘門，近似方向偏多報（WP-CIW 偏離 7、8） |
| E-13 | §21.9 E2E-CI-1 載具 | 真 `autopilot push --branch` | realverify 案例在淺複本沙盒內呼叫同一個 `pushgate.push`（`remote_ref`＝一次性分支、`oi_root`＝沙盒帳），不經 `tools/autopilot.py` 指令列——WHY：指令列作用在主線工作樹與真 OIR 帳，會把整棵主線推到 `ci-e2e/*` 並把測試項寫進真帳；指令列 `--branch` 轉送與 rc 表由 `test_autopilot_push.py::PushCliContractTest` 鎖住，兩者走同一函式與同一 rc 表（`outcome.push_exit_code`） |
| E-14 | §21.1 E2E 探針 workflow | — | `.github/workflows/ci-e2e-probe.yml` 的步驟名含「: 」（`===== FAIL: <名> =====`）未加引號，YAML 解析失敗、GitHub 會拒收整支 workflow——收尾以 `test_suite_shard.py` 的 workflow 解析抓到並加引號修掉（WP-AP 交卷時未經任何 YAML 解析器）；E2E-CI-1～3／8 因此在合入前根本無法觸發 |
| E-15 | 檔頭 v1.5 版本註記（步驟 5 候選紅取證，`failure_evidence.py`） | 「把 `<clone>/tools/.last_failure_*.log` 複製」＝glob 收 clone 內全部失敗明細 | 基線全套與候選全套跑在**同一個 clone**（基線明細留到候選之後），glob 全收會把基線的失敗測試混進 `failed_tests`／`failed_count`：2026-12-09 合入第 4 次紅，末行 `failed_count=8`（候選實際 3 failures＋1 error），基線的 R81 系 4 支被當成候選紅，主控追錯方向。定案：`merge` 在候選全套開跑前以 `failure_evidence.failure_logs(clone)` 記下已存在的明細檔名，取證時這批照樣複製但檔名加 `baseline-` 前綴、不擷取測試名——`failed_tests`／`failed_count` 只代表候選，末行格式不變。鎖＝`test_autopilot_merge_failure_evidence.py::BaselineDetailIsNotCandidateTest`（突變「退回 glob 全收」與「merge 不傳基線記名」皆轉紅） |

### 21.12 紅轉綠閉環：重跑讓 GitHub 歷史反映「已修復」（只增不改；2026-12-17；OI-20261217-016；REQ-AP-CI-15～18）

**WHY**：掌舵者要「紅的若已修復就讓它重新變綠，否則很難判斷哪些真的修好」「重新執行、真的過就會變綠，以後全部如此辦理」。§21.1～§21.11 只保證「紅了有人接、容量類自動重跑」，但 ci-sweep 以後代綠結案後，原本紅的 run 仍永遠紅在歷史上（實例：macos-compat-ci run 49914159340、49817134417）。本節把「重跑一次、看是否真過」做成常態動作：重跑轉綠＝真修好（或本來就是環境因素）；重跑仍紅＝列出修復提交，真缺陷未修者誠實標「尚未修復」。

**元件**（皆既有檔補函式，不新增模組列）：
- `tools/lib/ciwait/heal.py`：`unhealed_reds`（母體＝main 上尚未被同 workflow＋同 SHA 較晚 success 取代的紅 run）、`fixed_by_map`（`git merge-base --is-ancestor` 找同 workflow 最早的後代綠）、`apply`（逐 run 分類與重跑）、`heal_main_reds`（`--heal-red` 入口）、`heal_rows`（ci-sweep 結案前、沿用 `once` 已讀的 run 列）。
- `tools/ci_wait.py --heal-red [--since-days N] [--dry-run]`：薄殼，末行 `CI_HEAL_VERDICT=`。
- `tools/lib/ciwait/capacity.py`：`gh run rerun` argv 字面的唯一住所（`heal.py` 經 `capacity.rerun_failed`），`RerunLedger` 痕跡。
- `tools/lib/autopilot/pushgate.py` 的 `heal_fn` 縫＋`tools/autopilot.py::_heal_red`：推送接線。

**資料流**：`gh run list --branch main` → `unhealed_reds` → 每 run 先過 §21.3 容量判準 → 容量類吃同 SHA `QUEUE_RERUN_MAX`（多輪）；真缺陷類每 run 一次（痕跡 `ci_heal_rerun`）→ `gh run rerun <id> --failed` → 下一次執行時：已轉綠者不在母體；仍紅者列「重跑後仍紅；修復提交＝<sha12>」或「尚未修復」。

**三個觸發點**（任一漏接，另兩個兜底）：
1. **推送 CI 綠後**：`autopilot push` 在 `cifail.settle` 判 `ok` 且目標為 main 時，同一行程直接呼叫 `heal.heal_main_reds`（不另起子行程；與 §21.1 `cifail` 走 CLI 子行程的既有規則不同處＝heal 只讀 gh、只發 rerun，無 OIR 寫入，不需隔離）。結果只以 `heal=<結局字>` 附在 `PUSH_VERDICT=` 末行；heal 失敗或例外不改判（`heal=error`）。
2. **ci-sweep 結案前**：以後代綠結案前對**原 SHA** 的紅 run 走 `heal_rows`，證據帶 `rerun=`／`fixed_by=`（REQ-AP-CI-17）。
3. **`ci_wait` 逾時後的下一次推送**：逾時 ⇒ `ci_pending` 交 OIR，該次不跑 heal；下一次推送 CI 綠時觸發點 1 會把仍紅的舊 run 一併納入（母體是 main 全部未轉綠紅 run，不限本次 SHA）。

**失效可偵測**：每次執行必有 `CI_HEAL_VERDICT=` 末行（`done`／`dry-run`／`no-runs reason=query_failed`），rc 0／1（有 rerun 指令失敗）／3（讀不到清單）；push 末行 `heal=` 缺席＝CI 未綠或非 main，`heal=error`＝例外；沒有 `ci_heal_rerun` 痕跡卻有後代綠的紅 run＝漏接，下一次任一觸發點會補（冪等）。`--dry-run` 全程不發 rerun、不落痕跡，可隨時稽核母體。

**與 §21.3 的關係**：容量判準不變，仍是「是不是雲端缺 runner」的唯一裁判；本節只決定「判完之後要不要再跑一次」——容量類沿用同 SHA 預算（用盡＝`exhausted`、不發 rerun）；真缺陷類預算固定每 run 一次，因舊程式碼重跑多半仍紅，「仍紅」本身即證據，不無限燒機器。GitHub 重跑視窗約 30 天，故 `--since-days` 預設 14。

**macOS 彙總 job 改 ubuntu 的 WHY**：2026-12-16 run 49914159340 三個分片全綠，但 `macos-unittests-census` 在稀缺的 macOS runner 排隊 15 分鐘後 cancelled ⇒ 整支 workflow 紅，是純容量紅（heal 重跑能救，但每次都得救就是設計缺陷）。該 job 只下載分片紀錄並跑 `tools/shard_census.py`（純 Python、無 macOS 專屬依賴；windows 版跑 windows-latest、root-infra 版跑 ubuntu-latest），macOS 覆蓋價值全在分片 job。改 `ubuntu-latest` 後它成為 act 可跑的 job，`tools/tests/test_smoke_ci_sync.py` 的 `_ACT_NO_LOCAL_RUNNER_JOBS` 同步移除該列。原則：**彙總／收集類 job 不綁稀缺 runner**（PRD R-4.5.14-17）。

驗收座標：`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.9（REQ-AP-CI-15～18、AC-CI-15a～f／17a／17b／18a～c、E2E-CI-15／17）。

### 21.13 「main 紅 → 轉綠」全路徑斷點檢討（只增不改；2026-12-17；OI-20261217-029；REQ-AP-CI-19～22）

**WHY（暴露證據）**：掌舵者原話（2026-12-17）「Github CI 又遇紅, 之前的CI QA修復架構還是有漏洞, 請確認CI是否有修復? 並檢討修復架構是否完整?! 之前說明, 必續維持Github CI全部為綠!」。§21.12 上線當天，main c6aade97 的 macos-compat-ci run 50012001015 紅：attempt 1 分片 2 拿不到 macOS runner（steps=0）⇒ 彙總 job failure；`ci_wait` 即時重跑 2 輪後 `CI_WAIT_VERDICT=fail reason=cloud_capacity_exhausted`，`--heal-red` 判 `exhausted：容量重跑已達上限，不再重跑`；之後約 3 小時沒有任何機制再碰它，本機推送又被 OI-026／027 兩個本機閘門擋住而沒有後代綠；**掌舵者先於主控發現 main 紅**。主控手動 rerun 後 attempt 4 四分片全綠，彙總 job 仍紅（`[M6 id 集合] tools/tests@linux … live 47 vs 落款 83`）＝第二個獨立成因（斷點⑧）。結論：§21.1～§21.12 的每一段都「在自己的觸發點上」正確，但從「紅出現」到「轉綠」沒有一條**不依賴主控剛好在場**的連續路徑。

**斷點表**（現況檔:行＝本節修改前的座標；「本棒」＝OI-20261217-029 是否落地）

| # | 斷點 | 現況（修前）檔:行 | 修法 | 本棒 |
|---|---|---|---|---|
| ① | 容量紅達即時上限即永久放棄 | `tools/lib/ciwait/heal.py:145-146`（`spent ⇒ exhausted`）、`capacity.py:288-289`（`handle` 回 `exhausted`）、`once.py:171-177`（判 fail 不再碰） | 新模組 `tools/lib/ciwait/backoff.py`：即時預算用完後依 15→30→60→120（之後每 120）分退避重跑同一 run，距**該 run 最後一次重跑**起算；自最早痕跡（或 run 建立）滿 24 小時 ⇒ `escalated`（落一次 `ci_backoff_escalated`、列人工清單、`ci_red` 照樣叫醒）。每次重跑落 `ci_backoff_rerun`（run／attempt／workflow／sha／step／at）；同 attempt 已發 ⇒ `awaiting`。`heal.apply` 與 `once` 共用，`gh run rerun` 仍只住 `capacity.rerun_failed` | 是 |
| ② | OIR CI 驅動器只重驗不重跑 | `tools/lib/openitems/driver_ci.py:51-73`（`evaluate` → attempt pending、重掛）；子行程 `ci_wait --once` 遇 exhausted 判 fail | 不改驅動器：它每跳跑的 `once` 在即時預算用完後走 ①（到點重跑 ⇒ pending；退避中 ⇒ fail `reason=cloud_capacity_backoff`、`ci_state=cloud-capacity`；逾 24h ⇒ `cloud_capacity_exhausted`）。真缺陷類**不在驅動器重跑**：attempt 照記 `category`／`failed_tests`（證據），一次性重跑留給 heal（推送後、`ci_red` 處置） | 是 |
| ③ | main 紅持續 N 分鐘，主控無感（掌舵者先發現） | `tools/lib/sessionctl/watch.py:52`（`ORDER` 無 CI 事件）；heal 只在推送 CI 綠後跑 | 判準單一家 `tools/lib/ciwait/mainred.py`：各 workflow 在 main 上**最新** run 已 completed 且屬紅、自 `updatedAt` 起 ≥ 門檻（出廠 30 分，`AUTOSDD_CI_RED_MINUTES` 只准下修）。`sessionctl watch` 新事件 `ci_red`（`ORDER` 緊接 quota 之後；處置列指向 `--heal-red`）；探針每 10 分至多一次 gh（痕跡目錄快取，跨 watch 共用；無快取時起手延 2 分）；同 (run, attempt) 叫醒後閂鎖 120 分，閂鎖只在真以 `ci_red` 叫醒時寫。`ci_wait --main-red` 同一判準一次性查詢 | 是 |
| ④ | 單一分片 cancelled ⇒ 整支紅 | `.github/workflows/macos-compat-ci.yml:1611-1656`（彙總 job `needs` 全分片、缺片判紅） | **刻意保留紅**：缺片＝覆蓋缺口，彙總轉綠就是假綠。補救走 ①（容量判準把「容量 job＋其餘全是缺片衍生失敗」認成容量類、退避重跑該分片）。不改 workflow | 否（設計上不做） |
| ⑤ | flaky（本機與雲端） | `heal.py:126-136`（真缺陷類每 run 一次）；`classify.py:6-7`（`flaky` 只能事後標註） | 雲端：非容量紅由 heal 重跑一次，翻綠即 flaky 得證；再紅視同真缺陷（不退避，避免掩蓋回歸），由 ③ 持續叫醒。本機：pre-push 偶發屬 OI-027 | 部分（雲端沿用 §21.12；本機屬 OI-027） |
| ⑥ | 真缺陷：heal 證據須寫修復提交並讓修復提交綠 | `heal.py:77-100`（`fixed_by_map`）、`still_red` 列 | 沿用 §21.12（「重跑後仍紅；修復提交＝<sha12>」，修復提交以「同 workflow 後代綠」定義＝必綠）；未修復者 main 最新 run 仍紅 ⇒ ③ 每 120 分叫醒主控派修復，直到修復提交綠 | 是（③ 補上無人知的缺口） |
| ⑦ | 本機閘門擋推送 ⇒ 沒有後代綠 | `tools/lib/sentinel_lifecycle.py:565`（leak_fence 誤判）、pre-push 負載偶發 | 屬 OI-026（leak_fence）／OI-027（負載），另案。本棒的退避重跑不依賴推送（直接重跑原 run），故 ⑦ 不再阻斷「容量紅轉綠」 | 否（承接 OI-026／027） |
| ⑧ | 彙總搬平台未驗剖面鍵 | `tools/run_root_unittests.py:296-302`（`skip_census_profile()` 用執行機 `sys.platform`）、`tools/shard_census.py:43` | 分片紀錄寫入 `platform`（分片實際 OS）；`merge_records` 由紀錄讀平台（缺欄位或各片不一致 ⇒ 紅）；`report_skip_census(..., platform=)` 用紀錄平台產鍵；`shard_census` 另判彙總機與分片的 Windows 性不同 ⇒ 紅（豁免表 stale 判準看執行機）。未分片本機路徑不變。workflow 鎖：三條分片 workflow 的彙總與分片 Windows 性相同 | 是（P0，先合） |

**⑧ 為何 OI-016 合入前沒抓到**：①本機沒有 macOS 分片紀錄可重放——彙總 job 只在 CI 上、吃同一 run 的 artifact；②`test_suite_shard.py` 的 `shard_census.main` 測試把 `report_skip_census` mock 掉或與分片同機執行，「彙總機＝分片機」是隱含前提、從未被斷言；③act 能跑改成 ubuntu 的彙總 job，但沒有 macOS 分片 artifact 可餵。教訓：**把 job 搬到別的 runner 時，凡是讀執行機身分（`sys.platform`／`os.name`）的判準都要改讀資料本身記錄的身分**——本棒的修法把這個前提變成紀錄欄位＋執行期判準＋workflow 鎖三道。

**與 OI-025／026 的介面**：本棒**沒有新增任何排程**——退避重跑發生在既有兩個觸發點裡（OIR CI 項驅動器每跳的 `ci_wait --once`、以及 `--heal-red`）。OI-026 修 leak_fence 時，「合法的驅動器排程」以 OIR 帳本事實辨識：工作名 `<task_prefix><item id>`（`params.json` 的 `task_prefix`＝`AutoSDD_OpenItem_`）且該 id 在帳本 fold 後為未結 CI 項（`check.ci` 存在、state 非 closed／retired）。本棒的 `ci_red` 只在 watch 加一個事件（`decide` 的 `ci_red` 參數、`run` 的 `ci_red_fn` 縫、`cli` 接探針、處置列一行），未動 watch 的心跳、duplicate、supervise 判準（OI-025 範圍）。

**失效可偵測**：`ci_backoff_rerun`／`ci_backoff_escalated` 痕跡；`CI_HEAL_VERDICT=` 增 `backoff_rerun= backoff_wait= escalated=`（`exhausted=` 退役：永久放棄已不存在）；`once` 末行 `rerun=capacity_backoff×1`、`reason=cloud_capacity_backoff`；watch 末行 `WATCH_VERDICT=ci_red`；`ci_wait --main-red` 末行 `CI_MAIN_RED_VERDICT=<ok|red|unknown>`（讀不到＝unknown、rc 3，不得當綠）。

**修復不留後遺症三問**：換機／換人——退避痕跡與探針快取都在 `endurance_env.trace_dir()`，新 session 讀回即延續排程；判準只住 `backoff.py`／`mainred.py`。文件一致——PRD R-4.5.14-18～22、TCS §9.10 同步；`exhausted=` 欄退役寫在本節。之後再看——④ 刻意不做（理由如上）；⑤ 本機與 ⑦ 屬 OI-027／026。

驗收座標：`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.10（REQ-AP-CI-19～22、AC-CI-19a～22c、E2E-CI-19～21）。
### 21.14 紅燈防範完整架構：main 上每一支紅從出現到「轉綠／被證明已修」的全生命週期（只增不改；2026-12-18；OI-20261218-005／OI-20261217-031／OI-20261218-001；REQ-AP-CI-23～27）

**WHY（暴露證據）**：掌舵者原話（2026-12-17～18，四度）「Github CI 又遇紅, 之前的CI QA修復架構還是有漏洞…必續維持Github CI全部為綠!」「請全面檢討Github CI遇紅燈的修復流程, 不要讓紅燈都沒人去檢討與修復, 請設計出完整程式架構防範!」「我看CI還有三個問題, 請問有偵測到嗎? 會修復嗎?」。§21.13 補上「紅了會叫醒」與「容量紅一直重跑」之後，main 上仍同時掛著三支 macos-compat-ci 紅（c6aade97 run 50012001015、63cb10b1 run 50053356748、11755c0b run 50100418765），63cb10b1 的 agentconsole-ci 偶發紅無人登記，14 天普查 `uncovered=2`（2aee1552、3c7a89b9）、`cloud-capacity=0`。§21.13 的每一段都「在自己的觸發點上」正確；缺的是**以單一紅 run 為主體的生命週期**——它現在在哪一步、由誰負責、憑什麼結案。

**生命週期（五步；每步一個判準住處，每步失效都有機械出聲）**

| 步 | 問題 | 判準住處 | 出聲／閘 |
|---|---|---|---|
| 0 預防 | 只有 GitHub 驗得到的變更（workflow 結構）能不能先驗再進 main？ | `autopilot/cipreflight.py`（斷點⑨） | merge 5.7：`MERGE_VERDICT=red legs=ci_preflight` |
| 1 偵測 | main 紅了沒有？ | `ciwait/mainred.py`（§21.13 ③） | watch `ci_red`、`ci_wait --main-red` |
| 2 分類 | 容量取消／真回歸／偶發／外部？ | `ciwait/capacity.judge_run`（容量，唯一）＋`classify.py`（文字規則）＋`failures.classify_reds`（普查入口，斷點⑪）＋`flaky.judge`（重跑轉綠，斷點⑬） | `CI_CENSUS_VERDICT` 的 `cloud-capacity=`、`unknown=` |
| 3 負責狀態 | 這支紅**現在**由誰負責？ | `ciwait/redaudit.audit`（斷點⑩，唯一） | `ci_wait --red-audit` 末行 `CI_RED_AUDIT=`；快取 `ci_red_audit.json` ⇒ 收尾閘（hook diff，主控親套） |
| 4 處置 | 容量 ⇒ 即時重跑→退避→**改道**（斷點⑫）；真回歸 ⇒ OIR CI 項＋驅動器／work 項＋修復分支；偶發 ⇒ 立 work 追因項（斷點⑬）；外部 ⇒ OIR human 項 | `capacity`／`backoff`／`reroute`／`heal`／`flaky`／`cifail` | `CI_HEAL_VERDICT` 的 `backoff_*`／`reroute=`／`flaky=`；痕跡 `ci_backoff_rerun`／`ci_reroute_dispatch`／`ci_flaky` |
| 5 結案證據 | 憑什麼說它已修？ | 同 run 重跑轉綠（`unhealed_reds` 退出母體）或同 workflow 後代綠（`heal.fixed_by_map`，git 祖先判準） | `redaudit` 的 `fixed_by:<sha12>`；`--heal-red` 的「修復提交＝」 |

**新斷點表**（接 §21.13 ①～⑧）

| # | 斷點 | 修前 | 修法 |
|---|---|---|---|
| ⑨ | CI 結構變更只有 GitHub 驗得到，本機全綠即進 main | OI-016 搬彙總：本機全套＋Linux 腿綠，c6aade97 首跑即紅 | `cipreflight`：`SURFACE`（workflow、`shard_census`、`suite_shard`、`skip_profile_key`、runner 剖面／分片 hunk；單一家＋`test_autopilot_cipreflight` 鎖）命中 ⇒ merge 步驟 5.7 推 `ci-preflight/<sha12>`、`ci_wait` 等受影響 workflow 綠才准 ff；容量紅走 `--once` 退避、總時限 240 分仍擋；`finally` 刪暫存分支。六條 main push workflow 的 `on.push.branches` 補 `ci-preflight/**`（鎖：`WorkflowBranchLockTest`）。推送從 merge 的載具 clone 發出、不帶跳過 hook 旗標 |
| ⑩ | 紅在帳上卻沒人推（「先不掛驅動器」）、沒有任何判準回答「現在誰負責」 | 三紅同時掛數小時，掌舵者先發現 | `redaudit.audit`：每支未轉綠且紅 ≥ 門檻的 run 須對得到 `fixed_by`／`in_progress`（後代或同 SHA 較晚 run）／`superseded`（後代紅且有主＝「已由後代修復但後代驗證未完成」，一路追到後代綠）／`backoff`（即時、退避、改道痕跡 ≤150 分且未升級）／`oir_ci`（未結且**有效驅動器**）／`oir_work`／`fix_branch`；否則＝無主紅。`--red-audit` rc 1；watch 探針（真 gh）與 CLI 刷新快取，收尾閘只讀 ≤60 分快取（零子行程）。讀不到 gh＝unknown，讀不到 OIR＝`oir=unreadable` |
| ⑪ | 普查分類器認不出容量取消 | 14 天 `cloud-capacity=0`；零步驟 job 無 log ⇒ 全落 `unknown` | `failures.classify_reds`：先以 `capacity.judge_run` 認容量，再 `collect(capacity_runs=)`；探針改用它。重跑：`cloud-capacity=2 unknown=3`（修前 0／5） |
| ⑫ | macOS arm64 連續缺容量，退避只會在同一標籤排隊 | 11755c0b attempt 1、2 皆 `not acquired by Runner`（annotation 明說 arm64 容量） | `reroute`：頂端 SHA 最新 attempt 往回連續 2 個（＝`QUEUE_RERUN_MAX`）容量取消 ⇒ `gh workflow run macos-compat-ci.yml --ref main -f macos_runner=macos-15-intel`，同 (SHA, workflow) 一次；heal 即時路徑與 backoff 到點時呼叫。workflow 新 `choice` 輸入、兩個 macOS job `runs-on: ${{inputs.macos_runner||'macos-latest'}}`、週檢只在 macos-latest 時跑 |
| ⑬ | 重跑轉綠＝偶發，沒人登記、沒人追因 | 63cb10b1 agentconsole-ci `ResearchWatchSourceApiIT > AT_965_5_1_…() FAILED` 重跑轉綠 | `flaky`：success 且 attempt>1 的 run 往回找非綠 attempt；非容量且有失敗 ⇒ 以**該 attempt** 的 job log 抽名（`gh run view --job <舊 id> --log-failed` 實測回最新 attempt，故改 GET `actions/jobs/<id>/logs`）、Gradle 形態入 `failure_patterns`；首次即 `openitems.py open --kind work`；全成立才落 `ci_flaky` 痕跡 |

| ⑭ | 自癒鏈（heal-red、改道、偶發登記、稽核快取刷新）只靠互動 session 的 `sessionctl watch`；無人在線時快取 60 分過期、收尾閘靜默放行（QA P2-3） | 沒人在線時無主紅仍無人管 | 載具＝**已登記**的 OIR 驅動器 CI 跳：`driver_ci.run_hop` 在該跳判決與重掛排程**之後**旁路呼叫 `ci_check.sweep` → `python tools/ci_wait.py --sweep --since-days 7`（`sweep.sweep_main`：稽核快取新於 10 分即略過；否則 `heal_main_reds`＋`redaudit.cli_main` 刷新快取）。旁路：90 秒上限、任何失敗只回空字串、測試注入假 `ci_script` 時不掃。**不新增排程登記**（無 `sched_acl` 路徑變動）；gh 寫入沿用 heal 既有預算（即時 2 次→退避表→改道一次，真缺陷每 run 一次），驅動器本來就會在 CI 跳內做容量重跑，無新增寫入類別。**前提與限度（明寫、不宣稱全自動）**：只在有未結 OIR CI 項且其驅動器存活時成立；完全沒有 CI 項（例如推送後沒立項）時，仍只靠 watch 與收尾閘；「推送後一律立 OIR CI 項並掛驅動器」是這條的前提（現行 autopilot push 流程未機械保證，列為 follow-up OI，見交卷）。未選 `AutoSDD_SI_Patrol`：其入口經 `si_patrol_tick.ps1`（tier3 平台原語、僅 Windows）→ `selfimproving.py patrol`（SI 自有寫入面、授權閘／沙盒租約／OFF 閘、會起 claude），塞 gh 寫入會跨越 SI 的寫入邊界與額度閘，且該排程需使用者另行 arm |

**稽核判準的邊界（P2／P3 補強，同批）**：①`in_progress` 只認建立 ≤ `IN_PROGRESS_MAX_MIN`（360 分＝GitHub 單 job 硬上限）的後代 run，卡 queued 數天的 run 不再讓舊紅永遠有主；②`oir_work` 與 `oir_ci` 同標準——`oirview.work_owned`：claim 在 `CLAIM_TTL_MIN` 內，或立案未滿 `WORK_FRESH_HOURS`（48）；③`superseded` 對**真缺陷**的語意：後代紅只代表「責任鏈指向後代那支紅」，**不**證明缺陷已修——鏈頂那支紅若無主，整條鏈回到「無主」（`audit` 由新到舊判，後代無主則舊紅落到下一組判準）；只有 `fixed_by`（後代綠）才是「已修」的證據。所以真缺陷紅被後代紅取代時，仍要有人為鏈頂立項／修復，不得因舊紅 `superseded` 就放心；④`--red-audit` 撈滿 `RUN_LIMIT`（200）或遠端殘留 `ci-preflight/*` 時輸出 `WARN`（只警示，不改判決）。

**今天三紅與兩個未覆蓋 SHA 的落點**

| 實例 | 卡在哪一步（修前） | 新架構在哪一步接住 | 現態（2026-12-18 查） |
|---|---|---|---|
| c6aade97 macos-compat-ci run 50012001015（真回歸，剖面鍵） | 步 0（無預跑：結構變更直接進 main）＋步 5（修正 4234699e 已在 main，但後代 macOS run 排不到機器 ⇒ 結構上無後代綠） | 步 0 ⑨ 預跑閘會在合入前擋下；步 3 ⑩ `superseded`→後代 11755c0b 的負責狀態；步 5 等改道 run 綠 ⇒ `fixed_by` | attempt 4 failure；有主與否取決於鏈頂 11755c0b |
| 63cb10b1 macos-compat-ci run 50053356748（同上回歸；attempt 2 cancelled） | 同上 | 同上（`superseded`） | 同上 |
| 11755c0b macos-compat-ci run 50100418765（容量） | 步 2（普查不認容量）＋步 4（退避只會在 arm64 排隊）＋步 3（無退避痕跡時無人負責） | 步 2 ⑪ 判 `cloud-capacity`；步 4 ⑫ 連續 2 attempt 容量 ⇒ 改道 Intel；步 3 ⑩ `backoff`（改道痕跡）／`in_progress`（改道 run） | attempt 2 仍 smoke＋3 分片 `cancelled steps=0`（gh 唯讀查證） |
| 2aee1552（2026-12-06，macos／windows-compat-ci 紅，無任何立案） | 步 3：紅窗 2.3 小時內無人負責、無判準出聲 | ⑩ 紅 ≥30 分即判無主（`RA::…test_replay_uncovered_2aee1552…` 時間重放） | 今已有後代綠 ⇒ `fixed_by`；普查仍計 uncovered（量測口徑：無立案座標） |
| 3c7a89b9（2026-12-06，棘輪型，三支紅） | 同上（紅窗 3.0 小時） | ⑩ 紅 ≥30 分即判無主（`RA::…test_replay_ratchet_red_3c7a89b9…` 時間重放，後代綠後轉 `fixed_by`） | 同上 |
| 63cb10b1 agentconsole-ci run 50053356317（偶發） | 步 2／4：重跑轉綠後即從紅母體消失，無登記 | ⑬ `flaky=1`、立 work 追因項（RV-AP-CI26 以同形夾具真行程驗） | attempt 2 success |

**macOS 改道的查證依據與待真 CI 驗證項**：①標籤——GitHub docs「GitHub-hosted runners」標準 runner 表（2026-12-18 讀）列 Intel x64：`macos-15-intel`、`macos-26-intel`；arm64：`macos-latest`、`macos-15`、`macos-26`；選 `macos-15-intel`（與 arm64 `macos-latest` 同為 macOS 15 世代，套件面差異最小）。②`inputs` 於 push 事件為空 ⇒ `||` 回落 `macos-latest`（GitHub 運算式語意；push 路徑的 runner 不變）。③待真 CI 驗證（本棒禁止任何 GitHub 寫入，未實跑）：Intel runner 上 smoke 與四分片綠、`setup-python 3.11` 可用、分片紀錄 `platform=darwin` 與彙總鍵一致；首次改道 dispatch 的 run 須由主控觀察並入帳。④預跑分支：新分支 push 的 `paths` 篩選比對基準以 GitHub 行為為準，首次預跑由主控觀察是否觸發預期 workflow。

**收尾閘接線**：`.claude/hooks/**` 屬守衛面，本棒只交 diff（原暫存檔 `oi031_hook.diff`，內容見提交 ed9bf20d；接在 `check_pending_handoff.py` 完成閘：`redaudit.gate_reason(time.time())` 非空即推回），主控親套。

**失效可偵測**：`CI_RED_AUDIT=orphan|unknown`（rc 1／3）；`MERGE_VERDICT=… legs=ci_preflight ci_preflight=<state> ci_preflight_reason=`；痕跡 `ci_reroute_dispatch`／`ci_flaky`；`CI_HEAL_VERDICT … reroute= flaky=`；普查 `cloud-capacity=`。快取超過 60 分 ⇒ 閘門不信（不會以舊資料擋或放）。

**修復不留後遺症三問**：換機／換人——判準全在 repo；`backoff` 有主依賴本機痕跡，換機首輪判無主（寧可多叫）；改道與偶發以 GitHub 事實判（人手重跑也算）。文件一致——PRD v2.1.47、R-4.5.14-23～27、§16.6 列、TCS §9.11、cases.json（diff 交主控）同批。之後再看——改道與預跑的首次真 CI 行為列為待驗（上段③④），承接 OI-20261218-001／OI-20261218-005。

驗收座標：`docs/03_testing/contracts/TCS-Autopilot-20261125.md` §9.11（REQ-AP-CI-23～27、AC-CI-23a～27a、E2E-CI-23～26）。

### 21.15 紅燈守護上雲（只增不改；2026-12-22；REQ-AP-CI-29～32；承 §21.14 ⑭）

**WHY**：macos-compat-ci run 50850853254（`schedule`，98510d3a）因沒有 arm64 runner 被取消，紅 21 小時才被發現。⑭ 的載具是「已有 OIR CI 項的驅動器」，排程型 run 沒有推送、沒有 CI 項、沒有視窗 ⇒ 零處置。主防線改放 GitHub 上，不以「本機開著／有視窗／有 CI 項」為條件。

**判準（住處）**

- 載具 `.github/workflows/ci-red-guard.yml`（事件驅動、排程備援；REQ-AP-CI-34～39 改寫本列）：`workflow_run`（main，**含成功**，只擋 `skipped` 與 fork）＋每小時 `schedule`（備援）＋`workflow_dispatch`；`guard` job 單一 concurrency 組；權限 `contents: read`／`actions: write`／`issues: write`／`checks: read`。`ci_wait --cloud-guard`（`ciwait/cloudguard.py`）。
- **成功事件**：修復轉綠即時收尾。觸發是成功且沒有開著的 Issue、沒有未證明修復的紅、沒有重跑在途 ⇒ 快速結束（只留偶發登記）。三條件缺一不可：GitHub 併發組只留一個 pending，後到的成功事件會取消等待中的失敗事件那一趟（docs.github.com control-workflow-concurrency），只看「有沒有 Issue」會把那支紅丟掉。
- **自己接續**：有重跑在途或退避等待時，守護寫 `next_wait_sec`／`relay_hop` 到 `GITHUB_OUTPUT`，第二個 job `relay`（獨立併發組 `ci-red-guard-relay`、`cancel-in-progress: true`）睡到點後以 `GITHUB_TOKEN` 做 `workflow_dispatch` 自派（`workflow_dispatch`／`repository_dispatch` 不受 GITHUB_TOKEN 遞迴限制：docs.github.com/en/actions/concepts/security/github_token）。下一次＝退避到點／在途回看／紅滿 2 小時三者最早者。有界：單段 `RELAY_MIN_SEC`～`RELAY_MAX_SEC`（10～120 分）、鏈長 `RELAY_MAX_HOPS`、紅齡滿 24 小時（`backoff.HORIZON_HOURS`）即不再接續。
- **2 小時必有 Issue**：任何未證明修復的紅滿 `OVERDUE_HOURS`＝2（自 run 建立起）一律建／留 Issue，不論有無 owner；重跑在途者（前一 attempt 非全綠）同樣列入。建立、重開或新增無主紅時 assign `github.repository_owner`（失敗只警示）。
- **手動 dispatch 不冒充改道**：只有 job `labels` 含改道標籤（讀不到或尚無 job 時保守視為改道）的 `workflow_dispatch` run 才算已改道。
- 狀態只從 GitHub 事實推導（`ciwait/facts.py`）：attempt 數＝重跑次數、前一 attempt 非容量紅＝一次性重跑已用、`workflow_dispatch` run＝該 SHA 已改道；翻成 `RerunLedger` 列，重跑／退避／改道判準仍是 `heal.apply`，負責狀態仍是 `redaudit.audit`。本機 heal 與稽核併用同一批事實（本機已記的 (run, attempt) 不重計）。
- 雲端限制：每趟每 workflow 至多重跑一支，該 workflow 有 6 小時內進行中 run 時不重跑（`cancel-in-progress` 會互相取消）。重跑被拒本趟換下一支；只有真的發出或退避等待中的紅算「處理中」，已有綠證據者不重跑。外部服務紅（`classify.is_external`）走退避表。
- 追蹤 Issue 唯一（標籤 `ci-red-guard`＋固定標題）：有無主紅才開／重開；指紋（run、attempt、狀態、類別、失敗測試；不含已紅時數）沒變不寫；清單空、無重跑在途、且內文隱藏標記列過的每支 run 都有綠證據才關（逾窗無證據者標「逾窗未修」保留）；新無主紅另留言一次。重跑轉綠在 Issue 留偶發登記；偶發追因立項需寫 OIR，仍由本機 `--sweep` 做。
- 轉綠判準唯一住處 `ciwait/greenproof.py`（本機與雲端共用；REQ-AP-CI-33）：容量紅認任何事件的後代綠；其餘只認同事件類別（push｜schedule／workflow_dispatch）且紅掉的 job 名在綠 run 內為 success。母體只收 `event∈{push, schedule, workflow_dispatch}`（擋 fork PR；守護自身另收 `workflow_run`、不收 cancelled）。
- 本機：SessionStart 燈號（`ciwait/brief.py`，只在真實 session）讀 `ci_red_audit.json`；過期或缺席起背景 `ci_wait --sweep`（10 分鐘內不重起，輸出 `ci_red_sweep.log`；連續 2 次沒刷成明說原因）。守護停擺只在快取新鮮時報。守護逾 `GUARD_STALE_HOURS`＝6 小時無成功 run ⇒ 燈號與 `--red-audit` 出聲；另看 `--event schedule` 的最後成功，逾 `SCHEDULE_STALE_HOURS`＝24（本 repo 實測排程慣遲 5～7 小時）只提示、不當紅。
- 本機補強：`--sweep` 對無主的 `schedule`／`workflow_dispatch` 真缺陷紅冪等立 OIR work 項（`ciwait/orphanwork.py`，每 workflow 一筆未結）；`autopilot push --no-wait` 仍立 pending CI 項交驅動器。
- 〈理論洞清單〉（P4；只登記、不立修，根 CLAUDE.md〈守衛面准入〉）：Stop 收尾閘在稽核快取逾 `redaudit.GATE_FRESH_MIN`＝60 分時放行、看不到無主紅（QA P2-3）；無暴露證據。再開症狀＝真實 session 收工時有一支無主 main 紅、而收尾閘因快取過期放行。
- 稽核窗（OI-20261218-020③）：`--limit 1000`；撈滿再按紅結論逐類補撈（`heal.fetch_window_runs`）。

**失效模式**：守護 rc 3（讀不到 run／Issue、寫 Issue 失敗、例外）＝該 workflow 紅，下一趟成功即被後代綠取代；GitHub 停用排程或 workflow 被拒收 ⇒ 由本機 6 小時新鮮度出聲；本機與雲端都沒有時（無人開窗且守護停擺）沒有第三道。非頂端的舊紅不改道。

**驗收座標**：TCS §9.12；`tools/tests/test_ciwait_cloudguard.py`；RV-AP-CI27～29。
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

**B. 30 天真紅（`gh run list --status failure` main；`cdg_red_jobs.txt`／`cdg_fail_<sha>.json`）**：43 筆紅 run／17 個 SHA；`ciwait_red_census --since-days 30` 另印 `red_runs=25 red_shas=10 uncovered=8`（保存期與 `--max-classify` 截斷，見 §21.11 E-12）。逐 job 歸類（第 22.2 節）。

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
- 模式沿用 §21.6 `observe → gate`；升級判準不變，量測改吃 M-PD1／M-PD2。

**D-4 AgentConsole backend。** 30 天兩筆真紅（45193226601、42820053546）＝有暴露證據，必須有執行者或明列原因。`ct:agentconsole_backend`：`gradle:jdk21` 系映像、掛宿主 docker socket 讓 Testcontainers 可用，只在 `AgentConsole/backend/**` 觸發時跑。SD 若實測不可行（Docker Desktop socket 權限／牆鐘 > 15 分），改 `none:no_local_toolchain` 並在 SD 報告附實測輸出——這是唯一允許 SD 改執行者種類的格，WHY＝可行性只有實跑能答。

**D-5 乾淨環境差 (d)：先證後修。** SD 第一步以兩種姿態在本機重現 22.2 (d) 的 6 筆失敗測試：① `childenv` 嚴格白名單＋暫時 `USERPROFILE`／`HOME`、無 `~/.autosdd`、PATH 去掉 `claude`；② `AUTOSDD_TEST_SHARD=i/N` 依 CI 片數逐片跑（分片後測試間相依）。重現成立的姿態才落為 merge 全套的固定姿態（①→擴 `childenv`；②→merge 全套改分片順序跑、或該測試修相依），並登記缺陷；兩者都不重現者入 22.2〈理論洞〉，附輸出。**不准**未證先加姿態（三問：會不會在另一台機器回來＝未證的修法必然會）。

**D-6 macOS 誠實劃界。** 本機無 mac 主機可自動驅動（launchd／BSD 差異不可容器化）；`macos-compat-ci` 各 job 在 `EXECUTORS` 為 `pp:*`（可跨平台部分）＋`none:macos_host_absent`，`UNCOVERED` 每次出聲；兜底＝§21 閉環。再開條件＝出現可遠端驅動的 mac 主機。

**D-7 雙向一致鎖（機械物）。** `tools/tests/test_autopilot_cimap.py`：①每個 push 觸發、非 COE 的 job ∈ `EXECUTORS`（新 job 沒登記即紅）；②`EXECUTORS` 的每個鍵存在於 workflow（job 改名即紅）；③`none:*` 必帶封閉集原因與再開症狀；④pre-push 非註解行不得再出現 leg 用的手寫路徑 `case`（除前綴下限四條，逐字白名單）；⑤以凍結夾具（ba95b9fb 推送範圍的檔案清單、cf5f4e93、dd9f8c54）重放 `select`，斷言分別含 `pp:sdd_gate`、`ct:engine_bridge`、`pp:shellcheck`——三者皆為本節暴露證據的反事實。

### 22.4 失效模式與「失效可偵測」

| 失效 | 偵測物 |
|---|---|
| 新 workflow／job 沒登記執行者 | D-7 ①紅 |
| `cimap` 解析失敗 | `LEGS_VERDICT=error` ⇒ pre-push fail-safe 全跑並出聲 |
| 容器腿缺映像／docker 缺席 | 自動建置；失敗 ⇒ `uncovered=` 非零、`merge_uncovered` 痕跡 |
| 本機宣稱覆蓋、CI 仍紅 | 普查 M-PD1（本機已跑同一執行者卻 CI 紅）——指向 (c)／(d) 類 |
| 本機未覆蓋而 CI 紅 | 普查 M-PD2；>0 且同一單位連續 2 次 ⇒ 該 `none:*` 須重審（`no_evidence` 失效） |

### 22.5 模組落點（依 SSOT §2；不新增模組列）

| 內容 | 落點 | 備註 |
|---|---|---|
| `cimap.py`（解析、表、選擇） | `tools/lib/autopilot/` | §3 autopilot 列補檔名；LOC 超 tier 時拆 `cimap_table.py` |
| 容器腿一般化 | `tools/lib/autopilot/linuxleg.py`（擴）＋`ctlegs.py`（新，若 linuxleg 逼近上限） | Dockerfile 仍住 `tools/act/` |
| `legs` 子指令 | `tools/autopilot.py`（薄殼一行分派） | — |
| pre-push 接線 | `tools/git-hooks/pre-push` | 非守衛面 |
| 鎖 | 新 `tools/tests/test_autopilot_cimap.py` | 新測試檔走重釘儀式（CLOSE） |
| 普查 M-PD1／M-PD2 | `tools/lib/ciwait/census.py`（擴） | 探針不變 |
| 夾具 | `tools/tests/fixtures/cimap/`（三組推送範圍檔案清單，凍結、標來源 SHA） | — |

### 22.6 修復不留後遺症三問

1. 另一台機器會不會回來？——判準讀 repo 內 workflow 檔與 repo 內表，不讀機器狀態；容器映像以 Dockerfile 雜湊命名、缺席自動建置。mac 主機缺席是明列劃界，每次出聲。
2. 有沒有文件／座標不一致？——PRD v2.1.41 列、R-4.5.14-9～13、§16.6 列、TCS §10、SSOT autopilot 列、`test_root_infra_parity` 對 pre-push 字面登記、compat-ci `paths`（新檔 `cimap.py` 須進 windows／macos-compat-ci 與 root-infra 對應 paths）同一 commit 收齊。
3. 有沒有「之後再看」？——(d) 與 backend 的可行性是**先證後修**的明確分支，兩條出路都有交卷標準；理論洞四條各附再開症狀。
