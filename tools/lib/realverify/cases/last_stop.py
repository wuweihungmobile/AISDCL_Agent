"""last_stop 家族（OI-20261229-003，需求 R9）：新視窗開場就知道「上次停在哪」。

RV-LASTSTOP1 事故重放（真逐字稿前段＋結束紀錄＋舊交接包）：真的跑 `SessionStart` hook ⇒ 停下時刻、
兩個原因、已重置、沒做完、交接包路徑；7 天後仍在；ack 後消失。RV-LASTSTOP2 舊視窗還活著 ⇒ 不出現；
逐字稿打不開 ⇒ 說讀不到；`claude -r` ⇒ 成本提示。RV-LASTSTOP3 真的 `claude -p --model haiku` 一次，
證明簡報進到模型看得到的地方。1／2 不起 claude。時鐘以包裝腳本撥（不改系統時間、無環境變數後門）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import sandbox as sandbox_mod
from ..driver import EnvMissing
from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .lost_window import _window
from .sessionctl_park import PY, ensure_fake_claude

_SID = "2d7cd9ee-20b1-4ac6-a4d1-741f4feaf92c"
_OLD_PKG = f"{_SID}_20261226T100412Z.md"
_LINES = 1603  # 事故逐字稿：撞週額度牆與關窗之後、無人視窗續跑之前
_TZ = timezone(timedelta(hours=8))
_NOW = datetime(2026, 12, 29, 22, 3, tzinfo=_TZ)
_WALL = datetime(2026, 12, 26, 23, 57, 57, tzinfo=_TZ)
_CLOSE = 1798302557.7663121
_RESET = datetime(2026, 12, 29, 19, 0, tzinfo=_TZ)
_HOOK = REPO / ".claude" / "hooks" / "context_budget_guard.py"
_COST = "LAST_STOP_SECONDS="
_WRAPPER = """import atexit, runpy, sys, time
from datetime import datetime
repo, stamp, hook = sys.argv[1:4]
sys.path[:0] = [repo + '/tools', repo + '/tools/lib', repo + '/.claude/hooks']
began = time.perf_counter()
from lib.sessionctl import last_stop
import session_brief_oi
cost, calls, real = [time.perf_counter() - began], [0], session_brief_oi._last_stop_texts
def timed(*args):  # 只量停工功能自己（含匯入與它起的 git）：兩個行程的牆鐘差在忙機上量不出 2 秒
    started = time.perf_counter()
    try:
        return real(*args)
    finally:
        cost.append(time.perf_counter() - started)
        calls[0] += 1
session_brief_oi._last_stop_texts = timed
atexit.register(lambda: print('%s%.3f calls=%d' % ('LAST_STOP_SECONDS=', sum(cost), calls[0]),
                              file=sys.__stderr__))
if stamp:
    last_stop._clock = lambda now=None: datetime.fromisoformat(stamp)
sys.argv = [hook]
runpy.run_path(hook, run_name='__main__')
"""


def _local(at: datetime) -> str:
    return at.astimezone().strftime("%m-%d %H:%M")


def _real_transcript() -> Path:
    path = (sandbox_mod.projects_dir() / sandbox_mod.slug_of(sandbox_mod.main_checkout_root())
            / f"{_SID}.jsonl")
    if not path.is_file():
        raise EnvMissing(f"這台機器沒有事故逐字稿：{path}")
    return path


def _seed(path: Path) -> None:
    """唯讀取真逐字稿前段寫成沙盒副本；mtime 設成關窗時刻（視窗之後沒人再寫）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _real_transcript().open("rb") as src, path.open("wb") as dst:
        for number, line in enumerate(src, 1):
            dst.write(line)
            if number >= _LINES:
                break
    os.utime(path, (_CLOSE, _CLOSE))


def _marker(sb: Sandbox, sid: str) -> None:
    path = sb.home / "traces" / "lost_window" / f"{sid}.marker.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sid": sid, "reason": "prompt_input_exit", "at": _CLOSE,
                                "idle_s": 0.047}), encoding="utf-8")


def _unmerged_worktree(sb: Sandbox) -> None:
    """沙盒 repo：main 上一筆基線，另開一棵工作樹放 1 筆未合入提交與 1 個未提交檔。"""
    git = lambda *a, cwd=sb.root: subprocess.run(  # noqa: E731
        ["git", *a], cwd=str(cwd), check=True, capture_output=True)
    git("branch", "-M", "main") if _has_head(sb.root) else git("checkout", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "base")
    tree = sb.root / "wt" / "half-done"
    git("worktree", "add", "-q", "-b", "half-done", str(tree))
    git("commit", "-q", "--allow-empty", "-m", "unmerged", cwd=tree)
    (tree / "dirty.txt").write_text("x", encoding="utf-8")


def _has_head(root: Path) -> bool:
    return subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=str(root),
                          capture_output=True, check=False).returncode == 0


def _env(sb: Sandbox) -> dict:
    home = str(sb.root / "home")
    return sb.env({"USERPROFILE": home, "HOME": home, "CLAUDE_PROJECT_DIR": str(sb.root),
                   "CLAUDE_CODE_SESSION_ID": sb.sid})


def _project(sb: Sandbox) -> Path:
    return sb.root / "home" / ".claude" / "projects" / sandbox_mod.slug_of(sb.root)


def _start(ctx: CaseContext, sb: Sandbox, *, now: datetime | None = _NOW,
           source: str = "startup", transcript: Path | None = None,
           shown: list | None = None, sid: str = "") -> tuple[str, float]:
    """跑一次真的 `SessionStart` hook；回（進模型的 `additionalContext`, 停工功能自己花的秒數）。"""
    wrapper = sb.write_file("run_session_start.py", _WRAPPER)
    sid = sid or sb.sid
    payload = {"session_id": sid, "hook_event_name": "SessionStart", "source": source,
               "cwd": str(sb.root),
               "transcript_path": str(transcript or _project(sb) / f"{sid}.jsonl")}
    done = subprocess.run(
        [PY, str(wrapper), str(REPO), now.isoformat() if now else "", str(_HOOK)],
        input=json.dumps(payload), text=True, encoding="utf-8", capture_output=True,
        env=dict(_env(sb), CLAUDE_CODE_SESSION_ID=sid), cwd=str(sb.root), timeout=60,
        check=False)
    ctx.check(done.returncode == 0, f"SessionStart hook rc={done.returncode} {done.stderr[-300:]}")
    cost = re.search(rf"^{_COST}([\d.]+) calls=[1-9]", done.stderr, re.MULTILINE)
    ctx.check(cost is not None, f"沒量到停工功能耗時（功能沒被呼叫？）：{done.stderr[-300:]!r}")
    rows = [json.loads(ln) for ln in done.stdout.splitlines() if ln.startswith("{")]
    text = "\n".join(str((r.get("hookSpecificOutput") or {}).get("additionalContext") or "")
                     for r in rows)
    ctx.check("[SDD-CTX-GUARD]" in text, f"簡報沒出現：{done.stdout[:300]!r}")
    if shown is not None:  # 畫面上給人看的 systemMessage
        shown.append("\n".join(str(r.get("systemMessage") or "") for r in rows))
    return text, float(cost.group(1))


def _block(text: str) -> str:
    start = text.find("📌")
    return "" if start < 0 else text[start:text.find(" 本 session 啟動時", start)]


def _scene(ctx: CaseContext) -> Sandbox:
    sb = Sandbox.create(probe_hook=False)
    ctx.sandboxes.append(sb)
    (sb.home / "handoff").mkdir(exist_ok=True)
    return sb


@case("RV-LASTSTOP1", "last_stop", refs=("OI-20261229-003",), spends_quota=False)
def rv_last_stop1(ctx: CaseContext) -> None:
    """事故重放：簡報講得出何時停、兩個原因、重置與否、沒做完什麼、從哪接；
    7 天後仍在；ack 後消失。"""
    sb = _scene(ctx)
    _unmerged_worktree(sb)
    _seed(_project(sb) / f"{_SID}.jsonl")
    _marker(sb, _SID)
    old = sandbox_mod.real_autosdd("handoff", _OLD_PKG)
    if old.is_file():
        shutil.copyfile(old, sb.home / "handoff" / _OLD_PKG)
    _start(ctx, sb)  # 暖機：第一次匯入要編譯，不算本功能的開場成本
    shown: list[str] = []
    text, spent = _start(ctx, sb, shown=shown)
    ctx.evidence(f"systemMessage：{shown[0]}")
    ctx.check("上次停在" in shown[0] and "週額度用完" in shown[0]
              and "直接打「繼續」就會接著做。" in shown[0], f"畫面上沒有停工短版：{shown[0]!r}")
    block = _block(text)
    ctx.evidence(f"簡報停工塊：{block}")
    ctx.evidence(f"停工功能自己花 {spent:.2f}s")
    ctx.check(spent <= 2.0, f"停工塊多花 {spent:.2f}s（上限 2s）")
    needles = [_local(_WALL), "週額度用完", f"{_local(_RESET)} 已重置", "您關掉視窗",
               _local(datetime.fromtimestamp(_CLOSE).astimezone()), "2 天 21 小時", "沒做完",
               "half-done（1 筆未合入、1 個未提交檔）", "handoff --ack", "sessionctl.py last-stop"]
    if old.is_file():
        needles.append(_OLD_PKG)
    missing = [n for n in needles if n not in block]
    ctx.check(not missing, f"簡報缺：{missing}\n{block}")
    for _ in (1, 2):  # E2E-NMA-32：隔 7 天、沒 ack，兩個新 sid 都要看到
        later, _cost = _start(ctx, sb, now=_NOW + timedelta(days=7), sid=str(uuid.uuid4()))
        ctx.check("週額度用完" in _block(later), f"隔 7 天應仍出現：{_block(later)!r}")
    costs = sorted(_start(ctx, sb)[1] for _ in range(5))  # E2E-NMA-35：中位數 ≤2 秒
    ctx.evidence(f"停工功能 5 次耗時 {costs}（中位 {costs[2]:.2f}s）")
    ctx.check(costs[2] <= 2.0, f"停工塊耗時中位 {costs[2]:.2f}s（上限 2s）")
    ctl = lambda *a: subprocess.run(  # noqa: E731
        [PY, str(REPO / "tools" / "sessionctl.py"), *a], cwd=str(sb.root), env=_env(sb),
        capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    made = ctl("last-stop")
    ctx.check(made.returncode == 0 and "LAST_STOP=found" in made.stdout,
              f"last-stop rc={made.returncode} {made.stdout[-300:]}{made.stderr[-300:]}")
    pkg = Path(made.stdout.split("停工紀錄：")[1].splitlines()[0])
    body = pkg.read_text(encoding="utf-8")
    ctx.check(pkg.parent == sb.home / "handoff" and "### 18 上次最後一則主控回覆全文" in body
              and "### 19 停下原因與重置時刻" in body, f"停工紀錄缺欄：{pkg}")
    status = ctl("status")
    ctx.check("last-stop: 上次停在" in status.stdout, f"status 沒有那一行：{status.stdout[:400]}")
    acked = ctl("handoff", "--ack", str(pkg))
    ctx.check(acked.returncode == 0, f"ack rc={acked.returncode} {acked.stderr[-200:]}")
    after, _ = _start(ctx, sb)
    ctx.check(not _block(after), f"ack 後不該再出現：{_block(after)!r}")


def _another(sb: Sandbox, sid: str, at: datetime, entrypoint: str) -> None:
    """同專案另一支逐字稿：關窗之後做過寫檔的工作（`entrypoint` 分互動／無人）。"""
    row = {"type": "assistant", "timestamp": at.isoformat(), "sessionId": sid,
           "cwd": str(sb.root), "entrypoint": entrypoint,
           "message": {"role": "assistant", "content": [
               {"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}]}}
    path = _project(sb) / f"{sid}.jsonl"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    os.utime(path, (at.timestamp(), at.timestamp()))


@case("RV-LASTSTOP2", "last_stop", refs=("OI-20261229-003",), spends_quota=False)
def rv_last_stop2(ctx: CaseContext) -> None:
    """舊視窗還活著 ⇒ 不出現；逐字稿打不開 ⇒ 說讀不到；`claude -r` 舊視窗 ⇒ 成本提示。"""
    sb = _scene(ctx)
    old = _project(sb) / f"{_SID}.jsonl"
    _seed(old)
    _marker(sb, _SID)
    with _window(sb, ensure_fake_claude(sb), _SID):
        alive, _ = _start(ctx, sb)
    ctx.check(not _block(alive), f"舊視窗活著仍出現：{_block(alive)!r}")
    closed, _ = _start(ctx, sb)  # 正對照：同一沙盒只差舊視窗關了；沒有它，功能整個壞掉也算過
    ctx.check("週額度用完" in _block(closed), f"舊視窗關掉後應出現：{_block(closed)!r}")
    ctx.evidence(f"舊視窗活著：無停工塊；關掉後：{_block(closed)[:160]}")
    later = datetime.fromtimestamp(_CLOSE, _TZ) + timedelta(days=1)
    bot, human = f"bot-{uuid.uuid4().hex[:8]}", f"new-{uuid.uuid4().hex[:8]}"
    _another(sb, bot, later, "sdk-cli")  # E2E-NMA-33(d)：只有無人視窗跑過 ⇒ 仍要顯示
    shown_d = _block(_start(ctx, sb)[0])
    ctx.check(_SID[:8] in shown_d, f"(d) 只有無人視窗跑過卻不顯示：{shown_d!r}")
    _another(sb, human, later + timedelta(hours=1), "cli")  # (c)：別的互動 session 做過工作
    shown_c = _block(_start(ctx, sb)[0])
    ctx.check(_SID[:8] not in shown_c, f"(c) 已被接著做仍顯示舊的：{shown_c!r}")
    for name in (bot, human):
        (_project(sb) / f"{name}.jsonl").unlink()
    hint, _ = _start(ctx, sb, source="resume", transcript=old)
    ctx.check("這是重開的舊視窗" in hint and "建議改開新視窗" in hint, f"缺成本提示：{hint[:400]}")
    cost = re.search(r"已停 .+?、上下文約 [\d,]+ token，快取已冷", hint)
    ctx.check(cost is not None, f"缺停多久／ctx／快取已冷：{hint[:400]}")
    ctx.evidence(f"(d) 仍顯示、(c) 不顯示；resume 提示：{cost.group(0)}")
    old.unlink()
    old.mkdir()  # 打不開的逐字稿
    bad, _ = _start(ctx, sb, now=None)
    ctx.check("讀不到" in bad, f"讀不到要講出來：{bad[:400]}")
    status = subprocess.run([PY, str(REPO / "tools" / "sessionctl.py"), "status"],
                            cwd=str(sb.root), env=_env(sb), capture_output=True, text=True,
                            encoding="utf-8", timeout=120, check=False)
    ctx.check("讀不到" in status.stdout, f"status 沒說讀不到：{status.stdout[:500]}")


@case("RV-LASTSTOP3", "last_stop", refs=("OI-20261229-003",), spends_quota=True)
def rv_last_stop3(ctx: CaseContext) -> None:
    """真 `claude -p --model haiku` 一次：簡報真的進到模型看得到的地方。"""
    sb = Sandbox.create(probe_hook=False)
    ctx.sandboxes.append(sb)
    sb.add_repo_hook("SessionStart", ".claude/hooks/context_budget_guard.py")
    seeded = str(uuid.uuid4())  # 真家目錄的沙盒專案 slug 下，用新 sid 免得與真逐字稿撞名
    project = sandbox_mod.projects_dir() / sandbox_mod.slug_of(sb.root)
    path = project / f"{seeded}.jsonl"
    try:
        _seed(path)
        os.utime(path)
        _marker(sb, seeded)
        ask = "你的開場資訊裡有一段以 📌 開頭的話。原樣抄出那一行，不要用任何工具。"
        got = ctx.run_claude(sb, ask)
        ctx.check(got.rc == 0 and not got.timed_out, f"claude rc={got.rc} {got.stderr[-200:]}")
        ctx.evidence(f"haiku 回覆：{got.stdout.strip()[:400]}")
        ctx.check("上次停在" in got.stdout and "週額度" in got.stdout,
                  f"模型沒看到簡報：{got.stdout[:400]!r}")
    finally:
        path.unlink(missing_ok=True)
