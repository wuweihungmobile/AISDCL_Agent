# ruff: noqa: E501
# WHY：全檔以中文敘述，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""真排程觸發的驅動器：沙盒墊片與包裝函式（自 `wp_e2e_drive` 拆出以守行數分級）。不登記案例。"""

from __future__ import annotations

from .sessionctl_park import ps

#: 排程行程不繼承測試行程的環境，靠墊片帶三樣：放行開關；`REALVERIFY_CALLER`（內層執行入帳時記下，案例才數得出
#: 哪幾列是自己起的）；固定額度讀數（案例放過 `via=rv` 的讀數才用，量測時刻蓋成現在）。沒有固定讀數時驅動器看的是帳號
#: 當下的額度：水位偏高或端點回 429 就依規則延後，案例等到逾時才判失敗（2026-12-30 RV-WP56，73 分鐘）。
_SWITCH_SHIM = """import json
import os
import runpy
import sys
from datetime import datetime
from pathlib import Path

home = Path(__file__).parents[1]
os.environ["AUTOSDD_HEADLESS_AUTOSTART"] = "1"
os.environ["REALVERIFY_CALLER"] = home.name
reading = home / "qcache" / "autosdd_quota.json"
body = json.loads(reading.read_text(encoding="utf-8")) if reading.is_file() else {}
if body.get("axes") and all(a.get("via") == "rv" for a in body["axes"]):
    body["measured_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    reading.write_text(json.dumps(body), encoding="utf-8")
    os.environ["AUTOSDD_QUOTA_CACHE_DIR"] = str(reading.parent)
sys.argv = sys.argv[1:]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _switch_on_tasks(sb, prefix: str) -> None:
    """對照組載具（排程器仍照原時刻真觸發）：前綴下尚未包裝的工作，Action 改為先經沙盒墊片（`_SWITCH_SHIM`）再跑原腳本。
    排程行程不繼承測試行程的環境、`--job-env` 也不轉送放行開關。重排出的新工作要再呼叫一次；已包裝者略過。"""
    if not (shim := sb.root / "traces" / "headless_on.py").is_file():
        sb.write_file("traces/headless_on.py", _SWITCH_SHIM)
    lit = str(shim).replace("'", "''")
    rc, out = ps("$ErrorActionPreference='Stop'; try { "
                 f"Get-ScheduledTask -TaskName '{prefix}*' -ErrorAction SilentlyContinue | ForEach-Object {{ $t = $_; $a = $t.Actions[0]; "
                 "if ($a.Arguments -notlike '*headless_on.py*') { "
                 f"$n = New-ScheduledTaskAction -Execute $a.Execute -Argument ('\"{lit}\" ' + $a.Arguments) -WorkingDirectory $a.WorkingDirectory; "  # no-window-ok: 沿用排程器已登記的同一支載具（$a.Execute），只在參數前插沙盒墊片；只碰沙盒前綴的工作
                 # 列出之後、改寫之前剛好被撤掉的不算失敗；還在卻改不動才是（2026-12-31 RV-WP56 紅在這裡，訊息還是空的）
                 "try { Set-ScheduledTask -TaskName $t.TaskName -Action $n | Out-Null } "
                 "catch { if (Get-ScheduledTask -TaskName $t.TaskName -ErrorAction SilentlyContinue) { throw } } } } "
                 "} catch { Write-Output $_.Exception.Message; exit 1 }")
    if rc != 0:
        raise AssertionError(f"包裝排程 Action 失敗 rc={rc}：{out[-300:]}")
