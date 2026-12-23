"""重跑轉綠的偶發登記（REQ-AP-CI-26；APD §21.14 斷點⑬；OI-20261217-031）。

WHY（暴露證據）：2026-12-17 63cb10b1 的 agentconsole-ci run 50053356317 首跑 backend job 紅於
`ResearchWatchSourceApiIT > AT_965_5_1_onlyAdminCanWrite…() FAILED`（該檔第 89 行），重跑轉綠
——GitHub 上它就只是一支綠 run，**沒有任何人登記、也沒有人追因**。§21.12 的 heal 會對真缺陷類
重跑一次，「翻綠即 flaky 得證」只寫在文件裡，沒有一行程式把它落成帳。

判準（GitHub 事實，不靠本機痕跡——人手重跑也算）：窗內 main 上 `success` 且 `attempt > 1` 的 run，
往回找最近一個非綠 attempt：
- 讀不到 job 清單 ⇒ 本輪不判（不落痕跡，下輪再試）；
- 該 attempt 屬容量取消（`capacity.judge_run`）⇒ 不是偶發（痕跡 `verdict=capacity`，不再查）；
- 否則＝偶發：以**該 attempt** 的 job log（`ghio.fetch_attempt_job_log`）抽失敗測試名
  （`failure_patterns`，含 Gradle 形態）；每個名字若 OIR 尚無未結項提到它 ⇒ 立 `kind=work` 追因項
  （首次即開；同名再現只在痕跡計次）。痕跡 `ci_flaky`（run 為鍵，同 run 只判一次）。
`--dry-run` 只列不寫。`CI_HEAL_VERDICT` 的 `flaky=<n>`＝本次新判為偶發的 run 數。
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from lib.failure_patterns import extract_failed_tests

from . import capacity
from .ghio import Runner, fetch_attempt_job_log, fetch_jobs, run_key

EVENT_FLAKY = capacity.EVENT_FLAKY
_JOB_OK = frozenset({"success", "skipped", "neutral"})
_TOOLS = Path(__file__).resolve().parents[2]
#: 收件範圍白名單（`params.json` 的 `source_prefixes`）認 TCS 座標；與 `cifail.SOURCE` 同一份契約。
OI_SOURCE = "docs/03_testing/contracts/TCS-Autopilot-20261125.md"
OI_BY = "driver:ci-flaky"
#: 一支偶發 run 至多為幾個測試名各立一項（其餘寫進同 run 痕跡；防一次洪水立數十項）。
MAX_ITEMS_PER_RUN = 3

#: 立案縫：(標題, 測試名) → 項 id（None＝失敗）。預設＝子行程 `openitems.py open --kind work`。
Opener = Callable[[str, str], "str | None"]


@dataclass
class FlakyRow:
    run: int
    attempt: int  # 紅的那個 attempt
    workflow: str
    sha: str
    tests: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)

    def line(self) -> str:
        names = "、".join(self.tests) or "（未抽到測試名，見 job log）"
        oi = "、".join(self.items) or "既有未結項已涵蓋"
        return (f"{self.workflow} run={self.run} sha={self.sha[:12]} [flaky] "
                f"attempt {self.attempt} 紅、重跑轉綠：{names}；追因項＝{oi}")


def candidates(runs: Iterable[dict], seen: set[int], branch: str = "main") -> list[dict]:
    """純函式：窗內 `success` 且 `attempt > 1`、尚未判過的 run。"""
    return [r for r in runs if isinstance(r, dict) and r.get("conclusion") == "success"
            and int(r.get("attempt") or 1) > 1 and r.get("headBranch", branch) == branch
            and run_key(r)[0] not in seen]


def judge(r: dict, run: Runner) -> tuple[str, int, list[str]] | None:
    """往回找最近一個非綠 attempt：(`flaky`｜`capacity`｜`clean`, attempt, 失敗測試名)；
    讀不到 None。"""
    _rid, att = run_key(r)
    for a in range(att - 1, 0, -1):
        prev = {**r, "attempt": a}
        jobs = fetch_jobs(prev, run)
        if jobs is None:
            return None
        bad = [j for j in jobs if j.get("conclusion") not in _JOB_OK]
        if not bad:
            continue
        if capacity.judge_run(prev, run, jobs=jobs) is not None:
            return "capacity", a, []
        if not any(j.get("conclusion") == "failure" for j in bad):
            return "clean", a, []  # 只有取消（人手／concurrency）而無失敗：不是偶發
        names: list[str] = []
        for j in bad:
            lines = fetch_attempt_job_log(int(j.get("id") or 0), run) if j.get("id") else None
            names += [n for n in extract_failed_tests("\n".join(lines or [])) if n not in names]
        return "flaky", a, names
    return "clean", att, []


def open_work_item(oi_root: Path, by: str = OI_BY) -> Opener:
    def opener(title: str, _test: str) -> str | None:
        argv = [sys.executable, str(_TOOLS / "openitems.py"), "--root", str(oi_root), "open",
                "--kind", "work", "--title", title, "--source", OI_SOURCE, "--scope", "ci",
                "--by", by]
        try:
            p = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                               timeout=120, check=False,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        hit = next((t for t in p.stdout.replace("=", " ").split() if t.startswith("OI-")), None)
        return hit if p.returncode == 0 else None
    return opener


def _covered(test: str, open_titles: list[str]) -> bool:
    return any(test in t for t in open_titles)


def register(runs: list[dict], *, run: Runner, ledger: capacity.RerunLedger,
             now: Callable[[], datetime], say: Callable[[str], None], opener: Opener | None,
             open_titles: list[str], dry_run: bool = False, branch: str = "main") -> list[FlakyRow]:
    """判並登記；回本次新判為偶發的列。`opener` None＝不立案（dry-run 或 OIR 讀不到）。"""
    seen = {int(x.get("run") or 0) for x in ledger.all_rows() if x.get("event") == EVENT_FLAKY}
    stamp = now().astimezone(UTC).isoformat(timespec="seconds")
    out: list[FlakyRow] = []
    for r in candidates(runs, seen, branch):
        got = judge(r, run)
        if got is None:
            continue
        verdict, att, tests = got
        rid = run_key(r)[0]
        row = FlakyRow(rid, att, str(r.get("workflowName") or "?"), str(r.get("headSha") or ""),
                       tests)
        settled = True  # 立案全數成立（或已涵蓋）才落痕跡；失敗／OIR 讀不到 ⇒ 下輪重試
        if verdict == "flaky":
            for name in (tests or [f"{row.workflow} run={rid}"])[:MAX_ITEMS_PER_RUN]:
                if dry_run or _covered(name, open_titles):
                    continue
                oid = opener(f"CI 偶發追因：{name}（{row.workflow} run={rid} attempt {att} 紅、"
                             f"重跑轉綠；sha={row.sha[:12]}）", name) if opener else None
                if oid:
                    row.items.append(oid)
                    open_titles.append(name)
                else:
                    settled = False
            out.append(row)
            say(row.line())
        if not dry_run and settled:
            ledger.record({"event": EVENT_FLAKY, "run": rid, "attempt": att, "verdict": verdict,
                           "workflow": row.workflow, "sha": row.sha, "tests": tests[:10],
                           "items": row.items, "at": stamp})
    return out
