# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-CI04／CI06／CI08／CI09（TCS-Autopilot §9.3：E2E-CI-4／5／6／7；REQ-AP-CI-04／06／08／09）。

載具：
- CI04：①真 `gh api`（唯讀；任何 rerun 即中止）讀 run 48110959155 attempt 1，餵真 `capacity.judge_run`；
  ②真 `tools/ci_wait.py` 行程，只有 `gh` 經 sitecustomize 重放（attempt 1 容量取消→attempt 2 綠），不對真 GitHub 發 rerun。
- CI06／CI08：拋棄式 `git clone --shared` 當 main，跑真 `merge.merge()`（真 clone、真載具環境、真痕跡、真 ff），
  不碰本 repo 的任何分支。CI06 用真 docker Linux 腿；Windows 全套以固定回綠的探針代替（CI06 只斷言 Linux 腿）。
  CI08 的全套以「在載具環境起真直譯器量環境」的探針代替；`AUTOSDD_RV_CI_FULLSUITE=1` 時改跑真 pre-push 全套，
  沒設就在其餘子項全過後判 ENV（「全套綠」沒驗到，不得算 PASS）。
- CI09：真 `tools/probe/ciwait_red_census.py`（真 gh，唯讀）。
`lib.autopilot`／`lib.ciwait` 一律在子行程腳本內匯入（realverify 套件不新增跨套件 import）。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from lib import temp_roots

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .sessionctl_park import force_rmtree

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CAPACITY_RUN = 48110959155
FULL_SUITE_ENV = "AUTOSDD_RV_CI_FULLSUITE"
#: CI06 的兩棵樹：修復前（推上去三紅）與修復後（CI 綠的 head）。
BEFORE_FIX, AFTER_FIX = "c75a40d5", "bac716a5"
#: 那三紅的載體測試檔（修復提交 200f402e／ec755bd2／be2fb4b9・7f7dac34 各改的那支）；候選提交各加一行註解使其「受影響」。
TOUCHED = ("tools/tests/test_link_safe_remove.py", "tools/tests/test_realverify_lib.py",
           "tools/tests/test_selfimproving_backtest.py")


def _run(argv: list[str], *, cwd: Path = REPO, env: dict | None = None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=str(cwd), env=env or {**os.environ, "PYTHONUTF8": "1"}, capture_output=True,  # noqa: S603
                          encoding="utf-8", errors="replace", timeout=timeout, check=False, creationflags=NOWIN,
                          stdin=subprocess.DEVNULL)


def _last(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else ""


def _work_root(tag: str) -> Path:
    root = temp_roots.configured_tmp_root() / "ci_e2e" / f"{tag}_{time.strftime('%H%M%S')}_{os.getpid()}"
    root.mkdir(parents=True)
    return root


def _remove_root(root: Path) -> None:
    """先卸掉殘留的 `.venv` 連結（只刪連結本身），確認沒有了才遞迴刪。"""
    for link in [*root.glob("*/.venv"), *root.glob("*/*/.venv")]:
        if link.is_symlink():
            link.unlink()
        else:
            os.rmdir(link)  # junction：rmdir 只拆連結；若是實體非空目錄會拋錯，寧可留著不遞迴刪
    force_rmtree(root)


# ---------------------------------------------------------------- CI04
_JUDGE = """\
import json, sys
sys.path[:0] = [sys.argv[1] + "/tools/lib", sys.argv[1] + "/tools"]
from lib.ciwait import capacity, ghio

def read_only(argv):
    if "rerun" in argv:
        raise SystemExit("唯讀量測不得 rerun：" + " ".join(argv))
    return ghio.default_runner(argv)

rid = int(sys.argv[2])
rc, _o, err = read_only(["gh", "api", "repos/{owner}/{repo}/actions/runs/%d/attempts/1/jobs" % rid])
if rc != 0:
    print(json.dumps({"expired": "404" in err, "error": err[-200:]}))
else:
    found = capacity.judge_run({"databaseId": rid, "attempt": 1, "conclusion": "failure"}, read_only)
    print(json.dumps({"found": [[e.job, e.rule, round(e.minutes, 2)] for e in found or []]}))
"""

_FAKE_GH = r'''
import json, os, subprocess
_real = subprocess.run


def _done(argv, out="", rc=0):
    return subprocess.CompletedProcess(argv, rc, out, "")


def _fake(argv, *a, **kw):
    if not (isinstance(argv, list) and argv and argv[0] == "gh"):
        return _real(argv, *a, **kw)
    log, sha = os.environ["FAKE_GH_LOG"], os.environ["FAKE_SHA"]
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(" ".join(argv) + "\n")
    with open(log, encoding="utf-8") as fh:
        rerun = "gh run rerun" in fh.read()
    if argv[1:3] == ["run", "rerun"]:
        return _done(argv)
    if argv[1:3] == ["run", "list"]:
        row = {"databaseId": 700, "workflowName": "macos-compat-ci", "status": "completed",
               "conclusion": "success" if rerun else "failure", "headSha": sha, "headBranch": "main",
               "attempt": 2 if rerun else 1, "createdAt": "2026-12-08T16:50:39Z", "updatedAt": "2026-12-08T17:06:21Z"}
        return _done(argv, json.dumps([row]))
    if argv[1] == "api" and argv[2].endswith("/annotations"):
        return _done(argv, json.dumps([{"message": "The job was not acquired by Runner of type hosted"}]))
    if argv[1] == "api" and "/jobs" in argv[2]:
        base = {"head_branch": "main", "head_sha": sha, "created_at": "2026-12-08T16:50:40Z"}
        lost = dict(base, id=7, name="shard (3)", conclusion="cancelled", steps=[], runner_name="",
                    completed_at="2026-12-08T17:05:41Z")
        agg = dict(base, id=8, name="aggregate", conclusion="failure", steps=[{"name": "x"}], runner_name="r1",
                   completed_at="2026-12-08T17:06:20Z")
        return _done(argv, json.dumps({"jobs": [lost, agg]}))
    if argv[1:3] == ["run", "view"]:
        from lib import suite_shard
        return _done(argv, "\n".join([suite_shard.SELFCHECK_HEADER_PREFIX,
                                      suite_shard.PROBLEM_LINE_PREFIX + suite_shard.MISSING_SHARD_PREFIXES[0]]))
    return _done(argv, rc=1)


subprocess.run = _fake
'''


@case("RV-AP-CI04", "autopilot-ci", refs=("E2E-CI-4", "AC-CI-04a"))
def ci04_capacity_judged_and_rerun_once(ctx: CaseContext) -> None:
    """E2E-CI-4：真 run 的容量形態被真判準判為容量取消（不 rerun）；真 `ci_wait` 行程在重放上恰重跑一次後判綠。"""
    if _run(["gh", "auth", "status"], timeout=60).returncode != 0:
        raise EnvMissing("gh 未登入")
    proc = _run([sys.executable, "-c", _JUDGE, str(REPO), str(CAPACITY_RUN)])
    ctx.check(proc.returncode == 0, f"判讀腳本 rc={proc.returncode} {proc.stderr[-400:]}")
    got = json.loads(_last(proc))
    if got.get("expired"):
        ctx.evidence(f"① run {CAPACITY_RUN} 已超過 GitHub 保存期（expired）；主證改為 ② 重放")
    else:
        ctx.check("found" in got, f"① 讀不到 run jobs：{got}")
        ctx.check(bool(got["found"]) and {r for _j, r, _m in got["found"]} == {"annotation"}, f"① 應判容量取消（annotation 規則）：{got}")
        ctx.evidence(f"① 真 run {CAPACITY_RUN} attempt 1 判 cloud-capacity：{got['found']}")
    root = _work_root("ci04")
    try:
        (root / "site").mkdir()
        (root / "site" / "sitecustomize.py").write_text(_FAKE_GH, encoding="utf-8")
        sha = _run(["git", "-C", str(REPO), "rev-parse", "HEAD"]).stdout.strip()
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(root / "site"), "AUTOSDD_TRACE_DIR": str(root / "trace"),
               "FAKE_GH_LOG": str(root / "gh.log"), "FAKE_SHA": sha}
        (root / "trace").mkdir()
        wait = _run([sys.executable, str(REPO / "tools" / "ci_wait.py"), "--commit", sha, "--interval-sec", "1",
                     "--timeout-min", "2", "--grace-min", "0"], env=env, timeout=300)
        last = _last(wait)
        calls = (root / "gh.log").read_text(encoding="utf-8").splitlines()
        reruns = [ln for ln in calls if ln.startswith("gh run rerun")]
        ctx.check(wait.returncode == 0 and last.startswith("CI_WAIT_VERDICT=pass"), f"② 應判綠 rc0：rc={wait.returncode} {last} {wait.stderr[-300:]}")
        ctx.check(reruns == ["gh run rerun 700 --failed"], f"② 應恰 1 次 rerun --failed：{reruns}")
        queue = root / "trace" / "autosdd_ci_queue.jsonl"
        rows = [json.loads(ln) for ln in queue.read_text(encoding="utf-8").splitlines() if ln.strip()]
        ctx.check([(r["event"], r["run"], r["attempt"], r["rule"]) for r in rows] == [("ci_rerun", 700, 1, "annotation")], f"② 痕跡應恰一列 ci_rerun：{rows}")
        ctx.evidence(f"② 重放：rerun 1 次、痕跡 ci_rerun、末行 {last[:90]}")
    finally:
        _remove_root(root)


# ---------------------------------------------------------------- CI06／CI08 共用
_DRIVER = """\
import json, os, subprocess, sys
from pathlib import Path
repo, main, home, tmp, venv, mode = (Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]),
                                     Path(sys.argv[4]), Path(sys.argv[5]), sys.argv[6])
sys.path[:0] = [str(repo / "tools" / "lib"), str(repo / "tools")]
from lib.autopilot import childenv, linuxleg, merge, outcome
from lib.ciwait import classify

outputs, seen = [], {}

def record(argv, **kw):
    proc = subprocess.run(argv, **kw)
    if list(argv[:2]) == ["docker", "run"]:
        outputs.append((proc.stdout or "") + (proc.stderr or ""))
    return proc

def green_suite(clone, env, stdin, log):
    return merge.SuiteResult(0)

def env_probe(clone, env, stdin, log):
    py = clone / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    out = subprocess.run([str(py), "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
                         env=dict(env), cwd=clone, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    got = json.loads(out)
    fold = str.upper if sys.platform == "win32" else str
    foreign = sorted(k for k in got if fold(k) not in childenv.registered_keys() and not k.startswith("__"))
    root = got.get(childenv.TMP_ROOT_KEY, "")
    seen.update(foreign=foreign, tmp_root=root, tmp_root_len=len(root))
    bad = bool(foreign) or not root or len(root) > childenv.DEFAULT_TMP_ROOT_MAX
    log.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    return merge.SuiteResult(1, ["env-probe"], json.dumps(seen)) if bad else merge.SuiteResult(0)

kw = {"main": main, "home": home, "tmp_root": tmp, "venv_src": venv}
if mode == "linux":
    kw["suite"] = green_suite
    kw["linux_leg"] = lambda c, b, t: linuxleg.run_leg(c, b, t, mode="gate", runner=record)
elif mode in ("env", "env-mutant"):
    kw["suite"] = env_probe
if mode == "env-mutant":  # 舊行為：整包繼承父行程環境
    childenv.build = lambda parent, **_kw: dict(parent)
res = merge.merge("rv-candidate", **kw)
cats, names = {}, []
for block in "".join(outputs).split("=" * 70)[1:]:
    head = block.strip().splitlines()[0] if block.strip() else ""
    if head.startswith(("FAIL:", "ERROR:")):
        names.append(head)
        cats.setdefault(classify.classify_job(block, [head]), []).append(head)
trace = outcome.read_trace(home)
print("RESULT=" + json.dumps({
    "verdict": res.verdict, "line": res.line, "detail": [d[-600:] for d in res.detail], "categories": cats,
    "failed": names, "probe": seen, "registered": sorted(childenv.registered_keys()),
    "env_keys": next((r.get("env_keys") for r in trace if r.get("step") == "env"), None),
    "tail": "".join(outputs)[-1500:]}, ensure_ascii=False))
"""


def _git(cwd: Path, *args: str) -> str:
    r = _run(["git", "-C", str(cwd), "-c", "user.name=rv-ci", "-c", "user.email=rv-ci@example.invalid", *args], timeout=900)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} rc={r.returncode} {r.stderr[-300:]}")
    return r.stdout.strip()


def _throwaway_main(root: Path, base: str, edits: dict[str, str | bytes]) -> Path:
    """拋棄式 main：共用物件庫的 clone，HEAD=`base`；分支 `rv-candidate` 上一個提交（`edits`：str＝附加、bytes＝整檔覆寫）。"""
    main = root / "main"
    sha = _git(REPO, "rev-parse", "--verify", f"{base}^{{commit}}")
    _git(root, "clone", "-q", "--shared", "--no-checkout", str(REPO), str(main))
    _git(main, "checkout", "-q", "-B", "main", sha)
    _git(main, "checkout", "-q", "-b", "rv-candidate")
    for rel, body in edits.items():
        path = main / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else path.read_bytes() + body.encode() if path.is_file() else body.encode())
        _git(main, "add", "-f", rel)
    _git(main, "commit", "-q", "--no-verify", "-m", "rv candidate")
    _git(main, "checkout", "-q", "main")
    return main


def _merge(ctx: CaseContext, root: Path, main: Path, mode: str, env: dict | None = None, timeout: int = 2400) -> dict:
    venv = (REPO / ".venv").resolve()
    proc = _run([sys.executable, "-c", _DRIVER, str(REPO), str(main), str(root / f"home-{mode}"), str(root / "t"), str(venv), mode],
                env=env, timeout=timeout)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT=")]
    ctx.check(proc.returncode == 0 and bool(lines), f"merge 驅動腳本失敗 rc={proc.returncode} {proc.stdout[-300:]} {proc.stderr[-800:]}")
    return json.loads(lines[-1][len("RESULT="):])


def _docker_ready() -> None:
    if shutil.which("docker") is None or _run(["docker", "info", "--format", "{{.OSType}}"], timeout=60).stdout.strip() != "linux":
        raise EnvMissing("skip_docker_absent：docker（Linux 容器模式）不在場")


@case("RV-AP-CI06", "autopilot-ci", refs=("E2E-CI-5", "AC-CI-06b", "AC-CI-06c"))
def ci06_linux_leg_reproduces_and_clears(ctx: CaseContext) -> None:
    """E2E-CI-5：修復前的樹 ⇒ `linux=red` 至少重現 platform（路徑上限）與 env-missing（無 `.venv`）兩類；修復後的樹 ⇒ `linux=ok`。"""
    _docker_ready()
    edits: dict[str, str | bytes] = {rel: "\n# rv-ci06 affected marker\n" for rel in TOUCHED}
    edits["tools/act/Dockerfile.linuxleg"] = (REPO / "tools" / "act" / "Dockerfile.linuxleg").read_bytes()  # 舊樹還沒有 Linux 腿映像定義
    for base, want in ((BEFORE_FIX, "red"), (AFTER_FIX, "ok")):
        root = _work_root(f"ci06{want}")
        try:
            got = _merge(ctx, root, _throwaway_main(root, base, edits), "linux")
            line = got["line"]
            if want == "red":
                ctx.check(got["verdict"] == "red" and "linux=red" in line, f"{base} 應 linux=red：{line} {got['detail']}")
                ctx.check({"platform", "env-missing"} <= set(got["categories"]), f"{base} 應至少重現 platform＋env-missing 兩類：{got['categories']} tail={got['tail'][-600:]}")
                ctx.evidence(f"{base} 修復前：{line[:140]}；類別 " + "、".join(f"{k}={len(v)}" for k, v in got["categories"].items()))
            else:
                ctx.check(got["verdict"] == "ok" and "linux=ok" in line, f"{base} 應 linux=ok 且合入：{line} {got['detail']} failed={got['failed'][:5]}")
                ctx.evidence(f"{base} 修復後：{line[:140]}")
        finally:
            _remove_root(root)


@case("RV-AP-CI08", "autopilot-ci", refs=("E2E-CI-6", "AC-CI-08a", "AC-CI-08d"))
def ci08_carrier_env_is_allowlisted(ctx: CaseContext) -> None:
    """E2E-CI-6：父行程沒有 `AUTOSDD_TEST_TMP_ROOT` 且帶白名單外鍵 ⇒ 載具環境只含登記鍵、暫存根短、合入 ok；
    突變（整包繼承）⇒ 同一探針紅。"""
    full = os.environ.get(FULL_SUITE_ENV) == "1"
    parent = {k: v for k, v in os.environ.items() if k.upper() != "AUTOSDD_TEST_TMP_ROOT"}
    parent.update(PYTHONUTF8="1", AUTOSDD_RV_FOREIGN_KEY="leak")
    root = _work_root("ci08")
    try:
        main = _throwaway_main(root, "HEAD", {"ci-e2e-env-probe.txt": "rv-ci08\n"})
        if not full:  # 突變先跑：它不得合入，main 維持原狀供正控使用
            bad = _merge(ctx, root, main, "env-mutant", env=parent)
            ctx.check(bad["verdict"] != "ok", f"突變（整包繼承）應紅：{bad['line']}")
            ctx.check("AUTOSDD_RV_FOREIGN_KEY" in (bad["env_keys"] or []), f"突變的 env_keys 應含白名單外鍵：{bad['env_keys']}")
            ctx.evidence(f"突變：{bad['line'][:100]}")
        got = _merge(ctx, root, main, "env-full" if full else "env", env=parent, timeout=10_800 if full else 2400)
        keys = got["env_keys"] or []
        outside = [k for k in keys if k.upper() not in {r.upper() for r in got["registered"]}]
        ctx.check(got["verdict"] == "ok", f"白名單環境應合入 ok：{got['line']} {got['detail']}")
        ctx.check(bool(keys) and not outside and "AUTOSDD_TEST_TMP_ROOT" in keys, f"merge.jsonl env_keys 不得含白名單外鍵：{outside} {keys}")
        ctx.evidence(f"{'真全套' if full else '環境探針'}：{got['line'][:100]}；env_keys {len(keys)} 個全在登記表；探針 {got['probe']}")
    finally:
        _remove_root(root)
    if not full:
        raise EnvMissing(f"環境白名單子項全過（含突變紅），但「全套綠」未跑：需單一全套空檔設 {FULL_SUITE_ENV}=1 重跑本案")


# ---------------------------------------------------------------- CI09
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"


@case("RV-AP-CI09", "autopilot-ci", refs=("E2E-CI-7", "AC-CI-09b"))
def ci09_census_is_read_only(ctx: CaseContext) -> None:
    """E2E-CI-7：真 gh 普查輸出類別計數／unknown／未覆蓋紅／已結案仍紅＝0；`ci-e2e/*` 不計入；帳本 sha 不變。"""
    if _run(["gh", "auth", "status"], timeout=60).returncode != 0:
        raise EnvMissing("gh 未登入")
    ledgers = [REPO / "docs" / "06_quality" / n for n in ("OpenItems_Event_Ledger.jsonl", "AutoSDD_Defect_Log.md")]
    before = [_sha(p) for p in ledgers]
    proc = _run([sys.executable, str(REPO / "tools" / "probe" / "ciwait_red_census.py"), "--since-days", "14"], timeout=900)
    out = proc.stdout
    ctx.check(proc.returncode == 0, f"普查 rc={proc.returncode} {out[-300:]} {proc.stderr[-300:]}")
    for head in ("紅 run ", "類別計數：", "unknown 計數：", "紅到綠時差", "未覆蓋紅（", "已結案但後代仍紅"):
        ctx.check(any(ln.startswith(head) for ln in out.splitlines()), f"普查缺欄「{head}」：{out[:600]}")
    last = _last(proc)
    ctx.check(last.startswith("CI_CENSUS_VERDICT=red_runs=") and last.endswith("closed_still_red=0"), f"末行不合或有已結案仍紅：{last}")
    listed = _run(["gh", "run", "list", "--limit", "200", "--json", "headSha,headBranch"], timeout=300)
    rows = json.loads(listed.stdout)
    main_shas = {r["headSha"][:8] for r in rows if r["headBranch"] == "main"}
    probe_only = {r["headSha"][:8] for r in rows if str(r["headBranch"]).startswith("ci-e2e/")} - main_shas
    ctx.check(not [s for s in probe_only if s in out], f"ci-e2e/* 分支的 SHA 不得計入：{[s for s in probe_only if s in out]}")
    ctx.check([_sha(p) for p in ledgers] == before, "普查前後帳本 sha 應不變")
    ctx.evidence(f"{last}；帳本 sha 不變；探針分支獨有 SHA {len(probe_only)} 個皆不在輸出")
