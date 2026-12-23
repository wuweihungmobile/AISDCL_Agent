"""`tools/lib/wastecensus/supervision.py`／`supervision_load.py` 的驗收測試（ARCH §9、AT-M1）。

守的是「上線前後可比較的量測」：每個指標的判準邊界（為什麼這樣算）、痕跡事件不存在時標「尚無資料」
而不是 0 當成好消息、入口不污染工作樹。縫＝造出來的小型記錄與逐字稿（隔離 tmp 目錄），
不讀真實 ~/.claude、~/.autosdd；時間一律 epoch 秒。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.wastecensus import fgblock  # noqa: E402
from lib.wastecensus import supervision as sv  # noqa: E402

_T0 = 1_800_000_000.0
_PROBE = _REPO / "tools" / "probe" / "waste_census.py"


def _asst(t, *, cc=0, cr=0, inp=1, tools=()):
    return {"type": "assistant", "t": _T0 + t, "model": "m", "tools": list(tools),
            "use": {"input_tokens": inp, "cache_creation_input_tokens": cc,
                    "cache_read_input_tokens": cr, "output_tokens": 5}}


def _user(t, text="hi", ok="human"):
    return {"type": "user", "t": _T0 + t, "ok": ok, "meta": False, "tool_result": False,
            "text": text, "textlen": len(text)}


def _stop_voice(t):
    return {"type": "attachment", "t": _T0 + t, "hook_event": "Stop",
            "content": "本回合結束時仍有 1 支背景代理在跑"}


def _turn(t, pending=0):
    return {"type": "system", "sub": "turn_duration", "t": _T0 + t, "pending": pending}


def _sess(sid, recs, interactive=True):
    return {"sid": sid, "recs": recs, "interactive": interactive}


class UnwatchedIntervalTest(unittest.TestCase):
    def test_interval_counts_stop_to_next_assistant_and_merges_hook_with_turn(self) -> None:
        """WHY：Stop 出聲（A）與 turn_duration（B）是同一次回合結束的兩個記錄，不得重複計。"""
        recs = [_asst(0), _stop_voice(10), _turn(11, pending=1), _asst(10 * 60 + 10)]
        got = sv.m_w1([_sess("s", recs)])
        self.assertEqual((got["n"], got["n_hook_voiced"], got["total_hours"]), (1, 1, 0.2))

    def test_credential_function_removes_supervised_intervals(self) -> None:
        """WHY：有 watch 憑證的區間不是「無看管」；憑證判準以參數注入（待 WP-4 接上）。"""
        recs = [_asst(0), _turn(5, pending=2), _asst(600)]
        self.assertEqual(sv.m_w1([_sess("s", recs)])["n"], 1)
        self.assertEqual(sv.m_w1([_sess("s", recs)], credential=lambda _e: True)["n"], 0)

    def test_stop_without_background_work_is_not_counted_and_no_return_is_flagged(self) -> None:
        recs = [_asst(0), _turn(5, pending=0), _asst(50), _turn(60, pending=1)]
        got = sv.m_w1([_sess("s", recs)])
        self.assertEqual((got["n"], got["never_returned"]), (1, 1))


class ColdRewriteTest(unittest.TestCase):
    def _wake(self, kind, idle_min, cc=300_000, cr=0):
        recs = [_asst(0, cr=200_000), _user(idle_min * 60, ok=kind, text="x"),
        _asst(idle_min * 60 + 5, cc=cc, cr=cr)]
        return [_sess("s", recs)]

    def test_background_wake_and_human_wake_are_split_by_waker(self) -> None:
        """WHY：二者要不同的對策（watch／保溫 vs 轉送／封存），必須分開量。"""
        w2, f1 = sv.m_w2_f1(self._wake("task-notification", 90))
        self.assertEqual((w2["n"], w2["tokens"], f1["n"]), (1, 300_000, 0))
        w2, f1 = sv.m_w2_f1(self._wake("human", 90))
        self.assertEqual((w2["n"], f1["n"]), (0, 1))

    def test_warm_cache_or_short_idle_is_not_a_cold_rewrite(self) -> None:
        """WHY：快取壽命 1 小時；<60 分或首回合以讀為主不是冷重寫（否則改善會被稀釋）。"""
        self.assertEqual(sv.m_w2_f1(self._wake("task-notification", 30))[0]["n"], 0)
        self.assertEqual(sv.m_w2_f1(self._wake("task-notification", 90, cc=10, cr=200_000))[0]["n"],
        0)

    def test_non_interactive_sessions_are_excluded(self) -> None:
        s = self._wake("human", 90)
        s[0]["interactive"] = False
        self.assertEqual(sv.m_w2_f1(s)[1]["n"], 0)


class SwitchMetricsTest(unittest.TestCase):
    def test_s1_counts_only_end_of_turn_over_r1_with_nothing_in_flight_and_no_pack(self) -> None:
        recs = [_asst(0, cr=300_000), _turn(1), _asst(2, cr=100_000), _turn(3),
                _asst(4, cr=300_000), _turn(5, pending=1)]
        got = sv.m_s1([_sess("s", recs)], [], hard=250_000)
        self.assertEqual((got["turn_ends_ge_hard"], got["without_finalized_pack"]), (1, 1))
        pack = [{"sid": "s", "built_at": _T0, "finalized": True}]
        self.assertEqual(sv.m_s1([_sess("s", recs)], pack, 250_000)["without_finalized_pack"], 0)
        unfinished = [{"sid": "s", "built_at": _T0, "finalized": False}]
        self.assertEqual(
            sv.m_s1([_sess("s", recs)], unfinished, 250_000)["without_finalized_pack"], 1)

    def test_s1_ignores_turns_before_the_mechanism_existed(self) -> None:
        """WHY：機制上線前沒有交接包是必然，不是缺口；計入會讓基線永遠難看。"""
        recs = [_asst(0, cr=300_000), _turn(1)]
        got = sv.m_s1([_sess("s", recs)], [], 250_000, since=_T0 + 100)
        self.assertEqual(got["turn_ends_ge_hard"], 0)

    def test_s2_flags_pasted_summaries_and_accepts_machine_prompts(self) -> None:
        pasted = _sess("a", [_user(0, "以下是上輪資訊 " + "x" * 50), _asst(1)])
        machine = _sess("b", [_user(0, "按交接包繼續：讀 x.md"), _asst(1)])
        short = _sess("c", [_user(0, "修一下這個"), _asst(1)])
        got = sv.m_s2([pasted, machine, short])
        self.assertEqual((got["pasted"], got["n_interactive"]), (1, 3))

    def test_s3_lag_is_minutes_between_pack_build_and_last_conversation_record(self) -> None:
        recs = [_asst(0), _asst(600)]
        got = sv.m_s3([_sess("s", recs)], [{"sid": "s", "built_at": _T0 + 60}])
        self.assertEqual(got["lag_min"]["max"], 9.0)

    def test_f3_counts_human_prompts_after_spawn_only(self) -> None:
        recs = [_user(0, "a"), _user(100, "b"), _user(200, "c")]
        trace = [{"event": sv.EV_SESSION_SPAWNED, "sid": "s", "_at": _T0 + 150}]
        self.assertEqual(sv.m_f3([_sess("s", recs)], trace)["human_prompts_after_spawn"], 1)


class NoDataLabelTest(unittest.TestCase):
    def test_missing_trace_events_say_no_data_instead_of_a_clean_zero(self) -> None:
        """WHY：機制還沒寫痕跡時的 0 不是「沒發生」；誤當好消息會讓撤回條件永遠不觸發。"""
        got = sv.compute([_sess("s", [_asst(0)])], [], [])
        self.assertEqual(got["m_w3"]["note"], sv.NO_DATA)
        self.assertEqual(got["m_f2"]["note"], sv.NO_DATA)
        seen = [{"event": sv.EV_SUPERVISE_STOP_BLOCK, "_at": _T0}]
        self.assertIsNone(sv.compute([_sess("s", [_asst(0)])], [], seen)["m_w3"]["note"])

    def test_event_names_are_the_ones_later_work_packages_will_write(self) -> None:
        self.assertEqual(
            sv.NEW_EVENTS,
            ("supervise_stop_block", "watch_verdict", "forward_spawned", "forward_spawn_failed",
             "forward_pass", "seal_stop_block"))


def _acall(t, calls):
    """主控 assistant 記錄＋`calls`（id／name／bg／watch／desc／task_id，同 loader 的 _call）。"""
    rec = _asst(t, tools=[c["name"] for c in calls])
    rec["calls"] = [{"bg": False, "watch": False, "desc": "", "task_id": "", **c} for c in calls]
    return rec


def _ares(t, ids, bg_task=None):
    """主控 user 的 tool_result 記錄。"""
    return {"type": "user", "t": _T0 + t, "ok": "tool_result", "meta": False, "tool_result": True,
            "text": "", "textlen": 0, "result_ids": list(ids), "bg_task": bg_task}


def _notice(t, tool_use_id, *, via="queue-operation", status="completed", task_id="tk"):
    """完成通知：三處（queue-operation／attachment／user）任一處都要讀得到。"""
    rec = {"t": _T0 + t, "meta": False, "ok": "x", "notif": [
        {"tool_use_id": tool_use_id, "task_id": task_id, "status": status}]}
    rec["type"] = via
    return rec


def _wall(t):
    return {"type": "assistant", "t": _T0 + t, "model": "<synthetic>", "use": {}, "tools": []}


def _interrupt(t):
    return {"type": "user", "t": _T0 + t, "ok": "human", "meta": False, "tool_result": False,
            "text": "[Request interrupted by user]", "textlen": 29, "interrupt": True}


_WATCH = {"id": "w1", "name": "PowerShell", "bg": True, "watch": True}
_AGENT = {"id": "a1", "name": "Agent", "bg": True, "desc": "WP-A"}


class M_W1aTest(unittest.TestCase):
    """§2.21 D3：M-W1a 只算子代理、剔除額度牆／中斷；M-W1b 是背景 shell（參考）。"""

    def test_wall_and_interrupt_turn_ends_are_excluded_and_counted_aside(self) -> None:
        """WHY：額度牆與使用者中斷時 Stop hook 不跑，非守衛能管；混進 M-W1a 會使真缺口失真。"""
        wall = [_asst(0), _wall(5), _turn(6, pending=1), _asst(3600)]
        intr = [_asst(0), _interrupt(5), _turn(6, pending=1), _asst(3600)]
        real = [_asst(0), _turn(5, pending=1), _asst(3600)]
        got = sv.m_w1([_sess("w", wall), _sess("i", intr), _sess("r", real)])
        self.assertEqual(got["w1a"]["n"], 1)
        self.assertEqual(got["excluded"], {"wall": 1, "interrupt": 1})

    def test_shell_events_go_to_w1b_not_w1a(self) -> None:
        shell = {"type": "attachment", "t": _T0 + 5, "hook_event": "Stop",
                 "content": "本回合結束時仍有 背景任務在跑：（1 個背景 shell）"}
        got = sv.m_w1([_sess("s", [_asst(0), shell, _asst(600)])])
        self.assertEqual((got["w1a"]["n"], got["w1b"]["n"]), (0, 1))

    def test_a_watch_shell_in_the_transcript_is_a_credential_until_its_notice(self) -> None:
        """WHY：406454ea 11-26 01:07 事件被逐字稿裡跑著的 watch 蓋住；通知只在佇列記錄也要認。"""
        from lib.wastecensus import sections_ctl as sc  # noqa: PLC0415
        recs = [_acall(0, [_WATCH]), _acall(1, [_AGENT]), _turn(60, pending=1), _asst(2000),
                _notice(300, "w1"), _turn(400, pending=1), _asst(2400)]
        dual = sc.m_w1_dual([_sess("s", recs)])
        self.assertEqual(dual["corrected"]["w1a"]["n"], 1, "只剩 watch 結束後那筆")
        self.assertEqual(dual["corrected"]["w1a_before_watch_credential"]["n"], 2)

    def test_task_stop_also_ends_the_watch_credential(self) -> None:
        stop = _acall(300, [{"id": "s1", "name": "TaskStop", "task_id": "bg9"}])
        recs = [_acall(0, [_WATCH]), _ares(1, ["w1"], bg_task="bg9"), stop]
        spans = fgblock.watch_spans(recs)
        self.assertEqual(spans, [(_T0, _T0 + 300, "watch")])

    def test_notice_is_read_from_all_three_records(self) -> None:
        for via in ("queue-operation", "attachment", "user"):
            recs = [_acall(0, [_AGENT]), _notice(90, "a1", via=via)]
            self.assertEqual(fgblock.agent_flights(recs)[0]["t1"], _T0 + 90, via)


class M_W5W6Test(unittest.TestCase):
    def _blocked(self, minutes, *, agent=True):
        recs = [_acall(0, [_AGENT])] if agent else [_asst(0)]
        recs += [_acall(10, [{"id": "q1", "name": "AskUserQuestion"}]),
                 _ares(10 + minutes * 60, ["q1"]), _notice(10 + minutes * 60 + 5, "a1")]
        return [_sess("s", recs)]

    def test_foreground_call_blocking_while_an_agent_flies_is_counted(self) -> None:
        """WHY：4a45bc75 的真缺口——主控被 AskUserQuestion 卡 418.9 分，通知全排隊；M-W1 量不到。"""
        got = fgblock.m_w5(self._blocked(418.9))
        self.assertEqual((got["n"], got["max_min"], got["by_tool"]),
                         (1, 418.9, {"AskUserQuestion": 1}))

    def test_short_calls_and_calls_without_a_flying_agent_are_not_blocks(self) -> None:
        self.assertEqual(fgblock.m_w5(self._blocked(2.9))["n"], 0)
        self.assertEqual(fgblock.m_w5(self._blocked(30, agent=False))["n"], 0)

    def test_transition_counts_inflight_agents_and_relaunch_latency(self) -> None:
        old = _sess("old", [_acall(0, [_AGENT]), _asst(5), _asst(120)])
        new = _sess("new", [_acall(900, [{"id": "a2", "name": "Agent", "bg": True,
                                          "desc": "WP-A"}])])
        row = {"event": sv.EV_SESSION_SPAWNED, "ok": True, "sid": "old", "_at": _T0 + 60,
               "new_transcripts": ["new.jsonl"]}
        got = fgblock.m_w6([old, new], [row])
        self.assertEqual((got["events"], got["inflight_total"]), (1, 1))
        self.assertEqual(got["cut_relaunch"]["median_min"], 14.0)

    def test_stopped_agent_relaunch_latency_and_unrelaunched_is_none(self) -> None:
        stop = _acall(60, [{"id": "s1", "name": "TaskStop", "task_id": "bg1"}])
        recs = [_acall(0, [_AGENT]), _ares(1, ["a1"], bg_task="bg1"), stop,
                _acall(660, [{"id": "a2", "name": "Agent", "bg": True, "desc": "WP-A"}])]
        got = fgblock.m_w6([_sess("s", recs)], [])
        self.assertEqual(got["stopped_relaunch"]["median_min"], 10.0)
        self.assertEqual(fgblock.m_w6([_sess("s", recs[:3])], [])["stopped_relaunch"]["none"], 1)


class M_W2DedupTest(unittest.TestCase):
    def test_a_burst_of_notifications_for_one_return_is_one_wake(self) -> None:
        """WHY：12 則通知排隊後一次回來只重寫一次；逐則計數會把 4 次喚醒灌成 10 次。"""
        recs = [_asst(0, cr=200_000)] + [_user(90 * 60 + i, ok="task-notification", text="x")
                                         for i in range(3)] + [_asst(90 * 60 + 9, cc=300_000)]
        got, _f1 = sv.m_w2_f1([_sess("s", recs)])
        self.assertEqual((got["n"], got["tokens"]), (1, 300_000))


class M_S1HardLineTest(unittest.TestCase):
    def test_default_threshold_is_the_live_hard_line_not_a_retired_r1(self) -> None:
        from lib.sessionctl import switch  # noqa: PLC0415
        self.assertEqual(sv.hard_line(), switch.threshold(switch.HARD_CTX_KEY, None)[0])
        got = sv.m_s1([_sess("s", [_asst(0, cr=sv.hard_line() + 1), _turn(1)])], [])
        self.assertEqual(got["turn_ends_ge_hard"], 1)


class LoaderFieldsTest(unittest.TestCase):
    """loader 縮出的欄位要夠判準用（真逐字稿的記錄形狀）。"""

    def test_light_carries_calls_results_notices_and_interrupts(self) -> None:
        from lib.wastecensus import supervision_load as sl  # noqa: PLC0415
        ts = "2026-12-05T00:00:00Z"
        note = ("<task-notification>\n<task-id>tk1</task-id>\n<tool-use-id>toolu_A</tool-use-id>\n"
                "<status>killed</status>\n</task-notification>")
        use = {"type": "assistant", "timestamp": ts, "message": {"model": "m", "content": [
            {"type": "tool_use", "id": "toolu_A", "name": "PowerShell", "input": {
                "command": "python tools/sessionctl.py watch --sid x", "run_in_background": True}},
            {"type": "tool_use", "id": "toolu_B", "name": "Agent",
             "input": {"description": "WP"}}]}}
        calls = sl.light(use)["calls"]
        self.assertEqual([(c["bg"], c["watch"], c["desc"]) for c in calls],
                         [(True, True, ""), (False, False, "WP")])
        queued = sl.light({"type": "attachment", "timestamp": ts, "attachment": {
            "type": "queued_command", "prompt": note}})
        self.assertEqual(queued["notif"][0]["status"], "killed")
        enq = sl.light({"type": "queue-operation", "operation": "enqueue", "timestamp": ts,
                        "content": note})
        self.assertEqual(enq["notif"][0]["tool_use_id"], "toolu_A")
        res = sl.light({"type": "user", "timestamp": ts,
                        "toolUseResult": {"backgroundTaskId": "t9"},
                        "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_A",
                                                 "content": "ok"}]}})
        self.assertEqual((res["result_ids"], res["bg_task"]), (["toolu_A"], "t9"))
        intr = sl.light({"type": "user", "timestamp": ts, "message": {"content": [
            {"type": "text", "text": "[Request interrupted by user for tool use]"}]}})
        self.assertTrue(intr["interrupt"])


class CliTest(unittest.TestCase):
    def test_cli_prints_every_metric_and_writes_nothing_into_the_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "proj"
            base.mkdir()
            (base / "s1.jsonl").write_text(json.dumps({
                "type": "assistant", "timestamp": "2026-11-16T01:00:00Z", "entrypoint": "cli",
                "message": {"model": "m", "content": [], "usage": {"input_tokens": 1}}}) + "\n",
                encoding="utf-8")
            (tmp / "ho").mkdir()
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
            before = sorted(p.name for p in _REPO.iterdir())
            r = subprocess.run(
                [sys.executable, str(_PROBE), "--base", str(base), "--since-days", "36500",
                 "--supervision-metrics", "--trace-file", str(tmp / "none.jsonl"),
                 "--handoff-dir", str(tmp / "ho")],
                capture_output=True, env=env, cwd=str(tmp), timeout=120)
            text = r.stdout.decode("utf-8")
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            for tag in ("M-W1a", "M-W1b", "M-W2", "M-W3", "M-W4", "M-W5", "M-W6", "M-F1", "M-F2",
                        "M-F3", "M-S1", "M-S2", "M-S3"):
                self.assertIn(tag, text)
            self.assertNotIn("R1", text, "R1 已退役，表頭與 M-S1 一律硬線口徑")
            self.assertIn("硬線=", text)
            self.assertIn(sv.NO_DATA, text)
            self.assertEqual(sorted(p.name for p in _REPO.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
