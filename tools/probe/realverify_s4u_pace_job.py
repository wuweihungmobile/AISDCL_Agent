"""RV-WP71 排程工作本體：在 S4U（或互動基準）行程內跑「無人行程量額度」的整條鏈，結果全落檔。

單一檔案兩種身分：排程器以 S4U 起它（pythonw、無 std handle），案例也以互動身分直接起同一支當基準，
兩邊跑的是**同一份碼、同一份 spec**，差別只有身分。這不是產品排程入口而是驗證載具的固定裝置：
不接 `crashguard`（那是產品 tick 的重排／告警／交接機制，載具不該寫真告警），自己兜底——任何例外寫
`job_error.txt`、**最後**才寫 `done`；`sys.stderr` 在 pythonw 下是 None，全檔不碰它。

鏈（spec 以 JSON 給）：①`session_resume_planner.py --pace` 子行程（輸出、rc 落檔）
②行程內 `throttle.read_pace`（OI 驅動器用的那一支）③`oi_root` 有給時，用 S4U 行程自己的
`read_pace` 結果跑一次真 `driver_run.run_driver`（假排程後端、真帳本），把 `attempt` 事件落檔。
額度快取目錄／TEMP／痕跡目錄一律指到 spec 的沙盒路徑；`fakebin` 排在 PATH 前，權杖恢復備案
（`quota_token_refresh`）即使被觸發也只會叫到替身 claude，絕不叫到真的（job 開跑前自驗
`which claude` 落在 `fakebin`，否則拒跑）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SRC = "docs/03_testing/contracts/TCS-WorkProgress-20261119.md:E2E-WP-71"
DONE = "done"
ERROR = "job_error.txt"


def job_env(spec: dict, base: dict, *, rp: bool = False) -> dict:
    """子行程／本行程環境：快取、TEMP、痕跡指到沙盒；`rp` 取 `read_pace` 那一段的快取與 TEMP。"""
    e = dict(base)
    e["AUTOSDD_QUOTA_CACHE_DIR"] = spec["rp_cache" if rp else "cache"]
    # 三個一起指：Python `tempfile` 讀序是 TMPDIR→TEMP→TMP，全套的隔離根（temp_fence）設的是
    # TMPDIR，只改 TEMP／TMP 時痕跡與名額戳會落進全套隔離根而不是本沙盒（全套紅、單測綠的成因）
    e["TEMP"] = e["TMP"] = e["TMPDIR"] = spec["rp_tmp" if rp else "tmp"]
    e["AUTOSDD_TRACE_DIR"] = spec["trace"]
    e["PYTHONUTF8"] = "1"
    e["AUTOSDD_HEADLESS_AUTOSTART"] = "1"  # 驗的是放行後的鏈；claude 由 _claude_is_fake 確認是假的
    e.pop("AUTOSDD_QUOTA_TOKEN_REFRESH", None)  # 只有 read_pace 自己會設（無人消費端的明示旗標）
    if spec.get("cfg"):
        e["CLAUDE_CONFIG_DIR"] = spec["cfg"]
    if spec.get("fakebin"):
        e["PATH"] = spec["fakebin"] + os.pathsep + e.get("PATH", "")
    return e


def _dump(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _claude_is_fake(spec: dict, env: dict) -> bool:
    found = shutil.which("claude", path=env.get("PATH"))
    return bool(found) and Path(found).resolve().parent == Path(spec["fakebin"]).resolve()


def _planner_pace(spec: dict, out: Path) -> None:
    for key in ("tmp", "rp_tmp", "trace"):
        Path(spec[key]).mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [spec["py"], str(REPO / "tools" / "session_resume_planner.py"), "--pace"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        check=False, creationflags=_NOWIN, cwd=str(REPO), stdin=subprocess.DEVNULL,
        env=job_env(spec, os.environ))
    (out / "pace.txt").write_text(proc.stdout, encoding="utf-8")
    (out / "pace.err.txt").write_text(proc.stderr[-2000:], encoding="utf-8")
    (out / "pace.rc").write_text(str(proc.returncode), encoding="utf-8")


class _FakeBackend:
    """OI 驅動器的假排程後端（只要 register／unregister／list_tasks）；不碰真排程器。"""

    name = "fake"

    def __init__(self) -> None:
        self.tasks: dict[str, str] = {}

    def register(self, task, at, argv, cwd, *, expire_at=None, repeat_minutes: int = 0):
        # 簽名同真後端（schedcache）：沙盒內租約有效時 `drive_item` 必帶 `expire_at`；
        # 缺此 kwarg ⇒ TypeError，oi_root 變體在沙盒路徑下整支 job 失敗（OI-20261207-009）
        self.tasks[task] = str(at)
        return str(at)

    def unregister(self, task):
        self.tasks.pop(task, None)
        return True

    def list_tasks(self, prefix):
        return {t: "" for t in self.tasks if t.startswith(prefix)}


def _never_run(*_a, **_k):
    raise AssertionError("量不到額度時驅動器不得跑到執行案例那一步")


def _oi_chain(spec: dict, pace, out: Path) -> None:
    from lib.openitems import drive, driver_run  # noqa: PLC0415 — 路徑與環境就位後才載入
    from lib.openitems import ledger as oi_ledger  # noqa: PLC0415
    from lib.openitems import params as oi_params  # noqa: PLC0415

    root = Path(spec["oi_root"])
    dest = root / oi_params.PARAMS_REL
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text((REPO / oi_params.PARAMS_REL).read_text(encoding="utf-8"), encoding="utf-8")
    params = oi_params.load(root)
    now = datetime.now().astimezone()

    def make(events):
        return [{"ev": "open", "id": oi_ledger.next_id(events, now), "by": "human",
                 "title": "rv-wp71", "source": _SRC, "scope": "r217", "kind": "auto",
                 "ts": (now - timedelta(minutes=60)).isoformat(timespec="seconds"),
                 "check": {"realverify": "RV-L1"}}]

    item_id = oi_ledger.append(root, make)[0]["id"]
    backend = _FakeBackend()
    drv = drive.drive_item(root, params, item_id, backend=backend, now=now, by="human")
    later = oi_ledger.parse_ts(drv["at"]) + timedelta(minutes=1)
    deps = driver_run.Deps(
        backend=backend, now=lambda: later, pace=lambda _n: pace, interactive=lambda _r, _n: False,
        identity=lambda _p: "T0", run=_never_run, coverage=lambda _r: "ok",
        case_info=lambda _c: drive.CaseInfo(wall_minutes=60), pid=os.getpid())
    line = driver_run.run_driver(root, params, item_id, drv["task"], deps)
    events = oi_ledger.read_events(oi_params.ledger_path(root))[0]
    attempts = [e for e in events if e["ev"] == "attempt"]
    _dump(out / "oi_attempt.json", {"line": line, "attempts": attempts})


def _read_pace_chain(spec: dict, out: Path) -> None:
    # 先設環境再 import：模組層常數（如憑證路徑）於 import 時求值
    os.environ.update(job_env(spec, os.environ, rp=True))
    sys.path[:0] = [str(REPO / "tools"), str(REPO / "tools" / "lib")]
    if not _claude_is_fake(spec, os.environ):
        raise RuntimeError("PATH 上的 claude 不在 fakebin：拒絕跑 read_pace（會叫到真 claude）")
    from lib.openitems import throttle  # noqa: PLC0415

    pace = throttle.read_pace(datetime.now().astimezone())
    _dump(out / "read_pace.json", {
        "ok": pace.ok, "reason": pace.reason, "dispatchable": pace.dispatchable,
        "bands": pace.bands, "deferral": pace.deferral(),
        "retry_at": pace.retry_at.isoformat() if pace.retry_at else None})
    if spec.get("oi_root"):
        _oi_chain(spec, pace, out)


def run_chain(spec: dict) -> None:
    out = Path(spec["out"])
    out.mkdir(parents=True, exist_ok=True)
    _dump(out / "started.json", {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"), "pid": os.getpid(),
        "username": os.environ.get("USERNAME"), "sessionname": os.environ.get("SESSIONNAME"),
        "interpreter": sys.executable})
    _planner_pace(spec, out)
    _read_pace_chain(spec, out)


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    out = Path(spec["out"])
    out.mkdir(parents=True, exist_ok=True)
    verdict = "ok"
    try:
        run_chain(spec)
    except BaseException:  # noqa: BLE001 — 載具兜底：任何失敗都要留痕且仍寫 done
        verdict = "error"
        (out / ERROR).write_text(traceback.format_exc(), encoding="utf-8")
    (out / DONE).write_text(verdict, encoding="utf-8")
    return 0 if verdict == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
