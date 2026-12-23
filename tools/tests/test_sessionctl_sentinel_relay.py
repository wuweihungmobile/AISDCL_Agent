"""交棒哨兵接力（ADR-XPLAT-004 §2.25；TCS-Control REQ-CTL-61～63）。

受測：`tools/lib/sessionctl/sentinel_relay.py` 與 `handoff.spawn` 的接線。假排程後端＋tmp 居所，
不碰真排程器、真 `~/.claude`、真 `~/.autosdd`。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

from test_sessionctl_park import FakeBackend  # noqa: E402

from lib.sessionctl import sentinel_relay as relay_mod  # noqa: E402

OLD = "aaaaaaaa-1111-2222-3333-444444444444"
NEW = "bbbbbbbb-1111-2222-3333-444444444444"
TASK = "AutoSDD_Sentinel_"


class Backend(FakeBackend):
    """加上 `verify_cli`（NextRunTime 憑證）與武裝縫。"""

    def __init__(self, *, proof_rc: int = 0, arm_ok: bool = True) -> None:
        super().__init__()
        self.proof_rc, self.arm_ok = proof_rc, arm_ok
        self.jobs.add(TASK + OLD)

    def verify_cli(self, label: str) -> int:
        self.calls.append(("verify", label))
        return self.proof_rc

    def arm(self, sid, transcript, claude, env) -> int:
        self.calls.append(("arm", sid))
        if self.arm_ok:
            self.jobs.add(TASK + sid)
        return 0 if self.arm_ok else 1

    def seams(self) -> dict:
        return {"backend": self, "arm_sentinel": self.arm}

    def disarm_old(self, sid: str) -> int:
        return self.disarm(TASK + sid)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="sentinel-relay-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        (self.tmp / "traces").mkdir()
        patch = mock.patch.dict(os.environ, {
            "AUTOSDD_TRACE_DIR": str(self.tmp / "traces"),
            "AUTOSDD_HANDOFF_DIR": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.pkg = self.tmp / f"{OLD}_20261218T024233Z.md"
        self.pkg.write_text(f"# 交接包 <!-- sessionctl-handoff sid={OLD} at=x -->\n",
                            encoding="utf-8")

    def quiet(self, fn, *args, **kw):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return fn(*args, **kw), err.getvalue()

    def relay(self, backend: Backend, env=None, targets=None):
        return self.quiet(
            relay_mod.relay, OLD, targets if targets is not None else [(NEW, self.tmp / "n")],
            env=env or {}, disarm=backend.disarm_old, S=backend.seams())


class RelayOrderTest(Base):
    def test_req_ctl_61_new_sentinel_is_proven_before_the_old_one_is_removed(self) -> None:
        backend = Backend()
        ok, _ = self.relay(backend)
        self.assertTrue(ok)
        kinds = [c[0] for c in backend.calls if c[0] in ("arm", "verify", "disarm")]
        self.assertEqual(kinds, ["arm", "verify", "disarm"])
        self.assertEqual(backend.jobs, {TASK + NEW})

    def test_req_ctl_61_no_proof_keeps_the_old_sentinel(self) -> None:
        for name, backend in (("arm_failed", Backend(arm_ok=False)),
                              ("no_next_run_time", Backend(proof_rc=1))):
            with self.subTest(name):
                ok, err = self.relay(backend)
                self.assertFalse(ok)
                self.assertIn(TASK + OLD, backend.jobs)
                self.assertNotIn(("disarm", TASK + OLD), backend.calls)
                self.assertIn("保留舊哨兵", err)

    def test_unknown_new_session_keeps_the_old_sentinel(self) -> None:
        backend = Backend()
        self.assertFalse(self.relay(backend, targets=[])[0])
        self.assertIn(TASK + OLD, backend.jobs)

    def test_sentinel_off_arms_nothing_and_still_removes_the_old_one(self) -> None:
        backend = Backend()
        self.assertTrue(self.relay(backend, env={"AUTOSDD_SENTINEL_OFF": "1"})[0])
        self.assertEqual(backend.jobs, set())

    def test_new_targets_follow_the_harness_registry_of_the_spawned_pid(self) -> None:
        folder = self.tmp / "sessions"
        folder.mkdir()
        (folder / "77.json").write_text(json.dumps({"pid": 77, "sessionId": NEW}), "utf-8")
        fresh = ["noise.jsonl", f"{NEW}.jsonl"]
        got = relay_mod.new_targets(77, fresh, self.tmp, folder)
        self.assertEqual([sid for sid, _ in got], [NEW])
        all_of = relay_mod.new_targets(78, fresh, self.tmp, folder)
        self.assertEqual(sorted(sid for sid, _ in all_of), sorted([NEW, "noise"]),
                         "登記檔認不出 ⇒ 全部武裝，不猜")


class AckTest(Base):
    def test_req_ctl_61_ack_arms_the_manual_successor_only_with_its_transcript(self) -> None:
        backend = Backend()
        kw = {"projects_dir": self.tmp, "S": backend.seams(), "disarm": backend.disarm_old}
        self.quiet(relay_mod.after_ack, self.pkg, NEW, {}, **kw)
        self.assertEqual(backend.jobs, {TASK + OLD}, "沒有逐字稿 ⇒ 什麼都不動")
        (self.tmp / f"{NEW}.jsonl").write_text("{}\n", encoding="utf-8")
        self.quiet(relay_mod.after_ack, self.pkg, OLD, {}, **kw)
        self.assertEqual(backend.jobs, {TASK + OLD}, "原主人自 ack＝續跑，不接力")
        self.quiet(relay_mod.after_ack, self.pkg, NEW, {}, **kw)
        self.assertEqual(backend.jobs, {TASK + NEW})


class HandedOverTest(Base):
    def test_req_ctl_63_old_sentinel_retires_only_when_successor_is_covered(self) -> None:
        backend = Backend()
        seams = {"S": backend.seams(), "base": self.tmp, "env": {}}
        self.assertIsNone(relay_mod.handed_over(OLD, **seams), "沒 ack")
        self.pkg.with_suffix(".ack").write_text(f"acked x sid={NEW}\n", encoding="utf-8")
        self.assertIsNone(relay_mod.handed_over(OLD, **seams), "對方沒有哨兵 ⇒ 不解除")
        backend.jobs.add(TASK + NEW)
        verdict = relay_mod.handed_over(OLD, **seams)
        self.assertEqual((verdict["action"], verdict["state"], verdict["superseded_by"]),
                         ("disarm", "superseded", NEW))
        self.pkg.with_suffix(".ack").write_text(f"acked x sid={OLD}\n", encoding="utf-8")
        self.assertIsNone(relay_mod.handed_over(OLD, **seams), "自 ack＝續跑")


class PatrolWallTest(Base):
    """REQ-CTL-67～69：巡邏看到撞線事件時——漂移落痕跡、後備重置時刻、關掉撞牆新窗的舊視窗。"""

    def event(self, **over) -> dict:
        return {"kind": "quota_session", "timestamp": "2026-12-18T02:46:26Z",
                "text": "Allowance used up", "wording_known": False, "wall": True,
                "resets_at": None, **over}

    def trace_rows(self, name: str) -> list[dict]:
        path = self.tmp / "traces" / "autosdd_session_switch.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        return [r for r in map(json.loads, lines) if r["event"] == name]

    def patrol(self, event, closer=None):
        closer = closer or mock.Mock(return_value={"closed": False, "reason": "not_idle"})
        got = relay_mod.on_patrol_event(NEW, event, self.tmp / "n.jsonl", closer=closer,
                                        env={"AUTOSDD_HANDOFF_DIR": str(self.tmp)})
        return got, closer

    def cache(self, axes: list[dict]) -> None:
        import quota_meter

        os.environ[quota_meter.CACHE_DIR_ENV] = str(self.tmp)
        quota_meter.cache_path().write_text(
            json.dumps({"schema": quota_meter.SCHEMA, "axes": axes}), encoding="utf-8")

    def test_req_ctl_67_unknown_wording_is_traced_once(self) -> None:
        long = "Allowance used up " + "x" * 300
        for _ in range(2):
            self.patrol(self.event(text=long, resets_at="2026-12-22T19:00:00+08:00"))
        rows = self.trace_rows("limit_wording_unknown")
        self.assertEqual(len(rows), 1)
        self.assertLessEqual(len(rows[0]["text"]), 160)
        self.patrol(self.event(wording_known=True, resets_at="2026-12-22T19:00:00+08:00"))
        self.assertEqual(len(self.trace_rows("limit_wording_unknown")), 1)

    def test_req_ctl_68_missing_reset_comes_from_the_usage_cache_or_stays_missing(self) -> None:
        self.cache([{"pct": 100.0, "resets_at": "2026-12-22T19:00:00+08:00"}])
        got, _ = self.patrol(self.event())
        self.assertEqual((got["resets_at"], got["reset_source"]),
                         ("2026-12-22T19:00:00+08:00", "probe-verbatim"))
        self.cache([])
        with mock.patch("quota_meter.refresh", return_value=None):
            got, _ = self.patrol(self.event())
        self.assertIsNone(got["resets_at"])

    def test_req_ctl_68_non_structural_throttle_never_borrows_the_usage_reset(self) -> None:
        self.cache([{"pct": 100.0, "resets_at": "2026-12-22T19:00:00+08:00"}])
        got, _ = self.patrol(self.event(wall=False, text="Rate limited"))
        self.assertIsNone(got["resets_at"])

    def test_req_ctl_69_multi_window_spawn_closes_nothing(self) -> None:
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW, "other"])
        _, closer = self.patrol(self.event(resets_at="2026-12-22T19:00:00+08:00"))
        closer.assert_not_called()

    def test_req_ctl_69_the_handed_over_fact_retires_the_old_sentinel_and_arming(self) -> None:
        import sentinel_lifecycle_arm as arm

        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        self.patrol(self.event(resets_at="2026-12-22T19:00:00+08:00"))
        self.assertEqual(relay_mod.walled_successor(OLD), NEW)
        backend = Backend()
        seams = {"S": backend.seams(), "base": self.tmp, "env": {}}
        self.assertIsNone(relay_mod.handed_over(OLD, **seams), "接班者沒哨兵 ⇒ 不解除")
        backend.jobs.add(TASK + NEW)
        self.assertEqual(relay_mod.handed_over(OLD, **seams)["superseded_by"], NEW)
        with mock.patch("lib.sessionctl.sentinel_relay.handed_over", return_value={"action": "x"}):
            got = arm.maybe_arm(self.tmp / "o.jsonl", OLD, plan_path="p", spawn=self.fail,
                                tmp_dir=str(self.tmp))
        self.assertEqual(got, "handed-over")

    def test_req_ctl_69_handed_over_survives_the_entry_file_first_on_path(self) -> None:
        """WHY：`tools/` 排在前面時裸名 `sessionctl` 是入口檔，import 失敗被吞 ⇒ 舊窗重掛哨兵。"""
        code = ("import sys\n"
                "sys.path[:0] = [sys.argv[1], sys.argv[2]]\n"
                "import sentinel_lifecycle_arm as arm\n"
                "from lib.sessionctl import sentinel_relay\n"
                "sentinel_relay.handed_over = lambda sid, **kw: {'action': 'x'}\n"
                "print(arm._handed_over('sid'))\n")
        tools = _REPO_ROOT / "tools"
        proc = subprocess.run([sys.executable, "-c", code, str(tools), str(tools / "lib")],
                              capture_output=True, encoding="utf-8", errors="replace",
                              timeout=60, check=False)
        self.assertEqual(proc.stdout.strip(), "True", proc.stderr)

    def test_req_ctl_69_walled_successor_closes_the_predecessor(self) -> None:
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        event = self.event(resets_at="2026-12-22T19:00:00+08:00")
        _, closer = self.patrol(event)
        self.assertEqual(closer.call_args.args[:3], (OLD, NEW, self.pkg))
        _, closer = self.patrol(None)
        closer.assert_not_called()
        _, closer = self.patrol(dict(event, kind="quota_spend"))
        closer.assert_not_called()
        self.pkg.with_suffix(".ack").write_text(f"acked x sid={NEW}\n", encoding="utf-8")
        _, closer = self.patrol(event)
        closer.assert_not_called()

    def test_req_ctl_69_a_throttle_that_is_not_a_wall_closes_nothing(self) -> None:
        """WHY（複審 F1）：暫時性 429 幾分鐘就好，舊窗沒有理由免 ack 收掉。"""
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        for text in ("API Error: Rate limited", "API Error: 429 exceed the rate limit"):
            _, closer = self.patrol(self.event(wall=False, text=text))
            closer.assert_not_called()
        self.assertEqual(relay_mod.walled_successor(OLD), "")
        _, closer = self.patrol(self.event(wall=False, text="limit · resets 7pm"))
        closer.assert_called_once()

    def test_req_ctl_69_a_kept_predecessor_keeps_its_sentinel(self) -> None:
        """WHY（複審 F5 n13）：「留：」保留舊窗時，撞牆接班者不得讓舊哨兵自我解除。"""
        from lib.sessionctl import oldwin

        relay_mod.switch.trace("walled_handover", sid=OLD, new=NEW)
        backend = Backend()
        backend.jobs.add(TASK + NEW)
        seams = {"S": backend.seams(), "base": self.tmp, "env": {}}
        self.assertEqual(relay_mod.handed_over(OLD, **seams)["superseded_by"], NEW)
        veto = oldwin.veto_path(self.pkg, True)
        veto.parent.mkdir(parents=True, exist_ok=True)
        veto.write_text("{}", encoding="utf-8")
        self.assertIsNone(relay_mod.handed_over(OLD, **seams))

    def test_req_ctl_69_settled_predecessor_is_not_retried_every_patrol(self) -> None:
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        event = self.event(resets_at="2026-12-22T19:00:00+08:00")
        for reason in ("not_idle", "identity_unverified"):
            _, closer = self.patrol(event, mock.Mock(return_value={"reason": reason}))
            closer.assert_called_once()
        _, closer = self.patrol(event)
        closer.assert_not_called()

    def relay_to(self, newer: str, event: dict, closer) -> None:
        relay_mod.on_patrol_event(newer, event, self.tmp / "n.jsonl", closer=closer,
                                  env={"AUTOSDD_HANDOFF_DIR": str(self.tmp)})

    def test_req_ctl_72_the_latest_walled_successor_replaces_the_first(self) -> None:
        """WHY（OI-20261223-019）：同一舊窗開過兩個接班者，重試與讓路都要認最新的那個。"""
        newer = "cccccccc-1111-2222-3333-444444444444"
        event = self.event(resets_at="2026-12-22T19:00:00+08:00")
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        self.patrol(event)
        (self.tmp / f"{OLD}_20261219T024233Z.md").write_text(
            f"# x <!-- sessionctl-handoff sid={OLD} at=y -->\n", encoding="utf-8")
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[newer])
        closer = mock.Mock(return_value={"closed": False, "reason": "not_idle"})
        for sid in (newer, NEW, newer, NEW):
            self.relay_to(sid, event, closer)
        self.assertEqual({c.args[1] for c in closer.call_args_list}, {newer})
        self.assertEqual(relay_mod.walled_successor(OLD), newer)
        self.assertEqual([r["new"] for r in self.trace_rows("walled_handover")], [NEW, newer])
        backend = Backend()
        backend.jobs.add(TASK + newer)
        seams = {"S": backend.seams(), "base": self.tmp, "env": {}}
        self.assertEqual(relay_mod.handed_over(OLD, **seams)["superseded_by"], newer)

    def test_req_ctl_72_a_settled_window_still_hands_over_to_the_newer_successor(self) -> None:
        newer = "cccccccc-1111-2222-3333-444444444444"
        event = self.event(resets_at="2026-12-22T19:00:00+08:00")
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[NEW])
        self.patrol(event, mock.Mock(return_value={"closed": True}))
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=[newer])
        closer = mock.Mock()
        self.relay_to(newer, event, closer)
        closer.assert_not_called()
        self.assertEqual(relay_mod.walled_successor(OLD), newer)

    def test_req_ctl_69_a_window_not_opened_by_handoff_closes_nothing(self) -> None:
        relay_mod.switch.trace("sentinel_relayed", sid=OLD, new=["someone-else"])
        _, closer = self.patrol(self.event(resets_at="2026-12-22T19:00:00+08:00"))
        closer.assert_not_called()

if __name__ == "__main__":
    unittest.main()
