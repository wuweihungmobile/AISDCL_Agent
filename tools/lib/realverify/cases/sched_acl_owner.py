# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-ACL1（observe 型尾巴；DEF-200-681）：S4U 身分經 `grant_owner_ps` 登記的排程，SDDL 含本人 FA。

成因與修法見 `tools/lib/sched_acl.py`。單元層只驗得到補權限的腳本字串，`SetSecurityDescriptor`
的**真寫入**要有 S4U 身分行程（或提權視窗）經它登記才有樣本——本案例唯讀列舉那些樣本。
樣本範圍（OI-20261129-001；2026-12-30 放寬）：要驗的是 `grant_owner_ps` 本身，與排程叫什麼名字
無關（2026-12-29 起沒有主 Agent 就不起 claude，無人哨兵不再出現）。現存排程只認
`GRANTED_PREFIXES`（目前經 `grant_owner_ps` 登記的前綴）；`AutoSDD_SI_Patrol` 這類由安裝器登記、
不經該函式的不算——它有沒有 FA 與本函式無關。登記樣本檔只有 `grant_owner_ps` 會寫，故任何
`AutoSDD_` 名稱都算。
全程唯讀：只用 `Schedule.Service` COM 取 `GetSecurityDescriptor`，不建立、不刪除、不修改任何排程。
無人行程登記的排程多半在事後列舉時已不存在，故另讀登記者當場寫下的樣本（`sched_acl.SAMPLE_FILE`）；
非提權身分登記不了 S4U，無法自造樣本。

判決三態（純函式 `judge`，AT 以假樣本密閉驗證）：
- 有樣本（現存排程 ∪ 近 14 天登記樣本；Principal.LogonType=S4U 或 擁有者 O:BA）且全含 `(A;;FA;;;<本人SID>)` ⇒ PASS；
- 有樣本且任一缺 ⇒ FAIL（列名稱與 SDDL）；
- 沒有任何樣本 ⇒ ENV（環境缺件，rc 2）——**沒有樣本＝沒驗到，不得算 PASS**。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import endurance_env
import sched_acl

from ..driver import EnvMissing
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import ps

ASSERTS = ("s4u_samples", "owner_fa_present")

#: 排除名單：2026-11-29 取證的殘骸（修法上線前以 S4U 登記、擁有者 BA、本人只有 FR；須系統管理員刪除，
#: 由主控另案處理）。它是**修前**產物，不是修法的樣本；納入只會讓本案例永遠紅。只准收錄已具名取證的殘骸。
STALE_REMNANTS = frozenset({"AutoSDD_Sentinel_240bcfcd-577e-4322-8fc1-142f8bd00f9a"})

#: `TASK_LOGON_S4U`（Task Scheduler 2.0 的 `Principal.LogonType` 列舉值）。
LOGON_S4U = 2
_PREFIX = "AutoSDD_"
#: 經 `sched_acl.grant_owner_ps` 登記的前綴（依呼叫端 grep，新呼叫端要加進來）：哨兵與續航
#: （`session_resume_planner`）、引擎續跑（`engine_resume_job`）、CI 派修（`openitems.schedcache`
#: 僅週期工作）、真機案例 S4U 登記（`realverify.sched_s4u`）。
GRANTED_PREFIXES = ("AutoSDD_Sentinel_", "AutoSDD_SessionResume", "AutoSDD_EngineResume_",
                    "AutoSDD_CIRepair_Dispatch", "AutoSDD_RealVerify_")


@dataclass(frozen=True)
class Sample:
    name: str
    logon_type: int
    sddl: str  # owner＋DACL（`GetSecurityDescriptor(5)`）


def qualifies(s: Sample) -> bool:
    """S4U 登記，或擁有者被記成 BA（未過濾管理員 token 登記的徵狀）。"""
    return s.logon_type == LOGON_S4U or s.sddl.startswith("O:BA")


#: 登記樣本的時效：更舊的樣本驗的是舊版修法。
SAMPLE_MAX_AGE_DAYS = 14


def recorded_samples(path: Path, self_sid: str, now: datetime) -> list[Sample]:
    """登記者當場寫下的樣本（同名取最後一筆；他人身分、逾時效、壞行略過）。"""
    if not path.is_file():
        return []
    latest: dict[str, Sample] = {}
    for ln in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        try:
            d = json.loads(ln.lstrip("\ufeff"))
            if d["self"] != self_sid or now - datetime.fromisoformat(d["at"]) > timedelta(
                    days=SAMPLE_MAX_AGE_DAYS):
                continue
            latest[str(d["name"])] = Sample(str(d["name"]), int(d["logon"]), str(d["sddl"]))
        except (ValueError, KeyError, TypeError):
            continue
    return [s for s in latest.values() if s.name.startswith(_PREFIX)]


def judge(samples: list[Sample], self_sid: str) -> tuple[str, str]:
    """回 `(pass|fail|env, 說明)`。純函式：不碰排程、不讀環境。"""
    pool = [s for s in samples if s.name not in STALE_REMNANTS and qualifies(s)]
    if not pool:
        return "env", f"沒有任何 S4U／擁有者 BA 的 {_PREFIX}* 樣本（已排除殘骸 {len(STALE_REMNANTS)} 筆）；要有 S4U 身分或提權視窗經 grant_owner_ps 登記（例：提權跑 RV-WP71），不得算 PASS"
    ace = f"(A;;FA;;;{self_sid})"
    bad = [s for s in pool if ace not in s.sddl]
    if bad:
        return "fail", "缺本人 FA：" + "；".join(f"{s.name} SDDL={s.sddl}" for s in bad)
    return "pass", f"{len(pool)} 筆樣本皆含 {ace}"


_LIST_PS = (
    "$svc = New-Object -ComObject Schedule.Service; $svc.Connect()\n"
    "$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value\n"
    "Write-Output ('SELF ' + $sid)\n"
    "foreach ($t in $svc.GetFolder('\\').GetTasks(0)) {\n"
    f"  if ($t.Name -like '{_PREFIX}*') {{\n"
    "    $o = [pscustomobject]@{name=$t.Name; logon=[int]$t.Definition.Principal.LogonType; "
    "sddl=[string]$t.GetSecurityDescriptor(5)}\n"
    "    Write-Output ('TASK ' + ($o | ConvertTo-Json -Compress))\n"
    "  }\n"
    "}\n"
)


def parse_listing(out: str) -> tuple[str, list[Sample]]:
    """解 `_LIST_PS` 的輸出；沒有 `SELF` 行＝讀取失敗（呼叫端判 ENV，不當成「沒有樣本」的另一種寫法）。"""
    sid, samples = "", []
    for ln in out.splitlines():
        if ln.startswith("SELF "):
            sid = ln[5:].strip()
        elif ln.startswith("TASK "):
            d = json.loads(ln[5:])
            if str(d["name"]).startswith(GRANTED_PREFIXES):
                samples.append(Sample(str(d["name"]), int(d["logon"]), str(d["sddl"])))
    return sid, samples


#: 證據時效（REQ-WP-125）用的受測產品檔：import／CLI 字串推不到才手寫。刻意不叫 `SOURCES`：那個名字會讓 `run-driver` 自動開列（含燒額度家族）。
FRESHNESS_SOURCES = ("tools/lib/sched_acl.py",)


@case("RV-ACL1", "sched_acl", refs=("DEF-200-681",))
def rv_acl1(ctx: CaseContext) -> None:
    rc, out = ps(_LIST_PS)  # 非 Windows 由 sched._ps 擲 EnvMissing
    sid, samples = parse_listing(out)
    if rc != 0 or not sid:
        raise EnvMissing(f"讀不到排程 SDDL（rc={rc}）：{out[-300:]}")
    live = {s.name for s in samples}
    store = endurance_env.trace_dir_peek()[0] / sched_acl.SAMPLE_FILE
    samples += [s for s in recorded_samples(store, sid, datetime.now().astimezone())
                if s.name not in live]
    verdict, why = judge(samples, sid)
    if verdict == "env":
        raise EnvMissing(why)
    ctx.check(verdict == "pass", why)
    n = sum(1 for s in samples if s.name not in STALE_REMNANTS and qualifies(s))
    ev(ctx, "s4u_samples", n)
    ev(ctx, "owner_fa_present", f"{n}/{n}")
