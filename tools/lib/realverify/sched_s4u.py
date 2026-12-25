"""S4U 一次性排程登記（Windows；RV-WP71）：以 S4U 登記 `AutoSDD_RealVerify_` 前綴工作，再補本人 FA。

為什麼要它：額度取數的無人行程（SI 巡邏、OI 驅動器）是 S4U／排程身分，行程環境與互動視窗不同；
`sched.register_once` 是 Interactive 型，驗不到無人身分。本檔只加 S4U 這一種登記，其餘（回讀、撤銷、
全域鎖、帳列先寫後動）沿用 `sched`／`leases`，不另開第二套。

兩個誠實的邊界：
- S4U 註冊需提權（`session_resume_planner._SCHTASKS_PRINCIPAL` 註解）。非提權視窗註冊被拒 ⇒
  `S4UUnavailable`（`EnvMissing`，rc 2）；**不退回 Interactive**——退回就不再是 S4U，
  案例等於驗了別的東西。
- S4U 行程拿到未過濾 token，工作擁有者被記成 `BA`、本人只有唯讀 ⇒ 登記後經
  `sched_acl.grant_owner_ps` 補本人 FA（DEF-200-681，根 CLAUDE.md〈排程行程的三件事〉②），
  否則收尾 `Unregister` 回 0x80070005、沙盒前綴排程必殘留。補不到＝立即回報（RuntimeError），
  不留下撤不掉的工作。
"""

from __future__ import annotations

from lib import sched_acl
from lib.win_spawn import repo_quiet_python

from . import sched
from .driver import EnvMissing

DENIED_MARK = "S4U-DENIED="


class S4UUnavailable(EnvMissing):
    """這個視窗註冊不了 S4U 工作（多半是未提權）；環境缺件，不是被測物的錯。"""


def _q(text: str) -> str:
    return text.replace("'", "''")


def register_script(name: str, run_at_local_iso: str, arguments: str, working_dir: str,
                    expire_at_local_iso: str | None, python: str | None = None) -> str:
    """純函式：組註冊腳本（單測以字串驗；真註冊走 `register_once`）。

    `python` 省略＝repo 單一無視窗載具（`repo_quiet_python()`）；只有單測會明傳。"""
    carrier = _q(python or repo_quiet_python())  # 載具 SSOT（無視窗 Action 判準認此符號）
    end = (f"$t.EndBoundary = '{_q(expire_at_local_iso)}'; $s.DeleteExpiredTaskAfter = 'PT0S'; "
           if expire_at_local_iso else "")
    return (
        "$ErrorActionPreference = 'Stop'; "
        f"$a = New-ScheduledTaskAction -Execute '{carrier}' -Argument '{_q(arguments)}' "
        f"-WorkingDirectory '{_q(working_dir)}'; "
        f"$t = New-ScheduledTaskTrigger -Once -At ([datetime]'{_q(run_at_local_iso)}'); "
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries; "
        f"{end}"
        "$p = New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" "
        "-LogonType S4U -RunLevel Limited; "
        f"try {{ Register-ScheduledTask -TaskName '{_q(name)}' -Action $a -Trigger $t "
        "-Principal $p -Settings $s -Force | Out-Null } "
        f"catch {{ Write-Output ('{DENIED_MARK}' + $_.Exception.Message); exit 3 }}\n"
        + sched_acl.grant_owner_ps(_q(name))
    )


def register_once(name: str, run_at_local_iso: str, arguments: str, *, working_dir: str,
                  expire_at_local_iso: str | None = None) -> dict:
    """S4U 登記一次性工作並回讀；回讀的 `logon_type` 必須是 `S4U`（否則 `S4UUnavailable`），
    `OWNER-ACL=` 行必須是 `granted`／`already`。低階原語；正式入口是
    `leases.register_once(..., s4u_workdir=…)`。"""
    name = sched.rv_name(name)
    script = register_script(name, run_at_local_iso, arguments, working_dir, expire_at_local_iso)
    rc, out = sched._ps(script)
    if rc == 3 or DENIED_MARK in out:
        raise S4UUnavailable(f"S4U 註冊被拒（多半需要提權的 PowerShell）：{out[-300:]}")
    if rc != 0:
        raise RuntimeError(f"S4U Register-ScheduledTask rc={rc}: {out[:300]}")
    acl = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(sched_acl.MARK)]
    # 以下失敗都不在本檔撤銷（撤排程只准住 `leases.py`，REQ-SE-34）：
    # `leases.register_once` 已先寫 intent 帳列，例外離開後由案例收尾（`ctx.close`）依帳撤，
    # 撤不掉會以 RESIDUE 回報。
    if not acl or not acl[-1].split("=", 1)[1].startswith(("granted", "already")):
        raise RuntimeError(f"S4U 工作登記後補本人 FA 失敗（交帳撤銷）：{acl or out[-300:]}")
    rb = sched.read_back(name)
    if not rb or not rb.get("next_run_time"):
        raise RuntimeError(f"S4U 註冊後回讀不到 NextRunTime：{rb}")
    if rb.get("logon_type") != "S4U":
        raise S4UUnavailable(f"回讀的 LogonType={rb.get('logon_type')!r}，不是 S4U（交帳撤銷）")
    return rb
