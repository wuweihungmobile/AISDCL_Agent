"""`tools/external_agent.py` 的子指令（TCS §3）。唯一組裝 `Deps` 的地方。

末行固定 `EA_VERDICT=<字> k=v …`（`route --pace-line` 除外：只印一行、rc 恆 0）。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import claude_session_registry
import proc_identity

from . import budget, checks, compare, container, exam, ledger, providers, queue, records, runner
from .records import Deps, Record, Refused

TOOL_ROOT = Path(__file__).resolve().parents[3]
HTTP_TIMEOUT = 30


def _http(url: str, headers: dict, body: bytes | None) -> tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as got:
            return got.status, got.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (OSError, ValueError) as exc:
        return 0, type(exc).__name__


def main_root(start: Path) -> Path | None:
    """`start` 所在 repo 的主樹根（linked worktree 也回主樹）。"""
    try:
        got = records._run(["git", "-C", str(start), "rev-parse", "--path-format=absolute",
                            "--git-common-dir"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if got.returncode:
        return None
    return Path(got.stdout.decode("utf-8", "replace").strip()).parent


def worktree_root() -> Path:
    if os.name != "nt":
        return Path("/tmp/worktrees")
    base = Path("D:/tmp")  # platform-ok: 已先排除非 nt 平台
    return (base if base.is_dir() else Path(tempfile.gettempdir())) / "worktrees"


def build_deps(env: dict | None = None) -> Deps:
    env = dict(os.environ) if env is None else env
    home = env.get("AUTOSDD_EXTERNAL_HOME") or Path.home() / ".autosdd" / "external_agent"
    return Deps(home=Path(home), repo=main_root(Path.cwd()) or TOOL_ROOT, env=env, http=_http,
                alive=proc_identity.same_process, token=proc_identity.start_token,
                registry=claude_session_registry.registry_rows, worktree_root=worktree_root(),
                emit=lambda text: print(text, flush=True), started=time.time())


def _config(deps: Deps):
    custom = deps.env.get("AUTOSDD_EXTERNAL_PROVIDERS")
    return providers.load_config(Path(custom) if custom else None)


# ── 子指令 ─────────────────────────────────────────────────────────────────────

def _cmd_run(deps: Deps, args) -> int:
    cfg = _config(deps)
    runner.sweep(deps)
    if args.resume:
        return _finish(deps, runner.resume(deps, cfg, args.resume, note=args.note))
    task = checks.parse_task(Path(args.brief).resolve())
    prov = cfg.providers.get(args.route.partition(":")[0])   # auto／空白／查不到＝當真的
    why = runner.main_agent_refusal(deps, fake=bool(prov and prov.fake))
    if why:                                    # 先看主控在不在：挑模型會打端點
        raise Refused(why)
    decision = budget.decide(deps, cfg, providers.settings(deps), task.size, task.task_type,
                             override=args.route)
    for line in decision.lines:
        deps.emit(line)
    if decision.verdict != "ok":
        return records.verdict(deps, decision.verdict, reason=decision.reason,
                               model=decision.model or "-")
    return _finish(deps, runner.run_task(deps, cfg, decision, task, base=args.base))


def _finish(deps: Deps, rec: Record) -> int:
    folder = deps.run_dir(rec.id)
    for label, name in (("report", "report.md"), ("patch", "changes.patch")):
        if (folder / name).is_file():
            deps.emit(f"{label}: {folder / name}")
    review = "-"
    if rec.accept == "pass":
        review = "required" if rec.review_required else "auto"
    both = rec.pct_before >= 0 and rec.pct_after >= 0 and rec.window_end
    return records.verdict(
        deps, rec.verdict, run=rec.id, model=f"{rec.provider}:{rec.model}", accept=rec.accept,
        reason=rec.reason, review=review, **{"in": rec.usage.input},
        cache=rec.usage.cache_read + rec.usage.cache_write, out=rec.usage.output,
        units=rec.units, pct=f"{rec.pct_after - rec.pct_before:g}" if both else "-",
        sec=int(rec.finished_at - rec.created_at), branch=rec.branch, worktree=rec.worktree)


def _cmd_stop(deps: Deps, args) -> int:
    stopped = runner.stop(deps, None if args.all else args.run)
    if args.purge:
        for rec in records.all_records(deps):
            if args.all or rec.id == args.run:
                container.remove(deps, rec.id, volume=True)
    return records.verdict(deps, "ok", stopped=stopped)


def _queued(deps: Deps) -> int:
    return sum(line.split()[1:2] == ["queued"] for line in queue.listing(deps))


def _cmd_status(deps: Deps, args) -> int:
    runner.sweep(deps)
    rows = records.all_records(deps)
    for rec in rows:
        if rec.state in ("running", "paused"):
            deps.emit(f"{rec.id} {rec.state} {rec.provider}:{rec.model} units={rec.units} "
                      f"{rec.verdict}".rstrip())
    return records.verdict(deps, "ok", running=sum(r.state == "running" for r in rows),
                           paused=sum(r.state == "paused" for r in rows), queued=_queued(deps))


def _cmd_route(deps: Deps, args) -> int:
    if args.pace_line:
        try:
            cfg = _config(deps)
            deps.emit(ledger.pace_line(deps, cfg, providers.settings(deps)))
        except Exception:  # noqa: BLE001 — `--pace` 不得因為這一行而壞
            deps.emit("external: 量不到")
        return 0
    cfg = _config(deps)
    size, task_type = args.size, args.task_type
    if args.brief:
        task = checks.parse_task(Path(args.brief).resolve())
        size, task_type = task.size, task.task_type
    got = budget.decide(deps, cfg, providers.settings(deps), size, task_type)
    for line in got.lines:
        deps.emit(line)
    return records.verdict(deps, got.verdict, provider=got.provider, model=got.model,
                           left=f"{got.quota.left_5h:g}" if got.quota else "-",
                           reset=int(got.quota.reset_5h) if got.quota else "-",
                           reason=got.reason)


def _cmd_usage(deps: Deps, args) -> int:
    for line in ledger.usage_report(deps, _config(deps), args.days):
        deps.emit(line)
    since = deps.now() - args.days * 86400
    rows = [r for r in records.all_records(deps) if r.created_at >= since]
    return records.verdict(deps, "ok", runs=len(rows), units=sum(r.units for r in rows))


def _cmd_exam(deps: Deps, args) -> int:
    cfg = _config(deps)
    if args.models:
        if args.only:
            raise Refused("only_needs_model")
        names = [m.strip() for m in args.models.split(",") if m.strip()]
        word, pairs = compare.series(deps, cfg, runner, names, args.wait_reset)
    else:
        provider, _, model = args.model.partition(":")
        if provider not in cfg.providers:
            raise Refused("unknown_provider")
        word, pairs = exam.run_exam(deps, cfg, runner, provider, model or "auto",
                                    only=args.only, wait_reset=args.wait_reset)
    return records.verdict(deps, word, **pairs)


def _cmd_scoreboard(deps: Deps, args) -> int:
    lines = compare.table(deps)
    for line in lines:
        deps.emit(line)
    return records.verdict(deps, "ok", models=len(lines) - 1)

def _cmd_review(deps: Deps, args) -> int:
    if args.passed is None:
        for line in ledger.review_sheet(deps, args.run):
            deps.emit(line)
        return records.verdict(deps, "ok", run=args.run, result="-")
    if not args.by:
        raise Refused("by_required")
    for line in ledger.apply_review(deps, args.run, args.passed, args.by, args.p1, args.p2,
                                    args.claude_tokens, args.note):
        deps.emit(line)
    rec = records.load(deps, args.run)
    level = ledger.level(records.all_records(deps), rec.provider, rec.model, rec.task_type)
    return records.verdict(deps, "ok", run=rec.id, result=rec.review.get("verdict", "-"),
                           level=level)


def _cmd_queue(deps: Deps, args) -> int:
    if args.queue_cmd == "add":
        qid = queue.add(deps, Path(args.brief).resolve(), args.priority)
        return records.verdict(deps, "ok", qid=qid)
    if args.queue_cmd == "list":
        lines = queue.listing(deps)
        for line in lines:
            deps.emit(line)
        return records.verdict(deps, "ok", left=_queued(deps))
    word, pairs = queue.run(deps, _config(deps), runner, args.batch)
    return records.verdict(deps, word, **pairs)


def _cmd_gate(deps: Deps, args) -> int:
    if args.repo:
        deps.repo = Path(args.repo)
    problems = ledger.gate(deps, deps.repo, args.base, args.tip)
    for line in problems:
        deps.emit(line)
    return records.verdict(deps, "gate_blocked" if problems else "gate_pass",
                           problems=len(problems))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="external_agent.py", description="外部模型代理")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def command(name: str, func, help_text: str) -> argparse.ArgumentParser:
        node = sub.add_parser(name, help=help_text)
        node.set_defaults(func=func)
        return node

    run = command("run", _cmd_run, "跑一件（或接回暫停件）")
    what = run.add_mutually_exclusive_group(required=True)
    what.add_argument("--brief")
    what.add_argument("--resume", metavar="ID")
    run.add_argument("--route", default="", help="供應商:型號（覆蓋路由鍵）")
    run.add_argument("--base", default="HEAD")
    run.add_argument("--note", default="")
    stop = command("stop", _cmd_stop, "停一件或全部")
    which = stop.add_mutually_exclusive_group(required=True)
    which.add_argument("--run", metavar="ID")
    which.add_argument("--all", action="store_true")
    stop.add_argument("--purge", action="store_true", help="一併刪那幾件的 volume")
    command("status", _cmd_status, "在跑、暫停、排隊件數")
    route = command("route", _cmd_route, "這件該派給誰")
    route.add_argument("--brief")
    route.add_argument("--size", default="S", choices=("S", "M", "L"))
    route.add_argument("--task-type", default="code",
                       choices=("search", "docs", "tests", "code", "design"))
    route.add_argument("--pace-line", action="store_true")
    command("usage", _cmd_usage, "用量、成績單、窗帳").add_argument("--days", type=int, default=7)
    test = command("exam", _cmd_exam, "入學考")
    which_model = test.add_mutually_exclusive_group(required=True)
    which_model.add_argument("--model", help="供應商:型號")
    which_model.add_argument("--models", help="逗號分隔，依序考（模型比較）")
    test.add_argument("--wait-reset", action="store_true", help="額度不足就等下一窗接著考")
    test.add_argument("--only", default="")
    command("scoreboard", _cmd_scoreboard, "模型實測比較表")
    review = command("review", _cmd_review, "記複審結果、取尾行")
    review.add_argument("--run", required=True)
    result = review.add_mutually_exclusive_group()   # 都不帶＝印複審包
    result.add_argument("--pass", dest="passed", action="store_true", default=None)
    result.add_argument("--fail", dest="passed", action="store_false")
    review.add_argument("--by", default="")
    review.add_argument("--p1", type=int, default=0)
    review.add_argument("--p2", type=int, default=0)
    review.add_argument("--claude-tokens", type=int, default=None)
    review.add_argument("--note", default="")
    lane = command("queue", _cmd_queue, "佇列").add_subparsers(dest="queue_cmd", required=True)
    add = lane.add_parser("add")
    add.add_argument("--brief", required=True)
    add.add_argument("--priority", type=int, default=None)
    lane.add_parser("run").add_argument("--batch", type=int, default=0)
    lane.add_parser("list")
    gate = command("gate", _cmd_gate, "合入閘")
    gate.add_argument("--base", required=True)
    gate.add_argument("--tip", required=True)
    gate.add_argument("--repo")
    return parser


def main(argv: list | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    deps = build_deps()
    try:
        return args.func(deps, args)
    except Refused as exc:
        if exc.detail:
            deps.emit(exc.detail)
        return records.verdict(deps, "refused", reason=exc.reason)
    except KeyboardInterrupt:
        return records.verdict(deps, "stopped", reason="interrupted")
    except Exception as exc:  # noqa: BLE001 — 只印類名：訊息可能帶金鑰
        return records.verdict(deps, "error", reason=type(exc).__name__)
