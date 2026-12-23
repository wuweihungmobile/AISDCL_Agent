"""TCS-CtxThreshold-20261217 C 組（CT-1）：SendMessage 續棒閘改成本判準（REQ-CT-07）。

被測：`tools/lib/sessionctl/roster.py::resume_gate`（先判冷熱再算成本；熱一律放行、冷依
`write_weight(model, c, 5m)·c` 對 `R_sub·(1+q_sub)`）、`tools/lib/sessionctl/costmodel.py`。
縫：`now` 注入、tmp 圍籬造逐字稿、`AUTOSDD_TRACE_DIR` 指 tmp；沿用 AT-TW 的 269／270 秒冷熱邊界。
"""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from _temp_scope import tempfile
from contextlib import redirect_stderr
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

from lib.sessionctl import cachestate, roster  # noqa: E402

SID = "d4ed2654-9181-4df1-a6e6-2d712956e23b"
NOW = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
LIMIT = 800_000
REASON = "續棒理由：上一棒只差一個檔未寫完"


def _rec(ctx: int, minutes_ago: float, model: str = "claude-sonnet-5-5") -> str:
    usage = {"input_tokens": 1, "cache_read_input_tokens": ctx - 1,
             "cache_creation_input_tokens": 0, "output_tokens": 7,
             "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0}}
    stamp = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return json.dumps({"type": "assistant", "timestamp": stamp,
                       "message": {"id": "m1", "model": model, "usage": usage}})


class _Gate(unittest.TestCase):
    INTERACTIVE: dict = {}
    UNATTENDED = {"AUTOSDD_UNATTENDED": "1"}

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="ct-resume-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.slug = self.tmp / "slug"
        self.slug.mkdir()
        self.trace_dir = self.tmp / "traces"
        self.trace_dir.mkdir()
        patch = mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.trace_dir)})
        patch.start()
        self.addCleanup(patch.stop)

    def agent(self, aid: str, ctx: int, minutes_ago: float, model: str = "claude-sonnet-5-5"):
        folder = self.slug / SID / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"agent-{aid}.jsonl"
        path.write_text(_rec(ctx, minutes_ago, model) + "\n", encoding="utf-8")
        return path

    def send(self, to: str = "a1", message: str = "續做") -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": "SendMessage", "session_id": SID,
                "transcript_path": str(self.slug / f"{SID}.jsonl"),
                "tool_input": {"to": to, "message": message}}

    def gate(self, payload: dict, env: dict, now: datetime = NOW) -> tuple[int, str]:
        return roster.resume_gate(payload, env, now)

    def events(self) -> list[str]:
        target = self.trace_dir / "autosdd_session_switch.jsonl"
        if not target.exists():
            return []
        return [json.loads(x)["event"] for x in target.read_text(encoding="utf-8").splitlines()]


class WarmAgentsAlwaysPassTest(_Gate):
    """tools/lib/sessionctl/roster.py：熱＝一律放行，互動與無人窗口一致。"""

    def test_at_ct_31_a_warm_600k_agent_passes_in_both_modes(self) -> None:
        self.agent("a1", 600_000, 1)
        for env in (self.INTERACTIVE, self.UNATTENDED):
            self.assertEqual(self.gate(self.send(), env), (0, ""), env)

    def test_at_ct_31_even_a_warm_giant_passes(self) -> None:
        """熱代理沒有成本依據可擋：連 95 萬的熱代理也放行（它只付讀價）。"""
        self.agent("a1", 950_000, 1)
        self.assertEqual(self.gate(self.send(), self.UNATTENDED), (0, ""))

    def test_the_cache_boundary_is_269_warm_270_cold(self) -> None:
        """沿用 AT-TW 邊界：閒置 269 秒仍熱、270 秒起冷（5 分鐘壽命減 30 秒餘裕）。"""
        path = self.agent("a1", LIMIT + 50_000, 0)
        last = NOW - timedelta(seconds=269)
        path.write_text(_rec(LIMIT + 50_000, 0).replace(NOW.isoformat(), last.isoformat()) + "\n",
                        encoding="utf-8")
        self.assertEqual(self.gate(self.send(), self.UNATTENDED), (0, ""))
        later = NOW + timedelta(seconds=1)
        self.assertEqual(self.gate(self.send(), self.UNATTENDED, later)[0], 2)


class ColdAgentsFollowTheCostTest(_Gate):
    """冷 ⇒ 僅當冷續重寫成本超過換新代理的重建代價才擋。"""

    def test_at_ct_32_a_cold_300k_agent_passes(self) -> None:
        self.agent("a1", 300_000, 10)
        for env in (self.INTERACTIVE, self.UNATTENDED):
            self.assertEqual(self.gate(self.send(), env), (0, ""), env)

    def test_at_ct_33_the_cold_boundary_is_800000_inclusive(self) -> None:
        for ctx, blocked in ((LIMIT, False), (LIMIT + 1, True), (850_000, True)):
            for env in (self.INTERACTIVE, self.UNATTENDED):
                with self.subTest(ctx=ctx, unattended=bool(env)):
                    self.agent("a1", ctx, 10)
                    rc, text = self.gate(self.send(), env)
                    self.assertEqual(rc == 2, blocked, text)
                    if blocked:
                        for needle in (f"{ctx:,}", "閒置 10 分鐘", "快取壽命 5m", "改派新代理",
                                       "續棒成本閘"):
                            self.assertIn(needle, text)

    def test_at_ct_33_opus_5_5_has_the_same_boundary_as_sonnet(self) -> None:
        for ctx, blocked in ((LIMIT, False), (LIMIT + 1, True)):
            self.agent("a1", ctx, 10, "claude-opus-5-5")
            self.assertEqual(self.gate(self.send(), self.UNATTENDED)[0] == 2, blocked)

    def test_haiku_tier_makes_its_cold_rewrite_blockable_far_below_800k(self) -> None:
        """Haiku 5.5 提示 >100,000 時整組 ×5：冷續 20 萬就比換新代理貴（1.25×5×200,000＝1.25M）。"""
        self.agent("a1", 200_000, 10, "claude-haiku-5-5")
        self.assertEqual(self.gate(self.send(), self.UNATTENDED)[0], 2)

    def test_at_ct_34_override_works_interactively_but_never_unattended(self) -> None:
        self.agent("a1", 850_000, 10)
        self.assertEqual(self.gate(self.send(message=REASON), self.INTERACTIVE), (0, ""))
        self.assertEqual(self.events(), ["resume_gate_override"])
        self.assertEqual(self.gate(self.send(message=REASON), self.UNATTENDED)[0], 2,
                         "無人窗口逃生口無效")
        self.assertEqual(self.gate(self.send(message="續棒理由：因為"), self.INTERACTIVE)[0], 2,
                         "理由不足 8 字仍擋")

    def test_at_ct_34b_the_env_key_only_lowers_the_cold_threshold(self) -> None:
        self.agent("a1", 600_000, 10)
        low = {**self.INTERACTIVE, "AUTOSDD_RESUME_AGENT_TOKENS": "500000"}
        self.assertEqual(self.gate(self.send(), low)[0], 2, "下修生效：60 萬冷代理被擋")
        high = {**self.INTERACTIVE, "AUTOSDD_RESUME_AGENT_TOKENS": "900000"}
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.gate(self.send(), high), (0, ""))
            self.agent("a2", LIMIT + 1, 10)
            self.assertEqual(self.gate(self.send("a2"), high)[0], 2, "放寬值退回導出值 800,000")
        self.assertIn("只准下修", err.getvalue())

    def test_the_rebuild_cost_parameters_move_the_cold_threshold(self) -> None:
        """臨界不是寫死的 800,000：重建單位調小（env）⇒ 冷代理更早被擋（與 rent 同源參數）。"""
        self.agent("a1", 300_000, 10)
        env = {**self.INTERACTIVE, "AUTOSDD_WATCH_AGENT_REBUILD_UNITS": "100000"}
        self.assertEqual(self.gate(self.send(), env)[0], 2)


class FailOpenTest(_Gate):
    """AT-CT-34c：現況 characterization——解析不到、讀不動、例外一律放行（TCS §9 疑義 D）。"""

    def test_at_ct_34c_a_target_not_in_this_sessions_roster_passes(self) -> None:
        """跨 session 舊代理：程式面查無該代理即 fail-open（「不續舊代理」是交接包散文規則）。"""
        self.agent("a1", 950_000, 10)
        for env in (self.INTERACTIVE, self.UNATTENDED):
            self.assertEqual(self.gate(self.send("ghost"), env), (0, ""))
            self.assertEqual(self.gate(self.send("../../etc/passwd"), env), (0, ""))
        other = self.slug / "other-session" / "subagents"
        other.mkdir(parents=True)
        (other / "agent-old.jsonl").write_text(_rec(950_000, 600) + "\n", encoding="utf-8")
        self.assertEqual(self.gate(self.send("old"), self.UNATTENDED), (0, ""))

    def test_at_ct_34c_unreadable_transcripts_and_exceptions_pass(self) -> None:
        path = self.agent("bad", 950_000, 10)
        path.write_text("{{壞 JSON\n", encoding="utf-8")
        self.assertEqual(self.gate(self.send("bad"), self.UNATTENDED), (0, ""))
        self.agent("a1", 950_000, 10)
        with mock.patch.object(cachestate, "cache_state", side_effect=RuntimeError("boom")):
            self.assertEqual(self.gate(self.send(), self.UNATTENDED), (0, ""))
        self.assertEqual(self.gate({}, self.UNATTENDED), (0, ""))


if __name__ == "__main__":
    unittest.main()
