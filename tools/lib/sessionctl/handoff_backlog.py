"""封存時把交接包〈未完成〉逐條登記進 OIR（第七類停；設計 §2.3）。

WHY：前棒佇列只用「見 75c537aa…〈未完成〉2、4、5」這種指標往下傳了兩棒，沒有任何機械面看得到它，
主控自認完成、積壓在、額度足卻閒置六小時。交接包散文沒有完成狀態，OIR 才是積壓的單一權威；本檔是
**餵入者**：對沒有 OI id 的條列項，確定性轉換為 OIR 項（Rule 5：分類只由明確標籤決定）。
預設 `work`（往「去做」的方向保守：沒標記的就沒人做才是本案成因）；行首 `〔人決:<理由>〕` ⇒ `human`
（理由為 OIR 封閉集，「需要開發」不在其中）。指標行不登記（留給 `handoff_check` 判缺）。

sessionctl 不 import openitems 套件：以子行程 `tools/openitems.py open`（同 `oi_kick` 先例）。
只在 `env is os.environ`（真行程）或注入 `runner` 時外呼：測試與沙盒不得碰真實 OIR。
登記後把 OI id 回寫到該行行尾，主控層其餘文字逐字保留。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import handoff_check

_REPO = Path(__file__).resolve().parents[3]
TIMEOUT_SECONDS = 30
TITLE_MAX = 120
_TAG = re.compile(r"^〔人決[:：]\s*([A-Za-z]+)〕\s*")
_OPENED = re.compile(r"(?m)^open (OI-\d{8}-\d{3,})\s*$")


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return proc.returncode, proc.stdout or ""


def _title(text: str) -> str:
    """題名上限 `TITLE_MAX`；超長時在句讀處截斷並註明全文在 source（硬截會斷在半句）。"""
    if len(text) <= TITLE_MAX:
        return text
    head = text[:TITLE_MAX]
    cut = max(head.rfind(ch) for ch in "。；;，,、：:")
    return (head[:cut] if cut >= TITLE_MAX // 3 else head).rstrip() + "…（全文見 source）"


def _argv(root: Path, sid: str, package: str, number: int, text: str) -> list[str]:
    tag = _TAG.match(text)
    title = _title(_TAG.sub("", text, count=1).strip() or text)
    argv = [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(root), "open",
            "--title", title, "--source", f"handoff:{package}#未完成-{number}",
            "--scope", "handoff", "--by", f"sid:{sid}"]
    if tag:
        return [*argv, "--kind", "human", "--human-reason", tag.group(1).lower(),
                "--why-not-auto", f"交接包〈未完成〉標記人決（{tag.group(1).lower()}）：{title}"]
    return [*argv, "--kind", "work"]


def register(main_raw: str, *, package: str, sid: str, repo: Path, env=None,
             runner=None) -> tuple[str, list[str]]:
    """回 `(新主控層全文, 訊息)`。對〈未完成〉沒有 OI id 的條列項逐一 `open`，成功就把 id 寫到行尾；
    失敗的項原樣保留（`handoff_check` 會判缺並指路）。不外呼的條件見模組檔頭。"""
    env = os.environ if env is None else env
    if runner is None and env is not os.environ:
        return main_raw, []
    todo = {n for n, t in handoff_check.undone_items(main_raw)
            if not handoff_check.has_oi_id(t) and not handoff_check.is_pointer(t)
            and not handoff_check.is_backlog_pointer(t)}
    if not todo:
        return main_raw, []
    lines, notes = main_raw.split("\n"), []
    # 與 `undone_items` 同一份切法（頂層條列、跳過程式碼區塊；「無」也占序號）
    for number, (at, text) in enumerate(handoff_check.undone_entries(main_raw), 1):
        if number not in todo:
            continue
        line = lines[at]
        try:
            rc, out = (runner or _run)(_argv(repo, sid, package, number, text))
        except Exception:  # noqa: BLE001 — 登記失敗不得炸掉封存；缺項由 handoff_check 判
            rc, out = 1, ""
        opened = _OPENED.search(out)
        if rc == 0 and opened:
            lines[at] = f"{line.rstrip()} （{opened.group(1)}）"
            notes.append(f"〈未完成〉第 {number} 條已登記 {opened.group(1)}")
        else:
            notes.append(f"〈未完成〉第 {number} 條登記失敗（rc={rc}）：保留原樣，請手動 open")
    return "\n".join(lines), notes
