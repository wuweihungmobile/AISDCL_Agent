"""`--agent-checkpoints`：專職代理「檢查點制」遵守度（TCS-CtxThreshold REQ-CT-11③④；
PRD R-4.5.15-5）。

量的是「被停掉時成果留不留得住」，提交時機以可驗收段落為準、不綁上下文數字
（主控 2026-12-24 裁決：舊判準只認檔名含 report 與字面 wip，實測 69 支誤判居多）。對專職代理
逐字稿（子代理 meta `agentType＝autosdd-specialist`）判定：

- 改碼代理（有非報告、非暫存目錄的 Write／Edit，或有任何 `git commit`，含 `-F`）：最後一次
  改碼之後要有提交，且有寫過報告／進度檔（路徑任一段含 report／報告／progress／進度）。
- 唯讀代理：只看報告。沒改碼又沒跨 15 萬的小查詢不受檢。
- 跨過 15／30／45 萬當下就不再呼叫任何工具（交卷不算）且上兩條沒做到＝`stopped`（上下文大小
  不是停手理由）；做不到上兩條但有繼續做＝`miss`；其餘 `ok`。
- 60 萬：跨過後須收尾（最後一則 assistant 無 `tool_use`，或呼叫 `SubagentHandback`）。
- 看不到的：經 shell（sed／腳本）改檔不認；這類改動靠提交本身認出改碼。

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
SPECIALIST = "autosdd-specialist"
_COMMIT_RE = re.compile(r"git\s+(?:-C\s+\S+\s+)?commit\b", re.IGNORECASE)
_APPEND_RE = re.compile(r">>|Add-Content|tee\s+-a|-Append", re.IGNORECASE)
_REPORT_RE = re.compile(r"report|報告|progress|進度", re.IGNORECASE)
_SCRATCH_RE = re.compile(r"[\\/](?:work|scratchpad|briefs)[\\/]", re.IGNORECASE)
_WRITERS = ("Write", "Edit", "NotebookEdit")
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


def _is_commit(tool: tuple) -> bool:
    name, inp = tool
    cmd = str(inp.get("command") or "") if isinstance(inp, dict) else ""
    return name in _SHELLS and bool(_COMMIT_RE.search(cmd))


def _target(inp: dict) -> str:
    return str(inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or "")


def _is_report_write(tool: tuple) -> bool:
    name, inp = tool
    if not isinstance(inp, dict):
        return False
    if name in _WRITERS:
        return bool(_REPORT_RE.search(_target(inp)))
    cmd = str(inp.get("command") or "")
    return name in _SHELLS and bool(_APPEND_RE.search(cmd)) and bool(_REPORT_RE.search(cmd))


def _is_code_edit(tool: tuple) -> bool:
    name, inp = tool
    if name not in _WRITERS or not isinstance(inp, dict):
        return False
    target = _target(inp)
    return not (_REPORT_RE.search(target) or _SCRATCH_RE.search(target))


def _crossing(calls: list[dict], line: int) -> int | None:
    return next((i for i, c in enumerate(calls) if c["ctx"] >= line), None)


def judge_delivery(calls: list[dict]) -> dict:
    """整支代理的成果留存：回 `{role, wip, report}`（`wip`＝有提交且其後沒有未提交的改碼）。"""
    tools = [t for c in calls for t in c["tools"]]
    commits = [i for i, t in enumerate(tools) if _is_commit(t)]
    edits = [i for i, t in enumerate(tools) if _is_code_edit(t)]
    return {"role": "writer" if commits or edits else "reader",
            "wip": bool(commits) and (not edits or commits[-1] > edits[-1]),
            "report": any(_is_report_write(t) for t in tools)}


def _quit_at_line(calls: list[dict], line: int) -> bool:
    """跨過 `line` 那次呼叫之後再也沒有工具呼叫（`SubagentHandback` 是交卷，不算繼續做）。"""
    after = calls[_crossing(calls, line) + 1:]
    return not any(n != "SubagentHandback" for c in after for n, _ in c["tools"])


def judge_wrapup(calls: list[dict]) -> bool | None:
    """60 萬門檻：跨過後是否已收尾；沒跨過 ⇒ None。"""
    if _crossing(calls, WRAPUP_AT) is None:
        return None
    tail = calls[-1]
    return not tail["tools"] or any(n == "SubagentHandback" for n, _ in tail["tools"])


def judge_agent(calls: list[dict]) -> dict | None:
    """一支代理（stopped > miss > ok）；唯讀且沒跨任何門檻 ⇒ None。"""
    crossed = [t for t in THRESHOLDS if _crossing(calls, t) is not None]
    got = judge_delivery(calls)
    if not crossed and got["role"] == "reader":
        return None
    met = got["report"] and (got["wip"] or got["role"] == "reader")
    quit_early = [t for t in crossed if _quit_at_line(calls, t)]
    wrapped = judge_wrapup(calls)
    if not met and quit_early:
        verdict = "stopped"
    else:
        verdict = "ok" if met and wrapped is not False else "miss"
    lines = crossed + ([WRAPUP_AT] if wrapped is not None else [])
    return {"crossed": [t // 10_000 for t in lines], "verdict": verdict,
            "continued": not (quit_early and not met) and wrapped is not False, **got}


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
    print(f"== 專職代理檢查點遵守度（近 {since_days:g} 天；專職代理受檢者 {len(rows)} 支）==")
    yn = {True: "yes", False: "no"}
    for sid, agent, g in rows:
        print(f"CHECKPOINT sid={sid[:8]} agent={agent} crossed={g['crossed']} wip={yn[g['wip']]} "
              f"report={yn[g['report']]} continued={yn[g['continued']]} verdict={g['verdict']} "
              f"role={g['role']}")
    bad = [r for r in rows if r[2]["verdict"] != "ok"]
    print(f"CHECKPOINT_SUMMARY agents={len(rows)} ok={len(rows) - len(bad)} "
          f"miss={sum(1 for r in bad if r[2]['verdict'] == 'miss')} "
          f"stopped={sum(1 for r in bad if r[2]['verdict'] == 'stopped')}")
    briefs = brief_stop_numbers(projects, since_days)
    for b in briefs:
        print(f"BRIEF_STOP_NUMBER sid={b['sid']} text={b['text']}")
    print(f"BRIEF_STOP_NUMBER_SUMMARY count={len(briefs)}")
    return 1 if bad else 0
