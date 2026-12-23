"""
頂層 conftest（測試環境共用設定）。

本檔目前用於記錄測試會用到的環境變數，並在未來需要時擴充共用 fixture。

──────────────────────────────────────────────
PostgreSQL DSN 環境變數命名（L2 finding 統一說明）
──────────────────────────────────────────────

AutoClaude 在不同情境下會讀取下列三個環境變數，請勿混用：

- `AUTOCLAUDE_DB_DSN`：Production / 一般測試主要 DSN（推薦使用）。
  讀取位置：`factory.py`、`alembic/env.py`。
- `AUTOCLAUDE_PG_DSN`：Legacy 名稱（已 deprecated，仍向後相容）。
  `factory.py` 解析優先序為 `AUTOCLAUDE_DB_DSN` > 本項。
- `AUTOCLAUDE_TEST_PG_DSN`：**契約測試專用**，避免污染本地正式 DB。
  讀取位置：`tests/contract/test_pg_state_repository_contract.py`。

設定方式範例（🔴 R83：本段原本只有 PowerShell 一種形態。`$env:X = …` 是 PowerShell 專屬
語法，mac/Linux 照抄會得到 `command not found`／參數解析錯誤，而這份說明的讀者一半在 mac
上——單平台指引長在「專門用來把人導向正解」的地方，比沒有指引更糟）：

  PowerShell：
    $env:AUTOCLAUDE_DB_DSN = 'postgresql+asyncpg://user:pass@localhost:5432/autoclaude?sslmode=require'
    $env:AUTOCLAUDE_TEST_PG_DSN = 'postgresql+asyncpg://user:pass@localhost:5432/autoclaude_test?sslmode=disable'
  bash / zsh：
    export AUTOCLAUDE_DB_DSN='postgresql+asyncpg://user:pass@localhost:5432/autoclaude?sslmode=require'
    export AUTOCLAUDE_TEST_PG_DSN='postgresql+asyncpg://user:pass@localhost:5432/autoclaude_test?sslmode=disable'

未設定 `AUTOCLAUDE_TEST_PG_DSN` 時，PG 契約測會自動 skip — 這是預期行為，
本機開發者 **不需** 安裝 PG 也能跑完全套測試（🔴 R83 複驗訂正：本行原本寫死「925+ 測試」，
而當回合實測早已是它的四倍餘。全 repo pytest 基線數字的**唯一站點**是根層 `ONBOARDING.md` §7，
本行不再重複——那個數字每輪都在動，寫在這裡就是第二個沒人會去改的家。
🔴 它此前**沒有任何鎖看得到**：`tools/check_pytest_baseline_sites.py` 的未納管站點發現面
當回合實測 114 支，本檔不在其中——「測試」二字不構成該掃描器的關鍵詞命中）。

🔴 想把上面那批 skip 一次消掉最大的一類：不必改程式、不必設環境變數，只要把 CI 對等 PG
容器拉起來（`docker compose -f docker-compose.ci.yml up -d`，daemon 要先開），本檔的
PG autodetect 會自動注入 DSN。完整做法／憑證行／現查指令見根層 `ONBOARDING.md` §7.1。

──────────────────────────────────────────────
跨平台測試 fixture 撰寫紀律（四方複審 S21）
──────────────────────────────────────────────

若本套件日後出現「複製 `sys.executable` 偽裝健康 venv」或「建立 symlink 模擬快取」
這類平台敏感 fixture 需求，請比照 `tools/tests/_platform_helpers.py`
（`copy_functional_interpreter()` / `create_symlink_or_skip()`）的邏輯撰寫對稱
fixture——該檔已記錄 DEF-101-064／DEF-101-069 的完整踩雷細節（sys.executable 在
Windows venv-launcher 佈局下依賴同層 pyvenv.cfg、非管理者帳號無 symlink 建立權限
等），不必重新踩雷。兩套測試框架 pytest root 不同，不強求共用同一檔案，但邏輯必須
一致、且新 fixture 合入前須至少於一次目標平台的真實 CI run 驗證過（mock
`sys.platform` 不算數；見根層 ONBOARDING.md §10 與 DEF-101-064／DEF-101-069）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

# 暫存落點接縫（tools/lib/temp_roots）：單跑本套件也落設定根、結束即清；非 monorepo 佈局略過。
_TOOLS_LIB = Path(__file__).resolve().parents[2] / "tools" / "lib"
if _TOOLS_LIB.is_dir():
    sys.path.append(str(_TOOLS_LIB))
    import temp_roots  # noqa: E402

    temp_roots.scope_process_tmp()

# 啟用 pytester 內建 plugin —— test_windows_native_skip_report.py 用它以子行程
# 方式驗證 pytest_terminal_summary() 的印出副作用（見該檔說明）。這是 pytest 官方
# 文件記載的啟用方式，須放在 testpaths 的頂層 conftest.py（本檔即是），放在巢狀
# conftest.py 會被 pytest 拒絕。
pytest_plugins = ["pytester"]


def pytest_addoption(parser):
    parser.addoption(
        "--snapshot-update",
        action="store_true",
        default=False,
        help="重新生成等價測試快照（test_kernel_snapshot.py / test_runner_snapshot.py）",
    )


# ──────────────────────────────────────────────────────────────
# R79 收輪（掌舵者系統問題 S3／QA 實測）：PG 自動偵測掛到**本機預設路徑**上
# ──────────────────────────────────────────────────────────────
# 缺陷本體（QA 當回合親跑）：R79 落地的 `local_ci_gate.pg_autodetect()` 機制本身是好的
# （直接呼叫它回 True），但它當時**只有 local_ci_gate 一個呼叫端**，而掌舵者實際在跑的
# 那條路（`python -m pytest tests/ -q`，不設任何環境變數）根本不經過它 ⇒ 修完之後那個
# 數字仍是 136 skipped，一支都沒少。「掛錯入口」對使用者而言與「沒做」是同一件事。
# conftest 是 pytest **一定**會載的那一層，掛在這裡才會對每一個入口生效（本機直跑／
# pre-push 的 AutoClaude leg／CI test job），而不是只對「有人記得跑 local_ci_gate」生效。
#
# 安全性——四條剎車全部沿用 `local_ci_gate.pg_autodetect()`，本檔**不複製任何一條判斷**
# （同一份知識只有一個家；這是本 repo 最常復發的缺陷形態）：
#   ① 使用者已顯式設過任一 DSN 變數 ⇒ 不碰（顯式優先）；② `CI` 有值 ⇒ 不跑；
#   ③ 本行程已在跑某支測試 ⇒ 不跑；④ 那顆 DB 必須真的被 migrate 過才注入。
#   偵測不到 PG 就**靜默不注入**——沒有 Docker／沒有 PG 的機器一切照舊，不會多一個紅字。
#   整條關掉：`AUTOCLAUDE_NO_PG_AUTODETECT=1`。
# 本檔另加第 ⑤ 條：載入或呼叫失敗一律吞掉並記下理由。這裡 fail-open 是對的——失敗時
# 事情回到「沒有這個機制」的原狀，而不是讓一個為了方便而加的東西有能力弄垮整個 session。
_LOCAL_CI_GATE_PATH = Path(__file__).resolve().parent.parent / "tools" / "local_ci_gate.py"

#: `pytest_configure` 的量測結果，供 `pytest_terminal_summary` 印給人看。
_PG_AUTODETECT_NOTE: str | None = None


def _local_ci_gate():
    """載入 `AutoClaude/tools/local_ci_gate.py`；失敗回 None。

    刻意以檔案路徑載入而不是 `sys.path.insert(0, tools/)`：那會讓整個 session 的
    top-level 匯入空間多出一整個目錄的模組名，而本檔是**最早**被載入的那一層，遮蔽
    範圍最大。註冊回 `sys.modules["local_ci_gate"]` 是為了與
    `tests/tools/test_local_ci_gate.py` 共用**同一個模組物件**——兩份副本會各有一份
    模組級狀態，那正是「同一份知識兩個家」的執行期版本。
    """
    import importlib.util

    cached = sys.modules.get("local_ci_gate")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("local_ci_gate", _LOCAL_CI_GATE_PATH)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules["local_ci_gate"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop("local_ci_gate", None)
        raise
    return module


# ── R80 包 A（S3-06）：`AUTOCLAUDE_TEST_PG_DSN` 的形態驗證 ─────────────────────
#
# 🔴 缺陷本體（當回合逐檔實查）：這一個環境變數有**兩類驅動需求互斥**的消費端，而全 repo
# 對它零驗證：
#   · 非同步端（`tests/contract/test_pg_state_repository_contract.py:47`、
#     `test_pg_existing_schema_lock.py` 的 CRUD 快照）把它原封不動餵給
#     `sqlalchemy.ext.asyncio.create_async_engine` ⇒ **必須**帶 async driver（`+asyncpg`）；
#   · 同步端（`tests/contract/test_alembic_00*.py`、conftest 的 `_resolve_real_pg_dsn`）
#     一律先 `re.sub(r"\+asyncpg", "", raw)` 再交給 psycopg2 ⇒ 帶不帶都能跑。
# ⇒ 兩端的交集只有「帶 `+asyncpg`」這一種寫法，而那件事只寫在文件裡、沒有任何東西在驗。
# 照文件以外的**合法** DSN 形態設值（`postgresql://user:pass@host/db`，psycopg2 與
# libpq 都吃得下）時，非同步端那一批會在 fixture setup 硬炸，訊息由 SQLAlchemy 發出、
# 指向 driver 選型，**完全不提這個環境變數或這個 repo** ⇒ 使用者要自己從 SQLAlchemy 的
# 錯誤反推回「原來是我 export 的字串少了四個字」。
# 本函式把那個反推變成一句話，並且在**收集之前**就講（晚一步就變成 N 支 error 而不是一則指引）。
_ASYNC_DRIVERS = ("+asyncpg", "+psycopg", "+aiopg")

# 🔴 R83（掌舵者系統問題 #1／包 W2-B）：把「設一個環境變數」渲染成**兩個平台都能直接照抄**
# 的兩行，而不是只印 PowerShell 那一行。
#
# 缺陷本體（當回合在 macOS 上實測）：本檔上一版的 DSN 修法逐字印
# `$env:AUTOCLAUDE_TEST_PG_DSN = '…'`。`$env:` 是 **PowerShell 專屬**語法——bash/zsh 照抄會把
# `$env:AUTOCLAUDE_TEST_PG_DSN` 展開成空字串再把 `=` 當成指令名，得到一個與 DSN 毫無關係的
# 錯誤。這件事的難看之處在於**它長在一支專門用來「把人導向正解」的訊息上**：這則訊息存在的
# 全部理由，就是省下使用者從 SQLAlchemy 的錯誤反推回「我 export 的字串少了四個字」那段路，
# 而它自己在 mac 上又製造了一段同型的反推。
#
# 為何**兩行都印**而不是依 `sys.platform` 只印一行：這則訊息會被貼進缺陷帳本、CI log、
# 交棒書，讀它的人常常不在產生它的那台機器上（本 repo 的 macOS↔Windows 雙機交替工作流即是）。
# 只印一行的版本在那些場合會再一次變成單平台指引，而那正是本修法要根絕的形態。
# 代價是多一行輸出，換掉的是「讀者在另一個平台上照抄失敗」。
#
# 機械物：`tools/tests/test_skip_discoverability_r83.py`（本 repo 活文件與使用者可見訊息裡的
# 示範指令必須雙平台皆可照抄，零容忍＋行內豁免出口）。
_ENV_RECIPE_TEMPLATE = (
    "     PowerShell：  $env:{var} = '{value}'\n"
    "     bash / zsh：  export {var}='{value}'"
)


def two_platform_env_recipe(var: str, value: str) -> str:
    """回傳「設定環境變數 `var`＝`value`」的雙平台配方（兩行，各自標明平台）。

    純函式（無 I/O、無平台偵測）——刻意**不**依 `sys.platform` 擇一，理由見上方註解。
    """
    return _ENV_RECIPE_TEMPLATE.format(var=var, value=value)


def pg_dsn_problems(dsn: str | None, *, require_async: bool = True) -> list[str]:
    """純函式（無 I/O、無副作用）：這個 DSN 形態會不會讓非同步消費端在 setup 硬炸。

    回空 list ＝可用。刻意只驗「非同步端一定會踩到」的那一點，不做通用 URL 驗證——
    多驗一點就會開始誤擋合法寫法，而誤擋的成本比漏擋高（沒設 DSN 本來就只是 skip）。
    """
    if not dsn:
        return []
    if not dsn.startswith(("postgresql", "postgres")):
        return [
            f"AUTOCLAUDE_TEST_PG_DSN／AUTOCLAUDE_DB_DSN 的 scheme 不是 postgresql：{dsn!r}"
        ]
    if require_async and not any(drv in dsn for drv in _ASYNC_DRIVERS):
        return [
            f"AUTOCLAUDE_TEST_PG_DSN／AUTOCLAUDE_DB_DSN 少了 async driver：{dsn!r}\n"
            "   這個變數同時餵給兩類消費端，而它們的驅動需求互斥：\n"
            "     · 非同步端（tests/contract/test_pg_state_repository_contract.py 等）"
            "直接把它交給 sqlalchemy create_async_engine，**必須**帶 async driver；\n"
            "     · 同步端（tests/contract/test_alembic_00*.py）會自己 strip 掉 `+asyncpg`，"
            "帶不帶都能跑。\n"
            "   ⇒ 兩端的交集只有一種寫法。修法（把 `postgresql://` 改成 `postgresql+asyncpg://`）：\n"
            + two_platform_env_recipe("AUTOCLAUDE_TEST_PG_DSN", _with_asyncpg(dsn))
            + "\n"
            "   不修的話那一批會在 fixture setup 硬炸，而 SQLAlchemy 的錯誤訊息不會提到"
            "這個環境變數，也不會提到這個 repo。"
        ]
    return []


def _with_asyncpg(dsn: str) -> str:
    """把 `postgresql://…` 改寫成 `postgresql+asyncpg://…`（只動 scheme，其餘原封不動）。"""
    scheme, sep, rest = dsn.partition("://")
    return f"{scheme}+asyncpg{sep}{rest}" if sep else dsn


def _check_pg_dsn_shape() -> None:
    """顯式設過 DSN 時驗一次形態；不合格一律 fail-loud（`pytest.UsageError`）。

    🔴 為何是 fail-loud 而不是 skip：skip 的意思是「這次不驗這件事」，而這裡的實況是
    「你**要求**驗這件事、但你給的字串會讓它以看不懂的方式炸掉」——兩者不是同一件事，
    把後者降級成 skip 正是本包在治的那個病（真問題長得像已經被管好了）。
    自動偵測注入的 DSN 不會走到這裡出問題（它自己帶 `+asyncpg`），所以這道只會對
    「人自己 export 了一個合法但不相容的字串」說話。
    """
    # `require_async` 只對 `AUTOCLAUDE_TEST_PG_DSN` 為真——它才是那個「兩類消費端互斥」
    # 的變數；`AUTOCLAUDE_DB_DSN` 的消費端全部會自己 strip driver，對它要求 async
    # 就是誤擋（誠實劃界：這一條界線是逐檔查過消費端才畫的，不是憑對稱猜的）。
    for key, need_async in (("AUTOCLAUDE_TEST_PG_DSN", True), ("AUTOCLAUDE_DB_DSN", False)):
        for problem in pg_dsn_problems(os.environ.get(key), require_async=need_async):
            raise pytest.UsageError(f"[{key}] {problem}")


# ── DEF-200-355：呼叫端殼層洩入的 `AUTOSDD_QUOTA_*` 會炸 TokenGuardConfig invariant ──
#
# `autoclaude/utils/config.py` 的 `_quota_env` 讀根層同名環境變數（R82 C3 刻意的跨
# 專案橋接，白名單只有這一個前綴），供 `TokenGuardConfig.quota_halt_pct` 必須 >
# `quota_throttle_pct` 這條合法 invariant 用。橋接本身沒有錯；錯在**測試 session
# 沒有隔離它**——呼叫端只 export 一個鍵（例如 `AUTOSDD_QUOTA_HALT_PCT=1`）而沒有同時
# export 另外兩個時，本場 session 內任何一支建構 `TokenGuardConfig()` 的測試都會
# 撞上 `pydantic.ValidationError`（實測：`tests/test_gap009.py` 31 failed/19 passed）。
# 修法不動 config.py（invariant 是對的），改在這裡把這一族鍵整批 pin 掉。
_QUOTA_ENV_PREFIX = "AUTOSDD_QUOTA_"  # 白名單前綴 SSOT：見 config.py 檔頭 `_quota_env`
                                       # 呼叫點自陳（僅 CONVERGE_PCT／HALT_PCT／
                                       # DEGRADED_CAP 三鍵）——本函式不手抄名字。

#: `_pop_quota_env_leaks` 記住的原值；`None`＝尚未 pin（或已還原）。
_POPPED_QUOTA_ENV: dict[str, str] | None = None


def _pop_quota_env_leaks() -> dict[str, str]:
    """capture-once：把 `os.environ` 中所有 `AUTOSDD_QUOTA_*` 鍵彈出並記住原值。

    同一行程內第二次呼叫是 no-op（回傳 `{}`）：`pytest_configure(None)` 本檔已有
    直接第二次呼叫的既有測試（見 `tests/tools/test_local_ci_gate.py::
    test_conftest_is_where_the_autodetect_is_wired`）——若不設這道防線，第二次呼叫
    會用「已經彈不到東西」的空字典覆寫掉第一次記住的真原值，`pytest_unconfigure`
    還原時就什麼都還原不回去。
    """
    global _POPPED_QUOTA_ENV
    if _POPPED_QUOTA_ENV is not None:
        return {}
    _POPPED_QUOTA_ENV = {
        k: os.environ.pop(k) for k in list(os.environ) if k.startswith(_QUOTA_ENV_PREFIX)
    }
    return _POPPED_QUOTA_ENV


def _restore_quota_env_leaks() -> None:
    """`_pop_quota_env_leaks` 的鏡像還原；重複呼叫安全（第二次以後皆 no-op）。"""
    global _POPPED_QUOTA_ENV
    if _POPPED_QUOTA_ENV is None:
        return
    os.environ.update(_POPPED_QUOTA_ENV)
    _POPPED_QUOTA_ENV = None


def pytest_configure(config):  # noqa: ARG001
    """在**收集之前**跑一次 PG 自動偵測（模組級 skipif 於收集時求值，晚一步就沒用了）。

    controller 與每個 xdist worker 都會跑（各自獨立行程）；DEF-200-355 的 quota env
    pin 放在最前面，讓後續任何 fixture／collection-time 程式碼都看不到洩漏的鍵。
    """
    global _PG_AUTODETECT_NOTE
    _pop_quota_env_leaks()
    _check_pg_dsn_shape()
    try:
        gate = _local_ci_gate()
        if gate is None:
            _PG_AUTODETECT_NOTE = f"跳過：載入不到 {_LOCAL_CI_GATE_PATH}"
        else:
            _, why = gate.pg_autodetect()
            _PG_AUTODETECT_NOTE = why
            _autoenable_real_pg_e2e()
    except Exception as exc:  # noqa: BLE001 — 見上方第 ⑤ 條
        _PG_AUTODETECT_NOTE = f"跳過：自動偵測本身出錯（{type(exc).__name__}: {exc}）"
    _reject_pg_present_with_mismatched_xdist_dist(config)


def pytest_unconfigure(config):  # noqa: ARG001
    """`pytest_configure` 的鏡像：還原 DEF-200-355 pin 的 `AUTOSDD_QUOTA_*`（見上方）。"""
    _restore_quota_env_leaks()


# DEF-200-274 X1（主控追加需求）：ONBOARDING §7.1 教開發者把 docker PG 拉起來再跑
# `python -m pytest tests/ -q`——此時本檔上方的 PG autodetect 注入 DSN，而
# `pyproject.toml` 的 addopts 預設帶 `-n auto --dist worksteal`，兩者疊加會讓多個
# xdist worker 同時觸碰同一顆 PG 資料庫造成競態。fail-loud（pytest.UsageError），
# 不靜默降級——理由同本檔一貫紀律：真問題不能長得像已經被管好了。
def _reject_pg_present_with_mismatched_xdist_dist(config) -> None:
    """PG 在場、xdist 平行、卻沒有用 loadgroup 分群 ⇒ 直接拒絕啟動。"""
    # config is None：呼叫端無任何命令列選項可判（例如
    # test_local_ci_gate.py::test_conftest_is_where_the_autodetect_is_wired 直呼
    # pytest_configure(None)），不可能存在多 worker，與 workerinput 早退合併一句。
    if config is None or hasattr(config, "workerinput"):
        return  # worker 端：config.option.dist 已被 xdist remote.py 的 setup_config()
        # 強制改成 "no"，本判準只在 controller 端有意義；hasattr 是雙重保險。
    if _resolve_real_pg_dsn() is None:
        return  # 沒有 PG 在場，不需要管平行排程怎麼配
    if not config.pluginmanager.hasplugin("xdist"):
        return  # xdist 外掛未載入（例如 -p no:xdist）：不存在多 worker 競態的可能
    numprocesses = config.getoption("numprocesses", None)
    if not numprocesses:
        return  # -n 0／未啟用平行：單行程本來就不會撞
    dist = config.getoption("dist", "no")
    if dist in ("loadgroup", "no"):
        return
    raise pytest.UsageError(
        f"PG 在場但未用 --dist loadgroup（現為 -n {numprocesses} --dist {dist}）："
        "多個 xdist worker 可能同時觸碰同一顆 PG 資料庫造成競態（DEF-200-274 D5/X1）。"
        "請改用 python -m pytest tests/ -q --dist loadgroup（或 -n 0 停用平行）。"
    )


def _autoenable_real_pg_e2e() -> None:
    """PG 偵測到了就把 `SD07_REAL_PG_E2E_ENABLED` 一起打開（R81 包 F）。

    🔴 立案理由（掌舵者訴求 S3「徹底解決 skipped」）：本 repo 的紀律逐字寫著
    「skip 理由寫『需要 X』≠ X 缺席」——`pg_real` 這一族的真相是**未啟用**，不是缺件：
    同一個 `pytest_configure` 上一行才剛把一顆健康的 PG 的 DSN 注進環境變數，下一秒卻
    因為另一個旗標沒設而把 3 支測試整組 skip 掉。兩件事的判準來源必須一致，否則
    「本機有 PG」與「本機的 pg_real 有在跑」會永遠是兩個答案。

    刻意只在**沒有人顯式設過**時才動：顯式設 `false` 是一個決定（perf machine／CI 想關掉
    它），自動偵測不得覆寫人的決定。也刻意只在 DSN 真的就位後才開——開了旗標卻沒有 DSN
    只會把 skip 從一句話換成另一句話。

    🔴 R82 包 A2（ENV-01）**刻意不擴充到 `PG_REAL_ENABLED`**——這一格是本輪自己動手做了
    再量出來的反例，不是沿用前人結論：

      · 掃描結論是「只設一個環境變數就 `1 passed in 5.12s` ⇒ 那是欠債型，不是設計型」，
        本輪照做（在本函式一併打開第二個旗標）並實跑，**第一次確實綠**。
      · 但同一支測試在機器同時跑別的東西時實測
        `AssertionError: pgvector recall p95=51.703ms ≥ 50.0ms`（同一份語料、同一顆 PG，
        只差機器忙不忙）。它量的是**延遲 SLA**，而延遲對機器負載敏感 ⇒ 預設打開等於把一支
        會隨鄰居行為翻紅的測試塞進每一個開發者的預設迴圈。
      · ⇒ 原始設計「只在 perf machine 跑」在**這一點上是對的**（錯的是它的措辭，見該檔的
        reason 訂正）。把它自動打開會用一個真缺陷（flaky 閘門）換掉一個假缺陷（誤導文案）。

    保留為顯式 opt-in，配方寫在該檔 reason 裡（一行可貼）。這一格由
    `tests/tools/test_local_ci_gate.py` 的三支 ENV-01 判準釘住，避免下一個人照著掃描結論
    再做一次同樣的事。
    """
    if not (os.environ.get("AUTOCLAUDE_TEST_PG_DSN") or os.environ.get("AUTOCLAUDE_DB_DSN")):
        return
    if not os.environ.get("SD07_REAL_PG_E2E_ENABLED"):
        os.environ["SD07_REAL_PG_E2E_ENABLED"] = "true"


# SD_09 W2 後續處理（2026-05-21）— pytest-randomly cross-test cwd state leak 防漏 fixture
# 對應 SD_Improving_09.md §523 範圍外議題「pre-existing test isolation」。
# 即便目前測試無顯式 os.chdir，pytest-randomly 隨機順序可能觸發 import-time side-effect 或
# 第三方 plugin（如 hypothesis profile load）暗中變更 cwd → 後續測試 Path() 相對寫入錯位。
# autouse 全域保險：每個 test 前 snapshot cwd，test 結束自動還原（即使 raise）。
@pytest.fixture(autouse=True)
def _preserve_cwd():
    """SD_09 W2：防 cross-test cwd state leak（pytest-randomly 隨機順序保險）。

    僅在 cwd 實際被變更時才印 WARN 並還原，避免污染正常測試輸出。
    """
    import os as _os
    original_cwd = _os.getcwd()
    try:
        yield
    finally:
        current_cwd = _os.getcwd()
        if current_cwd != original_cwd:
            import sys as _sys
            _sys.stderr.write(
                f"::warning::cwd leak detected; restoring "
                f"{current_cwd!r} -> {original_cwd!r}\n"
            )
            try:
                _os.chdir(original_cwd)
            except OSError:
                pass


# ──────────────────────────────────────────────────────────────
# R56（跨平台複審）：裸 `python` 解析保險 — 自 tests/equivalence/conftest.py 上移
# ──────────────────────────────────────────────────────────────
# 原 fixture 只掛在 tests/equivalence/，但同一根因（macOS `/usr/bin` 與多數現代
# Linux distro 的乾淨 PATH 上只有 `python3`、沒有裸 `python`；Windows 則因 venv
# Scripts/ 內就有 python.exe 而不會踩到）在 equivalence/ 以外還影響至少 6 個目錄的
# 測試——未 activate venv、直接以 `<repo>/.venv/bin/python -m pytest` 呼叫時，
# 走 `subprocess.run(shell=True)` 的 evaluator（ShellEvaluator / evaluator.py /
# SDD adapter 推導出的 `python -m pytest ...`）會拿到 `/bin/sh: python: command
# not found`（rc=127），macOS 實測 11 個測試硬失敗。fixture 留在子目錄等於讓
# 「是否套用平台保險」取決於測試檔放在哪個資料夾，與被測行為無關。
#
# 本 fixture 只 prepend 當前直譯器所在目錄，不覆寫整個 PATH；刻意以 monkeypatch
# 施作（function scope 自動還原），對「明確自帶 env= 的隔離子行程」完全無影響——
# 例如 tests/infra/test_sdd_to_playbook_adapter.py::
# test_evaluator_cmd_actually_runnable_without_bare_python 以 `env={"PATH": <只放
# pytest symlink 的隔離目錄>}` 執行，其「PATH 上沒有裸 python」的迴歸鎖語意不受
# 本 fixture 影響（該測試原本反而因 `shutil.which("pytest")` 找不到 pytest 而在未
# activate venv 時直接 assert 失敗，上移後才真正跑得到它要鎖的東西）。
@pytest.fixture(autouse=True)
def _interpreter_dir_on_path(monkeypatch):
    """讓子行程的裸 `python` 一律解析到當前直譯器（venv 未 activate 亦可）。"""
    py_dir = str(Path(sys.executable).parent)
    path = os.environ.get("PATH", "")
    if path.split(os.pathsep)[:1] != [py_dir]:
        monkeypatch.setenv("PATH", py_dir + os.pathsep + path if path else py_dir)


# ──────────────────────────────────────────────────────────────
# SD_07 W2 T2-7：opt-in PG fixture（PM #2）
#
# `pg_real` marker 標記的測試，當下列條件全部滿足時執行：
#   - 環境變數 SD07_REAL_PG_E2E_ENABLED=true
#   - 環境變數 AUTOCLAUDE_TEST_PG_DSN 或 AUTOCLAUDE_DB_DSN
# 否則自動 skip（本地預設、CI nightly 啟用）。
#
# 此 fixture 不 autouse；測試需明確標 `@pytest.mark.pg_real`，或函式參數
# 引入 `real_pg_dsn` fixture。
# ──────────────────────────────────────────────────────────────


def _resolve_real_pg_dsn() -> str | None:
    if os.environ.get("SD07_REAL_PG_E2E_ENABLED", "").lower() != "true":
        return None
    raw = (
        os.environ.get("AUTOCLAUDE_TEST_PG_DSN")
        or os.environ.get("AUTOCLAUDE_DB_DSN")
    )
    if not raw:
        return None
    # asyncpg → psycopg2 兼容（contract test 內 _FakeSql 直接用 DSN）
    return re.sub(r"\+asyncpg", "", raw)


@pytest.fixture(scope="session")
def real_pg_dsn() -> str:
    """SD_07 T2-7：真實 PG DSN fixture（opt-in via pg_real marker / env vars）。

    缺少任一啟用條件 → skip，不阻塞 local 開發 / 一般 CI。
    """
    dsn = _resolve_real_pg_dsn()
    if dsn is None:
        pytest.skip(
            "SD_07 真實 PG e2e 未啟用 — 需 SD07_REAL_PG_E2E_ENABLED=true + "
            "AUTOCLAUDE_TEST_PG_DSN（或 AUTOCLAUDE_DB_DSN）（PM #2）。"
        )
    return dsn


_PG_GROUP_PATH_PREFIXES = ("tests/contract/", "tests/integration/", "tests/infra/")

# B2（DEF-200-274 系列後續，四方審查 SD-01）：路徑前綴不再單獨決定 pg_serial——
# 逐檔審計 tests/{contract,integration,infra}/ 共 83 支後，實測僅 18 支真的碰得到
# PG（其餘多支雖落在這三個目錄下，但只在 docstring／檔名字面提及 alembic／
# pgvector，或改用 MagicMock／InMemoryStateRepository 頂替，皆明確自陳「不連真
# PG」），其餘 62 支整批序列化純屬浪費（同機真因：四方審查 SD 實測 9/14/19
# worker 全套皆約 70s，pg_serial 群組序列化才是瓶頸，見 B1 段落引用）。
#
# 判準方向刻意保守：（路徑前綴命中 且 檔案原始碼含任一 PG 指標）或帶 `pg_real`
# marker 才標記；讀不到檔案／指標清單覆蓋不到的其他碰 PG 手法一律當作碰 PG——
# 寧可多序列化幾支犧牲一點平行度，也不能把真的會撞同一顆 PG 的測試放給 xdist
# 隨機分散到不同 worker（那是本組機制存在的唯一理由）。
#
# 指標清單特意**不含**裸字面 "factory"：`autoclaude.infra.repositories.factory`
# 也匯出 `canonical_playbook_id` 這個後端無關工具函式（`tests/infra/
# test_canonical_playbook_id.py`／`tests/integration/test_kernel_resume_multi_halt.py`
# 皆只用它，從未觸碰任何 PG 分支），裸 "factory" 會把這類測試全部誤標。factory
# 模組真正的 PG 分支一律以 `Pg` 開頭具名（`PgStateRepository`／`PgMemoryStore`／
# `PgKbMetricStore`…），已被下方 `_PG_CLASS_NAME_RE` 涵蓋，不需要額外的裸字面。
_PG_SOURCE_INDICATORS = (
    "pg_real",
    "AUTOCLAUDE_TEST_PG_DSN",
    "AUTOCLAUDE_DB_DSN",
    "AUTOCLAUDE_PG_DSN",
    "psycopg",
    "asyncpg",
    "sqlalchemy",
    "pgvector",
    "alembic",
    "create_async_engine",
    "pg_autodetect",
    "pg_dsn",
    "docker",
    "_pg_models",  # 複審 ARCH-OBS-01：ORM 列類別不以 Pg 開頭，改認模組名
)
#: 大小寫敏感——要求真的是 `PgStateRepository` 這種具名類別，不誤配
#: `upgrade`／`gpgsign` 這類巧合子字串（此前用大小寫不敏感掃過一輪、實測誤中）。
_PG_CLASS_NAME_RE = re.compile(r"Pg[A-Z]\w*")

#: 每個檔案路徑只讀一次——同一檔案通常對應多個 item（多個 test function/method）。
_PG_SOURCE_CACHE: dict[str, bool] = {}


def _source_has_pg_indicator(text: str) -> bool:
    """純函式：原始碼文字是否含任一 PG 指標。"""
    if any(token in text for token in _PG_SOURCE_INDICATORS):
        return True
    return bool(_PG_CLASS_NAME_RE.search(text))


def _path_touches_pg(path_str: str) -> bool:
    """讀一次檔案內容並快取；讀不到（例如非磁碟支援的虛擬路徑）一律回 True——
    保守：無法排除就當作碰 PG，不因為讀檔失敗而意外放寬既有序列化保護。
    """
    cached = _PG_SOURCE_CACHE.get(path_str)
    if cached is not None:
        return cached
    try:
        text = Path(path_str).read_text(encoding="utf-8")
    except OSError:
        result = True
    else:
        result = _source_has_pg_indicator(text)
    _PG_SOURCE_CACHE[path_str] = result
    return result


@pytest.hookimpl(tryfirst=True)  # 🔴 必須有：見下方 docstring，沒有此裝飾器時即使命令列
# 顯式傳 --dist loadgroup，分群仍 100% 靜默失敗（xdist 3.8.0 worker 端自己的
# WorkerInteractor.pytest_collection_modifyitems 會先於本函式執行、看不到任何 marker）。
def pytest_collection_modifyitems(config, items):  # noqa: ARG001
    """自動為 pg_real 標記但未啟用真實 PG 的測試加 skip reason（CI 友善 log）；
    並一律（不看 PG 是否在場）替可能觸碰真實 PG 的測試打上 xdist_group("pg_serial")。

    🔴 為何「一律標記」且**必須排在下面的早退分支之前**（DEF-200-274 D5）：實測證實
    xdist 3.8.0 的 worker 端 `config.option.loadgroup` 在任何 conftest.py 的
    pytest_configure／pytest_cmdline_main 執行**之前**就已由原始 args/ini 鎖定
    （見 xdist/remote.py `setup_config()`），conftest 執行期改寫 `config.option.dist`
    對 worker 完全不生效。標記本身在 `--dist worksteal`／`load` 下是完全的 no-op
    （xdist 忽略它），零成本；只有呼叫端顯式傳 `--dist loadgroup` 時才會真正把同群
    項目送去同一個 worker——決定要不要用 loadgroup 是呼叫端（gate_pg() / CI PG job）
    的靜態旗標，不是這裡的執行期判斷。

    🔴 標記迴圈必須排在下面「PG 已啟用即早退」的 `return` **之前**：若排在之後，
    PG 真的在場時（風險最高的那個分支）這段標記邏輯整段不會執行（已用 pytester
    對照驗證：PG 啟用時 marker 完全消失，見 tests/test_conftest_pg_group.py）。

    B2：路徑前綴命中之後**還要**檔案原始碼含 `_PG_SOURCE_INDICATORS`／
    `_PG_CLASS_NAME_RE` 任一指標才真的標記（見上方常數區塊 WHY）；`pg_real`
    marker 一律標記，不受路徑前綴或檔案內容影響（既有行為不變）。
    """
    marker = pytest.mark.xdist_group("pg_serial")
    for item in items:
        # 用 nodeid，不用 str(item.fspath)：_pytest/nodes.py 的 SEP="/" 把
        # Windows 反斜線正規化過，nodeid 保證跨平台皆為 "/" 分隔；fspath 在
        # Windows 上是反斜線，字串前綴比對會全部落空（見根 CLAUDE.md 鐵律三）。
        nodeid = item.nodeid
        is_pg_real = item.get_closest_marker("pg_real") is not None
        in_pg_dir = nodeid.startswith(_PG_GROUP_PATH_PREFIXES)
        if is_pg_real or (in_pg_dir and _path_touches_pg(str(item.path))):
            item.add_marker(marker)

    # ---- 既有邏輯（原封不動，只是現在排在標記迴圈之後）----
    if _resolve_real_pg_dsn() is not None:
        return  # 啟用條件滿足 — 不需 skip
    skip_marker = pytest.mark.skip(
        # 🔴 R83：本 reason 原本只給 PowerShell 形態的配方（`$env:…`），mac/Linux 讀者照抄無效。
        # 這一則 reason 的**全部價值**就是「照著做就能讓它跑起來」，只在一個平台成立等於對另一
        # 半讀者失效——與本檔 `two_platform_env_recipe` 同一個修法，故改用同一支渲染器。
        reason="[ENV-DISABLED] SD_07 pg_real：未啟用 SD07_REAL_PG_E2E_ENABLED=true 或缺 "
               "DSN（PM #2）。【未啟用，非缺件】本機配方（R81 包 F 實測有效）：\n"
               + two_platform_env_recipe("SD07_REAL_PG_E2E_ENABLED", "true")
               + "\n（DSN 由本 conftest 的 PG autodetect 自動注入，通常不必手設）；"
               "再跑 `python tools/seed_kb.py --mock-pg-seed "
               "--pg-dsn <同一個 DSN>` 備妥語料，否則會換到更深的語料缺件閘"
    )
    for item in items:
        if "pg_real" in item.keywords:
            item.add_marker(skip_marker)


# ──────────────────────────────────────────────────────────────
# R44（DEF-101-348 方向①遺漏補完）：[WINDOWS-NATIVE-ONLY] skip 可見度機制
# ──────────────────────────────────────────────────────────────
# R43 已為 tools/tests/（unittest 執行路徑）補上此機制
# （tools/run_root_unittests.py 的 `WINDOWS_NATIVE_SKIP_TAG` /
# `report_windows_native_skips()`），但完全沒有涵蓋 AutoClaude/tests/（pytest
# 執行路徑）——test_perception.py::TestCloseKillsCmdShimGrandchild 正是該機制
# 最初的動機來源（DEF-101-348 質疑的就是這支測試），實作範圍卻漏掉它。
# 本節補上 pytest 對等版：於 `pytest_terminal_summary` 掃描本次 session 的
# skipped 清單，篩出 reason 內含 `[WINDOWS-NATIVE-ONLY]` 標籤者另印一段清單
# （即使 `-q` 也不會被吞掉——terminal summary 一律印出，不受 verbosity 影響）。
WINDOWS_NATIVE_SKIP_TAG = "[WINDOWS-NATIVE-ONLY]"

# R74（PKG-4 E）：**反方向**的對稱標籤。SSOT＝根層 `tools/lib/windows_skip_tags.py`
# （`POSIX_NATIVE_SKIP_TAG`／`MAC_NATIVE_SKIP_TAG`），此處比照上一行 `WINDOWS_NATIVE_
# SKIP_TAG` 的既有慣例各持一份字面值——兩套測試框架 pytest root 不同、本檔刻意不 import
# 根層模組（本檔頭已載明「兩套測試框架不強求共用同一檔案，但邏輯必須一致」）。
# 形態不一致由 `tools/tests/test_platform_neutral_paths.py::TestSkipDirectionAndTagSymmetry`
# 那一組的靜態判準看著：它掃 `AutoClaude/tests` 整棵樹，reason 沒帶標籤的站點會被棘輪擋。
#
# WHY 這一段非加不可：本檔原本只把 `[WINDOWS-NATIVE-ONLY]` 那一批另印成醒目清單，
# 於是在 **Windows 上跑** 時（此機器每天在跑的那一側）真正的覆蓋損失一筆都不會被凸顯
# ——那一批全落在反方向，而反方向此前沒有標籤、沒有摘要、沒有計數。
#
# 🔴 R76 誠實補記（R76-15）：上面那句「非加不可」在 R74~R75 兩輪裡**沒有兌現**——
# 機制加了，但 `AutoClaude/tests` 的 6 個 posix-only 站點 0/6 帶標籤，`non_windows_
# native_skips()` 在 Windows 上恆回空清單 ⇒ 本區塊連續兩輪一行都沒印過，而
# `skip_tag_policy._POSIX_TAG_RATCHET` 把那 6 筆凍結成「可見欠債」讓鎖同時恆綠。
# R76 把 6 筆全補標（棘輪降為 0、並加 shrink-only 天花板擋住「把基線改大」這條出口），
# 同一批測試實測印出 17 行。教訓：**加一個為了看見 X 的機制，若 X 的入口（標籤）沒人
# 補，機制與看著它的鎖會一起沉默**，而沉默的方向永遠是「看起來很乾淨」。
# 本區塊自 R76 起有回歸鎖：`tests/test_conftest_windows_native_skip_report.py` 的
# 反方向兩支（正向＋負向），刪掉本區塊或把標籤篩選改成「全收」都會當場紅。
POSIX_NATIVE_SKIP_TAG = "[POSIX-NATIVE-ONLY]"
MAC_NATIVE_SKIP_TAG = "[MAC-NATIVE-ONLY]"
NON_WINDOWS_SKIP_TAGS = (POSIX_NATIVE_SKIP_TAG, MAC_NATIVE_SKIP_TAG)


def _skip_reason(report) -> str | None:
    """從一則 skipped `TestReport` 取出 reason 文字。

    pytest 對 skip 的 `report.longrepr` 固定是 `(path, lineno, "Skipped: <reason>")`
    三元組（`pytest.mark.skipif` 與 `pytest.skip()` 走同一條 `TestReport.from_item_and_call`
    路徑，格式一致；已用實際跑出的 report 驗證過，非憑印象假設 `_pytest/reports.py`
    行為）。非此形狀（例如 collect error 之類）一律回 None，呼叫端視為「非本機制
    對象」略過，不誤判。
    """
    longrepr = getattr(report, "longrepr", None)
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        return str(longrepr[2])
    return None


def windows_native_skips(terminalreporter) -> list[str]:
    """純函式（無 I/O 副作用）：從 `terminalreporter.stats["skipped"]` 篩出帶
    `[WINDOWS-NATIVE-ONLY]` 標籤者，回傳 nodeid 清單。與 `pytest_terminal_summary`
    的印出副作用分離（比照 tools/run_root_unittests.py::windows_native_skips 同款
    設計：純函式可獨立單元測試，不會因為呼叫它而污染真實終端輸出）。
    """
    tagged: list[str] = []
    for report in terminalreporter.stats.get("skipped", []):
        reason = _skip_reason(report)
        if reason and WINDOWS_NATIVE_SKIP_TAG in reason:
            tagged.append(report.nodeid)
    return tagged


def non_windows_native_skips(terminalreporter) -> list[str]:
    """純函式（無 I/O 副作用，與印出分離，比照 `windows_native_skips`）：篩出帶
    `[POSIX-NATIVE-ONLY]`／`[MAC-NATIVE-ONLY]` 的 skip，回傳 nodeid 清單。"""
    tagged: list[str] = []
    for report in terminalreporter.stats.get("skipped", []):
        reason = _skip_reason(report)
        if reason and any(tag in reason for tag in NON_WINDOWS_SKIP_TAGS):
            tagged.append(report.nodeid)
    return tagged


def pytest_terminal_summary(terminalreporter, exitstatus, config):  # noqa: ARG001
    """在一般 `skipped=N` 摘要之外，另印出「僅原生 Windows 上才具驗證價值」的
    skip 清單（R44，DEF-101-348 方向①補完；對等
    tools/run_root_unittests.py::report_windows_native_skips()）。刻意不用
    emoji（✅/❌/⚠️）——`tools/_stdio_utf8.py` 記載的 DEF-101-069 landmine：
    Windows 非 UTF-8 終端印 emoji 會直接 UnicodeEncodeError 崩潰，而
    `terminalreporter` 底層 TerminalWriter 未做這層保護，用純 ASCII 分隔線
    （`write_sep`）換取同等「不會被淹沒在 -q 摘要裡」的醒目效果更安全。
    """
    tagged_ids = windows_native_skips(terminalreporter)
    if tagged_ids:
        terminalreporter.write_sep("=", "WINDOWS-NATIVE-ONLY SKIPS (未在原生 Windows 環境驗證)")
        terminalreporter.write_line(
            f"{len(tagged_ids)} 個 Windows 專屬測試本次「未在原生 Windows 環境驗證」"
            f"（非一般 skip，見 DEF-101-348/R44）："
        )
        for node_id in tagged_ids:
            terminalreporter.write_line(f"  - {node_id}")
    posix_ids = non_windows_native_skips(terminalreporter)
    if posix_ids:
        # 🔴 R82 包 A2（DOC-01）：平台名由 `sys.platform` 動態組字，不得寫死。
        # 修前逐字是「本次跑在 Windows 上失去的覆蓋」，而 2026-08-05 那次真的執行過的
        # macOS CI 輸出裡照樣印著這句話（`gh run view 31021778241 --log` 實測）——
        # 標題騙人與「機制沉默」是同一族失效，只是方向相反：它讓 macOS 上的讀者以為
        # 這一段與自己無關，於是那一側的覆蓋損失同樣沒有人看。
        terminalreporter.write_sep(
            "=", f"POSIX/MAC-NATIVE-ONLY SKIPS (本次跑在 {sys.platform} 上失去的覆蓋)")
        terminalreporter.write_line(
            f"{len(posix_ids)} 個他平台專屬測試本次「因為跑在 {sys.platform} 上而沒跑」"
            f"（R74／PKG-4 E：反方向的覆蓋損失此前無任何標籤／摘要／計數）："
        )
        for node_id in posix_ids:
            terminalreporter.write_line(f"  - {node_id}")
    # R79 收輪：**剖面標記**——把「這次是在有沒有 PG 的條件下跑的」寫進輸出本身。
    # 消費者＝`local_ci_gate.py --census-only`（push 通道與 CI 用它判 skip 分群天花板）。
    # 它讀的是別的行程留下的 log，而 conftest 注入的 DSN 只存在於 **pytest 這個行程**的
    # env 裡，不會傳給任何父行程 ⇒ 只有這裡說得準，就必須由這裡寫下來。標記字串由
    # local_ci_gate 產生（唯一真相源），本檔不自己拼；載不到就不印——`--census-only`
    # 會因為找不到標記而 fail-loud，那正確：剖面量不到時任何天花板比較都沒有意義。
    try:
        gate = _local_ci_gate()
    except Exception:  # noqa: BLE001 — 印摘要不得有能力弄垮 session（同 pytest_configure）
        gate = None
    in_effect = False
    if gate is not None:
        in_effect = gate.pg_dsn_in_effect()
        terminalreporter.write_line(gate.pg_marker_line(in_effect))
    if _PG_AUTODETECT_NOTE:
        terminalreporter.write_line(f"[PG autodetect] {_PG_AUTODETECT_NOTE}")
    # 🔴 R84 包 W5（QA-01／QA-02）：上面那一行 `[PG autodetect]` 是**一行 -q 摘要裡的一行**，
    # 而它承載的是「這次為什麼有 97 支 PG 測試沒跑」這種等級的事實。兩種情況要醒目：
    #   ① 剎車④（容器在、DB 沒 migrate）——修法可貼，但它與「完全沒起 PG」在使用者眼裡
    #      幾乎一樣（都只是 skip 沒少），差別只寫在這一行裡 ⇒ 用 `write_sep` 讓它跳出來。
    #   ② 標記與理由互斥——那代表剖面標記本身不可信，而下游 `--census-only` 會拿它挑天花板。
    # 沿用本函式既有的「不用 emoji」紀律（DEF-101-069：非 UTF-8 終端印 emoji 會直接崩）。
    if gate is not None and _PG_AUTODETECT_NOTE:
        hint = gate.pg_repair_hint(_PG_AUTODETECT_NOTE)
        clash = gate.profile_marker_contradiction(in_effect, _PG_AUTODETECT_NOTE)
        for headline, body in (("PG NOT MIGRATED (container up is not enough)", hint),
                               ("PG PROFILE MARKER CONTRADICTS AUTODETECT", clash)):
            if body:
                terminalreporter.write_sep("=", headline)
                terminalreporter.write_line(body)


# ─────────────────────────────────────────────────────────────
# R88／DEF-200-110：引擎測試**不得**讀開發機的真實額度快取
# ─────────────────────────────────────────────────────────────
# 立案（本輪實測，非假想）：`tests/helpers/test_fixtures.py::TestMakeService::
# test_full_run_fail_escalates` 在本機轉紅，斷言 `result.escalated` 實得 False、
# `reason='halted'`、`peak_token_pct=0.0`。`peak_token_pct` 是 0 ⇒ **不是** context 水位
# 造成的 halt。真因：`FileQuotaMeterAdapter` 的預設路徑是
# `tempfile.gettempdir()/autosdd_quota.json`，那正是**護欄層寫的活體快取**；當回合該檔
# 內容逐字為 `extra_usage 100.0 / spend 100.0`（月度支出上限撞頂，沒有 reset 可以等），
# 而 `read_worst_pct()` 取的就是水位最高那一軸 ⇒ TokenGuard 每一步都 HALT。
#
# 🔴 這是**測試不密封**，不是引擎判錯：production 端「額度 100% ⇒ halt」是設計行為。
# 病在於一支驗證「評估失敗 + max_retries=0 ⇒ escalated」的測試，其結果被開發者帳號的
# 計費狀態決定——帳號健康時綠、撞上限時紅，而失敗訊息（`assert False`）一個字都不會提到
# 額度。這與本 repo 反覆判過的形態同型：**失效的表徵與被測邏輯無關**。
#
# 🔴 射程刻意收在「預設路徑」這一格：顯式傳入 `path=` 的測試（例如契約測試自己造一份
# 快取去驗解析）完全不受影響，因為那些測試的受測對象**就是**讀取行為本身。改
# `tempfile.gettempdir` 會波及同一個行程裡所有用到暫存目錄的東西（那是全域副作用），
# 故只換這一個類別的預設值。
@pytest.fixture(autouse=True)
def _hermetic_quota_cache(monkeypatch, tmp_path_factory):
    from autoclaude.infra.adapters.file_quota_meter import FileQuotaMeterAdapter

    isolated = tmp_path_factory.mktemp("quota_iso") / "autosdd_quota.json"
    original = FileQuotaMeterAdapter.__init__

    def _init(self, path=None, *args, **kwargs):
        original(self, path if path is not None else str(isolated), *args, **kwargs)

    monkeypatch.setattr(FileQuotaMeterAdapter, "__init__", _init)


# ──────────────────────────────────────────────────────────────
# 測試不密封（同 `_hermetic_quota_cache` 家族）：「出廠預設」測試被本機 `.env` 決定
# ──────────────────────────────────────────────────────────────
# `autoclaude/utils/config.py::_quota_env` 在環境變數缺席時依序讀三份檔（四層鏈的檔案層）：
# `AutoClaude/.env`、`<repo 根>/.env`（兩份皆不入庫）、`<repo 根>/env.shared`（入庫、跨機共用）。
# 上方 `pytest_configure` 只 pop 了 `AUTOSDD_QUOTA_*` 的**環境變數**，沒擋住這條**檔案**路徑：
# 開發機的 `.env`（或 `env.shared` 的共享決策）把 `AUTOSDD_QUOTA_HALT_PCT` 調離出廠 95 之後，
# 驗「出廠預設 95」與「引擎↔harness 對同一份快取同一個判定」的測試就因機器而紅；
# 沒有 `.env` 的 CI 在 `.env` 那條路徑上仍綠，失敗訊息也只會說 `98.0 != 95.0`、不提任何檔案。
# 引擎唯一的檔案讀取點是 `_ENV_FILES`（三個檔一併導向 `()`）；harness 側的 `policy_env()`
# 在本測試樹沒有呼叫點（parity 比的是 harness 的 `DEFAULT_POLICY` 字面預設），故只需導向這一個。
# 需要驗「檔案真的生效」的測試自己 `monkeypatch.setattr(cfgmod, "_ENV_FILES", ...)`，
# 它們在本 fixture 之後才施作，照舊生效。
# 鎖：`tests/test_conftest_quota_env_isolation.py::TestEnvFilesAreNotReadInTests`。
@pytest.fixture(autouse=True)
def _hermetic_env_files(monkeypatch):
    from autoclaude.utils import config

    monkeypatch.setattr(config, "_ENV_FILES", ())


# ──────────────────────────────────────────────────────────────
# 同家族（DEF-200-355／517）：呼叫端殼層的 `ALLOW_PERMISSION_BYPASS` 決定測試結果
# ──────────────────────────────────────────────────────────────
# PRD §6.1 不變式 8（`boot_self_check.permission_bypass_verdict`）讀**行程環境**的該旗標：
# 旗標為 true 而偵測不到容器即拒絕啟動。開發者殼層若 export 它，只驗磁碟空間的
# `test_r100_boot_self_check.py::test_g10_*` 會多出一條問題而紅（實測 2 failed）。要驗旗標行為的
# 測試在測試內自己 setenv／傳 environ，它們在本 fixture 之後才施作，照舊生效。
# 鎖：`tests/test_conftest_quota_env_isolation.py::TestPermissionBypassFlagIsNotLeakedIntoTests`。
@pytest.fixture(autouse=True)
def _hermetic_permission_bypass_flag(monkeypatch):
    from autoclaude.execution.boot_self_check import ALLOW_BYPASS_ENV

    monkeypatch.delenv(ALLOW_BYPASS_ENV, raising=False)


# ──────────────────────────────────────────────────────────────
# 同家族（ARCH-01）：操作者殼層 export 的 `AUTOCLAUDE_EXTERNAL_RESUME_CMD` 不得漏進測試
# ──────────────────────────────────────────────────────────────
# 引擎拒絕長睡（`external_resume_required`）時會呼叫該變數指的外部續跑指令；漏進測試＝每一支走到
# 拒絕路徑的測試都會**真的掛一個排程**（不只結果被機器決定，還有副作用）。需要驗交棒的測試在測試內
# 自己 patch.dict 設值，它們在本 fixture 之後才施作，照舊生效。
# 鎖（含 `--noconftest` 對照組）：tests/core/test_auto_resume_external_resume_cmd.py::
# TestTheOperatorsShellVariableNeverLeaksIntoTheTestRun。
@pytest.fixture(autouse=True)
def _hermetic_external_resume_cmd(monkeypatch):
    from autoclaude.core.services.external_resume import EXTERNAL_RESUME_CMD_ENV

    monkeypatch.delenv(EXTERNAL_RESUME_CMD_ENV, raising=False)


# ──────────────────────────────────────────────────────────────
# 同家族（R217 RV-WP35／REQ-WP-62）：`AppConfig.checkpoint_dir` 預設是相對路徑 "checkpoints"，
# 測試 cwd＝AutoClaude/ ⇒ 全套每跑一次就把 escalation_*.md、evolved*.checkpoint.json*、
# failure_knowledge_base.jsonl、goal_progress.jsonl 等寫進**真的** AutoClaude/checkpoints/（實測
# 每次全套 +7～10 檔；那是 nightly 與開發機的真實執行目錄，不是測試場）。把出廠預設改指 tmp；
# 顯式傳 checkpoint_dir 的測試不受影響。
# 鎖：tests/test_r217_f1_product_defects.py::TestDefaultCheckpointDirIsHermetic。
@pytest.fixture(autouse=True)
def _hermetic_default_checkpoint_dir(tmp_path_factory):
    from autoclaude.utils.config import AppConfig

    field = AppConfig.model_fields["checkpoint_dir"]
    original = field.default
    field.default = str(tmp_path_factory.mktemp("ckpt_iso"))
    AppConfig.model_rebuild(force=True)
    try:
        yield
    finally:
        field.default = original
        AppConfig.model_rebuild(force=True)


# ──────────────────────────────────────────────────────────────
# 同家族（improving_115／ADR-XPLAT-016 §7.1）：開發機殼層 export 的 `SDD_PROJECT` 不得漏進測試
# ──────────────────────────────────────────────────────────────
# SddToPlaybookAdapter 在**建構時**讀 `SDD_PROJECT` 選 FSM 狀態檔。在 SDD session 的殼層（匯出它是
# 常態）跑測試時，所有「單檔、無專案鍵」的凍結閘測試會改去找 `FSM-STATE-<那個專案>.yaml` 而紅，失敗
# 訊息只說「找不到專案」、不提環境變數。要驗專案鍵行為的測試在測試內自己 setenv／傳 fsm_project，
# 它們在本 fixture 之後才施作，照舊生效。
# 鎖（含 `--noconftest` 對照組）：tests/infra/test_sdd_frozen_gate.py::
# TestSddProjectEnvIsHermeticInTests。
@pytest.fixture(autouse=True)
def _hermetic_sdd_project_env(monkeypatch):
    from autoclaude.infra.adapters._sdd_frozen_gate import SDD_PROJECT_ENV

    monkeypatch.delenv(SDD_PROJECT_ENV, raising=False)


# ──────────────────────────────────────────────────────────────
# B1（DEF-200-274 系列後續）：接 根層 tools/lib/cpu_budget.py 的實體核心預算
# ──────────────────────────────────────────────────────────────
# 立案：本檔 `pyproject.toml` 的 `addopts` 對任何呼叫端都帶 `-n auto`，而 xdist 內建的
# `auto` 演算法用**邏輯核心數**——四方審查 SD 實測 i5-14600K（14 實體核／20 邏輯核）
# 在 9／14／19 worker 下全套皆約 70s（同機真因是 `pg_serial` 群組序列化，另見 B2），
# 但 `cpu_budget.py` 檔頭記載的校準點是「互動環境用實體核心 -1」，邏輯核心數只在
# headless（CI）情境才是對的預算。本 hook 讓**任何**呼叫端（開發者直呼／
# local_ci_gate.py／pre-push）一視同仁吃到同一把尺，而不必逐一在呼叫端加
# `-n <N>` 字面（那樣每個呼叫端各自維護一份數字，正是本 repo 最常復發的缺陷形態）。
#
# 消費方式刻意只走 **CLI 契約**（subprocess 呼叫 `cpu_budget.py --legs 1`），不
# import 根層 `tools/`：`.importlinter` 的 no-harness-import 契約射程雖不含
# `tests/conftest.py`，但套件仍可能被獨立安裝（沒有 monorepo 根層 `tools/`）——那種
# 情境下 `path.exists()` 為 False，必須靜默退回 xdist 預設，不得讓 collection 崩潰。
_CPU_BUDGET_PATH = Path(__file__).resolve().parents[2] / "tools" / "lib" / "cpu_budget.py"

#: `pytest_xdist_auto_num_workers` 的量測結果來源，供 `pytest_sessionstart` 印給人看。
_CPU_BUDGET_SOURCE_NOTE: str | None = None


def _positive_int(value: str | None) -> int | None:
    """把字串解析成正整數；空值／非數字／非正數一律回 None（純函式）。"""
    if not value:
        return None
    try:
        n = int(value.strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _cpu_budget_workers(env, path: Path, runner) -> int | None:
    """純函式：決定 xdist `-n auto` 的 worker 數。`runner` 可注入假物件以利單元測試
    （簽章比照 `subprocess.run`：以 `runner(argv, **kwargs)` 呼叫並讀回傳值的
    `.stdout`），呼叫端在正式路徑一律傳入 `subprocess.run` 本身。

    優先序：
      ① `PYTEST_XDIST_AUTO_NUM_WORKERS` 為正整數 ⇒ 直接採用（尊重廣播／手動覆寫）；
      ② `path`（`tools/lib/cpu_budget.py`）不存在 ⇒ None（套件獨立安裝情境，
         fail-open 交還 xdist 預設）；
      ③ 呼叫 `runner` 取得 `cpu_budget.py --legs 1` 的 stdout，為正整數才採用；
      ④ 任何例外／逾時／非正整數輸出 ⇒ None（fail-open——本函式失敗不得有能力
         弄垮整個 pytest session，同本檔一貫紀律，見 `pytest_configure` 第 ⑤ 條）。
    """
    override = _positive_int(env.get("PYTEST_XDIST_AUTO_NUM_WORKERS"))
    if override is not None:
        return override
    if not path.exists():
        return None
    try:
        result = runner(
            [sys.executable, str(path), "--legs", "1"],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        return _positive_int(result.stdout)
    except Exception:  # noqa: BLE001 — fail-open，見上方 ④
        return None


@pytest.hookimpl(optionalhook=True)  # 🔴 必須有：`-p no:xdist` 下 hookspec 不存在，pluggy
# check_pending() 會對非 optional 的未知 hookimpl 拋 PluginValidationError ⇒ INTERNALERROR
# rc=3（複審 ARCH-P1-01／SA-NEW-01 實測，gate_pg()／gate_pytest() 非預設分支整批中斷）。
def pytest_xdist_auto_num_workers(config):  # noqa: ARG001
    """xdist newhook（`firstresult=True`，僅 `-n auto` 時被呼叫）：回傳
    `cpu_budget.py` 算出的 worker 數；回傳 `None` 即交還 xdist 內建預設。conftest
    的 hook 實作先於 xdist 內建版本被呼叫，回傳非 `None` 值即被採用（xdist 官方
    newhooks 文件記載的 firstresult 語意）。
    """
    global _CPU_BUDGET_SOURCE_NOTE
    workers = _cpu_budget_workers(os.environ, _CPU_BUDGET_PATH, subprocess.run)
    if _positive_int(os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS")) is not None:
        source = "env"
    elif workers is not None:
        source = "cpu_budget"
    else:
        source = "xdist-default"
    shown = workers if workers is not None else "<xdist-default>"
    _CPU_BUDGET_SOURCE_NOTE = f"[cpu_budget] xdist workers={shown} source={source}"
    return workers


def pytest_sessionstart(session):
    """controller 端印一行 `[cpu_budget] xdist workers=<N> source=<...>`
    （B1 可觀測性；`write_line` 不受 `-q` 抑制，比照本檔既有 `pytest_terminal_summary`
    的印法）。

    只在 controller 端（非 xdist worker）且 xdist 外掛確實已載入時印；`-p no:xdist`
    或非 `-n auto` 呼叫（`pytest_xdist_auto_num_workers` 未被 xdist 觸發）時安靜跳過
    ——沒有東西可印，硬印一行「xdist-default」只會誤導讀者以為本機制介入了。
    """
    config = session.config
    if hasattr(config, "workerinput"):
        return  # worker 端：這件事只在 controller 有意義
    if not config.pluginmanager.hasplugin("xdist"):
        return  # -p no:xdist：本 hook 不會被 xdist 呼叫，印了也是誤導
    if _CPU_BUDGET_SOURCE_NOTE is None:
        return  # 非 `-n auto`（例如顯式 `-n 3`）：xdist 未呼叫上面那支 hook
    terminalreporter = config.pluginmanager.getplugin("terminalreporter")
    if terminalreporter is not None:
        terminalreporter.write_line(_CPU_BUDGET_SOURCE_NOTE)


# ──────────────────────────────────────────────────────────────
# 2026-09-20（DEF-200-348）：`pytest_xdist_auto_num_workers` 的回傳值只是
# 「建議」worker 數——使用者仍可能用 `-n <N>` 直接蓋過，此時該 hook 根本不會被 xdist
# 呼叫，`_CPU_BUDGET_SOURCE_NOTE` 也就無從得知「node 真的起了幾個」。`created: N/N
# workers` 這行事實只有 `-v` 才印得出來，一般 `-q` CI 呼叫端看不到。本段補上 xdist
# newhooks 的 `pytest_xdist_setupnodes`（controller 端在建立任何 worker node **之前**
# 呼叫一次，`specs` 是即將建立的 node 規格序列，`len(specs)` 即 xdist 真正打算起的
# node 數）——與 `pytest_xdist_auto_num_workers` 同一顆「成功路徑可稽核」訴求，不同
# 觀測點（一個是「算出多少」，一個是「真的起了多少」）。
# ──────────────────────────────────────────────────────────────
def _nodes_confirmed_line(n: int) -> str:
    """純函式：組出 xdist controller 端『node 數已確認』的一行輸出字串。"""
    return f"[cpu_budget] xdist nodes confirmed={n}"


# 🔴 下面 `optionalhook=True` 必須有：同上方 `pytest_xdist_auto_num_workers` 的既有
# 紀律，`-p no:xdist` 下這個 hookspec 不存在，缺了它會在 `-p no:xdist -o addopts=`
# 呼叫形態下讓 pluggy 對未知 hookimpl 拋 PluginValidationError ⇒ INTERNALERROR。
@pytest.hookimpl(optionalhook=True)
def pytest_xdist_setupnodes(config, specs):
    """controller 端印一行 `[cpu_budget] xdist nodes confirmed=<N>`（B1 可觀測性延伸；
    印法比照上面 `pytest_sessionstart` 既有寫法）。本 hook 由 xdist 在**建立任何 worker
    node 之前**呼叫，且只會在 controller 端存在（worker 尚未建立，天生不需要
    `workerinput` 判準）；未啟用平行（無 `-n`／`-n 0`）時 xdist 不會建立 DSession，
    本 hook 也就不會被呼叫，安靜地什麼都不印。
    """
    terminalreporter = config.pluginmanager.getplugin("terminalreporter")
    if terminalreporter is not None:
        terminalreporter.write_line(_nodes_confirmed_line(len(specs)))
