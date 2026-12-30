"""沒有主 Agent 在，任何自動路徑不得自己起 `claude`（OI-20261229-003；PRD v2.1 §4.5.17）。

受測面分兩半：
1. 靜態鎖：掃全 repo 會起 `claude`（或會起 claude 的引擎）的程式，每一站都要登記「怎麼過門」
   或「為什麼不必過門」；沒登記的新站點就紅（`TestEverySpawnSiteIsRegistered`）。
2. 行為：哨兵以外的站點——CI 自動修復、自我精進巡邏、未結項驅動器、引擎續跑、權杖刷新——
   門關著時不起任何東西，而且原本要無人視窗做的事交給在線主控（不是默默沒人做）。
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import re
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

import _selfimproving_fixtures as fx  # noqa: E402
import _selfimproving_p4_fixtures as fx4  # noqa: E402
import endurance_env  # noqa: E402
import engine_resume_job as erj  # noqa: E402
import quota_token_refresh  # noqa: E402
import sandbox_scope  # noqa: E402
import session_brief  # noqa: E402
import test_ciwait_repair as cr  # noqa: E402
import test_openitems_drive as od  # noqa: E402
import test_openitems_helm as oh  # noqa: E402

from lib.ciwait import localfacts, repair, stopgate  # noqa: E402
from lib.openitems import drive  # noqa: E402

SWITCH = "AUTOSDD_HEADLESS_AUTOSTART"


def setUpModule() -> None:
    fx.setup("nma_gate_")


def tearDownModule() -> None:
    fx.teardown()


def closed():
    """門關著（預設值）：即使這台機器設了放行開關，本檔的斷言也照預設判。"""
    return mock.patch.dict(os.environ, {SWITCH: ""})


def opened():
    return mock.patch.dict(os.environ, {SWITCH: "1"})


# ═══════════════════════════════ 靜態鎖 ═══════════════════════════════════════
#: 掃描根（相對 repo）。`LATEST` 於掃描時換成版本號最大的 AISDLC_SDD_v*（凍結舊版不掃）。
SCAN_ROOTS = ("tools", ".claude/hooks", "AutoClaude/tools", "AutoClaude/autoclaude",
              "AgentConsole/engine-bridge", "AISDLC_SDD/scripts", "AISDLC_SDD/LATEST")
#: 測試載具與人親手跑的探針：不在掃描範圍。真機案例若由未結項驅動器代跑，由驅動器那道門擋。
EXEMPT_PREFIXES = ("tools/lib/realverify/", "tools/probe/")
EXEMPT_PARTS = {"tests", "node_modules", ".venv", "__pycache__"}
SUFFIXES = {".py", ".ps1", ".sh"}
BUILDERS = {"resume_argv", "fresh_argv", "probe_argv", "choose_resume_route"}
GATE_CALLS = {"headless_autostart_refusal", "headless_refusal", "resume_refusal",
              "main_agent_refusal"}  # 外部模型工作者：主控互動視窗在場才起（H9）
SCRIPT_SPAWN = re.compile(
    r"""(?:^|[\s;&|(\["'])claude(?:\.cmd|\.exe)?["']?\s+(?:-p|-r|--print|--resume)\b"""
    r"""|-m\s+autoclaude\b""")

_P = "tools/lib/"
_SDD = "AISDLC_SDD/LATEST/tools/arch_fitness/run_self_evolution"
#: 會在沒人時走到的站點 → 必須含過門呼叫的檔（每一個都要有）。
GATED = {
    "tools/session_resume_planner.py": (  # 經 no_main_window.resume_refusal，兩支都要真的呼叫
        "tools/session_resume_planner.py", "tools/lib/sessionctl/no_main_window.py"),
    _P + "quota_token_refresh.py": (_P + "quota_token_refresh.py",),
    _P + "ciwait/repair.py": (_P + "ciwait/repair.py",),
    _P + "selfimproving/patrolrun.py": (_P + "selfimproving/patrolrun.py",
                                        _P + "selfimproving/patrol.py"),
    _P + "openitems/helm.py": (_P + "openitems/driver_run.py",),
    _P + "engine_resume_job.py": (_P + "engine_resume_job.py",),
    _P + "externalagent/runner.py": (_P + "externalagent/runner.py",),
}
#: 開看得見的互動視窗（那就是主 Agent）：argv 不得帶 `-p`／`--print`。
INTERACTIVE = {
    _P + "sessionctl/handoff.py": "交棒起互動視窗",
    _P + "sessionctl/park_cli.py": "park 到點開互動視窗（`claude -r`）",
}
#: 其他不必過門的：只組 argv、人按下去才跑、只查有沒有安裝。
NOT_UNATTENDED = {
    _P + "resume_route.py": "只組 argv，不起行程；呼叫端另有登記",
    _P + "sessionctl/switch.py": "只組 argv；唯一執行者是 planner 的 _run_resume（已過門）",
    "AgentConsole/engine-bridge/app/runner.py": "人在 Console 按下執行才起引擎",
    "AgentConsole/engine-bridge/app/research/settings.py": "只查 claude 在不在 PATH，不起行程",
    _P + "selfimproving/sched.py": "只查 claude 在不在 PATH，不起行程",
    "AutoClaude/tools/ab_compare_backends.py": "人手動跑的比較工具；排程與 CI 查無呼叫",
    "AutoClaude/tools/correction_loop_verify.py": "人手動跑的驗證載具；同上",
    "AutoClaude/tools/run_bridge_e2e.py": "人手動跑的端到端載具；同上",
    _SDD + ".ps1": "人帶 -Apply 手動跑且有人工閘；.github 與排程查無呼叫",
    _SDD + ".sh": "同 .ps1",
}


def _called(node: ast.Call) -> str:
    func = node.func
    return getattr(func, "attr", None) or getattr(func, "id", "") or ""


def _py_spawns(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            first = node.args[0] if node.args else None
            if _called(node) in BUILDERS:
                return True
            if (isinstance(first, ast.Constant) and first.value == "claude"
                    and "which" in ast.unparse(node.func)):
                return True
        if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) >= 2:
            values = [getattr(e, "value", None) for e in node.elts]
            if any(a == "-m" and b == "autoclaude" for a, b in zip(values, values[1:])):
                return True
            head = node.elts[0]
            if isinstance(node, ast.List) and (values[0] == "claude" or (
                    isinstance(head, ast.BoolOp) and "'claude'" in ast.unparse(head)) or (
                    values[1] == "-p" and "claude" in ast.unparse(head).lower())):
                return True
    return False


def spawns_claude(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    if path.suffix == ".py":
        try:
            return _py_spawns(ast.parse(text))
        except SyntaxError:
            return bool(SCRIPT_SPAWN.search(text))
    return any(SCRIPT_SPAWN.search(ln) for ln in text.splitlines()
               if not ln.lstrip().startswith("#"))


def scan_sites(repo: Path) -> set[str]:
    """回「會起 claude」的檔（相對 repo；LATEST 版本目錄以 `LATEST` 表示）。"""
    found = set()
    for root in SCAN_ROOTS:
        base = repo / root
        if root.endswith("/LATEST"):
            versions = sorted((repo / "AISDLC_SDD").glob("AISDLC_SDD_v*"))
            base = versions[-1] if versions else base
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.suffix not in SUFFIXES or not path.is_file():
                continue
            inside = path.relative_to(base)
            rel = f"{root}/{inside.as_posix()}"
            if EXEMPT_PARTS & set(inside.parts) or rel.startswith(EXEMPT_PREFIXES):
                continue
            if spawns_claude(path):
                found.add(rel)
    return found


def gate_called(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8").lstrip("\ufeff"))
    return any(isinstance(n, ast.Call) and _called(n) in GATE_CALLS for n in ast.walk(tree))


class TestEverySpawnSiteIsRegistered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = scan_sites(_REPO)
        cls.known = set(GATED) | set(INTERACTIVE) | set(NOT_UNATTENDED)

    def test_new_site_must_be_registered(self):
        self.assertEqual(sorted(self.found - self.known), [],
                         "新的 claude 站點沒登記：先過 headless_autostart_refusal，再登記到本檔")

    def test_registry_has_no_stale_rows(self):
        self.assertEqual(sorted(self.known - self.found), [],
                         "登記了但掃不到：站點搬走了，或掃描範圍漏掉它所在的目錄")

    def test_every_gated_site_really_calls_the_gate(self):
        for site, gates in GATED.items():
            for gate_file in gates:
                with self.subTest(site=site, gate=gate_file):
                    self.assertTrue(gate_called(_REPO / gate_file), "過門呼叫不見了")

    def test_interactive_sites_never_go_headless(self):
        for site in INTERACTIVE:
            tree = ast.parse((_REPO / site).read_text(encoding="utf-8"))
            lists = [[getattr(e, "value", None) for e in n.elts]
                     for n in ast.walk(tree) if isinstance(n, ast.List)]
            headless = [v for v in lists if "claude" in str(v) and {"-p", "--print"} & set(v)]
            with self.subTest(site=site):
                self.assertEqual(headless, [])

    def test_reconciles_with_the_side_effect_site_registry(self):
        """`sandbox_scope.SITES` 裡會起 claude 的兩類（headless／spawn），本鎖都要認得。"""
        modules = {"tools/" + s.module.replace(".", "/") + ".py"
                   for s in sandbox_scope.SITES if s.kind in ("headless", "spawn")}
        self.assertEqual(sorted(modules - self.known), [])

    def test_seeded_site_in_every_root_is_caught(self):
        """鎖自己的自證：每個掃描目錄放一支沒登記的站點，都要被抓到（少掃一個目錄即紅）。"""
        dirs = ("tools/lib", ".claude/hooks", "AutoClaude/tools", "AutoClaude/autoclaude",
                "AgentConsole/engine-bridge/app", "AISDLC_SDD/scripts",
                "AISDLC_SDD/AISDLC_SDD_v0.99/tools")
        with tempfile.TemporaryDirectory(prefix="nma_lock_seed_") as tmp:
            for n, rel in enumerate(dirs):
                folder = Path(tmp) / rel
                folder.mkdir(parents=True)
                (folder / f"seed_{n}.py").write_text(
                    'import shutil\nexe = shutil.which("claude")\n', encoding="utf-8")
            (Path(tmp) / "tools" / "seed.ps1").write_text("claude -p hi\n", encoding="utf-8")
            (Path(tmp) / "tools" / "seed.sh").write_text(
                "python -m autoclaude pb.yaml\n", encoding="utf-8")
            (Path(tmp) / "tools" / "comment_only.sh").write_text(
                "# claude -p 只是註解\n", encoding="utf-8")
            got = scan_sites(Path(tmp))
        self.assertEqual(len(got), len(dirs) + 2, sorted(got))

    def test_each_python_spawn_shape_is_recognised(self):
        shapes = ('x = resume_route.fresh_argv(c, "p", d)', 'x = [py, "-m", "autoclaude", pb]',
                  'x = [claude or "claude", "-r", sid]', 'x = ["claude", "-p", "hi"]',
                  'x = [claude_exe, "-p", "hi"]', 'x = (deps.which or shutil.which)("claude")')
        for shape in shapes:
            with self.subTest(shape=shape):
                self.assertTrue(_py_spawns(ast.parse(shape)))
        self.assertFalse(_py_spawns(ast.parse('"""claude -p 只是說明"""\nx = ["git", "-p"]')))

    def test_the_switch_is_not_written_into_any_config_file(self):
        """放行開關只認行程環境：寫進參數檔或設定檔＝預設就放行了。"""
        for rel in ("env.shared", ".env", ".claude/settings.json", ".claude/settings.local.json",
                    _P + "quota_policy_env.py"):
            path = _REPO / rel
            if path.is_file():
                with self.subTest(rel=rel):
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                    # 逐行判定：註解裡提到開關名是合法引用，其他任何一行出現都算寫進設定。
                    self.assertEqual(
                        [ln for ln in lines
                         if SWITCH in ln and not ln.lstrip().startswith(("#", "//"))], [])


# ═══════════════════════════════ CI 自動修復 ══════════════════════════════════
class TestCiRepair(cr._Base, unittest.TestCase):
    def test_closed_gate_touches_nothing(self):
        asked = []

        def no_github(argv):
            asked.append(argv)
            raise AssertionError(f"門關著不得打 GitHub：{argv}")
        deps = self.deps(claude=lambda: self.fail("門關著不得找 claude"))
        with closed():
            out = repair.attempt(cr.board([cr.fixing()]), run=no_github, now=cr.NOW, deps=deps)
        self.assertEqual(out.reason, "no_main_agent", out.line())
        self.assertEqual((asked, self.spawns, self.comments()), ([], [], []))

    def test_closed_gate_refuses_to_install_but_still_removes(self):
        seen = []
        backend = SimpleNamespace(register=lambda *a, **k: seen.append("register") or "t",
                                  unregister=lambda task: seen.append("remove") or True,
                                  list_tasks=lambda prefix: {})
        with closed():
            rc, line = repair.schedule("install", backend, _REPO, cr.NOW)
            self.assertEqual(repair.schedule("remove", backend, _REPO, cr.NOW)[0], 0)
        self.assertNotEqual(rc, 0)
        self.assertIn("no_main_agent", line)
        self.assertEqual(seen, ["remove"])

    def test_dispatcher_fact_never_asks_for_an_install_while_closed(self):
        backend = SimpleNamespace(list_tasks=lambda prefix: {})
        with closed():
            self.assertEqual(localfacts.dispatcher(_REPO, cr.NOW, backend), "")
            backend = SimpleNamespace(list_tasks=lambda prefix: {repair.TASK_NAME: "t"})
            said = localfacts.dispatcher(_REPO, cr.NOW, backend)
        self.assertIn("--board-dispatch-remove", said)
        self.assertNotIn("--board-dispatch-install", said)

    def test_backlog_sync_moves_to_the_online_master(self):
        """派修排程卸除後，缺陷群仍要進主控積壓：改由在線主控的背景對帳做。"""
        (self.tmp / ".git").mkdir()
        calls = []
        self.patch(localfacts, "_sync_backlog", lambda *a: calls.append(a) or ([], {}))
        self.patch(localfacts.board_mod, "load", lambda _r: cr.board([cr.fixing()]))
        with closed():
            self.assertEqual(localfacts.backlog(self.tmp, cr.NOW, self.gh), "")
        self.assertEqual(len(calls), 1)
        with opened():
            localfacts.backlog(self.tmp, cr.NOW, self.gh)
        with closed():
            localfacts.backlog(self.tmp / "linked_worktree", cr.NOW, self.gh)
        self.assertEqual(len(calls), 1, "門開著由派修排程做；linked worktree 不寫帳本")

    def test_backlog_sync_failure_is_said_not_swallowed(self):
        (self.tmp / ".git").mkdir()

        def boom(_run):
            raise cr.ReadError("HTTP 401")
        self.patch(localfacts.board_mod, "load", boom)
        with closed():
            self.assertIn("沒進主控積壓", localfacts.backlog(self.tmp, cr.NOW, self.gh))

    def test_stop_gate_hands_the_red_to_the_online_master(self):
        now = 1_800_000_000.0
        stopgate.write_cache(at=now, rc=0, check="ok", red_gate={
            "rc": 1, "reason": "", "line": "l", "work": ["run 1（wf）：尚未修好"], "ids": ["1"]})
        text = stopgate.stop_gate(now, remember=False).block
        self.assertIn("在線主控", text)
        self.assertNotIn("派修後", text)


# ═══════════════════════════════ 自我精進巡邏 ═════════════════════════════════
class TestSelfImprovingPatrol(fx4.P4TestCase):
    def events_of(self, root: Path, kind: str) -> list[dict]:
        return [e for e in fx4.ledger(root) if e["kind"] == kind]

    def test_due_cell_opens_no_run_and_waits_for_the_master(self):
        root = self.enabled_repo()
        rig = fx4.Rig()
        with closed():
            rc, out, err = self.beat(root, fx4.O + fx4.H, rig)
            self.beat(root, fx4.O + 2 * fx4.H, rig)
            status = self.status(root)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual((self.events_of(root, "run.open"), len(rig.spawner.calls)), ([], 0))
        self.assertEqual([e["reason"] for e in self.events_of(root, "sched.skip")],
                         ["no-main-agent"], "同一格只記一筆")
        self.assertIn(status["schedule"]["ran_this_cell"], (False, None))

    def test_open_run_is_not_researched_or_spawned(self):
        """Console 要求的運轉已開著：門關著時保持開啟等主控，不抓網路、不起視窗。"""
        root = fx4.p4_base(events=[fx4.sched_set_ev(fx4.O), fx.run_open_ev(1)])
        rig = fx4.Rig()
        with closed():
            rc, out, err = self.beat(root, fx4.O + fx4.H, rig)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(rig.spawner.calls), 0)
        self.assertNotIn("research", [a[0] for a in rig.verbs_log])

    def test_opening_brief_says_the_due_run_is_waiting(self):
        obj = {"events_detected": [], "unavailable": [], "open_runs": [], "pending_props": [],
               "console_pending": {"status": "read", "count": 0},
               "measure": {"status": "read", "windows": []},
               "capacity": {"status": "read", "over_cap": []},
               "schedule": {"enabled": True, "ran_this_cell": False,
                            "last_skip": {"reason": "no-main-agent"}}}
        line = session_brief.si_status_line(_REPO, build=lambda _r: obj)
        self.assertIn("到期", line)
        self.assertIn("主控", line)


# ═══════════════════════════════ 未結項驅動器 ═════════════════════════════════
class TestOpenItemsDriver(od.DriverTestCase):
    def assert_handed_over(self, item_id: str, line: str) -> None:
        self.assertIn("OPENITEMS_DRIVER=handed_to_main", line)
        item = self.item(item_id)
        self.assertEqual((item["kind"], item["state"], item["attempts"]), ("work", "queued", 0))
        self.assertEqual(self.of(item_id, "start") + self.of(item_id, "attempt"), [])
        self.assertEqual(self.backend.tasks, {}, "交出去後不得留排程")

    def of(self, item_id: str, name: str) -> list[dict]:
        return [e for e in self.events(item_id) if e["ev"] == name]

    def armed(self) -> str:
        item_id = self.open_item()
        self.drive_item(item_id)
        return item_id

    def test_engine_helm_never_starts_and_the_item_goes_to_the_master(self):
        item_id = self.armed()
        engine = oh.FakeEngine(self)
        deps = self.deps(helm_mode=lambda _r: "autoclaude", helm_engine=engine,
                         run=mock.Mock(side_effect=AssertionError("不得改走本機指令耗掉嘗試")))
        with closed():
            line = self.fire(item_id, deps)
        self.assert_handed_over(item_id, line)
        self.assertEqual(engine.calls, [])

    def test_a_token_spending_case_is_not_run_unattended(self):
        item_id = self.armed()
        deps = self.deps(helm_mode=lambda _r: "off",
                         run=mock.Mock(side_effect=AssertionError("花 token 的案例不得代跑")))
        with closed():
            line = self.fire(item_id, deps)
        self.assert_handed_over(item_id, line)

    def test_a_zero_token_case_still_runs(self):
        item_id = self.armed()
        zero = lambda _c: drive.CaseInfo(wall_minutes=60, spends_claude_tokens=False)  # noqa: E731
        with closed():
            line = self.fire(item_id, self.deps(helm_mode=lambda _r: "off", case_info=zero))
        self.assertIn("OPENITEMS_DRIVER=pass", line)


# ═══════════════════════════════ 引擎續跑 ═════════════════════════════════════
class TestEngineResume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="nma_engine_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pb = self.tmp / "pb.yaml"
        self.pb.write_text("x: 1\n", encoding="utf-8")
        self.disarmed, self.spawned = [], []
        backend = SimpleNamespace(disarm=lambda label: self.disarmed.append(label) or 0)
        for patch in (mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": str(self.tmp / "trace")}),
                      mock.patch.object(erj.sb, "select", lambda: backend),
                      mock.patch.object(erj.sched_isolation, "tick_gate", lambda *a, **k: None),
                      mock.patch.object(erj.subprocess, "run", self._spawn)):
            patch.start()
            self.addCleanup(patch.stop)

    def _spawn(self, argv, **_kw):
        self.spawned.append(argv)
        return SimpleNamespace(returncode=0)

    def fire(self) -> int:
        at = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat()
        return erj.run_job("job-1", str(self.pb), str(self.tmp), None, at)

    def test_closed_gate_leaves_a_handoff_and_removes_itself(self):
        with closed():
            rc = self.fire()
        self.assertEqual((rc, self.spawned, self.disarmed), (0, [], ["job-1"]))
        banner = endurance_env.unattended_outcome_banner()
        self.assertIn("-m autoclaude", banner)
        self.assertIn(str(self.pb), banner)
        self.assertEqual(endurance_env.unattended_outcome_banner(), "", "同一件事只通知一次")

    def test_open_gate_still_runs_the_engine(self):
        with opened():
            self.fire()
        self.assertEqual(len(self.spawned), 1)

    def test_registration_says_it_will_only_notify(self):
        argv = ["--playbook", str(self.pb), "--at", "2030-01-01T09:00:00+08:00"]
        for gate, want in ((closed, True), (opened, False)):
            out = io.StringIO()
            with gate(), mock.patch.object(erj, "arm", lambda *a, **k: (0, "cred")), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(erj.main(argv), 0)
            self.assertEqual("只會通知" in out.getvalue(), want, out.getvalue())


# ═══════════════════════════════ 權杖刷新 ═════════════════════════════════════
class TestQuotaTokenRefresh(unittest.TestCase):
    def test_closed_gate_never_starts_claude_nor_takes_the_latch(self):
        ran = []
        with tempfile.TemporaryDirectory(prefix="nma_token_") as tmp, \
                mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": tmp,
                                             "AUTOSDD_QUOTA_CACHE_DIR": tmp}):
            kw = {"run": lambda argv, prompt: ran.append(argv) or 0, "which": lambda _n: "stub"}
            with closed():
                self.assertFalse(quota_token_refresh.refresh_once(**kw))
            self.assertEqual((ran, sorted(os.listdir(tmp))), ([], []))
            with opened():
                self.assertTrue(quota_token_refresh.refresh_once(**kw))
        self.assertEqual(len(ran), 1)


if __name__ == "__main__":
    unittest.main()
