"""autoswitch 家族（四）：重放／真函式類 E2E（TCS §4 第 1 條要求全部 E2E 入帳）。

載具＝既有單元／重放測試的真行程（`python -m unittest discover -k <類別>`，在 repo 根跑、不 mock 判準），
AS-20／SUP-04 另真跑 `tools/probe/waste_census.py` 對凍結 fixture，把金標差異的關鍵指標值寫進證據列。
每案至少 1 個測試被收集且全過；0 個測試或任何失敗＝fail（不得「找不到測試」當綠）。
"""  # noqa: E501

from __future__ import annotations

import re
import subprocess
import sys

from ..sandbox import REPO
from . import CaseContext, case

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FX = REPO / "tools" / "tests" / "fixtures" / "autoswitch"
_COMMON = ["--population", str(_FX / "population-20261205.json"), "--since-days", "14",
           "--now", "2026-12-05T00:00:00+08:00"]


def _unit(ctx: CaseContext, spec: str, *classes: str) -> str:
    """跑 `tools/tests/<檔>` 的指定類別；回「Ran N tests」摘要。"""
    argv = [sys.executable, "-m", "unittest", "discover", "-s", "tools/tests", "-p", spec]
    for c in classes:
        argv += ["-k", c]
    r = subprocess.run(argv, cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",  # noqa: S603
                       errors="replace", timeout=900, creationflags=_NOWIN)
    tail = (r.stderr or "")[-400:]
    m = re.search(r"Ran (\d+) tests?", r.stderr or "")
    ctx.check(r.returncode == 0 and m is not None and int(m.group(1)) >= 1,
              f"{spec} {classes} rc={r.returncode} {tail!r}")
    return f"{spec}::{'/'.join(classes)} Ran {m.group(1)} OK"


def _probe(ctx: CaseContext, *args: str) -> str:
    r = subprocess.run([sys.executable, str(REPO / "tools" / "probe" / "waste_census.py"), *args],  # noqa: S603
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600, creationflags=_NOWIN)
    ctx.check(r.returncode == 0, f"waste_census {args[0]} rc={r.returncode} {r.stderr[-200:]!r}")
    return r.stdout


def _grab(text: str, *keys: str) -> str:
    return "；".join(ln.strip()[:110] for ln in text.splitlines() if any(k in ln for k in keys))


@case("RV-AS01", "autoswitch", refs=("E2E-AS-01",))
def rv_as01(ctx: CaseContext) -> None:
    """重放：增量累積器 `premium.py`（A＝Σ0.1·max(0,c−B)、去重、epoch 重置）——
    test_sessionctl_premium.py::PremiumTest。"""  # noqa: E501
    ctx.evidence("RV-AS01 " + _unit(ctx, "test_sessionctl_premium.py", "PremiumTest"))


@case("RV-AS02", "autoswitch", refs=("E2E-AS-02",))
def rv_as02(ctx: CaseContext) -> None:
    """重放：累積器全量＝增量逐位相同、壞狀態檔全掃、讀不到逐字稿不觸發 C——同
    test_sessionctl_premium.py＋switchexec 判決（PretoolTest）。"""  # noqa: E501
    ctx.evidence("RV-AS02 " + _unit(ctx, "test_sessionctl_premium.py", "PremiumTest")
                 + " ／ " + _unit(ctx, "test_sessionctl_switchexec.py", "PretoolTest"))


@case("RV-AS09", "autoswitch", refs=("E2E-AS-09",))
def rv_as09(ctx: CaseContext) -> None:
    """真 seal＋完整性檢查：test_sessionctl_handoff_check.py（Recon／AgentsPushK1Next／SealGate／RealProcessE2E，
    含檢查②第 12 欄代理、檢查④第 17 欄卡號）。"""  # noqa: E501
    ctx.evidence("RV-AS09 " + _unit(ctx, "test_sessionctl_handoff_check.py", "Recon", "AgentsPushK1Next",  # noqa: E501
                                    "SealGate", "RealProcessE2E"))


@case("RV-AS10", "autoswitch", refs=("E2E-AS-10",))
def rv_as10(ctx: CaseContext) -> None:
    """scratchpad 新舊佈局與第 14～17 欄機械層：test_sessionctl_handoff_check.py::ScratchpadLayouts／Cols。"""  # noqa: E501
    ctx.evidence("RV-AS10 " + _unit(ctx, "test_sessionctl_handoff_check.py", "ScratchpadLayouts", "Cols"))  # noqa: E501


@case("RV-AS19", "autoswitch", refs=("E2E-AS-19",))
def rv_as19(ctx: CaseContext) -> None:
    """抑制矩陣重放（純函式，備援類）：test_sessionctl_switchplan.py::BoundaryRowTest／BoundaryFactsTest；
    背景 shell 備援不 spawn 的函式級＝test_sessionctl_switchexec.py::FallbackTest（真載具見 RV-AS05）。"""  # noqa: E501
    ctx.evidence("RV-AS19 " + _unit(ctx, "test_sessionctl_switchplan.py", "BoundaryRowTest", "BoundaryFactsTest")  # noqa: E501
                 + " ／ " + _unit(ctx, "test_sessionctl_switchexec.py", "FallbackTest"))


@case("RV-AS20", "autoswitch", refs=("E2E-AS-20",))
def rv_as20(ctx: CaseContext) -> None:
    """量測口徑重放：凍結 fixture＋金標（test_waste_census_snapshot_v2.py）；真跑 `--switch-metrics --population`
    並把 M-K5a／M-K5b 值寫入證據。與 Architect 參考值的差異成因：M-K5a 4.43M 對 6.17M、M-K5b 34.5M 對 37.3M＝
    取樣窗口與時點不同（錨點 12-05 00:00+08:00，Architect 為另一次取樣）；a＋b＝M-K5 有測試鎖。"""  # noqa: E501
    unit = _unit(ctx, "test_waste_census_snapshot_v2.py", "SwitchMetricsOnFrozenSnapshotTest",
                 "BoundaryReplayTest", "FrozenFixturesAreContentFreeTest", "WallClockIndependenceTest")  # noqa: E501
    out = _probe(ctx, "--switch-metrics", *_COMMON)
    ctx.evidence(f"RV-AS20 {unit}；金標對照 {_grab(out, 'M-K5a', 'M-K5b')}；差異成因＝取樣窗口與時點不同"  # noqa: E501
                 "（錨點 12-05 00:00+08:00，Architect 另一次取樣），a＋b＝M-K5 有測試鎖")


@case("RV-AS21", "autoswitch", refs=("E2E-AS-21",))
def rv_as21(ctx: CaseContext) -> None:
    """park ctx=0 診斷：真 `park_cli._fire_route`（沙盒、不真排程）——test_sessionctl_park_route.py::FireRouteTest。"""  # noqa: E501
    ctx.evidence("RV-AS21 " + _unit(ctx, "test_sessionctl_park_route.py", "FireRouteTest"))


@case("RV-SUP01", "autoswitch", refs=("E2E-SUP-01",))
def rv_sup01(ctx: CaseContext) -> None:
    """sid 4a45bc75 去內容快照重放：`askgate.pretool_verdict` rc 2＋含「在飛」「代決」，推回文字不含 AskUserQuestion——
    test_sessionctl_askgate.py::Sup01ReplayTest／PretoolVerdictTest／GuardHookProcessTest。"""  # noqa: E501
    ctx.evidence("RV-SUP01 " + _unit(ctx, "test_sessionctl_askgate.py", "Sup01ReplayTest",
                                     "PretoolVerdictTest", "GuardHookProcessTest"))


@case("RV-SUP04", "autoswitch", refs=("E2E-SUP-04",))
def rv_sup04(ctx: CaseContext) -> None:
    """M-W 重放：凍結 fixture＋金標（SupervisionOnFrozenSnapshotTest）；真跑 `--supervision-metrics --population`。
    差異成因：M-W1b 28 筆／10.3h 對 Architect 107／36.7h＝REQ-SUP-05 加入 watch 憑證後口徑改變（非取樣漂移）。"""  # noqa: E501
    unit = _unit(ctx, "test_waste_census_snapshot_v2.py", "SupervisionOnFrozenSnapshotTest")
    out = _probe(ctx, "--supervision-metrics", *_COMMON)
    ctx.evidence(f"RV-SUP04 {unit}；金標對照 {_grab(out, 'M-W1a', 'M-W1b', 'M-W2', 'M-W5', 'M-W6')}；"  # noqa: E501
                 "M-W1b 28 筆／10.3h 對 107／36.7h 的成因＝REQ-SUP-05 加入 watch 憑證後口徑改變")


@case("RV-SUP05", "autoswitch", refs=("E2E-SUP-05",))
def rv_sup05(ctx: CaseContext) -> None:
    """watch 憑證判準重放（406454ea 11-26 片段 01:07:12 事件被憑證蓋住、不計入 M-W1a）：
    test_waste_census_supervision.py::M_W1aTest／UnwatchedIntervalTest。"""  # noqa: E501
    ctx.evidence("RV-SUP05 " + _unit(ctx, "test_waste_census_supervision.py", "M_W1aTest", "UnwatchedIntervalTest"))  # noqa: E501


@case("RV-SUP06", "autoswitch", refs=("E2E-SUP-06",))
def rv_sup06(ctx: CaseContext) -> None:
    """監督閘回歸：函式級＝test_sessionctl_supervise.py（真載具＝既有案例 RV-S1／RV-S2 與帳上其列，不重寫）。"""  # noqa: E501
    ctx.evidence("RV-SUP06 " + _unit(ctx, "test_sessionctl_supervise.py", "Test")
                 + "；真載具＝RV-S1／RV-S2（sessionctl_watch 家族）")
