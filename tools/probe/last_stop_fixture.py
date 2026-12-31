"""產生停工功能真機案例（RV-LASTSTOP1～3）的凍結樣本；這台機器還留著事故逐字稿時才能重做。

用法：`python tools/probe/last_stop_fixture.py <事故逐字稿.jsonl>`，寫到
`tools/tests/fixtures/last_stop/incident_tail.jsonl`。

本 repo 公開：只留停工功能（`sessionctl/last_stop.py`）真的讀的欄位；對話、工具輸入、工具輸出
一律換成固定占位字。唯一原樣保留的文字是 harness 自己印的撞額度牆那一行（判斷依據）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

LINES = 1603  # 事故逐字稿：撞週額度牆與關窗之後、無人視窗續跑之前
TAIL = 60     # 只取尾端這麼多筆互動記錄（停工判準看的是最後的狀態）
SYNTHETIC = "<synthetic>"
PLACEHOLDER = "（占位文字）"
TOP_KEYS = ("type", "timestamp", "entrypoint", "isApiErrorMessage", "apiError")
LIMIT_KEYS = ("status", "rateLimitType", "resetsAt")
USAGE_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
OUT = (Path(__file__).resolve().parents[1]
       / "tests" / "fixtures" / "last_stop" / "incident_tail.jsonl")


def reduce_record(rec: dict) -> dict:
    """一筆逐字稿記錄 → 只含白名單欄位的記錄。"""
    message = rec.get("message") or {}
    wall = message.get("model") == SYNTHETIC
    content = message.get("content")
    if isinstance(content, list):
        blocks = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                blocks.append({"type": "text",
                               "text": block.get("text", "") if wall else PLACEHOLDER})
            elif block.get("type") == "tool_use":
                name = "Read" if block.get("name") in ("Read", "Grep", "Glob") else "Edit"
                blocks.append({"type": "tool_use", "id": "toolu_fixture", "name": name,
                               "input": {}})
        content = blocks
    else:
        content = PLACEHOLDER
    slim = {"role": message.get("role") or rec.get("type"), "content": content}
    if wall:
        slim["model"] = SYNTHETIC
    usage = message.get("usage")
    if isinstance(usage, dict):
        slim["usage"] = {k: int(usage.get(k) or 0) for k in USAGE_KEYS}
    out = {k: rec[k] for k in TOP_KEYS if k in rec}
    limits = rec.get("quotaLimits")
    if isinstance(limits, dict):
        out["quotaLimits"] = {k: limits[k] for k in LIMIT_KEYS if k in limits}
    out["message"] = slim
    return out


def build(source: Path) -> list[dict]:
    rows = []
    with source.open(encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            if number > LINES:
                break
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if (isinstance(rec, dict) and rec.get("type") in ("user", "assistant")
                    and not rec.get("isSidechain") and "timestamp" in rec
                    and not str(rec.get("entrypoint") or "").startswith("sdk")):
                rows.append(rec)
    return [reduce_record(rec) for rec in rows[-TAIL:]]


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    rows = build(Path(argv[0]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                   encoding="utf-8", newline="\n")
    print(f"寫出 {len(rows)} 筆、{OUT.stat().st_size} bytes → {OUT}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import _stdio_utf8  # noqa: F401, PLC0415

    raise SystemExit(main(sys.argv[1:]))
