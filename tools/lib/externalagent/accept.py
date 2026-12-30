"""覆驗與套用（TCS §6；H7）：靜態覆驗 → 無網路容器重跑 `verify` → 套到新的 linked worktree。"""
from __future__ import annotations

import importlib
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from . import container
from .records import Config, Deps, Record, Task
from .supervise import Host, spawn, supervise

STALE_SEC, CHECK_SEC = 20, 600
PATCH_MAX = 5 * 1024 * 1024


def _mod(name: str):
    return importlib.import_module(f".{name}", __package__)


def git(deps: Deps, repo: Path, *args: str) -> subprocess.CompletedProcess:
    return deps.run(["git", "-C", str(repo), *args], capture_output=True,
                    stdin=subprocess.DEVNULL, timeout=600)


def docker_env(deps: Deps, container_env: dict) -> dict:
    """docker CLI 子行程的環境：值走這裡、不進 argv。

    `HOME` 會被容器值蓋掉，POSIX 上 docker CLI 靠它找 context，所以先把設定目錄釘住。
    """
    env = dict(deps.env)
    env.setdefault("DOCKER_CONFIG", str(Path.home() / ".docker"))
    env.update(container_env)
    return env


def write_job(in_dir: Path, job: dict) -> None:
    (in_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")


def open_modes(root: Path) -> None:
    """POSIX：容器裡是 uid 1000，`in/` 要讀得到。"""
    if os.name == "nt":
        return
    for path in (root, *root.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)


# ── 覆驗與套用（TCS §6；H7）────────────────────────────────────────────────────

def changed_py(deps: Deps, patch_file: Path, patch: bytes) -> tuple[bool, list[str]]:
    """`(有沒有改到 .py, 還存在的 .py)`。名字取自 `git apply --numstat -z`，刪檔由段頭認。"""
    got = deps.run(["git", "apply", "--numstat", "-z", str(patch_file)], capture_output=True,
                   stdin=subprocess.DEVNULL, timeout=60, cwd=str(patch_file.parent))
    names = [row.split(b"\t", 2)[-1].decode("utf-8", "replace")
             for row in got.stdout.split(b"\0") if row.count(b"\t") >= 2]
    sections = re.split(rb"(?m)^diff --git ", patch)[1:]
    gone = [b"\ndeleted file mode " in s.split(b"\n@@", 1)[0] for s in sections]
    py = [(n, i < len(gone) and gone[i]) for i, n in enumerate(names) if n.endswith(".py")]
    return bool(py), [n for n, deleted in py if not deleted]


def _commands(deps: Deps, cfg: Config, rec: Record, task: Task, patch_file: Path,
              patch: bytes) -> list[str]:
    """任務書的 `verify`，加上本 repo 改到 `.py` 時的固定檢查。"""
    commands = list(task.verify)
    if rec.exam or not patch or not (deps.repo / "tools" / "external_agent.py").is_file():
        return commands
    touched, py = changed_py(deps, patch_file, patch)
    if touched:
        commands += [c.replace("{py}", shlex.join(py)) for c in cfg.checks
                     if py or "{py}" not in c]
    return commands


def judge_patch(deps: Deps, cfg: Config, rec: Record, task: Task, key: str, host: Host, tag: str,
            patch: bytes, report: str | None,
            hidden: dict | None) -> tuple[list[str], tuple[str, str] | None]:
    """`(沒過的原因碼, 主機端中止)`。靜態有任一原因就不跑容器。"""
    if len(patch) > PATCH_MAX:
        return ["patch_too_big"], None
    checks = _mod("checks")
    reasons = list(checks.static_check(deps, cfg, task, Path(rec.repo), rec.base, patch, report,
                                       key))
    if reasons:
        return reasons, None
    folder = deps.run_dir(rec.id)
    in_dir = folder / "in"
    (in_dir / "changes.patch").write_bytes(patch)
    for rel, content in (hidden or {}).items():
        target = in_dir / "hidden" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode() if isinstance(content, str) else content)
    commands = _commands(deps, cfg, rec, task, in_dir / "changes.patch", patch)
    write_job(in_dir, {"base": rec.base, "stale_sec": STALE_SEC, "check_sec": CHECK_SEC,
                        "checks": commands})
    open_modes(in_dir)
    log = folder / "checks.txt"
    log.write_text("", encoding="utf-8")
    for i, command in enumerate(commands):
        with log.open("a", encoding="utf-8", newline="\n") as out:
            out.write(f"$ {command}\n")

            def on_line(kind: str, raw: bytes, out=out):
                out.write(raw.decode("utf-8", "replace").rstrip("\r\n").replace(key, "<KEY>")
                          + "\n")

            proc = spawn(deps, container.check_argv(tag, rec.id, i, in_dir),
                          docker_env(deps, {}), merge_err=True)
            stop = supervise(
                deps, host, proc, on_line,
                lambda elapsed, idle: ("timeout", "") if elapsed > CHECK_SEC + 60 else None)
            if stop:
                return [], stop
        rc = proc.poll()
        if rc == 97:
            return ["apply_failed"], None
        if rc == 75:
            return [], ("main_gone", "")
        if rc:
            if i >= len(task.verify):
                return ["checks_failed"], None
            return (["verify_failed", "false_claim"] if checks.claim(report) == "pass"
                    else ["verify_failed"]), None
    return [], None


def apply_patch(deps: Deps, rec: Record, in_dir: Path, patch: bytes) -> list[str]:
    """套到新的 linked worktree（分支 `ea/<id>`）；不提交、不在主機跑該樹任何程式。"""
    target = deps.worktree_root / f"ea-{rec.id}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if git(deps, Path(rec.repo), "worktree", "add", "-q", str(target), "-b", f"ea/{rec.id}",
            rec.base).returncode:
        return ["apply_failed"]
    rec.branch, rec.worktree = f"ea/{rec.id}", str(target)
    patch_file = in_dir / "changes.patch"
    patch_file.write_bytes(patch)
    if git(deps, target, "apply", "--binary", "--index", str(patch_file.resolve())).returncode:
        return ["apply_failed"]
    return []
