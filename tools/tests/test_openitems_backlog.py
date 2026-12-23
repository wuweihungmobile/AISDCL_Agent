"""`tools/lib/openitems/backlog.py`：OIR `work` 類可自主積壓、`human_reason`、`snooze`／`claim`。

WHY：human 曾是開發工作的停車場，完成閘只數 undriven，主控自認完成而積壓閒置六小時。這裡釘死：
「需要開發」不能偽裝成人決；暫緩有期限；他 session 的 claim 排除；積壓清單由真 CLI 讀得到。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from _temp_scope import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.openitems import backlog, gate  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
_SRC = "docs/02_architecture/Root_Layout_and_Module_Placement.md#x"
_NOW = datetime.now().astimezone()


def _row(i: str, **kw) -> dict:
    base = {"id": i, "title": f"t{i}", "source": _SRC, "opened": f"2026-12-0{i}T00:00:00+08:00",
            "snooze_until": None, "claim": None}
    return base | kw


class ActionableTest(unittest.TestCase):
    def pick(self, rows, sid="me", alive=None) -> list[str]:
        state = gate.State(work=rows)
        return [i.id for i in backlog.actionable(state, sid, _NOW, alive)]

    def test_snooze_expires_by_itself(self) -> None:
        soon = (_NOW + timedelta(hours=1)).isoformat()
        past = (_NOW - timedelta(hours=1)).isoformat()
        self.assertEqual(self.pick([_row("1", snooze_until=soon), _row("2", snooze_until=past)]),
                         ["2"])

    def test_other_sessions_live_claim_is_excluded_until_it_lapses(self) -> None:
        def claim(by, mins):
            return {"by": by, "ts": (_NOW - timedelta(minutes=mins)).isoformat()}
        rows = [_row("1", claim=claim("sid:other", 5)), _row("2", claim=claim("sid:other", 500)),
                _row("3", claim=claim("sid:me", 5))]
        self.assertEqual(self.pick(rows), ["2", "3"])  # TTL 內他人排除；過期釋放；自己的不排除
        self.assertEqual(self.pick(rows, alive=lambda by: True), ["3"])  # 注入「還活著」優先
        self.assertEqual(self.pick(rows, alive=lambda by: False), ["1", "2", "3"])

    def test_unreadable_oir_is_not_an_empty_backlog(self) -> None:
        self.assertEqual(backlog.actionable(None, "me", _NOW), [])
        self.assertIsNone(backlog.load(Path(tempfile.gettempdir()) / "no_such_root_706"))


class BacklogCliE2E(unittest.TestCase):
    """真行程 `tools/openitems.py`＋`tools/lib/openitems/verbs.py`：立案→claim→snooze→close。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="oi706_"))
        self.addCleanup(shutil.rmtree, self.root, True)
        dest = self.root / "docs" / "06_quality" / "OpenItems_Protocol"
        dest.mkdir(parents=True)
        shutil.copy(_REPO / "docs/06_quality/OpenItems_Protocol/params.json", dest)
        self.env = {**os.environ, "AUTOSDD_TRACE_DIR": str(self.root / "trace")}

    def cli(self, *args: str) -> tuple[int, str]:
        proc = subprocess.run(
            [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(self.root),
             *args, *(["--by", "sid:me"] if args[0] in ("open", "close", "claim", "snooze")
                      else [])], capture_output=True, text=True, encoding="utf-8", env=self.env,
            check=False)
        return proc.returncode, proc.stdout + proc.stderr

    def open_work(self, title="開發 A") -> str:
        rc, out = self.cli("open", "--kind", "work", "--title", title, "--source", _SRC,
                           "--scope", "t")
        self.assertEqual(rc, 0, out)
        return out.split()[1]

    def test_work_lifecycle_through_the_real_cli(self) -> None:
        oid = self.open_work()
        self.assertIn("OPENITEMS_BACKLOG=n=1 top=" + oid, self.cli("backlog")[1])
        # 他人 claim ⇒ 我的清單排除；暫緩 ⇒ 排除；結案需證據
        self.assertEqual(self.cli("claim", oid)[0], 0)
        self.assertIn("n=0", self.cli("backlog", "--sid", "other")[1])
        far = (_NOW + timedelta(days=30)).isoformat(timespec="seconds")
        why = ("--why", "等外部服務回覆中")
        self.assertEqual(self.cli("snooze", oid, "--until", far, *why)[0], 2)
        near = (_NOW + timedelta(hours=2)).isoformat(timespec="seconds")
        self.assertEqual(self.cli("snooze", oid, "--until", near, *why)[0], 0)
        self.assertIn("n=0", self.cli("backlog", "--sid", "me")[1])
        self.assertEqual(self.cli("close", oid)[0], 2)
        self.assertEqual(self.cli("close", oid, "--evidence", "commit abcdef1234")[0], 0)
        self.assertIn("n=0 top=none", self.cli("backlog")[1])

    def test_human_needs_an_enumerated_reason_never_need_dev(self) -> None:
        common = ("open", "--kind", "human", "--title", "目視", "--source", _SRC, "--scope", "t",
                  "--why-not-auto", "須真互動視窗目視")
        self.assertEqual(self.cli(*common)[0], 2)
        self.assertEqual(self.cli(*common, "--human-reason", "need_dev")[0], 2)
        self.assertEqual(self.cli(*common, "--human-reason", "eyes")[0], 0)
        oid = self.open_work("其實是開發")
        rc, out = self.cli("convert", oid, "--kind", "human", "--why", "先當人決試試看")
        self.assertEqual(rc, 2, out)  # convert 同樣強制理由
        self.assertIn("human_reason_missing=0", self.cli("check")[1])

    def test_handoff_human_source_is_only_for_the_seal_registration_shape(self) -> None:
        """`handoff:` 前綴的 human 來源不是任意繞過白名單的出口（QA P3-4；`ledger.py`）。
        封存自動登記（`handoff_backlog._argv`）產生的整組形狀放行；任何一處不同 ⇒ rc 2。"""
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        argv = handoff_backlog._argv(self.root, "sid1", "pkg.md", 3, "〔人決:permission〕手刪舊樹")
        sent = argv[argv.index("open"):]  # 與封存同一組參數，經真 CLI 立案
        sent = [a for a in sent if a != "--by"]
        by = sent.index("sid:sid1")
        del sent[by]
        self.assertEqual(self.cli(*sent)[0], 0, sent)
        for flag, bad in (("--scope", "t"), ("--source", "handoff:../x#未完成-1"),
                          ("--why-not-auto", "我就是想繞過白名單的理由")):
            tweaked = list(sent)
            tweaked[tweaked.index(flag) + 1] = bad
            rc, out = self.cli(*tweaked)
            self.assertEqual(rc, 2, f"{flag} 改成 {bad!r} 仍放行：{out}")
        from lib.openitems import ledger  # noqa: PLC0415

        ev = {"source": "handoff:p.md#未完成-1", "scope": "handoff", "by": "human",
              "why_not_auto": ledger.HANDOFF_HUMAN_WHY + "x）"}
        self.assertFalse(ledger._is_seal_human(ev, ev["source"]))  # by 不是 sid:
        self.assertTrue(ledger._is_seal_human({**ev, "by": "sid:a"}, ev["source"]))


if __name__ == "__main__":
    unittest.main()
