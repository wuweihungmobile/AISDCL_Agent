"""CI 對應表：哪個 CI job 由哪個本機執行者負責（APD §22.3 D-1；TCS-Autopilot §10.0）。

本檔只有**資料**（執行者封閉集、`EXECUTORS` 表、`none:*` 原因與再開症狀）；
解析 workflow 與選擇邏輯在 `cimap.py`。哪些 job 該有一列，由 workflow 檔機械決定
（`cimap.ci_units`）；本表缺列即 `legs` 報錯（`cimap.validate`），所以「新增 CI job 卻沒有
本機執行者」不可能靜默。

執行者前綴：`pp:` ＝pre-push 直接跑；`ct:` ＝`autopilot merge` 的容器腿（Linux／PG sidecar）；
`none:` ＝本機沒有執行者，必帶封閉集原因與再開症狀，並在每次推送出聲（UNCOVERED）。
"""

from __future__ import annotations

PP_EXECUTORS = frozenset(
    {
        "pp:autoclaude",
        "pp:autoclaude_smoke",
        "pp:sdd_gate",
        "pp:rootinfra",
        "pp:integration_gate",
        "pp:shellcheck",
    }
)
CT_EXECUTORS = frozenset({"ct:linux_unittests", "ct:engine_bridge", "ct:agentconsole_backend"})

# none:<原因> → (WHY, 再開症狀)。WHY 說明為何沒有本機執行者；再開症狀＝出現什麼事實就必須重審。
NONE_REASONS: dict[str, tuple[str, str]] = {
    "macos_host_absent": (
        "本機無 macOS 主機可自動驅動（launchd／BSD 差異不可容器化）；可跨平台的部分由 pp:* 負責",
        "出現可遠端驅動的 mac 主機，或 macOS 獨紅 run 在 pp:* 覆蓋的範圍內",
    ),
    "nightly_only": (
        "只在 schedule／workflow_dispatch 觸發的深度回歸，不在推送前範圍",
        "該 job 新增 push 觸發",
    ),
    "cloud_probe": (
        "雲端專屬探針（只在特定分支或雲端環境有意義）",
        "該探針的紅燈出現在 main 推送",
    ),
    "no_evidence": (
        "30 天零紅、無暴露證據，不立本機執行者（APD §22.2〈理論洞〉）",
        "對應 job 在 main 出現真紅 run（CI 看板缺陷群連續 2 次）",
    ),
    "no_local_toolchain": (
        "本機實測不可行（工具鏈缺席或牆鐘超限；實測輸出由 SD 報告附座標）",
        "本機具備該工具鏈，或牆鐘降到可接受範圍",
    ),
}
NONE_EXECUTORS = frozenset(f"none:{r}" for r in NONE_REASONS)
ALL_EXECUTORS = PP_EXECUTORS | CT_EXECUTORS | NONE_EXECUTORS

# smoke 三件組：兩支 compat CI 的 smoke job 共有的、可在本機跨平台執行的部分。
_SMOKE = ("pp:autoclaude_smoke", "pp:integration_gate", "pp:sdd_gate")

# (workflow 檔名去 .yml, job id) → 執行者 id 元組。鍵必須與 workflow 檔逐字一致（雙向一致鎖：
# 每個 push 觸發的 job 都要有列；表內每個鍵都要真的存在於 workflow）。
EXECUTORS: dict[tuple[str, str], tuple[str, ...]] = {
    ("agentconsole-ci", "engine-bridge"): ("ct:engine_bridge",),
    ("agentconsole-ci", "backend"): ("ct:agentconsole_backend",),
    ("agentconsole-ci", "frontend"): ("none:no_evidence",),
    ("aisdlc-sdd-ci", "offline-gate"): ("pp:sdd_gate",),
    ("autoclaude-ci", "test"): ("pp:autoclaude",),
    ("autoclaude-ci", "claude-md-budget"): ("pp:autoclaude",),
    ("autoclaude-ci", "equivalence"): ("pp:autoclaude",),
    ("autoclaude-ci", "pg-contract"): ("pp:autoclaude",),
    # 同機 A/B 效能閘：推送前本機正在滿載跑全套，量到的比值不可用；只認獨占的雲端 runner
    ("autoclaude-ci", "perf-baseline-nightly"): ("none:cloud_probe",),
    ("macos-compat-ci", "macos-smoke"): (*_SMOKE, "none:macos_host_absent"),
    ("macos-compat-ci", "macos-unittests"): ("pp:rootinfra", "none:macos_host_absent"),
    # census 只彙總各片紀錄（shard_census.py，與 OS 無關），由 pp:rootinfra 的全集負責
    ("macos-compat-ci", "macos-unittests-census"): ("pp:rootinfra",),
    ("root-infra-ci", "root-infra"): ("pp:rootinfra",),
    ("root-infra-ci", "root-infra-unittests"): ("pp:rootinfra", "ct:linux_unittests"),
    ("root-infra-ci", "root-infra-unittests-census"): ("pp:rootinfra",),
    ("shellcheck-ci", "shellcheck"): ("pp:shellcheck",),
    ("windows-compat-ci", "windows-smoke"): _SMOKE,
    ("windows-compat-ci", "windows-unittests"): ("pp:rootinfra",),
    ("windows-compat-ci", "windows-unittests-census"): ("pp:rootinfra",),
}
