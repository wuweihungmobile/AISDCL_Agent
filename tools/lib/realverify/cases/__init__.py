"""案例登記與自動發現：`cases/*.py` 內以 `@case(...)` 裝飾的函式在 `discover()`
時自動登記（多包並行不搶登記檔）。

案例函式簽名 `fn(ctx: CaseContext) -> None`：不 raise＝過；`ctx.check(False,
"…")`／AssertionError＝失敗；
`EnvMissing`＝環境缺件（runner 回 rc 2）。案例 id 取 `RV-<家族字母><序號>`，並在
`docs/06_quality/RealVerify_Protocol/cases.json` 登記對應的 V／AT／DEF。
"""

from __future__ import annotations

import functools
import importlib
import inspect
import pkgutil
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from lib import link_safe_remove, sandbox_scope

from .. import fakeclaude, leases, sched, snapshot
from ..driver import RunResult, run_claude
from ..sandbox import Sandbox, kept_dir
from ..transcript import Transcript


class CaseFail(AssertionError):
    pass


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    fn: Callable[[CaseContext], None]
    refs: tuple[str, ...] = ()
    long: bool = False  # 長等案例（如保溫 55 分鐘）：只在 --long／nightly 跑
    uses_sched: bool = False  # 用真 schtasks（掃殘用；取鎖看 sched_scope，runner 不持鎖）  # noqa: E501
    lease_minutes: int = 0  # 宣告的租約上限（分；0＝用 `sandbox_scope.LEASE_MAX`，上限 `LEASE_CAP`，REQ-SE-03）  # noqa: E501
    sched_scope: str = "case"  # case＝@case 包整案取鎖（短案例）；section＝案例內 ctx.sched_section() 自包  # noqa: E501
    spends_quota: bool = False  # REQ-QW-80：會起真 claude（燒額度）


REGISTRY: dict[str, Case] = {}


def _locked_whole_case(fn: Callable[[CaseContext], None]) -> Callable[[CaseContext], None]:
    """短 sched 案例（無長等待）的包法：整個案例函式在 `sched_lock` 內。
    取鎖點由 runner 移到案例登記處，soak／長等待案例改 `sched_scope="section"` 自包（REQ-WP-110）。"""  # noqa: E501
    @functools.wraps(fn)
    def inner(ctx: CaseContext) -> None:
        with sched.sched_lock():
            fn(ctx)
    return inner


def _calls_claude(fn: Callable) -> bool:
    """未明寫時的保守預設：案例所在模組有呼叫 `run_claude(` ⇒ 視為會燒額度
    （寧可多延後整批，不在牆前起 claude）。"""
    try:
        return "run_claude(" in inspect.getsource(inspect.getmodule(fn))
    except (OSError, TypeError):
        return False


def case(case_id: str, family: str, *, refs: tuple[str, ...] = (), long: bool = False, sched: bool = False,  # noqa: E501
         lease_minutes: int = 0, sched_scope: str = "case", spends_quota: bool | None = None):
    if sched_scope not in ("case", "section"):
        raise ValueError(f"sched_scope 只收 case／section：{sched_scope!r}")

    def deco(fn: Callable[[CaseContext], None]):
        if case_id in REGISTRY:
            raise ValueError(f"重複的案例 id：{case_id}")
        body = _locked_whole_case(fn) if sched and sched_scope == "case" else fn
        REGISTRY[case_id] = Case(case_id, family, body, tuple(refs), long, sched, lease_minutes, sched_scope,  # noqa: E501
                                 _calls_claude(fn) if spends_quota is None else spends_quota)
        return fn
    return deco


@dataclass
class CaseContext:
    case_id: str
    sandboxes: list[Sandbox] = field(default_factory=list)
    sched_names: list[str] = field(default_factory=list)
    evidences: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    lease_minutes: int = 0
    extra_tokens: list[str] = field(default_factory=list)  # 快照字樣補充（例：正式目標替身 repo 的名稱／sid）  # noqa: E501
    kept_trees: list[tuple[str, Path, tuple[str, ...]]] = field(default_factory=list)  # 失敗才複製的額外目錄  # noqa: E501
    started: float = field(default_factory=time.time)  # 案例開跑時刻（REQ-QW-81 比對 halt 標記）
    scratch: list[Path] = field(default_factory=list)  # `tmpdir` 建的目錄，`close` 刪

    # ---- 建構 ----
    def sandbox(self, probe_hooks: bool = True) -> Sandbox:
        """建沙盒（repo 外、git init、含探針 hook 檔）；`probe_hooks=True` 另把探針掛上 SessionStart／UserPromptSubmit／Stop。"""  # noqa: E501
        sb = Sandbox.create()
        self.sandboxes.append(sb)
        if probe_hooks:
            sb.add_probe_hooks()
        return sb

    def tmpdir(self, prefix: str) -> Path:
        """案例自用的暫存目錄（沙盒外）；收尾由 `close` 刪，案例不用自己管。"""
        self.scratch.append(Path(tempfile.mkdtemp(prefix=prefix)))
        return self.scratch[-1]

    def run_claude(self, sb: Sandbox, prompt: str, **kw) -> RunResult:
        return run_claude(sb, prompt, **{"since": self.started, **kw})

    def transcript(self, sb: Sandbox) -> Transcript:
        return Transcript.for_sid(sb.sid)

    def sched_register(self, name: str, run_at_local_iso: str, arguments: str, *,
                       s4u_workdir: str | None = None) -> dict:
        """登記一次性排程（先記租約帳）。`s4u_workdir` 給了＝S4U 身分登記（RV-WP71，需提權；否則 `EnvMissing`）。"""  # noqa: E501
        n = sched.rv_name(name)
        self.sched_names.append(n)
        return leases.register_once(n, run_at_local_iso, arguments, s4u_workdir=s4u_workdir)

    def sched_section(self, timeout_s: float | None = None):
        """`sched_scope="section"` 案例用：只在實際改動排程的區段取全域鎖，離開即釋放；
        長等待放在區段外。區段不可巢狀（鎖是 O_EXCL 檔，不可重入）。"""  # noqa: E501
        return sched.sched_lock(timeout_s)

    def sched_track(self, name: str) -> str:
        """被測產品代為註冊排程時（案例只知道名字）：**註冊前**先把名字記上租約帳，收尾由帳撤銷。"""
        n = leases.track(name)
        self.sched_names.append(n)
        return n

    # ---- 副作用租約與替身（REQ-SE-03／27／50）----
    def grant_side_effects(self, sb: Sandbox, minutes: int | None = None, window: bool = True) -> datetime:  # noqa: E501
        """授與沙盒租約（預設拒絕，案例當下明示；存 `min(now+minutes, now+min(宣告上限, LEASE_CAP))`）。
        `window=True` 先 `interactive.assert_trusted(sb)`——不過即 `NotTrusted`（判 ENV，不寫身分檔）；
        身分檔 `window=true` 是 D-18 唯一允許「沙盒目標用沙盒外執行檔」的授權（REQ-SE-50）。
        `window=False`＝只授租約（配合假 `claude` 的案例，不碰 F5 信任）。回實際存下的 `allow_until`。"""  # noqa: E501
        from .. import (
            interactive,  # noqa: PLC0415 — lazy：interactive 頂層會 import leases／sandbox
        )
        if window:
            interactive.assert_trusted(sb)
        now = datetime.now().astimezone()
        cap = self.lease_minutes or sandbox_scope.LEASE_MAX
        return sandbox_scope.grant(sb.home, until=now + timedelta(minutes=minutes or cap), now=now,
                                   max_minutes=cap, window=window)

    def fake_claude(self, sb: Sandbox, mode: str = "fail", *, sleep: int | None = None, rc: int | None = None,  # noqa: E501
                    projdir: Path | str | None = None) -> Path:
        """在沙盒家目錄編出假 `claude`（`<家>/bin/claude.exe`）並寫設定檔；回執行檔路徑。預設模式 `fail`。"""  # noqa: E501
        exe = fakeclaude.build(sb.home)
        fakeclaude.configure(sb.home, mode, sleep=sleep, rc=rc, projdir=projdir)
        return exe

    def tokens(self) -> list[str]:
        return snapshot.tokens_for(self.sandboxes, leases.current_run_id()) + self.extra_tokens

    # ---- 斷言／證據 ----
    def check(self, cond: bool, msg: str) -> None:
        if not cond:
            raise CaseFail(msg)

    def evidence(self, text: str) -> None:
        self.evidences.append(text)

    def keep_failure_evidence(self, base: Path | None = None, stamp: str | None = None) -> str:
        """案例判失敗時、清理前呼叫：把每個沙盒的逐字稿／hook 輸出複製到持久目錄；回保留路徑
        （沒有可留的沙盒或複製失敗 ⇒ `""`，失敗原因照舊由案例自己的訊息報，不吞）。"""
        root = (base or kept_dir()) / f"{self.case_id}_{stamp or time.strftime('%Y%m%dT%H%M%S')}"
        kept = False
        for i, sb in enumerate(self.sandboxes):
            try:
                kept = bool(sb.preserve(root / f"sandbox{i}_{sb.sid[:8]}")) or kept
            except OSError as e:
                self.notes.append(f"保留證據失敗（sandbox{i}）：{e}")
        for label, src, ignore in self.kept_trees:
            try:
                if src.is_dir():
                    shutil.copytree(src, root / label, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns(*ignore))
                    kept = True
            except (OSError, shutil.Error) as e:
                self.notes.append(f"保留證據失敗（{label}）：{e}")
        return str(root) if kept else ""

    def keep_tree_on_failure(self, label: str, src: Path, ignore: tuple[str, ...] = ()) -> None:
        """登記案例自有的證據目錄（例：RV-WP71 各變體的 job 輸出）：判失敗時 `keep_failure_evidence`
        連同沙盒證據複製到 `<保留根>/<label>`。`ignore`＝不外帶的樣式（如含真 token 的檔）。"""
        self.kept_trees.append((label, src, tuple(ignore)))

    # ---- 收尾（runner 的 finally 呼叫；案例本身不用管）----
    def close(self) -> list[str]:
        """收尾順序（REQ-SE-31／AT-SE-23）：**第一步撤全部沙盒租約**（拆到一半時到點的 job 必被 L1 拒），
        再撤排程、拆行程與目錄、最後收帳上其餘載具暫存（假 claude、探針 log…）。"""  # noqa: E501
        out: list[str] = []
        for sb in self.sandboxes:
            try:
                sandbox_scope.revoke(sb.home)
            except Exception:  # noqa: BLE001 — 身分檔已不在＝沒有租約可撤
                pass
        if self.sched_names:
            out += [f"RESIDUE sched {n}" for n in leases.revoke_run_kinds(("sched_job",))]
        for sb in self.sandboxes:
            out += sb.cleanup()
        for path in self.scratch:  # 行程已拆完才刪（watch 的輸出檔在裡面）
            try:
                link_safe_remove.rmtree(path)
            except OSError as e:
                out.append(f"RESIDUE scratch {path}: {e}")
        out += [f"RESIDUE ledger {i}" for i in leases.revoke_run_kinds(
            ("temp_file", "worktree", "sandbox_root", "transcript_dir"))]
        return out


def discover() -> dict[str, Case]:
    """匯入 cases/*.py（即登記）；回傳登記表。"""
    pkg_dir = str(Path(__file__).parent)
    for m in pkgutil.iter_modules([pkg_dir]):
        importlib.import_module(f"{__name__}.{m.name}")
    return REGISTRY
