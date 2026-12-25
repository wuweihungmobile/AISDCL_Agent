"""看板存讀與投影（TCS-Autopilot §9.13；REQ-AP-CI-47～49；APD §21.12 七）。

受測：`tools/lib/ciwait/board.py`。
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "lib"))

from lib.ciwait import board as B  # noqa: E402
from lib.ciwait.model import (  # noqa: E402
    Board,
    Evidence,
    FixProof,
    Item,
    ReadError,
    RunFact,
    State,
    Trust,
)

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
            raw = (body["content"] if body["encoding"] == "base64"
                   else base64.b64encode(body["content"].encode("utf-8")).decode("ascii"))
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

    def test_an_empty_board_file_is_broken_not_absent(self):
        """空檔當成「沒有看板」會整份重建，歷史全丟。"""
        gh = FakeGitHub()
        plant(gh, {"board.json": b""})
        with self.assertRaises(ReadError):
            B.load(gh)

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


def on_actions(value: str):
    """本機／GitHub Actions 由測試自己指定：CI 上跑測試時 GITHUB_ACTIONS 本來就是 true。"""
    return mock.patch.dict(os.environ, {"GITHUB_ACTIONS": value})


def stored(gh) -> dict:
    """看板分支目前的樹：檔名 → 位元組。"""
    rows = gh.objects[gh.objects[gh.head]["tree"]["sha"]]["tree"]
    return {r["path"]: base64.b64decode(gh.objects[r["sha"]]["content"]) for r in rows}


def plant(gh, files: dict) -> None:
    """不經 `save` 直接擺一個看板分支（模擬舊程式或壞檔）。"""
    rows = [{"path": name, "sha": gh._new({"content": base64.b64encode(data).decode("ascii")})}
            for name, data in files.items()]
    gh.head = gh._new({"tree": {"sha": gh._new({"tree": rows})}, "parents": []})


def raw_json(rid: int) -> bytes:
    return B.to_json(board([item(rid)])).encode("utf-8")


#: 壓縮格式的樹：看板本體＋舊檔名上的墓碑。
PACKED = ["board.json", "board.json.gz"]


class TestPacked(unittest.TestCase):
    """看板改存 `board.json.gz`；雲端（main 上的舊程式）認得新檔名之前，本機不得先換格式。"""

    def old_branch(self):
        gh = FakeGitHub()
        plant(gh, {"board.json": raw_json(1)})
        return gh

    def ids(self, gh):
        return [i.run.id for i in B.load(gh).items]

    def test_new_branch_is_packed_and_reads_back_equal(self):
        gh, src = FakeGitHub(), board([item(1, branch="分支")])
        with on_actions(""):
            self.assertTrue(B.save(src, gh))
        self.assertEqual(sorted(stored(gh)), PACKED)
        data = stored(gh)["board.json.gz"]
        self.assertEqual(gzip.decompress(data).decode("utf-8"), B.to_json(src))
        self.assertEqual(data[4:8], bytes(4), "gzip 表頭不得帶時間：同內容要同位元組")
        self.assertEqual(B.load(gh), src)

    def test_old_file_is_read_and_local_write_keeps_old_format(self):
        for loaded in (True, False):  # 沒先 load 就 save 也要先看分支上是什麼
            with self.subTest(loaded=loaded), on_actions(""):
                gh = self.old_branch()
                run = lambda a, gh=gh: gh(a)  # noqa: E731
                if loaded:
                    self.assertEqual(self.ids(run), [1])
                self.assertTrue(B.save(board([item(2)]), run))
                self.assertTrue(B.save(board([item(3)]), run))
                self.assertEqual(list(stored(gh)), ["board.json"])
                self.assertEqual(json.loads(stored(gh)["board.json"])["items"][0]["run"]["id"], 3)

    def test_actions_upgrades_to_a_single_packed_file_then_local_follows(self):
        gh = self.old_branch()
        self.assertEqual(self.ids(gh), [1])
        with on_actions("true"):
            self.assertTrue(B.save(board([item(2)]), gh))
        self.assertEqual(sorted(stored(gh)), PACKED)
        local = lambda a: gh(a)  # noqa: E731
        with on_actions(""):
            self.assertEqual(self.ids(local), [2])
            self.assertTrue(B.save(board([item(3)]), local))
        self.assertEqual(sorted(stored(gh)), PACKED)
        self.assertEqual(self.ids(gh), [3])

    def test_the_old_name_holds_a_tombstone_nobody_reads_as_a_board(self):
        """`tools/lib/ciwait/board.py`：舊程式只認 `board.json`，讀到墓碑要停，不能整份重建。"""
        gh = FakeGitHub()
        with on_actions("true"):
            self.assertTrue(B.save(board([item(1)]), gh))
        stone = stored(gh)["board.json"]
        self.assertEqual(stone.decode("utf-8"), B.TOMBSTONE)
        self.assertLess(len(stone), 100)
        with self.assertRaisesRegex(ReadError, "schema"):
            B.from_json(stone.decode("utf-8"))
        only = FakeGitHub()
        plant(only, {"board.json": stone})
        with self.assertRaisesRegex(ReadError, "schema"):
            B.load(only)

    def test_packed_file_wins_over_a_leftover_old_one(self):
        gh = FakeGitHub()
        plant(gh, {"board.json": raw_json(1), "board.json.gz": gzip.compress(raw_json(2))})
        self.assertEqual(self.ids(gh), [2])

    def test_damaged_packed_file_is_read_error_not_empty_board(self):
        good = gzip.compress(raw_json(1), mtime=0)
        broken = good[:10] + b"\xff" * 8 + good[18:]
        for data in (b"", b"not gzip", good[:-12], broken, gzip.compress(b"\xff")):
            gh = FakeGitHub()
            plant(gh, {"board.json.gz": data, "board.json": raw_json(1)})
            with self.subTest(data=data[:12]), self.assertRaises(ReadError):
                B.load(gh)

    def test_someone_else_wrote_first_then_reload_and_write(self):
        gh = self.old_branch()
        mine, theirs = (lambda a: gh(a)), (lambda a: gh(a))
        with on_actions(""):
            B.load(mine)
        with on_actions("true"):
            B.load(theirs)
            self.assertTrue(B.save(board([item(2)]), theirs))
        with on_actions(""):
            self.assertFalse(B.save(board([item(3)]), mine))
            self.assertEqual(self.ids(mine), [2])
            self.assertTrue(B.save(board([item(3)]), mine))
        self.assertEqual(sorted(stored(gh)), PACKED)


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
        self.assertIn("https://github.com/o/r/tree/ci-board 的 board.json.gz", text)
        self.assertIn("FETCH_HEAD:board.json.gz", text)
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
