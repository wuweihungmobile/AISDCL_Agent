"""交接包的 scratchpad 解析（AutoSwitch AS-3c／REQ-AS-11；ADR-XPLAT-004 §2.20.1 D5 的 N13）。

WHY：機械層第 10／13 欄原本只用 `claude/*/<sid>/scratchpad` 目錄 glob。新版 harness 的 scratchpad
是 `…\\Temp\\claude\\s\\<數字>\\scratchpad`（路徑不含 sid），glob 量不到（2026-12-05 sid 9d9d3c66
真機：「找不到」，同函式對舊佈局 e58a7f3a 回 191 檔）。權威來源是逐字稿的
`attachment.type=="environment"`
（`snapshot.scratchpadDirectory`）：harness 自己宣告的路徑，新舊佈局同一個讀法；舊 glob 保留作退路。

「可解析卻量不到」（路徑已知、目錄不在或讀不動）與「根本解析不到」是兩件事：前者是交接缺陷
（`handoff_check` 判缺，除非主控層明寫 `scratchpad 不可用`），後者只是量不到。
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

#: 第 10 欄在「路徑已解析、目錄卻讀不到」時的標記字樣（`handoff_check` 以它判缺陷）。
UNREADABLE = "可解析卻讀不到"
#: 主控層明寫此字樣＝已確認該 scratchpad 確實不可用（被清掉等），完整性檢查放行。
ACKNOWLEDGED = "scratchpad 不可用"
#: scratchpad 檔名含這些字樣者標 ★（第 10 欄與第 13 欄共用辨識）。
STAR_MARKS = ("BRIEF", "RESTART_POINT", "HB_", "_report")
_TEXT_FORM = re.compile(r"Scratchpad directory:\s*([^\r\n\"]+)")


def env_scratchpad(transcript: Path | None) -> Path | None:
    """逐字稿 `environment` 附件宣告的 scratchpad（取**最後一筆**：續跑／壓縮後會再宣告）；
    結構化鍵 `snapshot.scratchpadDirectory` 優先，退而認文字形態 `Scratchpad directory:`。"""
    if transcript is None:
        return None
    found: str | None = None
    try:
        with Path(transcript).open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if "scratchpadDirectory" not in line and "Scratchpad directory:" not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                att = rec.get("attachment") if isinstance(rec, dict) else None
                if not isinstance(att, dict) or att.get("type") != "environment":
                    continue
                snap = att.get("snapshot")
                raw = snap.get("scratchpadDirectory") if isinstance(snap, dict) else None
                if not raw:  # 文字形態：任一字串欄位含 `Scratchpad directory: <路徑>`
                    hits = (_TEXT_FORM.search(v) for v in att.values() if isinstance(v, str))
                    raw = next((h.group(1).strip() for h in hits if h), None)
                if isinstance(raw, str) and raw.strip():
                    found = raw.strip()
    except OSError:
        return None
    return Path(found) if found else None


def transcript_for(sid: str, transcript: Path | None) -> Path | None:
    """`sid` 的逐字稿：就是 `transcript`，或與它同專案目錄的 `<sid>.jsonl`（前幾棒用）。"""
    if transcript is None:
        return None
    base = Path(transcript)
    if base.stem == sid:
        return base
    sibling = base.parent / f"{sid}.jsonl"
    return sibling if sibling.is_file() else None


def pad_files(sid: str, temp_root: Path | None, transcript: Path | None = None
              ) -> tuple[list[Path] | None, str]:
    """該 sid 的 scratchpad 檔案（排序）；`(None, 原因)`＝找不到／讀不動。順序：逐字稿宣告的
    路徑 ＞ 舊佈局 glob。路徑已宣告卻讀不到時，原因以 `UNREADABLE` 起頭。"""
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    declared = env_scratchpad(transcript_for(sid, transcript))
    try:
        if declared is not None and declared.is_dir():
            return sorted(p for p in declared.rglob("*") if p.is_file()), ""
        pads = sorted(root.glob(f"claude/*/{sid}/scratchpad"))
        files = sorted(p for pad in pads for p in pad.rglob("*") if p.is_file())
    except OSError as exc:
        why = f"scratchpad 讀不動（{type(exc).__name__}）"
        return None, (f"{UNREADABLE}：{declared} {why}" if declared else why)
    if pads:
        return files, ""
    if declared is not None:
        return None, f"{UNREADABLE}：逐字稿宣告 {declared}，但該目錄不存在或不是目錄"
    return None, f"找不到 {root}/claude/*/{sid}/scratchpad（逐字稿也無 environment 附件的 scratchpadDirectory）"  # noqa: E501


def star_files(sid: str, temp_root: Path | None, transcript: Path | None = None
               ) -> tuple[list[Path] | None, str]:
    """該 sid scratchpad 內的 ★檔（`STAR_MARKS`），最近修改者在前（第 13 欄用）。"""
    files, why = pad_files(sid, temp_root, transcript)
    if files is None:
        return None, why

    def _mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    return sorted((p for p in files if any(m in p.name for m in STAR_MARKS)),
                  key=_mtime, reverse=True), ""


def pad_text(sid: str, temp_root: Path | None, transcript: Path | None = None) -> str:
    """第 10 欄全文。"""
    files, why = pad_files(sid, temp_root, transcript)
    if files is None:
        return f"量不到：{why}"
    return "\n".join(f"- {'★ ' if any(m in p.name for m in STAR_MARKS) else ''}{p}"
                     for p in files[:60]) or "（scratchpad 內沒有檔案）"
