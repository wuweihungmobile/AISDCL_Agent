"""`autopilot merge`（APD §3.2、ADR-XPLAT-018）：代理成果 → 合入 → 全套 → 綠才 ff，冪等、不留半套。

主樹在 ff 之前從未被寫；任何非 ok 結局都在 `finally` 先刪 `.venv` 連結本身、再刪 clone。
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import carrier as cr
from . import outcome
from .ledgersplit import split_ledger
from .locks import RepoLock

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ZERO = "0" * 40


@dataclass
class SuiteResult:
    rc: int
    red_legs: list[str] = field(default_factory=list)
    tail: str = ""


@dataclass
class MergeResult:
    verdict: str
    line: str
    detail: list[str] = field(default_factory=list)


SuiteFn = Callable[[Path, Mapping[str, str], str, Path], SuiteResult]


def parse_red_legs(text: str, rc: int) -> list[str]:
    """pre-push 輸出裡 `❌` 開頭的 leg 行（排除末段 `❌❌❌`）；rc≠0 卻無 ❌ 行＝`rc=<n>`。"""
    legs = []
    for ln in text.splitlines():
        s = ln.strip()
        if "❌" in s and "❌❌❌" not in s and s not in legs:
            legs.append(s)
    return legs or ([f"rc={rc}"] if rc else [])


def run_prepush(clone: Path, env: Mapping[str, str], stdin: str, log: Path) -> SuiteResult:
    """在 clone 內以合成 stdin 直接呼叫 `<clone>/tools/git-hooks/pre-push`（APD §3.3）。"""
    bash = cr.find_bash()
    if bash is None:
        return SuiteResult(127, ["找不到 Git Bash（Find-GitBash 的 Python 對等）"])
    hook = (clone / "tools" / "git-hooks" / "pre-push").as_posix()
    with log.open("w", encoding="utf-8", errors="replace") as fh:
        proc = subprocess.run(
            [bash, hook],
            input=stdin,
            cwd=clone,
            env=dict(env),
            stdout=fh,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            timeout=3 * 3600,
            creationflags=_NOWIN,
        )
    text = log.read_text(encoding="utf-8", errors="replace")
    return SuiteResult(
        proc.returncode, parse_red_legs(text, proc.returncode), "\n".join(text.splitlines()[-40:])
    )


def _rmtree(path: Path) -> None:
    def _chmod(func, p, _exc):  # Windows 的唯讀 .git 物件
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onerror=_chmod)


def patch_ids(git: cr.Git, rng: str) -> dict[str, str]:
    """`{patch-id: sha}`（`git patch-id --stable`）。"""
    out: dict[str, str] = {}
    for sha in git.out("rev-list", "--no-merges", rng).split():
        diff = git("diff-tree", "-p", "--no-commit-id", sha).stdout
        got = git("patch-id", "--stable", input=diff).stdout.split()
        if got:
            out[got[0]] = sha
    return out


def agent_worktree(git: cr.Git, branch: str) -> str | None:
    cur = None
    for ln in git.out("worktree", "list", "--porcelain").splitlines():
        if ln.startswith("worktree "):
            cur = ln[9:]
        elif ln == f"branch refs/heads/{branch}":
            return cur
    return None


def residual_census(main: Path, base: Path | None = None) -> list[str]:
    """合入痕跡已 ok／noop 的代理分支或 worktree 仍存在（AC-WT-01c；殘留即紅）。"""
    git = cr.Git(main)
    done = {r.get("branch") for r in outcome.read_trace(base) if r.get("verdict") in ("ok", "noop")}
    left = [
        b.strip().lstrip("*+ ")
        for b in git.out("branch", "--list", "worktree-agent-*").splitlines()
    ]
    wts = [
        ln[9:]
        for ln in git.out("worktree", "list", "--porcelain").splitlines()
        if ln.startswith("worktree ") and "worktree-agent-" in ln
    ]
    res = [f"branch:{b}" for b in left if b in done]
    res += [
        f"worktree:{w}"
        for w in wts
        if any(Path(w).name == b.replace("worktree-", "", 1) or b in w for b in done if b)
    ]
    return res


def _conflict_bundle(clone_git: cr.Git, sha: str, dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    files = clone_git.out("diff", "--name-only", "--diff-filter=U").splitlines()
    for i, f in enumerate(files):
        for stage, tag in ((1, "base"), (2, "ours"), (3, "theirs")):
            body = clone_git("show", f":{stage}:{f}").stdout
            (dest / f"{i:02d}-{Path(f).name}.{tag}").write_text(body, encoding="utf-8")
    (dest / "message.txt").write_text(
        clone_git.out("log", "-1", "--format=%B", sha), encoding="utf-8"
    )
    (dest / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    return files


def merge(
    branch: str,
    *,
    main: Path,
    home: Path | None = None,
    base_at_dispatch: str | None = None,
    dry_run: bool = False,
    suite: SuiteFn | None = None,
    repin: Callable[[Path, Mapping[str, str]], list[str]] | None = None,
    venv_src: Path | None = None,
    tmp_root: Path | None = None,
    disk_free: int | None = None,
    git_runner: Callable[..., subprocess.CompletedProcess] | None = None,
    same_volume: bool | None = None,
    objects: int | None = None,
    skip_local_state: tuple[str, ...] = (),
    base_env: Mapping[str, str] | None = None,
    prove: Callable | None = None,
    verify_env: Callable | None = None,
) -> MergeResult:
    suite = suite or run_prepush
    g = cr.Git(main, runner=git_runner)
    state = outcome.state_dir(home)

    def done(verdict: str, extra: list[str] | None = None, **kv: object) -> MergeResult:
        outcome.trace(home, branch=branch, step="end", verdict=verdict, **kv)
        return MergeResult(verdict, outcome.line("MERGE", verdict, **kv), extra or [])

    lock = RepoLock((home or outcome.home()) / "autopilot.lock")
    with lock:
        if not lock.held:
            return done("busy")
        if g.out("status", "--porcelain"):
            return done("dirty")
        head = g.out("rev-parse", "HEAD")
        tip = g.out("rev-parse", "--verify", "-q", f"refs/heads/{branch}")
        if not tip:
            prior = [
                r
                for r in outcome.read_trace(home)
                if r.get("branch") == branch and r.get("verdict") in ("ok", "noop")
            ]
            return done("noop", reason="already_merged") if prior else done("no_branch")
        mb = g.out("merge-base", head, tip)
        if base_at_dispatch and not (
            mb.startswith(base_at_dispatch) or base_at_dispatch.startswith(mb)
        ):
            outcome.trace(
                home, branch=branch, step="base_drift", merge_base=mb, dispatch=base_at_dispatch
            )
        mine, absorbed = patch_ids(g, f"{mb}..{tip}"), patch_ids(g, f"{mb}..{head}")
        taken = {sha for pid, sha in mine.items() if pid in absorbed}  # 已被主線吸收的提交
        todo = [
            s
            for s in g.out("rev-list", "--reverse", "--no-merges", f"{mb}..{tip}").split()
            if s not in taken
        ]
        if dry_run:
            return MergeResult(
                "noop",
                outcome.line("MERGE", "noop", dry_run=1, pending=len(todo)),
                [f"pending={len(todo)}", *[f"殘留 {r}" for r in residual_census(main, home)]],
            )
        if not todo:
            _cleanup_agent(g, branch, tip, all_absorbed=True)
            return done("noop", reason="absorbed")

        tmp = Path(tmp_root or tempfile.gettempdir())
        if disk_free is None:
            disk_free = shutil.disk_usage(tmp).free
        need = cr.space_needed(main, tmp, same=same_volume, objects=objects)
        if disk_free < need:
            return done("no_space", need=need, free=disk_free)

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")  # noqa: UP017
        clone = tmp / f"autopilot-{stamp}"
        venv_src = venv_src or cr.venv_source(main)
        try:
            return _run(
                g,
                main,
                branch,
                head,
                tip,
                todo,
                clone,
                state,
                stamp,
                suite,
                repin,
                venv_src,
                skip_local_state,
                dict(base_env or os.environ),
                home,
                done,
                git_runner,
                prove or cr.selfproof,
                verify_env or cr.verify_env_override,
            )
        finally:
            shutil.rmtree(clone.parent / f"{clone.name}-scratch", ignore_errors=True)
            if clone.exists():
                if not cr.unlink_venv(clone):
                    outcome.trace(
                        home, branch=branch, step="cleanup_aborted", why="連結身分驗不到，不遞迴刪"
                    )
                else:
                    _rmtree(clone)


def _run(
    g,
    main,
    branch,
    head,
    tip,
    todo,
    clone,
    state,
    stamp,
    suite,
    repin,
    venv_src,
    skip_local_state,
    base_env,
    home,
    done,
    git_runner,
    prove,
    verify_env,
) -> MergeResult:
    rc = cr.make_clone(main, clone, g)
    if rc.returncode != 0:
        return done("carrier_leak", [rc.stderr.strip()[-300:]], why="clone_failed")
    cg = cr.Git(clone, runner=git_runner)
    ident = ("-c", "user.name=autopilot", "-c", "user.email=autopilot@localhost")
    cg("checkout", "-q", "-b", "ap-full", head)
    for sha in todo:
        pick = cg(*ident, "cherry-pick", "--allow-empty", sha)
        if pick.returncode == 0:
            continue
        if cg.out("diff", "--name-only", "--diff-filter=U"):
            bundle = state / f"conflict-{stamp}"
            files = _conflict_bundle(cg, sha, bundle)
            cg("cherry-pick", "--abort")
            return done("conflict", files, bundle=bundle)
        cg(*ident, "cherry-pick", "--skip")
    full = cg.out("rev-list", "--reverse", f"{head}..ap-full").split()
    new_tip, stats = split_ledger(cg, head, full)
    outcome.trace(home, branch=branch, step="ledger_split", **stats)
    cg("update-ref", "refs/heads/ap-ts", new_tip)
    cg("switch", "-q", "ap-ts")
    if repin is not None:
        problems = repin(clone, base_env)
        if problems:
            return done("repin_blocked", problems)
    # 4.5 載具組裝與自證
    link_src = venv_src
    if link_src is None:
        return done("carrier_leak", ["找不到可連結的主樹 .venv"], why="no_venv")
    cr.link_venv(clone, link_src)
    cr.write_clone_mark(clone)
    has_env = (main / ".env").is_file()
    scratch = clone.parent / f"{clone.name}-scratch"
    scratch.mkdir(exist_ok=True)
    env = cr.carrier_env(clone, main, base_env, env_override=has_env, scratch=scratch)
    ok, paths = prove(clone, env)
    if not ok:
        return done("carrier_leak", paths)
    bad = cr.carry_local_state(main, clone, skip=skip_local_state) + verify_env(main, clone, env)
    if bad:
        return done("carrier_divergence", bad)
    # 4.7 基線（同 clone、同環境、主樹 HEAD；同鍵綠者重用）
    origin = g.out("rev-parse", "--verify", "-q", "origin/main") or ZERO
    key = f"{head}|{cr.local_state_digest(main)}|{cr.venv_python(link_src)}"
    cached = cr.baseline_lookup(state / "baseline.jsonl", key)
    if cached is None:
        cg("switch", "-q", "--detach", head)
        base_res = suite(
            clone,
            env,
            f"refs/heads/main {head} refs/heads/main {origin}\n",
            state / f"baseline-{stamp}.log",
        )
        cg("switch", "-q", "ap-ts")
        cr.baseline_record(
            state / "baseline.jsonl", key, green=base_res.rc == 0, red_legs=base_res.red_legs
        )
        base_red = [] if base_res.rc == 0 else base_res.red_legs
    else:
        base_red = []
    # 5 候選全套
    cand = suite(
        clone,
        env,
        f"refs/heads/main {new_tip} refs/heads/main {origin}\n",
        state / f"suite-{stamp}.log",
    )
    if cand.rc != 0:
        extra = [leg for leg in cand.red_legs if leg not in base_red]
        if base_red and not extra:
            return done("carrier_divergence", [cand.tail], legs="|".join(base_red))
        return done("red", [cand.tail], legs="|".join(extra or cand.red_legs))
    if os.path.exists(clone / ".env"):
        outcome.trace(home, branch=branch, step="clone_env_written")
    # 6 ff
    if g.out("rev-parse", "HEAD") != head or g.out("status", "--porcelain"):
        return done("ff_refused")
    g("fetch", str(clone), "ap-ts")
    if g("merge", "--ff-only", "FETCH_HEAD").returncode != 0:
        return done("ff_refused")
    cr.unlink_venv(clone)
    _cleanup_agent(g, branch, tip, all_absorbed=True)
    return done(
        "ok",
        sha=g.out("rev-parse", "HEAD"),
        same_volume=str(cr.same_volume(main, clone.parent)).lower(),
    )


def _cleanup_agent(g: cr.Git, branch: str, tip: str, *, all_absorbed: bool) -> None:
    """`git worktree remove`（不帶 `--force`）→ `git branch -d`；重寫的提交不是主線祖先，
    `-d` 必拒絕——此時（已以 patch-id 逐一證明被吸收）改用帶舊值的 `update-ref -d` 收回。"""
    wt = agent_worktree(g, branch)
    if wt:
        g("worktree", "remove", wt)
    if g("branch", "-d", branch).returncode != 0 and all_absorbed and not agent_worktree(g, branch):
        g("update-ref", "-d", f"refs/heads/{branch}", tip)
