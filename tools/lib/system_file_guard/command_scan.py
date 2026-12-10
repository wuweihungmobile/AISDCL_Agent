"""指令字串掃描：遮蔽引號／註解、切敘述、辨識動詞並套 REQ-SFG-01～04 判準（純字串，不起子行程）。"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Mapping

from .path_rules import _allowed_roots, _protected_root, _resolve, _under
from .vocabulary import (
    _ALLOWED_RE,
    _ALWAYS_BAD,
    _BASE64_RE,
    _CMD_WORD_RE,
    _DELETE,
    _DEST,
    _HIVE_RE,
    _MOVE,
    _PREFIX_WORDS,
    _PROJECT_TASK_PREFIXES,
    _REG_EXE_ANYPATH,
    _REG_EXE_BAD_RE,
    _REGISTRY_VERBS,
    _SPLIT_STMT_RE,
    _VALUE_FLAGS,
    _VERB_ARG_BAD,
    _WRITE,
    _WRITE_NEEDS,
    EXIT_MARK,
    MAX_DEPTH,
    MIN_REASON_CHARS,
    SysFileHit,
)


# ---- 遮蔽：引號字串與註解換成等長空白（位置一一對應），並蒐集註解 ----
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

    def blank(a: int, b: int) -> None:
        for k in range(a, b):
            if text[k] != "\n":
                out[k] = " "

    while i < n:
        c = text[i]
        if c == "@" and i + 1 < n and text[i + 1] in "'\"" and text[i + 2 : i + 3] in ("\n", "\r"):
            end = text.find(f"\n{text[i + 1]}@", i + 2)
            j = (end + 3) if end != -1 else n
            blank(i, j)
            i = j
        elif c == "<" and text[i + 1 : i + 2] == "#" and win:
            end = text.find("#>", i + 2)
            j = (end + 2) if end != -1 else n
            blank(i, j)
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
            blank(i + 1, end)
            i = end + 1
        elif c == "#" and (i == 0 or text[i - 1] in " \t\r\n;(|&"):
            j = text.find("\n", i)
            j = n if j == -1 else j
            comments.append((i, text[i:j]))
            blank(i, j)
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


# ---- 敘述切割與語彙 ----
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
            yield (
                m.group(1).lower(),
                orig[stmt_start + m.end() : stmt_end],
                orig[stmt_start + m.start() : stmt_end],
            )


def _split_spans(
    masked: str, pattern: str, a: int = 0, b: int | None = None
) -> list[tuple[int, int]]:
    b = len(masked) if b is None else b
    spans, pos = [], a
    for m in re.finditer(pattern, masked[a:b]):
        spans.append((pos, a + m.start()))
        pos = a + m.end()
    spans.append((pos, b))
    return spans


# ---- 核心掃描 ----
def _scan_command(
    command: str, win: bool, env: Mapping[str, str], cwd: str | None, depth: int = 0
) -> list[tuple[int, SysFileHit]]:
    """回 [(行號, 命中)]；行號供出口逐行判定。"""
    masked, comments = _mask(command, win)
    exempt = _exempt_lines(command, masked, comments) if depth == 0 else set()
    allowed = _allowed_roots(win, env, cwd)
    hits: list[tuple[int, SysFileHit]] = []

    def add(pos: int, rule: str, frag: str, detail: str) -> None:
        h = SysFileHit(rule, frag.strip()[:120], detail)
        if not any(x[1] == h for x in hits):
            hits.append((command.count("\n", 0, pos), h))

    def check_paths(pos: int, verb: str, toks: list[str], layer1: bool, layer4) -> None:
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

    for a, b in _split_spans(masked, _SPLIT_STMT_RE.pattern):
        prior_tokens: list[str] = []
        for sa, sb in _split_spans(masked, r"\|", a, b):
            # 重導向到受保護路徑（覆寫／附加）
            for m in re.finditer(r"(?<![-=<>])(?:\d|\*)?>{1,2}(?![&>])\s*", masked[sa:sb]):
                tt = _tokens(command[sa + m.end() : sb])[:1]
                if tt:
                    check_paths(sa + m.start(), ">", tt, True, False)
            for name, args, full in _find_candidates(masked, sa, sb, command):
                _scan_verb(
                    name.removesuffix(".exe"),
                    args,
                    full,
                    sa,
                    (win, env, cwd, depth, command),
                    prior_tokens,
                    check_paths,
                    add,
                )
            prior_tokens = prior_tokens + _tokens(command[sa:sb])
    return [(ln, h) for ln, h in hits if ln not in exempt]


def _scan_verb(verb, args, full, pos, ctx, prior, check_paths, add):
    win, env, cwd, depth, command = ctx
    # ---- REQ-SFG-02／03：不論路徑的動詞 ----
    if verb in _ALWAYS_BAD or verb.startswith("mkfs"):
        rule = "REQ-SFG-03" if verb == "runas" else "REQ-SFG-02"
        add(pos, rule, verb, _ALWAYS_BAD.get(verb, "格式化磁碟"))
    if verb in _VERB_ARG_BAD and _VERB_ARG_BAD[verb][0].search(args):
        add(pos, "REQ-SFG-02", full, _VERB_ARG_BAD[verb][1])
    if verb == "reg" and (
        _REG_EXE_ANYPATH.search(args) or (_REG_EXE_BAD_RE.search(args) and _HIVE_RE.search(args))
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
            for _ln, h in _scan_command(inner, inner_win, env, cwd, depth + 1):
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


def _unquote_first(s: str) -> str:
    s = s.strip()
    if s[:1] in ("'", '"'):
        end = s.find(s[0], 1)
        return s[1:end] if end != -1 else s[1:]
    return s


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
