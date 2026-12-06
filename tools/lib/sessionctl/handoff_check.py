"""交接包完整性檢查（AutoSwitch AS-3b／REQ-AS-12；ADR-XPLAT-004 §2.20.1 D5）。

WHY：`handoff.finalize` 只驗主控層前四節非空，驗不到「交代了什麼」。2026-12-05 暴露證據：手貼接續
3／14、新 session 開場讀舊資料中位 2.5。本檔補五條**內容**斷言（不只驗「存在」）：

① 〈提示對帳〉覆蓋 `.prompts.md` 每一則提示（`#N` ＋處置字樣：已答／進行中／已代決／待掌舵者；
  支援 `#2-#5` 區間寫法）。
② 機械層第 12 欄每支在飛／被切代理，在**主控層**被提及（id 前 8 碼，或描述首詞；判準與
  `agentbrief.recorded_in_main` 同一家，機械層本來就列全部代理，算進去恆為真）。
③ 第 14 欄有未推提交時，主控層交代推送狀態（推送／push／origin／上游 字樣）。
④ 第 17 欄有 K=1 待決卡號時，〈待掌舵者決定〉非空且逐一含該卡號。
⑤ 〈下一步確切指令〉含至少一行指令（反引號片段、程式碼區塊，或 python／git／& 開頭行）；
  且 scratchpad「可解析卻量不到」判缺陷（主控層寫明 `scratchpad 不可用` 者視為已確認）。

純函式：輸入封存後的整份交接包文字與提示則數，回缺項清單（空＝通過）。不讀檔、不寫檔、不外呼。
掛點＝`seal.seal`（重建機械層之後、寫任何檔之前）；`handoff.finalize` 維持純驗證、不呼叫本檔。
"""
from __future__ import annotations

import re

from . import agentbrief, handoff_pad

RECON_HEAD = "## 提示對帳"
NEXT_HEAD = "## 下一步確切指令"
DECIDE_HEAD = "## 待掌舵者決定"
DISPOSITIONS = ("已答", "進行中", "已代決", "待掌舵者")
PUSH_WORDS = ("推送", "已推", "未推", "push", "origin", "上游", "upstream")
_REF = re.compile(r"#(\d+)(?:\s*[-–～~]\s*#?(\d+))?")
_CMD_LINE = re.compile(
    r"(?m)^\s*(?:[-*]\s+|\d+[.)]\s+)?(?:python|py|git|&|\.\\|pwsh|powershell|uv|claude)\b")
_UNPUSHED = re.compile(r"未推提交：(\d+) 筆")
_AGENT_ROW = re.compile(r"(?m)^- ([A-Za-z0-9_-]{6,})｜([^｜\n]*)｜")


def _column(text: str, number: int, title: str) -> str:
    """機械層第 `number` 欄內文（`### N 標題` 至下一個 `### ` 或 `## `）；缺 ⇒ 空字串。"""
    hit = re.search(rf"(?ms)^### {number} {re.escape(title)}\n(.*?)(?=^### |^## |\Z)", text)
    return hit.group(1).strip() if hit else ""


def _main(text: str) -> str:
    at = text.find("\n## 主控層")
    return text[at + 1:] if at >= 0 else ""


def _section(main: str, heading: str) -> str | None:
    """主控層內 `heading` 節內文（至下一個 `## `）；缺節 ⇒ `None`。"""
    hit = re.search(rf"(?ms)^{re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", main)
    return None if hit is None else hit.group(1).strip()


def _numbers(section: str) -> tuple[set[int], dict[int, str]]:
    """對帳節涵蓋的提示序號；同時回「有 `#N` 卻沒有處置字樣」的序號（原因）。"""
    covered: set[int] = set()
    undisposed: dict[int, str] = {}
    for line in section.splitlines():
        refs = _REF.findall(line)
        if not refs:
            continue
        nums = set()
        for lo, hi in refs:
            first, last = int(lo), int(hi or lo)
            nums.update(range(first, min(last, first + 1000) + 1))
        if any(word in line for word in DISPOSITIONS):
            covered |= nums
        else:
            undisposed.update({n: line.strip()[:40] for n in nums})
    return covered, undisposed


def _check_recon(main: str, prompt_count: int) -> list[str]:
    if prompt_count <= 0:
        return []
    section = _section(main, RECON_HEAD)
    if section is None:
        return [f"缺〈提示對帳〉節（{RECON_HEAD}）：本 session 有 {prompt_count} 則真人提示，"
                "每則須有 `#N 處置`（已答／進行中／已代決／待掌舵者）"]
    covered, undisposed = _numbers(section)
    out = []
    missing = [n for n in range(1, prompt_count + 1) if n not in covered]
    for n in missing[:30]:
        why = f"（有列但缺處置字樣：{undisposed[n]}）" if n in undisposed else ""
        out.append(f"〈提示對帳〉缺 #{n}{why}（須寫 `#{n} 已答／進行中／已代決／待掌舵者 …`）")
    if len(missing) > 30:
        out.append(f"〈提示對帳〉另缺 {len(missing) - 30} 則（共缺 {len(missing)}）")
    return out


def _check_agents(text: str, main: str) -> list[str]:
    col = _column(text, 12, "在飛／被切代理")
    out = []
    for aid, desc in _AGENT_ROW.findall(col):
        row = {"id": aid, "description": desc}
        if not agentbrief.recorded_in_main(row, "## 主控層\n" + main):
            out.append(f"第 12 欄的代理 {aid[:8]}（{desc.strip()[:30] or '無描述'}）主控層未提及；"
                       "須交代處置（已交卷／重派／放棄＋WHY）")
    return out


def _check_push(text: str, main: str) -> list[str]:
    hit = _UNPUSHED.search(_column(text, 14, "未推提交與 CI"))
    if not hit or int(hit.group(1)) <= 0:
        return []
    low = main.lower()
    if any(w.lower() in low for w in PUSH_WORDS):
        return []
    return [f"第 14 欄有 {hit.group(1)} 筆未推提交，主控層未交代推送狀態"
            f"（須含 {'／'.join(PUSH_WORDS[:4])} 之一）"]


def _check_k1(text: str, main: str) -> list[str]:
    cards = re.findall(r"待決卡號：(\S+)", _column(text, 17, "K=1 待決"))
    if not cards:
        return []
    body = _section(main, DECIDE_HEAD)
    if not body:
        return [f"第 17 欄有 K=1 待決（{'、'.join(cards)}），但〈待掌舵者決定〉空白或缺節"]
    return [f"第 17 欄 K=1 待決卡 {c} 未出現在〈待掌舵者決定〉" for c in cards if c not in body
            and not c.startswith("（")]


def _check_next(text: str, main: str) -> list[str]:
    out = []
    body = _section(main, NEXT_HEAD) or ""
    if not (re.search(r"`[^`\n]+`", body) or "```" in body or _CMD_LINE.search(body)):
        out.append("〈下一步確切指令〉沒有任何指令（反引號、程式碼區塊，或 python／git 開頭行）")
    pad = _column(text, 10, "舊 scratchpad 檔案")
    if handoff_pad.UNREADABLE in pad and handoff_pad.ACKNOWLEDGED not in main:
        out.append("scratchpad 路徑可解析卻量不到（第 10 欄）：先找回，或在主控層寫明 "
                   f"`{handoff_pad.ACKNOWLEDGED}：<原因>` 後再封存")
    return out


def problems(text: str, prompt_count: int) -> list[str]:
    """完整性缺項清單（空＝通過）。`text`＝重建機械層後的整份交接包；`prompt_count`＝真人提示則數。"""
    main = _main(text)
    return [*_check_recon(main, prompt_count), *_check_agents(text, main),
            *_check_push(text, main), *_check_k1(text, main), *_check_next(text, main)]
