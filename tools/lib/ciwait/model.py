"""CI 非綠看板的凍結型別與常數（TCS-Autopilot §9.13 (a)；只有型別，沒有行為；要改先改規格）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

NONGREEN = ("failure", "cancelled", "skipped", "timed_out", "startup_failure",
            "action_required", "neutral", "stale")
#: 預跑暫存分支前綴（等待端＝第一線、看板守護＝後備）。
PREFLIGHT_PREFIX = "ci-preflight/"
#: 看板守護與接力；舊版重跑＝舊機制復活，所以取到證據前不重跑；等待推送的 CI 時也不算。
SELF_WORKFLOWS = frozenset({"ci-red-guard", "ci-red-relay"})
#: 刻意造紅的驗收分支：不重跑、不算重複發生、不派修，分支收掉即封存。
E2E_PREFIX = "ci-e2e/"
#: 紅燈探針 workflow：紅一律是刻意造的（含在 main 手動派的），不派修。
E2E_WORKFLOW = "ci-e2e-probe"
#: main 綠解不掉的群寫進理由、缺陷群 Issue 與派修任務書的同一句。
ONLY_ROOTED = "main 綠不會自動解除，只收 rooted 判定"


class ReadError(RuntimeError):
    """GitHub／git 讀取失敗或不完整；呼叫端一律轉 trust=unknown。"""


class State(StrEnum):
    TRIAGE = "triage"
    RERUN = "rerun"
    FIXING = "fixing"
    BLOCKED = "blocked"
    FIXED = "fixed"
    ARCHIVED = "archived"


TERMINAL = frozenset({State.FIXED, State.ARCHIVED})


@dataclass(frozen=True)
class RunFact:
    id: int
    attempt: int
    workflow: str
    path: str
    event: str
    branch: str
    sha: str
    status: str
    conclusion: str
    created_at: datetime
    updated_at: datetime
    url: str = ""


@dataclass(frozen=True)
class FixProof:
    sha: str
    run_id: int
    jobs: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    collected: bool = False
    category: str = "unknown"   # CATEGORIES 除 regression ∪ {superseded, cancelled, time-gate}
    failed_jobs: tuple[str, ...] = ()
    failed_steps: tuple[str, ...] = ()
    failed_tests: tuple[str, ...] = ()
    log_tail: str = ""
    log_expired: bool = False
    extract_failed: bool = False
    fix: FixProof | None = None
    group: str = ""             # 成因群鍵
    verdict: str = ""           # "" | "rooted" | "bypassed" | "open"
    issue: int = 0              # 缺陷群 Issue 編號；0＝尚未立
    capacity_streak: int = 0
    branch_tip: bool = False
    on_main: bool = False       # 已查明紅提交在 main 上（不再查 never_landed）
    never_landed: bool = False  # 紅提交從未進 main 且分支／PR 已收掉
    seen_green: str = ""        # 修復證明已查到哪一支 main 綠（完成時刻）
    rerun_errors: int = 0       # 這個 attempt 上重跑／改道被 GitHub 拒絕的次數
    last_error: str = ""        # 最近一次被拒的原文（截短）
    attempt: int = 0            # 本份證據取自哪個 attempt（0＝未記）
    verdict_fix: str = ""       # `rooted` 記下的修復提交
    verdict_at: str = ""        # `rooted` 的判定時刻
    covered: bool = False       # 已查明：建立於判定前且不含修復提交（才可封存）
    recurred: bool = False      # 根治判定後復發
    repeated: bool = False      # 同成因在 2 支以上從未進 main 的提交上出現
    legacy_guard: bool = False  # 舊版守護／接力的紅：重跑會復活舊機制


@dataclass(frozen=True)
class Policy:
    rerun_window_days: int = 30
    max_attempts: int = 50
    must_rerun_by_days: int = 25
    triage_hours: int = 2
    term_hours: int = 72
    backoff_minutes: tuple[int, ...] = (15, 30, 60, 120, 720)   # 末值重複使用
    reroute_after: int = 2
    macos_workflows: tuple[str, ...] = ("macos-compat-ci",)
    delete_ephemeral: bool = False   # 刪除 GitHub run 紀錄須掌舵者開啟（REQ-AP-CI-45）


@dataclass(frozen=True)
class Item:
    run: RunFact
    state: State
    owner: str                  # "guard"｜"master"｜"helmsman"｜"issue#<n>"｜""（僅終態）
    action: str                 # ""｜"rerun_failed"｜"rerun_all"｜"reroute"｜"open_group"
    reason: str                 # 人讀；代號 never_landed｜timeout｜needs_verdict 為兩端約定
    first_seen: datetime
    due: datetime | None
    triage_due: datetime
    term_due: datetime
    backlog: bool = False
    evidence: Evidence = field(default_factory=Evidence)


@dataclass(frozen=True)
class Trust:
    ok: bool
    reason: str = ""
    github: tuple[tuple[str, int], ...] = ()   # (結論, total_count)
    listed: tuple[tuple[str, int], ...] = ()


@dataclass
class Board:
    generated_at: datetime
    trust: Trust
    items: list[Item]
    in_flight: list[int] = field(default_factory=list)
    resolved: list[dict] = field(default_factory=list)   # {id, attempt, how: green|deleted, at}
    signals: list[dict] = field(default_factory=list)    # {key, run, at}
    rebuilt_at: str = ""       # 看板分支不見後重建的時刻（期限自此重算）
    quiet_flaky: int = 0       # 窗內沒再犯、Issue 仍開的偶發群數
    total: int = 0             # 這份清單時 GitHub 的 run 總數
    full_at: str = ""          # 最近一次全量讀清單的時刻
    proof_at: str = ""         # 最近一輪舊紅修復證明比對的時刻（至多每小時一輪）
    sent: list[int] = field(default_factory=list)    # 上一趟發過重跑的 run（下趟單獨重讀）
    notes: list[str] = field(default_factory=list)   # 缺陷群 Issue 操作失敗（下趟補做）
    tip_jobs: str = ""         # main 最新提交 job 層的略過／取消
    tip_key: str = ""          # 上面那行算自哪些 run（沒變就不重讀）
