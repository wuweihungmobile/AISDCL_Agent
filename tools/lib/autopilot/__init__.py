"""自動駕駛合入／推送管線（`docs/02_architecture/Autopilot_Pipeline_Design.md` §3～§5）。

- `merge.py`：`autopilot merge`（repo 外獨立 clone rebase → 略過已吸收 → 帳本尾端提交 → 載具自證 →
  基線對照 → pre-push 同款全套 → 綠才 fast-forward → 清理）。
- `carrier.py`：驗證載具（clone、`.venv` 連結、`PYTHONPATH` 注入、自證、本地狀態白名單、空間檢查）。
- `ledgersplit.py`：帳本變更自各提交剝離、集中成尾端單一提交（plumbing，不動工作樹）。
- `pushgate.py`：`autopilot push` 與 pre-push 逐 ref 的推送範圍棘輪入口。
- `redgate.py`：合入與推送問非綠守衛（`ci_wait --red-gate` 子行程）的唯一一處。
- `locks.py`／`outcome.py`：單窗口 repo 鎖；`*_VERDICT=` 末行與痕跡。

不 import 其他 tools/lib 套件（判決以子行程取資料）；`ledger_closing_guards` 為唯一例外。
"""
