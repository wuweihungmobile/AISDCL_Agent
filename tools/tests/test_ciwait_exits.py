"""擋下時印的出路照做就通、判定完本機立刻認得（`ciwait/exits.py`、`verdicts.py`、`proof.py`）。
APD §21.12 十一；§9.13 (k)。每一種擋各一支：先真的擋住，再把印出來的指令原樣執行（只把
`<…>` 換成真值），然後真的放行。GitHub 用記憶體替身，候選提交用真 git。"""
from __future__ import annotations

import base64
import contextlib
import json
import re
import shlex
import subprocess
import sys
import types
import unittest
from _temp_scope import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_takeover import (  # noqa: E402
    FAILED,
    FLOW,
    FLOWS,
    NAME,
    OTHER,
    PASSED,
    SOURCE,
    A,
    B,
    C,
    D,
    E,
    Site,
    at,
    cli,
    gate,
    go,
    green,
    items,
    red,
    tick,
)

from lib.ciwait import (  # noqa: E402
    candidate,
    exits,
    local,
    population,
    proof,
    refresh,
    rooted,
    stopgate,
    verdicts,
)
from lib.ciwait.model import ONLY_ROOTED, State  # noqa: E402
from lib.ciwait.tick import tick as tick_one  # noqa: E402

ROOT = _HERE.parents[1]
GREEN_RUN = "那支 main 綠 run 的編號"
CASE = "tests/test_a.py::test_x"


def commands(text):
    """`出路：` 那幾行裡反引號框起來、能貼進終端機或提交訊息的東西。"""
    ways = [ln for ln in text.splitlines() if "出路：" in ln]
    return [c for ln in ways for c in re.findall(r"`([^`]+)`", ln)
            if c.startswith(("python ", "gh ", "CI-Fix"))]


def evidenced(**ev):
    """一筆已取證的看板項（給直接呼叫內部函式的情境）。"""
    from test_ciwait_gate import red as board_red

    return board_red(1, failed_tests=("tests/test_a.py::test_a",), **ev)


def run_as_printed(case, hub, hours, command, **fill):
    """把 `<…>` 換成真值後原樣執行；還有沒換掉的空格就算提示沒寫清楚。"""
    for word, value in fill.items():
        command = command.replace(f"<{word}>", value)
    case.assertNotRegex(command, r"<[^>]+>")
    argv = shlex.split(command)
    if argv[0] == "gh":
        hub.clock = at(hours)
        return hub(argv)[0]
    case.assertEqual(argv[:2], ["python", "tools/ci_wait.py"])
    with mock.patch.object(stopgate, "may_spawn", lambda: "--board-refresh" in argv), \
            mock.patch.object(refresh, "_latest", lambda _run: None), \
            mock.patch.object(refresh, "_wait", lambda *_a: tick(hub, hours)):  # 派出去的那一趟
        return cli(hub, at(hours), *argv[2:])[0]


class Counted(Site):
    """記下每一次讀 GitHub 的路徑。"""

    def __init__(self, *rows):
        super().__init__(*rows)
        self.reads = []

    def _rest(self, argv):
        self.reads.append(next(a for a in argv if a.startswith(("repos/", "rate_limit"))))
        return super()._rest(argv)


def grown(*rows, first=None, site=Site):
    """看板先上線、紅後來才出現（不是首次匯入的歷史，寬限 2 小時）。"""
    hub = site(first or green(40, age_h=60))
    hub.said[40] = PASSED
    tick(hub, -50)
    hub.rows += rows
    return hub


class Printed(unittest.TestCase):
    def blocked(self, hub, hours, word):
        """真的擋住了，原因講得出 `word`；回印出來的指令。"""
        rc, out = gate(hub, hours)
        self.assertEqual(rc, 1, out)
        self.assertIn(word, out)
        return commands(out)

    def passes(self, hub, hours):
        rc, out = gate(hub, hours)
        self.assertEqual(rc, 0, out)


class TestPrintedWayWorks(Printed):
    """S9 P2-5、P2-8、P2-10：擋得住、但提示寫的指令照做不通，等於鎖死。"""

    def test_a_red_the_board_has_not_seen(self):
        hub = grown()
        tick(hub, 0)
        hub.rows.append(red(1, age_h=0))
        way = self.blocked(hub, 2.5, "看板沒列到")
        self.assertEqual(run_as_printed(self, hub, 2.6, way[0]), 0)
        self.assertIn(1, items(hub))
        self.passes(hub, 2.7)

    def test_a_board_that_stopped(self):
        hub = grown()
        rc, out = gate(hub, 0)
        self.assertEqual(rc, 3)
        self.assertIn("沒更新", out)
        command = next(c for c in re.findall(r"`([^`]+)`", out) if "--board-refresh" in c)
        self.assertEqual(run_as_printed(self, hub, 0.1, command), 0)
        self.passes(hub, 0.2)

    def test_evidence_that_could_not_be_read(self):
        hub = grown(red(1), green())
        hub.said[50], hub.unreadable = PASSED, {"/runs/1/attempts/"}
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "還沒取證")
        hub.unreadable = set()
        self.assertEqual(run_as_printed(self, hub, 3.2, way[0]), 0)
        self.passes(hub, 3.3)

    def test_evidence_from_the_run_before(self):
        """有人自己重跑過、又紅了，看板還停在上一次。"""
        hub = grown(red(1), green())
        hub.said[50] = "ok\n"
        tick(hub, 0)
        hub.find(1)["run_attempt"] = 3
        hub.finish(1, "failure", hours=0)
        way = self.blocked(hub, 3, "看板的證據是舊的")
        hub.said[50] = PASSED
        self.assertEqual(run_as_printed(self, hub, 3.1, way[0]), 0)
        self.passes(hub, 3.2)

    def lost_machine(self):
        hub = grown(red(1, "cancelled", age_h=5))
        hub.cannot_get_a_machine(1)
        hub.reject_rerun = "API rate limit exceeded"
        for hours in (0, 4):
            tick(hub, hours)
        hub.reject_rerun = ""
        return hub

    def test_a_lost_machine_nobody_reran(self):
        """補發重跑後不必等守護：在跑就算有理由；跑綠結案。"""
        hub = self.lost_machine()
        way = self.blocked(hub, 4.1, "外部因素但逾時沒有重跑")
        self.assertEqual(way, ["gh run rerun 1"])
        self.assertEqual(run_as_printed(self, hub, 4.2, way[0]), 0)
        self.passes(hub, 4.3)
        self.assertEqual(gate(hub, 5)[0], 1, "看板一直沒跟上就不能再算")
        hub.finish(1, hours=5)
        self.passes(hub, 5.1)

    def test_a_queue_that_never_reaches_it(self):
        """排在同 workflow 別支後面的也有上限：一天都沒輪到就擋，自己發一次就通。"""
        hub = grown(*(red(n, "cancelled", age_h=4 + n) for n in (1, 2)))
        for n in (1, 2):
            hub.cannot_get_a_machine(n)
        for hours in (0, 6, 12, 18):
            got = tick(hub, hours)
        waiting = next(n for n in (1, 2) if got[n].run.status == "completed")
        self.passes(hub, 18.1)
        tick(hub, 24)
        way = self.blocked(hub, 24.1, "排隊超過一天")
        self.assertEqual(way, [f"gh run rerun {waiting}"])
        self.assertEqual(run_as_printed(self, hub, 24.2, way[0]), 0)
        self.passes(hub, 24.3)

    def test_a_first_red_that_waits_for_its_rerun(self):
        hub = grown(red(1, attempt=1))
        hub.reject_rerun = "API rate limit exceeded"
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "重跑中但不是外部因素")
        hub.reject_rerun = ""
        self.assertEqual(way, ["gh run rerun 1 --failed"])
        self.assertEqual(run_as_printed(self, hub, 3.2, way[0]), 0)
        hub.finish(1, hours=4)
        self.passes(hub, 4.1)

    def test_a_defect_already_fixed_somewhere_that_lists_it(self):
        """同 job 的綠看不到測試名、別支 workflow 看得到。"""
        hub = grown(red(1), green(50, sha=D), green(60, sha=D, file="other.yml"))
        hub.line, hub.said = [A, C, D], {40: PASSED, 50: "ok\n", 60: PASSED}
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "沒有逐支列出測試")
        done = run_as_printed(self, hub, 3.2, way[0], 修復提交=C, **{GREEN_RUN: "60"})
        self.assertEqual(done, 0)
        self.passes(hub, 3.3)

    def test_a_test_that_was_rewritten(self):
        """原測試刪掉或略過：指修復提交裡的替代測試。"""
        new = "test_y.T.test_new"
        for source, log, word in ((SOURCE.replace("test_one", "gone"), "PASSED test_x.T.test_two\n",
                                   "已經沒有它"), (SOURCE, f"SKIPPED {NAME}\n", "不是通過")):
            hub = grown(red(1), green())
            hub.commits[C], hub.source = ("rewrite", ("tools/tests/" + "test_y.py",)), SOURCE
            hub.said[50] = log + f"PASSED {new}\n"
            real = hub._rest

            def rest(argv, hub=hub, real=real, source=source):
                hub.source = source if any(f"ref={C}" in a for a in argv) else SOURCE
                return real(argv)
            with mock.patch.object(hub, "_rest", rest):
                for hours in (0, 3):
                    tick(hub, hours)
                way = self.blocked(hub, 3.1, word)
                done = run_as_printed(self, hub, 3.2, way[0], 修復提交=C, 修復提交裡的新測試名=new)
            self.assertEqual(done, 0, word)
            self.passes(hub, 3.3)

    def nameless(self):
        """建置失敗：log 沒有測試名；之後的 main 綠跟它看不出關係。"""
        hub = grown(red(1), green())
        hub.said[1] = "compile error\n##[error]Process completed with exit code 1.\n"
        for hours in (0, 3):
            tick(hub, hours)
        return hub

    def test_a_red_without_a_test_name(self):
        hub = self.nameless()
        way = self.blocked(hub, 3.1, "沒有測試名")
        self.assertIn("step=tests", way[0])
        for files, rc in ((("README.md",), 1), ((), 1), (("src/a.py",), 0)):
            hub.commits[C] = ("fix", files)
            self.assertEqual(run_as_printed(self, hub, 3.2, way[0], 修復提交=C), rc, files)
        self.passes(hub, 3.3)

    def test_a_red_without_a_test_name_that_was_only_bad_luck(self):
        hub = self.nameless()
        way = self.blocked(hub, 3.1, "沒有測試名")
        self.assertEqual(run_as_printed(self, hub, 3.2, way[1]), 0)
        hub.finish(1, hours=4)
        self.passes(hub, 4.1)

    def test_a_red_only_the_schedule_runs(self):
        """推上 main 不會觸發它：照印的指令派一次才驗得到。"""
        hub = grown(red(1, event="schedule", file="nightly.yml"), green(50, file="nightly.yml"))
        hub.said = {50: PASSED, 900: PASSED}
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "尚未修好")
        self.assertEqual(way[-1], "gh workflow run nightly.yml --ref main")
        self.assertEqual(run_as_printed(self, hub, 3.2, way[-1]), 0)
        tick(hub, 3.5)
        self.passes(hub, 3.6)

    def test_a_defect_that_keeps_coming_back(self):
        """一再復發只收判定：不得再說「main 綠會自動結案」。"""
        hub = grown()
        for n in (1, 2, 3):
            hub.rows.append(red(n, sha=f"{n}" * 40, age_h=10 - n, branch=f"ci-preflight/{n}"))
        hub.rows.append(green(50, age_h=-1))
        hub.said[50] = PASSED
        for hours in (0, 2, 4):
            tick(hub, hours)
        rc, out = gate(hub, 4.1)
        self.assertEqual(rc, 1)
        way = next(ln for ln in out.splitlines() if "出路：" in ln)
        self.assertIn(ONLY_ROOTED, way)
        self.assertNotIn("自動結案", way)
        done = run_as_printed(self, hub, 4.2, commands(out)[0], 修復提交=C,
                              **{"那支 main 綠 run 的編號": "50"})
        self.assertEqual(done, 0)
        self.passes(hub, 4.3)

    def test_our_own_branch_waiting_for_approval(self):
        """機器人開的 PR 也要核准：核准跑綠，或關掉 PR、刪分支。"""
        for approve in (True, False):
            hub = grown(red(1, "action_required", event="pull_request", branch="bot/x", sha=E))
            hub.shape[1], hub.open_prs = [], {"bot/x"}
            for hours in (0, 3):
                tick(hub, hours)
            rc, out = gate(hub, 3.1)
            self.assertEqual(rc, 1)
            self.assertIn("核准，跑綠就結案；不要了就關掉 PR", out)
            if approve:
                hub.finish(1, hours=4)
            else:
                hub.open_prs = set()
                tick(hub, 4)
            self.passes(hub, 4.1)

    def test_a_deliberate_red(self):
        hub = grown(red(1, branch="ci-e2e/x", sha=E))
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "封存但沒有證據")
        self.assertEqual(run_as_printed(self, hub, 3.2, way[0]), 0)
        self.passes(hub, 3.3)

    def test_vague_verdicts_can_still_be_replaced_by_a_real_one(self):
        hub = grown(red(1))
        for hours in (0, 3):
            tick(hub, hours)
        number = str(items(hub)[1].evidence.issue)
        for word in ("bypassed", "open"):
            self.assertEqual(cli(hub, at(3), "--board-verdict", number, word, "--proof",
                                 "已知問題")[0], 0)
        tick(hub, 3.2)
        hub.rows.append(green(50, age_h=-3.3))
        hub.said[50] = PASSED
        way = self.blocked(hub, 3.4, "不是理由")
        done = run_as_printed(self, hub, 3.5, way[0], 修復提交=C, **{GREEN_RUN: "50"})
        self.assertEqual(done, 0)
        self.passes(hub, 3.6)

    def test_every_name_survives_being_pasted_into_a_shell(self):
        """job 與步驟名會原樣印進雙引號裡；這幾個字會被終端機或 `--proof` 的解析吃掉。"""
        seen = 0
        for flow in sorted((ROOT / FLOWS).glob("*.yml")):
            for name in re.findall(r"^\s*(?:- )?name:[ \t]*(\S.*?)[ \t]*$",
                                   flow.read_text(encoding="utf-8"), re.M):
                bare = name[1:-1] if name[0] in "\"'" and name[-1] == name[0] else name
                bare = re.sub(r"\$\{\{.*?\}\}", "", bare)  # GitHub 會先代成值
                self.assertNotRegex(bare, r"[\"`$\\]| => |\s(?:run|test|job|step)=", flow.name)
                seen += 1
        self.assertGreater(seen, 100, "名字真的掃到了")

MAC, WIN, LNX = "macos-compat-ci.yml", "windows-compat-ci.yml", "autoclaude-ci.yml"
OTHER_CASE = "tests/test_a.py::test_y"
ON_WINDOWS, ON_MAC, ON_POSIX = (f"[{x}-NATIVE-ONLY]" for x in ("WINDOWS", "MAC", "POSIX"))


class TestEachPlatformNeedsItsOwnProof(Printed):
    """S24 P2-A：只在 macOS 壞的測試，在 macOS 標略過或排除，再指 Linux 的綠替它作
    證。在哪個平台紅就要那個平台的證據；本來就只屬於別的平台的，略過理由寫平台標籤才收。"""

    def world(self, own, other=f"PASSED {CASE}\n", *, name=CASE, here=MAC, there=LNX, **more):
        """`here` 上紅了；修復之後 `here` 綠、log 是 `own`，`there` 也綠、log 是 `other`。"""
        hub = grown(red(1, age_h=5, file=here), green(50, file=here),
                    green(60, file=there, **more))
        bad = f"===== FAIL: {name} =====" if "::" not in name else f"FAILED {name} - assert 0"
        hub.said |= {1: f"{bad}\n##[error]Process completed with exit code 1.\n", 50: own,
                     60: other}
        for hours in (0, 0.3):
            tick(hub, hours)
        self.assertEqual(gate(hub, 3)[0], 1, "同 job 的綠不算修好")
        return hub, str(items(hub)[1].evidence.issue)

    def ask(self, hub, issue, more=" run=60", hours=3.1):
        return cli(hub, at(hours), "--board-verdict", issue, "rooted", "--proof", C + more)

    def test_a_green_elsewhere_is_refused(self):
        rest = f"PASSED {OTHER_CASE}\n"
        cases = {
            "標略過": f"SKIPPED {CASE} - Skipped: 先略過",
            "整檔略過": "SKIPPED tests/test_a.py - Skipped: 先略過",
            "合併格式": "SKIPPED [1] tests/test_a.py:3: 先略過",
            "合併格式（Windows 路徑）": "SKIPPED [1] tests\\test_a.py:3: 先略過",
            "標籤說的就是紅的平台": f"SKIPPED {CASE} - Skipped: {ON_MAC} x",
            "標籤含紅的平台": f"SKIPPED {CASE} - Skipped: {ON_POSIX} x",
            "缺工具不是平台": f"SKIPPED {CASE} - Skipped: [TOOL-ABSENCE] x",
            "屬於 Windows，卻指 Linux": f"SKIPPED {CASE} - Skipped: {ON_WINDOWS} x",
            "標籤不在最前面": f"SKIPPED {CASE} - Skipped: 不是 {ON_WINDOWS}",
            "合併格式就算有標籤也看不出是哪一支":
                f"SKIPPED [1] tests/test_a.py:3: {ON_WINDOWS} x"}
        for what, line in cases.items():
            with self.subTest(what):
                hub, issue = self.world(rest + line + "\n")
                rc, out = self.ask(hub, issue)
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, "macOS|略過|SKIPPED")
                self.blocked(hub, 3.2, "證明不了修好了")

    def test_a_class_skipped_by_its_setup_is_not_visible_in_the_folded_form(self):
        """合併格式把 `setUpClass` 的略過記在 pytest 自己的檔上，連是哪個測試檔都看不到。"""
        hub, issue = self.world(
            "PASSED tests/test_b.py::test_y\n"
            "SKIPPED [2] ../.venv/lib/site-packages/_pytest/unittest.py:523: 先略過\n",
            name="tests/test_a.py::T::test_x", other="PASSED tests/test_a.py::T::test_x\n",
            there="macos-extra.yml")
        rc, out = self.ask(hub, issue)
        self.assertEqual((rc, "看不出" in out), (1, True), out)

    def test_the_same_rule_for_the_root_suite(self):
        """根層 unittest 與 pytest 同一套：同一份 log 換標籤，結果跟著換。"""
        for tag, there, rc in ((None, LNX, 1), (ON_POSIX, LNX, 1), (ON_WINDOWS, LNX, 1),
                               (ON_WINDOWS, WIN, 0)):
            with self.subTest(tag=tag, there=there):
                mark = f"已標籤 {tag}" if tag else "未標籤"
                own = f"   - [{mark}] {NAME}\n       理由：{tag or ''} x\nPASSED {OTHER}\n"
                hub, issue = self.world(own, PASSED, name=NAME, there=there)
                got, out = self.ask(hub, issue)
                self.assertEqual(got, rc, out)

    def test_a_test_that_belongs_to_another_platform_leaves_with_that_platforms_green(self):
        """誤在別的平台跑紅，正確修法就是標略過：印出來的指令照做就通，判定寫明是哪個平台。"""
        for tag, here, there, where in ((ON_WINDOWS, MAC, WIN, "Windows"),
                                        (ON_MAC, LNX, MAC, "macOS"), (ON_POSIX, WIN, MAC, "macOS"),
                                        (ON_POSIX, WIN, LNX, "Linux")):
            for line in (f"SKIPPED {CASE} - Skipped: {tag} x",
                         f"SKIPPED tests/test_a.py - Skipped: {tag} 整檔",
                         f"SKIPPED tests/test_a.py - unittest.case.SkipTest: {tag} 整檔"):
                with self.subTest(tag=tag, there=there, line=line):
                    hub, _issue = self.world(f"PASSED {OTHER_CASE}\n{line}\n", here=here,
                                             there=there)
                    way = self.blocked(hub, 3.1, "只屬於")
                    fill = re.search(r"run=<([^>]+)>", way[0]).group(1)
                    self.assertIn(where, fill)
                    done = run_as_printed(self, hub, 3.2, way[0], 修復提交=C, **{fill: "60"})
                    self.assertEqual(done, 0)
                    self.passes(hub, 3.3)
                    self.assertIn(f"home:{where}", B.load(hub).verdicts[0]["proof"])

    def test_the_home_platform_must_really_pass_it(self):
        for other in (f"SKIPPED {CASE} - Skipped: 先略過\n", f"PASSED {OTHER_CASE}\n",
                      f"XFAIL {CASE} - known\n"):
            with self.subTest(other):
                hub, issue = self.world(f"SKIPPED {CASE} - Skipped: {ON_WINDOWS} x\n", other,
                                        there=WIN)
                self.assertEqual(self.ask(hub, issue)[0], 1)

    def test_an_untagged_skip_is_told_how_to_become_a_legal_one(self):
        hub, _issue = self.world(f"SKIPPED {CASE} - Skipped: 先略過\n", there=WIN)
        self.blocked(hub, 3.1, "不是通過")
        out = gate(hub, 3.1)[1]
        for word in (ON_WINDOWS, "略過理由最前面", "test=", "run="):
            self.assertIn(word, out)

    def test_another_job_on_the_same_platform_may_vouch(self):
        """別支 workflow、但同一種作業系統（機型不同也算）：照收。"""
        hub, issue = self.world("PASSED tests/test_b.py::test_z\n", there="macos-extra.yml")
        hub.shape[60] = [("full", "success", "tests", "macos-15-intel")]
        self.assertEqual(self.ask(hub, issue)[0], 0)
        self.passes(hub, 3.2)

    def test_a_command_that_leaves_the_test_out_is_not_vouched_for_by_another_platform(self):
        """原 job 沒說略過、只是沒列名（指令篩掉了）：別的平台的綠不算（S27a 留下的 t_p3）。"""
        hub, issue = self.world("1 passed, 1 deselected in 0.1s\n")
        rc, out = self.ask(hub, issue)
        self.assertEqual(rc, 1, out)
        self.assertIn("在哪個平台紅就要那個平台的綠", out)
        self.blocked(hub, 3.2, "證明不了修好了")

    def test_and_the_same_platform_listing_it_is_accepted(self):
        hub, issue = self.world("1 passed, 1 deselected in 0.1s\n", there="macos-extra.yml")
        self.assertEqual(self.ask(hub, issue)[0], 0)
        self.passes(hub, 3.2)

    def test_the_home_platform_is_not_offered_when_the_red_machine_is_unknown(self):
        hub, issue = self.world(f"SKIPPED {CASE} - Skipped: {ON_WINDOWS} x\n", there=WIN)
        hub.shape[1] = [("unit", "failure", "tests", "self-hosted")]
        self.assertEqual(self.ask(hub, issue)[0], 1)


class TestEveryRedNameHasAWayOut(Printed):
    """S19 P1-1：從紅 log 抽到的名字，綠 run 永遠列不出來 ⇒ 修好了也證明不了，兩小時後所有推送鎖死，
    直到滿三十天。每一種會出現在 log 裡的失敗寫法，修好後都要走得掉。"""

    TABLE = (
        ("pytest 一般失敗", f"FAILED {CASE} - assert 0", f"PASSED {CASE}"),
        ("pytest 前置錯誤", f"ERROR {CASE} - boom", f"PASSED {CASE}"),
        ("pytest 收集錯誤", "ERROR tests/test_a.py - ModuleNotFoundError", f"PASSED {CASE}"),
        ("xdist 收集不一致", "ERROR gw2 - Different tests were collected", f"PASSED {CASE}"),
        ("模組載入失敗", "===== ERROR: unittest.loader._FailedTest.test_x =====", f"PASSED {NAME}"),
        ("整類前置錯誤", "===== ERROR: setUpClass (test_x.T) =====", f"PASSED {NAME}"),
        ("分片當掉", "===== ERROR: shard_crash::test_x =====", f"PASSED {NAME}"),
        ("Gradle 一般失敗", "WorkApiIT > create() FAILED", "WorkApiIT > create() PASSED"),
        ("Gradle 類別起不來", "WorkApiIT > initializationError FAILED",
         "WorkApiIT > create() PASSED"),
        ("vitest", " FAIL  src/a.test.ts > suite > name", " ✓ src/a.test.ts > suite > name"),
        ("程式自己印的 ERROR", "ERROR in ./src/app.tsx:3:5", "ok"),
        ("訊息夾帶另起的 pytest", f"===== FAIL: {NAME} =====\nFAILED test_case.py::test_no - x",
         f"PASSED {NAME}"),
    )

    def fixed(self, bad, good):
        hub = grown(red(1, age_h=4))
        hub.said[1] = f"{bad}\n##[error]Process completed with exit code 1.\n"
        for hours in (0, 0.3):
            tick(hub, hours)
        hub.commits[C] = (f"fix\n\nCI-Fix: #{items(hub)[1].evidence.issue}", ("src/a.py",))
        hub.rows.append(green(50, age_h=-1))
        hub.said[50] = f"{good}\n"
        return hub, tick(hub, 2.5)[1]

    def test_every_kind_of_red_closes_once_it_is_really_fixed(self):
        for what, bad, good in self.TABLE:
            with self.subTest(what):
                hub, got = self.fixed(bad, good)
                self.assertIs(got.state, State.FIXED, got.evidence.fix_gap)
                self.passes(hub, 3)

    def test_a_file_that_did_not_really_run_is_not_fixed(self):
        """只寫檔名的紅：那個檔被提到就照它自己的結果（沒提到的走步驟那條，見
        `TestAFileThatWouldNotLoad`）。"""
        for good in ("SKIPPED tests/test_a.py::test_x",
                     "PASSED tests/test_a.py::test_x\nFAILED tests/test_a.py::test_y"):
            with self.subTest(good):
                hub, got = self.fixed("ERROR tests/test_a.py - ModuleNotFoundError", good)
                self.assertIsNot(got.state, State.FIXED)
                self.assertEqual(gate(hub, 3)[0], 1)


class TestNothingIsSilent(Printed):
    def test_a_deleted_run_is_counted_every_time(self):
        """S19 P2-4：`gh run delete` 之後三關都過、一句話都沒有。刪掉不是轉綠。"""
        hub = grown(red(1))
        tick(hub, 0)
        hub.rows.remove(hub.find(1))
        tick(hub, 1)
        rc, out = gate(hub, 1.1)
        self.assertEqual(rc, 0, out)
        self.assertIn(" deleted=1", out)
        self.assertIn("被刪掉，不是轉綠：1", out)

    def test_a_run_that_only_passed_on_another_machine_is_named(self):
        """P2-B：第一次真的失敗、換機器才綠 → 每次點名、不擋；逾 14 天不再列。"""
        hub = grown()
        tick(hub, 0)
        state = B.load(hub)
        row = {"key": "w|mac 分片|test_a.T.test_b", "run": 7, "moved": "mac 分片 (2)"}
        state.signals = [{**row, "at": at(0).isoformat()},
                         {**row, "run": 8, "at": at(-15 * 24).isoformat()}]
        B.save(state, hub)
        rc, out = gate(hub, 1)
        self.assertEqual(rc, 0, out)
        self.assertIn(" moved=1", out)
        self.assertIn("換機器才綠：run 7：mac 分片 (2)／test_a.T.test_b", out)

    def test_a_cancelled_job_inside_a_green_run_is_listed(self):
        for done in ("failure", "timed_out", "cancelled"):
            hub = grown(green(60, file="windows-compat-ci.yml", event="schedule"))
            hub.shape[60] = [("nightly", done, "x"), ("unit", "success", "tests")]
            self.assertIn(60, tick(hub, 0), done)

    def lost(self):
        hub = grown(red(1, "cancelled", age_h=5))
        hub.cannot_get_a_machine(1)
        tick(hub, 0)
        return hub

    def test_a_rerun_still_going_is_not_neglect_when_the_board_is_late(self):
        """S19 P2-5：正在重跑、看板 75 分沒更新就被判逾時，而印的指令 GitHub 會拒。"""
        hub = self.lost()
        tick(hub, 0.3)
        self.assertNotEqual(hub.find(1)["status"], "completed")
        self.passes(hub, 3)

    def test_a_rerun_that_just_failed_again_gets_time_to_reach_the_board(self):
        """機器剛試完又沒有，下一趟守護還沒跑：幾分鐘內不得擋；看板一直不跟上照擋。"""
        hub = self.lost()
        hub.finish(1, "cancelled", hours=4)
        hub.cannot_get_a_machine(1)
        self.passes(hub, 4.3)
        self.blocked(hub, 4.6, "看板的證據是舊的")

    def test_a_long_wait_for_a_machine_is_said_every_time(self):
        """S19 P2-6：連續十天領不到機器，擋 0 次也不出聲。不擋（擋了也變不出機器），但要點名。"""
        hub = self.lost()
        for hours in range(2, 32, 3):
            hub.finish(1, "cancelled", hours=hours - 1)
            hub.cannot_get_a_machine(1)
            tick(hub, hours)
            rc, out = gate(hub, hours + 0.1)
            self.assertEqual((rc, "排不到機器已" in out), (0, hours > 24), f"{hours} 小時：{out}")


class WithCandidate(Printed):
    """候選提交（合入、推送時判的那一個）住真的 git 夾。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ci_gate_rename_repo_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("base")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t.example",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    def commit(self, message):
        with (self.root / "a.py").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write("x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def ask(self, hub, hours, tip):
        return gate(hub, hours, "--tree", str(self.root), "--tip", tip, "--base", self.base)


class TestRenames(WithCandidate):
    """紅的 job 或步驟改名、搬到別支 workflow、整支 workflow 起不來：修紅提交先在候選上驗過才放行，
    上 main 後看板自己結案。"""

    def fixed_by(self, hub, line, shape, log=PASSED, file="ci.yml"):
        """提交訊息帶 `line` 的修紅：候選上的 run 長 `shape`、印 `log` ⇒ 放行；落到 main 跑綠 ⇒ 結
        案。回候選判決的輸出。"""
        tip = self.commit(f"fix\n\n{line}")
        rows = {"sha": tip, "file": file}
        hub.rows.append(green(70, age_h=-3.2, branch="ci-preflight/x", **rows))
        hub.shape[70], hub.said[70] = shape, log
        rc, out = self.ask(hub, 3.5, tip)
        if rc:
            return rc, out
        self.assertIn("fixing=#", out)
        hub.line.append(tip)
        hub.commits[tip] = (f"fix\n\n{line}", ("src/a.py",))
        hub.rows.append(green(71, age_h=-4, **rows))
        hub.shape[71], hub.said[71] = shape, log
        if file != "ci.yml":  # 原本那支 workflow 還在，只是少了那個 job
            hub.rows.append(green(72, sha=tip, age_h=-4))
            hub.shape[72] = [("rest", "success", "x")]
        tick(hub, 5)
        self.passes(hub, 5.1)
        return rc, out

    def renamed(self, shape, log=PASSED, before=None, said=FAILED):
        """紅的是 `before`；之後 main 上改成 `shape`，綠了但對不上原名。"""
        hub = grown(red(1), green(50))
        hub.shape |= {1: before or [("unit", "failure", "tests")], 50: shape}
        hub.said |= {1: said, 50: log}
        for hours in (0, 3):
            tick(hub, hours)
        return hub

    def test_an_old_green_job_cannot_stand_in_for_the_red_one(self):
        """S19 P2-3：刪掉紅的 job，謊報它改名成本來就一直綠的那支（步驟、別支 workflow 同）。"""
        lint = [("lint", "success", "ruff")]
        hub = self.renamed(lint, before=[("build", "failure", "compile"), *lint],
                           said="##[error]boom\n", log="ok\n")
        self.blocked(hub, 3.1, "沒有「build」這支 job")
        issue = items(hub)[1].evidence.issue
        rc, out = self.fixed_by(hub, f"CI-Fix: #{issue} build => lint", lint, log="ok\n")
        self.assertEqual((rc, "新名在紅的那次就有了" in out), (1, True), out)

    def test_a_job_already_in_the_other_workflow_is_not_a_move(self):
        flow = base64.b64encode(b"jobs:\n  lint:\n    name: quick lint\n").decode()
        want = proof.Want(A, frozenset({"build"}), was=lambda: [])
        for new, fake in (("other.yml:lint", True), ("other.yml:quick lint", True),
                          ("other.yml:build", False)):
            got = proof._impostors(want, {"build": new}, lambda _a: (0, json.dumps(
                {"content": flow}), ""))
            self.assertEqual(got, {"build"} if fake else set(), new)

    def test_a_renamed_job(self):
        shape = [("lint", "success", "x"), ("unit-new", "success", "tests")]
        hub = self.renamed(shape, before=[("lint", "failure", "x"), ("unit", "failure", "tests")])
        way = self.blocked(hub, 3.1, "沒有「unit」這支 job")
        self.assertEqual(len(way), 1, "只印真的不見的那支；還在的那支寫了會被拒")
        bad = way[0].replace("unit", "lint").replace("<新名>", "lint2")
        rc, out = self.fixed_by(hub, bad, shape)
        self.assertEqual(rc, 1)
        self.assertIn("但它還在", out)
        hub.rows.pop()
        self.assertEqual(self.fixed_by(hub, way[0].replace("<新名>", "unit-new"), shape)[0], 0)

    def test_a_renamed_job_must_still_list_the_test(self):
        shape = [("unit-new", "success", "tests")]
        hub = self.renamed(shape)
        way = self.blocked(hub, 3.1, "沒有「unit」這支 job")
        rc, out = self.fixed_by(hub, way[0].replace("<新名>", "unit-new"), shape, log="ok\n")
        self.assertEqual(rc, 1)
        self.assertIn("沒有逐支列出測試", out)

    def test_a_job_moved_to_another_workflow(self):
        hub = self.renamed([("rest", "success", "x")])
        way = self.blocked(hub, 3.1, "沒有「unit」這支 job")
        moved = way[0].replace("<新名>", "other.yml:unit")
        self.assertEqual(
            self.fixed_by(hub, moved, [("unit", "success", "tests")], file="other.yml")[0], 0)
        self.assertEqual(items(hub)[1].evidence.fix.run_id, 71, "證明是搬去的那支")

    def test_the_moved_job_may_turn_green_later_than_the_old_workflow(self):
        hub = self.renamed([("rest", "success", "x")])
        number = items(hub)[1].evidence.issue
        hub.line.append(D)
        hub.commits[D] = (f"CI-Fix: #{number} unit => other.yml:unit", ("src/a.py",))
        hub.rows.append(green(72, sha=D, age_h=-4))
        hub.shape[72] = [("rest", "success", "x")]
        self.assertIn("還沒有綠", tick(hub, 5)[1].evidence.fix_gap)
        hub.rows.append(green(73, sha=D, age_h=-4, file="other.yml"))
        hub.said[73] = PASSED
        self.assertIs(tick(hub, 6)[1].state, State.FIXED)

    def test_a_job_whose_whole_workflow_is_gone(self):
        """原本那支 workflow 檔刪了，main 上不會再有它的綠：用判定寫明搬去哪。"""
        hub = grown(red(1), green(60, file="other.yml"))
        hub.said[60] = PASSED
        for hours in (0, 3):
            tick(hub, hours)
        number = str(items(hub)[1].evidence.issue)
        rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof", C)
        self.assertEqual(rc, 1)
        self.assertIn("job=<舊> => <新>", out)
        rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof",
                      f"{C} job=unit => other.yml:unit")
        self.assertEqual(rc, 0, out)
        self.passes(hub, 3.2)

    def test_a_renamed_step(self):
        before = [("unit", "failure", "compile"), ("two", "failure", "link")]
        after = [("unit", "success", "build"), ("two", "success", "link v2")]
        said = "boom\n##[error]Process completed with exit code 1.\n"
        hub = self.renamed(after, before=before, said=said)
        way = self.blocked(hub, 3.1, "沒有在綠 job 裡成功")
        self.assertEqual(len(way), 3, "兩個步驟各一行宣告，加一道判定")
        new = {"compile": "build", "link": "link v2"}

        def fill(text):
            for old, now in new.items():
                text = text.replace(f"{old} => <新名>", f"{old} => {now}")
            return text
        self.assertEqual(self.fixed_by(hub, "\n".join(map(fill, way[:2])), after)[0], 0)
        hub = self.renamed(after, before=before, said=said)
        self.assertEqual(run_as_printed(self, hub, 3.2, fill(way[2]), 修復提交=C), 0)
        self.passes(hub, 3.3)

    SPLIT = [("smoke", "success", "gate"), ("分片 (1)", "success", "tests v2"),
             ("分片 (2)", "success", "tests v2")]

    def split(self, after, before=None):
        """紅在 smoke 的 `tests` 步驟、log 沒有測試名；之後 main 長成 `after`。回判定的結果。"""
        hub = self.renamed(after, before=before or [("smoke", "failure", "tests")],
                           said="boom\n##[error]Process completed with exit code 1.\n", log="ok\n")
        return cli(hub, at(3.1), "--board-verdict", str(items(hub)[1].evidence.issue), "rooted",
                   "--proof", f"{C} step=tests => tests v2")

    def test_a_step_split_out_into_new_jobs(self):
        """三支流程的根層測試步驟搬進後來才有的分片 job，111 筆舊紅因此收不了案。"""
        rc, out = self.split(self.SPLIT)
        self.assertEqual(rc, 0, out)

    def test_a_step_that_merely_shows_up_elsewhere_closes_nothing_by_itself(self):
        """獨立 QA s48 P3-2：原 job 拿掉步驟、不相干的新 job 有同名步驟，沒人宣告就不算搬家。"""
        after = [("smoke", "success", "gate"), ("別的 job", "success", "tests")]
        hub = self.renamed(after, before=[("smoke", "failure", "tests")],
                           said="boom\n##[error]Process completed with exit code 1.\n", log="ok\n")
        hub.commits[C] = ("ci: x", (".github/workflows/ci.yml",))  # 動到那支 workflow＝相關的提交
        hub.rows.append(green(51, age_h=-3.05))
        hub.shape[51], hub.said[51] = after, "ok\n"
        got = tick(hub, 4)[1]
        self.assertEqual((got.state, got.evidence.gap_run), (State.FIXING, 51))
        rc, out = cli(hub, at(4.1), "--board-verdict", str(items(hub)[1].evidence.issue), "rooted",
                      "--proof", f"{C} step=tests")
        self.assertEqual(rc, 0, out)

    def test_only_the_steps_the_judge_names_may_have_moved(self):
        """獨立 QA s50：兩個步驟都不在原 job 了，只指名一個，另一個的同名步驟不能跟著算。"""
        before = [("one", "failure", "compile"), ("two", "failure", "link")]
        after = [("one", "success", "x"), ("two", "success", "x"),
                 ("別的 job", "success", "compile"), ("另一個 job", "success", "link")]
        for named, want in (("step=compile", 1), ("step=compile step=link", 0)):
            hub = self.renamed(after, before=before, log="ok\n",
                               said="boom\n##[error]Process completed with exit code 1.\n")
            rc, out = cli(hub, at(3.1), "--board-verdict", str(items(hub)[1].evidence.issue),
                          "rooted", "--proof", f"{C} {named}")
            self.assertEqual(rc, want, (named, out))

    def test_a_split_out_step_needs_every_new_job_green_on_the_same_platform(self):
        smoke, one, two = self.SPLIT
        for why, after, before in (
                ("有一片沒綠", [smoke, one, ("分片 (2)", "cancelled", "tests v2")], None),
                ("名字被截成一樣的前一片沒綠",
                 [smoke, ("分片", "cancelled", "tests v2"), ("分片", "success", "tests v2")], None),
                ("有一片整支略過", [smoke, one, ("分片 (2)", "skipped", "")], None),
                ("換了平台", [smoke, (*one, "windows-latest"), (*two, "windows-latest")], None),
                ("那組 job 本來就在", self.SPLIT,
                 [("smoke", "failure", "tests"), ("分片 (1)", "success", "x")])):
            with self.subTest(why):
                rc, out = self.split(after, before)
                self.assertEqual((rc, "沒有在綠 job 裡成功" in out), (1, True), out)

    def test_a_replaced_test_does_not_excuse_the_others_in_the_group(self):
        """群裡只有一支改名：換那一支，別支照原名要列名通過。"""
        now = "test_x.T.test_two_v2"
        ours, both_ran = "unit/test_x.py", f"PASSED {NAME}\nPASSED {now}\n"
        for log, file, want in ((both_ran, ours, 0), (f"PASSED {now}\n", ours, 1),
                                (f"PASSED {NAME}\n", ours, 1), (both_ran, "src/a.py", 1)):
            both = f"===== FAIL: {NAME} =====\n===== FAIL: {OTHER} =====\n##[error]x\n"
            hub = self.renamed([("unit", "success", "tests")], said=both, log=log)
            hub.commits[C] = ("fix", (file,))
            rc, out = cli(hub, at(3.1), "--board-verdict", str(items(hub)[1].evidence.issue),
                          "rooted", "--proof", f"{C} test={OTHER} => {now}")
            self.assertEqual(rc, want, (log, file, out))

    def test_a_replacement_cannot_be_smuggled_past_the_repair_commit(self):
        """獨立 QA s48 P2-1、P2-2：再寫一條改名就躲過「替代測試要在修復提交裡」；舊名打錯也收。"""
        now = "test_x.T.test_two_v2"
        both = f"===== FAIL: {NAME} =====\n===== FAIL: {OTHER} =====\n##[error]x\n"
        hub = self.renamed([("unit", "success", "tests")], said=both,
                           log=f"PASSED {NAME}\nPASSED {now}\n")
        hub.commits[C] = ("fix", ("src/a.py",))
        swap, number = f"test={OTHER} => {now}", str(items(hub)[1].evidence.issue)
        for more, word in ((f"{swap}", "不在修復提交"),
                           (f"{swap} test={now} => {now}", "不是這群"),
                           (f"{swap} step={now} => x", "不在修復提交"),
                           (f"{swap} test={NAME}", "不能混用"),
                           (f"test=test_z.T.a => {NAME}", "不是這群"),
                           (f"test={NAME}", "不是替代測試")):
            rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof",
                          f"{C} {more}")
            self.assertEqual((rc, word in out), (1, True), (more, out))

    def test_a_weekly_job_is_proven_by_the_run_the_judge_names(self):
        """夜間 job 每週才跑一次，最近幾支綠都是推送觸發的、沒有它：判定時指明那一支。"""
        hub = self.renamed([("smoke", "success", "x")], before=[("nightly", "failure", "tests")],
                           said="boom\n##[error]x\n", log="ok\n")
        hub.rows += [green(49, age_h=2, event="schedule"),
                     *(green(60 + n, age_h=0.9 - n / 100) for n in range(9))]
        hub.shape |= {49: [("nightly", "success", "tests")],
                      **{60 + n: [("smoke", "success", "x")] for n in range(9)}}
        hub.said |= {n: "ok\n" for n in (49, *range(60, 69))}
        number = str(items(hub)[1].evidence.issue)
        for told, want in (("", 1), (" run=60", 1), (" run=49", 0)):
            rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof",
                          f"{C}{told} step=tests")
            self.assertEqual(rc, want, (told, out))

    def test_jobs_that_never_share_a_run_are_proven_by_two_runs_together(self):
        """紅的那次夜間 job 與推送才跑的 job 都壞了，沒有一支綠同時有兩者。"""
        hub = self.renamed([("smoke", "success", "x")],
                           before=[("nightly", "failure", "tests"), ("smoke", "failure", "x")],
                           said="boom\n##[error]x\n", log="ok\n")
        hub.rows += [green(49, age_h=2, event="schedule"), green(48, age_h=2, branch="work")]
        hub.shape[49] = [("nightly", "success", "tests"), ("smoke", "skipped", "")]
        hub.said[49] = "ok\n"
        number = str(items(hub)[1].evidence.issue)
        for told, want in (("49", 1), ("50", 1), ("49,50,48", 1), ("49,50", 0)):  # 48 不在 main 上
            rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof",
                          f"{C} run={told} step=tests step=x")
            self.assertEqual(rc, want, (told, out))
        self.assertIn("run:50+49/step", json.dumps(B.load(hub).verdicts))

    def test_a_workflow_that_never_started(self):
        """S9 P1-2(b)：語法壞、一支 job 都沒有。修正提交過不了守衛，判定又要先上 main，互相卡死。"""
        hub = grown(red(1, "startup_failure"))
        hub.shape[1] = []
        for hours in (0, 3):
            tick(hub, hours)
        way = self.blocked(hub, 3.1, "尚未修好")
        half = [("unit", "success", "x"), ("two", "failure", "x")]
        self.assertEqual(self.fixed_by(hub, way[0], half)[0], 1, "整支都綠才算")
        hub.rows.pop()
        self.assertEqual(self.fixed_by(hub, way[0], [("any", "success", "x")])[0], 0)

    def test_same_named_shards_must_all_be_green(self):
        """GitHub 把長 job 名截成一樣：以前只看最後一支，另一片紅會被蓋掉。"""
        name = "Windows tests（很長的名字..."
        hub = self.renamed([("rest", "success", "x")], before=[(name, "failure", "tests")])
        number = items(hub)[1].evidence.issue
        for other, rc in (("failure", 1), ("success", 0)):
            shape = [(name, other, "tests"), (name, "success", "tests")]
            self.assertEqual(self.fixed_by(hub, f"CI-Fix: #{number}", shape)[0], rc)
            hub.rows = [r for r in hub.rows if r["id"] != 70 or not rc]


class TestShards(Printed):
    """S9 P2-4 真例 48076564154：測試換了一片跑，只看同名那片就永遠證明不了。"""

    def shards(self, name=NAME, other="success"):
        hub = grown(red(1), green(50))
        jobs = [f"mac 分片 ({n})" for n in (1, 2, 3)]
        hub.shape = {1: [(jobs[2], "failure", "tests")],
                     50: [(jobs[0], "success", "tests"), (jobs[1], other, "tests"),
                          (jobs[2], "success", "tests"), ("smoke", "success", "x")]}
        hub.said = {1: f"===== FAIL: {name} =====\n##[error]x\n",
                    50: [f"PASSED {name}\n", "ok\n", f"PASSED {OTHER}\n", "ok\n"]}
        return hub

    def test_a_test_that_moved_to_another_shard(self):
        for name in (NAME, "tests/test_x.py::test_one"):
            got = tick(self.shards(name), 0)[1]
            self.assertIs(got.state, State.FIXED, got.reason)
            self.assertEqual(got.evidence.fix.tests, "proven")

    def test_the_whole_family_must_be_green(self):
        """紅的那片綠了、別片沒跑完：測試可能就在那一片。"""
        self.assertIsNone(tick(self.shards(other="cancelled"), 0)[1].evidence.fix)

    def test_a_root_test_may_run_in_another_job_of_the_same_run(self):
        """根層測試只有一套跑測工具會印，搬到別支 job 也認得；pytest 名各 job 不同套，不借。"""
        node = "tests/test_x.py::test_one"
        for failed, log, want in ((NAME, f"PASSED {NAME}\n", State.FIXED),
                                  (node, f"PASSED {node}\n", State.FIXING)):
            hub = grown(red(1), green(50))
            hub.shape = {1: [("smoke", "failure", "tests")],
                         50: [("smoke", "success", "x"), ("分片", "success", "tests")]}
            hub.said = {1: f"===== FAIL: {failed} =====\n##[error]x\n", 50: ["ok\n", log]}
            self.assertIs(tick(hub, 0)[1].state, want, failed)


FORK = {"head_repository": {"full_name": "someone/fork"}, "repository": {"full_name": "o/r"}}


class TestForeignPr(Printed):
    """S9 P1-2(a)：外人的 PR 不擋 main，但每次都點名；自家分支的 PR 照擋。"""

    def test_waiting_then_red_then_closed(self):
        hub = grown({**red(1, "action_required", event="pull_request", branch="patch-1", sha=E),
                     **FORK})
        hub.shape[1], hub.open_prs = [], {"patch-1"}
        for hours in (0, 3, 24 * 10):
            got = tick(hub, hours)[1]
            self.assertEqual((got.state, got.owner), (State.BLOCKED, "helmsman"))
            rc, out = gate(hub, hours + 0.1)
            self.assertEqual(rc, 0, out)
            self.assertIn("run 1（ci）是外部 PR（someone/fork:patch-1）", out)
            self.assertIn("等掌舵者核准或關掉 PR", out)
        hub.finish(1, "failure", hours=241)
        tick(hub, 242)
        rc, out = gate(hub, 245)
        self.assertEqual((rc, "由對方修或關掉 PR" in out), (0, True), out)
        self.assertEqual([i for i in hub.issues if i["title"] != B.TITLE], [], "不立單、不派修")
        self.assertFalse([c for c in hub.calls if "rerun" in " ".join(c)])
        hub.open_prs = set()
        self.assertEqual(tick(hub, 246)[1].reason, "never_landed")
        self.passes(hub, 246.1)

    def test_a_fork_the_board_has_not_seen_or_that_is_gone(self):
        for source in (FORK, {**FORK, "head_repository": None}):
            hub = grown()
            tick(hub, 0)
            hub.rows.append({**red(1, event="pull_request", age_h=0, sha=E), **source})
            rc, out = gate(hub, 5)
            self.assertEqual((rc, "是外部 PR" in out), (0, True), out)

    def test_a_pr_from_our_own_branch_still_blocks(self):
        own = {**FORK, "head_repository": {"full_name": "O/R"}}
        hub = grown({**red(1, event="pull_request", branch="work", sha=E), **own})
        hub.open_prs = {"work"}
        for hours in (0, 3):
            tick(hub, hours)
        self.blocked(hub, 3.1, "尚未修好")


class TestVerdictCountsAtOnce(Printed):
    """主控 2026-12-25 實況：判完根治、本機重判還是被同一筆推回，要等守護歸檔。"""

    def judged(self):
        hub = grown(red(1), green())
        hub.said[50] = "ok\n"
        for hours in (0, 3):
            tick(hub, hours)
        self.blocked(hub, 3.1, "證明不了修好了")
        hub.said[50] = PASSED
        return hub, str(items(hub)[1].evidence.issue)

    def judge(self, hub, number, verdict="rooted", proof=C, hours=3.2):
        return cli(hub, at(hours), "--board-verdict", number, verdict, "--proof", proof)[0]

    def test_every_local_reader_agrees_without_waiting_for_the_guard(self):
        hub, number = self.judged()
        self.assertEqual(cli(hub, at(3.1), "--group-status", number)[0], 1)
        self.assertEqual(self.judge(hub, number), 0)
        self.passes(hub, 3.25)
        self.assertEqual(cli(hub, at(3.3), "--group-status", number)[0], 0)
        self.assertIn("archived=1", cli(hub, at(3.3), "--board")[1])
        self.assertIsNot(items(hub)[1].state, State.ARCHIVED, "歸檔仍由守護做")
        with mock.patch.object(local, "_sync_backlog", return_value=([], [])) as asked, \
                mock.patch.object(local.repair, "dispatch_one", side_effect=AssertionError,
                                  create=True), contextlib.suppress(Exception):
            local.dispatch(B.load(hub), root=ROOT, run=hub, now=at(3.3), deps=object())
        self.assertIs(asked.call_args.args[0].items[0].state, State.ARCHIVED, "剛判過的不再派修")
        self.assertIs(tick(hub, 4)[1].state, State.ARCHIVED)
        self.passes(hub, 4.1)

    def test_a_refused_verdict_changes_nothing(self):
        hub, number = self.judged()
        hub.said[50] = "ok\n"
        self.assertEqual(self.judge(hub, number), 1)
        self.assertEqual(B.load(hub).verdicts, [])
        self.blocked(hub, 3.3, "證明不了修好了")

    def test_a_withdrawn_verdict_blocks_again(self):
        hub, number = self.judged()
        self.assertEqual(self.judge(hub, number), 0)
        self.assertEqual(self.judge(hub, number, "open", "又壞了一次", 3.3), 0)
        self.blocked(hub, 3.4, "證明不了修好了")

    def test_a_new_red_after_the_verdict_blocks_again(self):
        """判定之後同一群又紅：復發，連判過的那筆也不再算，守護隨後撤掉判定。"""
        hub, number = self.judged()
        self.assertEqual(self.judge(hub, number), 0)
        self.passes(hub, 3.3)
        hub.rows.append(red(2, sha=C, age_h=-4))
        hub.reject_issue = "list"
        go(hub, now=at(4.1))     # 看板看到新紅，這趟卻讀不到 Issue：判定還沒撤
        self.assertEqual(len(B.load(hub).verdicts), 1)
        self.assertIn("run 1（", gate(hub, 4.2)[1])
        hub.reject_issue = ""
        for hours in (4.5, 7):
            tick(hub, hours)
        self.assertEqual(B.load(hub).verdicts, [])
        self.assertIn("blocked=2 ", gate(hub, 7.1)[1])

    def test_a_red_the_verdict_never_looked_at_is_not_covered(self):
        """判定時看板還沒列到的舊紅：建立得比判定早，但查不到它含不含修復提交。"""
        hub, number = self.judged()
        hub.rows.append(red(2, age_h=-1))
        self.assertEqual(self.judge(hub, number), 0)
        hub.unreadable = {f"/compare/{C}"}
        for hours in (3.4, 6):
            go(hub, now=at(hours))
        out = gate(hub, 6.1)[1]
        self.assertIn("excused=1 blocked=1 ", out)
        self.assertIn("run 2（", out)

    def test_an_unreadable_board_is_never_taken_for_judged(self):
        hub, number = self.judged()
        self.assertEqual(self.judge(hub, number), 0)
        hub.unreadable = {"/git/"}
        real = hub.__class__.__call__

        def down(this, argv):
            if any("/git/" in a for a in argv):
                return 1, "", "gh: Server Error (HTTP 502)"
            return real(this, argv)
        with mock.patch.object(Site, "__call__", down):
            self.assertEqual(gate(hub, 3.3)[0], 3)
            self.assertEqual(self.judge(hub, number, hours=3.3), 3)

    def test_two_writers_do_not_lose_the_verdict(self):
        """判定寫進看板時守護剛好也在寫：重讀再寫，不蓋掉別人的。"""
        hub, number = self.judged()
        real, raced = B.save, []

        def save(state, run):
            if not raced:
                raced.append(1)
                tick_one(run=lambda argv: hub(argv), now=at(3.15), dry_run=False,
                         say=lambda _text: None)
            return real(state, run)
        with mock.patch.object(verdicts.board_mod, "save", save):
            self.assertEqual(self.judge(hub, number), 0)
        state = B.load(hub)
        self.assertEqual((len(state.verdicts), state.generated_at), (1, at(3.15)))


class TestForgedIssue(Printed):
    """S9 P2-9：以前有寫入權的人手改 Issue 內文第二行就算根治。"""

    def test_editing_the_issue_roots_nothing(self):
        for when in (at(-60), at(3)):  # 倒填成守衛接手前，也只換到重驗一次
            hub = grown(red(1), green())
            hub.said[50] = "ok\n"
            for hours in (0, 2.5):
                tick(hub, hours)
            card = next(i for i in hub.issues if i["title"] != B.TITLE)
            mark, rest = card["body"].split("\n", 1)
            card["labels"].append("verdict:rooted")
            card["body"] = (f"{mark}\n<!-- ci-rooted:{C} {when.isoformat()} run:50/tests:1 -->\n"
                            f"{rest}")
            for hours in (3, 4):
                self.assertIsNot(tick(hub, hours)[1].state, State.ARCHIVED)
                self.blocked(hub, hours + 0.1, "證明不了修好了")


class TestRootedProof(Printed):
    def test_the_green_must_be_newer_than_every_red_in_the_group(self):
        """S9 存活突變：`run=` 指到比最新的紅還早的綠，那時還沒壞。"""
        hub = grown(red(1, age_h=9), red(2, age_h=4), green(60, age_h=6, file="other.yml"),
                    green(50, age_h=2))
        hub.said = {40: PASSED, 60: PASSED, 50: "ok\n"}
        for hours in (0, 3):
            tick(hub, hours)
        number = str(items(hub)[1].evidence.issue)
        rc, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof", f"{C} run=60")
        self.assertEqual(rc, 1)
        self.assertIn("run 60 不是修復提交之後、晚於群內最新紅的 main 綠", out)
        hub.find(60)["created_at"] = at(-3).isoformat()
        self.assertEqual(cli(hub, at(3.2), "--board-verdict", number, "rooted", "--proof",
                             f"{C} run=60")[0], 0)

    def test_the_same_way_is_printed_once_per_group(self):
        hub = grown(red(1), red(2, age_h=2.5))
        for hours in (0, 3):
            tick(hub, hours)
        self.assertEqual(gate(hub, 3.1)[1].count("出路："), 1)

    def test_reds_of_the_retired_workflow_are_not_sent_by_hand(self):
        hub = grown(red(1, event="workflow_dispatch", file="ci-red-relay.yml"))
        got = tick(hub, 0)[1]
        got = replace(got, run=replace(got.run, workflow="ci-red-relay"))
        self.assertEqual(exits.dispatch(got), "")

class TestOnlyTheSamePlatformCounts(Printed):
    """S27c 規則一：在哪個平台紅就要那個平台的證據，自動結案也一樣。"""

    def world(self, red_shape, red_log, green_shape, green_log, *, file=MAC):
        hub = grown(red(1, age_h=5, file=file), green(50, file=file))
        hub.shape |= {1: red_shape, 50: green_shape}
        hub.said |= {1: red_log, 50: green_log}
        for hours in (0, 0.3):
            tick(hub, hours)
        return hub

    def test_a_job_that_changed_platform_under_the_same_name_is_not_green(self):
        bad = f"FAILED {CASE} - assert 0\n##[error]Process completed with exit code 1.\n"
        for label, rc in (("ubuntu-latest", 1), ("windows-latest", 1), ("macos-15-intel", 0)):
            with self.subTest(label):
                hub = self.world([("unit", "failure", "tests")], bad,
                                 [("unit", "success", "tests", label)], f"PASSED {CASE}\n")
                self.assertEqual(gate(hub, 3)[0], rc)

    def test_the_root_suite_is_not_borrowed_from_another_platform(self):
        mac = [("unit", "failure", "tests")]
        both = [("unit", "success", "tests"), ("lin", "success", "tests", "ubuntu-latest")]
        hub = self.world(mac, FAILED, both, ["ok\n", PASSED])
        self.assertEqual(gate(hub, 3)[0], 1)
        two = [("unit", "success", "tests"), ("m2", "success", "tests", "macos-15")]
        hub = self.world(mac, FAILED, two, ["ok\n", PASSED])
        self.assertEqual(gate(hub, 3)[0], 0)

    def test_red_on_two_platforms_needs_each_of_them(self):
        bad = f"FAILED {CASE} - assert 0\n##[error]Process completed with exit code 1.\n"
        red_shape = [("mac", "failure", "tests", "macos-latest"),
                     ("lin", "failure", "tests", "ubuntu-latest")]
        done = [(n, "success", s, label) for n, _c, s, label in red_shape]
        ok = f"PASSED {CASE}\n"
        for mine, rc in (("1 passed, 1 deselected in 0.1s\n", 1), (ok, 0)):
            with self.subTest(rc=rc):
                hub = self.world(red_shape, [bad, bad], done, [mine, ok], file=LNX)
                self.assertEqual(gate(hub, 3)[0], rc)

    def test_a_red_without_a_test_name_does_not_move_platforms_either(self):
        bad = "error: build broke\n##[error]Process completed with exit code 2.\n"
        for label, rc in (("ubuntu-latest", 1), ("macos-15-intel", 0)):
            with self.subTest(label):
                hub = grown(red(1, age_h=5, file=MAC), green(50, file=MAC))
                hub.shape |= {50: [("unit", "success", "tests", label)]}
                hub.said |= {1: bad, 50: "ok\n"}
                hub.commits[C] = ("fix", (f".github/workflows/{MAC}",))
                for hours in (0, 0.3):
                    tick(hub, hours)
                self.assertEqual(gate(hub, 3)[0], rc)

    def test_each_platform_answers_for_its_own_names_only(self):
        other = "tests/test_a.py::test_y"
        red_shape = [("mac", "failure", "tests", "macos-latest"),
                     ("lin", "failure", "tests", "ubuntu-latest")]
        done = [(n, "success", s, label) for n, _c, s, label in red_shape]
        end = "##[error]Process completed with exit code 1.\n"
        hub = self.world(red_shape, [f"FAILED {CASE} - x\n{end}", f"FAILED {other} - x\n{end}"],
                         done, [f"PASSED {CASE}\n", f"PASSED {other}\n"], file=LNX)
        self.assertEqual(gate(hub, 3)[0], 0)

    def test_a_verdict_does_not_borrow_the_root_suite_across_platforms(self):
        both = [("unit", "success", "tests"), ("lin", "success", "tests", "ubuntu-latest")]
        hub = self.world([("unit", "failure", "tests")], FAILED, both, ["ok\n", PASSED])
        hub.rows.append(green(60, file=LNX))
        hub.said[60] = "ok\n"
        hub.commits[C] = ("fix", ("tools/tests/test_x.py",))
        rc, out = cli(hub, at(3.1), "--board-verdict", str(items(hub)[1].evidence.issue),
                      "rooted", "--proof", f"{C} run=60")
        self.assertEqual(rc, 1, out)


class TestMergedIntoAnExistingJob(Printed):
    """S24 P2-C：紅的 job 併進本來就有的 job。同平台而且逐支列名通過才算；別的不算。"""

    BAD = f"===== FAIL: {NAME} =====\n##[error]Process completed with exit code 1.\n"
    NB = "error: build broke\n##[error]Process completed with exit code 2.\n"

    def world(self, lint_label, *, red_log=BAD, lint_log=PASSED):
        hub = grown(red(1, age_h=4, attempt=2, file=MAC))
        hub.shape[1] = [("unit", "failure", "tests"), ("lint", "success", "ruff", lint_label)]
        hub.said[1] = [red_log, "ok\n"]
        for hours in (0, 0.3, 0.6):
            tick(hub, hours)
        issue = items(hub)[1].evidence.issue
        hub.commits[C] = (f"ci: x\n\nCI-Fix: #{issue} unit => lint", (".github/workflows/ci.yml",))
        hub.rows.append(green(50, age_h=-1, file=MAC))
        hub.shape[50] = [("lint", "success", "tests", lint_label)]
        hub.said[50] = lint_log
        tick(hub, 2.5)
        return hub, str(issue)

    def test_same_platform_and_listed_is_accepted(self):
        hub, _issue = self.world("macos-latest")
        self.passes(hub, 3)

    def test_folded_into_a_job_on_another_platform_is_refused(self):
        hub, _issue = self.world("ubuntu-latest")
        self.blocked(hub, 3, "證明不了修好了")

    def test_same_platform_without_the_test_listed_is_refused(self):
        hub, _issue = self.world("macos-latest", lint_log="ok\n")
        self.blocked(hub, 3, "證明不了修好了")

    def test_without_a_test_name_an_existing_job_is_still_an_impostor(self):
        hub, _issue = self.world("macos-latest", red_log=self.NB, lint_log="ok\n")
        self.blocked(hub, 3, "證明不了修好了")


class TestAFileThatWouldNotLoad(Printed):
    """S24 P2-D：整個檔載入失敗的紅（紅名只有檔名），篩選過的步驟永遠列不出它；同一步驟、同一指令
    成功就算修好，但修到變少的要有人下判定。"""

    PATH, FLOW_PATH = "AutoClaude/tests/test_a.py", ".github/workflows/ci.yml"
    BROKEN = "import nosuch\n\ndef test_a():\n    pass\n\ndef test_b():\n    pass\n"
    FIXED = BROKEN.replace("import nosuch\n\n", "")
    RED = ("ERROR tests/test_a.py - ModuleNotFoundError\n"
           "##[error]Process completed with exit code 1.\n")
    QUIET = "PASSED tests/test_b.py::test_y\n"

    def world(self, *, fixed=FIXED, broken=BROKEN, log=QUIET, flow=None, green_flow=None, **more):
        hub = grown(red(1, age_h=5), green(50))
        hub.said |= {1: self.RED, 50: log}
        hub.files |= {(self.PATH, A): broken, (self.PATH, C): fixed}
        if flow:
            hub.files[self.FLOW_PATH] = flow
        if green_flow:
            hub.files[(self.FLOW_PATH, C)] = green_flow
        hub.shape |= more.get("shape", {})
        hub.commits[C] = ("fix: load", (self.PATH,))
        for hours in (0, 0.3):
            tick(hub, hours)
        return hub

    def test_the_filtered_step_succeeding_again_counts_even_hours_later(self):
        self.passes(self.world(), 3)

    def test_a_changed_command_is_not_waved_through(self):
        changed = FLOW.replace("tests -q", "tests -q --ignore=tests/test_a.py")
        for what, more in (("加了 --ignore", {"green_flow": changed}),
                           ("看不到 pytest", {"flow": FLOW.replace("python -m pytest", "make")})):
            with self.subTest(what):
                self.blocked(self.world(**more), 3, "證明不了修好了")

    def test_swapping_one_test_does_not_move_the_yardstick_of_the_others(self):
        """獨立 QA s48 P2-2：換掉一支之後，載入失敗的那支改拿修復提交比指令，加了 --ignore 也收。"""
        changed = FLOW.replace("tests -q", "tests -q --ignore=tests/test_a.py")
        renamed = "tests/test_b.py::test_new"
        hub = self.world(green_flow=changed, log=f"{self.QUIET}PASSED {renamed}\n")
        hub.said[1] = f"FAILED tests/test_b.py::test_old - x\n{self.RED}"
        hub.rows[1].update(run_attempt=3)
        hub.commits[C] = ("fix", (self.PATH, "AutoClaude/tests/test_b.py"))
        tick(hub, 0.6)
        self.assertEqual(len(items(hub)[1].evidence.failed_tests), 2)
        rc, out = cli(hub, at(3), "--board-verdict", str(items(hub)[1].evidence.issue), "rooted",
                      "--proof", f"{C} test=tests/test_b.py::test_old => {renamed}")
        self.assertEqual((rc, "tests/test_a.py" in out), (1, True), out)

    def test_naming_the_red_test_itself_is_not_a_replacement(self):
        """獨立 QA s50：把原紅名寫進 `test=`，比對基準就換成修復提交，加了 --ignore 也收。"""
        changed = FLOW.replace("tests -q", "tests -q --ignore=tests/test_a.py")
        hub = self.world(green_flow=changed)
        rc, out = cli(hub, at(3), "--board-verdict", str(items(hub)[1].evidence.issue), "rooted",
                      "--proof", f"{C} test=tests/test_a.py")
        self.assertEqual((rc, "不是替代測試" in out), (1, True), out)

    def test_the_step_must_succeed_on_the_same_platform(self):
        for shape in ([("unit", "success", "lint")],
                      [("unit", "success", "tests", "macos-latest")]):
            with self.subTest(shape=shape):
                self.blocked(self.world(shape={50: shape}), 3, "證明不了修好了")

    def test_a_file_that_is_gone_or_skipped_is_not_fixed(self):
        for what, more in (("整檔刪掉", {"fixed": None}),
                           ("整檔略過", {"log": "SKIPPED tests/test_a.py - Skipped: 先略過\n"}),
                           ("合併格式", {"log": "SKIPPED [1] tests/test_a.py:1: 先略過\n"})):
            with self.subTest(what):
                self.blocked(self.world(**more), 3, "證明不了修好了")

    def test_fewer_tests_than_before_needs_a_verdict_that_records_them(self):
        kept = "def test_a():\n    pass\n"
        marked = kept + "\n@pytest.mark.skip\ndef test_b():\n    pass\n"
        klass = "@unittest.skip('x')\nclass T:\n    def test_b(self):\n        pass\n" + kept
        for what, more in (("刪掉", {"fixed": kept}), ("標略過", {"fixed": marked}),
                           ("標略過、紅的是語法錯誤", {
                               "fixed": marked, "broken": f"{self.FIXED}\nX = (\n"}),
                           ("整類標略過", {"fixed": klass, "broken": "def (:\n" + self.FIXED}),
                           ("有列名也一樣", {"fixed": kept,
                                             "log": "PASSED tests/test_a.py::test_a\n"})):
            with self.subTest(what):
                hub = self.world(**more)
                way = self.blocked(hub, 3, "test_b")
                self.assertEqual(run_as_printed(self, hub, 3.1, way[0], 修復提交=C), 0)
                self.assertIn("lost:test_b", B.load(hub).verdicts[0]["proof"])
                self.passes(hub, 3.2)

    def test_listed_and_nothing_missing_still_closes(self):
        self.passes(self.world(log="PASSED tests/test_a.py::test_a\n"), 3)

    A_RAN = "PASSED tests/test_a.py::test_a\n"
    B_OFF = f"{A_RAN}SKIPPED tests/test_a.py::test_b - Skipped: x\n"
    KLASS = ("class TestK:\n    def test_a(self):\n        pass\n\n"
             "    def test_b(self):\n        pass\n")
    K_OFF = B_OFF.replace("::test", "::TestK::test")

    def test_a_skip_only_the_log_can_see_counts_as_fewer(self):
        """S32 P2-1：修載入時順手掛別名裝飾器（`needs = pytest.mark.skipif(…)`）、類別或模組的
        `pytestmark`，看原始碼認不出是略過；綠 log 說它略過、而且掛的東西前後不同，就是修到變少。"""
        needs = "needs = pytest.mark.skipif(gone is None, reason='x')\n\n"
        late = self.FIXED.replace("def test_b", "@needs\ndef test_b")
        for what, fixed, more in (
                ("別名", needs + late, {}), ("從別的檔拿來的別名", late, {}),
                ("別名寫成好幾行、紅的是語法錯誤", self.FIXED.replace(
                    "def test_b", "@needs(\n    9,\n)\ndef test_b"),
                 {"broken": self.FIXED.replace(
                     "def test_b", "@needs(\n    3,\n)\ndef test_b") + "\nX = (\n"}),
                ("換了參數的別名", self.FIXED.replace("def test_b", "@needs(9)\ndef test_b"),
                 {"broken": self.BROKEN.replace("def test_b", "@needs(3)\ndef test_b")}),
                ("整類掛別名", f"@needs\n{self.KLASS}", {"broken": self.KLASS, "log": self.K_OFF}),
                ("類別 pytestmark", self.KLASS.replace(
                    ":\n", ":\n    pytestmark = [slow, needs]\n", 1),
                 {"broken": self.KLASS, "log": self.K_OFF}),
                ("模組 pytestmark", f"pytestmark = needs\n{self.FIXED}", {}),
                ("新掛別名的預期失敗", late, {"log": self.B_OFF.replace("SKIPPED", "XFAIL")}),
                ("匯入不到就不定義", self.FIXED.replace(
                    "def test_b():\n    pass", "if gone:\n    def test_b():\n        pass"),
                 {"log": self.A_RAN})):
            with self.subTest(what):
                hub = self.world(**{"fixed": fixed, "log": self.B_OFF, **more})
                way = self.blocked(hub, 3, "test_b")
                self.assertNotIn("少了 test_a", items(hub)[1].evidence.fix_gap)
                self.assertEqual(run_as_printed(self, hub, 3.1, way[0], 修復提交=C), 0)
                self.passes(hub, 3.2)

    def test_what_was_skipped_all_along_or_still_runs_is_not_fewer(self):
        """只看差異：本來就略過的、掛了東西但照樣通過的、篩選步驟本來就不跑的，都不得誤擋。"""
        needs, only = "@needs\ndef test_b", "@pytest.mark.skipif(WIN, reason='x')\ndef test_b"
        when = "if WIN:\n    def test_b():\n        pass\n"
        bad = "@pytest.mark.xfail(reason='已知限制')\ndef test_b"
        ran = f"{self.A_RAN}PASSED tests/test_a.py::test_b\n"
        for what, fixed, more in (
                ("本來就掛著同一個別名", self.FIXED.replace("def test_b", needs),
                 {"broken": self.BROKEN.replace("def test_b", needs), "log": self.B_OFF}),
                ("本來就預期失敗", self.FIXED.replace("def test_b", bad), {
                    "broken": self.BROKEN.replace("def test_b", bad),
                    "log": f"{self.A_RAN}XFAIL tests/test_a.py::test_b - 已知限制\n"}),
                ("本來就包在同一個條件裡", f"def test_a():\n    pass\n\n{when}", {
                    "broken": f"import nosuch\n\ndef test_a():\n    pass\n\n{when}",
                    "log": self.A_RAN}),
                ("掛了別名但照樣通過", self.FIXED.replace("def test_b", needs), {"log": ran}),
                ("只在別的平台略過", self.FIXED.replace("def test_b", only), {"log": ran}),
                ("參數化，有一組通過", self.FIXED.replace("def test_b", "@params\ndef test_b"), {
                    "log": f"{self.A_RAN}PASSED tests/test_a.py::test_b[1]\n"
                           "SKIPPED tests/test_a.py::test_b[2] - Skipped: x\n"}),
                ("篩選步驟沒跑到它", self.FIXED.replace("def test_b", needs), {"log": self.A_RAN})):
            with self.subTest(what):
                self.passes(self.world(**{"fixed": fixed, **more}), 3)


class TestTheCandidateMayRunFewerTests(WithCandidate):
    """`tools/lib/ciwait/candidate.py`（S32 P1-1）：判定只能對 main 上的提交下，候選關先擋「會跑的
    測試變少」等於沒有出路。候選放行並說清楚後果；上 main 後不自動結案，照印的判定下了才走。"""

    END = "##[error]Process completed with exit code 1.\n"
    PATH, ROOTED = "AutoClaude/tests/test_a.py", "tools/" + "tests/test_a.py"
    LOAD = f"ERROR tests/test_a.py - ModuleNotFoundError\n{END}"
    ROOT_LOAD = f"===== ERROR: unittest.loader._FailedTest.test_a =====\n{END}"
    BOTH = "def test_a():\n    pass\n\ndef test_b():\n    pass\n"
    KEPT = "def test_a():\n    pass\n"
    BROKEN = f"import nosuch\n\n{BOTH}"
    #: 字串裡的範例不是測試，但逐行看會以為是。
    SAMPLE = 'TEXT = """\ndef test_in_a_string():\n    pass\n"""\n\n'
    LISTED, WAY = "PASSED tests/test_a.py::test_a\n", "上了 main 後要有人下判定"

    def late(self, now, log=LISTED, *, then=BROKEN, said=LOAD, path=PATH, shape=None):
        """紅超過 2 小時才修好，候選已預跑綠。回 `(GitHub, 候選, rc, 輸出)`。"""
        hub = grown(red(1, age_h=4))
        hub.said[1], hub.files[(path, A)] = said, then
        if shape:
            hub.shape[1] = shape
        for hours in (0, 0.3):
            tick(hub, hours)
        tip = self.commit(f"fix\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
        hub.commits[tip], hub.files[(path, tip)] = ("fix", (path,)), now
        self.runs(hub, 70, tip, log, 3.2, shape, branch="ci-preflight/x")
        return hub, tip, *self.ask(hub, 3.5, tip)

    def runs(self, hub, rid, tip, log, hours, shape=None, **more):
        hub.rows.append(green(rid, sha=tip, age_h=-hours, **more))
        hub.said[rid] = log
        if shape:
            hub.shape[rid] = [(name, "success", *rest) for name, _done, *rest in shape]

    def lands(self, hub, tip, shape=None):
        """候選上了 main，同一支 job 在 main 跑綠。"""
        hub.line.append(tip)
        self.runs(hub, 71, tip, hub.said[70], 4, shape)
        tick(hub, 5)

    def test_it_passes_with_a_warning_and_main_still_wants_the_verdict(self):
        old, new = "class TestOld:\n    def test_k(self):\n        pass\n", "TestNew"
        case = "class T:\n    def test_one(self):\n        pass\n"
        root = {"path": self.ROOTED, "said": self.ROOT_LOAD, "log": "PASSED test_a.T.test_one\n"}
        gone = {"now": None, "log": "PASSED tests/test_b.py::test_y\n"}
        for what, name, more in (
                ("連同過時的測試一起刪", "test_b", {"now": self.KEPT}),
                ("改了名", "test_b", {"now": self.BOTH.replace("test_b", "test_c")}),
                ("類別改名", "TestOld::test_k", {
                    "now": old.replace("TestOld", new), "then": f"import nosuch\n{old}",
                    "log": "PASSED tests/test_a.py::TestNew::test_k\n"}),
                ("根層模組", "T::test_two", {
                    **root, "now": case, "then": f"import nosuch\n{SOURCE}"}),
                ("整個檔刪掉", "test_b", gone),
                ("整個檔刪掉、抽不到測試名", self.PATH, {**gone, "then": "from base import *\n"}),
                ("根層模組整個刪掉", "T::test_two", {
                    **root, "now": None, "then": f"import nosuch\n{SOURCE}", "log": PASSED})):
            with self.subTest(what):
                hub, tip, rc, out = self.late(**more)
                self.assertEqual(rc, 0, out)
                told = next(ln for ln in out.splitlines() if self.WAY in ln)
                self.assertIn(name, told)
                self.lands(hub, tip)
                way = self.blocked(hub, 5.1, name)
                said = re.findall(r"`(python [^`]+)`", told)
                self.assertEqual(said, way, "候選關先說的那條，就是上 main 後印的那條")
                self.assertEqual(run_as_printed(self, hub, 5.2, said[0], 修復提交=tip), 0)
                self.assertRegex(B.load(hub).verdicts[0]["proof"], f"lost:.*{name}")
                self.passes(hub, 5.3)

    def test_fixing_a_syntax_error_loses_nothing(self):
        """S32 a5：紅的版本讀不成語法樹時逐行抽名，會把字串裡的範例也算成測試；兩版要同一種抽法。"""
        for good in (self.SAMPLE + self.BOTH, self.SAMPLE + SOURCE):
            for then, now in ((f"{good}\nX = (\n", good), (good, f"{good}\nX = (\n")):
                with self.subTest(good=good[-20:], broken=then is not good):
                    hub, tip, rc, out = self.late(now, then=then)
                    self.assertEqual((rc, self.WAY in out), (0, False), out)
                    self.lands(hub, tip)
                    self.assertIs(items(hub)[1].state, State.FIXED)

    def test_a_real_loss_next_to_a_syntax_error_is_still_seen(self):
        hub, tip, rc, out = self.late(self.SAMPLE + self.KEPT,
                                      then=f"{self.SAMPLE}{self.BOTH}\nX = (\n")
        self.assertEqual((rc, "test_b" in out, "test_in_a_string" in out), (0, True, False), out)
        self.lands(hub, tip)
        self.blocked(hub, 5.1, "test_b")

    def test_a_root_module_that_got_a_new_skip(self):
        """根層 unittest 同一條（S32 P2-1）：理由寫在略過清單裡，整類略過記在類別名下。"""
        end = "理由：gone 沒裝\nPASSED test_a.T.test_one\n"
        one = SOURCE.replace("def test_two", "@needs_gone\n    def test_two")
        for what, now, off in (("掛在函式", one, "test_a.T.test_two"),
                               ("掛在類別", f"@needs_gone\n{SOURCE}\n", "setUpClass (test_a.T)")):
            with self.subTest(what):
                keep = end if what == "掛在函式" else end.replace("T.test_one", "K.test_k")
                hub, tip, rc, out = self.late(
                    now, f"- [未標籤] {off}\n{keep}", then=f"import nosuch\n{SOURCE}",
                    said=self.ROOT_LOAD, path=self.ROOTED)
                self.assertEqual((rc, "T::test_two" in out), (0, True), out)
                self.lands(hub, tip)
                self.blocked(hub, 5.1, "T::test_two")

    def test_fewer_tests_never_hides_another_problem(self):
        """放行的只有「變少」：同一筆紅裡另一支沒過，或在另一個平台沒過，照擋。"""
        other = "tests/test_c.py::test_z"
        said = self.LOAD.replace(self.END, f"FAILED {other} - assert 0\n{self.END}")
        off = f"{self.LISTED}SKIPPED {other} - Skipped: 先關\n"
        hub, _tip, rc, out = self.late(self.KEPT, off, said=said)
        self.assertEqual((rc, other in out), (1, True), out)
        for bad in (0, 1):
            with self.subTest(bad=bad):
                shape = [("lin", "failure", "tests", "ubuntu-latest"),
                         ("mac", "failure", "tests", "macos-latest")]
                logs = [self.LISTED, self.LISTED]
                logs[bad] = off
                reds = [self.LOAD, self.LOAD]
                reds[bad] = said
                hub, _tip, rc, out = self.late(self.KEPT, logs, said=reds, shape=shape)
                self.assertEqual((rc, other in out), (1, True), out)

    def test_once_it_is_on_main_the_verdict_is_the_only_way(self):
        """修復已經上 main、看板也說了少哪些：再帶一次 `CI-Fix` 不能代替判定，否則永遠沒人下。"""
        hub, fix, rc, out = self.late(self.KEPT)
        self.assertEqual(rc, 0, out)
        self.lands(hub, fix)
        self.base = fix
        for rid, now, want in ((72, self.KEPT, 1), (73, self.BOTH, 0)):  # 照樣少一支｜加回去了
            with self.subTest(want=want):
                tip = self.commit(f"more\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
                hub.commits[tip], hub.files[(self.PATH, tip)] = ("more", (self.PATH,)), now
                self.runs(hub, rid, tip, self.LISTED, 4.5, branch="ci-preflight/y")
                rc, out = self.ask(hub, 5.1, tip)
                self.assertEqual((rc, self.WAY in out), (want, False), out)
        self.assertEqual(run_as_printed(self, hub, 5.2, self.blocked(hub, 5.1, "test_b")[0],
                                        修復提交=fix), 0)
        self.passes(hub, 5.3)

    def test_a_newer_red_in_the_group_reopens_the_candidate_way(self):
        """同一群又有更新的紅（寬限裡也算）：判定會被拒（那筆還沒有綠），候選關不放行就堵死了。"""
        for hours in (5.5, 8):
            with self.subTest(hours=hours):
                hub, fix, _rc, _out = self.late(self.KEPT)
                self.lands(hub, fix)
                hub.line.append(D)
                hub.commits[D], hub.files[(self.PATH, D)] = ("x", (self.PATH,)), self.BROKEN
                hub.rows.append(red(3, sha=D, age_h=-5.2))
                hub.said[3] = self.LOAD
                for when in (5.3, 5.4, hours):
                    tick(hub, when)
                issue = {i.evidence.issue for i in items(hub).values()} - {0}
                self.assertEqual(len(issue), 1, "同一群")
                rc, out = cli(hub, at(hours + 0.01), "--board-verdict", str(*issue), "rooted",
                              "--proof", fix)
                self.assertEqual(rc, 1, out)
                self.base = D
                self.commit("sync")
                self.base = self.git("rev-parse", "HEAD")
                tip = self.commit(f"again\n\nCI-Fix: #{str(*issue)}")
                hub.commits[tip], hub.files[(self.PATH, tip)] = ("again", (self.PATH,)), self.KEPT
                self.runs(hub, 74, tip, self.LISTED, hours - 0.1, branch="ci-preflight/w")
                rc, out = self.ask(hub, hours + 0.02, tip)
                self.assertEqual((rc, self.WAY in out), (0, True), out)


class TestManyFilesThatWouldNotLoad(WithCandidate):
    """`tools/lib/ciwait/testnames.py`（S32 P1-2）：共用模組壞掉 ⇒ 幾百個測試檔同時載入失敗。逐檔讀
    會燒光守護的取證預算，修好也結不了案；先問一次「動過哪些檔」，沒動過的不可能少測試。"""

    END = "##[error]Process completed with exit code 1.\n"
    FULL = FLOW.replace(" -k 'path or shell'", "")
    SRC = "import core\n\n\ndef test_a():\n    pass\n\n\ndef test_b():\n    pass\n"
    LESS = "import core\n\n\ndef test_a():\n    pass\n"

    def world(self, n, *, listed=True, changed=("AutoClaude/core.py",), now=None):
        """`n` 個檔 2 小時內就修好、上了 main；`changed`＝修的提交動到的檔，`now`＝它們的新內容。回
        `(GitHub, 修好後那一趟讀了哪些路徑)`。"""
        names = [f"tests/test_m{k}.py" for k in range(n)]
        hub = grown(red(1, age_h=0.2), site=Counted)
        hub.said[1] = "".join(f"ERROR {x} - ImportError: core\n" for x in names) + self.END
        hub.files |= {x: self.SRC for x in (*(f"AutoClaude/{n}" for n in names), *(now or {}))}
        hub.files[f"{FLOWS}ci.yml"] = self.FULL if listed else FLOW
        for hours in (0, 0.3):
            tick(hub, hours)
        hub.commits[C] = ("fix: core", changed)
        hub.files |= {(path, C): text for path, text in (now or {}).items()}
        hub.rows.append(green(50, age_h=-1))
        hub.said[50] = ("".join(f"PASSED {x}::test_a\n" for x in names) if listed
                        else "PASSED tests/test_z.py::test_path\n")
        hub.reads.clear()
        tick(hub, 1.5)
        return hub, list(hub.reads)

    def test_the_first_look_after_the_fix_closes_it_at_the_same_price(self):
        for listed in (True, False):
            with self.subTest(listed=listed):
                few, many = (self.world(n, listed=listed) for n in (4, 60))
                for hub, _reads in (few, many):
                    self.assertIs(items(hub)[1].state, State.FIXED, items(hub)[1].evidence.fix_gap)
                self.assertEqual(len(few[1]), len(many[1]), "讀取次數不得跟著檔數長")

    def test_one_verdict_reads_each_thing_once(self):
        """推送關判一次、下一次判定，各自：compare、每支 job 的 log、workflow 檔都只讀一次。"""
        def once(hub, what):
            again = {p: n for p in set(hub.reads) if (n := hub.reads.count(p)) > 1
                     and any(k in p for k in ("/compare/", "/logs", "/contents/", "/attempts/"))}
            self.assertEqual((again, bool(hub.reads)), ({}, True), what)
            hub.reads.clear()

        hub, _reads = self.world(8, listed=False, changed=("AutoClaude/tests/test_m1.py",),
                                 now={"AutoClaude/tests/test_m1.py": self.LESS})
        way = self.blocked(hub, 3, "test_b")
        tip = self.commit(f"fix\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
        hub.commits[tip] = ("fix", ("AutoClaude/tests/test_m1.py",))
        hub.rows.append(green(70, sha=tip, age_h=-2, branch="ci-preflight/x"))
        hub.said[70] = hub.said[50]
        hub.reads.clear()
        self.assertEqual(self.ask(hub, 3.1, tip)[0], 0)
        once(hub, "推送關")
        self.assertEqual(run_as_printed(self, hub, 3.2, way[0], 修復提交=C), 0)
        once(hub, "判定")
        self.assertIn("lost:test_b", B.load(hub).verdicts[0]["proof"])

    def test_a_touched_file_is_still_compared(self):
        """省讀取不能省掉該看的：動過的、改名走的、清單列滿看不到的，照樣說得出少了誰。"""
        path = "AutoClaude/tests/test_m2.py"
        away = {"filename": "AutoClaude/tests/helper.py", "previous_filename": path,
                "status": "renamed"}
        full = tuple(f"src/{k}.py" for k in range(300))
        lines = "@@ -1 +1 @@\n-import core\n+import core2\n"
        far = "Other/pkg_v2/tests/test_m2.py"
        for what, changed, now in (
                ("動過", (path,), {path: self.LESS}), ("改名走了", (away,), {path: None}),
                ("跑測的目錄不在名單上", (far,), {far: self.LESS}),
                ("清單列滿", full, {path: self.LESS}),
                ("整個檔刪掉、原文只有匯入", ({"filename": path, "status": "removed",
                                               "patch": lines[:26]},), {path: None}),
                ("匯入之外還改了一行", ({
                    "filename": path, "status": "modified", "patch": f"{lines}-def test_b():\n"},),
                 {path: self.LESS})):
            for listed in (True, False):
                with self.subTest(what, listed=listed):
                    hub, _reads = self.world(3, listed=listed, changed=changed, now=now)
                    self.blocked(hub, 3, "test_b")

    def test_a_file_whose_imports_only_changed_is_not_read(self):
        """共用模組改了名，修法就是改每個測試檔的匯入：看差異原文就知道沒少，不必讀。"""
        rows = tuple({"filename": f"AutoClaude/tests/test_m{k}.py", "status": "modified",
                      "patch": "@@ -1,3 +1,3 @@\n-import core\n+from pkg import core  # 搬家\n \n"}
                     for k in range(60))
        hub, reads = self.world(60, changed=rows)
        self.assertIs(items(hub)[1].state, State.FIXED, items(hub)[1].evidence.fix_gap)
        self.assertEqual([p for p in reads if "test_m" in p], [])

    def test_too_many_to_look_at_wants_a_person_not_a_silent_pass(self):
        """看不完的要說看不完：main 上不自動結案、判定下得了；候選關放行並說清楚。"""
        full = tuple(f"src/{k}.py" for k in range(300))
        for n, changed, most in ((5, full, 40), (70, tuple(
                f"AutoClaude/tests/test_m{k}.py" for k in range(70)), 150)):
            with self.subTest(n=n):
                hub, reads = self.world(n, changed=changed)
                self.assertLess(len(reads), most)
                way = self.blocked(hub, 3, "看不出有沒有少")
                self.assertEqual(run_as_printed(self, hub, 3.1, way[0], 修復提交=C), 0)
                self.passes(hub, 3.2)


class TestNamesNoGreenRunWouldEverPrint(Printed):
    """`tools/lib/ciwait/testnames.py`：類別層錯誤、Gradle 假方法名、夾帶別次明細、跑測當掉。"""

    END = "##[error]Process completed with exit code 1.\n"

    def test_whole_class_and_fake_gradle_names_are_proven_by_their_members(self):
        for bad, good in (
                ("ERROR tests/test_a.py::TestK - x", "PASSED tests/test_a.py::TestK::test_q"),
                ("SourceMidwayTest > works(int) > executionError FAILED",
                 "SourceMidwayTest > works(int) > [1] 1 PASSED"),
                ("a.b.SourceTest > works(int) > initializationError FAILED",
                 "a.b.SourceTest > works(int) > [1] 1 PASSED"),
                ("AfterAllBrokenTest > executionError FAILED", "AfterAllBrokenTest > a() PASSED")):
            with self.subTest(bad):
                hub = grown(red(1, age_h=5), green(50))
                hub.said |= {1: f"{bad}\n{self.END}", 50: good + "\n"}
                for hours in (0, 0.3):
                    tick(hub, hours)
                self.passes(hub, 3)

    def gradle(self, bad, good):
        hub = grown(red(1, age_h=5), green(50))
        hub.said |= {1: f"{bad} FAILED\n{self.END}", 50: f"{good}SourceTest > other() PASSED\n"}
        hub.commits[C] = ("fix", ("AgentConsole/backend/src/test/java/a/b/SourceTest.java",))
        for hours in (0, 0.3):
            tick(hub, hours)
        return hub

    def test_a_broken_gradle_method_is_proven_by_that_method_only(self):
        """S32 P2-2：某支參數化方法起不來，單位是那支方法。同類別別的方法通過不算，標 `@Disabled` 或
        刪掉就不自動結案；巢狀類別同一條。"""
        broken = "SourceTest > works(int) > initializationError"
        inner = "SourceTest > Inner > initializationError"
        for what, bad, good in (
                ("標 @Disabled", broken, "SourceTest > works(int) SKIPPED\n"), ("刪掉", broken, ""),
                ("改名", broken, "SourceTest > works2(int) > [1] 1 PASSED\n"),
                ("開頭一樣的別支", broken.replace("(int)", ""), "SourceTest > worksToo() PASSED\n"),
                ("拆不掉", broken.replace("initialization", "execution"), ""),
                ("巢狀類別", inner, "SourceTest > Inner2 > deep() PASSED\n")):
            with self.subTest(what):
                hub = self.gradle(bad, good)
                self.blocked(hub, 3, bad.split(" > ")[1])
                self.assertIn("SKIPPED" if "SKIPPED" in good else "沒有列出它",
                              items(hub)[1].evidence.fix_gap)
        for good in ("deep()", "Low > x()"):
            self.passes(self.gradle(inner, f"SourceTest > Inner > {good} PASSED\n"), 3)

    def test_a_renamed_gradle_method_leaves_through_a_verdict(self):
        hub = self.gradle("SourceTest > works(int) > initializationError",
                          "SourceTest > works2(int) > [1] 1 PASSED\n"
                          "SourceTest > gone(int) SKIPPED\n")
        number = str(items(hub)[1].evidence.issue)
        for test, rc in (("SourceTest.gone(int)", 1), ("SourceTest.works(int)", 1),
                         ("SourceTest.works2(int)", 0)):
            with self.subTest(test):
                got, out = cli(hub, at(3.1), "--board-verdict", number, "rooted", "--proof",
                               f"{C} test={test}")
                self.assertEqual(got, rc, out)
        self.passes(hub, 3.2)

    def bad_log(self, *names):
        rows = "".join(f"===== FAIL: {n} =====\n" for n in names)
        hub = grown(red(1, age_h=5))
        hub.said[1] = rows + self.END
        hub.files[("tools/tests", A)] = "[]"
        for name in ("test_sample", "run_parallel"):
            hub.files |= {(f"tools/tests/{name}.py", A): None, (f"tools/tests/{name}", A): None}
        for hours in (0, 0.3):
            tick(hub, hours)
        return items(hub)[1].evidence

    def test_names_of_files_that_never_existed_are_dropped_but_real_ones_stay(self):
        got = self.bad_log(NAME, "test_sample.Sample.test_bad", "shard_crash::run_parallel",
                           "shard_crash::test_x")
        self.assertEqual(sorted(got.failed_tests), sorted([NAME, "shard_crash::test_x"]))

    def test_nothing_left_means_no_test_name(self):
        for name in ("test_sample.Sample.test_bad", "shard_crash::run_parallel"):
            with self.subTest(name):
                got = self.bad_log(name)
                self.assertEqual((got.failed_tests, got.extract_failed), ((), True))


class Scene(WithCandidate):
    """`tools/lib/ciwait/exits.py` 的情境：步驟指令看得到 `pytest`；`start` 之後看板已取證。"""

    WIN, LNX = "windows-compat-ci.yml", "autoclaude-ci.yml"
    TA = "AutoClaude/tests/test_a.py"
    END = "##[error]Process completed with exit code 1.\n"
    LOAD = f"ERROR tests/test_a.py - ModuleNotFoundError\n{END}"
    BROKEN = "import nosuch\n\ndef test_a():\n    pass\n"
    KEPT = "def test_a():\n    pass\n"
    QUIET, LISTED = "PASSED tests/test_b.py::test_y\n", "PASSED tests/test_a.py::test_a\n"
    STEP = FLOW.replace("ubuntu-latest", "windows-latest")
    ADDED = STEP + "      - name: list\n        run: python -m pytest tests/test_a.py -rsfExXp\n"

    def start(self, log, *, file=WIN, src=BROKEN, flow=STEP, shape=None, age=4.0, path=TA):
        hub = grown(red(1, age_h=age, file=file), first=green(40, age_h=60, file=file))
        hub.said[1], hub.files[(path, A)], hub.files[(FLOWS + file, A)] = log, src, flow
        if shape:
            hub.shape[1] = shape
        for hours in (0, 0.3):
            tick(hub, hours)
        return hub

    def candidate(self, hub, log, *, file=WIN, now=KEPT, flow=STEP, path=TA, also=()):
        """修復在候選提交上預跑全綠。`also`＝別支 workflow 在同一提交的綠 `(檔名, log)`。"""
        tip = self.commit(f"fix\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
        hub.commits[tip] = ("fix", (path,))
        hub.files[(path, tip)], hub.files[(FLOWS + file, tip)] = now, flow
        for rid, (name, said) in enumerate(((file, log), *also), 70):
            hub.rows.append(green(rid, sha=tip, age_h=-3.2, branch="ci-preflight/x", file=name))
            hub.said[rid] = said
        return tip, *self.ask(hub, 3.5, tip)

    def landed(self, hub, log, *, file=WIN, now=KEPT, flow=STEP, path=TA, also=()):
        """修復兩小時內就上了 main、同 job 已綠。"""
        hub.files[(path, C)], hub.files[(FLOWS + file, C)] = now, flow
        hub.commits[C] = ("fix", (path,))
        for rid, (name, said) in enumerate(((file, log), *also), 50):
            hub.rows.append(green(rid, age_h=-1, file=name))
            hub.said[rid] = said
        tick(hub, 1.5)


class TestTheCandidateGateSaysAWayThatWorks(Scene):
    """S32 P1-3：候選關擋下時印的路照做走得通，而且不印一定被拒收的判定指令。"""

    def refused(self, got, *words):
        _tip, rc, out = got
        self.assertEqual(rc, 1, out)
        way = next(ln for ln in out.splitlines() if "出路：" in ln)
        for word in words:
            self.assertIn(word, way)
        self.assertNotIn("--board-verdict", way, "修復還沒上 main，這個指令會被拒收")
        return way

    def test_a_load_failure_with_a_changed_step_is_split_or_listed_in_a_new_step(self):
        changed = self.STEP.replace("tests -q", "tests -q --durations=5")
        both = changed + self.ADDED.removeprefix(self.STEP)
        hub = self.start(self.LOAD)
        self.refused(self.candidate(hub, self.QUIET, flow=changed), "另一個提交",
                     "python -m pytest tests/test_a.py")
        for what, flow, log in (("改動拆出去", self.STEP, self.QUIET),
                                ("同一支 job 加一步", both, self.QUIET + self.LISTED)):
            with self.subTest(what):
                _tip, rc, out = self.candidate(self.start(self.LOAD), log, flow=flow)
                self.assertEqual(rc, 0, out)

    def test_a_renamed_or_reparametrised_test_keeps_its_old_name_for_now(self):
        bad = f"FAILED tests/test_a.py::test_a - x\n{self.END}"
        new = "PASSED tests/test_a.py::test_a[1]\n"
        self.refused(self.candidate(self.start(bad, src=self.KEPT), new),
                     "原名先留著", "另一個提交")
        _tip, rc, out = self.candidate(self.start(bad, src=self.KEPT), self.LISTED)
        self.assertEqual(rc, 0, out)

    def test_the_other_kinds_name_their_own_way(self):
        folded = "SKIPPED [1] tests/test_a.py:3: x\n"
        one = f"FAILED tests/test_a.py::test_a - x\n{self.END}"
        self.refused(self.candidate(self.start(one, src=self.KEPT), folded), "--no-fold-skipped")
        off = "SKIPPED tests/test_a.py::test_a - Skipped: x\n"
        self.refused(self.candidate(self.start(one, src=self.KEPT), off), "[POSIX-NATIVE-ONLY]")
        hub = self.start(one, src=self.KEPT)
        tip, _rc, _out = self.candidate(hub, self.LISTED)
        hub.shape[70] = [("unit", "failure", "tests")]
        self.refused((tip, *self.ask(hub, 3.6, tip)), "跑綠")


class TestAPlatformTagOnTheCandidate(Scene):
    """S32 P1-3 f：正解是標平台標籤，而那個平台在候選上已逐支列名通過。"""

    BAD = f"FAILED tests/test_a.py::test_a - x\n{Scene.END}"
    TAGGED = "SKIPPED tests/test_a.py::test_a - Skipped: [POSIX-NATIVE-ONLY] x\n"

    def tagged(self, *, also):
        hub = self.start(self.BAD, src=self.KEPT)
        return hub, *self.candidate(hub, self.TAGGED, also=also)

    def test_it_passes_and_main_still_wants_the_verdict(self):
        hub, tip, rc, out = self.tagged(also=((self.LNX, self.LISTED),))
        self.assertEqual(rc, 0, out)
        told = next(ln for ln in out.splitlines() if "上了 main 後要有人下判定" in ln)
        self.assertIn("Linux／macOS", told)
        hub.line.append(tip)
        for rid, (file, log) in enumerate(((self.WIN, self.TAGGED), (self.LNX, self.LISTED)), 80):
            hub.rows.append(green(rid, sha=tip, age_h=-4, file=file))
            hub.said[rid] = log
        tick(hub, 5)
        way = self.blocked(hub, 5.1, "只屬於")
        command = re.findall(r"`(python [^`]+)`", told)[0]
        fill = re.search(r"run=<([^>]+)>", command).group(1)
        # 早就上了 main、平台也列出來了：再帶 CI-Fix 不放行，印的指令填好了那支 run
        again = self.commit(f"more\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
        hub.commits[again], hub.files[(self.TA, again)] = ("more", (self.TA,)), self.KEPT
        hub.files[(FLOWS + self.WIN, again)] = self.STEP
        for rid, (file, log) in enumerate(((self.WIN, self.TAGGED), (self.LNX, self.LISTED)), 90):
            hub.rows.append(green(rid, sha=again, age_h=-5.2, branch="ci-preflight/y", file=file))
            hub.said[rid] = log
        rc, out = self.ask(hub, 5.3, again)
        self.assertEqual(rc, 1, out)
        self.assertIn("run=81", out)
        self.assertEqual(len(way), 1)
        self.assertEqual(run_as_printed(self, hub, 5.4, command, 修復提交=tip, **{fill: "81"}), 0)
        self.passes(hub, 5.5)

    def test_without_that_platforms_listing_it_is_refused(self):
        for what, also in (("沒跑別的平台", ()), ("跑了沒列它", ((self.LNX, self.QUIET),))):
            with self.subTest(what):
                _hub, _tip, rc, out = self.tagged(also=also)
                self.assertEqual(rc, 1, out)
                self.assertIn("Linux／macOS", out)


class TestTwoTagsInOneRedJob(Scene):
    """tools/lib/ciwait/proof.py：一支 job 紅兩支、各屬一個平台（獨立 QA s39 P2-2）。"""

    MAC = "macos-compat-ci.yml"
    TWO = "def test_a():\n    pass\n\ndef test_b():\n    pass\n"
    BAD = ("FAILED tests/test_a.py::test_a - x\nFAILED tests/test_a.py::test_b - x\n"
           f"{Scene.END}")
    TAGGED = ("SKIPPED tests/test_a.py::test_a - Skipped: [WINDOWS-NATIVE-ONLY] x\n"
              "SKIPPED tests/test_a.py::test_b - Skipped: [MAC-NATIVE-ONLY] y\n")
    ON_A, ON_B = ("PASSED tests/test_a.py::test_a\n", "PASSED tests/test_a.py::test_b\n")

    def tagged(self, *also, log=TAGGED):
        hub = self.start(self.BAD, file=self.LNX, src=self.TWO)
        return hub, *self.candidate(hub, log, file=self.LNX, now=self.TWO, also=also)

    def test_each_name_is_proven_on_its_own_platform(self):
        hub, tip, rc, out = self.tagged((self.WIN, self.ON_A), (self.MAC, self.ON_B))
        self.assertEqual(rc, 0, out)
        told = next(ln for ln in out.splitlines() if "上了 main 後要有人下判定" in ln)
        self.assertIn("逗號", told)
        hub.line.append(tip)
        for rid, (file, log) in enumerate(((self.WIN, self.ON_A), (self.MAC, self.ON_B),
                                           (self.LNX, self.TAGGED)), 80):
            hub.rows.append(green(rid, sha=tip, age_h=-4, file=file))
            hub.said[rid] = log
        tick(hub, 5)
        self.blocked(hub, 5.1, "只屬於")
        command = re.findall(r"`(python [^`]+)`", told)[0]
        fill = re.search(r"run=<([^>]+)>", command).group(1)
        for only in ("80", "81", "80,82"):
            self.assertNotEqual(run_as_printed(self, hub, 5.2, command, 修復提交=tip,
                                               **{fill: only}), 0, only)
        self.assertEqual(run_as_printed(self, hub, 5.4, command, 修復提交=tip,
                                        **{fill: "80,81"}), 0)
        self.passes(hub, 5.5)

    def test_one_platform_missing_or_one_name_really_skipped_is_refused(self):
        plain = self.TAGGED.replace("[MAC-NATIVE-ONLY] y", "y")
        for what, also, log in (
                ("沒有 macOS 的列名", ((self.WIN, self.ON_A),), self.TAGGED),
                ("一支是沒標籤的略過", ((self.WIN, self.ON_A), (self.MAC, self.ON_B)), plain)):
            with self.subTest(what):
                _hub, _tip, rc, out = self.tagged(*also, log=log)
                self.assertEqual(rc, 1, out)


class TestCornersOfTheWayOut(unittest.TestCase):
    """tools/lib/ciwait/exits.py、rooted.py：獨立 QA s39 存活突變 E1、R1。"""

    def test_the_manual_dispatch_names_the_platform_the_red_was_on(self):
        item_ = evidenced(workflow="macos-compat-ci")
        said = exits._stuck(item_, lambda more: more)  # noqa: SLF001
        self.assertIn("macos-compat-ci.yml", said)
        self.assertNotIn("windows-compat-ci.yml", said)

    def test_the_verdict_record_reads_the_listing_of_the_run_people_named(self):
        here, named = [{"conclusion": "success", "id": 1}], [{"conclusion": "success", "id": 2}]
        green = types.SimpleNamespace(id=7, sha="g" * 40, attempt=1, path=FLOWS + "other.yml")
        read = []

        def listing(_names, jobs, *_a):
            read.append([j["id"] for j in jobs])
            return {}, {}, set()

        ok = proof.Proof(proof.PROVEN)
        item_ = evidenced()
        with mock.patch.object(rooted, "_greens", return_value=[green]), \
                mock.patch.object(rooted, "jobs_of", return_value=here), \
                mock.patch.object(proof, "run_proof", return_value=ok), \
                mock.patch.object(proof, "told_proof", return_value=(ok, set())), \
                mock.patch.object(proof, "_read", side_effect=listing), \
                mock.patch.object(rooted.testnames, "fewer", return_value={}):
            why, got = rooted._file_proof(  # noqa: SLF001
                "root-infra-ci.yml", [item_], "c" * 40, item_.run.created_at, rooted.said(""),
                ([green], named), None)
        self.assertEqual((why, got), ("", "run:7/tests:1"))
        self.assertEqual(read, [[1, 2]])


class TestCandidateCornersStillBite(unittest.TestCase):
    """tools/lib/ciwait/candidate.py：獨立 QA s39 存活突變各一個情境（C2、C3；S40 M5）。"""

    def test_a_repair_already_on_main_keeps_its_command_in_the_way_out(self):
        item_ = evidenced(gap_kind="lost", gap_run=40, gap_names=("t",))
        with mock.patch.object(candidate, "tip_runs", return_value=[]):
            why, _owed, way = candidate.problem([item_], "f" * 40, None)
        self.assertIn("還沒有綠的", why)
        self.assertIn("已經上了 main 的那份修復則是", way)
        self.assertIn("--board-verdict", way)
        with mock.patch.object(candidate, "tip_runs", return_value=[]):
            self.assertNotIn("--board-verdict",
                             candidate.problem([evidenced()], "f" * 40, None)[2])

    def test_a_renamed_job_counts_under_its_new_name_when_listing_platforms(self):
        item_ = evidenced()
        seen = []

        def told(*_a, needed, **_k):
            seen.append(needed)
            return proof.Proof(proof.PROVEN), {"win32"}

        fact = population._fact({  # noqa: SLF001
            "id": 9, "name": "w", "path": "w", "event": "push", "head_sha": "f" * 40,
            "head_branch": "x", "status": "completed", "conclusion": "success",
            "created_at": "2026-12-27T00:00:00Z", "updated_at": "2026-12-27T00:00:00Z",
            "run_attempt": 1, "html_url": ""})
        with mock.patch.object(candidate, "gh_read", return_value={"workflow_runs": [{}]}), \
                mock.patch.object(candidate.population, "_fact", return_value=fact), \
                mock.patch.object(candidate, "jobs_of", return_value=[]), \
                mock.patch.object(candidate.proof, "told_proof", side_effect=told):
            got = candidate._listed_on(item_, "f" * 40, [], {"unit": "ci.yml:new-unit"}, None)
        self.assertEqual(got, (9,))
        self.assertEqual(seen[0], frozenset({"unit", "new-unit"}))

    def test_a_mixed_failure_does_not_borrow_the_other_tags_platform(self):
        skipped = ("SKIPPED tests/test_a.py::test_a - Skipped: [WINDOWS-NATIVE-ONLY] x\n"
                   "FAILED tests/test_a.py::test_b - boom\n")
        jobs = [{"id": 1, "name": "unit", "conclusion": "success", "labels": []}]
        with mock.patch.object(proof, "read_log", return_value=skipped.splitlines()):
            got = proof.check(("tests/test_a.py::test_a", "tests/test_a.py::test_b"), "a", "b",
                              jobs, run=None, judged=True)
        self.assertEqual(got.names, (), got)


class TestTheWayAfterItLandedUnlisted(Scene):
    """S32 P2-3：已經在 main 而 log 沒列出它——手動派、指新名字兩條路都要印、都要走得通。"""

    NIGHT = [("nightly", "success", "local_ci_gate", "windows-latest")]

    def test_the_hand_dispatched_run_is_printed_and_accepted(self):
        hub = self.start(self.LOAD, age=0.2)
        self.landed(hub, self.QUIET, flow=self.STEP.replace("-q", "-q -v"))
        way = self.blocked(hub, 3, "沒有列出它")
        sent = next(c for c in way if c.startswith("gh workflow run"))
        self.assertIn(self.WIN, sent)
        self.assertEqual(run_as_printed(self, hub, 3.1, sent), 0)
        hub.shape[900], hub.said[900] = self.NIGHT, self.LISTED
        verdict = next(c for c in way if "run=<" in c)
        rc = run_as_printed(self, hub, 3.2, verdict, 修復提交=C, **{GREEN_RUN: "900"})
        self.assertEqual(rc, 0)
        self.passes(hub, 3.3)

    def test_a_new_parameter_name_is_pointed_at_with_test(self):
        bad = f"FAILED tests/test_a.py::test_a - x\n{self.END}"
        hub = self.start(bad, src=self.KEPT, age=0.2)
        self.landed(hub, "PASSED tests/test_a.py::test_a[1]\n")
        way = self.blocked(hub, 3, "沒有列出它")
        command = next(c for c in way if "test=<" in c)
        self.assertEqual(run_as_printed(self, hub, 3.1, command, 修復提交=C,
                                        修復提交裡的新測試名="tests/test_a.py::test_a[1]"), 0)
        self.passes(hub, 3.2)

    def test_names_of_other_suites_get_no_dispatch_command(self):
        self.assertEqual(exits.by_hand({"win32"}, ("SourceTest > works",)), "")
        self.assertEqual(exits.by_hand({"linux"}, ("tests/test_a.py",)), "")
        self.assertIn(self.WIN, exits.by_hand({"win32"}, (NAME,)))


class TestNightlyOnlyCommands(unittest.TestCase):
    """為夜間 job 印的派發指令只跑夜間（OI-20261230-002）；紅在 smoke 或分片照舊整支。"""

    NIGHT = "macOS nightly full suite（深度回歸，非阻斷）"

    def mac(self, *jobs, event="schedule"):
        got = evidenced(workflow="macos-compat-ci", failed_jobs=jobs)
        return replace(got, run=replace(got.run, event=event,
                                        path=".github/workflows/macos-compat-ci.yml"))

    def test_the_printed_command_follows_which_jobs_are_red(self):
        base = "gh workflow run macos-compat-ci.yml --ref main"
        self.assertEqual(exits.dispatch(self.mac(self.NIGHT)), f"{base} -f only=nightly")
        for jobs in ((self.NIGHT, "macOS smoke"), ("macOS tools/tests 分片 (1)",), ()):
            self.assertEqual(exits.dispatch(self.mac(*jobs)), base, jobs)

    def test_preflight_targets_carry_the_mark_only_when_every_red_is_nightly(self):
        night, smoke = self.mac(self.NIGHT), self.mac("macOS smoke", event="push")
        file = "macos-compat-ci.yml"
        self.assertEqual(exits.targets([(file, night)]), [f"{file}@dispatch:nightly"])
        self.assertEqual(exits.targets([(file, night), (file, smoke)]), [f"{file}@dispatch"])
        self.assertEqual(exits.targets([(file, smoke)]), [file])
        self.assertEqual(exits.merge_targets([file, f"{file}@dispatch:nightly", "a.yml"]),
                         ["a.yml", f"{file}@dispatch"])
        self.assertEqual(exits.merge_targets([f"{file}@dispatch:nightly"] * 2),
                         [f"{file}@dispatch:nightly"])

    def test_the_nightly_anchor_advice_is_nightly_only(self):
        import refresh_nightly_anchor  # noqa: PLC0415 — 只有這支測試要它

        self.assertIn("macos-compat-ci.yml -f only=nightly", refresh_nightly_anchor.ADVICE_WRITE)

    def test_hand_runs_for_autoclaude_names_are_nightly_only(self):
        self.assertIn("only=nightly", exits.by_hand({"darwin"}, ("tests/test_a.py::test_a",)))
        self.assertNotIn("only=", exits.by_hand({"win32"}, ("tests/test_a.py::test_a",)))


class TestQaMutantsBite(Scene):
    """S32 P2-4：QA 那批存活的突變，各配一個會改變判決的情境。"""

    def judged(self, hub, *more, fix=("tools/tests/test_x.py",), hours=3.0):
        hub.commits[C] = ("fix", fix)
        number = str(items(hub)[1].evidence.issue)
        proof = " ".join((C, *more))
        return cli(hub, at(hours), "--board-verdict", number, "rooted", "--proof", proof)

    def two_platforms(self, step, logs):
        hub = Site(green(40, age_h=60))
        tick(hub, -50)
        hub.rows += [red(1, age_h=5), green(50, age_h=1)]
        both = [("t", "failure", step, "ubuntu-latest"), ("t", "failure", step, "macos-latest")]
        hub.shape[1] = both
        hub.said[1] = logs
        return hub, both

    def test_an_expired_red_log_still_checks_a_substituted_test(self):
        hub, both = self.two_platforms("tests", [FAILED, FAILED])
        hub.shape[50] = [(n, "success", *rest) for n, _done, *rest in both]
        hub.said[50] = [PASSED, "ok\n"]
        for hours in (0, 0.3):
            tick(hub, hours)
        hub.said[1] = ["", ""]
        self.assertEqual(self.judged(hub, f"test={NAME}")[0], 1)

    def test_a_job_killed_without_a_failed_step_is_not_a_load_fix(self):
        hub = self.start(self.LOAD, shape=[("unit", "failure", "")])
        self.landed(hub, self.QUIET)
        self.assertEqual(gate(hub, 3)[0], 1)

    def test_an_unknown_machine_cannot_be_replaced_by_a_platform_tag(self):
        hub = self.start(FAILED, file=self.LNX, shape=[("unit", "failure", "tests", "my-box")])
        hub.shape[50] = [("unit", "success", "tests", "my-box")]
        tag = "[WINDOWS-NATIVE-ONLY]"
        self.landed(hub, f"- [已標籤 {tag}] {NAME}\n理由：{tag} x\nPASSED test_y.T.test_a\n",
                    file=self.LNX, also=((self.WIN, PASSED),))
        rc, out = self.judged(hub, "run=51")
        self.assertEqual(rc, 1, out)
        self.assertNotIn("換了平台", out, "要測的是認不出平台不收標籤，不是被另一條擋下")

    def test_the_own_job_saying_xfail_is_not_outvoted(self):
        case = "tests/test_a.py::test_x"
        hub = self.start(f"FAILED {case} - x\n{self.END}", file=self.LNX, src=self.KEPT)
        self.landed(hub, f"XFAIL {case} - 先放著\n", file=self.LNX,
                    also=(("root-infra-ci.yml", f"PASSED {case}\n"),))
        self.assertEqual(self.judged(hub, "run=51", fix=("AutoClaude/x.py",))[0], 1)

    def test_a_folded_skip_in_a_shared_helper_blocks_a_load_fix(self):
        hub = self.start(self.LOAD)
        self.landed(hub, self.QUIET + "SKIPPED [2] tests/conftest.py:12: 先略過\n")
        self.assertEqual(gate(hub, 3)[0], 1)

    def test_a_nameless_red_on_two_platforms_needs_both_green(self):
        bad = f"error: build broke\n{self.END}"
        hub, _both = self.two_platforms("make", [bad, bad])
        hub.shape[50] = [("t", "success", "make", "ubuntu-latest")]
        hub.said[50] = "ok\n"
        hub.commits[C] = ("fix", (".github/workflows/ci.yml",))
        for hours in (0, 0.3):
            tick(hub, hours)
        self.assertEqual(gate(hub, 3)[0], 1)

    def test_every_same_named_step_must_run_pytest(self):
        two = self.STEP + "      - name: tests\n        run: make check\n"
        hub = self.start(self.LOAD, flow=two)
        self.landed(hub, self.QUIET, flow=two)
        self.assertEqual(gate(hub, 3)[0], 1)

    def test_a_comment_in_the_step_is_not_a_change(self):
        noted = self.STEP.replace("        run:", "        # 為什麼這樣篩\n        run:")
        hub = self.start(self.LOAD)
        self.landed(hub, self.QUIET, flow=noted)
        self.passes(hub, 3)

    def test_a_merge_into_a_quiet_job_is_vouched_by_a_named_run(self):
        hub = self.start(FAILED, file=self.LNX,
                         shape=[("unit", "failure", "tests"), ("lint", "success", "ruff")])
        hub.shape[50] = [("lint", "success", "tests")]
        self.landed(hub, "ok\n", file=self.LNX, also=(("root-infra-ci.yml", PASSED),))
        rc, out = self.judged(hub, "job=unit => lint", "run=51")
        self.assertEqual(rc, 0, out)

    def test_a_failed_job_in_the_named_run_vouches_for_nothing(self):
        hub = self.start(FAILED)
        hub.shape[51] = [("nightly", "failure", "tests", "windows-latest")]
        self.landed(hub, "ok\n", also=(("windows-other.yml", PASSED),))
        self.assertEqual(self.judged(hub, "run=51")[0], 1)

    def test_a_cancelled_attempt_does_not_hide_the_earlier_real_failure(self):
        mac = "macos-compat-ci.yml"
        hub = Site(green(40, age_h=60, file=mac))
        tick(hub, -50)
        hub.rows.append(green(1, age_h=1, file=mac))
        hub.find(1)["run_attempt"] = 3
        hub.said[1] = f"FAILED tests/test_a.py::test_x - x\n{self.END}"
        real = hub._rest

        def rest(argv):
            rc, out, err = real(argv)
            for n, done in (("1", "failure"), ("2", "cancelled")):
                if any(f"/runs/1/attempts/{n}/jobs" in a for a in argv):
                    out = out.replace('"conclusion": "success"', f'"conclusion": "{done}"')
            return rc, out, err
        hub._rest = rest
        tick(hub, 0.2)
        keys = [row["key"].split("|")[-1] for row in B.load(hub).signals if row["run"] == 1]
        self.assertEqual(keys, ["tests/test_a.py::test_x"])


class TestOtherCorners(Scene):
    """`tools/lib/ciwait/proof.py`：沒有測試名的 job 搭便車、一次刪掉四個以上根層模組。"""

    def test_a_nameless_job_folded_into_a_green_one_is_still_checked(self):
        shape = [("unit", "failure", "tests"), ("build", "failure", "compile"),
                 ("lint", "success", "ruff")]
        hub = self.start([FAILED, f"error: build broke\n{self.END}", "ok\n"], file=self.LNX,
                         shape=shape)
        hub.shape[70] = [("unit", "success", "tests"), ("lint", "success", "ruff")]
        tip = self.commit(f"fix\n\nCI-Fix: #{items(hub)[1].evidence.issue} build => lint")
        hub.commits[tip] = ("fix", ("tools/x.py",))
        hub.files[(FLOWS + self.LNX, tip)] = self.STEP
        hub.rows.append(green(70, sha=tip, age_h=-3.2, branch="ci-preflight/x", file=self.LNX))
        hub.said[70] = [PASSED, "ok\n"]
        rc, out = self.ask(hub, 3.5, tip)
        self.assertEqual(rc, 1, out)

    def test_the_verdict_records_the_test_an_alias_switched_off(self):
        needs = "needs = pytest.mark.skipif(gone is None, reason='x')\n\n"
        both = self.BROKEN + "\ndef test_b():\n    pass\n"
        off = both.replace("import nosuch\n\n", "")
        off = needs + off.replace("def test_b", "@needs\ndef test_b")
        hub = self.start(self.LOAD, file=self.LNX, src=both, age=0.2)
        self.landed(hub, self.LISTED + "SKIPPED tests/test_a.py::test_b - Skipped: x\n",
                    file=self.LNX, now=off)
        way = self.blocked(hub, 3, "test_b")
        command = next(c for c in way if "--board-verdict" in c)
        self.assertEqual(run_as_printed(self, hub, 3.1, command, 修復提交=C), 0)
        self.assertIn("lost:test_b", B.load(hub).verdicts[0]["proof"])

    def test_more_than_three_deleted_root_modules_do_not_block(self):
        names = [f"test_m{k}" for k in range(5)]
        rows = "".join(f"===== ERROR: unittest.loader._FailedTest.{n} =====\n" for n in names)
        hub = self.start(rows + self.END, file=self.LNX, path=f"tools/tests/{names[0]}.py")
        hub.files[("tools/tests", A)] = "[]"
        tip = self.commit(f"drop\n\nCI-Fix: #{items(hub)[1].evidence.issue}")
        for name in names:
            hub.files[(f"tools/tests/{name}.py", A)] = self.KEPT
            hub.files[(f"tools/tests/{name}.py", tip)] = None
        hub.commits[tip] = ("drop", tuple(f"tools/tests/{n}.py" for n in names))
        hub.files[(FLOWS + self.LNX, tip)] = self.STEP
        hub.rows.append(green(70, sha=tip, age_h=-3.2, branch="ci-preflight/x", file=self.LNX))
        hub.said[70] = "PASSED test_z.T.test_z\n"
        rc, out = self.ask(hub, 3.5, tip)
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
