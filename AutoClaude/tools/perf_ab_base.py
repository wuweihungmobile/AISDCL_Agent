#!/usr/bin/env python
"""同機 A/B 效能閘的「基準提交」選擇（ADR-SD08-003 §2.8 / OI-20261224-011）。

規則：PR＝與目標分支的 merge-base；非 main 分支＝與 origin/main 的 merge-base；
main 的 push／排程／手動＝前一個「本閘 job 成功」的 main 提交（紅的提交不會變成基準，
退化不會因為下一次推送而被吸收）。任何一步取不到一律 raise BaseUnavailable——
呼叫端必須判紅，不得當成通過。
"""
from __future__ import annotations

import json
import subprocess
import tomllib
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

WORKFLOW_FILE = "autoclaude-ci.yml"
JOB_NAME_PREFIX = "Perf Baseline"
#: 刻意接受的效能變化（例如新功能本來就比較慢）登記處；進版控、要寫理由。
ACCEPT_FILE = "AutoClaude/.perf_accept.toml"
#: 接線初期舊的 push run 上本 job 是 skipped，要翻得過一週的推送量才找得到週排程那筆。
MAX_JOB_QUERIES = 100


class BaseUnavailable(RuntimeError):
    """無法決定基準提交。"""


class NoPassedRun(BaseUnavailable):
    """查得到執行紀錄，但其中沒有可當基準的（API 失敗不屬此類）。"""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if check and proc.returncode != 0:
        raise BaseUnavailable(f"git {' '.join(args)} rc={proc.returncode}: {proc.stderr.strip()}")
    return proc


def commit_sha(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    return git(repo, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def github_fetch(env: Mapping[str, str]) -> Callable[[str], dict]:
    def fetch(path: str) -> dict:
        request = urllib.request.Request(
            f"{env.get('GITHUB_API_URL', 'https://api.github.com')}{path}",
            headers={
                "Authorization": f"Bearer {env.get('GITHUB_TOKEN', '')}",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.load(response)

    return fetch


def last_passed_main(
    repo: Path, head: str, env: Mapping[str, str], fetch: Callable[[str], dict]
) -> str:
    slug = env.get("GITHUB_REPOSITORY", "")
    queried = 0
    try:
        runs = fetch(
            f"/repos/{slug}/actions/workflows/{WORKFLOW_FILE}/runs"
            "?branch=main&status=completed&per_page=100"
        )["workflow_runs"]
        for run in runs:
            sha = run["head_sha"]
            if sha == head or not is_ancestor(repo, sha, head):
                continue
            if queried >= MAX_JOB_QUERIES:
                break
            queried += 1
            jobs = fetch(f"/repos/{slug}/actions/runs/{run['id']}/jobs?per_page=50")["jobs"]
            if any(
                j["name"].startswith(JOB_NAME_PREFIX) and j["conclusion"] == "success"
                for j in jobs
            ):
                return sha
    except (OSError, KeyError, ValueError) as exc:
        raise BaseUnavailable(f"GitHub API 查詢失敗：{type(exc).__name__}: {exc}") from exc
    raise NoPassedRun(
        f"近期 main 執行中找不到「{JOB_NAME_PREFIX}」成功且為 HEAD 祖先的提交（查了 {queried} 筆）"
    )


def apply_accept_file(repo: Path, base: str, head: str) -> tuple[str, str]:
    """HEAD 版本的接受登記中，若有位於 base 之後、HEAD 之前的提交，改以它為基準。`base` 空字串
    ＝找不到基準：任何 HEAD 祖先的登記都可用（連紅太久時版控內唯一的解套）。"""
    shown = git(repo, "show", f"{head}:{ACCEPT_FILE}", check=False)
    if shown.returncode != 0:
        return base, ""
    try:
        entries = tomllib.loads(shown.stdout).get("accept", [])
    except tomllib.TOMLDecodeError as exc:
        raise BaseUnavailable(f"{ACCEPT_FILE} 解析失敗：{exc}") from exc
    note = ""
    for entry in entries:
        sha, reason = str(entry.get("sha", "")), str(entry.get("reason", "")).strip()
        if not sha or not reason:
            raise BaseUnavailable(f"{ACCEPT_FILE} 每筆必須有 sha 與 reason：{entry}")
        found = git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", check=False)
        if found.returncode != 0:
            continue
        accepted = found.stdout.strip()
        if accepted != base and (not base or is_ancestor(repo, base, accepted)) and is_ancestor(
            repo, accepted, head
        ):
            base, note = accepted, f"；依 {ACCEPT_FILE} 接受至 {accepted[:10]}（{reason}）"
    return base, note


def resolve_base(
    repo: Path,
    head: str,
    *,
    explicit: str | None,
    env: Mapping[str, str],
    fetch: Callable[[str], dict] | None = None,
) -> tuple[str, str]:
    """回傳 (基準 sha, 選法說明)。"""
    head_sha = commit_sha(repo, head)
    missing: NoPassedRun | None = None
    if explicit:
        base, how = commit_sha(repo, explicit), "--base 指定"
    elif env.get("GITHUB_EVENT_NAME") == "pull_request":
        try:
            event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            target = event["pull_request"]["base"]["sha"]
        except (OSError, KeyError, ValueError) as exc:
            raise BaseUnavailable(f"讀不到 PR 事件的 base.sha：{exc}") from exc
        base = git(repo, "merge-base", target, head_sha).stdout.strip()
        how = "PR merge-base"
    else:
        base = git(repo, "merge-base", "origin/main", head_sha).stdout.strip()
        how = "與 origin/main 的 merge-base"
        if env.get("GITHUB_REF") == "refs/heads/main" or base == head_sha:
            if not env.get("GITHUB_REPOSITORY"):
                raise BaseUnavailable("HEAD 已在 main 上且非 CI 環境；請用 --base 指定基準")
            how = "前一個本閘通過的 main 提交"
            try:
                base = last_passed_main(repo, head_sha, env, fetch or github_fetch(env))
            except NoPassedRun as exc:
                base, how, missing = "", "找不到前一個通過的提交", exc
    base, note = apply_accept_file(repo, base, head_sha)
    if not base:
        raise missing or BaseUnavailable("沒有基準提交")
    if base == head_sha:
        raise BaseUnavailable(f"基準與 HEAD 是同一提交（{head_sha[:10]}），比較沒有意義")
    return base, how + note
