#!/usr/bin/env python3
"""ADR-XPLAT-001 §4.3 的 C1／C2 機械鎖（R60 ARCH-R60-05 ⑤ 的根治）。

🔴 本檔刻意寫成 `unittest.TestCase` 類別風格：根層四道閘門（`tools/run_root_unittests.py`
＋ pre-push root-infra leg ＋ `root-infra-ci.yml` ＋ 兩份 compat-ci）走的是 **unittest
discover**，pytest 函式風格的測試檔會被**整檔零收集**（R60 Scan-C 的 C-01 就是這個病）。

史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§1。

三件事（對應 ADR §4.3.4 逐字列的三點）：
  1. **判準與 ADR 散文雙向綁定**（`TestCriterionIsBoundToAdrProse`）：判準字樣與基線 ID 上界
     都不是本檔自己編的，是從 ADR §4.3.1／C2／§4.3.4 的句子裡**抽出來**再與本檔常數互相
     比對。ADR 改字而程式沒跟（或反之）→ 紅，並印出兩邊差集。這是為了避免本 repo 已犯過的
     「散文與程式各走各的」。
  2. **硬擋新列**（`TestHardBlockOnUnwaivedRows`）：落入 §4.3.1 而 C1／C2 未滿足的帳本列
     一律紅，逐列指名缺哪一項。合法出口有兩個：補齊條件，或依 §4.3.3 把狀態降為
     `partial@R<n>（§4.3 條件未滿足）`——**後者不需要任何豁免登記**。
     掃描面＝**帳本家族全檔**（主檔＋全部 archive，枚舉一律用 `archive_defect_log._family_files()`
     這個家族 SSOT）。WHY 見下方「射程」段：只掃主檔時「新增違規列＋同輪歸檔」可整條繞過。
  3. **具名基線豁免（grandfathered）＋三道防永久化自檢**（`TestBaselineWaiverHygiene`
     ＋ `TestShrinkOnlyRatchet`）。

🔴 為什麼採「具名基線豁免 ＋ 只對新列硬擋」而不是一上線就全紅（本檔最重要的設計說明）：
  本 ADR 是 R60 才寫成的，而落入 §4.3.1 的列大多在它之前（2026-07-09～07-26）就已判定；
  更關鍵的是 **C2 這條規則本身是 R60 寫 ADR 時，從 `DEF-101-056`／`057` 的既有寫法反推
  成明文的**——那批舊列成立時世界上還沒有這條要求，缺 C2 是規則追溯適用，不是當時漏辦。
  若鎖一上線就對全部舊列翻紅，下一個人會直接把鎖關掉／加 `@skip`，那道鎖就等於沒加，
  而且會連「硬擋新列」這個真正的價值一起賠掉。
  所以：舊列以**具名清單**登記（每筆必附「為何當時沒滿足」與「承接者」），新列一律硬擋。
  史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§2。

另加一組**標的是 `ADR-XPLAT-002` §9.1 與 `CrossPlatform_Scan_Dimensions.md`〈常設自檢〉**的
常設不變式（`TestSection91*` 三類，R67 round 2 SA-R67-03 的落地）：那兩處把跨平台三項頭號
架構異動的防回流判準寫成 grep 指令，卻**零可執行消費者**（注入違規形態後全 repo 綠燈）。
本檔是 §9.1 末段**具名指派**的承接容器。細節見檔內「ADR §9.1／掃描維度 常設自檢（SC-*）」段。

射程（scope，round 3 新增；SA-R60R2-04）：
  · **ADR 落地後的新列（ID > `_BASELINE_ID_CEILING`）＝家族全檔硬擋，且不接受任何豁免登記。**
    WHY：落入 §4.3.1 的列典型狀態是 `wontfix`，而 `tools/archive_defect_log.py` 判準① 對
    `wontfix` 是**允許搬遷**的 ⇒ 只掃主檔時，「新增一筆違規列＋同輪把它歸檔」可以完整繞過
    硬擋。把掃描面擴到家族全檔後這條路關掉。
  · **ADR 落地前的舊列**：在主檔者要嘛合規、要嘛具名登記（＝上面那張表）；已歸檔者不在射程。
  · SA 劃界誠實記錄：史料搬至 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈九〉L12。

判準邊界（誠實劃界，勿超譯——同 `test_defect_id_reference_integrity.py` 已劃的同型邊界）：
  ✅ C1 保證「該 `DEF-ID` 出現在 `ONBOARDING.md` §9 區段內」＝追溯鏈存在。§9 的表列與其
     下方「對應缺陷帳本」註腳都算——`DEF-101-003`／`004` 的 ID 就只寫在註腳裡，這是 §9
     既有的記法，也是 ADR C1 逐字點名的正例，判準必須容納它。
  ❌ 不保證那一列描述的就是同一個缺口（語意對應是人審責任）。
  ❌ C2 只保證「重新評估／屆時」字樣在，不保證那句觸發條件寫得好、寫得對。
  ❌ **ADR 落地前的 archive 列不在射程**（見上）。因此把一筆**已具名豁免的舊列**歸檔，會讓
     它離開射程並連帶要求刪掉登記——對已 grandfather 的列這是等價交換、不是新破口；但對
     **新列**歸檔無效（仍硬擋）。
  ❌ **ID 上界擋不住「兩個欄位同時造假」**：回填一個未用過的舊號碼、且把發現日期也填成上界
     列當天或更早，仍可繞過（鎖另以上界列自身的發現日期作輔助判準，只擋「舊號碼＋晚日期」
     這半）。要繞過得同時偽造帳本主鍵與日期，那在 diff 與 `check_defect_log_crossref.py`
     面前不是靜默動作。
     🔴 **這個繞道的可觸達性不是理論**（round 3 SD-R60R3-06 以生產物件實算）：
     **上界以下的未使用號碼現查即有**一批空號可用，不需要任何運氣——SD 逐一驗過三種構造：
     (i) 只回填空號＝綠（設計上放行）；(ii) 空號＋不晚於上界列的日期＝**綠，雙欄位造假成立**；
     (iii) 空號＋誠實日期＝紅（輔助判準擋掉單欄位造假那一半）。
     擋住它的是**可見度**不是稀缺性：光加一筆豁免登記還不夠（`test_baseline_waivers_are_not_stale`
     會把找不到對應 §4.3.1 標的的登記判為多餘而紅），必須連帶在帳本偽造一列，那是刻意動作、
     diff 上看得見。空號的**數量與號碼由 `unused_ids_below_ceiling()` 現算**，刻意不寫進這段
     散文——寫了就是下一個 stale 站點（帳本開新號就會少一個），而且會立刻被本檔自己的
     `TestThisLockObeysItsOwnNoHardcodedCountRule` 判為犯規；這段措辭與現況是否同步由
     `TestIdCeilingBypassReachabilityIsLive` 雙向機械綁定。
  ❌ **兩道棘輪都只保證「淨額不惡化」，不保證每一列在每個時點與磁碟逐字相符**：常數棘輪比的
     是簽入本檔的凍結常數（R67 round 2 起整條 git 依賴已移除，不再有「首個 commit 空轉」
     那個舊形態），行數棘輪比的是 `_FROZEN_GUARD_LINES` 這張表的**總量**——淨額為零的
     「A 減 B 增」對調兩者都不會說話（見 `guard_line_problems` 的誠實劃界段）。
     兩者的鑑別力皆以合成注入永久釘住，不依賴工作樹當下剛好處於哪個狀態。
  ⚠️ **不要因為這道鎖是綠的就以為 §4.3 已被完全保證。**

執行：python tools/run_root_unittests.py
      python -m unittest discover -s tools/tests -p test_adr_xplat001_c1c2_lock.py -v
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import re
import sys
import unittest
from _temp_scope import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import NamedTuple
from unittest import mock

_HERE = Path(__file__).resolve()
_REPO = _HERE.parents[2]
sys.path.insert(0, str(_REPO / "tools"))

# 帳本列的切格判準（跳脫 pipe 感知）與**帳本家族枚舉**一律用歸檔工具的 SSOT，不自寫第二份
# ——R60 SA 複審實測 naive `split('|')` 會把含 `\|` 的列誤判成 8~9 欄（帳本真有這種列）；
# 家族枚舉另有 ARCH-R60-09 的明文批評「一個 finding 一支鎖、掃描面各自為政」，故 `_family_files()`
# 是家族 SSOT，本檔只 import、不另寫 glob。
import archive_defect_log as ADL  # noqa: E402

_LEDGER = _REPO / "docs" / "06_quality" / "AutoSDD_Defect_Log.md"
MAIN_LEDGER_NAME = _LEDGER.name
_ONBOARDING = _REPO / "ONBOARDING.md"
_ADR = (_REPO / "docs" / "04_planning" / "ADR"
        / "ADR-XPLAT-001-copy-on-evolve-frozen-baseline-backport.md")

# ---------------------------------------------------------------- 判準常數（與 ADR 散文雙向綁定）
# 這三組字樣的**唯一權威來源是 ADR §4.3.1／C2 的句子**；`TestCriterionIsBoundToAdrProse`
# 會把 ADR 那幾句話裡的字樣抽出來與這裡逐字比對，任一邊被改動都會紅。
_FROZEN_TOKENS = ("凍結版", "凍結基線")
_WONTFIX_TOKENS = ("不回補", "wontfix")
_REEVAL_TOKENS = ("重新評估", "屆時")

# 帳本《格式定義》的欄位順序。這個 tuple 就是本檔對欄序的唯一宣告（原本是一行散文註解，
# 而散文與寫死索引之間沒有任何機械關係）：`TestHardBlockOnUnwaivedRows::
# test_column_indices_agree_with_the_real_ledger_header` 會把它與**主檔表頭現查**逐字比對，
# 並驗證下面每個索引常數確實指到它該指的欄名，兩邊漂移即紅。
# 🔴 第四欄逐字是 `現象與證據（file:line）`——被取代的那行散文註解寫的是「現象與證據」，
# 與磁碟上的真表頭**不符**。這道新斷言落地的第一次執行就把它抓出來（在真實資料上、非合成
# 情境），如實記錄：那正是「散文複本沒有機械關係就會靜默過期」的又一個現行樣本。
_COL_HEADERS = (
    "ID", "發現日期", "發現情境", "現象與證據（file:line）", "嚴重度", "分流去向", "狀態",
)
_N_COLS = 7
_IDX_ID, _IDX_DATE, _IDX_TRIAGE, _IDX_STATUS = 0, 1, 5, 6

# §4.3.3 的合法降級出口：狀態寫 `partial@R<n>` 且明示掛在 §4.3。
_PARTIAL_RE = re.compile(r"partial@R\d+")
_SECTION_43_MARK = "4.3"

# ONBOARDING §9 區段邊界（抽不到就 fail-loud，絕不靜默退化成空字串或全檔——
# 前者會讓所有列一起紅、後者會讓所有列一起假綠，兩種都是壞的失敗模式）。
_SEC9_HEAD = "## 9. "
_SEC9_END = "## 10."
# ADR §7「未結落差」區段邊界（provisional 登記必須在那裡有具名承接列）。
_ADR_SEC7_HEAD = "## 7. "
_ADR_SEC7_END = "## 8."

# 反空轉下限：帳本掃描面崩塌（正則寫壞／路徑錯／檔案被清空）時 fail-loud，不會靜默
# 「零違規」假綠。
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§3。
_MIN_FAMILY_ROWS = 665


class Row(NamedTuple):
    """帳本一列的取用視圖（只留判準要用的欄位）。"""

    def_id: str
    date: str
    triage: str
    status: str
    lineno: int


class Finding(NamedTuple):
    """家族掃描的一筆結果：這列住在哪一份檔、未滿足哪些條件。"""

    source: str
    row: Row
    unmet: frozenset[str]


class Waiver(NamedTuple):
    """基線豁免登記：豁免了哪幾項、為何當時沒滿足、由誰承接。"""

    waived: frozenset[str]
    why: str
    owner: str


_ID_KEY_RE = re.compile(r"^DEF-(\d+)-(\d+)$")


def _id_key(def_id: str) -> tuple[int, int]:
    """帳本 ID 的排序鍵（`DEF-<輪次>-<流水號>`，見帳本《格式定義》）。

    輪次號與流水號都隨時間單調遞增，故 `(輪次, 流水號)` 的字典序即「誰比較新」。
    這是本檔基線上界之所以能與日曆脫鉤的物理前提。
    """
    m = _ID_KEY_RE.match(def_id)
    if m is None:
        raise ValueError(f"非帳本 ID 形態：{def_id!r}（格式定義＝DEF-<輪次>-<流水號>）")
    return int(m.group(1)), int(m.group(2))


def _synthetic_id(round_no: int, seq: int) -> str:
    """組出「保證不是引用真實缺陷」的合成 ID，**刻意不在原始碼留字面**。

    `tools/tests/test_defect_id_reference_integrity.py` 會 `git grep --untracked` 全庫的
    DEF-ID 引用並要求每一個都在帳本家族有對應主鍵列，寫死合成號會讓那道鎖翻紅
    （本檔初版就是這樣被它抓到十幾處的——那道鎖有牙，如實記錄）。
    """
    return f"DEF-{round_no:02d}-{seq:03d}"


_OLD_ROW_C2_RETRO = (
    "R60 前的舊列：C1 已滿足（§9 表列／註腳逐字點名本 ID）。C2「必須寫出重新評估觸發條件」"
    "這條規則是 R60 寫 ADR-XPLAT-001 時，從 DEF-101-056／057 的既有寫法**反推**成明文的，"
    "本列成立時尚不存在此要求 ⇒ 缺 C2 是規則追溯適用的結果，不是當時漏辦。"
)
# 🔴 承接者一律寫成「承接輪次：**未指派**」＋可執行的觸發點：本輪新訂的硬規則②
# （`docs/06_quality/CrossPlatform_Scan_Dimensions.md`：任何 deferred／backlog 必須指向一個
# 存在的輪次或明確標為「未指派」）。round 2 寫的「下次觸及本列的輪次」是**非具名輪次**，
# 既不是存在的輪次也沒明標未指派，正是該規則要擋的形態。
_OLD_ROW_C2_OWNER = (
    "承接輪次：**未指派**（本登記無專屬承接輪；觸發點＝任何輪次下次觸及本列時，"
    "在分流或狀態欄順手補一句觸發條件——一行字，非專案級工作——並刪除本登記；"
    "stale 自檢會在補完的同時指名要刪的是哪一筆）"
)

# ---------------------------------------------------------------- 具名基線豁免（shrink-only）
# 🔴 加一筆進來之前先讀本檔檔頭「為什麼採具名基線豁免」那一段，以及：
#    ① 你的列若是 `_BASELINE_ID_CEILING` 之後才開的，**加不進來**（上界自檢會紅）；
#    ② 你有一條不需要任何豁免的合法出口＝ADR §4.3.3：狀態改寫成
#       `partial@R<n>（§4.3 條件未滿足）`。請走那條。
#
# `_BASELINE_ID_CEILING`＝ADR-XPLAT-001 落地前的最後一筆帳本列（R59 收尾列；下一號起就是
# R60＝落地本 ADR 的那一輪）。它同時寫在 ADR §4.3.4 並由本檔雙向比對，改一邊即紅。
# 兩個常數都只准往下改，由 `TestShrinkOnlyRatchet` 對 HEAD 版本機械比對（不是人審慣例）。
_BASELINE_ID_CEILING = "DEF-101-526"
_MAX_BASELINE_ENTRIES = 2

_BASELINE_WAIVERS: dict[str, Waiver] = {
    # R74／DEF-101-324 兩次刪登記沿革搬至 Guard_Line_History.md〈R185 淨減法搬遷〉 round-label-ok
}

# R60 兩列不在上表（DEF-101-534／552）：Guard_Line_History.md〈R185 淨減法搬遷〉 round-label-ok


# ---------------------------------------------------------------- 判準本體（純函式，可直接呼叫）
def row_cells(line: str) -> list[str]:
    """把帳本表格列切成「位置對齊」的欄位串列（首尾的空格子已去掉，中間**不**丟）。

    切欄一律委派閘門 SSOT `ADL.gate._row_cells()`——它**保留空欄**，正是本鎖要的語意
    （判準讀的是分流去向欄與狀態欄的位置，中間任一欄留空而被濾掉就整排左移、改讀別欄）。
    本函式只負責去掉首尾那兩個空片段（`| a | b |` 切出 `['', 'a', 'b', '']`），讓索引與
    `_COL_HEADERS` 的欄序 0-based 對齊；`_row_cells()` 之所以保留首尾片段，是為了讓切片數
    能直接與表頭比對做 arity 檢查（那是閘門那一側的需求，不是本鎖的）。

    🔴 這裡**曾**寫成 `ADL._CELL_SPLIT_RE.split(line)` 再自行 strip，理由是當時上游的
    `ADL._cells()` 會用 `if c.strip()` 丟掉空欄、不能用，所以只借它的正則零件、不借它的
    函式。Pkg-P7 把 `_cells()`／`_CELL_SPLIT_RE` 一併收斂進閘門後，那個名稱在本檔懸空、
    根層全套於 import 期整批翻紅（`DEF-101-581`）。現在改為消費上游的**函式**而不是它的
    零件：`_row_cells()` 早已被 `DEF-101-580` 修成保留空欄，當初繞開它的唯一理由已經不
    存在，於是「自己再切一次」這個中間層可以整個拿掉——引用面愈少零件，愈不容易被上游
    重構打斷。等價性（與修前語意逐列相同）與空欄鑑別力見
    `TestCriterionHasTeethOnSyntheticInput::test_an_empty_cell_neither_hides_nor_shifts_the_row`。
    """
    return ADL.gate._row_cells(line)[1:-1]


def ledger_rows(text: str) -> dict[str, Row]:
    """解析帳本文字，回傳 `{DEF-ID: Row}`（只收欄數正確的表格列）。"""
    out: dict[str, Row] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not ADL.gate._ROW_RE.match(line):
            continue
        cells = row_cells(line)
        if len(cells) != _N_COLS:
            continue
        def_id = cells[_IDX_ID]
        if not ADL.gate._ID_RE.fullmatch(def_id):
            continue
        out[def_id] = Row(
            def_id=def_id,
            date=cells[_IDX_DATE],
            triage=cells[_IDX_TRIAGE],
            status=cells[_IDX_STATUS],
            lineno=lineno,
        )
    return out


def _has_any(text: str, tokens: tuple[str, ...]) -> bool:
    return any(tok in text for tok in tokens)


def falls_into_adr_431(row: Row) -> bool:
    """ADR §4.3.1 逐字：分流欄**或**狀態欄**同時**出現「凍結版／凍結基線」與「不回補／wontfix」。"""
    return any(
        _has_any(cell, _FROZEN_TOKENS) and _has_any(cell, _WONTFIX_TOKENS)
        for cell in (row.triage, row.status)
    )


def satisfies_c1(def_id: str, onboarding_section_9: str) -> bool:
    """C1：該 DEF-ID 在 `ONBOARDING.md` §9 區段內被點名（表列或註腳皆算，見檔頭邊界）。"""
    return def_id in onboarding_section_9


def satisfies_c2(row: Row) -> bool:
    """C2：分流欄或狀態欄寫出重新評估的觸發條件（字樣＝「重新評估／屆時」）。"""
    return any(_has_any(cell, _REEVAL_TOKENS) for cell in (row.triage, row.status))


def downgraded_per_adr_433(row: Row) -> bool:
    """§4.3.3 的合法出口：狀態已降為 `partial@R<n>（§4.3 條件未滿足）`。"""
    return bool(_PARTIAL_RE.search(row.status)) and _SECTION_43_MARK in row.status


def unmet_conditions(row: Row, onboarding_section_9: str) -> frozenset[str]:
    """回傳該列未滿足的條件集合；已依 §4.3.3 降級者視為無未滿足項。"""
    if downgraded_per_adr_433(row):
        return frozenset()
    unmet = set()
    if not satisfies_c1(row.def_id, onboarding_section_9):
        unmet.add("C1")
    if not satisfies_c2(row):
        unmet.add("C2")
    return frozenset(unmet)


def audit(ledger_text: str, onboarding_text: str) -> dict[str, frozenset[str]]:
    """單一份帳本文字的判準結果；**落入者一律入表**（合規者值為空集合）。"""
    sec9 = onboarding_section_9(onboarding_text)
    return {
        def_id: unmet_conditions(row, sec9)
        for def_id, row in ledger_rows(ledger_text).items()
        if falls_into_adr_431(row)
    }


def audit_family(family: list[tuple[str, str]], onboarding_text: str) -> dict[str, Finding]:
    """家族全檔的判準結果 `{DEF-ID: Finding}`；家族內若有重複 ID 以先出現者為準
    （`_family_files()` 把主檔排在最前，故主檔優先）。"""
    sec9 = onboarding_section_9(onboarding_text)
    out: dict[str, Finding] = {}
    for name, text in family:
        for def_id, row in ledger_rows(text).items():
            if def_id in out or not falls_into_adr_431(row):
                continue
            out[def_id] = Finding(name, row, unmet_conditions(row, sec9))
    return out


def family_row_index(family: list[tuple[str, str]]) -> dict[str, tuple[str, Row]]:
    """`{DEF-ID: (檔名, Row)}`（同 `audit_family`：主檔優先），供孤兒／上界錨點查詢。"""
    out: dict[str, tuple[str, Row]] = {}
    for name, text in family:
        for def_id, row in ledger_rows(text).items():
            out.setdefault(def_id, (name, row))
    return out


def family_row_total(family: list[tuple[str, str]]) -> int:
    """家族全檔解析出的帳本列總數（反掃描面崩塌用；不去重，逐檔相加）。"""
    return sum(len(ledger_rows(text)) for _, text in family)


def is_post_adr(def_id: str) -> bool:
    """該列是否是 ADR 落地**之後**才開的（＝ID 超過基線上界）。"""
    return _id_key(def_id) > _id_key(_BASELINE_ID_CEILING)


def hard_block_offenders(
    result: dict[str, Finding], waivers: dict[str, Waiver]
) -> dict[str, Finding]:
    """回傳應被硬擋的列（見檔頭「射程」段的兩層規則）。

    · ADR 落地後的新列（家族任一份檔）：條件未滿足即擋，**豁免登記對它無效**
      ——這正是「新增違規列＋同輪歸檔」繞道面被關掉的地方。
    · ADR 落地前的舊列：只有住在帳本**主檔**且未具名登記者才擋；已歸檔者不在射程。
    """
    offenders: dict[str, Finding] = {}
    for def_id, finding in result.items():
        if not finding.unmet:
            continue
        if is_post_adr(def_id):
            offenders[def_id] = finding
        elif finding.source == MAIN_LEDGER_NAME and def_id not in waivers:
            offenders[def_id] = finding
    return offenders


def baseline_admission_problems(
    waivers: dict[str, Waiver], index: dict[str, tuple[str, Row]]
) -> list[str]:
    """回傳「結構上不得入表」的登記；空清單＝全部登記都是 ADR 落地前的舊列。

    主判準＝ID ≤ `_BASELINE_ID_CEILING`（與日曆脫鉤，見檔頭 (b)）。
    輔助判準＝發現日期不得晚於上界列自身的發現日期（**從帳本現查，不寫死日期常數**），
    用來擋「回填一個未用過的舊號碼」這種繞法的一半；兩個欄位都造假仍可逃過（檔頭邊界已載）。
    """
    if _BASELINE_ID_CEILING not in index:
        return [
            f"基線上界 {_BASELINE_ID_CEILING} 在帳本家族查無此列——上界失去錨點，"
            "本鎖拒絕在無法驗證上界的情況下放行任何登記"
        ]
    ceiling_key = _id_key(_BASELINE_ID_CEILING)
    ceiling_date = index[_BASELINE_ID_CEILING][1].date
    problems: list[str] = []
    for def_id in sorted(waivers, key=_id_key):
        if _id_key(def_id) > ceiling_key:
            problems.append(
                f"{def_id}：ID 超過基線上界 {_BASELINE_ID_CEILING} ⇒ 這是 ADR 落地後才開的列，"
                "結構上不得入表"
            )
            continue
        entry = index.get(def_id)
        if entry is not None and entry[1].date > ceiling_date:
            problems.append(
                f"{def_id}：ID 雖在上界內，但發現日期（{entry[1].date}）晚於上界列"
                f" {_BASELINE_ID_CEILING}（{ceiling_date}）⇒ 疑似回填未用號碼的新列"
            )
    return problems


# 檔頭邊界①（「ID 上界擋不住雙欄位造假」）對**可觸達性**的揭露錨點。
# `TestIdCeilingBypassReachabilityIsLive` 以雙條件把這句話與 `unused_ids_below_ceiling()`
# 的現查結果綁在一起：空號還在就必須留著這句、空號用光就必須改寫它。
_REACHABILITY_DISCLOSURE = "上界以下的未使用號碼現查即有"


def unused_ids_below_ceiling(index: dict[str, tuple[str, Row]], ceiling: str) -> list[str]:
    """`ceiling` 同一輪次底下、帳本家族**從未使用過**的流水號（由小到大）。

    兩個用途：
      ① 注入測試需要「一個保證不撞到真實列的上界內號碼」時現查取號——寫死號碼會被長大的
         帳本用掉（`test_baseline_admission_also_rejects_a_back_numbered_late_row` 初版就
         撞上過真實列）。
      ② 讓檔頭邊界①「ID 上界擋不住兩個欄位同時造假」那句話的**可觸達性是活的**：空號有
         幾個、是哪幾個，由本函式現算，一律不寫進散文（round 3 SD-R60R3-06）。

    號碼字串一律交給 `_synthetic_id()` 組（它就是本檔的 ID 格式器）。此處組出來的號碼
    依定義是帳本家族查無的空號，所以仍然不構成對任何真實缺陷的引用——
    `test_defect_id_reference_integrity.py` 的全庫 DEF-ID 稽核不會被它踩到。
    """
    round_no, ceiling_seq = _id_key(ceiling)
    return [
        sid
        for sid in (_synthetic_id(round_no, n) for n in range(1, ceiling_seq))
        if sid not in index
    ]


def _slice_section(text: str, head: str, end: str, what: str) -> str:
    """抓 `head` 起、`end` 止的區段；抓不到就丟例外（不得靜默回空字串或全檔）。"""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith(head)), None)
    if start is None:
        raise RuntimeError(f"找不到 {what} 的起始標題 {head!r} — 判準來源已失效，拒絕靜默通過")
    stop = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(end)), None)
    if stop is None:
        raise RuntimeError(f"找不到 {what} 的結束標題 {end!r} — 判準來源已失效，拒絕靜默通過")
    return "\n".join(lines[start:stop])


def onboarding_section_9(onboarding_text: str) -> str:
    return _slice_section(onboarding_text, _SEC9_HEAD, _SEC9_END, "ONBOARDING.md §9 已知缺口")


def adr_section_7(adr_text: str) -> str:
    return _slice_section(adr_text, _ADR_SEC7_HEAD, _ADR_SEC7_END, "ADR-XPLAT-001 §7 未結落差")


# ---------------------------------------------------------------- 讀檔（可 monkeypatch 供注入測試）
def read_ledger() -> str:
    return _LEDGER.read_text(encoding="utf-8-sig")


def read_family() -> list[tuple[str, str]]:
    """帳本家族全檔的 `(檔名, 內容)`；枚舉走 `ADL._family_files()`（家族 SSOT）。"""
    return [(p.name, p.read_text(encoding="utf-8-sig")) for p in ADL._family_files()]


def read_onboarding() -> str:
    return _ONBOARDING.read_text(encoding="utf-8-sig")


def read_adr() -> str:
    return _ADR.read_text(encoding="utf-8-sig")


# --------------------------------------------------------------- shrink-only 棘輪（對凍結基準比對）
_SELF_REL = f"tools/tests/{_HERE.name}"  # git 路徑一律 posix，不用 os.sep
_RATCHET_MAX_RE = re.compile(r"^_MAX_BASELINE_ENTRIES\s*=\s*(\d+)", re.M)
_RATCHET_CEILING_RE = re.compile(r"^_BASELINE_ID_CEILING\s*=\s*\"(DEF-\d+-\d+)\"", re.M)

# 🔴🔴 R67 round 2（SA-R67-08）凍結基準：兩個 shrink-only 常數的「上一版」不再由 git 導出
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§4。
_FROZEN_MAX_BASELINE_ENTRIES = 2
_FROZEN_BASELINE_ID_CEILING = "DEF-101-526"


def _shrink_only_problems(
    previous_max: int | None, previous_ceiling: str | None,
    current_max: int, current_ceiling: str,
) -> list[str]:
    """判準核心（唯一實作）：比對「上一版」與現版的兩個 shrink-only 常數。

    `previous_*` 為 `None` 代表**抽取失敗**（常數被改名／改寫），一律當違規報出來，
    不得靜默略過——那是最需要被看見的失敗模式（同型教訓＝`_PENDING_MIGRATION_SITES`
    靠「不加自檢」變成永久豁免）。

    `ratchet_problems()`（合成上一版原始碼，鑑別力載具）與 `frozen_ratchet_problems()`
    （凍結基準，production 路徑）共用本函式——判準只有一份，不會出現「測試驗的那條路和
    production 走的那條路判準不同」。
    """
    problems: list[str] = []
    if previous_max is None:
        problems.append(
            "上一版抽不到 _MAX_BASELINE_ENTRIES —— 常數被改名／改寫？棘輪等於失效，拒絕靜默通過"
        )
    elif current_max > previous_max:
        problems.append(
            f"_MAX_BASELINE_ENTRIES 由 {previous_max} 調升為 {current_max} —— 本常數只准往下改"
        )
    if previous_ceiling is None:
        problems.append(
            "上一版抽不到 _BASELINE_ID_CEILING —— 常數被改名／改寫？棘輪等於失效，拒絕靜默通過"
        )
    elif _id_key(current_ceiling) > _id_key(previous_ceiling):
        problems.append(
            f"_BASELINE_ID_CEILING 由 {previous_ceiling} 調升為 {current_ceiling} —— 調升上界"
            "等於為 ADR 落地後的新列開門"
        )
    return problems


def ratchet_problems(previous_source: str, current_max: int, current_ceiling: str) -> list[str]:
    """**鑑別力載具**：比對任意一份「上一版原始碼」與現版常數；空清單＝只降不升。

    🔴 R67 round 2：production **不再**把 `git show HEAD:<本檔>` 餵進來（見上方凍結基準
    區塊的恆真論證）。本函式保留的職責是「抽取器 + 判準」的鑑別力載具：測試以合成的
    上一版原始碼逐一注入調升／下修／改名形態，證明會紅／不會誤紅；而判準核心
    `_shrink_only_problems()` 與 production 的 `frozen_ratchet_problems()` 是同一份實作。
    """
    m = _RATCHET_MAX_RE.search(previous_source)
    previous_max = int(m.group(1)) if m else None
    m = _RATCHET_CEILING_RE.search(previous_source)
    previous_ceiling = m.group(1) if m else None
    return _shrink_only_problems(previous_max, previous_ceiling, current_max, current_ceiling)


def frozen_ratchet_problems(
    current_max: int | None = None, current_ceiling: str | None = None,
    frozen_max: int | None = None, frozen_ceiling: str | None = None,
) -> list[str]:
    """**production 棘輪**：現行門檻 vs 簽入本檔的凍結基準（R67 round 2 SA-R67-08）。

    刻意**不呼叫 git**：基準是簽入的字面常數，故本函式在髒樹／乾淨樹／CI checkout 行為
    完全相同。`test_ratchet_is_independent_of_git_state` 以「禁用 subprocess」機械守住。
    """
    return _shrink_only_problems(
        _FROZEN_MAX_BASELINE_ENTRIES if frozen_max is None else frozen_max,
        _FROZEN_BASELINE_ID_CEILING if frozen_ceiling is None else frozen_ceiling,
        _MAX_BASELINE_ENTRIES if current_max is None else current_max,
        _BASELINE_ID_CEILING if current_ceiling is None else current_ceiling,
    )


# ---------------------------------------------------------------- 護欄層掃描面（DEF-101-561③）
_GUARD_DIR_REL = "tools/tests"
# 計數面＝根層閘門的 discovery pattern。這裡的字面值由
# `TestGuardLayerRatchet::test_the_counted_surface_is_the_root_gate_pattern`
# 與 `run_root_unittests._PATTERN` 雙向綁定（那支才是 SSOT，本常數只是不想在 import 期
# 付 `_stdio_utf8` 的副作用代價而做的鏡像；兩邊漂移即紅）。
_GUARD_FILE_PATTERN = "test_*.py"
# 列舉時要跳過的快取目錄：它們不進版控，算進工作樹側會讓兩邊基準不同。
_CACHE_DIR_NAMES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})


def guard_files_in_worktree() -> frozenset[str]:
    """工作樹現況的鎖檔集合（相對 repo 根的 posix 路徑）。

    兩個刻意的選擇：
      · **含未追蹤檔**：新鎖一落到磁碟上就該被算進去，不必等 commit——否則「先加檔、
        收輪時才一起 commit」可以整輪繞過本棘輪。
      · **遞迴列舉**：非遞迴 glob 對「新增子目錄裡的鎖檔」是漏的，同輪 SD-R60R3-03 在
        `sync_onboarding_baselines._FINGERPRINT_TREES` 上實測過這種漏法（改 top-level
        檔→紅、新增 top-level 檔→紅、**新增子目錄檔→綠**）。那一筆的修法是「把不對稱
        消掉」，本檔新加的東西沒有理由再引進同一個形狀。
    """
    root = _REPO / _GUARD_DIR_REL
    return frozenset(
        p.relative_to(_REPO).as_posix()
        for p in root.rglob(_GUARD_FILE_PATTERN)
        if not _CACHE_DIR_NAMES & set(p.parts) and not p.name.startswith(_TRANSIENT_PREFIX)
    )


# ------------------------------------------- 護欄層逐檔行數棘輪（本輪；接手 DEF-101-561③）
# 🔴 立案 WHY（純量檔數棘輪→逐檔行數表的動機、(a)(b)(c) 三件承接、重釘紀律）全文搬至
# CrossPlatform_R97_Scan_Findings.md〈護欄層逐檔行數棘輪 WHY〉節（本輪收斂 +1023 超額
# 動作之一，純敘事搬遷、判準與行為不變）。重釘指令仍是：
# `python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines`

#: 行數面的 glob——**非遞迴 `*.py`**，逐字等於 ADR §4.3 GLC 現查指令用的那一個。
#: 刻意與 `_GUARD_FILE_PATTERN`（遞迴 `test_*.py`）分開：後者是「閘門會跑哪幾支」，
#: 前者是「這一層有多大」。兩個量不同名也不同義，混用會讓 ADR 的指令與本檔的數字對不
#: 起來；涵蓋關係改由 `guard_baseline_gaps()` 證明，而不是把兩個面硬併成一個
#: （🔴 R78 ARCH-04：R77 寫下這句時那個函式並不存在——AST 實查零定義。本輪補上實作＋
#:  `test_the_two_surfaces_have_no_coverage_gap`，讓這句宣稱有東西承接）。
_GUARD_LINE_PATTERN = "*.py"
#: DEF-200-330：平行測試合成暫存模組（`_zzz_*`，pid 後綴、存活數秒）落在同一棵樹，
#: w>=14 時與本檔的活體行數／檔案集掃描時間窗重疊即假紅；比照全庫既有第五輪排除慣例。
_TRANSIENT_PREFIX = "_zzz_"

#: 基準與實況的**縮小**容忍帶。🔴 這不是成長緩衝——成長側零容忍（見 `glc_growth_problem`）。
#: 形狀照抄 `test_subprocess_encoding_hygiene.tree_count_verdict()` 的雙邊帶：單邊棘輪
#: 只會腐化，縮下來卻不重釘的話，餘裕就是日後無聲加回去的破口（同 SA-R67-08 的裁決）。
_GUARD_LINE_STALE_SLACK = 0.02

#: 逐檔行數的**凍結基準**（R77 PKG-GUARD／R77-24：取代已於同輪移除的檔數棘輪常數）。
#: 取值紀律同 `_TIER_BASELINE`：**當回合實測直接填入、零加減推算、不留成長緩衝**。
#:
#: 🔴 為何檔數棘輪退場、行數表接手（成長全部灌進既有巨檔而閘門全程綠）——立案原文＝
#: Guard_Repin 證據檔 §B-2；方向仍是收緊（成長側零容忍，見 `glc_growth_problem`）。
#:
#: 維護方式（不是「調高就好」）：合法縮小後**必須**同步下修本表，否則餘裕就是日後無聲
#: 加回去的破口（`[基準過時]` 那一款在守這件事）。真的必須長大時，重釘本表並在交件回報
#: 寫出淨額與理由——讓方向在 diff 上一望即知。
#: 🔴 本表含**本檔自己**，所以動本檔就會動到本表 ⇒ 改完必須重跑一次並用實測值收斂。
_FROZEN_GUARD_LINES: dict[str, int] = {
    "_bounded_wait.py": 188,
    "_ciwait_replay.py": 105,
    "_oi_ci_fake.py": 70,
    "_platform_helpers.py": 598,
    "_ps_engine.py": 83,
    "_quota_fence.py": 34,
    "_selfimproving_fixtures.py": 1727,
    "_selfimproving_p2_fixtures.py": 881,
    "_selfimproving_p3_fixtures.py": 518,
    "_selfimproving_p4_fixtures.py": 336,
    "_selfimproving_p5_fixtures.py": 173,
    "_selfimproving_p6_fixtures.py": 704,
    "_selfimproving_p7_fixtures.py": 494,
    "_temp_scope.py": 25,
    "test_act_local_runner_image.py": 307,
    "test_adr_xplat001_c1c2_lock.py": 11189,
    "test_apply_lock.py": 465,
    "test_archive_apply_locked.py": 102,
    "test_archive_defect_log.py": 4068,
    "test_autopilot_childenv.py": 182,
    "test_autopilot_cimap.py": 306,
    "test_autopilot_cipreflight.py": 228,
    "test_autopilot_hooks.py": 262,
    "test_autopilot_merge.py": 2865,
    "test_autopilot_merge_failure_evidence.py": 162,
    "test_autopilot_nightly_backfill.py": 298,
    "test_autopilot_push.py": 816,
    "test_autopilot_repin.py": 287,
    "test_bash32_compat.py": 973,
    "test_bash_probe_spec_contract.py": 863,
    "test_block_destructive_git_r83.py": 3508,
    "test_bootstrap_core.py": 436,
    "test_bootstrap_ps1.py": 161,
    "test_bounded_wait_lock.py": 333,
    "test_check_archive_required.py": 160,
    "test_check_defect_log_crossref.py": 3955,
    "test_check_gha_action_versions.py": 295,
    "test_check_hooks_liveness.py": 3857,
    "test_check_pending_handoff.py": 614,
    "test_check_pytest_baseline_sites.py": 315,
    "test_check_script_parity.py": 2007,
    "test_check_wrapper_thinness.py": 1153,
    "test_ci_gate_xdist_allowlist.py": 631,
    "test_ci_hidden_red_lock.py": 110,
    "test_ci_paths_cover_root_consumers.py": 222,
    "test_ci_wait.py": 884,
    "test_ciwait_actuate.py": 705,
    "test_ciwait_board.py": 445,
    "test_ciwait_capacity.py": 707,
    "test_ciwait_decide.py": 338,
    "test_ciwait_evidence.py": 616,
    "test_ciwait_exits.py": 2178,
    "test_ciwait_failures.py": 225,
    "test_ciwait_gate.py": 755,
    "test_ciwait_local.py": 792,
    "test_ciwait_population.py": 239,
    "test_ciwait_proof.py": 528,
    "test_ciwait_quota.py": 351,
    "test_ciwait_recheck.py": 1024,
    "test_ciwait_repair.py": 905,
    "test_ciwait_takeover.py": 530,
    "test_ciwait_tick.py": 1443,
    "test_claim_provenance_r86.py": 2006,
    "test_clean_venv_carrier.py": 281,
    "test_component_sanitizer_shared_layer_lock.py": 274,
    "test_context_budget_guard.py": 16369,
    "test_context_window_parity.py": 325,
    "test_cpu_budget.py": 428,
    "test_ctxthreshold_agentdoc.py": 83,
    "test_ctxthreshold_census.py": 571,
    "test_ctxthreshold_coeff.py": 287,
    "test_ctxthreshold_resume.py": 186,
    "test_ctxthreshold_watch.py": 301,
    "test_defect_id_reference_integrity.py": 276,
    "test_dev_platform_provenance.py": 923,
    "test_dev_start.py": 6844,
    "test_dev_start_ps1_lastexitcode.py": 497,
    "test_doc_env_prefix_platform_parity_r60.py": 331,
    "test_doc_loc_baseline_freshness_r60.py": 7280,
    "test_extras_quoting_zsh_safety.py": 319,
    "test_failure_log_rotation.py": 80,
    "test_find_git_bash_parity.py": 1291,
    "test_gha_action_versions.py": 733,
    "test_git_hooks_install_common.py": 483,
    "test_guard_line_taxonomy_r99.py": 148,
    "test_headless_autostart_gate.py": 470,
    "test_hook_carrier_symlink.py": 153,
    "test_install_statusline.py": 446,
    "test_install_windows_nightly.py": 1397,
    "test_lease_owned_jobs.py": 113,
    "test_link_safe_remove.py": 238,
    "test_mac_endurance_r83.py": 2403,
    "test_mac_readiness_r82.py": 626,
    "test_macos_smoke_skip_honesty.py": 221,
    "test_maturity_criteria_r79.py": 412,
    "test_model_roles.py": 827,
    "test_negative_existence_claims_r82.py": 362,
    "test_nightly_interpreter_determinism.py": 749,
    "test_no_invalid_escape_sequences.py": 308,
    "test_ntfs_trailing_space_device_name.py": 697,
    "test_onboarding_parity_interlock.py": 233,
    "test_openitems_backlog.py": 134,
    "test_openitems_deferral_policy.py": 205,
    "test_openitems_drive.py": 1568,
    "test_openitems_gate.py": 730,
    "test_openitems_helm.py": 433,
    "test_openitems_ledger.py": 622,
    "test_openitems_marker_lock.py": 173,
    "test_openitems_run_died.py": 462,
    "test_openitems_scan.py": 119,
    "test_pace_quotawall_line_w11b2.py": 134,
    "test_platform_neutral_paths.py": 5920,
    "test_platform_utils_dedup.py": 1177,
    "test_pre_commit_dispatcher_sigpipe.py": 954,
    "test_pre_push_dispatcher.py": 1464,
    "test_ps1_bom.py": 248,
    "test_ps51_compat.py": 599,
    "test_ps_engine_ssot.py": 899,
    "test_python_c_percent_shim.py": 116,
    "test_quota_burndown.py": 300,
    "test_quota_env_layers.py": 516,
    "test_quota_limit_wall_forms.py": 119,
    "test_quota_pace_floor.py": 338,
    "test_quota_policy.py": 4853,
    "test_quota_reconcile_gap.py": 146,
    "test_quota_reserve.py": 293,
    "test_quota_rush.py": 488,
    "test_quota_short_window_w11b.py": 69,
    "test_quota_unattended_detail_p4.py": 369,
    "test_realverify_coverage_freshness.py": 253,
    "test_realverify_kw8_w6_fixes.py": 232,
    "test_realverify_leases.py": 223,
    "test_realverify_lib.py": 1399,
    "test_realverify_prd_coverage.py": 715,
    "test_realverify_sched_acl_owner.py": 152,
    "test_realverify_se_criteria.py": 460,
    "test_realverify_se_leases.py": 1387,
    "test_realverify_se_locks.py": 948,
    "test_realverify_se_snapshot.py": 672,
    "test_realverify_wp71_s4u.py": 386,
    "test_realverify_wp_rest_cases.py": 313,
    "test_recovery_hint_passes_ps_lint.py": 103,
    "test_refresh_nightly_anchor.py": 305,
    "test_resume_cost.py": 197,
    "test_root_guard_known_model_r145.py": 240,
    "test_root_infra_parity.py": 460,
    "test_root_module_layout.py": 355,
    "test_run_root_unittests.py": 5701,
    "test_sandbox_scope.py": 599,
    "test_sanitize_component_frozen_sdd_versions_lock.py": 309,
    "test_sched_isolation.py": 545,
    "test_schedule_capability_parity.py": 598,
    "test_script_scan_surface_ssot.py": 376,
    "test_sdd_hook_router_r158.py": 189,
    "test_se_s3_sites.py": 508,
    "test_selfimproving_backtest.py": 880,
    "test_selfimproving_capability.py": 799,
    "test_selfimproving_capacity_retire.py": 621,
    "test_selfimproving_check.py": 2368,
    "test_selfimproving_console_obs.py": 1595,
    "test_selfimproving_decide.py": 884,
    "test_selfimproving_events.py": 2475,
    "test_selfimproving_events_p2.py": 1222,
    "test_selfimproving_export_status.py": 919,
    "test_selfimproving_fourq_gate.py": 730,
    "test_selfimproving_fourq_model.py": 566,
    "test_selfimproving_issuemap.py": 173,
    "test_selfimproving_issues.py": 1993,
    "test_selfimproving_ledgerdb_p0.py": 576,
    "test_selfimproving_measure.py": 747,
    "test_selfimproving_measure_probe.py": 514,
    "test_selfimproving_measure_verb.py": 553,
    "test_selfimproving_netfetch.py": 596,
    "test_selfimproving_p2_meta.py": 515,
    "test_selfimproving_p3_meta.py": 429,
    "test_selfimproving_p7_memory.py": 403,
    "test_selfimproving_p7_push.py": 4767,
    "test_selfimproving_p7_report.py": 1364,
    "test_selfimproving_promote.py": 724,
    "test_selfimproving_props.py": 1556,
    "test_selfimproving_registry.py": 904,
    "test_selfimproving_research_scan.py": 1085,
    "test_selfimproving_sandbox.py": 858,
    "test_selfimproving_schedule_advance.py": 722,
    "test_selfimproving_schedule_gate.py": 1226,
    "test_selfimproving_schedule_model.py": 627,
    "test_selfimproving_schedule_patrol.py": 805,
    "test_selfimproving_verify.py": 1148,
    "test_sentinel_tick_e2e_r145.py": 710,
    "test_session_brief.py": 1570,
    "test_session_end_marker.py": 68,
    "test_sessionctl_ackevents.py": 241,
    "test_sessionctl_ackhook.py": 371,
    "test_sessionctl_agentbrief.py": 587,
    "test_sessionctl_askgate.py": 227,
    "test_sessionctl_cachegate.py": 298,
    "test_sessionctl_control.py": 446,
    "test_sessionctl_converge.py": 547,
    "test_sessionctl_costmodel.py": 238,
    "test_sessionctl_crashguard.py": 345,
    "test_sessionctl_forward.py": 415,
    "test_sessionctl_handoff.py": 1354,
    "test_sessionctl_handoff_check.py": 675,
    "test_sessionctl_handoff_verify.py": 288,
    "test_sessionctl_hold.py": 169,
    "test_sessionctl_hooks.py": 675,
    "test_sessionctl_idlework_shells.py": 224,
    "test_sessionctl_keepwarm.py": 769,
    "test_sessionctl_keepwarm_q2.py": 1219,
    "test_sessionctl_last_stop.py": 446,
    "test_sessionctl_longwait.py": 409,
    "test_sessionctl_lost_window.py": 1011,
    "test_sessionctl_modelmix.py": 94,
    "test_sessionctl_oldwin.py": 1560,
    "test_sessionctl_othersession.py": 377,
    "test_sessionctl_park.py": 1153,
    "test_sessionctl_park_q3.py": 830,
    "test_sessionctl_park_route.py": 336,
    "test_sessionctl_parkprobe.py": 768,
    "test_sessionctl_premium.py": 190,
    "test_sessionctl_quota_fence.py": 86,
    "test_sessionctl_quotawall.py": 1175,
    "test_sessionctl_quotawall_q4.py": 562,
    "test_sessionctl_qv.py": 1890,
    "test_sessionctl_roster.py": 1021,
    "test_sessionctl_se_isolation.py": 780,
    "test_sessionctl_seal.py": 421,
    "test_sessionctl_sealhandover.py": 437,
    "test_sessionctl_sentgc.py": 376,
    "test_sessionctl_sentinel_relay.py": 325,
    "test_sessionctl_supervise.py": 428,
    "test_sessionctl_switch.py": 597,
    "test_sessionctl_switchexec.py": 413,
    "test_sessionctl_switchplan.py": 910,
    "test_sessionctl_visibility.py": 543,
    "test_sessionctl_watch.py": 1061,
    "test_sessionctl_watchlock.py": 249,
    "test_single_venv_identity.py": 162,
    "test_skip_ceiling_ratchet_direction.py": 720,
    "test_skip_discoverability_r83.py": 731,
    "test_smoke_ci_sync.py": 1695,
    "test_statusline_context_feed.py": 231,
    "test_stdio_utf8.py": 210,
    "test_subprocess_encoding_hygiene.py": 1524,
    "test_suite_lock_oi017.py": 308,
    "test_suite_shard.py": 938,
    "test_system_file_guard.py": 559,
    "test_temp_roots.py": 413,
    "test_tlc_runner_timeout.py": 315,
    "test_tools_lib_package_import_boundary.py": 246,
    "test_wake_chain_halt_r278.py": 1275,
    "test_waste_census_ctl.py": 498,
    "test_waste_census_cuts_empty.py": 63,
    "test_waste_census_keep.py": 420,
    "test_waste_census_metrics.py": 717,
    "test_waste_census_snapshot_v2.py": 381,
    "test_waste_census_supervision.py": 336,
    "test_waste_census_wall.py": 566,
    "test_windows_forbidden_filename_parity.py": 930,
    "test_windows_nightly_anchor_parity.py": 119,
    "test_windows_smoke_heartbeat_doc_sync.py": 197,
    "test_windowsapps_guard_bash_parity.py": 1056,
    "test_windowsapps_guard_cross_consistency.py": 2173,
    "test_workflow_permission_concurrency_lock.py": 1893,
    "test_workflow_schedule_sync.py": 305,
    "test_workflow_timeout_coverage.py": 158,
    "test_worktree_paths.py": 212,
}


#: 重釘稽核痕跡（**append-only**）：`(輪號, 舊總量, 新總量, 淨額, 理由)`。
#:
#: 🔴 R78 ARCH-01 的落地物（缺陷本體：整張表同時變而淨額不出現在任何地方，與「順手
#: 更新一下」機械上無法區分）——立案實測原文＝Guard_Repin 證據檔 §B-1。
#:
#: 本表把淨額變成**結構上不可能缺席**的東西：`test_the_repin_log_accounts_for_the_frozen_table`
#: 斷言「表尾那一列的新總量必須逐字等於 `sum(_FROZEN_GUARD_LINES.values())`」⇒ 動了那張表
#: 而不補一列理由，當場紅；補了列卻算錯淨額，也紅（逐列自洽 ＋ 首尾相接）。
#: 維護方式：`--print-guard-lines` 會連這一列的草稿一起印出來，照貼即可。
_GUARD_LINES_REPIN_LOG: tuple[tuple[str, int, int, int, str], ...] = (
    (
        "R81", 65390, 67759, 2369,
        "R81 **十一個並行包的一次性重釘**，由收尾者在全部包停工後的單人窗口做 ⇒ rc 可歸因。"
        "🔴 **[非淨減法輪]** —— 逐檔清單與逐項必要性辯護落在 "
        "docs/06_quality/CrossPlatform_R81_Scan_Findings.md 的 §B（沿用 R80 §B 系列的體例："
        "同一件事只有一個家；本列刻意不逐檔登載數字，那會再造一個沒有人會回頭改的量測站點）。"
        "🔴 **誠實歸因：成長全在護欄層（測試），而生產碼是淨減的**——hook payload 的"
        "手抄本全數收斂進共用層（`tools/lib/platform_utils.py`）在生產側淨 −39 行，其中收尾者"
        "本人刪掉 `context_budget_guard.py` 的 21 行。護欄層之所以只增不減，是因為本輪"
        "新開的判準面此前**一個觀測者都沒有**，沒有等量的舊判準可以退場去換："
        "額度節流的 80/95 兩道門（額度與 context 是兩個分母，撞額度那刻水位可能僅 ~18%，"
        "每一道 context 守衛都會放行）；跨平台 5 類新登記危害的門（`$env:TEMP`／`TMP` 站點級、"
        "`Get-Command` 裸解析只准住 SSOT、bash 3.2 語法面、以及**自陳沒人守的證偽探針**——"
        "後者治的是低報分子，它與過報同樣讓「還有幾類沒人守」這個治理數字失真）；"
        "Q4 的首道宣稱對帳機械物（本輪重跑失誤分群後最大桶＝宣稱先於查證，而那一桶"
        "此前完全沒有機械物：它發生在 inline 指令字串與 rc 讀數上，永遠不會變成 repo 裡的"
        "檔案，所有靜態掃描器結構上看不到）；`.sh`／`.ps1` 行為等價；"
        "以及 hook payload SSOT 的回歸鎖（各檔手抄本實測已彼此漂移，其中阻斷級"
        "`enforce_docs_path.py` 餵頂層非 object 的合法 JSON 時 rc=1 AttributeError＝"
        "守衛還在、判定沒產出）。"
        "🔴 本輪未刪任何行換取餘裕、未調高任何門檻、未放寬任何棘輪、未動漂移容忍值。"
        "唯一往**下**釘的是 `OVERSIZE_ROW_EXCESS_CEILING`（138938→138936，−2），"
        "來源是收尾者訂正 `DEF-101-870` 一列的兩處措辭，理由見同一份文件的 §C。",
    ),
    ("R81", 67759, 67908, 149,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R81_Scan_Findings.md"),
    ("R81", 67908, 67950, 42,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R81_Scan_Findings.md"),
    ("R81", 67950, 68393, 443,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R81_Scan_Findings.md"),
    ("R81", 68393, 68423, 30,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R81_Scan_Findings.md"),
    ("R82", 68423, 72098, 3675,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R82_Scan_Findings.md"),
    ("R82", 72098, 73766, 1668,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R82_Scan_Findings.md"),
    ("R82", 73766, 73823, 57,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R82_Scan_Findings.md"),
    ("R83", 73823, 79083, 5260,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R83_Scan_Findings.md"),
    ("R84", 79083, 81738, 2655,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R84_Scan_Findings.md"),
    ("R84", 81738, 82838, 1100,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R84_Scan_Findings.md"),
    ("R85", 82838, 82838, 0,
     "逐檔清單＝CrossPlatform_R85_Scan_Findings.md"),
    ("R85", 82838, 83320, 482,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R85_Guard_Repin_Evidence.md"),
    ("R85", 83320, 83475, 155,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R85_Guard_Repin_Evidence.md"),
    ("R86", 83475, 83470, -5,
     "[到期兌現] `_NET_SUBTRACTION_DUE_ROUND` 的到期輪，且是本表歷來第一個淨額 < 0 的輪次。"
     "動用的是棘輪 `[歷史變短]` 自己指定的出口（把史前列與史料搬出量測面）。逐項出口與行數、"
     "以及「量測面內的減法 ≠ 總量的減法」這條劃界，"
     "逐字見 CrossPlatform_R86_Guard_Repin_Evidence.md 與 CrossPlatform_R86_Scan_Findings.md §F-1。"
     ""),
    ("R87", 83470, 83610, 140,
     "[非淨減法輪] 逐檔清單與立案＝CrossPlatform_R87_Guard_Repin_Evidence.md"),
    ("R88", 83610, 83670, 60,
     "[非淨減法輪] 單人收斂輪（額度 halt ⇒ 零並行包，重釘由唯一窗口做一次）。"
     "成長面：test_check_hooks_liveness.py +51（DEF-200-104 的**第三個掃描面**＝SDD LATEST "
     "hook 樹的 console-spawn 判準＋反空轉＋SSOT 版號解析，該面此前一個觀測者都沒有，"
     "沒有等量舊判準可退場去換）／test_context_budget_guard.py +3（DEF-200-104 站點修復"
     "連帶的 patch 位址註解）。逐筆立案＝CrossPlatform_R88_Closure_Evidence.md"),
    ("R89", 83670, 83670, 0,
     "[淨額 0] 憲法裁決落地輪：新增 DEF-200-112 回歸鎖與 FALLBACK_KINDS 專屬鎖、R87 鎖改"
     "判準，並兌現款(12) 到期義務（追加更小的單輪上限，那一列自己也佔行）；成長全數以四段"
     "史料搬遷等量抵銷（原文逐字＝CrossPlatform_R89_Closure_Evidence.md），計數因此歸零。"),
    ("R89", 83670, 83578, -92,
     "[淨減法] R89 收尾單人窗口。動因是**分桶棘輪**（`prose` 桶）而不是總量棘輪——"
     "而立案查證推翻了「散文成長」這個假設：+157 全部來自 chunk 粒度的**重新歸類**"
     "（三塊在 HEAD 為 selfcontained，因搬遷體例留下的一行 `docs/` 指標而整塊改記入 prose，"
     "行數合計反而只 +6）。處置照棘輪自己列的第三條出口做，未動任何門檻、未重釘桶基準："
     "①把散落各鎖檔、屬「哪一輪發生過什麼／實測數字多少」的史料段逐字遷入 "
     "CrossPlatform_R89_Closure_Evidence.md，判準與判準的理由**一行都沒搬**——這是本列 "
     "-105 行的來源，逐段清單見該檔〈護欄層史料搬遷（R89 收尾窗口批）〉；"
     "②`test_quota_policy.py` 的完整路徑指標收斂成檔頭唯一一處（其餘三處改用同檔既有的"
     "短指稱），三塊因而回到 HEAD 時的歸屬。分桶讀數 4276→4009（相對 HEAD 基準 4119 為 "
     "-110），量測與逐筆歸因逐字見該檔〈分桶棘輪：+157 全部來自重新歸類〉。"),
    ("R90", 83578, 83739, 161,
     "[非淨減法輪] R90 收尾單人窗口（靜止樹、零並行包 ⇒ rc 可歸因）。成長面全數落在"
     "「R89 觀測欄（`is_active`／`severity`）接好卻沒有電」那組回歸鎖，逐檔清單＝"
     "CrossPlatform_R90_Guard_Repin_Evidence.md。三條合法出口**逐條實查**後才重釘："
     "①刪死碼＝0（新增的每一個 helper 都有實際消費者，實查零孤兒）；"
     "②搬史料**已由前段包用盡**（+253→+149，−41%）——殘餘散文 26 行中 8 行已是"
     "指向 `tools/lib/quota_meter.py`〈R89 觀測欄〉的指標、18 行是判準理由，"
     "而「判準與判準的理由」不在棘輪自列的出口內（R89 那一列同一句話）；"
     "③抽共用層（判準本體下沉 `tools/lib/quota_criteria.py`，該檔檔頭自訂的體例）"
     "只涵蓋約 11 行／7%，且要動 `tools/lib/` 另一個 LOC 預算面 ⇒ 收尾窗口刻意不做，"
     "列為交棒項。代價側現查：R90 上限 2000（`net_cap_for_round(90)`）、"
     "連升 streak 因 R89 的 -92 已歸零 ⇒ 本輪為第 1／2 輪，款(10)(11) 皆未觸發。"),
    ("R91", 83739, 84149, 410,
     "[非淨減法輪] R91 單人窗口（靜止樹、零並行包 ⇒ rc 可歸因）。成長面**全部一支檔**："
     "test_context_budget_guard.py——75% 提示的送達形態鎖（事件名回聲＋雙發言者必須併成"
     "單一 JSON）／warn 帶取樣與閂鎖拆成兩條誠實的名字／PRD 前置條件三條（額度已越 DRAIN "
     "線時不得勸壓縮）／PRD↔band 對映三條／單一 flush 站點三條／逃生口宣告一條。"
     "三條合法出口逐條實查後才重釘，逐項＝CrossPlatform_R91_Scan_Findings.md §C："
     "①刪死碼＝0（新增的三個 helper 都有實際消費者）；②**搬史料已用，但它落在量測面外**"
     "——本輪把 .claude/hooks/context_budget_guard.py 的六節模組史料搬進該檔 §A"
     "（raw 1072→1085，新增功能與判準只淨增 13 行而不是 +40），而棘輪只量 tools/tests/*.py "
     "⇒ 那筆減法抵銷不了本表淨額，照實記；③抽共用層抽的是 production 側"
     "（platform_utils.emit_to_model），判準本體留在測試面才是對的位置。"
     "代價側現查：本輪為款(12) 到期輪 ⇒ 單輪上限 2000→1600 並就地重新武裝下一段；"
     "連升 streak 第 2／2 ⇒ **R92 必須淨額 ≤ 0**。"),
    ("R92", 84149, 84142, -7,
     "[淨減法] R92 收尾窗口最終定案（覆寫草稿列）。SD 複審修復包（D3/D2/D4）貢獻"
     "test_context_budget_guard.py +85；六段純敘事 docstring（98 行）搬進"
     "CrossPlatform_R91_Scan_Findings.md §I-18~§I-23 抵銷，淨額 -7，streak 歸零。"
     "容量自適應攤提工作獨立拆入下方 R93。逐項立案見該檔 §I-24。"),
    ("R93", 84142, 84367, 225,
     "[非淨減法輪] 容量自適應攤提落地（DEF-200-122／DEF-200-114／ADR-XPLAT-009；帳本"
     "首列 DEF-200-139）。收尾窗口動工期間該工作線仍在延伸（account-key 追加），"
     "經三次靜止檢查定案：test_quota_policy.py +134、test_context_budget_guard.py "
     "account-key 部分 +78、本表自身編修 +12。streak 因 R92 淨額 -7 已歸零 ⇒ 本輪為"
     "第 1／2 輪。逐次量測與三條合法出口不適用之理由見"
     "CrossPlatform_R91_Scan_Findings.md §I-24／§I-25。"),
    ("R94", 84367, 84406, 39,
     "[非淨減法輪] D1（獨立 SD 複審阻塞項）：account_key 缺席退化路徑補 "
     "note_degraded() 觀測性＋命名回歸鎖（詳細支數見 §J-2），test_context_budget_guard.py +34、"
     "本表自身編修 +5。streak 因 R93 為第 1／2 輪，本輪為第 2／2 輪（R95 起若再正"
     "淨額需搬史料抵銷）。詳見 CrossPlatform_R91_Scan_Findings.md §J。"),
    ("R95", 84406, 84362, -44,
     "[淨減法] R95 收尾單人窗口。三並行包（Pkg-B 治理檔禁寫／Pkg-C 配速致動器／Pkg-D "
     "喚醒選路）合計 +454，全數以史料搬遷抵銷再淨減（R89 體例：判準與判準理由零搬動，"
     "七檔逐檔淨額、搬遷塊清單與逐塊原文＝CrossPlatform_R95_Guard_Repin_Evidence.md "
     "§A/§B/§D/§E 與三份 R95 證據檔）。連升 streak（R93/R94 第 2／2 輪）於本輪歸零；"
     "同輪兌現款(12)：上限表追加 (95, 1100)，並重武裝下一段（到期輪 97、目標 950）。"),
    ("R95", 84362, 84399, 37,
     "[非淨減法輪] R95 複審修復包批（M2 撕裂任務書第四分形／m5 病態環境值退回內建預設／"
     "M3 `.env` 同義繞行面／m4 `.autoclaude/` 前綴先釘）於首列 −44 凍結後才落地，當時未"
     "同步重釘＝複審唯一封鎖項。收尾窗口按 R89 體例搬史料：M2/m5 修前敘事→Resume 證據檔 "
     "§L-4.29／§L-4.30、M3 QA 實證→GovWrite 證據檔 §6.10（m4 括號句是判準理由不搬）；"
     "受 E501 顯示寬度棘輪約束實抵 2 行（m5 ±0），殘額 +29 全為判準與斷言本體照實記，"
     "本表自身編修 +8。逐檔清單＝CrossPlatform_R95_Guard_Repin_Evidence.md §F。R95 整輪"
     "合計 84406→84399（−7）仍為淨減；連升 streak 不進位（同輪多列合併後淨額 < 0）。"),
    ("R96", 84399, 84806, 407,
     "[非淨減法輪] R96 收尾單人窗口一次定案（覆寫草稿列，體例同 R92）。本輪重釘**分三批**："
     "①Windows 真機切換輪（mac→Windows，前 13 輪皆在 macOS）的八筆跨平台修復，已按 R89 "
     "體例先搬 22 行長 WHY 進證據檔；②**第一輪**四方複審（Architect／SA／SD／QA 全數 "
     "REJECT）後的包 A（只動 docs、不進量測面）與包 B；③**第二輪**四方複審（四方全數 "
     "APPROVE_WITH_CONDITIONS）後的包 C1（docs）與包 C2（程式／測試）。"
     "🔴 成長**全在新增的判準本體**、不是敘事：`pace_line` 公式邊界鎖、`_isolated_env` "
     "沙箱鎖、四支跨層對帳鎖（`--pace` 與守衛同刻說不同話）、`PermissionError` 那一臂、"
     "tempdir 判準改整棵樹快照、兩支平台中性 worktree 形態鎖。"
     "逐檔漂移、三批相加對帳、三條合法出口的逐條實查與代價側現查（cap 1100／streak 1of2／"
     "到期輪 R97 未到）＝CrossPlatform_R96_Scan_Findings.md §D；閘門重跑取證＝該輪 "
     "Closure_Evidence §8。"),
    ("R97", 84806, 85085, 279,
     "[非淨減法輪] R97 單人收尾窗口（2026-08-19，議題獨立於 R71~R96 跨平台複審系列——"
     "額度哨兵無人看管耗用 token）。Architect/SA/SD/QA 四方獨立審查修復缺陷並補回歸測試，"
     "成長全數落判準本體與 fixture，零散文。三條合法出口逐條實查：刪死碼＝0、搬史料不適用、"
     "抽共用層代價大於收益（drift_tolerance=0 使局部壓縮無法讓逐檔漂移歸零）。"
     "逐檔清單、必要性辯護與代價側現查（含款(12) 到期兌現：上限表追加 (97, 950)、"
     "重新武裝下一段到期輪 99 目標 850）＝CrossPlatform_R97_Scan_Findings.md。"
     "連升 streak：本輪為第 2／2 輪 ⇒ R98 起必須出現一次淨額 ≤ 0。"),
    ("R97", 85085, 85394, 309,
     "[非淨減法輪][同輪追加] R97 收尾窗口後續四方複審修復（commit 9ef67f8）：P0-1 資安修復"
     "把 worktree 路徑處理抽成共用模組 `tools/lib/worktree_paths.py`（回歸測試 "
     "`test_worktree_paths.py` +103）；P2-1/P2-2 新增失敗紀錄輪替方向鎖與其測試 "
     "`test_failure_log_rotation.py`（+81）；帳本判準過期缺陷回歸測試 "
     "`test_skip_ceiling_ratchet_direction.py`（+107）；既有 "
     "`test_block_destructive_git_r83.py` 補 worktree \"..\" 穿越洞回歸測試 +18。"
     "三項成長全落判準本體與 fixture，零散文膨脹。合法出口逐條實查：刪死碼不適用（皆為"
     "新缺陷的必要回歸覆蓋）、抽共用層已是本輪動作本身（worktree_paths.py 即抽出結果）。"
     "逐檔清單、必要性辯護同前列＝CrossPlatform_R97_Scan_Findings.md。"
     "本列與前一列同屬 R97（收尾當輪連續追加、依 `repin_round_nets()` 同輪合併語意"
     "計為同一輪淨額 279+309=588，未產生第三個連續上升輪，streak 仍為 2／2）。"),
    ("R97", 85394, 85418, 24,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：前一列落地後 `--print-guard-lines` "
     "覆核發現本檔與另外三支被本輪動到的鎖檔（`test_platform_neutral_paths.py`／"
     "`test_subprocess_encoding_hygiene.py`／`test_worktree_paths.py`）逐檔漂移——"
     "護欄層守自己（本表、腐化上界重釘註解、platform-ok 豁免行）的成長，同 R95/R96 體例"
     "的「本表自身編修」。合法出口逐條實查：刪死碼不適用（皆為本輪修復留下的必要註記）、"
     "抽共用層不適用（純數字與註解，無可抽結構）。逐檔清單同前列＝"
     "CrossPlatform_R97_Scan_Findings.md。與前兩列同屬 R97，三列合計淨額 "
     "279+309+24=612，streak 仍為兩輪（R96／R97），未產生第三個連續上升輪。"),
    ("R97", 85418, 85429, 11,
     "[非淨減法輪][同輪追加] 護欄層自身編修（見前列 CrossPlatform_R97_Scan_Findings.md）。"),
    ("R97", 85429, 85695, 266,
     "[非淨減法輪][同輪追加] PRD §4.5.7／§4.5.8 落地：`test_context_budget_guard.py` 新增"
     "三支測試類別（B1/B2/B3 分支開關紅綠自證 ＋ armed stamp 漂移自癒的漂移／未漂移／"
     "量不到三組控制對照），並含本表自身編修（重釘理由＋更新 `_FROZEN_GUARD_LINES`／"
     "`_REPIN_LOG_FROZEN_PREFIX_LEN`／sha 常數）的連帶漂移，同 R95/R96/R97 既有體例。"
     "合法出口逐條實查：刪死碼不適用（皆為新功能的必要回歸覆蓋）；抽共用層不適用"
     "（生產碼側已先抽——`tools/session_resume_planner.py` guardrail_cli 750/750 零餘裕，"
     "淨額為 0，新邏輯全落有餘裕的 `tools/lib/quota_escalation.py`）。"
     "逐檔清單見 CrossPlatform_R97_Scan_Findings.md。"),
    ("R97", 85695, 85813, 118,
     "[非淨減法輪][同輪追加] 四方最終複審收斂修復：①DEF-200-160 二審——QA 親測揪出方向鎖"
     "假鎖（`_FROZEN_CEILING_MAX` 原用 `copy.deepcopy(即時匯入值)`，套套邏輯零鑑別力），"
     "改為原始碼字面凍結（比照 `skip_tag_policy._POSIX_TAG_RATCHET_CEILING` 既有做法），"
     "`test_skip_ceiling_ratchet_direction.py` +58；②DEF-200-163 補測試覆蓋——"
     "`tools/lib/ledger_staleness.py::uncommitted_problems()` 落地時零測試，"
     "`test_check_defect_log_crossref.py` 新增 `TestLedgerStalenessUncommittedProblems`"
     "（乾淨／未 commit／git 不可用三分支）+61；③`test_failure_log_rotation.py` 移除未用"
     "`import time` −1。合法出口逐條實查：刪死碼不適用（皆為新缺陷必要回歸覆蓋）、"
     "搬史料不適用（判準與回歸鎖同次落地）、抽共用層不適用（drift_tolerance=0）。"
     "紅綠雙向驗證（把真實常數 41→999 重跑方向鎖轉紅、改回後轉綠）與逐檔清單見"
     "CrossPlatform_R97_Scan_Findings.md「同輪追加④」。"),
    ("R97", 85813, 85829, 16,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：前一列落地後 `--print-guard-lines` 覆核"
     "發現本檔自己（新增的稽核列本身）逐檔漂移 +16，同 R95/R96/R97 既有體例。"
     "逐檔清單見 CrossPlatform_R97_Scan_Findings.md「同輪追加④」。"),
    ("R97", 85829, 85672, -157,
     "[同輪追加] 護欄層散文搬遷抵銷（收尾單人窗口）：追加④之後本輪累積 +1023 超過同輪"
     "到期上限 950。本檔（test_adr_xplat001_c1c2_lock.py）自 R77~R85 累積的純敘事性 WHY "
     "註解／docstring（設計取捨、立案沿革、歷史訂正說明）全文搬進 "
     "CrossPlatform_R97_Scan_Findings.md「同輪追加⑤」節，原處各留一行指標，測試覆蓋與"
     "判準行為零影響。逐段清單、搬遷前後行數與三條合法出口逐條實查見該節。本輪累計 "
     "279+309+24+11+266+118+16-157=866，低於到期上限 950。"),
    ("R97", 85672, 85679, 7,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：前一列落地後 `--print-guard-lines` 覆核"
     "發現本檔自己（新增的稽核列＋prefix_len 更新本身）逐檔漂移 +7，同 R95/R96/R97 既有"
     "體例。逐檔清單見 CrossPlatform_R97_Scan_Findings.md「同輪追加⑤」。"),
    ("R97", 85679, 85687, 8,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：前一列落地後 `--print-guard-lines` 覆核"
     "再次發現本檔自己逐檔漂移 +8（收斂尾段：新增稽核列＋prefix_len／digest 更新自身佔行），"
     "同 R95/R96/R97 既有體例。逐檔清單見 CrossPlatform_R97_Scan_Findings.md「同輪追加⑤」。"),
    ("R98", 85687, 85687, 0,
     "R98：tools/lib 拆分子模組觸發重釘 30→41；同輪壓縮舊史料換取淨額。逐檔清單見 "
     "CrossPlatform_R98_Scan_Findings.md。"),
    ("R98", 85687, 85238, -449,
     "R98 第二次收斂：DEF-101-941 BSD regex 修復再度讓 test_bash32_compat.py +23 行、"
     "第四次撞上護欄層行數棘輪。改採結構性減法：test_platform_neutral_paths.py 內"
     "20 段逐輪判準歷史敘事原文搬至 docs/06_quality/CrossPlatform_Guard_Line_History.md"
     "（僅留判準邏輯＋指標），淨額 -472。兩者相抵，總淨額為負，非壓線打平。"
     "逐檔清單見 CrossPlatform_R98_Scan_Findings.md「第二次收斂」節。"),
    ("R98", 85238, 85248, 10,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：本檔新增本列＋上一列稽核列＋"
     "prefix_len/digest 更新，本檔自身逐檔漂移 +10（5353→5363），同 R95/R96/R97 既有"
     "體例。逐檔清單見 CrossPlatform_R98_Scan_Findings.md「第二次收斂·同輪追加」。"),
    ("R99", 85248, 85915, 667,
     "[非淨減法輪] 多包並行波留下的既有成長，由收尾單人窗口在全部包停工後一次重釘："
     "test_check_defect_log_crossref.py +237（淨額棘輪／外部阻塞軌／收輪接線三個新測試類別）、"
     "test_archive_defect_log.py +162（`--repin-oversize` 帳本超標三常數自動重釘回歸鎖）、"
     "新檔 test_guard_line_taxonomy_r99.py +148（`tools/lib/guard_line_taxonomy.py` 觀察模式"
     "回歸鎖，ADR-XPLAT-012 落地）、test_quota_policy.py +106（額度門檻新判準回歸鎖）、"
     "test_ps_engine_ssot.py +21。逐項立案見 docs/06_quality/CrossPlatform_R99_Ledger_Closure.md。"
     "🔴 本檔自身淨 −8（收尾者刪除已閉合的 `DEF-101-324` 基線豁免登記，見 "
     "`_BASELINE_WAIVERS` 與 ADR-XPLAT-001 §7 同步訂正）。"),
    ("R99", 85915, 85932, 17,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：本檔新增上一列＋本稽核列＋"
     "`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列 `(99, 850)`，本檔自身逐檔漂移 +17"
     "（5356→5373），同 R95～R98 既有體例。逐項立案見 "
     "docs/06_quality/CrossPlatform_R99_Ledger_Closure.md「同輪追加」。"),
    ("R99", 85932, 86090, 158,
     "[非淨減法輪][同輪追加] 收斂波四方複審對抗包一次修完：test_check_defect_log_"
     "crossref.py +51（R-01 具名阻塞源正則改 fullmatch 防繞過／R-02 淨額棘輪 "
     "fail-open 補 stderr 警告／R-09 CI 無參數 main() 併印外部阻塞軌筆數，各附回歸"
     "測試）；本檔自身 +107（R-10：新增 `frozen_prefix_rewrite_problems()` 機制——"
     "凍結前綴指紋改由跨檔 DEF-ID 錨點把關協同改寫，附回歸測試與本列自身編修，"
     "同步重釘 `_REPIN_LOG_FROZEN_PREFIX_LEN`／`_REPIN_LOG_HISTORY_SHA256`）。"
     "逐項立案見 CrossPlatform_R99_Ledger_Closure.md「收斂波」節。"),
    ("R99", 86090, 86097, 7,
     "[非淨減法輪] 收尾併帳（詳見 CrossPlatform_R99_Scan_Findings.md「收尾」節）："
     "freshness 檔依出口③刪 18 行搬遷散文，淨額 +3；本檔自身逐檔漂移 +4；合計 +7。"),
    ("R100", 86097, 86438, 341,
     "[非淨減法輪] ADR-XPLAT-013 計價規則改為 assertion-only（Phase 2 方向 (a)）："
     "本檔新增兩組載體——計價規則變更輪的零緩衝豁免（`pricing_exemption_problems()`）與"
     "觀察模式 5 輪時效的到期判準（`phase2_review_problems()`），兩者皆含方向鎖與紅綠"
     "注入自證；`test_block_destructive_git_r83.py` 的 tier 鎖語意訂正 +9。"
     "合法出口逐條實查：刪死碼不適用（兩組皆為此前不存在的判準面，沒有等量舊判準可退場）、"
     "抽共用層已做（兩者共用的輪次時鐘抽成具名函式 `live_repin_round()`，避免第二份手抄本）。"
     "逐檔清單與立案實測見 CrossPlatform_R100_Scan_Findings.md。"),
    ("R100", 86438, 86452, 14,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：前一列落地後 `--print-guard-lines` 覆核"
     "發現本檔自己逐檔漂移——來源是兩個重釘數字、新增的稽核列本身、以及 prefix_len／digest"
     "的更新所佔的行，同 R95~R98 既有體例（合法出口逐條實查：無死碼可刪、純數字與註解"
     "無可抽結構）。逐檔清單見 CrossPlatform_R100_Scan_Findings.md。"),
    ("R101", 86452, 87784, 1332,
     "[非淨減法輪] R101四方複審核准DEF-200-208一次性例外：一次性收斂既有鎖檔跨多輪陳舊"
     "逐檔漂移（ADR-XPLAT-013 落地後首次被 `--print-guard-lines` 覆核揪出，此前歷輪"
     "重釘皆未處理，+1092），加上本檔自身修復 `pricing_exemption_problems()` "
     "provenance 缺陷 ＋ 新增 `_REPIN_APPROVED_ROUND_OVERAGE` 一次性例外機制（含其"
     "回歸測試）的編修（+233）。真實淨額遠超單輪上限與連續上升上限，四方複審核准本輪"
     "不計入款(10)(11)，同輪一併兌現 `_REPIN_NET_CAP_DUE_ROUND` 到期義務。"
     "合法出口逐條實查：刪死碼不適用、抽共用層不適用（詳見理由）。"
     "逐檔清單與必要性辯護見 CrossPlatform_R101_Scan_Findings.md。"),
    ("R102", 87784, 88356, 572,
     "[非淨減法輪] DEF-200-204 新增 PRD §4.2.4 動態配速平穩性機制的合法功能成長（四方"
     "終審 4/4 APPROVE_WITH_FIXES）：`test_quota_policy.py` +561（可得性軸遲滯／死區·"
     "變化率限制·最小停留時間／啟動自檢的回歸測試，2432→2993）、"
     "`test_context_budget_guard.py` +11（同批持久狀態隔離治具）。淨額 572 < 該輪上限"
     " 750（`net_cap_for_round(102)`），且緊接 R101 的一次性核准例外之後——"
     "`repin_growth_problems()` 的連續上升計數在核准輪重置為零，本輪視為 streak 第 1 "
     "輪，未撞款(11)。無需 `_REPIN_APPROVED_ROUND_OVERAGE` 例外。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88356, 88372, 16,
     "[非淨減法輪] 本檔自身逐檔漂移——來源是上一列新增的稽核列本身，同 R95~R98 既有"
     "體例（合法出口逐條實查：無死碼可刪、純數字與註解無可抽結構）。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88372, 88387, 15,
     "[非淨減法輪][R102 收尾] 修復 push 被擋下的既存缺陷（DEF-200-218）：`test_check_"
     "pytest_baseline_sites.py` 的 `_SCAN_FILES` 漏納管 R100 新增、含與 `quota_meter.py` "
     "同型的『誤配 pytest 摘要字面』反例引文的回歸測試 "
     "`test_r100_quota_refusal_false_positive.py`，"
     "未納管站點棘輪因此由 114 上升為 115（該檔 299→301，+2）。其餘 +13 為本檔自身逐檔"
     "漂移——`--print-guard-lines` 反覆覆核收斂：重釘數字、新增稽核列與 `_FROZEN_PREFIX_"
     "REWRITE_LEDGER` 追加列本身、以及 prefix_len／digest 更新所佔的行，同 R95~R101 既有"
     "體例。合法出口逐條實查：無死碼可刪、抽共用層不適用（純新增一筆納管清單條目、其 WHY "
     "註解，及本身重釘）。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88387, 88400, 13,
     "[非淨減法輪] test_the_next_round_cannot_reuse_the_exemption 訂正：R102 收尾四方核准"
     "並執行 --repin-cap／--update 後，provenance 合法轉為已重釘，該測試原借磁碟真實狀態"
     "當『未重釘』反面測資的前提不復存在，改用合成注入訂正，不動 _PRICING_CHANGE_EXEMPT_"
     "ROUND、不改判準本體。合法出口逐條實查：無死碼可刪、抽共用層不適用（純測試資料來源"
     "訂正＋docstring 因果說明，含本檔自身逐檔漂移收斂列）。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88400, 88389, -11,
     "[淨減法輪] 收斂列：把上一輪重釘過程中先前散落的多筆逐檔漂移收斂列合併為一筆，"
     "淨減 11 行。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88389, 88403, 14,
     "[非淨減法輪] 收斂列，本檔自身逐檔漂移。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88403, 88405, 2,
     "[非淨減法輪] 收斂列。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88405, 88407, 2,
     "[非淨減法輪] 收斂列。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88407, 88415, 8,
     "[非淨減法輪] 收斂列。逐檔清單見 CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88415, 88425, 10,
     "[非淨減法輪][同輪追加] DEF-200-219：R71 全樹掃描抓到 `6fea8a3` 新增的多處 R102 "
     "註解漏帶 `round-label-ok`；補標後一行顯示寬度超線觸發 `test_e501_debt_only_shrinks`，"
     "拆行修復＋本表與重釘史料自身編修合計本檔逐檔漂移。逐項見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88425, 88429, 4,
     "[非淨減法輪] 帳本收斂輪（archive_67）：`OVERSIZE_ROW_CEILING` 封印延伸至 62 後"
     "尾端相鄰（63,62）使兩支既有測試（`TestR82SealedHistoryPrefix._relaxed`／"
     "`TestR82ComplexReviewSealTableIntegrity."
     "test_rewriting_a_seal_in_place_is_red_even_though_the_length_is_unchanged`）"
     "整數中點注入退化為 no-op，修復為相鄰時取 `_SEAL[-2]`，本檔 3615→3619（+4）。"
     "合法出口逐條實查：無死碼可刪、抽共用層不適用。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R102", 88429, 88445, 16,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：上一列新增本身＋本稽核列，"
     "本檔自身逐檔漂移，同 R95~R102 既有體例。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R103", 88445, 88548, 103,
     "[非淨減法輪] DEF-200-221（四方複審發現）：ArchiveGate 包在 "
     "test_check_defect_log_crossref.py 新增 TestArchiveRequiredProblems 整個測試類別"
     "（3619→3722，+103），未回頭同步本表——LedgerClose 包稍早只為自己那筆 +4 行重釘，"
     "兩包並行動同一支鎖檔卻只有一包重釘（同 CLAUDE.md 鐵律七）。R102 已收尾交棒"
     "（R102_HANDOFF.md），本批是四方複審在 R103 窗口對其收尾整合缺口的訂正，故用新"
     "輪號、不追溯改寫 R102 的稽核列。收尾單人窗口一次性訂正。逐項見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R103", 88548, 88574, 26,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：上一列新增本身＋本稽核列＋到期義務"
     "重新武裝（_REPIN_NET_CAP_SCHEDULE 追加一列＋重新武裝下一段），"
     "本檔自身逐檔漂移，同 R95~R102 既有體例。逐檔清單見 "
     "CrossPlatform_R102_Scan_Findings.md。"),
    ("R104", 88574, 88556, -18,
     "[淨減法] PRD §4.2.5／§4.2.1 BURSTING/EWMA（只算不接線）：test_quota_policy.py "
     "+62（bursting_ok()/ewma_burn_rate() 回歸測試，2993→3055）；_platform_helpers.py "
     "三段 forensic 沿革（usable_bash_for_fixture／PS_UTF8_PRELUDE／_PS_COMMENT_LEAD）"
     "搬遷至 CrossPlatform_R104_Scan_Findings.md，537→446；本檔自身新增兩列（本列＋"
     "DEF-200-223 凍結前綴延伸列）+11。三者相抵：62-91+11=-18，streak 因淨額 ≤0 歸零。"
     "逐檔清單見 CrossPlatform_R104_Scan_Findings.md。"),
    ("R105", 88556, 88556, 0,
     "[淨零] 四檔新增 DEF-200-158/012/196/015/173 回歸測試 +34（block_destructive_git_r83"
     " +8／context_budget_guard +16／defect_id_reference_integrity +1／"
     "mac_endurance_r83 +9）；strip_ps_comments 已知不涵蓋沿革搬遷至 "
     "CrossPlatform_R105_Scan_Findings.md，446→403（-43）；本檔自身新增本列＋"
     "DEF-200-224 到期義務兌現 +9，三者相抵：34-43+9=0。"),
    ("R105", 88556, 88605, 49,
     "[非淨減法輪][同輪追加] 四方複審 REJECT 修復（DEF-200-202）：quota_gate.py 補齊 "
     "active_model 接線＋新增回歸測試，逐項見 CrossPlatform_R105_FourParty_Fix.md。"),
    ("R105", 88605, 88617, 12,
     "[非淨減法輪][同輪追加] 護欄層重釘自身編修：上一列新增本身＋本稽核列＋凍結前綴"
     "延伸（`_REPIN_LOG_FROZEN_PREFIX_LEN` 63→65，一次涵蓋上一列與本列）＋"
     "`_FROZEN_PREFIX_REWRITE_LEDGER` 追加一列，本檔自身逐檔漂移，同 R95~R105 既有"
     "體例。逐項見 CrossPlatform_R105_FourParty_Fix.md。"),
    ("R105", 88617, 88645, 28,
     "[非淨減法輪][同輪追加] 四方複審修復續：`_platform_helpers.py` 的 `strip_ps_comments`"
     " docstring 折長行（403→407，+4）＋`test_defect_id_reference_integrity.py`"
     " DEF-200-015 姊妹帳本（`AutoSDD_External_Blocked_Log.md`）擴面（262→274，+12）＋"
     "本檔自身編修 +12。逐項見 CrossPlatform_R105_FourParty_Fix.md。"),
    ("R105", 88645, 88656, 11,
     "[非淨減法輪][同輪追加] 帳本狀態欄回填 fixed@R105 觸發 test_platform_neutral_paths.py"
     " 的 _DIRENT_UNGUARDED_DEBT（41→42，新增回歸測試多用一次既有 .replace() 慣用句式）＋"
     "本檔自身編修 +8。逐項見 CrossPlatform_R105_FourParty_Fix.md。"),
    ("R106", 88656, 88674, 18,
     "[非淨減法輪] windows-compat-ci／root-infra-ci 兩筆真缺陷修復（R105 交接留給 Windows"
     "11 輪的兩個獨立問題）：test_check_hooks_liveness.py +6（Stop guard 的 native／alien"
     "分類測試補平台感知——真子行程無 on_windows 注入接縫，原版寫死 POSIX 方向在"
     "windows-compat-ci 真機上必然反過來）；test_run_root_unittests.py +3"
     "（_WINDOWS_SKIP_TAG_EXEMPT 補上具名豁免後首次非空，兩處合成樹測試需隔離活體"
     "全域表避免被污染而假紅）；本檔自身 +9（本稽核列本身）。合法出口逐條實查：無死碼"
     "可刪、抽共用層不適用（皆為既有測試方法內針對真實平台差異的修正，無等量舊邏輯可"
     "退場）。逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 88674, 88679, 5,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移——來源是 _FROZEN_PREFIX_REWRITE_LEDGER"
     "追加列（DEF-101-561）與本稽核列本身。逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 88679, 88685, 6,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移——來源是 _PHASE2_REVIEW_LOG 追加列"
     "（重新武裝下一個 5 輪視窗）與本稽核列本身。逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 88685, 88698, 13,
     "[非淨減法輪][同輪追加] windows-compat-ci 真缺陷二次驗證抓到漏網之魚："
     "test_run_root_unittests.py +8（三處合成樹測試補隔離活體 _WINDOWS_SKIP_TAG_EXEMPT"
     "表，避免非 Windows 平台被污染而假紅）；本檔自身 +5（本稽核列本身）。逐項見"
     "CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 88698, 88817, 119,
     "[非淨減法輪] DEF-101-752 收斂：多支 tools/tests/ 掃描面站點由 tracked-only 改為"
     "tracked ∪ untracked-not-ignored（`git ls-files` ∪ `git ls-files -o "
     "--exclude-standard`），逐處補 WHY 註解與雙次列舉迴圈；另含本檔自身逐檔漂移（新增"
     "稽核列＋凍結表數字更新＋凍結前綴延伸所需的 _FROZEN_PREFIX_REWRITE_LEDGER 追加列，"
     "含收斂重釘過程本身的多輪迭代）。合法出口逐條實查：刪死碼不適用（新增的是此前不"
     "存在的 untracked 覆蓋，無等量舊邏輯可退場）、抽共用層不適用（同 repo 既有慣例，"
     "R70 起的先例皆各自就地實作、未抽共用層）。逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 88817, 89104, 287,
     "[非淨減法輪][同輪追加] 帳本結案輪修復包補 DEF-101-752 問題 3 的殘餘：四方複審點名"
     "的 8 站點（test_windowsapps_guard_cross_consistency.py／test_ps1_bom.py／"
     "test_bash32_compat.py／test_ps51_compat.py／test_windows_forbidden_filename_"
     "parity.py／test_find_git_bash_parity.py／test_workflow_permission_concurrency_"
     "lock.py／test_windowsapps_guard_bash_parity.py）各自補一個永久回歸測試類別（驗證"
     "untracked 探針真的被掃描面看見），落地時未重釘本表 ⇒ 淨額 +287 一度不出現在任何"
     "地方（ARCH-01 同型復發）。合法出口逐條實查：刪死碼不適用（新增的是此前不存在的"
     "永久回歸鎖，無等量舊邏輯可退場）、抽共用層不適用（逐站各自守自己站點的既有 union"
     "掃描面，測試形狀各異無法合併）。逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 89104, 89114, 10,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移——來源是上一列新增稽核列本身的行數。"
     "逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R106", 89114, 89125, 11,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移——來源是前兩列新增稽核列＋"
     "_FROZEN_PREFIX_REWRITE_LEDGER 追加列（DEF-101-752）。"
     "逐項見 CrossPlatform_R106_Scan_Findings.md。"),
    ("R107", 89125, 89124, -1, "帳本結案包 #3 四筆判準落地（DEF-200-166／171／225、"
     "DEF-101-950），同輪兌現 (107, 630) 到期義務並重新武裝 (109, 610)。淨額 ≤ 0 的抵銷＝"
     "八段散文搬遷 CrossPlatform_Guard_Line_History.md〈站點級守衛四種罩法 WHY〉至〈SC-2/3/5 "
     "射程收窄 WHY〉八節（原文全文保全、知識零刪除；僅指稱詞隨載體必要調整）；逐檔對照見 "
     "CrossPlatform_R106_Scan_Findings.md 的 R107 標記行。"),
    ("R108", 89124, 89218, 94,
     "[非淨減法輪] DEF-200-230 回歸鎖落地（PRD §15.5 紅線 1 條件 (b) 的機械面）："
     "test_quota_policy.py 新增「額度取數端點字面只准住一個家」判準——純函式 "
     "usage_url_homes()＋整棵樹 tracked *.py 掃描面現查＋合成注入紅綠自證（第二個家出現"
     "即紅、判準寬到誤收 /v1/messages 亦紅），3071→3152（+81）；本檔自身 +13＝本稽核列＋"
     "_FROZEN_PREFIX_REWRITE_LEDGER 追加列＋凍結前綴延伸（_REPIN_LOG_FROZEN_PREFIX_LEN "
     "76→77，涵蓋本列本身）。合法出口逐條實查：無死碼可刪；抽共用層不適用（判準只有一個"
     "消費端，抽層只會多一個沒人維護的家）；散文搬遷不適用（新增全是判準本體與注入語料，"
     "本輪未新增可搬的史料散文）。逐檔清單見 CrossPlatform_R108_Review.md"
     "〈護欄層重釘逐檔清單〉節。"),
    ("R108", 89218, 89314, 96,
     "[非淨減法輪][同輪追加] DEF-200-233 修復（macos-compat-ci 連續紅的真因）："
     "`exemption_problems()` 的 stale 面把「豁免指向的測試在本平台**沒 skip**（它跑了）」"
     "讀成「豁免過期」，於是 darwin 把整批仍在 linux 承重的豁免全判 stale ＝假紅。"
     "test_run_root_unittests.py 2201→2283（+82）＝一支 R108 方向鎖（測試跑掉≠豁免過期）"
     "＋一支消失面補位鎖＋一支消失面關閉對照＋一支 known_ids 接線鎖，另兩處既有注入改指向"
     "「本次真的 skip 掉」的 id（否則新判準正確地回空、接線鎖退化成恆綠）；本檔自身 +14＝"
     "本稽核列＋_FROZEN_PREFIX_REWRITE_LEDGER 追加列＋凍結前綴延伸（77→78 涵蓋本列）。"
     "合法出口逐條實查：無死碼可刪；抽共用層不適用（判準只有 report_windows_skip_tag_"
     "exemption_problems 一個消費端）；散文搬遷不適用（新增全是判準本體與注入語料）。"
     "逐檔清單見 CrossPlatform_R108_Review.md〈護欄層重釘逐檔清單〉節。"),
    ("R109", 89314, 89430, 116,
     "[非淨減法輪] Gap C 單一窗口：ONBOARDING §7 表② 指紋檢查接進 dev_start [6/7]"
     "（邏輯本體住 tools/lib/onboarding_snapshot_note.py；dev_start.py raw-line 持平——"
     "新增行以史料搬遷 CrossPlatform_Guard_Line_History.md〈dev_start 史料搬遷〉節抵銷）："
     "test_dev_start.py 新增 TestOnboardingSnapshotProbe（rc 三態、逾時降級、整合、佈線"
     "存在鎖）＋既有 step_platform 測試補 mock 隔離真 subprocess；"
     "test_platform_neutral_paths.py 重釘 tools/lib 掃描面下限帶（新 lib 檔落地越過腐化"
     "上界，重釘值＝下限帶訊息逐字要求）；本檔自身＝本稽核列＋rewrite ledger 追加列＋"
     "(109, 610) 到期義務兌現與重新武裝＋凍結前綴延伸。合法出口逐條實查：無死碼可刪；"
     "抽共用層不適用（哨兵只有 step_platform 一個消費端）；散文搬遷已做在 dev_start.py "
     "側。逐檔行數對照見 CrossPlatform_R106_Scan_Findings.md 的 R109 標記行。"),
    ("R109", 89430, 89467, 37,
     "[非淨減法輪][同輪追加] F2 三次量測矛盾診斷修復（根因＝測試不 hermetic，活體態滲入）："
     "test_context_budget_guard.py 8157→8178（+21）＝兩處活體隔離夾具："
     "①QuotaDegradationIsAudibleTest.setUp 補 swap endurance_env.trace_dir／trace_dir_status"
     "（availability／stability 兩台狀態機的持久檔住帳號級 trace_dir，qg 六個 swap 蓋不到；"
     "真 hook 釘下的 stability cap=0 滲入 ⇒ unmeasured 封鎖放寬 ⇒ live(1)>cap(0) ⇒ rc=2，"
     "同一棵樹紅綠隨活體檔內容翻動）；②QuotaEnvFileIsActuallyLoadedTest.setUp 補 ENV_SPEC "
     "鍵刷除（同檔既有判例同型）：planner.main() 的 apply_env_defaults(os.environ) 把真 "
     ".env 鍵永久灌進行程 ⇒ pytest 定義序紅／unittest 字母序綠。不改守衛行為、不改測試錨。"
     "本檔自身 +16＝本稽核列＋rewrite ledger 追加列＋凍結前綴延伸（79→80）。合法出口"
     "逐條實查：無死碼可刪；抽共用層不適用（兩處隔離夾具各只有一個消費類）；散文搬遷"
     "不適用（新增全是隔離夾具本體與 WHY）。逐檔行數對照見 "
     "CrossPlatform_R106_Scan_Findings.md 的 R109 標記行。"),
    ("R111", 89467, 89452, -15,
     "R111 護欄層判準修補輪（單人窗口；DEF-200-116/121/129/195/209/212/213④）。淨額為負："
     "16 塊史料搬遷 CrossPlatform_Guard_Line_History.md（〈R67-C19 覆蓋差集登記表 WHY〉起"
     "16 節）抵掉全部新增判準，連續上升計數（R108 +190、R109 +153）歸零。新增面：116 "
     "headroom 值域紅綠＋213④ 薄調用（test_quota_policy.py 3152→3198）；129/195 "
     "_receipt_rounds() 取數面＋2×2（test_check_defect_log_crossref.py 3722→3794；129 "
     "自列出口暫未接線＝cur 滯後窗口的轉紅名單逐字在案，載體 DEF-200-129 回執）；209 "
     "同步鎖兩支（test_subprocess_encoding_hygiene.py 1599 持平＝同檔搬遷抵銷）；121 "
     "lookahead 後設鎖＋紅綠＋兌現 (111, 595) 並重新武裝 113／585（步伐 10<15）。"
     "本檔自身＝搬遷 −21 ＋ 121 面 +57 ＋ 本稽核列、rewrite ledger 追加與凍結前綴延伸"
     "（80→81）。逐檔清單見 CrossPlatform_R106_Scan_Findings.md 的 R111 標記行。"),
    ("R113", 89452, 89592, 140,
     "[非淨減法輪] R113 結構性長債分軌輪（收尾單人窗口；掌舵者 2026-08-30 核准，存證＝"
     "AutoSDD_TechDebt_Paydown_Playbook.md §6 第 3 條）。新增面：TestStructuralDebtLog "
     "九支（scoped source_re 紅綠／兩軌枚舉互斥／交叉鎖／成長棘輪／真檔 well-formed／"
     "print 可見性）＋外部軌真檔測試拆 date.today() 日期引信＋三支既有 print 測試擴斷言"
     "（test_check_defect_log_crossref.py 3794→3906）；姊妹帳本擴面 _SISTER_LEDGER_RELS"
     "（test_defect_id_reference_integrity.py 274→281）；本檔自身＝本稽核列＋兌現 "
     "(113, 585) 並重新武裝 115／577（步伐 8<10）。淨額為正＝streak 第 1 輪（前一輪 "
     "-15 已歸零），未逾每輪上限。逐檔清單見 CrossPlatform_R106_Scan_Findings.md 的 "
     "R113 標記行。"),
    ("R113", 89592, 89733, 141,
     "[非淨減法輪][同輪追加] v2.1.13 G1 V-a 測試落地（喚醒鏈最後一哩實作批 (a)；施工圖＝"
     "PRD_Amendment_R113_WakeChain_LastMile.md §3(a)／§4）：test_context_budget_guard.py "
     "8178→8307（+129）＝UnattendedPermissionPostureTest 六格（V-a1 兩路 argv 權限姿態、"
     "V-a2 A-PRE 缺席／壞檔拒 spawn＋通過面 mkdir handback、V-a4 allow＝L2×雙載具雙向對齊、"
     "V-a3 靜態半格 deny 三檔×三寫入形態；V-a1／V-a2 皆突變驗紅後還原）＋resume_route lib "
     "import。本檔自身 +12＝本稽核列＋rewrite ledger 追加列＋凍結前綴延伸（82→83）。合法"
     "出口逐條實查：無死碼可刪；抽共用層不適用（判準只有 resume_route 一個消費端）；散文"
     "搬遷不適用（新增全是判準本體）。逐檔清單見 CrossPlatform_R106_Scan_Findings.md 的 R113 標記行。"),
    ("R113", 89733, 89910, 177,
     "[非淨減法輪][同輪追加] v2.1.13 G2 handback 落地（喚醒鏈最後一哩實作批 (b)；施工圖＝"
     "PRD_Amendment_R113_WakeChain_LastMile.md §3(b)／§4 V-b1~V-b3）："
     "test_context_budget_guard.py 8307→8468（+161）＝HandbackVisibilityTest 三格"
     "（V-b1 合規交接四 marker＋resumed 記欄、V-b2 沒寫交接逐字 handback_missing＋alert "
     "憑證欄〔突變驗紅後以 Edit 還原〕、stale 半格舊檔不得冒充）＋"
     "HandbackSessionStartAnnounceTest 三格（V-b3 未讀出聲含「下一步指令」節＋.ack 轉安靜、"
     "emit 拒收不落 .ack、guard.main() SessionStart 接線實跑）＋_isolated_env 補 "
     "AUTOSDD_HANDBACK_DIR 隔離。本檔自身 +16＝本稽核列＋rewrite ledger 追加列＋"
     "凍結前綴延伸（83→84）。合法出口逐條實查：無死碼可刪；抽共用層已做（判準本體住 "
     "resume_route／endurance_env／sentinel_lifecycle，hook 與 planner 只接線且 raw 淨 0）；"
     "散文搬遷不適用（新增全是判準本體與注入語料）。逐檔清單見 "
     "CrossPlatform_R106_Scan_Findings.md 的 R113 標記行。"),
    ("R114", 89910, 90351, 441,
     "[非淨減法輪] v2.1.13 G3+G4 接力狀態機＋哨兵自癒落地（喚醒鏈最後一哩實作批 (c)+(d)；"
     "施工圖＝PRD_Amendment_R113_WakeChain_LastMile.md §3(c)/(d)／§4 V-c1~V-d4）。標號改用 "
     "R114（非回頭改寫 R113 三列：R113 淨額合計 458 已逼近其上限 585，本輪 441 若仍記 "
     "R113 會單輪超出上限；R114 語意對應 PRD §0「四方複審後落款、G1~G4 實作批解凍」時點）。"
     "淨額 441＝test_context_budget_guard.py +427（RelayStateMachineTruthTableTest／"
     "RelayProgressAndCapTest／RelaySettleWindowTest／RelayFailurePathsTest／"
     "SentinelArmingCriterionTest 擴面、兩處既有 spawn-mock 補 git 快照分流、E501 存量債"
     "棘輪兩處折行）＋本檔自身 +14（本稽核列＋rewrite ledger 接鏈列 DEF-200-234＋凍結"
     "前綴延伸 84→85）。逐檔清單見 CrossPlatform_R106_Scan_Findings.md 的 R114 標記行。"),
    ("R115", 90351, 90340, -11,
     "[收斂棒] 棒A／棒B／治理批累積漂移一次性收束："
     "test_block_destructive_git_r83.py +93（DEF-200-238＋R115 L3 保護面新增二檔）、"
     "test_context_budget_guard.py 原始 +684（R115 修復 F1~F4／DEF-200-239／v2.1.13 C5），"
     "以類級 docstring 沿革搬遷抵銷 -930（三檔合計，全文搬至 "
     "CrossPlatform_Guard_Line_History.md〈R115 追加〉節，程式碼內只留一行指標；"
     "三支補回一句真實 root_infra 路徑指標，修復分桶棘輪 `prose` 桶誤判 +6；"
     "全部指標行因 E501 折成兩行 +111；DEF-200-239 現查測試補 encoding= 與 "
     "_ps_engine SSOT 各 +3，修復 subprocess 編碼／ps_engine 存量鎖）"
     "＋本檔自身 +22。淨額 -11，兌現款(11)（終止 R113/R114 連兩輪上升 streak）；"
     "同輪兌現款(12)：cap 585→577，重新武裝 117／570。doc_loc 同輪修復 "
     "_GHOST_SYMBOL_BASELINE 30→29（史料搬遷後唯一引用歸零，依 stale 向指示刪除）。"
     "逐項見 CrossPlatform_R106_Scan_Findings.md 的 R115 標記行。"),
    ("R115", 90340, 90350, +10,
     "[非淨減法輪][同輪追加] 雲端首紅修復：假 scheduler 後端 credential_key 由硬編 "
     "schtasks 家改為 sb.select().credential_key 對齊當平台 production 後端（posix 讀 "
     "launchd 憑證欄、硬編致空憑證紅）＋DEF-200-239 skip 補 [WINDOWS-NATIVE-ONLY] 標籤"
     "（cbg +3 含 skip 行 EAW 寬度折行）＋本稽核列與 rewrite ledger 接鏈列自身（本檔 "
     "+7）；同輪合併淨額 -11+10=-1 仍 ≤0。逐項見 CrossPlatform_R115_Debt_Closure.md。"),
    ("R115", 90350, 90344, -6,
     "[收輪補釘二] posix 雲端紅第二根因（DEF-200-239 姊妹漏網）："
     "SpendLimitReachesAHumanTest._tick 未隨 239 注入假 scheduler 後端，posix "
     "NoCarrierBackend（list_jobs 確定空＋arm 恆敗）走進 _heal_armed_drift 新 loud 分支"
     "誤觸兩測試（cbg +11）；同批搬遷兩塊 WHY 散文 -24 抵銷＋本稽核列與接鏈列自身（本檔 "
     "+7）。同輪合併淨額 -1-6=-7 仍 ≤0。逐項見 CrossPlatform_R115_Debt_Closure.md。"),
    ("R116", 90344, 90917, 573,
     "[非淨減法輪] ADR-XPLAT-013 Phase2 (b)(c) 分軌計價落地（DEF-200-211；裁決存證＝"
     "AutoSDD_Adjudication_Record_R110.md §1.4 D-1~D-6）：D-1(S-2) 回歸鎖軌分軌計價"
     "（新平行表 _REGRESSION_LANE_LOG＋lane_split_problems()＋repin_growth_problems() "
     "擴 regression_lane 參數，已接進生產閘門）；D-2 M1 拆雙指標（既有門檻不動）；"
     "D-3 ruff S102 接 .claude/hooks/／tools/／AutoClaude/（既有 compile+exec 慣用句"
     "補 noqa 理由）；D-4 (c) 降級觀測欄（guard_line_composition()，只印不擋）；"
     "D-5 U6 核准現值門檻／U7 方針定案（逐一改寫，落地未完成）／U9 到期輪常數機械"
     "保底（真拆未做）；D-6 回歸鎖軌上限實測取值（`_regression_lane_cap_basis()`）。"
     "合法出口逐條實查：刪死碼不適用；抽共用層不適用（各自單一消費端）；散文搬遷"
     "不適用（新增皆判準本體與注入語料）。本檔自身編修含本稽核列與凍結前綴延伸。"
     "逐檔清單見 CrossPlatform_R116_Scan_Findings.md。"),
    ("R116", 90917, 90921, 4,
     "[非淨減法輪] Architect 鏡一審承接（同輪補釘，含本稽核列與接鏈列自身）：A-1 三行 "
     "E501 縮短（行數不變）＋A-2 到期輪 lookahead 後設鎖（紅綠自證）＋N-1 cap_basis "
     "失蹤兜底；散文壓縮抵銷後 +577＝cap 貼線。CrossPlatform_R116_Scan_Findings.md。"),
    ("R117", 90921, 91210, 289,
     "[非淨減法輪] P1-2/P1-3 喚醒鏈落地（DEF-200-234/236 驗收批）：巡邏 tick 無主分支＋"
     "持久 notify_queue 的落款驗收回歸鎖記回歸鎖軌（軌表同輪申報 238，分軌第一次實戰"
     "消費；功能軌淨額＝稽核與儀式行＋複審承接 A-2/N-3/SD-1 自身）；同輪兌現款(12)"
     "＝(117,570) 並重新武裝 119/564（步伐 6<7）。CrossPlatform_R116_Scan_Findings.md。"),
    ("R117", 91210, 91253, 43,
     "[非淨減法輪][全額功能軌] P1-4 D3 檢查表規則鎖落地（DEF-101-886 檢查表形態解）："
     "dispatch_checklist_problems() 節內判準＋紅綠自證（首版全檔搜尋 vacuous 被突變"
     "驗紅抓到後收窄）＋本稽核列與接鏈列自身。CrossPlatform_R116_Scan_Findings.md。"),
    ("R118", 91253, 91269, 16,
     "[非淨減法輪] DEF-200-212 P1-5 收尾批：crossref 原始 +129、doc_loc +12；"
     "crossref 十七支 class-level docstring（Rule 9 意圖敘事非判準本體）原文分四"
     "批搬至 CrossPlatform_Guard_Line_History.md 抵銷 -184。R118 全輪七列合計 -6"
     "（raw 已 ≤0，兌現款(11)：終止 R116/R117 連兩輪上升）；另 16 行守欄不變式"
     "測試記帳歸回歸鎖軌（記帳誠實度，非必要湊額）。逐項見 "
     "CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91269, 91287, 18,
     "[非淨減法輪][同輪追加] 本表自身編修：新增上一列稽核列＋回歸鎖軌新列＋凍結表二值"
     "（本檔 +18）；以下一列史料搬遷抵銷。逐項見 CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91287, 91264, -23,
     "[同輪追加] 第二批史料搬遷：crossref 再搬三支 class-level docstring（"
     "TestEveryLegalFirstWordIsClassifiable／TestVagueBucketCountingStillWorksWhenReached／"
     "TestClosingRoundProblemsWiring，皆 Rule 9 意圖敘事非判準本體）至 "
     "CrossPlatform_Guard_Line_History.md 同節，crossref 再減 -26；抵銷上一列自身"
     "落地後的殘餘量測差 +3（上一列文字本身的行數在落地當下已與宣告淨額有 3 行"
     "落差，一併於本列吸收）。逐項見 CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91264, 91273, 9,
     "[非淨減法輪][同輪追加] 本表自身收尾編修：新增本列與 frozen 表值同步（本檔 +9）。"
     "逐項見 CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91273, 91265, -8,
     "[同輪追加] 第三批史料搬遷 crossref -12（兩支）；含本列與首列文字訂正 +4。"
     "逐項見 CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91265, 91265, 0,
     "[同輪追加] 前五列文字訂正（補 [非淨減法輪] 標記與逐檔清單指標）與本列自身"
     "相抵，本檔淨額不變。逐項見 CrossPlatform_R118_Debt_Closure.md。"),
    ("R118", 91265, 91247, -18,
     "[同輪追加] 第四批史料搬遷 crossref -21（三支）；含本列自身 +3。逐項見 "
     "CrossPlatform_R118_Debt_Closure.md。"),
    ("R119", 91247, 91384, 137,
     "[非淨減法輪][全額功能軌] P1-6 落地：skip 天花板①②③與 M6 落款④共同變更鎖，逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（test_skip_ceiling_ratchet_direction.py "
     "165→302，+137）。"),
    ("R119", 91384, 91402, 18,
     "[非淨減法輪] 本表自身編修（新增上一列稽核列＋本列自身＋凍結表值同步＋"
     "_REPIN_NET_CAP_SCHEDULE 到期義務兌現列 `(119, 564)` 與重新武裝註解＋"
     "_FROZEN_PREFIX_REWRITE_LEDGER 新列），逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（本檔 +18：7122→7140）。"),
    ("R119", 91402, 91410, 8,
     "[非淨減法輪] test_subprocess_encoding_hygiene 覆審揪出 "
     "_origin_main_head_diff() 兩處 subprocess.run(text=True) 缺 encoding，補 "
     "encoding=\"utf-8\", errors=\"replace\"（+2：302→304）＋本表本列自身編修＋"
     "凍結表值同步，逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（本檔 +6：7140→7146）。"),
    ("R119", 91410, 91417, 7,
     "[非淨減法輪] 前綴協同改寫帳本新列＋本表值同步，逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（本檔 +7：7146→7153）。"),
    ("R119", 91417, 91621, 204,
     "[非淨減法輪] P1-6 批修復包（DEF-200-240 同批延續，push 被 pre-push 擋下後修復）："
     "F1 共同變更鎖判準粒度由檔案級改為剖面鍵值級——原判準連自己新增這道鎖的變更"
     "（`a1fbbba`）都誤判為違規（層③檔案被 touch 但 `_FROZEN_CEILING_MAX` 字面零"
     "變動），新增 `_extract_dict_literal`／`_dict_literal_changed`／"
     "`_source_path_value_changed` 等取數函式與五格反事實測試（含真實重演 "
     "`7f8c96a`／`origin/main..HEAD`）；F2 為 `governance_docs.py` E501 拆行，"
     "零貢獻本檔。逐項見 CrossPlatform_R119_Guard_Repin_Evidence.md"
     "（test_skip_ceiling_ratchet_direction.py 304→508，+204）。"),
    ("R119", 91621, 91630, 9,
     "[非淨減法輪][同輪追加] 本表自身編修（新增上一列稽核列＋凍結表值同步＋"
     "prefix_len 更新本身），同 R95~R101 既有體例。逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（本檔 +9：7153→7162）。"),
    ("R119", 91630, 91634, 4,
     "[非淨減法輪][同輪追加] 本表自身編修（上一列稽核列自身＋凍結表值同步），"
     "同 R95~R101 既有體例。逐項見 CrossPlatform_R119_Guard_Repin_Evidence.md"
     "（本檔 +4：7162→7166）。"),
    ("R119", 91634, 91646, 12,
     "[非淨減法輪][同輪追加] 本表自身編修收斂（上一列稽核列自身 +4／"
     "_FROZEN_PREFIX_REWRITE_LEDGER 新列 +4／本列自身 +4），逐項見 "
     "CrossPlatform_R119_Guard_Repin_Evidence.md（本檔 +12：7166→7178）。"),
    ("R120", 91646, 91776, 130,
     "[非淨減法輪][全額功能軌] P1-7 SD-4/SD-8 落地：RELAY_NEXT 排程失敗視同停止次態"
     "重掛哨兵＋settle_window 外圈例外兜底（新測試三案＋突變六發驗紅，+126）；"
     "SA-4 實彈取證揪出 deny 死規則，va3 鎖改為 Edit 規則承重語意（+4）。逐項見 "
     "CrossPlatform_R120_Debt_Closure.md（test_context_budget_guard.py 9645→9775）。"),
    ("R120", 91776, 91785, 9,
     "[非淨減法輪][同輪追加] 本表自身編修（上一列稽核列＋本列自身＋凍結表值同步＋"
     "prefix_len 更新），同既有體例。逐項見 CrossPlatform_R120_Debt_Closure.md"
     "（本檔 +9：7178→7187）。"),
    ("R120", 91785, 91793, 8,
     "[非淨減法輪][同輪追加] 全套揪出 sha 鏈未接：_FROZEN_PREFIX_REWRITE_LEDGER 追加本輪"
     "鏈接一筆（4554dbed→現值）＋本稽核列＋凍結表值同步＋prefix_len 109→110，逐項見 "
     "CrossPlatform_R120_Debt_Closure.md（本檔 +8：7187→7195）。"),
    ("R122", 91793, 92646, 853,
     "[非淨減法輪][全額功能軌] 精準修復輪三筆 fixed 落地——DEF-200-169 扇出視窗剩餘秒數"
     "（test_context_budget_guard.py +131）／DEF-200-170 MIN_TESTS 判準改綁零相依餘裕軸"
     "（test_run_root_unittests.py +286）／DEF-200-222 archive 併發鎖與縮窄阻斷面（新檔 "
     "test_apply_lock.py +167、test_check_archive_required.py +160、"
     "test_archive_apply_locked.py +102，既有 test_check_defect_log_crossref.py +7）。"
     "逐項見 CrossPlatform_R122_Debt_Closure.md。"),
    ("R122", 92646, 92660, 14,
     "[非淨減法輪][同輪追加] 本表自身編修：凍結表值同步、上一列與本列自身、"
     "prefix_len 110→112，同 R119／R120 既有體例（貼表當下本檔尚未含這兩列，故淨額分兩"
     "列記）。逐項見 CrossPlatform_R122_Debt_Closure.md（本檔 7195→7209）。"),
    ("R122", 92660, 91649, -1011,
     "[淨減法] 護欄層散文搬遷抵銷（款(10)(11) 的合法出口，同 R89／R104 判例）：下列鎖檔"
     "的歷史沿革段落逐塊逐字保全搬至 CrossPlatform_R122_Guard_Prose_Migration.md——"
     "test_check_hooks_liveness.py 3581→3296／test_archive_defect_log.py 3989→3839／"
     "test_run_root_unittests.py 2558→2422／test_bash_probe_spec_contract.py 983→865／"
     "test_dev_start.py 6636→6527／test_install_windows_nightly.py 1469→1385／"
     "test_smoke_ci_sync.py 1334→1258／test_context_budget_guard.py 9906→9835。與本輪"
     "前兩列合計淨額 ≤0 ⇒ 款(11) 連續上升 streak 歸零；同輪兌現 _REPIN_NET_CAP_SCHEDULE "
     "到期義務 (122, 559)。搬遷安全邊界、rejected 清單（四支檔整檔排除＋七段就地還原，"
     "皆因該段落是別的機械物的逐字比對面）與保全檢查見該搬遷檔檔頭。"),
    ("R122", 91649, 91668, 19,
     "[非淨減法輪][同輪追加] 本檔自身編修：兩筆到期義務就地兌現（`_PHASE2_REVIEW_LOG` "
     "追加 `[維持觀察]` 列／_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND 具名展延並把理由逐字"
     "寫在該常數旁）＋凍結表值同步＋prefix_len 與指紋鏈同步＋本列自身＋裸計數措辭訂正"
     "（本檔自訂紀律「散文不得寫死可機械算出的計數」在上一列落地的當回合把作者抓到一次，"
     "照實記）。逐項見 CrossPlatform_R122_Debt_Closure.md。"),
    ("R123", 91668, 91990, 322,
     "[非淨減法輪][全額功能軌] 精準修復輪第二棒落地：DEF-200-200「已過期」述詞四層共用並"
     "分流時刻已過去／時鐘偏移兩義（test_quota_policy.py 3198→3316）／DEF-200-183 剖面鍵"
     "文法 SSOT＋pgextras 軸＋方向鎖 re-key 破洞（test_skip_ceiling_ratchet_direction.py "
     "508→700）／DEF-200-205 PRD §6.2 與 §4.5.9 的模組接上生產呼叫端（回歸鎖落 "
     "AutoClaude/tests，不計本層）。🔴 為何另立輪號而非併入上一棒：上一棒已 commit／push／"
     "雲端全綠＝已收輪，本棒是其後的新一批；併列會讓上一棒的 -125 被本棒抵銷回正、款(11) "
     "的 streak 歸零判定失實——判準本身把「拆輪次」列為合法出口（拆輪次不是拆列）。"
     "逐項見 CrossPlatform_R123_Debt_Closure.md。"),
    ("R126", 91990, 92306, 316,
     "[非淨減法輪][全額功能軌] 落地輪：R121 裁決包 needs-dev 五筆（241／137／244／243 過四方"
     "設計複審後動碼；213 隨 241 治本解除死結）＋八筆小項的回歸鎖同批落地（含本檔自身重釘 +20）——"
     "test_check_defect_log_crossref.py 3858→3891（241 done_ids 兩判準）／"
     "test_context_budget_guard.py 9835→9902（257 等待窗方向鎖＋137 PRD 邊際）／"
     "test_quota_policy.py 3316→3406（244 gate_excluded＋243 tightest 掃描鎖）／"
     "test_smoke_ci_sync.py 1258→1353（951 skip 模組清單同步鎖）／test_run_root_unittests.py "
     "2422→2428（803 具名 fail）／test_doc_loc_baseline_freshness_r60.py 7126→7131（247 幽靈路徑"
     "基線一筆）。款(11)：R123 為連續上升第 1 輪、R124／R125 淨額 0 未記列，本輪為第 2 輪 ⇒ "
     "下一輪淨額必須 ≤ 0（交棒書已明寫）。同輪兌現到期義務 (126, 555) 並重新武裝 128／552。"
     "逐項見 CrossPlatform_R126_Debt_Closure.md。"),
    ("R127", 92306, 92268, -38,
     "[淨減法] 落地輪：DEF-200-133 未追蹤 import 判準落地（test_doc_loc_baseline_freshness_r60.py "
     "新增回歸鎖，全額申報於 _REGRESSION_LANE_LOG 同輪列）；同輪散文搬遷抵銷把主表壓到負值——"
     "test_doc_loc_baseline_freshness_r60.py 7131→7125（同檔沿革散文搬出量大於回歸鎖新增）／"
     "test_context_budget_guard.py 9902→9860（含 DEF-200-260 的 mkdtemp helper 把既有 addCleanup "
     "行併入）／test_quota_policy.py 3406→3396；保全＝CrossPlatform_R127_Guard_Prose_Migration.md。"
     "本檔自身重釘與 U9 到期輪具名展延（7278→7298）。主表淨額 ≤ 0 ⇒ 款(11) 連續上升 streak"
     "（R123／R126）歸零；款(10) 上限 555 未撞。逐項見 CrossPlatform_R127_Debt_Closure.md。"),
    ("R129", 92268, 93610, 1342,
     "[非淨減法輪][全額功能軌] 喚醒鏈零浪費（INV1~5／FIX1~4）＋T-f4b 洩漏止血四個包新增 "
     "+1300 行回歸鎖：test_context_budget_guard.py 9860→11057（+1197）＋"
     "test_mac_endurance_r83.py 1784→1887（+103）；本檔自身＝本 R129 稽核列＋"
     "_REPIN_APPROVED_ROUND_OVERAGE 名冊列＋_REPIN_NET_CAP_SCHEDULE 兌現列 (129,552)＋DUE "
     "重新武裝＋_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列＋_REPIN_APPROVED_ROUND_OVERAGE_MAX_ENTRIES "
     "上修 1→2＋凍結前綴延伸。淨額遠超款(10) 單輪上限 552 ⇒ 走 DEF-200-208 一次性例外名冊（該表 "
     "R129 那一列，主控本 session 核准，精確淨額逐字對上，款(10)(11) 對本輪不計入）；款(11) 另因"
     "前一輪 R127 淨額 −38 已斷 streak 而未觸發。同輪兌現到期義務 (129,552) 並重新武裝 131／550。"
     "逐檔清單見 CrossPlatform_R129_Scan_Findings.md。"),
    ("R130", 93610, 93734, 124,  # round-label-ok：本檔對帳列有既有豁免（同 R126/R129）
     "[非淨減法輪][全額功能軌] M-01 喚醒 tick 自標無人（規則 1 死碼修復）＋M-05 followup "
     "接線端到端測試：test_context_budget_guard.py 11057→11169（+112；"
     "Inv1ScheduledTickMarksUnattendedTest＋Inv2Inv3 接線測試）。本檔自身＝R130 稽核列。"
     "淨額 ≤ cap 552（net_cap_for_round(130)）；連升 streak 第 1／2（前輪 R129＝approved-overage "
     "不計）。逐檔清單見 CrossPlatform_R130_FourParty_Salvage.md。"),
    ("R131", 93734, 94239, 505,  # round-label-ok：本檔對帳列有既有豁免（同 R126/R129/R130）
     "[非淨減法輪][全額功能軌] 喚醒鏈四方審計與三大問題最相關的一批發現經多位小幫手對抗查證"
     "（每項各兩位互不見面獨立重查），其中確認仍是破洞的一批（M-03/M-06/M-07/M-13/M-15/M-16/"
     "M-20）本輪修復並經主控獨立重跑驗證：test_context_budget_guard.py 11169→11628（+459；"
     "INV2 硬擋姿態測試＋INV5 owner 下沉測試＋INV4 端到端測試＋leak_fence 行為測試＋INV/FIX "
     "存在性清單＋Windows 真機 skip 測試）＋test_run_root_unittests.py 2428→2451（+23；"
     "leak_fence AST 接線鎖）＋本檔自身＝R131 稽核列（同 R130 判例）。淨額 ≤ cap 550"
     "（net_cap_for_round(131)）；連升 streak 第 2／2（前輪 R130 為第 1／2，R129＝"
     "approved-overage 不計；下一輪起須 ≤0 或再核准例外）。逐檔清單見 "
     "CrossPlatform_R131_Scan_Findings.md（規則驗證檢查表見 "
     "WakeChain_IronLaws_Verification.md）。"),
    ("R131", 94239, 94449, 210,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 規則6崩潰根因修復"
     "（_register_and_record／_write_relay_best_effort 四站點／endurance_env.plan_dir）"
     "的回歸鎖：test_context_budget_guard.py 11628→11746（+118；RegisterAndRecordSurvives"
     "AVanishedPlanFileTest＋RearmAfterStopAndSentinelEscalateSurviveAVanishedPlanFileTest）"
     "＋test_mac_endurance_r83.py 1887→1949（+62；PlanDirWiringTest＋"
     "ReapPlansDefaultRootFollowsPlanDirTest）＋test_skip_ceiling_ratchet_direction.py "
     "702→706（+4；R131 round-label-ok 註解）＋本檔自身逐檔漂移（+25；本稽核列＋回歸鎖軌列＋"
     "四處 repin_log_problems／repin_growth_problems 呼叫點補 regression_lane 參數＋"
     "_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列）。逐檔清單見 CrossPlatform_R131_Scan_Findings.md"
     "（根因分析見 WakeChain_IronLaws_Verification.md）。"),
    ("R131", 94449, 94548, 99,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 對抗式複審發現：規則6"
     "修復的 rearm／sentinel_rearmed 兩分支此前只把 _register_and_record 失敗寫進同名 log "
     "事件就 return，不清 arm latch、不 loud alert——喚醒鏈可能每輪巡邏悄悄斷線。修復"
     "（session_resume_planner.py 新增 _alert_on_rearm_failure）的回歸鎖："
     "test_context_budget_guard.py 11746→11830（+84；"
     "RearmAndSentinelRearmedBranchesAlsoAlertLoudOnFailureTest）＋本檔自身逐檔漂移"
     "（+15；本稽核列＋回歸鎖軌列＋_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列）。逐檔清單見 "
     "CrossPlatform_R131_Scan_Findings.md（根因分析見 WakeChain_IronLaws_Verification.md）。"),
    ("R132", 94548, 94808, 260,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 另起 R132 而非續記 R131 "
     "係因 R131 的 cap(550)／lane(309) 兩額度已由既有列用盡，非開新一輪迭代四件套。"
     "掌舵者裁決收尾：規則2/3分階段fan-out限制拆除（訂閱制風險模型下主agent喚醒即完全信任，"
     "經SA/SD雙審通過並實測巢狀權限層仍擋git push）＋規則7 leak_fence決定性判死（M-04：改比對"
     "真排程器工作清單前後差集，非僅觀察暫存檔）＋規則8無值宣稱偵測（NAKED_VERDICT_RE，以真實"
     "逐字稿母體校準門檻）＋規則5補macOS真launchd串接測試（此前只有Windows側有）。逐檔清單見 "
     "CrossPlatform_R131_Scan_Findings.md §5（根因分析見 WakeChain_IronLaws_Verification.md）。"),
    ("R132", 94808, 94834, 26,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "（前一筆 R132 稽核列＋對應 _REGRESSION_LANE_LOG 列本身的行數）。詳 "
     "CrossPlatform_R131_Scan_Findings.md §5。"),
    ("R133", 94834, 94886, 52,
     "[非淨減法輪][全額功能軌] DEF-200-274（本機平行執行 opt-in 落地，2026-09-08）："
     "test_run_root_unittests.py 2492→2540（+48）新增 ParallelShardMergeSmokeTest 一支"
     "（AC8：JSON 彙總協定純函式回歸鎖，不真的 spawn subprocess）＋"
     "test_subprocess_encoding_hygiene.py 1599→1603（+4，`tools` 樹掃描檔數下限"
     "131→156 重釘註記）。逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §6。"),
    ("R133", 94886, 94902, 16,
     "[非淨減法輪] 本檔自身逐檔漂移（前一筆稽核列本身的行數，同 R131/R132 既有體例）。"
     "逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §6。"),
    ("R134", 94902, 95041, 139,
     "[非淨減法輪][全額功能軌] DEF-200-274 收尾複審修復：leak_fence 繞過（shard 崩潰時 "
     "parallel_shard.run_parallel() 改為正常回傳失敗態 result，不再 raise SystemExit "
     "穿透 sentinel_lifecycle.leak_fence() 的 rc = run()）之回歸鎖："
     "test_run_root_unittests.py 2540→2679（+139；ParallelShardCrashDoesNotRaiseTest "
     "與 ParallelShardCrashLeakFenceIntegrationTest 兩支，含端到端把假崩潰包進真正 "
     "leak_fence() 驗證收尾快照確實跑完）。逐項見 "
     "docs/06_quality/CrossPlatform_R131_Scan_Findings.md §7 與 "
     "docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md。"),
    ("R134", 95041, 95053, 12,
     "[非淨減法輪] 本檔自身逐檔漂移（新增兩筆稽核列＋前一筆的行數，同 R131/R133 既有"
     "體例）。逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §7。"),
    ("R134", 95053, 95057, 4,
     "[非淨減法輪] 本檔自身逐檔漂移第二次收斂（本列＋前一筆收斂列自身的行數，同 R131 "
     "多列收斂體例）。逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §7。"),
    ("R134", 95057, 95494, 437,
     "[非淨減法輪][回歸鎖軌部分申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 第三輪"
     "對抗式複審收斂批：test_run_root_unittests.py 新增回歸測試"
     "（ParallelShardStderrBackpressureRegressionTest／"
     "ParallelShardMergeResultsMissingKeyStillRaisesTest／"
     "ParallelShardRunParallelExceptionSafetyTest／"
     "ParallelShardMergeExceptionLeakFenceIntegrationTest／"
     "ParallelShardPopenFailureKillsAlreadyStartedProcsTest／"
     "ParallelShardRealSubprocessProtocolIntegrationTest）覆蓋 stderr backpressure "
     "修復、run_parallel() 例外安全網、Popen 失敗孤兒行程清理與真實子行程協定通道。逐項見 "
     "docs/06_quality/CrossPlatform_R131_Scan_Findings.md §8 與 "
     "docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md。"),
    ("R134", 95494, 95505, 11,
     "[非淨減法輪] 本檔自身逐檔漂移（新增前一筆稽核列本身的行數，同 R131/R133 既有"
     "體例）。逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §8。"),
    ("R134", 95505, 95507, 2,
     "[非淨減法輪] 本檔自身逐檔漂移第二次收斂（本列＋前一筆收斂列自身的行數，同 R131 "
     "多列收斂體例）。逐項見 docs/06_quality/CrossPlatform_R131_Scan_Findings.md §8。"),
    ("R134", 95507, 95520, 13, "[非淨減法輪] 詳 CrossPlatform_R131_Scan_Findings.md。"),
    ("R135", 95520, 95639, 119,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 第四輪"
     "四方複審收尾：`test_run_root_unittests.py` +92（work-stealing 動態派工重構＋"
     "LoadBalancingRegressionTest 等回歸測試）、`test_platform_neutral_paths.py` +27"
     "（QA 阻斷條件要求的 TOCTOU 緩解，`_read_text_or_none()` 輔助函式＋三個呼叫點）。"
     "逐項見 CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95639, 95644, 5,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "（新增前一筆稽核列本身的行數，同 R131/R134 既有體例）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95644, 95646, 2,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "第二次收斂（本列＋前一筆收斂列自身的行數，同 R131/R134 多列收斂體例）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95646, 95649, 3,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "第三次收斂（同上）。逐項見 CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95649, 95651, 2,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "第四次收斂（同上）。逐項見 CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95651, 95690, 39,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔漂移"
     "第五次收斂（含本次新增的 _REGRESSION_LANE_LOG／_REPIN_NET_CAP_SCHEDULE／"
     "_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND／_FROZEN_PREFIX_REWRITE_LEDGER／"
     "_PHASE2_REVIEW_LOG 五處到期義務兌現、展延與接鏈本身的行數）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95690, 95745, 55,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] Architect 複審"
     "阻斷條件建議的新回歸測試：`ParallelShardMultipleThreadFailuresAreAllReportedTest`"
     "（多條 worker thread 同時失敗，斷言合併後的例外訊息裡每一筆失敗全部可見，直接"
     "驗證 thread_errors 排空修復）＋修正既存 `_FakeProc` fixture 漏 `returncode` 屬性"
     "的潛在缺口（該修復連帶讓的第二支測試附帶說明段落變長）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 95745, 95762, 17,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔"
     "漂移第六次收斂（新增前兩筆稽核列＋回歸鎖軌新列本身的行數）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R136", 95762, 95823, 61,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 "
     "第四輪第二次對抗式複審收斂：`test_run_root_unittests.py` +61——新增回歸測試"
     "類別 `ParallelShardWorkerThreadBaseExceptionDoesNotEscapeTest`（Architect "
     "finding 1(a)：worker thread 內部拋出非 `Exception` 子類的 `BaseException` "
     "時 `run_parallel()` 不得讓它穿透）、`LoadBalancingRegressionTest`／"
     "`ParallelShardStderrBackpressureRegressionTest` 兩支既有測試的 docstring "
     "重寫（SA finding：計時斷言複合延遲風險收斂、shard 0/1 字面訂正）。逐項見 "
     "CrossPlatform_R136_Scan_Findings.md。"),
    ("R136", 95823, 95843, 20,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 本檔自身逐檔"
     "漂移收斂（新增前一筆稽核列＋回歸鎖軌新列＋前綴重寫接鏈列本身的行數，同 "
     "R131/R134/R135 既有體例）。逐項見 CrossPlatform_R136_Scan_Findings.md。"),
    ("R137", 95843, 95907, 64,
     "[非淨減法輪][全額功能軌] DEF-200-274 第五輪四方獨立複審（Architect/SA/SD/QA）："
     "全庫排查同一 TOCTOU 病灶（平行測試合成暫存模組與治理掃描器競態），逐檔補一道"
     "排除；`parallel_shard.py` 補齊 Ctrl-C 孤兒行程清理與 per-module 計時觀測。"
     "逐項見 CrossPlatform_R137_Scan_Findings.md。"),
    ("R137", 95907, 95925, 18,
     "[非淨減法輪][全額功能軌] 本檔自身逐檔漂移收斂（新增前一筆稽核列＋回歸鎖淨額"
     "上限到期義務兌現列＋前綴重寫接鏈列＋本列本身的行數）。逐項見 "
     "CrossPlatform_R137_Scan_Findings.md。"),
    ("R138", 95925, 95942, 17,
     "[非淨減法輪][全額功能軌] DEF-200-274 第六輪：test_platform_utils_dedup.py 補"
     "_zzz_ 合成暫存模組排除（與 test_pre_push_dispatcher.py／test_ps_engine_ssot.py"
     "同型 TOCTOU 病灶，前五輪排查未涵蓋此檔，+8）；本檔自身逐檔漂移收斂（本列本身"
     "＋_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列，+8）。逐項見 "
     "CrossPlatform_R138_Scan_Findings.md。"),
    ("R139", 95942, 96117, 175,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 "
     "第六輪四方獨立複審（Architect/SA/"
     "SD/QA）共同點名：tools/lib/dispatch_granularity.py 落地時零測試覆蓋，且其"
     "docstring 宣稱『由 test_run_root_unittests.py 回歸鎖看守』查無實據——補上"
     "DispatchGranularityDispatchKeyTest／PlaceholderConstantStaysInSyncTest／"
     "WhitelistHasNoModuleLevelFixturesTest 三個測試類別（`test_run_root_unittests."
     "py` 3335→3486，+151，全額歸回歸鎖軌），docstring 訂正為據實描述；本檔自身"
     "逐檔漂移收斂（本列本身＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列＋"
     "`_REGRESSION_LANE_LOG` 新列本身＋`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列，"
     "+23）。逐項見 CrossPlatform_R139_Scan_Findings.md。"),
    ("R140", 96117, 96240, 123,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 "
     "第七輪：新增負載不均自動偵測（掌舵者要求「未來新熱點不再只能靠人眼」）——"
     "DispatchImbalanceDetectionTest／ReportDispatchImbalanceTest 兩個測試類別"
     "（`test_run_root_unittests.py` 3486→3570，+84）；四方獨立複審（Architect/"
     "SA/SD/QA）共同點名並由 SD 給出修法的 `fair_share` 分母真缺陷，補回歸測試 "
     "`test_fewer_units_than_workers_and_balanced_flags_nothing`"
     "（`test_run_root_unittests.py` 3570→3587，+17），全額歸回歸鎖軌；本檔"
     "（`test_adr_xplat001_c1c2_lock.py`）自身逐檔漂移 +22（新增稽核列＋"
     "`_REGRESSION_LANE_LOG` 新列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列＋"
     "本列自身的行數）。逐項見 docs/06_quality/CrossPlatform_R140_Scan_Findings.md"
     "；詳細證據見 docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_"
     "Evidence.md〈第七輪〉。"),
    ("R141", 96240, 96451, 211,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-274 "
     "第八輪四方獨立複審修復收尾：test_run_root_unittests.py 新增 "
     "WorkerCountFormulaTest／ReportDispatchImbalanceTest（+129）；"
     "test_smoke_ci_sync.py 新增 TestParallelTestsCiWiring（+46）；本檔自身"
     "逐檔漂移 +36，全額歸回歸鎖軌（記帳誠實度分類）。逐項見 "
     "docs/06_quality/CrossPlatform_R141_Scan_Findings.md；詳細證據見 "
     "CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第八輪〉。"),
    ("R142", 96451, 96506, 55,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-277："
     "跨平台假設 meta-test（test_every_lock_in_this_file_holds_under_every_"
     "simulated_platform）模擬 sys.platform='darwin' 時撞見 CPython sysconfig "
     "行程級快取首次暖機時機，組出不存在的 sysconfigdata 模組名炸 "
     "ModuleNotFoundError（CI ubuntu 實測；本機 Mac 因 venv 已暖機測不出原始症狀）。"
     "修法：迴圈前先呼叫 sysconfig.get_config_vars() 暖機真實平台快取；新增 "
     "TestDEF200277SysconfigWarmedBeforePlatformSimulation 源碼順序回歸鎖（production+"
     "test +30）；本檔自身逐檔漂移 +25（新增主表本列＋本軌新列的行數），全額歸本軌"
     "（記帳誠實度分類）。逐項見 docs/06_quality/CrossPlatform_R142_Scan_Findings.md；"
     "詳細證據見 docs/06_quality/CrossPlatform_DEF200277_Sysconfig_"
     "Platform_Sim_Evidence.md。"),
    ("R143", 96506, 96671, 165,
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-275 第四輪：新增 "
     "tools/tests/test_context_window_parity.py（根層 context_budget_guard ↔ SDD LATEST "
     "context_window 的 parity 鎖，+145）＋本檔自身逐檔漂移（主表本列＋本軌新列＋"
     "_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝）＋test_platform_neutral_paths.py 的 "
     "_DIRENT_UNGUARDED_DEBT 42→40 下修註解（+3），全額歸回歸鎖軌。逐檔清單見 "
     "docs/06_quality/CrossPlatform_R143_Scan_Findings.md；證據見 "
     "docs/06_quality/CrossPlatform_DEF200275_Context_Metering_Evidence.md〈第四輪〉。"),
    ("R143", 96671, 96744, 73,
     "[非淨減法輪][同輪追加][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-275 "
     "第四輪第 1 輪審查修復（SA-R4-03）：test_find_git_bash_parity.py::"
     "TestIntegrationGateShellDelegation 補三案候選鏈鑑別（python3 退路／.venv/bin/python "
     "退路／全無 ⇒ rc=1 fail-loud；+60；bug-injection 自證：拔掉兩個退路即 2 失敗）＋本檔"
     "自身逐檔漂移（本列＋回歸鎖軌同輪列＋前綴鏈列，+13），全額歸回歸鎖軌。逐檔清單見 "
     "docs/06_quality/CrossPlatform_R143_Scan_Findings.md §2；證據見同目錄 DEF200275 證據檔。"),
    ("R143", 96744, 97056, 312,
     "[非淨減法輪] R143 同輪三度追加：DEF-200-278 喚醒鏈缺口收尾——新增"
     "test_wake_chain_halt_r278.py（quota_gate halt 交棒 fallback／halt 標記讀寫／"
     "halt_verdict／sentinel_decide halt 分支／check_claim_provenance 詞表擴充的"
     "回歸鎖，+299）＋本檔自身逐檔漂移（新增本列本身，+12）。全額歸本軌"
     "（記帳誠實度分類，非必要湊額）。逐檔清單＝"
     "CrossPlatform_R143_Scan_Findings.md §3；證據見"
     "docs/06_quality/CrossPlatform_DEF200278_Halt_Handoff_Evidence.md。"),  # round-label-ok
    ("R144", 97056, 97186, 130,
     "[非淨減法輪][全額功能軌] DEF-200-275 第五輪 D15：`.claude/hooks/check_claim_"
     "provenance.py` 新增第五個判準 `unbacked_block_claim_hits()`（「被擋／水位」無值"
     "宣稱須有本場 deny／[SDD-FSM]／[SDD-CTX]／used=／--check／kind=／band=／cap=／"
     "權限牆佐證；後三組是對近期真實逐字稿假紅普查加寬出來的，量測方法與命中數見"
     "本檔內判準自身 docstring）。回歸鎖與普查方法全落 test_claim_provenance_r86.py "
     "（新增 `TestTheUnbackedBlockClaimJudgement`／`TestTheUnbackedBlockClaimHookWiring` "
     "兩組合成注入紅綠自證＋檔頭新增判準與普查段落）。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md（本包不寫 docs/06_quality/，細節待收尾窗口"
     "補上；異動僅一檔，無需另立報告）。合法出口逐條實查：刪死碼不適用（新判準此前"
     "不存在）、抽共用層不適用（延續既有判準體例，同構不算重複知識）。"),
    ("R144", 97186, 97203, 17,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移收斂——來源是上一列新增的稽核列本身"
     "（新列文字＋重釘的 `_FROZEN_GUARD_LINES` 數字＋`_REPIN_LOG_FROZEN_PREFIX_LEN`／"
     "`_REPIN_LOG_HISTORY_SHA256` 更新），`--print-guard-lines` 反覆覆核收斂到本行本身"
     "也計入為止，同 R95~R143 既有體例。逐項見 CrossPlatform_R143_Scan_Findings.md。"
     "合法出口逐條實查：無死碼可刪、抽共用層不適用（純數字與註解，無可抽結構）。"),
    ("R144", 97203, 97210, 7,
     "[非淨減法輪][同輪追加] 收斂列：新增 `_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列（把"
     "帳本終點指紋接上現值）造成的本檔自身逐檔漂移。逐項見 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97210, 97330, 120,
     "[非淨減法輪] DEF-200-281（喚醒鏈 halt 標記寫入自檢＋test_quota_policy.py 測試污染"
     "止血；掌舵者任務書明文授權「棘輪表紅了照訊息重釘」，非正式四方複審）：新增 "
     "test_wake_chain_halt_r278.py::HaltMarkerSelfCheckTest（F-1 自檢：now 偏移牆鐘＞"
     "10 分鐘或 reset_at 已過即拒寫，逐位元組重現本輪事故三份污染標記）＋整合鎖"
     "（halt-marker reset_source 過 relay_problems 白名單，真 launchd 端到端演練揪出："
     "修前每次觸發都會自癒並靜默重置 allow_resume），該檔 299→399（+100）；"
     "test_quota_policy.py 該測試補 AUTOSDD_TRACE_DIR／CLAUDE_CODE_SESSION_ID 隔離"
     "（DEF-200-239 同型止血），3396→3416（+20）。guard_self 分桶同輪重釘"
     "（tools/lib/guard_bucket_policy.py）。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md（本包禁寫 docs/06_quality/，待收尾窗口補）。"),
    ("R144", 97330, 97345, 15,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移收斂——來源是上一列新增的稽核列本身。"
     "`--print-guard-lines` 反覆覆核收斂到本行本身也計入為止，同 R95~R143 既有體例。"
     "逐檔清單沿用 CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97345, 97348, 3,
     "[非淨減法輪][同輪追加] 收斂列：上一列自身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97348, 97350, 2,
     "[非淨減法輪][同輪追加] 收斂列：上一列自身造成的兩行漂移。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97350, 97352, 2, "[非淨減法輪][同輪追加] 收斂列：單行壓縮，仍 +2。逐檔清單"
     "沿用 CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97352, 97353, 1, "[非淨減法輪][同輪追加] 收斂列：單行 +1 定點。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97353, 97358, 5, "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的漂移，反覆"
     "覆核收斂至此。逐檔清單沿用 CrossPlatform_R143_Scan_Findings.md。"),  # noqa: E501
    ("R144", 97358, 97364, 6, "[非淨減法輪][同輪追加] DEF-200-281 現已登記於帳本，補"
     "`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列＋本檔自身漂移（含本列覆核收斂）。逐檔"
     "清單沿用 CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97364, 97456, 92,
     "[非淨減法輪] DEF-200-281 第二輪（複審點名的 RC-3／naive-now 修復包）：新增 "
     "test_wake_chain_halt_r278.py::HaltLatchIsSessionScopedTest（halt 閂鎖鍵須含 sid，"
     "否則同一 reset 視窗內第二個撞 halt 的 session 被第一個的機器級閂鎖誤擋，永遠拿不到"
     "自己的 halt 標記——兩支紅端：`test_two_sessions_in_the_same_window_both_get_their_"
     "own_marker`／`test_same_session_repeated_halt_does_not_rewrite_or_respawn`）＋"
     "`HaltMarkerSelfCheckTest::test_naive_now_is_rejected_not_crashed`（`now` 缺 tzinfo "
     "時 `halt_marker_or_rejection()` 拒寫而非拋 TypeError 崩掉整條武裝路徑），"
     "該檔 400→492（+92）。掌舵者任務書明文授權「棘輪表紅了照訊息重釘」，非正式四方複審"
     "（同 R144 前一列 DEF-200-281 首輪體例）。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97456, 97466, 10,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移收斂——來源是上一列新增的稽核列本身。"
     "`--print-guard-lines` 反覆覆核收斂到本行本身也計入為止，同 R95~R143 既有體例。"
     "逐檔清單沿用 CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97466, 97469, 3,
     "[非淨減法輪][同輪追加] 收斂列：上一列自身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97469, 97474, 5,
     "[非淨減法輪][同輪追加] 收斂列：上一列自身造成的五行漂移。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97474, 97477, 3,
     "[非淨減法輪][同輪追加] 收斂列：三行漂移。逐檔清單沿用 "
     "CrossPlatform_R143_Scan_Findings.md。"),
    ("R144", 97477, 97480, 3,
     "[非淨減法輪] 逐檔清單＝CrossPlatform_R143_Scan_Findings.md"),
    ("R144", 97480, 97488, 8,
     "[非淨減法輪] 收斂列：`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列造成的漂移。逐檔清單＝"
     "CrossPlatform_R143_Scan_Findings.md"),
    ("R145", 97488, 98236, 748,
     "[非淨減法輪] DEF-200-275 第六輪：四方複審 REJECT→D17～D25 修復→修後複審全 APPROVE。新增 t"
     "est_root_guard_known_model_r145.py／test_sentinel_tick_e2e_r145.py 兩支鎖檔，test_wake_ch"
     "ain_halt_r278／test_context_budget_guard／test_claim_provenance_r86／test_check_hooks_liv"
     "eness 四支擴充（Dev-Trim 已搬 87 行史料進證據檔）。全額申報回歸鎖軌（皆為 DEF-200-275／27"
     "9／280／283 結案回歸鎖，見 _REGRESSION_LANE_LOG），軌上限超額走 _REGRESSION_LANE_APPROVED"
     "_OVERAGE 具名一次性例外（四方複審核准）。本列、到期兌現列、重新武裝註解、軌表列與名冊列的"
     "自身行數已計入淨額。逐檔清單＝CrossPlatform_R145_Scan_Findings.md"),
    ("R146", 98236, 98196, -40,
     "[淨減法輪] DEF-200-275 第七輪收尾單人窗口重釘：package A（D27 根層⑥階查表收斂＋"
     "sdd_latest 快取）／package B（D28 telemetry writeback 守衛）對 "
     "test_context_window_parity／test_context_budget_guard／test_root_guard_known_"
     "model_r145 的合法新增，加上 Dev-Trim7 十二支測試檔散文搬遷抵銷，造成本表多檔逐檔漂移"
     "（淨額為負，不受款(9)[未附刪除清單]約束；逐檔清單以下表為準）。逐檔清單＝"
     "CrossPlatform_R145_Scan_Findings.md〈第七輪附記〉節。"),
    ("R146", 98196, 98211, 15,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移：上一列稽核列＋本列本身＋"
     "`_REPIN_LOG_FROZEN_PREFIX_LEN` 172→174 涵蓋新列所需的反覆覆核收斂，同 R95~R145 "
     "既有體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈第七輪附記〉節。"),
    ("R146", 98211, 98165, -46,
     "[淨減法輪][同輪續] DEF-200-287／DEF-200-288 收尾：功能軌＝新增 "
     "test_statusline_context_feed.py＋test_context_budget_guard.py 的 "
     "HarnessFeedStageTest＋test_context_window_parity.py 的 HarnessStageParityTest；"
     "回歸鎖軌＝test_check_hooks_liveness.py 的 TestConversationLedgerChildTimeoutParity"
     "（DEF-200-287 W-3）；抵銷＝Dev-Trim8 十五支 tools/tests/*.py 搬約 80 段歷史敘事。"
     "不使用任何例外配額。逐檔清單＝CrossPlatform_R145_Scan_Findings.md〈第七輪附記"
     "（R146）〉節與證據檔〈第七輪追加 A／B〉。"),
    ("R146", 98165, 98166, 1,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移：上一列稽核列本身造成的一行漂移，同 "
     "R95~R145 既有體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈第七輪附記"
     "（R146）〉節。"),
    ("R146", 98166, 98170, 4,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移：上一列稽核列本身再造成的四行漂移，同 "
     "R95~R145 既有體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈第七輪附記"
     "（R146）〉節。"),
    ("R146", 98170, 98174, 4,
     "[非淨減法輪][同輪追加] 收斂列：`_FROZEN_GUARD_LINES` 表更新（自身行數計入）造成的"
     "四行漂移，同 R95~R145 既有體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md"
     "〈第七輪附記（R146）〉節。"),
    ("R146", 98174, 98178, 4,
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的四行漂移，同 R95~R145 既有體例。"
     "逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈第七輪附記（R146）〉節。"),
    ("R146", 98178, 98181, 3,
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈第七輪附記（R146）〉節。"),
    ("R146", 98181, 98195, 14,
     "[非淨減法輪][同輪追加] 收斂列：本檔自身歷次覆核收斂（`_FROZEN_GUARD_LINES` 二次"
     "更新、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、`_REPIN_LOG_FROZEN_PREFIX_LEN`／"
     "`_REPIN_LOG_HISTORY_SHA256` 重釘）累計造成的十三行漂移，同 R95~R145 既有體例。"
     "逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈第七輪附記（R146）〉節。"),
    ("R147", 98195, 98823, 628,
     "[非淨減法輪] DEF-200-274 第九輪收尾單人窗口重釘：test_run_root_unittests.py +610"
     "（P1/P0 zshrc 假紅根治＝ShouldRunParallelDecisionTest／RunWithFloorNeverParallelize"
     "SyntheticTreeTest／`_zero_dep_child_env()`＋ZeroDepProbeForcesSequentialChildEnvTest"
     " 119 行；既有缺陷修復＝ParallelTimingCacheLoadHintsTest（快取壞檔容錯＋bool誤判計"
     "時回歸）／ParallelShardSigtermCleanupTest／ParallelShardSigtermIgnoredOffMainThread"
     "Test 151 行，兩者全額申報回歸鎖軌；LPT 排序／保存／過期回報／大批持久化＋自動細分＋"
     "不均偵測v2＋worker 數印出＋既有 cap 8→9 調整 340 行全額歸功能軌）＋test_pre_push_"
     "dispatcher.py +18（compileall 遷移語法偵測回歸鎖，功能軌）。分軌詳見 "
     "_REGRESSION_LANE_LOG 本輪列。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md"
     "〈第七輪附記〉節之後續，詳細版見 docs/06_quality/CrossPlatform_DEF200274_Parallel_"
     "Tests_Evidence.md〈第九輪〉。本列、到期兌現列、重新武裝與軌表列的自身行數已計入淨"
     "額。"),
    ("R147", 98823, 98835, 12,
     "[非淨減法輪][同輪追加] 本檔自身逐檔漂移：上一列稽核列本身造成的十二行漂移，同 "
     "R95~R146 既有體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98835, 98838, 3,
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98838, 98840, 2,
     "[非淨減法輪][同輪追加] 收斂列：兩行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98840, 98841, 1,
     "[非淨減法輪][同輪追加] 收斂列：一行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98841, 98861, 20,
     "[非淨減法輪][同輪追加] 收斂列：_REGRESSION_LANE_LOG 新列＋"
     "_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝造成的二十行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98861, 98865, 4,
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的四行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98865, 98868, 3,
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98868, 98871, 3,
     "[非淨減法輪][同輪追加] 收斂列，見 "
     "CrossPlatform_R145_Scan_Findings.md〈R147〉。"),
    ("R147", 98871, 98872, 1,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續〉。"),
    ("R147", 98872, 98873, 1,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續2〉。"),
    ("R147", 98873, 98886, 13,
     "[非淨減法輪][同輪追加] 收斂列：_PHASE2_REVIEW_LOG 新列＋"
     "_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND 具名展延 147→152 造成的十三行漂移。"
     "逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98886, 98890, 4,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續3〉。"),
    ("R147", 98890, 98891, 1,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續4〉。"),
    ("R147", 98891, 98892, 1,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續5〉。"),
    ("R147", 98892, 98893, 1,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續6〉。"),
    ("R147", 98893, 98895, 2,
     "[非淨減法輪][同輪追加] 收斂列（含本列自身），"
     "CrossPlatform_R145_Scan_Findings.md〈續7〉。"),
    ("R147", 98895, 98911, 16,
     "[非淨減法輪][同輪追加] 收斂列：E501 存量債棘輪折行（把過長單行列拆成雙行，"
     "折行本身造成的十六行漂移）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R147", 98911, 98915, 4,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續8〉。"),
    ("R147", 98915, 98918, 3,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續9〉。"),
    ("R147", 98918, 98921, 3,
     "[非淨減法輪][同輪追加] 收斂列，"
     "CrossPlatform_R145_Scan_Findings.md〈續10〉。"),
    ("R147", 98921, 98927, 6,
     "[非淨減法輪][同輪追加] 收斂列（含本列自身收斂），"
     "CrossPlatform_R145_Scan_Findings.md〈續11〉。"),
    ("R147", 98927, 98943, 16,
     "[非淨減法輪][同輪追加] 主控 CI 複驗修正：`test_run_root_unittests.py` "
     "4258→4268（Windows 上 SIGTERM 測試改為不自殺的平台分支＋CI 多印 "
     "`::warning::` 的計數修正）+10，全額歸功能軌（同一批新能力測試的 CI "
     "相容修正，非回歸鎖）＋本列自身收斂 +6。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R147 沿用〉。"),
    ("R148", 98943, 99336, 393,
     "[非淨減法輪] DEF-200-274 第十輪收尾單人窗口：`test_run_root_unittests.py` +175"
     "（D2 兩支平行回歸鎖：`RunParallelStalenessAdvisoryCiSymmetryTest`／"
     "`ParallelMergeResultSkipCensusParityTest`）；`test_doc_loc_baseline_freshness_r60.py` "
     "+61（D1：139.9s 臨界測試拆三個具名平台子類別＋一致性回歸鎖）；"
     "`test_wake_chain_halt_r278.py` +36（包 C：`HALT_MARKER_ACTIVITY_SKEW_SECONDS` "
     "三支近界回歸鎖）；新檔 `test_ci_gate_xdist_allowlist.py` +121（修 2：ci-gate.sh "
     "xdist 允許清單回歸鎖，遷自 AISDLC_SDD 樹、同 D32 status line 先例，非全新判準面）。"
     "四者皆回歸鎖軌，全額計入，非淨減法輪。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R148", 99336, 99375, 39,
     "[非淨減法輪][同輪追加] 收斂列：本表（`test_adr_xplat001_c1c2_lock.py` 自身）新增"
     "上一列＋`_FROZEN_PREFIX_REWRITE_LEDGER` 追加列＋`_REGRESSION_LANE_LOG` 追加列＋"
     "`_REGRESSION_LANE_APPROVED_OVERAGE` 追加列所造成的行數漂移，數字由 "
     "--print-guard-lines 覆核收斂到本行本身也計入為止，同既有體例。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R148", 99375, 99386, 11,
     "[非淨減法輪][全額功能軌][同輪追加] 四方複審發現：`python_symbol_index()`／"
     "`collect_symbol_claims()` 對 `glob()` 快照後才 `read_text()`，平行派工下"
     "`LoadBalancingRegressionTest` 於 `tools/tests/` 內短暫寫入又刪除的合成 `.py` 檔"
     "會在兩者之間消失、炸 `FileNotFoundError`（D1 拆分後同批平台模擬類別數增加、"
     "暴露機率上升）；修法：兩處各包一層 `try/except FileNotFoundError: continue`，"
     "與函式檔頭既有「漏報比誤報安全」方向一致，非新判準面、屬硬化非回歸鎖。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R148", 99386, 99393, 7,
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列：本表自身新增上一列所造成的行數漂移，"
     "數字由 --print-guard-lines 覆核收斂到本行本身也計入為止，同既有體例。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R148", 99393, 99396, 3,
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列（含本列自身收斂），同既有體例。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈續〉。"),
    ("R148", 99396, 99400, 4,
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列（含本列自身收斂），同既有體例。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈續2〉。"),
    ("R148", 99400, 99407, 7,
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列：上四列各自補 CrossPlatform 逐檔清單指標"
     "所造成的行數漂移。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈續3〉。"),
    ("R148", 99407, 99410, 3,
     "[非淨減法輪][全額功能軌][同輪追加] 全套第四次驗證跑時四方複審再發現："
     "`TestR81GhostPathClaims._FLIP_PROBE` 是固定檔名，D1 拆分後多個平行 worker 行程"
     "各自跑一次 sibling suite 時互相撞見對方的建檔／刪檔；改帶 `os.getpid()` 隔離"
     "（同 `LoadBalancingRegressionTest` 既有慣例），全額歸功能軌，非回歸鎖。逐檔清單"
     "沿用 CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R148", 99410, 99419, 9,
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列：上一列自身新增所造成的行數漂移，同既有"
     "體例。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈續4〉。"),
    ("R149", 99419, 99696, 277,  # round-label-ok：DEF-200-293/294/295 回歸鎖，全額歸回歸鎖軌
     "[非淨減法輪] DEF-200-293（census 改餵檔案路徑非 stdin）／DEF-200-294（子 hook 直譯器候選"
     "鏈根層優先＋健康探針）／DEF-200-295（--dist loadgroup 判準改問 SSOT）三筆缺陷的回歸鎖與 "
     "fake-repo stub：test_pre_push_dispatcher.py 704→981（+277，含 E501 存量債棘輪折行），"
     "全額歸回歸鎖軌（結案證據，見 _REGRESSION_LANE_LOG 同輪列）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R149 沿用〉。"),
    ("R149", 99696, 99712, 16,
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列"
     "所造成的行數漂移，全額歸回歸鎖軌（同上一列理由）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R149 沿用〉。"),
    ("R149", 99712, 99719, 7,
     "[非淨減法輪][同輪追加] 收斂列（含本列自身收斂），全額歸回歸鎖軌（同既有體例）。"
     "逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md〈R149 沿用〉。"),
    ("R149", 99719, 99726, 7,
     "[非淨減法輪][同輪追加] 收斂列（含本列自身與 _FROZEN_PREFIX_REWRITE_LEDGER 接鏈列"
     "自身收斂），全額歸回歸鎖軌（同既有體例）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R149 沿用〉。"),
    ("R150", 99726, 99825, 99,  # round-label-ok：DEF-200-297/299 回歸鎖，全額歸回歸鎖軌
     "[非淨減法輪] DEF-200-297（單一 .venv 收斂：子 hook 候選鏈移除子專案 venv fallback"
     "＋dev_start 雜散 venv advisory）／DEF-200-299（DEF-200-296 回歸鎖鑑別力補強）"
     "的回歸鎖：test_pre_push_dispatcher.py 981→1016（+35）／test_dev_start.py "
     "6529→6576（+47）／test_context_budget_guard.py 12160→12177（+17），全額歸"
     "回歸鎖軌（結案證據，見 _REGRESSION_LANE_LOG 同輪列）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R150 沿用〉。"),
    ("R150", 99825, 99845, 20,
     "[非淨減法輪][同輪追加] 收斂列（含本列自身、回歸鎖軌列與 _FROZEN_PREFIX_REWRITE_LEDGER"
     " 接鏈列自身收斂），全額歸回歸鎖軌（同既有體例）。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md〈R150 沿用〉。"),
    ("R151", 99845, 99812, -33,  # round-label-ok：DEF-200-301～306 單一 .venv 收斂收尾，淨減法輪
     "[淨減法輪] DEF-200-301（hook 載具單一 .venv 身分鎖，新檔 test_single_venv_identity.py）／"
     "DEF-200-302（nightly 釘根層 .venv：test_nightly_interpreter_determinism.py 刪 A／D 兩類、"
     "增 E 類）／DEF-200-303（剖面 re-key：test_skip_ceiling_ratchet_direction.py）／"
     "DEF-200-306（clean_venv_carrier，新檔 test_clean_venv_carrier.py）的新增，以 Dev-Trim 兩棒"
     "對 tools/tests 多支鎖檔的史料散文搬遷抵銷（淨額為負，不受款(9)[未附刪除清單]約束；"
     "本表自身重釘漂移含於本列）。逐檔清單＝CrossPlatform_R145_Scan_Findings.md〈R151 沿用〉節。"),
    ("R152", 99812, 100056, 244,  # round-label-ok：DEF-200-307～309 單一 .venv 四方審查殘餘回歸鎖
     "[非淨減法輪] DEF-200-307（mac nightly／smoke 釘死根層 .venv 的 F 項斷言）／DEF-200-308"
     "（雜散 venv 全樹遞迴掃描＋step_venv 擋下）／DEF-200-309（clean_venv_carrier 建立失敗必"
     "清理）三筆缺陷的回歸鎖：test_nightly_interpreter_determinism.py +72／test_dev_start.py "
     "+109／test_clean_venv_carrier.py +63，全額歸回歸鎖軌（見 _REGRESSION_LANE_LOG 同輪列）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈R152 沿用〉節。"),
    ("R152", 100056, 100057, 1,  # round-label-ok：DEF-200-310 過期字面訂正，非回歸鎖
     "[非淨減法輪] DEF-200-310：test_windowsapps_guard_cross_consistency.py 過期字面訂正"
     "折行（+1），性質是散文訂正非回歸鎖，全額歸功能軌、不計入回歸鎖軌淨額（見 "
     "_REGRESSION_LANE_LOG 同輪列的排除說明）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈R152 沿用〉節。"),
    ("R152", 100057, 100088, 31,  # round-label-ok：本表自身重釘漂移（單一收斂列，含本列自身）
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上兩列、"
     "`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列與 _ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND 具名"
     "展延 152→157 所造成的行數漂移（含本列自身收斂），全額歸回歸鎖軌（同既有體例）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈R152 沿用〉。"),
    ("R152", 100088, 100098, 10,  # round-label-ok：DEF-200-312 首晚 nightly 真跑抓到的測試修正
     "[非淨減法輪][同輪追加] DEF-200-312（DEF-200-302 釘死根層 .venv 後首晚 nightly 真跑：schtasks"
     " 最高權限下 test_find_git_bash_parity.py 的 _real_shim symlink venv launcher ⇒ rc=106，"
     "改 Windows 一律 shebang 包裝）的回歸鎖修正，含本列自身收斂，全額歸回歸鎖軌。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈R152 沿用〉。"),
    ("R152", 100098, 100156, 58,  # round-label-ok：DEF-200-314 mac launchd nightly 三症狀修復
     "[非淨減法輪][全額功能軌][同輪追加] DEF-200-314（mac launchd nightly 三症狀：S1 PATH 缺 "
     "Homebrew／S2 兩個 darwin+nopg 剖面未登記／S3 `.sh` 缺 --unattended）的新增測試涵蓋："
     "test_nightly_interpreter_determinism.py +58（新增 G 項兩支斷言，先紅後綠實證：mac "
     "對稱 --unattended 呼叫、Homebrew bin 存在性探測）。逐檔清單見 "
     "CrossPlatform_R152_DEF200314_MacNightly_Evidence.md〈R152 沿用〉。"),
    ("R152", 100156, 100169, 13,  # round-label-ok：本表自身新增上一列＋鏈接列所造成的行數漂移
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）"
     "新增上一列與 `_FROZEN_PREFIX_REWRITE_LEDGER` 鏈接列所造成的行數漂移（含本列自身"
     "收斂）。逐檔清單見 CrossPlatform_R152_DEF200314_MacNightly_Evidence.md〈R152 沿用〉。"),
    ("R152", 100169, 100198, 29,  # round-label-ok：DEF-200-314 四方複審四項非阻斷修正
     "[非淨減法輪][全額功能軌][同輪追加] DEF-200-314 四方複審修正：test_nightly_"
     "interpreter_determinism.py +29（Homebrew append-only 位置鎖三支斷言＋"
     "run_stage 3 整行 unattended 鎖＋docstring「四件事」訂正為「五件事」）。逐檔"
     "清單見 CrossPlatform_R152_DEF200314_MacNightly_Evidence.md〈R152 沿用〉。"),
    ("R152", 100198, 100211, 13,  # round-label-ok：本表自身新增上一列＋鏈接列所造成的行數漂移
     "[非淨減法輪][全額功能軌][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）"
     "新增上一列與 `_FROZEN_PREFIX_REWRITE_LEDGER` 鏈接列所造成的行數漂移（含本列"
     "自身收斂）。逐檔清單見 CrossPlatform_R152_DEF200314_MacNightly_Evidence.md"
     "〈R152 沿用〉。"),
    ("R153", 100211, 100656, 445,  # round-label-ok：DEF-200-289／290／292／317／318 多 CPU 四方審查收尾
     "[非淨減法輪] DEF-200-289（跨 leg CPU 預算 SSOT：tools/lib/cpu_budget.py＋worker_count() "
     "委派＋pre-push／ci-gate.sh／ci-gate.ps1 匯出）／DEF-200-290（nightly-full 新鮮度守衛補 "
     "headSha 涵蓋 advisory）／DEF-200-292（nightly 告警 label 自癒＋開單失敗不得靜默）／"
     "DEF-200-317（AutoClaude addopts xdist 旗標無鎖）／DEF-200-318（ci-gate.ps1 fallback "
     "xdist 判讀鎖）五筆的鎖：test_cpu_budget.py +158（新判準能力鎖檔，全額功能軌）／"
     "test_ci_gate_xdist_allowlist.py 121→213（+92，回歸鎖軌）／test_run_root_unittests.py "
     "4443→4458（+15，回歸鎖軌）／test_workflow_permission_concurrency_lock.py 1406→1580"
     "（+174＝DEF-200-292 自癒鎖 105 回歸鎖軌＋DEF-200-290 SHA 新判準鎖 69 功能軌）。"
     "＋test_dev_start.py +6（pidfile TOCTOU 硬化）。分軌見 _REGRESSION_LANE_LOG 同輪列；逐檔見"
     "CrossPlatform_R145_Scan_Findings.md〈第十五輪附記（R153）〉。"),
    ("R153", 100656, 100695, 39,  # round-label-ok：本表自身重釘漂移（單一收斂列，含本列自身）
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "`_REGRESSION_LANE_LOG` 同輪新列、`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列 (153, 539)＋"
     "重新武裝 155／538、`_PHASE2_REVIEW_LOG` 同輪新列、`_FROZEN_PREFIX_REWRITE_LEDGER` "
     "接鏈列與凍結前綴 228→230 所造成的行數漂移（含本列自身收斂），全額歸回歸鎖軌"
     "（同既有體例）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第十五輪附記（R153）〉。"),
    ("R154", 100695, 100691, -4,  # round-label-ok：DEF-200-319／320 複審收尾，淨減法輪
     "[淨減法輪] 內容 -2：test_dev_start.py 6655→6653（DEF-200-319 三處同型 pidfile 輪詢抽成"
     "模組層 _wait_pid_text，第三支同輪補硬化並移除 sleep(0.3) 權宜緩衝）；"
     "test_ci_gate_xdist_allowlist.py 213→213（DEF-200-320 匯出接線鎖合併為 subTest 一支並擴到"
     "兩支 nightly-full workflow）。本表自身新增本列／接鏈列的漂移以 repin_growth_problems() "
     "docstring 兩段史料搬遷 CrossPlatform_Guard_Line_History.md〈repin_growth_problems 分軌與"
     "例外名冊 WHY〉節抵銷（淨額為負，不受款(9)約束；本表自身重釘漂移含於本列）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第十六輪附記（R154）〉。"),
    ("R155", 100691, 101503, 812,  # round-label-ok：DEF-200-315／321／322／323 收尾
     "[非淨減法輪] DEF-200-315／321／322／323 收尾（互動式入口 SSOT 化／root-infra-ci "
     "jq 判準／雜散 venv 守衛補洞／uv 第二顆 venv）的新增測試涵蓋："
     "test_nightly_interpreter_determinism.py（H 項新判準能力鎖：本機缺席 fail-loud／"
     "CI 容許 PATH／逃生口三情境）為最大宗，其餘散落 windowsapps_guard 兩支、"
     "test_dev_start.py、test_pre_commit_dispatcher_sigpipe.py、"
     "test_workflow_permission_concurrency_lock.py 等檔。分軌見 _REGRESSION_LANE_LOG "
     "同輪列；逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第十七輪附記（R155）〉。"),
    ("R155", 101503, 101532, 29,  # round-label-ok：本表自身重釘漂移（單一收斂列，含本列自身）
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增"
     "上一列、`_REGRESSION_LANE_LOG` 同輪新列、`_REPIN_NET_CAP_SCHEDULE` 到期義務"
     "兌現列 (155, 538)＋重新武裝 157／537、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列與"
     "凍結前綴 231→233 所造成的行數漂移（含本列自身收斂），全額歸回歸鎖軌"
     "（同既有體例）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第十七輪附記"
     "（R155）〉。"),
    ("R156", 101532, 101585, 53,  # round-label-ok：DEF-200-324 pre-push 整合閘門修復，另起本輪
     "[非淨減法輪] DEF-200-324（tools/integration_gate_core.py 兩處 AutoClaude pytest "
     "呼叫補 `--dist loadgroup` 判準，PG 在場撞 X1 守門 rc=4）另起本輪（判例 "
     "R132／R136：上一輪主軌額度用盡）：test_pre_push_dispatcher.py 新增 "
     "TestIntegrationGateCorePgDistArgs 四支行為測試，全額為缺陷回歸鎖。分軌見 "
     "_REGRESSION_LANE_LOG 同輪列；逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十八輪附記（R156）〉。"),
    ("R156", 101585, 101607, 22,  # round-label-ok：本表自身重釘漂移（單一收斂列，含本列自身）
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增"
     "上一列、`_REGRESSION_LANE_LOG` 同輪新列、`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列"
     "與凍結前綴 233→235 所造成的行數漂移（含本列自身收斂），保守全額歸主軌"
     "（本輪連升 2／2 到頂：R157 必須淨額 ≤0）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十八輪附記（R156）〉。"),
    ("R157", 101607, 101639, 32,  # round-label-ok：多 CPU 第十四輪＋DEF-200-325 對話框根治
     "[非淨減法輪][回歸鎖軌申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-325／326／327／"
     "330 收尾：test_windowsapps_guard_cross_consistency（+13 鎖 −17 史料）、"
     "test_ci_gate_xdist_allowlist（+19）、test_cpu_budget（+29）、test_run_root_unittests"
     "（+14 鎖 −11 史料）、本檔 _zzz_ 暫態排除（+6）；史料搬遷至 "
     "CrossPlatform_Guard_Line_History.md〈R157 …WHY〉兩節抵銷。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十九輪附記（R157）〉。"),
    ("R157", 101639, 101669, 30,  # round-label-ok：本表自身重釘漂移（單一收斂列，含本列自身）
     "[非淨減法輪][同輪追加] 收斂列：本表新增上一列、`_REGRESSION_LANE_LOG` 同輪新列、"
     "`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列 (157, 537)＋重新武裝 159／536、"
     "`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列與凍結前綴 235→237 所造成的行數漂移"
     "（含本列自身收斂），保守全額歸主軌。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十九輪附記（R157）〉。"),
    ("R158", 101669, 102515, 846,
     "[非淨減法輪] 收尾單人窗口：三支新回歸鎖 install_statusline／sdd_hook_router_r158／"
     "session_brief（+297／+189／+220）＋context_budget_guard +117／"
     "platform_neutral_paths +4／mac_endurance_r83 +3（P6 行為變更同步訂正）／本表"
     "+16（覆核收斂）。309 行轉入回歸鎖軌，本列原始總量（846−309＝537，貼齊上限）。"
     "逐項見 CrossPlatform_R158_SessionGate_Statusline_Evidence.md。"),
    ("R159", 102515, 102842, 327,  # round-label-ok：多 CPU 第十五輪 DEF-200-345～348 收尾單人窗口
     "[非淨減法輪] 四方獨立審查覆核前輪宣稱後三包修復：test_cpu_budget +153（DEF-200-347 免 "
     "psutil 偵測：DetectPhysicalCountTest +35 結案鎖、平台解析／分派鎖 +118 功能軌）、"
     "test_context_budget_guard +78＋劃界 docstring +3（DEF-200-346 pid 歸因）、"
     "test_check_defect_log_crossref +42（DEF-200-345 整班隔離）、test_ci_gate_xdist_allowlist "
     "+25（DEF-200-348 廣播文字鎖）＋本表自身漂移（主表五格、回歸鎖軌新列、cap 到期兌現 "
     "(159, 536)＋重新武裝 161／535、接鏈列、凍結前綴 238→239）。180 行轉入回歸鎖軌"
     "（A 120＋C 25＋B 結案鎖 35），主軌＝本列淨額−180；連續上升第二輪（上限 2），"
     "下一輪主軌必須 ≤0。逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第二十輪附記（R159）〉。"),
    ("R163", 102842, 102914, 72,  # round-label-ok：多 CPU 第十九輪 DEF-200-354 收尾單人窗口
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] 四方獨立審查覆核前輪宣稱後 "
     "QA 全洩漏矩陣命中 DEF-200-354：test_wake_chain_halt_r278 +53（setUpModule ENV_SPEC pin "
     "＋EnvSpecLeakIsolationTest 兩支巢狀鎖；純史料一段搬 R86 §G）＋本表自身漂移 +19（本列＋回歸"
     "鎖軌列＋cap 到期兌現 (163, 535) 並重新武裝 165／534＋ROOT-TOOLS 展延 162→168＋接鏈列＋凍結"
     "前綴 239→240＋sha）。主軌＝本列淨額−回歸鎖軌同額＝0，連續上升歸零（前兩輪 R158／R159）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈第二十一輪附記（R163）〉；證據見 "
     "CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第十九輪〉。"),
    ("R164", 102914, 103490, 576,  # round-label-ok：DEF-200-358 修復窗口
     "[非淨減法輪][回歸鎖軌部分申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-358（dev_start "
     "[1/7] 在雙 clone 拓撲下把本機狀態檔當「專案上次開發平台」回報）結案回歸鎖："
     "test_dev_platform_provenance.py 新檔 +554（prepare-commit-msg／commit-msg 寫端行為含互動式"
     "編輯器與主路徑／trailer 與內容啟發式讀端／apply_trailers／[1/7] 三行報告／HOOK_FILENAMES "
     "交叉鎖，全數為新）＋test_windowsapps_guard_bash_parity 呼叫者名冊 +2＋test_dev_start 常數"
     "鎖改讀 SSOT +1＋本表自身漂移 +19。回歸鎖軌申報 309（＝軌上限；新檔全為結案回歸鎖，超出"
     "上限的 245 與名冊、常數鎖、本表自身漂移一併誠實歸主軌＝267，不申請一次性例外），主軌 > 0："
     "連續上升第一輪（前一輪主軌 0）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈DEF-200-358 附記（R164）〉；帳本見 DEF-200-358 該筆。"),
    ("R165", 103490, 103705, 215,  # round-label-ok：DEF-200-359 修復窗口
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-359（WindowsSmoke "
     "[3/9] 同行程呼叫安裝器且無 AUTOSDD_ALLOW_PATH_PYTHON 逃生口，GitHooksInstallCommon.ps1 頂層 "
     "[Environment]::Exit(1) 帶走整支 smoke；[7/9]／mac 3b/3d 同型空洞通過）結案回歸鎖："
     "test_smoke_ci_sync.py TestWorktreeRejectProbesAreNotHollow（標記 SSOT 對齊／ps1 函式體"
     "與 sh 區塊不空洞／紅綠自證）＋_code_only 剝區塊註解；test_git_hooks_install_common.py "
     "TestAssertNotLinkedWorktreeMarker（真 worktree 直呼 CLI 三分支／cp950 round-trip＋isascii）；"
     "本表自身漂移（本列＋回歸鎖軌列＋cap 到期兌現 (165, 534) 並重新武裝 167／533＋接鏈列＋"
     "凍結前綴 241→242＋sha＋PHASE2 到期新列）。全額歸回歸鎖軌（結案鎖與記帳誠實度分類，"
     "同 R163 先例），主軌 0：連續上升歸零（前一輪 R164 主軌 267）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈DEF-200-359 附記（R165）〉；帳本見 DEF-200-359 該筆。"),
    ("R166", 103705, 104013, 308,  # round-label-ok：DEF-200-360 修復窗口
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-360（dev_start "
     "[1/7] git 平台判定掃本機 HEAD 且早於 [2/7] 唯一 fetch 點，雙 clone 剛切機未先人工 "
     "fetch+ff-only 時三行仍全印 Now）結案回歸鎖：test_dev_platform_provenance.py +290"
     "（ResolveFrontierTests 真 git bare origin＋雙 clone：落後掃 origin／領先／同步／分叉兩側"
     "各判與宣告行／--no-sync 零 subprocess／fetch 失敗快取／無 origin／detached／新分支／"
     "計數失敗／單次 fetch 沿用／_run_git_raw 例外語意；DevStartFetchWiringTests 接線靜態鎖；"
     "既有測試補斷言）＋本表自身漂移 +18（本列＋回歸鎖軌列＋接鏈列＋凍結前綴 242→243＋sha）。"
     "全額歸回歸鎖軌（結案鎖與記帳誠實度分類，同 R165 先例），主軌 0：維持歸零（前輪 R165 亦 0）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈DEF-200-360 附記（R166）〉；帳本見該筆。"),
    ("R167", 104013, 104151, 138,  # round-label-ok：DEF-200-362 修復窗口
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-362（掌舵者要求"
     "四方覆核 DEF-200-360：跨機切換摘要句過去只有兩個「無切換」分支套 _note_unfetched，"
     "「跨機切換」分支漏套——離線／detached／無 origin/<branch> 分支時第三行已有警語，摘要"
     "卻乾淨地說「跨機切換」；另 [1/7] fetch 最長 120 秒零進度提示體感像當機；ONBOARDING／"
     "useMacWin 缺分叉多印遠端側行與第二種警語（未與 origin 比對）說明）結案回歸鎖："
     "test_dev_platform_provenance.py（跨機切換摘要分支補套 _note_unfetched 的離線／"
     "detached／新分支三情境 subTest／fetch 進度行先於第三行的順序斷言／_note_unfetched "
     "直接鎖／既有測試補「未 fetch」「未與 origin 比對」後綴斷言）＋test_dev_start.py"
     "（真實接線序列 report_env_detection→step_sync 只打一次 fetch 的整合鎖）＋本表自身"
     "漂移 +26（本列＋回歸鎖軌列＋接鏈列＋凍結前綴 243→244＋sha＋cap 到期兌現）。全額歸"
     "回歸鎖軌（結案鎖與記帳誠實度分類，同 R166 先例），主軌 0：維持歸零（前輪 R166 亦 0）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈DEF-200-362 附記（R167）〉；帳本見該筆。"),
    ("R168", 104151, 104276, 125,  # round-label-ok：多 CPU 第二十輪 DEF-200-363／366 收尾單人窗口
     "[非淨減法輪][回歸鎖軌全額申報，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-363（根層平行 runner "
     "自動細分隔輪震盪：save_live_cache 整檔覆寫讓已細分模組的模組鍵從活體快取消失，下一輪退回"
     "種子檔舊值而判定不細分、跑成整模組單位，再下一輪又細分）與 DEF-200-366（cpu_budget win32 "
     "ctypes 分支只有 mock、無真機鎖）結案回歸鎖：test_run_root_unittests.py（"
     "ParallelTimingCacheSaveLiveCacheMergePruneTest：鍵集不相交兩次寫回皆存活／死模組鍵剪枝／"
     "震盪端到端 load_hints 仍讀到模組級新值且候選仍被標記）＋test_cpu_budget.py（live smoke 強化為"
     "跨平台 oracle：平台分支本體與 psutil 交叉比對、win32 不得回 None）＋本表自身漂移（本列、"
     "回歸鎖軌列、接鏈列、凍結前綴 244→245、sha、root-tools 舊尺技術債具名展延 168→173）。全額歸"
     "回歸鎖軌（結案鎖與記帳誠實度分類，同 R167 先例），主軌 0：維持歸零（前輪 R167 亦 0）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈多 CPU 第二十輪附記（R168）〉。"),
    ("R169", 104276, 104746, 470,  # round-label-ok：多 CPU 第二十一輪掌舵者兩問收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），餘額歸主軌，見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者兩問「CPU 只到 34%」「請讓它用到 80%」：DEF-200-368（計時快取父鍵不回填 ⇒ 細分決策"
     "隨 S 漂移翻轉）／369（互動 CPU 預算實體核−1 在 SMT 機器低估，W=16 最佳）／370（派工粒度"
     "止於類別 ⇒ 加 W 後單一類別成天花板）／371（根層 runner 無 [cpu_budget] 標籤行）結案回歸鎖："
     "test_run_root_unittests.py（方法級自動細分安全網＋staticmethod 兜底／三層鍵回填不震盪／"
     "候選隨 worker 數翻轉／📊 摘要行／標籤行／白名單）＋test_cpu_budget.py（SMT 半信用公式）"
     "＋本表自身漂移（本列、回歸鎖軌列、接鏈列、凍結前綴 245→246、sha、cap 到期兌現 (169, 532) "
     "並重新武裝 171／531）。回歸鎖軌 309、主軌 161：三輪歸零後首次上升（streak 1／2）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md〈多 CPU 第二十一輪附記（R169）〉；量測與"
     "雲端驗收見 CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈第二十一輪〉。"),
    ("R170", 104746, 105065, 319,  # round-label-ok：多 CPU 第二十二輪 W 公式與 pre-push 並行收尾
     "[非淨減法輪][全額功能軌] 多 CPU 第二十二輪：cpu_budget worker 公式改 "
     "logical−ceil(logical/physical)＋CAP 由既有值上修為 18＋新增 pytest 站點普查鎖（"
     "test_ci_gate_xdist_allowlist.py +149）＋test_cpu_budget.py 公式回歸鎖 +29＋"
     "test_windowsapps_guard_bash_parity.py TMPDIR flake 修法回歸鎖 +15＋pre-push "
     "AutoClaude／SDD leg 背景並行（root-infra leg 前景吃滿 W）新增回歸鎖 "
     "test_pre_push_dispatcher.py +126＝319，母項未逾軌上限（309）且非既有缺陷結案回歸鎖，"
     "全額計入主軌（不申報回歸鎖軌）。逐檔清單沿用既有 CrossPlatform_R145_Scan_Findings.md"
     "（本輪礙於分工範圍未追加對應附記小節，逐檔細節見本列與 commit 訊息）。"),
    ("R170", 105065, 105074, 9,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增"
     "上一列所造成的行數漂移（含本列自身）。逐檔清單沿用 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105074, 105077, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的三行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105077, 105079, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的兩行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105079, 105081, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列本身兩行漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105081, 105082, 1,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列單行漂移定點。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105082, 105084, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列與本列自身共兩行漂移。逐檔清單"
     "沿用 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105084, 105090, 6,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：新增 _FROZEN_PREFIX_REWRITE_LEDGER "
     "接鏈列（4 行註解＋1 行本體）＋本列自身漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105090, 105093, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列自身＋第二次 "
     "_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列漂移。逐檔清單沿用 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105093, 105101, 8,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上八列補齊逐檔清單指標所造成的漂移"
     "（本列自身計入）。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105101, 105103, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列自身漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105103, 105105, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列自身＋接鏈列漂移。"
     "詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105105, 105138, 33,  # round-label-ok：QA-2 全套與對抗複審修復批
     "[非淨減法輪][同輪追加] QA-2 全套與對抗複審點名 3 決定性回歸＋1 設計缺口＋"
     "1 P1＋1 P2 修復：test_pre_push_dispatcher.py +22（INT/TERM trap 補 "
     "rm -rf 並行 log 暫存目錄回歸鎖＋既有測試補一行）；本表自身 +11（既有稽核"
     "列補齊 round-label-ok 註解，P1 複審發現）。逐檔清單詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105138, 105144, 6,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列本身造成的六行漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105144, 105146, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列自身＋接鏈列漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105146, 105148, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列與第二次接鏈列漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105148, 105154, 6,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列自身＋接鏈列造成的漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105154, 105158, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：第二次接鏈列造成的漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105158, 105162, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：第三次與第四次接鏈列造成的漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105162, 105166, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列與接鏈列漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105166, 105169, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：接鏈列造成的漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105169, 105173, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105173, 105176, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R170", 105176, 105179, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R171", 105179, 105804, 625,  # round-label-ok：系列收斂後四方重驗收尾單人窗口
     "[非淨減法輪] 系列收斂後四方重驗收尾：test_workflow_permission_concurrency_lock.py 新增 "
     "TestFsmChaosNightlyStreakReadsJobLayer（chaos-latest job 層連敗隔離回歸鎖，DEF-200-379）、"
     "test_archive_defect_log.py 新增穩定快照自證與正樣本（DEF-200-382）、test_dev_start.py／"
     "test_platform_neutral_paths.py／test_doc_loc_baseline_freshness_r60.py 效能熱點修復回歸鎖"
     "（DEF-200-383）、test_ci_gate_xdist_allowlist.py 普查掃描面補站（DEF-200-384）、"
     "test_block_destructive_git_r83.py cwd 密封回歸鎖（DEF-200-385）。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R171）〉。"),
    ("R171", 105804, 105836, 32,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本表自身漂移（_FROZEN_GUARD_LINES 逐檔數字更新＋"
     "_REGRESSION_LANE_LOG 新列＋_REPIN_APPROVED_ROUND_OVERAGE 新列與名冊上限註解＋"
     "_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝）。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R171）〉。"),
    ("R171", 105836, 105841, 5,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列自身漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R171）〉。"),
    ("R171", 105841, 105844, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列自身漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R171", 105844, 105860, 16,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：一次性例外值訂正＋前綴延伸＋sha 更新＋接鏈列＋分桶棘輪 "
     "docstring 訂正回歸鎖＋_PHASE2_REVIEW_LOG 新列＋E501 折行造成的漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 105860, 106177, 317,  # round-label-ok：console_qa 事故輪收尾單人窗口重釘
     "[非淨減法輪] console_qa 事故輪收尾單人窗口重釘：本表淨額全數為修復棒 F 落地的行為鎖，"
     "test_context_budget_guard.py +252（ConsoleFreeSpawnTest 掃描面擴大到 pythonw 可達模組＋"
     "spec_from_file_location_problems() 新規則＋PlannerCheckIsConsoleFreeTest／"
     "NoWindowBehaviourTest 行為鎖與 STARTUPINFO(SW_HIDE) 負對照）、test_run_root_unittests.py "
     "+65（console_orphan_census.wrap() 接線與三支自證測試），未刪任何既有測試以保鑑別力，"
     "逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R172", 106177, 106184, 7,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本列自身漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R172", 106184, 106187, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列自身漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R172", 106187, 106192, 5,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：連續自身漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106192, 106198, 6,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：接鏈列漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106198, 106209, 11,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106209, 106214, 5,  # round-label-ok：同一事故輪後續修補（收尾單人窗口修復棒 H）
     "[非淨減法輪][同輪追加] 修復棒 H 覆審 G 對 PlannerCheckIsConsoleFreeTest 的 M6 完備性"
     "（DEF-200-393）：test_context_budget_guard.py -1（改合成逐字稿＋顯式 --transcript，"
     "移除對真逐字稿存在與否的依賴，連帶移除 [ENV-DISABLED] 第二關 skip 分支）；"
     "test_skip_ceiling_ratchet_direction.py +6（修復棒 G 三方 CI 復紅修復＋skip ceiling "
     "天花板同步，darwin 46→47／linux 80→81，DEF-200-392，本輪一併重釘）。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R172", 106214, 106221, 7,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：上一列自身漂移。詳 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R172", 106221, 106224, 3,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：連續自身漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106224, 106226, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106226, 106228, 2,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106228, 106232, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：含本列自身漂移。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106232, 106236, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列造成的漂移，含本列 "
     "自身。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R172", 106236, 106240, 4,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：_FROZEN_PREFIX_REWRITE_LEDGER 第二次接鏈列造成的漂移，"
     "含本列自身。詳 CrossPlatform_R145_Scan_Findings.md。"),
    ("R173", 106240, 106619, 379,  # round-label-ok：DEF-200-386 收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），餘額歸主軌，見 _REGRESSION_LANE_LOG 同輪列] "
     "DEF-200-386 種子過期警告矛盾根治：parallel_timing_cache.py 新增 "
     "current_staleness_report() SSOT。DEF-200-389 家族擴面：v0.30 四份 fsm_runtime 檔補 "
     "CREATE_NO_WINDOW（BFS 深度三）；console_orphan_census 零增長改印確認行；"
     "context_budget_guard 負對照改真 WMI 監看；install_windows_nightly 補 timeout。修復棒"
     "覆審收尾（DEF-200-394／395／396）：BFS 補解相對 import＋WMI 監看 deadline 與量測解耦。"
     "結案回歸鎖：test_run_root_unittests.py +124、test_check_hooks_liveness.py +187、"
     "test_context_budget_guard.py +57、test_install_windows_nightly.py +11＋本表自身漂移 "
     "「見下一列」，母項超出軌上限 ⇒ 部分申報 309（同 R152／R169／R171／R172 先例）。同輪兌現 "
     "_REPIN_NET_CAP_SCHEDULE 到期義務 (173, 530) 並重新武裝 175／529。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R173）〉。"),
    ("R173", 106619, 106664, 45,  # round-label-ok
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "回歸鎖軌列、cap 到期兌現列、_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列，及修復棒覆審追加時"
     "上一列、本列自身與 _REGRESSION_LANE_LOG 同輪列文字重新換行，反覆覆核收斂本身（含本列"
     "自身）累計造成的行數漂移。詳 CrossPlatform_R145_Scan_Findings.md。餘額歸主軌，見 "
     "_REGRESSION_LANE_LOG 同輪列。"),
    ("R174", 106664, 106966, 302,  # round-label-ok：DEF-200-398 tlc_runner 逾時保護收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-398 "
     "結案回歸鎖 test_tlc_runner_timeout.py（ast 靜態鎖／bytes 與 None 逾時形狀／預設值路徑／"
     "inf 與 nan 拒絕／真子行程端對端；docstring 史料已搬證據檔）＋本表自身漂移。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R174）〉。"),
    ("R175", 106966, 106985, 19,  # round-label-ok：雲端假紅根治收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-399 "
     "結案回歸鎖：test_run_root_unittests.py 的 "
     "RunParallelStalenessAdvisoryReadsMergedLiveCacheTest 改執行緒區域假時鐘取代真 sleep "
     "（macOS CI 3 核負載排序被打亂致假紅）＋本表自身漂移。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R175）〉。"),
    ("R176", 106985, 107161, 176,  # round-label-ok：DEF-200-316 方案 B 收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-316 "
     "方案 B 結案回歸鎖：新檔 test_hook_carrier_symlink.py 全額（P3-2 dangling symlink "
     "fail-loud 修復含新測試）＋ C8 healed_fail 治癒語意回歸鎖（test_check_hooks_liveness.py "
     "新測試覆蓋治癒／未治癒／上限／端到端四情境，既有歷史散文壓縮抵銷，原文逐字保全於"
     "證據檔）＋ D2b/D2c 既有鎖檔逐檔漂移＋本表自身漂移「見下一列」，未超軌上限 ⇒ 全額申報，"
     "主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R176）〉。"),
    ("R176", 107161, 107180, 19,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列造成的行數漂移，反覆覆核收斂到本行本身也計入為止，"
     "同 R173/R174/R175 既有體例。餘額歸主軌，見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R176）〉。"),
    ("R176", 107180, 107205, 25,  # round-label-ok：C9 主控親跑根層全套抓到的第三支漏盤
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] C9："
     "test_mac_endurance_r83.py::HookWiringReachesThisPlatformTest 讀真實 settings.json 斷言 "
     "POSIX 半邊條目存在，方案 B 下前提消失（設計書 D2c 漏盤第三支）；改為單一載具種類斷言＋"
     "symlink 健康合成注入判準，新增負向格證明鑑別力未失，原斷言原文逐字保全於證據檔。全額"
     "申報回歸鎖軌，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R176）〉。"),
    ("R176", 107205, 107216, 11,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上兩列、"
     "本列自身造成的行數漂移，反覆覆核收斂到本行本身也計入為止，同 R173~R176 既有體例。"
     "餘額歸主軌，見 CrossPlatform_R145_Scan_Findings.md〈附記（R176）〉。"),
    ("R177", 107216, 107418, 202,  # round-label-ok：掌舵者五問四方審查／DEF-200-340 結案單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-340 "
     "結案跨專案鎖：新檔 test_recovery_hint_passes_ps_lint.py 全額（recovery_hint PowerShell "
     "模板 Push/Pop-Location 產物餵根層 lint 零命中＋舊模板命中非空的負向自證）＋ DEF-200-401 "
     "結案回歸鎖 test_session_brief.py（statusLine 三態／feed reason／stale-cache 文案六格＋"
     "既有五支注入替身）＋本表自身漂移「見下一列」，未超軌上限 ⇒ 全額申報，主軌 0。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R177）〉。"),
    ("R177", 107418, 107452, 34,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝、"
     "_FROZEN_PREFIX_REWRITE_LEDGER 新列造成的行數漂移，反覆覆核收斂到本行本身也計入為止，"
     "同 R173~R176 既有體例。餘額歸主軌，見 CrossPlatform_R145_Scan_Findings.md〈附記（R177）〉。"),
    ("R178", 107452, 107474, 22,  # round-label-ok：DEF-200-402／403／404 Windows 切換輪收尾
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-404 "
     "結案回歸鎖：test_hook_carrier_symlink.py 改走 _platform_helpers.create_symlink_or_skip 探針"
     "（無 symlink 權限的 Windows 上由 FAIL／ERROR 轉為 [ENV-DISABLED] skip，POSIX 斷言零弱化；"
     "TestEnsurePosixCreation 以共用 setUp 探一次權限）＋本表自身漂移「見下一列」，未超軌上限 ⇒ "
     "全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R178）〉。"),  # round-label-ok
    ("R178", 107474, 107495, 21,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_FROZEN_PREFIX_REWRITE_LEDGER 新列、"
     "_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND 具名展延 178→183 造成的行數漂移，"
     "反覆覆核收斂到本行本身也計入為止，同 R173~R177 既有體例。餘額歸主軌，見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R178）〉。"),  # round-label-ok
    ("R178", 107495, 107546, 51,  # round-label-ok：DEF-200-406 退役載具分類收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-406 "
     "結案回歸鎖：test_check_hooks_liveness.py（runtime_carrier_verdict 新增 RETIRED_CARRIERS "
     "退役載具分類——退役字面失敗計入 retired_fail 不進問題清單、真 alien 鑑別力不減、退役表與"
     "現行載具零交集、拿掉分類即紅；既有 alien 測試改用真 alien 字面）＋本表自身漂移「見下一列」，"
     "未超軌上限 ⇒ 全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R178）〉。"),  # round-label-ok
    ("R178", 107546, 107560, 14,  # round-label-ok：本表自身漂移第二次收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列改寫、_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列造成的"
     "行數漂移（同輪第二次收斂，同既有多列收斂體例）。餘額歸主軌，見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R178）〉。"),  # round-label-ok
    ("R180", 107560, 107685, 125,  # round-label-ok：DEF-200-411 新立即結、410 結案收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-411／"
     "410 結案回歸鎖：test_install_statusline.py +80（DesiredInterpreterIsRepoVenvTest 四格："
     "statusLine 期望值釘根層 .venv、換兩個假 sys.executable 結果相同、無 .venv 退回並以 "
     "python_basis 標明）＋test_archive_defect_log.py +44（TestLockTargetIsExemptFromMigration "
     "五格：鎖標的併入判準⑥、拿掉 LOCK_TARGETS 即回可搬、--plan 子行程同印兩個 ID）＋"
     "test_subprocess_encoding_hygiene.py +1（_CHILD_SITE_FLOOR 54→65 重釘註記）＋本表自身"
     "漂移「見下一列」，未超軌上限 ⇒ 全額申報，主軌 0。逐項見 "
     "CrossPlatform_R180_SessionGate_Windows_Recheck2_Evidence.md〈四〉。"),  # round-label-ok
    ("R180", 107685, 107709, 24,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝、"
     "_FROZEN_PREFIX_REWRITE_LEDGER 新列造成的行數漂移，反覆覆核收斂到本行本身也計入為止，"
     "同 R173~R178 既有體例。餘額歸主軌，見 "  # round-label-ok
     "CrossPlatform_R145_Scan_Findings.md〈附記（R180）〉。"),  # round-label-ok
    ("R181", 107709, 107778, 69,  # round-label-ok：DEF-200-412 新立即結、341 重開結案收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-412 "
     "結案回歸鎖：test_check_hooks_liveness.py +20（TestBlockBashHookGuidanceContent 正向斷言"
     "一格：指引必含「寫檔／改檔→Write／Edit」與「不存在「被擋就不能寫檔」」）＋"
     "test_session_brief.py +49（Rc2ClarifyTest 兩格＋SessionstartBriefTest 釘 is_windows=False "
     "與 Windows 版文案一格）＋本表自身漂移「見下一列」，未超軌上限 ⇒ 全額申報，主軌 0。"
     "DEF-200-341 的真機測試住 AISDLC_SDD 樹、不在本淨額射程。逐項見 "
     "CrossPlatform_R181_SessionGate_Windows_Recheck3_Evidence.md〈四〉。"),  # round-label-ok
    ("R181", 107778, 107796, 18,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_FROZEN_PREFIX_REWRITE_LEDGER 新列造成的行數"
     "漂移，反覆覆核收斂到本行也計入為止，同 R173~R180 既有體例。餘額歸主軌，見 "  # round-label-ok
     "CrossPlatform_R145_Scan_Findings.md〈附記（R181）〉。"),  # round-label-ok
    ("R182", 107796, 107906, 110,  # round-label-ok：DEF-200-413／414／415 新立即結收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-413 "
     "結案回歸鎖：test_context_budget_guard.py +42（HaltConvergentClarificationPlatformTest "
     "四格＋既有斷言改同源期望值）＋DEF-200-414／415 結案回歸鎖：test_session_brief.py +15"
     "（StatuslineLineTest 不符分支兩格）＋test_install_statusline.py +53（ConfigDirOverrideTest "
     "五格＋_run_cli 隔離 CLAUDE_CONFIG_DIR）＋本表自身漂移「見下一列」，未超軌上限 ⇒ "
     "全額申報，主軌 0。逐項見 "
     "CrossPlatform_R182_SessionGate_Windows_Recheck4_Evidence.md〈四〉。"),  # round-label-ok
    ("R182", 107906, 107929, 23,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝、"
     "_FROZEN_PREFIX_REWRITE_LEDGER 新列造成的行數漂移，反覆覆核收斂到本行也計入為止，"
     "同 R173~R181 既有體例。餘額歸主軌，見 "  # round-label-ok
     "CrossPlatform_R145_Scan_Findings.md〈附記（R182）〉。"),  # round-label-ok
    ("R182", 107929, 108052, 123,  # round-label-ok：同輪第二包（DEF-200-417 黑框歸因量測器）
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-417 "
     "結案回歸鎖：test_context_budget_guard.py +123（ConsoleSpawnAttributionTest 四格："
     "CONSOLE_IMAGES 含 WindowsTerminal／OpenConsole、短命父行程由 pid 表回補、表中缺席歸"
     "無法歸因、無標記父命令列仍 foreign；FlashWatchReportTest 三格：只算可見白名單 class、"
     "缺檔說量不到、非 Windows 回 0）＋本表自身漂移「見下一列」，未超軌上限 ⇒ 全額申報，"
     "主軌 0。同輪第三列＝掌舵者回報閃黑框後的第二個修法包。逐項見 "
     "CrossPlatform_R182_SessionGate_Windows_Recheck4_Evidence.md〈十〉。"),  # round-label-ok
    ("R182", 108052, 108070, 18,  # round-label-ok：本表自身漂移第二次收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪第二列、_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列造成的行數"
     "漂移，反覆覆核收斂到本行也計入為止，同 R173~R181 既有體例。餘額歸主軌，見 "  # round-label-ok
     "CrossPlatform_R145_Scan_Findings.md〈附記（R182）〉。"),  # round-label-ok
    ("R183", 108070, 108264, 194,  # round-label-ok：DEF-200-420～422 新立即結收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報＝本列淨額全額，見 _REGRESSION_LANE_LOG 同輪列] DEF-200-420 "
     "結案回歸鎖：test_context_budget_guard.py +108（PaceAutoDerivesActiveModelTest 三格："
     "自動推導判定四欄＝顯式 --model／顯式優先／無 model 欄仍排除；HarnessFeedStageTest "
     "active_model_of 三格；ConsoleFreeSpawnTest 掃描面策展式納 tools/probe 四個檔＋四行 "
     "assertIn）＋DEF-200-421 結案回歸鎖：test_platform_utils_dedup.py +64（TestClaudeHome "
     "六格）、test_install_statusline.py +16（退回分支釘同 SSOT 語意一格）、"
     "test_doc_loc_baseline_freshness_r60.py +6（第五站點改接 claude_home）＋本表自身漂移"
     "「見下一列」，未超軌上限 ⇒ 全額申報，主軌 0。逐項見 "
     "CrossPlatform_R183_SessionGate_Windows_Recheck5_Evidence.md〈四〉。"),  # round-label-ok
    ("R183", 108264, 108294, 30,  # round-label-ok：本表自身漂移收斂列
     "[非淨減法輪][同輪追加] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列、U9 到期輪"
     "具名展延與 Phase2 到期列造成的漂移，收斂到本行也計入為止。餘額歸主軌，見 "  # round-label-ok
     "CrossPlatform_R145_Scan_Findings.md〈附記（R183）〉。"),  # round-label-ok
    ("R184", 108294, 108643, 349,  # round-label-ok：DEF-200-423～425 新立即結收尾單人窗口
     "[非淨減法輪][回歸鎖軌申報 297＝同輪主表淨額（子集上限），見 _REGRESSION_LANE_LOG] "
     "DEF-200-423 結案回歸鎖：test_claim_provenance_r86.py +208（TestTheTurnBoundaryIgnores"
     "HarnessGeneratedUserRecords：通知／peer／isMeta 展開不算回合邊界、程序層靜音、操作者 "
     "human／sdk 仍為邊界、無出處欄位維持形態判定、未知 origin.kind 不算邊界、前綴備援、Stop "
     "自身警報不算佐證、非 Stop 通知仍算、正控出聲、slash 回聲與續接摘要、怪形狀不拋例外、"
     "Stop 的 hook_blocking_error 仍算佐證）＋DEF-200-424／425 結案回歸鎖："
     "test_context_budget_guard.py +141（HarnessFeedStageTest feed model.id 退用三格與 "
     "fresh_window 判定表、check_report ℹ️／❌ 兩格、planner 接線鎖、第三分支兩成因；"
     "PaceAutoDerivesActiveModelTest 端到端一格＋feed 目錄隔離）＋本表自身漂移「見下一列」。"
     "見 CrossPlatform_R184_SessionGate_Windows_Recheck6_Evidence.md〈四〉。"),  # round-label-ok
    ("R184", 108643, 108591, -52,  # round-label-ok：本表自身漂移收斂列（淨減法）
     "[同輪追加][淨減法] 收斂列：本表（test_adr_xplat001_c1c2_lock.py 自身）新增上一列、"
     "本列自身、_REGRESSION_LANE_LOG 同輪列、_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列、"
     "_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝共 +24；同輪刪 79 行純史料註解（U9 具名"
     "展延沿革 R121～R178、到期義務兌現沿革 R113～R182）原文搬進 "
     "CrossPlatform_Guard_Line_History.md〈R184 淨減法搬遷〉節、各留一行指針，抵銷後本輪"
     "主軌淨額 297−297＝0 ≤ 0，款(11) 連續上升計數歸零。收斂到本行也計入為止，見 "
     "CrossPlatform_R184_SessionGate_Windows_Recheck6_Evidence.md〈六〉。"),  # round-label-ok
    ("R185", 108591, 109396, +805,  # round-label-ok
     "[非淨減法輪] 掌舵者五問第七次四方覆核（DEF-200-428～433 結案回歸鎖）："
     "test_block_destructive_git_r83.py +97（DEF-200-429 呼叫運算子放行面與後綴仍擋；"
     "複審補 `<&`／`|&` 兩格）＋test_claim_provenance_r86.py +166（DEF-200-428／430："
     "toolDenialKind 結構證據、is_error 行首備援、SessionStart 簡報不進證據面）＋"
     "test_context_budget_guard.py +475（DEF-200-431 session 釘定／432 簡報模型軸／"
     "433 守衛 feed 退用＋複審 SF1 非 UTF-8 feed 一格）＋test_session_brief.py +174（432 簡報）"
     "＋本表自身 −107（重釘列 +14、同輪刪 121 行純史料註解搬進 Guard_Line_History.md"
     "〈R185 淨減法搬遷〉節）。回歸鎖軌申報 309（軌上限），主軌 496 ≤ 525。逐項見 "
     "CrossPlatform_R185_SessionGate_Windows_Recheck7_Evidence.md〈四〉〈六〉。"),  # round-label-ok
    ("R186", 109396, 110201, +805,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（軌上限），見 _REGRESSION_LANE_LOG 同輪列] 掌舵者五問第八次"
     "四方覆核（DEF-200-435～444 結案回歸鎖＋DEF-200-427 結案）：test_context_budget_guard.py "
     "+580／test_quota_policy.py +376／test_run_root_unittests.py +175／"
     "test_block_destructive_git_r83.py +170 等新增回歸鎖＋本表自身 +14（重釘列、回歸鎖軌同輪列、"
     "接鏈列）；Trim 棒同輪刪 1078 行純史料註解原文搬進 CrossPlatform_Guard_Line_History_2.md、"
     "刪 61 行本輪新增散文。主軌 496 ≤ 524（款(11) 連續上升第 2 輪，R185 為第 1 輪；R187 主軌必須 "
     "≤ 0）。逐項見 "
     "CrossPlatform_R186_SessionGate_Windows_Recheck8_Evidence.md〈四〉〈六〉。"),  # round-label-ok
    ("R187", 110201, 110508, +307,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 307（全額），見 _REGRESSION_LANE_LOG 同輪列] Mac 驗收輪"
     "（DEF-200-445／446 結案回歸鎖與模組級圍籬接線）：第一棒 test_quota_policy.py +50／"
     "test_run_root_unittests.py +73／test_context_budget_guard.py +0；第二棒 "
     "test_run_root_unittests.py +96（模組級圍籬家族鎖五格＋巢狀進出一格）／"
     "test_quota_policy.py +12／test_context_budget_guard.py +7／"
     "test_wake_chain_halt_r278.py +7（模組級圍籬接線）；第三棒 "
     "test_run_root_unittests.py +29（家族鎖改別名解析、亂序出場一格）／"
     "test_quota_policy.py +18（寫入端建目錄與家目錄解析失敗兩格）＋本表自身 +15（重釘列、"
     "回歸鎖軌同輪列、接鏈列）。主軌 0 ≤ 0（款(11) 連續上升第 2 輪後本輪必須 ≤ 0）。逐項見 "
     "CrossPlatform_R187_SessionGate_Mac_Verification_Evidence.md〈四〉〈六〉。"),  # round-label-ok
    ("R188", 110508, 110563, +55,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 55（全額），見 _REGRESSION_LANE_LOG 同輪列] "
     "AutoClaude 三支提醒型 hook 改 rc=0 出聲（DEF-200-447／449 結案回歸鎖）："
     "test_block_destructive_git_r83.py +42（結束碼鎖母體改由三份活躍 settings "
     "導出、刪手列白名單、合成自證一格）＋本表自身 +13（重釘列、回歸鎖軌同輪列、"
     "接鏈列、到期義務兌現與 U9 具名展延）。主軌 0 ≤ 0。逐項見 "
     "CrossPlatform_R188_SessionGate_Hook_Voice_Evidence.md〈四〉〈六〉。"),  # round-label-ok
    ("R189", 110563, 111383, +820,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者五問家族級結構鎖審計輪（DEF-200-451／452／453／454／086／231 結案回歸鎖）："
     "test_block_destructive_git_r83.py +188／test_context_budget_guard.py +163／"
     "test_session_brief.py +167／test_wake_chain_halt_r278.py +275／"
     "test_windowsapps_guard_cross_consistency.py +4＋本表自身 +23（重釘列、回歸鎖軌"
     "同輪列、接鏈列、Phase 2 時效列）；同輪搬遷史料 451 行原文進證據檔〈九-F〉"
     "（淨減 371 行；搬遷部分 AST 比對零可執行改動）。主軌 511 ≤ 523（款(11) 連續上升第 1 輪）。"
     "逐項見 CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈四〉〈六〉〈九〉。"),
    ("R190", 111383, 112168, +785,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者五問修復輪（DEF-200-197／198／199／203／455／456／457 結案回歸鎖）："
     "test_quota_policy.py／test_block_destructive_git_r83.py／"
     "test_mac_endurance_r83.py／test_sentinel_tick_e2e_r145.py／"
     "test_quota_reconcile_gap.py（新檔）／test_context_budget_guard.py／"
     "test_session_brief.py 新增回歸鎖，加本表自身漂移（重釘列、回歸鎖軌同輪列、"
     "接鏈列、到期義務兌現）；收尾棒同輪把敘事史料原文 922 行逐字搬進證據檔〈九-F〉"
     "與 CrossPlatform_Guard_Line_History_2.md〈R190 收尾棒〉"
     "（淨減 806 行；搬遷部分剝 docstring 後 AST 比對零可執行改動）。"
     "主軌 450 ≤ 522（款(11) 連續上升第 2 輪，R189 為第 1 輪；R191 主軌必須 ≤ 0）。"
     "逐檔清單見 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉。"),
    ("R191", 112168, 112344, +176,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 176（全額 ≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者五問驗證輪（DEF-200-460／461／462 結案回歸鎖＋cbg 夾具同步）："
     "test_context_budget_guard.py +61／test_session_brief.py +51／test_mac_endurance_r83.py +42／"
     "test_block_destructive_git_r83.py +9＋本表自身漂移（重釘列、回歸鎖軌同輪列、接鏈列）。"
     "主軌 0 ≤ 0（款(11) 連續上升歸零；前兩輪 R189／R190 為第 1／2 輪）。"
     "逐檔清單見 CrossPlatform_R191_FiveQuestion_Verification_Evidence.md〈四〉〈九〉。"),
    ("R192", 112344, 112937, +593,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（全額 ≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "判準②′ 生效第 1 輪（DEF-200-467 zsh 漏攔根因修＋469／470／464 結案回歸鎖＋"
     "②′ 量測器與丙案驗收腳本的功能鎖）：test_session_brief.py +378／"
     "test_block_destructive_git_r83.py +153／test_claim_provenance_r86.py +37／"
     "test_context_budget_guard.py +9＋本表自身漂移（重釘列、回歸鎖軌同輪列、"
     "到期兌現列、接鏈列）。主軌 ≤ 521（款(11) 連續上升第 1 輪，R191 歸零後）。"
     "逐檔清單見 CrossPlatform_R192_FiveQuestion_Convergence_Evidence.md〈四〉〈九〉。"),
    ("R193", 112937, 113731, +794,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者五問首次 Windows 執行輪（DEF-200-463／466／471／472 結案回歸鎖"
     "＋②′ 量測器與協定修正鎖＋hook 範圍句平台鎖）：test_claim_provenance_r86.py +317／"
     "test_quota_policy.py +151／test_block_destructive_git_r83.py +141／"
     "test_context_budget_guard.py +110／test_check_hooks_liveness.py +28／"
     "test_session_brief.py +12／test_sentinel_tick_e2e_r145.py +11（480 對機器 .env 密封）／"
     "test_mac_endurance_r83.py +3＋本表自身漂移（重釘列、"
     "回歸鎖軌同輪列、接鏈列、U9 具名展延）。主軌 485 ≤ 521（款(11) 連續上升第 2 輪，"
     "R192 為第 1 輪；R194 主軌必須 ≤ 0）。逐檔清單見 "
     "CrossPlatform_R193_FiveQuestion_Windows_Closure_Evidence.md〈四〉〈六〉。"),
    ("R194", 113731, 114002, +271,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 271（＝主表淨額 ≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "掌舵者五問第十六次四方覆核（DEF-200-476／477／481／482 結案回歸鎖＋464 殘餘圍籬鎖＋"
     "479 第一段鎖）：test_claim_provenance_r86.py +223／test_check_hooks_liveness.py +79／"
     "test_session_brief.py +54／test_quota_policy.py +48／test_context_budget_guard.py +20／"
     "test_mac_endurance_r83.py +6；同輪 Trim 棒淨減法搬遷多支檔共 −189 行純史料至 "
     "CrossPlatform_Guard_Line_History_2.md〈R194 淨減法搬遷〉§82～§136；加本表自身漂移"
     "（重釘列、回歸鎖軌同輪列、到期兌現列 (194, 520) 並重新武裝 196／519、接鏈列）。"
     "主軌 0 ≤ 0（款(11) 連續上升第 2 輪後本輪必須 ≤ 0；R192／R193 為第 1／2 輪）。"
     "逐檔清單見 CrossPlatform_R194_FiveQuestion_Permission_Precision_Evidence.md〈四〉〈六〉。"),
    ("R195", 114002, 114140, +138,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 78（DEF-200-478／483 回歸鎖）≤ 軌上限 309，"
     "見 _REGRESSION_LANE_LOG 同輪列] 掌舵者五問第十七次四方覆核（真實 auto mode 新視窗"
     "首筆樣本；DEF-200-483 lint 規則①賦值／括號漏攔根治、DEF-200-478 兩個「哪一支是我」"
     "讀者收斂、簡報前置句與 halt 訊息措辭）："
     "test_context_budget_guard.py +55（478 黃金向量＋三讀者矩陣）／test_session_brief.py +33"
     "（Windows 前置句、守衛主語、單一導出清單鎖）／test_check_hooks_liveness.py +23（483 行為鎖、"
     "parity 命中與清白形態、答案表下限 18→29）；加本表自身漂移（重釘列、回歸鎖軌同輪列、接鏈列、"
     "Phase 2 §6 到期的『維持觀察』列）。"
     "主軌 60（＝138−78）≤ 520（款(11) 連升第 1 輪；R194 主軌 0）。逐檔清單見 "
     "CrossPlatform_R195_FiveQuestion_AutoMode_Window_Evidence.md〈四〉〈六〉。"),
    ("R196", 114140, 114350, +210,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 151（DEF-200-484／479／465 回歸鎖）≤ 軌上限 309，"
     "見 _REGRESSION_LANE_LOG 同輪列] 掌舵者五問第十八次四方覆核（DEF-200-484 lint 規則①左值族"
     "封閉、DEF-200-479 第二段 R3 fail-open、DEF-200-465 互釘、SD-195-05 SSOT 句鎖、ARCH-196-03 "
     "評估式邊界鎖）：test_check_hooks_liveness.py +63（484 MUST_BLOCK／_PARITY_HITS／答案表下限 "
     "29→43）／test_quota_policy.py +63（479 五支＋接線鎖）／test_context_budget_guard.py +31"
     "（465 互釘 25＋SSOT 句鎖 6）／test_claim_provenance_r86.py +35（評估式邊界）；加本表自身漂移"
     "（重釘列、回歸鎖軌同輪列、到期兌現列 (196, 519) 並重新武裝 198／518、接鏈列）。"
     "主軌 59（＝210−151）≤ 519（款(11) 連升第 2 輪；R195 主軌 60 ⇒ R197 必須 ≤ 0）。逐檔清單見 "
     "CrossPlatform_R196_FiveQuestion_Lvalue_Closure_Evidence.md〈四〉〈六〉。"),
    ("R208", 114350, 114659, +309,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝主表淨額，≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "DEF-200-506 結案（ONBOARDING §7 表③ nightly 錨機械回填）：新鎖檔 "
     "test_refresh_nightly_anchor.py ＋ test_pre_push_dispatcher.py +7（夾具替身）＋ "
     "test_doc_loc_baseline_freshness_r60.py −30（常數與掃描函式搬進新工具）；加本表自身漂移"
     "（重釘列、回歸鎖軌同輪列、到期兌現列 (208, 518) 並重新武裝 210／517、U9 展延 213、"
     "_PHASE2_REVIEW_LOG 新列、接鏈列）。主軌 0 ≤ 0（款(11) 連升歸零；R195／R196 為第 1／2 輪）。"
     "逐檔清單見 CrossPlatform_R208_NightlyAnchor_Mechanical_Backfill_Evidence.md〈四〉〈六〉。"),
    ("R209", 114659, 114790, +131,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 131（＝主表淨額，≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "技術債結案輪（未結 28→1）：test_smoke_ci_sync.py +78（DEF-101-675 zsh 證物檔鎖＋"
     "DEF-200-361 標記雙斷言同步鎖）＋ test_workflow_permission_concurrency_lock.py +58"
     "（DEF-200-381 納入：集合比對、needs、真 jq 行為鎖）＋ test_check_defect_log_crossref.py −26"
     "（DEF-200-129 自列改派出口接線鎖改寫、對照組改合成帳本）；加本表自身漂移（重釘列、回歸鎖軌"
     "同輪列、接鏈列）。主軌 0 ≤ 0（款(11) 連升維持歸零）。逐檔清單見 "
     "CrossPlatform_R209_Debt_Closure_Evidence.md〈四〉〈六〉。"),
    ("R210", 114790, 114811, +21,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 21（＝主表淨額，≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "技術債結案終輪（未結 2→0）：test_check_defect_log_crossref.py +78（DEF-200-207 帳本時鐘改讀 "
     "R 系列文件檔名最大號的結案回歸鎖：純函式／兩 glob／數字序／注入式時鐘）＋ "
     "test_archive_defect_log.py +7（未結歸 0 的合法終態改以合成列證明孤兒偵測面）＋ "
     "本檔 −80（ADR-XPLAT-013 §9.5 四方決議退役 U9 到期輪機制：常數、旗標、lookahead 雙生子、"
     "判準與五支測試；史料搬 Guard_Line_History_2.md）；加本表自身漂移（重釘列、回歸鎖軌同輪列、"
     "到期兌現列 (210, 517) 並重新武裝 212／516、接鏈列）。主軌 0 ≤ 0（款(11) 連升維持歸零）。"
     "逐檔清單見 CrossPlatform_R210_Debt_Closure_Final_Evidence.md〈二〉〈七〉。"),
    ("R211", 114811, 115598, +787,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），主軌 478 ≤ 517（款(11) 連升第 1 輪）] impro"
     "ving_113（軌道①）PRD 剩餘收斂輪：test_model_roles.py 573（W1 模型角色參數化：三鍵值域"
     "／argv 位置鎖／child_env／inherit 出口／降級建議字面／round-trip）＋ test_resume_cost."
     "py 197（W2 喚醒成本落帳：量不到不寫 0／spawn 錨／settle_window 接線／AST 防成環）＋ te"
     "st_context_budget_guard.py +2（attr=None 讀者鎖加 model_roles）；加本表自身漂移（重釘"
     "列、回歸鎖軌同輪列、接鏈列）。逐檔清單見 CrossPlatform_R211_ZeroTrust_Audit_113.md〈二"
     "〉〈五〉。"),
    ("R211", 115598, 115589, -9,  # round-label-ok
     "improving_114（軌道① 終輪；同輪第二列，帳本時鐘維持 211 不推進）：E501 存量債豁免的"
     "日期型到期退役——test_subprocess_encoding_hygiene.py −17（刪 e501_waiver_verdict 與兩支"
     "比日期的測試、改為兩支無日曆反向鎖；掌舵者 2026-10-07 裁決不製造日期義務，先例 R207）"
     "＋本表自身漂移 +8（同輪列、接鏈列）。淨額為負：回歸鎖軌不申報；R211 合併淨額 +778、"
     "主軌 469 ≤ 517、款(11) 連升仍第 1 輪。逐檔清單見 CrossPlatform_R211_ZeroTrust_Audit_"
     "113.md〈八〉；五個永動源的拆除帳見 AutoSDD_improving_114.md §3／§4。"),
    ("R211", 115589, 115592, +3,  # round-label-ok
     "[非淨減法輪] 掌舵者 2026-10-10 T1 立案「側軌 14 天複查提醒改事件驅動」（同輪第三列）："
     "test_check_defect_log_crossref.py −2＋本表自身漂移（本列、接鏈列）；回歸鎖軌不申報；"
     "逐檔清單見 CrossPlatform_R211_ZeroTrust_Audit_113.md〈八〉。"),
    ("R211", 115592, 115627, +35,  # round-label-ok
     "[非淨減法輪] DEF-200-509（windows-compat-ci 牆鐘斷言假紅；同輪第四列）：test_context_budget_"
     "guard.py +30（RefreshSlotLoserWaitsTest 四支改量 sleep 間諜）＋本表自身漂移（本列、接鏈列）；"
     "回歸鎖軌不申報；逐檔清單見 CrossPlatform_R211_ZeroTrust_Audit_113.md〈八〉。"),
    ("R211", 115627, 115633, +6,  # round-label-ok
     "[非淨減法輪] DEF-200-517 同族（根層測試讀本機 .env 的停機線 98；同輪第五列）：test_context_"
     "budget_guard.py +20（模組 pin 補出廠政策＋鎖）＋test_wake_chain_halt_r278.py +2＋本檔旁註"
     "搬遷 −22（接鏈列 R101～R103 七段原文）＋本表自身漂移；回歸鎖軌不申報；逐檔清單見 "
     "CrossPlatform_R211_ZeroTrust_Audit_113.md〈八〉。"),
    ("R212", 115633, 116372, +739,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309（＝軌上限），主軌 430 ≤ 516（款(11) 連升第 2 輪；R211 "
     "為第 1 輪，R213 起主−軌必須 ≤ 0）] DEF-200-516 家族五缺陷（A-1 時間閘／7-A／7-B／7-C／"
     "7-E）與 DEF-200-520 env.shared 額度參數檔分層：test_quota_env_layers.py 新鎖檔＋ test_"
     "context_budget_guard.py／test_mac_endurance_r83.py／test_sentinel_tick_e2e_r145.py／te"
     "st_wake_chain_halt_r278.py 回歸鎖擴充＋ test_block_destructive_git_r83.py +2（D-1 測試"
     "半）＋本表自身漂移（重釘列、回歸鎖軌同輪列、到期兌現列 (212, 516) 並重新武裝 214／515"
     "、接鏈列）。逐檔清單住 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈二〉。"),
    ("R212", 116372, 116348, -24,  # round-label-ok
     "同輪第二列（env.shared 額度參數檔 pull 後自動同步，掌舵者 T1「幫我自動同步」；DEF-200-520 "
     "同族；QA 複審補鎖）：test_quota_env_layers.py +121（TestPostMergeHook 七支＝四支行為鎖＋"
     "三支靜態鎖：旗標清單分割、逐旗標分類對 diagnose().fixable、hook 索引 100755／shebang／LF／"
     "exit 皆 0）＋ test_windowsapps_guard_bash_parity.py +1（呼叫端登記）＋本檔旁註搬遷 "
     "−155（接鏈列 R104～R165 旁註 156 行搬至證據檔〈九〉L7／L8，留 1 行指標）＋"
     "本表自身漂移（本列、接鏈列）。淨額為負：回歸鎖軌不申報；逐檔清單見 "
     "CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈二〉。"),
    ("R212", 116348, 116429, +81,  # round-label-ok
     "[非淨減法輪] 同輪第三列（DEF-200-525／526）：doc_loc +14（已扣搬走史料 −7）；本檔 −19（史料搬"
     "走 25 行至證據檔〈九〉L9／L10／L12，新列與接鏈列 +6）；test_mac_endurance_r83.py +82（526 回"
     "歸鎖五支＋pid fixture）；test_quota_env_layers.py +4（hook 鎖）。主軌 406→487 ≤ 516（款(11) "
     "連升仍第 2 輪）。逐檔清單見 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈二-10〉。"),
    ("R213", 116429, 116737, +308,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 308（＝主表淨額，≤ 軌上限 309），見 _REGRESSION_LANE_LOG 同輪列] "
     "DEF-200-528 清倉模式回歸鎖：test_quota_burndown.py 新鎖檔 +297＋test_context_budget_guard.py "
     "+1＋本檔 +10（本列、同輪列、接鏈列）；以 R213 標籤記帳（兩鐘關係見證據檔〈三-2〉），R212 "
     "主軌餘裕 29。逐檔清單見 CrossPlatform_R212_BurnDown_FourParty_Evidence.md。"),
    ("R213", 116737, 116735, -2,  # round-label-ok
     "同標籤第二列（掌舵者「做完＝無積欠 BUG 與技術債」；PRD §16.2 ⏸ 列落地）：新鎖以史料搬遷抵銷"
     "至淨減（含本檔本列＋接鏈列＋本檔史料 −3）；逐檔清單＝CrossPlatform_R213_DebtZero_FourParty_Evidence.md〈三-5〉。"),
    ("R213", 116735, 118954, +2219,  # round-label-ok
     "[非淨減法輪][回歸鎖軌補申報至軌上限 309（既申報 306，差額 3），餘額歸主軌，由 "
     "_REPIN_APPROVED_ROUND_OVERAGE 的 R213 名冊列承接，見 _REGRESSION_LANE_LOG 同輪列] "
     "同標籤第三列（SelfImproving P0 實作收尾；TCS Stage-2 凍結、QA 預審二審 PASS）："
     "新鎖檔 test_selfimproving_check.py（P0 驗收測試全集）＋本檔自身漂移（本列、同輪列、"
     "名冊列與名冊上限上修、接鏈列）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R213 標記行。"),
    ("R213", 118954, 119056, +102,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 R213 名冊列"
     "承接（精確淨額已更新）] 同標籤第四列（SelfImproving P0 SCG-4 一審修復：F-03～F-05、F-07）："
     "test_selfimproving_check.py 補斷言與誘餌檔（R18 (c) 路徑逃逸、R3 文字形態逐行解析、"
     "[warn]／NE 字樣、守衛面 P2 暴露無、引言不比對對照、os.system 攔截、模組暫存目錄改 "
     "setUpModule）＋本檔自身漂移（本列、名冊 R213 的理由文字、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R213", 119056, 126726, +7670,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R213 名冊列承接（精確淨額已更新）] 同標籤第五列（SelfImproving P1 實作收尾：TCS "
     "Stage-2 已凍結 digest d7555681…；QA 預審 PASS；headless hooks-ON Sonnet Developer "
     "交卷、主控親驗）：P1 驗收測試七檔（TCS 的 AT 全集，回歸鎖性質）＋夾具 "
     "_selfimproving_fixtures.py、P0 鎖檔 test_selfimproving_check.py R67 同步、"
     "test_platform_neutral_paths.py／test_windows_forbidden_filename_parity.py 同批微調、"
     "本檔自身漂移（凍結表新列、本列、名冊 R213 的理由文字與精確淨額、接鏈列）；P1 測試"
     "類別與夾具的 chunk 於 docstring 指名受測模組使分桶歸 mixed（正確分類）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R213", 126726, 127446, +720,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R213 名冊列承接（精確淨額已更新）] 同標籤第六列（SelfImproving P1 SCG-4 一審 FAIL "
     "修復棒：TCS 勘誤一 digest 5f22134c…、DEF-200-556／557／558 碼修、新增 AT 的測試）："
     "test_selfimproving_events.py／test_selfimproving_export_status.py／"
     "test_selfimproving_props.py／test_selfimproving_research_scan.py／"
     "test_root_module_layout.py／_selfimproving_fixtures.py 擴充＋本檔自身漂移（本列、"
     "名冊 R213 的理由文字與精確淨額、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R213", 127446, 127928, +482,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R213 名冊列承接（精確淨額已更新）] 同標籤第七列（SelfImproving P1 SCG-4 二審 FAIL "
     "修復棒二：TCS 勘誤二 digest 8bce1978…、DEF-200-556／557 殘留碼修、新增 AT 的測試）："
     "test_selfimproving_events.py／test_selfimproving_research_scan.py／"
     "test_selfimproving_props.py／test_selfimproving_export_status.py／"
     "test_root_module_layout.py／_selfimproving_fixtures.py 擴充＋本檔自身漂移（本列、"
     "名冊 R213 的理由文字與精確淨額、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R213", 127928, 128106, +178,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R213 名冊列承接（精確淨額已更新）] 同標籤第八列（SelfImproving P1 SCG-4 三審 FAIL "
     "修復棒三：TCS 勘誤三 digest 5acae9f9…、DEF-200-556 殘留碼修（初始 URL 歸 network、"
     "Content-Length ASCII）、R43 host 字元判準與超長連接埠、新增 AT 的測試）："
     "test_selfimproving_research_scan.py／test_selfimproving_props.py 擴充＋本檔自身漂移"
     "（本列、名冊 R213 的理由文字與精確淨額、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R213", 128106, 128203, +97,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R213 名冊列承接（精確淨額已更新）] 同標籤第九列（SelfImproving P1 SCG-4 四審 FAIL "
     "修復棒四：TCS 勘誤四 digest 5e4766a9…、DEF-200-556 殘留碼修（request 段 ValueError 歸 "
     "network）、新增 AT 的測試）：test_selfimproving_research_scan.py 擴充＋本檔自身漂移"
     "（本列、名冊 R213 的理由文字與精確淨額、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"),
    ("R214", 128203, 128652, +449,  # round-label-ok
     "[非淨減法輪][回歸鎖軌不申報，全額歸主軌（主軌 +449 ≤ 515，款(11) 連升第 1 輪；"
     "R213 名冊列使連升歸零）] 哨兵自願停機後不續跑三根因（DEF-200-560／561／562）："
     "test_context_budget_guard.py／test_wake_chain_halt_r278.py／test_session_brief.py／"
     "test_sentinel_tick_e2e_r145.py 回歸鎖擴充（對話活動重放與真 tick 整合、寬限提示辨識、"
     "逃生口出聲、白名單第 7 格、夾具改對話 timestamp）＋本檔自身漂移（本列、回歸鎖軌同輪列、"
     "到期兌現列 (214, 515) 並重新武裝 216／514、_PHASE2_REVIEW_LOG 新列、接鏈列）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據檔 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 128652, 129076, +424,  # round-label-ok
     "[非淨減法輪][回歸鎖軌申報 309，主軌 564＞515 超額 49 待主控名冊例外] 同標籤第二列：哨兵雙駕駛"
     "（DEF-200-564／565）回歸鎖＋QA 修復棒二＋QA 複審 R2 一格＋本檔自身漂移；逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 129076, 136807, +7731,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，主軌超額由主控依 P0 先例走 "
     "_REPIN_APPROVED_ROUND_OVERAGE 名冊例外承接] 同標籤第三列（SelfImproving P2 第二段實作："
     "TCS Stage-2 digest c2617409…；promote／rollback／Console 載體 obs-add／obs-close 與 "
     "DEF-200-559 的驗收測試）：新鎖檔 test_selfimproving_promote.py／"
     "test_selfimproving_console_obs.py／test_selfimproving_p2_meta.py／"
     "_selfimproving_p2_fixtures.py、既有 SelfImproving 鎖檔與 test_apply_lock.py 擴充＋本檔"
     "自身漂移（本列、回歸鎖軌同輪列、接鏈列）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 136807, 136831, +24,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R214 名冊列承接] 同標籤第四列（SelfImproving P2 收尾單人窗口：主控親驗後的 ruff／"
     "E501 存量行修、QA 複審 R2 一格拆行、R214 名冊列與名冊上限的可見上修、本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列））。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 136831, 136941, +110,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R214 名冊列承接] 同標籤第五列（SelfImproving P2 收尾修復棒一：AT-240-2-E-3 的 CLI 抽樣"
     "與 OBS-SI-261 的 export 測試，test_selfimproving_events_p2.py 擴充＋本檔自身漂移）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據檔 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 136941, 137312, +371,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R214 名冊列承接] 同標籤第六列（SelfImproving P2 SCG-4 一審修復棒二：D-01 腳本入口檔尾、"
     "D-02 目錄項債回 37 的換入轉碼與半換入還原、D-03／D-04／D-09 補斷言、D-10 新機械鎖 "
     "TestMainGuardIsTheLastTopLevelStatement 與兩支既有違反檔、verify --json 拒收；"
     "七支測試檔漂移＋本檔自身漂移）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據檔 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 137312, 137320, +8,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的 "
     "R214 名冊列承接] 同標籤第七列（P2 push 後收斂：AT-235-1-E-2 (c) 執行緒競態子案改 "
     "ThreadPoolExecutor 使例外可見，test_selfimproving_console_obs.py −3＋本檔自身漂移）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據檔 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 137320, 141113, +3793,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第八列（SelfImproving P3 實作＋SCG-4 修復棒：TCS Stage-2"
     "digest f7150d4a…、QA 一審 FAIL→修復棒→二審 PASS）：新鎖檔 _selfimproving_p3_fixtures.py／"
     "test_selfimproving_measure.py／test_selfimproving_measure_verb.py／"
     "test_selfimproving_measure_probe.py／test_selfimproving_capacity_retire.py／"
     "test_selfimproving_p3_meta.py（TCS 的 AT 全集，回歸鎖性質）、既有 SI 測試的 R134 同步站點"
     "（capability／console_obs／check／events／export_status／p2_meta／props／夾具）"
     "＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據檔"
     "docs/06_quality/SCG4-REVIEW-SelfImproving-P3-20261024.md。"),
    ("R214", 141113, 141175, +62,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第九列（SelfImproving 收尾單人窗口 2026-10-25：完備性稽核"
     "G-01／G-02／G-06／G-12 修法與勘誤四跨磁碟機）：test_selfimproving_sandbox.py +28"
     "（G-06 回歸鎖 test_d20、跨磁碟機 test_d21）、test_selfimproving_decide.py +5"
     "（AT-212-1-E-2 新增 sdk-no-origin 情境、AT-212-4-E-1 區塊清單對照）、"
     "test_selfimproving_verify.py +13（夾具改提案者判準、跨磁碟機 test_d22）、本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據檔"
     "docs/06_quality/SCG4-REVIEW-SelfImprovingDecide-P2b-20261024.md〈真機驗證結果〉。"),
    ("R214", 141175, 141396, +221,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十列（掌舵者 2026-10-26 T1：問題三「開場偵測機械化」與"
     "問題五「帳本歸零」的根層修法）：test_session_brief.py +180（SiStatusLineTest 十二格與"
     "setUpModule 替身隔離）、test_selfimproving_check.py +19（Git creationflags 鎖）、"
     "test_run_root_unittests.py +12（OBS-SI-208 失敗明細目錄隔離鎖）、"
     "test_doc_loc_baseline_freshness_r60.py +11（OBS-SI-206 表③標頭前提及不算鎖）"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝commit 7498133d／9793ac23 與 docs/06_quality/SelfImproving_Observation_Ledger.md。"),
    ("R214", 141396, 143732, +2336,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十一列（議題中心階段一＋二 2026-10-27）："
     "test_selfimproving_issues.py 1985、test_selfimproving_issuemap.py 173 兩支新檔"
     "（PRD Issue_Center_PRD.md v1.0、TCS-IssueCenter-20261027；SCG-4 一審 FAIL→"
     "修復棒補斷言→二審 PASS）、test_selfimproving_export_status.py +156、"
     "test_selfimproving_capability.py +3（同步鎖）＋本檔自身漂移。逐檔清單見"
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/06_quality/SCG4-REVIEW-IssueCenter-20261027.md、RTM-IssueCenter-20261027.md。"),
    ("R214", 143732, 144295, +563,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十二列（帳本改 DB P0 收尾單人窗口 2026-10-31：TCS-"
     "SelfImprovingLedgerDb-P0 Stage-2 已凍結，十二份規格階段文件已先行 commit）："
     "新測試檔 test_selfimproving_ledgerdb_p0.py（TCS 的 DT 全集，文件結構謂詞與判準函式"
     "自證）入基準表＋本檔自身漂移（本列、名冊 R214 的理由文字與精確淨額、接鏈列）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/06_quality/SelfImproving_LedgerDb_P0_Baseline.md。"),
    ("R214", 144295, 144492, +197,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十三列（無人續跑扇出被 harness 停掉 2026-10-31："
     "DEF-200-574／575 回歸鎖）：test_context_budget_guard.py +83（PrintModeBgCeilingTest"
     "六條：spawn 環境注入上限、三上界方向鎖、planner timeout／env 同源 AST、stderr 標記、"
     "prompt 預算句、stop_reason 點名；ProbeOpenness setUp／_probe 自釘＋hermetic 案）、"
     "test_run_root_unittests.py +62（UnattendedPostureFenceTest 五條）、"
     "test_mac_endurance_r83.py +4（牆鐘同源參照）、"
     "_selfimproving_fixtures.py +1（_STRIP 加鍵）、test_selfimproving_ledgerdb_p0.py +26"
     "（P0 SCG-4 一審 F-06／F-07：生效階段值域、案文檢查器反例）＋本檔自身漂移（本列、"
     "回歸鎖軌同輪列、"
     "接鏈列、名冊句）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/04_planning/ADR/ADR-XPLAT-004-token-endurance-protocol.md §2.12。"),
    ("R214", 144492, 144720, +228,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十四列（收尾常態規則的機械物 2026-11-01：掌舵者真機回報"
     "sid 655d9777 line 8687、症狀 line 8657；新 Stop 守衛 check_pending_handoff.py）："
     "test_check_pending_handoff.py 206（新鎖檔入基準表：判準紅綠、回合邊界、子行程真跑、"
     "登記面與姊妹檔對帳）、test_check_hooks_liveness.py +3（登記基準一格）＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝根 CLAUDE.md"
     "〈收尾常態規則〉與 .claude/hooks/check_pending_handoff.py 檔頭立案段。"),
    ("R214", 144720, 148261, +3541,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十五列（SelfImproving P4 自動演化排程實作收尾 2026-11-09："
     "TCS-SelfImproving-P4 Stage-2 凍結 digest a8671d0f…、QA SCG-0～3 二審 PASS、"
     "掌舵者 T1 立案 sid f1522ddb line 14）：新鎖檔 test_selfimproving_schedule_model／"
     "_gate／_patrol／_advance.py 與夾具 _selfimproving_p4_fixtures.py 入基準表"
     "（TCS 的 AT 全集，回歸鎖性質）、既有 SI 測試同步站點（capability／check／"
     "console_obs／issues）、install_windows_nightly 三層鎖逐任務、platform_neutral_paths"
     "重釘註解＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/06_quality/SCG0-REVIEW-SelfImprovingSchedule-20261109.md。"),
    ("R214", 148261, 148311, +50,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十六列（SelfImproving P4 收尾單人窗口 2026-11-09 根層全套"
     "實跑：P4 新增面與既有護欄鎖互撞的修法 D-IMP-7 ＋ SCG-4 一審 B-1 夾具修法 D-IMP-8）：夾具 "
     "_selfimproving_p4_fixtures.py 加 STUB 常數、test_selfimproving_schedule_gate.py 的 "
     "AT-436-4-2 改逐旗標、test_selfimproving_schedule_patrol.py 改逐行判定、"
     "test_windowsapps_guard_cross_consistency.py 登記 schedarm.py、SA 的 AT-439-1-1 夾具反向、"
     "test_check_script_parity.py 的 AC 釘選 47→48 與 WHY、本檔自身漂移（Scan-H 凍結對"
     "註解、本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P4-20261109.md §7.1 D-IMP-7。"),
    ("R214", 148311, 148378, +67,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十七列（SelfImproving P4 OS 任務真機首跳 2026-11-09 的修法，"
     "TCS-P4 §7.1 D-IMP-9）：test_selfimproving_schedule_patrol.py 入口路徑序回歸測試、"
     "test_selfimproving_schedule_advance.py M 類 MEMORY-DIR 判準回歸測試、"
     "test_selfimproving_schedule_gate.py 載具 UTF-8 回存斷言與字碼頁模擬、"
     "test_install_windows_nightly.py 新裝任務結構預設值與 never_ran 回歸測試＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P4-20261109.md §7.1 D-IMP-9。"),
    ("R214", 148378, 148398, +20,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十八列（議題中心效能 AT 估計量改子行程 CPU 秒數 2026-11-09，"
     "TCS-IssueCenter 勘誤五 5-1；pre-push 被 AT-IC-12-1-1 擋下）：test_selfimproving_issues.py "
     "的 CPU 包裝常數與 timed_export＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-IssueCenter-20261027.md 勘誤五、"
     "docs/06_quality/SelfImproving_Observation_Ledger.md 的 OBS-SI-371。"),
    ("R214", 148398, 149844, +1446,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第十九列（SelfImproving P5 頂尖專家四問審視實作 2026-11-10，"
     "TCS-P5）：新鎖檔 test_selfimproving_fourq_model.py、test_selfimproving_fourq_gate.py"
     "與夾具 _selfimproving_p5_fixtures.py 入基準表、既有 SI 測試檔與夾具的同步站點漂移"
     "＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P5-20261110.md。"),
    ("R214", 149844, 149907, +63,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十列（SelfImproving P4 真機缺陷 2026-11-10，TCS-P4 D-IMP-11："
     "巡邏器無人時額度帶量不到，改以 sched.measured_state 補量）：test_selfimproving_"
     "schedule_model.py 與 test_selfimproving_schedule_patrol.py 的回歸測試＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P4-20261109.md §7.1 D-IMP-11。"),
    ("R214", 149907, 149973, +66,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十一列（首個真實無人運轉 RUN-SI-006 揭露的研究來源副本修正，"
     "TCS-P4 D-IMP-12，以及 AT-445-1-1 常駐不變式，TCS-P5 勘誤十一）：test_selfimproving_"
     "schedule_patrol.py 的回歸測試、夾具 _selfimproving_p4_fixtures.py 與 test_selfimproving_"
     "fourq_gate.py 的同步＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P4-20261109.md §7.1 D-IMP-12。"),
    ("R214", 149973, 152057, +2084,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十二列（P6 研究來源單一化與歷史缺陷反事實回測，TCS-P6）："
     "新增 _selfimproving_p6_fixtures.py 與 test_selfimproving_registry.py、netfetch.py、"
     "backtest.py 入基準表，test_selfimproving_research_scan.py 搬出研究來源測試而縮小，"
     "其餘 SI 測試檔同步漂移＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/ 下 TCS-SelfImproving-P6 規格。"),
    ("R214", 152057, 152100, +43,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十三列（SCG-4 一審 P2 修正：expand 非 UTF-8 拒收新 AT、"
     "範圍守衛允許集合補同步站點與重釘檔）：test_selfimproving_netfetch.py 新 AT、"
     "test_selfimproving_backtest.py 允許集合＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、"
     "名冊句）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P6-20261110.md。"),
    ("R214", 152100, 152122, +22,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十四列（推送閘門 ruff 修正：P6 新檔 import 排序（I001）、"
     "未用 import（F401）、fetch.py 文件字串折行；行數漂移）：test_selfimproving_registry.py"
     "、test_selfimproving_netfetch.py 漂移＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、"
     "名冊句）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P6-20261110.md。"),
    ("R214", 152122, 152147, +25,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十五列（OBS-SI-383／382 修正：回測稽核排除 harness 回報工具、"
     "範本補 400 字元上限）：test_selfimproving_backtest.py 新 AT 與斷言＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md"
     " 尾端 R214 標記行；證據＝docs/03_testing/contracts/TCS-SelfImproving-P6-20261110.md。"),
    ("R214", 152147, 152209, +62,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十六列（OBS-SI-384 修正：回測收尾判準認交卷 tool_result、"
     "交卷不計讀取、Read 錯鍵取 path）：test_selfimproving_backtest.py 新 AT（E-4～E-6）與"
     "固件＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見"
     " CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P6-20261110.md。"),
    ("R214", 152209, 156370, +4161,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十七列（SelfImproving P7 核准流程 UI 化第一波收尾，"
     "TCS-P7）：新增 _selfimproving_p7_fixtures.py 與 test_selfimproving_p7_report／"
     "memory／push.py 入基準表，既有 SI 測試檔的同步站點漂移（能力登記、入口動詞、"
     "範圍守衛聯集）＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝"
     "docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 156370, 157331, +961,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十八列（SelfImproving P7 資安審查修復收尾，TCS-P7 勘誤三）："
     "test_selfimproving_p7_push.py 補齊 26 條新 AT 與 SID／遠端核對／內容約束驗收、"
     "夾具與能力登記數（78 變 79）的同步站點漂移＋本檔自身漂移（本列、回歸鎖軌同輪列、"
     "接鏈列、名冊句）。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 157331, 158367, +1036,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第二十九列（SelfImproving P7 資安複審與 SCG-4 修復收尾，"
     "TCS-P7 勘誤三 E-29～E-47）：test_selfimproving_p7_push.py 補齊 31 條新 AT 與突變"
     "判別測試、memory／report 補後像量不到與快照 emit 例外的驗收、夾具綁定事件雜湊"
     "的同步站點漂移＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 158367, 158490, +123,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十列（SelfImproving P7 勘誤 E-48～E-52 對號：git 設定"
     "甲乙丙三類鍵、乙類鍵 arm 時記錄 config_pins、正控 AT-749-5-9 與負控 AT-749-5-E-9、"
     "AT-747-10-2 走真規則）：test_selfimproving_p7_push.py／_report.py 的驗收測試＋本檔自身"
     "漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 158490, 158964, +474,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十一列（SelfImproving P7 安全複審 R3 修復，TCS-P7 勘誤 "
     "E-53～E-62：替換物件與 repo 狀態偵測、git 子行程環境允許清單、credential.*／filter.*／"
     "屬性來源納管、絕對路徑 git 結構鎖）：test_selfimproving_p7_push.py 的實 git 驗收測試"
     "與突變判別、夾具環境測試縫、既有 SI 測試檔因 git 一律絕對路徑的同步站點漂移＋本檔"
     "自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 158964, 159222, +258,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十二列（SelfImproving P7 收斂輪，TCS-P7 勘誤 E-65～E-71：網址"
     "限定 http 鍵、送出前復驗 repo 狀態、單點斷言補強）：test_selfimproving_p7_push.py 的新 AT"
     "與舊斷言同步＋本檔自身漂移（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SelfImproving-P7-20261111.md。"),
    ("R214", 159222, 159921, +699,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十三列（sessionctl 第一段：續跑成本選路、過期 session 不續跑、"
     "洩漏圍籬假陽性修正，與第一波推送守門跨平台修復）：新鎖檔 test_sessionctl_switch.py "
     "519、test_context_budget_guard.py +120、test_selfimproving_p7_push.py +45＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SessionCtl-20261113.md。"),
    ("R214", 159921, 160002, +81,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十四列（CI 根因修復與獨立 QA 缺口補測：AT-749-5-E-2-c 改為各"
     "平台都跑、閒置門檻與子代理判準、gc 接線、方向鎖、_parse_etime，TCS-P7 勘誤 E-78）："
     "test_selfimproving_p7_push.py +24、test_sessionctl_switch.py +43＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/SessionCtl_Defect_Evidence_20261114.md。"),
    ("R214", 160002, 162239, +2237,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十五列（sessionctl 第二段：交接包與自動切換、背景代理名冊與停止、"
     "SendMessage 續棒成本閘、Stop 出聲、模型建議與 hook 面）：新鎖檔 test_sessionctl_handoff.py "
     "1097、test_sessionctl_roster.py 662、test_sessionctl_hooks.py 331、"
     "test_sessionctl_modelmix.py 94，既有 test_context_budget_guard.py +18、"
     "test_check_hooks_liveness.py +4、test_bash_probe_spec_contract.py +3、"
     "test_selfimproving_schedule_advance.py +1（Python 3.12 兩處小修）＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/SessionCtl_Defect_Evidence_20261114.md。"),
    ("R214", 162239, 162556, +317,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十六列（等待工具 ciwait 與鐵律六判準⑤，DEF-200-586）："
     "新鎖檔 test_ci_wait.py 234、test_block_destructive_git_r83.py +72＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/SessionCtl_Defect_Evidence_20261114.md。"),
    ("R214", 162556, 163734, +1178,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十七列（Token 浪費：續棒看快取冷熱、收斂閘、回合結束推回、"
     "pre-push 快層先行、浪費帳探針）：新鎖檔 test_sessionctl_converge.py 368、"
     "test_waste_census_metrics.py 303、test_sessionctl_cachegate.py 243，既有 "
     "test_sessionctl_hooks.py +120、test_pre_push_dispatcher.py +117、"
     "test_check_hooks_liveness.py +2、test_sessionctl_switch.py +1、"
     "test_ci_wait.py +4（FR-TW-12 預設逾時釘住）＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-TokenWaste-20261114.md。"),
    ("R214", 163734, 164856, +1122,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十八列（額度配速：窗內配速床、趕工戳記，DEF-200-589，與"
     "DEF-200-588 冷叫醒閘補測）：新鎖檔 test_quota_pace_floor.py 330、test_quota_rush.py 415，"
     "既有 test_quota_policy.py +314、test_platform_neutral_paths.py +2、"
     "test_sessionctl_converge.py +36、test_sessionctl_hooks.py +8＋本檔自身漂移"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-TokenWaste-20261114.md。"),
    ("R214", 164856, 164904, +48,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第三十九列（獨立 QA 存活突變補測：快取計時取最後一筆、"
     "續棒理由恰 8 字、短窗上界含 1440 分、AT-TW-79～81 編號）：既有 "
     "test_sessionctl_cachegate.py +25、test_quota_pace_floor.py +8、"
     "test_sessionctl_converge.py ±0、test_sessionctl_hooks.py ±0＋本檔自身漂移 +15"
     "（本列、回歸鎖軌同輪列、接鏈列、名冊句）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-TokenWaste-20261114.md。"),
    ("R214", 164904, 165269, +365,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十列（額度閘三缺陷修復的回歸鎖，DEF-200-590／591／592）："
     "新鎖檔 test_ci_paths_cover_root_consumers.py 222，既有 test_context_budget_guard.py +46、"
     "test_quota_rush.py +62、test_tlc_runner_timeout.py +21（時序偶發修復）＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/AutoSDD_Defect_Log.md 的 DEF-200-590／591／592。"),
    ("R214", 165269, 166107, +838,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十一列（tools/tests 跨機分片的回歸鎖，DEF-200-593，含兩份"
     "獨立審查條件的修正：彙總取消守衛、種子過期比對、main rc 端到端、成長 tripwire）："
     "新鎖檔 test_suite_shard.py 756，既有 test_smoke_ci_sync.py +59（job 登記表搬移、smoke 兩步刪除）、"
     "test_platform_neutral_paths.py +2（tools 樹下限重釘）、test_selfimproving_p7_push.py +5"
     "（E_8 改假時鐘，消除全套高負載下的時序偶發）＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/AutoSDD_Defect_Log.md 的 DEF-200-593。"),
    ("R214", 166107, 166149, +42,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十二列（DEF-AC-041：read profile 放行 Bridge "
     "safe.directory 三變數恰合形態的測試）：test_selfimproving_p7_push.py +31"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 166149, 167360, +1211,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十三列（額度自願停工續航 park 的回歸鎖，"
     "DEF-200-594～596，含全套進度落檔測試）：新鎖檔 test_sessionctl_park.py 985，"
     "既有 test_waste_census_metrics.py +100、test_sessionctl_hooks.py +48、"
     "test_check_pending_handoff.py +30、test_run_root_unittests.py +21、"
     "test_sessionctl_converge.py +4、既有名冊登記新檔 +7＋本檔自身漂移。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SessionPark-20261116.md。"),
    ("R214", 167360, 169201, +1841,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十四列（背景子代理監督、封存、轉送與半路停工的回歸鎖，"
     "DEF-200-597～605）：新鎖檔 test_sessionctl_seal.py 304、_watch.py 332、"
     "_supervise.py 279、_forward.py 327、test_waste_census_supervision.py 170，"
     "既有 test_check_pending_handoff.py +133、test_sessionctl_converge.py +115、"
     "test_sessionctl_handoff.py +35、test_waste_census_metrics.py +33、"
     "test_sessionctl_hooks.py +16、test_sessionctl_roster.py +8、"
     "test_check_hooks_liveness.py +3、跨檔鎖重釘站點與 E501 折行＋本檔自身漂移。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SessionCtl-20261113.md。"),
    ("R214", 169201, 169216, +15,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十五列（nightly 2026-11-17 暴露的測試不密閉：watch CLI "
     "測試的子行程以真憑證量真額度，短窗過門檻即 rc 5；改為隔離快取預種低水位讀數）："
     "test_sessionctl_watch.py +8＋本檔自身漂移 +7。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 "
     "R214 標記行。"),
    ("R214", 169216, 169243, +27,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十六列（DEF-200-606 E-TS-1：名冊認 harness 的 TaskStop "
     "killed 通知）：test_sessionctl_roster.py +20＋本檔自身漂移 +7。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 169243, 169263, +20,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十七列（DEF-200-607 收尾：watch 測試寫額度快取＝寫端，"
     "補模組級圍籬並登記為第七支寫端；E501 折行）：test_sessionctl_watch.py +11、"
     "test_run_root_unittests.py +1＋本檔自身漂移 +8。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 169263, 169279, +16,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十八列（DEF-200-608：負載平衡測試的牆鐘門檻在 pre-push "
     "滿載時翻紅，改判兩支慢模組執行時段重疊）：test_run_root_unittests.py +10＋本檔自身漂移 +6。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 169279, 169344, +65,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第四十九列（DEF-200-609：V-F1 真機暴露冷窗轉送被 SI 巡邏寫入"
     "擋死且畫面無聲）：test_sessionctl_handoff.py +33、test_sessionctl_forward.py +25"
     "＋本檔自身漂移 +7。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 169344, 169354, +10,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十列（DEF-200-610：AT-217-1-1 牆鐘上界改量主行程 CPU 秒數，"
     "TCS-SelfImproving-P2 勘誤五）：test_selfimproving_verify.py +3＋本檔自身漂移 +7。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 169354, 170877, +1523,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十一列（換 session 依快取成本、主控保溫與子代理分段等待的回歸鎖，"
     "DEF-200-612～615）：新鎖檔 test_sessionctl_costmodel.py、_keepwarm.py、_longwait.py、"
     "test_realverify_lib.py，既有 test_sessionctl_watch.py、_hooks.py、_handoff.py、_forward.py、"
     "_switch.py、_converge.py、_cachegate.py、_roster.py、_supervise.py，"
     "test_windowsapps_guard_cross_consistency.py（兩筆登記）、"
     "test_subprocess_encoding_hygiene.py（掃描面下限重釘）、E501 折行＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/03_testing/contracts/TCS-SessionSwitch-CostModel-20261118.md。"),
    ("R214", 170877, 171508, +631,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十二列（換 session 成本模型的 park 到點選路與量測端，"
     "DEF-200-616 偶發測試根因）：新鎖檔 test_sessionctl_park_route.py、"
     "test_waste_census_keep.py，既有 test_context_budget_guard.py（閂鎖鍵時鐘回歸）"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md。"),
    ("R214", 171508, 171680, +172,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十三列（QA 退件：同 session 自續跑不算交棒，DEF-200-617／618）："
     "既有 test_sessionctl_seal.py、_handoff.py、_keepwarm.py、_converge.py、"
     "_park_route.py 的回歸鎖與反向變體＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md。"),
    ("R214", 171680, 171860, +180,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十四列（複審 P3 三條收尾：舊格式 ack 判準一致、hook 接線"
     "突變存活、RealVerify 失敗保留證據，DEF-200-619～621）："
     "既有 test_sessionctl_seal.py、_handoff.py、_keepwarm.py、test_context_budget_guard.py、"
     "test_realverify_lib.py 的回歸鎖與反向變體＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md。"),
    ("R214", 171860, 171934, +74,  # round-label-ok
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的"
     "R214 名冊列承接] 同標籤第五十五列（監督／保溫的正常結果不得呈現成錯誤，DEF-200-622／623）："
     "既有 test_sessionctl_watch.py、_keepwarm.py、_longwait.py、_hooks.py 的回歸鎖與反向變體"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R216_SessionSwitch_CostModel_Closure_Evidence.md。"),
    ("R214", 171934, 176282, +4348,  # round-label-ok r217a9
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第五十六列（R217 工作推進軸期 A 收尾單人窗口：未結項登記簿 OIR、完成"
     "閘、叫醒預算、名冊收斂與交棒後舊視窗自動關閉的回歸鎖與真行程鎖）：新鎖檔 test_openitems_driv"
     "e.py、test_openitems_gate.py、test_openitems_ledger.py、tes"
     "t_openitems_marker_lock.py、test_openitems_scan.py、test_s"
     "essionctl_oldwin.py，既有 test_realverify_lib.py、test_sessi"
     "onctl_roster.py、_watch.py、_keepwarm.py、_hooks.py、test_wa"
     "ste_census_metrics.py（併入 A7 量測鎖）＋本檔自身漂移。逐檔清單見 CrossPlatf"
     "orm_R145_Scan_Findings.md 尾端 R214 標記行；證據＝docs/06_quality"
     "/CrossPlatform_R217_WorkProgress_Closure_Evidence.md。"),
    ("R214", 176282, 176890, +608,  # round-label-ok r218bs1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第五十七列（R218-B 副作用隔離 S1：判準核心 sandbox_scope、job 環境"
     "允許表與沙盒目標 OS 自毀的回歸鎖）：新鎖檔 test_sandbox_scope.py（含真行程 E2E）、"
     "test_platform_neutral_paths.py 的 tools/tests 掃描面下限重釘 133→159＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R217_WorkProgress_Closure_Evidence.md。"),
    ("R214", 176890, 177121, +231,  # round-label-ok r218bs5
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第五十八列（R218-B 副作用隔離 S5：realverify 排程租約帳 "
     "leases.py 與 sched.py 的 OS 自毀的回歸鎖）：新鎖檔 test_realverify_leases.py"
     "（假排程器＋假主人存活縫；真排程 E2E 在 tools/probe/realverify_leases_e2e.py）"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R217_WorkProgress_Closure_Evidence.md。"),
    ("R214", 177121, 177588, +467,  # round-label-ok r218bs2
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第五十九列（R218-B 副作用隔離 S2：排程隔離判準自 planner "
     "拆出的 sched_isolation.py 的回歸鎖）：新鎖檔 test_sched_isolation.py"
     "（隔離判準與 planner 接線的單元鎖）＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R217_WorkProgress_Closure_Evidence.md。"),
    ("R214", 177588, 187294, +9706,  # round-label-ok r218clos1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十列（R218 本批收尾單人窗口：額度牆續航、背景代理掌控、"
     "副作用隔離與真機驗證家族的回歸鎖）：新鎖檔 test_sessionctl_quotawall.py、"
     "test_sessionctl_keepwarm_q2.py、test_sessionctl_park_q3.py、test_sessionctl_control.py、"
     "test_se_s3_sites.py、test_realverify_se_locks.py 等與既有測試檔的回歸鎖＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 187294, 187322, +28,  # round-label-ok r218fix4
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十一列（DEF-200-645 修復：測試沙箱把交接包與痕跡居所"
     "圍進暫存的防回歸鎖）：既有 test_model_roles.py 的沙箱居所圍籬與其防回歸測試"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 187322, 187428, +106,  # round-label-ok r218w19b
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十二列（W11b 短窗判準抽出的新鎖檔與 FIX5 跨平台測試修正）："
     "新鎖檔 test_quota_short_window_w11b.py 與既有 test_se_s3_sites.py、"
     "test_openitems_run_died.py 等的回歸鎖＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 187428, 187473, +45,  # round-label-ok r218fix6
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十三列（W20-FIX6：CI 6b043a7b 的 skip 天花板與 Windows "
     "handoff spawn 測試修正）：既有 test_sched_isolation.py 三支 E2E 改為各平台真跑、"
     "test_sessionctl_handoff.py 決定性補丁＋本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 187473, 188133, +660,  # round-label-ok r218w6
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十四列（W6：park 等待期間額度提前恢復到點）："
     "新鎖檔 test_sessionctl_parkprobe.py（提前恢復判準、前置、負控與到點子行程契約的回歸鎖）"
     "＋本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 188133, 188274, +141,  # round-label-ok r218close2
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十五列（CLOSE2：W11b 後半 --pace 印 QUOTAWALL_PLAN 行）："
     "新鎖檔 test_pace_quotawall_line_w11b2.py 127 行＋本檔自身漂移；"
     "_ps_engine.py 查證無漂移（凍結值 83 與現況相等，該檔最後 commit 為 80dbd90a，非本批）。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 188274, 189314, +1040,  # round-label-ok r218w5
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十六列（W5 switchplan：換手決策表、硬線待換標記與 watch "
     "switch_due、switch-plan 動詞、M-W1 修正與 M-C1～M-C6／--replay-plan）：新鎖檔 "
     "test_sessionctl_switchplan.py 697 行（決策表逐列向量、與現行三閘＋F4 的 ≥500 向量一致性、"
     "pending 作廢矩陣與閂鎖解耦、封存閘觸發條件不變的負向、watch 掛點、原始碼掃描）與 "
     "test_waste_census_ctl.py 326 行（M-W1 雙口徑、M-C1～M-C6、重放表與真行程入口）"
     "加本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 189314, 189370, +56,  # round-label-ok r218w5fix
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十七列（W5FIX：W5 合入後 pre-push 三紅的修復）："
     "整份檔斷言缺席改 AST 結構判定（test_sessionctl_switchplan.py +27、"
     "test_waste_census_ctl.py +13，含新輔助函式與折行）、"
     "test_quota_rush.py +2（load_policy 站點釘表登記 sections_ctl.py）加本檔自身漂移。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_QuotaWall_Control_Closure_Evidence.md。"),
    ("R214", 189370, 189612, +242,  # round-label-ok r218hyg1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十八列（HYG1：DEF-200-647 worktree 副本汙染掃描、"
     "DEF-200-648 沙盒 git 背景維護競速）：test_worktree_paths.py +108（rglob_live 與五支"
     "真實掃描器的回歸鎖）、test_run_root_unittests.py +113（git_sandbox_fence 圍籬鎖）、"
     "另四支掃描器測試各 +1～+3、本檔自身 +14。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 189612, 189691, +79,  # round-label-ok r218d649
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第六十九列（D649：DEF-200-649 leak_fence 把真 driver 同時段重排的 "
     "OpenItem 排程判成測試洩漏）：test_context_budget_guard.py +66（LeakFenceTest 三案：真 driver "
     "重排只出聲、無帳本證據／他 label／非 driver／事件早於圍籬／帳本讀不到仍判死、帳本路徑字面鎖）"
     "加本檔自身 +13。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 189691, 189755, +64,  # round-label-ok r218flk1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十列（FLK1：DEF-200-650 statusline smoke 斷言綁產品 150 ms "
     "牆鐘預算而在並行全套間歇紅）：test_sessionctl_visibility.py +52（run_statusline 載具只換區段"
     "時限、慢機器回歸鎖一案）加本檔自身 +12。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 189755, 189799, +44,  # round-label-ok r218close3
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十一列（CLOSE3：DEF-200-651 砍樹前先等到觀測孫行程、"
     "DEF-200-652 switch-plan smoke 設定目錄圍到 tmp）：test_selfimproving_p7_push.py +25、"
     "test_sessionctl_switchplan.py +6 加本檔自身 +13。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 189799, 191175, +1376,  # round-label-ok r218wpqv
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十二列（WP-QV 額度唯一權威判決：新鎖檔 "
     "test_sessionctl_qv.py 收判決決策表、判決行、消費端改接、單一家鎖與 E2E；既有鎖檔"
     "隨 quota／sessionctl／SI 消費端改接同步改寫，加本檔自身重釘漂移）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "規格＝docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md。"),
    ("R214", 191175, 191300, +125,  # round-label-ok r218flk2
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十三列（FLK2：DEF-200-654 FRESH 選路交接包以真憑證補量、"
     "真讀數汙染模組共用快取）：test_context_budget_guard.py +113（交接包模組圍籬、兩類專屬"
     "空快取、回歸鎖一類三案）加本檔自身 +12。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 191300, 191634, +334,  # round-label-ok r218wpac
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十四列（WP-AC：DEF-200-655 換帳號後舊帳號 halt 標記"
     "仍生效致唯一判決誤判）：test_sessionctl_qv.py +322（AcctSwitchTest 十一案與真標記、"
     "真 /login 記錄逐字重放）加本檔自身重釘漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；規格＝docs/02_architecture/QuotaVerdict_AccountSwitch_Design.md。"),
    ("R214", 191634, 191664, +30,  # round-label-ok r218flk3
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十五列（FLK3：DEF-200-656 E2E 子行程 stderr 依 locale 碼頁"
     "寫中文、父端 utf-8 解碼失敗得 None）：test_sessionctl_qv.py +18（子行程強制 UTF-8 環境、"
     "回歸鎖一案）加本檔自身 +12。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 191664, 191708, +44,  # round-label-ok r218flk4
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十六列（FLK4：DEF-200-657 macOS 上 T① 缺席分支與 stderr "
     "資訊行使兩支測試依宿主平台而紅）：test_sessionctl_qv.py +32（T① 顯式平台、判決只讀 "
     "stdout、stderr 尾行回歸鎖）加本檔 +12。逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 191708, 191947, +239,  # round-label-ok r218wpci
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十七列（WP-CI：DEF-200-658 ci_wait 把 GitHub 排隊逾時"
     "取消當真紅）：test_ci_wait.py +227（排隊逾時分類與重跑上限、真行程重放回歸鎖）加本檔 +12。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 191947, 191992, +45,  # round-label-ok r218flk5
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十八列（FLK5：DEF-200-659 逾時砍樹測試的心跳觀測跟 2 s "
     "牆鐘賽跑）：test_selfimproving_verify.py +33（砍樹閘門、起得晚的回歸鎖）加本檔 +12。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 191992, 192036, +44,  # round-label-ok r218flk5b
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第七十九列（FLK5 二次：pre-push 再紅，成因是掛住探針之前的瞬間"
     "探針與 git apply 也吃 2 s 而先逾時）：test_selfimproving_verify.py +32（只有被測的"
     "那次探針吃 2 s、瞬間步驟改吃寬限）加本檔自身漂移。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；證據＝R218_TestHygiene 證據檔 K 項。"),
    ("R214", 192036, 193666, +1630,  # round-label-ok r218wpsw
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十列（WP-SW：換帳號接手全自動化與子代理掌控，REQ-CTL-49～59）："
     "新鎖檔 test_sessionctl_ackevents／crashguard／othersession／sentgc 四檔，加 test_stdio_utf8、"
     "test_waste_census_ctl、test_sessionctl_parkprobe、agentbrief、ackhook、oldwin 的 AT，"
     "加本檔自身漂移。逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 193666, 193745, +79,  # round-label-ok r218wpsw2
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十一列（WP-SW 第四棒：REQ-CTL-59 連動面 AT-CTL-142～145 "
     "補進 test_sessionctl_crashguard.py）：加本檔自身漂移。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 193745, 193773, +28,  # round-label-ok r218wpsw3
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十二列（WP-SW 合入窗口：DEF-200-663／664 修復鎖）："
     "watch +8、hooks_liveness +4、dev_start +4（效能護欄改倍數），加本檔自身漂移 +12。"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 193773, 195467, +1694,  # round-label-ok r218wpmg
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十三列（WP-MERGE：自動駕駛合入管線，主控 sid 4290bf58 "
     "核准新增 tools/lib/autopilot 與真載具測試的護欄層淨增，QA 實作審 PASS）："
     "新鎖檔 test_autopilot_hooks／merge／push／repin 四檔，加 test_quota_env_layers、"
     "windowsapps_guard 兩檔與 defect_log_crossref 的 AT，加本檔自身漂移。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195467, 195492, +25,  # round-label-ok r218flk7
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十四列（FLK7：DEF-200-668 run_died 真行程 E2E 的殺序競態）："
     "test_openitems_run_died +14（驅動器先砍再砍案例子行程、等案例 pid 檔取代牆鐘等待）"
     "、加本檔自身漂移 +11，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195492, 195540, +48,  # round-label-ok r218flk8
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十五列（FLK8：DEF-200-669 真載具 E2E 依賴機器本地 .venv）："
     "test_autopilot_merge +37（沙盒臨時 venv 建構器、跨卷案例不再 skip），"
     "加本檔自身漂移 +11，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195540, 195744, +204,  # round-label-ok r218wpmgd
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十六列（WP-MERGE-D：DEF-200-671～675 合入管線首戰缺陷）："
     "test_autopilot_merge +104（主樹根／例行帳本／真行程從 worktree 執行／自證替身同形）、"
     "test_autopilot_push +35、test_autopilot_repin +40，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195744, 195807, +63,  # round-label-ok r218flk9
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十七列（FLK9：DEF-200-670 watch 額度閂鎖同鍵連發）："
     "test_sessionctl_watch +51（首次取數落後的確定性重現、真新派工對照組、真子行程 E2E），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195807, 195891, +84,  # round-label-ok r218flk10
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十八列（FLK10：DEF-200-677 root-infra-ci 單 runner 逾時）："
     "test_suite_shard +50（分片 workflow 結構鎖改兩條 workflow 共用）、"
     "test_root_infra_parity +21（CI 專屬彙總器豁免與鎖其確實執行），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195891, 195985, +94,  # round-label-ok r218wpmge
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第八十九列（WP-MERGE-E：合入管線基線空轉修復）："
     "test_autopilot_merge +83（本地等於 origin 的確定性重現、範圍指紋基線鍵、棘輪行不算載具），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 195985, 196587, +602,  # round-label-ok r218wpe1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十列（WP-E1：全功能 E2E 覆蓋率機制）："
     "test_realverify_prd_coverage +402（新鎖檔：母體／帳列判讀／帳列封印／"
     "驅動器第七步／對照表產生器），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 196587, 196661, +74,  # round-label-ok r218oirseal
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十一列（OIR 判讀接 realverify 帳列封印）："
     "test_openitems_ledger +55（RealverifyPassSealTest）、test_openitems_drive +7，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 196661, 196739, +78,  # round-label-ok r218sentgc
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十二列（DEF-200-681 舊哨兵 GC 存取被拒）："
     "test_sessionctl_sentgc +65（S4U 登記殘骸的補權限與存取被拒分支）、park 黃金字串 +1，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 196739, 196877, +138,  # round-label-ok r218aclowner
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十三列（DEF-200-681 S4U 補 FA 真寫入驗收案例）："
     "test_realverify_sched_acl_owner +125（新鎖檔：判決三分支與突變、案例接線、唯讀鎖），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 196877, 196916, +39,  # round-label-ok r218mgleg
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十四列（DEF-200-684 合入範圍 stdin 漏 repin 提交）："
     "test_autopilot_merge +27（重釘提交必須在範圍差集內的回歸鎖），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 196916, 197045, +129,  # round-label-ok r218kwfix
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十五列（DEF-200-682 RV-KW8／RV-W6 案例缺陷修復）："
     "test_realverify_kw8_w6_fixes +116（新鎖檔：KW8 扣共用前綴分母與突變、W6 pid 化心跳讀取），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 197045, 197189, +144,  # round-label-ok r218mcpoff
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十六列（DEF-200-685 連接器賽跑與 DEF-200-687 滿載載具）："
     "test_realverify_kw8_w6_fixes +115（連接器開關斷言，含 DEF-200-686 等待口徑測試）、"
     "test_selfimproving_sandbox +2、test_selfimproving_verify +13（687 寬限與原值斷言），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 197189, 197245, +56,  # round-label-ok r218wpqm
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十七列（DEF-200-688 補量名額範圍對齊快取家）："
     "test_context_budget_guard +45（名額戳記範圍回歸鎖），加本檔自身漂移 +11，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 197245, 197279, +34,  # round-label-ok r218lfmain
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十八列（leak_fence 豁免讀主工作樹 OI 帳本）："
     "test_context_budget_guard +25、test_autopilot_merge +1，加本檔自身漂移 +8，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 197279, 197457, +178,  # round-label-ok r218vwipe
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第九十九列（DEF-200-702 主 .venv 遭 junction 穿透刪除）："
     "test_link_safe_remove +166（真 git＋真連結行為與站點鎖），加本檔自身漂移 +12，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝缺陷帳本 DEF-200-702。"),
    ("R214", 197457, 197696, +239,  # round-label-ok r218wpsupm
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百列（DEF-200-690 WP-SUP-M／AS-0a 浪費帳量測口徑）："
     "test_waste_census_supervision +163、test_waste_census_keep +52、test_waste_census_ctl +16，"
     "加本檔自身漂移 +8，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 197696, 198251, +555,  # round-label-ok r218as1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零一列（DEF-200-691 AutoSwitch AS-1 邊界成本換手決策核心）："
     "test_sessionctl_hold +169、test_sessionctl_premium +161（新鎖檔）、"
     "test_sessionctl_switchplan 與 test_sessionctl_costmodel 增補 C 列矩陣與新三鍵案，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 198251, 198628, +377,  # round-label-ok r218as0b
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零二列（DEF-200-690 AutoSwitch AS-0b 邊界重放、快照 "
     "schema v2 與凍結 fixture）：新鎖檔 test_waste_census_snapshot_v2 +365、"
     "test_waste_census_keep +3，加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 198628, 198914, +286,  # round-label-ok r218supg
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零三列（DEF-200-690 WP-SUP-G AskUserQuestion 閘）："
     "test_sessionctl_askgate +227（新鎖檔）、test_check_pending_handoff +47（在飛改推代決），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 198914, 199277, +363,  # round-label-ok r218as2
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零四列（DEF-200-691 AutoSwitch AS-2 執行面）："
     "test_sessionctl_switchexec +354（新鎖檔），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 199277, 199958, +681,  # round-label-ok r218as3
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零五列（DEF-200-691 AutoSwitch AS-3／AS-4 交接完整性）："
     "test_sessionctl_handoff_check +366、_verify +264（皆新鎖檔）、"
     "test_sessionctl_park_route +31，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 199958, 200081, +123,  # round-label-ok r218asfix
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零六列（DEF-200-690／691 AutoSwitch 審查修補）："
     "test_realverify_lib +37、test_sessionctl_hooks +39、park_route +11、switchexec +9、"
     "supervise +8、watch +7、check_pending_handoff +3，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200081, 200167, +86,  # round-label-ok r218qe
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零七列（Q-E 額度牆 n_live 測試圍籬）："
     "_platform_helpers +51（共用圍籬）與 openitems_gate／keepwarm／quotawall／qv／watch 等圍籬，"
     "加本檔自身漂移 +7，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200167, 200179, +12,  # round-label-ok r218landint
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零八列（fix-venv-wipe 三修補與 autoswitch-land 整合 squash）："
     "兩分支各自重釘的本檔列、名冊、lane 列與接鏈列合併後，本檔 +11、snapshot_v2 +1，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200179, 200200, +21,  # round-label-ok r218zgbp
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百零九列（land-int 合入全套唯一紅，零守衛裸 python 站點登記）："
     "test_windowsapps_guard_cross_consistency +10（switchexec 與 realverify sessionctl_handoff "
     "兩筆非呼叫登記），加本檔自身漂移 +11，逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200200, 200276, +76,  # round-label-ok r218hc
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十列（封存量測 repo 根可注入，三支真行程測試紅）："
     "_platform_helpers +24（沙盒 git repo 夾具）、test_sessionctl_handoff_check +39、"
     "test_sessionctl_handoff_verify +2，加本檔自身漂移 +11，逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200276, 200318, +42,  # round-label-ok r218qh
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十一列（額度判決同源，park 與 watch）："
     "test_sessionctl_qv +20、test_sessionctl_watch +11，加本檔自身漂移 +11，逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200318, 200365, +47,  # round-label-ok r218xplat
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十二列（AutoSwitch 測試跨平台正確性，CI 三支紅）："
     "test_sessionctl_handoff_verify +9、test_sessionctl_switchexec +6、"
     "test_sessionctl_switchplan +5、test_waste_census_snapshot_v2 +14，加本檔自身漂移 +13，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 200365, 201032, +667,  # round-label-ok e2eint
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十三列（E2E 基礎修復整合 P1／P3a／P3b，"
     "REQ-WP-105／106／109／110）：test_openitems_drive +464、test_realverify_lib +159、"
     "test_realverify_prd_coverage -18、test_sessionctl_park_route +23、"
     "test_sessionctl_keepwarm +19、test_sessionctl_handoff +10，加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 201032, 201403, +371,  # round-label-ok e2ep4
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十四列（P4 無人行程額度取數具名原因與權杖過期恢復，"
     "REQ-WP-108 r5.1）：新增 test_quota_unattended_detail_p4 342、test_openitems_drive +16，"
     "加本檔自身漂移 +13，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 201403, 201734, +331,  # round-label-ok wp71s4u
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十五列（RV-WP71 S4U 無人身分額度取數真排程載具，"
     "E2E-WP-71／REQ-WP-108）：新增 test_realverify_wp71_s4u 318，"
     "加本檔自身漂移 +13，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 201734, 202179, +445,  # round-label-ok dsealho
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十六列（DEF-200-703 封存交棒完成閘，REQ-AS-16／17）："
     "新增 test_sessionctl_sealhandover 384、test_check_pending_handoff +31、"
     "test_sessionctl_switchexec +10、test_sessionctl_hooks +10，加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202179, 202272, +93,  # round-label-ok dsealqa
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十七列（DEF-200-703 QA 修補：封存交棒閘與邊界模式脫鉤、"
     "保溫停掛前提、記憶化與壞時戳）：test_sessionctl_sealhandover +49、"
     "test_sessionctl_switchexec +30、test_windowsapps_guard_cross_consistency +4，"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202272, 202295, +23,  # round-label-ok padjunc
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十八列（交接包第 10 欄單一懸空 junction 致整欄量不到，"
     "handoff_pad 逐目錄容錯）：test_sessionctl_handoff_check +15，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202295, 202602, +307,  # round-label-ok iw706
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百一十九列（DEF-200-706 第七類停：OIR work 類積壓、"
     "idlework 判準與 keepwarm work 判決）：test_sessionctl_keepwarm +128、"
     "test_openitems_backlog 新檔 +114、test_sessionctl_handoff_check +43，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202602, 202690, +88,  # round-label-ok iw706b
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十列（DEF-200-706 QA 修補：watch work 分支單元測試、"
     "交接包〈未完成〉自動登記只收頂層條列項、handoff: 人決來源整組形狀鎖）："
     "test_sessionctl_watch +21、test_openitems_backlog +20、test_sessionctl_handoff_check +38，"
     "加本檔自身漂移 +9，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202690, 202732, +42,  # round-label-ok oi007
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十一列（OI-20261207-007：合成測試模組的 __pycache__ "
     ".pyc 殘留清理）：test_run_root_unittests +34，加本檔自身漂移 +8，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202732, 202783, +51,  # round-label-ok oi010
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十二列（OI-20261207-010：realverify 沙盒 hook 載具"
     "驗存在、linked worktree 退主工作樹直譯器、缺席以 EnvMissing 大聲失敗）："
     "test_realverify_lib +47、test_windowsapps_guard_cross_consistency -6（撤 sandbox.py "
     "裸 python 站點登記），加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202783, 202831, +48,  # round-label-ok oi011
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十三列（DEF-200-706 OI-20261207-011：Stop 的 WAIT_RESET "
     "推回認 running 的 watch 為保溫持有者）：test_sessionctl_qv +40（單元改判與真 Stop hook "
     "子行程 E2E），加本檔自身漂移 +8，逐檔清單見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行；證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202831, 202970, +139,  # round-label-ok iw706c
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十四列（DEF-200-706 真實額度洩入圍籬假紅：converge／"
     "sealhandover／switchexec 三圍籬改指測試自有額度快取）：新檔 _quota_fence +34、"
     "新檔 test_sessionctl_quota_fence +82、三圍籬各 +4，加本檔自身漂移 +11，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 202970, 203104, +134,  # round-label-ok macshard
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十五列（OI-20261208-015：macos-compat-ci 的 tools/tests "
     "一步改 matrix 分片，與 windows／root-infra 同一套機制）：test_suite_shard +71（macOS "
     "分片 workflow 鎖四類重放、全集單 runner 錨點改為「無單 runner 全集 CI step」結構鎖）、"
     "test_smoke_ci_sync +53（新兩個 job 的本地載具登記與 act 零通道登記），"
     "加本檔自身漂移 +10，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203104, 203177, +73,  # round-label-ok oi001
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十六列（OI-20261207-001：R-4.5.13-6 escalated "
     "重驅動，讓路用盡升級項由 openitems kick 重驅）："
     "test_openitems_drive +63（RequeueTest 重驅動回歸鎖），"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203177, 203256, +79,  # round-label-ok oi006
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十七列（OI-20261207-006：DEF-200-702 "
     "block_destructive_git 擋含連結的 git worktree remove）："
     "test_link_safe_remove +69（含連結 worktree remove 判準回歸鎖），"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203256, 203554, +298,  # round-label-ok oi017
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十八列（OI-20261207-017：全機單套互斥 "
     "suite_lock 與 pre-push 合計 worker 不超核）："
     "新鎖檔 test_suite_lock_oi017 +287（真行程 E2E），"
     "加本檔自身漂移 +11，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203554, 203622, +68,  # round-label-ok c1wire
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百二十九列（DEF-200-706：C1 派工閘接線，"
     "hook 對 quota_gate 傳 rule=，網頁讀取照放）："
     "test_sessionctl_qv +58（派工閘判決回歸鎖），"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203622, 203857, +235,  # round-label-ok oi013
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十列（OI-20261208-007／013：第七類停認"
     "在飛背景 shell、洩漏圍籬認 park 排程）："
     "新鎖檔 test_sessionctl_idlework_shells +224，"
     "加本檔自身漂移 +11，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203857, 203980, +123,  # round-label-ok oi005
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十一列（OI-20261208-005 鎖死者接管）："
     "`test_autopilot_merge.py` +114，"
     "加本檔自身漂移 +9，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 203980, 204192, +212,  # round-label-ok oi016
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十二列（OI-20261208-017 套件越界鎖）："
     "新增 `test_tools_lib_package_import_boundary.py` +202，"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204192, 204220, +28,  # round-label-ok oi014
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十三列（OI-20261208-014 測試隔離）："
     "`test_context_budget_guard.py` +19，"
     "加本檔自身漂移 +9，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204220, 204345, +125,  # round-label-ok oi019
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十四列（OI-20261208-019：autopilot merge 紅燈保全失敗明細）："
     "新增 test_autopilot_merge_failure_evidence +115，"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204345, 204351, +6,  # round-label-ok oi018
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十五列（OI-20261208-018：解除 wastecensus 越界）："
     "套件越界鎖 _BASELINE 刪 3 行存量列（test_tools_lib_package_import_boundary −3），"
     "加本檔自身漂移 +9，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204351, 204424, +73,  # round-label-ok oi024
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十六列（OI-20261208-024：waste_census 空母體）："
     "新測試檔 test_waste_census_cuts_empty +63，"
     "加本檔自身漂移 +10，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204424, 204464, +40,  # round-label-ok oi026
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十七列（OI-20261208-026：重釘草稿印的 "
     "_REPIN_LOG_FROZEN_PREFIX_LEN 在新列已貼或乾淨 HEAD 時不再多算一列）："
     "本檔 repin_prefix_len_after_append 與回歸鎖自身漂移（見下方逐檔清單），"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204464, 204511, +47,  # round-label-ok oi027
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十八列（OI-20261208-027：CI 才現形的三個測試平台假設）："
     "假家目錄路徑上限依平台取值並改放短暫存根、realverify 組態測試不依賴真 .venv、"
     "worktree remove 守衛非 Windows 放行斷言，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204511, 204561, +50,  # round-label-ok oi033
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百三十九列"
     "（OI-20261208-027／028／033：CI 三紅與舊視窗關閉修復）："
     "sessionctl 測試檔 ackevents 與 oldwin 各自新增回歸斷言、selfimproving backtest 測試微調，"
     "加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "證據＝docs/06_quality/CrossPlatform_R218_TestHygiene_Evidence.md。"),
    ("R214", 204561, 207179, +2618,  # round-label-ok ciclose
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十列（OI-20261209-005：推送後 CI 紅閉環 "
     "REQ-AP-CI-02～09 收尾單人窗口，五個工作包 CIW／OIR／ENV／AP／LNX 合併）："
     "ciwait 新鎖檔與夾具重放、OIR ci 子型、childenv 白名單、cifail 交接、Linux 腿、"
     "pre-push advisory 的驗收測試（TCS-Autopilot §9.1 AT 全集），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "契約＝docs/03_testing/contracts/TCS-Autopilot-20261125.md §9。"),
    ("R214", 207179, 207199, +20,  # round-label-ok cirepair
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十一列（OI-20261209-005：CI 紅閉環合入前修復，"
     "RealLinuxLegE2ETest 移往 RV-AP-CI06、取證分離基線、測試環境隔離），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行；"
     "契約＝docs/03_testing/contracts/TCS-Autopilot-20261125.md §9.8。"),
    ("R214", 207199, 207221, +22,  # round-label-ok quotaseam
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十二列（OI-20261209-005：switchplan 邊界測試"
     "以額度縫注入低水位，不再依賴執行當下的真實額度；真實額度在 PARK 帶時曾讓合入基線"
     "與候選同紅），加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 "
     "R214 標記行；受測＝tools/lib/sessionctl/controlfacts.py 的 S 縫。"),
    ("R214", 207221, 207237, +16,  # round-label-ok rosterfence
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十三列（OI-20261209-005：額度圍籬測試隔離真名冊"
     "在飛數；主控有背景代理在飛時曾把圍籬內判決推成 NODISPATCH 而擋推送），"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R145_Scan_Findings.md 尾端 "
     "R214 標記行；受測＝tools/lib/sessionctl/ruling_io.py 的 _file_live。"),
    ("R214", 207237, 207545, +308,  # round-label-ok wave1
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十四列（OI-20261208-029／OI-20261209-012／014："
     "暫存根導向、交接積壓指路句、watch 子代理上下文門檻），加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 207545, 207627, +82,  # round-label-ok oldwinnotif
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十五列（OI-20261209-022：舊窗與名冊認得 user 型完成"
     "通知，已結束背景 shell 不再擋舊視窗關閉），加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 207627, 207642, +15,  # round-label-ok oldwinqa
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十六列（OI-20261209-022 QA 獨立審查 F2："
     "完成通知 text 區塊列與前導空白兩個邊界），加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 207642, 207690, +48,  # round-label-ok acktestfence
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十七列（OI-20261209-023：呼叫 handoff.ack 的測試"
     "隔離 oldwin.on_ack 與痕跡目錄＋回歸鎖），加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 207690, 208141, +451,  # round-label-ok integ3
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十八列（OI-20261209-011／013、OI-20261210-002："
     "三支收尾分支合併後單次重釘：OIR 延後判準、venv 啟動器孫行程鎖、E2E 批 1 載具修復），"
     "加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 208141, 208190, +49,  # round-label-ok e2ererun
     "[非淨減法輪][回歸鎖軌已滿軌上限，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE "
     "的R214 名冊列承接] 同標籤第一百四十九列（OI-20261210-002 續：合入後重跑 11 案分診"
     "載具修復，E2E 載具對齊備援寬限與失敗鏈），加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md 與 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 208190, 208329, +139,  # round-label-ok obsarchive
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十列（OI-20261210-008：console_obs 1464→1590）加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 208329, 208897, +568,  # round-label-ok sysfileguard
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十一列（OI-20261210-011：系統檔保護守衛新測試檔 test_system_file_guard.py "
     "559 行）加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 208897, 209244, +347,  # round-label-ok cidetectgap
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十二列（OI-20261210-019：cimap 新測試檔 263 行＋pre-push +80／parity -5）"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209244, 209260, +16,  # round-label-ok cidetectgapfix
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十三列（OI-20261210-019 合入修：oi017 夾具 stub legs +4、裸 python 註冊 +4）"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209260, 209370, +110,  # round-label-ok leansubagent
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十四列（OI-20261210-001／003：精簡開場專職子代理靜態鎖 +58、主線 autopilot "
     "smoke 腿修復的 cimap 測試 +43）加本檔自身漂移，逐檔清單見 "
     "CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209370, 209674, +304,  # round-label-ok ci2bcontainer
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十五列（WP-PD-3 容器腿：test_autopilot_merge.py 1468→1764 的容器腿"
     "新測試）加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209674, 209687, +13,  # round-label-ok ci2brepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十六列（WP-PD-3 容器腿合入修：裸 python 登記 +4、docker 掛載字面豁免 +1）"
     "加本檔自身漂移 +8，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209687, 209796, +109,  # round-label-ok p2thetarepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十七列（期 E P2＋θ：RV-WP03／04／05／46 外層案例登記，"
     "tools/lib/realverify 覆蓋鎖 test_realverify_prd_coverage.py 569→669）"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209796, 209823, +27,  # round-label-ok watchoverrunstart
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十八列（OI-20261216-008 watch 假 overrun：test_sessionctl_roster.py 980→999）"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209823, 209886, +63,  # round-label-ok rv71repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百五十九列（OI-20261207-009 RV-WP71 證據保全：test_realverify_wp71_s4u.py "
     "318→373）加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209886, 209908, +22,  # round-label-ok rv4756repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十列（OI-20261216-009 鄰案 RV-WP47／56：test_realverify_se_leases.py "
     "605→619）加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209908, 209975, +67,  # round-label-ok rv5372repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十一列（OI-20261216-009／OI-20261207-004 RV-WP72 租約／RV-WP53 先觸發："
     "test_realverify_lib.py 985→998、test_sessionctl_oldwin.py 1303→1348）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 209975, 210052, +77,  # round-label-ok rv47cellrepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十二列（OI-20261216-009 鄰案 RV-WP47 窗格對齊與 window_cap 窗錨定："
     "test_openitems_drive.py 1486→1507、test_realverify_lib.py 998→1045）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210052, 210108, +56,  # round-label-ok lt010repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十三列（OI-20261216-010 容器腿紅尾段落檔："
     "test_autopilot_merge_failure_evidence.py 161→208）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210108, 210129, +21,  # round-label-ok wp71s4urepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十四列（OI-20261207-009 RV-WP71 S4U 錯開補量節流："
     "test_realverify_wp71_s4u.py 373→385）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210129, 210183, +54,  # round-label-ok ciwaitcaprepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十四列（OI-20261216-003 ci_wait 容量 annotation 解釋 run 級 failure："
     "test_ciwait_capacity.py 350→395）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210183, 210733, +550,  # round-label-ok helmlandrepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十五列（OI-20261215-002／OI-20261217-001／OI-20261217-002 三支整合："
     "test_openitems_helm.py 新檔 +414、test_autopilot_merge.py 1765→1853、"
     "test_realverify_prd_coverage.py 669→702）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210733, 210794, +61,  # round-label-ok qwb1repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十六列（OI-20261217-003 TCS-QuotaWall qw-b1 首棒 RV-QW01："
     "test_realverify_lib.py 1045→1088、test_sessionctl_qv.py 1692→1700）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210794, 210804, +10,  # round-label-ok qwb2repin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十七列（OI-20261217-003 TCS-QuotaWall qw-b2 第二棒："
     "test_sessionctl_qv.py 1700→1701）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210804, 210928, +124,  # round-label-ok cihealrepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百六十九列（OI-20261217-016 已修復紅 CI 重跑轉綠 ci-heal："
     "test_ciwait_capacity.py 395→509、test_ci_wait.py 841→842）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 210928, 211749, +821,  # round-label-ok ctrepin
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十列（OI-20261217-017 上下文線改成本判準 CT-1／CT-2，"
     "併 OI-20261217-003 kw_wake 修正：新增 test_ctxthreshold_coeff／resume／watch 三檔"
     "與 sessionctl 測試舊值鎖改新值）"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 211749, 211790, +41,  # round-label-ok cirepin171
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十一列（OI-20261217-016 ci-arch：test_autopilot_push.py 672→708、"
     "test_smoke_ci_sync.py 1699→1695）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 211790, 212392, +602,  # round-label-ok ct3repin172
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十二列（OI-20261217-017 CT-0／CT-3：新增 test_ctxthreshold_census.py 506、"
     "test_ctxthreshold_agentdoc.py 81，test_waste_census_keep.py 404→405、"
     "test_waste_census_snapshot_v2.py 380→381；_oi_ci_fake.py 的 +7 是基準過時、"
     "本列未再動它）加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212392, 212415, +23,  # round-label-ok ct3repin173
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十三列（OI-20261217-017：E501 折行與 agentdoc 改 import 命名空間，"
     "test_ctxthreshold_census.py 506→517、test_ctxthreshold_agentdoc.py 81→83）"
     "本檔 10868→10878，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212415, 212456, +41,  # round-label-ok ct5repin174
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十四列（OI-20261217-017 CT-5 QA 退件修復：額度趨勢判讀 AT，"
     "test_ctxthreshold_census.py 517→548）"
     "本檔 10878→10888，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212456, 212527, +71,  # round-label-ok ci029repin175
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十五列（OI-20261217-029 P0：分片彙總剖面鍵取自分片紀錄平台，"
     "test_suite_shard.py 877→938）"
     "本檔 10888→10898，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212527, 212834, +307,  # round-label-ok ci029repin176
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十六列（OI-20261217-029：容量紅退避重跑、main 紅哨 ci_red，"
     "test_ciwait_capacity.py 509→739、test_ctxthreshold_watch.py 290→301、"
     "test_sessionctl_watch.py 990→1045）"
     "本檔 10898→10909，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212834, 212982, +148,  # round-label-ok int1repin177
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十七列（OI-20261217-025 有活 watch 單一判準 "
     "test_sessionctl_supervise.py 324→431；"
     "OI-20261217-026／027 test_context_budget_guard.py 16264→16275、"
     "test_openitems_run_died.py 464→472、test_sessionctl_oldwin.py 1348→1358）"
     "本檔 10909→10921，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 212982, 213026, +44,  # round-label-ok int1repin178
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十八列（OI-20261217-026 舊窗關閉重試排程 leak_fence 放行 "
     "test_context_budget_guard.py 16275→16311）"
     "本檔 10921→10929，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 213026, 213817, +791,  # round-label-ok oi031repin179
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百七十九列（OI-20261217-031／20261218-001 紅燈防範完整架構："
     "test_ciwait_redaudit.py 新檔 541、test_autopilot_cipreflight.py 新檔 155、"
     "test_gha_action_versions.py 676→723、test_openitems_drive.py 1507→1531、"
     "OI-20261218-012 test_sched_isolation.py 495→504）"
     "本檔 10929→10944，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 213817, 213862, +45,  # round-label-ok oi015repin180
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十列（OI-20261218-015 舊窗 status=shell 殘留判不閒置根因修復："
     "test_sessionctl_oldwin.py 1358→1395）"
     "本檔 10944→10952，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 213862, 215074, +1212,  # round-label-ok oi001repin181
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十一列（OI-20261218-005／018、OI-20261209-011、OI-20261223-001 整合："
     "紅燈守護上雲、週額度保留段、交棒連續性的回歸鎖——test_ciwait_cloudguard.py、"
     "test_quota_reserve／sessionctl_sentinel_relay／quota_limit_wall_forms 新檔，"
     "test_sessionctl_oldwin.py 1395→1458 等）"
     "本檔 10952→10968，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 215074, 215723, +649,  # round-label-ok oi003repin182
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十二列（OI-20261217-003、OI-20261218-002／013 整合收尾：有界等待鎖 "
     "test_bounded_wait_lock.py＋_bounded_wait.py、洩漏圍籬歸屬 test_lease_owned_jobs.py、"
     "舊窗／哨兵接力回歸鎖 test_sessionctl_oldwin.py 1458→1496 等）"
     "本檔 10968→10980，"
     "加本檔自身漂移，逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 215723, 216030, +307,  # round-label-ok oi016repin183
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十三列（OI-20261223-016／017／018 第二批整合收尾：哨兵接手開窗、"
     "燒速拆兩量、收窗與真機前置的回歸鎖）"
     "與 park 面 long 案例下界，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 216030, 216119, +89,  # round-label-ok oi016repin184
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十四列（OI-20261223-016 第二批整合最後收尾：舵手 E2E 登記、"
     "CI run 清單完整性判決與哨兵接力只認最新接班者的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 216119, 216479, +360,  # round-label-ok oi021repin185
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十五列（OI-20261223-021、OI-20261209-006 第三批整合收尾：部分清單不得判綠、"
     "裸名撞入口檔、紅燈守護事件驅動的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 216479, 216953, +474,  # round-label-ok oi003repin186
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十六列（OI-20261217-003、OI-20261121-003 第四批整合收尾：副作用案例判準、"
     "查詢失敗不得當成沒有、額度牆案例判準與續接時限的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 216953, 217466, +513,  # round-label-ok oi003repin187
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "同標籤第一百八十七列（OI-20261121-003、OI-20261208-018、OI-20261223-014 第五批整合收尾："
     "證據時效、套件邊界歸零、workprogress 案例判準與排程查詢失敗的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 217466, 218141, +675,  # round-label-ok oi029repin188
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百八十八列（OI-20261208-029、OI-20261217-017、OI-20261224-001、OI-20261223-023 第六批："
     "暫存落點與回收、等待閘、PATH 判準、檢查點量測、回填提交的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 218141, 221045, +2904,  # round-label-ok oi006repin189
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百八十九列（OI-20261209-006 CI 非綠看板整合：各模組與主控裁決的回歸鎖，"
     "刪除舊紅燈處置鎖檔），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 221045, 221710, +665,  # round-label-ok boardb2repin190
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十列（OI-20261224-007、OI-20261209-006 CI 看板上線後修兩輪、"
     "Linux 腿逾時修成因的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 221710, 222317, +607,  # round-label-ok deliveryrepin191
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十一列（OI-20261209-006、OI-20261224-014 合入快檢與外部紅逐支重跑、"
     "提前重置標記、effort 參數的回歸鎖），加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 222317, 222424, +107,  # round-label-ok boardselfrepin192
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十二列（OI-20261209-006、OI-20261225-004）："
     "看板自己的守護與接力不蓋掉、不擠掉真 CI的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 222424, 225703, +3279,  # round-label-ok redgaterepin193
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十三列（OI-20261209-006、OI-20261224-013）："
     "非綠守衛（每筆非綠都要有附證據的理由，否則擋合入、推送、收工）的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 225703, 229591, +3888,  # round-label-ok samesystemrepin194
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十四列（OI-20261209-006、OI-20261218-001、OI-20261224-006、OI-20261225-002）："
     "守衛證據只認同一種作業系統、備援不多開視窗、哨兵提早醒有上限的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 229591, 230087, +496,  # round-label-ok followuprepin195
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十五列（OI-20261209-006、OI-20261225-009、OI-20261225-027）："
     "容器紅重跑再擋、估算補寫法、試跑紅只放行自己、交接不重複開項的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 230087, 230373, +286,  # round-label-ok followuprepin196
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十六列（OI-20261226-003、OI-20261226-005、OI-20261226-006）："
     "守護搶寫不判紅、沒程式可修的自己結案、判定認搬家、成本測試數行數的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 230373, 231117, +744,  # round-label-ok batchfiverepin197
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十七列（OI-20261226-007、OI-20261226-012、OI-20261226-013、"
     "OI-20261226-016）："
     "卡死排隊不擋守護、牆鐘上限改數外呼、孤兒依逐字稿判死活、"
     "漏關運轉補關、改名的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 231117, 231151, +34,  # round-label-ok batchsevenrepin198
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十八列（OI-20261223-022、OI-20261226-017）："
     "git 說明頁不開瀏覽器、舊測試目錄回收、夜間測試換機器的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 231151, 231759, +608,  # round-label-ok batcheightrepin199
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第一百九十九列（OI-20261226-018、OI-20261226-019）："
     "連樹砍驗身分與掃描鎖、主控意外消失接回的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 231759, 231799, +40,  # round-label-ok sigreprepin200
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第二百列（OI-20261226-021）："
     "全 repo 搜尋改用固定字串的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 231799, 235354, +3555,  # round-label-ok quietguardrepin201
     "[非淨減法輪][回歸鎖軌已滿，全額歸主軌，由 _REPIN_APPROVED_ROUND_OVERAGE 的R214 名冊列承接] "
     "第二百零一列（OI-20261229-003、OI-20261230-001、OI-20261209-006）："
     "沒有主 Agent 在不起 claude、CI 守護安靜設計、"
     "停工接續與看板修正的回歸鎖，加本檔自身漂移，"
     "逐檔清單見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
)



#: 生效輪次 81：**刻意不追溯到 R80 自己**（現存每一列都落在款(7) 凍結前綴內，回頭改會先撞
#: append-only 指紋）。WHY 全文（R80 包 C／+1528 承認）搬至 CrossPlatform_R97_Scan_Findings.md
#: 〈_NET_DELTA_ACCOUNTING_SINCE WHY〉節；史料原家＝AutoSDD_improving_104.md §1 Q2。
_NET_DELTA_ACCOUNTING_SINCE = 81

#: R84 ARCH-01：重釘的「代價」機制。形狀選擇＝(b) 每輪淨額上限＋方向鎖（非 (a) 配對制——
#: 配對制會讓本輪合法的重釘做不到，ARCH-02 已判過這種紅了沒出路的鎖會被關掉）。
#: 兩常數只准下修：`_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS = 2`＝連兩輪上升、第三輪必須 ≤0；
#: `SINCE` 只准調小（生效點更早＝更嚴）。R85 起加上分段上限表（下方），解的是「下修不追溯」
#: 與 append-only 指紋互斥的結構性死結。設計取捨全文、(a)(b) 兩案評估、R84 F3/B-1 起算錨
#: 注入實測，搬至 CrossPlatform_R97_Scan_Findings.md〈R84 ARCH-01 代價機制 WHY〉節。
_REPIN_NET_CAP_SCHEDULE: tuple[tuple[int, int], ...] = (
    # 逐列兌現沿革（R84～R184 各列的理由與判例）已於 R185 淨減法搬遷原文搬至 round-label-ok
    # Guard_Line_History.md〈R185 淨減法搬遷〉節；本表只留數字，值一字未動。 round-label-ok
    # 步伐自 R131 起維持 1（整數下限）；到期義務見下方 `_REPIN_NET_CAP_DUE_*`。 round-label-ok
    (84, 5400), (85, 3200), (87, 2600), (89, 2000), (91, 1600), (93, 1300), (95, 1100),
    (97, 950), (99, 850), (101, 750), (103, 700), (105, 660), (107, 630), (109, 610),
    (111, 595), (113, 585), (115, 577), (117, 570), (119, 564), (122, 559), (126, 555),
    (129, 552), (131, 550), (133, 549), (135, 548), (137, 547), (139, 546), (141, 545),
    (143, 544), (145, 543), (147, 542), (149, 541), (151, 540), (153, 539), (155, 538),
    (157, 537), (159, 536), (163, 535), (165, 534), (167, 533), (169, 532), (171, 531),
    (173, 530), (175, 529), (177, 528), (180, 527), (182, 526), (184, 525), (186, 524),
    (188, 523), (190, 522), (192, 521), (194, 520), (196, 519), (208, 518),
    (210, 517), (212, 516), (214, 515),
)
#: 生效點＝首列輪號、現行上限＝末列上限，**皆由表導出不另立常數**（R73 判例：一份知識一個家）。
_REPIN_ROUND_CAP_SINCE = _REPIN_NET_CAP_SCHEDULE[0][0]
_REPIN_ROUND_NET_CAP = _REPIN_NET_CAP_SCHEDULE[-1][1]
_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS = 2
_FROZEN_REPIN_NET_CAP_SCHEDULE = ((84, 5400), (85, 3200), (87, 2600))
_FROZEN_REPIN_ROUND_CAP_SINCE = 84
_FROZEN_REPIN_ROUND_NET_CAP = 2600
_FROZEN_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS = 2

#: 🔴 DEF-200-208：四方複審核准的**一次性**單輪 cap／連續上升例外登記表——名冊不是開關：
#: 只赦免「指名輪號＋精確淨額」逐字對上的那一個真實事件，未列名輪次（含未來任何一輪、
#: 含合成語料撞同輪號）原判準不受影響；門檻本體與判準邏輯一個字未動。立案三事實、裁決
#: 理由與「為何 key 綁精確淨額」全文搬至 CrossPlatform_Guard_Line_History.md
#: 〈DEF-200-208 一次性例外名冊 WHY〉節（本檔不複寫）。
_REPIN_APPROVED_ROUND_OVERAGE: dict[str, tuple[int, str]] = {
    "R101": (1332, (
        "四方複審核准 DEF-200-208 一次性例外：本輪同時①兌現 _REPIN_NET_CAP_DUE_ROUND "
        "到期義務（cap 850→750）②收斂既有鎖檔跨多輪陳舊逐檔漂移（ADR-XPLAT-013 落地後首次 "
        "被 --print-guard-lines 覆核揪出，此前歷輪重釘皆未處理過）③本檔自身修復 "
        "pricing_exemption_problems() provenance 判準與本例外機制自身的編修，真實淨額 "
        "+1332 因此遠超任何單輪上限，且緊接 R99／R100 兩輪連續上升之後。裁決：一次性收斂"
        "優於放寬門檻本體或讓漂移繼續累積，故核准本輪不計入款(10)(11)；net_cap_for_round() "
        "與 _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏輯與門檻數字本輪一個字未動，"
        "本表只涵蓋 R101 這一個精確淨額，往後任何一輪（含日後再標成 R101 的合成語料）"
        "的違規照樣原判準阻擋。"
    )),
    "R129": (1342, (  # round-label-ok：主控核准的一次性例外，非帳本追蹤輪號
        "主控（掌舵者本 session 明令『完成任務、設計嚴密測試、不放行』）核准本輪一次性例外："
        "喚醒鏈零浪費（INV1~5／FIX1~4）＋T-f4b 洩漏止血四個包新增 +1300 行回歸鎖測試，"
        "經 2 輪獨立對抗複審（bypass 鏡＋Windows/測試嚴密度鏡）全數修訖、全套絆線 3990 測試 "
        "REAL_PLIST_WRITE=0 實證止血、主控零信任逐項重跑驗過。一次性收斂優於讓漂移累積；"
        "net_cap_for_round() 與 _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏輯與門檻數字本輪"
        "一個字未動，本表只涵蓋 R129 這一個精確淨額，往後任何一輪照原判準阻擋。round-label-ok"
    )),
    "R145": (356, (  # round-label-ok：四方記帳複審核准的一次性例外，非帳本追蹤輪號
        "四方記帳複審核准（Architect 指名本出口；SA／SD／QA 對帳 APPROVE）DEF-200-275 第六輪一"
        "次性例外，理由誠實寫明：本筆熄滅的是款(11)[只升不降]（R143／R144／R145 連續三輪功能軌"
        "淨額為正）——功能軌 +356 ＝ 兩支新判準能力鎖檔 test_root_guard_known_model_r145.py（215"
        "，D21 根層 known_model 查表收斂，補 SD-09）與 test_sentinel_tick_e2e_r145.py（141，D23"
        " 哨兵端到端覆蓋補強），Dev-Trim 已搬 87 行史料仍無法歸零；刪／合併等量舊鎖檔需收尾單人"
        "窗口另開淨減法輪。net_cap_for_round() 與 _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏"
        "輯與門檻數字本輪一個字未動，本表只涵蓋本輪這一個精確功能軌淨額，往後任何一輪照原判準阻"
        "擋。紀錄見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md §3.1。"
    )),
    "R171": (372, (  # round-label-ok：掌舵者核准的一次性例外，非帳本追蹤輪號
        "掌舵者（2026-09-25，系列收斂後四方重驗）核准本輪一次性例外：本筆熄滅的是款(11)"
        "[只升不降]（R169／R170 主軌淨額已連續兩輪為正，本輪為第三輪）——主軌淨額全數為四方複"
        "審要求的結案回歸鎖與自證測試＋測速修補（已扣除回歸鎖軌部分申報 309），未刪任何既有測"
        "試以保鑑別力，同輪亦無等量舊鎖檔可供合併抵銷。net_cap_for_round() 與 "
        "_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏輯與門檻數字本輪一個字未動，本表只涵蓋"
        "本輪這一個精確主軌淨額，往後任何一輪照原判準阻擋。紀錄見 "
        "CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈系列收斂後四方重驗〉與 "
        "docs/06_quality/CrossPlatform_R145_Scan_Findings.md〈附記（R171）〉。"
    )),
    "R213": (11465, (  # round-label-ok：主控依預先核准範圍裁定的一次性例外，非帳本追蹤輪號
        "主控依掌舵者預先核准的 P0 實作範圍（TCS Stage-2 已凍結，digest 6c4e28ed…，QA 預審"
        "二審 PASS）裁定本輪走一次性例外：本筆熄滅的是款(10)[超出每輪上限]與款(11)"
        "[只升不降]（R211／R212 主軌淨額已連續兩輪為正，本輪為第三輪）——主軌淨額全數為 "
        "SelfImproving P0 驗收測試新鎖檔 test_selfimproving_check.py（TCS 的 AT 全集，回歸鎖"
        "性質；同標籤回歸鎖軌已補申報至軌上限）加本檔自身重釘漂移，本輪未做等量淨減法"
        "搬遷。SCG-4 一審修復（F-03～F-05、F-07）再 +102，精確淨額隨之由 2216 改為 2318；"
        "同標籤第五列（SelfImproving P1 實作收尾：TCS Stage-2 digest d7555681…、"
        "QA 預審 PASS、headless hooks-ON Developer 交卷後主控親驗）再 +7670，"
        "精確淨額改為 9988；同標籤第六列（SCG-4 一審修復棒：DEF 三筆碼修＋新 AT 測試）"
        "再 +720，精確淨額改為 10708；同標籤第七列（SCG-4 二審修復棒二：556／557 殘留碼修＋新 AT "
        "測試）再 +482，精確淨額改為 11190；同標籤第八列（SCG-4 三審修復棒三：556 殘留＋R43 "
        "host 判準＋新 AT 測試）再 +178，精確淨額改為 11368；同標籤第九列（SCG-4 四審修復棒四："
        "556 殘留 request 段 ValueError＋新 AT 測試）再 +97，精確淨額改為 11465。"
        "net_cap_for_round() 與 _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏輯與門檻"
        "數字本輪一個字未動，本表只涵蓋本輪這一個精確主軌淨額，往後任何一輪照原判準阻擋。"
        "紀錄見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md 尾端 R213 標記行。"
    )),
    "R214": (106842, (  # round-label-ok：主控依凍結常態規則裁定的一次性例外，非帳本追蹤輪號
        "主控依掌舵者授權（凍結常態規則 2026-10-20，sid d6dfce97-92bd-4d34-b7d3-73cf5feaa23d "
        "line 13；P2 TCS 已凍結，digest c2617409…，QA 三審 PASS）裁定本輪走一次性例外："
        "本筆熄滅的是款(10)[超出每輪上限]——主軌淨額全數為哨兵雙駕駛（DEF-200-564／565）"
        "回歸鎖的軌外餘額與 P2 驗收測試新鎖檔（TCS 的 AT 全集，回歸鎖性質；同標籤回歸鎖軌"
        "已申報至軌上限）加本檔自身重釘漂移，本輪未做等量淨減法搬遷；同標籤第四列"
        "（收尾單人窗口：ruff／E501 存量行修、名冊列與上限上修）再 +24，精確淨額 8319；同標籤"
        "第五列（修復棒一：AT-240-2-E-3 CLI 抽樣與 OBS-SI-261 測試）再 +110，精確淨額 8429；"
        "同標籤第六列（一審修復棒二：D-01～D-10、verify --json）再 +371，精確淨額 8800；"
        "第七列（push 後收斂：執行緒競態子案改 ThreadPoolExecutor）再 +8，精確淨額為 8808；"
        "同標籤第八列（SelfImproving P3 實作＋SCG-4 修復棒：TCS Stage-2 digest "
        "f7150d4a…、六支新鎖檔與 R134 同步站點）再 +3793，"
        "精確淨額為 12601；"
        "同標籤第九列（SelfImproving 收尾：完備性稽核 G-06 回歸鎖與 R77 sdk 標記、"
        "附件區塊清單情境，P2 TCS 勘誤三）再 +62，"
        "精確淨額為 12663；"
        "同標籤第十列（掌舵者 2026-10-26 T1 問題三／五：SessionStart 代跑 si status 簡報鎖、"
        "Git creationflags 鎖、OBS-206／208 回歸鎖）再 +221，"
        "精確淨額為 12884；"
        "同標籤第十一列（議題中心階段一＋二 2026-10-27：test_selfimproving_issues.py、"
        "issuemap.py 兩支新檔＋同步鎖與 SCG-4 修復棒補斷言）再 +2336，"
        "精確淨額為 15220；"
        "同標籤第十二列（帳本改 DB P0 收尾單人窗口 2026-10-31：新測試檔 "
        "test_selfimproving_ledgerdb_p0.py 入基準表＋本檔自身漂移）再 +563，"
        "精確淨額為 15783；"
        "同標籤第十三列（無人續跑扇出被 harness 停掉 2026-10-31：DEF-200-574／575 回歸鎖，"
        "test_context_budget_guard、test_run_root_unittests 等四檔＋本檔自身漂移）再 +197，"
        "精確淨額為 15980；"
        "同標籤第十四列（收尾常態規則的機械物 2026-11-01：新 Stop 守衛 check_pending_handoff.py"
        "的鎖檔 test_check_pending_handoff.py 入基準表、liveness 登記基準一格＋本檔自身漂移）"
        "再 +228，精確淨額為 16208；"
        "同標籤第十五列（SelfImproving P4 自動演化排程實作收尾 2026-11-09：新鎖檔入基準表、"
        "SI 同步站點、安裝器三層鎖逐任務＋本檔自身漂移）再 +3541，精確淨額為 19749；"
        "同標籤第十六列（P4 收尾全套實跑的鎖修法 2026-11-09，TCS-P4 D-IMP-7：夾具 STUB 常數、"
        "AT-436-4-2 逐旗標、逐行判定、裸 python 名冊、AC 釘選、B-1 夾具反向＋本檔自身漂移）再 +50，"
        "精確淨額為 19799；同標籤第十七列（P4 OS 任務真機首跳的修法 2026-11-09，TCS-P4 D-IMP-9："
        "入口路徑序、M 類判準、載具 UTF-8、新裝任務判讀四組回歸測試＋本檔自身漂移）再 +67，"
        "精確淨額為 19866；同標籤第十八列（議題中心效能 AT 改量子行程 CPU 秒數 2026-11-09，"
        "TCS-IssueCenter 勘誤五＋本檔自身漂移）再 +20，精確淨額為 19886；同標籤第十九列（P5"
        " 四問審視實作 2026-11-10，TCS-P5：新鎖檔入基準表、SI 測試檔同步站點漂移"
        "＋本檔自身漂移）再 +1446，精確淨額為 21332；同標籤第二十列（P4 真機缺陷"
        " D-IMP-11 的回歸測試＋本檔自身漂移）再 +63，精確淨額為 21395；"
        "同標籤第二十一列（RUN-SI-006 研究來源副本 D-IMP-12"
        "＋AT-445-1-1 常駐不變式）再 +66，精確淨額為 21461；"
        "同標籤第二十二列（P6 研究來源單一化與歷史缺陷反事實回測，TCS-P6：新增四支測試檔"
        "與夾具入基準表、SI 測試檔同步漂移＋本檔自身漂移）再 +2084，精確淨額為 23545；"
        "同標籤第二十三列（SCG-4 一審 P2 修正）再 +43，精確淨額為 23588；"
        "同標籤第二十四列（推送閘門 ruff 修正）再 +22，精確淨額為 23610；"
        "同標籤第二十五列（OBS-SI-383／382 修正）再 +25，精確淨額為 23635；"
        "同標籤第二十六列（OBS-SI-384 修正）再 +62，精確淨額為 23697；"
        "同標籤第二十七列（SelfImproving P7 核准流程 UI 化第一波：新增四支測試檔與夾具入"
        "基準表、SI 測試檔同步漂移＋本檔自身漂移）再 +4161，精確淨額為 27858；"
        "同標籤第二十八列（P7 資安審查修復收尾：補齊新 AT 與同步站點）再 +961，"
        "精確淨額為 28819；同標籤第二十九列（P7 資安複審與 SCG-4 修復收尾：新 AT、突變"
        "判別測試與夾具綁定事件雜湊）再 +1036，精確淨額為 29855；同標籤第三十列（P7 勘誤 "
        "E-48～E-52 對號：git 設定三類鍵與正負控）再 +123，精確淨額為 29978；"
        "同標籤第三十一列（P7 安全複審 R3 修復，勘誤 E-53～E-62）再 +474，精確淨額為 30452；"
        "同標籤第三十二列（P7 收斂輪，勘誤 E-65～E-71）再 +258，精確淨額為 30710；"
        "同標籤第三十三列（sessionctl 第一段與第一波推送守門跨平台修復）再 +699，精確淨額為 31409；"
        "同標籤第三十四列（CI 根因修復與獨立 QA 缺口補測）再 +81，精確淨額為 31490；"
        "同標籤第三十五列（sessionctl 第二段）再 +2237，精確淨額為 33727；"
        "同標籤第三十六列（ciwait 等待工具與鐵律六判準⑤，DEF-200-586）再 +317，"
        "精確淨額為 34044；同標籤第三十七列（Token 浪費：續棒冷熱閘、收斂閘、快層先行、"
        "浪費帳探針）再 +1178，精確淨額為 35222；同標籤第三十八列（額度配速：窗內配速床、"
        "趕工戳記）再 +1122，精確淨額為 36344；同標籤第三十九列（獨立 QA 存活突變補測）"
        "再 +48，精確淨額為 36392；同標籤第四十列（額度閘三缺陷修復回歸鎖）"
        "再 +365，精確淨額為 36757；同標籤第四十一列（tools/tests 跨機分片回歸鎖）"
        "再 +838，精確淨額為 37595；同標籤第四十二列（DEF-AC-041 的測試）"
        "再 +42，精確淨額為 37637；同標籤第四十三列（額度自願停工續航 park 回歸鎖）"
        "再 +1211，精確淨額為 38848；同標籤第四十四列（背景子代理監督／封存／轉送／"
        "半路停工回歸鎖）再 +1841，精確淨額為 40689；第四十五列（watch 測試）+15＝40704；"
        "第四十六列（E-TS-1）+27＝40731；第四十七列 +20＝40751；第四十八列 +16＝40767。"
        "第四十九列（DEF-200-609）+65＝40832。"
        "第五十列（DEF-200-610）+10＝40842。"
        "第五十一列（換 session 依快取成本）+1523＝42365。"
        "第五十二列（park 到點選路與量測端，DEF-200-616）+631＝42996。"
        "第五十三列（自續跑不算交棒，DEF-200-617／618）+172＝43168。"
        "第五十四列（複審 P3 三條收尾，DEF-200-619～621）+180＝43348。"
        "第五十五列（監督／保溫的正常結果不得呈現成錯誤，DEF-200-622／623）+74＝43422。"
        "第五十六列（R217 工作推進軸期 A 收尾）+4348＝47770。"
        "第六十一列（DEF-200-645 沙箱居所圍籬防回歸）+28＝58810。"
        "第六十二列（W11b 短窗判準抽出與 FIX5 跨平台測試修正）+106＝58916。"
        "第六十三列（W20-FIX6 skip 天花板與 handoff spawn 決定性）+45＝58961。"
        "第六十四列（r218w6）+660＝59621。"
        "第六十五列（r218close2）+141＝59762。"
        "第六十六列（r218w5）+1040＝60802。"
        "第六十七列（r218w5fix）+56＝60858。"
        "第六十八列（r218hyg1）+242＝61100。"
        "第六十九列（r218d649）+79＝61179。"
        "第七十列（r218flk1）+64＝61243。"
        "第七十一列（r218close3）+44＝61287。"
        "第七十二列（r218wpqv）+1376＝62663。"
        "第七十三列（r218flk2）+125＝62788。"
        "第七十四列（r218wpac）+334＝63122。"
        "第七十五列（r218flk3）+30＝63152。"
        "第七十六列（r218flk4）+44＝63196。"
        "第七十七列（r218wpci）+239＝63435。"
        "第七十八列（r218flk5）+45＝63480。"
        "第七十九列（r218flk5b）+44＝63524。"
        "第八十列（r218wpsw）+1630＝65154。第八十一列（r218wpsw2）+79＝65233。"
        "第八十二列（r218wpsw3）+28＝65261。"
        "第八十三列（r218wpmg，WP-MERGE 自動駕駛合入管線，主控 sid 4290bf58 依掌舵者 "
        "2026-10-31 授權代決與 2026-11-25 真正自動駕駛指令核准）+1694＝66955。"
        "第八十六列（r218wpmgd，合入管線首戰缺陷 DEF-200-671～676）+204＝67232。"
        "第八十七列（r218flk9，DEF-200-670 watch 額度閂鎖同鍵連發）+63＝67295。"
        "第八十八列（r218flk10，root-infra-ci 分片 DEF-200-677）+84＝67379。"
        "第八十九列（r218wpmge，WP-MERGE-E 合入管線基線空轉修復）+94＝67473。"
        "第九十列（r218wpe1，WP-E1 全功能 E2E 覆蓋率機制，含過長行折行重釘）+602＝68075。"
        "第九十一列（r218oirseal，OIR 判讀接 realverify 帳列封印）+74＝68149。"
        "第九十二列（r218sentgc，DEF-200-681 舊哨兵 GC 存取被拒）+78＝68227。"
        "第九十三列（r218aclowner，DEF-200-681 真寫入驗收案例）+138＝68365。"
        "第九十四列（r218mgleg，DEF-200-684 合入範圍 stdin 漏 repin 提交）+39＝68404。"
        "第九十五列（r218kwfix，DEF-200-682 RV-KW8／RV-W6 案例缺陷修復）+129＝68533。"
        "第九十六列（r218mcpoff，DEF-200-685 連接器賽跑與 DEF-200-687 滿載載具）+144＝68677。"
        "第九十七列（r218wpqm，DEF-200-688 補量名額範圍對齊快取家）+56＝68733。"
        "第九十八列（r218lfmain，leak_fence 豁免讀主工作樹 OI 帳本）+34＝68767。"
        "第九十九列（r218vwipe，DEF-200-702 主 .venv 遭 junction 穿透刪除）+178＝68945。"
        "第一百列（r218wpsupm，WP-SUP-M／AS-0a 浪費帳量測口徑）+239＝69184。"
        "第一百零一列（r218as1，DEF-200-691 AutoSwitch AS-1 決策核心）+555＝69739。"
        "第一百零二列（r218as0b，DEF-200-690 AS-0b 邊界重放與快照 v2）+377＝70116。"
        "第一百零三列（r218supg，DEF-200-690 WP-SUP-G AskUserQuestion 閘）+286＝70402。"
        "第一百零四列（r218as2，DEF-200-691 AutoSwitch AS-2 執行面）+363＝70765。"
        "第一百零五列（r218as3，DEF-200-691 AutoSwitch AS-3／AS-4 交接完整性）+681＝71446。"
        "第一百零六列（r218asfix，AutoSwitch 審查修補）+123＝71569。"
        "第一百零七列（r218qe，Q-E 額度牆測試圍籬）+86＝71655。"
        "第一百零八列（r218landint，兩分支整合 squash 的本檔自身漂移）+12＝71667。"
        "第一百零九列（r218zgbp，零守衛裸 python 站點登記）+21＝71688。"
        "第一百一十二列（r218xplat，AutoSwitch 測試跨平台）+47＝71853。"
        "第一百一十三列（e2eint，E2E 基礎修復整合 P1／P3a／P3b）+667＝72520。"
        "第一百一十四列（e2ep4，P4 無人行程額度取數具名原因）+371＝72891。"
        "第一百一十五列（wp71s4u，RV-WP71 S4U 額度取數真排程載具）+331＝73222。"
        "第一百一十六列（dsealho，DEF-200-703 封存交棒完成閘）+445＝73667。"
        "第一百一十七列（dsealqa，DEF-200-703 QA 修補）+93＝73760。"
        "第一百一十八列（padjunc，交接包第 10 欄懸空 junction 容錯）+23＝73783。"
        "第一百一十九列（iw706，DEF-200-706 第七類停積壓判準）+307＝74090。"
        "第一百二十列（iw706b，DEF-200-706 QA 修補）+88＝74178。"
        "第一百二十一列（oi007，OI-20261207-007 .pyc 殘留清理）+42＝74220。"
        "第一百二十二列（oi010，OI-20261207-010 載具驗存在）+51＝74271。"
        "第一百二十三列（oi011，OI-20261207-011 WAIT_RESET 推回認 watch）+48＝74319。"
        "第一百二十四列（iw706c，DEF-200-706 額度洩入圍籬）+139＝74458。"
        "第一百二十五列（macshard，OI-20261208-015 macOS 分片）+134＝74592。"
        "第一百二十六列（oi001，OI-20261207-001 escalated 重驅動）+73＝74665。"
        "第一百二十七列（oi006，OI-20261207-006 worktree remove 守衛）+79＝74744。"
        "第一百二十八列（oi017，OI-20261207-017 全機單套鎖）+298＝75042。"
        "第一百二十九列（c1wire，DEF-200-706 C1 派工閘接線）+68＝75110。"
        "第一百三十列（oi013，OI-20261208-007／013 第七類停認在飛 shell）+235＝75345。"
        "第一百三十一列（oi005，OI-20261208-005 鎖死者接管）+123＝75468。"
        "第一百三十二列（oi016，OI-20261208-017 套件越界鎖）+212＝75680。"
        "第一百三十三列（oi014，OI-20261208-014 測試隔離）+28＝75708。"
        "第一百三十四列（oi019，OI-20261208-019：autopilot merge 紅燈保全失敗明細）+125＝75833。"
        "第一百三十五列（oi018，OI-20261208-018：解除 wastecensus 越界）+6＝75839。"
        "第一百三十六列（oi024，OI-20261208-024：waste_census 空母體）+73＝75912。"
        "第一百三十七列（oi026，OI-20261208-026 重釘草稿前綴長度）+40＝75952。"
        "第一百三十八列（oi027，OI-20261208-027：CI 才現形的三個測試平台假設）+47＝75999。"
        "第一百三十九列（oi033，OI-20261208-027／028／033：CI 三紅與舊視窗關閉修復）+50＝76049。"
        "第一百四十列（ciclose，OI-20261209-005：推送後 CI 紅閉環收尾）+2618＝78667。"
        "第一百四十一列（cirepair，OI-20261209-005：CI 紅閉環合入前修復）+20＝78687。"
        "第一百四十二列（quotaseam，OI-20261209-005：switchplan 測試額度縫隔離）+22＝78709。"
        "第一百四十三列（rosterfence，OI-20261209-005：額度圍籬測試隔離真名冊）+16＝78725。"
        "第一百四十四列（wave1，OI-20261208-029／OI-20261209-012／014 第一波三包整合）+308＝79033。"
        "第一百四十五列（oldwinnotif，OI-20261209-022：舊窗認得 user 型完成通知）+82＝79115。"
        "第一百四十六列（oldwinqa，OI-20261209-022 QA 邊界測試）+15＝79130。"
        "第一百四十七列（acktestfence，OI-20261209-023：ack 測試隔離真排程）+48＝79178。"
        "第一百四十八列（integ3，OI-20261209-011／013、OI-20261210-002："
        "三支收尾分支單次重釘）+451＝79629。"
        "第一百四十九列（e2ererun，OI-20261210-002 續：合入後重跑 11 案分診載具修復）+49＝79678。"
        "第一百五十列（obsarchive，OI-20261210-008：SI 觀察帳本歸檔機制）+139＝79817。"
        "第一百五十一列（sysfileguard，OI-20261210-011：系統檔保護守衛測試檔）+568＝80385。"
        "第一百五十二列（cidetectgap，OI-20261210-019：CI 偵測缺口 cimap）+347＝80732。"
        "第一百五十三列（cidetectgapfix，OI-20261210-019：合入修夾具與註冊）+16＝80748。"
        "第一百五十四列（leansubagent，OI-20261210-001／003：精簡開場子代理鎖）+110＝80858。"
        "第一百五十五列（ci2bcontainer，WP-PD-3 容器腿測試）+304＝81162。"
        "第一百五十六列（ci2brepin，WP-PD-3 容器腿合入修）+13＝81175。"
        "第一百五十七列（p2thetarepin，期 E P2＋θ 外層案例登記）+109＝81284。"
        "第一百五十八列（watchoverrunstart，OI-20261216-008 watch 假 overrun）+27＝81311。"
        "第一百五十九列（rv71repin，OI-20261207-009 RV-WP71 證據保全）+63＝81374。"
        "第一百六十列（rv4756repin，OI-20261216-009 鄰案 RV-WP47／56）+22＝81396。"
        "第一百六十一列（rv5372repin，OI-20261216-009／OI-20261207-004 RV-WP72／53）+67＝81463。"
        "第一百六十二列（rv47cellrepin，OI-20261216-009 鄰案 RV-WP47 窗格對齊）+77＝81540。"
        "第一百六十三列（lt010repin，OI-20261216-010 容器腿紅尾段落檔）+56＝81596。"
        "第一百六十四列（wp71s4urepin，OI-20261207-009 RV-WP71 S4U 錯開補量節流）+21＝81617。"
        "第一百六十五列（ciwaitcaprepin，OI-20261216-003 ci_wait 容量解釋）+54＝81671。"
        "第一百六十六列（helmlandrepin，OI-20261215-002／OI-20261217-001／002 整合）+550＝82221。"
        "第一百六十七列（qwb1repin，OI-20261217-003 qw-b1 首棒 RV-QW01）+61＝82282。"
        "第一百六十八列（qwb2repin，OI-20261217-003 qw-b2 第二棒）+10＝82292。"
        "第一百六十九列（cihealrepin，OI-20261217-016 紅 CI 重跑轉綠）+124＝82416。"
        "第一百七十列（ctrepin，OI-20261217-017 CT-1／CT-2＋OI-20261217-003 kw_wake）+821＝83237。"
        "第一百七十一列（cirepin171，OI-20261217-016 ci-arch）+41＝83278。"
        "第一百七十二列（ct3repin172，OI-20261217-017 CT-0／CT-3）+602＝83880。"
        "第一百七十三列（ct3repin173，OI-20261217-017 E501 折行）+23＝83903。"
        "第一百七十四列（ct5repin174，OI-20261217-017 CT-5 額度趨勢 AT）+41＝83944。"
        "第一百七十五列（ci029repin175，OI-20261217-029 P0 彙總剖面鍵）+71＝84015。"
        "第一百七十六列（ci029repin176，OI-20261217-029 退避重跑與 ci_red）+307＝84322。"
        "第一百七十七列（int1repin177，OI-20261217-025／026／027 整合）+148＝84470。"
        "第一百七十八列（int1repin178，OI-20261217-026 舊窗關閉重試放行）+44＝84514。"
        "第一百七十九列（oi031repin179，OI-20261217-031／20261218-001 紅燈防範）+791＝85305。"
        "第一百八十列（oi015repin180，OI-20261218-015 舊窗 status=shell 判準）+45＝85350。"
        "第一百八十一列（oi001repin181，整合收尾 OI-20261223-001）+1212＝86562。"
        "第一百八十二列（oi003repin182，整合收尾 OI-20261217-003）+649＝87211。"
        "第一百八十三列（oi016repin183，整合收尾 OI-20261223-016）+307＝87518。"
        "第一百八十四列（oi016repin184，整合收尾 OI-20261223-016）+89＝87607。"
        "第一百八十五列（oi021repin185，整合收尾 OI-20261223-021）+360＝87967。"
        "第一百八十六列（oi003repin186，整合收尾 OI-20261217-003）+474＝88441。"
        "第一百八十七列（oi003repin187，整合收尾 OI-20261121-003）+513＝88954。"
        "第一百八十八列（oi029repin188，整合收尾 OI-20261208-029）+675＝89629。"
        "第一百八十九列（oi006repin189，CI 非綠看板整合 OI-20261209-006）+2904＝92533。"
        "第二次獨立 QA 當時不同意，條件＝N1～N3 與存活突變修完後以新數字重送；本列為修完後數字，"
        "QA 突變與自擬突變實打全紅，主控依凍結常態規則准許，獨立 QA 複驗尚未進行。"
        "第一百九十列（boardb2repin190，看板上線後修 OI-20261224-007）+665＝93198。獨立 QA 兩輪"
        "（qa-ci-board5、6）皆同意合入，存活突變已補鎖並實打轉紅；主控依凍結常態規則准許。"
        "第一百九十一列（deliveryrepin191，流程加速 OI-20261209-006）+607＝93805。獨立 QA 一輪"
        "（s8-qa-delivery-batch）同意合入，P2-1 已修並補鎖；主控依凍結常態規則准許重釘。"
        "第一百九十二列（boardselfrepin192）+107＝93912。"
        "獨立 QA 兩輪（s11-qa-batch3 同意合入、"
        "s15-qa-batch3-full 對這三筆無 P1／P2），指出的存活突變已補斷言並實打轉紅；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十三列（redgaterepin193）+3279＝97191。"
        "獨立 QA 退件（s9-qa-red-gate）後逐項修復："
        "s10-red-gate-fixes、s16-guard-flags、s17-guard-tests；"
        "終審 s19 退件修復後，s24-qa-guard-round2 PASS；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十四列（samesystemrepin194）+3888＝101079。"
        "獨立 QA s24、s29、s26 退件後逐項修復："
        "s27a、s27b、s27c、s31、s28；快檢補漏 s30 複驗 PASS；"
        "守衛部分合入前另有獨立 QA 複驗，PASS 才合入；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十五列（followuprepin195）+496＝101575。"
        "主控查證成因後修復，測試先紅後綠；"
        "突變逐一抓到（首輪存活一個，補測試後抓到）；"
        "合入前另有獨立 QA 複驗，PASS 才合入；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十六列（followuprepin196）+286＝101861。"
        "主控查證成因後修復，測試先紅後綠；"
        "突變逐一抓到（首輪存活兩個，補測試後抓到）；"
        "合入前另有獨立 QA 複驗，PASS 才合入；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十七列（batchfiverepin197）+744＝102605。"
        "主控查證成因後修復，測試先紅後綠；"
        "突變逐一抓到（牆鐘那筆首輪存活，QA 指出後補強）；"
        "合入前另有獨立 QA 複驗，PASS 才合入；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十八列（batchsevenrepin198）+34＝102639。"
        "守衛新增一條規則有掌舵者兩次回報為證，"
        "近三週真實指令普查，擋到的都該擋；"
        "合入前另有獨立 QA 複驗；"
        "主控依凍結常態規則准許重釘。"
        "第一百九十九列（batcheightrepin199）+608＝103247。"
        "2026-12-26 14:56 掌舵者視窗被誤砍的真實事故為證；"
        "獨立 QA（s64）退回一次，"
        "P1 與 P2 全數修正、三個真機案例通過；"
        "主控依凍結常態規則准許重釘。"
        "第二百列（sigreprepin200）+40＝103287。"
        "夜間完整測試在 Intel Mac 上真的紅過（run 51948430918）為證；"
        "主控依凍結常態規則准許重釘。"
        "第二百零一列（quietguardrepin201）+3555＝106842。"
        "掌舵者 2026-12-29 關窗後排程自己起 claude 燒掉額度、"
        "2026-12-30 指令改掉洗版的守護為證；主控依凍結常態規則准許重釘。"
        "net_cap_for_round() 與 _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 的判準邏輯與門檻數字"
        "本輪一個字未動，本表只涵蓋本輪這一個精確主軌淨額，往後任何一輪照原判準阻擋。"
        "紀錄見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"
    )),
}
#: 一次性例外必須真的只有一次——超過這個數字就不再是例外，是變相把整套 cap／streak
#: 機制改成「寫張條子就能繞過」。名冊筆數只能靠**可見的門檻上修**成長（`test_the_registry_
#: stays_a_one_time_exception` 的設計：每多一筆都先讓那個斷言失敗，逼下一個人改這個上限＝
#: 一次可見決策，不得悄悄追加第二個 key）。本值由 1 上修為 2 的兩筆載體如下。
#: 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§5。4→5：加入 R213 的可見上修。
#: 5→6：加入 R214 的可見上修（SelfImproving P2 收尾單人窗口，主控依凍結常態規則裁定）。
_REPIN_APPROVED_ROUND_OVERAGE_MAX_ENTRIES = 6
#: 核准理由的最短長度（同 `phase2_review_problems()` 款(4) 的「延期兩個字不是理由」）。
_REPIN_APPROVED_ROUND_OVERAGE_MIN_REASON_LEN = 20


# ══════════════════════════════════════════════════════════════════════════════
# ADR-XPLAT-013 Phase 2 (b)：回歸鎖軌分軌計價（D-1＝S-2，DEF-200-211 落地批；R116） round-label-ok
# ══════════════════════════════════════════════════════════════════════════════
# 立案＝ADR-XPLAT-013_Phase2_Proposal_R108.md §0~§1；裁決＝AutoSDD_Adjudication_
# Record_R110.md §1.4 D-1/D-2/D-6（皆住 docs/04_planning/）。射程只延伸記帳語意，
# raw-line 度量一字不動：款(10)(11) 的輸入從「主表淨額」改為「主表淨額 − 同輪
# 回歸鎖軌淨額」，回歸鎖軌另有自己上限、且不受款(11) 連續上升鎖管（結案的證據理應
# 連續增加）。🔴 不得在 `_GUARD_LINES_REPIN_LOG` 加欄（撞指紋）：改用平行表
# `_REGRESSION_LANE_LOG`，與主表以輪號對帳（`lane_split_problems()`）。

#: 平行表：`(輪號, 該輪回歸鎖軌淨額, 理由)`，append-only。**刻意從空表開始**——
#: 不追溯既有歷史（§1.4：「生效輪次，不追溯」），落地當輪（R116）自己的工作全額算進 round-label-ok
#: 功能軌（見 `_REGRESSION_LANE_SINCE` 的 WHY：不得用自己剛開的減免軌豁免自己）。
_REGRESSION_LANE_LOG: tuple[tuple[str, int, str], ...] = (
    ("R117", 238, "P1-2/P1-3 落款 PRD/ADR 指定驗收測試（ADR-XPLAT-014 §4 紅綠＋"
     "v2.1.12 §3-4 notify_rc=-2 重演＝OrphanModeWatchTest＋NotifyQueueRedeliveryTest "
     "兩類全體，全數住 test_context_budget_guard.py 測試行；分軌機制第一次實戰消費）"),
    ("R118", 16, "DEF-200-212 D4 裁決的具名豁免面工程解，其守欄不變式驗證測試："
     "test_the_exemption_registry_stays_within_its_shrink_only_cap（9 行）＋"
     "test_every_exemption_reason_meets_the_minimum_length（7 行，同一守欄機制"
     "另一半不變式），合計 16 行歸本軌（記帳誠實度分類，非必要湊額——本輪史料"
     "搬遷後主表淨額已是 -6，raw 本身即 ≤0）。"),
    ("R127", 159, "DEF-200-133 結案的回歸鎖：test_doc_loc_baseline_freshness_r60.py 新增的 "
     "python_import_targets／collect_import_claims／files_on_disk／untracked_import_problems "
     "純函式群＋TestDef200133TrackedImportsDoNotPointAtUntrackedFiles（含合成注入紅綠與真倉庫綠），"
     "新增行數全額歸本軌（記帳誠實度分類）；同檔同輪另有沿革散文搬出，故該檔與主表淨額皆為負，"
     "「子項不得大於母項」那一款對母項 ≤ 0 不判（淨減法輪語意）。"),
    ("R131", 210, "規則6崩潰根因修復（write_relay 在任務書檔消失時未捕捉例外炸穿無人巡邏"
     "行程）的回歸測試：RegisterAndRecordSurvivesAVanishedPlanFileTest＋"
     "RearmAfterStopAndSentinelEscalateSurviveAVanishedPlanFileTest（test_context_budget_"
     "guard.py）＋PlanDirWiringTest／ReapPlansDefaultRootFollowsPlanDirTest（test_mac_"
     "endurance_r83.py）＋本檔自身稽核列（記帳誠實度分類，非必要湊額）。"),
    ("R131", 99, "對抗式複審發現的收尾修復回歸鎖："
     "RearmAndSentinelRearmedBranchesAlsoAlertLoudOnFailureTest"
     "（test_context_budget_guard.py）＋本檔自身稽核列（記帳誠實度分類，非必要湊額）。"),
    ("R132", 260, "掌舵者裁決收尾四項的回歸鎖全數歸本軌（記帳誠實度分類，非必要湊額）："
     "LeakFenceTest／RatchetDriftWarningTest（leak_fence M-04 決定性判死）＋"
     "TestTheNakedVerdictWithNoEvidenceIsFlagged／TestTheNakedGuardIsItsOwnProcessLevelContract"
     "（check_claim_provenance.py 無值宣稱偵測）＋test_real_launchd_listing_feeds_other_owner_"
     "for_session（規則5 macOS真機串接）＋本檔自身稽核列。"),
    ("R132", 26, "本檔自身逐檔漂移（追加的第二筆 R132 稽核列＋本列自身＋"
     "_FROZEN_PREFIX_REWRITE_LEDGER 接鏈列）全額歸本軌"
     "（記帳誠實度分類，非必要湊額）。"),
    ("R134", 158, "DEF-200-274 第三輪：ParallelShardRealSubprocessProtocolIntegrationTest"
     "（不 mock subprocess.Popen 的真實整合測試，一次涵蓋協定通道與 stderr backpressure "
     "兩情境）全額歸本軌（記帳誠實度分類）。逐項見 "
     "docs/06_quality/CrossPlatform_R131_Scan_Findings.md §8。"),
    ("R135", 119, "DEF-200-274 第四輪四方複審收尾：work-stealing 動態派工重構回歸測試"
     "（LoadBalancingRegressionTest 等，test_run_root_unittests.py +92）與 QA 阻斷條件"
     "要求的 TOCTOU 緩解（_read_text_or_none() 輔助函式，test_platform_neutral_paths.py "
     "+27）全額歸本軌（記帳誠實度分類）。逐項見 CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 51, "本檔自身逐檔漂移（五次收斂列＋本列自身＋回歸鎖軌／到期義務五處"
     "新增行數）全額歸本軌（記帳誠實度分類，非必要湊額）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 55, "Architect 複審阻斷條件建議的新回歸測試"
     "（ParallelShardMultipleThreadFailuresAreAllReportedTest）＋既存 _FakeProc "
     "fixture 缺口修正全額歸本軌（記帳誠實度分類）。逐項見 "
     "CrossPlatform_R135_Scan_Findings.md。"),
    ("R135", 17, "本檔自身逐檔漂移第六次收斂全額歸本軌（記帳誠實度分類，非必要湊額）。"
     "逐項見 CrossPlatform_R135_Scan_Findings.md。"),
    ("R136", 81, "DEF-200-274 第四輪第二次對抗式複審收斂：新增回歸測試"
     "`ParallelShardWorkerThreadBaseExceptionDoesNotEscapeTest`（Architect finding "
     "1(a)）＋本檔自身逐檔漂移收斂列（含回歸鎖軌與前綴重寫接鏈列本身），全額歸本軌"
     "（記帳誠實度分類）。逐項見 CrossPlatform_R136_Scan_Findings.md。"),
    ("R139", 175, "DEF-200-274 第六輪四方獨立複審（Architect/SA/SD/QA）共同點名："
     "tools/lib/dispatch_granularity.py 零測試覆蓋——補上 "
     "`DispatchGranularityDispatchKeyTest`／`DispatchGranularityPlaceholderConstant"
     "StaysInSyncTest`／`DispatchGranularityWhitelistHasNoModuleLevelFixturesTest`"
     "（`test_run_root_unittests.py` +151）＋本檔自身逐檔漂移收斂列（含回歸鎖軌與"
     "前綴重寫接鏈列本身，+20），全額歸本軌（記帳誠實度分類）。逐項見 "
     "CrossPlatform_R139_Scan_Findings.md。"),
    ("R140", 123, "DEF-200-274 第七輪：新增負載不均自動偵測回歸測試"
     "`DispatchImbalanceDetectionTest`／`ReportDispatchImbalanceTest`（"
     "`test_run_root_unittests.py` +84）＋四方獨立複審共同點名並由 SD 給出"
     "修法的 `fair_share` 分母真缺陷之回歸鎖 +17＋本檔自身逐檔漂移收斂列"
     "（本列本身＋主表新列＋接鏈列的行數）+22，全額歸本軌（記帳誠實度分類）。"
     "逐項見 CrossPlatform_R140_Scan_Findings.md。"),
    ("R141", 211, "DEF-200-274 第八輪四方獨立複審修復收尾："
     "`test_run_root_unittests.py` 新增 `WorkerCountFormulaTest`（`worker_count()` "
     "公式／環境變數覆寫／非法值退回四條路徑的直接單元測試，SD／QA 共同點名此前全數"
     "靠 mock 換掉函式本體，零覆蓋）與 `ReportDispatchImbalanceTest` 兩支新測試"
     "（`GITHUB_ACTIONS=true` 時 `dispatch_imbalance.report_dispatch_imbalance()` "
     "印出 GitHub Actions 原生 `::warning::` annotation，+129）；"
     "`test_smoke_ci_sync.py` 新增 `TestParallelTestsCiWiring`（三支 compat-CI 呼叫 "
     "run_root_unittests.py 的 step 是否設 `AUTOSDD_PARALLEL_TESTS=1` 的機械回歸鎖，"
     "SA 點名此前零覆蓋，+46）＋本檔自身逐檔漂移 +36（新增主表本列＋本軌新列＋"
     "`_REPIN_NET_CAP_SCHEDULE` 到期義務兌現列＋`_PHASE2_REVIEW_LOG` 新列＋"
     "`_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列的行數），全額歸本軌（記帳誠實度分類）。"
     "逐項見 docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md"
     "〈第八輪〉。"),
    ("R142", 55, "DEF-200-277：sysconfig 暖機呼叫＋"
     "TestDEF200277SysconfigWarmedBeforePlatformSimulation 源碼順序回歸鎖（+30）"
     "＋本檔自身逐檔漂移（新增主表本列＋本軌新列的行數，+25），全額歸本軌"
     "（記帳誠實度分類）。逐項見 docs/06_quality/CrossPlatform_R142_Scan_Findings.md；"
     "詳細證據見 "
     "docs/06_quality/CrossPlatform_DEF200277_Sysconfig_Platform_Sim_Evidence.md。"),
    ("R143", 165, "DEF-200-275 第四輪：test_context_window_parity.py（+145）＋本檔自身逐檔漂移"
     "（主表本列＋本軌新列＋_REPIN_NET_CAP_SCHEDULE 到期兌現列與重新武裝）＋"
     "test_platform_neutral_paths.py 欠債表下修註解（+3），全額歸本軌（記帳誠實度分類）。"
     "逐檔清單見 docs/06_quality/CrossPlatform_R143_Scan_Findings.md。"),
    ("R143", 73, "DEF-200-275 第四輪第 1 輪審查修復（SA-R4-03）：test_find_git_bash_parity.py "
     "候選鏈三案（+60）＋本檔自身逐檔漂移（主表同輪追加列＋本軌本列＋前綴鏈列，+13），"
     "全額歸本軌（記帳誠實度分類）。逐檔清單見 "
     "docs/06_quality/CrossPlatform_R143_Scan_Findings.md §2；證據見同目錄 DEF200275 證據檔。"),
    ("R145", 392,
     "DEF-200-275 第六輪：結案回歸鎖＝test_wake_chain_halt_r278.py（+199，D22 prepare 閂鎖鍵補 "
     "sid／原子 latch＋D23 relay 空 session_id 體檢、halt 顯示、--check 不寫檔契約修復）＋test_"
     "claim_provenance_r86.py（+79，D24 修「兩回合前舊通知替本回合裸宣稱背書」假陰性）＋test_co"
     "ntext_budget_guard.py（+48，D22 原子 latch 儲存）＋test_check_hooks_liveness.py（+18，D20"
     " DEF-200-280 正面斷言）＋本檔自身記帳列。四方記帳複審 Architect 指名移出功能軌：test_root"
     "_guard_known_model_r145.py（215，D21 根層全新查表收斂能力，同 R135 D15 判例）與 test_sent"
     "inel_tick_e2e_r145.py（141，Dev-C 自陳對修前碳亦綠＝覆蓋補強非結案證據）——該 356 行走主表"
     "名冊。逐檔清單見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md §2～§3。"),
    ("R147", 270,
     "DEF-200-274 第九輪四方獨立複審收斂：P1/P0 zshrc 假紅根治回歸鎖＝"
     "ShouldRunParallelDecisionTest／RunWithFloorNeverParallelizesSyntheticTreeTest／"
     "`_zero_dep_child_env()`＋ZeroDepProbeForcesSequentialChildEnvTest（119 行）＋"
     "既有缺陷修復回歸鎖＝ParallelTimingCacheLoadHintsTest（快取壞檔容錯＋bool 誤判"
     "計時，55 行）／ParallelShardSigtermCleanupTest（SIGTERM 清理競態，55 行）／"
     "ParallelShardSigtermIgnoredOffMainThreadTest（41 行），全額歸本軌（記帳誠實度"
     "分類）。逐項見 docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md"
     "〈第九輪〉。"),
    ("R148", 393,
     "DEF-200-274 第十輪四方獨立審查收斂：`RunParallelStalenessAdvisoryCiSymmetryTest`／"
     "`ParallelMergeResultSkipCensusParityTest`（既有 staleness advisory／skip 語意平行"
     "回歸鎖，175 行）＋139.9s 臨界測試拆三平台具名子類別＋一致性回歸鎖（61 行）＋"
     "`HALT_MARKER_ACTIVITY_SKEW_SECONDS` 三支近界回歸鎖（36 行）＋`ci-gate.sh` xdist "
     "允許清單回歸鎖（121 行，遷自 AISDLC_SDD 樹），全額歸本軌（記帳誠實度分類，本檔"
     "自身逐檔漂移收斂 21 行不計入）。逐項見 "
     "docs/06_quality/CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"),
    ("R149", 307,
     "DEF-200-293／294／295 三筆缺陷（census 檔案路徑鎖／子 hook 直譯器候選鏈鎖／loadgroup "
     "SSOT 判準鎖）的回歸鎖與 fake-repo stub 全額歸本軌（記帳誠實度分類）："
     "test_pre_push_dispatcher.py +277（含 E501 存量債棘輪折行）＋本檔自身逐檔漂移收斂 "
     "+30。逐項見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md〈R149 沿用〉。"),
    ("R150", 119,
     "DEF-200-297（單一 .venv 收斂：候選鏈零子專案 venv＋dev_start 雜散 venv advisory）／"
     "DEF-200-299（DEF-200-296 回歸鎖鑑別力補強）回歸鎖全額歸本軌（記帳誠實度分類）："
     "test_pre_push_dispatcher.py +35＋test_dev_start.py +47＋test_context_budget_guard.py "
     "+17＋本檔自身逐檔漂移收斂 +20。逐項見 docs/06_quality/"
     "CrossPlatform_R145_Scan_Findings.md〈R150 沿用〉。"),
    ("R152", 285,
     "DEF-200-307（mac nightly／smoke 釘死根層 .venv 的 F 項斷言）／DEF-200-308（雜散 venv "
     "全樹遞迴掃描＋step_venv 擋下）／DEF-200-309（clean_venv_carrier 建立失敗必清理）回歸鎖"
     "全額歸本軌（記帳誠實度分類）：test_nightly_interpreter_determinism.py +72＋"
     "test_dev_start.py +109＋test_clean_venv_carrier.py +63＋DEF-200-312（首晚 nightly 真跑："
     "_real_shim 在 Windows 一律 shebang 包裝）test_find_git_bash_parity.py +4＋本檔自身逐檔"
     "漂移收斂（含 `_FROZEN_PREFIX_REWRITE_LEDGER` 接鏈列、_ROOT_TOOLS_OLD_SCALE_DEBT_DUE_ROUND "
     "具名展延與同輪追加列造成的漂移）合計 37。DEF-200-310（test_windowsapps_guard_cross_consistency.py "
     "過期字面訂正折行 +1）性質非回歸鎖、不計入本軌淨額——已在主表另立一列全額歸功能軌，"
     "排除於本列淨額之外。見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md〈R152 沿用〉。"),
    ("R153", 257,
     "DEF-200-289／292／317／318 回歸鎖全額歸本軌（記帳誠實度分類）："
     "test_ci_gate_xdist_allowlist.py +92（DEF-200-318 ps1 fallback 不加 xdist 判讀鎖＋"
     "DEF-200-289 pre-push／ci-gate.sh／ci-gate.ps1 三處匯出接線鎖）＋"
     "test_run_root_unittests.py +15（DEF-200-289 WorkerCountFormulaTest 顯式控制 headless "
     "env）＋test_workflow_permission_concurrency_lock.py 之 DEF-200-292 告警 label 自癒"
     "鎖 105（含兩支 helper 9 行）＋本檔漂移 +39＋test_dev_start.py +6。test_cpu_budget.py +158"
     "（新判準能力鎖檔；GAP-E／DEF-200-317 addopts 鎖寄居其中，保守全額歸功能軌）與 "
     "DEF-200-290 SHA 涵蓋新判準鎖 69 歸功能軌、排除於本軌淨額之外。見 docs/06_quality/"
     "CrossPlatform_R145_Scan_Findings.md〈第十五輪附記（R153）〉。"),
    ("R155", 309,
     "貼齊上限（同 R131 體例）：DEF-200-322／323 缺陷回歸鎖優先納入——"
     "test_dev_start.py／test_pre_commit_dispatcher_sigpipe.py／test_clean_venv_carrier.py "
     "段；DEF-200-321 缺陷回歸鎖：test_workflow_permission_concurrency_lock.py 段；"
     "DEF-200-315 缺陷回歸鎖：test_windowsapps_guard_bash_parity.py／"
     "test_windowsapps_guard_cross_consistency.py 本機缺席／CI／逃生口三情境行為測試段"
     "累加至軌上限 309（貼齊）。test_nightly_interpreter_determinism.py 的 H 項新判準"
     "能力鎖與上列各檔逾額片段保守歸主軌（主軌淨額 812−309＝503 ≤ cap 538）。逐檔"
     "清單見 CrossPlatform_R145_Scan_Findings.md〈第十七輪附記（R155）〉。"),
    ("R156", 53,
     "DEF-200-324 缺陷回歸鎖全額歸本軌（記帳誠實度分類）：test_pre_push_dispatcher.py "
     "新增 TestIntegrationGateCorePgDistArgs 四支（探針 PG 在場／缺席／失敗三情境＋兩"
     "呼叫點接線突變自證），全額為 DEF-200-324 的驗收測試，非湊額。本表自身收斂列"
     "（含本列自身）保守不計入本軌、全額歸主軌。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十八輪附記（R156）〉。"),
    ("R157", 62,
     "DEF-200-325／326／327 結案回歸鎖（記帳誠實度分類，非湊額）：test_windowsapps_guard_"
     "cross_consistency.py test_get_repo_python_skips_extensionless_candidates_on_windows（+13）"
     "、test_ci_gate_xdist_allowlist.py test_ci_gate_broadcasts_target_monorepo_root 與 "
     "CiGatePs1FallbackXdistTest 改寫（+19）、test_cpu_budget.py 實體核公式鎖（+29）、"
     "test_run_root_unittests.py WorkerCountFormulaTest.setUp＋自動細分門檻鎖（+14）＝raw +75，"
     "依「子集不得大於母項」申報上限＝同輪主表淨額 62（餘 13 已被史料搬遷抵銷）。逐檔清單見 "
     "CrossPlatform_R145_Scan_Findings.md〈第十九輪附記（R157）〉。"),
    ("R158", 309,
     "P4 router 陳舊阻斷態可見性回歸鎖 test_sdd_hook_router_r158.py 全額（189）＋P2 額度 "
     "halt 訊息澄清＋harness_feed 空窗出聲回歸鎖 test_context_budget_guard.py 全額"
     "（117）＋DEF-200-337 既有測試訂正 test_mac_endurance_r83.py 全額（3）＝309"
     "（子集不得大於母項：309 < 846，成立；貼齊 _REGRESSION_LANE_ROUND_CAP）。逐項見 "
     "CrossPlatform_R158_SessionGate_Statusline_Evidence.md。"),
    ("R159", 180,
     "DEF-200-345／346／347／348 結案回歸鎖（記帳誠實度分類，非湊額）：test_check_defect_log_"
     "crossref.py 整班隔離＋巢狀鎖（+42）、test_context_budget_guard.py "
     "foreign_trace_growth_problems＋五支鎖（+78）、test_ci_gate_xdist_allowlist.py 廣播文字鎖"
     "（+25）、test_cpu_budget.py DetectPhysicalCountTest 分派順序＋live smoke（+35）＝180"
     "（子集不得大於母項；平台解析／分派鎖 +118 依既有 cpu_budget 判例歸功能軌）。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈第二十輪附記（R159）〉。"),
    ("R163", 72,
     "DEF-200-354 結案回歸鎖（記帳誠實度分類）：test_wake_chain_halt_r278.py 模組級 ENV_SPEC "
     "隔離＋巢狀鎖兩支（+53）＋本表自身漂移（同 L1603~1617 先例全額申報，含本列與 "
     "_GUARD_LINES_REPIN_LOG 同輪列＋凍結前綴 239→240）＝72（子集＝母項）。逐項見 "
     "CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第十九輪〉。"),
    ("R164", 309,
     "DEF-200-358 結案回歸鎖（記帳誠實度分類）：test_dev_platform_provenance.py 新檔 +554 "
     "全為結案回歸鎖（prepare-commit-msg 寫端行為／trailer 與內容啟發式讀端／[1/7] 報告／"
     "HOOK_FILENAMES 交叉鎖），但軌上限 309 ⇒ 只申報 309、餘額連同名冊與本表自身漂移歸主軌"
     "（部分申報，同既有「回歸鎖軌部分申報」先例；不申請一次性例外）。"),
    ("R165", 215,
     "DEF-200-359 結案回歸鎖（記帳誠實度分類）：test_smoke_ci_sync.py "
     "TestWorktreeRejectProbesAreNotHollow＋_code_only 區塊註解剝除（+108）、"
     "test_git_hooks_install_common.py TestAssertNotLinkedWorktreeMarker（+74）＋"
     "本表自身漂移（同 R163 先例全額申報，含本列與 _GUARD_LINES_REPIN_LOG 同輪列、"
     "cap 到期兌現、凍結前綴 241→242、PHASE2 到期列）＝215（子集＝母項）。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈DEF-200-359 附記（R165）〉。"),
    ("R166", 308,
     "DEF-200-360 結案回歸鎖（記帳誠實度分類）：test_dev_platform_provenance.py +290 全為結案"
     "回歸鎖（ResolveFrontierTests 前沿判定分支／接線靜態鎖／既有測試補斷言）＋本表自身漂移"
     "（同 R165 先例全額申報，含本列、稽核列、接鏈列、前綴 242→243、sha）＝308（子集＝母項）。"
     "逐項見 CrossPlatform_R145_Scan_Findings.md〈DEF-200-360 附記（R166）〉。"),
    ("R167", 138,
     "DEF-200-362 結案回歸鎖（記帳誠實度分類）：test_dev_platform_provenance.py 與 "
     "test_dev_start.py 全為結案回歸鎖（跨機切換摘要句補套 _note_unfetched 的三情境／"
     "fetch 進度行順序斷言／既有測試補後綴斷言／dev_start 真實接線只打一次 fetch 的"
     "整合鎖）＋本表自身漂移 +26（同 R166 先例全額申報，含本列、稽核列、接鏈列、"
     "前綴 243→244、sha、cap 到期兌現）＝138（子集＝母項）。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈DEF-200-362 附記（R167）〉。"),
    ("R168", 125,
     "DEF-200-363／366 結案回歸鎖（記帳誠實度分類）：test_run_root_unittests.py（計時快取"
     "read-merge-prune-write 三鎖：鍵集不相交兩次寫回皆存活／死模組鍵剪枝／震盪端到端）與 "
     "test_cpu_budget.py（live smoke 強化為跨平台 oracle）全為結案回歸鎖＋本表自身漂移"
     "（同 R167 先例全額申報，含本列、稽核列、接鏈列、前綴 244→245、sha、舊尺技術債具名"
     "展延）＝125（子集＝母項）。逐項見 CrossPlatform_R145_Scan_Findings.md〈多 CPU 第二十輪"
     "附記（R168）〉。"),
    ("R169", 309,
     "DEF-200-368／369／370／371 結案回歸鎖（記帳誠實度分類）：test_run_root_unittests.py "
     "（方法級自動細分安全網／三層鍵回填不震盪／候選隨 worker 數翻轉／摘要行／標籤行／白名單）"
     "與 test_cpu_budget.py（SMT 半信用公式）全為結案回歸鎖，母項超出軌上限 ⇒ 部分申報 309"
     "（＝軌上限，同 R152 先例），餘額歸主軌由款(10)(11) 照算。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈多 CPU 第二十一輪附記（R169）〉。"),
    ("R171", 309,
     "DEF-200-379／382／383／384／385 結案回歸鎖（記帳誠實度分類）：test_workflow_permission_"
     "concurrency_lock.py（chaos-latest job 層連敗隔離回歸鎖）、test_archive_defect_log.py"
     "（穩定快照自證與正樣本）、test_dev_start.py／test_platform_neutral_paths.py／"
     "test_doc_loc_baseline_freshness_r60.py（效能熱點回歸鎖）、test_ci_gate_xdist_allowlist.py"
     "（普查掃描面補站）、test_block_destructive_git_r83.py（cwd 密封回歸鎖）全為結案回歸鎖，"
     "母項超出軌上限 ⇒ 部分申報 309（＝軌上限，同 R152／R169 先例），餘額歸主軌由款(10)(11) "
     "照算。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R171）〉。"),
    ("R172", 309,
     "DEF-200-389／390／391 結案回歸鎖（記帳誠實度分類）：test_context_budget_guard.py "
     "ConsoleFreeSpawnTest 掃描面擴大＋spec_from_file_location_problems 新規則＋"
     "PlannerCheckIsConsoleFreeTest／NoWindowBehaviourTest（+252）、"
     "test_run_root_unittests.py console_orphan_census.wrap() 接線與自證（+65）＋本表"
     "自身漂移 21（含稽核列、接鏈列、前綴延伸、sha）＝338，母項超出軌上限 ⇒ 部分申報 "
     "309（＝軌上限，同 R152／R169／R171 先例），餘額歸主軌由款(10)(11) 照算。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R172）〉。"),
    ("R173", 309,
     "DEF-200-386／389 家族結案回歸鎖（記帳誠實度分類）：test_run_root_unittests.py"
     "（parallel_timing_cache 種子過期報告純函式＋run_parallel 讀後即報突變自證，+124）、"
     "test_check_hooks_liveness.py（LATEST hook 可達 import 模組深度 3 BFS 掃描面擴大，"
     "涵蓋 v0.30 closure_evidence／hub_sync／sandbox_runner／tlc_runner，＋修復棒覆審 BFS 補解"
     "相對 import，+187）、"
     "test_context_budget_guard.py（真 WMI 事件監看負對照＋修復棒覆審 deadline 與量測解耦，"
     "+57）、"
     "test_install_windows_nightly.py（subprocess timeout 與 WhatIf 斷言，+11）＋本表自身"
     "漂移 45（含稽核列、接鏈列、cap 到期兌現列、修復棒覆審重新換行）＝424，母項超出軌上限 "
     "⇒ 部分申報 309"
     "（＝軌上限，同 R152／R169／R171／R172 先例），餘額歸主軌由款(10)(11) 照算。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R173）〉。"),
    ("R174", 302,
     "DEF-200-398 結案回歸鎖 test_tlc_runner_timeout.py 全額（含本表自身漂移），未超軌上限 "
     "⇒ 全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R174）〉。"),
    ("R175", 19,
     "DEF-200-399 結案回歸鎖全額（含本表自身漂移），未超軌上限 ⇒ 全額申報，主軌 0。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R175）〉。"),
    ("R176", 231,
     "DEF-200-316 方案 B 結案回歸鎖全額（新檔 test_hook_carrier_symlink.py＋C8 healed_fail "
     "回歸鎖＋C9 續航鏈載具鑑別力回歸鎖＋既有鎖檔逐檔漂移＋本表自身漂移），未超軌上限 ⇒ "
     "全額申報，主軌 0。逐項見 CrossPlatform_DEF200274_Parallel_Tests_Evidence_2.md〈D1 落地"
     "與兩鏡複審（主控收尾）〉〈C8 復原判準〉與〈C9 續航鏈載具鑑別力〉。"),
    ("R177", 236,
     "DEF-200-340／401 結案回歸鎖全額（新檔 test_recovery_hint_passes_ps_lint.py＋"
     "test_session_brief.py 六格＋本表自身漂移），未超軌上限 ⇒ 全額申報，主軌 0。逐項見 "
     "CrossPlatform_R145_Scan_Findings.md〈附記（R177）〉。"),
    ("R178", 108,  # round-label-ok
     "DEF-200-404／406 結案回歸鎖全額（test_hook_carrier_symlink.py 改走 symlink 權限探針＋"
     "test_check_hooks_liveness.py 退役載具分類四格＋本表自身漂移兩次收斂），未超軌上限 ⇒ "
     "全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R178）〉。"),  # round-label-ok
    ("R180", 149,  # round-label-ok
     "DEF-200-411／410 結案回歸鎖全額（test_install_statusline.py 四格＋test_archive_defect_log.py "
     "五格＋test_subprocess_encoding_hygiene.py 下限重釘註記＋本表自身漂移），未超軌上限 ⇒ "
     "全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R180）〉。"),  # round-label-ok
    ("R181", 87,  # round-label-ok
     "DEF-200-412 結案回歸鎖全額（test_check_hooks_liveness.py 正向斷言一格＋test_session_brief.py "
     "三格＋本表漂移），未超軌上限 ⇒ 全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R181）〉。"),  # round-label-ok
    ("R182", 110,  # round-label-ok
     "DEF-200-413／414／415 結案回歸鎖全額（test_context_budget_guard.py 平台鎖四格＋"
     "test_session_brief.py 不符分支兩格＋test_install_statusline.py ConfigDirOverrideTest "
     "五格＋本表漂移），未超軌上限 ⇒ 全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R182）〉。"),  # round-label-ok
    ("R182", 123,  # round-label-ok
     "DEF-200-417 結案回歸鎖全額（test_context_budget_guard.py 歸因四格＋flash_watch 報表三格"
     "＋本表漂移），未超軌上限 ⇒ 全額申報，主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md"
     "〈附記（R182）〉。"),  # round-label-ok
    ("R183", 194,  # round-label-ok
     "DEF-200-420／421 結案回歸鎖全額（test_context_budget_guard.py pace 六格＋掃描面四格、"
     "test_platform_utils_dedup.py 六格、test_install_statusline.py 一格、"
     "test_doc_loc_baseline_freshness_r60.py 第五站點＋本表漂移），未超軌上限 ⇒ 全額申報，"
     "主軌 0。逐項見 CrossPlatform_R145_Scan_Findings.md〈附記（R183）〉。"),  # round-label-ok
    ("R184", 297,  # round-label-ok
     "DEF-200-423／424／425 回歸鎖淨額 349 超過軌上限 309；同輪收斂列刪 79 行史料後"
     "主表淨額 297 ⇒ 依子項不得大於母項只申報 297，主軌淨額 0 ≤ 0（款(11) 計數歸零）。"
     "見 CrossPlatform_R184_SessionGate_Windows_Recheck6_Evidence.md〈四〉。"),  # round-label-ok
    ("R185", 309,  # round-label-ok
     "DEF-200-428～433 結案回歸鎖淨額 912 超過軌上限 309 ⇒ 申報 309（≤ 主表淨額 805），"
     "主軌 496 ≤ 525。見 CrossPlatform_R145_Scan_Findings.md〈附記（R185）〉。"),  # round-label-ok
    ("R186", 309,  # round-label-ok
     "DEF-200-435～444／427 結案回歸鎖淨額超過軌上限 309 ⇒ 申報 309（≤ 主表淨額），"
     "主軌 496 ≤ 524。見 "
     "CrossPlatform_R186_SessionGate_Windows_Recheck8_Evidence.md〈四〉。"),  # round-label-ok
    ("R187", 307,  # round-label-ok
     "DEF-200-445／446 回歸鎖與模組級圍籬接線全額申報；主軌 0 ≤ 0。見 "
     "CrossPlatform_R187_SessionGate_Mac_Verification_Evidence.md〈四〉。"),  # round-label-ok
    ("R188", 55,  # round-label-ok
     "DEF-200-447／449 結案回歸鎖全額（結束碼鎖母體導出與合成自證＋本表自身漂移），"
     "未超軌上限 ⇒ 全額申報，主軌 0 ≤ 0。見 "
     "CrossPlatform_R188_SessionGate_Hook_Voice_Evidence.md〈四〉。"),  # round-label-ok
    ("R189", 309,  # round-label-ok
     "DEF-200-451／452／453／454／086／231 結案回歸鎖淨額超過軌上限 309 ⇒ 申報 309"
     "（≤ 主表淨額 820），主軌 511 ≤ 523。見 "
     "CrossPlatform_R189_SessionGate_Family_Lock_Audit_Evidence.md〈四〉。"),  # round-label-ok
    ("R190", 309,  # round-label-ok
     "DEF-200-197／198／199／203／455／456／457 結案回歸鎖：本輪新增測試程式碼行實測 1211"
     "（TestDef200197RateLimitIsUnmeasuredAndSyntheticReadingsAreNamed／"
     "TestDef200198CapIsABrakeNotAnAccelerator／TestDef200198TWrapMustFinishGuard／"
     "TestDef200199RecFollowsOneAxisUnlessANearAxisAccelerates／GapLineJudgementTest／"
     "ManualRegisterThenWakeE2ETest／UnloadTraceSurvivesIsolationTest／"
     "SentinelEventHistoryIsAppendOnlyTest 與 TestMaskInert 系列等），"
     "遠超軌上限 309 ⇒ 申報 309（≤ 主表淨額 759），主軌 450 ≤ 522。"
     "見 CrossPlatform_R190_FixRound_Evidence.md〈四〉〈九-F〉。"),
    ("R191", 176,  # round-label-ok
     "DEF-200-460／461／462 結案回歸鎖＋cbg SentinelReapVerdictTest 夾具同步：本輪新增測試程式碼行"
     "實測 188（W2 69＋B 119）≤ 軌上限 309；申報 176（＝主表淨額，含本表自身漂移，R188 先例）"
     "⇒ 主軌 0 ≤ 0。"
     "見 CrossPlatform_R191_FiveQuestion_Verification_Evidence.md〈四〉〈九〉。"),
    ("R192", 309,  # round-label-ok
     "DEF-200-467（判準④ zsh 殼大寫 PIPESTATUS 漏攔；test_block_destructive_git_r83.py +153）、"
     "DEF-200-470（Stop hook 跨軸誤綁定；test_claim_provenance_r86.py +37）、"
     "DEF-200-464（測試圍籬還原；test_context_budget_guard.py +9）、"
     "DEF-200-469（不受影響句單一導出的 grep 鎖與兩平台集合鎖；test_session_brief.py 約 110）"
     "合計 309 申報回歸鎖軌；其餘（T3 唯讀退路、丙案驗收腳本 10 格）歸主軌。"
     "見 CrossPlatform_R192_FiveQuestion_Convergence_Evidence.md〈四〉〈九〉。"),
    ("R193", 309,  # round-label-ok
     "DEF-200-466（年齡上限限定 unmeasured＋訊息同源；test_quota_policy.py +151）、"
     "DEF-200-471（跨 slug 48 格 writer==reader 矩陣；test_context_budget_guard.py +110）、"
     "DEF-200-463／472（登記雙向鎖＋遞迴語料鎖；test_block_destructive_git_r83.py 部分 48）"
     "——母項 794 超出軌上限 ⇒ 部分申報 309（＝軌上限，同 R152／R169 先例），餘額歸主軌"
     "由款(10)(11) 照算。見 CrossPlatform_R193_FiveQuestion_Windows_Closure_Evidence.md〈四〉。"),
    ("R194", 271,  # round-label-ok
     "DEF-200-476（RepoSettingsReadOnlyAllowTest；test_session_brief.py +54）、"
     "DEF-200-481（新判準行為鎖＋答案表單元閘＋詞彙表性質鎖；test_check_hooks_liveness.py +79）、"
     "DEF-200-477（簡報錨點 T1～T5）與 DEF-200-482（②′ 量測器靜止閘／最小母體／selftest 語意鎖）"
     "合計 test_claim_provenance_r86.py +223、DEF-200-464 殘餘圍籬鎖（test_context_budget_guard.py "
     "+20／test_mac_endurance_r83.py +6）、DEF-200-479 第一段（test_quota_policy.py +48）＝全部"
     "新增測試行皆為缺陷回歸鎖；同輪 Trim 棒搬遷 −189 ⇒ 主表淨額 271、申報 271（＝主表淨額，"
     "R191 先例）⇒ 主軌 0 ≤ 0。"
     "見 CrossPlatform_R194_FiveQuestion_Permission_Precision_Evidence.md〈四〉〈六〉。"),
    ("R195", 78,  # round-label-ok
     "DEF-200-478（SessionTranscriptWriterReaderMatrixTest 黃金向量 P-a／三讀者矩陣 P-b／"
     "claude_home 三態 P-c；test_context_budget_guard.py +55）、DEF-200-483（賦值／括號包住的"
     "原生上游 MUST_BLOCK／MUST_PASS、_PARITY_HITS／_PARITY_CLEAN、答案表下限 18→29；"
     "test_check_hooks_liveness.py +23）"
     "＝缺陷回歸鎖 78；其餘 +33（test_session_brief.py 措辭鎖，SD-195 P3 批次無 DEF 列）歸主軌。"
     "見 CrossPlatform_R195_FiveQuestion_AutoMode_Window_Evidence.md〈四〉〈六〉。"),
    ("R196", 151,  # round-label-ok
     "DEF-200-484（左值族／rc 讀法／模組前綴 MUST_BLOCK、_PARITY_HITS、答案表下限 29→43；"
     "test_check_hooks_liveness.py +63）、DEF-200-479（R3 fail-open 五支＋接線鎖；"
     "test_quota_policy.py +63）、DEF-200-465（武裝端↔GC 目錄互釘；test_context_budget_guard.py "
     "+25）＝回歸鎖 151；餘 +41（SSOT 句鎖 6＋評估式邊界 35，SD-195-05／ARCH-196-03 無 DEF 列）"
     "歸主軌。見 CrossPlatform_R196_FiveQuestion_Lvalue_Closure_Evidence.md〈四〉〈六〉。"),
    ("R208", 309,  # round-label-ok
     "DEF-200-506（流程債）結案回歸鎖：test_refresh_nightly_anchor.py 全檔（錨渲染／判準／取證"
     "失敗／兩型訊息）＋ test_pre_push_dispatcher.py 夾具替身 ＋ 本檔自身稽核列（記帳誠實度分類）。"
     "見 CrossPlatform_R208_NightlyAnchor_Mechanical_Backfill_Evidence.md〈四〉〈六〉。"),
    ("R209", 131,  # round-label-ok
     "DEF-101-675／DEF-200-361／DEF-200-381／DEF-200-129 結案回歸鎖：test_smoke_ci_sync.py 兩類別"
     "＋ test_workflow_permission_concurrency_lock.py 納入鎖與 jq 行為鎖 ＋ "
     "test_check_defect_log_crossref.py 接線鎖 ＋ 本檔自身稽核列。"
     "見 CrossPlatform_R209_Debt_Closure_Evidence.md〈四〉〈六〉。"),
    ("R210", 21,  # round-label-ok
     "DEF-200-207／DEF-101-887 結案回歸鎖：test_check_defect_log_crossref.py 時鐘改源鎖 ＋ "
     "test_archive_defect_log.py 未結歸 0 終態鎖 ＋ 本檔自身稽核列（U9 退役的 −80 為同批淨減）。"
     "見 CrossPlatform_R210_Debt_Closure_Final_Evidence.md〈二〉〈七〉。"),
    ("R211", 309,  # round-label-ok
     "DEF-200-507／DEF-200-508 回歸鎖：test_model_roles.py（角色鍵值域、argv 位置、child_env"
     "、inherit 出口）＋ test_resume_cost.py（量不到不寫 0、spawn 錨、AST 防成環、settle_win"
     "dow 接線）。見 CrossPlatform_R211_ZeroTrust_Audit_113.md〈二〉〈五〉。"),
    ("R212", 309,  # round-label-ok
     "DEF-200-516 家族五缺陷（A-1 時間閘、7-A／7-B／7-C／7-E）與 DEF-200-520（env.shared "
     "載入鏈、--env-doctor）回歸鎖：test_quota_env_layers.py 新鎖檔＋既有鎖檔擴充。見 Cros"
     "sPlatform_R212_WakeChain_EnvLayer_Evidence.md〈二〉。"),
    ("R213", 306,  # round-label-ok
     "DEF-200-528 清倉回歸鎖（test_quota_burndown.py＋幽靈鍵鎖＋本檔）；R213 第二列 −2 併入⇒306。"),
    ("R213", 3,  # round-label-ok
     "同標籤第三列補申報至軌上限 309（既申報 306，差額 3）：SelfImproving P0 驗收測試新鎖檔 "
     "test_selfimproving_check.py 屬回歸鎖，餘額歸主軌，見 CrossPlatform_R145_Scan_Findings.md。"),
    ("R214", 0,  # round-label-ok
     "哨兵自願停機後不續跑三根因（DEF-200-560／561／562）回歸鎖：部分申報 0、全額歸主軌"
     "（主軌淨額未逾每輪上限）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 309,  # round-label-ok
     "DEF-200-564／565 雙駕駛回歸鎖：test_context_budget_guard.py／test_sentinel_tick_e2e_r145.py "
     "擴充，申報至軌上限；見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md〈八〉。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P2 第二段驗收測試回歸鎖：回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌"
     "（主軌超額由主控名冊例外承接）；見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P2 收尾單人窗口（ruff／E501 存量行修、名冊列）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P2 收尾修復棒一（AT-240-2-E-3 抽樣、OBS-SI-261 測試）：回歸鎖軌本輪已申報至"
     "上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P2 SCG-4 一審修復棒二（D-01～D-10、verify --json）：回歸鎖軌本輪已申報至"
     "上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 0,  # round-label-ok
     "P2 push 後收斂（AT-235-1-E-2 (c) 執行緒競態子案）：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P3 實作與 SCG-4 修復棒（新鎖檔與 R134 同步站點）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving 收尾單人窗口（完備性稽核 G-01／G-02／G-06／G-12 修法的回歸鎖）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "掌舵者 2026-10-26 T1 收尾單人窗口（開場偵測機械化與帳本歸零的根層修法）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "議題中心 SCG-4 收尾單人窗口 2026-10-27（兩支新測試檔入基準表）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "無人續跑 harness 上限修復 2026-10-31（DEF-200-574／575 回歸鎖）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "收尾常態規則的機械物 2026-11-01（check_pending_handoff.py 回歸鎖）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P4 自動演化排程實作收尾 2026-11-09（新鎖檔與同步站點）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P4 收尾單人窗口 2026-11-09 根層全套實跑的鎖修法（TCS-P4 D-IMP-7）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P4 OS 任務真機首跳的修法 2026-11-09（TCS-P4 D-IMP-9）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "議題中心效能 AT 估計量改子行程 CPU 秒數 2026-11-09（TCS-IssueCenter 勘誤五）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P5 頂尖專家四問審視實作 2026-11-10（TCS-P5）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P4 真機缺陷 2026-11-10（TCS-P4 D-IMP-11）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "首個真實無人運轉的研究來源副本修正 2026-11-10（TCS-P4 D-IMP-12、TCS-P5 勘誤十一）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "P6 研究來源單一化與歷史缺陷反事實回測 2026-11-10（TCS-P6）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SCG-4 一審 P2 修正 2026-11-10（TCS-P6）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "推送閘門 ruff 修正 2026-11-10（TCS-P6）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "OBS-SI-383／382 修正 2026-11-10（TCS-P6）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "OBS-SI-384 修正 2026-11-10（TCS-P6）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 核准流程 UI 化第一波收尾（TCS-P7）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 資安審查修復收尾（TCS-P7 勘誤三）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 資安複審與 SCG-4 修復收尾（TCS-P7 勘誤三 E-29～E-47）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 勘誤 E-48～E-52 對號（git 設定三類鍵）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 安全複審 R3 修復（TCS-P7 勘誤 E-53～E-62）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "SelfImproving P7 收斂輪（TCS-P7 勘誤 E-65～E-71）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "sessionctl 第一段與第一波推送守門跨平台修復："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "CI 根因修復與獨立 QA 缺口補測："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "sessionctl 第二段（交接包、名冊、成本閘、模型建議、hook 面）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "Token 浪費（冷續閘、收斂閘、快層先行、浪費帳探針）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "額度配速（窗內配速床、趕工戳記）："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "獨立 QA 存活突變補測："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "額度閘三缺陷修復回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "tools/tests 跨機分片回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "DEF-AC-041 的測試："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "額度自願停工續航 park 回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok
     "背景子代理監督／封存／轉送／半路停工回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r217a9
     "R217 工作推進軸期 A 收尾回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218bs1
     "R218-B 副作用隔離 S1 回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218bs5
     "R218-B 副作用隔離 S5 回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218bs2
     "R218-B 副作用隔離 S2 回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218clos1
     "R218 本批收尾回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218fix4
     "DEF-200-645 沙箱居所圍籬防回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218w19b
     "W11b 短窗判準與 FIX5 跨平台測試修正回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218fix6
     "W20-FIX6 skip 天花板與 handoff spawn 決定性回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218w6
     "W6：park 等待期間額度提前恢復到點回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218close2
     "CLOSE2：--pace QUOTAWALL_PLAN 行回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218w5
     "W5：換手決策表與 M-C 量測回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218w5fix
     "W5FIX：整份檔斷言缺席改 AST 判定與站點釘表登記："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218hyg1
     "HYG1：worktree 副本汙染掃描與沙盒 git 背景維護的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218d649
     "D649：leak_fence 真 driver 重排豁免回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk1
     "FLK1：statusline smoke 慢機器回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218close3
     "CLOSE3：hook 晚於牆鐘的砍樹回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpqv
     "WP-QV：額度唯一權威判決回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk2
     "FLK2：FRESH 選路交接包不碰真端點／真排程的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpac
     "WP-AC：換帳號偵測與舊帳號標記作廢回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk3
     "FLK3：E2E 子行程在無 UTF-8 模式的父環境下仍輸出可解碼 stderr 的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk4
     "FLK4：T① 分支與 --json 判決不依宿主平台（stderr 尾行不擾判決）的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpci
     "WP-CI：ci_wait 排隊逾時分類與重跑上限回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk5
     "FLK5：逾時砍樹測試等到孫行程心跳才砍、不跟牆鐘賽跑的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk5b
     "FLK5 二次：只有被測的探針吃 2 s 逾時、瞬間步驟改吃寬限的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpsw2
     "WP-SW 第四棒：REQ-CTL-59 連動面 AT-CTL-142～145 的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpsw3
     "WP-SW 合入窗口：DEF-200-663／664 修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpmg
     "WP-MERGE：自動駕駛合入管線 AT 與 DEF-200-665／666 修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk7
     "FLK7：DEF-200-668 run_died 真行程 E2E 殺序修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk8
     "FLK8：DEF-200-669 真載具 E2E 沙盒 venv 修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpmgd
     "WP-MERGE-D：DEF-200-671～675 合入管線首戰缺陷的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk9
     "FLK9：DEF-200-670 watch 額度閂鎖同鍵連發修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218flk10
     "FLK10：DEF-200-677 root-infra-ci 分片的 workflow 結構鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpmge
     "WP-MERGE-E：合入管線基線空轉修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpe1
     "WP-E1：全功能 E2E 覆蓋率機制的 CI 鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218oirseal
     "OIR 判讀接 realverify 帳列封印的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218sentgc
     "DEF-200-681 舊哨兵 GC 存取被拒的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218aclowner
     "DEF-200-681 真寫入驗收案例的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218mgleg
     "DEF-200-684 合入範圍 stdin 漏 repin 提交的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218kwfix
     "DEF-200-682 RV-KW8／RV-W6 案例缺陷修復的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218mcpoff
     "DEF-200-685 RV-W6 沙盒連接器賽跑的回歸鎖："
     "回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌（由 R214 名冊列承接）；"
     "見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218wpqm
     "DEF-200-688 補量名額範圍回歸鎖：回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌"
     "（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218vwipe
     "DEF-200-702 junction 穿透刪除回歸鎖：回歸鎖軌本輪已申報至上限，本列申報 0、全額歸主軌"
     "（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218as1
     "DEF-200-691 AutoSwitch AS-1 決策核心回鎖：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218supg
     "DEF-200-690 WP-SUP-G AskUserQuestion 閘回歸鎖：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218landint
     "兩分支整合 squash 的本檔自身漂移：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218zgbp
     "零守衛裸 python 站點登記：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218hc
     "DEF-200-691 交接封存量測 repo 根可注入的回歸鎖：回歸鎖軌本輪已申報至上限，本列申報 0、"
     "全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md 尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218qh
     "額度判決同源（park 帶逐字稿、watch 閂鎖只計子代理）的回歸鎖：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok r218xplat
     "AutoSwitch 測試跨平台正確性（平台與時區改成測試輸入）的回歸鎖：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok e2ep4
     "P4 無人行程額度取數具名原因的回歸鎖：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok wp71s4u
     "RV-WP71 S4U 無人身分額度取數載具自測：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok oi026lane
     "重釘草稿前綴長度不多算一列的回歸鎖：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok oi027lane
     "CI 才現形的三個測試平台假設修正：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok oi033lane
     "CI 三紅與舊視窗關閉修復的回歸斷言：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok cicloselane
     "推送後 CI 紅閉環 AT 全集：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok cirepairlane
     "CI 紅閉環合入前修復：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok quotaseamlane
     "switchplan 測試額度縫隔離：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok rosterfencelane
     "額度圍籬測試隔離真名冊：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok wave1lane
     "第一波三包整合（暫存根、交接指路句、watch 門檻）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok oldwinnotiflane
     "舊窗認得 user 型完成通知（OI-20261209-022）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok oldwinqalane
     "舊窗完成通知 QA 邊界測試（OI-20261209-022 F2）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok acktestfencelane
     "ack 測試隔離 oldwin.on_ack（OI-20261209-023）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok integ3lane
     "三支收尾分支合併後單次重釘（OI-20261209-011／013、OI-20261210-002）："
     "回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok e2ererunlane
     "合入後重跑 11 案分診載具修復（OI-20261210-002 續）：回歸鎖軌本輪已申報至上限，"
     "本列申報 0、全額歸主軌（由 R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings.md "
     "尾端 R214 標記行。"),
    ("R214", 0,  # round-label-ok obsarchivelane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok sysfileguardlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok cidetectgaplane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok cidetectgapfixlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok leansubagentlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ci2bcontainerlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ci2brepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok p2thetarepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok watchoverrunstartlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok rv71repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok rv4756repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok rv5372repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok rv47cellrepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok lt010repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok wp71s4urepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ciwaitcaprepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok helmlandrepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok qwb1repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok qwb2repinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok cihealrepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ctrepinlane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok cirepin171lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ct3repin172lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ct3repin173lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ct5repin174lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ci029repin175lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok ci029repin176lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok int1repin177lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok oi031repin178lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
    ("R214", 0,  # round-label-ok oi001repin181lane
     "回歸鎖軌已滿，申報 0、全額歸主軌（R214 名冊列承接）；見 CrossPlatform_R145_Scan_Findings。"),
)

#: 生效輪次＝落地輪（R116）之後的下一輪。**只准調大**——它閘的是一條**減免軌**： round-label-ok
#: 輪號 ≥ 本值才享有「回歸鎖軌淨額不算進款(10)(11)」這個減免，調小＝把減免向更早的
#: 輪次追溯延伸＝追溯放寬（三審 A2 訂正：上一版誤把它與課稅軌類常數共用「只准調小」，
#: 極性抄反——`_NET_DELTA_ACCOUNTING_SINCE` 那種課稅軌調小才是更嚴，本常數相反）。
_REGRESSION_LANE_SINCE = 117
_FROZEN_REGRESSION_LANE_SINCE = 117

#: D-6 回歸鎖軌單輪上限：落地時實測填入、只准往下改（取值史料見 R213 證據檔附錄 A）。 round-label-ok
_REGRESSION_LANE_ROUND_CAP = 309
_FROZEN_REGRESSION_LANE_ROUND_CAP = 309

#: 形狀照抄 `_REPIN_APPROVED_ROUND_OVERAGE`（誤課稅的具名出口）：空表起始，只有指名
#: 輪號＋精確淨額＋≥20 字理由才赦免，其餘一律原判準阻擋。
_REGRESSION_LANE_APPROVED_OVERAGE: dict[str, tuple[int, str]] = {
    "R145": (392, (  # round-label-ok：四方複審核准的一次性例外，非帳本追蹤輪號
        "四方記帳複審核准 DEF-200-275 第六輪一次性例外（SA／SD／QA APPROVE；Architect 指名把 35"
        "6 行新判準能力鎖檔移出本軌後 APPROVE）：本輪為四方複審 REJECT→D17～D25 修復→修後複審全"
        " APPROVE 的收斂輪，結案回歸鎖淨額仍超過軌上限 309；Dev-Trim 已搬 87 行史料進證據檔為可"
        "搬遷上限。一次性收斂優於放寬上限本體，lane_split_problems() 判準邏輯與 _REGRESSION_LAN"
        "E_ROUND_CAP 數字本輪一個字未動，本表只涵蓋本輪這一個精確淨額，往後任何一輪照原判準阻擋"
        "。紀錄見 docs/06_quality/CrossPlatform_R145_Scan_Findings.md §3.1。"
    )),
    "R148": (393, (  # round-label-ok：四方複審核准的一次性例外，非帳本追蹤輪號
        "四方獨立審查（Architect/SA/SD/QA）核准 DEF-200-274 第十輪一次性例外：本輪四支回歸鎖檔"
        "（D2 兩支平行回歸鎖＋D1 拆分回歸鎖＋包 C 近界回歸鎖＋修 2 ci-gate 允許清單回歸鎖）皆為"
        "四方本輪覆核第九輪產出後點名要修的真缺陷所需的驗收測試，全數屬回歸鎖性質、無可裁切為"
        "功能軌，淨額 393 超過軌上限 309。一次性收斂優於放寬上限本體或虛報分類，"
        "lane_split_problems() 判準邏輯與 _REGRESSION_LANE_ROUND_CAP 數字本輪一個字未動，本表"
        "只涵蓋本輪這一個精確淨額，往後任何一輪照原判準阻擋。紀錄見 "
        "docs/06_quality/CrossPlatform_R145_Scan_Findings.md〈第十輪附記〉。"
    )),
}
_REGRESSION_LANE_APPROVED_OVERAGE_MAX_ENTRIES = 2
_REGRESSION_LANE_APPROVED_OVERAGE_MIN_REASON_LEN = 20

#: 款「軌別未申報」的明文出口：主表某輪淨額 > 0 而回歸鎖軌表無對應列時，允許在**主表**
#: 那一列的理由欄寫這個字面標記，宣告該輪全額歸功能軌（不必為淨額 0 的規律結案輪
#: 硬擠一列進 `_REGRESSION_LANE_LOG`）。申報是強制的，不是選填——見 §1.5 第四道套利門。
_LANE_FULL_FUNCTIONAL_TOKEN = "[全額功能軌]"


def _regression_lane_cap_basis() -> tuple[str, int]:
    """D-6 取值基準——回傳撐起 `_REGRESSION_LANE_ROUND_CAP` 的那一列（證明非憑空取數）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§6。"""
    row = next((r for r in _GUARD_LINES_REPIN_LOG if r[0] == "R97" and r[3] == 309), None)
    # N-4（SA 鏡登記，未修）：本分支缺合成注入紅側測試——cap 貼線故延後，收尾窗口再評。
    if row is None:
        raise AssertionError("[cap 基準失蹤] _GUARD_LINES_REPIN_LOG 找不到取值基準（R97 "
                             "那一列）——cap 基準浮動，須重新實測取值並同步更新本函式與常數")
    return row[0], row[3]




def net_cap_for_round(no: int, schedule: Sequence[tuple[int, int]] | None = None) -> int:
    """輪號 `no` 當時在位的單輪淨額上限（表為輪號遞增；早於第一列者沿用第一列）。"""
    table = _REPIN_NET_CAP_SCHEDULE if schedule is None else schedule
    cap = table[0][1]
    for since, value in table:
        if no >= since:
            cap = value
    return cap


def net_cap_schedule_problems(
    schedule: Sequence[tuple[int, int]] | None = None,
    frozen: Sequence[tuple[int, int]] | None = None,
) -> list[str]:
    """分段上限表的形狀鎖（空＝通過）：append-only、輪號遞增、上限只准遞減。

    WHY 三條缺一不可：少了 append-only，把 `(84, 5400)` 就地改成 `(84, 99999)` 就能讓
    款(10) 對整段歷史失效；少了輪號遞增，`net_cap_for_round()` 的「末列在位」語意不成立；
    少了只准遞減，追加一列更寬的上限＝放寬，而那是純量後設鎖擋不到的地方。
    """
    table = list(_REPIN_NET_CAP_SCHEDULE if schedule is None else schedule)
    base = list(_FROZEN_REPIN_NET_CAP_SCHEDULE if frozen is None else frozen)
    problems: list[str] = []
    if table[:len(base)] != base:
        problems.append(
            f"[上限表被改寫] 前 {len(base)} 列已不等於簽入的凍結基準 {base}"
            f"（實得 {table[:len(base)]}）——本表 append-only：下修請**追加**一列"
            "（新輪號＋更小的上限）。改寫既有列＝回頭改變已收輪次當時受判的尺，"
            "而那些輪次的稽核列受款(7) 指紋保護、補不回來")
    for (r0, c0), (r1, c1) in zip(table, table[1:]):
        if r1 <= r0:
            problems.append(
                f"[上限表輪號未遞增] R{r0} 之後又出現 R{r1}——`net_cap_for_round()` "
                "靠順序決定「誰在位」，輪號不遞增時最後一列的語意不成立")
        if c1 > c0:
            problems.append(
                f"[上限表被放寬] R{r1} 的上限 {c1} 大於前一段的 {c0}——本表只准遞減。"
                "追加更寬的上限＝取消「重釘要付代價」（R84 ARCH-01），而它繞過的正是"
                "`_FROZEN_REPIN_ROUND_NET_CAP` 那道只看純量的後設鎖")
    return problems


#: R84 F3/A-03：現行上限的到期義務（R85 起每次兌現就地重新武裝下一段）。機制：稽核痕跡
#: 出現輪號 ≥ `_REPIN_NET_CAP_DUE_ROUND` 而上限未降到 `_REPIN_NET_CAP_DUE_TARGET` 以下即紅；
#: 出口＝往 `_REPIN_NET_CAP_SCHEDULE` 追加更小上限（刻意不留延期參數）。立案理由、步伐遞減
#: 設計（5400→3200 起）與 R89 互斥推導全文搬至
#: CrossPlatform_R97_Scan_Findings.md〈到期義務與重新武裝 WHY〉節；R101 起歷次兌現的 round-label-ok
#: 逐段沿革搬至 CrossPlatform_Guard_Line_History.md〈到期義務兌現沿革〉節。
#: R113～R182 兌現沿革見 Guard_Line_History.md〈到期義務兌現沿革〉R184 搬遷追加小節 round-label-ok
#: R184～R212 兌現沿革：史料見 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈九〉L10。
#: R214 兌現（(214, 515)、重新武裝 216／514）：CrossPlatform_R214_Sentinel_GracefulHalt_Evidence.md
_REPIN_NET_CAP_DUE_ROUND = 216  # round-label-ok：到期輪＝兌現輪+2（lookahead 判準的活體對照）
_REPIN_NET_CAP_DUE_TARGET = 514  # 步伐 1，嚴格低於 cap 515（本輪重新武裝） round-label-ok

#: DEF-200-121：到期輪自身的後設鎖——`_REPIN_NET_CAP_DUE_ROUND` 只准落在「最近稽核輪
#: ＋ lookahead」以內（歷史母體 85..113 的到期輪一律＝上一次兌現輪 +2）。可延期的到期日
#: 不是到期日：帳本注入實測「到期輪改 9999 紅 0」＝款(12) 的 `live_round >= due_round`
#: 永假、靜默熄滅，而同檔逐字宣稱「刻意沒有『延期』參數」。lookahead 自身 shrink-only。
_REPIN_DUE_ROUND_MAX_LOOKAHEAD = 2
_FROZEN_REPIN_DUE_ROUND_MAX_LOOKAHEAD = 2

#: R85：款(11)／ADR-XPLAT-002 §8.1 item 15「必須出現一次淨額 ≤ 0」的到期輪，搬成具名常數
#: 理由同上（義務要能被看見、要有到期時點；`DEF-101-757`）。只准往前挪（更早到期＝更嚴），
#: 刻意不留延期參數。沿革（此前寄生在斷言裡且一度誤寫「已達成」）全文搬至
#: CrossPlatform_R97_Scan_Findings.md〈淨減法到期輪沿革 WHY〉節。
_NET_SUBTRACTION_DUE_ROUND = 86

_DELETION_CLAIM_RE = re.compile(r"刪(?:除|掉)?\s*(\d+)\s*行")
_NOT_NET_SUBTRACTION_TOKEN = "[非淨減法輪]"
_PER_FILE_LIST_RE = re.compile(r"CrossPlatform_R\d+_\w+\.md")

#: R80 二審（NEW-SA2-01＝QA2-N2）：文件側累積總量對帳的三個常數與掃描面，判準本體見
#: `doc_guard_total_problems()`。標記形態＝「冒號後綴＋輪號」住 HTML 註解（R84 ZT-04 收窄，
#: 治假紅：`ADR-XPLAT-006`／`R83_HANDOFF.md` 指路散文曾被誤判 `[形態不符]`，收窄後假紅
#: 4→0）。收窄前後對照與擴面前置量測全文搬至
#: CrossPlatform_R97_Scan_Findings.md〈文件總量標記形態 WHY〉節。
_GUARD_TOTAL_DOC_MARK = "guard-total:"
_GUARD_TOTAL_MARK_RE = re.compile(r"<!--\s*guard-total:(R\d+)\s*-->")
#: R85 訂正：正則原本只認 `+`，讓淨減法輪的負淨額宣稱結構上讀不出三元組（判準預設「總量
#: 只會長大」，正是 M1 要消滅的假設）。符號進 group(3)、數值進 group(4)；`−`（U+2212）一併收。
_GUARD_TOTAL_TRIPLE_RE = re.compile(
    r"(\d{4,6})\s*→\s*(\d{4,6})\D{0,16}([-+−])\s*(\d{1,6})")


def guard_total_triple(mo: re.Match[str]) -> tuple[int, int, int]:
    """`(起點, 總量, **帶號**淨額)`——符號與數值分屬兩個 group，此處是唯一的組回處。"""
    return (int(mo.group(1)), int(mo.group(2)),
            int(mo.group(4)) * (-1 if mo.group(3) in "-−" else 1))
#: 兩份：計畫書（人讀的結論）與掃描發現文件（逐檔清單的家）。**兩邊都要有**——
#: 只有一邊時，刪掉那一邊就等於關掉本判準。
_GUARD_TOTAL_DOC_MIN_SITES = 2
#: R84 ZT-04 擴面立案與 F3/B-2 訂正（ADR 面已移除——ADR-XPLAT-006 合成語料結構上永遠
#: 咬不到）：交棒書那一半改由不靠標記的款(5) 真正接手（`handoff_guard_total_problems()`）。
#: 訂正沿革全文搬至 CrossPlatform_R97_Scan_Findings.md〈文件總量掃描面訂正 WHY〉節。
_GUARD_TOTAL_DOC_GLOBS = (
    "docs/04_planning/AutoSDD_improving_*.md",
    "docs/06_quality/CrossPlatform_R*_Scan_Findings.md",
    "docs/04_planning/R*_HANDOFF.md",
)

#: 交棒書檔名裡的輪號——款(5) 靠它把「這份文件在講哪一輪」變成可判的事實，
#: 而不是靠人記得標記。`R84_HANDOFF.md` ⇒ 84。
_HANDOFF_ROUND_RE = re.compile(r"(?:^|/)R(\d+)_HANDOFF\.md$")
#: 款(5) 的生效輪次。**不追溯**，理由同款(9)(10)：實查 `R74`~`R82` 九份交棒書內
#: 三元組數＝0（一個護欄層數字都沒寫過），追溯等於要求回頭替九份史料補寫一個當年
#: 根本不存在的欄位；而 `R83` 是第一份自己寫出三元組的交棒書（也正是自陳「沒人在守」
#: 的那一份）⇒ 生效點取 83，今天 R83／R84 兩份皆已相符，假紅存量 0。
_HANDOFF_RECONCILE_SINCE = 83

#: 逐檔漂移的容忍筆數（R79 收斂包）。**釘 0，且沒有理由留餘裕**——重釘時
#: `--print-guard-lines` 會把整張表逐檔照貼，餘裕只會替下一次「淨額為零的 A 減 B 增」
#: 預先開門，而那個對調正是 R79 在乾淨 HEAD 上實測到的既成事實（三支檔失真、閘門全綠）。
_GUARD_LINE_DRIFT_TOLERANCE = 0

#: **凍結前綴**的長度與內容指紋——把 append-only 由散文變成機械事實：前綴內任何一列被
#: 改寫，指紋當場不同；追加新列不動前綴。為何「固定長度前綴」而非「除最後一列外」、
#: `_REPIN_LOG_MAX_UNFROZEN_TAIL` 尾端寬限窗口的設計全文搬至
#: CrossPlatform_R97_Scan_Findings.md〈凍結前綴指紋設計 WHY〉節。兩個值皆由
#: `--print-guard-lines` 印出。
_REPIN_LOG_FROZEN_PREFIX_LEN = 548
_REPIN_LOG_MAX_UNFROZEN_TAIL = 1
_REPIN_LOG_HISTORY_SHA256 = (
    "b631f9fd8649c6591b33ffe34bb0e7fbf7daf726c36ab1e6db4822977607257b")


def repin_log_history_digest(
    log: Sequence[tuple[str, int, int, int, str]], prefix_len: int
) -> str:
    """稽核痕跡**前 `prefix_len` 列**內容的指紋（append-only 的機械面）。

    **追加一列是每輪的正常動作，改寫既有列不是**——前綴長度固定，追加時本指紋不變
    （零維護成本）；一旦有人動到前綴內任何一列的任何欄位（改數字、改理由、把兩列合併
    成一列、把整段歷史刪掉只留一列），指紋當場不同。

    用 `repr` 而不是自訂分隔字串：理由欄本身含全形標點與換行，任何自訂分隔符都可能
    在未來某列的理由裡出現而讓兩張不同的表算出同一個指紋（本 repo 對「分隔符碰撞」
    已有判例）。`repr` 對 `tuple[str, int, int, int, str]` 是無歧義且跨版本穩定的。
    """
    return hashlib.sha256(repr(tuple(log[:prefix_len])).encode("utf-8")).hexdigest()


#: R-10（收斂波機制缺口）：`[歷史被改寫]` 只驗「指紋是否等於 `log` 現況」——資料與
#: 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§7。
_FROZEN_PREFIX_REWRITE_LEDGER: tuple[tuple[str, str, str, str], ...] = (
    ("R99", "9106b9c01f1c", "23c0e49b2c63", "DEF-101-561"),
    ("R100", "23c0e49b2c63", "423d63fddc0a", "DEF-200-042"),
    # R101～R103 七列接鏈列旁註（逐列沿革）搬至 Guard_Line_History_2.md〈R211 淨減法搬遷〉§1。
    ("R101", "423d63fddc0a", "44008855c9e8", "DEF-200-208"),
    ("R102", "44008855c9e8", "c44b6a066da8", "DEF-200-204"),
    ("R102", "c44b6a066da8", "605806a0d4aa", "DEF-200-218"),
    ("R102", "605806a0d4aa", "23b5b6fcc0a2", "DEF-200-207"),
    ("R102", "23b5b6fcc0a2", "cb643af00b7a", "DEF-200-219"),
    ("R102", "cb643af00b7a", "bc7080dcd3f2", "DEF-200-220"),
    ("R103", "bc7080dcd3f2", "b698a52087af", "DEF-200-221"),
    # R104～R173 旁註：史料見 CrossPlatform_R212_WakeChain_EnvLayer_Evidence.md〈九〉L7／L8／L9。
    ("R104", "b698a52087af", "967b8b322da4", "DEF-200-223"),
    ("R105", "967b8b322da4", "cae90354814a", "DEF-200-224"),
    ("R105", "cae90354814a", "763624f17dde", "DEF-200-202"),
    ("R105", "763624f17dde", "a520bdcef8b7", "DEF-200-202"),
    ("R105", "a520bdcef8b7", "a64463e662c1", "DEF-200-202"),
    ("R106", "a64463e662c1", "76bb05948f27", "DEF-101-561"),
    ("R106", "76bb05948f27", "026523f64c92", "DEF-101-752"),
    ("R106", "026523f64c92", "6d3be18839b6", "DEF-101-752"),
    ("R107", "6d3be18839b6", "b42d19e1db20", "DEF-200-166"),
    ("R107", "b42d19e1db20", "abd0dc217e2b", "DEF-200-141"),  # B2/B3 措辭與指針訂正（2026-08-28）
    ("R108", "abd0dc217e2b", "21c85dff06f9", "DEF-200-230"),
    ("R108", "21c85dff06f9", "4e0397833463", "DEF-200-233"),
    ("R109", "4e0397833463", "dc62ee5d1822", "DEF-101-747"),
    ("R109", "dc62ee5d1822", "42b28e14a0b8", "DEF-200-232"),
    ("R111", "42b28e14a0b8", "db3448c59433", "DEF-200-121"),
    ("R113", "db3448c59433", "369320d0f7f9", "DEF-200-211"),
    ("R113", "369320d0f7f9", "7301deef344e", "DEF-200-231"),
    ("R113", "7301deef344e", "4b6d79935d12", "DEF-200-236"),
    ("R114", "4b6d79935d12", "ea038ea6ff4e", "DEF-200-234"),
    ("R115", "ea038ea6ff4e", "4e5f11565d23", "DEF-200-239"),
    ("R115", "4e5f11565d23", "0c0aa4967799", "DEF-200-239"),
    ("R115", "0c0aa4967799", "9316ce4e91ed", "DEF-200-239"),
    ("R116", "9316ce4e91ed", "1bd8f0d4e396", "DEF-200-211"),
    ("R116", "1bd8f0d4e396", "a08e0c7043be", "DEF-200-211"),
    ("R117", "a08e0c7043be", "d16dc6498956", "DEF-200-234"),
    ("R117", "d16dc6498956", "f37361174a7f", "DEF-101-886"),
    ("R118", "f37361174a7f", "862ff00ae26d", "DEF-200-212"),
    ("R119", "862ff00ae26d", "7f11c682ae08", "DEF-200-240"),
    ("R119", "7f11c682ae08", "21bdbf9b9595", "DEF-200-240"),
    ("R119", "21bdbf9b9595", "4554dbed8bf5", "DEF-200-240"),
    ("R120", "4554dbed8bf5", "dc94d1a10d4f", "DEF-200-241"),
    ("R122", "dc94d1a10d4f", "7d9eb06de5a7", "DEF-200-222"),
    ("R123", "7d9eb06de5a7", "4ec1e958f341", "DEF-200-205"),
    ("R126", "4ec1e958f341", "faddc843e042", "DEF-200-241"),
    ("R127", "faddc843e042", "a4b92fe15365", "DEF-200-133"),
    ("R129", "a4b92fe15365", "1bff7d5bf52e", "DEF-200-266"),
    ("R130", "1bff7d5bf52e", "79ab4a9a386e", "DEF-200-266"),  # round-label-ok
    ("R131", "79ab4a9a386e", "3a6d5d17cd32", "DEF-200-272"),  # round-label-ok
    ("R131", "3a6d5d17cd32", "1d5bb6d4bec1", "DEF-200-272"),  # round-label-ok
    ("R131", "1d5bb6d4bec1", "2b2619269538", "DEF-200-272"),  # round-label-ok
    ("R132", "2b2619269538", "60a3d5bf721b", "DEF-200-272"),  # round-label-ok
    ("R133", "60a3d5bf721b", "b7448766903c", "DEF-200-274"),
    ("R134", "b7448766903c", "e069a86b7750", "DEF-200-274"),
    ("R134", "e069a86b7750", "5f040dde89da", "DEF-200-274"),
    ("R135", "5f040dde89da", "1e3073cee390", "DEF-200-274"),
    ("R136", "1e3073cee390", "08ffdc430461", "DEF-200-274"),
    ("R137", "08ffdc430461", "6843feaf786c", "DEF-200-274"),
    ("R138", "6843feaf786c", "7b88d4c61478", "DEF-200-274"),
    ("R139", "7b88d4c61478", "7f78df45354f", "DEF-200-274"),
    ("R140", "7f78df45354f", "d27ba8c13f10", "DEF-200-274"),
    ("R141", "d27ba8c13f10", "6f595278360c", "DEF-200-274"),
    ("R142", "6f595278360c", "b97e86a790f0", "DEF-200-277"),
    ("R143", "b97e86a790f0", "7bd3af08e2e2", "DEF-200-275"),
    ("R143", "7bd3af08e2e2", "3d5c464c7535", "DEF-200-275"),
    ("R143", "3d5c464c7535", "39ac03acd0f7", "DEF-200-278"),  # 同輪三度追加
    ("R144", "39ac03acd0f7", "19e2a68ac40e", "DEF-200-275"),
    ("R144", "19e2a68ac40e", "55ce75c14334", "DEF-200-281"),
    ("R144", "55ce75c14334", "846054db5d7e", "DEF-200-281"),
    ("R145", "846054db5d7e", "67af3c96e763", "DEF-200-275"),
    ("R146", "67af3c96e763", "a4aa9940f730", "DEF-200-275"),
    ("R146", "a4aa9940f730", "054135e143d6", "DEF-200-287"),
    ("R147", "054135e143d6", "f436d6837308", "DEF-200-274"),
    ("R148", "f436d6837308", "ca5dd474ef16", "DEF-200-274"),
    ("R149", "ca5dd474ef16", "d7d2f8f98dc8", "DEF-200-293"),
    ("R150", "d7d2f8f98dc8", "7c1770cb38ca", "DEF-200-297"),
    ("R151", "7c1770cb38ca", "0618d2c4affc", "DEF-200-301"),
    ("R152", "0618d2c4affc", "8b034cee4c63", "DEF-200-307"),
    ("R152", "8b034cee4c63", "038461e50767", "DEF-200-314"),
    ("R152", "038461e50767", "70959d5b8295", "DEF-200-314"),
    ("R153", "70959d5b8295", "ea0a3bfec58f", "DEF-200-289"),
    ("R154", "ea0a3bfec58f", "f62eab34f224", "DEF-200-320"),
    ("R155", "f62eab34f224", "96325f09b5d5", "DEF-200-315"),
    ("R156", "96325f09b5d5", "d1780bab5946", "DEF-200-324"),
    ("R157", "d1780bab5946", "b55177a84c3b", "DEF-200-325"),
    ("R158", "b55177a84c3b", "e402247cc758", "DEF-200-333"),  # round-label-ok
    ("R159", "e402247cc758", "3765b9dedf5d", "DEF-200-345"),  # round-label-ok
    ("R163", "3765b9dedf5d", "0bf86e99a2d2", "DEF-200-354"),  # round-label-ok
    ("R164", "0bf86e99a2d2", "8595fde4cf0b", "DEF-200-358"),  # round-label-ok
    ("R165", "8595fde4cf0b", "c4350df6e968", "DEF-200-359"),  # round-label-ok
    ("R166", "c4350df6e968", "cf1dc5dab8c1", "DEF-200-360"),  # round-label-ok
    ("R167", "cf1dc5dab8c1", "c570fe4d14e3", "DEF-200-362"),  # round-label-ok
    ("R168", "c570fe4d14e3", "62ff202f16a2", "DEF-200-363"),  # round-label-ok
    ("R169", "62ff202f16a2", "5b81821b1c27", "DEF-200-368"),  # round-label-ok
    ("R170", "5b81821b1c27", "c2bb8b8b1774", "DEF-200-373"),  # round-label-ok
    ("R170", "c2bb8b8b1774", "8ce188aa65a5", "DEF-200-373"),  # round-label-ok：同輪自身收斂再延伸
    ("R170", "8ce188aa65a5", "4db111b08259", "DEF-200-373"),  # round-label-ok：同輪收斂第三次延伸
    ("R170", "4db111b08259", "c20fa98dbe84", "DEF-200-373"),  # round-label-ok：同輪收斂第四次延伸
    ("R170", "c20fa98dbe84", "3e871dac4bef", "DEF-200-373"),  # round-label-ok：QA-2 修復批同輪延伸
    ("R170", "3e871dac4bef", "803652092c91", "DEF-200-373"),  # round-label-ok：QA-2 修復批收斂延伸
    ("R170", "803652092c91", "2615e5bdae9a", "DEF-200-373"),  # round-label-ok：QA-2 收斂延伸二
    ("R170", "2615e5bdae9a", "49c85ffd5794", "DEF-200-373"),  # round-label-ok：QA-2 收斂延伸三
    ("R170", "49c85ffd5794", "ee5d6d876535", "DEF-200-373"),  # round-label-ok：QA-2 收斂延伸四
    ("R171", "ee5d6d876535", "f3c556f6b43f", "DEF-200-382"),  # round-label-ok：本輪收尾
    ("R171", "f3c556f6b43f", "ecf46fb27335", "DEF-200-382"),  # round-label-ok：前綴延伸涵蓋全部列
    ("R172", "ecf46fb27335", "efc968920451", "DEF-200-389"),  # round-label-ok
    ("R172", "efc968920451", "0b2e73a520bb", "DEF-200-390"),  # round-label-ok：接鏈列自身漂移延伸
    ("R172", "0b2e73a520bb", "2bf9d536b2bd", "DEF-200-391"),  # round-label-ok：回歸鎖軌新列延伸
    ("R172", "2bf9d536b2bd", "3e14b8e6687d", "DEF-200-393"),  # round-label-ok：修復棒 H 收尾重釘
    ("R172", "3e14b8e6687d", "8fe3e9b2b142", "DEF-200-393"),  # round-label-ok：接鏈列造成二次重釘
    ("R173", "8fe3e9b2b142", "da9eafaf2c1c", "DEF-200-386"),  # round-label-ok
    ("R173", "da9eafaf2c1c", "40175f7507e8", "DEF-200-394"),  # round-label-ok：修復棒覆審
    ("R173", "40175f7507e8", "2948983719d7", "DEF-200-394"),  # round-label-ok：自身漂移列接鏈
    ("R173", "2948983719d7", "c4b8a80ea59c", "DEF-200-394"),  # round-label-ok：接鏈列自身收斂
    ("R173", "c4b8a80ea59c", "b76488c60116", "DEF-200-394"),  # round-label-ok：理由欄縮短
    ("R173", "b76488c60116", "9f8511c3b8d7", "DEF-200-394"),  # round-label-ok：接鏈列隨之收斂
    ("R173", "9f8511c3b8d7", "b76488c60116", "DEF-200-394"),  # round-label-ok：自身漂移列終值
    ("R174", "b76488c60116", "e8711dba8b90", "DEF-200-398"),  # round-label-ok
    ("R175", "e8711dba8b90", "6c1f308c28cf", "DEF-200-399"),  # round-label-ok
    ("R176", "6c1f308c28cf", "d6cb3c93f516", "DEF-200-316"),  # round-label-ok
    ("R176", "d6cb3c93f516", "439d33eed981", "DEF-200-316"),  # round-label-ok：C9 追加
    ("R177", "439d33eed981", "8f0be6de014b", "DEF-200-340"),  # round-label-ok
    ("R178", "8f0be6de014b", "81d395774077", "DEF-200-404"),  # round-label-ok
    ("R178", "81d395774077", "cd02c8559b6c", "DEF-200-406"),  # round-label-ok：第二次接鏈
    ("R180", "cd02c8559b6c", "747baab09344", "DEF-200-411"),  # round-label-ok
    ("R181", "747baab09344", "69ba8e55b356", "DEF-200-412"),  # round-label-ok
    ("R182", "69ba8e55b356", "400ca9669d68", "DEF-200-413"),  # round-label-ok
    ("R182", "400ca9669d68", "783155a15210", "DEF-200-417"),  # round-label-ok
    ("R183", "783155a15210", "bd1f875e0ceb", "DEF-200-420"),  # round-label-ok
    ("R184", "bd1f875e0ceb", "d5cf66772eef", "DEF-200-423"),  # round-label-ok
    ("R185", "d5cf66772eef", "61ea6814f294", "DEF-200-429"),  # round-label-ok
    ("R186", "61ea6814f294", "fab77716902f", "DEF-200-435"),  # round-label-ok
    ("R187", "fab77716902f", "46d7412f002f", "DEF-200-445"),  # round-label-ok
    ("R188", "46d7412f002f", "a2fe4b152479", "DEF-200-447"),  # round-label-ok
    ("R189", "a2fe4b152479", "c326e2f45237", "DEF-200-451"),  # round-label-ok
    ("R190", "c326e2f45237", "7747db3fd2bc", "DEF-200-197"),  # round-label-ok
    ("R190", "7747db3fd2bc", "22765c3a1d2f", "DEF-200-455"),  # round-label-ok
    ("R191", "22765c3a1d2f", "e5dd2c337e82", "DEF-200-460"),  # round-label-ok
    ("R192", "e5dd2c337e82", "8b3ab8b64522", "DEF-200-467"),  # round-label-ok
    ("R193", "8b3ab8b64522", "84991a4ce0d5", "DEF-200-474"),  # round-label-ok
    ("R194", "84991a4ce0d5", "4215caed3535", "DEF-200-481"),  # round-label-ok
    ("R195", "4215caed3535", "8f82574a3243", "DEF-200-483"),  # round-label-ok
    ("R196", "8f82574a3243", "7c1d18c28c25", "DEF-200-484"),  # round-label-ok
    ("R208", "7c1d18c28c25", "1e22b76a4c99", "DEF-200-506"),  # round-label-ok
    ("R209", "1e22b76a4c99", "715cab768f05", "DEF-200-129"),  # round-label-ok
    ("R210", "715cab768f05", "bcdb57dd180d", "DEF-200-207"),  # round-label-ok
    ("R211", "bcdb57dd180d", "d034314bdd87", "DEF-200-507"),  # round-label-ok
    ("R211", "d034314bdd87", "8fea64d22cb1", "DEF-200-504"),  # round-label-ok
    ("R211", "8fea64d22cb1", "c5585ef96d1a", "DEF-200-504"),  # round-label-ok
    ("R211", "c5585ef96d1a", "ba458f1260a8", "DEF-200-509"),  # round-label-ok
    ("R211", "ba458f1260a8", "f5cb9e3fe7d6", "DEF-200-519"),  # round-label-ok
    ("R212", "f5cb9e3fe7d6", "e62c2eaa57e5", "DEF-200-516"),  # round-label-ok
    ("R212", "e62c2eaa57e5", "73b11f302893", "DEF-200-520"),  # round-label-ok
    ("R212", "73b11f302893", "cff55af4647d", "DEF-200-525"),  # round-label-ok
    ("R213", "cff55af4647d", "c72c9866f024", "DEF-200-528"),  # round-label-ok
    ("R213", "c72c9866f024", "2b7836038cad", "DEF-200-530"),  # round-label-ok
    # SelfImproving P0 無專屬缺陷列（帳本不在本窗口射程）：DEF-200-208 取其一次性例外名冊義。
    ("R213", "2b7836038cad", "e62fdca93c26", "DEF-200-208"),  # round-label-ok
    ("R213", "e62fdca93c26", "94b2abd8d962", "DEF-200-208"),  # round-label-ok：同上借用
    ("R213", "94b2abd8d962", "e9d42da53f64", "DEF-200-208"),  # round-label-ok：同上借用（P1）
    ("R213", "e9d42da53f64", "1595ba4e48b1", "DEF-200-556"),  # round-label-ok：P1 SCG-4 修復棒
    ("R213", "1595ba4e48b1", "0934d5458c98", "DEF-200-557"),  # round-label-ok：P1 SCG-4 修復棒二
    ("R213", "0934d5458c98", "f6e06df858ee", "DEF-200-556"),  # round-label-ok：P1 SCG-4 修復棒三
    ("R213", "f6e06df858ee", "2f772d5818a4", "DEF-200-556"),  # round-label-ok：P1 SCG-4 修復棒四
    ("R214", "2f772d5818a4", "85c3fe9ea0f8", "DEF-200-560"),  # round-label-ok：哨兵自願停機後不續跑
    ("R214", "85c3fe9ea0f8", "7606583b3f19", "DEF-200-564"),  # round-label-ok：哨兵雙駕駛
    ("R214", "7606583b3f19", "61412437ff87", "DEF-200-559"),  # round-label-ok
    ("R214", "61412437ff87", "b60babae5d35", "DEF-200-559"),  # round-label-ok：P2 收尾單人窗口
    ("R214", "b60babae5d35", "c76955d381f9", "DEF-200-559"),  # round-label-ok：P2 收尾修復棒一
    ("R214", "c76955d381f9", "e8a68d165d9b", "DEF-200-559"),  # round-label-ok：P2 一審修復棒二
    ("R214", "e8a68d165d9b", "705f496e6a81", "DEF-200-559"),  # round-label-ok：P2 push 後收斂
    ("R214", "705f496e6a81", "e5c7b6f0ee13", "DEF-200-568"),  # round-label-ok：SelfImproving P3
    ("R214", "e5c7b6f0ee13", "90753ed79493", "DEF-200-563"),  # round-label-ok：SI 收尾
    ("R214", "90753ed79493", "84c9045eab47", "DEF-200-569"),  # round-label-ok：SI 收尾二
    ("R214", "84c9045eab47", "b7ba67f703cf", "DEF-200-570"),  # round-label-ok：議題中心收尾
    ("R214", "b7ba67f703cf", "852fb9348702", "DEF-200-573"),  # round-label-ok：帳本改 DB P0 收尾
    ("R214", "852fb9348702", "1399f078d45e", "DEF-200-575"),  # round-label-ok：harness 上限
    # 借用 DEF-200-573（同型：開著的 session 沒有人續跑）；本批的立案在 OBS 帳本、不在缺陷帳本。
    ("R214", "1399f078d45e", "cb5f7c64b61d", "DEF-200-573"),  # round-label-ok：收尾常態規則機械物
    # 同上借用 DEF-200-573；P4 的立案在 SelfImproving PRD 附錄 C.2 #21（T1 sid f1522ddb line 14）。
    ("R214", "cb5f7c64b61d", "0ba64df8e3a8", "DEF-200-573"),  # round-label-ok：SI P4 排程收尾
    # 同上借用 DEF-200-573；本列＝P4 收尾全套實跑的鎖修法（TCS-P4 §7.1 D-IMP-7）。
    ("R214", "0ba64df8e3a8", "4ad27e63abfb", "DEF-200-573"),  # round-label-ok：SI P4 D-IMP-7／8
    ("R214", "4ad27e63abfb", "b8748f1d8bd6", "DEF-200-573"),  # round-label-ok：SI P4 D-IMP-9
    ("R214", "b8748f1d8bd6", "77cfcc538405", "DEF-200-573"),  # round-label-ok：IC 勘誤五
    ("R214", "77cfcc538405", "8bd9097ead91", "DEF-200-573"),  # round-label-ok：SI P5 四問
    ("R214", "8bd9097ead91", "6928eea9f20c", "DEF-200-573"),  # round-label-ok：P4 D-IMP-11
    ("R214", "6928eea9f20c", "8931e02a2781", "DEF-200-573"),  # round-label-ok：P4 D-IMP-12
    ("R214", "8931e02a2781", "7be9528c22ec", "DEF-200-573"),  # round-label-ok：P6
    ("R214", "7be9528c22ec", "f562659be9f3", "DEF-200-573"),  # round-label-ok：P6 SCG-4 修正
    ("R214", "f562659be9f3", "e414fa20c42a", "DEF-200-573"),  # round-label-ok：P6 ruff 修正
    ("R214", "e414fa20c42a", "4c8ba4e0ad38", "DEF-200-573"),  # round-label-ok：OBS-SI-383
    ("R214", "4c8ba4e0ad38", "a1dbe474cb8b", "DEF-200-573"),  # round-label-ok：OBS-SI-384
    ("R214", "a1dbe474cb8b", "fec6239960b5", "DEF-200-573"),  # round-label-ok：SI P7
    ("R214", "fec6239960b5", "e884c69375af", "DEF-200-573"),  # round-label-ok：SI P7 資安修復
    ("R214", "e884c69375af", "798c74a0444a", "DEF-200-573"),  # round-label-ok：SI P7 資安複審
    ("R214", "798c74a0444a", "b6d21f13bbc3", "DEF-200-573"),  # round-label-ok：SI P7 勘誤對號
    ("R214", "b6d21f13bbc3", "b4683e58bf5e", "DEF-200-573"),  # round-label-ok：R3
    ("R214", "b4683e58bf5e", "d9c735a98ad9", "DEF-200-573"),  # round-label-ok：P7 收斂輪
    ("R214", "d9c735a98ad9", "078360ab6561", "DEF-200-580"),  # round-label-ok：sessionctl 第一段
    ("R214", "078360ab6561", "8a10cade41e9", "DEF-200-583"),  # round-label-ok：CI 修復
    ("R214", "8a10cade41e9", "9568a51dc704", "DEF-200-584"),  # round-label-ok：sessionctl 第二段
    ("R214", "9568a51dc704", "43e55f02b2bc", "DEF-200-586"),  # round-label-ok：ciwait 等待工具
    ("R214", "43e55f02b2bc", "09a73e82e42d", "DEF-200-587"),  # round-label-ok：Token 浪費
    ("R214", "09a73e82e42d", "8ab57ea0031c", "DEF-200-589"),  # round-label-ok：額度配速
    ("R214", "8ab57ea0031c", "4f8e48e47730", "DEF-200-589"),  # round-label-ok：QA 補測
    ("R214", "4f8e48e47730", "2bc6af6831be", "DEF-200-590"),  # round-label-ok：額度閘三缺陷
    ("R214", "2bc6af6831be", "d118c40c2214", "DEF-200-593"),  # round-label-ok：tools/tests 跨機分片
    ("R214", "d118c40c2214", "81641b927c60", "DEF-200-593"),  # round-label-ok：DEF-AC-041 safe.directory 測試
    ("R214", "81641b927c60", "21769bb93053", "DEF-200-594"),  # round-label-ok：額度停工續航 park
    ("R214", "21769bb93053", "05d437b2b95b", "DEF-200-597"),  # round-label-ok：背景子代理監督
    ("R214", "05d437b2b95b", "591cd46fa96b", "DEF-200-607"),  # round-label-ok：watch 測試額度隔離
    ("R214", "591cd46fa96b", "de089bc8a02a", "DEF-200-606"),  # round-label-ok：名冊認 TaskStop
    ("R214", "de089bc8a02a", "9e1b5538c133", "DEF-200-607"),  # round-label-ok：watch 圍籬收尾
    ("R214", "9e1b5538c133", "699e268c79b0", "DEF-200-608"),  # round-label-ok：負載平衡判準
    ("R214", "699e268c79b0", "99edc2d3ff94", "DEF-200-609"),  # round-label-ok：轉送前置排除 SI
    ("R214", "99edc2d3ff94", "881892d9d411", "DEF-200-610"),  # round-label-ok：verify 改量 CPU
    ("R214", "881892d9d411", "637b4c8dad81", "DEF-200-613"),  # round-label-ok：快取成本換窗
    ("R214", "637b4c8dad81", "bcc8f9827abd", "DEF-200-616"),  # round-label-ok：park 選路
    ("R214", "bcc8f9827abd", "d4fbfdf160c3", "DEF-200-617"),  # round-label-ok：自續跑不算交棒
    ("R214", "d4fbfdf160c3", "6c485cb85da7", "DEF-200-619"),  # round-label-ok：複審 P3 收尾
    ("R214", "6c485cb85da7", "166cd12ed3dc", "DEF-200-622"),  # round-label-ok：監督結果非錯誤
    ("R214", "166cd12ed3dc", "71669857899e", "DEF-200-631"),  # round-label-ok r217a9ledger
    ("R214", "71669857899e", "c964e562c427", "DEF-200-632"),  # round-label-ok r218bs1ledger
    ("R214", "c964e562c427", "9de605874ba4", "DEF-200-632"),  # round-label-ok r218bs5ledger
    ("R214", "9de605874ba4", "219eda6e0ad6", "DEF-200-632"),  # round-label-ok r218bs2ledger
    ("R214", "219eda6e0ad6", "47d7b7ffdd67", "DEF-200-638"),  # round-label-ok r218clos1ledger
    ("R214", "47d7b7ffdd67", "464bf30ccc49", "DEF-200-645"),  # round-label-ok r218fix4ledger
    ("R214", "464bf30ccc49", "e52133197c88", "DEF-200-645"),  # round-label-ok r218w19bledger
    ("R214", "e52133197c88", "d340f0beb0bf", "DEF-200-645"),  # round-label-ok r218fix6ledger
    ("R214", "d340f0beb0bf", "6c5466c35e07", "DEF-200-645"),  # round-label-ok r218w6ledger
    ("R214", "6c5466c35e07", "c2a4ed4811f6", "DEF-200-645"),  # round-label-ok r218c2ledger
    ("R214", "c2a4ed4811f6", "f9de0b342063", "DEF-200-645"),  # round-label-ok r218w5ledger
    ("R214", "f9de0b342063", "6492c64c509f", "DEF-200-645"),  # round-label-ok r218w5fixledger
    ("R214", "6492c64c509f", "c6cbbb8084d2", "DEF-200-648"),  # round-label-ok r218hyg1ledger
    ("R214", "c6cbbb8084d2", "b5f0de457d91", "DEF-200-649"),  # round-label-ok r218d649ledger
    ("R214", "b5f0de457d91", "7d82357e696b", "DEF-200-650"),  # round-label-ok r218flk1ledger
    ("R214", "7d82357e696b", "77a6d236ec9e", "DEF-200-651"),  # round-label-ok r218close3ledger
    ("R214", "77a6d236ec9e", "168a8a4fa7c1", "DEF-200-653"),  # round-label-ok r218wpqvledger
    ("R214", "168a8a4fa7c1", "2d525c178690", "DEF-200-654"),  # round-label-ok r218flk2ledger
    ("R214", "2d525c178690", "bb92b2fa5db6", "DEF-200-655"),  # round-label-ok r218wpacledger
    ("R214", "bb92b2fa5db6", "453bb2c358a1", "DEF-200-656"),  # round-label-ok r218flk3ledger
    ("R214", "453bb2c358a1", "648af6b20f1b", "DEF-200-657"),  # round-label-ok r218flk4ledger
    ("R214", "648af6b20f1b", "1a0f9639e844", "DEF-200-658"),  # round-label-ok r218wpciledger
    ("R214", "1a0f9639e844", "956c04480028", "DEF-200-659"),  # round-label-ok r218flk5ledger
    ("R214", "956c04480028", "1081e19d80c4", "DEF-200-659"),  # round-label-ok r218flk5bledger
    ("R214", "1081e19d80c4", "42b85c6e9654", "DEF-200-660"),  # round-label-ok r218wpswledger
    ("R214", "42b85c6e9654", "81b6487bd43d", "DEF-200-660"),  # round-label-ok r218wpsw2ledger
    ("R214", "81b6487bd43d", "c1cb0cb4987b", "DEF-200-663"),  # round-label-ok r218wpsw3ledger
    ("R214", "c1cb0cb4987b", "a4a22f716704", "DEF-200-665"),  # round-label-ok r218wpmgledger
    ("R214", "a4a22f716704", "6c48dc821d8e", "DEF-200-668"),  # round-label-ok r218flk7ledger
    ("R214", "6c48dc821d8e", "b2ae2731f39d", "DEF-200-669"),  # round-label-ok r218flk8ledger
    ("R214", "b2ae2731f39d", "7cd97b6ed399", "DEF-200-671"),  # round-label-ok r218wpmgdledger
    ("R214", "7cd97b6ed399", "b019e1ae883b", "DEF-200-670"),  # round-label-ok r218flk9ledger
    ("R214", "b019e1ae883b", "c0dd373c4481", "DEF-200-677"),  # round-label-ok r218flk10ledger
    ("R214", "c0dd373c4481", "2c4500cc0843", "DEF-200-678"),  # round-label-ok r218wpmgeledger
    ("R214", "2c4500cc0843", "af140922f9bf", "DEF-200-679"),  # round-label-ok r218wpe1ledger
    ("R214", "af140922f9bf", "a2c5c7cf56c2", "DEF-200-680"),  # round-label-ok r218oirsealledger
    ("R214", "a2c5c7cf56c2", "123a641ae96b", "DEF-200-681"),  # round-label-ok r218sentgcledger
    ("R214", "123a641ae96b", "66426d970e4c", "DEF-200-681"),  # round-label-ok r218aclownerledger
    ("R214", "66426d970e4c", "0d0f544e77a2", "DEF-200-684"),  # round-label-ok r218mgglegledger
    ("R214", "0d0f544e77a2", "719a74ef622f", "DEF-200-682"),  # round-label-ok r218kwfixledger
    ("R214", "719a74ef622f", "8cde984a66b8", "DEF-200-685"),  # round-label-ok r218mcpoffledger
    ("R214", "8cde984a66b8", "f66c9c231bf5", "DEF-200-687"),  # round-label-ok r218mcpoffledger
    ("R214", "f66c9c231bf5", "a6cb1324ded8", "DEF-200-688"),  # round-label-ok r218wpqmledger
    ("R214", "a6cb1324ded8", "25cfaf07334a", "DEF-200-649"),  # round-label-ok r218lfmainledger
    ("R214", "25cfaf07334a", "83501a180e5e", "DEF-200-702"),  # round-label-ok r218vwipeledger
    ("R214", "83501a180e5e", "c2edd59d45d3", "DEF-200-690"),  # round-label-ok r218wpsupmledger
    ("R214", "c2edd59d45d3", "bb93119c319a", "DEF-200-691"),  # round-label-ok r218as1ledger
    ("R214", "bb93119c319a", "db5695da03a0", "DEF-200-690"),  # round-label-ok r218as0bledger
    ("R214", "db5695da03a0", "9f6d50eb3147", "DEF-200-690"),  # round-label-ok r218supgledger
    ("R214", "9f6d50eb3147", "cf17c1a9abff", "DEF-200-691"),  # round-label-ok r218as2ledger
    ("R214", "cf17c1a9abff", "a7ec13fa823f", "DEF-200-691"),  # round-label-ok r218as3ledger
    ("R214", "a7ec13fa823f", "8a2b3858b4f3", "DEF-200-691"),  # round-label-ok r218asfixledger
    ("R214", "8a2b3858b4f3", "4f5138d90a75", "DEF-200-690"),  # round-label-ok r218qeledger
    ("R214", "4f5138d90a75", "8f5b52a3d31a", "DEF-200-691"),  # round-label-ok r218landintledger
    ("R214", "8f5b52a3d31a", "432ae66baba3", "DEF-200-691"),  # round-label-ok r218zgbpledger
    ("R214", "432ae66baba3", "3bacf8d890f9", "DEF-200-691"),  # round-label-ok r218hcledger
    ("R214", "3bacf8d890f9", "e402d8673508", "DEF-200-691"),  # round-label-ok r218qhledger
    ("R214", "e402d8673508", "6af50522efd0", "DEF-200-691"),  # round-label-ok r218xplatledger
    ("R214", "6af50522efd0", "66dd8fec1b6a", "DEF-200-688"),  # round-label-ok e2eintledger
    ("R214", "66dd8fec1b6a", "681161ec486f", "DEF-200-688"),  # round-label-ok e2ep4ledger
    ("R214", "681161ec486f", "be1494702781", "DEF-200-688"),  # round-label-ok wp71s4uledger
    ("R214", "be1494702781", "2755035d09ed", "DEF-200-703"),  # round-label-ok dsealholedger
    ("R214", "2755035d09ed", "584175089aa9", "DEF-200-703"),  # round-label-ok dsealqaledger
    ("R214", "584175089aa9", "8552a19ed990", "DEF-200-705"),  # round-label-ok padjuncledger
    ("R214", "8552a19ed990", "94a99c64b123", "DEF-200-706"),  # round-label-ok iw706ledger
    ("R214", "94a99c64b123", "3ea76c1c0dbe", "DEF-200-706"),  # round-label-ok iw706bledger
    ("R214", "3ea76c1c0dbe", "f3bd5dea3c9c", "DEF-200-706"),  # round-label-ok oi007ledger
    ("R214", "f3bd5dea3c9c", "55cb16598495", "DEF-200-706"),  # round-label-ok oi010ledger
    ("R214", "55cb16598495", "e9e621b173fc", "DEF-200-706"),  # round-label-ok oi011ledger
    ("R214", "e9e621b173fc", "f09a88d3b998", "DEF-200-706"),  # round-label-ok iw706cledger
    ("R214", "f09a88d3b998", "43b25dac4d4a", "DEF-200-593"),  # round-label-ok macshardledger
    ("R214", "43b25dac4d4a", "9f21ba887663", "DEF-200-706"),  # round-label-ok oi001ledger
    ("R214", "9f21ba887663", "e3a5ff6584c2", "DEF-200-702"),  # round-label-ok oi006ledger
    ("R214", "e3a5ff6584c2", "399f16e9fb4e", "DEF-200-702"),  # round-label-ok oi017ledger
    ("R214", "399f16e9fb4e", "d56741f90557", "DEF-200-706"),  # round-label-ok c1wireledger
    ("R214", "d56741f90557", "ffd03ebdb486", "DEF-200-706"),  # round-label-ok oi013ledger
    ("R214", "ffd03ebdb486", "a605b0adea8b", "DEF-200-706"),  # round-label-ok oi005ledger
    ("R214", "a605b0adea8b", "34c01235dcfc", "DEF-200-706"),  # round-label-ok oi016ledger
    ("R214", "34c01235dcfc", "b9d0577dc6f3", "DEF-200-706"),  # round-label-ok oi014ledger
    ("R214", "b9d0577dc6f3", "ba1824d0487f", "DEF-200-706"),  # round-label-ok oi019ledger
    ("R214", "ba1824d0487f", "5d214372c8a5", "DEF-200-706"),  # round-label-ok oi018ledger
    ("R214", "5d214372c8a5", "114ae6f4f0d5", "DEF-200-702"),  # round-label-ok oi024ledger
    ("R214", "114ae6f4f0d5", "12956d72d450", "DEF-200-706"),  # round-label-ok oi026ledger
    ("R214", "12956d72d450", "7a1f87631faf", "DEF-200-706"),  # round-label-ok oi027ledger
    ("R214", "7a1f87631faf", "c7852360413f", "DEF-200-706"),  # round-label-ok oi033ledger
    ("R214", "c7852360413f", "9e778f69dbb5", "DEF-200-586"),  # round-label-ok ciclosedger
    ("R214", "9e778f69dbb5", "b9bbd84fc7b4", "DEF-200-586"),  # round-label-ok cirepairledger
    ("R214", "b9bbd84fc7b4", "fb8d76d878a0", "DEF-200-586"),  # round-label-ok quotaseamledger
    ("R214", "fb8d76d878a0", "1998330e4cab", "DEF-200-586"),  # round-label-ok rosterfenceledger
    ("R214", "1998330e4cab", "5a195d85d5eb", "DEF-200-586"),  # round-label-ok wave1ledger
    ("R214", "5a195d85d5eb", "42b93fe76027", "DEF-200-586"),  # round-label-ok oldwinnotifledger
    ("R214", "42b93fe76027", "f5abe5d5936f", "DEF-200-586"),  # round-label-ok oldwinqaledger
    ("R214", "f5abe5d5936f", "eeb9be5bdfa1", "DEF-200-586"),  # round-label-ok acktestfenceledger
    ("R214", "eeb9be5bdfa1", "907d1908dad8", "DEF-200-586"),  # round-label-ok integ3ledger
    ("R214", "907d1908dad8", "654e25ba10fe", "DEF-200-586"),  # round-label-ok e2ererunledger
    ("R214", "654e25ba10fe", "1953ddaf4595", "DEF-200-586"),  # round-label-ok obsarchiveledger
    ("R214", "1953ddaf4595", "8530b7e87c88", "DEF-200-586"),  # round-label-ok sysfileguardledger
    ("R214", "8530b7e87c88", "6cf5defdd03d", "DEF-200-586"),  # round-label-ok cidetectgapledger
    ("R214", "6cf5defdd03d", "d1f7a3aed2b7", "DEF-200-586"),  # round-label-ok cidetectgapfixledger
    ("R214", "d1f7a3aed2b7", "c563275f2b1f", "DEF-200-586"),  # round-label-ok leansubagentledger
    ("R214", "c563275f2b1f", "d0de54b3376e", "DEF-200-586"),  # round-label-ok ci2bcontainerledger
    ("R214", "d0de54b3376e", "c7946f4d9f15", "DEF-200-586"),  # round-label-ok ci2brepinledger
    ("R214", "c7946f4d9f15", "4820abbb39b3", "DEF-200-586"),  # round-label-ok p2thetarepinledger
    ("R214", "4820abbb39b3", "98369d517945", "DEF-200-586"),  # round-label-ok wosledger
    ("R214", "98369d517945", "98e043f4b63d", "DEF-200-586"),  # round-label-ok rv71ledger
    ("R214", "98e043f4b63d", "a5d0bc983d73", "DEF-200-586"),  # round-label-ok rv4756ledger
    ("R214", "a5d0bc983d73", "bcb918555ace", "DEF-200-586"),  # round-label-ok rv5372ledger
    ("R214", "bcb918555ace", "9c9d4e94e130", "DEF-200-586"),  # round-label-ok rv47cellledger
    ("R214", "9c9d4e94e130", "3171444e356a", "DEF-200-586"),  # round-label-ok lt010ledger
    ("R214", "3171444e356a", "bf869de4ccc4", "DEF-200-586"),  # round-label-ok wp71s4uledger
    ("R214", "bf869de4ccc4", "784b1b6663e4", "DEF-200-586"),  # round-label-ok ciwaitcapledger
    ("R214", "784b1b6663e4", "b359e8521521", "DEF-200-586"),  # round-label-ok helmlandledger
    ("R214", "b359e8521521", "9df205fe2674", "DEF-200-586"),  # round-label-ok qwb1ledger
    ("R214", "9df205fe2674", "74b75adde94a", "DEF-200-586"),  # round-label-ok qwb2ledger
    ("R214", "74b75adde94a", "b1d085abbab4", "DEF-200-586"),  # round-label-ok cihealledger
    ("R214", "b1d085abbab4", "257abf3ee4ff", "DEF-200-586"),  # round-label-ok ctledger
    ("R214", "257abf3ee4ff", "a7159f0e5a3c", "DEF-200-586"),  # round-label-ok ciarch171ledger
    ("R214", "a7159f0e5a3c", "77fb5be614bd", "DEF-200-586"),  # round-label-ok ct3ledger172
    ("R214", "77fb5be614bd", "e08bab2fd709", "DEF-200-586"),  # round-label-ok ct3ledger173
    ("R214", "e08bab2fd709", "560e3e7018a9", "DEF-200-586"),  # round-label-ok ct5ledger174
    ("R214", "560e3e7018a9", "449f33157751", "DEF-200-586"),  # round-label-ok ci029ledger175
    ("R214", "449f33157751", "31885c929bab", "DEF-200-586"),  # round-label-ok ci029ledger176
    ("R214", "31885c929bab", "d1b3ad243f67", "DEF-200-586"),  # round-label-ok int1ledger177
    ("R214", "d1b3ad243f67", "db7145f4b541", "DEF-200-586"),  # round-label-ok int1ledger178
    ("R214", "db7145f4b541", "34ab3e56f209", "DEF-200-586"),  # round-label-ok oi031ledger179
    ("R214", "34ab3e56f209", "98bf916dc171", "DEF-200-586"),  # round-label-ok oi031ledger179b
    ("R214", "98bf916dc171", "76bd30d0dddc", "DEF-200-586"),  # round-label-ok oi015ledger180
    ("R214", "76bd30d0dddc", "07be70c4d284", "DEF-200-586"),  # round-label-ok oi001ledger181
    ("R214", "07be70c4d284", "264a70dabf79", "DEF-200-586"),  # round-label-ok oi003ledger182
    ("R214", "264a70dabf79", "d2ee8f3b1c7d", "DEF-200-586"),  # round-label-ok oi016ledger183
    ("R214", "d2ee8f3b1c7d", "8979b92c7b8e", "DEF-200-586"),  # round-label-ok oi016ledger184
    ("R214", "8979b92c7b8e", "edd5cd9012e9", "DEF-200-586"),  # round-label-ok oi021ledger185
    ("R214", "edd5cd9012e9", "10d172cf44de", "DEF-200-586"),  # round-label-ok oi003ledger186
    ("R214", "10d172cf44de", "71cd0982c752", "DEF-200-586"),  # round-label-ok oi003ledger187
    ("R214", "71cd0982c752", "d7424b9ad8f3", "DEF-200-586"),  # round-label-ok oi029ledger188
    ("R214", "d7424b9ad8f3", "961c748c2d99", "DEF-200-586"),  # round-label-ok oi006ledger189
    ("R214", "961c748c2d99", "0dfa0e4d1f04", "DEF-200-586"),  # round-label-ok boardb2ledger190
    ("R214", "0dfa0e4d1f04", "a13e386f069d", "DEF-200-586"),  # round-label-ok deliveryledger191
    ("R214", "a13e386f069d", "1b5152da7f42", "DEF-200-586"),  # round-label-ok boardselfledger192
    ("R214", "1b5152da7f42", "250d8f7e6935", "DEF-200-586"),  # round-label-ok redgateledger193
    ("R214", "250d8f7e6935", "55f3c545c8ba", "DEF-200-586"),  # round-label-ok samesystemledger194
    ("R214", "55f3c545c8ba", "c9d21d3592f9", "DEF-200-586"),  # round-label-ok followupledger195
    ("R214", "c9d21d3592f9", "73a7ea93d7f3", "DEF-200-586"),  # round-label-ok followupledger196
    ("R214", "73a7ea93d7f3", "f5f9e41fef1d", "DEF-200-586"),  # round-label-ok batchfiveledger197
    ("R214", "f5f9e41fef1d", "19ede5530679", "DEF-200-586"),  # round-label-ok batchsevenledger198
    ("R214", "19ede5530679", "1d2feb6106df", "DEF-200-586"),  # round-label-ok batcheightledger199
    ("R214", "1d2feb6106df", "505738b4dfbd", "DEF-200-586"),  # round-label-ok sigrepledger200
    ("R214", "505738b4dfbd", "b631f9fd8649", "DEF-200-586"),  # round-label-ok quietguardledger201
)

#: 本機制上線當下的指紋快照（**永不隨 `_REPIN_LOG_HISTORY_SHA256` 之後的異動而動**）。
#: 往後指紋每變一次，都要能從本值出發、經 `_FROZEN_PREFIX_REWRITE_LEDGER` 逐列鏈接
#: 到當時的新值；鏈斷了就是有一次指紋變動沒有留痕。
_FROZEN_PREFIX_REWRITE_LAUNCH_SHA = (
    "9106b9c01f1c47ef9e013e5f36854d5ff950cd7a5439f2870b49d3c760a023e4")


def _def_id_exists_in_ledger(def_id: str) -> bool:
    """預設查核：`def_id` 是否出現在缺陷帳本家族全檔（主檔＋全部 archive）。"""
    return any(def_id in text for _name, text in read_family())


def frozen_prefix_rewrite_problems(
    rewrite_ledger: Sequence[tuple[str, str, str, str]],
    *, current_sha: str, launch_sha: str = _FROZEN_PREFIX_REWRITE_LAUNCH_SHA,
    def_id_exists: Callable[[str], bool] = _def_id_exists_in_ledger,
) -> list[str]:
    """凍結前綴指紋的「協同改寫」機械物（回空＝通過）。純函式，紅綠由合成注入自證。

    鏈路：`launch_sha` 是起點，`rewrite_ledger` 逐列 `(輪次, 舊指紋前12碼, 新指紋
    前12碼, DEF-ID)` 必須首尾相接，最後一列的新指紋須接上 `current_sha` 現值。
    表空且 `current_sha == launch_sha`（從未變動）視為合規。每一列的 DEF-ID 皆須
    通過 `def_id_exists()`（預設查真實缺陷帳本家族全檔，可注入偽造版做純函式測試）。
    """
    cur12, launch12 = current_sha[:12], launch_sha[:12]
    if not rewrite_ledger:
        if cur12 == launch12:
            return []
        return [f"[缺一即紅] 指紋由 {launch12} 變為 {cur12}，但 "
                "_FROZEN_PREFIX_REWRITE_LEDGER 一列都沒有——任何指紋變動都必須留痕"]
    problems: list[str] = []
    prev = launch12
    for rnd, old12, new12, def_id in rewrite_ledger:
        if old12 != prev:
            problems.append(f"[斷鏈] {rnd} 列宣稱舊指紋 {old12}，與前一環 {prev} 不符")
        if not ADL.gate._ID_RE.fullmatch(def_id):
            problems.append(f"[DEF-ID 格式不合法] {rnd} 列：{def_id!r}")
        elif not def_id_exists(def_id):
            problems.append(f"[DEF-ID 查無此列] {rnd} 列指名 {def_id}，缺陷帳本家族"
                            "全檔查無此 ID")
        prev = new12
    if prev != cur12:
        problems.append(f"[未接上現值] 帳本鏈路終點指紋 {prev} 不等於現值 {cur12}——"
                        "現值變了卻沒有對應的最後一列，或最後一列的新指紋抄錯")
    return problems


def repin_round_nets(
    log: Sequence[tuple[str, int, int, int, str]]
) -> list[tuple[int, int]]:
    """`[(輪號, 該輪淨額合計)]`，順序保留、**同輪連續多列合併**。

    為何以「輪」而不是以「列」為單位（這一點決定判準有沒有牙）：一輪可以有多次重釘
    （實測 R79 六列、R81 五列、R82 三列），逐列判上限等於「拆成兩次就過了」，
    而拆列的成本是零。輪號無法解析的列（合成注入用的 `Rx`／`Ry`）刻意跳過——
    它們是純函式測試的語料，不是真實輪次。
    """
    out: list[tuple[int, int]] = []
    for rnd, _old, _new, delta, _reason in log:
        if not (rnd[:1] == "R" and rnd[1:].isdigit()):
            continue
        no = int(rnd[1:])
        if out and out[-1][0] == no:
            out[-1] = (no, out[-1][1] + delta)
        else:
            out.append((no, delta))
    return out


def repin_growth_problems(
    log: Sequence[tuple[str, int, int, int, str]],
    *,
    since: int = _REPIN_ROUND_CAP_SINCE,
    net_cap: int | None = None,
    max_consecutive_rising: int = _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS,
    approved_overage: Mapping[str, tuple[int, str]] | None = None,
    regression_lane: Sequence[tuple[str, int, str]] | None = None,
    regression_lane_since: int = _REGRESSION_LANE_SINCE,
) -> list[str]:
    """R84 ARCH-01：重釘的**代價**（空＝通過）。純函式，紅綠由合成注入自證。

    🔴 ADR-XPLAT-013 Phase2 (b)：`regression_lane` 不傳＝與分軌前逐字相同；傳入時款(10)(11)
    判「主表淨額 − 回歸鎖軌淨額」且只對 `no >= regression_lane_since` 生效。WHY 全文搬至
    CrossPlatform_Guard_Line_History.md〈repin_growth_problems 分軌與例外名冊 WHY〉節。

    兩款，各帶方括號標籤（本檔的零串音紀律）：
      (10) `[超出每輪上限]` 某一輪的淨額合計 > **該輪當時在位的**上限
           （`net_cap_for_round()`；`net_cap` 顯式傳入時改為對所有輪套用同一個值，
           那是注入測試用的，見 `_REPIN_NET_CAP_SCHEDULE` 的 WHY：下修不追溯）。
      (11) `[只升不降]` 連續 `max_consecutive_rising + 1` 輪淨額為正 —— **本款是主牙**：
           它把「淨行數只准往下」這句從 R77 起就寫在檔頭、卻每一列都在上升的話，
           變成一件會擋下 push 的事。合法出口只有一個：讓某一輪的淨額 ≤ 0
           （刪行／合併鎖檔／把散文搬進帳本），連續計數當場歸零。
    款(12) `[到期未下修]`（`net_cap` 自己的到期義務）刻意**不住在這裡**，住在
    `repin_cost_ratchet_problems()`：它判的是「常數該不該被下修了」，與傳進來的那張表
    無關——放在本函式會讓每一份輪號較大的**合成語料**都跟著鳴叫
    （實測：R99 的追加對照組  round-label-ok
    當場轉紅），而那是串音，不是鑑別力。

    只判輪號 ≥ `since` 的輪次（不追溯，WHY 見常數區塊）；`since` 本身只准調小，看著它的是
    `repin_cost_ratchet_problems()`。四個參數刻意可傳，供注入測試用小值造出紅綠兩側。

    🔴 DEF-200-208：`approved_overage`（預設 `_REPIN_APPROVED_ROUND_OVERAGE`）是「輪號＋精確
    淨額」逐字對上才赦免款(10)(11) 的一次性例外名冊（`TestApprovedRoundOverageIsScoped`）。
    WHY 全文同上節。

    誠實劃界：本判準看的是**表上宣告的淨額**，不是磁碟——成長挪到 `tools/tests/` 以外的樹
    時本款不會說話，那是量測面邊界（`_GUARD_DIR_REL`／`_GUARD_LINE_PATTERN`），不是漏洞。
    """
    approved = _REPIN_APPROVED_ROUND_OVERAGE if approved_overage is None else approved_overage
    problems: list[str] = []
    nets = [(no, delta) for no, delta in repin_round_nets(log) if no >= since]
    if regression_lane:
        lane_nets = {no: d for no, d in regression_lane_round_nets(regression_lane)
                     if no >= regression_lane_since}
        nets = [(no, delta - lane_nets.get(no, 0)) for no, delta in nets]

    def _overridden(no: int, delta: int) -> bool:
        entry = approved.get(f"R{no}")
        if entry is None:
            return False
        expected_delta, reason = entry
        return (delta == expected_delta
                and len(reason.strip()) >= _REPIN_APPROVED_ROUND_OVERAGE_MIN_REASON_LEN)

    for no, delta in nets:
        cap_here = net_cap_for_round(no) if net_cap is None else net_cap
        if delta > cap_here and not _overridden(no, delta):
            problems.append(
                f"[超出每輪上限] R{no} 的重釘淨額合計 +{delta} 超過該輪上限 {cap_here}"
                "——該上限是歷來單輪最大淨額的實測值、且只准下修"
                f"（`repin_cost_ratchet_problems()` 看著）。出口不是調高它："
                "同一輪內把等量以上的行刪掉／合併鎖檔／把史料搬進帳本，"
                "或把這一輪的成長拆給下一輪（拆輪次不是拆列，同輪多列會被合併計算），"
                "或走 DEF-200-208 的一次性例外名冊（`_REPIN_APPROVED_ROUND_OVERAGE`，"
                "須具名理由且經四方複審核准，不得自行加註）")
    run: list[int] = []
    worst: list[int] = []
    for no, delta in nets:
        if delta > 0 and not _overridden(no, delta):
            run.append(no)
            if len(run) > len(worst):
                worst = list(run)
        else:
            run = []
    if len(worst) > max_consecutive_rising:
        problems.append(
            f"[只升不降] 連續 {len(worst)} 輪的重釘淨額都是正的"
            f"（R{'／R'.join(str(n) for n in worst)}），上限是 {max_consecutive_rising} 輪"
            "——這正是 R84 ARCH-01 的缺陷本體：本表自稱「淨行數只准往下」，"
            "而立案當時表上每一列都是上升、零列下降（R77→R83 共 +24,895／+46%），"
            "重釘的唯一成本是「補一列紀錄」。合法出口只有一個：讓某一輪的淨額 ≤ 0"
            "（刪行／合併鎖檔／把 WHY 與史料搬進 `docs/06_quality/AutoSDD_Defect_Log.md`），"
            "連續計數即歸零。**不要調高這兩個常數**——它們只准下修，"
            "而放寬會讓成熟度 M1（總量連續三輪不上升）永遠只是一句話")
    return problems


def repin_cost_ratchet_problems(
    current_cap: int | None = None,
    current_run: int | None = None,
    current_since: int | None = None,
    *,
    frozen_cap: int | None = None,
    frozen_run: int | None = None,
    frozen_since: int | None = None,
    latest_round: int | None = None,
    due_round: int = _REPIN_NET_CAP_DUE_ROUND,
    due_target: int = _REPIN_NET_CAP_DUE_TARGET,
    due_lookahead: int = _REPIN_DUE_ROUND_MAX_LOOKAHEAD,
    frozen_lookahead: int = _FROZEN_REPIN_DUE_ROUND_MAX_LOOKAHEAD,
) -> list[str]:
    """R84 ARCH-01 的**後設鎖**：三個代價常數只准往「更嚴」的方向改（空＝通過）。

    `SINCE` 只准調小（更早生效＝涵蓋更多輪＝更嚴，它調的是分母）；款(12)
    `[到期未下修]` 也住這裡（判「尺自己該不該被下修」，放進 `repin_growth_problems()`
    會對輪號較大的合成語料串音）。形狀刻意照 `frozen_ratchet_problems()`：基準是簽入
    本檔的字面常數，比較在任何時點都非退化（若改用 git 導出基準，commit 一落地基準就
    等於現值）。殘餘面（同 `_FROZEN_MAX_BASELINE_ENTRIES` 那一組）：同一 commit 內同時
    改門檻與基準仍可通過，調升在 diff 上是兩個一起變大的數字，方向一望即知。
    立案沿革（F3/B-1 注入實測、Guard_Repin 證據檔 §B-7）搬至
    CrossPlatform_R97_Scan_Findings.md〈代價常數後設鎖 WHY〉節。
    """
    cap = _REPIN_ROUND_NET_CAP if current_cap is None else current_cap
    run = (_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS
           if current_run is None else current_run)
    base_cap = _FROZEN_REPIN_ROUND_NET_CAP if frozen_cap is None else frozen_cap
    base_run = (_FROZEN_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS
                if frozen_run is None else frozen_run)
    since = _REPIN_ROUND_CAP_SINCE if current_since is None else current_since
    base_since = (_FROZEN_REPIN_ROUND_CAP_SINCE
                  if frozen_since is None else frozen_since)
    problems: list[str] = []
    problems += net_cap_schedule_problems()
    if since > base_since:
        problems.append(
            f"_REPIN_ROUND_CAP_SINCE 由 R{base_since} 推遲為 R{since}——本常數只准調小"
            "（更早生效＝涵蓋更多輪＝判準更嚴）。它不是門檻而是**分母**：把生效點推到"
            "未來，款(10)(11) 就沒有任何一列可判，等於一行 diff 關掉整段代價機制"
            "（F3／B-1 注入實測：改成 R99 之後那四支測試仍全數通過）")
    live_round = (max((no for no, _d in repin_round_nets(_GUARD_LINES_REPIN_LOG)),
                      default=0) if latest_round is None else latest_round)
    if live_round >= due_round and cap > due_target:
        problems.append(
            f"[到期未下修] 稽核痕跡已經走到 R{live_round}（到期輪＝R{due_round}），"
            f"而現行上限仍是 {cap}、高於到期目標 {due_target}——款(10) 問「這一輪長太多了"
            "嗎」，本款問「**那把尺自己是不是還停在當初取的最寬值**」（逐輪淨額現查 "
            "`repin_round_nets(_GUARD_LINES_REPIN_LOG)`，本訊息刻意不複寫那張表：前一輪抄了"
            "一份，抄完當輪就被自己的第二次重釘證偽）。出口只有一個且永遠開著："
            f"往 _REPIN_NET_CAP_SCHEDULE 追加一列 (R<本輪>, ≤{due_target})"
            "（分段生效⇒下修不追溯，不會把已收輪次回頭判紅；後設鎖只擋調升）。"
            "刻意沒有「延期」參數——可延期的到期日不是到期日")
    # DEF-200-121：款(12) 的 `live_round >= due_round` 對「到期輪自己被推遲」全盲——
    # 改 9999 即永假（帳本注入實測紅 0），於是上一句「刻意沒有延期參數」只是散文。
    if due_round > live_round + due_lookahead:
        problems.append(
            f"[到期日被推遲] 到期輪 R{due_round} 距最近稽核輪 R{live_round} 超過 "
            f"{due_lookahead} 輪——可延期的到期日不是到期日（DEF-200-121：把到期輪改成"
            "遠未來，款(12) 的比較式永假、靜默熄滅）。出口＝先兌現現行到期義務再重新"
            f"武裝下一段，且新到期輪只能落在「兌現輪＋{due_lookahead}」以內"
            "（歷史母體：85 起每一段到期輪一律＝上一次兌現輪 +2）")
    if due_lookahead > frozen_lookahead:
        problems.append(
            f"_REPIN_DUE_ROUND_MAX_LOOKAHEAD 由 {frozen_lookahead} 調升為 {due_lookahead}"
            "——本常數只准下修（同 `_REPIN_ROUND_CAP_SINCE` 款式）：調大它＝把"
            "「不可延期」改寫成「可以晚一點」，款(12) 的到期語意跟著蒸發")
    if cap > base_cap:
        problems.append(
            f"_REPIN_ROUND_NET_CAP 由 {base_cap} 調升為 {cap}——本常數只准往下改。"
            "調高它就是把「重釘要付代價」這件事本身取消掉（R84 ARCH-01）")
    if run > base_run:
        problems.append(
            f"_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS 由 {base_run} 調升為 {run}"
            "——本常數只准往下改。它是成熟度 M1「連續三輪不上升」的機械面，"
            "放寬等於把 M1 的達標條件改寫成一句永遠成立的話")
    return problems


def regression_lane_round_nets(
    log: Sequence[tuple[str, int, str]]
) -> list[tuple[int, int]]:
    """`_REGRESSION_LANE_LOG` 版的 `repin_round_nets()`——三欄表（無 old/new 鏈，只有淨額），
    同輪連續多列合併，輪號無法解析的列（合成語料）跳過。理由同 `repin_round_nets()`。
    """
    out: list[tuple[int, int]] = []
    for rnd, delta, _reason in log:
        if not (rnd[:1] == "R" and rnd[1:].isdigit()):
            continue
        no = int(rnd[1:])
        if out and out[-1][0] == no:
            out[-1] = (no, out[-1][1] + delta)
        else:
            out.append((no, delta))
    return out


def lane_split_problems(
    main_log: Sequence[tuple[str, int, int, int, str]] | None = None,
    lane_log: Sequence[tuple[str, int, str]] | None = None,
    *,
    since: int = _REGRESSION_LANE_SINCE,
    frozen_since: int = _FROZEN_REGRESSION_LANE_SINCE,
    cap: int = _REGRESSION_LANE_ROUND_CAP,
    frozen_cap: int = _FROZEN_REGRESSION_LANE_ROUND_CAP,
    approved_overage: Mapping[str, tuple[int, str]] | None = None,
    latest_round: int | None = None,
) -> list[str]:
    """(b) D-1(S-2) 分軌申報守衛（空＝通過）。純函式，紅綠合成注入自證（提案 §5.1）。

    六款（標籤唯一、零串音；規格 SSOT＝提案 §5.1 的表，本處只留標籤與一句話，詳述
    不重抄——第 6 款是 §1.6.3 第 3 題的機械面，§5.1 沒單獨編號故延伸標號）：
      1. `[空表]` 生效輪後主表有非零淨額而軌表整張不存在（生效輪前表空合規）。
      2. `[軌別未申報]` 主表淨額 > 0 而軌表無列、理由欄也無全額功能軌標記（§1.5）。
      3. `[子項大於母項]` 軌淨額 > 同輪主表淨額；僅判母項 > 0（母項負＝淨減法輪，
         子集上界語意失效，套利面由款 4 承接——SD-1）。
      4. `[回歸鎖軌超上限]` 軌淨額 > `cap` 且不在具名核准名冊。
      5. `[減免軌被追溯]`／`[上限被放寬]` 方向鎖：`since` 只准大、`cap` 只准小。
      6. `[生效前宣告]` 軌表宣告 `since` 前輪次——不追溯，封死落地輪自我豁免
         （`repin_growth_problems()` 減法側同步過濾，本款是申報面回聲）。

    誠實劃界：只看表上宣告淨額，不驗分類本身（C1~C4 分類器未落地，提案 §4 item 2）。
    """
    main = _GUARD_LINES_REPIN_LOG if main_log is None else main_log
    lane = _REGRESSION_LANE_LOG if lane_log is None else lane_log
    approved = (_REGRESSION_LANE_APPROVED_OVERAGE if approved_overage is None
                else approved_overage)
    problems: list[str] = []

    if since < frozen_since:
        problems.append(
            f"[減免軌被追溯] _REGRESSION_LANE_SINCE 由 R{frozen_since} 調小為 R{since}"
            "——只准調大：調小＝把減免向更早輪次追溯延伸，等於追溯放寬")
    if cap > frozen_cap:
        problems.append(
            f"[上限被放寬] _REGRESSION_LANE_ROUND_CAP 由 {frozen_cap} 調升為 {cap}"
            "——只准往下改（同 `_REPIN_ROUND_NET_CAP` 款式）")

    live = live_repin_round(main) if latest_round is None else latest_round
    main_nets = dict(repin_round_nets(main))
    lane_nets = dict(regression_lane_round_nets(lane))

    for no in lane_nets:
        if no < since:
            problems.append(
                f"[生效前宣告] 回歸鎖軌表對 R{no} 有宣告，但生效輪是 R{since}——本軌"
                "刻意不追溯（落地輪不得用自己剛開的減免軌豁免自己，見 "
                "ADR-XPLAT-013_Phase2_Proposal_R108.md §1.6.3 第 3 題）。"
                f"R{since} 之前的輪次一律全額算進功能軌，不接受任何回歸鎖軌宣告")

    if not lane:
        if live >= since and any(no >= since and d != 0 for no, d in main_nets.items()):
            problems.append(
                f"[空表] _REGRESSION_LANE_LOG 一列都沒有，而稽核痕跡已走到 R{live}"
                f"（生效輪 R{since}）——本輪之後只要主表淨額非零就必須申報屬於哪一軌"
                "（見 `[軌別未申報]`）。整張表都不存在，是比漏報單一輪更粗的 fail-open")
        return problems

    for no, delta in main_nets.items():
        if no < since or delta <= 0:
            continue
        if no in lane_nets:
            continue
        reasons = [r for rnd, _o, _n, _d, r in main if rnd == f"R{no}"]
        if any(_LANE_FULL_FUNCTIONAL_TOKEN in r for r in reasons):
            continue
        problems.append(
            f"[軌別未申報] R{no} 主表淨額 +{delta}，回歸鎖軌表無對應列，理由欄也沒有 "
            f"`{_LANE_FULL_FUNCTIONAL_TOKEN}` 標記——申報是強制的，不是選填：要嘛在 "
            "_REGRESSION_LANE_LOG 補一列（哪怕淨額 0），要嘛在主表理由欄寫明"
            f"`{_LANE_FULL_FUNCTIONAL_TOKEN}`")

    for no, lane_delta in lane_nets.items():
        if no < since:
            continue
        main_delta = main_nets.get(no, 0)
        if main_delta > 0 and lane_delta > main_delta:
            problems.append(
                f"[子項大於母項] R{no} 回歸鎖軌淨額 {lane_delta:+d} 大於同輪主表淨額 "
                f"{main_delta:+d}——回歸鎖軌是主表的子集，不能比母項還大")

    for no, lane_delta in lane_nets.items():
        if no < since:
            continue
        entry = approved.get(f"R{no}")
        overridden = (entry is not None and lane_delta == entry[0]
                      and len(entry[1].strip())
                      >= _REGRESSION_LANE_APPROVED_OVERAGE_MIN_REASON_LEN)
        if lane_delta > cap and not overridden:
            problems.append(
                f"[回歸鎖軌超上限] R{no} 回歸鎖軌淨額 +{lane_delta} 超過上限 {cap}——"
                "出口：同輪把等量以上的行刪掉／合併鎖檔，或走 "
                "_REGRESSION_LANE_APPROVED_OVERAGE 的一次性例外名冊（須具名理由且經"
                "四方複審核准）")

    return problems


def repin_log_problems(
    log: Sequence[tuple[str, int, int, int, str]],
    frozen_total: int,
    *,
    history_digest: str | None = None,
    prefix_len: int = 0,
    max_unfrozen_tail: int | None = None,
    cost_since: int = _REPIN_ROUND_CAP_SINCE,
    net_cap: int | None = None,
    max_consecutive_rising: int = _REPIN_MAX_CONSECUTIVE_RISING_ROUNDS,
    regression_lane: Sequence[tuple[str, int, str]] | None = None,
) -> list[str]:
    """重釘稽核痕跡的違規清單（空＝通過）。純函式，紅綠由合成注入自證。

    七款，各帶方括號標籤（本檔的零串音紀律）：
      (1) `[空表]` 一列都沒有 —— 整張表被刪掉時，下面幾條全部無事可判＝fail-open。
      (2) `[淨額不符]` 某列的 `新總量 - 舊總量 != 淨額` —— 手抄淨額算錯。
      (3) `[斷鏈]` 某列的舊總量 != 前一列的新總量 —— 中間漏記了一次重釘。
      (4) `[未對帳]` 表尾的新總量 != `sum(_FROZEN_GUARD_LINES.values())` —— **本判準的主牙**：
          改了凍結表卻沒補一列理由（或補了列卻沒真的改表）。
      (5) `[無理由]` 理由欄過短 —— 「重釘」三個字不算理由；淨額要有人負責解釋。
      (6) `[歷史變短]` 列數少於凍結前綴長度 —— 把兩列合併成一列、或整段砍掉。
      (7) `[歷史被改寫]` 前綴指紋不符 —— 前綴內既有列的任何欄位被動過。
      (8) `[前綴過期]` 未受指紋保護的尾端列數超過寬限 —— 追加了新列卻一直不把前一列
          納入前綴，久了整段尾巴又回到「可自由改寫」的狀態。
      (9) `[未附刪除清單]` 淨額為正、卻沒有量化刪除交代／沒有明文承認不是淨減法輪／
          沒有指名逐檔清單住哪 —— **本款把「調高基線要附刪除清單」由訊息文字升為判準**。
      (10)(11) `[超出每輪上限]`／`[只升不降]` —— R84 ARCH-01，實作在
          `repin_growth_problems()`（那裡有完整立案量測與形狀取捨）。款(9) 強制的是
          **承認**，不是不准成長；這兩款是第一次讓「不准無限成長」有機械面。

    (6)(7) 是 R79 收斂包補的，治的是這張表自己的假話（append-only 零機械強制、壓平歷史
    rc=0，立案沿革搬至 CrossPlatform_R97_Scan_Findings.md〈稽核痕跡假話治理 WHY〉節）。
    兩個 digest 參數刻意可傳（不讀模組常數），供注入測試用合成表指紋當基準。

    誠實劃界：本判準保證「有一列、算術自洽、與凍結表對得上、既有列沒被動過」，
    **不保證那個理由是好理由**（那是人審責任）。
    """
    problems: list[str] = []
    if not log:
        return ["[空表] _GUARD_LINES_REPIN_LOG 一列都沒有——重釘的淨額又回到「不出現在任何"
                "地方」的狀態（R78 ARCH-01 的缺陷本體）。至少要有一列起點列。"]
    if len(log) < prefix_len:
        problems.append(
            f"[歷史變短] 稽核痕跡只剩 {len(log)} 列，少於凍結前綴長度 {prefix_len}——"
            "既有列只准被**追加**，不准被合併或刪除。檔頭逐字寫著 append-only，"
            "而 R79 實測那句話在此之前零機械強制（整段壓成一列仍 rc=0）。"
            "真的要縮短（例如把史前列搬進 ADR）時，請同時下修 _REPIN_LOG_FROZEN_PREFIX_LEN "
            "並在交件回報寫出搬去哪裡")
    elif history_digest is not None:
        live = repin_log_history_digest(log, prefix_len)
        if live != history_digest:
            problems.append(
                f"[歷史被改寫] 稽核痕跡前 {prefix_len} 列的指紋 {live[:12]} 不等於釘住的 "
                f"{history_digest[:12]}——凍結前綴內某一列的內容被動過"
                "（改數字／改理由／把兩列合併成一列）。正常的追加不會碰到前綴。"
                "草稿：python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines")
    if max_unfrozen_tail is not None and len(log) - prefix_len > max_unfrozen_tail:
        problems.append(
            f"[前綴過期] 有 {len(log) - prefix_len} 列在凍結前綴之外（寬限 "
            f"{max_unfrozen_tail}）——那幾列今天可以被自由改寫。追加新列時請把前一列"
            f"納入前綴：_REPIN_LOG_FROZEN_PREFIX_LEN 調成 {len(log) - max_unfrozen_tail}"
            " 並重釘 _REPIN_LOG_HISTORY_SHA256（`--print-guard-lines` 會印草稿）")
    for i, (rnd, old, new, delta, reason) in enumerate(log):
        if new - old != delta:
            problems.append(
                f"[淨額不符] {rnd} 那一列：{old}→{new} 的淨額應為 {new - old}，表上寫 {delta}")
        if i and old != log[i - 1][2]:
            problems.append(
                f"[斷鏈] {rnd} 那一列的舊總量 {old} 不等於前一列（{log[i - 1][0]}）的新總量 "
                f"{log[i - 1][2]} —— 中間有一次重釘沒有留下痕跡")
        if len(reason.strip()) < 20:
            problems.append(
                f"[無理由] {rnd} 那一列的理由欄只有 {len(reason.strip())} 字——"
                "淨額要有人負責解釋，「重釘」兩個字不是理由")
        if delta > 0 and rnd[1:].isdigit() and int(rnd[1:]) >= _NET_DELTA_ACCOUNTING_SINCE:
            claim = _DELETION_CLAIM_RE.search(reason)
            deleted_enough = claim is not None and int(claim.group(1)) >= delta
            if not (deleted_enough or _NOT_NET_SUBTRACTION_TOKEN in reason) \
                    or not _PER_FILE_LIST_RE.search(reason):
                problems.append(
                    f"[未附刪除清單] {rnd} 那一列淨額 +{delta}：理由欄必須①有量化的刪除交代"
                    f"（`刪 N 行`，且 N ≥ {delta}）或明文標記 `{_NOT_NET_SUBTRACTION_TOKEN}`，"
                    "**且**②指名一份 `CrossPlatform_R<輪號>_*.md` 當逐檔清單的家。"
                    "在 R80 之前這件事只是印在 glc_growth_problem() 失敗訊息裡的建議——"
                    "訊息沒有牙，於是同一輪內可以反覆自助放行（掃描 S5-02：收費站不是棘輪）")
    problems.extend(repin_growth_problems(
        log, since=cost_since, net_cap=net_cap,
        max_consecutive_rising=max_consecutive_rising,
        regression_lane=regression_lane))
    if log[-1][2] != frozen_total:
        problems.append(
            f"[未對帳] 稽核痕跡表尾的新總量 {log[-1][2]} 不等於 _FROZEN_GUARD_LINES 實際總量 "
            f"{frozen_total}——改了凍結表就必須同一次變更補一列 "
            f"(輪號, {log[-1][2]}, {frozen_total}, {frozen_total - log[-1][2]}, '理由')；"
            "少了這條，整張表同時變而淨額不出現在任何地方（R78 ARCH-01）。"
            "草稿：python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines")
    return problems


def doc_guard_total_problems(
    docs: Mapping[str, str],
    frozen_total: int,
    latest_round: str,
    *,
    min_sites: int = _GUARD_TOTAL_DOC_MIN_SITES,
) -> list[str]:
    """文件側引用的護欄層**累積總量**對帳（空＝通過）。純函式，紅綠由注入自證。

    四款，形狀照款(4)`[未對帳]`（那一款守的是稽核痕跡 ↔ 凍結表，本款守的是
    **人讀的那個數字** ↔ 凍結表）：
      (1) `[未登記]` 帶本輪標記的**相異檔數**少於 `min_sites` —— 沒有站點就沒有東西可判，
          而「把那一行刪掉」正是最省力的滿足方式（同款(1)`[空表]` 的理由）。
          🔴 DEF-200-166：數行數時同檔兩行即滿足（R87／R89~R96 九輪實況），刪那一份檔
          就關掉判準 ⇒ 改數相異檔（同檔重複標記不重複計）。
      (2) `[形態不符]` 標記行上讀不出 `<起點> → <總量>（+<淨額>` 三元組。
      (3) `[總量不符]` 標記行引用的總量 != `sum(_FROZEN_GUARD_LINES.values())`。
      (4) `[淨額不符]` 該行自己的算術不自洽（終點 − 起點 != 行上宣告的淨額）。

    立案（R80 二審 NEW-SA2-01＝QA2-N2）、為何靠「帶輪號的標記」而不掃全部箭頭、誠實劃界
    （保證「標出來的那行算術自洽」不保證「漏標」）與 R84 F3/B-2（漏標半改由款(5) 接手）
    全文搬至 CrossPlatform_R97_Scan_Findings.md〈文件總量對帳判準 WHY〉節。
    """
    problems: list[str] = []
    sites: set[str] = set()
    for rel in sorted(docs):
        for lineno, line in enumerate(docs[rel].splitlines(), 1):
            mark = _GUARD_TOTAL_MARK_RE.search(line)
            if mark is None or mark.group(1) != latest_round:
                continue
            sites.add(rel)
            triple = _GUARD_TOTAL_TRIPLE_RE.search(line)
            if triple is None:
                problems.append(
                    f"[形態不符] {rel}:{lineno} 帶著 {_GUARD_TOTAL_DOC_MARK}{latest_round} "
                    "標記，卻讀不出「<起點> → <總量>（+<淨額>」三元組——這個標記的意思就是"
                    "「本行引用的是現行累積總量」，讀不出來就無從對帳（等同沒有標）")
                continue
            start, total, delta = guard_total_triple(triple)
            if total != frozen_total:
                problems.append(
                    f"[總量不符] {rel}:{lineno} 引用的護欄層總量 {total} 不等於 "
                    f"_FROZEN_GUARD_LINES 實際總量 {frozen_total}——重釘之後文件沒跟上。"
                    "草稿：python tools/tests/test_adr_xplat001_c1c2_lock.py "
                    "--print-guard-lines")
            if total - start != delta:
                problems.append(
                    f"[淨額不符] {rel}:{lineno} 的 {start} → {total} 淨額應為 "
                    f"{total - start}，行上寫 {delta}——三個數字擺在同一行卻對不起來，"
                    "正是 R80 二審抓到的那個形態（兩次重釘相加算錯）")
    if len(sites) < min_sites:
        problems.append(
            f"[未登記] 帶 `{_GUARD_TOTAL_DOC_MARK}{latest_round}` 標記的**相異檔**只有 "
            f"{len(sites)} 份（{sorted(sites) or '無'}），少於 {min_sites} —— 本輪的累積"
            f"淨額必須在**兩份不同的檔**都寫得出來；同一份檔內寫兩行不算兩站點"
            f"（DEF-200-166：刪那一份檔即關掉本判準）。"
            f"掃描面：{'、'.join(_GUARD_TOTAL_DOC_GLOBS)}")
    return problems


def handoff_guard_total_problems(
    docs: Mapping[str, str],
    log: Sequence[tuple[str, int, int, int, str]],
    *,
    since: int = _HANDOFF_RECONCILE_SINCE,
) -> list[str]:
    """款(5) `[交棒書未對帳]`：交棒書的護欄層三元組 ↔ 稽核痕跡（空＝通過）。純函式。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§8。"""
    agg: dict[int, tuple[int, int, int]] = {}
    for rnd, old, new, delta, _reason in log:
        if not (rnd[:1] == "R" and rnd[1:].isdigit()):
            continue
        no = int(rnd[1:])
        agg[no] = ((agg[no][0], new, agg[no][2] + delta) if no in agg
                   else (old, new, delta))
    problems: list[str] = []
    for rel in sorted(docs):
        mo = _HANDOFF_ROUND_RE.search(rel)
        if mo is None or int(mo.group(1)) < since:
            continue
        want = agg.get(int(mo.group(1)))
        if want is None:
            continue
        found = [guard_total_triple(t)
                 for t in _GUARD_TOTAL_TRIPLE_RE.finditer(docs[rel])]
        if want in found:
            continue
        problems.append(
            f"[交棒書未對帳] {rel} 讀不到本輪護欄層三元組 "
            f"{want[0]} → {want[1]}（{want[2]:+d}）——那是稽核痕跡替 R{mo.group(1)} 算出來的"
            f"合計（同輪多列已合併）。實得三元組：{found or '一組都沒有'}。"
            "交棒書是呈給掌舵者的那個數字，而在本款之前它是全庫唯一「寫在活文件上、"
            "沒有任何東西看得到」的護欄層宣稱（F3／B-2 立案：改成全錯值仍 rc=0）。"
            "修法：重釘之後把交棒書那一行同步成上面的三個數字"
            "（草稿：python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines）")
    return problems


def guard_total_docs_in_worktree() -> dict[str, str]:
    """文件側對帳的掃描面現查：`{repo 相對路徑: 全文}`。

    刻意用 glob 而不是寫死輪號檔名：寫死的那一刻它就綁在 R80 上，而輪號每輪會變——
    本 repo 對「把當下機器的偶然事實寫成常數」已有多次判例。掃不到檔時回空 dict，
    由 `[未登記]` 那一款 fail-loud（不是靜默放行）。
    """
    return {
        p.relative_to(_REPO).as_posix(): p.read_text(encoding="utf-8-sig")
        for pattern in _GUARD_TOTAL_DOC_GLOBS
        for p in sorted(_REPO.glob(pattern))
    }


def guard_baseline_gaps() -> list[str]:
    """檔數面有、行數面看不到的鎖檔（正常為空清單）——兩個掃描面的**涵蓋關係**證明。

    本函式算的是「閘門會跑、但行數棘輪量不到的檔」（檔數面遞迴 `test_*.py` vs 行數面
    非遞迴 `*.py` 兩面之間的涵蓋關係），與 `guard_surface_escapes()`（問「子目錄裡有沒有
    .py」）分工不同、刻意不併成一個判準。R78 ARCH-04 立案沿革搬至
    CrossPlatform_R97_Scan_Findings.md〈涵蓋關係判準 WHY〉節。
    """
    line_face = set(guard_lines_in_worktree())
    return sorted(
        rel for rel in guard_files_in_worktree()
        if rel.rsplit("/", 1)[-1] not in line_face
    )


def guard_lines_in_worktree() -> dict[str, int]:
    """`tools/tests/*.py` 的 {檔名: 行數}（非遞迴、含未追蹤檔）。

    兩個刻意的選擇，與 `guard_files_in_worktree()` 同一組理由：
      · **含未追蹤檔**：行一落到磁碟上就該被算進去，不必等 commit。
      · **檔名當鍵**：非遞迴面上檔名唯一；子目錄逃逸另由 `guard_surface_escapes()`
        fail-loud，不靠鍵的形態去兼職偵測那件事。
    """
    root = _REPO / _GUARD_DIR_REL
    return {
        p.name: len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        for p in sorted(root.glob(_GUARD_LINE_PATTERN))
        if not p.name.startswith(_TRANSIENT_PREFIX)
    }


def guard_surface_escapes() -> list[str]:
    """落在子目錄、因而逃出非遞迴行數面的 `.py`（正常為空清單）。

    WHY：行數面刻意非遞迴（要與 ADR §4.3 的指令逐字相同），代價是「新增子目錄裡的檔」
    對它隱形——`sync_onboarding_baselines._FINGERPRINT_TREES` 實測過這種漏法。這裡把
    那個代價變成**會轉紅的事件**而不是靜默盲區。
    """
    root = _REPO / _GUARD_DIR_REL
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if p.parent != root and not _CACHE_DIR_NAMES & set(p.parts)
    )


def glc_growth_problem(frozen_total: int, current_total: int) -> str | None:
    """護欄層總行數的成長判準——**單一實作，兩個消費者**（本層棘輪與 Scan-H 判準）。

    `None`＝未成長。刻意不做「成長多少以內免談」的緩衝：那個數字沒有任何實測依據，
    而它一旦存在，下一輪的增量就會剛好長到緩衝的上緣（本 repo 對下限型判準的既有判例）。
    """
    if current_total <= frozen_total:
        return None
    delta = current_total - frozen_total
    return (
        f"[成長] 護欄層行數由 {frozen_total} 增為 {current_total}（+{delta}）——"
        "DEF-101-561③ 的語意本輪由「檔數」升級為「行數」：擴充既有鎖檔一樣要付代價。"
        "合法出口＝同一次變更內把等量以上的行刪掉／抽成共用層——"
        "🔴 注意本裁決的語意**不是**「禁止新增鎖檔」（那是已退場的檔數棘輪；R78 ARCH-03 抓到"
        "散落各處的引用仍在複述舊語意）：新增檔案只要淨額不上升就合法。"
        "真的必須長大時：`--print-guard-lines` 重釘 _FROZEN_GUARD_LINES、"
        "在 _GUARD_LINES_REPIN_LOG 補一列（含淨額與理由，不補即紅），並在交件回報寫出淨額"
        "（重釘一律由收尾包在所有包停工後做一次，同 MIN_TESTS 慣例）。"
    )


def guard_line_drift(
    frozen: Mapping[str, int], current: Mapping[str, int]
) -> list[tuple[str, int, int]]:
    """兩表**共同鍵**上值不同的逐筆清單 `(檔名, 基準值, 實況值)`（排序、可直接印）。

    刻意只看共同鍵：新增／消失的鍵由 `[新增]`／`[基準過時]` 兩款各自負責，
    在這裡重複收會讓同一筆違規印兩次（本檔的零串音紀律）。
    """
    return sorted(
        (name, frozen[name], current[name])
        for name in set(frozen) & set(current)
        if frozen[name] != current[name]
    )


def guard_line_problems(
    frozen: Mapping[str, int],
    current: Mapping[str, int],
    escapes: Sequence[str] = (),
    *,
    drift_tolerance: int = 0,
) -> list[str]:
    """護欄層逐檔行數棘輪的違規清單（空＝通過）。純函式，紅綠由合成注入自證。

    六款，各帶方括號標籤讓注入測試能斷言「紅的是對的那一款」（本檔的零串音紀律）：

    (1) `[崩塌]` 量測面為空 —— glob 寫壞／目錄改名時，`sum({}) <= frozen` 在原語意下
        是通過，那正是 fail-open。空集合一律紅。
    (2) `[逃逸]` 子目錄裡出現 `.py` —— 非遞迴面看不到它，等於一條合法的繞道。
    (3) `[新增]` 表上沒有列的檔案，且淨行數上升 —— `DEF-101-561③` 的機械面。
        淨額不上升時**不判違規**：那是該裁決明文指定的合併／改名，判紅就是超譯。
    (4) `[成長]` 淨行數上升（`glc_growth_problem`）—— 本輪新增的牙。
    (5) `[基準過時]` 鍵集合改變、或總量比基準低超過 `_GUARD_LINE_STALE_SLACK` ——
        棘輪的餘裕就是它的破口，縮下來不重釘等於替日後的無聲加回開門。
    (6) `[逐檔漂移]` 共同鍵上與磁碟不符的筆數 > `drift_tolerance` —— **R79 收斂包新增**。

    (6) 為何非補不可（R79 在乾淨 HEAD 上實測到「淨額為零的 A 減 B 增」對調盲區已是現況、
    棘輪雙雙印綠）、容忍度為何是參數不是常數、與本判準仍抓不到「檔內互抵」的誠實劃界，
    全文搬至 CrossPlatform_R97_Scan_Findings.md〈逐檔漂移判準 WHY〉節。
    """
    problems: list[str] = []
    if not current:
        return [
            f"[崩塌] 行數面抽不到任何 {_GUARD_DIR_REL}/{_GUARD_LINE_PATTERN}——"
            "掃描面崩塌（目錄改名／glob 寫壞？）。空清單在原語意下等同「零行」＝假綠。"
        ]
    if escapes:
        problems.append(
            f"[逃逸] {_GUARD_DIR_REL} 子目錄內出現 .py：{sorted(escapes)}——"
            "行數面刻意非遞迴（對齊 ADR §4.3 指令），子目錄因此是繞道。"
            "請把它移回 tools/tests/ 頂層，或連同 ADR 的指令一起改成遞迴。"
        )
    frozen_total = sum(frozen.values())
    current_total = sum(current.values())
    newcomers = sorted(set(current) - set(frozen))
    vanished = sorted(set(frozen) - set(current))
    if newcomers and current_total > frozen_total:
        problems.append(
            f"[新增] 基準表沒有這幾支：{newcomers}——DEF-101-561③ 已裁定"
            "「R61 開輪即禁止新增鎖檔、只准合併／刪除」，而本次淨行數也上升。"
            "現查：`git status --porcelain tools/tests/`＋`git diff --stat`。"
            "合法作法：把新判準擴充進既有鎖檔，或先合併／刪除等量的舊鎖檔再加。"
        )
    grown = glc_growth_problem(frozen_total, current_total)
    if grown:
        top = sorted(
            ((n, v - frozen.get(n, 0)) for n, v in current.items() if v > frozen.get(n, 0)),
            key=lambda pair: -pair[1],
        )[:5]
        problems.append(grown + f" 成長最多的幾支：{top}")
    if newcomers or vanished:
        problems.append(
            f"[基準過時] 鍵集合已漂移（新增 {newcomers}／消失 {vanished}）——"
            "改名／合併本身不是違規，但基準表必須同一次變更跟著改，否則棘輪張力靠餘裕撐。"
        )
    floor = int(frozen_total * (1 - _GUARD_LINE_STALE_SLACK))
    if current_total < floor:
        problems.append(
            f"[基準過時] 實況 {current_total} 已低於基準 {frozen_total} 的容忍下界 {floor}"
            "——縮下來要同步重釘，否則這段餘裕日後可被無聲地加回去。"
            "重釘：python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines"
        )
    drift = guard_line_drift(frozen, current)
    if len(drift) > drift_tolerance:
        problems.append(
            f"[逐檔漂移] {len(drift)} 支檔的基準值與磁碟不符（容忍 {drift_tolerance}）："
            f"{[f'{n} {old}→{new}' for n, old, new in drift[:8]]}"
            f"{' …' if len(drift) > 8 else ''}——**淨額可以是 0 而這一款照樣說話**，"
            "那正是它存在的理由：R79 在乾淨 HEAD 上實測到三支檔（−11／+7／+4）"
            "與磁碟不符而棘輪印綠。逐檔數字一旦失真，「哪支檔長了多少」的歸因全錯，"
            "而在總量守恆下任一支護欄檔可以無限膨脹只要別支等量縮水。"
            "重釘：python tools/tests/test_adr_xplat001_c1c2_lock.py --print-guard-lines"
        )
    return problems


def _fmt(items: dict[str, Finding]) -> str:
    return "\n".join(
        f"  · {k}（{v.source}:{v.row.lineno}）：缺 {sorted(v.unmet)}"
        for k, v in sorted(items.items())
    )


class TestCriterionIsBoundToAdrProse(unittest.TestCase):
    """判準字樣不是本檔自己編的——它必須與 ADR §4.3.1／C2 的句子逐字一致（雙向）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.adr = read_adr()

    def test_frozen_and_wontfix_tokens_match_adr_431_sentence(self) -> None:
        m = re.search(r"「(?P<frozen>[^」]+)」與「(?P<wontfix>[^」]+)」兩類\s*字樣", self.adr)
        self.assertIsNotNone(
            m, "ADR §4.3.1 的觸發判準句抽不到——句子被改寫了？請同步本檔 _FROZEN_TOKENS／"
               "_WONTFIX_TOKENS 與此處的抽取樣式"
        )
        assert m is not None
        self.assertEqual(
            set(m.group("frozen").split("／")), set(_FROZEN_TOKENS),
            "ADR §4.3.1 的『凍結』字樣與本檔 _FROZEN_TOKENS 不一致 — 散文與程式必須同步",
        )
        self.assertEqual(
            set(m.group("wontfix").split("／")), set(_WONTFIX_TOKENS),
            "ADR §4.3.1 的『不回補』字樣與本檔 _WONTFIX_TOKENS 不一致 — 散文與程式必須同步",
        )

    def test_reeval_tokens_match_adr_c2_definition(self) -> None:
        m = re.search(r"C2 的「重新評估的觸發條件」判準字樣＝「(?P<toks>[^」]+)」", self.adr)
        self.assertIsNotNone(m, "ADR §4.3.1 裡的 C2 判準字樣定義句抽不到")
        assert m is not None
        self.assertEqual(
            set(m.group("toks").split("／")), set(_REEVAL_TOKENS),
            "ADR 的 C2 判準字樣與本檔 _REEVAL_TOKENS 不一致 — 散文與程式必須同步",
        )

    def test_baseline_id_ceiling_matches_adr_prose(self) -> None:
        """基線上界也走雙向綁定：要調升它就得同時改 ADR §4.3.4（治理文件裡藏不住）。

        WHY 這條是必要的（SD-R60-R2-05 ①）：上界是「哪些列算舊列」的唯一開關，只放在
        測試檔裡改動成本太低。綁到 ADR 後，調升上界＝改治理文件＋改鎖＋過 shrink-only
        棘輪三道，缺一即紅。
        """
        m = re.search(
            r"\*\*ID 上界\*\*＝`(?P<ceiling>DEF-\d+-\d+)`（鎖內 `_BASELINE_ID_CEILING`）",
            self.adr,
        )
        self.assertIsNotNone(
            m, "ADR §4.3.4 的『**ID 上界**＝`DEF-…`（鎖內 `_BASELINE_ID_CEILING`）』宣告句"
               "抽不到——句子被改寫或刪掉了？散文與程式必須同步"
        )
        assert m is not None
        self.assertEqual(
            m.group("ceiling"), _BASELINE_ID_CEILING,
            "ADR §4.3.4 宣告的基線 ID 上界與本檔 _BASELINE_ID_CEILING 不一致 — 兩邊必須同步",
        )

    def test_adr_does_not_still_claim_a_calendar_freeze_boundary(self) -> None:
        """ADR 不得殘留「發現日期 ≤ 落地日」那條已被證偽的判準敘述（否則散文回頭騙人）。"""
        self.assertNotIn(
            "_BASELINE_FROZEN_AT", self.adr,
            "ADR 仍在引用已移除的日期日界常數 _BASELINE_FROZEN_AT——該判準對『同日新列』"
            "無效（SD-R60-R2-05 ①），§4.3.4 應已改寫為 ID 上界",
        )

    def test_adr_c1_targets_onboarding_section_9(self) -> None:
        self.assertIn(
            "C1｜known-gap 必須寫進根層 `ONBOARDING.md` §9", self.adr,
            "ADR C1 的目標文件／章節被改了，本檔的 satisfies_c1 掃描面必須同步",
        )

    def test_adr_c2_scope_is_triage_or_status_not_status_only(self) -> None:
        """C2 掃描面必須是「分流欄或狀態欄」——只認狀態欄會把 ADR 自己舉的正例判不合格。"""
        self.assertIn(
            "C2｜帳本分流欄或狀態欄必須寫出重新評估的觸發條件", self.adr,
            "ADR C2 的掃描面敘述與本檔 satisfies_c2（分流欄 or 狀態欄）不一致",
        )

    def test_adr_labels_line_based_grep_as_prefilter_only(self) -> None:
        """§4.3.2 ① 的整列 grep 比 §4.3.1 寬，ADR 必須標明它只是粗篩。"""
        self.assertIn("①只是粗篩，不是判準", self.adr)
        self.assertIn("DEF-101-358", self.adr, "粗篩假陽性的具名案例不得被刪掉")

    def test_adr_names_this_lock_file(self) -> None:
        """ADR §4.3.4／§7／§8 必須指名本檔——改名或刪檔會讓 ADR 敘述失實，故雙向釘住。"""
        self.assertGreaterEqual(
            self.adr.count(_HERE.name), 2,
            f"ADR 未（或只有一處）指名 {_HERE.name}；§4.3.4 與 §8 都應引用它",
        )
        self.assertNotIn(
            "沒有機械鎖", self.adr,
            "ADR 仍自陳『沒有機械鎖』，與本檔存在的事實矛盾（§4.3.4 應已改寫）",
        )


class TestCriterionHasTeethOnSyntheticInput(unittest.TestCase):
    """判準的鑑別力用**合成輸入**釘住（不受帳本歸檔／列數變動影響）。

    這是把 bug-injection ①（構造一筆落入 §4.3.1 但既不在 §9 也無重新評估字樣的新列）
    永久固定成回歸測試——判準若退化成「恆回空集合」或「恆合規」，本類必紅。
    合成 ID 一律由 `_synthetic_id()` 在**執行期**組出，原始碼裡不留字面（見該函式 docstring）。
    """

    @staticmethod
    def _syn(n: int) -> str:
        return _synthetic_id(101, n)

    @classmethod
    def setUpClass(cls) -> None:
        cls.ONB = (
            "## 9. 已知缺口（known-gap）\n"
            "| 缺口 | 影響 | 緩解 |\n"
            "|---|---|---|\n"
            f"| 合成缺口一（{cls._syn(901)}） | — | — |\n"
            "\n## 10. 下一節\n"
        )

    def _ledger(self, *rows: str) -> str:
        head = "| ID | 發現日期 | 發現情境 | 現象與證據 | 嚴重度 | 分流去向 | 狀態 |\n"
        return head + "".join(rows)

    def _row(self, def_id: str, triage: str, status: str, evidence: str = "evidence") -> str:
        return f"| {def_id} | 2026-08-01 | ctx | {evidence} | P3 | {triage} | {status} |\n"

    def test_violating_row_is_reported_with_both_conditions_unmet(self) -> None:
        sid = self._syn(902)
        led = self._ledger(self._row(sid, "凍結版依紀律不回補", "wontfix+凍結版紀律"))
        self.assertEqual(audit(led, self.ONB), {sid: frozenset({"C1", "C2"})})

    def test_row_in_section_9_with_reeval_is_compliant(self) -> None:
        sid = self._syn(901)
        led = self._ledger(self._row(
            sid, "凍結版依紀律不回補", "wontfix+凍結版紀律（…屆時重新評估是否回補）"))
        self.assertEqual(audit(led, self.ONB), {sid: frozenset()})

    def test_tokens_must_co_occur_in_the_same_cell(self) -> None:
        """「凍結版」在分流欄、「不回補」在狀態欄 ⇒ 依 §4.3.1 逐字**不**落入本節。"""
        led = self._ledger(self._row(
            self._syn(903), "凍結版相關敘述", "open（不回補待評估）"))
        self.assertEqual(audit(led, self.ONB), {})

    def test_evidence_column_hit_does_not_fall_into_431(self) -> None:
        """字樣只落在現象欄 ⇒ 不落入本節（＝§4.3.2 ① 整列 grep 的那個假陽性形態）。"""
        led = self._ledger(self._row(
            self._syn(904), "抽共享層", "fixed@R45", evidence="凍結版同檔同缺、不回補"))
        self.assertEqual(audit(led, self.ONB), {})

    def test_downgraded_status_is_an_accepted_alternative(self) -> None:
        """§4.3.3 出口：`partial@R<n>（§4.3 條件未滿足）` 免豁免、免 §9 列即算合規。"""
        sid = self._syn(905)
        led = self._ledger(self._row(
            sid, "凍結版依紀律不回補", "partial@R61（§4.3 條件未滿足）"))
        self.assertEqual(audit(led, self.ONB), {sid: frozenset()})

    def test_partial_without_section_marker_is_not_an_escape(self) -> None:
        """光寫 `partial@R61` 不算——必須明示掛在 §4.3，否則就是含糊狀態夾帶。"""
        sid = self._syn(906)
        led = self._ledger(self._row(sid, "凍結版依紀律不回補", "partial@R61"))
        self.assertEqual(audit(led, self.ONB), {sid: frozenset({"C1", "C2"})})

    def test_escaped_pipe_inside_a_cell_does_not_shift_columns(self) -> None:
        """帳本真有跳脫 pipe 寫法；切格若退回 naive split 會錯位，判準跟著失效。"""
        sid = self._syn(907)
        led = self._ledger(self._row(
            sid, "凍結版依紀律不回補", "wontfix+凍結版紀律", evidence="`a \\| b` 證據"))
        self.assertEqual(audit(led, self.ONB), {sid: frozenset({"C1", "C2"})})

    def test_an_empty_cell_neither_hides_nor_shifts_the_row(self) -> None:
        """空欄不得讓該列從掃描面消失，也不得讓 §4.3.3 的降級出口被左鄰欄冒充。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§9。"""
        sid = self._syn(908)
        triage = "凍結版不回補；partial@R61（§4.3 條件未滿足）"
        led = self._ledger(self._row(sid, triage, ""))
        line = led.splitlines()[1]

        cells = row_cells(line)
        self.assertEqual(len(cells), _N_COLS, "保留空欄語意下本列必須切出完整欄數")
        self.assertEqual(cells[_IDX_STATUS], "", "狀態欄必須讀成空字串，而不是左鄰欄的內容")
        self.assertEqual(cells[_IDX_TRIAGE], triage, "分流去向欄不得被右鄰的空欄吸走")
        self.assertEqual(
            audit(led, self.ONB), {sid: frozenset({"C1", "C2"})},
            "狀態欄為空 ⇒ §4.3.3 降級出口不成立，兩條件都該判未滿足",
        )

        filtered = [c.strip() for c in ADL.gate._CELL_SPLIT_RE.split(line) if c.strip()]
        self.assertNotEqual(
            len(filtered), _N_COLS,
            "反事實前提失效：本列在『濾掉空欄』語意下欄數竟仍正確，本測試失去鑑別力",
        )
        self.assertEqual(
            filtered[-1], triage,
            "反事實前提失效：濾掉空欄後 `cells[-1]`（＝被刪掉的 `ADL._cells()` 取狀態欄的"
            "方式）竟不是分流去向的內容 ⇒ 左移形態沒被示範",
        )

    def test_missing_section_9_heading_fails_loud(self) -> None:
        with self.assertRaises(RuntimeError):
            onboarding_section_9("# 沒有第九節的文件\n")


# -------------------------------------------------------- 上游 SSOT 引用面契約（DEF-101-581）
# 事故形態（本檔親身受害）：A 檔把某個名稱當 SSOT 公開 → B 檔照紀律引用它 → A 檔重構時
# 沒有任何機制知道 B 在引用 ⇒ 名稱一消失，B 在 import 期就炸，而 A 檔自己的測試與兩道
# 帳本閘門全數照印 rc=0。既成先例是 `tools/tests/test_archive_defect_log.py` 的
# `_GATE_SSOT_CONTRACT`（手維護一張「上游必須有這些名稱」的表）。本檔沿用它的形狀但補掉
# 它的缺口：**引用面從本檔 AST 現查，不手維護名單**——手維護的表對「漏登記的引用」零保護，
# 而本檔正是因為某一處引用沒被任何名單涵蓋才被打斷的。
_UPSTREAM_ROOT_ALIAS = "ADL"


def upstream_refs(source: str) -> dict[str, list[int]]:
    """抽出 `source` 裡所有以 `ADL` 為根的屬性引用鏈 → `{點分名稱: [行號, …]}`。

    巢狀鏈會連中間節點一起收（`ADL.gate._row_cells` 同時登記 `ADL.gate`），因為
    `gate` 這個別名本身也是上游的公開名稱、同樣會被重構掉。
    """
    out: dict[str, list[int]] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Attribute):
            continue
        chain: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            chain.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name) or cur.id != _UPSTREAM_ROOT_ALIAS:
            continue
        out.setdefault(".".join([cur.id, *reversed(chain)]), []).append(node.lineno)
    return out


def dangling_upstream_refs(refs: dict[str, list[int]], root: object) -> list[str]:
    """逐條解析引用鏈；回傳解析不到的清單，每筆指名**斷在哪個名稱**與本檔的引用行號。"""
    problems: list[str] = []
    for dotted, linenos in sorted(refs.items()):
        parts = dotted.split(".")
        obj: object = root
        walked = [parts[0]]
        for part in parts[1:]:
            if not hasattr(obj, part):
                problems.append(
                    f"{'.'.join(walked)} 已無屬性 `{part}`（完整引用 `{dotted}`，"
                    f"本檔引用行號 {sorted(set(linenos))}）"
                )
                break
            obj = getattr(obj, part)
            walked.append(part)
    return problems


def incompatible_upstream_calls(source: str, root: object) -> list[str]:
    """檢查本檔對上游的每個**呼叫點**是否還跟現行簽名對得上；回傳不相容清單。

    🔴 這是「名稱還在但簽名變了」那一半，也是本契約鎖裡真正難抓的一半：名稱消失是
    `AttributeError`、在 import 期就炸；簽名改變是 `TypeError`，**只在那一行真的被求值
    時才炸**。冷路徑上的呼叫點（只有某個分支或某個 skip 條件不成立才走到）會一路綠到
    有人第一次真的走那條路。本函式用 AST 靜態取出引數形狀再 `Signature.bind`，
    **不需要執行到那一行**就能判定，於是冷熱路徑一律等同受檢。

    誠實劃界：`*args`／`**kwargs` 展開的呼叫點靜態無法判定 arity，一律略過（不假裝
    有覆蓋）；型別不相容（傳對數量但傳錯型別）也不在射程——那要靠行為測試。
    """
    problems: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        chain: list[str] = []
        cur: ast.expr = node.func
        while isinstance(cur, ast.Attribute):
            chain.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name) or cur.id != _UPSTREAM_ROOT_ALIAS:
            continue
        dotted = ".".join([cur.id, *reversed(chain)])
        obj: object = root
        for part in reversed(chain):
            if not hasattr(obj, part):
                obj = None
                break
            obj = getattr(obj, part)
        if obj is None or not callable(obj):
            continue  # 名稱面的問題由 dangling_upstream_refs() 負責，此處不重複回報
        if any(isinstance(a, ast.Starred) for a in node.args) or any(
                k.arg is None for k in node.keywords):
            continue
        try:
            sig = inspect.signature(obj)
        except (TypeError, ValueError):
            continue  # C 實作的內建（例如已編譯正則的方法）取不到簽名
        kwargs = {k.arg: "<probe>" for k in node.keywords if k.arg}
        try:
            sig.bind(*(["<probe>"] * len(node.args)), **kwargs)
        except TypeError as exc:
            problems.append(
                f"`{dotted}` 的簽名已與本檔呼叫點不相容（本檔 :{node.lineno} 傳入 "
                f"{len(node.args)} 個位置引數、關鍵字 {sorted(kwargs)}；"
                f"上游現行簽名 {sig}）⇒ {exc}"
            )
    return problems


class _UpstreamStandin:
    """`ADL` 的唯讀替身：除了指定拔掉／換簽名的名稱之外一律轉發給真模組（巢狀遞迴包裝）。

    🔴 刻意用替身而不是對真模組 `delattr`／`setattr`：本 repo 已因「就地改再改回」出過
    事故，突變一律關在沙箱物件裡——真模組、`sys.modules` 與磁碟全程零觸碰。
    """

    def __init__(self, real: object, drop: str = "", resign: dict[str, object] | None = None):
        self._real = real
        self._drop = drop
        self._resign = resign or {}

    def __getattr__(self, name: str) -> object:
        if name == self._drop:
            raise AttributeError(f"沙箱替身刻意移除 `{name}`")
        if name in self._resign:
            return self._resign[name]
        obj = getattr(self._real, name)
        if isinstance(obj, ModuleType):
            return _UpstreamStandin(obj, self._drop, self._resign)
        return obj


class TestArchiveIsNotAnEscapeHatch(unittest.TestCase):
    """把「新增違規列 ＋ 同輪歸檔」這條繞道面永久釘死（SA-R60R2-04）。

    成因：落入 §4.3.1 的列典型狀態是 `wontfix`，而 `archive_defect_log.py` 判準① 對
    `wontfix` 是**允許搬遷**的。round 2 的鎖只掃主檔 ⇒ 把列搬進 archive 就出了掃描面。
    現版掃家族全檔，並以「ADR 落地後的新列」為硬擋條件（ID > 基線上界）。
    """

    def _syn(self, n: int) -> str:
        return _synthetic_id(101, n)

    def _finding(self, def_id: str, source: str, unmet: frozenset[str]) -> Finding:
        row = Row(def_id=def_id, date="2026-08-01", triage="凍結版不回補",
                  status="wontfix+凍結版紀律", lineno=1)
        return Finding(source, row, unmet)

    def test_post_adr_violating_row_hidden_in_an_archive_is_still_blocked(self) -> None:
        sid = self._syn(999)  # ID 遠大於基線上界 ⇒ 定義上是 ADR 落地後的新列
        self.assertTrue(is_post_adr(sid), "合成 ID 必須落在基線上界之後，否則本測試沒有意義")
        result = {sid: self._finding(sid, "AutoSDD_Defect_Log_archive_31.md",
                                     frozenset({"C1", "C2"}))}
        self.assertEqual(sorted(hard_block_offenders(result, {})), [sid])

    def test_a_waiver_cannot_shield_a_post_adr_row_even_in_the_main_ledger(self) -> None:
        """新列連「登記進豁免表」都遮不住（雙保險：admission 檢查另外會紅）。"""
        sid = self._syn(998)
        result = {sid: self._finding(sid, MAIN_LEDGER_NAME, frozenset({"C1", "C2"}))}
        waivers = {sid: Waiver(frozenset({"C1", "C2"}), "x" * 41, "y" * 13)}
        self.assertEqual(sorted(hard_block_offenders(result, waivers)), [sid])

    def test_pre_adr_archive_row_is_out_of_scope_by_design(self) -> None:
        """對照組（誠實劃界）：ADR 落地前的 archive 列不擋——設計上不追溯，見檔頭邊界。"""
        old = _synthetic_id(1, 1)
        self.assertFalse(is_post_adr(old))
        result = {old: self._finding(old, "AutoSDD_Defect_Log_archive_01.md",
                                     frozenset({"C1", "C2"}))}
        self.assertEqual(hard_block_offenders(result, {}), {})

    def test_pre_adr_main_row_still_needs_a_named_waiver(self) -> None:
        """對照組：ADR 落地前的**主檔**列沒登記照擋（具名豁免的壓力不因擴面而鬆掉）。"""
        old = _synthetic_id(1, 2)
        result = {old: self._finding(old, MAIN_LEDGER_NAME, frozenset({"C2"}))}
        self.assertEqual(sorted(hard_block_offenders(result, {})), [old])
        waivers = {old: Waiver(frozenset({"C2"}), "x" * 41, "y" * 13)}
        self.assertEqual(hard_block_offenders(result, waivers), {})

    def test_family_enumeration_comes_from_the_archive_tool_ssot(self) -> None:
        """家族枚舉必須是 `ADL._family_files()`（ARCH-R60-09：掃描面不得各自為政）。"""
        expected = [p.name for p in ADL._family_files()]
        self.assertEqual([name for name, _ in read_family()], expected)
        self.assertEqual(expected[0], MAIN_LEDGER_NAME, "主檔必須排在家族第一位（主檔優先語意）")
        self.assertGreater(len(expected), 1, "家族只剩主檔——archive 檔案枚舉疑似失效")

    # ---- 上游 SSOT 引用面契約：本類是本檔既有的「對上游模組的依賴」斷言居所（上面那條
    # 家族枚舉 SSOT 就在這裡），故引用面契約併入本類，不另立鎖檔／鎖類（ARCH-R60-09 明文
    # 批評「一個 finding 一支鎖、掃描面各自為政」）。
    def test_every_upstream_ssot_reference_in_this_file_resolves(self) -> None:
        """本檔對上游（`archive_defect_log` 及其 `gate`）的每一處引用都必須解析得到。

        `DEF-101-581` 的根因級防復發：那次是上游收斂 SSOT 時刪掉本檔正在引用的名稱，
        而**兩道帳本閘門（`--check` 與 `check_defect_log_crossref`）都照印 rc=0**——它們
        稽核的是帳本內容，不是模組介面，結構上看不到跨檔引用。本鎖把「被引用的名稱消失」
        從「某天有人跑到那條路徑才發現」變成「當輪立刻紅並指名是哪個名稱、被哪幾行引用」。
        """
        problems = dangling_upstream_refs(upstream_refs(_HERE.read_text(encoding="utf-8")), ADL)
        self.assertEqual(
            problems, [],
            "本檔引用的上游 SSOT 名稱已不存在（上游重構未同步本檔引用面）：\n  "
            + "\n  ".join(problems)
            + "\n合法出口二擇一：①上游保留同一物件的公開別名（re-export，不是複本）；"
              "②本檔改引用等價的新名稱。引用面由 AST 現查，新增引用自動納保。",
        )

    def test_upstream_reference_extraction_is_not_vacuous(self) -> None:
        """正控：抽取器對本檔現行原始碼必須抽到判準真正在用的引用，否則上一條是空轉。

        逐字釘住的這幾個名稱就是判準本體實際消費的上游介面；`ADL.gate._row_cells` 更是
        `DEF-101-581` 的傷口所在（修法＝從借正則零件改成借函式），必須在保護範圍內。
        """
        refs = upstream_refs(_HERE.read_text(encoding="utf-8"))
        self.assertTrue(refs, "抽取器對本檔一無所獲 ⇒ 引用面契約整條空轉")
        for expected in ("ADL.gate", "ADL.gate._row_cells", "ADL.gate._ROW_RE",
                         "ADL.gate._ID_RE", "ADL._family_files"):
            with self.subTest(ref=expected):
                self.assertIn(expected, refs, f"抽取器沒抽到 `{expected}` ⇒ 該引用不受保護")

    def test_a_vanished_upstream_name_is_named_together_with_its_consumers(self) -> None:
        """鑑別力：沙箱拔掉一個**真的被引用**的名稱，契約鎖必須紅且指名該名稱與引用行號。

        對照組＝什麼都不拔的同型替身 ⇒ 零問題，證明紅是「拔掉」造成的而不是替身本身
        不透明。受害名稱刻意涵蓋三種形狀：巢狀函式（`_row_cells`，即真實事故那一處）、
        頂層函式（`_family_files`）、以及模組別名本身（`gate`，斷在鏈的中間節點）。
        """
        refs = upstream_refs(_HERE.read_text(encoding="utf-8"))
        self.assertEqual(
            dangling_upstream_refs(refs, _UpstreamStandin(ADL, "")), [],
            "對照組：未拔任何名稱的替身竟報出問題 ⇒ 替身不透明，本測試的紅沒有鑑別力",
        )
        for victim in ("_row_cells", "_family_files", "gate"):
            with self.subTest(victim=victim):
                problems = dangling_upstream_refs(refs, _UpstreamStandin(ADL, victim))
                self.assertTrue(problems, f"拔掉 `{victim}` 竟然沒紅 ⇒ 本契約鎖沒有牙")
                joined = "\n".join(problems)
                self.assertIn(f"`{victim}`", joined, "問題訊息未逐字指名消失的那個屬性")
                self.assertRegex(joined, r"本檔引用行號 \[\d+", "問題訊息未指出本檔的引用點")
        self.assertTrue(
            hasattr(ADL, "_family_files") and hasattr(ADL.gate, "_row_cells"),
            "真模組被本測試污染了——替身本該是唯讀轉發，突變不得外洩",
        )

    def test_every_upstream_call_site_still_matches_the_current_signature(self) -> None:
        """本檔對上游的每個呼叫點都必須與現行簽名相容（名稱面之外的另一半）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§10。"""
        problems = incompatible_upstream_calls(_HERE.read_text(encoding="utf-8"), ADL)
        self.assertEqual(
            problems, [],
            "本檔的上游呼叫點與上游現行簽名不相容（上游改簽名未同步呼叫端）：\n  "
            + "\n  ".join(problems)
            + "\n這類斷裂不會在 import 期出現，只在該行被求值時才 TypeError——"
              "冷路徑上的呼叫點可能一直綠到有人第一次走那條路，故以靜態判定攔在當輪。",
        )

    def test_a_changed_upstream_signature_is_reported_with_the_call_site(self) -> None:
        """鑑別力：沙箱把某個被呼叫的上游函式換成多一個必填參數的版本 ⇒ 必須紅並指名。

        突變對象刻意選 `_row_cells`——本檔 `row_cells()` 正是以單一位置引數呼叫它，
        而 Pkg-P7 對 `classify_row()`／`_row_id()` 做的就是這個形狀的變更（加一個必填
        `layout`）。對照組＝未換簽名的同型替身 ⇒ 零問題。
        """
        source = _HERE.read_text(encoding="utf-8")
        self.assertEqual(
            incompatible_upstream_calls(source, _UpstreamStandin(ADL)), [],
            "對照組：未動任何簽名的替身竟報出不相容 ⇒ 替身不透明，本測試的紅沒有鑑別力",
        )

        def _needs_layout(line: str, layout: tuple[int, int, int]) -> list[str]:
            raise AssertionError("本替身只供簽名檢查，不該被真的呼叫")

        problems = incompatible_upstream_calls(
            source, _UpstreamStandin(ADL, resign={"_row_cells": _needs_layout}))
        self.assertTrue(problems, "上游多要一個必填參數竟然沒紅 ⇒ 簽名契約沒有牙")
        joined = "\n".join(problems)
        self.assertIn("`ADL.gate._row_cells`", joined, "訊息未逐字指名簽名改變的那個引用")
        self.assertRegex(joined, r"本檔 :\d+ 傳入", "訊息未指出本檔的呼叫點行號")
        self.assertEqual(
            list(inspect.signature(ADL.gate._row_cells).parameters), ["line"],
            "真模組 `_row_cells` 的簽名被本測試污染了——替身突變不得外洩",
        )


class TestHardBlockOnUnwaivedRows(unittest.TestCase):
    """真實帳本家族：落入 §4.3.1 而條件未滿足的列，依射程規則該擋的就紅。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.family = read_family()
        cls.result = audit_family(cls.family, read_onboarding())

    def test_no_row_in_scope_violates_c1_or_c2(self) -> None:
        offenders = hard_block_offenders(self.result, _BASELINE_WAIVERS)
        self.assertEqual(
            offenders, {},
            "以下帳本列走 ADR-XPLAT-001 §4.3（凍結版不回補）但未滿足 C1／C2：\n"
            f"{_fmt(offenders)}\n"
            "C1＝該 DEF-ID 必須出現在 ONBOARDING.md §9 區段；"
            "C2＝分流或狀態欄必須寫出「重新評估／屆時」觸發條件。\n"
            "🔴 合法出口有兩個，都不需要動本鎖的豁免表："
            "①補齊 C1／C2；②依 §4.3.3 把狀態降為 `partial@R<n>（§4.3 條件未滿足）`。\n"
            f"（ADR 落地後的新列＝ID > {_BASELINE_ID_CEILING} 者，**不接受**豁免登記，"
            "搬進 archive 也一樣擋。）",
        )

    def test_waived_rows_do_not_fail_beyond_what_was_waived(self) -> None:
        """豁免是逐條件的：登記只寫 C2 的列若連 C1 也開始不合格，一樣要紅。"""
        overrun = {
            def_id: Finding(f.source, f.row, f.unmet - _BASELINE_WAIVERS[def_id].waived)
            for def_id, f in self.result.items()
            if def_id in _BASELINE_WAIVERS and f.unmet - _BASELINE_WAIVERS[def_id].waived
        }
        self.assertEqual(
            overrun, {},
            f"以下列的未滿足項超出其基線登記所豁免的範圍（逐條件豁免，不是整列免死）：\n"
            f"{_fmt(overrun)}",
        )

    def test_family_scan_surface_did_not_collapse(self) -> None:
        total = family_row_total(self.family)
        self.assertGreaterEqual(
            total, _MIN_FAMILY_ROWS,
            f"帳本家族只解析出 {total} 筆帳本列 < 下限 {_MIN_FAMILY_ROWS}——切格判準、"
            "家族枚舉或路徑疑似失效；本鎖拒絕在掃不到東西的情況下印綠燈。"
            "（帳本『只增不刪』＋歸檔守恆 ⇒ 這個總數只會往上；真的往下就是掃描面壞了。）",
        )

    def test_column_indices_agree_with_the_real_ledger_header(self) -> None:
        """寫死的欄位索引必須與**主檔表頭現查**一致，並與閘門的表頭定位結果對得上。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§11。"""
        text = _LEDGER.read_text(encoding="utf-8-sig")
        header = next((ln for ln in text.splitlines() if ADL.gate._HEADER_RE.match(ln)), None)
        self.assertIsNotNone(
            header, f"{MAIN_LEDGER_NAME} 查無合格表頭 ⇒ 本鎖的欄位定位失去依據")
        names = row_cells(header)
        self.assertEqual(
            (len(names), tuple(names)), (_N_COLS, _COL_HEADERS),
            f"主檔表頭與本檔宣告的欄序不一致：磁碟現查={tuple(names)}，"
            f"本檔 _COL_HEADERS={_COL_HEADERS}。\n"
            "改法：同步 _COL_HEADERS 與 _N_COLS／_IDX_ID／_IDX_DATE／_IDX_TRIAGE／_IDX_STATUS。",
        )
        self.assertEqual(
            tuple(_COL_HEADERS[i] for i in (_IDX_ID, _IDX_DATE, _IDX_TRIAGE, _IDX_STATUS)),
            (ADL.gate._ID_HEADER, "發現日期", "分流去向", ADL.gate._STATUS_HEADER),
            "索引常數沒有指到它該指的欄名（ID／發現日期／分流去向／狀態）",
        )
        self.assertEqual(
            ADL.gate._table_layout(text), (_N_COLS + 2, _IDX_ID + 1, _IDX_STATUS + 1),
            "閘門由表頭定位出的版面與本檔寫死的索引換算結果不一致"
            "（切片索引比欄位索引各多一，因 `_row_cells()` 保留首尾空片段）",
        )

    def test_adr_cited_exemplars_are_recognised_as_falling_rows(self) -> None:
        """ADR C1 逐字點名的 004／019／020／040 必須被判為落入 §4.3.1（判準與 ADR 對得上）。

        ADR 用縮寫連寫（`DEF-101-004／019／020／040`），故先對那整串字面做斷言，
        再逐一驗分類——避免用 `"DEF-101-019" in adr` 這種在縮寫下必然假紅的寫法。
        """
        self.assertIn(
            "DEF-101-004／019／020／040 的統一處置", read_adr(),
            "ADR C1 的統一處置正例清單被改寫了，請同步本測試的 cited 清單",
        )
        for def_id in ("DEF-101-004", "DEF-101-019", "DEF-101-020", "DEF-101-040"):
            with self.subTest(def_id=def_id):
                self.assertIn(
                    def_id, self.result,
                    f"{def_id} 是 ADR C1 逐字點名的統一處置正例，卻沒被判為落入 §4.3.1"
                    "——判準與 ADR 已脫鉤",
                )

    def test_adr_c2_exemplars_are_fully_compliant(self) -> None:
        """056／057 是 ADR C2 例文的來源（例文逐字抄它們），必須實測完全合規＝正控。"""
        for def_id in ("DEF-101-056", "DEF-101-057"):
            with self.subTest(def_id=def_id):
                finding = self.result.get(def_id)
                self.assertIsNotNone(
                    finding, f"{def_id} 是 ADR C2 的正例來源，卻沒被判為落入 §4.3.1"
                )
                assert finding is not None
                self.assertEqual(
                    finding.unmet, frozenset(),
                    f"{def_id} 是 ADR C2 的正例來源，若它都不合規，判準必有錯"
                    "（或該列被改壞了）",
                )
                self.assertNotIn(
                    def_id, _BASELINE_WAIVERS,
                    f"{def_id} 完全合規，不該出現在基線豁免表裡",
                )


class TestBaselineWaiverHygiene(unittest.TestCase):
    """具名基線豁免的防永久化自檢 ＋ 登記內容完整性。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.family = read_family()
        cls.index = family_row_index(cls.family)
        cls.result = audit_family(cls.family, read_onboarding())

    def test_baseline_waivers_are_not_stale(self) -> None:
        """(a) 被豁免的那一項一旦真的滿足了 → 紅，並指名刪掉該筆登記。"""
        stale: dict[str, list[str]] = {}
        for def_id, waiver in _BASELINE_WAIVERS.items():
            finding = self.result.get(def_id)
            if finding is None:
                continue  # 孤兒由下一支測試處理（那裡的訊息更精確）
            redundant = sorted(waiver.waived - finding.unmet)
            if redundant:
                stale[def_id] = redundant
        self.assertEqual(
            stale, {},
            "以下基線豁免已 stale（被豁免的條件現在已經滿足了）——**這是好消息，紅燈只是要你"
            "回收登記**：\n"
            + "\n".join(
                f"  · {k}：已滿足 {v} ⇒ "
                + ("整筆刪除" if set(v) == set(_BASELINE_WAIVERS[k].waived)
                   else f"把 {v} 從該筆的 waived 移除")
                for k, v in sorted(stale.items())
            )
            + f"\n改法：編輯 {_HERE.name}::_BASELINE_WAIVERS（整筆刪除時同步下修 "
              "_MAX_BASELINE_ENTRIES），無需改動任何生產碼或帳本。\n"
              "（豁免只能因為『條件還沒補』而存在，不能因為『沒人記得回收』而存在——"
              "這正是 R60 `_PENDING_MIGRATION_SITES` 被四方拆穿的形態。）",
        )

    def test_baseline_entries_still_exist_in_the_main_ledger_and_still_fall(self) -> None:
        """孤兒自檢：登記的列必須仍在**主檔**、且仍落入 §4.3.1（否則登記早該刪）。

        為何要求「在主檔」：本鎖對 ADR 落地前的 archive 列不設射程（見檔頭邊界），
        列一旦被歸檔，登記就不再遮蔽任何東西 ⇒ 留著等於憑空豁免，也會遮蔽「判準整體
        失效」這種假綠。
        """
        problems = []
        for def_id in sorted(_BASELINE_WAIVERS, key=_id_key):
            entry = self.index.get(def_id)
            finding = self.result.get(def_id)
            if entry is None:
                problems.append(f"{def_id}：帳本家族查無此列（改號／被刪？）")
            elif entry[0] != MAIN_LEDGER_NAME:
                problems.append(
                    f"{def_id}：該列已歸檔至 {entry[0]} ⇒ 已離開本鎖射程，此登記不再遮蔽"
                    "任何東西，必須刪除"
                )
            elif finding is None:
                problems.append(f"{def_id}：該列已不落入 §4.3.1（欄位敘述已改？）")
        self.assertEqual(
            problems, [],
            "以下基線豁免已無對應標的，登記必須刪除：\n  " + "\n  ".join(problems),
        )

    def test_baseline_cannot_admit_post_adr_rows(self) -> None:
        """(b) 基線 ID 上界：登記的每一列都必須是 ADR 落地前開的列。"""
        problems = baseline_admission_problems(_BASELINE_WAIVERS, self.index)
        self.assertEqual(
            problems, [],
            "以下登記結構上不得入表——**ADR 落地後的新列不得被 grandfather**。請走 "
            "ADR §4.3.3 的合法出口（狀態降為 `partial@R<n>（§4.3 條件未滿足）`）或直接"
            "補齊 C1／C2：\n  " + "\n  ".join(problems),
        )

    def test_baseline_admission_has_teeth_on_a_post_adr_row(self) -> None:
        """(b) 的鑑別力注入：這正是 SD-R60-R2-05 ① 用來證偽 round 2 日期日界的那個構造。

        SD 的構造＝「合成列的發現日期填 ADR 落地當日 ＋ 登記進表 ＋ 上限 +1」⇒ round 2
        全綠。改用 ID 上界後，同一個構造在**日期完全合法**（甚至等於上界列當天）的情況下
        仍必須紅，因為新列的 ID 必然大於上界。
        """
        ceiling_row = self.index.get(_BASELINE_ID_CEILING)
        self.assertIsNotNone(
            ceiling_row, f"基線上界 {_BASELINE_ID_CEILING} 必須是帳本家族裡真實存在的列"
        )
        assert ceiling_row is not None
        same_day = ceiling_row[1].date
        sid = _synthetic_id(101, _id_key(_BASELINE_ID_CEILING)[1] + 1)
        index = dict(self.index)
        index[sid] = (
            MAIN_LEDGER_NAME,
            Row(def_id=sid, date=same_day, triage="凍結版不回補",
                status="wontfix+凍結版紀律", lineno=1),
        )
        waivers = {**_BASELINE_WAIVERS,
                   sid: Waiver(frozenset({"C1", "C2"}), "x" * 41, "y" * 13)}
        problems = baseline_admission_problems(waivers, index)
        self.assertEqual(len(problems), 1, f"預期只指名合成新列一處，實得：{problems}")
        self.assertIn(sid, problems[0])
        self.assertIn("ADR 落地後才開的列", problems[0])

    def test_baseline_admission_also_rejects_a_back_numbered_late_row(self) -> None:
        """輔助判準的鑑別力：ID 回填成上界內的未用號碼，但發現日期晚於上界列 ⇒ 仍紅。"""
        ceiling_row = self.index[_BASELINE_ID_CEILING][1]
        # 現查一個「上界內但尚未被用掉」的流水號——刻意不寫死號碼：帳本會繼續長，
        # 寫死的空號隨時可能被真的用掉（本測試初版就撞上真實列）。
        # round 3 起共用 `unused_ids_below_ceiling()`：同一段「找空號」邏輯本檔原本有兩份
        # （這裡一份、可觸達性揭露一份），收成一支＝本輪「只准合併」的同一條紀律。
        free = unused_ids_below_ceiling(self.index, _BASELINE_ID_CEILING)
        sid = free[0] if free else None
        self.assertIsNotNone(sid, "上界內找不到任何未用號碼——本測試的前提不成立")
        assert sid is not None
        index = dict(self.index)
        index[sid] = (
            MAIN_LEDGER_NAME,
            Row(def_id=sid, date="2099-01-01", triage="凍結版不回補",
                status="wontfix+凍結版紀律", lineno=1),
        )
        self.assertLess(ceiling_row.date, "2099-01-01", "合成日期必須晚於上界列日期")
        problems = baseline_admission_problems(
            {sid: Waiver(frozenset({"C2"}), "x" * 41, "y" * 13)}, index)
        self.assertEqual(len(problems), 1, f"預期只指名合成列一處，實得：{problems}")
        self.assertIn("疑似回填未用號碼的新列", problems[0])

    def test_baseline_admission_fails_loud_when_the_ceiling_is_unanchored(self) -> None:
        """上界本身抽不到對應列（打錯字／被刪）時必須紅，不得靜默放行全部登記。"""
        problems = baseline_admission_problems(_BASELINE_WAIVERS, {})
        self.assertEqual(len(problems), 1)
        self.assertIn("上界失去錨點", problems[0])

    def test_baseline_size_does_not_exceed_the_cap(self) -> None:
        """筆數不得超過上限常數。

        ⚠️ 這一支**只**保證「≤ 上限」；「上限只准往下改」由 `TestShrinkOnlyRatchet`
        機械保證。round 2 只有這一支卻在檔頭宣稱有 shrink-only 機制，SD 實測把上限改大
        不會紅（改小才紅）＝宣稱與實作不符，故拆成兩件事並各自說清楚。
        """
        self.assertLessEqual(
            len(_BASELINE_WAIVERS), _MAX_BASELINE_ENTRIES,
            f"基線豁免筆數 {len(_BASELINE_WAIVERS)} > 上限 {_MAX_BASELINE_ENTRIES}。"
            "要往上改請先讀本檔檔頭的設計說明並在 PR 說明為何 §4.3.3 的降級出口不適用"
            "（且棘輪會擋下調升）",
        )

    def test_every_waiver_documents_why_and_owner(self) -> None:
        """登記必附「為何當時沒滿足」與「承接者」，且豁免項只能是 C1／C2。"""
        for def_id, waiver in sorted(_BASELINE_WAIVERS.items()):
            with self.subTest(def_id=def_id):
                self.assertTrue(waiver.waived, "豁免項不得為空集合（那是無意義的登記）")
                self.assertLessEqual(waiver.waived, {"C1", "C2"})
                self.assertGreaterEqual(len(waiver.why), 40, "『為何當時沒滿足』太短，不算交代")
                self.assertGreaterEqual(len(waiver.owner), 12, "『承接者』必須具名到人／包")

    def test_every_waiver_owner_names_a_round_or_declares_unassigned(self) -> None:
        """承接者必須指向存在的輪次或明標「未指派」（R59 硬規則②，見 Scan_Dimensions）。

        round 2 寫「下次觸及本列的輪次」＝非具名輪次，兩者皆不是 ⇒ 正是該規則要擋的死信。
        """
        for def_id, waiver in sorted(_BASELINE_WAIVERS.items()):
            with self.subTest(def_id=def_id):
                named_round = re.search(r"R\d+", waiver.owner) is not None
                self.assertTrue(
                    named_round or "未指派" in waiver.owner,
                    f"{def_id} 的承接者既未指名輪次（R<n>）也未明標「未指派」："
                    f"{waiver.owner!r}",
                )

    def test_baseline_disclosure_in_adr_section_7_is_biconditional(self) -> None:
        """基線豁免存在 ⟺ ADR §7「未結落差」必須揭露它（**雙向**，故永不空轉）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§12。"""
        sec7 = adr_section_7(read_adr())
        self.assertEqual(
            "_BASELINE_WAIVERS" in sec7, bool(_BASELINE_WAIVERS),
            "ADR §7 對本檔基線豁免的揭露與實況不一致："
            f"表內筆數={len(_BASELINE_WAIVERS)}、§7 提及={'_BASELINE_WAIVERS' in sec7}。"
            "還有豁免就必須在 §7 具名揭露；豁免清空了就必須把那一列刪掉（§7 自訂規則：閉合即刪）。",
        )


class TestIdCeilingBypassReachabilityIsLive(unittest.TestCase):
    """檔頭邊界①「ID 上界擋不住雙欄位造假」的**可觸達性**必須是現算的，不是散文估計。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§13。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.index = family_row_index(read_family())

    def test_the_enumerator_agrees_with_the_real_ledger(self) -> None:
        """正控（真實資料）：現查出來的每個空號都真的不在家族索引內、且都在上界之下。"""
        ceiling_key = _id_key(_BASELINE_ID_CEILING)
        for sid in unused_ids_below_ceiling(self.index, _BASELINE_ID_CEILING):
            with self.subTest(sid=sid):
                self.assertNotIn(sid, self.index, "被報成空號的號碼其實有對應列")
                self.assertLess(_id_key(sid), ceiling_key, "空號不得越過上界")

    def test_the_enumerator_has_teeth_on_a_synthetic_index(self) -> None:
        """注入：合成一個「號碼連續無洞」的索引 ⇒ 空清單；挖掉一個 ⇒ 恰好報那一個。

        這支才是鑑別力來源：真實資料只能證明「現在有空號」，證不了「沒有空號時會回空」。
        """
        ceiling = _synthetic_id(1, 5)
        full = {
            _synthetic_id(1, n): (MAIN_LEDGER_NAME,
                                  Row(def_id=_synthetic_id(1, n), date="2026-01-01",
                                      triage="x", status="y", lineno=n))
            for n in range(1, _id_key(ceiling)[1])
        }
        self.assertEqual(unused_ids_below_ceiling(full, ceiling), [])
        hole = _synthetic_id(1, 3)
        punched = {k: v for k, v in full.items() if k != hole}
        self.assertEqual(unused_ids_below_ceiling(punched, ceiling), [hole])

    def test_the_header_discloses_the_bypass_while_free_numbers_remain(self) -> None:
        """雙向綁定：還有空號 ⟺ 檔頭必須寫著那句可觸達性揭露。

        · 空號還在卻把揭露刪掉／改寫 ⇒ 紅（讀者會回到「需要運氣」的誤讀）。
        · 空號真的用光了卻還留著「現查即有」⇒ 紅（那句話變成不實陳述）。
        刻意寫成雙條件而不是 `if free: assert ...`——後者在空號用光後就退化成恆綠空測試，
        正是本檔 `test_baseline_disclosure_in_adr_section_7_is_biconditional` 已經處理過的
        同一種假綠形態。
        """
        free = unused_ids_below_ceiling(self.index, _BASELINE_ID_CEILING)
        disclosed = _REACHABILITY_DISCLOSURE in (__doc__ or "")
        self.assertEqual(
            bool(free), disclosed,
            f"檔頭邊界①的可觸達性揭露與現況不一致：現查空號存在={bool(free)}、"
            f"檔頭有揭露={disclosed}。空號還在就必須留著「{_REACHABILITY_DISCLOSURE}」"
            "那句；空號用光了就必須改寫它（並在此說明是哪一輪把它填滿的）。"
            "🔴 訂正時**不要**在散文裡補上數量——現查值是 "
            f"{len(free)}，寫進去就是下一個 stale 站點，且會被本檔的"
            " TestThisLockObeysItsOwnNoHardcodedCountRule 當場判為犯規。",
        )


class TestShrinkOnlyRatchet(unittest.TestCase):
    """(c) shrink-only 棘輪：兩個門檻常數只准往下改，對 HEAD 版本機械比對。

    WHY 這一類必須存在（SD-R60-R2-05 ②）：round 2 的「shrink-only」只是檔頭的一句宣稱，
    唯一的斷言是「筆數 ≤ 上限」——SD 實測把上限往上改**不會紅**。宣稱有機制而實際沒有，
    比老實承認是人審慣例更糟，因為它讓讀者停止懷疑。
    """

    def test_extraction_is_not_vacuous_on_the_current_source(self) -> None:
        """正控：抽取器對本檔現行原始碼必須抽得到兩個常數，且自比自為零違規。

        這支的作用是防「正則被改壞 ⇒ 抽不到 ⇒ 棘輪永遠沉默」：抽不到會被
        `ratchet_problems` 當違規報出來，故本斷言同時覆蓋抽取器本身。
        """
        self.assertEqual(
            ratchet_problems(_HERE.read_text(encoding="utf-8"),
                             _MAX_BASELINE_ENTRIES, _BASELINE_ID_CEILING),
            [],
        )

    def test_raising_either_constant_is_detected(self) -> None:
        """注入：餵一份「上一版較低」的合成原始碼 ⇒ 兩個常數的調升都必須被逐一指名。"""
        prev = (
            "_MAX_BASELINE_ENTRIES = 1\n"
            f'_BASELINE_ID_CEILING = "{_synthetic_id(1, 1)}"\n'
        )
        problems = ratchet_problems(prev, _MAX_BASELINE_ENTRIES, _BASELINE_ID_CEILING)
        self.assertEqual(len(problems), 2, f"預期兩個常數各報一處，實得：{problems}")
        self.assertIn("_MAX_BASELINE_ENTRIES", problems[0])
        self.assertIn("_BASELINE_ID_CEILING", problems[1])

    def test_lowering_or_keeping_constants_is_accepted(self) -> None:
        """對照組：上一版較高（＝本版下修）或完全相同 ⇒ 零違規。"""
        higher = (
            f"_MAX_BASELINE_ENTRIES = {_MAX_BASELINE_ENTRIES + 1}\n"
            f'_BASELINE_ID_CEILING = "{_synthetic_id(999, 1)}"\n'
        )
        self.assertEqual(
            ratchet_problems(higher, _MAX_BASELINE_ENTRIES, _BASELINE_ID_CEILING), [])

    def test_renaming_a_constant_is_reported_not_silently_skipped(self) -> None:
        """改名／改寫常數不得讓棘輪靜默失效——抽不到就是紅。"""
        problems = ratchet_problems("# 上一版把常數改名了\n",
                                    _MAX_BASELINE_ENTRIES, _BASELINE_ID_CEILING)
        self.assertEqual(len(problems), 2)
        for problem in problems:
            self.assertIn("棘輪等於失效", problem)

    def test_constants_never_increase_versus_frozen_baseline(self) -> None:
        """真棘輪（R67 round 2 起）：與**簽入本檔的凍結基準**比對，與 git 狀態無關。

        取代原本的 `test_constants_never_increase_versus_head`：那一支在它唯一被消費的
        時點（pre-push／CI，皆在 commit 之後）恆真，SA 沙箱實證門檻可被單方面放大十餘倍
        而全綠。現版在髒樹／乾淨樹／CI checkout 行為完全相同，也不再有「取不到基準 ⇒
        skip」的 fail-open 分支可走。
        """
        problems = frozen_ratchet_problems()
        self.assertEqual(
            problems, [],
            "shrink-only 棘輪被違反（與凍結基準比對）：\n  " + "\n  ".join(problems)
            + "\n這兩個常數是「哪些列算舊列」與「能登記幾筆」的唯一開關，調升等於為新列開門。",
        )

    def test_ratchet_is_independent_of_git_state(self) -> None:
        """🔴 核心結構鎖（SA-R67-08）：棘輪全程不得呼叫外部行程（git）。

        舊實作在此鎖下必紅（它跑 `git show HEAD:<本檔>`）。這一條同時封死兩件事：
        (1) 基準被 commit 自我對齊的恆真陷阱；(2)「git 取不到基準 ⇒ 整支 skip」的
        fail-open。只鎖某幾個常數值是不夠的——那樣任何人把基準改回 git 導出量都沒有訊號。
        """
        def _boom(*_a, **_kw):  # pragma: no cover - 只為證明沒被呼叫
            raise AssertionError(
                "棘輪呼叫了外部行程——基準又變回 git 導出量了（SA-R67-08 回歸）"
            )

        with mock.patch("subprocess.run", _boom), \
             mock.patch("subprocess.check_output", _boom), \
             mock.patch("subprocess.Popen", _boom):
            self.assertEqual(frozen_ratchet_problems(), [])
            # 護欄層那一側的同型斷言：檔數棘輪本輪已由行數棘輪取代（見 `guard_line_problems`
            # 上方區塊註解），此處改驗接手者同樣不碰外部行程。
            self.assertEqual(
                guard_line_problems(
                    _FROZEN_GUARD_LINES, guard_lines_in_worktree(), guard_surface_escapes(),
                    drift_tolerance=_GUARD_LINE_DRIFT_TOLERANCE,
                ),
                [],
            )

    def test_raising_a_constant_is_red_even_when_the_worktree_is_clean(self) -> None:
        """缺陷注入（本次修法存在的理由）：只改門檻、基準不動 ⇒ 必紅。

        這正是舊實作在 commit 之後會放行的情境（SA 沙箱：改大→commit→全綠）。現在與 git
        狀態無關，恆紅。兩個常數各注入一次，證明不是只有其中一個掛著鎖。
        """
        raised = frozen_ratchet_problems(current_max=_FROZEN_MAX_BASELINE_ENTRIES + 1)
        self.assertTrue(
            any("_MAX_BASELINE_ENTRIES" in p for p in raised),
            f"調升 _MAX_BASELINE_ENTRIES 未被偵測，實得：{raised}",
        )
        moved = frozen_ratchet_problems(
            current_ceiling=_synthetic_id(999, 1),
        )
        self.assertTrue(
            any("_BASELINE_ID_CEILING" in p for p in moved),
            f"調升 _BASELINE_ID_CEILING 未被偵測，實得：{moved}",
        )

    def test_frozen_baseline_matches_the_live_thresholds(self) -> None:
        """基準新鮮度：凍結基準必須與現行門檻逐字相等。

        WHY（維持張力，同 `_TIER_BASELINE` 的新鮮度鎖）：門檻合法下修後若不同步下修基準，
        基準就會停在舊高點，之後可以無聲地把門檻「調回」那個高點——棘輪的餘裕就是它的破口。
        要求相等 ⇒ 任何門檻異動都必須動到基準那一行，方向在 diff 上一望即知。
        """
        self.assertEqual(_MAX_BASELINE_ENTRIES, _FROZEN_MAX_BASELINE_ENTRIES)
        self.assertEqual(_BASELINE_ID_CEILING, _FROZEN_BASELINE_ID_CEILING)


class TestGuardLayerRatchet(unittest.TestCase):
    """(d) 護欄層棘輪：`tools/tests/` 這一層的**淨行數**只准往下走（`DEF-101-561③`）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§14。"""

    def test_the_worktree_enumerator_is_not_vacuous(self) -> None:
        """正控：列舉器必須至少找得到**本檔自己**，且自比自為零違規。

        自錨（用本檔的相對路徑）而不是釘一個數字：數字是 stale 站點，而「本檔存在」是
        這支測試正在執行這件事的必然推論 ⇒ 永不過期，卻仍能抓到 pattern／路徑寫壞
        （寫壞就列不到自己，紅）。
        """
        current = guard_files_in_worktree()
        self.assertIn(
            _SELF_REL, current,
            f"工作樹列舉器找不到本檔（{_SELF_REL}）——pattern／路徑寫壞了？"
            "列舉器一旦回空集合，棘輪比較會恆真通過＝靜默失效",
        )

    def test_the_counted_surface_is_the_root_gate_pattern(self) -> None:
        """SSOT 綁定：計數面必須等於根層閘門 discover 用的 pattern，兩邊漂移即紅。

        WHY：本棘輪的正當性完全建立在「數的就是閘門會跑的那批鎖檔」上。閘門改 pattern
        而這裡沒跟，數的就是另一個集合，裁決的射程會靜默偏掉。
        延後 import：`run_root_unittests` 於 import 期會做 stdio 手術（`_stdio_utf8`），
        不進本檔的 import 期路徑；同 `test_doc_loc_baseline_freshness_r60.py` 的既有作法。
        """
        import run_root_unittests  # noqa: PLC0415

        self.assertEqual(
            _GUARD_FILE_PATTERN, run_root_unittests._PATTERN,
            "本檔的計數 pattern 與 run_root_unittests._PATTERN 已漂移——"
            "後者是 SSOT，請改本檔這一側",
        )

    def test_the_line_ratchet_took_over_and_has_teeth(self) -> None:
        """接手證明：檔數棘輪退場後，行數棘輪必須真的在守，且注入會紅。

        WHY 這一支存在：R77 移除檔數棘輪的理由是它**把病換了個地方長**——檔數被釘住，
        成長就全部灌進既有巨檔（同期行數翻倍而判準全程綠）。移除一道鎖若不同時證明接手者
        有牙，等於淨損一道防護；這支測試就是那個證明。
        """
        current = guard_lines_in_worktree()
        self.assertEqual(
            guard_line_problems(_FROZEN_GUARD_LINES, current, guard_surface_escapes(),
                                drift_tolerance=_GUARD_LINE_DRIFT_TOLERANCE),
            [],
            "行數棘輪對現況應為零違規（控制組）",
        )
        shrunk = dict(_FROZEN_GUARD_LINES)
        first = sorted(shrunk)[0]
        shrunk[first] = max(0, shrunk[first] - 1000)
        self.assertTrue(
            guard_line_problems(shrunk, current),
            "把凍結基準人為壓低 1000 行（＝製造一次淨成長）後行數棘輪仍不紅 ⇒ 它沒有牙，"
            "檔數棘輪的退場就變成淨損一道防護",
        )

    # ── R79 收斂包：淨額為零的「A 減 B 增」對調必須說話 ──────────────────────
    def test_a_net_zero_swap_is_red(self) -> None:
        """🔴 注入＝**乾淨 HEAD 上的實況重演**：兩支檔一增一減、總量不變 ⇒ `[逐檔漂移]` 必紅。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§15。"""
        current = dict(guard_lines_in_worktree())
        names = sorted(set(_FROZEN_GUARD_LINES) & set(current))
        self.assertGreaterEqual(len(names), 2, "共同鍵不足兩支，注入基底已失效")
        swapped = dict(current)
        swapped[names[0]] -= 7
        swapped[names[1]] += 7
        self.assertEqual(
            sum(swapped.values()), sum(current.values()), "注入本身必須是淨額為零的對調")
        problems = guard_line_problems(
            _FROZEN_GUARD_LINES, swapped, drift_tolerance=_GUARD_LINE_DRIFT_TOLERANCE)
        self.assertTrue(
            any("[逐檔漂移]" in p for p in problems),
            f"淨額為零的 A 減 B 增仍被放行 ⇒ 這就是 R79 抓到的既成事實；實得：{problems}")
        self.assertFalse(
            [p for p in problems if "[成長]" in p or "[基準過時]" in p],
            "本注入不該驚動 (4)(5)，否則證明不了是新那一款在說話（零串音）")

    def test_the_drift_criterion_does_not_fire_on_a_matching_table(self) -> None:
        """對照組：表與磁碟逐檔相符時不得說話——否則新款只是恆紅（那種鎖會被整道關掉）。"""
        current = guard_lines_in_worktree()
        self.assertEqual(guard_line_drift(current, current), [])
        self.assertEqual(
            guard_line_problems(current, current, drift_tolerance=0), [])

    def test_the_repin_command_shows_the_drift_even_at_net_zero(self) -> None:
        """R79：重釘入口自己必須看得見那個盲區。

        修前實況：三支檔失真而 `--print-guard-lines` 首行印 `(+0)`、尾行印 `+0` 的稽核列
        草稿 ⇒ 照流程走的人只會看到「不需要重釘」。一個看不見自己盲區的入口，會讓盲區
        永遠留在原地。這裡不真跑子行程（那由 `TestRepinCommandIsReal` 端到端驗），只斷言
        輸出裡確實有那一行、且它的計數來自 `guard_line_drift`（同一份實作，非第二份）。
        """
        import io  # noqa: PLC0415
        from contextlib import redirect_stdout  # noqa: PLC0415

        buf = io.StringIO()
        with redirect_stdout(buf):
            _print_guard_lines()
        body = buf.getvalue()
        live = guard_line_drift(_FROZEN_GUARD_LINES, guard_lines_in_worktree())
        self.assertIn(f"# 逐檔漂移 {len(live)} 支", body)
        for name, before, after in live:
            self.assertIn(f"#   DIFF {name} {before} -> {after}", body)

    # ── R78 ARCH-01：重釘必須留下淨額與理由 ────────────────────────────────
    def test_the_repin_log_accounts_for_the_frozen_table(self) -> None:
        """主牙：稽核痕跡表尾的新總量必須逐字等於凍結表實際總量。

        WHY：逐列手改整張表與「順手更新一下」在機械上原本無法區分（實測 `a7a3080` 一個
        commit 內量測面 +3505 而閘門 rc=0）。要求對帳之後，重釘不寫理由＝紅。
        """
        problems = repin_log_problems(
            _GUARD_LINES_REPIN_LOG, sum(_FROZEN_GUARD_LINES.values()),
            history_digest=_REPIN_LOG_HISTORY_SHA256,
            prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
            max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL,
            regression_lane=_REGRESSION_LANE_LOG)
        self.assertEqual(problems, [], "重釘稽核痕跡不合規：\n  " + "\n  ".join(problems))

    def test_repinning_without_logging_a_reason_is_red(self) -> None:
        """注入①：凍結表被改動（總量 +1）卻沒補一列 ⇒ `[未對帳]` 必紅。"""
        total = sum(_FROZEN_GUARD_LINES.values())
        problems = repin_log_problems(_GUARD_LINES_REPIN_LOG, total + 1)
        self.assertTrue(problems, "改了凍結表而不補稽核列竟然放行 ⇒ ARCH-01 沒有被修")
        self.assertTrue(any("[未對帳]" in p for p in problems), problems)

    # ── R80 收尾包：款(9) 的紅側自證（落地當輪只有綠側對照組，等於沒有牙）────────
    def test_a_positive_repin_without_a_deletion_account_is_red(self) -> None:
        """🔴 注入＝款(9) 的**紅側**：淨額為正卻沒交代刪了什麼 ⇒ `[未附刪除清單]` 必紅。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§16。"""
        def _judge(rnd: str, delta: int, reason: str) -> list[str]:
            row = (rnd, 1000, 1000 + delta, delta, reason)
            return [p for p in repin_log_problems((row,), 1000 + delta)
                    if "[未附刪除清單]" in p]

        home = "CrossPlatform_R81_Scan_Findings.md"
        long_enough = "理由夠長夠長夠長夠長夠長夠長夠長夠長，"
        self.assertTrue(_judge("R81", 500, long_enough), "兩個記號都沒有竟然放行")
        self.assertTrue(
            _judge("R81", 500, long_enough + _NOT_NET_SUBTRACTION_TOKEN),
            "承認了是非淨減法輪、卻沒指名逐檔清單的家竟然放行——清單無家＝沒有清單")
        self.assertTrue(
            _judge("R81", 500, f"{long_enough}刪 3 行，清單見 {home}"),
            "刪除交代（3 行）遠少於淨額（500）竟然放行 ⇒ 數量比較沒有真的在做")
        self.assertFalse(
            _judge("R81", 500, f"{long_enough}刪 500 行，逐檔清單見 {home}"),
            "足量刪除交代＋指名清單是本款指定的合法形態，判紅就是恆紅（那種鎖會被關掉）")
        self.assertFalse(
            _judge("R81", -5, long_enough), "淨額為負仍被本款判紅 ⇒ 它在懲罰正確方向")

    # ── R84 ARCH-01：重釘要付代價（款(10)(11)＋後設鎖）────────────────────────
    def _rising(self, no: int, delta: int = 100) -> tuple[str, int, int, int, str]:
        """一列「淨額為正且已交代」的合成重釘（供款(10)(11) 的紅綠兩側共用）。"""
        return (f"R{no}", 1000, 1000 + delta, delta,
                f"合成列，理由夠長夠長夠長 {_NOT_NET_SUBTRACTION_TOKEN} "
                f"CrossPlatform_R{no}_Scan_Findings.md")

    def test_the_real_repin_log_stays_inside_the_cost_envelope(self) -> None:
        """綠側（真表）：款(10)(11) 對現況零違規——**且這正是「不追溯」的證據**。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§17。"""
        self.assertEqual(
            repin_growth_problems(_GUARD_LINES_REPIN_LOG,
                                  regression_lane=_REGRESSION_LANE_LOG), [],
            "款(10)(11) 對真表說話了——它們刻意不追溯到 "
            f"R{_REPIN_ROUND_CAP_SINCE} 之前，請檢查生效點是否被改動（R117 起分軌："
            "回歸鎖軌淨額不計入本款，見 _REGRESSION_LANE_LOG）")
        nets = repin_round_nets(_GUARD_LINES_REPIN_LOG)
        self.assertTrue(nets, "稽核痕跡空了 ⇒ 淨額又回到「不出現在任何地方」")
        #: 🔴 R85 收尾單人窗口訂正（把動工中的預測寫成契約、當輪即被證偽）——立案原文＝
        #: Guard_Repin 證據檔 §B-12。「為何是訂正不是放寬」三條論證（要求保留／到期時點
        #: 釘死於 `_NET_SUBTRACTION_DUE_ROUND` 且不留延期參數、刻意不複寫該字面以免超前
        #: 帳本輪號／斷言由「已達成」改「尚未到期」）與「R85 為何達不到（算術非判斷）」
        #: 全文搬至 CrossPlatform_Guard_Line_History.md〈淨減法到期斷言訂正 WHY〉節。
        latest_round = max(no for no, _ in nets)
        self.assertTrue(
            any(delta <= 0 for _no, delta in nets)
            or latest_round < _NET_SUBTRACTION_DUE_ROUND,
            f"整段稽核痕跡至今**一列都沒有下降過**（實得逐輪淨額 {nets}），"
            f"而最新列已是 R{latest_round} ≥ 到期輪 R{_NET_SUBTRACTION_DUE_ROUND}"
            "——款(11)／ADR-XPLAT-002 §8.1 item 15 的淨減法義務**到期未兌現**。"
            "出口只有一個：讓某一輪的逐輪加總 ≤ 0（見 Architect R85 的分桶建議："
            "把 `_FROZEN_GUARD_LINES` 按『守生產碼／守散文／守自己』拆開，"
            "後兩桶 shrink-only——那才是能真的往下走的結構）")

    def test_a_third_consecutive_rising_round_is_red(self) -> None:
        """🔴 注入＝款(11) 的主牙：連續三輪淨額為正 ⇒ `[只升不降]` 必紅。

        這是 ARCH-01 的缺陷本體本身：立案時「重釘」的唯一成本是補一列紀錄，於是每一次
        都通過。三格一組（兩輪綠／三輪紅／中間插一輪 ≤ 0 又綠）證明它既有牙、又不是
        恆紅——出口存在且明確（讓某一輪淨額 ≤ 0），這是本 repo 對「紅了要有出路」的要求。
        """
        since = _REPIN_ROUND_CAP_SINCE
        two = tuple(self._rising(since + i) for i in range(2))
        self.assertEqual(
            [p for p in repin_growth_problems(two) if "[只升不降]" in p], [],
            f"連兩輪上升就判紅 ⇒ 比宣告的上限 {_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS} 更嚴，"
            "本輪合法的重釘會做不到")
        three = (*two, self._rising(since + 2))
        problems = repin_growth_problems(three)
        self.assertTrue(
            any("[只升不降]" in p for p in problems),
            f"連續三輪只升不降竟然放行 ⇒ ARCH-01 沒有被修；實得：{problems}")
        self.assertFalse(
            [p for p in problems if "[超出每輪上限]" in p],
            "本注入不該驚動款(10)，否則證明不了是方向那一款在說話（零串音）")
        healed = (*two,
                  (f"R{since + 2}", 1000, 900, -100, "合成列：把兩支鎖檔合併，淨額為負"),
                  self._rising(since + 3))
        self.assertEqual(
            [p for p in repin_growth_problems(healed) if "[只升不降]" in p], [],
            "中間插入一輪淨額 ≤ 0 之後仍紅 ⇒ 連續計數沒有歸零，那條出口是假的")

    def test_a_round_that_exceeds_the_net_cap_is_red(self) -> None:
        """注入＝款(10)：單輪淨額超過上限 ⇒ `[超出每輪上限]` 必紅（踩線那格為綠）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§18。"""
        since, cap = _REPIN_NET_CAP_SCHEDULE[-1]
        at_par = (self._rising(since, cap),)
        self.assertEqual(
            [p for p in repin_growth_problems(at_par) if "[超出每輪上限]" in p], [],
            "淨額等於上限竟然判紅 ⇒ 上限的語意變成「嚴格小於」，與訊息文字不符")
        over = (self._rising(since, cap + 1),)
        self.assertTrue(
            any("[超出每輪上限]" in p for p in repin_growth_problems(over)),
            "淨額超過上限竟然放行 ⇒ 款(10) 沒有牙")
        split = (self._rising(since, cap // 2 + 1), self._rising(since, cap // 2 + 1))
        self.assertTrue(
            any("[超出每輪上限]" in p for p in repin_growth_problems(split)),
            "把一輪的成長拆成兩列就繞過上限 ⇒ 計數單位必須是「輪」而不是「列」")

    def test_the_effective_round_anchor_is_the_widest_escape_hatch(self) -> None:
        """🔴 F3／B-1 注入：`_REPIN_ROUND_CAP_SINCE` 一旦被推遲，款(10)(11) 整段失效。

        本格先證明那個逃生口**是真的**（否則下一格的後設鎖是在守一件不存在的事），
        再由下一格證明它已經被鎖住。分兩格而不是併成一格：一格證「病在」、一格證「藥有效」，
        併起來的話藥失效時病那半仍會綠（本檔零串音紀律的同一句話）。
        """
        since = _REPIN_ROUND_CAP_SINCE
        rising = tuple(self._rising(since + i) for i in range(4))
        self.assertTrue(
            any("[只升不降]" in p for p in repin_growth_problems(rising)),
            "四輪連升在現行生效點下竟然放行 ⇒ 這一格的前提不成立，後面證不了逃生口")
        self.assertEqual(
            repin_growth_problems(rising, since=since + 4), [],
            "把生效點推到那四輪之後竟然還判得到 ⇒ 本格對「分母被清空」這件事失明，"
            "請確認 `since` 真的在過濾輪次")

    def test_the_cost_constants_can_only_be_tightened(self) -> None:
        """後設鎖：三個代價常數只准往更嚴的方向改（放寬即紅、收緊為綠）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§19。"""
        self.assertEqual(
            repin_cost_ratchet_problems(), [],
            "現行代價常數已高於簽入的凍結基準——調升被禁止，請改回或連同基準一起下修")
        self.assertTrue(
            repin_cost_ratchet_problems(current_cap=_FROZEN_REPIN_ROUND_NET_CAP + 1),
            "調高每輪淨額上限竟然放行 ⇒ 後設鎖沒有牙")
        self.assertTrue(
            repin_cost_ratchet_problems(
                current_run=_FROZEN_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS + 1),
            "調高「連續上升輪數」上限竟然放行 ⇒ M1 的機械面可以被一行字取消掉")
        self.assertTrue(
            repin_cost_ratchet_problems(
                current_since=_FROZEN_REPIN_ROUND_CAP_SINCE + 1),
            "把生效輪次往後推竟然放行 ⇒ 上一格證明的那個逃生口仍然開著："
            "門檻守得再嚴，判準的分母可以被一行 diff 清空")
        self.assertEqual(
            repin_cost_ratchet_problems(
                current_cap=_FROZEN_REPIN_ROUND_NET_CAP - 1,
                current_run=max(0, _FROZEN_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS - 1),
                current_since=_FROZEN_REPIN_ROUND_CAP_SINCE - 1,
                # 零串音：本格只問「三個常數是否被判成更嚴」，`current_cap` 用的是
                # 遠早於現行到期義務的歷史凍結值（2600 那個量級），與「到期輪 R101 round-label-ok
                # 是否已兌現」是完全不同的問題（後者已由
                # `test_the_net_cap_carries_a_due_date_that_turns_red_on_its_own`
                # 專責覆蓋）。不隔開的話，一旦稽核痕跡走到 due_round，這裡的合成
                # 值就會被款(12) 意外串音，證明不了是「方向」那三款在說話。
                latest_round=_REPIN_NET_CAP_DUE_ROUND - 1),
            [], "把三個常數都往更嚴的方向改竟然判紅 ⇒ 後設鎖在懲罰正確方向"
                "（`SINCE` 的「更嚴」方向是**變小**——更早生效＝涵蓋更多輪）")

    def test_the_net_cap_schedule_can_only_grow_tighter_and_never_be_rewritten(
        self,
    ) -> None:
        """🔴 R85：分段上限表的三條形狀鎖各自紅綠自證（真表為綠）。

        WHY 分三種注入：改寫既有列＝回頭改變已收輪次當時受判的尺（那些列補不回來）；輪號
        不遞增＝`net_cap_for_round()` 的「末列在位」語意不成立；追加更寬的上限＝繞過只看
        純量的 `_FROZEN_REPIN_ROUND_NET_CAP`。任一失效，款(10) 就能被一行 diff 關掉。
        """
        base = _FROZEN_REPIN_NET_CAP_SCHEDULE
        self.assertEqual(net_cap_schedule_problems(), [], "真表被形狀鎖判紅")
        self.assertEqual(
            net_cap_for_round(base[0][0]), base[0][1],
            "生效點那一輪拿到的不是它當時在位的上限 ⇒ 下修變成追溯，"
            "而被追溯的那些列受款(7) 指紋保護、補不回來（R85 立案事實）")
        rewritten = ((base[0][0], base[0][1] + 1), *base[1:])
        self.assertTrue(
            any("[上限表被改寫]" in p
                for p in net_cap_schedule_problems(rewritten, base)),
            "就地把既有列的上限改寬竟然放行 ⇒ append-only 只是一句話")
        self.assertTrue(
            any("[上限表輪號未遞增]" in p for p in net_cap_schedule_problems(
                (*base, (base[-1][0], base[-1][1])), base)),
            "輪號沒有遞增竟然放行 ⇒ 「最後一列在位」的語意不成立")
        self.assertTrue(
            any("[上限表被放寬]" in p for p in net_cap_schedule_problems(
                (*base, (base[-1][0] + 1, base[-1][1] + 1)), base)),
            "追加一列更寬的上限竟然放行 ⇒ 純量後設鎖看不到表，代價機制被繞過")
        self.assertEqual(
            net_cap_schedule_problems(
                (*base, (base[-1][0] + 1, base[-1][1] - 1)), base), [],
            "照正確方向追加（更晚的輪號＋更小的上限）竟然判紅 ⇒ 這道鎖沒有出口")

    def test_the_net_cap_carries_a_due_date_that_turns_red_on_its_own(self) -> None:
        """🔴 F3／A-03 款(12)：`_REPIN_ROUND_NET_CAP` 的到期義務是閘門，不是散文。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§20。"""
        self.assertEqual(
            [p for p in repin_cost_ratchet_problems() if "[到期未下修]" in p], [],
            "真表今天就被款(12) 判紅 ⇒ 到期輪設得太早，本輪自己付不出來；"
            f"最新列＝{_GUARD_LINES_REPIN_LOG[-1][0]}、到期輪＝R{_REPIN_NET_CAP_DUE_ROUND}")
        overdue = _REPIN_NET_CAP_DUE_TARGET + 1
        self.assertTrue(
            any("[到期未下修]" in p for p in repin_cost_ratchet_problems(
                current_cap=overdue, frozen_cap=overdue,
                latest_round=_REPIN_NET_CAP_DUE_ROUND)),
            "稽核痕跡已走到到期輪、上限卻還高於目標，竟然放行 ⇒ 到期義務又退回散文")
        self.assertEqual(
            repin_cost_ratchet_problems(
                current_cap=_REPIN_NET_CAP_DUE_TARGET,
                latest_round=_REPIN_NET_CAP_DUE_ROUND), [],
            "已經下修到目標值卻仍判紅 ⇒ 這道鎖沒有出口，實務上一定被整個關掉（ARCH-02）")
        self.assertLess(
            _REPIN_NET_CAP_DUE_TARGET, _REPIN_ROUND_NET_CAP,
            "到期目標不低於現行上限 ⇒ 款(12) 是一句永遠成立的話（R85 兌現 5400→3200 之後"
            "必須就地重新武裝下一段，否則這款從此恆綠＝機制靜默退役）")

    def test_the_due_round_itself_cannot_be_postponed(self) -> None:
        """🔴 DEF-200-121：到期輪自己被推遲時必須有東西轉紅（帳本立案那把注入的常駐化）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§21。"""
        live = max(no for no, _d in repin_round_nets(_GUARD_LINES_REPIN_LOG))
        self.assertTrue(
            any("[到期日被推遲]" in p for p in repin_cost_ratchet_problems(
                due_round=9999, latest_round=live)),
            "到期輪改成 9999 竟然紅 0 ⇒ 帳本立案的那把注入原樣復活"
            "（款(12) 永假、到期義務靜默熄滅）")
        self.assertEqual(
            [p for p in repin_cost_ratchet_problems(
                due_round=live + _REPIN_DUE_ROUND_MAX_LOOKAHEAD, latest_round=live)
             if "[到期日被推遲]" in p], [],
            "兌現輪＋lookahead 的合法重新武裝竟然判紅 ⇒ 這道鎖沒有出口（ARCH-02 形態）")
        self.assertEqual(
            [p for p in repin_cost_ratchet_problems() if "[到期日被推遲]" in p], [],
            f"真常數今天就被判紅——DUE_ROUND=R{_REPIN_NET_CAP_DUE_ROUND}、"
            f"最新稽核輪=R{live}、lookahead={_REPIN_DUE_ROUND_MAX_LOOKAHEAD}")
        self.assertTrue(
            any("_REPIN_DUE_ROUND_MAX_LOOKAHEAD" in p for p in repin_cost_ratchet_problems(
                due_lookahead=_FROZEN_REPIN_DUE_ROUND_MAX_LOOKAHEAD + 1)),
            "lookahead 被調大竟然放行 ⇒ 「不可延期」可以被一行 diff 改寫成「可以晚一點」")

    # ── R80 二審（NEW-SA2-01＝QA2-N2）：文件側引用的累積總量也要對帳 ────────────
    def _latest_round(self) -> str:
        return _GUARD_LINES_REPIN_LOG[-1][0]

    def _marked_docs(self, rewrite: Callable[[str], str]) -> dict[str, str]:
        """真文件、記憶體內改字：只動本輪標記行，其餘位元組不動。

        刻意**不寫磁碟**：注入載體若要還原就有崩潰安全問題（本 repo 已有判例——
        `git checkout --` 型的還原會連未提交工作一起抹）。純函式吃字串，注入零副作用。
        """
        docs = guard_total_docs_in_worktree()
        latest, touched, out = self._latest_round(), 0, {}
        for rel, text in docs.items():
            lines = text.splitlines()
            for i, line in enumerate(lines):
                mark = _GUARD_TOTAL_MARK_RE.search(line)
                if mark is not None and mark.group(1) == latest:
                    lines[i], touched = rewrite(line), touched + 1
            out[rel] = "\n".join(lines)
        self.assertGreaterEqual(
            touched, _GUARD_TOTAL_DOC_MIN_SITES,
            f"掃描面上找不到 {_GUARD_TOTAL_DOC_MARK}{latest} 的標記行 ⇒ 注入在對空氣做，"
            "下面那幾個 assert 會恆綠")
        return out

    def test_the_docs_cite_the_live_guard_total(self) -> None:
        """真表＋真文件（**綠側**）：本輪標記行引用的總量必須等於凍結表實際總量。"""
        problems = doc_guard_total_problems(
            guard_total_docs_in_worktree(), sum(_FROZEN_GUARD_LINES.values()),
            self._latest_round())
        self.assertEqual(problems, [], "文件側累積總量不合規：\n  " + "\n  ".join(problems))

    def test_a_stale_total_in_the_real_docs_is_red(self) -> None:
        """注入①（**紅側**，真文件）：把總量寫錯一位 ⇒ `[總量不符]` 必紅。

        這正是 R80 二審抓到的形態：重釘了、文件沒跟上，而在本款之前**沒有任何東西**
        看得到 `.md` ⇒ 三個站點同時錯了一整輪都沒有轉紅。
        """
        bad = self._marked_docs(lambda line: _GUARD_TOTAL_TRIPLE_RE.sub(
            lambda m: f"{m.group(1)} → {int(m.group(2)) + 1}（{m.group(3)}{m.group(4)}",
            line, count=1))
        problems = doc_guard_total_problems(
            bad, sum(_FROZEN_GUARD_LINES.values()), self._latest_round())
        self.assertTrue(any("[總量不符]" in p for p in problems),
                        f"文件把總量寫錯竟然放行：{problems}")

    def test_a_broken_arithmetic_in_the_real_docs_is_red(self) -> None:
        """注入②（真文件）：總量對、但「+淨額」那一格加錯 ⇒ `[淨額不符]` 必紅。

        與注入① 分開是因為它們是**不同的錯**：① 是「文件沒跟上重釘」，
        ② 是「同一行的三個數字自己對不起來」——R80 二審實測的 `+2029` 就是後者
        （兩次重釘 1528＋595＝2123，差 94）。只測 ① 的話 ② 會整類漏掉。
        """
        bad = self._marked_docs(lambda line: _GUARD_TOTAL_TRIPLE_RE.sub(
            lambda m: f"{m.group(1)} → {m.group(2)}（{m.group(3)}{int(m.group(4)) + 94}",
            line, count=1))
        problems = doc_guard_total_problems(
            bad, sum(_FROZEN_GUARD_LINES.values()), self._latest_round())
        self.assertTrue(any("[淨額不符]" in p for p in problems),
                        f"同一行的算術對不起來竟然放行：{problems}")

    def test_removing_the_marker_is_red_and_history_rounds_do_not_count(self) -> None:
        """注入③④：拿掉標記 ⇒ `[未登記]`；把標記改成**舊輪號** ⇒ 同樣 `[未登記]`。

        ③ 擋的是「最省力的滿足方式」（刪掉那一行，判準就沒有東西可判＝fail-open）。
        ④ 證明輪號真的在分**史料 vs 現行宣稱**：舊輪的行不該讓本輪過關，否則
        下一輪只要不寫，就自動繼承上一輪的綠。
        """
        total, latest = sum(_FROZEN_GUARD_LINES.values()), self._latest_round()
        gone = self._marked_docs(
            lambda line: line.replace(_GUARD_TOTAL_DOC_MARK, "was-guard-total:"))
        self.assertTrue(
            any("[未登記]" in p for p in doc_guard_total_problems(gone, total, latest)),
            "把標記整個拿掉竟然放行 ⇒ 本判準可以靠刪一行關掉")
        # 🔴 R84：替換文字必須**保留 HTML 註解形態**（判準自 R84 起只認註解內的標記）。
        # 寫成裸 `guard-total:R01` 會讓這一注入退化成「標記整個消失」＝與上一格同款，
        # 而本格要驗的是「標記在、但輪號是舊的」這個**不同**的形態（零串音）。
        aged = self._marked_docs(
            lambda line: _GUARD_TOTAL_MARK_RE.sub("<!-- guard-total:R01 -->", line))
        self.assertTrue(
            any("[未登記]" in p for p in doc_guard_total_problems(aged, total, latest)),
            "只有舊輪號的標記竟然算本輪達標 ⇒ 綠會被上一輪繼承下去")

    def test_the_extended_doc_surface_covers_the_handoff_without_false_reds(
            self) -> None:
        """🔴 R84 ZT-04（F3／B-2 訂正版）：擴面必須**真的**含交棒書，且對現況零假紅。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§22。"""
        docs = guard_total_docs_in_worktree()
        self.assertTrue(
            [rel for rel in docs if "_HANDOFF.md" in rel],
            "擴面沒生效：掃描面內找不到任何交棒書——glob 寫壞或檔名慣例變了；"
            f"現行掃描面＝{_GUARD_TOTAL_DOC_GLOBS}")
        self.assertEqual(
            # 鍵由 guard_total_docs_in_worktree() 的 as_posix() 產生，非 os.sep
            [rel for rel in docs if "/ADR/" in rel], [],  # posix-abs-ok: as_posix 鍵
            "ADR 又被加回掃描面了——它在標記機制下結構上零站點（ADR-XPLAT-006 裁定不得補"
            "標記），而該目錄內僅有的三元組是刻意寫壞的注入語料 ⇒ 加回來只會讓下一個讀者"
            "以為 ADR 有人對帳（F3／B-2 立案的「有鎖在守假話」本體）。真的要納入，"
            "請先給它一個不與 ADR-XPLAT-006 打架的載體，並在本格寫出那個載體是什麼")
        self.assertEqual(
            doc_guard_total_problems(
                docs, sum(_FROZEN_GUARD_LINES.values()), self._latest_round()),
            [],
            "擴面後的文件側對帳出現違規——若是那幾行「為了指路而逐字寫出標記」的散文被算成"
            "站點，請確認 `_GUARD_TOTAL_MARK_RE` 仍只認 HTML 註解形態（R84 ZT-04 的收窄）")
        # 🔴 刻意**不綁本輪輪號**：那 4 行是 R83 的史料，會一直留在樹裡；綁本輪的話，
        # 下一次收尾重釘（輪號一換）就會讓這一格因為「找不到本輪的散文」而紅，而那與
        # 鑑別力毫無關係——一個會在正常流程下自己轉紅的鎖，實務上一定被關掉（ARCH-02）。
        prose = [
            (rel, lineno)
            for rel, text in docs.items()
            for lineno, line in enumerate(text.splitlines(), 1)
            if re.search(rf"{_GUARD_TOTAL_DOC_MARK}R\d+", line)
            and _GUARD_TOTAL_MARK_RE.search(line) is None
        ]
        self.assertTrue(
            prose,
            "掃描面內已經沒有任何「行內逐字提到標記＋輪號」的散文了——擴面當回合那些假紅的"
            "來源消失，本格的第二段斷言退化為恆綠。請改以合成語料保住鑑別力，"
            "或確認擴面是否已漂移")

    # ── R84 F3／B-2：交棒書的三元組（款(5)，不靠標記） ──────────────────────────
    def _live_handoff(self) -> tuple[str, tuple[int, int, int]]:
        """掃描面上「輪號最大且稽核痕跡算得出合計」的那份交棒書 ＋ 它該寫的三元組。

        刻意現查而不寫死 `R84_HANDOFF.md`：輪號每輪會變，寫死的那一刻本組注入就綁在
        某一輪上（本 repo 對「把當下的偶然事實寫成常數」已有多次判例）。
        """
        docs = guard_total_docs_in_worktree()
        agg: dict[int, tuple[int, int, int]] = {}
        for rnd, old, new, delta, _r in _GUARD_LINES_REPIN_LOG:
            if rnd[:1] == "R" and rnd[1:].isdigit():
                no = int(rnd[1:])
                agg[no] = ((agg[no][0], new, agg[no][2] + delta) if no in agg
                           else (old, new, delta))
        cands = [(int(m.group(1)), rel) for rel in docs
                 if (m := _HANDOFF_ROUND_RE.search(rel))
                 and int(m.group(1)) >= _HANDOFF_RECONCILE_SINCE
                 and int(m.group(1)) in agg]
        self.assertTrue(
            cands,
            "掃描面上找不到任何「輪號 ≥ 生效點且稽核痕跡有該輪列」的交棒書 ⇒ 款(5) 的"
            f"分母是空的、綠側恆綠。現行生效點＝R{_HANDOFF_RECONCILE_SINCE}")
        no, rel = max(cands)
        return rel, agg[no]

    def test_the_round_handoff_reconciles_its_guard_triplet(self) -> None:
        """綠側（真交棒書＋真稽核痕跡）：款(5) 對現況零違規，且分母非空。

        立案見 `handoff_guard_total_problems()` 的 docstring：ZT-04 把交棒書納入掃描面，
        但判準只認標記，而交棒書從來沒有人標 ⇒ 擴面對它自己立案的缺陷零效果
        （Architect 注入：把 `R84_HANDOFF.md` 三元組改成全錯值，舊判準回 `[]`）。
        """
        rel, want = self._live_handoff()
        self.assertEqual(
            handoff_guard_total_problems(
                guard_total_docs_in_worktree(), _GUARD_LINES_REPIN_LOG), [],
            f"交棒書側對帳不合規——最新一份是 {rel}，它該寫的是 "
            f"{want[0]} → {want[1]}（+{want[2]}）")

    def test_a_wrong_triplet_in_the_real_handoff_is_red(self) -> None:
        """🔴 注入（真檔、記憶體內改字）＝款(5) 的主牙：三元組寫錯 ⇒ 必紅。

        這正是 Architect 那筆 blocking 的複現：同一個注入在舊判準（`doc_guard_total_
        problems()`）下回 `[]`，因為交棒書一個標記都沒有。本格改用檔名輪號當錨，
        所以「沒人記得標」不再等於「沒有東西可判」。

        注入刻意**只改數字、保留三元組形態**：真實失效形態是「重釘了、交棒書沒跟上」，
        那時檔上仍有一組看起來很像的數字。把三元組整組刪掉是另一種形態（誠實劃界寫在
        判準的 docstring 裡：那等於不再宣稱，本款不管）。
        """
        rel, want = self._live_handoff()
        docs = guard_total_docs_in_worktree()
        bad = dict(docs, **{rel: _GUARD_TOTAL_TRIPLE_RE.sub(
            lambda m: f"{m.group(1)} → {int(m.group(2)) + 1}（{m.group(3)}{m.group(4)}",
            docs[rel])})
        self.assertNotEqual(bad[rel], docs[rel],
                            f"注入沒有改到任何位元組（{rel} 內讀不出三元組？）⇒ 下面恆綠")
        problems = handoff_guard_total_problems(bad, _GUARD_LINES_REPIN_LOG)
        self.assertTrue(
            any("[交棒書未對帳]" in p and rel in p for p in problems),
            f"交棒書把 {want[0]} → {want[1]}（+{want[2]}）寫錯竟然放行 ⇒ ZT-04 擴面依然"
            f"只是「檔案被讀進來了」；實得：{problems}")

    def test_the_handoff_criterion_is_deliberately_not_retroactive(self) -> None:
        """射程鎖＋假紅實量：生效點之前的交棒書一律不判，且**它們確實一個三元組都沒有**。

        兩段缺一不可：只驗「不判」的話，判準若寫錯成全不判也照樣綠；第二段直接量磁碟，
        把「假紅存量 0」由交件宣稱升為可重跑的事實（同鐵律四：宣稱要附當回合的量測）。
        """
        docs = guard_total_docs_in_worktree()
        old = {rel: text for rel, text in docs.items()
               if (m := _HANDOFF_ROUND_RE.search(rel))
               and int(m.group(1)) < _HANDOFF_RECONCILE_SINCE}
        self.assertTrue(old, "掃描面上沒有任何生效點之前的交棒書 ⇒ 本格證不了不追溯")
        self.assertEqual(
            handoff_guard_total_problems(old, _GUARD_LINES_REPIN_LOG), [],
            "款(5) 追溯到了生效點之前——那幾份交棒書當年根本沒有寫過這個數字，"
            "回頭補寫等於改寫史料")
        carriers = {rel: len(_GUARD_TOTAL_TRIPLE_RE.findall(text))
                    for rel, text in old.items()}
        self.assertEqual(
            [rel for rel, n in carriers.items() if n], [],
            f"生效點之前的交棒書已經出現三元組了（實得 {carriers}）——立案當回合實測全為 0，"
            "若這是真的新增，請重新量一次假紅存量再決定要不要把生效點往前挪")

    def test_a_marked_line_without_the_triple_is_red_and_the_judgment_is_not_always_red(
            self) -> None:
        """合成語料：標了卻讀不出三元組 ⇒ `[形態不符]`；正確形態 ⇒ 空清單（證明非恆紅）。

        合成而非真文件的理由與款(9) 那一格相同——要造「標記在、三元組不在」這種半套形態，
        在真文件上就得先把正確的那一行弄壞，而那正是上面兩支已經在做的事。
        """
        good = {"a.md": "x <!-- guard-total:R99 --> 1000 → 1500（**+500**）",
                "b.md": "y <!-- guard-total:R99 --> 1000 → 1500（+500 兩次重釘）"}
        self.assertEqual(doc_guard_total_problems(good, 1500, "R99"), [],
                         "本款對正確形態判紅 ⇒ 恆紅的鎖會被關掉")
        vague = dict(good, **{"a.md": "x <!-- guard-total:R99 --> 淨額請見附錄"})
        self.assertTrue(
            any("[形態不符]" in p for p in doc_guard_total_problems(vague, 1500, "R99")),
            "標了卻讀不出三元組竟然放行 ⇒ 標記變成一句不必兌現的宣告")

    def test_two_marks_in_one_file_are_still_one_site(self) -> None:
        """DEF-200-166：「兩邊都寫得出來」數的是**相異檔數**——同檔兩行＝刪一檔即關判準。"""
        same = {"a.md": "x <!-- guard-total:R99 --> 1000 → 1500（**+500**）\n"
                        "y <!-- guard-total:R99 --> 1000 → 1500（+500 兩次重釘）"}
        self.assertTrue(
            any("[未登記]" in p for p in doc_guard_total_problems(same, 1500, "R99")),
            "同一份檔擠兩行標記竟然滿足兩站點門檻——R87／R89~R96 九輪就是這樣全綠的")

    def test_the_criterion_is_deliberately_not_retroactive(self) -> None:
        """射程鎖：`_NET_DELTA_ACCOUNTING_SINCE` 之前的輪次不受款(9) 管，**這是刻意的**。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§23。"""
        bare = "理由夠長夠長夠長夠長夠長夠長夠長夠長，沒有任何記號"
        old = (f"R{_NET_DELTA_ACCOUNTING_SINCE - 1}", 1000, 1500, 500, bare)
        new = (f"R{_NET_DELTA_ACCOUNTING_SINCE}", 1000, 1500, 500, bare)
        self.assertFalse(
            [p for p in repin_log_problems((old,), 1500) if "[未附刪除清單]" in p],
            "生效輪次之前的列被追溯判紅 ⇒ 補救動作會先撞 append-only 指紋，死路一條")
        self.assertTrue(
            [p for p in repin_log_problems((new,), 1500) if "[未附刪除清單]" in p],
            "生效輪次當輪就該有牙，否則這個常數只是把判準無限期延後")

    def test_every_per_file_list_named_by_a_real_row_exists_on_disk(self) -> None:
        """🔴 款(9) 的**射程另一半**：判準本身只看檔名形狀，真實性由本格對磁碟驗。

        為何分成兩處而不是把存在性塞進 `repin_log_problems()`：那支是**純函式**，合成注入
        （上面那幾格與 `[前綴過期]` 那一格）都拿虛構的 `CrossPlatform_R9x_*.md` 當語料；
        要求檔案存在會讓合成語料全部翻紅，於是判準的紅綠自證就得先在磁碟上造檔——測試
        造出真檔來滿足自己的判準，那是本 repo 最不想要的形狀。
        ⇒ 形狀歸純函式、存在性歸這一格（只掃**真表**）。少了這一格，款(9) 可以用一個
        從來不存在的檔名滿足——那正是本 repo 反覆在治的幽靈引用。
        """
        named = sorted({
            m.group(0) for _rnd, _o, _n, _d, reason in _GUARD_LINES_REPIN_LOG
            for m in _PER_FILE_LIST_RE.finditer(reason)})
        self.assertTrue(named, "真表裡一份逐檔清單都沒指名——款(9) 從未真的被滿足過？")
        missing = [n for n in named if not (_REPO / "docs" / "06_quality" / n).is_file()]
        self.assertEqual(
            missing, [],
            f"稽核列指名的逐檔清單在 docs/06_quality/ 找不到：{missing}——"
            "款(9) 被一個不存在的檔名滿足了（幽靈引用），逐檔淨額實際上沒有家")

    # ── R79 收斂包：append-only 由散文變成機械事實 ────────────────────────────
    def test_collapsing_the_whole_history_into_one_row_is_red(self) -> None:
        """🔴 注入＝R79 掃描實測的繞道：把整段歷史壓成一列、起點改成任意數字。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§24。"""
        collapsed = (("R79", 54188, 90000, 35812,
                      "把兩列合併成一列，順手把起點改成一個好看的數字"),)
        problems = repin_log_problems(
            collapsed, 90000,
            history_digest=_REPIN_LOG_HISTORY_SHA256,
            prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
            max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL)
        self.assertTrue(
            any("[歷史變短]" in p for p in problems),
            f"整段歷史被壓成一列仍未轉紅 ⇒ append-only 還是一句散文；實得：{problems}")

    def test_editing_an_existing_row_in_place_is_red(self) -> None:
        """注入：**只**改前綴內某一列的一個字（列數不變、算術仍自洽）⇒ 只有 `[歷史被改寫]` 說話。

        這是「壓平歷史」的隱形版本：列數對、首尾相接、與凍結表也對得上，前五款全綠。
        零串音斷言在此特別重要——若 `[歷史變短]` 也跟著響，就證明不了是指紋在說話。
        """
        rows = list(_GUARD_LINES_REPIN_LOG)
        head = rows[0]
        rows[0] = (head[0], head[1], head[2], head[3], head[4] + "（有人事後補了一句）")
        problems = repin_log_problems(
            tuple(rows), sum(_FROZEN_GUARD_LINES.values()),
            history_digest=_REPIN_LOG_HISTORY_SHA256,
            prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
            max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL,
            regression_lane=_REGRESSION_LANE_LOG)
        self.assertEqual(
            [p for p in problems if "[歷史被改寫]" in p], problems,
            f"應恰為 [歷史被改寫] 一款（零串音）；實得：{problems}")

    def test_coordinated_rewrite_defeats_the_digest_alone(self) -> None:
        """R-10 前提自證：**同時**改前綴內一列並重算指紋 ⇒ `[歷史被改寫]` 不再說話
        （對照上一支：只改內容不改指紋才抓得到）。證明「資料與指紋同檔同 commit」
        本身防不住協同改寫，`frozen_prefix_rewrite_problems()` 的存在理由正是補這格。
        """
        rows = list(_GUARD_LINES_REPIN_LOG)
        head = rows[0]
        rows[0] = (head[0], head[1], head[2], head[3], head[4] + "（協同改寫：連指紋一起改）")
        coordinated_digest = repin_log_history_digest(tuple(rows), _REPIN_LOG_FROZEN_PREFIX_LEN)
        problems = repin_log_problems(
            tuple(rows), sum(_FROZEN_GUARD_LINES.values()),
            history_digest=coordinated_digest, prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
            max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL,
            regression_lane=_REGRESSION_LANE_LOG)
        self.assertEqual(problems, [], "前提不成立：協同改寫本該讓既有判準沉默")

    def test_frozen_prefix_rewrite_ledger_chains_and_validates_def_ids(self) -> None:
        """R-10 主牙：上一支證明沉默之後，`frozen_prefix_rewrite_problems()` 必須用
        **跟資料不同檔**的錨點把協同改寫抓出來。五格併一支（比照本檔既有體例
        `test_a_miscomputed_net_or_a_broken_chain_is_red`）：缺一列／鏈路完整＋DEF-ID
        查得到（綠對照組）／DEF-ID 虛構／斷鏈／格式不合法／最後一列沒接上現值。
        """
        launch12, new_sha = _FROZEN_PREFIX_REWRITE_LAUNCH_SHA[:12], "d" * 64
        good = ("R100", launch12, new_sha[:12], "DEF-1-001")
        self.assertTrue(any("[缺一即紅]" in p for p in frozen_prefix_rewrite_problems(
            (), current_sha="c0ffee" * 10 + "abcd")))
        self.assertEqual(frozen_prefix_rewrite_problems(
            (good,), current_sha=new_sha, def_id_exists=lambda _d: True), [])
        self.assertTrue(any("[DEF-ID 查無此列]" in p for p in frozen_prefix_rewrite_problems(
            (good,), current_sha=new_sha, def_id_exists=lambda _d: False)))
        broken = ("R100", "0" * 12, new_sha[:12], "DEF-1-001")
        self.assertTrue(any("[斷鏈]" in p for p in frozen_prefix_rewrite_problems(
            (broken,), current_sha=new_sha, def_id_exists=lambda _d: True)))
        bad_id = ("R100", launch12, new_sha[:12], "not-a-defid")
        self.assertTrue(any("[DEF-ID 格式不合法]" in p for p in frozen_prefix_rewrite_problems(
            (bad_id,), current_sha=new_sha, def_id_exists=lambda _d: True)))
        stale = ("R100", launch12, "a" * 12, "DEF-1-001")
        self.assertTrue(any("[未接上現值]" in p for p in frozen_prefix_rewrite_problems(
            (stale,), current_sha="b" * 64, def_id_exists=lambda _d: True)))
        # wiring：真實常數此刻必須合規——落地時指紋與啟動快照逐字相同，帳本理應是空的。
        real = frozen_prefix_rewrite_problems(
            _FROZEN_PREFIX_REWRITE_LEDGER, current_sha=_REPIN_LOG_HISTORY_SHA256)
        self.assertEqual(real, [], real)

    def test_appending_one_row_keeps_the_history_digest_stable(self) -> None:
        """對照組：**追加一列**是每輪的正常動作，指紋與判準都不得因此說話。

        少了這一條，上面兩支「注入必紅」可能只是因為指紋對任何變動都紅——那樣的鎖
        會讓每一輪的正常重釘都得改一個 sha 常數，實務上一定被改寬。
        """
        total = sum(_FROZEN_GUARD_LINES.values())
        #: 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§25。
        appended = (*_GUARD_LINES_REPIN_LOG,
                    ("R99", total, total, 0,
                     "合成的下一輪重釘，理由長度足以通過 [無理由] 與 [未附刪除清單] 兩款"
                     "[非淨減法輪] CrossPlatform_R99_Scan_Findings.md"))
        self.assertEqual(
            repin_log_history_digest(appended, _REPIN_LOG_FROZEN_PREFIX_LEN),
            _REPIN_LOG_HISTORY_SHA256,
            "追加一列竟然改變了前綴指紋 ⇒ 每輪都要改 sha 常數，這道鎖會被關掉")
        self.assertEqual(
            repin_log_problems(
                # 🔴 表總量必須逐字等於合成列的**新總量**（款「未對帳」判的就是這件事）。
                # R85 訂正合成列淨額時漏改這裡，於是這支對照組被自己要對照的那一款打中
                # ——正是它存在的理由：判準真的會說話。
                appended, total,
                history_digest=_REPIN_LOG_HISTORY_SHA256,
                prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
                max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL,
                regression_lane=_REGRESSION_LANE_LOG),
            [], "追加一列是正常動作，不得有任何一款說話")

    def test_letting_the_unfrozen_tail_grow_is_red(self) -> None:
        """注入：連續追加兩輪而不把前一列納入前綴 ⇒ `[前綴過期]` 必紅。

        這一款是「固定長度前綴」這個設計付出的代價的**上限器**：沒有它，尾巴會越長
        越長，久了整段又回到可自由改寫的狀態——那正是本節要治的病換個速度重演。
        """
        total = sum(_FROZEN_GUARD_LINES.values())
        reason = "合成列，理由長度足以通過 [無理由] 那一款的下限"
        two = (*_GUARD_LINES_REPIN_LOG,
               ("R98", total, total + 1, 1, reason),
               ("R99", total + 1, total + 2, 1, reason))
        problems = repin_log_problems(
            two, total + 2,
            history_digest=_REPIN_LOG_HISTORY_SHA256,
            prefix_len=_REPIN_LOG_FROZEN_PREFIX_LEN,
            max_unfrozen_tail=_REPIN_LOG_MAX_UNFROZEN_TAIL)
        self.assertTrue(any("[前綴過期]" in p for p in problems), problems)
        self.assertFalse(
            [p for p in problems if "[歷史被改寫]" in p],
            "追加不該驚動指紋那一款，否則證明不了是尾巴長度在說話（零串音）")

    def test_the_frozen_prefix_covers_every_row_this_round(self) -> None:
        """自緊：本輪落地時，凍結前綴必須**涵蓋現有全部列**。

        寬限一列是給「追加當輪」用的，不是給收輪者用的：收輪者手上就有 `--print-guard-lines`
        印出的草稿，沒有理由留一列不受保護。留餘裕就是替下一次改寫預先開門
        （同 `_FROZEN_GUARD_LINES` 的 `[基準過時]`）。
        """
        self.assertEqual(
            _REPIN_LOG_FROZEN_PREFIX_LEN, len(_GUARD_LINES_REPIN_LOG),
            "凍結前綴沒有涵蓋全部稽核列——收輪時請把 _REPIN_LOG_FROZEN_PREFIX_LEN "
            "調成現有列數並重釘 _REPIN_LOG_HISTORY_SHA256"
            "（`--print-guard-lines` 會印出兩個值）")

    def test_a_miscomputed_net_or_a_broken_chain_is_red(self) -> None:
        """注入②③：淨額算錯／中間漏記一次重釘，各自必紅（且是對的那一款）。"""
        reason = "理由夠長夠長夠長夠長夠長夠長夠長夠長"
        bad_net = (("Rx", 100, 200, 99, reason),)
        self.assertTrue(any("[淨額不符]" in p for p in repin_log_problems(bad_net, 200)))
        broken = (("Rx", 100, 200, 100, reason), ("Ry", 300, 400, 100, reason))
        self.assertTrue(any("[斷鏈]" in p for p in repin_log_problems(broken, 400)))

    def test_an_empty_or_unreasoned_log_is_red(self) -> None:
        """注入④⑤：整張表被刪掉／理由欄敷衍了事，都不得靜默通過。"""
        self.assertTrue(any("[空表]" in p for p in repin_log_problems((), 0)))
        self.assertTrue(any("[無理由]" in p for p in repin_log_problems(
            (("Rx", 0, 1, 1, "重釘"),), 1)))

    def test_a_correct_repin_is_green(self) -> None:
        """對照組：算術自洽、首尾相接、與凍結表對得上 ⇒ 綠。

        少了這一支，上面四支「注入必紅」可能只是因為本判準恆紅（無鑑別力）。
        """
        reason = "把兩支鎖檔合併，淨額為零但鍵集合改變，故一併重釘"
        good = (("Rx", 100, 200, 100, reason), ("Ry", 200, 190, -10, reason))
        self.assertEqual(repin_log_problems(good, 190), [])

    # ── R78 ARCH-04：兩個掃描面的涵蓋關係必須有人算 ──────────────────────
    def test_the_two_surfaces_have_no_coverage_gap(self) -> None:
        """檔數面（遞迴 `test_*.py`）的每一支都必須被行數面（非遞迴 `*.py`）數到。

        WHY：閘門會跑、行數棘輪卻量不到的檔＝它的成長不會讓任何東西轉紅。R77 宣稱這件事
        由 `guard_baseline_gaps()` 證明，而那個函式當時並不存在（R78 ARCH-04）。
        """
        gaps = guard_baseline_gaps()
        self.assertEqual(
            gaps, [],
            f"這幾支鎖檔在閘門的收集面內、卻不在行數棘輪的量測面內：{gaps}——"
            "它們可以無限長大而不會有任何東西轉紅。修法：移回 tools/tests/ 頂層，"
            "或連同 ADR §4.3 的現查指令一起把行數面改成遞迴",
        )

    def test_the_gap_detector_is_not_vacuous(self) -> None:
        """自錨：涵蓋關係函式必須真的在比兩個面，而不是恆回空清單。

        用**真實**的兩個面做正控：檔數面非空、且它的每一支都能在行數面找到同名鍵——
        兩個條件同時成立，上一支的「零缺口」才是量出來的，不是 glob 寫壞後的假綠。
        """
        files = guard_files_in_worktree()
        line_face = guard_lines_in_worktree()
        self.assertTrue(files, "檔數面為空 ⇒ 涵蓋關係恆真通過（fail-open）")
        self.assertTrue(line_face, "行數面為空 ⇒ 涵蓋關係會把每一支都判成缺口")
        self.assertIn(
            _SELF_REL.rsplit("/", 1)[-1], line_face,
            "行數面連本檔都沒數到——glob 寫壞了？",
        )


# ============================================================== ADR §9.1／掃描維度 常設自檢（SC-*）
# SA-R67-03 立案（grep 指令零可執行消費者＝非活體守門）、宿主選擇（DEF-101-561③ 棘輪）
# 與 shell 規格搬 Python 時刻意改掉的三處語意，全文搬至
# docs/06_quality/CrossPlatform_Guard_Line_History.md〈ADR §9.1 常設自檢落地沿革〉節。
# 一處**刻意不改**：SC-2／SC-3／SC-5 的區段界線逐字複刻 `awk` 的 range pattern 語意
# （含兩端界線列、且區段結束後可再次觸發），見 `awk_range()`——判準搬家不得順手改語意。
_ADR2 = (_REPO / "docs" / "04_planning" / "ADR"
         / "ADR-XPLAT-002-platform-surface-reduction.md")
_SCAN_DIMS = _REPO / "docs" / "06_quality" / "CrossPlatform_Scan_Dimensions.md"

# 規格出處標籤。ADR 側宣告的 `# SC-N` 集合必須與本檔實作的集合**逐字相等**（雙向），
# 由 `TestSection91SpecIsBoundToTheseLocks` 機械綁定；條數一律現查，本檔不得寫死
# ——SC-6 管的正是「把 §9.1 的條數寫死」這件事，本段自己先遵守。
_SPEC_ADR2 = "ADR-XPLAT-002 §9.1"
_SPEC_SCAN = "CrossPlatform_Scan_Dimensions.md〈常設自檢〉"

# §8 的區段界線。SC-2／SC-3／SC-5 **一律**只掃「交棒表本體」（`## 8.` 起至 `### 8.1` 止）：
# §8 表頭規則 1／3 的標的逐字就是表內的「承接者欄」與「完成判準欄」，規則 2 的容器是 §8.1。
#
# 🔴 R67 round 4（SA2-R67-01）把 SC-2／SC-3 的下界由 `_SEC8_END_ALL` 收窄到此：原版掃 §8
# 全區會讓 §8.3 逐字保全散文區落入無豁免射程 ⇒ 永紅；豁免路徑刻意沿用既有出口（原句移進
# §8.3），不新加標記。後果列舉與拒收理由全文搬至 CrossPlatform_Guard_Line_History.md
# 〈SC-2/3/5 射程收窄 WHY〉節。`_SEC8_END_ALL` 保留給 `test_the_scan_surface_did_not_collapse`
# ——以「全區嚴格長於本體」反證 `### 8.1` 界線還活著。
_SEC8_START = r"^## 8\."
_SEC8_END_ALL = r"^## 9\."
_SEC8_END_TABLE = r"^### 8\.1"

# ADR §9.1 的區段界線與 SC 條目宣告樣式（`# SC-1  標的：…`）。
_ADR2_SEC91_HEAD = "### 9.1 "
_ADR2_SEC91_END = "## 10."
_SC_DECL_RE = re.compile(r"^# (SC-\d+)\b", re.M)
# 掃描維度檔〈常設自檢〉的區段界線。
_SCAN_SELFCHECK_HEAD = "## 常設自檢"
_SCAN_SELFCHECK_END = "## 邊界"


class Corpus(NamedTuple):
    """SC-* 各條的掃描面。注入測試一律以 `_replace()` 換掉其中一份，**不碰磁碟**。"""

    adr2: str
    adr1: str
    scan: str
    family: tuple[tuple[str, str], ...]
    governance: tuple[tuple[str, str], ...]
    wide: tuple[tuple[str, str], ...]


def read_governance() -> list[tuple[str, str]]:
    """具名治理文件的 `(檔名, 內容)`，**排除維度表本身**。

    🔴 為何 SC-7 的使用面非擴到這裡不可（R69 P3；修前實況）：R68 把整輪掃描發現以
    「主檔留指針、詳情外置」寫進 `CrossPlatform_R68_Scan_Findings.md`，帳本主檔只剩一列
    指針。SC-7 當時的使用面**只有帳本家族**，於是「某輪用了一個維度表沒定義的代號」這個
    病只要換一種放法（放進詳情外置檔）就整個逸出——與它原本要治的 `Scan-M` 是同一個病、
    只是換皮。擴的是**既有 SSOT**（`ADL._GOVERNANCE_DOCS`，也就是 `--check` 判準④⑥ 與
    體積守門共用的那一份清單），不是本檔自生的第二條 glob；新的詳情外置檔一旦建立，
    `unregistered_governance_docs()` 會逼它登記進那份清單，於是**自動**進入本掃描面。

    ⚠️ 刻意排除維度表自己：它是**定義側**，把它算進使用側會把定義變成自我循環，且它的
    散文為了說明長名截斷邊界而逐字寫著 `Scan-S`／`Scan-P`（實測：納入即誤紅這兩個）——
    誤報的鎖最後一定被加豁免繞過，比沒有鎖更糟。
    """
    return [
        (p.name, p.read_text(encoding="utf-8-sig"))
        for p in ADL._GOVERNANCE_DOCS
        if p.name != _SCAN_DIMS.name
    ]


_ADR3 = (_REPO / "docs" / "04_planning" / "ADR"
         / "ADR-XPLAT-003-autoclaude-platform-capability-layer.md")
# SC-9 的掃描面：**平台覆蓋宣稱會出現的所有活文件與源碼**。
#
# 🔴 為何非擴到這麼寬不可（DEF-101-757）：SC-4 的掃描面只有兩份 ADR，於是同一句錯話換一個
# 檔案就整個逸出——R69/R70 把「Windows 零真機」寫得橫跨 docs 與 `.py`（註解與 docstring 都有）
# 而零告警。平台覆蓋宣稱不挑檔案住，鎖就不能挑檔案掃。
_SC9_DIRS: tuple[str, ...] = ("AutoClaude/autoclaude", "AutoClaude/tests", "tools")


def read_wide() -> list[tuple[str, str]]:
    """SC-9 掃描面的 `(相對路徑, 內容)`。枚舉全部走既有 SSOT／glob，不手列檔名。"""
    paths = [_ADR2, _ADR3, _ADR, _SCAN_DIMS]
    paths += list(ADL._GOVERNANCE_DOCS) + list(ADL._family_files())
    # 🔴 `rglob` 而非 `glob`（R72）：迭代計畫結案後會搬進 `04_planning/Archive/`，
    # 用非遞迴 glob 等於「一歸檔就退出 SC-9 掃描面」——那正是 DEF-101-757 的形狀
    # （同一句錯話換個位置就整個逸出），只是這次搬走它的是歸檔慣例而不是作者。
    # 落地前實測：把 Archive/ 併入後 SC-9 problems 仍為 0，故納入不引入存量紅。
    paths += sorted((_REPO / "docs" / "04_planning").rglob("AutoSDD_improving_*.md"))
    for rel in _SC9_DIRS:
        # `_zzz_*` 排除：`"tools"` 遞迴覆蓋 tools/tests，下面 read_text() 有 TOCTOU（第五輪）。
        paths += sorted(
            p for p in (_REPO / rel).rglob("*.py") if not p.name.startswith("_zzz_")
        )
    out: dict[str, str] = {}
    root = _REPO.resolve()
    for p in paths:
        if not p.is_file():
            continue
        rel_path = p.resolve().relative_to(root).as_posix()
        if rel_path not in out:
            out[rel_path] = p.read_text(encoding="utf-8-sig")
    return list(out.items())


def read_corpus() -> Corpus:
    """現查掃描面。帳本家族枚舉仍走 `read_family()`（＝`ADL._family_files()` 家族 SSOT）；
    治理文件枚舉走 `ADL._GOVERNANCE_DOCS`（同一份具名清單 SSOT）。"""
    return Corpus(
        adr2=_ADR2.read_text(encoding="utf-8-sig"),
        adr1=_ADR.read_text(encoding="utf-8-sig"),
        scan=_SCAN_DIMS.read_text(encoding="utf-8-sig"),
        family=tuple(read_family()),
        governance=tuple(read_governance()),
        wide=tuple(read_wide()),
    )


def awk_range(text: str, start: str, end: str) -> list[tuple[int, str]]:
    """複刻 `awk '/start/,/end/'` 的逐行選取語意，回傳 `(原始行號, 行內容)`（行號自 1 起）。

    為何不用既有的 `_slice_section()`：後者以 `startswith` 取**單一**區段，而 awk 的 range
    pattern 在區段結束後**可再次觸發**，且「同一列同時符合兩端」時只選該列。SC-2／SC-3／SC-5
    的規格逐字寫的是 awk 形態，判準搬家不得順手改語意（改了就不再是「照抄即可」的規格）。
    抓不到區段時回空 list——**呼叫端必須把空 list 當成掃描面崩塌回報**，見 `_section8_hits()`。
    """
    start_re, end_re = re.compile(start), re.compile(end)
    out: list[tuple[int, str]] = []
    inside = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if not inside:
            if start_re.search(line):
                out.append((lineno, line))
                inside = not end_re.search(line)
            continue
        out.append((lineno, line))
        if end_re.search(line):
            inside = False
    return out


def _section8_hits(
    adr2: str, end: str, pattern: re.Pattern[str], sc: str, what: str
) -> list[str]:
    """§8 某種切法內的樣式命中；**區段抽不到就回報違規**，不得靜默零命中假綠。"""
    rows = awk_range(adr2, _SEC8_START, end)
    if not rows:
        return [
            f"{sc}：ADR-XPLAT-002 抓不到 {_SEC8_START!r}…{end!r} 這段區間 — 掃描面已崩塌"
            "（章節標題被改寫？），本判準拒絕靜默通過；請同步本檔的 _SEC8_* 界線常數"
        ]
    return [
        f"{sc} ADR-XPLAT-002:{lineno}：{what} ← {line.strip()}"
        for lineno, line in rows
        if pattern.search(line)
    ]


def _line_hits_with_waiver(
    docs: tuple[tuple[str, str], ...], pattern: str | re.Pattern[str],
    waiver: str, sc: str, what: str,
) -> list[str]:
    """逐行掃 `docs`，命中 `pattern` 且**同一行**沒有 `waiver` 標記者即違規。

    🔴 豁免必須**逐行**判定：這兩份 ADR 內有**單行巨欄**（表格狀態欄一格上千字、在檔案裡
    就是一行），若容許跨行豁免，一個標記會把整格放行。落地本段的前一包第一版即踩過這個坑，
    改成「逐字原句移到散文區、不掛豁免」才修掉。

    🔴 已掛豁免者另要求**標記後面必須有理由**（規格逐字：「掛豁免**並寫理由**」「理由必須
    寫在標記後面」）——`grep` 形態表達不了這一條，搬進 Python 才做得到。射程刻意只到
    「**同時**含違規 token 與標記」的行：規格自己的 grep 指令與說明散文也會出現標記字串，
    把它們一起判進來就是自製誤報，而誤報的鎖最後一定被加豁免繞過（比沒有鎖更糟）。
    """
    def hit(line: str) -> bool:
        if isinstance(pattern, re.Pattern):
            return pattern.search(line) is not None
        return pattern in line

    problems = []
    for label, text in docs:
        for lineno, line in enumerate(text.splitlines(), 1):
            if not hit(line):
                continue
            if waiver not in line:
                problems.append(f"{sc} {label}:{lineno}：{what} ← {line.strip()}")
                continue
            reason = line.split(waiver, 1)[1].strip().removesuffix("-->").strip()
            if not reason:
                problems.append(
                    f"{sc} {label}:{lineno}：豁免標記 `{waiver}` 後面沒有理由 — "
                    f"無理由的豁免就是後門，不是豁免 ← {line.strip()}"
                )
    return problems


def _adr_pair(c: Corpus) -> tuple[tuple[str, str], ...]:
    return (("ADR-XPLAT-002", c.adr2), ("ADR-XPLAT-001", c.adr1))


# ---- SC-1：兩份 ADR 不得殘留未加引號的 `--include=<glob>` --------------------------------
_SC1_BAD_TOKEN = "--include=*"
_SC1_WAIVER = "zsh-glob-ok:"


def sc1_no_unquoted_include_glob(c: Corpus) -> list[str]:
    """WHY：zsh 預設 `nomatch`，未加引號的 glob 在 **grep 被呼叫之前**就讓整條指令 abort
    （DEF-101-479／507／508 同族）。ADR 是寫給未來每一輪照抄重跑的，抄到壞形態的人看到的
    是與判準本身無關的怪錯。豁免標記沿用 `test_extras_quoting_zsh_safety.py` 的語言中立慣例。
    """
    return _line_hits_with_waiver(
        _adr_pair(c), _SC1_BAD_TOKEN, _SC1_WAIVER, "SC-1",
        f"未加引號的 {_SC1_BAD_TOKEN}（zsh nomatch）；要逐字引述壞形態請在**同一行**"
        f"掛 `{_SC1_WAIVER} <理由>`",
    )


# ---- SC-2：§8 全區不得出現 `**R<數字>+**` 形態的承接者 -----------------------------------
_SC2_RE = re.compile(r"\*\*R[0-9]+\+\*\*")


def sc2_no_open_ended_owner_in_section_8(c: Corpus) -> list[str]:
    """WHY：`**R<n>+**` 是**永不到期的開放下界**，任何一輪都「還沒到」⇒ 交棒列永遠不會逾期
    （§8 表頭規則 1）。射程＝§8 **交棒表本體**，因為規則 1 管的就是表內的承接者欄。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§27。"""
    return _section8_hits(
        c.adr2, _SEC8_END_TABLE, _SC2_RE, "SC-2",
        "§8 交棒表本體出現永不到期的開放下界承接者"
        "（規則 1 要求寫存在的輪次或明標「未指派」；逐字保全的原句請移入 §8.3 散文區）",
    )


# ---- SC-3：§8 全區不得寫死千分位量測常數 -------------------------------------------------
_SC3_RE = re.compile(r"[0-9]{1,3},[0-9]{3}")


def sc3_no_thousand_separated_constant_in_section_8(c: Corpus) -> list[str]:
    """WHY：§8 表頭規則 3 明文「完成判準欄禁止寫死量測常數」——寫死的數字必過期，取值一律
    走 §8.2 的 M-1~M-3 現查指令。同 `run_root_unittests.py::MIN_TESTS` 註記的 (b) 條紀律。

    射程＝§8 **交棒表本體**（規則 3 管的就是表內的完成判準欄）；`### 8.1` 之後的子節刻意排除，
    理由與 SC-2 同——§8.2 本來就在登載現查指令，§8.3 是逐字保全散文區（SA2-R67-01）。
    ⚠️ 誠實劃界：本條只掃 §8 交棒表本體，**§4.3／§4.3.1 兩節裡的量測數字沒有機械承接者**
    （ARCH-R67R2-01 即在該處抓到一個當輪就過期的成長率常數）。那是**已劃界的殘餘**、不是
    隱形缺口，§9.1 邊界 (d) 已同步登記。
    """
    return _section8_hits(
        c.adr2, _SEC8_END_TABLE, _SC3_RE, "SC-3",
        "§8 交棒表本體寫死了千分位量測常數（規則 3 要求改寫成 §8.2 的現查指令）",
    )


# ---- SC-4：兩份 ADR 不得出現活的平台前提 -------------------------------------------------
_SC4_RE = re.compile(r"本機(?:是|有|沒有|沒|為|只有|上有)")
_SC4_WAIVER = "stale-premise-ok:"


def sc4_no_live_platform_premise(c: Corpus) -> list[str]:
    """WHY：把「當下這台機器是什麼平台」寫成 ADR 的常數，正是 §6 邊界 1 那句硬編前提能存活
    七輪的病灶本身（平台缺席是**輪次屬性**，不是文件常數）。訂正段必須逐字引述被推翻的原句
    才能讓讀者辨認版本，故提供同行豁免；動詞列舉的窄射程是規格已明載的邊界（ARCH-R67-02
    即因原版少列一個動詞而讓一句活的前提整輪存活）。
    """
    return _line_hits_with_waiver(
        _adr_pair(c), _SC4_RE, _SC4_WAIVER, "SC-4",
        f"疑似活的平台前提；訂正段的逐字引述請在**同一行**掛 `{_SC4_WAIVER} <理由>`",
    )


# ---- SC-9：不得出現「某平台零真機」的**無輪次界定**宣稱 -----------------------------------
#
# 🔴 **本條是 SC-4 已知射程缺口的補完，不是新發明**（DEF-101-757）。§9.1 邊界 (d) 逐字寫著
# SC-4「同義寫法（『零真機』『這台機器』…）**抓不到**」，`DEF-101-643` 的結案敘述也逐字
# 重複一次——**缺口被寫成政策、而不是被補上**。代價已實測：R69/R70 把「Windows 零真機」
# 寫得橫跨 docs 與 `.py` 且零告警，主控再據以向使用者宣稱  # stale-premise-ok: 逐字保全原話
# 「Windows 側從未有真機輪」，  # stale-premise-ok: 同上，本條的立案樣本
# 被使用者當場以開發史駁回（`DEF-101-756`）。本 repo 自己在 `improving_103` §8.2 寫過的那句
# 在此第三次應驗：**被寫成政策的缺陷比沒被寫下的更難發現**。
#
# 判準的核心是**輪次界定**，不是「不准提平台」——這正是 `ADR-XPLAT-002` §6 邊界 1 的既有
# 裁決：「平台覆蓋是**輪次屬性**，不是治理文件的常數」。故
#   「本輪無 Windows 真機」   ＝ 合法（帶輪次界定；實測現存的這一類寫法全部屬此形）
#   「Windows 零真機」  ＝ 違規  # stale-premise-ok: 判準說明須逐字寫出要抓的形態
#                       （讀起來是永久屬性，而它是假的）
#
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§28。
_SC9_CLAIM_RE = re.compile(
    r"(?:零|無|沒有|未曾|從未|不曾|沒)[A-Za-z0-9 有側過的]{0,12}(?:真機|實機)"
)
_SC9_PLATFORM_RE = re.compile(r"Windows|macOS|Mac\b|Darwin|win32|darwin|PowerShell")
_SC9_ROUND_SCOPE_RE = re.compile(
    r"本輪|該輪|當輪|這一輪|本次|本包|R\d{1,3}|某輪|每一輪|哪一輪|輪次|各輪"
)
_SC9_WAIVER = "stale-premise-ok:"
_SC9_NEAR = 18  # 平台名須落在命中詞前後這個字元窗內，才算「在講那個平台」


def sc9_no_unscoped_zero_real_machine_claim(c: Corpus) -> list[str]:
    """WHY 見上方區塊註解。回空 list ＝通過。

    豁免沿用 SC-4 的 `stale-premise-ok:`（**具名＋同行**）：訂正段必須能逐字引述被推翻的
    原句才讓讀者辨認版本，而整檔豁免會讓一個標記放行整份文件——本檔對單行巨欄已踩過。
    """
    problems: list[str] = []
    for rel, text in c.wide:
        for lineno, line in enumerate(text.splitlines(), 1):
            if _SC9_ROUND_SCOPE_RE.search(line):
                continue  # 帶輪次界定＝本 repo 明訂的正確寫法
            for m in _SC9_CLAIM_RE.finditer(line):
                window = line[max(0, m.start() - _SC9_NEAR):m.end() + _SC9_NEAR]
                if not _SC9_PLATFORM_RE.search(window):
                    continue
                if _SC9_WAIVER in line:
                    break
                problems.append(
                    f"SC-9 {rel}:{lineno}：無輪次界定的「某平台零真機」宣稱"
                    f"（平台覆蓋是輪次屬性，不是常數）；史料逐字引述請在**同一行**掛 "
                    f"`{_SC9_WAIVER} <理由>` ← {line.strip()[:160]}"
                )
                break
    return problems


# ---- SC-5：§8 交棒表本體不得出現外部環境當時狀態 -----------------------------------------
_SC5_RE = re.compile(r"停擺|帳單|帳務|額度")


def sc5_no_environment_state_in_the_handoff_table(c: Corpus) -> list[str]:
    """WHY（ARCH-R67-04）：交棒表寫的是「誰接、接什麼」，而外部環境當時狀態（服務中斷、
    計費、配額…）是會過期的**輪次資料**；混進交棒表就會讓一列因為環境敘述過期而整列失實。
    環境狀態一律登記在 §6 邊界 1 的逐輪覆蓋表，逐字保全的歷史原句移入 §8.3 散文區。
    射程刻意只到 `### 8.1`：8.1~8.3 是子節，不是交棒表本體。R67 round 4 起 SC-2／SC-3 也
    對齊到同一條界線（SA2-R67-01），§8.3 因此是這幾條共同的保全出口，而非只對本條有效。
    """
    return _section8_hits(
        c.adr2, _SEC8_END_TABLE, _SC5_RE, "SC-5",
        "§8 交棒表本體出現外部環境當時狀態字樣（請移入 §8.3 散文區或 §6 邊界 1 覆蓋表）",
    )


# ---- SC-6：ADR 全檔不得寫死 §9.1 的條數 --------------------------------------------------
# 🔴 R69（DEF-101-702／R68-27）：原樣式是**列舉式** `(?:三|四|五|六)條`，而 §9.1 的條數
# 早已成長到 8 ⇒ 今天唯一寫得出來的違規形態（「七條」「八條」「8 條」）全部漏抓，鎖對它
# 自己要守的那個數字失去鑑別力。改為**不依賴列舉**：任何 CJK 數字或阿拉伯數字（含中間的
# 半形／全形空白）緊鄰「不變式／可轉紅」即命中。實測對現行 ADR 全檔零誤報。
_SC6_RE = re.compile(
    r"[〇零一二三四五六七八九十百\d]+[\s ]*條.{0,12}(?:不變式|可轉紅)"
    r"|(?:不變式|可轉紅).{0,12}[〇零一二三四五六七八九十百\d]+[\s ]*條"
)


def sc6_no_hardcoded_invariant_count(c: Corpus) -> list[str]:
    """WHY（QA-R67-02）：一份自稱「搬進測試時逐字照抄即可」的規格若把自己的條目數寫錯，
    照著標題辦事的人會**少搬一條，而少搬哪一條無從判定**。理由與 §8 表頭規則 3 同源：
    寫死的數字必過期，而條數正是可現查的量（本檔的 `_SECTION_91_CHECKS` 與 `_SC_DECL_RE`
    兩側都用現查，不寫死）。
    """
    return [
        f"SC-6 ADR-XPLAT-002:{lineno}：寫死了 §9.1 的條數（條數請現查，勿寫進散文） ← "
        f"{line.strip()}"
        for lineno, line in enumerate(c.adr2.splitlines(), 1)
        if _SC6_RE.search(line)
    ]


# ---- SC-7：帳本用過的每個單字母 Scan-<X> 代號都必須在維度表有定義列 ----------------------
# `Scan-[A-Z][a-zA-Z]*` 先貪婪吃完整個代號，再只留「恰好單字母」者——這一步等價於規格裡的
# `grep -xE 'Scan-[A-Z]'`，**不可省**：少了它，`Scan-Shell`／`Scan-Python` 這類 R14 期的
# 臨時長名會被截斷成單字母而誤報（規格自陳實測踩過一次）。
_SCAN_CODE_RE = re.compile(r"Scan-[A-Z][a-zA-Z]*")
_SCAN_DEFINED_RE = re.compile(r"^\| \*\*(Scan-[A-Z])\*\*")
_SCAN_CODE_LEN = len("Scan-") + 1


def scan_codes_used(surface: tuple[tuple[str, str], ...]) -> set[str]:
    """`surface` 內用過的單字母維度代號（`surface` ＝ `(檔名, 內容)` 序列）。"""
    return {
        m.group(0)
        for _name, text in surface
        for m in _SCAN_CODE_RE.finditer(text)
        if len(m.group(0)) == _SCAN_CODE_LEN
    }


def scan_table_lines(scan_text: str) -> list[str]:
    """維度表**同一段連續 markdown 表格**的行（自表頭列起、遇第一個非 `|` 開頭行止）。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§29。"""
    lines = scan_text.splitlines()
    start = next(
        (i for i, ln in enumerate(lines) if ln.startswith("| 維度 |")),
        None,
    )
    if start is None:
        return []
    out: list[str] = []
    for ln in lines[start:]:
        if not ln.startswith("|"):
            break
        out.append(ln)
    return out


def scan_codes_defined(scan_text: str) -> set[str]:
    """`CrossPlatform_Scan_Dimensions.md` 維度表已定義的單字母代號。"""
    return {
        m.group(1)
        for line in scan_table_lines(scan_text)
        if (m := _SCAN_DEFINED_RE.match(line))
    }


def sc7_every_used_scan_code_is_defined(c: Corpus) -> list[str]:
    """WHY（SA-R67-04）：Scan-M 產出四筆缺陷卻在維度表零定義，唯一痕跡是同輪即被歸檔的
    帳本檔——維度定義只活在某一輪的歸檔帳本裡＝把它綁死在該輪，下一輪掃描員讀維度表根本
    看不到它。

    🔴 **本條與規格形態的唯一差異就在 rc 語意**：規格寫成 `comm -23 <(…) <(…) | grep .`，
    末尾那個 `| grep .` 不是裝飾——`comm` 無論有無差集都 exit 0，拿掉即成假驗證（恆綠）。
    搬進 Python 後改用集合差集，「回傳空 list ＝通過」，不再有任何 rc 陷阱，也不依賴
    `<(...)` 這個非 POSIX 的 process substitution。
    """
    used = scan_codes_used(c.family + c.governance)
    defined = scan_codes_defined(c.scan)
    if not used:
        return [
            "SC-7：帳本家族 ∪ 具名治理文件內找不到任何單字母 Scan-<X> 代號 — 掃描面已崩塌"
            "（家族／治理文件枚舉 SSOT 或代號樣式壞了？），本判準拒絕靜默通過"
        ]
    if not defined:
        return [
            "SC-7：維度表抽不到任何**位於連續表格區塊內**的 `| **Scan-<X>**` 定義列 — "
            "表頭被改寫，或整張表被空行截斷？本判準拒絕靜默通過；"
            "請同步本檔的 _SCAN_DEFINED_RE／scan_table_lines()"
        ]
    missing = sorted(used - defined)
    if not missing:
        return []
    return [
        f"SC-7：已使用但維度表未定義的代號 {missing} — 維度定義不得只活在某一輪的帳本／"
        f"某一輪的詳情外置檔裡，請補進 {_SCAN_DIMS.name} 的維度表"
        f"（若該列已在檔內、卻仍被指名，先確認它沒有被空行截出 markdown 表格）"
    ]


# ---- SC-8：兩份 ADR 不得掛出無人消費的豁免標記 -------------------------------------------
# 只認 HTML 註解形態——散文以反引號提到標記名稱者不算，否則規格說明段自己會被判成死信
# （自製誤報，而誤報的鎖最後一定被加豁免繞過，比沒有鎖更糟）。
_OK_MARKER_RE = re.compile(r"<!--\s*([a-z][a-z-]*-ok:)")


def sc8_no_dead_letter_waiver_marker(c: Corpus) -> list[str]:
    """WHY（SA2-R67-02）：`env-transient-ok:` 曾以豁免姿態寫在 §8.3，**全庫零程式消費者**，
    而它宣稱對應的 SC-5 走 `_section8_hits()`、簽章裡根本沒有 waiver 參數 ⇒ 與 `DEF-101-688`
    （pre-push 指名一支從未存在的測試檔）同型的死信，只是死的不是檔名而是豁免標記。
    危害具體：下一個編輯者看到旁邊兩枚都有牙，會合理推定它也有，於是寫下違規句再掛上它，
    換來一次**無豁免可用**的硬紅；那時人多半會回頭把鎖關掉。

    ⚠️ 誠實劃界（一向不對稱，刻意的）：本條只驗「**文件端不得多**」。反向（本檔有 waiver
    常數而文件端零使用）**不驗**——那是「未使用」而非「死信」，判它紅會逼人刪掉仍被豁免
    紅綠測試依賴的常數。另：本條只認 HTML 註解形態的標記，換別種寫法（例如寫在表格欄位裡
    的裸標記）抓不到，屬 §9.1 邊界 (d) 已載明的列舉式窄射程。
    """
    consumed = {_SC1_WAIVER, _SC4_WAIVER}
    found: list[tuple[str, str]] = [
        (label, m)
        for label, text in _adr_pair(c)
        for m in _OK_MARKER_RE.findall(text)
    ]
    if not found:
        return [
            "SC-8：兩份 ADR 內找不到任何 `<!-- <名稱>-ok: -->` 標記 — 標記形態被改寫？"
            "本判準拒絕靜默通過；請同步本檔的 _OK_MARKER_RE"
        ]
    return [
        f"SC-8 {label}：豁免標記 `{marker}` 無任何程式消費者（本檔實際消費的是 "
        f"{sorted(consumed)}）— 讀者會誤以為它有牙。修法二擇一：刪標記改以散文說明"
        f"「這裡為何不需要豁免」，或把對應判準接上 waiver 參數讓它真的有牙"
        for label, marker in sorted(set(found))
        if marker not in consumed
    ]


# ---- SC-10：§6 邊界 1 的逐輪覆蓋表必須有當前輪次那一列（本檔第一條**缺席型**判準）------
# 🔴 R74（本輪 P0 的一半）：§6 邊界 1 的 R70 段落逐字寫著「逐輪補列是收輪必做項（缺列比
# 欄位寫錯更難發現：缺列不會有任何東西轉紅）」，而該診斷接下來就在 R73 上再度成立——
# R74 開輪時該表停在 R72。SC-1~SC-9 全是「壞形態不得出現」，對「該出現的沒出現」零覆蓋。
# 輪號**現查**（R 系列文件檔名最大號，見 `current_round()`），寫死就是下一輪的 stale 站點。
_SC10_ROW_RE = re.compile(r"^\s*\|\s*R(\d+)", re.M)
#: 🔴 DEF-200-171：當前輪那一列的**內容**禁詞（缺席型判準的另一半）。R96 實例逐字掛著
#: 「本列為進行中輪次、收輪時必須複驗本列」直到四方複審才被指出；R85／R90／R91 三列同形。
_SC10_DRAFT_TOKENS = ("進行中", "待補齊", "收輪時必須複驗")


def _coverage_table_rounds(adr2: str) -> set[int]:
    """§6 邊界 1 逐輪覆蓋表已登記的輪號集合。

    刻意取**整節**而非精準切表：該表的列以 `| R<n>` 開頭，而 §6 其餘散文不會這樣起行
    （實測對現行 ADR 只抽到覆蓋表的列）。切得太精準的判準會在表格縮排微調時靜默崩塌，
    而崩塌的方向是「抽到空集合 ⇒ 恆紅」——那還好；反之若寫成 `if rows:` 就會恆綠。
    """
    section = awk_range(adr2, r"^## 6\.", r"^## 7\.")
    return {int(m) for m in _SC10_ROW_RE.findall("\n".join(ln for _, ln in section))}


def sc10_coverage_table_has_a_row_for_the_current_round(c: Corpus) -> list[str]:
    """WHY：那張表的唯一用途是回答「哪一輪在哪個平台、雲端 CI 什麼狀態」。缺當前輪的列，
    讀者就會改用別的來源反推——`DEF-101-756` 就是這樣得出與開發史相反的結論的。
    🔴 DEF-200-171：純缺席型之外補**內容**判準——當前輪那一列不得含 `_SC10_DRAFT_TOKENS`
    草稿字樣（自稱未定案的列照樣全綠＝R96 實況）；史料輪的列刻意不判（那些警語在
    它們身上是誠實的歷史，回頭改寫＝改史料）。
    """
    rounds = _coverage_table_rounds(c.adr2)
    if not rounds:
        return ["SC-10：§6 抽不到任何 `| R<n>` 覆蓋表列 — 掃描面已崩塌（表被改名／改格式？）"]
    current = _current_round_live()
    if current is None:
        return []  # 時鐘推不出輪次時不猜（無訊號 ≠ 壞訊號），與 ci_liveness 同紀律
    if current in rounds:
        row_re = re.compile(rf"^\s*\|\s*R{current}\b")
        return [
            f"SC-10：§6 R{current} 列（ADR 第 {lineno} 行）含草稿字樣「{tok}」——當前輪"
            "列自稱未定案卻能全綠，正是 DEF-200-171 的缺陷本體（R96 該列掛到四方複審"
            "才被指出）；收輪窗口須先把該列定案，或先不要建列"
            for lineno, ln in awk_range(c.adr2, r"^## 6\.", r"^## 7\.")
            if row_re.match(ln)
            for tok in _SC10_DRAFT_TOKENS if tok in ln
        ]
    return [
        f"SC-10：§6 邊界 1 逐輪覆蓋表缺 R{current} 那一列（現有最大 R{max(rounds)}）。"
        f"該表自陳「逐輪補列是收輪必做項」，而缺列此前不會讓任何東西轉紅 ⇒ R73 就是這樣"
        f"漏掉的（連帶漏查雲端 CI，該輪收官 commit 的 windows-compat-ci 為紅）。"
        f"輪次權威源＝tools/check_defect_log_crossref.py::current_round（R 系列證據檔／交棒書檔名）"
    ]


def _current_round_live() -> int | None:
    """現查當前輪次；權威源是既有函式（讀 R 系列文件檔名，非語料帳本），本檔不自寫第二份判準。"""
    import check_defect_log_crossref as CDX  # noqa: PLC0415  # 延後 import：避開 stdio 手術

    return CDX.current_round()


class Check(NamedTuple):
    """一條常設不變式：`sc` 代號、規格出處、判準本體（回空 list ＝通過）。"""

    sc: str
    spec: str
    fn: Callable[[Corpus], list[str]]


_SECTION_91_CHECKS: tuple[Check, ...] = (
    Check("SC-1", _SPEC_ADR2, sc1_no_unquoted_include_glob),
    Check("SC-2", _SPEC_ADR2, sc2_no_open_ended_owner_in_section_8),
    Check("SC-3", _SPEC_ADR2, sc3_no_thousand_separated_constant_in_section_8),
    Check("SC-4", _SPEC_ADR2, sc4_no_live_platform_premise),
    Check("SC-5", _SPEC_ADR2, sc5_no_environment_state_in_the_handoff_table),
    Check("SC-6", _SPEC_ADR2, sc6_no_hardcoded_invariant_count),
    Check("SC-7", _SPEC_SCAN, sc7_every_used_scan_code_is_defined),
    Check("SC-8", _SPEC_ADR2, sc8_no_dead_letter_waiver_marker),
    Check("SC-9", _SPEC_ADR2, sc9_no_unscoped_zero_real_machine_claim),
    Check("SC-10", _SPEC_ADR2, sc10_coverage_table_has_a_row_for_the_current_round),
)


def check_by_id(sc: str) -> Check:
    return next(c for c in _SECTION_91_CHECKS if c.sc == sc)


def adr2_section_91(adr2: str) -> str:
    return _slice_section(adr2, _ADR2_SEC91_HEAD, _ADR2_SEC91_END, "ADR-XPLAT-002 §9.1 常設自檢")


def scan_selfcheck_section(scan_text: str) -> str:
    return _slice_section(
        scan_text, _SCAN_SELFCHECK_HEAD, _SCAN_SELFCHECK_END,
        f"{_SCAN_DIMS.name}〈常設自檢〉",
    )


# ---------------------------------------------------------------- 單點注入（每條各一，驗零串音）
# 各注入形態一律取自**規格自己記載的修復前實況**，不是憑空捏的樣本：規格已逐條留下
# 「修復前命中幾行、修復後零輸出」的紀錄，本表把那些形態永久釘成回歸測試。
_SC1_INJECT = "$ grep -rln 'SC-1' --include=*.py ."
_SC2_INJECT = "| item | 完成判準 | 承接輪次 **R64+** |"
_SC3_INJECT = "| item | 護欄層行數降到 4,096 以下 | 未指派 |"
_SC4_INJECT = "本機是 macOS，故 Windows 側標的本輪整批不驗。"
_SC5_INJECT = "| item | 待 CI 額度恢復後再議；期間排程停擺 | 未指派 |"
# 🔴 R69（DEF-101-702／R68-27）：原為固定字串「本節共**四**條…」＝凍在歷史值上的樣本。
# §9.1 條數成長後，那個樣本驗的是「四年前有人可能寫的錯值」，不是「今天最可能被寫下的
# 那個值」。改為**以現查條數合成**，使注入樣本永遠等於今天的高風險形態。
_SC6_CJK_DIGITS = "〇一二三四五六七八九十"


def _sc6_inject(corpus: Corpus) -> str:
    """以 §9.1 現查條數合成 SC-6 注入樣本（寫死任何數字都是違規，寫對的也是）。"""
    n = len(_SC_DECL_RE.findall(adr2_section_91(corpus.adr2)))
    token = _SC6_CJK_DIGITS[n] if 0 <= n < len(_SC6_CJK_DIGITS) else str(n)
    return f"本節共{token}條可轉紅不變式，逐條照抄即可。"
# 未定義的代號：刻意選一個維度表不會有的字母，注入後 SC-7 必須指名它。
_SC7_INJECT_CODE = "Scan-Z"
# 對照組：規格明文排除的 R14 期臨時長名，**不得**被截斷成單字母而誤報。
_SC7_LONG_FORM_CODE = "Scan-Shell"
# §8.3（逐字保全散文區）用的對照載荷，同時含 SC-2／SC-3／SC-5 三種違規形態。它驗的是
# **位置**而非內容：同一段字放進交棒表本體必須全紅，放進 §8.3 必須全綠（R67 round 4）。
_SEC83_PRESERVED = (
    "> 逐字保全原句（史料，不得改寫）：「| 9 | 判準 | 承接輪次 **R62+**；"
    "額度停擺期間護欄層行數壓到 1,024 以下 |」"
)
# SC-8 的注入形態＝R67r2 真的寫過的那一枚死信（同其餘各條：注入取自規格記載的修復前實況）。
_SC8_INJECT = "> 原句保全  <!-- env-transient-ok: 訂正段必須逐字引述被移出的原句 -->"


# SC-9 的注入形態＝R70 真的寫過的那一句（`ADR-XPLAT-003:83` 逐字）。
# stale-premise-ok: 下一行的注入樣本必須逐字等於修復前實況，否則驗的不是真形態
_SC9_INJECT = (
    "不在 import 期快取。理由：Windows 零真機，"  # stale-premise-ok: 逐字樣本
    "模擬平台的測試會失效。"
)


def _append_to_wide(c: Corpus, payload: str) -> Corpus:
    """附加到**只屬於 SC-9 掃描面**的那一份檔（ADR-XPLAT-003）。

    刻意選它而不是 `adr2`：`adr2` 同時是 SC-1~SC-6／SC-8 的掃描面，注入其上會讓
    `test_only_the_matching_check_reds` 的「零串音」判準測不出真正的串音（載體本身共用）。
    ADR-XPLAT-003 不在其餘任一條的射程內 ⇒ 只有 SC-9 該轉紅。
    """
    rel = _ADR3.resolve().relative_to(_REPO.resolve()).as_posix()
    wide = tuple(
        (name, body + "\n" + payload + "\n") if name == rel else (name, body)
        for name, body in c.wide
    )
    assert any(name == rel for name, _ in wide), f"SC-9 注入載體 {rel} 不在掃描面內"
    return c._replace(wide=wide)


def _append_to_adr2(c: Corpus, payload: str) -> Corpus:
    """附加在檔尾——刻意落在 §8／§9.1 兩個區段之外，讓「整檔逐行」與「區段內」兩種判準
    的射程差異在注入時就看得見（SC-1／SC-4／SC-6 是整檔逐行，附加即應命中）。"""
    return c._replace(adr2=c.adr2 + "\n" + payload + "\n")


def _insert_into_section_8(c: Corpus, payload: str) -> Corpus:
    """插在 `## 8.` 標題的下一行——同時落在「§8 全區」與「交棒表本體」兩種切法內。"""
    lines = c.adr2.splitlines()
    start_re = re.compile(_SEC8_START)
    idx = next((i for i, ln in enumerate(lines) if start_re.search(ln)), None)
    if idx is None:
        raise RuntimeError(
            "注入器找不到 ADR-XPLAT-002 的 §8 標題 — 注入基底已失效，"
            "拒絕做一次「注入了什麼都不知道」的無效注入"
        )
    lines.insert(idx + 1, payload)
    return c._replace(adr2="\n".join(lines))


_SEC83_START = r"^### 8\.3"


def _insert_into_section_8_3(c: Corpus, payload: str) -> Corpus:
    """插在 `### 8.3` 標題的下一行——刻意落在「交棒表本體之外、§8 全區之內」。

    這個位置就是 SC-2／SC-3／SC-5 的豁免出口本身：本 repo 的訂正體例是逐字保全被推翻的原句，
    而保全區被指定在 §8.3。抓不到該標題即 `raise`，不做一次「注入了什麼都不知道」的無效注入。
    """
    lines = c.adr2.splitlines()
    start_re = re.compile(_SEC83_START)
    idx = next((i for i, ln in enumerate(lines) if start_re.search(ln)), None)
    if idx is None:
        raise RuntimeError(
            "注入器找不到 ADR-XPLAT-002 的 §8.3 逐字保全散文區 — 該小節已不存在或改名，"
            "而 SC-2／SC-3／SC-5 的豁免出口就是它；請同步本檔的 _SEC83_START"
        )
    lines.insert(idx + 1, payload)
    return c._replace(adr2="\n".join(lines))


def _synthetic_scan_row(code: str) -> str:
    """用到 `code` 的合成列（不含任何 DEF-ID 字面——`test_defect_id_reference_integrity.py`
    會全庫 grep DEF-ID 並要求每個都有對應主鍵列）。"""
    return f"| 合成注入列 | 發現情境：R00 {code} | 本列只為驗證 SC-7 的鑑別力 |"


def _inject_scan_code(c: Corpus, code: str) -> Corpus:
    """把合成列追加在**帳本家族**尾端。"""
    return c._replace(family=c.family + (("<注入>合成帳本檔", _synthetic_scan_row(code)),))


def _inject_scan_code_into_governance(c: Corpus, code: str) -> Corpus:
    """把同一列追加在**具名治理文件**（詳情外置檔）那一側——R69 P3 新增的掃描面。"""
    return c._replace(
        governance=c.governance + (("<注入>合成詳情外置檔", _synthetic_scan_row(code)),)
    )


def _break_scan_table_before(scan_text: str, code: str) -> str:
    """在 `code` 定義列**之前**插一個空行 — 逐字重演 R68 `Scan-N`／`Scan-T` 的修復前實況
    （markdown 表格被空行截斷，該列在 GitHub 上不再渲染成表格列）。"""
    lines = scan_text.splitlines()
    idx = next(
        (i for i, ln in enumerate(lines) if ln.startswith(f"| **{code}**")),
        None,
    )
    if idx is None:
        raise RuntimeError(
            f"注入器在維度表找不到 {code} 的定義列 — 注入基底已失效，"
            "拒絕做一次「注入了什麼都不知道」的無效注入"
        )
    lines.insert(idx, "")
    return "\n".join(lines)


class Injection(NamedTuple):
    sc: str
    why: str
    mutate: Callable[[Corpus], Corpus]


_SECTION_91_INJECTIONS: tuple[Injection, ...] = (
    Injection("SC-1", "規格記載的修復前實況：兩份 ADR 各有未加引號的 glob",
              lambda c: _append_to_adr2(c, _SC1_INJECT)),
    Injection("SC-2", "規格記載的修復前實況：§8 兩列以開放下界當承接者",
              lambda c: _insert_into_section_8(c, _SC2_INJECT)),
    Injection("SC-3", "規格記載的修復前實況：§8 兩列在完成判準欄寫死量測常數",
              lambda c: _insert_into_section_8(c, _SC3_INJECT)),
    Injection("SC-4", "規格記載的修復前實況：§6 邊界 1 把平台寫成文件常數",
              lambda c: _append_to_adr2(c, _SC4_INJECT)),
    Injection("SC-5", "規格記載的修復前實況：§8 交棒表混入外部環境當時狀態",
              lambda c: _insert_into_section_8(c, _SC5_INJECT)),
    Injection("SC-6", "規格記載的修復前實況：標題寫死條數而與實際交付數不符",
              lambda c: _append_to_adr2(c, _sc6_inject(c))),
    Injection("SC-7", "規格記載的修復前實況：Scan-M 產出缺陷卻在維度表零定義",
              lambda c: _inject_scan_code(c, _SC7_INJECT_CODE)),
    Injection("SC-8", "規格記載的修復前實況：§8.3 掛著一枚全庫零消費者的豁免標記",
              lambda c: _append_to_adr2(c, _SC8_INJECT)),
    Injection("SC-9", "規格記載的修復前實況：R69/R70 把「Windows 零真機」寫得橫跨 docs 與 .py",
              lambda c: _append_to_wide(c, _SC9_INJECT)),
    Injection("SC-10", "規格記載的修復前實況：§6 逐輪覆蓋表停在較早輪次、缺當前輪那一列",
              lambda c: _drop_current_round_row(c)),
    Injection("SC-10", "DEF-200-171 的修復前實況：當前輪列逐字自稱草稿（R96 掛到複審才被指出）",
              lambda c: _taint_current_round_row(c)),
)


def _drop_current_round_row(c: Corpus) -> Corpus:
    """把當前輪那一列從 §6 覆蓋表刪掉＝R74 開輪時的實況（表停在 R72、缺 R73）。"""
    current = _current_round_live()
    assert current is not None, "SC-10 注入需要時鐘能推出輪次"
    kept = [ln for ln in c.adr2.splitlines()
            if not re.match(rf"^\s*\|\s*R{current}\b", ln)]
    assert len(kept) < len(c.adr2.splitlines()), f"注入未刪到任何 R{current} 列"
    return c._replace(adr2="\n".join(kept))


def _taint_current_round_row(c: Corpus) -> Corpus:
    """往當前輪那一列**行內**補上 R96 逐字警語＝DEF-200-171 立案的修復前實況。"""
    current = _current_round_live()
    assert current is not None, "SC-10 注入需要時鐘能推出輪次"
    lines = c.adr2.splitlines()
    idx = next((i for i, ln in enumerate(lines)
                if re.match(rf"^\s*\|\s*R{current}\b", ln)), None)
    assert idx is not None, f"注入找不到 R{current} 列——基底失效，拒絕無效注入"
    lines[idx] += " ⚠️ 本列為進行中輪次，收輪時必須複驗本列 |"
    return c._replace(adr2="\n".join(lines))


class TestApprovedRoundOverageIsScoped(unittest.TestCase):
    """🔴 DEF-200-208：`_REPIN_APPROVED_ROUND_OVERAGE` 的一次性例外**名冊本身**必須有牙——

    一個「寫張條子就能繞過 cap／streak」的機制，若名冊本身沒有機械物看著它，
    今天赦免一輪的立案理由，明天就會變成「反正上次也是這樣過的」的先例。
    本類專守名冊本身，不重複驗 `repin_growth_problems()` 款(10)(11) 的一般邏輯
    （那兩款仍由 `TestGuardLayerRatchet` 既有測試守著，本類只加「例外表存在時」這一維）。
    """

    def _synthetic_log(self, no: int, delta: int) -> tuple[tuple[str, int, int, int, str], ...]:
        return ((f"R{no}", 1000, 1000 + delta, delta,
                 f"合成列，理由夠長夠長夠長 {_NOT_NET_SUBTRACTION_TOKEN} "
                 f"CrossPlatform_R{no}_Scan_Findings.md"),)

    def test_an_override_suppresses_only_the_named_round(self) -> None:
        """核准表命中時，該輪的款(10)(11) 都不出現；未命中的輪次完全不受影響。"""
        table = {"R900": (5000, "合成核准理由，字數足夠通過長度檢查，供純函式注入測試用。")}
        over_cap = self._synthetic_log(900, 5000)
        self.assertEqual(
            repin_growth_problems(over_cap, approved_overage=table), [],
            "已核准的輪次仍被款(10) 擋下 ⇒ 名冊沒有真的接進判準")
        # 對照組：換一個沒被列名的輪號，同樣的超額必須照樣紅。
        not_listed = self._synthetic_log(901, 5000)
        self.assertTrue(
            any("[超出每輪上限]" in p
                for p in repin_growth_problems(not_listed, approved_overage=table)),
            "沒被列名的輪次竟然也被放行 ⇒ 名冊變成了對所有輪次生效的降權，"
            "而不是指名的一次性例外")

    def test_the_override_requires_an_exact_delta_match(self) -> None:
        """🔴 主牙：核准的是**精確淨額**，不是輪號本身——淨額對不上就不算數。

        立案理由見 `_REPIN_APPROVED_ROUND_OVERAGE` 上方 WHY：既有測試 fixture
        `test_a_round_that_exceeds_the_net_cap_is_red` 會拿 schedule 最後一列的輪號
        造合成樣本，若本表只認輪號，那支測試的紅燈會被本表意外熄滅。
        """
        table = {"R900": (5000, "合成核准理由，字數足夠通過長度檢查，供純函式注入測試用。")}
        wrong_delta = self._synthetic_log(900, 5001)
        self.assertTrue(
            any("[超出每輪上限]" in p
                for p in repin_growth_problems(wrong_delta, approved_overage=table)),
            "同一輪號、不同淨額竟然也被放行 ⇒ 名冊變成「這個輪號往後怎麼標都算數」，"
            "不再是指名的那一個精確事件")

    def test_a_short_reason_does_not_count_as_approval(self) -> None:
        """理由欄過短 ⇒ 視同未核准（同 `phase2_review_problems()` 款(4) 的「延期」判例）。"""
        table = {"R900": (5000, "核准")}
        over_cap = self._synthetic_log(900, 5000)
        self.assertTrue(
            any("[超出每輪上限]" in p
                for p in repin_growth_problems(over_cap, approved_overage=table)),
            "兩個字的核准理由竟然也算數 ⇒ 一次性例外可以不具名地被批量核發")

    def test_the_override_also_breaks_the_rising_streak(self) -> None:
        """核准的一輪不計入款(11) 的連續上升計數（否則例外只解 cap 卻仍撞 streak）。"""
        since = _REPIN_ROUND_CAP_SINCE
        rising_two = tuple(self._rising_row(since + i) for i in range(2))
        table = {f"R{since + 2}": (
            100, "合成核准理由，字數足夠通過長度檢查，供純函式注入測試用途。")}
        third = self._rising_row(since + 2)
        problems = repin_growth_problems((*rising_two, third), approved_overage=table)
        self.assertFalse(
            [p for p in problems if "[只升不降]" in p],
            f"核准的第三輪仍被計入連續上升 ⇒ 例外沒有真的涵蓋款(11)；實得：{problems}")

    def _rising_row(self, no: int, delta: int = 100) -> tuple[str, int, int, int, str]:
        return (f"R{no}", 1000, 1000 + delta, delta,
                f"合成列，理由夠長夠長夠長 {_NOT_NET_SUBTRACTION_TOKEN} "
                f"CrossPlatform_R{no}_Scan_Findings.md")

    def test_the_registry_stays_a_one_time_exception(self) -> None:
        """🔴 結構性防重用：名冊筆數不得超過 `_REPIN_APPROVED_ROUND_OVERAGE_MAX_ENTRIES`。

        這條鎖擋的不是任何一次核准的內容，是「這張表本身變成慣例」的那個趨勢——
        每多一筆都要讓這個斷言先失敗，逼下一個人先來改這個上限（＝多一次可見的決策），
        而不是悄悄追加第二個 key。"""
        self.assertLessEqual(
            len(_REPIN_APPROVED_ROUND_OVERAGE), _REPIN_APPROVED_ROUND_OVERAGE_MAX_ENTRIES,
            "一次性例外名冊筆數超過上限 ⇒ 「一次性」已經名不符實")

    def test_removing_the_live_entry_reproduces_the_original_deadlock(self) -> None:
        """🔴 紅綠自證（DEF-200-208 落地本身的回歸鎖）：拿掉 R101 這筆核准 round-label-ok，
        真表立刻復發 款(10)(11) 的原始死結——證明本表不是恰好沒被用到，而是真的在擋著。
        """
        problems = repin_growth_problems(_GUARD_LINES_REPIN_LOG, approved_overage={})
        self.assertTrue(
            any("[超出每輪上限]" in p for p in problems),
            "拿掉核准名冊後，真表的 R101 竟然沒有觸發 [超出每輪上限] ⇒ "
            "本表這次落地前根本沒有真的擋住什麼（DEF-200-208 死結未曾真實存在？）")
        self.assertTrue(
            any("[只升不降]" in p for p in problems),
            "拿掉核准名冊後，R99／R100／R101 連續三輪上升竟然沒有觸發 [只升不降] ⇒ "
            "DEF-200-208 記載的死結另一半（streak）本表也沒有真的在擋")


class TestSection91InvariantsAreLive(unittest.TestCase):
    """各條在**真實文件**上現跑（這一步就是 SA-R67-03 缺的那個「可執行消費者」）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.live = read_corpus()

    def test_every_declared_invariant_holds_on_the_real_documents(self) -> None:
        for chk in _SECTION_91_CHECKS:
            with self.subTest(sc=chk.sc):
                self.assertEqual(
                    chk.fn(self.live), [],
                    f"{chk.sc}（規格出處：{chk.spec}）在現行文件上違規；"
                    f"判準與修法見本檔 {chk.fn.__name__} 的 docstring",
                )

    def test_the_scan_surface_did_not_collapse(self) -> None:
        """反空轉：掃描面一旦崩塌，上一支測試會**全部靜默通過**，故另立此支 fail-loud。

        三份文件與帳本家族都必須非空；`§8 全區` 與 `交棒表本體` 都必須抽得到，且本體必須
        **嚴格短於**全區——兩者相等即代表 `### 8.1` 界線失效、SC-5 已退化成掃 §8 全區
        （那會讓 §8.3 刻意保全的歷史原句誤紅，而誤紅的鎖最後一定被加豁免繞過）。
        """
        for what, text in (("ADR-XPLAT-002", self.live.adr2), ("ADR-XPLAT-001", self.live.adr1),
                           (_SCAN_DIMS.name, self.live.scan)):
            self.assertTrue(text.strip(), f"{what} 讀進來是空的 — 掃描面崩塌")
        self.assertTrue(self.live.family, "帳本家族枚舉為空 — SC-7 的掃描面崩塌")
        self.assertTrue(
            self.live.governance,
            "具名治理文件枚舉為空 — SC-7 的『詳情外置』掃描面崩塌"
            "（`ADL._GOVERNANCE_DOCS` 只剩維度表自己？）",
        )
        self.assertTrue(
            scan_table_lines(self.live.scan),
            f"{_SCAN_DIMS.name} 抽不到連續的維度表區塊 — 表頭 `| 維度 |` 已改名？",
        )
        whole = awk_range(self.live.adr2, _SEC8_START, _SEC8_END_ALL)
        body = awk_range(self.live.adr2, _SEC8_START, _SEC8_END_TABLE)
        self.assertTrue(whole, "§8 全區抽不到")
        self.assertTrue(body, "§8 交棒表本體抽不到")
        self.assertLess(
            len(body), len(whole),
            "§8 交棒表本體未嚴格短於 §8 全區 ⇒ `### 8.1` 子節界線已失效，"
            "SC-5 會退化成掃全區並對 §8.3 的逐字保全原句誤紅",
        )


class TestSection91InvariantsHaveTeeth(unittest.TestCase):
    """單點注入紅綠自證 ＋ **零串音**：注入 SC-N 的違規形態時只有 SC-N 轉紅。

    🔴 為何每一條都非注入不可：本段承接的前一包交付過一版「看起來會擋」的鎖——它把某條
    設計成「含關鍵字的行必須同時含某字樣」，注入後**不轉紅**，因為注入點落在一個已含該
    字樣的單行巨欄內、整行被放行。改成計數／差集形態後才真的有牙。⇒ 沒有注入證明的鎖
    一律視為 `NOT-PROVEN`（`CrossPlatform_Scan_Dimensions.md` Scan-H 判準①）。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.live = read_corpus()

    def test_every_check_has_a_named_injection(self) -> None:
        """雙向：少一條注入＝那條鎖沒有鑑別力證明；多一條＝指向已不存在的判準。"""
        self.assertEqual(
            {i.sc for i in _SECTION_91_INJECTIONS}, {c.sc for c in _SECTION_91_CHECKS},
            "注入表與判準表不對稱 — 每一條判準都必須有自己的單點注入",
        )

    def test_each_injection_turns_exactly_its_own_check_red(self) -> None:
        """本類的主體：紅（有牙）＋ 零串音（紅燈能指出是哪一種違規）一次驗完。"""
        for inj in _SECTION_91_INJECTIONS:
            with self.subTest(sc=inj.sc, why=inj.why):
                mutated = inj.mutate(self.live)
                reds = {c.sc for c in _SECTION_91_CHECKS if c.fn(mutated)}
                self.assertEqual(
                    reds, {inj.sc},
                    f"注入 {inj.sc} 的違規形態後轉紅的判準是 {sorted(reds)}；"
                    f"應恰為 {{'{inj.sc}'}}——空集合＝該鎖無牙，多出來的＝判準間有串音",
                )

    def test_every_check_has_a_real_exemption_path(self) -> None:
        """豁免機制必須真的能放行，否則逐字引述壞形態的訂正段會被判**永紅**。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§30。"""
        for sc, payload, waiver in (
            ("SC-1", _SC1_INJECT, _SC1_WAIVER),
            ("SC-4", _SC4_INJECT, _SC4_WAIVER),
        ):
            with self.subTest(sc=sc, path="同行標記"):
                waived = _append_to_adr2(
                    self.live, f"{payload}  <!-- {waiver} 逐字引述壞形態以說明缺陷本身 -->"
                )
                self.assertEqual(check_by_id(sc).fn(waived), [], f"{sc} 的同行豁免失效")

        preserved = _insert_into_section_8_3(self.live, _SEC83_PRESERVED)
        control = _insert_into_section_8(self.live, _SEC83_PRESERVED)
        for sc in ("SC-2", "SC-3", "SC-5"):
            with self.subTest(sc=sc, path="§8.3 區段豁免"):
                self.assertEqual(
                    check_by_id(sc).fn(preserved), [],
                    f"{sc} 對 §8.3 逐字保全散文區裡的原句轉紅 ⇒ 保全體例與本鎖互斥，"
                    f"下一次保全一句 §8 原文即永紅（射程應止於 `### 8.1`）",
                )
                self.assertTrue(
                    check_by_id(sc).fn(control),
                    f"{sc} 對放進交棒表本體的**同一段**載荷不轉紅 ⇒ 上一句的綠是判準失明，"
                    f"不是區段豁免；本鎖拒絕以假綠冒充豁免",
                )

        # 自綁：ADR §9.1 邊界 (d-1) 具名指向本支當機械承接者。具名而指不到就是死信
        # ——正是本支自己在治的形態，故本支不得自己犯（改名時請同步該處散文）。
        me = self._testMethodName
        self.assertTrue(
            [label for label, text in _adr_pair(self.live) if me in text],
            f"兩份 ADR 都沒提到 {me} — 該處的具名承接已失聯",
        )

    def test_a_waiver_on_a_neighbouring_line_does_not_shield(self) -> None:
        """🔴 單行巨欄陷阱：豁免只准放行**同一行**。

        這兩份 ADR 的表格狀態欄一格上千字、在檔案裡就是一行；若容許跨行豁免，一個標記會
        把整格放行。本支把「鄰行的標記不算數」永久釘住。
        """
        for sc, payload, waiver in (
            ("SC-1", _SC1_INJECT, _SC1_WAIVER),
            ("SC-4", _SC4_INJECT, _SC4_WAIVER),
        ):
            with self.subTest(sc=sc):
                neighbour = _append_to_adr2(
                    self.live, f"<!-- {waiver} 上一行的理由，不該及於下一行 -->\n{payload}"
                )
                self.assertTrue(
                    check_by_id(sc).fn(neighbour),
                    f"{sc} 被鄰行的豁免標記放行 ⇒ 單行巨欄裡一個標記就能放行整格",
                )

    def test_a_waiver_without_a_reason_is_rejected(self) -> None:
        """規格逐字要求「掛豁免**並寫理由**」——無理由的豁免是後門，不是豁免。

        `grep` 形態表達不了這一條（它只看得到標記在不在），所以這是搬進 Python 才補上的
        判準。同時驗**反面**：規格自己的說明散文與 grep 指令裡也有標記字串，那些行不含
        違規 token，不得因此被判為「無理由的豁免」（那會是自製誤報）。
        """
        for sc, payload, waiver in (
            ("SC-1", _SC1_INJECT, _SC1_WAIVER),
            ("SC-4", _SC4_INJECT, _SC4_WAIVER),
        ):
            with self.subTest(sc=sc):
                bare = _append_to_adr2(self.live, f"{payload}  <!-- {waiver} -->")
                problems = check_by_id(sc).fn(bare)
                self.assertTrue(problems, f"{sc} 放行了沒有理由的豁免")
                self.assertIn("沒有理由", problems[0])
                # 反面：只提到標記字串、不含違規 token 的散文行不得被判違規
                mention = _append_to_adr2(self.live, f"要豁免請在同一行掛 `{waiver} <理由>`。")
                self.assertEqual(
                    check_by_id(sc).fn(mention), [],
                    f"{sc} 對「只是提到標記名稱」的散文行誤報 — 誤報的鎖會被加豁免繞過",
                )

    def test_losing_the_section_anchor_is_reported_not_silently_green(self) -> None:
        """區段界線失效時，`awk`／`grep` 的原語意是「零輸出＝通過」＝ fail-open。

        本段刻意把它改成違規回報（`_section8_hits`）。這一支證明改的有效：把 §8 標題改名後
        SC-2／SC-3／SC-5 全部轉紅並指名掃描面崩塌，而非靜默全綠。
        （這是**共用錨點**的預期連動，與上面的零串音不衝突——那支驗的是內容形態的注入。）
        """
        broken = self.live._replace(adr2=self.live.adr2.replace("\n## 8. ", "\n## 8x_renamed "))
        self.assertNotEqual(broken.adr2, self.live.adr2, "注入基底失效：ADR 內找不到 §8 標題")
        for sc in ("SC-2", "SC-3", "SC-5"):
            with self.subTest(sc=sc):
                problems = check_by_id(sc).fn(broken)
                self.assertTrue(problems, f"{sc} 在區段抽不到時靜默通過 ⇒ fail-open")
                self.assertIn("掃描面已崩塌", problems[0])

    def test_sc7_reports_a_collapsed_scan_surface_on_either_side(self) -> None:
        """SC-7 是「差集為空＝通過」，故**任一側掃描面歸零都會讓它恆綠**——兩側各驗一次。

        使用側自 R69 P3 起是「帳本家族 ∪ 具名治理文件」，故歸零要兩者同時清空才算掃描面
        崩塌（只清其一仍有代號可比對，不該報崩塌，那會是自製誤報）。
        """
        for what, corpus in (
            ("使用面（帳本家族＋治理文件）", self.live._replace(family=(), governance=())),
            ("維度表", self.live._replace(scan="")),
        ):
            with self.subTest(side=what):
                problems = check_by_id("SC-7").fn(corpus)
                self.assertTrue(problems, f"{what} 歸零時 SC-7 靜默通過 ⇒ fail-open")
                self.assertIn("拒絕靜默通過", problems[0])

    def test_sc7_names_the_undefined_code_it_found(self) -> None:
        """紅燈必須指路：訊息要逐字說出是哪個代號沒定義，而不是只說「有差集」。

        🔴 R69 P3：**兩側各注一次**。治理文件那一側就是 R68 造出來的逸出路徑——帳本主檔
        只留一列指針、逐筆詳情全在 `CrossPlatform_R68_Scan_Findings.md`，於是「用了未定義
        代號」只要寫在詳情外置檔就整個逸出 SC-7（同一個病換皮即復發）。
        """
        for side, mutate in (
            ("帳本家族", _inject_scan_code),
            ("具名治理文件（詳情外置檔）", _inject_scan_code_into_governance),
        ):
            with self.subTest(side=side):
                problems = check_by_id("SC-7").fn(mutate(self.live, _SC7_INJECT_CODE))
                self.assertTrue(problems, f"{side} 側注入未定義代號後 SC-7 仍靜默通過")
                self.assertIn(_SC7_INJECT_CODE, problems[0])

    def test_sc7_reds_when_a_definition_row_is_broken_out_of_the_markdown_table(self) -> None:
        """🔴 R69 P3：定義列被空行截出 markdown 表格 ⇒ 它就不算「已定義」。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§31。"""
        defined = sorted(scan_codes_defined(self.live.scan))
        self.assertTrue(defined, "維度表抽不到任何定義列 — 注入基底已失效")
        used = scan_codes_used(self.live.family + self.live.governance)
        targets = sorted(set(defined) & used)
        self.assertTrue(
            targets,
            f"已定義與已使用的代號零交集 — 注入基底已失效（defined={defined}）",
        )
        for code in targets:
            with self.subTest(code=code):
                broken = self.live._replace(
                    scan=_break_scan_table_before(self.live.scan, code)
                )
                problems = check_by_id("SC-7").fn(broken)
                self.assertTrue(
                    problems, f"{code} 被空行截出表格後 SC-7 仍靜默通過 ⇒ 渲染面與解析面各說各話"
                )

    def test_sc7_does_not_flag_the_documented_long_form_codes(self) -> None:
        """對照組（規格明載的邊界）：R14 期的臨時長名不得被截斷成單字母而誤報。

        少了 `grep -xE 'Scan-[A-Z]'` 那一步（本檔的 `_SCAN_CODE_LEN` 過濾），`Scan-Shell`
        會被讀成 `Scan-S` 而製造假紅。誤報的鎖最後一定被加豁免繞過，比沒有鎖更糟。
        """
        self.assertEqual(
            check_by_id("SC-7").fn(_inject_scan_code(self.live, _SC7_LONG_FORM_CODE)), [],
            f"{_SC7_LONG_FORM_CODE} 被截斷成單字母而誤報 — 長名排除那一步失效",
        )


def section91_consumer_classes() -> tuple[str, ...]:
    """現查本檔定義的 `TestSection91*` 消費者類別名。名單與數量一律不寫死（同 SC-6 紀律）。"""
    return tuple(sorted(
        name for name, obj in globals().items()
        if name.startswith("TestSection91") and isinstance(obj, type)
    ))


class TestSection91SpecIsBoundToTheseLocks(unittest.TestCase):
    """規格散文 ↔ 本檔實作雙向綁定（手法照抄 `TestCriterionIsBoundToAdrProse`）。

    🔴 為何非綁不可：本段的判準**一條也不是本檔自己編的**，全部逐字取自 §9.1／〈常設自檢〉。
    規格改字而程式沒跟（或反之）就會退化成「散文與程式各走各的」——那正是本 repo 反覆在治的病。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.live = read_corpus()

    def test_the_adr_declares_exactly_the_invariants_implemented_here(self) -> None:
        """雙向且**條數現查**：ADR 新增一條 `# SC-N` 而沒人實作 → 紅；本檔刪一條 → 紅。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§32。"""
        section = adr2_section_91(self.live.adr2)
        declared = set(_SC_DECL_RE.findall(section))
        implemented = {c.sc for c in _SECTION_91_CHECKS}
        self.assertEqual(
            declared, implemented,
            "ADR §9.1 宣告的 SC 條目與本檔實作的判準集合不一致 — "
            "規格新增條目時必須同步落成機械鎖，否則它又會是一條零消費者的死信；"
            "反之刪掉實作而 §9.1 仍宣告，也是同一種失聯",
        )
        for chk in _SECTION_91_CHECKS:
            if chk.spec == _SPEC_ADR2:
                continue
            host = chk.spec.split("〈", 1)[0]
            with self.subTest(sc=chk.sc, spec=chk.spec):
                self.assertIn(
                    host, section,
                    f"{chk.sc} 的規格本體住在 {host}，而 ADR §9.1 沒指名它 — "
                    f"讀者無從知道該去哪裡看判準，交叉引用即成死信",
                )

    def test_the_adr_still_names_this_file_as_the_host(self) -> None:
        """§9.1 末段具名指派本檔為承接容器；本檔改名／§9.1 改指他處都必須被發現。"""
        self.assertIn(
            _HERE.name, adr2_section_91(self.live.adr2),
            f"ADR §9.1 未指名 {_HERE.name} 為承接容器 — 具名交棒失聯",
        )

    def test_the_adr_names_the_live_consumers_it_now_claims_to_have(self) -> None:
        """🔴 R67 round 3：§9.1 散文已從「零可執行消費者」改寫為「已是活體守門」，本支把
        **那句新宣稱**綁回它指名的東西上——散文換了說法，就得有東西看著新說法。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§33。"""
        consumers = section91_consumer_classes()
        self.assertTrue(
            consumers,
            "本檔已找不到任何 `TestSection91*` 消費者類別 — 枚舉面崩塌，本鎖拒絕空轉通過",
        )
        section = adr2_section_91(self.live.adr2)
        for name in consumers:
            with self.subTest(consumer=name):
                self.assertIn(
                    name, section,
                    f"ADR §9.1 未指名消費者 {name} — 該節現在自稱「已是活體守門」，"
                    f"這句宣稱就必須逐一指得出消費者；新增／改名消費者類別時請同步該節散文",
                )

    def test_the_scan_selfcheck_keeps_the_pieces_this_lock_depends_on(self) -> None:
        """〈常設自檢〉裡有三樣東西是本檔 SC-7 實作的前提，刪掉任一樣都會讓下一個人改壞它。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§34。"""
        section = scan_selfcheck_section(self.live.scan)
        scan_specced = tuple(c.sc for c in _SECTION_91_CHECKS if c.spec == _SPEC_SCAN)
        for token in ("comm", "恆綠", "Scan-[A-Z]", _SC7_LONG_FORM_CODE, *scan_specced):
            with self.subTest(token=token):
                self.assertIn(
                    token, section,
                    f"〈常設自檢〉已不再載明 {token!r} — 本檔 SC-7 的實作前提失去散文依據",
                )


# 本檔自己也受「散文不得寫死可機械算出的計數」這條紀律管（P2-6）。量詞集合的來源有二：
#   ① round 2 實際犯規處用過的量詞（一處寫死豁免筆數、一處寫死帳本列數、一處寫死
#      「一次紅 N 個」）——即 `筆列個支處`。
#   ② round 3 SD-R60R3-05 用加寬集合對本檔全掃，抓到的**檔內現存實例**：`DEF-101-324`
#      的登記散文寫死了 AISDLC_SDD 的凍結版版本數，而量詞「版」不在集合裡 ⇒ 本鎖對它
#      不會說話，AISDLC_SDD 每加一版那句就 stale 一次。這使「換個量詞就逸出」從理論邊界
#      變成已發生事實，故把 `版檔份道項次` 一併納入（這幾個字是本 repo 治理散文最常用的
#      量詞：檔數／份數／第 N 道閘門／第 N 項／第 N 次）。
# `(?<![§\d])` 用來排除節號引用（例：§9 後面接「列」字）。
_BARE_COUNT_RE = re.compile(r"(?<![§\d])\d+\s*[筆列個支處版檔份道項次]")


class TestThisLockObeysItsOwnNoHardcodedCountRule(unittest.TestCase):
    """本檔檔頭訂了「筆數不寫在散文裡」，round 2 的版本自己在幾十行後違反了它。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§35。"""

    def test_no_bare_count_with_a_measure_word_anywhere_in_this_file(self) -> None:
        hits = []
        for lineno, line in enumerate(_HERE.read_text(encoding="utf-8").splitlines(), 1):
            for m in _BARE_COUNT_RE.finditer(line):
                hits.append(f"{_HERE.name}:{lineno}：{m.group(0)!r} ← {line.strip()}")
        self.assertEqual(
            hits, [],
            "本檔散文寫死了可機械算出的計數（違反自己檔頭訂的紀律）：\n  "
            + "\n  ".join(hits)
            + "\n改法：改成不引數字的寫法（例：「表內每一筆登記都會找不到對應列 ⇒ 一次全紅」"
              "／「列數以 family_row_total() 現查為準」），**不要**把舊數字改成新數字"
              "——那只是把過期時點往後挪一輪。",
        )

    def test_the_detector_itself_has_teeth(self) -> None:
        """注入：把 round 2 真正寫過的兩種形態餵進偵測器，必須全部命中。"""
        for sample in (
            "# 掃描面一崩塌，" + str(10) + " 筆登記會同時找不到對應列 ⇒ 一次紅 " + str(10) + " 個",
            "# R60 round 2 實測 " + str(115) + " 列",
        ):
            with self.subTest(sample=sample):
                self.assertTrue(_BARE_COUNT_RE.search(sample), "偵測器對真實犯規形態失效")

    def test_the_detector_catches_the_round3_widened_measure_words(self) -> None:
        """注入（SD-R60R3-05）：加寬進來的量詞必須真的有牙。

        第一筆就是 `DEF-101-324` 登記散文修掉之前的**逐字原形**——它在 round 2 的偵測器下
        是綠的，躺在本檔裡等著 AISDLC_SDD 下一次加版就過期。其餘四筆是本 repo 治理散文
        會用到的同型量詞，一併釘住，避免「只補了踩到的那一個」。
        """
        for sample in (
            "範圍是全 " + str(30) + " 版（含 LATEST）一致存在",
            "護欄層現為 " + str(56) + " 檔",
            "帳本家族 " + str(33) + " 份",
            "接 root-infra-ci 第 " + str(14) + " 道",
            "必跑項第 " + str(4) + " 項",
            "已重演 " + str(3) + " 次",
        ):
            with self.subTest(sample=sample):
                self.assertTrue(
                    _BARE_COUNT_RE.search(sample),
                    "加寬後的量詞集合對真實犯規形態仍失效",
                )

    def test_the_detector_does_not_flag_section_references(self) -> None:
        """對照組：`§9 列`／`§10 列` 這類節號引用不得誤報（本檔散文大量使用）。"""
        for sample in ("補一列進 §9 列表", "見 §10 列的敘述"):
            with self.subTest(sample=sample):
                self.assertIsNone(_BARE_COUNT_RE.search(sample))

    def test_the_widened_detector_does_not_flag_narrative_round_references(self) -> None:
        """對照組（round 3 收緊的誤紅面）：`round 2 的版本` 這類**敘事引用**不是計數。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§36。"""
        for sample in (
            "round 2 的版本這一條只是人審慣例冒充機制",
            "見 round 3 的版本說明",
            "ADR §4.3 的兩條件",
        ):
            with self.subTest(sample=sample):
                self.assertIsNone(_BARE_COUNT_RE.search(sample))


class TestSc6PatternIsNotEnumerationBound(unittest.TestCase):
    """R69（DEF-101-702／R68-27）：SC-6 的樣式不得再退回「列舉幾個數字」的寫法。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§37。"""

    def test_forms_writable_today_are_all_detected(self) -> None:
        """今天最可能被寫下的六種形態必須全部命中（修前：後五種全部漏抓）。"""
        for sample in (
            "本節共四條可轉紅不變式，逐條照抄即可。",   # 歷史錯值（修前唯一抓得到的）
            "本節共七條可轉紅不變式。",
            "本節共八條可轉紅不變式。",
            "本節共十條可轉紅不變式。",
            "本節共 8 條可轉紅不變式。",
            "§9.1 的可轉紅不變式共 12 條。",
        ):
            with self.subTest(sample=sample):
                self.assertIsNotNone(
                    _SC6_RE.search(sample),
                    "SC-6 樣式漏抓一個今天寫得出來的條數宣稱 —— 樣式又被寫成列舉了？",
                )

    def test_the_real_adr_stays_green(self) -> None:
        """反誤紅：泛化後對真實 ADR 全檔不得有任何命中（命中數現查，本處刻意不寫）。"""
        self.assertEqual(sc6_no_hardcoded_invariant_count(read_corpus()), [])

    def test_inject_sample_tracks_the_live_count(self) -> None:
        """注入樣本必須跟著 §9.1 現查條數走，不得凍在某個歷史值上。"""
        corpus = read_corpus()
        live_n = len(_SC_DECL_RE.findall(adr2_section_91(corpus.adr2)))
        self.assertGreater(live_n, 0, "§9.1 抽不到任何 `# SC-N` 宣告 —— 掃描面崩塌")
        token = _SC6_CJK_DIGITS[live_n] if live_n < len(_SC6_CJK_DIGITS) else str(live_n)
        self.assertIn(f"共{token}條", _sc6_inject(corpus))


# ================================================ Scan-H 三元組（UEP／AC／GLC）的機械承接者
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§38。
class Triplet(NamedTuple):
    """Scan-H 三元組的現查值（同一個工作樹、同一次呼叫取齊——跨時點取值本身即無效）。"""

    uep: int
    ac: int
    glc_files: int
    glc_lines: int


def live_triplet() -> Triplet:
    """三元組一次取齊。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§39。"""
    import check_script_parity as P  # noqa: PLC0415  # 延後 import：避開 import 期副作用

    files = sorted((_REPO / _GUARD_DIR_REL).glob("*.py"))
    return Triplet(
        uep=len(P._EXEMPT_PAIRS),
        ac=sum(len(reg) for reg in P.ac_registries().values()),
        glc_files=len(files),
        glc_lines=sum(
            len(f.read_text(encoding="utf-8", errors="replace").splitlines()) for f in files
        ),
    )


# 🔴 凍結對＝R75 落地當回合的現查值，**不做任何推算**（同 `_FROZEN_GUARD_LINES` 的
# 「填實測值」紀律：R57 三度用算式推 `MIN_TESTS`，三度當場與實況不符）。
# 這兩個常數是本檔對該量的**唯一宣告**、不是散文複本；與現況的一致性由
# `test_the_frozen_pair_matches_the_live_values` 強制（多退少補都紅），所以「凍結值停在舊
# 高點、餘裕變成破口」在本檔結構上留不住（同 SA-R67-08 對可被自由調高的假棘輪的裁決）。
_FROZEN_SCAN_H_UEP = 5
# R76：AC 由 48 下修為 47——`_SINGLE_SIDED_EXEMPT` 少一筆（reschedule_g0_gatecheck.ps1
# 整支刪除，真孤兒）。方向是**下降**＝收斂，非 §4.2 規則 2 所管的上升情形；下降時本值
# 必須跟著降，否則凍結值停在舊高點、餘裕就成了日後無聲加回一筆豁免的破口。
# R214 SelfImproving P4：AC 由 47 回升為 48——`_SINGLE_SIDED_EXEMPT` +1（tools/si_patrol_tick.ps1，
# 巡邏任務的 Windows 排程載具；mac 對等機制＝schedarm.py 寫出的 launchd plist 直呼 venv python，
# 無 .sh 可配對 ⇒ 落在 UEP 定義域外，ADR-XPLAT-002 §8 item 12）。方向是**上升**且 UEP 未動（5）：
# 依 §4.2 判定規則 2 這一步**不計為收斂成果**（不是類別升級），但規則 2 不禁止新增 OS 原語載具的
# 誠實登記——張力由 check_script_parity.py 的 _TIER34_FLOOR 10→11 與 tier3 硬理由關鍵詞承接。
# 凍結對同 commit 跟上，讓這次上升在 diff 上現形而不是被凍結值吸收。
_FROZEN_SCAN_H_AC = 48


def synthetic_at_par() -> Triplet:
    """紅綠自證用的**合成**基底：恰好等於凍結對、GLC 量測面非空 ⇒ 自身零違規。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§40。"""
    return Triplet(uep=_FROZEN_SCAN_H_UEP, ac=_FROZEN_SCAN_H_AC, glc_files=1, glc_lines=1)


def scan_h_problems(frozen_uep: int, frozen_ac: int, current: Triplet) -> list[str]:
    """Scan-H 判準的違規清單（空＝通過）。三款逐字對應 ADR §4.2 判定規則與 §4.3 的報表定位。

    (1) **UEP 不得上升**：UEP 量的是「零機械守門的雙平台等價宣稱」數，上升＝豁免列長回來。
        刻意不要求「必須下降」——§4.1 的地板是可辯護殘留，要求下降會讓本維度依定義不可能
        通過，那正是 R74 認定舊判準不可達的理由。
    (2) **AC 上升時必須同時有 UEP 下降**（§4.2 判定規則 2 的逐字機械化）。只擋「UEP 未降而
        AC 上升」，**不擋**規則 2 明文允許的「類別升級帶動 AC 上升」——把後者也判紅就是把
        「不計為收斂成果」超譯成「禁止」（同 `guard_count_problems` 不把改名判紅的理由）。
    (3) **GLC 量測面不得崩塌**：GLC 是報表、不設上限（§4.3 已用兩組實測否決兩種上限設計），
        但「算不出來」必須 fail-loud——glob 對錯路徑回空清單，在原語意下等同「零行」＝假綠。
    """
    problems: list[str] = []
    if current.uep > frozen_uep:
        problems.append(
            f"UEP 由 {frozen_uep} 上升為 {current.uep} —— ADR-XPLAT-002 §4.1 的 UEP 只准往下，"
            "上升代表又多了一份沒有任何機械守門的雙平台等價宣稱。"
            "現查：python tools/check_script_parity.py --print-collapse"
        )
    if current.ac > frozen_ac and current.uep >= frozen_uep:
        problems.append(
            f"AC 由 {frozen_ac} 上升為 {current.ac}，而 UEP 未下降（仍為 {current.uep}）——"
            "§4.2 判定規則 2 判定為「換個地方複雜」：每一筆 AC 上升必須在同一個 commit 內"
            "具名對應一筆 UEP 下降。合法出口＝同 commit 讓 UEP 降下來，並同步下修本檔凍結對。"
        )
    if current.glc_files <= 0:
        problems.append(
            f"GLC 量測面抽不到任何 {_GUARD_DIR_REL}/*.py —— 掃描面崩塌（目錄改名／glob 寫壞？）。"
            "GLC 不設上限，但算不出來一律紅：空清單在原語意下等同「零行」＝假綠。"
        )
    return problems


class TestScanHTripletIsTheLiveCriterion(unittest.TestCase):
    """Scan-H 通過判準的可執行本體（R75 起取代 §4.3.1 的逐輪手抄登記）。

    WHY：判準若只是散文，缺席型的漏做不會讓任何東西轉紅——那正是本判準上一版在寫下的當輪
    就已不成立的機制。本類把「三元組一次取齊 ＋ 不退化」接上閘門的 rc，並在 `setUpClass`
    印出單行報表：§4.3.1 建立時要的「三個數字同時出現」自此由**每次跑閘門**承接，而不是
    由「某人每輪記得抄」承接。
    """

    live: Triplet

    @classmethod
    def setUpClass(cls) -> None:
        cls.live = live_triplet()
        # 報表行刻意全 ASCII：本檔的消費者含 Windows 排程環境（console codepage 950），
        # 一行報表不該成為編碼事故的來源。
        print(
            f"[Scan-H triplet] UEP={cls.live.uep} AC={cls.live.ac} "
            f"GLC_FILES={cls.live.glc_files} GLC_LINES={cls.live.glc_lines}"
        )

    def test_the_live_triplet_satisfies_the_scan_h_criterion(self) -> None:
        """判準必須在**本 commit** 上成立——這一支就是「判準不是寫下來就過期」的那條證據。"""
        problems = scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, self.live)
        self.assertEqual(
            problems, [],
            "Scan-H 判準在現行工作樹上不成立：\n  " + "\n  ".join(problems),
        )

    def test_the_frozen_pair_matches_the_live_values(self) -> None:
        """自緊：凍結對必須與現況逐字相等（多退少補都紅）。

        WHY：只擋「上升」的棘輪會累積餘裕——UEP／AC 降下來之後若不同步下修凍結值，之後可以
        無聲地把它們「加回」那個舊高點。這與 `guard_line_problems` 的 `[基準過時]` 那一款
        是同一個形狀、同一個理由。
        """
        self.assertEqual(
            (self.live.uep, self.live.ac), (_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC),
            "凍結對與現況已漂移——UEP／AC 降下來後請同步下修本檔的 _FROZEN_SCAN_H_* 以維持"
            "棘輪張力；若是上升，請先讀 ADR-XPLAT-002 §4.2 判定規則 2（AC 上升必須具名對應"
            "一筆 UEP 下降）。現查：python tools/check_script_parity.py --print-collapse",
        )

    def test_the_synthetic_base_is_itself_green(self) -> None:
        """反空轉：合成基底自己必須零違規，否則下面各支「注入後必紅」全部無鑑別力（恆紅）。"""
        self.assertEqual(
            scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, synthetic_at_par()), [],
            "合成基底自身即違規 —— 注入測試會恆紅，等於沒有鑑別力",
        )

    def test_a_uep_rise_is_red(self) -> None:
        """注入①：UEP 長回一階（＝把一對已納管的腳本退回零守門的決策豁免）必須紅。"""
        risen = synthetic_at_par()._replace(uep=_FROZEN_SCAN_H_UEP + 1)
        problems = scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, risen)
        self.assertTrue(problems, "UEP 上升未被偵測 —— 棘輪失效")
        self.assertIn("UEP", problems[0])

    def test_an_ac_rise_without_a_uep_drop_is_red(self) -> None:
        """注入②：反位移（AC 上升而 UEP 不動）必須紅——這是 §4.2 判定規則 2 的射程。"""
        displaced = synthetic_at_par()._replace(ac=_FROZEN_SCAN_H_AC + 1)
        problems = scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, displaced)
        self.assertTrue(problems, "反位移未被偵測 —— 判定規則 2 沒有機械面")
        self.assertIn("AC", problems[0])

    def test_an_ac_rise_paired_with_a_uep_drop_is_accepted(self) -> None:
        """對照組：AC 上升**且** UEP 同時下降＝§4.2 判定規則 2 明文允許的類別升級 ⇒ 綠。

        測意圖：擋的是「換個地方複雜」，不是「AC 不准動」。若這裡誤紅，下一個人為了做
        「零守門 → hash 釘選」的升級就得先把鎖關掉——本檔檔頭反覆講的那種賠掉全部價值的
        失敗模式。
        """
        upgraded = synthetic_at_par()._replace(
            ac=_FROZEN_SCAN_H_AC + 4, uep=_FROZEN_SCAN_H_UEP - 1,
        )
        self.assertEqual(
            scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, upgraded), [],
            "把規則 2 允許的類別升級判成違規＝超譯裁決",
        )

    def test_a_collapsed_glc_measurement_surface_is_red(self) -> None:
        """注入③：GLC 量測面歸零（目錄改名／glob 寫壞）必須紅，不得靜默當成「零行」。"""
        collapsed = synthetic_at_par()._replace(glc_files=0, glc_lines=0)
        problems = scan_h_problems(_FROZEN_SCAN_H_UEP, _FROZEN_SCAN_H_AC, collapsed)
        self.assertTrue(problems, "GLC 掃描面崩塌未被偵測 —— fail-open")
        self.assertIn("GLC", problems[0])

    def test_both_specs_name_this_carrier(self) -> None:
        """規格 ↔ 實作雙向綁定：ADR 與維度表都必須指名本類。

        WHY：本輪修的病就是「判準寫在散文裡、承接者不存在」。若兩份規格說得出通過判準卻
        指不出承接者，或本類改名而散文沒跟，那句宣稱又會變成死信（同 SC-8 的形態，只是死
        的不是豁免標記而是承接者）。
        """
        for path in (_ADR2, _SCAN_DIMS):
            with self.subTest(spec=path.name):
                self.assertIn(
                    type(self).__name__, path.read_text(encoding="utf-8"),
                    f"{path.name} 未指名 Scan-H 三元組的承接者 {type(self).__name__} —— "
                    f"判準與承接者失聯；本類改名時請同步兩份規格",
                )


# ══════════════════════════════════════════════════════════════════ R78 ARCH-02：重釘入口
# 史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§41。
_DISPATCHED_FLAGS: frozenset[str] = frozenset({"--print-guard-lines"})
#: 「本檔自己被指名要怎麼跑」的形狀——只認**指名本檔**的呼叫，別的工具的旗標不歸本判準管。
_SELF_INVOCATION_RE = re.compile(r"test_adr_xplat001_c1c2_lock\.py\s+(--[a-z][a-z0-9-]*)")


def self_invocation_flag_problems(text: str, dispatched: Iterable[str]) -> list[str]:
    """**雙向**：訊息教的旗標必須跑得動，宣告的旗標必須有人教（空＝通過）。

    (1) `[死指令]` 文字裡出現「指名本檔 ＋ 一個旗標」的呼叫，而那個旗標沒被分派
        ⇒ 照著做會拿到 rc=2。這是 R78 ARCH-02 的修前實況。
        （本段刻意不示範一個假旗標字面：掃描面就是本檔全文，示範會讓活體判準自己轉紅。）
    (2) `[孤兒旗標]` 分派了卻沒有任何一行教人用 ⇒ 沒有消費者的入口會靜默腐爛，
        而下一個人讀紅燈訊息時仍然找不到路（同一個病的另一面）。

    誠實劃界：本判準保證「旗標名對得上」，**不保證那個旗標印出來的東西是對的**——
    後者由 `test_the_repin_command_emits_a_pastable_table` 真跑一次來證。
    """
    named = set(dispatched)
    mentioned = set(_SELF_INVOCATION_RE.findall(text))
    problems = [
        f"[死指令] 文字教人跑 `{flag}`，但 __main__ 沒有分派它——照著做會拿到 rc=2 "
        f"`unrecognized arguments`（R78 ARCH-02 的修前實況）"
        for flag in sorted(mentioned - named)
    ]
    problems += [
        f"[孤兒旗標] `{flag}` 已分派卻沒有任何一行教人用——入口會靜默腐爛"
        for flag in sorted(named - mentioned)
    ]
    return problems


# ══════════════════════════════════════════════════════════════════════════════
# ADR-XPLAT-013：計價規則變更的**豁免載體** ＋ 觀察模式 5 輪時效的**到期載體**
# ══════════════════════════════════════════════════════════════════════════════
# 兩者共用同一個「現在是第幾輪」的時鐘＝`_GUARD_LINES_REPIN_LOG` 末列的輪號（同
# `repin_cost_ratchet_problems()` 的 `live_round`）。刻意不另開第二個輪次時鐘：本 repo
# 已有判例（`run_root_unittests.py` 的 MIN_TESTS 註記）記載「在 .py 裡開第二個輪次
# 時鐘」的代價。

#: 條文三：**計價規則變更輪**的零緩衝豁免到期時點。豁免的內容只有一件事——那一輪不必
#: 把 `AutoClaude/.loc_baseline` 重釘為改後 total 的實測值（ADR-XPLAT-012 條文五 §3 的
#: 「當回合實測直接填入、零加減推算、不留成長緩衝」）。掌舵者裁決的理由：換計價器當輪的
#: total 位移不是「這一輪長了多少」，立刻重釘會把整段位移一次性沒收，而改前餘裕的實測值
#: 是 12 行（後續包連接線都加不進去）。
#: 🔴 判準＝`pricing_exemption_problems()`：稽核痕跡走到本值**之後**，`.loc_baseline`
#: 仍高於實測 total 即紅。出口是一行 diff（`python AutoClaude/tools/check_loc_budget.py
#: --update`），永遠開著。本常數只准調小（更早到期＝更嚴），刻意不留延期參數——可延期的
#: 到期日不是到期日（同 `_REPIN_NET_CAP_DUE_ROUND` 的設計）。
_PRICING_CHANGE_EXEMPT_ROUND = 100
#: 方向鎖的基準（形狀照 `frozen_ratchet_problems()`：基準是簽入本檔的字面常數，比較在
#: 任何時點都非退化；若改用 git 導出基準，commit 一落地基準就等於現值）。
_FROZEN_PRICING_CHANGE_EXEMPT_ROUND = 100

#: 條文五 §6「5 輪時效」的機械載體——ADR-XPLAT-012 自己的〈未解決缺口〉節逐字自陳
#: 「散文寫了 5 輪、沒有具名常數與判準」，本表即那一項的承接。**append-only**：
#: `(輪號, 結局標記, 理由)`。結局標記取封閉表 `_PHASE2_OUTCOMES`——§6 只給兩條合法出路
#: （提出 Phase 2 提案並走複審／具名記錄「決定維持觀察模式」的理由並重新武裝下一個視窗），
#: 第三個是「已落地」。首列是視窗的起算錨（Phase 1 觀察模式落地的那一輪）。
_PHASE2_OUTCOMES: tuple[str, ...] = ("[提案]", "[維持觀察]", "[落地]")
#: 視窗長度＝條文五 §6 的字面「5 輪」。只准調小（視窗更短＝更嚴）。
_PHASE2_REVIEW_WINDOW = 5
_FROZEN_PHASE2_REVIEW_WINDOW = 5
#: 連續「維持觀察」的上限。**這是本表真正的牙**：§6 允許「重新武裝下一個視窗」，若不設
#: 上限，每一輪貼一行 `[維持觀察]` 就能無限期買下去——那正是 §6 自己寫的「不留無限期
#: 空轉的觀察機制」要防的事。只准調小（同 `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS`）。
_PHASE2_MAX_CONSECUTIVE_DEFERRALS = 1
_FROZEN_PHASE2_MAX_CONSECUTIVE_DEFERRALS = 1
_PHASE2_REVIEW_LOG: tuple[tuple[int, str, str], ...] = (
    (99, "[維持觀察]",
     "Phase 1 觀察模式落地（ADR-XPLAT-012 條文五 §1，只印不擋）——條文五 §6 的 5 輪視窗"
     "自本列起算。當輪未提出 Phase 2 提案，該 ADR 的〈狀態〉節逐字寫「Phase 2（阻斷模式）："
     "未落地、未提案」。"),
    (100, "[落地]",
     "Phase 2 方向 (a) 落地（ADR-XPLAT-013）：`check_loc_budget.count_loc()` 改為以分類器的"
     "斷言桶計價 ⇒ 觀測欄位自此參與 rc／violations，阻斷模式對這一個方向已生效。方向 (b)(c) "
     "未落地、交棒收尾單人窗口，故視窗依 §6 重新武裝一次（到期輪隨末列前移）。"),
    (106, "[維持觀察]",
     "本輪是 windows-compat-ci／root-infra-ci 兩筆跨平台缺陷修復輪，未觸碰 ADR-XPLAT-013"
     "方向 (b)(c)，亦未提出新 Phase 2 提案，依 §6 重新武裝下一個視窗。"),
    (113, "[提案]",
     "掌舵者已裁決 ADR-XPLAT-013 三方向全做（存證＝AutoSDD_TechDebt_Paydown_Playbook.md"
     " §6 第 1 條：Phase 1 assertion-only 已落地；(b)(c) 為到期義務、載體 DEF-200-211，"
     "『維持觀察』名額已被上一列用罄——該條逐字寫『到期只能提案或落地』）。本列把該既存"
     "裁決記入機械載體＝提案成立；四方複審與 (b)(c) 落地由 DEF-200-211 承接（與 "
     "DEF-200-207 ADR 轉 Accepted 同批四方複審），不隨結構性長債分軌輪落地。"),
    (116, "[落地]",
     "(b) 分軌計價落地（D-1＝S-2）：`_REGRESSION_LANE_LOG`／`lane_split_problems()`／"
     "`repin_growth_problems(regression_lane=...)`，`_REGRESSION_LANE_SINCE=117`"
     "（不追溯）；D-2 M1 拆雙指標；D-6 cap 實測取值 309。(c) 依 D-4 裁決**降級為觀測"
     "欄**（`guard_line_composition()`，只印不擋）而非全量落地——裁決存證＝"
     "AutoSDD_Adjudication_Record_R110.md §1.4；(c) 是否轉阻斷留待 R117+ 依觀測資料"
     "再議，不再佔用本表的『維持觀察』名額。"),
    (122, "[維持觀察]",
     "本輪是精準修復輪（帳本三筆缺陷結案＋護欄層散文搬遷抵銷），未觸碰 ADR-XPLAT-013 "
     "方向 (c) 是否由觀測轉阻斷的議題，亦未提出新 Phase 2 提案。(c) 依 R110 §1.4 裁決"
     "仍為觀測欄，其轉阻斷所需的觀測資料由 `guard_line_composition()` 持續累積（本輪"
     "收尾窗口的觀測欄實測值見 `--print-guard-lines` 末行）。上一列是 `[落地]` ⇒ 款(5) "
     "的連續『維持觀察』計數自本列起算為一，未觸上限。依 §6 重新武裝下一個視窗。"),
    (129, "[提案]",
     "喚醒鏈零浪費收尾輪把 _GUARD_LINES_REPIN_LOG 推進到 R129，越過條文五 §6 的到期輪 R127"
     "（末列 R122 ＋ 視窗五輪），而『維持觀察』名額（上限一次、有 frozen 孿生鎖不可調大）已由 "
     "R122 用罄 ⇒ §6 僅剩 [提案]／[落地] 兩條合法出路。方向 (c) 自 R116 依 D-4 裁決降級為觀測欄、"
     "逐字約定『R117+ 依觀測資料再議』，觀測資料（guard_line_composition() 末行）已累積逾十輪。"
     "本列即依該既有約定提出 Phase 2 提案：ADR-XPLAT-013 (c) 觀測→阻斷的轉換決定送四方複審。"
     "🔴 複審本身由主控承接、非本收尾窗口執行（本輪只記入機械載體，同 R113 [提案] 由 "
     "DEF-200-211 承接的體例）；[提案] 使連續『維持觀察』計數歸零並重新武裝下一個視窗。"),
    (135, "[維持觀察]",
     "本輪是 DEF-200-274 第四輪四方複審收尾窗口（work-stealing 動態派工重構＋TOCTOU "
     "緩解），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案（R129 [提案] 送四方複審"
     "一事，複審本身由主控承接、非本收尾窗口執行），亦未提出新 Phase 2 提案。上一列是 "
     "[提案] ⇒ 連續『維持觀察』計數自本列起算為一，未觸上限（`_PHASE2_MAX_CONSECUTIVE_"
     "DEFERRALS=1`）。依 §6 重新武裝下一個視窗。"),
    (141, "[提案]",
     "本輪是 DEF-200-274 第八輪四方獨立複審修復收尾窗口，同樣未觸碰 ADR-XPLAT-013 "
     "方向 (c) 觀測→阻斷轉換提案本身——上一列（R135）是『維持觀察』，其名額"
     "（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）已用罄，§6 只剩 [提案]／[落地] 兩條"
     "合法出路。🔴 誠實記載：本列**不是**對 (c) 方向做出任何新判斷，R129 提出的既存"
     "提案（送四方複審一事）迄今仍待主控排定、尚未有結果；本列僅是把該既存未決狀態"
     "依款(5) 的封閉表格式重新登記一次，純因本輪把稽核痕跡機械推進到 R141 而觸發"
     "§6 的 5 輪視窗時效，與 DEF-200-274 guard-line 記帳本身無關。依 §6 重新武裝"
     "下一個視窗（連續『維持觀察』計數歸零）。"),
    (147, "[維持觀察]",
     "本輪是 DEF-200-274 第九輪收尾單人窗口（護欄層 guard-line 記帳＋分軌申報），"
     "未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——R129 提出的既存提案"
     "（送四方複審一事）迄今仍待主控排定、尚未有結果，亦未提出新 Phase 2 提案。"
     "上一列（R141）是『提案』⇒ 連續『維持觀察』計數自本列起算為一，未觸上限"
     "（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。依 §6 重新武裝下一個視窗。"),
    (153, "[提案]",
     "本輪是 DEF-200-289 跨 leg CPU 預算 SSOT 收尾單人窗口（護欄層 guard-line 記帳＋"
     "分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——上一列"
     "（R147）是『維持觀察』，其名額（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）已用罄，"
     "§6 只剩 [提案]／[落地] 兩條合法出路。🔴 誠實記載（體例同 R141 那筆）：本列**不是**"
     "對 (c) 方向做出任何新判斷，R129 提出的既存提案（送四方複審一事）迄今仍待主控"
     "排定、尚未有結果；本列僅是把該既存未決狀態依款(5) 的封閉表格式重新登記一次，"
     "純因本輪把稽核痕跡機械推進到 R153 而觸發 §6 的 5 輪視窗時效。依 §6 重新武裝"
     "下一個視窗（連續『維持觀察』計數歸零）。"),
    (159, "[維持觀察]",
     "本輪是多 CPU 第十五輪收尾單人窗口（DEF-200-345～348；護欄層 guard-line 記帳＋分軌"
     "申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——R129 提出的既存提案"
     "（送四方複審一事）迄今仍待主控排定、尚未有結果，亦未提出新 Phase 2 提案。"
     "上一列（R153）是『提案』⇒ 連續『維持觀察』計數自本列起算為一，未觸上限"
     "（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。依 §6 重新武裝下一個視窗。"),
    (165, "[提案]",
     "本輪是 DEF-200-359 WindowsSmoke 逃生口缺失根治收尾單人窗口（護欄層 guard-line 記帳＋"
     "分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——上一列（R159）"
     "是『維持觀察』，其名額（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）已用罄，§6 只剩 "
     "[提案]／[落地] 兩條合法出路。🔴 誠實記載（體例同 R141／R153 那兩筆）：本列**不是**"
     "對 (c) 方向做出任何新判斷，R129 提出的既存提案（送四方複審一事）迄今仍待主控排定、"
     "尚未有結果；本列僅是把該既存未決狀態依款(5) 的封閉表格式重新登記一次，純因本輪把"
     "稽核痕跡機械推進到 R165 而觸發 §6 的 5 輪視窗時效。依 §6 重新武裝下一個視窗"
     "（連續『維持觀察』計數歸零）。"),
    (171, "[維持觀察]",
     "本輪是系列收斂後四方重驗收尾單人窗口（護欄層 guard-line 記帳＋分軌申報），未觸碰 "
     "ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——R129 提出的既存提案（送四方複審一事）"
     "迄今仍待主控排定、尚未有結果，亦未提出新 Phase 2 提案。上一列（R165）是『提案』⇒ "
     "連續『維持觀察』計數自本列起算為一，未觸上限（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。"
     "依 §6 重新武裝下一個視窗。"),
    (177, "[提案]",
     "本輪是掌舵者五問四方審查／DEF-200-340 結案、DEF-200-401 新立收尾單人窗口（護欄層 "
     "guard-line 記帳＋分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——"
     "上一列（R171）是『維持觀察』，其名額（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）已用罄，"
     "§6 只剩 [提案]／[落地] 兩條合法出路。🔴 誠實記載（體例同 R141／R153／R165 那三筆）："
     "本列**不是**對 (c) 方向做出任何新判斷，R129 提出的既存提案（送四方複審一事）迄今仍待"
     "主控排定、尚未有結果；本列僅是把該既存未決狀態依款(5) 的封閉表格式重新登記一次，純因"
     "本輪把稽核痕跡機械推進到 R177 而觸發 §6 的 5 輪視窗時效。依 §6 重新武裝下一個視窗"
     "（連續『維持觀察』計數歸零）。"),
    (183, "[維持觀察]",
     "本輪是掌舵者五問第五次四方覆核／DEF-200-420／421／422 新立即結、418 第一步收尾單人"
     "窗口（護欄層 guard-line 記帳＋分軌申報＋Mac 交棒任務書），未觸碰 ADR-XPLAT-013 方向 (c) "
     "觀測→阻斷轉換提案本身——R129 提出的既存提案（送四方複審一事）迄今仍待主控排定、尚未有"
     "結果，亦未提出新 Phase 2 提案。上一列（R177）是『提案』⇒ 連續『維持觀察』計數自本列"
     "起算為一，未觸上限（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。依 §6 重新武裝下一個視窗。"),
    (189, "[提案]",
     "本輪是掌舵者五問家族級結構鎖審計輪（DEF-200-451／452／453／454／086／231 結案回歸鎖收尾"
     "單人窗口；護欄層 guard-line 記帳＋分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷"
     "轉換提案本身——上一列（R183）是『維持觀察』，其名額（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）"
     "已用罄，§6 只剩 [提案]／[落地] 兩條合法出路。🔴 誠實記載（體例同 R141／R153／R165／R177）："
     "本列**不是**對 (c) 方向做出任何新判斷，R129 提出的既存提案（送四方複審一事）迄今仍待主控"
     "排定、尚未有結果；本列僅把該既存未決狀態依款(5) 的封閉表格式重新登記，純因本輪把稽核痕跡"
     "機械推進到 R189 而觸發 §6 的 5 輪視窗時效。依 §6 重新武裝下一個視窗（連續『維持觀察』"
     "計數歸零）。"),
    (195, "[維持觀察]",
     "本輪是掌舵者五問第十七次四方覆核（DEF-200-483 lint 規則①賦值／括號漏攔根治、DEF-200-478 兩個"
     "「哪一支是我」讀者收斂、簡報前置句）收尾單人窗口（護欄層 guard-line 記帳＋分軌申報），未觸碰"
     " ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——R129 提出的既存提案（送四方複審一事）迄今仍待"
     "主控排定、尚未有結果，亦未提出新 Phase 2 提案。上一列（R189）是『提案』⇒ 連續『維持觀察』計數"
     "自本列起算為一，未觸上限（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。"
     "依 §6 重新武裝下一個視窗。"),
    (208, "[提案]",
     "本輪是 DEF-200-506 結案（ONBOARDING 表③ nightly 錨機械回填）收尾單人窗口（護欄層 "
     "guard-line 記帳＋分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——"
     "上一列（R195）是『維持觀察』，其名額（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）已用罄，"
     "§6 只剩 [提案]／[落地] 兩條合法出路。🔴 誠實記載（體例同 R189 那筆）：本列**不是**"
     "對 (c) 方向做出任何新判斷，R129 提出的既存提案（送四方複審一事）依既有各列記載迄今"
     "仍待主控排定、尚未有結果；本列僅把該既存未決狀態依款(5) 的封閉表格式重新登記，純因"
     "本輪把稽核痕跡機械推進到 R208 而觸發 §6 的 5 輪視窗時效。依 §6 重新武裝下一個視窗"
     "（連續『維持觀察』計數歸零）。"),
    (214, "[維持觀察]",
     "本輪是哨兵自願停機後不續跑三根因（DEF-200-560／561／562）修復收尾窗口（護欄層 "
     "guard-line 記帳＋分軌申報），未觸碰 ADR-XPLAT-013 方向 (c) 觀測→阻斷轉換提案本身——"
     "R129 提出的既存提案（送四方複審一事）迄今仍待主控排定、尚未有結果，亦未提出新 Phase 2 "
     "提案。上一列（R208）是『提案』⇒ 連續『維持觀察』計數自本列起算為一，未觸上限"
     "（`_PHASE2_MAX_CONSECUTIVE_DEFERRALS=1`）。依 §6 重新武裝下一個視窗。"),
)
#: 到期輪由末列導出、不另立常數（一份知識一個家；同 `_REPIN_NET_CAP_SCHEDULE` 的
#: 「生效點＝首列、現值＝末列，皆由表導出」）。
_PHASE2_DUE_ROUND = _PHASE2_REVIEW_LOG[-1][0] + _PHASE2_REVIEW_WINDOW


def live_repin_round(log: Sequence[tuple[str, int, int, int, str]] | None = None) -> int:
    """稽核痕跡上的最大輪號＝本檔各到期判準共用的時鐘（推不出回 0）。

    抽成具名函式而不是各處重寫一遍 `max(...)`：`repin_cost_ratchet_problems()` 早已
    在做同一件事，第二份手抄本就是本檔一路在治的病。
    """
    rows = _GUARD_LINES_REPIN_LOG if log is None else log
    return max((no for no, _d in repin_round_nets(rows)), default=0)


def pricing_exemption_problems(
    latest_round: int | None = None,
    baseline: int | None = None,
    total: int | None = None,
    *,
    exempt_round: int = _PRICING_CHANGE_EXEMPT_ROUND,
    frozen_exempt_round: int = _FROZEN_PRICING_CHANGE_EXEMPT_ROUND,
    baseline_policy_version: str | None = None,
    current_policy_version: str | None = None,
) -> list[str]:
    """計價規則變更豁免的到期判準（空＝通過）。純函式，紅綠由合成注入自證。

    三款，各帶方括號標籤（本檔的零串音紀律）：
      (1) `[量不到]` `baseline`／`total` 任一取不到 —— 取不到就沒有東西可判，而
          「讓它取不到」正是最省力的滿足方式（同 `repin_log_problems()` 款(1) 的理由）。
      (2) `[豁免過期]` 稽核痕跡已走到豁免輪**之後**，而 baseline 的 provenance
          （`baseline_policy_version`）不等於目前這把尺（`current_policy_version`）——
          出口＝重釘 baseline（`--update`，一行 diff，同時寫回 provenance），永遠開著。
          史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§42。
      (3) `[豁免被延期]` 豁免輪被調大 —— 本常數只准調小。調大它就是把「豁免只限一輪」
          這件事本身取消掉，而「口頭承諾＝零機制＝真的空轉」在本 repo 已有實證。

    誠實劃界：本判準保證「豁免不會活過那一輪」，**不保證那一輪的豁免是對的**（那是
    修憲程序與人審的責任），也不看 `TOTAL_INCREASE_LIMIT` 那 20% 的結構性緩衝——那是
    ADR-SD07-001 的既有設計，不在本條文射程內。`baseline_policy_version`／
    `current_policy_version` 任一為 `None`（含兩個都沒傳——呼叫端忘記接線的預設狀態）
    一律判定**未重釘**（安全預設：無法確認就當沒發生，不是放行）。
    """
    problems: list[str] = []
    if exempt_round > frozen_exempt_round:
        problems.append(
            f"[豁免被延期] 豁免輪由 {frozen_exempt_round} 推遲為 {exempt_round}——"
            "本常數只准調小。它不是門檻而是**到期日**：往後挪等於把「只限計價規則變更"
            "當輪」磨成一個永久豁免，而那正是本載體立案要防的形態（沒有機械載體的豁免"
            "＝口頭承諾，本 repo 已實證會真的空轉）")
    if not baseline or not total:
        problems.append(
            f"[量不到] baseline={baseline}／total={total} 任一為 0 或 None ⇒ 本判準沒有"
            "母體可判。現查：`python AutoClaude/tools/check_loc_budget.py --json` 的 "
            "`baseline`／`total` 兩欄；讀不到檔或掃不到檔一律當失效，不是放行")
        return problems
    live = live_repin_round() if latest_round is None else latest_round
    policy_repinned = (
        baseline_policy_version is not None
        and current_policy_version is not None
        and baseline_policy_version == current_policy_version
    )
    if live > exempt_round and not policy_repinned:
        problems.append(
            f"[豁免過期] 稽核痕跡已走到 R{live}（豁免輪＝R{exempt_round}，只涵蓋那一輪），"
            f"而 AutoClaude/.loc_baseline 的 provenance＝{baseline_policy_version!r}，"
            f"不等於目前這把尺 {current_policy_version!r}（baseline={baseline}／"
            f"total={total} 僅供對照，本判準不再從兩者大小反推狀態——見上方 DEF-200-208"
            "訂正）。出口只有一個且永遠開著：`python AutoClaude/tools/check_loc_budget.py "
            "--update`（一行 diff，同時重釘 baseline 數值與 provenance）。"
            "🔴 反向出口已封：不得調大 _PRICING_CHANGE_EXEMPT_ROUND 讓紅字消失"
            "（款(3) 的方向鎖只准調小），也不得偽造 baseline_policy_version")
    return problems


def phase2_review_problems(
    log: Sequence[tuple[int, str, str]] | None = None,
    latest_round: int | None = None,
    *,
    window: int = _PHASE2_REVIEW_WINDOW,
    frozen_window: int = _FROZEN_PHASE2_REVIEW_WINDOW,
    max_deferrals: int = _PHASE2_MAX_CONSECUTIVE_DEFERRALS,
    frozen_max_deferrals: int = _FROZEN_PHASE2_MAX_CONSECUTIVE_DEFERRALS,
) -> list[str]:
    """ADR-XPLAT-012 條文五 §6「5 輪時效」的判準（空＝通過）。純函式，紅綠由注入自證。

    六款：
      (1) `[空表]` 一列都沒有 —— 整張表被刪掉時下面幾條全部無事可判＝fail-open。
      (2) `[輪號未遞增]` —— 到期輪由**末列**導出，輪號不遞增時「誰在位」的語意不成立。
      (3) `[結局不在封閉表]` —— §6 只給兩條出路（＋「已落地」），開放式字串等於沒有分類，
          款(5) 的連續計數就無從判起。
      (4) `[無理由]` 理由欄過短 —— 「延期」兩個字不是理由（同 `repin_log_problems()` 款(5)）。
      (5) `[連續空轉]` 連續 `[維持觀察]` 超過上限 —— §6 允許重新武裝視窗，本款讓
          「每輪貼一行就能無限期買下去」有代價。
      (6) `[時效逾期]` 稽核痕跡已走過末列 ＋ 視窗 —— 到期而無任何 §6 決議。
      (7) `[視窗被放寬]`／`[上限被放寬]` 兩個代價常數被調大 —— 只准調小。
    """
    rows = list(_PHASE2_REVIEW_LOG if log is None else log)
    problems: list[str] = []
    if window > frozen_window:
        problems.append(
            f"[視窗被放寬] 視窗由 {frozen_window} 輪放寬為 {window} 輪——只准調小。"
            "放寬它就是把條文五 §6 的「5 輪」改成一句可以自己改的話")
    if max_deferrals > frozen_max_deferrals:
        problems.append(
            f"[上限被放寬] 連續維持觀察上限由 {frozen_max_deferrals} 調升為 "
            f"{max_deferrals}——只准調小。調高它＝把「不留無限期空轉的觀察機制」取消掉")
    if not rows:
        problems.append(
            "[空表] _PHASE2_REVIEW_LOG 一列都沒有——條文五 §6 的時效又回到「只寫在散文裡」"
            "的狀態（該 ADR 自己的〈未解決缺口〉節就是在說這件事）。至少要有起算錨那一列")
        return problems
    for (r0, _o0, _x0), (r1, _o1, _x1) in zip(rows, rows[1:]):
        if r1 <= r0:
            problems.append(
                f"[輪號未遞增] R{r0} 之後又出現 R{r1}——到期輪由末列導出，"
                "輪號不遞增時末列的語意不成立（同 `net_cap_schedule_problems()`）")
    run = 0
    for rnd, outcome, reason in rows:
        if outcome not in _PHASE2_OUTCOMES:
            problems.append(
                f"[結局不在封閉表] R{rnd} 的結局標記 {outcome!r} 不在 {_PHASE2_OUTCOMES}"
                "——封閉表刻意禁止擴表：開放式字串會讓款(5) 的連續計數無從判起")
        if len(reason.strip()) < 20:
            problems.append(
                f"[無理由] R{rnd} 那一列的理由欄只有 {len(reason.strip())} 字——"
                "「延期」兩個字不是理由；每一次重新武裝都要有人負責解釋")
        run = run + 1 if outcome == "[維持觀察]" else 0
        if run > max_deferrals:
            problems.append(
                f"[連續空轉] 到 R{rnd} 已連續 {run} 次 `[維持觀察]`，上限是 "
                f"{max_deferrals} 次——條文五 §6 逐字寫「不留無限期空轉的觀察機制」。"
                "合法出口：提出 Phase 2 提案（`[提案]`）或讓某個方向真的落地（`[落地]`），"
                "連續計數即歸零。**不要調高上限**——它只准下修")
    live = live_repin_round() if latest_round is None else latest_round
    due = rows[-1][0] + window
    if live > due:
        problems.append(
            f"[時效逾期] 稽核痕跡已走到 R{live}，超過到期輪 R{due}"
            f"（末列 R{rows[-1][0]} ＋ 視窗 {window} 輪）而 _PHASE2_REVIEW_LOG 沒有新列。"
            "條文五 §6 給的兩條合法出路：①提出 Phase 2 提案並走條文六的四方複審"
            "（追加一列 `[提案]`）；②具名記錄「決定維持觀察模式」的理由並重新武裝下一個"
            "視窗（追加一列 `[維持觀察]`，但受款(5) 的連續上限管）。"
            "刻意沒有「延期」參數——可延期的到期日不是到期日")
    return problems


def _loc_pricing_facts() -> tuple[int, int, str | None]:
    """現查 `(baseline, total, baseline_policy_version)`——三個都是量測值，刻意不寫死
    在本檔（DEF-200-208 追加第三項：baseline 是用哪一把尺釘的 provenance）。

    走 `AutoClaude/tools/check_loc_budget.py` 的公開面（`read_baseline()` ＋
    `build_reports()` ＋ `read_baseline_policy_version()`），與
    `test_block_destructive_git_r83.py` 取用該模組的方式同一條路。
    """
    sys.path.insert(0, str(_REPO / "AutoClaude" / "tools"))
    import check_loc_budget as CLB  # noqa: PLC0415
    baseline = CLB.read_baseline() or 0
    total = sum(r.loc for r in CLB.build_reports(CLB.load_overrides()))
    return baseline, total, CLB.read_baseline_policy_version()


def _current_policy_version() -> str:
    """現查 `check_loc_budget.POLICY_VERSION`——「目前這把尺叫什麼名字」的單一出處。

    抽成具名函式而不是在三個呼叫點各自 import 一次：本檔已有的教訓（同一模組匯入
    散落多處）就是下一輪會漂移的複本。
    """
    sys.path.insert(0, str(_REPO / "AutoClaude" / "tools"))
    import check_loc_budget as CLB  # noqa: PLC0415
    return CLB.POLICY_VERSION


class TestPricingChangeExemptionExpiresOnItsOwn(unittest.TestCase):
    """🔴 ADR-XPLAT-013 條文三：計價規則變更豁免的**機械載體**。
    史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§43。"""

    def test_the_exemption_is_green_only_inside_its_own_round(self) -> None:
        baseline, total, baseline_policy_version = _loc_pricing_facts()
        self.assertGreater(total, 0, "掃不到 total ⇒ 本組鎖沒有母體（fail-loud，不是放行）")
        self.assertEqual(
            pricing_exemption_problems(
                baseline=baseline, total=total,
                baseline_policy_version=baseline_policy_version,
                current_policy_version=_current_policy_version()),
            [],
            f"真表今天就被判紅 ⇒ 豁免輪設得太早，本輪自己付不出來；稽核痕跡最新輪＝"
            f"R{live_repin_round()}、豁免輪＝R{_PRICING_CHANGE_EXEMPT_ROUND}、"
            f"baseline={baseline}／total={total}／"
            f"baseline_policy_version={baseline_policy_version!r}")

    def test_the_next_round_cannot_reuse_the_exemption(self) -> None:
        """🔴 主牙：時鐘走過豁免輪之後，provenance 未指向目前這把尺的 baseline 必紅。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§44。"""
        _baseline, total, _bpv = _loc_pricing_facts()
        current_policy_version = _current_policy_version()
        stale_policy_version = f"{current_policy_version}-r102-synthetic-stale"
        self.assertTrue(
            any("[豁免過期]" in p for p in pricing_exemption_problems(
                latest_round=_PRICING_CHANGE_EXEMPT_ROUND + 1,
                baseline=total, total=total,
                baseline_policy_version=stale_policy_version,
                current_policy_version=current_policy_version)),
            "下一輪還帶著 provenance 未指向目前這把尺的 baseline 竟然放行 ⇒ "
            "豁免又退回口頭承諾")

    def test_repinning_the_baseline_is_a_real_exit(self) -> None:
        _baseline, total, _bpv = _loc_pricing_facts()
        current_policy_version = _current_policy_version()
        self.assertEqual(
            pricing_exemption_problems(
                latest_round=_PRICING_CHANGE_EXEMPT_ROUND + 1,
                baseline=total, total=total,
                baseline_policy_version=current_policy_version,
                current_policy_version=current_policy_version), [],
            "已把 baseline 的 provenance 重釘為目前這把尺卻仍判紅 ⇒ 這道鎖沒有出口，"
            "實務上一定被整個關掉（ARCH-02 判例）")

    def test_postponing_the_exemption_round_is_red(self) -> None:
        self.assertTrue(
            any("[豁免被延期]" in p for p in pricing_exemption_problems(
                latest_round=_PRICING_CHANGE_EXEMPT_ROUND + 1,
                baseline=1, total=1,
                exempt_round=_FROZEN_PRICING_CHANGE_EXEMPT_ROUND + 1)),
            "把豁免輪往後挪竟然放行 ⇒ 一行 diff 就能把單輪豁免磨成永久豁免")

    def test_an_unmeasurable_surface_fails_loud(self) -> None:
        self.assertTrue(
            any("[量不到]" in p for p in pricing_exemption_problems(
                latest_round=_PRICING_CHANGE_EXEMPT_ROUND + 1, baseline=0, total=0)),
            "量不到竟然當成通過 ⇒ 「讓它量不到」就是最省力的滿足方式（fail-open）")


class TestPhase2FiveRoundDeadlineIsMechanical(unittest.TestCase):
    """🔴 ADR-XPLAT-012 條文五 §6 的 5 輪時效——該 ADR 自陳「零具名常數與判準」的那一項。

    WHY：§6 逐字寫「不留無限期空轉的觀察機制——同本 repo `_REPIN_NET_CAP_DUE_ROUND`
    的到期義務設計哲學：義務要能被看見、要有到期時點」，而它自己當輪並沒有那個東西。
    本組鎖就是把那句話兌現成一個會紅的東西。
    """

    def test_the_live_log_is_green_and_the_due_round_is_derived(self) -> None:
        self.assertEqual(
            phase2_review_problems(), [],
            f"真表今天就被判紅——稽核痕跡最新輪＝R{live_repin_round()}、"
            f"到期輪＝R{_PHASE2_DUE_ROUND}、末列＝{_PHASE2_REVIEW_LOG[-1][:2]}")
        self.assertEqual(
            _PHASE2_DUE_ROUND, _PHASE2_REVIEW_LOG[-1][0] + _PHASE2_REVIEW_WINDOW,
            "到期輪必須由末列導出——寫死第二份就是「一份知識兩個家」，兩份必然漂移")

    def test_running_past_the_due_round_without_a_decision_is_red(self) -> None:
        self.assertTrue(
            any("[時效逾期]" in p for p in phase2_review_problems(
                latest_round=_PHASE2_DUE_ROUND + 1)),
            "走過到期輪而表上沒有新列竟然放行 ⇒ 5 輪時效又只是散文")

    def test_appending_a_decision_rearms_the_window(self) -> None:
        rearmed = (*_PHASE2_REVIEW_LOG,
                   (_PHASE2_DUE_ROUND + 1, "[提案]",
                    "合成語料：本輪提出 Phase 2 阻斷模式提案並送條文六的四方複審。"))
        self.assertEqual(
            phase2_review_problems(rearmed, latest_round=_PHASE2_DUE_ROUND + 1), [],
            "照 §6 追加一列決議竟然仍判紅 ⇒ 這道鎖沒有出口")

    def test_two_consecutive_deferrals_are_red(self) -> None:
        """🔴 本表真正的牙：靠貼 `[維持觀察]` 無限期買下去必須有代價。"""
        anchor = _PHASE2_REVIEW_LOG[-1][0]
        deferrals = (
            (anchor + 1, "[維持觀察]", "合成語料：本輪決定維持觀察模式，理由 A 夠長可過款(4)。"),
            (anchor + 2, "[維持觀察]", "合成語料：本輪又決定維持觀察模式，理由 B 夠長可過款(4)。"),
        )
        self.assertTrue(
            any("[連續空轉]" in p for p in phase2_review_problems(
                deferrals, latest_round=anchor + 2)),
            "連續兩次維持觀察竟然放行 ⇒ 「不留無限期空轉」沒有機械面")

    def test_the_two_cost_constants_only_shrink(self) -> None:
        self.assertTrue(
            any("[視窗被放寬]" in p for p in phase2_review_problems(
                latest_round=0, window=_FROZEN_PHASE2_REVIEW_WINDOW + 1)),
            "視窗被放寬竟然放行 ⇒ 條文五 §6 的「5 輪」變成一句可以自己改的話")
        self.assertTrue(
            any("[上限被放寬]" in p for p in phase2_review_problems(
                latest_round=0,
                max_deferrals=_FROZEN_PHASE2_MAX_CONSECUTIVE_DEFERRALS + 1)),
            "連續空轉上限被調高竟然放行 ⇒ 款(5) 的代價可以一行 diff 取消")

    def test_a_malformed_row_is_red(self) -> None:
        bad_outcome = ((99, "[隨便寫]", "合成語料：結局標記不在封閉表內，理由欄夠長。"),)
        self.assertTrue(
            any("[結局不在封閉表]" in p for p in phase2_review_problems(
                bad_outcome, latest_round=0)),
            "開放式結局字串竟然放行 ⇒ 款(5) 的連續計數無從判起")
        no_reason = ((99, "[維持觀察]", "延期"),)
        self.assertTrue(
            any("[無理由]" in p for p in phase2_review_problems(no_reason, latest_round=0)),
            "「延期」兩個字被當成理由 ⇒ 每一次重新武裝就沒有人負責解釋")
        self.assertTrue(
            any("[空表]" in p for p in phase2_review_problems((), latest_round=0)),
            "空表竟然放行 ⇒ 把整張表刪掉就是最省力的滿足方式（fail-open）")

    def test_a_non_increasing_round_is_red(self) -> None:
        flat = (*_PHASE2_REVIEW_LOG,
                (_PHASE2_REVIEW_LOG[-1][0], "[提案]",
                 "合成語料：輪號與末列相同，末列語意不成立，理由欄夠長可過款(4)。"))
        self.assertTrue(
            any("[輪號未遞增]" in p for p in phase2_review_problems(flat, latest_round=0)),
            "輪號不遞增竟然放行 ⇒ 「到期輪由末列導出」的語意不成立")


def guard_line_composition() -> dict[str, tuple[int, int]]:
    """ADR-XPLAT-013 Phase2 (c)（D-4：降級為觀測欄）：逐檔 `(def test* 函式數,
    assert 呼叫數)`——提案 §2.1 候選 c1／c2，**只印不擋、不接任何棘輪**。裁決理由
    （`AutoSDD_Adjudication_Record_R110.md` §1.4 D-4）：換算係數跨檔離散度達 6.52×，
    單一實測上限在半數母體上必然失準，先觀察一輪再由四方裁定是否轉阻斷。誠實劃界：
    `assert` 判準＝裸 `assert` ∪ `.assertXxx(` 呼叫，`subTest` 站點不併計（同提案）。
    """
    root = _REPO / _GUARD_DIR_REL
    out: dict[str, tuple[int, int]] = {}
    for p in sorted(root.glob(_GUARD_LINE_PATTERN)):
        if p.name.startswith(_TRANSIENT_PREFIX):
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        test_count = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith("test"))
        assert_count = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.Assert)
            or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr.startswith("assert")))
        out[p.name] = (test_count, assert_count)
    return out


def repin_prefix_len_after_append(log: tuple, old: int, new: int, has_drift: bool) -> int:
    """草稿印的 `_REPIN_LOG_FROZEN_PREFIX_LEN`：新列「已貼」時不再多算一列（OI-20261208-026）。

    修前成因：一律印 `len(log) + 1`，只對「新列尚未貼」成立；新列貼上後重跑（本工具自己的
    指示）或乾淨 HEAD 上，印值恆比 `test_the_frozen_prefix_covers_every_row_this_round`
    要的 `len(log)` 多一，照貼即紅。判準＝稽核列鏈尾的結果值等於現況總額 ⇒ 該列已在表內。
    淨額為 0 且有逐檔漂移時鏈尾必然也等於現況，但那一列確實尚待追加，故仍加一。
    """
    if not log:
        return 1
    if new == old:
        return len(log) + 1 if has_drift else len(log)
    return len(log) if log[-1][2] == new else len(log) + 1


def _print_guard_lines() -> None:
    """印出可直接貼回 `_FROZEN_GUARD_LINES` 的 dict 字面 ＋ 淨額 ＋ 稽核列草稿。

    三段輸出對應重釘要動的三個地方，照貼即可：淨額註解行、新的凍結表、
    `_GUARD_LINES_REPIN_LOG` 的新列（理由欄留空給人填——**刻意不代填**，
    ARCH-01 要的就是有人為那個淨額負責）。第四段是 (c) 觀測欄（D-4），純印出、
    不影響前三段的任何判準或數字。
    """
    current = guard_lines_in_worktree()
    old, new = sum(_FROZEN_GUARD_LINES.values()), sum(current.values())
    print(f"# 淨額 {old}→{new} ({new - old:+d})")
    # 🔴 R79：逐檔漂移**一律印**，即使淨額為 0。修前實況：乾淨 HEAD 上有三支檔與磁碟
    # 不符而淨額恰為 0，本工具首行印 `(+0)`、尾行印 `+0` 的稽核列草稿 ⇒ 照流程走的人
    # 只會看到「不需要重釘」。一個看不見自己盲區的重釘入口，會讓盲區永遠留在原地。
    drift = guard_line_drift(_FROZEN_GUARD_LINES, current)
    print(f"# 逐檔漂移 {len(drift)} 支"
          + ("（淨額為 0 時本行仍會說話——那正是 R79 補它的理由）" if new == old else ""))
    for name, before, after in drift:
        print(f"#   DIFF {name} {before} -> {after} ({after - before:+d})")
    print("_FROZEN_GUARD_LINES: dict[str, int] = {")
    for name, n in sorted(current.items()):
        print(f'    "{name}": {n},')
    print("}")
    print(f'# _GUARD_LINES_REPIN_LOG 新列：("R<n>", {old}, {new}, {new - old:+d}, "<理由>"),')
    # append-only 的機械面（R79）：草稿一律以「追加那一列之後」的狀態算——
    # 前綴涵蓋含新列在內的全部列，指紋即該張表的指紋。追加後照貼這兩行即可。
    after = repin_prefix_len_after_append(_GUARD_LINES_REPIN_LOG, old, new, bool(drift))
    print(f"# _REPIN_LOG_FROZEN_PREFIX_LEN = {after}  # 追加新列後的總列數")
    print("#   （下面這個 sha 要在**貼上新列之後**重跑本指令才算得出來；"
          "本次印的是尚未追加時的值）")
    print(f'# _REPIN_LOG_HISTORY_SHA256 = "'
          f'{repin_log_history_digest(_GUARD_LINES_REPIN_LOG, after)}"')
    for label, items in (("逃逸", guard_surface_escapes()), ("涵蓋缺口", guard_baseline_gaps())):
        if items:
            print(f"# [{label}] {items}")
    comp = guard_line_composition()
    total_tests = sum(t for t, _a in comp.values())
    total_asserts = sum(a for _t, a in comp.values())
    print(f"# [觀測欄][D-4] test 函式數={total_tests} assert 呼叫數={total_asserts}"
          "（只印不擋，ADR-XPLAT-013 Phase2 (c) 降級觀測；不接任何棘輪）")


class TestRegressionLaneSplit(unittest.TestCase):
    """ADR-XPLAT-013 Phase2 (b)（D-1＝S-2）：回歸鎖軌／功能軌分軌計價（DEF-200-211）。

    驗收判準對齊 `ADR-XPLAT-013_Phase2_Proposal_R108.md` §5.1／§5.2；裁決存證見
    `AutoSDD_Adjudication_Record_R110.md` §1.4 D-1/D-6。落地輪＝R116； round-label-ok
    `_REGRESSION_LANE_SINCE = 117`（下一輪起才真的生效，落地輪自己不追溯）。
    """

    # ── 真實資料現查（生產閘門）──────────────────────────────────────────
    def test_the_real_tables_pass_the_split_guard(self) -> None:
        problems = lane_split_problems()
        self.assertEqual(problems, [], "分軌申報守衛：\n  " + "\n  ".join(problems))

    # ── §5.1 五款逐款突變驗紅 ────────────────────────────────────────────
    def test_clause_1_empty_table_past_since_is_red(self) -> None:
        main = (("R117", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md 全額功能軌工作"),)
        problems = lane_split_problems(main, (), since=117, latest_round=117)
        self.assertTrue(any("[空表]" in p for p in problems), problems)

    def test_clause_1_green_before_since(self) -> None:
        main = (("R116", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md"),)
        problems = lane_split_problems(main, (), since=117, latest_round=116)
        self.assertFalse([p for p in problems if "[空表]" in p], problems)

    def test_clause_2_unreported_lane_is_red(self) -> None:
        """🔴 `lane` 帶一列占位（R118 round-label-ok）避撞款1——本款測「表非空但這輪沒申報」。"""
        main = (
            ("R117", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md"),
            ("R118", 150, 200, 20, "[非淨減法輪][全額功能軌] 逐檔清單＝x.md"),
        )
        lane = (("R118", 20, "占位列：R118 全額回歸鎖軌，僅用來讓表非空"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=118)
        self.assertTrue(any("[軌別未申報]" in p for p in problems), problems)

    def test_clause_2_green_with_full_functional_marker(self) -> None:
        main = (
            ("R117", 100, 150, 50, "[非淨減法輪][全額功能軌] 逐檔清單＝x.md"),
            ("R118", 150, 200, 20, "[非淨減法輪] 逐檔清單＝x.md"),
        )
        lane = (("R118", 20, "占位列：R118 全額回歸鎖軌，僅用來讓表非空"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=118)
        self.assertFalse([p for p in problems if "[軌別未申報]" in p], problems)

    def test_clause_2_green_with_lane_entry(self) -> None:
        main = (("R117", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 30, "逐檔清單＝x.md 回歸鎖軌部分"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=117)
        self.assertFalse([p for p in problems if "[軌別未申報]" in p], problems)

    def test_clause_3_lane_exceeding_parent_is_red(self) -> None:
        main = (("R117", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 60, "逐檔清單＝x.md（刻意大於母項，驗證款3）"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=117)
        self.assertTrue(any("[子項大於母項]" in p for p in problems), problems)

    def test_clause_3_green_when_lane_equals_parent(self) -> None:
        main = (("R117", 100, 150, 50, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 50, "逐檔清單＝x.md 全額回歸鎖軌"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=117)
        self.assertFalse([p for p in problems if "[子項大於母項]" in p], problems)

    def test_clause_3_negative_main_round_skips_the_subset_bound(self) -> None:
        """SD-1（R117 合成 round-label-ok）：母項負⇒款3綠（誠實毛增量）；套利面款4承接。"""
        main = (("R117", 500, 450, -50, "[非淨減法輪] 淨減法輪誠實申報，逐檔清單＝x.md"),)
        ok = lane_split_problems(main, (("R117", 30, "毛增量申報"),),
                                 since=117, latest_round=117)
        self.assertFalse([p for p in ok if "[子項大於母項]" in p], ok)
        hot = lane_split_problems(main, (("R117", 999, "母項為負而子項爆表"),),
                                  since=117, cap=309, latest_round=117)
        self.assertFalse([p for p in hot if "[子項大於母項]" in p], hot)
        self.assertTrue(any("[回歸鎖軌超上限]" in p for p in hot), hot)

    def test_clause_4_lane_over_cap_is_red(self) -> None:
        main = (("R117", 100, 500, 400, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 400, "逐檔清單＝x.md（刻意超過上限，驗證款4）"),)
        problems = lane_split_problems(main, lane, since=117, cap=309, latest_round=117)
        self.assertTrue(any("[回歸鎖軌超上限]" in p for p in problems), problems)

    def test_clause_4_green_when_pinned_to_the_cap(self) -> None:
        """貼齊上限即合法（同 R99/R101/R113 判例：兌現值可以恰好貼齊到期目標）。round-label-ok"""
        main = (("R117", 100, 409, 309, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 309, "逐檔清單＝x.md 全額回歸鎖軌"),)
        problems = lane_split_problems(main, lane, since=117, cap=309, latest_round=117)
        self.assertFalse([p for p in problems if "[回歸鎖軌超上限]" in p], problems)

    def test_clause_4_approved_overage_is_the_named_escape(self) -> None:
        main = (("R117", 100, 500, 400, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 400, "逐檔清單＝x.md"),)
        overage = {"R117": (400, "合成注入測試：核准 R117 回歸鎖軌一次性例外")}
        problems = lane_split_problems(main, lane, since=117, cap=309,
                                        approved_overage=overage, latest_round=117)
        self.assertFalse([p for p in problems if "[回歸鎖軌超上限]" in p], problems)

    def test_clause_5_since_decreased_is_red(self) -> None:
        problems = lane_split_problems((), (), since=116, frozen_since=117, latest_round=116)
        self.assertTrue(any("[減免軌被追溯]" in p for p in problems), problems)

    def test_clause_5_since_increased_or_same_is_green(self) -> None:
        problems = lane_split_problems((), (), since=118, frozen_since=117, latest_round=116)
        self.assertFalse([p for p in problems if "[減免軌被追溯]" in p], problems)
        problems = lane_split_problems((), (), since=117, frozen_since=117, latest_round=116)
        self.assertFalse([p for p in problems if "[減免軌被追溯]" in p], problems)

    def test_clause_5_cap_increased_is_red(self) -> None:
        problems = lane_split_problems((), (), cap=400, frozen_cap=309, latest_round=116)
        self.assertTrue(any("[上限被放寬]" in p for p in problems), problems)

    def test_clause_5_cap_decreased_or_same_is_green(self) -> None:
        problems = lane_split_problems((), (), cap=300, frozen_cap=309, latest_round=116)
        self.assertFalse([p for p in problems if "[上限被放寬]" in p], problems)
        problems = lane_split_problems((), (), cap=309, frozen_cap=309, latest_round=116)
        self.assertFalse([p for p in problems if "[上限被放寬]" in p], problems)

    # ── 延伸款：[生效前宣告]（§1.6.3 第 3 題的申報面） ────────────────────
    def test_clause_6_pre_since_lane_declaration_is_red(self) -> None:
        main = (("R116", 100, 350, 250, "[非淨減法輪] 落地輪本身逐檔清單＝x.md"),)
        lane = (("R116", 250, "刻意把落地輪自己的淨額全記進回歸鎖軌，驗證款6"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=116)
        self.assertTrue(any("[生效前宣告]" in p for p in problems), problems)

    def test_clause_6_green_at_or_after_since(self) -> None:
        main = (("R117", 100, 350, 250, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 250, "逐檔清單＝x.md 全額回歸鎖軌"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=117)
        self.assertFalse([p for p in problems if "[生效前宣告]" in p], problems)

    # ── §5.2 分軌不放寬既有門檻的機械自證 ─────────────────────────────────
    def test_the_split_does_not_widen_the_functional_lane(self) -> None:
        """空的回歸鎖軌表 ⇒ `repin_growth_problems()` 的結果必須與分軌前逐字相同。"""
        before = repin_growth_problems(_GUARD_LINES_REPIN_LOG)
        after = repin_growth_problems(_GUARD_LINES_REPIN_LOG, regression_lane=())
        self.assertEqual(before, after,
                          "傳空的回歸鎖軌表卻改變了判定結果 ⇒ 分軌退化為現制這件事沒有做到")
        after_none = repin_growth_problems(_GUARD_LINES_REPIN_LOG, regression_lane=None)
        self.assertEqual(before, after_none)

    def test_the_split_cannot_be_used_by_its_own_landing_round(self) -> None:
        """落地輪（R116 round-label-ok）不得把淨額全記回歸鎖軌豁免自己（§1.6.3 第 3 題）。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§45。"""
        main = (("R116", 100, 500, 400, "[非淨減法輪] 落地輪本體：分軌判準與平行表本身"),)
        lane = (("R116", 400, "刻意把落地輪全部淨額謊報成回歸鎖軌，驗證自我豁免防線"),)
        red = repin_growth_problems(main, since=100, net_cap=300,
                                     regression_lane=lane, regression_lane_since=117)
        self.assertTrue(any("[超出每輪上限]" in p for p in red), red)
        green = repin_growth_problems(main, since=100, net_cap=300,
                                       regression_lane=lane, regression_lane_since=116)
        self.assertFalse([p for p in green if "[超出每輪上限]" in p], green)

    def test_the_regression_lane_cap_is_taken_from_measurement_not_invention(self) -> None:
        """cap 常數必須等於一個可由 `_GUARD_LINES_REPIN_LOG` 現查導出的實測值（零加減推算）。"""
        basis_round, basis_delta = _regression_lane_cap_basis()
        self.assertEqual(basis_delta, _REGRESSION_LANE_ROUND_CAP)
        matches = [r for r in _GUARD_LINES_REPIN_LOG
                   if r[0] == basis_round and r[3] == basis_delta]
        self.assertTrue(matches, f"{basis_round} 那一列（淨額 {basis_delta}）"
                        "已不在 _GUARD_LINES_REPIN_LOG 裡 ⇒ cap 的取值基準憑空浮動")

    # ── 對抗性探針（逐形態，不只量一種——ADR §1.5 教訓）─────────────────────
    def test_adversarial_probe_functional_code_written_as_test_method_is_not_a_free_pass(
        self,
    ) -> None:
        """探針①：把一輪的功能成長申報成回歸鎖軌（純靠嘴說「這是回歸測試」）不能豁免上限——
        `lane_split_problems()` 的款「回歸鎖軌超上限」只認淨額與名冊，不採信理由欄的自稱。
        """
        main = (("R117", 100, 900, 800,
                 "[非淨減法輪] 全部宣稱為回歸測試，實為新判準面（探針①語料）"),)
        lane = (("R117", 800, "全部宣稱為回歸測試（探針①：口頭宣稱不是名冊核准）"),)
        problems = lane_split_problems(main, lane, since=117, cap=309, latest_round=117)
        self.assertTrue(any("[回歸鎖軌超上限]" in p for p in problems), problems)

    def test_adversarial_probe_round_and_lane_split_combo_is_caught(self) -> None:
        """探針④：拆輪次 × 拆軌別組合套利——把功能成長全塞進回歸鎖軌、企圖用「回歸鎖軌
        不受連續上升鎖管」躲開款(11)。本探針宣告的回歸鎖軌淨額同時大於同輪主表淨額
        （款3 該擋）且超過上限（款4 該擋），驗證兩款同時開火時不會互相掩蓋——不能靠
        觸發其中一款掩護另一款失效。
        """
        main = (("R117", 100, 900, 800, "[非淨減法輪] 逐檔清單＝x.md"),)
        lane = (("R117", 850, "刻意宣告超過母項，企圖以回歸鎖軌吃下全部再豁免自己"),)
        problems = lane_split_problems(main, lane, since=117, cap=309, latest_round=117)
        self.assertTrue(any("[子項大於母項]" in p for p in problems), problems)
        self.assertTrue(any("[回歸鎖軌超上限]" in p for p in problems), problems)

    def test_adversarial_probe_exec_docstring_arbitrage_is_a_known_gap(self) -> None:
        """探針②（誠實劃界，非通過項）：`exec(__doc__)` 把功能碼藏進敘事載體、執行期才
        取出——`lane_split_problems()`／候選 2 的 C2~C4 掃的是 AST 節點與字面，看不到
        字串內容。此格明文記為已知缺口而非通過，承接＝ADR-XPLAT-013 Phase2 D-3
        （ruff S102，DEF-200-209／DEF-200-217 E2）——本測試只確認「本判準確實對此
        沒有鑑別力」這件事被誠實記著，不假裝已經擋住。
        """
        main = (
            ("R117", 100, 150, 50,
             '[非淨減法輪][全額功能軌] exec(__doc__) 型套利語料（探針②）'),
            ("R118", 150, 170, 20, "[非淨減法輪] 逐檔清單＝x.md"),
        )
        # lane 帶一列占位（避免撞款1）；R117（round-label-ok）主表已標「全額功能
        # 軌」，本判準結構上看不出這行理由背後藏著 exec(__doc__)——這正是本探針要誠實
        # 記錄的缺口：判準綠燈，缺口仍在。
        lane = (("R118", 20, "占位列：R118 全額回歸鎖軌，僅用來讓表非空"),)
        problems = lane_split_problems(main, lane, since=117, latest_round=118)
        self.assertEqual(problems, [],
                          "本判準對 exec(__doc__) 套利沒有鑑別力是已知且誠實登記的缺口，"
                          "若此斷言開始失敗代表判準行為已變化，請回頭核對本測試是否仍對應"
                          "誠實劃界的敘述")


class TestObservationColumnsAreDisplayOnly(unittest.TestCase):
    """ADR-XPLAT-013 Phase2 (c)（D-4）：觀測欄只印不擋（`guard_line_composition()`）。"""

    def test_composition_reports_plausible_numbers_for_this_file(self) -> None:
        comp = guard_line_composition()
        self.assertIn(_HERE.name, comp)
        test_count, assert_count = comp[_HERE.name]
        self.assertGreater(test_count, 0, "本檔明明有大量 test 方法，卻算出 0")
        self.assertGreater(assert_count, 0, "本檔明明有大量斷言，卻算出 0")

    def test_print_guard_lines_includes_the_observation_line(self) -> None:
        """(c) 的輸出必須真的印得出來（同 ARCH-02 的既有紀律：宣稱的東西要真的跑得動）。"""
        import io  # noqa: PLC0415
        from contextlib import redirect_stdout  # noqa: PLC0415

        buf = io.StringIO()
        with redirect_stdout(buf):
            _print_guard_lines()
        self.assertIn("[觀測欄][D-4]", buf.getvalue())

    def test_printed_prefix_len_matches_the_value_the_lock_demands_on_clean_head(self) -> None:
        """OI-20261208-026：乾淨 HEAD 上印值必須等於釘住值；新列已貼／未貼各算對一次。"""
        total = sum(_FROZEN_GUARD_LINES.values())
        self.assertEqual(
            repin_prefix_len_after_append(_GUARD_LINES_REPIN_LOG, total, total, False),
            _REPIN_LOG_FROZEN_PREFIX_LEN, "乾淨 HEAD：印值必須等於釘住值，不得多算一列")
        log = (("Ra", 0, 10, 10, "x"), ("Rb", 10, 15, 5, "x"))
        self.assertEqual(repin_prefix_len_after_append(log, 15, 20, False), 3, "新列未貼")
        self.assertEqual(repin_prefix_len_after_append(log, 10, 15, True), 2, "新列已貼")
        self.assertEqual(repin_prefix_len_after_append(log, 15, 15, True), 3, "淨額 0 有漂移")
        self.assertEqual(repin_prefix_len_after_append(log, 15, 15, False), 2, "無需重釘")

    def test_the_observation_line_does_not_gate_anything(self) -> None:
        """反 vacuity：`guard_line_composition()` 只能被 `_print_guard_lines()` 消費——
        任何一支 `*_problems()` 判準函式的原始碼裡都不得出現這個名字，否則「只印不擋」
        就只是文件宣稱，不是結構事實（D-4 裁決：不換分母、不全量落地，只加觀測欄）。
        """
        text = _HERE.read_text(encoding="utf-8")
        tree = ast.parse(text)
        offenders = [
            node.name for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name.endswith("_problems")
            and "guard_line_composition" in (ast.get_source_segment(text, node) or "")
        ]
        self.assertEqual(offenders, [],
                          f"這些判準函式引用了觀測欄：{offenders} ⇒ (c) 不再是「只印不擋」")




class TestRepinCommandIsReal(unittest.TestCase):
    """R78 ARCH-02：棘輪紅燈訊息裡具名的重釘指令必須真的跑得動。

    WHY 這一類存在：一道「紅了卻沒有出路」的棘輪，實務上等同一道會被關掉的棘輪。
    R77 的紅燈訊息教人跑一個不存在的旗標，操作者拿到 rc=2 之後唯一的路是逐列手改整張
    凍結表——而那樣改的人不會順手算淨額（ARCH-01 的成因）。
    """

    def test_every_flag_this_file_tells_you_to_run_is_dispatched(self) -> None:
        """雙向綁定：訊息教的旗標必須被分派，分派的旗標必須有人教。"""
        text = _HERE.read_text(encoding="utf-8")
        problems = self_invocation_flag_problems(text, _DISPATCHED_FLAGS)
        self.assertEqual(problems, [], "本檔的自呼叫指令與 __main__ 不符：\n  "
                         + "\n  ".join(problems))

    def test_the_flag_scanner_is_not_vacuous(self) -> None:
        """自錨：抽取器至少要在本檔真的抓到一個自呼叫旗標，否則上一支對任何內容恆綠。"""
        found = set(_SELF_INVOCATION_RE.findall(_HERE.read_text(encoding="utf-8")))
        self.assertTrue(found, "本檔找不到任何「指名自己 ＋ 旗標」的行 ⇒ 抽取器已空轉")
        self.assertTrue(found & _DISPATCHED_FLAGS)

    def test_a_dead_command_in_a_red_message_is_red(self) -> None:
        """注入＝修前實況：訊息教一個沒被分派的旗標 ⇒ `[死指令]` 必紅。

        🔴 合成字串刻意**接起來**而不是寫成一個字面：本判準的掃描面就是本檔全文，
        寫成完整字面會讓上面那支活體測試在本檔裡抓到這個假旗標而紅（自我違規）。
        """
        text = "重釘：python tools/tests/" + _HERE.name + " --no-such-flag"
        problems = self_invocation_flag_problems(text, _DISPATCHED_FLAGS)
        self.assertTrue(any("[死指令]" in p for p in problems), problems)
        self.assertTrue(any("--no-such-flag" in p for p in problems), problems)

    def test_an_undocumented_dispatched_flag_is_red(self) -> None:
        """注入②：分派了卻沒人教 ⇒ `[孤兒旗標]` 必紅（同一個病的另一面）。"""
        problems = self_invocation_flag_problems("", {"--print-guard-lines"})
        self.assertTrue(any("[孤兒旗標]" in p for p in problems), problems)

    def test_another_tools_flag_is_not_this_locks_business(self) -> None:
        """對照組：別的工具的旗標不歸本判準管（誤報的鎖最後一定被整道關掉）。"""
        problems = self_invocation_flag_problems(
            "現查：python tools/check_script_parity.py --print-collapse", _DISPATCHED_FLAGS)
        self.assertFalse(
            [p for p in problems if "[死指令]" in p],
            f"別的工具的旗標被誤判成本檔的死指令：{problems}")

    def test_the_repin_command_emits_a_pastable_table(self) -> None:
        """端到端真跑：rc 必須是 0，且輸出的 dict 字面必須 `ast.literal_eval` 得回來。

        🔴 不用 mock：ARCH-02 的病灶就是「訊息宣稱的東西沒人真的跑過」，用 mock 驗證
        等於再犯一次。子行程刻意帶 `PYTHONUTF8=1`——本檔的消費者含 console codepage 950
        的 Windows 排程環境，那裡預設編碼會把輸出讀成亂碼（本 repo 已為此付過學費）。
        """
        import os  # noqa: PLC0415
        import subprocess  # noqa: PLC0415

        env = {**os.environ, "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [sys.executable, str(_HERE), "--print-guard-lines"],
            capture_output=True, text=True, encoding="utf-8", env=env, check=False)
        self.assertEqual(
            proc.returncode, 0,
            f"重釘指令實跑失敗（rc={proc.returncode}）：{proc.stderr[-800:]}")
        body = proc.stdout
        self.assertRegex(body.splitlines()[0], r"^# 淨額 \d+→\d+ \([+-]\d+\)$")
        self.assertIn("_GUARD_LINES_REPIN_LOG 新列：", body)
        start = body.index("{")
        end = body.index("\n}") + 2
        table = ast.literal_eval(body[start:end])
        self.assertEqual(
            table, guard_lines_in_worktree(),
            "印出來的表與現況不符 ⇒ 貼回去也還是錯的")


#: 🔴 R82／Q2-06：根 CLAUDE.md 不得**逐字複寫** LOC 分級表。這個形態在本 repo 已判過兩次
#: （R77 的 ruff 規則集複本、R73 的 `Find-GitBash` 路徑常數），兩次的成因都一樣：同一份知識
#: 住兩個家，而只有一個家會被人改。判準刻意只認「tier 名 ＋ 比較號 ＋ 數字」這個複寫形態，
#: 不認 tier 名本身（`infra/adapters/` 這種目錄名滿篇都是，判它就是整片假紅）。
_LOC_TIER_COPY_RE = re.compile(
    r"(?:data|plugin_entry|strategy|adapter|contract|service|絕對紅線)\s*(?:≤|<=)\s*\d+")
_LOC_BUDGET_SSOT_REL = "AutoClaude/tools/check_loc_budget.py"


def _loc_tier_ssot() -> tuple[dict, int]:
    """自 SSOT 檔讀 `LOC_TIERS`／`ABSOLUTE_LIMIT`（AST，不執行那支檔）。"""
    tree = ast.parse((_REPO / _LOC_BUDGET_SSOT_REL).read_text(encoding="utf-8"))
    tiers, limit = {}, 0
    for node in tree.body:
        target = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target = node.target.id
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(
                node.targets[0], ast.Name):
            target = node.targets[0].id
        if target == "LOC_TIERS" and node.value is not None:
            tiers = ast.literal_eval(node.value)
        elif target == "ABSOLUTE_LIMIT" and node.value is not None:
            limit = ast.literal_eval(node.value)
    return tiers, limit


class TestLocTierTableHasOnlyOneHome(unittest.TestCase):
    """LOC 分級表在根 CLAUDE.md 只准是**指標**，不准是複本（R82／Q2-06）。"""

    def test_the_ssot_really_defines_the_table(self) -> None:
        """反 vacuity：判準掃的東西必須真的存在，否則它只是一條恆綠的正則。"""
        tiers, limit = _loc_tier_ssot()
        self.assertGreaterEqual(len(tiers), 5, "SSOT 讀不到分級表 ⇒ 本鎖失去比較對象")
        self.assertGreater(limit, 0, "SSOT 讀不到絕對紅線")
        for name, spec in tiers.items():
            with self.subTest(tier=name):
                self.assertIsInstance(spec.get("budget"), int)

    def test_the_root_claude_md_points_at_the_ssot_instead_of_restating_it(self) -> None:
        text = (_REPO / "CLAUDE.md").read_text(encoding="utf-8")
        hits = _LOC_TIER_COPY_RE.findall(text)
        self.assertEqual(hits, [], "根 CLAUDE.md 又把 LOC 分級表逐字複寫了一份"
                                   f"（命中 {hits}）⇒ 同一份知識兩個家，"
                                   f"唯一真相源是 {_LOC_BUDGET_SSOT_REL}")
        # 光是「沒有複本」還不夠：整段被刪掉時上面那條也會綠。指標必須真的在。
        self.assertIn(_LOC_BUDGET_SSOT_REL, text,
                      "複本刪了、指標也沒留 ⇒ 讀者連去哪裡查都不知道")


#: 🔴 R82／Q2-04：重釘稽核列**是索引不是報告**。缺陷本體：這張 log 住在它自己在量的那支
#: 檔裡，而每一輪至少要 append 一列 ⇒ 量測器每輪把自己量的數字推高（現查：
#: `_GUARD_LINES_REPIN_LOG` 的 AST 起訖行）。**本鎖不改寫任何既有列**——那張表由
#: `_REPIN_LOG_FROZEN_PREFIX_LEN` 的
#: append-only 指紋守著，改寫歷史正是它存在的理由；本鎖只約束**新列**，讓成長從這裡停住。
#: 上限沿用本 repo 既有的同型判例（缺陷帳本「列是索引不是報告」＝700 bytes，詳情進具名
#: 證據檔），不另發明一個數字；逐檔清單與必要性辯護的家仍是 `CrossPlatform_R*_*.md`。
_REPIN_REASON_CAP_SINCE = 82
_REPIN_REASON_MAX_CHARS = 700


class TestRepinReasonStaysAnIndexNotAReport(unittest.TestCase):
    """新的重釘列不得再夾帶整段敘事（R82／Q2-04 的**可做的那一半**）。"""

    def _new_rows(self) -> list[tuple]:
        return [r for r in _GUARD_LINES_REPIN_LOG
                if int(str(r[0]).lstrip("Rr") or 0) >= _REPIN_REASON_CAP_SINCE]

    def test_new_rows_are_bounded_and_point_at_the_findings_doc(self) -> None:
        for row in self._new_rows():
            with self.subTest(round=row[0]):
                reason = str(row[4])
                self.assertLessEqual(
                    len(reason), _REPIN_REASON_MAX_CHARS,
                    f"R{row[0]} 的重釘理由 {len(reason)} 字元 > "
                    f"{_REPIN_REASON_MAX_CHARS} ⇒ 量測器又在推高自己量的數字；"
                    "逐檔清單與必要性辯護請落在 CrossPlatform_R*_Scan_Findings.md")
                self.assertRegex(reason, _PER_FILE_LIST_RE,
                                 "縮短了但沒有指向逐檔清單的家 ⇒ 資訊真的掉了，"
                                 "那不是減法是刪證據")

    def test_the_cap_only_binds_forward_and_grandfathers_the_frozen_prefix(self) -> None:
        """反 vacuity 的另一半：舊列**刻意**不受本鎖約束，且那不是漏看。

        既有列全部落在 append-only 指紋的凍結前綴內，改寫其中任何一列會先撞那道更根本的
        鎖。本測試把「舊列超標是已知且被接受的」釘成事實——否則下一個人會以為本鎖恆綠。
        """
        old = [r for r in _GUARD_LINES_REPIN_LOG
               if int(str(r[0]).lstrip("Rr") or 0) < _REPIN_REASON_CAP_SINCE]
        self.assertTrue(old, "凍結前綴空了 ⇒ 有人改寫了歷史")
        self.assertTrue(any(len(str(r[4])) > _REPIN_REASON_MAX_CHARS for r in old),
                        "舊列全都在上限之內 ⇒ 本鎖的立案前提（敘事把量測器撐大）已不成立，"
                        "該重新談這條規則而不是留著一條沒有分母的鎖")
        self.assertLessEqual(_REPIN_REASON_CAP_SINCE, 82,
                             "生效輪次被往後推 ⇒ 等於把已經該受約束的列放出去")


class TestGuardBucketRatchet(unittest.TestCase):
    """**分桶棘輪**——總量棘輪之外**額外加嚴**的第二道判準（`DEF-200-103`）。

    立案：上一輪 Architect 的架構判讀是「單一總量棘輪讓最便宜的那一桶（守散文）永遠贏」，
    因為「加一支守散文的鎖」與「加一支守生產碼的鎖」在單一總量下付**一樣**的代價。
    本族讓兩者付不同的代價：守真程式碼那幾桶可以長，守散文／守自己那兩桶只准往下。

    🔴 **本族不取代、不放寬總量棘輪**（掌舵者裁決）：`TestGuardLayerRatchet` 那一族與
    淨額 ≤ 0 的到期義務一字未動 ⇒ 通過條件是兩道**同時**成立，淨效果只能更嚴。

    🔴 判準／常數／桶定義**都不住本檔**，住 `tools/lib/guard_bucket_policy.py`。兩個理由：
    ① probe 與棘輪必須讀同一份桶定義，否則「印的比例」與「判的比例」是兩個數；
    ② `tools/tests/*.py` 就是被量的那個面，判準寫在這裡會讓本機制每長一行就把自己要管的
       分子做大一行。本檔只留消費端（同 `test_schedule_capability_parity._SCAN_FLOOR`
       取消第二個家的既有體例）。
    """

    @staticmethod
    def _policy():
        sys.path.insert(0, str(_REPO / "tools" / "lib"))
        import guard_bucket_policy
        return guard_bucket_policy

    def test_transient_modules_of_parallel_tests_are_not_read(self) -> None:
        """平行測試的暫存模組（`_zzz_*`）列得到、讀的時候可能剛被刪：偶發變紅的成因。"""
        gbp = self._policy()
        with tempfile.TemporaryDirectory(prefix="bucket_") as tmp:
            tests = Path(tmp, gbp.GUARD_SURFACE_REL)
            tests.mkdir(parents=True)
            for name in ("test_a.py", "_zzz_b.py"):
                (tests / name).write_text("", encoding="utf-8")
            self.assertEqual([p.name for p in gbp.guard_surface_files(Path(tmp))], ["test_a.py"])

    def test_shrink_only_buckets_did_not_grow(self) -> None:
        """守散文／守自己兩桶只准往下（主牙）。"""
        gbp = self._policy()
        problems = gbp.bucket_ratchet_problems(gbp.measure_shrink_only(_REPO))
        self.assertEqual(problems, [], "分桶棘輪：\n" + "\n".join(problems))

    def test_the_ratchet_actually_bites_when_a_prose_bucket_grows(self) -> None:
        """注入自證：合成一筆散文桶成長必須轉紅（否則本鎖是恆真的裝飾）。"""
        gbp = self._policy()
        base = dict(gbp._FROZEN_SHRINK_ONLY_BUCKET_LINES)
        grown = {b: n + 1 for b, n in base.items()}
        self.assertTrue(gbp.bucket_ratchet_problems(grown, frozen=base),
                        "散文桶 +1 竟未轉紅 ⇒ 判準沒有鑑別力")
        self.assertEqual(gbp.bucket_ratchet_problems(base, frozen=base), [],
                         "實測等於基準竟轉紅 ⇒ 判準會製造假紅")
        # 缺席那一向：拿掉一列不得靜默通過（少一列＝那一桶不受判準）。
        short = {b: n for b, n in base.items() if b != gbp.SHRINK_ONLY_BUCKETS[0]}
        self.assertTrue(gbp.bucket_ratchet_problems(short, frozen=short),
                        "凍結表少一個 shrink-only 桶竟通過 ⇒ 桶可被靜默拿掉")

    def test_the_classifier_discriminates_prose_growth_from_code_growth(self) -> None:
        """端到端注入 ＋ **對照組**：真的長一支「只守散文」的鎖必須紅，「只守生產碼」必須綠。

        WHY 上一向不夠：那一向注入的是**字典**，只證明比較運算會動；本向注入的是**檔案**，
        證明分類器真的把兩種成長分開——沒有對照組的注入自證只能說明「會紅」，不能說明
        「不該紅的時候不紅」，而後者才是這道鎖能不能活過一輪的條件。
        """
        from _temp_scope import tempfile
        gbp = self._policy()
        stub = ('class T:\n    """守 {ref} 的合成鎖。"""\n'
                + "".join(f"    # {{ref}} 第 {i} 條\n" for i in range(40)))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "tools" / "tests").mkdir(parents=True)
            base = gbp.measure_shrink_only(root)
            for ref, expect_red in (("docs/06_quality/x.md", True),
                                    ("AutoClaude/autoclaude/core/kernel.py", False)):
                target = root / "tools" / "tests" / "test_injected.py"
                target.write_text(stub.format(ref=ref), encoding="utf-8")
                got = gbp.bucket_ratchet_problems(gbp.measure_shrink_only(root), frozen=base)
                self.assertEqual(bool(got), expect_red,
                                 f"注入只守 `{ref}` 的鎖：預期{'紅' if expect_red else '綠'}"
                                 f"，實得 {got or '綠'} ⇒ 分類器沒有鑑別力")
                target.unlink()

    def test_growth_allowed_buckets_are_the_code_guarding_ones(self) -> None:
        """方向鎖：允許成長的桶必須是**守真程式碼**那幾桶，且與 shrink-only 集合互斥。

        沒有這一向，把 `prose` 搬進允許成長那一組就能讓紅變綠，而那與「為了讓紅變綠而改成
        不比較」只有一線之隔（上一輪四方複審已對同型動作下過判決）。
        """
        gbp = self._policy()
        self.assertEqual(gbp.GROWTH_ALLOWED_BUCKETS,
                         frozenset({"production", "root_infra", "sdd"}))
        self.assertFalse(gbp.GROWTH_ALLOWED_BUCKETS & set(gbp.SHRINK_ONLY_BUCKETS))
        self.assertIn("prose", gbp.SHRINK_ONLY_BUCKETS)
        self.assertIn("guard_self", gbp.SHRINK_ONLY_BUCKETS)
        # 後設向：登記了卻抓不到的樹前綴＝該族被靜默排除在分母外（本輪實測發生過）。
        self.assertEqual(gbp.dead_tree_prefixes(), [],
                         "BUCKET_TREES 有樹前綴永遠抓不到 ⇒ 那一族不在任何桶的分母裡，"
                         "而掃描器照跑照回數字，失明是靜默的")

    def test_the_probe_default_grain_equals_the_ratchet_basis(self) -> None:
        """probe 印的粒度必須等於棘輪判的粒度——否則兩邊講的是兩件事。
        史料搬至 CrossPlatform_R190_FixRound_Evidence.md〈九-F〉§46。"""
        gbp = self._policy()
        src = (_REPO / "tools" / "probe" / "guard_layer_bucket_census.py").read_text(
            encoding="utf-8")
        grain, estimator = gbp.GUARD_BUCKET_RATCHET_BASIS
        self.assertIn(f'choices=("chunk", "file"), default="{grain}"', src,
                      f"probe 的 --grain 預設值必須是 {grain}（棘輪判的粒度）")
        self.assertIn(estimator, ("exclusive", "firstmatch", "dominant", "any"))


if __name__ == "__main__":  # pragma: no cover
    # R78：`--print-guard-lines` 的輸出含中文（淨額註解行與稽核列草稿），而
    # `test_subprocess_encoding_hygiene` 判準四要求「被當成 Python child 起的檔必須自帶
    # UTF-8 stdio 保護」——否則非 CJK locale 逃脫成 \uXXXX、非 UTF-8 locale 給亂碼、
    # stdout 更是 errors='strict' 直接崩潰。
    # 🔴 刻意放在 `__main__` 內而非模組層：本檔被當測試模組 import 時**不付**
    # `_stdio_utf8` 的副作用代價（同檔既有註解已載明那個代價是刻意迴避的），
    # 只有真的被當 child 起來印東西時才需要它。也刻意**不用**就地 reconfigure ——
    # 那會讓 `_FROZEN_STDIO_FORCE_TREES['tools']` 這個「複本數只准變少」的棘輪 +1，
    # 而這裡明明有唯一實作可用。
    import _stdio_utf8  # noqa: F401
    _flags = [a for a in sys.argv[1:] if a.startswith("--")]
    if "--print-guard-lines" in _flags:
        _print_guard_lines()
    else:
        unittest.main(verbosity=2)
