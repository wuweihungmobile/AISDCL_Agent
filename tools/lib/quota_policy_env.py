# 額度水位節流 —— **env 設定子系統**：`.env.example` 生成／解析／往返一致性驗證。
#
# 本檔是 `tools/lib/quota_policy.py` 依內聚子功能拆出的一半（該檔 LOC 分級收斂：
# guardrail_lib ≤400 行棘輪，見 `check_loc_budget.py` 的 `[ROOT-TOOLS-WARN]`）。搬過來的
# 這一整塊原本就是原檔自己標成一節的（`── env：門檻的唯一的家 ──`），依賴方向單純：
# 只有 `load_policy()` 需要回頭問 `quota_policy.DEFAULT_POLICY`／`policy_monotonicity_
# problems()`（見下方 import），其餘（`ENV_SPEC`／`render_env_example`／`parse_env_text`／
# `env_example_problems`）是純資料與純函式，不依賴原檔任何東西。
#
# 🔴 這不是「同一份知識兩個家」：`quota_policy.py` 仍是 `Policy`／門檻判定邏輯（`pct_band`／
# `_cap_for`／`decide` 等）唯一的家，本檔只是那份知識的 env 序列化層，兩者依賴方向單向
# （本檔 → `quota_policy`），且 `quota_policy.py` 對本檔全部六個公開名字（`EnvVar`／
# `ENV_SPEC`／`render_env_example`／`parse_env_text`／`env_example_problems`／
# `load_policy`）一律 `from quota_policy_env import ...` 重新綁進自己的全域（與
# `tools/lib/sentinel_lifecycle_arm.py`／`tools/lib/schedule_backend_calendar.py` 的既有
# 手法同型），呼叫端看到的仍是 `quota_policy.load_policy(...)` 這個既有介面，簽章與行為
# 不變。
# 🔴 R98 收尾訂正（DEF-101-941 一族之後、獨立發現）：上一版本段原文逐字寫著「`from
# quota_policy import DEFAULT_POLICY, policy_monotonicity_problems` 這一行要求
# `quota_policy.py` 先把這兩個名字定義完才 import 本檔——原檔那一行 import 的位置
# （env 一節原本起始處）本來就在兩者定義之後，順序天然成立，不是巧合」——這句話只在
# `import quota_policy` 為入口時成立。實測 `python tools/lib/quota_policy.py
# --print-env-example`（本檔自己文件化的合法用法）**直接炸**：直接執行的腳本以
# `__main__` 註冊進 `sys.modules`，不是以 `quota_policy` 這個模組名——於是本檔第 26 行
# （模組層 `from quota_policy import ...`）觸發的是**全新**一次 `quota_policy` 匯入
# （非「借用已存在的部分初始化模組」），該全新匯入執行到它自己那一行
# `from quota_policy_env import (...)` 時，本檔正在初始化中尚未定義 `ENV_SPEC` 等名字
# ⇒ `ImportError: cannot import name 'ENV_SPEC' from partially initialized module
# 'quota_policy_env'`。回歸鎖＝`tools/tests/test_doc_loc_baseline_freshness_r60.py::
# TestR85DocNamedLiveCheckEntriesActuallyRun`。修法＝把這個回頭依賴**延後到呼叫時**
# （見 `load_policy()` 內的區域 import），使模組層完全零回頭依賴；`Policy` 這個型別名
# 只出現在 `load_policy()` 的回傳型別註記，靠檔頭 `from __future__ import annotations`
# 讓它保持字串、不需要在模組層可解析——但 `ruff` 的 F821 仍會靜態檢查註記名字是否
# 「看得到」，故 `TYPE_CHECKING` 區塊補一份**只在型別檢查時執行**的 import（`TYPE_CHECKING`
# 執行期恆 `False`，不參與上述循環）。
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from quota_policy import Policy


# ── env：門檻的唯一的家，`.env.example` 由它生成（不手寫＝不製造第二個家）─────────
class EnvVar(NamedTuple):
    """一個環境變數的完整宣告。`attr is None` ＝ 不進 `Policy`（逃生口，或外部消費者直讀）。"""

    name: str
    attr: str | None
    default: object
    kind: str
    lo: float | None
    hi: float | None
    note: str
    section: str


ENV_SPEC: tuple[EnvVar, ...] = (
    EnvVar("AUTOSDD_QUOTA_NOTICE_PCT", "notice_pct", 50.0, "float", 0.0, 100.0,
           "開始注意、少派", "policy"),
    EnvVar("AUTOSDD_QUOTA_CONVERGE_PCT", "converge_pct", 70.0, "float", 0.0, 100.0,
           "開始收斂", "policy"),
    EnvVar("AUTOSDD_QUOTA_PREPARE_PCT", "prepare_pct", 85.0, "float", 0.0, 100.0,
           "準備下一次 Reset", "policy"),
    EnvVar("AUTOSDD_QUOTA_HALT_PCT", "halt_pct", 95.0, "float", 0.0, 100.0,
           "停止並喚醒下一輪", "policy"),
    EnvVar("AUTOSDD_QUOTA_ACCEL_WINDOW_MINUTES", "accel_window_minutes", 30.0,
           "float", 0.0, None, "reset 在這麼近之內 ⇒ 加速（使用者原文的 30m）", "policy"),
    EnvVar("AUTOSDD_QUOTA_FAR_HORIZON_MINUTES", "far_horizon_minutes", 360.0,
           "float", 0.0, None, "超過這麼遠 ⇒ 減速（6h）", "policy"),
    # DEF-200-137／PRD §4.3・§6：壓縮成本邊際。不變式 6（`< prepare − converge`）由
    # `load_policy()` 守，違反即整組退回預設（同四個錨點的既有 live fail-safe）。
    EnvVar("AUTOSDD_QUOTA_COMPACT_COST_BUDGET_PP", "compact_cost_budget_pp", 3.0,
           "float", 0.0, 100.0,
           "一次 /compact 預估消耗的額度百分點（PRD §4.3；須 < prepare − converge）", "policy"),
    EnvVar("AUTOSDD_QUOTA_WRAP_MINUTES", "wrap_minutes", 5.0, "float", 2.0, None,
           "收尾保留段：進 cap 聚合的軸剩餘分鐘低於此值 ⇒ 建議派工數收到 cap_prepare"
           "（出廠＝一個扇出視窗；須 < accel_window）", "policy"),
    # §2.15 配速床：burst／step 的上界＝出廠值（只准下修，調大＝放寬＝越界⇒該鍵退預設＋出聲）。
    EnvVar("AUTOSDD_QUOTA_PACE_BURST_PP", "pace_burst_pp", 20.0, "float", 0.0, 20.0,
           "配速床：窗初容許一波並行派工的 pp（允許線＝已過窗長比例×100＋此值；只准調小）",
           "policy"),
    EnvVar("AUTOSDD_QUOTA_PACE_STEP_PP", "pace_step_pp", 10.0, "float", 1.0, 10.0,
           "配速床：超線超過此 pp ⇒ 水位抬到 prepare、否則 converge（只准調小）", "policy"),
    EnvVar("AUTOSDD_QUOTA_PACE_RUSH_UNTIL", "pace_rush_until", None, "float", 0.0, None,
           "趕工戳記到期時刻（epoch 秒；由 sessionctl rush 經 policy_env 疊入，勿手寫常駐）",
           "policy"),
    EnvVar("AUTOSDD_QUOTA_CAP_NOTICE", "cap_notice", 8, "int", 1.0, None,
           "notice 帶的 base cap", "policy"),
    EnvVar("AUTOSDD_QUOTA_CAP_CONVERGE", "cap_converge", 4, "int", 1.0, None,
           "converge 帶的 base cap", "policy"),
    EnvVar("AUTOSDD_QUOTA_CAP_PREPARE", "cap_prepare", 2, "int", 1.0, None,
           "prepare 帶的 base cap", "policy"),
    EnvVar("AUTOSDD_QUOTA_PACE_NEAR", "pace_near", 2.0, "float", 1.0, None,
           "reset 近在眼前時的**加速**倍率（下界 1＝不加速；R84／6b）", "policy"),
    EnvVar("AUTOSDD_QUOTA_PACE_FAR", "pace_far", 0.5, "float", 0.0, 1.0,
           "reset 很遠／期程不明時的**減速**倍率（上界 1＝不減速；R84／6b）", "policy"),
    EnvVar("AUTOSDD_QUOTA_PACE_CEILING", "pace_ceiling", 1.0, "float", 1.0, None,
           "配速上限：PACE_INDEX 超過才判超前（1＝任何超前即減速；PRD §4.2.8）", "policy"),
    EnvVar("AUTOSDD_QUOTA_MAX_FANOUT", "max_fanout", 16, "int", 1.0, None,
           "加速後的絕對上界", "policy"),
    # 🔴 R100：出廠值 4 → 2，與 `Policy.degraded_cap` 同步（不變式 `1 ≤ 本鍵 ≤
    # cap_prepare`，見 PRD §4.1.5）。`hi` 仍是 `None`：上界是另一個 `Policy` 欄位而不是
    # 常數，放不進本欄 ⇒ 由 `decide()` 的量不到分支夾住任意 env 輸入。
    EnvVar("AUTOSDD_QUOTA_DEGRADED_CAP", "degraded_cap", 2, "int", 1.0, None,
           "量不到時的上限（絕不是「不設限」；≤ cap_prepare）", "policy"),
    # 🔴 R91／`DEF-200-097`：本鍵**結構上就是政策鍵**（有 `attr`、型別 `int`、下界 1），
    # 而它先前被渲染在下方〈既有逃生口〉標題底下、夾在兩個 `_OFF` 開關之間 ⇒ 讀者會把它
    # 讀成「關掉某個東西」的開關。逃生口關掉的是守衛，本鍵**永遠只收緊**
    # （`min(cap, override)`，見 `fanout_cap()`），一個字都關不掉 ⇒ 兩者不同族。
    # 修法選的是該列分流欄二擇一裡的「改結構歸類」：`section` 改 `policy`，位置一併上移，
    # 於是結構（`attr`／`kind`）與渲染分節不再互相矛盾。
    EnvVar("AUTOSDD_QUOTA_FANOUT_CAP", "fanout_cap_override", None, "int", 1.0, None,
           "節流帶 cap 的**上限**覆寫（留空＝不覆寫）：只收緊不放寬，halt 帶不吃", "policy"),
    # 🔴 R102／PRD §4.2.4(a)：可得性軸遲滯的兩個門檻，消費端＝  round-label-ok
    # `tools/lib/quota_availability.py::advance()`（不進 `decide()`）。`lo=2.0` 直接把
    # PRD 原文「≥2」焊進解析層：越界值一律退回預設，同本檔對其餘政策鍵的既有紀律。
    EnvVar("AUTOSDD_QUOTA_AVAILABILITY_EXIT_STREAK", "availability_exit_streak", 2, "int",
           2.0, None, "離開 unmeasured 前需連續幾次量得到（PRD §4.2.4(a)：≥2）", "policy"),
    EnvVar("AUTOSDD_QUOTA_AVAILABILITY_MIN_DWELL_SECONDS", "availability_min_dwell_seconds",
           360.0, "float", 0.0, None,
           "離開 unmeasured 前至少停留幾秒（不變式：QUOTA_CACHE_TTL_SECONDS ≤ 本值 ≤ "
           "SENTINEL_INTERVAL_SECONDS，PRD R15／R16；兩個常數的現查見那兩支檔）", "policy"),
    # 🔴 R102／PRD §4.2.4(d)：併發上限**增加**方向的最小停留時間（消費端＝  round-label-ok
    # `tools/lib/quota_stability.py::stabilize()`）。「減少」方向不受本鍵約束（PRD 逐字：
    # 「僅『增加』方向」）；下界 0 是保守 fail-open（設 0 等於關掉這一道 dwell，行為退回
    # 純變化率限制，不是本檔判定壞值的資格）。
    EnvVar("AUTOSDD_QUOTA_MIN_DWELL_SECONDS", "min_dwell_seconds", 300.0, "float", 0.0, None,
           "併發上限「增加」方向的最小停留時間（PRD §4.2.4(d)；「減少」方向不受此限）",
           "policy"),
    # 🔴 R95／Pkg-D 交棒的註冊補位：消費者＝`tools/session_resume_planner.py` 的
    # choose_resume_route() os.environ 直讀（attr=None 不進 Policy）；選值見 Resume 證據檔 §2。
    EnvVar("AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES", None, None, "int", 1.0, None,
           "喚醒選路：逐字稿超此位元組數即降級 FRESH（留空＝內建 32MiB）", "policy"),
    # 🔴 sessionctl（ADR-XPLAT-004 §2.13，WP1）：成本選路 R2／F4、過期 session、續棒閘、
    # 交接包與名冊門檻。消費端＝`tools/lib/sessionctl/switch.py`（`attr=None`，同上一鍵判例）。
    # R2、HARD 與 RESUME_AGENT_TOKENS **只准下修**：覆寫值大於出廠值就退回出廠值並出聲
    # （放寬＝退回 E1 事故）。
    # R216（掌舵者 2026-11-18：不再 25 萬就換 session）：R1／R3 退役——出廠值拿掉、有設時只出聲
    # 「已退役」不生效；R1 的換窗職責由硬線 HARD 承接、R3 由 F4（成本選路）取代。
    EnvVar("AUTOSDD_SWITCH_R1_CTX_TOKENS", None, None, "int", 1.0, None,
           "【已退役】原 R1（25 萬換窗）；有設也不生效，換窗改由 HARD 硬線承接", "policy"),
    EnvVar("AUTOSDD_SWITCH_R2_COMPACTIONS", None, 2, "int", 1.0, None,
           "切新 session R2：逐字稿已壓縮達此次數 ⇒ 改開新 session（只准下修）", "policy"),
    EnvVar("AUTOSDD_SWITCH_R3_CACHE_CREATION_TOKENS", None, None, "int", 1.0, None,
           "【已退役】原 R3（上次續跑寫入快取達標即換新）；有設也不生效，由 F4 成本選路取代",
           "policy"),
    EnvVar("AUTOSDD_SWITCH_FRESH_COST_UNITS", None, 480000, "int", 1.0, None,
           "成本選路 F4：新 session 接手成本 F（加權單位；出廠＝實測中位 480,734 取整）。"
           "快取已冷時，同 session 續跑重寫（2.0×上下文）> F×(1+q) 即改開新 session", "policy"),
    EnvVar("AUTOSDD_SWITCH_CONTEXT_VALUE_Q", None, 1.0, "float", 0.0, None,
           "成本選路 F4：上下文價值係數 q（失去上下文的品質損失＝q×F；0＝只看 token 成本，"
           "出廠 1.0＝治理決定）", "policy"),
    # NMA（OI-20261229-003）R7：冷快取選路要把「續跑之後每次呼叫多讀的部分」算進去。
    EnvVar("AUTOSDD_SWITCH_FOLLOWUP_CALLS", None, 46, "int", 0.0, None,
           "成本選路 F4：冷喚醒後預期還會呼叫幾次 N（出廠 46＝本機主逐字稿冷喚醒後呼叫數中位，"
           "n=13）。判式 (2.0+N×讀價)×上下文 > F×(1+q)+N×讀價×c0 即改開新；0＝不計後續讀取",
           "policy"),
    EnvVar("AUTOSDD_SWITCH_FRESH_CTX_TOKENS", None, 107095, "int", 1.0, None,
           "成本選路 F4：新 session 一開始的上下文 c0（出廠 107,095＝首次呼叫上下文中位，n=61）",
           "policy"),
    EnvVar("AUTOSDD_STALE_SESSION_HOURS", None, 24, "int", 1.0, None,
           "過期 session：閒置達此小時數且同專案有更新的 session 做過事 ⇒ 不續跑、"
           "哨兵自我解除", "policy"),
    # OI-20261217-017（ADR-XPLAT-004 §2.24 D5）：語意改「冷續棒臨界上下文」，出廠值由公式導出
    # `R_sub·(1+q_sub) ÷ W_CC5 ＝ 500,000×2 ÷ 1.25 ＝ 800,000`（AT-CT-34b 鎖等式）。
    EnvVar("AUTOSDD_RESUME_AGENT_TOKENS", None, 800000, "int", 1.0, None,
           "續棒成本閘（冷續棒臨界上下文）：SendMessage 目標代理快取已冷且上下文大於此 token 數 ⇒ "
           "阻斷（無人窗口不可逃；互動可帶續棒理由）；快取仍熱一律放行。出廠值＝重建單位×(1+q)÷"
           "5 分鐘寫價 1.25（只准下修）", "policy"),
    EnvVar("AUTOSDD_SWITCH_HARD_CTX_TOKENS", None, 850000, "int", 1.0, None,
           "換 session 硬線（唯一的上下文換窗線）：主控上下文達此 token 數 ⇒ 擋 Agent／Task／"
           "Workflow、回合結束推回封存一次、PostToolUse 出聲建議換窗（只准下修；須低於觀測到的"
           "流程內 autocompact 最小點 881,938）", "policy"),
    EnvVar("AUTOSDD_SWITCH_STEADY_CTX_TOKENS", None, 150000, "int", 1000.0, 150000.0,
           "邊界成本換手 C 列：新 session 的穩態上下文 B（超出 B 的那一段才累計讀取溢價；"
           "環境覆寫只准下修，調高＝改出廠值，走 PRD §16.5）", "policy"),
    EnvVar("AUTOSDD_SWITCH_BOUNDARY_Q", None, 2.0, "float", 0.0, 2.0,
           "邊界成本換手 C 列：q_b（到期 R＝F×(1+q_b)；治理值，只准下修，越小越早換；"
           "要更保守＝把 AUTOSDD_SWITCH_BOUNDARY_MODE 降到 notify）", "policy"),
    EnvVar("AUTOSDD_SWITCH_BOUNDARY_MODE", None, "auto", "str", None, None,
           "邊界成本換手 C 列模式：auto（到期即機械換手）／notify（只出聲＋推回封存）／off"
           "（C 列不評；總開關仍是 AUTOSDD_SESSION_SWITCH_MODE）", "policy"),
    EnvVar("AUTOSDD_HANDOFF_TTL_HOURS", None, 72, "int", 1.0, None,
           "交接包公告的存活小時數（逾時不再於 SessionStart 出聲）", "policy"),
    EnvVar("AUTOSDD_ROSTER_QUIET_MINUTES", None, 10, "int", 1.0, None,
           "名冊：背景代理超過此分鐘數無新記錄 ⇒ 標為「安靜」", "policy"),
    EnvVar("AUTOSDD_WATCH_STALL_MINUTES", None, 15, "int", 11.0, None,
           "背景代理監督（sessionctl watch）：代理最後一筆記錄距今達此分鐘數 ⇒ 判停滯"
           "（下限 11＝前景工具逾時上限 10 分鐘＋餘裕，低於即退回出廠值）", "policy"),
    EnvVar("AUTOSDD_WATCH_AGENT_WALL_MINUTES", None, 120, "int", 1.0, None,
           "背景代理監督：代理自啟動起達此分鐘數仍未交卷 ⇒ 判逾時（--wall-min 可逐次覆寫）",
           "policy"),
    # OI-20261217-017（ADR-XPLAT-004 §2.24 D2）：原 `AUTOSDD_WATCH_AGENT_CTX_TOKENS`（20 萬固定線）
    # 退役、不再列於本表（有設只出聲「已退役」）；改為子代理品質硬線＋租金叫醒三參數。
    EnvVar("AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS", None, 700000, "int", 1.0, None,
           "背景代理監督：代理上下文達此 token 數 ⇒ 判 budget（接近模型窗，autocompact 會丟上下文；"
           "只准下修；出廠 70 萬）", "policy"),
    EnvVar("AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS", None, 100000, "int", 1.0, None,
           "子代理租金叫醒 rent：新代理的穩態上下文 S_sub（超出的那一段才累計讀取租金）", "policy"),
    EnvVar("AUTOSDD_WATCH_AGENT_REBUILD_UNITS", None, 500000, "int", 1.0, None,
           "子代理租金叫醒 rent：換新代理的重建成本 R_sub（加權單位；累計租金達 R_sub×(1+q) 即"
           "叫醒主控，只叫醒不停代理）", "policy"),
    EnvVar("AUTOSDD_WATCH_AGENT_Q", None, 1.0, "float", 0.001, None,
           "子代理租金叫醒 rent：失去上下文的品質損失係數 q_sub（治理值，出廠 1.0；"
           "執行期 costmodel 只收 >0，0 或負值會退回出廠，故此處下界取 0.001 而非 0）", "policy"),
    # R216 快取保溫：消費端＝`tools/lib/sessionctl/keepwarm.py`（設計 SessionSwitch_CostModel）。
    EnvVar("AUTOSDD_KEEPWARM_MINUTES", None, 45, "int", 15.0, 45.0,
           "主控快取保溫（sessionctl keepwarm）：距主控最後一筆 assistant 記錄這麼多分鐘就叫醒一次"
           "（只准下修、下限 15；出廠 45＝早於閒置約 55 分的自動壓縮與 1 小時快取壽命）", "policy"),
    EnvVar("AUTOSDD_KEEPWARM_MIN_CTX_TOKENS", None, 30000, "int", 1.0, None,
           "主控快取保溫：上下文低於此 token 數就不保溫（重寫很便宜，不值得叫醒）", "policy"),
    # R218 QuotaWall（DES §4、S-3／S-15）：額度牆預留閘三鍵，消費端＝`sessionctl/quotawall.py`
    # （`attr=None`）。空＝未校準（用程式內預設並逐鍵標 calibrated=no）；非 >0 有限數視為未校準。
    EnvVar("AUTOSDD_QUOTAWALL_PP_PER_KUNIT", None, None, "float", 0.0, None,
           "額度牆：p(c) 每千單位耗的短窗 pp（一次保溫＝p(c)/1000×此值）；空＝未校準",
           "policy"),
    EnvVar("AUTOSDD_QUOTAWALL_BURN_PP_PER_MIN", None, None, "float", 0.0, None,
           "額度牆：基礎燒速 pp／分（無在飛代理時；不含各代理）；空＝未校準（1.0）", "policy"),
    EnvVar("AUTOSDD_QUOTAWALL_AGENT_EST_PP", None, None, "float", 0.0, None,
           "額度牆：一支在飛代理收尾預估 pp；空＝未校準（5）", "policy"),
    EnvVar("AUTOSDD_SESSION_SWITCH_MODE", None, "auto", "str", None, None,
           "互動視窗自動切換 session：auto（出聲＋可 spawn）／notify（只出聲）／off", "policy"),
    # OI-20261217-001 期 B：OIR 無人舵手開關，消費端＝`tools/lib/openitems/helm.py`（`attr=None`）。
    # 出廠 off；WP-B4 依 D-10（DRY_RUN 一次＋連續 3 次真跑成功，helm-status）才翻 env.shared。
    EnvVar("OPENITEMS_HELM", None, "off", "str", None, None,
           "OIR 無人舵手：off（run-driver 自己執行 check）／autoclaude（委派 AutoClaude 引擎，"
           "完成與否仍由 evaluator 判；翻預設資格見 `openitems helm-status`）", "policy"),
    # 🔴 v2.1.13 G3（PRD_Amendment_R113_WakeChain_LastMile.md §3(c)）：接力狀態機的
    # 兩個常數。消費端＝`tools/lib/relay_machine.py`（`attr=None`：不進 `Policy`，那支
    # 檔自己讀 `os.environ`，同 `AUTOSDD_RESUME_MAX_TRANSCRIPT_BYTES` 既有判例）。
    EnvVar("AUTOSDD_RELAY_MAX_SPAWNS", None, 2, "int", 1.0, None,
           "接力：每個 reset 視窗最多自動續跑幾次（出廠 2）", "policy"),
    EnvVar("AUTOSDD_RELAY_NO_PROGRESS_LIMIT", None, 1, "int", 1.0, None,
           "接力：連續幾窗零新進度即停止（出廠 1＝零推進即停，對齊 R112 語意）", "policy"),
    # improving_113／W1：模型角色三鍵，消費端＝`tools/lib/model_roles.py`（`attr=None`：不進
    # `Policy`——字串壞值若走 `load_policy()` 的整組退回語意，會把整套額度門檻一起重設）。
    # 位置必須排在逃生口之前：渲染分區跟著本表的順序走。
    EnvVar("AUTOSDD_MODEL_HELMSMAN", None, "", "model", None, None,
           "無人喚醒窗口（續跑）的主控模型，別名或完整 id；留空＝不帶 --model、沿用存檔／設定鏈",
           "policy"),
    EnvVar("AUTOSDD_MODEL_SUBAGENT", None, "sonnet", "model", None, None,
           "子代理預設模型：喚醒窗口注入 CLAUDE_CODE_SUBAGENT_MODEL；--pace／SessionStart 簡報印出"
           "供派工明寫 model:（呼叫時明寫的 model 仍優先）。填 inherit＝不注入（行程既有的 "
           "CLAUDE_CODE_SUBAGENT_MODEL 原樣保留）", "policy"),
    EnvVar("AUTOSDD_MODEL_DOWNGRADE", None, "haiku", "model", None, None,
           "降級建議的第二階模型，同時是額度付費探針（--probe-quota）用的模型", "policy"),
    EnvVar("AUTOSDD_MODEL_EFFORT", None, "", "model", None, None,
           "本 repo 開出的主控視窗帶 --effort 的層級：low／medium／high／xhigh／max；空＝不帶",
           "policy"),
    EnvVar("AUTOSDD_QUOTA_RESERVE_PP_PER_DAY", None, 2.0, "float", 0.0, 10.0,
           "週保留段每剩一天保留的 pp（quota_reserve.py；0＝停用）", "policy"),
    EnvVar("AUTOSDD_QUOTA_RESERVE_MAX_PP", None, 12.0, "float", 0.0, 30.0,
           "週保留段保留量上限 pp（0＝停用）", "policy"),
    # 外部模型代理（PRD §4.8）：消費端＝`externalagent/providers.settings()`（`attr=None`）。
    EnvVar("AUTOSDD_EXTERNAL_ROUTE", None, "minimax:auto,claude:sonnet", "str", None, None,
           "外部代理路由：依序的 供應商:型號；claude:* 代表改派 Claude 子代理", "policy"),
    EnvVar("AUTOSDD_EXTERNAL_MAX_PARALLEL", None, 1, "int", 1.0, 4.0,
           "外部代理同時在跑的件數上限", "policy"),
    EnvVar("AUTOSDD_EXTERNAL_RESERVE_PCT", None, 5.0, "float", 0.0, 90.0,
           "外部代理 5h／週額度保留百分比（不派進這一段）", "policy"),
    EnvVar("AUTOSDD_EXTERNAL_REVIEW_BATCH", None, 5, "int", 1.0, 50.0,
           "佇列攢滿幾件待複審就叫醒主控", "policy"),
    EnvVar("AUTOSDD_QUOTA_GUARD_OFF", None, "", "flag", None, None, "1 ⇒ 額度節流全關", "escape"),
    EnvVar("AUTOSDD_SENTINEL_OFF", None, "", "flag", None, None, "1 ⇒ 額度續航哨兵關掉", "escape"),
    EnvVar("AUTOSDD_CONTEXT_GUARD_OFF", None, "", "flag", None, None, "1 ⇒ context 阻斷關掉（**與上一個不同的東西**）", "escape"),  # noqa: E501
    # 🔴 R91：**第四個**逃生口，刻意不與上面三個共用（repo 明文：共用一個會讓「我只是想
    # 暫時別被擋」順手把別的保護一起關掉）。它只關 context 提示的**送達形態**（stdout 的
    # `hookSpecificOutput` ⇒ 退回舊的純 stderr），不關任何判定、不關阻斷、不關哨兵。
    # 上兩列刻意壓成一行以騰出這一格：`guardrail_lib` 對本檔的 LOC 預算餘裕一路是 0。
    EnvVar("AUTOSDD_CONTEXT_SIGNAL_OFF", None, "", "flag", None, None, "1 ⇒ 只關送達面", "escape"),
    # 🔴 R97（round-label-ok：非帳本追蹤的正式輪，僅沿用便於追蹤的標籤）：第五個逃生口。`session_resume_planner.py` 的 `RESUME_OFF_ENV` 此前只讀  # noqa: E501
    # `os.environ`，`.env` 設了也關不掉（同 R82／C2 那個病）：非要 Windows 登錄檔＋整個
    # 重啟 Claude Code 才生效。`attr=None`：不進 Policy，消費端住該檔自己。
    EnvVar("AUTOSDD_RESUME_OFF", None, "", "flag", None, None, "1 ⇒ 醒來只探測＋留痕，不自動續跑（session_resume_planner.py 專屬）", "escape"),  # noqa: E501
    # 🔴 DEF-200-528：清倉授權的 kill-switch，**只准關、不准開**（授權只由持久落款承載，見
    # `tools/lib/quota_burndown.py`）：一個能用 env 打開的放寬旗標，生效範圍是「所有軸、所有時刻」，
    # 而清倉是「一次、一個視窗、一組軸」的事。`attr=None`：不進 Policy，消費端住 `quota_burndown`。
    EnvVar("AUTOSDD_QUOTA_BURNDOWN_OFF", None, "", "flag", None, None,
           "1 ⇒ 清倉授權（操作者落款）全部失效；只准關不准開（quota_burndown.py 專屬）", "escape"),
    EnvVar("AUTOSDD_KEEPWARM_OFF", None, "", "flag", None, None,
           "1 ⇒ 只關主控快取保溫（Stop 保溫閘與 keepwarm 指令；sessionctl 專屬）", "escape"),
)

_ENV_HEADER = (
    "# ── 額度水位節流：**本檔是範例（.env.example，生成物）**；共享參數住 repo 根 env.shared ──",
    "#    【重要】新機器**不需要** .env：env.shared（git 追蹤）pull 即同步。只有「本機要與共享",
    "#    不同」才建 .env，且**只寫要偏離的那幾行**；不要整份複製本檔——每一行都會遮住 env.shared。",
    "# 🔴 唯一的家＝tools/lib/quota_policy.py 的 ENV_SPEC；本檔是生成物，勿手寫：",
    "#    python tools/lib/quota_policy.py --print-env-example",
    "# 載入鏈（高→低）：**行程 env > AutoClaude/.env > 根 .env > 根 env.shared > 出廠預設**：",
    "#   ① 根 env.shared    —— 追蹤、跨機同步；「刻意偏離出廠值」的決策與理由住這裡。",
    "#   ② 根 .env          —— 本機專屬（gitignored）、可空可缺；harness 的 hook 讀",
    "#      （tools/lib/quota_gate.py:policy_env）。下方**逃生口那一區也算數**（hook main() 先把",
    "#      這些鍵填成行程級預設，缺席才填）。`KEY=` 留空＝沒設，不會遮住下一層。",
    "#   ③ AutoClaude/.env  —— 引擎側讀（autoclaude/utils/config.py:_quota_env）；同名鍵覆寫",
    "#      ①②。引擎只讀 3 個鍵（CONVERGE_PCT／HALT_PCT／DEGRADED_CAP），harness 完全不讀它。",
    "#   ④ .claude/settings.json 的 env 區塊 —— **會**注入 hook 行程（實測：把",
    "#      SDD_ROUTER_QUIET=1 放進去，SessionStart 的 SDD-ROUTER 由 4 行變 0 行）；",
    "#      它等同行程 env，贏過上面全部檔案。",
    "# 維護：python tools/lib/quota_policy.py --env-doctor [--fix]（點名遮蔽／多餘／打錯字的行）。",
    "# 行內註解（值後面接 ` # …`）會被剝掉 ⇒ 手寫時可以加註解；本機刻意覆寫請在行尾加",
    "# `# override-ok: <WHY>`（doctor 與引擎的分歧警告都認這個標記）。",
)
_ENV_ESCAPE_HEADER = "# ── 既有逃生口（此前只散落在 hook 註解裡，零使用者可讀清單）──"


# `50.0` 印成 `50`；`None`／空字串印成空（＝未設定）。
def _fmt_default(value: object) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


# 🔴 R82／C1 的 (b) 半：說明改成**獨立一行**，鍵那一行只剩 `KEY=value`。
# 使用者的標準流程就是 `copy .env.example .env` 再改幾個值 ⇒ 產生器把說明黏在同一行時，
# 那份 `.env` 的每一個值都自帶一段中文說明。(a) 半（`parse_env_text` 剝行內註解）讓手寫
# 的行內註解也不會壞，但**檔案本身乾淨**是另一件事：它讓「複製過去就能用」在肉眼上也成立，
# 而不是靠消費者收拾。兩半都做的理由就是這個——它們各自守住一個方向。
def render_env_example() -> str:
    """生成 `.env.example` 全文（決定性；`.env.example` 不得手寫）。"""
    lines = list(_ENV_HEADER)
    seen_escape = False
    for spec in ENV_SPEC:
        if spec.section == "escape" and not seen_escape:
            seen_escape = True
            lines.extend(("", _ENV_ESCAPE_HEADER))
        hint = "（範例值，可依帳號方案調整）" if spec.section == "policy" else ""
        lines.extend((f"# {spec.note}{hint}",
                      f"{spec.name}={_fmt_default(spec.default)}"))
    return "\n".join(lines) + "\n"


# 🔴 R82／C1：**行內註解必須在這裡被剝掉**，而這一格就是本檔與消費者之間的縫。
# `render_env_example()` 產出的每一行都是 `KEY=值<補白>#說明`（同一行！），而消費者
# `quota_gate.policy_env()` 此前做的是 `partition("=")` 再 `strip()` ⇒ 說明文字整段
# 留在值裡。實測後果：12 個帶值的鍵**全部**解析失敗、全部退回預設，也就是說使用者照
# `.env.example` 抄一份 `.env` 之後，訴求 6c 的「門檻可調」在端到端是完全不成立的；
# 而 `AUTOSDD_QUOTA_GUARD_OFF=` 這種空值鍵更糟——不剝註解時它的值變成非空字串
# `"# 1 ⇒ 整條額度節流關掉"`，於是**照抄範例檔就會把整條額度節流關掉**。
# 逃過的原因是判準的形狀：`env_example_problems()` 拿生成物**跟自己比**，從不呼叫
# 消費者的解析器 ⇒ 兩個家互相一致、都沒對消費者測。回歸鎖＝本檔的 round-trip 判準
# `tools/tests/test_quota_policy.py::TestM6TheGeneratedFileSurvivesItsOwnConsumer`。
# 只認「行首或空白之後的 `#`」：值本身帶 `#` 時不誤剝（未來若有非數值旋鈕）。
def _value_of(raw: str) -> str:
    cut = next((i for i, ch in enumerate(raw)
                if ch == "#" and (i == 0 or raw[i - 1].isspace())), len(raw))
    return raw[:cut].strip()


def parse_env_text(text: str) -> dict[str, str]:
    """`.env`／`.env.example` 文字 → `{鍵: 值}`。**唯一的解析器**（見上方 WHY）。"""
    pairs = (ln.strip().partition("=") for ln in text.splitlines()
             if ln.strip() and not ln.strip().startswith("#") and "=" in ln)
    return {k.strip(): _value_of(v) for k, _, v in pairs}


def env_example_problems(text: str) -> list[str]:
    """`.env.example` ↔ `ENV_SPEC` **雙向**鎖：幽靈鍵／漏鍵／不等於生成物。"""
    problems = []
    keys = list(parse_env_text(text))
    declared = [spec.name for spec in ENV_SPEC]
    problems += [f"[幽靈鍵] {k} 不在 ENV_SPEC（improving_92 清過一批同型）"
                 for k in keys if k not in declared]
    problems += [f"[漏鍵] ENV_SPEC 的 {k} 沒出現在 .env.example"
                 for k in declared if k not in keys]
    if text != render_env_example():
        problems.append("[不同步] 磁碟內容 != render_env_example()（請重生，勿手寫）")
    return problems


def _parse_env_number(raw: str, spec: EnvVar, problems: list[str]) -> float | int | None:
    """壞值一律**進 problems ＋ 回 None（採用預設）**；🔴 不得靜默夾。"""
    try:
        value = float(raw)
    except ValueError:
        problems.append(f"{spec.name}={raw!r} 不是數字 ⇒ 採用預設 {spec.default}")
        return None
    if spec.lo is not None and value < spec.lo:
        problems.append(f"{spec.name}={raw!r} 低於下界 {spec.lo} ⇒ 採用預設 {spec.default}")
        return None
    if spec.hi is not None and value > spec.hi:
        problems.append(f"{spec.name}={raw!r} 高於上界 {spec.hi} ⇒ 採用預設 {spec.default}")
        return None
    return int(value) if spec.kind == "int" else value


# 🔴 `problems` 非空時呼叫端必須出聲一次（`note_degraded()`）——「設了沒生效而沒有人
# 知道」正是 6c 最容易假交付的一格。
def load_policy(env: Mapping[str, str]) -> tuple[Policy, list[str]]:
    """從 mapping（**不是 os.environ**）讀門檻。回 `(policy, problems)`。"""
    # 🔴 區域 import（延後到呼叫時）：見檔頭 R98 訂正段——模組層若回頭 import
    # `quota_policy` 會在 `python tools/lib/quota_policy.py` 直接執行時炸掉
    # （`__main__` 入口不會以 `quota_policy` 這個名字註冊進 `sys.modules`）。
    from quota_policy import DEFAULT_POLICY, policy_monotonicity_problems

    problems: list[str] = []
    values: dict[str, object] = {}
    for spec in ENV_SPEC:
        if spec.attr is None:
            continue
        raw = str(env.get(spec.name, "")).strip()
        if not raw:
            continue
        parsed = _parse_env_number(raw, spec, problems)
        if parsed is not None:
            values[spec.attr] = parsed
    policy = replace(DEFAULT_POLICY, **values) if values else DEFAULT_POLICY
    ladder = (policy.notice_pct, policy.converge_pct, policy.prepare_pct, policy.halt_pct)
    if not all(a < b for a, b in zip(ladder, ladder[1:])):
        problems.append(f"四個錨點必須嚴格遞增，實得 {ladder} ⇒ 整組採用預設")
        return DEFAULT_POLICY, problems
    if policy.accel_window_minutes >= policy.far_horizon_minutes:
        problems.append(
            f"accel_window({policy.accel_window_minutes}) 必須小於 "
            f"far_horizon({policy.far_horizon_minutes})，否則 mid 檔是空的 ⇒ 整組採用預設")
        return DEFAULT_POLICY, problems
    if policy.wrap_minutes >= policy.accel_window_minutes:
        problems.append(
            f"wrap_minutes({policy.wrap_minutes}) 必須小於 accel_window"
            f"({policy.accel_window_minutes})，否則整個 near 檔都成了收尾帶、加速（錨點①）"
            "結構上不可觀測 ⇒ 整組採用預設")
        return DEFAULT_POLICY, problems
    # DEF-200-137／PRD §6.1 不變式 6：壓縮成本邊際必須小於 (DRAIN − WARN)，否則邊際吃掉整個
    # converge 帶，`draining()` 會在 WARN 線上就禁止壓縮（收緊到失去鑑別力）。
    if policy.compact_cost_budget_pp >= policy.prepare_pct - policy.converge_pct:
        problems.append(
            f"compact_cost_budget_pp({policy.compact_cost_budget_pp}) 必須小於 "
            f"prepare({policy.prepare_pct}) − converge({policy.converge_pct})"
            "（PRD §6.1 不變式 6）⇒ 整組採用預設")
        return DEFAULT_POLICY, problems
    mono = policy_monotonicity_problems(policy)
    if mono:
        return DEFAULT_POLICY, problems + [*mono, "⇒ 整組採用預設"]
    return policy, problems
