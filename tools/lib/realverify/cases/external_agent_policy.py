"""RV-EA07～09、11～15、17～21：外部模型代理判斷面（PRD §4.8；TCS §12.3；OI-20261230-013）。

一律走 CLI 子行程（`tools/external_agent.py`）。「假件」＝路由指到 `fake`：容器無網路、假後端、
假主控行程、假額度檔，零花費。EA07／EA11 打真供應商（花訂閱額度），缺金鑰或主控即 EnvMissing。
不起 claude（容器內的假件除外）、不登記排程；只清自己建的容器與暫存目錄。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from lib import link_safe_remove

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CLI = REPO / "tools" / "external_agent.py"
FAKE = "fake:fake-model"
NOTE = "docs/04_planning/rv_ea_note.md"
REPORT = "VERIFY_CLAIM: pass\nSUMMARY: rv\n"


def _run(argv: list[str], env: dict | None = None, cwd: Path = REPO, timeout: int = 600):
    return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                          env=env, cwd=str(cwd), timeout=timeout, creationflags=NOWIN)


def _git(cwd: Path, *args: str, data: str | None = None) -> str:
    got = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, input=data,
                         encoding="utf-8", errors="replace", creationflags=NOWIN, check=True)
    return got.stdout.strip()


def _verdict(out: str) -> dict[str, str]:
    lines = [ln for ln in out.splitlines() if ln.startswith("EA_VERDICT=")]
    if not lines:
        return {"word": "", "raw": out[-500:]}
    word, *pairs = lines[-1][len("EA_VERDICT="):].split()
    return {"word": word, **dict(p.split("=", 1) for p in pairs if "=" in p)}


def _need_docker() -> None:
    try:
        ok = _run(["docker", "version"], timeout=60).returncode == 0
    except OSError:
        ok = False
    if not ok:
        raise EnvMissing("需要可用的 Docker")


def _run_ids(home: Path) -> set[str]:
    runs = home / "runs"
    return {p.name for p in runs.iterdir()} if runs.is_dir() else set()


def _containers(home: Path) -> set[str]:
    """只認本案 `home` 的執行編號：比全機標籤會撞到同時段別人起的容器（RV-EA18 紅過）。"""
    got = _run(["docker", "ps", "-a", "--filter", "label=autosdd.extagent",
                "--format", '{{.ID}} {{.Label "autosdd.extagent"}}'], timeout=60)
    mine = _run_ids(home)
    return {cid for cid, _, run_id in (ln.partition(" ") for ln in got.stdout.splitlines())
            if run_id.strip() in mine}

class _World:
    """自己的 EXTERNAL_HOME、假主控行程、假額度檔；`close` 只殺自己起的行程。"""

    def __init__(self, ctx: CaseContext, *, route: str = "", repo: Path = REPO) -> None:
        self.ctx, self.repo = ctx, repo
        self.root = ctx.tmpdir("autosdd_realverify_probe_")
        self.home, self.quota = self.root / "home", self.root / "quota.json"
        self.sessions = self.root / "sessions"
        self.sessions.mkdir()
        self.sid = f"rv-ea-{os.getpid()}-{int(time.time())}"
        self.mains: list[subprocess.Popen] = []
        self.env = {k: v for k, v in os.environ.items() if k != "AUTOSDD_UNATTENDED"}
        self.env.update(AUTOSDD_EXTERNAL_HOME=str(self.home), PYTHONUTF8="1",
                        AUTOSDD_EXTERNAL_FAKE_QUOTA=str(self.quota))
        if route:
            self.env["AUTOSDD_EXTERNAL_ROUTE"] = route
        self.set_quota(100)

    def set_quota(self, left: float, reset_in: float = 3600) -> None:
        tmp = self.quota.with_suffix(".tmp")
        tmp.write_text(json.dumps({"left": left, "reset_at": time.time() + reset_in}),
                       encoding="utf-8")
        for attempt in range(40):
            try:
                os.replace(tmp, self.quota)
                return
            except PermissionError:       # Windows：佇列行程正在讀
                if attempt == 39:
                    raise
                time.sleep(0.05)

    def main_window(self) -> subprocess.Popen:
        """假主控：一支睡眠行程＋它的登記列（只有 fake 供應商會讀這個目錄）。"""
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1800)"],
                                creationflags=NOWIN)
        self.mains.append(proc)
        for old in self.sessions.glob("*.json"):
            old.unlink()
        (self.sessions / f"{proc.pid}.json").write_text(json.dumps(
            {"sessionId": self.sid, "pid": proc.pid, "entrypoint": "cli"}), encoding="utf-8")
        self.env.update(AUTOSDD_EXTERNAL_FAKE_SESSIONS=str(self.sessions),
                        CLAUDE_CODE_SESSION_ID=self.sid)
        return proc

    def close(self) -> None:
        """停掉本案的件、刪它的容器與 volume、收它建的工作樹與分支，再收假主控。"""
        if _run_ids(self.home):
            _run(self.argv("stop", "--all", "--purge"), self.env, self.repo)
        for path in sorted(self.home.glob("runs/*/record.json")):
            rec = json.loads(path.read_text(encoding="utf-8"))
            tree, run_id = rec.get("worktree") or "", path.parent.name
            if tree and Path(tree).name == f"ea-{run_id}":      # 只收執行器替本案新建的
                git = ["git", "-C", rec["repo"]]
                link_safe_remove.remove_worktree(tree, lambda a: _run([*git, *a]), force=True)
                _run([*git, "branch", "-D", f"ea/{run_id}"])
        for proc in self.mains:
            proc.kill()
            proc.wait(timeout=10)

    def argv(self, *args: str) -> list[str]:
        return [sys.executable, str(self.repo / "tools" / "external_agent.py"), *args]

    def cli(self, *args: str, timeout: int = 600) -> tuple[dict, str]:
        got = _run(self.argv(*args), self.env, self.repo, timeout)
        out = got.stdout + got.stderr
        self.ctx.evidence(f"$ {' '.join(args)} → rc={got.returncode} {out.strip()[-400:]}")
        return _verdict(out), out

    def brief(self, name: str, turns: list[dict], *, verify: str = f"test -f {NOTE}",
              task_type: str = "docs", allow: str = NOTE, priority: int = 5, **extra) -> str:
        (self.root / f"{name}.json").write_text(
            json.dumps({"turns": turns, **extra}, ensure_ascii=False), encoding="utf-8")
        path = self.root / f"{name}.md"
        path.write_text(f"---\ntask_type: {task_type}\nsize: S\nallow: {allow}\nverify: {verify}\n"
                        f"priority: {priority}\nfake_scenario: {name}.json\n---\n{name}\n",
                        encoding="utf-8")
        return str(path)


def _write(path: str, content: str) -> dict:
    return {"tool": "Write", "input": {"file_path": path, "content": content}}


def _good_turns() -> list[dict]:
    return [{"tool": "Bash", "input": {"command": f"echo rv > {NOTE}"}},
            _write("/work/out/report.md", REPORT), {"text": "done"}]


def _bad_turns() -> list[dict]:
    return [_write("/work/out/report.md", REPORT), {"text": "done"}]


def _world(ctx: CaseContext, **kw) -> _World:
    if not CLI.is_file():
        raise EnvMissing("tools/external_agent.py 尚未合入")
    return _World(ctx, **kw)


def _real(ctx: CaseContext) -> _World:
    """打真供應商：需要本機金鑰與本視窗的 session id。"""
    _need_docker()
    if not str(os.environ.get("CLAUDE_CODE_SESSION_ID", "")).strip():
        raise EnvMissing("真供應商案例要在主控視窗內跑")
    w = _world(ctx)
    w.env.pop("AUTOSDD_EXTERNAL_FAKE_QUOTA")
    return w


@case("RV-EA07", "external_agent", refs=("R-4.8-11",))
def ea07_two_model_families(ctx: CaseContext) -> None:
    """同一把金鑰的另一模型族考 E1；只改設定檔加一家假端點也能跑一件。"""
    w = _real(ctx)
    got, _ = w.cli("exam", "--model", "minimax:DeepSeek-Flash", "--only", "E1", timeout=1200)
    ctx.check(got["word"] == "pass", f"DeepSeek-Flash E1 應通過：{got}")
    text = (w.repo / "tools/lib/externalagent/providers.toml").read_text(encoding="utf-8")
    custom = w.root / "providers.toml"
    custom.write_text(text + (
        '\n[providers.other]\nfake = true\nhost = "127.0.0.1"\nbase_url = "http://127.0.0.1:8089"\n'
        'quota = "file"\nauto = ["other-model"]\neffort = "high"\ncompact_window = 180000\n'
        '[providers.other.models."other-model"]\ncli_suffix = ""\nwindow_units = 1000000\n'),
        encoding="utf-8")
    w.env.update(AUTOSDD_EXTERNAL_PROVIDERS=str(custom), AUTOSDD_EXTERNAL_FAKE_QUOTA=str(w.quota))
    w.main_window()
    try:
        got, _ = w.cli("run", "--brief", w.brief("other", _good_turns()),
                       "--route", "other:other-model")
        ctx.check(got["word"] == "pass", f"只改設定的供應商應能跑：{got}")
    finally:
        w.close()


@case("RV-EA08", "external_agent", refs=("R-4.8-9",))
def ea08_auto_stays_in_m3(ctx: CaseContext) -> None:
    """`auto` 只在 M3.x 清單挑；M4 要明寫全名才用。"""
    w = _real(ctx)
    got, out = w.cli("route", "--size", "S", "--task-type", "code")
    if got.get("reason") in ("reserve", "no_fit", "quota_unreadable", "key_missing"):
        raise EnvMissing(f"本窗不可打對話端點：{got}")
    ctx.check("MiniMax-M4" not in got.get("model", ""), f"auto 不得挑 M4：{got}")
    ctx.check("MiniMax-M3" in out, f"應指向 M3.x（或 M3.x 未考）：{out}")
    w.env["AUTOSDD_EXTERNAL_ROUTE"] = "minimax:MiniMax-M4"
    got, out = w.cli("route", "--size", "S", "--task-type", "code")
    ctx.check("MiniMax-M4" in out, f"明寫才用 M4：{out}")


@case("RV-EA09", "external_agent", refs=("R-4.8-10",))
def ea09_route_to_claude_starts_nothing(ctx: CaseContext) -> None:
    _need_docker()
    w = _world(ctx, route="claude:sonnet")
    got, _ = w.cli("route", "--size", "S", "--task-type", "code")
    ctx.check(got["word"] == "use_claude", f"應改派 Claude：{got}")
    ctx.check(not _run_ids(w.home) and not _containers(w.home), "不得開件、不得起容器")


@case("RV-EA11", "external_agent", refs=("R-4.8-13",))
def ea11_entrance_exam(ctx: CaseContext) -> None:
    """真考 M3.1-Flash；沒考過的型號直接 `run` 要被擋且零花費。"""
    w = _real(ctx)
    try:
        got, out = w.cli("exam", "--model", "minimax:MiniMax-M3.1-Flash", timeout=2400)
        if got["word"] in ("quota", "budget"):
            raise EnvMissing(f"額度不足以考完：{got}")
        ctx.check(got["word"] in ("pass", "fail") and re.match(r"\d/5", got.get("score", "")),
                  f"應有分數：{got}")
        got, _ = w.cli("run", "--brief", w.brief("unexamined", _good_turns()),
                       "--route", "minimax:MiniMax-M2.7")
        ctx.check(got.get("reason") == "exam_required" and got.get("units", "0") in ("0", "-"),
                  f"未考應擋且零花費：{got}")
    finally:
        w.close()

@case("RV-EA12", "external_agent", refs=("R-4.8-14", "R-4.8-15", "R-4.8-17"))
def ea12_levels_and_forbidden_paths(ctx: CaseContext) -> None:
    w = _world(ctx)
    for i in range(8):
        folder = w.home / "runs" / f"20260101T0000{i:02d}-rv"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({
            "id": folder.name, "created_at": time.time() - 100 + i, "provider": "minimax",
            "model": "MiniMax-M3", "task_type": "code", "size": "S", "brief_path": "b", "base": "0",
            "repo": ".", "session_id": "s", "state": "done", "verdict": "pass", "accept": "pass",
            "units": 10, "review": {"verdict": "pass", "by": "rv", "p1": 0, "p2": 0,
                                    "at": time.time() - 90 + i}}), encoding="utf-8")
    got, out = w.cli("usage")
    ctx.check(got["word"] == "ok" and "code L1" in out, f"八件一次過應為 L1：{out}")
    brief = w.brief("forbidden", [], allow=".claude/hooks/x.py")
    got, _ = w.cli("queue", "add", "--brief", brief)
    ctx.check(got.get("reason") == "forbidden_allow", f"禁區任務書應拒：{got}")


@case("RV-EA13", "external_agent", refs=("R-4.8-16",))
def ea13_merge_gate(ctx: CaseContext) -> None:
    """真 git：沒尾行擋、審後改過擋、完整放行（走 `review` 與 `gate` 兩個子指令）。"""
    w = _world(ctx)
    repo = w.root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.email", "rv@example.invalid"), ("user.name", "rv"),
                       ("core.hooksPath", str(w.root / "nohooks"))):
        _git(repo, "config", key, value)
    (repo / "a.txt").write_text("0\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    results = {}
    for name in ("notrailer", "changed", "clean"):
        run_id = f"20260101T000000-{name}"
        tree = w.root / name
        _git(repo, "worktree", "add", "-q", str(tree), "-b", f"ea/{run_id}", base)
        (tree / "a.txt").write_text(f"{name}\n", encoding="utf-8")
        _git(tree, "add", "-A")
        folder = w.home / "runs" / run_id
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({
            "id": run_id, "created_at": time.time(), "provider": "fake", "model": "fake-model",
            "task_type": "docs", "size": "S", "brief_path": "b", "base": base, "repo": str(repo),
            "session_id": "s", "state": "done", "verdict": "pass", "accept": "pass",
            "branch": f"ea/{run_id}", "worktree": str(tree)}), encoding="utf-8")
        _, out = w.cli("review", "--run", run_id, "--pass", "--by", "rv")
        trailers = [ln.strip() for ln in out.splitlines() if ln.startswith("External-")]
        ctx.check(len(trailers) == 2, f"review 應印兩行尾行：{out}")
        if name == "changed":
            (tree / "a.txt").write_text("changed after review\n", encoding="utf-8")
            _git(tree, "add", "-A")
        message = name if name == "notrailer" else name + "\n\n" + "\n".join(trailers)
        _git(tree, "commit", "-q", "-F", "-", data=message)
        got, _ = w.cli("gate", "--repo", str(repo), "--base", base,
                       "--tip", _git(tree, "rev-parse", "HEAD"))
        results[name] = got["word"]
    ctx.check(results == {"notrailer": "gate_blocked", "changed": "gate_blocked",
                          "clean": "gate_pass"}, f"合入閘結果不對：{results}")


@case("RV-EA14", "external_agent", refs=("R-4.8-18", "R-4.8-19", "R-4.8-21"))
def ea14_admission_and_concurrency(ctx: CaseContext) -> None:
    _need_docker()
    w = _world(ctx)
    w.main_window()
    try:
        briefs = [w.brief(f"slow{i}", _good_turns(), sleep=20) for i in range(4)]
        procs = [subprocess.Popen(w.argv("run", "--brief", b, "--route", FAKE), env=w.env,
                                  cwd=str(w.repo), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                  creationflags=NOWIN) for b in briefs]
        got = [_verdict(p.communicate(timeout=600)[0]) for p in procs]
        ctx.evidence(str(got))
        ran = [g for g in got if g["word"] in ("pass", "fail")]
        ctx.check(len(ran) == 1, f"上限 1 件卻起跑 {len(ran)} 件：{got}")
        w.set_quota(8)
        low, _ = w.cli("run", "--brief", briefs[0], "--route", FAKE)
        ctx.check(low["word"] == "budget" and low.get("reason") == "no_fit",
                  f"放不下應拒：{low}")
    finally:
        w.close()


@case("RV-EA15", "external_agent", refs=("R-4.8-22", "R-4.8-23"))
def ea15_accounting_and_pace_line(ctx: CaseContext) -> None:
    _need_docker()
    w = _world(ctx)
    w.main_window()
    try:
        ran, _ = w.cli("run", "--brief", w.brief("acc", _good_turns()), "--route", FAKE)
        ctx.check(ran["word"] == "pass", f"假件應過：{ran}")
        _, out = w.cli("usage")
        ctx.check(f"runs=1 units={ran.get('units')}" in out, f"帳加總不一致：{out}")
        before = _run_ids(w.home), _containers(w.home)
        got = _run(w.argv("route", "--pace-line"), w.env, w.repo, 60)
        lines = got.stdout.strip().splitlines()
        ctx.check(got.returncode == 0 and len(lines) == 1 and lines[0].startswith("external:"),
                  f"pace 行應恰一行：{got.stdout!r}")
        ctx.check((_run_ids(w.home), _containers(w.home)) == before, "pace 行不得起容器")
        status = _run([sys.executable, str(REPO / "tools/sessionctl.py"), "status"], w.env)
        ctx.check(sum(ln.startswith("external:") for ln in status.stdout.splitlines()) == 1,
                  f"status 應多一行：{status.stdout[-500:]}")
    finally:
        w.close()


@case("RV-EA17", "external_agent", refs=("R-4.8-2", "R-4.8-29"))
def ea17_no_key_and_linux_unit_tests(ctx: CaseContext) -> None:
    """乾淨 clone（無 .env、無金鑰變數）給一行原因走下一候選；同一份在 Linux 容器跑單元測試。"""
    _need_docker()
    clone = ctx.tmpdir("autosdd_realverify_probe_") / "repo"
    _git(REPO, "clone", "-q", str(REPO), str(clone))
    w = _world(ctx, repo=clone)
    w.env.pop("MINIMAX_API_KEY", None)
    got, out = w.cli("route", "--size", "S", "--task-type", "code")
    ctx.check(got["word"] == "use_claude" and "key_missing" in out, f"應一行原因走 Claude：{out}")
    tags = _run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}",
                 "autosdd-extagent"], timeout=60).stdout.split()
    if not tags:
        raise EnvMissing("沒有 autosdd-extagent 映像（先跑一件假件建起來）")
    name = f"autosdd-ea-rv17-{os.getpid()}"
    script = ("cp -r /src /tmp/repo && cd /tmp/repo/tools/tests && python3 -m unittest "
              "test_externalagent_policy test_externalagent_queue 2>&1 | tail -20")
    done = _run(["docker", "run", "--rm", "--name", name, "--network", "none",
                 "-v", f"{clone}:/src:ro", tags[0], "bash", "-o", "pipefail", "-c", script])
    ctx.evidence(done.stdout[-800:])
    ctx.check(done.returncode == 0 and "skipped" not in done.stdout,
              f"Linux 單元測試應全綠無 skip：{done.stdout[-800:]}{done.stderr[-300:]}")


def _queue(w: _World) -> subprocess.Popen:
    log = (w.root / f"queue_{time.time_ns()}.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(w.argv("queue", "run"), env=w.env, cwd=str(w.repo), stdout=log,
                            stderr=subprocess.STDOUT, creationflags=NOWIN)
    proc.log = Path(log.name)
    log.close()
    return proc


def _wait(ctx: CaseContext, what: str, probe, seconds: float = 180) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if probe():
            return
        time.sleep(2)
    ctx.check(False, f"等不到：{what}")


@case("RV-EA18", "external_agent", refs=("R-4.8-7", "R-4.8-25"))
def ea18_queue_sleeps_resumes_and_survives_window(ctx: CaseContext) -> None:
    """額度 0 就睡（無容器）；回來才派；中途關掉假主控再重掛，先接半路件。"""
    _need_docker()
    w = _world(ctx, route="fake:auto")
    main = w.main_window()
    try:
        w.brief("first", _good_turns(), sleep=40, priority=9)
        w.brief("second", _good_turns(), priority=1)
        for name in ("first", "second"):
            w.cli("queue", "add", "--brief", str(w.root / f"{name}.md"),
                  "--priority", "9" if name == "first" else "1")
        w.set_quota(0, reset_in=10)
        proc = _queue(w)
        time.sleep(15)
        ctx.check(proc.poll() is None and not _run_ids(w.home), "額度 0 應睡著且不起容器")
        w.set_quota(100)
        _wait(ctx, "起容器", lambda: _containers(w.home))
        main.kill()
        proc.wait(timeout=90)
        out = proc.log.read_text(encoding="utf-8")
        ctx.evidence(out[-600:])
        ctx.check(_verdict(out)["word"] == "main_gone", f"主控沒了應結束：{out[-600:]}")
        ctx.check(not _containers(w.home), "不得留容器")
        w.main_window()
        got, out = w.cli("queue", "run")
        ctx.check(got["word"] == "queue_empty", f"重掛應跑完：{out}")
        rows = json.loads((w.home / "queue.json").read_text(encoding="utf-8"))
        ctx.check([r["state"] for r in rows] == ["passed", "passed"], f"兩件都要過：{rows}")
    finally:
        w.close()


@case("RV-EA19", "external_agent", refs=("R-4.8-26",))
def ea19_waste_is_listed_and_unknown_is_not_zero(ctx: CaseContext) -> None:
    w = _world(ctx)
    w.home.mkdir(parents=True)
    (w.home / "windows.jsonl").write_text(json.dumps(
        {"at": time.time(), "window_end": time.time() - 60, "left": 71, "queued": 3,
         "reason": "main_gone"}) + "\n", encoding="utf-8")
    _, out = w.cli("usage")
    ctx.check("浪費" in out and "71%" in out and "main_gone" in out, f"應列浪費與原因：{out}")
    ctx.check("未量" in out and "浪費 0" not in out, f"沒紀錄的窗不得顯示為 0：{out}")


@case("RV-EA20", "external_agent", refs=("R-4.8-27",))
def ea20_batch_wakes_once_and_bounces_once(ctx: CaseContext) -> None:
    _need_docker()
    w = _world(ctx, route="fake:auto")
    w.main_window()
    try:
        for name, priority, turns in (("a", 9, _good_turns()), ("b", 8, _good_turns()),
                                      ("c", 7, _good_turns()), ("bad", 1, _bad_turns())):
            w.cli("queue", "add", "--brief", w.brief(name, turns), "--priority", str(priority))
        got, out = w.cli("queue", "run", "--batch", "3", timeout=900)
        ctx.check(got["word"] == "batch_ready", f"三件應攢滿一批：{out}")
        got, out = w.cli("queue", "run", "--batch", "3", timeout=900)
        ctx.check(got["word"] == "needs_human", f"必敗件應交人：{out}")
        records = [json.loads(p.read_text(encoding="utf-8"))
                   for p in (w.home / "runs").glob("*/record.json")]
        bad = [r for r in records if r["accept"] == "fail"]
        ctx.check(len(bad) == 1 and bad[0]["attempts"] == 2, f"必敗件應恰退改一次：{bad}")
    finally:
        w.close()


@case("RV-EA21", "external_agent", refs=("R-4.8-30",))
def ea21_model_comparison_crosses_windows(ctx: CaseContext) -> None:
    """一串模型依序考：剩不到 15% 就睡到重置接著考，比較表印得出逐題用量。"""
    _need_docker()
    w = _world(ctx)
    w.main_window()
    try:
        w.set_quota(10, reset_in=5)
        log = w.root / "series.log"
        with log.open("w", encoding="utf-8") as out:
            proc = subprocess.Popen(
                w.argv("exam", "--models", FAKE, "--wait-reset"), env=w.env, cwd=str(w.repo),
                stdout=out, stderr=subprocess.STDOUT, creationflags=NOWIN)
        time.sleep(10)
        ctx.check(proc.poll() is None and not _run_ids(w.home), "剩 10% 應等待且不起容器")
        w.set_quota(100)
        proc.wait(timeout=900)
        text = log.read_text(encoding="utf-8")
        ctx.check(_verdict(text)["word"] == "ok", f"跨窗應考完：{text[-500:]}")
        ctx.check(len(_run_ids(w.home)) == 5, f"五題各一次執行：{_run_ids(w.home)}")
        board = w.cli("scoreboard")[1]
        ctx.check(f"{FAKE} | " in board and "未量" not in board, f"比較表應有逐題用量：{board}")
    finally:
        w.close()
