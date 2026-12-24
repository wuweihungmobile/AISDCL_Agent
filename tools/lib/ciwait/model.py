"""CI 非綠看板的凍結型別與常數（TCS-Autopilot §9.13 (a)；只有型別，沒有行為；要改先改規格）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

NONGREEN = ("failure", "cancelled", "skipped", "timed_out", "startup_failure",
            "action_required", "neutral", "stale")
#: 預跑暫存分支前綴（等待端＝第一線、看板守護＝後備）。
PREFLIGHT_PREFIX = "ci-preflight/"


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
