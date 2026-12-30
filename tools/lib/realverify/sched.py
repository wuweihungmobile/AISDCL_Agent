"""真 schtasks 載具（Windows）：`AutoSDD_RealVerify_` 前綴、全域檔案鎖串行、必清、回讀
NextRunTime／Principal。

非 Windows 呼叫一律 `EnvMissing`（結構上走不到＝rc 2，不 skip 成綠）。
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from lib import sandbox_scope
from lib.win_spawn import quiet_python

PREFIX = sandbox_scope.NAME_PREFIX
# 鎖檔沿用舊名：改名前後的版本並存時仍要互斥（磁碟上的狀態檔名不改）。
LOCK_PATH = Path(tempfile.gettempdir()) / "AutoSDD_RV_sched.lock"
_LOCK_STALE_S = 900


class ProbeFailed(AssertionError):
    """量測本身失敗（逾時、被拒、輸出壞掉）——**不是**「量到沒有」。案例判 fail。"""


def rv_name(suffix: str) -> str:
    ours = sandbox_scope.NAME_PREFIXES  # 舊名原樣通過：改名前帳列仍要撤得到
    name = suffix if suffix.startswith(ours) else PREFIX + suffix
    if not name.startswith(ours):  # 防呆：任何路徑都不得產出前綴之外的名字
        raise ValueError(name)
    return name


#: 5.1 的輸出預設走主控台字碼頁；繁中（CP950）「功、許、蓋」這類字的第二個位元組就是反斜線，
#: 以 UTF-8 解會多出孤立的 `\`，別的行程命令列剛好帶這些字時 JSON 就解不開（2026-12-30 七案假紅）。
_UTF8_OUT = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"


def _ps(script: str, timeout: int = 60) -> tuple[int, str]:
    if os.name != "nt":
        from .driver import EnvMissing  # noqa: PLC0415 — lazy：driver→sandbox→leases→sched 會成環
        raise EnvMissing("真 schtasks 案例只在 Windows 可跑")
    exe = "powershell.exe" if os.name == "nt" else ""
    enc = base64.b64encode((_UTF8_OUT + script).encode("utf-16-le")).decode("ascii")
    pr = subprocess.run(  # noqa: S603
        [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],  # noqa: E501
        capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # noqa: E501
    )
    return pr.returncode, pr.stdout.decode("utf-8", errors="replace").strip()


LOCK_TIMEOUT_ENV = "REALVERIFY_SCHED_LOCK_TIMEOUT_S"
LOCK_TIMEOUT_DEFAULT_S = 1800


def lock_timeout_s(timeout_s: float | None = None) -> float:
    """取鎖逾時秒數：明給者優先；否則讀 `REALVERIFY_SCHED_LOCK_TIMEOUT_S`
    （E2E-WP-73 縮短逾時的注入縫），未設＝1800。設了但不是正數即 ValueError
    （fail loud，不退回預設而讓注入悄悄失效）。"""
    if timeout_s is not None:
        return timeout_s
    raw = os.environ.get(LOCK_TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return LOCK_TIMEOUT_DEFAULT_S
    val = float(raw)  # 非數字 ⇒ ValueError
    if val <= 0:
        raise ValueError(f"{LOCK_TIMEOUT_ENV} 必須為正數：{raw!r}")
    return val


@contextlib.contextmanager
def sched_lock(timeout_s: float | None = None) -> Iterator[None]:
    """全域檔案鎖：真 schtasks 案例彼此串行（同一排程器命名空間）。
    只包「改動排程」的區段（REQ-WP-110），soak 的長等待不得持鎖；`timeout_s=None` 走 `lock_timeout_s()`。"""  # noqa: E501
    timeout_s = lock_timeout_s(timeout_s)
    t0 = time.monotonic()
    while True:
        try:
            fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - LOCK_PATH.stat().st_mtime > _LOCK_STALE_S:
                    LOCK_PATH.unlink()
                    continue
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError("等不到 schtasks 全域鎖") from None
            time.sleep(1.0)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            LOCK_PATH.unlink()


_TASK_NAME_RE = re.compile(r"^AutoSDD_[A-Za-z0-9_.\-]+$")


def task_name(name: str) -> str:
    """撤銷／回讀用的工作名：`AutoSDD_` 起頭者（產品正式前綴，如 `AutoSDD_HandoffSpawn_*`、
    `AutoSDD_Sentinel_*`；字元集限定，免得名字被拿去拼進 PowerShell 腳本）原樣用，其餘走 `rv_name`。"""  # noqa: E501
    if name.startswith("AutoSDD_") and not name.startswith(PREFIX):
        if not _TASK_NAME_RE.match(name):
            raise ValueError(f"排程名含不允許字元：{name!r}")
        return name
    return rv_name(name)


def list_actions(pattern: str = "AutoSDD_*", *, tries: int = 3,
                 pause_s: float = 2.0) -> dict[str, str]:
    """`{工作名: "<Execute> <Arguments> <WorkingDirectory>"}`（發現式掃描判斷 Action 含沙盒字樣用）。
    非 Windows 回空表（真 schtasks 載具只在 Windows）。連續 `tries` 次查不到拋 `ProbeFailed`：
    回空表會讓撤銷段靜默撤 0 個。"""  # noqa: E501
    if os.name != "nt":
        return {}
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"Get-ScheduledTask | Where-Object TaskName -like '{pattern}' | ForEach-Object {{ "
        "$a = $_.Actions[0]; [pscustomobject]@{n=$_.TaskName; "
        "a=(@($a.Execute, $a.Arguments, $a.WorkingDirectory) -join ' ')} } | ConvertTo-Json -Compress")  # noqa: E501
    for left in range(tries - 1, -1, -1):
        rc, out = _ps(script)
        if rc == 0:
            try:
                data = json.loads(out) if out else []
                rows = [data] if isinstance(data, dict) else data
                return {r["n"]: r["a"] for r in rows}
            except (ValueError, KeyError, TypeError):
                pass
        if left:
            time.sleep(pause_s)
    raise ProbeFailed(f"列不出排程 {pattern}（rc={rc}）：{out[:200]}")


def read_back(name: str) -> dict | None:
    """回讀工作：{state, next_run_time, logon_type, execute, arguments}；不存在回 None。
    憑證是 NextRunTime 這個「值」，不是 rc（Get-ScheduledTask 對不存在的工作 rc 也是 0）。"""
    name = task_name(name)
    rc, out = _ps(
        f"$t = Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue; if (-not $t) {{ exit 0 }}; "  # noqa: E501
        f"$i = $t | Get-ScheduledTaskInfo; $a = $t.Actions[0]; "
        "[pscustomobject]@{state=[string]$t.State; next_run_time=if($i.NextRunTime){$i.NextRunTime.ToString('o')}else{''}; "  # noqa: E501
        "logon_type=[string]$t.Principal.LogonType; execute=$a.Execute; arguments=$a.Arguments} | ConvertTo-Json -Compress"  # noqa: E501
    )
    return json.loads(out) if rc == 0 and out.startswith("{") else None


def register_once(name: str, run_at_local_iso: str, arguments: str, *,
                  expire_at_local_iso: str | None = None) -> dict:
    """註冊一次性工作（Interactive 登入型態），回讀後回傳 read_back 結果；讀不到 next_run_time 即 RuntimeError。

    `expire_at_local_iso`（本機時間、不帶 offset）給了就加 OS 自毀：觸發器 `EndBoundary`＋設定
    `DeleteExpiredTaskAfter=PT0S`（真機實測過了 EndBoundary 的工作數秒內被 OS 刪除；DES §5.4）。
    本函式是低階原語；正式入口是 `leases.register_once`（先寫帳列）。

    載具固定走 `quiet_python()`（GUI 子系統 pythonw）：驗證載具自己不得在掌舵者桌面畫 console 視窗
    （`test_check_hooks_liveness` 的排程 Action 判準認 `quiet_python` 賦值來源）。
    """  # noqa: E501
    name = rv_name(name)
    q = lambda s: s.replace("'", "''")  # noqa: E731
    python = q(quiet_python())
    end = (f"$t.EndBoundary = '{q(expire_at_local_iso)}'; "
           "$s = New-ScheduledTaskSettingsSet; $s.DeleteExpiredTaskAfter = 'PT0S'; "
           if expire_at_local_iso else "")
    settings = " -Settings $s" if expire_at_local_iso else ""
    rc, out = _ps(
        f"$a = New-ScheduledTaskAction -Execute '{python}' -Argument '{q(arguments)}'; "
        f"$t = New-ScheduledTaskTrigger -Once -At ([datetime]'{q(run_at_local_iso)}'); "
        f"{end}"
        "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive; "
        f"Register-ScheduledTask -TaskName '{name}' -Action $a -Trigger $t -Principal $p{settings} -Force | Out-Null"  # noqa: E501
    )
    if rc != 0:
        raise RuntimeError(f"Register-ScheduledTask rc={rc}: {out[:300]}")
    rb = read_back(name)
    if not rb or not rb.get("next_run_time"):
        raise RuntimeError(f"註冊後回讀不到 NextRunTime：{rb}")
    return rb


def remove(name: str) -> None:
    name = task_name(name)
    _ps(f"Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false -ErrorAction SilentlyContinue")  # noqa: E501


def list_rv() -> list[str]:
    if os.name != "nt":
        return []
    ours = "|".join(sandbox_scope.NAME_PREFIXES)  # 含舊名：改名前留下的排程也要列得到
    rc, out = _ps(f"Get-ScheduledTask | Where-Object TaskName -match '^({ours})' | Select-Object -ExpandProperty TaskName")  # noqa: E501
    return [ln.strip() for ln in out.splitlines() if ln.strip()] if rc == 0 else []
