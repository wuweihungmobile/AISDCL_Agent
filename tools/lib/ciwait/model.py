"""CI 非綠看板的凍結型別與常數（TCS-Autopilot §9.13 (a)；只有型別，沒有行為；要改先改規格）。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum

NONGREEN = ("failure", "cancelled", "skipped", "timed_out", "startup_failure",
            "action_required", "neutral", "stale")
#: 預跑暫存分支前綴（等待端＝第一線、看板守護＝後備）。
PREFLIGHT_PREFIX = "ci-preflight/"
#: 已退役的 workflow（2026-12-30；GitHub 上舊紀錄仍在）：舊紅不重跑、清理時一起清。
RETIRED_WORKFLOW = "ci-red-relay"
#: 看板守護與已退役者；舊版重跑＝舊機制復活，所以取到證據前不重跑；等待推送的 CI 時也不算。
SELF_WORKFLOWS = frozenset({"ci-red-guard", RETIRED_WORKFLOW})
#: 刻意造紅的驗收分支：不重跑、不算重複發生、不派修，分支收掉即封存。
E2E_PREFIX = "ci-e2e/"
#: 紅燈探針 workflow：紅一律是刻意造的（含在 main 手動派的），不派修。
E2E_WORKFLOW = "ci-e2e-probe"
#: run 綠、裡面有 job 紅（job 層 `continue-on-error`）：GitHub 的結論是 success，看板用這個值列入。
HIDDEN = "job_failure"
#: 會把 job 紅藏進綠 run 的 workflow → 哪些事件才會跑到那支 job（空＝全部）。
#: 鎖：test_ci_hidden_red_lock（對照各 workflow 檔的 job 層 `continue-on-error`）。
HIDDEN_WORKFLOWS = {
    "Mutation On-Change (token_guard)": (),
    "PG E2E (Labeled PR)": (),
    "macos-compat-ci": ("schedule", "workflow_dispatch"),
    "windows-compat-ci": ("schedule", "workflow_dispatch"),
}
#: main 綠解不掉的群寫進理由、缺陷群 Issue 與派修任務書的同一句。
ONLY_ROOTED = "main 綠不會自動解除，只收 rooted 判定"
#: 成因類別「從沒開始跑」：非綠的 job 全是零步驟、GitHub 註記帳號付款失敗（`neverstarted`）。
NEVER_STARTED = "never-started"
#: 重跑到點、但同一支 workflow 已有別的 run 在跑而沒發：在排隊，不是沒人管（上限見 `gate`）。
YIELD = "yield"
#: 處置「取消卡死的排隊」，與排隊多久算卡死：GitHub 有時收下重跑卻沒真的排進去，那支 run 不會自己結
#: 束。領不到機器的工作它 15～21 分就放棄（2026-12-26 量 21 個），所以 6 小時不會誤認正常排隊。
CANCEL_STUCK, QUEUE_DEAD = "cancel_stuck", timedelta(hours=6)
#: GitHub 收下重跑、自己卻還沒排進去時，取消與再按一次重跑都不准，回覆原文帶這一句（2026-12-26
#: run 51351334085；前一支卡了兩天才准取消）。誰都動不了：不算我們被拒，每趟再試。
NOT_QUEUED = "has not yet queued"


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


class Excuse(StrEnum):
    """非綠的合理理由（封閉；由證據推得，不收文字）。判定住 `gate.excuse`。"""
    CAPACITY_RETRY = "capacity_retry"
    EXTERNAL_RETRY = "external_retry"
    FIXED = "fixed"
    ROOTED = "rooted"
    PREFLIGHT_CAUGHT = "preflight_caught"
    NEVER_LANDED = "never_landed"
    CANDIDATE_PROVEN = "candidate_proven"     # 沒進 main 的試跑紅，候選的試跑逐支列名通過
    AWAITING_APPROVAL = "awaiting_approval"   # 外部 PR 等掌舵者核准
    FOREIGN_PR = "foreign_pr"                 # 外部 PR 自己的紅：程式不在本 repo
    LEGACY = "legacy"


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
    head_repo: str = ""         # 來源不是本 repo 時的 repo 全名（fork 的 PR）；本 repo 或不知道＝空


#: GitHub 扣著排不進去、又滿重跑期限的試跑分支 run：沒有人能動它，封存時寫的原因。
HELD_EXPIRED = "GitHub 扣著排不進去已滿重跑期限（取消與重跑都不受理）：到期封存，不是修好"


def stuck_in_queue(run: RunFact, now: datetime) -> datetime | None:
    """排隊太久沒開始（不算有人在跑，也不會自己結束）就回到點的那一刻；其餘回 None。"""
    due = run.updated_at + QUEUE_DEAD
    return due if run.status == "queued" and now > due else None


@dataclass(frozen=True)
class FixProof:
    sha: str
    run_id: int
    jobs: tuple[str, ...]
    #: 憑什麼算修好：proven（原測試逐支列名通過）｜declared:<提交>｜touched:<檔>（抽不到測試名的紅）
    #: ｜no-code（沒機器、取消等，沒有程式可修）｜unproven（滿 30 天的才收，守衛不採計）｜空＝舊程式
    #: 標的，沒有證明，由 `takeover` 排進重查
    tests: str = ""


@dataclass(frozen=True)
class Evidence:
    collected: bool = False
    category: str = "unknown"   # classify.CATEGORIES 除 regression，另加取證自己認的幾類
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
    fix_gap: str = ""           # 之後 main 綠過、卻不算修好：缺什麼
    gap_kind: str = ""          # 上面那句是哪一種（`proof.Proof.kind`；`exits` 依它給出路）
    gap_run: int = 0            # 上面那句說的是哪一支綠 run
    gap_names: tuple[str, ...] = ()   # 改了名的是哪幾支 job 或步驟
    seen_green: str = ""        # 修復證明已查到哪一支 main 綠（完成時刻）
    rerun_errors: int = 0       # 這個 attempt 上重跑／改道被 GitHub 拒絕的次數
    last_error: str = ""        # 最近一次被拒的原文（截短）
    attempt: int = 0            # 本份證據取自哪個 attempt（0＝未記）
    verdict_fix: str = ""       # `rooted` 記下的修復提交
    verdict_at: str = ""        # `rooted` 的判定時刻
    verdict_proof: str = ""     # `rooted` 驗過的測試證據（哪支綠 run、怎麼證明）
    covered: bool = False       # 已查明：建立於判定前且不含修復提交（才可封存）
    recurred: bool = False      # 根治判定後復發
    repeated: bool = False      # 同成因在 2 支以上從未進 main 的提交上出現
    legacy_guard: bool = False  # 舊版守護的紅：重跑會復活舊機制
    reopened: bool = False      # 守衛接手時從舊看板帶過來、給一次寬限的（`takeover.deadline`）
    probed: int = 0             # 用第幾版判準問過「從沒開始跑」（`neverstarted.PROBE`）
    judged: int = 0             # 最新那次沒跑成，證據取自哪一次（0＝就是最新那次；`lastrun`）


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
    #: 早於此刻的舊守護取消／略過與刻意探針算 `legacy`；之後的不算（機制已改，不該再有）。
    #: None＝取看板首次上線時刻 `Board.started_at`：不寫死日期，上線延後也不必改
    excuse_cutoff: datetime | None = None
    delete_ephemeral: bool = False   # 刪除 GitHub run 紀錄須掌舵者開啟（REQ-AP-CI-45）


@dataclass(frozen=True)
class Item:
    run: RunFact
    state: State
    owner: str                  # "guard"｜"master"｜"helmsman"｜"issue#<n>"｜""（僅終態）
    #: ""｜"rerun_failed"｜"rerun_all"｜"reroute"｜"cancel_stuck"｜"open_group"
    action: str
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
    started_at: str = ""       # 看板首次上線的時刻（重建時取固定 Issue 的建立時刻；空＝不知道）
    rebuilt_at: str = ""       # 看板分支不見後重建的時刻（只是紀錄：期限不從這裡起算）
    guarded_at: str = ""       # 守衛版程式首次寫這份看板的時刻（空＝還是舊程式寫的）
    verdicts: list[dict] = field(default_factory=list)   # 根治判定（`verdicts`；Issue 只是顯示）
    quiet_flaky: int = 0       # 窗內沒再犯、Issue 仍開的偶發群數
    total: int = 0             # 這份清單時 GitHub 的 run 總數
    full_at: str = ""          # 最近一次全量讀清單的時刻
    proof_at: str = ""         # 最近一輪舊紅修復證明比對的時刻（至多每小時一輪）
    sent: list[int] = field(default_factory=list)    # 上一趟發過重跑的 run（下趟單獨重讀）
    notes: list[str] = field(default_factory=list)   # 缺陷群 Issue 操作失敗（下趟補做）
    tip_jobs: str = ""         # main 最新提交 job 層的略過／取消
    missed_since: str = ""     # 自何時起每趟都因暫時讀不到 GitHub 而沒更新完（成功一趟即清空）
    missed_why: str = ""
    hidden_seen: list[str] = field(default_factory=list)   # 已看過 job 層的綠 run（`id.attempt`）
    hidden_pending: int = 0    # 還沒看過 job 層的綠 run 支數（>0＝不知道有沒有藏著的紅）


def outside(fact: RunFact) -> bool:
    """外部 PR（來源 repo 不是本 repo）的 run：程式不在我們手上，不擋 main，只列名。"""
    return bool(fact.head_repo) and fact.event.startswith("pull_request")


def causeless(fact: RunFact) -> bool:
    """沒有成因可歸群、不必等立單的：外部 PR，或還等人核准、一個 job 都沒跑過的。"""
    return outside(fact) or fact.conclusion == "action_required"


def as_listed(fact: RunFact) -> RunFact:
    """看板上的 `HIDDEN` 項換回 GitHub 清單上的結論（對帳與清單用）。"""
    return replace(fact, conclusion="success") if fact.conclusion == HIDDEN else fact
