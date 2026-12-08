"""OIR CI 項測試共用的假 `ci_wait` 腳本產生器（TCS-Autopilot §9.0 的 rc＋末行契約）。

被測模組：`tools/lib/openitems/ci_check.py`（子行程契約）、`driver_ci.py`、`verbs_ci.py`。
WHY：真 `ci_wait` 在另一個工作包實作；OIR 只靠「rc＋`CI_WAIT_VERDICT=` 末行＋`--failures-json`」
與它對話，所以測試用一支真的小腳本（真子行程、真 argv）模擬契約，不 monkeypatch 被測物。
"""
from __future__ import annotations

import json
from pathlib import Path

SHA = "a" * 40
SHA2 = "b" * 40

_TEMPLATE = '''\
import json, sys
argv = sys.argv[1:]
with open({log!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(argv) + "\\n")
if "--failures-json" in argv:
    with open(argv[argv.index("--failures-json") + 1], "w", encoding="utf-8") as handle:
        handle.write({failures!r})
rc, last = {by_sha!r}.get(argv[argv.index("--since-commit") + 1], ({rc!r}, {last!r}))
print(last)
sys.exit(rc)
'''


class FakeCiWait:
    """一支寫在 tmp 的假 ci_wait：固定 rc／末行／failures-json；每次呼叫的 argv 記進 `calls()`。"""

    def __init__(self, folder: Path, rc: int, last: str, failures: dict | None = None,
                 name: str = "fake_ci_wait.py", by_sha: dict | None = None) -> None:
        """`by_sha`：`{sha: (rc, last)}`，依 `--since-commit` 回不同結果（其餘用 rc／last）。"""
        self.path = Path(folder) / name
        self.log = Path(folder) / (name + ".calls")
        self.path.write_text(_TEMPLATE.format(
            log=str(self.log), rc=rc, last=last, failures=json.dumps(failures or {}),
            by_sha=by_sha or {}), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines() if ln]


def green(sha: str = SHA, flows=("windows-compat-ci",)) -> tuple[int, str]:
    got = ",".join(f"{w}=9001@{sha[:12]}" for w in flows)
    return 0, f"CI_WAIT_VERDICT=pass sha={sha} runs={len(flows)} mode=once branch=main green={got}"


def red(sha: str = SHA, category: str = "platform", extra: str = "") -> tuple[int, str]:
    return 1, (f"CI_WAIT_VERDICT=fail category={category} sha={sha} runs=1 mode=once branch=main "
               f"red=windows-compat-ci=9002@{sha[:12]}{extra}")


def pending(sha: str = SHA) -> tuple[int, str]:
    return 2, f"CI_WAIT_VERDICT=pending sha={sha} runs=1 mode=once branch=main"


def no_runs(reason: str = "no_runs", sha: str = SHA) -> tuple[int, str]:
    return 3, f"CI_WAIT_VERDICT=no-runs reason={reason} sha={sha} runs=0 mode=once"


FAILURES = {"schema": 1, "sha": SHA, "branch": "main", "overall": "fail", "category": "platform",
            "workflows": [{"name": "windows-compat-ci", "run_id": 9002, "attempt": 1,
                           "status": "completed", "conclusion": "failure", "category": "platform",
                           "jobs": [{"job_id": 1, "name": "tools", "conclusion": "failure",
                                     "failed_tests": ["test_a (m.A)", "test_b (m.B)"],
                                     "tail": [], "extract": "ok"}]}]}
