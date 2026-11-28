"""提交／推送期治理閘逃生口族的單一述詞（APD §5；REQ-AP-G1-03、REQ-AP-G1-04）。

WHY 判準放在「讀 OFF 的那支程式自己」：子代理可以在自己的指令裡設 `*_OFF`
（2026-11-25 逐字稿 L46 第 295 列：CLOSE1 子代理自設 `AUTOSDD_NET_RATCHET_OFF` 提交通過），
而 auto mode 分類器對此結果不可預測（子代理兩次通過、主控一次被拒）。`CLAUDECODE`
由 harness 注入行程環境、`AUTOSDD_UNATTENDED` 由無人窗口 runner 注入，兩者都不是模型
指令裡能抹掉的東西（子行程繼承父環境）；人的合法路徑＝自己的終端機。

族內每一個讀取點都必須經 `honored()`，不得各自讀 `os.environ`
（`tools/tests/test_autopilot_push.py::HumanEscapeTest` 以 AST 掃族成員名稱的直接環境讀取）。
"""

from __future__ import annotations

from collections.abc import Mapping

NET_RATCHET_OFF = "AUTOSDD_NET_RATCHET_OFF"
SNAPSHOT_GATE_OFF = "AUTOSDD_SNAPSHOT_GATE_OFF"

#: 族成員；只增不減（後設鎖 `HumanEscapeTest::test_family_only_grows`）。
HUMAN_ONLY_ESCAPES = (NET_RATCHET_OFF, SNAPSHOT_GATE_OFF)

IGNORED_MESSAGE = "逃生口只屬於人在自己終端機；Claude Code 衍生行程內設定無效"


def honored(name: str, env: Mapping[str, str]) -> tuple[bool, str]:
    """`(是否放行, 要印的出聲句)`。

    - `env[name]` 非空 ∧ `CLAUDECODE` 不存在 ∧ `AUTOSDD_UNATTENDED` 不存在 ⇒ `(True, "")`
    - `env[name]` 非空但後兩者任一存在（鍵存在即算，空字串也是）⇒ `(False, IGNORED_MESSAGE)`
    - 未設 ⇒ `(False, "")`
    """
    if not str(env.get(name, "")).strip():
        return False, ""
    if "CLAUDECODE" in env or "AUTOSDD_UNATTENDED" in env:
        return False, IGNORED_MESSAGE
    return True, ""
