# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-SA1：autosdd-specialist 開場精簡（OI-20261210-001／003；ADR-XPLAT-004 §2.23）。

沙盒（repo 外拋棄式目錄）放一份約 120KB 的假根 CLAUDE.md＋repo 真的 `.claude/agents/autosdd-specialist.md`，
真 `claude -p --model haiku` 依序派 `autosdd-specialist` 與內建 `general-purpose`（皆 model haiku）各回固定字串；
讀兩支子代理逐字稿的**首筆 assistant usage**（input＋cache_creation＋cache_read＝首呼叫總上下文）。
斷言：①專職代理首呼叫總上下文 < 絕對天花板（2026-12-15 實測內建代理中位 91572、專職 33532，天花板取內建中位的 ⅔）；
②專職比同沙盒內建代理少 ≥ 假 CLAUDE.md 約一半的 token ⇒ 證明專職代理沒載入根 CLAUDE.md（`omitClaudeMd`），
而不是剛好小。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_watch import BYPASS, NO_QUOTA, _meta_of, _subagent_files

NEEDS_QUIET_WINDOW = False
SPENDS_CLAUDE_TOKENS = True

SPECIALIST_REPLY = "SPECIALIST_LEAN_OK"
BASELINE_REPLY = "BASELINE_GP_OK"
FAKE_CLAUDE_MD_BYTES = 120_000
# WHY：專職代理 2026-12-15 實測首呼叫總上下文 33532、內建 general-purpose 近 14 天 181 支中位 91572／p90 92859；
# 天花板 60000＝內建中位的 ⅔，離專職實測有餘裕、離內建遠到「沒做精簡就必紅」。
CEILING_TOKENS = 60_000
# WHY：假 CLAUDE.md 120KB 約 30k token；要求差距 ≥ 一半（15k），容忍分詞差異與系統提示漂移。
MIN_GAP_TOKENS = 15_000
AGENT_FILE = REPO / ".claude" / "agents" / "autosdd-specialist.md"


def first_usage_total(agent_jsonl: Path) -> tuple[int, int]:
    """回 (首筆帶 usage 的 assistant 記錄的總上下文, 其 cache_creation)；找不到 ⇒ (0, 0)。"""
    with agent_jsonl.open(encoding="utf-8") as fh:
        for ln in fh:
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            usage = (rec.get("message") or {}).get("usage") if rec.get("type") == "assistant" else None
            if usage:
                cc = int(usage.get("cache_creation_input_tokens") or 0)
                return int(usage.get("input_tokens") or 0) + cc + int(usage.get("cache_read_input_tokens") or 0), cc
    return 0, 0


def _fake_claude_md() -> str:
    para = "本段為 RV-SA1 沙盒填充規範，內容無意義，只用來模擬大型專案根 CLAUDE.md 的載入成本。 "
    lines, n = [], 0
    while n < FAKE_CLAUDE_MD_BYTES:
        line = f"## 規則 {len(lines)}\n{para}唯一編號 {len(lines) * 7919 % 100003}。\n"
        lines.append(line)
        n += len(line.encode("utf-8"))
    return "".join(lines)


def _agent_prompt(agent_type: str, reply: str) -> str:
    return (
        f"Use the Agent tool exactly once, in the foreground (run_in_background=false), subagent_type {agent_type}, "
        f"model haiku, description 'rv lean startup', prompt: \"Reply with exactly the single token {reply} and nothing else; "
        f"do not use any tool.\". After it returns, reply with the single word FINISHED."
    )


def _run_one(ctx: CaseContext, agent_type: str, reply: str) -> tuple[int, int, str]:
    sb = ctx.sandbox(probe_hooks=False)
    sb.settings["env"] = {**sb.settings.get("env", {}), **NO_QUOTA}
    sb.write_settings()
    (sb.root / "CLAUDE.md").write_text(_fake_claude_md(), encoding="utf-8")
    agents = sb.root / ".claude" / "agents"
    agents.mkdir(parents=True, exist_ok=True)
    shutil.copy2(AGENT_FILE, agents / AGENT_FILE.name)
    res = ctx.run_claude(sb, _agent_prompt(agent_type, reply), extra_args=BYPASS, timeout_s=300)
    ctx.check(not res.timed_out and res.rc == 0, f"{agent_type}：claude -p 失敗 rc={res.rc} timed_out={res.timed_out} err={res.stderr[-300:]}")
    files = _subagent_files(sb)
    ctx.check(len(files) == 1, f"{agent_type}：應恰有 1 支子代理逐字稿，實得 {len(files)}")
    meta = _meta_of(files[0])
    ctx.check(meta.get("agentType") == agent_type, f"子代理類型應為 {agent_type}，meta 記 {meta.get('agentType')!r}（沙盒未載入 `.claude/agents` 或派工字串被改）")
    total, cc = first_usage_total(files[0])
    ctx.check(total > 0, f"{agent_type}：子代理逐字稿找不到帶 usage 的 assistant 記錄")
    return total, cc, files[0].read_text(encoding="utf-8")


#: 證據時效（REQ-WP-125）用的受測產品檔：import／CLI 字串推不到才手寫。刻意不叫 `SOURCES`：那個名字會讓 `run-driver` 自動開列（含燒額度家族）。
FRESHNESS_SOURCES = (".claude/agents/autosdd-specialist.md",)


@case("RV-SA1", "subagent_lean", refs=("OI-20261210-001", "OI-20261210-003", "ADR-XPLAT-004 §2.23", "§16.6"))
def rv_sa1(ctx: CaseContext) -> None:
    spec_total, spec_cc, spec_text = _run_one(ctx, "autosdd-specialist", SPECIALIST_REPLY)
    ctx.check(SPECIALIST_REPLY in spec_text, f"專職代理未回固定字串 {SPECIALIST_REPLY}")
    base_total, base_cc, base_text = _run_one(ctx, "general-purpose", BASELINE_REPLY)
    ctx.check(BASELINE_REPLY in base_text, f"內建基線代理未回固定字串 {BASELINE_REPLY}")
    ctx.check(spec_total < CEILING_TOKENS, f"專職代理首呼叫總上下文 {spec_total} ≥ 天花板 {CEILING_TOKENS}（開場又變重了？）")
    gap = base_total - spec_total
    ctx.check(gap >= MIN_GAP_TOKENS, f"專職 {spec_total} 與內建基線 {base_total} 只差 {gap} < {MIN_GAP_TOKENS}：疑似專職代理仍載入了根 CLAUDE.md（`omitClaudeMd` 失效）")
    ctx.check(spec_cc < base_cc, f"專職首筆 cache_creation {spec_cc} 不小於內建基線 {base_cc}")
    ev(ctx, "specialist_first_call_total", f"{spec_total}（cache_creation={spec_cc}；天花板 {CEILING_TOKENS}）")
    ev(ctx, "builtin_first_call_total", f"{base_total}（cache_creation={base_cc}；沙盒含 {FAKE_CLAUDE_MD_BYTES} 位元組假 CLAUDE.md）")
    ev(ctx, "gap_tokens", f"{gap}（門檻 ≥ {MIN_GAP_TOKENS}）")
