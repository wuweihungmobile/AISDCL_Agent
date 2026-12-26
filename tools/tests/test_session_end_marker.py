"""`.claude/hooks/session_end_marker.py` 的行為鎖（PRD §4.5.16；OI-20261226-019）：真的起子行程。"""
import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / ".claude" / "hooks" / "_hook_launcher.py"
HOOK = ".claude/hooks/session_end_marker.py"
SID = "11111111-2222-3333-4444-555555555555"


class SessionEndMarkerHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="s62_end_marker_")
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, AUTOSDD_TRACE_DIR=self.tmp.name,
                        CLAUDE_PROJECT_DIR=str(ROOT), HOME=self.tmp.name,
                        USERPROFILE=self.tmp.name, CLAUDE_CODE_ENTRYPOINT="cli")

    def run_hook(self, payload, **env):
        text = payload if isinstance(payload, str) else json.dumps(payload)
        done = subprocess.run(  # child-encoding-ok: launcher 轉手 runpy，hook 自帶 UTF-8
            [sys.executable, str(LAUNCHER), HOOK], input=text, text=True, encoding="utf-8",
            capture_output=True, timeout=60, env={**self.env, **env}, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def marker(self):
        path = Path(self.tmp.name) / "lost_window" / f"{SID}.marker.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def test_start_then_end_records_both(self):
        self.run_hook({"session_id": SID, "hook_event_name": "SessionStart"})
        self.assertIn("started_at", self.marker())
        self.assertNotIn("reason", self.marker())
        self.run_hook({"session_id": SID, "hook_event_name": "SessionEnd",
                       "reason": "prompt_input_exit"})
        self.assertEqual(self.marker()["reason"], "prompt_input_exit")
        self.assertEqual(self.marker()["idle_s"] is None, sys.platform != "win32")
        self.assertGreaterEqual(self.marker()["at"], self.marker()["started_at"])

    def test_next_start_clears_previous_end(self):
        self.run_hook({"session_id": SID, "hook_event_name": "SessionEnd", "reason": "other"})
        self.run_hook({"session_id": SID, "hook_event_name": "SessionStart"})
        self.assertNotIn("at", self.marker())

    def test_headless_entrypoint_is_ignored(self):
        self.run_hook({"session_id": SID, "hook_event_name": "SessionEnd", "reason": "other"},
                      CLAUDE_CODE_ENTRYPOINT="sdk-cli")
        self.assertIsNone(self.marker())

    def test_bad_input_is_rc0_and_writes_nothing(self):
        for payload in ("not json", "", {"session_id": "../x", "hook_event_name": "SessionEnd"}):
            self.run_hook(payload)
        self.assertEqual(list(Path(self.tmp.name).glob("**/*.marker.json")), [])

    def test_registered_on_both_events(self):
        hooks = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        for event in ("SessionStart", "SessionEnd"):
            args = [a for g in hooks["hooks"][event] for h in g["hooks"] for a in h["args"]]
            self.assertIn(HOOK, args, event)


if __name__ == "__main__":
    unittest.main()
