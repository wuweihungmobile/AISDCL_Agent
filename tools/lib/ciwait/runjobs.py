"""一支 run 的 job：哪幾支是同一組分片、跑在哪個平台、綠了沒、log 寫了什麼（`proof` 用）。"""

from __future__ import annotations

import re
from collections.abc import Iterable

from . import platforms
from .ghio import GhError, Runner, gh_read, log_lines

_REPO = "repos/{owner}/{repo}"
#: 紅掉的 job（含同組分片）與同一支 run 的其他 job，各至多讀幾支 log。
MAX_LOGS = 12
FINE = frozenset({"success", "skipped", "neutral"})
#: 跨 runner 分片在 job 名後面的片號；測試會換片，比對時看整組。
_SHARD = re.compile(r" \(\d+\)$")


def read_log(jobs: list[dict], run: Runner) -> list[str]:
    """幾支 job 的全 log 接起來；已過期的那支略過。"""
    out: list[str] = []
    for job in jobs[:MAX_LOGS]:
        try:
            out += log_lines(gh_read(
                ["gh", "api", f"{_REPO}/actions/jobs/{job.get('id')}/logs"], run, raw=True))
        except GhError as exc:
            if "HTTP 410" not in exc.err and "HTTP 404" not in exc.err:
                raise
    return out


def shard_family(name: str) -> str:
    """去掉片號的 job 名（`… (3)` → `…`）。"""
    return _SHARD.sub("", name)


def uncovered(needed: Iterable[str], jobs: list[dict]) -> list[str]:
    """`needed` 裡還沒有綠的 job 名。同組分片（GitHub 也會把長名截成一樣）要整組都綠才算。"""
    green: dict[str, bool] = {}
    for job in jobs:
        if job.get("conclusion") not in ("skipped", "neutral"):
            group = shard_family(str(job.get("name")))
            green[group] = green.get(group, True) and job.get("conclusion") == "success"
    return sorted(n for n in needed if not green.get(shard_family(n)))


def systems_of(jobs: list[dict], needed: Iterable[str]) -> set[str]:
    """`needed` 那幾支 job（同組分片一起算）跑在哪些平台。"""
    groups = {shard_family(n) for n in needed}
    return {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name"))) in groups}


def on(jobs: list[dict], systems: set[str]) -> list[dict]:
    """跑在 `systems` 的 job。兩邊任一看不出平台（缺 `labels`）就照舊全算；真 GitHub 一定有。"""
    if not systems or "" in systems:
        return list(jobs)
    return [j for j in jobs if platforms.system_of(j) in ("", *systems)]


def moved_system(needed: dict[str, str], red: list[dict], jobs: list[dict]) -> list[str]:
    """同名（或宣告改名）的 job 換了平台的那幾支。`needed`＝`{現在的名字: 紅的那次的名字}`。"""
    out = []
    for now, then in needed.items():
        was = {platforms.system_of(j) for j in red if shard_family(str(j.get("name")))
               == shard_family(then) and j.get("conclusion") not in FINE} - {""}
        got = {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name")))
               == shard_family(now) and j.get("conclusion") == "success"}
        if was and got and "" not in got and not was <= got:
            out.append(now)
    return sorted(out)


def same_system(then: str, now: str, red: list[dict], jobs: list[dict]) -> bool:
    """兩支 job 都認得出平台，而且紅的平台現在那支都有跑（缺 `labels` 不算認得出）。"""
    was = {platforms.system_of(j) for j in red if shard_family(str(j.get("name")))
           == shard_family(then) and j.get("conclusion") not in FINE}
    got = {platforms.system_of(j) for j in jobs if shard_family(str(j.get("name")))
           == shard_family(now) and j.get("conclusion") == "success"}
    return bool(was) and "" not in was | got and was <= got
