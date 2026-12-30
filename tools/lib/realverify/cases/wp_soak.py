# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""soak 案例共用 helper（不登記案例）：真排程哨兵的痕跡讀取與保活。案例在 wp_sk1.py／wp_sk2.py。
"""  # noqa: E501

from __future__ import annotations

import contextlib
import glob
import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path

from lib import sandbox_scope

from .. import fakeclaude
from ..sandbox import Sandbox
from . import CaseContext
from .sentinel import append_limit_event
from .sessionctl_park import axis, park_cleanup, write_quota

SENTINEL_INTERVAL_S = 900  # session_resume_planner.SENTINEL_INTERVAL_SECONDS（schedule_backend 以它登記重複間隔）
# soak 分段續租：每段租約 LEASE_SEGMENT_MIN 分、每 LEASE_RENEW_S 秒續一次（單段遠低於 LEASE_CAP，不放寬上限）。
LEASE_SEGMENT_MIN = 60
LEASE_RENEW_S = 600


class LeaseKeeper:
    """soak 期間分段續租沙盒租約。

    WHY（OI-20261120-004／-005，2026-12-10 實跡）：預設 30 分租約比哨兵 900 秒一次的重排活得短，
    第 3 次重排起被 L1 以 `lease_shorter_than_fire` 拒絕登記，6 小時裡沒有哨兵。案例行程死掉時
    租約最晚一段後失效（主人存活另有判準），不留長命授權。`clock`／`now` 可注入假時鐘。"""

    def __init__(self, sb: Sandbox, *, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self.sb, self.clock, self.now, self.last = sb, clock, now, None

    def renew(self) -> None:
        """首次呼叫即續；之後距上次滿 `LEASE_RENEW_S` 才續。放在長等待迴圈裡每圈呼叫。"""
        if self.last is not None and self.clock() - self.last < LEASE_RENEW_S:
            return
        at = self.now()
        sandbox_scope.grant(self.sb.home, until=at + timedelta(minutes=LEASE_SEGMENT_MIN), now=at,
                            max_minutes=LEASE_SEGMENT_MIN)
        self.last = self.clock()


class SoakKeeper(LeaseKeeper):
    """續租之外，每圈都把沙盒額度檔寫成新的（短窗、週軸各 5%）。

    WHY（OI-20261120-005，2026-12-26 短跑實跡）：額度檔 180 秒就過期，過期後哨兵的探測改問真端點；
    真端點限流時量不到，無人模式不花錢探測 ⇒ 多等一個巡邏間隔，案例紅在別人的限流上。"""

    def renew(self) -> None:
        super().renew()
        write_quota(self.sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])


def inject_standin_claude(ctx: CaseContext, sb: Sandbox, tp: Path) -> Path:
    """把沙盒工具副本的 `--claude` 預設改指沙盒替身，回替身路徑（在 `install_tools` 之後呼叫）。

    WHY（OI-20261120-005，2026-12-16 實跡）：OS 排程器起的哨兵 tick 不帶 `--claude`，落到 PATH 上的
    真 `claude`，被隔離層以 `sandbox_real_exe` 拒絕後哨兵自拆。改的是沙盒副本、不動產品碼；替身
    `resume_ok`：`-r` 續跑往原逐字稿寫一行、探針（不帶 `-r`）rc 0。"""
    exe = ctx.fake_claude(sb, mode="resume_ok", rc=0, sleep=5, projdir=tp.parent)
    planner = sb.root / "tools" / "session_resume_planner.py"
    text = planner.read_text(encoding="utf-8")
    needle = 'dest="probe_command", default="claude",'
    ctx.check(text.count(needle) == 1, f"沙盒 planner 找不到唯一的 {needle!r}（產品改了寫法？）")
    planner.write_bytes(text.replace(needle, f'dest="probe_command", default={str(exe)!r},')
                        .encode("utf-8"))
    for args in (["add", "-A"], ["commit", "-q", "-m", "rv sandbox stand-in claude"]):
        subprocess.run(["git", *args], cwd=str(sb.root), check=True, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return exe


def standin_resumes(sb: Sandbox) -> list[list[str]]:
    """替身收到的續跑呼叫（帶 `-r <沙盒 sid>` 且非 fork）的 argv 清單。"""
    calls = [c.get("argv") or [] for c in fakeclaude.calls(sb.home)]
    return [a for a in calls if fakeclaude.shape_of(a) == ("resume", sb.sid)]


def refusals(sb: Sandbox) -> list[dict]:
    """沙盒痕跡裡被隔離層拒絕的副作用（`sideeffect_refused`）；soak 期間任一筆＝哨兵鏈斷過。"""
    path = sb.home / "traces" / "autosdd_session_switch.jsonl"
    if not path.is_file():
        return []
    out = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"sideeffect_refused"' in ln:
            out.append(json.loads(ln))
    return out


@contextlib.contextmanager
def soak_cleanup(ctx: CaseContext, sb: Sandbox) -> Iterator[None]:
    """soak 案例的收尾：只在撤排程／收沙盒的區段取全域鎖（REQ-WP-110），長等待本身不持鎖。
    等同 `park_cleanup`，但清理放進 `ctx.sched_section()`。"""
    try:
        yield
    finally:
        with ctx.sched_section(), park_cleanup(sb):
            pass


def real_log_events(sb: Sandbox) -> list[dict]:
    """哨兵稽核痕跡，兩處合讀：排程行程以自己的暫存目錄（真 TEMP）寫起訖；狀態塊的 `log_path` 是武裝當下
    的沙盒暫存目錄，判定與「不探測」那幾列寫在那裡。只讀一處會漏掉探測與留守痕跡。"""
    out = []
    dirs = (Path(tempfile.gettempdir()), sb.root / "tmp")  # 後者＝`sentinel.planner` 武裝時給的 TEMP
    for p in (p for d in dirs for p in glob.glob(str(d / f"autosdd_resume_log_*{sb.sid}*.jsonl"))):
        for ln in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return sorted(out, key=lambda e: str(e.get("at")))


_END_HOOK = ".claude/hooks/session_end_marker.py"


def session_hook(ctx: CaseContext, sb: Sandbox, event: str, **extra) -> None:
    """真跑沙盒副本的起訖 hook（SessionStart／SessionEnd），寫進沙盒痕跡目錄的視窗起訖紀錄。"""
    env = dict(sb.env(), CLAUDE_PROJECT_DIR=str(sb.root), CLAUDE_CODE_ENTRYPOINT="cli")
    payload = json.dumps({"session_id": sb.sid, "hook_event_name": event, **extra})
    done = subprocess.run([sys.executable, str(sb.root / ".claude" / "hooks" / "_hook_launcher.py"), _END_HOOK],
                          input=payload, text=True, encoding="utf-8", capture_output=True, env=env,
                          cwd=str(sb.root), timeout=60, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ctx.check(done.returncode == 0, f"{event} hook rc={done.returncode} {done.stderr[-200:]}")


def events_since(sb: Sandbox, since: datetime, name: str) -> list[dict]:
    """`since` 之後、名為 `name` 的哨兵痕跡（`at` 解析不出的列不算）。"""
    out = []
    for e in real_log_events(sb):
        try:
            at = datetime.fromisoformat(str(e.get("at")))
        except ValueError:
            continue
        if e.get("event") == name and at >= since:
            out.append(e)
    return out


def notify_queue(sb: Sandbox) -> list:
    path = sb.home / "traces" / "autosdd_notify_queue.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def touch_alive(tp: Path) -> None:
    """哨兵以對話記錄時間戳判 session 活著（閒置逾一個額度窗即自我解除）：每小時追加一筆合成 assistant 記錄，
    不花 token。內容無撞線字樣，不會被當撞線事件。"""
    append_limit_event(tp, datetime.now().astimezone(), "RV soak keepalive (no limit)")


