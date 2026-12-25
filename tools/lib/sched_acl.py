"""Windows 排程工作的 DACL 補強：讓登記者以外的本人 token 也管得動這支工作（DEF-200-681）。

成因（2026-11-29 真機取證，唯讀）：`session_resume_planner._SCHTASKS_PRINCIPAL` 是 S4U 優先；
S4U 登入的行程（SI 巡邏無人行程）拿到的是**未過濾**的系統管理員 token ⇒ 排程服務把工作的
擁有者記成 `BA`（Administrators），DACL 只給登記者本人 `FR`（唯讀）。互動視窗的 token 是
**過濾後**的（BA 為 deny-only）⇒ `Unregister-ScheduledTask` 回「存取被拒」(0x80070005)，
舊哨兵 GC 永遠拆不掉。互動登記的工作擁有者是本人、DACL 有 `FA`，故不受影響。

修法＝成因面：登記後在**登記行程自己**（此時握有足夠權限）把本人 SID 的 `FA` 補進 DACL。
互動行程上這步是冪等 no-op（已有 FA）。補失敗只出聲、不 throw（登記本身已成立，判紅會讓
武裝整條斷掉；同 `PRINCIPAL-FALLBACK` 的既定取捨），並印可 grep 的 `OWNER-ACL=` 一行當憑證。
"""
from __future__ import annotations

import re

import endurance_env

#: 登記當下的 SDDL 樣本檔（RV-ACL1 讀它；`trace_dir` 下）。
#: WHY（OI-20261129-001）：S4U／擁有者 BA 的哨兵只在無人行程武裝那一刻存在，事後列舉多半沒有
#: 樣本（實跡：RV-ACL1 多次 rc 2）；登記者當場記一筆，驗證才等得到。
SAMPLE_FILE = "autosdd_sched_acl_samples.jsonl"
#: 補權限結果行的前綴（腳本輸出，供取證與測試 grep）。
MARK = "OWNER-ACL="
_DENIED = re.compile(r"存取被拒|access is denied|0x80070005", re.IGNORECASE)


def grant_owner_ps(task_q: str) -> str:
    """回 PowerShell 片段（`task_q` 須已做單引號跳脫）：補本人 SID 的 FA 到該工作的 DACL。"""
    sample = str(endurance_env.trace_dir_peek()[0] / SAMPLE_FILE).replace("'", "''")
    return (
        "try {\n"
        "  $svc = New-Object -ComObject Schedule.Service; $svc.Connect()\n"
        f"  $job = $svc.GetFolder('\\').GetTask('{task_q}')\n"
        "  $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value\n"
        "  $dacl = $job.GetSecurityDescriptor(4)\n"
        "  $ace = \"(A;;FA;;;$sid)\"\n"
        "  if ($dacl.Contains($ace)) { Write-Output '" + MARK + "already' }\n"
        "  else { $job.SetSecurityDescriptor($dacl + $ace, 0); "
        "Write-Output '" + MARK + "granted' }\n"
        "} catch { Write-Output (\"" + MARK + "failed: \" + $_.Exception.Message) }\n"
        # 樣本記錄自成一段：寫不進去不得把上面已成立的補權限說成失敗。
        "try {\n"
        "  $logon = [int]$job.Definition.Principal.LogonType\n"
        "  $full = [string]$job.GetSecurityDescriptor(5)\n"
        "  if ($logon -eq 2 -or $full.StartsWith('O:BA')) {\n"
        "    $row = @{at=(Get-Date -Format o); name=$job.Name; logon=$logon; self=$sid; "
        "sddl=$full} | ConvertTo-Json -Compress\n"
        f"    Add-Content -LiteralPath '{sample}' -Value $row -Encoding utf8\n"
        "  }\n"
        "} catch { Write-Output (\"OWNER-ACL-SAMPLE=failed: \" + $_.Exception.Message) }\n"
    )


def explain(task_name: str, stderr: str | None) -> str:
    """原 stderr 原文＋（若是存取被拒）處置說明；供 `disarm` 失敗訊息直接串接。"""
    return (stderr or "") + denied_hint(task_name, stderr or "")


def denied_hint(task_name: str, stderr: str) -> str:
    """移除被「存取被拒」擋下時給可行動的說明並落一筆持久痕跡；不是該類錯誤回空字串。"""
    if not _DENIED.search(stderr or ""):
        return ""
    endurance_env.record_unload("unregister-denied", task_name)  # 持久痕跡，不能只有 stderr
    return (
        f"🔴 `{task_name}` 的擁有者／DACL 不允許目前（非提權）身分刪除——多半是 S4U 無人行程"
        "武裝的殘骸（擁有者＝Administrators、本人只有唯讀）。一次性處置：開**系統管理員** "
        f"PowerShell 執行 `Unregister-ScheduledTask -TaskName '{task_name}' -Confirm:$false`。"
        "新武裝的工作已由 `sched_acl.grant_owner_ps` 補權限，不會再發生。"
    )
