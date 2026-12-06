# 四問審視 RUN-SI-019
## Q1 此頂尖專家會做那些我沒有想到的事？
- Q1-1｜領域：SRE 與無人運轉可靠度｜做法：無人 claude -p 以 is_error 結束時先分類原因，再決定續跑或停手｜機制：續跑前解析 json 終局結果的 is_error 與結束碼，把非零結束分成可重試與須人處置兩類｜座標：tools/lib/resume_route.py:211、src=cc-releases CLAUDE_CODE_DISABLE_UNCHECKED_ACTIONS_ERROR=1 to opt out｜查詢：「分類原因」＝零命中｜查詢：「is_error」＝命中不涵蓋：僅出現在其他文件的 json 欄位說明，沒有任何一處把終局錯誤依原因分流
## Q2 在哪裡找到最前沿的資料與研究結果？
- Q2-F1｜來源：cc-releases｜座標：src=cc-releases CLAUDE_CODE_DISABLE_UNCHECKED_ACTIONS_ERROR=1 to opt out｜發現：自 2.1.337 起非互動模式在 auto mode 無法檢查動作時會以錯誤結束，本 repo 無人續跑用 acceptEdits 啟動，目前不受影響，但未來改用 auto 會立即暴露
## Q3 使用哪些方法與工具？
- Q3-1｜對象：Q1-1｜方法：終局結果分類表加上受控故障注入（模擬非零結束後觀察續跑決策）｜工具：tools/lib/resume_route.py、tools/selfimproving.py、外部：Claude Code 發行說明（src=cc-releases）
## Q4 如何證明資料與改善結果是有正面影響與收斂的？
- Q4-1｜擬提案：無人續跑終局錯誤依原因分流｜指標類別：症狀：無人續跑非零終局被當成一般失敗重試｜症狀定義：tools/lib/resume_route.py:211｜反證：若採納後同類終局錯誤仍被盲目重試、或分流反而讓可重試錯誤被誤判為須人處置，即視為無效｜收斂：引 PRD 的同症狀復發定義，採納窗內同一症狀不再復發
