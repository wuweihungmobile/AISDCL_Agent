"""無人修復窗口的交付物：修正檔（REQ-AP-CI-53；APD §21.12 四；OI-20261224-013）。

WHY：無人窗口不准提交、推送（掌舵者開 Auto Pilot 的條件），舊任務書卻要它提交並合入，結果每群白燒
兩個窗口再標成「修失敗」。現在分工是：窗口只在一棵拋棄式工作樹裡改檔並留下診斷與驗證紀錄；本檔把
那棵樹的差異存成 `fix.patch`＋`fix.json`，狀態「待合入」；在線主控用 `ci_wait --board-fix` 套到
新分支、提交、跑 `autopilot check`，再走一般合入。待合入不算修失敗；滿 `OVERDUE` 沒合入，守衛的
擋下原因與開窗簡報都會點名。

`fix.json` 的狀態：pending 待合入｜applied 已套到分支｜landed 已進 main｜dropped 主控退回｜
refused 動到不准碰的檔。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from lib import link_safe_remove, temp_roots

from .ghio import parse_ts
from .model import ReadError

DIR_NAME, RECORD, PATCH, VERIFY = "ci_repair", "fix.json", "fix.patch", "verify.txt"
#: 修正檔放多久沒合入就點名。
OVERDUE = timedelta(hours=2)
WAITING = ("pending", "applied")
#: 修正檔不得動到的路徑（守衛設定只由掌舵者或主控親手改）。
FORBIDDEN = (".claude/",)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Fix:
    issue: int
    at: str                      # 那次嘗試的時刻（與 Issue 留言同一個值，拿來對）
    base: str                    # 修正檔是相對哪個 main 提交
    files: tuple[str, ...]
    state: str = "pending"
    branch: str = ""
    folder: str = ""             # 目錄名；不寫進檔案


def _git(tree: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600, check=False,
                              creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(args, 127, "", f"{type(exc).__name__}: {exc}")


def _must(got: subprocess.CompletedProcess, what: str) -> str:
    if got.returncode != 0:
        raise ReadError(f"{what} rc={got.returncode}：{(got.stderr or got.stdout).strip()[-200:]}")
    return got.stdout.strip()


# ---------------------------------------------------------------- 窗口前後（派修程式呼叫）
def prepare(root: Path, name: str) -> tuple[Path, str]:
    """從 main 開一棵不掛分支的拋棄式工作樹：`(路徑, main 的提交)`。"""
    base = _must(_git(root, "rev-parse", "--verify", "-q", "main^{commit}"), "解析 main")
    tree = temp_roots.configured_tmp_root() / f"ci_repair_wt_{name}"
    _must(_git(root, "worktree", "add", "-q", "--detach", str(tree), base), "開修復工作樹")
    return tree, base


def discard(root: Path, tree: Path) -> None:
    """收掉拋棄式工作樹（先拆樹內連結；拆不掉就留著並出聲）。"""
    got = link_safe_remove.remove_worktree(tree, lambda a: _git(root, *a), force=True)
    if got is None or got.returncode != 0:
        print(f"修復工作樹收不掉，請人工確認：{tree}", file=sys.stderr)


def _save(folder: Path, fix: Fix) -> None:
    body = {k: v for k, v in asdict(fix).items() if k != "folder"}
    (folder / RECORD).write_text(json.dumps(body, ensure_ascii=False, indent=1),
                                 encoding="utf-8", newline="\n")


def collect(root: Path, tree: Path, base: str, folder: Path, issue: int,
            at: str) -> tuple[Fix | None, str]:
    """窗口結束後把工作樹相對 `base` 的差異存成修正檔並收掉工作樹。
    回 `(待合入的修正檔, 沒有的原因)`。存不成就保留工作樹，不讓修好的東西不見。"""
    patch = folder / PATCH
    _must(_git(tree, "add", "-A"), "收集修正")
    _must(_git(tree, "diff", "--cached", "--binary", f"--output={patch}", base), "寫修正檔")
    names = _must(_git(tree, "-c", "core.quotepath=false", "diff", "--cached", "--name-only", base),
                  "列修正檔")
    discard(root, tree)
    files = tuple(names.splitlines())
    if not files:
        return None, "沒有改任何檔"
    bad = [f for f in files if f.startswith(FORBIDDEN)]
    fix = Fix(issue, at, base, files, "refused" if bad else "pending", folder=folder.name)
    _save(folder, fix)
    return (None, f"動到不准碰的檔：{'、'.join(bad[:3])}") if bad else (fix, "")


# ---------------------------------------------------------------- 本機紀錄
def records(trace: Path) -> list[Fix]:
    """本機全部修正檔紀錄（舊到新）；壞掉的紀錄略過並出聲。"""
    out = []
    for path in sorted((trace / DIR_NAME).glob(f"*/{RECORD}")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            out.append(Fix(**{**raw, "files": tuple(raw["files"]), "folder": path.parent.name}))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"修正檔紀錄讀不懂 {path}：{type(exc).__name__}", file=sys.stderr)
    return sorted(out, key=lambda f: f.at)


def settle(trace: Path, landed: Callable[[str, int], bool]) -> None:
    """已隨 `CI-Fix` 提交進 main 的改記 `landed`（`landed(base, issue)` 由呼叫端查 git）。"""
    for fix in records(trace):
        if fix.state in WAITING and landed(fix.base, fix.issue):
            _save(trace / DIR_NAME / fix.folder, replace(fix, state="landed"))


def overdue(trace: Path, now: datetime) -> dict[int, str]:
    """滿 `OVERDUE` 還沒合入的：`缺陷群 → 一句話`（守衛的擋下原因與開窗簡報共用）。"""
    out: dict[int, str] = {}
    for fix in records(trace):
        at = parse_ts(fix.at)
        if fix.state not in WAITING or at is None or now - at <= OVERDUE:
            continue
        hours = (now - at).total_seconds() / 3600
        todo = (f"已套到分支 {fix.branch}，接著跑 `python tools/autopilot.py merge --branch "
                f"{fix.branch}`" if fix.state == "applied" else
                f"套用：`python tools/ci_wait.py --board-fix {fix.issue} apply`")
        out[fix.issue] = f"修正檔待合入 {hours:.0f} 小時（{fix.folder}），{todo}"
    return out


# ---------------------------------------------------------------- 在線主控
def _check(tree: Path, root: Path) -> int:
    """在新分支的工作樹跑 `autopilot check`（輸出直接給人看）。"""
    argv = [sys.executable, str(root / "tools" / "autopilot.py"), "check"]
    try:
        return subprocess.run(argv, cwd=tree, check=False, creationflags=_NOWIN).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"autopilot check 起不來：{exc}", file=sys.stderr)
        return 3


def _newest(trace: Path, issue: int) -> Fix | None:
    return next((f for f in reversed(records(trace)) if f.issue == issue and f.state in WAITING),
                None)


def _branch_with(root: Path, trace: Path, fix: Fix) -> tuple[Path, Fix]:
    """新分支＋新工作樹，套上修正檔並提交；任何一步失敗就把兩者收掉再 raise `ReadError`。"""
    name = f"ci-fix-{fix.folder}"
    tree = temp_roots.configured_tmp_root() / f"ci_fix_wt_{fix.folder}"
    _must(_git(root, "worktree", "add", "-q", "-b", name, str(tree), "main"), "開分支")
    message = (f"fix(ci): 套用無人修復窗口的修正檔（缺陷群 #{fix.issue}；REQ-AP-CI-53）\n\n"
               f"修正檔 {fix.folder}，相對 {fix.base[:12]}。\n\nCI-Fix: #{fix.issue}")
    try:
        _must(_git(tree, "apply", "--index", "--3way", str(trace / DIR_NAME / fix.folder / PATCH)),
              "套不上目前的 main（診斷見同目錄 handback.md）；套用")
        _must(_git(tree, "commit", "-q", "-m", message), "提交")
    except ReadError:
        discard(root, tree)
        _git(root, "branch", "-D", name)
        raise
    done = replace(fix, state="applied", branch=name)
    _save(trace / DIR_NAME / fix.folder, done)
    return tree, done


def apply(issue: int, *, root: Path, trace: Path,
          check: Callable[[Path, Path], int] = _check) -> tuple[int, str]:
    """套用最新一份待合入的修正檔並跑快檢。rc 0 快檢綠｜1 拒絕或快檢紅｜3 git 失敗。"""
    def out(rc: int, word: str, tail: str) -> tuple[int, str]:
        return rc, f"CI_FIX={word} issue={issue} {tail}"

    import unattended_authz  # noqa: PLC0415 — tools/lib 由套件 __init__ 補進 sys.path

    if os.environ.get(unattended_authz.UNATTENDED_ENV):  # 子行程提交會繞過 hook，這裡自己擋
        return out(1, "refused", "reason=無人窗口不准提交，留給在線主控")
    fix = _newest(trace, issue)
    if fix is None:
        return out(1, "refused", "reason=這台機器沒有這一群待合入的修正檔")
    if fix.state == "applied":
        return out(1, "refused", f"reason=已套到分支 {fix.branch}")
    try:
        tree, done = _branch_with(root, trace, fix)
    except ReadError as exc:
        return out(3, "failed", f"reason={' '.join(str(exc).split())}")
    rc = check(tree, root)
    tail = f"branch={done.branch} tree={tree}"
    if rc != 0:
        return out(1, "check-red", f"{tail}（在那棵樹修到綠再合入）")
    return out(0, "ok", f"{tail} next=python tools/autopilot.py merge --branch {done.branch}")


def drop(issue: int, why: str, *, trace: Path,
         say: Callable[[str], object]) -> tuple[int, str]:
    """主控退回修正檔：`say` 把退回寫上 Issue（那次嘗試回復成修失敗，之後可再派）。"""
    fix = _newest(trace, issue)
    if fix is None or len(why.strip()) < 4:
        return 1, f"CI_FIX=refused issue={issue} reason=沒有待合入的修正檔，或 --proof 沒寫退回原因"
    try:
        say(f"ci-repair-fix-dropped: {fix.at}\n修正檔退回：{why.strip()[:500]}")
    except ReadError as exc:
        return 3, f"CI_FIX=failed issue={issue} reason={' '.join(str(exc).split())[:160]}"
    _save(trace / DIR_NAME / fix.folder, replace(fix, state="dropped"))
    return 0, f"CI_FIX=dropped issue={issue}"
