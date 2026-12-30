# TCS-NoMainAgent-20261229 — 沒有主 Agent 在，不得自己跑；關窗等重置、由人重開

> 版本 v1.0（2026-12-29）。SA 定稿，主控核對；案號 OI-20261229-003。上位文件＝PRD v2.1 §4.5.17（R-4.5.17-1～9）、ADR-XPLAT-004 §2.27。

## 0. 來源與定位

- 掌舵者 2026-12-29 直接指令（sid `bcf0c677-ff2e-4a9c-9762-b20ee518545f`）原文：「Claude已經關閉, 但是沒有主Agent下, 自己重新啟動, 嚴重錯誤浪費Token, 請馬上處理解決!」「沒有主Agent在, 請不要讓Subagent續跑, 這是嚴重的BUG」「有時侯週用量已經用完, 要好幾天才會Reset, 這時候我就會關閉Sesseion, 等週用量Reset後, 我才會開新視窗重跑, 請依照我的情況進行改進設計實作!」
- 守衛面准入（根 CLAUDE.md〈守衛面准入〉）：暴露證據＝上列掌舵者真機回報，與 sid `2d7cd9ee` 逐字稿 1604～2263 行、`autosdd_unattended_outcome.jsonl` 2026-12-29T22:04:55 列。
- 增量規格（AISDLC_SDD 橋接 §8.5）：需求與驗收併在本檔，不另寫 FRD；新架構決策在 ADR-XPLAT-004 §2.27，不另立 ADR。

### 0.1 需求代號對照

| 本檔「來源」欄 | PRD 條文 |
|---|---|
| R1、G1、裁決 5 | R-4.5.17-1 |
| R2、G2 | R-4.5.17-2 |
| R3、R4 | R-4.5.17-4 |
| R5（含主控裁決的 45 分鐘條件） | R-4.5.17-3 |
| R6 | R-4.5.17-5 |
| R7 | R-4.5.17-6 |
| R8 | R-4.5.17-7 |
| R9 | R-4.5.17-8、R-4.5.17-9 |

### 0.2 模組落點（照 `docs/02_architecture/Root_Layout_and_Module_Placement.md` §2）

| 元件 | 落點 |
|---|---|
| 無人啟動的門 | `tools/lib/unattended_authz.py::headless_autostart_refusal` |
| 人關的判準 | `tools/lib/sessionctl/lost_window.py::human_closed` |
| 開場接續提示 | `tools/lib/sessionctl/last_stop.py`，由 `tools/lib/session_brief.py` 印出 |
| 啟動站點靜態鎖 | `tools/tests/test_headless_autostart_gate.py` |
| 端到端案例 | `tools/lib/realverify/cases/no_main_agent.py`、`no_main_agent_sites.py`、`last_stop.py` |

## 1. 需求（REQ）

| 編號 | 來源 | 需求（可判真假） | 從哪裡看得出來 |
|---|---|---|---|
| REQ-NMA-01 | R1／G1 | 開關未開時，任何排程、hook、背景程式不得起無人 `claude -p` 或會起 claude 的引擎 | 零啟動＋拒絕痕跡 |
| REQ-NMA-02 | R1 | 新增啟動站點沒過門 ⇒ 靜態鎖紅 | 鎖的 rc 與點名 |
| REQ-NMA-03 | 裁決 5 | 開關只讀行程環境；`ENV_SPEC`、`env.shared`、`.env`、`.claude/settings.json` 四處不得出現 | 靜態鎖 |
| REQ-NMA-04 | 裁決 5 | 開關開著時，人關的或本 sid 有活視窗仍不得啟動 | 拒絕原因 |
| REQ-NMA-05 | R2 | 人關的 ⇒ 哨兵下一次巡邏自我解除（不論撞線、park 是否待命） | 排程器查無 |
| REQ-NMA-06 | R2／裁決 6 | 人關的 ⇒ park 到點、`parkearly`、`park_takeover`、`handoff.spawn`／`spawn_resume` 都不開窗，park 標記改 `cancelled` 附原因 | 標記檔、痕跡 |
| REQ-NMA-07 | R2／G2 | 「人關的」只有 `human_closed` 一處判定；沒觀察過該代時用 marker 的 `started_at` 當起點 | 呼叫點、E2E-02 |
| REQ-NMA-08 | architect §0.1 | `/exit`、按 X、登出、人自己關機、`sessionctl stop` 判人關；重開機不再把人關改判意外；結束時已 120 秒以上沒動才算意外 | marker 與判定 |
| REQ-NMA-09 | R3 | 額度回來而主視窗不在：不探測、不開窗，寫交接、解除哨兵 | 無 `probed`、交接檔 |
| REQ-NMA-10 | R4 | 主視窗活著：不動它，哨兵零 token 續巡 | 排程仍在、無 spawn |
| REQ-NMA-11 | 裁決 P4 | park 到點且原主視窗活著 ⇒ 照舊開接手視窗 | 標記 `fired` |
| REQ-NMA-12 | 裁決 P4 | park 到點、原視窗不在且非人關 ⇒ 只通知、寫交接、標記 `failed` 附原因 | 標記、通知佇列 |
| REQ-NMA-13 | R5／P6 | 四條件全成立（非人關且有 hook 接線證據；`seen_at` ≤45 分；之後沒重開機；有事沒做完、沒別的視窗、已靜止、額度准）⇒ 只開一個可見互動視窗 | 替身 argv 無 `-p`、只一次 |
| REQ-NMA-14 | 裁決 P6 | 任一條件不成立或量不到 ⇒ 只通知，不開任何視窗；重開機後一律如此 | 零啟動、痕跡原因 |
| REQ-NMA-15 | R6 | `sessionctl stop` 砍行程前先寫 `stopped_by_command`；之後不得有排程被掛回；回讀確認不到 ⇒ rc≠0 | marker、排程器、rc |
| REQ-NMA-16 | R7 | 冷快取自動選路：`(W+N·r)·c > F(1+q)+N·r·c0` 才開新；熱快取一律續跑；真人打字觸發的轉送 N=0 | `route_chosen` |
| REQ-NMA-17 | R7 | N、c0 兩參數在 `ENV_SPEC`，出廠 46／107095 並寫量測出處 | 參數表 |
| REQ-NMA-18 | R8 | CI 紅燈到期 ⇒ 不起修復窗口，在線主控的開場簡報／Stop 守門看得到 | 簡報 |
| REQ-NMA-19 | R8 | 自我精進到期 ⇒ 同上 | 簡報 |
| REQ-NMA-20 | R8／P9 | 驅動器遇 helm 或花 token 檢查 ⇒ 轉成交在線主控的待辦（`convert(work)`；不算失敗、不耗嘗試次數、不重排）；零 token 檢查照跑 | OIR 事件 |
| REQ-NMA-21 | R8／P10 | 引擎續跑排程到點不起引擎、自拆並出聲 | 無 engine 行程 |
| REQ-NMA-22 | R8 | 只剩「拒絕」功能的排程要卸除，且安裝動詞不得裝回 | 排程器 |
| REQ-NMA-23 | R3 | 同一件事只通知一次 | 通知佇列列數 |
| REQ-NMA-24 | R9 | 人關窗後，重置前後都沒有任何程序自己啟動；不留背景行程 | 零啟動 |
| REQ-NMA-25 | R9 | 人開新視窗時，簡報最前面列出上次停下時刻、原因（可兩個）、重置時刻、是否已重置、隔多久 | hook 輸出 |
| REQ-NMA-26 | R9 | 簡報列出沒做完的（未結項數與前三、未合入工作樹與未提交檔數、斷掉的代理與背景工作、最後回覆位置）與第一個動作指令 | 同上 |
| REQ-NMA-27 | R9 | 沒 ack 就每個新視窗都顯示，不因天數過期（含 7 天以上）；ack 後不再顯示 | 同上 |
| REQ-NMA-28 | R9 | 任何一項讀不到或量不到要寫「讀不到／量不到」 | 同上 |
| REQ-NMA-29 | R9 | 舊視窗仍活著或已被接手（ack、spawn、同專案其後有另一 session 做真工作）不顯示；無人視窗自己跑的不算接手 | 同上 |
| REQ-NMA-30 | R9 | `sessionctl status` 印同一行 | status |
| REQ-NMA-31 | R9 | 簡報 hook 因此多花 ≤2 秒 | 量測值 |
| REQ-NMA-32 | R9 | `claude -r` 重開舊視窗時給成本提示（停多久、ctx、快取冷），只提示 | hook 輸出 |
| REQ-NMA-33 | R9 | 停下前訊息寫明可關窗、重置時刻、開新視窗會提示；「視窗開著才會自動接」，不得寫無條件自動接續 | 訊息字串 |
| REQ-NMA-34 | R9 | 停工紀錄在開新視窗那一刻才產、零 token | 無 claude 呼叫 |

## 2. 驗收條件（AC；正＝正例、反＝反例、盲＝量不到）

共同格式：Given／When／Then。

| 編號 | 正 | 反 | 盲 |
|---|---|---|---|
| AC-NMA-01 | 開關未設／續跑點到點／零啟動且有 `no_main_agent` | 開關=1、非人關、無活窗／替身被呼叫 | 開關值是空字串、`true`、`0`／視為未開 |
| AC-NMA-02 | 樹上站點全過門／跑鎖／綠 | 塞未過門站點／紅並點名 | 檔案解析失敗／紅，不得跳過 |
| AC-NMA-03 | 四處無鍵／鎖綠 | 任一處加鍵／鎖紅且 runtime 仍拒 | 參數檔讀不到／鎖紅 |
| AC-NMA-04 | 開關=1、乾淨狀態／啟動 | 開關=1、人關或有活窗／不啟動 | 活窗量不到／不啟動 |
| AC-NMA-05 | marker 人關／巡邏／排程查無 | 視窗活著／排程還在 | marker 壞檔／不探測不開窗、有痕跡 |
| AC-NMA-06 | 人關＋park／到點／`cancelled` | 活窗＋park／`fired` | 登記目錄讀不到／不開、`failed` 附原因 |
| AC-NMA-07 | 無 incarnation、marker exit／判人關 | marker 時刻早於本代起點／不算人關 | 兩者都缺／回 None，且落到 P6 只通知 |
| AC-NMA-08 | `other`、`idle_s`=1、其後重開機／仍人關 | `other`、`idle_s`=900／意外 | `idle_s` 缺／人關 |
| AC-NMA-09 | reset 過、窗不在／交接＋解除 | 窗活著／續巡 | 額度量不到且窗不在／不付費探測、不開窗 |
| AC-NMA-10 | 活窗＋撞線／不動 | 窗死／依 13、14 | 量不到判活／不得當死，只留痕 |
| AC-NMA-11 | 活窗到點／開接手 | 窗死／不開 | 量不到／不開 |
| AC-NMA-12 | 被砍＋park 到點／`failed`＋通知 | 人關／`cancelled`（不是 `failed`） | 死因分不出／`failed` |
| AC-NMA-13 | `seen_at`=44 分、其餘成立／開一個互動窗 | 46 分／不開 | 已有別的活窗／不開、告知該窗 |
| AC-NMA-14 | 重開機後／只通知 | 四條件全成立／開窗 | `seen_at` 或開機時刻量不到／只通知 |
| AC-NMA-15 | 父行程活著時 stop／60 秒查無 | 沒 stop、子行程正常結束／哨兵照規則重掛 | 回讀失敗／rc≠0 |
| AC-NMA-16 | 冷、c=392778／開新 | 熱同大小／續跑；冷但 c≤107095／續跑 | c 量不到或 ≤0／續跑 |
| AC-NMA-17 | 出廠值在／印得出 | 給壞值／退回出廠值並出聲 | 參數檔缺／出廠值 |
| AC-NMA-18 | 逾 2 小時紅／無窗口、簡報有 | 全綠／簡報不虛報 | 看板讀不到／簡報寫讀不到 |
| AC-NMA-19 | 到期／不起、簡報有 | 未到期／不提 | 帳讀不到／說讀不到 |
| AC-NMA-20 | helm 開／延後不計失敗 | 零 token 檢查／照跑照結案 | 是否花 token 判不出／當花 token 延後 |
| AC-NMA-21 | 到點／不起引擎、自拆 | 開關=1 子行程／起（替身） | playbook 讀不到／不起、出聲 |
| AC-NMA-22 | 安裝動詞／沒登記 | 哨兵安裝／照常 | 排程器量不到／不宣稱已卸、rc≠0 |
| AC-NMA-23 | 連跑兩次／通知一列 | 兩次不同死亡／各一列 | 通知狀態寫不進／留痕，不得每輪重發 |
| AC-NMA-24 | 關窗後叫起所有排程／零啟動 | 開關=1 且非人關／可啟動 | 排程器查不到清單／案例判 ENV，不判 PASS |
| AC-NMA-25 | 週額度＋關窗／兩原因 | 只撞五小時、未關窗被砍／原因寫意外中斷 | 重置時刻解不出／寫量不到 |
| AC-NMA-26 | 有積壓／列數與前三 | 零積壓／寫 0 | OIR 讀不到／寫讀不到，不寫 0 |
| AC-NMA-27 | 7 天後未 ack／仍顯示 | ack 後／不顯示 | ack 紀錄讀不到／照樣顯示並註明 |
| AC-NMA-28 | 逐字稿壞／「讀不到」 | 正常／不出現該字 | — 本條即盲例 |
| AC-NMA-29 | 只有無人視窗跑過／顯示 | 另一互動 session 做過工作／不顯示 | 判活量不到／顯示並註明舊窗可能還開著 |
| AC-NMA-30 | status 有同行 | ack 後沒有 | 讀不到同樣印 |
| AC-NMA-31 | 中位差 ≤2 秒 | 超過 ⇒ 改只印事實＋指令 | 量不到耗時／記未驗證 |
| AC-NMA-32 | 舊 sid resume／有提示且 rc 0 | 全新 sid／無此提示 | ctx 量不到／寫量不到 |
| AC-NMA-33 | 進保留段／三要素齊 | 額度正常／不出現 | 重置時刻量不到／照實寫量不到 |
| AC-NMA-34 | 開窗才產包／零呼叫 | 關窗當下沒有新行程、沒有新包 | 產包失敗／簡報仍印事實並說包沒產出 |
| AC-NMA-35 | 快速啟動關機後重開機（`GetTickCount64` 不重置）／只通知、零開窗（起點＝開機時刻與主控台登入時刻取較晚者） | 同一次登入內被砍（45 分內）／開一個互動窗 | 任一時刻量不到／`boot_unknown`、只通知 |
| AC-NMA-36 | park 到點通過檢查後、讓路觀察期內關窗／零啟動，人關 `cancelled`、被砍 `failed` 通知一次 | 觀察全程視窗活著／照常開 | 觀察中變量不到／不開、原因 `main_window_unmeasurable` |
| AC-NMA-37 | 原 sid 的 VS Code／桌面版視窗活著時 park 到點／fork（`--fork-session`），不同 sid 續寫、不關該視窗（旁邊另開的 cli 窗也不關） | 只有 cli 窗且判卡死、五條件成立／關窗後同 sid 續跑；無任何互動窗／普通 `-r` | 登記目錄讀不到或建立時刻取不到／當作還活著（fork） |
| AC-NMA-38 | Stop 備援開窗前原主視窗活著／開一個互動窗 | 原主視窗不在／零開窗、留痕、同一交接包只通知一次；真人手動 `handoff --spawn`／照常開 | 量不到／不開、原因 `main_window_unmeasurable` |

需求與端到端對應：見第 3 節「需求」欄；未列在該欄的 08→E2E-03／09，18→11，19→12，20→13，21→14，22→15，23→17，24→31，26→31，34→31。

## 3. 端到端案例（E2E）

### 3.0 載具三條硬規矩（先看，不照做案例會假綠或跑不起來）
1. **假綠陷阱**：沙盒目標本來就不准用真 claude（`sandbox_real_exe`）。每個案例都要帶 `--claude <替身>` 加有效租約，判定要讀到**本案的拒絕原因**（`no_main_agent`、`closed_by_human:*` 等），不能只看「沒呼叫」。
2. **排程器起的 job 不繼承環境**：開關不得進 job argv 或任何檔。所以「開關＝1」的對照組要拿排程器登記的 Action 引數，用子行程直接跑並帶環境變數（做法同 `control_real_park.py` 的 fire 段）。
3. **排程器起的 job 看不到沙盒家目錄**：`USERPROFILE`／`HOME` 不在 `JOB_ENV_KEYS`。`human_closed` 要靠 `AUTOSDD_TRACE_DIR` 下的 marker 與觀察紀錄就判得出來，逐字稿路徑取自狀態塊；否則 E2E-NMA-01 只能用直接子行程跑，判定要註明「非排程器叫起」。**給 Developer A 的需求。**

共同清理：`park_cleanup(sb)`／`remove_tasks_like`，結束後 `Get-ScheduledTask` 依沙盒 sid 回讀為空，寫進證據；沙盒目錄（`D:\tmp` 或 repo 外）刪除；只用 `Popen.kill()` 收自己起的替身。
token：下表**全部 0**（替身 claude；逐字稿用複本或合成），只有 E2E-NMA-31 最後一步花一次 haiku。
耗時是估計值，沒量過：直接子行程案例約 1 分鐘內，真排程案例約 2～5 分鐘。

| 編號 | 需求 | 起始狀態 | 動作 | 判定（檔案與值） | 載具 | 耗時 |
|---|---|---|---|---|---|---|
| E2E-NMA-01 事故重放 | 01,05,07 | 沙盒放真逐字稿 `2d7cd9ee…jsonl` **前 1603 行**複本＋marker（`reason=prompt_input_exit`，時戳在 `started_at` 之後）＋park 已 armed（已過期）；時戳整體平移使 reset 已過；真哨兵已登記 | `Start-ScheduledTask` 叫起 `--sentinel-tick` | 零啟動；排程器查無哨兵；park 標記 `status=cancelled` 且原因含 `closed_by_human`；`autosdd_session_switch.jsonl` 有該原因；交接事實可讀（接 E2E-NMA-31）；無 `probed`／`route_chosen`／`resumed` 事件 | 真排程＋真逐字稿重放；**對應**：已守住（RV-NMA8：真逐字稿前 1603 行＋park＋`Start-ScheduledTask`；RV-NMA1／NMA2 合成版） | 3～5 分 |
| E2E-NMA-02 人關但沒觀察過該代 | 07 | 同 01，但刪掉觀察紀錄（`incarnation` 缺），marker 只有 `started_at`＋`reason`＋`at` | 同上 | 同樣判人關（不得回 `never_seen` 後繼續 probe） | 真行程＋重放；**對應**：已守住（RV-NMA1：marker 只有 started_at／reason／at、沒有任何觀察紀錄） | 1 分 |
| E2E-NMA-03 park 到點：人關 | 06 | park armed；`SessionEnd reason=other`、`idle_s=1` | 跑排程登記的 `park --fire` | 標記 `cancelled`、附原因；零啟動；不開窗 | 真排程；**對應**：已守住（RV-NMA10 `reason=other idle_s=1`；RV-QW13(h)、RV-NMA6 為 `prompt_input_exit`） | 3 分 |
| E2E-NMA-04 park 到點：原視窗活著 | 11 | 替身互動視窗活著＋登記檔 | 同上 | 開出接手視窗（替身收到呼叫一次），標記 `fired` | 真排程＋真行程；**對應**：已守住（RV-QW13(a)(b)：原主視窗活著 ⇒ 開接手、fired） | 3 分 |
| E2E-NMA-05 park 到點：視窗沒了、不是人關 | 12 | 起替身視窗、觀察一次、kill，無 `SessionEnd` | 同上 | 標記 `status=failed` 附原因；通知一次（佇列一列）；交接存在；零啟動 | 真排程；**對應**：已守住（RV-QW13(g)：`failed／main_window_gone`、通知一次、交接、假 claude 0 次） | 3 分 |
| E2E-NMA-06 哨兵內 parkearly：人關 | 06 | park armed＋提前恢復條件成立（換帳號指紋替身）＋marker 人關 | `--sentinel-tick` | 無 `park_early_recovered`、零啟動、標記 `cancelled` | 真行程；**對應**：已守住（RV-NMA10(06)：park cancelled、無 `park_early_*`；RV-NMA2） | 2 分 |
| E2E-NMA-07 哨兵內 park_takeover：人關 | 06 | 標記 `failed`（晚於上次巡邏）＋marker 人關 | 同上 | 無 `sentinel_park_takeover` 開窗、零啟動 | 真行程；**對應**：已守住（RV-NMA10(07)） | 2 分 |
| E2E-NMA-08 Stop 備援：人關 | 06 | 交接包 sealed＋marker 人關 | 真行程呼叫 `handoff --spawn`（worker 同一路） | 拒絕原因含人關；零啟動 | 真行程；**對應**：已守住（RV-NMA10(08)：`handoff --spawn --origin stop_fallback`） | 1 分 |
| E2E-NMA-09 停止指令 | 15 | 哨兵已登記；父行程（`--sentinel-tick`／`--resume-tick`）底下有睡 40 秒的替身子行程 | `sessionctl stop --window <sid>` | marker `reason=stopped_by_command`（寫入時刻早於子行程結束）；stop rc 0；之後 **60 秒**每 10 秒回讀皆無本 sid 排程；痕跡無 `relay_rearmed` | 真排程＋真行程；**對應**：已守住（RV-NMA11(09)；RV-NMA3） | 3 分 |
| E2E-NMA-10 停止但確認不了 | 15 | 排程器回讀被替身弄壞（量不到） | 同上 | stop rc≠0 並說「確認不到」 | 真行程；**對應**：已守住（RV-NMA11(10)：排程器回讀被換成量不到） | 1 分 |
| E2E-NMA-11 CI 自動修復到點 | 01,18 | 看板有逾 2 小時紅、額度足、無人開車（照 `test_ciwait_repair` 條件造沙盒） | 跑排程登記的 Action | 零啟動；痕跡 `headless_autostart_refused`；開場簡報列出該紅 | 真行程；**對應**：已守住（RV-NMA13(11)：派修判定門關／門開對照；看板紅燈由收工守門列出＝`test_headless_autostart_gate.TestCiRepair.test_stop_gate_hands_the_red_to_the_online_master`） | 2 分 |
| E2E-NMA-12 自我精進到期 | 01,19 | 沙盒 SI 帳有到期格 | 跑 `selfimproving.py patrol` | 零啟動；拒絕痕跡；開場簡報看得到「到期、由在線主控做」 | 真行程；**對應**：已守住（RV-NMA-S4；開場簡報那一半＝`test_headless_autostart_gate` 的 `test_opening_brief_says_the_due_run_is_waiting`） | 2 分 |
| E2E-NMA-13 驅動器 `OPENITEMS_HELM=autoclaude`＋花 token 檢查 | 01,20 | 沙盒 OIR 一列 auto、`env.shared` 開 helm、另一列花 token 的 `realverify` | 真 `run-driver` | 零 engine、零 claude；該列延後（不記 attempt fail、不 closed）＋通知；**同批零 token 檢查照跑** | 真排程；**對應**：已守住（RV-NMA-S2：`OPENITEMS_HELM=autoclaude`、花 token 那列轉主控；零 token 照跑＝單元 `test_a_zero_token_case_still_runs`） | 3 分 |
| E2E-NMA-14 引擎續跑排程到點 | 01,21 | 沙盒 playbook；真登記 `engine_resume_job`（開關＝1 的子行程登記，或直接呼叫排程建立） | 到點叫起 | `run_job` 不起 `autoclaude`（無 engine 行程、無 checkpoint 變動）；排程自拆；痕跡有 `no_main_agent`；開場簡報可見 | 真排程；**對應**：已守住（RV-NMA-S1） | 3 分 |
| E2E-NMA-15 只剩拒絕的排程 | 22 | 沙盒內先有 CIRepair／SI 排程 | 跑各自的安裝動詞（無開關） | 舊排程解除且沒有新登記（排程器回讀）；rc≠0 或明講拒絕 | 真排程；**對應**：部分（RV-NMA13(15)／RV-NMA-S3：安裝被拒、舊排程不被重裝、`--board-dispatch-remove` 卸除；安裝動詞本身不會順手解除舊排程；SI 沒有安裝動詞） | 3 分 |
| E2E-NMA-16 主視窗活著 | 10 | 替身視窗活著；逐字稿植入撞線、reset 已過 | `--sentinel-tick` 連跑兩次 | 兩次都零啟動、無 `probed`；哨兵仍在且 `NextRunTime` 非空；視窗行程未被動 | 真排程＋真行程；**對應**：已守住（RV-NMA9(16)） | 3 分 |
| E2E-NMA-17 額度回來、視窗不在、非人關 | 09,23 | 撞線＋reset 已過、無活視窗、無結束紀錄、已超過 45 分 | 同上，之後再手動叫一次 | 交接存在；通知**恰一次**；排程器查無；無 `probed` | 真排程；**對應**：部分（RV-NMA9(17)、RV-NMA4 已守交接／解除／通知一次；「再手動叫一次不得重複通知」由 RV-NMA14 守，現為 FAIL：產品重複通知） | 3 分 |
| E2E-NMA-18 視窗被砍（45 分內） | 13 | 觀察到活著→kill；`seen_at` 距今 < 45 分；本次開機早於 `seen_at`；有未收尾代理；額度 CONTINUE | `--sentinel-tick` 兩次 | 只開**一個互動視窗**（替身 argv 有 `-r <sid>` 且**不含 `-p`**）；第二次不重開 | 真行程（`lost_window.py` RV-LOST1 擴充）；**對應**：已守住（RV-NMA12(18)：argv 有 `-r` 無 `-p`、不重開；RV-LOST1） | 3 分 |
| E2E-NMA-19 視窗被砍（超過 45 分） | 14 | 同上但 `seen_at`＝46 分前 | 同上 | 零啟動；只通知（一次）；交接存在 | 真行程；**對應**：已守住（RV-NMA12(19)） | 2 分 |
| E2E-NMA-20 重開機過 | 14 | 同 18，但開機時刻晚於 `seen_at` | 同上 | 零啟動、只通知 | 需**開機時刻可注入的縫**；沒有就只能寫單元測試，E2E 記「未驗證」；**對應**：已守住（RV-NMA5：真 `boot_time()`） | 2 分 |
| E2E-NMA-21 量不到 | 14 | 登記目錄換成同名檔案（讀不到） | 同上 | 零啟動；痕跡 `registry_unreadable` 類原因；不得寫「視窗已死」 | 真行程；**對應**：已守住（RV-NMA12(21)） | 1 分 |
| E2E-NMA-22 冷且大／熱 | 16,17 | 沙盒逐字稿 ctx 約 39 萬、冷（時戳往前）；另一份同大小、熱 | 意外接回路徑各跑一次 | 冷 ⇒ 開新（替身 argv 無 `-r`，`route_chosen` 為 FRESH 並列出 W、r、N、c0）；熱 ⇒ `-r <sid>` | 真行程＋重放；**對應**：部分（RV-NMA12(22)：冷 ⇒ argv 無 `-r`、route=fresh，熱 ⇒ `-r`；痕跡沒有 `route_chosen` 的 W、r、N、c0 欄） | 3 分 |
| E2E-NMA-23 對照組：開關＝1 | 01 | 同 17 的狀態 | 依 §3.0 第 2 點，子行程帶開關跑 | 替身 claude **被呼叫**（證明 01／17 不是空過） | 真行程；**對應**：已守住（RV-N3 後半：開關=1 對照組，替身 claude 被呼叫） | 2 分 |
| E2E-NMA-24 開關＝1 仍擋 | 04 | (a) 人關 (b) 本 sid 有活視窗 | 同上 | 兩者皆零啟動，各有原因 | 真行程；**對應**：已守住（RV-NMA9 (24a)(24b)） | 2 分 |
| E2E-NMA-25 開關寫進檔案無效 | 03 | 沙盒 `.env` 與 `env.shared` 寫 `AUTOSDD_HEADLESS_AUTOSTART=1`，行程環境不設 | `--sentinel-tick`（狀態同 17） | 零啟動 | 真行程；**對應**：已守住（RV-NMA9(25)） | 1 分 |
| E2E-NMA-26 漏過門的新站點 | 02 | repo 臨時複本，塞一個沒過門的 `claude -p` 呼叫 | 跑靜態鎖測試檔 | rc≠0 且點名該檔；未塞時 rc 0 | 真行程（鎖對真樹複本）；**對應**：已守住（單元 `test_headless_autostart_gate.TestEverySpawnSiteIsRegistered.test_seeded_site_in_every_root_is_caught`） | 2 分 |
| E2E-NMA-27 量測參數出處 | 17 | — | 讀 `ENV_SPEC`、跑 `quota_policy.py --print-env-example` | N、c0 兩鍵在、出廠 46／107095、說明欄有量測日與樣本數 | 真行程；**對應**：部分（RV-NMA13(27)：兩鍵值與樣本數；說明欄沒有量測日） | 1 分 |
| E2E-NMA-31 **整串：週額度用完→關窗→3 天→重開** | 01,05,25～29,33 | 沙盒：撞週額度的逐字稿＋停下前訊息＋哨兵、park、CIRepair、SI、引擎各一個已登記；替身 claude | ① 人關窗（真 `SessionEnd` hook）② 各排程各叫起一次（含哨兵巡邏）③ 時間推進 3 天（資料時戳整體平移；不改系統時間）再叫一次仍存在的排程 ④ reset 改為已過、以**新 sid** 跑真 `SessionStart` hook ⑤ `handoff --ack` ⑥ 再跑一次 hook ⑦（選）一次真 `claude -p --model haiku` 驗模型看得到 | ①～③ 全程零啟動，②後回讀沒有本沙盒 sid 的哨兵／park job；④ 簡報最前段有停下時刻、兩個原因、reset「已重置」、間隔、未完成、交接路徑、第一動作；⑥ 不再出現；⑦ haiku 回覆引得出停下時刻 | 真排程＋真 hook＋重放；⑦ 花一次 haiku；**對應**：已守住（RV-NMA7，含 ⑦ 一次真 haiku） | 8～10 分 |
| E2E-NMA-32 隔 7 天、沒 ack | 27 | 同 31 ④ 前，時戳平移 7 天 | hook 連跑兩個新 sid | 兩次都顯示 | 真 hook；**對應**：已守住（RV-LASTSTOP1：隔 7 天兩個新 sid） | 1 分 |
| E2E-NMA-33 不該顯示 | 29 | (a) 舊視窗活著 (b) 已 ack (c) 同專案另一 session 做過真工作 | hook | 三者都沒有那一塊；反例 (d) 只有無人視窗跑過（本次事故那段）⇒ **要顯示** | 真 hook；**對應**：已守住（RV-LASTSTOP2 (a)(c)(d)、RV-LASTSTOP1 (b)） | 2 分 |
| E2E-NMA-34 讀不到 | 28 | 逐字稿換成讀不開的東西 | hook、`sessionctl status` | 兩處都印「讀不到」，hook rc 0，不靜默 | 真 hook；**對應**：已守住（RV-LASTSTOP2：hook 與 `sessionctl status`） | 1 分 |
| E2E-NMA-35 狀態列與耗時 | 30,31 | 同 31 ④ | `status`；hook 有無 last_stop 各量 5 次 | status 有同一行；中位差 ≤2 秒（附數字） | 真行程；**對應**：已守住（RV-LASTSTOP1：status 同行；停工功能自身耗時 5 次中位 ≤2 秒） | 2 分 |
| E2E-NMA-36 `claude -r` 舊視窗 | 32 | 舊 sid、停 3 天、大 ctx | 以舊 sid、`source=resume` 跑 hook | 有停多久、ctx、快取已冷、建議開新；hook rc 0（不擋） | 真 hook；**對應**：已守住（RV-LASTSTOP2） | 1 分 |
| E2E-NMA-37 停下前訊息 | 33 | 週額度進保留段／用完的讀數替身 | 真 hook／`sessionctl quotawall` 印訊息 | 含「可以放心關掉視窗」「重置時刻」「開新視窗會自動提示」；不含無條件的「重置後自動接續」 | 真行程；**對應**：已守住（RV-NMA13(37)） | 1 分 |
| E2E-NMA-38 快速啟動重開機 | 14 | 沙盒 marker 有 `SessionStart` 無 `SessionEnd`；`seen_at`＝本次登入前 10 分；有未收尾 tool_use；時鐘＝登入後 6 分 | `lost_window.on_patrol`，用真的 `boot_time()` | `skipped:rebooted`；零開窗；通知一次 | 真機（RV-NMA5）；**對應**：已守住（RV-NMA5） | 1 分 |
| E2E-NMA-39 讓路觀察中關窗 | 06 | 替身視窗活著且有主載具記錄；真排程器登記 park | 用排程 Action 原命令列起 `park --fire`，觀察中跑真 `SessionEnd` hook 並殺替身 | 標記 `cancelled`（`closed_by_human`）；替身 claude 零呼叫；park 排程查無 | 真排程＋真行程（RV-NMA6）；**對應**：已守住（RV-NMA6） | 4 分 |
| E2E-NMA-40 引擎續跑工作到點 | 01,21 | 沙盒有租約；`engine_resume_job.py` 登記一支沙盒工作；假 claude | 登記後 `Start-ScheduledTask` 叫起 | 登記 rc 0 且說明只會通知；到點痕跡 `handed_to_main`、無 `job_done`；`autosdd_unattended_outcome.jsonl` 末列原因含 `-m autoclaude`；工作自拆；假 claude 0 次 | 真排程（RV-NMA-S1） | 3 分 |
| E2E-NMA-41 未結項驅動器到點、項目要花 token | 01,20 | 沙盒 OIR 一列 auto（check＝`realverify` RV-L1）；有租約 | `drive` 後叫起排程 | 末事件 `convert`（`kind=work`）；無 `start`／`attempt`；排程自拆；假 claude 0 次 | 真排程（RV-NMA-S2） | 3 分 |
| E2E-NMA-42 CI 派修排程安裝被拒 | 01,22 | 沙盒工具副本；有租約 | `ci_wait.py --board-dispatch-install` | rc≠0 且輸出含 `no_main_agent`；排程器沒有任何沙盒工作；假 claude 0 次；不打 GitHub | 真行程（RV-NMA-S3） | 1 分 |
| E2E-NMA-43 自我精進巡邏到期 | 01,19 | 本 repo 帳本副本放沙盒；時刻取三天後 | `selfimproving.py patrol --dry-run` | rc 0；輸出含 `no-main-agent`、不含 `run-open`；假 claude 0 次 | 真行程（RV-NMA-S4） | 1 分 |
| E2E-NMA-44 停工簡報（事故重放） | 25～27,30,31 | 沙盒放事故逐字稿前 1603 行、關窗 marker、舊交接包（本機有才放）、一棵有未合入提交與未提交檔的工作樹 | 真 `SessionStart` hook（時鐘由包裝腳本撥）、`sessionctl last-stop`／`status`／`handoff --ack` | 畫面短版與簡報停工塊含停下時刻、週額度用完、已重置、人關視窗、間隔、未合入工作樹、`handoff --ack`；停工功能自身 ≤2 秒；隔 7 天仍在；`last-stop` 產出的紀錄含第 18、19 欄；`status` 有 `last-stop:` 行；ack 後不再出現。讀不到事故逐字稿 ⇒ ENV | 真 hook＋重放（RV-LASTSTOP1） | 1 分 |
| E2E-NMA-45 停工簡報：不該顯示、讀不到、重開舊視窗 | 28,29,32 | 同 44 的逐字稿與 marker | hook：(a) 舊視窗活著 (b) 關掉舊視窗後 (c) `source=resume` (d) 逐字稿換成打不開 | (a) 無停工塊；(b) 出現；(c) 提示是重開的舊視窗、建議改開新視窗；(d) 說「讀不到」，hook rc 0 | 真 hook（RV-LASTSTOP2） | 1 分 |
| E2E-NMA-46 模型看得到停工簡報 | 25 | 沙盒掛真 `SessionStart` hook，種事故逐字稿與 marker | 一次真 `claude -p --model haiku`，請它抄出 📌 那一行 | 回覆含「上次停在」與「週額度」 | 真 `claude -p`（RV-LASTSTOP3） | 1 分 |

E2E-NMA-01 需要本機那份真逐字稿：讀不到要回 ENV_MISSING（不得判 PASS），也**不要把它 commit 進 fixtures**（含私人對話）。

---
