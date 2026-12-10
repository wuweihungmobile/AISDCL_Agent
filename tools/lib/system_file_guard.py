"""系統檔與專案外檔案保護守衛的判準函式庫（TCS-SystemFileGuard-20261210，OI-20261210-011）。

掌舵者 2026-12-10 直接指令（sid ba43ac72）原文：「你怎會去刪到這些檔案, 你模型要去避免!
包含其他系統檔! 除非我請你去查或我同意刪除, 請務必改善!」——沒經掌舵者同意，模型連一個系統檔
都不准刪、改。

純函式：輸入 `(tool_name, tool_input, env, cwd)`，輸出命中清單；**不起子行程、不碰檔案系統**
（單次判定遠小於 50 ms）。宿主 hook＝`.claude/hooks/block_destructive_git.py`，只呼叫
`block_message_for()`。

判準不依賴執行它的作業系統（鐵律三）：PowerShell 指令套 Windows 路徑規則、Bash 指令套 POSIX
規則；路徑一律以字串正規化（`/` 分隔、全小寫、`posixpath.normpath`），不用 `os.path`。

規則編號（與契約一致）：REQ-SFG-01 系統根禁刪改／02 系統破壞性動詞／03 提權與編碼隱藏／
04 專案外刪除／06 Write·Edit·NotebookEdit 路徑；REQ-SFG-05（唯讀放行）＝不列入任何動詞表即放行。
出口 REQ-SFG-07：行尾真註解 `# sysfile-ok: <同意座標，至少 8 字>`；`AUTOSDD_UNATTENDED` 有設時無效；
總開關 `AUTOSDD_SYSFILE_GUARD_OFF`（只讀傳入的 env，即 hook 行程自己的環境）。

誠實劃界（契約 §6）：擋得到＝工具呼叫字串內直接寫出的指令與 Write／Edit 路徑、EncodedCommand 解碼後
內容；擋不到＝先寫成腳本再執行、解析不到的變數與相對路徑（fail-open）、程式內部的 `os.remove`、
以完整路徑呼叫的執行檔（`C:\\...\\sc.exe`）。
"""

from __future__ import annotations

import base64
import binascii
import posixpath
import re
from collections.abc import Mapping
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
_WIN_ROOTS = ("c:/windows", "c:/program files", "c:/program files (x86)", "c:/programdata")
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
_WIN_ALLOWED = ("d:/tmp",)
#: 不論 env 有沒有給值都認的允許形態（使用者暫存／本工具鏈家目錄）。
_ALLOWED_RE = re.compile(
    r"^(?:[a-z]:/users/[^/]+/appdata/local/temp"
    r"|[a-z]:/users/[^/]+/\.(?:claude|autosdd)"
    r"|/(?:users|home)/[^/]+/\.(?:claude|autosdd))(?:/|$)"
)

#: 區域變數名 → 符號根（env 沒給值時的退路，讓判準不依賴本機）。
_WIN_KNOWN = {
    "windir": "c:/windows",
    "systemroot": "c:/windows",
    "programfiles": "c:/program files",
    "programfiles(x86)": "c:/program files (x86)",
    "programdata": "c:/programdata",
    "allusersprofile": "c:/programdata",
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


# ======================================================================
# 遮蔽：引號字串與註解換成等長空白（位置一一對應），並蒐集註解
# ======================================================================
def _blank_heredocs(text: str) -> str:
    """POSIX heredoc 本體是資料不是指令：換成等長空白（換行保留）。"""
    for m in reversed(list(re.finditer(r"<<(-?)\s*(['\"]?)(\w+)\2", text))):
        if text[m.start() - 1 : m.start()] == "<" or text[m.end() : m.end() + 1] == "<":
            continue  # <<< here-string
        nl = text.find("\n", m.end())
        if nl == -1:
            continue
        pat = re.compile(
            r"^" + (r"\t*" if m.group(1) else "") + re.escape(m.group(3)) + r"[ \t]*$", re.M
        )
        end = pat.search(text, nl + 1)
        stop = end.start() if end else len(text)
        body = text[nl + 1 : stop]
        text = text[: nl + 1] + re.sub(r"[^\n]", " ", body) + text[stop:]
    return text


def _mask(text: str, win: bool) -> tuple[str, list[tuple[int, str]]]:
    """回 (遮蔽後字串, [(註解起點, 註解全文)])。換行保留。"""
    if not win:
        text = _blank_heredocs(text)
    out = list(text)
    comments: list[tuple[int, str]] = []
    n, i = len(text), 0
    while i < n:
        c = text[i]
        if c == "@" and i + 1 < n and text[i + 1] in "'\"" and text[i + 2 : i + 3] in ("\n", "\r"):
            q = text[i + 1]
            end = text.find(f"\n{q}@", i + 2)
            j = (end + 3) if end != -1 else n
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif c == "<" and text[i + 1 : i + 2] == "#" and win:
            end = text.find("#>", i + 2)
            j = (end + 2) if end != -1 else n
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif c in "'\"":
            j = i + 1
            while j < n:
                d = text[j]
                if c == "'" and win and d == "'" and text[j + 1 : j + 2] == "'":
                    j += 2
                    continue
                if c == '"' and ((win and d == "`") or (not win and d == "\\")):
                    j += 2
                    continue
                if d == c:
                    break
                j += 1
            end = min(j, n - 1)
            for k in range(i + 1, end):
                if text[k] != "\n":
                    out[k] = " "
            i = end + 1
        elif c == "#" and (i == 0 or text[i - 1] in " \t\r\n;(|&"):
            j = text.find("\n", i)
            j = n if j == -1 else j
            comments.append((i, text[i:j]))
            for k in range(i, j):
                out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out), comments


def _exempt_lines(text: str, masked: str, comments: list[tuple[int, str]]) -> set[int]:
    """有「行尾真註解 `# sysfile-ok: <理由≥8字>`」的行號集合（獨立註解行不算）。"""
    ok: set[int] = set()
    for pos, body in comments:
        m = re.match(r"#\s*" + EXIT_MARK + r":\s*(.*)$", body.rstrip("\r"))
        if not m or len(m.group(1).strip()) < MIN_REASON_CHARS:
            continue
        line_start = text.rfind("\n", 0, pos) + 1
        if masked[line_start:pos].strip():  # 註解前面有程式碼才是「行尾」
            ok.add(text.count("\n", 0, pos))
    return ok


# ======================================================================
# 路徑解析與正規化
# ======================================================================
def _env_get(env: Mapping[str, str], name: str) -> str | None:
    low = name.lower()
    for k, v in env.items():
        if k.lower() == low and v:
            return v
    return None


def _norm_win(p: str) -> str | None:
    s = p.replace("\\", "/")
    if s.lower().startswith("//?/unc/"):
        s = "//" + s[8:]
    elif s.startswith("//?/") or s.startswith("//./"):
        s = s[4:]
    sl = s.lower()
    m = re.match(r"^(?:/)?(windows|program files(?: \(x86\))?|programdata)(?:/|$)", sl)
    if m and not re.match(r"^[a-z]:", sl) and not sl.startswith("//"):
        sl = _WIN_DRIVE + "/" + sl.lstrip("/")
    if sl.startswith("<"):
        end = sl.find(">")
        head, rest = sl[: end + 1], sl[end + 1 :]
        return head + (posixpath.normpath(rest) if rest.strip("/") else "")
    if sl.startswith("//"):
        return "//" + posixpath.normpath(sl[2:]).lstrip("/")
    m = re.match(r"^([a-z]:)(/.*|)$", sl)
    if not m:
        return None
    rest = posixpath.normpath(m.group(2)) if m.group(2).strip("/") else ""
    rest = rest.replace("progra~1", "program files").replace("progra~2", "program files (x86)")
    return m.group(1) + rest.replace("/progra~1", "/program files").replace(
        "/progra~2", "/program files (x86)"
    )


def _norm_posix(p: str) -> str | None:
    s = p.lower()
    if s.startswith("<"):
        end = s.find(">")
        rest = s[end + 1 :]
        return s[: end + 1] + (posixpath.normpath(rest) if rest.strip("/") else "")
    if not s.startswith("/"):
        return None
    return posixpath.normpath(re.sub(r"^/{2,}", "/", s))


def _expand(tok: str, win: bool, env: Mapping[str, str]) -> str | None:
    """展開已知環境變數與 `~`；展開後仍殘留變數＝解析不到（回 None，fail-open）。"""

    def known(name: str) -> str | None:
        low = name.lower()
        if win and low in _WIN_KNOWN:
            return _WIN_KNOWN[low]
        if low in _SYMBOLIC:
            keys, sym, sub = _SYMBOLIC[low]
            for k in keys:
                v = _env_get(env, k)
                if v:
                    return _norm_for(v, win) or v
            return sym + sub
        return None

    def sub_ps(m: re.Match) -> str:
        r = known(m.group(1) or m.group(2))
        return r if r is not None else "\x00"

    def sub_sh(m: re.Match) -> str:
        r = known(m.group(1) or m.group(2))
        return r if r is not None else "\x00"

    if win:
        tok = _ENV_PS_RE.sub(sub_ps, tok)
        tok = _ENV_PCT_RE.sub(lambda m: known(m.group(1)) or "\x00", tok)
    else:
        tok = _ENV_SH_RE.sub(sub_sh, tok)
    if tok == "~" or tok.startswith(("~/", "~\\")):
        tok = (known("home") or "<home>") + tok[1:]
    if "\x00" in tok or "$" in tok:
        return None
    return tok


def _norm_for(p: str, win: bool) -> str | None:
    return _norm_win(p) if win else _norm_posix(p)


def _resolve(tok: str, win: bool, env: Mapping[str, str]) -> str | None:
    """token → 正規化絕對路徑；相對路徑、旗標、解析不到者回 None。"""
    t = tok.strip().strip("\"'")
    if not t or (t.startswith("-") and len(t) > 1 and t[1].isalpha()):
        return None
    x = _expand(t, win, env)
    if x is None:
        return None
    return _norm_for(x, win)


def _under(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip("/") + "/")


def _protected_root(p: str, win: bool) -> str | None:
    """REQ-SFG-01：回命中的受保護根（人話），否則 None。"""
    if win:
        if p == _WIN_DRIVE or re.fullmatch(re.escape(_WIN_DRIVE) + r"/[^/]+", p):
            return "系統磁碟機根"
        for r in _WIN_ROOTS:
            if _under(p, r):
                return r
        return None
    if p == "/":
        return "/"
    for r in _POSIX_TEMP_EXCEPT:
        if _under(p, r):
            return None
    for r in _POSIX_ROOTS:
        if _under(p, r):
            return r
    return None


def _allowed_roots(win: bool, env: Mapping[str, str], cwd: str | None) -> list[str] | None:
    """REQ-SFG-04 允許根；沒有任何專案根線索（env 與 cwd 皆無）回 None＝本層停用（fail-open）。"""
    roots = ["<temp>", "<proj>", "<home>/.autosdd", "<home>/.claude", "<home>/appdata/local/temp"]
    roots += list(_WIN_ALLOWED if win else _POSIX_ALLOWED)
    roots += list(_POSIX_ALLOWED)
    roots += list(_WIN_ALLOWED)
    anchors = 0
    for key in ("CLAUDE_PROJECT_DIR", "TEMP", "TMP", "TMPDIR"):
        v = _env_get(env, key)
        n = _norm_for(v, win) if v else None
        if n:
            roots.append(n)
            anchors += key == "CLAUDE_PROJECT_DIR"
    home = _env_get(env, "USERPROFILE") or _env_get(env, "HOME")
    hn = _norm_for(home, win) if home else None
    if hn:
        roots += [hn + "/.autosdd", hn + "/.claude"]
    if cwd:
        n = _norm_for(cwd, win)
        if n:
            roots.append(n)
            anchors += 1
    return roots if anchors else None


# ======================================================================
# 敘述切割與語彙
# ======================================================================
def _tokens(args: str) -> list[str]:
    """把原文參數切成 token（尊重引號；去掉引號字元、括號與逗號分隔）。"""
    toks: list[str] = []
    for m in re.finditer(r"""(?:"[^"]*"|'[^']*'|[^\s"'])+""", args):
        t = m.group(0).replace('"', "").replace("'", "")
        t = t.strip("(){};")
        if t.startswith("-") and ":" in t and len(t) > 2 and t[1].isalpha():
            t = t.split(":", 1)[1]  # -Path:C:\x
        toks.append(t)
    return [t for t in toks if t]


def _positionals(args: str, win: bool) -> list[str]:
    out, skip = [], False
    for t in _tokens(args):
        if skip:
            skip = False
            continue
        if t.lower() in _VALUE_FLAGS:
            skip = True
            continue
        if t.startswith("-") and len(t) > 1 and t[1].isalpha():
            continue
        if win and re.fullmatch(r"/[A-Za-z?]{1,3}", t):  # cmd 旗標 /q /s /f
            continue
        out.extend(x for x in (t.split(",") if win else [t]) if x)
    return out


def _is_command_position(masked_stmt: str, start: int) -> bool:
    before = re.split(r"[(){}]", masked_stmt[:start])[-1]
    words = before.replace("=", " ").split()
    return all(
        w.lower() in _PREFIX_WORDS or re.fullmatch(r"[A-Za-z_]\w*=\S*", w) or w in ("&", ".")
        for w in words
    )


def _find_candidates(masked: str, stmt_start: int, stmt_end: int, orig: str):
    seg = masked[stmt_start:stmt_end]
    for m in _CMD_WORD_RE.finditer(seg):
        if _is_command_position(seg, m.start()):
            name = m.group(1).lower()
            yield (
                name,
                orig[stmt_start + m.end() : stmt_end],
                orig[stmt_start + m.start() : stmt_end],
            )


def _statements(masked: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for m in _SPLIT_STMT_RE.finditer(masked):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(masked)))
    return spans


def _stages(masked: str, a: int, b: int) -> list[tuple[int, int]]:
    spans, pos = [], a
    for m in re.finditer(r"\|", masked[a:b]):
        spans.append((pos, a + m.start()))
        pos = a + m.end()
    spans.append((pos, b))
    return spans


# ======================================================================
# 核心掃描
# ======================================================================
def _scan_command(
    command: str, win: bool, env: Mapping[str, str], cwd: str | None, depth: int = 0
) -> list[tuple[int, SysFileHit]]:
    """回 [(行號, 命中)]；行號供出口逐行判定。"""
    masked, comments = _mask(command, win)
    exempt = _exempt_lines(command, masked, comments) if depth == 0 else set()
    allowed = _allowed_roots(win, env, cwd)
    hits: list[tuple[int, SysFileHit]] = []

    def line_of(pos: int) -> int:
        return command.count("\n", 0, pos)

    def add(pos: int, rule: str, frag: str, detail: str) -> None:
        h = SysFileHit(rule, frag.strip()[:120], detail)
        if not any(x[1] == h for x in hits):
            hits.append((line_of(pos), h))

    def check_paths(pos: int, verb: str, toks: list[str], layer1: bool, layer4: bool) -> None:
        for t in toks:
            p = _resolve(t, win, env)
            if p is None:
                continue
            root = _protected_root(p, win) if layer1 else None
            if root:
                add(pos, "REQ-SFG-01", f"{verb} {t}", f"系統根目錄（{root}）之下禁刪改")
            elif (
                layer4
                and (layer4 is True or t in layer4)
                and allowed is not None
                and not (any(_under(p, r) for r in allowed) or _ALLOWED_RE.match(p))
            ):
                add(pos, "REQ-SFG-04", f"{verb} {t}", "專案外絕對路徑禁刪除／移動")

    for a, b in _statements(masked):
        stages = _stages(masked, a, b)
        prior_tokens: list[str] = []
        for sa, sb in stages:
            seg_orig = command[sa:sb]
            # 重導向到受保護路徑（覆寫／附加）
            for m in re.finditer(r"(?<![-=<>])(?:\d|\*)?>{1,2}(?![&>])\s*", masked[sa:sb]):
                tt = _tokens(command[sa + m.end() : sb])[:1]
                if tt:
                    check_paths(sa + m.start(), ">", tt, True, False)
            stage_tokens = _tokens(seg_orig)
            for name, args, full in _find_candidates(masked, sa, sb, command):
                pos = sa
                base = name.removesuffix(".exe")
                _scan_verb(
                    base,
                    args,
                    full,
                    pos,
                    win,
                    env,
                    cwd,
                    depth,
                    command,
                    prior_tokens,
                    check_paths,
                    add,
                )
            prior_tokens = prior_tokens + stage_tokens
    out = [(ln, h) for ln, h in hits if ln not in exempt]
    return out


def _scan_verb(verb, args, full, pos, win, env, cwd, depth, command, prior, check_paths, add):
    # ---- REQ-SFG-02／03：不論路徑的動詞 ----
    if verb in _ALWAYS_BAD or verb.startswith("mkfs"):
        add(
            pos,
            "REQ-SFG-03" if verb in ("runas",) else "REQ-SFG-02",
            verb,
            _ALWAYS_BAD.get(verb, "格式化磁碟"),
        )
    if verb in _VERB_ARG_BAD and _VERB_ARG_BAD[verb][0].search(args):
        add(pos, "REQ-SFG-02", full, _VERB_ARG_BAD[verb][1])
    if verb == "reg":
        if _REG_EXE_ANYPATH.search(args) or (
            _REG_EXE_BAD_RE.search(args) and _HIVE_RE.search(args)
        ):
            add(pos, "REQ-SFG-02", full, "HKLM／HKCR／HKU 登錄修改")
    if verb in _REGISTRY_VERBS and _HIVE_RE.search(args):
        add(pos, "REQ-SFG-02", full, "HKLM／HKCR／HKU 登錄修改")
    if verb in ("schtasks", "unregister-scheduledtask"):
        _scan_schtasks(verb, args, full, pos, command, add)
    if verb in ("start-process", "start", "saps") and re.search(
        r"-Verb[\s:]+['\"]?RunAs", args, re.I
    ):
        add(pos, "REQ-SFG-03", full, "提權執行（RunAs）")
    # ---- REQ-SFG-03：巢狀殼與編碼指令 ----
    if depth < MAX_DEPTH:
        for inner, inner_win in _nested(verb, args):
            for ln, h in _scan_command(inner, inner_win, env, cwd, depth + 1):
                add(pos, h.rule, h.fragment, h.detail + "（巢狀指令）")
    # ---- REQ-SFG-01／04：檔案動詞 ----
    if verb in _DELETE or verb in _MOVE:
        toks = _positionals(args, win) or _positionals(" ".join(prior), win)
        l4 = toks[:-1] if (verb in _MOVE and len(toks) >= 2) else toks
        check_paths(pos, verb, toks, True, l4 if verb in _MOVE else True)
    elif (verb in _WRITE and (verb not in _WRITE_NEEDS or _WRITE_NEEDS[verb].search(args))) or (
        verb == "sed" and re.search(r"(?:^|\s)(?:-[a-z]*i|--in-place)", args)
    ):
        check_paths(pos, verb, _positionals(args, win), True, False)
    elif verb in _DEST:
        toks = _positionals(args, win)
        if len(toks) >= 2:
            check_paths(pos, verb, [toks[-1]], True, False)
            if verb == "robocopy" and re.search(r"(?:^|\s)/mov(?:e)?\b", args, re.I):
                check_paths(pos, verb, toks[:1], True, False)
    elif verb == "find" and re.search(r"-delete\b|-exec\s+(?:\S*/)?rm\b", args):
        check_paths(pos, verb, _positionals(args, win)[:1], True, True)
    if verb == "dd":
        for t in _tokens(args):
            if t.lower().startswith("of="):
                check_paths(pos, verb, [t[3:]], True, False)


def _scan_schtasks(verb, args, full, pos, command, add):
    if verb == "schtasks" and not re.search(r"(?:^|\s)[/-]delete\b", args, re.I):
        return
    m = re.search(r"(?:/tn|-taskname)\s*[:=]?\s*['\"]?\\?([^\s'\"]+)", args, re.I)
    name = m.group(1) if m else None
    if name and "$" in name:
        return  # 解析不到變數 ⇒ fail-open
    if name is None and verb == "unregister-scheduledtask":
        name = "AutoSDD_" if re.search(r"AutoSDD_|AutoClaude", command) else None
    if name is None or not name.lower().startswith(_PROJECT_TASK_PREFIXES):
        add(pos, "REQ-SFG-02", full, "刪除非本專案前綴（AutoSDD_／AutoClaude）的排程工作")


def _nested(verb: str, args: str):
    """巢狀殼的內層指令字串（含 EncodedCommand 解碼）；產出 (內層文字, 內層是否 Windows 方言)。"""
    if verb in ("powershell", "pwsh"):
        m = re.search(
            r"(?:^|\s)-(?:e|ec|en\w*)\s+['\"]?([A-Za-z0-9+/]{8,}={0,2})['\"]?", args, re.I
        )
        if m and _BASE64_RE.match(m.group(1)):
            try:
                yield base64.b64decode(m.group(1), validate=True).decode("utf-16-le"), True
            except (binascii.Error, ValueError, UnicodeDecodeError):
                pass
        m = re.search(r"(?:^|\s)-c(?:ommand)?\s+(.*)$", args, re.I | re.S)
        if m:
            yield _unquote_first(m.group(1)), True
    elif verb in ("bash", "sh", "zsh", "dash"):
        m = re.search(r"(?:^|\s)-[a-z]*c\s+(.*)$", args, re.S)
        if m:
            yield _unquote_first(m.group(1)), False
    elif verb == "cmd":
        m = re.search(r"(?:^|\s)/[ckr]\s+(.*)$", args, re.I | re.S)
        if m:
            yield _unquote_first(m.group(1)), True
    elif verb in ("iex", "invoke-expression"):
        yield _unquote_first(args.strip()), True


def _unquote_first(s: str) -> str:
    s = s.strip()
    if s[:1] in ("'", '"'):
        q = s[0]
        end = s.find(q, 1)
        return s[1:end] if end != -1 else s[1:]
    return s


# ======================================================================
# 對外 API
# ======================================================================
_FILE_PATH_KEYS = ("file_path", "notebook_path", "path")


def _shape_is_win(path: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:|^\\\\", path))


def system_file_hits(
    tool_name: str, tool_input: object, env: Mapping[str, str], cwd: str | None = None
) -> list[SysFileHit]:
    """回「未被出口放行」的命中清單；空＝放行。總開關有設回空。判準自身例外一律放行（fail-open）。"""
    if _env_get(env, GUARD_OFF_ENV) or not isinstance(tool_input, dict):
        return []
    try:
        if tool_name in ("Bash", "PowerShell"):
            cmd = tool_input.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                return []
            win = tool_name == "PowerShell"
            pairs = _scan_command(cmd, win, env, cwd)
            if _env_get(env, UNATTENDED_ENV):  # 無人窗口：出口無效，重掃不帶出口
                pairs = _scan_command(_strip_exit_marks(cmd, win), win, env, cwd)
            return [h for _, h in pairs]
        if tool_name in ("Write", "Edit", "NotebookEdit", "MultiEdit"):
            for k in _FILE_PATH_KEYS:
                fp = tool_input.get(k)
                if isinstance(fp, str) and fp.strip():
                    win = _shape_is_win(fp)
                    p = _resolve(fp, win, env)
                    root = _protected_root(p, win) if p else None
                    if root:
                        return [
                            SysFileHit(
                                "REQ-SFG-06", fp, f"{tool_name} 目標落在系統根目錄（{root}）之下"
                            )
                        ]
        return []
    except Exception:  # noqa: BLE001 — fail-open 是刻意的（REQ-SFG-10）
        _trace_failopen()
        return []


def _strip_exit_marks(cmd: str, win: bool) -> str:
    """無人窗口：出口標記無效——把註解裡的標記字樣改掉再掃（行號不變）。"""
    return re.sub(r"#\s*" + EXIT_MARK + r":", "#sysfile-void:", cmd)


def _trace_failopen() -> None:
    try:
        import time
        from pathlib import Path

        import endurance_env  # type: ignore[import-not-found]

        d = endurance_env.trace_dir()
        with open(Path(d) / "system_file_guard_failopen.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + " 判準例外，本次放行\n")
    except Exception:  # noqa: BLE001
        pass


_MSG_HEAD = (
    "🔴 系統檔與專案外檔案保護守衛已擋下這次呼叫（TCS-SystemFileGuard；OI-20261210-011）。\n"
)
_MSG_FOOT = (
    "  沒有掌舵者同意，系統檔與專案外檔案一律不得刪改。須先取得掌舵者同意，再於該行行尾加\n"
    "  `# sysfile-ok: <掌舵者同意座標或原話，至少 8 字>`（獨立註解行無效）。\n"
)
_MSG_UNATTENDED = "  無人窗口：本守衛的出口標記無效，無人看管時永遠不得動系統檔或專案外檔案。\n"


def block_message(hits: list[SysFileHit], unattended: bool = False) -> str:
    """REQ-SFG-08：繁體中文，含規則編號、命中片段、掌舵者同意字樣。"""
    body = "".join(f"   · {h.rule}｜{h.detail}｜{h.fragment}\n" for h in hits)
    return _MSG_HEAD + "  本次命中：\n" + body + (_MSG_UNATTENDED if unattended else _MSG_FOOT)


def block_message_for(
    tool_name: str, tool_input: object, env: Mapping[str, str], cwd: str | None = None
) -> str | None:
    """hook 的唯一入口：要阻斷回訊息字串，放行回 None。"""
    hits = system_file_hits(tool_name, tool_input, env, cwd)
    if not hits:
        return None
    return block_message(hits, unattended=bool(_env_get(env, UNATTENDED_ENV)))
