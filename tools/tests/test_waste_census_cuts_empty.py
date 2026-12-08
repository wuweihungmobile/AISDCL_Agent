"""waste_census 第 5 節（額度牆切斷）空母體回歸：OI-20261208-024。

受測模組 `tools/lib/wastecensus/sections_cuts.py::sec_cuts`。
WHY：被切斷的子代理「無一續跑」是真實合法的空（近 14 天常見），
`statistics.median` 對空序列拋 StatisticsError，整份預設報告 rc=1。
空樣本必須印明確字樣，不得吞例外、也不得印 0。
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.wastecensus import sections_cuts  # noqa: E402


def _turn(ts: float) -> dict:
    return {
        "ts_first": ts, "ts_last": ts, "inp": 1, "out": 1, "cr": 1, "cc": 1,
        "cc1": 0, "cc5": 1, "rewrite": False, "rewrite_tokens": 0, "cause": None,
    }


def _cx(first_ts: float | None) -> SimpleNamespace:
    cut = {"ts": 100.0, "error": "rate_limit", "text": "limit"}
    transcript = {
        "cuts": [cut], "turns": [_turn(90.0)], "first_ts": first_ts, "writes": [],
        "meta": {},
    }
    return SimpleNamespace(
        rows=[], data={"sub": [("sid-a", Path("agent-x.jsonl"), transcript)], "main": []},
        keep=lambda _ts: True, all_sub_turns=[], total_tokens=lambda _turns: 0, rank=[],
    )


class CutsWithoutResumeTest(unittest.TestCase):
    """`sec_cuts`（tools/lib/wastecensus/sections_cuts.py）：切斷後無續跑的母體。"""

    def _run(self, first_ts: float | None) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sections_cuts.sec_cuts(_cx(first_ts))
        return buf.getvalue()

    def test_no_resumed_agent_prints_explicit_zero_sample_line(self) -> None:
        out = self._run(first_ts=10.0)
        self.assertIn("續跑後第一回合：樣本 0", out)
        self.assertIn("無中位數", out)

    def test_no_spawn_time_prints_explicit_zero_sample_line(self) -> None:
        out = self._run(first_ts=None)
        self.assertIn("派出→切斷分鐘：樣本 0", out)


if __name__ == "__main__":
    unittest.main()
