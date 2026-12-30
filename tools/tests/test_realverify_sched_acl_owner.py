"""RV-ACL1（DEF-200-681 真寫入驗收）判決三分支的密閉驗證：PASS／FAIL／ENV 以假樣本注入純函式，
不碰真排程。

WHY 要測：這條案例的價值全在「沒有樣本時不得綠」——若把 ENV 寫成 PASS，OI 帳的 observe 尾巴會在
**從未驗到**真寫入的情況下結案（掌舵者：AutoClaude 驗不完就算 BUG）。MU 以突變體證明本測試抓得到。
"""

from __future__ import annotations

import json
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))

from lib.realverify.cases import CaseContext, CaseFail  # noqa: E402
from lib.realverify.cases import sched_acl_owner as m  # noqa: E402
from lib.realverify.driver import EnvMissing  # noqa: E402

SID = "S-1-5-21-111-222-333-1001"
FA = f"(A;;FA;;;{SID})"
S4U_OK = m.Sample("AutoSDD_Sentinel_aaaa", 2, f"O:{SID}D:(A;;FA;;;SY){FA}")
S4U_BA_OK = m.Sample("AutoSDD_Sentinel_bbbb", 2, f"O:BAD:(A;;FA;;;BA){FA}")
S4U_BAD = m.Sample("AutoSDD_Sentinel_cccc", 2, f"O:BAD:(A;;FA;;;BA)(A;;FR;;;{SID})")
INTERACTIVE = m.Sample("AutoSDD_Sentinel_dddd", 3, f"O:{SID}D:(A;;FA;;;SY)")
REMNANT = m.Sample(next(iter(m.STALE_REMNANTS)), 2, f"O:BAD:(A;;FR;;;{SID})")


def _assert_empty_pool_is_env(judge) -> None:
    """判決不變式：沒有 S4U／BA 樣本（含只有互動樣本、只有殘骸）一律 ENV，不得是 pass。"""
    for pool in ([], [INTERACTIVE], [REMNANT], [INTERACTIVE, REMNANT]):
        verdict, _ = judge(pool, SID)
        assert verdict == "env", f"無有效樣本卻判 {verdict}：{pool}"


class JudgeTest(unittest.TestCase):
    def test_AT_ACL1_1_pass_when_all_samples_have_own_fa(self):
        v, why = m.judge([S4U_OK, S4U_BA_OK, INTERACTIVE], SID)
        self.assertEqual(v, "pass")
        self.assertIn("2 筆", why)  # 互動樣本不計入樣本數

    def test_AT_ACL1_2_fail_lists_name_and_sddl_of_missing(self):
        v, why = m.judge([S4U_OK, S4U_BAD], SID)
        self.assertEqual(v, "fail")
        self.assertIn(S4U_BAD.name, why)
        self.assertIn(S4U_BAD.sddl, why)
        self.assertNotIn(S4U_OK.name, why)

    def test_AT_ACL1_3_no_samples_is_env_not_pass(self):
        _assert_empty_pool_is_env(m.judge)

    def test_AT_ACL1_4_known_remnant_is_excluded_not_counted(self):
        self.assertEqual(m.judge([REMNANT, S4U_OK], SID)[0], "pass")  # 殘骸缺 FA 不致紅
        self.assertEqual(m.judge([REMNANT], SID)[0], "env")  # 殘骸也不能充當樣本

    def test_AT_ACL1_5_owner_ba_qualifies_even_if_not_s4u_logon(self):
        s = m.Sample("AutoSDD_Sentinel_eeee", 3, f"O:BAD:(A;;FR;;;{SID})")
        self.assertEqual(m.judge([s], SID)[0], "fail")

    def test_AT_ACL1_6_other_sid_fa_does_not_count(self):
        s = m.Sample("AutoSDD_Sentinel_ffff", 2, "O:BAD:(A;;FA;;;S-1-5-21-9-9-9-500)")
        self.assertEqual(m.judge([s], SID)[0], "fail")

    def test_MU_ACL1_env_turned_pass_is_caught(self):
        """突變：無樣本改判 pass ⇒ 不變式檢查必紅（證明 AT-3 不是空殼）。"""
        def mutant(samples, sid):
            v, why = m.judge(samples, sid)
            return ("pass", why) if v == "env" else (v, why)

        with self.assertRaises(AssertionError):
            _assert_empty_pool_is_env(mutant)


def _listing(*samples: m.Sample, sid: str = SID) -> tuple[int, str]:
    lines = [f"SELF {sid}"]
    for s in samples:
        lines.append("TASK " + json.dumps({"name": s.name, "logon": s.logon_type, "sddl": s.sddl}))
    return 0, "\n".join(lines)


class CaseWiringTest(unittest.TestCase):
    """案例函式本身：注入假的排程讀取，確認 PASS／FAIL／ENV 對應到 ctx 的行為與證據。"""

    def _run(self, listing, rows=()):
        ctx = CaseContext("RV-ACL1")
        tmp = tempfile.TemporaryDirectory(prefix="AutoSDD_RealVerifyUnit_acl_")
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / m.sched_acl.SAMPLE_FILE).write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8-sig")
        with mock.patch.object(m, "ps", return_value=listing), mock.patch.object(
                m.endurance_env, "trace_dir_peek", return_value=(Path(tmp.name), False)):
            m.rv_acl1(ctx)
        return ctx

    def test_pass_writes_both_assert_keys(self):
        ctx = self._run(_listing(S4U_OK, S4U_BA_OK))
        self.assertEqual(sorted(e.split("=", 1)[0] for e in ctx.evidences), sorted(m.ASSERTS))
        self.assertIn("s4u_samples=2", ctx.evidences)

    def test_fail_raises_casefail(self):
        with self.assertRaises(CaseFail):
            self._run(_listing(S4U_BAD))

    def test_no_samples_raises_envmissing(self):
        with self.assertRaises(EnvMissing):
            self._run(_listing(INTERACTIVE))

    def test_unreadable_listing_is_env_not_empty_pass(self):
        with self.assertRaises(EnvMissing):
            self._run((1, "COM 例外"))
        with self.assertRaises(EnvMissing):
            self._run((0, ""))  # rc 0 卻沒有 SELF 行＝讀取失敗，不是「沒有樣本」的另一種寫法

    def test_a_sample_recorded_at_registration_counts_after_the_task_is_gone(self):
        """受測：`sched_acl_owner.recorded_samples`。WHY（OI-20261129-001）：排程事後已拆掉。"""
        now = datetime.now().astimezone()
        row = {"at": now.isoformat(), "name": S4U_OK.name, "logon": 2, "self": SID,
               "sddl": S4U_OK.sddl}
        ctx = self._run(_listing(INTERACTIVE), [row])
        self.assertIn("s4u_samples=1", ctx.evidences)
        with self.assertRaises(CaseFail):  # 記下來的缺 FA 樣本照紅
            self._run(_listing(), [{**row, "sddl": S4U_BAD.sddl}])
        old = (now - timedelta(days=m.SAMPLE_MAX_AGE_DAYS + 1)).isoformat()
        for stale in ({**row, "at": old}, {**row, "self": "S-1-5-21-9"},
                      {**row, "name": "SomeoneElse_x"}):
            with self.subTest(stale=stale), self.assertRaises(EnvMissing):
                self._run(_listing(), [stale])

    def test_any_autosdd_recorded_name_counts_and_installer_tasks_do_not(self):
        """OI-20261129-001：範圍＝經 `grant_owner_ps` 登記的排程，不限哨兵；安裝器登記的不算。"""
        row = {"at": datetime.now().astimezone().isoformat(), "name": "AutoSDD_RealVerify_acl_x",
               "logon": 2, "self": SID, "sddl": S4U_OK.sddl}
        self.assertIn("s4u_samples=1", self._run(_listing(), [row]).evidences)
        patrol = m.Sample("AutoSDD_SI_Patrol", 2, f"O:{SID}D:(A;;FR;;;{SID})")
        with self.assertRaises(EnvMissing):
            self._run(_listing(patrol))
        relay = m.Sample("AutoSDD_CIRepair_Dispatch", 2, S4U_BAD.sddl)
        with self.assertRaises(CaseFail):
            self._run(_listing(patrol, relay))

    def test_registration_script_records_only_s4u_or_ba_owned_tasks(self):
        script = m.sched_acl.grant_owner_ps("AutoSDD_Sentinel_x")
        self.assertIn(m.sched_acl.SAMPLE_FILE, script)
        self.assertIn("$logon -eq 2 -or $full.StartsWith('O:BA')", script)

    def test_listing_script_is_read_only(self):
        for verb in ("Register-", "Unregister-", "Set-ScheduledTask", "SetSecurityDescriptor",
                     "RegisterTask", "DeleteTask", "schtasks"):
            self.assertNotIn(verb, m._LIST_PS, f"案例列舉腳本含寫入動詞 {verb}")

    def test_parse_listing_roundtrip(self):
        sid, samples = m.parse_listing(_listing(S4U_OK, INTERACTIVE)[1])
        self.assertEqual(sid, SID)
        self.assertEqual(samples, [S4U_OK, INTERACTIVE])


if __name__ == "__main__":
    unittest.main()
