# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（WP-E1 覆蓋率機制的 E2E）：RV-WP51（母體／CI 鎖）、RV-WP67（R217 結案判準）、RV-WP68（帳列執行案例＋OIR 對帳）、
RV-WP69（空殼案例防線）。68／69 在沙盒 repo 副本（含真 `tools/`）真跑 `realverify run`；副本只加三個替身案例（`rvt_cov.py`），
母體／案例登記／參數檔是副本自己的。不碰真帳本。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import uuid

from lib.proc_tree import popen_into

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .prd_px_lib import ev
from .quotawall_park_window import MainWindows
from .sessionctl_park import PY, run
from .wp_oir import LEDGER_REL, seed_docs

_PRD = "AutoClaude_Token_監控與喚醒機制_PRD_v2.1.md"
_TCS = "TCS-WorkProgress-20261119.md"
_STUB = '''"""替身案例（只存在於沙盒副本）：RV-T-a 一般、RV-T-b long、RV-T-shell 少寫一個斷言鍵（旗標檔出現才補寫）。"""
import time

from ..sandbox import REPO
from . import case
from .prd_px_lib import ev


@case("RV-T-a", "rvt")
def t_a(ctx):
    ev(ctx, "k", "1")


t_a.ASSERTS, t_a.CARRIER = ("k",), "R"


@case("RV-T-b", "rvt", long=True)
def t_b(ctx):
    (REPO / "traces").mkdir(exist_ok=True)
    (REPO / "traces" / "tb.started").write_text("1", encoding="utf-8")
    time.sleep(60)
    ev(ctx, "waits_seconds", "60")


t_b.KIND, t_b.MIN_WALL_SECONDS, t_b.DESIGNED_WAIT_SECONDS = "long", 54, 60
t_b.ASSERTS, t_b.CARRIER = ("waits_seconds",), "R"
t_b.SPENDS_CLAUDE_TOKENS = t_b.NEEDS_QUIET_WINDOW = False  # 零 token、只碰沙盒：驅動器照跑不交回主控（R-4.5.17-7）


@case("RV-T-shell", "rvt_shell")
def t_shell(ctx):
    ev(ctx, "seen", "1")
    if (REPO / "count.flag").is_file():
        ev(ctx, "count", "2")


t_shell.ASSERTS, t_shell.CARRIER = ("seen", "count"), "R"
'''


def _tail(p) -> str:
    out = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip()]
    return out[-1][:240] if out else ""


def _env(sid: str | None = None) -> dict:
    """沙盒 `realverify` 的環境：外層的 session 身分一律拿掉（否則沙盒跑法會沾到真主控、被算成代跑）；給 `sid` 才是「這個互動視窗在跑」。"""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "AUTOSDD_UNATTENDED")}
    env["PYTHONUTF8"] = "1"
    if sid:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    return env


def _rv(sb, *args: str, timeout: int = 280, sid: str | None = None):
    return run([PY, str(sb.root / "tools" / "realverify.py"), *args], cwd=sb.root, env=_env(sid), timeout=timeout)


def _run_tb_window_closed_midway(ctx: CaseContext, sb) -> int:
    """替身主視窗在起跑時活著、RV-T-b 跑到一半關掉；回 `realverify run` 的 rc。"""
    started = sb.root / "traces" / "tb.started"
    started.unlink(missing_ok=True)
    log = sb.root / "traces" / "tb_midway.log"
    with log.open("wb") as out:
        with MainWindows() as wins:
            wins.open(sb)
            proc = popen_into(sb.procs, [PY, str(sb.root / "tools" / "realverify.py"), "run", "--case", "RV-T-b", "--long"], cwd=str(sb.root),
                              env=_env(sb.sid), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = time.monotonic() + 180
            while not started.is_file() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.5)
            ctx.check(started.is_file() and proc.poll() is None, "中途關視窗：RV-T-b 應已起跑且尚未結束")
        return proc.wait(timeout=280)


def _clone(sb, *, population: list[dict] | None = None) -> None:
    """沙盒＝repo 副本：真 `tools/`（不含 tests／probe）＋替身案例＋副本自己的母體／案例登記／參數檔／TCS 替身。"""
    shutil.copytree(REPO / "tools", sb.root / "tools", ignore=shutil.ignore_patterns("__pycache__", "tests", "*.pyc"), dirs_exist_ok=True)
    shutil.copytree(REPO / ".claude" / "hooks", sb.root / ".claude" / "hooks", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), dirs_exist_ok=True)  # openitems.drive 讀 hook 常數
    sb.write_file("tools/lib/realverify/cases/rvt_cov.py", _STUB)
    # 額度表替身（只在副本）：驅動器讀 `--pace`，真額度帶偏高就讓路（那是 E2E-WP-03 的內容），本案例要驗的是帳列／對照表
    thr = sb.root / "tools" / "lib" / "openitems" / "throttle.py"
    text = thr.read_text(encoding="utf-8")
    head = 'def read_pace(now: datetime) -> Pace:\n'
    assert head in text, "throttle.read_pace 簽名漂移，額度表替身要跟著改"
    thr.write_text(text.replace(head, head + '    return Pace(True, 3, {"five_hour": "ok", "seven_day": "ok"}, 200.0)  # 沙盒替身\n', 1), encoding="utf-8", newline="\n")
    prot = "docs/06_quality/RealVerify_Protocol"
    ids = ["RV-T-a", "RV-T-b", "RV-T-shell"]
    sb.write_file(f"{prot}/prd_population.json", json.dumps({"entries": population or [{"id": "X1", "prd": "§X1", "class": "normal", "e2e": ids[:2], "why": "w"}]}))
    sb.write_file(f"{prot}/cases.json", json.dumps({"cases": {i: {"family": "rvt", "refs": []} for i in ids}}))
    sb.write_file(f"{prot}/coverage_params.json", json.dumps({"whitelist": {}, "pass_debt": ["X1"], "min_wall_seconds": {"RV-T-b": 54}}))
    sb.write_file(f"docs/03_testing/contracts/{_TCS}", "# stub\n")


def _last_row(sb) -> list[str]:
    p = sb.root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
    rows = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("| 20")]
    return [c.strip() for c in re.split(r"(?<!\\)\|", rows[-1].strip().strip("|"))]


def _table(sb) -> str:
    return (sb.root / "docs" / "06_quality" / "PRD_E2E_Coverage_Table.md").read_text(encoding="utf-8")


def _lock(sb, name: str, root) -> tuple[int, str]:
    p = run([PY, "-m", "unittest", f"test_realverify_prd_coverage.Locks.{name}"], cwd=REPO / "tools" / "tests",
            env={**os.environ, "PYTHONUTF8": "1", "RV_COVERAGE_ROOT": str(root)}, timeout=200)
    return p.returncode, p.stdout + p.stderr


@case("RV-WP51", "workprogress", refs=("E2E-WP-51", "REQ-WP-80", "REQ-WP-81", "REQ-WP-82", "REQ-WP-83", "REQ-WP-84", "REQ-WP-86"))
def rv_wp51(ctx: CaseContext) -> None:
    """真 repo `coverage --check` rc 0；沙盒複製 PRD／TCS／母體加一列 §16.6 新列（母體不動）以沙盒為根真跑鎖測試 ⇒ 紅並指名該列；
    再把母體一條 `e2e` 清空 ⇒ 紅並指名；`coverage --write` 兩次輸出逐位元組相同。"""
    sb = ctx.sandbox(probe_hooks=False)
    p = run([PY, str(REPO / "tools" / "realverify.py"), "coverage", "--check"], cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=200)
    ctx.check(p.returncode == 0 and "COVERAGE_CHECK=ok" in p.stdout, f"真 repo coverage --check 應 rc 0：rc={p.returncode} {_tail(p)}")
    for rel in ("docs/01_requirements", "docs/03_testing/contracts", "docs/06_quality/RealVerify_Protocol"):
        shutil.copytree(REPO / rel, sb.root / rel)
    for f in ("PRD_E2E_Coverage_Table.md", "RealVerify_Result_Ledger.md", "OpenItems_Event_Ledger.jsonl"):
        shutil.copyfile(REPO / "docs" / "06_quality" / f, sb.root / "docs" / "06_quality" / f)
    rc0, _ = _lock(sb, "test_a_every_source_entry_has_a_population_row", sb.root)
    ctx.check(rc0 == 0, "對照組：沙盒原樣複本的 test_a 應綠")
    prd = sb.root / "docs" / "01_requirements" / _PRD
    lines = prd.read_text(encoding="utf-8").splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("| 2026-10-14 |"))
    lines.insert(at + 1, "| 2026-12-31 | E2E51 新列 | ✅ | 依據＝測試 |")
    prd.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rc1, out1 = _lock(sb, "test_a_every_source_entry_has_a_population_row", sb.root)
    ctx.check(rc1 != 0 and "§16.6 2026-12-31" in out1, f"新列應讓鎖紅並指名：rc={rc1} {out1[-300:]}")
    pop = sb.root / "docs/06_quality/RealVerify_Protocol/prd_population.json"
    data = json.loads(pop.read_text(encoding="utf-8"))
    data["entries"][0]["e2e"] = []
    pop.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rc2, out2 = _lock(sb, "test_b_c_population_schema_and_whitelist", sb.root)
    ctx.check(rc2 != 0 and "A01：normal 條目的 e2e 為空" in out2, f"清空 e2e 應紅並指名：rc={rc2} {out2[-300:]}")
    table = REPO / "docs" / "06_quality" / "PRD_E2E_Coverage_Table.md"
    before = table.read_bytes()
    argv = [PY, str(REPO / "tools" / "realverify.py"), "coverage", "--write"]
    env = {**os.environ, "PYTHONUTF8": "1"}
    run(argv, cwd=REPO, env=env, timeout=200)
    first = table.read_bytes()
    run(argv, cwd=REPO, env=env, timeout=200)
    ctx.check(first == table.read_bytes() and first == before, "coverage --write 兩次應逐位元組相同且與已提交產物相同")
    ev(ctx, "lock_names_new_row", f"真 repo --check rc 0；沙盒新列 §16.6 2026-12-31 ⇒ 鎖紅 rc={rc1}、清空 A01 e2e ⇒ 紅 rc={rc2}；--write 兩次逐位元組相同")


rv_wp51.CARRIER, rv_wp51.ASSERTS = "R", ("lock_names_new_row",)


@case("RV-WP67", "workprogress", refs=("E2E-WP-67", "REQ-WP-85"))
def rv_wp67(ctx: CaseContext) -> None:
    """真 repo：`python tools/realverify.py coverage --require-pass` rc 0；`PRD_E2E_Coverage_Table.md` 未覆蓋 0、未 PASS 0、待核對 0、例外條數＝白名單條數。
    R217 結案判準：在 PASS 債清空之前這個案例必然 fail（那正是它的用途——結案前不得有綠燈）。"""
    p = run([PY, str(REPO / "tools" / "realverify.py"), "coverage", "--require-pass"], cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=200)
    ctx.check(p.returncode == 0, f"--require-pass 應 rc 0：rc={p.returncode} {_tail(p)}")
    head = next((ln for ln in _table_head().splitlines() if ln.startswith("條目")), "")
    ctx.check("未覆蓋 0" in head and "未 PASS 0" in head and "待核對 0" in head,
              f"對照表應未覆蓋 0、未 PASS 0、待核對 0：{head}")
    exc = sorted(re.findall(r"例外\((?:decision_retired|human)\)", _table_head(full=True)))
    white = json.loads((REPO / "docs/06_quality/RealVerify_Protocol/coverage_params.json").read_text(encoding="utf-8"))["whitelist"]
    ctx.check(len(exc) == len(white), f"例外應恰為白名單的 {len(white)} 條：{len(exc)}")
    ev(ctx, "require_pass_rc0", f"{_tail(p)}；{head}")


rv_wp67.CARRIER, rv_wp67.ASSERTS = "R", ("require_pass_rc0",)


def _table_head(full: bool = False) -> str:
    text = (REPO / "docs" / "06_quality" / "PRD_E2E_Coverage_Table.md").read_text(encoding="utf-8")
    return text if full else "\n".join(text.splitlines()[:12])


@case("RV-WP69", "workprogress", refs=("E2E-WP-69", "REQ-WP-100"))
def rv_wp69(ctx: CaseContext) -> None:
    """沙盒副本的替身案例 RV-T-shell 宣告 `ASSERTS=("seen","count")` 但只寫 `seen`：真跑 `realverify run --case RV-T-shell` ⇒ rc 1、
    帳列 fail、失敗案例含 RV-T-shell、證據含 `assert_missing:count`；補旗標讓它寫 `count` 重跑 ⇒ rc 0、證據欄含 `seen=`、`count=`。"""
    sb = ctx.sandbox(probe_hooks=False)
    _clone(sb)
    r1 = _rv(sb, "run", "--case", "RV-T-shell")
    row1 = _last_row(sb)
    ctx.check(r1.returncode == 1 and row1[2] == "fail" and "RV-T-shell" in row1[4] and "assert_missing:count" in row1[5],
              f"第一次應 rc 1、帳列 fail、失敗案例含 RV-T-shell、證據含 assert_missing:count：rc={r1.returncode} {row1[2:6]} {_tail(r1)}")
    sb.write_file("count.flag", "1\n")
    r2 = _rv(sb, "run", "--case", "RV-T-shell")
    row2 = _last_row(sb)
    ctx.check(r2.returncode == 0 and row2[2] == "pass" and "seen=1" in row2[5] and "count=2" in row2[5], f"第二次應 rc 0、pass、證據含 seen=／count=：rc={r2.returncode} {row2[2:6]} {_tail(r2)}")
    ev(ctx, "shell_case_blocked_then_passes", f"第一次 rc={r1.returncode} 帳列 {row1[2]} 證據 {row1[5][:80]}；第二次 rc={r2.returncode} 證據 {row2[5][:80]}")


rv_wp69.CARRIER, rv_wp69.ASSERTS = "R", ("shell_case_blocked_then_passes",)


@case("RV-WP68", "workprogress", refs=("E2E-WP-68", "REQ-WP-99", "REQ-WP-102", "REQ-WP-82"), sched=True)
def rv_wp68(ctx: CaseContext) -> None:
    """沙盒副本（真 `tools/`＋替身家族 rvt：一般案例 RV-T-a、long 案例 RV-T-b〔MIN_WALL 4 秒、DESIGNED 5 秒〕）：
    ①真跑 `run --family rvt`（不帶 --long）⇒ 第 8 欄＝`RV-T-a；略過：RV-T-b(long)`、對照表 RV-T-b 無有效帳列；
    ②沒有活著的主視窗時直接 `run --case RV-T-b --long`（無 OIR）⇒ 秒數 ≥54 但對照表仍非 PASS（OIR 無對應 attempt、無 main_sid）；
    ②b 放活著的替身主視窗、sid 指到它再跑 ⇒ 帳列帶 `main_sid:RV-T-b=<sid>`、對照表 pass（R-4.5.17-7 在線主控代跑）；
    ②c 跑到一半關掉替身 ⇒ 帳列沒有 main_sid、對照表回到非 PASS；
    ③沙盒 OIR 立一列 auto 指向 RV-T-b、真 `drive`（沙盒前綴真排程）後真 `run-driver` 跑完 ⇒ 對照表 X1＝PASS；①② 表是快速版 ⇒ `coverage --check` 只報「未套用」一項，③ 驅動器完整重產後 rc 0。
    劃界：③ 用手動呼叫 `run-driver`（與 RV-WP24 等同法），排程自行觸發由 RV-WP02 覆蓋；時間縮短是替身案例的固定參數。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    from .wp_e2e_drive import _disarm_prefix  # noqa: PLC0415

    sb = ctx.sandbox(probe_hooks=False)
    _clone(sb)
    seed_docs(sb)
    prefix = f"AutoSDD_OpenItemSbx_{uuid.uuid4().hex[:8]}_"
    sb.write_file("traces/oldwin/task_prefix", prefix + "\n")
    pp = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg.update(task_prefix=prefix, stagger_minutes=0, retry_backoff_minutes=3, busy_backoff_minutes=3)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")
    # 完整重產（證據時效）要讀 git 歷史：沒有任何 commit 的沙盒 `git log` rc 128，③ 的驅動器重產會拋錯
    for args in (["add", "-A"], ["commit", "-q", "-m", "rv baseline"]):
        g = run(["git", "-c", "user.name=rv", "-c", "user.email=rv@example.invalid", *args], cwd=sb.root, env=sb.env(), timeout=120)
        ctx.check(g.returncode == 0, f"沙盒基線 commit 失敗：{_tail(g)}")

    def check_ok(step: str, *, quick: bool = True) -> None:
        c = _rv(sb, "coverage", "--check")  # 快速版只准差在「未套用」（OI-20261224-005）
        ok = (c.returncode == 1 and "problems=1" in c.stdout and "未套用" in c.stdout) if quick else c.returncode == 0
        ctx.check(ok, f"{step} coverage --check（quick={quick}）不符：rc={c.returncode} {c.stdout[-600:]}")

    try:
        r1 = _rv(sb, "run", "--family", "rvt")
        row = _last_row(sb)
        ctx.check(r1.returncode == 0 and row[7] == "RV-T-a；略過：RV-T-b(long)", f"①第 8 欄應為 `RV-T-a；略過：RV-T-b(long)`：rc={r1.returncode} {row[7]!r} {_tail(r1)}")
        ctx.check("無有效帳列" in next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln), "①對照表 RV-T-b 應無有效帳列")
        check_ok("①")
        r2 = _rv(sb, "run", "--case", "RV-T-b", "--long")
        row = _last_row(sb)
        ctx.check(r2.returncode == 0 and float(row[6]) >= 54, f"②帳列秒數應 ≥54：rc={r2.returncode} {row[6]} {_tail(r2)}")
        ctx.check("OIR 無對應" in next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln), "②對照表 RV-T-b 應因無 OIR 對帳而非 PASS")
        check_ok("②")
        with MainWindows() as wins:
            wins.open(sb)
            rm = _rv(sb, "run", "--case", "RV-T-b", "--long", sid=sb.sid)
        row, line = _last_row(sb), next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln)
        counted = f"main_sid:RV-T-b={sb.sid}"
        ctx.check(rm.returncode == 0 and counted in row[5] and "| pass |" in line, f"②b 在線主控代跑應算 pass：rc={rm.returncode} {row[5]!r} {line} {_tail(rm)}")
        check_ok("②b")
        rc_mid = _run_tb_window_closed_midway(ctx, sb)
        row, line = _last_row(sb), next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln)
        ctx.check(rc_mid == 0 and "main_sid:" not in row[5] and "| pass |" not in line and "main_sid:RV-T-b" in line, f"②c 中途關掉主視窗應不算：rc={rc_mid} {row[5]!r} {line}")
        check_ok("②c")
        ctx.grant_side_effects(sb, window=False)  # drive 註冊沙盒前綴排程需要租約（預設拒絕，案例明示授與）
        cli = [PY, str(sb.root / "tools" / "openitems.py"), "--root", str(sb.root), "--trace-dir", str(sb.root / "traces")]
        env = sb.env()
        o = run([*cli, "open", "--title", "沙盒 long 列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto", "--check", '{"realverify":"RV-T-b"}', "--by", "human"], cwd=sb.root, env=env, timeout=120)
        m = re.search(r"(OI-\d{8}-\d{3})", o.stdout + o.stderr)
        ctx.check(o.returncode == 0 and m is not None, f"③立案失敗：rc={o.returncode} {_tail(o)}")
        d = run([*cli, "drive", m[1]], cwd=sb.root, env=env, timeout=120)
        ctx.check(d.returncode == 0 and "OPENITEMS_DRIVE=ok" in d.stdout, f"③drive 失敗：rc={d.returncode} {_tail(d)}")
        rows = [json.loads(ln) for ln in (sb.root / LEDGER_REL).read_text(encoding="utf-8").splitlines() if ln.strip()]
        task = [r for r in rows if r["ev"] == "drive" and r["id"] == m[1]][-1]["task"]
        rd = run([*cli, "run-driver", m[1], "--task", task], cwd=sb.root, env=env, timeout=300)
        last = _tail(rd)
        if "OPENITEMS_DRIVER=deferred" in last:
            raise EnvMissing(f"③驅動器讓路（額度或視窗忙）：{last}")
        ctx.check(rd.returncode == 0 and "OPENITEMS_DRIVER=pass" in last, f"③run-driver 應 pass：rc={rd.returncode} {last}")
        ctx.check("coverage=failed" not in rd.stdout + rd.stderr, f"③驅動器重產對照表失敗：{last} {rd.stdout[-600:]} {rd.stderr[-600:]}")
        check_ok("③", quick=False)
        line = next(ln for ln in _table(sb).splitlines() if "RV-T-b" in ln)
        ctx.check("| PASS |" in _table(sb) and "pass" in line, f"③對照表應 PASS：{line}")
        ev(ctx, "executed_column_and_oir_reconcile", f"①第 8 欄 RV-T-a；略過：RV-T-b(long)；②無主視窗且無 OIR 非 PASS；②b 替身主視窗代跑 pass；②c 中途關掉非 PASS；③{last}、對照表 RV-T-b＝pass")
    finally:
        left = _disarm_prefix(prefix)
        ctx.check(not left, f"沙盒前綴排程殘留：{left}")


rv_wp68.CARRIER, rv_wp68.ASSERTS = "R", ("executed_column_and_oir_reconcile",)
