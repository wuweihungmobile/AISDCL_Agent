"""在 Windows 上估 Linux／macOS 會略過哪幾支根層測試（OI-20261225-009）。

WHY：略過數上限與 M6 id 集合只在各平台實跑時才數得到；新增只在 Windows 跑的測試時，本機全套是綠的，
要等 GitHub 彙總腿才紅（`e2915c70`：Linux 94 > 83）。略過的平台語意寫在理由開頭的標籤上
（`[WINDOWS-NATIVE-ONLY]`／`[MAC-NATIVE-ONLY]`），而「Windows 專屬的略過必須帶標籤」另有鎖守著，
所以在 Windows 上記下每個裝飾器帶的標籤，就能算出別的平台的略過集合。

判準全部沿用既有的那一份：上限＝`skip_group_policy._RUNTIME_SKIP_CEILING`、id 落款＝
`skip_runtime_report` 讀的 `skip_id_ledger.json`、豁免＝`_M6_EXEMPT`。本檔不定義任何上限。

用法：**探索測試模組之前** `install()`，探索完把 suite 交給 `problems()`。
看得到：裝飾器；`skipTest`／`raise SkipTest` 的理由裡（直寫、常數、`模組.常數`）帶標籤，且寫在
測試本體、`setUp`／`setUpClass`（含 `super()` 接到的基底）、`setUpModule`，或它們呼叫的
`self.`／`cls.`／`super().` 方法與同模組函式裡。

看不到（樹上出現時要改寫成裝飾器或直寫理由）：理由先存進區域變數或當參數傳給輔助函式、
別的模組的輔助函式、`skipTest` 以外的間接呼叫（`getattr`、存進屬性的函式）、不帶任何標籤的略過；
略過外面的條件不求值（寫了平台標籤就算那個平台的略過）。
"""

from __future__ import annotations

import ast
import functools
import inspect
import sys
import unittest
from collections.abc import Iterable, Mapping
from pathlib import Path

import skip_group_policy
import skip_runtime_report
from skip_tag_policy import (
    ALL_SKIP_TAGS,
    MAC_NATIVE_SKIP_TAG,
    TOOL_ABSENCE_SKIP_TAG,
    WINDOWS_NATIVE_SKIP_TAG,
)

#: 剖面 → 在那個平台上會略過的標籤
SKIPPED_TAGS: Mapping[str, tuple[str, ...]] = {
    "linux": (WINDOWS_NATIVE_SKIP_TAG, MAC_NATIVE_SKIP_TAG),
    "darwin": (WINDOWS_NATIVE_SKIP_TAG,),
}
_MARK = "__platform_skip_tags__"
_PLATFORM_TAGS = (WINDOWS_NATIVE_SKIP_TAG, MAC_NATIVE_SKIP_TAG)
#: 理由裡以名字引用標籤常數時的對照（解不出值時的退路）
_TAG_NAMES = {
    "WINDOWS_NATIVE_SKIP_TAG": WINDOWS_NATIVE_SKIP_TAG,
    "MAC_NATIVE_SKIP_TAG": MAC_NATIVE_SKIP_TAG,
    "TOOL_ABSENCE_SKIP_TAG": TOOL_ABSENCE_SKIP_TAG,
}


def _marking(factory):
    def wrapped(*args, **kwargs):
        inner = factory(*args, **kwargs)
        reason = str(kwargs["reason"] if "reason" in kwargs else args[-1]).lstrip()
        tags = tuple(t for t in ALL_SKIP_TAGS if reason.startswith(t))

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


def _parse(func: object) -> ast.Module | None:
    try:
        source = inspect.getsource(func)
        # 方法原始碼帶縮排：包一層 `if` 即可解析（`dedent` 遇到多行字串會失手）
        return ast.parse(f"if 1:\n{source}" if source[:1] in (" ", "\t") else source)
    except (OSError, TypeError, SyntaxError):
        return None


def _value(node: ast.AST, names: Mapping[str, object]) -> object:
    """`名字`／`模組.名字` 在該模組裡的值；解不出回 None。"""
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Attribute):
        return getattr(_value(node.value, names), node.attr, None)
    return None


def _tags_in(expr: ast.AST, names: Mapping[str, object]) -> set[str]:
    """一個略過理由運算式裡出現的標籤。"""
    found: set[str] = set()
    for node in ast.walk(expr):
        if isinstance(node, ast.Constant):
            text = node.value
        else:
            name = getattr(node, "id", getattr(node, "attr", ""))
            text = _TAG_NAMES.get(name) or _value(node, names)
        if isinstance(text, str):
            found.update(t for t in ALL_SKIP_TAGS if t in text)
    return found


@functools.cache  # `setUp` 之類被幾百支測試共用，只解析一次
def _calls(func: object) -> tuple[set[str], list[tuple[str, str]]]:
    """回（本函式裡略過呼叫帶的標籤, 它呼叫的 `(種類, 名字)`；種類＝self｜super｜module）。"""
    tree = _parse(func)
    tags: set[str] = set()
    calls: list[tuple[str, str]] = []
    names = getattr(func, "__globals__", {})
    for node in ast.walk(tree) if tree else ():
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        last = getattr(target, "attr", getattr(target, "id", ""))
        if last in ("skipTest", "SkipTest"):
            for arg in (*node.args, *(k.value for k in node.keywords)):
                tags.update(_tags_in(arg, names))
        elif isinstance(target, ast.Name):
            calls.append(("module", target.id))
        elif isinstance(target, ast.Attribute):
            owner = target.value
            if isinstance(owner, ast.Name) and owner.id in ("self", "cls"):
                calls.append(("self", target.attr))
            elif isinstance(owner, ast.Call) and getattr(owner.func, "id", "") == "super":
                calls.append(("super", target.attr))
    return tags, calls


def _lookup(cls: type, name: str, after: type | None = None) -> tuple[type | None, object]:
    """MRO 上（`after` 之後）第一個自己定義 `name` 的類別與那支函式；不進 `unittest` 本身。"""
    mro = cls.__mro__
    for klass in mro[mro.index(after) + 1 if after else 0:]:
        if name in klass.__dict__ and not klass.__module__.startswith("unittest"):
            raw = klass.__dict__[name]
            func = inspect.unwrap(getattr(raw, "__func__", raw))
            return klass, func if inspect.isfunction(func) else None  # 可呼叫物件沒有原始碼可看
    return None, None


def _runtime_tags(func: object, cls: type | None = None, owner: type | None = None,
                  seen: set | None = None) -> tuple[str, ...]:
    """`func` 與它呼叫到的輔助方法／同模組函式裡，執行期略過帶的標籤。"""
    seen = set() if seen is None else seen
    if func is None or func in seen:
        return ()
    seen.add(func)
    tags, calls = _calls(func)
    module = getattr(func, "__module__", None)
    for kind, name in calls:
        if kind == "module":
            callee = getattr(func, "__globals__", {}).get(name)
            if inspect.isfunction(callee) and callee.__module__ == module:
                tags.update(_runtime_tags(callee, cls, None, seen))
        elif cls is not None and (kind == "self" or owner is not None):
            where, callee = _lookup(cls, name, owner if kind == "super" else None)
            tags.update(_runtime_tags(callee, cls, where, seen))
    return tuple(tags)


def platform_tags(case: unittest.TestCase) -> set[str]:
    """一支測試身上的略過標籤（裝飾器、整條類別繼承鏈、執行期略過）。"""
    cls = type(case)
    method = getattr(cls, case._testMethodName, None)
    tags = set(getattr(method, _MARK, ()))
    for klass in cls.__mro__:
        tags.update(klass.__dict__.get(_MARK, ()))
    seen: set = set()
    for name in (case._testMethodName, "setUp", "asyncSetUp", "setUpClass"):
        where, func = _lookup(cls, name)
        tags.update(_runtime_tags(func, cls, where, seen))
    module = sys.modules.get(cls.__module__)
    tags.update(_runtime_tags(getattr(module, "setUpModule", None), None, None, seen))
    return tags


def predict(ledger_ids: set[str], tagged: Mapping[str, set[str]], profile_platform: str,
            exempt: Iterable[str]) -> tuple[int, list[str], list[str]]:
    """純函式：回 `(估計略過數, 落款缺的新 id, 落款有但這個平台已不會略過的 id)`。

    `tagged`＝現在樹上每支測試的 id → 略過標籤（沒有標籤的也在表上，值為空集合）。已不會略過
    ＝樹上沒這支，或它還在卻不帶這個平台的標籤；帶缺工具之類非平台標籤的不算（那由實跑決定）。"""
    skips = set(SKIPPED_TAGS[profile_platform])
    now = {i for i, tags in tagged.items() if tags & skips}
    exempt = set(exempt)
    new = sorted(now - ledger_ids - exempt)
    gone = sorted(
        i for i in ledger_ids - exempt
        if i not in tagged or not (tagged[i] & skips or tagged[i] - set(_PLATFORM_TAGS)))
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
