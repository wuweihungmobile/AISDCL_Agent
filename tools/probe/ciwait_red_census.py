#!/usr/bin/env python3
"""CI-09 歸因普查探針（唯讀）：main 上的紅 run × OIR 帳 ⇒ 類別計數、紅到綠時差、未覆蓋紅。

用法：
    python tools/probe/ciwait_red_census.py --since-days 14
    python tools/probe/ciwait_red_census.py --runs-json <錄製的 gh run list JSON> --no-classify

唯讀保證：只呼叫 `gh run list`／`gh api`／`gh run view`（GET 類）；OIR 帳只讀；
**不寫任何帳、不 rerun**。判準全在 `tools/lib/ciwait/census.py`（本檔只做 I/O）。
類別來源：預設對每個紅 SHA 的紅 run 做失敗擷取（`ciwait.failures`，最多 `--max-classify`
個 SHA，其餘計 unknown——誠實不猜）；`--no-classify` 全計 unknown。
母體只含 `--branch`（預設 main）上的 run，`ci-e2e/**` 等探針分支不計入。
末行 `CI_CENSUS_VERDICT=…`；rc 0＝普查完成（紅的多寡不影響 rc，這是量測不是閘門）；
3＝讀不到母體。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "lib"))
import _stdio_utf8  # noqa: E402, F401
from lib.ciwait import capacity, census, failures  # noqa: E402
from lib.ciwait.ghio import default_runner, gh_json  # noqa: E402

_LEDGER = _TOOLS.parent / "docs" / "06_quality" / "OpenItems_Event_Ledger.jsonl"
_FIELDS = "databaseId,workflowName,conclusion,status,headSha,headBranch,createdAt,event,attempt"


def _load_runs(ns: argparse.Namespace) -> list[dict] | None:
    if ns.runs_json:
        return json.loads(Path(ns.runs_json).read_text(encoding="utf-8-sig"))
    since = (datetime.now(UTC) - timedelta(days=ns.since_days)).strftime("%Y-%m-%d")
    data = gh_json(["gh", "run", "list", "--branch", ns.branch, "--limit", str(ns.limit),
                    "--created", f">={since}", "--json", _FIELDS], default_runner)
    return data if isinstance(data, list) else None


def _categories(runs: list[dict], ns: argparse.Namespace) -> dict[str, str]:
    cats: dict[str, str] = {}
    if ns.no_classify:
        return cats
    pop = census.red_population(runs, branch=ns.branch)
    for sha in sorted({r["headSha"] for r in pop})[:ns.max_classify]:
        bad = {str(r.get("workflowName") or r.get("name")): r for r in pop if r["headSha"] == sha}
        flows = failures.classify_reds(bad, default_runner)  # 容量取消 ⇒ cloud-capacity
        cats[sha] = failures.overall_category(flows) or "unknown"
    return cats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since-days", type=int, default=14)
    ap.add_argument("--branch", default="main")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--runs-json", default="", help="改讀錄製的 gh run list JSON（不呼叫 gh）")
    ap.add_argument("--no-classify", action="store_true", help="不抓失敗 log、類別全計 unknown")
    ap.add_argument("--max-classify", type=int, default=15)
    ap.add_argument("--ledger", default=str(_LEDGER))
    ns = ap.parse_args(argv)
    runs = _load_runs(ns)
    if runs is None:
        print("讀不到 gh run list（gh 缺席、未登入或網路問題）", file=sys.stderr)
        print("CI_CENSUS_VERDICT=no-runs reason=query_failed")
        return 3
    try:
        events = census.read_events(Path(ns.ledger).read_text(encoding="utf-8"))
    except OSError:
        events = []
    rerun_shas = {str(r.get("sha")) for r in capacity.read_trace_rows()}
    result = census.build(runs, events, branch=ns.branch, categories=_categories(runs, ns),
                          rerun_shas=rerun_shas)
    for line in census.render(result):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
