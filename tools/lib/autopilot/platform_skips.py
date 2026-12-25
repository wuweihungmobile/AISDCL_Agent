"""在 Windows 上估 Linux／macOS 會略過哪幾支根層測試（OI-20261225-009）。

WHY：略過數上限與 M6 id 集合只在各平台實跑時才數得到；新增只在 Windows 跑的測試時，本機全套是綠的，
要等 GitHub 彙總腿才紅（`e2915c70`：Linux 94 > 83）。略過的平台語意寫在理由開頭的標籤上
（`[WINDOWS-NATIVE-ONLY]`／`[MAC-NATIVE-ONLY]`），而「Windows 專屬的略過必須帶標籤」另有鎖守著，
所以在 Windows 上記下每個裝飾器帶的標籤，就能算出別的平台的略過集合。

判準全部沿用既有的那一份：上限＝`skip_group_policy._RUNTIME_SKIP_CEILING`、id 落款＝
`skip_runtime_report` 讀的 `skip_id_ledger.json`、豁免＝`_M6_EXEMPT`。本檔不定義任何上限。

用法：**探索測試模組之前** `install()`，探索完把 suite 交給 `problems()`。
看得到：裝飾器、函式體與 `setUp` 內寫標籤的 `skipTest`。看不到：不帶平台標籤的略過（缺工具等）
在別的平台上的增減。
"""

from __future__ import annotations

import inspect
import re
import unittest
from collections.abc import Iterable, Mapping
from pathlib import Path

import skip_group_policy
import skip_runtime_report
from skip_tag_policy import MAC_NATIVE_SKIP_TAG, WINDOWS_NATIVE_SKIP_TAG

#: 剖面 → 在那個平台上會略過的標籤
SKIPPED_TAGS: Mapping[str, tuple[str, ...]] = {
    "linux": (WINDOWS_NATIVE_SKIP_TAG, MAC_NATIVE_SKIP_TAG),
    "darwin": (WINDOWS_NATIVE_SKIP_TAG,),
}
_MARK = "__platform_skip_tags__"
_PLATFORM_TAGS = (WINDOWS_NATIVE_SKIP_TAG, MAC_NATIVE_SKIP_TAG)
_RUNTIME = re.compile(
    r"skipTest\(\s*f?[\"']?\{?(WINDOWS_NATIVE|MAC_NATIVE|\[WINDOWS-NATIVE|\[MAC-NATIVE)")


def _marking(factory):
    def wrapped(*args, **kwargs):
        inner = factory(*args, **kwargs)
        reason = str(kwargs["reason"] if "reason" in kwargs else args[-1]).lstrip()
        tags = tuple(t for t in _PLATFORM_TAGS if reason.startswith(t))

        def decorate(obj):
            if tags:  # 條件在本機不成立時裝飾器原樣交回物件，故先記在物件上
                setattr(obj, _MARK, (*obj.__dict__.get(_MARK, ()), *tags))
            return inner(obj)

        return decorate

    return wrapped


def install() -> None:
    """包住 `unittest.skipIf`／`skipUnless`，讓每個被裝飾的物件記得理由裡的平台標籤。"""
    unittest.skipIf = _marking(_ORIGINAL[0])
    unittest.skipUnless = _marking(_ORIGINAL[1])


def uninstall() -> None:
    unittest.skipIf, unittest.skipUnless = _ORIGINAL


_ORIGINAL = (unittest.skipIf, unittest.skipUnless)


def _runtime_tags(func: object) -> tuple[str, ...]:
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError):
        return ()
    found = set()
    for hit in _RUNTIME.findall(source):
        found.add(WINDOWS_NATIVE_SKIP_TAG if "WINDOWS" in hit else MAC_NATIVE_SKIP_TAG)
    return tuple(found)


def platform_tags(case: unittest.TestCase) -> set[str]:
    """一支測試身上的平台略過標籤（方法、整條類別繼承鏈、執行期 `skipTest`）。"""
    cls = type(case)
    method = getattr(cls, case._testMethodName, None)
    tags = set(getattr(method, _MARK, ()))
    for klass in cls.__mro__:
        tags.update(klass.__dict__.get(_MARK, ()))
    for func in (method, cls.__dict__.get("setUp")):
        if func is not None:
            tags.update(_runtime_tags(inspect.unwrap(func)))
    return tags


def predict(ledger_ids: set[str], tagged: Mapping[str, set[str]], profile_platform: str,
            exempt: Iterable[str]) -> tuple[int, list[str], list[str]]:
    """純函式：回 `(估計略過數, 落款缺的新 id, 落款有但樹上已沒有的 id)`。

    `tagged`＝現在樹上每支測試的 id → 平台標籤（沒有標籤的也在表上，值為空集合）。"""
    skips = set(SKIPPED_TAGS[profile_platform])
    now = {i for i, tags in tagged.items() if tags & skips}
    exempt = set(exempt)
    new = sorted(now - ledger_ids - exempt)
    gone = sorted(ledger_ids - set(tagged) - exempt)
    return len(ledger_ids) + len(new) - len(gone), new, gone


def problems(cases: Iterable[unittest.TestCase], *, ledger_path: Path | None = None,
             tree: str = "tools/tests") -> list[tuple[str, str]]:
    """回 `[(短名, 明細)]`；短名穩定（供快檢比對主樹舊紅），明細逐支列出。"""
    tagged = {case.id(): platform_tags(case) for case in cases}
    ledger = skip_runtime_report.load_skip_id_ledger(ledger_path)
    out: list[tuple[str, str]] = []
    for platform in SKIPPED_TAGS:
        profile = f"{tree}@{platform}"
        ids = skip_runtime_report.ledger_ids(ledger, profile)
        ceiling = skip_group_policy._RUNTIME_SKIP_CEILING.get(profile)
        if ids is None or ceiling is None:
            continue  # 沒有落款或沒有上限＝CI 那一腿也不判
        count, new, gone = predict(ids, tagged, platform, skip_runtime_report._M6_EXEMPT)
        limit = sum(ceiling.values())
        listing = "".join(f"\n     + {i}" for i in new) + "".join(f"\n     - {i}" for i in gone)
        if count > limit:
            out.append((f"{profile} 略過數超過上限",
                        f"{profile} 估計略過 {count} 支 > 上限 {limit}：{listing}"))
        if new or gone:
            out.append((f"{profile} 略過 id 落款不符",
                        f"{profile} 略過 id 與 skip_id_ledger.json 落款不符"
                        f"（多 {len(new)}、少 {len(gone)}）：{listing}"))
    return out
