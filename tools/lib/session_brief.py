"""SessionStart 真實數字簡報（R158／P6；Q2「模型不查真實數據」的機制面）。 round-label-ok

WHY：`context_budget_guard.py` 檔頭原話——「根層 `context_budget_guard.py` 在
SessionStart 只做 `arm_sentinel` 與 handback 宣告，不量測、不出聲」——新開的 session
在第一次工具呼叫之前，模型手上完全沒有真實水位數字，只能靠自己想到要跑
`--check`／`--pace`（R158 主控裁決書〈P6〉節）。本檔把「組出這一行簡報」的邏輯抽出 round-label-ok
來，讓 guard 本體（special-tier raw-line 棘輪，R158 動工前 1087/1089，headroom 僅 round-label-ok
2 行）只留 import 與一次呼叫，不吃掉它僅剩的 headroom；搬出的史料見
scratchpad/r158/moved_lore_r158_p6.md，收尾窗口落證據檔。

相依由呼叫端注入（比照 `tools/lib/harness_feed.py` 慣例）：本檔不 import
`context_budget_guard`，避免循環相依，也避免這裡長出第二份「怎麼掃逐字稿／怎麼判
window」的邏輯。純 stdlib；任何一路量不到／組不出來都 fail-open 成一句人看得懂的
話，不得反過來讓 SessionStart 崩潰或整條 emit 消失。

ctx5 輪兩個缺口（掌舵者五問 Q1／Q4 的機制面補強）：
  G1. `context_line()` 此前拿到 `read_context_feed()` 的 `feed["reason"]`（例如
      「無 feed（statusLine 未設定或本 session 尚無 assistant 訊息）」）後靜默丟棄；
      且簡報從未告訴模型「這台機器的 statusLine 有沒有安裝」——Windows 上從未安裝，
      模型在 session 內完全不知道、也不知道要跑什麼安裝。`statusline_line()` 補上
      安裝狀態那一句（重用 `tools/install_statusline.py::status()`，不重寫判準）；
      `_harness_reason_note()` 把 `feed["reason"]` 非空時的那句接進 context 行（比照
      `tools/lib/harness_feed.py::check_lines()` 的既有措辭）。
  G2. 額度量不到時（判決 `deg=unmeasured`）追加固定文案，講清楚「不是量測值、PreToolUse 會
      自動補量、零 token」。
  QVD C10（WP-QV）：`quota_line()` 不再自行 `decide()`——只呈現注入的**判決**
      （`quota_ruling.brief_line`；判決取數住 `sessionctl/ruling_io.cached`，經
      `session_brief_oi.ruling_of` 注入，本檔不 import sessionctl）。DEF-200-432 的 active
      model 照舊由 `_active_model()` 解出後交判決（模型分軌週軸進第 2 列）。

DEF-200-411：`statusline_line()` 的安裝提示改給**可直接貼上的絕對路徑指令**
（`_install_command()`）。舊提示是裸 `python tools/…`，依賴 cwd 與 PATH 上排前面的
python（Windows 的實況是 pyenv），而這句話要經 `additionalContext` 轉述給模型、
再由模型轉給人。
DEF-200-231①：`schtasks_trigger()`（手動排程路徑的觸發時刻只取實測 reset）與
`sdd_fsm_line()`（`--check` 末行的 SDD FSM 現況）也住這裡——`session_resume_planner.py`
的 `guardrail_cli` tier LOC 餘裕只有個位數；兩者皆循「呼叫端注入」慣例，不 import
quota_gate／SDD runtime。

回歸鎖：`tools/tests/test_session_brief.py`（額度×context 四象限＋G1 statusLine 三格＋
feed reason 一格＋G2 stale-cache 兩格＋DEF-200-432 active_model 各格＋可貼安裝指令三格＋
SDD FSM 行八格＋SA-01 查證指令安全形態三格＋SA-02 人看得到的 statusLine 一句三格）；接線面：
`tools/tests/test_context_budget_guard.py::HandbackSessionStartAnnounceTest`、
`::SessionStartTellsTheHumanTest`（SA-02 端到端：真 hook 的 stdout 多一個頂層 `systemMessage`）、
`tools/tests/test_wake_chain_halt_r278.py` 的
`RegisterSchtasksTimeIsObservedNotGuessedTest`（`schtasks_trigger`）與
`CheckPrintsTheSddFsmLineTest`（`sdd_fsm_line`）。

唯讀退路與單一導出：`verify_hint()` 尾端附「現查指令跑不起來時改用 Read 讀 feed 檔與額度快取」
（路徑由 `_read_targets()` 從既有 SSOT 解出；其後一句說明權限詢問是 harness 權限層、不是 hook
阻斷——Read 目標在 cwd 外、planner 現查也常要核准）；`rc2_clarify()` 的收斂型工具清單句只呼叫
`quota_messages.convergent_tools_clause()`；`AUTOSDD_UNATTENDED` 有設時簡報追加治理檔唯讀一句。
回歸鎖：`test_session_brief.py` 的 `ConvergentToolsClauseSingleHomeTest`／`ReadFallbackHintTest`。

自我精進開場偵測（掌舵者問題 3「該如何自動啟動」；PRD AC-SI-03-1）：`si_status_line()` 在簡報尾端
代跑 `si status`（唯讀、0.5 秒內）——只偵測、只出聲，不開運轉、不寫檔，也不新增 hook 條目、排程或
常駐行程；任何例外收成「量不到」。回歸鎖：`test_session_brief.py` 的 `SiStatusLineTest`。
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

try:
    import harness_feed  # type: ignore[import-not-found]  # 同目錄：check_lines() 既有措辭來源
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就不附註，不擋簡報
    harness_feed = None  # type: ignore[assignment]

try:
    import model_roles  # type: ignore[import-not-found]  # 同目錄 SSOT：三角色解析＋人話行
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就不印角色行，不擋簡報
    model_roles = None  # type: ignore[assignment]

try:
    import platform_utils  # type: ignore[import-not-found]  # 同目錄 SSOT：is_windows()
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就回 POSIX 版澄清句
    platform_utils = None  # type: ignore[assignment]

try:
    import quota_messages  # type: ignore[import-not-found]  # 同目錄 SSOT：收斂型工具清單句
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就省略清單句，不在這裡抄一份
    quota_messages = None  # type: ignore[assignment]

try:
    import quota_ruling  # type: ignore[import-not-found]  # 同目錄 SSOT：判決行呈現（QVD C10）
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就照實說取不到
    quota_ruling = None  # type: ignore[assignment]

try:
    import unattended_authz  # type: ignore[import-not-found]  # 同目錄 SSOT：UNATTENDED_ENV
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不可達就不加無人值守那句
    unattended_authz = None  # type: ignore[assignment]

try:
    import session_brief_oi  # type: ignore[import-not-found]  # 同目錄：OIR 人工清單＋舊窗出聲
except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
    session_brief_oi = None  # type: ignore[assignment]

#: 查證指令，人／模型都看得到的兩條「現查」出口（根 CLAUDE.md〈現查指令速查表〉）。
_CHECK_PACE = ("context 現查 `python tools/session_resume_planner.py --check`；"
               "額度現查 `python tools/session_resume_planner.py --pace`。")
#: SA-01：兩條的輸出都很短，新視窗首個工具呼叫卻常寫 `… | head -40; echo "rc=$?"`，被鐵律六守衛
#: （判準④，判斷正確）擋下——缺的是行動點，所以簡報一併教安全形態。Windows 版對應 `cd` 開場與管線
#: 後讀 `$LASTEXITCODE`（`lint_powershell_command.py` 擋同形態），見 `verify_hint()`。
#: DEF-200-476：repo 權限白名單（.claude/settings.json permissions.allow）認的是下面這兩條的字面；
#: 模型改寫成絕對路徑或 `& '…'` 形式就會再跳權限詢問。兩個平台版共用同一句。
_LITERAL_NOTE = ("這兩條照字面執行（相對路徑、cwd 已是 repo 根；不要改寫成絕對路徑或 & '…' 形式"
                 "——權限白名單認的是這個字面）；")
_VERIFY_HINT = ("查證指令（輸出很短，直接跑；要 rc 先導檔再讀，"
                "別在 `| head`／`| tail` 之後讀 rc）：" + _LITERAL_NOTE + _CHECK_PACE)
_VERIFY_HINT_WINDOWS = (
    "查證指令（輸出很短，直接跑；不要用 `cd` 開場（要換目錄就用 `Push-Location …; …; "
    "Pop-Location` 同呼叫成對）；要 rc 先存變數或導檔，別在管線之後讀 `$LASTEXITCODE`）："
    + _LITERAL_NOTE + _CHECK_PACE)

#: halt 帶反覆出現的 rc=2 紅字容易被誤讀成「全部工具被擋」（refute_q1q2.md §0 實測）；
#: 這句話固定跟簡報一起送出，讓模型從第一時間就有正確的心智模型。三段組成：扇出暫停半句
#: （這裡）＋收斂型工具清單句（`quota_messages.convergent_tools_clause()`，單一導出，本檔不抄）
#: ＋平台尾句（POSIX 一個、Windows 一個）。寫壞的那一次呼叫被攔下不等於工具被停用，尾句講清楚。
#: SD-195-01：主語限定為額度／水位守衛——Windows 的 Bash 阻斷與 lint 阻斷同為 rc=2，泛稱
#: 「hook 的 rc=2 只代表扇出暫停」會與同段的 Windows 尾句牴觸。
_RC2_PAUSE = ("額度／水位守衛（context_budget_guard）的 rc=2 紅字只代表扇出型工具（Task／Agent／"
              "Workflow／WebFetch／WebSearch）暫停；")
_RC2_TAIL = ("（寫壞的那一次 Bash 呼叫會被攔下、不執行，stderr 附一行解法，照改重跑即可；"
             "Bash 本身仍可用。）")

#: DEF-200-412：Windows 上 Bash 工具由 `block_bash_on_windows.py`（鐵律一）整支 exit 2。新視窗
#: 的模型若先被「Bash 沒事」安撫、下一步撞牆後又把「Bash 被擋」誤讀成「寫檔被擋」（掌舵者 Q1
#: 原話：「才開新視窗，就說他被擋不能寫檔案用工具了」）。所以 Windows 版列 PowerShell，並明列
#: 照常可用的工具；句中不引述症狀字面（引述即預示，DEF-200-476）。SD-195-03：這兩件事原本住在
#: 簡報最尾端（撰寫時真機實測：1727 字元中的第 1601 字起）、首次工具呼叫前易被略過 ⇒ 前移到
#: 簡報第一句（`windows_lead()`），本尾句只留 lint 這一件。
_RC2_TAIL_WINDOWS = (
    "（Windows：壞寫法的 PowerShell 指令會被 lint 擋下、訊息附出口，照改重跑即可；"
    "Bash 的停用與照常可用的工具見本簡報開頭）"
)


def _windows(windows: bool | None) -> bool:
    """平台判準的單一入口：`None` 時以同目錄 SSOT `platform_utils.is_windows()` 現查——本檔
    不得自己寫 `os.name`／`sys.platform` 分支（根 CLAUDE.md〈Windows 側單一載具原則〉鐵律三）。
    import 失敗時一律 fail-open 回 POSIX（`False`），理由同 `harness_feed`：hook 行程不保證
    `tools/lib` 以外的模組在 sys.path 上，簡報失敗不得反過來擋 SessionStart。"""
    if windows is None:
        try:
            return bool(platform_utils.is_windows())
        except Exception:  # noqa: BLE001 — 見上：fail-open 回 POSIX 版
            return False
    return windows


def rc2_clarify(windows: bool | None = None) -> str:
    """rc=2 誤讀澄清句，平台感知版（DEF-200-412）；平台判準見 `_windows()`。清單句只呼叫
    `quota_messages.convergent_tools_clause()`；該模組不可達時省略清單句（不在這裡抄第二份）。"""
    win = _windows(windows)
    try:
        clause = quota_messages.convergent_tools_clause(win) + "。"
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        clause = ""
    return _RC2_PAUSE + clause + (_RC2_TAIL_WINDOWS if win else _RC2_TAIL)


def windows_lead(windows: bool | None = None) -> str:
    """簡報**第一句**（僅 Windows；SD-195-03）：Bash 工具由鐵律一 hook 停用、跑指令改用
    PowerShell、哪些工具照常可用。清單句只呼叫 `quota_messages.convergent_tools_clause()`
    （單一導出，本檔不抄）；該模組不可達時只省略清單句。POSIX 回空字串；平台判準見 `_windows()`。"""
    if not _windows(windows):
        return ""
    try:
        listing = "；" + quota_messages.convergent_tools_clause(True)
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        listing = ""
    return f"（Windows：Bash 工具由鐵律一 hook 停用，跑指令用 PowerShell 工具{listing}。）"


#: 唯讀退路：兩條現查指令因權限詢問或分類器暫時不可用而跑不起來時，真實數據仍能用 Read 唯讀取得
#: ——沒有這句模型就同時「被擋」又「查不了」；條件句不預寫「寫檔被拒」劇本（DEF-200-476）。目標路徑由
#: `_read_targets()` 從既有 SSOT 解出；解不出時退回不帶路徑的措辭（`verify_hint()` 的缺省）。
#: ARCH-195-08：末句講分類器拒絕的**射程**（只針對那一個路徑；`.claude/**` 是官方文件列的受保護
#: 路徑，allow 規則不能預先放行）並給出路（成品落 scratchpad 交人落地）；措辭不引述症狀字面。
_READ_FALLBACK = (
    "若上面兩條現查指令因權限詢問或分類器暫時不可用而跑不起來，真實數據仍可用 **Read** 工具"
    "唯讀取得：context 水位讀 {feed}（statusLine 寫的 JSON；`context_window.used_percentage`"
    "／`current_usage`／`context_window_size`），額度讀 {quota}（`axes[]` 的 `kind`／`pct`／"
    "`severity`）；不要憑簡報猜；沒看到阻斷訊息就不要說被擋（看到了就如實引原文）。這兩條指令"
    "與兩個 Read 路徑已列在 repo 權限白名單（.claude/settings.json permissions.allow），"
    "照字面執行不應再跳詢問；若跳出權限詢問，那是 harness 權限層、不是 hook 阻斷，有人在就核准；"
    "headless 無人可核准時改走上面的 Read 退路。"
    "auto mode 分類器對某一次 Write／Edit 的拒絕只針對那一個路徑（典型＝`.claude/` 下的設定與 "
    "hook 檔，官方文件列為受保護路徑、allow 規則不能預先放行）；repo 其他檔照常可改，"
    "成品先落 scratchpad 交掌舵者落地。")


def verify_hint(windows: bool | None = None, *, feed: str | None = None,
                quota: str | None = None) -> str:
    """查證指令＋安全形態＋唯讀退路，平台感知版（SA-01；模式同 `rc2_clarify()`）。`feed`／
    `quota` 是已解出的 Read 目標（含反引號的字串，見 `_read_targets()`）；缺省＝不帶路徑。"""
    base = _VERIFY_HINT_WINDOWS if _windows(windows) else _VERIFY_HINT
    return base + _READ_FALLBACK.format(feed=feed or "本 session 的 statusLine feed 檔",
                                        quota=quota or "額度快取檔")


_NO_MEASURE = "本 session 尚無量測（新視窗，尚未有 assistant usage 記錄）"
_QUOTA_UNAVAILABLE = "額度快取不可用，現查 `python tools/session_resume_planner.py --pace`"

#: G2：額度量不到時固定追加的一句——退化政策值不是量測值，且 PreToolUse 會在第一次扇出型工具
#: 呼叫前自動補量一次（零 token），不必人介入。`stale-cache` 專屬說「陳舊快取」；其餘量不到
#: 的原因（無快取／壞檔／schema 不符／視窗已翻頁…）共用不帶原因的版本，判準是 band 而非 reason。
_DEGRADED_TAIL = (
    "不是量測值：第一次扇出型工具呼叫前 PreToolUse 會自動補量一次、零 token；"
    "要現在看：python tools/session_resume_planner.py --pace）"
)
_STALE_CACHE_NOTE = "（陳舊快取的退化政策值，" + _DEGRADED_TAIL
_UNMEASURED_NOTE = "（退化政策值，" + _DEGRADED_TAIL


def quota_line(snapshot_of: Callable[[], object] | None) -> str:
    """額度那一行（QVD C10）：判決行在前（`quota_ruling.brief_line`），同一份快照的逐軸讀數降為
    診斷段（`describe`；Stop 宣稱守衛 DEF-200-477 以它當錨點）。本檔不判讀：`snapshot_of()`＝呼叫端
    注入（`ruling_io.cached`，零網路）；取不到照實說。`deg=unmeasured` ⇒ 追加退化附註（G2）。"""
    try:  # 未注入（None）／取數或組判決拋例外 ⇒ 一律照實說取不到
        snap = snapshot_of()  # type: ignore[misc]
        r, diag = snap.ruling, "；讀數（診斷）：" + quota_ruling.quota_policy.describe(
            snap.decision)
    except Exception:  # noqa: BLE001 — 簡報失敗不得反過來擋 SessionStart
        r, diag = None, ""
    text = getattr(quota_ruling, "brief_line", lambda _r: _QUOTA_UNAVAILABLE)(r) + diag
    note = _STALE_CACHE_NOTE if "stale-cache" in diag else _UNMEASURED_NOTE
    return text + (note if getattr(r, "degraded", False) else "")


def _active_model(payload: dict, transcript: Path | None, guard: object) -> str | None:
    """DEF-200-432：簡報額度行的 active model；判準本體住 `harness_feed.start_model_of()`。
    `guard`（`context_budget_guard` 模組）缺席、`harness_feed` 不可達、任何例外一律 `None`
    ＝維持此前行為（見檔頭 fail-open 紀律）。"""
    if guard is None or harness_feed is None:
        return None
    try:
        return harness_feed.start_model_of(payload, transcript, guard)
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return None


def _harness_reason_note(feed: object) -> str:
    """G1：`feed["reason"]`（`read_context_feed()` 回的欄位）非空時，比照
    `tools/lib/harness_feed.py::check_lines()` 的既有措辭附一句——直接呼叫它，只把
    `data` 組成只會命中該分支的形狀（`harness_used`／`used` 固定給 `None`，避免順帶
    觸發它另外兩個與本行主題無關的分支：跨稿 diff、與「compact 後空窗」），不重寫
    第二份判準。`feed` 不是 dict 或沒有 `reason` 一律靜默回空字串（沒什麼好附的）。
    """
    if harness_feed is None or not isinstance(feed, dict):
        return ""
    reason = feed.get("reason")
    if not reason:
        return ""
    try:
        lines = harness_feed.check_lines(
            {"harness_reason": reason, "harness_used": None, "used": None})
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return ""
    return f"；{lines[0]}" if lines else ""


def context_line(
    transcript: Path | None,
    *,
    scan_transcript: Callable[[Path], tuple],
    resolve_window: Callable[..., tuple[int, str]],
    window_evidence: Callable[..., dict],
    read_context_feed: Callable[[str | None, object], dict],
) -> str:
    """context 那一行：新視窗給「尚無量測」，已有 usage 給 `used/window/百分比`。

    四個函式皆由呼叫端注入（guard 既有同名函式，本檔不重掃逐字稿的第二份邏輯）。
    任何一步失敗都收斂成 `_NO_MEASURE`——量不到就照實說，不猜。

    G1：`feed["reason"]` 非空時（例如 statusLine 未設定），附一句
    `_harness_reason_note()`，不再靜默丟棄這個欄位。
    """
    if transcript is None or not transcript.is_file():
        return _NO_MEASURE
    note = ""
    try:
        used, peak, model = scan_transcript(transcript)
        if used is None:
            return _NO_MEASURE
        sid = transcript.stem
        feed = read_context_feed(sid, model)
        note = _harness_reason_note(feed)
        window, source = resolve_window(peak, **window_evidence(model, session_id=sid, feed=feed))
    except Exception:  # noqa: BLE001 — 見上
        return _NO_MEASURE
    if window <= 0:
        return _NO_MEASURE
    return f"used={used:,} window={window:,}（{used / window:.1%}，{source}）{note}"


def _tools_on_path() -> None:
    """`tools/`（本檔的上一層）掛上 `sys.path`：`install_statusline`／`statusline_context_feed`
    不在 `tools/lib/`，延遲 import 前先掛（兩處共用）。"""
    tools_dir = str(Path(__file__).resolve().parent.parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)


def _default_check_statusline() -> dict:
    """`statusline_line()` 的預設 `check_status`：真的呼叫
    `tools/install_statusline.py::status()`（唯讀查現況、零網路，`home` 用它自己的
    預設值）。延遲到**呼叫當下**才 import：production（`context_budget_guard.py`
    沒有傳 `check_statusline`）走到這裡才第一次付 import 成本；測試一律注入替身，
    不會執行到這一行，維持本檔既有的「測試零 I/O」紀律。`tools/install_statusline.py`
    不在 `tools/lib/`（本檔所在目錄）上，故先確保其父目錄在 `sys.path` 上——同目錄的
    `_stdio_utf8`／`statusline_context_feed`／`_cli_flags` 三個同伴模組才解得到。
    """
    try:
        _tools_on_path()
        import install_statusline  # noqa: PLC0415 — 見上：刻意延遲到呼叫當下
    except Exception as exc:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        raise RuntimeError(f"install_statusline 模組不可達：{exc}") from exc
    return install_statusline.status()


#: DEF-200-411：`_install_command()` 組不出絕對路徑時的 fail-open 退路——裸指令（相對
#: 路徑、依賴 cwd 與 PATH）。外層文案（`statusline_line()`）已說「貼上即安裝；先預覽就
#: 在尾端加 --dry-run」（`--dry-run` 先預覽、去掉旗標才真的寫檔，見
#: `tools/install_statusline.py` 檔頭四模式），所以這裡**不得**自帶 `--dry-run` 或
#: 「預覽後去掉旗標」，否則同一句話自相矛盾。
_STATUSLINE_INSTALL_HINT = "python tools/install_statusline.py"


def _install_command(root: Path | None = None, windows: bool | None = None) -> str:
    """可直接貼上的安裝指令：絕對路徑＋本 checkout `.venv` 直譯器（無則
    `sys.executable`，與 `settings_snippet()` 同序），與 cwd、PATH 上的 python 無關
    （DEF-200-411 的兩個失敗面）。Windows 加 `& `（PowerShell 呼叫運算子：帶引號的首
    token 不加只會被當字串印出）並用**單引號**字串：雙引號內 `$`／反引號會被內插或跳脫、
    路徑被靜默改寫，單引號內全是字面（內嵌單引號寫成兩個，同 planner 的
    `_ps_single_quote`）。POSIX 維持雙引號。任何例外退回舊提示（fail-open）。`root`／
    `windows` 是測試注入縫，production 一律現查。"""
    try:
        base = root or Path(__file__).resolve().parents[2]
        win = platform_utils.is_windows() if windows is None else windows
        venv = platform_utils.venv_python_path(base / ".venv", win)
        py, script = (venv if venv.is_file() else Path(sys.executable),
                      base / "tools" / "install_statusline.py")
        if win:
            return "& " + " ".join(
                "'" + str(p).replace("'", "''") + "'" for p in (py, script))
        return f'"{py}" "{script}"'
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return _STATUSLINE_INSTALL_HINT


def _statusline_flags(report: dict) -> tuple[bool, bool]:
    """`(installed, matches_current_checkout)`；DEF-200-414：`matches` 鍵缺席時預設 `True`。
    給模型的 `statusline_line()` 與給人的 `statusline_system_message()` 共用這一個判準。"""
    return bool(report.get("installed")), bool(report.get("matches_current_checkout", True))


def statusline_line(check_status: Callable[[], dict] = _default_check_statusline) -> str:
    """G1：statusLine 安裝狀態那一行——重用 `tools/install_statusline.py::status()`
    既有的查現況邏輯，不重寫判準。`check_status` 由呼叫端／測試注入覆寫（預設值即
    真的呼叫該函式）；任何例外一律 fail-open 成「查不到」，不得讓 SessionStart 崩掉。

    DEF-200-414：`matches_current_checkout` 鍵缺席時預設 `True`（維持既有三格測試
    語意不變）；`installed` 為真但與本 checkout 不符時（repo 搬家／.venv 重建／被
    其他工具改寫都會這樣）另回第三種句子，不得誤報成「已安裝」。
    """
    try:
        installed, matches = _statusline_flags(check_status())
    except Exception as exc:  # noqa: BLE001 — 見上
        return f"statusLine：查不到（{exc}）"
    if not installed:
        return ("statusLine：未安裝（貼上即安裝；先預覽就在尾端加 --dry-run："
                f"{_install_command()}）")
    if not matches:
        return (
            "statusLine：已安裝但與本 checkout 不符"
            "（repo 搬家／.venv 重建／被改寫都會這樣；"
            f"重裝，貼上即可：{_install_command()}）"
        )
    return "statusLine：已安裝"


def statusline_system_message(
        payload: dict, check_status: Callable[[], dict] = _default_check_statusline) -> str | None:
    """SA-02／Q4：statusLine 沒裝好時給**人**看的一句（`systemMessage`）。簡報只進模型 context
    （`additionalContext`）、人看不到——Windows 11 沒有 `ctx NN% …` 那行時，人無從知道原因。
    未安裝、或已安裝但與本 checkout 不符 ⇒ 一句＋可貼安裝指令（同簡報的 `_install_command()`）；
    已裝好、查不到、`compact`（session 中途重注，人早看過）⇒ `None`——寧可少說，不每場吵。
    任何例外一律 `None`（fail-open：這句話壞了不得連累簡報本體）。"""
    try:
        if payload.get("source") == "compact":
            return None
        installed, matches = _statusline_flags(check_status())
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        installed = matches = True  # 查不到＝狀態列那句不說；停工短版照說
    note = None if installed and matches else (
        "ℹ️ 畫面最下方沒有 `ctx NN% …` 狀態列（statusLine 未安裝或與本 checkout 不符）。"
        f"貼上即安裝：{_install_command()}")
    return session_brief_oi.human(payload, note) if session_brief_oi else note


_FSM_STATE_RE = re.compile(
    r"^ {2}current_state:[ \t]*([\"']?)([A-Za-z0-9_]+)\1", re.MULTILINE)


def sdd_fsm_line(env: Mapping[str, str] | None = None,
                 repo_root: Path | None = None) -> str:
    """`--check` 末行：SDD router 的 FSM 現況，給模型在 Q1「說被擋」時一條可外驗的
    機器級證據。**只印原始 `current_state`、不判是否阻斷**——阻斷態清單的唯一真相源在
    SDD 側（`fsm_runtime`），這裡抄一份就是第二個家。純文字 regex 讀，不 import SDD
    runtime、不需 yaml。版本號驗證同 router（去前導 v、須 `\\d+\\.\\d+`，否則放行不路由，
    且不得拼進路徑——DEF-CLDREV-028）；狀態檔鍵同 `state_loader.project_from_env`
    （`SDD_PROJECT`，否則版本目錄的上一層資料夾名）。"""
    e = os.environ if env is None else env
    raw = str(e.get("SDD_ACTIVE_VERSION", "")).strip()
    if not raw:
        return "SDD FSM：休眠（SDD_ACTIVE_VERSION 未設）"
    ver = raw[1:] if raw[:1] in ("v", "V") else raw
    if not re.fullmatch(r"\d+\.\d+", ver):
        return (f"SDD FSM：SDD_ACTIVE_VERSION={raw!r} 格式非法（須形如 X.YY）"
                "⇒ router 放行、未套用守門")
    sdd = (repo_root or Path(__file__).resolve().parents[2]) / "AISDLC_SDD"
    path = (sdd / f"AISDLC_SDD_v{ver}" / "build" / "reports" / "fsm"
            / f"FSM-STATE-{e.get('SDD_PROJECT') or sdd.name}.yaml")
    try:
        body = path.read_text(encoding="utf-8")
        mtime = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except (OSError, ValueError):
        return f"SDD FSM：無狀態檔（SDD_ACTIVE_VERSION={raw}；預期 {path}）"
    stamp = mtime.isoformat(timespec="seconds")
    state = _FSM_STATE_RE.search(body)
    if state is None:
        return f"SDD FSM：狀態檔讀不出 current_state（{path}，mtime {stamp}）"
    return f"SDD FSM：current_state={state.group(2)}（狀態檔 {path}，mtime {stamp}）"


#: DEF-200-231①：`--at` 缺席又解不出實測 reset 時的拒絕語（與 `_arm_endurance` 同族）。
_NO_OBSERVED_RESET = (
    "❌ 未給 --at，額度快取也給不出可等的 reset 時刻（{why}）"
    "⇒ **拒絕退回「假設 5 小時」**。\n"
    "   reset 是滾動視窗，只能觀測、不能算：猜出來的時刻會讓排程醒在錯的時間，"
    "而取證規則照樣是綠的。\n"
    "   快取過期先跑 `python tools/session_resume_planner.py --pace`"
    "（補量一次、零 token）再重試；已撞線請改用 --arm-endurance（從逐字稿原文觀測）；"
    "要自己指定時刻請顯式給 --at。\n"
)


#: `--at ""`（空白）不是時刻：照單全收會把它記成「操作者宣稱的 reset」，而宣稱的是空的。
_EMPTY_AT = (
    "❌ --at 是空字串 ⇒ 沒有時刻可排，拒絕。\n"
    "   要等額度 reset 請省略 --at（取額度快取的實測 reset）；要自己指定請給非空的時刻運算式。\n"
)


def trigger_basis(observed: bool) -> str:
    """`--print-schtasks-command` 標頭裡「這個觸發時刻從哪來」那句：只說這次真的走的那條路
    （`schtasks_trigger()` 缺 `--at` 取實測 reset；顯式 `--at` 是操作者宣稱的時刻）。"""
    return ("省略 --at＝額度快取的實測 resets_at＋緩衝（解不出即拒絕，不猜）" if observed
            else "以 --at 顯式指定（操作者宣稱的時刻，原樣下傳，未對照額度快取）")


def schtasks_trigger(
    given: str | None, quota_gate: object, *, skew_seconds: int,
    now: datetime | None = None, snapshot: Callable[[datetime], object] | None = None,
) -> tuple[str | None, datetime | None, str]:
    """手動排程路徑的觸發時刻：回 `(at_expr, 結構化 at, 拒絕語)`。

    顯式 `--at`（`given`）＝操作者宣稱的時刻，原樣下傳、結構化 at 為 `None`；空白 ⇒ 拒絕語。
    缺席時只取**實測**：注入的判決快照 `snapshot(now)`（QVD C10：`ruling_io.cached`，本檔不
    判讀）→ `HALT_WEEKLY` 取 `wk`、其餘取短窗 `win`＋緩衝，且 `reset_branch()` 須判 arm；未注入 ⇒
    拒絕。量不到／太舊／太遠／已過一律 `(None, None, 拒絕語)`，**不得退回猜的時刻**（ADR-XPLAT-014
    L1＋L4；撞線後的逐字稿觀測值走 `--arm-endurance`）。字面格式同 `register_endurance`；
    `skew_seconds` 由呼叫端給（唯一家是 planner 的 `RESET_SKEW_SECONDS`，這裡不抄第二份）。"""
    if given is not None:
        return (given, None, "") if given.strip() else (None, None, _EMPTY_AT)
    at_now = now or datetime.now().astimezone()
    try:
        if snapshot is None:
            raise RuntimeError("未注入判決快照（呼叫端須傳 snapshot=ruling_io.cached 系）")
        snap = snapshot(at_now)
        state, r = snap.state, snap.ruling
        raw = r.wk if r.action == "HALT_WEEKLY" else r.win  # spend 列 wk=none ⇒ 沒有 reset 可等
        branch = quota_gate.reset_branch(raw, at_now)
        fire = (datetime.fromisoformat(str(raw)).astimezone() + timedelta(seconds=skew_seconds)
                if branch == quota_gate.QUOTA_BRANCH_ARM else None)
        if fire is not None and fire > at_now:
            return f"'{fire:%Y-%m-%d %H:%M:%S}'", fire, ""
        why = (f"額度快取不可用：{state.reason}" if not state.usable() else
               f"判決 {r.action}：沒有要等的重置（{r.reason}）"
               if raw is None and r.action != "HALT_WEEKLY" else
               f"觸發時刻 {fire:%H:%M:%S} 已過（額度應已回來，請跑 --probe-quota 確認）"
               if fire is not None else
               quota_gate.reset_horizon_phrase(branch, raw, at_now, state.measured_at))
    except Exception as exc:  # noqa: BLE001 — 讀不出一律走拒絕，不退回猜測
        why = f"讀額度快取失敗：{exc}"
    return None, None, _NO_OBSERVED_RESET.format(why=why)


def _read_targets(quota_gate: object, session_id: str | None) -> tuple[str | None, str | None]:
    """唯讀退路的兩個 Read 目標，皆取自既有 SSOT、本檔不拼路徑：feed＝寫入端
    `statusline_context_feed.context_feed_path()`（同 `_default_check_statusline` 的延遲
    import）；額度快取＝呼叫端注入的 `quota_gate.quota_cache_path()`（meter 的 `cache_path()`）。
    `session_id` 缺席時 feed 給範本路徑並註明取最新 mtime 那支。任何一路失敗各自回 `None`。"""
    feed = quota = None
    try:
        _tools_on_path()
        import statusline_context_feed  # noqa: PLC0415 — 見上：刻意延遲到呼叫當下
        path = statusline_context_feed.context_feed_path(session_id or "<session_id>")
        feed = f"`{path}`" + ("" if session_id else "（session_id 不明：取該目錄最新 mtime 那支）")
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        pass
    try:
        quota = f"`{quota_gate.quota_cache_path()}`"
    except Exception:  # noqa: BLE001 — 見上
        pass
    return feed, quota


#: 無人值守回合（`AUTOSDD_UNATTENDED` 有設）：治理檔的 Write／Edit 會被 `block_destructive_git.py`
#: 的唯讀守衛擋下（exit 2）；簡報只說 Write／Edit 照常可用就與守衛自己的訊息互相矛盾。
_UNATTENDED_NOTE = ("（無人值守回合例外：治理檔（PRD 保護面）的 Write／Edit 會被唯讀守衛擋下，"
                    "改它請回報主控、不要硬繞。）")


def _unattended_note() -> str:
    try:
        return _UNATTENDED_NOTE if os.environ.get(unattended_authz.UNATTENDED_ENV) else ""
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return ""


#: DEF-200-561：續跑的兩個逃生口有設時，簡報與 `--pace` 要出聲——此前整條鏈靜默：repo 根
#: `.env` 的 `AUTOSDD_RESUME_OFF=1` 讓本機每支哨兵都寫 `allow_resume:false`、額度回來只探測
#: 不續跑，而簡報與 `--pace` 都不說（2026-10-21 事故的次因）。鍵名與語意的 SSOT＝
#: `quota_policy_env.ENV_SPEC`；字面對齊由 `test_session_brief.py::EscapeHatchNoteTest` 釘住
#: （本檔不 import quota_policy，維持呼叫端注入慣例）。
_HATCH_RESUME = ("🔴 續跑逃生口 AUTOSDD_RESUME_OFF 有設（值={value}）⇒ 哨兵醒來只探測、不會以 "
                 "claude -p -r 續跑；要全自動續跑請清掉它（repo 根 .env 或使用者層環境變數；"
                 "SSOT＝tools/lib/quota_policy_env.py ENV_SPEC）。")
_HATCH_SENTINEL = ("🔴 AUTOSDD_SENTINEL_OFF 有設 ⇒ 本機不武裝哨兵，"
                   "額度撞線後沒有任何東西會自動續跑。")


def escape_hatch_note(env: Mapping[str, str]) -> str:
    """續跑逃生口有設就說話：每條一行、以換行結尾；都沒設回 `""`。`env` 由呼叫端注入——一律
    `quota_gate.policy_env()`（env.shared／.env／os.environ 的合併；**不得**直讀 `os.environ`，
    否則 `.env` 裡的那一格看不見）。判準＝值非空白，與 `apply_env_defaults` 的填充判準一致。"""
    resume = str(env.get("AUTOSDD_RESUME_OFF", "")).strip()
    return ((_HATCH_RESUME.format(value=resume) + "\n" if resume else "")
            + (_HATCH_SENTINEL + "\n" if str(env.get("AUTOSDD_SENTINEL_OFF", "")).strip() else ""))


def _hatch_note(quota_gate: object) -> str:
    """簡報尾端的逃生口說明（單行段落：換行換成空格）；失敗＝不印，不得反過來擋 SessionStart。"""
    try:
        note = " ".join(escape_hatch_note(quota_gate.policy_env()).splitlines())
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return ""
    return f" {note}" if note else ""


def _models_note(quota_gate: object) -> str:
    """improving_113 W1：三個模型角色的設定行（`.env` 管不到互動視窗自己的模型，簡報只印設定值，
    供主控派工時明寫 `model:`）。env 取呼叫端注入的 `quota_gate.policy_env()`（與額度行同一個
    環境來源）；任何一路失敗＝不印，不得反過來擋 SessionStart。"""
    try:
        roles, problems = model_roles.load_model_roles(quota_gate.policy_env())
        return model_roles.roles_line(roles, problems) + "。"
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return ""


#: 自我精進迴圈只由事件啟動（PRD AC-SI-03-1），事件偵測是 `si status`；視窗開場那一次由本檔機械
#: 代跑、收尾那一次仍由主控手跑。以下三個函式只偵測、只出聲：不開運轉、不寫檔、不重試、不等待，
#: 也不得長出常駐機制（禁字樣的判準見 `test_selfimproving_check.py` 的 AT-003-1-1）。
_SI_MANUAL = "python tools/selfimproving.py status"


def _si_build(repo: Path) -> dict:
    """`si status` 的唯讀取數，寫法同 `tools/selfimproving.py::_status`。套件在呼叫當下才 import
    （其餘時候 SessionStart 不付這個成本）：`tools/` 掛上 `sys.path` 後以 `lib.selfimproving`
    解析，與入口 `selfimproving.py`、各測試同一條路；`tools.lib.…` 需要 repo 根在 `sys.path`
    上，hook 行程沒有。"""
    _tools_on_path()
    from lib.selfimproving import capacity, check, status  # noqa: PLC0415 — 見上：刻意延遲
    from lib.selfimproving.git import Git  # noqa: PLC0415 — 見上
    params = check.params_for(repo, *capacity.PARAM_KEYS, *status.MEASURE_KEYS)
    return status.build(repo, Git(repo), params)


def _si_cells(obj: dict) -> str:
    """統計那一行。`status` 不是 `read` 的來源印 NE、不寫成 0（NOT-EVALUABLE 不得印成零，見
    `lib/selfimproving/status.py` 檔頭）。"""
    def cell(block: dict, pick: Callable[[dict], object]) -> object:
        return pick(block) if block["status"] == "read" else "NE"
    measuring = cell(obj["measure"], lambda m: sum(w["state"] == "measuring" for w in m["windows"]))
    over = cell(obj["capacity"], lambda c: "、".join(c["over_cap"]) or "無")
    return (f"事件 {len(obj['events_detected'])}｜運轉 {len(obj['open_runs'])}"
            f"｜待決提案 {len(obj['pending_props'])}"
            f"｜Console 待入帳 {cell(obj['console_pending'], lambda c: c['count'])}"
            f"｜量測窗 measuring={measuring}｜容量 over_cap={over}")


def si_status_line(root: Path | None = None, *,
                   build: Callable[[Path], dict] | None = None) -> str:
    """自我精進的開場事件偵測：一行（不含換行）統計加一句指引；唯讀、不寫檔、不重試、不等待。

    `build` 是測試注入縫（缺席＝`_si_build`，真的取 `si status` 的數）；`root` 缺席時取
    `CLAUDE_PROJECT_DIR`（Claude Code 注入），再缺席取本檔所在的 checkout。**任何例外**（import
    失敗、帳本缺席、git 不可用、取數結果形狀不符…）一律收成「量不到」加手跑指令、絕不拋出——
    簡報失敗不得反過來擋 SessionStart（檔頭 fail-open 紀律）。有事件時只列 `trigger subject`
    （最多 5 筆），不引 `detail`（那是帳本自由文字）；要不要開運轉仍是主控依 SOP〈啟動條件〉的判斷。
    """
    try:
        repo = root or Path(os.environ.get("CLAUDE_PROJECT_DIR")
                            or Path(__file__).resolve().parents[2])
        obj = (build or _si_build)(repo)
        events, missing = obj["events_detected"], len(obj["unavailable"])
        if events:
            shown = "、".join(f"{e['trigger']} {e['subject']}" for e in events[:5])
            guide = (f"⇒ 有啟動事件（{shown}{'…' if len(events) > 5 else ''}）：主控依 Operations "
                     "SOP〈啟動條件〉開運轉（python tools/selfimproving.py run-open …）；"
                     "本簡報只偵測不自動開")
        else:
            guide = f"無事件（收尾前主控再跑一次 {_SI_MANUAL}）"
        sched = obj.get("schedule") or {}
        if (sched.get("last_skip") or {}).get("reason") == "no-main-agent" and not sched.get(
                "ran_this_cell"):  # OI-20261229-003：巡邏不起無人視窗，到期的那一格交給主控
            guide += "；🔴 本格排程到期未跑（不自動起無人視窗），由主控依 SOP 開運轉"
        return f"{_si_cells(obj)}；{guide}" + (f"（{missing} 個來源量不到）" if missing else "")
    except Exception as exc:  # noqa: BLE001 — 見檔頭 fail-open 紀律；不重試、不等待
        why = (str(exc).splitlines() or [""])[0][:80]
        return f"量不到（{type(exc).__name__}：{why}）——主控請手跑 {_SI_MANUAL}"


def _outcome_note(banner: Callable[[], str] | None = None) -> str:
    """sessionctl D7b：無人視窗未讀結局（`endurance_env.unattended_outcome_banner`，游標制：讀過即
    不再出聲）折成單行段落接在簡報末尾；沒有／失敗＝不印，不得反過來擋 SessionStart。"""
    try:
        if banner is None:
            import endurance_env  # noqa: PLC0415 — lazy：簡報其餘部分不需要
            banner = endurance_env.unattended_outcome_banner
        text = " ".join(banner().split())
    except Exception:  # noqa: BLE001 — 見檔頭 fail-open 紀律
        return ""
    return f" {text}" if text else ""


def sessionstart_brief(
    payload: dict,
    quota_gate: object,
    scan_transcript: Callable[[Path], tuple],
    resolve_window: Callable[..., tuple[int, str]],
    window_evidence: Callable[..., dict],
    read_context_feed: Callable[[str | None, object], dict],
    *,
    now: datetime | None = None,
    check_statusline: Callable[[], dict] = _default_check_statusline,
    guard: object = None, si_status: Callable[[], str] | None = None,
    outcome_banner: Callable[[], str] | None = None,
    openitems: Callable[[], str] | None = None,
    oldwin: Callable[[str | None], str] | None = None,
    ctl: Callable[[str | None], str] | None = None,
    snapshot: Callable[..., object] | None = None, ci_red: Callable[[], str] | None = None,
) -> str:
    """組出 SessionStart 要 `emit_to_model` 的那一整行簡報
    （額度＋context＋statusLine 安裝狀態＋查證指令＋唯讀退路；無人值守時另附治理檔唯讀一句；
    續跑逃生口 AUTOSDD_RESUME_OFF／AUTOSDD_SENTINEL_OFF 有設時另附 🔴 一句，DEF-200-561；
    末尾追加一段自我精進開場偵測 `si_status_line()`——只偵測、只出聲，見該函式）。

    `si_status` 同為 keyword-only、帶預設：缺席＝呼叫當下的 `si_status_line`（真的取 `si status`
    的數），測試注入替身以免依賴真帳本與真 git；既有呼叫逐字相容（只在尾端多一段）。

    `check_statusline` 是新增的 keyword-only 參數、帶預設值：`context_budget_guard.py`
    既有的六個位置引數呼叫（未傳這個新參數）逐字相容，不需要跟著改那一行呼叫。
    `guard`（DEF-200-432，同樣 keyword-only、預設 `None`）＝呼叫端的 `context_budget_guard`
    模組本身，供 `harness_feed.start_model_of()` 取 `model_family`／`scan_transcript` 等；
    缺席時額度行不帶 active_model，與此前逐字相同。

    DEF-200-344：注入函式（`resolve_window` 等）本身也可能 fail-open 出聲到
    stderr（如 `known_model_windows` 查表失手），本函式整段包
    `contextlib.redirect_stderr` 吞掉，不得漏到 SessionStart hook 的真實 stderr。
    """
    raw = payload.get("transcript_path")
    transcript = Path(raw) if isinstance(raw, str) and raw.strip() else None
    sid = payload.get("session_id")
    sid = sid if isinstance(sid, str) and sid.strip() else (transcript.stem if transcript else None)
    feed, quota_file = _read_targets(quota_gate, sid)
    with contextlib.redirect_stderr(io.StringIO()):
        ctx = context_line(
            transcript, scan_transcript=scan_transcript, resolve_window=resolve_window,
            window_evidence=window_evidence, read_context_feed=read_context_feed)
        model = _active_model(payload, transcript, guard)
        src = snapshot or (session_brief_oi.ruling_snapshot if session_brief_oi else None)
        quota = quota_line(None if src is None else lambda: src(sid, transcript, model, now))
        statusline = statusline_line(check_statusline)
        si_line = (si_status or si_status_line)()  # 與上同一個 stderr 吞噬區（DEF-200-344）
        oi_win = session_brief_oi.extra(sid, openitems, oldwin, ctl, raw, ci_red) \
            if session_brief_oi else ""
    lead = (session_brief_oi.lead(payload) if session_brief_oi else "") + windows_lead()  # 停工在前
    return (f"[SDD-CTX-GUARD]{lead} 本 session 啟動時真實水位——context：{ctx}；額度：{quota}；"
           f"{statusline}。{_models_note(quota_gate)}"
           f"{verify_hint(feed=feed, quota=quota_file)}{rc2_clarify()}{_unattended_note()}"
           f"{_hatch_note(quota_gate)}；自我精進（si status，唯讀）：{si_line}"
           f"{_outcome_note(outcome_banner)}{oi_win}")
