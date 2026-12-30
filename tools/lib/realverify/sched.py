"""真 schtasks 載具（Windows）：`AutoSDD_RealVerify_` 前綴、**多名額**全域檔案鎖、必清、回讀
NextRunTime／Principal。

非 Windows 呼叫一律 `EnvMissing`（結構上走不到＝rc 2，不 skip 成綠）。

🔴 鎖是多名額的（真機案例要能同時跑）：名額數＝`REALVERIFY_SCHED_SLOTS`（預設 1）。第 1 個名額就是
舊的 `LOCK_PATH`（舊版程式仍認得它），第 k 個是同目錄的 `<stem>.<k><suffix>`。鎖檔內容記
`<pid> <建立時間>`：主人死了（pid 不存在）或 pid 被別人用了（建立時間對不上）才算棄鎖可回收；
**放多久都不算棄鎖**（四個案例本來就跑超過 900 秒，舊的「過期就刪」會搶走別人的鎖）。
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
#: 鎖檔解不出 pid 時（寫到一半、舊格式壞掉）才用的放置秒數判準。
_LOCK_STALE_S = 900
#: 同時可用的排程鎖名額數（環境變數）。
SLOTS_ENV = "REALVERIFY_SCHED_SLOTS"
#: 名額數的合法範圍（1～8）。
SLOTS_MIN = 1
SLOTS_MAX = 8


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


def lock_slots() -> int:
    """同時可用的排程鎖名額數（`REALVERIFY_SCHED_SLOTS`）：未設或空白＝1；1～8 的整數；
    其他值 `ValueError`（fail loud——名額數算錯要讓人知道，不准默默退回 1 名額）。"""
    raw = os.environ.get(SLOTS_ENV)
    if raw is None or not raw.strip():
        return 1
    text = raw.strip()
    try:
        val = int(text)
    except ValueError:
        val = 0
    if not SLOTS_MIN <= val <= SLOTS_MAX:
        raise ValueError(f"{SLOTS_ENV} 必須是 {SLOTS_MIN}～{SLOTS_MAX} 的整數：{raw!r}")
    return val


def _slot_paths() -> list[Path]:
    """名額清單：第 1 個就是 `LOCK_PATH`（舊版程式仍認得它），第 k 個（k≥2）是同目錄的
    `<stem>.<k><suffix>`。每次呼叫都從現下的 `LOCK_PATH` 現算（測試會換掉它）。"""
    paths = [LOCK_PATH]
    for k in range(2, lock_slots() + 1):
        paths.append(LOCK_PATH.with_name(f"{LOCK_PATH.stem}.{k}{LOCK_PATH.suffix}"))
    return paths


def _lock_payload() -> str:
    """鎖檔內容：「<pid> <建立時間>」（建立時間取不到就只寫 pid）。"""
    _alive, started = sandbox_scope.proc_probe(os.getpid())
    return f"{os.getpid()} {started}" if started else str(os.getpid())


def _abandoned(path: Path) -> bool:
    """這把鎖的主人還在不在（True＝已死或 pid 被別人用了，可回收）。

    內容解得出 pid ⇒ 以行程身分判活：`proc_probe` 說不在就是棄鎖；說在、但檔內建立時間與
    那個行程現在的建立時間不同（pid 被回收後被別人用了）也是棄鎖。**其餘一律 False，不管
    放了多久**——放太久不是死人的證據（四個案例本來就會跑超過 900 秒）。
    內容解不出 pid（寫到一半、舊格式壞掉）才退回「放置超過 `_LOCK_STALE_S` 秒」；
    檔案剛好消失 ⇒ False（沒有可搶的東西）。
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    parts = text.split()
    pid = None
    if parts:
        try:
            pid = int(parts[0])
        except ValueError:
            pid = None
    if pid is not None and pid > 0:
        alive, started = sandbox_scope.proc_probe(pid)
        if not alive:
            return True
        recorded = parts[1] if len(parts) > 1 else ""
        if recorded and started and recorded != started:
            return True  # pid 被別人用了：這把鎖的主人是別人，不是檔內那個 pid
        return False
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    return age > _LOCK_STALE_S


def _release(path: Path, payload: str) -> None:
    """刪掉自己那把鎖（內容不是自己寫的就不碰）。

    Windows 上別的等待者正在讀鎖檔時，刪除會被拒，所以要重試到刪掉為止：留著不刪，
    同一個行程接著跑下一案時會等自己等到逾時（主人還活著，誰都不會回收它）。"""
    for _ in range(250):
        try:
            if path.read_text(encoding="utf-8", errors="replace").strip() == payload.strip():
                path.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.02)


@contextlib.contextmanager
def sched_lock(timeout_s: float | None = None) -> Iterator[None]:
    """多名額的全域檔案鎖：真 schtasks 案例彼此串行（同一排程器命名空間）。

    依序試每個名額（`lock_slots()` 個），拿到任何一個就進去；全滿就每秒再試一輪，逾時丟
    `TimeoutError`。主人已死（`_abandoned`）的名額會被回收後重試。
    只包「改動排程」的區段（REQ-WP-110），soak 的長等待不得持鎖；`timeout_s=None` 走
    `lock_timeout_s()`。"""  # noqa: E501
    timeout_s = lock_timeout_s(timeout_s)
    t0 = time.monotonic()
    payload = _lock_payload()
    held: Path | None = None
    while held is None:
        for path in _slot_paths():
            for _try in range(3):  # 同一名額最多搶三次：搶不贏就換名額
                try:
                    fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except FileExistsError:
                    if not _abandoned(path):
                        break  # 活人占著：換下一個名額
                    with contextlib.suppress(OSError):
                        path.unlink()
                    continue  # 棄鎖：搶回來立刻再試同一個名額
                try:
                    os.write(fd, payload.encode("utf-8"))
                finally:
                    os.close(fd)
                held = path
                break
            if held is not None:
                break
        if held is None:
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError("等不到 schtasks 全域鎖") from None
            time.sleep(1.0)
    try:
        yield
    finally:
        _release(held, payload)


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
