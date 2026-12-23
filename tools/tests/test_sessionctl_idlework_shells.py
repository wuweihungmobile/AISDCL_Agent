"""第七類停與洩漏圍籬的兩個假紅（OI-20261208-007／013；ADR-XPLAT-004 §2.22 D6、§2.13.11）。

證據：2026-12-08 sid ad3c5c9d 的非構造性逐字稿。
· 007：兩支 running 背景 shell（`runlong … autopilot merge`、310 秒叫醒計時）結束時 harness 會叫醒
  主控，`tools/lib/sessionctl/idlework.py` 的 Stop 閘卻只認背景代理，照推回「自認完成、積壓在」。
· 013：`sessionctl park` 登記的 `AutoSDD_HandoffSpawn_<sid8>_<時刻>` 在 autopilot merge 全套期間被
  `tools/lib/sentinel_lifecycle.py::leak_fence` 判成測試洩漏（`session_of` 只認哨兵前綴）。
真行程、不碰真排程器：hook 走 `.claude/hooks/sessionctl_guard.py` 子行程（沙盒額度快取＋沙盒 OIR）；
圍籬走子行程內以替身排程器呼叫真 `leak_fence`。每案有「少一個條件」的負控。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.sessionctl import idlework  # noqa: E402

HOOK = _REPO / ".claude" / "hooks" / "sessionctl_guard.py"
OPENITEMS = _REPO / "tools" / "openitems.py"
PARAMS_REL = "docs/06_quality/OpenItems_Protocol/params.json"
SRC = "docs/02_architecture/Root_Layout_and_Module_Placement.md#oi007"
SID = "d41c0b7e-5a2f-4c3e-8f10-6b9a7c2e1d55"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(argv, env, stdin=None, cwd=None):
    return subprocess.run([str(a) for a in argv], input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120, check=False, env=env,
                          cwd=str(cwd) if cwd else None, creationflags=NOWIN)


class ShellInflightPredicateTest(unittest.TestCase):
    """`tools/lib/sessionctl/idlework.py::shells_running` 的判準（純函式層）。"""

    def test_only_a_running_non_supervision_shell_counts(self) -> None:
        sh = {"type": "shell", "status": "running", "command": "sleep 310"}
        self.assertTrue(idlework.shells_running({"background_tasks": [sh]}))
        self.assertTrue(idlework.shells_running({"background_tasks": sh}))  # 單元素為物件
        self.assertFalse(idlework.shells_running({"background_tasks": [dict(sh, status="done")]}))
        self.assertFalse(idlework.shells_running({"background_tasks": [dict(sh, type="subagent")]}))
        self.assertFalse(idlework.shells_running({}))  # 舊 harness 沒有欄位＝不判

    def test_watch_and_keepwarm_shells_are_not_inflight_work(self) -> None:
        """keepwarm 是第七類停之後才要掛的東西、watch 無代理時只是監督：兩者都不帶工作回來。"""
        for cmd in ("python tools/sessionctl.py watch --sid x",
                    "& 'py.exe' 'tools\\sessionctl.py' keepwarm --sid x"):
            task = {"type": "shell", "status": "running", "command": cmd}
            self.assertFalse(idlework.shells_running({"background_tasks": [task]}), cmd)


class StopHookRunningShellTest(unittest.TestCase):
    """真 Stop hook 子行程＋沙盒 OIR 有 work 積壓＋額度 CONTINUE（形狀同 RV-IW1 夾具）。"""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="iw-shell-")
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        for name in ("qcache", "traces", "handoff", "plans", "projects"):
            (self.root / name).mkdir()
        params = self.root / PARAMS_REL
        params.parent.mkdir(parents=True)
        params.write_text((_REPO / PARAMS_REL).read_text(encoding="utf-8"), encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("AUTOSDD_UNATTENDED", "AUTOSDD_SESSIONCTL_GUARD_OFF",
                                 "AUTOSDD_KEEPWARM_OFF", "AUTOSDD_PARK_GUARD_OFF")}
        self.env.update({"PYTHONUTF8": "1", "CLAUDE_PROJECT_DIR": str(self.root),
                         "AUTOSDD_QUOTA_CACHE_DIR": str(self.root / "qcache"),
                         "AUTOSDD_TRACE_DIR": str(self.root / "traces"),
                         "AUTOSDD_HANDOFF_DIR": str(self.root / "handoff"),
                         "AUTOSDD_PLAN_DIR": str(self.root / "plans"),
                         "AUTOSDD_KEEPWARM_MIN_CTX_TOKENS": "1", "AUTOSDD_SENTINEL_OFF": "1"})
        done = _run([sys.executable, OPENITEMS, "--root", self.root, "open", "--kind", "work",
                     "--title", "沙盒積壓項", "--source", SRC, "--scope", "oi007",
                     "--by", "sid:oi007"], self.env)
        self.assertEqual(done.returncode, 0, done.stdout[-300:] + done.stderr[-300:])
        self._quota()
        self.tp = self._seed()

    def _quota(self) -> None:
        now = datetime.now().astimezone()
        axes = [{"kind": k, "pct": pct, "via": "rv", "resets_at": (
            now + timedelta(minutes=m)).isoformat(timespec="seconds")}
            for k, pct, m in (("five_hour", 20.0, 240), ("seven_day", 13.0, 3 * 24 * 60))]
        body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200,
                "measured_at": now.isoformat(timespec="seconds"), "axes": axes}
        (self.root / "qcache" / "autosdd_quota.json").write_text(json.dumps(body), encoding="utf-8")

    def _seed(self) -> Path:
        t0 = datetime.now(UTC) - timedelta(minutes=2)
        usage = {"input_tokens": 1, "cache_read_input_tokens": 196_552,
                 "cache_creation_input_tokens": 0, "output_tokens": 7}
        rows = [{"type": "user", "timestamp": t0.isoformat(), "origin": {"kind": "human"},
                 "message": {"role": "user", "content": "請繼續"}},
                {"type": "assistant", "timestamp": (t0 + timedelta(minutes=1)).isoformat(),
                 "message": {"id": "m1", "usage": usage}}]
        path = self.root / "projects" / f"{SID}.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                        encoding="utf-8", newline="\n")
        return path

    def stop(self, tasks) -> str:
        payload = {"hook_event_name": "Stop", "session_id": SID, "transcript_path": str(self.tp),
                   "stop_hook_active": False, "background_tasks": tasks}
        proc = _run([sys.executable, HOOK], self.env, stdin=json.dumps(payload), cwd=self.root)
        self.assertEqual(proc.returncode, 0, proc.stderr[-300:])
        docs = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
        doc = json.loads(docs[-1]) if docs else {}
        return str(doc.get("reason", "")) if doc.get("decision") == "block" else ""

    def test_control_without_any_background_task_still_pushes_the_seventh_stop(self) -> None:
        """負控：同夾具、無任何背景任務 ⇒ 推回第七類停（證明夾具活著、閘沒被一併弄啞）。"""
        self.assertIn("第七類停", self.stop([]))

    def test_a_running_background_shell_means_the_stop_is_not_pushed(self) -> None:
        """修後：running 背景 shell 結束會叫醒主控 ⇒ 不推回（舊碼：照推，本案紅）。"""
        shells = [{"id": "b1", "type": "shell", "status": "running",
                   "command": "python tools/sessionctl.py runlong --out o -- autopilot merge"},
                  {"id": "b2", "type": "shell", "status": "running", "command": "sleep 310"}]
        self.assertNotIn("第七類停", self.stop(shells))

    def test_a_finished_shell_or_a_keepwarm_shell_does_not_hold_the_gate_open(self) -> None:
        """負控：已結束的 shell、依設計掛著的 keepwarm 都不是事件源 ⇒ 仍推回。"""
        done = {"id": "b3", "type": "shell", "status": "completed", "command": "sleep 5"}
        kw = {"id": "b4", "type": "shell", "status": "running",
              "command": f"python tools/sessionctl.py keepwarm --sid {SID}"}
        self.assertIn("第七類停", self.stop([done]))
        self.assertIn("第七類停", self.stop([kw]))


_FENCE_CHILD = r"""
import sys, time
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import schedule_backend, sentinel_lifecycle

class Fake:
    name = "fake-carrier"
    def __init__(self): self.jobs = []
    def list_jobs(self, prefix): return list(self.jobs)
    def evidence_hint(self): return "fake"

fake = Fake()
schedule_backend.select = lambda *a, **k: fake
labels = sys.argv[4:]
def run():
    fake.jobs.extend(labels)
    return 0
print("FENCE_RC=%d" % sentinel_lifecycle.leak_fence(run, projects_dir=Path(sys.argv[3])))
"""


class LeakFenceParkLabelTest(unittest.TestCase):
    """真子行程內以替身排程器呼叫真 `leak_fence`；絕不在真排程器登記任何工作。"""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="iw-fence-")
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.projects = self.root / "projects"
        self.script = self.root / "fence_child.py"
        self.script.write_text(_FENCE_CHILD, encoding="utf-8")
        (self.root / "tmp").mkdir()

    def _session(self, sid: str, offset_s: float) -> None:
        stamp = (datetime.now(UTC) + timedelta(seconds=offset_s)).isoformat()
        path = self.projects / "slug" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"type": "assistant", "timestamp": stamp, "message": {
            "model": "claude-opus-5", "usage": {"input_tokens": 1}}}) + "\n", encoding="utf-8")

    def fence(self, *labels: str) -> tuple[int, str]:
        env = {k: v for k, v in os.environ.items()}
        env.update({"PYTHONUTF8": "1", "TEMP": str(self.root / "tmp"),
                    "TMP": str(self.root / "tmp"), "TMPDIR": str(self.root / "tmp"),
                    "AUTOSDD_TRACE_DIR": str(self.root / "tmp")})
        proc = _run([sys.executable, self.script, _REPO / "tools" / "lib", _REPO / "tools",
                     self.projects, *labels], env)
        rc = int(proc.stdout.rsplit("FENCE_RC=", 1)[1].split()[0])
        return rc, proc.stderr

    def test_a_park_job_of_a_live_session_is_not_a_leak(self) -> None:
        """修後：發起 `park` 的 session 在圍籬期間有對話記錄 ⇒ 合法登記（舊碼：判洩漏，本案紅）。"""
        self._session("ad3c5c9d-ba9a-4f84-b72c-5751767e5791", +120)
        rc, err = self.fence("AutoSDD_HandoffSpawn_ad3c5c9d_202612080522")
        self.assertEqual(rc, 0, err)

    def test_controls_an_unowned_or_stale_or_malformed_park_job_is_still_a_leak(self) -> None:
        """負控（修法不得變漏洞）：沒有對應逐字稿、逐字稿活動早於圍籬起點、名稱不合 park 形狀者
        照判洩漏；與合法者並存時只點名不合法的。"""
        self._session("bbbbbbbb-1111-2222-3333-444444444444", -3600)
        self._session("cccccccc-1111-2222-3333-444444444444", +120)
        for label in ("AutoSDD_HandoffSpawn_eeeeeeee_202612080522",   # 無逐字稿
                      "AutoSDD_HandoffSpawn_bbbbbbbb_202612080522",   # 逐字稿過期
                      "AutoSDD_HandoffSpawn_cccccccc_notatime",       # 名稱不合 park 形狀
                      "AutoSDD_HandoffSpawn_cccccc_202612080522"):    # 前綴不足 8 碼
            rc, err = self.fence(label)
            self.assertEqual(rc, 1, label)
            self.assertIn(label, err)
        rc, err = self.fence("AutoSDD_HandoffSpawn_cccccccc_202612080522",
                             "AutoSDD_HandoffSpawn_eeeeeeee_202612080522")
        self.assertEqual(rc, 1)
        self.assertIn("eeeeeeee", err)
        self.assertNotIn("HandoffSpawn_cccccccc", err)

    def test_a_live_sentinel_of_another_session_is_still_exonerated(self) -> None:
        """回歸：無人 session 的哨兵（全 sid、逐字稿活）既有豁免不受 park 路徑影響。"""
        sid = "17a2edc9-443c-4f07-b1c7-444a2c63ad88"
        self._session(sid, +60)
        rc, err = self.fence(f"AutoSDD_Sentinel_{sid}")
        self.assertEqual(rc, 0, err)


if __name__ == "__main__":
    unittest.main()
