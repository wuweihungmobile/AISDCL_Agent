"""runner：開頭重放租約帳＋發現式掃描→選案例→逐案跑（前後快照、finally 必清）→末行 `REALVERIFY_VERDICT=`→
寫帳本；rc 0 全過／1 有失敗／2 環境缺件或孤兒拒跑／3 用法。"""  # noqa: E501

from __future__ import annotations

import json
import os
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from lib import rv_coverage_ledger

from . import (
    coverage_sources,
    interactive,
    leases,
    leases_discover,
    ledger,
    quota_preflight,
    sched,
    snapshot,
)
from .cases import Case, CaseContext, discover
from .driver import EnvMissing
from .sandbox import REPO

CASES_JSON = REPO / "docs" / "06_quality" / "RealVerify_Protocol" / "cases.json"
#: `run --all` 不含的家族（D-19）：RV-SE03 案例內會跑 `run --all`，含自己就遞迴；兩家族只能以
#: `--family`／`--case` 指名。
EXCLUDED_FROM_ALL = ("sideeffect", "sideeffect_selftest")
LEAK_HEAD = "SIDE-EFFECT LEAK"


@dataclass
class Outcome:
    case_id: str
    status: str  # pass / fail / env
    detail: str = ""
    evidence: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)  # 本案快照字樣（批次層彙整用）


def load_protocol(path: Path | None = None) -> dict:
    p = path or CASES_JSON
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def select(cases: dict[str, Case], *, case_id: str | None, family: str | None, all_: bool, long: bool) -> list[Case]:  # noqa: E501
    if case_id:
        return [cases[case_id]] if case_id in cases else []
    pool = [c for c in cases.values()
            if (all_ and c.family not in EXCLUDED_FROM_ALL) or (family and c.family == family)]
    return sorted([c for c in pool if long or not c.long], key=lambda c: c.id)


def _with_kept(detail: str, ctx: CaseContext) -> str:
    """失敗時（沙盒還沒清）先把證據複製到持久目錄，並把路徑接到失敗訊息與 notes（P3-c）。
    env 缺件沒有可判的行為，不走這裡。"""
    kept = ctx.keep_failure_evidence()
    if not kept:
        return detail
    ctx.evidences.append(f"保留證據：{kept}")  # 進帳本列，事後找得到
    return f"{detail}\n保留證據：{kept}"


def _take() -> dict | None:
    """拍快照；量不到回 None（快照是量測，不得因量不到而擋案例——但呼叫端會記一則 note）。"""
    try:
        return snapshot.take()
    except Exception:  # noqa: BLE001
        return None


def _runtime_problem(c: Case, evidences: list[str]) -> str:
    meta = coverage_sources.case_meta(c.id)
    wall: dict | None = None
    try:
        wall = coverage_sources.params().get("min_wall_seconds")
    except (OSError, ValueError):
        wall = None  # 參數檔讀不到：只略過「模組值＝參數檔」那一條，其餘防線照判（CI 鎖兜住參數檔缺席）  # noqa: E501
    return rv_coverage_ledger.runtime_problem(c.id, evidences, meta, wall)


def _primary_error(exc: Exception) -> tuple[Exception, str]:
    """清理段另拋的例外不得蓋掉案例自己的判定：沿 `__context__` 找案例主動丟的斷言／缺件。
    回（判定用的例外, 附註）。"""
    if not isinstance(exc, (AssertionError, EnvMissing)):
        cur: BaseException | None = exc
        while cur is not None and not cur.__suppress_context__:
            cur = cur.__context__
            if isinstance(cur, (AssertionError, EnvMissing)):
                return cur, f"\n清理階段另拋：{type(exc).__name__}: {exc}"
    return exc, ""


def _online_main_sid(main_alive: Callable[[str], bool] | None) -> str:
    """此刻代跑的在線主控 sid；空字串＝不算（無人視窗、沒有 sid、主視窗不在或量不到）。
    `main_alive` 由入口薄殼注入（判準在 `sessionctl.no_main_window`，本套件不跨套件 import）。"""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if main_alive is None or not sid or "AUTOSDD_UNATTENDED" in os.environ:
        return ""
    try:
        return sid if main_alive(sid) else ""
    except Exception:  # noqa: BLE001 - 量不到＝不算（fail-closed），不得改變案例判定
        return ""


def _stamp_main_sid(out: Outcome, started_by: str, ended_by: str) -> None:
    """long 案例通過且起跑、結束兩次都是同一個在線主控 ⇒ 寫身分證據（帳列封印保護）。"""
    if out.status != "pass" or coverage_sources.case_meta(out.case_id).get("kind") != "long":
        return
    if started_by and started_by == ended_by:
        out.evidence.append(f"{rv_coverage_ledger.main_sid_key(out.case_id)}={started_by}")
    else:
        seen = f"start={'ok' if started_by else 'no'} end={'ok' if ended_by else 'no'}"
        out.notes.append(f"MAIN-SID-ABSENT 起跑與結束未都量到活著的主視窗（{seen}）：不算代跑")


def run_case(c: Case, main_alive: Callable[[str], bool] | None = None) -> Outcome:
    key = f"{c.fn.__module__.rsplit('.', 1)[-1]}.py::{c.fn.__name__}"
    if key in interactive.UNMIGRATED:  # R217 F5：未改走互動入口的開窗案例不跑（會跳信任框）
        return Outcome(c.id, "env", f"{key} 會開互動視窗卻未經 interactive.trusted_sandbox，拒跑以免跳信任框")  # noqa: E501
    ctx = CaseContext(c.id, lease_minutes=c.lease_minutes)
    before = _take()
    started_by = _online_main_sid(main_alive)  # 起跑前查一次；結束時（下方）再查一次
    try:
        c.fn(ctx)  # 排程鎖不在這裡持有（REQ-WP-110）：短案例由 `@case` 包整案、soak 案例區段自包
        out = Outcome(c.id, "pass")
    except Exception as raised:  # noqa: BLE001 - 案例內任何例外都是失敗，不是 skip
        e, note = _primary_error(raised)
        if isinstance(e, EnvMissing):
            out = Outcome(c.id, "env", str(e) + note)
        else:
            text = str(e) if isinstance(e, AssertionError) else (
                f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}")
            out = Outcome(c.id, "fail", _with_kept(text + note, ctx))
    finally:
        try:
            residue = ctx.close()
        except Exception as exc:  # noqa: BLE001 - 收尾拋例外照樣算殘留，不得蓋掉案例判定
            residue = [f"RESIDUE cleanup {type(exc).__name__}: {exc}"]
    after = _take()  # 一定在 `ctx.close()` 之後（MU-SE-12）：案例自己清掉的東西不算洩漏
    ended_by = _online_main_sid(main_alive)
    # 身分鍵只准本檔寫：案例自己的證據字串（含裡面以「; 」接出來的片段）不得冒充
    reserved, shown = rv_coverage_ledger.MAIN_SID_PREFIX, "main_sid："
    out.evidence = [e.replace(reserved, shown) for e in ctx.evidences]
    out.notes, out.tokens = ctx.notes + residue, ctx.tokens()
    if out.status == "pass":  # REQ-WP-99／100：空殼案例與等待不足不得拿 PASS
        why = _runtime_problem(c, out.evidence)
        if why:
            out.status, out.detail = "fail", why
            out.evidence.append(why)  # 失敗原因入帳（E2E-WP-69：帳列證據欄含 assert_missing:<鍵>）
    if any(n.startswith("RESIDUE") for n in residue) and out.status == "pass":
        out.status, out.detail = "fail", "清理後仍有殘留：" + "; ".join(residue)
    if before is None or after is None:
        out.notes.append("SNAPSHOT-UNAVAILABLE 快照量不到，本案未做洩漏比對")
        _stamp_main_sid(out, started_by, ended_by)
        return out
    items = snapshot.diff(before, after, out.tokens)
    bad = snapshot.leaks(items)
    if bad:
        lines = [snapshot.fmt(i) for i in bad]
        out.status = "fail"
        out.detail = f"{LEAK_HEAD}\n" + "\n".join(lines) + (f"\n原判定：{out.detail}" if out.detail else "")  # noqa: E501
        out.notes += [f"LEAK {ln}" for ln in lines]
    elif items:
        out.notes.append(f"SNAPSHOT-NOISE n={len(items)}（不含本案字樣，真環境同時有別人在動；不判）")  # noqa: E501
    _stamp_main_sid(out, started_by, ended_by)
    return out


def _preflight() -> tuple[list[str], int | None]:
    """開頭：重放租約帳＋發現式掃描。回（要印的行, 拒跑 rc 或 None）。有撤不掉者（不含 abandoned）
    ⇒ 寫 handback＋入通知佇列、rc 2（REQ-SE-33／37）。"""
    try:
        lines, stuck = leases_discover.preflight()
    except sched.ProbeFailed as exc:
        return [f"❌ 排程查詢失敗，無法確認沒有孤兒，整批拒跑：{exc}"], 2
    if not stuck:
        return lines, None
    path = leases_discover.refusal_handback(leases.current_run_id(), stuck)
    lines.append(f"❌ 有撤不掉的孤兒，整批拒跑（{len(stuck)} 項）；handback＝{path}")
    lines += [f"   {ident}：{why}" for ident, why in stuck.items()]
    return lines, 2


def run(selection: str, cases: list[Case], *, write_ledger: bool = True, ledger_path: Path | None = None,  # noqa: E501
        skipped: list[str] | None = None,
        main_alive: Callable[[str], bool] | None = None) -> int:
    t0 = time.monotonic()
    head, refuse = _preflight()
    for ln in head:
        print(ln)
    if refuse is not None:
        print("REALVERIFY_VERDICT=fail reason=orphans n=0 fail=['orphans']")
        return refuse
    batch_before = _take()
    # REQ-QW-80：會燒額度的案例逐案開跑前問一次，牆在眼前 ⇒ 該案判 env、零 claude 行程；
    # 不燒額度的照跑（量不到放行）
    outs, wall = [], ""
    for c in cases:
        why = quota_preflight.imminent() if c.spends_quota else ""
        wall = wall or why
        outs.append(Outcome(c.id, "env", f"QUOTA-PREFLIGHT {why}") if why
                    else run_case(c, main_alive))
    # 本批結束：收帳（依帳判斷，不動別的視窗〔主人存活〕的合法排程）；含真 schtasks 案例才額外掃殘
    uses_sched = any(c.uses_sched for c in cases)
    # 收帳（寫 closed）不論案例用不用排程都要做，否則不碰排程的家族（watch／keepwarm）帳不 closed
    leaked = leases.revoke_run()
    if uses_sched:
        leaked += leases.discover_sweep(own_run_id=leases.current_run_id())
    failed = [o.case_id for o in outs if o.status == "fail"]
    envs = [o.case_id for o in outs if o.status == "env"]
    bad = []
    batch_after = _take()
    if batch_before is not None and batch_after is not None:
        items = snapshot.diff(batch_before, batch_after, [t for o in outs for t in o.tokens])
        bad = snapshot.leaks(items)
        if bad:
            failed.append("leak:" + ";".join(snapshot.fmt(i) for i in bad[:5]))
        elif items:
            print(f"note: 批次 SNAPSHOT-NOISE n={len(items)}（不含本批字樣，不判）")
    for o in outs:
        head, *rest = o.detail.splitlines() or [""]
        print(f"[{o.status.upper():4}] {o.case_id} {head}")
        for ln in rest:  # 「N 項不符」的逐項名稱在第二行起；只印首行＝失敗訊息不指名
            print(f"        detail: {ln}")
        for e in o.evidence:
            print(f"        evidence: {e}")
        for n in o.notes:
            print(f"        note: {n}")
    if leaked:
        failed.append("sched-leak:" + ",".join(leaked))
    # 成因要全部寫出（下游用 `\w+` 取字，所以用底線）：只寫一個，其餘就會被上層的重跑蓋掉
    residue = any(n.startswith("RESIDUE") for o in outs for n in o.notes)
    causes = (("leak", bad), ("sched_leak", leaked), ("residue", residue))
    reason = "".join(f" reason={word}" for word, hit in causes if hit)
    verdict = "pass" if not failed and not envs else ("env" if not failed else "fail")
    ev = [e for o in outs for e in o.evidence] + ([f"QUOTA-PREFLIGHT {wall}"] if wall else [])
    ev += [f"ENV-MISSING {','.join(envs)}"] if envs else []
    ev += [f"呼叫者={who}"] if (who := os.environ.get("REALVERIFY_CALLER")) else []
    if write_ledger and outs:
        ledger.append_row(selection, verdict, len(outs), failed + envs, ev, time.monotonic() - t0, ledger_path,  # noqa: E501
                          executed=[o.case_id for o in outs], skipped=skipped or [])
    print(f"REALVERIFY_VERDICT={'pass' if verdict == 'pass' else 'fail'}{reason} n={len(outs)} fail={failed + envs}")  # noqa: E501
    return 0 if verdict == "pass" else (1 if failed else 2)


def list_cases() -> str:
    cases = discover()
    proto = load_protocol().get("cases", {})
    lines = []
    for cid in sorted(set(cases) | set(proto)):
        c = cases.get(cid)
        meta = proto.get(cid, {})
        state = ("long" if c and c.long else "ready") if c else "planned"
        refs = ",".join(meta.get("refs", c.refs if c else ()))
        lines.append(f"{cid:8} {state:8} {meta.get('family', c.family if c else '?'):22} {refs}")
    return "\n".join(lines)


def main_run(case_id: str | None, family: str | None, all_: bool, long: bool,
             main_alive: Callable[[str], bool] | None = None) -> int:
    cases = discover()
    chosen = select(cases, case_id=case_id, family=family, all_=all_, long=long)
    if not chosen:
        print("REALVERIFY_VERDICT=fail n=0 fail=['no-case-selected']")
        return 3
    sel = case_id or (f"family={family}" if family else "all") + (" +long" if long else "")
    everything = select(cases, case_id=case_id, family=family, all_=all_, long=True)
    skipped = [f"{c.id}(long)" for c in everything if c not in chosen]  # REQ-WP-99：被篩掉者標在帳列同欄  # noqa: E501
    return run(sel, chosen, skipped=skipped, main_alive=main_alive)
