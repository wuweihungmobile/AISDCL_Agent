"""紅燈防範完整架構的判準鎖（APD §21.14；REQ-AP-CI-24～26；OI-20261217-031／20261218-001）。

受測：`tools/lib/ciwait/redaudit.py`（無主紅稽核）、`reroute.py`（macOS 容量改道）、
`flaky.py`（重跑轉綠＝偶發登記）、`failures.classify_reds`（普查的容量分類）、
`failure_patterns`（Gradle 失敗名）、`.github/workflows/macos-compat-ci.yml`（改道輸入）。
夾具＝2026-12-17／18 真資料的形狀（run id、SHA、annotation 原文、Gradle 行皆取自唯讀 gh 查詢）。
每條測試的 WHY 寫在 docstring：修前的行為會讓它紅。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib import failure_patterns  # noqa: E402
from lib.ciwait import (  # noqa: E402
    backoff,
    capacity,
    census,
    failures,
    flaky,
    heal,
    redaudit,
    reroute,
)
from lib.ciwait.oirview import OirView  # noqa: E402

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
SHA_C6 = "c6aade9777758e5ab4ce22876b7ee4f092dc016d"
SHA_63 = "63cb10b14ac022036376e8eb67a99e220537f736"
SHA_11 = "11755c0baf8cb14c96d28b80ba99f5a0d2cd618f"
SHA_FIX = "f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1"
CHAIN = [SHA_C6, SHA_63, SHA_11, SHA_FIX]  # 祖先 → 後代
MAC = "macos-compat-ci"
ANNOTATION = ("The job was not acquired by Runner of type hosted even after multiple attempts")
GRADLE_LINE = ("ResearchWatchSourceApiIT > AT_965_5_1_onlyAdminCanWriteAndEveryoneCanReadAnd"
               "DeniedCallsReachNeitherTheBridgeNorTheTable() FAILED")


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(rid, sha, concl, created, updated=None, *, wf=MAC, status="completed", att=1):
    return {"databaseId": rid, "workflowName": wf, "conclusion": concl, "status": status,
            "headSha": sha, "headBranch": "main", "attempt": att, "createdAt": _ts(created),
            "updatedAt": _ts(updated or created)}


def _is_anc(a: str, b: str) -> bool:
    return a in CHAIN and b in CHAIN and CHAIN.index(a) <= CHAIN.index(b)


def _three_reds() -> list[dict]:
    """三紅：c6aade97（真回歸 attempt 4）、63cb10b1（cancelled）、11755c0b（容量 attempt 2）。"""
    return [_run(50012001015, SHA_C6, "failure", NOW - timedelta(hours=18),
                 NOW - timedelta(hours=14), att=4),
            _run(50053356748, SHA_63, "cancelled", NOW - timedelta(hours=14),
                 NOW - timedelta(hours=10), att=2),
            _run(50100418765, SHA_11, "failure", NOW - timedelta(hours=10),
                 NOW - timedelta(hours=9), att=2)]


def _audit(runs, *, trace=(), oir=None, branches=(), fixed=None):
    return redaudit.audit(runs, now=NOW, minutes=30, trace_rows=list(trace),
                          oir=oir if oir is not None else OirView(), branches=list(branches),
                          fixed=fixed or {}, is_ancestor=_is_anc)


class AuditOwnerTest(unittest.TestCase):
    """REQ-AP-CI-24：每支紅都要對得到負責狀態，否則＝無主紅。"""

    def test_today_three_reds_without_any_owner_are_all_orphans(self):
        """WHY：2026-12-17 晚實況——無退避痕跡、OIR 驅動器被撤 ⇒ 三支都該判無主（修前無判準）。"""
        rows = _audit(_three_reds())
        self.assertEqual([x.owner for x in rows], ["", "", ""])
        self.assertTrue(redaudit.verdict_line(rows, OirView()).startswith(
            "CI_RED_AUDIT=orphan n=3"))

    def test_fresh_backoff_on_tip_owns_whole_superseded_chain(self):
        """WHY：c6aade97 型「已由後代修復、後代驗證卡容量」須合法有主（superseded 追到頭）。"""
        trace = [{"event": capacity.EVENT_BACKOFF, "run": 50100418765, "attempt": 2,
                  "at": _ts(NOW - timedelta(minutes=10))}]
        rows = {x.run: x.owner for x in _audit(_three_reds(), trace=trace)}
        self.assertEqual(rows[50100418765], "backoff")
        self.assertEqual(rows[50053356748], "superseded:50100418765")
        self.assertEqual(rows[50012001015], "superseded:50053356748")

    def test_stale_backoff_or_escalated_is_not_an_owner(self):
        """WHY：退避痕跡停擺（沒人再呼叫 heal／驅動器）或已升級，都不得假裝有人在推。"""
        stale = [{"event": capacity.EVENT_BACKOFF, "run": 50100418765,
                  "at": _ts(NOW - timedelta(minutes=redaudit.BACKOFF_FRESH_MIN + 5))}]
        tip = _audit(_three_reds(), trace=stale)[0]
        self.assertEqual(tip.owner, "")
        self.assertIn("停擺", tip.note)
        esc = stale + [{"event": capacity.EVENT_ESCALATED, "run": 50100418765,
                        "at": _ts(NOW)}]
        self.assertEqual(_audit(_three_reds(), trace=esc)[0].owner, "")

    def test_reroute_dispatch_counts_and_same_sha_dispatch_run_is_in_progress(self):
        """WHY：改道 dispatch 出的新 run 與原紅同 SHA；修前 `later` 只認後代 SHA ⇒ 誤判無主。"""
        runs = _three_reds() + [_run(50200000000, SHA_11, None, NOW - timedelta(minutes=5),
                                     status="in_progress")]
        self.assertEqual(_audit(runs)[0].owner, "in_progress:50200000000")
        trace = [{"event": capacity.EVENT_REROUTE, "run": 50100418765, "at": _ts(NOW)}]
        self.assertEqual(_audit(_three_reds(), trace=trace)[0].owner, "backoff")

    def test_oir_ci_item_counts_only_when_driven(self):
        """WHY：主控「先不掛驅動器」時 CI 項在帳上卻沒人推——undriven 不算有主，且附註原因。"""
        item = {"id": "OI-1", "kind": "auto", "undriven": True, "undriven_reason": "no_drive",
                "check": {"ci": SHA_11, "workflows": [MAC]}}
        tip = _audit(_three_reds(), oir=OirView([item]))[0]
        self.assertEqual(tip.owner, "")
        self.assertIn("無有效驅動器", tip.note)
        item["undriven"] = False
        self.assertEqual(_audit(_three_reds(), oir=OirView([item]))[0].owner, "oir_ci:OI-1")

    def test_work_item_text_and_fix_branch_count(self):
        """WHY：真缺陷已立 work 項或修復分支＝有主；只寫在聊天裡不算。"""
        work = {"id": "OI-2", "kind": "work", "title": f"修 {SHA_11[:12]} 彙總紅",
                "opened": _ts(NOW - timedelta(hours=2)).replace("Z", "+00:00")}
        self.assertEqual(_audit(_three_reds(), oir=OirView([work]))[0].owner, "oir_work:OI-2")
        auto = {"id": "OI-3", "kind": "auto", "title": f"run 50100418765 {SHA_11[:12]}"}
        tip = _audit(_three_reds(), oir=OirView([auto]), branches=["fix/OI-3-mac"])[0]
        self.assertEqual(tip.owner, "fix_branch:fix/OI-3-mac")

    def test_fixed_by_descendant_green(self):
        """WHY：後代綠是結案證據；舊紅結構上不會再綠，只能由它證明已修。"""
        rows = _audit(_three_reds(), fixed={50100418765: SHA_FIX[:12]})
        self.assertEqual(rows[0].owner, f"fixed_by:{SHA_FIX[:12]}")

    def test_unreadable_oir_is_flagged_not_silently_ok(self):
        rows = redaudit.audit(_three_reds(), now=NOW, minutes=30, trace_rows=[], oir=None,
                              branches=[], fixed={}, is_ancestor=_is_anc)
        self.assertIn("oir=unreadable", redaudit.verdict_line(rows, None))

    def test_replay_uncovered_2aee1552_is_caught_during_its_red_window(self):
        """WHY：14 天普查的未覆蓋 SHA 2aee1552（2026-12-06 13:11 推、無任何立案、2.3 小時後才有
        後代綠）——在它紅著的窗內，修前沒有任何判準會叫；新判準 30 分後即判無主。"""
        t0 = datetime(2026, 12, 6, 13, 11, 40, tzinfo=UTC)
        sha = "2aee1552" + "0" * 32
        runs = [_run(47653534690, sha, "failure", t0, t0 + timedelta(minutes=40)),
                _run(47653534685, sha, "failure", t0, t0 + timedelta(minutes=35),
                     wf="windows-compat-ci"),
                _run(47653534722, sha, "success", t0, wf="aisdlc-sdd-ci")]
        rows = redaudit.audit(runs, now=t0 + timedelta(minutes=90), minutes=30, trace_rows=[],
                              oir=OirView(), branches=[], fixed={}, is_ancestor=lambda a, b: False)
        self.assertEqual(sorted(x.run for x in rows if not x.owner), [47653534685, 47653534690])


    def test_stuck_queued_descendant_run_is_not_an_owner(self):
        """WHY（QA P2-1）：後代有任一 `!= completed` 的 run 即算有主；卡 queued 7 天的 run 讓舊紅
        永遠有主。修前紅：owner＝`in_progress:…`；修後超過 IN_PROGRESS_MAX_MIN 判無主。"""
        red = _run(50300000009, SHA_11, "failure", NOW - timedelta(days=8))
        stuck = _run(50300000000, SHA_11, None, NOW - timedelta(days=7), status="queued")
        self.assertEqual(_audit([red, stuck])[0].owner, "")
        live = _run(50300000001, SHA_11, None, NOW - timedelta(minutes=30), status="queued")
        self.assertEqual(_audit([red, live])[0].owner, "in_progress:50300000001")

    def test_old_unclaimed_work_item_is_not_an_owner(self):
        """WHY（QA P2-2）：oir_work 原本只看文字含 SHA；與 oir_ci 同標準＝要有活的負責者（claim 在
        TTL 內）或剛立案尚在寬限內。修前紅：30 天前立案、沒人碰的項仍判 `oir_work`。"""
        def work(opened, claim=None):
            return OirView([{"id": "OI-9", "kind": "work", "title": SHA_11[:12], "claim": claim,
                             "opened": opened.strftime("%Y-%m-%dT%H:%M:%S+00:00")}])
        old = NOW - timedelta(days=30)
        tip = _audit(_three_reds(), oir=work(old))[0]
        self.assertEqual(tip.owner, "")
        self.assertIn("無有效 claim", tip.note)
        fresh = {"by": "sid:x", "ts": (NOW - timedelta(minutes=10)).isoformat()}
        self.assertEqual(_audit(_three_reds(), oir=work(old, fresh))[0].owner, "oir_work:OI-9")
        stale_claim = {"by": "sid:x", "ts": (NOW - timedelta(hours=5)).isoformat()}
        self.assertEqual(_audit(_three_reds(), oir=work(old, stale_claim))[0].owner, "")
        self.assertEqual(_audit(_three_reds(), oir=work(NOW - timedelta(hours=47)))[0].owner,
                         "oir_work:OI-9")

    def test_replay_ratchet_red_3c7a89b9_is_caught_during_its_red_window(self):
        """WHY：14 天普查的棘輪型紅 3c7a89b9（2026-12-06 17:09 推；windows／root-infra／macos 三支
        紅、3.0 小時後才轉綠）——紅著的窗內，修前無任何判準會叫；新判準 30 分後三支皆判無主。"""
        t0 = datetime(2026, 12, 6, 17, 9, 51, tzinfo=UTC)
        sha = "3c7a89b9" + "0" * 32
        runs = [_run(47677421507, sha, "failure", t0, t0 + timedelta(minutes=45),
                     wf="windows-compat-ci"),
                _run(47677421468, sha, "failure", t0, t0 + timedelta(minutes=20),
                     wf="root-infra-ci"),
                _run(47677421451, sha, "failure", t0, t0 + timedelta(minutes=50)),
                _run(47677421514, sha, "success", t0, wf="AutoClaude CI")]
        rows = redaudit.audit(runs, now=t0 + timedelta(minutes=90), minutes=30, trace_rows=[],
                              oir=OirView(), branches=[], fixed={}, is_ancestor=lambda a, b: False)
        self.assertEqual(sorted(x.run for x in rows if not x.owner),
                         [47677421451, 47677421468, 47677421507])
        # 3 小時後後代綠（fixed_by）⇒ 三支轉有主
        fixed = {47677421451: "abc", 47677421468: "abc", 47677421507: "abc"}
        again = redaudit.audit(runs, now=t0 + timedelta(hours=3), minutes=30, trace_rows=[],
                               oir=OirView(), branches=[], fixed=fixed,
                               is_ancestor=lambda a, b: False)
        self.assertFalse([x for x in again if not x.owner])


class AuditWarningTest(unittest.TestCase):
    """P3：稽核盲區（撈滿視窗、殘留預跑分支）只警示不改判決。"""

    def test_full_window_warns_and_short_window_does_not(self):
        nothing = lambda argv: (1, "", "")  # noqa: E731
        self.assertTrue(any("撈滿" in w for w in
                            redaudit.window_warnings(redaudit.RUN_LIMIT, 14, nothing)))
        self.assertEqual(redaudit.window_warnings(redaudit.RUN_LIMIT - 1, 14, nothing), [])

    def test_leftover_preflight_branch_is_warned(self):
        seen = []

        def git(argv):
            seen.append(argv)
            return 0, f"abc\trefs/heads/{redaudit.PREFLIGHT_PREFIX}1234567890ab\n", ""
        warns = redaudit.window_warnings(5, 14, git)
        self.assertTrue(any("殘留" in w and "1234567890ab" in w for w in warns), warns)
        self.assertIn(f"{redaudit.PREFLIGHT_PREFIX}*", seen[0])

    def test_preflight_prefix_matches_the_pushing_side(self):
        from lib.autopilot import cipreflight
        self.assertEqual(redaudit.PREFLIGHT_PREFIX, cipreflight.BRANCH_PREFIX)


class SweepTest(unittest.TestCase):
    """REQ-AP-CI-27：無人窗口自癒一跳（heal-red＋稽核；快取夠新則略過）。"""

    def _gh(self, calls):
        def run(argv):
            calls.append(list(argv))
            if argv[:3] == ["gh", "run", "list"]:
                return 0, "[]", ""
            return 1, "", ""
        return run

    def test_fresh_cache_skips_and_stale_cache_runs_heal_then_audit(self):
        from lib.ciwait import sweep
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": d}):
            out: list[str] = []
            calls: list[list] = []
            root = Path(d)
            rc = sweep.sweep_main(since_days=7, branch="main", run=self._gh(calls),
                                  emit=out.append, now=lambda: NOW.timestamp(), oi_root=root)
            self.assertEqual(rc, 0)
            self.assertTrue(out[-1].startswith("CI_RED_SWEEP="), out)
            self.assertGreaterEqual(sum(c[:3] == ["gh", "run", "list"] for c in calls), 2)
            self.assertTrue((Path(d) / redaudit.CACHE_FILE).is_file())  # 稽核刷新了快取
            # 快取剛寫 ⇒ 之後立刻再跑＝略過、零 gh 呼叫
            calls.clear()
            out.clear()
            sweep.sweep_main(since_days=7, branch="main", run=self._gh(calls), emit=out.append,
                             now=lambda: datetime.now(UTC).timestamp(), oi_root=root)
            self.assertEqual(calls, [])
            self.assertTrue(out[-1].startswith("CI_RED_SWEEP=skipped"), out)


_HOOK_SNIPPET = r"""
import os, sys, time
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, "tools", "lib"))   # 與 check_pending_handoff.py 同序
sys.path.append(os.path.join(root, "tools"))
try:
    from lib.ciwait import redaudit
except Exception:
    redaudit = None
print("IMPORT=" + ("ok" if redaudit else "fail"))
print("REASON=" + (redaudit.gate_reason(time.time()) if redaudit else "").replace("\n", " | "))
"""


class HookProcessTest(unittest.TestCase):
    """P3：Stop hook 是**獨立行程**（只有 `tools/lib` 與 `tools` 兩條路徑）；須確認該行程真的 import
XX（連帶 `endurance_env`），讀得到新鮮快取就推回，讀不到就 fail-open。"""

    def _hook(self, trace_dir: str) -> dict[str, str]:
        import subprocess
        env = {**os.environ, "AUTOSDD_TRACE_DIR": trace_dir, "PYTHONUTF8": "1"}
        p = subprocess.run([sys.executable, "-c", _HOOK_SNIPPET, str(_REPO)], env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=60,
                           check=False, cwd=trace_dir)
        self.assertEqual(p.returncode, 0, p.stderr)
        return dict(ln.split("=", 1) for ln in p.stdout.splitlines() if "=" in ln)

    def test_hook_process_imports_and_reads_cache_then_fails_open(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._hook(d), {"IMPORT": "ok", "REASON": ""})  # 無快取＝放行
            rows = _audit(_three_reds())
            with mock.patch.dict(os.environ, {"AUTOSDD_TRACE_DIR": d}):
                redaudit.write_cache(rows, datetime.now(UTC), "x")
            got = self._hook(d)
            self.assertEqual(got["IMPORT"], "ok")
            self.assertIn("3 支無主紅", got["REASON"])  # 新鮮快取＝真行程讀得到
            (Path(d) / redaudit.CACHE_FILE).write_text("{壞掉", encoding="utf-8")
            self.assertEqual(self._hook(d)["REASON"], "")  # 壞快取＝放行

    def test_applied_hook_wraps_the_import_in_try_except(self):
        """主控套用 diff 後生效：hook 內任何 `redaudit` import 都在 try/except 內（fail-open）。"""
        src = (_REPO / ".claude" / "hooks" / "check_pending_handoff.py").read_text(encoding="utf-8")
        self.assertIn("redaudit", src,  # hook 已隨 ac2582d0 提交：缺＝收尾閘失去無主紅稽核
                      "check_pending_handoff.py 未讀無主紅稽核")
        at = src.index("from lib.ciwait import redaudit")
        self.assertIn("try:", src[max(0, at - 120):at])
        self.assertIn("except Exception", src[at:at + 200])


class AuditCacheGateTest(unittest.TestCase):
    """Stop hook 只讀快取（零子行程）：新鮮且有無主紅才推回。"""

    def test_gate_reason_reads_fresh_cache_only(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"AUTOSDD_TRACE_DIR": d}):
            rows = _audit(_three_reds())
            redaudit.write_cache(rows, NOW, redaudit.verdict_line(rows, OirView()))
            now = NOW.timestamp()
            self.assertIn("3 支無主紅", redaudit.gate_reason(now + 60))
            self.assertEqual(redaudit.gate_reason(now + 61 * 60), "")  # 快取過期不信


class _FakeGh:
    """最小 gh 假後端：jobs（依 attempt）、annotations、job log（兩種讀法）、分支頂端。"""

    def __init__(self, jobs, *, tip="", annotations=(), logs=None, dispatch_rc=0):
        self.jobs, self.tip, self.calls = jobs, tip, []
        self.annotations, self.logs, self.dispatch_rc = set(annotations), logs or {}, dispatch_rc

    def __call__(self, argv):
        self.calls.append(list(argv))
        tail = argv[2] if len(argv) > 2 else ""
        if argv[:2] == ["gh", "api"] and "/attempts/" in tail:
            att = int(tail.split("/attempts/")[1].split("/")[0])
            return 0, json.dumps({"jobs": self.jobs.get(att, [])}), ""
        if argv[:2] == ["gh", "api"] and tail.endswith("/annotations"):
            jid = int(tail.split("/check-runs/")[1].split("/")[0])
            msg = [{"message": ANNOTATION}] if jid in self.annotations else []
            return 0, json.dumps(msg), ""
        if argv[:2] == ["gh", "api"] and "/actions/jobs/" in tail:
            jid = int(tail.split("/actions/jobs/")[1].split("/")[0])
            return 0, self.logs.get(jid, ""), ""
        if argv[:2] == ["gh", "api"] and "/branches/" in tail:
            return (0, json.dumps({"commit": {"sha": self.tip}}), "") if self.tip else (1, "", "")
        if argv[:3] == ["gh", "workflow", "run"]:
            return self.dispatch_rc, "", ""
        return 1, "", "unexpected"


def _cap_job(jid):
    return {"id": jid, "name": f"macOS 分片 {jid}", "conclusion": "cancelled", "steps": [],
            "runner_name": "", "head_branch": "main"}


def _cap_world(attempts=2, tip=SHA_11, **kw):
    jobs = {a: [_cap_job(a * 10 + 1)] for a in range(1, attempts + 1)}
    return _FakeGh(jobs, tip=tip, annotations={a * 10 + 1 for a in jobs}, **kw)


class RerouteTest(unittest.TestCase):
    """REQ-AP-CI-25：連續容量取消的頂端 SHA 改道 Intel 標籤（OI-20261218-001）。"""

    def setUp(self):
        self.rows: list[dict] = []
        self.ledger = capacity.RerunLedger(self.rows.append)
        self.red = _three_reds()[2]

    def _consider(self, gh, **kw):
        return reroute.consider(self.red, MAC, SHA_11, run=gh, ledger=self.ledger,
                                now=lambda: NOW, **kw)

    def test_two_consecutive_capacity_attempts_dispatch_intel_once(self):
        """WHY：11755c0b 兩個 attempt 都拿不到 arm64；修前只會在同一標籤退避排隊。"""
        for ref in ("main", "ci-preflight/87a0213e7109"):  # 改道到 run 自己的分支
            gh, self.ledger = _cap_world(), capacity.RerunLedger(self.rows.append)
            self.red = {**self.red, "headBranch": ref}
            self.assertEqual(self._consider(gh), "reroute-dispatch")
            self.assertIn(["gh", "workflow", "run", "macos-compat-ci.yml", "--ref", ref,
                           "-f", "macos_runner=macos-15-intel"], gh.calls)
            self.assertEqual(self.rows[-1]["event"], capacity.EVENT_REROUTE)
            self.assertEqual(self._consider(gh), "")  # 同 (SHA, workflow) 只改道一次

    def test_no_reroute_when_streak_short_not_tip_or_other_workflow(self):
        """WHY：一次排隊抖動、非頂端舊紅（由後代接手）、非 macOS workflow 都不得改道。"""
        prev_ok = _cap_world()
        prev_ok.jobs[1] = [{**_cap_job(1), "conclusion": "failure", "steps": [{"n": 1}]}]
        self.assertEqual(self._consider(prev_ok), "")
        self.assertEqual(self._consider(_cap_world(tip=SHA_FIX)), "")
        self.assertEqual(reroute.consider(self.red, "root-infra-ci", SHA_11, run=_cap_world(),
                                          ledger=self.ledger, now=lambda: NOW), "")
        self.assertEqual(self.rows, [])

    def test_dry_run_and_dispatch_failure(self):
        self.assertEqual(self._consider(_cap_world(), dry_run=True), "would-reroute")
        self.assertEqual(self._consider(_cap_world(dispatch_rc=1)), "reroute-failed")
        self.assertEqual(self.rows, [])

    def test_backoff_due_asks_reroute_before_plain_rerun(self):
        """WHY：OIR 驅動器每跳的 `once` 走 backoff；到點應先改道，不是同標籤再排。"""
        led = capacity.RerunLedger(lambda r: None)
        led._mem.append({"event": capacity.EVENT_ANNOTATION, "run": 50100418765, "attempt": 1,
                         "sha": SHA_11, "at": _ts(NOW - timedelta(minutes=20))})
        act, _p = backoff.act(self.red, MAC, SHA_11, run=_cap_world(), ledger=led,
                              now=lambda: NOW)
        self.assertEqual(act, "reroute-dispatch")


class RerouteWorkflowLockTest(unittest.TestCase):
    """改道表 ↔ workflow 的雙向鎖：輸入選項、runs-on 讀輸入、週檢不被改道觸發。"""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.text = (_REPO / ".github" / "workflows" / "macos-compat-ci.yml").read_text(
            encoding="utf-8")
        cls.doc = yaml.safe_load(cls.text)

    def test_route_input_offers_label_and_jobs_read_it(self):
        route = reroute.ROUTES[MAC]
        on = self.doc.get("on", self.doc.get(True))
        spec = on["workflow_dispatch"]["inputs"][route.input]
        self.assertEqual(spec["type"], "choice")
        self.assertIn(route.label, spec["options"])
        self.assertEqual(spec["default"], "macos-latest")
        want = f"${{{{inputs.{route.input}||'macos-latest'}}}}"
        for job in ("macos-smoke", "macos-unittests"):
            self.assertEqual(self.doc["jobs"][job]["runs-on"], want, job)

    def test_census_stays_on_ubuntu_and_nightly_skips_reroute(self):
        """WHY：彙總平台鍵取自分片紀錄（§21.13 ⑧）；改道 dispatch 不得連帶跑 60 分週檢與開單。"""
        jobs = self.doc["jobs"]
        self.assertEqual(jobs["macos-unittests-census"]["runs-on"], "ubuntu-latest")
        for job in ("macos-nightly-full", "macos-nightly-alert"):
            self.assertIn("inputs.macos_runner == 'macos-latest'", jobs[job]["if"], job)


class CensusCapacityTest(unittest.TestCase):
    """REQ-AP-CI-24 附帶：普查分類器認得容量取消（修前 cloud-capacity=0、全落 unknown）。"""

    def test_classify_reds_marks_capacity_cancel_as_cloud_capacity(self):
        gh = _cap_world(attempts=1)
        red = _run(50100418765, SHA_11, "cancelled", NOW)
        flows = failures.classify_reds({MAC: red}, gh)
        self.assertEqual(failures.overall_category(flows), "cloud-capacity")
        self.assertEqual(failures.overall_category(failures.collect({MAC: red}, gh)), "unknown")

    def test_census_counts_capacity_category(self):
        runs = [_run(1, SHA_11, "cancelled", NOW)]
        got = census.build(runs, [], categories={SHA_11: "cloud-capacity"})
        self.assertEqual((got.by_category["cloud-capacity"], got.unknown), (1, 0))


class FlakyTest(unittest.TestCase):
    """REQ-AP-CI-26：重跑轉綠＝偶發，首次即立追因項（63cb10b1 agentconsole-ci 為夾具）。"""

    def setUp(self):
        self.rows: list[dict] = []
        self.ledger = capacity.RerunLedger(self.rows.append)
        self.green = _run(50053356317, SHA_63, "success", NOW, wf="agentconsole-ci", att=2)
        backend = {"id": 154305191067, "name": "backend", "conclusion": "failure",
                   "steps": [{"n": 1}], "runner_name": "r"}
        log = (f"2026-12-17T12:34:33.5479502Z {GRADLE_LINE}\n"
               "2026-12-17T12:38:52.4492145Z > Task :test FAILED\n")
        self.gh = _FakeGh({1: [backend]}, logs={154305191067: log})
        self.opened: list[str] = []

    def _opener(self, title, _test):
        self.opened.append(title)
        return f"OI-9{len(self.opened)}"

    def _register(self, titles=None, opener="default"):
        return flaky.register([self.green], run=self.gh, ledger=self.ledger, now=lambda: NOW,
                              say=lambda s: None, open_titles=list(titles or []),
                              opener=self._opener if opener == "default" else opener)

    def test_gradle_failed_line_is_extracted(self):
        """WHY：修前 regex 只認 unittest／pytest，Gradle 失敗名抽不到 ⇒ 偶發帳只能寫 unknown。"""
        names = failure_patterns.extract_failed_tests(f"{GRADLE_LINE}\n> Task :test FAILED\n")
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith("ResearchWatchSourceApiIT.AT_965_5_1_"))

    def test_first_occurrence_opens_work_item_and_is_recorded_once(self):
        """WHY：63cb10b1 重跑轉綠後無人登記、無人追因；首次即開 OIR work 項，同 run 不重判。"""
        got = self._register()
        self.assertEqual(len(got), 1)
        self.assertEqual(len(self.opened), 1)
        self.assertIn("ResearchWatchSourceApiIT.AT_965_5_1_", self.opened[0])
        self.assertEqual(self.rows[-1]["verdict"], "flaky")
        self.ledger._mem.extend(self.rows)
        self.assertEqual(self._register(), [])

    def test_already_tracked_test_is_not_reopened(self):
        name = failure_patterns.extract_failed_tests(GRADLE_LINE)[0]
        got = self._register(titles=[f"CI 偶發追因：{name}"])
        self.assertEqual((len(got), self.opened), (1, []))

    def test_open_failure_or_unreadable_oir_retries_next_round(self):
        """WHY：立案沒成立卻落痕跡 ⇒ 永遠不再試＝偶發又靜默消失。"""
        self._register(opener=lambda t, n: None)
        self.assertEqual(self.rows, [])
        self._register(opener=None)
        self.assertEqual(self.rows, [])

    def test_capacity_or_cancel_only_first_attempt_is_not_flaky(self):
        """WHY：容量取消翻綠是 GitHub 沒機器，不是測試偶發；人手取消也不是。"""
        cap = _cap_world(attempts=1)
        green = _run(50100418765, SHA_11, "success", NOW, att=2)
        self.assertEqual(flaky.judge(green, cap)[0], "capacity")
        cancel = _FakeGh({1: [{"id": 5, "conclusion": "cancelled", "steps": [{"n": 1}],
                               "runner_name": "r"}]})
        self.assertEqual(flaky.judge(green, cancel)[0], "clean")


class HealVerdictTest(unittest.TestCase):
    def test_verdict_carries_flaky_and_reroute_counts(self):
        """WHY：`CI_HEAL_VERDICT` 須可機讀偶發數與改道數（TCS AC-CI-25／26）。"""
        row = heal.HealRow(1, 2, MAC, SHA_11, "cloud-capacity", "reroute-dispatch")
        line = heal.verdict_line([row], dry_run=False, flaky_n=2)
        self.assertTrue(line.endswith("reroute=1 flaky=2"), line)
        self.assertIn("改道", row.line())


class OirviewMirrorLockTest(unittest.TestCase):
    def test_mirrored_constants_match_openitems_and_cli_load_works(self):
        """WHY：oirview 不得 import lib.openitems（套件邊界），常數為鏡像；漂移即紅。"""
        from lib.ciwait import oirview
        from lib.openitems import fold, ledger
        self.assertEqual(oirview._TERMINAL, tuple(fold.TERMINAL))
        self.assertEqual(oirview.CLAIM_TTL_MIN, ledger.CLAIM_TTL_MIN)
        with tempfile.TemporaryDirectory() as d:
            view = oirview.load_oir(Path(d), datetime.now(UTC))
        self.assertTrue(view is None or isinstance(view, OirView))


if __name__ == "__main__":
    unittest.main()
