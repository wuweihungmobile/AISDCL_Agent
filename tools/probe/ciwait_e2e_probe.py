"""推送後等待的 E2E 探針：`ci-e2e-probe.yml` 只在 `ci-e2e/**` 一次性分支執行（TCS-Autopilot §9.3）。

用途：給 RV-AP-CI07 一支真的 GitHub Actions run 來等。**恆綠**：掌舵者 2026-12-24「不能見紅」，驗收
不得自己造紅；需要真紅樣本的案例（RV-AP-CI02／CI05）改讀 main 上既有的歷史紅 run。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _stdio_utf8  # noqa: E402, F401  # stdout／stderr 強制 UTF-8 的唯一實作

if __name__ == "__main__":
    print("ciwait_e2e_probe ok=True")
