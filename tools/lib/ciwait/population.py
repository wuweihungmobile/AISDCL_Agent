"""CI 非綠看板的唯一母體與獨立對帳（TCS-Autopilot §9.13；REQ-AP-CI-40／41；APD §21.12 二）。

WHY：舊機制各自定義母體（14 天窗、只收 main、只收紅五結論、忽略略過），GitHub 頁面上 904 筆非綠
時算出 0。這裡是母體唯一的家：`status=completed ∧ conclusion≠success` 的全部 run，不帶任何過濾。

對帳用**另一組查詢**（逐結論 `total_count`）與逐頁清單互相檢查：
- 過濾式清單最多回 1000 筆，所以母體只走未過濾分頁。
- `total_count` 實測有未公開上限 2500：任一值達上限就改按月 `created` 分窗相加。
- GitHub 對不認得的 `status` 值回 0 而不報錯（2026-12-23 實測），所以清單裡出現計數查不到的
  結論一律判不可信，不當作「沒有」。
讀不到、少一頁、形狀不對都 raise `ReadError`，不回空清單。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from .ghio import GhError, Runner, gh_read, parse_ts
from .model import NONGREEN, ReadError, RunFact, Trust

PER_PAGE = 100
#: 分頁安全上限（10 萬筆）；到頂仍沒讀完＝不完整，不得當成讀完。
MAX_PAGES = 1000
#: 並行讀頁數（gh 子行程）；對帳不等時先補讀的最新頁數。
WORKERS, HEAD_PAGES = 8, 3
#: `total_count` 的未公開上限；達到就不可信，改分窗。
COUNT_CAP = 2500
_RUNS = "repos/{owner}/{repo}/actions/runs"


def _api(path: str, run: Runner) -> dict:
    """物件回應的端點；形狀不對 raise `ReadError`。"""
    body = gh_read(["gh", "api", path], run)
    if not isinstance(body, dict):
        raise ReadError("gh api 回應不是物件")
    return body


def _count(body: dict) -> int:
    n = body.get("total_count")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise ReadError(f"回應沒有可用的 total_count：{n!r}")
    return n


def _head_repo(raw: dict) -> str:
    """來源不是本 repo 時回它的全名（fork 已刪＝GitHub 回 null）；本 repo 或欄位缺席回空字串。"""
    if "head_repository" not in raw:
        return ""
    head, own = raw["head_repository"], raw.get("repository")
    if head is None:
        return "（來源 repo 已刪除）"
    names = [str(r.get("full_name") or "") if isinstance(r, dict) else "" for r in (head, own)]
    return names[0] if all(names) and names[0].lower() != names[1].lower() else ""


def _fact(raw: object) -> RunFact:
    if not isinstance(raw, dict):
        raise ReadError("run 列不是物件")
    created, updated = parse_ts(raw.get("created_at")), parse_ts(raw.get("updated_at"))
    if not isinstance(raw.get("id"), int) or created is None or updated is None:
        raise ReadError(f"run 列缺必要欄位：id={raw.get('id')!r}")
    if not raw.get("status"):
        raise ReadError(f"run {raw['id']} 沒有 status")
    return RunFact(
        id=raw["id"], attempt=int(raw.get("run_attempt") or 1),
        workflow=str(raw.get("name") or raw.get("path") or ""), path=str(raw.get("path") or ""),
        event=str(raw.get("event") or ""), branch=str(raw.get("head_branch") or ""),
        sha=str(raw.get("head_sha") or ""), status=str(raw["status"]),
        conclusion=str(raw.get("conclusion") or ""), created_at=created, updated_at=updated,
        url=str(raw.get("html_url") or ""), head_repo=_head_repo(raw))


def _page(number: int, run: Runner) -> tuple[int, list[RunFact]]:
    body = _api(f"{_RUNS}?per_page={PER_PAGE}&page={number}", run)
    rows = body.get("workflow_runs")
    if not isinstance(rows, list):
        raise ReadError(f"第 {number} 頁沒有 workflow_runs")
    return _count(body), [_fact(r) for r in rows]


def _merge(seen: dict[int, RunFact], facts: list[RunFact]) -> None:
    """依 id 去重，後讀到者為準（翻頁途中有新 run 插隊時同一筆會出現兩次）；attempt 不倒退。"""
    for fact in facts:
        old = seen.get(fact.id)
        if old is None or fact.attempt >= old.attempt:
            seen[fact.id] = fact


def _ordered(seen: dict[int, RunFact]) -> list[RunFact]:
    return sorted(seen.values(), key=lambda f: (f.created_at, f.id), reverse=True)


def list_runs(run: Runner) -> list[RunFact]:
    """未過濾分頁讀完全部 run（新到舊）。頁數由第一頁的總數推得、並行讀；讀到的筆數少於第一頁說的
    總數，或多讀的那一頁竟然是滿的 ⇒ `ReadError`。讀取期間新增的 run 由 `fetch` 的對帳處理。"""
    total, facts = _page(1, run)
    seen: dict[int, RunFact] = {}
    _merge(seen, facts)
    last = total // PER_PAGE + 2  # 多讀一頁：期間新增會把尾端擠到下一頁
    if last > MAX_PAGES:
        raise ReadError(f"{total} 筆超過分頁安全上限")
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        pages = list(pool.map(lambda n: _page(n, run)[1], range(2, last + 1)))
    for facts in pages:
        _merge(seen, facts)
    if len(seen) < total or len(pages[-1]) >= PER_PAGE:
        raise ReadError(f"清單不完整：讀到 {len(seen)} 筆，第一頁說 {total}")
    return _ordered(seen)


def _rows(path: str, run: Runner) -> list[dict]:
    """陣列回應的清單端點全部分頁讀完；讀不到或形狀不對 raise `ReadError`。"""
    out: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        rows = gh_read(["gh", "api", f"{path}per_page={PER_PAGE}&page={page}"], run)
        if not isinstance(rows, list):
            raise ReadError(f"{path} 回應不是陣列")
        out += [r for r in rows if isinstance(r, dict)]
        if len(rows) < PER_PAGE:
            return out
    raise ReadError(f"{path} 超過分頁安全上限")


def live_refs(run: Runner) -> tuple[set[str], set[str]]:
    """(現存分支名, 開啟中 PR 的來源分支名)。"""
    try:
        branches = {str(r["name"]) for r in _rows("repos/{owner}/{repo}/branches?", run)}
        heads = {str(r["head"]["ref"])
                 for r in _rows("repos/{owner}/{repo}/pulls?state=open&", run)}
    except (KeyError, TypeError) as exc:
        raise ReadError(f"分支／PR 清單缺欄位：{exc}") from exc
    return branches, heads

def one_run(rid: int, run: Runner) -> RunFact | None:
    """單支 run；明確的 404（紀錄已不在）回 None，其他讀不到 raise。"""
    try:
        return _fact(_api(f"{_RUNS}/{rid}", run))
    except GhError as exc:
        if "HTTP 404" in exc.err:
            return None
        raise


def recent_success(run: Runner) -> list[RunFact]:
    """最新一頁成功的 run（新建的在前）；本機補看板用它認「看板之後才完成的綠」。"""
    rows = _api(f"{_RUNS}?status=success&per_page={PER_PAGE}", run).get("workflow_runs")
    if not isinstance(rows, list):
        raise ReadError("success 清單沒有 workflow_runs")
    return [_fact(r) for r in rows]


def fetch_recent(run: Runner, known: list[RunFact], reread: set[int], since: datetime,
                 older: Callable[[list[RunFact], datetime], bool] | None = None,
                 ) -> tuple[list[RunFact], Trust, int] | None:
    """最近 `HEAD_PAGES` 頁＋看板存量（`known`）＋`reread` 逐支重讀。回 None＝增量不可靠
    （與上一趟銜接不上、有比最近幾頁更舊的 run 要比修復證明（`older(清單, 最舊建立時刻)`）、或
    非綠逐結論與 GitHub 計數不等），呼叫端改全量。"""
    total, recent = 0, {}
    for number in range(1, HEAD_PAGES + 1):
        total, facts = _page(number, run)
        _merge(recent, facts)
        if len(facts) < PER_PAGE:
            break
    seen = dict(recent)
    if len(recent) < total:  # 沒讀完：舊的靠看板存量
        floor = min(f.created_at for f in recent.values())
        if floor > since:
            return None
        for fact in known:
            seen.setdefault(fact.id, fact)
        for rid in sorted(reread - set(recent)):
            fresh = one_run(rid, run)
            if fresh is None:
                seen.pop(rid, None)
            else:
                seen[rid] = fresh
        if older and older(_ordered(seen), floor):
            return None
    runs = _ordered(seen)
    trust = reconcile(runs, count_by_conclusion(run), None)
    return (runs, trust, total) if trust.ok else None


def nongreen(runs: list[RunFact]) -> list[RunFact]:
    """母體。結論不在 `NONGREEN` 內的新結論也算（對帳會另外判不可信）。"""
    return [f for f in runs if f.status == "completed" and f.conclusion != "success"]


def _month_windows(start: datetime, end: datetime) -> list[str]:
    out, cur = [], start.replace(day=1)
    while cur.date() <= end.date():
        nxt = (cur + timedelta(days=32)).replace(day=1)
        out.append(f"{cur:%Y-%m-%d}..{nxt - timedelta(days=1):%Y-%m-%d}")
        cur = nxt
    return out


def _windowed_count(conclusion: str, run: Runner) -> int:
    born = parse_ts(_api("repos/{owner}/{repo}", run).get("created_at"))
    if born is None:
        raise ReadError("讀不到 repo 建立時間，無法分窗計數")
    total = 0
    for window in _month_windows(born, datetime.now(UTC)):
        n = _count(_api(f"{_RUNS}?status={conclusion}&created={window}&per_page=1", run))
        if n >= COUNT_CAP:
            raise ReadError(f"{conclusion} 在 {window} 仍達計數上限 {n}")
        total += n
    return total


def count_by_conclusion(run: Runner) -> dict[str, int]:
    """逐個非綠結論的獨立計數（與 `list_runs` 是不同查詢）。"""
    def one(conclusion: str) -> int:
        n = _count(_api(f"{_RUNS}?status={conclusion}&per_page=1", run))
        return _windowed_count(conclusion, run) if n >= COUNT_CAP else n

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return dict(zip(NONGREEN, pool.map(one, NONGREEN), strict=True))


def recent_nongreen(run: Runner, since: datetime) -> list[RunFact]:
    """`since` 之後建立的全部非綠（逐結論帶日期過濾；每個結論讀到的筆數要等於 GitHub 說的）。
    守衛的即時清單：不經看板，所以看板漏了也看得到。過濾式清單上限 1000，超過＝讀不完整。"""
    window = f"{since.astimezone(UTC):%Y-%m-%d}..{datetime.now(UTC) + timedelta(days=1):%Y-%m-%d}"

    def one(conclusion: str) -> list[RunFact]:
        seen: dict[int, RunFact] = {}
        for page in range(1, 11):
            body = _api(f"{_RUNS}?status={conclusion}&created={window}&per_page={PER_PAGE}"
                        f"&page={page}", run)
            rows = body.get("workflow_runs")
            if not isinstance(rows, list):
                raise ReadError(f"{conclusion} 清單沒有 workflow_runs")
            _merge(seen, [_fact(r) for r in rows])
            if len(seen) >= _count(body):
                return list(seen.values())
            if not rows:
                break
        raise ReadError(f"{conclusion} 清單不完整：讀到 {len(seen)} 筆")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        found = [f for rows in pool.map(one, NONGREEN) for f in rows]
    return [f for f in found if f.created_at >= since and f.status == "completed"]


def total_runs(run: Runner) -> int:
    return _count(_api(f"{_RUNS}?per_page=1", run))


def reconcile(runs: list[RunFact], counts: dict[str, int], total: int | None) -> Trust:
    """清單與獨立計數逐結論相等、總數相等才可信。"""
    listed = Counter(f.conclusion or "(空)" for f in nongreen(runs))
    names = [*NONGREEN, *sorted(set(listed) - set(NONGREEN))]
    bad = [f"{n} 清單 {listed[n]}≠計數 {counts.get(n, '查不到')}" for n in names
           if (n in listed or n in counts) and listed[n] != counts.get(n)]
    bad += [f"{n} 沒有計數" for n in NONGREEN if n not in counts and n not in listed]
    if total is not None and len(runs) != total:
        bad.append(f"總數 清單 {len(runs)}≠GitHub {total}")
    return Trust(ok=not bad, reason="；".join(bad), github=tuple(sorted(counts.items())),
                 listed=tuple(sorted(listed.items())))


def fetch(run: Runner) -> tuple[list[RunFact], Trust]:
    """取清單並對帳。讀取期間有 run 新增或完成會差一兩筆：先補讀最新幾頁再對一次，仍不等就整輪
    重取一次；還是不等＝不可信。"""
    runs = list_runs(run)
    for attempt in range(3):
        trust = reconcile(runs, count_by_conclusion(run), total_runs(run))
        if trust.ok or attempt == 2:
            break
        if attempt == 0:
            seen = {f.id: f for f in runs}
            for number in range(1, HEAD_PAGES + 1):
                _merge(seen, _page(number, run)[1])
            runs = _ordered(seen)
        else:
            runs = list_runs(run)
    return runs, trust
