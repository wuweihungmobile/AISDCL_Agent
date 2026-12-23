"""看板存讀與投影（TCS-Autopilot §9.13；REQ-AP-CI-47～49；APD §21.12 七）。

受測：`tools/lib/ciwait/board.py`。`decide`（P1）缺席時以同判準的替身補上，整合後自動改用真模組。
"""
from __future__ import annotations

import base64
import importlib
import json
import sys
import types
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib import ciwait  # noqa: E402
from lib.ciwait.model import (  # noqa: E402
    TERMINAL,
    Board,
    Evidence,
    FixProof,
    Item,
    ReadError,
    RunFact,
    State,
    Trust,
)


def _stand_in(name: str, **attrs) -> None:
    """P1 尚未合入時的替身；真模組在就用真的。"""
    full = f"lib.ciwait.{name}"
    try:
        importlib.import_module(full)
    except ModuleNotFoundError:
        mod = types.ModuleType(full)
        mod.__dict__.update(attrs)
        sys.modules[full] = mod
        setattr(ciwait, name, mod)


def _overdue(item, now):
    if item.state in TERMINAL:
        return False
    return now > item.term_due or (item.state is State.TRIAGE and now > item.triage_due)


def _no_network(*_a, **_k):
    raise AssertionError("測試沒有裝替身就打了母體查詢")


_stand_in("decide", overdue=_overdue)
_stand_in("population", count_by_conclusion=_no_network, list_runs=_no_network,
          nongreen=lambda runs: [r for r in runs
                                 if r.status == "completed" and r.conclusion != "success"])

from lib.ciwait import board as B  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def fact(rid=1, conclusion="failure", status="completed", age_h=5.0, attempt=1,
         workflow="macos-compat-ci", branch="main", updated=None):
    made = NOW - timedelta(hours=age_h)
    return RunFact(id=rid, attempt=attempt, workflow=workflow, path="w.yml", event="push",
                   branch=branch, sha="a" * 40, status=status, conclusion=conclusion,
                   created_at=made, updated_at=updated or made,
                   url=f"https://github.com/o/r/actions/runs/{rid}")


def item(rid=1, state=State.TRIAGE, owner="master", first_h=5.0, backlog=False, issue=0,
         **run_kw):
    first = NOW - timedelta(hours=first_h)
    return Item(run=fact(rid, **run_kw), state=state, owner=owner, action="", reason="r",
                first_seen=first, due=None, triage_due=first + timedelta(hours=2),
                term_due=first + timedelta(hours=72), backlog=backlog,
                evidence=Evidence(issue=issue))


def board(items=(), ok=True, reason="", at=None, **kw):
    return Board(generated_at=at or NOW - timedelta(minutes=10),
                 trust=Trust(ok=ok, reason=reason, github=(("failure", 1),),
                             listed=(("failure", 1),)), items=list(items), **kw)


class FakeGitHub:
    """gh 的記憶體替身：git data API（ref／commit／tree／blob）與 Issue。"""

    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.head: str | None = None
        self.issues: list[dict] = []
        self.calls: list[list[str]] = []
        self.fail: str = ""  # argv 含此字串就回錯
        self._n = 0

    def _new(self, obj: dict) -> str:
        self._n += 1
        sha = f"{self._n:040d}"
        self.objects[sha] = obj
        return sha

    def __call__(self, argv):
        self.calls.append(argv)
        if self.fail and self.fail in " ".join(argv):
            return 1, "", "gh: Bad credentials (HTTP 401)"
        if argv[1] == "api":
            return self._api(argv)
        return self._issue(argv)

    def _api(self, argv):
        method, body = "GET", None
        if "--method" in argv:
            method = argv[argv.index("--method") + 1]
            body = json.loads(Path(argv[argv.index("--input") + 1]).read_text(encoding="utf-8"))
        path = next(a for a in argv if a.startswith("repos/")).split("/git/")[1]
        ok = lambda o: (0, json.dumps(o), "")  # noqa: E731
        if method == "GET":
            if path == "ref/heads/ci-board":
                if self.head is None:
                    return 1, "", "gh: Not Found (HTTP 404)"
                return ok({"object": {"sha": self.head}})
            kind, sha = path.split("/")
            return ok(self.objects[sha])
        if path == "blobs":
            raw = base64.b64encode(body["content"].encode("utf-8")).decode("ascii")
            return ok({"sha": self._new({"content": raw, "encoding": "base64"})})
        if path == "trees":
            return ok({"sha": self._new({"tree": body["tree"]})})
        if path == "commits":
            return ok({"sha": self._new({"tree": {"sha": body["tree"]},
                                         "parents": body["parents"]})})
        if path == "refs":
            if self.head is not None:
                return 1, "", "gh: Reference already exists (HTTP 422)"
            self.head = body["sha"]
            return ok({})
        if self.head not in self.objects[body["sha"]]["parents"] and not body["force"]:
            return 1, "", "gh: Update is not a fast forward (HTTP 422)"
        self.head = body["sha"]
        return ok({})

    def _issue(self, argv):
        if argv[1] == "label":
            return 0, "", ""
        verb = argv[2]
        if verb == "list":
            label = argv[argv.index("--label") + 1]
            rows = [{k: i[k] for k in ("number", "state", "title")} for i in self.issues
                    if label in i.get("labels", [B.LABEL])]
            return 0, json.dumps(rows[:int(argv[argv.index("--limit") + 1])]), ""
        opt = lambda name: argv[argv.index(name) + 1]  # noqa: E731
        if verb == "create":
            body = (Path(opt("--body-file")).read_text(encoding="utf-8")
                    if "--body-file" in argv else opt("--body"))
            number = len(self.issues) + 1
            self.issues.append({"number": number, "state": "OPEN", "title": opt("--title"),
                                "comments": [], "labels": [opt("--label")], "body": body})
            return 0, f"https://github.com/o/r/issues/{number}", ""
        row = next((i for i in self.issues if i["number"] == int(argv[3])), None)
        if row is None:
            return 1, "", "GraphQL: Could not resolve to an Issue"
        if verb == "edit" and "--add-label" in argv:
            row.setdefault("labels", []).append(opt("--add-label"))
        elif verb == "comment":
            row["comments"].append({"body": opt("--body"), "authorAssociation": "OWNER"})
        elif verb == "edit":
            row["body"] = Path(opt("--body-file")).read_text(encoding="utf-8")
        elif verb == "pin":
            pass
        elif verb == "reopen":
            row["state"] = "OPEN"
        elif verb == "view":
            return 0, json.dumps({"state": row["state"], "comments": row["comments"],
                                  "body": row.get("body", ""),
                                  "labels": [{"name": n} for n in row.get("labels", [])]}), ""
        else:
            raise AssertionError(f"看板不得 {verb} Issue")
        return 0, "", ""


class TestSerialize(unittest.TestCase):
    def test_round_trip_keeps_every_field(self):
        """往返序列化：少一個欄位＝下一趟狀態由殘缺事實重建（含 resolved／signals，MU-CI-69）。"""
        ev = Evidence(collected=True, category="cancelled", failed_jobs=("a",),
                      fix=FixProof("b" * 40, 9, ("a",)), issue=3)
        full = item(state=State.FIXING, owner="issue#3", backlog=True)
        from dataclasses import replace
        full = replace(full, evidence=ev, due=NOW)
        src = board([full, item(2, state=State.FIXED, owner="")], in_flight=[7],
                    resolved=[{"id": 5, "attempt": 2, "how": "deleted", "at": "2026-12-23"}],
                    signals=[{"key": "k", "run": 6, "at": "2026-12-22"}])
        self.assertEqual(B.from_json(B.to_json(src)), src)

    def test_bad_text_is_read_error_not_empty_board(self):
        """MU-CI-65：壞檔／別的 schema 一律 ReadError，不得回空看板當沒事。"""
        good = json.loads(B.to_json(board([item()])))
        for text in ("", "{", "[]", json.dumps({**good, "schema": 2}),
                     json.dumps({k: v for k, v in good.items() if k != "items"}),
                     json.dumps({**good, "items": [{"run": {}}]})):
            with self.assertRaises(ReadError, msg=text[:40]):
                B.from_json(text)


class TestStore(unittest.TestCase):
    def test_absent_branch_is_none_and_first_save_creates_orphan(self):
        gh = FakeGitHub()
        self.assertIsNone(B.load(gh))
        self.assertTrue(B.save(board([item()]), gh))
        self.assertEqual(gh.objects[gh.head]["parents"], [])
        self.assertEqual(B.load(gh).items[0].run.id, 1)

    def test_read_failure_raises(self):
        """MU-CI-65：401／壞 JSON 不得等同「分支不存在」。"""
        gh = FakeGitHub()
        gh.fail = "git/ref"
        with self.assertRaises(ReadError):
            B.load(gh)
        with self.assertRaises(ReadError):
            B.load(lambda _a: (0, "not json", ""))

    def test_save_is_rejected_when_someone_else_saved_after_load(self):
        """樂觀鎖：讀後有人寫入 ⇒ False，且對方的內容保留；重新 load 後才寫得進去。"""
        gh = FakeGitHub()
        mine = lambda a: gh(a)  # noqa: E731 — 兩個寫入者各自的 runner
        theirs = lambda a: gh(a)  # noqa: E731
        self.assertTrue(B.save(board([item(1)]), gh))
        self.assertIsNotNone(B.load(mine))
        B.load(theirs)
        self.assertTrue(B.save(board([item(2)]), theirs))
        self.assertFalse(B.save(board([item(3)]), mine))
        self.assertFalse(B.save(board([item(3)]), mine), "沒重讀就重試也不准蓋掉對方")
        self.assertEqual([i.run.id for i in B.load(mine).items], [2])
        self.assertTrue(B.save(board([item(3)]), mine))

    def test_two_first_writers_only_one_wins(self):
        gh = FakeGitHub()
        a, b = (lambda x: gh(x)), (lambda x: gh(x))
        self.assertIsNone(B.load(a))
        self.assertIsNone(B.load(b))
        self.assertTrue(B.save(board([item(1)]), a))
        self.assertFalse(B.save(board([item(2)]), b))

    def test_write_failure_other_than_fast_forward_is_not_silent(self):
        gh = FakeGitHub()
        gh.fail = "git/blobs"
        with self.assertRaises(ReadError):
            B.save(board([]), gh)


class TestSummary(unittest.TestCase):
    def test_every_nongreen_counted_including_blocked_cancelled_skipped(self):
        """MU-CI-70／60／61：BLOCKED、取消、略過都在總數內；狀態數加總＝總數。"""
        items = [item(1, state=State.BLOCKED, owner="helmsman"),
                 item(2, state=State.RERUN, owner="guard", conclusion="cancelled"),
                 item(3, state=State.ARCHIVED, owner="", conclusion="skipped"),
                 item(4, state=State.FIXING, conclusion="timed_out", first_h=100, age_h=100),
                 item(5, state=State.FIXED, owner="", backlog=True),
                 item(6, state=State.RERUN, owner="guard", status="in_progress",
                      conclusion="")]
        line = B.summary_line(board(items, in_flight=[6]), NOW)
        self.assertEqual(line, "CI_BOARD=ok nongreen=5 failure=2 cancelled=1 skipped=1 other=1 "
                               "triage=0 rerun=1 fixing=1 blocked=1 fixed=1 archived=1 "
                               "in_flight=1 overdue=1 backlog=1 needs_verdict=0 to_fix=0 flaky=0 "
                               "oldest=4 at=2026-12-23T11:50:00+00:00")

    def test_unknown_carries_reason(self):
        line = B.summary_line(board([], ok=False, reason="count\n不符"), NOW)
        self.assertTrue(line.startswith("CI_BOARD=unknown "))
        self.assertIn(" oldest=none ", line)
        self.assertTrue(line.endswith("reason=count 不符"), line)


class TestIssue(unittest.TestCase):
    def test_zero_still_renders_zero_and_time(self):
        """C6-N2：全綠仍顯示 0 與時間。"""
        text = B.render_issue(board([]), NOW)
        self.assertIn("非綠總數：0", text)
        self.assertIn("2026-12-23T11:50:00+00:00", text)

    def test_all_owned_still_lists_rows_and_oldest(self):
        """C6-N1：沒有無主項也要列總數、明細、最久一筆、負責者。"""
        text = B.render_issue(board([item(11, state=State.FIXING, owner="issue#3", first_h=30,
                                          age_h=30),
                                     item(12, state=State.RERUN, owner="guard")]), NOW)
        for want in ("非綠總數：2", "issue#3", "guard", "actions/runs/11", "actions/runs/12",
                     "最久一筆：11", "30.0 小時"):
            self.assertIn(want, text)
        self.assertNotIn("無無主紅", text)

    def test_unknown_banner_keeps_old_list(self):
        text = B.render_issue(board([item(11)], ok=False, reason="少一頁"), NOW)
        self.assertLess(text.index("數字不可信"), text.index("actions/runs/11"))
        self.assertIn("少一頁", text)
        self.assertIn("上一份清單", text)
        self.assertIn("2026-12-23T11:50:00+00:00", text)

    def test_long_list_truncates_and_links_board(self):
        text = B.render_issue(board([item(n, workflow="w" * 150) for n in range(1, 900)]), NOW)
        self.assertLessEqual(len(text), B.BODY_MAX)
        self.assertIn("https://github.com/o/r/blob/ci-board/board.json", text)
        self.assertIn("非綠總數：899", text)

    def test_hostile_names_are_neutralised(self):
        text = B.render_issue(board([item(1, branch="x|@all <!--")]), NOW)
        self.assertNotIn("@all", text)
        self.assertEqual(text.count("<!--"), 1)

    def test_sync_creates_once_then_edits_and_reopens_never_closes(self):
        gh = FakeGitHub()
        self.assertTrue(B.sync_issue(board([item()]), run=gh, now=NOW))
        gh.issues[0]["state"] = "CLOSED"
        self.assertTrue(B.sync_issue(board([]), run=gh, now=NOW))
        self.assertEqual([(i["number"], i["state"]) for i in gh.issues], [(1, "OPEN")])
        self.assertIn("非綠總數：0", gh.issues[0]["body"])

    def test_sync_list_failure_does_not_open_a_second_issue(self):
        gh = FakeGitHub()
        gh.fail = "issue list"
        self.assertFalse(B.sync_issue(board([]), run=gh, now=NOW))
        self.assertEqual(gh.issues, [])


class TestVerdictBuckets(unittest.TestCase):
    def test_waiting_for_a_verdict_and_waiting_for_a_fix_are_counted_apart(self):
        rows = [item(n, state=State.TRIAGE, issue=n, backlog=True) for n in (1, 2, 3)]
        rows += [item(9, state=State.FIXING, issue=9, owner="issue#9")]
        data = board(rows)
        line = B.summary_line(data, NOW)
        self.assertIn(" needs_verdict=3 to_fix=1", line)
        body = B.render_issue(data, NOW)
        self.assertIn("待判定：3 群（3 筆）；待修：1 群（1 筆）", body)
        self.assertIn("### 待判定的歷史群（3）", body)
        self.assertIn("--board-verdict", body)


class TestBlockedPaging(unittest.TestCase):
    def test_more_than_a_hundred_blocked_groups_are_all_read(self):
        gh = FakeGitHub()
        gh.issues = [{"number": n, "state": "OPEN", "title": "g", "labels": [B.BLOCKED_LABEL]}
                     for n in range(1, 151)]
        self.assertEqual(len(B.blocked_issues(gh)), 150)


if __name__ == "__main__":
    unittest.main()
