"""「這支紅已被綠證明修好」的唯一判準（REQ-AP-CI-33；APD §21.15）。本機與雲端共用。

WHY：只比 workflow 名時，push 綠會把 nightly（schedule）紅當成已修——push 根本沒跑 nightly job。
判準：容量紅（`capacity.judge_run`）沒有缺陷，任何事件的綠都算；其餘的紅只認**同事件類別**
（push｜schedule／workflow_dispatch）的綠，且紅掉的 job 名在那支綠 run 內為 success（改名、移除、
skipped、讀不到 ⇒ 未證明）。祖先關係與先後由呼叫端判。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from . import capacity
from .ghio import Runner, fetch_jobs, parse_ts, run_key

_NOT_RED = frozenset({"success", "skipped", "neutral"})


def same_class(red: dict, other: dict) -> bool:
    return ((red.get("event") or "push") == "push") == ((other.get("event") or "push") == "push")


class Prover:
    """每趟一個實例：job 清單與容量判定各只讀一次。"""

    def __init__(self, run: Runner) -> None:
        self.run = run
        self._jobs: dict[tuple[int, int], list[dict] | None] = {}
        self._capacity: dict[tuple[int, int], bool] = {}

    def _fetch(self, r: dict) -> list[dict] | None:
        key = run_key(r)
        if key not in self._jobs:
            self._jobs[key] = fetch_jobs(r, self.run)
        return self._jobs[key]

    def _is_capacity(self, red: dict) -> bool:
        key = run_key(red)
        if key not in self._capacity:
            jobs = self._fetch(red)
            self._capacity[key] = jobs is not None and capacity.judge_run(
                red, self.run, jobs=jobs) is not None
        return self._capacity[key]

    def covers(self, red: dict, other: dict) -> bool:
        """`other` 是否夠格代表 `red`（接手中或轉綠）：同事件類別，或紅是容量紅。"""
        return same_class(red, other) or self._is_capacity(red)

    def proves(self, red: dict, green: dict) -> bool:
        if self._is_capacity(red):
            return True
        if not same_class(red, green):
            return False
        jobs = self._fetch(red)
        if jobs is None:
            return False
        bad = {str(j.get("name")) for j in jobs if j.get("conclusion") not in _NOT_RED}
        if not bad:
            return True
        good = {str(j.get("name")) for j in self._fetch(green) or []
                if j.get("conclusion") == "success"}
        return bad <= good

    def healed(self, red: dict, runs: Iterable[dict],
               is_ancestor: Callable[[str, str], bool]) -> bool:
        """`runs` 內有較晚、同 workflow、同 SHA 或後代、且通過 `proves` 的 success。"""
        t0, sha = parse_ts(red.get("createdAt")), str(red.get("headSha"))
        for g in runs:
            made = parse_ts(g.get("createdAt"))
            if (g.get("workflowName") != red.get("workflowName") or g.get("conclusion") != "success"
                    or t0 is None or made is None or made <= t0):
                continue
            if (g.get("headSha") == sha or is_ancestor(sha, str(g.get("headSha")))) \
                    and self.proves(red, g):
                return True
        return False
