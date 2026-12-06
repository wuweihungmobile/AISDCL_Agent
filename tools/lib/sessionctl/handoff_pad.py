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
import os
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


def walk_files(top: Path) -> tuple[list[Path], list[Path]]:
    """`top` 底下的檔案與壞項（排序）。逐目錄容錯：讀不動的子目錄（懸空 junction／symlink、
    權限）記為壞項後略過，不讓單一壞項拖垮整欄。WHY：2026-12-07 sid 66c8a0a7 真機——代理留下
    指向已刪 worktree 的 junction，`Path.rglob` 對它 scandir 拋 FileNotFoundError，整欄「量不到」、
    finalize 被擋。`top` 本身讀不動仍拋 OSError（那是「可解析卻讀不到」，交給呼叫端判）。"""
    files: list[Path] = []
    bad: list[Path] = []
    top = Path(top)
    stack = [top]
    while stack:
        cur = stack.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError:
            if cur == top:
                raise
            bad.append(cur)
            continue
        for entry in entries:
            path = Path(entry.path)
            if entry.is_dir():
                stack.append(path)
            elif entry.is_file():
                files.append(path)
            else:  # 懸空連結：既非檔也非目錄
                bad.append(path)
    return sorted(files), sorted(bad)


def pad_bad_entries(sid: str, temp_root: Path | None, transcript: Path | None = None) -> list[Path]:
    """第 10 欄附列的壞項（讀不動的子目錄、懸空連結）；量不到時回空。"""
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    declared = env_scratchpad(transcript_for(sid, transcript))
    tops = ([declared] if declared is not None and declared.is_dir()
            else sorted(root.glob(f"claude/*/{sid}/scratchpad")))
    bad: list[Path] = []
    for top in tops:
        try:
            bad.extend(walk_files(top)[1])
        except OSError:
            continue
    return bad


def pad_files(sid: str, temp_root: Path | None, transcript: Path | None = None
              ) -> tuple[list[Path] | None, str]:
    """該 sid 的 scratchpad 檔案（排序）；`(None, 原因)`＝找不到／讀不動。順序：逐字稿宣告的
    路徑 ＞ 舊佈局 glob。路徑已宣告卻讀不到時，原因以 `UNREADABLE` 起頭。子目錄壞項不算讀不動
    （`walk_files` 逐項略過，另由 `pad_bad_entries` 列出）。"""
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    declared = env_scratchpad(transcript_for(sid, transcript))
    try:
        if declared is not None and declared.is_dir():
            return walk_files(declared)[0], ""
        pads = sorted(root.glob(f"claude/*/{sid}/scratchpad"))
        files = sorted(p for pad in pads for p in walk_files(pad)[0])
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
    lines = [f"- {'★ ' if any(m in p.name for m in STAR_MARKS) else ''}{p}" for p in files[:60]]
    lines += [f"- ⚠ 壞項已略過（懸空連結或讀不動）：{p}"
              for p in pad_bad_entries(sid, temp_root, transcript)]
    return "\n".join(lines) or "（scratchpad 內沒有檔案）"
