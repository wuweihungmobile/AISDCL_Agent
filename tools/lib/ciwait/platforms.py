"""哪一種作業系統的證據：job 跑在哪、略過理由說測試屬於哪（APD §21.12 十一；§9.13 (k)）。

WHY：在哪個平台紅，就要那個平台的證據；別的平台的綠不能單獨替它作證（獨立 QA S24 P2-A：macOS 上
標略過，再拿同名測試在 Linux 的通過結案）。平台一律用 `sys.platform` 的值：
job 看 GitHub jobs API 的 `labels`，略過標籤的「家」只有一份，住 `skip_group_policy`。
"""

from __future__ import annotations

from collections.abc import Iterable

from lib.skip_group_policy import home_platforms

#: runner 標籤開頭 → 平台。機型、版本、架構不同（arm64／Intel）算同一種。
_LABELS = {"macos": "darwin", "windows": "win32", "ubuntu": "linux", "linux": "linux"}
_NAMES = {"darwin": "macOS", "win32": "Windows", "linux": "Linux"}
#: 認得出的平台。紅的 job 跑在這三種以外（自架機器、讀不到標籤）時，不拿平台標籤放行。
KNOWN = frozenset(_NAMES)
#: `raise unittest.SkipTest(…)` 的整檔略過，pytest 印的理由前面帶例外名。
_RAISED = "unittest.case.SkipTest: "


def system_of(job: dict) -> str:
    """這支 job 跑在哪個平台。認不出的標籤（自架機器）回標籤原文：要同一組標籤才算同一種機器。"""
    labels = sorted(str(x) for x in job.get("labels") or [])
    for label in labels:
        for word, system in _LABELS.items():
            if label.lower().startswith(word):
                return system
    return ",".join(labels)


def named(systems: Iterable[str]) -> str:
    """給人看的平台名。"""
    return "／".join(sorted({_NAMES.get(s, s) or "不明的機器" for s in systems}))


def home_of(reasons: Iterable[str]) -> frozenset[str]:
    """這些略過理由說那支測試只在哪些平台跑得到；任何一條最前面沒有平台標籤就回空集合。"""
    homes = [frozenset(home_platforms(r.removeprefix(_RAISED))) for r in reasons]
    return frozenset.intersection(*homes) if homes else frozenset()
