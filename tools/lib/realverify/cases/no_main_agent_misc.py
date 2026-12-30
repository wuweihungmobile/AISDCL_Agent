# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，寬字元計 2 欄、折行會切斷句意。
"""no_main_agent 家族的排程拒絕與文字面（OI-20261229-003；E2E-NMA-11、15、27、37）。

RV-NMA13 沙盒內真的裝一支舊版 CI 派修排程（改名，不碰真機那支）：派修判定預設零動作、安裝被拒且不重裝、
卸除動詞拆得掉；另跑真的 `quota_policy.py --print-env-example` 與週停時的 `--pace` 全文（`ruling_io.pace_report`）。
"""
from __future__ import annotations

from pathlib import Path

from .. import fakeclaude
from ..sandbox import REPO
from . import CaseContext, case
from .no_main_agent_e2e31 import _LEGACY_CI, _mine
from .sentinel import grant_default
from .sessionctl_park import (
    PY,
    axis,
    ensure_fake_claude,
    get_task,
    install_tools,
    park_cleanup,
    run,
    write_quota,
)

_HALT_MARK = """
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
import quota_gate
from lib.sessionctl import ruling_io
now = datetime.now(timezone.utc).astimezone()
quota_gate.write_halt_marker(sys.argv[2], {
    "sid": sys.argv[2], "at": now.isoformat(), "band": "halt", "binding": "seven_day",
    "reset_at": (now + timedelta(days=3)).isoformat()})
sys.stdout.buffer.write(ruling_io.pace_report(sid=sys.argv[2]).encode("utf-8"))
"""

_ATTEMPT = """
import os, sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
root = Path(sys.argv[1])
sys.path[:0] = [str(root / "tools" / "lib"), str(root / "tools")]
from lib.ciwait import repair
now = datetime.now().astimezone()
board = SimpleNamespace(trust=SimpleNamespace(ok=False, reason="stub"), generated_at=now)
asked = []
deps = repair.default_deps(root)
deps.claude = lambda: asked.append("claude") or sys.argv[2]
deps.spawn = lambda *a, **k: asked.append("spawn")
out = repair.attempt(board, run=lambda argv: asked.append(argv), now=now, deps=deps)
print(out.reason, len(asked))
"""


@case("RV-NMA13", "no_main_agent", refs=("§4.5.17", "OI-20261229-003"), sched=True)
def rv_nma13(ctx: CaseContext) -> None:
    """E2E-NMA-11／15／27／37：派修不起窗口、舊排程不重裝可卸除、參數出處、週停文字。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    exe = ensure_fake_claude(sb)
    fakeclaude.configure(sb.home, "fail")
    grant_default(sb)
    name = f"AutoSDD_RVNMA_CIRepair_{sb.sid[:8]}"
    legacy = sb.write_file("legacy_ci.py", _LEGACY_CI)
    attempt = sb.write_file("attempt_ci.py", _ATTEMPT)
    with park_cleanup(sb):
        closed = sb.env()
        opened = dict(closed, AUTOSDD_HEADLESS_AUTOSTART="1")
        verb = lambda v, env: run([PY, str(legacy), str(sb.root), name, v], cwd=sb.root, env=env, timeout=180)  # noqa: E731
        ctx.sched_track(name)
        made = verb("install", opened)
        ctx.check(made.returncode == 0 and get_task(name), f"舊排程登記：{made.stdout} {made.stderr[-300:]}")
        before = get_task(name)
        refused = verb("install", closed)
        ctx.check(refused.returncode != 0 and "no_main_agent" in refused.stdout, f"(15) 安裝應拒：{refused.stdout}")
        after = get_task(name)
        ctx.check(after and after["arguments"] == before["arguments"] and after["next_run_time"] == before["next_run_time"],
                  f"(15) 被拒後排程被改了：{before} → {after}")
        removed = verb("remove", closed)
        ctx.check(removed.returncode == 0 and get_task(name) is None and not _mine(sb), f"(15) 卸除：{removed.stdout}")
        ctx.evidence(f"(15) 拒裝 rc={refused.returncode}、舊排程原樣；remove 後排程器回讀查無")
        results = {}
        for tag, env in (("closed", closed), ("open", opened)):
            got = run([PY, str(attempt), str(sb.root), str(exe)], cwd=sb.root, env=env, timeout=120)
            results[tag] = got.stdout.strip().splitlines()[-1:]
        ctx.check(results["closed"] == ["no_main_agent 0"], f"(11) {results}")
        ctx.check(results["open"] == ["board_untrusted 0"], f"(11) 對照組沒有走到門之後：{results}")
        ctx.check(not fakeclaude.calls(sb.home), f"(11) 起了 claude：{fakeclaude.calls(sb.home)}")
        ctx.evidence(f"(11) 門關＝no_main_agent、門開＝board_untrusted（證明是門擋的）；{results}")
        shown = run([PY, str(Path("tools") / "lib" / "quota_policy.py"), "--print-env-example"], cwd=REPO, env=sb.env(), timeout=60)
        lines = shown.stdout.splitlines()
        for key, value, sample in (("AUTOSDD_SWITCH_FOLLOWUP_CALLS", "46", "n=13"),
                                   ("AUTOSDD_SWITCH_FRESH_CTX_TOKENS", "107095", "n=61")):
            at = [i for i, ln in enumerate(lines) if ln == f"{key}={value}"]
            ctx.check(len(at) == 1 and sample in lines[at[0] - 1], f"(27) {key}：{lines[at[0] - 1:at[0] + 1] if at else '查無'}")
        ctx.evidence("(27) 兩鍵出廠 46／107095，說明欄有樣本數")
        write_quota(sb, [axis("five_hour", 20, 240), axis("seven_day", 100, 3 * 1440)])
        env = dict(sb.env(), CLAUDE_CODE_SESSION_ID=sb.sid)
        mark = run([PY, "-c", _HALT_MARK, str(sb.root), sb.sid], cwd=sb.root, env=env, timeout=60)
        ctx.check(mark.returncode == 0, f"(37) 印 --pace 全文失敗：{mark.stderr[-300:]}")
        said = mark.stdout
        for needle in ("可以放心關掉視窗", "重置時刻", "開場會自動提示"):
            ctx.check(needle in said, f"(37) 缺「{needle}」：{said[-600:]}")
        ctx.check("重置後自動接續" not in said, f"(37) 含無條件的自動接續：{said[-600:]}")
        ctx.evidence(f"(37) {[ln for ln in said.splitlines() if '關掉視窗' in ln][:1]}")
