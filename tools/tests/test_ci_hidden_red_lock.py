"""workflow 裡「紅了也不會紅」的寫法一律具名列管（APD §21.12 十一；REQ-AP-CI-54；AC-CI-54f）。

WHY：job 層 `continue-on-error`、步驟層 `continue-on-error`、`|| true` 都能把失敗藏成綠勾。job 層的由
看板逐支查 job 列入（`model.HIDDEN_WORKFLOWS`）；步驟層與 `|| true` 連 GitHub 的 job 結論都是綠，看板
看不到，所以只准出現在下表，每一筆寫明為什麼蓋掉的不是紅。新增一處就紅，逼人先回答這個問題。
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_REPO / "tools"), str(_REPO / "tools" / "lib")]

from lib.ciwait.model import HIDDEN_WORKFLOWS  # noqa: E402

_UPLOAD = "只上傳報告；配額用完不代表檢查失敗，檢查結果由前面的步驟決定"
_ALERT = "nightly 紅的收尾動作；nightly 本身的紅由看板查 job 層列入"
#: (檔名, job) → 步驟層 continue-on-error 的理由；同一 job 的支數也釘住。
STEP_ALLOWED = {
    ("aisdlc-sdd-arch-fitness", "pr-advisory"): (1, _UPLOAD),
    ("aisdlc-sdd-arch-fitness", "nightly-strict"): (1, _UPLOAD),
    ("aisdlc-sdd-ci", "offline-gate"): (1, _UPLOAD),
    ("aisdlc-sdd-drift-daily", "daily"): (1, _UPLOAD),
    ("aisdlc-sdd-fsm-chaos-nightly", "chaos"): (1, _UPLOAD),
    ("aisdlc-sdd-fsm-chaos-nightly", "chaos-latest"): (1, _UPLOAD),
    ("aisdlc-sdd-fsm-chaos-nightly", "track-streak-and-lock"): (
        2, "只在 chaos 已經紅時才跑的開單與鎖分支；run 本來就是紅的"),
    ("macos-compat-ci", "macos-nightly-full"): (1, "印 runner 預設態的診斷，不是檢查"),
    ("macos-compat-ci", "macos-nightly-alert"): (1, _ALERT),
    ("windows-compat-ci", "windows-nightly-alert"): (1, _ALERT),
}
#: (檔名, job) → `|| true` 的行數與理由。
TRUE_ALLOWED = {
    ("aisdlc-sdd-artifact-cleanup", "cleanup"): (2, "刪過期 artifact；刪不掉下次再刪，沒有檢查被蓋掉"),
    ("aisdlc-sdd-fsm-chaos-nightly", "chaos-latest"): (1, "worker 數量不到就用預設值，只影響快慢"),
    ("macos-compat-ci", "macos-smoke"): (7, "取值用：沒設定就是空字串，下一行會拿它斷言"),
    ("macos-compat-ci", "macos-nightly-full"): (4, "三行診斷、一行取值後斷言"),
    ("windows-compat-ci", "windows-smoke"): (2, "取值用：沒設定就是空字串，下一行會拿它斷言"),
}
_TRUE = re.compile(r"\|\|\s*(?:true|:)(?=\s|\)|\"|'|;|$)")


def _hidden_lines(script: str) -> int:
    return sum(1 for ln in script.splitlines()
               if not ln.lstrip().startswith("#") and _TRUE.search(ln.split(" #")[0]))


class TestHiddenRed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import yaml  # noqa: PLC0415 — 零相依沙箱裡其餘測試照收

        cls.docs = {p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
                    for p in sorted((_REPO / ".github" / "workflows").glob("*.yml"))}

    def jobs(self):
        for name, doc in self.docs.items():
            for jid, job in doc["jobs"].items():
                yield name, doc, jid, job

    def test_every_job_that_hides_its_red_is_on_the_board_watch_list(self):
        """拿掉 `HIDDEN_WORKFLOWS` 任一筆、或別的 workflow 新增 job 層 continue-on-error ⇒ 紅。"""
        hiding = {doc["name"] for _n, doc, _j, job in self.jobs() if job.get("continue-on-error")}
        self.assertEqual(hiding, set(HIDDEN_WORKFLOWS))

    def test_the_watched_events_are_the_ones_that_run_the_hiding_job(self):
        for _n, doc, jid, job in self.jobs():
            if not job.get("continue-on-error"):
                continue
            events = HIDDEN_WORKFLOWS[doc["name"]]
            named = set(re.findall(r"github\.event_name == '(\w+)'", str(job.get("if", ""))))
            self.assertEqual(set(events), named, f"{doc['name']}/{jid} 的 if 與監看事件不一致")

    def test_step_level_hiding_is_a_closed_list(self):
        got = {}
        for name, _doc, jid, job in self.jobs():
            count = sum(1 for s in job.get("steps") or [] if s.get("continue-on-error"))
            if count:
                got[(name, jid)] = count
        self.assertEqual(got, {k: n for k, (n, _why) in STEP_ALLOWED.items()})

    def test_or_true_is_a_closed_list(self):
        got = {}
        for name, _doc, jid, job in self.jobs():
            count = sum(_hidden_lines(s.get("run") or "") for s in job.get("steps") or [])
            if count:
                got[(name, jid)] = count
        self.assertEqual(got, {k: n for k, (n, _why) in TRUE_ALLOWED.items()})

    def test_every_exception_says_why(self):
        for table in (STEP_ALLOWED, TRUE_ALLOWED):
            for key, (_count, why) in table.items():
                self.assertGreater(len(why), 8, key)

    def test_arch_fitness_reddens_on_failure_and_on_a_crash(self):
        """S2 P1-7：PR 檢查尾端的 `|| true` 使它永遠綠。"""
        for jid in ("pr-advisory", "nightly-strict"):
            job = self.docs["aisdlc-sdd-arch-fitness"]["jobs"][jid]
            text = "\n".join(s.get("run") or "" for s in job["steps"])
            self.assertIn("--strict", text)
            self.assertIn("-ge 2", text)
            self.assertRegex(text, r"\[ ! -s \S*arch-fitness\.json \]", f"{jid}：崩潰也要紅")


if __name__ == "__main__":
    unittest.main()
