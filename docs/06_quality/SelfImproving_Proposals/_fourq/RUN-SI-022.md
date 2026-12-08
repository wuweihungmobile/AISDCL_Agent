# 四問審視 RUN-SI-022
## Q1 此頂尖專家會做那些我沒有想到的事？
- Q1-1｜領域：軟體品質工程｜做法：對每個判決型守衛施加語意保持變換的輸入並比對判決｜機制：變形測試要求判決不變性，同一輸入經改寫空白或排序後判決若改變即登記為判準缺陷｜座標：docs/05_development/SelfImproving_Operations_SOP.md:179｜查詢：「語意保持變換」＝零命中｜查詢：「判決不變性」＝零命中
## Q2 在哪裡找到最前沿的資料與研究結果？
- Q2-F1｜來源：cc-releases｜座標：src=cc-releases Fixed a grep or diff that was killed being reported as "No matches found" or "Files differ"｜發現：被中斷的搜尋曾被誤報為零命中，零命中這類否定結論必須與搜尋是否完整結束分開驗證
## Q3 使用哪些方法與工具？
- Q3-1｜對象：Q1-1｜方法：變形測試（metamorphic testing）｜工具：tools/selfimproving.py、tools/lib/selfimproving/fourqparse.py、外部：Claude Code 發行說明（src=cc-releases）
## Q4 如何證明資料與改善結果是有正面影響與收斂的？
- Q4-1｜擬提案：判決型守衛加入語意保持變換的變形測試｜指標類別：症狀：同一語意輸入經變換後守衛判決不一致｜症狀定義：`python tools/selfimproving.py check`｜反證：若變換後判決不一致的情形在採納後仍以同樣頻率出現於真實運轉，代表變形集合未涵蓋真實輸入差異，此做法無效｜收斂：依 PRD 的結果指標 M4 所定義的「提案被否決後同型提案再出現的次數」觀察，同型判準缺陷不再被重複提出
