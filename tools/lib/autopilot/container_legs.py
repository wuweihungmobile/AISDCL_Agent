"""`autopilot merge` 的容器腿總成（REQ-AP-CI-11／12；TCS-Autopilot §10；APD §22.3 D-3）。

merge 在全套之後、ff 之前呼叫 `run_container_legs`：依這批變更觸發的 CI 單位
（`cimap.triggered_units`，workflow 檔為唯一真相源）決定跑哪些容器腿：
`ct:linux_unittests`（`linuxleg`，受影響測試檔）、`ct:engine_bridge`（`engine_bridge_leg`，
workflow 的 ruff＋pytest 逐字重跑）、`ct:agentconsole_backend`（`backend_leg`，Gradle build）；
並算出**本機未覆蓋單位**：

- 單位的執行者是 `none:*`（本機沒有執行者：macOS 主機等）⇒ 未覆蓋；
- 單位的執行者是 `ct:*` 但該腿沒有真的跑（docker 缺席、建置失敗、sidecar 起不來、模式 off…）
  ⇒ 未覆蓋；
- backend 腿（`ct:agentconsole_backend`，`backend_leg`）同理：沒真的跑＝未覆蓋。

未覆蓋單位進 `MERGE_VERDICT=` 末行 `uncovered=<n>`（恆有）與 `uncovered_units=<逗號串>`，
並在 stderr 出聲。結果物件與 `linuxleg.LegResult` 同介面（`fields`／`blocks`／`tail`／`label`），
merge 不必知道有幾條腿。
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import backend_leg, cimap, engine_bridge_leg, outcome
from . import linuxleg as ll

_LINUX_ID, _BRIDGE_ID = "ct:linux_unittests", "ct:engine_bridge"
_BACKEND_ID = "ct:agentconsole_backend"


def ran(res: ll.LegResult | None) -> bool:
    """腿是否真的驗到東西：ok／red 算；skip 只有 `no_affected`（沒有受影響的檔可驗）算已覆蓋。"""
    return res is not None and (res.value in ("ok", "red") or res.reason == "no_affected")


@dataclass
class ContainerLegsResult:
    """各腿結局＋未覆蓋單位；介面對齊 `linuxleg.LegResult`（merge 只認這四個）。"""

    legs: list[ll.LegResult] = field(default_factory=list)
    uncovered: list[str] = field(default_factory=list)

    @property
    def blocks(self) -> bool:
        return any(r.blocks for r in self.legs)

    @property
    def tail(self) -> str:
        return "\n".join(r.tail for r in self.legs if r.blocks and r.tail)

    @property
    def label(self) -> str:
        return "|".join(r.label for r in self.legs if r.blocks) or "container"

    def fields(self) -> dict[str, object]:
        out: dict[str, object] = {}
        for r in self.legs:
            out.update(r.fields())
        out.update(outcome.uncovered_fields(self.uncovered))
        return out


def run_container_legs(
    clone: Path,
    base: str,
    tip: str,
    *,
    mode: str = ll.DEFAULT_MODE,
    env: Mapping[str, str] | None = None,
    runner: ll.Runner | None = None,
    which=None,  # noqa: ANN001 — 與 linuxleg 同形的縫
    guard: ll.Guard | None = None,
) -> ContainerLegsResult:
    """對 `base..tip` 的變更跑該跑的容器腿（`mode`＝Linux 腿模式；engine-bridge 模式讀環境）。"""
    env = os.environ if env is None else env
    which_kw = {} if which is None else {"which": which}
    files = ll.changed_files(clone, base, tip, runner)
    out = ContainerLegsResult()
    try:
        units = cimap.triggered_units(clone, files)
    except cimap.CimapError as e:  # 對應表壞掉：照跑 Linux 腿，但未覆蓋要大聲
        print(f"[container_legs] CI 對應讀不到：{e}", file=sys.stderr)
        units = []
        out.uncovered.append("cimap/unreadable")
    wanted = {x for _label, ids in units for x in ids}
    linux = ll.run_leg(clone, base, tip, mode=mode, runner=runner, guard=guard, **which_kw)
    out.legs.append(linux)
    results: dict[str, ll.LegResult | None] = {_LINUX_ID: linux}
    if _BRIDGE_ID in wanted:
        bridge = engine_bridge_leg.run_leg(
            clone, mode=engine_bridge_leg.resolve_mode(env), runner=runner, guard=guard, **which_kw
        )
        out.legs.append(bridge)
        results[_BRIDGE_ID] = bridge
    if _BACKEND_ID in wanted:
        backend = backend_leg.run_leg(
            clone, mode=backend_leg.resolve_mode(env), runner=runner, guard=guard, **which_kw
        )
        out.legs.append(backend)
        results[_BACKEND_ID] = backend
    for label, ids in units:
        for x in ids:
            if x.startswith("none:") or (x.startswith("ct:") and not ran(results.get(x))):
                out.uncovered.append(label)
    if out.uncovered:
        names = ",".join(sorted(set(out.uncovered)))
        print(f"[container_legs] 本機未覆蓋：{names}", file=sys.stderr)
    return out
