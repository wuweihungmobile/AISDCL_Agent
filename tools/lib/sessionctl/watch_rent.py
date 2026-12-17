"""子代理租金（rent）累積與閂鎖（OI-20261217-017；ADR §2.24 D2b、TCS-CtxThreshold REQ-CT-05）。

`A_agent＝Σ_i read_weight(model_i, c_i)·max(0, c_i − S_sub)`：逐呼叫（`message.id` 去重、
`<synthetic>` 不計、無 usage 不計）累計「比新代理穩態多付的讀價」。`A_agent ≥ R_sub·(1+q_sub)`
（`costmodel.sub_rebuild_total`）⇒ 換新比續做便宜的價差用盡，叫醒主控一次（`watch.decide` 的
`rent` 事件，只叫醒不停代理）。閂鎖檔 `trace_dir()/watch/<sid>.rent.json` 記已叫醒的代理，同代理
只叫一次；各代理各自觸發。閂鎖損毀 ⇒ 不叫（失效往少叫走）；寫不進 ⇒ 不拋，行程內記憶體仍擋重複。

本檔只讀名冊與逐字稿、不 import 額度模組（REQ-CT-13：租金判式不讀任何額度欄位）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import endurance_env

from . import costmodel, roster

LATCH_SCHEMA = "autosdd.watch.rent/1"
#: 行程內已叫醒過的 (sid, agent_id)：閂鎖檔寫不進時仍不重複叫醒。
_fired_in_process: set[tuple[str, str]] = set()
_warned: set[str] = set()


def latch_path(sid: str) -> Path:
    return endurance_env.trace_dir() / "watch" / f"{sid}.rent.json"


def _warn_once(key: str, text: str) -> None:
    if key not in _warned:
        _warned.add(key)
        print(f"⚠️ {text}", file=sys.stderr)


def read_latch(sid: str) -> dict | None:
    """已叫醒的代理表 `{agent_id: 觸發時戳}`；檔不存在＝`{}`；損毀＝`None`（呼叫端一律不叫）。"""
    path = latch_path(sid)
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        agents = got.get("agents") if isinstance(got, dict) else None
        if not isinstance(agents, dict):
            raise ValueError("結構不符")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _warn_once(f"corrupt:{path}", f"租金閂鎖 {path} 讀不動（{type(exc).__name__}: {exc}）"
                   "⇒ 不叫醒（失效往少叫走；刪掉該檔可重置）")
        return None
    return agents


def record_fired(sid: str, agent_ids: list[str], now: float | None = None) -> None:
    """把這批代理記入閂鎖檔（同時記行程內記憶體）；寫不進只出聲、不拋。"""
    epoch = time.time() if now is None else now
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(epoch))
    for aid in agent_ids:
        _fired_in_process.add((sid, aid))
    agents = read_latch(sid)
    if agents is None:  # 損毀檔：不覆寫（保留現場），行程內記憶體已擋重複
        return
    for aid in agent_ids:
        agents.setdefault(aid, stamp)
    path = latch_path(sid)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema": LATCH_SCHEMA, "sid": sid, "agents": agents},
                                   ensure_ascii=False), encoding="utf-8", newline="\n")
    except OSError as exc:
        _warn_once(f"write:{path}",
                   f"租金閂鎖 {path} 寫不進（{type(exc).__name__}）⇒ 僅行程內記憶體擋重複")


def rent_units(path: Path, env=None) -> float:
    """一支代理逐字稿的累計租金單位（逐呼叫、`message.id` 去重、`<synthetic>`／無 usage 不計）。"""
    steady = costmodel.sub_steady_ctx(env)
    seen: set[str] = set()
    total = 0.0
    for rec in roster._records(path, tail=False):
        use = roster._usage(rec)
        if use is None:
            continue
        msg = rec.get("message") or {}
        model = msg.get("model")
        if model == costmodel.SYNTHETIC_MODEL:
            continue
        key = str(msg.get("id") or id(rec))
        if key in seen:
            continue
        seen.add(key)
        ctx = roster._ctx(use)
        if ctx > steady:
            total += costmodel.read_weight(model, ctx) * (ctx - steady)
    return total


class RentMeter:
    """每輪替未閂鎖的代理補 `rent_units` 欄（`decide` 只看這欄）；逐字稿以 (大小, mtime) 為鍵快取，
    沒長大就不重讀。"""

    def __init__(self, sid: str, projects_dir=None, env=None) -> None:
        self.sid, self.projects_dir, self.env = sid, projects_dir, env
        self._cache: dict[str, tuple[tuple[int, float], float]] = {}

    def annotate(self, agents: list[dict]) -> None:
        latched = read_latch(self.sid)
        if latched is None:
            return
        for agent in agents:
            aid = str(agent.get("id"))
            if aid in latched or (self.sid, aid) in _fired_in_process:
                continue
            path = roster._agent_path(self.sid, aid, self.projects_dir)
            if path is None:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            sig = (stat.st_size, stat.st_mtime)
            hit = self._cache.get(aid)
            if hit is None or hit[0] != sig:
                hit = (sig, rent_units(path, self.env))
                self._cache[aid] = hit
            agent["rent_units"] = hit[1]
