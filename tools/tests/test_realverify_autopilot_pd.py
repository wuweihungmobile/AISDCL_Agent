"""RV-AP-PD01～07 的判決三態（過／紅／環境缺件）以假資料驗，不起 git push、不起 docker、不打 gh。

WHY：真機案例一跑數十分鐘，判決函式若把「沒驗到」寫成通過，尾巴會在從未驗到的情況下結案。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib.realverify.cases import autopilot_pd as pd  # noqa: E402
from lib.realverify.cases import autopilot_pd_legs as legs  # noqa: E402

SEED, TIP = "a" * 40, "b" * 40


def _out(*lines: str) -> str:
    return "\n".join(lines)


class JudgePushTest(unittest.TestCase):
    RED = _out("push 範圍含 AISDLC_SDD/ → 執行 AISDLC_SDD pre-push",
               "FAILED test_no_unresolvable_sys_path_inserts")
    GREEN = _out("執行 AISDLC_SDD pre-push", "✅ 本次 push 觸發的所有 leg 皆通過（rc=0）")

    def _j(self, kind, rc, out, after):
        return pd.judge_push(kind, rc, out, SEED, after, TIP)[0]

    def test_bad_version_must_be_blocked_and_name_the_test(self):
        self.assertEqual(self._j("pd01_bad", 1, self.RED, SEED), "pass")
        self.assertEqual(self._j("pd01_bad", 0, self.RED, TIP), "fail")
        self.assertEqual(self._j("pd01_bad", 1, "別的地方紅", SEED), "fail")  # 紅錯地方不算

    def test_fixed_version_must_pass_and_move_the_ref(self):
        self.assertEqual(self._j("pd01_good", 0, self.GREEN, TIP), "pass")
        self.assertEqual(self._j("pd01_good", 1, self.GREEN, SEED), "fail")
        self.assertEqual(self._j("pd01_good", 0, "沒跑任何 leg", TIP), "fail")

    def test_shellcheck_red_needs_its_own_line(self):
        out = "[x] ❌ shellcheck 棘輪未通過\n... SC2034 ..."
        self.assertEqual(self._j("pd02", 1, out, SEED), "pass")
        self.assertEqual(self._j("pd02", 1, "root-infra 紅", SEED), "fail")

    def test_uncovered_line_must_name_macos(self):
        ok = _out("⚠ 本機未覆蓋：macos-compat-ci/macos-smoke（推送後由 CI 閉環兜底）",
                  "本次 push 觸發的所有 leg 皆通過")
        self.assertEqual(self._j("pd03", 0, ok, TIP), "pass")
        other = ok.replace("macos-compat-ci/macos-smoke", "agentconsole-ci/frontend")
        self.assertEqual(self._j("pd03", 0, other, TIP), "fail")
        self.assertEqual(self._j("pd03", 1, ok, SEED), "fail")

    def test_carrier_not_wired_is_env(self):
        self.assertEqual(self._j("pd02", 1, "❌ 找不到 repo 根層 .venv 直譯器", SEED), "env")


class JudgeRateTest(unittest.TestCase):
    LINE = "CI_PD m_pd1=2 m_pd2=1 unknown=1 days=14"

    def test_three_states(self):
        self.assertEqual(pd.judge_rate(0, self.LINE, 4)[0], "pass")
        self.assertEqual(pd.judge_rate(1, self.LINE, 4)[0], "pass")  # 看板過期仍印量
        self.assertEqual(pd.judge_rate(0, self.LINE, 5)[0], "fail")  # 與看板現值對不上
        self.assertEqual(pd.judge_rate(0, "CI_PD m_pd1= days=14", 0)[0], "fail")
        got = pd.judge_rate(0, "CI_PD m_pd1=0 m_pd2=0 unknown=0 days=14", 0)
        self.assertEqual((got[0], "沒有鑑別力" in got[1]), ("pass", True), got)
        self.assertEqual(pd.judge_rate(3, "", None)[0], "env")


def _result(name="linux", value="ok", reason="", img="t:1", uncovered=()):
    return {"legs": [{"name": name, "value": value, "reason": reason, "img": img}],
            "uncovered": list(uncovered), "fields": {}}


class JudgeLegsTest(unittest.TestCase):
    UNIT = "root-infra-ci/root-infra-unittests"

    def test_ct_units_come_from_the_table(self):
        self.assertIn(self.UNIT, legs.ct_units())
        self.assertNotIn("macos-compat-ci/macos-smoke", legs.ct_units())

    def test_rebuild_three_states(self):
        j = legs.judge_linux_rebuild
        mac = ["macos-compat-ci/macos-smoke"]  # 本來就沒有本機執行者的單位不影響
        self.assertEqual(j(_result(uncovered=mac), "t:1", True)[0], "pass")
        self.assertEqual(j(_result(uncovered=[self.UNIT]), "t:1", True)[0], "fail")
        self.assertEqual(j(_result(), "t:1", False)[0], "fail")
        self.assertEqual(j(_result(value="skip", reason="build_failed"), "t:1", True)[0], "fail")
        self.assertEqual(j(_result(value="skip", reason="docker_absent"), "t:1", False)[0], "env")

    def test_build_failed_three_states(self):
        j = legs.judge_linux_build_failed
        bad = _result(value="skip", reason="build_failed", uncovered=[self.UNIT])
        self.assertEqual(j(bad)[0], "pass")
        self.assertEqual(j(_result(value="skip", reason="build_failed"))[0], "fail")  # 沒列名
        self.assertEqual(j(_result())[0], "fail")
        self.assertEqual(j(_result(value="skip", reason="docker_absent"))[0], "env")

    def test_red_side_must_be_red_on_the_named_test(self):
        j = legs.judge_red_green
        red = _result("engine_bridge", "red")
        self.assertEqual(j("engine_bridge", red, f"FAILED {legs.D77}…", True, legs.D77)[0], "pass")
        self.assertEqual(j("engine_bridge", red, "FAILED test_other", True, legs.D77)[0], "fail")
        green = _result("engine_bridge")
        self.assertEqual(j("engine_bridge", green, legs.D77, True, legs.D77)[0], "fail")

    def test_green_side_and_env(self):
        j = legs.judge_red_green
        green = _result("engine_bridge")
        self.assertEqual(j("engine_bridge", green, "", False, legs.D77)[0], "pass")
        self.assertEqual(j("engine_bridge", green, "WinError 10048", False, legs.D77)[0], "fail")
        self.assertEqual(j("engine_bridge", _result("linux"), "", False, legs.D77)[0], "fail")
        skip = _result("engine_bridge", "skip", "sidecar_failed")
        self.assertEqual(j("engine_bridge", skip, "", False, legs.D77)[0], "env")
        skip = _result("engine_bridge", "skip", "no_tests")
        self.assertEqual(j("engine_bridge", skip, "", False, legs.D77)[0], "fail")


if __name__ == "__main__":
    unittest.main()
