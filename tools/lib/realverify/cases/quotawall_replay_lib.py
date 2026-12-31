# ruff: noqa: E501
"""quotawall 重放與量測面（RV-QW19、22、23、24、26、27、28、30）共用 helper；不登記案例。

事故逐字稿 T（4a45bc75，2026-11-19～21）會被 Claude Code 依 30 天清理刪掉，故取用順序：主控歸檔
`~/.autosdd/archive/incident_transcripts/` → 真 `~/.claude/projects`；兩處皆無 ⇒ `EnvMissing`。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from lib.proc_tree import popen_into

from ..driver import EnvMissing, find_claude
from ..sandbox import REPO, Sandbox, projects_dir, real_autosdd, slug_of, write_excludes
from .autoswitch_hand import quotawall_schema  # 套件邊界：經存量檔間接取用（同 quotawall_keepwarm）
from .sessionctl_park import ps

INCIDENT_SID = "4a45bc75-afdb-4e86-82de-be508230e99b"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SKEW_S = 120.0
WALL_CLOCK_TEXT = "resets 5:40am (Asia/Taipei)"
CUT_CLOCK_TEXT = "continuing automatically at 5:40am"


def incident_transcript() -> Path:
    name = f"{INCIDENT_SID}.jsonl"
    found = [real_autosdd("archive", "incident_transcripts", name), *sorted(projects_dir().glob(f"*/{name}"))]
    hit = next((p for p in found if p.is_file()), None)
    if hit is None:
        raise EnvMissing(f"找不到事故逐字稿 {INCIDENT_SID}（歸檔目錄與 projects 皆無）")
    return hit

def incident_lines() -> list[str]:
    return incident_transcript().read_text(encoding="utf-8", errors="replace").split("\n")


def iso_z(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def retime(line: str, sid: str, epoch: float) -> dict:
    """T 單行複本：時戳換成 `epoch`、`sessionId` 換成沙盒 sid（內容其他位元組不變）。"""
    rec = json.loads(line)
    rec["timestamp"] = iso_z(epoch)
    if "sessionId" in rec:
        rec["sessionId"] = sid
    return rec


def append_records(path: Path, records: list[dict]) -> None:
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def replay_copy(sb: Sandbox, upto: int, *, wall_reset: datetime | None = None, end_age_s: float = 60.0) -> Path:
    """T 前 `upto` 行複本放沙盒 slug：時間戳等距平移使末筆＝現在－`end_age_s`。
    `wall_reset` 給了 ⇒ 牆通知自報的鐘點改寫成它（產品以逐字稿鐘點判牆，平移後原鐘點對不上替身 reset）。"""
    raw = incident_transcript().read_text(encoding="utf-8", errors="replace")
    if wall_reset is not None:
        hhmm = wall_reset.strftime("%I:%M%p").lstrip("0").lower()
        raw = raw.replace(WALL_CLOCK_TEXT, f"resets {hhmm} (Asia/Taipei)").replace(CUT_CLOCK_TEXT, f"continuing automatically at {hhmm}")
    recs = [json.loads(r) for r in raw.split("\n")[:upto] if r.strip()]
    stamps = [quotawall_schema.parse_epoch(r.get("timestamp")) for r in recs if r.get("timestamp")]
    shift = (time.time() - end_age_s) - max(s for s in stamps if s is not None)
    for rec in recs:
        at = quotawall_schema.parse_epoch(rec.get("timestamp")) if rec.get("timestamp") else None
        if at is not None:
            rec["timestamp"] = iso_z(at + shift)
        if "sessionId" in rec:
            rec["sessionId"] = sb.sid
    proj = projects_dir() / slug_of(sb.root)
    proj.mkdir(parents=True, exist_ok=True)
    path = proj / f"{sb.sid}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8", newline="\n")
    return path


def last_main_assistant(path: Path) -> str:
    """逐字稿最後一筆帶 usage 的主控 assistant 記錄原行（E2E-QW-22 重掛驅動器的複本來源）。"""
    hit = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if '"usage"' not in line:
            continue
        rec = json.loads(line)
        msg = rec.get("message") or {}
        if rec.get("type") == "assistant" and not rec.get("isSidechain") and msg.get("usage") and msg.get("model") != "<synthetic>":
            hit = line
    if not hit:
        raise AssertionError("複本沒有任何帶 usage 的主控 assistant 記錄")
    return hit


def sandbox_python(sb: Sandbox, env: dict, code: str, *args: str) -> str:
    """在子行程跑一小段取數程式（`tools/lib` 由 PYTHONPATH 帶入；案例本身不跨套件 import 產品模組）。"""
    env = {**env, "PYTHONPATH": os.pathsep.join([str(REPO / "tools" / "lib"), str(REPO / "tools")])}
    r = subprocess.run([sys.executable, "-c", code, *args], cwd=str(sb.root), env=env, capture_output=True,  # noqa: S603
                       text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NOWIN)
    if r.returncode != 0:
        raise AssertionError(f"取數子行程 rc={r.returncode}：{r.stderr[-300:]}")
    return r.stdout.strip()


def background_limits(ms: int) -> tuple[str, dict]:
    """讓 `-p` 的背景指令活滿 `ms`：回 `(工具呼叫要帶的 timeout 值, 子行程 env)`。
    背景指令另有自己的時限（CLI 2.1.356 起預設 10 分），`PRINT_BG_WAIT_CEILING` 管不到它
    ⇒ 呼叫要帶 timeout，兩個 `BASH_*_TIMEOUT_MS` 上限也要一起放寬。"""
    value = str(ms)
    return value, dict.fromkeys(("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS",
                                 "BASH_DEFAULT_BACKGROUND_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS"),
                                value)


class LiveWindow:
    """沙盒 `claude.exe` 副本跑真 `claude -p` 長回合（背景睡眠），執行中改名為 `claude.exe.old.<ts>.<pid>`
    （自動更新改名的真實形態）。`register(home_sessions_dir, sid)` 以它的 pid／建立時刻寫 sessions 登記列。"""

    def __init__(self, ctx, sb: Sandbox, sleep_s: int = 2400) -> None:
        if os.name != "nt":
            raise EnvMissing("改名映像案例需要 Windows")
        src = Path(find_claude()).resolve()
        live = sb.root / "bin_live"
        live.mkdir(exist_ok=True)
        write_excludes(sb.root, ("/bin_live/", "/live_window.log"))  # 工作樹須恆乾淨（D-23）
        exe = live / "claude.exe"
        shutil.copyfile(src, exe)
        # 不放寬 ⇒ 睡眠被砍、`-p` 收尾結束，活窗在 park job 到點前就沒了（QW22 變體 B 的成因）
        ceiling, limits = background_limits((sleep_s + 600) * 1000)
        prompt = (f"Make exactly one tool call: the PowerShell tool with run_in_background=true, timeout={ceiling} "
                  f"and command 'Start-Sleep -Seconds {sleep_s}'. Then end your turn with the single word SLEEPING.")
        self.log = sb.root / "live_window.log"
        out = self.log.open("wb")
        self.sid = str(uuid.uuid4())
        argv = [str(exe), "-p", "--model", "haiku", "--session-id", self.sid, "--permission-mode", "bypassPermissions", prompt]
        env = sb.env(limits)
        self.proc = popen_into(sb.procs, argv, cwd=str(sb.root), env=env, stdin=subprocess.DEVNULL,  # noqa: S603
                                     stdout=out, stderr=subprocess.STDOUT, creationflags=NOWIN)
        self._wait_tool_call(ctx, sb, ceiling)
        self.exe = live / f"claude.exe.old.{int(time.time() * 1000)}.{self.proc.pid}"
        try:
            os.rename(exe, self.exe)
        except OSError as exc:  # 防毒／索引器握著剛複製的副本 ⇒ 環境因素，不是產品失敗
            raise EnvMissing(f"claude 副本改名失敗：{exc}") from exc
        self.born = self._born()

    def _wait_tool_call(self, ctx, sb: Sandbox, ceiling: str) -> None:
        path = projects_dir() / slug_of(sb.root) / f"{self.sid}.jsonl"
        deadline = time.time() + 150
        while time.time() < deadline and self.proc.poll() is None:
            text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
            if "Start-Sleep" in text and '"tool_result"' in text:
                if f'"timeout":{ceiling}' not in text:
                    raise EnvMissing("模型沒替背景睡眠帶 timeout（依賴模型行為，重跑）")
                return
            time.sleep(2)
        raise EnvMissing(f"claude 副本沒有進入長回合（rc={self.proc.poll()}）：{self.log.read_text(encoding='utf-8', errors='replace')[-300:]}")

    def _born(self) -> int:
        script = f"(Get-Process -Id {self.proc.pid}).StartTime.ToFileTimeUtc()"
        return int(ps(script)[1].strip() or 0)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def identity(self) -> tuple[int, int]:
        return self.proc.pid, self._born()
