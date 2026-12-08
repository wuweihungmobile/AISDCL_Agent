"""CI 紅閉環 E2E 探針：只在 `ci-e2e/**` 一次性分支由 `ci-e2e-probe.yml` 執行（TCS-Autopilot §9.3）。

用途：讓 E2E-CI-1／2／3／8 能對**真 GitHub Actions** 造一次可控的紅／綠，而不污染 main。
旗標檔 `ci-e2e/flag`（內容 `red` 或 `green`；缺檔視為 green）決定本探針的結局：
  red   ⇒ 跑一支必失敗的 unittest，輸出 `===== FAIL: <測試名> =====` 失敗明細（與
          `tools/run_root_unittests.py` 同形，`ci_wait --failures-json` 才抽得到名字）、rc 1；
  green ⇒ rc 0。
探針本身只讀旗標檔、不連網、不寫檔、不碰任何帳本；平台無關（stdlib only）。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOLS))
import _stdio_utf8  # noqa: E402, F401  # stdout／stderr 強制 UTF-8 的唯一實作

FLAG_REL = Path("ci-e2e") / "flag"
MODULE_NAME = "ciwait_e2e_probe"  # 直接執行時 __name__ 是 __main__；失敗名固定用模組名


def read_flag(root: Path) -> str:
    """旗標檔內容（去空白、小寫）；缺檔或讀不到＝`green`（探針預設不製造紅）。"""
    try:
        return (root / FLAG_REL).read_text(encoding="utf-8").strip().lower() or "green"
    except OSError:
        return "green"


class ProbeTest(unittest.TestCase):
    """受測：旗標檔。`red` 時本測必失敗＝探針造紅的唯一來源。"""

    flag = "green"

    def test_flag_must_be_green(self) -> None:
        self.assertEqual(self.flag, "green", "ci-e2e/flag 被設為 red（E2E 探針刻意造紅）")


ProbeTest.__module__ = MODULE_NAME


def main(argv: list[str] | None = None) -> int:
    root = Path(argv[0]) if argv else Path.cwd()
    flag = read_flag(root)
    ProbeTest.flag = flag
    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ProbeTest)
    )
    for case, _tb in [*result.failures, *result.errors]:
        print(f"===== FAIL: {case.id()} =====")
    print(f"ciwait_e2e_probe flag={flag} ok={result.wasSuccessful()}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
