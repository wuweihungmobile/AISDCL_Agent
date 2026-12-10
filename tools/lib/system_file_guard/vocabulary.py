"""系統檔保護守衛的詞彙表：常數、動詞表、正規式（純資料，無邏輯；TCS-SystemFileGuard-20261210）。"""

from __future__ import annotations

import re
from typing import NamedTuple

GUARD_OFF_ENV = "AUTOSDD_SYSFILE_GUARD_OFF"
UNATTENDED_ENV = (
    "AUTOSDD_UNATTENDED"  # 與 tools/lib/unattended_authz.py 同值；此處不 import 以保純函式零相依
)
EXIT_MARK = "sysfile-ok"
MIN_REASON_CHARS = 8
MAX_DEPTH = 3

#: 受保護根（正規化後：小寫、`/` 分隔）。系統磁碟機根另判（只保護直屬項）。
_WIN_DRIVE = "c:"
_WIN_ROOTS = (
    "c:/windows",  # platform-ok: 判準詞彙（受保護根字面，純字串比對）
    "c:/program files",  # platform-ok: 同上
    "c:/program files (x86)",  # platform-ok: 同上
    "c:/programdata",  # platform-ok: 同上
)
_POSIX_ROOTS = (
    "/system",
    "/library",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
    "/private/etc",
    "/boot",
    "/lib",
    "/lib64",
    "/opt",
    "/applications",
    "/var",
)
_POSIX_TEMP_EXCEPT = ("/var/folders", "/private/var/folders", "/var/tmp")
_POSIX_ALLOWED = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/var/tmp")
_WIN_ALLOWED = ("d:/tmp",)  # platform-ok: 判準詞彙（允許根字面，純字串比對）
#: 不論 env 有沒有給值都認的允許形態（使用者暫存／本工具鏈家目錄）。
_ALLOWED_RE = re.compile(
    r"^(?:[a-z]:/users/[^/]+/appdata/local/temp"
    r"|[a-z]:/users/[^/]+/\.(?:claude|autosdd)"
    r"|/(?:users|home)/[^/]+/\.(?:claude|autosdd))(?:/|$)"
)

#: 區域變數名 → 符號根（env 沒給值時的退路，讓判準不依賴本機）。
_WIN_KNOWN = {
    "windir": "c:/windows",  # platform-ok: 判準詞彙（變數名→符號根，純字串）
    "systemroot": "c:/windows",  # platform-ok: 同上
    "programfiles": "c:/program files",  # platform-ok: 同上
    "programfiles(x86)": "c:/program files (x86)",  # platform-ok: 同上
    "programdata": "c:/programdata",  # platform-ok: 同上
    "allusersprofile": "c:/programdata",  # platform-ok: 同上
    "systemdrive": "c:",
    "homedrive": "c:",
}
_SYMBOLIC = {  # 名稱 → (env 鍵候選, 符號根, 子路徑)
    "temp": (("TEMP", "TMP", "TMPDIR"), "<temp>", ""),
    "tmp": (("TMP", "TEMP", "TMPDIR"), "<temp>", ""),
    "tmpdir": (("TMPDIR", "TMP", "TEMP"), "<temp>", ""),
    "userprofile": (("USERPROFILE", "HOME"), "<home>", ""),
    "home": (("HOME", "USERPROFILE"), "<home>", ""),
    "localappdata": (("LOCALAPPDATA",), "<home>", "/appdata/local"),
    "appdata": (("APPDATA",), "<home>", "/appdata/roaming"),
    "claude_project_dir": (("CLAUDE_PROJECT_DIR",), "<proj>", ""),
}

# ---- 動詞表（小寫；別名與 POSIX 名併表，路徑語意由方言決定） ----
_DELETE = frozenset(
    "remove-item ri rm rmdir rd del erase unlink shred truncate clear-content clc".split()
)
_MOVE = frozenset("move-item mi mv move rename-item rni ren rename".split())
_WRITE = frozenset(
    "set-content add-content ac out-file set-acl icacls cacls attrib chmod chown chgrp chattr "
    "tee dd set-itemproperty sp clear-itemproperty".split()
)
_DEST = frozenset("copy-item cpi cp copy xcopy robocopy rsync install ln mklink".split())
#: 這幾個動詞有純查詢形態（REQ-SFG-05 唯讀放行），只有帶修改旗標才算寫。
_WRITE_NEEDS = {
    "icacls": re.compile(
        r"[/-](?:grant|deny|remove|setowner|reset|inheritance|restore|setintegritylevel)\b", re.I
    ),
    "cacls": re.compile(r"[/-](?:g|e|p|r|d)\b", re.I),
    "attrib": re.compile(r"(?:^|\s)[+-][rsha]\b", re.I),
}
_REGISTRY_VERBS = frozenset(
    "set-itemproperty new-itemproperty remove-item remove-itemproperty clear-itemproperty "
    "rename-itemproperty move-itemproperty copy-itemproperty new-item set-item "
    "sp rp ri rm del ni si".split()
)
_ALWAYS_BAD = {  # 動詞 → 說明（不論參數）
    "bcdedit": "開機設定",
    "diskpart": "磁碟分割",
    "takeown": "取得檔案擁有權",
    "sudo": "POSIX 提權",
    "runas": "提權執行",
    "remove-service": "刪除服務",
    "remove-appxpackage": "移除套件",
    "remove-appxprovisionedpackage": "移除套件",
    "uninstall-package": "移除套件",
    "uninstall-windowsfeature": "移除功能",
    "remove-windowsfeature": "移除功能",
    "remove-windowscapability": "移除功能",
    "remove-windowsdriver": "移除驅動",
    "disable-windowsoptionalfeature": "停用功能",
    "clear-eventlog": "清除事件記錄",
    "remove-eventlog": "移除事件記錄",
    "format-volume": "格式化磁碟",
    "clear-disk": "清除磁碟",
    "remove-partition": "刪除分割",
    "initialize-disk": "初始化磁碟",
    "fdisk": "磁碟分割",
    "parted": "磁碟分割",
    "mkfs": "格式化磁碟",
}
#: 動詞 → 命中必須同時出現的參數樣式（在原文參數文字上比對）。
_VERB_ARG_BAD = {
    "sc": (re.compile(r"^\s*(?:\\\\\S+\s+)?(?:delete|config)\b", re.I), "服務刪除／設定"),
    "winget": (re.compile(r"^\s*uninstall\b", re.I), "套件移除"),
    "msiexec": (re.compile(r"(?:^|\s)[/-](?:x|uninstall)(?![a-z])", re.I), "安裝套件移除"),
    "dism": (re.compile(r"(?:^|\s)[/-](?:remove-\w+|disable-feature)\b", re.I), "映像／功能移除"),
    "pnputil": (
        re.compile(r"(?:^|\s)[/-](?:delete-driver|remove-device|disable-device|delete|d)\b", re.I),
        "驅動刪除",
    ),
    "wevtutil": (re.compile(r"(?:^|\s)[/-]?(?:cl|clear-log)\b", re.I), "事件記錄清除"),
    "vssadmin": (re.compile(r"^\s*delete\b", re.I), "磁碟區陰影複製刪除"),
    "cipher": (re.compile(r"(?:^|\s)/w\b", re.I), "磁碟空間覆寫"),
    "set-service": (re.compile(r"-StartupType\s*:?\s*['\"]?Disabled", re.I), "停用服務"),
    "format": (re.compile(r"^\s*[a-z]:", re.I), "格式化磁碟"),
    "diskutil": (
        re.compile(r"^\s*(?:erase\w*|partition\w*|apfs\s+delete\w*|secure\w*)", re.I),
        "磁碟抹除",
    ),
}
_HIVE_RE = re.compile(
    r"\b(?:HKLM|HKCR|HKU|HKEY_LOCAL_MACHINE|HKEY_CLASSES_ROOT|HKEY_USERS)\b", re.I
)
_REG_EXE_BAD_RE = re.compile(r"^\s*(?:add|delete|copy|restore|load|unload|import|save)\b", re.I)
_REG_EXE_ANYPATH = re.compile(r"^\s*(?:import|restore|load|unload)\b", re.I)
_PROJECT_TASK_PREFIXES = ("autosdd_", "autoclaude")
_VALUE_FLAGS = frozenset(
    "-filter -include -exclude -encoding -stream -newname -credential -erroraction".split()
)
_PREFIX_WORDS = frozenset(
    "sudo xargs exec command env nohup time then do else -exec -execdir foreach-object foreach % "
    "where-object if elseif".split()
)
_BASE64_RE = re.compile(r"^[A-Za-z0-9+/]{8,}={0,2}$")

_CMD_WORD_RE = re.compile(
    r"(?<![\w\-.\\/:$%@])([A-Za-z][\w\-]*(?:\([\w]+\))?)(?:\.exe|\.com)?(?![\w\-])"
)
_SPLIT_STMT_RE = re.compile(r"\|\||&&|;|\n|(?<![>&])&(?![&>])")
_ENV_PS_RE = re.compile(r"\$\{env:([^}]+)\}|\$env:([A-Za-z_][\w]*)", re.I)
_ENV_PCT_RE = re.compile(r"%([A-Za-z_][\w()]*)%")
_ENV_SH_RE = re.compile(r"\$\{(\w+)\}|\$(\w+)")


class SysFileHit(NamedTuple):
    rule: str  # 例：REQ-SFG-01
    fragment: str  # 命中的路徑或動詞片段
    detail: str  # 一句人話
