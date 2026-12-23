#!/usr/bin/env python3
"""`handoff_verify` 與 `--verify`／`--ack`／SessionStart 公告的驗收測試
（AutoSwitch AS-4：REQ-AS-13、E2E-AS-15 的 headless 替身前三動作之一；ADR-XPLAT-004 §2.20.1 D6）。

守的判準：新 session 接手前，封存當時的事實（HEAD、工作樹、排程、額度、代理、OI）與現在逐項比對，
給 ≤5 行差異（零 token、唯讀）；HEAD 變了而主控層沒提 ⇒ 警示（不擋）；`--ack` 先驗並把摘要寫進
`.ack` 第二行起，且第一行（`acker_sid` 的解析面）不受影響。
縫：假 runner／假名冊／tmp 圍籬；E2E 段用真行程在沙盒目錄跑（不碰真的 `~/.autosdd`）。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import types
import unittest
import unittest.mock
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_REPO / "tools"), str(_REPO / "tools" / "lib")]

import endurance_env  # noqa: E402
import sentinel_lifecycle as SL  # noqa: E402
from _platform_helpers import sandbox_git_repo  # noqa: E402

from lib.sessionctl import ackhook, handoff, handoff_verify, oldwin, seal  # noqa: E402
from lib.sessionctl import handoff_build as build  # noqa: E402

SID = "dddddddd-1111-2222-3333-444444444444"
NEW = "eeeeeeee-1111-2222-3333-444444444444"
HEAD0, HEAD1 = "a" * 40, "b" * 40
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
_FENCES: list[dict] = []


def setUpModule() -> None:
    _FENCES.append(SL.fence_enter())


def tearDownModule() -> None:
    SL.fence_exit(_FENCES.pop())


class _Runner:
    """假 runner：HEAD／工作樹／排程可換，其餘 git 回空。"""

    def __init__(self, head=HEAD0, status="", sched=""):
        self.head, self.status, self.sched = head, status, sched

    def __call__(self, argv, *, cwd=None, env=None, creationflags=0, wait=True):
        if argv[0] != "git":
            return 0, self.sched, None
        if "--abbrev-ref" in argv:
            return 0, "main\n", None
        if "status" in argv:
            return 0, self.status, None
        return (0, self.head + "\n", None) if "rev-parse" in argv else (0, "", None)


class _Roster:
    def __init__(self, agents=()):
        self.agents = list(agents)

    def snapshot(self, session_id=None, **_kw):
        return {"session": session_id, "agents": self.agents}

    def render_snapshot(self, snap) -> str:
        return "（假名冊）"

    def running(self, *_a, **_k):
        return []


def _quota(_now):
    axis = types.SimpleNamespace(kind="five_hour", pct=1.0, resets_at="x")
    return types.SimpleNamespace(axes=(axis,), measured_at="m", source="s")


MAIN = "\n\n".join(
    f"{h}\n" + ("#1 已答" if h == "## 提示對帳" else f"內容 {i} `cmd`")
    for i, h in enumerate(handoff.SECTIONS))


class _Pkg(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="hverify-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.base, self.repo = self.tmp / "h", self.tmp / "repo"
        self.repo.mkdir()
        rec = {"type": "user", "origin": {"kind": "human"}, "timestamp": "2026-12-05T01:00:00Z",
               "message": {"role": "user", "content": "做 A"}}
        self.ts = self.tmp / f"{SID}.jsonl"
        self.ts.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")

    platform_name = "win32"  # 排程列舉只在 Windows 外呼 powershell；平台屬輸入

    def seams(self, **runner) -> dict:
        return {"runner": _Runner(**runner), "roster_mod": _Roster(), "quota_fn": _quota,
                "temp_root": self.tmp / "none", "env": {}, "platform_name": self.platform_name}

    def sealed_package(self, main: str = MAIN, **runner) -> Path:
        s = self.seams(**runner)
        path = handoff.ensure_mechanical(SID, self.ts, repo=self.repo, now=NOW, base=self.base, **s)
        head = path.read_text(encoding="utf-8").split(handoff.MAIN_MARK)[0]
        path.write_text(f"{head}{handoff.MAIN_MARK}\n\n{main}\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, problems = seal.seal(path, transcript=self.ts, repo=self.repo, now=NOW, **s)
        self.assertEqual((rc, problems), (0, []), err.getvalue())
        return path

    def diff(self, path: Path, **runner):
        later = NOW + timedelta(minutes=95)
        return handoff_verify.check(path, repo=self.repo, now=later, **self.seams(**runner))


class DiffTest(_Pkg):
    def test_nothing_changed_gives_five_quiet_lines(self) -> None:
        rows, warns = self.diff(self.sealed_package())
        self.assertEqual((len(rows), warns), (5, []))
        self.assertIn("HEAD 無變動", rows[0])
        self.assertIn("工作樹行數無變動", rows[1])
        self.assertIn("額度判決無變動", rows[2])
        self.assertIn("在飛代理無增減", rows[2])
        self.assertIn("已過 95 分鐘", rows[4])

    def test_each_changed_fact_is_named(self) -> None:
        """WHY：差異行是新 session 開場唯一的重驗指引；變了卻寫「無變動」＝誤導。"""
        path = self.sealed_package()
        sched = "AutoSDD_HandoffSpawn_x_1\t2026-12-06 01:00"
        rows, _ = self.diff(path, head=HEAD1, status=" M a.py\n?? b.py\n", sched=sched)
        text = "\n".join(rows)
        self.assertIn(f"HEAD 已變動 {HEAD0[:8]}→{HEAD1[:8]}", text)
        self.assertIn("工作樹 0→2 行", text)
        self.assertIn("新增 AutoSDD_HandoffSpawn_x_1", text)
        self.assertLessEqual(len(rows), handoff_verify.MAX_LINES)

    def test_non_windows_schedule_is_unknown_and_never_claims_a_diff(self) -> None:
        """非 Windows 沒有排程列舉：寫「量不到」，不得把假 runner 的輸出當成排程差異。"""
        self.platform_name = "linux"
        path = self.sealed_package()
        rows, _ = self.diff(path, sched="AutoSDD_HandoffSpawn_x_1\t2026-12-06 01:00")
        self.assertNotIn("AutoSDD_HandoffSpawn_x_1", "\n".join(rows))

    def test_head_change_warns_unless_the_main_layer_mentions_it(self) -> None:
        quiet = self.sealed_package()
        _rows, warns = self.diff(quiet, head=HEAD1)
        self.assertEqual(len(warns), 1)
        self.assertIn(HEAD0[:8], warns[0])
        main = MAIN.replace("內容 1 `cmd`", f"內容 `cmd` 後來推進到 {HEAD1[:8]}")
        self.assertEqual(self.diff(self.sealed_package(main), head=HEAD1)[1], [])

    def test_agents_and_oi_changes_are_reported(self) -> None:
        path = self.sealed_package()
        s = self.seams()
        agent = {"id": "f1e2d3c4b5a69788", "description": "Dev", "state": "running",
                 "owner_sid": SID}
        s["roster_mod"] = _Roster([agent])
        s["oi_fn"] = lambda: "OI-77 待驗"
        rows, _ = handoff_verify.check(path, repo=self.repo, now=NOW, **s)
        self.assertIn("代理已變：新增 1（f1e2d3c4）", rows[2])
        self.assertIn("未結 OI 已變動（現：OI-77 待驗）", rows[3])


class Wiring(_Pkg):
    """公告、`--ack`、ack 後摘要三個出口（in-process；外部副作用以假 runner／假葉模組隔離）。"""

    def test_announce_appends_the_diff_block_for_a_foreign_package(self) -> None:
        path = self.sealed_package()
        os.utime(path, None)  # live：mtime 新
        said: list[str] = []
        with unittest.mock.patch.object(build, "default_runner", _Runner(head=HEAD1)):
            text = handoff.announce(lambda m: said.append(m) or True, base=self.base, sid=NEW)
        self.assertIn(str(path), text)
        self.assertIn("開場差異（零 token）", text)
        self.assertIn("HEAD 已變動", text)

    def test_ack_writes_the_diff_into_the_second_line_and_keeps_the_first_parsable(self) -> None:
        path = self.sealed_package()
        out = io.StringIO()
        env = {"CLAUDE_CODE_SESSION_ID": NEW}
        with unittest.mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), \
                unittest.mock.patch.object(oldwin, "on_ack", return_value=""), \
                unittest.mock.patch.object(build, "default_runner", _Runner(head=HEAD1)):
            self.assertEqual(handoff.ack(path), 0)
        lines = path.with_suffix(".ack").read_text(encoding="utf-8").splitlines()
        self.assertRegex(lines[0], rf"^acked \S+ sid={NEW}$")
        self.assertTrue(any("HEAD 已變動" in ln for ln in lines[1:]), lines)
        self.assertFalse(any("sid=" in ln for ln in lines[1:]), "差異行不得含 sid=")
        self.assertEqual(seal.acker_sid(path), NEW)

    def test_the_after_ack_summary_prints_the_diff_before_the_event_summary(self) -> None:
        path = self.sealed_package()
        path.with_suffix(".ack").write_text(
            f"acked 2026-12-05T13:00:00+00:00 sid={NEW}\nHEAD 已變動 a→b\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                unittest.mock.patch("lib.sessionctl.sentgc.sweep"), \
                unittest.mock.patch("lib.sessionctl.ackevents.summary", return_value="SUMMARY"):
            ackhook.summarize_and_gc(path, NEW, {}, table=[])
        text = out.getvalue()
        self.assertLess(text.index("HEAD 已變動 a→b"), text.index("SUMMARY"))
        self.assertNotIn("sid=", text)

    def test_cli_verify_is_read_only(self) -> None:
        path = self.sealed_package()
        before = sorted(p.name for p in self.base.iterdir())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                unittest.mock.patch.object(build, "default_runner", _Runner()):
            self.assertEqual(handoff.cli(["--verify", str(path)]), 0)
        self.assertIn("交接前提重驗", out.getvalue())
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), before)
        self.assertEqual(handoff.cli(["--verify", str(self.base / "nope.md")]), 1)


class RealProcessE2E(_Pkg):
    """真行程：沙盒目錄下 `--build`→`--finalize`→`--verify`→`--ack`（ack 把會動真排程器的葉模組
    `oldwin.on_ack` 換成空操作，其餘走真 `handoff.cli`）。"""

    def sandbox_env(self, **extra) -> dict:
        env = {**os.environ, endurance_env.HANDOFF_DIR_ENV: str(self.tmp / "handoff"),
               "CLAUDE_CONFIG_DIR": str(self.tmp / "claude_home"),
               endurance_env.TRACE_DIR_ENV: str(self.tmp / "trace"), "PYTHONUTF8": "1"}
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        return env | extra

    def proc(self, argv: list[str], **extra) -> subprocess.CompletedProcess:
        return subprocess.run(argv, env=self.sandbox_env(**extra), capture_output=True, text=True,
                              encoding="utf-8", timeout=120, check=False, cwd=str(_REPO))

    def test_build_finalize_verify_ack_in_real_processes(self) -> None:
        repo = sandbox_git_repo(self.tmp / "sbx")  # 量沙盒 repo，不量本機真 repo 的未推提交
        # 短他 slug（同層查找）：真 slug 重複沙盒路徑，巢狀暫存下超過 MAX_PATH
        target = self.tmp / "claude_home" / "projects" / "s"
        target.mkdir(parents=True)
        (target / f"{SID}.jsonl").write_text(self.ts.read_text(encoding="utf-8"), encoding="utf-8")
        entry = [sys.executable, str(_REPO / "tools" / "sessionctl.py"), "handoff"]
        built = self.proc([*entry, "--build", "--session-id", SID, "--repo", str(repo)])
        self.assertEqual(built.returncode, 0, built.stderr)
        pkg = Path(built.stdout.strip().splitlines()[-1])
        text = pkg.read_text(encoding="utf-8")
        pkg.write_text(text.split(handoff.MAIN_MARK)[0] + f"{handoff.MAIN_MARK}\n\n{MAIN}\n",
                       encoding="utf-8")
        fin = self.proc([*entry, "--finalize", str(pkg)])
        self.assertEqual(fin.returncode, 0, fin.stdout + fin.stderr)
        # 封存當時的 HEAD 與現在不同：把包內 HEAD 改成假值（模擬封存後有人推進）
        sealed = pkg.read_text(encoding="utf-8")
        head = re.search(r"(?m)^- HEAD：(\S+)", sealed).group(1)
        pkg.write_text(sealed.replace(f"- HEAD：{head}", f"- HEAD：{HEAD0}"), encoding="utf-8")
        ver = self.proc([*entry, "--verify", str(pkg)])
        self.assertEqual(ver.returncode, 0, ver.stderr)
        self.assertIn(f"HEAD 已變動 {HEAD0[:8]}→{head[:8]}", ver.stdout)
        self.assertIn("🔴 警示：HEAD 自封存後已變動", ver.stdout)
        code = (f"import sys; sys.path[:0]=[r'{_REPO / 'tools'}', r'{_REPO / 'tools' / 'lib'}']; "
                "from lib.sessionctl import handoff, oldwin; "
                "oldwin.on_ack = lambda *a, **k: ''; sys.exit(handoff.cli(['--ack', sys.argv[1]]))"
                )
        ack = self.proc([sys.executable, "-c", code, str(pkg)], CLAUDE_CODE_SESSION_ID=NEW)
        self.assertEqual(ack.returncode, 0, ack.stderr)
        lines = pkg.with_suffix(".ack").read_text(encoding="utf-8").splitlines()
        self.assertRegex(lines[0], rf"sid={NEW}$")
        self.assertTrue(any("HEAD 已變動" in ln for ln in lines[1:]), lines)


class AckCallersNeutralizeOldwinTest(unittest.TestCase):
    """OI-20261209-023 回歸鎖：測試裡真呼叫 `handoff.ack`／`cli(['--ack'…])` 的檔，必須把
    `oldwin.on_ack` 換成空操作——否則它以執行者真 sid sweep 真排程、列舉真行程、寫真痕跡
    （2026-12-09T17:09:08 test_sessionctl_roster 寫進真機 traces/oldwin/events.jsonl）。"""

    CALL = re.compile(r"""handoff\.(?:ack\(|cli\(\[\s*["']--ack)""")

    def test_every_ack_caller_neutralizes_on_ack(self) -> None:
        bad = [p.name for p in sorted((_REPO / "tools" / "tests").glob("test_*.py"), key=str)
               if self.CALL.search(t := p.read_text(encoding="utf-8")) and "on_ack" not in t]
        self.assertEqual(bad, [], "這些測試檔呼叫 handoff.ack 卻沒把 oldwin.on_ack 換掉")


if __name__ == "__main__":
    unittest.main()
