"""一次執行：主控在場、claude argv、起容器串流、用量煞車、判決、覆驗、套用（TCS §2、§4.4）。

B 包模組（providers／budget／checks／ledger）一律經 `_mod()` 取用：只依賴 §1.1 簽名。
"""
from __future__ import annotations

import importlib
import json
import os
import secrets
import time
import uuid
from pathlib import Path

import claude_session_registry
import sched_isolation

from . import container, records
from .accept import (
    CHECK_SEC,
    STALE_SEC,
    apply_patch,
    docker_env,
    git,
    judge_patch,
    open_modes,
    write_job,
)
from .records import Config, Decision, Deps, Record, Refused, Task
from .supervise import Host, Meter, add_usage, judge, spawn, supervise

TOOLSET = "Read,Glob,Grep,Write,Edit,Bash"
PROMPT = "先完整讀 /in/brief.md 照做，最後把報告寫到 /work/out/report.md。"
SYSTEM = """你在一個隔離的 Docker 容器裡，目前目錄是程式碼副本，碰不到主機。
任務書在 /in/brief.md。只改任務書 `allow` 列的路徑（`-` 代表唯讀件，不改任何檔）。
做不到就照實說；不得改弱、刪除或跳過測試來讓結果變綠。不 commit 也沒關係。
報告寫到 /work/out/report.md，必含一行 `VERIFY_CLAIM: pass|fail|none`（`verify` 指令你自己跑的結果）
與一行 `SUMMARY: …`。繁體中文、簡短。
"""
#: 隔離用的鍵一律由執行器補上（供應商設定壞掉也不載入主控的 CLAUDE.md 與記憶）。
ISOLATION_ENV = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
QUOTA_SEC, STALL_SEC = 60, 900
NOTE_MAX = 2000
RESUME_PROMPT = "接著做完。上一段的報告已清掉，/work/out/report.md 要重寫一份。"


def _mod(name: str):
    return importlib.import_module(f".{name}", __package__)


def isolated(env: dict) -> dict:
    return {**env, **ISOLATION_ENV}


def claude_argv(session_id: str, *, resume: bool = False, prompt: str) -> list:
    return ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--resume" if resume else "--session-id", session_id,
            "--setting-sources", "user", "--strict-mcp-config", "--disable-slash-commands",
            "--tools", TOOLSET, "--allowedTools", TOOLSET, "--permission-mode", "dontAsk",
            "--add-dir", "/work/out", "--append-system-prompt-file", "/in/system.md"]


# ── 主控在場（TCS §2.1）────────────────────────────────────────────────────────

def _window(deps: Deps, fake: bool) -> tuple[str | None, int, str]:
    """`(拒絕原因, 主控 pid, 建立時間記號)`。只認互動視窗（`entrypoint` 不是 `sdk-cli`）。"""
    if deps.env.get("AUTOSDD_UNATTENDED"):
        return "unattended", 0, ""
    sid = deps.env.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return "no_session", 0, ""
    folder = deps.env.get("AUTOSDD_EXTERNAL_FAKE_SESSIONS")
    rows = (claude_session_registry.registry_rows(Path(folder))
            if fake and folder else deps.registry())      # 真供應商一律不理會替換目錄
    for row in rows:
        pid = row.get("pid")
        if row.get("sessionId") != sid or row.get("entrypoint") == "sdk-cli" \
                or not isinstance(pid, int):
            continue
        token = deps.token(pid)
        if token and deps.alive(pid, token):
            return None, pid, token
    return "no_main_window", 0, ""


def main_agent_refusal(deps: Deps, *, fake: bool = False,
                       window: list | None = None) -> str | None:
    """window 給了就在放行時填成 [主控 pid, 建立時間記號]。"""
    why, pid, token = _window(deps, fake)
    if window is not None and not why:
        window[:] = [pid, token]
    return why


# ── 起跑 ───────────────────────────────────────────────────────────────────────

def _new_id(deps: Deps) -> str:
    return time.strftime("%Y%m%dT%H%M%S", time.localtime(deps.now())) + "-" + secrets.token_hex(2)


def _start(deps: Deps, run_id: str) -> int | None:
    """起容器前的副作用隔離首判（`sandbox_scope.SITES`）；非 None＝拒絕。"""
    return sched_isolation.tick_gate(deps.repo, "lib.externalagent.runner._start", run_id,
                                     sched_isolation.jsonl_trace(), exe="docker")


def _readmit(deps: Deps, cfg: Config, rec: Record) -> Decision:
    """鎖內放行複查：兩個行程同時 `decide` 過關時，只有先寫紀錄的那個起得來。"""
    st = _mod("providers").settings(deps)
    got = _mod("budget").decide(deps, cfg, st, rec.size, rec.task_type,
                                override=f"{rec.provider}:{rec.model}", exam=rec.exam)
    if got.verdict != "ok":
        raise Refused(got.reason, "放行複查沒過")
    rec.units_cap = got.units_cap
    if got.quota:
        rec.pct_before, rec.window_end = 100 - got.quota.left_5h, got.quota.reset_5h
    return got


def run_task(deps: Deps, cfg: Config, decision: Decision, task: Task, *, base: str,
             repo: Path | None = None, hidden: dict | None = None, apply: bool = True) -> Record:
    """`repo` 非 None＝考題 repo（`exam=True`、不套用）；`hidden` 只進驗證容器。"""
    prov = cfg.providers[decision.provider]
    window: list = []
    if why := main_agent_refusal(deps, fake=prov.fake, window=window):
        raise Refused(why)
    src = Path(repo or deps.repo)
    got = git(deps, src, "rev-parse", "--verify", f"{base}^{{commit}}")
    if got.returncode:
        raise Refused("bad_base")
    key = _mod("providers").read_key(deps, prov)
    rec = Record(id=_new_id(deps), created_at=deps.now(), provider=prov.name,
                 model=decision.model, task_type=task.task_type, size=task.size,
                 brief_path=str(task.path), base=got.stdout.decode().strip(), repo=str(src),
                 session_id=str(uuid.uuid4()), main_sid=deps.env.get("CLAUDE_CODE_SESSION_ID", ""),
                 exec_pid=os.getpid(), exec_token=deps.token(os.getpid()) or "",
                 fake=prov.fake, exam=repo is not None)
    with _mod("budget").admit_lock(deps):
        _readmit(deps, cfg, rec)
        records.save(deps, rec)
    return _execute(deps, cfg, rec, task, key, tuple(window), prompt=PROMPT, resume=False,
                    hidden=hidden, apply=apply)


def resume(deps: Deps, cfg: Config, run_id: str, *, note: str = "") -> Record:
    """只收暫停件，或覆驗沒過且還沒退改過的件。同一個 volume、同一個 session。"""
    rec = records.load(deps, run_id)
    if rec is None:
        raise Refused("no_run")
    bounce = rec.state == "done" and rec.accept == "fail" and rec.attempts == 1
    if rec.exam or not (rec.state == "paused" or bounce):
        raise Refused("not_resumable")
    prov = cfg.providers[rec.provider]
    window: list = []
    if why := main_agent_refusal(deps, fake=prov.fake, window=window):
        raise Refused(why)
    key = _mod("providers").read_key(deps, prov)
    task = _mod("checks").parse_task(Path(rec.brief_path))
    prompt = RESUME_PROMPT + (note or _failure_note(deps, rec))[-NOTE_MAX:]
    with _mod("budget").admit_lock(deps):
        _readmit(deps, cfg, rec)
        (deps.run_dir(run_id) / "halt").unlink(missing_ok=True)
        rec.state, rec.verdict, rec.reason, rec.finished_at = "running", "", "", 0.0
        rec.accept, rec.accept_reasons, rec.review = "na", [], {}
        rec.review_required, rec.solo = True, True
        rec.attempts += 1
        rec.exec_pid, rec.exec_token = os.getpid(), deps.token(os.getpid()) or ""
        rec.main_sid = deps.env.get("CLAUDE_CODE_SESSION_ID", "")
        records.save(deps, rec)
    return _execute(deps, cfg, rec, task, key, tuple(window), prompt=prompt, resume=True,
                    hidden=None, apply=True)


def _failure_note(deps: Deps, rec: Record) -> str:
    if rec.accept != "fail":
        return ""
    try:
        tail = (deps.run_dir(rec.id) / "checks.txt").read_text(encoding="utf-8")
    except OSError:
        tail = ""
    return f"上次覆驗沒過：{','.join(rec.accept_reasons)}\n{tail}"


def _execute(deps: Deps, cfg: Config, rec: Record, task: Task, key: str,
             window: tuple[int, str], *, prompt: str, resume: bool, hidden: dict | None,
             apply: bool) -> Record:
    began = deps.now()
    try:
        _run_segment(deps, cfg, rec, task, key, window, prompt=prompt, resume=resume,
                     hidden=hidden, apply=apply)
        _account(deps, cfg, rec, key, began)
        records.save(deps, rec)
        _review_gate(deps, rec)
        return records.load(deps, rec.id) or rec
    except BaseException as exc:
        container.remove(deps, rec.id)
        if not rec.finished_at:
            interrupted = isinstance(exc, KeyboardInterrupt)
            rec.state = "paused" if interrupted else "done"
            rec.verdict = ("stopped" if interrupted else
                           "refused" if isinstance(exc, Refused) else "error")
            rec.reason = getattr(exc, "reason", type(exc).__name__)
            rec.finished_at = deps.now()
            records.save(deps, rec)
        raise


def _run_segment(deps: Deps, cfg: Config, rec: Record, task: Task, key: str,
                 window: tuple[int, str], *, prompt: str, resume: bool, hidden: dict | None,
                 apply: bool) -> None:
    if _start(deps, rec.id) is not None:
        raise Refused("sandbox")
    prov = cfg.providers[rec.provider]
    size = cfg.sizes[rec.size]
    tag = container.ensure_image(deps)
    folder = deps.run_dir(rec.id)
    in_dir = folder / "in"
    if not (in_dir / "src").is_dir():
        container.snapshot(deps, Path(rec.repo), rec.base, in_dir / "src")
    job = {"base": rec.base, "claude_argv": claude_argv(rec.session_id, resume=resume,
                                                        prompt=prompt),
           "fake": prov.fake, "upstream": prov.base_url, "stale_sec": STALE_SEC,
           "max_sec": size.max_sec, "check_sec": CHECK_SEC, "checks": []}
    container.write_inputs(in_dir, task, SYSTEM, prov.fake)
    write_job(in_dir, job)
    open_modes(in_dir)
    host = Host(deps, rec, *window)
    with host.beating():
        _work_and_judge(deps, cfg, rec, task, host, tag, key, hidden=hidden, apply=apply)


def _work_and_judge(deps: Deps, cfg: Config, rec: Record, task: Task, host: Host, tag: str,
                    key: str, *, hidden: dict | None, apply: bool) -> None:
    folder = deps.run_dir(rec.id)
    in_dir = folder / "in"
    meter = Meter()
    stop, rc = _work(deps, cfg, rec, host, meter, tag, key, cfg.sizes[rec.size].max_sec)
    segment = meter.segment()
    rec.usage = add_usage(rec.usage, segment)
    rec.units = _mod("budget").units(rec.usage, cfg.weights)
    word, reason = judge(deps, rec, stop, rc, meter.result)
    patch, report = container.export(deps, tag, rec.id, in_dir)
    mask = key.encode()
    (folder / "changes.patch").write_bytes(patch.replace(mask, b"<KEY>"))
    if report is not None:
        (folder / "report.md").write_text(report.replace(key, "<KEY>"), encoding="utf-8")
    if word is None:
        reasons, halted = judge_patch(deps, cfg, rec, task, key, host, tag, patch, report, hidden)
        if halted:
            word, reason = halted
        else:
            if not reasons and apply and patch and not rec.exam:
                reasons = apply_patch(deps, rec, in_dir, patch)
            rec.accept, rec.accept_reasons = ("fail" if reasons else "pass"), reasons
            word, reason = rec.accept, ",".join(reasons)
    rec.verdict, rec.reason = word, reason
    rec.state = "paused" if word in records.RESUMABLE else "done"


def _work(deps: Deps, cfg: Config, rec: Record, host: Host, meter: Meter, tag: str, key: str,
          max_sec: int) -> tuple[tuple[str, str] | None, int]:
    providers, budget = _mod("providers"), _mod("budget")
    prov = cfg.providers[rec.provider]
    env = isolated(providers.container_env(prov, rec.model))
    st = providers.settings(deps)
    folder = deps.run_dir(rec.id)
    argv = container.work_argv(tag, rec.id, folder / "in", sorted(env))
    asked = [deps.now()]

    def limit(elapsed: float, idle: float):
        if idle >= STALL_SEC:
            return "stalled", ""
        if elapsed > max_sec:
            return "timeout", ""
        if deps.now() - asked[0] >= QUOTA_SEC:
            asked[0] = deps.now()
            quota = _quota(deps, prov, key)
            if quota and quota.left_5h <= st.reserve_pct:    # 查不到沿用舊值，不停
                return "budget", "reserve"
        return None

    with (folder / "events.jsonl").open("a", encoding="utf-8", newline="\n") as events, \
            (folder / "stderr.txt").open("a", encoding="utf-8", newline="\n") as errors:
        def on_line(kind: str, raw: bytes):
            text = raw.decode("utf-8", "replace").rstrip("\r\n").replace(key, "<KEY>")
            (events if kind == "out" else errors).write(text + "\n")
            if kind != "out":
                return None
            try:
                obj = json.loads(text)
                meter.feed(obj)
            except (ValueError, TypeError, AttributeError):
                return None
            if rec.units_cap > 0 and budget.units(meter.total(), cfg.weights) >= rec.units_cap:
                return "budget", "item_cap"
            return None

        with container.relay(deps, tag, rec.id, folder / "in",
                             docker_env(deps, {container.KEY_ENV: key}), prov.fake,
                             folder / "relay.txt"):
            proc = spawn(deps, argv, docker_env(deps, env))
            stop = supervise(deps, host, proc, on_line, limit)
    return stop, proc.poll()


def _quota(deps: Deps, prov, key: str):
    try:
        return _mod("providers").read_plan_left(deps, prov, key)
    except Exception:  # noqa: BLE001 — 查額度失敗不是這件的失敗
        return None


# ── 收尾 ───────────────────────────────────────────────────────────────────────

def _account(deps: Deps, cfg: Config, rec: Record, key: str, began: float) -> None:
    rec.finished_at = deps.now()
    quota = _quota(deps, cfg.providers[rec.provider], key)
    rec.pct_after = 100 - quota.left_5h if quota else -1.0
    if not quota or quota.reset_5h != rec.window_end:
        rec.window_end = 0.0
    others = [o for o in records.all_records(deps) if o.id != rec.id]
    if any(o.created_at < rec.finished_at and (o.state == "running" or o.finished_at > began)
           for o in others):
        rec.solo = False


def _review_gate(deps: Deps, rec: Record) -> None:
    """分級：免複審件（L1 抽樣沒抽到）直接記複審並印兩行尾行。"""
    if rec.exam or rec.accept != "pass":
        return
    ledger = _mod("ledger")
    rec.review_required = ledger.review_required(records.all_records(deps), rec.provider,
                                                 rec.model, rec.task_type)
    records.save(deps, rec)
    if rec.review_required or not rec.worktree:
        return
    try:
        for line in ledger.apply_review(deps, rec.id, True, "auto-L1", 0, 0, 0, "auto-L1"):
            deps.emit(line)
    except Refused:
        rec.review_required = True
        records.save(deps, rec)


# ── 停與清 ─────────────────────────────────────────────────────────────────────

def _pause(deps: Deps, rec: Record, word: str, reason: str) -> None:
    rec.state, rec.verdict, rec.reason, rec.finished_at = "paused", word, reason, deps.now()
    records.save(deps, rec)


def stop(deps: Deps, run_id: str | None) -> int:
    """寫 `halt` 並移除容器；`run_id=None`＝全部：`home/halt` 記停止時刻，佇列、考試與正要
    起跑的件都看它（`records.halted`）。回停了幾件。"""
    if run_id is not None and records.load(deps, run_id) is None:
        raise Refused("no_run")
    if run_id is None:
        deps.home.mkdir(parents=True, exist_ok=True)
        records.write_json(deps.home / "halt", deps.now())  # 原子寫入：讀到寫一半的時刻會漏停
    targets = [r for r in records.all_records(deps)
               if r.state == "running" and run_id in (None, r.id)]
    for rec in targets:
        (deps.run_dir(rec.id) / "halt").write_text("stop", encoding="utf-8")
        container.remove(deps, rec.id)
        if not deps.alive(rec.exec_pid, rec.exec_token):
            _pause(deps, rec, "stopped", "")
    return len(targets)


def sweep(deps: Deps) -> list[str]:
    """紀錄說在跑而執行器已死的件：移除容器、改暫停。"""
    gone = [r for r in records.all_records(deps)
            if r.state == "running" and not deps.alive(r.exec_pid, r.exec_token)]
    for rec in gone:
        container.remove(deps, rec.id)
        _pause(deps, rec, "main_gone", "executor_gone")
    return [r.id for r in gone]
