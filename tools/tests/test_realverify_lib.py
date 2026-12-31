"""realverify 函式庫判準的單元測試（假逐字稿；**不算 E2E**，E2E 是 realverify run 本身）。

WHY：載具自己的判準寫錯會讓整批 E2E 假綠，所以記錄格式斷言、清理邊界、排程名前綴、
runner rc 對映都要有可失敗的測試。
"""

from __future__ import annotations

import contextlib
import importlib.util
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
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from _bounded_wait import wait_for_exit, wait_until  # noqa: E402

from lib.realverify import cases as rv_cases  # noqa: E402
from lib.realverify import driver, interactive, ledger, quota_preflight, runner, sched  # noqa: E402
from lib.realverify.cases import quotawall_census as qw_census  # noqa: E402
from lib.realverify.cases import quotawall_plan as quotawall_plan  # noqa: E402
from lib.realverify.cases import quotawall_watch_wall as quotawall_wall  # noqa: E402
from lib.realverify.cases.sessionctl_park import force_rmtree, write_quota  # noqa: E402
from lib.realverify.driver import EnvMissing, _kill_tree  # noqa: E402
from lib.realverify.sandbox import (  # noqa: E402
    PROBE_HOOK_SRC,
    Sandbox,
    cleanup_handoff_for,
    main_checkout_root,
    slug_of,
)
from lib.realverify.transcript import Transcript, find_transcript  # noqa: E402
from lib.sessionctl import watch_wake  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"

_MODULE_PATCHES: list = []


def setUpModule():
    """本檔的測試都不得碰真環境：租約帳指到 tmp、行程列舉／快照／開頭重放換成空殼（真快照與真重放在
    `test_realverify_se_*.py` 以假家目錄驗；這裡只驗載具本身的行為）。"""
    from lib.realverify import leases, leases_discover, leases_undo  # noqa: PLC0415
    tmp = tempfile.TemporaryDirectory()
    _MODULE_PATCHES.append(tmp)
    for p in (mock.patch.object(leases, "LEASE_DIR", Path(tmp.name) / "leases"),
              mock.patch.object(leases_undo, "list_procs", return_value=[]),
              mock.patch.object(runner, "_take", return_value=None),
              mock.patch.object(leases_discover, "preflight", return_value=([], {}))):
        p.start()
        _MODULE_PATCHES.append(p)


def tearDownModule():
    for p in reversed(_MODULE_PATCHES):
        p.stop() if hasattr(p, "stop") else p.cleanup()
    _MODULE_PATCHES.clear()


def _write_transcript(d: Path, recs: list[dict]) -> Path:
    p = d / f"{SID}.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    return p


RECS = [
    {"type": "user", "timestamp": "2026-11-18T00:00:00.000Z"},
    {"attachment": {"type": "hook_blocking_error", "hookEvent": "Stop",
                    "blockingError": {"blockingError": "請先 --finalize", "command": "x"}},
     "type": "attachment"},
    {"attachment": {"type": "hook_system_message", "hookEvent": "Stop", "content": "看管中"},
     "type": "attachment"},
    {"type": "system", "subtype": "informational", "level": "warning", "preventContinuation": True,
     "content": "UserPromptSubmit operation blocked by hook:\nR\n\nOriginal prompt: x"},
    {"type": "system", "subtype": "stop_hook_summary", "hookErrors": ["e"],
     "hookInfos": [{"command": "c"}]},
    {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-11-18T01:00:00.000Z"},
]


class TranscriptAssertionsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tr = Transcript(_write_transcript(Path(self._td.name), RECS))

    def test_blocking_error_matches_event_and_text(self):
        self.assertTrue(self.tr.has_blocking_error("Stop", "--finalize"))
        self.assertFalse(self.tr.has_blocking_error("Stop", "不存在的字"))  # 內容比對要真的能失敗
        self.assertFalse(self.tr.has_blocking_error("PreToolUse", ""))  # 事件名要真的比對

    def test_system_message_and_ups_block(self):
        self.assertTrue(self.tr.has_system_message("Stop", "看管中"))
        self.assertFalse(self.tr.has_system_message("SessionStart", "看管中"))
        self.assertTrue(self.tr.user_prompt_blocked())
        self.assertFalse(self.tr.user_prompt_blocked("沒這字"))

    def test_ups_block_needs_prevent_continuation_and_prefix(self):
        recs = [dict(RECS[3], preventContinuation=False), dict(RECS[3], content="其他資訊")]
        with tempfile.TemporaryDirectory() as d:
            tr = Transcript(_write_transcript(Path(d), recs))
            self.assertFalse(tr.user_prompt_blocked())

    def test_compact_boundary_after(self):
        self.assertTrue(self.tr.has_compact_boundary_after())
        self.assertTrue(self.tr.has_compact_boundary_after("2026-11-18T00:30:00Z"))
        self.assertFalse(self.tr.has_compact_boundary_after("2026-11-18T02:00:00Z"))

    def test_coords_use_one_based_line_numbers(self):
        r = self.tr.hook_blocking_errors("Stop")[0]
        self.assertEqual(self.tr.coords(r), f"{SID[:8]}:2")

    def test_find_transcript_by_sid_and_garbage_lines_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / "slug"
            sub.mkdir()
            p = sub / f"{SID}.jsonl"
            p.write_text("not json\n" + json.dumps(RECS[0]) + "\n", encoding="utf-8")
            self.assertEqual(find_transcript(SID, Path(d)), p)
            self.assertEqual(len(Transcript(p).recs), 1)
            self.assertIsNone(find_transcript("00000000-0000-0000-0000-000000000000", Path(d)))


class _FakeCarrierMixin:
    """組沙盒設定（寫 hook 條目）的測試不真跑 claude，不該依賴 repo `.venv` 存在（CI runner 沒有）。

    WHY：`venv_python()` 載具缺席拒跑是生產行為（OI-20261207-010，`VenvPythonCarrierTest` 鎖住）；
    這裡只把「載具路徑」換成假字串，驗的是沙盒組態邏輯。"""

    def setUp(self):
        super().setUp()
        p = mock.patch("lib.realverify.sandbox.venv_python", return_value="fake-carrier-python")
        p.start()
        self.addCleanup(p.stop)


class SandboxTest(_FakeCarrierMixin, unittest.TestCase):
    def test_slug_matches_claude_code_rule(self):
        got = slug_of(r"C:\Users\a b\T_1")  # platform-ok: 純字串轉換
        self.assertEqual(got, "C--Users-a-b-T-1")

    def test_handoff_cleanup_only_touches_own_sid_and_rejects_short_sid(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            mine = [base / f"{SID}_20261118T000000Z.md", base / f"{SID}_20261118T000000Z.sealed"]
            other = base / "99999999-2222-3333-4444-555555555555_x.md"
            for p in [*mine, other]:
                p.write_text("x", encoding="utf-8")
            gone = cleanup_handoff_for(SID, base)
            self.assertEqual(sorted(gone), sorted(p.name for p in mine))
            self.assertTrue(other.exists())  # 別人的絕不刪
            with self.assertRaises(ValueError):
                cleanup_handoff_for(SID[:8], base)  # 前綴會誤傷，直接拒絕

    def test_create_and_cleanup_roundtrip_leaves_nothing(self):
        sb = Sandbox.create()
        root = sb.root
        self.assertTrue((root / ".git").is_dir())
        self.assertTrue((root / ".claude" / "rv_probe_hook.py").is_file())
        sb.add_probe_hooks()
        s = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(s["hooks"]), {"SessionStart", "UserPromptSubmit", "Stop"})
        repo = str(Path(__file__).resolve().parents[2])
        self.assertFalse(str(root).startswith(repo))  # 沙盒必須在 repo 外
        notes = sb.cleanup()
        self.assertFalse(root.exists(), notes)

    def test_repo_hook_entry_is_absolute_not_launcher(self):
        sb = Sandbox.create(probe_hook=False)
        self.addCleanup(sb.cleanup)
        sb.add_repo_hook("Stop", ".claude/hooks/check_claim_provenance.py")
        entry = sb.settings["hooks"]["Stop"][0]["hooks"][0]
        self.assertTrue(Path(entry["args"][0]).is_absolute())
        self.assertNotIn("_hook_launcher", json.dumps(entry))  # 沙盒中啟動器必 fail-open 假綠
        with self.assertRaises(FileNotFoundError):
            sb.add_repo_hook("Stop", ".claude/hooks/nope.py")

    def test_env_drops_parent_session_vars(self):
        with mock.patch.dict("os.environ", {"CLAUDECODE": "1"}):  # 離開時還原原值，不是 pop
            sb = Sandbox(root=Path(tempfile.gettempdir()))
            self.assertNotIn("CLAUDECODE", sb.env())
            self.assertEqual(sb.env()["AUTOSDD_SENTINEL_OFF"], "1")

    def test_probe_hook_source_compiles(self):
        compile(PROBE_HOOK_SRC, "rv_probe_hook.py", "exec")


class SchedNamingTest(unittest.TestCase):
    def test_every_name_carries_the_rv_prefix(self):
        self.assertEqual(sched.rv_name("x"), "AutoSDD_RealVerify_x")
        self.assertEqual(sched.rv_name("AutoSDD_RealVerify_y"), "AutoSDD_RealVerify_y")

    def test_lock_is_exclusive_and_released(self):
        tmp = tempfile.TemporaryDirectory()  # 私有鎖檔：真全域鎖可能正被同機 realverify 案例持有
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(sched, "LOCK_PATH", Path(tmp.name) / "sched.lock"):
            with sched.sched_lock(timeout_s=2):
                self.assertTrue(sched.LOCK_PATH.exists())
                with self.assertRaises(TimeoutError), sched.sched_lock(timeout_s=1):
                    pass
            self.assertFalse(sched.LOCK_PATH.exists())


class Qw15NotifyEnvTest(unittest.TestCase):
    """RV-QW15 開通知輪：job 端拿到的環境不得把偏好關掉（原本 sink 恆 0 則）。"""

    def test_only_the_on_round_lets_the_marker_preference_through(self):
        from lib import endurance_env  # noqa: PLC0415
        from lib.realverify.cases import quotawall_park_fire as fire  # noqa: PLC0415
        from lib.sessionctl import park_announce, quotawall_schema  # noqa: PLC0415

        base = {"AUTOSDD_DESKTOP_NOTIFY": ""}
        with mock.patch.object(fire, "sentinel_env", side_effect=lambda _sb: dict(base)):
            for tag, want in (("on", True), ("off", False)):
                env = fire._qw15_register_env(None, tag)  # noqa: SLF001
                argv = endurance_env.job_env_argv(env, sandbox=True)
                job = dict(x.split("=", 1) for x in argv if "=" in x)
                marker = {quotawall_schema.MK_DESKTOP_NOTIFY: "1"}
                self.assertEqual(park_announce.notify_enabled(marker, job), want, (tag, argv))


class SandboxPackageSealsTest(unittest.TestCase):
    """沙盒交接包的主控層要過得了產品的封存完整性檢查（RV-QW12 的 `--finalize` rc=1）。"""

    def test_filled_main_layer_has_no_completeness_problem(self):
        from lib.realverify.cases.sessionctl_park import filled_main  # noqa: PLC0415
        from lib.sessionctl import handoff, handoff_check  # noqa: PLC0415

        text = "# 交接包\n\n## 主控層\n\n" + handoff._skeleton() + "\n"  # noqa: SLF001
        self.assertEqual(handoff_check.problems(filled_main(text), 2), [])


class RunnerTest(unittest.TestCase):
    def _case(self, cid, fn, long=False):
        return rv_cases.Case(cid, "fake", fn, (), long, False)

    def test_pass_fail_env_map_to_rc_0_1_2_and_never_skip_green(self):
        def ok(ctx):
            ctx.evidence("e1")

        def bad(ctx):
            ctx.check(False, "boom")

        def env(ctx):
            raise EnvMissing("no claude")

        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / "L.md"
            self.assertEqual(runner.run("t", [self._case("RV-T-ok", ok)], ledger_path=led), 0)
            both = [self._case("RV-T-ok", ok), self._case("RV-T-bad", bad)]
            self.assertEqual(runner.run("t", both, ledger_path=led), 1)
            self.assertEqual(runner.run("t", [self._case("RV-T-env", env)], ledger_path=led), 2)
            rows = [x for x in led.read_text(encoding="utf-8").splitlines() if x.startswith("| 20")]
            self.assertEqual(len(rows), 3)  # 每次 run 追加一列
            self.assertIn("RV-T-bad", rows[1])

    def test_every_failed_item_is_named_in_the_log(self):
        def bad(ctx):
            ctx.check(False, "2 項不符：\n改名行程應仍在\n包不得有 .resumed")

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runner.run("t", [self._case("RV-T-two", bad)], write_ledger=False)
        self.assertIn("detail: 改名行程應仍在", out.getvalue())
        self.assertIn("detail: 包不得有 .resumed", out.getvalue())

    def test_unexpected_exception_is_a_failure_not_a_skip(self):
        def crash(ctx):
            raise KeyError("x")

        self.assertEqual(runner.run_case(self._case("RV-T-crash", crash)).status, "fail")

    def test_cleanup_error_never_hides_the_case_failure(self):
        def body(ctx):
            try:
                ctx.check(False, "真正的失敗")
            finally:
                raise NotADirectoryError("清理炸了")

        out = runner.run_case(self._case("RV-T-mask", body))
        self.assertEqual(out.status, "fail")
        self.assertTrue(out.detail.startswith("真正的失敗"), out.detail[:200])
        self.assertIn("清理階段另拋：NotADirectoryError", out.detail)

    def test_a_deliberately_suppressed_context_is_not_dug_up(self):
        def body(ctx):
            try:
                ctx.check(False, "刻意吞掉的前一個錯")
            except AssertionError:
                raise ValueError("新的錯") from None

        out = runner.run_case(self._case("RV-T-suppressed", body))
        self.assertTrue(out.detail.startswith("ValueError: 新的錯"), out.detail[:200])

    def test_a_close_that_raises_is_residue_not_a_crash(self):
        with mock.patch.object(rv_cases.CaseContext, "close", side_effect=OSError("關不掉")):
            out = runner.run_case(self._case("RV-T-close", lambda ctx: ctx.evidence("e")))
        self.assertEqual(out.status, "fail")
        self.assertIn("RESIDUE cleanup OSError", out.detail)

    def test_force_rmtree_tolerates_the_git_file_of_a_linked_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".git"
            p.write_text("gitdir: x\n", encoding="utf-8")
            force_rmtree(p)
            self.assertTrue(p.is_file())

    def test_quota_is_written_where_a_worktree_sandbox_env_points(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "wt"
            root.mkdir()
            sb = interactive.WorktreeSandbox(root=root, host=Path(d) / "host")
            write_quota(sb, [])
            self.assertTrue((Path(sb.env()["AUTOSDD_QUOTA_CACHE_DIR"]) / "autosdd_quota.json")
                            .is_file())

    def test_select_excludes_long_unless_asked(self):
        reg = {"A": self._case("A", None), "B": self._case("B", None, long=True)}
        short = runner.select(reg, case_id=None, family="fake", all_=False, long=False)
        self.assertEqual([c.id for c in short], ["A"])
        full = runner.select(reg, case_id=None, family="fake", all_=False, long=True)
        self.assertEqual(len(full), 2)
        self.assertEqual(runner.select(reg, case_id="ZZ", family=None, all_=False, long=False), [])

    def test_ledger_header_written_once_and_pipes_escaped(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "L.md"
            ledger.append_row("a|b", "pass", 1, [], ["x"], 1.0, p)
            ledger.append_row("c", "fail", 2, ["RV-1"], [], 2.0, p)
            txt = p.read_text(encoding="utf-8")
            self.assertEqual(txt.count("# RealVerify 結果帳本"), 1)
            self.assertIn("a\\|b", txt)


def _kept_to(d: str):
    """把失敗證據的持久目錄指到測試暫存（不污染真 `~/.autosdd/realverify_kept`）。"""
    return mock.patch.object(rv_cases, "kept_dir", lambda: Path(d))


class FailureEvidenceIsKeptTest(_FakeCarrierMixin, unittest.TestCase):
    """tools/lib/realverify/runner.py＋sandbox.py：失敗時沙盒逐字稿與 hook 輸出在清理前被保留。

    WHY（R216 複審 P3-c）：RV-C4 低頻逾時 291 秒，沙盒逐字稿隨清理一起刪掉，根因再也查不到。
    證據只在失敗時留；通過的案例照舊清乾淨（不累積殘留）。"""

    def _failing_case(self, fail: bool):
        def fn(ctx):
            sb = ctx.sandbox()
            (sb.root / "hook_events.jsonl").write_text('{"ev":"Stop"}\n', encoding="utf-8")
            (sb.root / "debug_abc123.log").write_text("dbg", encoding="utf-8")
            tdir = Path.home() / ".claude" / "projects" / slug_of(sb.root)
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / f"{sb.sid}.jsonl").write_text('{"type":"user"}\n', encoding="utf-8")
            self.sb_root = sb.root
            ctx.check(not fail, "boom")
        return rv_cases.Case("RV-T-keep", "fake", fn, (), False, False)

    def test_a_failed_case_keeps_transcript_and_hook_output_a_passing_one_keeps_nothing(self):
        with tempfile.TemporaryDirectory() as d, _kept_to(d):
            ok = runner.run_case(self._failing_case(False))
            self.assertEqual(ok.status, "pass")
            self.assertEqual(list(Path(d).iterdir()), [], "通過的案例不得留證據")
            bad = runner.run_case(self._failing_case(True))
            self.assertEqual(bad.status, "fail")
            kept = [p for p in Path(d).iterdir() if p.name.startswith("RV-T-keep_")]
            self.assertEqual(len(kept), 1)
            self.assertIn(str(kept[0]), bad.detail, "失敗訊息必須印出保留路徑")
            self.assertTrue(any(str(kept[0]) in e for e in bad.evidence), "保留路徑要進帳本證據")
            box = next(kept[0].iterdir())
            names = {p.name for p in box.rglob("*") if p.is_file()}
            self.assertTrue({"hook_events.jsonl", "debug_abc123.log"} <= names, names)
            self.assertTrue(any(n.endswith(".jsonl") and n != "hook_events.jsonl" for n in names),
                            f"逐字稿沒被保留：{names}")
        self.assertFalse(self.sb_root.exists(), "保留證據後沙盒仍必須清掉")

    def test_env_missing_keeps_nothing(self):
        def fn(ctx):
            ctx.sandbox()
            raise EnvMissing("no claude")
        with tempfile.TemporaryDirectory() as d, _kept_to(d):
            out = runner.run_case(rv_cases.Case("RV-T-env2", "fake", fn, (), False, False))
            self.assertEqual(out.status, "env")
            self.assertEqual(list(Path(d).iterdir()), [])


class TimeoutKillsTheWholeTreeTest(unittest.TestCase):
    """tools/lib/realverify/driver.py::_kill_tree：逾時要連子行程樹一起砍。

    WHY（R216 複審 P3-c）：RV-C4 逾時時 claude 派生的背景行程活下來、握著沙盒目錄 ⇒ 清理報 RESIDUE。
    只砍本體（舊 `proc.kill()`）時，子行程的心跳檔會繼續更新。POSIX 沒有零依賴的等價做法，
    只斷言本體已死；樹的斷言限 Windows（誠實劃界，不是 skip）。"""

    def test_parent_and_child_both_stop_writing(self):
        with tempfile.TemporaryDirectory() as d:
            beat = Path(d) / "beat"
            child = ("import time,sys\nwhile True:\n"
                     f" open(r'{beat}','w').write(str(time.time())); time.sleep(0.1)\n")
            parent = ("import subprocess,sys,time\n"
                      f"subprocess.Popen([sys.executable,'-c',{child!r}])\ntime.sleep(60)\n")
            proc = subprocess.Popen([sys.executable, "-c", parent])
            wait_until(beat.exists, "前提：子行程已在寫心跳", producer=proc)
            _kill_tree(proc)
            wait_for_exit(proc)
            self.assertIsNotNone(proc.poll())
            if sys.platform == "win32":
                time.sleep(0.5)
                first = beat.stat().st_mtime
                time.sleep(0.8)
                self.assertEqual(beat.stat().st_mtime, first, "子行程仍在寫心跳＝只砍了本體")


class R217SandboxCleanupTest(unittest.TestCase):
    """R217 DEF-03（REQ-WP-44／AT-WP-47／AT-WP-48／MU-WP-08）：沙盒逐字稿目錄不再殘留。

    成因（P6）：舊 cleanup 只殺本體、`rmtree(ignore_errors=True)` 吞掉錯誤，而 claude 的子孫行程在
    cleanup
    之後還在寫逐字稿 ⇒ 目錄 mtime 晚於案例結束。修法＝先砍樹、等退出、再刪並**驗證**，刪不掉就回報
    RESIDUE（runner 已把 RESIDUE 判 fail）。路徑用 tmp 圍起來，不碰真實 `~/.claude/projects`。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.projects = Path(self._td.name) / "projects"
        self.projects.mkdir()
        patcher = mock.patch("lib.realverify.sandbox.projects_dir", lambda: self.projects)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _sandbox_with_transcripts(self) -> tuple[Sandbox, Path]:
        sb = Sandbox.create()
        folder = self.projects / slug_of(sb.root)
        folder.mkdir()
        (folder / f"{sb.sid}.jsonl").write_text("{}\n", encoding="utf-8")
        return sb, folder

    def test_at_wp_47_a_failed_transcript_dir_removal_is_reported_not_swallowed(self):
        """假 rmtree 對逐字稿目錄失敗 ⇒ cleanup 回報 `RESIDUE transcript-dir`（舊版 ignore_errors
        靜默）。"""
        sb, folder = self._sandbox_with_transcripts()
        real = shutil.rmtree

        def flaky(path, *a, **kw):
            if Path(path) == folder:
                raise PermissionError("假的：被占用")
            return real(path, *a, **kw)
        with mock.patch("lib.realverify.sandbox.shutil.rmtree", flaky), \
                mock.patch("lib.realverify.sandbox.time.sleep", lambda s: None):
            notes = sb.cleanup()
        self.assertTrue(any(n.startswith("RESIDUE transcript-dir") and "PermissionError" in n
                            for n in notes), notes)
        self.assertFalse(sb.root.exists(), "沙盒根照常刪掉；殘留只回報逐字稿目錄那一個")
        shutil.rmtree(folder)

    def test_a_leftover_process_still_writing_is_killed_before_the_directory_is_removed(self):
        """成因重現：沙盒的行程樹仍在往逐字稿目錄寫 ⇒ cleanup 先砍樹、等退出，目錄才刪得乾淨。"""
        sb, folder = self._sandbox_with_transcripts()
        child = ("import time,sys\nwhile True:\n"
                 f" open(r'{folder / 'late.jsonl'}','a').write('x'); time.sleep(0.05)\n")
        parent = ("import subprocess,sys,time\n"
                  f"subprocess.Popen([sys.executable,'-c',{child!r}])\ntime.sleep(60)\n")
        proc = subprocess.Popen(
            [sys.executable, "-c", parent], cwd=str(sb.root),
            start_new_session=(sys.platform != "win32"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        sb.procs.append(proc)
        for _ in range(100):
            if (folder / "late.jsonl").exists():
                break
            time.sleep(0.1)
        self.assertTrue((folder / "late.jsonl").exists(), "前提：子孫行程已在寫逐字稿")
        notes = sb.cleanup()
        self.assertFalse(any(n.startswith("RESIDUE") for n in notes), notes)
        self.assertFalse(folder.exists() or sb.root.exists())
        self.assertIsNotNone(proc.poll())

    def test_a_process_that_will_not_die_is_reported_as_residue(self):
        """行程退不出去（假 Popen）⇒ RESIDUE process，案例不得判綠。"""
        sb, folder = self._sandbox_with_transcripts()

        class Stubborn:
            pid = 4242

            def poll(self):
                return None

            def kill(self):
                return None

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("x", timeout)
        sb.procs.append(Stubborn())
        with mock.patch("lib.realverify.sandbox.kill_tree", lambda p: None):
            notes = sb.cleanup()
        self.assertTrue(any(n.startswith("RESIDUE process pid 4242") for n in notes), notes)
        self.assertFalse(folder.exists())

    def test_at_wp_48_sweep_keeps_live_roots_and_registry_cwd_and_removes_true_orphans(self):
        """sweep：沙盒根存在 ⇒ 留；根不存在 ∧ 無登記檔 cwd ⇒ 刪；根不存在但登記檔 cwd 指向它 ⇒ 留；
        名稱
        不含前綴的別的專案目錄絕不碰；`--dry-run` 只列不刪。"""
        tmp_root = Path(self._td.name) / "tmp"
        tmp_root.mkdir()
        sessions = Path(self._td.name) / "sessions"
        sessions.mkdir()
        alive_root = tmp_root / "AutoSDD_RealVerify_sbx_alive1"
        alive_root.mkdir()
        gone = tmp_root / "AutoSDD_RealVerify_sbx_gone01"
        used = tmp_root / "AutoSDD_RealVerify_sbx_used01"
        orphan2 = tmp_root / "AutoSDD_RealVerify_sbx_gone02"
        for p in (alive_root, gone, used, orphan2):
            (self.projects / slug_of(p)).mkdir()
        other = self.projects / "C--Users-me-Projects-real"
        other.mkdir()
        (sessions / "7.json").write_text(json.dumps({"pid": 7, "cwd": str(used)}), encoding="utf-8")
        from lib.realverify.sandbox import sweep_orphans  # noqa: PLC0415

        dry = sweep_orphans(projects=self.projects, sessions=sessions, tmp_root=tmp_root,
                            dry_run=True)
        self.assertEqual(sorted(dry["removed"]), sorted(slug_of(p) for p in (gone, orphan2)))
        self.assertTrue((self.projects / slug_of(gone)).exists(), "dry-run 不刪")
        res = sweep_orphans(projects=self.projects, sessions=sessions, tmp_root=tmp_root)
        self.assertEqual(sorted(res["removed"]), sorted(slug_of(p) for p in (gone, orphan2)))
        self.assertEqual(sorted(n for n, _w in res["kept"]),
                         sorted(slug_of(p) for p in (alive_root, used)))
        self.assertTrue((self.projects / slug_of(alive_root)).exists())
        self.assertTrue((self.projects / slug_of(used)).exists())
        self.assertTrue(other.exists(), "別的專案絕不碰")
        self.assertFalse((self.projects / slug_of(gone)).exists())

    def test_the_oldwin_prefix_is_written_to_the_sandbox_own_trace_dir(self):
        """REQ-WP-101：沙盒前綴是資料檔（`traces/oldwin/task_prefix`），不是環境變數；
        與真機前綴不同。"""
        sb = Sandbox.create()
        self.addCleanup(sb.cleanup)
        prefix = sb.oldwin_prefix()
        self.assertTrue(prefix.startswith("AutoSDD_OldWinCloseSbx_") and prefix.endswith("_"))
        self.assertNotEqual(prefix, "AutoSDD_OldWinClose_")
        self.assertEqual((sb.root / "traces" / "oldwin" / "task_prefix").read_text(encoding="utf-8")
                         .strip(), prefix)


class MainCheckoutRootTest(unittest.TestCase):
    """tools/lib/realverify/sandbox.py::main_checkout_root：worktree 內回主 checkout，否則回自己。

    WHY：RV-C3 的事故逐字稿母體住主 checkout 的專案目錄；在 worktree 跑時 slug 對不上而誤判紅。"""

    def test_worktree_resolves_to_the_main_checkout_and_plain_repo_to_itself(self):
        with tempfile.TemporaryDirectory() as d:
            main, wt = Path(d).resolve() / "main", Path(d).resolve() / "wt"
            main.mkdir()
            git = ["git", "-c", "user.email=a@b.c", "-c", "user.name=t"]
            for argv in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"],
                         ["worktree", "add", "-q", str(wt)]):
                subprocess.run([*git, "-C", str(main), *argv], check=True, capture_output=True)
            self.assertEqual(main_checkout_root(main), main)
            self.assertEqual(main_checkout_root(wt), main)
            subprocess.run([*git, "-C", str(main), "worktree", "remove", str(wt)],
                           check=True, capture_output=True)


class VenvPythonCarrierTest(unittest.TestCase):
    """sandbox.venv_python：載具缺席必須大聲（CC 對解析不到的 exec form 載具 fail-open，
    hook 靜默失效 ⇒ 負控假綠）；linked worktree 無自己的 .venv 時退主工作樹的直譯器。"""

    @staticmethod
    def _carrier(root: Path) -> Path:
        from lib.realverify.sandbox import _carrier_under  # noqa: PLC0415
        return _carrier_under(root)

    def _repo_with_worktree(self, d: str) -> tuple[Path, Path]:
        main, wt = Path(d).resolve() / "main", Path(d).resolve() / "wt"
        main.mkdir()
        git = ["git", "-c", "user.email=a@b.c", "-c", "user.name=t"]
        for argv in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"],
                     ["worktree", "add", "-q", str(wt)]):
            subprocess.run([*git, "-C", str(main), *argv], check=True, capture_output=True)
        return main, wt

    def test_no_carrier_anywhere_fails_loudly_as_env_missing(self):
        from lib.realverify.sandbox import venv_python  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as d:
            main, wt = self._repo_with_worktree(d)
            with self.assertRaises(EnvMissing) as cm:
                venv_python(wt)
            self.assertIn("fail-open", str(cm.exception))
            self.assertIn(str(self._carrier(wt)), str(cm.exception))

    def test_worktree_without_venv_borrows_the_main_checkout_interpreter(self):
        from lib.realverify.sandbox import venv_python  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as d:
            main, wt = self._repo_with_worktree(d)
            self._carrier(main).parent.mkdir(parents=True)
            self._carrier(main).write_text("", encoding="utf-8")
            self.assertEqual(venv_python(wt), str(self._carrier(main)))
            self._carrier(wt).parent.mkdir(parents=True)  # 自己有載具時優先用自己的
            self._carrier(wt).write_text("", encoding="utf-8")
            self.assertEqual(venv_python(wt), str(self._carrier(wt)))

    def test_missing_carrier_is_an_env_verdict_not_pass_or_fail(self):
        from lib.realverify.sandbox import venv_python  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as d:
            c = rv_cases.Case("RV-X", "hooks", lambda ctx: venv_python(Path(d)))
            out = runner.run_case(c)
        self.assertEqual(out.status, "env")
        self.assertIn("fail-open", out.detail)


class RegistryTest(unittest.TestCase):
    def test_discovered_cases_are_all_listed_in_protocol_json(self):
        reg = rv_cases.discover()
        proto = runner.load_protocol().get("cases", {})
        self.assertTrue(reg, "自動發現不到任何案例")
        missing = sorted(set(reg) - set(proto))
        self.assertEqual(missing, [], "已實作案例必須登記在 cases.json")
        for cid, c in reg.items():
            self.assertEqual(proto[cid]["family"], c.family, cid)

    def test_duplicate_case_id_is_rejected(self):
        rv_cases.discover()
        with self.assertRaises(ValueError):
            rv_cases.case("RV-L1", "hooks")(lambda ctx: None)


class InteractiveWindowEntryLockTest(unittest.TestCase):
    """tools/lib/realverify/interactive.py：開互動視窗只准經唯一入口（R217 F5）。

    WHY（2026-11-20 10:4x 掌舵者真機回報）：沙盒是 `git init` 新 repo＝新信任鍵，互動 claude 必跳
    信任框；繞過入口的開窗寫法就是事故形態。掃描結果必須與 `UNMIGRATED` 完全相等（新繞過紅、
    改好沒刪列也紅），runner 對 `UNMIGRATED` 判 ENV 不執行。"""

    RED = {
        "a.py::direct_console": (
            "def direct_console(ctx):\n    subprocess.Popen(['x'], creationflags="
            "subprocess.CREATE_NEW_CONSOLE)\n"
        ),
        "a.py::getattr_console": "def getattr_console(ctx):\n    f = getattr(subprocess, "
        "'CREATE_NEW_CONSOLE', 0)\n",
        "a.py::flag_literal": "def flag_literal(ctx):\n    run(['x'], creationflags=0x10)\n",
        "a.py::cli_spawn": "def cli_spawn(ctx):\n    run_cli(sb, 'handoff', '--spawn', p)\n",
        "a.py::lib_spawn": "def lib_spawn(ctx):\n    handoff.spawn(p)\n",
        "a.py::resume": "def resume(ctx):\n    park_cli.spawn_resume(sid)\n",
        "a.py::bare_claude": "def bare_claude(ctx):\n    exe = find_claude()\n"
        "    subprocess.Popen([exe, '--model', 'haiku', 'hi'])\n",
        "a.py::literal_claude": "def literal_claude(ctx):\n"
        "    subprocess.Popen(['claude', 'hi'])\n",
        # 案例改走 popen_into 後，清單是第二個位置或 rgs= 關鍵字（獨立 QA s29 P2-B）
        "a.py::popen_into_claude": "def popen_into_claude(ctx):\n"
        "    popen_into(sb.procs, ['claude', 'hi'])\n",
        "a.py::keyword_argv": "def keyword_argv(ctx):\n"
        "    popen_into(sb.procs, args=['claude', 'hi'])\n",
        "a.py::_helper": "def _helper(sb):\n    subprocess.Popen(['claude', 'hi'])\n",
        "a.py::uses_helper": "def uses_helper(ctx):\n    _helper(ctx.sandbox())\n",
    }
    GREEN = (
        "def ok_p(ctx):\n    exe = find_claude()\n    subprocess.Popen([exe, '-p', 'hi'])\n"
        "def ok_ver(ctx):\n    subprocess.run([real_claude(), '--version'])\n"
        "def ok_ps(ctx):\n    exe = 'powershell.exe'\n    subprocess.run([exe, '-NoProfile'])\n"
        "def ok_entry(ctx):\n    sb = interactive.trusted_sandbox(ctx)\n"
        "    run_cli(sb, 'handoff', '--spawn', p)\n"
        "def _h2(sb):\n    open_it(['claude', 'x'], creationflags=CREATE_NEW_CONSOLE)\n"
        "def ok_via_helper(ctx):\n    sb = trusted_sandbox(ctx)\n    _h2(sb)\n"
        "def ok_needle(ctx):\n    for needle in ('--spawn', '--fire'):\n        pass\n"
        "def ok_fake(ctx):\n    run_cli(sb, 'handoff', '--spawn', p, '--claude', exe)\n"
    )

    def test_scan_of_the_real_tree_equals_the_unmigrated_list(self):
        found = interactive.find_bypasses(interactive.realverify_sources())
        self.assertEqual(set(found), set(interactive.UNMIGRATED),
                         f"繞過入口的開窗寫法與 UNMIGRATED 不一致：{found}")

    def test_red_forms_are_caught_and_green_forms_are_not(self):
        with tempfile.TemporaryDirectory() as d:
            red, green = Path(d) / "a.py", Path(d) / "b.py"
            red.write_text("".join(self.RED.values()), encoding="utf-8")
            green.write_text(self.GREEN, encoding="utf-8")
            found = interactive.find_bypasses([red, green])
        self.assertEqual(set(found), set(self.RED), found)
        self.assertEqual(found["a.py::uses_helper"], ["經 _helper()"])

    def test_runner_refuses_an_unmigrated_case_without_running_it(self):
        ran: list[int] = []

        def rv_fake(ctx):
            ran.append(1)

        c = rv_cases.Case("RV-ZZ1", "x", rv_fake)
        key = f"{rv_fake.__module__.rsplit('.', 1)[-1]}.py::rv_fake"
        with mock.patch.object(interactive, "UNMIGRATED", frozenset({key})):
            out = runner.run_case(c)
        self.assertEqual((out.status, ran), ("env", []))
        self.assertIn("信任框", out.detail)
        self.assertEqual(runner.run_case(c).status, "pass")  # 不在名單就照常跑


class TrustGateTest(_FakeCarrierMixin, unittest.TestCase):
    """interactive.trusted_sandbox：確認不了「不跳信任框」就拒絕（ENV），絕不建出可開窗的沙盒。

    WHY：入口若在未信任時放行，開出的視窗就停在信任框——正是要根治的事故。"""

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="rvlib_")).resolve()
        self.host = self.tmp / "host"
        self.cfg = self.tmp / "claude.json"
        self.probed: list[Path] = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _trust(self, key: str, value=True):
        self.cfg.write_text(json.dumps({"projects": {key: {"hasTrustDialogAccepted": value}}}),
                            encoding="utf-8")

    def _prober(self, verdict):
        def p(cwd):
            self.probed.append(Path(cwd))
            return verdict, "fake"
        return p

    def _worktrees(self) -> str:
        return subprocess.run(["git", "-C", str(self.host), "worktree", "list", "--porcelain"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace").stdout

    def test_config_key_forms(self):
        key = interactive.host_key(self.host)
        self._trust(key)
        self.assertTrue(interactive.trusted_in_config(self.host, self.cfg))
        if sys.platform == "win32":
            self._trust(key.replace("/", "\\").lower())
            self.assertTrue(interactive.trusted_in_config(self.host, self.cfg))
        self._trust(key, value=False)
        self.assertFalse(interactive.trusted_in_config(self.host, self.cfg))
        self._trust(interactive.host_key(self.tmp))  # 父目錄信任不算（巢狀 repo）
        self.assertFalse(interactive.trusted_in_config(self.host, self.cfg))
        self.cfg.write_text("{broken", encoding="utf-8")
        self.assertFalse(interactive.trusted_in_config(self.host, self.cfg))
        self.assertFalse(interactive.trusted_in_config(self.host, self.tmp / "missing.json"))

    def test_debug_log_classification_fails_closed(self):
        self.assertEqual(interactive.classify_debug(f"x\n{interactive.READY_MARK}\n"), "ready")
        self.assertEqual(interactive.classify_debug(interactive.UNTRUSTED_MARK), "untrusted")
        self.assertEqual(interactive.classify_debug("[STARTUP] Running showSetupScreens()"),
                         "unknown")

    def test_untrusted_host_is_refused_before_any_sandbox_or_probe(self):
        with self.assertRaises(interactive.NotTrusted) as cm:
            interactive.trusted_sandbox(host=self.host, claude_json=self.cfg,
                                        prober=self._prober("ready"))
        self.assertIsInstance(cm.exception, EnvMissing)  # runner 判 ENV，不是綠
        self.assertEqual(self.probed, [])
        self.assertEqual(self._worktrees().count("worktree "), 1, "未信任時不得加任何 worktree")
        self.assertIn(interactive.host_key(self.host), str(cm.exception))  # 告訴人要信任哪把鍵

    def test_probe_not_ready_refuses_and_leaves_no_worktree(self):
        interactive.ensure_host(self.host)
        self._trust(interactive.host_key(self.host))
        with self.assertRaises(interactive.NotTrusted):
            interactive.trusted_sandbox(host=self.host, claude_json=self.cfg,
                                        prober=self._prober("unknown"))
        self.assertEqual(len(self.probed), 1)
        self.assertFalse(self.probed[0].exists(), "拒絕後沙盒目錄應已清掉")
        self.assertNotIn(str(self.probed[0]).replace("\\", "/").lower(),
                         self._worktrees().replace("\\", "/").lower())

    def test_ready_builds_a_host_worktree_sandbox_and_cleans_it(self):
        interactive.ensure_host(self.host)
        self._trust(interactive.host_key(self.host))
        sb = interactive.trusted_sandbox(host=self.host, claude_json=self.cfg,
                                         prober=self._prober("ready"))
        try:
            self.assertEqual(self.probed, [sb.root])  # 探針跑在沙盒本身
            common = subprocess.run(
                [
                    "git",
                    "-C",
                    str(sb.root),
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-common-dir",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            ).stdout
            self.assertEqual(Path(common.strip()).resolve(), (self.host / ".git").resolve())
            self.assertTrue((sb.root / ".claude" / "settings.json").is_file())
            interactive.assert_trusted(sb)
            with self.assertRaises(ValueError):
                interactive.open_window(sb, ["-p", "x"])
        finally:
            notes = sb.cleanup()
        self.assertFalse([n for n in notes if n.startswith("RESIDUE")], notes)
        self.assertFalse(sb.root.exists())
        self.assertEqual(self._worktrees().count("worktree "), 1, "沙盒 worktree 應已移除")

    def test_open_window_is_quiet_unless_asked_otherwise(self):
        """沙盒互動視窗最小化、不搶焦點；隱藏主控台不帶（OI-20261217-007）。"""
        sb = interactive.WorktreeSandbox(root=self.tmp, sid="unit", trust_verdict="ready")
        for extra, want in (({}, 7), ({"visible": False}, None)):
            with self.subTest(extra=extra), \
                    mock.patch.object(interactive, "popen_into") as popen, \
                    mock.patch.object(interactive.leases, "track_process"), \
                    mock.patch.object(Sandbox, "env", return_value={}):
                interactive.open_window(sb, ["hi"], claude="claude", **extra)
            info = popen.call_args.kwargs.get("startupinfo")
            self.assertEqual(info.wShowWindow if info else None, want if os.name == "nt" else None)

    def test_plain_sandbox_cannot_open_a_window(self):
        with self.assertRaises(interactive.NotTrusted):
            interactive.open_window(Sandbox(root=self.tmp), ["hi"])


class SealHelperSingleSourceTest(unittest.TestCase):
    """tools/lib/realverify/cases/sessionctl_handoff.py：封存共用 helper 補齊 AS-3 新增的兩項驗證
    （〈提示對帳〉與「下一步含指令」），autoswitch 家族不另存第二份（QA P2-11）。"""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="rv-seal-")
        self.addCleanup(holder.cleanup)
        self.pkg = Path(holder.name) / "pkg.md"
        self.pkg.write_text("# 交接包\n\n## 主控層\n", encoding="utf-8")

    def test_default_main_layer_next_step_passes_the_handoff_check(self) -> None:
        from lib.realverify.cases import sessionctl_handoff as sh  # noqa: PLC0415
        from lib.sessionctl import handoff_check  # noqa: PLC0415

        sh.fill_main_layer(self.pkg)
        text = self.pkg.read_text(encoding="utf-8")
        self.assertEqual(handoff_check._check_next(text, handoff_check._main(text)), [])

    def test_finalize_reconciled_answers_only_the_prompts_it_is_told_are_missing(self) -> None:
        from lib.realverify.cases import sessionctl_handoff as sh  # noqa: PLC0415

        replies = [(1, "〈提示對帳〉缺 #2（須寫…）", ""), (0, "ok", "")]
        with mock.patch.object(sh, "run_cli", side_effect=replies) as cli:
            rc, _out, _err = sh.finalize_reconciled(None, self.pkg)
        self.assertEqual((rc, cli.call_count), (0, 2))
        text = self.pkg.read_text(encoding="utf-8")
        self.assertIn("#2 已答", text)
        self.assertEqual([], [ln for ln in text.splitlines() if "#1 " in ln])

    def test_the_autoswitch_family_uses_the_shared_helper(self) -> None:
        from lib.realverify.cases import autoswitch_lib as al  # noqa: PLC0415
        from lib.realverify.cases import sessionctl_handoff as sh  # noqa: PLC0415

        self.assertIs(al.finalize_reconciled, sh.finalize_reconciled)
        self.assertFalse(hasattr(al, "seal_new"), "第二份封存 helper 不得復活")


class SchedLockScopeTest(unittest.TestCase):
    """REQ-WP-110／AT-WP-104：sched 鎖只包改排程的區段，soak 長等待不持鎖。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(sched, "LOCK_PATH", Path(self._tmp.name) / "rv_sched.lock")
        p.start()
        self.addCleanup(p.stop)
        # 短逾時：萬一有人恢復整案持鎖（MU-WP-41），巢狀取鎖要 3 秒內紅，不是卡 1800 秒
        e = mock.patch.dict("os.environ", {sched.LOCK_TIMEOUT_ENV: "3"})
        e.start()
        self.addCleanup(e.stop)

    def _held_elsewhere(self, timeout_s=1):
        try:
            with sched.sched_lock(timeout_s=timeout_s):
                return False
        except TimeoutError:
            return True

    def _run_with_probe(self, scope, body):
        """跑一個 uses_sched 案例；`body(ctx, probe)` 內 probe() 從別的執行緒取鎖。"""
        import threading  # noqa: PLC0415
        seen = []

        def probe():
            t = threading.Thread(target=lambda: seen.append(self._held_elsewhere()))
            t.start()
            t.join()
            return seen[-1]

        fn = rv_cases._locked_whole_case(lambda ctx: body(ctx, probe)) if scope == "case" \
            else (lambda ctx: body(ctx, probe))
        c = rv_cases.Case("RV-T-s", "fake", fn, (), False, True, 0, scope)
        return runner.run_case(c), seen

    def test_runner_itself_holds_no_lock_for_a_sched_case(self):
        """AT-WP-104(a)：Case 直接 uses_sched，runner 不替它持鎖。"""
        out, seen = self._run_with_probe("section", lambda ctx, probe: probe())
        self.assertEqual(out.status, "pass", out.detail)
        self.assertEqual(seen, [False])

    def test_runner_source_has_no_whole_case_lock(self):
        """AT-WP-104(d)：AST——runner.py 不再碰 sched_lock。"""
        import ast  # noqa: PLC0415
        src = Path(runner.__file__).read_text(encoding="utf-8")
        names = {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)}
        self.assertNotIn("sched_lock", names)

    def test_soak_case_does_not_hold_the_lock_while_waiting(self):
        """AT-WP-104(b)：section 案例長等待期間別人取鎖不逾時，區段內互斥成立（c）。"""
        inside, waiting = [], []

        def body(ctx, probe):
            with ctx.sched_section():
                inside.append(probe())
            waiting.append(probe())  # 長等待（區段外）

        out, _ = self._run_with_probe("section", body)
        self.assertEqual(out.status, "pass", out.detail)
        self.assertEqual((inside, waiting), ([True], [False]))
        self.assertFalse(sched.LOCK_PATH.exists())

    def test_short_case_scope_keeps_whole_case_exclusion(self):
        """預設 scope=case 的短案例仍整案互斥（行為不退步），離開釋放。"""
        out, seen = self._run_with_probe("case", lambda ctx, probe: probe())
        self.assertEqual((out.status, seen), ("pass", [True]))
        self.assertFalse(sched.LOCK_PATH.exists())

    def test_decorator_wraps_by_scope_and_rejects_unknown(self):
        with self.assertRaises(ValueError):
            rv_cases.case("RV-T-bad", "fake", sched=True, sched_scope="x")
        for cid in ("RV-SK1", "RV-SK2", "RV-CTL34"):
            rv_cases.discover()
            self.assertEqual(rv_cases.REGISTRY[cid].sched_scope, "section", cid)

    def test_timeout_env_injection_seam(self):
        with mock.patch.dict("os.environ", {}, clear=False):
            import os  # noqa: PLC0415
            os.environ.pop(sched.LOCK_TIMEOUT_ENV, None)
            self.assertEqual(sched.lock_timeout_s(), 1800)
            self.assertEqual(sched.lock_timeout_s(5), 5)
            os.environ[sched.LOCK_TIMEOUT_ENV] = "30"
            self.assertEqual(sched.lock_timeout_s(), 30)
            self.assertEqual(sched.lock_timeout_s(7), 7)
            for bad in ("abc", "0", "-3"):
                os.environ[sched.LOCK_TIMEOUT_ENV] = bad
                with self.assertRaises(ValueError):
                    sched.lock_timeout_s()


_LEDGER_WRITER_SRC = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / "lib"))
from lib.realverify import ledger
led = Path(sys.argv[2])
ev = "x" * 20000  # 每列證據 2 萬字元：寫入不是單次原子 append，沒有鎖必互相蓋掉
for _ in range(10):
    ledger.append_row("sel", "pass", 1, [], [ev], 1.0, led)
"""


class LedgerAppendLockTest(unittest.TestCase):
    """tools/lib/realverify/ledger.py：`append_row` 整段必須在鎖內。

    WHY：真機案例要能同時跑；Windows 上兩個行程同時附加會互相蓋掉對方的列（舊版沒有鎖，
    連「建檔頭」與「重產對照表」都沒有互斥）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rv_ledger_lock_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.ledger_path = self.root / "L.md"
        # 鎖檔圍到測試暫存，不碰真家目錄（與 openitems 帳本的測試同做法）
        env = mock.patch.dict("os.environ", {"AUTOSDD_TRACE_DIR": str(self.root / "_trace")})
        env.start()
        self.addCleanup(env.stop)

    def _rows(self) -> list[str]:
        if not self.ledger_path.is_file():
            return []
        return [ln for ln in self.ledger_path.read_text(encoding="utf-8").splitlines()
                if ln.startswith("| 20")]

    def test_a_held_ledger_lock_holds_the_row_back_until_it_is_released(self):
        """鎖在別人手上時帳本不得多一列；放開之後那一列才出現（沒有鎖＝兩列互相蓋掉）。"""
        import threading  # noqa: PLC0415

        from lib import apply_lock  # noqa: PLC0415

        lock = ledger.lock_path_for(self.ledger_path)
        lock.parent.mkdir(parents=True, exist_ok=True)
        done = threading.Event()
        rows: list[str] = []

        def writer():
            rows.append(ledger.append_row("sel", "pass", 1, [], ["e"], 1.0, self.ledger_path))
            done.set()

        with apply_lock.acquire(lock, 30.0, 600.0):
            t = threading.Thread(target=writer, daemon=True)
            t.start()
            # 時限即被測行為：等一秒確認「沒有」入帳；機器再慢也只會更沒入帳，不會假紅
            self.assertFalse(done.wait(1.0), "鎖還在別人手上就入帳")  # 時限即被測行為：同上
            self.assertEqual(self._rows(), [], "鎖還在別人手上時帳本不得多一列")
        wait_until(done.is_set, "放開鎖後 append_row 應完成", producer=t)
        self.assertEqual(len(self._rows()), 1)
        self.assertEqual(len(rows), 1)

    def test_four_processes_append_forty_rows_and_every_row_stays_trusted(self):
        """4 個真行程各追加 10 列 ⇒ 剛好 40 列，且每列封印吻合（trusted）。

        WHY：沒有鎖時 Windows 上行程互相蓋掉，列數會少於 40、封印也對不上。"""
        from lib import rv_coverage_ledger  # noqa: PLC0415

        env = dict(os.environ, AUTOSDD_TRACE_DIR=str(self.root / "_trace"))
        procs = []
        for _ in range(4):
            procs.append(subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", _LEDGER_WRITER_SRC, str(_TOOLS), str(self.ledger_path)],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True, encoding="utf-8"))
        for proc in procs:
            wait_for_exit(proc)
            err = proc.stderr.read()
            proc.stderr.close()
            self.assertEqual(proc.returncode, 0, err)
        text = self.ledger_path.read_text(encoding="utf-8")
        rows = rv_coverage_ledger.parse_ledger(text)
        self.assertEqual(len(rows), 40, "四個行程各十列，剛好 40 列")
        self.assertTrue(all(r.trusted for r in rows), "有列的封印不符＝列被蓋掉或撕裂")


class SchedLockSlotsTest(unittest.TestCase):
    """tools/lib/realverify/sched.py：多名額的排程鎖。

    WHY：舊版是全機唯一一把鎖（真排程的案例只能一個一個跑）；而且鎖檔放超過 900 秒就被
    當成「過期」刪掉——有四個案例本來就跑超過 900 秒，等於鎖被別人搶走。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rv_sched_slots_")
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(sched, "LOCK_PATH", Path(self._tmp.name) / "rv_sched.lock")
        p.start()
        self.addCleanup(p.stop)
        e = mock.patch.dict("os.environ", {})
        e.start()
        self.addCleanup(e.stop)
        os.environ.pop(sched.SLOTS_ENV, None)  # 名額數不得受外部環境影響

    def test_without_the_env_var_there_is_one_slot_and_the_second_caller_is_refused(self):
        """行為和以前一樣：沒設變數時第二個拿不到（逾時）。"""
        self.assertEqual(sched.lock_slots(), 1)
        with sched.sched_lock(timeout_s=2):
            with self.assertRaises(TimeoutError):
                with sched.sched_lock(timeout_s=1):
                    pass

    def test_two_slots_let_two_callers_in_and_the_third_one_times_out(self):
        """設 2 ⇒ 兩個同時拿得到（不同名額）；第三個逾時。第 1 個名額仍是舊的 `LOCK_PATH`。"""
        with mock.patch.dict("os.environ", {sched.SLOTS_ENV: "2"}):
            self.assertEqual(sched.lock_slots(), 2)
            paths = sched._slot_paths()  # noqa: SLF001
            self.assertEqual(paths[0], sched.LOCK_PATH)
            self.assertEqual(len(paths), 2)
            self.assertEqual(paths[1].name, f"{sched.LOCK_PATH.stem}.2{sched.LOCK_PATH.suffix}")
            with sched.sched_lock(timeout_s=2):
                with sched.sched_lock(timeout_s=2):
                    with self.assertRaises(TimeoutError):
                        with sched.sched_lock(timeout_s=1):
                            pass

    def test_bad_slot_counts_are_refused_loudly(self):
        """0／9／abc 一律 ValueError（訊息要點名變數與原值），不默默退回 1 名額。"""
        for bad in ("0", "9", "abc"):
            with self.subTest(bad=bad):
                with mock.patch.dict("os.environ", {sched.SLOTS_ENV: bad}):
                    with self.assertRaises(ValueError) as cm:
                        sched.lock_slots()
                    self.assertIn(sched.SLOTS_ENV, str(cm.exception))
                    self.assertIn(bad, str(cm.exception))

    def test_a_live_holder_is_never_stolen_no_matter_how_long_it_has_been(self):
        """活人的鎖放兩小時也不搶：舊的「過期就刪」會把跑 900 秒以上的案例的鎖搶走。"""
        lock = sched.LOCK_PATH
        lock.write_text(str(os.getpid()), encoding="utf-8")
        old = time.time() - 7200
        os.utime(lock, (old, old))
        with self.assertRaises(TimeoutError):
            with sched.sched_lock(timeout_s=2):
                pass
        self.assertTrue(lock.is_file(), "活人的鎖被搶走了")
        lock.unlink()

    def test_a_dead_holder_is_reclaimed_at_once(self):
        """主人已死 ⇒ 立刻回收（不必等 900 秒）；離開時要刪掉自己那把鎖。"""
        from _platform_helpers import spawn_stdlib_sleeper  # noqa: PLC0415

        proc = spawn_stdlib_sleeper(0.1)
        wait_for_exit(proc)
        proc.stdout.close()
        sched.LOCK_PATH.write_text(str(proc.pid), encoding="utf-8")
        with sched.sched_lock(timeout_s=5):
            self.assertTrue(sched.LOCK_PATH.is_file(), "死人的鎖要能立刻搶到")
        self.assertFalse(sched.LOCK_PATH.exists(), "離開時要刪掉自己那把鎖")

    def test_release_retries_while_a_waiter_has_the_file_open(self):
        """Windows 上等待者正在讀鎖檔時刪除會被拒；沒重試就會留下自己的鎖，同一個行程的
        下一案會等自己等到逾時。"""
        real, refused = Path.unlink, []

        def unlink(path, *args, **kw):
            if len(refused) < 2:
                refused.append(path)
                raise PermissionError(13, "別的行程正在讀")
            return real(path, *args, **kw)

        with mock.patch.object(Path, "unlink", unlink):
            with sched.sched_lock(timeout_s=2):
                pass
        self.assertEqual(refused, [sched.LOCK_PATH] * 2)
        self.assertFalse(sched.LOCK_PATH.exists(), "刪除被拒就放棄＝留下自己的鎖")

    def test_a_reused_pid_is_treated_as_abandoned(self):
        """pid 被別人用了（建立時間對不上）⇒ 視為棄鎖可搶。

        WHY：pid 會被回收再利用；只看「pid 還活著」會把別人的鎖當成自己的。
        `proc_probe` 用 mock 固定回傳值，各平台都跑得到這一支。"""
        from lib import sandbox_scope  # noqa: PLC0415

        started = "2026-12-30T00:00:00+00:00"
        reused = "2020-01-01T00:00:00+00:00"
        with mock.patch.object(sandbox_scope, "proc_probe", return_value=(True, started)):
            sched.LOCK_PATH.write_text(f"{os.getpid()} {reused}", encoding="utf-8")
            with sched.sched_lock(timeout_s=5):
                self.assertTrue(sched.LOCK_PATH.is_file(), "pid 被重用的鎖要能搶到")
        self.assertFalse(sched.LOCK_PATH.exists())


_SOAK_SRC = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from lib.realverify import sched
print(os.getpid(), flush=True)  # 握手：Popen.pid 必須就是真直譯器（OI-20261209-013）
mode, soak = sys.argv[2], float(sys.argv[3])
if mode == "case":  # 舊行為：整案持鎖
    with sched.sched_lock():
        time.sleep(soak)
else:  # 修復後：只在建／撤排程的區段持鎖，等待不持鎖
    with sched.sched_lock():
        time.sleep(1)
    time.sleep(soak)
    with sched.sched_lock():
        time.sleep(1)
"""
_PEER_SRC = """
import sys, time
sys.path.insert(0, sys.argv[1])
from lib.realverify import sched
time.sleep(float(sys.argv[2]))
try:
    with sched.sched_lock():  # 逾時由環境變數注入
        pass
except TimeoutError:
    print("TIMEOUT")
    sys.exit(1)
print("OK")
"""


class SchedLockRealProcessE2ETest(unittest.TestCase):
    """E2E-WP-73／MU-WP-41：真行程互相取鎖。soak 秒數與逾時可由環境變數放大成規格值 90／30。
    soak 在對方判完就被砍掉，設長不多花時間；設短則機器忙時會先放鎖，對照組就不逾時。"""

    SOAK = float(__import__("os").environ.get("REALVERIFY_P3B_SOAK_S", "300"))
    TIMEOUT = float(__import__("os").environ.get("REALVERIFY_P3B_TIMEOUT_S", "6"))

    def _run(self, mode):
        import os  # noqa: PLC0415
        tmp = tempfile.mkdtemp(prefix="rvlib_")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        env[sched.LOCK_TIMEOUT_ENV] = str(self.TIMEOUT)
        lock = Path(tmp) / "AutoSDD_RV_sched.lock"
        from _platform_helpers import stdlib_child_python  # noqa: PLC0415

        soak = subprocess.Popen(  # noqa: S603  # 只用標準庫 ⇒ 基底直譯器，清理才等得到真行程
            [stdlib_child_python(), "-c", _SOAK_SRC, str(_TOOLS), mode, str(self.SOAK)], env=env,
            stdout=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(soak.stdout.close)
        self.addCleanup(soak.kill)
        self.assertEqual(int(soak.stdout.readline()), soak.pid, "soak 須是直接子行程")
        wait_until(lock.exists, "soak 行程取到鎖", producer=soak)
        peer = subprocess.run(  # noqa: S603
            [sys.executable, "-c", _PEER_SRC, str(_TOOLS), "3"], env=env,
            capture_output=True, text=True, encoding="utf-8", timeout=self.SOAK + self.TIMEOUT + 60)
        soak.kill()
        soak.wait()
        return peer.returncode, peer.stdout.strip()

    def test_control_whole_case_lock_times_out_the_peer(self):
        """對照組（舊行為）必紅：整案持鎖 > 逾時 ⇒ 對方逾時。"""
        self.assertEqual(self._run("case"), (1, "TIMEOUT"))

    def test_fixed_section_lock_lets_the_peer_through(self):
        """修復版必綠：等待期間不持鎖，對方在同樣逾時內取到鎖。"""
        self.assertEqual(self._run("section"), (0, "OK"))


class ParkCarrierMatchesCurrentCliTest(unittest.TestCase):
    """載具跟不上 park 改版（--why 退役、登記只在判決 PARK 時成立）會整批紅（E2E 批 1）。"""

    def test_no_case_registers_park_with_the_retired_why_flag(self):
        """只有 RV-K6 反向案例可把 --why 餵給 park（驗它被拒）；--done 的 --why 仍有效。"""
        cases = _TOOLS / "lib" / "realverify" / "cases"
        hits = []
        for f in sorted(cases.glob("*.py"), key=lambda p: p.name):
            for n, s in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if '"park"' in s and '"--why"' in s and '"--done"' not in s and "已退役" not in s:
                    hits.append(f"{f.name}:{n}")
        self.assertEqual(hits, [], "park 的 --why 已退役，改 --note／--next-est")

    def test_park_grade_quota_is_above_the_prepare_threshold(self):
        """write_park_grade_quota 的短窗水位須 >= 準備門檻，否則 park 判決非 PARK。"""
        import types  # noqa: PLC0415

        from lib.realverify.cases import sessionctl_park as sp  # noqa: PLC0415

        with mock.patch.object(sys, "path", [str(_TOOLS / "lib"), *sys.path]):
            from lib import quota_policy  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as d:
            sp.write_park_grade_quota(types.SimpleNamespace(root=Path(d), home=Path(d)))
            q = Path(d) / "qcache" / "autosdd_quota.json"
            axis = json.loads(q.read_text(encoding="utf-8"))["axes"][0]
        self.assertEqual(axis["kind"], "five_hour")
        self.assertGreaterEqual(axis["pct"], quota_policy.Policy().prepare_pct)


class ParkBackupGraceCarrierTest(unittest.TestCase):
    """park 排程到點＝`--at`＋備援寬限（R218 Q3，`BACKUP_GRACE_MIN`）；
    載具的租約、等待上限、NextRunTime 期望值若仍按 `--at` 算，
    K6／N5／SE04／K2／PX44 合入後重跑會紅（E2E 批 1 重跑 11 案）。"""

    def test_short_lease_in_se04_covers_the_backup_fire(self):
        """SE04(c) 縮短租約須蓋得住 `--at`（約 +3～4 分）＋寬限，
        否則 L1 以 lease_shorter_than_fire 拒登記。"""
        from lib.realverify.cases import sideeffect_gate as sg  # noqa: PLC0415
        from lib.sessionctl.quotawall_calc import BACKUP_GRACE_MIN  # noqa: PLC0415

        self.assertGreaterEqual(sg._SHORT_LEASE_MIN, 5 + BACKUP_GRACE_MIN)

    def test_wp72_lease_covers_the_requeue_of_the_last_triggered_slot(self):
        """WP72 觸發時槽讓路後要再重排＋退避；租約蓋不到 ⇒ L1 拒登記 rc 4、
        驅動器只落 redrive=failed（OI-20261216-009）。宣告租約須 ≤ LEASE_CAP。"""
        from lib import sandbox_scope  # noqa: PLC0415
        from lib.realverify.cases import REGISTRY  # noqa: PLC0415
        from lib.realverify.cases import wp_e2e_keepwarm as kw  # noqa: PLC0415

        need = (kw._SETUP_MAX_MIN + kw._KICK_FLOOR_MIN + 2 * kw._STAGGER_MIN
                + kw._BACKOFF_MIN + 2)
        lease = REGISTRY["RV-WP72"].lease_minutes
        self.assertTrue(need <= lease <= sandbox_scope.LEASE_CAP, (need, lease))
        self.assertGreater(kw._BACKOFF_MIN, kw._KICK_FLOOR_MIN + 2 * kw._STAGGER_MIN)

    def test_px44_expected_next_run_time_includes_the_backup_grace(self):
        from lib.realverify.cases import prd_px_wake3, sessionctl_park  # noqa: PLC0415

        # 期望到點取產品標記 fire_at（含寬限），不 import lib.sessionctl 常數（套件邊界鎖）
        self.assertIs(prd_px_wake3.read_marker, sessionctl_park.read_marker)

    def test_spawn_trace_reads_the_home_of_a_worktree_sandbox(self):
        """worktree 沙盒（home＝外層、root＝其下 wt）痕跡在 home；
        讀 root 會讓 F1b／F1 痕跡斷言永遠空手。"""
        import types  # noqa: PLC0415

        from lib.realverify.cases.sessionctl_handoff import spawn_trace  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / "wt").mkdir()
            (home / "traces").mkdir()
            (home / "traces" / "autosdd_session_switch.jsonl").write_text(
                json.dumps({"event": "forward_pass", "cond": 5}) + "\n", encoding="utf-8")
            sb = types.SimpleNamespace(home=home, root=home / "wt")
            self.assertEqual(
                spawn_trace(sb, "forward_pass"), [{"event": "forward_pass", "cond": 5}])


class DriverShimTest(unittest.TestCase):
    """真排程觸發的驅動器不繼承測試行程的環境，靠墊片帶資料。帶錯了，RV-WP47／56 會隨帳號
    當下的額度變紅（2026-12-30 RV-WP56 等了 73 分鐘才判失敗），或把別案的 RV-L1 算成自己的。"""

    def _run_shim(self, home: Path, via: str) -> tuple[dict, dict]:
        from lib.realverify.cases import driver_task_shim  # noqa: PLC0415

        (home / "traces").mkdir()
        (home / "qcache").mkdir()
        shim = home / "traces" / "headless_on.py"
        shim.write_text(driver_task_shim._SWITCH_SHIM, encoding="utf-8")
        reading = home / "qcache" / "autosdd_quota.json"
        reading.write_text(json.dumps({"measured_at": "2026-01-01T00:00:00+08:00", "axes": [
            {"kind": "five_hour", "pct": 5, "via": via,
             "resets_at": "2026-01-01T04:00:00+08:00"}]}), encoding="utf-8")
        target = home / "driver.py"
        target.write_text("import json, os, sys\nprint(json.dumps([dict(os.environ), sys.argv]))\n",
                          encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "AUTOSDD_QUOTA_CACHE_DIR"}
        p = subprocess.run([sys.executable, str(shim), str(target), "run-driver"], env=env,
                           capture_output=True, encoding="utf-8", timeout=60, check=True)
        seen, argv = json.loads(p.stdout)
        self.assertEqual(argv, [str(target), "run-driver"])
        return seen, json.loads(reading.read_text(encoding="utf-8"))

    def test_driver_gets_a_fresh_fixed_reading_and_a_caller_tag(self):
        from datetime import datetime, timedelta  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="rv_shim_") as d:
            seen, body = self._run_shim(Path(d), "rv")
            self.assertEqual(seen["AUTOSDD_QUOTA_CACHE_DIR"], str(Path(d) / "qcache"))
            self.assertEqual(seen["REALVERIFY_CALLER"], Path(d).name)
        age = datetime.now().astimezone() - datetime.fromisoformat(body["measured_at"])
        self.assertLess(age, timedelta(minutes=2))  # 過了快取壽命就會去問真端點
        # 重置時刻是窗格的錨點，不得跟著量測時刻動
        self.assertEqual(body["axes"][0]["resets_at"], "2026-01-01T04:00:00+08:00")

    def test_a_real_reading_is_never_restamped(self):
        with tempfile.TemporaryDirectory(prefix="rv_shim_") as d:
            seen, body = self._run_shim(Path(d), "endpoint")
        self.assertNotIn("AUTOSDD_QUOTA_CACHE_DIR", seen)
        self.assertTrue(body["measured_at"].startswith("2026-01-01"))

    def test_four_triggers_share_one_cap_cell(self):
        """RV-WP47 判「同一窗只真跑 2 列」：4 次觸發（0～12 分內）換了格，名額就重新算。
        `--pace` 的剩餘分鐘是整數，錨點會有 1 分內的抖動，一併算進去。"""
        from datetime import datetime, timedelta  # noqa: PLC0415

        from lib.openitems import throttle  # noqa: PLC0415
        from lib.realverify.cases import wp_e2e_sched  # noqa: PLC0415

        opened = datetime(2026, 12, 31, 12, 0).astimezone()
        reset = opened + timedelta(minutes=wp_e2e_sched._QUOTA_RESET_MIN)
        for sec in range(1, 12 * 60, 7):
            now = opened + timedelta(seconds=sec)
            anchor = now + timedelta(minutes=(reset - now) // timedelta(minutes=1))
            start, _end = throttle.window(now, anchor, {"cap_window_minutes": 60})
            self.assertLessEqual(start, opened, sec)

    def test_rows_written_for_a_driver_name_their_caller(self):
        with tempfile.TemporaryDirectory(prefix="rv_shim_") as d, \
                mock.patch.dict(os.environ, {"REALVERIFY_CALLER": "sbx_abc"}):
            led = Path(d) / "ledger.md"
            case = runner.Case("RV-T-ok", "t", lambda ctx: None, (), False)
            runner.run("t", [case], ledger_path=led)
            self.assertIn("呼叫者=sbx_abc", led.read_text(encoding="utf-8").splitlines()[-1])


class SmoothedCapReadingTest(unittest.TestCase):
    def test_px06_reads_the_cap_after_smoothing(self):
        """首行的 cap 是原始值、會跟著水位來回跳；讀錯行，緩升正常也會被判成抖動
        （2026-12-31 RV-PX06）。"""
        from types import SimpleNamespace  # noqa: PLC0415

        from lib.realverify.cases import prd_px_long  # noqa: PLC0415

        out = ("QUOTA_VERDICT=CONTINUE cap=8 mdl=opus\n"
               "現在可派 3 個 agent（硬上限 cap=4，本視窗已用 0 次）\n")
        self.assertEqual(prd_px_long._cap(SimpleNamespace(stdout=out)), 4)


class QuotaPreflightTest(unittest.TestCase):
    """REQ-QW-80：逐案前置閘。週軸只有判決看得到；`nodispatch` 不代表案例跑不完。"""

    def _imminent(self, verdict: str, stage: str, r: float) -> str:
        out = f"QUOTA_VERDICT={verdict} cap=1\nQUOTAWALL_PLAN=stage={stage} R={r}\n"
        with mock.patch.object(quota_preflight.subprocess, "run", return_value=_qw_proc(out)):
            return quota_preflight.imminent({})

    def test_weekly_verdicts_block_even_when_the_short_window_is_free(self):
        for verdict in ("HALT_WEEKLY", "PARK", "WAIT_RESET"):
            self.assertEqual(self._imminent(verdict, "free", 84.0), f"verdict={verdict}")

    def test_nodispatch_does_not_block_but_close_and_wall_do(self):
        self.assertEqual(self._imminent("NODISPATCH", "nodispatch", 37.0), "")
        for stage in ("close", "wall"):
            self.assertEqual(self._imminent("CONTINUE", stage, 37.0), f"stage={stage}")

    def test_short_window_reading_at_the_prepare_line_blocks_even_in_a_free_stage(self):
        """AT-QW-94④：階段與判決都放行時，短窗原始讀數到準備門檻仍不得開燒額度案例。"""
        env = quota_preflight.quota_gate.policy_env()
        prepare = float(quota_preflight.quota_policy.load_policy(env)[0].prepare_pct)
        for pct in (prepare, prepare + 5):
            self.assertEqual(self._imminent("CONTINUE", "free", 100.0 - pct),
                             f"short_window={pct:.0f}%>=prepare {prepare:.0f}%")
        self.assertEqual(self._imminent("CONTINUE", "free", 100.0 - prepare + 1), "")

    def test_an_unmeasurable_preflight_lets_the_case_run(self):
        """AT-QW-94⑤：量不到（無輸出、子行程失敗、讀數壞值）一律放行。"""
        for effect in ({"return_value": _qw_proc("", rc=1)}, {"side_effect": OSError("x")},
                       {"return_value": _qw_proc("QUOTAWALL_PLAN=stage=none R=?\n")}):
            with mock.patch.object(quota_preflight.subprocess, "run", **effect):
                self.assertEqual(quota_preflight.imminent({}), "")

    def test_cases_that_spend_no_quota_still_run_in_a_blocked_batch(self):
        ran: list = []
        cases = [rv_cases.Case(cid, "fake", lambda ctx, c=cid: (ran.append(c), ctx.evidence("e")),
                               (), False, False, spends_quota=spends)
                 for cid, spends in (("RV-T-burn", True), ("RV-T-free", False))]
        with mock.patch.object(quota_preflight, "imminent", return_value="stage=wall") as gate, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rc = runner.run("t", cases, write_ledger=False)
        self.assertEqual((rc, ran, gate.call_count), (2, ["RV-T-free"], 1))
        self.assertIn("[ENV ] RV-T-burn QUOTA-PREFLIGHT stage=wall", out.getvalue())


def _qw_proc(out: str = "", err: str = "", rc: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["x"], rc, out, err)


class QuotaWallFailureIsEnvTest(unittest.TestCase):
    """AT-QW-95（REQ-QW-81）：撞牆型失敗判 env、真缺陷仍判 fail。WHY：反向寫成「rc≠0 一律 env」會
    吞掉真缺陷；拿掉判斷則額度牆讓整批案例記假紅。經真 `driver.run_claude`＋`runner.run_case`。"""

    WALL = "You've hit your session limit · resets 5pm (Asia/Taipei)"

    def _status(self, *, rc=1, out=b"", halt=None, timeout=False, assertion=False) -> str:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sb = mock.Mock(root=root, home=root, sid=SID, used_resume=False, procs=[])
            sb.env.return_value = {}

            def communicate(timeout=None, _state={"n": 0}):  # noqa: B006
                _state["n"] += 1
                if timeout_first and _state["n"] == 1:
                    raise subprocess.TimeoutExpired("claude", timeout)
                return out, b""

            timeout_first = timeout
            proc = mock.Mock(returncode=rc, communicate=communicate)

            def case_fn(ctx):
                got = driver.run_claude(sb, "x", since=1000.0)
                ctx.check(got.rc == 0 and not assertion, f"rc={got.rc}")

            if halt is not None:
                marker = root / "traces" / "halt_x.json"
                marker.parent.mkdir(parents=True)
                marker.write_text("{}", encoding="utf-8")
                os.utime(marker, (halt, halt))
            with mock.patch.object(driver.subprocess, "Popen", return_value=proc), \
                    mock.patch.object(driver, "find_claude", return_value="claude"), \
                    mock.patch.object(driver, "_kill_tree"), \
                    mock.patch.object(quota_preflight, "real_autosdd", lambda *p: root / "none"):
                return runner.run_case(rv_cases.Case("RV-T-wall", "fake", case_fn, (), False,
                                                     False)).status

    def test_five_cells(self):
        with self.subTest("①rc=-9＋撞額度字樣"):
            self.assertEqual(self._status(rc=-9, out=self.WALL.encode()), "env")
        with self.subTest("②rc=1、無字樣、halt 標記晚於開跑"):
            self.assertEqual(self._status(halt=2000), "env")
        with self.subTest("③rc=1、無字樣、halt 標記早於開跑"):
            self.assertEqual(self._status(halt=500), "fail")
        with self.subTest("④rc=0 但案例斷言失敗"):
            self.assertEqual(self._status(rc=0, halt=2000, assertion=True), "fail")
        with self.subTest("⑤逾時＋無字樣＋halt 標記晚於開跑"):
            self.assertEqual(self._status(rc=0, timeout=True, halt=2000), "env")


class QuotaWallCaseJudgementTest(unittest.TestCase):
    """額度牆案例自己的判準（QA 2026-12-23 P1-1／P1-2）：判準寫錯會讓正確產品假紅或假綠。"""

    def test_park_route_is_never_compared_in_lower_case(self):
        """產品痕跡是大寫 `RESUME`／`FRESH`（`park.FIRE_*`）；小寫期望值＝必假紅。"""
        lower = re.compile(r'route[^=\n]*[=!]=\s*\[?"(?:resume|fresh)"')
        hits = [p.name for p in (_TOOLS / "lib" / "realverify" / "cases").glob("*.py")
                if lower.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])

    def test_prd_append_only_allows_whole_annotations_and_nothing_else(self):
        old = ["甲條：上限 25 萬。其後照舊。", "| 列 | 舊理由。 |", "丙"]
        ok = ["甲條：上限 25 萬。【v2.1.43 加註】延伸到子代理；本註記原文不動。其後照舊。",
              "新增的一行", "| 列 | 舊理由。〔OI-20261120-009、OI-20261120-003〕 |", "丙"]
        self.assertEqual(qw_census._rewritten(old, ok), [])
        for label, new in (("改字", ["甲條：上限 30 萬。其後照舊。", old[1], old[2]]),
                           ("刪行", [old[0], old[2]]),
                           ("插入非加註文字", ["甲條：上限 25 萬（已廢止）。其後照舊。", *old[1:]]),
                           ("加註夾帶改字", ["甲條：上限 30 萬。【v2.1.43 加註】x", *old[1:]])):
            with self.subTest(label):
                self.assertTrue(qw_census._rewritten(old, new), label)


class QuotaWallResumeStallLimitTest(unittest.TestCase):
    """RV-QW38 (b)：`tools/lib/realverify/cases/quotawall_watch_wall.py` 的續接時限。"""

    def test_limit_follows_the_replan_period_and_still_fails_beyond_it(self):
        """時限由 `watch_wake.PLAN_EVERY_SECONDS` 推得（快取到期才看得到）；超時或沒判都要紅。"""
        period, limit = watch_wake.PLAN_EVERY_SECONDS, quotawall_wall.STALL_LIMIT_S
        self.assertTrue(period < limit <= period + 30)
        self.assertEqual(quotawall_wall._resume_problems("WATCH_VERDICT=stall", limit), [])
        self.assertTrue(quotawall_wall._resume_problems("WATCH_VERDICT=stall", limit + 1))
        self.assertTrue(quotawall_wall._resume_problems("", 1.0))


class QuotawallPlanParseTest(unittest.TestCase):
    def test_takes_last_plan_line(self):
        text = ("a\nQUOTAWALL_PLAN=stage=free k=1\nQUOTAWALL_PLAN=stage=close k=3 V=7.50\n"
                "QUOTAWALL_TARGET=none")
        self.assertEqual(quotawall_plan.parse_plan(text), {"stage": "close", "k": "3", "V": "7.50"})

    def test_none_stage_keeps_reason(self):
        self.assertEqual(quotawall_plan.parse_plan("QUOTAWALL_PLAN=stage=none reason=unmeasured\n"),
                         {"stage": "none", "reason": "unmeasured"})

    def test_missing_line_is_empty(self):
        self.assertEqual(quotawall_plan.parse_plan("nothing"), {})


class QuotawallGroupMismatchTest(unittest.TestCase):
    GROUP = {"name": "g", "want": {"stage": "close", "k": "3"}}

    def test_match_has_no_mismatch(self):
        plan = {"stage": "close", "k": "3", "calibrated": "no"}
        self.assertEqual(quotawall_plan.group_mismatches(1, self.GROUP, _qw_proc(), 0, plan), [])

    def test_field_and_rc_mismatch_reported(self):
        plan = {"stage": "free", "k": "3", "calibrated": "no"}
        out = quotawall_plan.group_mismatches(1, self.GROUP, _qw_proc(rc=1), 0, plan)
        self.assertEqual(len(out), 2)

    def test_missing_calibrated_reported(self):
        out = quotawall_plan.group_mismatches(1, self.GROUP, _qw_proc(), 0, {"stage": "close",
            "k": "3"})
        self.assertEqual(len(out), 1)
        self.assertIn("calibrated", out[0])

    def test_invariant_needs_exactly_one_stderr_line(self):
        grp = {"name": "g", "want": {"stage": None, "invariant": "broken"}}
        plan = {"stage": "close", "invariant": "broken", "calibrated": "yes"}
        warn = "x invariant=broken y\n"
        self.assertEqual(quotawall_plan.group_mismatches(8, grp, _qw_proc(err=warn), 0, plan), [])
        self.assertEqual(len(quotawall_plan.group_mismatches(8, grp, _qw_proc(err=warn * 2), 0,
            plan)), 1)


class OnlineMainIdentityTest(unittest.TestCase):
    """R-4.5.17-7：long 案例起跑與結束兩次都量到同一個活著的互動主視窗，才寫 `main_sid:<id>`。"""

    CID = "RV-T-main"

    def run_one(self, probe, *, kind="long", env=None, body=None):
        def ok(ctx):
            ctx.evidence("k=v")

        case = rv_cases.Case(self.CID, "fake", body or ok, (), kind == "long", False)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "sid-1", **(env or {})}), \
                mock.patch.object(runner.coverage_sources, "case_meta",
                                  return_value={"kind": kind}), \
                mock.patch.object(runner, "_take", return_value=None):
            if not env or "AUTOSDD_UNATTENDED" not in env:
                os.environ.pop("AUTOSDD_UNATTENDED", None)
            out = runner.run_case(case, probe)
        return out, [e for e in out.evidence if e.startswith("main_sid:")]

    def test_alive_at_both_ends_is_stamped(self):
        probe = mock.Mock(return_value=True)
        _, got = self.run_one(probe)
        self.assertEqual(got, [f"main_sid:{self.CID}=sid-1"])
        self.assertEqual(probe.call_args_list, [mock.call("sid-1")] * 2)

    def test_gone_at_either_end_or_unmeasurable_is_not_stamped(self):
        for name, seen in (("起跑時不在", [False, True]), ("結束時不在", [True, False]),
                           ("量不到", OSError("x"))):
            with self.subTest(name):
                out, got = self.run_one(mock.Mock(side_effect=seen))
                self.assertEqual((out.status, got), ("pass", []))
                self.assertIn("MAIN-SID-ABSENT", " ".join(out.notes))

    def test_unattended_or_no_probe_or_no_sid_is_not_stamped(self):
        alive = mock.Mock(return_value=True)
        for name, probe, env in (("無人視窗", alive, {"AUTOSDD_UNATTENDED": "1"}),
                                 ("旗標空字串也算有設", alive, {"AUTOSDD_UNATTENDED": ""}),
                                 ("沒有注入判準", None, None),
                                 ("沒有 sid", alive, {"CLAUDE_CODE_SESSION_ID": ""})):
            with self.subTest(name):
                self.assertEqual(self.run_one(probe, env=env)[1], [])

    def test_identity_changed_during_the_run_is_not_stamped(self):
        def switch(ctx):
            os.environ["CLAUDE_CODE_SESSION_ID"] = "sid-2"

        self.assertEqual(self.run_one(mock.Mock(return_value=True), body=switch)[1], [])

    def test_only_passing_long_cases_are_stamped(self):
        alive = mock.Mock(return_value=True)
        for kind in ("normal", "soak", "observe"):
            with self.subTest(kind=kind):
                self.assertEqual(self.run_one(alive, kind=kind)[1], [])

        def boom(ctx):
            raise AssertionError("boom")

        self.assertEqual(self.run_one(alive, body=boom)[1], [])

    def test_a_case_cannot_forge_the_identity_key(self):
        def forge(ctx):
            ctx.evidence(f"note=x; main_sid:{self.CID}=fake")

        out, _ = self.run_one(None, body=forge)
        have = runner.rv_coverage_ledger.evidence_map("; ".join(out.evidence).split("; "))
        self.assertNotIn(f"main_sid:{self.CID}", have)

    def test_entry_injects_the_one_liveness_verdict(self):
        spec = importlib.util.spec_from_file_location("rv_entry", _TOOLS / "realverify.py")
        entry = importlib.util.module_from_spec(spec)  # 套件同名，入口薄殼只能按路徑載
        spec.loader.exec_module(entry)

        state = entry.no_main_window
        for seen, want in ((state.ALIVE, True), (state.GONE, False), (state.UNKNOWN, False)):
            with self.subTest(seen=seen), mock.patch.object(state, "window_state",
                                                            return_value=seen):
                self.assertIs(entry._main_window_alive("s"), want)
        with mock.patch.object(entry.runner, "main_run", return_value=0) as ran, \
                mock.patch.object(entry, "find_claude"):
            entry.main(["run", "--case", self.CID])
        self.assertIs(ran.call_args.kwargs["main_alive"], entry._main_window_alive)


class MachineStateIsolationTest(unittest.TestCase):
    """OI-20261217-005：真機案例只判自己造成的東西——別人的哨兵、別人追加的帳列、量測起點的偏差不得讓它紅，
    而產品真的壞時仍要紅。"""

    def test_sentinels_of_online_windows_are_ignored_but_offline_ones_are_not(self):
        from lib.realverify.cases.control_real import sentinel_rows  # noqa: PLC0415
        rows = ["AutoSDD_Sentinel_live-sid||1", "AutoSDD_Sentinel_gone-sid||1",
                "AutoSDD_Sentinel_own-sid|x|0", "AutoSDD_Sentinel_rvbystander-own|y|0"]
        before = sentinel_rows(rows, "own", {"live-sid"})
        self.assertEqual(before, ["AutoSDD_Sentinel_gone-sid|dead"])
        rearmed = ["AutoSDD_Sentinel_live-sid|12:00|0", "AutoSDD_Sentinel_gone-sid||1"]
        self.assertEqual(sentinel_rows(rearmed, "own", {"live-sid"}), before)
        self.assertNotEqual(sentinel_rows(rows[:1], "own", {"live-sid"}), before)

    def test_an_unreadable_scheduler_is_not_an_empty_sentinel_list(self):
        from lib.realverify.cases import control_real  # noqa: PLC0415
        with mock.patch.object(control_real, "ps", return_value=(1, "boom")):
            with self.assertRaises(AssertionError):
                control_real.sentinel_query("AutoSDD_Sentinel_*")

    def test_dry_run_check_tells_own_writes_from_concurrent_appends(self):
        from lib.realverify.cases import wp_e2e_scan as scan  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as td:
            ledger_file, params = Path(td) / "oir.jsonl", Path(td) / "params.json"
            ledger_file.write_text('{"id":"a"}\n', encoding="utf-8")
            params.write_text("{}", encoding="utf-8")
            before = {p: (scan._sha(p), scan._lines(p)) for p in (ledger_file, params)}
            with ledger_file.open("a", encoding="utf-8") as fh:
                fh.write('{"id":"b","by":"other"}\n')
            self.assertEqual(scan._dry_run_writes(before, {"fam"}), [])
            with ledger_file.open("a", encoding="utf-8") as fh:
                fh.write('{"by":"driver:stale-pass","scope":"realverify-family:fam"}\n')
            self.assertEqual(len(scan._dry_run_writes(before, {"fam"})), 1)
            ledger_file.write_text('{"id":"z"}\n', encoding="utf-8")
            params.write_text('{"x":1}', encoding="utf-8")
            self.assertEqual(len(scan._dry_run_writes(before, {"fam"})), 2)

    def test_opened_not_in_copy_spots_ids_the_copy_ledger_lacks(self):
        from lib.realverify.cases.wp_e2e_scan import _opened_not_in_copy  # noqa: PLC0415
        items = {"RV-A": {"id": "RV-A"}}
        self.assertEqual(_opened_not_in_copy({"RV-A", "RV-B"}, items), ["RV-B"])
        self.assertEqual(_opened_not_in_copy({"RV-A"}, items), [])
        self.assertEqual(_opened_not_in_copy([], items), [])

    def test_probe_wall_tolerates_shim_start_latency_but_not_a_wrong_timeout(self):
        from lib.realverify.cases.prd_px_wake3 import probe_wall_problem  # noqa: PLC0415
        self.assertEqual(probe_wall_problem(0.0, 0.6, 90.55), "")  # shim 端 89.95 s
        for t_end in (80.6, 88.0, 97.0, 150.6):  # 逾時設錯，或被 shim 拖住
            self.assertNotEqual(probe_wall_problem(0.0, 0.5, t_end), "", t_end)
        # 逾時被設成 85 秒，前置 6 秒剛好把整段撐過 90 秒：shim 端下限（90 − slack）必須擋下
        self.assertNotEqual(probe_wall_problem(0.0, 6.0, 91.0), "")

if __name__ == "__main__":
    unittest.main()
