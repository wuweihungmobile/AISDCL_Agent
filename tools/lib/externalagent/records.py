"""外部模型代理的共用契約：資料型別、可注入的外界（Deps）、執行紀錄讀寫、末行判決。

本檔是兩個開發包的介面，改欄位要兩邊同意。只依賴標準庫。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

#: 判決字 → 行程 rc（所有子指令的末行都是 `EA_VERDICT=<字> k=v …`）。
RC = {
    "ok": 0, "pass": 0, "batch_ready": 0, "queue_empty": 0, "gate_pass": 0,
    "fail": 1, "needs_human": 1, "gate_blocked": 1,
    "refused": 2, "use_claude": 2,
    "budget": 3, "quota": 3, "rate": 3,
    "error": 4, "timeout": 4, "stalled": 4, "stopped": 4, "main_gone": 4,
}
#: 這些判決停在可 `run --resume` 的狀態（state=paused）。
RESUMABLE = ("budget", "quota", "rate", "timeout", "stalled", "stopped", "main_gone")


class Refused(Exception):
    """起跑前拒絕；`reason` 是不含空白的代號（印在 `reason=`），`detail` 給人看。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason} {detail}".strip())
        self.reason, self.detail = reason, detail


@dataclass(frozen=True)
class Task:
    path: str
    task_type: str                      # search｜docs｜tests｜code｜design
    size: str                           # S｜M｜L
    allow: tuple[str, ...]              # 空＝唯讀件（任何差異即 fail）
    verify: tuple[str, ...]             # repo 根起跑的 bash 指令
    body: str
    priority: int = 5                   # 佇列用，大的先做
    fake_scenario: str = ""             # 只有 fake 供應商讀它


@dataclass(frozen=True)
class Model:
    cli_suffix: str
    window_units: int


@dataclass(frozen=True)
class Provider:
    name: str
    host: str
    base_url: str
    quota: str
    auto: tuple[str, ...]
    effort: str
    compact_window: int
    models: Mapping[str, Model]
    models_url: str = ""
    quota_url: str = ""
    key_env: str = ""
    key_prefix: str = ""
    fake: bool = False


@dataclass(frozen=True)
class Size:
    est: int
    cap: int
    max_sec: int


@dataclass(frozen=True)
class Config:
    providers: Mapping[str, Provider]
    weights: Mapping[str, float]
    sizes: Mapping[str, Size]
    forbidden: tuple[str, ...]
    checks: tuple[str, ...]


@dataclass(frozen=True)
class Settings:
    route: tuple[str, ...]              # ("minimax:auto", "claude:sonnet")
    max_parallel: int
    reserve_pct: float
    review_batch: int


@dataclass(frozen=True)
class Quota:
    left_5h: float                      # 剩餘百分比 0～100；端點回「不限」＝100
    reset_5h: float                     # epoch 秒；不限＝0
    left_week: float
    reset_week: float


@dataclass
class Usage:
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0


@dataclass(frozen=True)
class Decision:
    """派給誰；`provider` 空＝沒有外部候選可用（`verdict` 說為什麼）。"""
    verdict: str                        # ok｜use_claude｜refused｜budget
    reason: str
    provider: str = ""
    model: str = ""
    units_cap: int = 0
    units_est: int = 0
    quota: Quota | None = None
    lines: tuple[str, ...] = ()         # 給人看的決定與理由


@dataclass
class Record:
    id: str
    created_at: float
    provider: str
    model: str
    task_type: str
    size: str
    brief_path: str
    base: str                           # 程式碼提交 sha
    repo: str                           # 來源 repo（主樹根；入學考＝考題 repo）
    session_id: str
    main_sid: str = ""
    exec_pid: int = 0
    exec_token: str = ""
    state: str = "running"              # running｜paused｜done
    verdict: str = ""
    reason: str = ""
    finished_at: float = 0.0
    attempts: int = 1                   # resume／退改各加一
    usage: Usage = field(default_factory=Usage)     # 各段累加
    units: int = 0
    units_cap: int = 0
    pct_before: float = -1.0            # 5h 已用%；-1＝量不到
    pct_after: float = -1.0
    window_end: float = 0.0             # 前後窗結束時刻不同＝0
    solo: bool = True                   # 期間沒有別件重疊（校準只用 solo）
    fake: bool = False
    exam: bool = False                  # 考試件：不進分級、估計、合入
    accept: str = "na"                  # pass｜fail｜na
    accept_reasons: list[str] = field(default_factory=list)
    review_required: bool = True
    review: dict = field(default_factory=dict)       # verdict/by/p1/p2/claude_tokens/note/at/diff
    branch: str = ""
    worktree: str = ""


def _now() -> float:
    return time.time()


def _run(*args, **kwargs):
    kwargs.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return subprocess.run(*args, **kwargs)


def _popen(*args, **kwargs):
    kwargs.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return subprocess.Popen(*args, **kwargs)


@dataclass
class Deps:
    """外界全部從這裡進來；單元測試全換掉，不需要 docker 與網路。"""
    home: Path                                          # ~/.autosdd/external_agent
    repo: Path                                          # 主樹根
    env: Mapping[str, str]                              # 行程環境
    #: (url, headers, body) → (狀態碼, 本文)；連不上＝(0, 原因)
    http: Callable[[str, dict, bytes | None], tuple[int, str]]
    alive: Callable[[int, str], bool]                   # proc_identity.same_process
    token: Callable[[int], str | None]                  # proc_identity.start_token
    registry: Callable[[], list[dict]]                  # claude_session_registry.registry_rows
    run: Callable = _run                                # subprocess.run 形（docker 與 git 都走它）
    popen: Callable = _popen
    now: Callable[[], float] = _now
    sleep: Callable[[float], None] = time.sleep
    emit: Callable[[str], None] = print
    worktree_root: Path = Path()
    started: float = 0.0                                # 本行程起跑時刻（`halted` 用）

    def run_dir(self, run_id: str) -> Path:
        return self.home / "runs" / run_id


def write_json(path: Path, data: object) -> None:
    """原子寫入（先寫暫檔再換名）；Windows 上換名撞到讀者就重試。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def halted(deps: Deps, run_id: str = "") -> bool:
    """有人要停：這一件的 `halt`，或**本行程起跑之後**下的 `stop --all`。

    比時間而不是「檔案在就停、起跑時先刪」：刪檔會把別的行程還沒看到的停止令一起刪掉；
    只看各件自己的 `halt`，則停止令落在「紀錄還沒寫出來」那一刻時，那件會照跑到完。"""
    if run_id and (deps.run_dir(run_id) / "halt").exists():
        return True
    try:
        return float((deps.home / "halt").read_text(encoding="utf-8")) >= deps.started
    except (OSError, ValueError):
        return False


def save(deps: Deps, rec: Record) -> None:
    write_json(deps.run_dir(rec.id) / "record.json", asdict(rec))


def load(deps: Deps, run_id: str) -> Record | None:
    try:
        data = json.loads((deps.run_dir(run_id) / "record.json").read_text(encoding="utf-8"))
        known = {f.name for f in fields(Record)}
        data = {k: v for k, v in data.items() if k in known}
        data["usage"] = Usage(**data.get("usage", {}))
        return Record(**data)
    except (OSError, ValueError, TypeError):
        return None


def all_records(deps: Deps) -> list[Record]:
    """按建立時間排序；壞檔略過（`status` 另行列出壞檔目錄名）。"""
    folder = deps.home / "runs"
    found = [load(deps, p.name) for p in folder.iterdir()] if folder.is_dir() else []
    return sorted((r for r in found if r), key=lambda r: (r.created_at, r.id))


def verdict(deps: Deps, word: str, **pairs: object) -> int:
    """印末行並回 rc；值內空白換成底線。"""
    tail = "".join(f" {k}={'_'.join(str(v).split()) or '-'}" for k, v in pairs.items())
    deps.emit(f"EA_VERDICT={word}{tail}")
    return RC[word]
