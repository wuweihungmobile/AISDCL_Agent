# ADR-XPLAT-002：跨平台「需驗證平面」收斂架構與其可機械追蹤的下降判準

| 欄位 | 內容 |
|------|------|
| **狀態** | Accepted（**設計交付**，R60）。本 ADR **不在 R60 執行任何遷移**——理由見 §7，那不是保守，是四條實測出來的阻礙。🔴 **R61 更新**：Phase 1-B 已落地（UEP 8→6）＋ Phase 1-C 最小可行切片已落地（`--print-collapse`），Phase 1-C 全量與 Phase 2 仍待後續輪次；見 §5 Phase 1 表內逐列「R61 已落地／R61 部分落地」標記與 R61 對 `DEF-101-561` 四處合併提案的裁決段。🔴 **R62 更新**：Phase 2-E 經查證已於 **R60 round 3 同一輪內**由另一個平行修復包（P10-1）落地——本 ADR 本身即**與該修復包同屬 commit `796c7a6`**（`git log --follow --diff-filter=A` 證實本 ADR 檔案首次入庫正是這個 commit；commit message 自陳「本次推送的定位是已驗證綠燈狀態的耐久性保全」，屬同輪多個並行修復包一次彙整 checkpoint，非單一線性先後），**非「Phase 2-E 先修好、ADR 後定案時漏追」這種乾淨先後順序**，而是同一輪內兩個互不知情的並行產出、彼此未同步：§5 Phase 2 表與 §8 交棒表因此原將已完成的 P10-1 誤列為「R62 待辦」，屬過期宣稱，R62 訂正為已結案；R62 本輪另補齊 R61 §5 1-B 列遺留的「未跑 `windows_smoke_local.ps1` 真實安裝」驗證缺口（PASS=12/FAIL=0，原生 PowerShell）並執行全專案 Scan-A~H 複掃（零新缺陷）；Phase 1-C 全量評估後判斷仍延後，理由見 §5 Phase 1-C 列。詳見 `docs/06_quality/CrossPlatform_R62_Architect_Evidence.md`。🔴 **R63 更新**：Phase 1-C 全量 (a)(b)(d) 已落地（(c) 於 R61 完成）——4 組異名對等品字典化 + stale 自檢、23 筆 `_EXEMPT_PAIRS`/`_SINGLE_SIDED_EXEMPT` 逐一 tier 分類（6 類合法值）、tier3/4 硬理由關鍵詞斷言，`--print-collapse` 擴充為逐對印出 tier/reason；UEP=6／AC=46 不變（純內部結構升級，不影響 §4.1/§4.2 計數公式）；棘輪化本身另立為新的未指派項（§8 item 12）。另訂正 §8 item 6「測試數基線三值不一致」——親跑複驗後確認已於 R60/R61 一般日常維護中意外解決（非本表原排定的「R61 動工第一件事」），本表原文屬過期宣稱，R63 訂正。詳見本輪 R63 commit 訊息與工作樹逐字實測（本輪未另立獨立 Evidence 檔，證據內嵌於 §5 Phase 1-C 列與 §8 item 6/12）。🔴 **R64 更新**：§8 item 12「UEP 棘輪化」已落地（見該列，`tools/check_script_parity.py::tier_ratchet_problems()` 比照 `TestShrinkOnlyRatchet` 五件套形狀，10 支新測試）；全專案掃描零新缺陷（唯一疑似案例覆核後證實是既有 `DEF-101-019` wontfix 舊案）。另在 Windows 11 機器親跑真實驗證時意外發現並修復兩筆與本項無關的既有缺陷：`DEF-101-617`（`tools/tests/test_bash_probe_spec_contract.py` 的 `_BASH` fixture 天真信任 `shutil.which("bash")`，在 Git Bash 未直接掛系統 PATH 的機器上會誤判 WSL System32 佔位版為可用 bash，致 6/8 測試確定性失敗，已修復並驗證）與 `DEF-101-618(b)`（姊妹檔 `test_windowsapps_guard_bash_parity.py` 同型缺陷同步套用相同修法）；`DEF-101-618(a)`（`Git\bin\bash.exe` 啟動器自我注入內部 PATH、使「限縮外部 PATH 模擬缺 coreutils」測試手法對其失效）判斷需人工設計決策，本輪誠實留列 `open`，未強修。詳見缺陷帳本 `DEF-101-617`／`DEF-101-618` 兩列，本輪未另立獨立 Evidence 檔。🔴 **R65 更新**：Phase 2-A 已落地——`run_tlc.{sh,ps1}` 改寫為委派 `tools.fsm_runtime.tlc_runner` 的薄殼（刻意不刪檔），`_TLC_TRACK_ENROLLED`／`_check_run_tlc_tracks`／`_TLC_TRACK_RE`／`_MIN_EXTRACT_COUNTS['run_tlc_tracks']` 整套客製鎖退場；依 §4.2 rule 3 dominance test 逐條覆核後，兩個原有斷言分別由新增的 `_check_latest_thinness`（hash 釘選，比舊鎖更嚴格）與 `_check_run_tlc_invocation_parity`（`--module`/`--cfg` 引數 multiset，接手「兩側委派引數不得單側漂移」這條字面 hash 釘選不設防的斷言）接手，無斷言被靜默丟棄；UEP `6→5`（`_TLC_TRACK_ENROLLED` 整條退場，公式簡化為 `len(_EXEMPT_PAIRS)`）。副作用：移除 `run_tlc.ps1` 原「需 pwsh 7+」限制（薄殼化後不再對 java 做 native stderr 重定向），已於原生 Windows PowerShell 5.1 機器親測 `bash run_tlc.sh`／`powershell run_tlc.ps1` 皆完整跑完 SDD_FSM + FLEET_FSM safety + FLEET_FSM liveness 三階段、rc=0，TLC 計數兩側一致。詳見 §5 Phase 2-A 列，本輪未另立獨立 Evidence 檔。🔴 **R66 更新**：純文件即時性訂正，未落地任何 Phase——訂正 §3 決策段（S1 測試數基線列）與 §6 邊界 8 仍引用的過期「三值不一致（845/916/901）」敘述（該問題已於 R60/R61 解決，§8 交棒表第 6 列早有記載，本輪僅補齊 §3／§6 兩處遺漏的訂正引用）；§6 邊界 10 的帳本容量快照（248,251 bytes）比照 §9 既有紀律改寫為「不再登載常數、一律現查」；另同步處理缺陷帳本 `DEF-101-596` 的座標誤植訂正（`AutoClaude/tools/hub_sync.py:478` 實際不存在，正確座標為 `AISDLC_SDD/AISDLC_SDD_v0.30/tools/fsm_runtime/hub_sync.py:593`）與帳本歸檔（`--apply --archive-num 36`，9 筆／33,981 bytes，261,361→228,188 bytes）。三項皆為文字訂正／既有機械工具操作，無程式碼行為變更。🔴 **R66 二次訂正（SD Review round 1 major，同輪自查發現）**：上句「純文件即時性訂正，未落地任何 Phase」與同輪**另一個**修復包（`DEF-101-624`，帳本已歸檔 `AutoSDD_Defect_Log_archive_36.md`）實際落地的 **Phase 2-C**（LATEST 版本解析 subprocess 樣板 10 份→1）與 **Phase 2-D**（frozen 版本 regex 5 份→1）直接矛盾——本 ADR 自己在 `DEF-101-610`／`DEF-101-615` 記載過的「同輪內並行修復包互不知情、致設計文件前提失效」失效模式，第三次復發，且這次復發在「訂正過期敘述」的段落自己身上，具反諷性。上句逐字保留不改寫（保留史料），僅此追加訂正：**本輪實際落地共兩類項目**——①（上句所述）§3／§6 過期敘述訂正＋`DEF-101-596` 座標訂正＋帳本歸檔，三項純文件／既有工具操作；②（本句訂正）新增 `tools/lib/sdd_latest.py`，Phase 2-C／2-D 完整落地（見 §5 Phase 2 表該兩列新增證據段）。R66 現查覆驗：`grep -rln '"sdd_version.py"' tools/tests/*.py` 與 `grep -rn -E "_?FROZEN_(SDD_VERSION\|VERSION_DIR)_RE\s*=" --include='*.py' tools/`（🔴 R66 收尾訂正 `DEF-101-631`：原指令 `grep -rn "AISDLC_SDD_v\d"` 因標準 grep BRE 不支援 Perl 風格 `\d`，不論檔案內容恆為空／exit 1，非真殘留判準；已換用可執行、且精準錨定「正則常數定義式」的等價寫法重新實測。🔴 **R67 對本句的兩項訂正**：**①同型缺陷復發**——上句 R66 換上的替代指令，其 `--include=` glob **未加引號**（R67 已就地補上單引號）；macOS 預設 shell 是 zsh、`nomatch` 預設開啟，整條命令在呼叫 `grep` 之前即被跳過（`zsh:1: no matches found`、`rc=1`、零 stdout）⇒ **為了修掉假驗證而換上的指令，在本輪所在平台上換一種方式繼續是假驗證**。單引號在 bash／zsh／PowerShell 三側皆正確（DEF-101-479／507／508 同族政策）。**②根因表述過度一般化**——「標準 grep BRE 不支援 Perl 風格 `\d`」是**平台特定現象**，非 grep 通則：R67 於 macOS BSD grep 2.6.0-FreeBSD 實測 `\d` 在 BRE 與 ERE 皆為數字類，`grep -rn "AISDLC_SDD_v\d" --include='*.py' tools/` 回 55 行、`rc=0`，與 python 獨立複算的 ground truth 逐字相同；控制探針另證實它不匹配字面 `d`、亦非萬用字元。R66 的「恆為空／exit 1」只在 **GNU grep（Git Bash／Windows）**側成立，本輪未在該側重測（依 §6 邊界 1 R67 列，標為推論）。⇒ 未來輪**不得**援引該句當通則去判定其他 `\d` 指令是否為假驗證；判定一律以「當前平台實跑 ＋ 獨立 ground truth 複算」為準。本輪據此把可轉紅的不變式寫進 §9.1）排除 `sdd_latest.py` 本體後皆回 **0** 筆殘留（原基線各 10／5）；`python tools/run_root_unittests.py` 現查 **1123** 個測試、`OK (skipped=10)`、rc=0。🔴 **R66 三次訂正（`DEF-101-629`，Architect round 2 独立複審發現）**：上述「R66 現查覆驗」段本身又犯了同一種毛病——它把 §5 Phase 2-C 列原始驗收判準③（消費者復發自帶 `_latest_root` 定義時 dedup 鎖須紅）悄悄置換成別的檢查、且未承認缺口，本輪已補上判準③本尊（`test_platform_utils_dedup.py::test_sdd_latest_helpers_defined_only_in_sdd_latest`，含 bug-injection 紅綠實測），詳見 §5 Phase 2-C 列與 `DEF-101-629`。🔴 **R67 更新（macOS 真機輪；純文件，零程式碼變更）**：本輪處理的是**本 ADR 自身的前提與交棒機制過期**，共六項——①**§6 邊界 1 平台前提反轉**：原文把撰寫當下那台機器（Windows 11／PowerShell 5.1 無 pwsh 7／Git Bash）寫成了本 ADR 的**永久事實**，在 macOS 真機 checkout 上三項全不成立，已改寫為**平台中立的逐輪覆蓋表 ＋ 現查指令**（刻意**不**改寫成指向 macOS 的對稱句——那只是把 stale 換個方向，下輪切回 Windows 又錯；逐字原句與訂正理由見 §6 邊界 1）；②**§5 Phase 3 解封**：原「不排期」的唯一理由——當輪那台機器沒有 macOS、連 `--status` 都跑不起來（逐字原句見 §5 Phase 3 的 R67 訂正段）——實測為假（`bash tools/install_mac_nightly.sh --status` 於 zsh 與 bash 3.2.57 兩側皆 `rc=0`），第 1 列改列可排期並寫出四項可機械查的解除判準，**第 2 列誠實維持 deferred**（Windows elevation 阻礙未反轉）；③**§4.5 SDS 的到期機制自己過期**：「R61 開輪時應重新盤點」是綁死在已過去輪次的一次性義務，六輪零盤點，改為每輪可重跑的登記表現查，並就地裁決一個被提報的「漏記站點」為 tier-3／tier-4 雙重出界（不成立）；④**§8 交棒表三條表頭規則**（禁 `R<N>+`、signoff 須有具名容器、完成判準禁寫死常數），item 7／8 依硬規則③ 第三點由 `R62+` 改列**未指派**，並新增 **§8.1 signoff 容器**與 **§8.2 量測指令**；⑤**item 9 射程訂正**：原隱含「workflow 層零守門」實測不成立（既有兩支鎖已蓋住 job 刪除與 Windows 側新增），殘餘缺口收斂為「macOS 側單邊新增 job 零訊號」單一方向，並刪除因果反了的延後理由；⑥**新增 item 13／14**（Phase 3 從未進交棒表；本表與 §5 Phase 表無機械對應）。另訂正兩處 `--include=` 未加引號的假驗證指令與 `DEF-101-631` 的根因過度一般化（見上段）。本輪的可轉紅不變式落在 **§9.1**（條數一律現查，該節刻意不寫死），已於 macOS `zsh -f` 與系統 `bash 3.2.57` 兩側實測紅綠。🔴 **R67r2 更新（四方複審 round 1 十筆 findings 的 ADR／治理文件側修復；純文件，零程式碼變更）**：①**§9.1 自述條數矛盾**（標題／首段「三條」vs 本文「四條」vs 實際四條，三方同時命中）——改為**不寫死條數**，理由與同輪 §8 表頭規則 3 同源（寫死的數字必過期，而條數正是可現查的數字）；②**§5 Phase 2-B 仍留一句活的 Windows 平台前提**（在 macOS 上為假，SC-4 因動詞列舉只差一個「有」而漏抓）——逐字原句移入表下訂正段（散文區，豁免標記只放行單行），SC-4 動詞列舉同步擴充，並刪除 §9.1 那句被當場推翻的「無一是活的平台前提」結論；③**§8 item 9 把雲端 CI 停擺寫成穩定前提**——該狀態在 24 小時內翻轉，依 §6 邊界 1 同一手法改為逐輪覆蓋表＋現查指令，原文逐字保全於新增的 **§8.3**，並新增 SC-5 機械強制「§8 交棒表不得登載外部環境狀態」；④**§4.3 交叉引用指錯 Phase**（2-E→2-F，既有債）；⑤**§8 表頭規則 1 精確化**（合法文法逐字定義、射程擴及程式碼側登記表、機械承接者現況誠實登記）——同輪 `tools/check_script_parity.py` 的退場欄自違一案交由該檔的修復包處理；⑥**新增 §4.3.1 逐輪判準三元組**（UEP／AC／GLC 同時登記）並就「本輪主判準得分為零」給出架構立場（判準沒壞、本輪工作不在其定義域內，明文否決「擴充 UEP 定義」，缺口收斂為 §8 item 7 的降維報表）；⑦**§8 item 14 判準擴充**（內部交叉引用須解析得到／§8 禁登環境狀態／自述條數不得寫死）。🔴 **R67 round 3 訂正（原句已成假話，逐字保全以便辨認版本）**：原文為「⚠️ **本節誠實揭露**：§9.1 各條至今**全 repo 零可執行消費者**（注入違規後根層全套測試仍全綠），R67r2 已在該節末指名承接容器與手法，但**尚未接線**」。round 3 已把 §9.1 各條落成 `tools/tests/test_adr_xplat001_c1c2_lock.py` 的 `TestSection91InvariantsAreLive`／`TestSection91InvariantsHaveTeeth`／`TestSection91SpecIsBoundToTheseLocks`（真實文件現跑 ＋ 逐條單點注入紅綠自證且零串音 ＋ 規格宣告集合雙向綁定），並經 `tools/run_root_unittests.py` 被 pre-push root-infra leg 消費（注入違規形態即 rc=1，端到端實證）。**接線解決的是「沒人看 rc」，不是「射程夠不夠寬」**——殘餘缺口與三段式邊界一字未改，見 §9.1 末段 |
| **日期** | 2026-07-29（R60 收輪；量測時點見 §2 各條，HEAD `e3a5c53`、工作樹 dirty 81 筆）；**R61 執行更新 2026-07-30**（詳見 `docs/06_quality/CrossPlatform_R61_Architect_Evidence.md`）；**R62 執行更新 2026-07-30**（同日接續，詳見 `docs/06_quality/CrossPlatform_R62_Architect_Evidence.md`）；**R63 執行更新 2026-07-30**（同日接續，證據內嵌本檔 §5/§8，未另立 Evidence 檔）；**R64 執行更新 2026-07-31**（證據內嵌本檔 §8 item 12 與缺陷帳本 `DEF-101-617`／`DEF-101-618`，未另立 Evidence 檔）；**R65 執行更新 2026-07-31**（同日接續，證據內嵌本檔 §5 Phase 2-A 列，未另立 Evidence 檔）；**R67 執行更新 2026-08-01**（🔴 **首個 macOS 真機輪**：`Darwin 25.5.0` arm64／系統 bash 3.2.57／預設 shell zsh；證據內嵌本檔 §6 邊界 1 覆蓋表、§5 Phase 3、§8 表頭規則與 §8.1／§8.2、§9.1，未另立 Evidence 檔） |
| **決策層** | 綜合者裁決（R60 三案九鏡對抗式複審之收斂）。**政策層變更**（護欄層 LOC 預算、`ci-gate.ps1` fallback 刪除）仍須使用者／PM signoff，見 §5 Phase 2 |
| **適用範圍** | 根層 `tools/`、`AutoClaude/tools/`、`AISDLC_SDD/scripts/`、`AISDLC_SDD/AISDLC_SDD_v0.<LATEST>/tools/` 四棵樹的 `.sh`／`.ps1`／Python 核心，及其登記表 `tools/check_script_parity.py`／`tools/check_wrapper_thinness.py`。**不適用**於 `.github/workflows/`（§6 邊界 6）、`AISDLC_SDD/AISDLC_SDD_v0.XX/` 凍結版（走 `ADR-XPLAT-001`） |
| **驅動來源** | R60 Architect 裁決：「所有改善都發生在『驗證這件事有沒有被做對』的那一層」 |
| **關係** | `ADR-XPLAT-001` 管「凍結版要不要回補」；本檔管「同一語意的雙平台實作要不要收斂、怎麼證明真的收斂了」。兩者互不覆蓋，體例沿用 001（含 §6「判準邊界」的誠實劃界段） |

---

## 1. 背景與觸發

使用者的原始要求是「**全面檢視多平台相容性的設計架構…進行最佳化改善設計**」。
R60 三輪修復之後，Architect 的裁決逐字如下：

> R60 三輪修復的主導模式是「一個 finding → 一支鎖」。護欄層 `tools/tests/*.py` 由 52 支/20,188 行
> 漲到 56 支/23,329 行，**已超過它所護的 AutoClaude 生產碼行數**；而 round 2 六筆新發現
> **零筆落在生產碼**。真有架構收斂的只有四項（`_ps_engine` 引擎挑選 N 份→1 份 SSOT、
> `_script_scan_surface` 遞迴列舉 4 消費者→1 份、`archive_defect_log.py` 由用完即丟腳本升為
> 可重跑程式並接兩道閘門、`ADR-XPLAT-001` §4.3 由散文升為 C1/C2 機械鎖）。
> **但跨平台相容性本身沒有出現任何抽象層**——沒有統一的 platform capability 層、沒有把
> pwsh/bash 雙實作收斂成單一契約 + 兩個 adapter，所有改善都發生在「驗證這件事有沒有被做對」
> 的那一層。裁決＝**部分達成，不足以稱最佳化**。

🔴 **R69 補記（上段「沒有統一的 platform capability 層」一句的處置）**：該缺口的所在地是
`AutoClaude/autoclaude/`（**生產碼**），而本 ADR 的適用範圍是四棵 `tools/` 樹——**結構上碰不到它**，
故本 ADR 自己無法結案這一句。R69 另立 [`ADR-XPLAT-003`](ADR-XPLAT-003-autoclaude-platform-capability-layer.md)
落地 `autoclaude/utils/platform_caps.py`（平台判斷 7 處/3 檔 → 2 處/1 檔；行程樹回收兩份實作合一，
**`ADR-XPLAT-003` §3 表列那四個檔**淨 −21 LOC；`DEF-101-706` 的**收斂標的**隨之落地，但該筆**不結案**——帳本狀態欄現為 `partial`，解鎖條件① 未達標）。本 ADR 與 003 的分界＝
**護欄／載具層 vs 生產碼層**，互不覆蓋。
🔴 **上句的射程必須逐字讀成「那四個檔」，不是全樹**（R69 訂正）：同輪其他
修復包已把這 21 行額度全數消耗，`autoclaude/` 全樹淨值為 **0**（`total` 動工前後逐字相同、餘裕
維持 2 行、生產碼凍結未解除），護欄層則**單向淨增**（Δ護欄層 > 0）。⇒ **不得**拿這 −21 當
「§4.3.1 比例改善」的證據——`Δ生產碼＝0` 且 `Δ護欄層＞0` ⇒ **護欄／生產碼比例在本輪必然惡化**，
這個結論是**符號級**的，不需要知道任何一個具體數字就成立。射程不寫明就會被下一輪這樣引用，
`ADR-XPLAT-003` §3 原文正是這麼失真的（見該節 R69 訂正段 (a)）。
🔴 **本段為何不登載成長行數常數（R69 終審訂正，同型第四度）**：原文此處寫著一個
`+2294` 的護欄層淨增常數，而它是**多波次修復輪的中途值**——量測之後同輪還有數波在改同一棵樹，
用 §4.3.1 自己列的指令現查已複現不出來。這與 §4.3.1 R67 round 4 裁決過的**同一件事**
（「量測 → 寫進文件 → 同輪後續波次讓它失真」），也直接違反該節自陳的「刻意不寫死常數」，
更違反同檔 §8 表頭規則 3。取值方式一律照 **§4.3.1** 的現查指令（量測面換成護欄層四棵樹，
對 `375f291` 與工作樹各跑一次相減；生產碼側跑 `python AutoClaude/tools/check_loc_budget.py`
取 `total`），兩側量法必須一致，否則相減無意義。

### 1.1 護欄層行數趨勢（我親自量測，三個時點，同一台機器同一 HEAD）

```
$ date -u +"%Y-%m-%dT%H:%M:%SZ"; cat tools/tests/*.py | wc -l; ls tools/tests/*.py | wc -l
2026-07-29T00:45（約）  24793   56
2026-07-29T00:55:08Z    25080   56      # python splitlines 法
2026-07-29T00:55:37Z    25091   56      # cat|wc -l 法（同一秒 python 法為 25092，差 1＝一支檔無尾隨換行）
```

**這三個數字是本 ADR 最重要的一項實據，而且它的意義不是「行數很大」**：
同一個 HEAD、同一台機器，**10 分鐘內成長 298 行、30 秒內成長 12 行**，檔數 56 完全不動。
兩包並行修復正在寫入 `tools/tests/`。Architect 引述的 23,329、盤點者量到的 23,786、
其他鏡量到的 23,999／24,000／24,261 與我的 25,091 **全部都是真的**——它們量的是不同秒。

⇒ 由此導出本 ADR 的第一條設計約束：**任何以「護欄層行數下降」為成果的宣稱，
必須在同一個 commit 上前後各量一次；跨時點比較在本 repo 當前狀態下是噪音，不是訊號。**
（這條同時否決了 C 案「G 淨 −51」那種跨包比較的記帳方式。）

### 1.2 `check_script_parity` 現況值（我親跑，逐字）

```
$ python tools/check_script_parity.py > /tmp/sp.txt 2>&1; echo REAL_RC=$?
REAL_RC=0
✅ run_tlc_tracks（LATEST FSM 軌錨點集合）：6 個 step 標籤一致
✅ pytest 釘選一致：三處皆 pytest==9.1.1
✅ git longpaths 旗標鎖：兩側皆含 '-c core.longpaths=true'（macos 1 處／windows 2 處）
✅ thinness 交叉鎖：5 對薄殼登記與 10 支 hash 釘選鍵集合一致
✅ 腳本註冊完整性：13 對 + 18 支單邊皆已納管（遞迴掃描 3 棵 SSOT 樹 + LATEST tools）

$ python tools/check_wrapper_thinness.py > /tmp/wt.txt 2>&1; echo REAL_RC=$?
REAL_RC=0
✅ wrapper 薄殼守門通過（10 支殼 hash 釘選 + 行數上限皆正常）
```

### 1.3 Architect 指定的刻度量不到任何一案要做的事（三案獨立同結論，我複驗成立）

Architect 給的判準是「`13 對 + 18 支單邊` 必須下降」。但那個數**數的是「檔案成對存在且已納管」**：

- 刪掉 `ci-gate.ps1` 的 36 行第二實作 → 兩支檔都還在 → 仍算 1 對。
- 把 `install_git_hooks` 從「決策豁免」改成「hash 釘選」→ 檔數不變 → 仍算 1 對。
- `.github/workflows/` 的兩支 compat-ci（另一盤點者實測合計 1,974 行、canonicalize 後 27.6% 重複、
  alert job 100% 重複）**根本不在這把尺的掃描面內**（該檔輸出逐字自述「遞迴掃描 3 棵 SSOT 樹 + LATEST tools」）。

三個提案角度**各自獨立**算出「照 Architect 的刻度，我的設計得分 0」，而三者算出「真正會動的數」時
落點是**同一個集合**：`_EXEMPT_PAIRS ∪ _TLC_TRACK_ENROLLED`。這個一致性是本 ADR 換刻度的依據
（§4），不是為了讓成績單好看。

---

## 2. 機械事實（我親自實測，非引述；每條附指令與時點）

量測時點統一為 **2026-07-29T00:55Z 前後**，HEAD `e3a5c53`，`git status --porcelain | wc -l` = **81**（工作樹髒，兩包並行修復進行中）。

🔴 **R67r2 一次性錨定（ARCH-R67-02 全檔重掃的處置）**：本節所有「本機」一律指
**R60 量測當下那台機器**（Windows 11／PowerShell 5.1／Git Bash，見 §6 邊界 1 逐輪覆蓋表 R60~R66 列），
**不是讀者手上這台**。本節是**帶時點的量測紀錄**，不是本 ADR 的常數。
之所以用一句總錨而非逐句改寫：這四處（§2.4 兩處已標史料、§2.8 一處其論證標的 Phase 2-A 已於 R65 交付、
§6 邊界 3 一處已具名歸屬「Windows 執行期鏡」）都已無決策效力，逐句改寫是 O(n) 且會動到史料原文；
**真正有決策效力、且未被錨定的那一處在 §5 Phase 2-B，已於 R67r2 就地訂正**。
⚠️ 但本錨**不在 §9.1 SC-4 的射程內**（SC-4 是逐行字面比對，看不到「本節總錨」這種跨行語境）
——即本節此後若新增一句活的平台前提，SC-4 會照抓不誤，這是刻意的：總錨只解釋既有史料，不發放豁免。

### 2.1 登記表現況

🔴 **本小節是本 ADR 撰寫當時的 dated snapshot，不是今天的現況**（本輪 E-11 併同標注：
標題的「現況」二字在寫下的那一刻是對的，此後每一輪都讓它更假——下方 UEP 與 AC 兩個值
如今皆已改變）。要今天的值一律現查 `python tools/check_script_parity.py --print-collapse`；
本小節保留原值是因為 §4 的判定規則以它為**起算基線**，改掉會讓「相對於基線降了多少」失去參照。

```
$ python <scratchpad>/uep.py            # 只 import 既有登記表，不新增度量檔
REAL_RC=0
UEP = 8 (_EXEMPT_PAIRS=7 + _TLC_TRACK_ENROLLED=1)
THINNESS_ENROLLED = 5
PINNED_SHA256 = 10
SINGLE_SIDED_EXEMPT = 18
MIN_EXTRACT_COUNTS = 1
AC = 42
```

`_EXEMPT_PAIRS` 七個鍵（實測逐字）：`AISDLC_SDD/scripts/ci-gate`、`AISDLC_SDD/scripts/install-hooks`、
`AutoClaude/tools/install_git_hooks`、`AutoClaude/tools/run_local_nightly`、
`LATEST/tools/arch_fitness/run_self_evolution`、`LATEST/tools/init_project`、
`LATEST/tools/install_hooks/install_post_commit`。
驗算：`5 + 1 + 7 = 13` 對，與 §1.2 的「13 對」逐字相符。

### 2.2 🔴 `ci-gate` 不可能納入 `_THINNESS_ENROLLED`（我以記憶體注入實測，零寫檔）

A 案把這一步標成「0 行程式碼、純登記類別遷移、風險低」，並寫 gate_proof 要求輸出「7 對薄殼 / 14 支 hash 釘選」。
兩者都不成立：

```
$ wc -l AISDLC_SDD/scripts/ci-gate.sh AISDLC_SDD/scripts/ci-gate.ps1
  281 AISDLC_SDD/scripts/ci-gate.sh
   80 AISDLC_SDD/scripts/ci-gate.ps1
$ grep -n 'MAX_LINES' tools/check_wrapper_thinness.py
73:MAX_LINES = 100
288:        if line_count > MAX_LINES:
$ python - <<'EOF'      # 模擬 S7 的登記遷移 + 補兩支 hash
  ... T._PINNED_SHA256[rel] = T._sha256_text(T.normalized_content(Path(rel))) for ci-gate.{sh,ps1}
  ... P._THINNESS_ENROLLED.add('AISDLC_SDD/scripts/ci-gate')
EOF
✅ thinness 交叉鎖：6 對薄殼登記與 12 支 hash 釘選鍵集合一致
cross_lock_ok = True
problems = ['AISDLC_SDD/scripts/ci-gate.sh：281 行超過薄殼上限 100 行 —— 業務邏輯應收斂進 tools/dev_start.py，不應長在 wrapper 內']
```

三個機械事實：
1. 交叉鎖（`check_script_parity.py` 的 `expected = {stem+ext for stem in _THINNESS_ENROLLED for ext in ('.sh','.ps1')}`）
   **強制**把同名另一側一併拖進 `_PINNED_SHA256`——登記 `ci-gate` 就等於把 281 行的 `ci-gate.sh` 送進薄殼檢查。
2. `MAX_LINES` 判的是 **raw** 行數（281），不是正規化後的 115。
3. 交叉鎖印的是「**6 對／12 支**」（單納編 ci-gate 一對），A 案 gate_proof 寫的「7 對／14 支」在該步永不可能出現
   ——驗收字串本身錯，複審者只能二選一：判假紅，或放行不看。

⇒ **`ci-gate.sh` 不是薄殼，它就是閘門本體**（三軌 pytest + arch_fitness + 十道 lint 硬閘由它產生）。
把它納編的真實 scope 是「把整個 SDD CI gate 移植進 Python」。本 ADR 據此把
「**納編前必須先驗兩側 raw 行數皆 ≤ MAX_LINES**」寫成 Tier-1 的硬前置條件（§3.1）。

### 2.3 `install_git_hooks` / `install-hooks` 四支殼可納編（S8 可行性，我實測）

```
$ python - (T.normalized_content + raw splitlines)
AutoClaude/tools/install_git_hooks.sh:  raw=50 normalized=25 MAX_LINES=100 over=False
AutoClaude/tools/install_git_hooks.ps1: raw=65 normalized=33 MAX_LINES=100 over=False
AISDLC_SDD/scripts/install-hooks.sh:    raw=40 normalized=21 MAX_LINES=100 over=False
AISDLC_SDD/scripts/install-hooks.ps1:   raw=42 normalized=24 MAX_LINES=100 over=False
```

四支 raw 皆 ≤ 100 ⇒ 與 2.2 的 `ci-gate` 相反，這兩對**可以**遷移。
語意上它們早已是「Python 契約（`tools/git_hooks_install_common.py` 四子指令）+ 2 語言 adapter + 4 產品文案殼」，
只是治理類別掛在 `_EXEMPT_PAIRS`（決策豁免）＝**沒有任何機制阻止它們日後長回業務邏輯**。

### 2.4 ~~🔴~~ `Find-GitBash.ps1` 的 System32 排除在斜線路徑下失效（**已於 R60 修復；本節降為史料**）

> 🔴 **狀態訂正（R60 round 3，Pkg-E）**：本節原文寫「活缺陷」，那是相對於 HEAD `e3a5c53`（R59）
> 的敘述。本 ADR 落地後、同輪 R60 的 P10-2 已修復並隨 `796c7a6` 入庫：`Find-GitBash.ps1` 的行內
> `-notmatch '\\System32\\'` 已改為 `Test-HasSystem32Segment` 逐段比對（與 Python 側
> `PureWindowsPath` 同語意），並新增 `test_find_git_bash_parity.py::TestSystem32VerdictParity`
> **行為表 parity 鎖**（真的起 PowerShell 執行、非比對原始碼字面）。
> **依 HEAD `796c7a6` 讀本節時，下列輸出全部是修前史料，不是現況。**
>
> Pkg-E 於 HEAD `796c7a6` 以原生 PS 5.1 重驗（真實 WSL bash 在位：
> `C:\Windows\System32\bash.exe` 確實存在於本機，故本次量測具鑑別力而非空跑）：
>
> ```
> PATH_FORM=[C:/Windows/System32] GetCommand_Source=[C:/Windows/System32\bash.exe] FindGitBash=[(none)]
> PATH_FORM=[C:\Windows\System32] GetCommand_Source=[C:\Windows\System32\bash.exe] FindGitBash=[(none)]
> PATH_FORM=[C:/Windows\System32] GetCommand_Source=[C:/Windows\System32\bash.exe] FindGitBash=[(none)]
> ```
>
> 三種分隔符形態（含病灶本體的全正斜線、與 `Get-Command` 實際產出的混用形態）皆正確回 `(none)`。
>
> **殘餘盲區的精確狀態（措辭刻意講清楚，避免被讀成已收斂）**：`C:\Windows\Sysnative\bash.exe`
> **兩側實作都不排除**——盲區本身存在於 PS 與 Python **兩份**實作中，不是「只剩一份」；
> 因 1-D 判定 NO-GO、生產側仍是兩份實作，這個狀態在 R61 不會改變。
> **一份的是「記載」**：兩側共用同一條判準邊界敘述，登記在 `Find-GitBash.ps1` 的 comment-based help
> 與 `test_find_git_bash_parity.py::_SEGMENT_CASES` 最後一列（`expected_excluded=False`，
> 逐字標「已知殘餘盲區、非已驗證安全」），且該列由行為表鎖強制**兩側同判**
> ⇒ 任何一側想單邊收掉它都會轉紅，不會有人靜默處理。
> **未驗事項（誠實劃界，沿用 SD round 3 的保留）**：Sysnative 在 32-bit 行程下是否真可觸達，
> 本輪仍未實測；記載僅主張「兩側一致不排除」，不主張「安全」。

PowerShell 側（原生 5.1，以檔案載具執行避免 quoting 失真）：

```
$ powershell -NoProfile -ExecutionPolicy Bypass -File <scratchpad>/probe_fgb.ps1
C:\Windows\System32\bash.exe      current_accepts=False  fixed_accepts=False
C:/Windows/System32/bash.exe      current_accepts=True   fixed_accepts=False   ← 現行判定失效
C:/Windows/System32\bash.exe      current_accepts=True   fixed_accepts=False   ← 混合分隔符亦失效
C:\MySystem32Tools\bash.exe       current_accepts=True   fixed_accepts=True    （子字串偽陽性，兩者皆正確放行）
C:\Windows\Sysnative\bash.exe     current_accepts=True   fixed_accepts=True    ← 見 §6 邊界 3
PSVersion=5.1.26100.8875
GetCommand_bash_Source=C:\Program Files\Git\usr\bin\bash.exe
```
（`current` ＝ 現行 `$c -notmatch '\\System32\\'`；`fixed` ＝ 分隔符不敏感形態 `[\\/]System32[\\/]`）

Python 側同五筆（`integration_gate_core._has_system32_segment`，逐段小寫比對）：

```
$ python <scratchpad>/probe_py.py
'C:\\Windows\\System32\\bash.exe' -> has_system32_segment = True
'C:/Windows/System32/bash.exe'    -> has_system32_segment = True     ← 與 PS 側裁決相反
'C:/Windows/System32\\bash.exe'   -> has_system32_segment = True     ← 與 PS 側裁決相反
'C:\\MySystem32Tools\\bash.exe'   -> has_system32_segment = False
'C:\\Windows\\Sysnative\\bash.exe'-> has_system32_segment = False
```

**兩語言在正斜線與混合分隔符兩筆上裁決相反，而 `test_find_git_bash_parity.py` 全綠**——
它從 PS1 regex 抽字面詞與 `bash_probe_spec.SYSTEM32_SEGMENT` 比對相等，兩側字面都是 `system32`、
完全一致；分歧藏在「怎麼比對」而非「比對什麼」。這是本 ADR 的核心診斷（§3.2）。

**可觸達性（誠實劃界）**：我這一次量測時 `Get-Command bash` 解析到 `C:\Program Files\Git\usr\bin\bash.exe`
（Git Bash，非 WSL）⇒ 本機當下**不觸發**。另一鏡在自己的 shell 內量到 `C:\WINDOWS\system32\bash.exe`
並以改 `$env:PATH` 為正斜線形態實測觸發。故本 ADR 的宣稱嚴格限定為：
**判定語意分歧已實測成立；「若 PATH 中存在正斜線寫法的 System32 項且 WSL bash 先被解析到則必觸發」為條件式結論；
真實使用者機器上該前置條件的普遍性未證實。**

### 2.5 🔴 `_normalize` 對帶 BOM 的 `.ps1` 首行註解剝不掉（量尺本身的缺陷，我實測）

```
$ python - (sample tools/*.ps1 + AISDLC_SDD/scripts/ci-gate.ps1)
ps1 sampled: 6 with BOM: 6
normalize utf-8   lines = 14      # tools/integration_gate.ps1
normalize utf-8sig lines = 13
first line utf-8 repr = '\ufeff'
```

`check_wrapper_thinness.py:249` 讀 `encoding="utf-8"`（非 `utf-8-sig`），而本 repo 的 `.ps1`
一律帶 UTF-8 BOM（`root-infra-ci` 第 2 道強制）⇒ BOM 使首行變成 `'\ufeff# …'`，
`line.lstrip().startswith("#")` 判定失敗 ⇒ **每支 `.ps1` 白算一行**，且正規化後首行是純 `\ufeff`。

三個後果，全部載入本 ADR：
1. C 案的 `D = 3526` 用它自己指名的 SSOT 算出 **3543**（兩鏡各自實測，差值恰等於受測 `.ps1` 支數）
   ⇒ 零餘裕棘輪落地當天即紅。**這是 C 案主判準被否決的直接原因。**
2. B 案 Step 3 用 `_PINNED_SHA256`（＝同一份正規化）當「等價性證明」的 oracle，
   而該 oracle 對 EOL／BOM／整行註解／`<#…#>` 說明區塊全盲 ⇒ 它證不到它宣稱的事。
3. 任何未來以 `_normalize` 為量尺的指標，對 `.ps1` 恆偏高 1 行/檔。**修法一行**（改 `utf-8-sig`
   ＋同步重釘 10 支 hash ＋加一支「BOM 不影響正規化」回歸），列 §8 交棒。

### 2.6 兩個「先例」的實測訂正

| 提案宣稱 | 實測 |
|---------|------|
| C 案：「形狀抄 `tools/check_loc_budget.py` 的『只能下調的預算』，本 repo 已有此慣例」 | 根層**沒有**該檔（`wc -l` → `No such file or directory`）；實體在 `AutoClaude/tools/check_loc_budget.py`，形狀是 `cap = baseline × TOTAL_INCREASE_LIMIT(1.20)`（實測 `total=20361 baseline=17032 cap=20438 violations=0`），baseline 可被 `--update` 覆寫 ⇒ **不是棘輪** <!-- adr-measurement-historical: R60 世代的 C 案實測快照（`--update` 可覆寫故不是棘輪，此處引的是當時的證據） --> |
| 本 repo 真正存在的棘輪先例 | `tools/tests/test_adr_xplat001_c1c2_lock.py::TestShrinkOnlyRatchet`（實查 :1013，以 `git show HEAD:<鎖檔>` 取上一版常數機械比對，docstring 逐字記載「round 2 的『shrink-only』只是檔頭的一句宣稱…SD 實測把上限往上改**不會紅**」）⇒ **R61 若要棘輪，照這支抄，不要照 check_loc_budget** |

### 2.7 A 案 `GFC` 的定義與其宣稱值不一致（我實測）

```
$ ls tools/tests/test_*.py | wc -l        →  53      # GFC as defined
$ ls tools/tests/*.py | wc -l             →  56      # 提案宣稱的「56」是這個集合
$ ls tools/tests/*.py | grep -v '/test_'
tools/tests/_ci_scan_anchors.py
tools/tests/_platform_helpers.py
tools/tests/_ps_engine.py
$ git ls-files 'tools/tests/test_*.py' | wc -l   →  43   # HEAD 追蹤數（工作樹 53 = 43 + 10 支未 commit）
```

差額的三支正是 `_` 前綴的護欄層共用模組，`GFC = len(glob('test_*.py'))` 對它們**結構性全盲**——
而 `_ps_engine.py` 恰是 Architect 唯一認可的四項真收斂之一（R60 本輪新增）。
一個「硬不變量」同時基線錯 3、且對它要擋的行為留了合法逃生門（把新鎖命名成 `_foo.py`）。

### 2.8 `run_tlc.ps1` 在 PS 5.1 拒跑；Java 21 可用（R62 等價證明的前置條件已滿足）

```
$ powershell -NoProfile -ExecutionPolicy Bypass -File tools/fsm_runtime/formal/run_tlc.ps1 -InstallOnly
REAL_RC=2      （訊息：本腳本需 pwsh 7+…替代：bash …run_tlc.sh，或五軌權威路徑 python -m tools.fsm_runtime.tlc_runner）
$ java -version
REAL_RC=0      openjdk version "21.0.10" 2026-01-20
```

意義：`run_tlc` 這一對的收斂，其「Windows 使用者仍有可用路徑」的等價證明**本機取得得到**
（另一鏡已實跑 `python -m tools.fsm_runtime.tlc_runner --module SDD_FSM` 得 rc=0／TLC_DISTINCT=855；
**該次實跑我未複驗**，僅複驗了 Java 存在與 `.ps1` 拒跑）。三案原本都因「取不到 Java」把它標未證實。

---

## 3. 決策

### 3.0 選定：**綜合案**——以 C 的「先量再收斂」為骨架，標的與分類採 A 的 Tier 模型與其三個具體標的，反位移面採 B 的 M2 洞見；**三案各自的旗艦機制全部不採用**

一句話：**本 repo 缺的不是第 N+1 個抽象層，是「未受檢的等價宣稱」從來沒有被量過**；
量了之後才知道大半的雙實作有可驗證的硬理由，而真正該收的是「治理類別掛錯」與「鎖的種類選錯」。

#### 為何骨架取 C

三案唯一的共同實證結論是 §1.3：Architect 的刻度量不到任何一案要做的事，而三者算出的「真正會動的數」
落在同一個集合。C 案最早、最完整地把這件事寫成「先立量尺 + 棘輪，再一對一對搬」，
且它的量測面（既有登記表）不需要任何新概念。骨架採它。

#### 為何不選 A（作為整案）

| A 案元件 | 處置 | 依據 |
|---------|------|------|
| Tier-1/2/3 分類、「不得放進 `autoclaude/core/ports/`」的判斷 | **採用**（§3.1~3.3） | 三鏡皆攻不倒；LOC 餘裕 77 行、`.importlinter` 只管 `autoclaude` 套件、`.sh`/`.ps1` 對 Python 無 import 邊，三項我皆複驗 |
| S3（修 Find-GitBash）+ S4（字面 parity → 行為表 parity） | **採用，S4 換載具** | §2.4 我雙語言實測缺陷成立；載具依 Windows 執行期鏡改 `native_ps51()`／`windows_with_native_ps51()`（PATH 分隔符／反斜線正規化只在原生 5.1 成立，用 `production_engine()` 會 fallback 到 pwsh 而失去鑑別力；先例 `test_nightly_interpreter_determinism.py:205/238`） |
| S8（install hooks 登記遷移） | **採用** | §2.3 四支 raw 行數實測皆 ≤100 |
| S7（ci-gate 登記遷移） | ❌ **已由 repo 現實鏡攻破，我親自複驗證偽，故不採用** | §2.2：交叉鎖強制拖進 281 行的 `.sh`，`MAX_LINES` 判 raw ⇒ 必紅；驗收字串「7 對／14 支」在該步永不可能出現 |
| 主判準 `GFC` | ❌ **已由三鏡一致攻破（定義錯 + 對 `_*.py` 全盲），不採用** | §2.7 |
| S2（`TOTAL_INCREASE_LIMIT=1.20` 的 tools/ LOC 預算） | ⚠️ **方向採用、參數與範圍全部否決**，降為 R61 設計項（§5 Phase 2-E） | 我實測 `tools/**/*.py` = 74 檔／**32,708** 行 ⇒ cap = 39,249 ⇒ **免費餘裕 6,541 行**；對照 §1.1 十分鐘 298 行的成長速率，這道「讓多寫一支鎖有代價」的閘門要好幾輪才第一次咬到人。治理契合鏡另實測 `AutoClaude/tests` = 279 檔／57,351 行同樣零預算 ⇒ 「tools/tests 是唯一沒有 LOC 預算的層」為假 |
| S5／S6（LATEST 解析樣板 10 份 → 1、frozen 正則 5 份 → 1） | **採用方向，排到 Phase 2**（§5 Phase 2-C/2-D） | 三鏡皆複驗重複為真（`grep -rln '"sdd_version.py"' tools/tests/*.py` → 10）；但必須等並行包停工（改 12 支 `tools/tests/*.py`，共用 `__pycache__` 已知互踩三次） |
| S1 的 894 測試數基線 | ❌ 錯值，不採用 | `tools/run_root_unittests.py:48` 實查 `MIN_TESTS = 845`；兩鏡各自實跑 discover 得 **916** 與 **901**（一鏡另遇 rc=1／14 errors，根因是並行包 `archive_defect_log` 缺 `_CELL_SPLIT_RE` 的半套接線）。三個數字互不相同 ⇒ 見 §6 邊界 8 與 §8 交棒。🔴 **R66 訂正**：本列與 §6 邊界 8 記載的「三值不一致」問題**已於 R60/R61 一般日常維護中解決**（詳見 §8 交棒表第 6 列），本列數字（845/916/901）僅為 R60 當下的史料快照，逐字保留不改，現況請一律以 `tools/run_root_unittests.py` 的 `MIN_TESTS` 現查為準（符號名錨；行號會漂移，`DEF-200-259` 落地時把本列這句祈使指示的行號錨換掉，同列前半「實查」字樣屬 R60 史料，逐字保留），勿沿用本行寫死數字 |

#### 為何不選 B

| B 案元件 | 處置 | 依據 |
|---------|------|------|
| M1/M2/M3 量尺批評（「檔數是錯的量尺」、M2＝換地方複雜的偵測器） | **採用**，M2 改寫為 `AC`（§4.2） | 三鏡皆認可；且 M2 定了提出者自己的罪（spec 寫死 `AISDLC_SDD_v0.30` 本身就是一枚 M2 常數） |
| 規則 3（兩平台 smoke 與 pre-push 直跑 pytest 不得被吸收） | **採用並升格為 Tier-4**（§3.4） | 形態論證正確且三鏡一致；靜態渲染能證明「殼長對了」，永遠不能證明「殼跑起來對」 |
| `init_project` 硬理由訂正 | **採用**（§3.3） | 兩鏡各自實測 `git ls-files \| grep -c '^AISDLC_v'` → 0、in-repo 零程式消費者 ⇒ 真正的硬理由是「與上游 repo 分歧 + Copy-on-Evolve 只覆蓋 1/30」，不是「遠端 one-liner 自足性」 |
| `gen_shells.py --check` 取代 `check_wrapper_thinness` | ❌ **已由 repo 現實鏡攻破（dominance 實測 0/1，`gen --check` 是恆真式），故不採用** | 突變＝把迴圈寫進 spec ⇒ 兩邊同時含迴圈 ⇒ 比對恆等、`--check` 全綠；舊鎖 `_FORBIDDEN` 命中 `['foreach (']` 即紅。依 B 案自訂的 rule 2（M/N 須 100%），Step 5 的「−1109 行」歸零 |
| Step 3 的 oracle（`--print-sha256` 對 `_PINNED_SHA256` 全中） | ❌ **已由 Windows 執行期鏡攻破，我獨立複驗成因，故不採用** | §2.5：該 pin 是正規化 hash，對 EOL／BOM／`<#…#>`／文案全盲。Windows 鏡另實測 banner 插入後「pin 仍綠、逐位元不同」⇒ Step 2（逐位元）與 Step 3（pin 對帳）對同一件事給相反答案 |
| 生成物入庫 + banner（Step 7/8 動 `AISDLC_SDD_v0.30/`） | ❌ **已由治理契合鏡攻破，不採用** | banner「勿手改，改 spec 後 `--write`」會被 Copy-on-Evolve 逐版**複製並凍結**，而在凍結版執行 `--write` 正是鐵律禁止的動作 ⇒ 每升一版固化一份「叫人做被禁止的事」的檔案；另 spec 寫死 `AISDLC_SDD_v0.30` 違反 `tools/_script_scan_surface.py:48-51` 與 `sdd_version.py` 明文的「呼叫端不得再自行實作 LATEST 解析」 |
| 「殼形狀可由少量參數推導」這個能力本身 | **保留為 R62+ 候選，但角色改為偵測器不是獨裁者** | 若 renderer 能證明「10 支殼全部位元可由 5 個受鎖參數 + 固定模板推導」，則 `--check` 紅燈的語意是「有人在殼裡放了模板容納不下的形狀」——那是形狀鎖，比位元鎖強。**前提：`MAX_LINES` 與 `_FORBIDDEN` 不得退場**（兩者與「位元相同」正交，生成不覆蓋） |

#### 為何不選 C（作為整案）

| C 案元件 | 處置 | 依據 |
|---------|------|------|
| 「先量再改」框架、`--print-collapse` 逐對報表、形狀 A/B/C 分類、「形狀 C 的 reason 必須非空且含硬理由關鍵詞」斷言 | **採用**（§4.3、§5 Phase 1-C） | 正面命中 Scan-H 判準 #3「不得寫死可由程式現查的數字」 |
| 步驟 1(a)：4 組「異名對等品」由 reason 散文升為字典 + stale 自檢 | **採用**（§5 Phase 1-C） | ΔD=0、風險低、把既有事實資料化 |
| 步驟 2：刪 `run_tlc.ps1` | **採用方向，排 Phase 2**（§5 Phase 2-A） | §2.8 前置條件已滿足；但治理鏡實測 `ONBOARDING.md:383` §9 有一列以「改用 **v0.30 對應檔**」為 29 支凍結版無 BOM 缺口的緩解方案 ⇒ **刪檔會斷那條救生索，且 C1/C2 機械鎖抓不到**（它只驗 DEF-ID 出現在 §9，不驗語意）。故 touch 清單必須含 ONBOARDING.md §9，且該檔正被並行包修改 |
| 主判準 `D`（雙實作邏輯質量）＋ `_DUAL_IMPL_LINE_CEILING = 3526` 零餘裕棘輪 | ❌ **已由兩鏡攻破（D 用它自己的 SSOT 算出 3543），且我獨立複驗成因，故不採用** | §2.5 BOM；另：零餘裕 × 已接 pre-push ⇒ repo 現實鏡實測近 40 個碰到這些腳本的 commit 有 **34 個淨增行**，而「只准往下調」自己封死了唯一出路 |
| 「形狀抄 check_loc_budget 的只能下調預算」 | ❌ 先例不存在，不採用 | §2.6 |
| bug-injection 選 `tools/integration_gate.ps1` 當注入標的 | ❌ 載具選錯 | 該檔本身就在 `_PINNED_SHA256` 十支釘選內 ⇒ 插行會同時打翻 hash，無法歸因是新閘門抓到的。有鑑別力的標的必須落在**未被 hash 釘選**的那 8 對 |

---

### 3.1 Tier-1｜CLI port（bootstrap 之後的 capability）

- **契約**：一支 Python 模組 + argparse 子指令。**契約面是 argv 進、exit code + 結構化 stdout 出，不是 import。**
- **adapter**：每語言一支薄殼，只做 argv 搬運與 rc 原樣傳遞。
- **活體先例（照抄，不另創風格）**：`tools/git_hooks_install_common.py`（4 子指令：`assert-not-linked-worktree`／
  `get-hooks-dir`／`assert-hooks-present`／`check-installed`）＋ `tools/lib/git_hooks_install_common.sh`／
  `GitHooksInstallCommon.ps1` 兩個 adapter ＋ 4 個產品文案殼。
- **強制機制**：`check_wrapper_thinness._PINNED_SHA256` 正規化 hash 釘選（第一訊號）＋ `MAX_LINES=100`
  （第二訊號）＋ `_FORBIDDEN` 關鍵字並聯（第三訊號，R60 起刻意不縮排進 hash 的 `if` 內）
  ＋ `check_script_parity._THINNESS_ENROLLED` 鍵集合交叉鎖。
- 🔴 **納編硬前置條件（本 ADR 由 §2.2 實測新增）**：`_THINNESS_ENROLLED` 的鍵是 **stem**，交叉鎖會把
  同名 `.sh` 與 `.ps1` **兩側**一併要求進 `_PINNED_SHA256`，而 `MAX_LINES` 判 **raw** 行數。
  ⇒ **納編前必須先跑 `wc -l` 確認兩側 raw 皆 ≤ 100**。這條就是 S7 死在哪裡，寫下來避免下一輪重犯。
- 現況成員：5 對（`dev_start`／`bootstrap`／`integration_gate`／`local_ci_gate`／`run_act`），10 支殼全數釘選。

### 3.2 Tier-2｜spec port（bootstrap 之前的 capability，**實作數不可減**）

- **契約**：一份 Python 規格模組，**必須同時收「資料」與「判定規則」**——現況只收資料，這就是缺口（§2.4）。
- **adapter**：每語言恰一份實作，各自讀同一份規格。
- **先例**：`tools/lib/bash_probe_spec.py`（該檔 docstring 自述執行邏輯刻意保三份，
  「以維持三份回歸鎖彼此獨立的鑑別力」）。
- **成員（第三份由治理鏡指出、我獨立複驗：`grep -n '_has_system32_segment' AISDLC_SDD/scripts/bash_probe.py` → `:41 def _has_system32_segment`，且該檔 `:38` 已 `import bash_probe_spec as _spec`；A 案原只算 2 份）**：
  - `real_python_candidate`（WindowsApps 空殼判定）— **4 份**：`tools/lib/windowsapps_guard.sh`、
    `tools/lib/WindowsAppsGuard.ps1`、`tools/bootstrap_core.py`、
    `AutoClaude/autoclaude/execution/pre_run_validator.py`。bootstrap 悖論已由
    `CrossPlatform_Scan_Dimensions.md` §「WindowsApps guard 三語言等價實作為何不可收斂」定案，
    **不得重辯**；第 4 份的成因是 `autoclaude` 可獨立 pip 安裝、不得依賴 monorepo 根層 `tools/*.py`。
  - `git_bash_locator` — **3 份**：`tools/lib/Find-GitBash.ps1`、`tools/integration_gate_core.py::find_git_bash`、
    `AISDLC_SDD/scripts/bash_probe.py`（含 `_has_system32_segment`，且已有自己的偽陽性測試）。
- 🔴 **強制機制改為行為表 parity（餵同一組輸入給各語言實作、比對裁決），取代現行的字面 parity。**
  理由是 §2.4 實測：字面完全一致、鎖全綠，而底下藏著兩語言裁決相反的活缺陷。
  **字面比對型 parity 鎖自本 ADR 起不計為機械釘選。**
- 這條同時是對 `CrossPlatform_Scan_Dimensions.md` §93 那節定案折衷（「資料抽 SSOT + 機械 parity 鎖」）的
  **補訂**：它只收斂了資料，沒收斂**判定語意**；而同一盲區在兩個獨立 capability 上同時出現
  （`-notmatch '\\System32\\'`、`-notlike '*\WindowsApps\*'`，bash 側兩者皆有 `tr` 正規化、PowerShell 側皆無）
  ——不是巧合，是缺契約的系統性後果。

### 3.3 Tier-3｜OS 原語（不可收斂，**明文封頂，禁止未來輪重辯**）

比照 `CrossPlatform_Scan_Dimensions.md` 對 WindowsApps guard 的做法（該節開頭逐字寫「每一輪的
Architect 都會把它重新列為候選發現、再逐一論證掉」），本節把下列六類**一次性封頂**：

| # | 原語 | 為何不可收斂 |
|---|------|-------------|
| 1 | launchd plist／`plutil -lint`／`launchctl` ↔ `New-ScheduledTaskSettingsSet`／`Register-ScheduledTask` | 無共同 API；且 cmdlet 參數名與物件屬性名極性相反（`-AllowStartIfOnBatteries` ↔ `DisallowStartIfOnBatteries=False`，DEF-101-249 真機才炸出來） |
| 2 | 在**呼叫端 shell 內**啟用 venv | 子行程改不了父 shell 環境（盤點者實測 `export DEMO_VAR=parent` → python 內改 → 退出後父 shell 不變） |
| 3 | Python 接手前的輸出改道（`exec > >(tee -a …)`） | 必須在 Python 起來之前完成 |
| 4 | PowerShell 原生 `-WhatIf`（`SupportsShouldProcess`） | Python 契約只能決定「要不要真的執行」，給不出 PowerShell 的 `-WhatIf` 語意 |
| 5 | container 內執行（`AutoClaude/tools/run_mutmut_in_docker.sh`） | 由 `docker run python:3.11-slim bash …` 送進 Linux container；container 內不會有 PowerShell |
| 6 | 遠端 one-liner 自足性（`init_project`） | ⚠️ **理由訂正**：兩鏡實查 `git ls-files \| grep -c '^AISDLC_v'` → **0**、in-repo 零程式消費者、廣告網址指向另一個 GitHub repo ⇒ **真正的硬理由是「與上游分歧 + Copy-on-Evolve 只覆蓋 1/30」，不是自足性**。處置不變（不收斂），但**下一輪若要重審，第一件事是驗那個遠端入口是否還活著，別再引用錯理由** |

契約只能覆蓋它們的**周邊**（路徑解析、四能力表、exit code 語意、文案）；OS 呼叫序列原樣留在殼裡。

### 3.4 Tier-4｜**明文禁止收斂**（B 案 rule 3 升格；本 ADR 新增類別）

| 成員 | 為何禁止 |
|------|---------|
| `tools/macos_smoke_local.sh`／`tools/windows_smoke_local.ps1` | 它們**就是**驗證載具。判定合流到單一 Python 核心 ⇒ 核心壞掉時兩平台同時假綠，與 R12 QA-2「兩訊號合流即單點化」直接衝突。另 `windows_smoke_local.ps1` 自 DEF-101-511 起偵測 `$env:MSYSTEM` 即拒跑（經 Git Bash 呼叫會在非 ASCII 路徑產生假紅：實測 PASS=11 FAIL=2 vs 原生 PASS=12 FAIL=0）⇒ 連「由 Python 統一啟動」都不行 |
| dispatcher pre-push AutoClaude leg 直跑 pytest | `ONBOARDING.md:150` 逐字「刻意不經 local_ci_gate，勿改為經其呼叫——兩訊號合流即單點化，R12 QA-2 紀律」 |
| `AutoClaude/tools/run_local_nightly.{sh,ps1}` 的心跳檔前 2 行 | `run_local_nightly.sh:187-190` 逐字「🔴 前 2 行格式為三站點契約（`dev_start.py` mtime 讀取／`install_mac_nightly.sh --status`／本函式寫入），絕不可變」 |

**上限只能是**「共用清單與掃描面、各自保留獨立執行與判定」。

### 3.5 誰依賴誰 / SSOT 是誰

```
tools/lib/*（無相依，只靠 stdlib）
  ← 根層 tools/*_core.py、AutoClaude/tools/*、AISDLC_SDD/scripts/*
    ← 各語言薄殼（.sh / .ps1）
```
單向，零反向依賴。`autoclaude/` 套件**不**依賴 `tools/lib/`（維持 pip 邊界），其重複實作
（`pre_run_validator._is_windows_apps_alias_stub`）以 Tier-2 行為 parity 鎖納管，**不做 import 收斂**。

| 層 | SSOT |
|----|------|
| Tier-1 業務邏輯 | 各 `*_core.py`／`*_common.py`（5 支 + `git_hooks_install_common.py`） |
| Tier-2 資料＋判定規則 | `tools/lib/bash_probe_spec.py`（**須擴充為含判定規則**） |
| 掃描面 | `tools/_script_scan_surface.py`（LATEST 路徑刻意不列常數，動態解析） |
| LATEST 版本解析 | `AISDLC_SDD/scripts/sdd_version.py`（明文「呼叫端不得再自行實作」；現有 10 份 `tools/tests` 樣板違反此條，Phase 2-C） |
| PowerShell 引擎挑選 | `tools/tests/_ps_engine.py`（5 種語意各一支具名述詞） |
| 登記表 | `tools/check_script_parity.py` 四張表 + `tools/check_wrapper_thinness.py::_PINNED_SHA256` |

---

## 4. 可機械追蹤的下降判準（本 ADR 的核心）

### 4.1 主判準 UEP（未受檢等價平面）—— 閘門可跑

```bash
python - <<'PY'
import sys; sys.path.insert(0, "tools")
import check_script_parity as P
print("UEP =", len(P._EXEMPT_PAIRS))
PY
```

**語意**：有成對檔（或已知有第二實作）、但**沒有任何機械守門阻止它長回／漂移**的語意項目數。
`_EXEMPT_PAIRS` 是「決策豁免」＝零守門；`_TLC_TRACK_ENROLLED`（已退場，見 R65 更新）曾是
「已知曾漂移，靠客製鎖看著」這一類的唯一成員——🔴 **R65 更新**：該成員本身已於 Phase 2-A
升級為 hash 釘選（`_LATEST_THINNESS_ENROLLED`，與 `_THINNESS_ENROLLED` 同語意、不計入 UEP），
`_TLC_TRACK_ENROLLED` 這個分類因此整條退場、公式不再有該項，UEP＝`len(_EXEMPT_PAIRS)`。

| | 值 | 取得 |
|---|---|---|
| **當前基線** | **8**（`_EXEMPT_PAIRS`=7 + `_TLC_TRACK_ENROLLED`=1） | 上列指令，2026-07-29T00:55:08Z，HEAD `e3a5c53` |
| **R61 目標** | **≤ 6** | Phase 1-B（S8 兩對移出）|
| 🔴 **R61 實測（已達成）** | **6**（`_EXEMPT_PAIRS`=5 + `_TLC_TRACK_ENROLLED`=1） | Phase 1-B 已落地：`install_git_hooks`／`install-hooks` 兩對遷入 `_THINNESS_ENROLLED`；上列指令 2026-07-30 工作樹重跑，詳見 `docs/06_quality/CrossPlatform_R61_Architect_Evidence.md` |
| **R62+ 目標** | **≤ 4** | Phase 2-A（run_tlc）＋ Phase 2-B（ci-gate，需 signoff） |
| 🔴 **R65 實測（Phase 2-A 已達成）** | **5**（`_EXEMPT_PAIRS`=5，`_TLC_TRACK_ENROLLED` 已整條退場） | `run_tlc.{sh,ps1}` 降為委派 `tools.fsm_runtime.tlc_runner` 的薄殼，原客製鎖退場並升級為 hash 釘選；上列指令 2026-07-31 工作樹重跑，詳見 §5 Phase 2-A 列 |
| **地板（可辯護殘留）** | **4** | `run_local_nightly`（R11 D1 拍板兩側語意刻意不同）／`init_project`（§3.3 #6）／`install_post_commit`／`run_self_evolution`；Phase 2-B（ci-gate，需 signoff）落地後可達 |

🔴 **R74 明說一件此前只能靠人拼出來的事：本階梯的最後一階在結構上不可達。**
UEP 自 R65 起停在 **5**，連續 8 輪 ΔUEP＝0（逐輪三元組見 §4.3.1）。而 `≤ 4` 這一階的唯一路徑
是 Phase 2-B（`ci-gate.ps1` fallback 刪除），它明文**需使用者／PM signoff**，回執容器是 §8.1
——那張表自 R67 建立至今**仍是空表**（item 7／8 自 R60 起零回執）。
兩件事合起來的後果：**任何以「UEP 是否下降」為唯一通過判準的掃描維度，其通過條件不在工程側**
——不是沒人做，是做不到（唯一那一步卡在一份不存在的回執）。`CrossPlatform_Scan_Dimensions.md`
的 Scan-H 正是這種維度，故該處已於 R74 改寫（見該檔 Scan-H 段）。

**可達的替代判準（不需 signoff）**：把 Scan-H 的通過條件由「ΔUEP < 0」改為
**「三元組（UEP／AC／GLC）由機械物一次取齊且不退化」**——具體三款見 §4.3.1 R75 裁決。
理由：UEP 的地板 4 是 §4.3／§3.3 明文論證過的**可辯護殘留**，把「已抵達可辯護地板」判成
「維度未通過」會逼出兩種壞行為——把可辯護的列硬刪（本節開頭已警告過「UEP 下降只是把列刪掉」），
或整條維度被當噪音關掉。**要重開 `≤ 4` 這一階，先取得 §8.1 的回執，不是先改工程。**

🔴 **R92 掌舵者裁決（`DEF-101-802`② 的明文化，政策而非缺陷）**：末階 `≤ 4` 的唯一路徑
Phase 2-B **必須**取得掌舵者 signoff 才可執行——**空的 §8.1 回執容器＝未通過，不得以
「容器長年為空」為由自動放行或降級該閘**。上段 R74 所述「結構上不可達」自本裁決起改讀為
「**刻意由掌舵者把關**」：這不是待修的結構缺陷，是政策。可達的替代判準（上段三元組）維持
可用，Scan-H 等掃描維度一律走替代判準，不得回頭以 ΔUEP 為唯一通過條件。本段是該政策的
唯一權威落點（護欄層 .py 依 LOC 淨額紀律不再複寫一份）。

🔴 **R75 訂正上一版替代判準的第一款（它自己也不可達，且不可達的形態與它要治的病同型）**：
R74 版第一款要的是「三元組**逐輪登記**完整」，承接者是人——每輪收尾把三個數字手抄進 §4.3.1
的表。而 §4.3.1 的登記自 R69 之後就停了，其後連續數輪零登記 ⇒ 該款在寫下的當輪即不成立。
更關鍵：它與 §9.1 邊界 (d-2) 直接衝突——那條逐字記載 §4.3／§4.3.1 的量測數字**沒有機械承接
者**，而 ARCH-R67R2-01 在 §4.3.1 抓到的正是一個當輪就失真的手抄常數，當時的處置是移除常數、
改指現查指令。**一個要求人逐輪製造「必然過期的手抄常數」的通過判準，等於把本 ADR 在治的病
寫成入場費。** R75 起該款由機械物承接、手抄登記廢除，見 §4.3.1。

**對偶判準（必須同時上升，否則 UEP 下降只是把列刪掉）**：

| 指標 | 基線（實測） | R61 目標 | 🔴 R61 實測（已達成） |
|------|------------|---------|----------------------|
| `len(_THINNESS_ENROLLED)` | 5 | ≥ 7 | **7** |
| `len(_PINNED_SHA256)` | 10 | ≥ 14 | **14** |

兩者今天就在 `check_script_parity` 的「thinness 交叉鎖」那一行同時 print（實測逐字
「✅ thinness 交叉鎖：5 對薄殼登記與 10 支 hash 釘選鍵集合一致」），零新增度量檔即可逐輪追蹤。
R61 落地後同一行印「✅ thinness 交叉鎖：**7 對**薄殼登記與 **14 支** hash 釘選鍵集合一致」
（`python tools/check_script_parity.py` 逐字輸出，2026-07-30 工作樹實測，rc=0）。

🔴 **為什麼不用 Architect 原本指定的「13 對 + 18 支單邊」**：§1.3——那個數數的是檔案成對存在，
本 ADR 全部十餘個標的做完之後它仍是 `13 + 18`（唯一能減的 `run_tlc` 因文件追溯鏈選擇薄殼化不刪檔；
`verify_traceability.sh` 經兩鏡實查有使用者面 SOP 指令 `bash …/verify_traceability.sh docs` 與四處
README 列名，**不是死碼、不可歸檔**）。UEP 是同一件事的可觀測投影。

### 4.2 反位移判準 AC（描述性常數登記筆數）—— 擋「換個地方複雜」

```
AC = |_PINNED_SHA256| + |_THINNESS_ENROLLED| + |_EXEMPT_PAIRS|
   + |_SINGLE_SIDED_EXEMPT| + |_LATEST_PINNED_SHA256| + |_LATEST_THINNESS_ENROLLED|
   + |_MIN_EXTRACT_COUNTS|
```

**基線＝42**（10 + 5 + 7 + 18 + 1 + 1，實測，同一支指令印出）。

🔴 **R65 訂正（四方複審 MAJOR）**：`_TLC_TRACK_ENROLLED` 已隨 run_tlc.{sh,ps1} 薄殼化
整條退場（見 §4.1「已達成」列），AC 公式改以 `_LATEST_PINNED_SHA256`／
`_LATEST_THINNESS_ENROLLED` 兩張新表接手其「描述性常數登記」角色（同 §5 Phase 2-A
說明）。

🔴 **本輪（E-11）訂正：本段不再登載 AC 現值與各分項筆數，一律現查**——
```
python tools/check_script_parity.py --print-collapse     # 前兩行即 UEP／AC，其下逐項列出七張表的筆數
```
被拿掉的是**兩個會漂的常數**：此處原先寫死的 AC 值與 `_SINGLE_SIDED_EXEMPT` 筆數，
在 R76 刪掉一支真孤兒（`reschedule_g0_gatecheck.ps1`）之後**同一輪就過期了**——
`tools/tests/test_adr_xplat001_c1c2_lock.py` 的 `_FROZEN_SCAN_H_AC` 那一家由
`test_the_frozen_pair_matches_the_live_values` 逐字綁著現況、自動跟著下修，
而本段這一家沒有任何機械物在看。**同一份知識住兩個家、只有一個家被鎖**，
正是本 ADR §8 表頭規則 3（完成判準欄禁寫死量測常數）要治的形態在**規則自己那一節之外**的復發；
守該規則的 SC-3 只掃 §8，掃不到 §4.2。權威值只有一個家：上面那條指令；
它與 `_FROZEN_SCAN_H_AC` 的一致性由該鎖強制（多退少補都紅）。

「描述性常數」＝存在的唯一目的是「描述另一個檔案現在長什麼樣」的登記項。
B 案的 M2 只挑了會歸零的子集（11）；本 ADR 用**誠實的全集**。

**判定規則（三條，缺一即駁回該步）**：
1. **ΔUEP < 0**。新增一支 `tools/tests/*.py` 不會讓任何 `.sh`/`.ps1` 少一份未受檢宣稱 ⇒ ΔUEP ≡ 0
   ⇒ 「一個 finding → 一支鎖」在這把尺上**得分恆為 0**。這就是把 Architect 的評語變成算式。
   🔴 **R67r2 射程宣告（回應 ARCH-R67-06，不動算式）**：本條是**駁回規則**——它只裁決
   「這一步能不能計入*收斂成果*」，**不是全輪工作的計分板**。ΔUEP＝0 的輪次可以完全正當
   （例：R67 的工作面是治理文件前提過期與護欄層缺陷修復，兩者都不在 UEP 定義域內，見 §4.3.1）。
   把本條讀成「ΔUEP＝0 ⇒ 本輪無價值」是誤讀；反過來，**也不得**因為某輪工作量不到就主張
   擴充 UEP 定義去涵蓋它（§4.3.1 立場 1 已明文否決）。
2. **AC 允許因「零守門 → hash 釘選」的類別升級而上升**（S8 預期 42 → 46：`_EXEMPT_PAIRS` −2、
   `_THINNESS_ENROLLED` +2、`_PINNED_SHA256` +4），但**每一筆上升必須在同一 commit 內具名對應一筆
   UEP 下降**。UEP 不降而 AC 上升 ⇒ 判定「換個地方複雜」，該步作廢、不計為收斂成果。
3. **鎖的退場必須過注入矩陣（dominance test）**：要刪的每一支既有鎖的每一條斷言，逐一構造它原本
   能抓到的突變，證明新機制在**同一個突變**上也紅。M/N < 100% 者，那 N−M 條斷言保留，
   **不准以「新機制更根本」為由籠統刪掉**。
   ⚠️ 並補一條**反向** dominance（Windows 執行期鏡的貢獻）：**舊鎖刻意綠 → 新機制不得紅**。
   否則像 `test_comment_only_change_does_not_trip_hash` 這種**設計上的自由度**
   （該檔 docstring 逐字承諾「註解／說明文字調整不觸發（正規化吸收）」）會被靜默沒收而量尺全看不到。

### 4.3 GLC（護欄層行數）—— **報表，不設上限**

```bash
ls tools/tests/*.py | wc -l                                    # 檔數（含 _ 前綴共用模組）
python -c "import pathlib;t=list(pathlib.Path('tools/tests').glob('*.py'));print(sum(len(p.read_text(encoding='utf-8',errors='replace').splitlines()) for p in t))"
```

基線：**見上列指令的現查值，本節刻意不寫死行數**。

🔴 **原基線「56 支／25,092 行（2026-07-29T00:55:37Z）」已作廢，且是依本節自己的規則作廢的**
（R60 round 3 Architect `ARCH-R60R3-03` 命中，Pkg-E 複驗成立）：

- 該數取自 §1.1 在 HEAD `e3a5c53`、`git status --porcelain | wc -l` = **81**（兩包並行修復進行中）
  的量測。依本節下方「唯一規則」，**跨時點量測無效** ⇒ 它從寫下的那一刻起就不是合格基線。
- 同一個「56 支」在三處被寫成三個不同行數：`DEF-101-565` 寫 23,329、本節原寫 25,092、
  Architect 與 Pkg-E 各自在 HEAD `796c7a6` 實測 **26,286**。**集合相同而行數不同**，正是
  §1.1 已經診斷過的那個現象——而它發生在宣告該病的文件自己身上。
- Pkg-E 實測（HEAD `796c7a6`，上列兩道逐字指令，同一秒連量兩次皆同值）：

  ```
  $ git status --porcelain -- tools/tests/          # 量測面乾淨性取證：空輸出
  $ ls tools/tests/*.py | wc -l
  56
  $ python -c "import pathlib;t=list(pathlib.Path('tools/tests').glob('*.py'));print(sum(len(p.read_text(encoding='utf-8',errors='replace').splitlines()) for p in t))"
  26286        # REAL_RC=0；緊接著重跑一次仍為 26286
  ```

- 🔴 **同一個 session 內，本規則又被實地驗證了一次**：Pkg-E 完成上列量測後繼續作業約數十分鐘，
  期間並行包寫入 `tools/tests/`（`test_adr_xplat001_c1c2_lock.py`／`test_doc_loc_baseline_freshness_r60.py`／
  `test_platform_neutral_paths.py` 轉為未提交變更）。**同一個 HEAD `796c7a6`、同一台機器**重量：

  ```
  $ git status --porcelain -- tools/tests/          # 3 支檔已髒 ⇒ 依本節規則，此次量測不得作為基線
  $ python -c "…同一道指令…"
  56 files 27369 lines                              # 檔數仍 56，行數 26,286 → 27,369（+1,083）
  ```

  **檔數 56 三次量測完全不動、行數三度不同。** 這正是 §1.1 的現象在 round 3 的重演，
  也是「GLC 只能同 commit 前後配對比較、且量測面必須乾淨」這條規則的最新實據。

**⇒ 本節此後不再登載任何行數常數。** 要引用 GLC 一律跑上列指令現查；要比較就照下方唯一規則
在同一個 commit 上前後各量一次。任何文件（含帳本）若要寫下 GLC 數字，必須同時寫下
「HEAD sha ＋ 量測時點 ＋ 當時 `tools/tests/` 是否乾淨」三者，否則該數字不可被引用為基線。

**本 ADR 刻意不對 GLC 設任何上限**，並明文否決兩種上限：
- A 案的 `TOTAL_INCREASE_LIMIT=1.20` ⇒ §2.6/§3.0 實測 6,541 行免費額度＝好幾輪內收不到代價；
- C 案的零餘裕棘輪 ⇒ repo 現實鏡實測 34/40 個相關 commit 淨增行，會優先咬住它宣稱要保護的
  那類跨平台加固，而「只准往下調」封死了唯一出路。

**唯一規則**：GLC 必須在**同一個 commit** 上前後各量一次，跨時點／跨並行包比較無效（§1.1 實測依據）。

> **R60 round 3 訂正（Pkg-E）——「乾淨」指的是量測面，不是整棵樹**：原規則搭配 §2 的
> `git status --porcelain | wc -l` 記法，實務上被讀成「整個工作樹必須乾淨」。那個門檻在本 repo
> 幾乎永遠達不到（並行包、`.perf_baseline.toml` 這類自動寫回的檔），結果是規則被繞過而非被遵守。
> **正確判準：量測面 `tools/tests/*.py` 內零未提交變更即可**——GLC 只讀這 56 支檔，樹上其他檔
> 髒不髒對這個數字沒有因果影響。Pkg-E 本次即在 `git status --porcelain` = 4 但
> `git status --porcelain -- tools/tests/` = **0** 的條件下取得 26,286，並連量兩次同值。
> 取證指令：`git status --porcelain -- tools/tests/`（**空輸出**＝該次 GLC 可作為基線）。
真正的預算設計列 **Phase 2-F**，並在該處寫明具名要求（含 `AutoClaude/tests` 為何不納管的劃界；
該樹行數一律走 §8.2 M-1 第三道指令現查，本節不再登載）。
<!-- R67r2 訂正（ARCH-R67-05(a)）：本句原寫「Phase 2-E」，指的卻是 §5 Phase 2 表的
     BOM 修復列（2-E），而 LOC 預算實際列在 2-F；§8 item 7 的依據欄一直寫的是「§4.3／Phase 2-F」
     ⇒ 全檔僅本句指錯。R67 對本檔做過近千行重寫仍未命中，因為既有的各條不變式全部是
     「字面壞形態」比對，對「內部交叉引用是否解析得到」零覆蓋——該缺口已列入 §8 item 14 判準 (d)。 -->

### 4.3.1 逐輪判準三元組（R67r2 新增：UEP／AC／GLC 同時登記，回應 ARCH-R67-06）

> **為何新增**：R67 四方複審 round 1 實測出一個此前無處可記的事實——本輪 ΔUEP＝0、ΔAC＝0，
> 而護欄層行數**單輪顯著成長**（現查值見下表 Δ 行，一律以上列指令對兩側各跑一次相減取得）。
> 三個數字分開看都「正常」，合起來才顯示出
> 「本輪的主要工作完全落在 §4 判準組合的定義域之外」。既有 §4.1／§4.2／§4.3 三節各自登記
> 自己那一個數，**沒有任何一節要求三者同時出現**，於是這個組合永遠不會被看見。

**現查指令（三個數必須同一次、同一個 HEAD 取得）**：

```
python tools/check_script_parity.py --print-collapse | grep -E '^(UEP|AC)='   # UEP／AC
git status --porcelain -- tools/tests/                                        # GLC 量測面乾淨性
ls tools/tests/*.py | wc -l                                                   # GLC 檔數
python -c "import pathlib;t=list(pathlib.Path('tools/tests').glob('*.py'));print(sum(len(p.read_text(encoding='utf-8',errors='replace').splitlines()) for p in t))"
```

🔴 **R75 裁決：逐輪「手抄登記」廢除，改由機械物承接。本節此後不再要求任何人抄任何數字。**

**廢除的對象**：R67r2 建立本節時，承接方式是「每輪收尾把 UEP／AC／GLC 抄成一列新表列」；
R74 又把「三元組逐輪登記完整」寫成 `CrossPlatform_Scan_Dimensions.md` Scan-H 通過判準的第一款。

**為何廢除（三條實據，不是嫌麻煩）**：
1. **自然實驗已經判過了**：本節自建立至今只有下面兩組配對量測（R67／R69），其後連續數輪
   零登記，而缺席**不會讓任何東西轉紅**（同 §6 邊界 1 覆蓋表缺列的形態）。R74 在治覆蓋表
   那一半時上了 `§9.1 SC-10`，卻把本節這一半留成散文交棒 ⇒ **同一個病治了一邊，而留下的
   那邊剛好就是新判準本身**。把同一個承接者（人）再指派一次，是拿已被證偽的方案重來。
2. **手抄本身就是本 ADR 在治的病**：§9.1 邊界 (d-2) 逐字載明本節的量測數字沒有機械承接者，
   而 ARCH-R67R2-01 在本節抓到的就是一個「量測 → 寫進文件 → 同輪後續波次讓它失真」的常數，
   當時的處置是**移除常數、改指現查指令**。要求逐輪手抄，等於把那次處置反向執行。
3. **抄的內容本身已被本節自己判為不合格資料**：下面兩組配對量測的段首都逐字寫著「量測面髒
   ⇒ 依 §4.3 唯一規則本組數字不得作為新基線」，而 GLC 行數欄從一開始就不寫值、只寫「見上列
   指令對兩側各跑一次」。⇒ 這個儀式在**最順利**的情況下產出的也是自陳不可用的資料。

**替代的承接者（機械物，R75 落地）**：`tools/tests/test_adr_xplat001_c1c2_lock.py::
TestScanHTripletIsTheLiveCriterion`。它做四件事：
- (a) **三元組一次取齊並印出單行報表**（UEP／AC 走生產碼 `check_script_parity` 的同一份計算，
  GLC 走上列指令的同一個 glob）⇒ 本節建立時要的「三個數字同時出現」由此承接，頻率從
  「每輪一次、靠人記得」變成**每次跑根層閘門一次**；
- (b) **UEP 不得上升**（凍結對 shrink-only；刻意不要求下降——§4.1 的地板是可辯護殘留）；
- (c) **AC 上升時必須同時有 UEP 下降**（§4.2 判定規則 2 的逐字機械化；規則 2 明文允許的
  「類別升級帶動 AC 上升」另有對照組測試護著，避免把「不計為收斂成果」超譯成「禁止」）；
- (d) **凍結對必須等於現況**（多退少補都紅）＝自緊，避免餘裕累積成破口（形狀同
  護欄層棘輪 `guard_line_problems()` 的 `[基準過時]` 那一款；🔴 R78 ARCH-03 訂正：
  原文指名的 `test_frozen_guard_count_matches_the_worktree` 隨 R77 檔數棘輪一併移除，
  已是幽靈引用）。

⚠️ **不變的部分（不要順手一起改掉）**：GLC 仍是**報表、不設上限**（§4.3 已用兩組實測否決兩種
上限設計，該論證不重辯）；要取**基線級** GLC 仍須照 §4.3 唯一規則——同一個 commit 前後各量
一次、且量測面 `tools/tests/` 零未提交變更。機械物只保證「三元組算得出來且不退化」，
**不保證**它算出來的任何一次數字具備基線資格，兩者別混。

**下面兩組配對量測就地保留為史料**（R67／R69）；本節此後**不再新增表列**。要看今天的三元組，
一律跑上列現查指令，或讀上述機械物的報表行。

**R67 配對量測**（HEAD `1cbe9fd` 前後配對，2026-08-01 macOS `Darwin 25.5.0`；
🔴 **量測面髒（`git status --porcelain -- tools/tests/` 非空）⇒ 依 §4.3 唯一規則本組數字
不得作為新基線**，僅作本輪前後對照）：

| 判準 | HEAD `1cbe9fd`（git 物件重建） | 工作樹（R67 收輪前） | Δ |
|---|---|---|---|
| UEP | 5 | 5 | **0** |
| AC | 48 | 48 | **0** |
| GLC 檔數 | 56 | 56 | **0** |
| GLC 行數 | 見上列指令對兩側各跑一次 | 同左 | **見上列指令對兩側各跑一次相減** |

**R69 配對量測**（HEAD `375f291` 前後配對，2026-08-02 macOS `Darwin 25.5.0`；量測面同樣**髒**
⇒ 同上，不得作為新基線。⚠️ 本輪是**多波次**修復輪，量測當下仍有其他包在動同一棵樹——這正是
下表 GLC 行數欄不寫死數字的直接理由，見表下 R69 段）：

| 判準 | HEAD `375f291`（git 物件重建） | 工作樹（R69 第三波） | Δ |
|---|---|---|---|
| UEP | 5（AST 讀 `git show 375f291:tools/check_script_parity.py` 的 `_EXEMPT_PAIRS`） | 5 | **0** |
| AC | **未獨立重建**（見下註） | 48 | 見左 |
| GLC 檔數 | 56 | 56 | **0**（檔數棘輪 shrink-only，本輪零新增檔） |
| GLC 行數 | 見上列指令對兩側各跑一次 | 同左 | **見上列指令對兩側各跑一次相減** |

> **AC 的 HEAD 側為何留白（誠實劃界，不填猜測值）**：`check_script_parity.py` 本身在本輪被另一個
> 修復包改動，AC 由該檔當下的登記表推導，**跑工作樹的版本會得到工作樹的答案、不是 HEAD 的答案**；
> 要取 HEAD 側值必須在 `375f291` 的完整樹上跑一次（`git worktree add`），本包未做。依 §4.3 唯一
> 規則，寧可留白也不填推算值——R57 三度用算式推 `MIN_TESTS` 皆當場與實況不符，是本 repo 的成案教訓。

🔴 **R69 觀察（本節第一次同時登記「生產碼側」，因為它是本輪唯一不會過期的那個數）**：
本輪護欄層四棵樹（根 `tools/`、`AutoClaude/tests`、`AutoClaude/tools`、`AISDLC_SDD/scripts`）
**單向淨增**，而生產碼 `AutoClaude/autoclaude/` 的 `total` 動工前後**逐字相同**（`check_loc_budget`
現查即為該值，本節依表頭紀律不轉載）⇒ **Δ生產碼＝0、Δ護欄層＞0，故護欄／生產碼比例在本輪
必然惡化**，不需要知道任何一個具體數字就成立。這個**符號級**結論刻意取代原本會寫在這裡的
成長量常數：R67 round 4 已就同一個位置裁決過「量測 → 寫進文件 → 同輪後續波次讓它失真」
（該處逐字記載這是本 repo 第三度上演），而 R69 是**多波次**輪，寫下的任何行數常數在本輪
收斂前就會再變一次——本包實測期間即目睹其他包持續改動同一棵樹。
取值方式：把上列 GLC 行數指令的量測面由 `tools/tests` 換成上述四棵樹，對 `375f291` 與工作樹
各跑一次相減；生產碼側跑 `python AutoClaude/tools/check_loc_budget.py` 取 `total`。
⚠️ 兩邊的量法必須一致（`check_loc_budget.count_loc` 排除空行與純 `#` 註解行），否則相減無意義
——這是 §1.1 已記載過的「同一集合、行數多個值」陷阱。
⇒ 本輪因此成為 §8 item 7「新增護欄無成本訊號」的**第二筆**實證，且比 R67 那筆更強：
R67 是「ΔUEP＝0 而護欄層成長」，R69 是「Δ生產碼＝0 而護欄層成長」——連被護的那一側都沒動。

🔴 **本 ADR 對「主判準量到零」的架構立場（R67r2 裁決，不迴避也不改判準定義）**：

1. **判準沒有壞，本輪工作本來就不在 UEP 的定義域內。** UEP 量的是「同一語意的雙平台實作有幾份
   未受檢的等價宣稱」（§4.1）。R67 的工作面是**治理文件自身的前提過期**與**護欄層缺陷修復**，
   兩者都不產生也不消滅雙平台等價宣稱。要求 UEP 量到它，等於要求體重計量身高。
   §1.3 已記載過同型錯誤（「Architect 指定的刻度量不到任何一案要做的事」），該處的結論是
   **換一把刻度**，不是把既有刻度改寬——**本節不重蹈，明文否決「擴充 UEP 定義以涵蓋護欄層工作」**。
2. **但「得分為 0」被讀成「本輪沒有價值」是誤讀，而誤讀的成因在文字不在判準。** §4.2 rule 1 是
   **駁回規則**（ΔUEP < 0 才准計入*收斂成果*），它從未宣稱自己是**全輪工作的計分板**。
   訂正落在 §4.2 rule 1 的射程宣告（見該處 R67r2 追加句），不動算式。
3. **真正缺的是「護欄層成長時有人看到」的訊號，不是上限。** §4.3 已用兩組實測否決兩種上限設計，
   該論證仍成立、**不要重辯**；缺口在於成長發生時零訊號——本輪的護欄層行數成長（現查值見上表
   Δ 行）至收輪前無任何機械物提及，是四方複審用人眼算出來的。這正是 §8 item 7
   「降維選項（只量不判的報表）」要解的問題，本輪實測因此成為該項的第一筆實證依據
   （見 item 7 依據欄 R67r2 段）。
   🔴 **R67 round 4 訂正本節唯一的寫死量測常數（ARCH-R67R2-01）**：上面三處原本逐字寫著一個
   成長率百分比常數，而**用本節自己列的指令現查得到的是另一個值**——量測時是 round 2 的工作樹，
   其後同輪的 SC 鎖包與收尾包又往同一棵樹加了行數，於是「量測 → 寫進文件 → 同輪後續波次讓它
   失真」在本輪第三度上演（前兩次是 `MIN_TESTS` 一輪三釘）。訂正方式**不是把舊值換成新值**
   ——那只是把過期時點往後挪一輪，且直接違反同檔 §8 表頭規則 3；而是移除該常數、改為指向
   Δ 行與現查指令，讓本節與它自己主張的紀律自洽。⚠️ 本節其餘各格（UEP／AC／GLC 檔數）仍是
   配對量測快照，其正當性完全依賴段首那句「量測面髒 ⇒ 不得作為新基線」的限定，**不是**基線；
   而 §4.3／§4.3.1 的數字**沒有機械承接者**（SC-3 只掃 §8 交棒表本體，見 §9.1 邊界 (d-2)）。

### 4.4 若要把 UEP 閘門化：照哪一支抄

R61 Phase 1-C 若要把 UEP 釘成上限，**必須照 `tools/tests/test_adr_xplat001_c1c2_lock.py::TestShrinkOnlyRatchet`
的形狀**（`git show HEAD:<鎖檔>` 取上一版常數機械比對，調升即紅），**不要照 `check_loc_budget.py`**（§2.6：那不是棘輪）。
且該棘輪自己已記載一個既知空轉窗口（鎖檔首個 commit 上 HEAD 還沒有它可比 ⇒ `skipTest` 並印理由），照抄時一併照抄。

### 4.5 SDS（語意分歧面）—— 補 UEP 量不到的那一類（R60 round 3 新增）

> **為何新增**：round 3 Architect 的批評成立且必須入帳——本 ADR 把跨平台面上**唯一一個已被實證
> 「兩份生產實作可對同一輸入給出相反裁決」**的站點（`Find-GitBash`）歸類為 Phase 1-A「修缺陷、
> 不得計入收斂成果」，然後把收斂額度全押在 `_EXEMPT_PAIRS` 的登記表搬移（1-B）。
> 那個批評的實質是：**UEP 這把尺量的是「有沒有守門」，量不到「有幾份實作可以分歧」。**
> 一個站點可以 UEP 記 0（有鎖看著）卻仍持有兩份會分歧的生產碼；R60 的 P10-2 就是活證據
> ——舊鎖全綠、兩側裁決相反。故補本判準，**不動 §4.1～§4.4 任何定義**。

**定義**：SDS ＝「同一語意、有 ≥2 份**生產**實作（非測試），且分歧時的後果是**使用者拿到錯誤行為
而不是紅燈**」的站點數。測試側的獨立重寫**不計入**——那是刻意保留的鑑別力
（`bash_probe_spec.py` docstring 的主張在「測試 vs 生產」這一層成立，本 ADR 採納）。

| 站點 | 兩份實作 | 現況 | 計分 |
|---|---|---|---|
| Git Bash 偵測的 System32 排除判定 | `tools/lib/Find-GitBash.ps1::Test-HasSystem32Segment`（PS）／`tools/integration_gate_core.py::_has_system32_segment`（Py） | R60 後兩側同語意，由行為表 parity 鎖逐筆守住；**實作仍是兩份** | SDS **記 1**（未歸零） |

**當前 SDS ＝ 1**（本 ADR 盤點面內）。

🔴 **R67 訂正（原句的到期機制自己過期了）**：本行原文結尾為「R61 開輪時應重新盤點，**不得沿用本數字**」。
那是一次性義務、綁在一個**已經過去**的輪次上，R61 未執行（R61 取證檔對 SDS 的唯一一行是
「不移動任何本 ADR 已閘門化的指標（UEP/AC/SDS）」——那是「我沒動它」，不是盤點），
此後 R62~R66 亦無任何盤點，於是「不得沿用」這句話本身被沿用了六輪。**一個綁死在單一過去輪次的
義務，在該輪過去後就退化成無主散文**——這與 §8 交棒表 `R<N>+` 的病灶同型（見 §8 表頭 R67 規則）。
訂正為**每輪都能重跑、且答案來自登記表而非記憶**的形態：

**盤點面現查（SDS 的候選集＝扣掉 tier-3／tier-4 之後的多實作站點）**：

```
python tools/check_script_parity.py --print-collapse    # 逐對印出 tier/reason，rc=0
```

**R67 盤點結果（照上式重跑，非沿用）**：候選集內 SDS 仍 **＝ 1**（`Find-GitBash` 站點），
理由與 R60 相同且未變質；其**活體承接者是 §8 交棒表 item 11**（「`Find-GitBash` 判定單源化
（SDS 1 → 0）評估後 NO-GO⋯封存中」，附三條解除判準）——SDS 不是無主指標，item 11 就是它的容器。

**R67 一併裁決一個被提報為「漏記的第 2 站點」的案例（結論：不成立，記此免得下輪重議）**：
`install_mac_nightly.sh::report_heartbeat` ↔ `dev_start.py::_check_nightly_heartbeat` 兩份實作，
表面完全符合本節 SDS 定義，但 `--print-collapse` 現查其 tier 分別為
`tools/install_mac_nightly.sh → tier3_os_primitive`、`AutoClaude/tools/run_local_nightly → tier4_forbidden`
⇒ 依上方**計分規則 3**（Tier-3／Tier-4 底下的多份實作不列入 SDS 盤點面）**雙重出界**，
且該站點另有 darwin-only 行為等價鎖常駐守門（見 §5 Phase 3 的 P3-V2）。
⚠️ 但「出界」不等於「安全」：它出界的理由是 §3.3／§3.4 判定**不該收斂**，不是判定不會分歧——
分歧風險改由那支等價鎖承擔，鎖若在非 Darwin 平台 skip 就等於當輪無人看管（見 Phase 3 的鑑別力提醒）。

**計分規則（與 §4.2 三條並存，不取代）**：

1. 一個標的使 **ΔSDS < 0**（某站點的生產實作由 N 份真正變 1 份）即**可計入收斂成果**，
   即使 ΔUEP = 0。這正是 Architect 要的「不要用 UEP 這把量不到它的尺去否定它」。
2. 但 **ΔSDS < 0 不是免費通行證**：仍須通過 §4.2 rule 2 的反位移檢查——
   若消掉一份 in-process 實作卻引入一個**行程邊界**（subprocess／新 CLI 進入點／新失敗模式），
   須逐條列出新增的失敗模式並論證淨值為正。**1-D 正是卡在這一條而非只卡在 python 可用性**。
3. SDS 歸零**不是無條件目標**。Tier-3（OS 原語）與 Tier-4（明文禁止收斂）底下的多份實作
   依 §3.3／§3.4 本來就不該收斂，**不列入 SDS 盤點面**。

**與 GLC 的搭配**：ΔSDS < 0 的標的允許以「GLC 下降 ＋ SDS 下降」雙記分；
若 GLC 上升而 SDS 下降，須在同一 commit 內具名說明上升的行數買到了什麼
（照 §4.2 rule 2 的同型舉證責任）。

---

## 5. 分階段遷移計畫

### Phase 0 —— R60（本輪）：**只交付本 ADR，零程式碼變更**

等價性證明：`git status --porcelain` 中本輪新增的唯一檔案是本 ADR（`docs/04_planning/ADR/`）；
不觸及任何 `.sh`／`.ps1`／`tools/*.py`／登記表 ⇒ §1.2 的六個基線值結構上不可能變。
落地後實跑 `python tools/check_ntfs_paths.py`（rc 見 §9）。

### Phase 1 —— R61（**三步必須在同一輪落地；前置＝兩包並行修復全部 commit、工作樹乾淨、基線重取**）

| 步 | 動作 | 本輪可安全執行 | 等價性證明（跑哪個閘門、看什麼數字） |
|---|------|--------------|--------------------------------|
| ~~**1-A**~~ | ~~修 `tools/lib/Find-GitBash.ps1`：`-notmatch '\\System32\\'` → 分隔符不敏感形態~~ 🔴 **已於 R60 落地，本步從 Phase 1 移除**（見 §2.4 狀態訂正）。R60 實作**不同於本步原本開的藥方**且更強：不是換一個分隔符不敏感的 regex（`'[\\/]System32[\\/]'` 對「System32 為結尾段、無尾隨分隔符」仍會漏），而是 `Test-HasSystem32Segment` 以 `-split '[\\/]+'` **逐段比對**，與 Python 側 `PureWindowsPath(path).parts` 同語意。`bash_probe_spec.py` 未增列判定規則常數——改以行為表 parity 鎖直接鎖「兩側對同一輸入同判」，比鎖常數更貼近真正會分歧的東西 | **已完成（R60）** | R60 已交付：① 行為表 7 筆逐筆兩側同判（`TestSystem32VerdictParity`，真起 PowerShell）；② 端到端沙箱假檔 + Pkg-E 於 HEAD `796c7a6` 以**真實在位的 WSL bash** 重驗三種分隔符形態皆 `(none)`；③ UEP／AC 不變（確為修缺陷，未計入收斂成果） |
| **1-D**（R60 round 3 新增，取代原 1-A 的位置） | 🔴 **`Find-GitBash` 的「判定」單源化——本輪評估後判定 NO-GO，不排入 R61 執行，改列為「已具名封存的設計選項」**。標的：PS 側只枚舉候選路徑，accept/reject 決策委派 Python（`python tools/lib/bash_probe.py --accept <path>`），一次消掉整個 PS↔Python 判定分歧平面 | 🔴 **阻塞中（見下方阻塞條件）** | 見下方〈1-D 決策紀錄〉 |

#### 1-D 決策紀錄（R60 round 3，Pkg-E 實測後裁決：**NO-GO**）

**提案來源**：R60 round 3 Architect 架構評估段。其論證的前提是
「`ci-gate.ps1` 第 34-38 行已經在跑 `python -m ...` ⇒ Python 在該時點必然可用」。

**🔴 該前提經實查為偽（兩重）**：

1. `ci-gate.ps1` 第 34-38 行**全部是註解行**（逐行首字元為 `#`），它們只是在散文裡*提到*
   `python -m pytest`。真正的 `python` 呼叫在第 **50／55／62** 行。
2. 那三行全都在 `Find-GitBash`（第 **22** 行）**之後**，且全在「找不到 Git Bash」才會走的
   fallback 分支內。該分支起頭第 40-43 行還有一道 `Test-IsRealPython` 前置守門，
   python 不存在時逐字印「❌ 找不到 python…」並 `exit 1`——**該腳本的設計本身就明文預期
   python 可能不存在**（第 36-37 行註解逐字：「全新 Windows 11 機器未裝真 Python…」）。

**三個呼叫端的 python 可用性實查（Pkg-E，原生 PS 5.1，HEAD `796c7a6`）**：

| 呼叫端 | Find-GitBash 呼叫行 | 該行之前是否保證 python | 證據 |
|---|---|---|---|
| `AISDLC_SDD/scripts/install-hooks.ps1` | 35 | ✅ **保證** | 第 13 行 dot-source `GitHooksInstallCommon.ps1`，該檔**頂層**（非函式內）第 52-58 行 `Test-IsRealPython` 失敗即 `[Environment]::Exit(1)` |
| `AutoClaude/tools/install_git_hooks.ps1` | 58 | ✅ **保證** | 同上，dot-source 在第 27 行 |
| `AISDLC_SDD/scripts/ci-gate.ps1` | 22 | ❌ **不保證** | 第 22 行前只有 4 行功能碼（`$ErrorActionPreference` / `$env:PYTHONUTF8` / `$repo` / dot-source `Find-GitBash.ps1`），**無任何 python 守門**；`WindowsAppsGuard` 遲至第 39 行才載入 |

兩側皆以**注入實測**取證，非讀碼推論：

```
# (a) 兩支安裝腳本：PATH 抽掉 python 後 dot-source 共用檔 —— 硬中止，走不到 Find-GitBash
python_resolves_to=
BEFORE_DOTSOURCE
❌ 找不到 python — 請先啟用 venv：…
INNER_RC=1                      # REACHED_AFTER_DOTSOURCE 未印出
# 控制組（PATH 正常）：python_resolves_to=…\.venv\Scripts\python.exe → REACHED_AFTER_DOTSOURCE 印出

# (b) ci-gate.ps1 前導段逐行複刻，PATH 抽掉 python —— Find-GitBash 照跑且成功
python_resolves_to=[]
FindGitBash_RAN_WITHOUT_PYTHON=[C:\Program Files\Git\bin\bash.exe]
```

**⇒ 三個呼叫端中有一個（`ci-gate.ps1`）在 Find-GitBash 執行時點不保證 python 可用，
且該路徑今天在 python 完全缺席下運作正常。** 依「任一呼叫端不保證即不出此變更」的決策規則，
判定 **NO-GO**。

**除了阻塞條件之外，Pkg-E 另有三條獨立的架構理由反對此案**（即使阻塞條件被解除亦成立，
R61+ 若要重啟必須逐條回應）：

1. **失敗模式反轉**。`Find-GitBash` 在兩支安裝腳本裡的職責是「**偵測前置條件缺失並警告**」。
   讓這個偵測器自己依賴另一個前置條件，等於在最需要它的那類機器（配置最不完整者）上，
   偵測器本身成為第一個壞掉的東西。在 `ci-gate.ps1` 上更糟：python 缺席時 Find-GitBash 若回 null，
   使用者看到的是「找不到 Git Bash」→ 落入 fallback → 才被告知「找不到 python」，
   **兩段式誤導**（第一段訊息與真因無關）。
2. **淨平面是增加而非減少**。今天 PS 側的「判定」總共是 `Test-HasSystem32Segment` 的
   **6 行函式本體**（純字串切段，無 I/O、無外部行程）。單源化要把這 6 行換成：跨行程呼叫 ＋
   python 可用性守門 ＋ 退出碼判讀 ＋ 輸出解析 ＋ 編碼處理 ＋ 一支新的 Python CLI 進入點，
   而契約測試**仍然必須起 PowerShell**（否則就退化成比字串，正是本輪在修的病）。
   以一個 6 行的純函式分歧面，換一個多模式的行程邊界失敗面（python 找不到／找到錯的
   python／WindowsApps 空殼／編碼／逾時），**GLC 與 UEP 兩把尺上都不會下降**。
3. **殘餘風險已接近零**。這 6 行現由 7 筆行為表逐筆兩側同判 ＋ 端到端真 WSL bash 三形態
   實測守著。Architect 批評「逐案補不是消除平面」在通則上正確，但套到這個站點時，
   被消除的平面小於被引入的平面——**這是本 ADR §4.2 rule 2「換個地方複雜」要擋的形狀**，
   只是這次換的地方是行程邊界而不是登記表。

**阻塞條件（具名，解除後才可重議）**：
`AISDLC_SDD/scripts/ci-gate.ps1` 第 22 行的 Find-GitBash 呼叫必須落在一道 python 可用性守門**之後**。
唯一乾淨的解除路徑是 **Phase 2-B**（刪除 fallback 3-stage，改「找不到 Git Bash → fail-loud exit 1」）
——它需要 🔴 使用者／PM signoff，且 2-B 自己的低風險依據目前仍是讀碼推論（需一台無 Git Bash 的
乾淨 Windows 機器）。**2-B 落地前，1-D 不具備可行性前提。**

**明文否決的折衷設計（避免 R61 重新發明）**：「安裝腳本走內嵌 PS fallback ＋ 契約鎖，
`ci-gate` 走 Python 單源」的混合案 **更差**——它會造出**兩條** PS 判定路徑（內嵌一條、委派一條），
語意分歧面從 1 變 2，與本案初衷相反。反向的混合（只在保證 python 的兩支安裝腳本單源化）同樣
留下兩份實作，一樣不得分。**1-D 要嘛三個呼叫端一起做，要嘛不做。**
| **1-B** | `AutoClaude/tools/install_git_hooks` 與 `AISDLC_SDD/scripts/install-hooks` 由 `_EXEMPT_PAIRS` 移入 `_THINNESS_ENROLLED` ＋ `_PINNED_SHA256` 補 4 支 hash。**零程式邏輯變更** | ✅ **R61 已落地** | ① 納編前先跑 `wc -l` 四支確認 raw ≤ 100（§2.3 已實測 50/65/40/42，仍須在乾淨樹重量）——**R61 複驗仍為 50/65/40/42**；② `python tools/check_wrapper_thinness.py` rc=0——**R61 實測 rc=0**；③ `python tools/check_script_parity.py` 的交叉鎖行由「5 對／10 支」變「**7 對／14 支**」——**R61 實測逐字相符**；④ **UEP 8 → 6**——**R61 實測 UEP=6**；⑤ bug-injection：在 `install-hooks.ps1` 加一行實質判定邏輯，thinness hash 須紅——**R61 實測：注入 `foreach (...)` 後 hash 釘選＋並聯關鍵字兩訊號皆轉紅（rc=1），revert 後 `git diff` 確認四支腳本零位元變動、rc 復綠**；⑥ 兩平台 smoke 的 install/uninstall 往返 + linked-worktree 拒絕三情境須全綠（Windows 側須以**原生 PowerShell** 啟動，DEF-101-511）——**未跑（本輪只驗證登記層／hash 層，未起 windows_smoke_local.ps1 真實安裝；但四支 .sh/.ps1 檔案本體零位元變動，該情境的既有覆蓋率邏輯上不受影響，非同義於「已驗證」，留待有機會跑 compat-ci 或 smoke 腳本時覆核）**。詳見 `docs/06_quality/CrossPlatform_R61_Architect_Evidence.md` |
| **1-C** | `tools/check_script_parity.py` 內（a）4 組「異名對等品」由 reason 散文升為 4 筆字典 + stale 自檢；（b）`_EXEMPT_PAIRS`／`_SINGLE_SIDED_EXEMPT` 的值由純理由字串升為 `(tier, reason)`，`tier ∈ {tier1_contract, tier1_adapter, tier2_spec, tier3_os_primitive, tier4_forbidden, unpinned}`；（c）新增 `--print-collapse` 印 UEP／AC／各對 tier 與 reason；（d）斷言「tier3/tier4 的 reason 必須非空且含硬理由關鍵詞」。**擴充既有檔、零新檔**；測試加進**既有的** `tools/tests/test_check_script_parity.py` | 🟡 **R61 僅落地 (c) 的最小可行切片，(a)(b)(d) R62 評估後仍判斷延後**（非重複拖延——R62 可用產能優先投入訂正 Phase 2-E 過期宣稱、補齊 windows_smoke_local.ps1 真實驗證缺口、全專案 Scan-A~H 複掃三項；(a)(b)(d) 本身的風險評估未變：23 個條目〔`_EXEMPT_PAIRS` 5 ＋ `_SINGLE_SIDED_EXEMPT` 18〕須逐一指定 tier，且至少 3 支既有測試檔對字串型別的依賴須同步改寫，屬多檔連動重構，詳見 `docs/06_quality/CrossPlatform_R62_Architect_Evidence.md`；**留給 R63**）。🟢 **R63：(a)(b)(d) 全數落地，1-C 全量完成**——`_EQUIVALENCE_GROUPS`（4 組字典）+ `_check_equivalence_groups_fresh()`（三種 stale 情境：磁碟消失／未登記／stem 相同）；23 筆 `_EXEMPT_PAIRS`（5）/`_SINGLE_SIDED_EXEMPT`（18）逐一指派 tier（`_check_tier_classification()` 機械驗證二元組型別＋合法 tier＋非空 reason＋tier3/4 硬理由關鍵詞）；`_print_collapse()` 擴充為逐對印出 tier/reason 與異名對等品清單。**未改動任何 `.sh`/`.ps1` 生產碼**，僅擴充 `tools/check_script_parity.py` 本體與既有 2 支測試檔（`test_check_script_parity.py` 新增 12 支 bug-injection 測試、`test_onboarding_parity_interlock.py` 的 2 處 `why`→`why[1]`）；R62 §2.7 grep 複驗延伸再核一次，除原 3 處外未發現其他消費者 | ① `python tools/check_script_parity.py --print-collapse` rc=0 且印出 `UEP=6` / `AC=46`——**R61 實測逐字相符**（未實作完整 `--print-collapse` 的 tier/reason 逐對印出，只印六張登記表長度＋UEP/AC 兩個總量）；② `python tools/run_root_unittests.py` 發現數——**R61 現查：`✅ unittest 數量下限釘選通過：發現 1075 個測試（下限 1069）`，rc=0，非本輪改動所致（本輪新增 6 個 tools/tests 內測試已含在 1075 內）**；③ GLC 檔數不變（零新檔）——**R61 確認：`tools/tests/` 仍 56 支，git status 顯示零新檔；行數 28,118→28,194（+76，來自擴充既有 `test_check_script_parity.py`／`test_check_wrapper_thinness.py`，round 1 Architect 複審訂正原「行數不變」誤寫）**；④ 🔴 **(a)(b)(d) 為何延後**：grep 複驗至少 3 處既有測試直接依賴 `_EXEMPT_PAIRS`／`_SINGLE_SIDED_EXEMPT` 的值是**字串**型別（`test_check_script_parity.py:248` 的 `.strip()`、`test_onboarding_parity_interlock.py:105/114` 的 `for key, why in ...items()` 字串比對），把值改成 `(tier, reason)` tuple 屬**多檔連動重構**，其驗證負擔（逐一走過 25 個 `_EXEMPT_PAIRS`/`_SINGLE_SIDED_EXEMPT` 條目 + 至少 3 支既有測試檔同步）超出本輪已排定範圍；(c) 因**不改動既有字串型別**（純附加印出邏輯），無此依賴，故可安全落地。**本切片不違反「1-C 不得單獨落地」**——它與 1-B 同一輪、同一批修改落地；⑤ **R62 新增評估**（(a) 子切片可分割性，advisory、未落地）：(a) 是「4 組異名對等品的 reason 散文升為字典 + stale 自檢」，作用對象是獨立於 `_EXEMPT_PAIRS`／`_SINGLE_SIDED_EXEMPT` 的另一份資料結構，同樣**不改動**該兩份表既有的字串型別，故初步評估與 (c) 同型——理論上可比照 R61 對 (c) 的做法單獨安全切出落地，不必等 (b)(d) 完成；但本輪未實測（未 grep 複驗 (a) 是否也有 ≥1 支既有測試對其字串型別的依賴），**留待 R63 動工前先驗證再定**，本輪僅記錄評估結論，不承諾已核實安全。⑥ 🟢 **R63 實測**：`python tools/check_script_parity.py --print-collapse` rc=0，逐對印出 23 筆 `(tier, reason)`（`EXEMPT_PAIRS=5`／`SINGLE_SIDED_EXEMPT=18`）與 `EQUIVALENCE_GROUPS=4`；`UEP=6`／`AC=46` 不變（tier 分類是既有登記表的內部結構升級，不影響 §4.1/§4.2 定義的計數公式，本就不該變動）；`python tools/check_script_parity.py`（完整檢查模式）新增兩道皆綠：「✅ tier 分類完整性：23 筆（_EXEMPT_PAIRS 5 + _SINGLE_SIDED_EXEMPT 18）tier 合法、reason 非空、tier3/4 硬理由關鍵詞齊備」「✅ 異名對等品 stale 自檢：4 組皆新鮮（磁碟存在 + 仍登記於 _SINGLE_SIDED_EXEMPT + stem 確實不同）」；⑦ **bug-injection 紅綠對照**（`TestR63TierClassification`／`TestR63EquivalenceGroupsFreshness`，12 個新測試）：逐一構造「舊字串值格式」「非法 tier」「空 reason」「tier3/4 缺硬關鍵詞」四種紅案例皆轉紅，並證明 tier1/tier2/unpinned 不受硬關鍵詞約束（綠）；異名對等品逐一構造「檔案消失」「未登記單邊豁免」「stem 相同」三種 stale 情境皆轉紅，並證明真 repo 現況是綠的；⑧ `python tools/run_root_unittests.py` 實測 **1087** 個測試（下限 1069，+12 為本輪新增 bug-injection 測試，1075+12=1087，可解釋的增長）、`OK (skipped=10)`、rc=0；GLC 檔數不變（`tools/tests/` 仍 **56** 支，僅擴充既有 2 支檔 `test_check_script_parity.py`／`test_onboarding_parity_interlock.py`，零新檔；`git diff --numstat` 顯示 3 檔變動：`tools/check_script_parity.py` +269/-29、`tools/tests/test_check_script_parity.py` +155/-2、`tools/tests/test_onboarding_parity_interlock.py` +6/-3，合計 430 insertions/34 deletions）；⑨ `windows_smoke_local.ps1` 原生 PowerShell 5.1 重跑：`PASS=12 FAIL=0`（含 `[8/9] check_script_parity.py` 項），rc=0 |

#### R61 對 `DEF-101-561` 四處剝除層合併提案的裁決（**評估後 NO-GO，非 1-D 那種阻塞式 NO-GO，而是「風險/效益不划算」式 NO-GO**）

**提案來源**：`DEF-101-561`（R60 round 1 ARCH-R60-09）routed 給 R61 的三項必評之一（②）：
「同缺面四處合併」——R46 `_has_ssot_guard`（`tools/tests/test_windowsapps_guard_bash_parity.py:334`）、
DEF-101-482 `_ps1_code_lines()`（`AISDLC_SDD/scripts/tests/test_ci_gate_version_resolution.py:241`）、
ARCH-R60-06 `_ps_engine` 相關掃描器、`check_wrapper_thinness._normalize`
（`tools/check_wrapper_thinness.py:269`）——聲稱四處各自重造「剝除註解／docstring」邏輯，
建議抽成 `tools/tests/_source_strip.py` 共享層。

**親讀四份原始碼後的實測發現（本輪 Architect 逐一開啟四個檔案核實，非轉述帳本描述）**：

1. **「ARCH-R60-06 `_ps_engine`」實際指向 Python AST 掃描，不是文字剝除**。
   `tools/tests/_ps_engine.py` 本體只有 PowerShell 引擎選擇述詞（`production_engine()` 等），
   完全不含任何註解剝除邏輯；真正的「剝除」發生在其守門測試
   `tools/tests/test_ps_engine_ssot.py` 的 `_engine_selection_linenos()`（:174），
   走 `ast.parse()` 判斷 `shutil.which(...)` 是否為**真正的 Call 節點**（排除 docstring／
   註解／字串常數內的字面提及）。這與另外三處的「.sh/.ps1 **文字**行剝除」是完全不同的
   機制（AST vs regex），語言也不同（Python vs bash/PowerShell）——DEF-101-561 把兩種
   不同機制都稱為「剝除」，但實際上是**不同問題**（本 ADR §4.5 SDS 判準的精神在此適用：
   不能只因為兩者都叫「剝除」就假設可以共用一份實作）。
2. **其餘三處（`_has_ssot_guard`／`_ps1_code_lines`／`_normalize`）語意互不相同**，
   合併會遺失各自刻意保留的行為：
   - `_has_ssot_guard` 是逐行文字掃描 + 位置錨定正則（非真正 bash 語法解析），
     其 docstring 明文記載對 heredoc、死函式兩種偽裝手法無鑑別力，且逐字寫著
     「複雜度遠超本檔工具定位，留待出現真實呼叫點再評估」——這是 R46 三審
     （一審／QA 二審 bug-injection／Architect 三審）逐輪加固出來的判斷，非本輪可單方推翻。
   - `_ps1_code_lines()` 刻意**只剝整行 `#`**、不剝行尾註解（另有專治該案的
     `_cut_ps_inline_comment()` 處理特定呼叫點），這是有意的窄範圍設計。
   - `check_wrapper_thinness._normalize()` 除整行剝除外還處理 `<#…#>` 區塊註解、
     rstrip 行尾空白、去空行；其 BOM 前提由呼叫端 `_read_source()`（`utf-8-sig`）
     先行處理，`_normalize()` 刻意不重複剝 BOM。
   三者在「是否剝區塊註解」「是否剝行尾註解」「是否剝空行」「BOM 由誰負責」四個維度上
   各不相同，若強行合一，依 §4.2 rule 3 dominance test 必須為每一支既有斷言逐一構造
   突變證明新機制同樣抓得到——尤其 `_has_ssot_guard` 是三輪 bug-injection 調校過的
   位置錨定正則，貿然重寫的回歸風險遠高於它能省下的行數。
3. **就算合併成功，也不會移動任何本 ADR 已閘門化的指標**：GLC（護欄層行數）在 §4.3
   已被本 ADR 自己定性為「報表，不設上限」，UEP／AC／SDS 三個真正閘門化的判準
   皆與這四處測試側 helper 的內部實作方式無關（它們都是**測試側**對不同**生產**檔案
   的獨立驗證邏輯，不是同一份生產程式碼的重複實作——§3.2 Tier-2 已載明「測試側的
   獨立重寫刻意保留、不計入收斂」的原則，本案適用同一邏輯）。

**裁決：本輪不執行**。理由是風險/效益不成比例（高驗證負擔、對已閘門指標零貢獻），
不是像 1-D 那樣被某個具體阻塞條件卡死。**與 1-D 的差異**：1-D 有明確的、可解除的
阻塞條件（Phase 2-B 落地）；本案沒有「阻塞條件解除後就該做」的性質——即使 Phase 2-B
落地或任何其他前置條件被滿足，①的 AST 掃描與②的三處文字剝除仍然是為不同目的、
不同輸入語言服務的獨立邏輯，合併的理由不會因為時間推移而變得更充分。

**若未來仍要重啟**：真正有共同點、且合併風險較低的，是 `_ps1_code_lines()` 與
`_normalize()` 之中「剝整行 `#`」這一個共同子步驟（兩者都在 PowerShell 文字上做
`[ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]`）——若有人重啟此案，
應把範圍縮小到這一個子步驟，而不是四處全收，且仍須先確認 `_ps1_code_lines()` 刻意
不剝行尾註解、`_normalize()` 會多剝空行這兩個行為差異在抽出共用 helper 後不會被抹掉。
`_has_ssot_guard`（bash，位置錨定正則）與 `_ps_engine` 相關的 AST 掃描器**不應**併入
同一個合併範圍。

**DEF-101-561 狀態**：①②本輪評估後轉記獨立可追溯項 `DEF-101-614`（fixed，另案——
`DEF-101-614` 記錄的是本輪實際交付的 Phase 1-B/1-C 最小切片，而非四處合併本身）；
四處合併提案本身維持不執行，本節即為其正式裁決記錄。③邊際效益量測：本輪新增鎖檔數
＝**0**，完全符合 R60 round 3 訂正的「R61 開輪即禁止新增鎖檔、只准合併／刪除」模式。

---

### Phase 2 —— R62+（每項各自獨立，順序可調）

| 代號 | 動作 | 前置／signoff | 等價性證明 |
|-----|------|-------------|-----------|
| **2-A** | `run_tlc.{sh,ps1}` 降為委派 `python -m tools.fsm_runtime.tlc_runner` 的薄殼（**刻意不刪檔**：`AISDLC_SDD_INIT.md:899` ACT-042 追溯列、`cicd/SDD_CICD_BASE_LAYER.md` 多處引用），`_TLC_TRACK_ENROLLED` + `_check_run_tlc_tracks` + `_TLC_TRACK_RE` + `_MIN_EXTRACT_COUNTS['run_tlc_tracks']` 整套客製鎖退場。**若改為刪 `.ps1`**：另需同步 `windows_smoke_local.ps1` 的 `Floor=4` 與 `test_ps51_compat.py` 的 `_TREE_FLOORS[LATEST]` 兩處下限、`formal/README.md`／`SDD_CICD_BASE_LAYER.md`／`AISDLC_SDD_INIT.md` 共 7 處引用，**以及 `ONBOARDING.md:383` §9 那列「改用 v0.30 對應檔」的緩解方案**（C1/C2 機械鎖抓不到，見 §6 邊界 5） | Java 21 已實測可用（§2.8） | 🔴 **已於 R65 落地（2026-07-31，Windows 11 機器親測）**：①`python tools/check_script_parity.py` rc=0，原「run_tlc_tracks…6 個 step 標籤一致」那行確實消失；**但依 §4.2 rule 3 逐條覆核後，該行原本承載的兩個斷言在薄殼化後**「兩側檔案存在＋內容未偏離已核准版本」**升級為新的 `_check_latest_thinness` hash 釘選（比舊鎖更嚴格），**「兩側委派引數 multiset 相等」**（DEF-101-100 攔的正是這型漂移、字面 hash 釘選對此不設防）改由新的 `_check_run_tlc_invocation_parity` 接手（抽 `--module`/`--cfg` 引數 token 取代已不存在的 `.tla`/`.cfg` 檔名字面）——故完整輸出新增兩行（新鎖的綠燈行）、summary 行措辭同步更新，**其餘既有行逐字不變**（macos/windows longpaths、thinness 交叉鎖 7 對/14 支、腳本註冊 13 對+18 單邊、tier 分類 23 筆、異名對等品 4 組、tier 棘輪，皆逐行 diff 確認零變動）；②`python -m tools.fsm_runtime.tlc_runner --module SDD_FSM`（於 `AISDLC_SDD/AISDLC_SDD_v0.30/` 下）修改前後行為等價（本次只在 `main()` 新增 `--install-only`/`--cfg` 兩個**預設關閉**的選項，未傳時 `cfg` 推導邏輯與舊碼逐字相同）；直接呼叫實測 `TLC_MODULE=SDD_FSM`／`TLC_DISTINCT=855`／`TLC_GENERATED=4706`，`rc=0`；③`bash AISDLC_SDD/scripts/ci-gate.sh`（該檔本身非本次改動範圍，`grep -n 'tlc_runner' …ci-gate.sh` → :171 確認呼叫鏈未變）——`SDD_FW_VERSION=AISDLC_SDD_v0.30 SDD_RUN_TLC=1 bash scripts/ci-gate.sh` 單版 + 五軌 TLC 全跑：`[1/3]` pytest **1751 passed, 2 skipped**；`[2/3]` arch_fitness **fail=0／warn=3**（advisory，不阻擋）；`[3/3]` 五軌 TLC（`SDD_FSM`／`META_FSM`／`FLEET_FSM`／`COMPOSITION_FSM`／`OPTIMIZATION_FSM`）**全數 `[tlc_runner] OK`**，呼叫鏈（`ci-gate.sh:171` → `tlc_runner.main()`）逐字未變、結果正常。**共享 infra `scripts/tests/` 階段另出現 2 筆失敗**（`test_ci_gate_version_resolution.py` 的 `test_dual_track_includes_frozen_baseline_and_latest`／`test_resolver_failure_downgrades_with_stderr_warning`），複驗證實**與本次改動無關**：純粹是我為節省時間對外層 `bash scripts/ci-gate.sh` 呼叫設的 `SDD_FW_VERSION=AISDLC_SDD_v0.30` 環境變數，被子行程（pytest 起的 `subprocess.run` 沙盒）繼承，蓋掉這兩支測試刻意模擬的「resolver 失敗只測凍結基線」情境——移除該環境變數後 `python -m pytest scripts/tests/test_ci_gate_version_resolution.py -q` 單獨重跑 **10 passed**，證實是本次驗證手法自身的環境洩漏，非退化；④UEP `6→5`（`_TLC_TRACK_ENROLLED` 整條退場、公式改為 `len(_EXEMPT_PAIRS)`，`--print-collapse` 實測 `UEP=5`／`AC=48`，AC 因新增 `_LATEST_PINNED_SHA256`(2)/`_LATEST_THINNESS_ENROLLED`(1) 兩張描述性登記表而由 46 升至 48，符合 §4.2 rule 2「零守門→hash 釘選」的對應關係）；⑤ dominance test 逐條覆核見上①，兩個原有斷言均已指名接手者（無斷言被靜默丟棄）。**真實執行驗證（兩輪，第二輪為最終狀態）**：`bash run_tlc.sh` 與原生 **Windows PowerShell 5.1**（非 pwsh 7+）`powershell run_tlc.ps1` 皆完整跑完 SDD_FSM + FLEET_FSM safety + FLEET_FSM liveness 三階段，兩次皆 `rc=0`／`EXIT=0`，TLC 計數兩側/兩輪一致：`TLC_DISTINCT=855`／`TLC_GENERATED=4706`（SDD_FSM）、`7`／`8`（FLEET safety）、`12`／`13`（FLEET liveness）；`TLC_DEPTH` 在 14~15 之間微幅擺動（.sh 14 或 15、.ps1 14 或 15，兩輪皆如此），屬 TLC 探索順序的無害差異，非正確性問題。第一輪（guard 整合前的雛型）跑完後，**全專案 `tools/tests/` 複掃**（Scan-H 紀律）揪出真缺陷：新版 `run_tlc.sh`／`run_tlc.ps1` 各自新增的裸 python 探測（`command -v`／`Get-Command`）**未經過共用 WindowsApps guard SSOT**（`tools/lib/windowsapps_guard.sh::is_real_python_candidate`／`tools/lib/WindowsAppsGuard.ps1::Test-IsRealPython`），在無真 Python、只有 WindowsApps 空殼的全新 Windows 機器上會誤判「有 python」（`test_windowsapps_guard_bash_parity.py`／`test_windowsapps_guard_cross_consistency.py` 兩鎖精準攔下，同 DEF-101-273/279/300/303/353 復發模式）；已改寫兩側改走共用 guard（`.sh` 比照 `AISDLC_SDD/scripts/ci-gate.sh` 的 dot-source 慣例、`.ps1` 比照 `install_hooks/install_post_commit.ps1` 的 `git rev-parse --git-common-dir` 慣例），並在 `tools/tests/test_windowsapps_guard_bash_parity.py::_CALLER_FILES` 補登記新呼叫端；第二輪（本列引用的最終數字）即修復後的完整重跑，兩鎖轉綠、`_LATEST_PINNED_SHA256` 兩支 hash 已重釘至修復後內容。**副作用**：移除 `.ps1` 原「需 pwsh 7+」限制（薄殼化後不再對 java 做 native stderr 重定向，PS 5.1 的 ErrorRecord 包裝問題已不成立），已同步更新 `SDD_CICD_BASE_LAYER.md`／`formal/README.md` 的相關措辭；`ONBOARDING.md:383` §9 一列因**檔案未刪除**、`.ps1` 仍帶 BOM，緩解方案原文依然成立，未改動。詳見 `tools/tests/test_check_script_parity.py::TestRunTlcInvocationParityLock`／`TestLatestThinnessPin`（新增測試，比照 R12 原測試手法逐一 bug-injection 紅綠自證）；全專案 `tools/tests/` 最終複跑 **1098 passed／0 failed／10 skipped**；`python tools/run_root_unittests.py` **1108 個測試、`OK (skipped=10)`、rc=0**（高於下限 1069） <!-- adr-measurement-historical: R65 Phase 2-A 落地當下的驗收實測，有輪次歸屬的時代快照 --> |
| **2-B** | 刪 `AISDLC_SDD/scripts/ci-gate.ps1` 的 fallback 3-stage，改「找不到 Git Bash → fail-loud exit 1 並指路安裝 Git for Windows」。**該對留在 `_EXEMPT_PAIRS`，reason 由「決策豁免」升為「單側實作 + 另側 fail-loud 委派」**（❌ 不得移入 `_THINNESS_ENROLLED`，§2.2） | 🔴 **使用者／PM signoff**（政策：Windows 無 Git Bash 即拒跑） | 低風險依據（實測）：`tools/git-hooks/` 三支 hook 共 531 行純 bash、零 `.ps1` 對等 ⇒ 「Windows 沒有 Git Bash」時本 repo 早已無法 commit/push，fallback 保護的是一個不存在的可用狀態。⚠️ **但「刪它低風險」目前仍是讀碼推論**——本項需要一台**無 Git Bash 的 Windows**才有鑑別力（要證明的是「那台機器連 commit 都已失敗」）；該平台落在 §6 邊界 1「已實測不涵蓋」欄，逐輪覆蓋一律以該表為準，本欄**不記載任何一輪的機器狀態**（R67r2 訂正，原句與理由見本表下方訂正段）。連帶退場 DEF-101-512 那條「防 fallback 收尾字串冒充完整閘門」的補丁，且 `ONBOARDING.md` §6 那格「無 Git Bash 才退回 3-stage fallback」的散文必須同步刪除（否則變 Scan-H 型 stale 散文） |
| **2-C** | LATEST 解析 subprocess 樣板 10 份 → 1（新增 `tools/lib/sdd_latest.py`，內部仍以 subprocess 呼叫 `sdd_version.py --sdd-root`，維持不跨子專案 import）；10 個消費者各改一行 import；**呼叫端鎖擴充既有的 `tools/tests/test_platform_utils_dedup.py`**（已內建 `_scan_repo_py_for(pattern)` 與 repo-wide「共用 helper 不得有第二份定義」機制，加模式即可）⇒ **鎖的數量從 O(helper 數) 變 O(1)** | ~~並行包全部停工~~ 已解除（見右欄落地紀錄） | ① 基線 `grep -rln '"sdd_version.py"' tools/tests/*.py \| wc -l` → 10（實測），收斂後同指令 → 0；② `python tools/run_root_unittests.py` 發現數不變（純 helper 抽取；若變動即為非等價，須逐筆解釋）；③ bug-injection：任一消費者改回自帶 `_latest_root` ⇒ dedup 鎖須紅；④ GLC 檔數 +0（新檔落在 `tools/lib/`）；⑤ ΔUEP = 0 ⇒ **依 §4.2 rule 1 本步不計入收斂成果，只計入護欄縮減**。🔴 **已於 R66 落地**（`DEF-101-624`，帳本已歸檔 `AutoSDD_Defect_Log_archive_36.md`）：新增 `tools/lib/sdd_latest.py`（`resolve_latest_name`/`resolve_latest_root` raise 版入口），10 支消費者（`test_bash32_compat.py`／`test_component_sanitizer_shared_layer_lock.py`／`test_platform_neutral_paths.py`／`test_ps1_bom.py`／`test_ps51_compat.py`／`test_sanitize_component_frozen_sdd_versions_lock.py`／`test_subprocess_encoding_hygiene.py`／`test_windows_forbidden_filename_parity.py`／`test_windowsapps_guard_bash_parity.py`／`test_windowsapps_guard_cross_consistency.py`）改為委派，移除各自複本。**R66 現查逐條覆驗**（非引用歸檔紀錄，本次重跑）：①`grep -rln '"sdd_version.py"' tools/tests/*.py` → 空（0 筆，原基線 10）；②`python tools/run_root_unittests.py` → **1123** 個測試、`OK (skipped=10)`、rc=0；③`python tools/check_script_parity.py --print-collapse` → `UEP=5`／`AC=48`（本步未變動，ΔUEP=0 成立）；④GLC 檔數：`tools/tests/` 仍 **56** 支（零新增，`ls tools/tests/*.py \| wc -l` 現查），新檔 `tools/lib/sdd_latest.py` 落在既有 `tools/lib/` 目錄（現有 3 支：`bash_probe_spec.py`／`platform_utils.py`／`sdd_latest.py`）；⑤`cd tools/tests && python -m unittest test_bash32_compat test_component_sanitizer_shared_layer_lock test_platform_neutral_paths test_ps1_bom test_ps51_compat test_sanitize_component_frozen_sdd_versions_lock test_subprocess_encoding_hygiene test_windows_forbidden_filename_parity test_windowsapps_guard_bash_parity test_windowsapps_guard_cross_consistency -v` → **163 tests, OK**（10 支消費者全綠）；bug-injection 紅綠實測見 `DEF-101-624` 歸檔紀錄（RED：`re.match` 對帶尾隨換行輸入誤判 `True`；GREEN：`fullmatch` 正確 `False`；控制組兩者皆 `True`）。🔴 **R66 三次訂正（`DEF-101-629`，Architect round 2 独立複審發現）**：上一段「R66 現查逐條覆驗」逐字保留不改（保留史料），但誠實揭露其缺陷——該段沿用①②③④⑤五個編號，但③實際內容是 `check_script_parity.py --print-collapse`（概念上對應原始判準⑤「ΔUEP=0」），末尾附的 bug-injection 紅綠實測則是 **2-D** 的 `.match`/`.fullmatch` 缺陷驗證；本列（2-C）左欄原始驗收判準③「bug-injection：任一消費者改回自帶 `_latest_root` ⇒ dedup 鎖須紅」（指定手法＝擴充 `tools/tests/test_platform_utils_dedup.py`）**當時從未真正落地**，`grep -n "sdd_latest\|resolve_latest" tools/tests/test_platform_utils_dedup.py` 修復前零命中即為證據，而覆驗段卻仍宣稱「皆已覆驗」，構成誤導性宣稱。**本輪補齊**：`test_platform_utils_dedup.py` 新增 `_SDD_LATEST_DEF_RES`（`resolve_latest_name`／`resolve_latest_root`／`exclude_frozen_sdd_versions` 三函式，比照既有 `_EXTRA_DEF_RES` 手法）與 `test_sdd_latest_helpers_defined_only_in_sdd_latest`，沿用本檔既有 `_scan_repo_py_for(pattern)` repo-wide 掃描機制。**bug-injection 紅綠實測**（本尊，非 2-D 那組）：對 `tools/tests/test_ps1_bom.py` 暫時注入 `def resolve_latest_root(sdd_root): return sdd_root` 後，`python -m pytest tools/tests/test_platform_utils_dedup.py -k sdd_latest -v` → `1 failed`（`AssertionError: Lists differ: ['tools/lib/sdd_latest.py', 'tools/tests/test_ps1_bom.py'] != ['tools/lib/sdd_latest.py']`，RED）；還原後同指令 → `1 passed`（GREEN）。`python -m pytest tools/tests/test_platform_utils_dedup.py -v` Bash＝PowerShell 皆 `9 passed`；`python tools/run_root_unittests.py` Bash → `Ran 1139 tests ... OK (skipped=10)`，rc=0（PowerShell 覆跑同樣 `FAILED (failures=2, skipped=10)`，該 2 筆屬既有 `DEF-101-628`、與本列無關）。詳見 `DEF-101-629` |
| **2-D** | 5 份 `_FROZEN_SDD_VERSION_RE`／`_FROZEN_VERSION_DIR_RE` + 2 份 `_exclude_frozen_sdd_versions()` 併入 `tools/lib/sdd_latest.py`（只持一份目錄名 pattern，路徑投影機械推導）；7 個呼叫端的 `.match()` 對齊權威源的 `.fullmatch()` | ~~同 2-C~~ 已解除（見右欄落地紀錄） | ① `git grep -n 'AISDLC_SDD_v.d'` 由 5 處生產字面值 → 1 處；② `.match`→`.fullmatch` 須以具鑑別力載具證明**這是修正不是等價**（`re.match(r'^AISDLC_SDD_v\d+\.\d+$', 'AISDLC_SDD_v0.30\n')` 命中 vs `fullmatch` 不命中，兩鏡皆已實測，R62 須自行重跑）；③ 起點可取 `git show 9593d55:tools/tests/_sdd_versions.py`（97 行，該 stash 存在但**從未在當前工作樹執行過**，其 docstring 的實測宣稱一律當「該檔作者的宣稱」處理）。🔴 **已於 R66 落地**（同筆 `DEF-101-624`，與 2-C 同批收斂）：5 份 `_FROZEN_SDD_VERSION_RE`／`_FROZEN_VERSION_DIR_RE` 定義與 2 份 `_exclude_frozen_sdd_versions()` 併入 `tools/lib/sdd_latest.py`（`FROZEN_VERSION_DIR_RE`／`FROZEN_SDD_PATH_PREFIX_RE`／`exclude_frozen_sdd_versions`）；2 處 `.match()` 誤用（`test_component_sanitizer_shared_layer_lock.py:92`／`test_sanitize_component_frozen_sdd_versions_lock.py:152`，R66 現查現行檔案 `grep -n "\.fullmatch("` 逐行核對行號，取代修復前舊行號 103／162 已隨改寫漂移）修正為 `.fullmatch()`。**R66 現查逐條覆驗**：①`grep -rn -E "_?FROZEN_(SDD_VERSION\|VERSION_DIR)_RE\s*=" --include='*.py' tools/`（原指令 `grep -rn "AISDLC_SDD_v\d"` 因標準 grep BRE 不支援 `\d` 恆為空／exit 1，`DEF-101-631` 訂正。🔴 **R67 再訂正兩點**：本句的 glob 原亦未加引號，在 macOS zsh 下整條命令於呼叫 grep 前即被跳過——同型假驗證復發，已就地補單引號；且「標準 grep BRE 不支援 `\d`」限於 GNU grep 側，macOS BSD grep 2.6.0 實測支援。完整實測輸出與判定紀律見本檔狀態欄的「R67 對本句的兩項訂正」段）排除 `tools/lib/sdd_latest.py` 本體後 **0** 筆殘留（原基線 5 處生產字面值）；②`.match`→`.fullmatch` 鑑別力載具已於 `DEF-101-624` 落地時實測：`re.match(r'^AISDLC_SDD_v\d+\.\d+$', 'AISDLC_SDD_v0.30\n')` → `True`（誤判命中），同輸入 `fullmatch` → `False`（正確不命中），控制組（無尾隨換行的真實版本目錄名）兩者皆 `True`（無回歸）；③`git show 9593d55:tools/tests/_sdd_versions.py` 該 stash 起點**未被採用**——R66 落地是獨立重寫 `tools/lib/sdd_latest.py`，非復用該 stash 檔案。此列與 2-C 屬**同一個修復包、同批 commit 範圍**，故驗證證據多有重疊，不重複貼出。🔴 **R66 四次訂正（`DEF-101-630`，SA round 2 独立複審發現）**：上一句「R66 現查現行檔案 `grep -n \".fullmatch(\"` 逐行核對行號」訂正出的 `:92`／`:152` 座標，本身在同輪稍後又已過期——`DEF-101-627` 在這兩檔各自新增約 12 行的 module docstring／新測試類別，把生產呼叫式又往下推。逐字保留上句不改（保留史料），僅此追加訂正：R66 現查重新執行 `grep -n "\.fullmatch("` 兩檔，生產呼叫式現行行號分別為 `test_component_sanitizer_shared_layer_lock.py:104`／`test_sanitize_component_frozen_sdd_versions_lock.py:164`。**這是本 ADR 自己在同一句話裡命名的『同輪內並行修復包互不知情、致設計文件前提失效』失效模式（`DEF-101-610`／`615`／`626`）第四次復發，且復發點正是訂正該失效模式的那句話自身**——具高度反諷性。教訓：具體行號座標對頻繁演進的測試檔本質上是易碎引用，本節後續若仍需引用同型座標，一律標記為「R66 現查、非恆定」，不再假設它會維持有效；下一輪讀者核對前應自行重跑 `grep -n` 現查，不可直接採信任何歷史行號。詳見 `DEF-101-630` |
| **2-E** | 修 §2.5 的 `_normalize` BOM 缺陷：`encoding="utf-8"` → `utf-8-sig`（對齊同檔 `_extract_tlc_tracks` 既有慣例）＋同步重釘 10 支 hash ＋加一支「BOM 不影響正規化」回歸 | 🔴 **已於 R60 round 3 完成（commit `796c7a6`，平行修復包 P10-1）——本 ADR 亦首次入庫於同一 commit（同輪 checkpoint 一次彙整多包，非本表所述工作先落地、ADR 後定案這種乾淨先後順序），屬同輪內兩個互不知情的並行產出彼此未同步，本表原文未追蹤到該平行包產出而誤留為「R62 待辦」，R62 訂正**（見本列右欄 R62 複驗） | ①`_read_source()` 已改 `utf-8-sig`（`tools/check_wrapper_thinness.py:320`，非本表原描述的 `:249`——該行號隨檔案演進已漂移）；②5 支 `.ps1` 側 hash 已於同 commit 重釘（`.sh` 側無 BOM、hash 不變，符合「僅 .ps1 側五支」的原始預期）；③既有回歸鎖 `TestBomIsNotContent`（`tools/tests/test_check_wrapper_thinness.py:382-504`）涵蓋「BOM 不得成為正規化首行」「BOM 有無不得改變 hash」「讀檔口不得依副檔名分歧」「釘選表內 `.ps1` 確實帶 BOM（反恆真）」「原始碼內 `read_text(encoding=…)` 僅一處且值為 utf-8-sig（AST 鎖）」五項斷言，較本列原驗收條件（②③）更完整；**R62 複驗**：`python tools/check_wrapper_thinness.py` → `✅ wrapper 薄殼守門通過（14 支殼 hash 釘選 + 行數上限皆正常）` rc=0；`python -m pytest tools/tests/test_check_wrapper_thinness.py -q -k "Bom or bom"` → `5 passed, 27 deselected, 2 subtests passed`；逐字輸出見 `docs/06_quality/CrossPlatform_R62_Architect_Evidence.md` |
| **2-F** | 護欄層 LOC 預算設計（A 案 S2 的正確版本）。**具名要求**：(i) baseline 由程式當場量測寫入、不手抄常數（我實測 32,708 而非 A 案寫的 31,133）；(ii) 量測面用 `tools/tests/*.py` 全集含 `_` 前綴（否則 `_ps_engine.py` 這類永遠免費）；(iii) 明文劃界 `AutoClaude/tests` 57,351 行為何不納管；(iv) 寫檔一律 `newline=""`（`.gitattributes` `* text=auto eol=lf`，ADR-XPLAT-001 §4.2 已記載同型教訓）；(v) 補「未知旗標仍執行檢查」相容性斷言（`check_loc_budget.py` 現為手搓 `sys.argv`，實測 `--help` 被靜默忽略仍照跑；加 argparse 會改掉這個隱性契約）；(vi) 同步 `tools/sync_onboarding_baselines.py::_SPECS` 與 `tools/tests/test_doc_loc_baseline_freshness_r60.py` 兩支消費者 | 🔴 **PM signoff**（成長係數與 WARN 帶是政策判斷） | 落地當下必為 PASS（`total == baseline`）；AutoClaude 側原有無參數呼叫行為逐字不變（仍印 `total=20361 cap=20438`、rc=0） <!-- adr-measurement-historical: Phase 2-F 的落地當下驗收判準，寫的是 R60 世代的既有行為基準 --> |

🔴 **R67r2 訂正：Phase 2-B 列的活平台前提（ARCH-R67-02）**
—— 逐字保全被推翻的原句（單獨成行，故豁免標記只放行本行、不放行整格；
這正是 §9.1 邊界 (b) 「表格式活文件的單行巨欄一個標記會放行整格」要避開的形態）：

> 「⚠️ 但「刪它低風險」目前仍是讀碼推論——需一台無 Git Bash 的乾淨 Windows 機器證明
> 「那台機器連 commit 都已失敗」，
> **本機有 Git Bash**（實測 `Get-Command bash` → `C:\Program Files\Git\usr\bin\bash.exe`）無法製造鑑別力。」  <!-- stale-premise-ok: 訂正段必須逐字引述被推翻的原句，否則讀者無從辨認自己手上那份是不是同一版；違規 token 與豁免標記刻意同行，因 SC-1/SC-4/SC-5 皆為逐行比對 -->

**為什麼它是缺陷**：粗體那半句把撰寫當下那台機器寫成了本 ADR 的常數。R67 在 macOS 真機
checkout 上，該句所引的 `C:\Program Files\...` 路徑不存在（`command -v bash` → `/bin/bash`），
於是 Phase 2-B「刪它低風險仍是讀碼推論」整段論證的**證據句**在本輪為假，而各條不變式全綠。

**為什麼 R67 漏了它**：同一個事實（這台機器有沒有 Git Bash）在本檔有**兩個載體**——§8 item 8
與本列。R67 中立化了 item 8、漏了本列，成因是 §9.1 SC-4 當時採列舉式動詞比對
（`本機(是|沒有|為)`），與本句的「本機**有**」只差一個動詞。R67r2 已擴充該列舉（見 §9.1 SC-4），
並把兩處措辭一律改為指向 §6 邊界 1 的同一張逐輪覆蓋表，不再各自敘述機器狀態。

**連帶訂正**：§9.1 原有一句「命中者全部落在訂正段或本節這段邊界說明內，**無一是活的平台前提**」
——該句被本筆當場推翻，已於 R67r2 刪除並改為不宣稱殘量（見 §9.1 邊界段）。
這是 stale 宣稱的第四型：**邊界寫對了，結論卻寫過頭**。

---

### Phase 3 —— **排期條件＝一次 macOS 真機的 `--status` 前後對照（🔴 R67：第 1 列已解封，第 2 列仍 deferred）**

> 🔴 **R67 訂正（前提反轉）**：本節標題原為「**不排期（需 macOS 真機，本機零覆蓋）**」，
> 且 §6 邊界 1 原文另以「Phase 3 因此明確標『不排期』而非『低優先』」加固之。該理由的事實基礎
> ——「本機沒有 macOS，連 `--status` 都跑不起來」——在 R67（macOS 真機輪）**實測為假**：  <!-- stale-premise-ok: 訂正段必須逐字引述被推翻的原句，否則讀者無從辨認自己手上那份是不是同一版 -->
> `bash tools/install_mac_nightly.sh --status` 在 zsh 與系統 bash 3.2.57 兩側皆 `rc=0`，
> 完整印出 launchd 載入狀態、plist 四能力對照與心跳判定。依 §6 邊界 1（R67 已改寫）確立的原則，
> **平台缺席是輪次屬性，不得用來永久封存標的**；本節因此由「不排期」改為「有前置、可排期」，
> 並逐列標明前置是否已取得。**兩列分別處理——不得因第 1 列解封就順手把第 2 列一起宣告可做**
> （那正是 `CrossPlatform_Scan_Dimensions.md` 硬規則② 要防的事）。

| 動作 | 排期狀態（R67 現況） | 前置／解除判準（可機械查） |
|------|--------------------|------------------------|
| `install_mac_nightly.sh` 的 `HEARTBEAT_MAX_AGE_DAYS` ＋ `report_heartbeat()`（含 BSD `stat -f %m` 與 SD-R13-1 的「以秒比較避免整數除法截斷」修復）收斂為 `python tools/dev_start.py --heartbeat-only`，連帶收斂 `test_dev_start.py` 內的跨檔字面鎖。**全盤點唯一「收斂後護欄行數會下降」的標的** ⇒ 也是 §4.3 GLC 唯一能取到負值資料點的地方 | 🟢 **已解封**。承接者＝**下一個 macOS 真機輪**（具名寫法見 §8 表頭規則，不得回寫 `R<N>+`） | ① 修前 `--status` 逐字輸出＋rc：**R67 已取得**（現查指令 P3-V1）；② (8,9) 天窗口邊界案例兩側同判：**R67 已取得**——常駐承接者即既有 darwin-only 等價鎖（P3-V2），其 cases 含 `7.9`／`8.1` 兩點，`8.1` 正落在 (8,9) 窗口內，R67 為該鎖**首次在真 macOS 上執行**（Windows 側恆 skip）；③ 修後 `--status` 輸出須與 ① 逐點等價（**尚未取得，這是本列剩下的唯一缺口**）；④ 委派前須經 `is_real_python_candidate` 守門、python 不可用時 fallback 回現行 bash 邏輯並印明確訊息——`--status` 是**使用者手動**執行的 Tier-1 CLI port（plist 的 `ProgramArguments` 走 `run_local_nightly.sh`，與 `--status` 無關），故不觸及 §3.2 的 bootstrap 悖論；`tools/lib/windowsapps_guard.sh` 已有可 dot-source 的 POSIX 側現成實作 |
| 兩支 nightly 排程安裝器的周邊契約（exit code 語意、四能力表、路徑解析、文案）收斂 | 🔴 **仍 deferred；承接者＝未指派**（依硬規則②，不得寫成「R67+」這種不會到期的形態） | 阻礙**未反轉**：Windows 側 install/uninstall 需 elevation，一般 session 內只能跑 `-Status`／`-WhatIf`，鑑別力弱於真安裝。R67 只解除了本節「macOS 缺席」那一半，**證據不對稱依舊成立**（mac 側可真裝、Windows 側只能 `-WhatIf`）。解除條件＝在一個可 elevation 的 Windows session 上取得真安裝／解安裝的前後對照，與 macOS 側逐項對齊 |

**P3-V1／P3-V2 現查指令**（R67 於 macOS `Darwin 25.5.0`＋系統 bash 3.2.57＋zsh 實跑；
逐字輸出**刻意不登載於本檔**，避免成為第二個 stale 站點——比照 §9 既有紀律）：

```
# P3-V1：--status 前後對照的取樣載具。判準是 rc 與逐行輸出的差分，不是本檔寫死的字串
bash tools/install_mac_nightly.sh --status; echo "REAL_RC=$?"

# P3-V2：(8,9) 天窗口邊界的常駐承接者（darwin-only；在非 Darwin 上恆 skip，不是恆綠）
python -m pytest tools/tests/test_dev_start.py -k CrossSiteBehavioralEquivalence -q
```

⚠️ **鑑別力提醒（硬規則① 第二句）**：P3-V1 的 `rc=0` 本身不是好消息——同一支腳本在 launchd 未載入時
會回 `rc=1`，故 `rc=0` 具鑑別力；但 P3-V2 在**非 Darwin 平台上會整支 skip**，屆時的「全綠」是空轉，
不得當成等價性證明。這一點必須寫進第 ③ 項的驗收紀錄，否則下一個 Windows 輪會拿一片綠燈當通過。

---

## 6. § 判準邊界（❌ 抓不到）

沿用 `ADR-XPLAT-001` 的體例：明文列出本 ADR 的判準**抓不到**什麼，避免「鎖是綠的就以為被保證了」。

1. ❌ **「已實測」是輪次屬性，不是本 ADR 的常數。** 任何一條「已實測」宣稱都只在**該輪的執行平台**
   上成立；切換 checkout 機器後，未在新平台重測的那一半自動退回**推論**。
   🔴 **R67 改寫（本條原文自己就是這個缺陷的樣本）**：本條 R60~R66 版逐字寫
   「❌ **macOS 零真機。** 本機是 Windows 11 / PowerShell 5.1（無 pwsh 7）/ Git Bash」，  <!-- stale-premise-ok: 訂正段必須逐字引述被推翻的原句，否則讀者無從辨認自己手上那份是不是同一版 -->
   把**當下那台機器**寫成了本 ADR 的永久事實。R67 在 macOS 真機上 checkout，該句三項全不成立
   （現查指令見下），而所有以它為前提的排期決策（尤其 Phase 3 的「不排期」）跟著失效卻無任何機械訊號翻紅。
   訂正方式**不是**把它改寫成「本機是 macOS」這種對稱句——那只是把 stale 換個方向，下一輪切回 Windows 又錯一次；  <!-- stale-premise-ok: 反面示範必須逐字寫出，否則「不要這樣改」這句話沒有射程 -->
   而是把「哪個平台被實測過」降為**逐輪資料**，並讓當前平台永遠現查：

   ```
   uname -sr; /bin/bash --version | head -1; echo "SHELL=$SHELL"
   gh run list --limit 10 --json workflowName,event,conclusion,createdAt   # 雲端 CI 可用性，同為輪次屬性
   ```

   🔴 **R70 補記：本表在 R68~R70 期間整整三輪沒有新列，而那三輪正是「平台之爭」出事的三輪**
   （`DEF-101-756`）。一張**專為回答「哪一輪在哪個平台跑過」而建、卻停在 R67** 的表，等於把
   讀者推回去用別的來源猜——主控就是這樣改用 `sync_onboarding_baselines.py --check-snapshot`
   的 provenance 欄位反推，得出「Windows 側從未有真機輪」這個與開發史相反的結論。  <!-- stale-premise-ok: 逐字保全被駁回的原話＝本段的立案理由 -->
   **本表逐輪補列是收輪必做項**（缺列比欄位寫錯更難發現：缺列不會有任何東西轉紅）。

   🔴 **R70 補上一整條被本表漏掉的證據軌：每日 nightly。** 本表只登記「該輪收輪時人在哪台
   機器」，而本 repo 另有**每天 02:00 自動跑的完整回歸**——Windows 11 真機上由 Task Scheduler
   的 `AutoClaude_Nightly` 觸發（`tools/install_windows_nightly.ps1`，另有 01:00 的
   `AutoClaude_WindowsSmoke`），macOS 上由 launchd `com.autoclaude.nightly` 觸發
   （`tools/install_mac_nightly.sh`）。**那是本 repo 最密集的平台真機證據來源**，卻在本輪之前
   **完全沒有進入任何平台覆蓋判定**：心跳與 log 落在 `AutoClaude/logs/`、被 `.gitignore` 排除、
   14 天輪替、只存在於產出它的那台機器上 ⇒ 從另一台機器結構上看不到。
   現查（**兩個平台家族都讀，不依當前平台分岔**）：`python tools/sync_onboarding_baselines.py --check-snapshot`
   會逐欄印出該平台的 nightly 心跳現況；本機看不到某平台的心跳**只代表本機不是那台機器**，
   `DEF-101-757` 逐字記載了這條劃界。

   | 輪次 | 該輪執行平台（收輪當下實測） | 該輪雲端 CI 可用性（收輪當下實測） | 該輪**未**覆蓋、一律標推論的面 |
   |---|---|---|---|
   | R9~R19 | macOS（`真 Mac 首輪`＝R11，系統 bash 3.2.57；smoke `PASS=10→13`） | 未逐輪登記（本欄 R67r2 才建立） | PowerShell 5.1／`schtasks`／NTFS 語意的實際執行行為（該期間 Windows 訊號僅來自雲端 `windows-latest`） |
   | R20~R59 | **Windows 11 真機**（R20 逐字：「本輪首次在真實 Windows 11 機器（非 mac）上執行本 repo」；R42／R59 另有「在本機真實 Windows 11 上失敗」的實測發現） | 未逐輪登記 | launchd／`launchctl`／BSD `stat -f`／bash 3.2／zsh 的實際執行行為 |
   | R60~R66 | Windows 11 / PowerShell 5.1（無 pwsh 7）/ Git Bash | 未逐輪登記（本欄 R67r2 才建立；R60 r3 曾就 root-infra-ci 記過一次不可用，見 `DEF-101-597`） | launchd／`plutil`／`launchctl`／BSD `stat -f`／bash 3.2／zsh／`macos_smoke_local.sh`／`run_local_nightly.sh` 的實際執行行為 |
   | R67 | macOS `Darwin 25.5.0` arm64／系統 bash **3.2.57(1)-release**／預設 shell zsh | **動工時不可用、收輪時已恢復**：07-29~07-31 三日內 push 與 schedule 全數 `failure`（job 未起，annotation 逐字為帳務拒絕）；**2026-08-01 起三支排程 workflow 全數 `success` 且有真實執行時長**（複審員與本包各自以上列指令獨立現查同結論）⇒ 該狀態在 24 小時內翻轉 | PowerShell 5.1／`schtasks`／NTFS 路徑與大小寫語意／Git Bash／`windows_smoke_local.ps1` 的實際執行行為；**Linux runner 的 case-sensitive 檔案系統**（本輪 35 個 git rename 含大小寫收斂，只在 case-INsensitive 的 APFS 上驗過） |
   | R68~R70 | macOS `26.5.2` arm64 真機（`Darwin 25.5.0`） | 一律現查（`gh run list`）；R69／R70 的三筆 Windows 缺陷（`DEF-101-727`／`753`／`754`）皆由雲端 `windows-compat-ci` 抓到、本機 macOS 全綠 | PowerShell 5.1／`schtasks`／Git Bash／`windows_smoke_local.ps1` 的實際執行行為。⚠️ **不得**把本格讀成「Windows 從未驗過」——那是 `DEF-101-756`：Windows 真機覆蓋是 R20~R66 的既成事實，且 Windows nightly 每日仍在跑，見上方 nightly 段 |
   | R71 | **Windows 11 真機**（PowerShell 5.1／繁中系統 console codepage **950**；收輪 commit `1e5214b`） | 收輪當下未逐筆核對 ⇒ **本輪漏做**：該收官 commit 使 `macos-compat-ci` 與 `root-infra-ci` **由綠轉紅**（前一 commit `fd860ab` 兩支皆 `success`），直到 R72 開輪核對才發現並修復（`DEF-101-771`）。本格即「收輪不查雲端 CI」的代價實例 | launchd／`plutil`／`launchctl`／BSD `stat -f`／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為；**pwsh 7**（本機未安裝，`DEF-101-769`；PS 5.1 上 `$IsWindows` 恆 `$null`） |
   | R72 | **Windows 11 真機**（PowerShell 5.1／繁中系統 console codepage **950**）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**（本表補列本身即本輪處置項之一：R71 漏登、而 R70 才剛把「逐輪補列是收輪必做項」寫進上方段落 ⇒ 下一輪即失守） | 一律現查（`gh run list`）；本輪**開輪第一動**即核對雲端 CI，據此查出並修復 R71 收官造成的兩支紅（`DEF-101-771`）。另以 `Start-ScheduledTask` 隨選觸發 `AutoClaude_WindowsSmoke`，`LastTaskResult=0`、log 逐字 `codepage=950`／`PASS=12 FAIL=0`（`DEF-101-774`）＝Windows 側**排程環境**首次取得真機證據 | 同 R71（launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為）；**pwsh 7 仍未安裝**（`DEF-101-769` 本輪複驗維持 open，(a)(b) 兩筆補驗做不到） |

   | R73 | **Windows 11 真機**（收輪 commit `82eee92`）。**pwsh 7.6.4 首次進場**：工具側跑 7.6.4、Task Scheduler 側仍是 PS 5.1 ⇒ 同一份 `.ps1` 在兩個引擎下被執行，全庫 137 支 `.ps1` 在 5.1 下 ERR=29（全因缺 BOM 被 big5 誤讀） | **收輪當下未查 ⇒ 本輪漏做（與 R71 同一形態復發）**：R74 開輪唯讀實查 `gh run list --workflow windows-compat-ci.yml --event push --limit 1`，該收輪 commit `82eee92` 的 `windows-compat-ci` 為 **`failure`**，而同 commit 的 `macos-compat-ci`／`root-infra-ci`／`autoclaude-ci` 三支皆 `success`、六道本機閘門亦全綠。R70 已把「逐輪補列是收輪必做項」寫進上方段落、R71 已付過一次同樣的代價，仍第三次失守 ⇒ R74 起本項改由機械物承接（`ONBOARDING.md` §7 表③ ＋ §9.1 SC-10） | launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為 |
   | R74 | **Windows 11 真機**（PowerShell 工具側；⚠️ **本列為進行中輪次，收輪時必須複驗本列**——比照 R72 的作法） | 一律現查（`gh run list`）；**開輪即查出 R73 收輪 commit 的 `windows-compat-ci` 為紅**（見上一列），該筆即本輪 P0 之一，處置＝把雲端結論接進 `ONBOARDING.md` §7 表③ 並讓「沒記錄」會轉紅 | 同 R73（launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh`）；**pwsh 7 已於 R73 進場**故該面不再列為未覆蓋，但**排程環境仍是 5.1** ⇒ 兩引擎差異屬新增的常設覆蓋缺口 |

   | R75 | **Windows 11 真機**（PowerShell 工具側；⚠️ **本列為進行中輪次，收輪時必須複驗本列**——比照 R72／R74 的作法。本列於帳本尚未寫入 R75 列時即先行建立；帳本 R75 列落地後 `current_round()` 現查已為 **75**，本列即 SC-10 要求的那一列） | 一律現查（`gh run list`）；**本輪收輪必等五支 workflow completed 再收**（R74 已把「沒等雲端結論就收官」列為必修項，見帳本該輪列） | 同 R74（launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為）；**排程環境仍是 PowerShell 5.1** 而工具側為 pwsh 7 ⇒ 兩引擎差異仍是常設覆蓋缺口 |
   | R76 | **Windows 11 真機**（PowerShell 工具側，繁中 console codepage 950）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**。本輪為 **7 個修復包並行**於同一棵工作樹，收斂包在各包停工後於主樹重跑全套閘門——任何「全套 rc=0」只對取得它的那個時點有效 | 一律現查（`gh run list`）；🔴 **本輪查出雲端有一整類紅是本機看不到的**：兩支 compat-CI 的 nightly-full 帶 job 層 `continue-on-error`，job 紅但 run 層 conclusion 仍 `success`（實查 `windows-nightly-full=failure`＠run 30803941764）⇒ 「五支全綠」這個判準結構上讀不到它。處置＝`ONBOARDING.md` §7 新增表③-b 逐列記 job 層結論 ＋ 判準⑧ `cloud_nightly_red_problems()`（帳本 `DEF-101-846`） | 同 R75（launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為；**排程環境仍是 PowerShell 5.1** 而工具側為 pwsh 7）。另本輪新增兩支 compat-CI smoke 的 AutoClaude 平台敏感子集步驟，**macOS 側的支數與耗時尚未在真 mac 上量過**（Windows 側已在真機量過，數字只記在帳本 `DEF-101-835`，本表刻意不建第二個家），刻意不把 Windows 的數字寫成 macOS 的實測值 |

   | R77 | **Windows 11 真機**（PowerShell 工具側）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**——比照 R72／R74／R75／R76 的作法。🔴 本輪實測訂正一句沿用多輪的載具宣稱：**PowerShell 工具是 pwsh 7.6.4（Core）**、`powershell.exe -NoProfile` 才是 5.1（Desktop）；上方 R74~R76 三列寫的「PowerShell 工具側」因此**不等於** PS 5.1，凡引擎相依的結論須以顯式 `powershell.exe` 外呼複驗。本輪為 **12 個修復包並行**於同一棵工作樹 ⇒ 任何「全套 rc=0」只對取得它的那個時點有效 | 一律現查（`gh run list`）；🔴 **本輪開輪即查出收輪前的錨落後 4 個 commit 且宣告全綠**，實查 HEAD 的三支 compat／root-infra 皆 `failure`（逐筆查證每個 job 的 steps 數為 0＝Actions 帳務停擺造成的未啟動，不是程式碼紅）⇒ `ONBOARDING.md` §7 表③ 與錨的 `red` 欄已照實回填。**帳務未恢復前，雲端結論不可得，不得以本機全綠代替** | 同 R76（launchd 家族／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為；**排程環境仍是 PowerShell 5.1**）。🔴 本輪另以逐題可重跑矩陣量到一個此前未登記的覆蓋缺口：**mac→Win 方向的靜態注入攔截率為 0/10**（對面平台專屬 API 整類零判準），該缺口**不需 mac 真機**即可補（屬靜態掃描面），與「需 mac 真機的執行期覆蓋」是兩件事。<!-- xplat-rate-history: R77 動工前量測 --> 🔴 **R78 訂正（ARCH-05）：這個數字是 R77 動工前的量測，同一個 commit 落地的第六道判準已把兩個方向都推高**；本 ADR 不登載該量測值，現值一律現跑 `python -m unittest tools.tests.test_platform_neutral_paths.TestXplatInjectionMatrix`（末行印 `[Xplat injection matrix]`），判準本體見 `docs/06_quality/CrossPlatform_Maturity_Criteria.md` M5 列 |
   | R78 | **Windows 11 真機**。工具側＝pwsh 7.6.4（Core）；凡 PS 5.1 語意的標的一律顯式 `powershell.exe -NoProfile` 外呼（沿用 R77 訂正）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**。本輪為**四方複審＋五修復包＋四支獨立 agent 並行**於同一棵工作樹 ⇒ 沿用 R77 的警語：任何「全套 rc=0」只對取得它的那個時點有效。🔴 本輪把這件事由警語升為**已取證的機械事實**：根層 unittest 的 rc 在多 agent 共用樹下是「別人鍵盤的函數」（`DEF-101-878` 族；`MIN_TESTS` 重釘紀律要求的「量測窗口前後工作樹指紋相同」在此作業型態下結構上不成立），故本輪收輪的閘門實測**一律在所有 agent 停工後的窗口內取得** | 一律現查（`gh run list`）。🔴 **本輪未推送前不查、亦不假設**：R77 遺留的月度支出上限在本輪開場已解除（實測依據＝四方複審與九支 agent 全數派工成功），但那是 **API 額度**不是 **Actions 額度**，兩者不同源；雲端結論在本輪 push 之後才可得，**不得以本機全綠代替** | 零覆蓋（無 mac 真機）。🔴 本輪新增一個此前未登記的**跨平台隱形面**：`git` 的行尾正規化只作用於 index、從不回寫工作樹，而 `git status` 兩側套用同一份正規化 ⇒ 工作樹與政策不符時**結構上不可見**（本輪實測並修復 144 支 `.sh` 與 6 支 `.ps1`）。連帶推論：**雲端 fresh clone 全綠不蘊含本機開發環境為綠**，因為 `actions/checkout` 一律重新 smudge。現查配方見 `docs/06_quality/CrossPlatform_R78_Debt_Audit.md` |
   | R79 | **Windows 11 真機**。工具側＝pwsh 7.6.4（Core）；凡 PS 5.1 語意的標的一律顯式 `powershell.exe -NoProfile` 外呼（沿用 R77 訂正）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**。本輪為**十維唯讀掃描＋七個修復包**並行於同一棵工作樹，沿用 R78 的機械事實：根層 unittest 的 rc 在多 agent 共用樹下是「別人鍵盤的函數」⇒ 收輪閘門實測**一律在所有包停工後的單人窗口內取得**（本輪收斂包即在該窗口內重跑十一道閘門） | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**（R77 的 Actions 帳務停擺與 R76 的 job 層 `continue-on-error` 兩個already-known 盲區都要一併看，配方見 `ONBOARDING.md` §7 表③／表③-b） | 零覆蓋（無 mac 真機）。🔴 本輪新增一個此前未登記的方法論缺口：**護欄層自己的稽核痕跡沒有防改寫**——`_GUARD_LINES_REPIN_LOG` 自稱 append-only 而零機械強制，且逐檔凍結表在乾淨 HEAD 上已有 3 筆與磁碟不符（淨額 0、閘門全綠）⇒ 「這一層長了多少、長在哪」的歷史可被壓平。兩者本輪皆已上鎖，現查配方見 `docs/04_planning/R79_HANDOFF.md` §1 |
   | R80 | **Windows 11 真機**。工具側＝pwsh 7.6.4（Core）；凡 PS 5.1 語意的標的一律顯式 `powershell.exe -NoProfile` 外呼（沿用 R77 訂正）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**。本輪為**六個修復包＋舵手＋兩支收工包**並行於同一棵工作樹，而 🔴 **六個包全部在額度上限被半途打斷**——沿用 R78／R79 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，故收輪閘門一律在所有包停工後的**單人窗口**內取得（本輪收斂包即在該窗口內重跑八道閘門）；被打斷的包留下的是半套變更，收斂包逐筆歸因後才決定修或還原 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。🔴 本輪新增一支 push 軌 `shellcheck-ci.yml`（DEF-101-937），它**雲端零次執行**，`ONBOARDING.md` §7 表③ 已照實記為「尚未執行過」而不是留白 | 零覆蓋（R80 當輪無 mac 真機）。POSIX 側改以 `bash:3.2` 容器取證（與 macOS 內建 `/bin/bash` 逐字同版）⇒ **bash 語言層可外推、coreutils 與 exec bit 執行期不可**，逐節劃界見 `docs/06_quality/CrossPlatform_R80_PackF_Posix_Evidence.md` |
   | R81 | **Windows 11 真機**。工具側引擎沿用 R77 訂正的結論（PowerShell 工具＝pwsh 7.x／Core，凡 PS 5.1 語意的標的一律顯式 `powershell.exe -NoProfile` 外呼）——🔴 該引擎版本本輪**尚未複驗**，收輪時須現查，不得沿用上一輪的版本號當本輪實測。⚠️ **本列為進行中輪次，收輪時必須複驗本列**：本列於帳本寫入 R81 第一列的同一刻建立（`current_round()` 現查已為 **81**），即 SC-10 要求的那一列——比照 R75 列已記載的作法。本輪為**多包並行**於同一棵工作樹 ⇒ 沿用 R78~R80 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，故收輪閘門一律在所有包停工後的**單人窗口**內取得 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。兩個已知盲區要一併看：Actions 帳務停擺造成的 `steps: 0`（看起來是紅、其實是未啟動）與 job 層 `continue-on-error` 造成的 run 層假綠，配方見 `ONBOARDING.md` §7 表③／表③-b | 零覆蓋（R81 當輪尚無 mac 真機）。取證路徑於收輪時依實際作法複驗；R80 曾以 `bash:3.2` 容器取證 POSIX 側，該路徑**只能外推 bash 語言層**，coreutils 與 exec bit 的執行期行為不可外推 |

   | R82 | **Windows 11 真機**。工具側引擎沿用 R77 訂正的結論（PowerShell 工具＝pwsh 7.x／Core，凡 PS 5.1 語意的標的一律顯式 `powershell.exe -NoProfile` 外呼）——🔴 該引擎版本 R82 當輪**未複驗**，欄內不登載版本號，現查入口＝`powershell.exe -NoProfile -Command '$PSVersionTable.PSVersion'` 與工具側 `$PSVersionTable.PSVersion` 兩邊各跑一次。⚠️ **本列為進行中輪次，收輪時必須複驗本列**：本列於收輪的單人窗口建立，`current_round()` 現查為 **82**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的那一列。本輪為**多包並行**（13 個 agent 交件：六個修復包＋Q2 減法＋額度政策＋三鏡對抗複驗＋收斂＋接線＋帳本＋對抗稽核）於同一棵工作樹 ⇒ 沿用 R78~R81 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，故收輪閘門實測一律在所有包停工後的**單人窗口**內取得。🔴 本輪另有一項與前八輪都不同的執行條件：**扇出寬度本身受本 repo 自己的額度節流守衛節制**（ADR-XPLAT-005 §2.4 的 80／95 兩軸），該守衛在本輪實戰中擋下過主控自己的扇出呼叫 ⇒ 「本輪派了幾個包」不再是主控單方面的決定，逐輪覆蓋面因此帶有一個新的、與平台無關的變因 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。三個已知盲區要一併看：Actions 帳務停擺造成的 `steps: 0`（看起來是紅、其實是未啟動）、job 層 `continue-on-error` 造成的 run 層假綠，以及 R80 新增後**雲端零次執行**的 `shellcheck-ci.yml`，配方見 `ONBOARDING.md` §7 表③／表③-b | **mac 真機 R82 當輪零覆蓋**（launchd 家族／`plutil`／`launchctl`／BSD `stat -f`／bash 3.2／zsh／`macos_smoke_local.sh`／`run_local_nightly.sh` 的實際執行行為全部未量）。🔴 本輪的 mac 面全部走**靜態掃描與文件對照**，不得讀成執行期覆蓋；R80 用過的 `bash:3.2` 容器路徑 R82 當輪亦未重跑，且該路徑本來就只外推 bash 語言層、coreutils 與 exec bit 的執行期行為不可外推。**排程環境仍是 PowerShell 5.1** 而工具側為 pwsh 7 ⇒ 兩引擎差異仍是常設覆蓋缺口 |
   | R83 | **macOS 真機**（`sw_vers` 26.5.2 build 25F84／`uname -srm` `Darwin 25.5.0 arm64`；系統 `/bin/bash` **3.2.57(1)-release**、預設 shell zsh）——**自 R71 起連續 12 輪 Windows 真機之後首次換回 mac**，故本輪的 Windows 面與前十二輪的 mac 面**角色互換**（見末欄）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**：本列於帳本寫入 R83 首批列的同一刻建立，`current_round()` 現查為 **83**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的那一列。本輪為**六個修復包並行**於同一棵工作樹 ⇒ 沿用 R78~R82 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，收輪閘門實測一律在所有包停工後的**單人窗口**內取得。🔴 本輪另有一項與前十二輪都不同的執行條件：**共用工作樹的破壞性 git 原語已由 PreToolUse hook 阻斷**（`DEF-200-007`：一個 subagent 的 `git stash -q -u --keep-index` 當場清空 16 個修改檔＋4 個未追蹤檔，靠 `stash pop` 還原）⇒ 「多包並行」這個執行條件本身在本輪被證明有資料遺失風險，不再只是 rc 可信度問題 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。三個已知盲區沿用 R82 那一列（帳務停擺的 `steps: 0`／job 層 `continue-on-error` 的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行），配方見 `ONBOARDING.md` §7 表③／表③-b | **Windows 真機 R83 當輪零覆蓋**（PowerShell 5.1／pwsh 7.x 兩引擎差異／`schtasks`／Git Bash／`windows_smoke_local.ps1`／NTFS 大小寫與檔案鎖語意的實際執行行為全部未量）。🔴 本輪的 Windows 面全部走**靜態掃描與文件對照**，不得讀成執行期覆蓋——這正是 R68~R70 那三列反過來的形狀。**排程環境**本輪換成 mac 的 launchd，`schtasks` 那一側因此連 smoke 都沒跑到 |
   | R84 | **macOS 真機**（`sw_vers` 26.5.2 build 25F84／`uname -srm` `Darwin 25.5.0 arm64`；系統 `/bin/bash` **3.2.57(1)-release**、預設 shell zsh；開輪 HEAD `bc024e3`）——**連續第二輪 mac**（R83 為自 R71 起連續 12 輪 Windows 真機後的第一輪）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**：本列於帳本寫入 R84 首批列之後建立，`current_round()` 現查為 **84**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的那一列。本輪為**九個修復包並行**於同一棵工作樹、其後轉入**收斂窗口**（九包全部停工後才取閘門實測）⇒ 沿用 R78~R83 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，收輪閘門實測一律在所有包停工後的**單人窗口**內取得。🔴 本輪與 R83 不同的執行條件：**九包在中途全體停工**，工作樹留下 79 檔未提交改動（71 改＋8 新增、零刪除），保全點＝tag `R84-wip-preserved`（同〈可重啟點四條件〉第 1 條指定的手法）⇒ 本輪的閘門紅有一部分是**跨包干擾**而非單包缺陷，歸因時不得把兩者混為一談 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。三個已知盲區沿用 R82／R83 那兩列（帳務停擺造成的 `steps: 0`＝看起來是紅其實是未啟動／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行），配方見 `ONBOARDING.md` §7 表③／表③-b | **Windows 真機在 R84 當輪零量測**（PowerShell 5.1 與 pwsh 7.x 兩引擎差異／`schtasks`／Git Bash／`windows_smoke_local.ps1`／NTFS 大小寫與檔案鎖語意的實際執行行為全部未量；本輪連一次 Windows 側 smoke 都沒跑）。🔴 本輪的 Windows 面全部走**靜態掃描與文件對照**，不得讀成執行期覆蓋——同 R83 那一列的形狀。**排程環境**本輪仍是 mac 的 launchd，`schtasks` 那一側因此連 smoke 都沒跑到。R80 用過的 `bash:3.2` 容器路徑 R84 當輪亦未重跑，且該路徑本來就只外推 bash 語言層、coreutils 與 exec bit 的執行期行為不可外推 |
   | R85 | **macOS 真機**（`uname -srm` 現查；本列由 R85 的**帳本洩壓包（P1）**在寫入本輪第一列帳本（`DEF-200-091`）的同一刻建立，`current_round()` 現查即為 **85**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**——本列由**單一並行包**建立，它只知道自己那一格；平台版本字串、包數、以及本輪其餘執行條件**當輪未量**，一律由收輪單人窗口補齊，不得沿用 R84 那一列的值當本輪實測。本輪為**多包並行**於同一棵工作樹 ⇒ 沿用 R78~R84 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，收輪閘門實測一律在所有包停工後的**單人窗口**內取得 | 一律現查（`gh run list`）。**本輪 push 之前不查、亦不假設**；雲端結論在 push 之後才可得，**不得以本機全綠代替**。已知盲區沿用 R82~R84 三列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行） | **Windows 真機在 R85 當輪零量測**（截至本列建立時）——本列建立者在 mac 上，Windows 側的執行期行為一項都沒量；本輪若確有 Windows 真機量測，由收輪窗口就地訂正本欄 |
   | R86 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=6229b5e`、建立本列時工作樹 dirty 39 筆）。本列由 **R86 收尾單人窗口**在帳本本輪第一列（`DEF-200-105`）落地後建立，`current_round()` 現查即為 **86**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。**雲端 CI：本輪零 `push` 試探**（掌舵者訴求注⑥逐字要求「先用 act 與 Docker 在本機全面驗證」，且 GitHub CI 額度已用盡）⇒ **雲端本輪零量測**，已知盲區沿用 R82~R85 四列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行）。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R86 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R86 特有的一筆：`--pace` 的額度快取 TTL＝180s（`tools/lib/quota_gate.py:338`）**短於任何刷新間隔** ⇒ 手動查詢多半落在 stale 帶而印出 degraded 地板，該現象在兩平台皆成立、非平台差異（立案見 `DEF-200-105` 一族） |
   | R87 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=746ceac`、建立本列時工作樹 dirty 12 筆）。本列由 **R87 收尾單人窗口**在帳本本輪首列（`DEF-200-107`）落地後建立，`current_round()` 現查即為 **87**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。**雲端 CI：本輪零 `push` 試探**（掌舵者訴求注⑥逐字要求先用 act 與 Docker 在本機驗證，且 GitHub CI 額度已用盡）⇒ **雲端本輪零量測**，已知盲區沿用 R82~R86 五列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R87 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R87 特有的一筆：本輪 8 實作包＋四方複審**全數未執行**——月度支出上限撞頂（`used 610 > limit 500`、`can_purchase_credits: false`）使任何 subagent 派不出去，且該軸**沒有 reset 可以等** ⇒ 本輪跨平台量測面（含 M5 注入矩陣）在兩平台皆為零，非平台差異（立案見 `DEF-200-107`／`DEF-200-108`） |
   | R88 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=a7527b2`）。本列由 **R88 收尾單人窗口**在帳本本輪首列（`DEF-200-109`）落地後建立，`current_round()` 現查即為 **88**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。**雲端 CI：本輪零 `push` 試探**（GitHub CI 額度仍為用盡）⇒ **雲端本輪零量測**，已知盲區沿用 R82~R87 六列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R88 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R88 特有的兩筆：①同 R87，月度支出上限仍撞頂（`used 610 / limit 500`、`can_purchase_credits: false`、`disabled_reason: org_level_disabled_until`）⇒ 8 實作包＋四方複審**全數未執行**，跨平台量測面（含 M5 注入矩陣）在兩平台皆為零，非平台差異；②掌舵者本輪告知 **PG17+pgvector staging（≥1k 列真實 BGE-M3 向量）只有 Windows 11 環境有** ⇒ pgvector 那批 `[DEBT]` 只可能在 Windows 輪轉綠，mac 輪跑到它一律 skip 是正確結果（立案見 `DEF-200-112`；通道已於本輪建於 `run_local_nightly.ps1` pg-e2e stage） |
   | R89 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=3ba5b93`、建立本列時工作樹 dirty 7 筆）。本列由 **R89 收尾單人窗口**在帳本本輪列（`DEF-200-114`／`DEF-200-115`）落地後建立，`current_round()` 現查即為 **89**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。**雲端 CI：本輪零 `push` 試探**（GitHub CI 額度仍為用盡）⇒ **雲端本輪零量測**，已知盲區沿用 R82~R88 七列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R89 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R89 特有的兩筆：①同 R87／R88，月度支出上限仍撞頂（`extra_usage`／`spend` 兩軸皆 100%、`resets_at=null`）⇒ 四方複審**結構上派不出去**（`--pace` 實測 `cap=0 band=halt binding=extra_usage`），本輪全部結論皆為單人自證，跨平台量測面（含 M5 注入矩陣）在兩平台皆為零，非平台差異；②本輪治的 `DEF-200-112` 是**平台中立**的訊息面缺陷（halt 兩型在 `--pace` 與閂鎖後訊息上分不出來），兩平台同形，修法零平台分支（詳情＝`docs/06_quality/CrossPlatform_R89_Closure_Evidence.md`） |
   | R90 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=be53ff0`、建立本列時工作樹 dirty 17 筆）。本列由 **R90 帳本單人窗口**在帳本本輪首批列（`DEF-200-126`~`DEF-200-129`）落地後建立，`current_round()` 現查即為 **90**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。⚠️ **本列為進行中輪次，收輪時必須複驗本列**——建立者只知道自己那一格，包數與其餘執行條件由收輪窗口補齊。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R89 八列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行）。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R90 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R90 特有的兩筆：①**額度由 halt 恢復**（R87~R89 連三輪月度支出上限撞頂使複審派不出去，本輪掌舵者切換帳號後解除）⇒ 本輪起四方複審重新可派，與平台無關；②本輪為**多包並行**於同一棵工作樹——🔴 **包數訂正（R90 收尾窗口）：本列原記「額度／PRD／PlaybookRunner／帳本四線」，實際至少 5 條線**（帳本／A 額度取數／B PRD／C PlaybookRunner／D ADR-交棒書），**再加包 E（平台條件記債）、旁測包、交棒書編纂包，全輪共 8 包**；低估包數會讓「rc 是別人鍵盤的函數」這個結論的強度被低估——沿用 R78~R89 的機械事實：根層 unittest 的 rc 是「別人鍵盤的函數」。🔴 **本輪的紅數有兩組，兩組都必須帶座標才可引用**：**(a) 移動樹讀數**＝帳本包收尾實測 **18 支紅**，逐支歸屬為 3 支護欄層行數棘輪（另一包的兩支 test 檔 +149）／4 支 ONBOARDING §7 live 格失準（另一包拆除死接縫致 AutoClaude total 20425→20417）／11 支即本列缺列所致的 SC-10 及其零串音級聯，歸因法＝mtime ＋ 持有面前後雜湊 ＋ 逐筆命中；**座標補記（R90 收尾窗口依包 D 要求補）＝量測於 2026-08-15 約 14:0x–14:3x (+08:00)、`HEAD=be53ff0e2d524bb34e341e1987690b2ace4c1e18`、當時 dirty 17~19 筆且仍在增長**（同一棵樹於 22 分鐘內由 19 增為 23 筆，逐時刻表見 `docs/04_planning/R90_HANDOFF.md` §0.1）⇒ 該讀數**不具憑證力**，僅可作為歸因線索。**(b) 靜止樹憑證**＝R90 收尾單人窗口在八包全部停工後量得，座標與原始整行見 `R90_HANDOFF.md` §0.0 與〈附錄 Z〉，那一組才是本輪收輪的唯一有效讀數。**下一輪不得引用「18」這個數字，除非同時引用它的座標。** |
   | R91 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=5d6e3bc`、建立本列時工作樹 dirty 10 筆）。本列由 **R91 單人窗口（Developer）**在帳本本輪首批列（`DEF-200-135`／`DEF-200-136`）落地後建立，`current_round()` 現查即為 **91**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。⚠️ **本列為進行中輪次，收輪時必須複驗本列**——建立者只知道自己那一格，包數與其餘執行條件由收輪窗口補齊；本輪至此為**單包（零並行）**於靜止樹，故 rc 可歸因，不適用 R78~R90 那條「rc 是別人鍵盤的函數」。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R90 九列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行）。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R91 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R91 特有的一筆：本輪唯一動到的跨平台面是 **hook stdout 的 JSON 送達形態**，而 `ensure_ascii=True` 正是為了 Windows 非 UTF-8 codepage（cp1252／cp950）而選的——該選擇在本輪**只在 mac 上驗過**（`.claude/hooks/context_budget_guard.py` 的模組層 `reconfigure` 失敗路徑，在 mac 上構造不出來）⇒ 那一半仍是靜態推論，交棒 Windows 輪複驗 |
   | R92 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=12246db`、建立本列時工作樹 dirty 20 筆）。本列由 **R92 設計包（機械 autocompact＋84/94 訊號帶）**在帳本本輪首列（Q-1／`autocompact_posture` settings 鏈失明修復）落地後建立，`current_round()` 現查即為 **92**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。本列已於 **R93 收尾單人窗口複驗**：本輪為**多包並行**於同一棵工作樹（設計包／帳本結案包／E 族複審修復包／R92 guard 修復包），移動樹上的 rc 讀數不具憑證力，收輪靜止樹複量見 R93 該列。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R91 十列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R92 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R92 特有的兩筆：①本輪把機械 compaction 釘進 repo settings（`autoCompactEnabled` ＋ `env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=90`，取捨見 ADR-XPLAT-008）——env 注入已在 mac 實證（posture 印出 `'90'`），**Windows 側同一條注入鏈未驗**（靜態推論：settings `env` 區塊為平台中立契約）；②context 訊號帶 75/90→**84/94**（掌舵者裁決，與額度尺 85/95 錯開）——閾值判定為純函式、平台中立，但 hook stdout 送達形態的 Windows 半邊沿 R91 該列的劃界仍為靜態推論，一併交棒 Windows 輪複驗 |
   | R93 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`）。本列由 **R93 收尾單人窗口**在帳本本輪首列（`DEF-200-139`）落地後建立，`current_round()` 現查即為 **93**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。本輪為**收尾窗口**：R92 帳本結案（8 項掌舵者裁決＋改派稅 27→29 列）＋容量自適應攤提落地（`DEF-200-122`／`DEF-200-114`／ADR-XPLAT-009）＋護欄層行數棘輪最終重釘（R90/R91/R92 連升 streak 由 R92 淨額 -7 打斷）三線收斂於本輪，逐項證據見 `CrossPlatform_R91_Scan_Findings.md` §F~§I-25。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R92 十一列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R93 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論。🔴 R93 特有一筆：收尾途中發現「兩條並行工作線都已停工」的前提在動工當下並不成立（容量自適應攤提的 account-key 延伸仍在落地），逐次量測與定案判準（連續三次靜止檢查）見 `CrossPlatform_R91_Scan_Findings.md` §I-25——**這是平台中立的流程教訓，非平台差異** |
   | R94 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`）。本列由 **R94 收尾單人窗口**在帳本本輪首列（`DEF-200-140`）落地後建立，`current_round()` 現查即為 **94**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。本輪為**全案收尾**：容量自適應攤提機制（`account_key` 訊號）四方複審（Architect／SA／SD／QA，含兩輪 REJECT→修復→複驗）全數 APPROVE，`ADR-XPLAT-009` 狀態由 Proposed 轉 Accepted；`DEF-200-114` 二次訂正落地（索引化＋證據檔 §J-1）；D1 發現（account_key 缺席退化路徑補 `note_degraded()`）以 `DEF-200-140` 承載；改派稅 27 列 R93→R94；護欄層行數棘輪重釘 84367→84406（+39，第 2／2 輪，見 §J）。逐項證據見 `CrossPlatform_R91_Scan_Findings.md` §J。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R93 十二列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R94 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論 |
   | R95 | **macOS 真機**（`uname -srm` 現查為 `Darwin 25.5.0 arm64`；`HEAD=45ba611`、建立本列時工作樹 dirty 21 筆）。本列由 **R95 收尾單人窗口**在帳本本輪首批列（`DEF-200-141`~`DEF-200-144`）落地後建立，`current_round()` 現查即為 **95**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。本輪三個並行包（Pkg-B 治理檔禁寫／Pkg-C 配速致動器／Pkg-D 喚醒選路）停工後由收尾窗口收攏：三份 R95 證據檔登記 `_GOVERNANCE_DOCS`、帳本時鐘 R94→R95（29 列改派）、`AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES` 補進 ENV_SPEC、根 CLAUDE.md 守衛總表 govwrite 列更新；護欄層行數棘輪處置見 `CrossPlatform_R95_Guard_Repin_Evidence.md`。**雲端 CI：本輪零 `push` 試探** ⇒ **雲端本輪零量測**，已知盲區沿用 R82~R94 十三列。🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R95 當輪零量測**——本列建立者在 mac 上；本輪 Windows 側全部為靜態推論 |
   | R96 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26200-SP0`；`HEAD=51d0cf1`、建立本列時工作樹 dirty **15 筆**、修復包 C1 於 2026-08-19 動工時 **16 筆**；🔴 **定案值＝16 筆**——由**最後的收尾單人窗口**在所有包停工後以 `git status --porcelain` 當回合重量填實（14 筆 ` M` ＋ 2 筆 `??`＝本輪新建的兩份 R96 證據檔）。誠實劃界：該讀數取於本輪最後一次**人為**寫檔之後、收輪閘門重跑之前；閘門執行自身若再生出衍生檔（本輪入場時 `AutoClaude/.perf_baseline.toml` 與 pgvector fixture 曾以 dirty 出現、其後被還原），那不屬本格所指的人為改動面）。🔴 **第 ⑩ 波複驗（本格最終狀態）**：所有包停工後當回合重量仍為 **16 筆**（14 筆 ` M` ＋ 2 筆 `??`），**但組成已變**——第 ⑦ 波清單中的 `.perf_baseline.toml` 與 pgvector fixture 已還原，換成 `ONBOARDING.md`／本 ADR 自身／`tools/lib/quota_messages.py`／`tools/tests/test_block_destructive_git_r83.py` 等。**總數相同純屬巧合，不得讀成「工作樹沒變」**；下一輪引用本格時必須連同這句一起看，逐檔清單見 `CrossPlatform_R96_Closure_Evidence.md` §8.9.1——**自 R83 起連續 13 輪 macOS 之後首次換回 Windows**，故本輪的 mac 面與前十三輪的 Windows 面**角色互換**（見末欄），這正是 R83 那一列反過來的形狀。本列由 **R96 四方複審修復包 A（文件／帳本／ADR）**在帳本本輪首批列（`DEF-200-149`~`DEF-200-157`）落地後建立，`current_round()` 現查即為 **96**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。🔴 **本列的「進行中輪次」警語已於 R96 第二輪四方複審後由修復包 C1 結清**（原文逐字寫「本列由單一並行包建立，它只知道自己那一格；總包數與收輪閘門讀數一律由收輪單人窗口補齊」，而收尾單人窗口寫了 §8 卻沒回頭補這一列 ⇒ 一列自稱草稿卻全綠地留到複審——根因是 **SC-10 是純缺席型判準、只問「當前輪那一列在不在」、完全不判內容**，立案見 `DEF-200-171`；R85／R90／R91 三列同形）。**補齊如下**：**(a) 總包數（逐波可考）** ＝ ①Windows 真機切換輪的第一批修復；②第一輪四方複審（Architect／SA／SD／QA）＋閘門取證專員，全數 REJECT；③修復包 A（文件／帳本／ADR）與包 B（程式／測試）**並行**；④收尾單人窗口（`MIN_TESTS` 3284→3462 重釘＋全套 pass A/B/C）；⑤第二輪四方複審，四方全數 `APPROVE_WITH_CONDITIONS`；⑥修復包 C1（文件／帳本／ADR）與 C2（程式／測試）**並行** ⑦**最終收尾單人窗口**（在包 C1／C2 停工後重跑全套並整節改寫 §8.2）⇒ **工作包 7 波（含第 ⑦ 波最終收尾單人窗口）、其中兩波為雙包並行；複審 2 輪 × 4 方 ＋ 閘門取證專員 1**。🔴 **修復包 D1 補記（第三輪四方複審之後）**：原文寫「6 波」而同格稍後又自陳有第 ⑦ 波，兩者互斥（第三輪複審 SA 的 C-1 實測命中）。其後另有 ⑧ **第三輪四方複審**（Architect／QA 有條件核准、SD `REJECT`、SA 不核准現在 commit）與 ⑨ **修復包 D1（文件／帳本／ADR）＋D2（程式／測試）並行** ⇒ 截至該次補記共 9 波。其後另有 ⑩ **最終收尾單人窗口（第二次）**——在 D1／D2 全部停工後照相工作樹、重量護欄層行數（**零漂移**）、整節重跑並改寫 §8.2、判定 D1／D2 兩份交件報告的矛盾說法，逐項＝同檔 **§8.9**。🔴 **本格由第 ⑩ 波定案，不再是待填值**：**全輪工作波 10 波、其中三波為雙包並行；複審 3 輪 × 4 方 ＋ 閘門取證專員 1**。**(b) 收輪閘門讀數** ＝ `CrossPlatform_R96_Closure_Evidence.md` **§8.2** 八道全 rc=0（原七道 ＋ 第 ⑩ 波新增的第 8 道 `check_pytest_baseline_sites.py`，編號劃界見該節）——🔴 **該節已於 2026-08-19 由第 ⑩ 波「最終收尾單人窗口（第二次）」在所有包（含 D1／D2）停工後重跑並整節改寫**，這已是它的**第三版**（第 ④ 波原文 → 第 ⑦ 波 → 第 ⑩ 波；前兩版為何作廢逐字保留在同檔 **§8.6** 與 §8.2 前言）。🔴 **本格刻意不複寫任何收輪讀數**：`Ran N tests`／`帳本 N 筆`／`未結存量 N 列`／pytest 計數這類數字**只住 §8.2 一個家**——把收輪讀數抄進本 ADR 正是 `DEF-200-163` 的第二個家族成員（第三輪四方複審 SD 實測命中：抄上去的那一刻閘門就轉紅）。**定案讀數一律現查 `CrossPlatform_R96_Closure_Evidence.md` §8.2 那張表**，本格只留不帶數字的定性結論：`run_root_unittests` rc=0／`OK`（🔴 **第三輪四方複審後改判，由修復包 D1／D2 執行**：原文寫「本輪未再重釘 `MIN_TESTS`」，理由是「重釘會連動 `ONBOARDING.md` 的 live 格，而那又要求再跑一次全套」——QA 當回合實查 `tools/sync_onboarding_baselines.py::measure_rootunit()` 證實該因果**機械上不存在**：live 格 `import run_root_unittests` 讀的是 `MIN_TESTS` **常數本身**、刻意不重跑整套，`--check`／`--write` 皆為秒級 ⇒ 成本為零。本輪最終**決定重釘為當回合實測值**，下限與實收的 gap 歸零；定案讀數一律見 §8.2 實測表，本格不複寫數字）、`check_defect_log_crossref` rc=0 且 stdout＋stderr 搜「早退」命中 0 次（帳本有效狀態紀錄筆數與未結存量列數一律見 §8.2，本格不複寫）、`local_ci_gate` rc=0（七道 gate 全 PASS；🔴 **pytest 計數不在 ADR 內開第二個家**——唯一 SSOT ＝ `ONBOARDING.md` §7，本輪讀數見 `CrossPlatform_R96_Closure_Evidence.md` §8.2。原文逐字抄了 `local_ci_gate` 的 pytest 尾巴，當場讓 `test_doc_loc_baseline_freshness_r60.py::TestR69AdrMeasurementTokensAreLive` 轉紅——那正是 `DEF-200-163`「把收輪閘門讀數抄進一份會被閘門掃描的文件，本身就會在跑完閘門之後製造新紅」的第二個家族成員，第三輪複審由 SD 實測命中）、`check_loc_budget --json` rc=0（四類 violations 皆空陣列）、`archive_defect_log --check` rc=0、`sync_onboarding_baselines --check` rc=0、`ruff` `All checks passed!`。遞迴停損的劃界見同檔 **§8.7**（第 ⑦ 波）與 **§8.9.4**（第 ⑩ 波，該節另附「為何那兩道不必重跑」的掃描面實查依據）。本輪為**多波並行**於同一棵工作樹 ⇒ 沿用 R78~R95 的機械事實：多 agent 共用樹時根層 unittest 的 rc 是「別人鍵盤的函數」，收輪閘門實測一律在所有包停工後的**單人窗口**內取得。🔴 本輪另新增一個此前未登記的、**與平台無關**的收輪順序缺陷：`current_round()` 由缺陷帳本現查，而孤兒 backlog／改派出口保鮮／存量棘輪／本 SC-10 四類判準都吃它 ⇒ 「修 code → 跑閘門全綠 → 寫帳本 → commit」這個順序**結構上必然**在寫帳本之後生出新紅（本輪實測 19 筆根層 failure 全數由此而來），立案見 `DEF-200-163`。**雲端 CI：本輪入場實查（`gh run list` ＋ `gh run view --json jobs`，原始讀數見 `CrossPlatform_R96_Closure_Evidence.md` §1）最近 10 筆 run 全 failure 且牆鐘 ≤8 秒、抽驗 `32031136314` 得 `jobcount=1, steps=0`＝runner 從未被配置（帳務／額度平面），不是測試紅** ⇒ 這段期間任何「push 軌全綠」宣稱一律不成立，本機閘門是本輪唯一的活體驗證。🔴 **不得以本機全綠代替雲端**；已知盲區沿用 R82~R95 十四列 | **mac 真機在 R96 當輪零量測**（launchd 家族／`plutil`／`launchctl`／BSD `stat -f`／bash 3.2／zsh／`macos_smoke_local.sh` 的實際執行行為全部未量）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論。🔴 R96 特有的一筆：本輪修好的八筆缺陷有**五筆**是「mac 上恆綠、Windows 上才現形」，逐筆歸因見 `CrossPlatform_R96_Closure_Evidence.md` §2；其反方向（本輪為過 skip 天花板而顯式重釘的兩個常數，會在下一次 mac 開工時翻紅）**完全同構**，立案見 `DEF-200-155`——這一格因此不是「這一輪剛好沒 mac」，而是**判準形狀本身**每次切換都會付的稅 |
   | R98 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26200-SP0`；`HEAD=ba4599f`、建立本列時工作樹 dirty **13 筆**：9 筆 ` M` ＋ 4 筆 `??`）——**自 R96 起連續第二輪 Windows 真機**（R96 為自 R83 起連續 13 輪 macOS 之後首次換回 Windows；本輪延續同一平台，不是又一次切換）。⚠️ **本列為進行中輪次，收輪時必須複驗本列**——本列由**收尾單人窗口**在多包停工後建立，工作樹是否還有後續動作未知，附帶的閘門讀數與 dirty 筆數僅為建立當回合的快照。🔴 **「R97」輪次名稱撞號訂正**：`R97` 這個輪次名稱已被 commit `295daec`（額度哨兵無人看管耗用 token 修復，非跨平台複審系列）用掉，帳本原「承接輪次：R97」全數（存量 40 筆）已一次性訂正為 R98，`current_round()` 現查即為 **98**，權威源＝`tools/check_defect_log_crossref.py::current_round`，即 SC-10 要求的那一列。本輪工作波（收尾單人窗口盤點）＝①帳本瘦身包×2（改派出口保鮮、承接 R95 到期改派列的後續處置，`DEF-200-128`／`DEF-200-129`／`DEF-200-132`／`DEF-200-159`~`DEF-200-164` 等一族的批次改派承接 R98）；②PRD 差距分析包（對照 `docs/01_requirements/AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md` 全 1833 行逐節核對現有實作，PowerShell 工具實跑三批測試 447+408+62 passed，見 `CrossPlatform_R98_PRD_Gap_Analysis.md`，新立 `DEF-200-176`）；③LOC 拆分包×2（`tools/lib/quota_policy.py`／`schedule_backend.py`／`sentinel_lifecycle.py` 三支頂格檔各拆出 `quota_policy_env.py`／`schedule_backend_calendar.py`／`sentinel_lifecycle_arm.py` 子模組解除 LOC 頂格，`git diff --stat` 淨額 94 insertions(+)／479 deletions(-)），其中一個 LOC 拆分包因 context 撞線中止、零改動落地；④兩筆真修復：`DEF-101-941`（BSD/GNU 掃描 22 類缺口記載已久卻無機械物在守，本輪補 `base64 -w`／`sha256sum` 兩條進 `tools/tests/test_bash32_compat.py` 的 `_PATTERNS`／`_BAN_TOKEN_SAMPLES` 與 `tools/macos_smoke_local.sh` 散文清單）與 `DEF-200-131`（`tools/lib/governance_docs.py` 的治理文件發現面常數（改名前單一樣式 `CrossPlatform_*.md`）看不到 `Quota_*.md` 命名慣例的姊妹檔，改為樣式元組 `_GOVERNANCE_DOC_GLOBS` 並登記 `Quota_R90_CrossAccount_Experiment.md`）。**雲端 CI：本輪零 `push` 試探**（掌舵者訴求逐字要求「GitHub CI 額度已用盡，本輪一律先用 act／Docker 本機驗證」）⇒ **雲端本輪零量測**，已知盲區沿用 R82~R96 十五列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行／`windows-compat-ci`與`macos-compat-ci` 近期 `runner_id=0` 帳號層級停擺，見 `DEF-200-174`）。🔴 **不得以本機全綠代替雲端** | **mac 真機在 R98 當輪零量測**（launchd 家族／`plutil`／`launchctl`／BSD `stat -f`／bash 3.2／zsh／`macos_smoke_local.sh`／`run_local_nightly.sh` 的實際執行行為全部未量）——本列建立者在 Windows 上，沿用 R96 該欄登記的 mac 面未覆蓋清單；本輪 mac 側全部為靜態推論（`DEF-101-941` 的 BSD/GNU 22 類補強僅載具自驗 regex 對已知壞樣本命中，非真 bash 3.2 執行期覆蓋） |
   | R100 | **macOS 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `darwin macOS-26.5.2-arm64-arm-64bit`；`HEAD=772e28b`、建立本列時工作樹 dirty **65 筆**：53 筆 ` M` ＋ 12 筆 `??`）——**自 R96／R98 兩輪 Windows 真機之後換回 mac**。本列由**收尾單人窗口**在所有並行包停工後建立，故**刻意不自標草稿警語**（R107 訂正：原文此處逐字引了 `DEF-200-171` 那句草稿警語本身——該列的 SC-10 內容判準補上後，逐字引述即命中禁詞，同 R73「訂正註記逐字引述壞形態＝製造新違規」判例，故改為指稱不引文；判準已於 R107 落地，本列建立當時即自律遵守其精神）：`current_round()` 現查為 **100**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。🔴 本窗口的工作面＝解除根層閘門**兩道**早退（靜態標籤掃描的 `AutoClaude/tests` 檔數下限過期；`MIN_TESTS` 取證敘述保鮮自檢）＋重釘四處棘輪（`skip_tag_policy._TREE_FILE_FLOORS`／`run_root_unittests.MIN_TESTS`／`test_subprocess_encoding_hygiene._CHILD_SITE_FLOOR`／基線數字站點納管）＋帳本輪次時鐘由 R98 推進至 R100。🔴 **護欄層行數棘輪與 `prose` 分桶棘輪本輪未重釘**（前者當輪淨額超出 `net_cap_for_round(100)`；後者是 shrink-only 桶、依其判準自陳需四方複審），確切數字已交主控裁決 ⇒ **不得**把本列讀成「本輪閘門已收斂」。逐項讀數與 rc 見收件回報 | **本輪零 `push` 試探 ⇒ 雲端零量測**（沿用 R98 的訴求：GitHub CI 額度優先本機驗證）。已知盲區沿用 R82~R98 各列（帳務停擺造成的 `steps: 0`／job 層 `continue-on-error` 造成的 run 層假綠／`shellcheck-ci.yml` 雲端零次執行／`runner_id=0` 帳號層級停擺，見 `DEF-200-174`）。🔴 **不得以本機全綠代替雲端**——況且本輪本機亦非全綠 | **Windows 真機在 R100 當輪零量測**（`Get-ScheduledTask` 的 `NextRunTime` 憑證／PowerShell 5.1 vs pwsh 7 兩引擎差異／CP950 console／NTFS 大小寫與檔名保留字的執行期行為，全部未量）——本列建立者在 mac 上，Windows 面全為靜態掃描與文件對照，**不得**讀成執行期覆蓋 |
   | R210 | **macOS 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `darwin macOS-26.6.2-arm64-arm-64bit`）。本列由 **R210 收尾單人窗口**在帳本時鐘改源（`current_round()` 改讀 R 系列證據檔／交棒書檔名最大號）後建立，`current_round()` 現查即為 **210**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。R101～R209 期間本表未逐輪補列：帳本時鐘凍結於 R100 使 SC-10 對那 109 輪零訊號，各輪平台／雲端狀態見各輪 `CrossPlatform_R<N>_*.md` 證據檔，本列不回頭補寫史料。本輪＝技術債結案終輪（未結 2→0、ADR-XPLAT-013 翻 Accepted、DEF-101-887 修法），兩個並行開發包於同一棵工作樹停工後由收尾單人窗口重跑閘門 | 本輪 push 後現查 `gh run list`（run id 與 conclusion 記於 `CrossPlatform_R210_Debt_Closure_Final_Evidence.md`〈四〉）；🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R210 當輪零量測**（DEF-101-887 的 tree 欄首筆真樣本只會由 Windows nightly 產出；ps1 改動僅以 pwsh 7 ParseFile 與靜態鎖驗證）——本列建立者在 mac 上；Windows 側全部為靜態推論 |
   | R211 | **macOS 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `darwin macOS-26.6.2-arm64-arm-64bit`）。本列由 **improving_113 主控（Fable 5.1 兼 Architect）**在本輪審計證據檔 `CrossPlatform_R211_ZeroTrust_Audit_113.md` 建檔那一刻建立（建檔即把 `current_round()` 自 210 推進為 **211**；權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列；本列最終讀數由收尾單人窗口在所有並行包停工後以當回合閘門輸出重寫（本列不自標草稿字樣）。本輪＝軌道① 第 113 輪（PRD v2.1 剩餘收斂：W1 模型角色參數化／W2 喚醒成本落帳／W3 引擎分片休眠），三個 Sonnet 開發包（W1／W2 串行於 tools/、W3 於 AutoClaude/）＋四面唯讀審查鏡，建列時工作樹 dirty 24 筆 | 本輪 push 後現查 `gh run list`（run id 與 conclusion 記於 `CrossPlatform_R211_ZeroTrust_Audit_113.md`〈四〉）；🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R211 當輪零量測**（本輪 mac 開發；`.ps1`／schtasks 面本輪零改動；Windows 機待辦沿用 `CrossPlatform_R210_Debt_Closure_Final_Evidence.md`〈八〉並於本檔〈六〉續記）——本列建立者在 mac 上 |
   | R212 | **macOS 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `darwin macOS-26.6.2-arm64-arm-64bit`）。本列由 **R212 收尾單人窗口**在本輪證據檔 `CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md` 建檔後建立，`current_round()` 現查即為 **212**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝喚醒鏈五缺陷（DEF-200-516 家族）與額度參數檔分層（DEF-200-520）的修復輪（含產品面 DEF-200-518 的軌道① T1 最小響應），多個並行開發包於同一棵工作樹停工後由收尾單人窗口重跑閘門 | 本輪 push 後現查 `gh run list`（run id 與 conclusion 記於 `CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md`〈四〉）；🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R212 當輪零量測**（本輪 mac 開發；A-1 閘與 E-A 的 `-Once` 路徑、`--env-doctor` 在 PS 5.1／cp950 的輸出皆只有靜態推論；Windows 機待辦見證據檔〈八〉）——本列建立者在 mac 上 |
   | R213 | **macOS 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `darwin macOS-26.6.2-arm64-arm-64bit`）。本列由 **R213 收尾單人窗口**在本輪證據檔 `CrossPlatform_R213_DebtZero_FourParty_Evidence.md` 建檔後建立，`current_round()` 現查即為 **213**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝掌舵者「做完＝沒有積欠 BUG 與技術債」輪：PRD §16.2 ⏸／📎 列清倉與 v2.1.21 修訂（➖ 列移出結案表）、結構性長債 DEF-101-018／DEF-101-398／DEF-101-701／DEF-101-702／DEF-101-980 結案、ruff 全庫歸零、`tools/dev_start.py` 拆分、PRD §11.1／§11.8 模擬驗收；七個 Sonnet 執行包＋四方審查於同一棵工作樹，由收尾單人窗口重跑閘門 | 本輪 push 後現查 `gh run list`（run id 與 conclusion 記於證據檔〈十〉）；🔴 **不得以本機全綠代替雲端** | **Windows 真機在 R213 當輪零量測**（本輪 mac 開發；dev_start 拆分的 Windows bootstrap 路徑、smoke `.ps1` 新 step、ruff 修法皆未在 Windows 實跑；Windows 機待辦見證據檔〈十〉）——本列建立者在 mac 上 |
   | R214 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26300-SP0`）。本列由 **R214 Developer（Sonnet）**在本輪證據檔 `CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md` 建檔後建立，`current_round()` 現查即為 **214**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝哨兵「自願停機後不續跑」三根因（DEF-200-560／561／562）的修復輪：哨兵存活判準改對話記錄、harness 2.1.303 限額記錄辨識、續跑逃生口出聲；單一 Developer 於一棵工作樹落地，主控親驗與 commit 在後 | 本輪 push 後現查 `gh run list`（run id 與 conclusion 記於證據檔〈七〉）；🔴 **不得以本機全綠代替雲端** | **mac 真機在 R214 當輪零量測**（launchd 家族／`launchctl`／BSD `stat -f`／bash 3.2／zsh 的實際執行行為全部未量；本輪新增的 `transcript_activity.py` 與 `escape_hatch_note` 皆純 stdlib、平台中立，但 mac 側未實跑）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論 |
   | R215 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26300-SP0`）。本列由 **R215 收尾單人窗口**在本輪證據檔 `CrossPlatform_R215_PendingVerification_Closure.md` 建檔後建立，`current_round()` 現查即為 **215**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝〔OI-20261120-016〕「待驗尾巴算 BUG」輪：真機自驗載具 `tools/realverify.py`（DEF-200-612；真 `claude -p`、真 schtasks、真逐字稿斷言）落地並跑過各案例家族，連同換 session 依快取成本（保溫、長等待分段、硬線、F4；DEF-200-613～615）的收尾；多個 Sonnet 執行包於同一棵工作樹停工後由收尾單人窗口重跑閘門 | 本輪 push 後現查 `python tools/ci_wait.py --commit <rev>`（run id 與 conclusion 記於證據檔，**不得以本機全綠代替雲端**）；🔴 CI 無 Claude 認證，`realverify` 不進 CI | **mac 真機在 R215 當輪零量測**（本輪新增的 `tools/lib/realverify/` 只在 Windows 實跑；Windows 專屬函式皆以 `os.name` 守衛、非 Windows 一律環境缺件 rc 2，但 macOS 側行為只有靜態推論）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論 |
   | R216 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26300-SP0`）。本列由 **R216 收尾單人窗口**在本輪證據檔 `CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md` 建檔後建立，`current_round()` 現查即為 **216**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝掌舵者「專注在不要讓 Cache 過期」輪：換 session 改依快取成本（硬線、F4）、主控保溫、子代理長等待分段的連動面收齊（ADR-XPLAT-004 §2.19、PRD v2.1.22、缺陷 DEF-200-611～615）；單一收尾窗口於一棵工作樹落地，主控親驗與 commit 在後 | 本輪 push 後現查 `python tools/ci_wait.py --commit <rev>`（run id 與 conclusion 記於證據檔，**不得以本機全綠代替雲端**） | **mac 真機在 R216 當輪零量測**（keepwarm／runlong／waitfor 的子行程旗標、`os.name` 守衛路徑在 macOS 側只有靜態推論；`realverify` 只在 Windows 實跑）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論 |
    | R217 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26300-SP0`）。本列由 **R217 A9 收尾單人窗口**在本輪證據檔 `CrossPlatform_R217_WorkProgress_Closure_Evidence.md` 建檔後建立，`current_round()` 現查即為 **217**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝工作推進軸期 A 收尾：未結項登記簿 OIR（`tools/lib/openitems/`）、完成閘、叫醒預算與保溫錨互斥、名冊收斂與交棒後舊視窗自動關閉（DEF-200-630／631）、真機驗證載具與 AutoClaude 三件產品缺陷（DEF-200-624～626）；多個 Sonnet 執行包於同一棵工作樹落地，由收尾單人窗口重跑閘門，主控親驗與 commit 在後 | 本輪 push 後現查 `python tools/ci_wait.py --commit <rev>`（run id 與 conclusion 記於證據檔，**不得以本機全綠代替雲端**）；🔴 CI 無 Claude 認證，`realverify` 不進 CI | **mac 真機在 R217 當輪零量測**（`tools/lib/openitems/` 與 `oldwin` 系列只在 Windows 實跑；`winproc`／`oldwin` 的 Windows 專屬函式皆以 `os.name` 守衛、非 Windows 一律環境缺件，macOS 側行為只有靜態推論）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論 |
   | R218 | **Windows 11 真機**（當回合現查 `python -c "import sys,platform;print(sys.platform, platform.platform())"` → `win32 Windows-10-10.0.26300-SP0`）。本列由 **R218 收尾單人窗口（W16-CLOSE1）**在本輪證據檔 `CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md` 建檔後建立，`current_round()` 現查即為 **218**（權威源＝`tools/check_defect_log_crossref.py::current_round`），即 SC-10 要求的本列。本輪＝額度牆續航（QuotaWall）、背景代理掌控與自動換 session、真機驗證副作用隔離（R218-B）本批落地前的棘輪重釘與登記，連同 2026-11-23 撞五小時上限事件的修復（DEF-200-638～645）；多個 Sonnet 執行包於同一棵工作樹落地，由收尾單人窗口重跑閘門，主控親驗與 commit 在後 | 本輪 push 後現查 `python tools/ci_wait.py --commit <rev>`（run id 與 conclusion 記於證據檔，**不得以本機全綠代替雲端**）；🔴 CI 無 Claude 認證，`realverify` 不進 CI | **mac 真機在 R218 當輪零量測**（`sessionctl` 額度牆／park／keepwarm 與 `realverify` 沙盒隔離的 Windows 專屬函式皆以 `os.name` 守衛，macOS 側行為只有靜態推論）——本列建立者在 Windows 上；本輪 mac 側全部為靜態推論 |

   🔴 **R74：「缺列不會有任何東西轉紅」已改為會轉紅（§9.1 SC-10）。** 上方 R70 段落逐字寫著
   「本表逐輪補列是收輪必做項（缺列比欄位寫錯更難發現：缺列不會有任何東西轉紅）」——那句自我
   診斷是對的，而它接下來就連續在 R73 上再度成立（本表在 R74 開輪時停在 R72）。SC-1~SC-9 沒有
   任何一條在驗這件事。SC-10 的判準：**本表必須有一列對應 `current_round()`**（權威源＝
   `tools/check_defect_log_crossref.py::current_round`，R210 起取 R 系列證據檔／交棒書檔名最大號（此前取帳本「發現情境」欄最大 `R\d+`，R100 起該欄零輪號而凍結），
   刻意不寫死輪號）。

   🔴 **R67r2 新增（ARCH-R67-04）：雲端 CI 可用性與平台一樣是輪次屬性，不是本 ADR 的常數。**
   R67 曾在 §8 item 9 把「雲端停擺」當成穩定前提來重寫論證（原文與訂正見該列），而該前提在
   文字寫下後 **24 小時內就翻轉**——月份翻轉時額度重置，排程 workflow 當日全數恢復。
   這與本條 R67 自己剛建立的原則**同型矛盾**：本條把「哪個平台被實測過」降為逐輪資料，
   隔幾節卻把「雲端能不能跑」寫成 ADR 常數。**判準統一如下**：
   - 任何以「CI 現在是死的／活的」為前提的排期、承接或因果論證，**必須先跑上列 `gh run list` 現查**，
     並把結果填進本表該輪那一列；**禁止**在 §8 交棒表或任何非本表位置登載環境狀態
     （§9.1 SC-5 機械強制）。
   - 「本輪沒跑到雲端」只能標記**該輪**未取得雲端訊號，**不能**用來永久調整某個標的的優先序
     ——與本條對平台缺席的處置逐字同構。
   - ⚠️ **本輪的具體待辦**：R67 push 會是約三輪以來第一次真正打到活著的 CI，載荷含 35 個 git rename
     （含 `archive`→`Archive` 大小寫收斂）、兩支 compat-ci 新增的 `paths:` 條目、一支全新的
     `AISDLC_SDD/AISDLC_SDD_v0.30/conftest.py`。**push 後必須立刻以上列指令取證四支 push workflow
     的實際結論**，不得沿用「反正 CI 是死的」的假設；若 `root-infra-ci`／`aisdlc-sdd-ci` 在 ubuntu
     上翻紅，那是三輪來第一份 Linux 訊號，應優先處理。

   **三段式邊界宣稱**（照 `CrossPlatform_Scan_Dimensions.md` §143，禁止簡化成「macOS 已覆蓋」）：
   **已實測涵蓋**＝上表逐格；**已實測不涵蓋**＝Intel Mac、macOS ≤ 14、homebrew bash 5、pwsh 7、
   無 Git Bash 的 Windows；**明文不窮舉**其餘組合。
   ⇒ 本條**不再**構成「Phase 3 不排期」的理由（該理由已於 R67 實測證偽，見 §5 Phase 3 的 R67 訂正段）；
   平台缺席只能用來標記**該輪**未覆蓋，不能用來永久封存一個標的。
2. ❌ **UEP 只數登記筆數，不看實作行數。** 一對可以「留在 `_EXEMPT_PAIRS` 且悄悄長 500 行」而 UEP 完全不動
   （`run_local_nightly` 792 邏輯行、`init_project` 672 行就在裡面）。UEP 量的是「有幾份未受檢的等價宣稱」，
   **不是**「重複了幾行」。若要量行數，須先修 §2.5 的 BOM 缺陷（Phase 2-E），否則量尺對 `.ps1` 恆偏高。
3. ❌ **行為表 parity 只鎖「兩側一致」，不鎖「兩側對」。** §2.4 實測：`C:\Windows\Sysnative\bash.exe`
   兩側裁決一致（皆不排除）⇒ 行為表全綠 ⇒ WSL bash 照樣可能被交出去。
   Windows 執行期鏡另實測本機 64-bit PS 下 `Test-Path C:\Windows\Sysnative\bash.exe` = False
   （Sysnative 只對 32-bit 行程可見）⇒ **可觸達性未證實**，但「parity 鎖住的是 agreement 不是 correctness」
   這個結構點與可觸達性無關。Phase 1-A 必須把 Sysnative 明文記入「已實測不涵蓋」常駐表
   （照 `CrossPlatform_Scan_Dimensions.md` §143 的三段式：已實測涵蓋／已實測不涵蓋／明文不窮舉）。
4. ❌ **AC 只數登記筆數，不判斷理由寫得好不好。** 「形狀 C 的 reason 須含硬理由關鍵詞」是關鍵字比對，
   分不出「真硬理由」與「抄一句硬理由關鍵詞」。同 `ADR-XPLAT-001` §4.3.4 對 C1／C2 已劃的同型邊界。
5. ❌ **文件端的語意對應是人審責任。** `ONBOARDING.md:383` §9 有一列以「改用 **v0.30 對應檔**（已補 BOM）」為
   47 支凍結版無 BOM 缺口（`v0.01~v0.29` 的 `run_tlc.ps1` 29 支 + `v0.12~v0.29` 的 `install_post_commit.ps1` 18 支）
   的緩解方案（**我實查該列逐字如此**）；Phase 2-A 若刪 `run_tlc.ps1` 會斷那條救生索，而
   `tools/tests/test_adr_xplat001_c1c2_lock.py` **不會紅**（它只保證 DEF-ID 出現在 §9 區段內，
   不保證那一列描述的是同一個缺口）。這是零機械訊號的靜默治理漂移面。
6. ❌ **`.github/workflows/` 完全在射程外。** `check_script_parity` 只遞迴掃三棵 SSOT 樹 + LATEST tools
   （輸出逐字如此）。兩支 compat-ci（另一盤點者實測合計 1,974 行、canonicalize 後 27.6% 重複、
   alert job **100% 重複**、4 份 paths block 共 400 行、其中 48 個 entry 共用、有效觸發集合只差 1 支檔）
   收斂了 UEP 與 AC 也**不會動一個數字**。若要納管需新機制（pyyaml 讀 workflow、per-job step 對稱斷言、
   paths glob 正規化），本 ADR 明文不納入。
7. ❌ **`AutoClaude/tests` 57,351 行（治理鏡實測 279 檔）不受任何 LOC 預算，本 ADR 亦未納管。**
   因此「多寫一支鎖有代價」這件事，就算 Phase 2-F 落地也只涵蓋根層 `tools/`；
   把新鎖寫進 `AutoClaude/tests/` 仍然完全免費。這是**已知的、刻意留下的**缺口。
8. ❌ **GLC 在並行寫入下無法跨時點比較**（§1.1 三個時點實測）。同理，`tools/run_root_unittests.py`
   的測試數基線目前有 **三個互不相同的值**：源碼常數 `MIN_TESTS = 845`（我實查 :48）、
   一鏡實跑 discover **916**、另一鏡實跑 **901**（且該鏡遇 rc=1／2 failures / 31 errors，
   根因是並行包 `archive_defect_log` 缺 `_CELL_SPLIT_RE` 的半套接線）。
   **我刻意未重跑全套**（與並行包共用 `tools/tests/` 與 `__pycache__`，已重演三次互踩假紅）。
   ⇒ 任何以測試數為「等價證明」的 gate_proof，**必須在並行包停工後於乾淨樹重取基線**
   （`run_root_unittests.py` 的 `MIN_TESTS` 註解本身就明文規定了這個取值程序）。
   🔴 **R66 訂正**：上述「三個互不相同的值」是 R60 當下的史料快照，**已於 R60/R61 一般日常維護中解決**
   （詳見 §8 交棒表第 6 列：`MIN_TESTS` 已重釘為 **1069**，`ONBOARDING.md` §7 同步，R63 複驗三值一致、
   `tools/sync_onboarding_baselines.py --check` rc=0）。本條逐字保留不改寫（保留「GLC 在並行寫入下無法
   跨時點比較」這個結構性判準本身仍成立，只是舉例用的三個數字已過期）；測試數基線現況**只剩單一權威值**，
   一律以 `tools/run_root_unittests.py` 的 `MIN_TESTS` 現查為準，勿沿用本條所引任何數字。
   🔴 **`DEF-200-259` 落地訂正（座標錨換符號錨）**：本條這句**祈使指示**原以行號為錨，而該行號
   已隨後續編修漂移到別的內容上 ⇒ 照著查會查到不相干的東西。同條上方那句「我實查」是 R60
   當下的史料，行號逐字保留不改；此處改的是**仍在生效的指路牌**，兩者不同軸。依據＝
   `PRD_Amendment_R108_Pacing.md`〔現查碼〕欄與 `PRD_Amendment_R108_BurnDown_Addendum.md`
   同欄逐字要求「行號會漂移，錨是函式名／節號」。
9. ❌ **Copy-on-Evolve 1/30。** `run_tlc`／`init_project`／`run_self_evolution`／`install_post_commit`
   都在版本目錄下，收斂只覆蓋 LATEST；v0.01~v0.29 各留一份不回改（除非走 `ADR-XPLAT-001` §4 的破例流程）。
   R45 的 `component_sanitizer.py` 手法只適用**同語言同 runtime**，對跨語言的 `.sh`/`.ps1` 對子不適用。
10. ❌ **缺陷帳本容量。** 帳本硬閘 `_LEDGER_FAIL_BYTES = 256 * 1024`（我實查 `tools/check_defect_log_crossref.py:403`，
    未開啟帳本本體）；治理鏡實測主檔 248,251 bytes
    ⇒ 餘裕約 13.9KB、DEF 列平均約 1.9KB ⇒ 約 8 列空間，且該檔正被並行包寫入（實測兩次量測值不同）。
    本 ADR 本身**不新增任何帳本列**（禁區三檔全程未碰）；Phase 1/2 各步若逐項登記 DEF 會重新逼近，
    須先歸檔。
    🔴 **R66 訂正**：上述 248,251 bytes 是撰寫當下的快照，本條結構性判準（帳本容量在並行寫入下會
    持續變動、逼近前須先歸檔）本身仍成立，但快照數字已過期（R66 動工前現查主檔已達 261,361 bytes、
    距硬閘僅 783 bytes，經 `python tools/archive_defect_log.py --plan` 確認 9 筆可搬後 `--apply
    --archive-num 36` 歸檔，釋出 33,981 bytes）。比照 §9 段既有紀律：**此後不再登載任何帳本體積
    常數**，容量現況一律以 `python tools/archive_defect_log.py --plan`（或 `check_defect_log_crossref.py`）
    現查為準，勿沿用本行寫死數字。
11. ❌ **「語言數不會少」。** 收斂後 bash／PowerShell／Python 三側各自仍有實作；
    `real_python_candidate` 仍是 4 份、`git_bash_locator` 仍是 3 份。本 ADR 主張的是
    「**需要人工維護的等價宣稱平面**下降」，不是「實作數下降」。若有人以「實作數／檔案數變少了嗎」
    評分，本 ADR 得零分——而我認為交不出那個數字是對的（bootstrap 悖論已定案，§3.2）。
12. ❌ **UEP 不涵蓋單邊落差。** UEP（§4.1）只計 `_EXEMPT_PAIRS` 成對殼；`_SINGLE_SIDED_EXEMPT` 的單邊落差不在 UEP 內，由 `tools/check_script_parity.py` 的 `_UNPINNED_CEILING`／`_TIER34_FLOOR` 棘輪各自計數（現況數字一律現查 `python tools/check_script_parity.py`，本節不登載）。R68-52 於 R213 補記。

---

## 7. 本輪（R60）立即可執行的子集

### 🔴 **空集合。本 ADR 為設計交付，R60 不執行任何遷移。**

這不是保守，是四條**實測**出來的阻礙，逐條有取證：

1. **工作樹是移動靶。** `git status --porcelain | wc -l` = **81**（HEAD `e3a5c53`），
   且護欄層在我量測的 10 分鐘內成長 298 行（§1.1）。三案共 25 個步驟裡，
   凡宣稱「零位元變動故基線不變」者，其驗證程序（例如「`git status --porcelain` 只出現 1 個 `??` 新檔」）
   在本輪**字面上不可能綠**。
2. **閘門底座狀態不明且很可能是紅的。** §6 邊界 8：一鏡實跑 `run_root_unittests.py` 得
   rc=1／2 failures / 31 errors，根因在並行包未提交的半套接線。在這個狀態下沒有任何一步交得出
   「等價」證明——**而「等價證明」正是每一步的驗收條件本身**。
3. **唯一「當場可修的真缺陷」（§2.4 Find-GitBash）在本輪落地會撞治理互鎖。**
   照 repo 慣例修復要在註解標 `DEF-101-NNN`，而 `tools/tests/test_defect_id_reference_integrity.py`
   要求該號必須在帳本家族某列第一欄存在——而帳本（`docs/06_quality/AutoSDD_Defect_Log.md`）
   是本輪硬規則明訂的**禁碰檔**。不標號則缺陷與修復在兩個權威站點都無紀錄，違反取證慣例。
   ⇒ 這一步的正確落點是 R61，不是「趕在收輪前塞進去」。
   > 🔴 **本條已被事件推翻（R60 round 3 訂正，Pkg-E）**：R60 另一個修復包（P10-2）已在**本輪**
   > 完成此修並隨 `796c7a6` 入庫（`git log -- tools/lib/Find-GitBash.ps1` → `796c7a6`；
   > `git show HEAD:tools/lib/Find-GitBash.ps1` 含 `Test-HasSystem32Segment`、行內 `-notmatch`
   > 僅殘留於 comment-based help 的史料敘述）。上述治理互鎖**實際上並未成為阻礙**。
   > 本條逐字保留不改寫——它是本 ADR 撰寫當下的判斷快照，改寫會抹掉「同輪內其他包的進度
   > 使本 ADR 的前提失效」這個教訓本身；訂正以本標記就地指路。
   > **連帶**：§5 Phase 1-A 已標記為「已於 R60 落地、從 Phase 1 移除」，§2.4 已由「活缺陷」降為史料。
4. **本輪三案的安全子集，逐案檢查後都不成立**：A 案的 S1/S2 依賴錯的基線（894）與被攻破的判準（GFC）；
   B 案的 Step 1~3 交出的成果是「一份對重點盲目的收據」（§2.5）；C 案的步驟 0 若不與步驟 1/2 同輪
   落地就是孤兒儀表（該案自己也這麼寫）。

**本輪唯一產出＝本 ADR。** 它的價值不是任何數字下降，而是：
把「什麼算收斂、怎麼證明、哪些明文不准收斂、哪些判準已被實測攻破」寫成下一輪可以照著做的規格，
並且**把三案九鏡花掉的實測結論全部保存下來，讓 R61 不必重跑一遍**。

---

## 8. 未解決與交棒（具名承接，非「下一輪某人」）

🔴 **R67 新增的三條表頭規則**（源於本表自身被實測出的三種死信形態；違反即該列視為未指派）：

1. **承接者欄禁用 `R<N>+`**，只准「**具名輪次**」或「**未指派**」二選一。`R<N>+` 是開放下界，
   永遠有一個「之後」可以指，於是它從不到期——item 7／8 的承接者自 R60 寫下後**六輪零異動**，
   而同期本表其他列（item 4／12）都有過改派或結案紀錄，可見不是沒人看表，是這個寫法接不住追蹤。
   （公允記載：`R<N>+` 並非結構上不可能結案——item 12 曾寫 `R64+` 並於下一輪交付；
   但那是承接者主動認領，不是本表把它逼出來的，**不能當成這個寫法可用的證據**。）
   🔴 **R67r2 精確化（ARCH-R67-01）——本規則原文只說「禁用 `R<N>+`」，射程與文法都不夠機械化，
   同輪就被自己違反了。** 訂正三點：
   - **(1a) 合法文法只有兩種，逐字定義**：①具名輪次＝`R` + 十進位數字，且**其後不得緊接 `+`／`＋`／
     「以後」／「之後」／「起」**（即 `R67` 合法、`R67+` 與「R67 以後」皆不合法）；
     ②字面「**未指派**」四字。其餘一律不合法，含「下一輪」「後續輪次」「某一輪」等散文式指派
     （它們與 `R<N>+` 是同一個病：沒有一個時點會讓它到期）。
     例外：**具名角色**（如「下一個 macOS 真機輪」）合法，條件是該角色的成立與否**可機械查**
     （如 `uname -s`）——item 13 即為此形態。
   - **(1b) 射程不限本表**：本文法適用於**本 repo 所有「指名承接／退場／解除輪次」的治理欄位**，
     含程式碼側的登記表（例：`tools/check_script_parity.py` 內豁免項的「退場：」欄）。
     理由是 Rule 7——同一個概念若在兩個載體採互相矛盾的文法，被強制的那一個又放行被禁止的形態，
     規則等於不存在。**R67 即在此犯規**：同輪寫入的 `退場：R68+` 被該檔的 `_UNPINNED_EXIT_RE`
     明確放行，而那是本表唯一真的有機械承接者的欄位。
   - **(1c) 機械承接者現況（🔴 R67 round 3 更新——原文兩半皆已成假話，逐字保全：
     「本表側＝§9.1 SC-2（**目前無可執行消費者**，承接者見 §9.1 末段）；程式碼側＝
     `_UNPINNED_EXIT_RE`（**已存在但文法過寬**，須收緊…並補 bug-injection 測試）」）**：
     本表側＝§9.1 SC-2，已由 `tools/tests/test_adr_xplat001_c1c2_lock.py::TestSection91*` 承接
     （真實文件現跑 ＋ 單點注入紅綠自證，經 `tools/run_root_unittests.py` 進 pre-push root-infra leg）；
     程式碼側＝`tools/check_script_parity.py::_UNPINNED_EXIT_RE` 已收緊為「`R` + 數字且其後
     不得緊接 `+`／`＋`」，bug-injection 測試亦已補上（`tools/tests/test_check_script_parity.py::
     TestR67UnpinnedExitObligation` 對半形與全形兩種開放下界各驗一次必紅，另有活體登記表現況鎖）。
     同型機制在缺陷帳本側已落地可照抄：`tools/check_defect_log_crossref.py::orphan_backlog_problems()`
     （硬規則②，含「歷史列逐字保全 ⇒ 閘門不得永紅」的出口設計）。
2. **「需 signoff」必須指名一個真實檔案容器**，否則等同硬規則③ 第一點禁止的「記入某某帳本
   而該帳本不是真實檔案路徑」。本 ADR 的容器＝下方 **§8.1 signoff 記錄**（同檔，永遠找得到）。
3. **完成判準欄禁止寫死量測常數**，一律寫「現查指令」。理由見 §4.3／§9 既有紀律，
   以及 item 7 的實例：它寫死的基線在它自己指名的 commit 上**複現不出來**（見該列 R67 訂正）。

| # | 未解決項 | 依據 | 承接者（具名） | 完成判準（可機械查） |
|---|---------|------|--------------|--------------------|
| ~~1~~ | ~~**`Find-GitBash.ps1` 分隔符不敏感缺陷未修**~~ ✅ **已於 R60 結案**（`796c7a6`，P10-2）。改為逐段比對 `Test-HasSystem32Segment`，非本表原開的 regex 藥方 | §2.4（已降為史料） | ~~R61~~ **R60 已交付** | 已達成：Pkg-E 於 HEAD `796c7a6` 原生 PS 5.1 重驗，三種分隔符形態 ＋ 真實在位的 WSL bash 皆回 `(none)`；SD round 3 另以「把舊行內 regex 注回沙箱複本」證明該鎖會精準轉紅 |
| ~~2~~ | ~~**字面 parity 鎖仍被當成機械釘選**~~ ✅ **已於 R60 結案**。`TestSystem32VerdictParity` 行為表 parity 鎖已落地（真起 PowerShell 執行，非比對原始碼字面） | §2.4／§3.2 | ~~R61~~ **R60 已交付** | 已達成：System32 段改為行為表驅動（7 筆逐筆兩側同判）；Sysnative 已進 `_SEGMENT_CASES` 常駐表並明文標「已知殘餘盲區、非已驗證安全」 |
| ~~3~~ | ~~**`install_git_hooks`／`install-hooks` 兩對零守門**（掛在決策豁免，無機制阻止長回業務邏輯）~~ ✅ **已於 R61 結案**：兩對遷入 `_THINNESS_ENROLLED`＋hash 釘選，`DEF-101-614` fixed | §2.3 | ~~R61~~ **R61 已交付** | 已達成：UEP 8 → **6**；交叉鎖行變「**7 對／14 支**」（`python tools/check_script_parity.py` 2026-07-30 工作樹實測，rc=0） |
| ~~4~~ | ~~**UEP／AC 尚未印出、未閘門化**（本 ADR 的判準目前只能手跑一支 scratchpad 腳本）~~ —— 🟡 **R61 部分結案**：新增 `--print-collapse` 印出 UEP/AC/六張登記表長度，**尚未棘輪化**（棘輪本身需先完成 1-C 全量 tier 分類才有 tier/reason 可棘輪）；🔴 **R62 複評後維持延後**（理由見 §5 Phase 1-C 列，非重新論證、是產能排序判斷——本輪優先投入訂正 Phase 2-E 過期宣稱＋補齊 windows_smoke_local.ps1 驗證缺口＋全專案複掃）。✅ **R63：tier/reason 逐對印出已完成**（1-C 全量 (a)(b)(d) 落地，見 §5 Phase 1-C 列 R63 段）；**棘輪化本身仍未落地**（tier/reason 資料現已齊備，但「不得調降」的棘輪判準需另立測試，比照 `TestShrinkOnlyRatchet` 形狀——本輪判斷這是獨立的下一步，非本項「印出」的必要條件，故本項就「印出」語意判定已完成，棘輪化改列新的未指派項，見下方新增列） | §4 | ~~R63~~ **R63 已交付（印出部分）** | `python tools/check_script_parity.py --print-collapse` 輸出含 `UEP=` 與 `AC=`（**R61 已達成**）；tier/reason 逐對印出（**R63 已達成**：見 §5 Phase 1-C 列 R63 實測⑥）；棘輪化（照 `TestShrinkOnlyRatchet` 形狀）**仍未落地**，改列 §8 新增項（未指派，R64+） |
| ~~5~~ | ~~**`check_wrapper_thinness._normalize` 的 BOM 缺陷**（宣稱剝整行註解，對每支 `.ps1` 的第 1 行失效；而該文字就是 hash 釘選的輸入）~~ ✅ **已於 R60 round 3 結案**（`796c7a6`，P10-1；非 R61／R62——本表原誤留為 R62 待辦，R62 訂正） | §2.5 | ~~R62~~ **R60 已交付** | 已達成：`utf-8-sig` ＋ 5 支 `.ps1` hash 已重釘 ＋ `TestBomIsNotContent` 五項回歸鎖已存在（`tools/tests/test_check_wrapper_thinness.py:382-504`）；R62 複驗 `python tools/check_wrapper_thinness.py` rc=0、BOM 相關測試 5 passed，見 `docs/06_quality/CrossPlatform_R62_Architect_Evidence.md` |
| ~~6~~ | ~~**測試數基線三值不一致**（源碼 845／一鏡 916／另一鏡 901），所有以測試數為等價證明的 gate_proof 都算在不確定的基準上~~ ✅ **已於 R60/R61 一般日常維護中意外解決**（非本表原排定的「R61 動工第一件事」專項處理——`tools/run_root_unittests.py:48` 的 `MIN_TESTS` 已重釘為 **1069**，`ONBOARDING.md` §7 表①同步為「**1069 tests OK**」；R63 親跑複驗：`python tools/run_root_unittests.py` 實測 **1087** 個測試〔本輪新增 12 支 tier 分類 bug-injection 測試，1075+12=1087〕≥ 1069，`OK (skipped=10)`，rc=0；`python tools/sync_onboarding_baselines.py --check` 亦 rc=0（`{'tests': 1069}`）——三值不一致的病灶本身已不存在，現況只剩單一權威值，本表原「R61 待辦」是過期宣稱，R63 訂正） | §6 邊界 8 | ~~R61~~ **R60/R61 日常維護（R63 訂正紀錄）** | 已達成：`MIN_TESTS`／`ONBOARDING.md` §7／實測值三者一致，`tools/sync_onboarding_baselines.py --check` rc=0（R63 複驗逐字如上） |
| 7 | **護欄層 LOC 預算未設計**（根層 `tools/**/*.py` 與 `AutoClaude/tests` 兩棵樹皆零預算）——這是 Architect 批評的「速率」問題的唯一結構性解，本 ADR 只給了具名要求，沒有落地。🔴 **R67 兩項訂正**：(a) 本列原寫死的兩組基線常數中，`tools/**/*.py` 那組**在它自己指名的落地 commit `796c7a6` 上複現不出來**——檔數對得上、行數差逾一千行（我以 `git cat-file` 自物件重建，不受工作樹污染；同一把量尺對 `tools/tests/` 重建的值與 §4.3 記載的 Pkg-E 實測值逐字吻合 ⇒ 量尺沒壞，是被引用的那個數字錯了）。這正是 §1.1／§4.3 診斷過的「同一集合、行數多個值」在本表上的重演，故依 R67 表頭規則 3 一律改為現查指令。(b) 本列原隱含的因果（「零預算 ⇒ 會膨脹」）**R67 實測不成立**：同期 `AutoClaude/tools`／`AutoClaude/tests` 兩棵同樣零預算的樹幾乎持平，成長集中在當輪工作面 ⇒ 相關性來自**工作面**而非預算有無，本項的正當性應建立在「新增護欄無成本訊號」而不是「零預算導致膨脹」。🔴 **R67r2 追加 (c)：上句訂正的正當性已取得第一筆實證**——R67 本輪 `tools/tests/` 檔數零新增而**行數顯著成長**（🔴 R67 round 4：此處原寫死一個成長率常數，用 §4.3.1 自己列的指令現查已不複現——依表頭規則 3 改為指向該節 Δ 行，取值請照該節指令對兩側各跑一次相減，本表不登載），同輪 ΔUEP＝0、ΔAC＝0（三元組與 provenance 見 §4.3.1），而**至收輪前無任何機械物提及該成長**，是四方複審用人眼算出來的。這正是「新增護欄無成本訊號」的定義性案例，故本項的降維選項（只量不判的報表）**優先序上調**：它零 signoff 需求、可繞開已卡六輪的政策阻塞。⚠️ 依 §4.3 既有裁決，**不得**趁機重辯 GLC 硬上限（兩種上限已各以一組實測否決，論證仍成立） | §4.3／§4.3.1／Phase 2-F | **未指派**（前置＝ **PM signoff**：成長係數與 WARN 帶是政策判斷）。前置持有人＝PM／使用者；回執一律落 **§8.1**。R67 依硬規則③ 第三點由 `R62+` 改列未指派 —— 六輪零回執，拿不出回執即視為未指派 | (i) `tools/.loc_baseline` 由程式**當場量測寫入**（現查：`ls -la tools/.loc_baseline`；R67 現查為不存在，`rc=1` ⇒ 零落地，非部分落地）；(ii) 量測面含 `_` 前綴，取值指令＝下方 §8.2 M-1；(iii) `AutoClaude/tests` 的劃界寫成明文；(iv) §5 Phase 2-F 六項具名要求逐條可查。**降維選項（R67 建議，可繞開 signoff 阻塞）**：signoff 只卡「政策」（門檻／成長係數），不卡「量測」——先落**只量不判**的報表（rc 僅在量測面髒或 baseline 檔缺失時非 0），政策留白，即可零 signoff 需求解除本列的一半 |
| 8 | **`ci-gate.ps1` fallback 刪除的政策未拍板**，且「刪它低風險」目前仍是讀碼推論（R60~R66 那台機器有 Git Bash，造不出鑑別力；R67 為 macOS 輪，同樣造不出——本項需要的是一台**無 Git Bash 的 Windows**，見 §6 邊界 1 的「已實測不涵蓋」欄） | Phase 2-B | **未指派**（前置＝**使用者／PM signoff**）。前置持有人＝PM／使用者；回執一律落 **§8.1**。R67 依硬規則③ 第三點由 `R62+` 改列未指派 | signoff 記錄（**§8.1**）＋ `ONBOARDING.md` §6 那格 fallback 散文同步刪除 ＋ DEF-101-512 補丁退場 |
| 9 | **CI workflow 層完全在本 ADR 射程外**（兩支 compat-ci 的合計行數、重複率與 alert job 重複度見 §6 邊界 6；行數現查指令＝下方 §8.2 M-2） | §6 邊界 6 | **未指派**（需新機制：pyyaml workflow parity）。🔴 **R67r2 訂正（ARCH-R67-04）**：R67 版本欄曾以雲端 CI 的當時狀態作為排序論據，該狀態在 24 小時內翻轉 ⇒ 依 §6 邊界 1（R67r2 段）確立的原則，**外部環境可用性是輪次屬性，一律登記在 §6 邊界 1 的逐輪覆蓋表，不得寫進本表**（原文逐字保全於 §8.3，機械強制見 §9.1 SC-5）。本項的承接論證只剩一條、與環境無關：**需新機制**，且該機制的斷言本來就該在本機跑 | 🔴 **R67 訂正射程**：本列原隱含「這一層零守門」，實測**不成立**——`tools/tests/test_workflow_permission_concurrency_lock.py` 已逐一具名釘選兩支 compat-ci 的全部 job（單邊**刪除** job 會轉紅），`tools/tests/test_gha_action_versions.py::TestWindowsCiHeaderSnapshotLock` 另蓋住 Windows 側逐 job shell 分佈快照（單邊**新增**會轉紅）。**殘餘缺口收斂為單一方向**：macOS 側**單邊新增** job 目前零訊號。故完成判準降為：讓 mac 側單邊新增 job 也產生訊號（最小手法＝job 名集合去平台前綴後對稱斷言＋具名豁免表＋豁免項 stale 自檢），並接進 pre-push；**不做** step 級對稱與 paths glob 正規化（§6 邊界 6 的實測顯示 step 層重複多為合理平台差異，強行對稱會製造大量豁免項） |
| 10 | **Copy-on-Evolve 1/30 對跨語言對子無解**（R45 的共享層手法只適用同語言同 runtime） | §6 邊界 9 | **未指派**（政策層，掛 `DEF-101-392`／`DEF-101-401`，本 ADR 不取代那筆決策） | 依 `ADR-XPLAT-001` §5 的核准層級處理 |
| 11 | **`Find-GitBash` 判定單源化（SDS 1 → 0）評估後 NO-GO，阻塞於 `ci-gate.ps1` 的 python 可用性** —— 生產側仍是兩份實作（PS 一份、Python 一份），現由行為表 parity 鎖看著而非物理消滅 | Phase 1-D／§4.5 | **封存中**；解除前置＝ **Phase 2-B**（🔴 使用者／PM signoff） | 解除判準（三者全成立才可重議）：① `ci-gate.ps1` 第 22 行的 Find-GitBash 呼叫落在 python 守門之後（即 2-B 已落地）；② 逐條回應 Phase 1-D 決策紀錄列的三條架構反對理由；③ 依 §4.5 rule 2 列出新增的行程邊界失敗模式並論證淨值為正 |
| ~~12~~ | ~~**UEP 棘輪化尚未落地**（R63 新增項，從舊項 4 拆分）：tier/reason 資料已齊備（R63），但無機械鎖阻止未來把某筆 tier3/4 悄悄改回 unpinned 或刪減硬理由關鍵詞——目前只有「當下合法」的驗證，沒有「不得退步」的棘輪~~ ✅ **已於 R64 結案**：`tools/check_script_parity.py` 新增 `_extract_tier_map_from_source()`（AST 解析上一版 `_EXEMPT_PAIRS`／`_SINGLE_SIDED_EXEMPT` 的 tier 值，含 `ast.AnnAssign` 形態）＋ `tier_ratchet_problems()`＋ `_check_tier_ratchet()`（已隨 `main()` 執行，非孤兒函式）；照抄 `TestShrinkOnlyRatchet` 五件套形狀，落地為 `tools/tests/test_check_script_parity.py::TestR64TierShrinkOnlyRatchet`（8 支測試，未新開檔案——比照 `TestGuardFileCountShrinkOnlyRatchet` 的既有慣例擴進本檔，避免觸發 `DEF-101-561③` 的護欄層檔數棘輪） | §4.4 | ~~R64+~~ **R64 已交付** | 已達成：`python tools/check_script_parity.py` 工作樹實測 rc=0（含新增的「✅ tier 棘輪：與 HEAD 版本比對，零降級」一行）；`python -m unittest tools.tests.test_check_script_parity -v` 58 個測試全數 `ok`（含新 10 支：正控自比自零違規、tier3/4→其他 tier 降級偵測、tier1/2→unpinned 降級偵測、升級/不變放行、整筆移出登記表視為收斂放行、字典改名不得靜默放行、對 HEAD 真棘輪、production 呼叫路徑已接線）；`python -m unittest tools.tests.test_adr_xplat001_c1c2_lock.TestGuardFileCountShrinkOnlyRatchet -v` 6 個測試全數 `ok`（確認未觸發檔數棘輪） |
| 13 | **Phase 3 第 1 列（`report_heartbeat()` 收斂）從未進過本表**（R67 新增項）。它是全盤點唯一「收斂後護欄行數會下降」的標的，卻因 §5 Phase 3 被標「不排期」而連承接欄位都不存在——**連「未指派」都沒有**，是本表覆蓋面自身的缺口，不是某一列寫錯 | §5 Phase 3 第 1 列 | **未指派**（依 R67 表頭規則 1，具體承接＝**下一個 macOS 真機輪**；本輪不寫 `R<N>+`）。前置①② 已於 R67 取得，剩 ③ 修後對照 | 見 §5 Phase 3 第 1 列的 ①~④；其中 ③（修後 `--status` 與修前逐點等價）是唯一剩餘缺口。⚠️ 驗收時 P3-V2 必須在 **Darwin** 上執行才有效——非 Darwin 平台上該鎖整支 skip，「全綠」是空轉不是通過；【R213 補記】R213（macOS 真機輪）已觸發；本輪裁決不做（選配收斂，§5 Phase 3 標不排期；R68-23／R68-54 closed-by-decision@R213） |
| 14 | **本表與 §5 各 Phase 表之間沒有機械對應**（R67 新增項）。item 13 之所以能存在六輪而無人察覺，根因是「Phase 表有的項目，本表不一定有對應列」這件事零訊號；同理本表的 `R<N>+`／無容器 signoff 也是靠人眼才發現的 | 硬規則②③／R67 表頭三規則 | 🟡 **R67 已交付 (a)(b)(e)(f) 的機械承接**（round 3；宿主＝`tools/tests/test_adr_xplat001_c1c2_lock.py::TestSection91*`）；殘餘 **(c)(d) ＝ 未指派**（可由任一輪的收尾包認領；成本估計低，屬純掃描器，但需**跨區段解析**而非單行字面比對，與已交付那四條不同型） | 最小可行：一支掃描器讀本檔，斷言 (a) §8 承接者欄不得出現 `**R<N>+**` 形態、(b) 完成判準欄不得出現千分位數字常數、(c) §5 各 Phase 表內每個標「deferred／未排期」的動作在 §8 都有對應列。R67 已把 (a)(b) 寫成可直接搬進測試的現查指令，見 §9.1 SC-2／SC-3。🔴 **R67r2 擴充判準（三筆複審 finding 各對應一條）**：(d) **內部交叉引用必須解析得到**——本檔對 `§<數字>`／`Phase <代號>`／`item <數字>` 的引用，其標的必須實際存在（純字串比對即可，不需語意）；ARCH-R67-05(a) 即為此類漏網（§4.3 指向 Phase 2-E 而實際列在 2-F，近千行重寫後仍倖存，因為當時各條不變式全是「字面壞形態」比對，對「指涉一致性」零覆蓋）。(e) **§8 表內不得登載外部環境狀態**（見 §9.1 SC-5，ARCH-R67-04）。(f) **本節與 §9.1 的自述條數不得寫死**——§9.1 已於 R67r2 改為不寫條數，若未來回寫，斷言「敘述條數 == 程式碼區塊內 `# SC-` 註解數」（QA-R67-02）。⚠️ 本項自 R67 起即為「**修死信的手段本身是死信**」的樣本，原文逐字為「SC-1~SC-4 經 SA-R67-03 實測全 repo 零可執行消費者，R67r2 新增的 SC-5 同樣未接線，故本項的完成判準**不是**把規格寫得更清楚，而是**接上機械消費者**」。🔴 **R67 round 3 訂正：該句已成假話**——§9.1 各條全數落成 `tools/tests/test_adr_xplat001_c1c2_lock.py::TestSection91*`（真實文件現跑 ＋ 逐條單點注入紅綠自證且零串音 ＋ `# SC-N` 宣告集合雙向綁定），經 `tools/run_root_unittests.py` 進 pre-push root-infra leg，注入違規形態即 rc=1 ⇒ 本項的 **(a) 由 SC-2、(b) 由 SC-3、(e) 由 SC-5、(f) 由 SC-6** 機械承接，(1b) 所指的程式碼側 `_UNPINNED_EXIT_RE` 亦已收緊並補上注入測試（見上方 (1c)）。**本列維持開啟的理由收斂為單一方向**：(c)（§5 各 Phase 表的 deferred 項在本表都有對應列）與 (d)（內部 `§<數字>`／`Phase <代號>`／`item <數字>` 引用必須解析得到）**仍零機械承接**——兩者都要跨區段建索引再比對，不是單行字面樣式，故不在 §9.1 各條的射程內；請勿因「§9.1 已接線」誤判本列已結案 |
| 15 | **護欄層重釘的「淨額只准往下」義務尚未兌現**（R84 新增項，承接 ARCH-01 款(11)）：`_GUARD_LINES_REPIN_LOG` 歷來每一列都是上升、零列下降（逐輪淨額現查 `repin_round_nets()`，本表不登載數值），故 R84 落地的判準採「每輪淨額上限 ＋ 連續上升輪數上限」而非配對制——代價是**延後**而不是**封死**。🔴 本輪（R84）九包並行、每包都在補判準，收尾那次重釘必然是正淨額 ⇒ **R84 是加法輪**，義務因此順延而非兌現；本列的存在就是為了讓那個順延**有一個會到期的時點**，而不是像 item 7／8 那樣靠散文交棒 | §4.3.1／`tools/tests/test_adr_xplat001_c1c2_lock.py` 的 ARCH-01 款(10)(11) | **R86**（依表頭規則 1 的具名輪次；連續上升的輪數上限＝`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS`，該常數與生效點 `_REPIN_ROUND_CAP_SINCE` 皆現查，本表不寫死其值） | `repin_round_nets()` 對承接輪算出的淨額 ≤ 0，且 `repin_growth_problems(_GUARD_LINES_REPIN_LOG)` 回空 list；現查＝`python -m unittest tools.tests.test_adr_xplat001_c1c2_lock.TestGuardLayerRatchet`（該類的 `test_the_real_repin_log_stays_inside_the_cost_envelope` 是綠側控制組、`test_a_third_consecutive_rising_round_is_red` 是注入紅側）。⚠️ 判準刻意不追溯到生效點之前——歷史列受款(7) 的 append-only 指紋保護，補不回來 🔴 **由 ADR-XPLAT-019 取代**（2026-12-30）：行數帳與重釘整組退役 |

### 8.1 signoff 記錄（R67 新增：`需 signoff` 的唯一容器）

依 R67 表頭規則 2，本表任何「需 PM／使用者 signoff」的前置，其回執**一律登記在本小節**，
禁止再寫無容器的「需 PM signoff」。空表本身即為證據——它證明的是「至今零回執」，
而不是「找不到地方登記」（後者正是硬規則③ 第一點禁止的死信形態）。

| 日期 | 對應 §8 項次 | 決策 | 決策者 | 佐證（commit／檔案路徑） |
|------|-------------|------|--------|----------------------|
| （尚無回執。R67 建立本容器時 item 7／8 皆自 R60 起零回執，共六輪） | — | — | — | — |

🔴 **R84 現查（本表仍為空，逐字據實記載）**：R83 交棒書把「§8.1 現查是否仍為空」列為 M1 達標的前提之一，
R84 於收斂窗口實查本小節——**回執列數仍為 0**，item 7（護欄層 LOC 預算的成長係數與 WARN 帶）與
item 8（`ci-gate.ps1` fallback 刪除政策）**均未拍板**。⚠️ 這一句是**觀測結果**，不是拍板：
本輪沒有向 PM／使用者取得任何一筆 signoff，任何人不得把本段讀成「已核可」或「已放行」。
本段刻意寫在表外而不新增表列——本小節是回執容器，把「沒有回執」寫成一列回執，
正是本容器上方那句「空表本身即為證據」要防的死信形態。
⇒ 兩項的正確承接不變：依表頭規則 1 維持「未指派」，並優先走 item 7 已載明的**降維選項**
（只量不判的報表，零 signoff 需求），那條路不需要拍板即可解除該列的一半。

### 8.2 本表引用的量測指令（R67 新增：取代寫死常數）

依 R67 表頭規則 3，本表**不再登載量測常數**；下列指令在 macOS zsh／bash 3.2 與 Windows Git Bash
皆可跑（R67 於 macOS 兩種 shell 實跑確認），一律以 `git ls-files` 取值以避開工作樹髒污與 glob 方言差異：

```
# M-1 護欄層行數（item 7）。git pathspec 的 * 跨 / 遞迴，含 _ 前綴檔
git ls-files -- 'tools/*.py' | wc -l                       # 檔數
git ls-files -z -- 'tools/*.py' | xargs -0 wc -l | tail -1  # 行數
git ls-files -- 'AutoClaude/tests/*.py' | wc -l             # 對照樹（明文不納管，§6 邊界 7）

# M-2 CI workflow 層行數（item 9）
wc -l .github/workflows/macos-compat-ci.yml .github/workflows/windows-compat-ci.yml | tail -1

# M-3 要複現「本表某個歷史常數在其指名 commit 上是多少」時，用 git 物件重建、不要用工作樹
git ls-tree -r --name-only <commit> tools/ | grep '\.py$' | wc -l
```

### 8.3 被移出本表的環境狀態論證（R67r2 新增：ARCH-R67-04 的逐字保全）

依 §6 邊界 1（R67r2 段）與 §9.1 SC-5，**外部環境可用性不得寫進 §8 交棒表**。
item 9 於 R67 寫入、R67r2 移出的那段論證，逐字保全於此（本小節是散文而非表格，
故豁免標記只放行標記所在的那一行，不會像單行巨欄那樣整格放行——§9.1 邊界 (b)）：

> 「🔴 **R67 刪除本欄原本的第二個理由**（「DEF-101-081 帳單停擺期間無 CI 回饋通道，
> 改完無法實跑驗證」）——該理由**因果反了**：正因為雲端停擺，本機才是唯一活體通道；
> 「改完無法實跑」說的是無法在雲端驗，而這個斷言本來就該在本機跑。
> 停擺是**加強**本項的理由，不是延後它的理由」

🔴 **上段刻意不掛任何豁免標記（R67 round 4 訂正，SA2-R67-02）**：R67r2 曾在該引文行尾掛
`env-transient-ok:`，形態抄自 `zsh-glob-ok:`／`stale-premise-ok:`——但那兩枚是 SC-1／SC-4
**真的會讀**的同行豁免，而 SC-5 走的 `_section8_hits()` 簽章裡根本沒有 waiver 參數
⇒ 那枚標記**全庫零程式消費者**，與 `DEF-101-688`（pre-push 指名一支從未存在的測試檔）同型，
只是死的不是檔名而是豁免標記。危害具體：下一個編輯者看到旁邊兩枚都有牙，會合理推定它也有，
於是把環境狀態句放回交棒表並掛上它，換來一次**無豁免可用**的硬紅。
**正解不是替它接線，是承認它不必要**——本小節位於 §8.3，而 SC-2／SC-3／SC-5 的射程一律止於
`### 8.1`（見 §9.1 邊界 (d-1)），本小節本來就在射程外，逐字保全原句不會轉紅。
機械面另補一道，且刻意走與其餘各條**同一條路**（進 §9.1 宣告集合、有單點注入、驗零串音）
而不是藏在某支測試裡：**SC-8**——兩份 ADR 內出現的每一枚 `<!-- <名稱>-ok: -->` 標記，都必須
在 `tools/tests/test_adr_xplat001_c1c2_lock.py` 找得到消費它的判準，否則轉紅；它的注入形態
逐字就是上面那枚 `env-transient-ok:`。⚠️ 該條只驗「文件端不得多」這一向，反向的「程式端有
常數而文件零使用」屬未使用而非死信，判它紅會製造誤報（見 §9.1 該條說明）。

**R67r2 的裁決（分兩層，勿混為一談）**：

1. **R67 那段論證的「因果」部分仍然成立**——「改完無法在雲端實跑」確實不構成延後理由，
   因為該斷言本來就該在本機跑。這一半**不推翻**。
2. **但它把一個外部環境的當時狀態寫成了穩定前提，並據以重寫排序論證**——而該狀態在文字寫下後
   24 小時內翻轉（月份翻轉、額度重置，2026-08-01 排程 workflow 全數恢復成功且有真實執行時長）。
   這與本 ADR 同輪在 §6 邊界 1 建立的原則**同型矛盾**：平台缺席是輪次屬性，環境可用性同理。
   ⇒ 保留 (1) 的因果結論、刪除 (2) 的環境前提，環境狀態改登 §6 邊界 1 的逐輪覆蓋表。

**推廣（本小節的通則，不只適用 item 9）**：本表任何一列若需引用外部環境（雲端 CI、外部服務、
授權額度、他人 signoff 的到位與否）的**當時狀態**，一律：①狀態本身登記在 §6 邊界 1 該輪那一列；
②本表只留與環境無關的承接論證；③要引用就寫**現查指令**，不寫狀態。

---

## 9. 落地自檢（本 ADR 自己的取證）

```
$ python tools/check_ntfs_paths.py > /tmp/ntfs.txt 2>&1; echo REAL_RC=$?
（結果見本 ADR 落地時的 commit 訊息／複審回報；本節不寫死該值以免成為第二個 stale 站點）
$ python - (bytes 層檢查本檔)
CRLF count = 0        # 必為 0：.gitattributes 宣告 * text=auto eol=lf
BOM = False
```

### 9.1 常設自檢（R67 新增／R67r2 擴充：本 ADR 自己的可轉紅不變式）

本節登記本檔（與姊妹檔 `ADR-XPLAT-001`）的常設不變式，**外加規格本體住在他檔、但共用同一組
機械承接者的條目**（現況＝ SC-7，本體在 `docs/06_quality/CrossPlatform_Scan_Dimensions.md`
〈常設自檢〉；R67 round 4 補上宣告，見該條說明）。它們是 §8 item 14 那支尚未落地的
掃描器的**現成規格**——搬進測試時逐字照抄即可，不需重新設計判準。
每一條皆已於 macOS `zsh -f` 與系統 `bash 3.2.57` 兩側實跑；`rc` 語意一律是
**rc=1（零輸出）＝通過**、**rc=0（有輸出）＝違規並印出違規行**（`grep` 的自然語意，不需額外包裝）。

🔴 **本節刻意不寫死條數**（R67r2；SD-R67-04／QA-R67-02／ARCH-R67-05(b) 三方同時命中）：
R67 版標題與首段寫「三條」而實際交付四條，同檔狀態欄又寫「四條」。一份自稱
「搬進測試時逐字照抄即可」的規格把自己的條目數寫錯，會讓照著標題辦事的人少搬一條，
而少搬哪一條無從判定。**這與同輪 §8 表頭規則 3（完成判準欄禁止寫死量測常數）是同一種病**
——寫死的數字必過期，而條目數正是可由程式現查的數字（`grep -c '^# SC-'`）。
要取條數一律現查；本節此後只寫「下列各條」。

**每條的規格三件套（照抄時逐欄對應）**：`標的`＝掃哪些檔；`判準`＝什麼算違規；
`預期`＝通過時的 rc 與輸出。

```
ADR2=docs/04_planning/ADR/ADR-XPLAT-002-platform-surface-reduction.md
ADR1=docs/04_planning/ADR/ADR-XPLAT-001-copy-on-evolve-frozen-baseline-backport.md

# SC-1  標的：$ADR2 $ADR1（逐行）
#       判準：出現未加引號的 --include=<glob> 即違規（zsh nomatch，DEF-101-479／507／508 同族）；
#             逐字引述壞形態以說明缺陷的行必須在**同一行**掛 `zsh-glob-ok:` 豁免並寫理由，
#             沿用 tools/tests/test_extras_quoting_zsh_safety.py 既有的語言中立豁免慣例。
#       預期：rc=1、零輸出
grep -n -e '--include=\*' "$ADR2" "$ADR1" | grep -v 'zsh-glob-ok:'

# SC-2  標的：$ADR2 的 §8 **交棒表本體**（`## 8.` 起至 `### 8.1` 止；R67 round 4 由「§8 全區」
#             收窄，理由見下方邊界 (d)——規則 1 管的就是表內的承接者欄，而 8.1~8.3 子節是
#             signoff 容器／量測指令／逐字保全散文區，把它們掃進來只會讓保全體例永紅）
#       判準：出現 `**R<數字>+**` 這種永不到期的開放下界即違規（§8 表頭規則 1）。
#             只抓**粗體**形態：`~~R64+~~`（純刪除線、未加粗）確實逃逸，但
#             `~~**R62+**~~`（刪除線包住粗體）**仍會命中**——刪除線不是豁免（R67 round 4
#             以注入實測證偽了 R67r2 版「刪除線屬史料、不在射程內」那句自述）。要逐字保全
#             含粗體開放下界的原文，出口是把它移進 §8.3 散文區。
#       預期：rc=1、零輸出
awk '/^## 8\./,/^### 8\.1/' "$ADR2" | grep -nE '\*\*R[0-9]+\+\*\*'

# SC-3  標的：$ADR2 的 §8 **交棒表本體**（界線與理由同 SC-2）
#       判準：出現千分位量測常數即違規（§8 表頭規則 3；取值一律走 §8.2 M-1~M-3）。
#       預期：rc=1、零輸出
awk '/^## 8\./,/^### 8\.1/' "$ADR2" | grep -nE '[0-9]{1,3},[0-9]{3}'

# SC-4  標的：$ADR2 $ADR1（逐行）
#       判準：把「當下這台機器是什麼平台」寫成本 ADR 的常數即違規（§6 邊界 1 的病灶本身）。
#             訂正段必須逐字引述被推翻的原句才能讓讀者辨認版本，故提供 `stale-premise-ok:`
#             豁免（形狀比照 SC-1，理由必須寫在標記後面，且**必須與違規 token 同一行**）。
#       預期：rc=1、零輸出
#       🔴 R67r2 擴充動詞列舉（ARCH-R67-02）：R67 版只認 `本機(是|沒有|為)`，與 §5 Phase 2-B
#          那句「本機**有** Git Bash」只差一個動詞就漏抓，導致該處活的平台前提存活整輪。
grep -nE '本機(是|有|沒有|沒|為|只有|上有)' "$ADR2" "$ADR1" | grep -v 'stale-premise-ok:'

# SC-5  標的：$ADR2 的 §8 **交棒表本體**（`## 8.` 起至 `### 8.1` 止，刻意不含 8.1~8.3 子節）
#       判準：表內出現外部環境當時狀態的字樣即違規（ARCH-R67-04；§8.3 已立通則）。
#             環境狀態一律登記在 §6 邊界 1 的逐輪覆蓋表，表內只留與環境無關的承接論證。
#             逐字保全的歷史原句一律移入 §8.3 散文區（那裡的豁免標記只放行單行，
#             不像單行巨欄那樣整格放行——見下方邊界 (b)）。
#       預期：rc=1、零輸出
awk '/^## 8\./,/^### 8\.1/' "$ADR2" | grep -nE '停擺|帳單|帳務|額度'

# SC-6  標的：$ADR2（逐行）
#       判準：本節（或任何一處）把 §9.1 的**條數**寫死即違規（QA-R67-02）。
#             理由與 §8 表頭規則 3 同源：寫死的數字必過期，而條數正是可現查的數字
#             （`grep -c '^# SC-'`）。R67 版即在標題寫「三條」而實際交付四條。
#       預期：rc=1、零輸出
grep -nE '(三|四|五|六)條.{0,12}(不變式|可轉紅)|(不變式|可轉紅).{0,12}(三|四|五|六)條' "$ADR2"

# SC-7  標的：缺陷帳本家族 `docs/06_quality/AutoSDD_Defect_Log*.md` ＋ 維度表
#             `docs/06_quality/CrossPlatform_Scan_Dimensions.md`
#       判準：帳本「發現情境」欄用過的每個單字母 `Scan-<X>` 代號，都必須在維度表有定義列
#             （SSOT 覆蓋；SA-R67-04＝Scan-M 產出缺陷卻在維度表零定義）。
#       規格本體＝`CrossPlatform_Scan_Dimensions.md`〈常設自檢〉那一節，**本節刻意不複製它**
#             （複製即產生第二個真相源）；該節逐字載有 `comm` 恆綠陷阱的警告與長名排除邊界。
#       預期：差集為空。⚠️ 規格側寫成 `comm … | grep .`，末尾那管不可省——`comm` 有無差集都
#             exit 0；搬進 Python 後改用集合差集，rc 語意由「違反清單是否為空」決定。
#       🔴 R67 round 4 新增本條宣告（SD-R67R2-04）：它自 R67 round 3 起就有實作與三支專屬
#             測試，卻**從未在本節宣告**，於是「宣告集合雙向綁定」結構上繞過它——實測把它
#             連同專屬測試整組刪掉，全套測試零訊號。同時維度表那句「本不變式即該 ADR §9.1
#             所列的 SC-7」在本行寫下之前是死信（本檔零次提及該代號）。

# SC-8  標的：$ADR2 $ADR1（逐行）
#       判準：出現 `<!-- <名稱>-ok: … -->` 形態的豁免標記，而該名稱在
#             tools/tests/test_adr_xplat001_c1c2_lock.py 內找不到任何消費它的判準即違規。
#             現行真的有牙的只有 SC-1 的 `zsh-glob-ok:` 與 SC-4 的 `stale-premise-ok:`。
#       預期：rc=1、零輸出
#       🔴 R67 round 4 新增（SA2-R67-02）：R67r2 曾在 §8.3 掛一枚 `env-transient-ok:`，形態
#             抄自那兩枚，卻**全庫零程式消費者**——它宣稱對應的 SC-5 走 `_section8_hits()`，
#             簽章裡沒有 waiver 參數。與 `DEF-101-688`（pre-push 指名一支從未存在的測試檔）
#             同型的死信，只是死的不是檔名而是豁免標記；下一個編輯者會合理推定它也有牙。
#       ⚠️ 一向不對稱（刻意）：只驗「文件端不得多」。反向（程式端有 waiver 常數而文件端零
#             使用）不驗——那是「未使用」而非「死信」，判它紅會逼人刪掉仍被紅綠測試依賴的常數。
grep -nE '<!--[[:space:]]*[a-z][a-z-]*-ok:' "$ADR2" "$ADR1" | grep -vE 'zsh-glob-ok:|stale-premise-ok:'

# SC-9  標的：**平台覆蓋宣稱會出現的所有活文件與源碼**（兩份 ADR ＋ ADR-XPLAT-003 ＋
#             維度表 ＋ 具名治理文件 ＋ 缺陷帳本家族 ＋ docs/04_planning/AutoSDD_improving_*.md
#             ＋ AutoClaude/autoclaude、AutoClaude/tests、tools 底下的 *.py；枚舉全走既有
#             SSOT／glob，不手列檔名）
#       判準：出現「某平台零／無／從未真機」形態的宣稱，而**同一行沒有輪次界定**
#             （本輪／該輪／R<N>／輪次…）亦未掛 `stale-premise-ok: <理由>` 即違規。
#             「本輪無 Windows 真機」＝合法（帶界定）；「Windows 零真機」＝違規。
#       預期：rc=1、零輸出
#       🔴 R70 新增（DEF-101-757）：本條是 **SC-4 已知射程缺口的補完**。下方邊界 (d) 與
#             `DEF-101-643` 的狀態欄敘述都**逐字寫著**「同義寫法（『零真機』…）抓不到」，
#             而處置是**劃界**而非補鎖 ⇒ R69/R70 得以把「Windows 零真機」寫進 12 個檔且
#             零告警，主控再據以向使用者宣稱「Windows 側從未有真機輪」被當場駁回  <!-- stale-premise-ok: 逐字保全那句錯話本身，它是本條的立案理由；改寫會讓規格失去「這正是要抓的形態」的樣本 -->
#             （`DEF-101-756`）。**此後本 repo 對「已知的鎖射程缺口」不得只以劃界結案**：
#             要嘛補上判準，要嘛在同一處寫明「為何補不上」與承接輪次。
#       ⚠️ 判準本體住 Python（`sc9_no_unscoped_zero_real_machine_claim`）：三段式條件
#             （平台名相鄰視窗＋同行輪次界定＋具名豁免）grep 形態表達不了，同 SC-7／SC-8。
#             下列 grep 只是**粗篩**，命中數會多於真判準，不得拿它的輸出當結論。
grep -rnE '(零|無|沒有|未曾|從未|不曾)[A-Za-z0-9 有側過的]{0,12}(真機|實機)' \
  docs/ tools/ AutoClaude/autoclaude/ AutoClaude/tests/ | grep -E 'Windows|macOS|Darwin|PowerShell'

# SC-10 標的：**§6 邊界 1 的逐輪覆蓋表**（本檔）
#       判準：該表必須有一列對應**當前輪次**。當前輪次的權威源＝
#             `tools/check_defect_log_crossref.py::current_round`（R210 起取 R 系列證據檔／交棒書檔名最大號；此前取缺陷帳本「發現情境」欄
#             的最大 `R\d+`），**刻意不寫死輪號**——寫死的下一輪就過期，正是本檔在治的病。
#       預期：rc=1、零輸出
#       🔴 R74 新增：§6 邊界 1 的 R70 段落**逐字寫著**「本表逐輪補列是收輪必做項（缺列比欄位
#             寫錯更難發現：缺列不會有任何東西轉紅）」——那句自我診斷是對的，而它接下來就在
#             R73 上再度成立（本表在 R74 開輪時停在 R72，缺 R73 列）。SC-1~SC-9 沒有任何一條
#             在驗這件事：它們全是「壞形態不得出現」，而這一筆的病是「該出現的沒出現」。
#             ⇒ 本條是本檔第一條**缺席型**判準。連帶後果：R73 收輪未查雲端 CI，而該輪收官
#             commit 的 `windows-compat-ci` 為紅（見該列與 `ONBOARDING.md` §7 表③）。
#       ⚠️ 判準本體住 Python（`sc10_coverage_table_has_a_row_for_the_current_round`）：
#             需 import 帳本輪次權威源再比對，grep 表達不了。下列 grep 只能印出現有列供人對照。
grep -nE '^   \| R[0-9]+' "$ADR2" | tail -3
```

🔴 **鑑別力是實測出來的，不是設計出來的**：R67 動工前對**修復前**的本檔逐條跑過，
SC-1 命中 3 行（本檔 :5／:743 ＋ `ADR-XPLAT-001` :118）、SC-2 命中 2 行（item 7／8）、
SC-3 命中 2 行（item 7／9）、SC-4 命中 §6 邊界 1 原文，皆 `rc=0`；修復後皆 `rc=1` 零輸出。
落地時另逐條做過**單點注入**（在沙箱複本上一次只還原一個缺陷）：各條只有對應那條轉紅、
其餘不動 ⇒ 彼此無串音，紅燈能指出是哪一種違規。
**R67r2 對新增／擴充的兩條補做同型實測**：SC-5 對修復前的 §8 item 9 命中 3 行（`rc=0`），
移入 §8.3 後零輸出（`rc=1`）；SC-4 擴充後的動詞列舉對修復前的 §5 Phase 2-B 命中 1 行（`rc=0`），
改寫後零輸出（`rc=1`），且兩者對其餘各條零串音（逐條複跑確認 rc 不變）。

⚠️ **邊界（三段式）**：**已實測涵蓋**＝這兩份 ADR 內的上述各條字面形態；
**已實測不涵蓋**＝(a) `docs/06_quality/` 下的其他活文件（該處另有同型站點，屬其他修復包／
後續輪的射程）、(b) 表格式活文件的**單行巨欄**（如本檔狀態欄整格是一行，一個豁免標記會把整格
放行——R67／R67r2 因此一律**改寫措辭或把逐字原句移到散文區**，而不是掛豁免了事）、
(c)「指令語法對但語意錯」（各條皆為字面樣式比對，同 §6 邊界 4 對關鍵詞比對已劃的同型邊界）、
(d) **列舉式比對的固有窄射程**：SC-4 只認上列動詞、SC-5 只認上列四個詞，同義寫法
（「零真機」「這台機器」「目前只有一台⋯」「配額」「服務中斷」…）**抓不到**；
SC-2 只認粗體形態，非粗體的活躍 `R<N>+` 也抓不到。
🔴 **R70 訂正：本項的「零真機」那一半已由 SC-9 補上，不再是劃界（`DEF-101-757`）**。
逐字保留上一段當史料，因為**它自己就是本次事故的載體**：這條邊界（連同 `DEF-101-643`
的結案敘述）把「SC-4 抓不到『零真機』」寫成了**已知且接受的政策**，於是 R69/R70 得以在
12 個檔寫下同一句話而零告警，主控再據以向使用者做出錯誤的平台建議並被當場駁回
（`DEF-101-756`）。**此後本 repo 對「已知的鎖射程缺口」不得只以劃界結案**——要嘛補上判準，
要嘛在同一處寫明「為何補不上」與承接輪次。仍未補的殘餘（誠實劃界）：「這台機器」
（實測誤報率 4/6，補上即成噪音鎖，理由見 SC-9 區塊註解）、「目前只有一台」「唯一一台」
（全庫零命中，無樣本可驗鑑別力）、SC-5 的「配額／服務中斷」同義詞、SC-2 的非粗體形態。
🔴 **R67 round 4 追加兩項劃界（SA2-R67-01／ARCH-R67R2-01）**：
(d-1) **區段射程**：SC-2／SC-3／SC-5 一律只掃 **§8 交棒表本體**（止於 `### 8.1`）。
SC-2／SC-3 原掃 §8 全區，而這幾條**都沒有同行豁免**（只有 SC-1／SC-4 有）⇒ 下一次照本輪
體例把一句含粗體開放下界或千分位常數的 §8 原文保全進 §8.3，該鎖即**永紅**；而永紅的唯二
出路（改寫保全原文／臨時加豁免）本檔都已判過更糟。收窄後 **§8.3 是這幾條共同的保全出口**，
代價是 §8.1~8.3 子節內的同型壞形態不再有訊號——這是**刻意選的**，因為表頭規則 1／3 的標的
逐字就是表內的承接者欄與完成判準欄。機械面由 `test_every_check_has_a_real_exemption_path`
的正控／反控成對釘住（同一段載荷放進 §8.3 必綠、放進表本體必紅，避免「綠」其實是判準失明）。
(d-2) **SC-3 只掃 §8 交棒表本體 ⇒ §4.3／§4.3.1 兩節裡的量測數字沒有機械承接者**。
ARCH-R67R2-01 即在 §4.3.1 抓到一個**當輪就過期**的護欄層成長率常數（該節已改為指向現查
指令，見該處），但沒有任何鎖看著它不被改回寫死。⇒ 這是**已劃界的殘餘**，不是隱形缺口；
要收掉它需把 SC-3 參數化為「全檔逐行 ＋ 同行豁免」或加掃 §4.3／§4.3.1，本輪未做。
🔴 **R75 依 `DEF-101-757` 的規則補「為何補不上」與承接輪次（劃界不得只是劃界）**：把 SC-3 的
千分位形態擴掃 §4.3／§4.3.1 會**當場永紅**——那兩節逐字保全著多組帶 provenance 的歷史量測值
（三個不同行數同屬一個檔案集合的那組實證，正是 §1.1 的立案樣本），而 SC-3 沒有同行豁免；
永紅的唯二出路（改寫保全原文／臨時加豁免）本檔在 (d-1) 已判過更糟。⇒ **這一格的正解不是加
掃描器，是讓那兩節不再需要寫下新的量測常數**：§4.3 已明文「此後不再登載任何行數常數」，
§4.3.1 已於 R75 廢除逐輪手抄登記並改由 `TestScanHTripletIsTheLiveCriterion` 承接 ⇒ 新增常數
的**來源**被移除，殘留的是史料而非活躍站點。**承接輪次：未指派**（觸發點＝任何一輪若又要在
§4.3／§4.3.1 寫下新的量測常數，就必須在同一個 commit 內先把 SC-3 的同行豁免做出來）。
🔴 **R67r2 刪除 R67 版緊接於此的一句結論**——原文為「R67 落地時逐行複核過，命中者全部落在
訂正段或本節這段邊界說明內，**無一是活的平台前提**」。該句**已被 ARCH-R67-02 當場推翻**
（§5 Phase 2-B 就有一句活的），是 stale 宣稱的第四型：**邊界寫對了，結論卻寫過頭**。
依本 repo 三段式邊界紀律，**不涵蓋就寫不涵蓋，不要補一句安心話**：
⇒ **本節不宣稱殘量為零**。要查殘量請自己現查，並把結果當作**該輪**的資料而非本 ADR 的常數。
**明文不窮舉**其餘 stale 形態。

🔴 **本節最重要的一句話（R67 round 3 改寫）：上列各條已是活體守門。**
原文逐字為「**上列各條目前在全 repo 沒有任何可執行消費者**（SA-R67-03 實測：該組代號在
`*.py`／`*.sh`／`*.yml` 全 repo 零命中；注入違規形態後根層測試與七支根層工具**全數綠燈**）…
它們嚴格說是「規格 ＋ 已驗證的實作」，**不是活體守門**…本輪三項頭號架構異動的防回流能力，
目前等於「靠下一個讀 ADR 的人記得手打這幾條 grep」」。該段自 round 3 起**全部為假**，
依本 repo「落地後即回頭訂正散文」的紀律就地改寫（同型前例：`CrossPlatform_Scan_Dimensions.md`
對 ONBOARDING §7「尚無機械鎖」那句的 R60 訂正——它自陳「落地後已成假話，本檔自己就是
Scan-H 第一條判準的客戶」）。

**現行消費者**（全部住在 `tools/tests/test_adr_xplat001_c1c2_lock.py`，＝下方具名承接者本尊）：
- `TestSection91InvariantsAreLive` — 上列各條對**真實文件**現跑；另附反空轉支，掃描面崩塌
  （章節標題被改寫、帳本家族枚舉壞掉、維度表表頭形態被改）時 **fail-loud** 而非靜默全綠。
- `TestSection91InvariantsHaveTeeth` — 逐條**單點注入**紅綠自證 ＋ **零串音**（注入 SC-N 時
  恰只有 SC-N 轉紅），外加豁免機制自身的紅綠（同行放行／鄰行不放行／無理由即拒）。
- `TestSection91SpecIsBoundToTheseLocks` — 本節宣告的 `# SC-N` 集合與該檔實作集合**雙向逐字
  相等**，且**兩側都現查不寫死**（＝ SC-6 的正面版本）；本節改指他處或宿主改名亦紅。
  R67 round 4 起**不再過濾規格出處**：規格本體住在他檔的條目（現況＝ SC-7，本體在
  `CrossPlatform_Scan_Dimensions.md`〈常設自檢〉）同樣納入該集合，且本節必須指名其出處檔
  ——否則跨檔條目會結構性地繞過綁定（SD-R67R2-04 實測：刪掉這類條目連同其專屬測試，
  全套測試零訊號）。

**消費鏈（rc 真的被看）**：該檔在 `tools/run_root_unittests.py` 的 discover 收集面內
⇒ pre-push 的 root-infra leg **每次 push 必跑**，另接 root-infra-ci
（⚠️ 雲端那一半是否實際執行屬**輪次屬性**，見 §6 邊界 1 的逐輪覆蓋表；本節的成立**不依賴**它）。
端到端實證＝注入任一條的違規形態後，`python tools/run_root_unittests.py` 由 rc=0 轉 **rc=1**
（不只是單元層轉紅）。依 `CrossPlatform_Scan_Dimensions.md` Scan-H 判準⑤
「可重跑但沒有任何閘門看它的 rc ＝ 不可重跑」，上列各條現已通過該判準。

🔴 **接線之後仍要誠實劃界（不得以「已接線」充當全覆蓋）**：
(a) **接線解決的是「沒人看 rc」，不是「射程夠不夠寬」**——上方三段式邊界 (a)~(d) 一字不改地
    繼續有效，兩者正交；把「已接線」讀成「已涵蓋」就是本 ADR 反覆在治的同一種過頭結論。
(b) 本節散文與這些鎖之間，只有 `# SC-N` **宣告集合**、宿主檔名、以及跨檔條目的**規格出處檔名**
    （R67 round 4 補上）受雙向綁定；判準說明的其餘措辭（含本段自己）仍是**人審責任**，
    改壞了不會有紅燈。
(c) 本節不再登載「當輪根層測試支數」——原文寫過一個，收輪重釘後即複現不出來（同 §8 表頭
    規則 3 與 `run_root_unittests.py::MIN_TESTS` 註記的 (b) 條；現值一律看 runner 當場輸出）。

**具名承接者（R67r2 指定，R67 round 3 交付，已不再是無主交棒）**：宿主＝
`tools/tests/test_adr_xplat001_c1c2_lock.py`（本 repo 唯一以 ADR 為標的的鎖檔，已在
`tools/run_root_unittests.py` 收集面內 ⇒ 自動被 pre-push root-infra leg 消費；
擴充既有檔而非新增檔，符合 DEF-101-561③ 的護欄層檔數棘輪與 §4.2 rule 1「不要一個 finding 一支鎖」）。
手法＝照抄同檔既有的 `TestCriterionIsBoundToAdrProse`（治理散文綁機械鎖的既成樣板）。
落地時逐條做過單點注入紅綠自證（上段的注入紀錄即該實作的來源）。
承接輪次依 §8 表頭規則 1 寫法：**R67**（§8 item 14 為其正式交棒列，已同步更新；該列因
(c)(d) 兩項需跨區段解析而**維持開啟**，與本節的接線是兩件事）。

檔案以 **bytes 層寫入並強制 LF**（`Path.write_bytes`），不用 `Path.write_text()`——後者在 Windows 會
寫成 CRLF，這是 `ADR-XPLAT-001` §4.2 第 2 條已記載的常設紀律（R44 曾把數十支檔行尾靜默改成 CRLF）。

---

## 10. 相關

- **ADR**：`ADR-XPLAT-001`（凍結版回補判例；本檔的姊妹，互不覆蓋）、`ADR-SD09-011`
  （「把判準從日曆解綁成單調量」的先例，本檔 UEP 沿用同型思路）
- **判例檔**：`docs/06_quality/CrossPlatform_Scan_Dimensions.md`
  — §76「WindowsApps guard 三語言等價實作為何不可收斂」（Tier-2 的定案依據）、
  §93「靜態掃描錨為何從三份複本收斂為 SSOT」（兩層分診問句；本檔 §3.2 對它**補訂**：
  它只收斂了資料，沒收斂判定語意）、§143 三段式邊界宣稱寫法（本檔 §6 沿用）
- **登記表／守門工具**：`tools/check_script_parity.py`、`tools/check_wrapper_thinness.py`、
  `tools/_script_scan_surface.py`、`tools/tests/_ps_engine.py`、`tools/tests/test_platform_utils_dedup.py`
  （repo-wide dedup 掃描器，Phase 2-C 的呼叫端鎖擴充點）、
  `tools/tests/test_adr_xplat001_c1c2_lock.py::TestShrinkOnlyRatchet`（唯一真棘輪先例，§4.4）
- **契約先例**：`tools/git_hooks_install_common.py`（Tier-1 活體樣板）、
  `tools/lib/bash_probe_spec.py`（Tier-2 活體樣板，須擴充判定規則）
- **雙平台對照與基線**：`ONBOARDING.md` §6／§6.1／§7（§7 為全 repo pytest 基線唯一站點，
  由 `tools/check_pytest_baseline_sites.py` 機械守門；live 格由 `tools/sync_onboarding_baselines.py` 回填）
- **紀律**：R12 QA-2「兩訊號合流即單點化」（Tier-4 的依據）、DEF-101-511（`windows_smoke_local.ps1`
  偵測 `$env:MSYSTEM` 即拒跑）、DEF-101-249（`New-ScheduledTaskSettingsSet` 參數名與屬性名極性相反）
