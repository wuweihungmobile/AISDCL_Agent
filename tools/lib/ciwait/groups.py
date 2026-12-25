"""缺陷群 Issue、偶發群與人工判定（TCS-Autopilot §9.13；APD §21.12 四）。

WHY 獨立一檔：處置（`actuate`）管「重跑誰」，本檔管「成因群在 GitHub 上長什麼樣」。界線：
- 缺陷群以內文第一行的隱藏標記認人；Issue 清單讀不到或可能截斷 ⇒ 不建立任何東西。
- `rooted` 以看板分支上程式寫的紀錄為準（`verdicts`），Issue 的標籤與內文第二行只是顯示；只蓋「判定
  前建立且不含該提交」的紅，之後的新紅一律是復發：撤掉判定、重開 Issue。守衛接手前舊程式只寫在 Issue
  上的判定，用它記下的修復提交重驗一次，過了才寫進看板，不過就撤掉。
- 開／重開／關 Issue 被拒不得無聲：記進 `problems`（下一趟補做）。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from . import board, verdicts
from .evidence import SIGNAL_DAYS
from .ghio import Runner, gh_read, gh_write, parse_ts
from .model import ONLY_ROOTED, TERMINAL, Item, ReadError, State
from .quota import Meter, throttled
from .rooted import compare as _compare
from .rooted import fix_problem, rooted_record

ISSUE_LABEL, VERDICT_PREFIX = "ci-defect", "verdict:"
#: 多個判定標籤並存時取最保守者。
VERDICTS = ("open", "bypassed", "rooted")
ISSUE_LIMIT = 1000
#: 一趟至多新開幾張（GitHub 次級速率限制）；其餘下一趟續開。
MAX_NEW_ISSUES = 20
#: 判定說明至少幾個字（標點不算）；「。」不是說明。
MIN_PROOF_CHARS = 4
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


def _write(argv: list[str], what: str, run: Runner, problems: list[str] | None) -> bool:
    """Issue 寫入：被拒記進 `problems`；額度擋下的不算失敗（下一趟補做）。回是否成功。"""
    why, _out = gh_write(argv, run)
    if why and problems is not None and not throttled(why):
        problems.append(f"{what}失敗：{why[:80]}")
    return not why


def _labels(run: Runner) -> None:
    """缺陷群用的標籤每趟至多建一次。"""
    if getattr(run, "labelled", False):
        return
    for name, color in ((ISSUE_LABEL, "b60205"), *((VERDICT_PREFIX + v, "ededed")
                                                   for v in VERDICTS)):
        gh_write(["gh", "label", "create", name, "--color", color, "--force"], run)
    if hasattr(run, "labelled"):
        run.labelled = True


def _create(key: str, lines: list[str], run: Runner,
            problems: list[str] | None = None) -> int:
    """開一張缺陷群 Issue；失敗回 0（下一趟重試；先查清單所以不會重複）。"""
    _labels(run)
    body = "\n".join([f"<!-- ci-group:{_digest(key)} -->",
                      f"成因群：{board.safe_text(key, 2000)}", "", *lines])
    title = f"CI 缺陷群：{board.safe_text(key, 180)}"
    why, out = gh_write(["gh", "issue", "create", "--title", title, "--label", ISSUE_LABEL,
                         "--body", body[:60_000]], run)
    hit = not why and re.search(r"/issues/(\d+)", out)
    if not hit and problems is not None and not throttled(why):
        problems.append(f"開缺陷群失敗：{(why or out)[:80]}")
    return int(hit.group(1)) if hit else 0


#: 出口說明已寫進內文或留言的記號（外來文字一律刪 `<>`，偽造不出來）。
_EXIT_MARK = "<!-- ci-rooted-only -->"


def _note_exit(issue: dict, run: Runner, problems: list[str] | None) -> None:
    """群變成一再復發時對既有 Issue 補一則出口留言；內文記號使它只留一次。"""
    number, body = issue["number"], str(issue.get("body") or "")
    if _EXIT_MARK not in body and _write(
            ["gh", "issue", "comment", str(number), "--body", board.rooted_only_text(number)],
            f"#{number} 留言", run, problems):
        issue["body"] = f"{body[:59_000]}\n{_EXIT_MARK}"
        _set_body(number, issue["body"], run, problems)


def _describe(members: list[Item]) -> list[str]:
    ev = next((m for m in members if m.run.event in board.TRUSTED_EVENTS), members[0]).evidence
    safe = board.safe_text
    tail = "\n".join(safe(ln, 300, flat=False) for ln in ev.log_tail.splitlines()[-20:])
    note = "log 已過期（log-expired）" if ev.log_expired else (
        "抽取失敗：log 讀得到但抽不到測試名" if ev.extract_failed else "")
    only = board.rooted_only_note(members)
    chronic = any(ONLY_ROOTED in m.reason for m in members)
    return [*([only, *([_EXIT_MARK] if chronic else []), ""] if only else []),
            f"類別：{ev.category}　{note}",
            f"失敗 job：{safe('、'.join(ev.failed_jobs), 300)}",
            f"失敗測試：{safe('、'.join(ev.failed_tests[:30]), 3000) or '（無）'}", "",
            "成員 run：", *(f"- {m.run.id}（{m.run.sha[:12]}）{safe(m.run.url, 300)}"
                          for m in members[:30]),
            "", "log 尾段：", "```", tail, "```"]


def _record_body(body: object, record: str) -> str:
    """把第二行的判定紀錄換成 `record`（空字串＝撤掉）。"""
    lines = str(body).replace("\r\n", "\n").split("\n")
    if len(lines) > 1 and lines[1].startswith("<!-- ci-rooted:"):
        del lines[1]
    if record:
        lines.insert(1, record)
    return "\n".join(lines)[:60_000]


def _set_body(number: int, body: str, run: Runner, problems: list[str] | None) -> bool:
    with board._file(body) as path:  # noqa: SLF001  -- 同套件的暫存載具
        return _write(["gh", "issue", "edit", str(number), "--body-file", path],
                      f"#{number} 內文更新", run, problems)


def _revoke(issue: dict, why: str, run: Runner, problems: list[str] | None) -> None:
    """撤掉 `rooted` 的顯示：標籤、內文紀錄、留言（看板上的紀錄由呼叫端撤）。"""
    number = issue["number"]
    _write(["gh", "issue", "edit", str(number), "--remove-label", VERDICT_PREFIX + "rooted"],
           f"#{number} 撤判定", run, problems)
    # 出口記號一併拿掉：下一次變成一再復發要再說一次
    issue["body"] = _record_body(issue.get("body"), "").replace(f"\n{_EXIT_MARK}", "")
    _set_body(number, issue["body"], run, problems)
    _write(["gh", "issue", "comment", str(number), "--body",
            f"根治判定撤銷：{why}。照新紅處理。"], f"#{number} 留言", run, problems)


def _against(item: Item, fix: str, at: datetime, run: Runner) -> tuple[bool, bool]:
    """`(可封存, 復發)`：判定後建立、或含修復提交＝復發；查不到＝兩者皆否（留著等）。"""
    if item.run.created_at >= at:
        return False, True
    try:
        status = _compare(fix, item.run.sha, run)
    except ReadError:
        return False, False
    if status in ("ahead", "identical"):
        return False, True
    return status in ("behind", "diverged"), False


def _apply_rooted(items: list[Item], live: list[int], record: verdicts.Verdict,
                  run: Runner) -> bool:
    """把 `rooted` 紀錄套到未終態成員（就地更新證據）；回「有復發」。"""
    fix, at, proof = record.fix, record.at, record.proof
    stamp = at.isoformat()
    marks: dict[int, tuple[bool, bool]] = {}
    for n in live:
        ev = items[n].evidence
        marks[n] = ((True, False) if ev.covered and ev.verdict_at == stamp
                    else _against(items[n], fix, at, run))
    again = any(recurred for _covered, recurred in marks.values())
    for n, (covered, recurred) in marks.items():
        ev = replace(items[n].evidence, verdict_fix=fix, verdict_at=stamp,
                     verdict_proof=proof,
                     covered=covered and not again,
                     recurred=recurred or (items[n].evidence.recurred and not covered))
        items[n] = replace(items[n], evidence=ev,
                           backlog=items[n].backlog and not recurred)
    return again


def _adopt(issue: dict, members: list[Item], rows: list[dict], online: datetime | None,
           run: Runner) -> tuple[verdicts.Verdict | None, str]:
    """守衛接手前，舊程式只寫在 Issue 上的判定：重驗一次。回 `(寫進看板的判定, 該撤掉的原因)`；兩者
    皆空＝沒有這種判定，或這趟讀不到（下趟再驗）。接手後才出現在 Issue 上的紀錄不是程式寫的，不看。
    """
    claim = rooted_record(issue.get("body"))
    if claim is None or online is None or claim[1] >= online or not members:
        return None, ""
    try:
        why, sha, proof = fix_problem(claim[0], members, run)
    except ReadError:
        return None, ""
    if why:
        return None, f"舊判定沒有測試證據，重驗不過：{why[:300]}"
    verdicts.put(rows, issue["number"], sha, claim[1].isoformat(), proof,
                 (m.run.id for m in members))
    return verdicts.find(rows, issue["number"]), ""


def set_verdict(issue: int, verdict: str, proof: str, *, members: list[Item],
                run: Runner, now: datetime | None = None) -> tuple[int, str]:
    """歷史缺陷群的人工判定。`members`＝看板上該群未終態成員。`rooted` 驗過後先寫進看板（修復提交、
    判定時刻、測試證據、驗過哪幾支），守衛下一次讀看板就認得；Issue 的標籤、內文、留言是顯示。
    `bypassed`／`open` 只是標籤，**不是非綠的合理理由**（`gate` 照擋），並撤掉先前的 `rooted`。
    rc 0 已寫｜1 拒絕（沒寫）｜3 讀寫失敗。"""
    def out(rc: int, word: str) -> tuple[int, str]:
        return rc, f"CI_VERDICT={word} issue={issue} verdict={board.safe_text(verdict, 20)}"

    if verdict not in VERDICTS or len(re.findall(r"\w", proof)) < MIN_PROOF_CHARS:
        return out(1, "refused reason=判定限 rooted／bypassed／open，且 --proof 要寫得出內容"
                      f"（至少 {MIN_PROOF_CHARS} 個字，標點不算）")
    record = ""
    try:
        rc, raw, _err = run(["gh", "issue", "view", str(issue), "--json", "state,labels,body"])
        if rc != 0:
            return out(3, "failed reason=Issue 讀不到")
        view = json.loads(raw)
        names = {str(x.get("name")) for x in view["labels"]}
        if ISSUE_LABEL not in names:
            return out(1, f"refused reason=不是缺陷群 Issue（缺 {ISSUE_LABEL} 標籤）")
        if verdict == "rooted":
            why, sha, tests = fix_problem(proof, members, Meter(run))  # 同一份只讀一次
            if why:
                return out(1, f"refused reason={why}")
            stamp = (now or datetime.now(UTC)).isoformat(timespec="seconds")
            record = f"<!-- ci-rooted:{sha} {stamp} {tests} -->"
            why = verdicts.write(run, lambda rows: verdicts.put(
                rows, issue, sha, stamp, tests, (m.run.id for m in members)))
        else:
            why = verdicts.write(run, lambda rows: verdicts.drop(rows, issue))
            why = "" if why == verdicts.OLD_BOARD else why  # 舊看板上本來就沒有判定可撤
        if why:
            return out(1 if why == verdicts.OLD_BOARD else 3, f"refused reason={why}")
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
    body = str(view.get("body") or "")
    if gh_write(edit, run)[0] or (
            (record or rooted_record(body))
            and not _set_body(issue, _record_body(body, record), run, None)):
        return out(3, "failed reason=寫入被拒")
    if gh_write(["gh", "issue", "comment", str(issue), "--body", note], run)[0]:
        return out(3, "failed reason=寫入被拒")
    if verdict == "rooted" and not members:  # 沒有非綠成員（偶發群）：看板不會替它關
        gh_write(["gh", "issue", "close", str(issue)], run)
    return out(0, "ok") if verdict == "rooted" else (
        0, f"{out(0, 'ok')[1]} excuse=no（只留紀錄；這群紅仍算沒有理由，合入／推送／收工照擋）")


def sync_groups(items: list[Item], *, run: Runner, dry_run: bool,
                problems: list[str] | None = None, rows: list[dict] | None = None,
                online: datetime | None = None) -> dict[str, tuple[int, str]]:
    """一群一張 Issue：缺者建立、人手關掉而成員未終態者重開；成員全終態時，有修復證明或判定 `rooted`
    者關閉，含 `never_landed` 成員者留言說明後關閉（偶發群除外）。回 `{群鍵: (編號, 判定)}`；
    `rooted` 的蓋得到／復發記在 `items`（就地更新）。`rows`＝看板上的判定紀錄（就地增刪）；`online`
    ＝守衛接手這份看板的時刻。"""
    issues, rows = _issues(run), [] if rows is None else rows
    groups: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        if item.evidence.group:
            groups.setdefault(item.evidence.group, []).append(index)
    out: dict[str, tuple[int, str]] = {}
    opened = 0
    for key, spots in sorted(groups.items()):
        members = [items[n] for n in spots]
        issue = issues.get(_digest(key))
        if issue is None:
            if (dry_run or opened >= MAX_NEW_ISSUES
                    or not any(m.action == "open_group" for m in members)):
                continue
            number = _create(key, _describe(members), run, problems)
            if number:
                opened += 1
                out[key] = (number, "")
            continue
        label, record = _verdict(issue), verdicts.find(rows, issue["number"])
        live_spots = [n for n in spots if items[n].state not in TERMINAL
                      and items[n].run.status == "completed"]
        why = ""
        if label == "rooted" and record is None:
            record, why = _adopt(issue, [items[n] for n in live_spots], rows, online, run)
        if record and _apply_rooted(items, live_spots, record, run):
            record, why = None, "判定之後又出現同一成因的紅"
            verdicts.drop(rows, issue["number"])
        if why and not dry_run:
            _revoke(issue, why, run, problems)
        verdict = "rooted" if record else label if label != "rooted" else ""
        members = [items[n] for n in spots]
        out[key] = (issue["number"], verdict)
        if dry_run:
            continue
        number = issue["number"]
        closed = str(issue.get("state")).upper() == "CLOSED"
        live = [m for m in members if m.state not in TERMINAL]
        if verdict != "rooted" and any(ONLY_ROOTED in m.reason for m in live):
            _note_exit(issue, run, problems)
        # 成員還沒讀到 rooted 就仍非終態是正常的一趟時差；讀到了仍非終態才算人手關早了
        if closed and live and (verdict != "rooted"
                                or any(m.evidence.verdict == "rooted" for m in live)):
            _write(["gh", "issue", "reopen", str(number)], f"#{number} 重開", run, problems)
        elif not closed and not live and (
                verdict == "rooted"
                or any(m.state is State.FIXED and m.evidence.fix for m in members)):
            _write(["gh", "issue", "close", str(number)], f"#{number} 關閉", run, problems)
        elif (not closed and not live and not is_flaky_body(issue.get("body"))
                and any(m.evidence.never_landed for m in members)):
            _write(["gh", "issue", "close", str(number), "--comment", _UNLANDED_NOTE],
                   f"#{number} 關閉", run, problems)
    return out


_UNLANDED_NOTE = ("本群已無未終態成員：紅提交從未進 main，且分支／PR 已收掉（never_landed）。"
                  "自動關閉；這不是「已修復」，沒有刪除任何 run。")


def sync_signals(signals: list[dict], *, run: Runner, dry_run: bool, now: datetime,
                 quiet: list[int] | None = None, problems: list[str] | None = None,
                 rows: list[dict] | None = None) -> dict[str, tuple[int, str]]:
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
    issues, rows = _issues(run), [] if rows is None else rows
    # 舊版鍵含片號、Issue 指紋跟著含片號：改靠信號列記下的編號認回來
    linked = {r.get("key"): r["issue"] for r in signals if r.get("issue")}
    numbered = {i["number"]: i for i in issues.values()}
    if quiet is not None:
        recent = {_digest(key) for key in hits}
        quiet += [i["number"] for mark, i in issues.items()
                  if mark not in recent and is_flaky_body(i.get("body"))
                  and i["number"] not in {linked.get(key) for key in hits}
                  and str(i.get("state")).upper() == "OPEN" and _verdict(i) != "rooted"]
    out: dict[str, tuple[int, str]] = {}
    for key, seen in sorted(repeated.items()):
        issue = issues.get(_digest(key)) or numbered.get(linked.get(key))
        if issue is None:
            if not dry_run and len(out) < MAX_NEW_ISSUES:
                number = _create(key, [f"{FLAKY_LINE}兩次以上。", "",
                                       *(f"- run {rid}" for rid in sorted(seen))], run,
                                 problems)
                if number:
                    out[key] = (number, "")
                    _annotate(signals, key, number, True)
            continue
        verdict, record = _verdict(issue), verdicts.find(rows, issue["number"])
        closed_at = parse_ts(issue.get("closedAt"))
        again = bool(closed_at) and max(seen.values()) > closed_at
        if record and max(seen.values()) > record.at:
            record, again = None, True
            verdicts.drop(rows, issue["number"])
            if not dry_run:
                _revoke(issue, "判定之後又偶發", run, problems)
        verdict = "rooted" if record else verdict if verdict != "rooted" else ""
        out[key] = (issue["number"], verdict)
        if not dry_run and again:
            number = issue["number"]
            _write(["gh", "issue", "reopen", str(number)], f"#{number} 重開", run, problems)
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
