"""`tools/lib/sessionctl/premium.py`：讀取溢價 A 的增量累積器（TCS-AutoSwitch REQ-AS-01）。

WHY：C 列（邊界成本換手）的到期完全取決於 A。A 算錯 ⇒ 該換不換（多付讀取費）或不該換硬換
（丟上下文）；增量與全量若不逐位相同，同一支逐字稿在 hook 的不同呼叫點會得到不同決策。
縫：tmp 逐字稿與狀態目錄；不碰真實 ~/.claude、~/.autosdd。
"""
from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.sessionctl import costmodel, premium  # noqa: E402
from lib.wastecensus import reader  # noqa: E402

B = 150_000.0
ENV = {}


def _turn(mid: str, ctx: int, **extra) -> dict:
    use = {"input_tokens": 1, "cache_read_input_tokens": ctx - 1, "cache_creation_input_tokens": 0,
           "output_tokens": 5}
    return {"type": "assistant", "timestamp": "2026-12-05T00:00:00+08:00",
            "message": {"id": mid, "model": "claude-x", "usage": use}, **extra}


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


def _reference(rows: list[dict], steady: float = B) -> float:
    """獨立實作的對照算法（直接用 `reader.read_thread` 的回合，不共用 premium 的狀態機）。"""
    a, prev = 0.0, None
    for turn in rows:
        if turn == "BOUNDARY":
            a, prev = 0.0, None
            continue
        c = turn
        if prev is not None and c < 0.6 * prev:
            a = 0.0
        a += 0.1 * max(0.0, c - steady)
        prev = c
    return a


class PremiumTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.path = self.tmp / "t.jsonl"
        self.state = self.tmp / "state"

    def a(self, sid: str = "s", env=ENV) -> float | None:
        return premium.accumulate(self.path, sid, env, base=self.state)

    def test_formula_counts_only_the_part_above_b(self) -> None:
        """A＝Σ 0.1·max(0, c−B)：c≤B 的回合貢獻 0；c＝B+10 萬貢獻 1 萬。"""
        self.path.write_text(_jsonl([_turn("a", 100_000), _turn("b", 250_000),
                                     _turn("c", 350_000)]), encoding="utf-8")
        self.assertAlmostEqual(self.a(), 0.1 * (100_000 + 200_000))

    def test_message_id_dedupe_main_thread_only_and_synthetic_skipped(self) -> None:
        """同 message.id 的串流多列只算一次（取最大 usage）；子代理與合成額度訊息不算。"""
        rows = [_turn("a", 250_000), _turn("a", 260_000), _turn("a", 255_000),
                _turn("side", 900_000, isSidechain=True),
                {**_turn("syn", 900_000), "message": {**_turn("syn", 900_000)["message"],
                                                      "model": "<synthetic>"}},
                _turn("b", 300_000), _turn("a", 999_999)]  # 末列＝非相鄰的重複 id
        self.path.write_text(_jsonl(rows), encoding="utf-8")
        self.assertAlmostEqual(self.a(), 0.1 * (110_000 + 150_000))

    def test_epoch_resets_on_compact_boundary_and_on_a_sharp_drop(self) -> None:
        """壓縮後 epoch 重置、A 歸零：`compact_boundary`、或 c_i＜0.6·c_{i−1}（第 i 回合屬新）。"""
        boundary = {"type": "system", "subtype": "compact_boundary"}
        self.path.write_text(_jsonl([_turn("a", 400_000), boundary, _turn("b", 200_000)]),
                             encoding="utf-8")
        self.assertAlmostEqual(self.a(), 0.1 * 50_000)
        self.path.write_text(_jsonl([_turn("a", 400_000), _turn("b", 200_000)]),
                             encoding="utf-8")  # 0.5<0.6 ⇒ 新 epoch，b 自己算進新 epoch
        self.assertAlmostEqual(self.a("s2"), 0.1 * 50_000)
        self.path.write_text(_jsonl([_turn("a", 400_000), _turn("b", 250_000)]),
                             encoding="utf-8")  # 0.625≥0.6 ⇒ 不重置
        self.assertAlmostEqual(self.a("s3"), 0.1 * (250_000 + 100_000))

    def test_incremental_equals_full_bitwise_on_a_long_transcript(self) -> None:
        """E2E-AS-02（純函式面）：≥200 回合、含壓縮；全量與分 N 段增量逐位相同；且與獨立對照算法、
        `reader` 的回合數一致。串流重複列刻意跨段切開（待提交回合跨 chunk）。"""
        rng, rows, ctxs = random.Random(7), [], []
        ctx = 40_000
        for i in range(260):
            ctx = max(20_000, ctx + rng.randint(-5_000, 14_000))
            if i == 130:
                rows.append({"type": "system", "subtype": "compact_boundary"})
                ctxs.append("BOUNDARY")
                ctx = 30_000
            for _ in range(rng.randint(1, 3)):  # 同 id 的多列串流
                rows.append(_turn(f"m{i}", ctx))
            ctxs.append(ctx)
        text = _jsonl(rows)
        self.path.write_text(text, encoding="utf-8")
        full = self.a("full")
        cuts = sorted(rng.sample(range(1, len(rows)), 9))
        edges = [0, *cuts, len(rows)]
        lines = text.splitlines(keepends=True)
        self.path.write_text("", encoding="utf-8")
        got = None
        for lo, hi in zip(edges, edges[1:], strict=False):
            with self.path.open("a", encoding="utf-8", newline="") as handle:
                handle.write("".join(lines[lo:hi]))
            got = self.a("inc")
        self.assertEqual(got, full)  # 逐位相同（不是 almost）
        self.assertAlmostEqual(full, _reference(ctxs), places=6)
        turns = reader.read_thread(self.path, "s", "main")["turns"]
        self.assertEqual(len(turns), sum(1 for c in ctxs if c != "BOUNDARY"))

    def test_corrupt_state_falls_back_to_a_full_scan_with_the_same_answer(self) -> None:
        self.path.write_text(_jsonl([_turn("a", 300_000), _turn("b", 400_000)]), encoding="utf-8")
        want = self.a()
        premium.state_path("s", self.state).write_text("{不是 json", encoding="utf-8")
        self.assertEqual(self.a(), want)
        premium.state_path("s", self.state).write_text(json.dumps({"v": 1, "offset": 10**9}),
                                                       encoding="utf-8")
        self.assertEqual(self.a(), want)

    def test_unreadable_transcript_is_none_so_c_never_triggers(self) -> None:
        self.assertIsNone(premium.accumulate(self.tmp / "nope.jsonl", "s", ENV, base=self.state))
        self.assertIsNone(premium.accumulate(None, "s", ENV, base=self.state))
        self.assertFalse(costmodel.boundary_due(None, 900_000, {}))

    def test_changing_b_rescans_and_a_shrunk_file_rescans(self) -> None:
        self.path.write_text(_jsonl([_turn("a", 250_000)]), encoding="utf-8")
        self.assertAlmostEqual(self.a(), 10_000)
        env = {"AUTOSDD_SWITCH_STEADY_CTX_TOKENS": "100000"}
        self.assertAlmostEqual(self.a(env=env), 15_000)  # B 改了 ⇒ 舊累計作廢
        self.path.write_text(json.dumps({"type": "user"}) + "\n", encoding="utf-8")  # 比 offset 短
        self.assertEqual(self.a(env=env), 0.0)  # 全掃（舊累計 15,000 不得殘留）

    def test_unwritable_state_dir_still_answers(self) -> None:
        """寫不進狀態檔 ⇒ 每次全掃、答案不變（不拋）。"""
        self.path.write_text(_jsonl([_turn("a", 250_000)]), encoding="utf-8")
        blocker = self.tmp / "file"
        blocker.write_text("x", encoding="utf-8")
        got = premium.accumulate(self.path, "s", ENV, base=blocker / "sub")
        self.assertAlmostEqual(got, 10_000)

    def test_partial_last_line_is_left_for_the_next_call(self) -> None:
        """寫到一半的末行不消化、也不推進 offset；補完後下一次呼叫才算進去。"""
        whole = json.dumps(_turn("b", 350_000))
        self.path.write_text(_jsonl([_turn("a", 250_000)]) + whole[:20], encoding="utf-8")
        self.assertAlmostEqual(self.a(), 10_000)
        with self.path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(whole[20:] + "\n")
        self.assertAlmostEqual(self.a(), 10_000 + 20_000)
