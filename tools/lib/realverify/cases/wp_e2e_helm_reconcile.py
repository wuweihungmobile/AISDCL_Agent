# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（OI-20261207-004；E2E-WP-70／REQ-WP-105～107）：手跑不計入覆蓋、OI 結案與覆蓋同一判準、對帳要求驅動器身分。

載具＝RV-WP68 的沙盒 repo 副本（真 `tools/`＋替身案例 RV-T-a／RV-T-b；RV-T-b 縮放成 MIN_WALL 120／DESIGNED 130 秒），
真 CLI（`realverify run`／`coverage`、`openitems open`／`close`）＋真 schtasks 觸發的 `run-driver`。"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from datetime import datetime, timedelta

from ..driver import EnvMissing
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, run
from .wp_e2e_cov import _clone, _last_row, _rv, _table, _tail
from .wp_e2e_drive import _disarm_prefix, _events_of, _prefix_tasks, _wait_events
from .wp_oir import LEDGER_REL, seed_docs

_WIN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_OWN = ("docs/06_quality/OpenItems_Event_Ledger.jsonl", "docs/06_quality/RealVerify_Result_Ledger.md", "docs/06_quality/PRD_E2E_Coverage_Table.md")


def _rescale(sb) -> None:
    """RV-WP68 的替身 long 案例是 5 秒版；本案例依 E2E-WP-70 用 MIN_WALL 120／DESIGNED 130。"""
    stub = sb.root / "tools" / "lib" / "realverify" / "cases" / "rvt_cov.py"
    text = stub.read_text(encoding="utf-8")
    for old, new in (("time.sleep(5)", "time.sleep(130)"), ('"waits_seconds", "5"', '"waits_seconds", "130"'), ('"long", 4, 5', '"long", 120, 130')):
        assert old in text, f"rvt 替身漂移：{old}"
        text = text.replace(old, new)
    stub.write_text(text, encoding="utf-8", newline="\n")
    prot = sb.root / "docs" / "06_quality" / "RealVerify_Protocol" / "coverage_params.json"
    cfg = json.loads(prot.read_text(encoding="utf-8"))
    cfg["min_wall_seconds"] = {"RV-T-b": 120}
    prot.write_text(json.dumps(cfg), encoding="utf-8")


def _git(sb, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=rv", "-c", "user.email=rv@example.invalid", *args], cwd=str(sb.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=_WIN).stdout


def _append(sb, *events: dict) -> None:
    with (sb.root / LEDGER_REL).open("a", encoding="utf-8", newline="\n") as handle:
        for row in events:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def _coverage(ctx: CaseContext, sb, step: str) -> str:
    """重產對照表、真跑 `coverage --check` 必須 rc 0，回 RV-T-b 所在列。"""
    w = _rv(sb, "coverage", "--write")
    c = _rv(sb, "coverage", "--check")
    ctx.check(c.returncode == 0, f"{step} coverage --check 應 rc 0：write={w.returncode} {_tail(c)}")
    return next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln)


def _passed(line: str) -> bool:
    return "| pass |" in line  # 子列的有效結果欄（條目列 PASS 要全部 E2E 都過）


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _open(ctx: CaseContext, sb, cli, env, case_id: str) -> str:
    before = {e["id"] for e in _rows(sb) if e["ev"] == "open"}
    o = run([*cli, "open", "--title", f"沙盒 {case_id} 列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto", "--check", json.dumps({"realverify": case_id}), "--by", "human"], cwd=sb.root, env=env, timeout=120)
    new = [e["id"] for e in _rows(sb) if e["ev"] == "open" and e["id"] not in before]
    ctx.check(o.returncode == 0 and len(new) == 1, f"立案 {case_id} 應 rc 0：rc={o.returncode} {_tail(o)}")
    return new[0]


def _rows(sb) -> list[dict]:
    p = sb.root / LEDGER_REL
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.is_file() else []


@case("RV-WP70", "workprogress", refs=("E2E-WP-70", "REQ-WP-105", "REQ-WP-106", "REQ-WP-107"), sched=True, lease_minutes=60)
def rv_wp70(ctx: CaseContext) -> None:
    """① 互動手跑 RV-T-b ＋ 手寫完整 drive（真 `drive` 產生）／start／attempt 鏈、只讓 attempt.by=human ⇒ 對照表仍非 PASS（在沙盒副本拿掉 `by` 判準即轉 PASS＝證偽 MU-WP-38）；
    ② 人工 `close` long 案例 rc≠0、訊息含「此案例只能由驅動器結案」、帳本無新 close；③ 舊 closed 項＋真 `open` 新 auto 列＋真排程 `run-driver` ⇒ PASS、start 帶 pid／proc_start、drive 帶 credential；
    另 normal 案例人工 `close` 成功；`git status` 只見三個驅動器自有路徑。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    _clone(sb)
    _rescale(sb)
    seed_docs(sb)
    prefix = f"AutoSDD_OpenItemSbx_{uuid.uuid4().hex[:8]}_"
    sb.write_file("traces/oldwin/task_prefix", prefix + "\n")
    pp = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg.update(task_prefix=prefix, stagger_minutes=0, retry_backoff_minutes=3, busy_backoff_minutes=3)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")
    _git(sb, "add", "-A")
    _git(sb, "commit", "-q", "-m", "rv baseline")
    ctx.grant_side_effects(sb, window=False)
    cli = [PY, str(sb.root / "tools" / "openitems.py"), "--root", str(sb.root), "--trace-dir", str(sb.root / "traces")]
    env = sb.env()
    try:
        # ① 手跑＋手寫事件鏈
        item = _open(ctx, sb, cli, env, "RV-T-b")
        r = _rv(sb, "run", "--case", "RV-T-b", "--long")
        row = _last_row(sb)
        ctx.check(r.returncode == 0 and row[2] == "pass" and float(row[6]) >= 120, f"①手跑 RV-T-b 應 pass 且秒數 ≥120：rc={r.returncode} {row[2]} {row[6]} {_tail(r)}")
        d = run([*cli, "drive", item], cwd=sb.root, env=env, timeout=120)
        ctx.check(d.returncode == 0 and "OPENITEMS_DRIVE=ok" in d.stdout, f"①drive 失敗：rc={d.returncode} {_tail(d)}")
        _disarm_prefix(prefix)  # 只要真 drive 事件（含 credential），不讓它自己觸發
        lines = (sb.root / LEDGER_REL).read_text(encoding="utf-8").split("\n")
        seq, drive = [(n, json.loads(ln)) for n, ln in enumerate(lines, 1) if ln.strip() and json.loads(ln)["ev"] == "drive"][-1]  # drive_seq＝drive 事件行號
        row_at = datetime.fromisoformat(row[0].replace("Z", "+00:00")).astimezone()
        who = f"driver:{drive['task']}"
        start = {"ev": "start", "id": item, "by": who, "ts": (row_at - timedelta(seconds=float(row[6]) + 5)).isoformat(timespec="seconds"), "drive_seq": seq, "pid": os.getpid(), "proc_start": _now(), "budget_minutes": 60}
        attempt = {"ev": "attempt", "id": item, "by": "human", "ts": (row_at + timedelta(seconds=1)).isoformat(timespec="seconds"), "n": 1, "result": "pass", "drive_seq": seq, "evidence": f"docs/06_quality/RealVerify_Result_Ledger.md {row[0]} RV-T-b"}
        _append(sb, start, attempt)
        line = _coverage(ctx, sb, "①")
        ctx.check(not _passed(line) and "OIR 對帳缺驅動器身分" in line, f"①attempt.by=human 應因缺驅動器身分而不算：{line}")
        judge = sb.root / "tools" / "lib" / "realverify" / "coverage_ledger.py"
        original = judge.read_text(encoding="utf-8")
        mark = "miss = _identity_problem(att, st, oir)"
        ctx.check(mark in original, "證偽注入點漂移")
        judge.write_text(original.replace(mark, 'miss = _identity_problem({**att, "by": st.get("by")}, st, oir)'), encoding="utf-8", newline="\n")
        mutated = _coverage(ctx, sb, "①證偽")
        judge.write_text(original, encoding="utf-8", newline="\n")
        ctx.check(_passed(mutated), f"①證偽失敗：拿掉 by 判準應轉 PASS（否則①的非 PASS 另有原因）：{mutated}")
        ev(ctx, "handwritten_not_counted", "attempt.by=human ⇒ 非 PASS；沙盒副本拿掉 by 判準 ⇒ PASS（MU-WP-38 可轉紅）")
        # ② 人工 close long 案例被拒
        closes = sum(1 for e in _rows(sb) if e["ev"] == "close")
        c = run([*cli, "close", item, "--by", "human"], cwd=sb.root, env=env, timeout=120)
        ctx.check(c.returncode != 0 and "此案例只能由驅動器結案" in c.stdout + c.stderr, f"②人工 close 應被拒：rc={c.returncode} {_tail(c)}")
        ctx.check(sum(1 for e in _rows(sb) if e["ev"] == "close") == closes, "②被拒的 close 不得寫帳本")
        ev(ctx, "manual_close_rejected", f"rc={c.returncode} {_tail(c)[:120]}")
        # ③ 舊 closed 項＋新列＋真排程
        old = _open(ctx, sb, cli, env, "RV-T-b")
        _append(sb, {"ev": "close", "id": old, "by": "human", "ts": _now(), "evidence": "rv 預置舊手跑結案"})
        fresh = _open(ctx, sb, cli, env, "RV-T-b")
        ctx.check(old != fresh and not [e for e in _events_of(sb, fresh) if e["ev"] == "close"], "③新項不得因舊帳而結案")
        d = run([*cli, "drive", fresh], cwd=sb.root, env=env, timeout=120)
        ctx.check(d.returncode == 0 and "OPENITEMS_DRIVE=ok" in d.stdout, f"③drive 失敗：rc={d.returncode} {_tail(d)}")
        evs = _wait_events(sb, fresh, lambda e: any(x["ev"] in ("close", "escalate") for x in e) or any(x["ev"] == "attempt" for x in e), timeout_s=700)
        att = [e for e in evs if e["ev"] == "attempt"]
        if att and att[-1].get("result") == "deferred":
            raise EnvMissing(f"③驅動器讓路：{att[-1].get('reason')} {att[-1].get('detail')}")
        evs = _wait_events(sb, fresh, lambda e: any(x["ev"] == "close" for x in e), timeout_s=60)
        ctx.check(any(x["ev"] == "close" for x in evs), f"③真排程應結案：{[(e['ev'], e.get('result'), e.get('evidence', '')[:100]) for e in evs]}")
        start3 = [e for e in evs if e["ev"] == "start"][-1]
        drive3 = [e for e in evs if e["ev"] == "drive"][-1]
        ctx.check(bool(start3.get("pid")) and bool(start3.get("proc_start")) and bool(drive3.get("credential")), f"③start 要 pid／proc_start、drive 要 credential：{start3} {drive3}")
        line = _coverage(ctx, sb, "③")
        ctx.check(_passed(line), f"③對照表 RV-T-b 應 PASS：{line}")
        ev(ctx, "driver_close_counted", f"pid={start3['pid']} credential={drive3['credential']}；對照表 PASS")
        normal = _open(ctx, sb, cli, env, "RV-T-a")
        rn = _rv(sb, "run", "--case", "RV-T-a")
        cn = run([*cli, "close", normal, "--by", "human"], cwd=sb.root, env=env, timeout=120)
        ctx.check(rn.returncode == 0 and cn.returncode == 0, f"normal 案例人工 close 應成功：run={rn.returncode} close={cn.returncode} {_tail(cn)}")
        _coverage(ctx, sb, "normal")
        dirty = [ln[3:].strip().strip('"') for ln in _git(sb, "status", "--porcelain", "--untracked-files=all").splitlines()]
        stray = [p for p in dirty if p not in _OWN and not p.startswith(("traces/", "qcache/")) and "__pycache__/" not in p]  # pyc 在真 repo 由 .gitignore 擋
        ctx.check(not stray, f"git status 出現驅動器自有路徑以外的變動：{stray[:8]}")
        ev(ctx, "normal_manual_close_ok", f"normal 案例人工 close rc 0；git 變動 ⊆ 三個自有路徑（{len(dirty)} 列）")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left and not _prefix_tasks(prefix), f"前綴 {prefix} 殘留排程：{left}")


rv_wp70.CARRIER, rv_wp70.ASSERTS = "S＋R", ("handwritten_not_counted", "manual_close_rejected", "driver_close_counted", "normal_manual_close_ok")
