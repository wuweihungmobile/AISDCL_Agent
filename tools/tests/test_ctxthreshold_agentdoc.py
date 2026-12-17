"""CT-3 文件鎖：專職代理本文與根 CLAUDE.md 的上下文規則（TCS-CtxThreshold-20261217 AT-CT-45／46／48）。

WHY：掌舵者 2026-12-17「模型有1百萬, 你每次20萬就有Reset」——舊的「到 15 萬就停手」
寫在專職代理本文與任務書裡，是子代理被迫提早交卷、接手代理重付快取的結構成因。
改成檢查點制後，若有人把停手數字寫回去，症狀要到下一輪撞線才現形，所以文件字面要有鎖。
AT-CT-47（檢查點遵守度量測）住 test_ctxthreshold_census.py，這裡不重複。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_AGENT = _REPO / ".claude" / "agents" / "autosdd-specialist.md"
_ROOT_MD = _REPO / "CLAUDE.md"
_STOP_PHRASE = re.compile(r"\d+\s*萬[^。\n]{0,12}停手")
_RULE_SENTENCE = "上下文規則依專職代理本文（檢查點制）"


def _dispatch_section(root_md: str) -> str:
    """取根 CLAUDE.md〈派工模型〉段（標題到下一個同級標題）。"""
    start = root_md.index("派工模型與凍結常態規則")
    nxt = root_md.find("\n### ", start)
    return root_md[start:] if nxt < 0 else root_md[start:nxt]


class AgentBodyCheckpointTest(unittest.TestCase):
    def setUp(self) -> None:
        self.body = _AGENT.read_text(encoding="utf-8").split("---", 2)[2]

    def test_at_ct_45_body_has_no_fixed_stop_line(self) -> None:
        """WHY：「到 15 萬就停手」「20 萬會叫醒主控」是被退役的固定停線。"""
        self.assertNotIn("到 **15 萬** token 就停手", self.body)
        self.assertNotIn("20 萬會叫醒主控", self.body)
        self.assertIsNone(_STOP_PHRASE.search(self.body), "本文不得再出現「N 萬…停手」")

    def test_at_ct_45_body_carries_checkpoint_scheme(self) -> None:
        """WHY：檢查點制的四個關鍵字樣缺一，代理就不知道該 wip 後繼續做。"""
        for key in ("檢查點", "30 萬", "45 萬", "wip", "60 萬"):
            with self.subTest(key=key):
                self.assertIn(key, self.body)


class RootClaudeMdDispatchRuleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.section = _dispatch_section(_ROOT_MD.read_text(encoding="utf-8"))

    def test_at_ct_46_dispatch_section_points_to_agent_body(self) -> None:
        """WHY：任務書的上下文規則只有一個家（專職代理本文），根規則必須指過去。"""
        self.assertIn(_RULE_SENTENCE, self.section)

    def test_at_ct_46_dispatch_section_has_no_fixed_stop_number(self) -> None:
        """WHY：主控照根規則寫任務書；根規則若教「N 萬停手」就會把舊線抄回每份任務書。"""
        self.assertIsNone(_STOP_PHRASE.search(self.section))


class AgentLockMutationTest(unittest.TestCase):
    """AT-CT-48：TestAutosddSpecialistAgentLock 換鍵（15 萬→檢查點）後鎖力不降。"""

    def test_at_ct_48_each_mutation_still_turns_the_lock_red(self) -> None:
        """WHY：換鍵若讓某個突變不再轉紅，鎖就名存實亡；這裡獨立重跑 name／body／root_md 三種突變。"""
        from test_doc_loc_baseline_freshness_r60 import TestAutosddSpecialistAgentLock as lock

        probe = lock("test_the_live_definition_and_dispatch_rule_are_intact")
        text = _AGENT.read_text(encoding="utf-8")
        root_md = _ROOT_MD.read_text(encoding="utf-8")
        self.assertEqual(probe._defects(text, root_md), [])
        mutants = {
            "name": (text.replace("name: autosdd-specialist", "name: other", 1), root_md),
            "body": (text.replace("檢查點", "N 點"), root_md),
            "root_md": (text, root_md.replace(lock._RULE, "派工用通用代理")),
        }
        for label, (t, r) in mutants.items():
            with self.subTest(label):
                self.assertTrue(probe._defects(t, r), f"{label} 突變未轉紅")


if __name__ == "__main__":
    unittest.main()
