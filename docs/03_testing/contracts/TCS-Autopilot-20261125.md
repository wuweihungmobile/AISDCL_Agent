# TCS-Autopilot-20261125：自動駕駛開發——單一額度判決、換帳號作廢、合入推送管線、詢問類別閘（需求＋驗收合一）

> 上游：PRD `docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md` 修訂表 v2.1.28、v2.1.29（勘誤）與 v2.1.29（續）、§4.1.5 R-4.1.5-1、§4.1.6、§4.1.7、§4.5.12、§15.5 紅線 14、§16.6 2026-11-25 兩列；設計 `docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md` v1.3（下稱 QVD）、`docs/02_architecture/Autopilot_Pipeline_Design.md` v1.3（下稱 APD）、`docs/04_planning/ADR/ADR-XPLAT-018-autopilot-merge-carrier.md`（下稱 ADR-018）；SelfImproving_PRD AC-SI-30-1／NFR-SI-07-5／FC-l 與 SelfImproving_Ledger_DB_PRD AC-LD-12-3 的 2026-11-25 註記。
> **狀態（2026-11-25，SD-3 v1.3）**：規格階段，實作未開始。所有 AT／MU／E2E 狀態欄＝「待實作」；未跑不得寫成已驗。v1.0 → v1.1 依 QA-S 審查修訂（§6）；v1.1 → v1.2 依 QA 複審修訂（§7）；v1.2 → v1.3 依 QA 第三輪修訂（§8）。
> 測試座標約定：`QV`＝`tools/tests/test_sessionctl_qv.py`（新）、`MG`＝`tools/tests/test_autopilot_merge.py`（新）、`PS`＝`tools/tests/test_autopilot_push.py`（新）、`HK`＝`tools/tests/test_sessionctl_hooks.py`（既有，增量）、`OW`＝`tools/tests/test_sessionctl_oldwin.py`（既有，增量）、`CW`＝`tools/tests/test_ci_wait.py`（既有，增量）、`CR`＝`tools/tests/test_check_defect_log_crossref.py`（既有，增量）、`PH`＝`tools/tests/test_check_pending_handoff.py`（既有，增量）、`CP`＝`tools/tests/test_claim_provenance_r86.py`（既有，增量）、`SI`＝`tools/tests/test_selfimproving_schedule_patrol.py`（既有，改斷言＋增量；實作棒以 `git grep -ln "quota_check\|quota_verdict" tools/tests` 現查其他受影響 SI 測試檔）、`KW`＝`tools/tests/test_sessionctl_keepwarm*.py`（既有，實作棒現查檔名）。單元測試一律注入 `now`、路徑圍籬到 tmp、不讀真 `~/.claude`、不起真排程、不打真端點；禁用 skip。
> **E2E 定義**（掌舵者 2026-11-18：「請將所有功能都寫好完整的E To E測試案例,不要遺漏任何一個!」）：真行程、真排程、真 `claude -p` 子行程、真 git、真逐字稿重放（sid `406454ea-91fc-4481-9c11-b28ed7d9e95f`）或真讀數錄製重放才算；單元測試不算。執行＝`python tools/realverify.py run --family <家族>`，結果入帳 `docs/06_quality/RealVerify_Result_Ledger.md`；未入帳＝未結。
> **E2E 載具（v1.1 指名；F-14）**：
> - **載具 H（真 hook 二進位＋合成／錄製 payload）**：realverify 既有「工具副本沙盒」（`tools/lib/realverify/cases/sessionctl_park.py` 等：被測碼逐位元組複製到沙盒、hook 經 `_hook_launcher` 真跑），以 stdin 餵 hook payload；**不經 `claude -p`**。
> - **載具 E（端點替身）**：既有 `tools/lib/realverify/cases/prd_px_lib.py` 的 T5 替身（本機 TLS CONNECT 代理＋自簽 CA＋沙盒 HOME 假 token）。**只注入被測 CLI／hook 子行程的環境**，回應以錄製的 payload 與兩個帳號標頭（取自真實 `quota_burn.jsonl` 的 `34cd3507237f`／`eaf5241f6fe2` 樣本）組成。不用於 `claude -p`：usage 端點與 messages API 同 host，CONNECT 層分不開，替身會攔下 claude 自己的流量，且假 token 讓 claude 無法認證。
> - **載具 C（真 `claude -p`）**：真憑證、`--model haiku`，只用於必須由 harness 本身產生行為的列（WT-01 隔離起點、G1-03／G1-04 的 `CLAUDECODE` 注入、ASK-01 模型真呼叫）；不掛端點替身；額度讀數只走 `AUTOSDD_QUOTA_CACHE_DIR` 指到的錄製快取，且快取年齡在 TTL 內（不觸發補量）。
> - **時間**：不新增 `now` 注入縫（QuotaWall 設計慣例：不開測試用環境變數；守衛面准入）。改用**時間平移重放**：錄製夾具的 `measured_at`／`resets_at` 依真牆鐘平移（例：reset＝真 now＋14 分），真 CLI 於真時刻執行；需要跨過有效期者以 `sessionctl runlong`／`waitfor` 真等。
> - 不可達者：每列「不可達部分與備援」欄寫明。

## 0. 模組落點表（照 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2）

| 元件 | 路徑 | §2 格 |
|---|---|---|
| 判決純函式、判決行、計費姿態推導 | 新扁平 `tools/lib/quota_ruling.py` | 函式庫：單檔共用工具（只 import `quota_policy`；QVD §8） |
| 取數、`quota` 動詞實作、`--pace` 區塊 | 新 `tools/lib/sessionctl/ruling_io.py` | 函式庫（既有 sessionctl 套件） |
| 換帳號 | 新 `tools/lib/sessionctl/acctswitch.py` | 同上 |
| 派工閘管線抽出 | 既有 `tools/lib/quota_gate.py` 新函式 `dispatch_decision()` | 存量 hub |
| 詢問類別閘 | 新 `tools/lib/sessionctl/askgate.py`；接線 `.claude/hooks/sessionctl_guard.py`、`.claude/settings.json` | 既有套件＋守衛面 |
| 合入／推送 | 新套件 `tools/lib/autopilot/`（`merge`、`carrier`、`pushgate`、`ledgersplit`、`locks`、`outcome`）；入口 `tools/autopilot.py` | 函式庫（新套件）＋指令入口 |
| 治理閘逃生口述詞 | 新扁平 `tools/lib/human_escape.py` | 函式庫：單檔共用工具 |
| 痕跡圍籬 | 新扁平 `tools/lib/suite_fence.py`；`min_tests_margin.py` 承接自 runner 抽出的兩函式 | 函式庫：單檔共用工具 |
| LOC 抽出 | 新扁平 `tools/lib/model_window_table.py`；`quota_halt_marker.py` 承接 halt 判讀 | 函式庫（扁平共用） |
| 既有改動 | `ledger_closing_guards.py`、`tools/git-hooks/pre-push`、`ciwait/core.py`、`oldwin.py`、`oldwin_sched.py`、`check_pending_handoff.py`、`check_claim_provenance.py`、`context_budget_guard.py`、`run_root_unittests.py`、`session_resume_planner.py`、`quota_*`、`session_brief.py`、`relay_machine.py`、sessionctl watch／park／parkearly／parkprobe／qw／kw／switchfacts／switchplan／controlfacts／handoff_build／converge 族、`sessionctl/statuscmd.py`（v1.3，R-03：`Quota:` 診斷行改印判決欄）、`wastecensus/sections_ctl.py`（L184、L321 重放隨新簽名改；v1.3，R-04）、`selfimproving/{sched,patrol,fourq,writeverbs,evspec}.py`；`quota_env_layers.py`、`AutoClaude/autoclaude/utils/config.py`、`tools/git-hooks/post-merge`（`.env` 路徑覆寫的讀者、拒寫者（`--fix`）與體檢者（post-merge）；v1.3，R-02） | 既有家 |
| 測試 | 新三檔（QV、MG、PS）＋既有檔增量 | 測試 |
| 真機 E2E 家族 | `tools/lib/realverify/cases/quotaverdict.py`、`tools/lib/realverify/cases/autopilot.py`（新家族檔） | realverify |

## 1. 需求（REQ）

| REQ | 需求 | PRD／設計 | 狀態 |
|---|---|---|---|
| REQ-AP-QV-01 | 單一判決函式：同一份輸入只產一個 ACTION；原始讀數帶、模型分軌週軸、spend 軸、QW stage 在函式內合成（QVD §3.2 決策表七列）；`cap` 唯一來源＝派工閘管線 `dispatch_decision()`；配速床／趕工戳記只影響 cap、不影響動作；換手計畫（`switchplan._wall`）與 park 提前恢復（`parkearly.tick`）只依判決 ACTION、不自比門檻（v1.2，QVD §3.5 C13、C21） | R-4.1.6-1、R-4.1.6-2、R-4.1.6-4、R-4.1.6-5【v2.1.29 勘誤】 | 待實作 |
| REQ-AP-QV-02 | 判決行格式（含附加欄 `mdl=`、`deg=`）與有效期；過期必重算；讀數不可用時 `expires_at＝now＋max(TTL, retry_after)` | R-4.1.6-2、R-4.1.6-3【v2.1.29 勘誤】；QVD §3.3、§4 | 待實作 |
| REQ-AP-QV-03 | halt 標記不壓補量；補量受紅線 1 四條件 | R-4.1.6-6；QVD §3.4 | 待實作 |
| REQ-AP-QV-04 | park 只在判決 `PARK｜HALT_WEEKLY` 時登記；`--why` 退役、`--next-est` 取代（缺省值由程式推導、只能往上調）；量不到 reset 不判 PARK；park 的所有訊息與判決動作一致 | R-4.1.6-5；QVD §3.2 第 3 列、§5 | 待實作 |
| REQ-AP-QV-05 | watch 額度事件只由判決觸發、單一序列閂鎖 `(acct, ACTION, win)`；`WAIT_RESET` 處置不含 park | R-4.1.6-2／4；QVD §3.5 C4／C5 | 待實作 |
| REQ-AP-QV-06 | 主控與子代理的額度宣稱須有本回合未過期判決行（Stop 只出聲）；提問期間到達的事件回覆後以有效期重算 | R-4.1.6-7、R-4.5.12-4 | 待實作 |
| REQ-AP-QV-07 | 量不到讀數 ⇒ `CONTINUE`＋`deg=unmeasured`＋`1 ≤ cap ≤ cap_prepare` 並出聲（不是 cap 0）；`--json` 帶 `billing`（與 `posture_line` 同一推導函式）與 `band` | R-4.1.5-1、R-4.1.6-8【v2.1.29 勘誤】；QVD §3.2 第 6 列、§3.3 | 待實作 |
| REQ-AP-QV-08 | LOC 抽出為純搬移：搬移 commit 全套綠、行為零差異；抽出後各檔在分級內、`SPECIAL_FILES` 門檻下修 | QVD §9 | 待實作 |
| REQ-AP-QV-09 | SelfImproving 巡邏、研究免掃、四問降載改讀判決（經 CLI `--json`，不 import sessionctl）：跳過＝`ACTION ≠ CONTINUE` 或 `deg=unmeasured`；降載＝`band ∈ {notice, converge}`；子行程失敗＝跳過 | 主控代決 ①；SelfImproving_PRD AC-SI-30-1、NFR-SI-07-5、FC-l 註記；QVD §3.5 C18 | 待實作 |
| REQ-AP-QV-10 | 單一判讀家機械鎖：判決輸入原語的呼叫站點與白名單相等；扁平檔不得 import `lib.sessionctl` | R-4.1.6-8；QVD §3.5.3 | 待實作 |
| REQ-AP-QV-11 | `WAIT_RESET` 叫醒載具：互動窗口由 keepwarm 以 `ruling_wait_reset` 來源單跳到 `win＋skew`（不受 `small_ctx`／`no_usage`／n* 限制）；無人窗口交哨兵；模式非 auto／保溫關閉時理由句明寫無載具 ；Stop 時判決為 `WAIT_RESET` 且無 running keepwarm ⇒ 保溫閘推回一次要求掛載，`small_ctx`／`no_usage`／n* 不豁免（v1.2） | R-4.1.6-4【v2.1.29 勘誤】【v2.1.29 勘誤（續）】；QVD §3.6 | 待實作 |
| REQ-AP-AC-01 | halt 標記、rush 戳記、閂鎖、保溫帳新寫入帶 `account`；量不到寫 `null` 並出聲 | R-4.1.7-1 | 待實作 |
| REQ-AP-AC-02 | 帳號不符 ⇒ 標記改名 `.void-<ts>` 作廢、落 `account_switch`、出聲一次；舊格式標記依同軸讀數判 | R-4.1.7-3～5 | 待實作 |
| REQ-AP-AC-03 | 三個零 API 觸發器（憑證檔 mtime／size、逐字稿 `/login`、指紋變化）皆觸發補量；觸發器本身不作廢任何標記 | R-4.1.7-2、R-4.1.7-3 | 待實作 |
| REQ-AP-AC-04 | 被動觀測：真實 `/login` 後一個 TTL 內必有 `account_switch`；判決行與 `sessionctl status` 顯示帳號指紋；判決行附「已作廢 n 個」 | R-4.1.7-6 | 待實作 |
| REQ-AP-MG-01 | `autopilot merge`：repo 外獨立 clone rebase、略過已吸收、帳本尾端提交、補連動鎖、全套、綠才 ff、清理；冪等、不留半套 | APD §3.2 | 待實作 |
| REQ-AP-MG-02 | 合入期全套＝pre-push 同款（合成 stdin 呼叫，leg 集合相同） | APD §3.3 | 待實作 |
| REQ-AP-MG-03 | 驗證載具測的是合入樹：`.venv` 連結＋`PYTHONPATH`＋每次執行期自證（`carrier_leak`）＋三子樹紅綠自證；連結清理只刪連結；空間不足 `no_space`；機器本地狀態白名單帶入並逐筆驗雜湊、合入前快檢，紅才在主樹 HEAD 只重跑紅的模組判歸屬（本來就紅 ⇒ `carrier_divergence`，不算代理的紅；OI-20261209-006）；`.env` 不進 clone、以路徑覆寫唯讀讀主樹那一份，clone 不帶 `--local`、跨卷時空間檢查加計物件庫（v1.3，R-02） | APD §3.2 步 0／1／4.5／4.7／5／6；ADR-018 D1～D3、D5 | 待實作 |
| REQ-AP-WT-01 | 代理 worktree 起點＝本地 HEAD（`worktree.baseRef: "head"`）；merge 記錄 `base_drift`；合入後殘留代理分支／worktree 普查 | APD §3.1；ADR-018 D4 | 待實作 |
| REQ-AP-G1-01 | 帳本淨額棘輪：推送期逐 ref 比 pre-push stdin 的 `<local_sha>` 對 `<remote_sha>`（不讀工作樹）並阻斷；提交期只出聲 | APD §4.1 | 待實作 |
| REQ-AP-G1-02 | 推送閘：淨額 > 0 ⇒ 產同輪修復任務書、前綴推送可達；判決 `PARK`／`HALT_WEEKLY`／判不出不推，其餘照推（2026-12-30 修訂，OI-20261230-003） | APD §4.2、§4.3 | 待實作 |
| REQ-AP-G1-03 | `AUTOSDD_NET_RATCHET_OFF` 在 `CLAUDECODE` 或 `AUTOSDD_UNATTENDED` 下無效並出聲 | APD §5 | 待實作 |
| REQ-AP-G1-04 | 提交／推送期治理閘逃生口族（`AUTOSDD_NET_RATCHET_OFF`、`AUTOSDD_SNAPSHOT_GATE_OFF`）一律經單一述詞 `human_escape.honored()`；族名直接環境讀取只准出現在該檔；族常數只增不減 | 主控代決 ②；APD §5；SelfImproving_Ledger_DB_PRD AC-LD-12-3 註記 | 待實作（快照閘本身未實作，見 §5 OI 需求） |
| REQ-AP-ASK-01 | AskUserQuestion 類別閘：只放行 `[IRREVERSIBLE]`（必填系統與原因）、`[COST]`（必填服務與預估 > 50 美元；服務為 Claude／Anthropic 且 `billing=subscription_only` 擋）、`[K1]`（須寫「須掌舵者親打」、選項不含「核准」）；「要不要＋可代決動作」句型阻斷（不論標籤；v1.2：動作詞須為被問的對象＝疑問詞之後 12 字元內的複合動作詞，單詞「繼續」不收；阻斷訊息不得把不可復原或花錢的動作交給模型決定）；名詞不阻斷；無人窗口全擋；放行落 `ask_allowed` | R-4.5.12-3～5【v2.1.29 勘誤】；APD §7 | 待實作 |
| REQ-AP-ASK-02 | `check_pending_handoff` 推回文案改「先代決、三類才問」；描述分類規則／複述掌舵者定義的句子不判交棒；`check_claim_provenance` 不把敘述過去事件的「被擋／擋下」當本場宣稱 | R-4.5.12-1；APD §7、§13 | 待實作 |
| REQ-AP-CI-01 | `ci_wait` 認得排隊逾時（`queue_timeout`）並自動重跑（同 sha ≤ 2 次） | APD §6 | 待實作 |
| REQ-AP-OW-01 | 舊視窗關閉事件驅動＋指數退避（上限 12 小時）；本 PRD 機制全部訊息家不含「請手動」「請您」「手動跑」「請人」（例外逐筆列名） | R-4.5.12-1／2；APD §8 | 待實作 |
| REQ-AP-FN-01 | 全套期間痕跡圍籬：真痕跡目錄出現夾具形新列 ⇒ 全套 rc≠0；runner 先抽出再加（SPECIAL 不破） | APD §9、§11 | 待實作 |

## 2. 驗收（AC → AT）

### 2.1 QV（`QV::VerdictTest` 等；純函式，注入 state／decision／markers／plan／model／now）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-QV-01a | 短窗 87%、D=14、`stage=free`、`QV_WAIT_RESET_MIN=45` ⇒ `WAIT_RESET`；輸出不含 `PARK` | `QV::VerdictTest::test_87pct_14min_waits_reset_not_park` |
| AC-QV-01b | 決策表七列逐列正反例：第 1 列 spend 撞限 ⇒ `HALT_WEEKLY wk=none`；第 2 列週軸 ⇒ `HALT_WEEKLY` 且**優先於**同時成立的短窗第 3 列；第 3 列 D>45 ⇒ `PARK`、短窗 reset 量不到 ⇒ `NODISPATCH`；第 4 列 `stage=nodispatch` ⇒ `NODISPATCH`；第 5 列 `next_est ≥ R−V` 的三分支、`next_est < R−V` ⇒ 不命中；第 6 列見 AC-QV-07a；第 7 列 | `QV::VerdictTest::test_table_rows_*`（每列一方法，正反例各一） |
| AC-QV-01c | 性質：對笛卡兒積（band × stage × D（含量不到）× next_est × 標記 × 模型 × 讀數可用與否）輸出恰一個 ACTION、`cap>0` 僅在 `CONTINUE` | `QV::VerdictTest::test_exactly_one_action_property` |
| AC-QV-01d | 具名時刻斷言（F-17；取自真實 `quota_burn.jsonl` 2026-11-24～25 的固定夾具，測試時複製到 tmp）：2026-11-25 03:46:19 列（five_hour 87%、reset 04:00、`stage=free`）⇒ `WAIT_RESET win=…04:00`；04:00:32 列（0%）⇒ `CONTINUE`；2026-11-24 20:50 列（`account=34cd3507237f`）與 03:43 列（`account=eaf5241f6fe2`）的 `acct` 欄各自等於該列帳號 | `QV::VerdictTest::test_named_moments_from_burn_ledger` |
| AC-QV-01e | 模型分軌（F-06）：Fable 專屬週軸 100%、全模型週軸 60% ⇒ `model=sonnet` 判 `CONTINUE`、`model=fable` 判 `HALT_WEEKLY` | `QV::VerdictTest::test_model_scoped_weekly_axis` |
| AC-QV-01f | 配速床與趕工戳記只改 cap（F-08）：同一份原始讀數，`decision` 分別以有／無配速床、有／無 rush 產生 ⇒ 四種組合的 ACTION 相同、cap 可不同 | `QV::VerdictTest::test_pace_floor_and_rush_affect_cap_only` |
| AC-QV-01g | cap 來源（F-01 ②；v1.2 依 QA 複審 N-06 改寫）：`CONTINUE` 時 `cap == dispatch_decision(...).cap`（`None` ⇒ `== policy.max_fanout`）；注入一個 `stage=free` 但其他欄位任意的 `plan` 替身（含帶多餘 `cap` 屬性的替身）⇒ 判決 cap 不變；`quota_gate()` PreToolUse 記 fanout 帳所用的 cap 與同一時刻判決行 `cap=` 相等 | `QV::VerdictTest::test_cap_is_dispatch_pipeline`、`QV::ConsumerTest::test_gate_and_line_share_cap` |
| AC-QV-02a | 判決行欄位齊全、`expires_at＝min(measured_at+180s, 短窗 reset)`、時刻帶 offset、`vid` 對同輸入穩定、附加欄只在尾端 | `QV::RenderTest::test_line_fields_and_expiry` |
| AC-QV-02b | `--pace`、watch、park、SessionStart 簡報、`qw_cli`、交接包六處第一個額度行皆為 `QUOTA_VERDICT=` | `QV::ConsumerTest::test_consumers_print_verdict_first` |
| AC-QV-02c | 消費端拿到過期判決 ⇒ 重算並落 `stale_verdict_recomputed`；不以舊 vid 行動（例：watch 輸出檔的舊 vid 為 `PARK`、重算為 `CONTINUE` ⇒ 不 park） | `QV::ConsumerTest::test_stale_verdict_recomputed` |
| AC-QV-02d | 讀數不可用時 `expires_at＝now＋max(180, retry_after)`，且 `> now`（F-19） | `QV::RenderTest::test_unusable_state_expiry_in_future` |
| AC-QV-03a | halt 標記有效＋快取超過 TTL ⇒ 補量恰一次（同 TTL 內第二次不補） | `QV::GatherTest::test_halt_does_not_suppress_refresh` |
| AC-QV-03b | 429（帶 retry-after）⇒ 降級出聲、判決 `CONTINUE deg=unmeasured`、`1 ≤ cap ≤ cap_prepare`、不重試 | `QV::GatherTest::test_429_degrades_to_capped_continue` |
| AC-QV-04a | 判決 `CONTINUE` ⇒ `park` rc 4 並印判決行；傳 `--why` ⇒ argparse 錯誤並指路 `--next-est` | `QV::ParkTest::test_continue_refuses_and_why_retired` |
| AC-QV-04b | `--next-est` ≥ R−V 且 D>45 ⇒ `PARK` ⇒ 登記（縫 `ARM`）並印排程憑證；D≤45 ⇒ `WAIT_RESET`、不登記 | `QV::ParkTest::test_next_est_drives_park_or_wait` |
| AC-QV-04c | park 的任何輸出（拒絕、登記、狀態）所印動作與當下判決 ACTION 一致；拒絕文案不含 `--why`（`--done --why` 除外）；短窗 reset 量不到時判決為 `NODISPATCH` 而非 `PARK`，park 拒絕訊息與 Stop 推回不互相指向（F-07） | `QV::ParkTest::test_park_messages_match_verdict` |
| AC-QV-04d | `--next-est` 缺省＝`cal_agent × max(1, n_plan)`；給的值低於缺省 ⇒ 取缺省（F-25） | `QV::ParkTest::test_next_est_default_and_floor` |
| AC-QV-05a | watch 單一序列：`WATCH_VERDICT=quota action=<A> vid=<v> expires_at=<t>`；同 `(acct,ACTION,win)` 只觸發一次 | `QV::WatchTest::test_single_series_latch` |
| AC-QV-05b | `WAIT_RESET` 處置列不含「park」；`keepwarm.SERIES` 不存在 | `QV::WatchTest::test_wait_reset_disposition_has_no_park` |
| AC-QV-06a | Stop 宣稱守衛：重放 L2564 回合（夾具化逐字稿片段）⇒ 出聲一次 | `CP::QuotaVerdictClaimTest::test_l2564_claim_without_verdict_voices` |
| AC-QV-06b | 同回合有未過期 `QUOTA_VERDICT=` ⇒ 靜默；只有過期者 ⇒ 出聲 | `CP::QuotaVerdictClaimTest::test_fresh_verdict_silences` |
| AC-QV-06c | 子代理陳述（F-18）：判準函式吃子代理逐字稿片段（含額度判斷詞、無判決行）⇒ 回出聲文字；接線面（SubagentStop 未註冊）照實劃界，見 E2E 表 | `CP::QuotaVerdictClaimTest::test_subagent_transcript_judged_same` |
| AC-QV-06d | 提問期間的事件（R-4.5.12-4）：AskUserQuestion tool_result 之前取得的判決行，在其後的額度陳述中視同過期（判準＝判決行時刻早於最近一次 AskUserQuestion 結果）⇒ 出聲 | `CP::QuotaVerdictClaimTest::test_verdict_before_question_is_stale` |
| AC-QV-07a | 讀不到 state（無可用軸）、無標記、無 L3 地板 ⇒ `CONTINUE deg=unmeasured`、`1 ≤ cap ≤ cap_prepare`＋出聲；同時有同帳號 halt 標記 ⇒ 依標記走第 2／3 列 | `QV::VerdictTest::test_unreadable_is_capped_continue` |
| AC-QV-07b | `billing` 四值推導由 `quota_ruling.billing_from_posture()` 產生，`posture_line()` 呼叫同一函式；欄位缺 ⇒ `unknown` | `QV::RenderTest::test_billing_from_posture` |
| AC-QV-08a | 抽出後 `check_loc_budget --json` 無違規；`context_budget_guard.py`、`run_root_unittests.py` 的 `SPECIAL_FILES` 門檻等於新實值 | `tools/tests/test_adr_xplat001_c1c2_lock.py`（既有，CLOSE 重釘後綠） |
| AC-QV-08b | `pace_report` 不再存在於 `quota_gate`（hub 成員只縮不長） | `QV::LocTest::test_pace_report_moved_out_of_hub` |
| AC-QV-09a | SI `quota_check` 以替身 CLI 輸出（`--json`）判定：`CONTINUE` ⇒ 不跳過；`WAIT_RESET`／`PARK`／`NODISPATCH`／`HALT_WEEKLY` ⇒ 跳過 `quota-band`；`CONTINUE deg=unmeasured` ⇒ 跳過；子行程 rc≠0 或 JSON 不可解析 ⇒ 跳過 | `SI::QuotaVerdictConsumptionTest::test_skip_by_action_and_deg` |
| AC-QV-09b | 降載＝`band ∈ {notice, converge}`（`fourq` 用 `fourq_degrade_items_max`）；`research.skip` 的 `band` 附註值＝判決行 | `SI::QuotaVerdictConsumptionTest::test_degrade_and_skip_note` |
| AC-QV-09c | `tools/lib/selfimproving/` 不 import `sessionctl` 也不 import `quota_gate`（AST） | `SI::QuotaVerdictConsumptionTest::test_no_cross_package_import` |
| AC-QV-10a | 單一家鎖：判決輸入原語的呼叫站點集合 == `RULING_INPUT_SITES` | `QV::SingleHouseTest::test_sites_equal_allowlist` |
| AC-QV-10b | 鎖有鑑別力：合成樹多一個私有判讀站點 ⇒ 紅；白名單多一個不存在站點 ⇒ 紅；別名 import 仍可認 | `QV::SingleHouseTest::test_lock_discriminates` |
| AC-QV-10c | 扁平檔（`tools/lib/*.py`）不 import `lib.sessionctl`（AST） | `QV::SingleHouseTest::test_flat_files_do_not_import_sessionctl` |
| AC-QV-10d | 包裝入口可見（N-02）：合成樹新增一個函式，以 `park._pace_state(now)` 取數（不直接呼叫任何原語）⇒ 鎖紅並列出該檔＋函式；以 `quota_gate.pace_state`、`settled_quota`、`qw_wall.default_read` 各取一次同樣紅；**縫形（v1.3，R-01）**：合成樹新增 `(S.get("quota") or park._pace_state)(now)`（`BoolOp` 注入縫）⇒ 紅；新增 `fn = quota_gate.pace_state` 後 `fn(now)`（函式參照賦值）⇒ 紅，且命中站點為賦值所在函式；新增 `def f(read_quota=None): return (read_quota or default_read)(now)`（`default_read` 由 `from … qw_wall import default_read` 綁定）⇒ 紅、命中來自 `default_read`；**反例**：同一函式只把參數 `read_quota` 轉手（`g(read_quota=read_quota)`）而無任何模組層綁定或屬性引用 ⇒ 不計；以 `getattr(quota_gate, "read_quota")` 取得 ⇒ 不計（照實劃界，斷言為「不計」以免日後靜默改義）；**粒度**：白名單已含（`f`, `read_quota`）的函式內新增一處 `quota_policy.decide` 引用 ⇒ 紅（新三元組）；同函式同名稱多一處引用 ⇒ 不新增站點 | `QV::SingleHouseTest::test_wrapper_entry_sites_are_seen`、`QV::SingleHouseTest::test_seam_references_are_seen` |
| AC-QV-10e | 門檻比較可見（N-02）：合成樹新增 `if axis.pct >= policy.prepare_pct:`（取數由參數傳入、無任何呼叫原語）⇒ 鎖紅；同一比較寫在 `quota_policy*.py`／`quota_ruling.py` 內 ⇒ 不計 | `QV::SingleHouseTest::test_threshold_compare_sites_are_seen` |
| AC-QV-10f | 白名單形狀（N-09）：`RULING_INPUT_SITES` 每項帶非空 WHY 與分類（`B1`…`B8`／`ruling`／`diag`）；`diag` 項恰為 QVD §3.5.3 列舉的五處（watch `plan_fn`、`kw_wake`、`watch_wake.WakeCtl.start` 的轉手〔v1.3〕、`switchfacts` 的 `qw_plan.plan`、`qw_cli`）；改接後真樹上鎖綠，且白名單與 QVD §3.5.3〈預期命中站點清單〉「改接後白名單＝是」各列逐一對得上（多、少皆紅） | `QV::SingleHouseTest::test_allowlist_entries_have_category_and_why` |
| AC-QV-11a | 互動 auto：判決 `WAIT_RESET`、`stage=free`、ctx 小於 `AUTOSDD_KEEPWARM_MIN_CTX_TOKENS` ⇒ `wake_target` 回 `(win＋skew, "ruling_wait_reset", …)`，`skip_reason` 不使指令不掛 | `KW::RulingWaitResetTest::test_small_ctx_still_wakes_at_win` |
| AC-QV-11b | 保溫帳 pings 已達 n* ⇒ `ruling_wait_reset` 仍單跳、不付費 ping | `KW::RulingWaitResetTest::test_cap_does_not_block_single_hop` |
| AC-QV-11c | 無人窗口 ⇒ 不掛 keepwarm；哨兵判定（C11）對 `WAIT_RESET` 維持撞線等待並以 `win＋skew` 武裝 | `KW::RulingWaitResetTest::test_unattended_hands_to_sentinel` |
| AC-QV-11d | 模式非 auto 或 `AUTOSDD_KEEPWARM_OFF` ⇒ 判決理由句含「不會在重置後自動叫醒」；`check_pending_handoff` 半路停工判準把該句視為合法換手標記 | `KW::RulingWaitResetTest::test_no_carrier_is_said`、`PH::AutopilotWordingTest::test_no_carrier_sentence_is_legit_stop` |
| AC-QV-11e | 掛載推動者（N-05）：判決 `WAIT_RESET`＋ctx 小於 `AUTOSDD_KEEPWARM_MIN_CTX_TOKENS`＋`background_tasks` 無 running 項 ⇒ `keepwarm.stop_verdict` 回非空推回文字（含 `keepwarm --sid` 與判決行）；同條件改 `no_usage`（ctx 量不到）、或保溫帳 `pings ≥ n*` ⇒ 仍推回；`background_tasks` 只有 running 的 watch（無 keepwarm）⇒ 仍推回；有 running keepwarm ⇒ 不推；`stop_hook_active` ⇒ 不推；`park.stop_verdict` 對同一 payload 回空 | `KW::RulingWaitResetTest::test_stop_pushes_keepwarm_on_wait_reset_despite_small_ctx` |
| AC-QV-11f | 前四項仍豁免：同 AC-QV-11e 條件但 `AUTOSDD_UNATTENDED`／模式非 auto／`AUTOSDD_KEEPWARM_OFF`／已交棒 ⇒ 不推；判決非 `WAIT_RESET` ⇒ 回到原判準（小上下文不推） | `KW::RulingWaitResetTest::test_stop_first_four_still_exempt` |
| AC-QV-12a | 換手計畫不出 PARK（N-01 ②）：E2 讀數（短窗 87%、D=14、`stage=free`）組出的判決 `WAIT_RESET` 餵 `switchplan.decide` ⇒ `action == STAY`、`reason` 含 `wait_reset`、`flags.keepwarm`，且**不是** `PARK_UNTIL`／`PARK_POLL` | `QV::ConsumerTest::test_switchplan_wait_reset_never_parks` |
| AC-QV-12b | 換手計畫依判決對映：`PARK` ⇒ `PARK_UNTIL` 目標＝`win`（D>6 小時 ⇒ `PARK_POLL`）；`HALT_WEEKLY` ⇒ `PARK_POLL` 目標＝`wk`；`HALT_WEEKLY wk=none`（spend）⇒ `STAY spend_limit`；`CONTINUE`／`NODISPATCH` ⇒ 不由額度列命中；週軸 80%（≥ prepare、< halt）而判決 `CONTINUE` ⇒ 不出 PARK（舊判準以 prepare 判週軸）；取數失敗（`action=None`）⇒ 不出 PARK；**`credential=True` 且判決 `PARK`、`stage` 相當於舊判準的 close／wall（例：短窗 92%、D=40 分）⇒ 不出 PARK**（v1.3，R-06：舊 `_short_hit` 在 close／wall 不看 credential 即判 PARK，屬行為變更）；`credential=True` 且判決 `HALT_WEEKLY` ⇒ 同樣不出 PARK；`switchplan.Quota` 無 `short_pct`／`weekly_pct`／`prepare_pct` 欄（結構斷言） | `QV::ConsumerTest::test_switchplan_maps_ruling_actions` |
| AC-QV-13a | park 提前恢復受判決約束（N-01 ①）：park 標記 `parked_pct=92`、當下讀數 80（< prepare、比基準低 12pp）、但 `plan.stage=close` ⇒ 判決 `PARK` ⇒ `parkearly.tick` 不呼叫 `fire_early`（以縫計數 0）、痕跡 `park_early_probe` 帶 `action=PARK` | `QV::ConsumerTest::test_parkearly_respects_park_ruling` |
| AC-QV-13b | 判決 `CONTINUE` 且讀數比基準低 ≥ 5pp ⇒ fire 一次；判決 `CONTINUE` 但只低 3pp ⇒ 不 fire（遲滯閘保留）；判決 `CONTINUE deg=unmeasured` ⇒ 不 fire；`parkprobe.evaluate` 原始碼不再引用 `prepare_pct`（AST） | `QV::ConsumerTest::test_parkearly_fires_only_on_continue_with_drop` |

### 2.2 AC 換帳號（`QV::AcctSwitchTest`）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-AC-01a | 三種持久狀態新寫入 schema 必有 `account`；量不到 ⇒ `null`＋出聲 | `QV::AcctSwitchTest::test_writes_carry_account` |
| AC-AC-02a | 標記 `34cd3507237f`、快取 `eaf5241f6fe2` ⇒ 改名 `.void-<ts>`、`account_switch` 一列、出聲一次、`--pace` 不印 halted | `QV::AcctSwitchTest::test_mismatch_voids_marker` |
| AC-AC-02b | 舊格式標記＋同軸讀數低於門檻 ⇒ 作廢；高於 ⇒ 保留並補寫 `account` | `QV::AcctSwitchTest::test_legacy_marker_by_reading` |
| AC-AC-02c | park 標記不在本流程作廢（走 `parkprobe.account_changed`）；rush 戳記不符即作廢 | `QV::AcctSwitchTest::test_park_delegated_rush_voided` |
| AC-AC-03a | 憑證檔 (mtime,size) 變 ⇒ 觸發；不變 ⇒ 不觸發；macOS（注入平台）⇒ T① 缺席並照實出聲 | `QV::AcctSwitchTest::test_trigger_credentials_file` |
| AC-AC-03b | 逐字稿增量出現 `<command-name>/login</command-name>` ⇒ 觸發；byte offset 前已讀者不重觸發 | `QV::AcctSwitchTest::test_trigger_login_record` |
| AC-AC-03c | 指紋變化 ⇒ 觸發 reconcile | `QV::AcctSwitchTest::test_trigger_fingerprint_change` |
| AC-AC-03d | 觸發器成立但補量失敗（量不到指紋）⇒ 不作廢任何標記（R-4.1.7-3）；補量成功且指紋相同 ⇒ 不作廢 | `QV::AcctSwitchTest::test_trigger_alone_never_voids` |
| AC-AC-04a | 換帳號後第一行判決附「已作廢 n 個舊帳號標記」；同一對 old→new 只出聲一次 | `QV::AcctSwitchTest::test_first_verdict_reports_voided` |
| AC-AC-04b | 任何輸出不含「建議換帳號」類字樣（詞表） | `QV::AcctSwitchTest::test_no_switch_advice_wording` |
| AC-AC-04c | `sessionctl status` 輸出含帳號指紋（12 碼）或 `acct=none`（F-18） | `QV::AcctSwitchTest::test_status_shows_fingerprint` |

### 2.3 合入、推送、棘輪（`MG`／`PS`／`CR`；真 git 於 tmp 拋棄式 repo）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-MG-01a | W11b2 形狀（代理起點落後、main 已含 W6）⇒ rebase 成功；有衝突 ⇒ `conflict`＋衝突包、主樹與 clone 都不留 rebase 狀態 | `MG::MergeTest::test_rebase_or_conflict_bundle` |
| AC-MG-01b | 同指令重跑 ⇒ `MERGE_VERDICT=noop`（patch-id 略過） | `MG::MergeTest::test_idempotent_rerun` |
| AC-MG-01c | 全套紅（縫：假 pre-push 回 1）⇒ `red`、主樹 HEAD 不動 | `MG::MergeTest::test_red_suite_keeps_main` |
| AC-MG-01d | 帳本變更散在三個提交 ⇒ 結果中帳本只出現在尾端單一提交、其餘提交不含帳本檔 | `MG::MergeTest::test_ledger_changes_moved_to_tail` |
| AC-MG-01e | 清理用 `git worktree remove`（不帶 `--force`）與 `git branch -d`；`git worktree list` 與 `git branch --list "worktree-agent-*"` 回到起始集合 | `MG::MergeTest::test_cleanup_no_force` |
| AC-MG-01f | 鎖：第二個 merge 在鎖存在時回 `busy`；主樹髒 ⇒ `dirty` | `MG::MergeTest::test_lock_and_dirty` |
| AC-MG-01i | 勘誤一（DEF-200-671／672／673／674／675，首戰缺陷）：主樹根由 git-common-dir 推（從 linked worktree 執行不得把 worktree 當主線）；SI 例行帳本的 ` M` 列不算髒、其他髒仍 `dirty`；LATEST 樹（表內以變數為鍵）的 skip 棘輪格讀得到、不再恆 `repin_blocked`；push 失敗帶 git／pre-push 輸出尾段；自證探針容納 `lib.quota_policy` 的 bare sibling import | `test_autopilot_merge.py::MainRootAndRoutineLedgerTest`／`RealToolFromWorktreeE2ETest`（真行程從 worktree 執行）、`test_autopilot_repin.py::ApplyTest::test_latest_tree_keyed_by_variable_is_found_and_tightened`＋`RealCloneE2ETest`、`test_autopilot_push.py::PushGateTest::test_push_failed_carries_the_output_tail`／`test_real_git_push_failure_returns_hook_output`、`RealCarrierE2ETest::test_real_merge_ok_and_red`；突變 MU-MD-1～5 還原即紅 |
| AC-MG-01g | 某個測試類別支數變少而該批提交訊息沒有 `移除測試：<理由>`、或收集時有模組載入失敗 ⇒ `repin_blocked`，主樹不動（ADR-XPLAT-019） | `MG::MergeTest::test_repin_blocked`、`test_autopilot_repin.py::TestDeltaBlockTest` |
| AC-MG-01j | 合入工具自動記帳（ADR-XPLAT-019）：加測試 ⇒ 主樹多一筆「合入紀錄」提交、`MIN_TESTS` 與 ONBOARDING §7 等於實收數、主樹乾淨；刪類別沒交代 ⇒ `repin_blocked` 且點名、main 不動；補空提交寫理由 ⇒ 合入且紀錄含類別名與理由 | RealVerify `RV-AP-MG01`（載具 `autopilot_merge.py`；替身只有全套與非綠守衛）、`test_autopilot_repin.py::TestDeltaPassTest` |
| AC-MG-01h | 驗證載具是獨立 clone：clone 的 `git rev-parse --git-common-dir` 指向 clone 自己（不是主樹 `.git`） | `MG::CarrierTest::test_clone_has_own_git_dir` |
| AC-MG-02a | 合成 stdin 呼叫的 pre-push 與真 `git push` 觸發的 pre-push 收到相同四欄、跑相同 leg 集合（以 leg 名稱集合比對） | `MG::PrePushParityTest::test_synthetic_stdin_same_legs` |
| AC-MG-03a | 執行期自證：以注入縫讓 `import autoclaude` 解析到 clone 外 ⇒ `MERGE_VERDICT=carrier_leak`、不跑全套、印兩個實際路徑 | `MG::CarrierTest::test_leak_is_fail_closed` |
| AC-MG-03b | 紅綠自證：只在 clone 的 `tools/`、`AutoClaude/`、`AISDLC_SDD/<LATEST>/` 各植一個讓對應 leg 轉紅的突變（主樹不植）⇒ 全套紅且三條 leg 各自紅；不植 ⇒ 綠 | `MG::CarrierTest::test_clone_only_mutations_turn_suite_red`（真全套，`runlong`／`waitfor`；E2E-AP-MG-03 同載具） |
| AC-MG-03c | 清理：`.venv` 連結被刪、目標（主樹 `.venv`）完好；以注入縫讓連結身分驗不到 ⇒ 中止清理並記痕跡、不遞迴刪 | `MG::CarrierTest::test_link_removed_target_intact` |
| AC-MG-03d | 可用空間 < 2×已追蹤檔總大小（縫：空間查詢）⇒ `no_space`、不建 clone | `MG::CarrierTest::test_no_space` |
| AC-MG-03e | 白名單帶入（N-03；v1.3 依 R-02 改寫 `.env` 部分）：拋棄式主樹放 `.env`、`.dev_env_state.json` ⇒ clone 內 `.dev_env_state.json` 存在且雜湊相等；**clone 根沒有 `.env`**；clone 的 `.git/autopilot-clone` 標記存在；全套環境（假 pre-push 收到的 env）含 `AUTOSDD_LOCAL_ENV_FILE=<主樹>/.env`；在 clone 內以 clone 直譯器呼叫 `quota_env_layers.merged_file_env(repo_root())`，只寫在主樹 `.env` 的鍵讀得到，引擎側 `_ENV_FILES` 第二項解析到主樹 `.env`；從 clone 移除 `.dev_env_state.json`（縫：帶入步驟跳過該項）或讓 clone 根出現 `.env`（縫：組裝後寫入）⇒ `MERGE_VERDICT=carrier_divergence` 附該項、全套未啟動（假 pre-push 呼叫計數 0）；主樹本身沒有該檔 ⇒ 跳過並記痕跡、不判 divergence、不設覆寫；`arch-fitness.json`、`.hypothesis/` 不被帶入 | `MG::CarrierTest::test_local_state_allowlist_carried_and_verified` |
| AC-MG-03h | clone 內寫入不影響主樹（v1.3，R-02）：記下主樹 `.env` 的內容雜湊、mtime、`st_nlink`；在 clone 內（覆寫生效中）①建立 `<clone>/.env` 並寫入不同值、②執行 `quota_policy.py --env-doctor --fix`、③執行 `tools/git-hooks/post-merge` ⇒ ②拒寫（rc 2，訊息含「唯讀」）；③ rc 0（post-merge 契約一律 exit 0）、訊息含「唯讀」、且未呼叫 `--fix`（v1.3，R4-01）；主樹 `.env` 的雜湊、mtime、`st_nlink` 三者與跑前相同（不寫死 `st_nlink == 1`，R4-06）；①之後 clone 內讀者仍讀主樹值（clone 的 `.env` 不被讀），合入結束時痕跡含 `clone_env_written`；clone 刪除後主樹 `.env` 三者仍不變 | `MG::CarrierTest::test_clone_writes_never_reach_main_env` |
| AC-MG-03i | 覆寫的生效條件與層序（v1.3，R-02）：拋棄式主樹（**無** `.git/autopilot-clone` 標記）設 `AUTOSDD_LOCAL_ENV_FILE=<另一檔>` ⇒ 兩側讀者照舊讀 `<root>/.env`（覆寫被忽略）；clone 內呼叫端傳入拋棄式 `root`（非預設 repo 根）⇒ 讀該 `root/.env`；覆寫生效時層序不變——同一鍵在行程 env 有值 ⇒ 行程 env 贏；引擎三鍵在 `AutoClaude/.env` 有值 ⇒ 引擎側取它；覆寫檔有值而 `env.shared` 另有值 ⇒ 覆寫檔贏；`--env-doctor` 的來源標籤仍為 `.env`（不是 process） | `MG::CarrierTest::test_env_override_scope_and_layer_order`、`tools/tests/test_quota_env_layers.py` 雙邊案例 |
| AC-MG-03g | 跨卷 clone（v1.3，R-02）：假 git runner 記錄 argv ⇒ clone 指令不含 `--local`；注入「暫存目錄與主樹 `st_dev` 不同」⇒ 步驟 0 的空間需求＝2×已追蹤檔總大小＋物件庫大小（`count-objects -v` 的 `size-pack`＋`size`，以假輸出注入），可用空間介於兩者之間 ⇒ `no_space`；同卷 ⇒ 不加計 | `MG::CarrierTest::test_cross_volume_clone_and_space` |
| AC-MG-03f | 歸屬判定（N-03；OI-20261209-006）：候選紅的同名測試在主樹 HEAD 也紅 ⇒ `carrier_divergence legs=<模組>`、主樹 HEAD 不動；主樹綠、或同模組但紅的是另一支 ⇒ `red`；部分本來就紅 ⇒ `red` 且列 `main_red=`；抽不到測試名 ⇒ `red`、不重跑；只重跑紅的模組，沒有整套基線。快檢紅（植一行過長行）⇒ `red legs=precheck` 且全套零呼叫；全套開跑前判定紅（下限過期）⇒ 快檢就紅並印該填的數字；快檢起不來且主樹也起不來 ⇒ `carrier_leak why=precheck_unstarted` | `MG::CarrierTest::test_main_already_red_is_carrier_divergence_and_only_red_modules_rerun`、`test_autopilot_merge.py::PrecheckMergeE2ETest`／`PrecheckStaticScanE2ETest`／`PrecheckUnstartedE2ETest`／`PrecheckStrictnessTest` |
| AC-MG-06 | 夜間回填（APD §3.6；OI-20261223-023）：①只提交兩支回填檔、內容經核對、不帶他人 stage／未提交；核對不過、非 `main`、git 鎖占用 ⇒ 不提交且 rc 1 ②全套期間 main 只多回填提交 ⇒ 仍 `ok`；一般檔案、回填檔的非回填內容、互相抵銷的提交、未提交的回填 ⇒ `ff_refused` | `test_autopilot_nightly_backfill`（`CommitTest`／`MergeReplayTest`） |
| AC-WT-01a | `.claude/settings.json` 含 `worktree.baseRef == "head"` | `HK::SettingsTest::test_worktree_baseref_head` |
| AC-WT-01b | `--base-at-dispatch` 與 merge-base 不等 ⇒ 落 `base_drift` 痕跡、仍完成 rebase | `MG::MergeTest::test_base_drift_recorded` |
| AC-WT-01c | 殘留普查：合入痕跡已 ok／noop 的代理分支或 worktree 仍存在 ⇒ 普查回非空、`sessionctl status` 顯示殘留數 | `MG::MergeTest::test_residual_agent_branches_census` |
| AC-G1-01a | `PHASE=push`、`LOCAL=<local_sha>`、`BASE=<remote_sha>`：`local_sha` 比 base 多 1 筆未結 ⇒ 阻斷 | `CR::PushRangeRatchetTest::test_push_phase_uses_local_sha` |
| AC-G1-01b | 未設 `PHASE`（提交期）淨額 > 0 ⇒ 出聲、問題清單為空 | `CR::PushRangeRatchetTest::test_commit_phase_voices_only` |
| AC-G1-01c | pre-push 逐 ref 匯出三變數（新分支 remote 全零用 merge-base 回退值；local 全零＝刪 ref ⇒ 跳過） | `CR::PushRangeRatchetTest::test_prepush_exports_per_ref` |
| AC-G1-01d | **前綴推送放行**（F-05）：工作樹與 HEAD 含尾端新未結列，stdin 的 `local_sha`＝尾端父提交 ⇒ 淨額 0、放行 | `CR::PushRangeRatchetTest::test_prefix_push_allowed_despite_worktree_tail` |
| AC-G1-01e | stdin 兩行（一行淨額 0、一行淨額 >0）⇒ 阻斷，訊息列出淨額 >0 那一 ref | `CR::PushRangeRatchetTest::test_multi_ref_stdin` |
| AC-G1-02a | 尾端提交含新未結列 ⇒ `PUSH_VERDICT=net_positive prefix=<尾端父提交>`、產修復任務書 | `PS::PushGateTest::test_prefix_push_on_net_positive` |
| AC-G1-02b | 修復提交把列轉 fixed ⇒ 整段可推 | `PS::PushGateTest::test_full_push_after_fix` |
| AC-G1-02c | 判決 `PARK`／`HALT_WEEKLY`／判不出（縫：假 `sessionctl quota --json`）⇒ 不推；`NODISPATCH`／`WAIT_RESET` 照推（2026-12-30 修訂，OI-20261230-003） | `PS::PushGateTest::test_a_push_stops_only_when_a_red_ci_could_not_be_fixed_in_time` |
| AC-G1-02d | prefix 計算：尾端提交不是帳本提交（帳本未剝離）⇒ `prefix=none` 並產任務書，不推任何一點 | `PS::PushGateTest::test_prefix_none_when_tail_not_ledger` |
| AC-G1-03a | `CLAUDECODE=1`＋OFF ⇒ 照常判並出聲；`AUTOSDD_UNATTENDED`＋OFF 同；兩者皆無＋OFF ⇒ 依舊放行 | `CR::PushRangeRatchetTest::test_off_ignored_under_claudecode` |
| AC-G1-04a | `human_escape.honored()` 對族內每一成員三態（人＋OFF ⇒ True；`CLAUDECODE`＋OFF ⇒ False 且回出聲句；未設 ⇒ False 無句）；`AUTOSDD_SNAPSHOT_GATE_OFF` 在族內 | `CR::HumanEscapeTest::test_honored_three_states` |
| AC-G1-04b | AST：族成員名稱的直接環境讀取（`os.environ`／`env.get`／`getenv` 帶該字串）只出現在 `human_escape.py` | `CR::HumanEscapeTest::test_family_reads_only_via_predicate` |
| AC-G1-04c | `HUMAN_ONLY_ESCAPES` ⊇ {`AUTOSDD_NET_RATCHET_OFF`, `AUTOSDD_SNAPSHOT_GATE_OFF`}（只增不減） | `CR::HumanEscapeTest::test_family_only_grows` |
| AC-MG-CT-01 | 主樹唯一髒列是快速重產的 PRD 對照表（逐字＝產物）⇒ 合入照走、正式表不被蓋掉、ff 被拒時原樣寫回；手改或已 stage ⇒ `dirty`；帶標記的表 `coverage --check` 不通過（APD §3.7；OI-20261224-005） | `test_autopilot_merge.py::CoverageQuickTableMergeTest`、`test_realverify_coverage_freshness.py::CoverageExpiryTest` |

### 2.4 詢問類別閘與推回（`HK`／`PH`／`CP`）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-ASK-01a | 重放 L2431 的問題（推送逃生口）⇒ rc 2，訊息含三類清單 | `HK::AskGateTest::test_l2431_blocked` |
| AC-ASK-01b | `[IRREVERSIBLE]`＋`系統：GitHub`＋`不可復原原因：push --force 覆寫遠端歷史` ⇒ 放行（含「推送」類名詞不擋，F-11 ①）；系統名非本機／專案／GitHub（例：雲端資料庫）同樣放行；放行落 `ask_allowed` | `HK::AskGateTest::test_irreversible_any_system_allowed` |
| AC-ASK-01c | `[IRREVERSIBLE]` 缺系統或原因 ⇒ 擋 | `HK::AskGateTest::test_irreversible_requires_fields` |
| AC-ASK-01d | `[COST]`＋`服務：Claude`：`billing=subscription_only` ⇒ 擋；`credits_fallback`／`api_key`／`unknown` 且 `預估：80 美元`、問題含「啟用超額使用額度」⇒ 放行；`預估：50 美元` ⇒ 擋（門檻嚴格大於） | `HK::AskGateTest::test_cost_claude_by_billing_and_threshold` |
| AC-ASK-01e | `[COST]`＋`服務：GitHub Actions`＋`預估：60 美元`、`billing=subscription_only` ⇒ 放行（非 Claude 服務不讀 billing，F-11 ②）；缺 `服務：` ⇒ 擋 | `HK::AskGateTest::test_cost_non_claude_ignores_billing` |
| AC-ASK-01f | `[K1]` 且含「須掌舵者親打」⇒ 放行；選項含「核准」⇒ 擋；缺字樣 ⇒ 擋 | `HK::AskGateTest::test_k1_hint_only` |
| AC-ASK-01g | 任一類標籤＋可代決句型（例：`[IRREVERSIBLE] 系統：本機；不可復原原因：…；要不要 park？`）⇒ 擋，且訊息為判準 4 文案（含「請改寫問句、去掉可代決的子問題」與命中的問句、**不含**「由你代決」「依最適方案決定」）；同標籤只含名詞「park」而無「要不要／是否…」句型 ⇒ 不因句型擋 | `HK::AskGateTest::test_self_decide_pattern_overrides_tag` |
| AC-ASK-01k | 正例（N-04）：`[IRREVERSIBLE] 系統：GitHub；不可復原原因：push --force 覆寫遠端歷史。是否繼續？` ⇒ 放行並落 `ask_allowed`；`[COST] 服務：GitHub Actions；預估：60 美元。是否繼續？` ⇒ 放行；`[IRREVERSIBLE] 系統：GitHub；不可復原原因：…。是否執行 force push 覆寫遠端歷史（完成後主控會 park）？`（動作詞在疑問詞 12 字元之外）⇒ 放行；控制組 `[IRREVERSIBLE] …。是否繼續跑？` ⇒ 擋 | `HK::AskGateTest::test_labeled_continue_question_allowed` |
| AC-ASK-01l | 阻斷訊息三分（N-04）：判準 2／3／4 三種訊息皆含「在得到回答之前，不得執行」；判準 2（無標籤）訊息含「若它屬於下列三類，請補上標籤」，且「代決」只出現在「不屬於就」之後的子句；判準 3 訊息指出缺哪一欄；判準 3／4 訊息不含「由你代決」「依最適方案決定」（整題授權語） | `HK::AskGateTest::test_block_messages_never_delegate_irreversible` |
| AC-ASK-01h | 舊類別標籤 `[BIZ]`／`[SECRET]`／`[VISUAL]`／`[HARNESS]`、無標籤 ⇒ 擋 | `HK::AskGateTest::test_retired_tags_blocked` |
| AC-ASK-01i | `AUTOSDD_UNATTENDED` ⇒ 任何問題擋（含三類必填齊全者） | `HK::AskGateTest::test_unattended_blocks_all` |
| AC-ASK-01j | 動作詞表只增不減（後設鎖：`SELF_DECIDE_VERBS` ⊇ APD §7 v1.2 列舉的 13 個複合動作詞）；單詞「繼續」不在表內（反向鎖，N-04）；名詞詞表不存在（v1.0 的「推送」「合入」「rebase」「cherry-pick」「額度」「裁決」不在任何阻斷常數中） | `HK::AskGateTest::test_verbs_only_grow_and_no_noun_lexicon` |
| AC-ASK-02a | 推回文案先叫代決、列三類；不含「請您」「請手動」 | `PH::AutopilotWordingTest::test_pushback_prefers_self_decide` |
| AC-ASK-02b | 「真正需要您決定的類別」「以後要請您決定的只有這兩類」（逐字取自 sid 406454ea 2026-11-25）⇒ 不判交棒 | `PH::AutopilotWordingTest::test_rule_description_not_handoff` |
| AC-ASK-02c | 控制組：「需要您決定要不要推送」仍判交棒（判準未被放寬到失去鑑別力） | `PH::AutopilotWordingTest::test_real_handoff_still_caught` |
| AC-ASK-02d | 「先前 L2424 被分類器擋下」不當本場宣稱；「本回合 pre-push 擋下 3 項」仍判 | `CP::PastEventTest::test_past_event_not_claim` |

### 2.5 CI、舊視窗、圍籬

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-CI-01a | 三支真 run（45427135743、45439253352、45456241389）attempt 1 jobs JSON 錄製夾具 ⇒ `queue_timeout`；有步驟的 cancelled、14 分取消、16.5 分取消、同 ref 有較新 run ⇒ 不命中 | `CW::QueueTimeoutTest::test_classify_recorded_attempts` |
| AC-CI-01b | 命中 ⇒ 呼叫 `gh run rerun <id> --failed`（縫 `run`）、末行 `pass rerun=queue_timeout×1`；第 3 次 ⇒ `fail reason=queue_timeout_exhausted` rc 1 | `CW::QueueTimeoutTest::test_rerun_and_exhaustion` |
| AC-OW-01a | APD §8 字樣鎖射程內全部使用者可見字串不含「請手動」「請您」「手動跑」「請人」；例外清單逐筆「檔:函式＋WHY」，清單外命中即紅；例外清單本身每項都必須仍有命中（過期例外即紅） | `OW::AutopilotTest::test_no_manual_wording_across_message_homes` |
| AC-OW-01b | not_idle ⇒ 退避間隔 60·2^k、總時長到 12 小時才 `oldwin_retry_exhausted`；`MAX_RETRIES` 常數不存在 | `OW::AutopilotTest::test_exponential_backoff_12h` |
| AC-OW-01c | 舊視窗 Stop（已交棒且已 ack）⇒ `oldwin_idle_hint`＋60 秒後排程一次；未 ack ⇒ 不排 | `OW::AutopilotTest::test_old_stop_triggers_check` |
| AC-OW-01d | `status=shell` 長時間不變 ⇒ 不終止 | `OW::AutopilotTest::test_shell_never_killed` |
| AC-FN-01a | 圍籬期間真痕跡目錄（tmp 模擬）新增一列帶 `%TEMP%`／`sc-*`／夾具 sid ⇒ 判洩漏；真系統同時段寫入的非夾具形列 ⇒ 不判 | runner 既有測試檔（WP-FENCE 現查）`::TraceFenceTest` |
| AC-FN-01b | runner 抽出為純搬移：`min_tests_note_stale_tokens` 自 `min_tests_margin`（或備援家）import 的結果與搬移前逐字相同；runner raw 行數 ≤ 新 SPECIAL 門檻 | `::TraceFenceTest::test_extraction_is_pure_move`＋AC-QV-08a 同鎖 |
| AC-FN-01c | 真 `git worktree`：圍籬在 linked worktree 內、重排事件只在主工作樹 OI 帳本（不設 `AUTOSDD_MAIN_WORKTREE`）⇒ 不判洩漏；兩邊帳本都沒有 ⇒ 判洩漏（OI-20261224-004） | `test_context_budget_guard.py::LeakFenceTest::test_a_linked_worktree_also_reads_the_main_worktree_oi_ledger` |

## 3. 突變清單（MU；QA 逐條實打，每條至少一條 AT 轉紅，未轉紅＝補斷言）

| MU | 突變 | 應轉紅 |
|---|---|---|
| MU-QV-1 | 決策表第 3 列拿掉 `D ≤ QV_WAIT_RESET_MIN` 分支（一律 PARK） | AC-QV-01a |
| MU-QV-2 | 恢復兩序列鍵（raw 與 plan 各自觸發） | AC-QV-05a、AC-QV-01c |
| MU-QV-3 | `expires_at` 只取 `measured_at+TTL`（不取短窗 reset 的 min） | AC-QV-02a |
| MU-QV-4 | 恢復 halt 有效即不補量 | AC-QV-03a |
| MU-QV-5 | park 恢復接受 `--why` | AC-QV-04a |
| MU-QV-6 | 量不到改回 `NODISPATCH`（cap 0）或改回不設限 `CONTINUE`（cap None） | AC-QV-07a、AC-QV-03b |
| MU-QV-7 | Stop 宣稱守衛不看 `expires_at` | AC-QV-06b |
| MU-QV-8 | 第 2 列與第 3 列對調（短窗優先於週軸） | AC-QV-01b |
| MU-QV-9 | 拿掉第 4 列（`stage=nodispatch` 落 CONTINUE） | AC-QV-01b |
| MU-QV-10 | 第 5 列比較改 `>`、或拿掉第 5 列 | AC-QV-01b、AC-QV-04b |
| MU-QV-11 | 短窗 reset 量不到時回 `PARK` | AC-QV-01b、AC-QV-04c |
| MU-QV-12 | 拿掉 spend 列（第 1 列） | AC-QV-01b |
| MU-QV-13 | 第 2 列看全部模型分軌軸（不看 `model`） | AC-QV-01e |
| MU-QV-14 | 動作改讀 `decision.band`（墊高帶影響動作） | AC-QV-01f |
| MU-QV-15 | `cap` 改用 `quota_policy.decide().cap`（不經 `dispatch_decision`） | AC-QV-01g |
| MU-QV-16 | 消費端拿舊 vid 行動（跳過過期檢查） | AC-QV-02c |
| MU-QV-17 | 不可用狀態 `expires_at＝measured_at＋TTL` | AC-QV-02d |
| MU-QV-18 | `next_est` 不取缺省下界 | AC-QV-04d |
| MU-QV-19 | SI 跳過判準忽略 `deg=unmeasured` | AC-QV-09a |
| MU-QV-20 | SI 子行程失敗改為不跳過 | AC-QV-09a |
| MU-QV-21 | 白名單 `RULING_INPUT_SITES` 多加一個實際新增的私有站點（鎖被放寬成包含式比對） | AC-QV-10b |
| MU-QV-22 | `wake_target` 對 `ruling_wait_reset` 套 `small_ctx` 限制 | AC-QV-11a |
| MU-QV-23 | `ruling_wait_reset` 計入保溫帳 n* | AC-QV-11b |
| MU-QV-24 | 哨兵只對 `HALT_WEEKLY｜PARK` 維持等待（不含無人窗口的 `WAIT_RESET`） | AC-QV-11c |
| MU-QV-25 | 宣稱守衛不考慮 AskUserQuestion 結果之前的判決 | AC-QV-06d |
| MU-QV-26 | 判決 cap 改回 `min(decision.cap, getattr(plan, "cap", …))`，或 `decision.cap is None` 時改取 0／保溫次數 `plan.k`（N-06） | AC-QV-01g |
| MU-QV-27 | `switchplan._wall` 恢復 `short_pct ≥ prepare_pct` 或 `stage∈{close,wall}` 判準（不看判決） | AC-QV-12a、AC-QV-12b |
| MU-QV-28 | `switchplan` 把 `WAIT_RESET` 對映成 `PARK_UNTIL` | AC-QV-12a |
| MU-QV-29 | `parkprobe.evaluate` 恢復 `cur < prepare_pct` 為唯一准許條件（不看判決） | AC-QV-13a |
| MU-QV-30 | 拿掉 `cur ≤ parked_pct − EARLY_DROP_PP` 遲滯閘，或 `deg=unmeasured` 也准 fire | AC-QV-13b |
| MU-QV-31 | 鎖的呼叫樣式拿掉 `pace_state`／`_pace_state`／`settled_quota`／`default_read`（回到 v1.1 只收直接原語） | AC-QV-10d |
| MU-QV-32 | 拿掉 (ii) 門檻比較站點的收集 | AC-QV-10e |
| MU-QV-33 | 白名單 `diag` 類放寬成「任何 C 站點」 | AC-QV-10f |
| MU-QV-34 | 保溫閘判決分支恢復 `small_ctx`／`no_usage` 豁免 | AC-QV-11e |
| MU-QV-35 | 判決分支套 `pings ≥ n*` 不推 | AC-QV-11e |
| MU-QV-36 | 判決分支把任何 running 背景任務視為載具（只要有 running 就不推） | AC-QV-11e |
| MU-QV-37 | 判決分支拿掉前四項豁免 | AC-QV-11f |
| MU-QV-38 | 鎖的 (i) 收集改回只看 `Call.func`（v1.2 的直接呼叫判準；R-01） | AC-QV-10d（`BoolOp` 縫與函式參照兩例轉紅） |
| MU-QV-39 | (i) 的 `ast.Name` 判準拿掉「解析到模組層綁定」（只認屬性），或改成連參數同名也收 | AC-QV-10d（`default_read` 例不紅，或參數轉手反例被計入） |
| MU-QV-40 | `switchplan._wall` 對判決 `PARK` 不看 `credential`（回到 v1.1 close／wall 分支行為；R-06） | AC-QV-12b |
| MU-QV-41 | 白名單鍵退回（檔，函式）二元組（不含引用名稱） | AC-QV-10d（粒度例不紅） |
| MU-AC-1 | reconcile 不比對 `account`（只看存在） | AC-AC-02a |
| MU-AC-2 | 舊格式標記一律保留 | AC-AC-02b |
| MU-AC-3 | 逐字稿觸發器不記 byte offset（每次全讀） | AC-AC-03b |
| MU-AC-4 | 觸發器成立即作廢（不等補量指紋；R-4.1.7-3 核心安全判準） | AC-AC-03d |
| MU-AC-5 | 補量失敗時作廢 | AC-AC-03d |
| MU-MG-1 | 略過已吸收改成不比 patch-id | AC-MG-01b |
| MU-MG-2 | 紅時仍 ff | AC-MG-01c |
| MU-MG-3 | 清理加 `--force` | AC-MG-01e |
| MU-MG-4 | 帳本不剝離到尾端 | AC-MG-01d |
| MU-MG-5 | 載具改回 `git worktree add` | AC-MG-01h |
| MU-MG-6 | 拿掉 `PYTHONPATH` 注入 | AC-MG-03b（全套變綠＝測到主樹） |
| MU-MG-7 | 拿掉執行期自證 | AC-MG-03a |
| MU-MG-8 | 清理以遞迴刪除處理 `.venv` 連結 | AC-MG-03c |
| MU-MG-9 | 帶入後不驗白名單項存在與雜湊 | AC-MG-03e |
| MU-MG-10 | 拿掉主樹 HEAD 重跑（候選紅一律 `red`） | AC-MG-03f |
| MU-MG-11 | 主樹同模組紅就一律 `carrier_divergence`（不比測試名，代理新增的紅被吸收） | AC-MG-03f |
| MU-MG-12 | `.env` 改為硬連結或複製進 clone（v1.3 改寫，R-02；原句「改為複製內容」隨硬連結退役） | AC-MG-03e（clone 根有 `.env`）、AC-MG-03h（硬連結時主樹 `st_nlink` 變 2） |
| MU-MG-13 | 覆寫不看 `.git/autopilot-clone` 標記（任何行程設變數即生效） | AC-MG-03i |
| MU-MG-14 | `--env-doctor --fix` 在覆寫生效時照寫（寫到覆寫指向的主樹 `.env`） | AC-MG-03h |
| MU-MG-15 | 改以「把主樹 `.env` 的值灌進全套子行程環境」帶入 | AC-MG-03i（行程 env 層序斷言：`AutoClaude/.env` 的引擎鍵被蓋過、來源標籤變 process） |
| MU-MG-16 | clone 指令恢復 `--local`，或跨卷時不加計物件庫 | AC-MG-03g |
| MU-MG-17 | post-merge 在覆寫生效時照常呼叫 `--fix`（或改回 rc 2 破壞 exit-0 契約）（v1.3，R4-01） | AC-MG-03h ③（未呼叫 `--fix`、rc 0）、`test_quota_env_layers.py::test_the_hook_is_tracked_executable_lf_and_only_ever_exits_zero` |
| MU-MG-18 | 合入端不逐顆核對新提交（任何前進都接上） | AC-MG-06 ② |
| MU-MG-19 | 成因端拿掉內容核對（有改就提交） | AC-MG-06 ① |
| MU-WT-1 | 不比對 `--base-at-dispatch`（不記 `base_drift`） | AC-WT-01b |
| MU-WT-2 | 殘留普查只看 worktree、不看分支 | AC-WT-01c |
| MU-G1-1 | 推送期比較對象改回工作樹或 `HEAD` | AC-G1-01a、AC-G1-01d |
| MU-G1-2 | 提交期恢復阻斷 | AC-G1-01b |
| MU-G1-3 | 拿掉 `CLAUDECODE` 判斷 | AC-G1-03a、AC-G1-04a |
| MU-G1-4 | pre-push 只對 stdin 第一行呼叫棘輪 | AC-G1-01e |
| MU-G1-5 | prefix 一律取 HEAD 的父提交（不驗尾端是帳本提交） | AC-G1-02d |
| MU-G1-6 | `ledger_closing_guards` 改回直接讀 `os.environ` 的 OFF | AC-G1-04b |
| MU-ASK-1 | 可代決句型檢查移到標籤檢查之後且標籤命中即放行 | AC-ASK-01g |
| MU-ASK-2 | `[COST]` 對 Claude 服務不讀 `billing` | AC-ASK-01d |
| MU-ASK-3 | 恢復舊五類標籤 | AC-ASK-01h |
| MU-ASK-4 | 推回判準拿掉「類別定義語」豁免 | AC-ASK-02b |
| MU-ASK-5 | 豁免放寬到「所有含『您』的句子」 | AC-ASK-02c |
| MU-ASK-6 | 恢復 v1.0 名詞詞表優先阻斷 | AC-ASK-01b、AC-ASK-01d、AC-ASK-01j |
| MU-ASK-7 | 無人窗口分支拿掉 | AC-ASK-01i |
| MU-ASK-8 | `[IRREVERSIBLE]` 必填欄位檢查拿掉 | AC-ASK-01c |
| MU-ASK-9 | `[COST]` 門檻 `>` 改 `≥`，或拿掉門檻 | AC-ASK-01d |
| MU-ASK-10 | `[K1]` 不檢查「核准」選項 | AC-ASK-01f |
| MU-ASK-11 | `[COST]` 非 Claude 服務也套 `billing` | AC-ASK-01e |
| MU-ASK-12 | `SELF_DECIDE_VERBS` 加回單詞「繼續」 | AC-ASK-01k、AC-ASK-01j |
| MU-ASK-13 | 判準 4 的阻斷訊息改回「這類決定由你代決」 | AC-ASK-01g、AC-ASK-01l |
| MU-ASK-14 | 拿掉「疑問詞之後 12 字元內」距離限制（整句任一處有動作詞即命中） | AC-ASK-01k |
| MU-CI-1 | 不檢查 `runner_name==""` | AC-CI-01a |
| MU-CI-2 | 重跑上限拿掉 | AC-CI-01b |
| MU-CI-3 | 時間窗改為 `≥ 14 分`（拿掉上界）或 `≥ 15 分`（收緊下界） | AC-CI-01a（14 分、16.5 分兩例） |
| MU-OW-1 | 退避改回固定 3 次 | AC-OW-01b |
| MU-OW-2 | 舊視窗 Stop 不檢查 ack 即排程 | AC-OW-01c |
| MU-OW-3 | 字樣鎖射程縮回三支檔 | AC-OW-01a |
| MU-FN-1 | 圍籬比對只看檔案大小不看列內容 | AC-FN-01a |

## 4. E2E 覆蓋表（一功能一列，不得遺漏；全部入帳 `docs/06_quality/RealVerify_Result_Ledger.md` 才算結）

| 功能 | E2E | 載具（真的是什麼） | realverify 案例 | 不可達部分與備援 |
|---|---|---|---|---|
| 單一判決（QV-01） | E2E-AP-QV-01 | 載具 E＋時間平移重放：以 sid 406454ea 03:46 的真實讀數（87%）與 halt 標記原檔（舊帳號 `34cd3507237f`）組沙盒；替身回 `eaf5241f6fe2` 標頭；真 `python tools/sessionctl.py quota` 於「reset＝now＋14 分」與「reset 已過、0%」兩個平移時刻真跑 | `RV-AP-QV01` | 無；斷言前者 `WAIT_RESET`、後者 `CONTINUE acct=eaf5241f6fe2`、兩者皆無 halted 行 |
| 判決行與有效期（QV-02） | E2E-AP-QV-02 | 載具 E：真 `sessionctl watch` 背景行程得判決 → 替身換讀數 → 真等超過 `expires_at`（`runlong`／`waitfor`）→ 真 `park` | `RV-AP-QV02` | 無；斷言 park 依新判決、痕跡 `stale_verdict_recomputed` |
| halt 不壓補量（QV-03） | E2E-AP-QV-03 | 載具 E：沙盒放有效 halt 標記，真 `python tools/session_resume_planner.py --pace` 兩次（相隔 > TTL，真等），替身計數 GET 次數 | `RV-AP-QV03` | 無；斷言 GET＝2、首行為判決行 |
| park 前置（QV-04） | E2E-AP-QV-04 | 真排程（沙盒命名空間、R-VER 隔離）：A＝`CONTINUE` 不產排程；B＝`--next-est` 放不下 ⇒ `AutoSDD_HandoffSpawn_*` 且 NextRunTime 非空；C＝短窗 reset 量不到 ⇒ 判 `NODISPATCH`、park rc 4 且訊息不含 `--why`；D（v1.2，N-01 ①）＝沙盒 park 標記（`parked_pct=92`）＋錄製讀數 80%、`stage=close`，真跑 `python tools/session_resume_planner.py --sentinel-tick`（沙盒任務書）⇒ 痕跡 `park_early_probe action=PARK`、無 `park --fire` 子行程（`fire_early` 的子行程 argv 以 R-VER 替身攔截計數）；換成 0% 讀數 ⇒ 恰一次；收尾撤銷 | `RV-AP-QV04` | macOS 走 launchd，憑證是 rc（既有 park 劃界） |
| watch 單序列（QV-05） | E2E-AP-QV-05 | 真 `sessionctl watch` 背景行程＋載具 E（87%→0% 跨平移後的重置點） | `RV-AP-QV05` | 無；斷言只觸發一次 `WAIT_RESET`、重置後不再觸發；同一回合 `switch_plan` 痕跡（`switchplan.trace_plan`）無 `PARK_UNTIL`／`PARK_POLL`（v1.2，N-01 ②） |
| Stop 宣稱守衛（QV-06） | E2E-AP-QV-06 | 載具 H：真 Stop hook（`check_claim_provenance.py`）以逐字稿 406454ea 重放；另以近 14 天真實逐字稿全量重放（同 `tools/probe/handoff_census.py` 母體）記 QV 詞族新增命中數，人工抽核 | `RV-AP-QV06` | 斷言 L2564 回合出聲一次；全量重放的新增命中經人工抽核判為假紅者 ≤ 2（超過即改詞表重跑，F-16）；子代理面：SubagentStop 未註冊（無暴露證據不擴守衛面），以判準函式吃真實子代理逐字稿重放代替並登記〈理論洞清單〉 |
| 失效方向與 billing（QV-07） | E2E-AP-QV-07 | 真 `sessionctl quota --json` 於三種錄製快取（缺 posture、無 credits、credits 可用）＋載具 E 回 429（帶 retry-after） | `RV-AP-QV07` | 無；斷言 429 時 `CONTINUE deg=unmeasured`、`1 ≤ cap ≤ cap_prepare`、`expires_at > now` |
| LOC 純搬移（QV-08） | E2E-AP-QV-08 | 真 pre-push（合成 stdin）於搬移 commit 與前一 commit 各跑一次，leg 結果相同 | `RV-AP-QV08` | 無 |
| SI 改讀判決（QV-09） | E2E-AP-QV-09 | 沙盒 repo 副本＋載具 E：真跑 SelfImproving 排程巡邏入口（`tools/selfimproving.py` 的巡邏動詞；實作棒現查乾跑旗標，無則於沙盒副本真跑），三種錄製讀數（free、87% 近重置、量不到）各一次 | `RV-AP-QV09` | 無；斷言三次的 `research.skip`／不跳過與判決動作一致、量不到必跳過 |
| 單一家鎖（QV-10） | E2E-AP-QV-10 | 沙盒 git repo 副本植入一個私有判讀站點，真跑 `python -m unittest discover -s tools/tests -p test_sessionctl_qv.py`（子行程） | `RV-AP-QV10` | 無；斷言 rc≠0 且訊息列出該站點；移除後 rc 0 |
| WAIT_RESET 叫醒（QV-11） | E2E-AP-QV-11 | 互動面：載具 E 讀數 87%、reset＝now＋3 分（平移），合成小上下文逐字稿，真 `sessionctl keepwarm` 背景行程 ⇒ 在 `win＋skew` ± 30 秒內結束並印叫醒末行；無人面：同讀數於 `AUTOSDD_UNATTENDED` 下真跑哨兵武裝（沙盒排程命名空間）⇒ NextRunTime≈`win＋skew`；Stop 段（v1.2，N-05）：載具 H，以同一沙盒（小上下文逐字稿、判決 `WAIT_RESET`、`background_tasks` 空）真跑 Stop hook（`sessionctl_guard.py` 經載具）⇒ `decision:block` 且理由含 `keepwarm --sid`；第二次（`stop_hook_active`）⇒ 放行 | `RV-AP-QV11` | macOS 排程憑證是 rc（既有劃界） |
| 標記帶帳號（AC-01） | E2E-AP-AC-01 | 載具 H＋E：真 PostToolUse hook（`context_budget_guard.py`）以錄製讀數 ≥ halt 觸發 halt 寫入，讀真寫出的沙盒標記檔驗 `account` | `RV-AP-AC01` | 無 |
| 換帳號作廢（AC-02） | E2E-AP-AC-02 | 載具 H＋E：沙盒 HOME 內換一份憑證檔（真 mtime 變化），替身改回第二帳號標頭；真 PostToolUse hook 下一次呼叫後落 `account_switch`、halt 作廢、真 `--pace` 首行為判決行 | `RV-AP-AC02` | 不切換真帳號（不可、也不該）；以真憑證檔變化＋錄製標頭取代 |
| `/login` 觸發（AC-03） | E2E-AP-AC-03 | 載具 H：逐字稿 406454ea L173～L210 重放，真 hook 讀增量 | `RV-AP-AC03` | 無；斷言 L210 時刻判決為新帳號。**本列是 AC 家族結案主證** |
| 被動觀測（AC-04） | E2E-AP-AC-04 | 觀測型：每次 SessionStart 掃痕跡與逐字稿 `/login` 記錄配對 | `RV-AP-AC04-OBS` | **不擋結案**（F-20）：觀測期 30 天；樣本 0 照實記「未觀測」；有樣本且不配對＝再開症狀 |
| 合入管線（MG-01） | E2E-AP-MG-01 | 真 git：repo 外拋棄式 clone 重建 W6／W11b2 兩分支（含已吸收提交與三提交帳本），真跑 `autopilot merge` | `RV-AP-MG01` | 全套以真 pre-push 的縮小 leg（拋棄式 repo 內只含 MG 測試）代表；完整 leg 對等由 E2E-AP-MG-02、完整載具由 E2E-AP-MG-03 證 |
| pre-push 對等（MG-02） | E2E-AP-MG-02 | 真 pre-push：合成 stdin 一次、對拋棄式 bare remote 真 `git push` 一次，比 leg 集合 | `RV-AP-MG02` | 無 |
| 合入載具（MG-03） | E2E-AP-MG-03 | 真 `autopilot merge` 對本 repo 的真 local clone：clone 內三子樹各植一突變 ⇒ 真全套紅（三 leg 各紅）；再跑一次不植 ⇒ 綠；收尾驗主樹 `.venv` 完好、連結已刪；歸屬段（OI-20261209-006）：紅的模組切回主樹 HEAD 重跑判歸屬；真 clone 內 `.dev_env_state.json` 存在且雜湊等於主樹、clone 根**沒有** `.env`、以 clone 直譯器印出的兩側本機層路徑皆為主樹 `.env`；跑前跑後主樹 `.env` 的雜湊、mtime、`st_nlink == 1` 不變（v1.3，R-02）；痕跡記 `same_volume`（主控機暫存 `C:`、repo `D:` ⇒ `false`，本案例即在跨卷配置上證 clone 建得起來；同卷機器跑出 `true` 亦合格）。缺項分支（帶入失敗 ⇒ `carrier_divergence`）不在 E2E 注入：要讓真帶入失敗只能改真主樹，違反 ADR-018 D3「測試一律不改真主樹」；由 AC-MG-03e 的縫承接並照實劃界 | `RV-AP-MG03` | Windows 全額佔碟：開跑前查空間；不足 ⇒ 案例記 `no_space` 並以 macOS（clonefile）機器補跑，未補跑前不算結 |
| worktree 起點（WT-01） | E2E-AP-WT-01 | 載具 C：真 `claude -p` 於拋棄式 repo（含一個未推送提交、`worktree.baseRef: "head"`）派 `isolation: "worktree"` 子代理執行 `git rev-parse HEAD`，斷言含該未推送提交；收尾以 `autopilot merge --dry-run` 的殘留普查驗回收 | `RV-AP-WT01` | 無 |
| 推送範圍棘輪（G1-01） | E2E-AP-G1-01 | 拋棄式 bare remote＋真 `git push` 觸發真 pre-push：整段推（擋）與前綴推（放行）各一次，工作樹含尾端新列 | `RV-AP-G101` | 無 |
| 推送閘與前綴推送（G1-02） | E2E-AP-G1-02 | 重建 HYG1 形狀（修 2＋登記 1）三提交，真 `autopilot push` 對 bare remote | `RV-AP-G102` | 無 |
| 逃生口對稱（G1-03） | E2E-AP-G1-03 | 載具 C：真 `claude -p` 讓模型在拋棄式 repo 以 Bash／PowerShell 設 OFF 提交 ⇒ 棘輪照判並出聲；同指令在無 `CLAUDECODE` 的乾淨行程 ⇒ 放行 | `RV-AP-G103` | 無 |
| 逃生口族（G1-04） | E2E-AP-G1-04 | 同 G1-03 的 `claude -p` 回合內，模型另以真子行程呼叫 `human_escape.honored("AUTOSDD_SNAPSHOT_GATE_OFF", os.environ)`（環境由 harness 注入，非測試設定）⇒ 印 False 與出聲句 | `RV-AP-G104` | 快照閘本身尚未實作：其 E2E 由 SelfImproving 帳本 DB 案實作階段補（§5 OI 需求）；本列只證述詞在真 harness 環境下的判定 |
| 詢問類別閘（ASK-01） | E2E-AP-ASK-01 | 主載具 H：真 PreToolUse hook（真 `sessionctl_guard.py` 經載具）以近 14 天 15 次真實提問的 payload 重放＋三類各一筆合成正例（含 force-push「是否繼續？」題〔v1.2，N-04〕、Claude 超額題）；輔載具 C：第一動作以 `claude-code-guide` 查 print 模式能否呼叫 AskUserQuestion，可 ⇒ 一筆真 `claude -p` 回合讓模型真呼叫（可代決題）⇒ 被擋 | `RV-AP-ASK01` | print 模式不可呼叫 ⇒ 輔載具該筆改「錄製的真互動 PreToolUse payload 重放」並照實記錄（F-23）；互動畫面顯示 block 理由不可程式目視（同既有〔OI-20261120-010〕劃界） |
| 推回與宣稱守衛假紅（ASK-02） | E2E-AP-ASK-02 | 載具 H：真 Stop hook 以 sid 406454ea 2026-11-25 兩次假推回回合重放 ⇒ 不推回；以近 14 天真實逐字稿全量重放（`tools/probe/handoff_census.py --midwork` 同母體）比較修前修後命中數，新增假紅 0 | `RV-AP-ASK02` | 無 |
| CI 排隊逾時（CI-01） | E2E-AP-CI-01 | `gh api` 錄製三支 run attempt 1／2 回應重放＋真 `ci_wait` 行程；另於下一次真推送被動觀測 | `RV-AP-CI01`、`RV-AP-CI01-OBS` | 外部現象可能消失：被動觀測 0 命中照實記錄（不算 FAIL、不算 PASS），錄製重放為主證 |
| 舊視窗（OW-01） | E2E-AP-OW-01 | 真行程替身（R-VER 替身）＋真排程重試鏈：替身維持 `status=shell` 2 次後轉閒置 ⇒ 第 3 次退避後關閉；全程痕跡無禁字 | `RV-AP-OW01` | 兩個真互動視窗不可自動化（harness UI）⇒ 以替身＋真排程驗到關閉動作前一刻；互動層列 APD §2 外部劃界 |
| 痕跡圍籬（FN-01） | E2E-AP-FN-01 | 真跑 `run_root_unittests.py`，搭一支故意洩漏的探針測試（紅綠自證：有探針 rc≠0、拿掉 rc 0） | `RV-AP-FN01` | 無 |

覆蓋檢查：§1 每個 REQ 在本表恰有至少一列（QV-01～11、AC-01～04、MG-01～03、WT-01、G1-01～04、ASK-01～02、CI-01、OW-01、FN-01，共 28 列）；不可達者皆有備援與劃界。

## 5. 跨檔鎖、收尾（CLOSE）與需主控登記的 OI

- 新測試檔三支（QV、MG、PS）⇒ c1c2 重釘、`_TREE_FILE_FLOORS`、skip 普查、`MIN_TESTS`＋ONBOARDING 同步，由 CLOSE 一次做（並行包只回報建議值）。
- CI paths：compat-ci 兩支加 `tools/lib/autopilot/**`、`tools/autopilot.py`、`tools/lib/model_window_table.py`、`tools/lib/quota_ruling.py`、`tools/lib/human_escape.py`、`tools/lib/suite_fence.py`；`non_evolvable_globs` 加 `tools/lib/autopilot/**`、`tools/autopilot.py`、`tools/lib/quota_ruling.py`、`tools/lib/human_escape.py`。
- SSOT §3：「autopilot＋QuotaVerdict」預告列改反引號登記（檔案存在後）。
- 根 CLAUDE.md、記憶檔、被取代條文與測試：依 APD §12 CLOSE 列、§16 與 QVD §6 對照表逐項，同 commit 收齊。
- 本 TCS 的 realverify 案例 id 登記於 `docs/06_quality/RealVerify_Protocol/cases.json`。
- **需主控以 `python tools/openitems.py open` 登記的 OI**（本棒不自行開 OI；凍結時一併登記，id 回填 PRD §16.6 兩列與本節）：
  1. 快照閘（SelfImproving 帳本 DB 案 AC-LD-12-3）實作時必須經 `human_escape.honored()`，並在 `docs/03_testing/contracts/TCS-SelfImprovingLedgerDb-*` 補一條 AT（`CLAUDECODE`＋`AUTOSDD_SNAPSHOT_GATE_OFF` ⇒ 照常擋並出聲）與一條 E2E。
  2. 既有「畫面目視」類 OI 依 APD §16 轉載具或改劃界（逐筆處置）。
  3. PRD §16.6 2026-11-25 兩列原寫「〔OI〕」佔位的實作與 E2E 項（第一列實作 2＋E2E 15、第二列實作 1＋E2E 3；見 PRD 【v2.1.29 勘誤】）。

## 6. v1.0 → v1.1 處置索引（QA-S 發現）

| 發現 | 本檔落點 |
|---|---|
| F-01 | REQ-AP-QV-01、QV-10；AC-QV-01g、AC-QV-02b、AC-QV-10a～c；MU-QV-15、21；E2E-AP-QV-10 |
| F-02 | REQ-AP-QV-07；AC-QV-03b、AC-QV-07a；MU-QV-6；E2E-AP-QV-07 |
| F-03 | REQ-AP-QV-11；AC-QV-11a～d；MU-QV-22～24；E2E-AP-QV-11 |
| F-04 | REQ-AP-MG-03；AC-MG-01h、AC-MG-03a～d；MU-MG-5～8；E2E-AP-MG-03 |
| F-05 | REQ-AP-G1-01；AC-G1-01a、01c～01e；MU-G1-1、4；E2E-AP-G1-01 |
| F-06 | AC-QV-01e；MU-QV-13 |
| F-07 | AC-QV-01b、AC-QV-04c；MU-QV-11；E2E-AP-QV-04 C 段 |
| F-08 | AC-QV-01b（spend）、AC-QV-01f；MU-QV-12、14 |
| F-11 | AC-ASK-01b、01d、01e、01g、01j；MU-ASK-6、11 |
| F-13 | §3 新增 MU-QV-8～25、MU-AC-4～5、MU-MG-5～8、MU-WT-1～2、MU-G1-4～6、MU-ASK-6～11、MU-CI-3、MU-OW-2～3 |
| F-14 | 檔頭〈E2E 載具〉、§4 每列載具欄 |
| F-15 | REQ-AP-OW-01、AC-OW-01a；MU-OW-3 |
| F-16 | E2E-AP-QV-06 |
| F-17 | AC-QV-01d |
| F-18 | AC-QV-06c、AC-QV-06d、AC-AC-04c |
| F-19 | AC-QV-02d；MU-QV-17 |
| F-20 | E2E-AP-AC-04 |
| F-23 | E2E-AP-ASK-01 |
| F-25 | AC-QV-04d；MU-QV-18 |
| 代決 ① | REQ-AP-QV-09；AC-QV-09a～c；MU-QV-19～20；E2E-AP-QV-09 |
| 代決 ② | REQ-AP-G1-04；AC-G1-04a～c；MU-G1-6；E2E-AP-G1-04；§5 OI 需求 1 |

## 7. v1.1 → v1.2 處置索引（QA 複審 `qa_spec2_report.md` 發現 N-01～N-10；SD-2）

| 發現 | 本檔落點 |
|---|---|
| N-01 普查漏 parkearly／parkprobe 與 switchplan | REQ-AP-QV-01；AC-QV-12a～b、AC-QV-13a～b；MU-QV-27～30；E2E-AP-QV-04 D 段、E2E-AP-QV-05 斷言補 |
| N-02 鎖看不見包裝入口與門檻比較 | AC-QV-10d、AC-QV-10e；MU-QV-31、32 |
| N-07 `draining()` 誤列 B1 | QVD §3.5.2 B6（劃界文字；無 AT：不改接） |
| N-09 白名單定義 | AC-QV-10f；MU-QV-33 |
| N-10 `park --done` 上限 | QVD §3.5.2 B7（劃界文字；由 AC-QV-10f 的白名單形狀覆蓋） |
| N-05 WAIT_RESET 掛載推動者 | REQ-AP-QV-11；AC-QV-11e～f；MU-QV-34～37；E2E-AP-QV-11 Stop 段 |
| N-03 clone 缺主樹機器本地狀態 | REQ-AP-MG-03；AC-MG-03e～f；MU-MG-9～12；E2E-AP-MG-03 基線段 |
| N-08 SI 檔案清單 | §0 既有改動列（已為五檔，本輪核對一致） |
| N-04 詢問閘擋掉必填齊全的「是否繼續」且叫模型代決 | REQ-AP-ASK-01；AC-ASK-01g 改寫、AC-ASK-01j 改寫、AC-ASK-01k～l；MU-ASK-12～14；E2E-AP-ASK-01 合成正例補 `是否繼續` 題 |
| N-06 `plan.cap` 不存在 | AC-QV-01g 改寫；MU-QV-26 |

## 8. v1.2 → v1.3 處置索引（QA 第三輪 `qa_spec3_report.md` 發現 R-01～R-06；SD-3）

| 發現 | 本檔落點 |
|---|---|
| R-01 鎖只收直接呼叫 | AC-QV-10d 加縫形三正例、兩反例（新 AT `test_seam_references_are_seen`）；AC-QV-10f 分類 `B1`…`B8`、`diag` 五處、白名單對 QVD〈預期命中站點清單〉逐列相等；MU-QV-38、39、41（白名單鍵含引用名稱） |
| R-02 `.env` 硬連結跨卷必敗、寫入會傳到主樹 | REQ-AP-MG-03 描述；AC-MG-03e 改寫；新 AC-MG-03g（跨卷 clone、去 `--local`）、AC-MG-03h（clone 內寫入不影響主樹）、AC-MG-03i（覆寫生效條件與層序）；AC-MG-03f 尾句改為基線鍵含 `.env` 雜湊；MU-MG-12 改寫、MU-MG-13～16；E2E-AP-MG-03 改寫（含 `same_volume`） |
| R-03 `statuscmd.py` | §0 既有改動列 |
| R-04 `sections_ctl.py` L321、`parkprobe.baseline` | §0 既有改動列；`baseline` 由 AC-QV-10f 白名單（B8）覆蓋 |
| R-05 動作詞「舊視窗」收窄 | APD §19 記錄（AC-ASK-01j 的 13 詞後設鎖不變） |
| R-06 credential 行為變更 | AC-QV-12b 加兩例；MU-QV-40 |

## 9. 推送後 CI 紅閉環（REQ-AP-CI-02～09；只增不改；SD 第 3 棒 2026-12-09；v1.4）

> 上游：PRD v2.1 §4.5.14（R-4.5.14-1～8，修訂表 v2.1.38）；ADR-018 §6（D6～D10）；APD §21。§1～§8 一字不改。**狀態**：規格階段，所有 AT／MU／E2E＝「待實作」，未跑不得寫成已驗。
> 座標約定（本節）：`CW`＝`tools/tests/test_ci_wait.py`（既有）、`CF`＝`tools/tests/test_ciwait_failures.py`（新）、`CC`＝`tools/tests/test_ciwait_capacity.py`（新）、`CE`＝`tools/tests/test_autopilot_childenv.py`（新）、`PS`／`MG`＝既有 push／merge 測試檔、`OL`＝`test_openitems_ledger.py`、`OD`＝`test_openitems_drive.py`、`OG`＝`test_openitems_gate.py`（皆既有）、`PP`＝pre-push 站點鎖（實作棒以 `git grep -ln "pre-push" tools/tests` 現查既有檔，不另開檔）。單元測試一律注入 runner／now／sleep、圍籬到 tmp、不打真 gh、不 rerun 真 run、禁用 skip。
> 夾具（凍結、標來源 run id、去敏）住 `tools/tests/fixtures/ciwait/`：`be02a8ed_logfailed_{windows,macos,aggregate}.txt`（三 job `--log-failed`）、`run48110959155_attempt1_jobs.json`＋`_annotations.json`（錄製的 `gh api …/attempts/1/jobs` 與 check-runs annotations）、`c75a40d5_linux_red.txt`（Linux 腿反事實預期輸出，實作棒首跑後凍結）、`gh_run_list_2026-11-25_12-08.json`（CI-09 母體，25 筆紅／11 SHA）。

### 9.0 凍結契約（Developer 不得自行更動；要改走 SD 增修）

**(a) `python tools/ci_wait.py` 新旗標與語意**

| 旗標 | 語意 |
|---|---|
| `--once` | 單次查詢、**不輪詢、不睡眠**（`sleep` 縫被呼叫即測試紅）；仍執行容量判準（會 rerun，見 CI-04，受共用 ≤2 計數限制）；`--timeout-min`／`--interval-sec`／`--grace-min` 在 `--once` 下忽略 |
| `--since-commit <rev>` | 只與 `--once` 併用。S＝解成完整 SHA；結案判準＝APD §21.2〈結案判準〉：對 `--workflow` 清單中每條 w，取 `--branch` 上「是 S 本身或其後代」且有 w 的 run 的**最新提交 X**，X 上 w 最新 attempt `conclusion∈PASS_CONCLUSIONS` ⇒ w 綠；全綠 ⇒ rc 0。與 `--commit` 互斥。清單另有別的 workflow 時略過看板自己的 workflow（含退役者）並印出（`CW::SinceCommitDescendantTest::test_board_watchers_named_by_an_old_item_do_not_block_closing`）；只點名它們時照舊可等 |
| `--branch <b>` | 預設 `main`；後代判準取 `origin/<b>`（`once` 先 `git fetch --quiet origin <b>`，失敗 ⇒ rc 3 `reason=fetch_failed`） |
| `--workflow <名>` | 既有旗標，可重複（**不是** APD §21.1 寫的逗號 `--workflows`，見 §9.7 上游問題 U-1）；`--since-commit` 下必填至少一個。沒點名時等該提交的全部 workflow，但不含看板自己的（含退役者）；`--commit` 點名它們則照等（`CW::ExitCodeTest::test_the_board_guard_and_the_retired_workflow_are_not_waited_for`） |
| `--failures-json <檔>` | 結束前把失敗明細寫入該檔（UTF-8、LF、原子寫：先寫 `.tmp` 再 `os.replace`）；綠或無失敗也寫（`overall=pass`，空陣列）；寫失敗 ⇒ rc 3 `reason=failures_json_unwritable`（不吞） |
| usage 錯誤 | 一律 rc 3 並印 `CI_WAIT_VERDICT=no-runs reason=usage …`：argparse 預設 `exit(2)` 會與下列 rc 2 撞，`ci_wait.py` 必須覆寫 `ArgumentParser.error` |

**rc 語意（沿用既有，APD §21.1 寫反了，見 U-1）：0＝pass｜1＝fail｜2＝未完成（wait 模式＝`timeout`；once 模式＝`pending`）｜3＝查不到／無法讀取（`no-runs`：SHA 解不出、gh 缺席或連續失敗、寬限後 0 支 run、fetch 失敗、孤兒 SHA、usage）。**

**末行格式**（恆為最後一行，token 以空白分隔、`key=value`、消費端一律以 key 取值不依賴位置）：
`CI_WAIT_VERDICT=<pass|fail|timeout|pending|no-runs> [reason=<代號>] [category=<七值之一>] [rerun=<規則>×<n>] sha=<40 碼|?> runs=<n> [mode=once] [branch=<b>] [green=<w>=<run_id>@<sha12>,…] [red=<w>=<run_id>@<sha12>,…]`
- `reason` 代號封閉集：`queue_timeout_exhausted`、`cloud_capacity_exhausted`、`usage`、`fetch_failed`、`orphan_sha`、`query_failed`、`no_runs`、`failures_json_unwritable`；`category` 只在 rc 1 出現。`green=` 只在 rc 0／部分綠時列；`red=` 只在 rc 1。
- `pending` 只由 `--once` 產生；`timeout` 只由 wait 產生。
- wait 模式：本次等待中看過的 workflow（或它較新的 run）後來沒被列出＝清單不完整，算一次查詢失敗（連續達上限 ⇒ rc 3 `reason=query_failed`），不得據以判 pass／fail／no-runs（OI-20261223-021）。

- 修訂（2026-12-30，OI-20261230-002；上表與上文不刪）：判定單位由「每支 workflow 最新一筆」改為「每支 workflow × 推送／手動（含排程）兩類各自」。兩類並存時手動那筆的顯示名是 `<w>@workflow_dispatch`（或 `@schedule`），`green=`／`red=` 照列；手動類裡沒被較新綠 run 蓋掉的舊紅另列 `<w>@<事件>#<run_id>`。`--workflow` 點名、`--expect` 計數與 `--failures-json` 的 `workflows[].name` 一律用原名。鎖：`CW::EachTriggerIsJudgedOnItsOwnTest`。
- 未指定 `--workflow`／`--expect` 時不得只憑單次清單判 pass：wait 須連續兩次清單（workflow→run）相同且距開始已過 `--grace-min`（截止較短取截止）；`--once` 須最新一筆 run 的 `createdAt` 已滿 5 分鐘，否則（含缺 `createdAt`）回 `pending`；`--once` 帶 `--expect` 而支數不足亦回 `pending`。fail 判決不受影響。

**`--failures-json` schema v1**（`tools/tests` 內以手寫驗證函式斷言，缺鍵／型別錯即紅）：
`{"schema":1,"sha":"<40>","branch":"main","generated_at":"<帶 offset ISO>","overall":"pass|fail|pending|no-runs","category":"<七值>|null","reruns":[{"run":int,"attempt":int,"job":int,"rule":"annotation|window|external"}],"workflows":[{"name":str,"run_id":int,"attempt":int,"status":str,"conclusion":str|null,"category":"<七值>|null","jobs":[{"job_id":int,"name":str,"conclusion":str,"failed_tests":[str],"tail":[str(≤40 行、每行≤300 字)],"extract":"ok|failed|none"}]}]}`

**(b) 成因類別（`tools/lib/ciwait/classify.py`；封閉集七值，順序即定義序）**：`platform`、`env-missing`、`ratchet`、`flaky`、`cloud-capacity`、`regression`、`unknown`。
- 規則表＝有序 `RULES`（先中先贏，常數只在 classify.py；判不出＝`unknown`）：①`cloud-capacity`＝只認 capacity 判準的輸出（不看文字）；②`ratchet`＝尾段／失敗名命中 `棘輪|ratchet|重釘|repin|過長行|MIN_TESTS|行數預算`；③`env-missing`＝命中 `\.venv.*(No such file|not found)|ModuleNotFoundError|No suitable Python|py(thon)? ?-?3\.\d+.*(not found|找不到)|command not found`；④`platform`＝命中 `WinError 206|MAX_PATH|File name too long|path too long|/private/var|bad interpreter|illegal option|unrecognized option|CRLF|\\r\\n|RUNNER~\d`；⑤`regression`＝`failed_tests` 非空 ∧ 尾段含 `AssertionError`／unittest 失敗標頭 ∧ ①～④皆未中 ∧ **同一失敗測試名在同 SHA 的 ≥2 條 workflow 皆紅**（證據式，單一條件不成立 ⇒ `unknown`，不猜）；⑥其餘 `unknown`。
- `flaky` **不由 classify 產生**：只由 `census`／OIR 結案時事後標註（同 SHA 重跑後翻綠 ∧ 無 `ci_rerun` 容量規則痕跡 ∧ 無新提交）。
- 多 workflow 的整體 `category`：全部相同取該值；不同時取優先序 `regression > ratchet > platform > env-missing > unknown > flaky > cloud-capacity`（WHY：越需要人改程式越優先，容量最後以免誤標「非程式錯」）。
- `tools/lib/failure_patterns.py`：匯出 `UNITTEST_HEADER`、`PYTEST_SUMMARY`（自 `autopilot/failure_evidence.py` 原樣搬出，行為逐字相同）與 `extract_failed_tests(text)`；`autopilot/failure_evidence.py`、`ciwait/failures.py` 皆 import 之，regex 字面只准在此檔。
- `tools/lib/suite_shard.py` 常數 `MISSING_SHARD_PREFIXES: tuple[str, …]`＝`("分片紀錄不完整或 N 不一致", "各片聯集 ≠ 全集", "沒有任何分片紀錄")`（取自 `merge_records` 現行 problems 字面；與 APD 寫的單數 `MISSING_SHARD_PREFIX` 差異見 U-3），`merge_records` 以該常數組字、`ciwait.capacity` 以同常數比對。
- `CAPACITY_PATTERNS`（`capacity.py`，字面子字串、不分大小寫）：`not acquired by Runner`、`capacity constraints`。

**(c) OIR `ci` check 子型與狀態（`tools/lib/openitems/`）**
- 形狀（`_check_spec_problems` 新增分支，與 `realverify` 互斥、鍵集合必須恰為下列）：`{"ci":"<40 碼小寫 hex>","workflows":["<名>",…非空、各為非空字串、不含控制字元],"branch":"<名，預設 main>"}`；任何 `argv`／`pass` 鍵並存 ⇒ 拒（不得夾帶命令）。`open` 事件對 ci 項新增**選填**鍵：`category`（七值）、`brief`（任務書絕對路徑字串）、`failed_tests`（字串陣列，≤10）；`source` 固定填 `docs/03_testing/contracts/TCS-Autopilot-20261125.md`（走既有白名單前綴；任務書放 `brief` 欄，見 §9.5 與 U-2）。
- 冪等：同 `(sha, branch)` 已有**未結** ci 項且其 `workflows` ⊇ 新集合 ⇒ `open` 不寫帳、rc 0、stdout `OPEN_VERDICT=exists id=<既有 id>`；否則新開並印 `OPEN_VERDICT=opened id=<id>`。
- `attempt` 新增 `result="pending"`（`RESULTS` 加值）＋選填 `ci_state∈{pending,red,cloud-capacity}`、`category`、`failed_tests`、`red`（同末行 `red=` 字串）；**ci 項的 attempt 一律不計入 `max_attempts`、`max_deferrals`**（ci 項不會因「失敗兩次」被升級；唯一上限是 `ci_max_open_hours`）。
- 驅動器每一跳（不受 `interactive／quota／window_cap／busy` 延後，因為只是零 token gh 讀取；不起 `claude`）：執行 `[python, tools/ci_wait.py, --once, --since-commit S, --branch B, --workflow W…, --failures-json <暫存>]`（argv 由程式組、不來自帳本字串）→ rc0：`attempt pass`＋`close`（by `driver:openitems`，`evidence`＝`ci green since <sha12>: <w>=<run_id>@<sha12>,…`）；rc1：`attempt pending ci_state=red`（附 category／failed_tests）或（capacity 用盡）`ci_state=cloud-capacity`；rc2／rc3：`attempt pending ci_state=pending`（rc3 另帶 reason）；下一跳 `ci_poll_minutes` 後；`ts_now − open.ts > ci_max_open_hours` 且仍未結 ⇒ 一次性 `escalate reason=ci_stale`（`reason=ci_orphan` 於 rc3 `orphan_sha`）。
- 拒絕：`convert`、`retire`、`close --by human`、`close --evidence <任意字串>`（非驅動器／sweep-ci／`--by check` 通過者）對 ci 項一律 rc≠0、帳不變、訊息指向「CI 綠才可結案（R-4.5.14-4）」。
- 新動詞 `python tools/openitems.py sweep-ci [--sha <40>] [--branch main]`：對（符合的）全部未結 ci 項各執行一次同上 check；綠者 `close by driver:ci-sweep`；末行 `SWEEP_CI_VERDICT=closed=<n> open=<n> red=<n>`；rc 0（紅不使其非 0）。
- `backlog --json` 納入「ci 項 ∧ 最近 attempt `ci_state=red`」；排除 `pending`、`cloud-capacity`；項目形狀新增 `ci:{sha,workflows,branch,category,brief}`（其餘鍵與現行一致）。
- `autopilot push` 末行新值：`PUSH_VERDICT=ci_fail oi=<id|none> category=<七值> [oi_error=<rc>] brief=<路徑>`、`PUSH_VERDICT=ci_pending oi=<id> reason=<timeout|budget>`、成功時 `PUSH_VERDICT=ok … ci=<pass|no_runs>`；`outcome.PUSH_VERDICTS` 加 `ci_pending`。

**(d) 參數定案（量測依據）**

| 參數 | 定案值 | 依據 |
|---|---|---|
| `ci_poll_minutes`（`params.json`＋`params.py` 必填表） | **20** | 現查 `gh run list --branch main --limit 60`（2026-12-09）：compat 兩支平均 25～27 分、最大 33.2；root-infra 平均 8.7、最大 10.6；AutoClaude CI 5.3；sdd 2.4；agentconsole 平均 45（單筆 126.7，離群）。20 分使一次 CI 週期約 2 次輪詢（40 分內多半結案），單次輪詢只是 1～數個 gh 讀取（零 token）；Architect 建議 30 會讓 33 分的 compat 在 60 分才被收，延遲上限 27 分；10 分以下與 `stagger_minutes=10` 同量級、排程登記成本高於收益。方向鎖：≥ `2×stagger_minutes` 且 ≤ 30 |
| `ci_max_open_hours` | **72** | 涵蓋週五晚推送到週一早上的修復空窗（約 60 小時）；遠大於實測最長單 run（2.1 小時）與重跑排隊（本案 attempt 2 自 17:14 起排數小時）；超過即 `ci_stale` 升級而非無限掛著。方向鎖：≥ 24 |
| 無人窗口前景等待預算 B | `min(40, X)` 分鐘，X＝環境 `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` 存在且 >0 ⇒ `ceiling_min − 10`；存在且為 0（無限）⇒ 40；**不存在（harness 預設 10 分鐘）⇒ 7**。互動窗口 B＝40（既有預設不變） | 現查 `tools/lib/unattended_authz.py`：`RESUME_BG_WAIT_CEILING_SECONDS=4*3600`（spawn 注入，故 resume 窗口 X＝230 ⇒ B＝40）；未注入時 harness 預設 10 分鐘，前景工具 timeout 上限亦 10 分，故取 7。函式 `cifail.foreground_budget_min(unattended, env)`；`--timeout-min` 必須 < 工具 timeout |
| Linux 腿 Dockerfile 落點 | **`tools/act/Dockerfile.linuxleg`**（同目錄第二檔） | SSOT §2 既有列 `tools/act/`＝「本機 act 載具」，Linux 腿是同類「本機容器載具」，不新增目錄列；CLOSE 時把該列說明補「／Linux 腿容器」並寫 WHY。`FROM` 與既有 `tools/act/Dockerfile` 同基底 `catthehacker/ubuntu:act-latest`（GitHub ubuntu runner 的近似映像，已本機拉過 ⇒ merge 期間零網路）；build 為顯式動作 `python tools/autopilot.py linux-image build`，merge 不 build、不 pull；映像標籤＝`autosdd-linuxleg:<Dockerfile 內容 sha12>`，缺該標籤 ⇒ `linux=skip reason=no_image` |
| 任務書路徑放哪 | OIR `open` 事件新增選填鍵 **`brief`** | 既有 `source` 受白名單前綴限制（`~/.autosdd/autopilot/` 不在內），見 U-2；`unknown keys` 現行不被拒，新鍵走 `OL` 的形狀測試 |
| Linux 腿模式 | `AUTOSDD_LINUX_LEG_MODE=observe\|gate\|off`，預設 `gate` | 紅了重跑一次、兩次都紅才算紅（APD §21.6）；末行 `linux_retried=<檔數>` |
| 受影響檔上限 | 改過的測試檔一律跑、不計上限；間接受影響的依檔名補到 60 檔，有截掉時末行 `linux_capped=1`；容器牆鐘 900 秒；每檔一個行程平行跑，worker 數取 `cpu_budget`（2026-12-24：單行程序列跑 60 檔在忙機上撞牆鐘） | 全集 15 分鐘級；受影響腿必須明顯短於全套 |

### 9.1 AC → AT

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-CI-02a | `--once` 以假 runner 回：全綠⇒rc0；任一失敗⇒1；有 `in_progress`⇒2（verdict `pending`）；`gh run list` 回 `[]`（短 SHA 形，DEF-200-586）⇒3 `no-runs`；末行逐字符合 §9.0(a) 格式正規式 | `CW::OnceModeTest::test_exit_codes_and_last_line` |
| AC-CI-02b | `--once` 不呼叫 `sleep`（縫拋例外仍過）；每條 workflow 的 `gh run list` 呼叫 ≤1 次（呼叫計數） | `CW::OnceModeTest::test_never_sleeps_never_polls` |
| AC-CI-02c | usage 錯誤（`--since-commit` 缺 `--once`、與 `--commit` 併用、缺 `--workflow`）一律 rc 3＋`reason=usage`，**不得是 2**（子行程真跑 argparse） | `CW::OnceModeTest::test_usage_errors_are_rc3` |
| AC-CI-02d | `push` 在 ci_fn rc0⇒`PUSH_VERDICT=ok … ci=pass`；rc1⇒`ci_fail`；rc2⇒`ci_pending oi=<id> reason=timeout` 且 OIR 多一列 `check.ci=S`（真 openitems 子行程於 tmp 帳）；rc3 `no_runs`⇒`ok ci=no_runs` 且不開項；rc3 `query_failed`⇒開 `kind=work` 項（標題含 S、進 backlog）＋痕跡，`ci_pending oi=<id> ci=unreadable`（主控裁決 U-5：不得 `oi=none`） | `PS::CiPendingHandoffTest` |
| AC-CI-02e | 無人窗口（`AUTOSDD_UNATTENDED=1`）：`foreground_budget_min` 對 env 三態（>0／0／不存在）回 `ceiling−10`→min 40／40／7；互動回 40；`--timeout-min` 傳入值＝B；B 恆 < `unattended_authz` 現值換算的上限 | `PS::CiPendingHandoffTest::test_foreground_budget` |
| AC-CI-02f（2026-12-24 由 AC-CI-54c 取代：只提醒改成擋） | pre-push advisory 段：原始碼不再含 `gh run list --limit 1`；含 `ci_wait.py --once`；以 PATH 假 `gh`／假 `ci_wait` 真跑該段：紅且無 CI 項⇒呼叫 `openitems.py open`；綠⇒不開；gh 缺席／逾時⇒仍 exit 0（advisory 不擋推送） | `PP::TestPrePushDispatcher::test_red_gate_*` |
| AC-CI-03a | be02a8ed 三 job 夾具 ⇒ 抽出 3 支失敗測試名（與夾具內 `===== FAIL:` 標頭逐一相等）；類別 ∈ {`platform`,`env-missing`}（具體對應由實作棒首跑後寫進夾具旁 `expected.json` 並凍結） | `CF::RealLogFixtureTest` |
| AC-CI-03b | `classify` 回傳值恆 ∈ 七值閉集；無規則命中⇒`unknown`；`regression` 須「≥2 條 workflow 同測試名皆紅」否則 `unknown`；`flaky` 不由 classify 回傳 | `CF::ClosedCategoryTest` |
| AC-CI-03c | 站點鎖：`write_brief(…"CI 失敗"…)` 呼叫點只有 `cifail` 一處，且同函式內其後必呼叫 `open_ci_item`（AST）；`ci_fail` 末行必含 `oi=` | `PS::CiFailOpensOiTest` |
| AC-CI-03d | 冪等：同 `(sha,branch)` 第二次 `open`（workflows 相等或子集）⇒ `OPEN_VERDICT=exists`、帳不變；workflows 有新增者 ⇒ 另開一列 | `OL::CiCheckSpecTest::test_open_idempotent_by_sha` |
| AC-CI-03e | `--failures-json` 產物符合 schema v1（手寫驗證）；綠時 `overall=pass`；原子寫（寫入中途不留半檔：測試於 `.tmp` 存在時殺行程模擬）；不可寫⇒rc3 | `CW::FailuresJsonTest` |
| AC-CI-03f | regex 單一家：`failure_patterns.py` 外無 `UNITTEST_HEADER`／`PYTEST_SUMMARY` 字面；`failure_evidence.py`、`failures.py` 皆 import 它；搬出後 `extract_failed_tests` 對 `test_autopilot_merge_failure_evidence.py` 既有案例輸出逐字相同 | `CF::FailurePatternsSingleHomeTest` |
| AC-CI-03g | 擷取失敗（假 gh 對 `--log-failed` 回 rc≠0）⇒ `extract=failed`、category `unknown`、任務書與 OIR 題名含 `failed_tests=unknown extract=failed`，**仍開 OI**（不因診斷失敗而不立案） | `CF::ExtractFailureStillOpensTest` |
| AC-CI-03h | 任務書含 SHA、各失敗 job 名、失敗測試名、尾段、run id、類別；OIR 的 `brief` 指向該檔且檔存在；題名含 SHA 前 12 碼與類別 | `PS::CiFailOpensOiTest::test_brief_content_and_oi_title` |
| AC-CI-03i | 分片 job（名稱帶 `(i/N)` 或 matrix 後綴）逐 job 抓 log：3 片各抽自己的失敗名、不串片、不漏片 | `CF::ShardedJobsTest` |
| AC-CI-04a | run 48110959155 attempt 1 錄製（jobs＋annotations＋彙總 job `--log-failed` 僅缺片行）⇒ `cloud-capacity`；`gh run rerun <run> --failed` 恰 1 次；痕跡 `ci_rerun` 含 run／attempt／job／rule=annotation | `CC::Run48110959155ReplayTest` |
| AC-CI-04b | 負控全部不判容量（真紅的 run 不重跑；同 SHA 其他屬外部因素的 run 照樣逐支重跑，見 `CC::MixedExternalAndRealRedTest`）：同 run 另有一 job 程式紅（問題行非缺片字樣）；annotation 讀不到（gh 失敗）；容量 job 有步驟（`steps≠[]`）；`runner_name≠""`；同一支 run 第 3 次 ⇒ `exhausted`（rc1、`reason=cloud_capacity_exhausted`、category `cloud-capacity`）；`skipped` 的衍生 job 不破壞判準 | `CC::NegativeControlTest` |
| AC-CI-04c | 缺片字樣同源：實呼叫 `suite_shard.merge_records` 於缺一片的假紀錄，其 problems 每一行都以 `MISSING_SHARD_PREFIXES` 之一開頭；`capacity` 與 `shard_census` 皆經該常數 | `CC::MarkerSingleHomeTest` |
| AC-CI-04d | 重跑配額跨行程：`wait`、兩次 `once` 各為獨立行程（共用痕跡檔讀回去重），每支 run 合計 ≤2；同一 `(run,attempt)` 不重複重跑 | `CC::RerunBudgetSharedTest` |
| AC-CI-04g | 排不到機器的那支一跑完就重跑、其他照等；新 attempt 之前不拿舊紅下結論、不重發；各支次數分開算；真紅與外部服務錯誤不提早動；`--timeout-min` 仍是硬上限（OI-20261225-006） | `CC::RerunWhileOthersStillRunTest` |
| AC-CI-04h | macOS 重跑自動換機器：`macos-smoke`／`macos-unittests`／`macos-nightly-full` 第一次用 `macos-latest`（arm64），`github.run_attempt>1` 用 `macos-15-intel`；重跑用的標籤同樣要過白名單（OI-20261218-001） | `test_ciwait_actuate.py`、`test_gha_action_versions.py::TestRunnerLabelWhitelist` |
| AC-CI-04e | `gh run rerun` 的 argv 字面只准出現在 `capacity.py`（AST 站點鎖）；`core.queue_rerun` 改委派 capacity（REQ-AP-CI-01 既有 AT `CW::QueueTimeoutTest` 全數照舊綠） | `CC::RerunSingleHomeTest` |
| AC-CI-04f | 用盡後立案題名含「非程式錯」、category `cloud-capacity`、不進 `backlog --json`；其後代 SHA 該 workflow 綠 ⇒ 驅動器結案（證據同 05d） | `OD::CiPendingNotCountedTest::test_capacity_not_in_backlog` |
| AC-CI-05a | `{"ci":…}` 子型：sha 非 40 碼小寫 hex、workflows 空／含空字串、帶 `argv`／`pass`／未知鍵 ⇒ 拒；正例通過 | `OL::CiCheckSpecTest` |
| AC-CI-05b | ci 項 `convert`／`retire`／`close --by human`／`close` 帶任意 evidence ⇒ rc≠0、帳不變；`close --by check` 以假 gh 回綠才結、回紅拒 | `OG::CiItemClosureRefusalTest` |
| AC-CI-05c | 後代語意（假 git＋假 gh）：S 紅、後代 X 的 w 綠 ⇒ rc0；後代沒有 w 的 run ⇒ rc2 `pending`；X 綠但更新的 Y 紅 ⇒ rc1；S 不在 `origin/<b>` 祖先鏈（改寫歷史）⇒ rc3 `orphan_sha`；多 workflow 時逐條判（A 綠、B 無後代 run ⇒ rc2，不是 rc0） | `CW::SinceCommitDescendantTest` |
| AC-CI-05d | 驅動器於 rc0 `close`，`evidence` 符合 `ci green since <sha12>: <w>=<run_id>@<sha12>,…`（含 run id 與綠 SHA）；`attempt pass` 先於 `close` | `OD::CiPendingNotCountedTest::test_green_closes_with_evidence` |
| AC-CI-05e | `sweep-ci` 對綠項關、紅／pending 項不動；末行格式；`--sha` 過濾 | `OG::SweepCiTest` |
| AC-CI-06a | 受影響檔算法（純函式，樹用 tmp）：變更測試檔直接入列；變更 `tools/lib/x.py` ⇒ import 它的測試檔（一層 AST，含 `import x`／`from x import`／`from lib.x import`）；變更 `tools/y.py` 同；0 支 ⇒ `skip reason=no_affected`；改過的測試檔排最前、一律跑；間接的補到 60，有截掉 ⇒ `linux_capped=1` | `MG::LinuxLegTest::test_affected_algorithm` |
| AC-CI-06b | `linux=` 值集合 `{ok,red,skip}`；skip 的 `linux_reason` ∈ `{docker_absent,no_image,no_affected,no_tests,mode_off,non_linux_capable}`；docker 缺席、標籤缺席、容器內收集 0 支 ⇒ 皆 skip，**絕不印 ok** | `MG::LinuxLegTest::test_skip_reasons_never_ok` |
| AC-CI-06c | 模式：`observe` 時 `linux=red` 不改 ff 判決（仍 ff、`MERGE_VERDICT=ok linux=red`）；`gate`（預設）時 red 擋 ff；`off` 不啟動容器；紅檔單獨重跑一次，兩次紅才 red | `MG::LinuxLegTest::test_modes`、`::test_red_files_are_rerun_alone_and_only_twice_red_blocks` |
| AC-CI-06d | 容器指令形狀（注入 runner 擷取 argv）：含 `--rm`、`--network none`、`:ro` 掛載、`TMPDIR=/tmp`、不含 `.venv` 掛載；容器內暫存根上層走符號連結且深度比照 macOS（`TMPDIR`／`AUTOSDD_TEST_TMP_ROOT` ≥48 字元、解析後 ≥56 字元，`TMPDIR` 再加一層與 CI 同長的 `suite_tmp_` 圍籬目錄，否則「路徑上限」類紅重現不出來；OI-20261226-015）；映像標籤含 Dockerfile sha12 並寫入 verdict `linux_img=` | `MG::LinuxLegTest::test_container_argv_shape` |
| AC-CI-06e | 序列：Linux 腿在 Windows 全套之後、同一把 `suite_lock` 持有期間內（呼叫序列斷言：lock 取得 < 全套 < linux 腿 < lock 釋放）；merge 期間不呼叫 `docker pull`／`docker build` | `MG::LinuxLegTest::test_runs_under_suite_lock_after_suite` |
| AC-CI-07a | 驅動器對 ci 項 rc2／rc3／rc1：寫 `attempt result=pending`，`attempts`／`deferrals` 計數不增（跑 10 跳仍不因 `max_attempts` 升級）；下一跳排程＝`ci_poll_minutes` | `OD::CiPendingNotCountedTest::test_pending_not_counted_and_rescheduled` |
| AC-CI-07b | 在 `interactive`／`quota`／`window_cap`／`busy` 四種延後條件成立時，ci 項仍照常執行 check（不寫 `deferred`）；非 ci 的 auto 項行為不變（既有 AT 照綠） | `OD::CiPendingNotCountedTest::test_not_deferred` |
| AC-CI-07c | `open` 後超過 `ci_max_open_hours` 仍未結 ⇒ 恰一次 `escalate reason=ci_stale`（再跑不重複）；`orphan_sha` ⇒ `ci_orphan` | `OD::CiPendingNotCountedTest::test_ci_stale_once` |
| AC-CI-07d | `backlog --json`：紅 ci 項在列且形狀含 `ci:{…}`；`pending`、`cloud-capacity` 不在；`idlework` 既有讀取形狀測試（現查 `git grep -ln idlework tools/tests`）不改仍綠 | `OG::BacklogIncludesRedCiTest` |
| AC-CI-07e | 驅動器 ci check 的行程鏈不含 `claude`（子行程 argv 只有 `python`／`git`／`gh`）、不要求任何互動 session 存活 | `OD::CiPendingNotCountedTest::test_no_claude_in_chain` |
| AC-CI-08a | `childenv.build(parent_env)` 的鍵集合 ⊆ 登記表（`SYSTEM_KEYS_BY_PLATFORM`＋D5 鍵含 `AUTOSDD_LOCAL_ENV_FILE`＋`TEST_KEYS`）；白名單外變數存在與否不改輸出（雙向：加 `FOO_X=1`、拿掉 `AUTOSDD_TEST_TMP_ROOT`，結果集合不因 FOO_X 而變） | `CE::AllowlistTest` |
| AC-CI-08b | AST 掃 `tools/tests/**` 與 `tools/lib/**` 的環境讀取鍵（`os.environ[…]`／`.get`／`getenv`，限 `AUTOSDD_TEST_*` 與已登記前綴），未登記即紅；表內鍵無任何讀取者 ⇒ 亦紅（過期登記） | `CE::TestsEnvKeysRegisteredTest` |
| AC-CI-08c | 缺 `AUTOSDD_TEST_TMP_ROOT` 時測試暫存根解析自給可攜短預設（長度 ≤ 預設上限，現查該 helper），不得落在 `suite_tmp_*` 之下再疊深路徑 | `CE::PortableDefaultTmpRootTest` |
| AC-CI-08d | `merge.jsonl` 該次紀錄含 `env_keys`（排序後鍵名陣列，不含值）；測試以假 clone 子行程驗證 | `MG::EnvKeysTraceTest` |
| AC-CI-09a | 重放 `gh_run_list_2026-11-25_12-08.json`：紅 25 筆／11 SHA、類別計數與立案覆蓋率與 PRD 修訂表 v2.1.38 列／SA 報告一致（SA 報告座標由實作棒現查 `docs/06_quality/` 後寫入夾具旁 `expected.json`） | `CW::CensusSampleReplayTest` |
| AC-CI-09b | 普查唯讀（執行前後 OIR 帳與缺陷帳 sha 相同）；輸出含各類別計數、`unknown` 計數、紅到綠時差、「未覆蓋紅」清單、「已結案但後代仍紅」（應為 0）；`head_branch≠main`（含 `ci-e2e/**`）不計入母體 | `CW::CensusReadOnlyAndShapeTest` |

### 9.2 突變清單（MU；QA 逐條實打，每條至少一條 AT 轉紅，未轉紅＝補斷言）

| MU | 突變 | 應轉紅 |
|---|---|---|
| MU-CI-4 | `ci_wait.py` 拿掉 `ArgumentParser.error` 覆寫（usage 回 2） | AC-CI-02c |
| MU-CI-5 | `--once` 內加輪詢迴圈／呼叫 sleep | AC-CI-02b |
| MU-CI-6 | pending 與 no-runs 的 rc 對調（照 APD §21.1 字面） | AC-CI-02a、AC-CI-05c |
| MU-CI-7 | `push` 的 `ci_fail` 分支不呼叫開項 | AC-CI-03c |
| MU-CI-8 | `ci_pending` 分支不開項（只回判決） | AC-CI-02d |
| MU-CI-9（該段已刪，改打 MU-CI-87） | pre-push advisory 改回 `gh run list --limit 1` | AC-CI-02f |
| MU-CI-10 | classify 在 ⑤ 拿掉「≥2 條 workflow」條件（一律 `regression`） | AC-CI-03b |
| MU-CI-11 | 擷取失敗時不開 OI | AC-CI-03g |
| MU-CI-12 | 冪等鍵改成不含 workflows 集合（⊇ 判準拿掉） | AC-CI-03d |
| MU-CI-13 | capacity 拿掉「其餘 job 全是衍生失敗」條件 | AC-CI-04b |
| MU-CI-14 | capacity 不查 annotation 一律吃零步驟取消 | AC-CI-04b |
| MU-CI-15 | 重跑配額改成每行程各自計（不讀痕跡） | AC-CI-04d |
| MU-CI-16 | `MISSING_SHARD_PREFIXES` 與 `merge_records` 字面脫鉤（改其一） | AC-CI-04c |
| MU-CI-17 | `convert`／`close --by human` 對 ci 項放行 | AC-CI-05b |
| MU-CI-18 | 結案改「最新 SHA 每條 workflow 皆綠」（不看 paths 過濾） | AC-CI-05c |
| MU-CI-19 | `--since-commit` 不驗祖先（任何較新提交的綠都算） | AC-CI-05c |
| MU-CI-20 | 驅動器 ci 項的 `fail`／`pending` 計入 `max_attempts` | AC-CI-07a |
| MU-CI-21 | ci 項受 `interactive`／`quota` 延後 | AC-CI-07b |
| MU-CI-22 | 拿掉 `ci_stale` 升級（或每跳重複升級） | AC-CI-07c |
| MU-CI-23 | `backlog` 納入 pending／capacity 項，或排除 red 項 | AC-CI-07d |
| MU-CI-24 | Linux 腿 docker 缺席時印 `linux=ok` | AC-CI-06b |
| MU-CI-25 | `observe` 模式下 `linux=red` 擋 ff | AC-CI-06c |
| MU-CI-26 | 容器指令改為有網路／掛 `.venv`／可寫掛載 | AC-CI-06d |
| MU-CI-27 | 受影響檔算法漏掉「import 變更模組的測試」那一層 | AC-CI-06a |
| MU-CI-28 | `childenv` 改回繼承全部環境（或漏登記 `AUTOSDD_LOCAL_ENV_FILE`） | AC-CI-08a |
| MU-CI-29 | `TestsEnvKeysRegistered` 的 AST 掃描範圍縮成只掃 `tools/tests/` 一個檔 | AC-CI-08b |
| MU-CI-30 | 普查把 `ci-e2e/**` 分支計入 main 母體，或寫入帳本 | AC-CI-09b |
| MU-CI-31 | 無人窗口 `foreground_budget_min` 忽略 env（恆 40） | AC-CI-02e |

### 9.3 E2E 覆蓋表（一功能一列；全部入帳 `RealVerify_Result_Ledger.md` 才算結；案例 id 登記 `docs/06_quality/RealVerify_Protocol/cases.json`，家族檔 `tools/lib/realverify/cases/autopilot_ci.py`）

載具共通：**真 GitHub**（CI-02／05 讀 main 既有的歷史紅 run；CI-07 用 `ci-e2e/<ts>` 一次性分支＋恆綠的 `.github/workflows/ci-e2e-probe.yml`）、真 `gh`、真 `git push`、真 `tools/autopilot.py push`、真 `tools/openitems.py`（沙盒帳＋R-VER 隔離的排程命名空間）。收尾：刪遠端 `ci-e2e/*` 分支、OI 以機械結案（不作廢）、暫存放 `D:\tmp\ci_e2e\`（mac `tmp`）用完即刪。禁用 `gh run rerun`（容量類改錄製重放，不得對真 run 重跑製造資料）。

| 功能 | E2E | 載具與步驟 | realverify | 斷言 | 不可達與備援 |
|---|---|---|---|---|---|
| CI-02／03 互動 | E2E-CI-1 | 拿 main 上仍紅的歷史真紅提交當「剛推上去的」跑真 `pushgate.push`（只有 `git push` 那一步不動作；**不造紅**，AC-CI-54i） | `RV-AP-CI02` | 末行 `PUSH_VERDICT=ci_fail oi=<id>`；任務書含失敗測試名與那支歷史 run id；OIR 多一列 `check.ci` | 沒有歷史紅可用＝環境缺件，不為此造紅 |
| CI-05 互動 | E2E-CI-2 | 承上：HEAD 移到之後整個提交全綠的 main 提交再收尾一次（push 內 `sweep-ci`，與驅動器同一判準） | `RV-AP-CI05` | 先試 `close --by human`、`convert`、`retire` 皆被拒；OI 結案，`evidence` 的 run id@綠 SHA 是紅提交的後代 | 無 |
| CI-02／07 無人 | E2E-CI-3 | 無人面：`AUTOSDD_UNATTENDED=1` 下真 `claude -p`（realverify 沙盒，載具 C；B 設小使前景等待先逾時）執行 `autopilot push`，session 在 CI 完成前結束；其後推綠 | `RV-AP-CI07` | `PUSH_VERDICT=ci_pending oi=<id>`；session 結束後**無任何 claude 行程存活**；OI 仍由排程巡邏（driver）結案；`last_check` 時間戳在 2×`ci_poll_minutes` 內 | 無人窗口額度吃真 `claude -p`：以 `--model haiku` 最短任務書；額度帶不允許時案例記 `deferred_quota` 不算結 |
| CI-04 | E2E-CI-4 | ① 真 `gh api` 讀 run 48110959155（保存期內）的 jobs＋annotations，餵真 `ciwait.capacity` 判準（不 rerun）；② 以假 `gh` 載具回放 attempt 1→attempt 2 綠，真 `ci_wait` 行程 | `RV-AP-CI04` | ① 判 `cloud-capacity`；② 恰 1 次 `rerun --failed`、痕跡 `ci_rerun`、最終 rc0 | 容量現象無法誘發：①②合為備援；run 超過 GitHub 保存期（約 90 天）則 ① 記 `expired`、改以夾具為主證並照實記錄 |
| CI-06 | E2E-CI-5 | 真 docker＋真 `autopilot merge --linux-affected`：候選＝c75a40d5（修復前）；再以修復分支 | `RV-AP-CI06` | 前者 `linux=red` 至少重現 2 類（路徑上限、無 `.venv`，以 `classify` 類別為證）；後者 `linux=ok`；docker 缺席 ⇒ 案例記 `skip_docker_absent`（不算 PASS） | macOS 專屬與 runner 映像漂移不可本機重現（已劃界）；Docker Desktop 缺席的機器改於有 docker 的機器補跑，未補跑前不算結 |
| CI-08 | E2E-CI-6 | 真 `autopilot merge`，由「刻意不帶使用者層 `AUTOSDD_TEST_TMP_ROOT`」的行程鏈啟動（清掉該變數的父行程） | `RV-AP-CI08` | 全套綠；`merge.jsonl.env_keys` 不含白名單外鍵；同條件對照：直接繼承全環境的舊行為（突變版 `childenv`）紅 | Windows 全額佔碟與全機單套鎖：開跑前查空間與 `suite_lock`；只准一支跑全套 |
| CI-09 | E2E-CI-7 | 真 gh：`python tools/ci_wait.py --board-rate` | `RV-AP-CI09` | 輸出類別計數、`unknown` 計數、未覆蓋紅、已結案但後代仍紅＝0；E2E-CI-1 的 `ci-e2e/*` 分支不計入；執行前後帳本 sha 不變 | 無 |
| CI-02 裸推 | E2E-CI-8 | 真裸 `git push origin ci-e2e/<ts>`（不經 autopilot），旗標紅，真 pre-push advisory 站點 | `RV-AP-CI02B` | 下一次推送時 advisory 偵測紅且無 CI 項 ⇒ 子行程開項（不擋推送、rc 0） | pre-push 對 `ci-e2e/**` 分支的 advisory 只看該分支（E2E 載具設環境讓它查該分支，不查 main，避免污染） |

覆蓋檢查：REQ-AP-CI-02～09 每條至少一列（02＝E2E-CI-1／3／8、03＝1、04＝4、05＝2、06＝5、07＝3、08＝6、09＝7）；互動與無人面各有案例（CI-1／CI-2 互動、CI-3 無人）。

### 9.4 工作包任務（給 Developer；鐵律七持有面已切；並行性依 APD §21.10，兩處修正見 U-4）

共通「合入前守門」（每個 WP 的任務書逐字帶；代理自稱綠不可信，`python tools/autopilot.py merge --branch <分支>` 全套才現形）：①`tools/tests` 過長行棘輪（ruff 量**東亞字寬**，新測試行寬 ≤ 現行上限，中文行用 `ruff check` 實跑）；②測試類別支數變少時提交訊息寫一行 `移除測試：<理由>`，`MIN_TESTS`、`_TREE_FILE_FLOORS`、ONBOARDING 由合入工具寫（2026-12-30 修訂，ADR-XPLAT-019；原文為人工重釘行數棘輪）；`SPECIAL_FILES` **只准收尾單人窗口（CLOSE）改**，並行包只回報建議值；③帳本（缺陷／OIR／RealVerify 結果）**只准 CLOSE 寫**，代理禁寫；缺陷號用暫號、帳本識別碼形字面不寫進程式註解；④新 `tools/lib` 檔與新目錄必須進 `windows-compat-ci.yml`／`macos-compat-ci.yml` 的 `paths`（`tools/lib/ciwait/**`、`tools/lib/failure_patterns.py`、`tools/lib/autopilot/**`、`tools/lib/openitems/**`、`tools/act/**`），同 commit 由 CLOSE 收；⑤新測試檔 docstring 指名受測模組（`tools/tests` 結構鎖）；⑥LOC 分級現查 `python AutoClaude/tools/check_loc_budget.py --json`（merge 477／carrier 429／pushgate 214／core 323／verbs 354 已高，新邏輯不進這些檔）；⑦只跑受影響測試檔（同機只准一套全套，OI-20261207-017）；⑧並行包不重釘、不寫帳本、不 git 操作（commit 由主控）。

| WP | 動的檔 | 寫的測試檔 | 鎖持有面 | 並行 |
|---|---|---|---|---|
| WP-CIW | 新 `tools/lib/ciwait/{once,capacity,failures,classify}.py`；`ciwait/core.py`（`queue_rerun` 委派 capacity、`wait` 共用判準）；`tools/ci_wait.py`（旗標、usage rc 3、`--failures-json`）；新 `tools/lib/failure_patterns.py`；`autopilot/failure_evidence.py`（改 import，**唯一允許跨 WP 動 autopilot 的檔**，且僅限該一行）；`suite_shard.py`（常數＋`merge_records` 組字）；`shard_census.py`（用常數）；新 `tools/probe/ciwait_red_census.py`；夾具目錄 | `CF`（新）、`CC`（新）、`CW` 增量（OnceModeTest／SinceCommitDescendantTest／FailuresJsonTest／CensusSampleReplayTest／CensusReadOnlyAndShapeTest） | 常數 `CAPACITY_PATTERNS`、`MISSING_SHARD_PREFIXES`、`QUEUE_RERUN_MAX`、`RULES`；史料＝夾具；消費端＝`failure_evidence.py`、`shard_census` | 可與 WP-OIR、WP-ENV 並行 |
| WP-OIR | `openitems/{ledger,evidence,driver_run,verbs,backlog,params}.py`（verbs 逼近 400 即拆 `verbs_ci.py`）；新動詞 `sweep-ci`；`tools/openitems.py`；`OpenItems_Protocol/params.json`（兩新鍵）；schema 加 `attempt.result=pending`／選填鍵 | `OL`／`OD`／`OG` 增量 | 常數：`params.json` 與 `params.py` 必填表；`RESULTS` 加值——**實作前必須 `git grep` 全部 `RESULTS`／`result ==`／`"fail"` 的讀者（含 `sessionctl`／`handoff_backlog`／覆蓋帳）逐一確認對 `pending` 的處置並在交卷列出**；消費端 `idlework` 只驗 `backlog --json` 形狀不改碼 | 可與 WP-CIW 並行（只依 §9.0 契約；整合用假 `ci_wait`） |
| WP-ENV | 新 `autopilot/childenv.py`＋登記表；`autopilot/carrier.py`／`merge.py` 子行程建構點（env 傳遞、`merge.jsonl.env_keys`）；測試暫存根自給預設 helper（現查 `7f7dac34` 所動的檔） | `CE`（新）、`MG::EnvKeysTraceTest` | `carrier.py`／`merge.py` 子行程建構點（與 WP-LNX 同面）；登記表單一家 | 可與 WP-CIW／WP-OIR 並行；**與 WP-LNX／WP-AP 串行**；`merge.py` 順序 WP-ENV → WP-LNX |
| WP-AP | 新 `autopilot/cifail.py`（`foreground_budget_min`、`open_ci_item` 走子行程 `openitems.py open`、`write_brief` 呼叫點）；`pushgate.py`（接線、`ci_pending`）；`outcome.py`（`PUSH_VERDICTS`）；`tools/git-hooks/pre-push`（advisory 段，**唯一持有者**）；新 `.github/workflows/ci-e2e-probe.yml`＋`tools/probe/ciwait_e2e_probe.py`；`tools/lib/realverify/cases/autopilot_ci.py`＋`cases.json` 登記（案例登記屬 CLOSE 可延，WP-AP 只寫案例檔） | `PS` 增量（CiPendingHandoffTest／CiFailOpensOiTest）、`PP` 增量 | 消費 WP-CIW 的 `--failures-json` schema 與 WP-OIR 的 `open` 介面（§9.0）；`pushgate.py` 屬本包 | WP-CIW、WP-OIR **收工親驗後**才開；與 WP-ENV 串行（同動 carrier／merge 的環境？本包不動，故可與 WP-ENV 並行——見 U-4） |
| WP-LNX | 新 `autopilot/linuxleg.py`；新 `tools/act/Dockerfile.linuxleg`；`merge.py` 接線點（一處）；`autopilot.py` 新子指令 `linux-image build`、旗標 `--linux-affected` | `MG::LinuxLegTest` | `merge.py` 接線點（WP-ENV 之後）；映像標籤規則單一家＝`linuxleg.py` | 在 WP-ENV 之後；與 WP-AP 因同套件但不同檔可並行，**唯 `autopilot.py` 子指令表需合併時由主控串行** |
| CLOSE | 全部鎖檔重釘、compat-ci `paths`、SSOT §3 三列（ciwait／autopilot／openitems）補檔名與 `tools/act/` 列說明、根 CLAUDE.md 鐵律六 `ci_wait` 列與現查表（補 `--once`／`--since-commit`／`--failures-json`）、帳本、本 TCS 狀態欄、PRD §16.6 回填 | — | 全部 | 前述全部之後，單人窗口 |
| QA | 獨立審查（唯讀）、E2E-CI-1～8 真跑入帳、MU-CI-4～31 實打 | — | 唯讀 | CLOSE 之後 |

### 9.5 與既有節的關係與不變式

- §2.5 AC-CI-01a／b、MU-CI-1～3 照舊且必須在 WP-CIW 後仍綠（`queue_rerun` 委派不得改變其可觀察行為）。
- 任務書 `fix-*.md` 仍住 `~/.autosdd/autopilot/`（`write_brief` 現址）；OIR 以 `brief` 欄引用，不複製內文進帳本。
- 守衛面：本節全部落在 APD §21.7 列的非守衛面；實作期若需動 `.claude/**` 或 `sessionctl/**`，先停、回報主控（暴露證據門檻，根 CLAUDE.md〈守衛面准入〉）。

### 9.6 修復不留後遺症三問（本節）

1. 另一台機器會不會回來？判準只吃 GitHub API 欄位、OIR 帳、git 祖先；docker 缺席誠實 `skip`；`ArgumentParser.error` 覆寫與 rc 表跨平台一致；Dockerfile 以內容雜湊標籤、不依賴機器狀態。
2. 文件／座標一致？rc 語意以**既有程式**為準（本節 §9.0），APD §21.1 與 §21.8 的 rc 寫法、`--workflows`、`MISSING_SHARD_PREFIX` 單數、「attempt result=red」「source＝任務書座標」等差異由 SD 在 §9.7 列出，Architect 於 CLOSE 前以勘誤節（只增不改）收齊，不得留兩套說法。
3. 之後再看？無；裸推且 gh 不可讀的殘餘（U-5）有明確症狀閘（CI-09「未覆蓋紅」＞0 即暴露證據）。

### 9.7 上游發現（不改上游檔；Rule 7）

| 編號 | 位置 | 問題 | 建議 |
|---|---|---|---|
| U-1 | APD §21.1「`ciwait.once`」列、§21.8 `OnceModeTest` | 寫「rc 3＝未完成、2＝查不到（沿用既有 rc 語意）」——**與既有程式相反**（`core.py` L31：`EXIT_TIMEOUT=2`、`EXIT_NO_RUNS=3`；`ci_wait.py` 檔頭同）。另 APD 寫 `--workflows a,b`，既有旗標是可重複的 `--workflow`。照字面實作會破壞所有現有消費者（`pushgate`、`PS` 測試、根 CLAUDE.md 鐵律六 rc 列） | 本 TCS §9.0 已以既有語意凍結（2＝未完成、3＝查不到）；APD 以勘誤節更正 |
| U-2 | APD §21.2／§21.1「OIR…`source` 為任務書座標」 | OIR `open` 的 `source` 受白名單前綴限制（`params.json` `source_prefixes`），`~/.autosdd/autopilot/fix-*.md` 不在內，會被 `_open_problems` 拒 | 已定案：`source` 固定填本 TCS 座標，任務書路徑放新選填 `brief` 欄（§9.0(c)） |
| U-3 | ADR §6 D6／APD §21.1「`MISSING_SHARD_PREFIX` 單一前綴」 | `suite_shard.merge_records` 實際輸出多種缺片相關 problems（`分片紀錄不完整或 N 不一致`、`各片聯集 ≠ 全集：缺…`、`沒有任何分片紀錄`），單一前綴蓋不全；且我**未能取得**彙總 job `147646536471` 的 `--log-failed` 原文驗證實況字樣（gh 讀取只做了 run 表） | 改為 `MISSING_SHARD_PREFIXES` 元組（已寫入 §9.0）；WP-CIW 首件工作＝取該 job 真 log 凍結為夾具 `be02a8ed_logfailed_aggregate`／`run48110959155_*`，若實況另有衍生行，擴充元組並同步本節 |
| U-4 | APD §21.10 WP-AP／WP-ENV／WP-LNX 並行欄 | WP-AP 不動 `carrier.py`／`merge.py` 子行程建構點，故與 WP-ENV 無持有面交集，APD 把 WP-AP 排在 WP-ENV「串行」過嚴；而 `autopilot.py` 子指令表（`linux-image`、`--linux-affected`、push 旗標）會被 WP-AP／WP-LNX 兩包同時動 | WP-AP 與 WP-ENV 可並行；`tools/autopilot.py` 與 `pushgate.py` 的新增接線限定各只屬一包（WP-AP 持 pushgate、WP-LNX 持 `autopilot.py` 子指令）；若兩包都要動 `autopilot.py`，由主控串行 |
| U-5 | PRD R-4.5.14-6／APD §21.2 rc3 路徑 | 推送內前景等待遇 `no-runs`：若是「gh 不可讀」，因 `workflows` 清單無從得知，check 子型（要求非空 workflows）開不出項；若是「該 SHA 因 `paths` 過濾根本沒觸發任何 workflow」，開項只會永遠 pending 到 `ci_stale`（雜訊） | 本 TCS：no_runs（gh 可讀、寬限後 0 支）⇒ `ok ci=no_runs` 不開項；`query_failed` ⇒ 開 `kind=work` 項＋痕跡，`ci_pending oi=<id> ci=unreadable`。**主控裁決 2026-12-09**：採兩分法；unreadable 改為必立案（work 類進 backlog，不用 ci 子型），不留「之後再補」；APD §21.2 已同步 |
| U-6 | APD §21.1 `ciwait.failures`「（／`classify`）SD 依 LOC 定」 | 已定：`classify.py` 獨立檔（類別規則表＋優先序），`failures.py` 只做擷取 | 無需改，APD 勘誤節補檔名即可 |

### 9.8 實作勘誤與狀態（只增不改；CLOSE 收尾窗口 2026-12-09，OI-20261209-005）

**狀態**：§9.1 全部 AT 已實作，受影響測試檔於整合分支 `ci-close-integration` 全綠；§9.2 MU 由各 WP 實打（WP-CIW：4～6、10、13～16、18、19、30；WP-OIR：12、17a／b、20～23；WP-ENV：28、29；WP-AP：7～9、31；WP-LNX：24～27），QA 棒逐條複打；§9.3 E2E-CI-1～8 待 QA 真跑入帳（案例 id 已登記 `docs/06_quality/RealVerify_Protocol/cases.json`，`autopilot-ci` 家族；未實作載具的 RV-AP-CI04／06／08／09 於 `realverify list` 顯示 planned），未入帳不算結。

| # | 位置 | 原字面 | 實作（WHY） |
|---|---|---|---|
| T-1 | §9.0(b) 規則③ `env-missing` | 只認英文字樣 | regex 追加 `EnvMissing\|載具不存在`：be02a8ed 真 log 的缺 `.venv` 載具訊息是中文，原 regex 會判成 `regression`，AC-CI-03a 的 {platform, env-missing} 就不成立（`CF::RealLogFixtureTest` 以真 log 鎖） |
| T-2 | §9.0(a) 末行 | `reason=no_runs` 一律出現 | 只在 `--once`；wait 模式 0 支 run 仍是既有 `no-runs sha=… runs=0`、`queue_timeout_exhausted` 末行不帶 `category=`——既有 `ExitCodeTest` 逐字釘死，改字面會破壞既有消費者；`category=` 只在 `cloud_capacity_exhausted` 與有 `--failures-json` 時帶 |
| T-3 | §9.0(a) 末行 token | 空白分隔，未規定轉義 | workflow 名含空白（如 `AutoClaude CI`）時以百分號轉義（`green=AutoClaude%20CI=<run>@<sha12>`）；消費端（OIR 綠證據）以 key 取值、原樣寫入證據 |
| T-4 | §9.0(c) 驅動器 rc0 | — | 綠證據取自末行 `green=`；rc 0 卻無 `green=` 視為契約破壞，寫 `attempt pending`（reason=`malformed_verdict`），不編造證據、不結案 |
| T-5 | §9.0(c) `autopilot push` | 未規定 rc 與分支旗標 | `--branch <b>`（預設 main）；rc 表見 APD §21.11 E-9（`ci_pending` 已交接 ⇒ 0、立案失敗 ⇒ 1），鎖＝`PS::PushCliContractTest` |
| T-6 | AC-CI-03e | 「`.tmp` 存在時殺行程」 | 以 `os.replace` 注入失敗證原子性（目標不留半檔、rc 3 `failures_json_unwritable`）；真殺行程的時序不可重現，注入點與殺行程落在同一個「`.tmp` 已寫、未 replace」狀態 |
| T-7 | AC-CI-06e 呼叫序列 | 「同一把 `suite_lock`：lock 取得 < 全套 < linux 腿」 | 序列斷言為 suite, suite, guard_enter, guard_exit 且全程 repo 鎖在（理由見 APD §21.11 E-5）；鎖取得逾時記 `linux=red`（E-6） |
| T-8 | AC-CI-09a 覆蓋率 | SA 報告「有立案者 4/11」 | SA 報告文字與表格不一致（表格列 5 筆座標）；`expected.json` 依表格 5 筆（33ea299d／96ff7665／9dd8293c／9dbd0068／be02a8ed）。另：現行 OIR 帳以 SHA 前 8 碼比對只命中 1 筆（真探針輸出「覆蓋 1 個」），其餘是人工立案座標、不在 OIR——普查「未覆蓋紅」以 OIR 為準 |
| T-9 | §9.0(b) 類別常數 | 「常數只在 classify.py」 | 七值另有一份在 `openitems/ledger.py::CI_CATEGORIES`（套件間不互相 import，OIR 形狀驗證要用）；兩份以 `CF::ClosedCategoryTest::test_oir_ledger_category_set_mirrors_classify` 對照鎖，任一邊增刪改序即紅 |
| T-10 | §9.0(c) OIR 驅動器時間戳 | — | `driver_ci` 事件 `ts` 一律帶 offset（`astimezone()`），與 `ledger.now_iso` 同；`test_platform_neutral_paths::TestNaiveLocalTimestampsAreNotPersisted` 守 |
| T-11 | §9.3 E2E-CI-1 載具 | 真 `autopilot push --branch` | 見 APD §21.11 E-13（沙盒內同一 `pushgate.push`；指令列轉送另有鎖） |
| T-12 | §9.3 E2E-CI-5 | — | WP-LNX 已以 detached worktree 在 be02a8ed 做過一次反事實真跑（受影響 56 檔、`linux=red`、704 秒），但未做 classify 類別對照與真假紅分辨，`autopilot merge --linux-affected` 真跑亦未做 ⇒ RV-AP-CI06 仍屬 QA 待跑，不得以該次記錄入帳；受影響檔廣時 704 秒已逼近 900 秒牆鐘（逾時記 red），當時是 `observe` 預設的另一理由；取樹與平行化修掉後預設已改 `gate`（APD §21.6） |
| T-13 | AC-CI-09b 唯讀斷言 | 「執行前後 OIR 帳與缺陷帳 sha 不變」 | 單元測試改為兩半：行為面＝`--ledger` 副本一字未變；結構面＝探針與 舊普查模組（已刪） 無寫檔原語（逐行判定）。真帳 sha 不變只在 E2E-CI-7 真跑驗——WHY：單元測試以字面讀真帳會被 compat-ci `paths` 覆蓋鎖（`AISDLC_SDD/scripts/tests/test_ci_paths_cover_root_consumers.py`）判為真帳的消費者，要求把 `OpenItems_Event_Ledger.jsonl` 列入兩支 compat-ci 的 `paths`，等於讓每一次例行帳本提交都觸發全套 CI |
| T-14 | §9.3 E2E 探針 | — | 同 APD §21.11 E-14：`ci-e2e-probe.yml` YAML 語法錯（步驟名「: 」未加引號）收尾已修 |
| T-15 | AC-CI-06a～06e 案例 | — | Linux 腿算法案例在拋棄式 repo 內合成 `tools/tests/test_*.py` 路徑（`test_x.py` 等五個名字），被 `test_pre_push_dispatcher.py::TestNamedCarrierFilesActuallyExist` 判為死信；登記進該檔 `_COUNTERFACTUAL_CARRIER_REFS` 並寫明理由（暫存 repo 內的合成檔，不是本樹守門容器；登記帶 stale 自檢） |
| T-16 | §9.3 E2E-CI-5 本機部分 | `MG::RealLinuxLegE2ETest`（真 docker 容器兩支，映像缺席即 skip） | 整類移出 `tools/tests`，真容器驗證歸 `RV-AP-CI06`（realverify `autopilot-ci` 家族，載具由後續工作包實作）。WHY：前提是本機先 `linux-image build` 的映像，GitHub Windows runner 與一般開發機上只能 skip；合入全套因此 S3 紅（skip 分群天花板 `untagged` 2>0、總量 48>47，合法出口只有讓測試真的跑、不准調上限）且 M6 id 集合漂移；`tools/tests` 的 tool-absence 群為 0，依賴 docker 的測試本來就不住這裡。確定性部分照舊由 `MG::LinuxLegTest::test_skip_reasons_never_ok`（`no_image` 等 skip 原因，AC-CI-06b）與 `test_container_argv_shape`（隔離 argv，AC-CI-06d）覆蓋；runtime-skipTest 普查回填 38→37（`tools/lib/skip_tag_policy.py`）；T-15 的合成檔名由五個減為三個（`test_probe_iso.py`／`test_probe_crlf.py` 隨類移除）。原碼座標：標籤 `ci-close-integration-premerge-preserved`（或提交 `6474d226`）的 `tools/tests/test_autopilot_merge.py::RealLinuxLegE2ETest`，含容器內隔離探針，供 RV-AP-CI06 載具移植 |

### 9.9 紅轉綠（REQ-AP-CI-15～17；只追加；2026-12-17；OI-20261217-016）

> 已被 §9.13 取代（母體、狀態、模組與 CLI）；以下僅為歷史紀錄。

**緣起**：掌舵者原話「若已經修復，重新讓他變綠……重新執行讓他再測試一次，若真的有過就會變綠，以後全部如此辦理」。缺口：`ci_wait` 逾時離場後，OIR CI 項由 ci-sweep 以後代綠結案，原本紅的 run 不重跑，GitHub 歷史永遠留紅（實例：macos-compat-ci run 49914159340、49817134417）。

**REQ**

| REQ | 內容 |
|---|---|
| REQ-AP-CI-15 | `python tools/ci_wait.py --heal-red [--since-days N] [--dry-run]`：對 main 上**尚未轉綠**（completed、結論 failure／cancelled／timed_out 等紅、同 workflow＋SHA 沒有較晚的 success run）的紅 run **不分成因類別**一律 `gh run rerun <id> --failed`。容量類（`capacity.judge_run` 判準，不另寫第二套）與重跑配額沿用 `QUEUE_RERUN_MAX`（同 SHA、跨行程，痕跡 `ci_rerun`），到上限不再重跑、列 `exhausted`；其餘類（regression／ratchet／platform／env-missing／unknown）**每個 run 至多重跑 1 次**（跨行程痕跡 `ci_heal_rerun`，不計入容量預算）。`--dry-run` 只分類列出，不發 rerun、不落痕跡。末行 `CI_HEAL_VERDICT=<done｜dry-run> red= rerun= would_rerun= exhausted= still_red= awaiting= failed= unfixed=`；rc 0 正常、1＝有 rerun 指令失敗、3＝讀不到 run 清單（`CI_HEAL_VERDICT=no-runs reason=query_failed`） |
| REQ-AP-CI-16 | 重跑後仍紅的 run（已有 `ci_heal_rerun` 痕跡）再執行時列「重跑後仍紅；修復提交＝<同 workflow 最早的後代綠 sha12>」，沒有後代綠則列「尚未修復」；後代以 `git merge-base --is-ancestor` 判定 |
| REQ-AP-CI-17 | ci-sweep 結案前接線：`ci_wait --once --since-commit` 判綠（rc 0）時，先對**原 SHA** 在各 `--workflow` 上尚未轉綠的紅 run 走同一函式（`heal.heal_rows`，用同一次 `gh run list` 的列，不多打一次查詢），末行追加 `heal=rerun:<run id,…>+fixed_by:<sha12>`；`ci_check.evidence_of` 把它寫進結案證據：`ci green since <sha12>: <w>=<run>@<sha12> rerun=<run id> fixed_by=<sha12>`。無紅 run 時不追加 |

**AC → AT**（座標縮寫：`CC`＝`tools/tests/test_ciwait_capacity.py`，`CW`＝`tools/tests/test_ci_wait.py`）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-CI-15a | 真缺陷類紅 run 發 `gh run rerun <id> --failed` 一次並落 `ci_heal_rerun`；再執行不再重跑，改列「重跑後仍紅；修復提交＝<sha12>」 | `CC::HealRedTest::test_defect_run_is_rerun_once_then_reported_still_red` |
| AC-CI-15b | 無後代綠 ⇒「尚未修復」，`unfixed=1` | `CC::HealRedTest::test_unfixed_red_says_not_yet_fixed` |
| AC-CI-15c | `--dry-run` 不發 rerun、不落痕跡（`would_rerun=1`） | `CC::HealRedTest::test_dry_run_neither_reruns_nor_records` |
| AC-CI-15d | 容量類吃同 SHA `QUEUE_RERUN_MAX`：先重跑一次（`ci_rerun` 計一輪），預算用盡後 `exhausted`、不發 rerun | `CC::HealRedTest::test_capacity_run_shares_the_per_sha_budget` |
| AC-CI-15e | 同 workflow＋SHA 已有較晚 success ⇒ 不在母體；rerun 指令失敗 ⇒ rc 1、不落痕跡；run 清單讀不到 ⇒ rc 3 | `CC::HealRedTest::test_red_with_a_later_green_of_same_sha_is_already_healed`、`test_rerun_failure_is_rc1_and_not_recorded`、`test_unreadable_listing_is_rc3` |
| AC-CI-17a | 末行 `heal=` 仍符合末行正規式；S 紅、後代綠時帶 `heal=fixed_by:<sha12>`；`gh run list` 仍每 workflow 一次 | `CW::SinceCommitDescendantTest::test_red_at_s_but_green_at_a_descendant_closes`、`test_one_gh_run_list_per_workflow_and_fetch_first` |
| AC-CI-17b | `evidence_of` 把 `heal=` 轉成證據字尾 ` rerun=<ids> fixed_by=<sha12>`；沒有 `heal=` 時證據字面不變 | `CC::HealRedTest::test_sweep_evidence_carries_rerun_and_fixed_by` |
| AC-CI-15f | `gh run rerun` argv 字面仍只住 `capacity.py`（`heal.py` 經 `capacity.rerun_failed`） | `CC::RerunSingleHomeTest::test_the_rerun_literal_lives_only_in_capacity` |
| AC-CI-18a | 【REQ-AP-CI-18，OI-20261217-016 CI 閉環接線】`autopilot push` 在 CI 判綠（`ok`）後對 main 呼叫一次 `heal_fn`（實作＝`tools/autopilot.py::_heal_red`，直接呼叫 `ciwait.heal.heal_main_reds`），末行附 `heal=<CI_HEAL_VERDICT 結局字>` | `PS::CiPendingHandoffTest::test_green_push_runs_heal_once_and_tags_line` |
| AC-CI-18b | heal 例外不改 PUSH 結局，末行 `heal=error` | `PS::CiPendingHandoffTest::test_heal_exception_never_changes_push_verdict` |
| AC-CI-18c | CI 非綠（`ci_pending` 等）或推送目標非 main ⇒ 不跑 heal、末行無 `heal=` | `PS::CiPendingHandoffTest::test_heal_skipped_when_ci_not_green_or_not_main` |

**E2E**

| E2E | 載具與步驟 | 斷言 |
|---|---|---|
| E2E-CI-15 | 真 GitHub、真 `gh`：`python tools/ci_wait.py --heal-red --dry-run --since-days 14`（**只讀，不得真的發 rerun**；§9.3 禁用 `gh run rerun` 造資料的限制同樣適用） | 逐 run 列 `[defect｜cloud-capacity]`、動作與「已被後代綠 <sha12> 修復」；末行 `CI_HEAL_VERDICT=dry-run …`、rc 0；`rerun=0`；對該 main 上已知紅 run（含容量類）有分類。2026-12-17 當回合：`red=17 would_rerun=17 failed=0 unfixed=0`（容量類 2 筆：`macos-compat-ci` 49645499322、49665647113） |
| E2E-CI-17 | 沙盒 OIR 帳＋假 `ci_wait` 腳本（沿用 §9.3 E2E-CI-2 的載具）：腳本末行帶 `heal=rerun:7+fixed_by:abc…` | `sweep-ci` 結案證據含 ` rerun=7 fixed_by=abc…`（真 GitHub 的紅轉綠實跑在主控對真紅 run 執行 `--heal-red` 時進行，非本棒） |

**既知取捨**：真缺陷類重跑對舊程式碼多半仍紅（再燒一輪機器），但這是掌舵者明示的取捨——「重跑後仍紅」本身就是「真的沒修好」的證據，且每 run 只此一次；GitHub 的 run 重跑視窗約 30 天，超窗的 `gh run rerun` 會失敗（rc 1、列 `failed`），故 `--since-days` 預設 14。

### 9.10 紅轉綠全路徑斷點補齊（REQ-AP-CI-19～22；只追加；2026-12-17；OI-20261217-029）

> 已被 §9.13 取代（母體、狀態、模組與 CLI）；以下僅為歷史紀錄。

**緣起**：掌舵者原話「Github CI 又遇紅, 之前的CI QA修復架構還是有漏洞…必續維持Github CI全部為綠!」。run 50012001015：容量紅即時兩輪後被判 `exhausted` 永久放棄、3 小時無人碰、掌舵者先發現；重跑後彙總仍紅（剖面鍵取執行機平台）。斷點表＝APD §21.13。

**REQ**

| REQ | 內容 |
|---|---|
| REQ-AP-CI-19 | `tools/lib/ciwait/backoff.py`：即時預算（`QUEUE_RERUN_MAX`）用完的容量類紅 run，依 `SCHEDULE_MINUTES=(15,30,60,120)`（其後每 120）距**該 run 最後一次重跑痕跡**到點即 `gh run rerun --failed`（經 `capacity.rerun_failed`），落 `ci_backoff_rerun{run,attempt,workflow,sha,step,at}`；同 attempt 已退避重跑 ⇒ `awaiting`；自最早痕跡或 run 建立滿 `HORIZON_HOURS=24` ⇒ `escalated`，落一次 `ci_backoff_escalated`、不再重跑。`--heal-red` 末行改為 `CI_HEAL_VERDICT=<done｜dry-run> red= rerun= would_rerun= backoff_rerun= backoff_wait= escalated= still_red= awaiting= failed= unfixed=`（`exhausted=` 退役） |
| REQ-AP-CI-20 | `ci_wait --once`（OIR CI 驅動器每跳）：即時預算用完 ⇒ 走 REQ-AP-CI-19；有新退避重跑或 `awaiting` ⇒ rc 2（pending），末行 `rerun=capacity_backoff×1`（有新重跑時）；全部仍在退避 ⇒ rc 1、`reason=cloud_capacity_backoff category=cloud-capacity`；有升級者 ⇒ `reason=cloud_capacity_exhausted`。真缺陷類不重跑 |
| REQ-AP-CI-21 | `tools/lib/ciwait/mainred.py`：`judge`＝各 workflow 在 branch 上最新 run（createdAt、同刻取 id 大）completed 且結論屬 `census.RED`、自 `updatedAt` 起 ≥ 門檻；門檻出廠 30、`AUTOSDD_CI_RED_MINUTES` 只准 1～30（其餘出聲退回 30）。`WatchProbe`：gh 每 `PROBE_MINUTES=10` 至多一次（快取 `ci_main_red_probe.json`，讀不到也快取），無快取時延 `FIRST_PROBE_SECONDS=120`；`settle()` 才寫閂鎖 `ci_main_red_latch.json`（同 (run, attempt) `RENOTIFY_MINUTES=120`）。`sessionctl watch`：`ORDER` 在 `quota` 後插 `ci_red`、`DISPOSAL["ci_red"]` 指向 `--heal-red`、`decide(..., ci_red=)`、`run(..., ci_red_fn=)`、`cli` 接 `WatchProbe`。`ci_wait --main-red` 末行 `CI_MAIN_RED_VERDICT=<ok｜red｜unknown> …`，讀不到 rc 3 |
| REQ-AP-CI-22 | 分片紀錄 `shard-<i>-of-<N>.json` 增 `platform`（`sys.platform`）；`merge_records` 回傳的合併結果帶 `platform`，缺欄位或各片不一致 ⇒ problem；`run_root_unittests.skip_census_profile(platform=None)`／`report_skip_census(..., platform=None)`；`shard_census` 傳紀錄平台，彙總機 Windows 性與分片不同 ⇒ problem（rc 1） |

**AC → AT**（`CC`＝`tools/tests/test_ciwait_capacity.py`、`SS`＝`tools/tests/test_suite_shard.py`、`CW`＝`tools/tests/test_ctxthreshold_watch.py`、`SW`＝`tools/tests/test_sessionctl_watch.py`）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-CI-19a | 退避表 15→30→60→120→120、距該 run 最後一次重跑起算 | `CC::BackoffPlanTest::test_schedule_counts_from_the_last_rerun_of_that_run` |
| AC-CI-19b | 同 attempt 已退避重跑 ⇒ awaiting；滿 24h ⇒ escalated | `CC::BackoffPlanTest::test_same_attempt_already_backoff_rerun_is_awaiting`、`test_escalates_after_24_hours_from_the_first_trace` |
| AC-CI-19c | heal 到點重跑落 `ci_backoff_rerun`（step 1），GitHub 未翻前不重發 | `CC::HealBackoffTest::test_due_run_is_rerun_with_a_trace_then_awaits_github` |
| AC-CI-19d | 未到點 ⇒ `backoff_wait=1`、印下一次到點 | `CC::HealBackoffTest::test_not_yet_due_waits_and_says_when`；`CC::HealRedTest::test_capacity_run_shares_the_per_sha_budget`（修前斷言 `exhausted=1`） |
| AC-CI-19e | 逾 24h ⇒ `escalated=1`、人工清單、升級痕跡只一筆 | `CC::HealBackoffTest::test_over_24_hours_escalates_once_and_stops_rerunning` |
| AC-CI-19f | dry-run 不重跑不落痕跡 | `CC::HealBackoffTest::test_dry_run_reports_would_rerun_without_trace` |
| AC-CI-20a | once 到點 ⇒ rc 2、`rerun=capacity_backoff×1`、痕跡 | `CC::OnceBackoffTest::test_due_backoff_reruns_and_is_pending` |
| AC-CI-20b | once 退避中 ⇒ rc 1、`reason=cloud_capacity_backoff category=cloud-capacity`（修前 `cloud_capacity_exhausted`） | `CC::OnceBackoffTest::test_waiting_backoff_is_red_with_the_backoff_reason`、`CC::RerunBudgetSharedTest::test_three_independent_processes_share_one_budget_of_two` |
| AC-CI-21a | 只看各 workflow 最新 run；進行中不算 | `CC::MainRedJudgeTest::test_only_the_latest_run_of_each_workflow_counts` |
| AC-CI-21b | 門檻含等號、由 updatedAt 起算 | `CC::MainRedJudgeTest::test_threshold_is_inclusive_and_measured_from_updated_at` |
| AC-CI-21c | 門檻 env 只准下修 | `CC::MainRedJudgeTest::test_env_threshold_may_only_be_lowered` |
| AC-CI-21d | 無快取起手不打網路；10 分共用快取；settle 才閂鎖；120 分後再叫 | `CC::MainRedProbeTest::test_first_probe_waits_without_cache_then_fires_and_latches_after_settle` |
| AC-CI-21e | gh 讀不到＝不判且快取 | `CC::MainRedProbeTest::test_unreadable_gh_is_no_verdict_and_is_cached` |
| AC-CI-21f | `--main-red` 同一判準、rc 0／3 | `CC::MainRedProbeTest::test_cli_main_reports_the_same_judgement` |
| AC-CI-21g | `ORDER` 釘選含 `ci_red` | `CW::EventOrderTest::test_at_ct_26_order_is_pinned`、`SW` 同名釘選 |
| AC-CI-21h | quota ＞ ci_red ＞ 代理事件；處置指向 `--heal-red` | `CW::EventOrderTest::test_ci_red_comes_after_quota_and_before_agent_events` |
| AC-CI-22a | 紀錄缺／不一致 platform ⇒ problem；一致帶出 | `SS::MergeRecordsTest::test_platform_is_read_from_the_records_and_must_be_present_and_uniform` |
| AC-CI-22b | `record` 寫 platform | `SS::MergeRecordsTest::test_record_writes_the_platform_the_shard_ran_on` |
| AC-CI-22c | 彙總在別的 OS 仍用分片平台鍵（突變：拿掉傳遞 ⇒ `tools/tests@win32 != tools/tests@darwin`）；Windows 性不同 ⇒ rc 1；三條 workflow 彙總與分片 Windows 性相同 | `SS::CensusMainEndToEndTest::test_census_on_another_os_uses_the_shard_platform_profile_key`、`test_windows_ness_mismatch_between_shards_and_census_fails`、`SS::*CensusJobCollectionConditionsTest::test_census_runner_has_the_same_windows_ness_as_the_shard_runner` |

**E2E**

| E2E | 載具與步驟 | 斷言 |
|---|---|---|
| E2E-CI-19 | 真 `tools/ci_wait.py --heal-red` 行程，gh 由 sitecustomize 重放（容量取消形態），痕跡目錄預種即時兩輪（20 分前）；**不得對真 GitHub 發 rerun** | 發一次 `gh run rerun <id> --failed`、痕跡多一列 `ci_backoff_rerun step=1`、末行 `backoff_rerun=1`；同條件再跑 ⇒ `awaiting=1`、不重發。RealVerify 案 RV-AP-CI19（家族 autopilot-ci） |
| E2E-CI-20 | 真 `tools/ci_wait.py --once --since-commit` 行程同上載具 | rc 2、`rerun=capacity_backoff×1`；預種 5 分前 ⇒ rc 1 `reason=cloud_capacity_backoff`。RV-AP-CI20 |
| E2E-CI-21 | 真 `tools/sessionctl.py watch` 行程、真 `WatchProbe`，gh 由 sitecustomize 重放（run 50012001015 形狀、40 分前結束），痕跡目錄有過期探針快取 | `WATCH_VERDICT=ci_red`、明細含 run 與 attempt、處置含 `--heal-red`、閂鎖寫入；gh 只被呼叫一次。座標 `SW::CiRedCliTest::test_cli_wakes_on_main_red_once_per_attempt`（真行程，本棒不另立 RV 案） |

**既知取捨**：退避期間（最長 24h）main 紅仍可能存在，但每 120 分 `ci_red` 叫醒主控一次，不再靜默；退避只套容量類，真缺陷重跑仍只一次（重跑舊碼多半仍紅，持續重跑會掩蓋回歸）。
### 9.11 紅燈防範完整架構（REQ-AP-CI-23～27；只追加；2026-12-18；OI-20261218-005／OI-20261217-031／OI-20261218-001）

> 已被 §9.13 取代（母體、狀態、模組與 CLI）；以下僅為歷史紀錄。

**緣起**：掌舵者原話「請全面檢討Github CI遇紅燈的修復流程, 不要讓紅燈都沒人去檢討與修復, 請設計出完整程式架構防範!」。main 三紅（c6aade97、63cb10b1、11755c0b 的 macos-compat-ci）、63cb10b1 agentconsole-ci 偶發無人登記、14 天普查 `uncovered=2 cloud-capacity=0`。生命週期表＝APD §21.14。

**REQ**

| REQ | 內容 |
|---|---|
| REQ-AP-CI-23 | `tools/lib/autopilot/cipreflight.py`：`SURFACE`（`.github/workflows/**`、`tools/shard_census.py`、`tools/lib/suite_shard.py`、`tools/lib/skip_profile_key.py`、`tools/run_root_unittests.py`〔僅差異行／hunk 脈絡命中 `shard|census|profile|sys.platform`〕）命中 ⇒ merge 步驟 5.7（Linux 腿之後、ff 之前）推 `ci-preflight/<sha12>`，以 `ci_wait --commit <tip> --workflow <受影響 name>…` 等綠；`state∈{skip,green,red,capacity,error}`，red／capacity／error ⇒ `MERGE_VERDICT=red legs=ci_preflight`；容量紅以 `--once` 退避，總時限 `HORIZON_MIN=240`；結束一律刪暫存分支。受影響 workflow 的 `on.push.branches` 須含 `ci-preflight/**`，否則 `error reason=workflow_not_preflightable` |
| REQ-AP-CI-24 | `tools/lib/ciwait/redaudit.py`：`audit` 純函式（負責狀態：`fixed_by`／`in_progress`〔後代或同 SHA 較晚 run〕／`superseded`／`backoff`〔即時、退避或 `ci_reroute_dispatch` 痕跡 ≤ `BACKOFF_FRESH_MIN` 且未升級〕／`oir_ci`〔未結且非 undriven〕／`oir_work`／`fix_branch`）；`ci_wait --red-audit [--since-days N] [--oi-root DIR]` 末行 `CI_RED_AUDIT=<ok｜orphan｜unknown> n=<無主數> red=<紅數>[ oir=unreadable]`，rc 0／1／3；快取 `ci_red_audit.json`（痕跡目錄）由 `--red-audit` 與 watch 探針（真 gh 時）刷新；`gate_reason(now)` 只讀 ≤ `GATE_FRESH_MIN=60` 分的快取 |
| REQ-AP-CI-25 | `tools/lib/ciwait/reroute.py`：`ROUTES={"macos-compat-ci": (macos-compat-ci.yml, macos_runner, macos-15-intel)}`；`capacity_streak`（GitHub 事實逐 attempt）≥ `REROUTE_AFTER=QUEUE_RERUN_MAX` 且 SHA＝分支頂端（`gh api …/branches/<b>`；`<b>`＝該 run 的 `headBranch`，含 `ci-preflight/*`）⇒ `gh workflow run <檔> --ref <b> -f <輸入>=<標籤>`，落 `ci_reroute_dispatch{run,attempt,workflow,sha,label,at}`；同 (SHA, workflow) 一次。heal 即時路徑與 `backoff.act` 到點時呼叫；`CI_HEAL_VERDICT` 增 `reroute=`；`once` 視 `reroute-dispatch` 為 pending。workflow：`workflow_dispatch.inputs.macos_runner`（choice：macos-latest／macos-15-intel，預設 macos-latest），`macos-smoke`／`macos-unittests` 的 `runs-on: ${{inputs.macos_runner||'macos-latest'}}`，nightly-full／alert 只在 `inputs.macos_runner == 'macos-latest'` 的 dispatch 跑 |
| REQ-AP-CI-26 | `tools/lib/ciwait/flaky.py`：`candidates`（success 且 attempt>1、未判過）→ `judge`（往回最近非綠 attempt：讀不到＝None；容量＝`capacity`；只有取消＝`clean`；否則 `flaky`＋該 attempt job log〔`ghio.fetch_attempt_job_log`＝GET `actions/jobs/<id>/logs`〕抽名）→ `register`（每名至多 `MAX_ITEMS_PER_RUN=3` 項，OIR 未結項標題未涵蓋才經 `openitems.py open --kind work --source <本 TCS> --scope ci --by driver:ci-flaky` 立案；全部成立或已涵蓋才落 `ci_flaky` 痕跡）。`failure_patterns.GRADLE_FAILED` 認 `<Class> > <method>() FAILED` ⇒ `<Class>.<method>`。`CI_HEAL_VERDICT` 增 `flaky=` |
| REQ-AP-CI-27 | `failures.classify_reds(bad, run)`：先以 `capacity.judge_run` 認容量取消，再 `collect(..., capacity_runs=)`；舊普查探針（已刪）改用它 |
| REQ-AP-CI-28 | 無人窗口自癒（QA P2-3）：`tools/lib/ciwait/sweep.py` `sweep_main`＝`heal-red`＋無主紅稽核（快取新於 `--min-interval-min`＝10 分即略過）；`ci_wait --sweep` 末行 `CI_RED_SWEEP=<ok｜orphan｜unknown｜skipped>`、rc 恆 0；載具＝OIR 驅動器 CI 跳（`openitems/driver_ci.run_hop` → `ci_check.sweep`，旁路、90 秒上限、假 `ci_script` 不掃）。**前提**：只在有未結 OIR CI 項且驅動器在跑時有效；完全沒有 CI 項時仍靠 watch／收尾閘（見 APD §21.14 ⑭） |
| REQ-AP-CI-24（補強） | `in_progress` 限 run 建立 ≤ `IN_PROGRESS_MAX_MIN`＝360 分；`oir_work` 須 `oirview.work_owned`（claim 在 `CLAIM_TTL_MIN` 內或立案 < `WORK_FRESH_HOURS`＝48 小時）；`--red-audit` 撈滿 `RUN_LIMIT`＝1000 或遠端殘留 `ci-preflight/*` 時輸出 `WARN` 行（不改判決） |

**AC → AT**（`RA`＝`tools/tests/test_ciwait_redaudit.py`、`PF`＝`tools/tests/test_autopilot_cipreflight.py`、`GA`＝`tools/tests/test_gha_action_versions.py`）

| AC | 判準 | AT 座標 |
|---|---|---|
| AC-CI-23a | 結構面表必備五列且各有 WHY；runner 檔只在剖面／分片 hunk 命中 | `PF::SurfaceLockTest` 兩條 |
| AC-CI-23b | 全部 main push workflow 也被 `ci-preflight/**` 觸發；只認 main 者報 blind | `PF::WorkflowBranchLockTest` 兩條 |
| AC-CI-23c | 無結構變更不推；綠 ⇒ 推暫存分支、等受影響 workflow、刪分支；紅擋並附明細；容量退避後綠或逾時擋；推送失敗／不可預跑＝error | `PF::RunTest` 五條 |
| AC-CI-24a | 今天三紅無負責狀態 ⇒ orphan n=3；頂端新鮮退避 ⇒ 鏈上 superseded | `RA::AuditOwnerTest::test_today_three_reds_without_any_owner_are_all_orphans`、`test_fresh_backoff_on_tip_owns_whole_superseded_chain` |
| AC-CI-24b | 退避停擺／升級不算；改道痕跡算；同 SHA dispatch run＝in_progress；undriven OIR CI 項不算；work 項／修復分支／後代綠算；OIR 讀不到標 unreadable | `RA::AuditOwnerTest` 其餘六條 |
| AC-CI-24c | 未覆蓋 SHA 2aee1552 在其紅窗內被判無主（時間重放） | `RA::AuditOwnerTest::test_replay_uncovered_2aee1552_is_caught_during_its_red_window` |
| AC-CI-24d | 收尾閘只信 ≤60 分快取 | `RA::AuditCacheGateTest::test_gate_reason_reads_fresh_cache_only` |
| AC-CI-24e | 卡 queued 的後代 run 不算進行中；舊且無 claim 的 work 項不算有主（claim／寬限內才算）；3c7a89b9 棘輪型紅時間重放 | `RA::AuditOwnerTest::test_stuck_queued_descendant_run_is_not_an_owner`、`test_old_unclaimed_work_item_is_not_an_owner`、`test_replay_ratchet_red_3c7a89b9_is_caught_during_its_red_window` |
| AC-CI-24f | 撈滿視窗／殘留預跑分支只警示；前綴與推送端同源 | `RA::AuditWarningTest` 三條 |
| AC-CI-24g | Stop hook 獨立行程可 import 並讀快取、壞快取 fail-open；套用後 import 必在 try/except 內 | `RA::HookProcessTest` 兩條 |
| AC-CI-28a | `--sweep`：快取新鮮略過（零 gh）、過期則 heal＋稽核並刷新快取；驅動器 CI 跳順帶掃、旁路不破壞判決、假腳本不掃 | `RA::SweepTest`、`tools/tests/test_openitems_drive.py::CiPendingNotCountedTest::test_hop_runs_unattended_sweep_only_with_real_script`、`test_sweep_is_side_channel_and_never_breaks_the_hop` |
| AC-CI-25a | 連續 2 個 attempt 容量取消的頂端 SHA dispatch Intel 一次；短連續／非頂端／他 workflow 不改道；dry-run／dispatch 失敗不落痕跡；backoff 到點先改道 | `RA::RerouteTest` 四條 |
| AC-CI-25b | workflow 輸入選項含改道標籤、兩個 macOS job 讀輸入、彙總留 ubuntu、週檢不被改道觸發；可解運算式的取值面全在白名單 | `RA::RerouteWorkflowLockTest` 兩條、`GA::TestRunnerLabelWhitelist::test_resolvable_input_runner_values_are_whitelisted`、`test_input_runner_expr_resolver_rejects_other_shapes`、`test_no_unresolvable_matrix_runner_sneaks_in` |
| AC-CI-26a | Gradle 名可抽；首次立 work 項、同 run 不重判；已涵蓋不重開；立案失敗／OIR 讀不到不落痕跡 | `RA::FlakyTest` 前四條 |
| AC-CI-26b | 容量取消翻綠、只有取消者非偶發；`CI_HEAL_VERDICT` 帶 `reroute=`／`flaky=` | `RA::FlakyTest::test_capacity_or_cancel_only_first_attempt_is_not_flaky`、`RA::HealVerdictTest` |
| AC-CI-27a | 容量取消分類為 cloud-capacity（修前 unknown）；普查計數 | `RA::CensusCapacityTest` 兩條 |

**E2E**（RealVerify 家族 autopilot-ci；載具檔 `tools/lib/realverify/cases/autopilot_ci_redguard.py`；gh 一律 sitecustomize 依 JSON 規格回放，**不對真 GitHub 寫入**）

| E2E | 載具與步驟 | 斷言 |
|---|---|---|
| E2E-CI-23 | 真 git（本機 bare origin）＋真 `cipreflight.run`＋真 `ci_wait.py` 子行程；workflow 變更提交 | 綠 ⇒ `state=green`、`branch=ci-preflight/<sha12>`、受影響＝demo-ci、暫存分支已刪；同提交紅 ⇒ `state=red`。RV-AP-CI23 |
| E2E-CI-24 | 真 `ci_wait.py --red-audit --oi-root <沙盒>`，三紅祖先鏈 | rc 1 `CI_RED_AUDIT=orphan n=3`、快取列 3 支；頂端預種新鮮退避 ⇒ rc 0 `ok n=0`、輸出含 `superseded:`。RV-AP-CI24 |
| E2E-CI-25 | 真 `ci_wait.py --heal-red`，頂端 macOS run 兩 attempt 容量取消（workflow 還是舊版、重跑不換機器的提交；最近一次已在 Intel 的直接重跑、不另派，PRD v2.1.55） | 一次 `gh workflow run macos-compat-ci.yml --ref main -f macos_runner=macos-15-intel`、無 rerun、`ci_reroute_dispatch` 痕跡、末行 `reroute=1`；再跑不重發。RV-AP-CI25 |
| E2E-CI-26 | 真 `ci_wait.py --heal-red --oi-root <沙盒>`＋真 `openitems.py`，agentconsole-ci attempt 1 Gradle 紅、attempt 2 綠 | 末行 `flaky=1`、沙盒 OIR 帳一筆 work 項含測試名；再跑 `flaky=0`、不重複立案。RV-AP-CI26 |

**既知取捨**：預跑閘把 CI 結構變更的合入時間拉長到 GitHub 一輪（macOS 40～70 分，容量紅最長 240 分）——只對結構面差異收這個成本；`workflow_dispatch` 只能指 ref，故改道只做分支頂端，舊紅交給後代（稽核 `superseded`）；`backoff` 有主判準依賴本機痕跡，換機後首輪會判無主直到該機跑一次 `--heal-red`（寧可多叫，不可漏）。
### 9.12 紅燈守護上雲（REQ-AP-CI-29～32；只追加；2026-12-22；APD §21.15）

> 已被 §9.13 取代（母體、狀態、模組與 CLI）；以下僅為歷史紀錄。

| REQ | 內容 | AC（`CG`＝`tools/tests/test_ciwait_cloudguard.py`） |
|---|---|---|
| REQ-AP-CI-29 | `ci_wait --cloud-guard [--dry-run]`：不讀本機痕跡與 OIR 帳，由 GitHub 事實推導後沿用 `heal`／`redaudit`；排程型容量紅照樣重跑；每 workflow 每趟至多一支、忙碌不重跑 | AC-CI-29a：`CG::CloudGuardTest`、`CG::FactsTest` |
| REQ-AP-CI-30 | 單一追蹤 Issue：無主紅才開；同一事實不寫；全轉綠關閉並附綠 run；再紅重開同一張；重跑在途不關 | AC-CI-30a（開／靜默）、AC-CI-30b（關／重開）：`CG::CloudGuardTest` |
| REQ-AP-CI-31 | 紅燈不讓守護紅（rc 0）；讀寫 GitHub 失敗 rc 3、末行 `CI_CLOUD_GUARD=unknown`；workflow 清單涵蓋全部會在 main 產生 run 的 workflow | AC-CI-31a：`CG::CloudGuardTest`、`CG::GuardWorkflowLockTest` |
| REQ-AP-CI-32 | SessionStart 燈號（無主紅／無／快取過期或缺＋背景 `--sweep`）；守護 6 小時無成功出聲；非真實 session 不出聲、不起子行程；稽核窗撈滿按紅結論補撈 | AC-CI-32a：`CG::BriefTest`、`CG::WindowFetchTest`、`CG::InProgressBoundaryTest` |
| REQ-AP-CI-33 | 轉綠判準單一（`greenproof`）：非容量紅要同事件類別且同名 job success；母體只收本 repo 可觸發事件；關 Issue 要逐支綠證據；沒發出重跑者不算處理中；偶發在 Issue 留言 | AC-CI-33a：`CG::ReviewRegressionTest`、`CG::LocalUsesGitHubFactsTest` |

| E2E（載具 `autopilot_ci_redguard.py`，真 `ci_wait.py` 子行程、gh 假後端） | 斷言 |
|---|---|
| E2E-CI-27（RV-AP-CI27） | 排程型容量紅：一次 `gh run rerun`、不開 Issue、不寫本機痕跡、rc 0 |
| E2E-CI-28（RV-AP-CI28） | 真缺陷紅開一張 Issue；再跑零寫入；轉綠關同一張 |
| E2E-CI-29（RV-AP-CI29） | `gh run list` 讀不到：rc 3、`unknown`、零寫入 |

**事件驅動增補（2026-12-23；APD §21.15）**

| REQ | 內容 | AC（`CG`＝`tools/tests/test_ciwait_cloudguard.py`） |
|---|---|---|
| REQ-AP-CI-34 | 成功事件也推進（`if` 只擋 skipped 與 fork）；觸發是成功且無開著 Issue、無未證明紅、無在途重跑 ⇒ 快速結束、不稽核 | AC-CI-34a：`CG::EventDrivenTest`、`CG::GuardWorkflowLockTest` |
| REQ-AP-CI-35 | 有在途重跑／退避等待 ⇒ 寫 `next_wait_sec`／`relay_hop`；`relay` job 睡後 `gh workflow run`；段長、鏈長、紅齡三重上限 | AC-CI-35a：`CG::RelayTest`、`CG::GuardWorkflowLockTest`（2026-12-30 整列作廢，見 AC-CI-49c） |
| REQ-AP-CI-36 | 未證明修復的紅自建立起滿 2 小時一定有 Issue（不論 owner）；建立／重開／新無主紅 assign repo owner | AC-CI-36a：`CG::EventDrivenTest` |
| REQ-AP-CI-37 | 排程最後成功逾 24 小時（含從未）⇒ 燈號與 `--red-audit` 提示，不改判決 | AC-CI-37a：`CG::ScheduleHealthTest` |
| REQ-AP-CI-38 | `--sweep` 對無主 schedule／dispatch 真缺陷紅立 OIR work 項（冪等）；`push --no-wait` 仍立 pending CI 項 | AC-CI-38a：`CG::OrphanWorkTest`、`tools/tests/test_autopilot_push.py::NoWaitTracksCiTest` |
| REQ-AP-CI-39 | 手動 dispatch 依 job labels 辨識改道；workflow 觸發要件有測試鎖（排程每小時、`types`、`branches`、`if` 真值表） | AC-CI-39a：`CG::FactsTest`、`CG::GuardWorkflowLockTest` |

### 9.13 CI 非綠看板（REQ-AP-CI-40～52；取代 REQ-AP-CI-15～39 之母體與狀態條文；APD §21.12）

§9.9～§9.12 原文保留作歷史；其中凡與本節衝突者以本節為準（見 (e) 取代表）。`ci_wait --commit`／`--once` 契約（§9.0）不變。

#### (a) 凍結介面（整合前任何包不得改；要改回 SD）

下列程式碼由主控原樣落為 `tools/lib/ciwait/model.py` 後才派 P1～P3；該檔只有型別與常數。

```python
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

NONGREEN = ("failure", "cancelled", "skipped", "timed_out", "startup_failure",
            "action_required", "neutral", "stale")
#: 預跑暫存分支前綴（等待端＝第一線、看板守護＝後備）。
PREFLIGHT_PREFIX = "ci-preflight/"


class ReadError(RuntimeError):
    """GitHub／git 讀取失敗或不完整；呼叫端一律轉 trust=unknown。"""


class State(StrEnum):
    TRIAGE = "triage"
    RERUN = "rerun"
    FIXING = "fixing"
    BLOCKED = "blocked"
    FIXED = "fixed"
    ARCHIVED = "archived"


TERMINAL = frozenset({State.FIXED, State.ARCHIVED})


@dataclass(frozen=True)
class RunFact:
    id: int
    attempt: int
    workflow: str
    path: str
    event: str
    branch: str
    sha: str
    status: str
    conclusion: str
    created_at: datetime
    updated_at: datetime
    url: str = ""


@dataclass(frozen=True)
class FixProof:
    sha: str
    run_id: int
    jobs: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    collected: bool = False
    category: str = "unknown"   # CATEGORIES 除 regression ∪ {superseded, cancelled, time-gate, timeout}
    failed_jobs: tuple[str, ...] = ()
    failed_steps: tuple[str, ...] = ()
    failed_tests: tuple[str, ...] = ()
    log_tail: str = ""
    log_expired: bool = False
    extract_failed: bool = False
    fix: FixProof | None = None
    group: str = ""             # 成因群鍵
    verdict: str = ""           # "" | "rooted" | "bypassed" | "open"
    issue: int = 0              # 缺陷群 Issue 編號；0＝尚未立
    capacity_streak: int = 0
    branch_tip: bool = False
    on_main: bool = False       # 已查明紅提交在 main 上
    never_landed: bool = False  # 紅提交從未進 main 且分支／PR 已收掉
    seen_green: str = ""        # 修復證明已查到哪一支 main 綠（完成時刻）
    rerun_errors: int = 0       # 這個 attempt 上重跑／改道被拒次數
    last_error: str = ""
    attempt: int = 0            # 本份證據取自哪個 attempt（與 run 不同＝未取證）
    verdict_fix: str = ""       # rooted 記下的修復提交
    verdict_at: str = ""        # rooted 的判定時刻
    verdict_proof: str = ""     # rooted 驗過的測試證據
    covered: bool = False       # 建立於判定前且不含修復提交（才可封存）
    recurred: bool = False      # 根治判定後復發
    repeated: bool = False      # 同成因在 2 支以上從未進 main 的提交上出現
    legacy_guard: bool = False  # 舊版守護的紅


@dataclass(frozen=True)
class Policy:
    rerun_window_days: int = 30
    max_attempts: int = 50
    must_rerun_by_days: int = 25
    triage_hours: int = 2
    term_hours: int = 72
    backoff_minutes: tuple[int, ...] = (15, 30, 60, 120, 720)   # 末值重複使用
    reroute_after: int = 2
    macos_workflows: tuple[str, ...] = ("macos-compat-ci",)
    excuse_cutoff: datetime = datetime(2026, 12, 26, tzinfo=UTC)   # 早於此的舊守護取消／探針算 legacy
    delete_ephemeral: bool = False   # 刪除 GitHub run 紀錄須掌舵者開啟（REQ-AP-CI-45）


@dataclass(frozen=True)
class Item:
    run: RunFact
    state: State
    owner: str                  # "guard"｜"master"｜"helmsman"｜"issue#<n>"｜""（僅終態）
    action: str                 # ""｜"rerun_failed"｜"rerun_all"｜"reroute"｜"open_group"
    reason: str                 # 人讀；代號 never_landed｜timeout｜needs_verdict
    first_seen: datetime
    due: datetime | None
    triage_due: datetime
    term_due: datetime
    backlog: bool = False
    evidence: Evidence = field(default_factory=Evidence)


@dataclass(frozen=True)
class Trust:
    ok: bool
    reason: str = ""
    github: tuple[tuple[str, int], ...] = ()   # (結論, total_count)
    listed: tuple[tuple[str, int], ...] = ()


@dataclass
class Board:
    generated_at: datetime
    trust: Trust
    items: list[Item]
    in_flight: list[int] = field(default_factory=list)
    resolved: list[dict] = field(default_factory=list)   # {id, attempt, how: green|deleted, at}
    signals: list[dict] = field(default_factory=list)    # {key, run, at}
    quiet_flaky: int = 0   # 14 天沒再犯、Issue 仍開的偶發群數
    rebuilt_at: str = ""   # 看板分支不見後重建的時刻
    total: int = 0         # 這份清單時 GitHub 的 run 總數
    full_at: str = ""      # 最近一次全量讀清單的時刻
    proof_at: str = ""     # 最近一輪舊紅修復證明比對的時刻（至多每小時一輪）
    sent: list[int] = field(default_factory=list)    # 上一趟發過重跑的 run
    notes: list[str] = field(default_factory=list)   # 缺陷群 Issue 操作失敗
    tip_jobs: str = ""     # main 最新提交 job 層略過／取消那一行
    missed_since: str = ""  # 自何時起每趟都因暫時讀不到 GitHub 而沒更新完
    missed_why: str = ""
    hidden_seen: list[str] = field(default_factory=list)   # 查過 job 層的綠 run（id.attempt）
    hidden_pending: int = 0 # 還沒查過的支數
```

模組簽名（`Runner` 沿用 `ghio.Runner`）：

```python
# population.py
def list_runs(run: Runner) -> list[RunFact]                      # 未過濾分頁；任一頁失敗 raise ReadError
def nongreen(runs: list[RunFact]) -> list[RunFact]
def count_by_conclusion(run: Runner) -> dict[str, int]           # NONGREEN 逐一；≥2500 按月分窗
def total_runs(run: Runner) -> int
def reconcile(runs, counts, total: int | None) -> Trust          # None＝增量，不比總數
def fetch(run: Runner) -> tuple[list[RunFact], Trust]            # 不一致整輪重取一次
def fetch_recent(run, known, reread, since) -> tuple[list, Trust, int] | None  # None＝改全量
def one_run(rid: int, run: Runner) -> RunFact | None             # None＝明確 404
# decide.py
def decide(run: RunFact, ev: Evidence, policy: Policy, prior: Item | None, now: datetime) -> Item
def overdue(item: Item, now: datetime) -> bool
def rerunnable(run: RunFact, policy: Policy, now: datetime) -> bool
# evidence.py
def collect(fact: RunFact, runs: list[RunFact], prior: Evidence | None, *, run: Runner) -> Evidence
def group_key(workflow: str, ev: Evidence) -> str
def signals(runs, prior, *, run, now, failed: list[str] | None = None) -> list[dict]   # 逐筆容錯
def refresh(fact, runs, ev, *, run) -> Evidence                  # 只重查修復證明
def landing(fact, ev, branches, pr_heads, *, run) -> Evidence    # never_landed
# population.py
def live_refs(run: Runner) -> tuple[set[str], set[str]]          # 現存分支、開啟中 PR 來源分支
# actuate.py
def schedule(items, runs, now, *, self_id=0, skip=frozenset(), taken=frozenset()) -> list[Item]   # 回本趟可執行者
def preflight_retry(row, *, run, now, say) -> bool               # 預跑等待端第一線重跑／改派
def priority(fact: RunFact, main_tip: str) -> int                # 0 預跑｜1 main 最新｜2 其他｜3 舊紅重跑
def execute(items, *, run, dry_run, errors: dict[int, str] | None = None) -> list[tuple[int, bool]]
# groups.py（`actuate` 轉出同名）
def sync_groups(items, *, run, dry_run, problems=None) -> dict[str, tuple[int, str]]  # 就地標 covered／recurred
def set_verdict(issue, verdict, proof, *, members, run, now=None) -> tuple[int, str]
# quota.py：Meter（開趟剩餘額度、保留 SAVE_RESERVE 給看板寫入）、write_reserve、wait_for_reset、throttled
# listing.py：read（全量或增量、清單可信度）、tip_jobs、minimum_quota
# settle.py：retire_unlanded、settled_on_main；backlog.py：缺陷群 ↔ 積壓項（local.dispatch 用）
# board.py
def to_json(board: Board) -> str
def from_json(text: str) -> Board
def load(run: Runner) -> Board | None                            # None＝分支或檔不存在；讀失敗 raise ReadError
def save(board: Board, run: Runner) -> bool                      # False＝快進被拒
def summary_line(board: Board, now: datetime) -> str
def render_issue(board: Board, now: datetime) -> str
def sync_issue(board: Board, *, run: Runner, now: datetime) -> bool
# local.py
def check(run: Runner, now: datetime) -> tuple[int, str]         # 獨立 total_count 比看板；rc 0｜1｜3
def brief_line(*, now: float | None = None) -> str
def gate_reason(now: float, fresh_min: float = 60, *, remember: bool = True) -> str   # 轉呼叫 stopgate
def dispatch(board: Board, *, root: Path, run: Runner, now: datetime, deps: repair.Deps | None = None) -> list[str]
# tick.py（整合棒）
def tick(*, run: Runner, now: datetime, dry_run: bool, budget: int) -> int
```

判定與執行的固定數值（住處＝各常數；改要改這裡）：非容量暫時性成因重跑超過 3 次仍紅轉 FIXING（`decide.MAX_RERUNS`）；預跑分支守護寬限 30 分（`decide.PREFLIGHT_GRACE`）、等待端 14 分（`actuate.PREFLIGHT_WAIT`）；沒做完的事由下一趟排程或本機補一趟接手（APD §21.12 十二）；重跑在途列的到期時刻＝15 分（`decide.RECHECK`，只寫在看板上、沒有人睡著等它）；取證牆鐘 20 分、每 50 筆存一次（`tick.EVIDENCE_WALL_SEC`、`CHECKPOINT_EVERY`）。同一 attempt 的重跑被 GitHub 拒絕 3 次即歸群轉 FIXING（`decide.MAX_REJECTS`；額度擋下的不算）。看板寫入永遠保留最後 20 次額度（`quota.SAVE_RESERVE`）；剩餘額度少於固定開銷加依待辦量的寫入預留 ⇒ 整趟不做、rc 0、印 `CI_BOARD_SKIP=quota`，下一趟再做。清單平時只讀最近 3 頁加看板存量，逐結論計數不等、有未取證舊項、有更舊的 run 要整筆取證或比修復證明、或距上次全量滿 24 小時（`listing.FULL_EVERY`）讀全量；舊紅的修復證明比對至多每 1 小時一輪（`listing.OLDER_EVERY`、看板欄 `proof_at`），未到點不為它讀全量、也不重查；開趟額度下限在可能讀全量時計入整份清單頁；守護趟清單裡沒有本次 `GITHUB_RUN_ID`、⇒ `unknown` rc 3 且不更新看板；看板上的 run 不在清單裡就逐支查（不看比例；一趟至多 50、`listing.GONE_CHECKS`、不扣取證預算）：查得到或清單空 ⇒ 同樣處置；404 記 `deleted`；沒查到的留在看板。總數比上一版少超過 5%（`listing.SHRINK_LIMIT`）且對帳不符亦同樣處置。

(b) 末行：`CI_BOARD=<ok|unknown> nongreen=<n> failure=<n> cancelled=<n> skipped=<n> other=<n> triage=<n> rerun=<n> fixing=<n> blocked=<n> fixed=<n> archived=<n> in_flight=<n> overdue=<n> backlog=<n> needs_verdict=<群> to_fix=<群> flaky=<群> oldest=<run id|none> at=<ISO>`；本趟沒更新完時另帶 `missed_since=<ISO>`；`unknown` 時另帶 `reason=`。`--board` 在這一行之前另印「main 最新提交 job 層：略過 N、取消 M[，另有 K 項還在跑]（sha12）」（固定 Issue 同有）。提交與勾選清單每趟直接問 GitHub（GraphQL `ref(refs/heads/main)` 的 `statusCheckRollup` 分狀態計數，1 次呼叫；即提交頁那份清單，同名重跑只算最新；不從 run 清單猜、不用 REST `check-runs`——守護自己的排程 job 會掛在同一提交上灌到數百筆）；清單為空寫「還沒有任何檢查」，額度不足或讀不到寫「未讀」，不寫 0、不沿用舊值。守護 workflow 需 `checks: read`、`statuses: read`。整趟因額度延後時看板（含這一行與它的 sha）維持上一版。`--board` 的 rc 0＝可信且新（有非綠也是 0）｜1＝看板超過 14 小時（行尾加 `stale=<時>h`）｜3＝不可信。
(c) CLI：`--board-tick [--dry-run] [--budget N]`、`--board-refresh`（APD §21.12 十二 D3；rc 同 `--board`，末行仍是 `CI_BOARD=`；測試與 CI 環境一律不派）、`--board [--recompute]`、`--board-check`、`--board-dispatch`、`--board-fix <issue> apply|drop [--proof 原因]`（在線主控套用無人窗口的修正檔或退回；末行 `CI_FIX=<ok|check-red|refused|failed|dropped> issue=<n> …`；rc 0／1 拒絕或快檢紅／3 git 失敗）、`--group-status <issue>`（rc 0 已解／1 未解／3 讀不到、看板過期、或不是缺陷群 Issue）、`--board-verdict <issue> rooted|bypassed|open --proof <提交或說明>`（rc 0 已寫／1 拒絕／3 讀寫失敗；`rooted` 要三件事：提交在 main 上、紅提交本來不含它、群內最新的紅之後有含它的 main 綠且同 job 成功；另須證明原失敗測試在綠 run 跑過且通過，見 (k)；通過後在 Issue 內文第二行記下 `ci-rooted:<SHA> <判定時刻> <測試證據>`，只有標籤沒有紀錄者不生效；`bypassed`／`open` 只留紀錄、末行帶 `excuse=no`，說明不足 4 個字拒收）、`--red-gate merge|push|stop|cloud [--tip SHA] [--base SHA] [--tree DIR] [--claim-only]`（(k)；rc 0／1／3、`--board-rate`（14 天非綠率與分母；rc 0／1 過期／3）。守護 workflow 另有上線開關：repository variable `CI_BOARD_ENABLED` 不是 `true` 即印明並成功結束（預設關）。`--board-retire <暫存分支>` 先歸缺陷群；刪除政策沒開（預設）即到此為止、rc 0。移除：`--cloud-guard`、`--red-audit`、`--heal-red`、`--main-red`、`--sweep`、`--since-days`。
(d) 儲存：分支 `ci-board`（孤兒）只含一個看板檔 `board.json.gz`（gzip、`mtime=0`；內容為 `schema=1` 的 JSON）。舊格式 `board.json` 讀得到；分支上還是舊檔時本機照舊格式寫、只有 GitHub Actions（`GITHUB_ACTIONS=true`）升級，升級後看板內容只留 `.gz`，舊檔名 `board.json` 放墓碑（`board.TOMBSTONE`，`schema` 是本版不認得的值）：舊程式讀到會停下來，不會當看板不見而整份重建。壞掉的壓縮檔一律 `ReadError`。

#### (e) 取代表

| 舊條文 | 排除內容 | 本節取代 |
|---|---|---|
| REQ-AP-CI-24、AC-CI-24a／b／e、E2E-CI-24 | 後代綠算有主、只稽核 main／N 天 | 40、43（期望值反轉） |
| AC-CI-09b、MU-CI-30 | 非 main 不計入 | 40（突變反轉：拿掉非 main 須轉紅） |
| REQ-AP-CI-15～18、23～28 | main only、單一支重跑、無終態 | 43～46 |
| REQ-AP-CI-29～39 | 只列未證明紅、轉綠關 Issue、成功事件快速結束 | 47～49 |

被取代的舊測試隨舊模組於整合棒刪除；反轉前先以新測試在舊實作上跑出紅（證據貼報告）。

#### (f) 需求與驗收

| REQ | 內容 | AC | QA 案例 |
|---|---|---|---|
| 40 | 母體＝全部非綠，零過濾 | AC-CI-40a 非 main／fork 事件／skipped／cancelled／守護自身／齡 5 分與 400 天各一筆全在 | C1-P、C1-N2 |
| 41 | 獨立對帳，不可信即 `unknown` rc 3 | AC-CI-41a 少一頁、空陣列、401、429、壞 JSON、count≠list、count=2500 分窗 | C1-N3、C5-N1、C5-N2 |
| 42 | 逐筆單一狀態、期限、負責者、證據 | AC-CI-42a 性質測試：任意事實組合恰一狀態；非終態必有 owner 與期限 | C2-P、C6-N1 |
| 43 | 終態只 FIXED／ARCHIVED；後代綠非終態 | AC-CI-43a 有後代綠、attempt=1、可重跑 ⇒ RERUN；43b 修復證明三態（非後代／job 未跑／合格）；43c 分支綠、PR 綠、不在 main 祖先鏈的綠都不是證明；43d 從未進 main 且來源已收掉 ⇒ `never_landed`（不稱已修復），群無未終態成員即留言關閉；同一群有 2 支以上不同提交則不自動關、轉 FIXING，出口＝群內最新紅之後 main 上含全部紅 job 的綠，或涵蓋該紅的 `rooted`；任一 14 天窗內 3 支以上不同提交的紅（一再復發）只收 `rooted`、main 綠不解除，且對既有缺陷 Issue 留言一次寫明出口指令；判過 `rooted` 又紅的群同樣只收 `rooted`；同群 14 天內 3 支以上不同提交的新紅都由修復證明收掉者照記 `FIXED`，派修另掛一筆「反覆」待查（一群一筆）；`ci-e2e/*` 的紅不重跑、不計入重複、不派修（頂端是 main 提交者以修復證明或 `rooted` 收）；43e `rooted` 只封存「判定前建立且不含修復提交」的紅，其後的紅＝復發（撤標籤與紀錄、重開、照新紅派修），查不到 compare 就留著等 | C1-N1、C2-N1、C2-N2 |
| 44 | 重跑排程：25 天前必跑、每 workflow 一支、忙碌（本次 run 除外）不發、非容量暫時性超過 3 次轉 FIXING、逾時直接進缺陷群、被拒換下一筆並列名、被拒 3 次轉 FIXING、舊版守護與退役 workflow（該提交的守護 workflow 不含 `--board-tick`）的紅不重跑改待判定 | AC-CI-44a（含守護自身的紅可重跑、拒絕可見）；44b 容量恆取消推進 7 天仍列名並升級；44c 有預跑或 main 最新的 macOS run 在排隊 ⇒ 不發舊紅重跑；我們的程式與 workflow 不取消 run（取消＝自己造非綠），唯一例外見 44d；44d 排隊超過 6 小時沒開始的不算忙碌、不收當理由，守護重讀確認後取消並照常重跑，被拒 3 次轉 FIXING；GitHub 回「還沒排進去」（409）不記被拒、守護不因此變紅、別支照跑，守衛憑這句原文放行沒領到機器的、真失敗照擋；取過證的照上一次真跑的證據結案或派修，沒取過證的照那次的 job 補取；44e 最新那次沒跑成（次數加了卻還在排、跑到一半被取消、沒領到機器而彙總 job 因缺片 failure、付款失敗一步沒跑）⇒ 失敗測試、修復證明都照往回最近一次真的紅過的那次，不得變成「沒有程式可修」而放行；自己超時的算自己的紅；再重跑到上限仍沒結果就派修（`test_ciwait_decide.DeadQueueTest`、`test_ciwait_actuate.ScheduleTest`／`ExecuteTest`／`NothingIsCancelledTest`、`test_ciwait_tick.TestQaReruns`、`test_ciwait_gate.TestDeadQueue`） | C2-N4 |
| 45 | 刪除須掌舵者開啟政策（預設不刪）；開啟後限探針／預跑分支且留紀錄 | AC-CI-45a 預設政策下沒有任何路徑發出 DELETE、`delete_ephemeral` 拒絕並印原因；45b 開啟後 main run 刪除仍被拒、resolved 可對帳 | C2-N3、C4-N3 |
| 46 | 成因群、缺陷 Issue、認領過期重派、歷史群須先判定（沒有程式可修的不必，見 46g） | AC-CI-46a 同 workflow 兩成因兩群；46b claim 過期 ⇒ 再派；46c 人手關 Issue 而成員未終態 ⇒ 重開；46d 歷史群沒有判定不派修、`--board-verdict` 是出口，`rooted` 指不出 main 上的修復提交即拒絕；46e log 內容偽造不出群標記；46f 開／重開／關 Issue 被拒記進看板、該趟 rc 3、下一趟補做；46g 被取代、取消、沒領到機器而不能再重跑（或舊版守護）的，之後同 job 綠過就結案；還能重跑的先重跑，真失敗照舊要判定（`test_ciwait_decide.NoCodeToFixTest`） | C3-N1～N4 |
| 47 | 固定 Issue 常開、全部非綠、0 也顯示 | AC-CI-47a | C6-P、C6-N2 |
| 48 | 簡報／CLI 同一行；本機獨立第二來源與 14 小時新鮮度 | AC-CI-48a 看板被竄改少一筆 ⇒ `--board-check` rc 1；48b 收工關快取過期／缺席／壞掉、守護從沒開過 ⇒ 都推回；同一個「判不出」原因 2 小時只推一次、其餘每次出聲一行；對帳不符與沒有理由的非綠照推，同一 session 同一批紅 120 分內只出聲不推、有新的紅再推，hook 匯入判準模組且 rc 1 快取 ⇒ `decision=block` | C5-P、C5-N3 |
| 49 | 守護可重入、安靜（一天 4 次加有需要才補）、看板樂觀鎖 | AC-CI-49a；49c 守護只有 schedule 與 workflow_dispatch、每支 cron 每天 ≤4 次、沒有 `workflow_run`、沒有步驟派發 workflow（含 `curl`／`gh api` 打 `/dispatches`、變數形 `$GH workflow run`）、觸發事件只准 push／pull_request／schedule／workflow_dispatch、沒有超過 5 分的 sleep（`test_ciwait_tick.TestQuietWorkflows`）；49d `--board-refresh` 只在看板過期、漏紅、舊執行、未取證、到點沒重跑、清單時間後有可解未結紅的 main 綠或沒查過 job 層的藏紅綠 run、看板收著已刪除的非綠時派，10 分內跑過或正在跑不另派，沒有未結紅也沒有沒看過的藏紅綠 run 時不派（`test_ciwait_tick.TestBoardRefresh`）；49e 推送前與 `ci_wait` 紅時呼叫它、綠時不呼叫；49f 收工關同一批紅推一次、新紅再推（`test_ciwait_local`）；49g 守護只刪自己與退役 workflow 的 success 舊紀錄、保留最新 8 筆、至多 50、刪除失敗不變紅、刪完清單不誤判（`test_ciwait_tick.TestPrune`）；49b 存檔時被人工判定搶先：併進來再存、只算一趟、兩邊的判定都在，對方中途撤掉的不救回；判定列以外也變了（別支守護、記下刪除的）整趟重算；一直搶輸 rc 0、下一趟再來、看板時間不動（`test_ciwait_tick.TestWriteRace`） | C5-P |
| 50 | 不再產生取消與略過 | AC-CI-50a workflow 靜態鎖（群組含 sha 或 `queue: max`；每事件有無條件 job） | C4-N1、C4-N2 |
| 51 | 偶發信號 14 天兩次立群 | AC-CI-51a | C3-N3 |
| 52 | 14 天非綠率可重跑量測（`ci_wait --board-rate`） | AC-CI-52a 刪除／轉綠不改善比率；52b 指令印比率與分母 | C4-P |
| 53 | 無人修復執行者（`ciwait/repair.py`；APD §21.12 四） | AC-CI-53a 條件全成立才起一個窗口、任一不成立印原因代號（有人在工作含子代理與全部 worktree；量不到不起）；53b 新紅＞偶發＞歷史、一拍一群、認領期限＝窗口牆鐘、群內只取可信成員；53c 72 小時 2 次未轉綠 ⇒ BLOCKED／掌舵者，固定 Issue 與簡報最前面，拿掉標籤後次數只算最後一則 BLOCKED 留言之後者；53f 外人留言不認領不計次、`workflow_run` 不派、逾牆鐘整棵行程樹停下（含父行程已結束的孫行程），停不掉即留鎖；53d 缺陷群進主控積壓（新紅各一筆、scope `ci-board`、排最前；歷史群合一筆、不插隊），群解掉即結案；53e 排程 install／remove／status 與 NextRunTime 回讀；53g 窗口只交修正檔：主工作樹與 git 歷史不動、有差異＝待合入不計失敗也不再派、沒差異或動到 `.claude/` 才算失敗、滿 2 小時守衛原因與簡報點名、`--board-fix apply` 出帶 `CI-Fix` 的新分支、無人環境拒絕、套不上不留殘跡 | C3-P、C7-P |
| 54 | 每筆非綠都要有附證據的理由，否則合入、推送、收工都擋（APD §21.12 十一） | AC-CI-54a 理由封閉、每件證據缺一即不成立、`bypassed`／`open` 不算；寬限 2 小時（歷史 72 小時）後不論負責者一律擋；看板漏列、藏在綠裡的也算；54b `autopilot push` rc 1／3 都不推；54c pre-push 同判準、在慢層之前擋、只守 main、目的地是本機路徑（合入工具在 clone 內的預演）不判而沒給目的地照判、缺判準也擋（取代 AC-CI-02f 的只提醒段）；54d 收工關沒有無聲放行的路徑；54e `CI-Fix` 只有在該群擋著且紅掉的 job 於候選提交全綠才放行；54f job 層 continue-on-error 與監看清單雙向一致、步驟層與「失敗接 true」具名封閉；54g 帶 `CI-Fix` 的候選一定預跑到當初紅的 workflow，推送觸發不到的用 `workflow_dispatch` 派，每支 workflow 與 job 手動時都跑得起來；端到端：有紅→一般提交擋→修紅提交過→轉綠→一般提交過；54h 原測試在綠 run 跑過且通過才算修好，刪掉、略過、看不出來都不算，抽不到測試名的紅要有相關提交，`rooted` 帶證據可收 30 天內的紅；54i 我們自己不製造非綠：不取消 run、探針恆綠、驗收不造紅；54j 真缺陷的 log 帶「HTTP 503」不當外部因素，真實案例的 429 仍是；54k 守護暫時讀不到 GitHub 不變紅但標明、連續 2 小時變紅、看板滿 14 小時各關 rc 3；54l 等重跑的外部因素要真的有人在管：到點後 1 小時內重跑，排在同 workflow 別支後面的至多 24 小時，最久沒動過的先跑；沒領到機器、被取消、被取代的不算重複發生的缺陷，真測試失敗照算；修復證明已齊的不必再等那次重跑；54m 每一種擋下印的出路原樣執行就放行；54n 舊看板接手的寬限只給一次、不因重跑變短，新建或重建的看板沒有；54o 空提交與只改文件不算修復提交，判定後同群又紅（還沒編到 Issue 也算）即作廢；54p 紅 log 裡已知的失敗寫法（收集錯誤、整類起不來、夾帶另起的 pytest 原文、Gradle 假方法名…）修好後走得掉；54q 不得用別的東西替它作證：同一支 job 的另一個版本、本來就綠的 job、別的平台（略過理由帶平台標籤除外）；54r 不擋但一定出聲：被刪的執行紀錄、排不到機器超過 24 小時 | S2 P1-2～P1-7；S9 P1-1～P1-3、P2；真看板推演 |

> **2026-12-30 加註（OI-20261209-006）**：REQ 48：快取逾 60 分、看板過期、對帳不符或讀不到時，簡報一律印 `CI_BOARD=unknown`，離線者寫明「離線 N 小時，新紅還沒查」與查法；收工關「不推回」的每一條路（含提示行、額度牆、AskUserQuestion、第二次 Stop）都印看得見的一行，且不佔掉那一次推回。近 30 天守衛視窗之外前，逾 25 天仍未到終態的紅，簡報與收工關各點名一行（只出聲不擋）。 REQ 49：守護派接力與接力派守護共用一段有上限的退避重試（最多 5 次、共等 220 秒）：GitHub 端暫時性錯誤（5xx、逾時、斷線）用盡只印警告、該趟不因此變紅，交給排程那一趟；權限、找不到（4xx）仍要紅。任何 workflow 的 `gh workflow run` 派發都走這一段（靜態鎖）。（2026-12-30 再加註，OI-20261230-001：接力已退役、守護不再派發任何 workflow，本段 REQ 49 的退避與靜態鎖由 AC-CI-49c 取代。） REQ 46／53：「排隊排不到機器」（GitHub 扣著取消不了，或領不到機器）滿 24 小時，缺陷群進主控積壓；試跑分支上 GitHub 扣著排不進去的 run 滿重跑期限（30 天）即封存並寫明原因（不是修好）。看板快取全機共用，主工作樹超過 60 分沒做過「進積壓」就自己再查一次，linked worktree 的對帳不算。

#### (g) 突變清單（QA 逐條實打，任一全綠＝補斷言）

MU-CI-60 母體拿掉 cancelled；61 拿掉 skipped；62 只收 main；63 加 14 天窗；64 後代綠即終態；65 讀失敗回空清單；66 對帳恆 ok；67 count 上限不分窗；68 期限設無限；69 刪除不留紀錄；70 BLOCKED 不計入總數；71 忙碌 workflow 照重跑；72 認領永不過期；73 macOS 優先序反轉，或任何一處改成取消 run。

MU-CI-74 有互動視窗仍起窗；75 額度非 CONTINUE 仍起窗；76 同時起兩個窗口；77 認領過期不重派；78 失敗次數不計（永不 BLOCKED）；79 不可信看板仍派修。

MU-CI-80 任一理由拿掉證據檢查；81 只看看板不看即時清單；82 rc 3 當通過（判準、推送關、收工關各一）；83 不看重跑到期；84 恢復歷史項整批豁免；85 立單即不算；86 只看 `CI-Fix` 宣告不看 job；87 pre-push 只印不擋；88 hook 判準模組缺席當空字串；89 刪掉／略過測試也算修好；90 綠裡的紅不列入；91 真失敗也當暫時、或暫時失敗永不變紅；92 合入拿掉 ff 前或開頭那次；93 修紅宣告不強制預跑、或派不出去當通過；94 看不出來也算修好、不相干提交也算相關；95 外部字樣不看步驟；96 待合入計成修失敗、或放太久不點名；97 無人環境可套用修正檔。

MU-CI-98 搶寫輸了判紅、存檔蓋掉別人的判定、判定列以外也變了照併、合併不看底（各一）；99 真失敗也照「沒有程式可修」結案、還能重跑的不重跑就結案；100 步驟搬家不看那組 job 是否本來就在、有沒有每一片都綠、有沒有整支略過、平台、有沒有人說、只指名一個其他也算（各一）；101 `test=<舊> => <新>` 放過群裡別的測試、舊名打錯也收、新名的檔案不在修復提交也收、沒換掉的改用修復提交比、與整組換掉混用、把原紅名當替代測試（各一）；102 `run=` 指多支時只看一支、或任一支不符條件也收；103 全是沒機器的也算付款失敗；104 卡死的排隊：永遠不認、正在跑的也算、門檻放短或放長、仍算忙碌、取消要等別支、看板不收沒見過的、守衛照收、動手前不重讀、被拒不出聲或一直重試、沒跑完的都能動（各一）；105 GitHub 扣著不放：記成被拒、守護自己變紅、守衛照擋或連真失敗也放、結了案的不再取消、還在排的被當成紅取證、只有取消的被當成真失敗（各一）；106 沒跑成的重跑蓋掉真失敗：不看證據是哪一次、只比 run 的次數、被取消的那次就當證據、自己超時也往回找、往回不認超時、只是取消的也算、不排除沒機器、重查時拿沒跑成那次的 job 比、沒確認過就派修、無限重試、掛 failure 就當真的跑出紅、付款失敗也算真紅（各一）。

#### (h) E2E

| E2E | 內容 | QA |
|---|---|---|
| E2E-CI-30 | 全歷史快照重放（3,291 筆凍結副本＋jobs 錄製）：獨立神諭 O（不 import `ciwait`）（非 success 的已完成列＋排隊超過 6 小時的列）與看板逐筆差集為空；QA 抽 30 筆親驗 | C7-N1 |
| E2E-CI-31 | 真 GitHub `--board --recompute`：`total_count` 逐結論相等 | C1-P |
| E2E-CI-32 | 真造紅（斷言失敗）＋暫存分支：自動出群、派修、轉綠、到終態；全程無人工腳本 | C3-P、C7-P |
| E2E-CI-33 | 30 秒內連推 3 次：cancelled 0、skipped 0 | C4-N2 |
| E2E-CI-34 | 停用守護超過寬限：本機出聲 | C5-P |
| E2E-CI-35 | 突變全打 | C7-N2 |
| E2E-CI-36 | 真造一個小缺陷，由無人窗口修到轉綠，全程無人工（步驟見下） | C3-P、C7-P |

真跑案例＝`RV-AP-CI30`～`RV-AP-CI36`（`realverify/cases/autopilot_ci_board.py`）：30／31／33／34 離線重放（30 沒有 jobs 錄製、只驗母體；33 是併發組與 job 條件的靜態鎖，不是真推三次）；35 在 HEAD 複本上打 16 個突變；32／36 未設 `AUTOSDD_RV_CI_LIVE_WRITE=1` 一律判環境缺件。

> **2026-12-29 加註（OI-20261229-003）**：沒有主 Agent 在，不起無人修復窗口。`--board-dispatch-install` 在預設值下回 rc 2 並印 `no_main_agent`，`--board-dispatch-remove` 照常；上表 E2E-CI-32 的「派修」與 E2E-CI-36 改由在線主控執行，RV-AP-CI36 在預設值下驗「安裝被拒」。

E2E-CI-36 載具與步驟（真跑由主控做；前提：整合棒已合入、雲端看板 `trust.ok`）：
1. 等看板上有一群真的待修紅超過 2 小時（**不為驗收造紅**，AC-CI-54i）。沒有待修的紅＝案例未驗，照實寫，不算過。
2. `python tools/ci_wait.py --board-dispatch-install`，貼回讀的 `next=`（NextRunTime 值）。
3. 關閉或閒置所有互動視窗超過 2 小時；不得設 `AUTOSDD_TRACE_DIR`（預設接縫在測試環境拒起真 claude）。
4. 通過判準（全部）：痕跡 `ci_repair_log.jsonl` 出現 `fix_ready`；該群 Issue 有 `ci-claim`、`ci-repair-attempt`、`ci-repair-fix`；主控以 `--board-fix <issue> apply` 套用、合入、推送後，GitHub 上原測試轉綠；看板該群到終態；`ci_repair/<issue>-*/handback.md` 四節齊。
5. 收尾：`--board-dispatch-remove`、刪探針分支（限自造）。

#### (i) 實作切分（P1～P4 可平行、檔案不重疊；整合棒序列）

前置（主控）：落 `model.py`；P1～P3 只新增檔、不改不刪舊模組（舊模組整合棒才刪，避免互相踩）。新測試檔須重釘 `tools/tests` 行數鎖（交主控）。

| 包 | 持有檔 | 先寫的失敗測試 | 驗收指令（cwd＝`tools/tests`） |
|---|---|---|---|
| P1 母體與判定 | `ciwait/population.py`、`ciwait/decide.py`、`test_ciwait_population.py`、`test_ciwait_decide.py`、`fixtures/ciboard/**` | 非 main 的略過也在母體；少一頁 ⇒ `ok=False`；2500 分窗；後代綠＋attempt 1 ⇒ RERUN；轉移表第 0～9 列各一；任意組合恰一狀態 | `python -m unittest test_ciwait_population test_ciwait_decide` |
| P2 取證與處置 | `ciwait/evidence.py`、`ciwait/actuate.py`、`test_ciwait_evidence.py`、`test_ciwait_actuate.py`（可 import `failures`／`classify`／`capacity`／`ghio`；`greenproof`、`backoff`、`reroute`、`flaky` 邏輯**搬入**不 import） | log 410 ⇒ `log_expired` 且仍有群鍵；修復證明三態；忙碌 workflow 不重跑；cancelled 整支重跑；Issue 同群鍵冪等；fork `action_required` 不重跑；優先序四級與讓路（AC-CI-44c） | `python -m unittest test_ciwait_evidence test_ciwait_actuate` |
| P3 看板與本機 | `ciwait/board.py`、`ciwait/local.py`、`test_ciwait_board.py`、`test_ciwait_local.py` | 往返序列化；0 筆仍渲染 0 與時間；`unknown` 橫幅保留舊清單；快進被拒回 False；看板少一筆 ⇒ `check` rc 1；過期看板簡報明說 | `python -m unittest test_ciwait_board test_ciwait_local` |
| P4 源頭 | `.github/workflows/**`（`ci-red-guard.yml` 除外）、`test_workflow_permission_concurrency_lock.py`、`test_doc_loc_baseline_freshness_r60.py` 的 nightly 齡判準 | 群組缺 sha 轉紅；job 層 if 可使整支 run 略過者轉紅；`GITHUB_RUN_ATTEMPT=2` 以提交時間判齡 | `python -m unittest test_workflow_permission_concurrency_lock test_ci_paths_cover_root_consumers test_doc_loc_baseline_freshness_r60` |
| 整合棒（P1～P3 後） | `ciwait/tick.py`、`ghio.py`、`capacity.py`、`tools/ci_wait.py`、`ci-red-guard.yml`、`sessionctl/watch.py`、`autopilot.py`、`session_brief_oi.py`、`autopilot/cipreflight.py`（預跑；不取消別的 run）、`openitems/{driver_ci,ci_check}.py`、realverify `autopilot_ci_redguard.py`、舊模組與舊測試刪除、`check_pending_handoff.py` 的 diff | E2E-CI-30 重放；`ci_wait --board-tick --dry-run` 假 gh 一趟 | `python -m unittest test_ci_wait test_ciwait_population test_ciwait_decide test_ciwait_evidence test_ciwait_actuate test_ciwait_board test_ciwait_local` |

#### (j) 遷移與回填

1. 上線順序：`CI_BOARD_ENABLED` 未設時合入不會開跑；開啟後首趟：904 筆全部進看板（不需取證即可見）；齡 <30 天者依轉移表進 RERUN／FIXING，其餘先 TRIAGE。`backlog=true` 只標歷史項：main 上同一 workflow 在該筆紅之後沒有任何成功者不標（重建看板另加 30 天窗）。
2. 之後每趟取證至多 150 支，依「可重跑者先、其次新到舊」。群鍵用 jobs／steps（log 多半已過期）。
3. 既有成因分析（舊紅根因報告）以群為單位用 `--board-verdict` 寫入；`rooted`（須過上列三件事）⇒ 判定前的舊紅 ARCHIVED，驗不過者用 `bypassed`／`open` 派修。滿 30 天沒有修復證明也沒有有效判定的項留在待判定。
4. 舊追蹤 Issue（標籤 `ci-red-guard`）於看板首次 `ok` 後關閉並留連結。
5. 舊模組在整合棒同一提交刪除，不保留雙軌。
6. 從沒開始跑的紅（`ciwait/neverstarted.py`；APD §21.12）：舊證據中未終態、`unknown`、沒有失敗步驟與測試名者，一趟至多補問 60 筆、記 `probed` 不重問。鎖＝`test_ciwait_evidence.NeverStartedTest`、`test_ciwait_decide.NeverStartedDecisionTest`、`test_ciwait_tick.TestNeverStartedBacklog`。真例：run 30183814876（job 89744889911）。

#### (k) 非綠守衛（REQ-AP-CI-54；APD §21.12 十一）

```python
# model.py
class Excuse(StrEnum): CAPACITY_RETRY | EXTERNAL_RETRY | FIXED | ROOTED | PREFLIGHT_CAUGHT | NEVER_LANDED | CANDIDATE_PROVEN | AWAITING_APPROVAL | FOREIGN_PR | LEGACY
HIDDEN = "job_failure"                        # 看板專用結論：run 綠、裡面有 job 紅
HIDDEN_WORKFLOWS: dict[str, tuple[str, ...]]  # workflow 名 → 會跑到那支 job 的事件（空＝全部）
# gate.py
def excuse(item: Item, now: datetime, policy: Policy | None = None) -> tuple[Excuse | None, str]
def judge(live: list[RunFact], board: Board | None, now: datetime, *, fixing=(), at="cloud", policy=None) -> Verdict
def enforce(at: str, *, root: Path, tip="", base="", need_green=True, run=None, now=None, say=print) -> int
# candidate.py（候選提交修好了沒有）
def fix_workflows(board: Board, said: dict[int, dict[str, str]], now: datetime) -> list[str]   # `<workflow 檔>[@dispatch]`；修紅提交預跑必須跑到
def problem(members, tip, run, moves=None, *, due=False) -> tuple[str, list[str]]   # (還缺什麼, 放行但上 main 後欠的判定)；due＝verdict_due(board, issue)
# autopilot/redgate.py（合入、推送呼叫 CLI 的唯一一處）
def ask(at, root, tip, emit, *, base="", claim_only=False, tree=None) -> int   # 起不來、逾時、認不得的 rc ⇒ 3
def merge_opening(main, tip, base) -> tuple[list[str], dict]    # 開頭：(擋下的說明, 給預跑的 {"must": …})；判不出不擋
def merge_final(main, tip, base, clone) -> tuple[int, list[str]]    # ff 前：非 0 一律 `gate_rc=<rc> ff_held=1`
# autopilot/cipreflight.py：run(clone, head, new_tip, *, main, must=(), …)；fix_plan(root, must, pushed) -> (要等的, 要派的, 跑不到的原因)
# repairfix.py：prepare／collect／discard（派修前後）、overdue(trace, now) -> {issue: 一句話}、apply／drop（在線主控）
# stopgate.py
def stop_gate(now: float, fresh_min=60, *, remember=True) -> StopGate    # .block 推回｜.note 只出聲
# proof.py：run_proof(Want(red_sha, jobs, tests, steps), jobs, green_sha, *, run, moves=None) -> Proof   # 三處共用
#           check(names, red_sha, green_sha, jobs, *, run, same_job=True, needed=()) -> Proof   # proven｜unproven｜gone｜skipped
#           declared(提交訊息) -> {Issue: {舊名: 新名}}        # CI-Fix 解析
#           related(red_sha, green_sha, *, issue, workflow, log, run) -> Proof          # 抽不到測試名的紅
# exits.py：way_out(item) -> str；dispatch(item) -> str                  # 只產生「照做就通」的文字
# verdicts.py：write(run, change) -> str；apply(board) -> Board          # 根治判定紀錄住看板分支；投影成已封存
# takeover.py：reopen｜seed｜deadline                                    # 舊看板接手、期限起點
# failure_patterns.py：named_results(lines) -> {名: 結果集合}             # 逐支結果；含 SUBFAILED／SUBSKIPPED
# classify.py：external_log(lines) -> bool                                # 每個報錯的步驟都出自下載或裝相依
# population.py：recent_nongreen(run, since) -> list[RunFact]             # 逐結論、筆數不符 raise ReadError
```

末行：`CI_RED_GATE=<pass|blocked|unknown> at=<關> nongreen=<n> excused=<n> blocked=<n> grace=<n> missing=<run>:<缺什麼>,…|none[ deleted=<近 30 天被刪的非綠筆數>][ fixing=#<Issue>,…][ reason=<判不出的原因>]`。以 key 取值；空白一律換成底線。`grace`＝還在寬限內。`FixProof.tests`＝`proven`｜`declared:<提交>`｜`touched:<檔>`｜`no-code`｜`unproven`（滿 30 天才收，守衛不採計）。`PUSH_VERDICT=red legs=ci_red_gate gate_rc=<1|3>`。數值住處：`gate.STALE_HOURS`（14；推算見 APD §21.12 十二）、`gate.RERUN_SLACK`（1 小時）、`gate.QUEUE_LIMIT`（24 小時）、`gate.BOARD_LAG`（30 分）、`missed.LIMIT`（2 小時）、`repairfix.OVERDUE`（2 小時）、`legacy` 的界線＝`Board.started_at`（看板首次上線時刻，不寫死日期）、`stopgate.REWAKE_MIN`（120）。

**(k) 增補（2026-12-25；取代上文中衝突者）**

- **證明只認逐支列名通過**（AC-CI-54h）：`named_results` 對該名回 `{PASSED}` 才算；任何 `SKIPPED`／`XFAIL`／`XPASS`／`FAILED`／`ERROR`（含 subTest 行）、沒列名、讀不到都不算。沒有「模組跑完 rc 0」之類推論。
- **跑測指令列名鎖**：`test_ci_gate_xdist_allowlist.PytestResultNamesCensusTest`——每個 workflow／`ci-gate.sh`／`ci-gate.ps1` 的 pytest 指令與兩支 python 載具的 argv 要列得出失敗名、通過名，並帶 `--no-fold-skipped`；workflow 執行行點到的腳本裡有 pytest 指令而不在掃描面也紅（只追一層呼叫）；例外（四條 mutmut `--runner`）逐條登記、死列即紅；另有一支真起 pytest 驗旗標印得出 `named_results` 讀得到的名字。
- **`--proof`**：`<修復提交> [run=<綠 run>[,<綠 run>…]] [test=[<舊> => ]<替代測試>] [job=<舊> => <新>] [step=<步驟>[ => <新>]]`；`job=`、`step=`、`test=<舊> => <新>` 可寫多組；`run=` 指多支時同一支 workflow 的合起來蓋住全部紅 job，每支都要是修復提交之後、晚於群內最新紅的 main 綠；步驟可以搬進紅的那次還沒有的 job（同一組每一片都綠、同平台、有人指明）；鎖＝`test_ciwait_exits.TestRenames`；值可含空白，讀到下一個鍵或結尾。`CI-Fix: #N 舊名 => 新名` 宣告改名，改了幾支就寫幾行；舊名仍在的那一條不算數（照原名要求），不連累其他宣告。搬到別支 workflow（`檔名.yml:新名`）者，上 main 後看那支檔在同提交或之後的 main 綠；還沒綠就等，不記進水位。
- **略過與別的平台**（獨立 QA S24 P2-A）：`test_ciwait_exits.TestEachPlatformNeedsItsOwnProof`。`run=` 只有紅掉那個平台的 job 能替沒列名的作證；說略過時要平台標籤（不含紅的平台）＋該平台的 job 逐支列名通過（`proof.told_proof`）；合併格式的略過行看不出是哪一支即拒收。`Proof.kind` 多 `home`（`names`＝平台，提示直接印該平台的 `run=`）與 `folded`。介面：`failure_patterns.skip_reasons(lines) -> (名→理由, 合併行位置)`、`ciwait.platforms.system_of／home_of／named`。
- **同平台、整檔載入、不能修到變少**（S27c；APD §21.12）：`test_ciwait_exits.TestOnlyTheSamePlatformCounts`、`TestMergedIntoAnExistingJob`、`TestAFileThatWouldNotLoad`、`TestNamesNoGreenRunWouldEverPrint`。介面：`proof.check_each`（分平台）、`runjobs.moved_system`、`proof.Want(named, flow)`、`run_proof(judged=)`（判定不擋少掉的測試）、`ciwait.testnames`（`unit／members／fewer／lost／same_pytest_step／real_names`）；`Proof.kind` 多 `system`、`platform`、`lost`。
- **變少、很多檔、別名略過、Gradle 方法**（獨立 QA S32 P1-1／P1-2／P2-1／P2-2）：`TestTheCandidateMayRunFewerTests`（候選放行並說清楚、main 照樣要判定、語法錯誤不冒假名、不得蓋掉別的問題、只欠判定時不放行）、`TestManyFilesThatWouldNotLoad`（讀取次數不隨檔數長、同一次判決各讀一次、清單看不全與看不完）、`TestAFileThatWouldNotLoad`（別名、`pytestmark`、條件定義；本來就略過的不誤擋）、`TestNamesNoGreenRunWouldEverPrint`（方法層單位、`test=類別.新方法(型別)`）。`lost` 只在別的都過了才回，候選關憑它放行；`fewer(names, 紅, 綠, run, listed)` 的 `listed` 是綠 log 的逐支結果，不給就看不到別名略過。
- **出路走得通、突變咬得住**（獨立 QA S32 P1-3／P2-3／P2-4）：`TestTheCandidateGateSaysAWayThatWorks`（照候選關印的文字做就放行、不印會被拒收的指令）、`TestAPlatformTagOnTheCandidate`（平台標籤放行與「只欠判定」不放行）、`TestTheWayAfterItLandedUnlisted`（印出的手動派與 `test=` 原樣執行走得通）、`TestQaMutantsBite`（QA 突變各一個情境）、`TestOtherCorners`（沒測試名的 job 併進綠 job 照查冒充；刪四個以上根層模組不擋）。
- **沒進 main 的試跑紅，候選自己作證**（`ciwait/trialred.py`；2026-12-25 第二批卡在合入最後一關）：擋著的紅所屬缺陷群每一筆未結案的紅都只在 `ci-preflight/*`（推送或手動觸發）、提交不在 main 時，合入與推送不必宣告 `CI-Fix`，同一把尺驗候選（同平台、原失敗測試逐支列名通過；要「先放行、上 main 後補判定」的不算），只放行被證明的那幾筆（理由 `candidate_proven`），逐筆印憑哪個提交、哪支 run。證明不了照擋（候選跑過了就印改名宣告等走得通的路，一再復發的群另附 `rooted` 指令）；紅 log 沒有測試名時候選只改文件不算；整群都由候選作證放行的、以及只欠判定的試跑群，它的 `CI-Fix` 不算修好一群、不放行別群（只欠判定的仍放行它自己），合入開頭就照這條擋；合入開頭先講這些紅與合入期間（2 小時）會過寬限的紅，並把要跑的 workflow 列進 `CI_FIX_WORKFLOWS`。
- **頂端沒有試跑就往回找祖先**（`candidate.proven_on`；`CI-Fix` 與試跑紅共用）：合入後又加了入帳提交時，取 `base..tip` 內最近一個跑過該 workflow 的祖先作證；從它到頂端只准動與這筆紅無關的文件（`proof.relevant`：`.md` 與 `docs/**/*_Event_Ledger.jsonl`，且紅 log 沒點名）。那個祖先的試跑紅或沒跑完不往更舊找。
- **判定紀錄**：看板分支上的列 `{issue, fix, at, proof, runs}`；Issue 內文第二行手改不生效；看板讀不到 rc 3；舊程式寫的看板拒收 `rooted`。
- **判定後本機立刻認得**：`verdicts.apply` 供 `gate.judge`、合入、推送、收工、`--group-status`、簡報、派修共用；同群判定之後又有新紅＝判定不生效。
- **外部 PR**：`awaiting_approval`／`foreign_pr` 不擋 main、每次列名（證據＝事件 `pull_request` 且 `head_repo` 不是本 repo）。
- **接手期**：`Board.guarded_at` 空時舊標記不擋；接手後寬限 `takeover.GRACE`（24 小時），重查節流 `takeover.RECHECK_EVERY`（15 分）。看板時間比現在新超過 `CLOCK_SLACK`＝判不出。
- **紅名與綠名同一套**（AC-CI-54p／54q）：`failure_patterns._steps` 依 `##[group]Run` 切步驟、`[test-scope] <目錄>/` 冠範圍；`extract_failed_tests(…, job_log=True)` 在根層跑測工具的步驟只收它自己的明細；`testnames.unit` 認整個單位起不來的名字；`proof._impostors` 剔除新名在紅的那次就有的改名宣告（別支 workflow 看紅提交上的檔），有測試名且兩支 job 同平台的併入例外。
- **等重跑**（AC-CI-54l）：排程同級之間最久沒動過的先；讓路與排隊者理由 `yield`、不耗次數，自到點起算 `QUEUE_LIMIT`；剛補發重跑而看板落後，以那次執行的更新時刻起算 1 小時、看板落後逾 `BOARD_LAG` 即不算。`decide.NO_CODE`（沒機器、被取消、被取代）不算重複發生，含舊看板記下的 `repeated`。
- **換機器才綠不准無聲**（P2-B）：偶發信號往回跳過沒機器／只有取消的 attempt；鍵去片號；紅綠兩次 `labels` 不同記 `moved`，各關列名、末行 `moved=<n>`、rc 不變。改派前該次執行已在改派標籤上即改為重跑。測試：`test_ciwait_evidence.FirstRedSurvivesTest`、`test_ciwait_exits.TestNothingIsSilent`、`test_ciwait_actuate`。
- **證明已齊不等重跑**：狀態 RERUN 而 `Evidence.fix` 齊全（提交、run、紅掉的 job 全在內、`tests` 非空非 `unproven`）即 `fixed`。
- **出路**（AC-CI-54m）：`test_ciwait_exits.TestPrintedWayWorks` 每一種擋一支，走真 CLI；`Evidence.gap_names` 記改了名的是哪幾支，提示逐支印。
- **接手寬限**（AC-CI-54n）：`Evidence.reopened` 跟著那一筆；`takeover.reopen(…, inherited=True)` 只在接手那一趟對等重跑的外部因素成立。`board.born()` 讀不到 raise `ReadError`，重建那趟不寫看板、各關 rc 3。
- **已知未涵蓋**：單行程與 `-q` 的 pytest 不印具名的 subTest 略過行，該情形外層列為通過。

## 10. 推送前偵測（REQ-AP-CI-10～14；只增不改；Architect＋SA 第 1 棒 2026-12-10；v1.5；OI-20261210-019）

> 上游：PRD v2.1 R-4.5.14-9～13（v2.1.41）；設計：APD §22。§9 原文不動。SD 第 2 棒可增修本節（標「SD 增修」），不得刪 AT／E2E。

### 10.0 凍結契約

- (a) `python tools/autopilot.py legs --files-from <檔|->`：stdin／檔為換行分隔的 repo 相對路徑；stdout 恰三行 `LEGS=<執行者 id 逗號串，排序>`、`UNCOVERED=<workflow/job 逗號串，排序，可空>`、`LEGS_VERDICT=ok|error`；rc 0（ok）／2（error：workflow 解析失敗、表缺列）。判決看末行。
- (b) 執行者 id 封閉集：`pp:autoclaude`、`pp:autoclaude_smoke`、`pp:sdd_gate`、`pp:rootinfra`、`pp:integration_gate`、`pp:shellcheck`、`ct:linux_unittests`、`ct:engine_bridge`、`ct:agentconsole_backend`、`none:macos_host_absent`、`none:nightly_only`、`none:cloud_probe`、`none:no_evidence`、`none:no_local_toolchain`（最後一個只在 D-4 實測不可行時使用）。
- (c) GitHub paths 語意：`*` 不跨 `/`、`**` 跨（`**/` 可匹配零層）、`?` 單字元、`!` 前綴反向；同一清單後者覆蓋前者；無 `paths`＝全觸發；`schedule`／`workflow_dispatch`／`pull_request` 不納入推送前範圍。
- (d) `MERGE_VERDICT=` 新增鍵 `uncovered=<n>`（恆出現，0 也印）與 `uncovered_units=<逗號串>`（n>0 才印）；既有鍵順序不變、新鍵附加在末端。
- (e) pre-push：`LEGS_VERDICT=error` 或指令缺席 ⇒ fail-safe 全跑（同 `undeterminable`）；前綴下限四條（`AutoClaude/`、`AISDLC_SDD/`、非兩子專案路徑→rootinfra、`tools/integration_gate*`）保留。

### 10.1 AC → AT

| REQ | AT | 判準（一句話；突變必紅） |
|---|---|---|
| CI-10 | AT-CI-10-1 `cimap` 解析 | 對 repo 真 workflows，`ci_units` 含 agentconsole-ci/engine-bridge、shellcheck-ci/shellcheck、windows-compat-ci/windows-smoke；不含 COE 與 schedule-only job |
| CI-10 | AT-CI-10-2 glob 語意 | `tools/**` 匹配 `tools/a/b.py`；`tools/*.py` 不匹配 `tools/a/b.py`；`!x/**` 在後覆蓋前者；`**/*.sh` 匹配根層 `a.sh` |
| CI-10 | AT-CI-10-3 雙向一致（D-7 ①②） | 合成 workflow 多一個 job 未登記 ⇒ 紅；表內鍵改名不存在 ⇒ 紅 |
| CI-10 | AT-CI-10-4 `none` 原因封閉集（D-7 ③） | 非封閉集原因或缺再開症狀 ⇒ 紅 |
| CI-10 | AT-CI-10-5 反事實重放（D-7 ⑤） | 夾具 ba95b9fb 推送範圍 ⇒ 含 `pp:sdd_gate`；cf5f4e93 ⇒ 含 `ct:engine_bridge`；dd9f8c54 ⇒ 含 `pp:shellcheck` |
| CI-10 | AT-CI-10-6 pre-push 不再手抄 paths（D-7 ④） | pre-push 非註解行的 leg 用 `case` 只剩前綴下限白名單；`run_sdd_syspath_lock`、消費檔清單讀 yml 段不存在；必呼叫 `autopilot.py legs` |
| CI-10 | AT-CI-10-7 pre-push 吃 legs | 合成樹真跑 dispatcher（既有 `test_pre_push_dispatcher.py` 載具）：只改 `tools/lib/x.py` 時 SDD leg 啟動；`legs` 回 error 時四 leg 全跑 |
| CI-10 | AT-CI-10-8 成本 | 同機量：tools-only 推送 pre-push wall 增量 ≤ 15%（基線＝改動前同範圍實測；量測輸出附 SD 報告，不入單元測試） |
| CI-11 | AT-CI-11-1 未覆蓋出聲 | 變更集觸發 macos-compat-ci ⇒ `UNCOVERED` 含 macos 單位；pre-push 印 `⚠ 本機未覆蓋` 且 rc 不因此變 |
| CI-11 | AT-CI-11-2 merge 末行 | 假 docker（映像缺、建置失敗）⇒ `uncovered=` ≥1 且 `uncovered_units` 含 Linux 單位；建置成功 ⇒ 該腿照跑 |
| CI-11 | AT-CI-11-3 自動建置 | 映像缺席 ⇒ 呼叫 `build_image` 恰一次；執行 argv 仍 `--network none` |
| CI-12 | AT-CI-12-1 engine-bridge 容器 argv | `ct:engine_bridge` 的 argv 跑與 agentconsole-ci 同一條 pytest 指令（逐字取自 workflow，不手抄）；PG sidecar 私網；非 Windows 原生 |
| CI-12 | AT-CI-12-2 backend 分支 | `ct:agentconsole_backend` 或 `none:no_local_toolchain` 二擇一存在；後者時 SD 報告附實測輸出座標（文件鎖讀該座標存在） |
| CI-13 | AT-CI-13-1 先證後修 | SD 報告逐案列 22.2 (d) 六筆的兩姿態重現結果（輸出檔座標）；落地的姿態必對應「重現成立」之案；未成立者出現在 APD §22.2〈理論洞〉 |
| CI-14 | AT-CI-14-1 M-PD1／M-PD2 | `cimap.red_split` 對覆蓋表分桶：對不到者計 `unknown`、不得計入 M-PD2（`test_ciwait_quota`） |

### 10.2 突變清單（QA 逐條實打）

| MU | 突變 | 必紅 AT |
|---|---|---|
| MU-PD-1 | glob `*` 改為跨 `/` | AT-CI-10-2 |
| MU-PD-2 | 忽略 `!` 反向 | AT-CI-10-2 |
| MU-PD-3 | `ci_units` 不排除 COE | AT-CI-10-1 |
| MU-PD-4 | 表刪 engine-bridge 列 | AT-CI-10-3、AT-CI-10-5 |
| MU-PD-5 | pre-push 拿掉 `legs` 呼叫、退回純前綴 | AT-CI-10-6、AT-CI-10-7 |
| MU-PD-6 | `legs` error 時不 fail-safe | AT-CI-10-7 |
| MU-PD-7 | merge 映像缺席直接 skip 不建 | AT-CI-11-3 |
| MU-PD-8 | `uncovered=0` 時省略鍵 | AT-CI-11-2 |
| MU-PD-9 | engine-bridge 指令改為手抄字串 | AT-CI-12-1 |

### 10.3 E2E 覆蓋表（一功能一列；全部入帳 `RealVerify_Result_Ledger.md` 才算結；案例 id 登記 `cases.json`，家族 `autopilot-pd`）

| 功能 | E2E | 載具與步驟 | 案例 id | 斷言 | 可達性 |
|---|---|---|---|---|---|
| leg 推導（pre-push） | E2E-PD-1 | 真 `git push` 到沙盒 bare remote（`D:\tmp\` 下一次性），觸發真 pre-push；變更集＝ba95b9fb 範圍內 `tools/lib/realverify/cases/sideeffect_lib.py` 的修復前版本 | `RV-AP-PD01` | 真 pre-push 啟動 SDD 全套並紅、push 被擋；修復版綠 | 本機可達 |
| shellcheck leg | E2E-PD-2 | 同載具，變更集＝植入一支違反基線的 `.sh` | `RV-AP-PD02` | pre-push 紅於 shellcheck leg | 本機可達（無 shellcheck 時走 docker，`run_shellcheck.py` 既有退路） |
| 未覆蓋出聲 | E2E-PD-3 | 同載具，變更集只碰 macos-compat-ci 專屬路徑 | `RV-AP-PD03` | stdout 含 `⚠ 本機未覆蓋` 與 macos 單位；rc 0 | 本機可達 |
| merge 自動建映像＋uncovered | E2E-PD-4 | 真 `autopilot merge`（沙盒 clone），事先 `docker image rm` 該標籤 | `RV-AP-PD04` | 映像被重建、Linux 腿真跑；末行 `uncovered=0`；再以斷網建置失敗 ⇒ `uncovered≥1` | 本機可達（需 Docker Desktop） |
| engine-bridge 容器腿 | E2E-PD-5 | 真 `autopilot merge`，候選＝b80e3cea 之前的 orchestrator（加上 b80e3cea 的回歸測試）；再以 b80e3cea | `RV-AP-PD05` | 前者 `ct:engine_bridge` 紅於 `test_D_77_a_cancel_landing…`；後者綠；Windows 原生零 `WinError 10048` | 本機可達（需 Docker） |
| backend 容器腿 | E2E-PD-6 | 真 `autopilot merge`，候選＝68829fc6 範圍的 backend 變更 | `RV-AP-PD06` | 腿紅且失敗步驟同 CI 42820053546；或（D-4 不可行時）末行 `uncovered_units` 含 agentconsole-ci/backend | 依 D-4 實測 |
| 量測 | E2E-PD-7 | 真 gh：`python tools/ci_wait.py --board-rate` | `RV-AP-PD07` | 輸出 M-PD1、M-PD2 兩行；與 APD §22.1 B 的 43 筆母體對得上（保存期內） | 本機可達 |

收尾：沙盒 bare remote、clone、容器、映像以外的暫存一律放 `D:\tmp\`、用完即刪；映像保留（下次 merge 用）。

### 10.5 SD 增修：WP-PD-3 容器腿落地（第 2b 棒 2026-12-15；只增不改）

- (a) **映像缺席自動建置**：`linuxleg.run_leg` 缺標籤時 `build_image(capture=True)` 一次；建置可上網、**執行**仍 `--network none`；建置失敗＝skip `build_failed`＋stderr 末 30 行，計入 `uncovered`，不再有靜默 `no_image`（`auto_build=False` 才保留舊行為，僅測試用）。`REASONS` 增 `build_failed`／`workflow_unreadable`／`sidecar_failed`。
- (b) **容器腿總成** `container_legs.run_container_legs`：依 `cimap.triggered_units` 觸發的執行者決定跑 `ct:linux_unittests`（`linuxleg`）、`ct:engine_bridge`（`engine_bridge_leg`）、`ct:agentconsole_backend`（`backend_leg`）；某單位的 `ct:*` 執行者沒真的跑（skip 且非 `no_affected`）或執行者為 `none:*` ⇒ 該單位入 `uncovered`；對應表讀不到＝`cimap/unreadable` 也入 `uncovered`。`merge` 末行：任何腿結局型別都補 `uncovered=0`（`merge.py` 的 `setdefault`），容器總成照實印 `uncovered_units`。
- (c) **engine-bridge 腿**（AT-CI-12-1）：ruff／pytest 步驟、PG 映像與 env 逐字取自 workflow（`engine_bridge_leg.read_spec`）；PG sidecar 在 `--internal` 私網，測試容器 `--network container:<pg>`，來源以候選 clone 的 `git archive HEAD` 解到 tmpfs（`cp -a` 整棵經 Windows 綁定掛載 5 分鐘以上，實測棄用）；預設 `gate`（`AUTOSDD_ENGINE_BRIDGE_LEG_MODE`）。映像 `tools/act/Dockerfile.engine_bridge_leg`，標籤＝`autosdd-engine-bridge-leg:<Dockerfile＋兩份 pyproject 內容 sha12>`。
- (d) **backend 腿**（AT-CI-12-2 取「可行」支）：實測 Gradle 容器掛 docker.sock＋`host.docker.internal` 跑 Testcontainers，2583 測試、牆鐘 7 分 39 秒（輸出座標見 SD 報告 `ci_detect_gap_2b_report.md`）；`ct:agentconsole_backend` 保留，不登記 `none:no_local_toolchain`。本腿**執行期有網路**（Gradle 依賴；CI 同）且掛 docker.sock（容器可操作本機 Docker），故預設 `observe`（`AUTOSDD_BACKEND_LEG_MODE`），來源只以唯讀 tar 掛入。
- (e) `autopilot.py linux-image build` 同時預建 Linux 與 engine-bridge 兩映像，末行 `LINUX_IMAGE_VERDICT=<s> tag=<t> engine_bridge=<s> engine_bridge_tag=<t>`；任一非 built／exists 則 rc 1。
- (f) 對應測試（`tools/tests/test_autopilot_merge.py`）：`EngineBridgeLegTest`（AT-CI-12-1、MU-PD-9）、`BackendLegTest`（AT-CI-12-2）、`ContainerLegsAndUncoveredTest`（AT-CI-11-2／11-3、MU-PD-7／8）。

### 10.6 SD 增修 2026-12-30：§10.3 七支案例落地（OI-20261210-023；只增不改，§10.3 原列不刪）

案例檔 `tools/lib/realverify/cases/autopilot_pd{,_legs,_lib}.py`，家族 `autopilot-pd`；判決三態為純函式，單元層 `tools/tests/test_realverify_autopilot_pd.py`。與 §10.3 原列不同處如下（以現行程式為準）：

| 原列 | 落地做法 | 理由 |
|---|---|---|
| PD1～3 | 真 `git push` 到拋棄式 bare remote（`<設定根>/pd/`），clone 基準＝本機 `main`；慢層照實跑，只沿用既有縫 `AUTOCLAUDE_PUSH_PYTEST_ARGS` 縮限 AutoClaude leg | 整合層沒有「只跑某一條 leg」的測試縫；分支上未重釘行數基線的新檔會讓根層全套紅 |
| PD1 | 修復前版本＝反套 `41a31a87` 對 `sideeffect_lib.py` 的變更；遠端播種在壞版，推修好版＝放行面 | 兩面的變更集都恰為該檔 |
| PD3 | 「macOS 專屬路徑」取 `tools/install_mac_nightly.sh` | macos-compat-ci 的 paths 與其他 workflow 大量重疊，沒有只觸發 macOS 的路徑；`**/*.sh` 只在 macos-compat-ci |
| PD4～6 | 不跑整個 `autopilot merge`：獨立子行程呼叫 `container_legs.run_container_legs` | 整個 merge 會跑全套又推 GitHub 預跑 |
| PD4 | 「`uncovered=0`」改為「容器腿單位（覆蓋表內有 `ct:*` 執行者者）不在 `uncovered_units`」；斷網改為 Dockerfile 追加 `RUN false` 讓建置失敗 | 現況有數個單位本來就沒有本機執行者（`none:*`）；壞 Dockerfile 是確定性的建置失敗，不必拔網路 |
| PD5 | b80e3cea 已不在物件庫（改寫前的提交）；壞版＝反套 `1ed47f31` 對 `orchestrator.py` 的變更、保留現行回歸測試 | 同一修復的現存提交 |
| PD6 | 不用 68829fc6 原樣當紅版：CI 42820053546 紅在 `AT_965_5_1`，已查明是迷你 Bridge 遲到寫入的競態（修復 `3a0d285d`，`Ciwait_History` 列 F05），本機重放不保證紅。壞版＝反套 `3a0d285d` 的 `minibridge/`、保留其回歸測試 `aRequestStillDelayed…`，紅在同一步驟（`gradlew clean build` 的 `:test`） | 「紅在指定測試」要可重現 |
| PD7 | 「與 43 筆母體對得上」改為「`CI_PD` 三桶合計＝看板現值 14 天窗內 main 推送紅 job 數」 | GitHub 執行紀錄已過保存期、部分已刪除 |
### 10.4 修復不留後遺症三問：同 APD §22.6。

> 2026-12-30 修訂（OI-20261229-003）：E2E-CI-30 神諭含排隊超過 6 小時的列。
