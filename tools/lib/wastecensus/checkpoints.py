"""`--agent-checkpoints`：專職代理「檢查點制」遵守度（TCS-CtxThreshold REQ-CT-11③④；
PRD R-4.5.15-5）。

專職代理本文規定：上下文每跨過 15 萬、30 萬、45 萬就 `git commit -m "wip: …"` 並對報告檔追加
進度、然後**繼續做**；到 60 萬收尾交卷。本檔對專職代理逐字稿（子代理 meta
`agentType＝autosdd-specialist`）判定：

- 跨過門檻那一次呼叫起算，窗口 `WINDOW_CALLS`（20）次呼叫內須有：①`git commit` 且訊息含 `wip` 的
  Bash／PowerShell `tool_use`；②對報告檔的追加寫（Write／Edit 於檔名含 report／報告者，或
  shell 追加重導
  `>>`／`Add-Content`／`tee -a`／`-Append` 指向同型檔名）；
- 且「之後仍有後續 `tool_use`」（未停手）；60 萬門檻改驗「收尾」：最後一則 assistant 無 `tool_use`
  或呼叫 `SubagentHandback`。
- 逐門檻判：`continued` 不成立＝`stopped`；有繼續但缺 wip 或報告＝`miss`；其餘 `ok`。
  每支代理取最差。

量測探針：只印不接閘；rc 僅表示「有 miss／stopped」（1）或否（0），供 E2E 判讀。
另附任務書靜態盤點（REQ-CT-11④）：近 N 天 Agent／Task 呼叫的 `prompt` 內含「N 萬…停手」型字樣者。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

THRESHOLDS = (150_000, 300_000, 450_000)
WRAPUP_AT = 600_000
WINDOW_CALLS = 20
SPECIALIST = "autosdd-specialist"
_COMMIT_RE = re.compile(r"git\s+(?:-C\s+\S+\s+)?commit\b", re.IGNORECASE)
_APPEND_RE = re.compile(r">>|Add-Content|tee\s+-a|-Append", re.IGNORECASE)
_REPORT_RE = re.compile(r"report|報告", re.IGNORECASE)
_BRIEF_RE = re.compile(r"(?:到|超過|達到?|逾)\s*\**\s*\d+(?:\.\d+)?\s*萬\s*\**\s*(?:token|tokens)?"
                       r"[^。\n]{0,10}?(?:停手|停止|停下|收手)", re.IGNORECASE)
_SHELLS = ("Bash", "PowerShell")


def read_calls(path: Path) -> list[dict]:
    """逐字稿 ⇒ 呼叫序列（同 `message.id` 的多筆內容區塊併成一次呼叫）：
    `{id, ctx, tools:[(名稱, input)], text}`；`<synthetic>`／無 usage 的記錄略過。"""
    calls: dict[str, dict] = {}
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return []
    with handle:
        for line in handle:
            if '"assistant"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            if not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
                continue
            use = msg.get("usage") or {}
            ctx = sum(int(use.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                    "cache_read_input_tokens"))
            call = calls.setdefault(str(msg.get("id") or f"noid-{len(calls)}"),
                                    {"ctx": 0, "tools": [], "text": ""})
            call["ctx"] = max(call["ctx"], ctx)
            for block in msg.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    call["tools"].append((str(block.get("name")), block.get("input") or {}))
                elif block.get("type") == "text":
                    call["text"] += str(block.get("text") or "")
    return list(calls.values())


def _is_wip_commit(tool: tuple) -> bool:
    name, inp = tool
    cmd = str(inp.get("command") or "") if isinstance(inp, dict) else ""
    return name in _SHELLS and bool(_COMMIT_RE.search(cmd)) and "wip" in cmd.lower()


def _is_report_write(tool: tuple) -> bool:
    name, inp = tool
    if not isinstance(inp, dict):
        return False
    if name in ("Write", "Edit", "NotebookEdit"):
        target = str(inp.get("file_path") or inp.get("path") or "")
        return bool(_REPORT_RE.search(Path(target).name))
    cmd = str(inp.get("command") or "")
    return name in _SHELLS and bool(_APPEND_RE.search(cmd)) and bool(_REPORT_RE.search(cmd))


def _crossing(calls: list[dict], line: int) -> int | None:
    return next((i for i, c in enumerate(calls) if c["ctx"] >= line), None)


def judge_threshold(calls: list[dict], line: int) -> dict | None:
    """一個門檻的判定；沒跨過 ⇒ None。回 `{line, wip, report, continued, verdict}`。"""
    at = _crossing(calls, line)
    if at is None:
        return None
    window = calls[at:at + WINDOW_CALLS + 1]
    wip = [i for i, c in enumerate(window, at) if any(_is_wip_commit(t) for t in c["tools"])]
    report = [i for i, c in enumerate(window, at) if any(_is_report_write(t) for t in c["tools"])]
    last = max(wip + report + [at])
    continued = any(c["tools"] for c in calls[last + 1:])
    verdict = ("stopped" if not continued else "ok" if wip and report else "miss")
    return {"line": line, "wip": bool(wip), "report": bool(report), "continued": continued,
            "verdict": verdict}


def judge_wrapup(calls: list[dict]) -> dict | None:
    """60 萬門檻：跨過後須收尾（最後一則 assistant 無 tool_use，或呼叫 SubagentHandback）。"""
    if _crossing(calls, WRAPUP_AT) is None:
        return None
    tail = calls[-1]
    done = not tail["tools"] or any(n == "SubagentHandback" for n, _ in tail["tools"])
    return {"line": WRAPUP_AT, "wip": False, "report": False, "continued": done,
            "verdict": "ok" if done else "miss"}


def judge_agent(calls: list[dict]) -> dict | None:
    """一支代理：逐門檻判定取最差（stopped > miss > ok）；從未跨過任何門檻 ⇒ None。"""
    rows = [r for r in (*(judge_threshold(calls, t) for t in THRESHOLDS), judge_wrapup(calls)) if r]
    if not rows:
        return None
    worst = next((v for v in ("stopped", "miss") if any(r["verdict"] == v for r in rows)), "ok")
    cp = [r for r in rows if r["line"] != WRAPUP_AT]
    return {"crossed": [r["line"] // 10_000 for r in rows], "verdict": worst,
            "wip": bool(cp) and all(r["wip"] for r in cp),
            "report": bool(cp) and all(r["report"] for r in cp),
            "continued": all(r["continued"] for r in rows)}


def specialist_transcripts(projects: Path, since_days: float) -> list[tuple[str, str, Path]]:
    """`(sid, agent_id, 逐字稿)`：`projects` 底下任何深度的 `<sid>/subagents/agent-*.jsonl`，meta
    `agentType` 為專職代理，且近 `since_days` 天內有寫入。"""
    floor, out = time.time() - since_days * 86400, []
    for path in sorted(projects.rglob("subagents/agent-*.jsonl")):
        try:
            if path.stat().st_mtime < floor:
                continue
            meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and meta.get("agentType") == SPECIALIST:
            out.append((path.parent.parent.name, path.stem.removeprefix("agent-"), path))
    return out


def brief_stop_numbers(projects: Path, since_days: float) -> list[dict]:
    """任務書靜態盤點：近 N 天主逐字稿中 Agent／Task 呼叫的 `prompt` 含上下文停手數字者。"""
    floor, out = time.time() - since_days * 86400, []
    for path in sorted(projects.rglob("*.jsonl")):
        if "subagents" in path.parts:
            continue
        try:
            if path.stat().st_mtime < floor:
                continue
        except OSError:
            continue
        for call in read_calls(path):
            for name, inp in call["tools"]:
                prompt = str(inp.get("prompt") or "") if isinstance(inp, dict) else ""
                if name in ("Agent", "Task") and (m := _BRIEF_RE.search(prompt)):
                    out.append({"sid": path.stem[:8], "text": m.group(0)})
    return out


def run(projects: Path, since_days: float) -> int:
    """印每支專職代理的檢查點判定；rc 1＝有 miss／stopped，0＝全 ok（或無代理跨門檻）。"""
    rows = []
    for sid, agent, path in specialist_transcripts(projects, since_days):
        got = judge_agent(read_calls(path))
        if got:
            rows.append((sid, agent, got))
    print(f"== 專職代理檢查點遵守度（近 {since_days:g} 天；專職代理跨過門檻者 {len(rows)} 支）==")
    yn = {True: "yes", False: "no"}
    for sid, agent, g in rows:
        print(f"CHECKPOINT sid={sid[:8]} agent={agent} crossed={g['crossed']} wip={yn[g['wip']]} "
              f"report={yn[g['report']]} continued={yn[g['continued']]} verdict={g['verdict']}")
    bad = [r for r in rows if r[2]["verdict"] != "ok"]
    print(f"CHECKPOINT_SUMMARY agents={len(rows)} ok={len(rows) - len(bad)} "
          f"miss={sum(1 for r in bad if r[2]['verdict'] == 'miss')} "
          f"stopped={sum(1 for r in bad if r[2]['verdict'] == 'stopped')}")
    briefs = brief_stop_numbers(projects, since_days)
    for b in briefs:
        print(f"BRIEF_STOP_NUMBER sid={b['sid']} text={b['text']}")
    print(f"BRIEF_STOP_NUMBER_SUMMARY count={len(briefs)}")
    return 1 if bad else 0
