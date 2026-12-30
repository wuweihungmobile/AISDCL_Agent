"""`tools/openitems.py` 的動詞實作（A1：open／close／convert／retire／list／check／scan）。

入口檔只分派；判準與輸出格式在這裡。rc：0＝已執行；1＝`check`／`close` 的檢查不成立（帳本不變）；
2＝輸入不合 schema／範圍／證據（帳本不變）；3＝環境（params.json 讀不到等）。
`--root` 指向含 `docs/06_quality/` 的根（預設＝本 repo；沙盒 E2E 與單元測試用，真行程照常跑）。
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from lib import endurance_env

from . import (
    backlog,
    drive,
    driver_run,
    evidence,
    helm,
    liveness,
    scan,
    schedcache,
    throttle,
    verbs_ci,
)
from . import fold as fold_mod
from . import ledger as oi_ledger
from . import params as oi_params
from .fold import fold

sched_isolation = drive.sched_isolation  # 同一個模組物件（tools/lib 的 sys.path 由 drive 備妥）
_REPO = Path(__file__).resolve().parents[3]
_ENV_RC = 3
_DRIVE_RC = 4  # 排程沒有成立（載具缺／憑證空）：帳本不變


def _by(raw: str | None) -> str:
    if raw:
        return raw
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    return f"sid:{sid}" if sid else "human"


def _find(events: list[dict], params: dict, item_id: str) -> dict:
    item = fold(events, params, datetime.now().astimezone()).items.get(item_id)
    if item is None:
        raise oi_ledger.Reject([f"找不到 {item_id}"])
    return item


def _live(item: dict) -> dict:
    if item["state"] in ("closed", "retired"):
        raise oi_ledger.Reject([f"{item['id']} 已是 {item['state']}，不可再操作"])
    return item


def _json_arg(raw: str | None, name: str):
    try:
        return json.loads(raw) if raw else None
    except ValueError as exc:
        raise oi_ledger.Reject([f"--{name} 不是合法 JSON"]) from exc


def _do_open(a, params, now) -> list[dict]:
    check = _json_arg(a.check, "check")
    a.open_verdict = ""  # CI 項專用末行（冪等：同 (sha, branch) 已有未結項 ⇒ exists、不寫帳）

    def make(events: list[dict]) -> list[dict]:
        if oi_ledger.ci_spec_ok(check) and (
                hit := verbs_ci.existing_item(fold(events, params, now).items.values(), check)):
            a.open_verdict = f"OPEN_VERDICT=exists id={hit}"
            return []
        ev = {"ev": "open", "id": oi_ledger.next_id(events), "by": _by(a.by), "title": a.title,
              "source": a.source, "scope": a.scope, "kind": a.kind}
        for key, val in (("check", check), ("due", a.due), ("why_not_auto", a.why_not_auto),
                         ("human_reason", a.human_reason),
                         ("category", getattr(a, "category", None)),
                         ("brief", getattr(a, "brief", None)),
                         ("failed_tests", _json_arg(getattr(a, "failed_tests", None),
                                                    "failed-tests"))):
            if val is not None:
                ev[key] = val
        return [ev]
    written = oi_ledger.append(a.root, make)
    if written and oi_ledger.is_ci_check(check):
        a.open_verdict = f"OPEN_VERDICT=opened id={written[0]['id']}"
    return written


def _do_close(a, params, now) -> list[dict]:
    def make(events: list[dict]) -> list[dict]:
        item = _live(_find(events, params, a.id))
        by = _by(a.by)
        if fold_mod.is_ci(item):
            ok, proof = verbs_ci.close_proof(item, a.by, a.root, now)
            if not ok:
                raise _CheckFailed(proof)
            by = verbs_ci.CHECK_CLOSE_BY
        elif item["kind"] in ("human", "k1"):
            if a.by != "human":
                raise oi_ledger.Reject([f"{item['kind']} 項目只能 --by human 結案"])
            ok, why = evidence.human_proof(a.evidence or "", a.projects_dir)
            if not ok:
                raise oi_ledger.Reject([why])
            proof = why
        elif item["kind"] == "work":  # 無 check：結案證據＝commit SHA／帳列／檔案座標（人讀）
            if len((a.evidence or "").strip()) < oi_ledger.WHY_MIN_CHARS:
                raise oi_ledger.Reject([f"work 結案須 --evidence（≥{oi_ledger.WHY_MIN_CHARS} 字："
                                        "commit SHA、帳列或檔案座標）"])
            proof = a.evidence.strip()
        else:
            case = (item.get("check") or {}).get("realverify")
            kind = evidence.case_kind(case) if case else "normal"
            if kind in ("soak", "observe"):  # long 交給 judge：在線主控代跑或驅動器對帳才算
                raise oi_ledger.Reject([f"{case} 是 {kind} 案例："
                                        "此案例只能由驅動器結案（手跑不計入覆蓋）"])
            ok, proof = evidence.run_check(item, a.root, now)
            if not ok:
                raise _CheckFailed(proof)
            proof = a.evidence or proof
        return [{"ev": "close", "id": a.id, "by": by, "evidence": proof}]
    return oi_ledger.append(a.root, make)


class _CheckFailed(Exception):
    pass


def _do_convert(a, params, now) -> list[dict]:
    def make(events: list[dict]) -> list[dict]:
        item = _live(_find(events, params, a.id))
        verbs_ci.refuse_if_ci(item, "convert")
        ev = {"ev": "convert", "id": a.id, "by": _by(a.by), "kind": a.kind, "why": a.why}
        if a.human_reason is not None:
            ev["human_reason"] = a.human_reason
        check, due = _json_arg(a.check, "check"), a.due
        if check is not None:
            ev["check"] = check
        if due is not None:
            ev["due"] = due
        if a.kind in ("auto", "observe") and not (check or item["check"]):
            raise oi_ledger.Reject([f"轉成 {a.kind} 必須給 --check（原項目沒有）"])
        if a.kind == "observe" and not (due or item["due"]):
            raise oi_ledger.Reject(["轉成 observe 必須給 --due"])
        if a.kind == "human" and len((a.why or "").strip()) < oi_ledger.WHY_MIN_CHARS:
            raise oi_ledger.Reject([f"轉成 human 的 --why 至少 {oi_ledger.WHY_MIN_CHARS} 字"])
        return [ev]
    return oi_ledger.append(a.root, make)


def _do_retire(a, params, now) -> list[dict]:
    def make(events: list[dict]) -> list[dict]:
        verbs_ci.refuse_if_ci(_live(_find(events, params, a.id)), "retire")
        return [{"ev": "retire", "id": a.id, "by": _by(a.by), "why": a.why, "basis": a.basis}]
    return oi_ledger.append(a.root, make)


def _work_item(events: list[dict], params: dict, item_id: str) -> None:
    item = _live(_find(events, params, item_id))
    if item["kind"] != "work" and not fold_mod.is_ci(item):  # CI 項紅了也進 backlog，要能 claim
        raise oi_ledger.Reject([f"{item_id} 是 {item['kind']}，snooze／claim 只用於 work／CI 項"])


def _do_snooze(a, params, now) -> list[dict]:
    """有期限暫緩（至多 SNOOZE_MAX_DAYS）：「現在不可做」的唯一記錄，過期自動回到可做。"""
    def make(events: list[dict]) -> list[dict]:
        _work_item(events, params, a.id)
        return [{"ev": "snooze", "id": a.id, "by": _by(a.by), "until": a.until, "why": a.why}]
    return oi_ledger.append(a.root, make)


def _do_claim(a, params, now) -> list[dict]:
    """宣告本 session 在做這項：他 session 的可做清單在 CLAIM_TTL_MIN 內排除它。"""
    def make(events: list[dict]) -> list[dict]:
        _work_item(events, params, a.id)
        return [{"ev": "claim", "id": a.id, "by": _by(a.by)}]
    return oi_ledger.append(a.root, make)


def _waited_windows(events: list[dict], item_id: str) -> int:
    """資訊欄：這列因 window_cap 排隊過幾個窗（DES §3.3 末；不作閘門）。"""
    return sum(1 for e in events if e["id"] == item_id and e["ev"] == "attempt"
               and e.get("reason") == "window_cap")


def _do_list(a, params, now) -> int:
    events, bad = oi_ledger.read_events(oi_params.ledger_path(a.root))
    if a.verify and schedcache.refresh(params, schedcache.select_backend(), now) is None:
        sys.stderr.write("list --verify：排程列舉量不到（依帳本判定，不覆蓋舊快取）\n")
    folded = fold(events, params, now, sched_exists=schedcache.exists_fn(params, now),
                  run_alive=liveness.default_run_alive(now))
    rows = [i for i in folded.items.values() if i["undriven"] or not a.undriven]
    if a.json:
        sys.stdout.write(json.dumps(rows, ensure_ascii=False, default=str, indent=1) + "\n")
    else:
        for i in rows:
            flag = f" undriven({i['undriven_reason']})" if i["undriven"] else ""
            queued = _waited_windows(events, i["id"])
            wait = f" queued_windows={queued}" if queued else ""
            head = f"{i['id']}  {i['state']:<9} {i['kind']:<7} {i['title']}"
            sys.stdout.write(f"{head}{flag}{wait}\n")
    sys.stdout.write(f"OPENITEMS_LIST total={len(folded.items)} "
                     f"undriven={len(folded.undriven())} bad={bad} orphans={folded.orphans}\n")
    return 0


def _do_check(a, params, now) -> int:
    events, bad = oi_ledger.read_events(oi_params.ledger_path(a.root))
    if not a.id:  # 無 --id＝帳本體檢
        # 資訊欄：舊 human 列沒有 human_reason（相容讀，不判失敗）；新立案已強制
        missing = sum(1 for i in fold(events, params, now).items.values()
                      if i["kind"] == "human" and i["state"] not in ("closed", "retired")
                      and i["human_reason"] not in oi_ledger.HUMAN_REASONS)
        sys.stdout.write(f"OPENITEMS_CHECK bad={bad} human_reason_missing={missing}\n")
        return 0 if bad == 0 else 1
    item = fold(events, params, now).items.get(a.id)
    if item is None:
        sys.stderr.write(f"找不到 {a.id}\n")
        return 2
    if item["state"] == "closed":
        sys.stdout.write(f"OPENITEMS_CHECK id={a.id} result=closed\n")
        return 0
    if a.run and "realverify" in (item.get("check") or {}):
        now = _run_case(item["check"]["realverify"])  # 只產帳列；通過與否仍由下面讀帳判
    ok, why = evidence.run_check(item, a.root, now)
    sys.stdout.write(f"OPENITEMS_CHECK id={a.id} result={'pass' if ok else 'fail'} {why}\n")
    return 0 if ok else 1


def _run_case(case: str) -> datetime:
    """`check --run`：realverify 項目的驗收要先真跑案例才有帳列可判（舵手引擎的 evaluator 用）。"""
    long = ["--long"] if evidence.case_kind(case) in ("long", "soak") else []
    subprocess.run([throttle.console_python(), str(_REPO / "tools" / "realverify.py"), "run",
                    "--case", case, *long], cwd=str(_REPO), check=False)
    return datetime.now().astimezone()


def _do_drive(a, params, now) -> int:
    at = oi_ledger.parse_ts(a.at) if a.at else None
    if a.at and at is None:
        sys.stderr.write("--at 必須是帶 offset 的 ISO 時間\n")
        return 2
    try:
        ev = drive.drive_item(a.root, params, a.id, backend=schedcache.select_backend(), now=now,
                              by=_by(a.by), at=at)
    except oi_ledger.Reject as exc:
        sys.stderr.write("拒收（帳本未變動）：" + "；".join(exc.problems) + "\n")
        return 2
    except drive.DriveRefused as exc:  # 副作用隔離拒絕登記：理由已由 register_gate 印出並落痕跡
        return exc.rc
    except drive.DriveFailed as exc:
        sys.stderr.write(f"驅動器沒有掛上（帳本未變動）：{exc}\n")
        return _DRIVE_RC
    sys.stdout.write(f"drive {a.id} task={ev['task']} at={ev['at']}\n"
                     f"OPENITEMS_DRIVE=ok id={a.id} credential={ev['credential']}\n")
    return 0


def _do_kick(a, params, now) -> int:
    """排隊項重排到 now＋grace（DES §5.6；含讓路用盡升級項的 requeue，DES §6.6）。

    判決只看末行、一律 rc 0（失敗＝`kick=failed`）。"""
    try:
        n = drive.kick(a.root, params, backend=schedcache.select_backend(), now=now,
                       by=_by(a.by))
    except (drive.DriveFailed, oi_ledger.Reject) as exc:  # DriveRefused 是 DriveFailed 的子類
        sys.stderr.write(f"kick 沒有成功（已寫入的重排保留）：{exc}\n")
        sys.stdout.write("OPENITEMS_KICK=failed kick=failed\n")
        return 0
    sys.stdout.write(f"OPENITEMS_KICK=ok kick=ok n={n}\n")
    return 0


def _do_run_driver(a, params, now) -> int:
    deps = driver_run.Deps(backend=schedcache.select_backend())
    # DES S3 到點首判（REQ-SE-14）：沙盒租約過期／主人已死／家已刪 ⇒ 不執行案例、自拆排程、落痕跡
    if (refused := sched_isolation.tick_gate(a.root, "openitems.run_driver", a.task,
                                             sched_isolation.jsonl_trace())) is not None:
        if a.task and deps.backend is not None:
            deps.backend.unregister(a.task)
        return refused
    if Path(a.root).resolve() == _REPO:  # stale-pass 只對真 repo 有意義（沙盒根沒有案例 SOURCES）
        deps.stale = functools.partial(drive.stale_pass, derived=False)  # 自動觸發只認手寫宣告
    line = driver_run.run_driver(a.root, params, a.id, a.task, deps)
    if sys.stdout is not None:  # pythonw（排程載具）沒有 stdout；判決已寫進帳本與 driver log
        sys.stdout.write(line + "\n")
    return 0


def _do_scan(a, params, now) -> int:
    if a.stale_pass:
        for new_id in drive.stale_pass(a.root, params, now):
            sys.stdout.write(f"stale-pass 開列 {new_id}\n")
        return 0
    hits = scan.scan(a.root, params)
    for h in hits:
        sys.stdout.write(f"{'mapped  ' if h.mapped else 'UNMAPPED'} {h.path}:{h.line}: {h.text}\n")
    sys.stdout.write(scan.summary_line(hits) + "\n")
    return 0


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="openitems", description="未結項登記簿 OIR")
    ap.add_argument("--root", type=Path, default=_REPO, help="根目錄（預設本 repo）")
    ap.add_argument("--trace-dir", dest="trace_dir", help="覆寫 AUTOSDD_TRACE_DIR")
    sub = ap.add_subparsers(dest="verb", required=True)
    o = sub.add_parser("open", help="立案")
    for flag in ("title", "source", "scope"):
        o.add_argument(f"--{flag}", required=True)
    o.add_argument("--kind", required=True)
    o.add_argument("--check", help='JSON：{"realverify":"RV-x"} 或 {"argv":[…],"pass":"rc0"}')
    o.add_argument("--due")
    o.add_argument("--category", help="CI 項成因類別（七值，見 ledger.CI_CATEGORIES）")
    o.add_argument("--brief", help="CI 項任務書的絕對路徑")
    o.add_argument("--failed-tests", dest="failed_tests", help="JSON 字串陣列（至多 10 筆）")
    o.add_argument("--why-not-auto", dest="why_not_auto")
    o.add_argument("--human-reason", dest="human_reason",
                   help="kind=human 必填：" + "｜".join(oi_ledger.HUMAN_REASONS))
    c = sub.add_parser("close", help="結案")
    c.add_argument("id")
    c.add_argument("--evidence")
    c.add_argument("--projects-dir", type=Path, dest="projects_dir")
    v = sub.add_parser("convert", help="改型")
    v.add_argument("id")
    v.add_argument("--kind", required=True)
    v.add_argument("--why", required=True)
    v.add_argument("--check")
    v.add_argument("--due")
    v.add_argument("--human-reason", dest="human_reason")
    sz = sub.add_parser("snooze", help="work 項有期限暫緩（現在不可做的唯一記錄）")
    sz.add_argument("id")
    sz.add_argument("--until", required=True, help="帶 offset 的 ISO 時間，至多 7 天")
    sz.add_argument("--why", required=True)
    cl = sub.add_parser("claim", help="宣告本 session 正在做這個 work 項（防多視窗搶同一項）")
    cl.add_argument("id")
    bl = sub.add_parser("backlog", help="可自主做的積壓清單（末行 OPENITEMS_BACKLOG=）")
    bl.add_argument("--json", action="store_true")
    bl.add_argument("--sid", help="排除他 session 的有效 claim（預設取 CLAUDE_CODE_SESSION_ID）")
    sw = sub.add_parser("sweep-ci", help="對未結 CI 項各驗一次，綠者結案（末行 SWEEP_CI_VERDICT=）")
    sw.add_argument("--sha", help="只掃此 40 碼 SHA 的 CI 項")
    sw.add_argument("--branch", default="main")
    r = sub.add_parser("retire", help="依設計不做")
    r.add_argument("id")
    r.add_argument("--why", required=True)
    r.add_argument("--basis", required=True)
    for p in (o, c, v, r, sz, cl):
        p.add_argument("--by", help="human｜sid:<id>｜driver:<名>（預設取 CLAUDE_CODE_SESSION_ID）")
    ls = sub.add_parser("list", help="列出現態")
    ls.add_argument("--undriven", action="store_true")
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--verify", action="store_true", help="先做一次批次排程列舉並刷新快取")
    ck = sub.add_parser("check", help="評估 check（--id）或帳本體檢")
    ck.add_argument("--id")
    ck.add_argument("--run", action="store_true", help="realverify 項目先真跑案例再判")
    sc = sub.add_parser("scan", help="掃待驗標記是否帶 OI id（唯讀）；--stale-pass 才會開列")
    sc.add_argument("--stale-pass", action="store_true", dest="stale_pass")
    dv = sub.add_parser("drive", help="替 auto／observe 項目掛一次性排程驅動器（回讀憑證）")
    dv.add_argument("id")
    dv.add_argument("--at", help="期望觸發時刻（帶 offset 的 ISO；預設現在＋2 分，observe＝due）")
    dv.add_argument("--by")
    kk = sub.add_parser("kick", help="排隊中的 deferred(interactive／quota) 項重排到 now＋15 分")
    kk.add_argument("--by")
    sub.add_parser("helm-check", help="無人舵手（AutoClaude 引擎）前置檢查；缺件 rc 2")
    sub.add_parser("helm-status", help="翻預設資格（DRY_RUN 一次＋連續 3 次真跑成功）")
    rd = sub.add_parser("run-driver", help="（排程呼叫）執行一次驅動器")
    rd.add_argument("id")
    rd.add_argument("--task", help="觸發本次執行的排程工作名（用完即刪）")
    return ap


_WRITERS = {"open": _do_open, "close": _do_close, "convert": _do_convert, "retire": _do_retire,
            "snooze": _do_snooze, "claim": _do_claim}
_READERS = {"list": _do_list, "check": _do_check, "scan": _do_scan, "drive": _do_drive,
            "kick": _do_kick, "run-driver": _do_run_driver, "backlog": backlog.do_backlog,
            "sweep-ci": verbs_ci.do_sweep_ci, "helm-check": helm.do_helm_check,
            "helm-status": helm.do_helm_status}


def main(argv: list[str] | None = None) -> int:
    # DES S3 REQ-SE-22：入口最先套用 `--job-env`（排程 job 不繼承登記者環境，居所靠它過邊界）
    a = _parser().parse_args(endurance_env.apply_job_env_or_exit(
        list(sys.argv[1:] if argv is None else argv)))
    a.root = Path(a.root)
    if a.trace_dir:
        os.environ["AUTOSDD_TRACE_DIR"] = a.trace_dir
    now = datetime.now().astimezone()
    try:
        params = oi_params.load(a.root)
    except oi_params.ParamError as exc:
        sys.stderr.write(f"{exc}\n")
        return _ENV_RC
    if a.verb in _READERS:
        return _READERS[a.verb](a, params, now)
    try:
        written = _WRITERS[a.verb](a, params, now)
    except oi_ledger.Reject as exc:
        sys.stderr.write("拒收（帳本未變動）：" + "；".join(exc.problems) + "\n")
        return 2
    except _CheckFailed as exc:
        sys.stderr.write(f"check 不成立，未結案：{exc}\n")
        return 1
    for ev in written:
        sys.stdout.write(f"{ev['ev']} {ev['id']}\n")
    if getattr(a, "open_verdict", ""):
        sys.stdout.write(a.open_verdict + "\n")
    return 0
