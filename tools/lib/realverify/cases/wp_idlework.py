"""wp_idlework 家族：第七類停「自認完成、積壓在、額度足」（DEF-200-706；TCS-WorkProgress r6 E2E-WP-74～77）。

事故（sid 8636385a，2026-12-07）：主控收尾自列未結項、額度 CONTINUE，卻被 Stop 保溫閘要求掛 keepwarm，
之後 7 次 `KEEPWARM_VERDICT=ping` 閒置約 6 小時。全部走真行程、不 monkeypatch 被測物、不開測試用環境變數：
真 `.claude/hooks/sessionctl_guard.py` Stop 子行程（RV-IW1／IW3）、真 `sessionctl.py keepwarm`（RV-IW2）、
真 `handoff --finalize`（RV-IW4，需真 `claude -p` 產逐字稿）；OIR 用沙盒內真 `tools/openitems.py` 立案；
額度用沙盒專屬快取（`AUTOSDD_QUOTA_CACHE_DIR`），讀數可控、絕不碰主控真快取。逐字稿為與事故同形狀的
去內容夾具（最後 assistant 上下文 196,553 token）。每案都有「同夾具、少一個條件」的負控，防恆綠。
"""  # noqa: E501

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .sessionctl_handoff import (
    fill_main_layer,
    finalize_reconciled,
    install_sessionctl,
    package_for,
    run_cli,
    sc_env,
)
from .sessionctl_park import axis, write_quota

GUARD = REPO / ".claude" / "hooks" / "sessionctl_guard.py"
SESSIONCTL = REPO / "tools" / "sessionctl.py"
OPENITEMS = REPO / "tools" / "openitems.py"
PARAMS_REL = "docs/06_quality/OpenItems_Protocol/params.json"
LEDGER_REL = "docs/06_quality/OpenItems_Event_Ledger.jsonl"
WORK_SRC = "docs/02_architecture/Root_Layout_and_Module_Placement.md#rv-iw"
POINTER = "見 75c537aa-b413-491b-87eb-44a998fdaf65_20261206T093913Z.md〈未完成〉2、4、5"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _env(sb: Sandbox, **extra: str) -> dict:
    """沙盒環境：OIR 根＝沙盒（`CLAUDE_PROJECT_DIR`）；保溫門檻下修到 1（沙盒夾具上下文遠小於真主控）。"""  # noqa: E501
    return sb.env({"CLAUDE_PROJECT_DIR": str(sb.root), "AUTOSDD_KEEPWARM_MIN_CTX_TOKENS": "1", **extra})  # noqa: E501


def _run(argv: list, sb: Sandbox, *, env: dict | None = None, stdin: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:  # noqa: E501
    return subprocess.run([str(a) for a in argv], cwd=str(sb.root), env=env or _env(sb), input=stdin,  # noqa: S603,E501
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=_NOWIN)


def _oir_setup(sb: Sandbox) -> None:
    """沙盒放協定參數（OIR 的唯一參數檔）；帳本由真 CLI 首次 `open` 建立。"""
    sb.write_file(PARAMS_REL, (REPO / PARAMS_REL).read_text(encoding="utf-8"))


def _oi(ctx: CaseContext, sb: Sandbox, *args: str, ok: bool = True) -> str:
    r = _run([sys.executable, OPENITEMS, "--root", sb.root, *args, "--by", "sid:rv-iw"], sb)
    ctx.check(not ok or r.returncode == 0, f"openitems {' '.join(args[:3])} rc={r.returncode} {r.stdout[-200:]}{r.stderr[-200:]}")  # noqa: E501
    return r.stdout


def _open_work(ctx: CaseContext, sb: Sandbox, title: str = "實作沙盒載具 RV-AS22～31") -> str:
    out = _oi(ctx, sb, "open", "--kind", "work", "--title", title, "--source", WORK_SRC, "--scope", "rv-iw")  # noqa: E501
    return out.split()[1]


def _seed(ctx: CaseContext, sb: Sandbox, *, age_min: float = 0.0) -> Path:
    """去內容逐字稿（真人提示＋帶 usage 的 assistant，上下文 196,553）；`age_min`＝整份往前推幾分鐘。"""  # noqa: E501
    t0 = datetime.now(UTC) - timedelta(minutes=age_min + 1)
    usage = {"input_tokens": 1, "cache_read_input_tokens": 196_552, "cache_creation_input_tokens": 0,  # noqa: E501
             "output_tokens": 7}
    rows = [{"type": "user", "timestamp": t0.isoformat(), "origin": {"kind": "human"},
             "message": {"role": "user", "content": "請繼續"}},
            {"type": "assistant", "timestamp": (t0 + timedelta(minutes=1)).isoformat(),
             "message": {"id": "m1", "usage": usage}}]
    path = sb.root / "projects" / f"{sb.sid}.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8", newline="\n")  # noqa: E501
    return path


def _quota(sb: Sandbox, five: float = 20.0) -> None:
    write_quota(sb, [axis("five_hour", five, 240), axis("seven_day", 13.0, 3 * 24 * 60)])


def _stop(ctx: CaseContext, sb: Sandbox, tp: Path, *, active: bool = False) -> str:
    """真 hook 子行程跑一次 Stop；回 block 的 reason（放行 ⇒ ""）。"""
    payload = {"hook_event_name": "Stop", "session_id": sb.sid, "transcript_path": str(tp),
               "stop_hook_active": active, "background_tasks": []}
    r = _run([sys.executable, GUARD], sb, stdin=json.dumps(payload))
    ctx.check(r.returncode == 0, f"Stop hook rc={r.returncode} {r.stderr[-300:]}")
    lines = [ln for ln in r.stdout.splitlines() if ln.strip().startswith("{")]
    doc = json.loads(lines[-1]) if lines else {}
    return str(doc.get("reason", "")) if doc.get("decision") == "block" else ""


def _scenario(ctx: CaseContext, *, work: bool) -> tuple[Sandbox, Path, str]:
    sb = ctx.sandbox(probe_hooks=False)
    _oir_setup(sb)
    oid = _open_work(ctx, sb) if work else ""
    _quota(sb)
    return sb, _seed(ctx, sb), oid


@case("RV-IW1", "wp_idlework", refs=("DEF-200-706", "E2E-WP-74", "E2E-WP-78", "REQ-WP-117"))
def rv_iw1(ctx: CaseContext) -> None:
    """真 Stop hook 子行程＋沙盒 OIR 有 1 項 `work`＋額度 CONTINUE ⇒ 推回「第七類停」、含該 OI id、
    不含「保溫閘」；第二次 Stop（stop_hook_active）放行。負控：同夾具、OIR 無 work ⇒ 出事故當時的「保溫閘」。"""  # noqa: E501
    sb, tp, oid = _scenario(ctx, work=True)
    reason = _stop(ctx, sb, tp)
    ctx.check(reason.startswith("🔴 第七類停") and oid in reason and "保溫閘" not in reason,
              f"修後應推第七類停（含 {oid}、無保溫閘）：{reason[:300]!r}")
    ctx.check(_stop(ctx, sb, tp, active=True) == "", "第二次 Stop（stop_hook_active）仍被推回（迴圈煞車壞了）")  # noqa: E501
    sb0, tp0, _ = _scenario(ctx, work=False)
    old = _stop(ctx, sb0, tp0)
    ctx.check(old.startswith("保溫閘") and "第七類停" not in old, f"負控（無積壓）沒重現事故形態的保溫閘：{old[:200]!r}")  # noqa: E501
    ctx.evidence(f"RV-IW1 {sb.sid[:8]} Stop 推回「第七類停」含 {oid}；無積壓負控出「保溫閘」")


@case("RV-IW2", "wp_idlework", refs=("DEF-200-706", "E2E-WP-75", "REQ-WP-118"))
def rv_iw2(ctx: CaseContext) -> None:
    """真 `sessionctl.py keepwarm`（保溫點已過）：有 work 積壓 ⇒ 末行 `KEEPWARM_VERDICT=work n=1 top=<id>`、
    rc 0、保溫帳不增；負控：同夾具無積壓 ⇒ `KEEPWARM_VERDICT=ping k=1`（事故當時的行為）。"""  # noqa: E501
    def kw(sb: Sandbox, tp: Path) -> tuple[int, str, str]:
        r = _run([sys.executable, SESSIONCTL, "keepwarm", "--sid", sb.sid, "--projects-dir", tp.parent,  # noqa: E501
                  "--min", "1", "--poll-sec", "1"], sb, timeout=150)
        last = [ln for ln in r.stdout.splitlines() if ln.startswith("KEEPWARM_VERDICT=")]
        return r.returncode, last[-1] if last else "", r.stdout[-300:]

    sb, _tp, oid = _scenario(ctx, work=True)
    tp = _seed(ctx, sb, age_min=5)  # 錨點＋1 分已過 ⇒ 立即叫醒
    rc, last, tail = kw(sb, tp)
    ctx.check(rc == 0 and last == f"KEEPWARM_VERDICT=work n=1 top={oid}", f"keepwarm rc={rc} 末行={last!r}：{tail!r}")  # noqa: E501
    ledger = sb.root / "traces" / "keepwarm" / f"{sb.sid}.json"
    pings = json.loads(ledger.read_text(encoding="utf-8")).get("pings", 0) if ledger.is_file() else 0  # noqa: E501
    ctx.check(pings == 0, f"work 判決不該計保溫（pings={pings}）")
    sb0, _tp0, _ = _scenario(ctx, work=False)
    rc0, last0, tail0 = kw(sb0, _seed(ctx, sb0, age_min=5))
    ctx.check(rc0 == 0 and last0.startswith("KEEPWARM_VERDICT=ping k=1"), f"負控（無積壓）應 ping：rc={rc0} {last0!r}：{tail0!r}")  # noqa: E501
    ctx.evidence(f"RV-IW2 {sb.sid[:8]} {last}；pings={pings}；負控 {last0}")


@case("RV-IW5", "wp_idlework", refs=("DEF-200-706", "E2E-WP-75", "REQ-WP-118"))
def rv_iw5(ctx: CaseContext) -> None:
    """真 `sessionctl.py watch` CLI（無在飛代理、保溫點已過）：有 work 積壓 ⇒ 末行
    `WATCH_VERDICT=work n=0`、rc 0；負控：同夾具無積壓 ⇒ `WATCH_VERDICT=keepwarm`（事故當時的行為）。"""  # noqa: E501
    def watch(sb: Sandbox, tp: Path) -> tuple[int, str, str]:
        r = _run([sys.executable, SESSIONCTL, "watch", "--sid", sb.sid, "--projects-dir", tp.parent,
                  "--poll-sec", "1"], sb, timeout=150)
        last = [ln for ln in r.stdout.splitlines() if ln.startswith("WATCH_VERDICT=")]
        return r.returncode, last[-1] if last else "", r.stdout[-300:]

    sb, _tp, _oid = _scenario(ctx, work=True)
    rc, last, tail = watch(sb, _seed(ctx, sb, age_min=50))  # 錨點＋45 分已過 ⇒ 立即叫醒
    ctx.check(rc == 0 and last == "WATCH_VERDICT=work n=0",
              f"watch rc={rc} 末行={last!r}：{tail!r}")
    sb0, _tp0, _ = _scenario(ctx, work=False)
    rc0, last0, tail0 = watch(sb0, _seed(ctx, sb0, age_min=50))
    ctx.check(rc0 == 0 and last0.startswith("WATCH_VERDICT=keepwarm"), f"負控應 keepwarm：rc={rc0} {last0!r}：{tail0!r}")  # noqa: E501
    ctx.evidence(f"RV-IW5 {sb.sid[:8]} {last}；負控 {last0}")


@case("RV-IW3", "wp_idlework", refs=("DEF-200-706", "E2E-WP-76", "REQ-WP-117"))
def rv_iw3(ctx: CaseContext) -> None:
    """合法停負控（不把合法的停推成工作）：①唯一 work 項 snooze 到未來 ⇒ 出保溫閘、不出第七類停；
    ②額度 five_hour 96%（非 CONTINUE）⇒ 不出第七類停；同沙盒額度回 20% ⇒ 第七類停回來（證明 hook 活著）。"""  # noqa: E501
    sb, tp, oid = _scenario(ctx, work=True)
    until = (datetime.now(UTC) + timedelta(hours=2)).astimezone().isoformat(timespec="seconds")
    _oi(ctx, sb, "snooze", oid, "--until", until, "--why", "等外部服務回覆中")
    snoozed = _stop(ctx, sb, tp)
    ctx.check(snoozed.startswith("保溫閘") and "第七類停" not in snoozed, f"snooze 中的項目被推成工作：{snoozed[:200]!r}")  # noqa: E501
    sb2, tp2, oid2 = _scenario(ctx, work=True)
    _quota(sb2, five=96.0)
    hot = _stop(ctx, sb2, tp2)
    ctx.check("第七類停" not in hot, f"額度 96% 仍叫去做事（把窗燒穿）：{hot[:200]!r}")
    _quota(sb2, five=20.0)
    back = _stop(ctx, sb2, tp2)
    ctx.check(back.startswith("🔴 第七類停") and oid2 in back, f"額度回 20% 後沒推第七類停（夾具本身壞？）：{back[:200]!r}")  # noqa: E501
    ctx.evidence(f"RV-IW3 {sb.sid[:8]} snooze 中⇒保溫閘；{sb2.sid[:8]} 96%⇒無第七類停、20%⇒有")


def _set_undone(pkg: Path, items: list[str]) -> None:
    text = pkg.read_text(encoding="utf-8")
    body = "\n".join(f"{n}. {t}" for n, t in enumerate(items, 1))
    new = re.sub(r"(## 未完成\n)(.*?)(\n\n## )", lambda m: f"{m.group(1)}{body}{m.group(3)}", text, count=1, flags=re.S)  # noqa: E501
    if new == text:
        raise AssertionError("交接包主控層找不到〈未完成〉節可替換")
    pkg.write_text(new, encoding="utf-8", newline="\n")


def _oir_opens(sb: Sandbox) -> list[dict]:
    p = sb.root / LEDGER_REL
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.is_file() else []  # noqa: E501
    return [r for r in rows if r.get("ev") == "open"]


@case("RV-IW4", "wp_idlework", refs=("DEF-200-706", "E2E-WP-77", "REQ-WP-120"))
def rv_iw4(ctx: CaseContext) -> None:
    """真 `handoff --finalize`（沙盒裝真 sessionctl＋openitems、真 `claude -p` 逐字稿）：〈未完成〉含「見前棒交接包」
    指標 ⇒ rc≠0 並指名指標、不寫封存戳，其餘兩條已自動登記（1 `work`＋1 `human(permission)`）且 id 回寫進包；
    把指標改成具體項重跑 ⇒ 通過、封存戳在，OIR 共 2 `work`＋1 `human`（前兩條不重複登記）。"""  # noqa: E501
    sb = ctx.sandbox()
    _oir_setup(sb)
    sb.write_file("tools/openitems.py", OPENITEMS.read_text(encoding="utf-8"))
    # openitems 套件匯入 realverify（evidence 讀覆蓋來源）；install_sessionctl 略過該目錄，補上
    shutil.copytree(REPO / "tools" / "lib" / "realverify", sb.root / "tools" / "lib" / "realverify",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    install_sessionctl(sb)
    r = ctx.run_claude(sb, "Reply with exactly: ok", env_extra=sc_env(sb))
    ctx.check(r.rc == 0, f"沙盒 claude -p rc={r.rc} {r.stderr[:200]}")
    rc, _out, err = run_cli(sb, "handoff", "--build", "--session-id", sb.sid)
    ctx.check(rc == 0, f"--build rc={rc} {err[:200]}")
    pkg = package_for(sb)
    fill_main_layer(pkg)
    items = [POINTER, "補完沙盒載具實作 RV-AS22～31", "〔人決:permission〕手刪被系統路徑保護的舊 worktree"]  # noqa: E501
    _set_undone(pkg, items)
    rc, out, err = run_cli(sb, "handoff", "--finalize", str(pkg))
    ctx.check(rc != 0 and "指標" in out + err, f"含指標卻通過／沒指名指標：rc={rc} {(out + err)[:300]}")  # noqa: E501
    ctx.check(not pkg.with_suffix(".sealed").exists(), "驗不過卻寫了封存戳")
    lines = [ln for ln in pkg.read_text(encoding="utf-8").splitlines() if re.match(r"\d+\. ", ln)]
    ctx.check(len(lines) == 3 and "OI-" not in lines[0] and all("OI-" in x for x in lines[1:]),
              f"id 回寫不符（指標行不得有 id、另兩條要有）：{lines}；finalize 輸出 {(out + err)[:400]}")  # noqa: E501
    opens = _oir_opens(sb)
    ctx.check(sorted((o["kind"], o.get("human_reason", "")) for o in opens) == [("human", "permission"), ("work", "")],  # noqa: E501
              f"自動登記結果不符（要 1 work＋1 human/permission）：{opens}")
    keep = [re.sub(r"^\d+\. ", "", x) for x in lines[1:]]  # 已帶 id 的兩條原樣保留
    _set_undone(pkg, ["實作沙盒載具案例 RV-AS23", *keep])
    rc, out, err = finalize_reconciled(sb, pkg)
    ctx.check(rc == 0 and pkg.with_suffix(".sealed").is_file(), f"改成具體項後 finalize rc={rc} {(out + err)[:300]}")  # noqa: E501
    kinds = sorted(o["kind"] for o in _oir_opens(sb))
    ctx.check(kinds == ["human", "work", "work"], f"重跑不該重複登記前兩條（要 human＋2 work）：{kinds}")  # noqa: E501
    ctx.evidence(f"RV-IW4 {sb.sid[:8]} 指標⇒rc≠0；自動登記 work＋human(permission)；改具體項⇒封存；OIR {kinds}")  # noqa: E501
