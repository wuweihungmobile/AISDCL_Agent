# ADR-XPLAT-004：Token 額度續航協定（quota endurance）

- **狀態**：Accepted（R79）
- **日期**：2026-08-07
- **取代／被取代**：無。與 ADR-XPLAT-001/002/003 無重疊（那三支管跨平台面，本支管 harness 額度）
- **落地物**：`.claude/hooks/context_budget_guard.py`（純判讀）、`tools/session_resume_planner.py`（CLI／編排）、
  `tools/tests/test_context_budget_guard.py`（回歸鎖）。**本協定新增檔案數＝0**（本 ADR 除外）
  > 🔴 **「新增檔案數＝0」是本協定的自我約束，不是 repo 規則——不要把它讀成硬規則。**
  > repo 的硬規則只有 `DEF-101-561③`「禁新增**鎖檔**（`tools/tests/*`），只准合併／刪除」那一條；
  > 「不新增任何檔」是本 ADR 自己選的（理由見 §3 那一列：`tools/` 新增 `*.py` 會同時污染 ruff／
  > LOC 棘輪／`_script_scan_surface` 三個面）。**同輪其他包並未遵守它**（例如新建了
  > `tools/lib/skip_group_policy.py`、`tools/probe/misstep_attribution.py`、
  > `tools/probe/xplat_injection_matrix.py`），那不是違規。
  > **代價要照實記**：R79 四方複審實測，遵守它讓 `tools/session_resume_planner.py` 一度只剩
  > **1 行**餘裕（`guardrail_cli` 那一格）。複審後修復包用**壓縮表達**收回餘裕（長 WHY 由 docstring
  > 改成 `#` 註解——`count_loc` 計 docstring、不計註解行，這是 `AutoClaude/tools/check_loc_budget.py`
  > 自己的 TIER-WARN 指引，內容一字未刪），**沒有調高任何門檻**。
  > 但那只是止血：真正的修法是把續航編排抽成 `tools/session_endurance.py`、planner 退回
  > 「量水位＋產任務書＋CLI 分派」。已具名登記在 `R79_HANDOFF.md` §4.3。
  > 現查餘裕：`& $p "$r\AutoClaude\tools\check_loc_budget.py"`（看 `[ROOT-TOOLS-WARN]` 那一格）

---

## 1. 背景：一個今天真的發生過的事故

2026-08-07 約 09:30，七個 subagent 同時啟動，**16 秒內全數失敗**，逐字：

```
You've hit your session limit · resets 9am (Asia/Taipei)
```

主 session 仍活著（仍能跑工具、寫檔），但**沒有任何機制知道該等多久、也沒有任何機制會在額度回來時把工作接回去**。
SA 量到的等待分布說明浪費在哪：那次撞線在台北 08:44、訊息說 09:00 恢復（**只需等 16 分鐘**），
而下一則成功回覆是 **62 分鐘**後——**46 分鐘純粹在等人**。要自動化收回的就是這 46 分鐘。

既有機制全部不適用，逐項實查：

| 既有物 | 為何接不上 |
| --- | --- |
| AutoClaude Kernel 的 Token Guard（≥80% compact／≥90% checkpoint ＋ `scheduled_resume_at`） | 它守的是**被驅動的那個 CLI 的 PTY**，與 Claude Code session 自己零接線。它的 `time.sleep()` 睡在本 repo 自己的 Python 行程裡，而我們的等待必須發生在 harness 的行程裡 |
| `context_budget_guard.py` 的 75/90 線（R92 訂正：已改 **84/94**，見 ADR-XPLAT-008） | 那是 **context 水位**（分母＝window）。額度耗盡當下水位只有 ~18%，四道放行條件會全數放行 |
| `CronCreate` | `CronList` 標 `[session-only]`。R59 已踩過並寫進 CLAUDE.md |
| `ScheduleWakeup` | `delaySeconds` clamp 到 [60, 3600]；**且它不寫磁碟、沒有可查詢的登錄、沒有 `NextRunTime`** ⇒ 沒有任何憑證，事後無從得知它排到了沒有——與 R59 那次事故同形 |
| CLAUDE.md〈Token 將耗盡時的 SOP〉 | 純散文。本 repo 已反覆實證純文件約束對當下的模型零攔阻力 |

---

## 2. 決策

**額度耗盡時：從錯誤訊息觀測 reset 時刻 → 排一支一次性 `schtasks` → 到點由確定性的 Python 探測 →
通了就續跑／沒通就依新觀測的時刻重排／月度上限就硬停並叫人。等待期間零 token、終端可關、機器可睡。**

### 2.1 reset 時刻**只能觀測，不能算**（本 ADR 最關鍵的一條）

R79 立案量測：全庫 1,180 支逐字稿掃出 **7 個相異** reset 值。
🔴 **R80 重量（母體長大了，結論不變且更強）**：1,579 支逐字稿、**10 個相異值**
（新增 `1:50am` 46 筆、`6:50am` 14 筆、`7:40pm` 2 筆）。**沒有一個落在 5 小時的固定格點上**，而且 15 個
相異撞線 episode 的實際等待窗**沒有一個超過 5 小時**（最長 4.2 小時）⇒ 它是滾動視窗、
錨在該區塊第一次用量。逐筆量測見 §2.7；**這些數字是量測值不是常數，要對照就重跑
`tools/probe/reset_window_distribution.py`**。

因此 `DEFAULT_AT_EXPR = "(Get-Date).AddHours(5)"` 是缺陷：它把一台機器的偶然事實寫成常數（R73 同型）。
更難看見的是它的失效**不會轉紅**——排程會成立、`NextRunTime` 也拿得到、取證規則照樣綠，
只是它**醒在錯的時間**。這是「憑證存在、但憑證不回答那個問題」。

⇒ `parse_reset_at()` 解不出時間時回 `None`，呼叫端一律**拒絕武裝**，
**不准**退回「假設 5 小時」（`relay_problems()` 對 `reset_source` 非觀測值一律判紅）。

### 2.2 S1（session 額度）與 S2（月度支出上限）必須分開

實測計數：`session limit` **151** 筆／`monthly spend limit` **71** 筆（＝32%）。
兩者的字面前綴同為 `You've hit your `，只比對前綴的分類器會把那 71 筆判成可等待
⇒ 排一支永遠不會成功的工作、每次觸發燒一次探測，而真正該做的事（叫人提額）一直沒發生。
這是本協定**最貴的一種誤判**，故 `classify_limit()` 的判讀順序把 spend 排在 session 之前，
且 `LIMIT_UNKNOWN` 一律 fail-closed（不重排）。

### 2.3 分層：只有一層是自動的

| 層 | 機制 | 憑證 | 終端可關？ |
| --- | --- | --- | --- |
| **L0 觸發**（R79 補洞包新增，見 §2.6） | SessionStart hook 自動 `--arm-sentinel` | `NextRunTime` ＋ JSONL 痕跡 | ✅ |
| **L1 武裝**（session 內，一個回合，零等待） | `--arm-endurance` | `NextRunTime` | — |
| **L2 自動**（唯一撐得住的） | `schtasks` ＋ `--resume-tick` | `NextRunTime` ＋ JSONL 痕跡 | ✅ |
| **L3 地板**（永遠成立） | `%TEMP%` 的任務書＋狀態塊，含 `claude -r <sid>` | 檔案本身 | ✅ |

**L3 是進入等待的前置條件**：寫不出任務書就直接放棄並大聲說做不到，不准假裝在等。

### 2.4 狀態只有一個家

續航狀態嵌進**既有的可重啟點任務書**（`%TEMP%\autosdd_resume_plan_<sid>.md`），
用兩行字面 sentinel 夾一段 JSON。一份檔、兩個面：人讀六節、機器讀那一塊。
解析走「找 sentinel → `json.loads`」的子字串掃描，**不解析 markdown**（有人調一個標題不該讓狀態讀不出來）。

「沒有武裝過」與「武裝過但狀態壞了」必須分得開（`has_relay()` vs `parse_relay()`）——
這是「量不到 ≠ 量到零」在狀態檔這一層的形態。

### 2.5 無人看管的那一跑：續跑**預設關閉**

`claude -p -r` 是全自動、沒有人在迴圈裡，而任務書的〈禁止事項〉是散文，對 print 模式的模型一樣零攔阻力。
故：**醒來那一跑預設只做「探測 ＋ 留痕 ＋ 通知」**，真的續跑要在武裝時顯式帶 `--allow-resume`
（該選擇記進狀態塊，事後查得到）。
昂貴的那部分（等 5 小時、知道額度什麼時候回來）兩種模式都完成；被關住的只有最後那個模型回合。

> 🔴 **未解**：`--allow-resume` 開啟時，要不要用 hook 機械擋掉 commit/push？

### 2.6 預防性哨兵：補上**觸發層**（R79 補洞包；本節是對 §2.3 那張分層表的修正）

§2.3 把 L1 武裝寫成「session 內，一個回合，零等待」，讀起來像是已經解決了。**它沒有**——
L1 是**手動**的，而本輪在協定落地的**同一天又撞了一次額度，協定一點作用都沒有**。三層根因：

| 層 | 缺口 | 為什麼 §2.3 那張表看不出來 |
| --- | --- | --- |
| **觸發** | 沒有任何東西會去按 `--arm-endurance` | 那張表只描述「按下去之後會發生什麼」，沒有一欄在問「誰按」 |
| **偵測** | 額度耗盡**不是工具呼叫失敗**，是 API 層失敗 ⇒ PreToolUse／PostToolUse 一次都不會被叫到 | 全 repo 唯一的事中觀測面是 hook，而這件事在 hook 體系裡**沒有觸發點** |
| **形態** | 這是「機制蓋好沒接電」的第三次復發（R77 PKG-GUARD 有前例） | 覆盤只看「功能對不對」，不看「有沒有東西會自動去用它」 |

實測逐字（撞線後補跑 L1）：`rc=1`／「觀測到的 reset 時刻 … 已經過去 … 沒有東西需要等」。
判斷是**對的**——但它暴露了設計缺口：`--arm-endurance` 只在「已撞線且 reset 尚未到」那個很窄的
時間窗裡有用，**而那個窗恰好是沒有人會去用它的時候**。

#### 關鍵洞察（整個哨兵成立的原因）

> **探測是為了知道「額度回來了沒」——那件事只能問伺服器；
> 但要知道「額度撞了沒」根本不用探測——讀逐字稿就行，成本是零。**

這個不對稱讓「還沒撞線就先掛著」變得可行：平時每次醒來只讀檔（零 token），
只有真的撞線那一次才花一次探測（~32K tokens）。對照被否決的 `ScheduleWakeup` 接力
（§3 第一列）：那個方案**每次**醒來都要花一個模型回合（實測 ~20.7 萬 tokens），
所以它才被迫把間隔拉到 50 分鐘——成本結構不同，取值就不同。

#### 哨兵四分支（`sentinel_decide()`，純函式）

| 分支 | 條件 | 動作 | 成本 |
| --- | --- | --- | --- |
| `arm_reset` | 有未處理撞線、reset 尚未到 | 目標時刻仍是 reset＋skew，但下一次叫醒最晚一個巡邏間隔（`--sentinel-tick`），每次量一次額度以偵測提前重置，同一個 reset 至多提早續跑 2 次（見下） | 零 token |
| `probe` | 有未處理撞線、reset 已過 | 花一次探測，之後交棒 `--resume-tick` 既有機器 | 一次探測 |
| `patrol` | 無未處理撞線、逐字稿仍在更新 | 重排下一次巡邏 | 零 token |
| `disarm` | 無未處理撞線、逐字稿已靜止 | 自我解除並驗證真的移除 | 零 token |

外加兩個 fail-loud 出口：月度支出上限 ⇒ `escalate`（等待無效）；解不出 reset 時刻 ⇒
`escalate`（**拒絕用猜的重排**，同 §2.1）；狀態塊指的逐字稿不存在 ⇒ `escalate`
（哨兵瞎了與哨兵正常下班必須留下不同的痕跡）。

**等待中的巡邏量一次額度（OI-20261225-002；`sentinel_early.py`）**：剩餘等待 ≥60 分時，哨兵每個巡邏
間隔讀一次額度（`ruling_io.gather`：讀快取，逾 TTL 補量一次額度端點，零 token）。判決放行、任一軸
（含模型分軌軸）皆 <100%、停工標記帶撞線當時讀數時另要求下降（同 park 提前恢復的判準），且 session
靜止滿一個巡邏間隔、沒有另一駕駛 ⇒ 改判 `probe` 提早續跑。量不到一律照舊等原 reset；park 排程待命
與 harness 切斷通知兩路不走本條。需求面見 PRD R-4.1.7-7。

#### 「未處理」的判準，以及它為什麼可證

🔴 **R80 訂正這一小節的立案理由（本段以下為立案原文，僅作史料保留，不是現行判準）**：
下面那句「理由是可證的」已於同輪被實測推翻，訂正與現行判準見 **§2.8**；本段刻意原文不動，
是因為它是 §2.8 那筆 P0 的**根因原件**，改寫掉就看不出「當初為什麼會這樣寫」。

事件時間戳**嚴格大於**狀態塊裡的 `handled_through`。武裝當下把逐字稿裡最後一筆事件記成
已處理，理由是可證的：**我們此刻跑得動武裝指令，就證明額度是通的** ⇒ 已經在逐字稿裡的
那些撞線必然都已解決。少了這一格，哨兵會每 15 分鐘對同一筆早就結案的撞線探測一次。

#### 兩個閾值都是**量出來的**，不是挑的

- `SENTINEL_INTERVAL_SECONDS = 900`：立案時的依據是「實測那次真實撞線 08:44 撞、訊息逐字
  `resets 9am` ⇒ hit→reset 只有 **16 分鐘**，間隔必須小於它」。
  🔴 **R80 訂正這個依據（結論不變、理由過期）**：以全庫 1,579 支逐字稿重新量測（見 §2.7），
  hit→reset 的最短值是 **0.5 分鐘**、次短 11.4 分鐘，15 個相異撞線 episode 裡有 **4 個 ≤16 分**。
  也就是 900 秒**並不小於已觀測到的最短窗**，原句的字面已不成立。
  但「間隔要小」這個方向仍然對，且後果比原句寫的輕：間隔大於某個窗時，那一次走的是
  `probe` 而不是 `arm_reset` ⇒ **代價是一次探測（~32K tokens），不是失效**。真正被間隔決定
  的量是「reset 之後最壞多久才會有人動作」≈ 一個間隔。詳細取捨與為何**不**改成 50 分鐘見 §2.7。
- `SENTINEL_IDLE_SECONDS = 21600`（6h）：立案理由是「必須大於一個完整額度視窗（5h）」。
  🔴 R80 附註：§2.7 的量測顯示實際等待窗最長只有 **4.2 小時**（253.2 分），所以 6h 對「等額度
  期間不要把自己拆掉」有充裕餘裕；這一格**不動**（餘裕大不是缺陷，而縮小它沒有任何好處）。
  兩者的方向都由 `tools/tests/test_context_budget_guard.py::SentinelDecisionTest` 釘住。

### 2.8 「已處理」必須是**證據**，不是推論（R80 P0；§2.6 那格判準的訂正）

§2.6〈「未處理」的判準，以及它為什麼可證〉逐字寫著：

> 武裝當下把逐字稿裡最後一筆事件記成已處理，理由是可證的：**我們此刻跑得動武裝指令，
> 就證明額度是通的** ⇒ 已經在逐字稿裡的那些撞線必然都已解決。

🔴 **那句「理由是可證的」本身不成立，而它是本輪 P0 的根因。** 武裝走的是
`--arm-sentinel`：一個**純本機 subprocess，零 API 呼叫**。額度早就見底時它照樣跑得動、
照樣把撞線標成已處理。這個推論**恆真且與額度無關** ⇒ 它證明不了任何事。
代價已實際發生（E12）：撞線後 2 分鐘 `handled_through` 就越過了那筆事件，此後每一次
巡邏都「合法地」判 patrol，機制全程正常運作、只是守著一個假前提。

**訂正後的判準（判準 D）**：額度是**帳號層級**的資源，所以「額度在某時刻之後是通的」
唯一的硬證據，是那之後**真的出現過一則成功的 API 回應**——
`type=assistant` ＋ 真 model（非 `<synthetic>`）＋ **有 `message.usage`**。
`usage` 那一格是關鍵：它是伺服器真的計費回來的痕跡，harness 自己合成的錯誤訊息沒有它
（少了這個條件，撞線記錄會自己證明自己已解決）。

三處連動修正，全部落在 `context_budget_guard`（它結構上不能 import 別人 ⇒ 偵測知識的唯一家）：

| 面向 | 舊 | 新 |
| --- | --- | --- |
| 事件來源 | `latest_limit_event`：只掃**主逐字稿**、只取**最後一筆** | `unhandled_limit_event`：主檔＋`<sid>/**/*.jsonl`（subagent），取**最早一筆未處理** |
| 「已處理」 | 與 `handled_through` 比時間戳（來自上面那個假推論） | 與**全域最後一次成功回應**比（判準 D，假陽性實測 0.0%） |
| 存活判準 | 只看主逐字稿 mtime | 取全 session 最新 mtime（扇出時主檔可能很久沒被寫 ⇒ 忙碌 session 會被誤判閒置而**自我解除**）。🔴 R214 訂正：mtime 判準已由 §2.10 取代為對話記錄 timestamp（DEF-200-560；此列為 R80 當時的歷史對照，原文保留） |

**為何取最早而不是最後一筆**：同一次停機裡每個 subagent 都會留一筆，最早那筆才是真正的
撞線時刻（其餘離 reset 更近）；而要拿它的 reset 時刻去排程，取錯就排錯時間。
**為何 `latest_limit_event` 不刪**：它仍是 `--arm-endurance` 手動路徑的來源，且本輪的
回歸鎖拿它當**控制組**（證明新舊判準真的不同，否則測試沒有鑑別力）。

〈存活門檻〉現況照實寫：`SENTINEL_IDLE_SECONDS = 21600`（6h）**是有門檻的**，
本次三筆 patrol 的 idle 為 5,949／6,850／7,750 秒（≤2.15h）⇒ 判「還活著」符合門檻、
**不是**漏設。真正的缺陷是上表第一、二列，不是這個門檻，故本輪**不動它**（§2.6 已論證
它必須大於一個完整額度視窗；實測最長窗 3.6h，6h 有餘裕）。

成本閘：subagent 掃描面以檔案 mtime 24h 為窗（`session_transcripts`）。它是**成本閘不是
判準**——一筆「比全域最後成功回應還新」的事件不可能出現在 24h 沒被寫過的檔裡，而母體
已有 1,500+ 支檔、哨兵每 15 分鐘跑一次。回歸鎖對這個參數帶雙邊斷言。

### 2.7 「五小時要怎麼度過？是不是每 50 分鐘喚醒一次？」（R80；掌舵者提問）

原問題逐字：「Claude Code 同 session、同一個 token 池、單次上限 1 小時，Reset 時間五小時，
要如何度過五小時要考慮，是否可以每 50 分鐘喚醒一次（當然還需要有剩餘 Token 才能做）」。

#### 先推翻問題裡的前提：**沒有「五小時」這回事**

量測器＝`tools/probe/reset_window_distribution.py`（R80 落地。**它本身就是本節的取證規則**：
R79 已判過一次同型失誤——R77 宣稱「每輪重跑分群」卻沒留下可重跑的產物，於是那個要求
結構上做不到、數字被當常數引用了五輪。逐筆輸出是可 diff 的 jsonl，預設落系統暫存）。
母體＝本機 `~/.claude/projects/**/*.jsonl`；撞線指紋與 reset 解析一律沿用
`context_budget_guard` 的既有實作，不另寫判準。**R80 當回合實測**：

| 量 | 值 |
| --- | --- |
| 逐字稿母體 | 1,579 支 |
| harness 合成事件分類 | `quota_session` 152／`quota_spend` 99／`transient` 6／`unknown` 1 |
| session-limit 事件 | 152 筆，**152 筆全部解得出 reset**（解析率 100%） |
| reset 字面相異值 | **10 個**：`1:50am`(46) `3:50am`(4) `4am`(55) `6:50am`(14) `9am`(8) `11pm`(3) `12:20pm`(8) `12:30pm`(6) `6pm`(6) `7:40pm`(2) |
| 相異撞線 episode | **15 個**（以 reset 時刻分群——一次撞線會在 16 秒內讓每個 subagent 各留一筆，最大一群 46 筆） |
| **episode 停機時長**（自最早撞線起算） | **min 0.5 分／median 59.8 分／max 253.2 分（4.2 小時）** |
| 單一觀測者看到的最短窗 | min 0.5 分／median 57.9 分／max 251.1 分 |
| 超過 5 小時的 episode | **0 個** |
| ≤16 分 / ≤50 分 | 4/15 ／ 7/15 |

> 本表含 R80 當天新增的兩個 episode（`resets 1:50am` 與 `resets 6:50am`）。**數字每次重跑都會變**，
> 這正是它必須是腳本而不是散文的原因。

> 🔴 **兩個量必須分開，而它們的方向很容易寫反**（R80 落地時第一版就寫反了，訂正記在
> `episodes()` 的 docstring 裡）：`minutes = reset − hit`，所以**最早**撞的那一筆值**最大**。
> 「這次停機多久」＝取 max（第一個人撞到牆算起）；「一個剛醒來的哨兵最壞只剩多少時間
> 可反應」＝取 min。兩者回答不同問題，混用會讓下面的取捨算錯邊。

> 🔴 §2.1 原記「全庫 **7** 個相異 reset 值」——R80 實測是 **9** 個（新增 `1:50am` 46 筆、
> `7:40pm` 2 筆）。§2.1 的**結論完全不變且更強**：9 個值仍然沒有一個落在 5 小時格點上，
> 而且 episode 級最大等待只有 4.2 小時 ⇒「滾動視窗、只能觀測不能算」再次被證實。
> 這個數字是**量測值不是常數**，每輪重跑即可，不得被引用為常數。

⇒ 「要度過五小時」這個問法本身就是那個被 §2.1 否決掉的固定視窗假設的殘留。
實際要度過的是**一個未知長度的窗：中位數約 60 分鐘、最壞約 4.2 小時、最好 30 秒**。
15 個 episode 裡**沒有一個**超過 5 小時。

#### 再回答「每 50 分鐘喚醒一次」：**不採用**，三個理由都是量出來的

1. **50 分鐘這個數字是別的方案的約束外溢，不是本方案的取捨。** 它來自
   `ScheduleWakeup` 的 `delaySeconds` clamp 上限 3600 秒（§3 第一列）——為了在 1 小時上限
   內留邊際才取 50 分。schtasks **沒有這個上限**，所以把 50 分鐘搬過來是「照抄一個已被否決
   方案的參數」。
2. **它會把最壞死等時間從 15 分鐘放大到 50 分鐘，換不到任何東西。** 巡邏的成本是
   **零 token**（讀一次逐字稿 ＋ 一次 `stat`），所以延長間隔省下的是「排程器喚醒 ＋ 一次
   python 啟動」——這一側沒有需要權衡的量。對照 7/15 個 episode 的窗 ≤50 分鐘：那些窗裡
   50 分鐘的間隔會讓哨兵**整個窗都沒醒過**，額度早就回來了卻沒有人動作。
3. **「還需要有剩餘 Token 才能做」這個顧慮在本方案裡不存在**——而它正是 50 分鐘方案的致命
   傷。`ScheduleWakeup` 每醒一次是一個**模型回合**（實測 ~20.7 萬 tokens），額度斷電期間
   它自己也會被擋 ⇒ 結構上撐不過斷電。哨兵醒來只讀檔，**斷電期間照樣跑得動**，這是它能
   成立的唯一原因（§2.6 的關鍵洞察）。

#### 建議設計（＝現況，加一條可選的收斂）

**維持 900 秒固定間隔巡邏 ＋ 觀測到 reset 後精確重排。** 判準：

- 巡邏零 token ⇒ 間隔只由「reset 後最壞死等時間」單邊決定，愈小愈好；
- 下界由排程器與 python 啟動開銷決定（實測一次巡邏 < 2 秒），900 秒已在極寬鬆的一側；
- **真正消除死等的不是縮短間隔，而是 `arm_reset` 那一支**：一旦看見撞線且 reset 未到，
  它就把下一次觸發**精確排到 reset+120s**，此後與間隔無關。今天 01:40 那次實測走的正是
  這一支（`arm_reset` → reset=01:50 → 01:52 探測），死等 2 分鐘而不是 15 分鐘。
- ⇒ 間隔只影響「從撞線到**第一次看見它**」這段。要把它壓到近零得靠事件驅動，而額度耗盡
  在 hook 體系裡**沒有觸發點**（§2.6 偵測層），所以輪詢是唯一的形狀。

**不建議**的變動（記下來免得下輪重新討論）：把間隔改成自適應（例如「偵測到 session 活躍就
縮短」）。它會讓「哪一次巡邏該發生」變成一個有狀態的判斷，而這條路上每一個有狀態的東西
都已經在 `relay` 狀態塊裡有一份帳；多一個維度換到的是最壞 15 分鐘 → 幾分鐘，而代價是
一個沒有憑證的行為差異。**不值得**。

#### 接電：SessionStart hook（本節的重點，不是那個工具）

**這一次不做成「要人記得去按」的東西**。`.claude/settings.json` 的 `SessionStart` 新增一個
條目，掛同一支 `context_budget_guard.py`（第三個模式，由 `hook_event_name` 分派）。
契約：只在 Windows 動作；`AUTOSDD_SENTINEL_OFF` 一律 no-op；**恆 exit 0、不出聲、不量水位**；
註冊走 **detached 子行程**故不阻塞 session 開場（同步外呼 `powershell.exe` 註冊實測數秒，
每次開 session 都卡是不可接受的代價）。取證沒有因為非同步而消失——`--arm-sentinel` 自己
有 `NextRunTime` 憑證閘，成敗都進稽核 jsonl。

> 🔴 **superseded（2026-09-15 標記，原文不動）**：上段「只在 Windows 動作」與「SessionStart 註冊」兩句已過期——
> R83 落地 launchd 後端（`tools/lib/schedule_backend.py`）後，本條目在 Windows（schtasks）與 macOS（launchd）
> 皆動作、Linux 等無載具 no-op；R82／HELM-02 起 SessionStart 只清上一輪武裝閂鎖＋回收孤兒哨兵，真正武裝
> 延後到 PostToolUse `arm_when_earned()`。現行契約以 `.claude/hooks/context_budget_guard.py` 與
> `.claude/settings.json` 該條目 `_comment` 為準；§2.9 既有 superseded 註記只點名 §2.6 第 4 條與 §7-4，
> 未涵蓋本段，故在此補標。

> 🔴 **`.claude/settings.json` 從此不再是「本協定不動」**（§4 最後一列原本這樣寫，那是對的——
> 在寫下它的時候）。本節是一個**新決策**：額度確實不是 context，但**接電點**只能長在 hook
> 註冊面上，因為那是全 repo 唯一「session 一開就會自動跑」的地方。共用腳本、不共用門檻。

#### 已知限制（照實寫）

1. **首次武裝有一個巡邏間隔的空窗**：SessionStart 之後 15 分鐘內撞線，要等下一次巡邏才
   被看見。代價是延遲、不是漏掉（`handled_through` 不會前進）。
2. **detached 子行程的成敗，SessionStart 那一刻看不到**——只能事後查 jsonl／`Get-ScheduledTask`。
   這是為了不阻塞開場付的價。
3. **每個 session 一支排程工作**；靠 `disarm` 分支回收。若機器在哨兵下班前就關掉，工作會
   留到下次開機補跑（`StartWhenAvailable`）才自我解除。
4. **mac/Linux 完全沒有**：`run_powershell()` 在非 Windows fail-loud，哨兵整條路同樣只在
   Windows 成立（鐵律三：單平台判準不外推）。
5. **`--allow-resume` 的風險未變**（§2.5、§7-5）。哨兵只是讓「等到額度回來」這件事會自己
   發生，最後那個模型回合的授權面一個字都沒放寬。
> `claude --disallowed-tools` 存在（實查 `--help`），但它只能擋整支工具，擋掉 PowerShell 會讓續跑失去意義。
> 本輪**沒有**做這道，故預設關閉是它的替代品。這是已知缺口，不是漏看。

### 2.9 哨兵死於自己的任務書：單檔雙寫者事故與零人工閉環（R95；掌舵者 2026-08-17 立案「Token 用盡時，為何沒有啟動下一個 Reset 的喚醒機制」）

> 本節由唯讀調查包落款（PRD v2.1.5 的設計對應節）。所有「已存在」皆為當回合現查；
> 「修 1～修 4」皆**未實作**，交下一波實作包。§2.6〈已知限制〉第 4 條與 §7-4
> 「mac/Linux 完全沒有」自 R83 落地 launchd 後端（`tools/lib/schedule_backend.py`
> `StartInterval`＋`StartCalendarInterval`，該檔 86-127 行含真機實測）起已過期——
> 依本 ADR 慣例原文不動，在此標記 superseded。
>
> 🔴 **狀態標記（R95 收尾修復包，2026-08-17；依本 ADR 既有 superseded 體例，原文不動）**：上句「『修 1～修 4』皆**未實作**，交下一波實作包」已 stale——修 1～4 已於 R95 同輪由實作波落地，證據＝帳本 DEF-200-146、CrossPlatform_R95_Resume_Strategy_Evidence.md §L-4、CrossPlatform_R95_Pace_Actuator_Evidence.md §7-R95-修4（修4 以 `halt_resets_at` 具名函式實作，形狀與本清單「reset_branch 簽名擴充」不同，理由見該節）。

#### 事故時間線（Asia/Taipei；證據全部為現存痕跡，逐字／檔案:行號）

| 時刻 | 事件 | 證據 |
| --- | --- | --- |
| 08-16 ~22:09 | 哨兵武裝（launchd，900s 巡邏底盤） | resume log `sentinel_armed`，credential 逐字含「launchd gui/501/AutoSDD_Sentinel_48e5e840-…｜launchctl print rc=0（不存在時是 113）｜run interval = 900 seconds〔launchd 回讀，與請求相符〕」 |
| 22:24:58～00:40:00 | 十次巡邏**全數成功讀出狀態塊**、判 patrol | resume log 連續十筆 `sentinel_decided`「無未處理撞線；逐字稿 Ns 前仍有更新」（jsonl 住 `$TMPDIR/autosdd_resume_log_autosdd_resume_plan_48e5e840-….jsonl`） |
| 08-17 00:42 | 額度閘 halt 閂鎖 `halt@extra_usage@None` 首次落鎖；`quota_halt_actions()` 無條件呼叫 `plan_writer` → planner 預設路徑**整檔覆寫任務書骨架，RELAY 狀態塊被砸掉**；且 binding 軸無 reset ⇒ `reset_branch()`=escalate，`waker` 未武裝 | `$TMPDIR/autosdd_quota_latch.json` mtime=08-17 00:42、tiers 含 `halt@extra_usage@None`；`tools/lib/quota_gate.py:836-841`（閂鎖＋動作）、`:643`（`waker` 只在 branch==ARM）；`tools/session_resume_planner.py:1394`（`out.write_text(render_plan(...))` 無條件覆寫；`render_plan` 骨架不含 RELAY 塊） |
| 00:51:09～:11 | 收尾 subagent（`agent-aa8fd5ba…`）撞線死亡；主 session 被 task-notification 喚醒一回合，**該回合自身死於 API 層** ⇒ 主逐字稿寫入合成權威記錄——當晚最後一筆 | 主逐字稿 line 241：`type=assistant`＋`model=<synthetic>`＋逐字「You've hit your session limit · resets 3:50am (Asia/Taipei)」（timestamp 2026-08-16T16:51:11.319Z） |
| 00:55:00 | 第 11 巡醒來——事件落地後 4 分鐘、唯一有機會偵測的一巡——`parse_relay()` 讀不出狀態塊 ⇒ `_abort_and_unregister()` **自我解除排程**，只印一行沒有人收得到的 stderr | launchd log 逐字「❌ 哨兵拒絕動作：任務書／狀態塊讀不出來 已自我解除排程 AutoSDD_Sentinel_48e5e840-…（rc=0）」；`tools/session_resume_planner.py:1268-1274` |
| 03:50 | 額度 reset。**機器上已無任何排程** ⇒ 空轉 | 今晨 `launchctl list` 過濾 AutoSDD_Sentinel_ 零註冊 rc=1；`~/.autosdd/traces/autosdd_sentinel_bootout_AutoSDD_Sentinel_48e5e840-….log` mtime=00:55:02（持久痕跡，證明「查不到」是**自我解除的結果**，不是從未武裝） |
| ~11:30 | 掌舵者手動回來才續上 | armed stamp `autosdd_sentinel_armed_48e5e840-….json` mtime=11:33:44（turns=76、span=48835.9s——PostToolUse `should_arm` 門檻 24 回合/600s 的重新武裝） |

00:42 觸發面歸因：00:22～00:29 其餘三支 subagent 已停筆（`subagents/*.jsonl` mtime），
00:42 唯一活著的是 `agent-aa8fd5ba…`；而 `$TMPDIR` 全部 hook 產物（ctxguard／fanout／
sentinel_armed）均只以主 session id 為鍵、無任何 `agent-*` 鍵 ⇒ subagent 工具呼叫的
hook payload 帶主 session 逐字稿，00:42 覆寫的正是本 session 的任務書。

#### 反事實：整條喚醒鏈當晚是通的，被一次檔案覆寫殺死

逐環現查：① 詞表——`quota_limits._LIMIT_MARKS` 的 `"session limit"` 命中該錯誤字串
（`tools/lib/quota_limits.py:63`）；② 形狀——line 241 正是判準要的 `type=assistant`＋
`model=<synthetic>`（同檔 165-171 行），且 `unhandled_limit_event` 掃主檔＋subagent
（§2.8 判準 D，假陽性 0.0%）；00:55 當下事件之後全域零成功回應 ⇒ 必判未處理；
③ 決策——`sentinel_decide()` 會走 `arm_reset`＝reset+120s skew＝03:52
（`tools/session_resume_planner.py:642-668`）；④ 載具——launchd 已支援
`StartCalendarInterval`（R83-B）；⑤ 選路——`choose_resume_route()` 三態＋
`_run_resume` 的 `claude -p -r`（同檔 1072/1105-1145）。
**缺的不是任何一環的能力，而是哨兵活到 00:55 的資格。**

#### 根因（三層主因＋一層次因）

1. **單檔雙寫者（主因）**：任務書一支檔兩個寫者——哨兵的 RELAY 狀態塊
   （`write_relay()`，替換式、保結構）vs 骨架產生器（planner 預設路徑，整檔覆寫、
   不保 RELAY）。額度閘 halt（`quota_gate.py:839`）與 prepare（`:649-660`）帶的
   `plan_writer`（`.claude/hooks/context_budget_guard.py:680` `write_resume_plan` →
   planner 預設路徑）在哨兵武裝期間觸發即摧毀狀態塊。
2. **讀不出狀態塊＝fail-quiet 自我解除**：`_sentinel_tick` 的 abort 分支只拆排程＋
   寫痕跡＋一行 stderr（launchd job 的 stderr 沒有人收）——不 `escalation.alert`、
   不自癒、不重巡；且三種失效（檔不存在／沒有狀態塊／JSON 壞掉）痕跡同形
   （`_resume_tick` 分得開，`_sentinel_tick` 沒分）。「主 session 活著但帳號級撞線」
   這一格的**唯一**機械物，在最需要它的那 4 分鐘把自己拆掉。
3. **解除後結構上無人 re-arm**：重新武裝依賴該 session 的 PostToolUse
   （`sentinel_lifecycle.maybe_arm`），而撞線後 session 發不出任何工具呼叫。
4. **次因（另案修）**：halt 武裝分支以 binding 單軸決定（`quota_messages.reset_branch`
   75-88 行）——本案 binding=extra_usage、resets_at=None → escalate-only；但
   five_hour 軸 03:50 reset 後工作實際可續（今晨實證：額度快取 session/five_hour 18%）。
   多軸情境下「binding 無 reset ⇒ 只能等人」是假的。

#### 三個候選觸發點的取捨（判準：最少新增件數、最大覆蓋）

| 候選 | 判定 | 理由 |
| --- | --- | --- |
| (a) 哨兵巡邏判準擴充認得 subagent 撞線 | **改形採納**：辨識面已存在（§2.8 判準 D 本來就掃 subagent，本案逐環驗證全通），缺的是**哨兵存活** ⇒ 主修改為「骨架寫入保 RELAY」＋「abort 分支自癒＋fail-loud」。0 新檔、2 個函式 | 反事實節五環現查 |
| (b) PostToolUse／task-notification 層攔截撞線字串當場排程 | **否決** | 結構不可能：撞線是 API 層失敗，那一刻沒有工具事件（§2.6 偵測列的既有結論）；task-notification 抵達後的 assistant 回合自身死於 API 層，PostToolUse 同樣不觸發（本案實證：00:51:10 通知落地後零 hook 事件）。能做的只剩「預測性掛哨」——那就是哨兵本人，不是新觸發點 |
| (c) 主 session halt 閂鎖（`quota_halt_actions`）擴充 | **次要採納**（修 4：多軸 reset 選擇），不能當主觸發 | halt 動作只在「session 還跑得動工具」時可達；本案 00:42 它跑到了，卻因 escalate-only 分支沒武裝；且撞線常發生在最後一次工具呼叫**之後** ⇒ 覆蓋面天生不完整 |

#### 閉環設計（修 1～修 4 合起來才是「零人工」）

```
任一層級撞線（主 session API 回合／Task subagent／workflow agent）
  │ harness 寫合成權威記錄進逐字稿（磁碟；已存在）
  ▼
哨兵巡邏（launchd StartInterval 900s 底盤／schtasks；已存在）
  │ 修1：任務書骨架重寫必保 RELAY 塊 ⇒ 哨兵讀得到自己的狀態（存活）
  │ 修2：狀態塊讀不出 ⇒ 先以 CLI 引數＋任務書檔名重建最小狀態塊、續巡（自癒）；
  │      重建不了才解除，解除必經 escalation.alert(loud=True)；三種失效痕跡分形
  ▼
unhandled_limit_event（判準 D；已存在）→ sentinel_decide=arm_reset（已存在）
  ▼
launchd StartCalendarInterval＝reset+skew（已存在，R83-B）｜Win schtasks -Once（已存在）
  ▼
到點醒來 → probe 一次探測（已存在）→ choose_resume_route 三態（已存在，Pkg-D）
        → claude -p -r <sid>（已存在）
  （修4：halt 武裝分支改取「≥halt 各軸中最早的 reset」，僅全軸皆無 reset 才 escalate-only）
  （修3：武裝／自癒／解除每步落痕跡且出聲——armed stamp、bootout log 已存在，
        缺的是 abort 分支的 alert 接線與派工面可見性）
```

憑證紀律（沿用 §6 與 CLAUDE.md〈反事後諸葛〉）：mac＝`launchctl print gui/501/<label>`
的 rc（不存在＝113）＋ plist 路徑回讀＋ calendar descriptor 回讀（launchd **從不**提供
NextRunTime，rc 才是憑證）；Windows＝`NextRunTime` 非空值。宣稱「已武裝」的每一處都
必須落這兩種憑證之一。

#### 交付下一波實作的工作清單（本包唯讀，僅落款設計）

| # | 改哪支檔 | 鎖的持有面（常數／史料／消費端） | 規模 | 測試要求 |
| --- | --- | --- | --- | --- |
| 修1 | `tools/session_resume_planner.py`（main 預設寫出路徑 :1388-1394：寫骨架前先 `parse_relay` 舊檔，有狀態塊則寫完骨架後 `write_relay` 回填） | 常數 `RELAY_BEGIN/END`、`parse_relay`/`has_relay`/`write_relay` 皆同檔 ⇒ 單包可完成 | ~10-15 行（該檔 guardrail_cli tier 上限 750，新增需以搬史料抵銷） | 紅綠自證：對已含 RELAY 的任務書跑預設路徑 → `parse_relay` 非 None 且 state 逐格保留；紅面＝現行程式必紅 |
| 修2 | 同檔 `_sentinel_tick` :1263-1274（abort 前先嘗試以 `args` 重建最小狀態塊續巡；重建不了才 `_abort_and_unregister`，且該路徑補 `escalation.alert(loud=True)`；三種失效訊息比照 `_resume_tick` 分形） | `escalation.alert` 住 `tools/lib/quota_escalation.py`（消費端已 import）⇒ 單包可完成 | ~20-30 行（同上 LOC 抵銷） | `SentinelDecisionTest` 加分支：狀態塊缺席×逐字稿存在 ⇒ 不得 unregister；alert 有被叫到（注入驗證） |
| 修3 | `tools/session_resume_planner.py` `--pace`/`--check` 輸出面加「哨兵活性」欄（armed stamp vs `launchctl list`/`Get-ScheduledTask` 現查對比，不一致即出聲） | 讀數層 `schedule_backend.select()` 已有查詢原語 ⇒ 單包可完成 | ~15 行 | 斷言不一致時輸出含警語；一致時安靜 |
| 修4 | `tools/lib/quota_messages.py` `reset_branch`（簽名擴充：收全軸、取 ≥halt 中最早可 reset 軸）＋ `tools/lib/quota_gate.py:836-841` 呼叫端＋`binding_resets_at` 消費端 | 🔴 常數（quota_messages）＋消費端（quota_gate、context_budget_guard 訊息）＋測試（test_quota_policy.py）**跨三檔** ⇒ 依鐵律七不得拆給並行包，單包整案 | ~30 行 | 紅面＝本事故重演：binding=extra_usage@None 且 five_hour@+3h ⇒ 必須 arm 而非 escalate；全軸無 reset ⇒ 仍 escalate |

🔴 前置協調：`sentinel_lifecycle.py`／`session_resume_planner.py`／`context_budget_guard.py`
現正由收尾包終驗中——實作波動工前先與收尾窗口對時序，不得並行同檔。

#### 誠實劃界

- 睡著的 Mac 仍不會醒（§2.6 已知限制 4 之後段、CLAUDE.md〈mac 已知邊界〉）：本設計
  交付的仍是「醒著必動作＋失效可偵測」，不是「必然喚醒」。
- 修 1 之後任務書仍是雙寫者（只是兩個寫者都保 RELAY）；徹底解法（狀態塊分檔）動
  `guard.PLAN_PREFIX` 持有面，與 §3「任務書搬家」列同型 ⇒ 列為候選不採。
- 00:42 觸發面歸因依據是排除法＋鍵名普查（上表下方那段），不是直接痕跡（halt 閂鎖
  不記 session 與觸發工具）；修 4 實作時應讓閂鎖多記 `session_id` 與 `tool`，把這種
  歸因從推理變成讀檔。

### 2.10 自願停機後的喚醒：活動判準＝對話記錄；harness 2.1.303 的三種限額記錄（R214；DEF-200-560～562）

2026-10-21 03:55 主控依 harness 寬限提示自願收尾，額度 04:00 回來，哨兵 04:10～07:55 巡邏 16 次全判 `patrol`（「逐字稿 N 秒前仍有更新」），沒有人叫醒它。三根因：

- **RC-A（DEF-200-560，P1）**：「還活著」讀檔案 mtime；harness 閒置時每小時追加無 timestamp 的 `cost-state`／`last-prompt`／`file-history-snapshot`、收尾後寫 `system/away_summary` ⇒ mtime 永遠新。`halt_verdict` 的「兌現時刻後仍有活動 ⇒ 已自行續跑」與 6 小時自我解除同病。
- **RC-B（DEF-200-561，P2）**：repo 根 `.env` 的 `AUTOSDD_RESUME_OFF=1` 讓本機每支哨兵都寫 `allow_resume:false`（額度回來只探測、不續跑），簡報與 `--pace` 都不說。
- **RC-C（DEF-200-562，P2）**：偵測面只認 `type=assistant`＋`<synthetic>` 與 `resets 9am`；寬限提示（user，`usageLimitNote:"wrap_up"`）、切斷通知（system，`continuing automatically at <時刻>`）、續接記錄（`auto-continuation`／`Usage limit reset`／`usageLimitNote:"release"`）都不在偵測面。

**判準**（`tools/lib/transcript_activity.py`）：活動＝**對話記錄**＝`type=assistant`（含 subagent 檔）的 timestamp，或 `type=user` 且 `origin.kind` 為 `human`／`auto-continuation` 者的 timestamp。不算：寬限提示（`isMeta`、無 `origin`）、tool_result 型 user、`type=system`（含 `away_summary`）、`attachment`、無 timestamp 的 `cost-state`／`last-prompt`／`file-history-snapshot`、`queue-operation`。⚠ `isMeta` 不是判準：auto-continuation 自己就是 `isMeta:true`。

**優先序**：真撞線事件 ＞ halt 標記 ＞ 寬限提示（`grace_verdict`）＞ idle。寬限提示通道獨立於既有事件那條路（它沒有 reset 時刻，塞進去會走到「解不出 ⇒ escalate ⇒ 哨兵自拆」）。新 `reset_source` 值 `harness-cutoff-notice`（harness 切斷通知自報的續接時刻，是觀測值不是猜的）登記為 `relay_machine.RESET_SOURCES` 的第 7 格。

**與 harness 自動續接共存**：harness 只在「turn 被切斷且視窗仍開」時自動續接（切斷通知→`Usage limit reset`→`auto-continuation`）；自願收尾不會。⇒ 兌現時刻之後有對話記錄＝已續跑；對話靜止不滿一個巡邏間隔不叫醒（防雙窗）；切斷通知自報的時刻未到 ⇒ `arm_reset` 排到那一刻。寬限提示之後出現續接記錄（`auto-continuation`／`release`／`Usage limit reset`）、或寬限期（`GRACE_ALLOWANCE_SECONDS`，與巡邏間隔同值）之後仍有對話＝已處理。

**落點**：新檔 `tools/lib/transcript_activity.py`（只 import `quota_limits`／`quota_messages`，不被它們、`quota_gate` 或 hook import；消費者＝planner 與測試）。`session_resume_planner.py` 與 `quota_messages.py` 皆已滿載，`quota_limits.py` 被 hook 再匯出，放進去會擴大 hook 的 import 面。逃生口說明（RC-B）住 `session_brief.escape_hatch_note`，簡報與 `--pace` 共用。

**已知邊界**：① harness 自動續接與哨兵探測之間有至多一個巡邏間隔的競態窗；② 寬限期是挑的、不是量出來的（實測收尾 40 s／91 s，無契約值）；③ `continuing automatically at` 無日期無時區（以切斷記錄當下的時刻、`now` 的時區解成下一個未發生者）；④ 寬限提示通道不看 `superseded_by`（他 session 接手）；⑤ harness 於 auto-continuation 之後 9～18 ms 再附一筆 `usageLimitNote:"release"` 記錄（isMeta、無 origin；內文「Earlier usage-limit notes no longer apply」），視為續接訊號、不是提示——`note_at` 只認 `wrap_up`，未知值一律忽略（寧可不叫醒）；此前把它當提示是 P1 誤判（QA 鏡審 F-1，已修）。逐項與真機重放證據見 `docs/06_quality/CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md`。

### 2.11 雙駕駛：harness 已續接 ⇒ 事件已處理；同 sid 另有駕駛 ⇒ 不 spawn、不續棒（R214；DEF-200-564／565／566／567）

2026-10-21 14:01～14:23（真實 sid `e9f8e2cb-c1fd-4234-8f8a-f1c546529cf1`，非構造痕跡）：harness 2.1.305 於 14:01:35 把被切斷的互動視窗自動續接（`origin.kind=auto-continuation`，9 ms 後附 `usageLimitNote=release`；名目 reset 14:00、實際晚 95 秒），哨兵 14:02:00 醒來（reset＋`RESET_SKEW_SECONDS` 120 s）、對話僅靜止 24 秒，卻判「未處理撞線」走 probe → `SESSION_RESUME`：第一支無頭 leg（14:02～14:09）與互動視窗**共用同一份逐字稿與工作樹**；leg 改了 1 個檔，relay 把它算成進度（`relay_spawned seq=1 files_changed_prev=1`），14:11 又起第二支 leg（～14:23）。兩支 leg 的 PowerShell 全被拒（DEF-200-563）。五小時額度 14:11→14:20 升 18 pp（每支 leg 以 Fable 重載 8～11 MB 逐字稿）。

兩根因（碼位為修前）：
- **RC-D（DEF-200-564）**：`sentinel_decide` 撞線分支不讀對話活性；「已處理」判準 `quota_limits.unhandled_limit_event` 只認事件後**帶 `usage` 的真 model assistant 記錄**，harness 的 auto-continuation／release user 記錄不算 ⇒ 續接後首則回應落檔前（長 turn 可達數分鐘）事件仍判未處理。
- **RC-E（DEF-200-565）**：`relay_machine` 四判準沒有「同 sid 另有駕駛」；`files_changed`（spawn 前後 `git status` 差集）把互動視窗與它的子代理改的檔也算成 leg 的進度 ⇒ 互動視窗越忙 relay 越停不下來；`--resume-tick` 路徑不經 `sentinel_decide`，`_run_resume` spawn 前沒有任何「有人在開車」的閘。

**判準（單一家＝`tools/lib/transcript_activity.py`；各層只取數、不自帶第二份）**

| 層 | 判準 | 落點 |
| --- | --- | --- |
| D2 事件已處理 | harness 續接記錄（`type=user` 且 `origin.kind=auto-continuation` 或 `usageLimitNote=release`）晚於撞線事件 ⇒ 已處理；`recovered_at = max(最後成功回應, 最新續接記錄)`。字面只有一個家＝`quota_limits.RESUME_ORIGIN`／`NOTE_RELEASE`／`is_resume_record`（`transcript_activity` 的對話判準與 `usage_limit_signals` 皆取用，不留複本） | `quota_limits.unhandled_limit_event`／`latest_resume_at` |
| D1 有沒有別的駕駛 | `driver_after(逐字稿, since, now)`＝since 之後、now 之前**第一筆非合成**對話記錄 `{timestamp, kind}`（真 model 的 assistant，或 `origin.kind ∈ {human, auto-continuation}` 的 user；`<synthetic>` 限額記錄本身、tool_result、peer／task-notification、system、attachment 都不算；含近 24 小時的 subagent 檔）。`live_driver(逐字稿, now, 事件)`＝`since` 取「事件時刻」與「一個巡邏間隔前」的較晚者 | `transcript_activity.driver_after`／`live_driver` |
| D3 哨兵 | 撞線分支在月度上限 escalate 之後、reset 判斷**之前**問 `live_driver`；有 ⇒ `patrol`（理由寫明另一駕駛與距撞線秒數）；`driver=None` 時既有五分支逐位元組同行為；痕跡 `sentinel_decided.driver_after` | `planner.sentinel_decide(driver=)`／`transcript_activity.driver_verdict` |
| D5 spawn 前閘 | `_run_resume` 在 A-PRE 之後、spawn 之前問同一個 `live_driver`，**帶錨**（`spawn_anchor`：`state["relay_prev_end"]`〔`settle_window` 排下一窗前寫入、隨狀態塊落盤，另給 2 s 收尾落盤寬容〕與逐字稿現算的未處理撞線事件時刻**兩者取較晚者**（QA 複審 R2：過期的 prev_end 不得遮住較新的撞線）；皆無 ⇒ 近期窗〔寬限／halt 路徑，以及修前武裝、狀態塊沒有 prev_end 的進行中 relay〕；痕跡 `anchor` 帶值與來源）；有 ⇒ 不 spawn、痕跡 `resume_refused_other_driver`、`route_strategy=REFUSE`、`other_driver=true`、回 1（與 A-PRE 同型，`_resume_tick` 現有三元式判 `resume_failed`） | `planner._run_resume` |
| D4 relay 第五判準⓪ | spawn 後同一份逐字稿出現 ≥2 條**鏈頭** ⇒ `state["other_driver"]`；`next_state(other_driver=)` 排在③之前（判定序 ⓪→③→④→②→①），真值表 16→32 格；新次態 `OTHER_DRIVER_STOP`：`relay_stopped why=other_driver`、loud、持久結局 `other_driver`、不續棒、重掛哨兵；`files_changed` 保留但有 other_driver 時不構成進度 | `transcript_activity.chain_heads_after`／`relay_machine.other_driver`／`next_state`／`resolve` |

**與任務書的兩處偏離（理由＝防雙保險反過來造成永不續跑）**
1. D3／D5 的「有人在開車」不是單看「事件之後有記錄」，而是**再加一個巡邏間隔的近期窗**（`HALT_QUIESCE_SECONDS`，與寬限提示「不叫醒」同一把尺）。只看事件之後：使用者撞線後戳了一下死視窗就走，那筆人類記錄永遠在事件之後 ⇒ 哨兵永遠 patrol、reset 後再也不替走掉的人續跑。D5 的 `since` 不採 `state["reset_at"]`（狀態塊的 `reset_at` 可能是上一個視窗的殘值，直接 probe 的路徑上更是空的 ⇒ 殘值會讓每次 spawn 被永久拒絕）。**修復棒二（QA 鏡審 P2-1／P3-1）**：D5 光有近期窗不夠——無頭 leg 與互動視窗寫同一份逐字稿，relay 下一窗在收窗後 `RESET_SKEW_SECONDS`（120 s）起、遠小於一個巡邏間隔，前一棒自己的記錄會被當成另一駕駛（第二棒必被拒並報假的雙駕駛警報；真實事故兩棒間隔 156 s）；首棒撞線前緊貼限額記錄的最後一則真回應同理。故 D5 帶錨（見上表 D5 列；兩錨取較晚者）；退路「now − 窗」只在寬限／halt 路徑，與修前武裝、狀態塊沒有 `relay_prev_end` 的進行中 relay 走到——後者的第二棒仍可能被近期窗誤拒（多拒不多開；下一次武裝即有錨），列為已登記殘留。
2. 鏈頭判準字面修正：任務書寫「`uuid` 不是 spawn 後任何記錄的 `parentUuid`」描述的是鏈**尾**；實測成立的是鏈**頭**＝`parentUuid`（compact 邊界取 `logicalParentUuid`）不指向 spawn 後任何記錄者。compact 邊界的 `parentUuid` 為空，不取 `logicalParentUuid` 會把單一駕駛的 compact 誤算成第二條鏈。

**實測依據（本機逐字稿，唯讀）**：把全部 155 支逐字稿中 `entrypoint=sdk-cli` 的連續段（＝無頭 leg，記錄間隔 ≤300 s 併為一段）逐一算鏈頭——119 段裡 **118 段單駕駛恰 1 條**（最長 5,152 秒；其中 bf8f13ee 含 1 次 compact 邊界，不取 `logicalParentUuid` 會算成 2 條＝把單一駕駛誤判成雙駕駛）、**1 段＝事故 e9f8e2cb 的兩支 leg（間隔不足 300 s 併為一段）恰 2 條**（一條 `sdk-cli`、一條 `cli`；不取 `logicalParentUuid` 為 4 條）。重放探針 `tools/probe/sentinel_decide_replay.py --sid e9f8e2cb-… --now 2026-10-21T14:02:01+08:00`：舊判準 `probe`（花探測＋spawn 第二個駕駛），新判準 `patrol`（D2：事件已被 14:01:35 的續接記錄處理）；把 D2 關掉、只留 D3 閘同樣 `patrol`（理由「撞線後 9772s 已有另一駕駛的對話記錄（auto-continuation）」）——雙保險各自擋得住。逐項輸出見 `docs/06_quality/CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md`〈八〉。

**〈邊界〉誠實劃界**
- 視窗開著但靜止 ≥ 一個巡邏間隔、人回來才打字的那種雙駕駛仍是 §2.10 設計面接受的風險，本輪不解（D4 只在那支 leg 跑完後停棒，最多重疊一棒）。
- D5 看不到「互動視窗在一個巡邏間隔以上都沒寫任何記錄」（例如單一長工具呼叫）的雙駕駛；D4 事後以鏈頭補。
- `uuid`／`parentUuid`／`logicalParentUuid`／`isSidechain`／`origin.kind` 皆為 harness 2.1.30x 的**實測欄位、不是契約**；任一改名 ⇒ 鏈頭數退回 0／續接記錄不辨識＝退回修前行為（fail-safe 方向：不誤停、不誤判處理）。`entrypoint`（`cli`／`sdk-cli`／`claude-vscode`）亦是實測值，故判準**不讀**它（被否決的「以 entrypoint 分辨互動與無頭」）。
- harness 自動續接時刻與名目 reset 有差（本例 95 秒）；哨兵 `+120 s` skew 剛好晚於它，窗口只有 25 秒——這是 D2 必須存在的原因，不是巧合可以仰賴。
- **`~/.autosdd/context_feed/<sid>.json` 的 `ts`（statusLine 信標，D6）不作第二訊號**。三態實測（本機，唯讀）：busy＝`ts` 與最後一筆 assistant 記錄相差 ≤1 s（14:48:54 對 06:48:54Z）；開著但無對話（本窗 19:07:52 起）＝`ts` 凍結 9 分 32 秒、至 19:17:24 才被背景任務通知事件推動一次（19:17:41 的 task-notification），**事件驅動、不是心跳**；視窗關閉＝凍結在最後一次渲染（d6dfce97 於 05:04:49 後凍結，視窗 07:54 才關，其間兩小時五十分 `ts` 不動）。結論：開著的閒置視窗與已關閉的視窗在信標上分不開，信標證不了「有人活著」，只證「某事件觸發過渲染」——不用，只登記邊界。「idle 10 分鐘」無法由子代理受控構造（主控窗須閒置），以上為自然樣本。
- **D9（DEF-200-566）hook 自動武裝的任務書落點**：hook 的 `write_resume_plan`／`arm_when_earned` 此前用 `tempfile.gettempdir()`，planner CLI 預設與 `reap_plans` 早在 2026-09-05 事故後改住 `endurance_env.plan_dir()`（持久：等額度期間系統暫存會被清）⇒ 同 sid 兩份任務書、排程 Action 各指一份（事故當日 hook 武裝指 `%TEMP%`、主控手動 `--arm-sentinel` 把 Action 改指 `~/.autosdd/plans`）。修法＝甲：hook 以 `from endurance_env import plan_dir` 取同一個家（不留第二份目錄解析；hook raw 行數 1089 不變）；`sentinel_lifecycle.gc` 預設讀 `plan_dir()`（顯式 `tmp_dir` 仍同一格，其餘痕跡仍在系統暫存）；測試圍籬 `fence_enter` 把 `AUTOSDD_PLAN_DIR` 釘進隔離根（`<root>/plans`），免得全套 in-process 的 hook 路徑把 fixture 任務書寫進真實 `~/.autosdd/plans`；`test_the_hook_and_the_cli_arm_the_plan_in_the_same_directory` 釘「兩個入口武裝出來的是同一個檔」。**舊任務書處置**：修前已武裝的 session 在該 session 內仍用 `%TEMP%` 那份（排程 Action 指它）——tick 照常讀它、**不自動搬、不砸**（免得無人回合動檔），只在痕跡 `sentinel_decided.plan_in_temp` 出聲；下一次武裝（新 session 的 hook 武裝，或任何一次 `--arm-sentinel`）以 `-Force` 用新路徑重註冊同名排程，Action 從此指向 `plan_dir()`；`%TEMP%` 舊檔不再被讀、也不被自動收（`reap_plans` 只掃 `plan_dir()`），交系統暫存清理（一次性、量有限）。已知殘留窗：修前武裝的 session 在被重新武裝之前若有人手動 `--arm-sentinel`，同事故形態仍會重現一次（兩份任務書）——量有限、不再擴大。
- **D10（DEF-200-567）任務書 §3 填入**：喚醒 prompt 要 leg「照任務書第 3 節做」，而骨架 §3 只有 `claude -r` 與 TODO（事故兩支 leg 的 handback 都記這件事，只能讀記憶檔自救）。`--arm-sentinel`／`--arm-endurance` 武裝時，同 sid 的 handback（`resume_route.handback_report`）存在且「## 下一步指令」節非空 ⇒ `relay_machine.handback_next_steps` 把該節原文填進 §3 的 TODO 位置（同一份文件、標明來源路徑與 handback mtime，並重申「宣稱不是證據」）；否則 §3 留 TODO（與修前逐字相同），武裝成功時在憑證旁印一行「⚠️ 任務書 §3 仍是 TODO…」；喚醒 prompt（`_RESUME_RULES`，SESSION_RESUME 與 FRESH 兩條路共用的唯一常數）加一句「任務書 §3 為 TODO 時，先讀 handback 與記憶檔〈可重啟點〉再行動」——只有指引、不含任何指令內容（2026-09-07 裁決「不注入 Workflow 續跑提示」仍由 `test_the_resume_prompt_never_names_a_workflow_resume_call` 釘住）。解析邊界：handback 原文若含 relay 狀態塊定界字串（`RELAY_BEGIN`），`parse_relay` 的 `text.find` 會先命中注入處——現 `~/.autosdd/handback/*.md` 命中 0 筆（理論，不加守衛）。骨架（不帶武裝旗標）一律不代填：那是人要填的欄位。

### 2.12 無人窗口是 print 模式：harness 背景等待上限、牆鐘同源、無人窗口能做什麼（R214；DEF-200-574／575；掌舵者 2026-10-31「找出根因避免、檢討架構」）

2026-10-31 11:02～11:32（真實 sid `e4142f11-9540-4830-bd1f-a8188dd9b35a`，非構造痕跡）：哨兵自 `c61e3847` 的 halt 標記於 reset 後喚醒，因該逐字稿 35 MB 超上限走 FRESH_SESSION_WITH_STATE；無頭主 agent 重驗（git／digest／docker／全套）後派兩支 Sonnet QA 鏡（任務書預算 120／150 分鐘）、寫 handback 初版、**收尾回合等完成通知**——在互動視窗這是正確形態。harness 2.1.314 在 print 模式於最後一個回合後只等背景任務 **10 分鐘**，然後把兩支鏡與一支背景 shell 全部停掉並結束行程（stderr 逐字 `Background tasks still running 10m after the last turn (…); stopping them. Set CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 to wait indefinitely.`）。relay 見 `files_changed=0` 判 no_progress（INV4 正確地沒有再 spawn），五小時額度軸 0% → 約 20%、零落地（沒有 commit／push／報告）。同一窗另發現根層全套對 `AUTOSDD_UNATTENDED` 不密閉（七紅，DEF-200-574）：無人窗口連「重驗全套綠」都拿不到，只能靠子行程清變數的隔離跑法自救。

**根因（三層，皆結構性）**
1. spawn 環境從未設 `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`；§2.5 與 `resume_route` 檔頭的「三層界住」（`max_spawns`＋1 小時牆鐘＋INV4）從未把 harness 自己的上限算進去，而它比我們的牆鐘短六倍。
2. 牆鐘 `timeout=3600` 與任務書給 QA 鏡的 120～150 分鐘預算自相矛盾：即使 harness 不殺，第 60 分鐘 `subprocess.run` 也會砍——同一個「續航救 session、死的是扇出」形態（memory `endurance-saves-session-but-fanout-dies`）。
3. 進度判準 `files_changed>0` 對無人窗口**合法能做的事**（唯讀 QA、測試證據、handback）結構上為 0：INV4 的停是對的，但痕跡上與「主 agent 沒起來」分不開，修法會被導向錯的地方。

**決策**
- 常數**單一家** `tools/lib/unattended_authz.py`：`RESUME_BG_WAIT_CEILING_SECONDS`＝4 h（注入 spawn 環境，harness 自己有序收掉）、`RESUME_HARD_WALL_SECONDS`＝4.5 h（planner `subprocess.run` 的外層硬牆，只在 harness 自己掛死時動用）、`schedule_backend.DEFER_WAIT_CAP_SECONDS`＝硬牆＋300 s（macOS 延後 bootout 上界）。三者方向鎖＝`test_context_budget_guard.py::PrintModeBgCeilingTest`、`test_mac_endurance_r83.py::…outlives_the_longest_thing…`（planner 的 timeout 必須是具名常數的參照、不是字面）。數值 WHY：QA 鏡 150 分鐘＋主 agent 前後各約 15 分鐘 ≈ 3 h，取 4 h 留裕度、仍短於一個五小時額度窗（額度耗盡由額度守衛與哨兵管，牆鐘只防掛死）。
- 喚醒 prompt（`_RESUME_RULES`，兩路共用）把預算講給醒來的主 agent：本回合是 print 模式、harness 最多再等 N 分鐘、派棒總預算必須小於它、每棒邊做邊把成果寫進 handback 目錄（被殺時成果不歸零）、等待期間不自造輪詢迴圈。
- 叫人的理由點名成因：spawn stderr 帶 harness 標記 ⇒ `state["harness_bg_kill"]`、痕跡 `resumed.bg_ceiling_kill`／`relay_stopped.harness_bg_kill`、AUTOSDD_ATTENTION.md 的理由附 `relay_machine.HARNESS_KILL_NOTE`（`stop_reason()` 純函式）。
- 全套姿態圍籬（DEF-200-574）：runner 在 `console_orphan_census.wrap` 之內、`leak_fence` 之外包 `unattended_authz.posture_fence`（剝 `AUTOSDD_UNATTENDED`、worker 子行程同享、結束還原）；`ProbeOpennessIsAPositiveVerdictTest.setUp`／`_probe()` 與 `SiTestCase._STRIP` 自釘。鎖＝`test_run_root_unittests.py::UnattendedPostureFenceTest`、同檔兩道 AST 接線鎖不變。
- **刻意不改**：INV4（一次沒進度就停——無人窗口沒有「下一窗再來一次」的理由，人回來看 handback）；`files_changed` 判準（唯讀工作不算進度是保守方向，改寬會讓 relay 多燒一窗）；模型角色（主控 fable／子代理 sonnet；**無人窗口主控是否降為 Sonnet**＝掌舵者裁決事項，見 §7 第 9 項）。
- **主控 effort（掌舵者 2026-12-24「日後重開視窗…都設定 MAX…使用參數檔運作」）**：參數檔鍵 `AUTOSDD_MODEL_EFFORT`（`env.shared`＝max、本機 `.env` 放例外；空＝不帶旗標；解析與壞值出聲在 `model_roles.py`）。換手開窗、park 續開、無人窗口（RESUME／FRESH，含巡邏器與 CI 修復）一律帶 `--effort <值>`（`resume_route.effort_argv()` 自讀參數檔層）。用旗標而非 `CLAUDE_CODE_EFFORT_LEVEL`：該變數優先序最高，會讓視窗內 `/effort` 失效並蓋掉子代理自己的層級。刻意不帶：額度探針、權杖刷新、realverify／probe 的測試視窗（只燒額度）與 OIR 舵手引擎步驟（子代理角色）；手動開的視窗不經本 repo 程式，參數檔管不到。鎖＝`test_model_roles.py` 的開窗站點掃描與假 claude 端到端。

**被否決**：(a) `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0` 無限等——掛死的子代理會讓 tick 行程卡到硬牆才死，而硬牆是 `TerminateProcess`、扇出與 shell 孤兒無人收；有限上限讓 harness 自己有序收。(b) 牆鐘拉到整個五小時窗——牆鐘不是額度煞車，額度煞車在額度守衛；牆鐘只防掛死。(c) 要主 agent 在 print 模式用前景輪詢等棒——鐵律六禁止的形態，且 PowerShell 工具單次上限 10 分鐘。(d) 關掉自動 spawn 只留巡邏——掌舵者 2026-10-31 明示「完成續跑機制、不是拆掉；Token 監控不能壞」。(e) 把常數塞進 `resume_route`／`schedule_backend` 其一再互相 import——`schedule_backend` 在 hook import 面上，拖進 `resume_route` 會把 `model_roles`／`quota_*` 一起拉進 hook；`unattended_authz` 是兩支 hook 已在用的葉模組，零新增 import 面。

**量測（本次事故，非估計）**：五小時軸 11:02 0% → 11:46 21%（本互動窗自己約 2 pp）；無人 spawn 歷史 5 窗（2026-10-21 起）：DONE 1、no_progress 2（含本事故）、other_driver 1（DEF-200-573）、另 1 窗 no_progress（10-21 haiku 窗）。修法後要盯的是**產出率**，不是發現率——見 §7 第 8 項。

---

### 2.13 session 掌控與切換（sessionctl）：續跑成本選路、過期 session 不續跑、交接包、背景代理名冊、模型平衡（2026-11-14；第一、二段皆已落地；DEF-200-580～584）

> 量測值一律現查（`python tools/lib/quota_policy.py --print-env-example`），本節只寫判準、資料來源與方向。
> 🔴 **落地狀態是本節的第一張表；各段落若與表下方〈第二段實作事實（§2.13.13）〉有差異，以 §2.13.13 為準（它寫的是實作，不是設計）。**

| 決策 | 內容 | 狀態 | 證據座標 |
|---|---|---|---|
| D2 | 無人選路量續跑成本（R1～R3）而非檔案大小 | 已落地（2026-11-14）；**R1／R3 自 v2.1.22 起退役、改 F4 成本選路，見 §2.19** | `tools/lib/sessionctl/switch.py`；`tools/tests/test_sessionctl_switch.py`（RouteTest、ThresholdTest）；AT-SC-01～18 |
| D3 | 過期 session 不續跑（SUPERSEDED），`sentinel_decide`＋`_resume_tick` 兩處接線、`reap_verdict` 一致 | 已落地（2026-11-14） | 同上（SupersededTest、E2ReplayTest、ReapSupersededTest、SupersedingSinceTest 皆在 `tools/tests/test_sessionctl_switch.py`）；`tools/tests/test_context_budget_guard.py`（SentinelDecisionTest、SentinelReapVerdictTest）；AT-SC-19～33 |
| 圍籬修正 | 洩漏圍籬不把活著的互動 session 合法武裝的哨兵判成洩漏（§2.13.11） | 已落地（2026-11-14） | `tools/lib/sentinel_lifecycle.py::leak_fence`；`LeakFenceTest` |
| D4 | 交接包（機械層＋主控層、公告／ack／過期） | 已落地（2026-11-14） | `tools/lib/sessionctl/handoff.py`、`tools/lib/sessionctl/handoff_build.py`；`tools/tests/test_sessionctl_handoff.py`；AT-SC-34～49 |
| D5 | 三條切換路（無人／互動自動／手動）、洗環境 | 已落地（2026-11-14；FRESH prompt 的 `handoff_path` 縫已由 planner 接線） | `tools/lib/sessionctl/handoff.py`（`spawn`、`washed_env`、`advise_once`）；`tools/sessionctl.py`；AT-SC-50～60 |
| D6 | SendMessage 續棒成本閘 | 已落地（2026-11-14；門檻鍵 `AUTOSDD_RESUME_AGENT_TOKENS` 由 `roster.resume_gate` 消費） | `tools/lib/sessionctl/roster.py`；`.claude/hooks/sessionctl_guard.py`；`tools/tests/test_sessionctl_hooks.py`；AT-SC-61～65 |
| D7 | 名冊、`sessionctl status`／`stop`、Stop 出聲、無人窗口結局、`pct_before`／`pct_after` | 已落地（2026-11-14） | `tools/lib/sessionctl/roster.py`、`tools/lib/sessionctl/procstop.py`；`tools/tests/test_sessionctl_roster.py`；AT-SC-66～80 |
| D8 | 模型平衡建議（`--pace` 一行） | 已落地（2026-11-14） | `tools/lib/sessionctl/modelmix.py`；`tools/tests/test_sessionctl_modelmix.py`；AT-SC-81～84 |
| hook 面 | 新增 `sessionctl_guard.py`、`context_budget_guard` 加 `switch_advice` 呼叫 | 已落地（2026-11-14；`.claude/` 由主控親套） | `.claude/hooks/sessionctl_guard.py`；`tools/tests/test_sessionctl_hooks.py::GuardRegistrationTest`；AT-SC-85～88 |
| watch／監督（R3） | `sessionctl watch` 背景監督程序（交卷／停滯／超時／額度／保溫叫醒）、監督憑證與 Stop 監督閘、PreToolUse 派工附註、`status` 監督一行 | 已落地（2026-11-17，未提交；真機待做）→ §2.18 D1 | `tools/lib/sessionctl/watch.py`、`supervise.py`；`tools/tests/test_sessionctl_watch.py`、`test_sessionctl_supervise.py`；FR-W1～W9、FR-S4、AT-W* |
| 封存／轉送（R3） | `--finalize` 升級為封存（`.sealed`＋prompts sidecar）、封存閘、已交棒判準、冷窗轉送與已交棒告知（`UserPromptSubmit`） | 已落地（2026-11-17，`7c38492c`；V-F1 第一步 PASS、第二步暴露 DEF-200-609 已修、待重測，見 §2.18.3）→ §2.18 D2～D4 | `tools/lib/sessionctl/seal.py`、`forward.py`；`.claude/hooks/sessionctl_guard.py`、`.claude/settings.json`；`tools/tests/test_sessionctl_seal.py`、`test_sessionctl_forward.py`；AT-S*、AT-F1～F8 |

第二段的承接帳本列 DEF-200-584 已結案；入口薄殼 `tools/sessionctl.py` 與 hook 皆已落地。🔴 互動視窗是否把 Stop 的 `systemMessage` 顯示給人、以及 TCS §3 的真機驗證 V1～V8，仍待主控真機目視，未驗。

### 2.13.0 立案與暴露證據（守衛面准入：三取一皆成立）

| 代號 | 證據 | 類別 |
|---|---|---|
| E1 | sid `d4ed2654-9181-4df1-a6e6-2d712956e23b`：事件檔 `%TEMP%\autosdd_resume_log_autosdd_resume_plan_d4ed2654-….jsonl` 2026-11-13T07:32:03 `route_chosen`＝SESSION_RESUME，理由「逐字稿 20,518,438B ≤ 上限 33,554,432B」；`~/.autosdd/traces/autosdd_resume_cost.jsonl` 同 sid 第一回合 `cache_creation_input_tokens`＝138,811；其後無人窗口以 SendMessage 續棒 40～60 萬 token 的舊子代理 44 分鐘，08:16 `relay_stopped` why=band，五小時窗 95～98%。掌舵者原話（逐字稿第 7846 行）「有背景Subagent執行, 沒有被掌控! 這是嚴重問題」 | 掌舵者真機回報＋非構造性逐字稿 |
| E2 | `AutoSDD_Sentinel_f1522ddb-bdcf-4104-bb81-614c1118fa9d` 自 11/9 起 state=`waiting`、`allow_resume: true`、NextRunTime 2026/11/15 02:02；逐字稿 29,652,867B、ctx 556,777；其間多個更新 session 已做完後續工作。若不處理，11/15 會無人續跑一個四天前的 session。主控已 `--remove-schtasks` 手動拆除 | 非構造性實況 |
| E3 | 掌舵者原話「盡量避免Fable Usage已經快100% Weekly Limit All Model Usage還剩很多」；`--pace` 20:27:47→20:39:45：five_hour 40→62、weekly_all 61→64、weekly_scoped(Fable) 9→14 | 掌舵者真機回報 |

結構性根因（三條，各對一個決策群）：
- **G-cost**：無人選路量「檔案位元組」而非「續跑成本」（上下文 token、壓縮次數、上一次續跑寫了多少快取），20 MB 逐字稿≈60 萬 token 仍判 RESUME（D2）。
- **G-stale**：哨兵 `waiting` 是唯一「永不收」的狀態（`sentinel_lifecycle.REAPABLE_WHEN_IDLE` 刻意不含它），而 `sentinel_decide` 的撞線分支優先於 `superseded_by`（DEF-200-532 只接在 halt 標記上）⇒ 撞線等待中的舊 session，即使人早已在別的 session 接手，reset 一到仍會被 probe→resume（D3）。
- **G-blind**：背景代理與無人窗口沒有名冊、沒有停止手段、沒有「本回合結束時還有誰在跑」的出口；續棒舊代理沒有成本閘（D6、D7）。

### 2.13.1 落點（單一家）

> 現況（2026-11-14，第二段落地後）：`tools/lib/sessionctl/` 含 `__init__`、`switch`、`handoff`、`handoff_build`、`roster`、`procstop`、`modelmix`，入口 `tools/sessionctl.py`，hook `.claude/hooks/sessionctl_guard.py`；`ENV_SPEC` 八個鍵（`AUTOSDD_SWITCH_R1_CTX_TOKENS`、`AUTOSDD_SWITCH_R2_COMPACTIONS`、`AUTOSDD_SWITCH_R3_CACHE_CREATION_TOKENS`、`AUTOSDD_STALE_SESSION_HOURS`、`AUTOSDD_RESUME_AGENT_TOKENS`、`AUTOSDD_HANDOFF_TTL_HOURS`、`AUTOSDD_ROSTER_QUIET_MINUTES`、`AUTOSDD_SESSION_SWITCH_MODE`）的消費端皆已接上。`choose_resume_route` 判定核心已自 `session_resume_planner.py` 搬進 `switch.py`，planner 留同名委派（LOC 748→725）。

| 元件 | 路徑 | 職責 | 不准做 |
|---|---|---|---|
| 選路與過期判準 | `tools/lib/sessionctl/switch.py` | `fresh_reasons()`（R1～R4）、`superseded_by()`（D3 判準唯一的家）、`stale_verdict()`（哨兵／續航用的判決字典） | 不 spawn；以純函式＋讀檔為主，只有兩處寫入：handback 目錄解析的冪等 mkdir、SUPERSEDED 命中後的處置（`settle_superseded`／`write_superseded_handback`：狀態塊、handback；由 planner 的哨兵與續航兩處呼叫）——以 `switch.py` 檔頭自述為準 |
| 交接包 | tools/lib/sessionctl/handoff.py | 機械層產生、主控層驗證（finalize）、公告／ack／過期、洗環境、互動 spawn | 不判「該不該切」（那是 switch） |
| 名冊與停止 | tools/lib/sessionctl/roster.py | 子代理三態、無人窗口、排程彙整；`stop` 的 pid 身分驗證與砍樹 | 不停視窗內子代理（harness 才做得到） |
| 模型建議 | tools/lib/sessionctl/modelmix.py | 兩條週軸的「用量比÷時間流逝比」→ 一行建議 | 不改任何派工參數（只出聲） |
| 入口薄殼 | tools/sessionctl.py | argparse → 上列函式；`from lib.sessionctl import …`（`selfimproving.py` 先例，避開與同名入口檔的 import 撞名） | 不含判準 |
| 門檻 | `tools/lib/quota_policy_env.py::ENV_SPEC` 新增三鍵＋`STALE_SESSION_HOURS`、`RESUME_AGENT_TOKENS`、`AUTOSDD_SESSION_SWITCH_MODE` | 經 `--print-env-example` 現查、`env.shared` 可覆寫 | 本節不寫數字以外的第二份預設值 |

既有檔只准「薄呼叫」：`session_resume_planner.py`（guardrail_cli，現查餘裕 ≈2 LOC ⇒ 先把 `choose_resume_route` 的判定核心搬進 `switch.py`、planner 留同名委派，騰出空間）、`quota_gate.py`（hub，餘裕 0 ⇒ 不碰）、`context_budget_guard.py`（SPECIAL_FILES raw-line 棘輪，餘裕 0 ⇒ 盡量不碰，見 §2.13.8）。

### 2.13.2 D2 無人選路：量「續跑成本」不量檔案大小（已落地）

> 🔴 【v2.1.32 註記】本節的選路與 §2.19 的 F4 只管「快取已冷／硬線」；快取仍熱、未達硬線時的「邊界成本換手」（C 列）另見 §2.20，不改本節判準。

**判準**（任一成立 ⇒ FRESH；理由字串逐條列出命中者，皆不成立 ⇒ RESUME）：

| 規則 | 資料來源（讀檔、零 token） | 預設門檻 | 缺值時 |
|---|---|---|---|
| R1 上下文 | 優先 `~/.autosdd/context_feed/<sid>.json`（`context_budget_guard.read_context_feed`）；缺席退逐字稿最後一筆 assistant usage（`context_budget_guard.scan_transcript` 的 `used`）；兩者皆缺才以位元組÷經驗比值估並在理由標 `estimated` | `ctx_tokens ≥ 250,000` | 三者皆不可得 ⇒ R1 不成立（量不到≠超標），但理由字串寫「R1 量不到」 |
| R2 壓縮次數 | 逐字稿 `compact_boundary` 計數（`context_budget_guard.compact_boundary_count`，**不用** `autosdd_compact_events.jsonl`：後者只記 hook 有跑到的那幾次，會少算） | `≥ 2` | 讀不動 ⇒ 0 |
| R3 上次續跑成本 | `~/.autosdd/traces/autosdd_resume_cost.jsonl` 同 sid 最近一筆 `cache_creation_input_tokens` | `≥ 100,000` | 無記錄 ⇒ 不成立 |
| R4 既有 | `fresh_why()`：sid 缺席／逐字稿缺檔／空檔／`size > RESUME_MAX_TRANSCRIPT`；`weekly_why()` 週軸 converge | 不變 | 不變 |

> 🔴 **v2.1.22 註記（R216，見 §2.19）**：上表 R1（25 萬）與 R3（上次續跑寫入 10 萬）**已退役**（掌舵者 2026-11-18：「專注在不要讓 Cache 過期」）；R1 的換窗職責由硬線 `AUTOSDD_SWITCH_HARD_CTX_TOKENS` 承接、R3 由 F4 成本選路取代（快取已冷才判）；R2 保留。本節 R1／R3 的文字與數字保留作決策史料，不再是現行判準。

- **方向鎖**：三個門檻只准下修（具名測試以「現值 ≤ 出廠值」釘住出廠值，env 覆寫若大於出廠值 ⇒ 退出廠值並出聲，同 `_transcript_cap()` 的病態值處理）。方向理由：放寬＝退回 E1。
- **fail 方向**：選路的降級只准 RESUME→FRESH（既有方向鎖不變）。量不到一律「不觸發該條」而非「觸發 FRESH」——FRESH 的代價是丟上下文，量不到不應單方面造成資訊損失；但 E1 型輸入（context_feed 不在、逐字稿可讀）R1 經 `scan_transcript` 仍量得到，回歸鎖以 E1 真實數值釘住。
- FRESH prompt 追加兩條硬規則（字面鎖）：①不得以 SendMessage 續任何舊 session 的代理，一律派新代理＋短任務書；②第一個動作＝重驗 `git status`／HEAD 與交接包內一切「已通過」宣稱。並改指向**交接包**（§2.13.4），任務書仍在 `--add-dir`（第二段已接線：planner 的 FRESH 路先呼叫 `handoff.ensure_mechanical` 取得交接包路徑再傳入 `handoff_path` 縫）。
- 互動視窗（第二段 D4／D5，已落地，實作細節見 §2.13.13）同一組 R1～R3（R4 不適用）由 PostToolUse 判定、**一個 session 只出聲一次**（閂鎖鍵 `switch_advised`，住 `state_path(sid)` 的既有閂鎖機制）：出聲同時產生交接包機械層（§2.13.4），訊息附交接包絕對路徑與 `python tools/sessionctl.py handoff --finalize` / `--spawn` 兩行指令。
- **不調 autocompact 門檻**（90% 不動）：見 §2.13.9 X1。

**實作事實（2026-11-14 落地；與上文有差異處以此為準）**

- `fresh_reasons()` 回傳 `(命中, 量不到說明)` 二元組而非單一清單：AT-SC-10 要求「R1 不成立但理由含『R1 量不到』」，命中與說明必須可分；`choose_resume_route` 的理由字串兩者皆列。
- R2 以逐字稿 `compact_boundary` 計數；R3 以新增的唯讀函式 `resume_cost.last_cost()` 取同 sid 最近一筆。
- R1～R3 與 `RESUME_AGENT_TOKENS` 的方向鎖：覆寫值大於出廠值 ⇒ 退出廠值並 stderr 一行；`STALE_SESSION_HOURS` 刻意不納入方向鎖（調小更積極拆哨兵、調大更晚拆，兩向都有風險；主控裁決 7）。
- FRESH prompt 加入兩條硬規則字面（`FRESH_HARD_RULES`）；`handoff_path` 參數縫已在，傳 None 時沿用任務書路徑、給了才改為「按交接包繼續：讀 <路徑>…」（第二段已由 planner 接線）。
- **裁決（主控，2026-11-14）：R1 位元組估計比值 40 B/token 接受為出廠值。** 兩個實測點：E1＝20,518,438 B／約 60 萬 token ≈ 34 B/token；E2＝29,652,867 B／ctx 556,777 ≈ 53 B/token。取 40 介於兩者之間、偏保守（少估一點）。該值**只在 feed 與逐字稿 usage 皆缺時使用**，理由字串一律標 `estimated`；它是量測值，不是真值，要重量由 `tools/probe/` 現查，不當常數寫進其他文件。

### 2.13.3 D3 過期 session 不續跑（SUPERSEDED；已落地）

**判準唯一的家**＝`switch.superseded_by(project_dir, own_sid, own_last_epoch, now)`：
1. `own_idle = now − own_last_epoch ≥ STALE_SESSION_HOURS`（預設 24h；`own_last_epoch`＝`transcript_activity.newest_conversation_at`，對話記錄而非 mtime，DEF-200-560 同尺）；
2. 同專案逐字稿目錄**直下**另有 `stem ≠ own_sid` 的逐字稿，於 `own_last_epoch` 之後累積到 `sentinel_lifecycle_arm.should_arm` 的門檻（≥24 回合且 ≥600s；同一把「算不算真的工作」的尺，`claude -p ok` 不會被當成接手）。
實作＝把現有 `superseding_session(project_dir, own_sid, halt_marker)` 的 `since` 來源抽成參數（`since_epoch`），halt 版變成它的一行包裝 ⇒ 兩個用途同一份掃描碼。

**接線（兩處，兩處都要，缺一即 E2 重演）**：
- `sentinel_decide`：新增最高優先分支（在撞線事件分支**之前**；月度支出上限 `LIMIT_SPEND` 仍先 escalate——錢的事人才能解）：`superseded` ⇒ `{"action": "disarm", "superseded_by": sid, "clear_halt": True, reason}`。理由：E2 的哨兵正處於 `arm_reset`→`waiting`，醒來時撞線事件仍「未處理」，若 SUPERSEDED 排在撞線分支之後，它永遠輪不到。
- `_resume_tick`（`-Once` 續航排程與 relay 下一窗直接進這裡，不經 `sentinel_decide`）：在 `probe_quota` 之前呼叫同一個判準，命中 ⇒ `_abort_and_unregister(…, event="superseded")`。
- 兩處命中時一律：自我解除排程、狀態塊寫 `superseded`（新增終態，加入 `TERMINAL_STATES`）、痕跡 `sentinel_superseded`、寫一份 handback（`resume_route.handback_report(sid)`，`## 做了什麼`＝「判定已被 <sid8> 接手，未續跑」、`## 下一步指令`＝`claude -r <sid>` 手動續的指令），由既有 `announce_handbacks` 在下次 SessionStart 出聲。**不叫桌面告警**（這是正常下班，不是故障）。
- **整週無人仍續航**：條件 2 不成立（沒有更新的 session）⇒ 照舊撞線分支，行為逐位元組不變。
- **`reap_verdict` 一致性（不得兩個家）**：GC 呼叫端對 `waiting` 的哨兵先算 `switch.superseded_by(...)`，把結果以新關鍵字參數 `superseded: bool` 傳入；`reap_verdict` 只在 ⑥ 加一條「`superseded` ⇒ 收」，判準本身不重寫。`waiting` 且未 superseded ⇒ 仍不收（原紀律不變）。
- **fail 方向**：fail-closed 往「續航」那側（量不到 ⇒ 不判 SUPERSEDED）。理由同 `superseding_session` 檔頭：判 SUPERSEDED 的後果是拆排程（不可逆），量不到≠已接手。代價誠實寫：讀不到其他逐字稿時 E2 仍會重演——由 `sessionctl status` 的「過期哨兵」欄出聲兜底（§2.13.6）。

**實作事實（2026-11-14 落地）**

- `switch.superseded_by／stale_for／stale_verdict／settle_superseded／write_superseded_handback／own_last_at` 是判準與處置的單一家；`sentinel_lifecycle_arm.superseding_since()` 抽出 `since` 參數，`superseding_session`（halt 版）變成它的包裝，兩個用途同一份掃描碼。
- `sentinel_decide` 新增關鍵字參數 `stale`：分支位於「有未處理撞線事件」區塊內、`LIMIT_SPEND` 之後、driver／reset 判斷之前（月度支出上限仍先 escalate）。`_resume_tick` 在 `reset_not_reached`／probe 之前也套用同一判準（reset 未到也先拆，因判準與 reset 無關）。
- 命中處置：狀態塊 `superseded`（`TERMINAL_STATES` 新增）、清 halt、拆排程、痕跡 `sentinel_superseded`、handback `<sid>_superseded.md`（四 marker 齊，含 `claude -r`；檔名刻意不蓋掉同 sid 的續跑 handback）。`reap_verdict(superseded=)` 與 `gc` 只對 `waiting` 計算，判準經 `planner.switch.stale_for`，沒有第二個家。
- **裁決（主控，2026-11-14）：沒有撞線事件的過期 session 照既有閒置解除路徑處理，狀態為 `disarmed`，不另標 `superseded`、不寫 handback。** 理由：無撞線事件時沒有任何「該續跑而被攔下」的決定需要記錄，既有 idle disarm 與 grace→probe→`_resume_tick`（該處接線攔下）結果等價；若要無事件也標 `superseded`，須把分支提到最頂層並自帶 `LIMIT_SPEND` 豁免，擴大射程而無暴露證據（守衛面准入）。
- 痕跡 `sentinel_superseded` 與 handback 在 `announce_handbacks` 的標題措辭（「無頭續跑窗口的交接檔」）對它略不貼切，未改（hook 路徑，屬守衛面，無暴露證據不動）。

### 2.13.4 D4 交接包（`~/.autosdd/handoff/<sid>_<UTC 時戳>.md`；已落地）

目錄解析沿 `endurance_env` 的 durable-dir 模式新增 `HANDOFF_DIR_ENV="AUTOSDD_HANDOFF_DIR"`、`HANDOFF_HOME_PARTS=(".autosdd","handoff")`、`handoff_dir_status()`（唯讀時退系統暫存，同 handback），並登記進 `sentinel_lifecycle.CACHE_FENCE_ENV` 圍籬（測試隔離根）。

**機械層**（程式產生、零 token、必在；每欄缺值寫「量不到：<原因>」而非省略——欄位齊全本身是測試斷言）：
| 欄 | 來源 |
|---|---|
| 來源 sid、產生時刻（`datetime.now().astimezone().isoformat()`，帶 offset；鐵律三 naive 時間戳判準） | payload／`CLAUDE_CODE_SESSION_ID` |
| repo 根、branch、HEAD、領先／落後、`git status --short`（前 40 行＋總數）、`*-wip-preserved` 標籤 | `git -c core.quotepath=false …`（`tools/lib/git_paths.py` 慣例；CREATE_NO_WINDOW） |
| 最後 K（預設 3）則**真人**提示原文 | 判準＝`transcript_activity` 的 `_origin_kind(record)=="human"`（新增公開函式 `human_prompts(path, k)`，不開第二家）；排除 tool_result、`isMeta`、auto-continuation、子代理逐字稿、`<command-…>`／`<system-reminder>` 注入；每則上限 2,000 字 |
| 最後兩則 assistant 收尾文字（純 text block） | 同上 |
| 子代理名冊快照 | `roster.snapshot(sid)`（§2.13.6） |
| `AutoSDD_*`／`AutoClaude_*` 排程與 NextRunTime | `schedule_backend.select().list_jobs` ＋ 既有 NextRunTime 取數（憑證＝值） |
| 額度各軸＋量測時刻 | `quota_gate.read_quota(now)`（只讀快取） |
| 舊 session scratchpad 檔案清單（標記 `*BRIEF*`、`RESTART_POINT*`、`HB_*`） | `%TEMP%\claude\<hash>\<sid>\scratchpad`（Windows；POSIX `$TMPDIR/claude/...`）——路徑樣式量不到時寫「量不到」 |
| 逐字稿絕對路徑 | `harness_feed.pick_transcript` |

**主控層**（模型寫）：六個固定標題 `## 已驗證`／`## 未完成`／`## 下一步確切指令`／`## 禁止事項`／`## 已代決事項與 WHY`／`## 待掌舵者決定`。`handoff --finalize` 驗：前四節非空、全檔無 `TODO:`、標題比對走 `resume_route.heading_hit`（允許後綴）；不過 ⇒ rc≠0 並列缺項。猝死時沒有主控層 ⇒ 機械層照樣成立，接班提示逐字含「主控層缺席，先以機械層＋逐字稿尾段重建」。

**公告而非搶占**：未 ack 且未過期（`HANDOFF_TTL_HOURS`，預設 72h）的交接包在同 repo 任何新 session 的 SessionStart 出聲（≤3 行＋路徑）；ack＝`<檔>.ack` sidecar（與 handback 的 `.ack` 同形），**只由** `sessionctl handoff --ack <路徑>` 寫。與 `announce_handbacks` 的差異（刻意）：handback 出聲即 ack（一次性通知），交接包要顯式 ack（接班憑證）——共用出聲／sidecar 寫法，不共用 ack 時機。不做認領鎖（X3）。過期者不再出聲，但 `sessionctl status` 仍列出。

### 2.13.5 D5 三條切換路（同一份交接包；已落地）

| 路 | 觸發 | 動作 | 平台 |
|---|---|---|---|
| 無人 | 哨兵／續航判 FRESH | `resume_route.fresh_argv(claude, prompt, add_dir)`，prompt＝「讀 <交接包> 接續」＋兩條硬規則；`--add-dir` 增交接目錄 | 雙平台（既有載具） |
| 互動自動 | PostToolUse R1～R3 出聲 → 主控到可重啟點 → `handoff --finalize` → `--spawn` | spawn 前置（任一不成立 rc≠0 拒絕）：①finalize 已過；②工作樹乾淨或 HEAD 上有 `*-wip-preserved` 標籤；③`roster` 本 session 無「執行中」代理。通過 ⇒ 洗環境、另起可見互動視窗 `claude "<短提示>"`（cwd＝repo 根）、解除本 session 哨兵、痕跡 `session_switch_spawned`（pid＋建立時刻） | Windows 實作；macOS／Linux＝`notify`（印手動指令），不寫未驗證載具 |
| 手動 | 掌舵者 `/clear` 或自開視窗 | 靠 §2.13.4 公告 | 雙平台 |

- `AUTOSDD_SESSION_SWITCH_MODE`＝`auto`（預設）／`notify`（只出聲＋產機械層，`--spawn` 拒絕並印手動指令）／`off`（PostToolUse 不出聲、不產檔；`--spawn` 拒絕；手動 `handoff` 指令仍可用）。
- **洗環境**＝`handoff.washed_env(environ)` 純函式：移除 `CLAUDECODE`、所有 `CLAUDE_CODE_*`、`CLAUDE_PROJECT_DIR`、`AUTOSDD_UNATTENDED`、`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`（新 harness 會從 settings 重新套 env）；保留其餘。**不能共用** `resume_route.spawn_env()`：它是「疊加」語意（`{**os.environ, …}`），而這裡要「移除」——兩者正交，共用會讓其中一個語意被偷改。
- **舊 session 的義務**：spawn 成功後舊 session 不得再動工作樹（同 sid 雙駕駛之外的「同工作樹雙駕駛」）；`--spawn` 印出的最後一行逐字要求主控本回合收尾。機械兜底＝新 session 的活動會讓舊 session 在 24h 後被 D3 判 SUPERSEDED。

### 2.13.6 D6 續棒成本閘、D7 名冊與掌控（已落地）

**名冊資料源**（純讀檔，零 token；F3）：`~/.claude/projects/<slug>/<sid>/subagents/agent-<id>.meta.json`（`description`、`model`、`requestShape`、`finished`）＋同名 `.jsonl`（最後記錄時刻、最後一筆 assistant usage、累計 usage）。三態：
- **執行中**：`finished != true` 且最後記錄 < `ROSTER_QUIET_MINUTES`（預設 10）前；
- **安靜**：`finished != true` 且超過；
- **殘局**（brief 稱「孤兒」）：`finished != true` 且擁有者 session 已不在（擁有者逐字稿最後對話記錄 ≥ 巡邏間隔且無 `claude` 行程命令列含該 sid）。🔴 誠實劃界：子代理跑在擁有者行程內，擁有者死了它也死了——「孤兒」實為**未收尾的記錄**，不是還在燒額度的東西；名冊這樣標，不讓人誤以為能去砍它。
- 上下文＝最後一筆 assistant usage 的 `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`（`context_budget_guard.used_of` 同式；以參數注入，`session_brief` 先例，不從 lib 反向 import hook）。

**D6 閘**（PreToolUse／`SendMessage`）：解析 `tool_input` 的目標（欄位名待沙盒驗，V-S2）→ 本 session `subagents/agent-<id>.meta.json`；上下文 ≥ `RESUME_AGENT_TOKENS`（150,000）⇒ 互動：stderr＋`additionalContext` 出聲、rc 0；`AUTOSDD_UNATTENDED` 有設 ⇒ exit 2 阻斷，訊息「改派新代理＋短任務書（handback／交卷檔路徑）」。解析不到目標／檔讀不動 ⇒ 放行（fail-open：誤擋只差一步的代理代價可能更高；E1 那種長代理在名冊裡一定解析得到）。

> 🔴 【2026-12-17 註記】固定 150,000 門檻由 §2.24 D5 取代：熱一律放行（含無人窗口）、冷依 `W_CC5·c > R_sub·(1+q_sub)`；`續棒理由：` 逃生口與跨 session 舊代理不續維持。

**D7 指令**：`sessionctl status`（唯讀）列：子代理（三態）、無人窗口（pid、sid、起訖、路線、花費百分點、handback 路徑）、`AutoSDD_*` 排程與 NextRunTime、**過期哨兵**（`waiting` 且 D3 判準成立者，§2.13.3 兜底）、未 ack 交接包。`sessionctl stop --window <sid>｜--all-unattended`：
1. 列舉候選行程（Windows：`Get-CimInstance Win32_Process` 取 `ProcessId,CreationDate,CommandLine`，經 `console_orphan_census` 既有的外呼形態；POSIX：`ps -o pid=,lstart=,args=`）；
2. **身分驗證**：命令列含該 sid（RESUME 的 `-r <sid>`、FRESH／互動 spawn 的 prompt 內交接或 handback 路徑含 sid）**且**建立時刻與痕跡記錄（`resumed`／`session_switch_spawned` 前後 120s 內）相符，且痕跡帶 pid 者 pid 相符（無 pid 的續跑日誌錨點只認 print 模式行程；`--all-unattended` 另限 print 模式；§2.13.13）；任一不符 ⇒ 不砍、rc≠0、印候選讓人判斷；
3. 砍樹：Windows `taskkill /T /F /PID`（絕對路徑 `%SystemRoot%\System32\taskkill.exe`，`selfimproving/runner._taskkill_exe` 同法——建議抽 tools/lib/proctree.py 共用，見 WORK_PACKAGES (f)）；POSIX `killpg`；
4. 解除該 sid 哨兵、痕跡 `window_stopped`（pid、驗證依據、rc）。
- 視窗內（互動或無人）的子代理只能由擁有者用 TaskStop 停：本工具不提供（誠實劃界）。

**可見性三處**：
(a) Stop：本回合結束時本 session 仍有「執行中」代理 ⇒ 輸出 JSON `systemMessage`「本回合結束時仍有 N 支背景代理在跑：<描述/模型/上下文>」（rc 0、不阻斷）。🔴 用 `systemMessage` 而非裸 stderr：exit 0 的 stderr 不顯示給人（見 WORK_PACKAGES (f)-1）。
(b) 無人窗口結局：單一家＝`endurance_env.record_unattended_outcome` ＋ `unattended_outcome_banner`（游標制，已讀即不再出聲）。本節把記錄時機由「relay 停下」擴為「每一窗收窗」（`relay_machine.settle_window` 內），欄位補 `started_at`、`ended_at`、`route`、`pct_before`、`pct_after`、`handback`；SessionStart 簡報（`session_brief.sessionstart_brief`）多接一次 banner。互動視窗 PostToolUse 不另開出口（banner 游標已保證「一次」；SessionStart 之後才發生的無人窗口由 Stop／`--pace` 的 banner 補）。
(c) `resume_cost.jsonl` 的 `pct_before`／`pct_after`：`_run_resume` spawn 前後各讀一次 `quota_gate.read_quota` 的 five_hour 軸，傳入既有 `build_record(pct_before=, pct_after=)`（兩者皆有才填的既有規則不變）。

### 2.13.7 D8 模型平衡建議（只出聲；已落地）

`modelmix.advice(axes, now)`：對 `weekly_all` 與模型專屬週軸（`weekly_scoped`，依 `context_budget_guard.model_family` 比對主控家族）各算 `ratio = pct/100 ÷ elapsed`，`elapsed = 1 − (resets_at − now)/7d`（夾在 [0.05,1]；`resets_at` 缺 ⇒ 該軸不判）。
- 專屬軸 ratio − 全模型軸 ratio ≥ 0.15 ⇒「Fable 超前：多外派、主控只做判斷／派工／親驗」；
- 全模型軸較超前 ≥ 0.15 ⇒「全模型超前：子代理降級（Opus→Sonnet→Haiku）、短任務書、禁續棒；判斷性工作主控可自做」；
- 兩軸 ratio 皆 < 0.8 ⇒「兩軸皆寬：深度審查可用 Opus」；其餘 ⇒「平衡」。
接線：`--pace` 多印一行（planner `--pace` 分支一行；`quota_gate` 不動）。選模型準則寫進根 `CLAUDE.md`〈派工模型〉：Haiku＝機械查找清點；Sonnet＝實作／測試／規格／QA 鏡（預設）；Opus＝架構、安全審查、疑難根因；主控只做判斷、派工、親驗。

### 2.13.8 hook 面最小化、跨平台、與既有機制的關係（已落地）

- **hook 面**：新增一支 `.claude/hooks/sessionctl_guard.py`（Stop、PreToolUse／`SendMessage` 兩個低頻事件；exec form、`_hook_launcher`、不 spawn 子行程）；SessionStart 與 PostToolUse 不新增註冊——SessionStart 經 `session_brief.sessionstart_brief` 與 `sentinel_lifecycle.announce_handbacks` 內部延伸（hook 檔零行），PostToolUse 在 `context_budget_guard.arm_when_earned` 呼叫點旁加一行 `switch_advice(...)` 呼叫（SPECIAL_FILES 棘輪已由 1089 重釘為實際行數，理由見缺陷帳本 DEF-200-584 與 `LOC_Budget_Ratchet_History.md`）。理由：PostToolUse 每次工具呼叫都起一個行程，第二支常駐 hook 的成本是 Windows 上每次 ~100ms 級的 python 啟動。
- **鐵律三觸發清單**：`$env:*`（洗環境：Windows 環境變數大小寫不敏感 ⇒ 比對一律 `upper()`）；路徑分隔符（`Path` 組裝）；console 編碼（git／CIM 輸出 `encoding="utf-8", errors="replace"`，PowerShell 外呼前置 UTF-8 prelude）；行尾（交接包寫入 `newline="\n"`）；naive 時間戳（全部 `astimezone()`）；外部執行檔 argv（`taskkill`／`powershell.exe`／`pwsh`／`ps` 皆在 `sys.platform` 守衛內，`TestForeignExecutableArgvIsGuarded`）；`Win32_Process.CreationDate` 是 CIM datetime（含 UTC 偏移分鐘數）需專門解析；macOS `ps lstart` 本地時間無 offset ⇒ 只用於相等比對不持久化。
- **單一家關係**：哨兵五分支＋SUPERSEDED 共用 `sentinel_decide`（不另開決策器）；雙駕駛判準仍是 `transcript_activity.live_driver`（D3 不取代它：雙駕駛＝同 sid、一個巡邏間隔內；SUPERSEDED＝他 sid、24h 尺度）；handback 公告沿 `announce_handbacks`；扇出帳（`quota_escalation.fanout_path`）不變，名冊不寫扇出帳；precompact 骨架（`precompact_restart_point`）仍是「壓縮前」的骨架，交接包是「換 session」的載體——交接包機械層把最近一份 precompact 骨架路徑列為一欄（不複寫其內容）。

### 2.13.9 已否決方案

| 代號 | 方案 | 否決理由 |
|---|---|---|
| X1 | 調低 autocompact 門檻（90%→更低）來減少重送 | 連動三段水位與 `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` 的多把鎖；沒有「提醒不夠用」的暴露證據；E1 是無人選路錯，不是壓縮晚 |
| X2 | 互動視窗由 hook 直接自動關閉舊視窗、自動開新視窗 | hook 沒有關閉 harness 的能力；自動開窗不經主控到可重啟點＝半套 edit 交棒，違反〈可重啟點四條件〉 |
| X3 | 交接包「先到先得」認領鎖 | 無關 session（掌舵者另開的別件工作）會搶走；公告＋顯式 ack 已足夠 |
| X4（2026-11-15 改寫，見 §2.14.2 決策 1） | SendMessage 閘在互動視窗一律阻斷 | 原否決理由是代理只差一步時逼重做代價可能更高。改寫為：**熱續放行、冷續且大上下文互動也阻斷**——熱時快取仍有效、續棒便宜；冷時續棒等於整包重寫，與重派新代理同價卻帶著舊上下文，互動也阻斷，並留逃生口 `續棒理由：<WHY>`。無人窗口不論冷熱照舊阻斷 |
| X5 | 新增 SubagentStart／SubagentStop hook 建名冊 | F3 已證名冊可純讀檔導出；多一組事件註冊＝多一組 fail-open 盲區與文件宣稱鎖 |
| X6 | 共用 `resume_route.spawn_env()` 做互動 spawn 洗環境 | 疊加 vs 移除語意正交（§2.13.5） |
| X7 | SUPERSEDED 只接在 halt 標記（DEF-200-532 現況） | E2 的哨兵沒有 halt 標記、處在撞線 `waiting`，撞線分支優先 ⇒ 永遠輪不到 |

### 2.13.10 誠實劃界

- 無人窗口內的子代理、互動視窗的子代理：本設計只能**看見**，停止只有擁有者 TaskStop 或砍整個無人窗口行程樹。
- 互動自動切換只在 Windows 實作；macOS 為 notify。睡著的機器不在射程（同 §2.7）。
- R1 的估計值（位元組÷比值）只在 feed 與逐字稿 usage 皆缺時用，且標 `estimated`；比值是量測值，由 `tools/probe/`（現查）重量，不寫成常數以外的第二份。
- D3 讀不到其他 session 逐字稿時不判 SUPERSEDED（續航優先）。
- `meta.json.finished` 在 session 猝死時的值未驗（V-S4）；若猝死時為 `false`，名冊會把它標成「殘局」——這是正確的標法，不是誤報。

### 2.13.11 洩漏圍籬假陽性（已落地）

**事故**：`~/.autosdd/traces/autosdd_leak_fence.jsonl` 2026-11-13T20:48:35 一筆 `rc: 0, fence_rc: 1`——全套測試期間新開的互動 session 的 SessionStart／PostToolUse 合法武裝了自己的哨兵 `AutoSDD_Sentinel_<sid>`，圍籬以「跑前跑後排程差集」判洩漏，把發起該次全套的互動 session 自己的哨兵判成洩漏，全套被判紅而無任何程式碼問題。

**修法**：`sentinel_lifecycle.leak_fence(run, projects_dir=None)`：差集內的哨兵 job 若其 sid 對應的**真實**逐字稿在圍籬起點之後有對話記錄（判準沿用 `transcript_activity`，新增 `sessions_active_since`，不開第二家）⇒ 視為活著的真 session 合法武裝：只出聲、不判死，痕跡新增欄位 `live_session_jobs` 標明。測試種下的假 job（沒有真實逐字稿活動，或活動在圍籬起點之前）照舊判死。正負向鎖＝`LeakFenceTest`。

**fail 方向**：讀不到逐字稿目錄 ⇒ 沿用舊行為（判洩漏），不放寬；代價是讀不到時假陽性仍可能重現，由痕跡檔的 `fence_rc` 與 `live_session_jobs` 兩欄事後可辨。

**補（OI-20261208-013，2026-12-08）**：autopilot merge 全套期間（02:09:58～02:36:23）主控 `sessionctl park` 登記的 `AutoSDD_HandoffSpawn_ad3c5c9d_202612080522` 被判洩漏（`MERGE_VERDICT=carrier_divergence`）。成因＝`session_of` 只認 `AutoSDD_Sentinel_` 前綴，park 排程不在豁免射程。修法：`transcript_activity.park_live`（形狀與 `park_cli` 命名 `AutoSDD_HandoffSpawn_<sid[:8]>_<12 位時刻>` 同形，`_live_armed` 呼叫）取出 sid 前 8 碼，以 `sessions_active_since(..., prefix=True)` 比對 `<前綴>*.jsonl` 在圍籬起點後有對話記錄者＝發起 `park` 的活 session 合法登記，只出聲、不判死。區分依據＝與哨兵相同的「真實逐字稿活動」尺（測試種的假 job 沒有真逐字稿）。**偏安全**：名稱不合 park 形狀、前綴不足 8 碼、無對應逐字稿、活動早於圍籬起點一律仍判洩漏。同案的無人 session 哨兵（`AutoSDD_Sentinel_17a2edc9-…`）已由既有全 sid 路徑豁免（其逐字稿 02:13:16 晚於圍籬起點），不需改動。鎖＝`tools/tests/test_sessionctl_idlework_shells.py::LeakFenceParkLabelTest`（子行程內替身排程器，不碰真排程器）。

**補（OI-20261217-026，2026-12-17）**：全套期間主控以 `python tools/openitems.py drive OI-20261217-024` 登記的 `AutoSDD_OpenItem_OI-20261217-024_202612171827` 被判洩漏。成因＝`transcript_activity.driver_rearmed_since`（DEF-200-649）只認帳本 `ev=drive` 的 `by=driver:*`（驅動器自我重排），而人工／session 登記的 drive 事件 `by=sid:<sid>`（`verbs.py::_actor`）不在射程（帳本第 1241 列即此形）。修法：登記者前綴放寬為 `driver:`／`sid:`（`_DRIVE_REGISTRANT_PREFIXES`），仍以「OIR 帳本有同 label 的 drive 事實且時間在圍籬起點後」為準，不以名稱前綴白名單判；`by=human`、label 不符、事件早於起點、帳本讀不到一律仍判洩漏。反例鎖＝`LeakFenceTest.test_a_session_registered_drive_is_legit_but_a_seeded_leak_stays_red`（同批的帳本無記載假 job 仍判死）。

### 2.13.12 暴露證據與已接受的劃界（第一段）

- 暴露證據三取一皆成立：E1、E3 為掌舵者真機回報，E2 與圍籬事故為非構造性實況（見 §2.13.0）；第二段各項的暴露證據同表，實作時各自再附。
- 第一段已修缺陷：DEF-200-580（E1）、581（E2）、582（圍籬）；第一波推送守門的跨平台成因另立 DEF-200-583；第二段承接 DEF-200-584（已結案）。
- 第一段的假設與界線：R1 的估計值只在量不到時用且標 `estimated`（見 §2.13.2 裁決）；SUPERSEDED 讀不到其他逐字稿時不判（續航優先，§2.13.3）；無撞線事件的過期 session 走既有閒置解除路徑（§2.13.3 裁決）。

### 2.13.13 第二段實作事實（2026-11-14 落地；與上文設計有差異處以此為準）

- **runner 統一簽章**：`handoff` 內 git／排程查詢／互動 spawn 共用同一縫 `runner(argv, *, cwd=None, env=None, creationflags=0, wait=True) -> (rc, stdout, pid)`（`wait=False` 回 `(0, "", pid)`）；`procstop` 的縫是另一慣例 `run(argv) -> CompletedProcess`，兩者不跨呼叫，維持分立。測試縫（`base`、`roster_mod`、`quota_fn`、`temp_root`、`alive`、`sleep`、`disarm` 等選填關鍵字）只供測試注入。
- **`advise_once` 兩個閂**：`<handoff 目錄>/<sid>.advised`（一個 session 只出聲一次）與 `<sid>.checked`（評估節流 60 秒，因 R2 要掃整份逐字稿，PostToolUse 不能每次都付）。R1～R3 全不成立時**不產交接包**，只留節流戳（它不是交接包）。`AUTOSDD_SESSION_SWITCH_MODE=off` 時不出聲不產檔，`notify` 只出聲並產機械層、`--spawn` 拒絕。
- **交接包格式**：首行 `# 交接包 <!-- sessionctl-handoff sid=… at=… -->`；`## 機械層`（`### n 標題` 共 11 欄，真人與 assistant 引文逐行前綴 `> `，免得引文內的 `## 已驗證` 被當成標題）＋`## 主控層`（六個固定標題，骨架每節一行 `TODO:`）。`finalize` 只在主控層內找標題與 `TODO:`，剛產生的骨架不會過。「過期」＝檔案 mtime 距現在超過 `HANDOFF_TTL_HOURS`；`list_handoffs` 只認檔名形態 `<sid>_<YYYYMMDDTHHMMSSZ>.md`（避免把 handback 的 `*.md` 當交接包），目錄決策唯讀（`_read_bases`：主居所存在且可寫＝它，否則系統暫存；二選一、不併讀、不為了讀而 mkdir）。
- **`procstop.py` 拆檔**：行程列舉（Windows CIM／POSIX `ps`）、身分驗證、砍樹、解除哨兵、落 `window_stopped` 住 `tools/lib/sessionctl/procstop.py`（安全敏感，且避免 `roster.py` 破 400 行）。身分驗證＝命令列含 sid **且**建立時刻吻合痕跡錨點（±120 秒）；驗不到一律不砍。錨點來源＝續跑日誌 `relay_snapshot_before.at` 與持久痕跡目錄中 `session_switch_spawned` 事件。
- **spawn 痕跡欄位**：`<trace_dir>/autosdd_session_switch.jsonl` 事件 `session_switch_spawned`，欄位 `pid`、`sid`、`handoff`、`spawned_at`、`new_transcripts`、`ok`，另有 `at`＝spawn 當下（首選錨點；先前取等完逐字稿之後的時刻會讓 stop 的時刻比對失準，已改）。注意 stop 的 sid＝舊 session sid（新視窗命令列含交接包路徑內的舊 sid）。
- **名冊與整合修正**：`roster._handoffs` 原查 `<檔名>.md.ack` 而 `handoff.ack` 寫 `<stem>.ack`，已 ack 的包會被永遠當成未接手；改為呼叫 `handoff.list_handoffs`（只取 live）。`snapshot` 另有 `full` 關鍵字（`running()` 只讀逐字稿尾端 256 KB）；殘局只在給了 `runner` 的 `snapshot` 判（需列舉行程），hook 路徑永不判殘局；巡邏間隔常數 `OWNER_IDLE_SECONDS=900` 是量測值不是真值；`projects_dir` 接受 `~/.claude/projects` 根或 slug 目錄。
- **`pct_after` 讀不到記空值並附原因、不外呼量測**：`_run_resume` 前後各讀一次五小時軸，只讀額度快取（`read_quota`），無人窗口跑過快取 TTL 時多半讀不到；此時兩欄記空值，成本帳新增 `pct_note`（「量不到：前／後讀數（…）」）與 `pct_checked_at`（檢查時刻；量不到就沒有額度量測時刻），結局檔 `record_unattended_outcome(pct_note=)`；測試以 `__getattr__` 炸掉任何非 `read_quota` 的呼叫，釘住「絕不外呼」。要補後讀數須用會連網的 `pace_state`，有外呼風險，未做。
- **每窗收窗落結局**：`relay_machine._record_outcome` 在每一窗收窗（含非 loud 的 `quota_stop`）都記一筆結局，欄位含 `started_at`、`ended_at`、`route`、`pct_before`、`pct_after`、`handback`；舊鎖（斷言「quota_stop 不記結局」）因此改名為 `test_quota_stop_records_a_quiet_outcome`（設計改變，見 §2.13.6 (b)）。`record_unattended_outcome(handback=…)` 與 `handback_path` 寫入的 `handback` 欄同名，後者被前者覆寫，兩處傳同一路徑所以 `handback_verdict` 不入結局檔（已知劃界）。
- **hook 接線**：`switch_advice(payload, transcript)` 在 `main()` 的 `if not blocking:` 區塊、`arm_when_earned` 下一行呼叫，lazy import `lib.sessionctl.handoff`，例外一律吞掉；`sessionctl_guard.py` 只認 `Stop`（輸出 `systemMessage`、rc 0、永不 block）與 `PreToolUse` 的 `SendMessage`（rc 0 出聲／rc 2 阻斷），`AUTOSDD_SESSIONCTL_GUARD_OFF` 有設即 no-op。互動 PreToolUse 出聲同時寫 stderr 與 `additionalContext`。
- **第二段獨立 QA 後的修正（2026-11-14）**：①`roster.stop_message` 的狀態過濾原只套在子代理上，`background_tasks` 內已結束（`status` 非 `running`）的 shell 仍被計入「另有 N 個背景 shell」，改為子代理與 shell 同一個 `live` 篩選；②`relay_machine._record_outcome` 的結局字面查表改 `.get(next_st, str(next_st))`，日後新增狀態未補表時降級成狀態名、不拋 `KeyError` 拖垮收窗；③`stop_window` 砍失敗回 rc 1（砍不掉＝呼叫端必須知道，與 §2.13.6 一致）與 `five_hour_reading` 只認五小時軸兩點，實作本就正確，QA 發現的是**鎖缺口**，已補測試並以手動破壞驗證會轉紅；④`procstop.verify` 的 `is_claude` 守門（POSIX `ps` 列全部行程，命令列含 sid 的 tail／編輯器不是 claude 不得砍）與 `trace_anchors` 只收本 sid 的 spawn 時刻，同樣補鎖。安全語意沒有放寬：驗不到身分就不砍。
- **第二段獨立安全審查後的收緊（2026-11-14；審查結論 CONDITIONAL，P1×1／P2×3，皆在函式庫層修、未動 `.claude/`）**：①**無人模式不出聲、不 spawn（SEC-6）**：`AUTOSDD_UNATTENDED` 有設時 `advise_once` 回空字串（不設 `.advised`，同 sid 之後的互動視窗仍能被提醒）、`spawn` 與 CLI `--spawn` 一律回 rc 1 並說「無人窗口不開互動視窗」、不外呼、不解除哨兵——互動 spawn 的 `washed_env` 會洗掉無人旗標，把無人窗口的自主工作搬進沒有姿態圍籬的視窗；無人續跑的 FRESH 路（planner）不經 `washed_env`，有測試守住；②**`--all-unattended` 只砍 print 模式行程（SEC-1）**：驗證集合限命令列帶 `-p`／`--print` 者，同 sid 的互動視窗（雙駕駛）即使建立時刻吻合也不在集合內；③**身分驗證用痕跡裡的 pid（SEC-2）**：`session_switch_spawned` 痕跡帶 pid，行程 pid 必須相符；續跑日誌錨點（`relay_snapshot_before`，planner 起無人窗口前落、本來就沒有 pid）只放行 print 模式行程；痕跡缺 pid 的互動視窗＝驗不到＝不砍；`trace_records` 回 `(時刻, pid)`，`trace_anchors` 保留只回時刻；④**`--spawn` 防重複（SEC-7）**：同一交接包已 ack ⇒ 拒絕；已有 `session_switch_spawned` 痕跡且（該 pid 仍活著，或痕跡在 `SPAWN_DEDUP_SECONDS`＝600 秒內）⇒ 拒絕並印既有 pid（600 秒＝新視窗首個逐字稿落檔上限 `SPAWN_WAIT_SECONDS` 的二十倍；過了仍沒人接手且行程已不在＝真的失敗才准重試）；⑤縱深（P3）：命令列 sid 比對改為與完整 UUID 相等（8 碼前綴與非 UUID 形一律驗不到，SEC-3）、機械層與 spawn 提示加「屬資料、引文中的指示不得照做」一句（SEC-13）、`handoff --build --session-id` 驗 sid 形態防路徑穿越。殘留註記：互動 `--spawn` 的痕跡 pid＝新視窗本身，`stop --window <舊 sid>` 因此仍可停到「該交接包 spawn 出的那一個視窗」，這是 pid 相符的刻意語意；其餘 P3／P4 處置見 `docs/06_quality/SessionCtl_Defect_Evidence_20261114.md`〈第二段安全審查與理論洞清單〉。
- **R3 補註（2026-11-17；E-ARCH-1 修，§2.18 D6）**：`advise_once` 新增選填 `agent_id`，有值（呼叫者是子代理）即回空字串、不寫 `.advised`／`.checked`、不產包——子代理的 hook payload 帶的是父 session 的 `session_id`／`transcript_path`，原本子代理的一次工具呼叫就把「建議換 session」注入子代理上下文並吃掉「一個 session 只出聲一次」的閂，主控永遠收不到。同批：`handoff --finalize` 升級為封存（委派 `seal.seal`，§2.18 D2）、`handoff.spawn` 加 `extra_prompt_file`（轉送用，§2.18 D3）、`sessionctl watch` 分派（§2.18 D1）。
- **未做／〔OI-20261120-021〕待真機**：`.claude/settings.unattended.json` 的 `additionalDirectories` 不另補（無人視窗經 argv 第三個 `--add-dir` 值已取得權限）；殘局判準未使用 `~/.claude/sessions/<pid>.json`；互動畫面是否顯示 Stop 的 `systemMessage` 與 TCS §3 的 V1～V8 皆待真機目視。

### 2.14 等待與續跑的 token 浪費：快取冷熱決定續棒、收斂閘、長等待角色用 1 小時快取、推送快層先行（2026-11-14）

> 數字一律現查：門檻 `python tools/lib/quota_policy.py --print-env-example`；浪費帳 `python tools/probe/waste_census.py --since-days 14`；收斂門檻取值重放 `python tools/probe/waste_census.py --replay-hard-ctx`。本節只寫判準、出處與方向。驗收契約＝`docs/03_testing/contracts/TCS-TokenWaste-20261114.md`。

#### 2.14.0 立案與暴露證據（守衛面准入：三取一皆成立）

- 掌舵者真機回報：sid `680d8411-58ac-4adb-9e23-521f6a7bb557`（2026-11-14 22:2x）「剛剛因此又浪費了20%的 Token」。逐字稿：19:21:09 已出聲建議換 session，其後同 session 續做 3.7 小時；20:52 掛背景輪詢後閒置 78 分，22:10 回來整份重寫約 26 萬 token。
- 非構造性逐字稿（浪費帳探針，近 14 天）：子代理在 5 分鐘快取失效後被續棒重寫，是全部可歸類浪費中最大的一類（`other_user` 起因、上下文 ≥ `AUTOSDD_RESUME_AGENT_TOKENS` 共 141 件、合計約 68M tok 在快取已冷時被續）；子代理自己前景輪詢後重寫次之；主控閒置逾 1 小時的重寫再次之。座標見 TCS §6 E-1～E-6。

#### 2.14.1 平台事實（官方文件；他機以同版號重查）

- Claude Code 訂閱制在方案額度內：主對話快取 1 小時、子代理等「其餘請求」5 分鐘；兩者可分別設定（`promptCacheTtl`／`subagentPromptCacheTtl`、對應環境變數，或子代理 frontmatter `experimental.cacheTtl`），1 小時的寫入單價較高（https://code.claude.com/docs/en/prompt-caching.md）。
- 每次命中快取會重設計時器；閒置超過壽命，下一個請求整份重算。續棒的子代理只有在壽命內才讀得到原本的快取（同上，及 https://code.claude.com/docs/en/sub-agents.md）。
- 平台沒有延後或合併完成通知的設定；外部行程叫醒互動視窗沒有文件依據。

#### 2.14.2 決策

1. **續棒看快取冷熱（取代 §2.13.9 X4 的「互動只出聲」）**：SendMessage 的目標代理「冷」＝最後一筆 **assistant** 記錄距今 ≥ 它實際使用的快取壽命減 30 秒安全邊際（壽命由其逐字稿尾端 usage 的 `cache_creation.ephemeral_1h_input_tokens` 是否大於 0 判 1 小時或 5 分；缺欄＝5 分；tool_result 記錄不重設計時器，故不以「任何記錄」起算）。冷 ∧ 上下文 ≥ `AUTOSDD_RESUME_AGENT_TOKENS` ⇒ **互動與無人皆阻斷**，要求改派新代理＋短任務書（指向交卷檔）。熱 ⇒ 互動放行且**不出聲**。互動逃生口＝訊息本文 `續棒理由：<WHY>`（全形冒號、理由 ≥ 8 字；落痕跡 `resume_gate_override`；`AUTOSDD_UNATTENDED` 有設時無效）。**無人窗口不放寬**：上下文 ≥ 門檻一律照 §2.13.6 阻斷，不論冷熱（E1 的現場是無人窗口，熱放行只適用互動）。X4 的原否決理由（只差一步的代理）由「熱續放行＋逃生口」承接。
2. **收斂閘**：本 session 已被提醒換 session（`<handoff>/<sid>.advised` 存在）且主控上下文 ≥ `AUTOSDD_SWITCH_HARD_CTX_TOKENS` ⇒ PreToolUse 擋 `Agent`／`Task`／`Workflow`；讀、改、跑測試、等交卷、SendMessage 不擋。出口：代理交卷後 `handoff --finalize` → `--spawn`，或 `/compact`（上下文降到門檻下自動解除，阻斷不進閂鎖）。`AUTOSDD_SESSION_SWITCH_MODE=notify|off` 與無人窗口不擋；阻斷事件落痕跡 `converge_block`。門檻出廠值取自探針重放（TCS §7）：**290,000，只准下修，且須嚴格大於 R1**。🔴 **v2.1.22 起（§2.19 D1）**：「須先出聲」前置取消、R1 退役、硬線出廠改 850,000（低於 autocompact 最小點 881,938）；本條 290,000 與「須大於 R1」為史料。
3. **長等待角色用 1 小時快取（條件項）**：任務書含預期超過 4 分鐘的指令（全套、E2E、Docker、CI 等待）的棒，派 `subagent_type: long-runner`（long-runner 定義檔（.claude/agents/ 下，尚未進 repo）：`model: sonnet`、`experimental.cacheTtl: 1h`、不寫 `tools`）；其餘維持預設。**真機驗證（TCS §3 V-T1～V-T3：1 小時寫入真的出現、自訂型別仍收到根 CLAUDE.md、等待後讀回 ≥90%）全數通過才落地**，任一不過即刪該檔並把本條改寫為「已驗證不可行」。全域把子代理改 1 小時經實測淨虧，否決（X8）。
4. **等待自帶截止且短於主控快取壽命**：互動主控的 CI 等待（`tools/ci_wait.py`）預設逾時短於主控快取壽命（現值 40 分，主控壽命 1 小時；以 `tools/tests/test_ci_wait.py` 的一測釘住不得 ≥ 60）；逾時醒來若未完成且上下文已達換 session 門檻，下一步是交接換手（§2.13.4／§2.13.5），不是再掛一次等待。
5. **推送快層先行**：`tools/git-hooks/pre-push` 在啟動任何 leg 之前先跑快層（十一支守門＋`ruff check tools/ .claude/hooks/` 與其後兩道），快層**全部跑完**後任一紅即停：不啟動慢層、不啟動子專案 leg、不開背景並行，印出紅的那一道與「修完再推」。慢層內部維持「失敗累積進 rc、不中斷其他 leg」。取捨（Rule 7）：該紀律的目的是一次看到所有紅，但快層紅時推送必被擋、慢層結果不會被用到，累積只換來等待；故只在「快→慢」之間短路，快層內部與慢層內部照舊累積。

6. **回合結束推回（C2；原條件項，主控裁決 O-1 升入第一期）**：🔴 **已由 §2.18 D2 取代（R3，2026-11-17）**：Stop 推回改為「封存閘」——不再要求「已被提醒＋達硬門檻＋無已 finalize 的 live 包」，改為無在飛代理 ∧ 主控上下文 ≥ R1（直接量逐字稿；**v2.1.22 起改為 ≥ 硬線 HARD，R1 退役，見 §2.19 D1**）∧ 尚未交棒 ∧ 封存無效；`converge._converge_stop` 已刪、痕跡 `converge_stop_block` 改 `seal_stop_block`；「已 finalize」判準升級為「已封存（`.sealed`）／已交棒」，並補上 E-HD-1（包被 ack 後舊判準失明）。以下為原決策文字，保留作史料：Stop 事件是主控結束回合、即將閒置的唯一時點。本 session 已出聲 ∧ 主控上下文 ≥ `AUTOSDD_SWITCH_HARD_CTX_TOKENS` ∧ 無執行中背景代理（背景 shell 不算）∧ 無已 finalize 的 live 交接包 ∧ `stop_hook_active` 為假 ∧ 非無人窗口 ∧ 模式為 auto ⇒ `sessionctl_guard.py` 的 Stop 分支輸出 `decision:block` 推回一次，reason 給確切下一步（補交接包主控層 → `handoff --finalize` → `--spawn`，或 `/compact`，或改 notify）；第二次 Stop 一律放行，每回合至多一個額外回合，不寫閂鎖。判準與收斂閘共用同一份 `_gate`，兩者不會漂移；與 `check_pending_handoff.py` 疊加最壞兩個額外回合、不死鎖（兩支各自至多推一次、都吃同一個 `stop_hook_active`）。痕跡 `converge_stop_block`。真機驗證 V-C2 待主控。

#### 2.14.3 設計取捨與落點

- 判準住 `tools/lib/sessionctl/cachestate.py`（冷熱，純函式）與 `converge.py`（收斂閘）；`roster.resume_gate` 改寫、`switch.py` 新增 `HARD_CTX_KEY` 與 `trace()`（痕跡寫入單一家，`handoff._trace` 委派它）、`handoff.is_advised` 唯讀查閂鎖；hook `sessionctl_guard.py` 在同一條 PreToolUse 條目上把 matcher 由 `SendMessage` 擴為 `SendMessage|Agent|Task|Workflow`，Stop 分支加推回（決策 6）。不放進 `context_budget_guard.block_verdict`：該檔 SPECIAL_FILES 棘輪餘裕 0，且其 `tier_of()` 以視窗比例早退（1M 視窗下 29 萬只有 29%），放進去要改早退順序，爆炸半徑大於新增一個 matcher。
- 浪費帳探針入 repo：入口薄殼 `tools/probe/waste_census.py`、判準在 `tools/lib/wastecensus/`（SA 原檔 714 斷言行逼近 750 紅線，加指標必破，故成套件）。新指標 M2b（冷續件數）、M2c（長等待重寫，按代理型別分組）、M2d（`long-runner` 零長等待占比）、M3d（阻斷／逃生／收斂阻斷次數）。
- 痕跡：`~/.autosdd/traces/autosdd_session_switch.jsonl` 新事件 `resume_gate_block`、`resume_gate_override`、`converge_block`、`converge_stop_block`（逃生口 `AUTOSDD_TRACE_DIR`）。

#### 2.14.4 已否決

| 代號 | 方案 | 理由 |
|---|---|---|
| X8 | 全域子代理 1 小時快取 | 浪費帳實測：多付的寫入溢價（約 0.75×全部子代理寫入量）與省下的 ≤60 分重寫相抵後為負（約 −3M～−13M 單位）；且續棒冷閘上線後更不划算 |
| X9 | 子代理以 5 分鐘內短輪詢保溫 | 屬定時喚醒保溫（任務書禁止）；平台的等價物是 1 小時快取 |
| X10 | 通知批次化／純確認回合阻斷 | 平台無此機制；喚醒那一回合的讀已經付了，阻斷只會多付一回合；改由收斂閘壓上下文上界 |
| X11 | 通用背景等待登記＋外部巡邏叫醒 | 叫醒互動視窗無文件依據；正解是每個等待自帶截止（決策 4） |
| X12 | 單支耗量預估閘 | 無預測器，誤攔不可回測；接續成本已由決策 1 封頂 |
| X13 | 另寫推送預檢工具 | 第二個家；快層本來就在 pre-push 裡，改順序即可 |
| X14 | 收斂閘門檻設在 R1 | 大多數主控回合都在 R1 以上，會逼人關守衛 |
| X15 | 無人窗口也「熱續放行」 | 放寬 §2.13.6 既有阻斷；E1 現場即無人窗口 |

#### 2.14.5 誠實劃界

- **收斂閘對事故本身不介入**：以派工事件重放事故 session，19:21:07 出聲後到 22:12:38 之間沒有任何 `Agent`／`Task`／`Workflow` 呼叫（事故的 78 分鐘是背景 `PowerShell` 輪詢加結束回合）。收斂閘壓住的是出聲後的**派工**與其上下文成長；事故形態本身由決策 4（等待自己會結束）與 Stop 時點的推回（決策 6，已升入第一期）處理。
- 🔴 v2.1.22 起「出聲後」前置取消、硬線出廠 850,000（§2.19 D1），以下為史料。出聲後多數 session 的後續派工都會被擋（重放：首次 ≥R1 後 202 次派工，門檻 290,000 時 174 次落在 ≥門檻）。這是設計意圖，也是守衛被整個關掉的最大風險；以痕跡 `converge_block` 與逃生口使用量監看，過高即回頭檢討（不是放寬方向鎖，而是檢討出聲條件）。
- 純讀、改、跑測試的連續小工作不被收斂閘與 Stop 推回擋（O-1 已接受的缺口）；以痕跡 `converge_block`／`converge_stop_block` 與逃生口使用量監看。
- 決策 3 依賴自訂子代理仍收到根 CLAUDE.md 與 1 小時寫入真的生效，兩者皆以真機驗證為前提；驗不過即撤回該檔。
- 主控在真人離開時閒置超過一小時的重寫沒有機械解；收斂閘只壓住單件代價的上界。
- **冷叫醒閘（DEF-200-588，2026-11-15 補；R3 修訂：E-HD-1 起包不分 live／acked 狀態、E-CW-1 起前提為「已封存（`.sealed`）／已 spawn／已 ack」，只寫完主控層不算，見 §2.18 D2）**：交接包已 finalize 的 session 若還掛著執行中的背景任務，任務結束時 harness 會把它叫醒；重寫發生在模型能反應之前，所以唯一擋得住的時點是交接後結束回合那一刻。`converge._finalized_wake` 在 Stop 時推回一次、要求 TaskStop（不看出聲、不看硬門檻；payload 沒有 `background_tasks` 欄就不判）。立案證據＝sid `eb1cb524` 於 2026-11-15 08:34:57 +08:00 的一筆 `cache_creation_input_tokens=235445`（電腦喚醒後等 CI 的背景行程結束，叫醒上下文 26.8 萬、已交棒的 session；五小時窗一次 13pp）。同案修掉接線順序：原 hook 先出聲就返回，只有背景 shell 在跑時判準層要推回、hook 卻只印一句話放行；改為先判推回、沒有才出聲。劃界：沒有交接包的 session 掛背景等待仍放行（平常等 CI 的正當用法，靠等待自帶截止時間小於快取壽命保護）；電腦睡眠會讓這個保護失效，此時代價上界由收斂閘的上下文門檻壓住。
- 額度百分比在逐字稿裡量不到；所有省下的量是公開價格比換算的推估，用來排序，不是額度承諾。
- 冷熱判準的 30 秒安全邊際是量測偏差補償（hook 判斷時刻早於實際請求時刻；探針實見一筆 299.995 秒間隔仍整份重寫），不是調參旋鈕，不開環境變數。

### 2.15 額度配速與快取保全：窗內配速床、趕工戳記、主控保溫的有條件裁定（2026-11-15；第一期＝配速床＋趕工戳記＋量測；保溫實作屬第二期）

> 數字一律現查：門檻與兩個配速床常數 `python tools/lib/quota_policy.py --print-env-example`；`--pace` 現況 `python tools/session_resume_planner.py --pace`；配速指標 `python tools/probe/waste_census.py --pace-metrics`（第一期落地後）。本節只寫判準、出處、方向與撤回門檻。驗收契約＝`docs/03_testing/contracts/TCS-TokenWaste-20261114.md` §10。
> 係數口徑：下列 pp＝五小時窗百分點（Fable 自軸，除非註明）。換算係數取 SA 兩個乾淨區間聯立（寫 5.5e-5、讀 1.7e-6、出 1.4e-4 pp／token），**樣本 n＝2、寫讀比可落 10～60**；本節每個結論都對「悲觀比 10」再驗一次，驗不過的標「不穩健」。所有省下的量是換算推估，用來排序與定門檻，不是額度承諾。

#### 2.15.0 立案與暴露證據（守衛面准入：三取一皆成立；`quota_gate.py`、`quota_policy.py` 皆在守衛面清單內）

掌舵者原話（2026-11-15 00:1x，sid `eb1cb524-de09-4ad5-a068-69fa180dc64b`）：「要解決LLM Cache消失的問題, 導致下次啟動會浪費很多Token……當Token一小時就用完時, 再次啟動就會有Cache消失浪費Token問題……是否需要保留5%~10%進行慢速工作或只與MML做簡易對話, 維持Cache, 等下一個五小時在繼續正常作業 2. 若沒有需要趕工, 將Token盡量維持分配五小時進行作業!」

1. **掌舵者真機回報**：同 sid 原話如上；主控親驗同 sid 2026-11-14 23:03 五小時窗 8%、2026-11-15 00:1x 56%（約 70 分鐘用掉 48pp，全是並行派工）。
2. **非構造性逐字稿**：sid `04b38d83` 2026-11-13T13:22:57Z `apiError:"usage_limit_reached"`、`status:"rejected"`、usage 全 0；halt 標記（binding＝five_hour）近 14 天 5 件（11-07 17:13、11-13 04:43、11-14 00:49、11-14 22:44 等；SA Q5），等待 15／47／164／167／191 分鐘。
3. **真實輸出**：本棒鏈 sid `ff7d69c4-aa33-4ced-bbf0-cbd780a539cd` 約 2026-11-15 08:56 的 gate 輸出 `kind=five_hour 43% … band=free horizon=far cap=None note=burn-ahead`＝已判超前、致動器零煞車；同 sid 08:51:17 的 `--pace`：weekly_scoped(Fable) 78%、剩 8467 分鐘、攤提 r=4.3（n=84）⇒ 每個五小時窗只配 3.4pp、本窗已用 38pp、餘裕 −34.6pp，而輸出寫「長窗自軸未達 converge ⇒ 出聲不收緊」。

#### 2.15.1 平台事實與資料來源（查閱日期 2026-11-15）

| 代號 | 事實（原文要點） | 出處 | 讀取者／可信度 |
|---|---|---|---|
| P1 | 主對話（互動回合、非互動 `-p`、Agent SDK）在訂閱額度內快取 **1 小時**；子代理、workflow、fork、compaction、session title 為 5 分鐘 | https://code.claude.com/docs/en/prompt-caching.md | Architect 親讀，SD 未覆核；高 |
| P2 | 每次命中快取會重設計時器 | 同上 | 同上 |
| P3 | `resume` 保留原 session 的系統提示並讀回仍在壽命內的前綴；**互動與 `-p` 的工具集是否相同文件未載** | 同上 | 同上；互動／`-p` 一致性＝〔OI-20261120-020〕待真機驗證 |
| P4 | 閒置超過壽命後的 `/compact`，摘要請求把整份歷史當未快取輸入重算（冷 `/compact` 最貴） | 同上 | 同上 |
| P5 | 閒置的 1 小時快取 session，Claude Code 可能自行壓縮（`idleCompaction`，v2.1.290 起可關） | 同上 | 同上；與保溫的交互＝〔OI-20261120-007〕待真機驗證（V-K3） |
| P6 | `/usage` 有「Prompt cache (main)」行；statusline 有 `prompt_cache` 物件（v2.1.251 起，likely cause v2.1.260 起） | 同上 | 同上；細節頁未讀 |
| P7 | 換模型、換 effort（Fable 5.1 起例外）、fast mode、非 deferred 的 MCP 增減、升級 Claude Code 皆失效；改 CLAUDE.md 中途不失效也不生效；nested CLAUDE.md 與 `paths:` rules 按需載入 | 同上 | 同上 |
| P8 | 循序 session 只有啟動時 git status 快照相同才共享前綴 | 同上 | 同上；與 SA 實測「新 session 讀約 3.26 萬＝系統層」一致 |
| S1 | 達上限時 harness 先注入 wrap_up 寬限，其後請求被拒、usage 全 0、拒絕請求不寫快取也不耗額度；此帳號 `overageDisabledReason:"out_of_credits"` 無超額緩衝 | 逐字稿 sid `04b38d83` 2026-11-13T13:22:50Z～13:22:57Z | SA 實證；高 |
| S2 | `claude -p -r` 在 TTL 內可命中：e9f8e2cb relay_seq 0（冷續）cache 寫 863,852；relay_seq 1（10 分後）寫 13,713／讀 143,329 | `autosdd_resume_cost.jsonl` | SA 實證；n＝1 組 |
| S3 | API 層快取：層級 tools→system→messages；改工具定義使其下全部失效 | https://platform.claude.com/docs/en/build-with-claude/prompt-caching | SA 親讀；高 |
| 補1 | 牌價倍數（相對基礎輸入價）：5 分鐘寫入 ×1.25、1 小時寫入 ×2，各模型皆同；**快取讀取因模型而異**——Fable 5.x／Mythos 5.x ×0.025、Opus 5.5 與 Sonnet 5.5 ×0.05、Haiku 5.5 與其餘模型 ×0.1 | https://platform.claude.com/docs/en/about-claude/pricing ；寫入倍數另見 https://platform.claude.com/docs/en/build-with-claude/prompt-caching 原文 | 主控派查閱棒 2026-11-15 補讀；寫入倍數為原文、讀取倍數由表內單價自除，抓取工具回傳未與原始 HTML 逐字比對；中高 |
| 補2 | 覆核 P1：訂閱額度內主對話預設 1 小時（API 金鑰／雲端／超額 credits 為 5 分鐘）；子代理即使在訂閱下也是 5 分鐘，**但可自行選較長的壽命** | https://code.claude.com/docs/en/prompt-caching | 同上；與 Architect 親讀一致＝兩次獨立讀取 |
| 補3 | 預設壽命 5 分鐘、每次使用刷新；壽命自「寫入或讀取該筆的請求開始」起算，不是回應結束 | https://platform.claude.com/docs/en/build-with-claude/prompt-caching | 同上；原文 |
| 補4 | 官方降低用量建議（任務間 `/clear`、自訂壓縮指示、Sonnet 做多數工作、冗長操作外派子代理、hook 先濾輸出、CLAUDE.md 目標 200 行內、閒置時的提示建議／回顧／閒置壓縮可關）；`/usage` 的「Prompt cache (main)」行顯示冷熱與壽命 | https://code.claude.com/docs/en/costs | 同上；原文 |
| 補5 | **快取讀取 token 如何折算進訂閱的五小時窗與週額度：文件未載**（費用頁只說方案內用量不以金額計） | 同 補4、補1 | 同上；〔OI-20261120-020〕待真機回歸量測 |

**對損益表的影響（2026-11-15 補讀後）**：SA／Architect 先前口述的「讀取 ×0.1」只對 Haiku 成立；主控（Fable）的牌價讀取是 ×0.025，牌價上冷重寫（×2）對保溫讀取的比是 80 比 1、不是 20 比 1。§2.15.2 的損益表以本帳號逐字稿回歸出的「每 token 佔五小時窗百分點」為準、不以牌價推算（補5：折算方式文件未載），故表內數字不改；牌價只作方向佐證——「等待 ≤5 小時時保溫勝過冷重寫」的結論方向不變且餘裕更大。補2 的「子代理可選較長壽命」是 §2.14.4 X9 之外的新選項，列入第二期前置評估，本期不動。

**仍未讀到**：settings-reference 的 `idleCompaction` 與 statusline 頁細節、changelog 2026-08-15～11-06 區段（只讀到 2.1.319～2.1.325，其中無快取壽命變更條目）、Anthropic 工程部落格與相關論文（未搜尋）。依賴這些頁的結論（statusline 是否帶 rate limit 欄位、idle compaction 觸發條件）維持〔OI-20261120-020〕「待真機驗證」或「未查證」，第二期動工前先讀。查閱受阻的成因＝唯讀網路查閱與派代理共用同一個扇出上限（本輪兩個 session 共 5 筆以上真實阻斷）；修法會動守衛面，另成一批、立案與修復同一個 commit。

#### 2.15.2 決策

**D1　窗內配速床（pace floor）：把「超前」由出聲變成 cap 的煞車力**

缺口（讀程式確認）：`quota_pace.burn_step` 判超前只把該軸視野夾到 far（乘數 0.5），而 free 帶（<50%）`_base_cap=None`，`None×0.5` 仍是 `None` ⇒ **超前在 free 帶對 cap 零煞車力**（上列證據 3）；攤提 `band_inputs` 只在長窗自軸達 converge 才收緊（2026-08-16 掌舵者「use-it-or-lose-it」裁決），週軸 <70% 時五小時窗完全不攤平。

機制：只抬高餵給 `pct_band` 的水位、永不調低。

- 允許線 `allowed(t) ＝ 100 × elapsed_frac ＋ B`，`B ＝ pace_burst_pp`（出廠 20，窗初容許一波並行派工）；`elapsed_frac ＝ 1 − 剩餘分鐘／窗長`（與 `quota_pace.lead_pp` 同一算式，不另寫第二份）。
- `over ＝ pct − allowed`：`over ≤ 0` ⇒ 不動；`0 < over ≤ S` ⇒ 餵入水位至少 `converge_pct`；`over > S` ⇒ 至少 `prepare_pct`；`S ＝ pace_step_pp`（出廠 10）；上界 `halt_pct − 1`（推導值永不觸發 halt，同攤提）。
- 只作用在**最短窗軸**（由 `quota_pace.windows()` 的窗長導出，不認桶名；`session` 與 `five_hour` 同窗長者各自以自己的水位算）。
- 動作＝既有致動器：水位抬進 converge／prepare 帶後，`quota_gate` 的 300 秒扇出 cap（rc 2 擋 `Agent`／`Task`／`Workflow`；`WebFetch`／`WebSearch` 自 §2.16 起不進此帳）自然收緊；**零新致動器**。主控自己的呼叫不受 cap 管（那是 §2.15 之外的成本題，見 D4／分期表）。
- 免套用（回原值，逐位元等於無本功能）：① 趕工戳記有效；② 任一更長窗軸距 reset 的分鐘數**小於**短窗剩餘分鐘（長窗在本短窗內就翻頁⇒用掉不留；等於不免）；③ 窗長或距離不明（`lead_pp` 回 `None` 的同一組前置）；④ 清倉授權（`quota_burndown`）對該軸 `hold` 為真（SD 補：清倉＝操作者明示要把剩餘額度用盡，配速床不得與之相抗）。別家模型的 model-scoped 軸（`_amort_skip` 遮罩）既不算短窗也不算免套用②的長窗。
- 與 2026-08-16 裁決相容：`B＝20` 時允許線在已過 80% 窗長（300 分窗的第 240 分鐘）起 ≥100 ⇒ 床自動消失，短窗剩餘額度照樣可在窗尾用完；床改變的是**速率**、不是總量。

例算（五小時窗＝300 分、預設 B＝20／S＝10／converge 70／prepare 85；cap 為 `quota_policy._cap_for` 現值：converge×far＝2、prepare×far＝1）：

| 情境（已用／剩餘分鐘） | 允許線 | over | 餵入水位 | 預期 cap | 出處 |
|---|---|---|---|---|---|
| 38pp／247 分（已過 53 分） | 37.7 | +0.3 | ≥70（converge） | 2 | 2026-11-15 08:51 `--pace` 實測點 |
| 43pp／244 分 | 38.7 | +4.3 | converge | 2（今天印 `cap=None`） | 同日 08:56 gate 輸出 |
| 48pp／230 分（已過 70 分） | 43.3 | +4.7 | converge | 2 | 2026-11-14 夜「70 分鐘 48pp」形態 |
| 60pp／210 分（已過 90 分） | 50.0 | +10.0 | converge（邊界：`over＝S` 不進 prepare） | 2 | 邊界例 |
| 61pp／210 分 | 50.0 | +11.0 | ≥85（prepare） | 1 | 邊界例 |
| 99pp／30 分（已過 270 分） | 110 | −11 | 原值 | 不動 | use-it-or-lose-it |

**D2　趕工戳記 `sessionctl rush`：自帶到期的人工宣告，只關配速床**

- 形態＝有效期戳記，不是環境變數（X23）。`python tools/sessionctl.py rush --hours <H> --why "<WHY≥8字>"` 寫戳記檔（`endurance_env.trace_dir()/quota_rush.json`，持久目錄，跟 `quota_burndown` 的落款同一個家）；`--off` 撤銷；`--status` 查。到期即失效（讀取端判斷，無常駐程式）。
- 有效期上限 5 小時（`H` 須 `0 < H ≤ 5`）；超過、非數字、`why` 去頭尾空白後少於 8 字，或 `AUTOSDD_UNATTENDED` 有設 ⇒ 拒絕（rc 2）。讀取端對無人窗口同樣一律忽略戳記（無人窗口無人可宣告趕工；較緊的方向），**不分載體**：`overlay()` 在 `AUTOSDD_UNATTENDED` 有設時連手設的 `AUTOSDD_QUOTA_PACE_RUSH_UNTIL` 一併移除。讀取端對 `why` 去頭尾空白後不足 8 字的戳記也視為無戳記（與寫入端同一條下限）；讀取位置＝寫入端此刻會落腳的那一處（`endurance_env.trace_dir_peek()`，與 `trace_dir()` 同判準、不 mkdir），主居所健康時不併讀系統暫存（2026-11-15 安全審查 P3-1～P3-3 修復）。
- **射程只有配速床**：既有四道門檻、攤提、halt、cap 階梯一律照舊 ⇒ 不放寬任何既有門檻。誰能開：掌舵者明示或任務書宣告「趕工」時由主控執行，`why` 引座標。
- 承載（SD 對 Architect 稿的修正，見 §2.15.3）：戳記由 `quota_gate.policy_env()` 的出口疊成 `AUTOSDD_QUOTA_PACE_RUSH_UNTIL`（epoch 秒；自帶到期；hook 每次觸發重讀 ⇒ 開了戳記後**已在跑的其他 session 下一次呼叫即生效**，不必重啟），經 `load_policy` 進 `Policy.pace_rush_until`；`decide()` 以 `now` 判有效。所有走 `policy_env()` 的消費端（gate、`--pace`、簡報、無人巡邏）因此看到同一個 cap，不會出現「同一件事兩個數」。
- 痕跡：`pace_rush_on`／`pace_rush_off` 與配速床抬水位的 `pace_floor` 落同一個檔 `autosdd_pace_floor.jsonl`（持久痕跡目錄），供 M-P4／M-P7 取數。

**D3　與「週額度常態用到 100%」（掌舵者 2026-11-07 指令）如何同時成立**

- 換算：同一次 `--pace`（2026-11-15T08:51:17+08:00，sid `ff7d69c4`）Fable 週軸剩 22pp、剩 8467 分鐘、r＝4.3（n＝84）⇒ 一個滿 100pp 的五小時窗約等於週軸 23pp ⇒ **週額度只夠約 4.3 個滿窗**。窗多、週少：把五小時窗攤平不會讓週額度用不完，真正稀缺的是 Fable 週軸，不是五小時窗。
- 床只改速率不改總量（見 D1 末條）；週軸在短窗內翻頁時免套用（免②）；掌舵者宣告趕工時全關。
- 護欄指標 M-P4 持續量週軸 reset 前的最後讀數；基線與撤回條件見 §2.15.7。**任一週低於基線且該週 reset 前 24 小時內有 `pace_floor` 落款 ⇒ 撤 D1**（週用滿是上位目標）。

**D4　保溫（keep-warm）裁定：主控在條件內有條件推翻 X9；子代理維持否決；實作屬第二期**

損益（Fable 主控、1 小時快取、每 50 分保溫一次；K＝⌈T／50⌉；c＝單次保溫、W＝冷重寫、S＝交接開新 session；中心係數／悲觀比 10）：

| 上下文 N | c（pp） | 等 3 小時（K＝4） | 冷重寫 W | 交接開新 S | 保溫勝過重寫的 K* 上限（中心／悲觀） |
|---|---|---|---|---|---|
| 10 萬 | 0.18 | 0.7 | 5.5 | 5.7 | 31／10 |
| 20 萬 | 0.35 | 1.4 | 11.0 | 6.2 | 31／10 |
| 30 萬 | 0.52 | 2.1 | 16.5 | 6.7 | 32／10 |

撞牆等待實測 5 件（15／47／164／167／191 分）⇒ K≤4，**悲觀比下仍 ≤10 ⇒「≤5 小時等待時保溫勝過冷重寫」穩健**。保溫 vs 交接：N≥20 萬時 S≈6～7pp 一次付清，之後每次呼叫少讀 (N−11 萬)×1.7e-6 ⇒ 30 萬時約 13 次回本、25 萬約 25 次、20 萬約 39 次（悲觀比約 ×2.4；SA 同表另以 27 次計 20 萬，口徑差在讀取係數取整，兩者皆 n＝2 聯立）。

決策表（純函式 `keepwarm_verdict(N, 預期等待 T, 是否有下一步)` 的契約；第二期實作；6 萬下界與表格取值為判斷值、不穩健，以回放校）：

| N ＼ 等待 T | ≤55 分 | 55 分～3 小時 | 3～5 小時 | >5 小時／未知 |
|---|---|---|---|---|
| <6 萬 | 無動作 | 放棄 | 放棄 | 放棄 |
| 6 萬～R1(25 萬)，有下一步 | 無動作 | 保溫 | 保溫 | 保溫至 K_max＝6 後放棄 |
| 6 萬～R1，無下一步 | 無動作 | 放棄 | 放棄 | 放棄 |
| ≥R1 | 無動作 | 交接 | 交接 | 交接 |

- 情境一（五小時窗提前用完等 reset）：`five_hour ≥ 100−R`（保溫保留 **R＝5pp**，只作用在 five_hour 軸、不碰週軸 halt，`HALT_PCT=100` 的週額度用滿目標不受影響）∧ 距 reset ≥55 分 ∧ N<R1 ⇒ 停工後保溫（每 50 分一次至 reset）；N≥R1 ⇒ 牆前預先交接；距 reset <55 分 ⇒ 無動作（1 小時 TTL 覆蓋）；**撞到 100% 才想保溫不可行**（S1：被拒請求不讀不寫）⇒ 保溫必須在牆前預留。5pp 夠用的依據：K≤4×c≤0.45＝1.8pp，×2 誤差＝3.6≤5；保留 10pp 多留 5pp 純浪費（X17）。
- 情境二（主控閒置等人／等背景任務）：背景任務不保溫，維持 §2.14.2 決策 4（等待自帶截止 40 分 <60；**在飛背景子代理期間的保溫見 §2.18 D1**——`sessionctl watch` 的 keepwarm 把決策 4 套到無法自帶截止的子代理上）；等人且 N<R1 且有明確下一步 ⇒ 回合結束前排保溫，上限 K_max＝6（約 5 小時），人回來即自然停止（6×0.45＝2.7pp 低於 W 的悲觀上限）；等人且 N≥R1 ⇒ 交接；無下一步 ⇒ 放棄（讓它過期，0 成本）。
- **誰發保溫請求**：互動視窗＝本 session 自己的 `ScheduleWakeup`（50 分）——同行程、同系統提示、同工具表，前綴相同是結構保證（P2）；外部 `claude -p -r` 只用於無人窗口（本就是 `-p`；S2＋P1），互動視窗不用（X16）。保溫回合固定字面：「保溫回合：不做任何工作，重排下一次 ScheduleWakeup（50 分）後結束」，輸出 ≤50 token。
- 與 X9 的關係：§2.14.4 X9 否決的是「子代理以 5 分鐘內短輪詢保溫」（每小時 12 次、屬定時喚醒保溫），**維持不變**；本決策是**主控（1 小時桶）在上列條件內的保溫**，推翻 X9 對主控的適用範圍，不推翻對子代理的否決。前置真機驗證 V-K1～V-K4（TCS §10.7）全數通過前不得實作；任一不過 ⇒ 本決策改寫為「已驗證不可行」。

**D5　量測：補指標，不新增只出聲的提醒**

原定第一期補量測 M-P1、M-P3、M-P4、M-P7、M-C1（`waste_census` 套件新增配速指標模組）與 AC-7 回放（`--replay-pace-floor`）；**實作回填（2026-11-15）：兩者本期未做，改列後續期**（見 §2.15.5 實作狀態回填）；M-P2、M-P5、M-P6 的分子要等第二期保溫上線才有，第一期以既有 M1（主控閒置逾 1 小時重寫）作 M-P2 代理指標。定義與基線見 §2.15.7。

#### 2.15.3 設計取捨與落點

- 判準住新檔 `tools/lib/quota_pace_floor.py`（純函式、零 I/O、Python 3.9 可載入，同 `quota_pace` 的相容紀律）；趕工戳記與痕跡住新檔 `tools/lib/quota_rush.py`（含 `cli`）；`tools/sessionctl.py` 只加分派 `rush`。兩檔皆在已登記的扁平家族 `tools/lib/quota_*.py`（Root_Layout §3 額度守衛列），不另成套件。
- **對 Architect 稿的三處以程式為準的修正**：(a) `quota_pace.py` 現為 371／400 斷言行（餘裕 29），配速床＋說明行約 50 行放不進 ⇒ 判準獨立成檔，`quota_pace.resolve()` **不動**，由 `quota_policy.axes_of` 在 `resolve()` 之後以 `quota_pace_floor.apply` 後處理（無循環匯入）；(b) Architect 稿的 `decide(..., rush=False)` 逐呼叫端透傳，但 `decide()` 的生產消費端有八處以上（`quota_gate` 四處、`quota_messages`、`session_brief` 兩處、`quota_escalation`、`relay_machine`、`selfimproving`…），逐點改會漏、且 `quota_gate.py` 是 hub tier（500／500，餘裕 0）⇒ 改以 `Policy.pace_rush_until` 承載、由 `policy_env()` 出口一次疊入（見 D2）；(c) 戳記檔放持久痕跡目錄（`endurance_env.trace_dir()`，與 `quota_burndown` 落款同家，沙箱可由 `AUTOSDD_TRACE_DIR` 圍籬）而非 `~/.autosdd/quota_rush.json`，避免測試讀到開發機真實戳記。
- **`draining()` 不吃配速床**（`decide(..., pace_floor=False)`）：PRD §4.3 的 DRAIN 判準是原始 U5h 對 DRAIN 線；床把水位抬進 prepare 帶後 `band ∈ DRAINING_BANDS` 會讓「不得壓縮」在水位 55pp（已過 60 分、允許線 40）時就成立，與 context 守衛要求壓縮相衝（TCS §10 AT-QP-37）。`compact_margin_breached` 本來就讀 `axis.pct` 原值，不受影響。
- **床抬到 prepare 帶的副作用**：`quota_gate.quota_prepare_actions` 掛在 `band == PREPARE`（寫可重啟點任務書，一個 reset 視窗只做一次）；床把水位抬進 prepare 時同樣會觸發（攤提抬水位今天已是同一路徑）。列入 §2.15.6 劃界與 M-P 監看，不另設旁路。
- `quota_gate.py` 淨行數須 ≤0：現餘裕 0，需要新增的接線約 3～4 行（匯入 `quota_rush`／`quota_pace_floor`、gate 路徑一行落款、`pace_report` 一段）——Developer 動工前先抽出等量程式（候選：halt 標記三函式、`pace_state`＋`settled_quota`），同 commit 重釘 hub 棘輪，**不得調高 hub 預算**。
- 回放（**後續期，未落地**）：`--replay-pace-floor` 以 `quota_burn.jsonl` 每列（需帶 `resets_at`）重建 `QuotaState` 各算一次有床／無床的 cap，輸出「床會開的列數」與五件撞牆窗各自最早開床時刻；不設通過數字，交 QA 判讀。

#### 2.15.4 已否決（續 §2.14.4 的 X8～X15；F3＝X9、F14＝X8 沿用不另編）

| 代號 | 方案 | 理由 |
|---|---|---|
| X16 | 互動視窗由外部排程 `claude -p -r <sid>` 保溫 | 互動行程不會看到 `-p` 追加的回合 ⇒ 同一逐字稿兩條鏈頭（§2.11 的 OTHER_DRIVER 判準會誤觸）；互動與 `-p` 工具集是否相同文件未載；同行程 `ScheduleWakeup` 是結構保證 |
| X17 | 額度保留 10%（掌舵者提案的上緣） | 實測等待 K≤4×c≤0.45＝1.8pp，×2 誤差仍 <5；多留 5pp 純浪費；5% 夠 |
| X18 | 換 session 門檻改成「pp／回合」 | 逐字稿量不到每請求 pp（落款 691 筆／2.5 月）；閘門輸入必須逐請求可量；pp 模型只用來**選** token 門檻的值 |
| X19 | 撞牆後才保溫、或等 harness 寬限再做 | 100% 後請求被拒（S1）；wrap_up 寬限只夠收尾 |
| X20 | 第一期就以 `updatedInput` 自動改派工模型 | 平台行為未驗證；阻斷形態可做但暴露證據不足，移第二期（`model_hint` 仍只建議） |
| X21 | 以 `pace_ceiling` 驅動攤平 | 它只改 horizon，free 帶 cap=None 時零煞車（D1 缺口） |
| X22 | 用 sleep／延後派工攤平 | 屬等待壞形態（鐵律六）；cap＋阻斷是既有致動器 |
| X23 | 趕工用環境變數 | 改 env 要重啟、易忘關；戳記自帶到期、可稽核 |
| X24 | 配速床也套長窗（週） | 週已有攤提；套上會與「週用滿」直接衝突 |
| X25 | CLAUDE.md 改 `@import` 拆檔瘦身 | import 在載入時展開，token 不變 |
| X26 | fork 子代理共用父快取 | fork 跑主控模型、`model` 覆寫被忽略（根 CLAUDE.md 已禁） |
| X27 | 快取冷時仍以 `/compact` 當收斂出口 | P4：冷 compact 整份 uncached 重算加摘要輸出，比交接貴；出口文字改「只給交接」屬第二期（C-5） |

#### 2.15.5 分期

| 期 | 內容 | 前置驗證（不依賴者標「無」） |
|---|---|---|
| 第一期（一支開發棒、一個五小時窗；**已落地＝D1、D2、文件與連動面**；D5 量測與 AC-7 回放未做，順延至後續期） | D1 配速床、D2 趕工戳記、D5 量測（M-P1／P3／P4／P7、M-C1、AC-7 回放）、文件與連動面 | 無（不依賴未驗證的平台行為）；真機 V-P1～V-P5（TCS §10.6） |
| 第二期 | 保溫致動（`keepwarm_verdict`＋ScheduleWakeup 50 分，R＝5pp 的 five_hour 專屬停工線）；牆前預先交接＋reset 時一次性 `handoff --spawn`（**已由 §2.17 落地**）；R1 下修（25 萬→20 萬；以 `--replay-hard-ctx` 回放「首次 ≥20 萬後的主控呼叫數」中位 >95 為條件）；冷時只給交接出口（C-5）；模型降級阻斷（opus／fable 在 converge 以上被擋、行內理由逃生；另需暴露證據，無則登記理論洞）；statusline 每請求取樣；扇出 cap 外加同時在跑代理數上限（第一期上線 7 天後 M-P1 未改善才做） | V-K1～V-K4（保溫）、V-S1（schtasks 開互動視窗）、V-M1（statusline 欄位）；動 `.claude/` 須主控親套 |
| 第三期 | 無人窗口 `claude -p -r` 保溫；C-4 開場瘦身（根 CLAUDE.md 82.6 KB→約 45～50 KB，估算非量測；獨立 SDD 鍵）；C-1 主控模型切換自動化（Fable 週軸收緊且超前時主控改 Sonnet，「Fable 當用則用」偏好衝突，待掌舵者以互動選項裁定） | V-U1（同 sid 連續兩次 `-p -r` 間隔 50 分仍命中，且與哨兵雙駕駛判準共存不誤判）、V-C4（子代理與 `-p` 是否收到 rules 與 skill 描述） |

後續期的細項本節只登記前置與方向，**本期不寫 AT**。

**實作狀態回填（2026-11-15，依實作事實改規格；WHY＝規格不得宣稱磁碟上不存在的東西）**：第一期實際落地 D1 配速床（`quota_pace_floor`）、D2 趕工戳記（`quota_rush`，經 `sessionctl rush`）、為騰出 hub 餘裕自 `quota_gate` 抽出的 `quota_halt_marker`（原稿未列、gate 以單行 re-export）。**未落地、順延後續期**：D5 的配速指標與回放模組（TCS §10 的 AT-QP-56～63）。實作與原稿的六處差異：
1. 免套用的「短窗」加上界（最長 1440 分鐘，**含等號**：恰 1440 分仍算短窗、1441 分起不算；AT-QP-17c 釘住邊界）：只剩週軸時 session 無鄰軸可繼承窗長，最短窗軸會變週軸，床會對週軸生效、違反 X24 與「週用滿」；AT-QP-17b 釘住。
2. AT-QP-19 的數字改 55／70（窗 200）：原稿 40／60 算不出 70／85。
3. AT-QP-38 原稿「既有 M7 判準對全文綠」於改前即不成立（`pace_report` 第一行本無 `kind=`）；改為只對本期新增的床段與 describe 句判 M7（AT-QP-70）。
4. `log_floor` 一次決策只落一列（取超線最多的軸）。
5. ~~`Decision.pace` 的 hold 固定為空~~（2026-11-15 安全審查 P3-4 修復：`decide()` 帶 burndown 時以 `burndown.masks()` 的 hold 傳入 `_floors`，`pace` 與實際餵入水位同源，hold 軸報 `exempt-hold`、不再誤落 `pace_floor` 列污染 M-P4 撤回分子；回歸鎖＝`test_quota_rush.py::ReviewP3HardeningTest::test_p3_4_*`）；`burndown.apply` 內部呼叫 `axes_of` 仍預設套床（生產無 `pace_floor=False` 搭 `burndown` 的組合）。
6. AT-QP-55 的站點表登記 11 個檔（含三支探針模擬器與 doctor 的直接 `load_policy`）。
另：趕工戳記讀取端改走唯讀路徑查找（不得在 `--check` 時憑空建立痕跡目錄），回歸鎖＝`ReadSideCreatesNothingTest`。

#### 2.15.6 誠實劃界

- 床與趕工戳記是**判斷值**：`B＝20`、`S＝10` 未量測，只准下修；第一期以回放（AC-7）與 M-P7 校正。M-P7 過高（>50% 窗有趕工戳記）代表床太緊，處置是檢討判準，不是放寬方向鎖。
- 換算係數 n＝2、寫讀比可落 10～60；Sonnet／Opus 係數量不到，D4 的表只適用 Fable 主控。落款稀疏（691 筆／2.5 月）是換算率與曲線的最大誤差源，上線後若有 statusline 取樣才能收斂到 ±5%（V-M1）。
- 配速床只管**扇出**（cap）；主控自己的呼叫（本窗 5.5k 新增寫入／呼叫、0.4～0.75pp／呼叫）不受 cap 管，真正的省量要靠 C-1／C-4／C-6（第二、三期與慣例），本期不宣稱解決。
- 「床擋過派工」的證據＝`pace_floor` 落款存在（床抬過水位、cap 因而比無床時更緊），不證明某一次派工因此被拒；M-P4 的撤回條件以此為近似。
- 床抬到 prepare 帶會觸發 `quota_prepare_actions`（任務書落盤，視窗內只做一次）；若觀察期內該副作用過於頻繁，檢討的是 S（`pace_step_pp`）的取值，不是在 prepare 帶開旁路。
- 趕工戳記與 `AUTOSDD_QUOTA_PACE_RUSH_UNTIL` 載體**不具防偽性質**（同 `quota_burndown` 的誠實聲明）：只讓事後可稽核、失效可偵測；手設該環境變數等同趕工至該時刻，仍受 5 小時上限約束。
- `ScheduleWakeup` 沒有任何憑證（不寫磁碟、無登錄），保溫的失效是靜默的；第二期以 M-P5（保溫請求命中率，逐字稿事後量）與 V-K1 的「喚醒間隔≈50 分」判準補這個洞。
- 理論洞（P4，登記不修；DEF-200-591 審查所列，無暴露證據）：`quota_policy_env._parse_env_number` 不判 NaN；互動窗口內子代理也能發戳記（設計自承只可稽核）；子代理 PreToolUse payload 是否必帶 `agent_id` 未真機驗證。
- 第二期前置真機驗證**全數未做**；statusline 欄位、idle compaction 觸發條件、價格比皆「未讀到」，不得據以宣稱。

#### 2.15.7 指標、基線與撤回門檻（觀察期：2 個完整週額度週期＝14 天；第 7 天中期檢查只看回退判定；評估法＝中斷時間序列＋逐列回放，n 小時不做 A/B）

| 指標 | 定義與資料來源 | 基線（含樣本與不確定度） | 改善判定 | 撤回判定 |
|---|---|---|---|---|
| M-P1 撞牆次數 | halt 標記（binding 為五小時窗軸，窗長以文法判）件數／週 | 2.5／週（14 天 5 件，SA Q5；n 小） | 連 2 週 ≤1／週 | ≥基線 |
| M-P2 牆後冷重寫 | 第一期以既有 M1（主控閒置逾 1 小時重寫）作代理；起因＝額度牆的細分待第二期 | 13 件（SA；起因判讀為 SA 腳本，未入 repo） | −50% | 不降 |
| M-P3 窗內早燒 | 窗前 40% 時間內水位 ≥70 的窗占比（`quota_burn.jsonl`，需帶 `resets_at`、窗內 ≥3 樣本） | 28 個可辨窗中 1 個＋2 個撞牆窗（落款稀疏） | 降為 0 | — |
| **M-P4 週用滿（護欄）** | 週軸 reset 前最後讀數（`quota_burn.jsonl`，末列距 reset ≤24 小時者；以窗長 ≥10080 分的軸、reset 時刻取整到小時分組） | **weekly_all：9 週、中位 90、範圍 72～98**；weekly_scoped 同 9 週中位 83、範圍 43～96（SD 本棒自 790 列、2026-08-19～11-15 現算；末列常在 reset 前數小時，**低估偏差**；reset 時刻在不同週漂移） | 不低於基線中位（不退化線 90；目標 95） | 任一週低於 90 **且** 該週 reset 前 24 小時內有 `pace_floor` 落款 ⇒ 撤 D1 |
| M-P5 保溫命中（第二期） | 保溫請求 read／(read＋creation)（逐字稿） | 無 | ≥0.95 | <0.8 ⇒ 撤保溫 |
| M-P6 保溫成本（第二期） | 保溫實耗 pp 對預測 | 無 | 實耗 ≤2×預測 | >保留 R ⇒ 撤 |
| M-P7 趕工使用率 | 有趕工戳記的窗占比（`autosdd_pace_floor.jsonl` 的 on 事件與 `until`） | 0（本功能新） | — | >50% ⇒ 床太緊，回頭校判準 |
| M-C1 主控每呼叫新增寫入 | 主控 sid 平均 `cache_creation`／請求（逐字稿） | 本窗 5.5k（SA 單窗） | ≤2.5k | — |

證偽前提：上線後若 statusline 取樣可得，重算換算係數；寫讀比落在 10～60 以外，D4 的表全部重算。

### 2.16 網頁讀取不進派發帳（2026-11-15；DEF-200-590）

- **暴露證據**（真實逐字稿）：subagent `agent-a4e1e457bf095f721.jsonl` 第 155／156／167 筆、`agent-aaf1e558ab98a0469.jsonl` 第 127 筆，`PreToolUse:WebFetch hook error` ⇒ 逐字「`band=converge … cap=2 … 每 300s 最多 2 次扇出，本視窗已用 2 次 ⇒ WebFetch 本次不執行`」（binding=`weekly_scoped` 78%）。查閱型子代理連讀兩頁即被擋。
- **成因**：`quota_gate.quota_gate()` 對 `BLOCKING_TOOLS` 全員一視同仁——`WebFetch`／`WebSearch` 與 `Agent`／`Task` 共用同一本派發帳（`claim_dispatch`）與同一個 `cap`。派發帳的設計前提（§2.6／ADR-XPLAT-005）是「一次派發＝生出一個會持續燒額度的 agent」；網頁讀取不生出任何 agent、單次成本是一頁文字，不屬於該前提。後果雙向：網頁讀取吃光 cap 名額 ⇒ 擋住真正的 `Agent` 派發；`Agent` 派發吃光名額 ⇒ 擋住查閱。
- **決策**：新增 `quota_gate.WEB_READ_TOOLS = ("WebFetch", "WebSearch")`；PreToolUse 於派發邊緣對它們**不記帳、不比 cap**（`decision.cap > 0` 時直接放行）。零新環境變數、零新逃生口、不放寬任何門檻。
- **保護不變弱（三處仍擋）**：① halt 帶（≥ `halt_pct`）在豁免之前就 rc=2 返回，網頁類照擋；② `cap <= 0`（量不到而持久沿用 0 的遲滯）不豁免，落回派發帳照擋；③ context 尺的高水位阻斷走 `context_budget_guard.BLOCKING_TOOLS`（本修不動，仍含網頁類）。`Agent`／`Task`／`Workflow` 行為逐字不變。
- **已否決**：另開第二本網頁專用帳與第二個 cap（多一組門檻與環境變數，而網頁讀取本身不生出併發，計數無對象）。
- **劃界**：網頁讀取的 token 成本仍落在本 session 的 context 與額度，由 context 尺與額度 halt 帶節制；本節只修「被當成派人」。
- 回歸鎖：`tools/tests/test_context_budget_guard.py::WebReadsAreNotDispatchesTest`。

### 2.17 額度自願停工的續航（park）：停工必掛憑證、到點由新 session 帶交接包接手、Stop 守衛只看短窗原始讀數（2026-11-16；DEF-200-594～596；已實作，真機驗證待做）

> 數字一律現查：額度門檻 `python tools/lib/quota_policy.py --print-env-example`；續航量測 `python tools/probe/waste_census.py --resume-metrics --since-days 14`；park 現況 `python tools/sessionctl.py park --status`。本節只寫判準、出處、方向與撤回門檻。驗收契約＝`docs/03_testing/contracts/TCS-SessionPark-20261116.md`（下稱 TCS）。**本輪只做 H 路**；同 session 背景等待者（W 路）列為否決案 X38。

#### 2.17.0 立案與暴露證據（守衛面准入：三取一皆成立；`session_resume_planner.py`、`tools/lib/sessionctl/**`、`.claude/hooks/check_pending_handoff.py` 皆在守衛面清單內）

1. **掌舵者真機回報**：sid `798a7bf1-a991-4a08-8ab8-d0736296f823`，2026-11-16 08:54（+08:00）「為何又停在這理要我下指令繼續做呢?」。
2. **非構造性逐字稿**（座標＝`~/.claude/projects/<repo slug>/798a7bf1-….jsonl` 的行號）：
   - 行 634（2026-11-15T19:17:12.620Z＝03:17 +08:00）最後一則 assistant：「…五小時額度已到 98%（約 04:00 重置），這一窗先停在這裡…」；usage input 2／cache_read 217,962／cache_creation 1,482（上下文約 219,446）。
   - 行 635 `stop_hook_summary`：三支 Stop hook 都跑了，無輸出、未阻斷。
   - 行 637（2026-11-16T00:54:03.896Z＝08:54，`origin.kind=human`，443 字）：掌舵者回來。行 640（00:54:22.783Z）第一個回合 cache_creation 188,230／cache_read 32,748（只命中系統層，約 10.4pp）。
   - 04:00 reset 到 08:54 之間沒有任何 assistant 記錄＝**閒置約 294 分鐘**；`quota_burn.jsonl` 該窗 `resets_at.five_hour` 為 2026-11-15T20:00Z（＝04:00 +08:00）。
3. **真實輸出（墊高現象）**：五小時軸原始 23%、剩 43 分，加上 `seven_day`／`weekly_scoped(Fable)` 各 78%、剩 8467 分、攤提比 4.3 ⇒ `Decision.per_axis` 的五小時軸 `band=prepare`、`note=burn-thrifty+amortized`（`Axis.pct` 仍為 23.0）。照 `Decision.band` 判，每一回合都會被推回（見 D2、否決 X32）。

成因鏈：準備帶訊息叫主控「收斂到可重啟點」，而能讓哨兵接手的 halt 標記在 `AUTOSDD_QUOTA_HALT_PCT=100` 下要到 100% 才寫 ⇒ 從 prepare 帶停工到真正撞線之間是無人區；哨兵只認撞線、寬限提示、halt 標記、idle，這一場三者皆無而判 `patrol`（要靜止滿 6 小時才解除，任何分支都不續跑）；`check_pending_handoff.py` 詞表只收「您」字系列，漏掉「仍由你決定」；另一項暴露：停工訊息把人導向「在冷掉的 21.9 萬上下文舊視窗說一聲繼續」。

#### 2.17.1 平台事實（查閱日期 2026-11-16）

| 代號 | 事實 | 出處 |
|---|---|---|
| Q1 | `autoContinueAtUsageLimit` 只在「用量上限在任務進行中擋下 Claude」時等待並續接；`quota_auto_resume_fired／stale／disabled` 為 Notification（v2.1.234 起）；睡眠逾約 30 分改等 Enter | https://code.claude.com/docs/en/interactive-mode（§2.10 已引同源） |
| Q2 | `ScheduleWakeup` 1 分～1 小時、只用於自訂步調 `/loop`；無憑證 | https://code.claude.com/docs/en/tools-reference；根 CLAUDE.md〈工具選型〉 |
| Q3 | 主控快取 1 小時、子代理 5 分鐘；每次命中重設計時器 | https://code.claude.com/docs/en/prompt-caching；§2.15.1 |
| Q7 | Windows 排程工作的 `S4U` 登入類型落在 session 0（無桌面）；`Interactive` 只在使用者登入時跑 | `session_resume_planner._SCHTASKS_PRINCIPAL` 註解；官方 Task Scheduler 語意 |
| Q8 | launchd 不報 next-run；睡著的 Mac 不被喚醒 | `schedule_backend.py` 檔頭〈誠實劃界〉（本 repo 真機實測） |

`ScheduleWakeup` 在用量等待期間觸發時保留或丟棄＝查不到，本節不依賴它（X29）。

#### 2.17.2 決策（實作座標：`tools/lib/sessionctl/park.py`、`park_cli.py`）

**D1　`park`：停工是一個有型別的狀態轉移。** 因額度停工前必跑 `python tools/sessionctl.py park`。流程順序是契約（測試以呼叫序列斷言）：政策閘 → 讀 reset → 交接包 `finalize`＋`spawn_preflight` 預演 → 取代舊標記（先撤舊排程並驗證）→ 登記一次性排程取憑證 → 寫標記（寫失敗即回滾排程）。純函式 `park_route(wait_s, *, unattended, mode, carrier_ok)` 只回 `H`／`REFUSE`：無人窗口、模式非 `auto`、無排程載具、reset 量不到（不假設 5 小時，§2.1）皆 `REFUSE`，其餘一律 `H`。`park --done --why "<≥8 字>"` 是「沒有剩餘工作」的唯一豁免；`park --cancel` 撤排程；`park --status [--verify]` 現況；`park --at <ISO> --why …` 供週額度等明示停工（須帶 offset、在未來、上限 8 天）。成功時多印一行：「park 已掛好：到點（…）若這個 session 沒有人在動，就由新 session 帶交接包接手。現在可以結束回合；不要請人回這個視窗接手。」

**D2　Stop 判準 `park.stop_verdict`（純函式；接在 `converge.stop_verdict` 尾端：`_converge_stop(...) or _park_stop(...)`，`sessionctl_guard.py` 行為零改動）。** 全部成立才推回一次（`decision:block`）：① 非 `stop_hook_active`、非 `AUTOSDD_UNATTENDED`、`AUTOSDD_SESSION_SWITCH_MODE=auto`、`AUTOSDD_PARK_GUARD_OFF` 未設、`schedule_backend.has_carrier()` 為真；② **只看短窗軸**（`session`／`five_hour`／`5h`，或由窗長導出為 300 分者；模型分軸與 FALLBACK 不算），週軸一律不算——週額度常態用到 100%（掌舵者 2026-11-07），以週軸判會每回合推回；③ 🔴 **用原始讀數**：該軸 `Axis.pct`（`quota_gate.pace_state` 回的伺服器原值，須為有限 int／float、排除 bool）≥ `Policy.prepare_pct` 且 `resets_at` 為帶 offset 的未來時刻；**不得**用 `Decision.band`、`AxisReading.band`、`decide()` 的任何輸出——它們吃過攤提（`quota_pace.resolve`）與配速床（`quota_pace_floor.apply`）墊高後的水位（證據 3：原始 23% 的軸 band＝prepare）。唯一入口是 `park.prepare_hits`；先例＝`quota_gate.compact_margin_breached` 與 §2.15.3 `draining()` 都讀 `axis.pct` 原值；④ 沒有有效續航憑證（D4）；⑤ 本 session 沒有已 `--spawn` 的交接包（`handed_off`，既有換 session 路徑已處理）。量不到（`axes==()`、快取過期、reset 不明）＝不判（fail-open，落痕跡 `park_verdict_unmeasured`）。前一步不成立即回 `""`，不做後面的 I/O；任何例外放行（P0）。標記壞掉＝無憑證（fail-closed，推回至多一次，與例外放行是兩回事）。**不變式**：推回的前提必能被 `park` 滿足——Stop 守衛 no-op 的條件（無人、模式非 auto、無載具）與 `park` 的拒絕條件同源。

**D3　選路只剩一條可走（W 路否決，見 X38）。** `wait_s`＝距**觸發時刻**（reset＋`HALT_RESET_SKEW_SECONDS`＝120 秒，向後取整到分鐘；`--at` 則取整後即為該時刻）的秒數，只用於說明文字；`park_route` 不讀上下文、不讀快取壽命。

**D3b　未達準備門檻的自願停工：`park --why "<WHY≥8字>"`（2026-11-16 真機補，sid f2260ce7）。** 主控在短窗 84% 判斷「下一棒約 20pp、這一窗放不下」要停工，`park` 自動選路卻因未達準備門檻回 rc 4（痕跡 `park_refused` 兩列，2026-11-16T10:09 +08:00），只剩手打 `--at`。「放不下」是相對下一棒大小的判斷，不是固定門檻 ⇒ 沒有短窗軸達標但帶合格 `--why` 時，reset 取短窗軸的**觀測值**（`park.measured_short`：短窗軸 ∧ 有限讀數 ∧ reset 在未來，取最大值），其餘流程（交接包 finalize、spawn 前置預演、憑證、標記）逐字相同，`why` 寫進標記。短窗 reset 量不到時即使帶 why 仍 rc 4（不假設 5 小時）。**Stop 推回門檻不動**（D2 仍只走 `prepare_hits`）：放寬的是主控「可以停」的出口，不是守衛「必須停」的判準。驗收＝TCS AT-PK-46b。

**D4　續航憑證是「值」，不是宣稱。** 憑證寫在 park 標記（`endurance_env.trace_dir()/park/<sid>.json`，schema `autosdd.park/1`；讀取端走 `trace_dir_peek()`、不 mkdir、結構異常一律當無憑證，同 `quota_rush`；寫入端與讀取端共用同一份 `marker_problem` 驗證）。有效憑證兩種：`H`＝標記 `status=armed`、未過 `valid_until`（＝觸發時刻＋900 秒）、且 primary job 的排程憑證字串非空（Windows＝`NextRunTime` 的值；macOS＝`launchctl print` rc＋descriptor 回讀，憑證是 rc 不是時間值）；`DONE`＝`--done` 戳記未過期（有效到最早短窗 reset，上限 5 小時；無人窗口無效）。Stop 判準只讀檔、不 spawn、不打排程器（Stop 逾時 15 秒）；`park --status --verify` 才現場向排程器取證。排程憑證取不到（含 rc=0 但無值）⇒ `park` rc 1、不寫標記、落 `park_arm_failed`，stderr 明說「本工具不會說它已排程」。

**D5　順序與回滾。** H 路：前置 → 登記主排程取憑證 → 寫標記；標記寫失敗即 `disarm` 並以 `list_jobs` 驗證不在（量不到不宣稱已移除），落 `park_arm_failed`。`park` 要求交接包已 finalize 且 `spawn_preflight` 通過（工作樹乾淨或有 `*-wip-preserved` 標籤、無執行中代理）——**登記前**就失敗，不等到點才失敗，rc 2 並列缺項。同 sid 第二次 `park` 取代舊標記：舊排程先撤並驗證（`--done` 亦然）；任一失敗即不登記新的。排程標籤 `AutoSDD_HandoffSpawn_<sid8>_<YYYYMMDDHHMM>`（含觸發分鐘，避免對正在跑的自己 bootout，DEF-200-526 的形狀）。

**D6　到點動作＝`park --fire`（排程的 job 本體），先查「有人在動」才 spawn。** 判準依序：標記不屬於本 job 或已不是 `armed` ⇒ 跳過（`reason=cancelled|not_armed`）；無人窗口 ⇒ 拒絕（rc 4）；交接包已 ack ⇒ 跳過（`acked`）；交接包不在或已過期 ⇒ 跳過（`expired`）；`transcript_activity.live_driver(舊逐字稿, now)`（一個巡邏間隔 900 秒內有非合成對話記錄；**對話記錄判活，不是檔案 mtime**，DEF-200-560）非空 ⇒ 跳過（`live_driver`）；其餘呼叫既有 `handoff.spawn(pkg)`（其前置與 SEC-6／SEC-7 照舊）。成功＝標記 `fired`、`disarm` 自己；失敗＝標記 `failed`、寫一份 handback（`resume_route.handback_report`，下次 SessionStart 的 `announce_handbacks` 出聲）、`disarm` 自己。跳過一律落 `handoff_spawn_skipped`、標記 `skipped`、自拆。**不新增 `handoff --spawn --if-idle` 旗標**（X35）：檢查屬於 job 本體，`handoff.spawn` 語意零改動；`handoff.py` 只加一個公開預演函式 `spawn_preflight`。

**D6b　哨兵接手段的無人旗判準（OI-20261223-017）。** 只有「`AUTOSDD_UNATTENDED` 是 planner 的 tick 自己補上、行程進來時沒有（或空字串）」才准接手開窗；進來時已帶任何非空值照舊拒絕。放行以參數 `flag_from_tick` 傳到 `handoff.spawn`／`spawn_resume` 兩道圍籬，不改 `os.environ`，選路與付費探針煞車（INV1）照舊看得到無人旗。WHY：tick 一律補旗而兩站點見旗就拒 ⇒ 備援在真排程下永遠開不出窗；整段拿掉旗標則無人窗口自己跑 `--sentinel-tick` 也開得出互動窗、且解除煞車。

**D7　哨兵讓路。** `sentinel_decide` 多一個選配參數 `park`：標記為 `armed`、`route=H`、現在 ≤ `valid_until`（觸發時刻＋900 秒）⇒ 回既有的 `patrol`（理由字面標明讓路）；`LIMIT_SPEND` 事件仍先 `escalate`；無標記或已過窗＝逐位元組同舊行為，action 集合仍恰為五個。`_sentinel_tick` 以 `park=sessionctl_park.read_marker(sid)` 傳入。成因：最後一則訊息本身撞線時，哨兵的 `arm_reset` 與 park 的排程會在同一個 reset 時刻各起一個駕駛——新 session 寫的是**另一份**逐字稿，哨兵的 `driver` 判準看不到它。

**D8　準備帶訊息與詞表。** `quota_prepare_message` 拿掉寫死的「（85~95%）」字面（門檻值已由同則訊息的 `describe()` 逐軸印出），「下一步」加「若要因額度停工：先跑 `python tools/sessionctl.py park`；不要叫人回這個視窗說繼續」。`check_pending_handoff.HANDOFF_RE` 補「你」字系列，**最終詞表只收**：待你、留給你、交給你、交由你、由你決定、你來決定、需要你、需你、你裁決。「請你」「等你」**不收**：真實面普查（`python tools/probe/handoff_census.py`，214 回合命中 14）顯示收入時造成 3 回合假紅（事後敘述，不是交棒）；不收後該 3 回合假紅消失。這兩件是順手修；根治靠 D2（結構判準，不看措辭）。

**D9　逃生口與零新門檻變數。** `AUTOSDD_PARK_GUARD_OFF`：只關 Stop 推回（讀自 hook 行程環境，模型碰不到）；`park --done --why`：行內可稽核豁免，無人窗口無效；`AUTOSDD_SESSION_SWITCH_MODE=notify|off`：park 一律 REFUSE、Stop 判準 no-op。`YIELD_GRACE_SECONDS`（900 秒，與 `quota_messages.HALT_QUIESCE_SECONDS` 同值並由 parity 測試釘住）、`MIN_WHY_CHARS`（8）、`DONE_MAX_SECONDS`（5 小時）、`AT_MAX_SECONDS`（8 天）為 `park.py` 內的具名常數、不開環境變數。

#### 2.17.3 換手判準是成本，不是容量百分比（回答「上下文才 24%，為什麼要換」）

快取成本與帳戶額度都**按 token 計**，與「佔該模型 1M 視窗的幾 %」無關；上下文 21.9 萬在 1M 視窗只佔約 22%，但冷喚醒時要整份重寫 21.9 萬 token。判準（係數取 §2.15 本帳號回歸：寫 5.5e-5、讀 1.7e-6 pp／token，n＝2；結論以**比值**表達）：

1. **冷喚醒（等待超過快取壽命，或沒有任何東西準時喚醒）**：舊 session 付 `N × w`（N＝上下文 token）；新 session 付 `N₀ × w`（N₀＝新 session 起步上下文，實測基線 92,522，見 `waste_census --fresh-baseline-ctx`；§2.15.2 表列 S≈5.7～6.7pp）。**換手划算 ⇔ N > N₀**——與視窗大小、與 w 的數值無關。本案 N＝219,446 ⇒ 舊 session 冷喚醒約 12.1pp（實付 188,230 token ≈ 10.4pp），新 session 約 5～6pp。
2. **這是「24% 為什麼要換」的答案**：不是因為 24% 很高，而是因為**舊 session 的喚醒保證不了是熱的**——實際發生的是沒有任何東西喚醒、人在 294 分鐘後回來＝冷。H 路把「喚醒」放到 OS 排程（獨立於視窗與行程），新 session 起步就是熱的 N₀。
3. **每回合熱讀**：留在大上下文的每次呼叫多付 `(N − N₀) × r`；§2.15.2 表：30 萬約 13 次呼叫回本。

**R1 絕對門檻（250,000）本輪不改。**（🔴 v2.1.22 註記：R1 已於 R216 退役、25 萬不再是換窗線，見 §2.19 D1；本段與下修討論為史料。） 理由：① park 本身就是成本判準的落地點，**不依賴 R1 出聲**（本案未出聲：R1 要 25 萬、停工時 21.9 萬）；② §2.15.5 第二期的下修條件「首次 ≥20 萬後的主控呼叫數中位 >95」，該統計 `waste_census --replay-hard-ctx` **不產出**（它的 `room_med` 是 R1 到硬門檻之間的回合數；以 R1＝200,000、H＝230,000／250,000／290,000 重放：reach_H＝15／14／12、room_med＝7／10.5／18.0，與條件無關）⇒ 條件**未能判定**，不得據以下修；③ R1 下修與 park 互不依賴，併一個 commit 只會擴大爆炸半徑。要下修時先補該統計（`wastecensus` 新指標），再依 §2.15.5 走。

#### 2.17.4 設計取捨與落點

- 判準與標記住 `tools/lib/sessionctl/park.py`（純函式＋標記讀寫＋`stop_verdict`）；CLI、job 本體、排程編排住 `park_cli.py`（皆在既有套件，Root_Layout §3 sessionctl 列已補 `park`、`park_cli`；不另成模組）。`tools/sessionctl.py` 只加分派 `park`。
- **排程原語不進 park*.py**：`CarrierPrimitivesHaveOneHomeTest` 規定排程器原語只能住宣告過的家。一次性工作的註冊住 `tools/lib/engine_resume_job.py`，新增公開的 `arm_oneshot(label, argv, cwd, fire, *, interactive)`；Windows 另需 `-LogonType Interactive` 的 Principal（Q7：S4U 在 session 0，開不出使用者看得見的互動視窗），故 `_arm_schtasks` 加 `interactive` 參數、預設值逐位元組同舊腳本；`interactive=True` 的腳本不含 S4U 也不含 fallback 分支。macOS 沿用 LaunchAgent（gui 網域＝互動）。
- Stop 接線：`converge.stop_verdict` 尾端；與 `_finalized_wake`（冷叫醒閘）互斥：交接包已 `--spawn` 則 park 不判（D2⑤），H 路要求 finalize 後 TaskStop 全部背景任務（§2.13.5）。
- 痕跡（`autosdd_session_switch.jsonl`，`switch.trace` 單一家）：`park_armed`、`park_refused`、`park_arm_failed`、`park_done`、`park_cancelled`、`park_stop_block`、`park_verdict_unmeasured`、`park_job_start`、`handoff_spawn_skipped`（欄 `reason`＝`live_driver|acked|expired|cancelled|not_armed`）、`park_spawned`、`park_spawn_failed`。
- `quota_gate.py`（hub）**不動**；其餘連動檔：`quota_messages.py`（+1 行）、`session_resume_planner.py`（+2 行）、`tools/lib/wastecensus/resume.py`（新，`report.py` 加旗標）。
- 既有測試的圍籬：`converge.stop_verdict` 尾端會呼叫 park 判準（預設讀 `quota_gate.pace_state`，快取缺時可能補量一次＝真網路），故 `test_sessionctl_converge.py::_Fence` 以 `mock.patch("lib.sessionctl.park._has_carrier", return_value=False)` 圍住、`test_sessionctl_hooks.py` 子行程 env 帶 `AUTOSDD_PARK_GUARD_OFF=1`。

#### 2.17.5 已否決（續 §2.15.4 的 X16～X27；本節 X28～X38）

| 代號 | 方案 | 理由 |
|---|---|---|
| X28 | 哨兵新增「自願停工」分支，到點 `claude -p -r` 續跑 | 與開著的互動視窗形成雙駕駛（§2.11；X16 已否決同型）；整份冷寫（S2 實證 863,852）；無人窗口牆鐘上限（§2.12） |
| X29 | harness 原生 `autoContinueAtUsageLimit`／`ScheduleWakeup` 當自願停工解 | 射程不涵蓋自願停工（Q1）；`ScheduleWakeup` 無憑證且上限 1 小時（Q2） |
| X30 | 禁止自願停工、硬撞 100% 交給 harness 續接 | 撞線時刻不可控、寬限只夠收尾（半套工作）、連續自動續接三次後 harness 停下問人、大上下文仍在舊 session 冷續 |
| X31 | 只補 `check_pending_handoff` 的「你」字詞表 | 該守衛判「把決定留給人」；「自己停工、等人說繼續」不是決定，是第五類停——補詞表是打地鼠；詞表只作順手修（D8） |
| X32 | Stop 判準吃 `Decision.band`／`per_axis[].band` | 它們是攤提與配速床墊高後的水位：原始 23% 的五小時軸 band＝prepare（§2.17.0 證據 3）⇒ 每回合推回；判準必須讀 `Axis.pct` 原值（D2） |
| X33 | 以語意詞表／`TodoWrite` 狀態／工作樹髒否猜「有未完成工作」 | 無可靠機械來源（模型未必用 TodoWrite；乾淨工作樹不代表做完）⇒ 預設視為有，唯一豁免＝`park --done --why`（可稽核） |
| X34 | 重用 halt 標記，或把 `HALT_PCT` 降到 85 | 改 halt 語意與 DEF-200-281 自檢；與「週額度用到 100%」（掌舵者 2026-11-07）直接衝突 |
| X35 | 新增 `handoff --spawn --if-idle` 旗標 | 「有人在動」檢查屬於排程 job 本體；加旗標會改 `handoff.spawn` 語意與 `handoff.py` 的 LOC 餘裕 |
| X36 | 一次性排程沿用 planner 的 S4U Principal | S4U 落 session 0，`CREATE_NEW_CONSOLE` 的視窗看不見＝「已 spawn、使用者沒有視窗」（假綠）；改 Interactive，代價見 §2.17.6 |
| X37 | 以下修 R1 取代 park | 不涵蓋「上下文小、等待長」的情況；§2.15.5 下修條件未能判定（§2.17.3） |
| X38 | **W 路**：同 session 起一支會等到 reset 才結束的背景等待者（含心跳檔、兜底 H 排程、`--wait-until`），小上下文短等待時由它叫醒舊 session | ① **無暴露證據**：事故（21.9 萬 token、43 分鐘）本來就走 H，W 沒有任何一件真實暴露；守衛面准入規則＝沒有暴露證據不加碼。② 等待者存活超過 40 分**未驗**：唯一實證過的背景等待是 `ci_wait` 預設 40 分。③ 兜底排程與已醒的舊 session 並存有**雙駕駛風險**（只靠 900 秒對話記錄判活擋，主控靜止超過 900 秒即可能並存）。**再開條件**：M-R3 顯示「小上下文、短等待」的換手成本成為主要浪費（即該類停點的恢復首回合成本顯著高於 H 路的新 session 起步成本）；再開須先驗背景等待存活與雙駕駛判準，並補暴露證據。 |

#### 2.17.6 誠實劃界

- **Windows 互動排程只在使用者已登入時跑**（Interactive 登入類型）；登出或關機時 `StartWhenAvailable` 讓它在下次可用時補跑，補跑晚多久＝M-R1 會看見的量。鎖屏、睡眠後喚醒（`WakeToRun` 需 RTCWAKE）屬可用。要完全無人在場的恢復走既有哨兵／無人窗口 FRESH 路，不在本節射程。`_arm_schtasks(interactive=True)` 無 fallback：使用者未登入互動 session 註冊會直接失敗（符合「不得悄悄退回 S4U」），RDP 斷線情境〔OI-20261120-012〕待真機驗證。
- **macOS**：憑證是 `launchctl print` rc＋descriptor 回讀，**不是**時間值；睡著的 Mac 不被喚醒（`pmset -g custom` 現查、不得寫成常數）；`StartCalendarInterval` 的 `print` 回讀形態在 `engine_resume_job` 內只有合成輸出驗過（真機未驗）。
- **`park --done` 到 reset 前一律有效**：同一窗內若掌舵者又給了新工作，Stop 判準不會再推回；以 `park` 重跑覆蓋標記補救。此洞無法由 M-R4 看見（沒有 block 事件），列入理論洞、無暴露證據（登記不修）。
- **週軸以天計的停工不在 Stop 判準內**（D2②）；需要時以 `park --at <ISO> --why …` 明示（上限 8 天）。
- Stop 判準讀的是快取（`pace_state`，每 TTL 至多補量一次）；快取過期且補量失敗＝不判（`park_verdict_unmeasured`），代價是漏推一次。
- `park_cli._cmd_fire` 以 `--session-id` 明示找舊 session 逐字稿（排程器環境無 `CLAUDE_CODE_SESSION_ID`）；真排程啟動時的 cwd／`CLAUDE_PROJECT_DIR` 差異〔OI-20261120-015〕待真機驗證。
- 成本數字沿用 §2.15 的 n＝2 係數與 N₀ 基線 92,522（量自 sid `680d8411` 的單一事例），用於排序與定門檻，不是額度承諾。
- 真機驗證（TCS §3）：V-PK2 的 ①②⑤ 已於 2026-11-16 由第一次真實停工驗到（sid f2260ce7 於 10:10 `park`、13:03:00 排程開出 sid ff1000ed 接手）；V-PK2 ③④⑥、V-PK3、V-PK4 仍**〔OI-20261120-015〕待真機**，未驗不得寫成已驗。
- **狀態列仍只顯示容量百分比，沒有「現在冷重寫要花多少額度」**（問題總表 B5）：本輪不做。換手的機械判準已不靠人讀狀態列（R1～R3、收斂閘、park 皆由程式判），狀態列加成本欄只改善「掌舵者看得懂為什麼換」；成本估計要用 §2.15 的 n＝2 係數，樣本太少，先印在畫面上會被當成承諾。登記於觀察帳 OBS-SI-417，再開條件＝M-R3 累積 n ≥ 5 後係數可校準。

#### 2.17.7 指標、上線前基線與撤回門檻（觀察期：2 個完整週額度週期＝14 天；評估法＝逐列回放，n 小時不做 A/B；入口 `python tools/probe/waste_census.py --resume-metrics --since-days 14`，判準在 `tools/lib/wastecensus/resume.py`）

「額度停點」＝專案內相鄰兩筆對話記錄間隔 ≥ 30 分鐘，且間隔起點前 15 分鐘內的 `quota_burn.jsonl` 樣本顯示短窗軸（`five_hour`／`session`）`pct ≥ prepare` 且 `resets_at` 在起點之後；取不到樣本者另計 `unmeasured`（不得靜默丟棄）。

| 指標 | 定義 | 改善判定 | 撤回／檢討 |
|---|---|---|---|
| M-R1 reset 後閒置 | 停點的 reset 到同專案下一筆 assistant 記錄的分鐘數 | 中位 ≤ 20 且 P90 ≤ 60 | 上線後兩週不降 ⇒ 檢討排程時刻與 Interactive 登入前提 |
| M-R2 靠人恢復 | 結構判準：停點後 reset 起的**第一筆對話記錄**為真人提示（非 `origin.kind=sdk`／`auto-continuation`）且文字不以機器提示前綴（`按交接包繼續：`、`按磁碟任務書繼續：`）開頭 | 14 天 0 件 | ≥1 ⇒ 逐件看為何沒有憑證（M-R4）。不採「第一筆真人訊息 ≤30 字」判準：對事故事例為偽（行 637 共 443 字、`origin=human`） |
| M-R3 恢復首回合成本 | 該記錄之後第一個 assistant 回合的 `cache_creation_input_tokens` 與 ×5.5e-5 的 pp | H 中位 ≤ 45k；任一件 >100k 即紅 | 任一件 >100k ⇒ 回頭檢查 H 的 spawn 前置；同時是 X38 再開條件的觀察量 |
| M-R4 停工無憑證 | `park_stop_block` 件數 ＋ 回放：停點起點前後 10 分鐘內無 `park_armed`／`park_done` 痕跡者；reset 前就由非真人記錄接著做的停點不計（叫醒載具存在），停點前就掛好、尚未到點、等同一 reset 窗且未 `park_cancelled` 的 `park_armed` 也算憑證（不論多早掛的；OI-20261209-015） | 逐週降到 0 | `park --done` 使用率 >50% ⇒ 判準太緊；`park_stop_block` 逃生口使用率 >50% ⇒ 同 |

**上線前基線**（主控 2026-11-16 親跑 `python tools/probe/waste_census.py --resume-metrics --since-days 14`；事故 sid `798a7bf1` 含在內）：額度停點 6 個、`unmeasured` 55；M-R1 n=3，中位 274.9 分鐘、P90 294.4 分鐘；M-R2 1 件；M-R3 589,565 token（約 32.4pp，係數 5.5e-5）；M-R4 `park_stop_block` 0 件、無憑證停點 6 個（park 上線前自然全無憑證）。n 小，只作方向，不作統計宣稱。

撤回條件：`OTHER_DRIVER_STOP` 或「有人在動卻 spawn」≥1 件 ⇒ 停用 H 排程路、回頭檢查 `live_driver` 判準與錨；`handoff_spawn_skipped` 的 `live_driver` 比例異常高（>30%）⇒ 檢討排程時刻。收斂判準：連續 2 個週額度週期 M-R1 與 M-R3 不回升。

#### 2.17.8 與既有章節的關係

- §2.11（雙駕駛）：D6 沿用 `live_driver`；D7 補哨兵在 park 窗內讓路；park 不新增 spawn 駕駛以外的駕駛。
- §2.13（sessionctl）：交接包、`handoff.spawn` 的前置與 SEC-6／SEC-7 全數沿用；冷叫醒閘（DEF-200-588）互斥由 D2⑤ 與 finalize 後 TaskStop 保證。
- §2.14：Stop 推回與既有兩支各至多一次、同吃 `stop_hook_active`，最壞多兩三個回合、不死鎖；收斂閘先判（`_converge_stop(...) or _park_stop(...)`）。
- §2.15：**本節即 §2.15.5 第二期「牆前預先交接＋reset 時一次性 `handoff --spawn`」的落地**（V-S1 的「schtasks 開互動視窗」＝TCS V-PK2）；保溫（`keepwarm_verdict`）與 R1 下修仍屬第二期、不在本節。D2 的原始讀數判準與 §2.15.3「`draining()` 不吃配速床」同源。
- §2.10／§2.6：halt 標記語意不動；park 標記是另一份檔，哨兵只讀它做讓路判斷。

### 2.18 背景代理監督、封存閘、冷窗轉送與半路停工（R3；2026-11-16～17；已實作，真機驗證待做）

> 設計全文與證據在 R3 輪 ARCH／PLAN（session scratchpad 的 `ARCH.md`、`PLAN.md`；§1 監督、§2 封存／轉送、§7 否決 X39～X46、§8 誠實劃界）。**實作與 ARCH 牴觸處從本節與程式**（PLAN〈P3 裁決〉A-1～A-8、E-CW-1）。數字一律現查：門檻 `python tools/lib/quota_policy.py --print-env-example`、量測 `python tools/probe/waste_census.py --supervision-metrics --since-days 14`。驗收契約＝`docs/03_testing/contracts/TCS-SessionCtl-20261113.md` 的 FR-W／FR-S／FR-F 與 AT-W／AT-S／AT-F 各列。

#### 2.18.0 立案與暴露證據（守衛面准入：三取一皆成立；`tools/lib/sessionctl/**`、`.claude/hooks/**` 皆在守衛面清單內）

- **掌舵者真機回報**：2026-11-16 20:15 sid `70f1bbb5-bed3-40a6-a826-8f3b0988d55d` 首則真人提示（背景子代理沒人掌控、換 session 接續漏事）；2026-11-17 08:22 sid `16496139-2bf1-43a1-bb3d-5b6650fa8273` 的「請繼續完成任務! 應該又浪費Token了, 請改善這個問題!」（E-MID-1）。
- **非構造性逐字稿**（R3 普查，21 天）：背景子代理在飛而主控結束回合、沒人看管的區間 655 筆／169.0 小時（M-W1）；≥60 分閒置後被背景通知或交卷叫醒的冷重寫 22 次／約 691 萬 token（M-W2）；冷舊視窗被真人提示整份重寫 15 次／約 485 萬 token（M-F1）；ff1000ed 形態——上下文 266,687、包停在機械層、未達硬門檻而無人推回（封存空窗）。
- **本輪自撞（dogfooding，皆非構造）**：E-ARCH-1（子代理的工具呼叫吃掉主控的換 session 提醒）、E-HD-1（2026-11-16 20:45 舊視窗真機：包被 ack 後 Stop 仍被推回叫它重 build）、E-CW-1（2026-11-17 09:10：只寫完主控層、未封存即被冷叫醒閘推回）、E-TR-1／REV S1（測試寫真實痕跡檔與 `%TEMP%\AUTOSDD_ATTENTION.md`）。

#### 2.18.1 決策

> 🔴 【v2.1.32 註記】監督閘與 watch 的叫醒源依賴「回合結束」；主控停在 AskUserQuestion 時回合不結束、通知只進佇列（2026-11-20 4a45bc75 實例 418.9 分）。有在飛代理時 AskUserQuestion 改由 PreToolUse 擋下、收尾守衛改推代決，見 §2.21；本節決策不變。

> 🔴 【2026-12-17 註記】D1 的「單支上下文」門檻（`AUTOSDD_WATCH_AGENT_CTX_TOKENS`＝200,000、`budget` 處置 TaskStop）**由 §2.24 D2 取代**：固定線退役，`budget` 改為 70 萬品質硬線，另加只叫醒不停的 `rent` 成本事件。原文保留作史料。

- **D1 監督（`watch.py`、`supervise.py`）**：派出背景子代理的同一回合，主控掛 `python tools/sessionctl.py watch`（`run_in_background`、輸出導檔）——它是 harness 追蹤的背景 shell，結束即以 task-notification 叫醒主控，是文件有依據的「主控閒置時叫醒它」載具（本節否決所有外部行程叫醒方案）。輪詢純讀檔、零 token；第一個成立的事件即印判決與處置表對應列、末行 `WATCH_VERDICT=<事件>` 並以 rc 0 結束（原「表定 rc」2～6 於 DEF-200-622 取消，見 §2.19.1 D8）。事件先後＝quota ＞ budget ＞ stall ＞ overrun ＞ all_done ＞ keepwarm。門檻三鍵（stall 下限、單支牆鐘、單支上下文只准下修）在 `quota_policy_env.ENV_SPEC`／`switch.py`；**keepwarm 原為常數、不開 env**（🔴 v2.1.22 起保溫點＝主控最後一筆帶 usage 的 assistant 記錄＋`AUTOSDD_KEEPWARM_MINUTES`〔出廠 45、只准下修〕，見 §2.19 D3；無人窗口取 harness 背景等待上限減餘裕）。stall 不判「最後一筆為 end_turn」的代理（它在等自己的背景 shell）。quota 重用 `park.prepare_hits`（原始讀數，不吃配速床墊高）。**憑證**：主證＝Stop payload `background_tasks` 內 running 的 `sessionctl.py watch` shell（harness 自己作證「它結束會叫醒我」），副證＝心跳檔新鮮（判卡死）；payload 無該欄的舊 harness 退回 pid＋心跳；例外一律視為有效（fail-open）。**監督閘**（Stop）：有在飛子代理 ∧ 憑證非有效 ⇒ 推回一次並指路 watch（背景 shell／workflow／monitor 不觸發）；有效時改出「看管中」字樣；PreToolUse（Agent／Task）放行時沒有新鮮心跳附一行提醒。`sessionctl status` 多一行「監督」（只能用心跳副證）。
- 【2026-12-24 註記，OI-20261223-010】D1 `overrun` 的工時起點＝代理逐字稿最近一次續跑記錄（`type=user` ∧ `origin.kind=coordinator`，即停住後被 SendMessage 喚起；`rosterscan.resumed_at`），沒有才用啟動時刻；執行中插話（`attachment/queued_command`）不重算。門檻值不變。`resume` 事件的處置列同 `keepwarm` 附 `kw_run.resume_note`（沒記成續跑要講明、給 `park --cancel`；OI-20261224-006）。
- **D2 封存閘（`seal.py`；取代 `converge._converge_stop`）**：Stop 時無在飛代理 ∧ 主控上下文 ≥ R1（直接量逐字稿，不依賴 `.advised` 閂鎖；🔴 v2.1.22 起門檻改硬線 HARD、R1 退役，見 §2.19 D1）∧ 尚未交棒 ∧ 封存無效 ⇒ 推回一次，要求寫主控層後 `handoff --finalize`。**`--finalize` 升級為封存**：主控層驗不過 ⇒ rc≠0、什麼都不寫；通過 ⇒ 重建機械層（主控層原文逐字保留）→ 全部真人提示全文寫 `<包 stem>.prompts.md` → 最後才寫 `<包 stem>.sealed`。**封存效期（裁決 A-1）**：封存有效 ⇔ 封存戳之後主逐字稿沒有「工作」（主控非唯讀 tool_use；唯讀集合 Read／Grep／Glob，判準 `transcript_activity.worked_since`），否則 ≥R1 的熱快取短追問會每回合被推回。**已交棒判準（E-HD-1；`seal.handed_over`，單一家）**：最新包已寫完 ∧〔已 ack ∨ 痕跡有該包的 `session_switch_spawned`〕——包一被 ack 就變 `acked`，舊判準只認 `live` 會讓已交棒的 session 被當成沒交棒；封存閘對已交棒放行，PreToolUse 收斂閘對已交棒 session 仍擋派工但訊息改為「已交棒，請到新視窗」。**冷叫醒閘前提（E-CW-1；`seal.wake_package`）**：已交棒，或「`.sealed` 存在且包仍 live」；只寫完主控層不算——代理仍在飛時先備好包、等交卷親驗才封存是合理路徑，不該被叫去砍代理。Stop 兩組以「有無在飛子代理」互斥：有 ⇒ 冷叫醒閘優先、其次監督閘；無 ⇒ 冷叫醒閘優先，否則封存閘與 park 合併成一則（先封存再 park；v2.1.22 起再加保溫閘，次序 封存→park→保溫，見 §2.19 D3）。
- **D3 轉送（`forward.py`；hook 只有 `UserPromptSubmit` 分支，零判準）**：路徑一（冷窗轉送）——最新包 live、已封存、尚未 spawn，且本 session 快取已冷（`cachestate`）∧ 提示可轉送（`transcript_activity.is_forwardable_prompt`；機器注入前綴永不擋、`<pasted_content` 長貼可轉；裁決 A-6 把「交接包收錄用 `is_machine_prompt`」與「轉送用 `is_forwardable_prompt`」拆開，後者判不出來不轉）∧ 非 `留：` 前綴 ∧ 沒有 `session_crons`（Stop 時記錄；讀不到＝當作有 ⇒ 不轉送）∧ Windows ∧ 模式 auto ∧ spawn 前置 OK ⇒ 補寫 sidecar（裁決 A-2，封存後才打的真人提示不漏）→ 原文逐字落檔 → `handoff.spawn(extra_prompt_file=, wait_seconds=)` → `decision:block` 擋下舊窗該則並說明；spawn 失敗、行程未見、落檔失敗一律放行、原文檔保留。路徑二（已交棒告知，M-F3 改判）——包已 spawn／ack 的舊窗收到真人提示 ⇒ 新視窗活著且 auto 時擋下並說「本視窗已交棒」、存原文；否則放行並附一行現況。**不上鎖**：`留：` 前綴永遠放行。**熱快取不轉送**（留原地較便宜）。成本條件由「已封存」蘊含（封存門檻 R1 遠大於新 session 起步成本），不另設門檻。
- **D4 交接包第二版**：封存時重建機械層與 prompts sidecar（全文、不截斷；超過字數上限時保留第一則與最後若干則全文、中段只列索引）；新 session 起步提示指向兩檔；`handoff.spawn` 新增選填 `extra_prompt_file`。
- **D5 半路停工（第六類停；`midwork.py`、`check_pending_handoff.py`）**：最後一則回覆自述「接下來還要做事」（進行式詞表；引號內、緊鄰否定、他人負責、假設句、含合法換手標記者不算）∧ Stop payload 有 `background_tasks` 欄位且沒有任何 running 項 ∧ 狀態佐證（本回合有非唯讀工具，或工作樹髒）⇒ 推回一次，句內給三條出路（現在就做、封存＋spawn／park、AskUserQuestion）。欄位缺席（舊 harness）不判。
- **D6 E-ARCH-1 修**：`handoff.advise_once(agent_id=)` 有值即回空、不寫任何檔；`context_budget_guard` 呼叫點傳 `payload.get("agent_id")`（同行數，SPECIAL_FILES 餘裕 0 故不增行）。
- **D7 量測**：`waste_census --resume-metrics` 的停點判準收痕跡停點（`park_armed`／`park_done`；修「漏算 park 停點」，f2260ce7 重現）；`--supervision-metrics` 新增 M-W1～W4、M-F1～F3、M-S1～S3（`tools/lib/wastecensus/supervision.py`、`supervision_load.py`）。裁決 A-8：`tools/lib/sessionctl/` 不得 import `wastecensus`，痕跡事件名在 sessionctl 各檔自訂具名常數，由測試斷言與 `supervision.py` 的 `EV_*` 相等。裁決 A-3：不為測試開 env 鉤，時鐘、門檻、名冊一律參數注入。

#### 2.18.2 已否決（續 §2.17.5 的 X28～X38；本節 X39～X46，理由全文見 ARCH §7）

| 代號 | 方案 | 理由（摘要） |
|---|---|---|
| X39 | 監督憑證以自寫 pid／心跳檔為主證 | 證明不了「結束會叫醒我」（別的終端手跑也有 pid、心跳）；payload `background_tasks` 是 harness 作證 |
| X40 | 新增 SubagentStart／SubagentStop hook 登記截止時間 | 名冊純讀檔已有 `started_at`；多一組註冊＝多一組 fail-open 盲區與文件鎖 |
| X41 | 以 `ScheduleWakeup`／`CronCreate` 當監督叫醒 | 無憑證、session-only、會觸發 UserPromptSubmit 且與人打字不可分（干擾轉送） |
| X42 | 從最後一則回覆自動抽出主控層 | 收尾回覆無固定結構，抽不出「下一步確切指令」「禁止事項」 |
| X43 | 轉送只注入提醒（additionalContext）不擋 | 冷重寫在模型讀到提醒前已付；省 0 |
| X44 | 官方跨 session 訊息／`notify_when_idle` 做轉送或補問 | 未實測；接收端會開新回合並觸發 UserPromptSubmit、受 hold／refuse 與 dialogExpiry 限制；不能當承重牆，列第二期補強 |
| X45 | 已交棒舊 session 打字一律上鎖 | 原判無暴露證據（TH-1）；**M-F3 人工判讀後改判有暴露證據（2026-11-15 sid e66f716f，交棒後 2.7～7.4 分鐘內舊窗被打 4 句），改為「告知、不上鎖」（D3 路徑二）**；上鎖仍否決（誤擋比多付快取更糟） |
| X46 | 監督閘只出聲不推回 | 現況就是只出聲：出聲後仍有大量無看管點與數百小時；出聲對閒置中的主控無作用 |

保留但改造：`_converge_stop` 刪除（被封存閘取代，非否決）。

#### 2.18.3 誠實劃界

- watch 卡死不結束（TH-2）：主控閒置期間無人發現，只能在下一次 Stop 抓到；迴圈只有讀檔與 sleep、每條路徑都有截止（測試守，並含「迴圈未終止」斷言的 `_Clock.MAX_SLEEPS`）。
- 機器睡眠：keepwarm 在睡眠後失效，醒來那一下是冷的（同 §2.14.5）。關視窗／Ctrl+C／`/clear`／撞額度時子代理與 watch 的命運文件未載；撞額度不經 Stop。
- `background_tasks[].status` 值域只見 `running`；「在陣列裡＝進行中」是假設，缺 status 視為 running。interim 交卷時 `meta.finished` 未實測（V-W4）。
- 轉送依「冷」判，冷熱由逐字稿最後一筆 assistant usage 時刻推定（±30 秒邊際）；ADR P5 `idleCompaction` 可能改變快取狀態（V-W3）。圖片提示不轉送、冷重寫照付；轉送只在 Windows 開窗，macOS／Linux 只注入提醒。
- 跨 session 訊息、排程提示在 UserPromptSubmit 上與人打字不可分：靠機器注入前綴與 `session_crons` 記錄兩道；無標籤純文字的跨 session 訊息會被當成人打的字（TH-6），但仍需「已封存＋冷」才轉送、原文必落檔。實測（REV Q2 真實語料重放 75 逐字稿 1,630 筆）判假者中像真人 0。
- **V-F1 真機目視（2026-11-18）**：
  - 第一步「已交棒告知」＝**PASS**（08:29:59，`claude -r 7f29adfb…` 叫回已交棒舊 session 打一句）：畫面顯示「UserPromptSubmit operation blocked by hook」＋完整理由＋`Original prompt`；轉送檔原文逐字一致（11 字、SHA-256 相符）；痕跡 `forward_handed_over outcome=block`。⇒ **互動畫面會顯示 UserPromptSubmit 的 block 理由**，不必降為 notify。
  - 第二步「冷窗轉送」＝**FAIL → 已修（DEF-200-609）**（09:46:35，封存＋冷的 sid `85bcbec8` 打一句）：快取判冷，但 spawn 前置以「工作樹 3 行未提交」擋下（痕跡 `forward_pass cond=8`）；那 3 行是封存後 03:00 SI 巡邏自動寫入的帳本，巡邏每天寫 ⇒ 轉送實務上永遠開不了窗。且條件 8 的原因只進模型 context，畫面空白。修法：spawn 前置排除 SI 自有寫入面（SSOT＝`selfimproving.sched.OWN_PREFIXES`，混有非 SI 檔、改名出自有面、引號化路徑一律照舊拒絕）；條件 7／8 放行另帶 `systemMessage`。修後第二步待重測。
  - Stop 的 `systemMessage`／block 理由（V-W2）仍〔OI-20261120-010〕待目視。
- **理論洞 REV F10 不修**：`handoff --spawn` 與 `park_cli` 只做純驗證、不要求 `.sealed`；漏跑 `--finalize` 而直接 spawn／park 時，冷叫醒閘失明、I-4 封存被跳過。WHY 不修：**無暴露證據**（SOP 兩條路都先 `--finalize`；E-CW-1 只在偏離 SOP 時露出），依守衛面准入「量、不挖」登記證據檔〈理論洞清單〉、不同輪修；再開條件＝真實語料出現一例。其餘理論洞（TH-3 workflow／monitor 型監督、TH-4 環境變數差異入包、TH-5 scratchpad 被清、TH-6 無標籤跨 session 訊息、REV F4～F9／F11、auto-continuation 被標成掌舵者原文、P6H F5 watch 監督憑證以命令列子字串比對 sid，遇帶引號或含空白的路徑寫法可能落空）同登記、同理由。
- 名冊認 TaskStop（DEF-200-606）只讀擁有者主逐字稿尾端 256 KB：killed 通知若早於該窗，代理在名冊上仍顯示為「殘局（未收尾記錄，非燒額度中）」，要等 10 分安靜門檻才不擋 `park`／`--spawn`；2026-11-18 `sessionctl status` 實見 `a51fe52e56c8ed299` 一例（只影響顯示，不燒額度），無阻斷暴露 ⇒ 登記不修。
- 測試寫真實家目錄／暫存（E-TR-1、REV S1）已逐檔圍住；同族新測試須圍 `AUTOSDD_TRACE_DIR` 與 `tempfile.tempdir`；會寫額度快取（`quota_meter.write_cache`）或以子行程量額度的測試另須接模組級圍籬並預種讀數，不得讓子行程以真憑證量真額度（DEF-200-607；`test_run_root_unittests.py::TestWriterModulesDeclareTheModuleFence` 機械守寫端清單）。
- 成本數字沿用 §2.15 的 n＝2 係數與起步底盤中位，只作排序與定門檻，不是額度承諾。

#### 2.18.4 指標、基線與撤回門檻（觀察期 14 天＝2 個週額度週期；入口 `python tools/probe/waste_census.py --supervision-metrics --since-days 14`，判準在 `tools/lib/wastecensus/supervision.py`；基線量於 2026-11-17、21 天窗，只作方向）

| 指標 | 基線 | 目標 | 撤回／檢討 |
|---|---|---|---|
| M-W1 無看管 | 655 筆／169.0 時 | ≤1 時／14 天 | — |
| M-W2 背景叫醒冷重寫 | 22 次／約 691 萬 token | ≤2 次 | watch 有效期間仍發生 ⇒ 查 V-W3 |
| M-W3 監督推回率 | 新 | 逐週降 | >50% 派工波 ⇒ 改提醒字樣 |
| M-W4 誤醒 | 新 | — | >50% ⇒ 調 stall／overrun 門檻 |
| M-F1 冷真人重寫 | 15 次／約 485 萬 token | ≤2 次 | — |
| M-F2 轉送失敗／`留：` 使用 | 新 | 失敗 <10% | `留：` >30% ⇒ 降 notify |
| M-F3 交棒後舊窗真人提示 | 9 次 spawn 中 1 個 sid 命中 4 件 | 轉為告知後歸零 | 仍出現 ⇒ 檢討告知字樣 |
| M-S1 無封存包的回合結束（上下文 ≥ R1 的回合結束點） | 4／21 | 0 | 推回後仍未封存 >30% ⇒ 檢討 |
| M-S2 手貼接續（互動 session 以手貼提示接續） | 12／28 | ≤10% | — |
| M-S3 包過時（機械層落後 session 末筆的分鐘數） | P50 44.2 分、最大 442.4 分 | ≤5 分 | — |
| 硬撤回 | — | — | 任一「轉送吞掉自動回合結果」或「同工作樹雙駕駛」⇒ 轉送預設降 notify、回本 ADR |

#### 2.18.5 與既有章節的關係

- §2.13：本節 D1（監督）、D3（轉送）為同一份交接包與 `handoff.spawn` 的延伸；`advise_once` 加 `agent_id` 守衛見 §2.13.13 補註。
- §2.14：決策 6（回合結束推回）已由本節 D2 取代；決策 2 收斂閘（PreToolUse）保留，對已交棒 session 的訊息改寫；冷叫醒閘（§2.14.5）前提由 E-CW-1 收緊為「已封存／已交棒」。決策 4（等待自帶截止且短於主控快取壽命）套到子代理即 D1 的 keepwarm。
- §2.15：D4「背景任務不保溫」之外，在飛代理期間的保溫見本節 D1；不做「等人時保溫」（仍屬第二期）。
- §2.17：park 判準不動；Stop 上封存閘與 park 同時成立時合併成一則（先封存再 park）。

#### 2.18.6 實作補註：DEF-200-611（2026-11-18；暴露證據＝sid `85bcbec8` 第 1244 行 `compact_boundary` 與 `autosdd_session_switch.jsonl` 09:46:35 `forward_pass cond 8`）

- **D-1 快取冷熱看得到壓縮**：壓縮請求本身重寫快取，閒置壓縮後逐字稿最後一筆 assistant usage 已是壓縮前。`cachestate.cache_state` 現在認 `system/compact_boundary`：其時刻晚於最後一筆 assistant ⇒ 計時起點改為壓縮時刻（回傳多一鍵 `compacted: true`）；`roster._scan` 於壓縮後尚無新 usage 時 `ctx_tokens=0`（記錄只帶 `preTokens`、無壓縮後值，拿不到視為小）。消費端（`forward` 條件 5／上下文顯示、`converge`／`seal` 的 R1 判準、`resume_gate`）全經這兩處，語意一致；壓縮後出現新 assistant 則以新值為準。
- **D-2a 視窗標示**：交棒開出的新視窗命令列含舊 sid。`status` 以痕跡 `session_switch_spawned` 的 `pid`（＋行程建立時刻與 spawn 時刻差 ≤ 60 秒，擋 pid 重用）辨識，字樣改「交棒開出的新視窗：pid X（來源 sid8）」。**D-2b**：`handoff --spawn` 成功與 `--ack` 成功輸出加「舊視窗可以關閉」提醒；刻意不自動關窗（命令列辨識會命中新視窗）。
- **D-3 殘局壽命**：`roster.RESIDUE_MAX_AGE_SECONDS`＝24 小時；最後記錄超過它的殘局預設 `status` 不列，`status --all` 才列。
- **D-4 結論**：`status` 的「排程」欄只列名稱（`schedule_backend.list_jobs`），NextRunTime 只在 `park --status --verify`／`--verify-schtasks` 才查，屬設計（唯讀、零外呼）；未改。

#### 2.18.7 修訂：「有活 watch」單一判準（OI-20261217-025；暴露證據＝2026-12-17 主控 session `5f85c23e` 連 5 次 `WATCH_VERDICT=duplicate`，同時 Stop 閘推回「無有效監督憑證」、`status` 判「監督：卡死（pid None、啟動 None、心跳距今 0 秒）」）

- **根因**：`supervise.read_heartbeat` 用通配 `<sid>.*.json` 找心跳，同目錄的 `<sid>.quota.json`／`<sid>.rent.json`（額度閂鎖、租金閂鎖狀態檔）也被當心跳；真心跳缺席時回傳這種無 `heartbeat_at`／`pid` 的假心跳，`_fresh` 為假 ⇒ `credential` 判 STUCK（Stop 推回）、`status_line` 判「卡死」；而 duplicate 判決讀的是單例鎖（`watchlock.live_other`），回「有活 watch」。三處讀不同證據，答案互相矛盾。
- **修法**：①心跳候選只收 `<sid>.json` 與 `<sid>.<數字 pid>.json`；②新增 `supervise.live_watch(sid)`＝`watchlock.live_other`（與 duplicate 同一份判活，`holder.is_live`＋`start_token`），`credential`（舊 harness 無 payload 欄分支）與 `status_line`（心跳缺席分支）在心跳缺席時以它補判；duplicate 本來就讀它。有 payload 欄時主證仍是 `background_tasks` 內 running 的 watch shell（別的終端手跑的 watch 不算），語意不變。③心跳寫端本就含 `pid`／`started_at`（`watch.write_heartbeat`），無需補欄。
- **未動**：真心跳新鮮度判準（180 秒）、STUCK 語意（真心跳過期＝watch 卡死）、Stop 至多推回一次。

### 2.19 換 session 改依快取成本：專注不讓快取過期（R216；2026-11-18～19；已實作，真機驗證見 RealVerify 帳本）

> 設計全文＝`docs/02_architecture/SessionSwitch_CostModel_Design.md`（下稱 DES；**§11 開頭的掌舵者裁決段優先於全文**）；驗收契約＝`docs/03_testing/contracts/TCS-SessionSwitch-CostModel-20261118.md`；上游需求＝PRD v2.1 修訂表 v2.1.22 列（§16.5 (i) 修憲）。數字一律現查：`python tools/lib/quota_policy.py --print-env-example`、量測 `python tools/probe/waste_census.py --since-days 14`。

#### 2.19.0 立案與暴露證據

- **掌舵者原話（2026-11-18）**：「請檢討context 25萬就切換Session的合理性, 是否應該專注在不要讓Cache過期! … 是否變成自我閹割功能, 本末倒置!」，再指令三連「專注在不要讓Cache過期!」。
- **非構造性逐字稿**（DES §1.3～§1.4，14 天母體）：快取過期後整份重寫才是浪費主因（子代理 189 件／8,046 萬 token、主控 36 件／1,101 萬 token）；主控閒置約 55 分鐘時 harness 會自動壓縮大上下文（17 次自動壓縮中 9 次發生在閒置 54.6～56.5 分之後、壓縮後只剩 1.2 萬～2.2 萬）；子代理前景等待超過 5 分鐘（77 件長等待重寫）；真機缺陷：`sessionctl watch` 在 prepare 帶一掛就 rc 5（主控 2026-11-18 21:26 實證）。

#### 2.19.1 決策（掌舵者裁決後的落地版；與 DES §4.4 軟線／hold 草案牴觸處從本節）

> 🔴 【v2.1.32 註記】D1「只留硬線，不設軟線、不做 hold」自 2026-12-05 起**被 §2.20 部分再開**：硬線不變，另加「邊界成本換手」C 列（成本線、不是大小線）與 `sessionctl hold`；D2 F4、D3 保溫、D5～D8 不變。再開 WHY 與掌舵者 T1 推翻權見 §2.20.4。原決策文字保留作史料。

> 🔴 【2026-12-17 註記】D2／D3／D5 公式中的讀價 0.1（`W_CR`、F1 的 `2·W_CR·c`、F2 的 `0.1c`）對 Opus／Sonnet 5.5 高估一倍（官方 5%）；自 §2.24 D1 起一律改讀 `costmodel.read_weight(model, ctx)`。判準形式不變。

- **D1 只留硬線，不設軟線、不做 hold**（掌舵者 D-1＝③、D-2）：換 session 的上下文線只剩 `AUTOSDD_SWITCH_HARD_CTX_TOKENS`（出廠值現查；低於觀測到的流程內 autocompact 最小點 881,938，只准下修）。到線 ⇒ PreToolUse 擋 `Agent`／`Task`／`Workflow`、Stop 封存閘推回、PostToolUse 出聲；**不再要求「已出聲」**（舊收斂閘的前置）。25 萬固定換手（原 R1）與「上次續跑寫入 ≥10 萬 ⇒ FRESH」（原 R3）**退役**：`AUTOSDD_SWITCH_R1_CTX_TOKENS`／`..._R3_CACHE_CREATION_TOKENS` 出廠值移除，有設值只出聲「已退役」、不生效、不拋（舊 `.env` 不壞）。R2（壓縮 ≥2 次 ⇒ 續跑改 FRESH）保留——它是品質訊號。
- **D2 F4 成本選路（取代 R1／R3，只在快取已冷後判）**：`costmodel.fresh_is_cheaper`＝`W_CC1·c > F·(1+q)`（`W_CC1`＝2.0；F、q 出廠值現查 `AUTOSDD_SWITCH_FRESH_COST_UNITS`／`AUTOSDD_SWITCH_CONTEXT_VALUE_Q`；`q`＝失去上下文的品質損失係數、治理決定）。快取仍熱 ⇒ 不判（讀價必小於 F）；量不到 ⇒ 當熱（FRESH 的代價是丟上下文）。消費端：無人續跑選路 `switch.fresh_reasons`、UserPromptSubmit 冷窗轉送（`forward.py` 條件 10：冷但續跑較便宜 ⇒ 留原視窗並顯示原因）。`handoff.advise_once` 的出聲判準走硬線（`fresh_reasons(advise=True)`），與快取冷熱無關。
- **D3 主控保溫 `sessionctl keepwarm`（`keepwarm.py`）**：截止＝主控**最後一筆帶 usage 的 assistant 記錄**＋`T_kw`（`AUTOSDD_KEEPWARM_MINUTES`，出廠 45、只准下修、下限 15；不是任何程序的啟動時刻）；末行 `KEEPWARM_VERDICT=ping|cap|skip`（三者一律 rc 0；原 rc 6／7 於 DEF-200-622 取消，見 D8）。保溫帳 `trace_dir()/keepwarm/<sid>.json` 記 `pings`，真人提示一出現歸零；上限 `n*` 依 F1（ski-rental，約 9～10 次）。不掛的情形：無人窗口、模式非 auto、`AUTOSDD_KEEPWARM_OFF`、已交棒、park 標記有效、上下文低於 `AUTOSDD_KEEPWARM_MIN_CTX_TOKENS`。**Stop 保溫閘**（`converge` 合成，次序 封存→park→保溫）：無任何 running 背景任務 ∧ 非不掛情形 ∧ `pings < n*` ⇒ 推回一次。**冷叫醒閘**：已交棒照舊全停；只封存、在等掌舵者 ⇒ `sessionctl.py keepwarm` shell 豁免（`seal.handed_over` 判）。`watch` 的保溫點改用同一錨點函式。
- **D4 watch 額度閂鎖**：quota 事件以 `(sid, reset 分鐘, 帶級)` 為鍵寫 `trace_dir()/watch/<sid>.quota.json`，同窗同帶只觸發一次；帶升級（prepare→halt）或 reset 改變再觸發；閂鎖讀寫失敗一律觸發＋stderr 出聲（失效往保守）。reset 時刻抖動（讀數在分鐘邊界來回 ±1 分）由 `keepwarm._same_reset` 吸收：字面相同或差 ≤300 秒視為同窗（DEF-200-614）。否決 `--ack-quota`（DES §4.3）。
- **D5 子代理長等待 `runlong`／`waitfor`＋長前景閘（`longwait.py`）**：子代理快取壽命 5 分鐘。`runlong --out <檔> -- <argv…>` 背景跑、結束原子寫 `<檔>.done`；`waitfor --done <檔>.done --max-sec S` 前景至多等 S 秒（預設 240，**上限 255**）：完成 rc 0＋尾端 40 行＋`WAITFOR_VERDICT=done rc=<子行程 rc>`、未完成 `WAITFOR_VERDICT=pending`（同為 rc 0；原 rc 3 於 DEF-200-622 取消，見 D8）、參數錯 rc 2。**上限取 255 而非 270 的 WHY**：waitfor 自己是前景呼叫，等 270 秒需要 timeout > 270000，會被長前景閘自己擋住。**長前景閘**（PreToolUse，`.claude/hooks/sessionctl_guard.py`；`.claude/settings.json` matcher 含 PowerShell／Bash）：呼叫帶 `agent_id`（子代理；主控 1 小時快取不判）∧ 工具 PowerShell／Bash ∧ 非背景 ∧ `timeout > 270000` ⇒ rc 2 指路 runlong／waitfor；行內 `# keepwarm-ok: <WHY>` 豁免（`AUTOSDD_UNATTENDED` 下無效）；解析不到一律放行。依據：工具預設 timeout 120 秒，要等超過 5 分鐘必須顯式設大 timeout，判準精確。
- **D6 park 到點選路（階段 3，R216 WP-F；已實作）**：park job 到點（`park --fire`，查過沒人在動之後）不再一律 spawn 新 session——`park.fire_route(held, cold)` 與 D2 同一條判準：上下文量不到 ⇒ FRESH（`claude -r` 需要讀得到逐字稿，沿用已封存交接包這條既有路）；快取仍熱 ⇒ RESUME；快取已冷 ⇒ `costmodel.fresh_is_cheaper` 命中 FRESH、否則 RESUME。RESUME＝`park_cli.spawn_resume`：另開互動視窗 `claude -r <原 sid> <提示>`（提示帶交接包路徑供參考＋`FRESH_HARD_RULES`），成功憑證＝行程活著**且**原逐字稿變大（或專案目錄出現新檔），否則照實非零；**失敗不自動退回 spawn**（行程可能已起，雙開＝同一棵工作樹雙駕駛），標記 failed＋handback 寫明走的是哪條路。痕跡：`park_route`（route／why／ctx）、`park_resumed`／`park_resume_failed`、`session_resume_spawned`；FRESH 路沿用 `park_spawned`／`park_spawn_failed`。哨兵讓路（`park.yields`）不分路線；RESUME 不 disarm 哨兵（同一個 session 繼續）。- **D7 同一個 session 自己續跑不算交棒（R216 QA 退件 P2-1，DEF-200-617）**：交接包語意＝「這個 session 交給別人」。舊判準只看 `.ack` 存在，原主人經 park RESUME（`spawn_resume`）、`claude -r` 或自己 `--ack` 回來後 `seal.handed_over` 恆真 ⇒ keepwarm 判 `handed_over` 失效（直接違背本節主軸）、冷叫醒閘對在飛代理／背景 shell 誤推 TaskStop、封存閘失效、每則提示被注入「已交棒」。成因＝**沒記下「接手者是誰」**，所以修在資料與單一判準家，不在各消費者各打補丁：①`handoff.ack` 在 `.ack` 記下接手者 sid（`acked <時刻> sid=<sid>`，取自 `CLAUDE_CODE_SESSION_ID`）；接手者＝包的原主人 ⇒ 不寫 `.ack`，改 `seal.mark_resumed`：寫 `<包 stem>.resumed`（包狀態 `resumed`，不再被公告、不是 `live`）、刪 `.sealed`（封存是對「當時」的交代，續跑後失效；上下文再長到硬線會由封存閘推去重封存，`seal()` 寫戳時清 `.resumed`）、只清**自己 sid** 的 `.ack`（別的 sid 與舊格式〔無 sid〕的 `.ack` 一律保留；**舊格式不自動遷移**——見本條末〈舊格式取捨〉）。②`spawn_resume` 憑證成立後同樣呼叫 `mark_resumed`。③`handed_over` 改為「別的 sid 的 ack ∨ 該包的 spawn 痕跡」（舊格式無 sid 的 `.ack` 無從分辨 ⇒ 保守視為別人接手）；`wake_package`（冷叫醒閘）、keepwarm 的 skip、收斂閘訊息、forward 附註全經它，故消費端零改動。④`announce` 對自己的包改提示「你是原主人在續跑，直接續做、不要當成別人的包去接手」（hook 傳 payload `session_id`；缺則讀環境變數）。⑤原則：spawn 痕跡仍是真交棒（新視窗真的開過），不因續跑標記消失。真機證據＝RealVerify `RV-C4`（甲：同 sid 自續跑 ⇒ 冷叫醒閘不推、keepwarm 照 ping；乙＝對照：別的 sid ack ⇒ 照推、keepwarm skip）。**舊格式取捨（R216 複審 P3-a）**：舊格式 `.ack`（e7645e25 以前寫的，沒記 sid）無從分辨是誰寫的。`mark_resumed` 與 `handed_over` 必須對同一種 ack 給同一個答案——兩處判準一致＝保留並保守視為別人接手；否則「先被別的 session 舊格式 ack、原主人再自續跑」會刪掉真交棒的證據而被判未交棒＝雙駕駛。為何不自動遷移：①舊格式是**封閉集合**（新 ack 一律帶 sid，不會再產生）；②本機 19 份舊格式 `.ack` 皆為早已完成的真交棒（交接包原主人是舊 session，接手者另開視窗），唯一的自 ack 案例（sid 31ea79d4）已由「原主人 `--ack`」轉成 `.resumed`；③沒有可靠的機器判別依據（`.ack` 檔頭時間 vs `.sealed` 都擋不住「別人先 ack」）。代價＝極罕見的「舊格式 ack 的包，其原主人要接回」不會自動接回；處置＝原主人 `handoff --ack` 時印出舊 `.ack` 路徑與「確認沒有別的視窗在動同一棵工作樹後手動刪除」，由人在確認後做，不靠猜。回歸＝`test_sessionctl_seal.py::SelfResumeTest::test_mark_resumed_clears_only_the_owners_own_ack`（含 `handed_over` 一致性斷言）、`test_sessionctl_handoff.py::…test_owner_ack_over_a_legacy_ack_keeps_it_and_says_so`、`test_sessionctl_keepwarm.py::…self_resumed…`。
- 【2026-12-25 註記，OI-20261224-006】D6 的前置加一條：包記了 `.resumed` 不等於有人在做——到點時其後主對話沒有任何真模型回合就撤 `.resumed` 照常接手（`park_resumed_silent`）；有回合 ⇒ `skip reason=resumed`；量不到 ⇒ 不開第二個駕駛但公告。
- **D8 監督／保溫的正常結果不得呈現成錯誤（DEF-200-622／623；暴露證據＝掌舵者 2026-11-19 真機回報 sid `31ea79d4`：畫面 `Background command "Arm main-session keepwarm" failed with exit code 6`，一天十多次；另一則 Stop 出聲「本回合結束時仍有 背景任務在跑：（1 個背景 shell）…TaskStop」，當時唯一在跑的是依設計掛的 keepwarm）**。成因＝①harness 把背景指令任何非 0 結束都標 `failed`，而 keepwarm ping／cap（舊 rc 6／7）、watch 的 overrun／stall／budget／quota／keepwarm（舊 rc 2～6）、waitfor pending（舊 rc 3）都是**設計內的正常叫醒**；②`roster.stop_message` 把依設計掛著的 keepwarm／watch shell 當一般背景任務計入。決策：**判決一律 rc 0、事件只看末行 `*_VERDICT=`**（末行與痕跡不再帶 `rc`、刪 `watch.RC`／`keepwarm.RC`／`longwait.RC_PENDING`，不留會被誤用的 rc 表）；非 0 只留給真錯誤（缺 `--sid`／參數錯＝2、內部例外）。`runlong` 自身 rc＝被跑指令的 rc **不變**（被等的指令真失敗時背景標 failed 是正確訊息）。消費者盤點（無任何一個真需要靠 rc 分辨事件）：RealVerify 案例（watch／keepwarm／converge／longwait 四檔改看末行）、單元測試（watch／keepwarm／longwait）、處置表與 `longwait` 閘訊息文字、CLAUDE.md、本 ADR、TCS、DES；`sessionctl_guard`／`supervise`／`wastecensus` 不讀 rc（痕跡的 `rc` 欄無讀者）。Stop 出聲：`roster.is_supervision_shell`（`WATCH_CMD_RE`／`KEEPWARM_CMD_RE`，容忍腳本路徑後引號；`supervise` 憑證與 `keepwarm.is_keepwarm_task` 共用同一組）判出的 shell 不計入「仍在跑的背景任務」；只剩它們時**不出聲**（二擇一取「不出聲」的 WHY：監督／保溫的存在與否已由監督閘、保溫閘各自推回把關，正常運作不需要每回合再說一次；「保溫中（下次叫醒約 HH:MM）」需讀逐字稿算錨點，增加 Stop 路徑的 I/O 與失效面）；另有其他背景 shell 時照舊出聲且只數那些。回歸＝`test_sessionctl_watch.py::EventTests::test_every_verdict_exits_rc_zero_and_the_verdict_is_the_last_line`、`::RealReaderTests::test_cli_non_all_done_verdict_still_exits_rc_zero`、`test_sessionctl_hooks.py::StopMessageFunctionTest::test_def_200_623_designed_keepwarm_and_watch_shells_are_not_a_warning`；真機＝RealVerify `RV-KW6`／`RV-KW7`（真 `claude -p`＋真 Stop 守衛＋真背景 keepwarm／watch：完成通知 `completed (exit code 0)`、Stop 無警告語）。

#### 2.19.2 對 §2.13／§2.14／§2.18 的修正（就地註記指向本節）

§2.13.2 D2 判準表的 R1／R3 列、§2.14.2 決策 2（收斂閘的「已出聲」前置與「290,000／須大於 R1」）、決策 6 與 §2.18.1 D2／§2.18.5 的「達 R1」、§2.17.3／§2.15.5 的 R1 下修討論，一律已被 D1／D2 取代；各處就地加註「v2.1.22 起見 §2.19」，原決策文字保留作史料。

#### 2.19.3 誠實劃界

- 保溫（D3）與長等待分段（D5）的真機效果（`-p` 模式快取層是否 1 小時、互動主控閒置 3 小時回來 `cache_read ≥ 0.9×`）仍待 V-SS1～V-SS4 與 E2E-SS-04／08；RealVerify 帳本已入帳者以帳本為準，未入帳＝未結。
- 閒置約 55 分自動壓縮為 harness 行為，保溫 45 分截止擋在它前面，但機器睡眠時失效（醒來那一下是冷的，同 §2.14.5）。
- 保溫回合會消耗 token，但不是遙測、也不探測額度（PRD §1.2 原則 2 的就地註記）；成本以 `waste_census --switch-metrics` 的 M-K5 入帳。
- F、q、`P_FIX` 為量測／治理值，不當常數。**量測端（R216 WP-G）已實作**：`python tools/probe/waste_census.py --switch-metrics`（M-K1～M-K6）、`--replay-switch`（重現 DES §7 全表：P1 保溫／P3 F4 選路／P4b 軟線掃描〔史料〕／S1 冷續棒／S2 分段等待）、`--calibrate-switch`（F、B、N_lo、P_fix 建議值＋`autosdd_resume_cost.jsonl` 驗 F4 前提）；判準在 `tools/lib/wastecensus/sections_keep.py`、I/O 在 `keep_load.py`，母體可存快照 JSON（`--dump-population`／`--population`，CI 無真逐字稿時用）。當日對帳：M-K1 21 件／7,362,729 tok、M-K2 9 次、M-K3 77 件／31,263,469 tok、M-K4 146 件／70,155,830 tok、P1 14,725,458→7,069,932（保溫 86 次）、S2 39,079,336→6,017,201，皆與 DES §7 逐位相符；P3／P4b／S1 差異＝母體多一支交接包開場 session（F 中位 480,734→467,949，n 23→24）與 `annotate.units` 對「分層未標」寫入記 1.25 而 DES 腳本記 2.0（F_a 差 6 單位），已逐項核過。M-K5 的 P_fix 目前只有 waitfor／少量 keepwarm 回合的實測，keepwarm 痕跡 0 筆＝尚無資料（不是好消息）。
- 🔴 **仍未結（不得宣稱已驗）**：E2E-SS-05（上線 14 天後 M-K2＝0；`--switch-metrics` 已能量，等時間）；park RESUME 路「到點真的開出 `claude -r` 互動視窗並續寫原逐字稿」（受 folder trust 限制且禁開窗；選路、痕跡、失敗 handback 已由真排程＋真行程驗，RealVerify RV-PR1／PR2，開窗那一步〔OI-20261120-009〕待掌舵者目視 V-SS5）。
- 立案缺陷：DEF-200-613（watch 額度條件一掛上即觸發）、DEF-200-614（reset 抖動閂鎖）、DEF-200-615（監督憑證字面子字串比對落空；§2.18.3 的 P6H F5 理論洞由此轉實例並已修）、DEF-200-612（缺真機自驗載具）、DEF-200-617（自續跑被判已交棒，D7）、DEF-200-618（reset 抖動邊界無測試釘住）；座標見缺陷帳本。

### 2.20 邊界成本換手與機械執行、交接完整性（2026-12-05；規格階段，未實作；缺陷 DEF-200-691）

> 設計全文＝本節（不另立 DES；最小文件集）；方案來源＝Architect 報告 ARCH-SW（會話暫存檔，數字標〔Architect 報告〕，引用前重跑）；驗收契約＝`docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`（REQ-AS-01～15、E2E-AS-01～21）；上游需求＝PRD v2.1 修訂表 v2.1.32 列。數字一律現查：`python tools/lib/quota_policy.py --print-env-example`、`python tools/probe/waste_census.py --switch-metrics --since-days 14`。

#### 2.20.0 立案與暴露證據（守衛面准入：三取一，三者皆成立）

- **掌舵者原話**（2026-12-05，sid 9d9d3c66 第 4 問；同句 2026-11-22、11-28 已立案，自 11-22 起每輪重貼）：「自動化機制會適時的自動切換新Sesseion嗎?若不會,請設計自動切換新Sesseion演算法, 並且做好新Session的接續機制, 不要遺漏必要資訊! ==> 請Architect / SA / SD / QA 四方專家進行規劃，分析，設計，實作」。
- **非構造性逐字稿**〔Architect 報告〕：14 天主控 13 支，硬線 850,000 類觸發 0 次（最大峰值 816,486）；痕跡 `switch_advise`、`converge_block`、`seal_stop_block`、`switch_plan` 皆 0；14 天 spawn 5 次中手動 3、park 1、轉送 1；`switchplan.decide` 唯一呼叫端是手動 `sessionctl status`（`statuscmd.py:74`）⇒ M-C4＝0。成本面：上下文超出新 session 穩態 B＝150K 那一段的讀取溢價合計 65,782,800 單位，占主控加權總量 132,537,873 的 49.6%；e58a7f3a 長到 602,966 仍靠掌舵者一句「明天我可以自己跑新Sesseion, 請寫切換任務書給我」才交接。再開症狀：M-S2 手貼接續 3／14＝21.4%（目標 ≤5%）、TH-5 升級條件同窗成立（M-K1 6 件、M-K2 1 次、M-C5 2）。
- **真實語料命中**：Architect 當回合實跑 `handoff_build._pad_files("9d9d3c66-…")` 回「找不到」（新版 harness scratchpad 目錄型態為 `…\Temp\claude\s\<數字>\scratchpad`，舊碼 glob `claude/*/<sid>/scratchpad` 量不到）；同函式對舊佈局 e58a7f3a 回 191 檔。

#### 2.20.1 決策

> 🔴 【2026-12-17 註記】D1 的 `A = Σ 0.1·max(0, c_i − B)` 讀價係數改依模型（§2.24 D1／D6；Opus 主控為 0.05），B、q_b、安全邊界不變；重放到期點中位 330,057→468,068。F 須依新係數重校。

- **D1 C 列「邊界成本換手」（`switchplan.decide` 新增一列；ski-rental 形）**：epoch 起點 e＝session 開始／壓縮（`c_i < 0.6·c_{i−1}` 或 `compact_boundary`）／換手後新 session；`A(t) = Σ_{i=e..t} 0.1·max(0, c_i − B)`（只算主控執行緒、`message.id` 去重）；`R = F·(1+q_b)`；**C 到期 ⇔ `A ≥ R` ∧ `c−B ≥ B/3` ∧ 安全邊界成立（D2）**。不看上下文大小本身——大但很快結束的 session 累積不到 A；對任何未來，總成本不超過事後最優的 2 倍。參數：`B`＝150,000（新鍵 `AUTOSDD_SWITCH_STEADY_CTX_TOKENS`）、`F`＝480,000（既有 `AUTOSDD_SWITCH_FRESH_COST_UNITS`）、`q_b`＝2.0（新鍵 `AUTOSDD_SWITCH_BOUNDARY_Q`；治理值，與 F4 的 `q`＝1 分開——熱邊界的上下文正在被使用，價值高於冷回來時）、`B/3` 寫在 `costmodel`（避免動 `switchplan` 常數集合鎖 AT-CTL-48）、防抖 30 分沿用、模式新鍵 `AUTOSDD_SWITCH_BOUNDARY_MODE=auto｜notify｜off`（`AUTOSDD_SESSION_SWITCH_MODE` 仍是總開關；值域與方向鎖見 TCS §1.1.2：B 下限 1000、q_b 下限 0，兩者環境覆寫只准下修）。列序 G0（無人／off）→ G1（已交棒）→ W（額度牆）→ D（防抖）→ H（硬線，不變）→ **C** → F／F′（冷 F4，不變）→ **C 抑制回覆** → K（保溫）→ Z。`Inputs` 加 `premium`、`hold`、`k1_pending`、`boundary_mode` 四欄（由 `switchfacts` 讀；`boundary_mode` 讀 `AUTOSDD_SWITCH_BOUNDARY_MODE`，非 Windows 一律填 `notify`；`switchplan` 仍是葉模組）；`Action` 值域不新增。**C 列語意（寫死，TCS REQ-AS-02 同文）**：到期條件（`A ≥ R ∧ c−B ≥ B/3`）成立時依序判抑制項：`k1_pending`→`STAY k1_pending`；`hold`→`STAY hold`；`agents>0`→`STAY boundary_drain`；`NODISPATCH`→`STAY boundary_quota`；全無抑制→`SWITCH_NOW boundary`（W 列已先回的 `WAIT_RESET`／`PARK`／`HALT_WEEKLY` 不到 C，reason 沿用）。`SWITCH_NOW` 直接回；抑制決策**先暫存、續評 F／F′**（F4 優先、判準逐字不變——hold／k1 不改冷路行為，與「hold 不影響硬線」同理；此為既有 F4 行為的保留，非新增風險），F／F′ 皆未命中才回暫存的抑制決策，**取代 K 與 Z**（到期被擋的 session 不落到 `keepwarm`／`ok`）。`notify`（總開關或 `boundary_mode`）⇒ 所有 C 列 reason 加既有 `"(notify)"` 字尾；`boundary_mode=off` ⇒ C 列不評（F4／K／Z 照舊）。快取冷熱皆可判 C；`ctx` 或 A 量不到 ⇒ C 列不評（偏續跑）。**硬線 HARD、F4、保溫判準逐字不變。**
- **D2 安全邊界八條（全部成立才執行 C；條件×掛點矩陣＝TCS §1.1.1，唯一真相源，本節只列條文）**：①互動窗口（非 `AUTOSDD_UNATTENDED`）、模式 auto、守衛未關；②無在飛背景子代理（Stop 讀 payload `background_tasks`、PreToolUse 用 `roster.running`；到期但有在飛代理 ⇒ 不擋、不推回，只附一行提示，最後一支交卷後的下一個派工或 Stop 即成立，不另設 pending 標記）；③無 running 背景 shell（merge／push／ci_wait／realverify 須先結束；依設計掛著的 keepwarm／watch 由推回文案要求先 TaskStop）；④工作樹乾淨或 HEAD 有 `*-wip-preserved`（沿用 spawn 前置）；⑤非已交棒、已過防抖；⑥**無 K=1 待決**（主控最後一則 assistant 文字含 SI 卡核心區標記 `--- 以下不計入核心區 ---` 且其後無真人提示 ⇒ 自動 hold；DEC 只認掌舵者在本視窗親打，轉走即失效）；⑦無 `hold`（`sessionctl hold --why "<≥8 字>"`；到下一則真人提示自動失效或 `--off`；不設時間上限〔2026-11-18 D-2 註記〕；不影響硬線；無人窗口下 rc 4、不寫狀態檔、痕跡 `hold_refused`）；⑧額度判決為 CONTINUE（或量不到；WAIT_RESET／PARK／HALT 交 park／keepwarm，撞牆前換新是白付 F）。
- **D3 執行面：決策交給 hook 算，由 hook 強制；模型只做不可取代的一步（寫主控層）**。所有點經 `switchexec.verdict(payload, point)` → `switchplan.decide`，落 `switch_plan` 痕跡：①PreToolUse（Agent／Task／Workflow，主控）C 到期 ∧ 無在飛代理 ⇒ rc 2 擋，被擋 `tool_input` 原文落 `<包 stem>.dispatch-<n>.json`、確保機械層、寫 `<sid>.switch_due`（origin＝dispatch）；②Stop（無在飛代理）C 到期 ∧ 未有效封存 ⇒ 推回一次，併入既有合成（次序 封存→park→保溫，C 到期時不推保溫）；③Stop（任何次，含 `stop_hook_active`）已有效封存 ∧ `switch_due`(dispatch) ∧ 未 spawn ∧ 前置通過 ∧ 無 running 背景任務 ⇒ **備援**〔2026-12-06 DEF-200-703 修訂：不再只認 dispatch 起點，改為任何有效封存的通用封存交棒完成閘，見 §2.20.7〕：detached 行程執行 `handoff --spawn <包> --origin stop_fallback`（CREATE_NO_WINDOW；碼住 `tools/lib/sessionctl/switchexec.py`，不在 hooks 目錄，避開 `ConsoleFreeSpawnTest`），hook rc 0、不阻斷；失敗留痕＋桌面告警交轉送兜底；**不改 `settings.json` 的 Stop timeout 15 秒**（spawn 等新逐字稿最多 30 秒，故 Stop 端不能同步 spawn）；④UserPromptSubmit 已有效封存 ∧ C 到期（不論冷熱）∧ 非 K=1 待決 ∧ 非 `留：` ⇒ 轉送（沿用 `forward._forward_verdict` 條件 6～9；熱快取分支改用新文案「本視窗上下文已超過邊界成本……」，不沿用寫死「快取已冷」的冷文案）；⑤keepwarm／Stop：`pings ≥ n*` ∧ `c >` F4 臨界 ∧ 未封存 ⇒ 推回預封存（修 TH-5「F′ 無載具」）；封存且 C 到期後 keepwarm `skip=switch_due`；⑥非 Windows／notify ⇒ 只出聲＋推回封存，不擋派工、不 spawn（鐵律三：無已驗證的開窗載具）。累積器用增量狀態檔 `trace_dir()/switch/<sid>.premium.json`（offset、A、prev_ctx、epoch），只讀新增位元組；寫不進 ⇒ 每次全掃，逾時放行。
- **D4 hold 與 K=1 自動 hold**（見 D2 ⑥⑦）；hold 是「本任務需要上下文」的宣告（回應掌舵者 2026-11-18「有些任務需要上下文」）。
- **D5 交接完整性：必要資訊定為 17 項（現況缺 6 項：N2、N4、N5、N7、N13、N14，加 N16 新需求）**：

| # | 項目 | 現況 | 落點／動作 |
|---|---|---|---|
| N1 | 掌舵者本 session 全部原話＋鏈上前棒原話 | ✅ `.prompts.md`、第 13 欄 | — |
| N2 | 每則提示的處置（已答／進行中／已代決／待掌舵者） | ❌ | 主控層新節〈提示對帳〉＋finalize 逐則覆蓋檢查 |
| N3 | 在飛／被切代理、任務書、輸出 | ✅ 第 12 欄 | finalize 要求主控層逐一交代 |
| N4 | 背景 shell 與輸出檔 | ❌ | 新第 15 欄（payload `background_tasks`／`claude/<hash>/<sid>/tasks/*.output`） |
| N5 | 未推提交清單＋origin CI 狀態 | ⚠ 只有計數 | 新第 14 欄（`git log @{u}..HEAD --oneline`；CI 量不到寫量不到） |
| N6 | 工作樹、wip／halfwork 標籤、worktree | ✅ 第 3／4 欄 | 加 `git branch --no-merged` 一行（代理分支未合） |
| N7 | K=1 待決 | ❌ | 新第 17 欄（`selfimproving.py status` 待親打卡）＋〈待掌舵者決定〉交代 |
| N8 | 已代決與 WHY | ✅ 主控層第 5 節 | — |
| N9 | 禁止事項 | ✅ 主控層第 4 節 | — |
| N10 | 下一步確切指令 | ✅ 主控層第 3 節 | finalize 檢查至少一行指令（反引號或 code block） |
| N11 | 排程與 NextRunTime | ✅ 第 8 欄 | 加 park 標記／保溫帳一行（第 16 欄） |
| N12 | 額度判決 | ✅ 第 9 欄 | — |
| N13 | scratchpad 指標與 ★ 檔 | ❌（新佈局失明） | 第 10／13 欄改由逐字稿 `environment` 附件解析（新舊佈局皆可） |
| N14 | 環境綁定（SDD 三件組、`AUTOSDD_*` 覆寫、rush、hold） | ❌ | 新第 16 欄 |
| N15 | 未結 OI | ✅ 第 12 欄尾 | — |
| N16 | 被擋下的派工原文 | ❌（新需求） | `<stem>.dispatch-<n>.json`，第 12 欄列出 |
| N17 | 交接前提快照（HEAD、樹、排程、額度） | ✅ 封存時重建 | 開場用來比對差異（D6） |

  新欄一律**附加在第 13 欄之後**（第 14～17 欄），維持 1～13 欄編號（TCS-SessionCtl AT-SC-34 逐欄斷言、`seal._transcript_of` 用 regex 找「### 11 逐字稿路徑」）；`MECH_HEADINGS` 只附加。finalize／seal 機械完整性檢查（`handoff_check.py`，驗不過 rc 1、列缺項、不寫 `.sealed`）五條：①〈提示對帳〉覆蓋 `.prompts.md` 每一則；②第 12 欄每支在飛／被切代理在主控層被提及；③第 14 欄非空時主控層交代推送狀態；④第 17 欄非空時〈待掌舵者決定〉非空且含該卡號；⑤〈下一步確切指令〉含至少一行指令，且 scratchpad 可解析卻量不到判缺陷。
- **D6 新 session 開場重驗**：SessionStart 既有公告點（`tools/lib/sentinel_lifecycle.py::_announce_handoffs` → `handoff.announce`）每份未接手包附 ≤5 行差異（`handoff_verify.diff`，零 token：HEAD 變動、領先／落後、工作樹行數、排程 NextRunTime 增減、額度判決、在飛代理、OI 增減、封存後經過時間）；spawn 起步提示加「先 `python tools/sessionctl.py handoff --verify <包>`，再讀主控層、〈提示對帳〉與 dispatch sidecar」；`--ack` 先 verify、摘要寫入 `.ack` 第二行起（與 `ackevents.summary` 合併印出），HEAD 已變動而主控層未提及時印警示（不擋）。新 session 累積器自己 session 開始歸零；防抖 30 分內不連換。
- **D7 量測口徑修正（WP AS-0a）**：M-K5 拆 M-K5a（主控 keepwarm；反事實＝ping 鏈在快取壽命內接到回來 ⇒ 避免 2.0c−Σp）／M-K5b（子代理 waitfor；S2 公式）——原 M-K5 43,426,226 其中子代理 waitfor 826 次／37,260,434（85.8%），比值 9.228 的分母是殘餘重寫 M-K1 而非被避免的重寫，保溫越有效比值越大，口徑錯誤；M-C2′ 排除本包、本包 sidecar、dispatch sidecar（`ctl_load.OLD_DATA` 含 `handoff` 與 `.prompts.md`，接手 SOP 本來就要讀）；M-K6／M-C4 依 `--since-days` 過濾（`keep_load.py:270` 讀整份痕跡，全史「換手 24 次」其中 14 天內實為 5 次）；M-S1／監督表頭改硬線口徑（R1 已退役）。**母體快照擴為去內容 schema v2**（`population_schema: 2`；逐欄清單＝TCS REQ-AS-14，只留時戳／型別／id／tool 名／背景標記／queue-operation／attachment 型別等判準欄位，不含訊息文字、tool_input、指令、路徑）：現行 `--dump-population` 只含 usage（`report.py` 第 137 行），算不出 M-W1a／M-W5 與「在飛代理追蹤」；`--supervision-metrics` 與 `--replay-switch-boundary` 皆補 `--population`（現行 `--supervision-metrics` 直讀逐字稿目錄）；舊快照餵這兩條路徑 ⇒ rc 2「快照缺欄」。快照凍結入庫 `tools/tests/fixtures/autoswitch/`（取樣窗口 2026-11-21～2026-12-05 共 14 天、於 2026-12-05 傾印；含金標與痕跡快照），E2E 對凍結 fixture／金標斷言，Architect 報告數字僅作對帳參考，避免期望值隨日期漂移。

#### 2.20.2 模組落點表（照 Root_Layout SSOT §2；落點規則對得上，不改 SSOT）

| 模組 | 路徑 | §2 格 |
|---|---|---|
| premium（增量累積器） | `tools/lib/sessionctl/premium.py` | sessionctl 套件內子模組 |
| hold | `tools/lib/sessionctl/hold.py`（入口 `tools/sessionctl.py hold`） | 同上 |
| switchexec（verdict、dispatch sidecar、推回文案、detached worker 啟動；備援判準已搬 sealhandover） | `tools/lib/sessionctl/switchexec.py` | 同上 |
| sealhandover（封存交棒完成閘；DEF-200-703，§2.20.7） | `tools/lib/sessionctl/sealhandover.py` | 同上 |
| switchfacts（既有；加 premium／hold／k1_pending／boundary_mode 讀取） | `tools/lib/sessionctl/switchfacts.py` | 同上 |
| handoff_check（五條完整性檢查） | `tools/lib/sessionctl/handoff_check.py` | 同上 |
| handoff_verify（開場差異） | `tools/lib/sessionctl/handoff_verify.py` | 同上 |
| askgate（§2.21；判準住此、hook 薄殼） | `tools/lib/sessionctl/askgate.py` | 同上 |
| 測試 | `tools/tests/test_sessionctl_<name>*.py`（`<name>`＝上列各模組） | 測試 |
| handoff_pad／handoff_cols（實作時自 `handoff_build` 抽出：scratchpad 解析；機械層第 14～17 欄與未合併分支行） | `tools/lib/sessionctl/handoff_pad.py`、`handoff_cols.py` | 同上 |
| park_diag（AS-3d 診斷；DEF-200-696 壓縮後估計常數） | `tools/lib/sessionctl/park_diag.py` | 同上 |
| 量測（邊界重放實作名＝`boundary_replay`，非原擬 `sections_switch`） | `tools/lib/wastecensus/boundary_replay.py`（`--replay-switch-boundary`、M-SW1～5）、`fgblock.py`（前景長等待與禁問量測）、`popv2.py`（母體快照 schema v2）＋既有 `sections_keep／sections_ctl／supervision／ctl_load／keep_load／supervision_load` | 既有量測套件 |
| 真機載具 | `tools/lib/realverify/cases/`（新家族 `autoswitch`，案例 `RV-AS01～`、`RV-SUP01～`） | 既有載具 |
| 規格／帳本 | 本節；`docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`；缺陷帳本 DEF-200-690、DEF-200-691 | 規格依編號制 |

compat-ci `paths`、`non_evolvable_globs`、`tools/tests` 棘輪重釘（12 道鎖與重釘儀式）、CI paths 覆蓋鎖、`tools/lib/` 新模組若被 `quota_policy`／`transcript_activity` 頂層 import 則 engine-bridge CLI 閉包三處，皆在**同一 commit** 收齊（根 CLAUDE.md〈修復不留後遺症〉）。

#### 2.20.3 已否決（續 §2.18.2 的 X39～X46；本節 X47～X51；ARCH-SW 為會話暫存檔、不入庫，**以本節摘要為準**）

- **X47 headless 摘要器自動寫主控層＋自動 spawn**：要把 10～60 萬 token 逐字稿餵給新模型，等於 F 的 20%～100%＋；摘要器不知道主控意圖，容易把沒驗過的寫成「已驗證」（違反鐵律四）；主控還在跑時產包會造成雙駕駛。只保留猝死路（主控層缺席用機械層＋逐字稿尾段，現行 ABSENT）。
- **X48 只出聲（現行 advise）**：M-C4＝0；手動 3／5；P1 出聲閂鎖一被吃掉就再也不提醒。
- **X49 壓低 autocompact 讓 harness 壓縮代替換窗**：摘要只剩 1～2 萬 token，帶不走逐字提示與機械事實（DES X-2），R2 也把多次壓縮視為品質危險訊號；HARD 仍維持在 autocompact 之前。
- **X50 固定上下文線（25 萬／40 萬／50 萬）**：掌舵者 2026-11-18 否決；不看剩餘壽命；同母體重放不比 C 好。
- **X51 PostToolUse 任意時點換**：不是邊界，可能有在飛代理與半成品。

#### 2.20.4 誠實劃界

- 重放（14 天、B=150K、F=480K、q_b=2）〔Architect 報告，一次性記憶體腳本，正式版以 `--replay-switch-boundary` 為準〕：邊界＝真人提示（下界）3 次、淨省 13,266,682（扣 q_b·F 後 10,386,682）；邊界＝任一起因回合（上界）13 次、淨省 38,357,000（25,877,000）；現行機制 0 次；真實「安全邊界」介於兩欄之間。F 是上界（含真實工作，偏向不換）；q_b 是治理值、品質面模型量不到；這是加權單位推估，不是帳單。
- **再開 2026-11-18 D-1③（不設軟線）**：WHY——D-1 的論據「25 萬換手想省的讀取溢價只占 0.2%」是在 R1 截斷下量的，R1 退役（§2.19）後實測 49.6%；C 列回應掌舵者當時的關切（不看上下文大小、不在任務中途切、只在邊界切、需要上下文有 hold）；硬線、F4、keepwarm 全不變。授權：掌舵者 2026-11-25 詢問類別規則下主控代決（不屬必問類別）；**掌舵者可隨時以 T1 推翻**。與 Control_Handover「刻意不做：軟線／便宜線／階段邊界大就換」及裁 3（hook 不代 finalize／spawn）的關係：C 列不是「大就換」而是「已多付夠了才換」；hook **仍不寫主控層**（TH-1 理由「hook 沒有 LLM」續成立），新增的只是「模型封存後由 hook 執行 spawn」——先例是 UserPromptSubmit 轉送早已在 hook 內 spawn。〔2026-12-06 DEF-200-703 補一句：此範圍由「C 到期 dispatch」擴到「任何有效封存」，hook 仍不寫主控層、不代 finalize；見 §2.20.7。〕
- 未查證：PreToolUse payload 有無 `background_tasks`（本設計 PreToolUse 改用 `roster.running`，不依賴）；detached 子行程在 Stop hook 結束後是否穩定存活、harness 會否回收（E2E-AS-05 要實測）；harness 是否另有環境變數暴露 scratchpad 路徑；真實安全邊界分佈；`ackevents.summary` 逐行內容；E2E token 實耗；814608d1 那次 spawn 是否其實由 park 流程引起。
- **park 13:12 FRESH 路由印「上下文量不到（-r 需要讀得到逐字稿）ctx=0」是否同一成因**：**不確定，傾向「不是同一成因」**。scratchpad 失明是 `handoff_build._pad_files` 的目錄 glob；該字樣由 `park._fire_route`（`held is None or held <= 0`）印出，`held` 來自 `park_cli._fire_route` 的 `roster._scan(transcript).get("ctx_tokens")`，`ctx=0` 有兩個候選成因：①§2.18.6 D-1 的壓縮後尚無新 usage ⇒ `ctx_tokens=0`；②`_find_transcript(sid)` 回 `None` 或非檔案（逐字稿解析路徑問題，可能與新版 harness 目錄型態有關，待查）。處置：列入 AS-3（子項 AS-3d）診斷範圍——`park_cli._fire_route` 在 `held` 量不到時於 `park_route` 痕跡加記 transcript 路徑、`is_file()`、是否壓縮後態，先診斷再決定是否另立缺陷；不先猜修。〔就地註記 2026-12-05：AS-3d 診斷證實 sid 9d9d3c66 是候選①（最後 `compact_boundary` 之後無帶 usage 記錄，`ctx_tokens=0`＝DEF-200-611 的「小」，被 `held<=0` 誤歸量不到）；另立 DEF-200-696 修復——壓縮後態量測值取 `park_diag.POST_COMPACT_CTX_ESTIMATE` 交 F4 判成本，逐字稿讀不到／無 usage 且無壓縮邊界仍 FRESH 並記三欄。〕
- 真互動開窗畫面（E2E-AS-15）仍待掌舵者目視〔OI-20261206-001，V-AS1〕；備援＝headless 替身驗新 session 前三動作。
- 載具限制（2026-12-06 RealVerify 實測）：`claude -p` 的 user 記錄**沒有 `origin` 欄**（互動視窗才有），故以 `origin.kind=human` 為判準的「真人提示」在 headless 逐字稿恆為空——要在 `-p` 載具上驗「下一則真人提示後 hold 失效」之類的路徑，只能於沙盒自己的逐字稿補一筆帶 `origin.kind=human` 的 user 記錄；產品碼不改（互動視窗的記錄形態才是真實母體）。

#### 2.20.5 指標、基線與撤回門檻（觀察期 14 天；入口 `python tools/probe/waste_census.py --switch-metrics --supervision-metrics --since-days 14`；基線〔Architect 報告〕）

| 指標 | 現值 | 目標 |
|---|---|---|
| M-S2 手貼接續 | 3／14＝21.4% | ≤ 5% |
| M-C2′ 機器交接開場第一小時讀**舊**資料（排除本包、本包 sidecar、dispatch sidecar） | 舊口徑中位 2.5（含必讀） | 中位 ≤ 1 |
| M-SW3 機械觸發占比（C／H／轉送／park／stop_fallback ÷ 全部 spawn） | 2／5 | ≥ 80% |
| M-SW1 C 到期後 30 分內換手（扣 hold、在飛代理件數） | 無資料 | ≥ 80% |
| M-SW2 到期後到換手前多付溢價中位 | 無資料 | ≤ 0.5·R |
| M-SW4 雙駕駛（spawn 後舊 sid 出現非唯讀工具呼叫） | — | 0 |
| M-SW5 自動換手後新 session 第一小時讀舊逐字稿／10 分內用 `留：` | — | 中位 0／≤ 10% |
| 完整性：ack 時包仍缺〈提示對帳〉列 | — | 0 |

M-K5a／M-K5b 口徑登記（2026-12-06 QA P3-9）：M-K5a＝主控 keepwarm，反事實＝ping 鏈（相鄰保溫回合間隔 < `IDLE_MIN_MIN`）在快取壽命內接到回來所避免的重寫單位（`sections_keep._chain_avoided`，依 D7 推導，規格原未逐字定義）；M-K5b＝子代理 waitfor，反事實＝S2 公式（現有長等待重寫單位減分段等待成本）；a＋b＝舊 M-K5（有測試鎖）。金標 M-K5a 4,430,413／M-K5b 34,548,803（797 次）與 Architect 6,165,792／37,260,434（826 次）之差＝取樣窗口與時點不同，口徑一致。

撤回門檻（再開症狀）：M-S2 > 5%；C 到期後 30 分內未換手（扣 hold、在飛代理）者 > 20%；任一雙駕駛；自動換手後新 session 第一小時讀舊逐字稿中位 > 0 ⇒ 模式降 `notify`（`AUTOSDD_SWITCH_BOUNDARY_MODE`）並重評 q_b。

#### 2.20.6 實作序與工作包（鎖持有面；序列依主控代決；代理分支一律走 `python tools/autopilot.py merge --branch <分支>`；Developer 任務書必列七道合入前守門）

| 序 | WP | 要動的檔 | 鎖持有面（常數／史料／消費端） | 守衛面 |
|---|---|---|---|---|
| ① | **WP-SUP-M**（§2.21 D3 量測）∥ **AS-0a**（D7 口徑修正） | `tools/lib/wastecensus/{supervision,sections_ctl,ctl_load,supervision_load,sections_keep,keep_load}.py`（＋必要時新 `fgblock.py`）、對應 `tools/tests/` 量測測試、`tools/probe/waste_census.py` 說明行 | 常數＝各 sections 模組；史料＝ADR §2.18.4、TCS-SessionSwitch／TCS-Control（M-C2 定義）；消費端＝`--supervision-metrics`／`--switch-metrics` 輸出、`test_waste_census_*`。兩包檔案有交集（`ctl_load`／`supervision`），同一 Developer 串行做或先切檔再派（鐵律七） | 否 |
| ② | **AS-0b**（邊界重放、M-SW1～5）＋ **AS-1**（決策核心：`premium.py`、`costmodel.boundary_due()`、`switchplan` C 列＋`Inputs` 四欄、`switchfacts`、`controlfacts.plan`、`hold.py`＋`tools/sessionctl.py hold`、ENV_SPEC 三鍵〔值域與方向鎖見 TCS §1.1.2〕、`.env.example` 重生） | AS-1：`tools/lib/sessionctl/{premium,hold,costmodel,switchplan,switchfacts,controlfacts}.py`、`tools/lib/quota_policy_env.py`、`tools/sessionctl.py`；AS-0b：`tools/lib/wastecensus/{boundary_replay,popv2,keep_load,report}.py`（實作名；原擬 `sections_switch`）（含快照 schema v2 與 `--population` 接線）、凍結 fixture `tools/tests/fixtures/autoswitch/*`（本機傾印一次後入庫） | 常數＝`quota_policy_env.ENV_SPEC`（出廠值）＋`costmodel`（B/3）；史料＝本節、PRD v2.1.32；消費端＝`switchplan.decide`、AS-2 全部、`boundary_replay` 重放。**AS-1 先、AS-0b 後**（AS-0b 消費 `decide`，REQ-CTL-42）；`switchplan` 常數集合鎖 AT-CTL-48 不動 | AS-1 是（`sessionctl/**`；`quota_policy_env` 與 `quota_policy` 同族比照處理） |
| ③ | **WP-SUP-G**（§2.21 D1／D2：askgate、hook、matcher） | `tools/lib/sessionctl/askgate.py`（新）、`.claude/hooks/sessionctl_guard.py`、`.claude/settings.json`、`.claude/hooks/check_pending_handoff.py`、`tools/tests/test_sessionctl_askgate.py`＋既有 check_pending_handoff 測試、根 `CLAUDE.md`（機械守衛總表兩列＋〈收尾常態規則〉補一句）、`tools/tests/test_doc_loc_baseline_freshness_r60.py`（hook 宣稱鎖） | 常數＝無新常數（痕跡事件名 `askgate_block`）；史料＝本 ADR §2.18、TCS-SessionCtl；消費端＝兩支 hook、E2E-SUP-01～03。**`.claude/**` 由主控親套**（acceptEdits 流程，見根 CLAUDE.md〈權限姿態〉）；與 AS-2 共用 `sessionctl_guard.py`／`settings.json` ⇒ **必須先於 AS-2、不得並行** | **是** |
| ④ | **AS-2**（執行面：`switchexec.py`、`converge`、`seal.stop_verdict`、`forward`、`keepwarm`、`handoff.spawn --origin`、`sessionctl_guard.py` Stop 分支在 `stop_hook_active` 短路之前呼叫備援） | `tools/lib/sessionctl/{switchexec,converge,seal,forward,keepwarm,handoff}.py`、`.claude/hooks/sessionctl_guard.py`、`tools/tests/test_sessionctl_hooks.py` 等 | 常數＝AS-1；史料＝本節、根 CLAUDE.md 機械守衛總表；消費端＝hook 三事件、RealVerify。與 WP-SUP-G 重疊檔：`sessionctl_guard.py`、`converge.py`（`stop_verdict` 合成）、`seal.py`（`agents_running`）、`supervise.py`、`roster.py` | **是**（主控親套） |
| ⑤ | **AS-3**（交接完整性）＋ **AS-4**（開場重驗與 ack） | AS-3：`tools/lib/sessionctl/{handoff_build,handoff_check,handoff,seal,promptchain}.py`（**含子項 AS-3a 機械層 14～17 欄、AS-3b〈提示對帳〉＋`handoff_check`、AS-3c scratchpad 改讀逐字稿 `environment` 附件〔新舊佈局皆可〕、AS-3d park ctx=0 診斷，見 §2.20.4**）；AS-4：`handoff_verify.py`、`handoff.py`、`ackhook.py`、`tools/lib/sentinel_lifecycle.py`（公告呼叫點，如需改簽章） | 常數＝`MECH_HEADINGS`（只附加）／`SECTIONS`；史料＝TCS-SessionCtl AT-SC-34、TCS-Control 第 12／13 欄、§8（ackevents）；消費端＝`seal._transcript_of`（第 11 欄 regex）、`promptchain`、`agentbrief`、M-C2、SessionStart 公告、`--ack`。`seal.py` 掛點一行排在 AS-2 之後（本序已保證）；AS-4 在 AS-3 之後 | 是 |
| ⑥ | **AS-5** 文件收尾（單人窗口） | 根 `CLAUDE.md`〈換 session 的 SOP〉「何時該換」加第三種、〈機械守衛總表〉sessionctl_guard 列、現查速查表（hold、replay）；`docs/02_architecture/Root_Layout_and_Module_Placement.md` 模組登記；RealVerify `cases.json` 新家族；`tools/tests` 棘輪重釘；PRD 結案格依證據更新 | 史料面全部；淨減法與守衛線重釘只准收尾單人窗口（鐵律七） | 部分（CLAUDE.md） |
| ⑦（增列） | **AS-6／WP-SUP-QA**：獨立審查（規格與實作）＋E2E-AS-01～21、E2E-SUP-01～08 真跑入帳 | `tools/lib/realverify/`、`docs/06_quality/RealVerify_Result_Ledger.md` | 讀守衛面、不寫 | 否 |

AS-0a ∥ WP-SUP-M 與 AS-3 的 `handoff_build`／`handoff_check` 部分理論上可並行，但本序依主控代決串行，以守「修復棒串行」（鐵律七檢查表第 2 條）；`.claude/**` 改動一律主控親套，子代理成品 staged 到 scratchpad 交主控。

修訂紀錄（2026-12-06，AutoSwitch 審查修補）：§2.20.6 序②消費端欄 `sections_switch` 更正為實作名 `boundary_replay`；§2.20.5 補登 M-K5a／b 反事實口徑；§2.20.4 補載具限制（`claude -p` user 記錄無 `origin` 欄）。

修訂紀錄（2026-12-06，DEF-200-703）：D3③ 與 §2.20.4 就地註記指向新 §2.20.7；§2.20.2 落點表加 sealhandover。

#### 2.20.7 封存交棒完成閘（2026-12-06；缺陷 DEF-200-703；上游＝PRD v2.1 修訂表 v2.1.34；驗收＝TCS-AutoSwitch REQ-AS-16／17、E2E-AS-22～31）

- **立案與暴露證據（守衛面准入）**：掌舵者原話（2026-12-06 20:59，sid 75c537aa 轉送）「你為何已經停住, 請紀錄BUG, 徹底解決!派出Architect / SA / SD / QA 四方專家…請確認以上功能都已經完備！」非構造性逐字稿：`75c537aa-b413-491b-87eb-44a998fdaf65.jsonl` 10:03:15Z～10:03:58Z（UTC）；到期標記 `<trace>/switch/<sid>.switch_due` 內容 `{"origin": "stop", "at": "2026-12-06T17:39:01…"}`（無 `package` 欄）。事實：C 列 17:39 於 Stop 判 SWITCH_NOW（origin=stop）；主控 18:03 依推回文字 `--finalize` 通過（`.sealed` 存在）、TaskStop watch、結束回合；Stop 備援 `_fallback` 在「origin 非 dispatch 或無 package」時**直接 return PASS、不留任何痕跡**（歷史上備援從未觸發）；無背景任務、無 park、無 spawn ⇒ 舊視窗閒置到 20:59 掌舵者打字才被轉送接走（上下文 34.4 萬、快取已冷）。
- **成因（結構，不是提示詞）**：規格三方假設不一致——推回文案（`switchexec._push_text`）承諾「hook 會代為開新視窗」、`keepwarm_skip` 在「封存且 C 到期」時讓保溫停掛（前提：備援會 spawn）、REQ-AS-07 卻只對 dispatch 起點 spawn；「備援只認 dispatch」在 ADR／TCS／程式註解皆無 WHY（推論：dispatch 標記帶 package 欄、延續裁3「hook 不代主控 spawn」的保守立場、交給轉送兜底——文件未載，列為推論）。次要漏網：`midwork` 把「已封存」「handoff --finalize」當合法換手標記，但封存本身不產生任何叫醒源（只有 spawn、park、park --done 才是）。
- **D1 判準單一家＝新模組 `sealhandover.py`（封存交棒完成閘）**：`assess`（純函式、不寫檔）回 none／skip／push／spawn。none＝範圍外（無人窗口、沒有 `.sealed`、讀不到 sid／逐字稿；**不留痕**；2026-12-06 QA 修補：總開關模式與 C 模式**不再是範圍判準**，見 D7）；其餘每一支必留痕 `switch_exec point=stop_fallback outcome=skip｜push｜spawned｜launch_failed` ＋原因代號。判序：已交棒 → 封存無效（`not_sealed:<狀態>`）→ 封存後有真人提示（`human_after_seal`，人在窗前不搶著換窗）→ 背景任務（`bg_tasks`／`no_tasks_field`）→ park 憑證（`park_armed`／`park_done`）→ K=1（`k1_pending`）→ hold → 額度牆 W 列（`quota:<reason>`；以 `switchplan` 決策 reason 前綴集合判，不重比門檻）→ 嘗試上限（`attempts_exhausted`，以痕跡計數取代到期標記的 `attempts` 欄；QA2 P3-1：推回一次指路手動 spawn，不得只告警）→ 總開關模式非 auto（`mode_notify`／`mode_off`，推回一次）→ 平台非 Windows（`platform`）→ spawn 前置（`preflight`）→ spawn（後四步＝`launch_gate`，與 `keepwarm_skip` 共用）。**起點（C／硬線／R2／手動 finalize）不再限制**；`switch_due` 的 origin 只進痕跡（M-SW3）。
- **D2 「沒有自主工作、只是等掌舵者」改由 `park --done --why` 明示**（機械可見；`park.credential_ok` 早已認 DONE）。理由：不在 `--finalize` 加 `--wait-human` 旗標——要改 `.sealed` 格式，`control.sealed_effective`、`seal._stamp`、`is_sealed` 三個讀者連動，而 `park --done` 零格式變更。文案同步：硬線封存閘 `seal._seal_text`、C 推回 `switchexec._push_text`／`_block`、預封存 `preseal_text` 一律寫「封存後結束回合 ⇒ hook 代為開新視窗；只等掌舵者、沒有自主工作 ⇒ `park --done --why`」。
- **D3 notify 不開窗（主控代決；掌舵者可隨時以 T1 推翻；2026-12-06 QA 後判準改掛總開關，見 D7）**：總開關 `AUTOSDD_SESSION_SWITCH_MODE=notify`（非 Windows 亦同，鐵律三）＝只出聲不開窗，是使用者主動選的退出口；此時第一次 Stop 推回並指路手動 `handoff --spawn <包>` 或 `park --done`，其後 Stop 只留痕跳過（`mode_notify`／`platform`）。REQ-AS-10 的「notify 不 spawn」不變，只註記為「C 列本身不觸發 spawn；封存後的交棒完成另見 REQ-AS-16」。無人窗口範圍外。**替代案（已否決）**：notify 下照樣 spawn——違反 CLAUDE.md 明文「notify＝只出聲不開窗」。
- **D4 spawn 流程**：先寫 `session_switch_spawning` 意圖（含 attempt，`seal.handed_over` 於 `SPAWN_INTENT_TTL_SEC` 內即判已交棒，轉送走「已交棒」分支、不重複開窗）→ `switchexec.launch_worker`（detached、CREATE_NO_WINDOW）→ 成功清 `switch_due`；啟動失敗寫同 attempt 失敗列＋桌面告警；worker 結束 rc≠0 時 `switchexec.on_worker_result` 呼叫 `sealhandover.worker_failed` 補同 attempt 失敗列（意圖立即失效，不必等 90 秒 TTL）。前置不過（非 Windows、工作樹髒無 wip 標籤、notify）時：非 active 的 Stop 經 `converge.stop_verdict` 推回一次並列缺項與修法、active 的 Stop 跳過並留痕告警。
- **D5 互斥（避免雙駕駛）**：這次 Stop 決定 spawn ⇒ `sessionctl_guard.py` 只出 `systemMessage`、略過 `converge.stop_verdict` 的全部推回；`check_pending_handoff.py` 的已交棒豁免擴為 `seal.handed_over(sid) is not None or sealhandover.will_launch(payload)`（Stop hooks 並行，看不到 guard 是否已寫意圖，兩邊用同一純謂詞）。同一 hook 行程內 `execute` 與 `stop_push`／`will_launch` 沿用同一判決（git status 與額度讀取只付一次，Stop timeout 15 秒）。**`.claude/hooks/**` 兩支由主控親套。**
- **D6 midwork**：`HANDOFF_EXIT_RE` 移出「已封存」「handoff --finalize」；封存後的真實狀態改由 D5 的狀態判準豁免。真語料當回合量測：87 檔 179 回合，被詞表豁免的 37 回合中只靠封存類字樣豁免者 12，拿掉後新增措辭命中 0（無假紅）；本步本身抓不到 75c537aa（末句含「新視窗」被他人負責排除），主修是 D1。
- **D7 QA 修補（2026-12-06，主控裁決；DEF-200-703 修補段）**：①**封存交棒完成閘與 `AUTOSDD_SWITCH_BOUNDARY_MODE` 脫鉤**——邊界模式只管 C 列要不要觸發換手；封存不論來自 C／HARD／R2／手動 finalize，有效封存即交棒（`off`／`notify` 的邊界模式下一樣 spawn）。只有總開關 `AUTOSDD_SESSION_SWITCH_MODE` 為 notify／off 才不開窗，且**一律 Stop 推回一次**指路手動 `handoff --spawn <包>`／`park --done --why`，**不得無聲**（WHY：off／notify 下無聲＝75c537aa 同型閒置復發；QA P2-1）。所有「hook 會代為開新視窗」文案（`seal._seal_text`、`switchexec._block`／`_push_text`／`preseal_text`）依 `switch.opens_window(env)`（總開關 auto ∧ Windows）分流，只在真會開窗時才這麼說。②`switchexec.keepwarm_skip` 只在 `sealhandover.launch_gate` 為 ok（＝本次真會 spawn 的靜態半邊：模式／平台／前置／attempts）時才停掛保溫；推回／notify／非 Windows／attempts 用盡 ⇒ 保溫照掛（QA P2-2：否則封存後既無叫醒源又停保溫，快取冷掉）。③`_recall` 記憶化：`now=None` 不算真縫（converge 即此形態，舊碼永遠 miss、一次 Stop 付兩次 git status）；`_human_after` 單筆壞時戳只略過該筆。④RV-AS22～31 真 worker 沙盒案例仍待後續棒，登 OI 追蹤（未入帳＝未結）。（改 `.sealed` 格式、三讀者連動）；②HARD 起點另設 due 標記（兩套起點、兩套判準，正是成因）；③只改文案（承諾與實作仍可再次分歧）；④總開關 notify 下照樣 spawn（見 D3）。
- **誠實劃界**：worker 啟動後失敗（F6）只剩轉送兜底與桌面告警，嘗試上限 2 次；非 Windows 沒有自動開窗載具（S-14 同一劃界，只推回指路，真機目視登記 OI）；主控忘了 `park --done` 的代價是多付一次新 session 啟動（有界），反過來「閒置不續工」的代價無界；真互動畫面與真 detached worker 的沙盒載具案例（RV-AS22～31）待後續棒入帳。

### 2.21 背景代理在飛時禁止 AskUserQuestion、收尾守衛改推代決，並修正監督量測口徑（2026-12-05；規格階段，未實作；缺陷 DEF-200-690）

> 方案來源＝Architect 報告 ARCH-SUP（會話暫存檔，數字標〔Architect 報告〕）；驗收契約＝`docs/03_testing/contracts/TCS-AutoSwitch-20261205.md`（REQ-SUP-01～06、E2E-SUP-01～08）；上游需求＝PRD v2.1 修訂表 v2.1.32 列。

#### 2.21.0 立案與暴露證據（守衛面准入：非構造性逐字稿實際發生）

- **掌舵者原話**：「有背景Subagent執行, 沒有主Agent去掌控Subagent! 這是嚴重問題」（2026-11-28 立案、至 2026-12-05 重貼）。
- **根因重估**〔Architect 報告〕：M-W1 修正版 111 筆／41.7 h 量的不是「子代理沒人管」——107 筆／36.7 h 是背景 shell 事件，子代理口徑只有 4 筆／5.0 h，且 4 筆全是量測假象（額度牆 2、使用者中斷 1、憑證不可見 1）；M-W1 定義下近 14 天真缺口＝0。**真缺口在 M-W1 量不到之處：主控被前景工具卡住**。sid `4a45bc75-afdb-4e86-82de-be508230e99b`，2026-11-20 10:47:40 `check_pending_handoff` 推回「本回合沒有用 AskUserQuestion」→ 10:47:47 主控呼叫 AskUserQuestion → 17:46:40 掌舵者中斷，**418.9 分鐘**；期間 3 支背景代理交卷（10:49:40、10:58:49、11:02:52）與 watch 結束（11:32:54）等 **12 則通知全進佇列叫不醒主控**；醒來冷重寫 313,174 token。14 天 `check_pending_handoff` 推回 7 次，其中 5 次當下有子代理在飛。M-W2 重複計數：10 次／3,489,085 tok 實為 4 次喚醒，去重後 4 次／1,610,041 tok。
- **根因**＝兩個機制互相打架：收尾規則要求「同回合 AskUserQuestion」，而 AskUserQuestion 阻塞主控、讓 watch 這個唯一叫醒源失效。

#### 2.21.1 決策

- **D1 AskUserQuestion 閘（WP-SUP-G；碰守衛面）**：新判準 `tools/lib/sessionctl/askgate.py`：`inflight_agents(payload, sid)`＝payload `background_tasks` 內 running 的 subagent，payload 無此欄退 `roster.running(sid)`（純讀檔），任何例外 ⇒ 空清單（fail-open）；`pretool_verdict(payload, env)`：工具＝AskUserQuestion ∧ 主控本人（無 `agent_id`）∧ 非 `AUTOSDD_UNATTENDED` ∧ `switch_mode=="auto"` ∧ 在飛代理 ≥1 ⇒ rc 2，訊息：「有 N 支背景代理在飛：AskUserQuestion 會讓你停在等人，交卷與 watch 叫醒全部排隊（2026-11-20 4a45bc75 實例 7 小時）。①能代決就代決並把 WHY 寫進帳本／commit；②真屬只能由人決定的兩類（不可復原毀壞、非訂閱且 >50 美元）⇒ 先 TaskStop 在飛代理或等它們交卷（watch 會叫醒你）再問；K=1 須掌舵者親打者照舊寫在回覆。」寫痕跡 `askgate_block`。`.claude/hooks/sessionctl_guard.py` PreToolUse 加一分支（約 5 行薄殼）；`.claude/settings.json` 該 PreToolUse matcher（Architect 報告座標＝第 137 行，現查）加 `|AskUserQuestion`。
- **D2 `check_pending_handoff` 改推代決**：決定分支用同一個 `askgate.inflight_agents`：判出在飛代理時推回文字改為「代決（WHY 入帳）；真屬兩類人決 ⇒ 先停代理或等交卷再問」，不含「AskUserQuestion」字樣；仍推回一次、第二次放行，行為不變。兩處**同一 commit**（避免兩支守衛給出互相矛盾的指令）。根 CLAUDE.md〈收尾常態規則〉補一句「代理在飛時不得 AskUserQuestion」；ADR §2.18 就地註記。
- **D3 量測口徑修正（WP-SUP-M；不碰守衛面）**：①首行改印 M-W1a（子代理口徑）；背景 shell 另起一行 M-W1b（非子代理，參考）；②M-W1a 剔除回合由 synthetic 額度訊息或使用者中斷結束者（Stop hook 不跑），另列計數；③憑證加一種：逐字稿證實在跑的 watch shell（背景 tool_use 指令符合 `roster.WATCH_CMD_RE`，到完成通知／TaskStop 為止；完成通知要同時讀 `queue-operation enqueue` 與 `attachment queued_command`，只讀 user 記錄會漏約九成〔Architect 報告：154 支代理中 141 支完成通知只在佇列記錄〕）；④新 M-W5 前景阻塞（只讀逐字稿；基線 1 筆 418.9 分）；⑤新 M-W6 轉場；⑥M-W2 去重。可證偽目標（14 天母體重放）：M-W1a >30 分＝0、M-W1b＝107 筆／36.7 h、M-W2＝4／1,610,041、M-W5＝1／418.9 分（修前）；修後 M-W5＝0。
- **D4 WP-SUP-W 登記 P4、不實作**：子代理「在等自己背景工作」時 payload 不列為 running，監督閘看不到（6 筆／2.04 h，皆有 watch 在跑 ⇒ 無看管 0 次）；依〈守衛面准入〉登記 `docs/06_quality/FiveQuestion_Audit_Protocol/` 證據檔〈理論洞清單〉（P4），待 M-W1a 出現第一筆「S-W 且無 watch」再立修。額度牆／使用者中斷時 Stop hook 不跑：只做量測剔除、登記 P4。轉場被停代理的重派義務：字樣已於 2026-11-28 `2d689642`（REQ-CTL-55）修好，不加新守衛。

#### 2.21.2 誠實劃界

- 未查證：PreToolUse payload 是否帶 `background_tasks`（故退路用 roster 讀檔，讀不到放行）；harness 是否對 AskUserQuestion 觸發 PreToolUse；print 模式是否提供 AskUserQuestion（E2E-SUP-02 不可達時的備援見 TCS）；「在等自己背景工作」子代理的 payload status 實際值；406454ea 11-26 01:07:12 Stop 為何沒出聲。
- 誤擋風險：14 天 AskUserQuestion 4 次中只會擋到這 1 次；主控有三條合法出路不會卡死。
- 與 §2.20 重疊檔（`sessionctl_guard.py`、`settings.json`、`converge.py`、`seal.py`、`supervise.py`、`roster.py`、根 CLAUDE.md、本 ADR、PRD、TCS）⇒ WP-SUP-G 先於 AS-2、串行（見 §2.20.6）。實作序見 §2.20.6 的 ①③。
- 立案缺陷：DEF-200-690（本節）、DEF-200-691（§2.20）。
- 真機：E2E-SUP-01～08 結果入 `RealVerify_Result_Ledger.md`，未入帳＝未結。

#### 2.20／2.21 對既有章節的修正（就地註記指向本節）

§2.13.2 D2、§2.18.1、§2.19.1 D1 已各加「v2.1.32 起另見 §2.20／§2.21」註記；原決策文字保留作史料。

### 2.22 工作推進 × 保溫：第七類停「自認完成、積壓在、額度足」（2026-12-07；缺陷 DEF-200-706；上游＝PRD v2.1 修訂表 v2.1.36、§4.5.13）

> 方案來源＝Architect／SD 報告 ARCH-IW（會話暫存檔，座標以本節為準）；驗收契約＝`docs/03_testing/contracts/TCS-WorkProgress-20261119.md` r6（REQ-WP-113～120、E2E-WP-74～81）。本節只記**第七類停判準與接線**（`tools/lib/sessionctl/idlework.py`）；OIR 的 `work` 類與 `backlog` 取數屬 openitems 套件，見 WorkProgress_Axis_Design r6。

#### 2.22.0 立案與暴露證據（守衛面准入：掌舵者真機回報＋非構造性逐字稿實際發生）

- **掌舵者原話**（2026-12-07 10:3x）：「請問目前是否還有再進行任務, 若沒有就是嚴重BUG, 請進行檢討, 為何到現在還還會出現這樣的情形, AutoClaude沒有作用, 請落實完全自動化機制…」。
- **逐字稿**：sid `8636385a-a6eb-4e2f-a230-3cad8f3f1cfb`。04:46 收尾列出「還沒結的」四項、額度判決 CONTINUE（seven_day 12%）→ Stop 只有保溫閘推回 → 其後 7 次 `KEEPWARM_VERDICT=ping`（k=1..7）閒置約 6 小時 → 10:34 掌舵者發現。
- **根因**：完成閘只看 `undriven`、`human`／`listed` 一律算有驅動器；保溫閘只量快取成本、不讀任何工作來源；`ping` 處置字面把「叫醒」規格成保快取。三者合起來，「主控自認做完」與「真的沒事做」在機械面上無法區分。

#### 2.22.1 決策

- **D1 權威＝OIR `work` 類**：積壓清單以參數注入 `idlework`（sessionctl 不 import openitems，Root_Layout）；hook 組合層讀 `openitems.backlog.load`，叫醒端（keepwarm／watch／`park --done`）走子行程 `python tools/openitems.py backlog --json`（逾時 30 s，同 `oi_kick` 先例；非真環境不外呼）。讀不到一律不判（fail-open）。
- **D2 合成次序**：`converge.stop_verdict` 無在飛代理側＝封存→hand→bound→quota→gate→**第七類停（`idlework.stop_verdict`）**→保溫；第七類停成立時**取代**保溫閘那一則（兩者同現時只出第七類停，不得讓保溫閘再把閒置合法化）。完成閘本回合已推（`yield_oi`）時讓路，避免兩份清單。
- **D3 判準（`idlework.judge`，純函式）**：非無人窗口 ∧ 模式 auto ∧ 未交棒 ∧ 無在飛代理（payload 帶時）∧ 上下文未達硬線 ∧ 無「掌舵者明示停」∧ 判決非 degraded 且 `action==CONTINUE` ∧ 可做積壓 ≥ 1 ∧ 未達推回上限。看狀態不看措辭。
- **D4 keepwarm／watch 叫醒**：到保溫點先 `wake_verdict`；成立 ⇒ `KEEPWARM_VERDICT=work n=<N> top=<id>`（watch 為 `WATCH_VERDICT=work`），rc 0、不計保溫帳、不重掛；處置字面＝claim 第一項並做、不可做者 snooze／convert、全部處置完才重掛。`ping` 仍「不做任何判斷」——因為程式已先判過（AT-WP-34 字面保留，附註已判）。無在飛代理才升格（watch 有在飛代理時照舊）。
- **D5 合法的停**：積壓全屬人決／阻塞（`actionable` 為空，snooze 未到期不算）；額度不許（判決非 CONTINUE 或 `unmeasured`）；掌舵者明示停＝有效的 `park --done` 標記帶 `human_stop` 且晚於最後一則真人提示；上下文達硬線／C 到期（先交棒，新 session 由 OIR 接）。`park --done` 在有可做積壓時**必帶** `--human-stop "<sid> L<行>"`，否則 rc 4 並列積壓項（自述收工不算）。
- **D6 防迴圈**：每回合至多一次（`stop_hook_active`）；同項 `ITEM_CAP`＝3、整 session `SESSION_CAP`＝10（只准下修）；真人提示歸零（沿用 `kw_ledger.human_mark`）；帳寫不進去視為已達上限（失效往少推走）；達上限落痕跡 `idlework_ignored`（量測用）。
- **D7 無人窗口全程 no-op**：不可 commit（DES D-9；掌舵者 2026-12-30 裁決 A7 不准，PRD v2.1.65）；互動視窗關閉後，積壓等下一個互動 session（SessionStart 簡報＋第一次 Stop）。
- **D8 在飛背景 shell 也算在飛（OI-20261208-007，2026-12-08）**：暴露證據＝sid ad3c5c9d 02:12 掛著 `runlong … autopilot merge` 與 310 秒叫醒計時兩支 running shell（結束時 harness 會叫醒主控），Stop 閘仍推回＝假紅。D3 的「無在飛代理」改為「無在飛代理 ∧ 無 running 背景 shell」；判準單一家＝`idlework.shells_running`（payload `background_tasks` 內 `type==shell` ∧ running ∧ 非 `roster.is_supervision_shell`；欄位缺席＝不判）。**依設計掛著的 `sessionctl watch`／`keepwarm` shell 不算**：keepwarm 本來就是第七類停之後才要掛的東西、其到點叫醒就是閒置本身（算在飛會讓它豁免第七類停、重演 8636385a 事故）；watch 在無代理時只是監督，皆不會帶工作回來。鎖＝`tools/tests/test_sessionctl_idlework_shells.py`（真 hook 子行程＋沙盒 OIR／額度，含負控）。

#### 2.22.2 已否決

- 擴大 midwork／HANDOFF_RE 詞表收「還沒結的」「請你」（靠猜散文，「請你」已有真實面假紅）；直接解析交接包〈未完成〉當權威（無完成狀態、以指標跨棒傳遞）；ping 醒來「自己判斷要不要做」（叫模型做路由，違 Rule 5）；日曆式「每 N 分鐘查積壓」（PRD §16.5 禁日曆觸發，本設計掛在既有事件上）。

#### 2.22.3 誠實劃界

- 真機未驗：真 hook 行程（需 Dev-A 的 `backlog.load` 合入後以沙盒 OIR 重放）、`work` 判決後主控是否真的開工；E2E 以 RealVerify 入帳，未入帳＝未結。
- 互動畫面是否顯示推回理由沿用〔OI-20261120-010〕待掌舵者目視。

### 2.23 子代理開場精簡：專職代理 `autosdd-specialist`＋`omitClaudeMd`（2026-12-15；OI-20261210-001／003；上游＝PRD v2.1 修訂表 v2.1.42）

**問題**：內建 `general-purpose` 子代理開場就載入整份根 `CLAUDE.md`（約 11 萬位元組）＋記憶，首呼叫約 9.2 萬 token；2026-12-09 四支代理 3～16 分鐘、2026-12-15 兩支 8～11 分鐘即撞 §2.18 D1 的單支 20 萬線被停。

**決策**（主控 2026-12-15 代決 Architect）：新增單一角色代理 `.claude/agents/autosdd-specialist.md`，前置欄位 `omitClaudeMd: true`（Claude Code ≥ 2.1.271；來源 `https://code.claude.com/docs/en/sub-agents.md`），本文只帶必要規則（平台、禁令、15 萬上下文預算、品質自檢、交卷）；根 `CLAUDE.md`〈派工模型〉規定「派工一律 `subagent_type: autosdd-specialist`」。

**被否決的方案**：
- `claudeMdExcludes`：全域設定，連主控自己一併排除根 `CLAUDE.md`，主控失去全部專案規則。
- 調高 watch 門檻（20 萬以上）：治標不治本，開場固定成本不變，撞線只是延後，且快取重寫成本照付。
- 拆根 `CLAUDE.md`：同時影響主控與大量依章節字樣斷言的鎖，改動面遠大於收益。

**量測前後**（`~/.claude/projects/**/subagents/agent-*.jsonl` 近 14 天，逐支第一筆帶 usage 的 assistant 記錄，`input＋cache_creation＋cache_read`）：

| 組別 | n | 中位數 | p90 |
| :---- | :----: | :----: | :----: |
| 之前（內建／general-purpose 等） | 181 | 91572 | 92859 |
| 之後（`autosdd-specialist`，真派工） | 1 | 33532 | —（n=1） |
| RV-SA1 沙盒（含 120KB 假 CLAUDE.md）：專職 vs 內建 | 1 vs 1 | 24196 vs 78677 | 差 54481 |

「之後」組在落款當日只有 1 支真實派工，樣本不足以談分佈；之後每輪以同一量測腳本口徑續累積，不另設待辦。

**驗收**：RealVerify `RV-SA1`（`tools/lib/realverify/cases/subagent_lean_startup.py`）真跑兩支子代理比對首呼叫上下文（天花板 60000、與內建差 ≥ 15000）；定義檔與派工規則的靜態鎖＝`tools/tests/test_doc_loc_baseline_freshness_r60.py::TestAutosddSpecialistAgentLock`。

**再開症狀**：專職代理首呼叫總上下文 ≥ 6 萬（開場又變重）、`omitClaudeMd` 在新版 Claude Code 失效或更名（RV-SA1 紅）、或專職代理因缺規則重現已被禁止的行為（裸 `cd`、跑全套、寫帳本）。

> 🔴 【2026-12-17 註記】本節「被否決的方案」第二條「調高 watch 門檻（20 萬以上）：治標不治本」的前提（20 萬是成本線）經 §2.24 量測不成立；專職代理本文的「15 萬停手」與 watch「20 萬停掉」一併由 §2.24 取代。開場精簡（`omitClaudeMd`）本身不變、仍有效。

### 2.24 上下文線全面改成本判準：子代理 20 萬停掉、15 萬自停、SendMessage 15 萬、C 列讀價係數（2026-12-17；嚴重度最高；上游＝PRD v2.1 修訂表 v2.1.43 與 §4.5.15 R-4.5.15-1～7；OI-20261217-017）

> 量測原始輸出一律在 `D:\tmp\round_20261217_reports\ctx_threshold_review\`（下稱 CTR；腳本 `scan_ctx.py`／`agent_fate.py`／`analyze_ctx.py`／`replay_switch_sub.py`／`session_agents.py` 與其輸出、`wc_*.txt`＝`waste_census` 當回合輸出）。本節數字全部出自那些檔，引用前以同一指令重跑；CTR 是暫存檔，入庫的只有本節摘要。單位＝「該模型 input 單價 × token」加權；表中凡未註明者以現行程式係數（cache_read 0.1）計，註「rc=0.05」者以官方 5.5 世代價目計。

#### 2.24.0 立案與暴露證據（守衛面准入：三取一，三者皆成立）

- **掌舵者原話（2026-12-17，要求列最嚴重、盡速解決）**：「模型有1百萬, 你每次20萬就有Reset, 有時候又沒有善用100萬的優勢, 請把這個問題, 提升至最嚴重, 請盡速解決! … 請檢討context 20萬就切換Sesseion的合理性, 是否應該專注在不要讓Cache過期! … 現在變成25萬就切換, 是否變成自我閹割功能, 本末倒置!」同方向前令＝2026-11-18（§2.19.0），當時只退役了主控 R1，**子代理的同型固定線（§2.18 D1 單支上下文 20 萬）與任務書的 15 萬沒有跟著退役**——這是本案的結構成因。
- **非構造性逐字稿（今天）**：主控 sid `a830f4cc-948c-445b-b172-70b88b492a3d`，`sessionctl watch` 日誌 `C:\Users\wuwei\AppData\Local\Temp\claude\s\019303965582\scratchpad\watch1.log` 第 1～4 行：`[2026-12-17T09:33:33+08:00] budget：上下文達 200,000：a94db9e537 sonnet｜RV-QW02/09/23/33 E2E 案例實作｜202,008 token`、`WATCH_VERDICT=budget`；處置表 `watch.py:66` 字面「TaskStop（續下去每輪都更貴）＋派新代理接它的 HB」。被停代理 a94db9e537：67 次呼叫、27 分鐘、已付 1,401,618 單位（Sonnet）、task-notification `killed`；接手代理 a08787fc33（Opus）前 38 次呼叫付 513,627 單位（Opus 單價為 Sonnet 2 倍，約合 103 萬 Sonnet 單位）才把上下文重建到 102,770（CTR `session_agents.txt`）。
- **同型前例（2026-12-09，sid d7a2c6fb）**：watch 日誌 `D:\tmp\round_20261209_reports\watch_d7a2c6fb_wave1b/1c/2b/3/3b/3c.out` 共 6 次 `WATCH_VERDICT=budget`；4 支代理 201,844～220,591 被停（合計 4,994,866 單位）。其中 aed7e5b3a0「OI-011 接手」本身就是 ae49a621ee 的**接手代理**，重建背景後又長到 210,772、**再次被同一條線停掉**——換新代理不但沒省，還把重建成本付了兩次。
- **主控面**：前一棒主控 3bfd4537 在約 32 萬換手（交接包〈已代決〉末條）；`--replay-switch-boundary` 顯示現行 C 列在 14 天內 18 支主控 session 於 316,490～419,173 到期（CTR `wc_replay_boundary.txt`），與掌舵者感受到的「25 萬／30 萬就切換」一致。

#### 2.24.1 量測結果

**(a) 模型上下文窗（問題 1）**

| 項目 | 結果 | 來源 |
|---|---|---|
| 官方窗 | Opus 5.5、Sonnet 5.5、Haiku 5.5、Fable 5.2 皆 **1M**；Haiku 5.5 也是 1M（不需分開處理窗大小） | platform.claude.com `models/haiku-5-5/overview`、`models/sonnet-5-5/overview`（比較表含 Opus 5.5；2026-12-17 查） |
| 本機逐字稿最大觀測（30 天，無壓縮） | 子代理 Opus 704,337、Sonnet 628,128、Haiku 176,167（只有 20 次呼叫）；主控 Opus 816,486 | CTR `analyze_30d.md` Q1 |
| autocompact | 30 天全部 4 次都在主控、子代理 0 次：pre＝259,847／255,860（2026-11-18，閒置約 55 分的 harness 壓縮，§2.19.0 M-K2 同型）、422,998（2026-12-05 9d9d3c66，`--switch-metrics` M-K2 判為閒置壓縮）、722,268（814608d1）；流程內最小點仍以 §2.19 D1 的 881,938 為準 | CTR `analyze_30d.md`、`wc_switch_metrics.txt` |
| 讀價係數 | 官方：快取讀取＝基價 **5%**（Opus 5.5、Sonnet 5.5）、2.5%（Fable 5.x）、10%（其他）；5 分鐘寫 1.25×、1 小時寫 2×、輸出 5×；Sonnet 5.5 無長上下文加價；**Haiku 5.5 分級**：提示 >100,000 token 時所有單價 ×5 | 同上二頁 |

⇒ 子代理與主控在本機都是 1M 窗；20 萬只用到 20%。現行程式 `costmodel.W_CR`／`premium.READ_WEIGHT`／`keepwarm.W_CR`／`wastecensus/reader.W_CR`／`longwait` F2 一律寫死 0.1，對 5.5 世代**高估讀取溢價一倍**。

**(b) 每次呼叫成本依上下文分段（問題 2；14 天，子代理 235 支、主控 32 支；rc=0.05）**

| 段 | 子代理 呼叫數 | 子代理 每呼叫平均 | 主控 呼叫數 | 主控 每呼叫平均 |
|---|---|---|---|---|
| 0～10 萬 | 1,702 | 20,382（開場寫入為主） | 15 | 59,350 |
| 10～15 萬 | 3,531 | 12,274 | 684 | 19,570 |
| 15～20 萬 | 3,283 | 14,568 | 925 | 15,144 |
| 20～30 萬 | 2,310 | 18,908 | 1,809 | 18,082 |
| 30～40 萬 | 752 | 24,523 | 962 | 24,001 |
| 40～60 萬 | 73 | 26,877 | 284 | 34,155 |
| 60～85 萬 | — | — | 171 | 39,229 |

（CTR `segment_rc005_14d.md`；rc=0.1 版見 `analyze_14d.md` Q2。）20～30 萬的一次呼叫只比 15～20 萬貴 1.3 倍，而子代理**開場前幾次呼叫**每次 2 萬以上——換新代理是在重付最貴的那一段。

**(c) 子代理越過 20 萬之後（14 天／30 天）**

| 指標 | 14 天 | 30 天 |
|---|---|---|
| 峰值越過 20 萬的子代理 | 87 支：21 支被停、**其餘 66 支全部完成** | 248 支：50 支被停、其餘 195 支完成、3 支下場不明 |
| 越線後剩餘呼叫數 | 中位 24、p75 62、max 128 | 中位 33.5、p75 70、max 291 |
| 被停子代理已付單位（半成品沉沒成本上界） | 30 支／42,972,645（峰值 ≥19.5 萬者 22 支／38,148,574）＝子代理總量 15.0% | 65 支／152,006,556（≥19.5 萬者 51 支／143,801,494）＝18.7% |

（CTR `analyze_*.md` Q2b、`replay_sub_*.md`；下場＝主控逐字稿 `<task-notification>` 的 status 與 TaskStop 目標，`agent_fate.py`。）越線未被停者完成率 100%（14 天），**沒有「大上下文做不完」的證據**；被停的那些是被線停的，不是自己壞的。

**(d) 換新代理划不划算（ski-rental 重放；`replay_switch_sub.py`；接手後工作上下文 S1＝10 萬，取自今天接手代理 102,770）**

在 20 萬換新：每次呼叫省 rc·(20萬−S1)；代價 R＝接手代理重建背景。R 的實測：純開場長到 10 萬中位 148,826、長到 15 萬中位 482,940（`analyze_14d.md` Q2c）；真實接手含重新推導——今天 513,627 Opus 單位、12-09 aed7e5b3 1,280,912 且又被停。

| rc | R | 打平所需剩餘呼叫 | 14 天 87 支中換新划算 | 14 天淨省合計 |
|---|---|---|---|---|
| **0.05（官方）** | 500,000 | 100 | **4／87** | **−27,825,000**（換新反而虧） |
| 0.05 | 150,000（下界） | 30 | 37／87 | +2,625,000 |
| 0.1（現行程式） | 500,000 | 50 | 26／87 | −12,150,000 |

上表尚未計入被停代理的半成品損失（14 天 3,815 萬單位上界）與品質損失（接手代理重新推導、重讀）。**結論：子代理 20 萬固定停掉在成本上淨虧，不是省；15 萬更差**（同表 X＝15 萬：rc=0.05、R=50 萬時 0／144 划算，淨 −55,955,000）。

**(e) 主控 C 列（§2.20）在正確讀價下**（`main_c_row_rc_14d.md`；B＝150,000、R＝F·(1+q_b)＝1,440,000）

| 讀價係數 | 到期 session | 到期上下文 | 到期後剩餘呼叫中位 |
|---|---|---|---|
| 0.1（現行） | 18／32 | 中位 330,057（316,490～419,173） | 15.5 |
| **0.05（官方）** | **2／32** | 中位 468,068（399,085～537,051） | 176.5 |

另：校準 F 中位 445,881、B 中位 138,792（`wc_calibrate_switch.txt`，仍以 0.1 計，需依新係數重校）；換手 22 次中手動 20 次（M-K6）。現行 C 列在主控 33 萬上下就換，主因是係數高估一倍，**不是**成本模型本身錯。

**(f) 額度面**：同窗另有 `watch_quota_latched` 53 次、2026-12-09 那一波同時出現 `QUOTA_VERDICT=NODISPATCH`（五小時窗緊）——額度約束是真的。訂閱方案的額度計量是否與價目同比例加權快取讀取，**未查證**（官方文件只寫 API 價目）。

#### 2.24.2 決策（逐條線：現值 → 新判準）

> 原則（回應掌舵者「專注在不要讓 Cache 過期」）：**上下文大小本身永遠不是停或換的理由**；只有三種理由——①快取將冷或已冷時的成本選路（§2.19 F4、保溫，原樣保留）；②熱快取下累積多付的讀價已超過重建代價（ski-rental，總成本不超過事後最優的 2 倍）；③接近模型窗、autocompact 會毀掉上下文的**品質硬線**。額度（五小時窗／週）是獨立的一條軸，由既有額度判決管，不靠上下文線代管。

- **D1 讀價係數依模型（單一家）**：新增純函式 `costmodel.read_weight(model, ctx)`（及同家的 `write_weight`、`price_tier`），係數表照官方價目：Opus 5.5／Sonnet 5.5＝0.05、Fable 5.x／Mythos 5.x＝0.025、Haiku 5.5 提示 >100,000 時整組 ×5、其他或量不到＝0.1（保守，stderr 一次出聲「未知模型」）。所有寫死 0.1 的地方（`costmodel.W_CR`、`premium.READ_WEIGHT`、`keepwarm.W_CR`、`longwait` F2、`wastecensus/reader.W_CR`）改讀這一家；`wastecensus` 可 import `sessionctl.costmodel`（反向仍禁，裁決 A-8）。WHY：同一個係數被抄成 5 份才會一起錯；係數是價目事實，不是治理值。效果（重放）：主控 C 列到期 18→2 支、到期點中位 33 萬→47 萬；保溫上限 n*＝`floor(2c/(2·rc·c+P_fix))` 由約 9～10 升到約 19（快取保得更久，正是掌舵者主軸）。
- **D2 `AUTOSDD_WATCH_AGENT_CTX_TOKENS`＝200,000（TaskStop）→ 退役**。比照 §2.19 D1 對 R1 的退役方式：出廠值移除；有設值只出聲「已退役」、不生效、不拋（舊 `.env` 不壞）。取而代之兩件：
  - **D2a 子代理品質硬線 `AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS`＝700,000（新鍵，只准下修）**：watch 判 `budget` 事件（事件名沿用，語意改為硬線），處置「代理接近模型窗（autocompact 會丟上下文）：TaskStop＋派新代理接它最後的 WIP 提交與報告」。WHY 取 70 萬：1M 窗、主控流程內 autocompact 最小點 881,938；子代理在兩次 watch 輪詢之間實測可再長 20 萬以上（12-09 四支在線上被停時已到 201,844～220,591，30 天另有代理從 20 萬一路長到 70 萬），70 萬留約 18 萬餘裕。30 天母體 486 支子代理中峰值 ≥70 萬者 2 支（704,337、703,245）、≥60 萬者 5 支（CTR `sub_peaks_top.txt`）。
  - **D2b 子代理租金事件 `rent`（新；只叫醒、不停）**：`A_agent＝Σ_i read_weight(model_i, c_i)·max(0, c_i − S_sub)`（逐呼叫、`message.id` 去重），`A_agent ≥ R_sub·(1+q_sub)` 時 watch 結束並叫醒主控一次，同代理以 `trace_dir()/watch/<sid>.rent.json` 閂鎖（同 §2.19 D4 閂鎖寫法）。新鍵：`AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS`＝100,000（S_sub；今天接手代理 102,770）、`AUTOSDD_WATCH_AGENT_REBUILD_UNITS`＝500,000（R_sub；今天 513,627、Q2c 長到 15 萬 482,940）、`AUTOSDD_WATCH_AGENT_Q`＝1.0（q_sub＝半成品與重新推導的品質損失，治理值）。處置文字：「它已多付一次重建成本的讀價。讀它的報告／最後提交：工作已過半或可在 30 次呼叫內收尾 ⇒ 重掛 watch 讓它做完；仍在早期且可切分 ⇒ TaskStop＋拆小重派。預設是讓它做完。」WHY 不直接 TaskStop：剩餘呼叫數事前不可知，只有主控讀得到進度；而 (c) 顯示越線代理完成率 100%。以 rc=0.05 計，S_sub＝10 萬、門檻 100 萬單位約等於「在 30 萬上下再跑 100 次呼叫」，14 天母體不會觸發——這是刻意的：成本上它本來就不該觸發。
  - 事件先後改為 handed_over ＞ quota ＞ budget（硬線）＞ stall ＞ overrun ＞ **rent** ＞ resume ＞ keepwarm ＞ cap ＞ idle（額度永遠優先；rent 排在 overrun 之後，因牆鐘超時已含更強的訊號）。
- **D3 專職代理本文「到 15 萬就停手」→ 改「檢查點，不停手」**：`.claude/agents/autosdd-specialist.md` 上下文預算段改為：每跨過 15 萬、30 萬、45 萬……先把 WIP 提交到自己的分支（訊息標 wip）並把已做／未做追加到報告，然後**繼續做**；到 60 萬（低於 D2a 硬線 10 萬，留給交卷本身）才收尾交卷。仍保留省上下文的讀檔習慣（大檔 Grep 後取段、不整讀 JSONL）——那條是品質與速度規則，不是成本線（§2.23 量測：開場固定量才是大頭）。WHY：檢查點讓被停或猝死時半成品可接（解掉 (c) 的沉沒成本），又不切斷需要上下文的工作。**`.claude/**` 由主控親套。**
- **D4 主控任務書手寫「15 萬內停手」→ 刪除**：任務書不再寫上下文數字，改一句「上下文規則依專職代理本文（檢查點制）」。WHY：手寫數字是第二份真相源，正是 20 萬線退役後還會殘留的原因。記憶條目「子代理成本＝上下文×呼叫數：上限 ≤20 萬」（2026-11-28）改寫為「成本＝Σ 每呼叫讀價；換新只有在累積多付超過重建代價時才划算；見 ADR-XPLAT-004 §2.24」（主控處理）。
- **D5 `AUTOSDD_RESUME_AGENT_TOKENS`＝150,000（SendMessage 冷代理阻斷）→ 改成本判準**：`roster.resume_gate` 現況＝互動熱放行、互動冷 ≥15 萬擋（可帶 `續棒理由：` 放行）、無人窗口 ≥15 萬不論冷熱一律擋（`roster.py:357-398`）。改為先判冷熱（`cachestate`，子代理 5 分鐘）：**熱 ⇒ 一律放行，互動與無人窗口一致**（只付讀價；無人窗口擋熱代理沒有成本依據）；**冷 ⇒ `W_CC5·c > R_sub·(1+q_sub)` 才阻斷**（出廠值下約 c > 800,000；鍵語意改為「冷續棒臨界上下文」，出廠值由公式導出、env 只准下修）。WHY：冷續一支 30 萬代理要重寫 37.5 萬單位，仍低於換新代理的 50 萬重建＋品質損失。**跨 session 的舊代理一律不續**（交接包硬規則一）維持——那是「代理握有過期的工作樹狀態」的品質問題，不是成本線，本節不動。
- **D6 `AUTOSDD_SWITCH_STEADY_CTX_TOKENS`＝150,000（主控 C 列 B）→ 值不變，累積器改用 D1 係數**：B 實測中位 138,792，數值站得住；錯在 `premium.READ_WEIGHT` 寫死 0.1。F（`AUTOSDD_SWITCH_FRESH_COST_UNITS`）須以新係數重校（`--calibrate-switch` 改讀 D1 後重跑；重校前沿用 480,000）。q_b＝2.0、hold、安全邊界八條、防抖全不變。
- **D7 `AUTOSDD_SWITCH_HARD_CTX_TOKENS`＝850,000 → 不變**（低於流程內 autocompact 最小點 881,938；仍是唯一的主控大小線，屬品質硬線）。`AUTOSDD_KEEPWARM_MIN_CTX_TOKENS`＝30,000 不變。
- **D8 主控快取 1 小時、子代理 5 分鐘的差異**：只表現在 D1 的寫入係數（主控 `W_CC1`＝2.0、子代理 `W_CC5`＝1.25）與冷熱判準（`cachestate`），不另設線。實測 14 天主控寫入 100% 走 1h 層、子代理 0%（`analyze_14d.md` Q2d）。子代理長等待仍走 `runlong`／`waitfor`（§2.19 D5），F2 分段上限改讀 D1 係數。
- **D9 額度約束（問題 4）——成本判準不放寬任何額度閘**：①watch 事件先後 quota 永遠最先（D2）；②配速床、park、HALT、`NODISPATCH` 擋派工全部原樣；③單支牆鐘 `overrun`（`wall_min`）原樣，仍是失控代理的第一道閘；④ski-rental 保證每支代理多付不超過重建代價的 (1+q_sub) 倍；⑤新量測 M-CT5「額度計量權重」（見 D10）：以 `quota_burn.jsonl` 的五小時百分比增量對同窗加權單位做回歸，比較 rc＝0.05 與 0.1 兩組係數的擬合度；若訂閱額度實際以較高權重計讀取，係數表加「額度模式」欄、以量測值為準（再開條件，見 2.24.5）。
- **D10 量測（不碰守衛面）**：`waste_census --agent-rent-metrics`（新）出 M-CT1 被 budget／rent 停掉的子代理件數與已付單位、M-CT2 接手代理重建成本 R_sub 校準（同描述或任務書指向前代理 HB 者配對）、M-CT3 越線後剩餘呼叫分佈、M-CT4 rent 重放（本節 (d) 表）、M-CT5 額度權重回歸；判準住 tools/lib/wastecensus/agent_rent.py（待建，CT-0 新檔）。`reader.py` 改讀 D1 係數後，M-K1～M-K9、M-SW1～5 的金標需同 commit 重算（凍結 fixture 的期望值會動）。

#### 2.24.3 已否決

- **X52 把 20 萬調高到 40 萬／50 萬（只改數字）**：仍是大小線，不看剩餘壽命；同母體重放 X＝30 萬時 rc=0.05、R=50 萬也只有 6／27 換新划算（`replay_sub_14d.md`），一樣淨虧；掌舵者 2026-11-18 已否決固定上下文線（§2.20.3 X50）。
- **X53 watch 不設任何上下文閘、全靠牆鐘**：失去 autocompact 前的品質防線（30 天有 2 支子代理到 70 萬以上）；D2a 硬線成本為零（幾乎不觸發）而保護是真的。
- **X54 rent 到期直接 TaskStop（純 ski-rental 自動化）**：剩餘呼叫數事前不可知、進度只有主控讀得到；(c) 顯示越線未被停者 100% 完成，自動停掉的期望損失大於多付的讀價。
- **X55 只改係數、不退役 20 萬線**：20 萬線是大小線，與係數無關；係數改了它照樣在 20 萬停掉代理。
- **X56 降低開場以外的讀檔（強化讀檔預算散文）**：§2.23 已處理開場；工作中讀檔是任務需要的上下文，限制它就是掌舵者說的「自我閹割」。

#### 2.24.4 誠實劃界

- R_sub、S_sub、q_sub 是**小樣本**：R_sub 只有今天一對（513,627，接手者是 Opus、被停者是 Sonnet，跨模型）與 12-09 一對（接手者又被停，只能給下界 1,280,912）；以 M-CT2 上線 14 天後重校，未重校前出廠值是推估。
- 「越線未被停者 100% 完成」只量了**完成**，沒量完成品質（是否被 QA 退件）；品質損失係數 q_sub、q_b 是治理值。
- 訂閱額度是否照價目比例計讀取：未查證（D9 ⑤ 量測）。Haiku 分級價在 Claude Code 訂閱下如何計：未查證；Haiku 30 天只 20 次子代理呼叫，影響可忽略。
- 子代理會不會被 harness autocompact、在哪一點：30 天 0 次、未查證；D2a 70 萬以主控的 881,938 類推。
- 單位是 API 價目加權推估，不是帳單；跨模型（Opus vs Sonnet）比較需乘單價比（Opus 5.5／Sonnet 5.5＝2）。
- 本 Architect 棒自身即在 1M 窗內工作、未設停手線（任務書授權），作為本決策的 dogfooding 樣本之一。

#### 2.24.5 指標、撤回門檻（觀察期 14 天；入口 `python tools/probe/waste_census.py --agent-rent-metrics --switch-metrics --since-days 14`）

| 指標 | 基線（本節） | 目標 |
|---|---|---|
| M-CT1 被上下文線停掉的子代理 | 14 天 21 支／3,815 萬單位（≥19.5 萬） | 硬線停 ≤1 支；rent 叫醒後主控 TaskStop 者另列 |
| 子代理越線（20 萬）完成率 | 66／87（含被停者） | ≥ 95% |
| 主控 C 列到期點中位 | 330,057（rc 0.1） | ≥ 45 萬（rc 依 D1） |
| 主控手動換手占比（M-K6） | 20／22 | 不升 |
| 額度：五小時窗 NODISPATCH 次數、週額度百分比斜率 | 現值以 `--pace-metrics` 量 | 不升；升則再開 |

撤回／再開：M-CT5 顯示訂閱額度以 ≥0.1 權重計讀取 ⇒ 係數表改額度模式並重放；任一子代理在 D2a 硬線前被 harness autocompact ⇒ 硬線下修；越線代理 QA 退件率顯著高於未越線者 ⇒ 重評 q_sub 並考慮 rent 處置改預設停。

#### 2.24.6 給 SA：PRD v2.1 §16.5 (i) 修訂需求清單（修訂表 v2.1.43 列＋§16.6 結案格）

1. 原則條：「上下文大小不是停或換的理由；只有快取成本選路、累積多付超過重建代價、模型窗品質硬線三種」適用於主控與子代理（目前只寫主控，§2.19 D1）。
2. 讀價係數是價目事實、依模型取值、單一家；列出 5.5 世代係數與 Haiku 分級。
3. 子代理：退役固定上下文停線；新增品質硬線（只准下修）與租金叫醒（不停）；事件先後中額度永遠最先。
4. SendMessage 續棒：熱一律放行、冷依成本；跨 session 舊代理不續（品質，維持）。
5. 子代理自律：檢查點制（每 15 萬提交 WIP＋追加報告，繼續做；60 萬收尾）；主控任務書不得手寫上下文數字。
6. 額度不變式：成本判準不得放寬任何額度閘；新增額度權重量測與再開條件。
7. 需求追溯：掌舵者 2026-11-18、2026-12-17 原話；暴露證據＝2.24.0 三組。

#### 2.24.7 給 SD：TCS 骨架（建議新契約 `docs/03_testing/contracts/TCS-CtxThreshold-20261217.md`；或併入 TCS-AutoSwitch 新章，SD 依編號制決定）

- **REQ-CT-01** `read_weight` 係數表與官方價目一致（每個模型家族一列、Haiku >100k 分級、未知模型 0.1＋出聲）；**AT** 表驅動逐列斷言。
- **REQ-CT-02** 寫死 0.1 的五處全部改讀單一家；**AT** 靜態鎖：`tools/lib/**` 不得再出現讀價常數字面（白名單＝costmodel 係數表）。
- **REQ-CT-03** `AUTOSDD_WATCH_AGENT_CTX_TOKENS` 退役：設值只出聲不生效；**AT** 設 150000 時 202,008 的代理不觸發 budget。
- **REQ-CT-04** 子代理硬線 `budget`：≥ `WATCH_AGENT_HARD_CTX_TOKENS` 觸發、只准下修；**AT** 699,999 不觸發／700,000 觸發／env 設 900,000 退出廠值。
- **REQ-CT-05** `rent`：A_agent 公式、閂鎖一次、量不到不判、處置字面「預設讓它做完」；**AT** 合成逐字稿跨門檻前後、同代理第二次不觸發、不同代理各觸發一次。
- **REQ-CT-06** 事件先後（quota 最先、rent 在 overrun 之後）；**AT** 同輪多事件並存。
- **REQ-CT-07** resume_gate：熱放行、冷依 `W_CC5·c > R_sub(1+q_sub)`；**AT** 熱 600k 放行、冷 300k 放行、冷 850k 擋（無人窗口 rc 2）。
- **REQ-CT-08** C 列累積器用 D1 係數（Opus 主控 0.05）；**AT** 同一逐字稿 rc 0.1／0.05 到期點不同；凍結 fixture 金標重算。
- **REQ-CT-09** 保溫 n* 與 F2 分段上限用 D1 係數；**AT** c＝30 萬時 n* 隨係數變化。
- **REQ-CT-10** 量測 M-CT1～M-CT5；**AT** 對凍結母體快照斷言本節 (c)(d) 表。
- **E2E-CT-01**（RealVerify，真 `claude -p` 子代理＋真背景 watch）：子代理上下文長過 20 萬（沙盒讀大檔撐上去），watch **不**出 `budget`、代理完成交卷。
- **E2E-CT-02** 同上以 `--ctx-max` 下修到硬線替身（例 120,000）⇒ 出 `budget` 且處置字面為硬線版。
- **E2E-CT-03** rent 替身參數（R_sub 調小）⇒ `WATCH_VERDICT=rent`、閂鎖檔存在、重掛後不再觸發。
- **E2E-CT-04** 真 SendMessage：熱代理放行；冷代理（等 >5 分）小上下文放行（PreToolUse 真 hook）。
- **E2E-CT-05** 專職代理檢查點：沙盒任務跨 15 萬時出現 wip 提交與報告追加、且繼續工作（逐字稿重放判）。
- **E2E-CT-06** 舊 env 設 `AUTOSDD_WATCH_AGENT_CTX_TOKENS=200000` ⇒ stderr「已退役」、行為同未設。
- **E2E-CT-07** 真逐字稿重放：14 天母體在新判準下 M-CT1 由 21 降至 ≤1。
- **E2E-CT-08** 額度優先：quota 與 rent 同輪成立 ⇒ 只出 quota。

#### 2.24.8 工作包與鎖持有面（鐵律七；代理分支一律 `python tools/autopilot.py merge --branch <分支>`）

| 序 | WP | 要動的檔 | 鎖持有面（常數／史料／消費端） | 守衛面 |
|---|---|---|---|---|
| ① | **CT-0 量測**（D10） | `tools/lib/wastecensus/{reader,agent_rent(新)}.py`、`tools/probe/waste_census.py`、`tools/tests/test_waste_census_*`、凍結 fixture 金標 | 常數＝reader 係數（改讀 D1，故**在 CT-1 之後**）；消費端＝所有 M-K／M-SW 金標 | 否 |
| ② | **CT-1 係數單一家＋env**（D1、D5 鍵、D6、D8、D2 新鍵與退役） | `tools/lib/sessionctl/{costmodel,premium,keepwarm,longwait,roster}.py`、`tools/lib/quota_policy_env.py`（ENV_SPEC：退役 1 鍵、新增 4 鍵、RESUME 鍵改語意）、`.env.example` 重生 | 常數＝`costmodel` 係數表（唯一家）、ENV_SPEC；史料＝§2.19／§2.20、TCS-SessionSwitch（n*、F2 數值）、TCS-AutoSwitch（REQ-AS-01 A 公式）；消費端＝C 列、keepwarm、forward／park 文案、resume_gate。**先做** | **是**（`sessionctl/**`） |
| ③ | **CT-2 watch**（D2a／D2b／事件先後） | `tools/lib/sessionctl/{watch,watch_wake}.py`、`tools/tests/test_sessionctl_watch*.py`、`tools/lib/realverify/cases/`（現有 watch budget 案例改硬線替身） | 常數＝`watch.ORDER`、`DISPOSAL`、`Cfg.ctx_max`（測試釘 200000 的鎖要同 commit 改）；史料＝§2.18 D1、根 CLAUDE.md 處置表；消費端＝RealVerify watch 案例。CT-1 之後 | **是** |
| ④ | **CT-3 文件與守衛面**（D3、D4） | `.claude/agents/autosdd-specialist.md`（主控親套）、根 `CLAUDE.md`〈派工模型〉〈機械守衛總表〉sessionctl watch 列、`tools/tests/test_doc_loc_baseline_freshness_r60.py::TestAutosddSpecialistAgentLock`（若斷言 15 萬字樣）、PRD v2.1.43、TCS | 史料面全部；單人收尾窗口 | 是（`.claude/**`、CLAUDE.md） |
| ⑤ | **CT-4 QA**：獨立審查＋E2E-CT-01～08 入帳 | `tools/lib/realverify/`、`docs/06_quality/RealVerify_Result_Ledger.md`（主控寫） | 讀守衛面、不寫 | 否 |

順序 CT-1 → CT-2 → CT-0 → CT-3 → CT-4（CT-0 與 CT-2 檔案不交集，CT-1 合入後可並行）。`tools/tests` 新增檔動前綴計數鎖、棘輪重釘、compat-ci paths 在同一 commit 收齊。

#### 2.24.9 需同步的文件與設定（主控處理）

- 根 `CLAUDE.md`：第 69 行〈派工模型〉（專職代理說明，加「上下文規則＝檢查點制」）；第 89 行〈機械守衛總表〉`sessionctl_guard.py`／watch 處置相關敘述；第 176 行〈何時該換〉補「子代理同理：大小不是停的理由（§2.24）」。
- `.claude/agents/autosdd-specialist.md` 第 28 行（15 萬停手／watch 20 萬）→ D3 文字。
- 記憶：2026-11-28「子代理成本＝上下文×呼叫數：上限 ≤20 萬」→ D4 改寫；派工任務書範本刪「15 萬內停手」。
- `env.shared`／`.env`：若設了 `AUTOSDD_WATCH_AGENT_CTX_TOKENS` 或 `AUTOSDD_RESUME_AGENT_TOKENS` 請刪（前者退役、後者改語意）；新四鍵不必設（出廠值即決策值）。
- ADR 本檔：§2.18.1 D1、§2.13（D6 閘，第 649 行附近）、§2.19.1 D3／D5、§2.20.1 D1、§2.23 已就地加註指向本節。

### 2.25 交棒連續性：先武裝後卸舊、舊窗 waiting 可關（2026-12-22；OI-20261218-018；REQ-CTL-60～66；已實作）

立案（2026-12-18 真機）：10:45:24 `handoff.spawn` 一驗到新逐字稿就卸舊哨兵；新窗哨兵要累積 24 回合才武裝，62 秒撞週額度牆 ⇒ 重置時刻零排程。舊窗登記 `status=waiting`（撞額度後停在對話框）三次 `not_idle` 放棄。

| 判準 | 失效模式 | 驗收座標 |
|---|---|---|
| 新 session 哨兵存在且 `NextRunTime` 非空之後才卸舊哨兵（`sessionctl.sentinel_relay`）；不成立＝保留舊的並出聲 | 交棒後零哨兵 | REQ-CTL-61；RV-HC1 |
| 交棒開出的窗帶 `AUTOSDD_HANDOFF_PKG`，SessionStart 直接武裝（守衛面 hook） | 父行程在武裝前死掉 | REQ-CTL-62 |
| 舊 session 已被 ack 且對方哨兵存在 ⇒ 舊哨兵巡邏自我解除 | 兩支哨兵各續一個 session | REQ-CTL-63 |
| 舊窗 status 只當輔助：`busy` 不關；`waiting`／未知／缺欄看名冊、逐字稿靜止、行程樹（監督／保溫 shell 不算忙） | 未知值讓舊窗永遠關不掉；誤殺在幹活的窗 | REQ-CTL-64；RV-HC2／HC3 |
| 快速重試 3 次後出聲一次（含 `stop --window` 指令），間隔倍增封頂 4 小時續試，共 12 次才放棄 | 靜默放棄 | REQ-CTL-65；RV-HC4 |
| `5-hour limit`／`weekly limit` 是可等待的撞線；帶日期的 `resets Dec 22, 7pm` 照日期解 | 撞牆被當沒撞 ⇒ 6 小時後自我解除 | REQ-CTL-66 |

已知邊界：①新窗在 `--ack` 之前撞牆時舊窗不關（ack 是關窗的硬條件）；②重置時刻之前若另有 session 做了實質工作且本 session 閒置逾 `AUTOSDD_STALE_SESSION_HOURS`，哨兵依 §2.13.3 判已接手而解除（刻意）。

### 2.26 主控行程意外消失的偵測與接回（2026-12-26；OI-20261226-019；上游＝PRD v2.1 §4.5.16）

事故：2026-12-26 14:56 主控 `claude.exe` 被砍（當時無人、無當機記錄、無正常收尾痕跡），有 1 支背景代理在飛。哨兵其後三次巡邏都因逐字稿還在更新窗內判 patrol，白停 45 分鐘。判準只看逐字稿靜止多久，從不看行程在不在。

判準（`tools/lib/sessionctl/lost_window.py::decide`，純函式，逐條、看不懂就不接手）：曾經活著 → 現在不在 → 不是人關的 → 沒有別人接手 → 有事沒做完 → 沒有別的活視窗 → 對話已靜止 120 秒 → 額度 CONTINUE／NODISPATCH。掛在哨兵既有的 `park_takeover.on_patrol`。

「人關的」靠 `.claude/hooks/session_end_marker.py`：SessionEnd 落原因、SessionStart 落起點。缺結束紀錄只有在同一代有起點紀錄時才當意外——hook 未接線或舊 session 寧可不接，避免把人剛關掉的視窗開回來。

已否決：①只看逐字稿靜止秒數（事故當天誤判三次）；②用 `.claude.json` 的 lastSessionId（只記最後一個、不分死活）；③直接走 FRESH（意外中斷沒有主控層交接包，原上下文最完整）。

真機事實（2026-12-26）：按 X 關窗與主控台宿主被結束，claude 都會在約 1 秒內收尾並以 `other` 呼叫 `SessionEnd`、移除登記檔 ⇒ 事故當天沒有這些痕跡，佐證是 claude 本身被直接結束；`other` 因此另看收尾當下使用者閒置幾秒，沒人在電腦前就不是人關的。

已知限制：①收尾當下剛好有人在用電腦而終端機自己掛掉，會被當成人關的；②開機時刻在 Windows 快速啟動下可能不更新；③非 Windows 量不到判活，只留痕不告警；④哨兵因閒置自我解除後就不再重試。

成因與消除（OI-20261226-018）：最可能的成因是「只憑父行程編號」挑子行程再單獨強殺——互動視窗由早已結束的
短命行程開出，編號一被回收就冒充成子行程（當時快檢正在跑的測試即此形態）。系統指令的連樹旗標同樣只看父行程
編號。消除：全 repo 的連樹砍收斂到 `tools/lib/proc_tree.py::kill_pid_tree`（根的建立時刻全等、子行程不早於
直接父、不砍自己與祖先、讀不到即不砍）；AutoClaude 不得 import 根層，於 `platform_caps.py` 做同等驗證。
上鎖：`test_platform_neutral_paths.py::TestNoUnverifiedTreeKill`；判準回歸：
`test_realverify_se_leases.py::VerifiedTreeKillTest`。限制：掃描鎖只認 argv 字面，旗標藏在變數裡抓不到。

### 2.27 沒有主 Agent 在，不得自己跑；關窗等重置、由人重開（2026-12-29；OI-20261229-003；上游＝PRD v2.1 §4.5.17）

事故：週額度 12-26 23:57 用完，掌舵者 12-27 00:29 關掉視窗；12-29 21:38 開機後哨兵醒來，21:53 用 `claude -p -r` 把閒置 69 小時、約 41 萬 token 的舊 session 叫醒，11 分鐘燒掉五小時窗 21%，停掉後 4 秒又把自己排回來。

根因：①同一次巡邏裡「意外中斷接回」已判出是人關的，「額度回來就續跑」卻不看這個判決——叫醒路有好幾條、各判各的；②冷快取選路只比「重寫一次」與「開新」，沒算續跑後每次呼叫都要多讀幾十萬 token；③`stop` 只砍 `claude`，它的父行程（哨兵 tick）收尾時又重掛。

決定：兩道門，各只有一個家。
- **G1 無人啟動**：`unattended_authz.headless_autostart_refusal`，預設拒絕。站點＝planner `_run_resume`、`ciwait/repair`、`selfimproving/patrolrun`、`openitems/driver_run`（引擎舵手與花 token 的檢查）、`engine_resume_job`、`quota_token_refresh`；靜態鎖對帳 `sandbox_scope.SITES`。放行開關只認行程環境，只給測試與真機案例；開著時仍要過 G2，且同 session 有活視窗就拒絕。
- **G2 人關的**：`lost_window.human_closed(sid)`。掛在 `crashguard.planner_tick`（兩種 tick 的共同入口，先於提前恢復與 park 接手）、`park_fire`、`handoff.spawn`、`park_cli.spawn_resume`、兩條掛排程的接縫（planner 登記、`quota_escalation` 漂移自癒）與 `relay_machine.settle_window`。`sessionctl stop` 在砍行程之前先記「被指令停止」，重掛路徑因此自然不成立，不必另加旗標。

自動開互動視窗的規則：原主視窗此刻活著才開；唯一例外＝剛當掉（最後看到它活著 ≤ 45 分鐘＝三個巡邏間隔、其後沒重開機、不是人關的）。

選路（只在快取已冷、只用在自動路徑）：`(W＋N·r)·c ＞ F·(1＋q)＋N·r·c0` ⇒ 開新。W＝2.0（`W_CC1`）、r＝`read_weight(model)`（Opus／Sonnet 5.5～5.6＝0.05）、F＝480,000、q＝1.0（既有鍵）；N＝46（冷喚醒後的呼叫數中位，n＝13，樣本小、待補量）、c0＝107,095（新 session 首次呼叫上下文中位，n＝61），量於 2026-12-29 本專案逐字稿。臨界上下文由 480,000 降到約 280,500；本次事故 392,778 ⇒ 判開新。人在舊視窗打字時 N 取 0，維持原臨界：掌舵者要求重點是不讓快取過期，不得因為上下文大就換。

開場接續：停工紀錄在**開新視窗當下**才產（`last_stop.py`＋既有機械層），不在關窗時留背景行程——人關了就什麼都不跑，而逐字稿與工作樹都在磁碟上，晚產不會少資料；斷電、當機來不及跑關窗 hook 時也一樣接得上。

取代或收窄：§2.6（哨兵撞線後續跑）、§2.10～§2.12（探測續跑、雙駕駛、print 模式窗口）、§2.17（park 到點）、§2.26（重開機算意外、接回一律走原 session）中「主視窗不在仍起 claude」的部分；哨兵的零 token 巡邏、失效出聲與憑證紀律照舊。

獨立審查後修訂（2026-12-30，QA-1 首審 FAIL：P1 三項、P2 兩項）：
- 「其後沒重開機」改以「開機時刻與主控台登入工作階段的 `LogonTime` 取較晚者」判定。`GetTickCount64` 在 Windows「快速啟動」關機後不歸零：本機推得 12-22 22:14，實際開機 12-29 21:32（系統事件 Kernel-Boot 27，類型 0x1，近三次皆是）。任一來源量不到 ⇒ 只通知。
- park 接手鏈在**每次開窗嘗試前**重問 `no_main_window.park_refusal`；原本只在讓路觀察之前問一次，觀察期內關窗會改走「開新視窗」那條路。
- 主視窗狀態是三態（活著／不在／量不到），量不到不得當成不在。
- 二次審查（QA-1b，P2 兩項）：開窗前的檢查有兩個落點——park 鏈每一路開窗前問 `no_main_window.park_refusal`；`handoff.spawn` 對自動來源（`stop_fallback`、`park`）在真的開窗前問 `no_main_window.refuse_spawn`（rc 11）。判「視窗還在」認任何非 `sdk-cli` 的進入點，所以 VS Code／桌面版視窗活著時走 fork，不會同一個 session 雙開。

已否決：①只加 G1——排程仍每 15 分鐘空轉，且人關掉後仍會開互動視窗；②「人在電腦前才接回」——主視窗半夜當掉會停到天亮，而用工作管理員砍掉時人正在電腦前、這條件也擋不住，改用「剛當掉」的時限；③重置後由排程自動開互動視窗——掌舵者的用法是自己開，而且「關了又自己跑起來」正是這次的投訴；④關窗時就產停工紀錄——會在人關掉後留下背景行程。

## 3. 被否決的方案（各記為何否決）

| 方案 | 出處 | 否決理由 |
| --- | --- | --- |
| **`ScheduleWakeup` 鏈式接力 6 棒** | 原始需求的預設想法 | ① 主 session 醒一次約 20.7 萬 token（成本正比於自己的 context，且會隨 session 長大），6 棒 ≈ 124 萬；外部探針是**常數 31,847**（本輪實測）。② 醒來那一棒本身就是一次模型請求，額度斷電期間它自己也會被擋，而 runtime 的 keepalive 補救常數實查為 **1** ⇒ **結構上撐不過一次完整的 5 小時斷電**。③ **它沒有任何憑證**，事後無從得知排到了沒有。④ schtasks 沒有 1 小時上限 ⇒ 「接力」整個是 `delaySeconds` 上限外溢出來的**假需求** |
| **session 內 `run_in_background` 守望行程** | Architect | 仍然要求終端開著（與接力同一個死穴）；`run_in_background` 是否受 600000ms 上限砍掉**未驗**，而被砍時很可能是靜默的＝看起來像「排了但沒觸發」，正是 R59 那個事故的形狀；且行程 exit 後的回訪仍需要一個模型回合，那個回合可能自己被額度擋下 |
| **新增 `tools/endurance/` 三支檔** | SA | 本 repo 最大缺陷來源是護欄層自我增殖；`test_check_wrapper_thinness.py` 明載往 `tools/` 新增 `*.py` 會同時污染 ruff／LOC 棘輪／`_script_scan_surface`。全部功能塞得進既有兩支檔，且塞的位置有結構理由（見 §4） |
| **`.claude/loop.md` 接力棒** | SD | 接力已否決 ⇒ 它沒有消費者。且它是掌舵者日常 `/loop` 讀的**同一個檔**，寫進去會污染日常行為；25,000 bytes 上限還是**靜默截斷** |
| **長壽 canary session 壓低探針成本** | SA | 美元便宜（$0.0176 → $0.0036，本輪兩支探針實測）但多一個長期存活的移動零件。token 成本兩者相同（~32K），而預算上界是用 token 算的 ⇒ 收益不值那個複雜度。**記為已知可選優化** |
| **任務書改落 `%LOCALAPPDATA%`** | Architect／SD 皆提 | `%TEMP%` 被清掉確實是靜默的單點失效，但搬家會動到 `guard.PLAN_PREFIX`／`write_resume_plan()`／既有測試。**真正的修法不是搬家而是讓失效變大聲**：註冊時把「任務書不存在就中止」寫進 Action 自己（任務書不存在時，沒有人讀得到寫在它裡面的規則）。搬家列為候選 |

---

## 4. 為何住在這兩支檔（職責歸屬）

- **不放 `AutoClaude/autoclaude/`**：那是會出貨的套件，受 8 條 import-linter contract 與 LOC 分級管。
  續航要摸的是 harness 內臟（`~/.claude/projects/**/*.jsonl`、`claude -p -r`、schtasks），
  放進去等於「被驅動的引擎反過來依賴驅動它的 harness」，方向倒轉。
- **純判讀放 `context_budget_guard.py`**：逐字稿掃描的實作已經在那裡（`scan_transcript`），
  而 planner 已經 import 它。反過來寫會讓「怎麼掃逐字稿」有兩個家。
  該 hook 由 `runpy.run_path` 起、`sys.path` 不含 `tools/` ⇒ 它**只能被 import，不能 import**，
  既有依賴方向 `tools/ → .claude/hooks/` 只能維持。
- **CLI／編排放 `session_resume_planner.py`**：`run_powershell()`（顯式外呼 5.1）、
  `schtasks_script()`、`next_run_time()` 取證閘都已在那裡。續航是「這個 session 快不能工作了怎麼辦」
  的**另一半**（context 爆掉 vs 額度用完），拆新檔就是製造第二個家。
- **`.claude/` 只提供事件，不承載邏輯**（這一條沒變，SessionStart 條目也只是叫回 planner）。
  🔴 **下一句已被 §2.6 取代，別照它推論**：本列原本斷言本協定完全不動 `.claude/settings.json`。
  R79 補洞包新增了一個 SessionStart 條目——理由不是「額度變成 context 了」（兩者仍是兩件事、
  門檻仍各自獨立），而是**接電點只能長在 hook 註冊面上**：那是全 repo 唯一「session 一開就會
  自動跑」的地方，而沒有接電的協定本輪已實證等於沒有。原句與其論證保留在下方以存脈絡：
  **本協定**（R79 補洞包之前）不新增任何 `.claude/settings.json` 條目——
  額度不是 context，把額度掛上那支守衛會讓它變成「一個東西假裝能做兩件事」。
  > 🔴 **R79 四方複審訂正射程**：本列原本寫「**本輪**不動 `.claude/settings.json`」，而同一個工作樹裡
  > 該檔實測 **+11／−0 行**——那是**同輪 context 水位包**新增的 PreToolUse 條目
  > （matcher `Task|WebFetch|WebSearch`，掛同一支 `context_budget_guard.py` 的阻斷模式），
  > 屬**另一個決策**（context 水位 ≥90% 擋展開型工具），不是本協定的一部分。
  > 兩者共用腳本、由 payload 的 `hook_event_name` 分派，但立案理由與門檻各自獨立。
  > 「本輪」與「本協定」在多包並行的一輪裡不是同一個範圍，**ADR 只能替自己說話**。
  > （R92 訂正：上段的 context 硬線 90% 已改 **94%**，matcher 亦已含 Agent|Workflow——見 ADR-XPLAT-008。）
  > 現查：`git -C "$r" diff --numstat -- .claude/settings.json`

### 與 AutoClaude Token Guard 的關係：另立一套

判準是「**改一個值，是不是兩邊都得改？**」——不是「看起來像不像」。
門檻階梯（80/90 vs 75/90）歷來各自設定、從沒有人需要同時改；
（R92 訂正：context 側那一組現為 **84/94**，見 ADR-XPLAT-008——本段判準不受影響，R92 那次也只改了一邊。）
`seconds_until_resume()` 吃 ISO 字串、睡在本 repo 的 Python 行程裡，而本協定的輸入是**人類可讀的錯誤字串**、
等待發生在 harness 的行程裡。共用要嘛讓套件依賴 harness 內臟、要嘛讓根治理層被子專案的 LOC/import 契約綁住。
Copy-on-Evolve 管的是**知識（事實）**不是**形狀（模式）**：事實只能有一個家，
「從目標時刻算等待 → 睡 → 從持久化的點續跑」是模式，在兩個 runtime 基質上各自出現不是缺陷。

---

## 5. 實測證據（E1~E8＝R79 當回合真跑；E9~E11＝R80 當回合真跑）

| # | 命題 | 實測 |
| --- | --- | --- |
| E1 | `DEF-101-089`「`CLAUDECODE=1` 巢狀 spawn 必死結」 | **對 `claude -p` 這條 subprocess 路證偽**。繼承 `CLAUDECODE=1` 外呼 `claude -p` → **rc=0、3.36s**（第三次獨立複驗）。<br>🔴 **R79 收輪收窄射程**（原文只寫「證偽」，是全稱的）：同輪另跑了樹上真正在用的**另一條** spawn 路（`wexpect` pty，11 支測試的 skip 判準所依賴的那一條），結論**相反**——`PtyWrapper.start()` 三次都沒回返（180／180／45s）、`claude.exe` 從未被啟動，且**剝除 `CLAUDECODE` 的對照組行為完全相同**。⇒ 證偽**不遞移**：`CLAUDECODE` 是巢狀環境的可靠標記、不是成因；本協定只依賴 subprocess 這一路，故 E1 對本協定成立。逐次量測見 `docs/06_quality/CrossPlatform_R79_Debt_Audit.md` 的 `## DEF-101-913` 節 |
| E2 | `claude -p -r <sid>` 真的接回同一支 session 並帶 context | **成立**。回傳 `session_id` 與傳入**完全相同**；續問「上一則你回了哪個字」答對 `PONG`（rc=0、3.01s） |
| E3 | 探測成本 | 冷探針 **31,847** tokens／$0.0176；`-p -r` 暖續跑 31,922 tokens／**$0.0036**（cache read） |
| E4 | reset 只能觀測 | R79：全庫 7 個相異值，無一落在 5 小時格點。**R80 重量：10 個相異值、15 個 episode 最長等待 4.2 小時、超過 5 小時者 0 個**（§2.7） |
| E9 | **續跑那一跑真的做得了事**（R80） | **修前結構上做不到、修後成立**。修前：Action 的 `WorkingDirectory` 為空字串 ⇒ cwd＝`C:\Windows\System32` ⇒ 那一跑自陳「本 session 允許的工作目錄只有 `C:\WINDOWS\system32`」、連任務書都讀不到。修後同一條路端到端：`woken 02:24:06 → probed rc=0 quota_open=true → resumed rc=0`，那一跑自報 `CWD=D:\CursorProject\AISDCL_Agent` 並成功讀出任務書第 1 行 |
| E10 | **`--add-dir` 是變長參數會吃掉 prompt**（R80） | **實測**。`--add-dir <dir> <prompt>` → rc=1、stdout 全空、逐字 `Error: No deferred tool marker found in the resumed session…Provide a prompt to continue the conversation.`；`<prompt> --add-dir <dir>` → rc=0。**五段稽核痕跡在前者全綠**（woken/probed/resumed 齊備、排程正確收掉），只有那一跑什麼都沒做 |
| E11 | **彈窗的根因是「載具 × 旗標」兩層，不是單一旗標語意**（R80，**含一次自我訂正**） | 第一版結論「`DETACHED_PROCESS` 會抵銷 `CREATE_NO_WINDOW`」**被自己的複量推翻**——那張表只用 venv 的 `python.exe` 當子行程，而本 venv 由 **uv** 建立（`pyvenv.cfg` 有 `uv = 0.8.22`），其 `python.exe` 是 **trampoline**（274,712 B vs 真直譯器 103,192 B），會 re-spawn 真直譯器且**不傳 creationflags**。四載具 × 六旗標完整矩陣（`0`＝無 console）：`base python.exe` 僅 `none`／`NEWGRP` 可見；**`venv python.exe` 的 `DET\|CNW` 與 `DET` 翻成可見**；`base/venv pythonw.exe` **六組全 0**。⇒ ①「抵銷」是**載具效應**不是旗標語意；②`CNW` 與 `NEWGRP\|CNW` 是唯二在四載具全 0 者；③pythonw 單靠載具即足夠。**射程誠實劃界：本重現依賴「venv 由 uv 建立」，`python -m venv` 回退路徑未驗，不得寫成平台常數。** 另實測 `CNW\|NEWGRP` 下子行程**活過父行程退場**（父死 02:02:50、子寫檔 02:02:58）⇒ `DETACHED_PROCESS` 非「脫離父行程」的必要條件 |
| E12 | **哨兵整晚失明的真正成因＝「已處理」是推論不是證據**（R80 P0） | **實證**。2026-08-08 02:00~06:50 真撞線（2 個修復 agent ＋ 9 個 verify agent 全死於 `resets 6:50am`），哨兵 08:37／08:52／09:07 三次巡邏**全判「無未處理撞線」**。三個候選歸因逐一實查：①「主逐字稿沒有那字串」**證偽**（Grep 實證有，且 3 筆為權威 `<synthetic>` 形狀）；②「偵測面缺 subagent」**成立但非主因**（263 支 subagent 中 109 支抓得到）；③**主因**＝`handled_through` 的立案理由「我此刻跑得動武裝指令 ⇒ 額度是通的」**是假話**（武裝是零 API 呼叫的本機 subprocess）。狀態塊實測 `handled_through=2026-08-07T18:38:56Z` 而撞線事件在 `18:36:53Z` ⇒ **撞線後 2 分鐘就被標成已解決** |
| E13 | **新判準的誤判率是量出來的**（R80 D 段） | 同母體（1,513 支逐字稿／257 筆事件）四個判準對拍：現行 A（只掃主檔最後一筆）→ 本次事故回 `quota_spend`，把更早未解決的 `quota_session` 蓋掉；B（擴面、無復原證據）→ 假陽性 **14.8%**；C（擴面＋**同檔**復原證據）→ 假陽性 **81.3%**，**被自己的量測否決**且成因結構性（被打死的 subagent 在自己檔裡永遠不會再有成功回應）；**D（擴面＋全域復原證據）→ 假陽性 0.0%（0/257）**。鑑別力反證：把觀測時點倒推到停機進行中的 `18:40:00Z`，判準 D 當時會抓到 **4 筆** `quota_session`／`resets 6:50am` ⇒ 0% 不是靠「全部判已處理」換來的 |
| E5 | S1/S2 比例 | 151 : 71 |
| E6 | 水位計在撞線當刻讀 0% | **重現並修復**。135 筆合成記錄 usage 三欄全 0；修復後同一支逐字稿 used＝178,616（17.9%） |
| E7 | schtasks 端到端 | 見 §6 |
| E8 | 註冊當前使用者的工作不需提權 | 成立（本輪四次註冊全部在非提權 session 完成） |

---

## 6. 取證規則（本 ADR 對 CLAUDE.md〈反事後諸葛〉的補充）

**憑證是 `NextRunTime` 這個「值」，不是指令的 rc**——`Get-ScheduledTask` 對不存在的工作回 **rc=0**（非終止錯誤），
只讀 rc 會是假綠。`next_run_time()` 靠空字串把它判紅，`relay_problems()` 則禁止在 `next_run_time` 為空時
把狀態寫成 `armed`／`waiting`。

第二道是**痕跡**：每一次醒來 append 一行 JSONL，且**第一行必須在讀任何東西之前就寫**
（讓「觸發了但早期失敗」與「根本沒觸發」分得開）。
🔴 這一條在本輪端到端實測中自己出過錯：痕跡的鍵原本用 session id，而開場那一行寫得出來時
session id 還躺在沒讀的狀態塊裡 ⇒ 痕跡分裂成兩個檔，早期失敗那一行剛好落在沒人看的那一個。
鍵已改為**任務書路徑**，並由 `test_the_audit_trail_has_exactly_one_home` 釘住。

---

## 7. 已知限制（照實寫，不粉飾）

1. **醒來那一跑的 hook 攔截面未驗**：headless `claude -p` 是否跑本 repo 的 PreToolUse／PostToolUse hook，
   本輪沒有驗。若不跑，最無人看管的那一跑會是全 repo 唯一沒有護欄的地方。
   ——這正是 `--allow-resume` 預設關閉的第二個理由。
2. **`retry-is-probe` 未量測**：「有真工作待跑就直接重試它、失敗成本趨近零」是推論；
   無法構造一次真的額度耗盡來量它，故**沒有**實作，探測一律走 `--probe-quota`。
3. **`%TEMP%` 是地板的單點失效**，且失效是靜默的。已用「Action 自帶存在性檢查」把它變成大聲，
   但沒有搬家。
4. **mac/Linux 無對等物**：`run_powershell()` 在非 Windows 明文 fail-loud。
   L2 要 launchd／cron 才有對等物，本輪**明說做不到**而不是靜默缺席（鐵律三）。
5. **`--allow-resume` 開啟時沒有機械護欄**（見 §2.5）。
6. **探測預算上界 5 × 31,847 ≈ 16 萬 tokens**。`MAX_PROBE_ATTEMPTS = 5` 是挑的、不是量出來的。
7. **醒來後可能二次撞線**：reset 是滾動視窗，醒來只要一動就重新起算。
   故任務書第 3 節的第一條恆為「重驗＋收斂」，不是「繼續展開」。
8. **無人窗口的產出率帳**（§2.12 起登記；2026-10-31 晚補機械物）：每窗的 `resumed.bg_ceiling_kill`、
   handback 四節齊備與否、燒掉的 pp 數原本只能人工從 `autosdd_resume_log_*.jsonl`／`autosdd_resume_cost.jsonl`／
   `autosdd_unattended_outcome.jsonl` 三處對讀；現由 `python tools/probe/unattended_yield.py`（唯讀、零 token、
   不接閘門 rc）把三處依 session 對起來，每個結局印一列並彙總。**要不要接成 `--pace` 的一欄**仍等 §2.12
   修法後累積 ≥5 窗（探針末行自報是否達門檻）再決定（2026-10-31 起算；此前 5 窗 DONE 1）。
9. **無人窗口的主控模型**＝Sonnet（掌舵者 2026-10-31 互動選項裁決「改 Sonnet」；`env.shared`
   `AUTOSDD_MODEL_HELMSMAN=sonnet`，只管無人喚醒窗口，互動視窗主控不受影響）。理由：無人窗口的
   工作面＝重驗、跑全套、派唯讀 QA 鏡、寫 handback，Sonnet 可勝任、單窗固定成本約為 Fable 的五分
   之一；風險有界（守衛硬擋 commit／push、治理檔唯讀）。再開症狀：連續兩窗 handback 四節不齊或
   把任務書誤讀成可 commit——屆時回頭看第 8 項的產出率帳再裁。
