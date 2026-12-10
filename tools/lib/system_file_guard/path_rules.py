"""路徑解析與正規化、受保護根與允許根判定（REQ-SFG-01／04 的路徑面；純字串、不碰檔案系統）。"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping

from .vocabulary import (
    _ENV_PCT_RE,
    _ENV_PS_RE,
    _ENV_SH_RE,
    _POSIX_ALLOWED,
    _POSIX_ROOTS,
    _POSIX_TEMP_EXCEPT,
    _SYMBOLIC,
    _WIN_ALLOWED,
    _WIN_DRIVE,
    _WIN_KNOWN,
    _WIN_ROOTS,
)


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


def _norm_for(p: str, win: bool) -> str | None:
    return _norm_win(p) if win else _norm_posix(p)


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

    def sub_var(m: re.Match) -> str:
        r = known(m.group(1) or m.group(2))
        return r if r is not None else "\x00"

    if win:
        tok = _ENV_PS_RE.sub(sub_var, tok)
        tok = _ENV_PCT_RE.sub(lambda m: known(m.group(1)) or "\x00", tok)
    else:
        tok = _ENV_SH_RE.sub(sub_var, tok)
    if tok == "~" or tok.startswith(("~/", "~\\")):
        tok = (known("home") or "<home>") + tok[1:]
    if "\x00" in tok or "$" in tok:
        return None
    return tok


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
    roots += list(_WIN_ALLOWED) + list(_POSIX_ALLOWED)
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
