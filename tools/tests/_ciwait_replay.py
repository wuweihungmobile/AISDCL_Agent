"""`tools/lib/ciwait/`（capacity／failures／once）測試共用的錄製重放夾具（唯讀、不外呼）。

夾具住 `tools/tests/fixtures/ciwait/`，全部取自真 GitHub 的唯讀查詢（`gh api`／`gh run view`）：
- run 48110959155 attempt 1（macos-compat-ci；分片 3 沒拿到 runner、彙總 job 判缺片紅）。
- be02a8ed 三條 workflow 的 job 清單與 `--log-failed`（失敗明細區塊起至尾）。
`ReplayGh` 依 argv 形狀回錄製資料，並記下每次呼叫，讓測試斷言「只讀」「重跑恰幾次」。
"""

from __future__ import annotations

import json
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures" / "ciwait"
SHA_CAP = "bac716a5ac95e2a22618589ad193ad2fe66c6871"
RUN_CAP = 48110959155
JOB_CANCELLED, JOB_AGGREGATE = 147635525486, 147646536471
SHA_BE02 = "be02a8eda2eed08fa8bc8dd42de848be1a565e20"
BE02_WORKFLOWS = {"macos-compat-ci": "macos", "windows-compat-ci": "windows",
                  "root-infra-ci": "aggregate"}


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def load(name: str):
    return json.loads(text(name))


def cap_run(conclusion: str = "failure", attempt: int = 1, rid: int = RUN_CAP) -> dict:
    return {"databaseId": rid, "workflowName": "macos-compat-ci", "status": "completed",
            "conclusion": conclusion, "headSha": SHA_CAP, "attempt": attempt}


class ReplayGh:
    """run 48110959155 attempt 1 的假 gh：jobs、annotations、彙總 job 的 `--log-failed`。"""

    def __init__(self, *, jobs=None, annotations=None, log=None, rerun_rc=0):
        self.jobs = jobs if jobs is not None else load("run48110959155_attempt1_jobs.json")
        self.ann = annotations if annotations is not None else load(
            "run48110959155_attempt1_annotations.json")
        self.log = log if log is not None else text(
            "run48110959155_attempt1_aggregate_logfailed.txt")
        self.rerun_rc = rerun_rc
        self.calls: list[list[str]] = []

    def reruns(self) -> list[list[str]]:
        return [c for c in self.calls if c[:3] == ["gh", "run", "rerun"]]

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:2] == ["gh", "api"] and "/jobs" in argv[2]:
            return 0, json.dumps(self.jobs), ""
        if argv[:2] == ["gh", "api"] and "/annotations" in argv[2]:
            jid = argv[2].split("/")[-2]
            if self.ann is None or jid not in self.ann:
                return 1, "", "HTTP 500"
            return 0, json.dumps(self.ann[jid]), ""
        if argv[:4] == ["gh", "run", "view", "--job"]:
            ok = argv[4] == str(JOB_AGGREGATE) and self.log is not None
            return (0, self.log, "") if ok else (1, "", "log gone")
        if argv[:3] == ["gh", "run", "rerun"]:
            return self.rerun_rc, "", "denied" if self.rerun_rc else ""
        if argv[:3] == ["gh", "run", "list"] and "--branch" in argv:
            return 0, "[]", ""
        return 1, "", "unexpected: " + " ".join(argv)


class Be02Gh:
    """be02a8ed 三條 workflow 的假 gh：job 清單與各 job 的 `--log-failed`（分片逐 job）。"""

    def __init__(self, *, log_rc: int = 0):
        self.jobs = load("be02a8ed_jobs.json")
        self.logs = {n: text(f"be02a8ed_logfailed_{n}.txt").splitlines()
                     for n in ("macos", "windows", "aggregate")}
        self.by_id = {j["id"]: (n, j["name"]) for n, d in self.jobs.items() for j in d["jobs"]}
        self.log_rc = log_rc
        self.calls: list[list[str]] = []

    def runs(self) -> dict[str, dict]:
        return {wf: {"databaseId": self.jobs[n]["run_id"], "workflowName": wf,
                     "status": "completed", "conclusion": "failure", "headSha": SHA_BE02,
                     "attempt": 1} for wf, n in BE02_WORKFLOWS.items()}

    def _group(self, area: str, name: str) -> str | None:
        groups: dict[str, list[str]] = {}
        for ln in self.logs[area]:
            groups.setdefault(ln.split("\t")[0], []).append(ln)
        if len(groups) == 1:
            return "\n".join(next(iter(groups.values())))
        shard = name.rsplit("(", 1)[1]
        return next(("\n".join(v) for k, v in groups.items() if k.endswith("(" + shard)), None)

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:2] == ["gh", "api"] and "/jobs" in argv[2]:
            rid = int(argv[2].split("/")[-4])
            area = next(n for n, d in self.jobs.items() if d["run_id"] == rid)
            return 0, json.dumps({"jobs": self.jobs[area]["jobs"]}), ""
        if argv[:4] == ["gh", "run", "view", "--job"]:
            area, name = self.by_id[int(argv[4])]
            body = self._group(area, name)
            return (0, body, "") if body and not self.log_rc else (self.log_rc or 1, "", "gone")
        return 1, "", "unexpected: " + " ".join(argv)
