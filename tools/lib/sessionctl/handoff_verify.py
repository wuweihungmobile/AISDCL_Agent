"""交接包開場重驗（AutoSwitch AS-4／REQ-AS-13；ADR-XPLAT-004 §2.20.1 D6）。

WHY：新 session 接手時，包內的機械層是**封存當時**的事實，之後 HEAD、工作樹、排程、額度、在飛代理、
OI 都可能變了，而新 session 開場沒有任何機制提醒它「先重驗」（2026-12-05 暴露證據：M-S2 手貼接續
21.4%、舊資料中位 2.5）。本檔把「封存當時」與「現在」兩份機械層用**同一個產生器**各出一份、
逐欄比對，給 ≤5 行差異（零 token、唯讀、不寫任何狀態）：

  ① HEAD（含領先／落後）② 工作樹行數與排程 NextRunTime 增減 ③ 額度判決與在飛代理
  ④ 未結 OI ⑤ 封存後經過時間

三個出口：SessionStart 公告每份未接手包附差異（`diff_note`）；`handoff --verify <包>`（`cli`）；
`handoff --ack` 先驗、摘要寫進 `.ack` 第二行起（`ack_note`）。HEAD 已變動而主控層沒提到新舊 HEAD
任一個時印警示（不擋）。取不到的項寫「量不到：<原因>」，任何例外不外洩（回空字串）。
🔴 `.ack` 第一行 `acked <時刻> sid=<sid>` 是 `seal.acker_sid`／`promptchain` 的解析面，
差異行不得含 `sid=`。
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

from . import handoff_build, handoff_check

MAX_LINES = 5
UNKNOWN = "量不到"
_HEAD = re.compile(r"(?m)^- HEAD：(\S+)")
_SYNC = re.compile(r"落後 (\d+)／領先 (\d+)")
_ROWS = re.compile(r"共 (\d+) 行")
_VERDICT = re.compile(r"QUOTA_VERDICT=(\w+)")
_SCHED = re.compile(r"(?m)^- (AutoSDD_[^：\n]+|AutoClaude[^：\n]*)：(.*)$")
_AGENT = re.compile(r"(?m)^- ([A-Za-z0-9_-]{6,})｜[^｜\n]*｜[^｜\n]*｜([a-z]+)")
_OI = re.compile(r"(?m)^未結 OI：(.*)$")


def _facts(text: str) -> dict:
    """從機械層文字抽出可比對的事實；抽不到的欄位為 `None`。"""
    def col(number: int, title: str) -> str:
        return handoff_check._column(text, number, title)  # noqa: SLF001

    tree, gitcol = col(3, "工作樹狀態"), col(2, "Git 分支與 HEAD")
    head, sync, rows = _HEAD.search(gitcol), _SYNC.search(gitcol), _ROWS.search(tree)
    verdict, oi = _VERDICT.search(col(9, "額度各軸")), _OI.search(col(12, "在飛／被切代理"))
    clean = "（乾淨）" in tree
    return {"head": head.group(1) if head else None,
            "sync": sync.groups() if sync else None,
            "tree": 0 if clean else (int(rows.group(1)) if rows else None),
            "sched": dict(_SCHED.findall(col(8, "排程與 NextRunTime"))),
            "verdict": verdict.group(1) if verdict else None,
            "agents": dict(_AGENT.findall(col(12, "在飛／被切代理"))),
            "oi": oi.group(1).strip() if oi else None}


def _names(keys, cut: int = 0, limit: int = 3) -> str:
    return "、".join(k[:cut] if cut else k for k in sorted(keys)[:limit])


def _sched_line(old: dict, new: dict) -> str:
    add, gone = set(new) - set(old), set(old) - set(new)
    moved = [k for k in set(old) & set(new) if old[k] != new[k]]
    if not (add or gone or moved):
        return f"排程 {len(new)} 項無增減、NextRunTime 無變"
    parts = ([f"新增 {_names(add)}"] if add else []) + ([f"消失 {_names(gone)}"] if gone else [])
    parts += [f"{len(moved)} 項 NextRunTime 改變"] if moved else []
    return "排程已變：" + "；".join(parts)


def _pair(old, new, fmt=str) -> str:
    show = lambda v: UNKNOWN if v is None else fmt(v)  # noqa: E731
    return f"{show(old)}→{show(new)}"


def _lines(old: dict, new: dict, elapsed: str) -> list[str]:
    head = "HEAD 無變動" if old["head"] == new["head"] else (
        "HEAD 已變動 " + _pair(old["head"], new["head"], lambda h: h[:8]))
    if old["sync"] != new["sync"]:
        head += "；落後／領先 " + _pair(old["sync"], new["sync"], "／".join)
    tree = ("工作樹行數無變動" if old["tree"] == new["tree"]
            else f"工作樹 {_pair(old['tree'], new['tree'])} 行")
    quota = ("額度判決無變動" if old["verdict"] == new["verdict"]
             else "額度判決 " + _pair(old["verdict"], new["verdict"]))
    gone, born = set(old["agents"]) - set(new["agents"]), set(new["agents"]) - set(old["agents"])
    agents = "在飛代理無增減" if not (gone or born) else (
        f"代理已變：新增 {len(born)}（{_names(born, 8)}）／"
        f"消失 {len(gone)}（{_names(gone, 8)}）")
    oi = ("未結 OI 無變動" if old["oi"] == new["oi"]
          else f"未結 OI 已變動（現：{(new['oi'] or UNKNOWN)[:80]}）")
    sched = _sched_line(old["sched"], new["sched"])
    return [head, f"{tree}；{sched}", f"{quota}；{agents}", oi, elapsed]


def _elapsed(path: Path, now: datetime) -> str:
    try:
        at = datetime.fromisoformat(path.with_suffix(".sealed").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return "封存時刻量不到（無 .sealed 或戳壞）；機械層是產包當時的事實"
    mins = max(0, int((now - at).total_seconds() // 60))
    return f"封存於 {at.astimezone():%m-%d %H:%M}，已過 {mins} 分鐘（機械層是那時的事實）"


def _transcript_path(text: str) -> Path | None:
    hit = re.search(r"### 11 逐字稿路徑\n(.+)", text)
    cand = Path(hit.group(1).strip()) if hit else None
    return cand if cand is not None and cand.is_file() else None


def check(path, *, repo: Path | None = None, now: datetime | None = None,
          **seams) -> tuple[list[str], list[str]]:
    """包 `path` 封存時事實 vs 現況：回 `(差異行 ≤MAX_LINES, 警示行)`。警示＝HEAD 已變動而主控層沒
    提到新舊 HEAD 任一個（不擋）。`seams`＝`build_mechanical` 的測試縫（`runner`／`roster_mod`／
    `quota_fn`／`oi_fn`／`temp_root`／`env`／`platform_name`）；現況只產生一次（git、排程查詢不重複付）。"""
    from . import handoff  # noqa: PLC0415 — lazy：handoff 反向 import 本檔

    path, now = Path(path), handoff._aware(now)  # noqa: SLF001
    repo = handoff.repo_of(path, repo)
    text = path.read_text(encoding="utf-8", errors="replace")
    fresh = handoff_build.build_mechanical(
        handoff._sid_of(path), _transcript_path(text), repo=repo, now=now, **seams)  # noqa: SLF001
    old, new = _facts(text), _facts(fresh)
    warns = []
    main = text[text.find("\n## 主控層"):] if "\n## 主控層" in text else ""
    if old["head"] and new["head"] and old["head"] != new["head"] \
            and old["head"][:8] not in main and new["head"][:8] not in main:
        warns.append(f"🔴 警示：HEAD 自封存後已變動（{old['head'][:8]}→{new['head'][:8]}），"
                     f"主控層未提及；先 `git log {old['head'][:8]}..HEAD --oneline` 查清楚再動手。")
    return _lines(old, new, _elapsed(path, now))[:MAX_LINES], warns


def diff_note(path, **seams) -> str:
    """SessionStart 公告用：縮排的差異區塊（開頭換行）；任何例外 ⇒ 空字串（公告不得因它壞掉）。"""
    try:
        rows, warns = check(path, **seams)
    except Exception:  # noqa: BLE001
        return ""
    return "\n  開場差異（零 token）：\n" + "\n".join(f"    - {ln}" for ln in [*rows, *warns])


def ack_note(path, **seams) -> str:
    """`--ack` 寫進 `.ack` 第二行起的摘要（結尾帶換行；無則空）。不含 `sid=`。"""
    try:
        rows, warns = check(path, **seams)
    except Exception:  # noqa: BLE001
        return ""
    return "".join(f"{ln}\n" for ln in [*rows, *warns])


def cli(path) -> int:
    """`handoff --verify <包>`：印差異與警示；包讀不到 rc 1，其餘 rc 0（驗證只出聲、不擋）。"""
    try:
        rows, warns = check(path)
    except OSError as exc:
        print(f"❌ 讀不到交接包 {path}（{type(exc).__name__}）", file=sys.stderr)
        return 1
    print("── 交接前提重驗（封存當時 vs 現在；零 token、唯讀）──\n"
          + "\n".join(f"- {ln}" for ln in [*rows, *warns]))
    return 0
