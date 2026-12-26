#!/usr/bin/env python
"""PreToolUse 守衛：PowerShell 指令字串的**極窄** lint（鐵律二首次有牙）。

WHY
---
本輪逐字稿實測到一組乾淨的對照：**有觀測者的規則違規 1 次且被當場擋下，
沒有觀測者的規則違規率 20~35%**。而整個 PowerShell 工具面在本檔出現之前
**零觀測者**——鐵律二（禁裸 cd）、「讀 rc 不接管線」、「不要寫裸 bash」這三條的
違規面全部在**指令字串的內容**裡，而那個字串從來不會變成 repo 裡的檔案，
於是全庫所有靜態掃描器結構上都看不見它們。差別不在紀律寫得夠不夠嚴厲：
`block_bash_on_windows.py` 那條規則的文字版本實證零攔阻力，換成 hook 之後
一次嘗試、一次攔下。

本檔把同一個手法套到那三條規則上。事後量測的另一半住
`tools/probe/audit_session.py`（讀 session 逐字稿），兩者一前一後。

刻意極窄（這是設計而非偷懶）
----------------------------
只擋四件事（④＝git 說明頁開瀏覽器），其餘一律放行。理由：**誤報會讓整個機制被關掉**，而被關掉的守衛
比沒有守衛更糟——它會讓人以為那一面有人在看。每一條都另附行內豁免出口
（見 `_EXEMPT_RE`），需要寫出違規形態時（例如撰寫文件或重現缺陷）能就地放行，
不必去動註冊面。

規則①（讀 rc 不接管線）擋的是 pwsh 7.6／PS 5.1 真機實測會讀到錯 rc 的三條件交集，不是「看到
管線就擋」；判準住 `_rc_after_pipe()`，真機答案表與紅綠自證見 tools/lib/rc_after_pipe_real.py。

行為契約
--------
· 非 Windows（`os.name != 'nt'`）→ exit 0。mac/Linux 的載具規則不同，
  單平台判準不可無條件外推（本 repo 有同型教訓）。
· `tool_name != 'PowerShell'` → exit 0。射程不得擴大：matcher 若被改寬，
  守衛自己必須認得工具名。
· payload 解析不出工具名／指令 → **exit 1（非阻斷但出聲）**，不是 exit 2。
  理由見下方〈為何退化 payload 不 fail-closed〉。
· 命中任一條 → exit 2 阻斷，stderr 一次列出**全部**命中項（不早退——早退會
  遮蔽後面檢查的訊號，而遮蔽的方向是「看起來變乾淨」，比紅更危險）。
· 任何非預期例外 → exit 0（fail-open）。`.claude/settings.json` 記載過的 P0：
  hook 誤觸 PreToolUse deny 會把**所有**工具硬鎖死，守衛自身絕不可成為故障源。
· 上面「只擋四件事」講的是 **lint**。本檔另載一條與 lint 無關的**授權邊界**：
  環境變數 `AUTOSDD_UNATTENDED` 有設時（＝被排程叫起來的無人看管回合）擋下
  commit／push，且**不吃行內豁免**。互動 session 上那個變數不存在 ⇒ 整段不參與
  判定。射程、擋不到的形態與立案理由全部寫在下方 `UNATTENDED_ENV` 的區塊註解。

為何退化 payload 不 fail-closed
--------------------------------
姊妹檔 `block_bash_on_windows.py` 對退化 payload 是 exit 2，那對它是對的：
它的 matcher 只圈自己那一個工具，硬擋的代價就是擋掉那一個工具的一次呼叫。
本檔不同——PowerShell 是這台機器上**唯一的 shell 載具**，對一份根本讀不出
內容的 payload 硬擋它，等於用一個讀不懂的輸入換掉整個工作面。而「送壞 payload
繞過守衛」在這裡不是真實威脅面：payload 由 Claude Code 產生，不由被守的一方
撰寫。真正要防的是**守衛靜默失效**，exit 1 已經滿足——它不阻斷，但會出聲。
這條「rc==2 就必須配窄 matcher」的對應關係由
`tools/tests/test_check_hooks_liveness.py` 機械釘住，不靠本段散文。

R78：三條規則的鑑別力修復（四方複審 SA-01／SD-01／QA-01／SD-02）
--------------------------------------------------------------
上一版三條規則各自被實測穿透，而且**兩個方向都破**：

· **漏擋**：`| select -First 5` 全數放行、`| Select-Object -First 5` 全數擋下
  （12 組別名 vs 全名、其餘字元逐字相同，12/12 不對稱）。`select` 正是「提前結束
  管線」最常見的寫法 ⇒ 這道鎖擋掉的剛好是沒人會寫的那一半。
  同理 `cd` 只認行首（`&&`／`||`／`|`／`{` 之後全逃）、`bash` 只認特定字面
  （`bash.exe` 逃）、rc 讀取只看緊鄰下一句（中間插一句就逃）。
· **誤擋**：`"rc=$LASTEXITCODE" | Out-File` 完全安全卻被硬擋（rc 在管線**之前**
  就展開了，判準卻只看「同一句有沒有同時出現」不看先後）；違規形態只住在
  引號／here-string 內時（寫探針、寫文件、重現缺陷——最常見的正當情境）三條全誤擋。

修法的共同形狀是**先把「不是可執行結構」的區段拿掉，再比對**，而不是把個案
一個一個加進正則。核心是 `mask_regions()` 的兩種遮蔽（見該函式 docstring）：

  · `keep_expandable=False`（structural）＝指令**結構**面：引號字串、here-string、
    註解全部換成等長空白。管線在哪、指令字在哪，只准從這一面讀。
  · `keep_expandable=True`（expandable）＝**變數展開**面：只遮蔽字面量
    （`'…'`／`@'…'@`／註解），保留 `"…"`／`@"…"@`——PowerShell 在那裡面**真的會**
    展開 `$LASTEXITCODE`，所以那是一次真的 rc 讀取。

兩面等長、位置一一對應，於是「管線在第幾個字元、rc 讀在第幾個字元」可以跨面比較——
規則①的先後順序判定就是靠這個，QA-01 的誤擋也是靠這個消掉的。這**不是同一份東西的
兩份複本**：它們對應 PowerShell 的兩種不同語意，合成一面就必然在某個方向上判錯。
"""

from __future__ import annotations

import os
import re
import sys

# 自己的 stdout/stderr 強制 UTF-8。缺這段時：locale 表達不了 CJK（en-US Windows
# ＝cp1252）→ 整段指引變 `\uXXXX` 逃脫字面；locale 表達得了但非 UTF-8（zh-TW
# ＝cp950）→ 讀者端亂碼。兩種都讓「阻斷有了、教學沒了」，而這支 hook 存在的
# 唯一理由就是純文件約束無攔阻力，指引不可讀等於把它砍掉一半。
# 例外一律吞掉且比姊妹檔更寬：**模組層**崩潰發生在 main() 的 try 之外、繞得過
# 那道保險，而 fail-open 在這裡是 P0。
#
# 🔴 為何是「就地重做一次」而不是 import repo 既有的唯一實作（`tools/_stdio_utf8.py`）：
# hook 由 `.claude/settings.json` 的 shim 以 `runpy.run_path(...)` 起，而 `run_path`
# **不會**把腳本所在目錄加進 `sys.path`。本輪就地實測該 shim 內的 `sys.path[:3]`：
#   ['', '<python>\\python311.zip', '<python>\\DLLs']
# ⇒ `sys.path[0]` 是 cwd（repo 根），`tools/` 與 `.claude/hooks/` 兩者都不在路徑上，
# `import _stdio_utf8` 與 import 同目錄姊妹模組**都會在 import 期爆掉**——而模組層爆掉
# 正是本檔絕不能發生的那件事。這也是姊妹檔 `block_bash_on_windows.py` 的既有結論。
# 三者相乘（註冊表要求 hook 自帶 UTF-8 保護 × fail-open 要求零外部相依 × run_path 不
# 供路徑）使這一處複本是**結構上被逼出來的**，故在去重棘輪的基線表上具名登記。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001 — 見上
        pass

# payload 讀取住共用層 `tools/lib/platform_utils.py`（R81／SUB-S1-04）：此前 7 支 hook
# 各帶一份手抄本，實測已漂移成 **3 種**行為，其中 3 支在頂層非 object 的合法 JSON
# （`[1,2,3]`／`null`）上 rc=1 AttributeError ⇒ 阻斷級守衛的判定根本沒產出。
#
# 🔴 這與上面那條「就地重做一次、零外部相依」**不衝突**，因為那條要的是 fail-open
# 而不是「不准 import」：共用層不可達時，下面的 except 讓它退化成
# `read_payload() -> None`，正好走本檔既有的「payload 讀不出來 → rc=1 出聲不阻斷」
# 分支。模組層不會爆掉，也**不留第二份 JSON 解析實作**（那才是本輪在治的病）。
# 對照：`SHARED_PATTERN_SOURCE` 那一處複本仍留著——它的兩端是「攔截 vs 量測」的
# 判準字面，由具名鎖對帳；本處是純粹的手抄本，沒有任何理由留第二份。
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools", "lib"))
try:
    from platform_utils import read_payload  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（fail-open 是 P0）
    def read_payload() -> dict | None:  # type: ignore[misc]
        return None

# 🔴 這一支**刻意不包 try/except**（與上面那一格不同），理由與 `context_budget_guard.py`
# 對 `quota_limits` 的處置逐字同構：上面那支是**能力提供者**（不可達＝退化成「讀不出
# payload」，那是設計好的降級路徑）；本支是**授權邊界**。給它 fallback stub 等於讓一個
# 無人看管的回合在共用層不可達時靜默取得 commit／push 權限——而那正是本條要防的事。
# 硬 import 失敗時本 hook 以 traceback ＋ 非 0/2 的 rc 收場，在 Claude Code 是「出聲但
# 不阻斷」＝**看得見**的失效，比靜默放行好。
# 🔴 R85／SD-B3：「引號包住的執行檔絕對路徑」正規化，唯一的家＝`tools/lib/shell_tokens.py`
# （姊妹 hook 消費同一支）。它必須跑在 `mask_regions()` **之前**——鐵律二明訂的
# `& '<Git 安裝目錄的絕對路徑>\git.exe' push` 整段會被遮蔽抹掉，於是本檔的授權邊界
# 對**本 repo 自己規定的寫法**漏擋（本輪實測）。硬 import，姿態同上一格：正規化失效
# 等於授權邊界對那一族靜默放行，而那正是這兩格 import 刻意不給 fallback 的理由。
from shell_tokens import unquote_exe_paths  # type: ignore[import-not-found] # noqa: E402
from unattended_authz import (  # type: ignore[import-not-found] # noqa: E402
    UNATTENDED_ENV,
    authz_header,
    authz_hits,
)

#: 本守衛只認這一個工具名（本輪以拋棄式 dump hook 實測 PreToolUse payload 確認）。
OWN_TOOL = "PowerShell"

#: 行內豁免：`# ps-lint-ok: <WHY>`。WHY 必填（空白理由不算豁免），讓「刻意這樣寫」
#: 與「沒注意」分得開。體例對齊 repo 既有的那幾種行尾豁免標記——但**刻意不在註解裡
#: 寫出它們的字面**：那些標記各自帶 stale 掃描器，被引用到的那一行會被判成「登記了
#: 豁免卻沒有被壓下的違規」而轉紅（本輪實測撞過一次，兩道鎖的合法動作互為違規）。
_EXEMPT_RE = re.compile(r"#\s*ps-lint-ok:\s*\S")

#: 🔴 **事中攔截（本檔）與事後量測（`tools/probe/audit_session.py`）共用的判準字面**。
#: 兩邊各存一份**逐字相同**的複本——理由與上面 `_stdio_utf8` 那一處同源：本檔由
#: `runpy.run_path` 起、`sys.path` 上既沒有 `tools/` 也沒有 `.claude/hooks/`，import 期
#: 爆掉正是 fail-open 契約絕不能發生的事，所以本檔只能是「被抄的那一份」，不能 import。
#:
#: 代價是真的發生過：R77 交付時，本檔的 cmdlet 清單有 `Tee-Object` 而探針那份沒有，
#: 兩份零比對 ⇒ 同一條規則「攔得下、卻量不到」。既然結構上只能留複本，那就把複本的
#: **一致性**變成會轉紅的事件：`tools/tests/test_check_hooks_liveness.py` 的
#: `TestHookAndProbeShareOneCriterion` 兩向釘住——① 兩份字典字面相等；
#: ② 同一批指令字串餵進兩邊，判定必須一致（後者連「不經由本字典的第二份複本」也抓得到）。
SHARED_PATTERN_SOURCE: dict[str, str] = {
    # 裸 cd／Set-Location 的**動詞面**（不含錨點——兩邊各自接自己的邊界）。
    # 🔴 R78／SD-01：補上 `chdir`／`sl` 兩個內建別名；並**移除 `(?!-)`**——
    # `Set-Location -Path X` 與 `cd X` 是同一件事，上一版只因為下一個字元是 `-`
    # 就整條放行＝一步就繞過。
    # 🔴 R79：參數改成**可選**。上一版尾巴硬性要求 `\s+\S`（至少一個參數），於是
    # **不帶參數**的 `cd`／`sl`／`chdir`／`Set-Location` 整條放行——而那一種在
    # PowerShell 語意上是切到 $HOME，鐵律二要防的「cwd 跨呼叫持續、之後每個相對路徑
    # 都找錯地方」在它身上只會更嚴重（後續全部相對路徑一次全錯）。規則自己要求了
    # 一個它不需要的東西。尾巴改成「有參數，或這一句到此為止（`;`／換行／管線／
    # 鏈接／區塊結尾／字串結尾）」。
    "naked-cd": r"(cd|chdir|sl|Set-Location)(?![\w-])(?:\s+\S|\s*(?=[;\n|&)}]|$))",
    # 裸 bash 的**指令字面**（`bash` / `bash.exe`）。刻意只到動詞為止：「跑的是不是
    # .sh」由兩邊各自補上（hook 要在遮蔽過的結構面找指令位置、回原文找 `.sh`，探針
    # 則就地把兩者接成一條），見各自的組裝處。
    # 🔴 R78／SD-01：上一版只認 `bash` 字面，`bash.exe` 一步就繞過。
    "bare-bash-sh": r"bash(?:\.exe)?(?![\w.-])",
}

#: 兩邊共用的字面之外，本檔自己的**邊界**。上一版三條規則的邊界各有一個一步繞過口：
#: cd 只認 `^`（`&&`／`||`／`|`／`{` 之後全逃）、bash 只認裸字面。統一改成「語句／
#: 管線／鏈接／區塊起頭」這個集合——它們是 PowerShell 裡「下一個指令從這裡開始」的
#: 全部入口，比逐個補個案穩。
_CMD_START = r"(?:^|[;\n|&{}()])\s*"

_RC_READ_RE = re.compile(  # DEF-200-484：讀法含 `${…}`／`$global:`／`$script:`／`Get-Variable`
    r"\$\{?(?:global:|script:)?LASTEXITCODE\}?|(?:Get-Variable|gv)\s+(?:-Name\s+)?LASTEXITCODE",
    re.IGNORECASE)
# 規則①的判準（DEF-200-481；pwsh 7.6／PS 5.1 逐形態真機答案表＝tools/lib/rc_after_pipe_real.py）：
# 只擋「上游是外部執行檔 × 管線提前結束（Select-Object -First／-Index，-Wait 取消）或消費者也是
# 外部執行檔（rc 換成消費者的）× 之後才讀 $LASTEXITCODE」；cmdlet 管線不碰 rc、其餘 cmdlet 消費者
# 兩個引擎都正確寫入，放行。污染延續到下一次真的外部呼叫才解除：呼叫運算子、.exe／.cmd／.bat
# 開頭，或 _NATIVE_HEADS 內的裸字（裸 `git status` 也會重設 rc）。同一條指令定義了 function／
# filter／別名時詞彙表重設整條停用（遮蔽後的 git 不是外部執行檔）；profile／dot-source 內的
# 定義看不到（殘餘）。DEF-200-483／484：元素頭先剝前導賦值（含型別標註／`${o}`／成員／索引左值）；
# 管線左段只取**最近一個未閉合括號**之後——`$(git x | select -First 1)`／`(git x | …)` 括號內被
# 截斷＝擋，`(git x) | select -First 1` 先跑完才進管線＝放行（兩引擎真機 0／0）。
# 呼叫運算子（左邊界排除 `2>&1` 的 &）。
_RC_RESET_RE = re.compile(r"(?<![&\w>])&(?!&)\s*\S", re.IGNORECASE)
# 語句**開頭**是 .exe／.cmd／.bat（`Get-Command python.exe` 的 .exe 在參數位置，只是資料）。
_NATIVE_HEAD_RE = re.compile(r"^\s*[^\s;|&]*\.(?:exe|cmd|bat)(?![\w])", re.IGNORECASE)
#: 裸原生指令詞彙：pwsh 7.6 Get-Command 判 Application、PS 5.1 同為外部執行檔者。刻意排除兩引擎
#: 分歧名 curl／sc／more／wget（5.1 是別名／函式）與機器專屬安裝 claude／docker／node／java／
#: alembic／uvicorn／python3／7z；與內建別名／關鍵字的交集由 test_check_hooks_liveness.py 釘為空。
_NATIVE_HEADS = frozenset(
    "git gh python pip pip3 uv uvx pytest ruff lint-imports pwsh powershell cmd findstr attrib"
    " icacls ipconfig netstat nslookup ping reg robocopy schtasks tar taskkill tasklist wsl xcopy"
    .split())
_HEAD_WORD_RE = re.compile(r"^\s*([A-Za-z][\w-]*)(?![\w.\\/:-])")
_DEFINES_RE = re.compile(
    r"(?<![-\w$])(?:function|filter)\s+[\w:-]+"
    r"|(?<![-\w$])(?:set-alias|new-alias|sal|nal)(?![-\w])",
    re.IGNORECASE,
)
_TRUNCATING_PIPE_RE = re.compile(
    r"\|\s*(?:[\w.]+\\)?(?:Select-Object|select)(?![\w-])"  # DEF-200-484：可帶模組前綴
    r"(?![^|;\n]*-Wait(?![\w-]))"
    r"[^|;\n]*?-(?:F(?:i(?:r(?:st?)?)?)?|Ind(?:ex?)?)(?![\w-])",
    re.IGNORECASE,
)
_NATIVE_CONSUMER_RE = re.compile(
    r"(?<!\|)\|(?!\|)\s*(?:(?:" + "|".join(sorted(_NATIVE_HEADS | {"head", "tail"}))
    + r")(?![\w.\\/:-])|[^\s;|&]*\.(?:exe|cmd|bat)(?![\w]))",
    re.IGNORECASE,
)
_ELEMENT_SPLIT_RE = re.compile(r"\|\|?|&&|(?<!\$)\{")  # `${o}` 的 `{` 不是區塊起頭
#: 元素前導的賦值（`$o =`／`$o +=`／`$script:o =`）：`$o = git log …` 的管線頭是右側的 git。
#: DEF-200-484 左值族：型別標註 `[int]$n`、`${o}`、逗號列 `$a, $b`、成員 `$h.k`、索引 `$h[0]`。
_TYPE = r"\[(?:[^\[\]]|\[[^\[\]]*\])*\]"  # `[string]`／`[string[]]`，同時當索引 `['k']`
_LVALUE = r"(?:" + _TYPE + r"\s*)*(?:\$\{[^}]*\}|\$[\w:]+)(?:\.\w+|" + _TYPE + r")*"
_ASSIGN_PREFIX_RE = re.compile(
    r"^\s*" + _LVALUE + r"(?:\s*,\s*" + _LVALUE + r")*\s*(?:[-+*/%]?=)\s*")
_GROUP_OPEN_RE = re.compile(r"[$@]?\(")  # 括號內的外部呼叫立刻跑完（`{ }` 不一定跑，不算）


def _head_is_native(element: str, shadowed: bool = False) -> bool:
    """開頭是不是外部執行檔：`.exe`／`.cmd`／`.bat` 首 token，或詞彙表內的裸字（先剝前導賦值）。
    `shadowed`＝同一條指令定義了函式／別名，裸字不再保證是外部執行檔。"""
    element = _ASSIGN_PREFIX_RE.sub("", element, count=1)
    if _NATIVE_HEAD_RE.search(element):
        return True
    word = _HEAD_WORD_RE.match(element)
    return bool(word) and not shadowed and word.group(1).lower() in _NATIVE_HEADS


def _statement_resets_rc(statement: str, shadowed: bool = False) -> bool:
    """這一句是否真的重新發起了一次外部呼叫（⇒ `$LASTEXITCODE` 被重寫）。吃**一句**：`.exe` 的
    「必須在開頭」只有在語句邊界上才判得準。`shadowed`＝同一條指令定義了函式／別名，裸字不算。"""
    return bool(_RC_RESET_RE.search(statement) or any(
        _head_is_native(part, shadowed) for part in _GROUP_OPEN_RE.split(statement)))


def _inside_open_group(left: str) -> str:
    """`left` 內最近一個**未閉合**的 `(`（含 `$(`／`@(`）之後的部分；沒有未閉合括號＝原樣。
    `(git x | select -First 1)` 的 git 在括號**內**被截斷；`(git x) | select -First 1` 的 git 先
    完整跑完才進管線（括號已閉合，不在這一段裡）。"""
    opens: list[int] = []
    for index, char in enumerate(left):
        if char == "(":
            opens.append(index)
        elif char == ")" and opens:
            opens.pop()
    return left[opens[-1] + 1:] if opens else left


def _pipeline_has_native(left: str) -> bool:
    """管線左段有沒有外部執行檔在跑：掃每個元素的開頭（含 `{ }` 內、`||`／`&&` 之後），不只語句首。
    左段先收斂到最近未閉合括號之後（`_inside_open_group`）；遮蔽時仍算（保守＝多擋）。"""
    left = _inside_open_group(left)
    return bool(_RC_RESET_RE.search(left)
                or any(_head_is_native(part) for part in _ELEMENT_SPLIT_RE.split(left)))


def _blocking_pipe(segment: str) -> int | None:
    """這一句裡**最早**會讓之後的 rc 讀數出錯的管線位置（相對 segment；沒有＝None）：
    右邊是提前結束的元素或另一支外部執行檔，且左段真的有外部執行檔在跑。"""
    hits = [hit.start() for rx in (_TRUNCATING_PIPE_RE, _NATIVE_CONSUMER_RE)
            for hit in rx.finditer(segment)]
    return next((pos for pos in sorted(hits) if _pipeline_has_native(segment[:pos])), None)
_NAKED_CD_RE = re.compile(
    _CMD_START + SHARED_PATTERN_SOURCE["naked-cd"], re.IGNORECASE
)
_BARE_BASH_RE = re.compile(
    _CMD_START + SHARED_PATTERN_SOURCE["bare-bash-sh"], re.IGNORECASE
)
#: 規則③的佐證面：真的在跑一支 `.sh`。刻意**對原文**比對而不是對遮蔽面——
#: `bash "tools/x.sh"` 的路徑住在引號裡，遮蔽面上看不到 `.sh`。指令位置從結構面讀
#: （所以 `$doc = 'bash x.sh'` 不會命中）、佐證從原文讀（所以引號路徑不會逃）。
_SH_SCRIPT_RE = re.compile(r"\.sh(?![\w])", re.IGNORECASE)
_FIND_GIT_BASH_RE = re.compile(r"Find-GitBash", re.IGNORECASE)

#: 規則④（掌舵者 2026-12-08、12-23 兩次要求）：Windows 版 git 的說明頁開瀏覽器視窗。`git --help`、
#: `git help`、`git help -a` 只印在終端機，不擋；`=` 是 `$o = git …` 的起頭。參數逐個比、不跨括號：
#: `$(git rev-parse --show-toplevel)/x.py --help` 的 --help 不是 git 的。
_GIT_HELP_RE = re.compile(
    r"(?:^|[;\n|&{}()=])[ \t]*git(?:\.exe)?"
    r"(?:[ \t]+(?:-c(?:[ \t]+[^\s-]\S*)?|-p|--(?!help)[\w-]+(?:=\S+)?))*[ \t]+"
    r"(?:help(?:[ \t]+(?:-[wim]|--(?:web|man|info)))?[ \t]+[a-z]"
    r"|[a-z][\w-]*(?:[ \t]+(?!--[ \t])[^\s;|&(){}]+)*[ \t]+--help(?![\w-]))", re.IGNORECASE)

_RC_HINT = (
    "🔴 先單獨跑 `& <exe> <args>`（不接管線），下一句再讀 rc。\n"
    "  出口：& <exe> <args>; \"rc=$LASTEXITCODE\"   ← rc 自成一句，前面那一句不接任何管線；"
    "要篩輸出就先落檔或分兩次呼叫\n"
    "  原因（pwsh 7.6／PS 5.1 真機）：外部執行檔的輸出接進會提前結束的管線"
    "（Select-Object -First／-Index）時，它的真 rc 不會被寫入——pwsh 7 保留前一個值、PS 5.1 寫 -1，"
    "兩種都是錯值（真 rc=3 讀成 0＝真紅被讀成綠）；接進另一支外部執行檔（findstr 等）時，讀到的是"
    "那一支自己的 rc。其餘 cmdlet 消費者（Select-String／Out-String／ForEach-Object／"
    "Select-Object -Last…）不受影響。答案表：tools/lib/rc_after_pipe_real.py"
)
_CD_HINT = (
    "🔴 禁裸 cd／Set-Location（鐵律二）。PowerShell 工具的 cwd **會跨呼叫持續**，"
    "裸 cd 之後的每一個相對路徑都會找錯地方（曾單輪失誤 3 次，一次誤判成「檔案不存在」）。\n"
    "  出口：一律用絕對路徑；真的要切目錄就 Push-Location <絕對路徑>; …; Pop-Location"
    "（同一次呼叫內成對，不遺留狀態）。"
)
_BASH_HINT = (
    "🔴 不要寫裸 bash <script>.sh。Get-Command bash 會解析到 system32 的 WSL 佔位版，"
    "且反斜線路徑的分隔符會被整批吃掉（雙引擎各實測過一次）。\n"
    "  出口：. \"$(git rev-parse --show-toplevel)/tools/lib/Find-GitBash.ps1\"; "
    "& (Find-GitBash) '<正斜線腳本路徑>'（不帶 -n——那是 noexec 假綠）"
)
_GIT_HELP_HINT = (
    "🔴 Windows 上 git <子指令> --help、git help <子指令> 會開瀏覽器視窗，打擾正在用電腦的人。\n"
    "  出口：git <子指令> -h（用法直接印在終端機）。"
)
#: 🔴 出口寫在**第一行**（R78／SA-01 附帶）：上一版把它放在頁尾，第一次撞到的人
#: 先讀到的是三段責備、最後才看到出口——而「窄守衛必須有出口」正是本檔的設計前提，
#: 出口看不見等於沒有。
#: 🔴 DEF-200-469：範圍句是**任何一種**阻斷訊息的第一句（lint 命中與無人看管的授權邊界皆然），
#: 且在出口之前、同在第一行——harness 的 `hook error` 前綴會把 hook 自己的第一句擠到約 190
#: 字元之後，無主語的出口會被讀成「PowerShell 整支被擋」。
_SCOPE = ("🔴 這一次呼叫沒有執行（只擋這條指令字串；"
          "PowerShell／Read／Write／Edit 本身都能用）。")
_HEADER = (
    _SCOPE + "照下面各項「出口」那一行改寫後重跑即可。\n"
    "以下是本次命中的項目：\n\n"
)
_FOOTER = (
    "\n（刻意要原樣寫出這個形態——寫文件／寫探針／重現缺陷本來就會——才加行內豁免 "
    "`# ps-lint-ok: <理由>`（理由必填）即放行。刻意極窄：本守衛只擋這四件事，其餘一律放行——"
    "誤報讓機制被整個關掉，比漏擋更糟。回歸鎖：tools/tests/test_check_hooks_liveness.py）"
)

# ══════════════════════════════════════════════════════════════════════════
# 無人看管那一跑的 commit／push 阻斷（R79 Auto Pilot 解鎖的**條件**）
# ══════════════════════════════════════════════════════════════════════════
# 掌舵者 R79 逐字裁決：「現在開，但禁止 commit/push」。開的是
# `tools/session_resume_planner.py` 的 `--allow-resume` 預設——續航哨兵探測到額度回來
# 之後會真的 spawn `claude -p -r <sid>` 把工作續跑起來，而那一個回合**沒有人在看**。
#
# 為何非機械物不可：那一跑要遵守的東西全部寫在任務書第 4 節〈禁止事項〉——散文。
# 而本 repo 對「純文件約束對當下的模型零攔阻力」已有三次實證（`block_bash_on_windows.py`
# 的立案理由、本檔自己的立案理由、R77 的 20~35% 違規率對照）。裁決是條件不是建議，
# 條件就必須有牙。
#
# 訊號：環境變數 `AUTOSDD_UNATTENDED=1`，由 planner 的 `_run_resume()` 在 spawn 那一刻
# 注入子行程環境（hook 是那個 `claude` 行程的子行程 ⇒ 一路繼承得到，含子代理派工）。
# **正常互動 session 一律沒有這個變數**，本段整個不參與判定＝零附帶面。這是刻意的：
# 掌舵者自己 commit 的那條路不能被這道鎖碰到。
#
# 🔴 這一段刻意放在行內豁免（`# ps-lint-ok:`）**之前**、且不經過 `lint_command()`：
# 那個豁免的設計前提是「窄守衛需要出口」，但這一條不是 lint 而是**授權邊界**——一個
# 無人看管的模型回合可以自己寫出豁免註解，出口留給它等於沒有鎖。三條 lint 規則的
# 豁免行為完全不變（`lint_command()` 一個字都沒動），兩者互不影響。
#
# 誠實劃界（擋不到的形態，別假裝完整）：
#   · 使用者自訂函式／別名（`function gp { git push }` 之後只寫 `gp`）——判準看不到
#     定義，解析不出來。
#   · 不經 shell 的路徑：MCP git 工具、Write 工具直接改 `.git/`、`Agent` 子代理若走
#     非 PowerShell 載具（Windows 上 Bash 已被姊妹 hook 擋死，故實務上只剩前兩者）。
#   · 非 Windows：本檔 `os.name != 'nt'` 一律 exit 0。續航整條路曾經只有 schtasks ⇒
#     當時射程對齊。**R85 訂正：mac 側那半已經補上了**，補在
#     `.claude/hooks/block_destructive_git.py`（matcher `Bash|PowerShell`、平台中立），
#     判準與訊息兩邊共用 `tools/lib/unattended_authz.py` 這一個家。本檔仍只管 Windows。
# 這些寫在這裡而不是只寫在交棒文件裡，是因為讀到這支 hook 的人才是會誤以為它完整的人。


def mask_regions(command: str, *, keep_expandable: bool,
                 keep_comments: bool = False) -> str:
    """把「不是可執行結構」的區段換成**等長**空白：引號字串、here-string、註解。

    等長是關鍵：遮蔽後與原字串**位置一一對應**，兩種遮蔽版本因此可以互相比位置
    （規則①要同時知道「管線在第幾個字元」與「rc 讀在第幾個字元」）。換行刻意保留，
    語句切割才不會被遮蔽改變。

    兩種遮蔽對應 PowerShell 的兩種語意，**不是同一份東西的兩份複本**：

    · `keep_expandable=False`（結構面）：`'…'`／`"…"`／`@'…'@`／`@"…"@`／`#…`／
      `<#…#>` 全遮。裡面的 `|`／`cd`／`bash` 都不是指令結構，上一版對它們一律誤擋
      （SD-02 實測三條規則全中），而那撞的是最常見的正當情境：寫探針、寫文件、
      重現缺陷。
    · `keep_expandable=True`（展開面）：只遮字面量（`'…'`／`@'…'@`／註解），保留
      `"…"`／`@"…"@`——PowerShell 在那裡面**真的會**展開 `$LASTEXITCODE`，
      `"rc=$LASTEXITCODE"` 是一次貨真價實的 rc 讀取。合成一面就必然在某個方向判錯：
      全遮則規則①的正典案例整個消失（漏擋），全不遮則 SD-02 回來（誤擋）。

    `keep_comments=True`（R79 新增，只有行內豁免偵測在用）：註解**原樣保留**、字串
    照樣遮。用途見 `lint_command()` 的豁免那一段——它要的正是「這個標記住在真註解裡
    還是住在字串裡」，而那件事只有這一面分得開。掃描器仍然是**先看到 `#` 就跳到行尾**，
    所以註解裡的撇號（`don't`）不會被誤判成字串起頭，這正是舊版比對原文的那個理由。

    這仍然不是 parser（不處理子運算式巢狀、不管 escape 以外的引號規則）；它只需要
    分得出「這段字元會被當成指令」還是「會被當成資料」。切錯的代價由行內豁免承擔。
    """
    out = list(command)
    length = len(command)

    def blank(start: int, end: int) -> None:
        for index in range(start, min(end, length)):
            if out[index] != "\n":
                out[index] = " "

    cursor = 0
    while cursor < length:
        head = command[cursor:cursor + 2]

        if head in ("@'", '@"'):  # here-string：結尾必須是行首的 '@ ／ "@
            quote = head[1]
            close = command.find("\n" + quote + "@", cursor + 2)
            end = length if close < 0 else close + 3
            if not (keep_expandable and quote == '"'):
                blank(cursor, end)
            cursor = end
            continue

        if head == "<#":  # 區塊註解
            close = command.find("#>", cursor + 2)
            end = length if close < 0 else close + 2
            if not keep_comments:
                blank(cursor, end)
            cursor = end
            continue

        char = command[cursor]

        # 行註解：`#` 只有在 token 起頭才起註解（`a#b` 是一個 token）。
        if char == "#" and (cursor == 0 or command[cursor - 1] in " \t\r\n;|&({"):
            close = command.find("\n", cursor)
            end = length if close < 0 else close
            if not keep_comments:
                blank(cursor, end)
            cursor = end
            continue

        if char in "'\"":
            scan = cursor + 1
            while scan < length:
                if char == '"' and command[scan] == "`":  # 反引號 escape
                    scan += 2
                    continue
                if command[scan] == char:
                    if scan + 1 < length and command[scan + 1] == char:  # '' ／ ""
                        scan += 2
                        continue
                    break
                scan += 1
            end = min(scan + 1, length)
            if not (keep_expandable and char == '"'):
                blank(cursor, end)
            cursor = end
            continue

        cursor += 1

    return "".join(out)


def statement_spans(masked: str) -> list[tuple[int, int]]:
    """語句（`;` 與換行分隔）在**原字串座標系**上的 `[start, end)` 清單。

    回位置而不是回切片：規則①要把「結構面找到的管線位置」與「展開面找到的 rc
    位置」放在同一把尺上比大小，切片會讓兩面的座標對不起來。
    """
    spans: list[tuple[int, int]] = []
    start = 0
    for separator in re.finditer(r"[;\n]", masked):
        spans.append((start, separator.start()))
        start = separator.end()
    spans.append((start, len(masked)))
    return spans


def _pipeline_spans(structural: str) -> list[tuple[int, int]]:
    """`statement_spans` 再把續行（行尾或行首的 `|`）併回同一條管線，左段才看得到上一行的指令。"""
    merged: list[tuple[int, int]] = []
    for start, end in statement_spans(structural):
        if merged and (structural[merged[-1][0]:merged[-1][1]].rstrip().endswith("|")
                       or structural[start:end].lstrip().startswith("|")):
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _rc_after_pipe(structural: str, expandable: str) -> bool:
    """規則①：管線污染 × 之後的 rc 讀取（先後與跨語句都算）。

    污染只由 `_blocking_pipe()` 開始、只由 `_statement_resets_rc()` 解除，一直延續到下一次真的外部
    呼叫（`$x = 1` 清不掉）；同一句內 rc 讀取要在污染管線**之後**才算
    （`"rc=$LASTEXITCODE" | Out-File` 是先展開再進管線，安全）。
    """
    shadowed = bool(_DEFINES_RE.search(structural))
    contaminated = False
    for start, end in _pipeline_spans(structural):
        pipe_pos = _blocking_pipe(structural[start:end])
        for read in _RC_READ_RE.finditer(expandable[start:end]):
            if contaminated or (pipe_pos is not None and read.start() > pipe_pos):
                return True
        if pipe_pos is not None:
            contaminated = True
        elif _statement_resets_rc(structural[start:end], shadowed):
            contaminated = False
    return False


def lint_command(command: str) -> list[str]:
    """回傳命中的違規訊息清單（空 list＝放行）。純函式，紅綠由注入自證。

    **不早退**：四條檢查全部跑完再一次回報。早退會讓第二、三條的訊號被第一條
    遮蔽，而遮蔽的方向是「看起來變乾淨」。
    """
    # 豁免只認**住在真註解裡**的標記（`keep_comments=True`：註解原樣留、字串照樣遮）。
    # 🔴 R79：上一版比對原文，於是任何在字串裡「提到」這個標記的指令——寫文件、
    # 寫探針、在訊息裡引述違規形態——會一次關掉全部三條檢查，且不留任何痕跡。
    # 舊版選擇比對原文的理由（豁免理由本來就可能含撇號，例如「don't」；先遮蔽再找
    # 會把那半行當成未閉合字串吞掉，讓合法豁免靜默失效＝誤擋方向）**仍然成立且已被
    # 保住**：遮蔽器是先看到 `#` 就跳到行尾，註解內的撇號從頭到尾不會被當成字串起頭。
    # 所以這不是拿誤擋換漏擋，是兩邊都拿到。
    if _EXEMPT_RE.search(mask_regions(command, keep_expandable=False,
                                      keep_comments=True)):
        return []

    structural = mask_regions(command, keep_expandable=False)
    expandable = mask_regions(command, keep_expandable=True)

    hits: list[str] = []

    # ① 管線 × 讀 rc（順序敏感 ＋ 跨語句污染）。
    if _rc_after_pipe(structural, expandable):
        hits.append(_RC_HINT)

    # ② 裸 cd／Set-Location（Push-Location／Pop-Location 不在此列）。
    if _NAKED_CD_RE.search(structural):
        hits.append(_CD_HINT)

    # ③ 裸 bash 跑 .sh（已走 Find-GitBash SSOT 者放行）。指令位置看結構面、
    #    `.sh` 佐證看原文，理由見 `_SH_SCRIPT_RE`。
    if (_BARE_BASH_RE.search(structural)
            and _SH_SCRIPT_RE.search(command)
            and not _FIND_GIT_BASH_RE.search(command)):
        hits.append(_BASH_HINT)

    # ④ git 說明頁（開瀏覽器）。
    if _GIT_HELP_RE.search(structural):
        hits.append(_GIT_HELP_HINT)

    return hits


def unattended_hits(command: str) -> list[str]:
    """無人看管那一跑的 commit／push 命中清單（空＝放行）。純函式，紅綠由注入自證。

    只讀**結構面**（引號／here-string／註解已遮蔽）；判準本身住
    `tools/lib/unattended_authz.py`（唯一的家，見該檔 docstring）。本檔沒有 git 解析器
    ⇒ 走它的正則路徑。`unquote_exe_paths()` 先跑（見該檔 import 處的 R85／SD-B3）。
    """
    return authz_hits(
        mask_regions(unquote_exe_paths(command), keep_expandable=False))


def main() -> int:
    try:
        if os.name != "nt":
            return 0  # 非 Windows 的載具規則不同，不誤傷

        payload = read_payload()
        if payload is None:
            sys.stderr.write(
                "[lint_powershell_command] payload 讀不出來（壞 JSON／空 stdin）⇒ "
                "本次不 lint。刻意不阻斷：硬擋唯一的 shell 載具，代價遠大於漏掉一次 lint；"
                "但也不靜默——守衛失效必須看得見。\n"
            )
            return 1  # degraded-payload: payload 讀不出來，本次沒 lint

        tool = str(payload.get("tool_name") or "")
        if tool != OWN_TOOL:
            if tool:
                return 0  # 射程不得擴大
            sys.stderr.write(
                "[lint_powershell_command] payload 沒有 tool_name ⇒ 無法判定射程，本次不 lint。\n"
            )
            return 1  # degraded-payload: 沒有 tool_name，本次沒 lint

        tool_input = payload.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if not isinstance(command, str) or not command.strip():
            sys.stderr.write(
                "[lint_powershell_command] PowerShell payload 沒有 command 字串 ⇒ 本次不 lint。\n"
            )
            return 1  # degraded-payload: 沒有 command 字串，本次沒 lint

        # 🔴 授權邊界先判，且**不經 `lint_command()`**：那支函式第一件事是認行內豁免，
        # 而無人看管的那個回合可以自己寫出豁免註解。順序本身就是判準的一部分。
        if os.environ.get(UNATTENDED_ENV):
            blocked = unattended_hits(command)
            if blocked:
                sys.stderr.write(
                    _SCOPE + "\n" + authz_header("ps-lint-ok") + "\n".join(blocked) + "\n")
                return 2

        hits = lint_command(command)
        if not hits:
            return 0
        sys.stderr.write(_HEADER + "\n\n".join(hits) + _FOOTER + "\n")
        return 2
    except Exception:  # noqa: BLE001 — fail-open 是刻意的，見模組 docstring 的 P0
        return 0


if __name__ == "__main__":
    sys.exit(main())
