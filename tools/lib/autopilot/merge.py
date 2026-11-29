"""`autopilot merge`（APD §3.2、ADR-XPLAT-018）：代理成果 → 合入 → 全套 → 綠才 ff，冪等、不留半套。

主樹在 ff 之前從未被寫；任何非 ok 結局都在 `finally` 先刪 `.venv` 連結本身、再刪 clone。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import carrier as cr
from . import outcome
from .ledgersplit import LEDGER_GLOBS, is_ledger, split_ledger
from .locks import SUITE_TIMEOUT_SECONDS, RepoLock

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
            timeout=SUITE_TIMEOUT_SECONDS,
            creationflags=_NOWIN,
        )
    text = log.read_text(encoding="utf-8", errors="replace")
    return SuiteResult(
        proc.returncode, parse_red_legs(text, proc.returncode), "\n".join(text.splitlines()[-40:])
    )


_CANDIDATE_ONLY_MARK = "淨額棘輪"  # pre-push 的帳本淨額棘輪紅行：只看 stdin 範圍的差集、與載具無關


def _carrier_candidates(legs: list[str]) -> list[str]:
    """基線紅 leg 中可能是「載具／主線本來就紅」的那些：排除只取決於候選範圍的棘輪行。

    基線改用候選的範圍 stdin 後，棘輪對同一範圍同樣會紅；那是候選的事、不是載具的事，
    算進基線紅會把真紅誤判成 `carrier_divergence`。"""
    return [leg for leg in legs if _CANDIDATE_ONLY_MARK not in leg]


def scope_fingerprint(git: cr.Git, origin: str, tip: str) -> str:
    """變更範圍指紋＝`git diff --name-only --no-renames <origin> <tip>` 路徑清單的 sha256 前 16 碼。

    與 pre-push 用同一個差集決定 leg 觸發；origin 全零（新分支，hook 走 merge-base 回退）或差集
    取不到＝固定字串 `scope-unknown`（不重用任何已知範圍的快取）。"""
    if origin == ZERO:
        return "scope-unknown"
    proc = git("-c", "core.quotepath=false", "diff", "--name-only", "--no-renames", origin, tip)
    if proc.returncode != 0:
        return "scope-unknown"
    names = sorted(ln for ln in proc.stdout.splitlines() if ln)
    return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]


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

    def touched_suite(*a, **k):  # 每次全套前續期，長跑中的鎖不被他窗判過期
        lock.touch()
        return suite(*a, **k)

    with lock:
        if not lock.held:
            return done("busy")
        if cr.dirty_lines(g):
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
        if g.out("rev-list", "--merges", f"{mb}..{tip}"):
            # cherry-pick 只重放非 merge 提交；merge 提交帶的內容會被靜默丟掉 ⇒ 大聲拒絕
            return done(
                "conflict",
                ["代理分支含 merge 提交（內容無法逐提交重放）：請代理 rebase 成線性歷史後再合入"],
                why="merge_commit_in_branch",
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
            left = _cleanup_agent(g, branch, tip, mb, home)
            if left:
                return done("noop", left, reason="absorbed_kept", unabsorbed=len(left))
            return done("noop", reason="absorbed")

        tmp = Path(tmp_root or tempfile.gettempdir())
        if disk_free is None:
            disk_free = shutil.disk_usage(tmp).free
        need = cr.space_needed(main, tmp, same=same_volume, objects=objects)
        if disk_free < need:
            return done("no_space", need=need, free=disk_free)

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")  # noqa: UP017
        clone = tmp / cr.clone_dirname(uuid.uuid4().hex[:8])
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
                touched_suite,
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
            shutil.rmtree(cr.scratch_dir(clone), ignore_errors=True)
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
    co = cg("checkout", "-q", "-b", "ap-full", head)
    if co.returncode != 0:
        return done("carrier_leak", [co.stderr.strip()[-300:]], why="checkout_failed")
    for sha in todo:
        pick = cg(*ident, "cherry-pick", "--allow-empty", sha)
        if pick.returncode == 0:
            continue
        if cg.out("diff", "--name-only", "--diff-filter=U"):
            bundle = state / f"conflict-{stamp}"
            files = _conflict_bundle(cg, sha, bundle)
            cg("cherry-pick", "--abort")
            return done("conflict", files, bundle=bundle)
        if _became_empty(cg):  # 內容已在主線：唯一合法的跳過（判準不吃 git 訊息文字，免受語系影響）
            sk = cg(*ident, "cherry-pick", "--skip")
            if sk.returncode == 0:
                continue
            pick = sk
        cg("cherry-pick", "--abort")
        return done(
            "conflict",
            [f"cherry-pick {sha[:12]} 失敗且非空衝突：{pick.stderr.strip()[-300:]}"],
            why="cherry_pick_failed",
        )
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
    scratch = cr.scratch_dir(clone)
    scratch.mkdir(exist_ok=True)
    env = cr.carrier_env(clone, main, base_env, env_override=has_env, scratch=scratch)
    ok, paths = prove(clone, env)
    if not ok:
        return done("carrier_leak", paths)
    bad = cr.carry_local_state(main, clone, skip=skip_local_state) + verify_env(main, clone, env)
    if bad:
        return done("carrier_divergence", bad)
    # 4.7 基線（同 clone、同環境、主樹 HEAD 的檢出內容；同鍵綠者重用）
    # 範圍 stdin 與候選逐字同一份（WP-MERGE-E：pre-push 依 stdin 的 `<remote>..<local>` 差集
    # 決定觸發哪些 leg、不讀 HEAD；基線若用 `head` 對 origin，本地 main＝origin 時範圍為空、
    # 慢 leg 全不觸發、基線恆綠 ⇒ 載具紅被算成代理紅）。基線鍵加「範圍指紋」：同一 head 換
    # 不同變更範圍＝觸發的 leg 集不同，不得重用別的範圍的綠。
    origin = g.out("rev-parse", "--verify", "-q", "origin/main") or ZERO
    scope_stdin = f"refs/heads/main {new_tip} refs/heads/main {origin}\n"
    key = (
        f"{head}|{cr.local_state_digest(main)}|{cr.venv_python(link_src)}"
        f"|{scope_fingerprint(cg, origin, new_tip)}"
    )
    cached = cr.baseline_lookup(state / "baseline.jsonl", key)
    if cached is None:
        cg("switch", "-q", "--detach", head)
        base_res = suite(clone, env, scope_stdin, state / f"baseline-{stamp}.log")
        cg("switch", "-q", "ap-ts")
        cr.baseline_record(
            state / "baseline.jsonl", key, green=base_res.rc == 0, red_legs=base_res.red_legs
        )
        base_red = [] if base_res.rc == 0 else _carrier_candidates(base_res.red_legs)
    else:
        base_red = []
    # 5 候選全套
    cand = suite(clone, env, scope_stdin, state / f"suite-{stamp}.log")
    if cand.rc != 0:
        extra = [leg for leg in cand.red_legs if leg not in base_red]
        if base_red and not extra:
            return done("carrier_divergence", [cand.tail], legs="|".join(base_red))
        return done("red", [cand.tail], legs="|".join(extra or cand.red_legs))
    if os.path.exists(clone / ".env"):
        outcome.trace(home, branch=branch, step="clone_env_written")
    # 6 ff
    if g.out("rev-parse", "HEAD") != head or cr.dirty_lines(g):
        return done("ff_refused")
    g("fetch", str(clone), "ap-ts")
    if g("merge", "--ff-only", "FETCH_HEAD").returncode != 0:
        return done("ff_refused")
    cr.unlink_venv(clone)
    left = _cleanup_agent(g, branch, tip, g.out("merge-base", head, tip), home)
    kv: dict[str, object] = {"branch_tip": tip[:12]}
    if left:
        kv["cleanup"] = "kept"
        kv["unabsorbed"] = len(left)
    return done(
        "ok",
        left,
        sha=g.out("rev-parse", "HEAD"),
        same_volume=str(cr.same_volume(main, clone.parent)).lower(),
        **kv,
    )


def _became_empty(cg: cr.Git) -> bool:
    """cherry-pick 停在「套完變空」：CHERRY_PICK_HEAD 在、無未合併檔、index 與工作樹都乾淨。"""
    if cg("rev-parse", "-q", "--verify", "CHERRY_PICK_HEAD").returncode != 0:
        return False
    return (
        not cg.out("diff", "--name-only", "--diff-filter=U")
        and cg("diff", "--cached", "--quiet").returncode == 0
        and cg("diff", "--quiet").returncode == 0
    )


_LEDGER_EXCLUDES = tuple(f":(exclude,glob){p}" for p in LEDGER_GLOBS)


def _pids_no_ledger(git: cr.Git, rng: str) -> dict[str, str]:
    """同 `patch_ids`，但 diff 排除帳本路徑（ledger split 會把帳本變更搬到尾端提交，patch-id 因此
    與代理原提交不同；帳本內容另由 `_ledger_missing` 驗）。"""
    out: dict[str, str] = {}
    for sha in git.out("rev-list", "--no-merges", rng).split():
        diff = git("diff-tree", "-p", "--no-commit-id", sha, "--", ".", *_LEDGER_EXCLUDES).stdout
        got = git("patch-id", "--stable", input=diff).stdout.split() if diff else []
        if got:
            out[got[0]] = sha
    return out


def _ledger_missing(git: cr.Git, mb: str, tip: str) -> list[str]:
    """代理在帳本檔新增的每一行，現在的 HEAD 版本都必須還在；缺的回 `ledger:<path>`。"""
    missing: list[str] = []
    for path in git.out("diff", "--name-only", mb, tip).splitlines():
        if not is_ledger(path):
            continue
        added = [
            ln[1:]
            for ln in git.out("diff", "-U0", mb, tip, "--", path).splitlines()
            if ln.startswith("+") and not ln.startswith("+++")
        ]
        have = set(git("show", f"HEAD:{path}").stdout.splitlines())
        if any(a not in have for a in added):
            missing.append(f"ledger:{path}")
    return missing


def unabsorbed(g: cr.Git, mb: str, tip: str) -> list[str]:
    """分支上沒有證明被目前 HEAD 吸收的提交（patch-id，排除帳本）與帳本缺行；空＝可安全刪分支。"""
    mine = _pids_no_ledger(g, f"{mb}..{tip}")
    have = _pids_no_ledger(g, f"{mb}..HEAD")
    gone = [sha for pid, sha in mine.items() if pid not in have]
    if g.out("rev-list", "--merges", f"{mb}..{tip}"):  # patch-id 看不到 merge 提交的內容
        gone.append("merge-commit-in-branch")
    return gone + _ledger_missing(g, mb, tip)


def _cleanup_agent(g: cr.Git, branch: str, tip: str, mb: str, home: Path | None) -> list[str]:
    """先重驗吸收（`unabsorbed`）；有未證明的提交就**不動**分支與 worktree 並回清單。
    通過後：`git worktree remove`（不帶 `--force`）→ `git branch -d`；重寫的提交不是主線祖先，
    `-d` 必拒絕——此時改用帶舊值的 `update-ref -d` 收回，trace 記下舊 tip 供復原。"""
    left = unabsorbed(g, mb, tip)
    outcome.trace(home, branch=branch, step="cleanup", branch_tip=tip, unabsorbed=len(left))
    if left:
        return left
    wt = agent_worktree(g, branch)
    if wt:
        g("worktree", "remove", wt)
    if g("branch", "-d", branch).returncode != 0 and not agent_worktree(g, branch):
        g("update-ref", "-d", f"refs/heads/{branch}", tip)
    return []
