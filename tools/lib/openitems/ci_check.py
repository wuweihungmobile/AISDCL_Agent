"""OIR CI 項（`check = {"ci": <sha>, "workflows": […], "branch": …}`）的執行與判讀
（TCS-Autopilot §9.0(c)；REQ-AP-CI-05／07）。

唯一的外部效應＝子行程 `python tools/ci_wait.py --once --since-commit …`（argv 由本檔組，不來自帳本
字串；本套件不 import ciwait，只靠 §9.0 的 rc＋末行契約）。rc：0 綠｜1 紅｜2 還沒完成｜3 查不到。
驅動器、`sweep-ci`、`close --by check`、`check --id` 共用 `evaluate`／`judge`，判準只有一份。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .ledger import CI_FAILED_TESTS_MAX
from .throttle import console_python

#: 預設的 ci_wait 腳本；測試以 `script=` 參數（或 patch 本常數）換成假腳本。
CI_WAIT_SCRIPT = Path(__file__).resolve().parents[2] / "ci_wait.py"
#: 單次 `--once` 的牆鐘上限（gh 讀取＋可能一次容量重跑），逾時視為還沒完成。
CHECK_TIMEOUT_SECONDS = 300
VERDICT_PREFIX = "CI_WAIT_VERDICT="
DEFAULT_BRANCH = "main"
Runner = Callable[[list, float, dict, Path], "tuple[int, str]"]


@dataclass
class CiResult:
    rc: int
    tokens: dict[str, str] = field(default_factory=dict)  # 末行 key=value（verdict 另存 `verdict`）
    out: str = ""
    failures: dict | None = None  # `--failures-json` 內容（讀不到＝None）

    @property
    def reason(self) -> str:
        return self.tokens.get("reason", "")

    @property
    def green(self) -> str:
        return self.tokens.get("green", "")

    @property
    def ci_state(self) -> str:
        """該跳在 attempt 上記的狀態：紅（含容量用盡另標 cloud-capacity）或還沒綠。"""
        if self.rc == 1:
            capacity = (self.reason == "cloud_capacity_exhausted"
                        or self.tokens.get("category") == "cloud-capacity")
            return "cloud-capacity" if capacity else "red"
        return "pending"

    @property
    def category(self) -> str | None:
        raw = self.tokens.get("category") or (self.failures or {}).get("category")
        return raw if isinstance(raw, str) and raw else None

    @property
    def failed_tests(self) -> list[str]:
        names: list[str] = []
        for flow in (self.failures or {}).get("workflows") or []:
            for job in flow.get("jobs") or [] if isinstance(flow, dict) else []:
                for name in (job.get("failed_tests") or []) if isinstance(job, dict) else []:
                    if isinstance(name, str) and name not in names:
                        names.append(name)
        return names[:CI_FAILED_TESTS_MAX]


def parse_verdict(out: str) -> dict[str, str]:
    """輸出中最後一行 `CI_WAIT_VERDICT=…` 的 token 表；沒有回 `{}`。"""
    for line in reversed((out or "").splitlines()):
        if line.startswith(VERDICT_PREFIX):
            tokens = {"verdict": line.split()[0][len(VERDICT_PREFIX):]}
            for tok in line.split()[1:]:
                key, sep, val = tok.partition("=")
                if sep:
                    tokens[key] = val
            return tokens
    return {}


def build_argv(check: dict, failures_json: Path, script: Path | None = None) -> list[str]:
    """argv[0]＝`throttle.console_python()`（套件內子行程直譯器 SSOT，絕對路徑）。WHY：判決只在
    子行程 stdout 末行；排程驅動器跑在 pythonw，`sys.executable` 會是接不到 stdout 的 pythonw。"""
    argv = [console_python(), str(script or CI_WAIT_SCRIPT), "--once", "--since-commit",
            check["ci"], "--branch", check.get("branch") or DEFAULT_BRANCH]
    for name in check["workflows"]:
        argv += ["--workflow", name]
    return [*argv, "--failures-json", str(failures_json)]


def _default_run(argv: list, timeout_s: float, env: dict, cwd: Path) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, cwd=str(cwd), timeout=timeout_s,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, exc.__class__.__name__
    return proc.returncode, proc.stdout or ""


def _read_failures(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def evaluate(check: dict, root: Path, *, run: Runner | None = None, script: Path | None = None,
             env: dict | None = None) -> CiResult:
    """跑一次 `ci_wait --once --since-commit`；rc／末行／失敗明細打包。子行程自己出錯（rc 124／127、
    沒有末行）一律落在「還沒完成」（rc 不是 0／1 ⇒ 判 pending），不得被讀成綠。"""
    scratch = Path(tempfile.mkdtemp(prefix="oi_ci_"))
    try:
        argv = build_argv(check, scratch / "failures.json", script)
        child_env = {**(os.environ if env is None else env), "PYTHONUTF8": "1"}
        rc, out = (run or _default_run)(argv, CHECK_TIMEOUT_SECONDS, child_env, Path(root))
        tokens = parse_verdict(out)
        return CiResult(rc, tokens, out or "", _read_failures(scratch / "failures.json"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


#: 旁路自癒一跳的牆鐘上限（秒）：小於 `driver_ci.BUDGET_MINUTES` 內剩餘預算，逾時不影響該跳判決。
SWEEP_TIMEOUT_SECONDS = 90
SWEEP_PREFIX = "CI_RED_SWEEP="


def sweep(root: Path, *, run: Runner | None = None, script: Path | None = None,
          env: dict | None = None) -> str:
    """驅動器順帶的無人窗口自癒（APD §21.14 ⑭）：`ci_wait --sweep`（heal-red＋無主紅稽核；節流在
    子行程內）。**旁路**：失敗／逾時只回空字串，不影響 CI 項本跳判決；回末行 `CI_RED_SWEEP=`。"""
    argv = [console_python(), str(script or CI_WAIT_SCRIPT), "--sweep", "--since-days", "7"]
    child_env = {**(os.environ if env is None else env), "PYTHONUTF8": "1"}
    try:
        _rc, out = (run or _default_run)(argv, SWEEP_TIMEOUT_SECONDS, child_env, Path(root))
    except Exception:  # noqa: BLE001 — 旁路
        return ""
    for line in reversed((out or "").splitlines()):
        if line.startswith(SWEEP_PREFIX):
            return line.strip()
    return ""


def evidence_of(check: dict, res: CiResult) -> str | None:
    """綠的結案證據 `ci green since <sha12>: <w>=<run_id>@<sha12>,…`；rc 0 卻沒有 `green=`＝契約被
    破壞，回 `None`（不編造證據，呼叫端當作還沒綠）。"""
    if res.rc != 0 or not res.green:
        return None
    # 紅轉綠證據：末行 `heal=rerun:<id>+fixed_by:<sha12>` ⇒ ` rerun=<id> fixed_by=<sha12>`
    extra = "".join(f" {p.replace(':', '=', 1)}"
                    for p in res.tokens.get("heal", "").split("+") if p)
    return f"ci green since {check['ci'][:12]}: {res.green}{extra}"


def judge(check: dict, res: CiResult) -> tuple[bool, str]:
    """`(綠, 證據或理由)`，給 `evidence.run_check` 與 `close --by check` 用。"""
    proof = evidence_of(check, res)
    if proof is not None:
        return True, proof
    tail = (res.out.strip().splitlines() or [""])[-1][:200]
    return False, f"ci rc={res.rc} {tail}".strip()
