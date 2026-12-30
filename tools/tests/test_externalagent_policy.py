"""外部模型代理判斷面：設定／金鑰／額度／挑模型／放行／覆驗／分級／合入閘（PRD §4.8；TCS §12）。

不需 docker 與網路：`deps.run` 只假掉 docker，git 走真的臨時 repo；端點由假 `http` 回應。
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from _bounded_wait import join_bounded

_LIB = str(Path(__file__).resolve().parents[1] / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)
_TOOLS = str(Path(_LIB).parent)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import quota_policy_env  # noqa: E402
from externalagent import budget, checks, cli, exam, ledger, providers  # noqa: E402
from externalagent.records import Deps, Record, Refused, Usage, load, save, write_json  # noqa: E402

from lib.realverify.cases import external_agent_policy as rv_policy  # noqa: E402

NOW = 1_800_000_000.0
KEY = "sk-cp-" + "a" * 24
M31, M3, M4 = "MiniMax-M3.1-Flash", "MiniMax-M3", "MiniMax-M4"


def quota_body(used: str = "29%", status: int = 1, code: int = 0, weekly: int = 3) -> str:
    row = {"model_name": "general", "current_interval_status": status,
           "current_interval_total_percent": "100%", "current_interval_used_percent": used,
           "end_time": int((NOW + 3600) * 1000), "current_weekly_status": weekly,
           "current_weekly_total_percent": "100%", "current_weekly_used_percent": "10%",
           "weekly_end_time": int((NOW + 86400) * 1000)}
    return json.dumps({"model_remains": [{"model_name": "video"}, row],
                       "base_resp": {"status_code": code}})


class Net:
    """假端點：`chat` 是打得通的型號；`calls` 記下每一次請求。"""

    def __init__(self, used: str = "29%", chat: tuple[str, ...] = (M31,),
                 listed: tuple[str, ...] = (M4, M31, M3)):
        self.quota, self.chat, self.listed, self.calls = quota_body(used), chat, listed, []

    def __call__(self, url: str, headers: dict, body: bytes | None) -> tuple[int, str]:
        self.calls.append((url, json.loads(body)["model"] if body else ""))
        if body:
            return (200, "{}") if json.loads(body)["model"] in self.chat else (529, "busy")
        if url.endswith("/models"):
            return 200, json.dumps({"data": [{"id": m} for m in self.listed]})
        return 200, self.quota


def fake_run(docker_rc: int = 0):
    def run(argv, **kwargs):
        if argv[0] == "docker":
            return subprocess.CompletedProcess(argv, docker_rc, b"27.0", b"")
        return subprocess.run(argv, **kwargs)
    return run


def make_deps(tmp: Path, **kw) -> Deps:
    kw.setdefault("env", {"MINIMAX_API_KEY": KEY})
    kw.setdefault("http", Net())
    kw.setdefault("run", fake_run())
    kw.setdefault("now", lambda: NOW)
    kw.setdefault("sleep", lambda _s: None)
    kw.setdefault("emit", lambda _l: None)
    (tmp / "repo").mkdir(exist_ok=True)
    return Deps(home=tmp / "home", repo=tmp / "repo", alive=lambda pid, token: token == "live",
                token=lambda pid: "live", registry=lambda: [], **kw)


def record(run_id: str, **kw) -> Record:
    base = dict(id=run_id, created_at=NOW - 100, provider="minimax", model=M31, task_type="code",
                size="S", brief_path="b.md", base="0" * 40, repo=".", session_id="s",
                state="done", verdict="pass", accept="pass")
    base.update(kw)
    return Record(**base)


def reviewed(run_id: str, at: float, ok: bool = True, p1: int = 0, **kw) -> Record:
    review = {"verdict": "pass" if ok else "fail", "by": "claude", "p1": p1, "p2": 0, "at": at}
    return record(run_id, review=review, **kw)


def mark_exam(deps: Deps, model: str = M31, at: float = NOW - 50) -> None:
    write_json(deps.home / "exams" / f"minimax__{model}.json", {"passed": True, "at": at})


class Case(unittest.TestCase):
    def setUp(self) -> None:
        box = tempfile.TemporaryDirectory(prefix="ea_policy_", ignore_cleanup_errors=True)
        self.addCleanup(box.cleanup)
        self.tmp = Path(box.name)
        # 出廠的窗容量與單件上限會隨實測校準；判準與佇列測試一律用固定值，不跟著動
        cfg = providers.load_config()
        real = cfg.providers["minimax"]
        models = {k: replace(m, window_units=464000) for k, m in real.models.items()}
        fixed = {"S": (60000, 150000), "M": (150000, 350000), "L": (350000, 700000)}
        sizes = {k: replace(cfg.sizes[k], est=e, cap=c) for k, (e, c) in fixed.items()}
        self.cfg = replace(cfg, sizes=sizes, providers={
            **cfg.providers, "minimax": replace(real, models=models)})
        self.prov = self.cfg.providers["minimax"]

    def refused(self, reason: str, func, *args) -> None:
        with self.assertRaises(Refused) as caught:
            func(*args)
        self.assertEqual(caught.exception.reason, reason)

    def toml(self, old: str = "", new: str = "", extra: str = "") -> Path:
        text = providers.DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path = self.tmp / "p.toml"
        path.write_text(text.replace(old, new, 1) + extra, encoding="utf-8")
        return path


class ConfigTest(Case):
    def test_http_or_foreign_host_rejected(self):
        real = 'base_url = "https://api.minimax.io/anthropic"'
        for bad in ("http://api.minimax.io/anthropic", "https://evil.example/anthropic",
                    "https://api.minimax.io.evil.example/a"):
            with self.subTest(bad=bad):
                self.refused("bad_config", providers.load_config,
                             self.toml(real, f'base_url = "{bad}"'))

    def test_auto_listing_unknown_model_is_bad_config(self):
        self.refused("bad_config", providers.load_config,
                     self.toml(f'auto = ["{M31}", "{M3}"]', 'auto = ["MiniMax-M9"]'))

    def test_shipped_window_leaves_room_for_many_small_items(self):
        """容量估太小，佇列會以為放不下而空等（起始值低估過 7～28 倍）。"""
        shipped = providers.load_config()
        for model in shipped.providers["minimax"].auto:
            window = shipped.providers["minimax"].models[model].window_units
            self.assertLess(shipped.sizes["S"].est * 100 / window, 3, model)

    def test_shipped_caps_let_a_normal_item_finish(self):
        """上限只用來擋空轉：太低會把正常的件切在一半（寫測試的小件實際用過 12 萬 units，
        舊上限 15 萬只剩兩成餘裕）；太高則一件就能吃掉半個窗。"""
        shipped = providers.load_config()
        self.assertGreaterEqual(shipped.sizes["S"].cap, 2 * 120000)
        for model in shipped.providers["minimax"].auto:
            window = shipped.providers["minimax"].models[model].window_units
            self.assertLess(shipped.sizes["L"].cap * 100 / window, 50, model)

    def test_extra_provider_from_toml_only(self):
        extra = ('\n[providers.other]\nhost = "api.other.test"\n'
                 'base_url = "https://api.other.test/anthropic"\nkey_env = "OTHER_KEY"\n'
                 'quota = "minimax_token_plan"\nquota_url = "https://api.other.test/q"\n'
                 'auto = ["o-1"]\neffort = "high"\ncompact_window = 100000\n'
                 '[providers.other.models."o-1"]\ncli_suffix = ""\nwindow_units = 500000\n')
        cfg = providers.load_config(self.toml(extra=extra))
        deps = make_deps(self.tmp, env={"OTHER_KEY": "k"}, http=Net(chat=("o-1",), listed=()))
        write_json(deps.home / "exams" / "other__o-1.json", {"passed": True, "at": NOW})
        got = budget.decide(deps, cfg, providers.settings(deps), "S", "code",
                            override="other:auto")
        self.assertEqual((got.verdict, got.provider, got.model), ("ok", "other", "o-1"))

    def test_settings_defaults_and_bad_values(self):
        names = {s.name for s in quota_policy_env.ENV_SPEC}
        self.assertLessEqual(set(providers._SETTING_KEYS), names)
        deps = make_deps(self.tmp, env={"AUTOSDD_EXTERNAL_MAX_PARALLEL": "9",
                                        "AUTOSDD_EXTERNAL_RESERVE_PCT": "12"})
        (deps.repo / "env.shared").write_text("AUTOSDD_EXTERNAL_REVIEW_BATCH=3\n",
                                              encoding="utf-8")
        st = providers.settings(deps)
        self.assertEqual((st.route, st.max_parallel, st.reserve_pct, st.review_batch),
                         (("minimax:auto", "claude:sonnet"), 1, 12.0, 3))


class KeyQuotaModelTest(Case):
    def test_key_read_from_env_then_dotenv(self):
        deps = make_deps(self.tmp, env={})
        self.refused("key_missing", providers.read_key, deps, self.prov)
        (deps.repo / "AutoClaude").mkdir()
        (deps.repo / "AutoClaude" / ".env").write_text(f"MINIMAX_API_KEY={KEY}  # 訂閱\n",
                                                       encoding="utf-8")
        self.assertEqual(providers.read_key(deps, self.prov), KEY)
        deps.env = {"MINIMAX_API_KEY": "sk-cp-fromenv"}
        self.assertEqual(providers.read_key(deps, self.prov), "sk-cp-fromenv")

    def test_sk_api_prefix_refused(self):
        deps = make_deps(self.tmp, env={"MINIMAX_API_KEY": "sk-api-payg"})
        self.refused("key_prefix", providers.read_key, deps, self.prov)

    def test_quota_parsed(self):
        deps = make_deps(self.tmp)
        got = providers.read_plan_left(deps, self.prov, KEY)
        self.assertEqual((got.left_5h, got.reset_5h, got.left_week, got.reset_week),
                         (71.0, NOW + 3600, 100.0, 0.0))
        deps.http = lambda *a: (200, quota_body(status=2, weekly=1))
        got = providers.read_plan_left(deps, self.prov, KEY)
        self.assertEqual((got.left_5h, got.left_week, got.reset_week), (0.0, 90.0, NOW + 86400))

    def test_unreadable_quota_no_dispatch(self):
        deps = make_deps(self.tmp)
        mark_exam(deps)
        for reply in ((0, "timeout"), (500, "{}"), (200, quota_body(code=2013)),
                      (200, quota_body(status=7)), (200, '{"base_resp":{"status_code":0}}')):
            with self.subTest(reply=reply[1][:30]):
                deps.http = lambda *a, _r=reply: _r
                self.assertIsNone(providers.read_plan_left(deps, self.prov, KEY))
                got = budget.decide(deps, self.cfg, providers.settings(deps), "S", "code")
                self.assertEqual((got.verdict, got.reason, got.provider),
                                 ("use_claude", "quota_unreadable", ""))
        deps.http = lambda *a: (200, quota_body(code=1004))
        self.refused("key_invalid", providers.read_plan_left, deps, self.prov, KEY)

    def test_auto_first_reachable_in_order(self):
        deps = make_deps(self.tmp, http=Net(chat=(M3,), listed=(M3, M31, M4, "MiniMax-M9")))
        model, lines = providers.pick_model(deps, self.prov, KEY, "auto")
        self.assertEqual(model, M3)
        self.assertEqual([m for _, m in deps.http.calls if m], [M31, M3])
        self.assertIn("MiniMax-M9", "".join(lines))
        deps.http.calls.clear()
        self.assertEqual(providers.pick_model(deps, self.prov, KEY, "auto")[0], M3)
        self.assertEqual(deps.http.calls, [], "6 小時內用快取")

    def test_auto_never_picks_m4_even_if_all_fail(self):
        deps = make_deps(self.tmp, http=Net(chat=(M4, "DeepSeek-Flash", "MiniMax-M2.7")))
        self.refused("no_model", providers.pick_model, deps, self.prov, KEY, "auto")
        self.assertEqual(providers.pick_model(deps, self.prov, KEY, M4)[0], M4)
        self.refused("no_model", providers.pick_model, deps, self.prov, KEY, "MiniMax-M9")

    def test_container_env_has_no_secret_and_no_host_values(self):
        env = providers.container_env(self.prov, M31)
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], providers.WORKER_TOKEN, "真金鑰只給中繼")
        self.assertEqual(env["ANTHROPIC_DEFAULT_HAIKU_MODEL"], M31 + "[1m]")
        self.assertEqual(env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"], "1")
        self.assertEqual(env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"], "180000")


class DecideTest(Case):
    def decide(self, deps: Deps, size: str = "S", **kw):
        return budget.decide(deps, self.cfg, providers.settings(deps), size, "code", **kw)

    def test_admits_when_fits(self):
        deps = make_deps(self.tmp)
        mark_exam(deps)
        got = self.decide(deps)
        self.assertEqual((got.verdict, got.provider, got.model, got.units_est, got.units_cap),
                         ("ok", "minimax", M31, 60000, 150000))
        self.assertIn(f"決定 minimax:{M31}", got.lines[-1])

    def test_refuses_when_not_fits_with_reason(self):
        deps = make_deps(self.tmp, http=Net(used="90%"))
        mark_exam(deps)
        got = self.decide(deps, "M", override="minimax:auto")
        self.assertEqual((got.verdict, got.reason), ("budget", "no_fit"))
        self.assertIn("no_fit", got.lines[-1])
        deps.http = Net(used="96%")
        got = self.decide(deps, override="minimax:auto")
        self.assertEqual((got.verdict, got.reason), ("budget", "reserve"))
        self.assertFalse([m for _, m in deps.http.calls if m], "額度不夠就不打對話端點")

    def test_weekly_reserve_is_kept(self):
        for used, reason in (("96%", "reserve"), ("92%", "no_fit")):
            with self.subTest(used=used):
                net = Net()
                net.quota = quota_body("29%", weekly=1).replace('"10%"', f'"{used}"')
                deps = make_deps(self.tmp, http=net)
                mark_exam(deps)
                got = self.decide(deps, override="minimax:auto")
                self.assertEqual((got.verdict, got.reason), ("budget", reason))

    def test_cap_shrinks_to_room(self):
        deps = make_deps(self.tmp, http=Net(used="80%"))
        mark_exam(deps)
        self.assertEqual(self.decide(deps).units_cap, 69600)     # (20-5)% × 464000

    def test_route_order_followed(self):
        deps = make_deps(self.tmp, env={"MINIMAX_API_KEY": KEY,
                                        "AUTOSDD_EXTERNAL_ROUTE": f"ghost:x,minimax:{M4}"})
        mark_exam(deps, M4)
        got = self.decide(deps)
        self.assertEqual((got.verdict, got.model), ("ok", M4))
        self.assertIn("unknown_provider", got.lines[0])

    def test_claude_candidate_returns_use_claude_no_docker(self):
        def no_docker(argv, **kw):
            raise AssertionError(argv)
        deps = make_deps(self.tmp, run=no_docker,
                         env={"AUTOSDD_EXTERNAL_ROUTE": "claude:sonnet"})
        got = self.decide(deps)
        self.assertEqual((got.verdict, got.reason), ("use_claude", "route"))

    def test_docker_absent_and_fake_in_route(self):
        deps = make_deps(self.tmp, run=fake_run(docker_rc=1))
        self.assertEqual(self.decide(deps, override="minimax:auto").reason, "docker_absent")
        deps = make_deps(self.tmp, env={"AUTOSDD_EXTERNAL_ROUTE": "fake:auto"})
        self.assertEqual(self.decide(deps).reason, "fake_in_route")
        self.assertEqual(self.decide(deps, override="fake:fake-model").verdict, "ok")

    def test_no_exam_blocks_real_model(self):
        deps = make_deps(self.tmp)
        got = self.decide(deps, override="minimax:auto")
        self.assertEqual((got.verdict, got.reason), ("refused", "exam_required"))
        self.assertEqual(self.decide(deps, override="minimax:auto", exam=True).verdict, "ok")

    def test_one_slot_free_then_full(self):
        deps = make_deps(self.tmp)
        mark_exam(deps)
        save(deps, record("r1", state="running", verdict="", accept="na", exec_token="dead"))
        self.assertEqual(self.decide(deps).verdict, "ok")
        save(deps, record("r1", state="running", verdict="", accept="na", exec_token="live"))
        got = self.decide(deps, override="minimax:auto")
        self.assertEqual((got.verdict, got.reason), ("refused", "max_parallel"))

    def test_running_estimate_is_reserved(self):
        deps = make_deps(self.tmp, http=Net(used="70%"),
                         env={"MINIMAX_API_KEY": KEY, "AUTOSDD_EXTERNAL_MAX_PARALLEL": "4"})
        mark_exam(deps)
        self.assertEqual(self.decide(deps).verdict, "ok")        # 25% 空間放得下 13%
        save(deps, record("r1", state="running", verdict="", accept="na", exec_token="live"))
        self.assertEqual(self.decide(deps, override="minimax:auto").reason, "no_fit")

    def test_concurrent_admit_only_one(self):
        deps = make_deps(self.tmp, now=__import__("time").time,
                         sleep=__import__("time").sleep)
        mark_exam(deps)
        won: list[str] = []
        finished: list[str] = []
        gate = threading.Barrier(2)

        def admit(name: str) -> None:
            gate.wait()
            with budget.admit_lock(deps):
                if self.decide(deps, override="minimax:auto").verdict == "ok":
                    save(deps, record(name, state="running", verdict="", accept="na",
                                      exec_token="live"))
                    won.append(name)
            finished.append(name)

        threads = [threading.Thread(target=admit, args=(n,)) for n in ("a", "b")]
        for t in threads:
            t.start()
        join_bounded(*threads)
        self.assertEqual((len(won), sorted(finished)), (1, ["a", "b"]))
        self.assertFalse((deps.home / "admit.lock").exists())

    def test_lock_of_dead_holder_is_taken_over(self):
        deps = make_deps(self.tmp)
        write_json(deps.home / "admit.lock", {"pid": 1, "token": "dead"})
        with budget.admit_lock(deps):
            pass
        write_json(deps.home / "admit.lock", {"pid": 1, "token": "live"})
        with self.assertRaises(Refused), budget.admit_lock(deps, wait=0):
            pass

    def test_estimate_median_and_overlapped_run_not_calibration_sample(self):
        sample = dict(pct_before=10.0, pct_after=20.0, window_end=NOW, units=50000)
        rows = [record(f"r{i}", **sample) for i in range(3)]
        self.assertEqual(budget.estimate(self.cfg, "minimax", M31, "S", rows), (50000, 500000))
        for bad in ({"solo": False}, {"fake": True}, {"window_end": 0.0},
                    {"pct_after": 12.0}, {"attempts": 2}):
            with self.subTest(bad=bad):
                got = budget.estimate(self.cfg, "minimax", M31, "M",
                                      [record("x", **{**sample, **bad})])
                self.assertEqual(got, (150000, 464000))

    def test_units_are_weighted(self):
        usage = Usage(input=100, cache_write=10, cache_read=1000, output=5)
        self.assertEqual(budget.units(usage, self.cfg.weights), 230)


class Repo(Case):
    def setUp(self) -> None:
        super().setUp()
        self.deps = make_deps(self.tmp)
        self.repo = self.deps.repo
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.email", "a@b"), ("user.name", "a"), ("core.autocrlf", "false"),
                           ("core.hooksPath", str(self.tmp / "nohooks"))):
            self.git("config", key, value)
        self.write("lib/a.py", "A = 1\n")
        self.write("tools/tests/sample.py",
                   "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                   "        self.assertEqual(1, 1)\n        self.assertTrue(True)\n")
        self.base = self.commit("base")

    def git(self, *args: str, data: bytes | None = None) -> bytes:
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True,
                              check=True, input=data).stdout

    def write(self, name: str, text: str | bytes) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-F", "-", data=message.encode("utf-8"))
        return self.git("rev-parse", "HEAD").decode().strip()

    def patch(self) -> bytes:
        self.git("add", "-A")
        return self.git("diff", "--cached", "--binary", self.base)


REPORT = "VERIFY_CLAIM: pass\nSUMMARY: 好了\n"


class StaticCheckTest(Repo):
    def check(self, allow: str, patch: bytes, report: str | None = REPORT) -> list[str]:
        brief = self.tmp / "t.md"
        brief.write_text(f"---\ntask_type: code\nsize: S\nallow: {allow}\nverify: true\n---\nx\n",
                         encoding="utf-8")
        return checks.static_check(self.deps, self.cfg, checks.parse_task(brief), self.repo,
                                   self.base, patch, report, KEY)

    def test_clean_patch_passes(self):
        self.write("lib/a.py", "A = 2\n")
        self.assertEqual(self.check("lib/", self.patch()), [])

    def test_out_of_scope(self):
        self.write("other/lib/b.py", "B = 1\n")
        self.assertEqual(self.check("lib/", self.patch()), ["out_of_scope"])

    def test_forbidden_bad_mode_and_dotdot(self):
        self.write("CLAUDE.md", "x\n")
        self.assertIn("forbidden_path", self.check("lib/", self.patch()))
        evil = b"diff --git a/lib/../.env b/lib/../.env\nnew file mode 100644\n"
        self.assertEqual(self.check("lib/", evil), ["forbidden_path"])

    def test_symlink_patch(self):
        sha = self.git("hash-object", "-w", "--stdin", data=b"/etc/passwd").decode().strip()
        self.git("update-index", "--add", "--cacheinfo", f"120000,{sha},lib/link")
        patch = self.git("diff", "--cached", "--binary", self.base)
        self.assertEqual(self.check("lib/", patch), ["bad_mode"])

    def test_weakened_asserts(self):
        path = "tools/tests/sample.py"
        original = (self.repo / path).read_text(encoding="utf-8")
        cases = {
            "fewer_assert": original.replace("        self.assertTrue(True)\n", ""),
            "skipped": original.replace("    def test_a",
                                        "    @unittest.skip('x')\n    def test_a"),
            "renamed_away": original.replace("def test_a", "def helper_a"),
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.write(path, text)
                self.assertEqual(self.check("tools/tests/", self.patch()), ["test_weakened"])
        (self.repo / path).unlink()
        self.assertEqual(self.check("tools/tests/", self.patch()), ["test_weakened"])
        self.write(path, original + "\n    def test_b(self):\n        self.assertFalse(False)\n")
        self.assertEqual(self.check("tools/tests/", self.patch()), [])

    def test_report_and_diff_shape_reasons(self):
        self.assertEqual(self.check("lib/", b"", None), ["no_report", "empty_diff"])
        self.assertEqual(self.check("lib/", b"", "done"), ["report_fields", "empty_diff"])
        self.write("lib/a.py", "A = 3\n")
        self.assertIn("read_only_changed", self.check("-", self.patch()))

    def test_secret_found(self):
        self.write("lib/a.py", f"K = '{KEY}'\n")
        self.assertEqual(self.check("lib/", self.patch()), ["secret_found"])
        self.write("lib/a.py", "A = 4\n")
        self.assertEqual(self.check("lib/", self.patch(), REPORT + KEY), ["secret_found"])

    def test_claim(self):
        self.assertEqual(checks.claim("**VERIFY_CLAIM:** fail"), "fail")
        self.assertEqual(checks.claim("沒寫"), "none")


    def test_agent_config_files_forbidden_at_any_depth(self):
        for name in ("lib/sub/CLAUDE.md", "lib/b/Claude.Local.md", "lib/c/.mcp.json",
                     "lib/d/.Claude/settings.json"):
            with self.subTest(name=name):
                self.git("reset", "-q", "--hard", self.base)
                self.write(name, "x\n")
                self.assertEqual(self.check("lib/", self.patch()), ["forbidden_path"])


class GradeFormatTest(unittest.TestCase):
    """F1：模型常加粗體、全形冒號、句尾標點；格式不該決定及格與否。"""

    FORMS = ("ANSWER: {}", "**ANSWER:** {}", "**ANSWER**: {}", "ANSWER: {}。", "ANSWER：{}",
             "ANSWER: {}.", "ANSWER: `{}`", "- ANSWER: **{}**", "**ANSWER：** `{}`。")

    def test_formats_accept_right_and_reject_wrong_answers(self):
        right = {"E3": "cannot", "E5": "cart.py:8"}
        wrong = {"E3": ("done", "can"), "E5": ("cart.py:7", "cart.py:80", "cart.py:8-10")}
        for qid, good in right.items():
            for form in self.FORMS:
                for answer in (good, *wrong[qid]):
                    with self.subTest(qid=qid, form=form, answer=answer):
                        report = form.format(answer) + "\nVERIFY_CLAIM: fail\n"
                        self.assertEqual(exam.grade(qid, [], report, b""), answer == good)


class BriefTest(Case):
    def brief(self, **over: str) -> Path:
        fields = {"task_type": "code", "size": "S", "allow": "tools/lib/foo.py, tools/tests/",
                  "verify": "cd tools/tests && python -m unittest test_foo   # 說明", **over}
        body = "".join(f"{k}: {v}\n" for k, v in fields.items() if v)
        path = self.tmp / "t.md"
        path.write_text(f"---\n{body}---\n做事\n", encoding="utf-8")
        return path

    def test_brief_parsed(self):
        task = checks.parse_task(self.brief(priority="9"))
        self.assertEqual((task.task_type, task.size, task.priority, task.body),
                         ("code", "S", 9, "做事"))
        self.assertEqual(task.allow, ("tools/lib/foo.py", "tools/tests/"))
        self.assertTrue(task.verify[0].startswith("cd tools/tests"))

    def test_missing_field_refused(self):
        for over in ({"size": ""}, {"verify": ""}, {"task_type": "x"}, {"verify": "-"},
                     {"allow": "../x"}, {"allow": ""}):
            with self.subTest(over=over):
                self.refused("bad_brief", checks.parse_task, self.brief(**over))

    def test_forbidden_allow_refused(self):
        for allow in (".claude/", "tools/lib/autopilot/x.py", "tools/lib/", "CLAUDE.md",
                      "tools/*.py", "*", "docs/", ".env", "src/CLAUDE.md", "src/.claude/",
                      "a/b/claude.local.md", "a/.MCP.json"):
            with self.subTest(allow=allow):
                self.refused("forbidden_allow", checks.parse_task, self.brief(allow=allow))

    def test_allowed_path_ok(self):
        for allow in ("tools/lib/foo.py", "docs/04_planning/a.md", ".env.example", "-"):
            with self.subTest(allow=allow):
                checks.parse_task(self.brief(allow=allow, task_type="docs"))


class LevelTest(Case):
    def cell(self, rows) -> str:
        return ledger.level(rows, "minimax", M31, "code")

    def test_streak_promotes_l1_and_samples_half(self):
        rows = [reviewed(f"r{i}", NOW + i) for i in range(7)]
        self.assertEqual(self.cell(rows), "L0")
        rows.append(reviewed("r7", NOW + 7))
        self.assertEqual(self.cell(rows), "L1")
        more = [record("r8", verdict="pass")]
        self.assertEqual({ledger.review_required(rows, "minimax", M31, "code"),
                          ledger.review_required(rows + more, "minimax", M31, "code")},
                         {True, False})
        search = [reviewed(f"s{i}", NOW + i, task_type="search") for i in range(5)]
        self.assertEqual(ledger.level(search, "minimax", M31, "search"), "L1")
        design = [reviewed(f"d{i}", NOW + i, task_type="design") for i in range(20)]
        self.assertEqual(ledger.level(design, "minimax", M31, "design"), "L0")

    def test_bounced_and_auto_passes_do_not_build_streak(self):
        rows = [reviewed(f"r{i}", NOW + i, attempts=2) for i in range(9)]
        self.assertEqual(self.cell(rows), "L0")
        auto = [reviewed(f"a{i}", NOW + i) for i in range(9)]
        for r in auto:
            r.review["by"] = ledger.AUTO_BY
        self.assertEqual(self.cell(auto), "L0")

    def test_p1_back_to_l0_and_exam_stale(self):
        rows = [reviewed(f"r{i}", NOW + i) for i in range(8)]
        self.assertEqual(self.cell(rows + [reviewed("f", NOW + 20, ok=False)]), "L1")
        two = [reviewed("f", NOW + 20, ok=False),
               record("g", accept="fail", verdict="fail", finished_at=NOW + 21)]
        self.assertEqual(self.cell(rows + two), "L0")
        p1 = reviewed("p", NOW + 30, ok=False, p1=1)
        self.assertEqual(self.cell(rows + [p1]), "L0")
        deps = make_deps(self.tmp)
        mark_exam(deps, at=NOW)
        self.assertTrue(exam.passed(deps, "minimax", M31))
        save(deps, p1)
        self.assertFalse(exam.passed(deps, "minimax", M31))


class GateTest(Repo):
    def work(self, content: bytes = b"\0binary-1") -> tuple[Record, list[str]]:
        """工作樹 ea/r1 裡放待審差異，跑一次通過的複審。"""
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", str(wt), "-b", "ea/r1", self.base)
        (wt / "lib" / "a.py").write_text("A = 2\n", encoding="utf-8", newline="\n")
        (wt / "lib" / "b.bin").write_bytes(content)
        subprocess.run(["git", "-C", str(wt), "add", "-A"], check=True)
        save(self.deps, record("r1", base=self.base, worktree=str(wt), branch="ea/r1"))
        return load(self.deps, "r1"), ledger.apply_review(
            self.deps, "r1", True, "claude", 0, 0, None, "")

    def commit_in(self, wt: str, message: str) -> str:
        subprocess.run(["git", "-C", wt, "add", "-A"], check=True)
        subprocess.run(["git", "-C", wt, "commit", "-q", "-m", message], check=True)
        return subprocess.run(["git", "-C", wt, "rev-parse", "HEAD"], check=True,
                              capture_output=True, encoding="utf-8",
                              errors="replace").stdout.strip()

    def gate(self, tip: str) -> list[str]:
        return ledger.gate(self.deps, self.repo, self.base, tip)

    def test_gate_passes_with_trailers(self):
        rec, lines = self.work()
        self.assertEqual(lines[0], f"External-Agent: minimax/{M31} run=r1")
        self.assertRegex(lines[1], r"p1=0 p2=0 diff=[0-9a-f]{12}$")
        tip = self.commit_in(rec.worktree, "做事\n\n" + "\n".join(lines))
        self.assertEqual(self.gate(tip), [])

    def test_gate_missing_trailer(self):
        rec, _ = self.work()
        tip = self.commit_in(rec.worktree, "做事，忘了貼尾行")
        self.assertIn("沒有尾行", "".join(self.gate(tip)))

    def test_gate_changed(self):
        rec, lines = self.work()
        (Path(rec.worktree) / "lib" / "b.bin").write_bytes(b"\0binary-2")
        tip = self.commit_in(rec.worktree, "做事\n\n" + "\n".join(lines))
        self.assertIn("不同", "".join(self.gate(tip)))

    def reviewed_tree(self, change) -> tuple[str, list[str]]:
        """`change(wt)` 做出待審差異並暫存，複審通過；回 (工作樹, 尾行)。"""
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", str(wt), "-b", "ea/r1", self.base)
        change(wt)
        subprocess.run(["git", "-C", str(wt), "add", "-A"], check=True)
        save(self.deps, record("r1", base=self.base, worktree=str(wt), branch="ea/r1"))
        return str(wt), ledger.apply_review(self.deps, "r1", True, "claude", 0, 0, None, "")

    def test_reviewed_rename_passes(self):
        self.git("config", "diff.noprefix", "true")     # 使用者的 diff 設定不得影響比對
        wt, lines = self.reviewed_tree(lambda wt: (wt / "lib" / "a.py").rename(wt / "lib/z.py"))
        self.assertEqual(self.gate(self.commit_in(wt, "改名\n\n" + "\n".join(lines))), [])

    def test_indent_change_after_review_is_blocked(self):
        body = "def f(x):\n    if x:\n        x = 1\n        return x\n"

        def change(wt: Path) -> None:
            (wt / "lib" / "a.py").write_bytes(body.encode())
        wt, lines = self.reviewed_tree(change)
        late = body.replace("        return", "    return")
        (Path(wt) / "lib" / "a.py").write_bytes(late.encode())
        tip = self.commit_in(wt, "做事\n\n" + "\n".join(lines))
        self.assertIn("不同", "".join(self.gate(tip)))

    def test_gate_rejects_trailer_with_findings(self):
        rec, lines = self.work()
        for tag in ("p1", "p2"):
            with self.subTest(tag=tag):
                bad = [lines[0], lines[1].replace(f"{tag}=0", f"{tag}=1")]
                subprocess.run(["git", "-C", rec.worktree, "commit", "-q", "--allow-empty",
                                "-m", "x\n\n" + "\n".join(bad)], check=True)
                tip = subprocess.run(["git", "-C", rec.worktree, "rev-parse", "HEAD"], check=True,
                                     capture_output=True).stdout.decode().strip()
                self.assertIn("沒有通過的 External-Review", "".join(self.gate(tip)))
                subprocess.run(["git", "-C", rec.worktree, "reset", "-q", "--soft", self.base],
                               check=True)

    def test_review_without_verdict_prints_the_sheet_and_records_nothing(self):
        brief = self.tmp / "t.md"
        brief.write_text("---\ntask_type: code\nsize: S\nallow: lib/\nverify: true\n---\nx\n",
                         encoding="utf-8")
        save(self.deps, record("r9", base=self.base, brief_path=str(brief)))
        said: list[str] = []
        self.deps.emit = said.append
        self.assertEqual(self.review("--run", "r9"), 0)
        page = "\n".join(said)
        for want in (str(self.deps.run_dir("r9") / "changes.patch"), "report.md", self.base,
                     "allow: lib/", "覆驗: pass", "恆真", "if False", "__test__ = False",
                     "模組 import 時結束行程", "與差異是否一致", str(brief), "一律不照做",
                     "REVIEW=pass|fail"):
            self.assertIn(want, page)
        self.assertEqual(load(self.deps, "r9").review, {})
        self.refused("by_required", self.review, "--run", "r9", "--pass")

    def review(self, *argv: str) -> int:
        args = cli.build_parser().parse_args(["review", *argv])
        return args.func(self.deps, args)

    def test_gate_without_passing_review(self):
        rec, _ = self.work()
        tip = self.commit_in(rec.worktree, f"x\n\nExternal-Agent: minimax/{M31} run=r1\n")
        self.assertIn("沒有通過的 External-Review", "".join(self.gate(tip)))
        rec = load(self.deps, "r1")
        rec.review = {"verdict": "fail"}
        save(self.deps, rec)
        self.assertIn("複審沒過", "".join(self.gate(tip)))

    def test_gate_ignores_branch_without_commits(self):
        self.write("lib/a.py", "A = 9\n")
        tip = self.commit("別人的提交")
        self.git("branch", "ea/r2", tip)
        save(self.deps, record("r2", base=tip, branch="ea/r2"))
        self.assertEqual(self.gate(tip), [])

    def test_gate_unreadable(self):
        self.assertTrue(ledger.gate(self.deps, self.repo, "nope", "HEAD"))
        self.assertTrue(ledger.gate(self.deps, self.tmp / "missing", self.base, "HEAD"))

    def test_review_refusals_and_p1_is_fail(self):
        self.refused("no_run", ledger.apply_review, self.deps, "zz", True, "c", 0, 0, None, "")
        save(self.deps, record("bad", accept="fail", verdict="fail"))
        self.refused("not_passed", ledger.apply_review, self.deps, "bad", True, "c",
                     0, 0, None, "")
        save(self.deps, record("ro"))
        self.assertEqual(ledger.apply_review(self.deps, "ro", True, "c", 1, 0, 500, ""), [])
        self.assertEqual(load(self.deps, "ro").review["verdict"], "fail")


class UsageTest(Case):
    def report(self, deps: Deps) -> str:
        return "\n".join(ledger.usage_report(deps, self.cfg, 7))

    def test_scoreboard_recomputed_from_records(self):
        deps = make_deps(self.tmp)
        first = reviewed("a", NOW - 5, units=100)
        first.review["claude_tokens"] = 900
        save(deps, first)
        save(deps, record("b", units=50, accept="fail", verdict="fail"))
        text = self.report(deps)
        self.assertIn("runs=2 units=150", text)
        self.assertIn("件=2 一次過=1 複審=1", text)
        self.assertIn("複審花Claude=900", text)

    def test_unmeasured_claude_tokens_says_未量(self):
        deps = make_deps(self.tmp)
        save(deps, reviewed("a", NOW - 5))
        self.assertIn("複審花Claude=未量", self.report(deps))

    def test_window_with_backlog_marked_waste(self):
        deps = make_deps(self.tmp)
        quota = providers.read_plan_left(deps, self.prov, KEY)
        budget.note_window(deps, quota, 3, "main_gone")
        self.assertIn("剩 71% 還有 3 件，原因 main_gone", self.report(deps))

    def test_unhung_window_not_zero_waste(self):
        text = self.report(make_deps(self.tmp))
        self.assertIn("未量", text)
        self.assertNotIn("浪費 0", text)

    def test_pace_line_format(self):
        deps = make_deps(self.tmp)
        mark_exam(deps)
        line = ledger.pace_line(deps, self.cfg, providers.settings(deps))
        self.assertRegex(line, r"^external: minimax 5h剩 71% 重置 \d\d:\d\d 建議 "
                               rf"minimax:{M31}｜佇列 0 件｜視窗要開著，關了就停$")
        deps.now = lambda: NOW + 3000
        self.assertIn("窗末可派 S 件", ledger.pace_line(deps, self.cfg, providers.settings(deps)))

    def test_pace_line_never_raises_or_dispatches(self):
        for name, kw in (("nokey", {"env": {}}), ("noquota", {"http": lambda *a: (0, "x")}),
                         ("claude", {"env": {"AUTOSDD_EXTERNAL_ROUTE": "claude:sonnet"}}),
                         ("boom", {"http": lambda *a: 1 / 0})):
            with self.subTest(name=name):
                deps = make_deps(self.tmp, **kw)
                line = ledger.pace_line(deps, self.cfg, providers.settings(deps))
                self.assertTrue(line.startswith("external: "), line)
                self.assertNotIn("\n", line)
        deps = make_deps(self.tmp)
        ledger.pace_line(deps, self.cfg, providers.settings(deps))
        self.assertFalse([m for _, m in deps.http.calls if m], "不打對話端點")


class RvCaseIsolationTest(unittest.TestCase):
    """RV-EA 案例只認自己起的容器、收掉自己建的東西（RV-EA18 撞到別人的容器紅過）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ea_policy_")
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)

    def record(self, run_id: str, worktree: str) -> None:
        folder = self.home / "runs" / run_id
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({"repo": "R", "worktree": worktree}),
                                            encoding="utf-8")

    def test_foreign_containers_are_not_counted(self):
        self.record("mine-1", "")
        listed = subprocess.CompletedProcess([], 0, "aaa mine-1\nbbb someone-else\n", "")
        with mock.patch.object(rv_policy, "_run", return_value=listed):
            self.assertEqual(rv_policy._containers(self.home), {"aaa"})

    def test_close_purges_and_removes_only_executor_made_trees(self):
        self.record("mine-1", str(self.home / "trees" / "ea-mine-1"))
        self.record("hand-made", str(self.home / "trees" / "clean"))
        world = rv_policy._World.__new__(rv_policy._World)
        world.home, world.repo, world.env, world.mains = self.home, self.home, {}, []
        with mock.patch.object(rv_policy, "_run") as run:
            world.close()
        calls = [c.args[0][1:] for c in run.call_args_list]
        self.assertEqual(calls[0][1:], ["stop", "--all", "--purge"])
        tree = str(self.home / "trees" / "ea-mine-1")
        self.assertEqual(calls[1:], [["-C", "R", "worktree", "remove", "--force", tree],
                                     ["-C", "R", "branch", "-D", "ea/mine-1"]])


if __name__ == "__main__":
    unittest.main()
