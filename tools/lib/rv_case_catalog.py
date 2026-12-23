"""RealVerify 案例中繼資料的跨套件資料面（OI-20261208-018）。

openitems 要知道案例的種類、牆鐘、延後性質與斷言鍵，但不得 import realverify（realverify/cases 依賴
openitems，再反向就成環）。本檔扁平、只依賴標準庫，做兩件事：
  · `describe_info`／`describe_meta`：對案例物件（duck typing）取宣告的純函式；realverify 端
    （`catalog` 子指令、`coverage_sources.case_meta`）與 openitems 共用同一份推導；
  · `load`：跑 `tools/realverify.py catalog` 子行程取全部案例（每行程快取一次）。
取不到就拋 `RuntimeError`，不回空表：空表會讓「案例未登記」與「量不到」混為一談。
"""
from __future__ import annotations

import functools
import json
import subprocess
import sys
from pathlib import Path

_CLI = Path(__file__).resolve().parents[1] / "realverify.py"
_WALL_NAMES = ("WALL_SECONDS", "MIN_WALL_SECONDS", "DESIGNED_WAIT_SECONDS")
LOAD_TIMEOUT_SECONDS = 180


def describe_info(case) -> dict:
    """驅動器要的宣告：模組常數為主；`declared_wall_seconds` 是牆鐘常數的最大值（沒宣告＝None）。"""
    fn = case.fn
    mod = sys.modules.get(getattr(fn, "__module__", ""))
    declared = [getattr(mod, k) for k in _WALL_NAMES
                if isinstance(getattr(mod, k, None), int)]
    return {"family": case.family, "long": bool(case.long),
            "kind": getattr(mod, "KIND", "normal") if mod else "normal",
            "declared_wall_seconds": max(declared) if declared else None,
            "sources": list(getattr(mod, "SOURCES", ()) if mod else ()),
            "needs_quiet_window": bool(_deferral(fn, mod, "NEEDS_QUIET_WINDOW")),
            "spends_claude_tokens": bool(_deferral(fn, mod, "SPENDS_CLAUDE_TOKENS"))}


def _deferral(fn, mod, name: str) -> bool:
    """延後性質宣告：案例函式屬性優先（同模組案例性質不同時；沿 `__wrapped__` 往內找，因為
    `sched=True` 會再包一層），其次模組常數，缺＝保守 True。"""
    while fn is not None:
        if name in getattr(fn, "__dict__", {}):
            return vars(fn)[name]
        fn = getattr(fn, "__wrapped__", None)
    return getattr(mod, name, True)


def describe_meta(case, registry: dict) -> dict:
    """覆蓋帳與結案判準要的宣告：`kind`／`min_wall`／`designed`／`asserts`／`carrier`／`due`／`refs`。

    來源優先序：案例函式屬性（`px()` 掛上）＞ 案例模組常數。模組常數以「同一模組只登記一個
    案例」為前提（多案例模組的常數不屬於任何單一案例，不採信）。"""
    fn = case.fn
    mod = sys.modules.get(fn.__module__)
    single = sum(1 for x in registry.values() if x.fn.__module__ == fn.__module__) == 1

    def pick(name: str):
        f = fn  # `@case(sched=True)` 會用 functools.wraps 包整案：宣告掛在原函式，沿 __wrapped__ 找
        while f is not None:
            if hasattr(f, name):
                return getattr(f, name)
            f = getattr(f, "__wrapped__", None)
        return getattr(mod, name, None) if (mod and single) else None

    kind = pick("KIND") or ("long" if case.long else "normal")
    return {"kind": kind, "long": case.long, "min_wall": pick("MIN_WALL_SECONDS"),
            "designed": pick("DESIGNED_WAIT_SECONDS"),
            "asserts": tuple(pick("ASSERTS") or ()), "carrier": pick("CARRIER"), "due": pick("DUE"),
            "refs": tuple(case.refs)}


def _python() -> str:
    exe = Path(sys.executable)  # 排程行程是 pythonw：換同目錄 python.exe 才接得到 stdout
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return sys.executable


@functools.lru_cache(maxsize=2)
def load(derived: bool = False) -> dict[str, dict]:
    """`{case_id: {"info": describe_info, "meta": describe_meta}}`。`derived=True` 時 `info`
    另帶機械推導的 `derived_sources`（REQ-WP-125；多花數秒，只有 stale-pass 掃描要）。"""
    argv = [_python(), str(_CLI), "catalog", *(["--derived"] if derived else [])]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=LOAD_TIMEOUT_SECONDS, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"案例目錄取不到：{exc.__class__.__name__}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"案例目錄取不到：rc={proc.returncode} {proc.stderr.strip()[-500:]}")
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError(f"案例目錄不是 JSON：{proc.stdout[-300:]!r}") from exc


def case_meta(case_id: str) -> dict:
    """案例宣告（同 `coverage_sources.case_meta`）；回 `{}` 表示案例未登記。"""
    entry = load().get(case_id)
    if entry is None:
        return {}
    meta = dict(entry["meta"])
    meta.update(asserts=tuple(meta["asserts"]), refs=tuple(meta["refs"]))
    return meta
