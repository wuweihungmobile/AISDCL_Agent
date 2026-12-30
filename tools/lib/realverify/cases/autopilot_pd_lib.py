# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-PD* 共用載具（TCS-Autopilot §10.3／§10.6）：拋棄式 clone＋bare remote、收尾、三態判決。

載具沿用 `autopilot merge` 自己的（`carrier`）：完整 clone（不共用物件庫，容器掛得進去）、`.venv`
連結、白名單環境、機器本地檔帶入——pre-push 在合入時就是在這種 clone 裡預演的。
暫存根＝設定根下 `pd/<8 碼>/`（短名：全套在 clone 內再建多層沙盒，Windows 路徑上限）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from lib import link_safe_remove, temp_roots
from lib.autopilot import carrier

from ..driver import EnvMissing
from ..sandbox import REPO

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(argv: list[str], cwd: Path | None = None, env: dict | None = None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, env=env, capture_output=True, encoding="utf-8", errors="replace", creationflags=NOWIN, timeout=timeout, check=False)  # noqa: S603


def git(cwd: Path, *args: str, timeout: int = 600) -> str:
    r = run(["git", "-C", str(cwd), *args], timeout=timeout)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} rc={r.returncode} {r.stderr[-400:]}")
    return r.stdout.strip()


def docker_ready() -> None:
    """Docker 引擎（Linux 容器）不可用＝環境缺件。"""
    if shutil.which("docker") is None:
        raise EnvMissing("找不到 docker（需 Docker Desktop）")
    r = run(["docker", "info", "--format", "{{.OSType}}"], timeout=120)
    if r.returncode != 0 or r.stdout.strip() != "linux":
        raise EnvMissing(f"Docker 引擎未就緒或非 Linux 容器模式：rc={r.returncode} {r.stderr[-200:]}")


class Box:
    """一個拋棄式工作目錄；`close()` 先拆 `.venv` 連結本身再刪樹（不沿連結刪到主樹 venv）。"""

    def __init__(self) -> None:
        self.root = temp_roots.configured_tmp_root() / "pd" / uuid.uuid4().hex[:8]
        self.root.mkdir(parents=True)
        self.clones: list[Path] = []

    def clone(self, rev: str, name: str = "c", *, venv: bool = False) -> Path:
        """`REPO` 的完整 clone，HEAD＝`rev`。`venv`＝接上載具（要跑 pre-push 時）。"""
        main = carrier.main_root(REPO)
        dst = self.root / name
        git(self.root, "clone", "-q", "--no-checkout", str(main), str(dst))
        for k, v in (("user.name", "rv-pd"), ("user.email", "rv-pd@example.invalid")):
            git(dst, "config", k, v)
        git(dst, "checkout", "-q", "-B", "pd", rev)
        self.clones.append(dst)
        if venv:
            src = carrier.venv_source(main)
            if src is None:
                raise EnvMissing("主樹沒有 .venv 可連結")
            carrier.link_venv(dst, src)
            carrier.write_clone_mark(dst)
            problems = carrier.carry_local_state(main, dst)
            if problems:
                raise EnvMissing(f"機器本地檔帶不進 clone：{problems}")
        return dst

    def carrier_env(self, clone: Path) -> dict[str, str]:
        scratch = self.root / "s"
        scratch.mkdir(exist_ok=True)
        return carrier.carrier_env(clone, carrier.main_root(REPO), os.environ, env_override=False, scratch=scratch)

    def commit(self, clone: Path, message: str) -> str:
        git(clone, "add", "-A")
        git(clone, "commit", "-q", "-m", message)
        return git(clone, "rev-parse", "HEAD")

    def close(self) -> None:
        for c in self.clones:
            if c.exists() and not carrier.unlink_venv(c):
                return  # 驗不到是不是連結就不遞迴刪（寧可留垃圾）
        try:  # 不可用 ignore_errors=True：那會略過唯讀 `.git` 物件的 chmod 重試，整包刪不掉
            link_safe_remove.rmtree(self.root)
        except OSError as e:
            print(f"[rv-pd] 暫存沒刪乾淨：{self.root}（{e}）", file=sys.stderr)


def reverse_hunks(clone: Path, sha: str, paths: tuple[str, ...]) -> None:
    """在 clone 工作樹上反套 `sha` 對 `paths` 的變更（還原成修復前）。套不上＝環境缺件（歷史已漂移）。"""
    diff = run(["git", "-C", str(clone), "show", "--binary", sha, "--", *paths])
    if diff.returncode != 0 or "diff --git" not in diff.stdout:
        raise EnvMissing(f"本機沒有提交 {sha}（或它沒動 {paths}）")
    patch = clone.parent / f"{sha}.diff"
    patch.write_bytes(run_bytes(["git", "-C", str(clone), "show", "--binary", "--format=", sha, "--", *paths]))
    r = run(["git", "-C", str(clone), "apply", "-R", str(patch)])
    if r.returncode != 0:
        raise EnvMissing(f"{sha} 反套不上現行樹（案例要更新）：{r.stderr[-300:]}")


def run_bytes(argv: list[str]) -> bytes:
    """patch 要逐位元組（文字模式會改行尾，反套必失敗）。"""
    return subprocess.run(argv, capture_output=True, creationflags=NOWIN, timeout=300, check=True).stdout  # noqa: S603
