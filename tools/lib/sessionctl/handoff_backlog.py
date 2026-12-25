"""封存時把交接包〈未完成〉逐條登記進 OIR（第七類停；設計 §2.3）。

WHY：前棒佇列只用「見 75c537aa…〈未完成〉2、4、5」這種指標往下傳了兩棒，沒有任何機械面看得到它，
主控自認完成、積壓在、額度足卻閒置六小時。交接包散文沒有完成狀態，OIR 才是積壓的單一權威；本檔是
**餵入者**：對沒有 OI id 的條列項，確定性轉換為 OIR 項（Rule 5：分類只由明確標籤決定）。
預設 `work`（往「去做」的方向保守：沒標記的就沒人做才是本案成因）；行首 `〔人決:<理由>〕` ⇒ `human`
（理由為 OIR 封閉集，「需要開發」不在其中）。指標行不登記（留給 `handoff_check` 判缺）。

sessionctl 不 import openitems 套件：以子行程 `tools/openitems.py open`（同 `openitems_kick`
先例）。只在 `env is os.environ`（真行程）或注入 `runner` 時外呼：測試與沙盒不得碰真實 OIR。
登記後把 OI id 回寫到該行行尾，主控層其餘文字逐字保留。
重貼主控層把行尾 id 洗掉時，先沿用同一交接包、同一條號的未結項，不再開一筆（OI-20261225-027）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

from . import handoff_check

_REPO = Path(__file__).resolve().parents[3]
TIMEOUT_SECONDS = 30
TITLE_MAX = 120
_TAG = re.compile(r"^〔人決[:：]\s*([A-Za-z]+)〕\s*")
_CUT_NOTE = "…（全文見 source）"
#: 沿用舊號的題名相似度下限。WHY：項目做完刪掉後條號會前移，只認條號會把新工作掛到別件的號上、
#: 積壓就漏了（重複開項尚可人工收，漏登記收不回）。量測（2026-12-25 正式帳本）：同件改寫 ≥0.44。
SIMILAR_MIN = 0.4
_ANY_ID = re.compile(r"OI-\d{8}-\d{3,}")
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
    return (head[:cut] if cut >= TITLE_MAX // 3 else head).rstrip() + _CUT_NOTE


def _item_title(text: str) -> str:
    return _title(_TAG.sub("", text, count=1).strip() or text)


def _cli(root: Path, *verb: str) -> list[str]:
    return [sys.executable, str(_REPO / "tools" / "openitems.py"), "--root", str(root), *verb]


def _open_of_package(root: Path, package: str, run) -> list[dict]:
    """這份交接包登記過、尚未結案的 OIR 項（`openitems list --json`）；讀不到回空（照舊開新項）。"""
    try:
        _rc, out = run(_cli(root, "list", "--json"))
        rows, _end = json.JSONDecoder().raw_decode(out.lstrip())  # 後面還有一行 OPENITEMS_LIST
        return sorted((r for r in rows if r.get("state") not in ("closed", "retired")
                       and str(r.get("source", "")).startswith(f"handoff:{package}#未完成-")),
                      key=lambda r: r.get("opened_seq", 0))
    except Exception:  # noqa: BLE001 — 查不到舊號不得炸掉封存
        return []


def _reusable(rows: list[dict], number: int, title: str, taken: set[str]) -> str | None:
    """同一條號、題名相近、且主控層別處沒掛著的未結項 id。"""
    for row in rows:
        old = str(row.get("title", "")).removesuffix(_CUT_NOTE)
        if (str(row.get("source", "")).endswith(f"#未完成-{number}") and row.get("id") not in taken
                and SequenceMatcher(None, old, title.removesuffix(_CUT_NOTE),
                                    autojunk=False).ratio() >= SIMILAR_MIN):
            return str(row["id"])
    return None


def _argv(root: Path, sid: str, package: str, number: int, text: str) -> list[str]:
    tag = _TAG.match(text)
    title = _item_title(text)
    argv = _cli(root, "open", "--title", title, "--source", f"handoff:{package}#未完成-{number}",
                "--scope", "handoff", "--by", f"sid:{sid}")
    if tag:
        return [*argv, "--kind", "human", "--human-reason", tag.group(1).lower(),
                "--why-not-auto", f"交接包〈未完成〉標記人決（{tag.group(1).lower()}）：{title}"]
    return [*argv, "--kind", "work"]


def _sandbox_writing_outside(env, repo: Path) -> bool:
    """沙盒 session（交接包／痕跡居所在沙盒家）卻指向沙盒外的帳本（OI-20261210-012）。

    只看 `env is os.environ` 擋不住：realverify 起的是真 `claude -p`，它的 hook 本來就是真行程，
    而交接包記的 repo 可能是正式樹。帳本本身在沙盒內（E2E 自備根）則照常登記。
    """
    import sandbox_scope  # noqa: PLC0415 — lazy：只有真要登記時才需要沙盒判準

    homes = (env.get(key) for key in ("AUTOSDD_HANDOFF_DIR", "AUTOSDD_TRACE_DIR"))
    return (any(sandbox_scope.sandbox_home(value) for value in homes if value)
            and sandbox_scope.sandbox_home(repo) is None)


def register(main_raw: str, *, package: str, sid: str, repo: Path, env=None,
             runner=None, lister=None) -> tuple[str, list[str]]:
    """回 `(新主控層全文, 訊息)`。對〈未完成〉沒有 OI id 的條列項逐一 `open`，成功就把 id 寫到行尾；
    失敗的項原樣保留（`handoff_check` 會判缺並指路）。不外呼的條件見模組檔頭。
    `lister`＝查舊號的外呼（預設真子行程；注入 `runner` 而未給 `lister` 時不查）。"""
    env = os.environ if env is None else env
    if runner is None and env is not os.environ:
        return main_raw, []
    if _sandbox_writing_outside(env, repo):
        return main_raw, ["沙盒 session：〈未完成〉不登記沙盒外的 OIR 帳本"]
    todo = {n for n, t in handoff_check.undone_items(main_raw)
            if not handoff_check.has_oi_id(t) and not handoff_check.is_pointer(t)
            and not handoff_check.is_backlog_pointer(t)}
    if not todo:
        return main_raw, []
    lines, notes = main_raw.split("\n"), []
    lister = lister or (_run if runner is None else None)
    known = _open_of_package(repo, package, lister) if lister else []
    taken = set(_ANY_ID.findall(main_raw))
    # 與 `undone_items` 同一份切法（頂層條列、跳過程式碼區塊；「無」也占序號）
    for number, (at, text) in enumerate(handoff_check.undone_entries(main_raw), 1):
        if number not in todo:
            continue
        line = lines[at]
        if old := _reusable(known, number, _item_title(text), taken):
            lines[at] = f"{line.rstrip()} （{old}）"
            taken.add(old)
            notes.append(f"〈未完成〉第 {number} 條沿用 {old}（同包同條號的未結項，不重開）")
            continue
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
