"""realverify 的額度前置檢查與撞牆辨識（REQ-QW-80／81；QuotaWall DES H.3 W11e）。

`imminent(env)`：每個會燒額度的案例開跑前問一次——QuotaWall 階段 ∈ {close, wall}、短窗讀數
≥ 準備門檻、或判決 ∈ {HALT_WEEKLY, PARK, WAIT_RESET} ⇒ 回原因字串（`nodispatch`＝不派新代理，
在飛照跑，不擋案例）；量不到 ⇒ `""`（放行）。階段經 `sessionctl.py quotawall` CLI 取得
（套件邊界：本套件不 import `lib.sessionctl`）。
`wall_reason(text, since)`：`claude` 失敗時判是不是撞額度——輸出帶 harness 撞牆字樣（辨識沿用
`quota_limits`，母體＝真逐字稿，見該檔 `_LIMIT_HINT_RE` 上方註解），或本機 halt 標記晚於開跑。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from .sandbox import REPO, real_autosdd

_LIB = str(REPO / "tools" / "lib")
if _LIB not in sys.path:
    sys.path.append(_LIB)

import quota_gate  # noqa: E402
import quota_limits  # noqa: E402
import quota_policy  # noqa: E402

BLOCK_STAGES = ("close", "wall")
BLOCK_VERDICTS = ("HALT_WEEKLY", "PARK", "WAIT_RESET")
_VERDICT_RE = re.compile(r"^QUOTA_VERDICT=(\S+)", re.M)
WALL_PREFIX = "you've hit your"  # 全部撞牆通知的共同前綴（quota_limits 實測母體）
_PLAN_RE = re.compile(r"^QUOTAWALL_PLAN=(.*)$", re.M)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def imminent(env: dict | None = None) -> str:
    """牆在眼前 ⇒ 原因；量不到／任何錯誤 ⇒ `""`。"""
    env = dict(os.environ if env is None else env)
    for key in ("AUTOSDD_UNATTENDED", "AUTOSDD_SESSION_SWITCH_MODE"):
        env.pop(key, None)  # 這兩鍵只管「要不要自動動作」；前置檢查要的是讀數本身
    argv = [sys.executable, str(REPO / "tools" / "sessionctl.py"), "quotawall",
            "--sid", "realverify-preflight"]
    try:
        r = subprocess.run(argv, cwd=str(REPO), env=env, capture_output=True, text=True,  # noqa: S603
                           encoding="utf-8", errors="replace", timeout=90,
                           stdin=subprocess.DEVNULL, check=False, creationflags=_NOWIN)
        hits = _PLAN_RE.findall(r.stdout)
        plan = dict(p.split("=", 1) for p in hits[-1].split() if "=" in p) if hits else {}
        stage = plan.get("stage", "none")
        if stage in BLOCK_STAGES:
            return f"stage={stage}"
        verdict = _VERDICT_RE.findall(r.stdout)
        if verdict and verdict[-1] in BLOCK_VERDICTS:  # 週軸不在 R 裡，只有判決看得到
            return f"verdict={verdict[-1]}"
        if "R" in plan:
            pct = 100.0 - float(plan["R"])
            # env.shared／.env 檔案層當預設、呼叫端覆寫
            merged = quota_policy.load_policy({**quota_gate.policy_env(), **env})
            prepare = float(merged[0].prepare_pct)
            if pct >= prepare:
                return f"short_window={pct:.0f}%>=prepare {prepare:.0f}%"
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return ""


def wall_text(text: str) -> bool:
    low = text.lower().replace("’", "'")
    at = low.find(WALL_PREFIX)
    return at >= 0 and quota_limits.classify_limit(text[at:at + 300]) in (
        quota_limits.LIMIT_SESSION, quota_limits.LIMIT_SPEND)


def _halt_after(since: float, extra_dirs: tuple[Path, ...]) -> Path | None:
    for folder in (real_autosdd("traces"), *extra_dirs):
        try:
            for marker in folder.glob("halt_*.json"):
                if marker.stat().st_mtime > since:
                    return marker
        except OSError:
            continue
    return None


def wall_reason(text: str, since: float, extra_dirs: tuple[Path, ...] = ()) -> str:
    """`claude` 已失敗（rc≠0 或逾時）時呼叫；`since`＝案例開跑的 epoch。"""
    if wall_text(text):
        return "輸出含撞額度字樣"
    marker = _halt_after(since, extra_dirs)
    return f"halt 標記晚於開跑（{marker.name}）" if marker else ""
