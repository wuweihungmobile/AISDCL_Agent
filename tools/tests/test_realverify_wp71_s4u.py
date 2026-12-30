"""RV-WP71（E2E-WP-71）載具自測：假排程器、假 claude、密閉真行程；不碰真排程器與真 claude。
WHY：案例全價值在「S4U 真的讀得到、讀不到時具名」。這裡鎖住會讓它變成假綠的幾處：S4U 登記不得退回
Interactive、補不到 FA 不得留下撤不掉的工作、快取時間不晚於觸發＝讀到互動身分的快取（假陽性）、
權杖恢復備案不得叫到真 claude。真行程鏈（job＋驅動器）以無憑證變體在本機密閉跑一次。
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

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib.realverify import fakeclaude, leases, sched, sched_s4u  # noqa: E402
from lib.realverify.cases import CaseContext, CaseFail  # noqa: E402
from lib.realverify.cases import wp_s4u as m  # noqa: E402
from lib.realverify.driver import EnvMissing  # noqa: E402
from probe import realverify_s4u_pace_job as job  # noqa: E402


def pace_text(acct="abcdef123456", measured="2026-12-06T10:00:00+08:00", extra="", s=7, w=40):
    return (f"QUOTA_VERDICT=CONTINUE acct={acct} win=a wk=b cap=2 measured_at={measured} "
            f"expires_at=x vid=1 mdl=m{extra}\n現在可派 2 個 agent\n"
            f"  kind=session {s}% 剩 9 分鐘 band=free；kind=weekly_all {w}% 剩 9 分鐘 band=free\n")


def unmeasured(why):
    return pace_text(acct="none", measured="none", extra=f" deg=unmeasured why={why}")


READ_OK = {"ok": True, "reason": ""}


class PureJudgeTest(unittest.TestCase):
    def test_positive_passes_and_each_defect_is_named(self):
        bad, worst = m.judge_positive(pace_text(), pace_text(s=8), READ_OK)
        self.assertEqual((bad, worst), ([], 1.0))
        cases = {
            "deg": (pace_text(extra=" deg=unmeasured why=x"), pace_text(), READ_OK),
            "acct": (pace_text(acct="none"), pace_text(), READ_OK),
            "mismatch": (pace_text(acct="other"), pace_text(), READ_OK),
            "dispatch": (pace_text().replace("現在可派", "x"), pace_text(), READ_OK),
            "axes": (pace_text().replace("kind=weekly_all", "kind=zzz"), pace_text(), READ_OK),
            "pct": (pace_text(s=11), pace_text(), READ_OK),
            "read": (pace_text(), pace_text(), {"ok": False}),
        }
        for name, args in cases.items():
            self.assertTrue(m.judge_positive(*args)[0], name)
        self.assertEqual(m.judge_positive("no verdict", pace_text(), READ_OK)[0],
                         ["S4U 輸出沒有 QUOTA_VERDICT= 行"])

    def test_cache_must_be_measured_after_the_trigger(self):
        trig = datetime(2026, 12, 6, 10, 0, 0).astimezone()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "autosdd_quota.json"
            self.assertIn("沒有可讀", m.cache_fresh_problem(f, trig))
            for delta, ok in ((-5, False), (-1, False), (0, True), (3, True)):
                at = (trig + timedelta(seconds=delta)).isoformat(timespec="seconds")
                f.write_text(json.dumps({"measured_at": at}), encoding="utf-8")
                self.assertEqual(m.cache_fresh_problem(f, trig) == "", ok, delta)

    def test_fire_waits_out_the_refresh_ttl_after_the_baseline(self):
        # 證據 RV-WP71_20261216T210140：基準 21:00:28 量、pos 21:01:32 再量 ⇒ 429
        from lib.quota_gate import QUOTA_CACHE_TTL_SECONDS as ttl  # noqa: PLC0415
        now = datetime(2026, 12, 16, 21, 0, 31).astimezone()
        base = datetime(2026, 12, 16, 21, 0, 28).astimezone()
        fire = m.fire_time(now, base.isoformat(timespec="seconds"))
        self.assertGreaterEqual((fire - base).total_seconds(), ttl + m.RATE_GAP_SLACK_S)
        old = (base - timedelta(hours=1)).isoformat()
        lead = now + timedelta(seconds=m.LEAD_SECONDS)
        self.assertEqual(m.fire_time(now, old), lead)
        self.assertEqual(m.fire_time(now, "none"), lead)

    def test_failure_needs_named_detail_everywhere_and_exactly_one_trace(self):
        trace = [json.dumps({"source": "no-credentials"})]
        traces = {"pace": trace, "read_pace": trace}
        att = {"attempts": [{"result": "deferred", "reason": "quota", "detail": "no-credentials"}]}
        args = ("no-credentials", unmeasured("no-credentials"),
                {"ok": False, "reason": "no-credentials"}, att, traces)
        self.assertEqual(m.judge_failure(*args), [])
        wrong = {"attempts": [{"result": "deferred", "reason": "quota", "detail": ""}]}
        self.assertTrue(m.judge_failure(*(args[:3] + (wrong, traces))))
        self.assertTrue(m.judge_failure(*(args[:4] + ({"pace": trace * 2, "read_pace": trace},))))
        self.assertTrue(m.judge_failure(*(args[:4] + ({"pace": [], "read_pace": trace},))))
        self.assertTrue(m.judge_failure("no-credentials", pace_text(), *args[2:]))

    def test_expired_copy_changes_only_expires_at(self):
        creds = {"claudeAiOauth": {"accessToken": "t", "expiresAt": 1, "x": [1]}, "other": 2}
        now = datetime(2026, 12, 6, 10, 0, 0).astimezone()
        out = m.expired_copy(creds, now)
        self.assertLess(out["claudeAiOauth"]["expiresAt"], now.timestamp() * 1000)
        out["claudeAiOauth"]["expiresAt"] = 1
        self.assertEqual(out, creds)

    def test_a_valid_real_token_is_required_else_env_missing(self):
        now = datetime.now().astimezone()
        with tempfile.TemporaryDirectory() as d:
            creds = {"claudeAiOauth": {"expiresAt": int(now.timestamp() * 1000) + 60000}}
            (Path(d) / ".credentials.json").write_text(json.dumps(creds), encoding="utf-8")
            with mock.patch.object(m.platform_utils, "claude_home", return_value=Path(d)):
                with self.assertRaises(EnvMissing):
                    m.real_credentials(now)
                (Path(d) / ".credentials.json").unlink()
                with self.assertRaises(EnvMissing):
                    m.real_credentials(now)


class JobEnvTest(unittest.TestCase):
    def test_env_points_caches_and_puts_fake_claude_first(self):
        spec = {"cache": "C", "tmp": "T", "rp_cache": "RC", "rp_tmp": "RT", "trace": "X",
                "cfg": "G", "fakebin": "FB"}
        base = {"PATH": "P", "AUTOSDD_QUOTA_TOKEN_REFRESH": "1"}
        e = job.job_env(spec, base)
        self.assertEqual((e["AUTOSDD_QUOTA_CACHE_DIR"], e["TEMP"], e["TMP"]), ("C", "T", "T"))
        self.assertEqual((e["CLAUDE_CONFIG_DIR"], e["AUTOSDD_TRACE_DIR"]), ("G", "X"))
        self.assertEqual(e["PATH"], "FB" + os.pathsep + "P")
        self.assertNotIn("AUTOSDD_QUOTA_TOKEN_REFRESH", e)
        rp = job.job_env(spec, base, rp=True)
        self.assertEqual((rp["AUTOSDD_QUOTA_CACHE_DIR"], rp["TMPDIR"]), ("RC", "RT"))
        self.assertNotIn("CLAUDE_CONFIG_DIR", job.job_env({**spec, "cfg": None}, base))


class S4URegistrationTest(unittest.TestCase):
    ARGS = ("AutoSDD_RealVerify_x", "2026-12-06T10:00:00", "a b", )

    def reg(self, ps_ret, rb, **kw):
        with mock.patch.object(sched, "_ps", return_value=ps_ret) as ps, \
                mock.patch.object(sched, "read_back", return_value=rb), \
                mock.patch.object(sched, "remove") as rm:
            try:
                out = sched_s4u.register_once(*self.ARGS, working_dir="W", **kw)
            finally:
                self.script, self.removed = ps.call_args.args[0], rm.called
        return out

    def test_script_is_s4u_with_workdir_expiry_and_owner_fa(self):
        s = sched_s4u.register_script("n", "2026-12-06T10:00", "a", "W", "2026-12-06T10:30", "py")
        for needle in ("-LogonType S4U", "-WorkingDirectory 'W'", "EndBoundary", "PT0S",
                       "OWNER-ACL=", "S4U-DENIED=", "-RunLevel Limited"):
            self.assertIn(needle, s)
        self.assertNotIn("Interactive", s)

    def test_happy_path_returns_the_readback(self):
        rb = {"next_run_time": "t", "logon_type": "S4U"}
        self.assertEqual(self.reg((0, "OWNER-ACL=granted"), rb), rb)
        self.assertEqual(self.reg((0, "OWNER-ACL=already"), rb), rb)

    def test_denied_is_env_missing_not_a_fallback(self):
        with self.assertRaises(sched_s4u.S4UUnavailable) as cm:
            self.reg((3, "S4U-DENIED=存取被拒"), None)
        self.assertIsInstance(cm.exception, EnvMissing)

    def test_owner_acl_failure_is_loud_and_revocation_stays_in_leases(self):
        with self.assertRaises(RuntimeError):
            self.reg((0, "OWNER-ACL=failed: x"), {"next_run_time": "t", "logon_type": "S4U"})
        self.assertFalse(self.removed, "撤排程只准住 leases.py")
        with self.assertRaises(RuntimeError):
            self.reg((0, ""), {"next_run_time": "t", "logon_type": "S4U"})

    def test_non_s4u_readback_or_missing_next_run_time_is_refused(self):
        with self.assertRaises(sched_s4u.S4UUnavailable):
            self.reg((0, "OWNER-ACL=granted"), {"next_run_time": "t", "logon_type": "Interactive"})
        with self.assertRaises(RuntimeError):
            self.reg((0, "OWNER-ACL=granted"), {"next_run_time": "", "logon_type": "S4U"})

    def test_leases_route_s4u_only_when_asked_and_write_intent_first(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(leases, "LEASE_DIR", Path(d)), \
                mock.patch.object(sched_s4u, "register_once", return_value={"x": 1}) as s4, \
                mock.patch.object(sched, "register_once", return_value={"y": 1}) as plain:
            self.assertEqual(leases.register_once("AutoSDD_RealVerify_a", "2026-12-06T10:00:00",
                "q",
                                                  s4u_workdir="W"), {"x": 1})
            self.assertEqual(s4.call_args.kwargs["working_dir"], "W")
            got = leases.register_once("AutoSDD_RealVerify_b", "2026-12-06T10:00:00", "q")
            self.assertEqual((got, plain.call_count), ({"y": 1}, 1))
            text = "".join(p.read_text("utf-8") for p in Path(d).glob("*.jsonl"))
            rows = [json.loads(x) for x in text.splitlines()]
            states = [r["state"] for r in rows if r["ident"].endswith("_a")]
            self.assertEqual(states, ["intent", "made"])


def _fake_claude_dir(root: Path) -> Path:
    d = root / "fakebin"
    d.mkdir()
    if os.name == "nt":
        (d / "claude.cmd").write_text("@exit /b 1\r\n", encoding="utf-8")
    else:
        (d / "claude").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (d / "claude").chmod(0o755)
    return d


class RealJobChainTest(unittest.TestCase):
    """真行程：無憑證變體（不需網路）跑完整條鏈——`--pace` 子行程、`read_pace`、真 `run_driver`。"""

    def run_job(self, with_fake: bool):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        cfg = root / "cfg"
        (cfg / ".credentials.json").mkdir(parents=True)
        fake = _fake_claude_dir(root) if with_fake else root
        spec = {"out": str(root / "out"), "cache": str(root / "cp"), "tmp": str(root / "tp"),
                "rp_cache": str(root / "cr"), "rp_tmp": str(root / "tr"), "trace": str(root / "tc"),
                "py": sys.executable, "fakebin": str(fake), "cfg": str(cfg),
                "oi_root": str(root / "oi")}
        path = root / "spec.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        pr = subprocess.run([sys.executable, str(Path(job.__file__)), str(path)], env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=240,
                            stdin=subprocess.DEVNULL, check=False)
        return root, spec, pr

    def test_unreadable_credentials_chain_is_named_end_to_end(self):
        root, spec, pr = self.run_job(True)
        out = Path(spec["out"])
        self.assertEqual((out / job.DONE).read_text("utf-8"), "ok", pr.stderr[-500:] + str(
            (out / job.ERROR).read_text("utf-8") if (out / job.ERROR).exists() else ""))
        detail = "no-credentials-darwin" if sys.platform == "darwin" else "no-credentials"
        traces = {"pace": m._lines(Path(spec["tmp"]) / "autosdd_quota_degraded.jsonl"),
                  "read_pace": m._lines(Path(spec["rp_tmp"]) / "autosdd_quota_degraded.jsonl")}
        bad = m.judge_failure(
            detail, m._text(out / "pace.txt"), m._read_json(out / "read_pace.json"),
            m._read_json(out / "oi_attempt.json"), traces)
        self.assertEqual(bad, [])
        self.assertFalse(Path(spec["cache"]).joinpath("autosdd_quota.json").exists())

    def test_job_refuses_to_run_when_claude_on_path_is_not_the_fake(self):
        _root, spec, _pr = self.run_job(False)
        out = Path(spec["out"])
        self.assertEqual((out / job.DONE).read_text("utf-8"), "error")
        self.assertIn("fakebin", (out / job.ERROR).read_text("utf-8"))
        self.assertFalse((out / "read_pace.json").exists())


class CaseFlowTest(unittest.TestCase):
    """案例本體對假排程器：三變體的 job 輸出由假 `sched_register` 當場寫成，驗判決與 ENV 分流。"""

    def setUp(self):
        td = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for p in (mock.patch.object(leases, "LEASE_DIR", td),
                  mock.patch.object(fakeclaude, "build", return_value=td / "c.exe"),
                  mock.patch.object(fakeclaude, "configure"),
                  mock.patch.object(fakeclaude, "calls", return_value=[{}]),
                  mock.patch.object(m, "_on_windows", return_value=True),
                  mock.patch.object(m, "real_credentials", return_value={"claudeAiOauth": {}}),
                  mock.patch.object(m, "run_inter", side_effect=self.fake_inter)):
            p.start()
            self.addCleanup(p.stop)
        self.pos_text, self.inter_text, self.skew = pace_text(), pace_text(), 3

    def fake_inter(self, _py, spec_path):
        self.write(json.loads(Path(spec_path).read_text("utf-8")), self.inter_text)
        return 0

    @staticmethod
    def write(spec, text, detail=None):
        out = Path(spec["out"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "pace.txt").write_text(text, encoding="utf-8")
        (out / job.DONE).write_text("ok", encoding="utf-8")
        ok = detail is None
        (out / "read_pace.json").write_text(json.dumps({"ok": ok, "reason": detail or ""}), "utf-8")
        if detail:
            att = [{"result": "deferred", "reason": "quota", "detail": detail}]
            (out / "oi_attempt.json").write_text(json.dumps({"attempts": att}), encoding="utf-8")
            row = json.dumps({"source": detail})
            for key in ("tmp", "rp_tmp"):
                Path(spec[key]).mkdir(parents=True, exist_ok=True)
                trace = Path(spec[key]) / "autosdd_quota_degraded.jsonl"
                trace.write_text(row + "\n", encoding="utf-8")

    def fake_register(self, name, run_at, arguments, *, s4u_workdir=None):
        spec_path = Path(arguments.rsplit('"', 2)[1])
        spec = json.loads(spec_path.read_text("utf-8"))
        trigger = datetime.fromisoformat(run_at).astimezone()
        variant = spec_path.parent.name
        if variant == "pos":
            self.write(spec, self.pos_text)
            Path(spec["cache"]).mkdir(parents=True, exist_ok=True)
            at = (trigger + timedelta(seconds=self.skew)).isoformat(timespec="seconds")
            (Path(spec["cache"]) / "autosdd_quota.json").write_text(
                json.dumps({"measured_at": at}), encoding="utf-8")
        else:
            why = "no-credentials" if variant == "unreadable" else "token-expired"
            self.write(spec, unmeasured(why), why)
        return {"next_run_time": trigger.isoformat(), "logon_type": "S4U"}

    def run_case(self):
        ctx = CaseContext("RV-WP71")
        self.addCleanup(ctx.close)
        with mock.patch.object(CaseContext, "sched_register", autospec=True,
                               side_effect=lambda _s, *a, **k: self.fake_register(*a, **k)):
            m.rv_wp71(ctx)
        return ctx

    def test_all_variants_good_passes_with_every_declared_assert(self):
        ctx = self.run_case()
        have = {e.split("=", 1)[0] for e in ctx.evidences}
        self.assertTrue(set(m.ASSERTS) <= have, set(m.ASSERTS) - have)

    def test_cache_not_after_trigger_is_a_false_positive_and_fails(self):
        self.skew = -3
        with self.assertRaises(CaseFail) as cm:
            self.run_case()
        self.assertIn("早於觸發時刻", str(cm.exception))

    def test_pct_mismatch_with_the_interactive_baseline_fails(self):
        self.pos_text = pace_text(s=20)
        with self.assertRaises(CaseFail):
            self.run_case()

    def test_unmeasurable_real_environment_is_env_missing_not_fail(self):
        self.inter_text = unmeasured("token-expired")
        with self.assertRaises(EnvMissing):
            self.run_case()

    def test_job_error_is_one_line_named_and_whole_tree_is_kept_without_credentials(self):
        tb = ('Traceback (most recent call last):\n  File "/x/ledger.py", line 322, in append\n'
              "    new = [dict(e) for e in make(events)]\n"
              '  File "/x/drive.py", line 150, in make\n'
              "TypeError: register() got an unexpected keyword argument 'expire_at'\n")
        orig = self.fake_register

        def broken(name, run_at, arguments, *, s4u_workdir=None):
            rb = orig(name, run_at, arguments, s4u_workdir=s4u_workdir)
            spec = json.loads(Path(arguments.rsplit('"', 2)[1]).read_text("utf-8"))
            if "unreadable" in name:
                (Path(spec["out"]) / job.ERROR).write_text(tb, encoding="utf-8")
                (Path(spec["out"]) / job.DONE).write_text("error", encoding="utf-8")
            return rb

        self.fake_register = broken
        kept = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ctx = CaseContext("RV-WP71")
        self.addCleanup(ctx.close)
        with mock.patch.object(CaseContext, "sched_register", autospec=True,
                               side_effect=lambda _s, *a, **k: broken(*a, **k)), \
                mock.patch.object(m.sched, "read_back", return_value={"state": "Ready"}):
            with self.assertRaises(CaseFail) as cm:
                m.rv_wp71(ctx)
            first = str(cm.exception).splitlines()[0]
            self.assertIn("unreadable job error：TypeError: register() got", first)
            self.assertIn("drive.py:150 in make", first)
            self.assertIn("排程器回讀=", first)
            self.assertEqual(len(str(cm.exception).splitlines()), 1)
            self.assertTrue(ctx.keep_failure_evidence(base=kept, stamp="t"))
        got = kept / "RV-WP71_t" / "s4u"
        self.assertTrue((got / "unreadable" / "out" / job.ERROR).is_file())
        self.assertTrue((got / "pos" / "out" / "pace.txt").is_file())
        self.assertFalse(list(got.rglob(".credentials.json")), "含 token 的憑證副本不得外帶")


class FailureEvidenceHelpersTest(unittest.TestCase):
    def test_error_summary_keeps_exception_line_and_innermost_frame_on_one_line(self):
        tb = ('Traceback (most recent call last):\n  File "/a/b.py", line 3, in f\n    x()\n'
              '  File "/a/c.py", line 9, in g\n    y()\nKeyError: \'k\'\n')
        self.assertEqual(m.error_summary(tb), "KeyError: 'k' @ c.py:9 in g")
        self.assertIn("空", m.error_summary(""))
        self.assertLessEqual(len(m.error_summary("E: " + "x" * 5000)), 320)

    def test_fake_oi_backend_register_signature_matches_the_real_backends(self):
        import inspect  # noqa: PLC0415

        from lib.openitems import schedcache  # noqa: PLC0415

        mine = inspect.signature(job._FakeBackend.register).parameters
        for real in (schedcache.WindowsBackend.register, schedcache.LaunchdBackend.register):
            missing = set(inspect.signature(real).parameters) - set(mine)
            self.assertEqual(missing, set(), "假後端缺真後端參數：drive_item 會帶 expire_at")
        job._FakeBackend().register("t", datetime.now(), [], "c", expire_at=datetime.now())


if __name__ == "__main__":
    unittest.main()
