# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族雜項：RV-OI1（OIR 必敗夾具）、RV-UI1（畫面可見，互動視窗類）、RV-WP22（待驗標記鎖真行程）、
RV-WP09（sandbox 清理＋孤兒 sweep）。全部不開互動視窗、不花額度、不碰真 `~/.claude.json` 與真排程。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import REPO, SANDBOX_PREFIX, Sandbox, kept_dir, projects_dir, slug_of
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, run

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ───────────────────────────── RV-OI1：OIR 必敗夾具 ─────────────────────────────
@case("RV-OI1", "workprogress", refs=())  # role=fixture（cases.json）：夾具不是任何 E2E 的載具，refs 必為空（REQ-WP-103）
def rv_oi1(ctx: CaseContext) -> None:
    """OIR 驅動器 E2E 的「必敗」夾具（`role=fixture`）：外層案例 RV-WP04／46（與期 B 的 RV-WP33）在沙盒 OIR 的 auto 列指向它。
    只在驅動器環境（驅動器一律注入 `AUTOSDD_UNATTENDED=1`）執行時敗；其他情形判 ENV——
    絕不 PASS：PASS 會讓人誤以為「必敗夾具」有一筆綠色帳列可引。"""
    if not os.environ.get("AUTOSDD_UNATTENDED"):
        raise EnvMissing("RV-OI1 是 OIR 驅動器 E2E 的必敗夾具，不在驅動器環境（AUTOSDD_UNATTENDED）下不執行；一般執行不得算綠")
    ctx.check(False, "RV-OI1 必敗夾具：驅動器 E2E 要的就是這個失敗（E2E-WP-04：第 1 次 fail＋新 drive；第 2 次 escalated）")


# ───────────────────────────── RV-UI1：畫面可見（互動視窗類）─────────────────────────────
_OCR_PROBE = (
    "$ErrorActionPreference='Stop'; "
    "[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; "
    "$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
    "if($null -eq $e){ 'NONE' } else { 'OK ' + $e.RecognizerLanguage.LanguageTag }"
)


# 沙盒 Stop hook：第一次 Stop 推回（decision=block＋systemMessage），第二次（stop_hook_active）放行並寫痕跡。
# 字樣刻意用純 ASCII 大寫單字：OCR 對空白與中文標點不穩，比對前一律壓成小寫英數。不含單獨的大寫 I（傳統主控台字型下讀不穩）。
_UI1_HOOK_REL = ".claude/rv_ui1_stop_hook.py"
_UI1_PUSH_TOKEN = "rvscreenguardstoppushback"
_UI1_SYS_TOKEN = "rvscreenguardsystemmessage"
_UI1_HOOK_SRC = '''\
import json, sys, time
from pathlib import Path
d = json.loads(sys.stdin.read() or "{}")
active = bool(d.get("stop_hook_active"))
out = {"decision": "allow"} if active else {"decision": "block"}
with (Path(__file__).resolve().parent.parent / "ui1_stop_hook.jsonl").open("a", encoding="utf-8", newline="\\n") as f:
    f.write(json.dumps({"ts": time.time(), "decision": out["decision"]}) + "\\n")
if not active:
    out["reason"] = "RV SCREEN GUARD STOP PUSHBACK: reply once more with exactly RV_UI1_AGAIN before stopping"
    out["systemMessage"] = "RV SCREEN GUARD SYSTEM MESSAGE: stop hook pushed back"
    print(json.dumps(out))
'''


@case("RV-UI1", "workprogress", refs=("E2E-WP-61", "REQ-WP-91", "V-SS4", "V-PK4", "V5", "V-W2", "V-C2", "V-F1"))
def rv_ui1(ctx: CaseContext) -> None:
    """畫面可見：沙盒互動視窗觸發 Stop 推回與 `systemMessage`，PrintWindow 擷圖＋Windows.Media.Ocr 比對守衛字樣。
    互動視窗只准經 `interactive.trusted_sandbox`（宿主未受信任＝拒絕開窗＝ENV，不得跳信任框，也不得代寫 `~/.claude.json`）；
    OCR 元件不可用也是 ENV（TCS REQ-WP-91：不算綠）。沙盒 Stop hook 第一次推回（reason）並帶 systemMessage，第二次放行；
    視窗走完兩次後以 `ui_capture` 擷取新出現的頂層視窗並 OCR，兩段守衛字樣各須讀到一次，截圖存 `kept_dir()`。"""
    from .. import interactive, ui_capture  # noqa: PLC0415

    if os.name != "nt":
        raise EnvMissing("RV-UI1 的擷圖＋OCR 載具只在 Windows（PrintWindow／Windows.Media.Ocr）")
    r = run(["powershell.exe", "-NoProfile", "-Command", _OCR_PROBE], cwd=REPO, env=dict(os.environ), timeout=60)
    if r.returncode != 0 or not r.stdout.strip().startswith("OK"):
        raise EnvMissing(f"Windows.Media.Ocr 不可用（rc={r.returncode} out={r.stdout.strip()[:80]!r} err={r.stderr.strip()[:120]!r}）⇒ 不算綠")
    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)  # 宿主未信任 ⇒ NotTrusted(EnvMissing)，不開窗
    ctx.grant_side_effects(sb, window=True)
    sb.write_file(_UI1_HOOK_REL, _UI1_HOOK_SRC)
    sb.add_hook("Stop", sb.root / _UI1_HOOK_REL)
    work = Path(tempfile.mkdtemp(prefix=f"{SANDBOX_PREFIX}ui1_capture_"))
    shot_dir = kept_dir() / f"RV-UI1_{time.strftime('%Y%m%dT%H%M%S')}"
    shot_dir.mkdir(parents=True, exist_ok=True)
    try:
        # 要擷圖做 OCR，最小化畫不出內容：照樣最小化開（不搶焦點），再不啟用地還原到最底層
        proc = interactive.open_window(sb, ["--model", "haiku", "Reply with exactly: RV_UI1_OK"])
        mine: dict = {}
        for _ in range(15):
            mine = {h: w for h, w in ui_capture.list_windows(work).items()
                    if w["pid"] == proc.pid and w["cls"] == "ConsoleWindowClass"}
            if mine:
                break
            time.sleep(1)
        ctx.check(bool(mine), f"開窗後找不到本案視窗（pid={proc.pid}）")
        hwnd = next(iter(mine))
        ctx.evidence(f"本案視窗：{mine}")
        ui_capture.restore_behind(hwnd, work)
        shown = ui_capture.list_windows(work)[hwnd]
        ctx.check(not shown["foreground"] and not shown["iconic"],
                  f"RV-UI1 視窗不得搶焦點、也不得最小化（要擷圖）：{shown}")
        ev(ctx, "window_not_focused", f"pid={proc.pid} foreground=False，已放到最底層")
        log = sb.root / "ui1_stop_hook.jsonl"
        deadline = time.time() + 180
        rows: list[dict] = []
        while time.time() < deadline:
            if log.is_file():
                rows = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if len(rows) >= 2:
                break
            time.sleep(3)
        ctx.check(len(rows) >= 2 and rows[0].get("decision") == "block" and rows[1].get("decision") == "allow",
                  f"Stop hook 沒走完「推回→放行」兩次（rows={rows}）；視窗沒進到第二次 Stop")
        time.sleep(4)  # 讓終端把兩次 Stop 的畫面渲染完
        texts: list[str] = []
        got_push = got_sys = False
        for n in range(1, 4):
            png = shot_dir / f"rv_ui1_{n}.png"
            ui_capture.screenshot(hwnd, png, work)
            squeezed = re.sub(r"[^a-z0-9]", "", ui_capture.ocr_text(png, work).lower())
            texts.append(squeezed)
            got_push = got_push or _UI1_PUSH_TOKEN in squeezed
            got_sys = got_sys or _UI1_SYS_TOKEN in squeezed
            if got_push and got_sys:
                break
            time.sleep(3)
        ctx.check(got_push, f"OCR 沒讀到 Stop 推回字樣 {_UI1_PUSH_TOKEN}（截圖＝{shot_dir}；OCR 尾段={texts[-1][-200:]!r}）")
        ctx.check(got_sys, f"OCR 沒讀到 systemMessage 字樣 {_UI1_SYS_TOKEN}（截圖＝{shot_dir}）")
        ev(ctx, "ocr_stop_pushback", _UI1_PUSH_TOKEN)
        ev(ctx, "ocr_system_message", _UI1_SYS_TOKEN)
        ev(ctx, "screenshot_dir", shot_dir)
    finally:
        shutil.rmtree(work, ignore_errors=True)


rv_ui1.CARRIER, rv_ui1.ASSERTS = "S＋R", ("ocr_stop_pushback", "ocr_system_message", "screenshot_dir")


# ───────────────────────────── RV-WP22：待驗標記鎖的真行程 E2E ─────────────────────────────
@case("RV-WP22", "workprogress", refs=("E2E-WP-22", "REQ-WP-23"))
def rv_wp22(ctx: CaseContext) -> None:
    """沙盒 git repo 提交含待驗標記且無 OI id 的 md，子行程真跑 `tools/tests/test_openitems_marker_lock.py`
    （以 `OPENITEMS_LOCK_ROOT` 指向沙盒）：紅並指名 `docs/x.md:2`；補 id 重提交後綠。測試檔的真行程類本身就是這個
    E2E；本案例以 runner 身分再跑一次並核對輸出（不依賴 unittest 回報的字樣以外的東西）。"""
    r = run([PY, str(REPO / "tools" / "tests" / "test_openitems_marker_lock.py"), "MarkerLockRealProcessTest", "-v"],
            cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=240)
    out = r.stdout + r.stderr
    ctx.check(r.returncode == 0, f"標記鎖真行程測試 rc={r.returncode}\n{out[-600:]}")
    ctx.check(re.search(r"Ran 1 test", out) is not None and "OK" in out.splitlines()[-1], f"輸出不是 Ran 1 test／OK：{out[-300:]}")
    ev(ctx, "lock_red_then_green", "沙盒 git repo：無 id 標記 ⇒ 子行程鎖 rc≠0 且指名 docs/x.md:2；補 id 重提交 ⇒ rc 0（Ran 1 test／OK）")


# ───────────────────────────── RV-WP09：沙盒清理＋孤兒 sweep ─────────────────────────────
_SWEEP_SCRIPT = r"""
import json, sys
from pathlib import Path
repo = Path(sys.argv[1]); projects = Path(sys.argv[2]); sessions = Path(sys.argv[3]); tmp = Path(sys.argv[4])
sys.path.insert(0, str(repo / "tools")); sys.path.insert(0, str(repo / "tools" / "lib"))
from lib.realverify import sandbox
res = sandbox.sweep_orphans(projects=projects, sessions=sessions, tmp_root=tmp)
print(json.dumps({"removed": sorted(res["removed"]), "kept": sorted(n for n, _ in res["kept"])}))
"""


@case("RV-WP09", "workprogress", refs=("E2E-WP-09", "REQ-WP-44"))
def rv_wp09(ctx: CaseContext) -> None:
    """① 真沙盒（`Sandbox.create`）＋在真 `~/.claude/projects/<沙盒根 slug>` 放一份逐字稿，`cleanup()` 後沙盒根與該
    slug 目錄都不在（RV 家族結束後不留孤兒的機制）；② 在拋棄式 projects／sessions／tmp 夾具放 2 個孤兒 slug 目錄與 1 個
    「登記檔 cwd 指向」的目錄，子行程真跑 `sweep_orphans`：刪 2 留 1。真機現存孤兒的清除（E2E-WP-09 末句）是破壞性動作，
    由掌舵者同意後 `realverify sweep` 執行，不在本案例範圍。"""
    # ① 沙盒清理
    sb = Sandbox.create(probe_hook=False)
    ctx.sandboxes.append(sb)  # 案例中途失敗也由 runner 清
    slug_dir = projects_dir() / slug_of(sb.root)
    slug_dir.mkdir(parents=True, exist_ok=True)
    (slug_dir / f"{sb.sid}.jsonl").write_text('{"type":"user"}\n', encoding="utf-8", newline="\n")
    ctx.check(slug_dir.is_dir() and sb.root.is_dir(), "夾具沒建起來")
    notes = sb.cleanup()
    ctx.check(not [n for n in notes if n.startswith("RESIDUE")], f"cleanup 回報殘留：{notes}")
    ctx.check(not sb.root.exists() and not slug_dir.exists(), f"cleanup 後沙盒根或 slug 目錄仍在：{sb.root.exists()} {slug_dir.exists()}")
    # ② sweep 夾具（全在拋棄式目錄，不碰真 projects）
    base = Path(tempfile.mkdtemp(prefix=f"{SANDBOX_PREFIX}sweep_"))
    try:
        projects, sessions, tmp = base / "projects", base / "sessions", base / "tmp"
        for d in (projects, sessions, tmp):
            d.mkdir()
        homes = [tmp / f"AutoSDD_RealVerify_sbx_{n}" for n in ("orphanaa", "orphanbb", "aliveccc")]
        orphan1, orphan2, alive = (slug_of(h) for h in homes)
        for name in (orphan1, orphan2, alive):
            (projects / name).mkdir()
            (projects / name / f"{uuid.uuid4()}.jsonl").write_text("{}\n", encoding="utf-8", newline="\n")
        (projects / "C--other-project").mkdir()  # 非沙盒前綴：絕不碰
        # 登記檔：cwd 的 slug＝alive 目錄名（有行程在用）；沙盒根 aliveccc 本身不存在，只靠登記檔保住
        (sessions / "99999.json").write_text(json.dumps({"pid": 99999, "cwd": str(homes[2])}), encoding="utf-8", newline="\n")
        r = run([PY, "-I", "-c", _SWEEP_SCRIPT, str(REPO), str(projects), str(sessions), str(tmp)], cwd=REPO, env={**os.environ, "PYTHONUTF8": "1"}, timeout=120)
        ctx.check(r.returncode == 0, f"sweep 子行程 rc={r.returncode} {r.stderr[-400:]}")
        got = json.loads(r.stdout.strip().splitlines()[-1])
        ctx.check(got["removed"] == sorted([orphan1, orphan2]), f"應刪 2 個孤兒：{got}")
        ctx.check(alive in got["kept"] and not (projects / orphan1).exists() and not (projects / orphan2).exists()
                  and (projects / alive).is_dir() and (projects / "C--other-project").is_dir(), f"留／刪結果不對：{got}")
        ev(ctx, "sandbox_cleanup", "Sandbox.cleanup 後沙盒根與其 slug 逐字稿目錄皆不存在")
        ev(ctx, "sweep_two_of_three", f"sweep 刪 2（{got['removed']}）留 1（{[k for k in got['kept'] if k == alive]}）；非沙盒前綴目錄不動")
    finally:
        import shutil  # noqa: PLC0415

        shutil.rmtree(base, ignore_errors=True)
        time.sleep(0)
        _ = sys


#: 證據時效（REQ-WP-125）用的受測產品檔：import／CLI 字串推不到才手寫。刻意不叫 `SOURCES`：那個名字會讓 `run-driver` 自動開列（含燒額度家族）。
rv_oi1.FRESHNESS_SOURCES = ("tools/lib/openitems/driver_run.py",)
rv_ui1.FRESHNESS_SOURCES = ("tools/lib/realverify/interactive.py", "tools/lib/realverify/ui_capture.py")
rv_wp09.FRESHNESS_SOURCES = ("tools/lib/realverify/sandbox.py",)
rv_wp22.FRESHNESS_SOURCES = ("tools/tests/test_openitems_marker_lock.py",)
