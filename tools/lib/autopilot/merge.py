"""`autopilot merge`（APD §3.2、ADR-XPLAT-018）：代理成果 → 合入 → 全套 → 綠才 ff，冪等、不留半套。

主樹在 ff 之前從未被寫；任何非 ok 結局都在 `finally` 先刪 `.venv` 連結本身、再刪 clone。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from lib import link_safe_remove, temp_roots

from . import carrier as cr
from . import childenv, linuxleg, nightly_backfill, outcome, precheck, scratchgc
from .conflictbundle import write_bundle
from .failure_evidence import preserve_failure_evidence, preserve_leg_tails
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
    linux_leg: Callable[[Path, str, str], linuxleg.LegResult] | None = None,
    ci_preflight: Callable | None = None,
    precheck_fn: Callable | None = None,
    rerun: precheck.Rerun | None = None,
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
        if lock.took_over:  # 前持有者已死（OI-20261208-005）：留痕，不靜默
            outcome.trace(home, branch=branch, step="lock_takeover", dead_holder=lock.took_over)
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

        tmp = Path(tmp_root or temp_roots.configured_tmp_root())
        scratchgc.gc_stale(tmp, home)  # 持鎖＝無他窗合入；回收被殺行程遺留的舊根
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
                (linux_leg, ci_preflight),
                (precheck_fn, rerun or precheck.run_items),
            )
        finally:
            scratchgc.remove_root(cr.scratch_dir(clone), home, branch)
            if clone.exists():
                if not cr.unlink_venv(clone):
                    outcome.trace(
                        home, branch=branch, step="cleanup_aborted", why="連結身分驗不到，不遞迴刪"
                    )
                else:
                    scratchgc.remove_root(clone, home, branch)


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
    legs,  # (linux_leg, ci_preflight)：5.5 容器腿、5.7 CI 結構預跑（APD §21.14）
    checks,  # (precheck_fn, rerun)：4.7 合入前快檢、紅項目在主樹 HEAD 上重跑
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
            files = write_bundle(cg, sha, bundle)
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
        # DEF-200-684：repin 提交在 ap-ts 上、tip 已前進；範圍 stdin 須取重釘後的 tip，
        # 否則 repin 動到的檔不在範圍內、消費檔 leg 靜默漏跑。取不到＝紅。
        new_tip = cg.out("rev-parse", "--verify", "-q", "refs/heads/ap-ts")
        if not new_tip:
            msg = "repin 後解析不到 ap-ts tip（範圍 stdin 無法決定）"
            return done("carrier_leak", [msg], why="no_tip")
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
    # REQ-AP-CI-08：實際傳給全套子行程的環境鍵集合（只記鍵名）；先於自證，carrier_leak 也有紀錄
    outcome.trace(home, branch=branch, step="env", env_keys=childenv.env_keys(env))
    ok, paths = prove(clone, env)
    if not ok:
        return done("carrier_leak", paths)
    bad = cr.carry_local_state(main, clone, skip=skip_local_state) + verify_env(main, clone, env)
    if bad:
        return done("carrier_divergence", bad)
    origin = g.out("rev-parse", "--verify", "-q", "origin/main") or ZERO
    scope_stdin = f"refs/heads/main {new_tip} refs/heads/main {origin}\n"

    def on_base(items):  # 紅項目在主樹 HEAD 上只重跑那幾支（歸屬：代理的／main 本來就紅）
        return precheck.run_on_base(cg, clone, env, head, items, checks[1])

    # 4.7 合入前快檢：任何全套之前；紅就停
    pre = checks[0](clone, env, head, new_tip) if checks[0] else None
    if pre is not None:
        outcome.trace(home, branch=branch, step="precheck", line=pre.line())
    if pre is not None and pre.failed:
        extra = precheck.attribute(pre.failed, on_base(list(pre.failed)))
        kv = {"legs": "precheck", "failed": ",".join(extra or sorted(pre.failed))}
        return done("red" if extra else "carrier_divergence", pre.detail(), **kv)
    # 5 候選全套
    cand_log = state / f"suite-{stamp}.log"
    cand = suite(clone, env, scope_stdin, cand_log)
    if cand.rc != 0:
        # OI-20261208-019：clone 隨後會被刪，失敗明細要先搬到持久痕跡目錄並把測試名附進末行
        found = preserve_failure_evidence(clone, state, stamp, cand_log)
        return _red_suite(cand, found, clone, pre, on_base, done)
    if os.path.exists(clone / ".env"):
        outcome.trace(home, branch=branch, step="clone_env_written")
    leg = legs[0](clone, head, new_tip) if legs[0] else None  # 5.5 Linux 腿（REQ-AP-CI-06）
    leg_kv = leg.fields() if leg else {}
    if leg:
        leg_kv.update(preserve_leg_tails(leg, state, stamp))  # 紅尾段落檔（OI-20261216-010）
        leg_kv.setdefault(outcome.UNCOVERED_KEY, 0)  # 單腿結局型別亦恆印（TCS §10.0(d)）
        outcome.trace(home, branch=branch, step="linux_leg", **leg_kv)
        if leg.blocks:
            return done("red", [leg.tail], legs=leg.label, **leg_kv)
    pf = legs[1](clone, head, new_tip) if legs[1] else None  # 5.7 CI 結構預跑（§21.14）
    leg_kv.update(pf.fields() if pf else {})
    if pf is not None and pf.blocks:
        return done("red", pf.detail, legs="ci_preflight", **leg_kv)
    # 6 ff（main 只多了夜間回填提交時續做，APD §3.6）
    why = nightly_backfill.fast_forward(g, cg, main, clone, head, new_tip, leg_kv, home, branch)
    if why is not None:
        return done("ff_refused", why)
    cr.unlink_venv(clone)
    left = _cleanup_agent(g, branch, tip, g.out("merge-base", head, tip), home)
    kv: dict[str, object] = {"branch_tip": tip[:12], **leg_kv}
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


def _red_suite(cand, found, clone, pre, on_base, done) -> MergeResult:
    """全套紅的歸屬：有測試名且認得出檔案者才回主樹 HEAD 重跑；否則一律算候選的紅。"""
    kv: dict[str, object] = {**found.verdict_fields()}
    items: dict[str, set[str]] = {}
    unknown = not found.failed_tests
    for name in found.failed_tests:
        item = precheck.item_of(clone, name)
        if item is None:
            unknown = True
        else:
            items.setdefault(item, set()).add(precheck.normalize_name(name))
    if pre is not None and (miss := sorted(set(items) - pre.ran)):
        kv["precheck_miss"] = "|".join(miss)
    extra = precheck.attribute(items, on_base(list(items))) if items else []
    if items and not unknown and not extra:
        return done("carrier_divergence", [cand.tail], legs="|".join(sorted(items)), **kv)
    if set(extra) < set(items):
        kv["main_red"] = "|".join(sorted(set(items) - set(extra)))
    return done("red", [cand.tail], legs="|".join(cand.red_legs), **kv)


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
    # DEF-200-702：代理 worktree 的 `.venv` 常是指向主樹的 junction，`git worktree remove` 會穿透
    # 刪光主 `.venv`；先拆連結，拆不掉就不交給 git、保留 worktree 並記痕跡。
    if wt and link_safe_remove.remove_worktree(wt, lambda a: g(*a)) is None:
        outcome.trace(home, branch=branch, step="cleanup_aborted", why="worktree 內連結拆不掉")
    if g("branch", "-d", branch).returncode != 0 and not agent_worktree(g, branch):
        g("update-ref", "-d", f"refs/heads/{branch}", tip)
    return []
