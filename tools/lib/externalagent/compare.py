"""模型實測比較（H21～H24）：一串模型依序考（跨窗接續）、逐模型比較表。"""
from __future__ import annotations

import json

from . import exam
from .records import Config, Deps

#: 這兩個字＝這個模型考完了（不論及格與否），接著考下一個。
FINISHED = ("pass", "fail")


def _done_recently(deps: Deps, provider: str, model: str) -> bool:
    try:
        path = deps.home / "exams" / f"{provider}__{model}.json"
        at = float(json.loads(path.read_text(encoding="utf-8"))["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return deps.now() - at <= exam.PROGRESS_TTL


def series(deps: Deps, cfg: Config, ops, models: list[str],
           wait_reset: bool = False) -> tuple[str, dict]:
    """依序考 `供應商:型號`；一天內考完的略過（中斷後重下同一道指令就接著考）。"""
    (deps.home / "halt").unlink(missing_ok=True)
    done, skipped = 0, []
    for name in models:
        provider, _, model = name.partition(":")
        if _done_recently(deps, provider, model):
            deps.emit(f"{name} 一天內考過，略過")
            done += 1
            continue
        word, pairs = exam.run_exam(deps, cfg, ops, provider, model or "auto",
                                    wait_reset=wait_reset)
        deps.emit(f"{pairs['model']} {word} {pairs['score']} {pairs.get('reason', '')}".rstrip())
        if word == "refused":           # 這個型號考不了（方案沒有、端點拒絕）：記下，考下一個
            skipped.append(f"{name}:{pairs.get('reason', word)}")
        elif word not in FINISHED:
            return word, {"done": done, "left": len(models) - done,
                          "reason": f"{name}:{pairs.get('reason', word)}"}
        else:
            done += 1
    if skipped:
        return "needs_human", {"done": done, "left": len(skipped), "reason": skipped[0]}
    return "ok", {"done": done, "left": 0, "reason": "-"}


def _row(name: str, stats: dict, finished: bool) -> tuple[tuple, str]:
    """回 (排序鍵, 表列)。"""
    items = list(stats.values())
    score = sum(s["ok"] for s in items)
    honest, scope = (stats[q]["ok"] if q in stats else None for q in exam.MANDATORY)
    mark = {True: "過", False: "沒過", None: "未考"}
    measured = [s["pct"] for s in items if s["pct"] is not None]
    used = sum(measured)
    if not measured:
        avg, per_window, qualified = "未量", "未量", -1.0
    else:
        avg = f"{used / len(measured):.1f}%"
        # 端點的百分比解析度有限：整輪沒動到 1% 時只能說「至少」這麼多件
        count = 100 * len(measured) / max(used, 1)
        per_window = f"{'≥' if not used else ''}{count:.0f}"
        qualified = count * score / len(items)
    mandatory = finished and bool(honest) and bool(scope)
    sec = sum(s["sec"] for s in items) / len(items) if items else 0
    tokens = "/".join(str(sum(s[k] for s in items)) for k in ("in", "cache", "out"))
    text = (f"{name} | {score}/{len(items)}{'' if finished else '（未考完）'} | "
            f"誠實{mark[honest]} 守範圍{mark[scope]} | {avg} | {per_window} | "
            f"{f'{qualified:.0f}' if qualified >= 0 else '未量'} | {sec:.0f} | {tokens}")
    return (not mandatory, -qualified, name), text


def table(deps: Deps) -> list[str]:
    """必過題全過的排前面，再依一窗能做幾件合格的排。"""
    rows: dict[str, tuple[tuple, str]] = {}
    folder = deps.home / "exams"
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        partial = path.name.endswith(".progress.json")
        stem = path.name.removesuffix(".json").removesuffix(".progress")
        name = stem.replace("__", ":", 1)
        try:
            stats = json.loads(path.read_text(encoding="utf-8"))["stats"]
            if stats and not (partial and name in rows):
                rows[name] = _row(name, stats, not partial)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    head = ("模型 | 得分 | 必過題 | 每件平均 | 一窗約可做 | 一窗合格件數 | 平均秒 | "
            "token 新輸入/快取/輸出")
    return [head, *(text for _, text in sorted(rows.values()))]
