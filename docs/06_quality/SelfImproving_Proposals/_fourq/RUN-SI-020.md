# 四問審視 RUN-SI-020
## Q1 此頂尖專家會做那些我沒有想到的事？
- Q1-1｜領域：遞迴自我改進評估｜做法：以互換初始與演化後的修改者，量測改進能力是否真的增強｜機制：把修改者與被修改物分開，固定被修改物比較兩種修改者的產出｜座標：src=arxiv-agents Waiting for Gödel: Do Self-Improving Agents Improve at Improving?｜查詢：「互換初始與演化」＝零命中｜查詢：「修改者與被修改物」＝零命中
## Q2 在哪裡找到最前沿的資料與研究結果？
- Q2-F1｜來源：arxiv-agents｜座標：src=arxiv-agents Waiting for Gödel: Do Self-Improving Agents Improve at Improving?｜發現：以修改者與被修改物拆分，比較初始與演化後修改者在同批目標上的產出，才能隔離改進能力
## Q3 使用哪些方法與工具？
- Q3-1｜對象：Q1-1｜方法：修改者互換對照（editor 與 target 拆分）｜工具：tools/selfimproving.py、外部：arXiv 論文 Waiting for Gödel（src=arxiv-agents）
## Q4 如何證明資料與改善結果是有正面影響與收斂的？
- Q4-1｜擬提案：以修改者互換對照評估提案者是否真的越改越會改｜指標類別：M1｜症狀定義：`python tools/selfimproving.py check`｜反證：採納後同一根因鍵連續可評估窗仍復發，則互換對照所示的改進能力不成立｜收斂：依 PRD 的「可被反證」條件與 M1 判定細則，樣本不足一律為 NOT-EVALUABLE，不算支持
