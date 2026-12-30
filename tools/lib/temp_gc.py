"""既有測試暫存殘渣的定期回收（掌舵者 2026-12-23：清掉沒在用的、別亂刪）。

只回收同時滿足四條的項目，任一條量不到就保留：
  ① 名稱是本專案的前綴接 `mkdtemp` 的 8 碼亂數（清單見 `PREFIXES`），且是真目錄（非連結）；
  ② 樹內最新 mtime 超過 24 小時；
  ③ 沒有任何行程的指令列提到它（列舉不到行程＝全部保留）；
  ④ 沒有行程站在裡面或開著裡面的檔（Windows：改名失敗即是；POSIX：`lsof`／`/proc`）。
其餘（不認得的名稱、檔案、連結）一律不動、只計數。預設只列不刪，`--apply` 才刪。

全套 runner 每次開跑前回收一次（`run_root_unittests.main`），兩平台的 nightly 都經它。
手動：`python tools/lib/temp_gc.py [--apply]`。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import link_safe_remove
import sandbox_scope
import temp_roots

MAX_AGE_SECONDS = 24 * 3600

#: 寧可漏收不可誤收：只列本 repo 測試／驗證載具自己取的名字。realverify 沙盒根有租約帳，
#: 由 `realverify.py sweep` 管，這裡不碰。
PREFIXES = (
    temp_roots.SCOPE_PREFIX, "suite_tmp_", *sandbox_scope.NAME_PREFIXES, "ap_world_",
    "ap_push_", "ap_e2e_",
    "ap_ci_trace_", "ap_ci_oi_", "ap_ci_home_", "pp_dispatcher_", "pc_dispatcher_",
    "net_ratchet_repo_", "coe_test_", "rv_ci_backoff_", "rv_ci_redguard_", "rv_ci_board_",
    "crossref_test_",
    "autopilot_ci_failures_", "ap_ci_preflight_", "autosdd_git_template_", "autosdd_probe_",
    "autosdd_realverify_probe_", "autosdd_schtasks_", "autosdd_spawnwatch_",
    "engine_resume_job_sim_", "openitems_drive_e2e_", "realverify_leases_e2e_", "rv_wp73_sync_",
    "rv_ap_mg01_",
    "two_project_fanout_", "wakechain_e2e_",
    "ap_ci_failures_", "autosdd_rvprobe_",  # 2026-12-26 改名前的舊前綴：只認殘留
)
#: 測試暫存改落小區（2026-12-24）之前直接建在系統暫存的名字：只認殘留（OI-20261223-022）。前綴短、
#: 像人會取的名字，所以尾碼要帶數字或底線才算亂數（`si_scope_analysis` 不是我們的）。
OLD_PREFIXES = ("aps-", "qw_smoke_", "si_bt_", "si_ev_", "si_p2c_", "si_p2e_", "si_p2s_",
                "si_p2v_", "si_p3c_", "si_p4_", "si_p5g_", "si_p7m_", "si_p7p_", "si_scope_")
_NAME = re.compile(
    "^(?:(?:" + "|".join(map(re.escape, PREFIXES)) + ")"
    r"(?:\d+_|[0-9a-f]{8}_|ct(?:\d\d)?_|watch_[a-z]+_)?"
    r"[a-z0-9_]{8}(?:-remote\.git)?"
    "|(?:" + "|".join(map(re.escape, OLD_PREFIXES)) + r")(?=[a-z]*[0-9_])[a-z0-9_]{8})$")

_WINDOWS_CMDLINES = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                     "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }")


def scan_roots() -> list[Path]:
    """要掃的根：設定的暫存根與系統暫存（兩者相同時只掃一次）。"""
    system = [Path(tempfile.gettempdir())]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        system.append(Path(os.environ["LOCALAPPDATA"]) / "Temp")
    found: dict[str, Path] = {}
    for root in (temp_roots.configured_tmp_root(), *system):
        if root.is_dir():
            found.setdefault(os.path.normcase(str(root.resolve())), root)
    return list(found.values())


def process_evidence() -> str | None:
    """全部行程的指令列（POSIX 另含開啟中的檔與 cwd）接成一段字串；量不到回 `None`。"""
    if sys.platform == "win32":
        commands = [["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                     _WINDOWS_CMDLINES]]
    else:
        commands = [["ps", "-axo", "command="], ["lsof", "-n", "-P", "-Fn"]]
    parts: list[str] = []
    for argv in commands:
        try:
            res = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                                 timeout=120)
        except (OSError, subprocess.SubprocessError):
            return None
        if not res.stdout.strip():  # lsof 常因無權限的行程回非 0，以有沒有輸出為準
            return None
        parts.append(res.stdout)
    return "\n".join(parts)


def _newest_mtime(root: Path) -> float:
    """樹內最新 mtime（不走進連結）；讀不到任何一處就拋 `OSError`（＝量不到，保留）。"""
    newest = os.lstat(root).st_mtime
    stack = [str(root)]
    while stack:
        with os.scandir(stack.pop()) as it:
            for entry in it:
                newest = max(newest, entry.stat(follow_symlinks=False).st_mtime)
                if entry.is_dir(follow_symlinks=False) and not link_safe_remove.is_link(entry.path):
                    stack.append(entry.path)
    return newest


def _remove(path: Path) -> str:
    """改名（仍符合前綴，中斷了下次還認得）再刪；回空字串＝刪掉了，否則是保留原因。"""
    doomed = path.with_name(f"{temp_roots.SCOPE_PREFIX}0_{os.urandom(4).hex()}")
    try:
        os.rename(path, doomed)  # Windows：有行程站在裡面或開著檔就改不了名
    except OSError:
        return "in_use"
    try:
        link_safe_remove.rmtree(doomed)
    except OSError:
        return "delete_failed"
    return "delete_failed" if doomed.exists() else ""


def reclaim(roots: Iterable[Path] | None = None, *, apply: bool = False,
            now: float | None = None,
            evidence: Callable[[], str | None] = process_evidence) -> dict:
    """回 `{removed: [路徑], kept: {原因: 數}, unknown: 數}`；不帶 apply 時 removed＝會刪的。"""
    report: dict = {"removed": [], "kept": {}, "unknown": 0}
    cutoff = (time.time() if now is None else now) - MAX_AGE_SECONDS
    stale: list[Path] = []

    def keep(reason: str) -> None:
        report["kept"][reason] = report["kept"].get(reason, 0) + 1

    for root in scan_roots() if roots is None else roots:
        try:
            entries = sorted(Path(root).iterdir())
        except OSError:
            keep("root_unreadable")
            continue
        for path in entries:
            if not _NAME.match(path.name) or link_safe_remove.is_link(path) or not path.is_dir():
                report["unknown"] += 1
                continue
            try:
                fresh = _newest_mtime(path) > cutoff
            except OSError:
                keep("unreadable")
                continue
            if fresh:
                keep("recent")
            else:
                stale.append(path)
    if not stale:
        return report
    seen = evidence()
    for path in stale:
        if seen is None:
            keep("processes_unmeasured")
        elif path.name in seen:
            keep("in_use")
        elif not apply:
            report["removed"].append(str(path))
        else:
            reason = _remove(path)
            if reason:
                keep(reason)
            else:
                report["removed"].append(str(path))
    return report


def summary(report: dict, *, apply: bool) -> str:
    verb = "已回收" if apply else "可回收（未刪）"
    kept = " ".join(f"{k}={v}" for k, v in sorted(report["kept"].items())) or "0"
    return (f"[temp_gc] {verb} {len(report['removed'])} 個；保留 {kept}；"
            f"不認得不動 {report['unknown']} 個")


def reclaim_before_suite() -> None:
    """全套開跑前的回收：出聲一行、任何故障只警告（回收器壞掉不得讓全套跑不起來）。
    已在圍籬或測試行程小區內（測試自己呼叫 runner）不回收。"""
    if temp_roots.in_test_sandbox():
        return
    try:
        print(summary(reclaim(apply=True), apply=True))
    except Exception as exc:  # noqa: BLE001
        print(f"[temp_gc] ⚠️  回收未執行：{exc!r}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="temp_gc", description="回收過期的測試暫存")
    ap.add_argument("--apply", action="store_true", help="真的刪；預設只列不刪")
    args = ap.parse_args(argv)
    report = reclaim(apply=args.apply)
    for path in report["removed"]:
        print(path)
    print(summary(report, apply=args.apply))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import _stdio_utf8  # noqa: F401, I001  # stdout／stderr 強制 UTF-8

    sys.exit(main())
