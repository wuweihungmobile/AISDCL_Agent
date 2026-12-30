"""用量調配：units、估計、校準、派前放行、`decide`、窗帳（TCS §5.2）。"""
from __future__ import annotations

import contextlib
import json
import math
import os
import statistics
import time
from collections.abc import Iterator, Mapping, Sequence

from . import providers
from .records import Config, Decision, Deps, Quota, Record, Refused, Settings, Usage, all_records

#: 這些原因等重置或等別件跑完就會好（佇列睡一下再試）。
WAITABLE = ("reserve", "no_fit", "quota_unreadable", "max_parallel")
CALIBRATION_MIN_PCT = 3.0


def units(u: Usage, weights: Mapping[str, float]) -> int:
    return round(sum(getattr(u, k) * weights[k]
                     for k in ("input", "cache_write", "cache_read", "output")))


def _sample(rec: Record) -> float | None:
    """單獨跑、同一窗、用量變化夠大的真件，換算「一整窗等於幾 units」。"""
    if (not rec.solo or rec.fake or rec.attempts != 1 or not rec.window_end
            or rec.pct_before < 0 or rec.units <= 0):
        return None
    delta = rec.pct_after - rec.pct_before
    return rec.units * 100 / delta if delta >= CALIBRATION_MIN_PCT else None


def estimate(cfg: Config, provider: str, model: str, size: str,
             records: Sequence[Record]) -> tuple[int, int]:
    """回 (本件估計 units, 一個 5h 窗的 units)；沒有樣本就用設定表。"""
    mine = [r for r in records if r.provider == provider and r.model == model]
    samples = [s for r in mine if (s := _sample(r)) is not None][-5:]
    window = (round(statistics.median(samples)) if samples
              else cfg.providers[provider].models[model].window_units)
    done = [r.units for r in mine
            if r.size == size and not r.exam and r.verdict in ("pass", "fail")][-10:]
    est = round(statistics.median(done)) if len(done) >= 3 else cfg.sizes[size].est
    return est, window


@contextlib.contextmanager
def admit_lock(deps: Deps, name: str = "admit.lock", wait: float = 10.0) -> Iterator[None]:
    """跨行程互斥（`O_EXCL`；持有者死了就接手）。等超過 `wait` 秒 → `Refused("busy")`。"""
    path = deps.home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    mine = json.dumps({"pid": os.getpid(), "token": deps.token(os.getpid()) or ""})
    deadline = deps.now() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, mine.encode("ascii"))
            os.close(fd)
            break
        except FileExistsError:
            if _drop_if_dead(deps, path):
                continue
        except PermissionError:      # Windows：別人正在刪同名檔
            pass
        if deps.now() >= deadline:
            raise Refused("busy", name)
        deps.sleep(0.05)
    try:
        yield
    finally:
        _release(path)


def _release(path) -> None:
    """Windows 上等待者正在讀鎖檔時刪除會被拒，重試到刪掉為止（刪不掉＝之後全部卡死）。"""
    for _ in range(200):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.01)


def _drop_if_dead(deps: Deps, path) -> bool:
    try:
        holder = json.loads(path.read_text(encoding="utf-8"))
        if deps.alive(int(holder["pid"]), str(holder["token"])):
            return False
        path.unlink()
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def running(deps: Deps, records: Sequence[Record]) -> list[Record]:
    return [r for r in records if r.state == "running" and deps.alive(r.exec_pid, r.exec_token)]


def docker_present(deps: Deps) -> bool:
    try:
        got = deps.run(["docker", "version", "--format", "{{.Server.Version}}"],
                       capture_output=True, timeout=30)
    except (OSError, ValueError, TimeoutError):
        return False
    except Exception as exc:  # noqa: BLE001 — subprocess.TimeoutExpired 不是 OSError 子類
        if type(exc).__name__ != "TimeoutExpired":
            raise
        return False
    return got.returncode == 0


def fake_route_allowed(deps: Deps) -> bool:
    """假供應商只供測試（H20）：路由鍵填它要拒絕，除非測試用的假額度變數在場。"""
    return bool(str(deps.env.get("AUTOSDD_EXTERNAL_FAKE_QUOTA", "")).strip())


def _try(deps: Deps, cfg: Config, st: Settings, name: str, want: str, size: str,
         task_type: str, exam: bool, seen: dict) -> Decision:
    """單一候選；放得下回 ok，否則丟 `Refused(reason)`。"""
    from . import exam as exam_mod  # exam 反過來呼叫 decide，惰性 import 斷環

    prov = cfg.providers.get(name)
    if prov is None:
        raise Refused("unknown_provider", name)
    if not docker_present(deps):
        raise Refused("docker_absent")
    key = providers.read_key(deps, prov)
    quota = providers.read_plan_left(deps, prov, key)
    if quota is None:
        raise Refused("quota_unreadable", name)
    seen["quota"] = quota
    limited_week = bool(quota.reset_week)
    if quota.left_5h <= st.reserve_pct or (limited_week and quota.left_week <= st.reserve_pct):
        raise Refused("reserve", f"left={quota.left_5h:g}%")
    model, notes = providers.pick_model(deps, prov, key, want)
    seen["notes"].extend(notes)
    if not prov.fake and not exam and not exam_mod.passed(deps, name, model):
        raise Refused("exam_required", f"{name}:{model}")
    records = all_records(deps)
    live = running(deps, records)
    if len(live) >= st.max_parallel:
        raise Refused("max_parallel", str(len(live)))
    est, window = estimate(cfg, name, model, size, records)
    inflight = sum(estimate(cfg, r.provider, r.model, r.size, records)[0] * 100
                   / cfg.providers[r.provider].models[r.model].window_units
                   for r in live if r.provider == name and r.model in prov.models)
    room = quota.left_5h - st.reserve_pct - inflight
    if limited_week:
        room = min(room, quota.left_week - st.reserve_pct - inflight)
    need = est * 100 / window
    if room < need:
        raise Refused("no_fit", f"need={need:.0f}% room={max(room, 0):.0f}%")
    cap = min(cfg.sizes[size].cap, math.floor(room / 100 * window))
    level = "（design 件恆每件複審）" if task_type == "design" else ""
    line = (f"決定 {name}:{model}：剩 {quota.left_5h:g}%、估 {est} units（約 {need:.0f}%）、"
            f"本件上限 {cap} units{level}")
    return Decision("ok", "fits", name, model, cap, est, quota, (*seen["notes"], line))


def decide(deps: Deps, cfg: Config, st: Settings, size: str, task_type: str, *,
           override: str = "", exam: bool = False) -> Decision:
    """依路由逐個候選；`claude:*` 停在改派 Claude；不丟例外。"""
    seen: dict = {"quota": None, "notes": []}
    lines: list[str] = []
    reason = ""
    for candidate in (override,) if override else st.route:
        name, _, want = candidate.partition(":")
        if name == "claude":
            lines.append(f"改派 Claude（{candidate}）")
            return Decision("use_claude", reason or "route", quota=seen["quota"],
                            lines=tuple(lines))
        try:
            if (not override and name in cfg.providers and cfg.providers[name].fake
                    and not fake_route_allowed(deps)):
                raise Refused("fake_in_route", name)
            got = _try(deps, cfg, st, name, want or "auto", size, task_type, exam, seen)
            return Decision(got.verdict, got.reason, got.provider, got.model, got.units_cap,
                            got.units_est, got.quota, (*lines, *got.lines))
        except Refused as exc:
            reason = exc.reason
            lines.append(f"略過 {candidate}：{exc.reason} {exc.detail}".rstrip())
    word = "budget" if reason in ("reserve", "no_fit", "quota_unreadable") else "refused"
    return Decision(word, reason or "empty_route", quota=seen["quota"], lines=tuple(lines))


def note_window(deps: Deps, quota: Quota, queued: int, reason: str) -> None:
    """掛佇列期間的窗帳（只有佇列會寫：沒掛著的窗沒有紀錄）。"""
    path = deps.home / "windows.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": deps.now(), "window_end": quota.reset_5h, "left": quota.left_5h,
           "queued": queued, "reason": reason}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
