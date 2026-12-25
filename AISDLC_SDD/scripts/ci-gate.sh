#!/usr/bin/env bash
# AISDLC-SDD — 本機 CI 閘門（push 前必過）。
#
# 單一真相源：monorepo 根層 .github/workflows/aisdlc-sdd-ci.yml、docker-compose
# ci-runner、pre-push hook、act 一律呼叫本腳本，確保「地端 = ubuntu-latest」跑同一組檢查。
#
# 用法：
#   bash scripts/ci-gate.sh              # 離線閘門（pytest 含 offline reachability + arch_fitness）
#   bash scripts/ci-gate.sh --full-tlc   # 另跑五軌 TLA+/TLC（需 Java + tla2tools.jar）
#   SDD_RUN_TLC=1 bash scripts/ci-gate.sh
#   SDD_FW_VERSION=AISDLC_SDD_v0.04 bash scripts/ci-gate.sh   # 只測指定單一版本（debug）
#   SDD_GATE_DRY_RUN=1 bash scripts/ci-gate.sh                # 僅印出將測版本清單即離開（測試用）
#
# Exit：0 全過；非 0 任一硬閘門失敗（arch_fitness structural fail 視為失敗，
#       advisory warn 不阻擋，與 nightly-strict 同語意）。
#
# DEF-03-001（P2）修復 — 雙軌版本閘門：
#   過去 FW_DIR 寫死 AISDLC_SDD_v0.01 → 官方閘門永遠只測凍結基線，實際承載框架
#   演化的 v0.02+（EVOLUTION_LOG 自述「可修改版本」）從不進官方 CI/pre-push，與
#   「地端 = CI = ubuntu-latest 同一組檢查」初衷相違。本腳本改為對「凍結基線 v0.01
#   + 自動偵測之最新演化版」雙軌各跑一次完整閘門，使最新版恆納入官方閘門覆蓋。
set -euo pipefail

# 強制 Python 子程序統一 UTF-8（對齊 AutoClaude tools/local_ci_gate.sh 同名設定）：
# macOS/Linux 無害；Windows git-bash 下防 zh-TW cp950 UnicodeDecodeError。
export PYTHONUTF8=1

# ── pytest 收斂數下限鎖（DEF-101-386 collection-floor lock）─────────────────
# 先例：tools/run_root_unittests.py:37 的 MIN_TESTS——目錄/pattern 打字或誤增
# conftest skip-all 會讓套件靜默縮小、其餘閘門仍全綠，此為與該類失敗同構的
# 缺口（本腳本三套 pytest 過去皆無此鎖）。下方 PASSED/INFRA_PASSED 算出後即
# 檢查；下限留有餘裕（非緊貼實測值，避免良性 collection-order/parametrization
# 噪聲觸發假紅）。往後每輪只可把下限「往上棘輪」，往下調整僅限伴隨蓄意刪測試。
MIN_TESTS_FROZEN=1470   # R59 重釘（R47 為 1400）。實測 v0.01=1478，留 8 餘裕吸收
                        # docker daemon 停用的 −3（見 ONBOARDING §7 差異歸因表）
MIN_TESTS_LATEST=2242   # 🔴 整合輪 115／S-13 重釘（原值 1650＝R47 二審修復後實測 1729 留 ~79 餘裕；
                        # 此後測試一路長到 1979，餘裕膨脹到 329＝可靜默蒸發 329 支仍全綠，而全 repo
                        # 沒有任何機械物守這個下限的新鮮度）。重釘紀律＝「實測 − 8」：本輪 Windows 實測
                        # 2140（＝1979＋5 支在 Windows 由恆 skip 轉為執行〔S-16 的 `_dead_pid` 可攜寫法〕
                        # ＋156 支本輪新測試），留 8 餘裕吸收跨平台 ±1 漂移與 docker daemon 停用的 −3。
                        # 那 5 支 mac／linux 本來就計入，故 mac／linux 欄預期比 Windows 欄低約 2（推算、
                        # 非實測；收輪由 `sync_onboarding_baselines.py --write --with-slow` 以真機回填）。
                        # 守新鮮度的機械物：AISDLC_SDD/scripts/tests/test_ci_gate_floor_freshness.py
                        # 🔴 P1 輪重釘 2132→2242（同紀律＝實測 − 8）：FSM 回邊 RELEASE_READY→IMPLEMENTATION
                        # ／spec-refreeze ／R-9.15 納入 RELEASE_READY 共 +101 後 Windows 實測 2250（此前 2149）。
MIN_TESTS_SHARED=375    # 🔴 整合輪 115／S-13 重釘（原值 240＝R59 重釘，其註解記：R49 的 190 對實測 248
                        # 比值 1.305 已越過根層 tools/run_root_unittests.py 自訂的 RATCHET_STALE_RATIO=1.25
                        # 紅線，故依 Rule 7「兩套相反政策要擇一」對齊根層 ratchet 精神重釘為 240）。
                        # 體檢實測 240 對 373 比值 1.554，**又越過同一條紅線**（可靜默蒸發約 130 支仍全綠）。
                        # 重釘紀律＝「實測 − 8」：本輪實測 383（373＋本輪新增 10 支，即上列守護測試自己），
                        # 留 8 餘裕吸收跨平台 ±1 漂移。守新鮮度的機械物同上。

# 🔴 R68：載具守門。macOS 預設 shell 是 zsh，`zsh scripts/ci-gate.sh` 下
# ${BASH_SOURCE[0]} 未定義（zsh: parameter not set）→ REPO_ROOT/dot-source 全解錯，
# 使用者拿到的是與事實相反的診斷訊息。fail-loud 一行勝過整串錯誤級聯。
[ -n "${BASH_VERSION:-}" ] || {
  echo "❌ 本腳本需以 bash 執行：bash scripts/ci-gate.sh（macOS 預設 zsh 不支援 BASH_SOURCE）" >&2
  exit 2
}

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# R43 Scan-B（DEF-101-353）：WindowsApps 空殼排除 guard（純函式定義，無副作用）；
# 比照既有 scripts/install-hooks.sh 同款跨子專案 dot-source monorepo 根層
# tools/lib/*.sh 慣例（該檔第 17 行 source git_hooks_install_common.sh）。
# 🔴 R68：source 失敗改為硬錯——guard 檔被改名/移位時，原本「. 失敗仍照跑」會讓
# WindowsApps 空殼防護靜默消失（fail-open），無人知曉。
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/../../tools/lib/windowsapps_guard.sh" || {
  echo "❌ 無法載入 tools/lib/windowsapps_guard.sh（WindowsApps 空殼防護缺席）" >&2
  exit 2
}

# python 缺席 fail-loud（R14 SCAN-SH-1）：現代 macOS 乾淨 PATH 只有 python3 沒有
# python，未啟 venv 直跑時下方的 LATEST 解析會收到 127（command not found），而 127
# 一旦被當成「無演化版」處理，就是 dry-run 假綠、非 dry-run 雙軌閘門靜默降為單軌
# v0.01（下方 R74 的退出碼分級是第二道；本守門讓最常見的那條路連分級都不用走）。
# 與姊妹腳本（tools/integration_gate.sh / AutoClaude/tools/local_ci_gate.sh）同款守門。
# 🔴 DEF-200-315（2026-09-19 掌舵者裁決）：訂正上述協議——單一 .venv 設計下互動式
# 入口一律優先釘死 monorepo 根層 .venv（`${REPO_ROOT}/..`），不再只檢查 PATH 上有
# 沒有 python；改呼叫 `pick_repo_python`（tools/lib/windowsapps_guard.sh 同檔
# SSOT，只在 CI／逃生口才落回 PATH 候選）。`PY` 取代下方全部執行用裸 `python`。
PY="$(pick_repo_python "${REPO_ROOT}/..")" || exit 1

# ── 版本解析（DEF-03-001 雙軌；R10 DEF-101-133 改走 SSOT）───────────────────
FROZEN_BASELINE="AISDLC_SDD_v0.01"   # 凍結基線：恆測，回歸防護
# 自動偵測最新演化版：委派 scripts/sdd_version.py（LATEST 解析單一真相源）。
# 歷史：原三重 glob `ls -d ... | sort -V | tail -1`（DEF-19-002/DEF-43-003 演進）尾端未錨定
# 且掃磁碟非 git tracked——`AISDLC_SDD_v0.30.bak`、檔總管複製品「v0.30 - Copy」、未 commit
# 手動複製目錄都會被選成 LATEST，閘門綠燈實為測錯樹（R10 ARCH-3 實測重現）。SSOT 語意：
# git tracked（含 index）＋完整錨定 `^AISDLC_SDD_v\d+\.\d+$`＋(major,minor) 數值取最大。
# ── 退出碼分級（R74）─────────────────────────────────────────────────────────
# 🔴 為何不能一律容忍：本行過去把 resolver 的**所有**非零退出碼一併抹平，於是
#    126（存在但不可執行／權限）、127（PATH 上的 python 消失）、2（腳本檔不存在，
#    或 argparse 拒絕參數）這些「resolver 根本沒跑起來」的情境，全部被讀成「這個
#    repo 沒有演化版」→ 閘門降為只測凍結基線 v0.01 **且 rc=0**。閘門靜默降級是最
#    危險的一類缺陷，因為它回報綠：使用者拿到「✅ 全數通過」，而 LATEST 軌（真正
#    承載框架演化的那一軌）與其後全部硬閘一次都沒跑。上方的 python 缺席守門只覆蓋
#    「PATH 上沒有 python」這一種，攔不到 126/2 這些「有 python、但呼叫本身壞了」。
# 唯一容忍的是 rc=1 ——`scripts/sdd_version.py` 的 main() 只有「找不到任何版本目錄」
#    這一條回 1，正是下方降軌警示要可見化的那個合法情境（空 → 僅測凍結基線；
#    resolver 自己的 stderr 警告直通 console 不吞）。
# `set +e`／`set -e` 成對包夾：檔頭 `set -e` 下 `VAR="$(cmd)"` 失敗即整檔中止，取不到
#    rc 做分級；手法沿用本檔下方 arch_fitness 取 `AF_CODE` 的既有寫法（Rule 11）。
set +e
LATEST="$("$PY" "${REPO_ROOT}/scripts/sdd_version.py")"
_LATEST_RC=$?
set -e
if [[ "${_LATEST_RC}" -ne 0 && "${_LATEST_RC}" -ne 1 ]]; then
  echo "::error:: LATEST 解析器異常退出（rc=${_LATEST_RC}）— 這不是「沒有演化版」（那是 rc=1），而是 resolver 沒能正常執行（126＝存在但不可執行／權限、127＝找不到直譯器、2＝腳本缺失或參數錯）。閘門拒絕靜默降級為只測凍結基線 ${FROZEN_BASELINE}：LATEST 軌與其後全部硬閘都不會跑，卻會回報綠。修法：確認 venv 已啟用且 ${REPO_ROOT}/scripts/sdd_version.py 可執行" >&2
  exit 1
fi

FW_VERSIONS=("${FROZEN_BASELINE}")
if [[ -n "${LATEST}" && "${LATEST}" != "${FROZEN_BASELINE}" ]]; then
  FW_VERSIONS+=("${LATEST}")   # 最新演化版：使演化版恆納入官方閘門
fi

# 可選覆寫：SDD_FW_VERSION 指定單一版本（debug / 二分定位用），跳過雙軌
if [[ -n "${SDD_FW_VERSION:-}" ]]; then
  FW_VERSIONS=("${SDD_FW_VERSION}")
fi

# 降軌警示置於 FW_VERSIONS 定案後（R14 一審 SD-R14-REV-1：若先印再被 SDD_FW_VERSION
# 覆寫，會出現「警示說僅測基線、實際測覆寫版」的誤導）；覆寫時不警示。
if [[ -z "${LATEST}" && -z "${SDD_FW_VERSION:-}" ]]; then
  echo "⚠️ LATEST 解析為空（resolver 失敗或無演化版目錄）— 本次僅測凍結基線 ${FROZEN_BASELINE}" >&2
fi

# dry-run：僅印出將測版本即離開（供 test_ci_gate_version_resolution.py 鎖定解析邏輯）
if [[ "${SDD_GATE_DRY_RUN:-0}" == "1" ]]; then
  echo "SDD_GATE_VERSIONS=${FW_VERSIONS[*]}"
  exit 0
fi

# 🔴 R68 argv fail-loud：原本只做 `[[ "${1:-}" == "--full-tlc" ]]` 精確等值，全檔對
# 其餘 argv 零驗證——`--fulltlac` 這種 typo 會**靜默降級成「不跑 TLC」卻仍印
# 「✅ 本機 CI 閘門全數通過」rc=0**（實測重現）。宣稱跑了五軌 TLA+/TLC 而其實沒跑，
# 是最壞的一種假綠。未知旗標一律 usage + exit 2。
_usage() {
  cat >&2 <<'USAGE'
用法：bash scripts/ci-gate.sh [--full-tlc]
  --full-tlc   另跑五軌 TLA+/TLC 形式化驗證（需 Java + tla2tools.jar）
  -h, --help   顯示本說明
環境變數：SDD_RUN_TLC=1（等同 --full-tlc）、SDD_FW_VERSION=<版本目錄>（只測單一版本）、
          SDD_GATE_DRY_RUN=1（僅印將測版本清單即離開）
USAGE
}
FULL_TLC=0
for _arg in "$@"; do
  case "${_arg}" in
    --full-tlc) FULL_TLC=1 ;;
    -h|--help)  _usage; exit 0 ;;
    *)          echo "❌ 未知旗標：${_arg}" >&2; _usage; exit 2 ;;
  esac
done
if [[ "${SDD_RUN_TLC:-0}" == "1" ]]; then
  FULL_TLC=1
fi

# ── 逐軌計數累積（DEF-06-001 取證友善性）──────────────────────────────────
# 收斂時彙整成單行 `vX:N passed`，使單次輸出即自證逐軌結果，免審計捲動截斷輸出。
GATE_SUMMARY=()

# ── 單一版本閘門（雙軌共用）───────────────────────────────────────────────
# 非綠守衛（APD §21.12 十一）要求紅時印失敗名、綠時印通過名、略過逐支印名：`-r` 單給 `s` 會蓋掉
# pytest 預設的 `fE`，紅了不印是哪一支；略過預設合併成 `SKIPPED [n] 檔:行`，看不出是哪一支
# （`--no-fold-skipped`；下面的 skip 普查兩種寫法都認）。這兩樣只在 GitHub 上印，本機不被幾千行淹掉。
PYTEST_P=""
if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then PYTEST_P="p --no-fold-skipped"; fi

run_gate_for_version() {
  local VER="$1"
  local FW_DIR="${REPO_ROOT}/${VER}"
  if [[ ! -d "${FW_DIR}" ]]; then
    echo "::error:: 版本目錄不存在：${FW_DIR}"
    exit 1
  fi
  echo "############## CI 閘門：${VER} ##############"
  cd "${FW_DIR}"

  echo "==> [1/3] 離線測試套件 pytest -m 'not chaos'（全套，含 offline reachability BFS）"
  # tee 保留串流到 console；set -o pipefail 確保 pytest 失敗（非零）時此處即中止，
  # 收斂彙總絕不會在任一軌紅燈時印出（硬閘語意不變）。
  local PYTEST_LOG
  # mktemp 一律帶模板：BSD/macOS 的 mktemp **沒有**預設模板，裸 mktemp 即 usage error。
  # 🔴 R82 MAC-01 訂正：本行原本寫「repo 對 BSD mktemp 是否需模板存在兩套假設（實測現代
  #   macOS 皆可…）」，而 tools/macos_smoke_local.sh:133-134 逐字宣告的是「BSD mktemp
  #   必須帶模板」——同一件事在 repo 內有兩份**互斥**宣稱，真值只有一個。那句「實測」在
  #   repo 內找不到任何可重跑的取證位置（無輪號、無指令、無 log），故不予保留；收斂成
  #   「一律帶模板」——它在兩種假設下都正確，且已是 repo 內其餘站點的既有寫法。
  PYTEST_LOG="$(mktemp "${TMPDIR:-/tmp}/ci_gate_pytest.XXXXXX")"
  # `-rs`（R59 ARCH-R59-01）：skip 理由必須可見，不得只併成一個數字。DEF-101-510 只把
  # 這件事補在根層 unittest runner；pytest 面本來就內建 `-rs`，本 repo 卻從未開。
  # DEF-101-515 需人工考古才解釋得出 v0.30 −4 的兩支平台硬排除，根因即此。
  # 對計數無影響：pytest_passed_count.sh 抓 `N passed`，SKIPPED 行不含該樣式（R59 實測）。
  # DEF-200-274 D6：兩份 pytest.ini（v0.01/v0.30）一律不動（掌舵者裁決），啟用點
  # 放呼叫端（docs/06_quality/CrossPlatform_DEF200274_Parallel_Tests_Evidence.md〈第九輪〉）。
  # 🔴 實作偏離掌舵者裁決之處（本節必須如實記錄，見任務書「有證據認為設計錯了才可
  # 偏離」）：裁決原文要求兩軌「都吃到 -n auto --dist worksteal，效果一致」，但本輪
  # 實測發現 `tools/fsm_runtime/snapshot.py::save_abort_report()` 對同日同 category
  # 的 abort 報告使用**固定檔名**的 `.tmp` 中繼檔，多個 xdist worker 真的並行觸發
  # `test_act056_structural_escalation_fsm_writes_diagnostic_abort` 這類「auto
  # recovery refused」路徑時會互相競態（一個 worker 的 `tmp.replace(path)` 使另一個
  # worker 的 `tmp` 消失或內容被覆寫）。AISDLC_SDD_v0.01（凍結基線）連續多次實測約
  # 1/3~4/9 翻紅。v0.30（LATEST）同一份程式碼已於本輪修好（`snapshot.py` 改用
  # per-call 唯一中繼檔名＋`test_phase_h.py` 補上與同檔其餘測試一致的 SNAPSHOT_DIR
  # 隔離慣例，修後連續 15 次實測 0 次因此翻紅）——但 v0.01 是凍結基線，依規則不可
  # 原地改這兩個檔修競態，於是差異化：只有非凍結基線才吃 xdist，凍結基線維持序列
  # （見下方 XDIST_ARGS 判斷）。詳細重現指令、逐次結果見回報「先紅再綠 / 偏離設計」。
  # 🔴 DEF-200-274 第十輪訂正：上一輪判準寫成「VER != FROZEN_BASELINE 就開
  # xdist」，但 `_atomic_write_text` 這個修復僅存在於 v0.30——實測 v0.02~v0.29
  # 每一個中間歷史版的 `snapshot.py` 仍是舊版固定檔名 `.tmp`，與 v0.01 同型
  # 競態尚未修好。`SDD_FW_VERSION` 逃生口（見上方 R47 二審修復註解）若指到
  # 這些中間版之一，舊判準會誤開 xdist，把未修競態誤判成該歷史版自身的回歸；
  # 而中間版依規則不可原地改（見 AISDLC_SDD/CLAUDE.md〈版本狀態〉表），無法
  # 就地補 `_atomic_write_text`。判準故收斂為「只有 VER == LATEST 才開
  # xdist」：只有 LATEST 這一版保證帶著已修好的 `snapshot.py`；凍結基線與
  # 全部中間歷史版一律序列執行。
  # 🔴 另一項殘留風險（v0.30 修完仍在）：`test_conversation_ledger.py::
  # LedgerPerformanceTests` 兩支硬性計時驗收（<0.3s）在本機 9-worker 全核心壓力下
  # 偶爾超時（約 2/15，實測 0.41s vs 0.3s 上界）——這是效能測試對 CPU 競爭的既有
  # 敏感度，非資料競態／正確性錯誤，本輪未動它（改門檻或隔離執行屬 QA/PM 決策，
  # 留待收尾/下一輪決定），如實記入回報。
  local XDIST_ARGS=""
  if [[ "${VER}" == "${LATEST}" ]]; then
    XDIST_ARGS="-n auto --dist worksteal"
  fi
  # 兩軌的測試同名：先標範圍，凍結版的通過才不會替 LATEST 作證（非綠守衛，APD §21.12 十一）
  echo "[test-scope] ${VER}/"
  # shellcheck disable=SC2086
  "$PY" -m pytest tools/fsm_runtime/tests/ -m "not chaos" -q -rsfExX${PYTEST_P} ${XDIST_ARGS} \
    2>&1 | tee "${PYTEST_LOG}"
  echo "[test-scope]"
  # DEF-06-001：擷取逐軌 `N passed` 收斂計數（取證友善性，純函式 helper 單獨可測）
  local PASSED
  PASSED="$(bash "${REPO_ROOT}/scripts/pytest_passed_count.sh" < "${PYTEST_LOG}")"
  # DEF-101-960 題 1：skip 分群普查（census）接線——只對 LATEST 軌（凍結基線的 skip 集合不同，
  # 剖面表也只登記 LATEST）。判準全住 tools/lib（skip_group_policy／skip_profile_key），本段只把
  # `-rs` 輸出檔交給 pytest_skip_census.py 並讀三態 rc：0 健康、3 剖面未登記（只出聲）放行，
  # 其餘一律阻斷。D5：本機（CI／GITHUB_ACTIONS 皆未設）的 rc=1 由入口自己降為 0——docker 可用性
  # 軸尚未編碼進剖面鍵，開發機與雲端量到的 skip 數未必同母體；雲端 rc=1 才擋，入口自身壞掉
  # （rc=2／崩潰）則本機也擋。傳**檔案路徑**、不靠 stdin 重導向（DEF-200-293：pyenv-win shim
  # 會把 `< file` 整條吞掉）；Windows 上 mktemp 回 POSIX 路徑而 $PY 是原生 exe ⇒ `cygpath -w`
  # （照抄 tools/git-hooks/pre-push 的慣用法）。ci-gate.ps1 的 fallback 刻意不接（見該檔註解）。
  if [[ "${VER}" == "${LATEST}" && "${VER}" != "${FROZEN_BASELINE}" ]]; then
    local _census_py _census_log _census_rc=0
    _census_py="$(cd "${REPO_ROOT}/.." && pwd)/tools/lib/pytest_skip_census.py"
    _census_log="${PYTEST_LOG}"
    if command -v cygpath >/dev/null 2>&1; then
      _census_log="$(cygpath -w "${PYTEST_LOG}" 2>/dev/null || true)"
      [[ -n "${_census_log}" ]] || _census_log="${PYTEST_LOG}"
    fi
    "$PY" "${_census_py}" --tree AISDLC_SDD/fsm_runtime "${_census_log}" || _census_rc=$?
    case "${_census_rc}" in
      0) ;;
      3)
        echo "⚠️ ${VER} skip 分群普查：本平台剖面未登記（advisory，不擋；上面 [skip census] 那行的實測值即入表依據）"
        ;;
      *)
        echo "::error:: ${VER} skip 分群普查不合格（rc=${_census_rc}；見上方 [skip census] 輸出——本機只出聲不阻斷、雲端才擋，D5）" >&2
        exit 1
        ;;
    esac
  fi
  rm -f "${PYTEST_LOG}"
  echo "==> [1/3] ${VER}: ${PASSED} passed（not chaos）"
  GATE_SUMMARY+=("${VER}:${PASSED}")

  # DEF-101-386：collection-floor 鎖 — pytest_passed_count.sh 本身刻意 fail-soft
  # （無匹配印 0，見該檔 docstring），下限守門必須放在呼叫端（本檔）。
  # R47 二審修復：下限僅在 VER 為凍結基線或「動態解析之」LATEST 時才有校準值可用；
  # SDD_FW_VERSION 指向兩者以外之歷史版（檔頭註解記載的 ad-hoc debug/bisection
  # escape hatch）沒有對應下限（~29 個歷史版通過數各異，如 v0.10=1544 <
  # MIN_TESTS_LATEST），誤套 MIN_TESTS_LATEST 會使合法的歷史版 debug 呼叫假紅。
  # 故此情況直接略過下限檢查，不為全歷史版逐一校準門檻（與此 escape hatch 的
  # ad-hoc/debug-only 定位不成比例）。
  local MIN_TESTS_FOR_VER=""
  if [[ "${VER}" == "${FROZEN_BASELINE}" ]]; then
    MIN_TESTS_FOR_VER="${MIN_TESTS_FROZEN}"
  elif [[ "${VER}" == "${LATEST}" ]]; then
    MIN_TESTS_FOR_VER="${MIN_TESTS_LATEST}"
  fi
  if [[ -n "${MIN_TESTS_FOR_VER}" && "${PASSED}" -lt "${MIN_TESTS_FOR_VER}" ]]; then
    echo "::error:: ${VER} pytest 通過數 ${PASSED} 低於下限 ${MIN_TESTS_FOR_VER}（DEF-101-386 collection-floor lock；疑似目錄/pattern 打字或誤增 conftest skip-all 靜默縮小套件，見 tools/run_root_unittests.py:37 MIN_TESTS 先例）"
    exit 1
  fi

  echo "==> [2/3] 架構適應度 arch_fitness（structural fail 阻擋；advisory warn 放行）"
  # 必帶 --strict：唯有 --strict 時 structural fail 才回傳 exit 2（見 arch_fitness.py
  # `if args.strict and report.fails: return 2`）；否則即使有 structural fail 也只回 1
  # 被當 advisory 放行 → 與雲端 nightly-strict 同語意，避免地端漏接。
  set +e
  "$PY" -m tools.arch_fitness.arch_fitness --strict --json arch-fitness.json
  local AF_CODE=$?
  set -e
  if [[ "${AF_CODE}" -ge 2 ]]; then
    echo "::error:: arch_fitness 偵測 structural fail（${VER}, exit=${AF_CODE}）"
    exit 1
  fi
  [[ "${AF_CODE}" -eq 1 ]] && echo "(arch_fitness advisory warn — 不阻擋)"

  if [[ "${FULL_TLC}" == "1" ]]; then
    echo "==> [3/3] 五軌 TLA+/TLC 形式化驗證"
    for m in SDD_FSM META_FSM FLEET_FSM COMPOSITION_FSM OPTIMIZATION_FSM; do
      echo "  -- TLC ${m}"
      "$PY" -m tools.fsm_runtime.tlc_runner --module "${m}"
    done
  else
    echo "==> [3/3] 跳過完整 TLC（offline reachability 已隨 pytest 驗證）；--full-tlc 可啟用"
  fi
}

# 跨 leg CPU 預算廣播（DEF-200-289）— 版本迴圈之前、legs 已判定完畢（雙軌
# FW_VERSIONS 陣列已定案）。WHY：本檔 `[1/3]` 的 `-n auto --dist worksteal`
# 與 `tools/lib/parallel_shard.py::worker_count()`（AutoClaude／AISDLC_SDD 兩邊
# root-infra unittest）過去各自算 CPU 預算、互不知情（帳本 DEF-200-289）。本段
# 一次算好、經由這兩個變數廣播給下面版本迴圈與共享 infra scripts/tests/ 的每個
# pytest 子行程：`AUTOSDD_PARALLEL_TESTS_WORKERS` 是 `worker_count()` 的覆寫、
# `PYTEST_XDIST_AUTO_NUM_WORKERS` 是 pytest-xdist 自己 `-n auto` 的覆寫（xdist
# `plugin.py::pytest_xdist_auto_num_workers()` 原生讀這個變數），兩者天生共用
# 一份值。使用者已顯式設定其一則不覆寫（尊重手動覆寫優先序）。
# 🔴 算不出來（`tools/lib/cpu_budget.py` 缺席或執行失敗）一律靜默跳過、不擋
# 閘門——本段純屬效能層（worker 數只影響快慢，不影響正確性），與上方 python
# 缺席時的 fail-loud 紀律刻意不同調（該紀律守的是「閘門有沒有真的跑」，本段
# 只決定跑多快）。
if [[ -z "${AUTOSDD_PARALLEL_TESTS_WORKERS:-}" && -z "${PYTEST_XDIST_AUTO_NUM_WORKERS:-}" ]]; then
  # DEF-200-326：cpu_budget.py 住 monorepo 根，不是 REPO_ROOT（＝AISDLC_SDD/）。
  MONOREPO_ROOT="$(cd "${REPO_ROOT}/.." && pwd)"
  _cpu_budget_script="${MONOREPO_ROOT}/tools/lib/cpu_budget.py"
  if [[ -f "${_cpu_budget_script}" ]]; then
    _cpu_budget="$("$PY" "${_cpu_budget_script}" --legs 1 2>/dev/null || true)"
  else
    echo "⚠️ cpu_budget 廣播跳過：${_cpu_budget_script} 不存在或執行失敗（fail-open）" >&2
    _cpu_budget=""
  fi
  case "${_cpu_budget}" in
    ''|*[!0-9]*) ;;
    *)
      export AUTOSDD_PARALLEL_TESTS_WORKERS="${_cpu_budget}"
      export PYTEST_XDIST_AUTO_NUM_WORKERS="${_cpu_budget}"
      # 2026-09-20（DEF-200-348）：成功路徑必須可稽核（QA F-QA-02／SD
      # F-SD-02）——修前本段成功時全靜默，審查者只能靠旁證推斷 worker 數。
      echo "[cpu_budget] broadcast workers=${_cpu_budget} source=cpu_budget"
      ;;
  esac
else
  # 呼叫端已預設其一（尊重手動覆寫優先序）：同樣印一行，讓「為什麼沒看到
  # broadcast workers= 那行」在成功路徑上也可稽核，不必去猜是沒跑到還是被蓋過。
  _cpu_budget_preset="${AUTOSDD_PARALLEL_TESTS_WORKERS:-${PYTEST_XDIST_AUTO_NUM_WORKERS:-}}"
  echo "[cpu_budget] broadcast skipped: workers=${_cpu_budget_preset} source=env"
fi

for VER in "${FW_VERSIONS[@]}"; do
  run_gate_for_version "${VER}"
done

# DEF-101-621（R66）：SDD_FW_VERSION 是版本迴圈的 debug-only 單版覆寫（檔頭第 11 行
# 明文記載用法），語意上只該影響上面的雙軌/單軌版本解析與 run_gate_for_version 迴圈。
# 若不在此收斂，該變數會原樣外溢進下方「共享 infra scripts/tests/」pytest 子行程；
# 而該套件內 test_ci_gate_version_resolution.py 又會用 subprocess.run 原樣繼承外層
# 環境變數去組出巢狀 dry-run 呼叫，殼層設的 SDD_FW_VERSION 因而滲透進那些巢狀呼叫、
# 把測試期待的雙軌/降軌情境覆寫成單版，造成假紅——即便官方文件記載的單版 debug 呼叫
# `SDD_FW_VERSION=X bash scripts/ci-gate.sh` 本身完全合法。
unset SDD_FW_VERSION

# ── 共享 CI infra 自身回歸鎖（DEF-12-001 修復）────────────────────────────
# scripts/tests/（versioned 目錄外＝共享 CI infra：ci-gate 版本解析 / pytest 計數
# helper / 跨版 guard / Copy-on-Evolve helper 的意圖鎖）過去未被 ci-gate.sh 或
# ci.yml 任何閘門執行 → 這些「退化即紅」保護從未被實際強制。此處於版本迴圈後跑
# 一次（版本無關，故不掛特定 vX，但仍以 GATE_SUMMARY 自證 passed 數）。
# set -o pipefail + set -e：scripts/tests 任一紅燈 → 管線非零 → 此處即中止，硬閘語意一致。
echo "############## CI 閘門：共享 infra scripts/tests/ ##############"
cd "${REPO_ROOT}"
# mktemp 一律帶模板：理由同上（R82 MAC-01 訂正處）——BSD/macOS 無預設模板。
INFRA_LOG="$(mktemp "${TMPDIR:-/tmp}/ci_gate_infra.XXXXXX")"
# `-rs` 理由同上（R59 ARCH-R59-01）。
# DEF-200-274 D6（實作階段補現查）：設計文件誤判「ci-gate.sh 從未呼叫 scripts/tests」，
# 實際上本段（共享 infra 自身回歸鎖）正是第三個呼叫端——與 pre-push 那一份「N 份複本
# 只改 1 份」同一原則，此處一併加旗標。scripts/tests 不含 FSM runtime 那段共享
# tmp 檔競態（已現查 tools/fsm_runtime/snapshot.py 相關程式碼不在 scripts/tests 射程
# 內），版本無關（非凍結基線範圍），無需差異化處理。
"$PY" -m pytest scripts/tests/ -q -rsfExX${PYTEST_P} -n auto --dist worksteal 2>&1 | tee "${INFRA_LOG}"
INFRA_PASSED="$(bash "${REPO_ROOT}/scripts/pytest_passed_count.sh" < "${INFRA_LOG}")"
rm -f "${INFRA_LOG}"
echo "==> 共享 infra scripts/tests/: ${INFRA_PASSED} passed"
GATE_SUMMARY+=("scripts/tests:${INFRA_PASSED}")

# DEF-101-386：collection-floor 鎖（同上，呼叫端守門；pytest_passed_count.sh 維持 fail-soft）
if [[ "${INFRA_PASSED}" -lt "${MIN_TESTS_SHARED}" ]]; then
  echo "::error:: 共享 infra scripts/tests/ pytest 通過數 ${INFRA_PASSED} 低於下限 ${MIN_TESTS_SHARED}（DEF-101-386 collection-floor lock；見 tools/run_root_unittests.py:37 MIN_TESTS 先例）"
  exit 1
fi

# ── RFC 生命週期 lint（DEF-23-005 機械強制）─────────────────────────────────
# 框架明定「active=待決 / archive=已決」RFC 生命週期但過去無機械強制 → 已決 RFC 曾滯留
# active/（v0.12/v0.13 至今凍結著 _26/_27）。此 lint（版本無關 shared infra，read-only 純
# 觀察者）掃最新演化版 build/planning/active/，偵測已決 RFC 滯留即非零 → 硬閘擋下。
echo "############## CI 閘門：RFC 生命週期 lint（DEF-23-005）##############"
"$PY" scripts/rfc_lifecycle_lint.py "${REPO_ROOT}"

# ── Copy-on-Evolve .gitignore 覆蓋 lint（DEF-37-001 advisory）────────────────
# 每輪 Copy-on-Evolve 建新版後，新版 build/reports/ + arch-fitness.json + chaos-report.json
# 排除 block 過去全靠人工手補、無自動偵測（improving_37 v0.15 block 漏補實證）。此 lint
# （版本無關 shared infra，read-only 純觀察者）偵測磁碟最新演化版是否缺對應排除行，缺即
# advisory warn。**advisory：永遠 exit 0、不阻擋硬閘**（P3，對齊 DEF-37-001 routed「缺即 warn」）。
echo "############## CI 閘門：.gitignore 覆蓋 lint（DEF-37-001 advisory）##############"
"$PY" scripts/gitignore_coverage_lint.py "${REPO_ROOT}"

# ── Agent template 路徑存在性 lint（DEF-AGTREV-002 機械強制）──────────────────
# v0.18 全面重新接線 broken template_path（方案一）後，加此硬閘掃最新演化版 agent/
# 所有 template 引用是否解析至磁碟且為「框架根相對」（無 ../），杜絕舊接線再生。
# 版本無關 shared infra、read-only 純觀察者；broken / 非根相對即非零硬閘擋下。
echo "############## CI 閘門：Agent template 路徑 lint（DEF-AGTREV-002）##############"
"$PY" scripts/agent_template_lint.py "${REPO_ROOT}"

# ── 核心 agent collaboration 對稱性 lint（DEF-AGTREV-004 機械防復發）──────────────
# collaboration_rules 的 upstream/downstream/peer 本應構成對稱有向圖，但全靠人工同步 →
# 長期累積單向斷鏈（downstream X→Y 漏對側 upstream←X、peer 單向；DEF-AGTREV-003 只手修一處）。
# 此 lint（版本無關 shared infra、read-only 純觀察者）掃最新演化版 7 核心 agent，斷言每條
# 內部 downstream/peer 邊皆有對側宣告，不對稱即非零硬閘擋下 → 杜絕同類斷鏈再生。
echo "############## CI 閘門：核心 agent collaboration 對稱性 lint（DEF-AGTREV-004）##############"
"$PY" scripts/collaboration_symmetry_lint.py "${REPO_ROOT}"

# ── Agent scenario_usage frequency SSOT 一致性 lint（DEF-AGTREV-015 機械防復發）──────
# 各 agent 的 scenario_usage.frequency（N/10）有兩個義務全靠人工同步 → 長期漂移（第四輪
# 重審揭露 6 agent 與權威統計段系統性 off-by-one + integration「1/10 vs 自列 4」內部矛盾）：
# (1) 掌舵者裁定 SCENARIO_AGENT_MAPPING.md 頻率統計段為唯一 SSOT，凡列出之 agent 分子須等之；
# (2) 分子須等於 primary+supporting 場景項數（內部一致）。此 lint（版本無關 shared infra、
# read-only 純觀察者）掃最新演化版 agent 比對之，任一不一致即非零硬閘擋下 → 杜絕漂移再生。
echo "############## CI 閘門：Agent scenario frequency SSOT lint（DEF-AGTREV-015）##############"
"$PY" scripts/scenario_frequency_lint.py "${REPO_ROOT}"

# ── 框架版本/計數 SSOT 新鮮度 lint（DEF-AGTREV 全面收尾，機械強制）────────────────
# 版本（Copy-on-Evolve）不斷累積，過去「最新版本號 + 各類資產計數」硬寫散落多份文件
# （root/子 CLAUDE.md、INIT、RULES_INDEX…），任一處變動其餘 stale → 必然遺漏（實證：
# governance 規則由 34/35 漂到 38/39 無人察覺）。改以唯一真相源 FRAMEWORK_STATUS.md
# （磁碟+權威源實算）+ CLAUDE.md version-agnostic 指向之。此 lint（版本無關 shared infra，
# read-only 純觀察者）重生並比對，stale 即非零硬閘擋下 → 「人去記得改多處」從流程消失。
# ── Agent 閘門錨點 ↔ SCG SSOT 一致性 lint（AGT-03／AGT-04／AGT-05，R84 機械防復發）────
# agent prompt 內的 `SCG-N` 錨點與 SCG SSOT（workflow/sdd-spec-first-gate 閘門表）全靠人工
# 對齊 → 曾有 16 個站點／14 支檔把 RTM 的 AT 欄位錨在「SCG-4（測試計畫後）」，而 SSOT 逐字
# 寫著 SCG-4＝PR Review Gate、SCG-5＝RTM Completeness Gate，測試策略閘門是角色 sub-gate
# RG-TEST ⇒ 照 agent 走會把閘門順序反轉（SCG-5 的把關者 qa-lead 在交付前拿不到覆蓋依據），
# 且上方三支 agent lint 對此結構上失明（實測皆 rc=0）。本 lint（版本無關 shared infra、
# read-only 純觀察者）另守：單一真相源引用可解析、agent.version 不得寫死版號（AGT-05）。
# 標記表每次執行都對著 SSOT 自證（SSOT 變動而表沒跟上即 fail-loud），故不構成第三個家。
echo "############## CI 閘門：Agent 閘門錨點 ↔ SCG SSOT lint（AGT-03/04/05）##############"
"$PY" scripts/agent_scg_anchor_lint.py "${REPO_ROOT}"

echo "############## CI 閘門：框架版本/計數 SSOT 新鮮度 lint（DEF-AGTREV 收尾）##############"
"$PY" scripts/framework_status_snapshot.py --check --repo-root "${REPO_ROOT}"

# ── Skill 版本戳記 SSOT 新鮮度 lint（DEF-CLDREV-007 系統性根除）────────────────────
# 每版 skill 的框架版本戳（SKILL.md footer `**基於**: AISDLC-SDD vX.YY`、README/PLAN 套件版
# `**版本**: vX.YY-SDD`）應對齊所在版本目錄，但全靠人工在每輪 Copy-on-Evolve 手改 → 系統性
# 漏改（DEF-CLDREV-007 實證：v0.19 內 42 footer 仍寫 v0.01、README 停在 v0.02-SDD）。此 lint
# （版本無關 shared infra、read-only 純觀察者）校最新演化版戳記是否全等其目錄版本；stale 即
# 非零硬閘擋下。前綴鎖死故不誤觸 provenance / 歷史 / 模板佔位版。先於 skills 鏡像守門（戳記＝
# 源頭，鏡像在後）。修復：python scripts/skill_header_sync.py --write
echo "############## CI 閘門：Skill 版本戳記 SSOT 新鮮度 lint（DEF-CLDREV-007）##############"
"$PY" scripts/skill_header_sync.py --check --repo-root "${REPO_ROOT}"

# ── 對外曝光 skills SSOT 新鮮度 lint（AutoSDD_improving 方案 C ②）──────────────────
# 父層 .claude/skills（版本無關曝光集）曾為早期凍結快照、與 LATEST 漂移且不受治理。
# 改以「LATEST 版 = SSOT、父層為機械鏡像」+ 此 check 硬閘，stale 即非零擋下。
# 修復：python scripts/sync_exposed_skills.py --write
echo "############## CI 閘門：對外曝光 skills SSOT 新鮮度 lint（方案 C ②）##############"
"$PY" scripts/sync_exposed_skills.py --check --repo-root "${REPO_ROOT}"

# ── Router hook 覆蓋 lint（DEF-43-008 / DEF-B 機械防破口）──────────────────────
# Claude Code 不遞迴載入子目錄 hooks → 各版 .claude/hooks 須經根層守衛式 router 橋接，且根
# settings.json 須 wire 該 router。router _HOOK_MAP 與根 settings 的 CC hook event 集合全靠人工
# 同步：若某版 settings.json 新增第 4 種 CC event（如 Stop）卻忘改根 router/settings，該版治理
# hook 在 monorepo 根 session 下靜默失效。此 lint（版本無關 shared infra、read-only 純觀察者）斷言
# 最新演化版宣告之 CC event ⊆ (router 涵蓋 ∩ 根 settings wire)；不可達即非零硬閘擋下（fail-loud）。
echo "############## CI 閘門：Router hook 覆蓋 lint（DEF-43-008）##############"
"$PY" scripts/router_hook_coverage_lint.py "${REPO_ROOT}"

echo "✅ 本機 CI 閘門全數通過（版本：${FW_VERSIONS[*]}）"
# DEF-06-001：單行自證逐軌 passed 計數，免零信任取證捲動截斷輸出
echo "   逐軌計數：${GATE_SUMMARY[*]}"
