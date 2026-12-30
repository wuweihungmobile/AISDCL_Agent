"""舊視窗有條件自動關閉（DES §7.1；TCS REQ-WP-54～59、98、101／AT-WP-70～78、85～89／MU-WP-20～24、
28～30、34）。

全用注入縫：假 api（假行程樹）、假排程器、假登記檔目錄、tmp 痕跡目錄；**不碰真行程、不起真排程**
（真行程樹與真沙盒視窗另由 `tests/test_sessionctl_oldwin_real.py` 與 RealVerify 的 RV-WP52～54
負責）。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import unittest
import unittest.mock
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

from _bounded_wait import wait_for_exit, wait_until  # noqa: E402

from lib.sessionctl import (  # noqa: E402
    handoff,
    oldwin,
    oldwin_park,
    oldwin_sched,
    park,
    park_cli,
    procstop,
    rosterscan,
    winproc,
)

NOW = datetime(2026, 11, 19, 12, 0, 0, tzinfo=UTC)
#: REQ-QW-47：本檔每個測試 sid 都含這個標記
#: （真 `~/.autosdd/traces/oldwin/events.jsonl` 若出現它＝測試漏圍籬）
OLDWIN_TEST_SID_MARK = "oldwintest01"
OLD = f"d4ed2654-9181-4df1-a6e6-{OLDWIN_TEST_SID_MARK}"
NEW = f"c3d4e5f6-0000-4000-8000-{OLDWIN_TEST_SID_MARK}"
PID = 15660
FT = winproc.epoch_to_filetime(NOW.timestamp() - 7200)  # 舊視窗兩小時前建立


def _iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def _human(minutes_ago: float, text: str = "繼續") -> dict:
    return {
        "type": "user",
        "timestamp": _iso(minutes_ago),
        "origin": {"kind": "human"},
        "message": {"role": "user", "content": text},
    }


def _bg_call(tid: str, command: str, minutes_ago: float = 20) -> dict:
    return {
        "type": "assistant",
        "timestamp": _iso(minutes_ago),
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": tid,
                    "name": "PowerShell",
                    "input": {"command": command, "run_in_background": True},
                }
            ]
        },
    }


def _done(tid: str) -> dict:
    return {
        "type": "queue-operation",
        "timestamp": _iso(5),
        "content": (
            f"<task-notification>\n<tool-use-id>{tid}</tool-use-id>\n"
            "<status>completed</status>\n"
        ),
    }


def setUpModule() -> None:
    """本檔驗的是 park 到點之後的邏輯，前提是原主視窗還活著（NMA P4，OI-20261229-003；
    「視窗不在就不開」另有專測，住 test_sessionctl_lost_window.py）。"""
    from unittest import mock as _mock

    alive = _mock.patch("lib.sessionctl.no_main_window.window_alive", return_value=True)
    alive.start()
    unittest.addModuleCleanup(alive.stop)

class FakeApi:
    """假行程表：`procs[pid] = {created, image, ppid, alive}`。handle 綁在 open 當下那個行程物件上
    （模擬真 handle：之後 pid 被換成別的行程，handle 指的仍是原行程）。`hook` 在 snapshot 時觸發一次
    （＝判準與第一個終止之間的注入點）。"""

    def __init__(self, procs, *, hook=None, ancestors=()) -> None:
        self.procs, self.hook, self._anc = procs, hook, set(ancestors)
        self.handles: dict[int, tuple[int, dict]] = {}
        self.terminated: list[int] = []
        self.intent_seen_at_first_terminate: bool | None = None

    def open(self, pid):
        rec = self.procs.get(pid)
        if rec is None or not rec["alive"]:
            return None
        self.handles[len(self.handles) + 1000] = (pid, rec)
        return len(self.handles) + 999

    def created(self, handle):
        return self.handles[handle][1]["created"]

    def image(self, handle):
        return self.handles[handle][1]["image"]

    def terminate(self, handle):
        if self.intent_seen_at_first_terminate is None:
            self.intent_seen_at_first_terminate = bool(oldwin.events("oldwin_close_intent"))
        pid, rec = self.handles[handle]
        rec["alive"] = False
        self.terminated.append(pid)
        return True

    def running(self, handle):
        return self.handles[handle][1]["alive"]

    def close(self, handle):
        return None

    def snapshot(self):
        if self.hook is not None:
            hook, self.hook = self.hook, None
            hook()
        return [(p, r["ppid"]) for p, r in self.procs.items() if r["alive"]]

    def ancestors(self, pid):
        return set(self._anc)


def _tree(**over) -> dict:
    """父 100（claude.exe）＋2 子（101、102）＋孫 104（101 的子）＋103（parent 同為 100、
    但建立時刻早於父）。"""

    def proc(pid, ppid, created, image="claude.exe"):
        return {"created": created, "image": image, "ppid": ppid, "alive": True}

    procs = {
        PID: proc(PID, 1, FT),
        101: proc(101, PID, FT + 10, "powershell.exe"),
        102: proc(102, PID, FT + 20, "node.exe"),
        104: proc(104, 101, FT + 30, "sleep.exe"),
        103: proc(103, PID, FT - 5, "unrelated.exe"),
    }
    procs.update(over)
    return procs


class Base(unittest.TestCase):
    """每個測試一套 tmp 世界：登記檔目錄、逐字稿、交接包、痕跡目錄。"""

    status, entrypoint, human_minutes = "idle", "cli", 10.0

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="oldwin-")
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name)
        for name in ("sessions", "projects", "handoff", "trace"):
            (self.dir / name).mkdir()
        patcher = unittest.mock.patch.dict(
            os.environ, {"AUTOSDD_TRACE_DIR": str(self.dir / "trace")}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # REQ-QW-47 圍籬：痕跡目錄必為 tmp（寫入全落 tmp，不污染真 ~/.autosdd/traces/oldwin）
        self.assertEqual(Path(os.environ["AUTOSDD_TRACE_DIR"]).parent, self.dir)
        self.env = {"AUTOSDD_HANDOFF_DIR": str(self.dir / "handoff")}
        self.pkg = self.dir / "handoff" / f"{OLD}_20261119T110000Z.md"
        self.pkg.write_text(f"sid={OLD}\n", encoding="utf-8")
        self.set_ack(True)
        self.registry()
        self.write_transcript(OLD, [_human(self.human_minutes)])
        self.write_transcript(NEW, [{"type": "assistant", "timestamp": _iso(1)}])

    # ---- 世界的各個旋鈕 ----
    def set_ack(self, on: bool) -> None:
        ack = self.pkg.with_suffix(".ack")
        ack.write_text(f"acked {_iso(2)} sid={NEW}\n", encoding="utf-8") if on else ack.unlink(
            missing_ok=True
        )

    def registry(self, **over) -> None:
        row = {
            "pid": PID,
            "sessionId": OLD,
            "procStart": FT,
            "entrypoint": self.entrypoint,
            "status": self.status,
            "cwd": "sandbox-x",
        }
        row.update(over)
        row = {k: v for k, v in row.items() if v is not None}
        (self.dir / "sessions" / f"{PID}.json").write_text(json.dumps(row), encoding="utf-8")

    def write_transcript(self, sid: str, recs: list[dict], append: bool = False) -> Path:
        path = self.dir / "projects" / f"{sid}.jsonl"
        with path.open("a" if append else "w", encoding="utf-8", newline="\n") as handle:
            handle.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in recs)
        return path

    def kw(self, **over) -> dict:
        base = {
            "env": self.env,
            "now": NOW,
            "sessions_dir": self.dir / "sessions",
            "projects_dir": self.dir / "projects",
            "platform_name": "win32",
            "created_of": lambda pid: FT,
            "roster_running": lambda *a, **k: [],
            "children_of": lambda pid: [],  # 不給就會去查本機真行程表：PID 撞號或查詢逾時即紅
        }
        base.update(over)
        return base

    def eligible(self, **over) -> dict:
        return oldwin.eligible(OLD, self.pkg, new_sid=NEW, **self.kw(**over))

    def close(self, api=None, schedule=None, **over) -> dict:
        sched_calls: list = []

        def fake_schedule(old, new, pkg, when, **_kw):
            sched_calls.append(when)
            return 0, f"NextRunTime={len(sched_calls)}"

        self.sched_calls = sched_calls
        return oldwin.close_if_eligible(
            OLD,
            NEW,
            self.pkg,
            api=api or FakeApi(_tree()),
            self_pid=999,
            schedule=schedule or fake_schedule,
            sleep=lambda s: None,
            wait=0.2,
            **self.kw(**over),
        )


def _assistant(minutes_ago: float) -> dict:
    return {"type": "assistant", "timestamp": _iso(minutes_ago),
            "message": {"content": [{"type": "text", "text": "x"}]}}


class R217FiveConditionsTest(Base):
    def test_at_wp_72_every_condition_flips_the_verdict_and_names_itself(self) -> None:
        """MU-WP-21：拿掉任何一條都會有一格翻不動。①procStart 差 1／只剩 CIM；②busy／有 running
        子代理；
        ③最後真人記錄 4 分前；④無 .ack／有 .ack 但新 sid 無 assistant 記錄；⑤darwin。"""
        self.assertTrue(self.eligible()["ok"], "對照組：五條件全成立")
        cases = [
            (1, {"created_of": lambda pid: FT + 1}),  # ① procStart 差 1（100ns）
            (1, {"created_of": lambda pid: None}),  # ① 只有 CIM 可用（取不到 GetProcessTimes）
            (2, {"roster_running": lambda *a, **k: [{"id": "a1"}]}),  # ② 名冊有 running 子代理
            (5, {"platform_name": "darwin"}),  # ⑤
        ]
        for cond, over in cases:
            res = self.eligible(**over)
            self.assertEqual((res["ok"], res["cond"]), (False, cond), over)
        self.registry(status="busy")
        self.assertEqual(self.eligible()["cond"], 2)  # ② busy
        self.registry()
        self.write_transcript(OLD, [_human(4)])  # ③ 4 分前
        third = self.eligible()
        self.assertEqual((third["cond"], third["reason"]), (3, "recent_human_prompt"))
        self.assertAlmostEqual(third["retry_at"], (NOW - timedelta(minutes=4)).timestamp() + 360)
        self.write_transcript(
            OLD,
            [
                _human(6),
                {
                    "type": "user",
                    "timestamp": _iso(1),
                    "origin": {"kind": "human"},
                    "message": {"content": "<task-notification>\nx"},
                },
            ],
        )
        self.assertTrue(
            self.eligible()["ok"], "最後一筆是 task-notification 不算真人（6 分前那筆才算）"
        )
        self.set_ack(False)
        self.assertEqual(self.eligible()["cond"], 4)  # ④ 無 .ack
        self.set_ack(True)
        self.write_transcript(
            NEW, [{"type": "user", "timestamp": _iso(1), "message": {"content": "assistant"}}]
        )
        self.assertEqual(
            self.eligible()["cond"],
            4,
            "新 sid 逐字稿沒有 assistant 記錄（字面含 assistant 的 user 不算）",
        )

    def test_at_wp_72_same_sid_skips_condition_four(self) -> None:
        """park 同 sid 續跑：④ 是事後驗證（關閉後 `claude -r` 寫出新記錄），判準階段不查 .ack。"""
        self.set_ack(False)
        self.assertTrue(oldwin.eligible(OLD, self.pkg, same_sid=True, **self.kw())["ok"])

    def test_at_wp_87_condition_two_and_the_target_filter(self) -> None:
        """(a) 無 status 欄；(b) status＝waiting；(c) idle＋running 的 runlong 背景 shell；(d) 只有
        keepwarm 與
        watch shell；(e) entrypoint＝sdk-cli；(f) entrypoint 缺欄。MU-WP-30／34。"""
        self.registry(status=None)
        unmeasured = self.eligible(children_of=lambda pid: None)
        self.assertEqual(
            (unmeasured["ok"], unmeasured["cond"]), (False, 2), "(a) 缺欄不當 idle，量不到不關"
        )
        self.registry(status="waiting")
        busy_tree = [{"pid": 7, "name": "python.exe", "cmd": "python build.py"}]
        self.assertEqual(self.eligible(children_of=lambda pid: busy_tree)["cond"], 2,
                         "(b) waiting＋有工作子行程 ⇒ 不關")
        self.registry()
        runlong = "python tools/sessionctl.py runlong --out x.txt -- python -c pass"
        self.write_transcript(OLD, [_human(10), _bg_call("t1", runlong)])
        res = self.eligible()
        self.assertEqual((res["ok"], res["cond"]), (False, 2), "(c) 非保溫背景 shell 在跑")
        self.write_transcript(
            OLD,
            [
                _human(10),
                _bg_call("t2", "python tools/sessionctl.py keepwarm --sid x"),
                _bg_call("t3", "python tools/sessionctl.py watch --sid x"),
            ],
        )
        self.assertTrue(self.eligible()["ok"], "(d) 純保溫／監督 shell 不算忙")
        self.write_transcript(OLD, [_human(10), _bg_call("t1", runlong), _done("t1")])
        self.assertTrue(self.eligible()["ok"], "收到完成通知的背景 shell 不算 running")
        for entry in ("sdk-cli", None):
            self.registry(entrypoint=entry)
            res = self.eligible()
            self.assertEqual((res["ok"], res["cond"], res["terminal"]), (False, 1, True), entry)

    def test_oi015_status_shell_with_empty_process_tree_is_idle(self) -> None:
        """OI-20261218-015 WHY：登記檔 status=shell 會殘留（逐字稿無在跑 shell、名冊無代理），過去
        一律 not_idle ⇒ 重試到放棄、只能人手關。shell＋行程樹無存活非常駐子行程 ⇒ 可關；有子
        shell ⇒ 不關並列出 pid；busy 照舊不關；recheck 與 eligible 共用同一判準函式。"""
        self.registry(status="shell")
        resident = [{"pid": 1, "name": "conhost.exe"}, {"pid": 2, "name": "claude.exe"}]
        res = self.eligible(children_of=lambda pid: resident)
        self.assertTrue(res["ok"], res["reason"])
        self.assertTrue(res["evidence"][2]["status_shell_no_child"])
        live = resident + [{"pid": 77, "name": "pwsh.exe"}]
        res = self.eligible(children_of=lambda pid: live)
        self.assertEqual((res["ok"], res["cond"]), (False, 2))
        self.assertEqual(res["evidence"][2]["live_children"], [{"pid": 77, "name": "pwsh.exe"}])
        self.assertEqual(self.eligible(children_of=lambda pid: None)["cond"], 2, "量不到不關")
        self.registry(status="busy")
        asked: list = []
        self.assertEqual(self.eligible(children_of=lambda pid: asked.append(pid))["cond"], 2)
        self.assertEqual(asked, [], "busy 不查行程樹")
        self.registry(status="shell")
        snap = self.eligible(children_of=lambda pid: resident)["snap"]
        args = (OLD, self.pkg, snap)
        kw = {"sessions_dir": self.dir / "sessions", "created_of": lambda pid: FT}
        self.assertEqual(oldwin.recheck(*args, children_of=lambda pid: resident, **kw), "")
        self.assertEqual(
            oldwin.recheck(*args, children_of=lambda pid: live, **kw), "toctou_registry")

    def test_recheck_refuses_a_call_that_started_after_the_verdict(self) -> None:
        """WHY（複審 F5 n2）：判定後才發出、還沒回來的工具呼叫＝舊窗又在等人或在做事。"""
        res = self.eligible()
        self.assertTrue(res["ok"], res["reason"])
        args = (OLD, self.pkg, res["snap"])
        kw = {"sessions_dir": self.dir / "sessions", "created_of": lambda pid: FT}
        self.assertEqual(oldwin.recheck(*args, **kw), "")
        call = {"type": "tool_use", "id": "late", "name": "PowerShell", "input": {}}
        self.write_transcript(OLD, [{"type": "assistant", "timestamp": _iso(0),
                                     "message": {"content": [call]}}], append=True)
        self.assertEqual(oldwin.recheck(*args, **kw), "toctou_tool_pending")

    def test_req_ctl_64_waiting_and_unknown_status_close_only_when_proven_idle(self) -> None:
        """REQ-CTL-64（2026-12-18 10:48 真機：舊窗 waiting 三次 not_idle 放棄）：status 只當輔助。
        waiting／沒見過的值／缺欄：名冊與逐字稿無在跑項＋對話靜止超過安靜窗＋行程樹無工作子行程
        ⇒ 可關；任一不成立或量不到 ⇒ 不關。busy 照舊不關。"""
        for status in ("waiting", "someday-new-value", None):
            self.registry(status=status)
            res = self.eligible(children_of=lambda pid: [])
            self.assertTrue(res["ok"], (status, res["reason"]))
            self.assertEqual(self.eligible(children_of=lambda pid: None)["cond"], 2, "量不到不關")
            self.assertEqual(
                self.eligible(children_of=lambda pid: [], roster_running=lambda *a, **k: [{}])
                ["cond"], 2, "有執行中代理不關")
        self.registry(status="waiting")
        self.write_transcript(OLD, [_human(10), _assistant(1)])  # 1 分鐘前還在回話
        res = self.eligible(children_of=lambda pid: [])
        self.assertEqual((res["cond"], res["evidence"][2]["transcript_not_settled"]), (2, True))

    def test_req_ctl_64_supervision_only_shell_tree_is_not_work(self) -> None:
        """2026-12-18 10:45:42：舊窗子行程只有跑 `sessionctl.py watch` 的 cmd（OI-20261218-018）
        ⇒ 不算忙；同一外殼多掛一支別的命令 ⇒ 忙；沒有子行程的外殼 ⇒ 忙（量不出它在做什麼）。"""
        def proc(pid, name, cmd=""):
            return {"pid": pid, "name": name, "cmd": cmd}

        watch = proc(30, "python.exe", "python tools/sessionctl.py watch --sid x --stall-min 20")
        tree = {PID: [proc(10, "cmd.exe")], 10: [proc(11, "conhost.exe"), proc(20, "pwsh.exe")],
                20: [watch]}
        self.registry(status="waiting")
        look = lambda pid: tree.get(pid, [])  # noqa: E731
        self.assertTrue(self.eligible(children_of=look)["ok"])
        tree[20] = [watch, proc(31, "python.exe", "python tools/run_root_unittests.py")]
        self.assertEqual(self.eligible(children_of=look)["cond"], 2)
        tree[20] = []
        self.assertEqual(self.eligible(children_of=look)["cond"], 2)

    def test_oi015_child_processes_sees_a_real_child_of_this_process(self) -> None:
        """OI-20261218-015：預設列舉器對自己起的真子行程可見（只殺自己起的）。"""
        from _platform_helpers import spawn_stdlib_sleeper  # noqa: PLC0415

        kid = spawn_stdlib_sleeper(30, errors="replace")  # 基底直譯器（非 venv 啟動器）
        self.addCleanup(kid.wait)
        self.addCleanup(kid.kill)
        rows = procstop.child_processes(os.getpid())
        self.assertIsNotNone(rows)
        self.assertIn(kid.pid, [r["pid"] for r in rows])

    def test_the_off_switches_and_unattended_only_remind(self) -> None:
        """AT-WP-76／MU-WP-24：`AUTOSDD_OLDWIN_AUTOCLOSE_OFF`、模式 notify、`AUTOSDD_UNATTENDED`、
        非 Windows
        一律不關；只出提醒文字（舊視窗 pid）。"""
        for extra in (
            {"AUTOSDD_OLDWIN_AUTOCLOSE_OFF": "1"},
            {"AUTOSDD_SESSION_SWITCH_MODE": "notify"},
            {"AUTOSDD_UNATTENDED": "1"},
        ):
            api = FakeApi(_tree())
            res = self.close(api=api, env={**self.env, **extra})
            self.assertEqual((res["closed"], api.terminated), (False, []), extra)
        self.assertEqual(self.close(api=FakeApi(_tree()), platform_name="darwin")["closed"], False)
        lines = oldwin.reminder_lines(self.env, self.dir / "sessions", lambda pid: FT)
        self.assertEqual(len(lines), 1)
        self.assertIn(f"pid={PID}", lines[0])


class R217CloseProcedureTest(Base):
    def test_at_wp_73_kills_the_tree_leaf_first_and_only_real_descendants(self) -> None:
        """父＋2 子＋孫；另有一個 parent pid 相同但建立時刻早於父的行程。MU-WP-22：
        只砍父會讓孫殘留。
        只砍父與其真子孫、由葉往根、本體最後；`oldwin_close_intent` 一定先於任何終止動作寫入。"""
        api = FakeApi(_tree())
        res = self.close(api=api)
        self.assertTrue(res["closed"], res)
        self.assertEqual(sorted(api.terminated), sorted([PID, 101, 102, 104]))
        self.assertEqual(api.terminated[-1], PID, "本體最後")
        self.assertLess(api.terminated.index(104), api.terminated.index(101), "孫先於它的父")
        self.assertNotIn(103, api.terminated, "建立時刻早於父者只是碰巧同 parent pid")
        self.assertTrue(api.procs[103]["alive"])
        self.assertTrue(api.intent_seen_at_first_terminate, "intent 痕跡先於第一個終止動作")
        intent = oldwin.events("oldwin_close_intent")[0]
        self.assertEqual(
            (intent["pid"], intent["proc_start"], sorted(intent["descendants"])),
            (PID, FT, [101, 102, 104]),
        )
        self.assertIn("evidence", intent, "intent 帶五條件的證據")
        self.assertEqual(oldwin.events("oldwin_closed")[0]["handoff"], str(self.pkg))

    def test_at_wp_73_pid_reuse_is_defeated_by_working_through_the_handle(self) -> None:
        """MU-WP-23：驗證後、終止前把父 pid 換成另一個行程 ⇒ 砍的仍是原行程，新行程毫髮無傷。
        另一變體
        ：handle 上的建立時刻與登記檔 procStart 不符 ⇒ 中止、`oldwin_close_refused`、什麼都不砍。"""
        tree = _tree()
        newcomer = {"created": FT + 999, "image": "claude.exe", "ppid": 1, "alive": True}
        api = FakeApi(tree, hook=lambda: tree.__setitem__(PID, newcomer))
        self.assertTrue(self.close(api=api)["closed"])
        self.assertTrue(newcomer["alive"], "被換進來的行程不得被砍")
        mismatch = _tree()
        mismatch[PID]["created"] = FT + 1
        api2 = FakeApi(mismatch)
        res = self.close(api=api2)
        self.assertEqual(
            (res["closed"], api2.terminated, res["reason"]), (False, [], "procstart_mismatch")
        )
        self.assertTrue(oldwin.events("oldwin_close_refused"))

    def test_at_wp_74_guards_refuse_and_say_so(self) -> None:
        """映像名 python.exe／目標是呼叫者祖先／目標 sessionId＝呼叫者 sid／登記檔不存在 ⇒
        全部不關並寫
        `oldwin_close_refused`。"""
        python = _tree()
        python[PID]["image"] = "python.exe"
        cases = {
            "image_not_allowed": (FakeApi(python), {}),
            "target_is_caller_or_ancestor": (FakeApi(_tree(), ancestors=[PID]), {}),
        }
        for reason, (api, over) in cases.items():
            res = self.close(api=api, **over)
            self.assertEqual((res["closed"], res["reason"], api.terminated), (False, reason, []))
        self.write_transcript(OLD, [_human(10), {"type": "assistant", "timestamp": _iso(9)}])
        same = oldwin.close_if_eligible(
            OLD, OLD, self.pkg, api=FakeApi(_tree()), self_pid=999, **self.kw()
        )
        self.assertEqual((same["closed"], same["reason"]), (False, "target_is_caller_session"))
        (self.dir / "sessions" / f"{PID}.json").unlink()
        api = FakeApi(_tree())
        gone = self.close(api=api)
        self.assertEqual(
            (gone["closed"], api.terminated, gone["reason"]), (False, [], "identity_unverified")
        )
        self.assertGreaterEqual(len(oldwin.events("oldwin_close_refused")), 4)

    def test_at_wp_86_toctou_each_change_between_judgement_and_kill_aborts(self) -> None:
        """MU-WP-29：登記檔 status 改 busy／逐字稿追加真人 user 記錄／追加
        run_in_background／否決檔出現
        ⇒ 四格皆中止、TerminateProcess 呼叫 0 次、`oldwin_close_refused(reason=toctou_<項>)`，
        且重試計數
        ＋1；無變化的對照組照常關閉。"""
        runlong = "python tools/sessionctl.py runlong --out x -- y"
        injections = {
            "toctou_registry": lambda: self.registry(status="busy"),
            "toctou_prompt": lambda: self.write_transcript(
                OLD, [_human(0.1, "等一下")], append=True
            ),
            "toctou_bg": lambda: self.write_transcript(
                OLD, [_bg_call("tx", runlong, 0.1)], append=True
            ),
            "toctou_veto": lambda: (
                oldwin.record_keep_veto(OLD, "x", self.env, NOW) or self.fail("否決檔沒寫出來")
            ),
        }
        self.pkg.with_suffix(".sealed").write_text(NOW.isoformat(), encoding="utf-8")
        for reason, inject in injections.items():
            with self.subTest(reason):
                self.setUp()
                self.pkg.with_suffix(".sealed").write_text(NOW.isoformat(), encoding="utf-8")
                api = FakeApi(_tree(), hook=inject)
                before = oldwin.retry_count(self.pkg)
                res = self.close(api=api)
                self.assertEqual(
                    (res["closed"], api.terminated, res["reason"]), (False, [], reason)
                )
                self.assertEqual(oldwin.events("oldwin_close_refused")[-1]["reason"], reason)
                if reason != "toctou_veto":  # 否決是「永不重試」，不計次也不排程
                    self.assertEqual(len(self.sched_calls), 1)
                    self.assertEqual(oldwin.retry_count(self.pkg), before + 1)
        self.setUp()
        self.assertTrue(self.close(api=FakeApi(_tree()))["closed"], "對照組：無變化照常關閉")


class R217RetryTest(Base):
    human_minutes = 2.0

    def test_at_wp_75_the_retry_fires_at_last_prompt_plus_quiet_plus_one_minute(self) -> None:
        """③不成立（最後真人記錄 2 分前）⇒ 登記重試，觸發＝最後真人記錄＋5 分＋1 分；憑證回讀不到 ⇒
        rc≠0；
        第 3 次之後不再登記、寫放棄痕跡、新 session 出聲「舊窗保留」。"""
        res = self.close()
        self.assertEqual(res["scheduled"], "NextRunTime=1")
        self.assertAlmostEqual(self.sched_calls[0], (NOW - timedelta(minutes=2)).timestamp() + 360)
        self.close()
        self.close()
        fourth = self.close()
        self.assertEqual(
            (fourth["abandoned"], len(self.sched_calls), oldwin.retry_count(self.pkg)),
            (False, 1, 4),
            "第 4 次：出聲一次、拉長間隔續試（REQ-CTL-65）",
        )
        self.assertGreaterEqual(self.sched_calls[0], NOW.timestamp() + 600)
        self.assertTrue(oldwin.events("oldwin_retry_slowed"))
        self.assertFalse(oldwin.events("oldwin_retry_abandoned"), "未到總上限不得寫放棄")
        text = oldwin.take_unread_notice(NEW)  # R217 F7：白話＋指名 pid＋確切指令
        self.assertIn("請手動關閉舊視窗", text)
        self.assertIn(f"sessionctl.py stop --window {OLD}", text)
        while not self.close()["abandoned"]:
            self.assertLessEqual(self.sched_calls[0] - NOW.timestamp(),
                                 oldwin.SLOW_RETRY_CAP_SECONDS, "間隔有封頂")
        self.assertEqual((oldwin.retry_count(self.pkg), len(oldwin.events("oldwin_retry_slowed"))),
                         (oldwin.MAX_TOTAL_RETRIES, 1), "總上限後才放棄；放慢只出聲一次")
        self.assertEqual(len(self.sched_calls), 0)

    def test_busy_old_window_first_retry_is_one_minute_then_back_to_quiet_rule(self) -> None:
        """OI-20261208-033：舊窗 busy（not_idle）首次重試＝60 秒。

        第二次起回原算法（quiet 5 分）。
        """
        self.registry(status="busy")
        self.write_transcript(OLD, [_human(10.0)])
        first = self.close()
        self.assertEqual(first["retry_at"], NOW.timestamp() + 60)
        self.assertEqual(self.sched_calls[0], NOW.timestamp() + 60)
        second = self.close()
        self.assertGreaterEqual(second["retry_at"], NOW.timestamp() + 300)

    def test_the_real_scheduler_path_reads_back_a_credential_or_fails_loudly(self) -> None:
        """`schedule_retry` 本體（假排程器）：同舊 sid 前綴的既有工作先刪、新名字含 HHmm；憑證空 ⇒
        rc≠0。
        AT-WP-75（SCH 回空 ⇒ rc≠0）、AT-WP-89（登記新重試前舊前綴工作被刪、最後恰 1 個）。"""

        class Backend:
            name = "fake"

            def __init__(self) -> None:
                self.jobs = [
                    f"AutoSDD_OldWinClose_{OLD[:8]}_1100",
                    "AutoSDD_OldWinClose_other0000_1100",
                ]

            def list_jobs(self, prefix):
                return [j for j in self.jobs if j.startswith(prefix)]

            def disarm(self, name):
                self.jobs.remove(name)
                return 0

        be, armed = Backend(), []

        def arm(label, argv, cwd, fire, **_kw):
            armed.append((label, argv, fire))
            be.jobs.append(label)
            return 0, f"NextRunTime {fire.isoformat()}"

        when = (NOW + timedelta(minutes=6)).timestamp()
        rc, cred = oldwin_sched.schedule_retry(
            OLD, NEW, self.pkg, when, env={}, now=NOW, arm=arm, backend=be
        )
        label = armed[0][0]
        self.assertEqual(rc, 0)
        self.assertIn("NextRunTime", cred)
        self.assertTrue(label.startswith(f"AutoSDD_OldWinClose_{OLD[:8]}_"))
        self.assertEqual([j for j in be.jobs if OLD[:8] in j], [label], "同舊 sid 前綴最後恰 1 個")
        self.assertIn("other0000_1100", " ".join(be.jobs), "別的舊 sid 的工作不得被刪")
        argv = armed[0][1]
        self.assertEqual(
            Path(argv[argv.index("--trace-dir") + 1]).resolve(),
            Path(os.environ["AUTOSDD_TRACE_DIR"]).resolve(),
            "排程不帶環境變數：痕跡目錄隨 argv 帶過去",
        )
        failed = self.close(schedule=lambda *a, **k: (1, ""))
        self.assertIsNone(failed["scheduled"])
        self.assertEqual(oldwin.retry_count(self.pkg), 0, "憑證取不到不得記成已重試")

    def test_the_sandbox_prefix_comes_from_the_trace_dir_data_file(self) -> None:
        """REQ-WP-101：前綴讀 `trace_dir()/oldwin/task_prefix`（不開環境變數鉤）；缺檔＝出廠前綴。
        """
        self.assertEqual(oldwin_sched.task_prefix(), "AutoSDD_OldWinClose_")
        folder = self.dir / "trace" / "oldwin"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "task_prefix").write_text("AutoSDD_OldWinCloseSbx_abcd1234_\n", encoding="utf-8")
        self.assertEqual(oldwin_sched.task_prefix(), "AutoSDD_OldWinCloseSbx_abcd1234_")


class R217VetoTest(Base):
    def test_at_wp_85_the_keep_prefix_vetoes_forever_and_only_that_package(self) -> None:
        """MU-WP-28：(a) 已封存／已 spawn／已 ack 的包所屬 sid 收到 `留：` ⇒ 寫否決檔與事件；(b)
        名下無交接包
        ⇒ 不寫；(c) 之後五條件全成立 `eligible()` 仍 false（kept_by_user）；(d) 重試行程見否決 ⇒
        刪自己、
        不再登記、新 session 出聲一次；(f) 新交接包不受舊否決影響；`--sweep` 不碰否決檔。"""
        path = oldwin.record_keep_veto(OLD, "t.jsonl", self.env, NOW)
        self.assertTrue(path and path.is_file(), "(a)")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["handoff"], str(self.pkg))
        self.assertEqual(len(oldwin.events("oldwin_keep_veto")), 1)
        self.assertIsNone(
            oldwin.record_keep_veto(f"no-package-{OLDWIN_TEST_SID_MARK}", "t.jsonl", self.env,
                                    NOW), "(b)"
        )
        res = self.eligible()
        self.assertEqual((res["ok"], res["reason"]), (False, "kept_by_user"), "(c)")
        removed: list = []

        class Backend:
            def list_jobs(self, prefix):
                return []

            def disarm(self, name):
                removed.append(name)
                return 0

        opts = argparse.Namespace(
            retry=OLD, pkg=str(self.pkg), new_sid=NEW, job="J1", trace_dir=None, quiet=None
        )
        rc = oldwin_sched.run_retry(
            opts,
            env=self.env,
            now=NOW,
            backend=Backend(),
            **{k: v for k, v in self.kw().items() if k not in ("env", "now")},
        )
        self.assertEqual((rc, removed, oldwin.retry_count(self.pkg)), (0, ["J1"], 0), "(d)")
        self.assertIn("留：", oldwin.take_unread_notice(NEW))
        self.assertEqual(oldwin_sched.sweep(backend=Backend(), info=lambda label: {}), [])
        self.assertTrue(path.is_file(), "sweep 不碰否決檔")
        newer = self.dir / "handoff" / f"{OLD}_20261119T130000Z.md"
        newer.write_text(f"sid={OLD}\n", encoding="utf-8")
        self.assertFalse(oldwin.vetoed(newer), "(f) 新交接包不受舊否決影響")

    def test_at_wp_85_the_forward_escape_prefix_writes_the_veto_via_the_hook_path(self) -> None:
        """`forward.prompt_verdict` 的 `留：`／`留:` 分支寫否決（hook 檔不改，只多一行呼叫）。"""
        from lib.sessionctl import forward  # noqa: PLC0415

        payload = {
            "session_id": OLD,
            "prompt": "留：先留著",
            "transcript_path": str(self.dir / "t.jsonl"),
        }
        verdict = forward.prompt_verdict(payload, self.env, now=NOW)
        self.assertEqual(verdict["kind"], "pass")
        self.assertTrue(oldwin.vetoed(self.pkg))


class R217ParkGateTest(Base):
    """park 到點：先關再開、`skip(spawned)`、重排與放棄、否決、sdk-cli。AT-WP-70／71／88；
    MU-WP-20。"""

    def marker(self, label: str = "AutoSDD_HandoffSpawn_d4ed2654_202611191200") -> dict:
        stamp = NOW.isoformat()
        marker = {
            "schema": park.SCHEMA,
            "sid": OLD,
            "route": park.ROUTE_H,
            "status": "armed",
            "parked_at": stamp,
            "reset_at": None,
            "fire_at": stamp,
            "axis": None,
            "pkg": str(self.pkg),
            "why": "測試用原因文字",
            "valid_until": (NOW + timedelta(hours=1)).isoformat(),
            "jobs": [{"label": label, "role": "primary", "fire_at": stamp, "credential": "c"}],
            "reason": "r",
            "outcome": None,
        }
        self.assertTrue(park.write_marker(marker)[0])
        return marker

    def seams(self, api, armed: list | None = None, **extra) -> dict:
        def arm(label, argv, cwd, fire, **_kw):
            (armed if armed is not None else []).append((label, fire))
            return 0, f"NextRunTime {fire.isoformat()}"

        S = {
            "arm": arm,
            "sessions_dir": self.dir / "sessions",
            "created_of": lambda pid: FT,
            "oldwin": {
                "api": api,
                "self_pid": 999,
                "sleep": lambda s: None,
                "wait": 0.2,
                "projects_dir": self.dir / "projects",
                "platform_name": "win32",
                "roster_running": lambda *a, **k: [],
                "sessions_dir": self.dir / "sessions",
                "created_of": lambda pid: FT,
            },
        }
        S.update(extra)
        return S

    def test_at_qw_43_live_cli_window_is_forked_unless_stuck_and_opted_in(self) -> None:
        """QW Q3 改語意（DES §7.4，R-3）：同 sid 活著的互動舊窗 ⇒ `fork`（不關、舊窗保留）；
        只有呼叫端判卡死並傳 `stuck_close=True` 且 R217 五條件成立時才關窗、關成功才
        `go`；五條件缺一
        ⇒ 不關、仍 fork。無活窗 ⇒ go（普通 -r）。"""
        self.marker()
        api = FakeApi(_tree())
        gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api))
        self.assertEqual((gate["act"], api.terminated), ("fork", []))
        closed = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api),
                                         stuck_close=True)
        self.assertEqual((closed["act"], sorted(api.terminated)),
                         ("go", sorted([PID, 101, 102, 104])))
        self.setUp()
        self.registry(status="busy")  # 五條件之② 不成立
        self.marker()
        api2 = FakeApi(_tree())
        gate2 = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api2),
                                        stuck_close=True)
        self.assertEqual((gate2["act"], api2.terminated), ("fork", []))
        (self.dir / "sessions" / f"{PID}.json").unlink()
        gate3 = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api2))
        self.assertEqual(gate3["act"], "go")

    def test_nma_live_ide_window_forks_and_is_never_closed(self) -> None:
        """OI-20261229-003 QA-1b P2-A：VS Code／桌面版視窗活著 ⇒ fork（不得同 sid 續寫）；就算
        判卡死（`stuck_close`）也不關它——能關的只有 `entrypoint=cli`。無頭 sdk-cli 仍 skip。"""
        self.marker()
        for entry in ("claude-vscode", "claude-desktop"):
            for stuck in (False, True):
                self.registry(entrypoint=entry)
                api = FakeApi(_tree())
                gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api),
                                               stuck_close=stuck)
                self.assertEqual((gate["act"], api.terminated), ("fork", []), (entry, stuck))
        self.registry()  # 卡死的 cli 窗旁邊還開著 IDE 視窗：關了 cli 也不能同 sid 寫 ⇒ 不關
        (self.dir / "sessions" / "7777.json").write_text(json.dumps(
            {"pid": 7777, "sessionId": OLD, "procStart": FT, "entrypoint": "claude-vscode"}),
            encoding="utf-8")
        api = FakeApi(_tree())
        gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api),
                                       stuck_close=True)
        self.assertEqual((gate["act"], api.terminated), ("fork", []))

    def test_nma_a_window_that_cannot_be_measured_is_forked_not_resumed(self) -> None:
        """登記列的 pid 還活著、卻取不到建立時刻＝判不出舊窗在不在。當成不在就會不帶 fork 續跑
        同一個 sid，兩邊同寫一份對話；判不出一律 fork（換新 sid），而且不關任何東西。"""
        self.marker()
        api = FakeApi(_tree())
        seams = self.seams(api, created_of=lambda pid: None, pid_alive=lambda pid: True)
        for stuck in (False, True):
            gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, seams, stuck_close=stuck)
            self.assertEqual((gate["act"], api.terminated), ("fork", []), stuck)

    def test_at_qw_47_the_22_42_incident_forks_instead_of_failing_on_image(self) -> None:
        """2026-11-20 22:42 重建：活 `cli` 窗、映像 `claude.exe.old.<ts>.<pid>`、F4＝RESUME ⇒ 不呼叫
        terminate、fork（不再因 image_not_allowed 失敗）。"""
        self.marker()
        procs = _tree()
        procs[PID]["image"] = "claude.exe.old.1795116108051.41752"
        api = FakeApi(procs)
        gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api))
        self.assertEqual((gate["act"], api.terminated), ("fork", []))
    def test_at_wp_88_a_live_sdk_cli_process_is_a_live_driver_and_a_veto_skips(self) -> None:
        """(d) 同 sid 有活著的 `entrypoint=sdk-cli` 行程 ⇒ skip（不關不開）；(e) 否決成立 ⇒
        `skip(kept_by_user)`、
        不 resume、不重排、寫 handback 說明。"""
        self.registry(entrypoint="sdk-cli")
        self.marker()
        api = FakeApi(_tree())
        self.assertEqual(
            oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api)),
            {"act": "skip", "reason": "live_driver"},
        )
        self.assertEqual(api.terminated, [])
        self.registry()
        self.pkg.with_suffix(".sealed").write_text(NOW.isoformat(), encoding="utf-8")
        oldwin.record_keep_veto(OLD, "x", self.env, NOW)
        armed: list = []
        with unittest.mock.patch(
            "resume_route.handback_report", lambda name: self.dir / f"{name}.md"
        ):
            gate = oldwin_park.resume_gate(OLD, self.pkg, self.env, NOW, self.seams(api, armed))
        self.assertEqual(
            (gate, armed, api.terminated), ({"act": "skip", "reason": "kept_by_user"}, [], [])
        )
        self.assertTrue((self.dir / f"{OLD}_park_kept.md").is_file())

    def test_at_wp_70_a_package_that_was_already_spawned_skips_without_resume(self) -> None:
        """park 到點：交接包已有 spawn 痕跡（未 ack）⇒ `skip(spawned)`；不呼叫 `claude -r`（同型洞：
        forward 或
        `--spawn` 已開出新 session、對方還沒 ack，park 不得再開舊 sid）。"""
        self.set_ack(False)
        marker = self.marker()
        label = marker["jobs"][0]["label"]
        trace = self.dir / "trace" / "autosdd_session_switch.jsonl"
        trace.write_text(
            json.dumps(
                {
                    "event": "session_switch_spawned",
                    "handoff": str(self.pkg),
                    "at": _iso(1),
                    "pid": 4321,
                    "ok": True,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        transcript = self.write_transcript(OLD, [_human(60)])
        resumed: list = []
        S = {
            "transcript": lambda sid: transcript,
            "alive": lambda pid: False,
            "resume": lambda *a, **k: resumed.append(1) or 0,
            "disarm": lambda name: 0,
            "jobs": lambda prefix: [],
            "spawn": lambda pkg: self.fail("不得走到 spawn"),
        }
        rc = park_cli.run(
            [
                "park",
                "--fire",
                "--job",
                label,
                "--session-id",
                OLD,
                "--pkg",
                str(self.pkg),
                "--fire-at",
                NOW.isoformat(),
            ],
            env=self.env,
            now=NOW,
            seams=S,
        )
        self.assertEqual((rc, resumed), (0, []))
        self.assertEqual(park.read_marker(OLD)["outcome"]["event"], "spawned")

    # WP-SW REQ-CTL-52：夾具目錄裡另有繼任 session（c3d4e5f6）1 分鐘前的 assistant 記錄 ⇒
    # 新前置會（正確地）延後。
    # 本測試只釘「活舊窗 ⇒ fork 不關」，與雙駕駛前置無關，故隔離之（前置自有
    # test_sessionctl_othersession）。
    @unittest.mock.patch("lib.sessionctl.othersession.active", new=lambda *_a, **_k: None)
    def test_the_park_cli_fire_forks_a_live_window_instead_of_closing_it(self) -> None:
        """`_cmd_fire` 整條：活 `cli` 舊窗 ⇒ 不關（假 api 的 terminate 0 次）、
        `resume` 以 fork 呼叫。"""
        marker = self.marker()
        label = marker["jobs"][0]["label"]
        self.set_ack(False)
        usage = {
            "input_tokens": 100,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 50_000,
        }
        transcript = self.write_transcript(
            OLD,
            [_human(60), {"type": "assistant", "timestamp": _iso(59), "message": {"usage": usage}}],
        )
        calls: list = []
        api = FakeApi(_tree())
        S = self.seams(
            api,
            transcript=lambda sid: transcript,
            alive=lambda pid: False,
            resume=lambda *a, **k: calls.append(("resume", k.get("fork"))) or 0,
            spawn=lambda pkg, **k: calls.append(("SPAWN", None)) or 0,
            disarm=lambda name: 0,
            jobs=lambda prefix: [],
            platform="win32",
            preflight=lambda *a, **k: [],
            notify=lambda *a: 0,
        )
        rc = park_cli.run(
            [
                "park",
                "--fire",
                "--job",
                label,
                "--session-id",
                OLD,
                "--pkg",
                str(self.pkg),
                "--fire-at",
                NOW.isoformat(),
            ],
            env=self.env,
            now=NOW,
            seams=S,
        )
        self.assertEqual(rc, 0)
        self.assertEqual((calls, api.terminated), ([("resume", True)], []))

class R217PidReuseSpawnTest(Base):
    def test_at_wp_78_a_reused_pid_no_longer_blocks_a_legitimate_spawn(self) -> None:
        """spawn 痕跡的 pid 對應的現行行程建立時刻晚於痕跡 `at`（pid 重用），且痕跡已逾
        SPAWN_DEDUP_SECONDS
        ⇒ 不拒絕；pid 與建立時刻相符時照舊拒絕。"""
        self.set_ack(False)
        at = NOW - timedelta(hours=1)
        trace = self.dir / "trace" / "autosdd_session_switch.jsonl"
        trace.write_text(
            json.dumps(
                {
                    "event": "session_switch_spawned",
                    "handoff": str(self.pkg),
                    "at": at.isoformat(),
                    "pid": 4321,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        reused = winproc.epoch_to_filetime((NOW - timedelta(minutes=10)).timestamp())
        genuine = winproc.epoch_to_filetime((at - timedelta(seconds=10)).timestamp())
        self.assertEqual(
            handoff._duplicate_refusals(self.pkg, NOW, lambda pid: True, lambda pid: reused), []
        )
        refused = handoff._duplicate_refusals(self.pkg, NOW, lambda pid: True, lambda pid: genuine)
        self.assertEqual(len(refused), 1)
        self.assertTrue(
            handoff._duplicate_refusals(self.pkg, NOW, lambda pid: True, lambda pid: None),
            "取不到建立時刻 ⇒ 偏安全：照舊拒絕",
        )


class R217RealProcessTreeTest(unittest.TestCase):
    """真行程（不是假 api）：自己 spawn 一棵沙盒行程樹，驗 `terminate_tree_verified` 真的以 handle
    砍樹。
    E2E-WP-54 的「真行程」半（沙盒視窗那半是 RealVerify 的 RV-WP52～54）。只終止本測試自己開的行程。
    非 Windows：`WinApi` 取不到 handle ⇒ 拒絕且什麼都不砍——兩個分支都斷言，不 skip。"""

    PARENT = (
        "import subprocess, sys, time\n"
        "kid = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "print(kid.pid, flush=True)\n"
        "time.sleep(120)\n"
    )

    def _spawn(self, code: str):
        import subprocess  # noqa: PLC0415

        from _platform_helpers import stdlib_child_python  # noqa: PLC0415

        proc = subprocess.Popen(  # 只用標準庫 ⇒ 基底直譯器：樹根就是真直譯器（OI-20261209-013）
            [stdlib_child_python(), "-c", code],
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.addCleanup(self._reap, proc)
        return proc

    @staticmethod
    def _reap(proc) -> None:
        from _platform_helpers import kill_process_tree  # noqa: PLC0415

        kill_process_tree(proc)  # 只砍自己開的 pid 的樹，並等後代真的結束
        proc.stdout.close()

    def test_a_real_tree_dies_leaf_first_and_a_bystander_survives(self) -> None:
        import time  # noqa: PLC0415

        api = winproc.WinApi()
        tree = self._spawn(self.PARENT)
        tree.stdout.readline()  # 等孫行程起來（它印出 pid）
        bystander = self._spawn("import time; time.sleep(120)")
        time.sleep(0.5)
        handle = api.open(tree.pid)
        born = api.created(handle)
        api.close(handle)
        res = oldwin.procstop.terminate_tree_verified(
            tree.pid, born or 0, api=api, images=frozenset({"python.exe", "pythonw.exe"}), wait=10
        )
        if sys.platform == "win32":
            self.assertTrue(res["ok"], res)
            self.assertGreaterEqual(len(res["killed"]), 2, "至少父與孫都被砍")
            self.assertIsNotNone(tree.poll(), "樹根已結束")
            self.assertIsNone(bystander.poll(), "無關行程不受影響")
            # OI-20261217-027：TerminateProcess 回傳只代表「已下令」，
            # 行程在全套高負載下可能數秒後才真正結束。
            # 有界事件等待取代一次性探測；
            # 斷言語意不變（終究必須已結束）。
            def gone(pid: int) -> bool:
                probe = api.open(pid)
                ended = probe is None or not api.running(probe)
                api.close(probe)
                return ended

            for pid in res["pids"]:
                wait_until(lambda pid=pid: gone(pid), f"pid {pid} 結束", interval=0.2)
        else:
            self.assertEqual((res["ok"], res["reason"]), (False, "open_failed"))
            self.assertIsNone(tree.poll(), "非 Windows：什麼都不砍")

    def test_a_stale_proc_start_aborts_without_killing_anything(self) -> None:
        """procStart 差 1（pid 重用的樣子）⇒ handle 上驗不過、中止，行程仍活。MU-WP-23
        的真行程版。"""
        api = winproc.WinApi()
        proc = self._spawn("import time; print(1, flush=True); time.sleep(120)")
        proc.stdout.readline()
        handle = api.open(proc.pid)
        born = api.created(handle)
        api.close(handle)
        res = oldwin.procstop.terminate_tree_verified(
            proc.pid, (born or 0) + 1, api=api, images=frozenset({"python.exe"}), wait=2
        )
        self.assertFalse(res["ok"])
        self.assertEqual(
            res["reason"], "procstart_mismatch" if sys.platform == "win32" else "open_failed"
        )
        self.assertIsNone(proc.poll(), "驗證失敗不得砍任何東西")

    def test_the_image_allowlist_protects_a_python_sleeper_from_the_real_close_path(self) -> None:
        """預設白名單是 `claude.exe`／`node.exe`：真的 python 行程即使 procStart 全對也不會被砍。"""
        api = winproc.WinApi()
        proc = self._spawn("import time; print(1, flush=True); time.sleep(120)")
        proc.stdout.readline()
        handle = api.open(proc.pid)
        born = api.created(handle)
        api.close(handle)
        res = oldwin.procstop.terminate_tree_verified(proc.pid, born or 0, api=api, wait=2)
        self.assertFalse(res["ok"])
        self.assertIsNone(proc.poll())


class R217RealSleeperIsNeverKilledTest(Base):
    """E2E-WP-54（真行程半）：一支無關的真 python sleeper，其 pid 出現在沙盒登記檔與 spawn 痕跡裡，
    但 procStart 故意差 1／映像不在白名單／建立時刻晚於痕跡 `at` ⇒ close 不砍、spawn 前置不誤拒，
    sleeper 全程活著。非 Windows 取不到 handle ⇒ 以平台理由拒絕，同樣不砍（兩個分支都斷言）。"""

    def _sleeper(self):

        from _platform_helpers import spawn_stdlib_sleeper  # noqa: PLC0415

        proc = spawn_stdlib_sleeper(120, errors="replace")  # 基底直譯器＋握手（OI-20261209-013）
        self.addCleanup(lambda: (proc.kill(), wait_for_exit(proc), proc.stdout.close()))
        api = winproc.WinApi()
        handle = api.open(proc.pid)
        born = api.created(handle)
        api.close(handle)
        return proc, born or 0

    def test_a_wrong_proc_start_or_a_non_claude_image_never_kills_the_sleeper(self) -> None:
        proc, born = self._sleeper()
        for start, why in ((born + 1, "procStart 差 1"), (born, "映像不在白名單")):
            self.registry(pid=proc.pid, procStart=start)
            res = oldwin.close_if_eligible(
                OLD,
                NEW,
                self.pkg,
                **self.kw(created_of=procstop.created_filetime, platform_name=None),
            )
            self.assertFalse(res["closed"], why)
            self.assertIsNone(proc.poll(), f"{why}：sleeper 必須仍活著")
            if sys.platform == "win32":
                expect = "identity_unverified" if start != born else "image_not_allowed"
                self.assertEqual(res["reason"], expect, why)
            else:
                self.assertEqual(res["reason"], "platform_not_windows")
        self.assertTrue(oldwin.events("oldwin_close_refused") or sys.platform != "win32")

    def test_at_wp_78_a_real_reused_pid_does_not_block_a_legitimate_spawn(self) -> None:
        """spawn 前置（`_duplicate_refusals`）用真 GetProcessTimes：痕跡 `at` 在 sleeper 建立之前 1
        小時 ⇒ pid
        被重用 ⇒ 不拒絕；`at` 緊貼建立時刻（age < SPAWN_DEDUP_SECONDS）⇒ 照舊拒絕。"""
        proc, _born = self._sleeper()
        self.set_ack(False)
        real_now = datetime.now().astimezone()
        trace = self.dir / "trace" / "autosdd_session_switch.jsonl"

        def refusals(at: datetime) -> list:
            rec = {
                "event": "session_switch_spawned",
                "handoff": str(self.pkg),
                "at": at.isoformat(),
                "pid": proc.pid,
            }
            trace.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            return handoff._duplicate_refusals(self.pkg, real_now, handoff._alive)

        self.assertEqual(refusals(real_now - timedelta(hours=1)), [])
        self.assertEqual(len(refusals(real_now - timedelta(seconds=5))), 1)


class R217StatusAndSweepTest(Base):
    def test_at_wp_89_status_lists_pending_and_stale_and_sweep_deletes_only_stale(self) -> None:
        """`SCH` 列出 3 個工作：待觸發／已執行且 NextRunTime 空／對應已否決交接包。status 排程區 3
        列、狀態
        pending／stale／stale；`oldwin --sweep` 刪 2 留 1；否決檔不被刪。"""
        labels = [f"AutoSDD_OldWinClose_{OLD[:8]}_{t}" for t in ("1210", "1100", "1220")]
        vetoed = self.dir / "handoff" / f"{NEW}_20261119T100000Z.md"
        vetoed.write_text(f"sid={NEW}\n", encoding="utf-8")
        oldwin_sched._index(
            {labels[0]: {"handoff": str(self.pkg)}, labels[2]: {"handoff": str(vetoed)}}
        )
        oldwin.veto_path(vetoed, True).parent.mkdir(parents=True, exist_ok=True)
        oldwin.veto_path(vetoed, True).write_text("{}", encoding="utf-8")
        infos = {
            labels[0]: {"next": "2026-11-19T12:10:00", "last": ""},
            labels[1]: {"next": "", "last": "2026-11-19T11:00:00"},
            labels[2]: {"next": "x", "last": ""},
        }

        class Backend:
            jobs = list(labels)

            def list_jobs(self, prefix):
                return [j for j in self.jobs if j.startswith(prefix)]

            def disarm(self, name):
                self.jobs.remove(name)
                return 0

        be = Backend()
        rows = oldwin_sched.schedule_rows(backend=be, info=infos.get)
        self.assertEqual(
            {r["label"]: r["status"] for r in rows},
            {labels[0]: "pending", labels[1]: "stale", labels[2]: "stale"},
        )
        text = oldwin_sched.status_text(
            backend=be, info=infos.get, env=self.env, sessions_dir=self.dir / "sessions"
        )
        self.assertEqual(text.count("舊窗重試排程："), 3)
        removed = oldwin_sched.sweep(backend=be, info=infos.get)
        self.assertEqual((sorted(removed), be.jobs), (sorted(labels[1:]), [labels[0]]))
        self.assertTrue(oldwin.vetoed(vetoed), "否決檔不被刪")

    def test_rv_wp53_retry_order_lets_the_vetoed_world_fire_before_any_sweep(self) -> None:
        """OI-20261207-004：RV-WP53 三世界共用前綴；任一重試啟動的 `sweep` 會刪掉已否決包的
        待觸發工作。以真 `sweep` 走案例的觸發順序：每個世界輪到時自己的工作都還在；舊順序
        （W3→W1→W2）則 W2 輪到時已被掃掉（2026-12-16 真跑失敗型）。"""
        from lib.realverify.cases import wp_e2e_oldwin  # noqa: PLC0415

        pkgs, labels = {}, {}
        for tag in ("w1", "w2", "w3"):
            pkgs[tag] = self.dir / "handoff" / f"{tag}-{OLDWIN_TEST_SID_MARK}_20261119T100000Z.md"
            pkgs[tag].write_text(f"sid={tag}\n", encoding="utf-8")
            labels[tag] = f"AutoSDD_OldWinCloseSbx_0000abcd_{tag}_1349"
        oldwin_sched._index({labels[t]: {"handoff": str(pkgs[t])} for t in labels})
        veto = oldwin.veto_path(pkgs["w2"], True)
        veto.parent.mkdir(parents=True, exist_ok=True)
        veto.write_text("{}", encoding="utf-8")
        infos = {label: {"next": "2026-12-16T13:49:00", "last": ""} for label in labels.values()}

        def missing_at_turn(order) -> list[str]:
            jobs = list(labels.values())

            class Backend:
                def list_jobs(self, prefix):
                    return [j for j in jobs if j.startswith(prefix)]

                def disarm(self, name):
                    if name not in jobs:
                        return 1
                    jobs.remove(name)
                    return 0

            be, lost = Backend(), []
            with unittest.mock.patch.object(oldwin_sched, "task_prefix",
                                            return_value="AutoSDD_OldWinCloseSbx_0000abcd_"):
                for tag in order:
                    if labels[tag] not in jobs:  # 案例 `_run_task_action` 取不到排程
                        lost.append(tag)
                        continue
                    oldwin_sched.sweep(backend=be, info=infos.get)  # run_retry 第一步
                    be.disarm(labels[tag])  # run_retry 的 finally 刪自己
            return lost

        self.assertEqual(missing_at_turn(("w3", "w1", "w2")), ["w2"], "舊順序重現失敗型")
        self.assertEqual(missing_at_turn(wp_e2e_oldwin.RV_WP53_RETRY_ORDER), [])
        self.assertEqual(sorted(wp_e2e_oldwin.RV_WP53_RETRY_ORDER), ["w1", "w2", "w3"])


class R217NoticeTest(Base):
    def test_a_notice_is_voiced_once_then_marked_read(self) -> None:
        """AT-WP-77（儲存層）：notice 有 1 筆未讀 ⇒ 第一次取到全文（含 pid）、之後標已讀、不重複。
        """
        oldwin.notice(NEW, f"已關閉舊視窗 pid={PID}（sid {OLD}）。{oldwin._GONE_NOTE}。")
        first = oldwin.take_unread_notice(NEW)
        self.assertIn(f"pid={PID}", first)
        self.assertIn("未送出的文字不會保留", first)
        self.assertEqual(oldwin.take_unread_notice(NEW), "")
        oldwin.notice(NEW, "第二筆")
        self.assertEqual(oldwin.take_unread_notice(NEW), "第二筆")


def _started(tool_use_id: str, task_id: str) -> dict:
    """背景 shell 啟動的 tool_result（真逐字稿形態：`Command running in background with ID`）。"""
    text = (
        f"Command running in background with ID: {task_id}. Output is being written to: "
        f"C:\\tmp\\{task_id}.output. You will be notified."  # platform-ok: 純文字
    )
    return {
        "type": "user",
        "timestamp": _iso(19),
        "message": {
            "role": "user",
            "content": [{"tool_use_id": tool_use_id, "type": "tool_result", "content": text}],
        },
    }


def _task_stop_result(task_id: str, command: str) -> dict:
    """`TaskStop` 的 tool_result（真逐字稿形態：JSON 字串，含 `Successfully stopped task`）。"""
    body = json.dumps(
        {
            "message": f"Successfully stopped task: {task_id} ({command})",
            "task_id": task_id,
            "task_type": "local_bash",
            "command": command,
        }
    )
    return {
        "type": "user",
        "timestamp": _iso(15),
        "message": {
            "role": "user",
            "content": [{"tool_use_id": "toolu_stop", "type": "tool_result", "content": body}],
        },
    }


class R218F7TaskStopIsNotRunningTest(Base):
    """R217 F7（掌舵者 2026-11-21 真機：舊視窗被「已被 TaskStop 的計時 shell」誤判成仍在跑，三次
    重試後放棄）。TaskStop 結束沒有 `<task-notification>`，要認 tool_result 的
    `Successfully stopped task: <task_id>`，並以啟動 tool_result 把 task_id 對回 tool_use_id。"""

    sleeper = 'Start-Sleep -Seconds 305; "timer-done"'

    def _transcript(self, *, stop: bool, other_task: bool = False) -> Path:
        recs = [
            _human(self.human_minutes),
            _bg_call("toolu_bg", self.sleeper),
            _started("toolu_bg", "b53oeig8w"),
        ]
        if stop:
            recs.append(_task_stop_result("zzz9other" if other_task else "b53oeig8w", self.sleeper))
        return self.write_transcript(OLD, recs)

    def test_a_stopped_background_shell_no_longer_blocks_condition_2(self) -> None:
        path = self._transcript(stop=False)
        self.assertEqual(
            list(oldwin.bg_shells(path)[0].values()), [self.sleeper], "對照：沒停＝在跑"
        )
        self.assertEqual(self.eligible()["reason"], "agents_or_shell_running")
        path = self._transcript(stop=True)
        running, every = oldwin.bg_shells(path)
        self.assertEqual(
            (running, every), ({}, {"toolu_bg"}), "停了＝不在跑；呼叫 id 仍留給 TOCTOU"
        )
        self.assertTrue(self.eligible()["ok"])

    def test_stopping_some_other_task_does_not_clear_this_shell(self) -> None:
        """MU：task_id 對不上就不得放行（不是「出現 stopped 字樣就清空」）。"""
        self._transcript(stop=True, other_task=True)
        self.assertEqual(self.eligible()["reason"], "agents_or_shell_running")

    def test_a_shell_without_a_start_record_stays_running(self) -> None:
        """看不懂就不關：沒有啟動 tool_result（對不回 task_id）時，TaskStop 字樣不能放行它。"""
        self.write_transcript(
            OLD,
            [
                _human(10),
                _bg_call("toolu_bg", self.sleeper),
                _task_stop_result("b53oeig8w", self.sleeper),
            ],
        )
        self.assertEqual(self.eligible()["reason"], "agents_or_shell_running")


def _user_notification(tool_use_id: str, task_id: str, status: str, *, origin: bool = True) -> dict:
    """主控閒置時 harness 直接開新回合送入的完成通知（真逐字稿 5467dae9 第 682／829 行形態）。"""
    rec = {
        "type": "user",
        "timestamp": _iso(12),
        "message": {"role": "user", "content": (
            f"<task-notification>\n<task-id>{task_id}</task-id>\n<tool-use-id>{tool_use_id}"
            f"</tool-use-id>\n<status>{status}</status>\n</task-notification>")},
    }
    if origin:
        rec |= {"origin": {"kind": "task-notification"}, "promptSource": "system"}
    return rec


class OI022UserCarriedNotificationTest(Base):
    """OI-20261209-022（掌舵者 12-09 問舊視窗為何沒自動關閉）：`tools/lib/sessionctl/oldwin.py`
    的 `bg_shells` 經 `tools/lib/sessionctl/rosterscan.py::notification_text` 認完成通知。harness 在
    主控閒置時把通知寫成 `user` 記錄（`origin.kind=task-notification`）；漏認時已結束的 merge shell
    被判仍在跑，舊視窗重試三次後放棄。人貼的同字樣 `user` 記錄沒有 origin，仍不得放行（防偽）。"""

    cmd = "python tools/autopilot.py merge --branch x > D:/tmp/m.log 2>&1"

    def _write(self, **kw) -> Path:
        return self.write_transcript(OLD, [
            _human(self.human_minutes), _bg_call("toolu_bg", self.cmd),
            _started("toolu_bg", "bz7qkbkx5"), _user_notification("toolu_bg", "bz7qkbkx5", **kw)])

    def test_completed_and_failed_user_notifications_end_the_shell(self) -> None:
        for status in ("completed", "failed", "killed"):
            with self.subTest(status=status):
                self.assertEqual(oldwin.bg_shells(self._write(status=status)),
                                 ({}, {"toolu_bg"}), "完成＝不在跑；呼叫 id 仍留給 TOCTOU")
                self.assertTrue(self.eligible()["ok"])

    def test_a_pasted_lookalike_without_origin_does_not_end_the_shell(self) -> None:
        """MU：拿掉 origin 判準（任何 user 字樣都算）時此案必紅。"""
        path = self._write(status="completed", origin=False)
        self.assertEqual(list(oldwin.bg_shells(path)[0].values()), [self.cmd])
        self.assertEqual(self.eligible()["reason"], "agents_or_shell_running")

    def test_the_notification_judgement_has_a_single_home(self) -> None:
        """三種載體同一個函式：queue-operation／attachment／user＋origin；其餘一律 None。"""
        text = "<task-notification><tool-use-id>t</tool-use-id></task-notification>"
        user = _user_notification("t", "k", "completed")
        self.assertTrue(rosterscan.notification_text(user))
        for rec in ({"type": "queue-operation", "content": text},
                    {"type": "attachment", "attachment": {"prompt": text}},
                    {"type": "user", "origin": {"kind": "task-notification"},  # text 區塊列形態
                     "message": {"content": [{"type": "text", "text": text}]}}):
            self.assertEqual(rosterscan.notification_text(rec), text)
        self.assertIsNone(rosterscan.notification_text(
            _user_notification("t", "k", "completed", origin=False)))
        spaced = {**user, "message": {"content": f" {text}"}}  # 前導空白非 harness 形態：不認
        self.assertIsNone(rosterscan.notification_text(spaced))  # 看不懂就不關（保守側）
        self.assertIsNone(rosterscan.notification_text(
            {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}}))


class R218F7ImageFamilyTest(unittest.TestCase):
    """QuotaWall DES §9 D-I：映像家族比對。自動更新把執行中的 claude.exe 改名成
    `claude.exe.old.<數字>.<pid>`，精確比對會擋掉。"""

    def test_family_members(self) -> None:
        for name in ("claude.exe", "CLAUDE.EXE", "node.exe", "claude.exe.old.1795116108051.41752"):
            self.assertTrue(procstop.image_allowed(name), name)

    def test_non_members(self) -> None:
        for name in (
            "",
            "python.exe",
            "pythonw.exe",
            "claude.exe.old",
            "claude.exe.old.1.x",
            "claude.exe.old.1795116108051",
            "xclaude.exe",
            "claude.exe.bak.1.2",
            "claude.exe.old.1.2.3",
            "claude.exe.old.1.2.exe",
        ):
            self.assertFalse(procstop.image_allowed(name), name)

    def test_the_renamed_image_closes_but_identity_checks_stay_strict(self) -> None:
        renamed = _tree()
        renamed[PID]["image"] = "claude.exe.old.1795116108051.41752"
        api = FakeApi(renamed)
        res = procstop.terminate_tree_verified(
            PID, FT, api=api, self_pid=999, sleep=lambda s: None, wait=0.2
        )
        self.assertEqual((res["ok"], res["reason"]), (True, ""))
        wrong = _tree()
        wrong[PID]["image"] = "claude.exe.old.1795116108051.41752"
        res = procstop.terminate_tree_verified(PID, FT + 1, api=FakeApi(wrong), self_pid=999)
        self.assertEqual(res["reason"], "procstart_mismatch", "procStart 不符仍不砍")


class R218F7AbandonIsNeverSilentTest(Base):
    def test_degraded_close_says_pid_and_manual_close_and_does_not_retry(self) -> None:
        """image_not_allowed／open_failed＝關不了：不排重試死路，記 `oldwin_close_degraded`，新
        session
        出聲（白話、指名 pid、請手動關閉舊視窗）。"""
        python = _tree()
        python[PID]["image"] = "python.exe"
        res = oldwin.close_if_eligible(
            OLD,
            NEW,
            self.pkg,
            api=FakeApi(python),
            self_pid=999,
            sleep=lambda s: None,
            wait=0.2,
            **self.kw(),
        )
        self.assertFalse(res["closed"])
        self.assertIn(f"pid={PID}", res["text"])
        self.assertIn("請手動關閉舊視窗", res["text"])
        self.assertTrue(oldwin.events("oldwin_close_degraded"))
        self.assertEqual(oldwin.retry_count(self.pkg), 0)
        self.assertIn("請手動關閉舊視窗", oldwin.take_unread_notice(NEW))

    def test_a_window_that_cannot_be_opened_degrades_the_same_way(self) -> None:
        """AT-QW-50：`open_failed` 與 `image_not_allowed` 同處置（記降級、不重試、請人關）。"""
        class _Locked(FakeApi):
            def open(self, pid):
                return None if pid == PID else super().open(pid)

        res = oldwin.close_if_eligible(
            OLD, NEW, self.pkg, api=_Locked(_tree()), self_pid=999, sleep=lambda s: None,
            wait=0.2, **self.kw())
        self.assertFalse(res["closed"])
        self.assertIn("請手動關閉舊視窗", res["text"])
        self.assertTrue(oldwin.events("oldwin_close_degraded"))
        self.assertEqual(oldwin.retry_count(self.pkg), 0)
    def test_abandon_notice_names_pid_and_keeps_reminding_until_the_window_closes(self) -> None:
        self.write_transcript(OLD, [_human(self.human_minutes), _bg_call("toolu_bg", "sleep 99")])
        for _ in range(oldwin.MAX_TOTAL_RETRIES + 1):
            res = self.close()
        self.assertTrue(res["abandoned"])
        self.assertIn(f"pid={PID}", res["text"])
        self.assertIn("請手動關閉舊視窗", res["text"])
        self.assertIn("請手動關閉舊視窗", oldwin.take_unread_notice(NEW))
        kw = {"sessions_dir": self.dir / "sessions", "created_of": lambda pid: FT}
        first = oldwin.pending_manual_close(NEW, **kw)
        self.assertIn(f"pid={PID}", first)
        self.assertEqual(oldwin.pending_manual_close(NEW, **kw), first, "不是一次性：每回合都提醒")
        (self.dir / "sessions" / f"{PID}.json").unlink()  # 視窗被人關掉
        self.assertEqual(oldwin.pending_manual_close(NEW, **kw), "")
        self.assertEqual(oldwin.pending_manual_close("someone-else", **kw), "")


class R218F7HandoverClosingRuleTest(unittest.TestCase):
    def test_spawn_output_tells_the_old_window_to_only_point_to_the_new_one(self) -> None:
        self.assertIn("決定請到新視窗回答", handoff.HANDOVER_CLOSING_RULE)
        self.assertIn("不要重列待決事項", handoff.HANDOVER_CLOSING_RULE)


class QwOldwinFenceTest(Base):
    """tools/tests/test_sessionctl_oldwin.py 本檔的圍籬（REQ-QW-47、AT-QW-54）：痕跡目錄在 tmp、
    每個 sid 字面都帶 `OLDWIN_TEST_SID_MARK`。WHY：2026-11-20 前的測試把 `oldwin_*` 事件寫進真
    traces，M-K9 普查因此把測試 sid 當成真事件。"""

    def test_at_qw_54_every_sid_literal_carries_the_mark_and_writes_land_in_tmp(self) -> None:
        import ast

        self.assertTrue(str(oldwin._dir(write=True)).startswith(str(self.dir)))  # noqa: SLF001
        oldwin.event("oldwin_fence_probe", sid=OLD)
        self.assertTrue(oldwin.events("oldwin_fence_probe"))
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        uuid_like = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-z]{12}")
        bad = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)
               and uuid_like.search(n.value) and OLDWIN_TEST_SID_MARK not in n.value]
        self.assertEqual(bad, [], "sid 字面必須由 OLDWIN_TEST_SID_MARK 組成")


class R217WalledSuccessorTest(Base):
    def test_req_ctl_69_the_retry_job_keeps_the_ack_waiver_for_a_walled_successor(self) -> None:
        from lib.sessionctl import oldwin_sched, sentinel_relay

        opts = argparse.Namespace(pkg=str(self.pkg), retry=OLD, new_sid=NEW, job="")
        for fact, waived in ((NEW, True), ("", False)):
            with unittest.mock.patch.object(sentinel_relay, "walled_successor",
                                            return_value=fact), \
                    unittest.mock.patch.object(oldwin, "close_if_eligible",
                                               return_value={"text": "x"}) as close, \
                    unittest.mock.patch.object(oldwin_sched, "sweep"), \
                    contextlib.redirect_stdout(io.StringIO()):
                oldwin_sched.run_retry(opts, env=self.env)
            self.assertEqual(close.call_args.kwargs.get("successor_walled", False), waived)

    def test_req_ctl_69_a_refused_walled_close_is_retried_not_dropped(self) -> None:
        self.set_ack(False)
        self.write_transcript(OLD, [_human(1.0)])
        calls: list = []
        oldwin.close_walled_predecessor(
            OLD, NEW, self.pkg, schedule=lambda *a, **k: (calls.append(a), (0, "NextRunTime=1"))[1],
            **self.kw())
        self.assertEqual(len(calls), 1)
    def test_req_ctl_71_waiting_on_a_human_answer_is_never_closed(self) -> None:
        use = {"type": "assistant", "timestamp": _iso(6), "message": {"content": [
            {"type": "tool_use", "id": "t9", "name": "AskUserQuestion", "input": {}}]}}
        self.write_transcript(OLD, [_human(self.human_minutes), use])
        self.registry(status="waiting")
        got = self.eligible()
        self.assertEqual((got["ok"], got["reason"]), (False, "tool_call_pending"))
        self.write_transcript(OLD, [_human(self.human_minutes)])
        for waiting_for in ("permission prompt", "input needed"):
            self.registry(status="waiting", waitingFor=waiting_for)
            self.assertEqual(self.eligible()["reason"], "not_idle", waiting_for)
        self.registry(status="waiting", waitingFor="dialog open")
        self.assertTrue(self.eligible()["ok"], "等額度自動續接的舊窗仍要關得掉")

    def test_req_ctl_69_walled_successor_waives_only_the_ack(self) -> None:
        self.set_ack(False)
        self.assertEqual(self.eligible()["cond"], 4)
        self.assertTrue(self.eligible(successor_walled=True)["ok"])
        self.registry(status="busy")
        self.assertEqual(self.eligible(successor_walled=True)["cond"], 2)
        self.registry()
        self.write_transcript(OLD, [_human(1.0)])
        self.assertEqual(self.eligible(successor_walled=True)["cond"], 3)

if __name__ == "__main__":
    unittest.main()
