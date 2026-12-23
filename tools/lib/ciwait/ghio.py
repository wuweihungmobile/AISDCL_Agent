"""`ciwait` 套件的外部指令縫與共用小工具（gh／git 執行、JSON 讀取、時間戳、log 行清理）。

WHY 獨立一檔：`core`（等待迴圈）、`capacity`（雲端容量判準）、`failures`（失敗擷取）、`once`
（單次查詢）都要呼叫 gh；放在任何一支裡都會造成套件內循環 import。本檔只有純函式與一個型別別名，
不含判準（判準各自住各自的模組）。所有外部依賴由呼叫端注入 `Runner`，測試不外呼。
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from datetime import datetime

from .model import ReadError

#: 單次外部指令的牆鐘上限（秒）；卡住的 gh 不得吃掉整個截止時間。
CALL_TIMEOUT_SEC = 60

#: runner 契約：argv → (rc, stdout, stderr)；執行檔不存在時 raise FileNotFoundError。
Runner = Callable[[list[str]], tuple[int, str, str]]

#: `gh run view --log-failed` 每行形如 `<job>\t<step>\t<ISO 時間戳> <內容>`，首行可能帶 BOM。
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")


def default_runner(argv: list[str]) -> tuple[int, str, str]:
    """真執行外部指令。argv 為 list、UTF-8 解碼、Windows 上不另開 console 視窗。"""
    r = subprocess.run(
        argv, capture_output=True, encoding="utf-8", errors="replace", shell=False,
        timeout=CALL_TIMEOUT_SEC, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, r.stdout or "", r.stderr or ""


def parse_ts(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def gh_json(argv: list[str], run: Runner) -> object | None:
    """唯讀 gh 查詢；任何失敗回 None（呼叫端一律往保守＝不重跑、照舊判 fail）。"""
    try:
        rc, out, _err = run(argv)
        return json.loads(out) if rc == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def run_key(r: dict) -> tuple[int, int]:
    """(run id, attempt)；`gh run list` 的 `attempt` 缺席時當 1。"""
    return int(r.get("databaseId") or 0), int(r.get("attempt") or 1)


def jobs_path(rid: int, att: int) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/runs/{rid}/attempts/{att}/jobs"


def fetch_jobs(r: dict, run: Runner) -> list[dict] | None:
    """某 run 的最新 attempt 的 job 清單；讀不到回 None。"""
    rid, att = run_key(r)
    data = gh_json(["gh", "api", f"{jobs_path(rid, att)}?per_page=100"], run)
    jobs = data.get("jobs") if isinstance(data, dict) else data
    return [j for j in jobs if isinstance(j, dict)] if isinstance(jobs, list) else None


def log_lines(text: str) -> list[str]:
    """把 `--log-failed` 輸出還原成純內容行（去掉 job／step 欄、BOM 與時間戳）。"""
    out: list[str] = []
    for raw in text.splitlines():
        parts = raw.split("\t", 2)
        body = parts[2] if len(parts) == 3 else raw
        out.append(_STAMP.sub("", body, count=1).rstrip())
    return out


def fetch_job_log(job_id: int, run: Runner) -> list[str] | None:
    """單一 job 的失敗 log 行；gh 失敗（rc≠0／例外）回 None。"""
    try:
        rc, out, _err = run(["gh", "run", "view", "--job", str(job_id), "--log-failed"])
    except (OSError, subprocess.SubprocessError):
        return None
    return log_lines(out) if rc == 0 else None


def fetch_attempt_job_log(job_id: int, run: Runner) -> list[str] | None:
    """**指定 attempt** 的 job 全 log（GET `actions/jobs/<id>/logs`）。WHY：`gh run view --job <舊
    attempt 的 job id> --log-failed` 實測回的是**最新** attempt 的 log（2026-12-18 查 154305191067：
    首跑紅、重跑綠，回 `Test result: SUCCESS`）——重跑轉綠後要抽首跑失敗名只能走這條。"""
    try:
        rc, out, _err = run(["gh", "api", f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"])
    except (OSError, subprocess.SubprocessError):
        return None
    return log_lines(out) if rc == 0 else None


#: repo 是公開的，任何人都能留言；只有這三種作者的留言可當指令或狀態。
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def trusted_bodies(comments: list[dict]) -> list[str]:
    """`gh issue view --json comments` 的列 → 可信作者的內文（保序）。缺欄位 raise `ReadError`。"""
    try:
        return [str(c["body"]) for c in comments
                if c["authorAssociation"] in TRUSTED_ASSOCIATIONS]
    except (KeyError, TypeError) as exc:
        raise ReadError(f"留言缺欄位，無法判定作者身分：{type(exc).__name__}") from exc
