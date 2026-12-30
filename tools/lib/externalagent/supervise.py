"""看顧子行程：逐行累計用量、主控心跳、停止條件（TCS §2.3；H5、H10）。"""
from __future__ import annotations

import collections
import contextlib
import re
import subprocess
import threading
from dataclasses import asdict

from . import container
from .entry import RC_RELAY
from .records import Deps, Record, Usage

POLL_SEC, BEAT_SEC = 1, 5
BEAT_POLL = 0.5                 # 心跳執行緒多久看一次時鐘（真秒）


# ── 用量 ───────────────────────────────────────────────────────────────────────

_FIELDS = (("input", "input_tokens"), ("cache_write", "cache_creation_input_tokens"),
           ("cache_read", "cache_read_input_tokens"), ("output", "output_tokens"))


def _usage(raw: object) -> Usage:
    raw = raw if isinstance(raw, dict) else {}
    return Usage(**{ours: int(raw.get(theirs) or 0) for ours, theirs in _FIELDS})


def add_usage(a: Usage, b: Usage, join=lambda x, y: x + y) -> Usage:
    return Usage(**{f: join(getattr(a, f), getattr(b, f)) for f, _ in _FIELDS})


class Meter:
    """逐行累計 usage：同一 message id 各欄取最大（同一訊息會出多行），再跨訊息加總。"""

    def __init__(self) -> None:
        self.ids: dict[str, Usage] = {}
        self.last = ""
        self.result: dict | None = None

    def _see(self, msg_id: str, raw: object) -> None:
        self.ids[msg_id] = add_usage(self.ids.get(msg_id, Usage()), _usage(raw), max)

    def feed(self, obj: dict) -> None:
        kind = obj.get("type")
        if kind == "assistant":
            message = obj.get("message") or {}
            self._see(str(message.get("id") or self.last), message.get("usage"))
        elif kind == "stream_event":
            event = obj.get("event") or {}
            if event.get("type") == "message_start":
                message = event.get("message") or {}
                self.last = str(message.get("id") or "")
                self._see(self.last, message.get("usage"))
            elif event.get("type") == "message_delta":
                self._see(self.last, event.get("usage"))     # delta 沒有 id：歸最近一個 start
        elif kind == "result":
            self.result = obj

    def total(self) -> Usage:
        total = Usage()
        for usage in self.ids.values():
            total = add_usage(total, usage)
        return total

    def segment(self) -> Usage:
        """本段用量：`result.usage` 有數字就以它為準。"""
        final = _usage((self.result or {}).get("usage"))
        return final if any(asdict(final).values()) else self.total()


# ── 看顧子行程 ─────────────────────────────────────────────────────────────────

class Host:
    """主控在場與 halt 檢查；**只有主控檢查通過才更新心跳檔**（H5）。

    心跳在自己的執行緒（`beating()`）：主迴圈卡在查額度或 docker 指令時照跳；主控不見就
    在那條執行緒上直接移除容器。主迴圈的 `tick()` 只讀結果。
    """

    def __init__(self, deps: Deps, rec: Record, pid: int, token: str) -> None:
        self.deps, self.rec, self.pid, self.token = deps, rec, pid, token
        self.hb = deps.run_dir(rec.id) / "in" / "hb"
        self.beats, self.checked, self.gone = 0, float("-inf"), False

    def beat(self) -> None:
        now = self.deps.now()
        if self.gone or now - self.checked < BEAT_SEC:
            return
        self.checked = now
        if not self.deps.alive(self.pid, self.token):
            self.gone = True
            return
        self.beats += 1
        with contextlib.suppress(OSError):      # 這一下沒寫成，下一下再寫
            self.hb.write_text(str(self.beats), encoding="utf-8")

    def tick(self) -> tuple[str, str] | None:
        if (self.deps.run_dir(self.rec.id) / "halt").exists():
            return "stopped", ""
        return ("main_gone", "") if self.gone else None

    @contextlib.contextmanager
    def beating(self):
        done = threading.Event()

        def loop() -> None:
            while not done.wait(BEAT_POLL):
                self.beat()
                if self.gone:
                    container.remove(self.deps, self.rec.id)
                    return
        self.beat()                             # 起容器前先打第一下
        thread = threading.Thread(target=loop, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join(60)


def _pump(stream, kind: str, sink: collections.deque) -> threading.Thread:
    def read() -> None:
        with contextlib.suppress(OSError, ValueError):
            for line in stream or ():
                sink.append((kind, line))
    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    return thread


def supervise(deps: Deps, host: Host, proc, on_line, limit) -> tuple[str, str] | None:
    """看到行程自己結束回 None；主機端要停就移除容器並回 `(判決字, 原因)`。

    `on_line(kind, bytes)` 與 `limit(已跑秒, 靜默秒)` 回非 None＝停。
    """
    sink: collections.deque = collections.deque()
    threads = [_pump(proc.stdout, "out", sink), _pump(proc.stderr, "err", sink)]
    start = last_out = deps.now()
    stop = None
    try:
        stop = host.tick()
        while stop is None:
            running = proc.poll() is None
            if not running:
                for thread in threads:
                    thread.join(10)
            while sink and stop is None:
                kind, line = sink.popleft()
                if kind == "out":
                    last_out = deps.now()
                stop = on_line(kind, line)
            if stop is not None or not running:
                break
            now = deps.now()
            stop = host.tick() or limit(now - start, now - last_out)
            if stop is None:
                deps.sleep(POLL_SEC)
    except BaseException:
        _kill(deps, host.rec.id, proc)
        raise
    if stop is None and host.gone:              # 心跳執行緒先移除了容器，行程才結束
        stop = ("main_gone", "")
    if stop is not None:
        _kill(deps, host.rec.id, proc)
    return stop


def _kill(deps: Deps, run_id: str, proc) -> None:
    container.remove(deps, run_id)
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        proc.kill()
        proc.wait(timeout=30)


def spawn(deps: Deps, argv: list, env: dict, *, merge_err: bool = False):
    return deps.popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT if merge_err else subprocess.PIPE, env=env)


# ── 終局判定 ───────────────────────────────────────────────────────────────────

def judge(deps: Deps, rec: Record, stop: tuple[str, str] | None, rc: int,
          result: dict | None) -> tuple[str | None, str]:
    """TCS §2.4；回 `(None, "")`＝往下覆驗。"""
    if stop:
        return stop
    if (deps.run_dir(rec.id) / "halt").exists():       # `stop` 先移除了容器
        return "stopped", ""
    if rc == RC_RELAY:              # 中繼沒了；`result` 裡的連線錯誤只是它的後果
        return "error", "relay_gone"
    if result and result.get("is_error"):
        text = f"{result.get('api_error_status') or ''} {result.get('result') or ''}"
        slow = "(2062)" in text or re.search(r"\b1002\b", text)
        if "(2056)" in text or (re.search(r"\b429\b", text) and not slow):
            return "quota", ""
        if slow:
            return "rate", ""
        if re.search(r"\b(401|1004|1016)\b", text):
            return "error", "key_invalid"
        return "error", "api"
    if rc == 124:
        return "timeout", ""
    if rc == 75:
        return "main_gone", ""
    if not result:
        return "error", f"no_result_rc{rc}"
    return None, ""
