"""GitHub API 額度：數呼叫、快取、保留看板寫入、估這一趟最少要多少（APD §21.12 二；§9.13）。

WHY：`GITHUB_TOKEN` 每小時 1000 次，首次匯入時取證、開 Issue、重跑與接力共用；舊版取完證才發現寫不
回去，整趟白做、守護自己變紅。界線：
- 開趟先問剩餘額度（`rate_limit` 本身不耗額度），不夠「固定開銷＋寫入預留」就整趟不做。
- 取證之外的寫入照做，但最後 `SAVE_RESERVE` 次只給看板寫入（git data API）與固定 Issue。
- 被額度擋下的呼叫不是「GitHub 拒絕」：不記次數、不讓守護變紅（`throttled`）。
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from .ghio import Runner
from .model import ReadError

#: 看板寫入與固定 Issue 永遠保留的次數。
SAVE_RESERVE = 20
#: 看板讀取＋清單對帳（逐結論計數＋總數）＋main 最新提交那一行（1 次）的固定次數，清單頁另計。
BASE_OVERHEAD = 17
#: 缺陷群標籤（每趟至多一次）＋每張 Issue＋每支重跑的估計次數。
LABEL_CALLS, ISSUE_CALLS, RERUN_CALLS = 4, 2, 3
#: 本機保留額度時回的錯誤原文（`throttled` 認得）。
_HELD = "API rate limit：本趟保留額度給看板寫入"
#: 內容不會變的查詢（同提交的 compare、某 attempt 的 job 與 log、某提交的檔案）跨筆快取。
_CACHEABLE = ("/compare/", "/attempts/", "/actions/jobs/", "/contents/")


def throttled(text: object) -> bool:
    """GitHub（主要或次級）速率限制，或本機保留額度。"""
    return "rate limit" in str(text).lower()


class Meter:
    """數 gh 呼叫、快取不變的查詢；`limit` 有值且用完 ⇒ `ReadError`（取證階段）。"""

    def __init__(self, run: Runner, clock: Callable[[], float] = time.monotonic) -> None:
        self._run, self._lock, self._cache = run, threading.Lock(), {}
        self.calls, self.limit, self.exhausted = 0, None, False
        self.aside = 0                     # 不扣取證預算的呼叫（清單消失項的逐支查）
        self.clock, self.deadline = clock, None
        self.start: int | None = None      # 開趟時的剩餘額度（讀不到＝None，不做保留）
        self.reset: datetime | None = None
        self.hit = False                   # 這一趟有呼叫被額度擋下
        self.labelled = False              # 缺陷群標籤本趟已建
        self.hold = ""                     # 非空＝清單不可信到連看板都不該更新
        self.unseen: set[int] = set()      # 清單沒有、這趟還沒查到的看板項（可能已刪）：不排重跑

    def remaining(self) -> int | None:
        """問 `rate_limit`；讀不到回 None。順手記下重置時刻。"""
        try:
            rc, out, _err = self(["gh", "api", "rate_limit"])
            core = json.loads(out)["resources"]["core"] if rc == 0 else None
            left = int(core["remaining"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return None
        if stamp := core.get("reset"):
            self.reset = datetime.fromtimestamp(int(stamp), UTC)
        return left

    def __call__(self, argv: list[str]) -> tuple[int, str, str]:
        key = tuple(argv)
        keep = argv[:2] == ["gh", "api"] and len(argv) == 3 and any(
            m in argv[2] for m in _CACHEABLE)
        with self._lock:
            if keep and key in self._cache:
                return self._cache[key]
            if (self.limit is not None and self.calls >= self.limit) or (
                    self.deadline is not None and self.clock() >= self.deadline):
                self.exhausted = True
                raise ReadError("API 呼叫預算用完")
            if (self.start is not None and self.start - self.calls <= SAVE_RESERVE
                    and argv[:2] != ["gh", "issue"] and not any("/git/" in a for a in argv)
                    and argv[-1] != "rate_limit"):
                self.hit = True
                return 1, "", _HELD
            self.calls += 1
        got = self._run(argv)
        if got[0] != 0 and throttled(got[2] or got[1]):
            self.hit = True
        if keep and got[0] == 0:
            self._cache[key] = got
        return got


def write_reserve(*, groups: int, reruns: int) -> int:
    """寫入預留（依待辦量）：看板寫入＋標籤＋開 Issue＋重跑。"""
    return (SAVE_RESERVE + LABEL_CALLS + ISSUE_CALLS * min(groups, 20)
            + RERUN_CALLS * min(reruns, 14))


def wait_for_reset(meter: Meter, now: datetime, fallback: int) -> int:
    """睡到額度重置（加 30 秒餘裕）；沒讀到重置時刻用 `fallback`。"""
    if meter.reset is None:
        return fallback
    return max(60, min(3700, int((meter.reset - now).total_seconds()) + 30))
