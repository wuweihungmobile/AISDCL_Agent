"""RV-QW15 的桌面通知 sink（不登記案例）。

只攔真 `quota_escalation.notify` 的 `subprocess.run`：env 閘、平台分支與 argv 組裝都走產品本體，
所以它們壞掉（永遠敲不出來）案例會紅。
"""
from __future__ import annotations

import json
import sys

#: 附加到沙盒工具副本 `tools/lib/quota_escalation.py` 尾端（該檔已 import json／subprocess／Path）。
SINK_PATCH = """

_rv_real_notify = notify


def notify(title: str, body: str) -> int:  # realverify 沙盒：只重導桌面通知的外部行程呼叫
    real = subprocess.run

    def sink(argv, **kw):
        out = Path(__file__).resolve().parents[2] / "traces" / "notify_sink.jsonl"
        row = {"program": str(argv[0]), "has_title": title in " ".join(map(str, argv))}
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + chr(10))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    subprocess.run = sink
    try:
        return _rv_real_notify(title, body)
    finally:
        subprocess.run = real
"""
_PROGRAM = {"win32": "powershell.exe", "darwin": "osascript"}


def argv_problems(sink_lines: list[str], tag: str) -> list[str]:
    """sink 每列須以本平台的通知程式起、argv 帶標題。"""
    program = _PROGRAM.get(sys.platform, "notify-send")
    return [f"({tag}) 通知 argv 期望以 {program} 起、且帶標題：{got}"
            for got in (json.loads(x) for x in sink_lines)
            if got.get("program") != program or not got.get("has_title")]
