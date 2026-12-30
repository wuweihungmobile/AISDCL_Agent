"""外部模型代理：容器邊界與中繼（R-4.8-1／4／24／29；TCS §4、§15；OI-20261230-013）。

不需要 docker 與外部網路（只用回送位址上的假上游）。
"""

from __future__ import annotations

import ast
import base64
import io
import json
import socket
import subprocess
import sys
import threading
import unittest
from _temp_scope import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _bounded_wait import wait_until

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.externalagent import container, entry, providers, records, relay, runner  # noqa: E402

RID = "20261230T010203-abcd"
IN_DIR = Path("/x/runs") / RID / "in"
ENV_NAMES = ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "HOME"]
KEY = "sk-cp-UNITTEST-0123456789abcdef"  # secret-scan-ok: 測試假金鑰


def work() -> list[str]:
    return container.work_argv("img:1", RID, IN_DIR, ENV_NAMES)


def values_of(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, part in enumerate(argv) if part == flag]


class TestWorkArgv(unittest.TestCase):
    def test_work_argv_has_only_listed_env(self):
        self.assertEqual(values_of(work(), "-e"), ENV_NAMES)

    def test_parent_env_never_becomes_e_flag(self):
        deps = make_deps(self, env={"CLAUDE_CODE_SESSION_ID": "s1", "ANTHROPIC_API_KEY": "claude",
                                    "PATH": "/bin"})
        env = runner.docker_env(deps, {"HOME": "/work/home", "ANTHROPIC_AUTH_TOKEN": KEY})
        argv = container.work_argv("img:1", RID, IN_DIR, sorted(runner.isolated({})))
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", values_of(argv, "-e"))
        self.assertNotIn("ANTHROPIC_API_KEY", values_of(argv, "-e"))
        self.assertEqual(env["HOME"], "/work/home")  # posix-abs-ok: 容器內路徑

    def test_key_not_in_argv(self):
        argv = work()
        for item in values_of(argv, "-e"):
            self.assertNotIn("=", item, "值一律走 docker CLI 子行程的 env")
        self.assertNotIn(KEY, " ".join(argv))

    def test_argv_has_cap_drop_nonroot_limits(self):
        for argv in (work(), container.check_argv("img:1", RID, 0, IN_DIR),
                     container.export_argv("img:1", RID, IN_DIR),
                     container.relay_argv("img:1", RID, IN_DIR, False)):
            with self.subTest(argv=argv[-2:]):
                self.assertEqual(values_of(argv, "--cap-drop"), ["ALL"])
                self.assertEqual(values_of(argv, "--security-opt"), ["no-new-privileges"])
                self.assertEqual(values_of(argv, "--user"), ["1000:1000"])
                self.assertEqual(values_of(argv, "--cpus"), ["4"])
                self.assertEqual(values_of(argv, "--memory"), ["8g"])
                self.assertEqual(values_of(argv, "--pids-limit"), ["512"])
                self.assertIn("--rm", argv)
                self.assertIn("--init", argv)

    def test_no_host_mount_except_in_ro(self):
        self.assertEqual(values_of(work(), "-v"), [f"{IN_DIR}:/in:ro", f"autosdd-ea-{RID}:/work"])
        self.assertEqual(values_of(container.check_argv("img:1", RID, 0, IN_DIR), "-v"),
                         [f"{IN_DIR}:/in:ro"])

    def test_worker_never_has_a_network(self):
        argv = work()
        self.assertEqual(values_of(argv, "--network"), ["none"])
        self.assertNotIn("--add-host", argv)

    def test_relay_argv(self):
        real = container.relay_argv("img:1", RID, IN_DIR, False)
        self.assertIn("-d", real)
        self.assertNotIn("--network", real)
        self.assertNotIn("--add-host", real)
        self.assertEqual(values_of(real, "--name"), [f"autosdd-ea-{RID}-r"])
        self.assertEqual(values_of(real, "--label"), [f"autosdd.extagent={RID}"])
        self.assertEqual(values_of(real, "-e"), [relay.KEY_ENV])
        self.assertEqual(values_of(real, "-v"), [f"{IN_DIR}:/in:ro", f"autosdd-ea-{RID}:/work"])
        self.assertEqual(real[-2:], ["python3", "/in/relay.py"])  # posix-abs-ok: 容器內路徑
        fake = container.relay_argv("img:1", RID, IN_DIR, True)
        self.assertEqual(values_of(fake, "--network"), ["none"])

    def test_check_argv_offline(self):
        argv = container.check_argv("img:1", RID, 2, IN_DIR)
        self.assertEqual(values_of(argv, "--network"), ["none"])
        self.assertEqual(values_of(argv, "--name"), [f"autosdd-ea-{RID}-v2"])
        self.assertEqual(argv[-3:], ["/in/entry.py", "verify", "2"])  # posix-abs-ok: 容器內路徑

    def test_check_has_no_key(self):
        argv = container.check_argv("img:1", RID, 0, IN_DIR)
        self.assertEqual(values_of(argv, "-e"), [])
        self.assertFalse([v for v in values_of(argv, "-v") if v.endswith(":/work")])

    def test_export_argv(self):
        argv = container.export_argv("img:1", RID, IN_DIR)
        self.assertEqual(values_of(argv, "--network"), ["none"])
        self.assertEqual(values_of(argv, "-e"), [])
        self.assertEqual(values_of(argv, "-v"), [f"{IN_DIR}:/in:ro", f"autosdd-ea-{RID}:/work"])
        self.assertEqual(values_of(argv, "--name"), [f"autosdd-ea-{RID}-x"])


class TestClaudeArgv(unittest.TestCase):
    def test_claude_argv_fixed_toolset(self):
        argv = runner.claude_argv("u-1", prompt="p")
        self.assertEqual(argv[:3], ["claude", "-p", "p"])
        self.assertEqual(values_of(argv, "--tools"), ["Read,Glob,Grep,Write,Edit,Bash"])
        self.assertEqual(values_of(argv, "--allowedTools"), ["Read,Glob,Grep,Write,Edit,Bash"])
        self.assertEqual(values_of(argv, "--permission-mode"), ["dontAsk"])
        self.assertEqual(values_of(argv, "--session-id"), ["u-1"])
        self.assertEqual(values_of(argv, "--add-dir"), ["/work/out"])  # posix-abs-ok: 容器內路徑
        for flag in ("--include-partial-messages", "--strict-mcp-config",
                     "--disable-slash-commands"):
            self.assertIn(flag, argv)
        resumed = runner.claude_argv("u-1", resume=True, prompt="p")
        self.assertEqual(values_of(resumed, "--resume"), ["u-1"])
        self.assertNotIn("--session-id", resumed)

    def test_claude_md_disabled(self):
        argv = runner.claude_argv("u", prompt="p")
        self.assertEqual(values_of(argv, "--setting-sources"), ["user"])
        env = runner.isolated({"HOME": "/work/home"})
        self.assertEqual(env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"], "1")
        self.assertEqual(env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1")
        self.assertEqual(env["HOME"], "/work/home")  # posix-abs-ok: 容器內路徑


def make_deps(case: unittest.TestCase, *, env=None, run=None) -> records.Deps:
    tmp = tempfile.TemporaryDirectory(prefix="ea_exec_")
    case.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    return records.Deps(home=root / "home", repo=root / "repo", env=env or {},
                        http=lambda *a: (0, "no"), alive=lambda *a: True,
                        token=lambda pid: "t", registry=list,
                        run=run or (lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"",
                                                                    stderr=b"")),
                        worktree_root=root / "wt", emit=lambda s: None)


def done(rc=0, out=b""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=b"")


class TestRemove(unittest.TestCase):
    def fake_docker(self, names: str):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return done(out=names.encode()) if argv[1] == "ps" else done()
        return calls, run

    def test_remove_only_owned(self):
        names = f"autosdd-ea-{RID}\nautosdd-ea-{RID}-v0\naisdlc-nginx\n"
        calls, run = self.fake_docker(names)
        deps = make_deps(self, run=run)
        container.remove(deps, RID, volume=True)
        self.assertEqual(calls, [], "沒有紀錄的 id 一律不動")
        (deps.run_dir(RID)).mkdir(parents=True)
        (deps.run_dir(RID) / "record.json").write_text("{}", encoding="utf-8")
        container.remove(deps, RID, volume=True)
        removed = [c for c in calls if c[1] == "rm"]
        self.assertEqual(removed, [["docker", "rm", "-f", f"autosdd-ea-{RID}",
                                    f"autosdd-ea-{RID}-v0"]])
        self.assertIn(["docker", "volume", "rm", "-f", f"autosdd-ea-{RID}"], calls)
        calls.clear()
        container.remove(deps, "../..", volume=True)
        self.assertEqual(calls, [])


class TestImage(unittest.TestCase):
    def test_base_tag_equals_linuxleg_tag(self):
        from lib.autopilot import linuxleg  # noqa: PLC0415
        self.assertEqual(container.base_tag(), linuxleg.image_tag(_REPO))

    def test_tag_changes_with_dockerfile_and_is_built_once(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if argv[1:3] == ["image", "inspect"]:
                return done(rc=1 if argv[-1].startswith("autosdd-extagent:") else 0)
            return done()
        tag = container.ensure_image(make_deps(self, run=run))
        self.assertRegex(tag, r"^autosdd-extagent:[0-9a-f]{12}$")
        builds = [c for c in calls if c[1] == "build"]
        self.assertEqual(len(builds), 1)
        self.assertIn(f"BASE={container.base_tag()}", builds[0])
        self.assertIn(tag, builds[0])

    def test_docker_absent_refused(self):
        def run(argv, **kw):
            raise FileNotFoundError("docker")
        with self.assertRaises(records.Refused) as ctx:
            container.ensure_image(make_deps(self, run=run))
        self.assertEqual(ctx.exception.reason, "docker_absent")

    def test_build_failure_refused(self):
        def run(argv, **kw):
            return done(rc=1 if argv[1] in ("image", "build") else 0)
        with self.assertRaises(records.Refused) as ctx:
            container.ensure_image(make_deps(self, run=run))
        self.assertEqual(ctx.exception.reason, "image_build")


class TestSnapshot(unittest.TestCase):
    def test_snapshot_has_only_tracked_files(self):
        deps = make_deps(self, run=records._run)
        repo = deps.repo
        repo.mkdir(parents=True)

        def git(*args, cwd=repo):
            return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                                  capture_output=True).stdout.decode()
        git("init", "-q", "-b", "main")
        (repo / "a.txt").write_text("a\n", encoding="utf-8")
        (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
        git("add", "a.txt")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "c")
        sha = git("rev-parse", "HEAD").strip()
        dest = deps.home / "src"
        container.snapshot(deps, repo, sha, dest)
        self.assertEqual(git("ls-tree", "-r", "--name-only", "main", cwd=dest).split(), ["a.txt"])
        with self.assertRaises(records.Refused) as ctx:
            container.snapshot(deps, repo, "0" * 40, deps.home / "src2")
        self.assertEqual(ctx.exception.reason, "snapshot")


class TestInputs(unittest.TestCase):
    def test_leftovers_of_the_last_segment_are_gone_before_the_worker_starts(self):
        """`/in` 工作者看得到：上一段的隱藏測試與差異檔留著，等於把考題答案給它看。"""
        in_dir = make_deps(self).home / "in"
        (in_dir / "hidden").mkdir(parents=True)
        (in_dir / "hidden" / "t.py").write_text("x = 1\n", encoding="utf-8")
        (in_dir / "changes.patch").write_bytes(b"old")
        brief = in_dir.parent / "brief.md"
        brief.write_text("任務", encoding="utf-8")
        container.write_inputs(in_dir, SimpleNamespace(path=brief), "規則", False)
        self.assertEqual(sorted(p.name for p in in_dir.iterdir()),
                         ["brief.md", "entry.py", "fakebackend.py", "hb", "relay.py", "system.md"])


class TestExport(unittest.TestCase):
    def test_export_decodes(self):
        payload = json.dumps({"patch": base64.b64encode(b"P").decode(),
                              "report": base64.b64encode("報告".encode()).decode()}).encode()
        deps = make_deps(self, run=lambda argv, **kw: done(out=payload))
        self.assertEqual(container.export(deps, "img:1", RID, IN_DIR), (b"P", "報告"))

    def test_export_failure_is_empty(self):
        deps = make_deps(self, run=lambda argv, **kw: done(rc=1, out=b"{}"))
        self.assertEqual(container.export(deps, "img:1", RID, IN_DIR), (b"", None))


# ── 中繼（H25）────────────────────────────────────────────────────────────────

def serve(case: unittest.TestCase, handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    return server


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.do_POST()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        seen = self.server.seen
        seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()},
                     body))
        status, extra, payload = self.server.answer
        self.send_response(status)
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)
        if self.server.gate:
            self.wfile.flush()
            wait_until(self.server.gate.is_set, "客戶端收到第一段")
            self.wfile.write(b"second")


class TestRelay(unittest.TestCase):
    def setUp(self):
        self.up = serve(self, Upstream)
        self.up.seen, self.up.gate = [], None
        self.up.answer = (200, {"content-type": "application/json"}, b'{"ok":1}')
        self.log = io.StringIO()
        self.relay = serve(self, relay.Relay)
        relay.configure(self.relay, f"http://127.0.0.1:{self.up.server_port}/anthropic", KEY,
                        True, out=self.log)

    def connect(self, request: bytes) -> socket.socket:
        sock = socket.create_connection(("127.0.0.1", self.relay.server_port), 5)
        self.addCleanup(sock.close)
        sock.sendall(request)
        return sock

    def ask(self, line: str, headers: str = "", body: bytes = b"") -> tuple[int, bytes]:
        head = f"{line} HTTP/1.1\r\n{headers}content-length: {len(body)}\r\n\r\n"
        sock = self.connect(head.encode() + body)
        got = b""
        while chunk := sock.recv(65536):
            got += chunk
        return int(got.split()[1]), got.split(b"\r\n\r\n", 1)[-1]

    def test_allowed_requests_get_the_key_and_only_listed_headers(self):
        status, body = self.ask(
            "POST /v1/messages?beta=true",
            "content-type: application/json\r\nanthropic-beta: b1\r\n"
            "authorization: Bearer worker\r\nx-api-key: worker\r\ncookie: c=1\r\n"
            "host: evil.example\r\n",
            b'{"m":1}')
        self.assertEqual((status, body), (200, b'{"ok":1}'))
        command, path, headers, sent = self.up.seen[0]
        want = "/anthropic/v1/messages?beta=true"
        self.assertEqual((command, path, sent), ("POST", want, b'{"m":1}'))
        self.assertEqual(headers["authorization"], f"Bearer {KEY}")
        self.assertEqual(headers["anthropic-beta"], "b1")
        self.assertNotIn("x-api-key", headers)
        self.assertNotIn("cookie", headers)
        self.assertEqual(headers["host"], f"127.0.0.1:{self.up.server_port}", "主機只由設定決定")
        self.assertEqual(self.ask("POST /v1/messages/count_tokens")[0], 200)
        self.assertEqual(self.ask("GET /v1/models")[0], 200)
        self.assertEqual(len(self.up.seen), 3)

    def test_chunked_upload_is_refused_and_not_forwarded(self):
        """兩端對長度的解讀不同就可能夾帶第二個請求：分塊上傳一律不收。"""
        self.assertEqual(self.ask("POST /v1/messages", "transfer-encoding: chunked\r\n")[0], 411)
        self.assertEqual(self.up.seen, [])

    def test_everything_else_is_403_and_not_forwarded(self):
        lines = ("GET /v1/messages", "POST /v1/models", "POST /v1/files", "PUT /v1/messages",
                 "DELETE /v1/models", "POST //v1/messages", "POST /v1//messages",
                 "POST /v1/messages/", "POST /v1/x/../messages", "POST /v1/%6dessages",
                 "POST http://evil.example/v1/messages", "CONNECT evil.example:443",
                 "HEAD /v1/models", "GET /")
        for line in lines:
            with self.subTest(line=line):
                self.assertEqual(self.ask(line)[0], 403)
        self.assertEqual(self.ask("HEAD /")[0], 200)
        self.assertEqual(self.up.seen, [])

    def test_errors_and_redirects_come_back_untouched(self):
        self.up.answer = (429, {"retry-after": "7"}, b"usage limit exceeded (2056)")
        self.assertEqual(self.ask("POST /v1/messages"), (429, b"usage limit exceeded (2056)"))
        self.up.answer = (302, {"location": "http://evil.example/"}, b"")
        self.assertEqual(self.ask("POST /v1/messages")[0], 302)
        self.assertEqual(len(self.up.seen), 2)

    def test_streams_as_it_arrives(self):
        self.up.gate = threading.Event()
        self.addCleanup(self.up.gate.set)
        self.up.answer = (200, {"content-type": "text/event-stream"}, b"first")
        sock = self.connect(b"POST /v1/messages HTTP/1.1\r\ncontent-length: 0\r\n\r\n")
        got = b""
        while b"first" not in got:                  # 上游還卡著，第一段就要到
            got += sock.recv(65536)
        self.assertNotIn(b"second", got)
        self.up.gate.set()
        while chunk := sock.recv(65536):
            got += chunk
        self.assertIn(b"second", got)

    def test_log_line_has_no_key_no_query_no_body(self):
        self.ask("POST /v1/messages?secret=q", body=b"BODYTEXT")
        sock = self.connect(b"")
        sock.close()                                # 探測用的空連線不留紀錄
        self.assertEqual(self.ask("HEAD /")[0], 200)
        text = self.log.getvalue()
        self.assertRegex(text.splitlines()[0], r"^POST '/v1/messages' 200 8 \d+\.\ds$")
        for secret in (KEY, "secret=q", "BODYTEXT"):
            self.assertNotIn(secret, text)

    def test_plain_http_only_for_fake_loopback(self):
        self.relay.fake = False
        self.assertEqual(self.ask("POST /v1/messages")[0], 502)
        self.assertEqual(self.up.seen, [])

    def test_watch_returns_only_after_beat_is_stale(self):
        clock = [0.0]
        beats = iter([str(min(i, 30)) for i in range(200)])
        relay.watch(20, read=lambda: next(beats), clock=lambda: clock[0],
                    sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        self.assertEqual(clock[0], 30 + 21)


# ── 容器入口 ──────────────────────────────────────────────────────────────────

class FakeChild:
    pid = 4321

    def __init__(self, rc=None):
        self.returncode = rc

    def poll(self):
        return self.returncode

    def wait(self):
        return self.returncode


class TestEntry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ea_exec_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock, self.beating, self.killed = 0.0, False, []

    def sleep(self, seconds):
        self.clock += seconds
        if self.clock > 500:
            raise AssertionError("看門沒收掉子行程")
        if self.beating:
            (self.root / "hb").write_text(str(self.clock), encoding="utf-8")

    def run_child(self, child, *args, **kwargs):
        def killpg(pid, sig):
            self.killed.append(pid)
            child.returncode = -9
        fake_time = SimpleNamespace(monotonic=lambda: self.clock, sleep=self.sleep)
        with mock.patch.object(entry, "IN", str(self.root)), \
                mock.patch.object(entry, "time", fake_time), \
                mock.patch.object(entry.subprocess, "Popen", lambda *a, **k: child), \
                mock.patch.object(entry.os, "killpg", killpg, create=True), \
                mock.patch.object(entry.signal, "SIGKILL", 9, create=True):
            return entry.supervise(["claude"], str(self.root), *args, **kwargs)

    def test_stale_heartbeat_kills_with_75(self):
        (self.root / "hb").write_text("1", encoding="utf-8")
        self.assertEqual(self.run_child(FakeChild(), 20, 1000), 75)
        self.assertEqual((self.clock, self.killed), (21.0, [4321]))

    def test_overtime_kills_with_124(self):
        self.beating = True
        self.assertEqual(self.run_child(FakeChild(), 20, 100), 124)
        self.assertEqual((self.clock, self.killed), (101.0, [4321]))

    def test_dead_relay_kills_with_73(self):
        self.beating = True
        self.assertEqual(self.run_child(FakeChild(), 20, 100, probe=lambda: False), 73)
        self.assertEqual(self.killed, [4321])
        self.assertLess(self.clock, 10)
        self.assertEqual(self.run_child(FakeChild(rc=1), 20, 100, probe=lambda: False), 73)
        self.assertEqual(self.run_child(FakeChild(rc=0), 20, 100, probe=lambda: False), 0)

    def test_work_drops_old_report_and_gives_up_without_relay(self):
        out = self.root / "out"
        out.mkdir()
        (out / "report.md").write_text("SUMMARY: old\n", encoding="utf-8")
        fake_time = SimpleNamespace(monotonic=lambda: self.clock, sleep=self.sleep)

        def no_relay():
            raise ConnectionRefusedError
        with mock.patch.multiple(entry, WORK=str(self.root), OUT=str(out), time=fake_time,
                                 clone=lambda dst: None, dial_relay=no_relay):
            self.assertEqual(entry.work({}), entry.RC_RELAY)
        self.assertFalse((out / "report.md").exists())

    def test_forwarder_copies_bytes_both_ways(self):
        def echo(listener):
            conn, _ = listener.accept()
            with conn:
                conn.sendall(b"<" + conn.recv(100) + b">")
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        threading.Thread(target=echo, args=(listener,), daemon=True).start()
        port = listener.getsockname()[1]
        server = entry.forwarder(0, lambda: socket.create_connection(("127.0.0.1", port), 5))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with socket.create_connection(server.server_address, 5) as sock:
            sock.sendall(b"\x00raw")
            got = b""
            while chunk := sock.recv(100):
                got += chunk
        self.assertEqual(got, b"<\x00raw>")

    def test_both_sides_agree_on_constants(self):
        self.assertEqual(entry.SOCK, relay.SOCK)
        self.assertEqual(relay.KEY_ENV, container.KEY_ENV)
        model = records.Model(cli_suffix="", window_units=1)
        prov = records.Provider(name="p", host="h", base_url="https://h/x", quota="file",
                                auto=("m",), effort="high", compact_window=1, models={"m": model})
        env = providers.container_env(prov, "m")
        self.assertEqual(env["ANTHROPIC_BASE_URL"], f"http://127.0.0.1:{entry.RELAY_PORT}")
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], providers.WORKER_TOKEN)


class TestNoSkip(unittest.TestCase):
    def test_no_skip_decorator_in_ea_tests(self):
        for path in _HERE.glob("test_externalagent_*.py"):
            names = [ast.unparse(d) for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                     if isinstance(n, (ast.FunctionDef, ast.ClassDef)) for d in n.decorator_list]
            with self.subTest(path=path.name):
                self.assertEqual([n for n in names if "skip" in n.lower()], [])


if __name__ == "__main__":
    unittest.main()
