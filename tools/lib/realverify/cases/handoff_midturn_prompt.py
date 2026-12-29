"""RV-HC6：掌舵者在 AI 做事途中送出的話，也要進交接包（OI-20261229-004）。

那種話在逐字稿裡是 `queued_command` 附件，不是一般提示；漏收的後果是下一個視窗不知道他改過要求。
全程真命令列（`handoff --build` → `--finalize`）、合成逐字稿、零 token、不碰排程。
"""
from __future__ import annotations

import json
from pathlib import Path

from . import CaseContext, case
from .no_main_agent import _home, _synthetic_transcript
from .sessionctl_park import ctl, filled_main, install_tools

_MID = "請注意要修改 PRD 內容（回合中途送出）"
_ROWS = "#1-#999 已答"


def _queued(sid: str, text: str) -> str:
    row = {"type": "attachment", "sessionId": sid, "isSidechain": False,
           "timestamp": "2026-12-29T14:17:18.738Z",
           "attachment": {"type": "queued_command", "prompt": text, "commandMode": "prompt",
                          "origin": {"kind": "human"}}}
    return json.dumps(row, ensure_ascii=False) + "\n"


@case("RV-HC6", "handover_continuity", refs=("OI-20261229-004",))
def rv_hc6(ctx: CaseContext) -> None:
    """只對帳第一則 ⇒ finalize 點名缺 #2（中途那則算數）；補上後封存，全文檔與第 5 欄都有原話。"""
    sb = ctx.sandbox(probe_hooks=False)
    install_tools(sb)
    transcript = _synthetic_transcript(sb)
    opening, *rest = transcript.read_text(encoding="utf-8").splitlines()
    head = json.dumps(dict(json.loads(opening), origin={"kind": "human"}), ensure_ascii=False)
    rows = [head, *rest]
    transcript.write_text("\n".join(rows) + "\n" + _queued(sb.sid, _MID)
                          + _queued(sb.sid, "<task-notification>背景回報不算"),
                          encoding="utf-8", newline="\n")
    built = ctl(sb, "handoff", "--build", "--session-id", sb.sid, extra=_home(sb))
    ctx.check(built.returncode == 0, f"build rc={built.returncode} {built.stderr[-300:]}")
    pkg = Path(built.stdout.strip().splitlines()[-1])
    text = filled_main(pkg.read_text(encoding="utf-8"))
    ctx.check(_MID in text and _ROWS in text, "機械層第 5 欄沒有中途那則（或樣板改了）")
    pkg.write_text(text.replace(_ROWS, "#1 已答"), encoding="utf-8", newline="\n")
    first = ctl(sb, "handoff", "--finalize", str(pkg), extra=_home(sb))
    said = first.stdout + first.stderr
    ctx.check(first.returncode != 0 and "缺 #2" in said and "#3" not in said,
              f"漏對帳中途那則應被擋：rc={first.returncode} {said[-400:]}")
    pkg.write_text(text.replace(_ROWS, "#1 已答\n#2 已答"), encoding="utf-8", newline="\n")
    second = ctl(sb, "handoff", "--finalize", str(pkg), extra=_home(sb))
    ctx.check(second.returncode == 0, f"finalize rc={second.returncode} {second.stderr[-400:]}")
    prompts = pkg.with_suffix(".prompts.md").read_text(encoding="utf-8")
    ctx.check("共 2 則" in prompts and _MID in prompts, f"全文檔缺中途那則：{prompts[:300]}")
    ctx.evidence("中途訊息：未對帳被擋（缺 #2）→ 補上後封存，全文檔 2 則、第 5 欄有原話")
