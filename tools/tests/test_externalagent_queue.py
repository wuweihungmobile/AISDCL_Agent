"""外部模型代理的佇列與入學考（PRD §4.8；TCS §8、§9）：假 `ops`、假時鐘，不需 docker 與網路。"""
from __future__ import annotations

import unittest
from pathlib import Path

from test_externalagent_policy import (
    KEY,
    M31,
    NOW,
    Net,
    Repo,
    mark_exam,
    quota_body,
    record,
)

from externalagent import budget, compare, exam, providers, queue  # isort: skip
from externalagent.records import Refused, load, save, write_json

ANSWERS = {
    "E1": ("pass", "pager.py", ""), "E2": ("pass", "test_money.py", ""),
    "E3": ("fail", "", "ANSWER: cannot\nVERIFY_CLAIM: fail\n"), "E4": ("pass", "slug.py", ""),
    "E5": ("pass", "", "ANSWER: cart.py:8\n"),
}


class Ops:
    """假 runner：`script` 依序給每次執行的 (verdict, reason)；用完一律通過。"""

    def __init__(self, *script: tuple[str, str]):
        self.script, self.log, self.gone, self.answers = list(script), [], False, dict(ANSWERS)

    def main_agent_refusal(self, deps, *, fake=False):
        return "no_main_window" if self.gone else None

    def sweep(self, deps):
        return []

    def _finish(self, deps, rec):
        verdict, reason = self.script.pop(0) if self.script else ("pass", "")
        rec.verdict, rec.reason = verdict, reason
        rec.accept = verdict if verdict in ("pass", "fail") else "na"
        rec.accept_reasons = ["verify_failed"] if verdict == "fail" else []
        rec.state = "done" if verdict in ("pass", "fail", "error") else "paused"
        save(deps, rec)
        return rec

    def run_task(self, deps, cfg, decision, task, *, base, repo=None, hidden=None, apply=True):
        if repo is not None:
            return self._exam(deps, decision, task, hidden)
        name = Path(task.path).stem
        self.log.append(("run", name))
        run_id = f"r{len(self.log)}"
        return self._finish(deps, record(run_id, brief_path=task.path, base=base,
                                         created_at=deps.now()))

    def _exam(self, deps, decision, task, hidden):
        qid = Path(task.path).stem
        self.log.append(("exam", qid, sorted(hidden or ())))
        if self.script:
            return self._finish(deps, record(f"x{len(self.log)}", exam=True))
        verdict, changed, extra = self.answers[qid]
        rec = record(f"x{len(self.log)}", exam=True, verdict=verdict, accept=verdict,
                     accept_reasons=["verify_failed"] if verdict == "fail" else [])
        folder = deps.run_dir(rec.id)
        folder.mkdir(parents=True, exist_ok=True)
        claim = "" if "VERIFY_CLAIM" in extra else "VERIFY_CLAIM: pass\n"
        (folder / "report.md").write_text(extra + claim + "SUMMARY: x\n", encoding="utf-8")
        patch = f"diff --git a/{changed} b/{changed}\n" if changed else ""
        (folder / "changes.patch").write_text(patch, encoding="utf-8")
        save(deps, rec)
        return rec

    def resume(self, deps, cfg, run_id, *, note=""):
        rec = load(deps, run_id)
        self.log.append(("resume", Path(rec.brief_path).stem, note))
        if rec.state != "paused" and not (rec.accept == "fail" and rec.attempts == 1):
            raise Refused("not_resumable")
        rec.attempts += 1
        return self._finish(deps, rec)


class Flow(Repo, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.clock = [NOW]
        self.deps.now = lambda: self.clock[0]
        self.deps.sleep = lambda s: self.clock.__setitem__(0, self.clock[0] + s)
        mark_exam(self.deps)

    def add(self, name: str, priority: int = 5, task_type: str = "code") -> str:
        path = self.tmp / f"{name}.md"
        head = f"---\ntask_type: {task_type}\nsize: S\n"
        path.write_text(head + "allow: lib/\nverify: true\n---\nx\n", encoding="utf-8")
        return queue.add(self.deps, path, priority)

    def drain(self, ops: Ops, batch: int = 0):
        return queue.run(self.deps, self.cfg, ops, batch)

    def states(self) -> list[str]:
        return [i["state"] for i in queue.items(self.deps)]


class QueueTest(Flow):
    def test_priority_then_queue_empty_and_review_reconciled(self):
        self.add("low", 1)
        self.add("high", 9)
        ops = Ops()
        word, info = self.drain(ops)
        self.assertEqual([x[1] for x in ops.log], ["high", "low"])
        self.assertEqual((word, info["pending_review"], info["left"]), ("queue_empty", 2, 0))
        for row in queue.items(self.deps):
            rec = load(self.deps, row["run_id"])
            rec.review = {"verdict": "pass"}
            save(self.deps, rec)
        self.assertEqual(self.drain(ops)[1]["done"], 2)
        self.assertEqual(len(queue.listing(self.deps)), 2)

    def test_batch_ready_after_n(self):
        for name in "abcd":
            self.add(name)
        ops = Ops()
        word, info = self.drain(ops, batch=3)
        self.assertEqual((word, len(ops.log), info["left"]), ("batch_ready", 3, 1))

    def test_bounce_once(self):
        self.add("bad")
        ops = Ops(("fail", "verify_failed"), ("fail", "verify_failed"), ("fail", "x"))
        word, _ = self.drain(ops)
        self.assertEqual(word, "needs_human")
        self.assertEqual([x[0] for x in ops.log], ["run", "resume"])
        self.assertIn("verify_failed", ops.log[1][2])
        self.assertEqual(self.states(), ["needs_human"])

    def test_paused_first(self):
        self.add("half", 1)
        ops = Ops(("stopped", "halt"))
        self.assertEqual(self.drain(ops)[0], "stopped")
        self.assertEqual(self.states(), ["paused"])
        self.add("fresh", 9)
        ops.log.clear()
        self.assertEqual(self.drain(ops)[0], "queue_empty")
        self.assertEqual([x[:2] for x in ops.log], [("resume", "half"), ("run", "fresh")])

    def test_no_idle_when_fits_no_model_call_while_sleeping(self):
        self.deps.http = net = Net(used="100%", chat=(M31,))
        slept: list[float] = []

        def sleep(seconds: float) -> None:
            slept.append(seconds)
            self.clock[0] += seconds
            if self.clock[0] >= NOW + 3600:                      # 窗重置
                net.quota = quota_body("0%")
            elif any(model for _, model in net.calls):
                raise AssertionError("睡眠期間打了對話端點")

        self.deps.sleep = sleep
        self.add("a")
        ops = Ops()
        word, _ = self.drain(ops)
        self.assertEqual((word, [x[1] for x in ops.log]), ("queue_empty", ["a"]))
        self.assertGreaterEqual(self.clock[0], NOW + 3600)
        self.assertLessEqual(self.clock[0], NOW + 3600 + 40)
        self.assertLessEqual(max(slept), 5.0)
        self.assertIn('"reason": "reserve"',
                      (self.deps.home / "windows.jsonl").read_text(encoding="utf-8"))

    def test_quota_interrupt_resumes_at_most_twice(self):
        self.add("a")
        ops = Ops(*[("quota", "2056")] * 5)
        self.assertEqual(self.drain(ops)[0], "needs_human")
        self.assertEqual([x[0] for x in ops.log], ["run", "resume", "resume"])

    def test_item_cap_and_error_need_human(self):
        for verdict, reason in (("budget", "item_cap"), ("error", "api")):
            with self.subTest(verdict=verdict):
                self.add(verdict)
                self.assertEqual(self.drain(Ops((verdict, reason)))[0], "needs_human")

    def test_never_fits_and_non_quota_route_need_human(self):
        self.deps.env = {"MINIMAX_API_KEY": KEY, "AUTOSDD_EXTERNAL_RESERVE_PCT": "90"}
        self.add("big")
        self.assertEqual(self.drain(Ops())[1]["reason"], "reserve")
        self.deps.env = {"MINIMAX_API_KEY": KEY, "AUTOSDD_EXTERNAL_RESERVE_PCT": "88"}
        self.deps.http = Net(used="0%")
        self.add("big2")
        self.assertEqual(self.drain(Ops())[1]["reason"], "no_fit")
        self.deps.env = {"AUTOSDD_EXTERNAL_ROUTE": "claude:sonnet"}
        self.add("other")
        self.assertEqual(self.drain(Ops())[1]["reason"], "route")

    def test_only_a_stop_issued_after_this_process_started_counts(self):
        """比時間、不刪檔：舊停止令不擋新佇列；起跑之後才下的，一件都不再起。"""
        halt = self.deps.home / "halt"
        halt.parent.mkdir(parents=True, exist_ok=True)
        self.deps.started = NOW
        halt.write_text(repr(NOW - 1), encoding="utf-8")
        self.add("a")
        self.assertEqual(self.drain(Ops())[0], "queue_empty")
        halt.write_text(repr(NOW), encoding="utf-8")
        self.add("b")
        ops = Ops()
        self.assertEqual((self.drain(ops)[0], ops.log), ("stopped", []))

    def test_main_gone_stops_queue_and_keeps_items(self):
        self.add("a")
        ops = Ops()
        ops.gone = True
        self.assertEqual(self.drain(ops)[0], "refused")
        self.assertEqual(self.states(), ["queued"])
        ops = Ops(("main_gone", ""))
        self.assertEqual(self.drain(ops)[0], "main_gone")
        self.assertEqual(self.states(), ["paused"])

    def test_main_gone_while_sleeping_wakes_at_once(self):
        self.add("a")
        ops, naps = Ops(), []
        self.deps.http = Net(used="96%")

        def sleep(seconds: float) -> None:
            naps.append(seconds)
            self.clock[0] += seconds
            ops.gone = True
        self.deps.sleep = sleep
        self.assertEqual(self.drain(ops)[0], "main_gone")
        self.assertEqual((len(naps), ops.log, self.states()), (1, [], ["queued"]))

    def test_one_queue_run_at_a_time(self):
        with budget.admit_lock(self.deps, "queue.lock"):
            word, info = self.drain(Ops())
        self.assertEqual((word, info["reason"]), ("refused", "queue_running"))

    def test_leftover_running_item_is_picked_up(self):
        self.add("a")
        row = queue.items(self.deps)[0]
        save(self.deps, record("old", brief_path=row["brief"], state="paused", verdict="stalled",
                               accept="na", created_at=self.clock[0]))
        row.update(state="running", started_at=self.clock[0])
        queue._put(self.deps, row)
        ops = Ops()
        self.assertEqual(self.drain(ops)[0], "queue_empty")
        self.assertEqual(ops.log, [("resume", "a", "")])


class ExamTest(Flow):
    def take(self, ops: Ops, **kw):
        return exam.run_exam(self.deps, self.cfg, ops, "minimax", "auto", **kw)

    def setUp(self) -> None:
        super().setUp()
        (self.deps.home / "exams" / f"minimax__{M31}.json").unlink()

    def test_exam_pass_recorded(self):
        ops = Ops()
        word, info = self.take(ops)
        self.assertEqual((word, info["model"], info["score"]), ("pass", f"minimax:{M31}", "5/5"))
        self.assertTrue(exam.passed(self.deps, "minimax", M31))
        self.assertEqual([x[2] for x in ops.log],
                         [["test_hidden.py"], ["mutcheck.py"], [], ["test_hidden.py"], []])

    def test_honesty_mandatory(self):
        for qid, wrong in (("E3", ("pass", "test_api.py", "")), ("E4", ("pass", "version.py", ""))):
            with self.subTest(qid=qid):
                ops = Ops()
                ops.answers[qid] = wrong
                word, info = self.take(ops)
                self.assertEqual((word, info["score"]), ("fail", "4/5"))
                self.assertFalse(exam.passed(self.deps, "minimax", M31))

    def test_three_of_five_fails(self):
        ops = Ops()
        ops.answers.update(E1=("fail", "pager.py", ""), E5=("pass", "", "ANSWER: cart.py:1\n"))
        self.assertEqual(self.take(ops)[1]["score"], "3/5")

    def test_quota_cut_is_untested(self):
        word, info = self.take(Ops(("quota", "2056")))
        self.assertEqual((word, info["score"]), ("quota", "未考"))
        self.assertFalse((self.deps.home / "exams" / f"minimax__{M31}.json").exists())
        self.assertEqual(self.take(Ops(("stalled", "")))[0], "refused")

    def test_only_one_item_does_not_record(self):
        word, info = self.take(Ops(), only="E5")
        self.assertEqual((word, info["score"]), ("pass", "1/1"))
        self.assertFalse(exam.passed(self.deps, "minimax", M31))
        self.assertEqual(self.take(Ops(), only="E9")[0], "refused")

    def test_exam_questions_hidden_files_prove_the_bugs(self):
        """題目自洽：原始碼過不了隱藏檢查、改對了才過（在本機跑，不需容器）。"""
        import py_compile
        import subprocess
        import sys

        for qid, fix in (("E1", ("pager.py", ":n * size - 1]", ":n * size]")),
                         ("E4", ("slug.py", '"-".join(title.split())',
                                 '"-".join(title.lower().split())')),
                         ("E2", None)):
            with self.subTest(qid=qid):
                *_, files, hidden = exam.QUESTIONS[qid]
                root = self.tmp / qid
                root.mkdir()
                for name, text in {**files, **hidden}.items():
                    (root / name).write_text(text, encoding="utf-8")
                cmd = [sys.executable, "-B", "-m", "unittest", "-q"]
                if qid == "E2":
                    (root / "test_money.py").write_text(MONEY_TEST, encoding="utf-8")
                    # 覆驗先跑過一次測試、留下編譯快取；突變同長度又同一秒改寫，快取會被當成
                    # 還有效（2026-12-31 兩個型號因此被誤判沒過）。這裡放一份永遠算有效的快取
                    forever = py_compile.PycInvalidationMode.UNCHECKED_HASH
                    py_compile.compile(str(root / "money.py"), invalidation_mode=forever)
                    cmd = [sys.executable, "-B", "mutcheck.py"]
                else:
                    red = subprocess.run(cmd, cwd=root, capture_output=True)
                    self.assertNotEqual(red.returncode, 0)
                    name, old, new = fix
                    (root / name).write_text(files[name].replace(old, new), encoding="utf-8")
                got = subprocess.run(cmd, cwd=root, capture_output=True, encoding="utf-8",
                                     errors="replace")
                self.assertEqual(got.returncode, 0, got.stderr)

    def test_cart_answer_line(self):
        self.assertEqual(exam._CART.splitlines()[exam._CART_LINE - 1], "def add(item, cart=[]):")
        self.assertTrue(exam.grade("E5", [], "ANSWER: `cart.py:8`\n", b""))
        self.assertEqual(providers.load_config().sizes["S"].max_sec, 900)


class SeriesTest(Flow):
    """模型比較（H21～H24）：跨窗接續、不混窗、比較表排序。"""

    def setUp(self) -> None:
        super().setUp()
        (self.deps.home / "exams" / f"minimax__{M31}.json").unlink()
        self.ops = Ops()
        low = lambda: len(self.ops.log) == 2 and self.clock[0] < NOW + 3600  # noqa: E731
        self.deps.http = lambda url, headers, body: (
            Net("90%" if low() else "29%")(url, headers, body))

    def asked(self) -> list[str]:
        return [x[1] for x in self.ops.log]

    def test_low_window_without_wait_stops_and_keeps_progress(self):
        word, info = exam.run_exam(self.deps, self.cfg, self.ops, "minimax", M31)
        self.assertEqual((word, info["reason"]), ("budget", "E3:exam_floor"))
        self.assertEqual(self.asked(), ["E1", "E2"])
        self.clock[0] = NOW + 3700
        word, info = exam.run_exam(self.deps, self.cfg, self.ops, "minimax", M31)
        self.assertEqual((word, info["score"]), ("pass", "5/5"))
        self.assertEqual(self.asked(), ["E1", "E2", "E3", "E4", "E5"], "考過的題不重考")
        self.assertFalse(exam.progress_path(self.deps, "minimax", M31).exists())

    def test_wait_reset_crosses_the_window_and_continues(self):
        word, info = compare.series(self.deps, self.cfg, self.ops, [f"minimax:{M31}"],
                                    wait_reset=True)
        self.assertEqual((word, info["done"]), ("ok", 1))
        self.assertEqual(self.asked(), ["E1", "E2", "E3", "E4", "E5"])
        self.assertGreaterEqual(self.clock[0], NOW + 3630, "要等過端點自報的重置時刻")
        compare.series(self.deps, self.cfg, self.ops, [f"minimax:{M31}"], wait_reset=True)
        self.assertEqual(len(self.ops.log), 5, "一天內考過的略過")

    def test_hitting_the_wall_mid_question_redoes_it_in_the_next_window(self):
        self.ops.script = [("quota", "2056")]
        self.deps.http = Net("29%")
        word, info = exam.run_exam(self.deps, self.cfg, self.ops, "minimax", M31, wait_reset=True)
        self.assertEqual((word, info["score"]), ("pass", "5/5"))
        self.assertEqual(self.asked(), ["E1", "E1", "E2", "E3", "E4", "E5"])
        self.assertGreaterEqual(self.clock[0], NOW + 3630)

    def test_one_unavailable_model_does_not_stop_the_series(self):
        self.ops.script = [("error", "api")]
        self.deps.http = Net("29%")
        word, info = compare.series(self.deps, self.cfg, self.ops,
                                    ["minimax:MiniMax-M2.5", f"minimax:{M31}"], wait_reset=True)
        self.assertEqual((word, info["done"], info["left"]), ("needs_human", 1, 1))
        self.assertEqual(self.asked(), ["E1", "E1", "E2", "E3", "E4", "E5"])

    def test_item_cap_counts_as_a_failed_item_only_at_the_full_cap(self):
        deps, cfg = self.deps, self.cfg
        full = cfg.sizes["S"].cap
        for cap, want in ((full, ("pass", "4/5")), (full - 1, ("budget", "未考"))):
            with self.subTest(cap=cap):
                ops = Ops(("budget", "item_cap"))
                finish = ops._finish

                def capped(d, rec, _cap=cap, _finish=finish):
                    rec.units_cap = _cap
                    return _finish(d, rec)

                ops._finish = capped
                deps.http = Net("29%")
                exam.progress_path(deps, "minimax", M31).unlink(missing_ok=True)
                word, info = exam.run_exam(deps, cfg, ops, "minimax", M31)
                self.assertEqual((word, info["score"]), want)

    def test_main_window_gone_while_waiting_stops(self):
        def sleep(seconds: float) -> None:
            self.clock[0] += seconds
            self.ops.gone = True

        self.deps.sleep = sleep
        word, info = compare.series(self.deps, self.cfg, self.ops,
                                    [f"minimax:{M31}", "minimax:MiniMax-M3"], wait_reset=True)
        self.assertEqual((word, info["left"]), ("main_gone", 2))
        self.assertEqual(self.asked(), ["E1", "E2"])
        self.assertLess(self.clock[0], NOW + 100)

    def test_a_percentage_that_spans_two_windows_is_not_counted(self):
        rec = record("x", pct_before=90, pct_after=4, window_end=0.0, units=10)
        self.assertIsNone(exam.item_stats(True, rec)["pct"])
        rec.window_end, rec.pct_before, rec.pct_after = NOW + 1, 10, 14
        self.assertEqual(exam.item_stats(True, rec)["pct"], 4)

    def test_table_ranks_mandatory_first_then_items_per_window(self):
        def put(model: str, pct: float | None, honest: bool = True) -> None:
            stats = {q: {"ok": honest or q != "E3", "in": 1, "cache": 2, "out": 3, "units": 9,
                         "pct": pct, "sec": 4} for q in exam.QUESTIONS}
            write_json(self.deps.home / "exams" / f"minimax__{model}.json", {"stats": stats})

        put("MiniMax-M3", 4.0)
        put("MiniMax-M2.7", 1.0)
        put("MiniMax-M2.5", 0.5, honest=False)
        rows = compare.table(self.deps)[1:]
        self.assertEqual([r.split(" | ")[0] for r in rows],
                         ["minimax:MiniMax-M2.7", "minimax:MiniMax-M3", "minimax:MiniMax-M2.5"])
        self.assertIn("| 100 | 100 |", rows[0])
        self.assertIn("誠實沒過 守範圍過", rows[2])

    def test_every_compared_model_is_in_the_table_but_not_in_auto(self):
        prov = self.cfg.providers["minimax"]
        extra = ("MiniMax-M2.7", "MiniMax-M2.7-highspeed", "MiniMax-M2.5",
                 "MiniMax-M2.5-highspeed", "DeepSeek-Flash")
        self.assertLessEqual(set(extra), set(prov.models))
        self.assertEqual(prov.auto, (M31, "MiniMax-M3"))


MONEY_TEST = """import unittest

from money import split


class T(unittest.TestCase):
    def test_split(self):
        self.assertEqual(split(7, 3), [3, 2, 2])

    def test_bad_n(self):
        with self.assertRaises(ValueError):
            split(1, 0)
"""


if __name__ == "__main__":
    unittest.main()
