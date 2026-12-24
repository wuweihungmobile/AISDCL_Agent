# GitHub 歷史非綠逐群成因與修復證明（R6，2026-12-24，唯讀）

## ① 對帳（母體 916，與 GitHub total_count 逐結論一致：failure 809、cancelled 98、skipped 9；其他非綠結論 0）
| 判定 | failure | cancelled | skipped | 合計 | 其中本棒 771 |
|---|---|---|---|---|---|
| 仍存在 | 4 | 89 | 0 | 93 | 27 |
| 只繞過 | 4 | 0 | 0 | 4 | 2 |
| 無法判定 | 1 | 0 | 0 | 1 | 1 |
| 後來轉綠成因未明 | 9 | 0 | 0 | 9 | 9 |
| 已修好 | 185 | 3 | 0 | 188 | 112 |
| 非程式缺陷 | 606 | 6 | 9 | 621 | 620 |
| 合計 | 809 | 98 | 9 | 916 | 771 |

另 145 筆沿用前兩棒（`old-red-root-causes`、`recent-red-root-causes`），本棒未重驗。逐筆 916 列：`history-red\runs.jsonl`。
腳本斷言：id 無重複無漏列；本棒每個「已修好」的修復提交都是證明 run sha 的祖先、證明 run 較新（0 筆不符）。

## ② 仍存在／只繞過（依影響排序）
**1. CI 上的效能回歸閘實際上不擋（只繞過；本棒 2 筆：34094640218、34819739083）**
- `AutoClaude/.perf_baseline.toml` 各段 `environment = "win32-local"`；CI 是 linux-ci；`tools/perf_regression_check.py:242-270` 環境不同就只印 advisory。
- 今天的證據：run 50762888570（12-21 排程，綠）log：`dry_run_e2e 10.1ms → 30.9ms (+206.7%) [ADVISORY:BLOCK]`、`Total: green=0 warn=0 block=0 advisory=3`。
- 影響：`autoclaude-ci.yml:842` 註解仍寫「≥15% exit=1 硬性 fail」，CI 上為假；任何效能退化都綠。
- 修法：另鎖 linux-ci 基線（用 CI artifact 的 perf_results.json），同環境比對恢復硬擋。重現：看任一排程 run 的 Perf 步驟尾端。
**2. main 連推／手動 dispatch 互相取消（仍存在；本棒 25 筆＋前棒 S1 61 筆＝86）**
- `cancel-in-progress: true`：`windows-compat-ci.yml:1300`、`macos-compat-ci.yml:1161`、`root-infra-ci.yml:224` 及各分片 job。
- 兩支 smoke 群組沒帶 event_name（`windows:1299`、`macos:1160`），dispatch 與 push 互殺：32987359634、32987362984。最近一筆 36441505016（09-28）。
- 影響：被取消的提交沒有驗證結論，且 GitHub 上永遠非綠。
- 修法：main 的 push 改排隊不取消（或推送端併推）；smoke 群組補 `${{ github.event_name }}`。重現：同一 ref 連推兩次。
**3. macOS 託管 runner 領不到機器（仍存在，外部容量；本棒 2 筆＋前棒 5 筆）**
- 51381879304（main，`41a59a8b`）、51351334085；分片彙總因缺片報 `分片紀錄不完整…預期 1..4，實得 [1]`，整個 run 記成 failure。
- 之後 dispatch 改道 51389004042 綠。修法：沿用 `tools/lib/ciwait/capacity.py`（`_is_capacity_shape` :155）自動改道；看板不得算程式紅。
**4. 兩筆加長逾時（只繞過，前棒 T1／T2，本棒未重驗）**
- 41205687938（`9f94e68a`，vitest 5s→60s）。39676650712（`2b2b0b3d`，300s→900s；前棒滿載量得 322s，熱點在 `tools/probe/pacing_simulator.py` 落盤 I/O）。

## ③ 後來轉綠、成因未明（9 筆）與無法判定（1 筆）——不可當已修好
log 皆已過期。
| 群 | 筆 | run | 為何不能認定 |
|---|---|---|---|
| 09-19 tools/tests 三平台紅 | 3 | 35422212290、…328、…296 | 綠前三提交是 E501/棘輪/撤帳本列，無一指認此紅 |
| Perf Baseline 07-14、08-03 | 2 | 29306905483、30788307325 | 找不到對應修復；之後又見第 1 項 |
| 07-13 windows smoke | 1 | 29266723961 | 同 sha `3249cace` 另一趟即綠 |
| 09-05 windows tools/tests | 1 | 33946832733 | 區間只有依賴與文件提交（推測為 nightly 錨 14 天時間閘，未證實） |
| 09-08 AutoClaude pytest | 1 | 34233261958 | 四提交無一指認 |
| 09-11 macOS ci-gate.sh | 1 | 34645186640 | `a264e72e` 訊息未指認此雲端紅 |
| 無法判定：dependabot PR | 1 | 29158154435 | PR 分支、log 過期、無同分支後續 |

## ④ 本棒「已修好」112 筆（群｜筆｜修復｜證明 run）
證據強度：09-25 以前 log 全過期，成因取自修復提交訊息（多數只核主旨）＋紅綠區間；標「推」者較弱。
- windows/macos smoke 雙紅（判準平台盲）｜15｜ecd2116b｜33213532760、33213532811
- 新根層消費檔漏列 workflow paths｜13｜7cb8421c 306fefe9 4ca1921f 7862965f 60a1138a 8d92fbe0 c1ca2d2f｜33239885156、33413176841 等（pre-push 已補跑 SDD scripts/tests 鎖，`tools/git-hooks/pre-push:33`）
- 07-13 Windows 首批跨平台紅｜9＋nightly 1｜186c6506 43287daa 3249cace｜29267163031、29293820555
- skip id 落款／天花板｜5d5dd375 8 筆、24f5c5ec 5、0e7a18b1＋47a90c3c 5｜33466682764、34184905127、34095324167
- 08-01 相依缺口顯形系列｜24c5f342 6、390149a9 3、abdf7de8 2、edd5388b 2、78ae192f 1｜30702991322、30743517420
- 08-03～04｜99cd35a4 2、a3710684 1、a61bf0c2 3｜30827037103、30932184132
- 08-25～27｜54fbe2c3 6、480283c6 2｜33041308168、32987702158
- 09-06～14 單點｜a5d725b6 2、f334ea15 2、aa91a058 1、ce12e46b 2、e86f6868 2、c4a7e00f 2、0ee23312 2、bac03d18 1、bc93ba47 2
- 09-25～10-02｜9a8310c4 1、ee4bdd44 3、f717181b 2、59db401d 2、32e9f395 2｜36091270798、36156520219、36235336059、36816229685、36975407156
- nightly PG（07-11）｜1｜7073d396｜29181140705
- macOS plutil 訊息當值｜1｜87eaeb92｜51298808386（log 在，已核原文）
- nightly full 剖面未登記（08-26～27）｜涉 3 個 run，皆記在他群（2 筆列第 2 項、1 筆隨 smoke 群）｜ddaf6301｜35175312397、35175314395（推）
- LOC budget（09-08）｜併入 34233261958 的次要成因｜a2186316（推，依改檔）
（筆數以 runs.jsonl 的 group 欄為準；一個 run 多成因時取最差判定，其餘記在 `other_causes`。）

## 非程式缺陷 620 筆（本棒）
- **帳號付款失敗／額度上限 600 筆**（07-14～08-25）：annotation 逐 job 核 `recent account payments have failed…`，一步未跑。repo 現為 public；10 支 workflow 之後都有綠 run。該期間程式等於沒被雲端驗過。
- 守護 job 正常略過 9；ci-red-guard 接力／排隊被取代 5（守護掃 14 天窗）；e2e 探針刻意轉紅 3；08-06 GitHub 單日容量 3。

## ⑤ 沒判到／限制
- 沒有漏判的筆數。09-25 前 job log 已被 GitHub 清除（本棒 122 支失敗 job 只取到 22 支 log）。
- 未跑任何測試、未重跑、未改 repo；「仍存在」1～3 靠現行檔案行號與雲端 log，沒有本機重現。
- 母體外盲點：nightly 類 job 失敗而 run 仍記 success（08-31～09-14 出現過連紅），不在 916 內；最近 5 次 windows 排程的 nightly job 皆綠。
- GitHub 呼叫估約 2,100 次（按快取檔數推算，上限 2,500 內）。
