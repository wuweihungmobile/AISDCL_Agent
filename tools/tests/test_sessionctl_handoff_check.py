#!/usr/bin/env python3
"""`handoff_check`／`handoff_pad`／`handoff_cols` 與 `seal` 掛點的驗收測試
（AutoSwitch AS-3：REQ-AS-11／12、E2E-AS-09／10；ADR-XPLAT-004 §2.20.1 D5）。

守的判準：交接包不只驗「有寫」，要驗「交代了什麼」——每則真人提示有處置、每支在飛代理被提及、
有未推提交就交代推送、有 K=1 待決卡就列進〈待掌舵者決定〉、下一步有指令、scratchpad 量不到不得
無聲通過。scratchpad 要新舊兩種佈局都量得到（新版 harness 路徑不含 sid）。
縫：假 runner／假名冊／tmp 圍籬；E2E 段用真行程（`tools/sessionctl.py handoff`）在沙盒目錄跑。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import types
import unittest
from _temp_scope import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_REPO / "tools"), str(_REPO / "tools" / "lib")]

import endurance_env  # noqa: E402
from _platform_helpers import sandbox_git_repo  # noqa: E402

from lib.sessionctl import handoff, handoff_check, handoff_cols, handoff_pad, seal  # noqa: E402
from lib.sessionctl import handoff_build as build  # noqa: E402

SID = "cccccccc-1111-2222-3333-444444444444"
AID = "a1b2c3d4e5f6a7b8c"
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
OK_MAIN = {"## 下一步確切指令": "`python tools/x.py`", "## 提示對帳": "#1-#3 已答"}


def _text(*, col10="- x", col12="（無）", col14="", col17="無", main=None) -> str:
    """最小交接包全文：機械層指定欄 ＋ 主控層（`main` 覆寫各節；預設節都有內容）。"""
    secs = {h: f"內容 {i}" for i, h in enumerate(handoff.SECTIONS)} | OK_MAIN | (main or {})
    body = "\n\n".join(f"{h}\n{b}" for h, b in secs.items() if b is not None)
    cols = {10: ("舊 scratchpad 檔案", col10), 12: ("在飛／被切代理", col12),
            14: ("未推提交與 CI", col14), 17: ("K=1 待決", col17)}
    mech = "\n\n".join(f"### {n} {t}\n{b}" for n, (t, b) in cols.items())
    return f"# 交接包\n\n## 機械層\n\n{mech}\n\n## 主控層\n\n{body}\n"


def _row(aid=AID, desc="Dev-WP6｜sessionctl") -> str:
    return f"- {aid}｜{desc}｜claude-x｜running｜ctx 1,000｜最後 2026-12-05"


class Recon(unittest.TestCase):
    """檢查①：〈提示對帳〉覆蓋 `.prompts.md` 每一則，且每則帶處置字樣（內容斷言）。"""

    def test_a_missing_number_is_named_and_a_range_covers_many(self) -> None:
        text = _text(main={"## 提示對帳": "#1 已答\n#3 進行中"})
        out = handoff_check.problems(text, 3)
        self.assertEqual(len(out), 1)
        self.assertIn("#2", out[0])
        self.assertEqual(handoff_check.problems(_text(), 3), [])  # `#1-#3 已答` 區間寫法

    def test_a_row_without_a_disposition_does_not_count(self) -> None:
        """WHY：只寫 `#2` 不交代處置＝等於沒對帳；舊碼只驗「存在」會放行。"""
        out = handoff_check.problems(_text(main={"## 提示對帳": "#1 已答\n#2 看過\n#3 已代決"}), 3)
        self.assertEqual(len(out), 1)
        self.assertIn("#2", out[0])
        self.assertIn("處置", out[0])

    def test_a_missing_section_and_zero_prompts(self) -> None:
        out = handoff_check.problems(_text(main={"## 提示對帳": None}), 2)
        self.assertTrue(any("缺〈提示對帳〉" in p for p in out))
        self.assertEqual(handoff_check.problems(_text(main={"## 提示對帳": None}), 0), [])


class AgentsPushK1Next(unittest.TestCase):
    def test_check2_every_column12_agent_must_be_named_in_the_main_layer(self) -> None:
        """檢查②：只在機械層出現不算（第 12 欄本來就列全部代理）；主控層提 id 前 8 碼或描述首詞。"""
        base = dict(col12=_row())
        out = handoff_check.problems(_text(**base), 3)
        self.assertEqual(len(out), 1)
        self.assertIn(AID[:8], out[0])
        for said in (f"{AID[:8]} 已交卷", "Dev-WP6 已重派"):
            ok = handoff_check.problems(_text(**base, main={"## 未完成": said}), 3)
            self.assertEqual(ok, [], said)

    def test_check3_unpushed_commits_need_a_push_status_in_the_main_layer(self) -> None:
        col14 = "- 未推提交：2 筆（`git log`）\n  - abc123 x\n  - def456 y"
        out = handoff_check.problems(_text(col14=col14), 3)
        self.assertEqual(len(out), 1)
        self.assertIn("2 筆", out[0])
        self.assertEqual(handoff_check.problems(
            _text(col14=col14, main={"## 未完成": "未推 2 筆，待 autopilot push"}), 3), [])
        self.assertEqual(handoff_check.problems(_text(col14="- 無未推提交（領先上游 0）"), 3), [])

    def test_check4_k1_cards_must_appear_in_the_pending_decision_section(self) -> None:
        col17 = "有 K=1 待決：\n- 待決卡號：PROP-SI-007"
        empty = handoff_check.problems(_text(col17=col17, main={"## 待掌舵者決定": ""}), 3)
        self.assertEqual(len(empty), 1)
        wrong = handoff_check.problems(_text(col17=col17, main={"## 待掌舵者決定": "別張卡"}), 3)
        self.assertEqual(len(wrong), 1)
        self.assertIn("PROP-SI-007", wrong[0])
        good = {"## 待掌舵者決定": "PROP-SI-007 須掌舵者親打"}
        self.assertEqual(handoff_check.problems(_text(col17=col17, main=good), 3), [])

    def test_check5_next_step_needs_a_command_and_unreadable_pad_is_a_defect(self) -> None:
        none = handoff_check.problems(_text(main={"## 下一步確切指令": "再看看"}), 3)
        self.assertEqual(len(none), 1)
        fence = {"## 下一步確切指令": "```\ngit status\n```"}
        self.assertEqual(handoff_check.problems(_text(main=fence), 3), [])
        pad = f"量不到：{handoff_pad.UNREADABLE}：X 不存在"
        bad = handoff_check.problems(_text(col10=pad), 3)
        self.assertTrue(any("scratchpad" in p for p in bad))
        ack = {"## 禁止事項": f"{handoff_pad.ACKNOWLEDGED}：已被清掉"}
        self.assertEqual(handoff_check.problems(_text(col10=pad, main=ack), 3), [])
        plain = "量不到：找不到 X（逐字稿也無 environment 附件）"
        self.assertEqual(handoff_check.problems(_text(col10=plain), 3), [])  # 根本解析不到不算缺陷


def _write_jsonl(path: Path, rows: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8")
    return path


def _env_att(pad: str) -> dict:
    return {"type": "attachment", "attachment": {
        "type": "environment", "snapshot": {"scratchpadDirectory": pad}}}


def _human(text: str, n: int = 0) -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "timestamp": f"2026-12-05T01:0{n}:00Z",
            "message": {"role": "user", "content": text}}


class _Fs(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="hcheck-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    def pad(self, *parts: str) -> Path:
        pad = self.tmp.joinpath(*parts, "scratchpad")
        pad.mkdir(parents=True)
        (pad / "RESTART_POINT.md").write_text("x", encoding="utf-8")
        (pad / "note.txt").write_text("y", encoding="utf-8")
        return pad


class ScratchpadLayouts(_Fs):
    """AS-3c：scratchpad 由逐字稿 `environment` 附件解析，新舊佈局皆可（E2E-AS-10 的沙盒形態）。"""

    def test_new_layout_without_sid_in_the_path_is_found_via_the_attachment(self) -> None:
        pad = self.pad("claude", "s", "914408378633")
        ts = _write_jsonl(self.tmp / f"{SID}.jsonl", [_env_att(str(pad)), _human("hi")])
        files, why = handoff_pad.pad_files(SID, self.tmp, ts)
        names = sorted(p.name for p in files)
        self.assertEqual((names, why), (["RESTART_POINT.md", "note.txt"], ""))
        self.assertIsNone(handoff_pad.pad_files(SID, self.tmp, None)[0], "沒有附件＝舊碼的失明")
        stars, _ = handoff_pad.star_files(SID, self.tmp, ts)
        self.assertEqual([p.name for p in stars], ["RESTART_POINT.md"])

    def test_legacy_layout_still_works_and_the_last_attachment_wins(self) -> None:
        self.pad("claude", "480c0aec144051b3", SID)
        files, _ = handoff_pad.pad_files(SID, self.tmp, None)
        self.assertEqual(len(files), 2)
        new = self.pad("claude", "s", "777")
        ts = _write_jsonl(self.tmp / f"{SID}.jsonl",
                          [_env_att(str(self.tmp / "gone")), _env_att(str(new))])
        self.assertEqual(handoff_pad.env_scratchpad(ts), new)

    def test_declared_but_unreadable_is_marked_and_undeclared_is_not(self) -> None:
        ts = _write_jsonl(self.tmp / f"{SID}.jsonl", [_env_att(str(self.tmp / "gone"))])
        files, why = handoff_pad.pad_files(SID, self.tmp / "none", ts)
        self.assertIsNone(files)
        self.assertIn(handoff_pad.UNREADABLE, why)
        _, plain = handoff_pad.pad_files(SID, self.tmp / "none", None)
        self.assertNotIn(handoff_pad.UNREADABLE, plain)

    def test_one_dangling_link_does_not_blind_the_whole_column(self) -> None:
        """WHY：2026-12-07 sid 66c8a0a7 真機——指向已刪 worktree 的 junction 讓舊碼 `rglob` 拋
        FileNotFoundError、整欄「量不到」、finalize 被擋；壞項要略過並具名列出。"""
        pad, target = self.pad("claude", "s", "88"), self.tmp / "gone_target"
        link = (target.mkdir(), pad / "dead")[1]
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True)
        else:
            os.symlink(target, link, target_is_directory=True)
        target.rmdir()
        ts = _write_jsonl(self.tmp / f"{SID}.jsonl", [_env_att(str(pad))])
        self.assertEqual(len(handoff_pad.pad_files(SID, self.tmp, ts)[0]), 2)
        text = handoff_pad.pad_text(SID, self.tmp, ts)
        self.assertIn(f"壞項已略過（懸空連結或讀不動）：{link}", text)

    def test_text_form_of_the_attachment_is_accepted_too(self) -> None:
        pad = self.pad("claude", "s", "5")
        att = {"type": "attachment", "attachment": {
            "type": "environment", "text": f"Scratchpad directory: {pad}\nother"}}
        self.assertEqual(handoff_pad.env_scratchpad(_write_jsonl(self.tmp / "t.jsonl", [att])), pad)


class Cols(_Fs):
    """AS-3a：第 14～17 欄的最小內容（有內容與「無」兩態）。"""

    @staticmethod
    def git(rows):
        return lambda *args: (rows, "" if rows is not None else "no upstream")

    def test_col14_lists_unpushed_commits_or_says_none_or_unknown(self) -> None:
        text = handoff_cols.col14(self.git(["abc1234 feat: x", "def5678 fix: y"]))
        self.assertIn("未推提交：2 筆", text)
        self.assertIn("abc1234", text)
        self.assertIn("量不到：", text.split("origin CI")[1])  # CI 誠實寫量不到並指路 ci_wait
        self.assertIn(handoff_cols.NO_UNPUSHED, handoff_cols.col14(self.git([])))
        self.assertIn("量不到：no upstream", handoff_cols.col14(self.git(None)))
        self.assertIn("無", handoff_cols.no_merged(self.git([])))
        self.assertIn("as-wp6", handoff_cols.no_merged(self.git(["* as-wp6", "  x"])))

    def test_col15_lists_background_shell_output_files(self) -> None:
        pad = self.pad("claude", "480c", SID)
        ts = _write_jsonl(self.tmp / f"{SID}.jsonl", [_env_att(str(pad))])
        self.assertTrue(handoff_cols.col15(SID, self.tmp, ts).startswith("無"))
        tasks = pad.parent / "tasks"
        tasks.mkdir()
        (tasks / "bg1.output").write_text("out", encoding="utf-8")
        text = handoff_cols.col15(SID, self.tmp, ts)
        self.assertIn("bg1.output", text)
        self.assertIn("3 bytes", text)
        self.assertIn("量不到", handoff_cols.col15(SID, self.tmp / "none", None))

    def test_col16_names_the_sdd_triple_overrides_and_masks_secrets(self) -> None:
        env = {"SDD_ACTIVE_VERSION": "0.99", "AUTOSDD_FOO": "1", "AUTOSDD_API_KEY": "s3cret"}
        text = handoff_cols.col16(env, SID, NOW)
        self.assertIn("SDD_ACTIVE_VERSION=0.99", text)
        self.assertIn("SDD_STATE_DIR=未設", text)
        self.assertIn("AUTOSDD_FOO=1", text)
        self.assertNotIn("s3cret", text)
        self.assertIn("無覆寫", handoff_cols.col16({}, SID, NOW))

    def test_col17_names_the_card_while_pending_and_clears_after_a_human_prompt(self) -> None:
        card = ("[PROP-SI-007] 提案｜x\n決定：核准 ／ 否決\n" + handoff.MAIN_MARK
                + "\n--- 以下不計入核心區 ---\n證據")
        say = {"type": "assistant", "message": {"content": [{"type": "text", "text": card}]}}
        ts = _write_jsonl(self.tmp / "a.jsonl", [_human("go"), say])
        self.assertIn("待決卡號：PROP-SI-007", handoff_cols.col17(ts))
        ts2 = _write_jsonl(self.tmp / "b.jsonl", [_human("go"), say, _human("核准", 5)])
        self.assertEqual(handoff_cols.col17(ts2), "無")
        self.assertIn("量不到", handoff_cols.col17(None))


class _Roster:
    def __init__(self, agents=()):
        self.agents = list(agents)

    def snapshot(self, session_id=None, **_kw):
        return {"session": session_id, "agents": self.agents}

    def render_snapshot(self, snap) -> str:
        return "（假名冊）"


def _quota(_now):
    axis = types.SimpleNamespace(kind="five_hour", pct=1.0, resets_at="x")
    return types.SimpleNamespace(axes=(axis,), measured_at="m", source="s")


class BacklogCheck(unittest.TestCase):
    """第 ⑥ 條（第七類停）：〈未完成〉條列項須帶 OI id；指標行判缺；「無」與散文不判。"""

    @staticmethod
    def check(body: str) -> list[str]:
        main = f"## 主控層\n## 未完成\n{body}\n## 下一步\nx"
        return handoff_check._check_backlog(main)  # noqa: SLF001

    def test_every_list_item_needs_an_oi_id(self) -> None:
        self.assertEqual(self.check("- 做 A（OI-20261207-001）\n2) 做 B OI-20261207-002"), [])
        self.assertEqual(len(self.check("- 做 A\n- 做 B（OI-20261207-001）")), 1)
        self.assertEqual(self.check("- 無\n無需處理的散文"), [])

    def test_pointer_to_a_previous_package_is_rejected(self) -> None:
        got = self.check("見 75c537aa_20261206T093913Z.md〈未完成〉2、4、5")
        self.assertTrue(got and "指標" in got[0], got)
        src = "75c537aa_20261206T093913Z"
        self.assertEqual(self.check(f"- 做 A（OI-20261207-001；源自 {src}）"), [])


#: 兩份真實交接包（sid 0fa05f9f，2026-12-08／09）〈未完成〉第 5 條原文：OI-20261209-007／-009 的成因
REAL_POINTER_LINES = ("5. 既有積壓見 `python tools/openitems.py backlog`。",
                      "5. 其他積壓：`python tools/openitems.py backlog`。")


class BacklogQueryPointer(unittest.TestCase):
    """指向 OIR 清單的指路句不是工作項：不登記，封存時推回要求移到〈下一步確切指令〉。"""

    def test_the_two_real_sentences_are_pointers_and_real_items_are_not(self) -> None:
        for line in REAL_POINTER_LINES:
            self.assertTrue(handoff_check.is_backlog_pointer(line), line)
        self.assertTrue(handoff_check.is_backlog_pointer("- 見 OPENITEMS_BACKLOG"))
        for work in ("- 修 OI-20261209-009 後跑 `python tools/openitems.py backlog`",  # OI id
                     "- 見 75c537aa_20261206T093913Z.md〈未完成〉2、4、5",  # 包名指標
                     "- 把 openitems.py backlog 的輸出逐項檢查並逐一結案處理後回報",  # 多餘動詞
                     "- 修 tools/lib/x.py 並跑 `python tools/openitems.py backlog`",  # 路徑
                     "- 修 A 的測試",
                     "- `python tools/openitems.py backlog` 與 `openitems.py list`"):
            self.assertFalse(handoff_check.is_backlog_pointer(work), work)

    def test_register_skips_it_but_still_registers_ordinary_items(self) -> None:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        seen: list[str] = []

        def runner(argv):
            seen.append(argv[argv.index("--title") + 1])
            return 0, f"open OI-20261207-{len(seen):03d}\n"
        for line in REAL_POINTER_LINES:
            main = f"## 未完成\n1. 修 X\n{line}\n## 下一步\nx"
            new, _ = handoff_backlog.register(main, package="p.md", sid="s", repo=Path("."),
                                              env={}, runner=runner)
            self.assertEqual(seen[-1], "修 X")
            self.assertIn(line, new.split("\n"), "指路句原樣保留、不回寫 OI id")
        self.assertEqual(len(seen), 2)

    def test_the_seal_check_names_the_fix_instead_of_a_missing_oi_id(self) -> None:
        for line in REAL_POINTER_LINES:
            got = BacklogCheck.check(f"1. 修 X（OI-20261207-001）\n{line}")
            self.assertEqual(len(got), 1, got)
            self.assertIn("〈下一步確切指令〉", got[0])
            self.assertNotIn("沒有 OIR 編號", got[0])
        self.assertEqual(len(BacklogCheck.check("1. 修 X")), 1, "一般無 id 工作項仍判缺")

    def test_long_titles_are_cut_at_punctuation_with_a_source_note(self) -> None:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        long = "，".join(f"第{i}段說明文字" for i in range(40))
        title = handoff_backlog._title(long)  # noqa: SLF001
        self.assertTrue(title.endswith("…（全文見 source）"), title)
        self.assertTrue(long.startswith(title.removesuffix("…（全文見 source）")), title)
        self.assertTrue(title.removesuffix("…（全文見 source）").endswith("文字"), "不斷在半句")
        self.assertEqual(handoff_backlog._title("短題名"), "短題名")  # noqa: SLF001


class UndoneEntrySlicing(unittest.TestCase):
    """自動登記只收〈未完成〉頂層條列項（QA P3-1；`handoff_check.undone_entries`）。
    WHY：子步驟、程式碼區塊內的 `- …`、「無（…）」變體被當獨立 work 項會污染 git 追蹤的 OIR。"""

    @staticmethod
    def items(body: str) -> list[str]:
        main = f"## 未完成\n{body}\n## 下一步\n- 不屬本節"
        return [t for _, t in handoff_check.undone_items(main)]

    def test_only_top_level_bullets_outside_code_fences_count(self) -> None:
        body = ("1. 修 X\n   - 子步驟 a\n\t- 子步驟 b\n```\n- 程式碼內的 dash\n```\n"
                "~~~\n2. 波浪圍欄內\n~~~\n- 修 Y")
        self.assertEqual(self.items(body), ["修 X", "修 Y"])

    def test_none_variants_are_not_items_but_still_occupy_a_number(self) -> None:
        for none in ("無", "無。", "無（已全數結案）", "無(見上)", "None", "n/a", "N/A。"):
            self.assertEqual(self.items(f"- {none}"), [], none)
        main = "## 未完成\n- 無\n- 修 Z\n## 下一步\nx"
        self.assertEqual(handoff_check.undone_items(main), [(2, "修 Z")])

    def test_register_opens_only_real_items_and_writes_ids_on_their_lines(self) -> None:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        seen: list[str] = []

        def runner(argv):
            seen.append(argv[argv.index("--title") + 1])
            return 0, f"open OI-20261207-{len(seen):03d}\n"
        main = "## 未完成\n- 無\n```\n- 程式碼內\n```\n1. 真項\n   - 子步驟\n## 下一步\n- 他節"
        new, _ = handoff_backlog.register(main, package="p.md", sid="s", repo=Path("."),
                                          env={}, runner=runner)
        self.assertEqual(seen, ["真項"])
        self.assertIn("1. 真項 （OI-20261207-001）", new)
        self.assertIn("- 程式碼內\n", new)
        self.assertIn("   - 子步驟", new)
        self.assertNotIn("他節 （", new)


class ResealReusesTheSameNumber(unittest.TestCase):
    """受測模組：`tools/lib/sessionctl/handoff_backlog.py`（OI-20261225-027）。

    WHY：主控層整份重貼、行尾 OI 編號被洗掉時，〈未完成〉同一條曾重複開 2～5 筆。"""

    TEXT = "18:30 額度重置後派獨立 QA 複驗第二批守衛"

    @staticmethod
    def row(number: int, title: str, state: str = "open", package: str = "p.md") -> dict:
        return {"id": f"OI-20261225-{number:03d}", "title": title, "state": state,
                "source": f"handoff:{package}#未完成-{number}", "opened_seq": number}

    def register(self, items: str, rows: list) -> tuple[str, list[str]]:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        opened: list[str] = []

        def runner(argv):
            opened.append(argv[argv.index("--title") + 1])
            return 0, f"open OI-20261226-{len(opened):03d}\n"
        new, _ = handoff_backlog.register(
            f"## 未完成\n{items}\n## 下一步\nx", package="p.md", sid="s", repo=Path("."),
            env={}, runner=runner, lister=lambda argv: (0, json.dumps(rows)))
        return new, opened

    def test_the_same_number_and_package_reuses_the_open_id(self) -> None:
        new, opened = self.register(f"1. {self.TEXT}（已排定）", [self.row(1, self.TEXT)])
        self.assertEqual(opened, [])
        self.assertIn("（OI-20261225-001）", new)

    def test_closed_other_package_or_another_job_under_that_number_opens_anew(self) -> None:
        for rows in ([self.row(1, self.TEXT, state="closed")],
                     [self.row(1, self.TEXT, package="q.md")],
                     [self.row(2, self.TEXT)],
                     [self.row(1, "清掉磁碟上的舊容器映像")]):
            with self.subTest(rows=rows):
                self.assertEqual(self.register(f"1. {self.TEXT}", rows)[1], [self.TEXT])

    def test_an_id_still_written_on_another_line_is_not_handed_out_twice(self) -> None:
        items = f"1. {self.TEXT}\n2. 修 Y（OI-20261225-001）"
        self.assertEqual(self.register(items, [self.row(1, self.TEXT)])[1], [self.TEXT])


class ResealAgainstTheRealCli(unittest.TestCase):
    """受測模組：`tools/lib/sessionctl/handoff_backlog.py`＋真 `openitems.py` 子行程（暫存帳本）。

    WHY：`list --json` 的 JSON 後面還有一行摘要，只用假外呼驗不到解析。"""

    def test_a_reseal_with_the_id_wiped_gets_the_same_id_back(self) -> None:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415

        main = "## 未完成\n1. 18:30 額度重置後派獨立 QA 複驗第二批守衛\n## 下一步\nx"
        with tempfile.TemporaryDirectory(prefix="AutoSDD_reseal_") as tmp:
            params = Path(tmp) / "docs/06_quality/OpenItems_Protocol"
            params.mkdir(parents=True)
            shutil.copy(Path(__file__).parents[2] / params.relative_to(tmp) / "params.json", params)
            first, _ = handoff_backlog.register(main, package="p.md", sid="s", repo=Path(tmp))
            second, notes = handoff_backlog.register(main, package="p.md", sid="s",
                                                     repo=Path(tmp))
        self.assertIn("（OI-", first, notes)
        self.assertEqual(second, first, notes)


class SandboxNeverWritesTheRealLedger(unittest.TestCase):
    """OI-20261210-012：沙盒 session（真 `claude -p`）封存時的收件把測試指令寫進正式帳本。"""

    MAIN = "## 主控層\n\n## 未完成\n- 第二次 echo PONG 尚未成功執行\n"

    def _opened(self, repo: Path, residence: str) -> list:
        from lib.sessionctl import handoff_backlog  # noqa: PLC0415
        calls: list = []
        with mock.patch.dict(os.environ, {"AUTOSDD_HANDOFF_DIR": residence}):
            handoff_backlog.register(self.MAIN, package="p.md", sid="s", repo=repo,
                                     runner=lambda argv: (calls.append(argv), (1, ""))[1])
        return calls

    def test_sandbox_residence_with_a_repo_outside_opens_nothing(self) -> None:
        sandbox = Path(tempfile.gettempdir()) / "AutoSDD_RealVerify_sbx_oi012"
        self.assertEqual(self._opened(Path(__file__).parents[2], str(sandbox / "handoff")), [])

    def test_a_ledger_inside_the_sandbox_or_a_normal_session_still_registers(self) -> None:
        sandbox = Path(tempfile.gettempdir()) / "AutoSDD_RealVerify_sbx_oi012"
        self.assertEqual(len(self._opened(sandbox / "repo", str(sandbox / "handoff"))), 1)
        normal = str(Path(tempfile.gettempdir()) / "plain-handoff")
        self.assertEqual(len(self._opened(Path(__file__).parents[2], normal)), 1)


class _Runner:
    """git log 回兩筆未推提交；其餘 git 回空。"""

    def __call__(self, argv, *, cwd=None, env=None, creationflags=0, wait=True):
        if "log" in argv:
            return 0, "abc1234 feat\ndef5678 fix\n", None
        return 0, "main\n" if "--abbrev-ref" in argv else "", None


class SealGate(_Fs):
    """E2E-AS-09（真 seal、假名冊與 runner）：缺項 rc 1、不寫 `.sealed`；補齊 rc 0 並寫封存戳。"""

    def setUp(self) -> None:
        super().setUp()
        pad = self.pad("claude", "s", "42")
        self.ts = _write_jsonl(self.tmp / f"{SID}.jsonl", [
            _env_att(str(pad)), _human("一", 1), _human("二", 2), _human("三", 3)])
        self.base, self.repo = self.tmp / "h", self.tmp / "repo"
        self.repo.mkdir()
        agent = {"id": AID, "description": "Dev-WP6", "state": "running", "owner_sid": SID}
        self.seams = {"runner": _Runner(), "roster_mod": _Roster([agent]), "quota_fn": _quota,
                      "temp_root": self.tmp, "repo": self.repo, "env": {}}

    def package(self, main: dict) -> Path:
        extra = {k: v for k, v in self.seams.items() if k not in ("repo", "env")}
        path = handoff.ensure_mechanical(SID, self.ts, now=NOW, base=self.base, repo=self.repo,
                                         env={}, **extra)
        head = path.read_text(encoding="utf-8").split(handoff.MAIN_MARK)[0]
        body = "\n\n".join(f"{h}\n{b}" for h, b in main.items())
        path.write_text(f"{head}{handoff.MAIN_MARK}\n\n{body}\n", encoding="utf-8")
        return path

    def main(self, **over) -> dict:
        base = {h: f"內容 {i} `cmd`" for i, h in enumerate(handoff.SECTIONS)}
        done = f"{AID[:8]} 已交卷；未推 2 筆"
        base.update({"## 提示對帳": "#1 已答\n#3 已答", "## 未完成": done})
        return base | over

    def test_missing_number_blocks_the_seal_and_filling_it_passes(self) -> None:
        path = self.package(self.main())
        rc, problems = seal.seal(path, transcript=self.ts, now=NOW, **self.seams)
        self.assertEqual(rc, 1)
        self.assertTrue(any("#2" in p for p in problems), problems)
        self.assertFalse(seal.sealed_path(path).exists())
        self.assertFalse(seal.sidecar_path(path).exists(), "驗不過什麼都不寫")
        fixed = self.main(**{"## 提示對帳": "#1 已答\n#2 進行中\n#3 已答"})
        path.write_text(path.read_text(encoding="utf-8").split(handoff.MAIN_MARK)[0]
                        + f"{handoff.MAIN_MARK}\n\n" + "\n\n".join(
                            f"{h}\n{b}" for h, b in fixed.items()) + "\n", encoding="utf-8")
        self.assertEqual(seal.seal(path, transcript=self.ts, now=NOW, **self.seams)[0], 0)
        self.assertTrue(seal.sealed_path(path).exists())

    def test_an_unmentioned_agent_and_unpushed_commits_each_block_the_seal(self) -> None:
        silent = self.main(**{"## 提示對帳": "#1-#3 已答", "## 未完成": "無"})
        path = self.package(silent)
        rc, problems = seal.seal(path, transcript=self.ts, now=NOW, **self.seams)
        self.assertEqual(rc, 1)
        joined = "\n".join(problems)
        self.assertIn(AID[:8], joined)  # 檢查②
        self.assertIn("2 筆未推提交", joined)  # 檢查③

    def test_undone_items_are_registered_in_oir_and_pointers_block_the_seal(self) -> None:
        # 第七類停：〈未完成〉逐條落成 OIR（id 回寫進包）；「見某交接包」指標不得跨棒傳遞
        calls: list[list[str]] = []

        def oir(argv):
            calls.append(argv)
            return 0, f"open OI-20261207-{len(calls):03d}\n"
        undone = (f"{AID[:8]} 已交卷；未推 2 筆\n1. 修 X\n2. 〔人決:eyes〕目視 Y\n"
                  "3. 見 75c537aa_20261206T093913Z.md〈未完成〉2、4、5")
        path = self.package(self.main(**{"## 提示對帳": "#1-#3 已答", "## 未完成": undone}))
        rc, problems = seal.seal(path, transcript=self.ts, now=NOW, backlog_runner=oir,
                                 **self.seams)
        self.assertEqual(rc, 1)
        self.assertTrue(any("指標" in p for p in problems), problems)
        text = path.read_text(encoding="utf-8")
        self.assertIn("修 X （OI-20261207-001）", text)
        self.assertIn("--human-reason", calls[1])
        self.assertEqual(len(calls), 2, "指標行不登記")
        path.write_text(re.sub(r"(?m)^3\. 見.*\n", "", text), encoding="utf-8")
        rc, _ = seal.seal(path, transcript=self.ts, now=NOW, backlog_runner=oir, **self.seams)
        self.assertEqual((rc, len(calls)), (0, 2), "重試不得重複登記")

    def test_the_mechanical_layer_has_the_seventeen_columns_with_real_content(self) -> None:
        path = self.package(self.main())
        text = path.read_text(encoding="utf-8")
        for number, title in enumerate(build.MECH_HEADINGS, 1):
            self.assertIn(f"### {number} {title}\n", text)
        self.assertIn("RESTART_POINT.md", text.split("### 11 ")[0].split("### 10 ")[1])
        self.assertIn("未推提交：2 筆", text)
        self.assertIn("git branch --no-merged", text)


class RepoOfTest(_Fs):
    """量測 repo 根的優先序：明給 ＞ 包檔頭記的現存目錄 ＞ 本 repo（封存不再量錯 repo）。"""

    def test_explicit_then_recorded_then_own_repo(self) -> None:
        pkg = self.tmp / "p.md"
        pkg.write_text(f"## 機械層\n\n### 1 x\n- repo 根：{self.tmp}\n", encoding="utf-8")
        self.assertEqual(handoff.repo_of(pkg), self.tmp)
        self.assertEqual(handoff.repo_of(pkg, self.tmp / "e"), self.tmp / "e")
        pkg.write_text("- repo 根：" + str(self.tmp / "gone") + "\n", encoding="utf-8")
        self.assertEqual(handoff.repo_of(pkg), handoff._REPO)
        self.assertEqual(handoff.repo_of(self.tmp / "none.md"), handoff._REPO)


class RealProcessE2E(_Fs):
    """E2E-AS-09／10 的真行程段：`tools/sessionctl.py handoff --build／--finalize` 在沙盒目錄跑
    （AUTOSDD_HANDOFF_DIR、CLAUDE_CONFIG_DIR 皆指向 tmp，不碰真的 `~/.autosdd`）。"""

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, endurance_env.HANDOFF_DIR_ENV: str(self.tmp / "handoff"),
               "CLAUDE_CONFIG_DIR": str(self.tmp / "claude_home"),
               endurance_env.TRACE_DIR_ENV: str(self.tmp / "trace"), "PYTHONUTF8": "1"}
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        return subprocess.run([sys.executable, str(_REPO / "tools" / "sessionctl.py"), "handoff",
                               *args], env=env, capture_output=True, text=True, encoding="utf-8",
                              timeout=120, check=False, cwd=str(_REPO))

    def build_pkg(self, repo: Path) -> tuple[Path, str]:
        """在沙盒 repo（`--repo`）上真行程 `--build`；回 `(包路徑, 機械層全文)`。"""
        # 逐字稿放短他 slug（harness_feed 依 sid 查同層 slug）：真 slug 會把沙盒路徑
        # 再重複一次，autopilot 巢狀暫存目錄下超過 Windows MAX_PATH（2026-12-06 合入實紅）
        pad = self.pad("claude", "s", "9001")
        _write_jsonl(self.tmp / "claude_home" / "projects" / "s" / f"{SID}.jsonl", [
            _env_att(str(pad)), _human("一", 1), _human("二", 2), _human("三", 3)])
        built = self.run_cli("--build", "--session-id", SID, "--repo", str(repo))
        self.assertEqual(built.returncode, 0, built.stderr)
        pkg = Path(built.stdout.strip().splitlines()[-1])
        self.assertTrue(str(pkg).startswith(str(self.tmp / "handoff")), pkg)  # 沙盒圍籬
        return pkg, pkg.read_text(encoding="utf-8")

    @staticmethod
    def write_main(pkg: Path, sections: dict) -> None:
        lead = pkg.read_text(encoding="utf-8").split(handoff.MAIN_MARK)[0]
        pkg.write_text(f"{lead}{handoff.MAIN_MARK}\n\n" + "\n\n".join(
            f"{h}\n{b}" for h, b in sections.items()) + "\n", encoding="utf-8")

    def test_build_finalize_with_a_real_process(self) -> None:
        repo = sandbox_git_repo(self.tmp / "r0")  # 領先上游 0：結果不受本機真 repo 現況影響
        pkg, text = self.build_pkg(repo)
        self.assertIn("RESTART_POINT.md", text, "新佈局 scratchpad 在真行程下也量得到")
        self.assertEqual(text.count("\n### "), 17)
        self.assertIn(handoff_cols.NO_UNPUSHED, text)
        sections = {h: f"內容 `cmd` {i}" for i, h in enumerate(handoff.SECTIONS)}
        sections["## 提示對帳"] = "#1 已答\n#3 已答"
        self.write_main(pkg, sections)
        bad = self.run_cli("--finalize", str(pkg))
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("#2", bad.stdout)
        self.assertFalse(seal.sealed_path(pkg).exists())
        sections["## 提示對帳"] = "#1-#3 已答"
        self.write_main(pkg, sections)
        good = self.run_cli("--finalize", str(pkg))
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertTrue(seal.sealed_path(pkg).exists())

    def test_unpushed_commits_block_a_real_finalize_until_the_push_status_is_stated(self) -> None:
        """REQ-AS-12 檢查③的擋／放兩個方向（沙盒 repo 領先上游 2 筆；與本機真 repo 現況無關）。"""
        pkg, text = self.build_pkg(sandbox_git_repo(self.tmp / "r2", unpushed=2))
        self.assertIn("未推提交：2 筆", text)
        sections = {h: f"內容 `cmd` {i}" for i, h in enumerate(handoff.SECTIONS)}
        sections["## 提示對帳"] = "#1-#3 已答"
        self.write_main(pkg, sections)
        bad = self.run_cli("--finalize", str(pkg))
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("2 筆未推提交", bad.stdout)
        self.assertFalse(seal.sealed_path(pkg).exists())
        sections["## 未完成"] = "未推 2 筆，推送由 autopilot push 負責"
        self.write_main(pkg, sections)
        good = self.run_cli("--finalize", str(pkg))
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertTrue(seal.sealed_path(pkg).exists())

    def replay_backlog_pointer(self, line: str) -> None:
        """OI-20261209-007／-009 的真行程重放：原文擋封存、沙盒 OIR 無 open 事件；改寫後放行。"""
        repo = sandbox_git_repo(self.tmp / "rp")
        # 沙盒 OIR 要真能 open（缺協定參數檔時 open rc 3，下面「無 open 事件」會是空洞斷言）
        src = _REPO / "docs" / "06_quality" / "OpenItems_Protocol"  # 唯讀來源；寫入目的在沙盒
        shutil.copytree(src, repo / "docs" / "06_quality" / "OpenItems_Protocol")
        pkg, _ = self.build_pkg(repo)
        sections = {h: f"內容 `cmd` {i}" for i, h in enumerate(handoff.SECTIONS)}
        sections["## 提示對帳"] = "#1-#3 已答"
        sections["## 未完成"] = line
        self.write_main(pkg, sections)
        bad = self.run_cli("--finalize", str(pkg))
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("〈下一步確切指令〉", bad.stdout)
        ledgers = list(repo.rglob("OpenItems_Event_Ledger.jsonl"))
        self.assertTrue(
            all('"ev": "open"' not in p.read_text(encoding="utf-8") for p in ledgers), ledgers)
        self.assertFalse(seal.sealed_path(pkg).exists())
        sections["## 未完成"] = "無"
        sections["## 下一步確切指令"] = "`python tools/openitems.py backlog`"
        self.write_main(pkg, sections)
        good = self.run_cli("--finalize", str(pkg))
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)

    def test_the_007_sentence_blocks_a_real_finalize(self) -> None:
        self.replay_backlog_pointer(REAL_POINTER_LINES[0])

    def test_the_009_sentence_blocks_a_real_finalize(self) -> None:
        self.replay_backlog_pointer(REAL_POINTER_LINES[1])


if __name__ == "__main__":
    unittest.main()
