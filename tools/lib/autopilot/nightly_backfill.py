"""夜間回填：自動提交與合入續做（OI-20261223-023；APD §3.6）。

`commit()`＝夜間工作回填後呼叫：只提交它自己寫的兩支追蹤檔，內容核對過才提交，不推送。
`replay()`＝合入最後一步發現 main 多了提交時：全部屬於同一組回填才把候選接到新 HEAD 上。
兩端共用 `content_problem()`，「什麼算夜間回填」只有一個判準。不取 autopilot 鎖：
合入期間提交正是要支援的情形；git 自己的 index／ref 鎖負責互斥。
"""

from __future__ import annotations

import json
import re
import time
import tomllib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import outcome
from .carrier import Git, dirty_lines, ff_past_quick_table
from .ledgersplit import _ident

DOC = "ONBOARDING.md"
PERF = "AutoClaude/.perf_baseline.toml"
PERF_HISTORY = "AutoClaude/.perf_history.jsonl"
NIGHTLY_FILES = (DOC, PERF)
#: 與 `perf_baseline_lock.CONSECUTIVE_RUNS` 同值（鎖定窗口長度）。
_WINDOW = 7
_PERF_VALUE = re.compile(r"^(p50_ms|p95_ms|p99_ms|samples|git_sha|captured_at) = .*$", re.M)
#: 版面與 `tools/refresh_nightly_anchor.py` 同源；漂移由 RealDocFormatTest 抓。
_ANCHOR_FIELD = re.compile(r"(?<![\w-])(nightly-red|nightly-run|nightly-checked-at)=(\S+)")
_VALUE_SHAPE = {
    "nightly-red": re.compile(r"none|[\w.:,-]+"),
    "nightly-run": re.compile(r"\d{6,}"),
    "nightly-checked-at": re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+\+00:00"),
}
_ROW = re.compile(
    r"> \| `([\w-]+)` \| ([\w.-]+\.yml) \| (?:✅ success|🔴 [\w-]+) "
    r"\| `\d{6,}` ／ `[0-9a-f]{6,}` \| [^|]* \|")
_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
_LOCK_HINTS = ("index.lock", "cannot lock ref")


def _doc_mask(text: str) -> str:
    """把回填工具可改的部分遮掉：錨行三個值、表③-b 資料列（保留 job／workflow 身分）。"""
    out, in_table = [], False
    for line in text.split("\n"):
        if "cloud-ci-status:" in line:
            line = _ANCHOR_FIELD.sub(r"\1=", line)
        if in_table and line.startswith("> |"):
            row = _ROW.fullmatch(line)
            line = f"<row {row[1]} {row[2]}>" if row else line
        else:
            in_table = False
        if line.startswith("> |---") and out and out[-1].startswith("> | job id | workflow |"):
            in_table = True
        out.append(line)
    return "\n".join(out)


def _doc_problem(old: str, new: str) -> str:
    if _doc_mask(old) != _doc_mask(new):
        return "有 nightly 三欄與表③-b 以外的變動"
    for line in new.split("\n"):
        if "cloud-ci-status:" in line:
            for key, value in _ANCHOR_FIELD.findall(line):
                if not _VALUE_SHAPE[key].fullmatch(value):
                    return f"{key} 的值形態不合：{value}"
    return ""


def _perf_problem(old: str, new: str, root: Path) -> str:
    if _PERF_VALUE.sub(r"\1", old) != _PERF_VALUE.sub(r"\1", new):
        return "有數值／git_sha／captured_at 以外的變動"
    try:
        before, after = tomllib.loads(old), tomllib.loads(new)
        records = [
            json.loads(ln)
            for ln in (root / PERF_HISTORY).read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        for name, sec in after.items():
            if sec != before.get(name) and not _in_history(records, name, sec):
                return f"[{name}] 與 {PERF_HISTORY} 對不上"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return f"核對失敗：{type(exc).__name__}: {exc}"
    return ""


def _in_history(records: list, name: str, sec: dict) -> bool:
    """`perf_baseline_lock.write_baseline` 的反算：captured_at／git_sha＝當次紀錄，數值＝
    該紀錄往前（同 environment）七筆中 p95 最大那一筆。"""
    env = sec.get("environment")
    for i, rec in enumerate(records):
        if (rec["timestamp"], rec["git_sha"]) != (sec["captured_at"], sec["git_sha"]):
            continue
        window = [
            r["scenarios"][name]
            for r in records[: i + 1]
            if name in r["scenarios"]
            and (not env or r["scenarios"][name].get("environment") in (None, "", env))
        ][-_WINDOW:]
        if len(window) < _WINDOW:
            return False
        worst = max(window, key=lambda s: s["p95_ms"])
        return round(worst["p95_ms"], 3) == sec["p95_ms"] and all(
            worst[k] == sec[k] for k in ("p50_ms", "p99_ms", "samples"))
    return False


def content_problem(path: str, old: str, new: str, root: Path) -> str:
    """空字串＝`old`→`new` 是合格的夜間回填。"""
    if path == DOC:
        return _doc_problem(old, new)
    if path == PERF:
        return _perf_problem(old, new, root)
    return "不是夜間回填檔"


def _show(git: Git, spec: str) -> str | None:
    proc = git("show", spec)
    return proc.stdout if proc.returncode == 0 else None


def tree_diff_problem(git: Git, a: str, b: str, root: Path) -> str:
    """`a`→`b` 的每一處差異都必須是回填檔的原地修改且內容合格。"""
    proc = git("-c", "core.quotepath=false", "diff-tree", "-r", "--no-renames", a, b)
    if proc.returncode != 0:
        return f"diff-tree rc={proc.returncode}"
    for line in proc.stdout.splitlines():
        meta, _, path = line.partition("\t")
        old_mode, new_mode, _old, _new, status = meta.lstrip(":").split()
        if path not in NIGHTLY_FILES or status != "M" or old_mode != new_mode:
            return f"非回填變動：{status} {path}"
        why = content_problem(
            path, _show(git, f"{a}:{path}") or "", _show(git, f"{b}:{path}") or "", root)
        if why:
            return f"{path}：{why}"
    return ""


def replay(clone: Git, main: Path, head: str, now: str, tip: str) -> tuple[str, str]:
    """`head..now` 全是回填提交時，在 clone 內把 `head..tip` 接到 `now` 上（只動物件與
    autopilot-tip-sync ref、不碰任何工作樹）。回 `(新 tip, "")` 或 `("", 拒絕原因)`。"""
    main_git = Git(main)
    if main_git("merge-base", "--is-ancestor", head, now).returncode != 0:
        return "", "主線歷史被改寫"
    if main_git.out("rev-list", "--merges", f"{head}..{now}"):
        return "", "主線多了 merge 提交"
    for sha in main_git.out("rev-list", "--reverse", f"{head}..{now}").split():
        why = tree_diff_problem(main_git, f"{sha}^", sha, main)
        if why:
            return "", f"主線提交 {sha[:12]} {why}"
    if clone("fetch", "-q", str(main), "HEAD").returncode != 0:
        return "", "clone 取不到主線新提交"
    prev = now
    for sha in clone.out("rev-list", "--reverse", f"{head}..{tip}").split():
        tree = clone("merge-tree", "--write-tree", f"--merge-base={sha}^", prev, sha)
        if tree.returncode != 0:
            return "", f"候選提交 {sha[:12]} 接不上（與回填改到同一處）"
        msg = clone.out("log", "-1", "--format=%B", sha) or "autopilot"
        made = clone("commit-tree", tree.stdout.split()[0], "-p", prev,
                     input=msg + "\n", env=_ident(clone, sha))
        if made.returncode != 0:
            return "", "commit-tree 失敗"
        prev = made.stdout.strip()
    # 已驗證內容必須原封不動：新舊候選之間只能差回填本身
    why = tree_diff_problem(clone, tip, prev, main)
    if why:
        return "", f"接上後的內容與驗證過的不同：{why}"
    if clone("update-ref", "refs/heads/autopilot-tip-sync", prev).returncode != 0:
        return "", "update-ref 失敗"
    return prev, ""


def fast_forward(g: Git, cg: Git, main: Path, clone: Path, head: str, tip: str,
                 fields: dict, home: Path | None, branch: str) -> list[str] | None:
    """合入步驟 6：`None`＝已 ff；否則回拒絕明細（`ff_refused`）。續做過會在 `fields` 記
    `replayed=1`。"""
    for _ in range(3):  # 回填可能在比對與 ff 之間再落一顆
        if dirty_lines(g):
            return []
        now = g.out("rev-parse", "HEAD")
        if now != head:
            tip, why = replay(cg, main, head, now, tip)
            if why:
                return [why]
            fields["replayed"], head = 1, now
            outcome.trace(home, branch=branch, step="nightly_replay", onto=head, sha=tip)
        g("fetch", str(clone), "autopilot-tip-sync")
        if ff_past_quick_table(g):
            return None
        if g.out("rev-parse", "HEAD") == head:
            return []
    return []


def _summary(path: str, old: str, new: str) -> list[str]:
    """提交訊息的前後值（內容已過 `content_problem`）。"""
    if path == DOC:
        was = dict(_ANCHOR_FIELD.findall(old))
        return [f"{k} {was.get(k)}→{v}" for k, v in _ANCHOR_FIELD.findall(new) if was.get(k) != v]
    before, after = tomllib.loads(old), tomllib.loads(new)
    return [
        f"{name} " + "、".join(
            f"{k} {before[name].get(k)}→{v}" for k, v in sec.items() if before[name].get(k) != v)
        for name, sec in after.items()
        if sec != before[name]
    ]


def commit(
    root: Path,
    *,
    emit: Callable[[str], None] = print,
    sleeper: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    today: str | None = None,
) -> int:
    """rc 0＝乾淨或已提交；1＝有回填檔留在未提交（原因逐條印出）。"""
    git = Git(root)
    problems: list[str] = []
    good: dict[str, tuple[str, str]] = {}
    for path in NIGHTLY_FILES:
        proc = git("status", "--porcelain", "--", path)
        state = proc.stdout[:2]
        if proc.returncode != 0:
            problems.append(f"{path}：git status rc={proc.returncode}")
        elif state == " M":
            old = _show(git, f"HEAD:{path}") or ""
            new = (root / path).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")
            why = content_problem(path, old, new, root)
            if why:
                problems.append(f"{path}：{why}")
            else:
                good[path] = (old, new)
        elif state.strip():
            problems.append(f"{path}：狀態 `{state}`（他人已 stage 或非單純修改），不動它")
    if good:
        git_dir = Path(git.out("rev-parse", "--absolute-git-dir"))
        branch = git.out("symbolic-ref", "-q", "--short", "HEAD")
        busy = [n for n in _IN_PROGRESS if (git_dir / n).exists()]
        if branch != "main" or busy:
            problems.append(f"分支 `{branch or 'detached'}`／進行中 {busy}：只在乾淨的 main 提交")
            good = {}
    if good:
        problems += _git_commit(git, good, today or datetime.now().date().isoformat(),
                                emit, sleeper, attempts)
    for why in problems:
        emit(f"[nightly-commit] 未提交 — {why}")
    emit(f"NIGHTLY_COMMIT_VERDICT={'failed' if problems else 'ok'}")
    return 1 if problems else 0


def _git_commit(git: Git, good: dict, night: str, emit, sleeper, attempts: int) -> list[str]:
    scope = ",".join(s for p, s in ((PERF, "perf"), (DOC, "onboarding")) if p in good)
    body = [f"- {p}: {ln}" for p, (old, new) in good.items() for ln in _summary(p, old, new)]
    msg = "\n".join([f"chore({scope}): 夜間自動回填（{night} 夜次）", "", *body]) + "\n"
    err = ""
    for i in range(attempts):
        # `commit -- <路徑>`：只收這幾檔的工作樹內容，他人已 stage 的照舊留在 index；hook 照跑
        proc = git("commit", "-q", "-F", "-", "--", *good, input=msg)
        if proc.returncode == 0:
            break
        err = (proc.stderr or proc.stdout).strip()[-400:]
        if not any(h in err for h in _LOCK_HINTS):
            return [f"git commit rc={proc.returncode}：{err}"]
        if i + 1 < attempts:
            sleeper(6)
    else:
        return [f"git 鎖被占用，重試 {attempts} 次仍失敗：{err}"]
    emit(f"[nightly-commit] 已提交 {git.out('rev-parse', '--short', 'HEAD')}：{' '.join(good)}")
    return [
        f"{p}：提交出的內容與核對過的不同（核對後又被改），請人工檢查 HEAD"
        for p, (_old, new) in good.items()
        if _show(git, f"HEAD:{p}") != new
    ]
