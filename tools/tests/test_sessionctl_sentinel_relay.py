"""交棒哨兵接力（ADR-XPLAT-004 §2.25；TCS-Control REQ-CTL-61～63）。

受測：`tools/lib/sessionctl/sentinel_relay.py` 與 `handoff.spawn` 的接線。假排程後端＋tmp 居所，
不碰真排程器、真 `~/.claude`、真 `~/.autosdd`。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
