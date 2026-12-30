# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，寬字元計 2 欄、折行會切斷句意。
"""no_main_agent 家族：視窗意外不見時接不接（OI-20261229-003；E2E-NMA-18、19、21、22）。

RV-NMA12 用合成逐字稿（不花 token）跑真的 `--sentinel-tick`：替身互動視窗先被看到活著、再砍掉。
① 45 分內、快取熱又小 ⇒ 只開一個互動窗（`-r <sid>`、不含 `-p`），第二次不重開。
② 最後看到活著是 46 分前 ⇒ 零啟動、只通知一次、有交接包。
③ 登記目錄換成同名檔案（量不到）⇒ 零啟動、不得寫「視窗已死」。
④ 冷且大（約 39 萬）⇒ 開新（argv 無 `-r`）；熱且一樣大 ⇒ 仍 `-r <sid>`。
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from .. import fakeclaude
from .. import sandbox as sandbox_mod
from ..sandbox import write_excludes
from . import CaseContext, case
from .lost_window import _home, _hook, _resumes, _trace, _window
from .no_main_agent_e2e31 import _mine
from .no_main_agent_entry import _notices
from .sentinel import arm, grant_default, tick
from .sessionctl_park import (
    axis,
    ensure_fake_claude,
    install_tools,
    park_cleanup,
    remove_tasks_like,
    write_quota,
)


def _transcript(sb, ctx_tokens: int, hot: bool) -> Path:
    """沙盒主控逐字稿：15 分鐘前停在一個沒收尾的工具呼叫；`hot`＝1 小時快取層（還熱）。"""
    path = sb.root / "home" / ".claude" / "projects" / sandbox_mod.slug_of(sb.root) / f"{sb.sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    then = (datetime.now().astimezone() - timedelta(minutes=15)).isoformat()
    base = {"sessionId": sb.sid, "cwd": str(sb.root), "isSidechain": False, "entrypoint": "cli",
            "timestamp": then}
    usage = {"input_tokens": 10, "output_tokens": 10, "cache_read_input_tokens": ctx_tokens,
             "cache_creation_input_tokens": 500,
             "cache_creation": {"ephemeral_1h_input_tokens": 500 if hot else 0}}
    rows = [dict(base, type="user", uuid="u1", message={"role": "user", "content": "接著做"}),
            dict(base, type="assistant", uuid="a1", message={
                "role": "assistant", "id": "m1", "model": "claude-opus-5-6",
                "stop_reason": "tool_use", "usage": usage,
                "content": [{"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}]})]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8", newline="\n")
    return path


def _spawned(sb) -> list[dict]:
    """哨兵開的接手視窗（接回帶「意外中斷」、開新帶「按交接包繼續」）。"""
    return [c for c in fakeclaude.calls(sb.home)
            if any("意外中斷" in a or "按交接包繼續" in a for a in c["argv"])]


def _scene(ctx: CaseContext, *, tokens: int = 1100, hot: bool = True, mode: str = "resume_ok"):
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    write_excludes(sb.root, ("/home/",))  # 假家目錄不算工作樹變更（開新視窗前置要乾淨）
    write_quota(sb, [axis("five_hour", 5, 240), axis("seven_day", 5, 5 * 1440)])
    transcript = _transcript(sb, tokens, hot)
    exe = ensure_fake_claude(sb)
    fakeclaude.configure(sb.home, mode, sleep=40, projdir=transcript.parent)
    grant_default(sb)
    return sb, arm(ctx, sb, transcript), exe


def _seen_then_gone(ctx: CaseContext, sb, plan, exe) -> None:
    with _window(sb, exe, sb.sid):
        _hook(ctx, sb, "SessionStart", sb.sid)
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")
        ctx.check(not _spawned(sb), "視窗還活著就被接回")
    time.sleep(1)


def _again(ctx: CaseContext, sb, plan) -> None:
    for _ in (1, 2):
        r = tick(sb, plan, **_home(sb))
        ctx.check(r.returncode == 0, f"tick rc={r.returncode} {r.stderr[-300:]}")


def _state_file(sb) -> Path:
    return sb.home / "traces" / "lost_window" / f"{sb.sid}.state.json"


@case("RV-NMA12", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma12(ctx: CaseContext) -> None:
    """E2E-NMA-18／19／21／22：45 分內接一次；超過、量不到只通知；冷且大開新、熱的續原 session。"""
    # 18：45 分內、熱又小
    sb, plan, exe = _scene(ctx)
    with park_cleanup(sb):
        _seen_then_gone(ctx, sb, plan, exe)
        _again(ctx, sb, plan)
        got = _spawned(sb)
        ctx.check(len(got) == 1 and len(_resumes(sb)) == 1, f"(18) 應只接回一次：{got} {_trace(sb)}")
        argv = got[0]["argv"]
        ctx.check("-r" in argv and sb.sid in argv and "-p" not in argv, f"(18) argv：{argv[:4]}")
        ctx.evidence(f"(18) 開一次、argv {argv[:3]}（無 -p）、第二次不重開")
    # 19：最後看到活著是 46 分前
    sb, plan, exe = _scene(ctx)
    with park_cleanup(sb):
        _seen_then_gone(ctx, sb, plan, exe)
        state = json.loads(_state_file(sb).read_text(encoding="utf-8"))
        for row in state["observed"]:
            row["seen_at"] = time.time() - 46 * 60
        _state_file(sb).write_text(json.dumps(state), encoding="utf-8")
        _again(ctx, sb, plan)
        skips = [e for e in _trace(sb) if e.get("reason") == "stale_death"]
        ctx.check(not _spawned(sb) and skips, f"(19) {_spawned(sb)} {_trace(sb)}")
        ctx.check(_notices(sb) == 1, f"(19) 通知應恰一次：{_notices(sb)}")
        ctx.check(any(sb.home.rglob(f"{sb.sid}_*.md")), "(19) 沒有交接包")
        ctx.evidence("(19) stale_death、零啟動、通知恰一次、交接存在")
    # 21：量不到
    sb, plan, exe = _scene(ctx)
    with park_cleanup(sb):
        _seen_then_gone(ctx, sb, plan, exe)
        folder = sb.root / "home" / ".claude" / "sessions"
        shutil.rmtree(folder)
        folder.write_text("x", encoding="utf-8")
        _again(ctx, sb, plan)
        reasons = [str(e.get("reason")) for e in _trace(sb)]
        ctx.check(not _spawned(sb) and reasons and all(r == "registry_unreadable" for r in reasons),
                  f"(21) {reasons} {_spawned(sb)}")
        ctx.check(not any(sb.home.rglob(f"{sb.sid}_no_main_window.md")), "(21) 不得寫「視窗已死」")
        ctx.evidence(f"(21) {sorted(set(reasons))}、零啟動")
    # 22：同大小，冷 ⇒ 開新；熱 ⇒ 續原
    for hot, mode in ((False, "fresh_ok"), (True, "resume_ok")):
        sb, plan, exe = _scene(ctx, tokens=390_000, hot=hot, mode=mode)
        with park_cleanup(sb):
            _seen_then_gone(ctx, sb, plan, exe)
            tick(sb, plan, **_home(sb))
            got = _spawned(sb)
            ctx.check(len(got) == 1, f"(22 hot={hot}) {got} {_trace(sb)}")
            argv = got[0]["argv"]
            ctx.check(("-r" in argv and sb.sid in argv) if hot else "-r" not in argv,
                      f"(22 hot={hot}) argv：{argv[:3]} {_trace(sb)}")
            routes = [e.get("route") for e in _trace(sb) if e.get("event") == "lost_window_resumed"]
            ctx.check(routes and str(routes[-1]).startswith("resume" if hot else "fresh"),
                      f"(22 hot={hot}) route：{routes}")
            ctx.evidence(f"(22 {'熱' if hot else '冷'}) route={routes[-1]} argv={argv[:2]}")
            for name in _mine(sb):  # 開新視窗後產品替接手 session 武裝的哨兵也一併收掉
                remove_tasks_like(name)
            ctx.check(not _mine(sb), f"(22) 沙盒排程收不掉：{_mine(sb)}")
