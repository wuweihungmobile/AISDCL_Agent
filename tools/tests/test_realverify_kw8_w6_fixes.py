"""RV-KW8／RV-W6 案例缺陷修復（DEF-200-682）的密閉驗證：不碰真 TEMP、真排程、真 claude。

受測模組：`tools/lib/realverify/cases/wp_kw8.py`（對照組／輕觸組斷言分母）與
`tools/lib/realverify/cases/sessionctl_watch.py`（`_heartbeat` 讀 pid 化心跳檔）。
WHY：兩案例在真機各燒 45～100 分鐘才揭露「案例與產品／現實不符」；用 kept 證據的真數字當固定輸入，
讓同一類錯誤下次在毫秒內紅，而不是再燒一個長牆鐘。
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib.realverify.cases import sessionctl_watch as w6  # noqa: E402
from lib.realverify.cases import sideeffect_misc as se  # noqa: E402
from lib.realverify.cases import wp_kw8 as kw8  # noqa: E402

# kept 證據 RV-KW8_20261122T160614：首回合 cache_read 17647；B 專屬部分約 23.2k 於 t0+70 分重寫。
S = 17647
U0 = {"input_tokens": 2, "cache_read_input_tokens": 17647,
      "cache_creation_input_tokens": 23159}
PREV_B = kw8.ctx_tokens(U0)  # 40808
UB_REAL = {"input_tokens": 2, "cache_read_input_tokens": 17647,
           "cache_creation_input_tokens": 23199}
UB_STILL_HOT = {"input_tokens": 2, "cache_read_input_tokens": 40800,
                "cache_creation_input_tokens": 50}
U1 = {"input_tokens": 2, "cache_read_input_tokens": 34426,
      "cache_creation_input_tokens": 6417}


def _old_control_ok(ub: dict, prev_b: int) -> bool:
    """舊斷言（修復前）：分母含共用前綴。"""
    return int(ub["cache_read_input_tokens"]) < 0.1 * prev_b


class Kw8DenominatorTest(unittest.TestCase):
    def test_old_rule_fails_real_evidence_new_rule_passes(self):
        self.assertFalse(_old_control_ok(UB_REAL, PREV_B))  # 紅：17647／40808＝43%
        self.assertEqual(kw8.control_problems(S, PREV_B, UB_REAL), [])  # 綠

    def test_still_hot_control_group_keeps_teeth(self):
        """對照組快取其實沒過期（B 也命中）⇒ 新斷言仍須紅，否則 KW8 失去鑑別力。"""
        probs = kw8.control_problems(S, PREV_B, UB_STILL_HOT)
        self.assertEqual(len(probs), 2, probs)  # cache_read 與 cache_creation 兩條都該紅

    def test_no_rewrite_is_caught_by_cache_creation_assertion(self):
        """cache_read 只剩共用前綴、但沒有重寫（cc≈0）＝不是「過期重寫」，輔斷言要紅。"""
        ub = dict(UB_REAL, cache_creation_input_tokens=100)
        self.assertEqual(len(kw8.control_problems(S, PREV_B, ub)), 1)

    def test_touched_group_subtracts_prefix(self):
        prev_a = kw8.ctx_tokens(U1)
        hot = {"cache_read_input_tokens": prev_a - 50}
        cold = {"cache_read_input_tokens": S}  # 只剩共用前綴＝輕觸組也過期
        self.assertEqual(kw8.touched_problems(S, prev_a, hot), [])
        self.assertEqual(len(kw8.touched_problems(S, prev_a, cold)), 1)

    def test_MU_threshold_untouched(self):
        """突變：把分母還原成含前綴（shared=0）⇒ 真證據判紅（證明修的是分母不是放寬門檻）。"""
        self.assertNotEqual(kw8.control_problems(0, PREV_B, UB_REAL), [])


def _write_hb(d: Path, name: str, row: dict, mtime: float | None = None) -> None:
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text(json.dumps(row), encoding="utf-8")
    if mtime is not None:
        import os
        os.utime(p, (mtime, mtime))


class W6HeartbeatTest(unittest.TestCase):
    """kept 證據 RV-W6_20261123T054222：心跳在 `<sid>.36028.json`，keepwarm_at＝錨＋45 分。"""

    SID = "55e4021a-aaaa-bbbb-cccc-111122223333"
    ROW = {"pid": 36028, "keepwarm_at": "2026-11-23T06:26:11+08:00"}

    def _sb(self, tmp: str):
        return SimpleNamespace(root=Path(tmp), sid=self.SID)

    def test_reads_pid_named_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_hb(Path(tmp) / "traces" / "watch", f"{self.SID}.36028.json", self.ROW)
            self.assertEqual(w6._heartbeat(self._sb(tmp)), self.ROW)

    def test_old_reader_would_miss_it(self):
        """舊讀法（固定 `<sid>.json`）在同一固定輸入上讀不到＝本修復前的紅。"""
        with tempfile.TemporaryDirectory() as tmp:
            _write_hb(Path(tmp) / "traces" / "watch", f"{self.SID}.36028.json", self.ROW)
            old = Path(tmp) / "traces" / "watch" / f"{self.SID}.json"
            with self.assertRaises(OSError):
                old.read_text(encoding="utf-8")  # 舊讀法 ⇒ None（紅）；新讀法於上一測試讀到

    def test_ignores_non_heartbeat_siblings_and_picks_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "traces" / "watch"
            _write_hb(d, f"{self.SID}.quota.json", {"pid": 1, "x": "quota"}, 3000)
            _write_hb(d, f"{self.SID}.111.json", {"pid": 111, "keepwarm_at": "old"}, 1000)
            _write_hb(d, f"{self.SID}.222.json", {"pid": 222, "keepwarm_at": "new"}, 2000)
            _write_hb(d, f"{self.SID}.333.json", {"pid": 999, "keepwarm_at": "name-mismatch"}, 4000)
            self.assertEqual(w6._heartbeat(self._sb(tmp))["keepwarm_at"], "new")

    def test_missing_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(w6._heartbeat(self._sb(tmp)))


def _attach(t: str, add: list, rm: list) -> str:
    return json.dumps({"attachment": {"type": t, "addedNames": add, "removedNames": rm}})


# kept 證據 RV-W6_20261130T084901 記錄形態：內建延遲工具固定；mcp__＋指示＝連接器翻面。
_DT, _MI, _CN = "deferred_tools_delta", "mcp_instructions_delta", "mcp__claude_ai_Claude_Data__x"
BUILTIN_DELTA = _attach(_DT, ["CronCreate", "Monitor"], [])
CONNECTOR_ADD = _attach(_DT, [_CN], [])
CONNECTOR_INSTR = _attach(_MI, ["claude.ai Claude Data"], [])
CONNECTOR_RM = _attach(_DT, [], [_CN])

def _transcript(lines: list[str]):
    from lib.realverify.transcript import Transcript
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "3052c7c7-d7b2-4b6f-945d-98d1e620afa0.jsonl"
        p.write_text("\n".join(lines), encoding="utf-8")
        return Transcript(p)


class ConnectorRaceStructuralTest(unittest.TestCase):
    """DEF-200-685：連接器賽跑使回合間公告多／少（RV-W6 88%）；結構斷言要能分辨。"""

    def test_old_transcript_with_connector_flips_is_red(self):
        tr = _transcript([BUILTIN_DELTA, CONNECTOR_ADD, CONNECTOR_INSTR, CONNECTOR_RM])
        self.assertEqual([r.line for r in tr.connector_injections()], [2, 3, 4])

    def test_new_transcript_with_only_builtin_delta_is_green(self):
        self.assertEqual(_transcript([BUILTIN_DELTA]).connector_injections(), [])

    def test_builtin_tool_named_like_a_connector_is_not_one(self):
        """Claude Code 自帶的 `mcp__claude-code-remote__*` 每個 session 都有；算成連接器，100 分鐘的
        長案會白白判失敗（2026-12-31 RV-KW8）。混著真連接器時仍要抓到。"""
        def delta(*names):
            return json.dumps({"type": "attachment", "attachment": {
                "type": "deferred_tools_delta",
                "addedNames": ["CronCreate", *names], "removedNames": []}})

        mine, theirs = "mcp__claude-code-remote__list_events", "mcp__claude_ai_Gmail__authenticate"
        tr = _transcript([delta(mine), delta(mine, theirs)])
        self.assertEqual([r.line for r in tr.connector_injections()], [2])


class SandboxDisablesConnectorsTest(unittest.TestCase):
    """沙盒子行程環境關掉 claude.ai 連接器（2026-11-30 實測 debug log「Disabled via env」）。"""

    def _env(self):
        from lib.realverify import sandbox
        return sandbox.Sandbox(root=Path(tempfile.gettempdir(
            )) / "AutoSDD_RealVerify_sbx_unit0685").env()

    def test_env_carries_the_switch(self):
        self.assertEqual(self._env()["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")


class _FakeClock:
    """假時鐘：`sleep` 只推進時間；`work()` 模擬兩次叫醒之間的 claude 呼叫耗時。"""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s

    def work(self, s: float) -> None:
        self.now += s


def _old_sleep_until(clk, t_abs: float, waits: list) -> None:
    """舊口徑（DEF-200-686 修復前）：只量睡眠段，不含呼叫耗時。"""
    t0 = clk.monotonic()
    while clk.monotonic() < t_abs:
        clk.sleep(min(30.0, max(0.0, t_abs - clk.monotonic())))
    waits.append(clk.monotonic() - t0)


class WaitAccountingTest(unittest.TestCase):
    """DEF-200-686：`tools/lib/realverify/cases/wp_kw8.py::sleep_until` 等待秒數須含叫醒間呼叫。

    WHY：快取年齡是自 t0 起的真實經過時間；2026-11-30 RV-KW8 實測 [2700, 1497, 1796] 合 5993，
    被 judge 判 waited_short。用同樣的「每次叫醒後 4 秒工作」固定輸入，讓下次在毫秒內紅。"""

    DESIGNED = 6000.0
    BOUNDS = (2700.0, 4200.0, 6000.0)  # t0＋45／70／100 分
    WORK = 4.0

    def _run(self, fn):
        from unittest import mock
        clk = _FakeClock()
        t0 = clk.monotonic()
        waits: list[float] = []
        with mock.patch.object(kw8, "time", clk):
            prev = t0
            for b in self.BOUNDS:
                fn(clk, t0 + b, waits, prev)
                prev = t0 + b
                clk.work(self.WORK)
        return waits

    def test_old_accounting_falls_short_of_designed_wait(self):
        waits = self._run(lambda clk, t, w, since: _old_sleep_until(clk, t, w))
        self.assertLess(sum(waits), self.DESIGNED)  # 紅：重現 5993 類短少

    def test_new_accounting_reaches_designed_wait(self):
        waits = self._run(lambda clk, t, w, since: kw8.sleep_until(t, w, since))
        self.assertGreaterEqual(sum(waits), self.DESIGNED)

    def test_MU_since_reverted_to_segment_start_is_red(self):
        """突變：`since` 改回「本段起點」（呼叫前一刻）⇒ 等同舊口徑，必須紅。"""
        def mutated(clk, t, w, since):
            kw8.sleep_until(t, w, clk.monotonic())
        self.assertLess(sum(self._run(mutated)), self.DESIGNED)

    def test_kw9_loop_boundaries_accumulate_to_designed_wait(self):
        """KW9 迴圈同形：每段 `since＝t0+(i-1)*step`，四段合計不得少於 4×step。"""
        from unittest import mock
        clk = _FakeClock()
        t0, step = clk.monotonic(), 2700.0
        waits: list[float] = []
        with mock.patch.object(kw8, "time", clk):
            for i in range(1, 5):
                kw8.sleep_until(t0 + i * step, waits, t0 + (i - 1) * step)
                clk.work(self.WORK)
        self.assertGreaterEqual(sum(waits), 4 * step)


class _LeakCtx:
    """`ctx` 的最小替身：`check` 不成立就丟（與真的同形），證據收進清單。"""

    def __init__(self) -> None:
        self.evidences: list[str] = []
        self.notes: list[str] = []

    def check(self, ok, msg: str) -> None:
        if not ok:
            raise AssertionError(msg)

    def evidence(self, text: str) -> None:
        self.evidences.append(text)


_SNAP = {"claude_json": []}
_CHILD_OK = "REALVERIFY_VERDICT=pass n=1 fail=[]\n"


class Se03LeakCheckTest(unittest.TestCase):
    """RV-SE03：整批重跑通過也不得蓋掉第一批的洩漏（假快照，不碰真機）。"""

    def _fakes(self):
        for target, name, value in (
                (se.snapshot, "take", _SNAP), (se.snapshot, "diff", []),
                (se, "new_run_tokens", []), (se, "_claude_json_keys", []),
                (se, "batch_ledgers", []), (se, "unclosed_ledgers", [])):
            p = mock.patch.object(target, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def _check(self, out: str) -> _LeakCtx:
        self._fakes()
        ctx = _LeakCtx()
        se._batch_leak_check(ctx, "run --all", out, _SNAP, set())
        return ctx

    def test_a_leak_word_in_the_verdict_is_red(self):
        for why in ("leak", "sched_leak", "orphans"):
            with self.subTest(why=why), self.assertRaisesRegex(AssertionError, "判決不得因"):
                self._check(f"PENDING_VERDICT=ok reason=residue reason={why} n=1\n")

    def test_an_earlier_child_verdict_with_a_sched_leak_is_red(self):
        """多段輸出接在一起（RV-SE11）或整批中途當掉時，末行是別人的乾淨判決。"""
        with self.assertRaisesRegex(AssertionError, "判決不得因"):
            self._check("REALVERIFY_VERDICT=fail reason=sched_leak n=1 fail=['x']\n" + _CHILD_OK)

    def test_residue_alone_is_not_red_but_is_recorded(self):
        ctx = self._check("REALVERIFY_VERDICT=fail reason=residue n=1 fail=['x']\n" + _CHILD_OK)
        self.assertIn("residue", "\n".join(ctx.evidences))

    def test_a_leak_is_looked_at_before_missing_case_lines(self):
        """缺判決行若先紅，洩漏檢查就沒跑到。"""
        self._fakes()
        out = ("[PASS] RV-A \nPENDING_VERDICT=fail reason=sched_leak n=1\n")
        done = subprocess.CompletedProcess([], 0, out, "")
        ctx = _LeakCtx()
        with (mock.patch.object(se, "control_dir", return_value=Path("x")),
              mock.patch.object(se, "ledger_names", return_value=set()),
              mock.patch.object(se, "_child", return_value=done),
              mock.patch.object(se.snapshot, "load", return_value=_SNAP),
              mock.patch.object(se, "_expected_run_all", return_value=(["RV-A", "RV-B"], 0)),
              self.assertRaisesRegex(AssertionError, "判決不得因")):
            se.rv_se03(ctx)


class W6OirRootTest(unittest.TestCase):
    def test_watch_reads_the_sandbox_backlog_not_the_repo_one(self):
        """沒指定根目錄，watch 會讀到本 repo 的待辦清單、判 `work` 而不是 `keepwarm`。"""
        class Stop(Exception):
            pass

        root = Path("sandbox-root")
        sb = SimpleNamespace(root=root, sid="s", procs=None, env=lambda extra: dict(extra))
        usage = SimpleNamespace(ts="2026-12-31T00:00:00Z",
                                data={"type": "assistant", "message": {"usage": {}}})
        ctx = _LeakCtx()
        ctx.sandbox = lambda: sb
        ctx.run_claude = lambda *a, **kw: SimpleNamespace(rc=0, stderr="")
        ctx.transcript = lambda _sb: SimpleNamespace(recs=[usage])
        with (mock.patch.object(w6, "_calm_quota_all_along",
                                return_value=contextlib.nullcontext({})),
              mock.patch.object(w6, "popen_into", side_effect=Stop) as popen,
              self.assertRaises(Stop)):
            w6.rv_w6(ctx)
        self.assertEqual(popen.call_args.kwargs["env"].get("CLAUDE_PROJECT_DIR"), str(root))


if __name__ == "__main__":
    unittest.main()
