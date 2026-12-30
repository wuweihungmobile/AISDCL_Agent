# PRD 真機案例缺口清單

PRD v2.1 裡「還沒有任何真機案例」的需求，逐條寫明要求什麼、現有案例為什麼沒驗到、建議怎麼補（2026-12-31 普查，OI-20261217-005）。
清單的真相源＝`RealVerify_Protocol/coverage_params.json` 的 `uncovered_debt`（只縮不增，機械鎖 `coverage_lock.gap_problems`）；補好一條就兩處一起拿掉。

| R 編號 | 要求 | 現有案例為什麼沒驗到 | 建議案例 |
|---|---|---|---|
| R-4.1.5-2 | 降級告警裡的姿態字面與 cap 數字必須取自同一次 decide() 的回傳 | PX04／PX16 只看 cap 與 halt 標記、PX25 只比「現在可派」，都沒驗降級告警文字隨 cap 變動 | 注入哨兵 degraded_cap、讓遙測全失效，斷言告警含該值且不含「照常放行」 |
| R-4.1.6-3 | 判決帶 expires_at＝min(量測時刻＋快取 TTL, 短窗 reset)，過期必須重算 | QW11／QW38 只驗 watch 末行有 ISO 格式 expires_at，沒驗公式、也沒驗過期重算 | 餵一筆已過期判決給消費端，斷言它重新取數而非照舊行動，並驗 expires_at 兩種來源 |
| R-4.1.6-6 | halt 標記有效期間仍照紅線四條件補量，標記只是判決輸入 | 沒有案例在 halt 標記有效時斷言仍打唯讀端點 | 放有效 halt 標記、快取過期，跑 --pace 斷言替身收到一次 GET 且判決更新 |
| R-4.1.6-7 | 主控的額度陳述須引用本回合未過期判決行，違反時 Stop 宣稱守衛出聲 | RV-L1 只證明 check_claim_provenance 掛得起來，沒驗額度判決宣稱那一族 | 逐字稿放「額度夠」但無判決行 ⇒ 真 Stop 守衛出聲；有判決行的對照組不出聲 |
| R-4.1.6-8 | 讀數量不到時（勘誤後）無標記則判 CONTINUE＋deg=unmeasured＋降級 cap 並出聲 | PX04／PX16 只驗 band=unmeasured 與 cap，沒斷言動作＝CONTINUE 與 deg=unmeasured；原文 NODISPATCH 已被 v2.1.29 勘誤取代 | 無憑證沙盒跑 quota，斷言 QUOTA_VERDICT=CONTINUE、deg=unmeasured、1≤cap≤cap_prepare |
| R-4.1.7-1 | halt 標記、趕工戳記、閂鎖、保溫帳、配速狀態寫入時都帶帳號指紋 | 沒有案例檢查新寫入的狀態檔含 account | 替身端點給帳號指紋，觸發各寫入點後逐檔斷言 account 欄 |
| R-4.1.7-2 | 憑證檔變動、逐字稿 /login、指紋改變任一成立就補量一次 | 沒有案例驗憑證檔 mtime 或 /login 觸發補量 | 改憑證檔 mtime／逐字稿塞 /login，斷言替身端點多一次請求 |
| R-4.1.7-5 | 不帶帳號的舊格式標記：補量後綁定軸低於門檻才作廢 | 沒有案例放舊格式標記 | 放無 account 的 halt 標記，低讀數作廢、高讀數保留兩臂 |
| R-4.1.7-6 | 判決行與 sessionctl status 一律顯示帳號指紋，換帳號後附作廢筆數 | PX03 只驗換帳號出聲與帳本雙鍵，沒驗 status 顯示指紋與「已作廢 n 個」 | 換帳號後跑 quota 與 status，斷言兩處有指紋、首行有作廢筆數 |
| R-4.1.7-7 | 同帳號提前重置且讀數晚於標記、低於門檻 ⇒ 標記作廢、落 quota_early_reset | 只有單元層 EarlyResetCliE2ETest（test_sessionctl_qv），沒有真機案例 | 把 AC-AC-05f 做成 realverify 案例（真行程 sessionctl quota＋沙盒標記） |
| R-4.5.6-1 | 撞線偵測與續跑要覆蓋主 session、Task subagent、workflow agent，掃整棵 subagents/ | 哨兵案例只把撞線記錄注入主逐字稿 | 撞線記錄只放在 subagents/ 子檔，斷言巡邏判 arm_reset |
| R-4.5.6-3 | 任何寫任務書的路徑都不得毀掉既有 RELAY 狀態塊 | PX09 是刪掉狀態塊看自癒，PX10 驗的是狀態塊以外不被改寫 | 對含狀態塊的任務書觸發骨架重寫，斷言 parse_relay 非空且欄位保留 |
| R-4.5.6-5 | binding 軸沒有 reset 但別軸有時，必須用最早可 reset 軸武裝喚醒 | PX23 驗週牆用週軸 reset，沒有 binding=spend／extra_usage 的情境 | 替身回 spend 100% 無 reset＋five_hour halt 有 reset，斷言排程在 five_hour reset |
| R-4.5.8-1 | 每次巡邏核對武裝戳記與排程器現查是否一致，量不到不得當漂移 | PX11 走的是 PostToolUse hook 重掛路徑，不是巡邏自檢，也沒驗「量不到」 | 刪排程後手動跑 --sentinel-tick，並另跑一臂讓排程器查詢失敗 |
| R-4.5.8-3 | 自癒在痕跡留獨立事件名 sentinel_armed_drift_healed | PX11 斷言的是 marker 的 sentinel_relatched，沒斷言本條事件名 | 同 4.5.8-1 案例加斷言事件名與 armed_drift_healed 欄 |
| R-4.5.9-2 | patch 落 checkpoint 目錄、檔名含 agent／時間／short_sha，並附 .sha256 側檔 | PX12 只用 dirty-*.patch 萬用字元找檔，沒驗檔名組成與側檔 | PX12 加驗檔名格式、short_sha＝救援前 HEAD、.sha256 存在 |
| R-4.5.9-3 | checksum 用 SHA-256 且必須重新開檔讀回驗證 | 沒有案例讓寫出的 patch 與期望 checksum 不符 | 寫入後截斷 patch，斷言判驗證失敗 |
| R-4.5.10-2 | 確認不了 reset 時掛回零成本巡邏，不是終止（花費上限等例外叫人） | PX33 只驗探針逾時回「未開」，沒驗事後重新武裝巡邏 | 量不到 reset 走續跑入口，斷言哨兵排程有下次時間、狀態非終態 |
| R-4.5.10-3 | 巡邏間隔只准調小、自我解除門檻必須大於一個額度窗 | 只有 test_context_budget_guard 的方向鎖，屬常數不變式 | 由主控裁決是否需要真機案例（偏文件／常數性） |
| R-4.5.12-1 | 任何機制訊息不得要求人做可代決的動作（不得結束在「請手動」） | 沒有案例掃訊息；反而 RV-OW1 docstring 仍斷言 ack 輸出寫「請手動關閉舊視窗」 | 真跑各失敗路徑收集輸出，斷言不含「請手動／請您／請人」；並覆核 RV-OW1 |
| R-4.5.12-3 | 提問只限 [IRREVERSIBLE]／[COST]／[K1] 三類，其餘 PreToolUse 阻斷 | RV-SUP02／03 驗的是「在飛代理時擋、無在飛放行」（REQ-SUP），沒驗類別標籤 | 真 hook 餵四種 AskUserQuestion payload：三類放行、無標籤阻斷 |
| R-4.5.12-4 | 提問期間到達的事件，回覆後以有效期重算 | 只有 CP::QuotaVerdictClaimTest 單元 | 逐字稿放判決行→AskUserQuestion 結果→額度陳述，斷言 Stop 守衛出聲 |
| R-4.5.12-5 | 不得用 harness 的 askUserQuestionTimeout 取代類別閘 | 否定式／文件性條款，原文：「它不是本節的機制，不得以「已設逾時」取代 R-4.5.12-3 的類別閘」 | 併入 4.5.12-3 案例，斷言設定檔未以逾時代替 |
| R-4.5.13-2 | kind=human 必帶封閉理由集，缺或錯 rc 2 | IW4 只看落帳列的 human_reason=permission，沒驗缺／錯理由被拒 | 真 openitems open／convert 缺理由與錯理由各一，斷言 rc 2 |
| R-4.5.13-7 | （登記未實作）閒置主控的積壓由無人窗口接手 | 原文「登記未實作」；且 R-4.5.17-1／-7 已禁止起無人視窗、改由在線主控承接 | 由主控裁決是否視為已被取代 |
| R-4.5.14-8 | 近 30 天每筆紅 run 有成因類別與單號，由唯讀普查輸出 | 沒有案例跑該普查；母體限定已被 R-4.5.14-33 取代（原文「取代 -8、-23、-29、-30 的母體限定」） | 對凍結樣本跑普查斷言類別覆蓋率 |
| R-4.5.14-12 | 乾淨環境差須先重現成立才改固定姿態 | 流程紀律，原文「重現成立的姿態才成為合入全套的固定姿態並登記缺陷，未重現者登記為理論洞」 | 由主控裁決（偏流程性） |
| R-4.5.14-14 | main 上未被後代取代的紅 run 由 --heal-red 重跑一次 | 沒有案例（TCS E2E-CI-15 未做成 realverify）；範圍限定已被 R-4.5.14-36 取代 | 重放 gh 跑 --heal-red --dry-run 斷言分類與動作 |
| R-4.5.14-15 | 重跑仍紅要列出修復提交或「尚未修復」 | 沒有案例；R-4.5.14-35 原文「取代 -15、-23、-28、-30」 | 併 heal-red 重放案例 |
| R-4.5.14-16 | autopilot push 判綠後自動 heal 並在末行附 heal= | 沒有案例斷言 heal= 欄位 | 重放紅歷史跑 push 收尾，斷言末行 heal= 且 heal 失敗不改結局 |
| R-4.5.14-17 | 彙總 job 跑在不稀缺 runner（ubuntu-latest） | 靜態 workflow 設定，沒有案例 | 靜態讀 workflow 斷言彙總 job 的 runs-on |
| R-4.5.14-18 | 容量紅超過即時上限後退避重跑，24 小時仍紅升人工 | TCS E2E-CI-19 沒有對應 realverify 案例；範圍限定已被 R-4.5.14-36 取代 | gh 重放＋預種痕跡跑 --heal-red 斷言退避步數 |
| R-4.5.14-19 | OIR CI 驅動器到點時容量類重跑、真缺陷不重跑 | TCS E2E-CI-20 沒有對應 realverify 案例 | 真 ci_wait --once 重放兩臂 |
| R-4.5.14-20 | main 紅超過門檻由 watch 以 ci_red 叫醒主控且不重複 | TCS E2E-CI-21 沒有對應 realverify 案例 | 真 sessionctl watch＋gh 重放斷言 WATCH_VERDICT=ci_red |
| R-4.5.14-21 | 分片彙總的平台鍵取自分片紀錄，缺或不一致即紅 | 只有彙總腳本單元層 | 餵不一致的分片紀錄給彙總入口斷言紅 |
| R-4.5.14-22 | 排程清理以 OIR 帳本事實辨識合法驅動器排程 | 沒有案例讓清理面對未結 OI 的排程 | 沙盒帳本一列未結、真排程後跑清理，斷言保留；結案後清掉 |
| R-4.5.14-23 | 超過門檻的紅必須對得到負責狀態，否則 red-audit 判無主紅並推回 | TCS E2E-CI-24 沒有對應 realverify 案例；逐筆狀態部分被 R-4.5.14-35 取代 | 重放三紅祖先鏈跑 --red-audit |
| R-4.5.14-25 | macOS 連續兩次容量取消改道 Intel runner 重跑一次 | TCS E2E-CI-25 沒有對應 realverify 案例 | gh 重放兩次容量取消，斷言恰一次 workflow run 改道 |
| R-4.5.14-26 | 重跑轉綠視為偶發，首次即立追因項 | TCS E2E-CI-26 沒有對應 realverify 案例；原文「取代 -26」見 R-4.5.14-37 | gh 重放 attempt1 紅、attempt2 綠跑 --heal-red |
| R-4.5.14-27 | 紅 run 普查與重跑共用容量取消判準 | 沒有案例跑普查的容量分類 | 同 4.5.14-8 普查案例加容量取消樣本 |
| R-4.5.14-28 | 「有主」不得靠死狀態撐住，自癒鏈不得只靠互動 session | 沒有案例；R-4.5.14-35 原文「取代 -15、-23、-28、-30」 | 併 red-audit 案例加過期 claim 臂 |
| R-4.5.14-29 | 紅燈主防線是 GitHub 上的 ci-red-guard，不依賴本機 | RV-AP-CI23 的模組名為 redguard 但驗的是預跑；沒有案例驗守護 workflow 本身（E2E-CI-27～29 未做成案例） | 以重放 gh 跑守護入口：容量紅只重跑、真缺陷開單、讀不到 rc 3 |
| R-4.5.14-30 | 仍紅無人負責者寫進唯一一張追蹤 Issue | 沒有案例；R-4.5.14-38 原文「取代 -30、-31、-32」 | 併守護入口案例 |
| R-4.5.14-32 | SessionStart 簡報固定一行 main CI 燈號 | 沒有案例驗簡報那一行；R-4.5.14-38 原文「取代 -30、-31、-32」 | 真 SessionStart hook 斷言燈號行、快取缺席不阻塞 |
| R-4.5.14-36 | 可重跑者一律重跑（含取消），第 25 天前發出過 | RV-AP-CI32 跑 --board-tick 會重跑但沒斷言重跑行為 | 重放含取消 run 跑 --board-tick 斷言每筆有重跑紀錄 |
| R-4.5.14-38 | 固定 Issue、開窗簡報、CLI 讀同一份清單，全綠顯示 0 與時間 | CI34 只驗過期燈號與新鮮看板 rc 0，沒比三處一致 | 同一看板重放下比對 Issue 內文、簡報、CLI 三處 |
| R-4.5.14-40 | 14 天非綠率量測（目標低於 3%） | 觀察量測條款，沒有案例 | 做成 observe 案例：到期後跑量測指令 |
| R-4.5.14-42 | 帶 CI-Fix 的提交要讓原紅 job 重跑，綠了放行 | 沒有案例驗 CI-Fix 尾行路徑 | 真 git＋重放 gh，帶 CI-Fix 的候選：job 綠放行、紅擋下 |
| R-4.8-20 | 執行中累計 token 到上限或剩餘低於保留立刻停成可續做 | EA14 驗的是起跑前放不下，EA06 是供應商回 2056；沒有途中停的案例 | 假供應商逐則回大 usage，斷言判決 budget 且可 resume |
| R-4.8-28 | 主控派工先查路由，能派外部模型就派 | 行為紀律，TCS §12.1 的反例是「文件審查（CLAUDE.md 段）」；EA09 驗路由輸出不驗主控派工 | 由主控裁決（偏流程性） |
