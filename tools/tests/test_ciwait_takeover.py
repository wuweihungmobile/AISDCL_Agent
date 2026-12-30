"""守衛接手舊看板、期限從哪裡起算、排隊與沒機器怎算（`ciwait/takeover.py`、`gate.py`、`settle.py`；
APD §21.12 十一）。每支都走完整的一趟守護＋真 CLI，GitHub 用記憶體替身。"""
from __future__ import annotations

import base64
import contextlib
import gzip
import io
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

from test_ciwait_recheck import World, at  # noqa: E402
from test_ciwait_tick import NOW, B, go, items, row  # noqa: E402

import ci_wait  # noqa: E402
from lib.ciwait import ghio, groups, population  # noqa: E402
from lib.ciwait.model import State  # noqa: E402

FLOWS = ".github/workflows/"
NAME, OTHER = "test_x.T.test_one", "test_x.T.test_two"
A, C, D, E = ("a" * 40, "c" * 40, "d" * 40, "e" * 40)
FAILED = f"===== FAIL: {NAME} =====\n##[error]Process completed with exit code 1.\n"
PASSED = f"PASSED {NAME}\nPASSED {OTHER}\n"
SOURCE = ("class T:\n    def test_one(self):\n        pass\n\n"
          "    def test_two(self):\n        pass\n")
FLOW = """name: x
jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: tests
        run: python -m pytest tests -q -k 'path or shell'
"""
#: 守護這幾趟都發不出重跑（額度用完）：那一筆留在原來的那次執行。
NO_QUOTA = "API rate limit exceeded"
NO_MACHINE = [{"message": "The job was not acquired by Runner of type hosted even after multiple "
                          "attempts"}]


class Site(World):
    """World 之外：每支 run 自己的 job 與 log、照檔名與提交過濾的清單、會動的重跑／派工／刪除、
    提交的訊息與檔案（給 `tools/lib/ciwait/gate.py` 問）。不在 `line` 上的提交＝沒進 main。"""

    def __init__(self, *rows):
        super().__init__(*rows)
        self.line, self.clock = [A, C], NOW
        #: run → [(job 名, 結論, 步驟名[, 機器標籤])]；沒給＝一支 unit，標籤看 workflow 檔名
        self.shape: dict[int, list[tuple]] = {}
        self.said: dict[int, str] = {}            # run → log；沒給看結論
        self.commits: dict[str, tuple] = {}       # 提交 → (訊息, 動到的檔)；不在 line 上＝候選
        self.source = SOURCE                      # 每一支測試檔的內容
        #: 檔案路徑，或 `(路徑, 提交)` → 內容；None＝沒有這個檔。優先於上面那一份
        self.files: dict[object, str | None] = {}

    def find(self, rid):
        return next(r for r in self.rows if r["id"] == int(rid))

    def finish(self, rid, conclusion="success", hours=0.0, log=None):
        when = (NOW + timedelta(hours=hours)).isoformat()
        self.find(rid).update(status="completed", conclusion=conclusion, updated_at=when)
        self.shape.pop(int(rid), None)
        if log is not None:
            self.said[int(rid)] = log

    def __call__(self, argv):
        if argv[1:3] == ["run", "rerun"] or argv[-1].endswith("/rerun"):
            if not self.reject_rerun:
                self.calls.append(argv)
                rid = argv[3] if argv[1] == "run" else argv[-1].split("/runs/")[1].split("/")[0]
                found = self.find(rid)
                found.update(status="in_progress", conclusion=None,
                             updated_at=self.clock.isoformat(),
                             run_attempt=found["run_attempt"] + 1)
                return 0, "", ""
        if argv[1:3] == ["run", "delete"]:
            self.rows.remove(self.find(argv[3]))
            return 0, "", ""
        if argv[1:3] == ["workflow", "run"]:
            file = argv[3]
            if file == "ci-red-guard.yml":  # 補一趟守護：收下就好，那一趟由呼叫端跑
                return 0, "", ""
            like = next(r for r in self.rows if r["path"].endswith("/" + file))
            self.rows.append({**like, "id": 900, "event": "workflow_dispatch",
                              "head_branch": "main", "head_sha": self.line[-1],
                              "status": "completed", "run_attempt": 1,
                              "conclusion": "success", "created_at": self.clock.isoformat(),
                              "updated_at": self.clock.isoformat()})
            return 0, "", ""
        got = super().__call__(argv)
        if argv[1:3] == ["issue", "create"]:
            self.issues[-1].setdefault("createdAt", self.clock.isoformat())
        return got

    def _jobs(self, rid):
        """GitHub 每一支 job 都帶 `labels`（含取消與略過的）。"""
        found = self.find(rid)
        rows = self.shape.get(rid, [("unit", found["conclusion"] or "success", "tests")])
        file = found["path"].rsplit("/", 1)[-1]
        usual = next((x for x in ("macos", "windows") if file.startswith(x)), "ubuntu") + "-latest"
        return [{"id": rid * 10 + n, "name": name, "conclusion": done, "status": "completed",
                 "runner_name": "r" if step else "", "head_branch": found["head_branch"],
                 "labels": label or [usual],
                 "steps": [{"name": step, "conclusion": done}] if step else []}
                for n, (name, done, step, *label) in enumerate(rows)]

    def _rest(self, argv):
        path = next(a for a in argv if a.startswith(("repos/", "rate_limit")))
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        if any(x in path for x in self.unreadable):
            return 1, "", "gh: Server Error (HTTP 502)"
        if "/jobs?" in path:
            rows = self._jobs(int(path.split("/runs/")[1].split("/")[0]))
            return ok({"total_count": len(rows), "jobs": rows})
        if path.endswith("/logs"):
            job = int(path.split("/jobs/")[1].split("/")[0])
            done = self._jobs(job // 10)[job % 10]["conclusion"]
            text = self.said.get(job // 10, "ok\n" if done == "success" else FAILED)
            return 0, text[job % 10] if isinstance(text, list) else text, ""
        if "/compare/" in path:
            base, head = path.split("/compare/")[1].split("?")[0].split("...")
            line = [*self.line, *({head} & {*self.commits} - {*self.line})]  # 候選接在 main 後面
            rank = {s: n for n, s in enumerate(line)} | {"main": len(self.line) - 1}
            if base not in rank or head not in rank:
                return ok({"status": "diverged", "commits": [], "files": []})
            gap, inside = rank[head] - rank[base], line[rank[base] + 1:rank[head] + 1]
            said = [(s, *self.commits.get(s, ("", ()))) for s in inside]
            return ok({"status": "ahead" if gap > 0 else "behind" if gap else "identical",
                       "commits": [{"sha": s, "commit": {"message": m}} for s, m, _f in said],
                       "files": [self._changed(f) for *_x, files in said for f in files]})
        if "/commits/" in path and path.rsplit("/", 1)[1] in self.commits:
            sha = path.rsplit("/", 1)[1]
            return ok({"sha": sha, "files": [self._changed(f) for f in self.commits[sha][1]]})
        if "/contents/" in path and "ci-red-guard.yml" not in path:
            name, sha = path.split("/contents/")[1].split("?ref=")
            text = self.files.get((name, sha), self.files.get(name, self._text(name)))
            if text is None:
                return 1, "", "gh: Not Found (HTTP 404)"
            return ok({"content": base64.b64encode(text.encode()).decode()})
        if "/actions/workflows/" in path:
            file, query = path.split("/workflows/")[1].split("/runs?")
            want = dict(p.split("=", 1) for p in query.split("&"))
            keys = {"branch": "head_branch", "status": "conclusion", "head_sha": "head_sha",
                    "event": "event"}
            rows = [r for r in self.rows if r["path"].endswith("/" + file)
                    and all(r[keys[k]] == v for k, v in want.items() if k in keys)]
            return ok({"total_count": len(rows), "workflow_runs": rows})
        return super()._rest(argv)

    @staticmethod
    def _changed(file):
        """提交動到的一個檔；要寫改名、差異原文就直接給 GitHub 那一列。"""
        return file if isinstance(file, dict) else {"filename": file, "status": "modified"}

    def _text(self, name):
        """沒有特別指定的檔：workflow 有那個叫 `tests` 的步驟，AutoClaude 與根層的測試檔都在。"""
        if name.startswith(FLOWS):
            return FLOW
        return self.source if name.startswith(("tools/tests/", "AutoClaude/tests/")) else None

    def cannot_get_a_machine(self, rid):
        """這支 run 的 job 沒領到機器就被 GitHub 取消。"""
        self.shape[rid] = [("unit", "cancelled", "")]
        self.notes[rid * 10] = NO_MACHINE


def red(rid=1, conclusion="failure", *, file="ci.yml", sha=A, age_h=3.0, attempt=2, **kw):
    kw.setdefault("workflow", file[:-4])
    return {**row(rid, conclusion, sha=sha, age_h=age_h, attempt=attempt, **kw),
            "path": FLOWS + file}


def green(rid=50, *, sha=C, age_h=1.0, **kw):
    return red(rid, "success", sha=sha, age_h=age_h, attempt=1, **kw)


def cli(hub, now, *argv):
    """在 `now` 那一刻執行真的 `ci_wait`；回 `(rc, 輸出)`。"""
    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    out = io.StringIO()
    hub.clock = now
    with mock.patch("datetime.datetime", Then), mock.patch.object(groups, "datetime", Then), \
            mock.patch.object(ghio, "default_runner", hub), contextlib.redirect_stdout(out):
        rc = ci_wait.main(list(argv))
    return rc, out.getvalue()


def gate(hub, hours, *argv):
    """推送關在 `hours` 小時後的判決；看板太舊時先照線上那樣跑一趟守護。"""
    return cli(hub, at(hours), "--red-gate", "push", *argv)


def tick(hub, hours):
    hub.clock = at(hours)
    rc, lines = go(hub, now=at(hours))
    assert rc == 0, lines
    return items(hub)


def rewrite(hub, change):
    """直接改看板分支上的看板檔；寫回舊格式 `board.json`（舊程式寫的就是它）。"""
    tree = hub.objects[hub.objects[hub.head]["tree"]["sha"]]
    row = next(r for r in tree["tree"] if r["path"] == B.FILE or len(tree["tree"]) == 1)
    tree["tree"] = [row]  # 舊程式寫的樹只有一個檔，沒有墓碑
    blob = hub.objects[row["sha"]]
    raw = base64.b64decode(blob["content"])
    body = json.loads(gzip.decompress(raw) if row["path"].endswith(".gz") else raw)
    change(body)
    row["path"] = "board.json"
    blob["content"] = base64.b64encode(json.dumps(body).encode()).decode()


def written_by_the_old_program(body):
    """線上舊程式寫的看板：沒有證明欄、沒有判定紀錄、沒有上線與接手時刻。"""
    for key in ("started_at", "guarded_at", "verdicts", "hidden_seen", "hidden_pending",
                "missed_since", "missed_why"):
        body.pop(key, None)
    for raw in body["items"]:
        raw["run"].pop("head_repo", None)
        for key in ("verdict_proof", "fix_gap", "gap_kind", "gap_run", "gap_names", "reopened"):
            raw["evidence"].pop(key, None)
        if raw["evidence"]["fix"]:
            raw["evidence"]["fix"].pop("tests", None)


class TestOldBoard(unittest.TestCase):
    """S9 P1-1：看板先由舊程式寫，守衛後來才接手。"""

    def hub(self, log=PASSED):
        """1＝舊程式標「已修好」；2＝舊程式收下「已根治」（紀錄只在 Issue 上）。"""
        hub = Site(red(1, age_h=90), red(2, age_h=89, file="other.yml"),
                   green(50, age_h=80), green(60, age_h=79, file="other.yml"))
        hub.said = {50: PASSED}
        tick(hub, -78)
        hub.said = {50: log, 60: log}
        number = next(i.evidence.issue for i in items(hub).values() if i.run.id == 2)
        card = next(i for i in hub.issues if i["number"] == number)
        mark, rest = card["body"].split("\n", 1)
        card["labels"].append("verdict:rooted")
        card["body"] = f"{mark}\n<!-- ci-rooted:{C} {at(-77).isoformat()} -->\n{rest}"

        def old(body):
            written_by_the_old_program(body)
            body["generated_at"] = at(-0.5).isoformat()
            judged = next(i for i in body["items"] if i["run"]["id"] == 2)
            judged.update(state="archived", owner="", action="", due=None, reason="成因群已根治")
            judged["evidence"].update(verdict="rooted", covered=True, verdict_fix=C,
                                      verdict_at=at(-77).isoformat())
        rewrite(hub, old)
        return hub

    def test_marks_without_proof_are_rechecked_and_leave_when_proof_shows_up(self):
        hub = self.hub(log="ok\n")
        rc, out = gate(hub, 0)
        self.assertEqual(rc, 0, "守衛自己那次推送不得被舊標記擋死")
        self.assertIn("看板還是舊程式寫的", out)
        got = tick(hub, 0.1)
        self.assertEqual([got[n].state for n in (1, 2)], [State.FIXING] * 2,
                         "證明不了：回到待修，不再是終態")
        self.assertIn("沒有逐支列出測試", got[1].evidence.fix_gap)
        self.assertNotIn("verdict:rooted", [x for i in hub.issues for x in i["labels"]],
                         "舊判定重驗不過要撤掉")
        for hours, want in ((0.2, 0), (23, 0), (25, 1)):
            tick(hub, hours)
            self.assertEqual(gate(hub, hours + 0.1)[0], want, f"接手 {hours} 小時")
        hub.line.append(D)
        hub.rows += [green(51, sha=D, age_h=-26), green(61, sha=D, age_h=-26, file="other.yml")]
        hub.said |= {51: PASSED, 61: PASSED}
        got = tick(hub, 27)
        self.assertEqual({got[n].evidence.fix.tests for n in (1, 2)}, {"proven"})
        self.assertEqual(gate(hub, 27.1)[0], 0, "會列名的綠一出現就自己結案")

    def test_marks_that_can_be_proven_stay_closed(self):
        hub = self.hub()
        got = tick(hub, 0.1)
        self.assertEqual((got[1].state, got[1].evidence.fix.tests), (State.FIXED, "proven"))
        self.assertEqual((got[2].state, got[2].evidence.verdict_proof),
                         (State.ARCHIVED, "run:60/tests:1"))
        self.assertEqual([r["runs"] for r in B.load(hub).verdicts], [[2]], "判定搬進看板分支")
        for hours in (24 * 3, 24 * 6):
            tick(hub, hours)
            self.assertEqual(gate(hub, hours + 0.1)[0], 0)

    def test_the_grace_is_given_once_and_follows_the_run_through_a_rerun(self):
        """看板每趟都在寫，24 小時不得跟著往後延；重跑後證據重取，寬限也不得變短。"""
        hub = Site(red(1, age_h=90, attempt=1), green(50, age_h=80))
        hub.said, hub.reject_rerun = {50: PASSED}, NO_QUOTA
        tick(hub, -78)
        rewrite(hub, written_by_the_old_program)
        hub.said[50] = "ok\n"
        got = tick(hub, 0)[1]
        self.assertEqual((got.state, got.evidence.reopened), (State.RERUN, True))
        hub.reject_rerun = ""
        tick(hub, 0.5)
        hub.finish(1, "failure", hours=1)
        self.assertIs(tick(hub, 2)[1].state, State.FIXING)
        self.assertEqual(gate(hub, 2.1)[0], 0, "重跑仍紅，還在接手的 24 小時內")
        for hours in range(6, 25, 6):
            tick(hub, hours)
        self.assertEqual(gate(hub, 24.2)[0], 1)

    def test_the_go_live_time_comes_from_the_pinned_issue(self):
        """舊看板沒有上線時刻：守衛與守護都改查固定 Issue，舊帳才認得出來。"""
        hub = Site(red(1, "cancelled", workflow="ci-red-guard", age_h=30))
        hub.old_guard, hub.shape = {A}, {1: [("guard", "cancelled", "x")]}
        tick(hub, -24)
        live = next(i for i in hub.issues if i["title"] == B.TITLE)["createdAt"]
        rewrite(hub, lambda body: (written_by_the_old_program(body), body.update(
            generated_at=at(80).isoformat())))
        self.assertIn("excused=1 ", gate(hub, 80.1)[1])
        tick(hub, 80.2)
        self.assertEqual(B.load(hub).started_at, live)

    def test_the_go_live_time_is_the_earliest_pinned_issue(self):
        """再開一張同名 Issue 不得把舊帳的界線往後推。"""
        rows = [{"title": title, "createdAt": day} for title, day in (
            (B.TITLE, "2026-12-25"), (B.TITLE, "2026-12-24"), ("別的", "2026-01-01"))]
        self.assertEqual(B.born(lambda _argv: (0, json.dumps(rows), "")), "2026-12-24")

    def test_what_the_old_program_wrote_badly_is_not_a_dead_end(self):
        """真資料：總結行 `FAILED (failures=1)` 被當成測試名，沒有一支綠 run 列得出它。"""
        hub = Site(red(1, age_h=30))
        tick(hub, -29)
        rewrite(hub, lambda body: body["items"][0]["evidence"].update(
            failed_tests=["(failures=1)", NAME]))
        hub.rows.append(green(50, age_h=20))
        hub.said[50] = PASSED
        self.assertIs(tick(hub, 0)[1].state, State.FIXED)

    def test_a_board_from_a_later_version_is_still_readable(self):
        hub = Site(red(1), green())
        hub.said[50] = PASSED
        tick(hub, 0)

        def later(body):
            body["brand_new"] = 1
            for part in (body["items"][0], *(body["items"][0][k] for k in ("run", "evidence")),
                         body["items"][0]["evidence"]["fix"]):
                part["brand_new"] = 1
        rewrite(hub, later)
        self.assertEqual(gate(hub, 0.1)[0], 0)


class TestDeadlines(unittest.TestCase):
    def test_deleting_the_board_again_and_again_buys_no_time(self):
        """S9 P2-7：逾期的紅，刪看板重建以前每次都再得 2 小時。"""
        hub = Site(green(50, age_h=60))
        tick(hub, -55)
        hub.rows.insert(0, red(1, age_h=50))
        tick(hub, -49)
        for hours in (0, 3, 6):
            hub.head = None
            tick(hub, hours)
            self.assertEqual(gate(hub, hours + 0.05)[0], 1, f"第 {hours} 小時重建")

    def test_a_rebuild_that_cannot_read_the_issue_waits_instead_of_guessing(self):
        """不知道何時上線就照 run 建立時刻起算，等於每一筆一上來就逾期。"""
        hub = Site(red(1, age_h=60), green(50, age_h=59))
        tick(hub, -10)
        first = items(hub)[1].term_due
        hub.head, real = None, hub.__class__.__call__

        def blind(self, argv):
            if argv[1:3] == ["issue", "list"] and "number,title,createdAt" in argv:
                return 1, "", "gh: Server Error (HTTP 502)"
            return real(self, argv)
        with mock.patch.object(Site, "__call__", blind):
            go(hub, now=at(1))
            self.assertEqual((B.load(hub).trust.ok, B.load(hub).items), (False, []))
            self.assertEqual(gate(hub, 1.1)[0], 3, "判不出，不是通過也不是全擋")
        self.assertEqual(tick(hub, 2)[1].term_due, first)

    def test_a_board_from_the_future_cannot_be_judged(self):
        hub = Site(red(1))
        tick(hub, 0)
        self.assertEqual(gate(hub, -0.2)[0], 0, "差幾分鐘是正常的時鐘誤差")
        rc, out = gate(hub, -0.5)
        self.assertEqual(rc, 3)
        self.assertIn("比現在還新", out)

    def test_recent_reds_are_checked_before_the_ones_nobody_judges(self):
        """額度不夠一趟做完時，滿 30 天的（守衛不判）不得排在近 30 天的前面。"""
        old = range(2, 9)
        hub = Site(red(1, age_h=20), *(red(n, age_h=24 * 40 + n) for n in old), green(50, age_h=9))
        tick(hub, 0)
        hub.rows.append(green(51, age_h=-1))
        hub.said[51] = PASSED

        def waiting(body):  # 都還沒有修復證明；舊的從來沒比過，近期的比過 50
            for raw in body["items"]:
                raw.update(state="triage")
                raw["evidence"].update(fix=None)
                if raw["run"]["id"] in old:
                    raw["evidence"].update(seen_green="")
        rewrite(hub, waiting)
        go(hub, now=at(2), budget=24)
        got = items(hub)
        self.assertIs(got[1].state, State.FIXED, got[1].reason)
        self.assertTrue(any(got[n].evidence.fix is None for n in old), "預算要真的不夠")

class TestQuota(unittest.TestCase):
    def test_an_old_mark_still_rerunning_does_not_keep_reading_the_whole_list(self):
        """舊標記待補時每 15 分鐘讀一次整份清單；還在重跑的那筆查不了，不得讓這個節奏停不下來
        （GitHub 每小時只給 1000 次）。"""
        for status, done, pages in (("in_progress", "", 0), ("completed", "failure", 1)):
            hub = Site(*(green(n, age_h=n) for n in range(2, 8)), red(1, age_h=90, attempt=1),
                       red(10, age_h=80, file="other.yml"))  # 另一筆舊紅，一直在等比對
            hub.reject_rerun, hub.said = NO_QUOTA, {2: PASSED}
            with mock.patch.object(population, "PER_PAGE", 2), \
                    mock.patch.object(population, "HEAD_PAGES", 1):
                tick(hub, 0)
                hub.rows.insert(0, green(11, age_h=-0.4, file="other.yml"))
                now = {"status": status, "conclusion": done}
                hub.find(1).update(now)

                def old(body, now=now):
                    mine = next(i for i in body["items"] if i["run"]["id"] == 1)
                    mine["run"].update(now)
                    mine["evidence"]["fix"].pop("tests")
                rewrite(hub, old)
                before = len(hub.calls)
                tick(hub, 0.5)
            whole = [c for c in hub.calls[before:] if "/runs?per_page=2&page=4" in c[-1]]
            self.assertEqual(len(whole), pages, status)


class TestNoMachine(unittest.TestCase):
    """真看板推演：GitHub 幾天沒有 macOS 機器時，推送被「排隊」與「重複發生」擋死。"""

    def test_waiting_behind_another_rerun_is_not_neglect(self):
        hub = Site(*(red(n, "cancelled", age_h=5 + n) for n in (1, 2)))
        for n in (1, 2):
            hub.cannot_get_a_machine(n)
        tick(hub, 0)
        for hours in (3, 5, 8):
            got = tick(hub, hours)
        flying = [n for n in (1, 2) if got[n].run.status != "completed"]
        self.assertEqual(len(flying), 1, "一次只重跑一支")
        rc, out = gate(hub, 8.1)
        self.assertEqual((rc, "excused=2 " in out), (0, True), out)
        hub.reject_rerun = "gh: Forbidden (HTTP 403)"
        hub.finish(flying[0], "cancelled", hours=9)
        hub.cannot_get_a_machine(flying[0])
        for hours in (9.1, 13):
            go(hub, now=at(hours))
        self.assertEqual(gate(hub, 13.1)[0], 1, "沒有任何一支在跑、也沒人補發＝真的沒人管")

    def test_only_the_takeover_forgives_a_queue_that_waited_too_long(self):
        """舊程式只挑最舊的先重跑，接手時別支可能已等了幾天：給一次寬限；守衛自己寫的看板沒有。"""
        for inherited, want in ((True, [0, 0, 1]), (False, [1, 1, 1])):
            hub = Site(*(red(n, "cancelled", age_h=90 - n) for n in (1, 2)))
            for n in (1, 2):
                hub.cannot_get_a_machine(n)
            tick(hub, -80)
            if inherited:
                rewrite(hub, written_by_the_old_program)
            got = []
            for hours in (0, 23, 25):
                tick(hub, hours)
                got.append(gate(hub, hours + 0.1)[0])
            self.assertEqual(got, want, inherited)

    def test_two_lost_machines_on_dropped_commits_are_not_a_defect(self):
        """真例：#15 四支預跑提交都沒領到 macOS 機器，只收帶修復提交的判定，可是沒有程式可修。"""
        rows = [red(n, "cancelled", sha=f"{n}" * 40, age_h=9 - n, branch=f"ci-preflight/{n}")
                for n in (1, 2, 3)]
        hub = Site(green(50, age_h=30))
        tick(hub, -20)
        hub.rows += rows
        for n in (1, 2, 3):
            hub.cannot_get_a_machine(n)
        for hours in range(0, 60, 4):
            for n in (1, 2, 3):
                if hub.find(n)["status"] != "completed":
                    hub.finish(n, "cancelled", hours=hours - 1)
                    hub.cannot_get_a_machine(n)
            got = tick(hub, hours)
            self.assertFalse(any(got[n].evidence.repeated for n in (1, 2, 3)))
            self.assertEqual(gate(hub, hours + 0.05)[0], 0, hours)

    def test_a_repeat_the_old_program_recorded_is_read_the_same_way(self):
        hub = Site(red(1, "cancelled", sha=D, age_h=90, branch="ci-preflight/1"))
        hub.reject_rerun = NO_QUOTA
        hub.cannot_get_a_machine(1)
        tick(hub, -80)

        def old(body):
            written_by_the_old_program(body)
            body["generated_at"] = at(-0.1).isoformat()
            body["items"][0].update(state="fixing", action="", owner="issue#9")
            body["items"][0]["evidence"].update(repeated=True, issue=9)
        rewrite(hub, old)
        self.assertEqual(gate(hub, 0)[0], 0, "守衛自己那次推送")
        self.assertIs(tick(hub, 0.1)[1].state, State.ARCHIVED)

    def test_a_real_defect_seen_twice_still_blocks(self):
        hub = Site(green(50, age_h=30))
        tick(hub, -20)
        hub.rows += [red(n, sha=f"{n}" * 40, age_h=9, branch=f"ci-preflight/{n}") for n in (1, 2)]
        for hours in (0, 1, 3):
            got = tick(hub, hours)
        self.assertTrue(got[1].evidence.repeated)
        self.assertEqual(gate(hub, 3.1)[0], 1)

    def test_a_proven_red_does_not_wait_for_its_rerun(self):
        """main 後代同 job 已綠、原測試列名通過；守護還要照例重跑一次，那臺機器一直等不到。"""
        for log, rc in ((PASSED, 0), ("ok\n", 1)):
            hub = Site(green(40, age_h=30))
            tick(hub, -20)
            hub.rows += [red(1, attempt=1, age_h=9), green(50, age_h=8)]
            hub.said[50], hub.reject_rerun = log, NO_QUOTA
            for hours in (0, 3, 30):
                got = tick(hub, hours)[1]
            self.assertIs(got.state, State.RERUN)
            self.assertEqual(gate(hub, 30.1)[0], rc, log)


if __name__ == "__main__":
    unittest.main()
