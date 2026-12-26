#!/usr/bin/env python
"""同機 A/B 效能閘的「基準提交」選擇（ADR-SD08-003 §2.8 / OI-20261224-011）。

規則：PR＝與目標分支的 merge-base；非 main 分支＝與 origin/main 的 merge-base；
main 的 push／排程／手動＝前一個「本閘 job 成功」的 main 提交（紅的提交不會變成基準，
退化不會因為下一次推送而被吸收）。任何一步取不到一律 raise BaseUnavailable——
呼叫端必須判紅，不得當成通過。本機夜間（`--local-state`）另走 `resolve_local_base`（§2.10）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import tomllib
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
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


#: 本機夜間沒有狀態檔可用時的退路（perf_baseline_lock 每晚追加；git_sha 是短 sha）。
LOCAL_HISTORY = "AutoClaude/.perf_history.jsonl"
#: 狀態檔換名撞到別人開著檔時的重試次數。
REPLACE_ATTEMPTS = 5


def _read_local_state(path: Path) -> tuple[str | None, list[str], str]:
    """回傳 (上次通過的提交, 未通過過的提交, 沒有可用提交時的原因)。檔案在卻讀不懂就 raise：紅過的
    提交清單也在裡面，當成「沒有狀態檔」走歷史紀錄的退路，會撿到紅過的提交當基準。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        commit, red = data["commit"], data.get("red", [])
        if not isinstance(red, list) or not all(isinstance(s, str) for s in red):
            raise ValueError("red 必須是提交字串清單")
        if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", str(commit)):
            raise ValueError(f"commit 不是完整 sha：{commit!r}")
    except FileNotFoundError:
        return None, [], f"狀態檔 {path.name} 不存在"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BaseUnavailable(
            f"狀態檔 {path} 壞掉（{type(exc).__name__}: {exc}），不知道哪些提交紅過；"
            '請把它改寫成 {"commit": "<最近一次確認通過、且是 HEAD 祖先的 40 碼提交>", "red": []}；'
            "不要直接刪掉、也不要填錯提交：兩者都會改用歷史紀錄，可能撿到紅過的提交") from exc
    return commit, red, "" if commit else "狀態檔尚無通過紀錄"


def _commit_or_none(repo: Path, ref: str) -> str | None:
    found = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    return found.stdout.strip() if found.returncode == 0 else None


def _history_base(repo: Path, head: str, red: list[str]) -> tuple[str | None, bool]:
    """歷史紀錄裡最近一筆「不是 HEAD、是 HEAD 祖先、沒紅過」者；第二值＝有紅過的被跳過。"""
    try:
        lines = (repo / LOCAL_HISTORY).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None, False
    skipped = False
    for line in reversed(lines):
        try:
            ref = str(json.loads(line)["git_sha"])
        except (ValueError, KeyError, TypeError):
            continue
        sha = _commit_or_none(repo, ref) if re.fullmatch(r"[0-9a-f]{7,40}", ref) else None
        if not sha or sha == head or not is_ancestor(repo, sha, head):
            continue
        if sha in red:
            skipped = True
            continue
        return sha, skipped
    return None, skipped


def resolve_local_base(repo: Path, head: str, state: Path) -> tuple[str | None, str]:
    """本機夜間的基準（ADR-SD08-003 §2.10）。基準 None＝第一次，沒有東西可比。

    與 `resolve_base` 不同：基準＝HEAD（上次通過後沒有新提交）是合法的。
    """
    commit, red, why = _read_local_state(state)
    base, how = "", "上一次本機對打通過的提交"
    if commit:
        if _commit_or_none(repo, commit) is None:
            why = f"狀態檔記的 {commit[:10]} 在本 repo 找不到"
        elif not is_ancestor(repo, commit, head):
            why = f"狀態檔記的 {commit[:10]} 不是 HEAD 的祖先"
        else:
            base = commit
    skipped_red = False
    if not base:
        found, skipped_red = _history_base(repo, head, red)
        base = found or ""
        how = f"{why}，改取 .perf_history.jsonl 最近的祖先提交"
    base, note = apply_accept_file(repo, base, head)
    if base:
        return base, how + note
    if skipped_red:
        raise NoPassedRun(f"{why}，歷史紀錄裡的祖先提交都沒通過過；請依 {ACCEPT_FILE} 登記")
    return None, f"{why}，歷史紀錄也沒有可用的祖先提交"


def record_local_result(state: Path, head: str, *, passed: bool, report: Path) -> None:
    """只有通過才把基準推到 HEAD；沒通過只記下這個提交，之後不得從歷史紀錄撿回來當基準。"""
    try:
        commit, red, _ = _read_local_state(state)
    except BaseUnavailable:
        return  # 壞檔原樣留著：覆寫會把它變成「沒有紅過」，之後每晚照紅到有人處理
    if passed:
        commit, red = head, []
    elif head not in red:
        red = [*red, head]
    payload = {"commit": commit, "red": red, "report": str(report),
               "recorded_at": datetime.now(UTC).isoformat(timespec="seconds")}
    scratch = state.with_name(f"{state.name}.tmp")
    scratch.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8", newline="\n")
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(scratch, state)
            return
        except PermissionError:  # Windows：防毒／索引器正開著舊檔
            if attempt == REPLACE_ATTEMPTS:
                raise  # 記不下來就讓閘紅掉，不得靜默沿用舊基準
            time.sleep(0.5)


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
