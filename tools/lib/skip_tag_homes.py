"""平台類略過標籤的字面，與「這支測試只在哪些平台跑得到」。輕量：匯入時不讀檔、不起行程。

WHY 獨立成檔：非綠守衛在執行期（推送、收工、哨兵巡邏）要認這些標籤；`skip_tag_policy` 匯入時會起
子行程問 SDD 最新版號，認個標籤不得因此多起一支行程（零 token 巡邏模擬抓到，2026-12-25）。
"""
from __future__ import annotations

WINDOWS_NATIVE_SKIP_TAG = "[WINDOWS-NATIVE-ONLY]"
POSIX_NATIVE_SKIP_TAG = "[POSIX-NATIVE-ONLY]"
MAC_NATIVE_SKIP_TAG = "[MAC-NATIVE-ONLY]"

#: 標籤 → 唯一跑得到它的平台（`sys.platform` 的值；標籤語意的直接編碼）。
TAG_HOME_PLATFORMS: dict[str, tuple[str, ...]] = {
    WINDOWS_NATIVE_SKIP_TAG: ("win32",),
    MAC_NATIVE_SKIP_TAG: ("darwin",),
    POSIX_NATIVE_SKIP_TAG: ("darwin", "linux"),
}


def home_platforms(reason: str) -> tuple[str, ...]:
    """這句略過理由說它只在哪些平台跑得到；最前面沒有平台標籤回空。"""
    text = reason.lstrip()
    return next((p for t, p in TAG_HOME_PLATFORMS.items() if text.startswith(t)), ())
