"""追蹤 Issue 的記憶與留言（REQ-AP-CI-30／33；APD §21.15）。

WHY：紅滑出 14 天稽核窗後清單會變空；只看清單就關 Issue ＝宣稱修好了沒人證明過的紅。所以內文
隱藏標記記下列過的每支 run（關閉前逐支要綠證據）與已通知過的 run（新無主紅只留言一次）。
重跑轉綠的偶發以 Issue 留言登記（本機沒開著時仍有跡可循）。外來字串一律經 `safe`。
"""

from __future__ import annotations

import json
import re

from . import flaky
from .ghio import Runner, gh_json, run_key

BODY_MAX = 60_000
_TRACKED = re.compile(r"<!-- ci-red-guard:runs=(\[.*?\]) -->")
_TOLD = re.compile(r"<!-- ci-red-guard:told=([\d,]*) -->")
_FLAKY = re.compile(r"<!-- ci-red-guard:flaky=(\d+) -->")


def safe(text: object, limit: int = 200) -> str:
    """寫進 Issue 的外來字串（workflow 名、測試名、URL）：去反引號與註解符號、拆 @提及、截長。"""
    out = " ".join(str(text).split())
    for token in ("`", "<!--", "-->"):
        out = out.replace(token, "")
    return out.replace("@", "\u200b@")[:limit]


def markers(refs: list[list], told: set[int]) -> list[str]:
    blob = json.dumps(refs, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace(">", "\\u003e").replace("@", "\\u0040")
    return [f"<!-- ci-red-guard:runs={blob} -->",
            f"<!-- ci-red-guard:told={','.join(map(str, sorted(told)))} -->"]


def tracked(body: str) -> list[list] | None:
    """內文列過的 run；沒有可讀的標記 ⇒ None（不可當成「什麼都沒列」）。"""
    hit = _TRACKED.search(body)
    try:
        return json.loads(hit.group(1)) if hit else None
    except ValueError:
        return None


def told(body: str) -> set[int]:
    hit = _TOLD.search(body)
    return {int(x) for x in hit.group(1).split(",") if x} if hit else set()


def clip(body: str) -> str:
    if len(body) <= BODY_MAX:
        return body
    note = f"\n\n…（內文超過 {BODY_MAX:,} 字元，已截斷；完整清單見守護 run 的 job summary）"
    return body[:BODY_MAX - len(note)] + note


def list_issues(label: str, title: str, run: Runner) -> list[dict] | None:
    """本工具的追蹤 Issue（舊到新）；讀不到回 None。"""
    found = gh_json(["gh", "issue", "list", "--label", label, "--state", "all", "--limit", "50",
                     "--json", "number,title,state,body,comments"], run)
    if not isinstance(found, list):
        return None
    return sorted((i for i in found if i.get("title") == title), key=lambda i: i["number"])


def new_flaky(runs: list[dict], issues: list[dict], run: Runner) -> list[tuple[int, str]]:
    """尚未登記過的「重跑轉綠」：[(run id, 留言內文)]。判準＝`flaky.judge`。"""
    seen = {int(m) for i in issues for c in i.get("comments") or []
            for m in _FLAKY.findall(str(c.get("body")))}
    out: list[tuple[int, str]] = []
    for r in flaky.candidates(runs, seen):
        got = flaky.judge(r, run)
        if got is None or got[0] != "flaky":
            continue
        rid = run_key(r)[0]
        names = "、".join(safe(n) for n in got[2][:5]) or "（未抽到失敗測試名）"
        out.append((rid, f"<!-- ci-red-guard:flaky={rid} -->\n偶發登記："
                         f"{safe(r.get('workflowName'))} run {rid} attempt {got[1]} 紅、重跑轉綠"
                         f"（SHA {safe(r.get('headSha'), 12)}）；失敗測試：{names}。待追因。"))
    return out
