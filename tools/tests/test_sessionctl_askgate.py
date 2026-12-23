"""AskUserQuestion 閘（ADR-XPLAT-004 §2.21 D1／D2；DEF-200-690）。

TCS-AutoSwitch REQ-SUP-01～04、E2E-SUP-01（sid 4a45bc75 重放）、E2E-SUP-02／03 的備援替身。
WHY：AskUserQuestion 讓回合不結束，背景代理的交卷通知與 watch 叫醒全部排隊（2026-11-20 卡
418.9 分鐘）；閘與 Stop 守衛的推回文字必須同一判準、不得互相矛盾。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))
sys.path.insert(0, str(_REPO_ROOT / "tools" / "lib"))

from lib.sessionctl import askgate, seal  # noqa: E402

_GUARD = _REPO_ROOT / ".claude" / "hooks" / "sessionctl_guard.py"
_HANDOFF = _REPO_ROOT / ".claude" / "hooks" / "check_pending_handoff.py"
_FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "autoswitch"
            / "sup01-4a45bc75.roster.json")
SID = "11111111-2222-3333-4444-555555555555"
_ASK = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "session_id": SID,
        "tool_input": {"questions": []}}
_TASKS = [{"type": "subagent", "status": "running", "id": "a1"},
          {"type": "shell", "status": "running", "id": "s1", "command": "sleep 9"},
          {"type": "subagent", "status": "completed", "id": "a2"}]
_HANDOFF_CLAIM = "已全部完成，剩下一件事請掌舵者決定是否刪除舊分支。"


def _tmp(case: unittest.TestCase) -> Path:
    holder = tempfile.TemporaryDirectory(prefix="askgate-")
    case.addCleanup(holder.cleanup)
    return Path(holder.name)


def _write_agent(projects: Path, sid: str, aid: str, first: str, last: str) -> None:
    """`<projects>/<sid>/subagents/agent-<aid>.jsonl`：只有首末兩筆記錄（時戳，無內容）。"""
    folder = projects / sid / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "timestamp": first},
            {"type": "assistant", "timestamp": last,
             "message": {"id": f"m-{aid}", "usage": {"input_tokens": 1, "output_tokens": 1}}}]
    (folder / f"agent-{aid}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _env(tmp: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("AUTOSDD_UNATTENDED", "AUTOSDD_SESSION_SWITCH_MODE", "AUTOSDD_SESSIONCTL_GUARD_OFF"))}
    env.update({"AUTOSDD_TRACE_DIR": str(tmp / "tr"), "PYTHONUTF8": "1", **extra})
    (tmp / "tr").mkdir(exist_ok=True)
    return env


def _traces(tmp: Path) -> list[dict]:
    path = tmp / "tr" / "autosdd_session_switch.jsonl"
    rows = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return [r for r in map(json.loads, rows) if r.get("event") == askgate.TRACE_EVENT]


def _run_guard(payload: dict, env: dict):
    return subprocess.run([sys.executable, str(_GUARD)], input=json.dumps(payload), env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


class InflightAgentsTest(unittest.TestCase):
    """REQ-SUP-01：`tools/lib/sessionctl/askgate.py` 在飛判準單一家（payload 優先、缺席退讀檔）。"""

    def test_payload_counts_only_running_subagents(self) -> None:
        rows = askgate.inflight_agents({"background_tasks": _TASKS}, SID)
        self.assertEqual([r["id"] for r in rows], ["a1"])

    def test_a_single_object_and_a_missing_status_count_as_running(self) -> None:
        one = {"background_tasks": {"type": "subagent", "id": "x"}}
        self.assertEqual(len(askgate.inflight_agents(one, SID)), 1)

    def test_absent_field_falls_back_to_the_roster_files(self) -> None:
        projects = _tmp(self)
        stamp = datetime.now().astimezone().isoformat()
        _write_agent(projects, SID, "afresh", stamp, stamp)
        payload = {"session_id": SID, "transcript_path": str(projects / f"{SID}.jsonl")}
        self.assertEqual([r["id"] for r in askgate.inflight_agents(payload, SID)], ["afresh"])
        self.assertEqual(askgate.inflight_agents({"session_id": "other", "transcript_path": str(
            projects / "other.jsonl")}, "other"), [])

    def test_degenerate_input_fails_open_to_empty(self) -> None:
        self.assertEqual(askgate.inflight_agents(None, SID), [])  # type: ignore[arg-type]
        with mock.patch.object(askgate.roster, "_tasks", side_effect=RuntimeError("boom")):
            self.assertEqual(askgate.inflight_agents({"background_tasks": []}, SID), [])

    def test_seal_agents_running_delegates_to_the_same_judgement(self) -> None:
        for payload in ({"background_tasks": _TASKS}, {"background_tasks": []},
                        {"background_tasks": [_TASKS[1]]}):
            self.assertEqual(seal.agents_running(payload, SID),
                             bool(askgate.inflight_agents(payload, SID)))


class PretoolVerdictTest(unittest.TestCase):
    """REQ-SUP-02：`tools/lib/sessionctl/askgate.py` 擋與放行的邊界；擋時落 `askgate_block`。"""

    def setUp(self) -> None:
        self.tmp = _tmp(self)
        patcher = mock.patch.dict(os.environ, _env(self.tmp))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _ask(self, **extra) -> dict:
        return {**_ASK, "background_tasks": _TASKS, **extra}

    def test_blocks_the_main_agent_with_three_keywords_and_three_exits(self) -> None:
        rc, text = askgate.pretool_verdict(self._ask(), os.environ)
        self.assertEqual(rc, 2)
        for word in ("在飛", "代決", "TaskStop", "親打"):
            self.assertIn(word, text)
        self.assertEqual(len(_traces(self.tmp)), 1)

    def test_every_other_case_passes_without_a_trace(self) -> None:
        cases = {
            "no agent in flight": ({**_ASK, "background_tasks": [_TASKS[1]]}, {}),
            "subagent caller": (self._ask(agent_id="agent-1"), {}),
            "unattended window": (self._ask(), {"AUTOSDD_UNATTENDED": "1"}),
            "mode notify": (self._ask(), {"AUTOSDD_SESSION_SWITCH_MODE": "notify"}),
            "mode off": (self._ask(), {"AUTOSDD_SESSION_SWITCH_MODE": "off"}),
            "other tool": (self._ask(tool_name="Read"), {}),
        }
        for label, (payload, extra) in cases.items():
            with self.subTest(label), mock.patch.dict(os.environ, extra):
                self.assertEqual(askgate.pretool_verdict(payload, os.environ), (0, ""))
        self.assertEqual(_traces(self.tmp), [])

    def test_garbage_payload_fails_open(self) -> None:
        self.assertEqual(askgate.pretool_verdict("nope", os.environ), (0, ""))  # type: ignore


class Sup01ReplayTest(unittest.TestCase):
    """E2E-SUP-01：sid 4a45bc75 的代理時戳重放（真時戳、去內容），餵 askgate 與兩支 hook。"""

    def setUp(self) -> None:
        self.tmp = _tmp(self)
        self.fx = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        self.projects = self.tmp / "projects"
        self.ask_at = datetime.fromisoformat(self.fx["ask_at"])
        for agent in self.fx["agents"]:
            last = min(datetime.fromisoformat(agent["last"].replace("Z", "+00:00")), self.ask_at)
            _write_agent(self.projects, self.fx["sid"], agent["id"], agent["first"],
                         last.isoformat())
        self.payload = {"session_id": self.fx["sid"], "tool_name": "AskUserQuestion",
                        "transcript_path": str(self.projects / f"{self.fx['sid']}.jsonl")}
        patcher = mock.patch.dict(os.environ, _env(self.tmp))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_gate_blocks_at_the_incident_moment(self) -> None:
        rc, text = askgate.pretool_verdict(self.payload, os.environ, now=self.ask_at)
        self.assertEqual(rc, 2)
        self.assertIn("在飛", text)
        self.assertIn("代決", text)

    def test_the_gate_is_open_once_every_agent_is_long_quiet(self) -> None:
        later = self.ask_at + timedelta(hours=7)
        self.assertEqual(askgate.pretool_verdict(self.payload, os.environ, now=later), (0, ""))

    def test_the_stop_guard_pushes_decide_not_the_question_tool(self) -> None:
        import importlib.util  # noqa: PLC0415

        spec = importlib.util.spec_from_file_location("cph_sup01", _HANDOFF)
        assert spec is not None and spec.loader is not None
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        stop_at = datetime.fromisoformat(self.fx["stop_at"])
        hits = hook.pending_handoff_hits(_HANDOFF_CLAIM)
        self.assertTrue(hits)
        reason = hook.handoff_reason(hits, self.payload, now=stop_at)
        self.assertIn("代決", reason)
        self.assertNotIn("AskUserQuestion", reason)
        idle = hook.handoff_reason(hits, self.payload, now=stop_at + timedelta(hours=7))
        self.assertIn("AskUserQuestion", idle, "無在飛代理時文字逐字維持原樣")


class GuardHookProcessTest(unittest.TestCase):
    """REQ-SUP-03＋E2E-SUP-02／03 備援：`.claude/hooks/sessionctl_guard.py` 真行程吃 payload。

    `claude -p` 無 AskUserQuestion 工具（init 工具清單與 ToolSearch 皆查無，2026-12-05 實測），
    真機 hook 行程由此替身＋互動視窗目視承接。"""

    def setUp(self) -> None:
        self.tmp = _tmp(self)

    def test_blocks_with_rc2_and_writes_the_trace(self) -> None:
        done = _run_guard({**_ASK, "background_tasks": _TASKS}, _env(self.tmp))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("在飛", done.stderr)
        self.assertEqual(len(_traces(self.tmp)), 1)

    def test_passes_when_nothing_is_in_flight_or_the_caller_is_a_subagent(self) -> None:
        for payload in ({**_ASK, "background_tasks": []},
                        {**_ASK, "background_tasks": _TASKS, "agent_id": "x"}):
            done = _run_guard(payload, _env(self.tmp))
            self.assertEqual((done.returncode, done.stderr), (0, ""))
        env = _env(self.tmp, AUTOSDD_UNATTENDED="1")
        done = _run_guard({**_ASK, "background_tasks": _TASKS}, env)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(_traces(self.tmp), [])

    def test_the_global_escape_hatch_still_works(self) -> None:
        env = _env(self.tmp, AUTOSDD_SESSIONCTL_GUARD_OFF="1")
        self.assertEqual(_run_guard({**_ASK, "background_tasks": _TASKS}, env).returncode, 0)

    def test_registered_matcher_and_the_stop_wording_do_not_contradict(self) -> None:
        settings = json.loads((_REPO_ROOT / ".claude" / "settings.json").read_text("utf-8-sig"))
        matchers = [g["matcher"] for g in settings["hooks"]["PreToolUse"]
                    if any("sessionctl_guard.py" in (h.get("args") or [""])[-1]
                           for h in g["hooks"])]
        self.assertEqual(len(matchers), 1)
        self.assertIn("AskUserQuestion", matchers[0].split("|"))


if __name__ == "__main__":
    unittest.main()
