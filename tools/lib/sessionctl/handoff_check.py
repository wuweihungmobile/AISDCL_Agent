"""交接包完整性檢查（AutoSwitch AS-3b／REQ-AS-12；ADR-XPLAT-004 §2.20.1 D5）。

WHY：`handoff.finalize` 只驗主控層前四節非空，驗不到「交代了什麼」。2026-12-05 暴露證據：手貼接續
3／14、新 session 開場讀舊資料中位 2.5。本檔補六條**內容**斷言（不只驗「存在」）：

① 〈提示對帳〉覆蓋 `.prompts.md` 每一則提示（`#N` ＋處置字樣：已答／進行中／已代決／待掌舵者；
  支援 `#2-#5` 區間寫法）。
② 機械層第 12 欄每支在飛／被切代理，在**主控層**被提及（id 前 8 碼，或描述首詞；判準與
  `agentbrief.recorded_in_main` 同一家，機械層本來就列全部代理，算進去恆為真）。
③ 第 14 欄有未推提交時，主控層交代推送狀態（推送／push／origin／上游 字樣）。
④ 第 17 欄有 K=1 待決卡號時，〈待掌舵者決定〉非空且逐一含該卡號。
⑤ 〈下一步確切指令〉含至少一行指令（反引號片段、程式碼區塊，或 python／git／& 開頭行）；
  且 scratchpad「可解析卻量不到」判缺陷（主控層寫明 `scratchpad 不可用` 者視為已確認）。
⑥ 〈未完成〉每個條列項行內帶 OI id（已登記 OIR）；「見某交接包〈未完成〉」這類指標一律判缺
  （第七類停：前棒佇列以指標傳了兩棒，沒人做）。`seal.seal` 在判之前先由 `handoff_backlog`
  自動登記（預設 `work`；行首 `〔人決:<理由>〕` ⇒ `human`），所以這條只擋「登記失敗／指標」。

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
UNDONE_HEAD = "## 未完成"
#: 只認頂層條列（行首無縮排）：縮排的子步驟、程式碼區塊內的 `- …`、散文行都不是獨立工作項。
_ITEM = re.compile(r"^(?:\d+[.)]|[-*])[ \t]+(\S.*)$")
_FENCE = re.compile(r"^[ \t]*(?:```|~~~)")
#: 「無」「無。」「無（…）」「none」「N/A」：明示沒有項目，不登記。
_NONE_ITEM = re.compile(r"(?i)(?:無|none|n/?a)(?:[（(][^）)]*[）)])?[。.]?")
_OI_ID = re.compile(r"OI-\d{8}-\d{3,}")
_POINTER = re.compile(r"[0-9a-f]{8}[\w-]*_\d{8}T\d{6}Z")
_BACKLOG_CMD = re.compile(
    r"`?(?:python\s+)?(?:tools[/\\])?openitems\.py\s+(?:backlog|list)(?:\s+--\S+)*`?"
    r"|`?OPENITEMS_BACKLOG`?")
_PUNCT = re.compile(r"[\s。.，,、:：;；()（）\-]")
_BACKLOG_RESIDUE_MAX = 12
_AGENT_ROW =re.compile(r"(?m)^- ([A-Za-z0-9_-]{6,})｜([^｜\n]*)｜")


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


def undone_entries(main: str) -> list[tuple[int, str]]:
    """〈未完成〉節的頂層條列項 `(main.split("\\n") 的行索引, 項目全文)`；序號＝清單順序＋1（「無」
    也占序號）。跳過程式碼區塊。自動登記（行回寫）與 `undone_items` 共用這一份切法，編號不會漂。"""
    lines = main.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith(UNDONE_HEAD)), None)
    if start is None:
        return []
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    out, fenced = [], False
    for at in range(start + 1, end):
        if _FENCE.match(lines[at]):
            fenced = not fenced
            continue
        hit = None if fenced else _ITEM.match(lines[at])
        if hit:
            out.append((at, hit.group(1).strip()))
    return out


def undone_items(main: str) -> list[tuple[int, str]]:
    """〈未完成〉節的頂層條列項（序號從 1 起、項目全文）；「無」類不算項目。自動登記與第 ⑥ 條共用"""
    return [(n, t) for n, (_, t) in enumerate(undone_entries(main), 1)
            if not _NONE_ITEM.fullmatch(t)]


def has_oi_id(text: str) -> bool:
    return bool(_OI_ID.search(text))


def is_pointer(line: str) -> bool:
    """「見某交接包〈未完成〉…」式指標（含交接包檔名、不含 OI id）。"""
    return bool(_POINTER.search(line)) and not _OI_ID.search(line)


def is_backlog_pointer(line: str) -> bool:
    """「其他積壓：`python tools/openitems.py backlog`」式指路句：條列項的可執行內容只指向 OIR
    清單查詢、無 OI id、其餘字面不超過 `_BACKLOG_RESIDUE_MAX` 字（含其他動詞／路徑者是真工作項）。
    WHY：它不是工作項而是查詢指令，登記進 OIR 會長出誤立案（OI-20261209-007／-009 兩次重犯）。"""
    hit = _ITEM.match(line.strip())
    text = hit.group(1) if hit else line
    if _OI_ID.search(text) or len(_BACKLOG_CMD.findall(text)) != 1:
        return False
    residue = _PUNCT.sub("", _BACKLOG_CMD.sub("", text))
    return len(residue) <= _BACKLOG_RESIDUE_MAX and not re.search(r"[`/\\]", residue)


def _check_backlog(main: str) -> list[str]:
    """⑥ 〈未完成〉每條須已在 OIR 登記（行內帶 OI id）；前棒佇列不得以指標傳遞（第七類停）；
    積壓查詢指令不屬〈未完成〉（寫在〈下一步確切指令〉）。"""
    out = [f"〈未完成〉第 {n} 條沒有 OIR 編號（須 `python tools/openitems.py open --kind work …` "
           f"登記後把 OI id 寫在行內；真需人決標 `〔人決:<eyes|permission|irreversible|cost|"
           f"external>〕`）：{t[:40]}" for n, t in undone_items(main)
           if not _OI_ID.search(t) and not is_backlog_pointer(t)]
    for line in (_section(main, UNDONE_HEAD) or "").splitlines():
        if is_backlog_pointer(line):
            out.append("〈未完成〉只列工作項：積壓查詢指令（" + line.strip()[:40] + "）請移到"
                       "〈下一步確切指令〉，不要寫在〈未完成〉")
        elif is_pointer(line):
            out.append("〈未完成〉含前棒佇列指標（" + line.strip()[:40] + "）：指標不得跨棒傳遞，"
                       "須逐項登記 OIR 並寫出 OI id")
    return out


def problems(text: str, prompt_count: int) -> list[str]:
    """完整性缺項清單（空＝通過）。`text`＝重建機械層後的整份交接包；`prompt_count`＝真人提示則數。"""
    main = _main(text)
    return [*_check_recon(main, prompt_count), *_check_agents(text, main),
            *_check_push(text, main), *_check_k1(text, main), *_check_next(text, main),
            *_check_backlog(main)]
