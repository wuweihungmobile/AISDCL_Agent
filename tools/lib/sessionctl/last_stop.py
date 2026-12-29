"""新視窗開場就知道「上次停在哪」（OI-20261229-003；需求 R9）。

WHY：掌舵者的真實流程是「週額度用完 → 關掉視窗 → 等幾天重置 → 自己開新視窗」。關窗後什麼都不准
自己跑，所以接續只能發生在**開新視窗那一刻**：本檔現找「同專案最近一個停下來而沒人接手的主視窗」，
回一份事實給 SessionStart 簡報、`sessionctl status`、`sessionctl last-stop`；零 token、不起任何行程
（只跑 git 查詢）。

不看交接包 TTL（週額度一等就是 3～7 天），只看逐字稿 `LOOKBACK_DAYS` 天內的。
只讀互動視窗的記錄（`entrypoint` 不是 `sdk-*`）：無人視窗接在同一支逐字稿後面跑的那段不算主控
做過事，也不算「有人接手」。「接手」＝該 sid 的交接包在停下之後被別的 session ack／已 spawn；
「其後另一個主視窗做過真工作」由「挑最近一個做過真工作的主視窗」自然涵蓋。
任何量不到都要講出來，不得靜默。
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import quota_limits
import transcript_activity

from . import handoff, seal
from . import lost_window_facts as facts

LOOKBACK_DAYS = 45  # 週額度最長等 7 天；刻意遠大於它，也與交接包 TTL 無關
MAX_SCANNED = 20  # 由新到舊最多看幾支逐字稿（開場時間上限）
TAIL_BYTES = 8 * 1024 * 1024
CACHE_TTL_SECONDS = 3600  # 主控快取壽命 1 小時
_SKEW = 60.0
_REPO = Path(__file__).resolve().parents[3]
_CMD = "python tools/sessionctl.py"
_HEADLESS = "sdk"  # entrypoint 前綴：sdk-cli／sdk-ts…＝無人視窗


@dataclass
class Stop:
    """一個停下的主視窗。時刻一律 epoch 秒；`limit` 空字串＝沒撞額度牆。"""

    sid: str
    transcript: Path
    last_at: float = 0.0  # 最後一筆互動視窗記錄
    worked: bool = False
    limit: str = ""  # weekly｜five_hour｜spend｜quota
    limit_at: float = 0.0
    reset_at: float | None = None
    closed_at: float | None = None
    closed: str = ""  # human｜lost｜unknown
    closed_reason: str = ""
    last_reply: str = ""
    unreadable: bool = False

    @property
    def stopped_at(self) -> float:
        return self.limit_at if self.limit else self.last_at


def _clock(now: datetime | None = None) -> datetime:
    """唯一的「現在」取值點（真機案例以此撥快時鐘，不改系統時間）。"""
    return handoff._aware(now)  # noqa: SLF001


def _epoch(raw: object) -> float | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _tail_lines(path: Path):
    with path.open("rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        if size > TAIL_BYTES:
            handle.seek(size - TAIL_BYTES)
            handle.readline()
        return handle.read().decode("utf-8", errors="replace").splitlines()


def _interactive(path: Path):
    """互動視窗的 user／assistant 記錄（由舊到新）；無人視窗與子代理的記錄略過。"""
    for line in _tail_lines(path):
        if '"timestamp"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("type") not in ("user", "assistant") \
                or rec.get("isSidechain") \
                or str(rec.get("entrypoint") or "").startswith(_HEADLESS):
            continue
        at = _epoch(rec.get("timestamp"))
        if at is not None:
            yield at, rec


def _limit_kind(rec: dict, text: str, classified: str) -> str:
    if classified == quota_limits.LIMIT_SPEND:
        return "spend"
    raw = str((rec.get("quotaLimits") or {}).get("rateLimitType") or text).lower()
    if "seven_day" in raw or "week" in raw:
        return "weekly"
    if "five_hour" in raw or "5-hour" in raw or "session limit" in raw:
        return "five_hour"
    return "quota"


def scan(path: Path) -> tuple[Stop, bool]:
    """讀一支逐字稿：回 `(Stop, 是不是主視窗)`。讀不到 ⇒ `unreadable`。"""
    stop = Stop(sid=path.stem, transcript=path)
    seen = False
    try:
        for at, rec in _interactive(path):
            seen = True
            stop.last_at = max(stop.last_at, at)
            if rec["type"] != "assistant":
                continue
            message = rec.get("message") or {}
            content = message.get("content")
            blocks = content if isinstance(content, list) else []
            text = content if isinstance(content, str) else "\n".join(
                str(b.get("text") or "") for b in blocks
                if isinstance(b, dict) and b.get("type") == "text")
            if message.get("model") == quota_limits.SYNTHETIC_MODEL:
                event = quota_limits._limit_event(rec, str(rec.get("timestamp")), text)  # noqa: SLF001
                if event["kind"] in (quota_limits.LIMIT_SESSION, quota_limits.LIMIT_SPEND):
                    reset = quota_limits.event_reset_at(
                        event, datetime.fromtimestamp(at).astimezone())
                    stop.limit = _limit_kind(rec, text, event["kind"])
                    stop.limit_at, stop.reset_at = at, reset.timestamp() if reset else None
                continue
            stop.limit, stop.limit_at, stop.reset_at = "", 0.0, None  # 牆之後又答得出話＝已過
            if text.strip():
                stop.last_reply = text.strip()
            if any(isinstance(b, dict) and b.get("type") == "tool_use"
                   and b.get("name") not in transcript_activity.READ_ONLY_TOOLS for b in blocks):
                stop.worked = True
    except OSError:
        stop.unreadable = True
    return stop, seen


def _candidate(project: Path, current: str, now: datetime) -> Stop | None:
    floor = now.timestamp() - LOOKBACK_DAYS * 86400
    files = []
    for path in project.glob("*.jsonl"):
        if path.stem != current:
            mtime = path.stat().st_mtime
            if mtime >= floor:
                files.append((mtime, path))
    best: Stop | None = None
    for mtime, path in sorted(files, reverse=True)[:MAX_SCANNED]:
        if best is not None and mtime < best.last_at:
            break  # 更舊的檔不可能有更晚的記錄
        stop, seen = scan(path)
        if stop.unreadable:
            return best or Stop(sid=path.stem, transcript=path, last_at=mtime, unreadable=True)
        if seen and (stop.worked or stop.limit) and (best is None or stop.last_at > best.last_at):
            best = stop
    return best


def _closing(stop: Stop, boot: Callable[[], float | None]) -> None:
    from . import lost_window  # noqa: PLC0415 — 「人關的」判準只有那一家

    marker = facts.read_marker(stop.sid)
    ended = marker.get("at")
    if isinstance(ended, (int, float)) and ended >= stop.last_at - _SKEW * 2:
        reason = str(marker.get("reason"))
        human = reason in facts.END_HUMAN or lost_window.end_verdict(marker, ended, boot()) != ""
        stop.closed_at, stop.closed_reason = float(ended), reason
        stop.closed = "human" if human else "lost"
    elif isinstance(marker.get("started_at"), (int, float)) and ended is None:
        stop.closed = "lost"
    else:
        stop.closed = "unknown"


def _taken_over(stop: Stop, env: Mapping, now: datetime) -> bool:
    for row in handoff.list_handoffs(None, now, env):
        if row["sid"] != stop.sid:
            continue
        path = row["path"]
        for mark in (path.with_suffix(".ack"), path.with_suffix(".resumed")):
            if mark.exists() and mark.stat().st_mtime >= stop.stopped_at - _SKEW \
                    and seal.acker_sid(path) != stop.sid:
                return True
        if seal._spawned(path, now) and path.stat().st_mtime >= stop.last_at - 600:  # noqa: SLF001
            return True
    return False


def _live(sid: str) -> bool:
    """這個 sid 還有互動視窗開著嗎（無人視窗不算）。"""
    from claude_session_registry import registry_rows  # noqa: PLC0415

    rows = [r for r in registry_rows() if r.get("sessionId") == sid
            and not str(r.get("entrypoint") or "").startswith(_HEADLESS)]
    if not rows:
        return False
    if sys.platform == "win32":
        from . import procstop  # noqa: PLC0415

        return any(not str(w.get("entrypoint") or "").startswith(_HEADLESS) for w in
                   procstop.live_windows_of(sid, created_of=procstop.created_filetime))
    import proc_identity  # noqa: PLC0415

    return any(proc_identity.pid_alive(int(r.get("pid") or 0)) for r in rows)


def find(project: Path, current: str, *, env: Mapping | None = None, now: datetime | None = None,
         live: Callable[[str], bool] | None = None,
         boot: Callable[[], float | None] | None = None) -> Stop | None:
    """同專案最近一個停下來、沒人接手、視窗已不在的主視窗；沒有 ⇒ `None`。"""
    env, now = os.environ if env is None else env, _clock(now)
    if not project.is_dir():
        return None
    stop = _candidate(project, str(current or ""), now)
    if stop is None or (live or _live)(stop.sid):
        return None
    if not stop.unreadable:
        if _taken_over(stop, env, now):
            return None
        _closing(stop, boot or facts.boot_time)
    return stop


# ──────────────────────────────────────────────────────────────── 白話
def _when(at: float | None) -> str:
    return datetime.fromtimestamp(at).astimezone().strftime("%m-%d %H:%M") if at else "量不到"


def _span(seconds: float) -> str:
    hours, minutes = divmod(int(max(seconds, 0)) // 60, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days} 天 {hours} 小時"
    return f"{hours} 小時 {minutes} 分" if hours else f"{minutes} 分鐘"


_LIMIT_TEXT = {"weekly": "週額度用完", "five_hour": "五小時額度用完",
               "spend": "月支出上限到了", "quota": "額度用完"}
_HUMAN_TEXT = {"stopped_by_command": "您下指令停掉它", "resume": "您切到別的對話",
               "logout": "您登出"}


def reason_line(stop: Stop, now: datetime) -> str:
    """「上次停在何時：為什麼；重置了沒；隔了多久」一行。"""
    parts = []
    if stop.limit:
        if stop.limit == "spend":
            tail = "（不會自己重置，要提高上限）"
        elif stop.reset_at is None:
            tail = "（重置時刻量不到）"
        elif stop.reset_at <= now.timestamp():
            tail = f"（{_when(stop.reset_at)} 已重置）"
        else:
            tail = (f"（{_when(stop.reset_at)} 重置，還要等 "
                    f"{_span(stop.reset_at - now.timestamp())}）")
        parts.append(_LIMIT_TEXT[stop.limit] + tail)
    if stop.closed == "human":
        verb = _HUMAN_TEXT.get(stop.closed_reason, "您關掉視窗")
        parts.append(f"{_when(stop.closed_at)} {verb}")
    elif stop.closed == "lost":
        parts.append("視窗意外中斷（不是您關的）")
    else:
        parts.append("關閉方式量不到")
    latest = max(stop.stopped_at, stop.closed_at or 0.0)
    return (f"上次停在 {_when(stop.stopped_at)}（session {stop.sid[:8]}）：{'；'.join(parts)}，"
            f"隔了 {_span(now.timestamp() - latest)}。")


# ──────────────────────────────────────────────────────────────── 沒做完的
def _backlog(repo: Path) -> tuple[int, list[str]] | None:
    """未結工作項（`openitems` 既有積壓判準 `State.work`）：`(數目, 前三項)`；量不到 ⇒ `None`。"""
    from lib.openitems import gate  # noqa: PLC0415

    state = gate.load_state(repo)
    if state is None:
        return None
    rows = sorted(state.work, key=lambda i: (i.get("opened", ""), i["id"]))
    return len(rows), [f"{i['id']} {str(i.get('title') or '')[:30]}".strip() for i in rows[:3]]


def _git(repo: Path, *args: str) -> list[str] | None:
    lines, _why = handoff.build.git_lines(handoff.build.default_runner, repo, *args)
    return lines


def _worktrees(repo: Path, budget: float = 1.2) -> list[tuple[str, int | None, int | None]] | None:
    """`(工作樹名, 領先 main 的提交數, 未提交檔數)`，只回有東西沒收的；量不到的格子是 `None`。"""
    listing = _git(repo, "worktree", "list", "--porcelain")
    if listing is None:
        return None
    trees, path = [], None
    for line in listing:
        if line.startswith("worktree "):
            path = Path(line[9:])
            trees.append([path, ""])
        elif line.startswith("branch ") and trees:
            trees[-1][1] = line[7:].removeprefix("refs/heads/")
    fmt = "--format=%(refname:short)\t%(ahead-behind:main)"
    refs = _git(repo, "for-each-ref", "refs/heads", fmt)
    ahead = {}
    for line in refs or []:
        name, _, pair = line.partition("\t")
        ahead[name] = int(pair.split()[0]) if pair.split() else None
    pool, deadline = ThreadPoolExecutor(8), time.monotonic() + budget
    jobs = [pool.submit(_git, tree, "status", "--porcelain") for tree, _ in trees]
    out = []
    for (tree, branch), job in zip(trees, jobs, strict=True):
        try:
            lines = job.result(timeout=max(deadline - time.monotonic(), 0.01))
        except TimeoutError:
            lines = None
        commits = ahead.get(branch, 0 if refs is not None else None) if branch else 0
        dirty = None if lines is None else len(lines)
        if commits or dirty or commits is None or dirty is None:
            out.append((tree.name, commits, dirty))
    pool.shutdown(wait=False, cancel_futures=True)
    return sorted(out, key=lambda r: (-(r[1] or 0), -(r[2] or 0), r[0]))


def _count(value: int | None) -> str:
    return "量不到" if value is None else str(value)


def _broken(stop: Stop, env: Mapping, now: datetime) -> str:
    from . import oldwin  # noqa: PLC0415

    agents = facts.open_agents(stop.sid, stop.transcript, env, now.timestamp())
    shells = oldwin.bg_shells(stop.transcript)[0]
    if not agents and not shells:
        return ""
    ids = "、".join(a["id"][:8] for a in agents[:3])
    return (f"斷掉的背景代理 {len(agents)} 支" + (f"（{ids}）" if ids else "")
            + f"、背景工作 {len(shells)} 個")


def unfinished_line(stop: Stop, repo: Path, *, env: Mapping, now: datetime,
                    backlog: Callable | None = None, worktrees: Callable | None = None) -> str:
    parts = []
    try:
        got = (backlog or _backlog)(repo)
        parts.append("未結工作項量不到" if got is None else
                     f"未結 {got[0]} 項" + (f"（前三：{'；'.join(got[1])}）" if got[1] else ""))
    except Exception as exc:  # noqa: BLE001 — 量不到要講出來
        parts.append(f"未結工作項量不到（{type(exc).__name__}）")
    try:
        rows = (worktrees or _worktrees)(repo)
        if rows is None:
            parts.append("工作樹狀態量不到")
        elif rows:
            shown = "、".join(f"{n}（{_count(c)} 筆未合入、{_count(d)} 個未提交檔）"
                             for n, c, d in rows[:3])
            parts.append(f"{len(rows)} 棵工作樹有東西沒收：{shown}" + ("…" if rows[3:] else ""))
    except Exception as exc:  # noqa: BLE001
        parts.append(f"工作樹狀態量不到（{type(exc).__name__}）")
    try:
        if text := _broken(stop, env, now):
            parts.append(text)
    except Exception as exc:  # noqa: BLE001
        parts.append(f"背景代理量不到（{type(exc).__name__}）")
    return "沒做完：" + "；".join(parts) + "。"


# ──────────────────────────────────────────────────────────────── 交接包
def package_path(stop: Stop) -> Path:
    """一次停工一個包：檔名由停下時刻決定 ⇒ 開幾個新視窗都是同一個。"""
    stamp = datetime.fromtimestamp(stop.stopped_at, UTC).strftime("%Y%m%dT%H%M%SZ")
    return handoff._base(None) / f"{stop.sid}_{stamp}.md"  # noqa: SLF001 — 寫入端的居所


def older_package(stop: Stop, env: Mapping, now: datetime) -> Path | None:
    """停工前舊視窗自己封的最新交接包（其後又有工作也保留：主控層的交代仍值得讀）。"""
    own = package_path(stop).name
    rows = [r["path"] for r in handoff.list_handoffs(None, now, env)
            if r["sid"] == stop.sid and r["path"].name != own]
    return rows[-1] if rows else None


def write_package(stop: Stop, *, env: Mapping | None = None, now: datetime | None = None,
                  repo: Path | None = None, runner=None, quota_fn=None) -> Path:
    """停工紀錄：既有交接包機械層＋「最後一則回覆全文」「停下原因」兩欄；已存在就不覆寫。"""
    env, now = os.environ if env is None else env, _clock(now)
    repo = Path(repo or _REPO)
    path = package_path(stop)
    if path.exists():
        return path
    extra = (("上次最後一則主控回覆全文", handoff.build._quote(stop.last_reply)  # noqa: SLF001
              if stop.last_reply else "量不到：逐字稿尾段沒有互動視窗的回覆"),
             ("停下原因與重置時刻", reason_line(stop, now)))
    try:
        mech = handoff.build.build_mechanical(stop.sid, stop.transcript, repo=repo, now=now,
                                              runner=runner, package=path, extra=extra,
                                              quota_fn=quota_fn)
    except Exception as exc:  # noqa: BLE001 — 機械層壞了仍要留下兩欄
        mech = f"量不到：{type(exc).__name__}: {exc}\n\n" + "\n\n".join(
            f"### {t}\n{v}" for t, v in extra)
    handoff._write(path, f"# 交接包 <!-- sessionctl-handoff sid={stop.sid} "  # noqa: SLF001
                   f"at={now.isoformat()} -->\n\n## 機械層\n\n{handoff._DATA_NOTICE}\n\n{mech}"  # noqa: SLF001
                   f"\n\n{handoff.MAIN_MARK}\n\n{handoff._skeleton()}\n")  # noqa: SLF001
    return path


# ──────────────────────────────────────────────────────────────── 出口
def block(project: Path, current: str, *, env: Mapping | None = None, now: datetime | None = None,
          repo: Path | None = None, live=None, backlog=None, worktrees=None) -> str:
    """SessionStart 簡報最前面那一塊；沒有上次停工 ⇒ `""`。"""
    env, now = os.environ if env is None else env, _clock(now)
    repo = Path(repo or _REPO)
    try:
        stop = find(project, current, env=env, now=now, live=live)
        if stop is None:
            return ""
        if stop.unreadable:
            return (f"\n📌 上次停工資訊讀不到：{stop.transcript}（檔案打不開）。"
                    f"請告訴使用者，並用 {_CMD} status 與 git log 找回進度。\n")
        pkg, older = package_path(stop), older_package(stop, env, now)
        lines = [f"📌 {reason_line(stop, now)}",
                 unfinished_line(stop, repo, env=env, now=now, backlog=backlog,
                                 worktrees=worktrees),
                 "主控第一個動作：把上面兩行告訴使用者 → 跑 "
                 f"`{_CMD} last-stop`（產出停工紀錄 {pkg}，含上次最後回覆全文）→ 讀它、重驗 → "
                 f"`{_CMD} handoff --ack {pkg}`，然後直接接著做，不用等人重貼背景。"]
        if older:
            lines.append(f"舊交接包（停工前封存，主控層可參考）：{older}")
    except Exception as exc:  # noqa: BLE001 — 不得擋 SessionStart，但不靜默
        return f"\n📌 上次停工資訊量不到（{type(exc).__name__}）：跑 `{_CMD} last-stop` 查。\n"
    return "\n" + "\n".join(lines) + "\n"


def _last_context(path: Path) -> tuple[float, int]:
    last, tokens = 0.0, 0
    for at, rec in _interactive(path):
        usage = (rec.get("message") or {}).get("usage")
        if rec["type"] == "assistant" and isinstance(usage, dict):
            size = sum(int(usage.get(k) or 0) for k in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if size:
                last, tokens = at, size
    return last, tokens


def resume_hint(transcript: Path, *, now: datetime | None = None) -> str:
    """人用 `claude -r` 重開舊視窗：停太久（快取已冷）就提示改開新視窗。只提示、不擋。"""
    now = _clock(now)
    try:
        last, tokens = _last_context(transcript)
    except OSError:
        return "\n⚠️ 舊視窗的停工時間與上下文大小讀不到；停很久的話建議改開新視窗。\n"
    gap = now.timestamp() - last
    if not tokens or gap < CACHE_TTL_SECONDS:
        return ""
    return (f"\n⚠️ 這是重開的舊視窗：已停 {_span(gap)}、上下文約 {tokens:,} token，快取已冷；"
            f"在這裡繼續要先重寫約 {tokens:,} token。建議改開新視窗（開場會自動提示從哪接）。"
            "只是提示，不擋你。\n")


def status_line(env: Mapping | None = None, *, repo: Path | None = None) -> str:
    """`sessionctl status` 用的同一行；沒有 ⇒ `""`。"""
    env = os.environ if env is None else env
    try:
        current = str(env.get("CLAUDE_CODE_SESSION_ID") or "")
        root = Path(repo or env.get("CLAUDE_PROJECT_DIR") or _REPO)
        stop = find(handoff._project_dir(root), current, env=env)  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001
        return f"last-stop: 量不到（{type(exc).__name__}）"
    if stop is None:
        return ""
    if stop.unreadable:
        return f"last-stop: 讀不到 {stop.transcript}"
    return f"last-stop: {reason_line(stop, _clock(None))}（詳情：{_CMD} last-stop）"


def cli(argv: list[str], env: Mapping | None = None) -> int:
    """`sessionctl last-stop`：印事實、產停工紀錄、印路徑與 ack 指令。rc 0；沒有上次停工也 rc 0。"""
    env = os.environ if env is None else env
    repo = Path(env.get("CLAUDE_PROJECT_DIR") or _REPO)
    now = _clock(None)
    stop = find(handoff._project_dir(repo), str(env.get("CLAUDE_CODE_SESSION_ID") or ""),  # noqa: SLF001
                env=env, now=now)
    if stop is None:
        print("LAST_STOP=none（沒有未接手的上次停工）")
        return 0
    if stop.unreadable:
        print(f"LAST_STOP=unreadable {stop.transcript}")
        return 1
    path = write_package(stop, env=env, now=now, repo=repo)
    print(reason_line(stop, now))
    print(unfinished_line(stop, repo, env=env, now=now))
    print(f"停工紀錄：{path}\n讀完重驗後：{_CMD} handoff --ack {path}\nLAST_STOP=found")
    return 0


__all__ = ["LOOKBACK_DAYS", "Stop", "block", "cli", "find", "package_path", "resume_hint",
           "status_line", "write_package"]
