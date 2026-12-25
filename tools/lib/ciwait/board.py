"""CI 非綠看板的儲存與投影（TCS-Autopilot §9.13；REQ-AP-CI-47～49；APD §21.12 六、七）。

儲存：孤兒分支 `ci-board` 只含一個看板檔（JSON，schema=1）：`board.json.gz`（gzip；上傳量約
原文的十二分之一，本機頻寬小時整份原文寫不進去）。舊格式 `board.json` 仍讀得到；分支上還是舊檔時
只有 GitHub Actions（跑的是 main 上的程式）能升級，本機照舊格式寫——雲端舊程式只認舊檔名，看不到
就會當看板不見而整份重建。升級後的樹裡另放一個極小的 `board.json`（墓碑，`TOMBSTONE`）：重跑舊提交的
守護 run 時，舊程式讀到認不得的 schema 會停下來，而不是當看板不見、整份重建而丟掉判定。新程式優先讀
`.gz`。寫入走 git data API，以
`force=false` 更新 ref 當樂觀鎖：`load` 記下讀到的提交，`save` 以它為父提交，期間有人寫過
就被 GitHub 拒絕（回 False，呼叫端重讀重算）。讀不到、壞內容一律 `ReadError`，只有
「分支或檔案不存在」回 None。

`generated_at`＝看板內清單開始取得的時刻。`trust.ok=False` 時呼叫端保留上一份清單與它的
`generated_at`，渲染端據此標「上一份清單的時間」。

固定 Issue（標籤 `ci-board`）只建一張、常開、永不由本機制關閉。
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import tempfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields, replace
from datetime import datetime

from . import decide
from .ghio import GhError, Runner, gh_read, parse_ts
from .model import (
    E2E_PREFIX,
    E2E_WORKFLOW,
    ONLY_ROOTED,
    TERMINAL,
    Board,
    Evidence,
    FixProof,
    Item,
    ReadError,
    RunFact,
    State,
    Trust,
)

SCHEMA = 1
BRANCH, FILE, LABEL = "ci-board", "board.json.gz", "ci-board"
PLAIN = "board.json"  # 舊格式（未壓縮）
#: 升級後放在舊檔名的墓碑：`schema` 不是本版認得的數字，新舊程式的 `from_json` 都拒讀。
TOMBSTONE = json.dumps({"schema": "moved", "moved_to": FILE})
TITLE = "CI 非綠看板"
BODY_MAX = 60_000
#: 無人修復 2 次仍未轉綠的缺陷群 Issue 標籤（`repair` 掛；掌舵者拿掉即重試）。
BLOCKED_LABEL = "ci-repair-blocked"
BLOCKED_LIMIT = 1000
_REPO_API = "repos/{owner}/{repo}/git"
#: 可交給無人代理的事件：fork／PR 的 run 帶外部可控的 log 與分支名；`workflow_run` 可由 fork 的
#: PR 完成而觸發，而 REST 的 run 物件一律回本 repo 的 `head_repository`，取不到來源就不可信。
TRUSTED_EVENTS = ("push", "schedule", "workflow_dispatch")
#: runner → 它最近一次讀到（或寫出）的 `(看板提交, 看板檔名)`；None＝還沒有分支／沒有看板檔。
_BASE: dict[Runner, tuple[str | None, str | None, str]] = {}


# ---------------------------------------------------------------- 序列化
def _encode(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"看板不收這種型別：{type(value).__name__}")


def to_json(board: Board) -> str:
    return json.dumps({"schema": SCHEMA, **asdict(board)}, default=_encode,
                      ensure_ascii=False, separators=(",", ":"))


def _when(raw: object) -> datetime:
    got = parse_ts(raw)
    if got is None:
        raise ValueError(f"時間欄位無法解析：{raw!r}")
    return got


def _known(kind: type, raw: dict) -> dict:
    """只留這一版認得的欄位：之後的版本多寫了欄位，退回這一版仍讀得懂看板。"""
    names = {f.name for f in fields(kind)}
    return {k: v for k, v in raw.items() if k in names}


def _evidence(raw: dict) -> Evidence:
    fix = raw["fix"] and _known(FixProof, raw["fix"])
    # 舊程式把 unittest 總結行 `FAILED (failures=1)` 收成測試名：沒有一支綠 run 列得出它
    names = tuple(t for t in raw["failed_tests"] if not t.startswith("("))
    return Evidence(**{
        **_known(Evidence, raw), "failed_tests": names,
        "gap_names": tuple(raw.get("gap_names", ())),
        **{k: tuple(raw[k]) for k in ("failed_jobs", "failed_steps")},
        "fix": FixProof(**{**fix, "jobs": tuple(fix["jobs"])}) if fix else None})


def _item(raw: dict) -> Item:
    run = _known(RunFact, raw["run"])
    return Item(**{
        **_known(Item, raw),
        "run": RunFact(**{**run, "created_at": _when(run["created_at"]),
                          "updated_at": _when(run["updated_at"])}),
        "state": State(raw["state"]),
        "due": _when(raw["due"]) if raw["due"] else None,
        **{k: _when(raw[k]) for k in ("first_seen", "triage_due", "term_due")},
        "evidence": _evidence(raw["evidence"])})


def from_json(text: str) -> Board:
    try:
        raw = json.loads(text)
        if raw["schema"] != SCHEMA:
            raise ValueError(f"不認得的 schema={raw['schema']!r}")
        trust = raw["trust"]
        return Board(
            generated_at=_when(raw["generated_at"]),
            trust=Trust(ok=bool(trust["ok"]), reason=trust["reason"],
                        github=tuple((k, v) for k, v in trust["github"]),
                        listed=tuple((k, v) for k, v in trust["listed"])),
            items=[_item(i) for i in raw["items"]], in_flight=list(raw["in_flight"]),
            resolved=list(raw["resolved"]), signals=list(raw["signals"]),
            started_at=str(raw.get("started_at", "")),
            rebuilt_at=str(raw.get("rebuilt_at", "")),
            guarded_at=str(raw.get("guarded_at", "")),
            verdicts=[v for v in raw.get("verdicts", []) if isinstance(v, dict)],
            quiet_flaky=int(raw.get("quiet_flaky", 0)),
            total=int(raw.get("total", 0)), full_at=str(raw.get("full_at", "")),
            proof_at=str(raw.get("proof_at", "")),
            sent=list(raw.get("sent", [])), notes=list(raw.get("notes", [])),
            tip_jobs=str(raw.get("tip_jobs", "")), tip_key=str(raw.get("tip_key", "")),
            missed_since=str(raw.get("missed_since", "")),
            missed_why=str(raw.get("missed_why", "")),
            hidden_seen=list(raw.get("hidden_seen", [])),
            hidden_pending=int(raw.get("hidden_pending", 0)))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ReadError(f"看板檔讀不懂：{type(exc).__name__} {str(exc)[:160]}") from exc


# ---------------------------------------------------------------- 外部呼叫
@contextmanager
def _file(text: str) -> Iterator[str]:
    """內容走暫存檔：Windows 的 argv 上限約 32k 字元，看板遠大於此。"""
    fd, path = tempfile.mkstemp(prefix="ciboard_payload_", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        yield path
    finally:
        os.unlink(path)


def _send(method: str, path: str, body: dict, run: Runner) -> dict:
    with _file(json.dumps(body, ensure_ascii=False)) as payload:
        return gh_read(["gh", "api", "--method", method, f"{_REPO_API}/{path}",
                     "--input", payload], run)


def _head(run: Runner) -> str | None:
    try:
        ref = gh_read(["gh", "api", f"{_REPO_API}/ref/heads/{BRANCH}"], run)
        return ref["object"]["sha"]
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return None
        raise
    except (KeyError, TypeError) as exc:
        raise ReadError(f"ref 回應缺欄位：{exc}") from exc


def born(run: Runner) -> str | None:
    """固定 Issue 的建立時刻＝看板首次上線的時刻：寬限從這裡起算，刪看板分支洗不掉。None＝從沒開過；
    讀不到 raise `ReadError`（當成空的，重建出來的每一筆都會從 run 建立時刻起算，一上來就逾期）。"""
    rows = gh_read(["gh", "issue", "list", "--label", LABEL, "--state", "all", "--limit", "50",
                    "--json", "number,title,createdAt"], run)
    try:
        return min((str(r.get("createdAt") or "") for r in rows if r.get("title") == TITLE),
                   default=None)
    except (AttributeError, TypeError) as exc:
        raise ReadError(f"看板 Issue 清單讀不懂：{exc}") from exc


def _entry(head: str, run: Runner) -> tuple[str, str] | None:
    """提交裡的看板檔 `(檔名, blob sha)`；新格式優先，兩種都沒有回 None。"""
    try:
        tree = gh_read(["gh", "api", f"{_REPO_API}/commits/{head}"], run)["tree"]["sha"]
        rows = gh_read(["gh", "api", f"{_REPO_API}/trees/{tree}"], run)["tree"]
        shas = {e["path"]: e["sha"] for e in rows}
    except (KeyError, TypeError) as exc:
        raise ReadError(f"看板物件缺欄位：{exc}") from exc
    return next(((n, shas[n]) for n in (FILE, PLAIN) if n in shas), None)


def load(run: Runner) -> Board | None:
    head = _head(run)
    found = None if head is None else _entry(head, run)
    board, text = None, ""
    if found:
        try:
            blob = gh_read(["gh", "api", f"{_REPO_API}/blobs/{found[1]}"], run)
            data = base64.b64decode(blob["content"])
            if found[0] == FILE:
                data = gzip.decompress(data)
            text = data.decode("utf-8")
            board = from_json(text)
        except (KeyError, TypeError, ValueError, OSError, EOFError, zlib.error) as exc:
            raise ReadError(f"看板物件缺欄位或解不開：{exc}") from exc
    _BASE[run] = (head, found and found[0], text)
    return board


def seen(run: Runner) -> Board | None:
    """這個寫入者上次讀到或存成的看板（重新解析一份，不受呼叫端就地改動影響）；沒有回 None。"""
    text = _BASE[run][2] if run in _BASE else ""
    return from_json(text) if text else None


def _payload(text: str, name: str) -> dict:
    """blob 的請求本體。`mtime=0`：同內容得同位元組。"""
    if name == PLAIN:
        return {"content": text, "encoding": "utf-8"}
    packed = gzip.compress(text.encode("utf-8"), mtime=0)
    return {"content": base64.b64encode(packed).decode("ascii"), "encoding": "base64"}


def save(board: Board, run: Runner) -> bool:
    if run in _BASE:
        base, current, _text = _BASE[run]
    else:
        base = _head(run)
        found = None if base is None else _entry(base, run)
        current = found and found[0]
    # 看板內容只放一個檔；壓縮格式時舊檔名放墓碑
    name = PLAIN if current == PLAIN and os.environ.get("GITHUB_ACTIONS") != "true" else FILE
    text = to_json(board)
    try:
        blob = _send("POST", "blobs", _payload(text, name), run)
        entries = [(name, blob["sha"])]
        if name == FILE:
            stone = _send("POST", "blobs", _payload(TOMBSTONE, PLAIN), run)
            entries.append((PLAIN, stone["sha"]))
        tree = _send("POST", "trees", {"tree": [
            {"path": path, "mode": "100644", "type": "blob", "sha": sha}
            for path, sha in entries]}, run)
        commit = _send("POST", "commits", {
            "message": f"ci-board {board.generated_at.isoformat()}", "tree": tree["sha"],
            "parents": [base] if base else []}, run)["sha"]
        if base:
            _send("PATCH", f"refs/heads/{BRANCH}", {"sha": commit, "force": False}, run)
        else:
            _send("POST", "refs", {"ref": f"refs/heads/{BRANCH}", "sha": commit}, run)
    except GhError as exc:
        if "fast forward" in exc.err or "already exists" in exc.err:
            return False  # _BASE 保留舊值：沒重讀就重試仍會被拒
        raise
    except (KeyError, TypeError) as exc:
        raise ReadError(f"寫看板的回應缺欄位：{exc}") from exc
    _BASE[run] = (commit, name, text)
    return True


# ---------------------------------------------------------------- 投影
def _completed(board: Board) -> list[Item]:
    """看板母體中已完成的部分；重跑在途的另計 `in_flight`。"""
    return [i for i in board.items if i.run.status == "completed"]


def _oldest(board: Board) -> Item | None:
    open_ = [i for i in board.items if i.state not in TERMINAL]
    return min(open_, key=lambda i: (i.run.created_at, i.run.id), default=None)


def defect_groups(items: list[Item]) -> dict[str, list[Item]]:
    """未終態且已歸群的項，一群一列（鍵＝缺陷群 Issue 編號，未立 Issue 用群鍵）。"""
    out: dict[str, list[Item]] = {}
    for item in items:
        key = str(item.evidence.issue or item.evidence.group or "")
        if key and item.state not in TERMINAL:
            out.setdefault(key, []).append(item)
    return out


def is_history(members: list[Item]) -> bool:
    """整群都是首次匯入的歷史積壓（有可信成員時只看可信成員）。"""
    basis = [m for m in members if m.run.event in TRUSTED_EVENTS] or members
    return all(m.backlog for m in basis)


def needs_verdict(members: list[Item]) -> bool:
    """歷史群還沒有人判定 ⇒ 不派修，出口是 `--board-verdict`。"""
    return is_history(members) and not any(m.evidence.verdict for m in members)


def dispatchable(members: list[Item], now: datetime) -> bool:
    """這一群現在是「待修」：FIXING 或逾期 TRIAGE；歷史群另須判定為 open／bypassed。刻意造的紅
    （`ci-e2e/*` 分支、探針 workflow）不算。"""
    members = [m for m in members if not m.run.branch.startswith(E2E_PREFIX)
               and m.run.workflow != E2E_WORKFLOW]
    if is_history(members) and not any(m.evidence.verdict in ("open", "bypassed")
                                       for m in members):
        return False
    return any(m.state is State.FIXING or (m.state is State.TRIAGE and now > m.triage_due)
               for m in members)


def rooted_only_text(issue: int | str = "ISSUE") -> str:
    return (f"本群{ONLY_ROOTED}：修復在 main 上且之後有 main 綠，再由主控下 `python "
            f"tools/ci_wait.py --board-verdict {issue} rooted --proof 提交SHA`（綠 log 看不到原失敗"
            "測試時另加 run=綠run、test=替代測試或 step=失敗步驟）。")


def rooted_only_note(members: list[Item]) -> str:
    """main 綠解不掉的群（沒有 job 名＝拿不到修復證明；一再復發）寫出唯一出口；其他群空字串。"""
    nameless = not any(m.evidence.failed_jobs for m in members)
    if not (nameless or any(ONLY_ROOTED in m.reason for m in members)):
        return ""
    return rooted_only_text()


def flaky_groups(board: Board) -> dict[int, list[dict]]:
    """偶發缺陷群（`actuate.sync_signals` 在信號列上記下 Issue 編號與是否仍開著）。"""
    out: dict[int, list[dict]] = {}
    for row in board.signals:
        if row.get("issue") and row.get("open"):
            out.setdefault(int(row["issue"]), []).append(row)
    return out


def _buckets(board: Board, now: datetime) -> tuple[list, list]:
    """`(待判定, 待修)`，各是成員清單的清單。"""
    groups = defect_groups(board.items).values()
    return ([m for m in groups if needs_verdict(m)], [m for m in groups if dispatchable(m, now)])


def _counts(board: Board, now: datetime) -> dict[str, int]:
    done = _completed(board)
    by_conclusion = Counter(i.run.conclusion for i in done)
    by_state = Counter(i.state for i in done)
    named = ("failure", "cancelled", "skipped")
    flying = set(board.in_flight) | {i.run.id for i in board.items if i.run.status != "completed"}
    return {"nongreen": len(done), **{k: by_conclusion[k] for k in named},
            "other": len(done) - sum(by_conclusion[k] for k in named),
            **{s.value: by_state[s] for s in State}, "in_flight": len(flying),
            "overdue": sum(1 for i in board.items if decide.overdue(i, now)),
            "backlog": sum(1 for i in board.items if i.backlog),
            "needs_verdict": len(_buckets(board, now)[0]),
            "to_fix": len(_buckets(board, now)[1]), "flaky": len(flaky_groups(board))}


def blocked_issues(run: Runner) -> list[int]:
    """掛著 `BLOCKED_LABEL` 的開啟中缺陷群；讀不到 raise `ReadError`（不當成沒有）。"""
    rows = gh_read(["gh", "issue", "list", "--label", BLOCKED_LABEL, "--state", "open", "--limit",
                 str(BLOCKED_LIMIT), "--json", "number"], run)  # gh 超過 100 自行分頁
    if isinstance(rows, list) and len(rows) >= BLOCKED_LIMIT:
        raise ReadError(f"{BLOCKED_LABEL} 清單達上限 {BLOCKED_LIMIT}，可能截斷")
    try:
        return sorted(int(r["number"]) for r in rows)
    except (KeyError, TypeError, ValueError) as exc:
        raise ReadError(f"{BLOCKED_LABEL} 清單讀不懂：{type(exc).__name__}") from exc


def apply_blocked(board: Board, blocked: list[int]) -> Board:
    """投影：修復失敗群的未終態成員顯示為 BLOCKED、負責者掌舵者（母體與結論計數不變）。"""
    hit = set(blocked)
    items = [replace(i, state=State.BLOCKED, owner="helmsman", reason="repair_failed")
             if i.evidence.issue in hit and i.state not in TERMINAL else i for i in board.items]
    return replace(board, items=items)


def blocked_banner(blocked: list[int]) -> str:
    return ("🔴 CI 修復失敗待掌舵者：" + "、".join(f"#{n}" for n in blocked)) if blocked else ""


def summary_line(board: Board, now: datetime) -> str:
    """簡報、CLI、Issue 共用的唯一一行（TCS §9.13 (b)）。"""
    old = _oldest(board)
    body = " ".join(f"{k}={v}" for k, v in _counts(board, now).items())
    line = (f"CI_BOARD={'ok' if board.trust.ok else 'unknown'} {body} "
            f"oldest={old.run.id if old else 'none'} "
            f"at={board.generated_at.isoformat(timespec='seconds')}")
    if board.missed_since:
        line += f" missed_since={board.missed_since}"
    if not board.trust.ok:
        line += f" reason={' '.join(board.trust.reason.split()) or '未述明'}"
    return line


def safe_text(text: object, limit: int = 120, *, flat: bool = True) -> str:
    """外來字串（分支、workflow、測試名、log）寫進 Issue／OIR 標題／任務書前的**唯一**消毒。

    `<`、`>` 逐字元刪除：單趟即封閉，刪完不可能再拼出 HTML 註解（本機制認群靠它）；另去反引號、
    拆 @提及。`flat`＝壓成一行並把 `|` 換掉（表格與標題用）；log 尾段逐行時給 False 保留縮排。"""
    out = " ".join(str(text).split()) if flat else str(text)
    for char, repl in (("<", ""), (">", ""), ("`", ""), ("@", "@\u200b")):
        out = out.replace(char, repl)
    if flat:
        out = out.replace("|", "/")
    return out[:limit]


def _hours(since: datetime, now: datetime) -> str:
    return f"{(now - since).total_seconds() / 3600:.1f} 小時"


def _board_link(board: Board) -> str:
    """看板分支的目錄頁（新舊檔名都指得到）＋解出全文的指令。"""
    url = next((i.run.url for i in board.items if "/actions/runs/" in i.run.url), "")
    where = f"{url.split('/actions/runs/')[0]}/tree/{BRANCH}" if url else f"分支 {BRANCH}"
    return (f"{where} 的 {FILE}，在本 repo 解出全文：`git fetch origin {BRANCH} && python -c "
            "\"import gzip,subprocess,sys;sys.stdout.buffer.write(gzip.decompress("
            f"subprocess.check_output(['git','show','FETCH_HEAD:{FILE}'])))\" > {PLAIN}`")


def _row(item: Item, now: datetime) -> str:
    run = item.run
    due = item.due.isoformat(timespec="minutes") if item.due else "—"
    late = "是" if decide.overdue(item, now) else ""
    result = safe_text(run.conclusion or run.status)
    return (f"| [{run.id}]({run.url}) | {result} | {item.state.value}"
            f" | {safe_text(item.owner)} | {_hours(run.created_at, now)} | {due} | {late}"
            f" | {safe_text(run.workflow)} | {safe_text(run.branch)} | {safe_text(item.reason)} |")


def _verdict_section(board: Board, now: datetime, limit: int = 100) -> list[str]:
    waiting = sorted(_buckets(board, now)[0], key=lambda m: (-len(m), m[0].evidence.issue))
    if not waiting:
        return []
    rows = [f"- {'#' + str(m[0].evidence.issue) if m[0].evidence.issue else '（未立 Issue）'}"
            f"（{len(m)} 筆）{safe_text(m[0].evidence.group, 120)}" for m in waiting[:limit]]
    if len(waiting) > limit:
        rows.append(f"- …另有 {len(waiting) - limit} 群")
    return [f"### 待判定的歷史群（{len(waiting)}）", "",
            "判定：`python tools/ci_wait.py --board-verdict ISSUE rooted|bypassed|open "
            "--proof 提交或說明`（rooted 須指出 main 上的修復提交，且原失敗測試要"
            "證明得出跑過並通過；bypassed／open 不算理由，守衛照擋）。判定前不派修。", "",
            *rows, ""]


def render_issue(board: Board, now: datetime, blocked: list[int] | None = None) -> str:
    board = apply_blocked(board, blocked or [])
    counts, old = _counts(board, now), _oldest(board)
    at = board.generated_at.isoformat(timespec="seconds")
    open_ = sorted((i for i in board.items if i.state not in TERMINAL),
                   key=lambda i: (not decide.overdue(i, now), i.run.created_at))
    owners = Counter(i.owner for i in open_)
    head = ["<!-- ci-board -->"]
    waiting = len({i.evidence.group for i in board.items
                   if i.state not in TERMINAL and i.evidence.group and not i.evidence.issue})
    if blocked:
        head.append(f"> {blocked_banner(blocked)}（無人修復 2 次仍未轉綠）\n")
    if board.notes:
        head.append("> ⚠️ 缺陷群 Issue 操作失敗（下一趟補做）："
                    f"{safe_text('；'.join(board.notes), 800)}\n")
    if board.missed_since:
        head.append(f"> ⚠️ **本趟沒更新**：自 {safe_text(board.missed_since)} 起暫時讀寫不到 GitHub"
                    f"（{safe_text(board.missed_why, 200)}）\n")
    if board.hidden_pending:
        head.append(f"> ⚠️ 還有 {board.hidden_pending} 支綠 run 沒查過裡面有沒有紅 job\n")
    if board.rebuilt_at:
        head.append(f"> ⚠️ 看板分支曾經不見，重建於 {safe_text(board.rebuilt_at)}"
                    "（期限不從重建起算）\n")
    if not board.trust.ok:
        head.append(f"> ⚠️ **數字不可信**：{safe_text(board.trust.reason, 500)}\n"
                    f"> 以下是上一份清單（時間 {at}），不代表現況。\n")
    head += [
        "本卡由 CI 看板自動維護、常開、唯一一張：列出 GitHub 上**全部**非綠 run（含取消與略過）"
        "的處置。請勿手動關閉。", "",
        f"清單時間：{at}（超過 6 小時沒更新＝守護可能停擺）", "",
        f"**非綠總數：{counts['nongreen']}**（failure {counts['failure']}／cancelled "
        f"{counts['cancelled']}／skipped {counts['skipped']}／其他 {counts['other']}）",
        "狀態：" + "、".join(f"{s.value} {counts[s.value]}" for s in State)
        + f"、重跑在途 {counts['in_flight']}",
        f"逾期：{counts['overdue']}；歷史積壓：{counts['backlog']}；待開缺陷群：{waiting}",
        "待判定：{} 群（{} 筆）；待修：{} 群（{} 筆）".format(
            *(n for side in _buckets(board, now) for n in (len(side), sum(map(len, side))))),
        f"最久一筆：{old.run.id}（{_hours(old.run.created_at, now)}，"
        f"負責者 {safe_text(old.owner)}）"
        if old else "最久一筆：無未終態項",
        "負責者：" + ("、".join(f"{safe_text(k)} {v}" for k, v in owners.most_common()) or "—"),
        *([safe_text(board.tip_jobs, 200)] if board.tip_jobs else []),
        "", "```", summary_line(board, now).replace("`", ""), "```", ""]
    head += _verdict_section(board, now)
    if flaky := flaky_groups(board):
        head += [f"偶發群：{len(flaky)}（{'、'.join(f'#{n}' for n in sorted(flaky))}）"
                 "——重跑轉綠兩次以上，待修", ""]
    if board.quiet_flaky:
        head += [f"另有 {board.quiet_flaky} 個偶發群已 14 天未再犯，Issue 仍開", ""]
    if open_:
        head += [f"### 未終態逐筆（{len(open_)}）", "",
                 "| run | 結論 | 狀態 | 負責者 | 齡 | 期限 | 逾期 | workflow | 分支 | 理由 |",
                 "|---|---|---|---|---|---|---|---|---|---|"]
    text = "\n".join(head) + "\n"
    note = f"\n…（超過 {BODY_MAX:,} 字元已截斷；完整清單：{_board_link(board)}）\n"
    for item in open_:
        row = _row(item, now) + "\n"
        if len(text) + len(row) + len(note) > BODY_MAX:
            return text + note
        text += row
    return text[:BODY_MAX]


def sync_issue(board: Board, *, run: Runner, now: datetime,
               warn: Callable[[str], None] = print) -> bool:
    """更新固定 Issue；讀不到清單就不動（寧可不更新，也不開第二張）。回 False＝沒寫成。"""
    try:
        rows = gh_read(["gh", "issue", "list", "--label", LABEL, "--state", "all", "--limit", "50",
                     "--json", "number,state,title"], run)
        mine = sorted((r for r in rows if r["title"] == TITLE), key=lambda r: r["number"])
        with _file(render_issue(board, now, blocked_issues(run))) as body:
            if not mine:
                gh_read(["gh", "label", "create", LABEL, "--force", "--color", "B60205",
                       "--description", "CI 非綠看板（常開）"], run, raw=True)
                out = gh_read(["gh", "issue", "create", "--title", TITLE, "--label", LABEL,
                             "--body-file", body], run, raw=True)
                try:  # 置頂失敗（已滿 3 張）不影響看板本身
                    gh_read(["gh", "issue", "pin", out.strip().rsplit("/", 1)[-1]], run, raw=True)
                except ReadError as exc:
                    warn(f"看板 Issue 置頂失敗：{exc}")
                return True
            number = str(mine[0]["number"])
            if mine[0]["state"] != "OPEN":
                gh_read(["gh", "issue", "reopen", number], run, raw=True)
            gh_read(["gh", "issue", "edit", number, "--body-file", body], run, raw=True)
    except (ReadError, KeyError, TypeError) as exc:
        warn(f"看板 Issue 更新失敗：{exc}")
        return False
    return True
