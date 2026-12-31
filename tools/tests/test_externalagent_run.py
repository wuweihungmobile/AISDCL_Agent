"""外部模型代理：一次執行的主控在場、煞車、判決、套用（R-4.8-2／3／6／7／12／20／22）。

docker 與模型全是假的；git 是臨時 repo 上的真 git。B 包模組用本檔的假件（依 TCS §1.1 簽名）。
"""

from __future__ import annotations

import base64
import contextlib
import json
import sys
import threading
import time
import types
import unittest
from _temp_scope import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _bounded_wait import wait_until

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib import externalagent  # noqa: E402
from lib.externalagent import accept, cli, providers, records, runner, supervise  # noqa: E402

REAL_ENV = providers.container_env
KEY = "sk-cp-UNITTEST-0123456789abcdef"  # secret-scan-ok: 測試假金鑰
SID = "main-session-1"
ADD_PATCH = (b"diff --git a/new.py b/new.py\nnew file mode 100644\nindex 0000000..e1010c4\n"
             b"--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+X = 1\n")


def line(obj: dict) -> bytes:
    return json.dumps(obj).encode() + b"\n"


def assistant(msg_id: str, **usage) -> bytes:
    return line({"type": "assistant", "message": {"id": msg_id, "usage": usage}})


def event(kind: str, **body) -> bytes:
    return line({"type": "stream_event", "event": {"type": kind, **body}})


def result(text: str = "ok", *, error: bool = False, **usage) -> bytes:
    return line({"type": "result", "is_error": error, "result": text, "usage": usage})


class FakeProc:
    """`hang=True`：行印完仍活著，直到被 kill。"""

    def __init__(self, lines, rc=0, hang=False):
        self.killed = threading.Event()
        self.rc, self.hang, self.lines, self.sent = rc, hang, list(lines), False
        self.stdout, self.stderr = self._out(), iter(())

    def _out(self):
        yield from self.lines
        self.sent = True

    def poll(self):
        if self.killed.is_set():
            return 137
        return None if (self.hang or not self.sent) else self.rc

    def kill(self):
        self.killed.set()

    def wait(self, timeout=None):
        return self.poll()


class World:
    """假時鐘、假 docker、假 B 包模組。"""

    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory(prefix="ea_run_")
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        self.git("add", "a.txt")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "c")
        self.brief = self.root / "brief.md"
        self.brief.write_text("任務\n", encoding="utf-8")
        self.clock = 1_000_000.0
        self.work = FakeProc([result()])
        self.check_rc = 0
        self.patch_bytes, self.report = ADD_PATCH, "VERIFY_CLAIM: pass\nSUMMARY: s\n"
        self.static, self.required, self.cap = [], True, 10_000
        self.window_alive = lambda: True
        self.docker, self.spawned, self.emitted, self.reviews = [], [], [], []
        self.relay_env, self.relay_rc = {}, 0
        self.rows = [{"pid": 4242, "sessionId": SID, "entrypoint": "cli"}]
        self.deps = records.Deps(
            home=self.root / "home", repo=self.repo, env={"CLAUDE_CODE_SESSION_ID": SID},
            http=lambda *a: (0, "no"), alive=self._alive, token=lambda pid: f"t{pid}",
            registry=lambda: self.rows, run=self._run, popen=self._popen,
            now=lambda: self.clock, sleep=self._sleep, emit=self.emitted.append,
            worktree_root=self.root / "wt")
        model = records.Model(cli_suffix="", window_units=1000)
        prov = records.Provider(name="p", host="h", base_url="u", quota="file", auto=("m",),
                                effort="high", compact_window=1, models={"m": model})
        self.cfg = records.Config(providers={"p": prov}, weights={},
                                  sizes={"S": records.Size(est=1, cap=10_000, max_sec=5000)},
                                  forbidden=(), checks=())
        self.task = records.Task(path=str(self.brief), task_type="code", size="S",
                                 allow=("new.py",), verify=("true",), body="")
        self._install(case)
        fast = mock.patch.object(supervise, "BEAT_POLL", 0.005)
        fast.start()
        case.addCleanup(fast.stop)
        gate = mock.patch.object(runner.sched_isolation, "tick_gate", lambda *a, **k: None)
        gate.start()
        case.addCleanup(gate.stop)

    def _install(self, case):
        def units(u, _weights):
            return u.input + u.cache_write + u.cache_read + u.output

        def decide(deps, cfg, st, size, task_type, *, override="", exam=False):
            return records.Decision("ok", "", "p", "m", units_cap=self.cap,
                                    quota=records.Quota(80, 5000.0, 100, 0))

        def apply_review(deps, run_id, ok, by, p1, p2, tokens, note):
            self.reviews.append((run_id, ok, by))
            return [f"External-Agent: p/m run={run_id}", "External-Review: pass"]

        fakes = {
            "providers": dict(
                read_key=lambda deps, prov: KEY,
                settings=lambda deps: records.Settings(("p:m",), 1, 5.0, 5),
                container_env=REAL_ENV,
                read_plan_left=lambda deps, prov, key: records.Quota(70, 5000.0, 100, 0)),
            "budget": dict(units=units, decide=decide,
                          admit_lock=lambda deps: contextlib.nullcontext()),
            "checks": dict(
                static_check=lambda *a: list(self.static),
                claim=lambda report: "pass" if "VERIFY_CLAIM: pass" in (report or "") else "none",
                parse_task=lambda path: self.task),
            "ledger": dict(review_required=lambda *a: self.required, apply_review=apply_review),
        }
        for name, attrs in fakes.items():
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            full = f"{externalagent.__name__}.{name}"
            patcher = mock.patch.dict(sys.modules, {full: module})
            patcher.start()
            case.addCleanup(patcher.stop)

    def git(self, *args, cwd=None):
        got = records._run(["git", "-C", str(cwd or self.repo), *args], capture_output=True,
                           check=True)
        return got.stdout.decode().strip()

    def _alive(self, pid, token):
        return self.window_alive() if pid == 4242 else True

    def _sleep(self, seconds):
        time.sleep(0.002)
        self.clock += seconds

    def _run(self, argv, **kw):
        if argv[0] == "git":
            return records._run(argv, **kw)
        self.docker.append(argv)
        out = b"ok"
        if argv[1:3] == ["run", "-d"]:
            self.relay_env = kw.get("env")
            return SimpleNamespace(returncode=self.relay_rc, stdout=b"", stderr=b"boom")
        if argv[1] == "ps":
            label = argv[argv.index("--filter") + 1].split("=")[-1]
            out = f"autosdd-ea-{label}".encode()
        elif argv[1] == "run":
            out = json.dumps({"patch": base64.b64encode(self.patch_bytes).decode(),
                              "report": base64.b64encode(self.report.encode()).decode()}).encode()
        return SimpleNamespace(returncode=0, stdout=out, stderr=b"")

    def _popen(self, argv, **kw):
        if argv[1] == "logs":
            return FakeProc([])
        self.spawned.append((argv, kw.get("env")))
        return FakeProc([b"check output\n"], rc=self.check_rc) if "verify" in argv else self.work

    def decision(self):
        return records.Decision("ok", "", "p", "m", units_cap=self.cap)

    def go(self, **kw) -> records.Record:
        return runner.run_task(self.deps, self.cfg, self.decision(), self.task, base="HEAD", **kw)

    def removed(self) -> list:
        return [c for c in self.docker if c[1] == "rm"]

    def run_file(self, rec, name) -> str:
        return (self.deps.run_dir(rec.id) / name).read_text(encoding="utf-8")


class TestMainAgent(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def refused(self) -> str:
        with self.assertRaises(records.Refused) as ctx:
            self.w.go()
        self.assertEqual(self.w.spawned, [])
        return ctx.exception.reason

    def test_live_window_allows_and_beats(self):
        self.w.work = FakeProc([result()])
        rec = self.w.go()
        self.assertEqual(rec.verdict, "pass")
        self.assertGreaterEqual(int(self.w.run_file(rec, "in/hb")), 1)
        self.assertEqual(rec.main_sid, SID)

    def test_no_row_or_unattended_refused(self):
        self.w.rows = []
        self.assertEqual(self.refused(), "no_main_window")
        self.w.deps.env = {}
        self.assertEqual(self.refused(), "no_session")
        self.w.deps.env = {"CLAUDE_CODE_SESSION_ID": SID, "AUTOSDD_UNATTENDED": "1"}
        self.assertEqual(self.refused(), "unattended")

    def test_sdk_child_is_not_main(self):
        self.w.rows = [{"pid": 4242, "sessionId": SID, "entrypoint": "sdk-cli"}]
        self.assertEqual(self.refused(), "no_main_window")

    def test_sessions_dir_override_is_for_fake_only(self):
        folder = self.w.root / "sessions"
        folder.mkdir()
        (folder / "77.json").write_text(json.dumps({"sessionId": SID}), encoding="utf-8")
        self.w.rows = []
        self.w.deps.env = {"CLAUDE_CODE_SESSION_ID": SID,
                           "AUTOSDD_EXTERNAL_FAKE_SESSIONS": str(folder)}
        self.assertEqual(runner.main_agent_refusal(self.w.deps), "no_main_window")
        self.assertIsNone(runner.main_agent_refusal(self.w.deps, fake=True))

    def cli_run(self, route: str) -> list:
        """真的走 `cli._cmd_run` 的主控檢查；回傳放行後交給挑模型那一步的 override。"""
        folder = self.w.root / "sessions"
        folder.mkdir(exist_ok=True)
        (folder / "4242.json").write_text(json.dumps(
            {"sessionId": SID, "pid": 4242, "entrypoint": "cli"}), encoding="utf-8")
        custom = self.w.root / "providers.toml"
        custom.write_text(
            (Path(cli.__file__).parent / "providers.toml").read_text(encoding="utf-8")
            + '\n[providers.other]\nfake = true\nhost = "127.0.0.1"\n'
              'base_url = "http://127.0.0.1:8089"\nquota = "file"\nauto = ["m"]\n'
              'effort = "high"\ncompact_window = 1\n[providers.other.models."m"]\n'
              'cli_suffix = ""\nwindow_units = 1000\n', encoding="utf-8")
        self.w.rows = []                                # 真的視窗登記是空的
        self.w.deps.env = {"CLAUDE_CODE_SESSION_ID": SID,
                           "AUTOSDD_EXTERNAL_FAKE_SESSIONS": str(folder),
                           "AUTOSDD_EXTERNAL_PROVIDERS": str(custom)}
        reached: list = []

        def decide(*_a, override="", **_k):
            reached.append(override)
            raise records.Refused("stop_here")

        args = cli.build_parser().parse_args(
            ["run", "--brief", str(self.w.brief), "--route", route])
        with mock.patch.object(cli.runner, "sweep"), \
                mock.patch.object(cli.checks, "parse_task", return_value=self.w.task), \
                mock.patch.object(cli.budget, "decide", decide), \
                self.assertRaises(records.Refused) as ctx:
            args.func(self.w.deps, args)
        self.assertEqual(ctx.exception.reason, "stop_here" if reached else "no_main_window")
        return reached

    def test_cli_reads_fake_flag_from_config_not_the_name(self):
        self.assertEqual(self.cli_run("other:m"), ["other:m"])

    def test_cli_real_or_unknown_route_ignores_fake_sessions(self):
        for route in ("minimax:MiniMax-M3", "auto", "", "nosuch:m"):
            with self.subTest(route=route):
                self.assertEqual(self.cli_run(route), [])

    def test_window_death_removes_container(self):
        self.w.work = FakeProc([], hang=True)
        started = self.w.clock
        self.w.window_alive = lambda: self.w.clock - started < 12
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.state), ("main_gone", "paused"))
        self.assertTrue(self.w.removed())
        self.assertTrue(self.w.work.killed.is_set())

    def test_no_beat_after_gone(self):
        rec = records.Record(id="20261230T000000-aaaa", created_at=1, provider="p", model="m",
                             task_type="code", size="S", brief_path="b", base="x", repo="r",
                             session_id="s")
        hb = self.w.deps.run_dir(rec.id) / "in" / "hb"
        hb.parent.mkdir(parents=True)
        host = runner.Host(self.w.deps, rec, 4242, "t")
        host.beat()
        self.assertIsNone(host.tick())
        first = hb.read_text(encoding="utf-8")
        self.w.window_alive = lambda: False
        self.w.clock += 30
        host.beat()
        self.assertEqual(host.tick(), ("main_gone", ""))
        self.assertEqual(hb.read_text(encoding="utf-8"), first)


class TestLimits(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_under_cap_completes(self):
        self.w.work = FakeProc([assistant("a", input_tokens=10, output_tokens=5), result()])
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.state, rec.units), ("pass", "done", 15))

    def test_token_cap_stops_immediately(self):
        self.w.cap = 100
        self.w.work = FakeProc([assistant("a", input_tokens=60), assistant("b", input_tokens=60),
                                assistant("c", input_tokens=60), result()], hang=True)
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.reason, rec.state), ("budget", "item_cap", "paused"))
        self.assertEqual(rec.units, 120)
        self.assertTrue(self.w.removed())
        self.assertEqual(self.w.run_file(rec, "events.jsonl").count("\n"), 2)

    def test_usage_max_per_message_id(self):
        meter = runner.Meter()
        for raw in (assistant("a", input_tokens=10, output_tokens=1),
                    assistant("a", input_tokens=10, output_tokens=7),
                    assistant("b", input_tokens=3)):
            meter.feed(json.loads(raw))
        self.assertEqual((meter.total().input, meter.total().output), (13, 7))

    def test_delta_only_provider_counted(self):
        meter = runner.Meter()
        for raw in (event("message_start", message={"id": "a", "usage": {}}),
                    event("message_delta", usage={"input_tokens": 40, "output_tokens": 77})):
            meter.feed(json.loads(raw))
        self.assertEqual((meter.total().input, meter.total().output), (40, 77))
        meter.feed(json.loads(result(input_tokens=50, output_tokens=80)))
        self.assertEqual(meter.segment().input, 50)

    def test_stop_halt_file_stops(self):
        self.w.work = FakeProc([], hang=True)

        def sleep(seconds):
            for folder in (self.w.deps.home / "runs").iterdir():
                (folder / "halt").write_text("x", encoding="utf-8")
            self.w.clock += seconds
        self.w.deps.sleep = sleep
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.state), ("stopped", "paused"))
        self.assertTrue(self.w.removed())

    def test_stop_all_reaches_an_item_that_is_just_starting(self):
        """停止令落在「紀錄還沒寫出來」時，全停看不到這件（回 0）；它起跑後要自己看見並停下，
        否則人喊了停，還有一件會照跑到完。"""
        self.w.work = FakeProc([], hang=True)
        self.assertEqual(runner.stop(self.w.deps, None), 0)
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.state), ("stopped", "paused"))
        self.assertTrue(self.w.removed())

    def test_the_stop_all_time_appears_in_one_piece(self):
        """讀到寫一半的停止時刻會解不出來、當成沒有停止令，那件就漏停。"""
        seen, real = [], records.os.replace

        def swap(src, dst):
            seen.append((Path(dst).name, Path(dst).exists()))
            real(src, dst)

        with mock.patch.object(records.os, "replace", swap):
            runner.stop(self.w.deps, None)
        self.assertIn(("halt", False), seen)

    def test_an_older_stop_all_does_not_stop_a_later_process(self):
        """上次的全停留在磁碟上，不可以讓之後才開的行程一件都跑不了。"""
        self.assertEqual(runner.stop(self.w.deps, None), 0)
        self.w.deps.started = self.w.clock + 1
        self.assertEqual(self.w.go().verdict, "pass")

    def test_stall_and_timeout_stop(self):
        self.w.work = FakeProc([], hang=True)
        self.assertEqual(self.w.go().verdict, "stalled")
        self.w.cfg = records.Config(self.w.cfg.providers, {},
                                    {"S": records.Size(1, 1, 30)}, (), ())
        self.w.work = FakeProc([], hang=True)
        self.assertEqual(self.w.go().verdict, "timeout")


class TestJudge(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def outcome(self, proc: FakeProc) -> tuple[str, str, str]:
        self.w.work = proc
        rec = self.w.go()
        return rec.verdict, rec.reason, rec.state

    def test_quota_is_resumable(self):
        text = "API Error: Request rejected (429) · usage limit exceeded (2056)"
        self.assertEqual(self.outcome(FakeProc([result(text, error=True)], rc=1)),
                         ("quota", "", "paused"))

    def test_other_errors(self):
        for text, want in (("429 rate limit (1002)", ("rate", "", "paused")),
                           ("401 invalid", ("error", "key_invalid", "done")),
                           ("boom", ("error", "api", "done"))):
            with self.subTest(text=text):
                self.assertEqual(self.outcome(FakeProc([result(text, error=True)], rc=1)), want)
        self.assertEqual(self.outcome(FakeProc([], rc=124))[0], "timeout")
        self.assertEqual(self.outcome(FakeProc([], rc=75))[0], "main_gone")
        self.assertEqual(self.outcome(FakeProc([], rc=3))[1], "no_result_rc3")


class TestSecrets(unittest.TestCase):
    def test_key_masked_in_events_and_patch(self):
        w = World(self)
        w.static = ["secret_found"]
        w.patch_bytes = ADD_PATCH + KEY.encode()
        w.report = f"leak {KEY}"
        w.work = FakeProc([line({"type": "system", "text": KEY}), result()])
        rec = w.go()
        for name in ("events.jsonl", "report.md", "changes.patch"):
            with self.subTest(name=name):
                text = w.run_file(rec, name)
                self.assertNotIn(KEY, text)
                self.assertIn("<KEY>", text)
        argv, env = w.spawned[0]
        self.assertNotIn(KEY, " ".join(argv))
        self.assertNotIn(KEY, env.values(), "工作者那邊不得有真金鑰")
        self.assertEqual(w.relay_env["AUTOSDD_EA_KEY"], KEY)


class TestAcceptAndApply(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_clean_patch_applies_to_new_worktree(self):
        rec = self.w.go()
        self.assertEqual((rec.accept, rec.branch), ("pass", f"ea/{rec.id}"))
        self.assertEqual((Path(rec.worktree) / "new.py").read_text(encoding="utf-8").strip(),
                         "X = 1")
        self.assertEqual(self.w.git("diff", "--cached", "--name-only", cwd=rec.worktree),
                         "new.py")
        self.assertFalse((self.w.repo / "new.py").exists(), "主樹不得被動到")
        self.assertEqual(self.w.git("rev-parse", rec.branch), rec.base, "不提交")
        self.assertTrue(rec.review_required)
        self.assertEqual(self.w.reviews, [])

    def test_auto_review_prints_trailers(self):
        self.w.required = False
        rec = self.w.go()
        self.assertEqual(self.w.reviews, [(rec.id, True, "auto-L1")])
        self.assertIn(f"External-Agent: p/m run={rec.id}", self.w.emitted)

    def test_failed_not_applied(self):
        self.w.check_rc = 1
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.accept, rec.worktree), ("fail", "fail", ""))
        self.assertFalse((self.w.root / "wt").exists())
        self.assertIn("check output", self.w.run_file(rec, "checks.txt"))

    def test_false_claim_fails(self):
        self.w.check_rc = 1
        self.assertEqual(self.w.go().accept_reasons, ["verify_failed", "false_claim"])

    def test_static_reason_skips_containers(self):
        self.w.static = ["out_of_scope"]
        rec = self.w.go()
        self.assertEqual((rec.accept, len(self.w.spawned)), ("fail", 1))

    def test_oversized_patch_fails(self):
        self.w.patch_bytes = b"x" * (accept.PATCH_MAX + 1)
        self.assertEqual(self.w.go().accept_reasons, ["patch_too_big"])

    def test_exam_gets_hidden_only_after_work(self):
        seen = []
        original = self.w._popen

        def popen(argv, **kw):
            if argv[1] == "logs":
                return original(argv, **kw)
            in_dir = next(Path(a[:-len(":/in:ro")]) for a in argv if a.endswith(":/in:ro"))
            seen.append((argv[-2] if "verify" in argv else "work",
                         (in_dir / "hidden" / "t.py").is_file()))
            return original(argv, **kw)
        self.w.deps.popen = popen
        rec = self.w.go(repo=self.w.repo, hidden={"t.py": "x = 1\n"})
        self.assertEqual(seen, [("work", False), ("verify", True)])
        self.assertEqual((rec.exam, rec.worktree, rec.accept), (True, "", "pass"))


class TestResume(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.work = FakeProc([result("(2056)", error=True, input_tokens=7)], rc=1)
        self.first = self.w.go()

    def test_resume_reuses_session_and_volume(self):
        self.w.work = FakeProc([result(input_tokens=5)])
        rec = runner.resume(self.w.deps, self.w.cfg, self.first.id)
        self.assertEqual((rec.id, rec.session_id), (self.first.id, self.first.session_id))
        self.assertEqual((rec.verdict, rec.attempts, rec.usage.input), ("pass", 2, 12))
        job = json.loads((self.w.deps.run_dir(rec.id) / "in" / "job.json").read_text("utf-8"))
        self.assertIsNotNone(job["checks"])
        works = [argv for argv, _ in self.w.spawned if argv[-1] == "work"]
        self.assertEqual(works[0][works[0].index("-v") + 3], works[1][works[1].index("-v") + 3])

    def test_resume_prompt_uses_resume_flag(self):
        self.w.work = FakeProc([result()])
        captured = []
        original = runner.write_job

        def spy(in_dir, job):
            captured.append(job.get("claude_argv"))
            original(in_dir, job)
        with mock.patch.object(runner, "write_job", spy):
            runner.resume(self.w.deps, self.w.cfg, self.first.id, note="再試")
        argv = captured[0]
        self.assertIn("--resume", argv)
        self.assertNotIn("--session-id", argv)
        self.assertEqual(argv[2], runner.RESUME_PROMPT + "再試")
        self.assertIn("重寫", argv[2])

    def test_resume_of_done_run_refused(self):
        self.w.work = FakeProc([result()])
        done = self.w.go()
        with self.assertRaises(records.Refused) as ctx:
            runner.resume(self.w.deps, self.w.cfg, done.id)
        self.assertEqual(ctx.exception.reason, "not_resumable")


class TestRelayLifecycle(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def test_relay_wraps_the_worker_and_is_gone_before_export(self):
        self.w.go()
        kinds = ["relay" if c[1:3] == ["run", "-d"] else "export" if c[-1] == "export" else c[1]
                 for c in self.w.docker]
        self.assertLess(kinds.index("relay"), kinds.index("rm"))
        self.assertLess(kinds.index("rm"), kinds.index("export"))

    def test_dead_relay_is_an_error_even_with_an_api_error_result(self):
        self.w.work = FakeProc([result("Connection error.", error=True)], rc=73)
        rec = self.w.go()
        self.assertEqual((rec.verdict, rec.reason, rec.state), ("error", "relay_gone", "done"))

    def test_relay_start_failure_is_refused(self):
        self.w.relay_rc = 125
        with self.assertRaises(records.Refused) as ctx:
            self.w.go()
        self.assertEqual((ctx.exception.reason, self.w.spawned), ("relay_start", []))


class TestHeartbeatThread(unittest.TestCase):
    """主迴圈卡在查額度（或任何 docker 指令）時，心跳與主控檢查照做。"""

    def setUp(self):
        self.w = World(self)
        self.w.work = FakeProc([], hang=True)

    def beats(self) -> int:
        for path in (self.w.deps.home / "runs").glob("*/in/hb"):
            with contextlib.suppress(OSError, ValueError):
                return int(path.read_text(encoding="utf-8"))
        return -1

    def block_quota_once(self, during):
        seen = []

        def read_plan_left(deps, prov, key):
            if not seen:
                seen.append(during())
                (next((deps.home / "runs").iterdir()) / "halt").write_text("x", encoding="utf-8")
            return records.Quota(70, 5000.0, 100, 0)
        sys.modules[f"{externalagent.__name__}.providers"].read_plan_left = read_plan_left
        with mock.patch.object(runner, "QUOTA_SEC", 0):
            self.w.go()
        return seen[0]

    def until(self, check) -> bool:
        try:        # `read_plan_left` 裡丟例外會被執行器吞掉，所以回布林
            wait_until(check, "心跳執行緒的動作", interval=0.005, ceiling=20)
        except AssertionError:
            return False
        return True

    def test_beats_while_main_loop_is_blocked(self):
        def during():
            before = self.beats()
            self.w.clock += 30
            return self.until(lambda: self.beats() > before)
        self.assertTrue(self.block_quota_once(during))

    def test_dead_window_removes_containers_while_blocked(self):
        def during():
            self.w.window_alive = lambda: False
            self.w.clock += 6
            return self.until(lambda: bool(self.w.removed()))
        self.assertTrue(self.block_quota_once(during))


class TestReserveAndStop(unittest.TestCase):
    def test_reserve_line_stops_a_running_segment(self):
        w = World(self)
        w.work = FakeProc([], hang=True)
        sys.modules[f"{externalagent.__name__}.providers"].read_plan_left = (
            lambda deps, prov, key: records.Quota(4, 5000.0, 100, 0))
        rec = w.go()
        self.assertEqual((rec.verdict, rec.reason, rec.state), ("budget", "reserve", "paused"))

    def test_stop_writes_halt_for_a_live_executor(self):
        w = World(self)
        rec = records.Record(id="20261230T000000-cccc", created_at=1, provider="p", model="m",
                             task_type="code", size="S", brief_path="b", base="x", repo="r",
                             session_id="s", exec_pid=4242, exec_token="t")
        records.save(w.deps, rec)
        self.assertEqual(runner.stop(w.deps, rec.id), 1)
        self.assertTrue((w.deps.run_dir(rec.id) / "halt").is_file())
        self.assertEqual(records.load(w.deps, rec.id).state, "running", "收尾是執行器自己的事")
        self.assertTrue(w.removed())


class TestStopAndSweep(unittest.TestCase):
    def test_sweep_and_stop_of_dead_executor(self):
        w = World(self)
        rec = records.Record(id="20261230T000000-bbbb", created_at=1, provider="p", model="m",
                             task_type="code", size="S", brief_path="b", base="x", repo="r",
                             session_id="s", exec_pid=4242, exec_token="t")
        records.save(w.deps, rec)
        self.assertEqual(runner.sweep(w.deps), [])
        w.window_alive = lambda: False
        self.assertEqual(runner.sweep(w.deps), [rec.id])
        after = records.load(w.deps, rec.id)
        self.assertEqual((after.state, after.reason), ("paused", "executor_gone"))
        rec.state = "running"
        records.save(w.deps, rec)
        self.assertEqual(runner.stop(w.deps, None), 1)
        self.assertTrue((w.deps.home / "halt").exists())
        self.assertEqual(records.load(w.deps, rec.id).state, "paused")


if __name__ == "__main__":
    unittest.main()
