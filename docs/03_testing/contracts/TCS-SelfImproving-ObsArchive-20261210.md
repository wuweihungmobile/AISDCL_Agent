# TCS-SelfImproving-ObsArchive：觀察帳本歸檔（`obs-archive`）測試契約

> 來源：OI-20261210-008；規格依據 `docs/01_requirements/Issue_Center_PRD.md` 第 437 行（歸檔是主檔正常生命週期）與
> SelfImproving PRD NFR-SI-08-1（帳本體積門檻）。**增量新檔**：不改任何已凍結的 TCS（P0～P7、IssueCenter）；
> 動詞表／能力表的計數同步（`_HELP` 30→31、`CAPABILITY` 79→80、rw 14→15）已在各既有測試的同步站點就地更新。
> 實作＝`tools/lib/selfimproving/obsarchive.py`；測試檔＝`tools/tests/test_selfimproving_obsarchive.py`。

## 行為規則

| 規則 | 內容 | AT |
|------|------|----|
| R-OA-1 | 只搬**已結**（處置首詞 `fixed@`／`DEF-`／`merged@`／`retired`／`decided`）的最舊列，逐字、依序，ID 不改；搬到主檔 ≤ 目標位元組即停（預設 `ledger_warn_bytes × 0.9`） | AT-OA-1-1 |
| R-OA-2 | `open`／`deferred`／`proposed@` 與遷移確認列不搬；已結列用盡仍未達標 ⇒ rc 1 並說明 | AT-OA-1-2、1-9 |
| R-OA-3 | 冪等：已達標重跑零搬移；封存檔未滿 warn 線時續用同一份，列序不變 | AT-OA-1-3、1-5 |
| R-OA-4 | `--dry-run` 唯讀（不建封存檔、不動主檔） | AT-OA-1-4 |
| R-OA-5 | 與主檔同一本帳：搬進封存檔不判 `history.row_mutated`；搬走後在封存檔原地改寫或刪列仍判 FAIL | AT-OA-1-6、1-7 |
| R-OA-6 | 無人窗口（`AUTOSDD_UNATTENDED`）拒收，檔案零變動 | AT-OA-1-8 |
| R-OA-7 | 全有或全無：先寫封存檔、再寫主檔；後者失敗即還原封存檔 | 以程式結構保證（單元測試不構造寫檔失敗） |

## E2E（真 repo 副本，主控收卷時跑）

| E2E | 步驟 | 通過判準 |
|-----|------|---------|
| E-OA-1 | 在 `ledger.volume` 為 FAIL 的真帳本副本跑 `obs-archive` | rc 0；`check` 的 `ledger.volume` 不再 FAIL；`history.row_mutated` 不因搬移而 FAIL |
| E-OA-2 | `python tools/selfimproving.py issues` 取一筆被歸檔的已結 OBS | 仍在清單內（讀取端併讀 `…_archive*.md`） |
| E-OA-3 | `test_selfimproving_schedule_gate`（AT-437-5-2）、`test_selfimproving_issues`（AT-IC-06-4-1）在歸檔後的工作樹 | 綠 |
