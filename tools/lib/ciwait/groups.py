"""缺陷群 Issue、偶發群與人工判定（TCS-Autopilot §9.13；APD §21.12 四）。

WHY 獨立一檔：處置（`actuate`）管「重跑誰」，本檔管「成因群在 GitHub 上長什麼樣」。界線：
- 缺陷群以內文第一行的隱藏標記認人；Issue 清單讀不到或可能截斷 ⇒ 不建立任何東西。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta

from . import board
from .evidence import REPO, SIGNAL_DAYS
from .ghio import Runner, gh_read, gh_write, parse_ts
from .model import TERMINAL, Item, ReadError, State

ISSUE_LABEL, VERDICT_PREFIX = "ci-defect", "verdict:"
#: 多個判定標籤並存時取最保守者。
VERDICTS = ("open", "bypassed", "rooted")
ISSUE_LIMIT = 1000
#: 一趟至多新開幾張（GitHub 次級速率限制）；其餘下一趟續開。
MAX_NEW_ISSUES = 20
#: 群標記只認**內文第一行**：後面的內文含外來 log。
_MARK = re.compile(r"\A\s*<!-- ci-group:([0-9a-f]{16}) -->[ \t\r]*(?=\n|\Z)")


# ── 缺陷群 Issue ─────────────────────────────────────────────────────────────

def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _issues(run: Runner) -> dict[str, dict]:
    """標記摘要 → Issue（同摘要取編號最小者）。"""
    rows = gh_read(["gh", "issue", "list", "--label", ISSUE_LABEL, "--state", "all", "--limit",
                    str(ISSUE_LIMIT), "--json", "number,title,state,body,labels,closedAt"], run)
    if not isinstance(rows, list):
        raise ReadError("gh issue list 回應不是陣列")
    if len(rows) >= ISSUE_LIMIT:
        raise ReadError("缺陷群 Issue 達清單上限，可能截斷")
    found: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: r["number"]):
        if hit := _MARK.match(str(row.get("body"))):
            found.setdefault(hit.group(1), row)
    return found


def _verdict(issue: dict) -> str:
    names = {str(label.get("name")) for label in issue.get("labels") or []}
    return next((v for v in VERDICTS if VERDICT_PREFIX + v in names), "")


def _create(key: str, lines: list[str], run: Runner) -> int:
    """開一張缺陷群 Issue；失敗回 0（下一趟重試；先查清單所以不會重複）。"""
    for name, color in ((ISSUE_LABEL, "b60205"), *((VERDICT_PREFIX + v, "ededed")
                                                   for v in VERDICTS)):
        gh_write(["gh", "label", "create", name, "--color", color, "--force"], run)
    body = "\n".join([f"<!-- ci-group:{_digest(key)} -->",
                      f"成因群：{board.safe_text(key, 2000)}", "", *lines])
    title = f"CI 缺陷群：{board.safe_text(key, 180)}"
    why, out = gh_write(["gh", "issue", "create", "--title", title, "--label", ISSUE_LABEL,
                         "--body", body[:60_000]], run)
    hit = not why and re.search(r"/issues/(\d+)", out)
    return int(hit.group(1)) if hit else 0


def _describe(members: list[Item]) -> list[str]:
    ev = next((m for m in members if m.run.event in board.TRUSTED_EVENTS), members[0]).evidence
    safe = board.safe_text
    tail = "\n".join(safe(ln, 300, flat=False) for ln in ev.log_tail.splitlines()[-20:])
    note = "log 已過期（log-expired）" if ev.log_expired else (
        "抽取失敗：log 讀得到但抽不到測試名" if ev.extract_failed else "")
    return [f"類別：{ev.category}　{note}",
            f"失敗 job：{safe('、'.join(ev.failed_jobs), 300)}",
            f"失敗測試：{safe('、'.join(ev.failed_tests[:30]), 3000) or '（無）'}", "",
            "成員 run：", *(f"- {m.run.id}（{m.run.sha[:12]}）{safe(m.run.url, 300)}"
                          for m in members[:30]),
            "", "log 尾段：", "```", tail, "```"]


_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")


def _compare(base: str, head: str, run: Runner) -> str:
    body = gh_read(["gh", "api", f"{REPO}/compare/{base}...{head}?per_page=1"], run)
    if not isinstance(body, dict) or not body.get("status"):
        raise ReadError("compare 回應缺 status")
    return str(body["status"])


def _fix_problem(proof: str, members: list[Item], run: Runner) -> str:
    """`rooted` 的證明：指得出 main 上的修復提交，且不是紅提交本來就含有的。回拒絕原因或空字串。"""
    hit = _SHA.search(proof)
    if not hit:
        return "rooted 須指出 main 上的修復提交（--proof 含提交 SHA）"
    body = gh_read(["gh", "api", f"{REPO}/commits/{hit.group(0)}"], run)
    sha = str(body.get("sha") or "") if isinstance(body, dict) else ""
    if not sha:
        raise ReadError("提交查詢缺 sha")
    if _compare("main", sha, run) not in ("behind", "identical"):
        return f"not-on-main：{sha[:12]} 不在 main 上"
    for red_sha in sorted({m.run.sha for m in members}):
        if _compare(sha, red_sha, run) in ("ahead", "identical"):
            return f"紅提交 {red_sha[:12]} 本來就含有 {sha[:12]}，它修不了這個紅"
    return ""


def set_verdict(issue: int, verdict: str, proof: str, *, members: list[Item],
                run: Runner) -> tuple[int, str]:
    """歷史缺陷群的人工判定：掛 `verdict:` 標籤並留證明。`members`＝看板上該群未終態成員。
    rc 0 已寫｜1 拒絕（沒寫）｜3 讀寫失敗。"""
    def out(rc: int, word: str) -> tuple[int, str]:
        return rc, f"CI_VERDICT={word} issue={issue} verdict={board.safe_text(verdict, 20)}"

    if verdict not in VERDICTS or not proof.strip():
        return out(1, "refused reason=判定限 rooted／bypassed／open 且 --proof 不得空白")
    try:
        rc, raw, _err = run(["gh", "issue", "view", str(issue), "--json", "state,labels"])
        if rc != 0:
            return out(3, "failed reason=Issue 讀不到")
        names = {str(x.get("name")) for x in json.loads(raw)["labels"]}
        if ISSUE_LABEL not in names:
            return out(1, f"refused reason=不是缺陷群 Issue（缺 {ISSUE_LABEL} 標籤）")
        if verdict == "rooted" and (why := _fix_problem(proof, members, run)):
            return out(1, f"refused reason={why}")
    except (ReadError, OSError, subprocess.SubprocessError, ValueError, KeyError,
            TypeError, AttributeError) as exc:
        return out(3, f"failed reason={' '.join(str(exc).split())[:160]}")
    for name in VERDICTS:
        label = VERDICT_PREFIX + name
        gh_write(["gh", "label", "create", label, "--color", "ededed", "--force"], run)
    others = ",".join(VERDICT_PREFIX + v for v in VERDICTS if v != verdict)
    edit = ["gh", "issue", "edit", str(issue), "--add-label", VERDICT_PREFIX + verdict,
            "--remove-label", others]
    note = f"判定 {verdict}。證明：{board.safe_text(proof, 1000)}"
    if gh_write(edit, run)[0] or gh_write(["gh", "issue", "comment", str(issue), "--body", note],
                                          run)[0]:
        return out(3, "failed reason=寫入被拒")
    if verdict == "rooted" and not members:  # 沒有非綠成員（偶發群）：看板不會替它關
        gh_write(["gh", "issue", "close", str(issue)], run)
    return out(0, "ok")


def sync_groups(items: list[Item], *, run: Runner, dry_run: bool) -> dict[str, tuple[int, str]]:
    """一群一張 Issue：缺者建立、人手關掉而成員未終態者重開；成員全終態時，有修復證明或判定
    `rooted` 者關閉，含 `never_landed` 成員者留言說明後關閉（偶發群除外）。回
    `{群鍵: (編號, 判定)}`。"""
    issues = _issues(run)
    groups: dict[str, list[Item]] = {}
    for item in items:
        if item.evidence.group:
            groups.setdefault(item.evidence.group, []).append(item)
    out: dict[str, tuple[int, str]] = {}
    opened = 0
    for key, members in sorted(groups.items()):
        issue = issues.get(_digest(key))
        if issue is None:
            if (dry_run or opened >= MAX_NEW_ISSUES
                    or not any(m.action == "open_group" for m in members)):
                continue
            number = _create(key, _describe(members), run)
            if number:
                opened += 1
                out[key] = (number, "")
            continue
        verdict = _verdict(issue)
        out[key] = (issue["number"], verdict)
        if dry_run:
            continue
        closed = str(issue.get("state")).upper() == "CLOSED"
        live = [m for m in members if m.state not in TERMINAL]
        # 成員還沒讀到 rooted 就仍非終態是正常的一趟時差；讀到了仍非終態才算人手關早了
        if closed and live and (verdict != "rooted"
                                or any(m.evidence.verdict == "rooted" for m in live)):
            gh_write(["gh", "issue", "reopen", str(issue["number"])], run)
        elif not closed and not live and (
                verdict == "rooted"
                or any(m.state is State.FIXED and m.evidence.fix for m in members)):
            gh_write(["gh", "issue", "close", str(issue["number"])], run)
        elif (not closed and not live and not is_flaky_body(issue.get("body"))
                and any(m.evidence.never_landed for m in members)):
            gh_write(["gh", "issue", "close", str(issue["number"]),
                      "--comment", _UNLANDED_NOTE], run)
    return out


_UNLANDED_NOTE = ("本群已無未終態成員：紅提交從未進 main，且分支／PR 已收掉（never_landed）。"
                  "自動關閉；這不是「已修復」，沒有刪除任何 run。")


def sync_signals(signals: list[dict], *, run: Runner, dry_run: bool, now: datetime,
                 quiet: list[int] | None = None) -> dict[str, tuple[int, str]]:
    """偶發信號同鍵 14 天內來自兩支不同 run ⇒ 立缺陷群（REQ-AP-CI-51）。關閉後又再犯即重開。
    就地在信號列記 `issue`／`open`：看板、派修與積壓由此看得到這種沒有非綠成員的群。
    `quiet` 收窗內一次都沒再犯、Issue 仍開著的偶發群編號（看板淡出時留一行）。"""
    cutoff = now - timedelta(days=SIGNAL_DAYS)
    hits: dict[str, dict[int, datetime]] = {}
    for row in signals:
        at = parse_ts(row.get("at"))
        if row.get("key") and at and at > cutoff:
            hits.setdefault(row["key"], {})[row["run"]] = at
    repeated = {key: seen for key, seen in hits.items() if len(seen) >= 2}
    issues = _issues(run)
    if quiet is not None:
        recent = {_digest(key) for key in hits}
        quiet += [i["number"] for mark, i in issues.items()
                  if mark not in recent and is_flaky_body(i.get("body"))
                  and str(i.get("state")).upper() == "OPEN" and _verdict(i) != "rooted"]
    out: dict[str, tuple[int, str]] = {}
    for key, seen in sorted(repeated.items()):
        issue = issues.get(_digest(key))
        if issue is None:
            if not dry_run and len(out) < MAX_NEW_ISSUES:
                number = _create(key, [f"{FLAKY_LINE}兩次以上。", "",
                                       *(f"- run {rid}" for rid in sorted(seen))], run)
                if number:
                    out[key] = (number, "")
                    _annotate(signals, key, number, True)
            continue
        verdict = _verdict(issue)
        out[key] = (issue["number"], verdict)
        closed_at = parse_ts(issue.get("closedAt"))
        again = bool(closed_at) and max(seen.values()) > closed_at
        if not dry_run and again:
            gh_write(["gh", "issue", "reopen", str(issue["number"])], run)
        is_open = str(issue.get("state")).upper() != "CLOSED" or again
        _annotate(signals, key, issue["number"], is_open and verdict != "rooted")
    return out


#: 偶發群 Issue 內文的類別行開頭（沒有非綠成員 ≠ 已解）。
FLAKY_LINE = "偶發：重跑轉綠"


def is_flaky_body(body: object) -> bool:
    """只看內文開頭幾行：log 尾段裡的同樣字樣不算。"""
    return any(ln.startswith(FLAKY_LINE) for ln in str(body).split("\n")[1:5])


def _annotate(signals: list[dict], key: str, number: int, is_open: bool) -> None:
    for row in signals:
        if row.get("key") == key:
            row["issue"], row["open"] = number, is_open
