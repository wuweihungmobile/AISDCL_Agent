#!/usr/bin/env python3
"""tools/shard_census.py — 分片全套的「全集級 skip 判準」彙總（DEF-200-593；薄殼）。

用法：python tools/shard_census.py <分片紀錄目錄>
  目錄內須有每一片 `tools/run_root_unittests.py` 在 `AUTOSDD_TEST_SHARD=i/N` 加
  `AUTOSDD_TEST_SHARD_OUT=<目錄>` 下留下的 `shard-<i>-of-<N>.json`。

為何存在：skip 天花板／M6 id 集合／豁免表 stale 是**全集級**判準——單片只看得到自己那一份
skip，天花板永遠不會紅（失去「skip 變多」偵測）、M6 集合永遠漂移（誤紅）。分片 runner 因此
在這三項上延後（`tools/lib/suite_shard.py::judge`），本工具把各片紀錄合併成一個 result 後，
呼叫與未分片時**同一組函式**判（`run_root_unittests.report_skip_census`／
`report_windows_skip_tag_exemption_problems`），並先驗分片機制本身：缺片、切分摘要不符、
各片測試集合有交集或聯集≠全集一律 rc=1。判準與 WHY 全文＝`tools/lib/suite_shard.py`。
另加：彙總時把各片**實測**分鐘數與該平台 workflow 的 `timeout-minutes` 比，占比達 75% 就印
`SHARD_BUDGET=warn` 與一行 GitHub 註記——**只警告、不影響 rc**（逼近上限不是壞掉，是「該加
一片」的訊號；真的逾時時 GitHub 會取消該 job，事後才知道就來不及加片了）。
rc：0 通過；1 判準不合格；2 用法錯誤。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import suite_shard  # noqa: E402
import windows_skip_tags  # noqa: E402

import _stdio_utf8  # noqa: E402,F401  # Windows 非 UTF-8 終端 print(✅/❌) 防崩潰保護
import run_root_unittests as runner  # noqa: E402

#: repo 根（`.github/workflows/` 的上層）——分片 workflow 的 `timeout-minutes` 從這裡讀。
_REPO_ROOT = Path(__file__).resolve().parent.parent
_WORKFLOW_DIR = _REPO_ROOT / ".github" / "workflows"


def report_budget(directory: Path, platform: str) -> None:
    """印各片**實測**分鐘數 vs 該平台 job 的上限；逼近就警告（**只警告、不影響 rc**）。

    `platform` ＝分片實際跑的 OS（`win32`／`darwin`／`linux`），決定對照哪條 workflow 的
    `timeout-minutes`（分片的機器與彙總的機器可以不同，故取自分片紀錄而非執行機）。
    讀不到（`OSError`）或算不出（`ValueError`）時印 `SHARD_BUDGET=unknown` 與一行 GitHub
    註記就收手：量不到不是壞掉，不該讓整個彙總 job 紅燈。
    """
    try:
        if platform not in suite_shard.SHARD_WORKFLOWS:
            raise ValueError(f"未知的分片平台：{platform!r}")
        wf = _WORKFLOW_DIR / suite_shard.SHARD_WORKFLOWS[platform]
        limit = suite_shard.job_limit_minutes(wf.read_text(encoding="utf-8"))
        records = [json.loads(p.read_text(encoding="utf-8"))
                   for p in sorted(Path(directory).glob("shard-*-of-*.json"))]
        if not records:
            raise ValueError(f"{directory} 內沒有 shard-*-of-*.json")
        b = suite_shard.budget(records, limit)
    except (OSError, ValueError) as exc:
        reason = str(exc)
        print(f"SHARD_BUDGET=unknown reason={reason}")
        print(f"::warning title=分片時間量不到::{reason}")
        return
    print(f"SHARD_BUDGET={'warn' if b['warn'] else 'ok'} shard={b['heaviest']} "
          f"minutes={b['minutes']} limit={b['limit']} pct={b['pct']}")
    if b["warn"]:
        # macOS 不能靠加片：GitHub 同時只給約 5 台，再多一片就排不到機器
        todo = ("先看這次是不是重跑而改用較慢的 Intel；不是的話要減慢的測試，不要加片"
                if platform == "darwin" else "請把該 workflow 的 matrix.shard 加一片")
        print(f"::warning title=分片接近時間上限::最重的第 {b['heaviest']} 片實測 "
              f"{b['minutes']} 分，占上限 {b['limit']} 分的 {b['pct']}%；{todo}")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("用法：python tools/shard_census.py <分片紀錄目錄>", file=sys.stderr)
        return 2
    tests = runner._flatten(runner.discover_suite(runner._TESTS_DIR))
    known_ids = {t.id() for t in tests}  # 取在任何 run() 之前（見 windows_skip_tags 同款陷阱）
    merged, problems = suite_shard.merge_records(Path(argv[0]), tests)
    # OI-20261217-029：豁免表 stale 判準以「執行機是否 Windows」早退；彙總機與分片的 Windows 性
    # 不同時它判的不是分片的平台 ⇒ 直接紅（剖面鍵則由紀錄平台帶入，見下方 report_skip_census）。
    plat = getattr(merged, "platform", None)
    if plat and plat.startswith("win") != windows_skip_tags.running_on_windows():
        problems.append(f"彙總 job 與分片的 Windows 性不同（分片={plat}、彙總={sys.platform}）"
                        "：豁免表判準須在同屬性的 OS 上跑")
    if problems:
        print(f"{suite_shard.SELFCHECK_HEADER_PREFIX}（{len(problems)} 項）：", file=sys.stderr)
        for msg in problems:
            print(f"{suite_shard.PROBLEM_LINE_PREFIX}{msg}", file=sys.stderr)
        return 1
    print(f"✅ 分片機制自檢通過：{len(known_ids)} 支測試、各片無交集、聯集＝全集、"
          f"合併後實跑 {merged.testsRun} 支、skip {len(merged.skipped)} 支")
    report_budget(Path(argv[0]), plat or sys.platform)
    census_rc = runner.report_skip_census(merged, runner._TESTS_DIR, platform=plat)
    exempt = runner.report_windows_skip_tag_exemption_problems(merged, known_ids=known_ids)
    return 1 if census_rc or exempt else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
