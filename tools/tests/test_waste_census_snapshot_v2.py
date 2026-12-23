"""母體快照 schema v2＋邊界換手重放的驗收（AutoSwitch AS-0b；TCS-AutoSwitch REQ-AS-14、
REQ-SUP-05／06、E2E-AS-01／20、E2E-SUP-04）。

期望值一律對**凍結 fixture** 斷言（本檔旁 fixtures 的 autoswitch 子目錄）：快照＋痕跡快照＋金標＝
2026-12-05 於本機對 2026-11-21～12-05 真逐字稿一次傾印；不隨 14 天窗口漂移。重新凍結（只在改了
判準、且要把差異入帳時）：在本機以同一組旗標重跑 `--dump-population`，並把四條命令的輸出覆寫進
金標，差異原因寫進入帳列——不准為了湊 Architect 數字改口徑。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from _temp_scope import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.wastecensus import boundary_replay, popv2, report  # noqa: E402
from lib.wastecensus import supervision as sv  # noqa: E402

_FX = _REPO / "tools" / "tests" / "fixtures" / "autoswitch"
_PROBE = _REPO / "tools" / "probe" / "waste_census.py"
_POP = _FX / "population-20261205.json"
_NOW = "2026-12-05T00:00:00+08:00"
_COMMON = ["--population", str(_POP), "--since-days", "14", "--now", _NOW]
_MIN_SID = "aaaa1111-2222-3333-4444-555555555555"
_ALLOWED = {"ts", "type", "uuid", "msg_id", "sidechain", "usage", "tools", "result_for", "queue_op",
            "queue_notif", "attachment_type", "compact_boundary", "synthetic", "interrupt",
            "human_prompt", "k1_marker", "origin", "subtype", "meta", "tool_result", "textlen",
            "bg_task", "pending", "hook_event", "killed", "notifs", "voice", "watching",
            "model"}  # model＝模型名（讀價係數輸入，非內容；CT-0）
_TOOL_KEYS = {"name", "id", "bg", "watch", "desc_h", "task_id"}


def _clean_env(trace_dir: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOSDD_")}
    return {**env, "AUTOSDD_TRACE_DIR": str(trace_dir), "PYTHONUTF8": "1"}


def _gold() -> dict:
    return json.loads((_FX / "population-20261205.golden.json").read_text(encoding="utf-8"))


class _Fixture(unittest.TestCase):
    """每個案例一份痕跡暫存目錄（把凍結痕跡複製進去、以 AUTOSDD_TRACE_DIR 指向）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="as0b-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.traces = self.tmp / "traces"
        self.traces.mkdir()
        shutil.copy(_FX / "traces-20261205.jsonl", self.traces / "autosdd_session_switch.jsonl")
        self.env = _clean_env(self.traces)

    def probe(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(_PROBE), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env or self.env, timeout=600, cwd=str(self.tmp))

    def inproc(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out),
              contextlib.redirect_stderr(err)):
            for key in [k for k in os.environ if k.startswith("AUTOSDD_") and k not in self.env]:
                del os.environ[key]  # patch.dict 離開時整批還原
            rc = report.main(list(args))
        return rc, out.getvalue(), err.getvalue()


class SwitchMetricsOnFrozenSnapshotTest(_Fixture):
    """E2E-AS-20 命令 A：`--switch-metrics --population`（真行程）。"""

    def test_output_equals_golden_and_k5_is_split(self) -> None:
        done = self.probe("--switch-metrics", *_COMMON)
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertEqual(done.stdout, _gold()["A"])
        nums = {k: [int(x.replace(",", "")) for x in v] for k, v in {
            key: re.search(rf"{key} [^：]+：(\d+) 次[^／]*／([\d,]+) 單位", done.stdout).groups()
            for key in ("M-K5", "M-K5a", "M-K5b")}.items()}
        self.assertGreater(nums["M-K5a"][1], 0)
        self.assertGreater(nums["M-K5b"][1], 0)
        self.assertEqual([nums["M-K5a"][i] + nums["M-K5b"][i] for i in (0, 1)], nums["M-K5"])
        self.assertIn("子代理 waitfor", done.stdout)

    def test_k6_counts_only_spawns_inside_the_fourteen_day_window(self) -> None:
        done = self.probe("--switch-metrics", *_COMMON)
        self.assertIn("M-K6 換手 5 次", done.stdout)  # 全史 24 次不得混入
        every = [json.loads(x) for x in (_FX / "traces-20261205.jsonl").read_text(
            encoding="utf-8").splitlines()]
        ok = [r for r in every if r.get("event") == "session_switch_spawned" and r.get("ok")]
        self.assertEqual(len(ok), 5)

    def test_summary_header_has_no_retired_r1_wording(self) -> None:
        for flag in ("--switch-metrics", "--supervision-metrics"):
            rc, out, err = self.inproc(flag, *_COMMON)
            self.assertEqual(rc, 0, msg=err)
            self.assertNotIn("R1", out)

    def test_snapshot_without_ctl_is_rc_2_and_never_reads_the_local_handoff_dir(self) -> None:
        pop = json.loads(_POP.read_text(encoding="utf-8"))
        del pop["ctl"]
        broken = self.tmp / "no-ctl.json"
        broken.write_text(json.dumps(pop), encoding="utf-8")
        decoy = self.tmp / "handoff"
        decoy.mkdir()
        (decoy / f"{_MIN_SID}_20261205T000000Z.md").write_text("x", encoding="utf-8")
        done = self.probe("--switch-metrics", "--population", str(broken), "--now", _NOW,
                          "--handoff-dir", str(decoy))
        self.assertEqual(done.returncode, 2)
        self.assertIn("快照缺 ctl", done.stderr)
        self.assertEqual(done.stdout, "")  # 沒有退回讀本機交接包


class SupervisionOnFrozenSnapshotTest(_Fixture):
    """E2E-AS-20 命令 B、E2E-SUP-04：`--supervision-metrics --population`。"""

    def test_output_equals_golden(self) -> None:
        done = self.probe("--supervision-metrics", *_COMMON)
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertEqual(done.stdout, _gold()["B"])

    def test_w_metrics_match_the_architect_baselines(self) -> None:
        out = _gold()["B"]
        self.assertRegex(out, r"M-W1a .*?：0 筆合計 0\.0 小時；>30 分 0 筆")  # 回歸鎖
        self.assertIn("M-W2 背景叫醒冷重寫（同一次喚醒只算一次）：4 次／1,610,041 tok", out)
        self.assertIn("M-W5 前景阻塞（非背景呼叫 ≥3 分且有背景子代理在飛）：1 筆合計 418.9 分", out)
        self.assertRegex(out, r"M-W6 轉場：\d+ 件 \{'spawn': \d+, 'park': \d+\}")
        self.assertRegex(out, r"被停重派延遲 \{'n': [1-9]")  # 至少一筆可判的重派延遲

    def test_65389f03_wall_stop_is_classified_as_quota_wall(self) -> None:
        pop = json.loads(_POP.read_text(encoding="utf-8"))
        sess = next(s for s in popv2.light_sessions(pop) if s["sid"].startswith("65389f03"))
        stamp = datetime.fromisoformat("2026-11-21T17:53:35+08:00").timestamp()
        hit = [e for e in sv.stop_events(sess["recs"]) if abs(e["t"] - stamp) < 1.5]
        self.assertTrue(hit)
        self.assertEqual({e["end"] for e in hit}, {"wall"})

    def test_old_usage_only_snapshot_is_rc_2(self) -> None:
        old = self.tmp / "v1.json"
        old.write_text(json.dumps({"schema": "autosdd.wastecensus.population/1", "since_days": 14,
                                   "main": [], "sub": []}), encoding="utf-8")
        for flag in ("--supervision-metrics", "--replay-switch-boundary"):
            done = self.probe(flag, "--population", str(old), "--now", _NOW)
            self.assertEqual(done.returncode, 2, msg=flag)
            self.assertIn("快照缺欄，請重新 --dump-population", done.stderr)
            self.assertEqual(done.stdout, "")

    def test_unparsable_time_anchor_fails_loud_instead_of_using_the_wall_clock(self) -> None:
        rc, out, err = self.inproc("--supervision-metrics", "--population", str(_POP),
                                   "--now", "明天")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("時間錨解析失敗", err)


class MinimalTranscriptTest(_Fixture):
    """E2E-AS-20 命令 C：`--switch-metrics --base <含最小逐字稿的 projects>`（M-C2′）。"""

    def setUp(self) -> None:
        super().setUp()
        self.proj = self.tmp / "projects"
        self.proj.mkdir()
        shutil.copy(_FX / "min-transcript-20261205.jsonl", self.proj / f"{_MIN_SID}.jsonl")
        self.empty = self.tmp / "empty"
        self.empty.mkdir()
        self.env = _clean_env(self.empty)

    def test_command_c_equals_golden_and_excludes_own_pack_and_sidecars(self) -> None:
        done = self.probe("--switch-metrics", "--base", str(self.proj), "--since-days", "14",
                          "--now", _NOW)
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertEqual(done.stdout, _gold()["C"])
        self.assertIn("M-C2′ 第一小時回頭讀舊資料（排除本包／本包 sidecar／"
                      "dispatch sidecar）中位 1（舊口徑含必讀 4）、非零 1", done.stdout)

    def test_live_and_snapshot_replays_are_identical_on_the_same_window(self) -> None:
        snap = self.tmp / "min-pop.json"
        args = ["--base", str(self.proj), "--since-days", "14", "--now", _NOW]
        rc, _, err = self.inproc(*args, "--dump-population", str(snap), "--handoff-dir",
                                 str(self.empty))
        self.assertEqual(rc, 0, msg=err)
        for flag in ("--replay-switch-boundary", "--supervision-metrics"):
            live = self.inproc(flag, *args, "--handoff-dir", str(self.empty))
            fromsnap = self.inproc(flag, "--population", str(snap), "--since-days", "14",
                                   "--now", _NOW)
            self.assertEqual(live[0], 0, msg=live[2])
            # 讀檔路徑相依：快照不存，只有即時模式量得到
            drop = re.compile(r"^   M-C[12] .*\n", re.M)
            self.assertEqual(drop.sub("", live[1]), drop.sub("", fromsnap[1]), msg=flag)


class WallClockIndependenceTest(_Fixture):
    """E2E-AS-20 防漂移：行程內 `time.time` 往後偏移 400 天，輸出逐位相同（不改系統日期）。"""

    def _both(self) -> list[str]:
        return [self.inproc(flag, *_COMMON)[1] for flag in ("--switch-metrics",
                                                            "--supervision-metrics",
                                                            "--replay-switch-boundary")]

    def test_a_b_and_boundary_do_not_move_with_the_wall_clock(self) -> None:
        base = self._both()
        real = time.time
        with mock.patch("time.time", side_effect=lambda: real() + 400 * 86400):
            shifted = self._both()
        self.assertEqual(base, shifted)
        self.assertTrue(all(base))

    def test_negative_control_the_live_mode_without_anchor_does_move(self) -> None:
        proj = self.tmp / "projects"
        proj.mkdir()
        shutil.copy(_FX / "min-transcript-20261205.jsonl", proj / f"{_MIN_SID}.jsonl")
        args = ["--supervision-metrics", "--base", str(proj), "--since-days", "14",
                "--handoff-dir", str(self.tmp)]
        base = self.inproc(*args)[1]
        real = time.time
        with mock.patch("time.time", side_effect=lambda: real() + 400 * 86400):
            shifted = self.inproc(*args)[1]
        self.assertNotEqual(base, shifted)  # 載具對牆鐘敏感：上一案「逐位相同」不是因為測不到


class BoundaryReplayTest(_Fixture):
    """E2E-AS-01：`--replay-switch-boundary` 對凍結快照（判準＝`switchplan.decide`）。"""

    # 報表刻意印「操作員本地時間＋明確 offset」（`boundary_replay._stamp`）；黃金檔是在 UTC+8 錄的。
    # 本地時區是行程環境輸入，所以逐案以子行程注入 POSIX 形時區（CRT 與 glibc／BSD 皆認，不依賴
    # 只有 POSIX 才有的 `time.tzset`），產品輸出不改。
    _ZONE_UTC8 = {"TZ": "CST-8"}

    def test_safe_boundary_equals_golden_in_a_real_process(self) -> None:
        done = self.probe("--replay-switch-boundary", "--q", "2", "--boundary", "safe", *_COMMON,
                          env={**self.env, **self._ZONE_UTC8})
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertEqual(done.stdout, _gold()["boundary"]["safe"])

    def test_human_and_round_equal_golden(self) -> None:
        for kind in ("human", "round"):
            done = self.probe("--replay-switch-boundary", "--q", "2", "--boundary", kind,
                              *_COMMON, env={**self.env, **self._ZONE_UTC8})
            self.assertEqual(done.returncode, 0, msg=done.stderr)
            self.assertEqual(done.stdout, _gold()["boundary"][kind], msg=kind)

    def test_the_printed_offset_follows_the_process_zone_not_the_golden(self) -> None:
        """產品輸出確實隨本地時區而變（上面三案要注入時區的理由）：UTC 行程印 +00:00。"""
        done = self.probe("--replay-switch-boundary", "--q", "2", "--boundary", "safe", *_COMMON,
                          env={**self.env, "TZ": "UTC0"})
        self.assertEqual(done.returncode, 0, msg=done.stderr)
        self.assertIn("+00:00", done.stdout)
        self.assertNotIn("+08:00", done.stdout)

    def test_current_mechanism_never_switches_and_e58a7f3a_is_due_before_its_pack(self) -> None:
        out = self.tmp / "b.json"
        rc, _, err = self.inproc("--replay-switch-boundary", "--boundary", "safe", *_COMMON,
                                 "--out", str(out))
        self.assertEqual(rc, 0, msg=err)
        got = json.loads(out.read_text(encoding="utf-8"))["replay_switch_boundary"]["safe"]
        self.assertEqual(got["hard_switches"], 0)  # 現行機制換手＝0 次
        row = next(r for r in got["rows"] if r["sid"].startswith("e58a7f3a"))
        pack = datetime.fromisoformat("2026-11-30T23:06:48+08:00").timestamp()
        self.assertLess(row["due"]["t"], pack)
        self.assertTrue(row["due_before_pack"])
        switched = [r for r in got["rows"] if r["switch"]]
        self.assertTrue(switched)
        self.assertTrue(all(r["switch"]["ctx"] > 0 and r["switch"]["t"] >= r["due"]["t"]
                            for r in switched))

    def test_safe_boundary_waits_for_inflight_agents_while_round_does_not(self) -> None:
        safe = json.loads(self._out("safe").read_text(encoding="utf-8"))
        rnd = json.loads(self._out("round").read_text(encoding="utf-8"))
        s_rows = {r["sid"]: r for r in safe["replay_switch_boundary"]["safe"]["rows"]}
        r_rows = {r["sid"]: r for r in rnd["replay_switch_boundary"]["round"]["rows"]}
        delayed = [sid for sid, r in s_rows.items() if r["due"]["agents"] > 0]
        self.assertTrue(delayed)
        for sid in delayed:
            self.assertGreater(s_rows[sid]["switch"]["t"], r_rows[sid]["switch"]["t"])
            self.assertEqual(r_rows[sid]["switch"]["t"], r_rows[sid]["due"]["t"])

    def _out(self, kind: str) -> Path:
        out = self.tmp / f"{kind}.json"
        self.inproc("--replay-switch-boundary", "--boundary", kind, *_COMMON, "--out", str(out))
        return out

    def test_unknown_boundary_kind_is_rc_2(self) -> None:
        rc, out, err = self.inproc("--replay-switch-boundary", "--boundary", "soon", *_COMMON)
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("--boundary", err)

    def test_the_replay_consumes_decide_instead_of_copying_the_thresholds(self) -> None:
        text = (_REPO / "tools/lib/wastecensus/boundary_replay.py").read_text(encoding="utf-8")
        for needle in ("switchplan import", "decide(", "premium._step", "costmodel.boundary_due"):
            self.assertIn(needle, text)
        for literal in ("480_000", "480000", "150_000", "150000", "1_440_000"):
            hits = [ln for ln in text.splitlines() if literal in ln]
            self.assertEqual([], hits)  # 門檻只住 costmodel
        self.assertEqual(boundary_replay.KINDS, ("human", "safe", "round"))


class FrozenFixturesAreContentFreeTest(unittest.TestCase):
    """REQ-AS-14：快照只留判準欄位；不含訊息文字、tool_input、指令、路徑、email。"""

    def test_population_records_use_only_the_listed_fields(self) -> None:
        pop = json.loads(_POP.read_text(encoding="utf-8"))
        self.assertEqual(pop["population_schema"], 2)
        self.assertEqual(pop["dumped_at"][:10], "2026-12-04")  # 2026-12-05T00:00+08:00 的 UTC
        for sess in pop["sessions"]:
            for rec in sess["records"]:
                self.assertLessEqual(set(rec) - _ALLOWED, set(), msg=rec)
                for tool in rec.get("tools", ()):
                    self.assertLessEqual(set(tool) - _TOOL_KEYS, set())
        self.assertIn("ctl", pop)
        self.assertTrue(all("pkg" not in p and "why" not in p for p in pop["ctl"]["parks"]))

    def test_no_path_email_or_account_name_in_any_frozen_file(self) -> None:
        patterns = [r"[A-Za-z]:\\\\", r"/Users/", r"/home/", r"wuwei", r"@[\w-]+\.", r"https?://",
                    r"\.jsonl\b", r"\.md\b", r"\.py\b"]
        for name in ("population-20261205.json", "traces-20261205.jsonl", "sup01-4a45bc75.json"):
            raw = (_FX / name).read_text(encoding="utf-8")
            for pat in patterns:
                hit = [m.group(0) for m in re.finditer(pat, raw)]
                if name == "traces-20261205.jsonl" and pat in (r"\.jsonl\b", r"\.md\b"):
                    continue  # 痕跡列的 new_transcripts／handoff 只剩檔名（不是路徑）
                self.assertEqual(hit, [], msg=f"{name}: {pat}")

    def test_sup01_slice_is_a_v2_snapshot_with_the_agent_timestamps(self) -> None:
        got = json.loads((_FX / "sup01-4a45bc75.json").read_text(encoding="utf-8"))
        self.assertEqual(got["population_schema"], 2)
        recs = got["sessions"][0]["records"]
        stamps = [datetime.fromisoformat(r["ts"]).timestamp() for r in recs]
        lo = datetime.fromisoformat("2026-11-20T10:47:40+08:00").timestamp()
        hi = datetime.fromisoformat("2026-11-20T10:47:47+08:00").timestamp()
        self.assertTrue(recs and all(lo <= t <= hi for t in stamps))
        self.assertTrue(got["agents"])
        self.assertEqual(len(popv2.light_sessions(got)[0]["recs"]), len(recs))


class EncodeDecodeKeepsTheJudgementInputsTest(unittest.TestCase):
    """編碼去內容、解碼補替身後，判準看的欄位不變（字樣開頭／關鍵詞，而非整段文字）。"""

    def _lt(self, raw: dict) -> dict:
        from lib.wastecensus import ctl_load  # noqa: PLC0415
        return ctl_load.light(raw)

    def test_stop_voice_notification_and_human_prompt_survive_the_round_trip(self) -> None:
        stop = {"type": "attachment", "timestamp": "2026-12-01T00:00:00Z", "attachment": {
            "type": "hook_system_message", "hookEvent": "Stop",
            "content": f"{sv.STOP_VOICE} 2 支背景代理由監督程序看管中"}}
        note = ("<task-notification><tool-use-id>t1</tool-use-id><task-id>k1</task-id>"
                "<status>killed</status></task-notification>")
        queued = {"type": "queue-operation", "operation": "enqueue",
                  "timestamp": "2026-12-01T00:00:01Z", "content": note}
        human = {"type": "user", "timestamp": "2026-12-01T00:00:02Z", "origin": {"kind": "human"},
                 "message": {"content": "秘密提示文字不得入快照"}}
        for raw in (stop, queued, human):
            light = self._lt(raw)
            snap = popv2.encode(raw, light)
            self.assertNotIn("秘密", json.dumps(snap, ensure_ascii=False))
            back = popv2.decode(snap)
            self.assertEqual(back["t"], light["t"])
            self.assertEqual(back["type"], light["type"])
        back_stop = popv2.decode(popv2.encode(stop, self._lt(stop)))
        self.assertIn(sv.STOP_VOICE, back_stop["content"])
        self.assertIn("看管中", back_stop["content"])
        self.assertEqual(sv._voice_kind(back_stop["content"]), "agent")  # noqa: SLF001
        back_q = popv2.decode(popv2.encode(queued, self._lt(queued)))
        self.assertEqual(back_q["notif"], self._lt(queued)["notif"])
        back_h = popv2.decode(popv2.encode(human, self._lt(human)))
        self.assertTrue(sv.is_human(back_h))


if __name__ == "__main__":
    unittest.main()
