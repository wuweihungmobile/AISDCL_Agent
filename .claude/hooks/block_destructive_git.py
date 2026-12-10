#!/usr/bin/env python
"""PreToolUse 守衛：擋下**會不可逆清掉工作樹內容**的 git 指令（R83）。

WHY（立案事實，不是假想；敘事全文已搬
`docs/06_quality/CrossPlatform_R95_GovWrite_Evidence.md` §史料搬遷）
------------------------
R83：一個 subagent 在**六包並行共用的工作樹**上跑 `git stash -q -u --keep-index`，
16 個修改檔＋4 個未追蹤檔瞬間消失；當時任務書**已寫著**「不要 git add / commit / push」
⇒ **禁令沒涵蓋到的那個動詞，就是被踩的那個**，而純文件約束對「當下的模型」零攔阻力
（本 repo 已判過兩次）。所以這一條必須是 hook 不是散文，且本檔**列舉會毀掉工作樹的
形態**，不是列舉「不准做的事」。

判準為何必須精準（另一半的設計約束）
------------------------------------
repo 原話：**擋到讓人無法工作的守衛會被整個關掉，而被關掉的守衛比沒有守衛更糟**——
它會讓人以為那一面有人在看。所以本檔對動詞**不做無差別封鎖**：

  · `git stash create` 是根 CLAUDE.md〈可重啟點四條件〉第 1 條**指定**的保全手法
    （「`git stash create` ＋ `git tag <輪次>-wip-preserved` 保全」）——擋掉它
    等於擋掉本 repo 自己的安全暫停 SOP，那會是這道鎖被拔掉的第一個理由。
  · `git reset`（mixed）與 `git reset --soft` 一個字節的工作樹內容都不動 ⇒ 放行。
  · 純切分支（`git checkout -b` / `git switch -c` / `git checkout <branch>`）⇒ 放行。
  · 所有唯讀查詢（`status`／`diff`／`log`／`show`／`stash list`／`stash show`…）⇒ 放行。

🔴 動詞的**危害射程**（R83 誤攔訂正；合成 repo 逐條實測全文見證據檔 §史料搬遷）
----------------------------------------------------------------------
誤擋是這道鎖被整個拔掉的路徑，但「不是共用樹就整條放行」是**錯的修法**——
`checkout -- <path>`／`restore`／`reset --hard`／`clean`／`switch -f` 危害**只限落腳的
那棵樹**（wt 內跑、主樹改動倖存），`stash` 全家**溢出到共用 `.git`**（`refs/stash`
是 repo 級，兩邊同一個 SHA ⇒ 不論在哪一棵樹都必須擋）。所以判準是**動詞感知**的：
先分類，再問樹；放寬只作用在前一族。

🔴 樹要從哪裡看出來？payload 的 `cwd`、hook 的 `os.getcwd()`、`$CLAUDE_PROJECT_DIR`
實測**三者恆等於專案根**（量測全文見證據檔 §史料搬遷）⇒ 在 hook 行程裡問 git 恆得
專案根、判準恆假。**唯一真的帶著樹資訊的是指令字串自己**：段內的 `cd`／`pushd`／
`Set-Location` 目標，與 `git -C <path>`；推導不出來就**不放寬**（fail-closed）。

放寬的四道前提（缺一即不放寬——每一條都對應一個實測到的漏擋）
--------------------------------------------------------------
1. 目錄**字面寫出來**且 `isdir()` 為真。理由是實測的：`cd /不存在; git clean -fdx`
   會因 `cd` 失敗而讓 `git` 落在**原來的 cwd（＝共用工作樹）**，用 `;` 串接時
   `&&` 的保護也不存在 ⇒ 目標不存在就必須當成「落在共用樹」。
2. 目標與專案根**互不包含**（雙向）。只判「不在專案根底下」會漏掉反向：
   `cd <專案根的上一層> && git clean -fdx` 會把整個專案目錄當未追蹤內容刪掉。
3. 指令內沒有 `--work-tree`／`--git-dir`／`--namespace`。實測：在 wt 內
   `git --git-dir=<主樹/.git> --work-tree=<主樹> checkout -- b.txt` rc=0，
   主樹的改動當場消失 ⇒ 這兩個選項能把危害導回任意樹，git 自己不會攔。
4. 指令內沒有子殼／群組／反引號／`popd`。`(cd /wt); git clean -fdx` 的 `cd` 作用域在
   `)` 就結束了，順序掃描會把後面那條誤判成落在 `/wt`——方向是**放行共用工作樹**。

`git -C` 是**反向**也要成立的那一半（`cd` 到別處不代表安全）：實測 `-C <主樹>` 會把
危害導回主樹 ⇒ 它必須被當成落腳目錄。pathspec 逃出當前工作樹則由 git 自己擋
（rc=128 fatal），本檔刻意不另加判準——兩者實測逐字見證據檔 §史料搬遷。

`--staged` 的取捨（刻意的、不是漏看；代價全文見證據檔 §史料搬遷）：
`git restore --staged <path>` 未同時帶 `--worktree`／`-W` 時**只動 index**，工作樹
內容原封不動 ⇒ 放行；兩者同時帶時工作樹會被覆寫 ⇒ 擋。

行為契約
--------
· `tool_name` 不在 `OWN_TOOLS ∪ GOV_TOOLS` → exit 0。射程不得擴大：matcher 若被
  改寬，守衛自己必須認得工具名（同 `block_bash_on_windows.py` 的第二道限縮）。
· 命中任一形態 → exit 2 阻斷，stderr 一次列出**全部**命中項（不早退——早退會遮蔽
  後面檢查的訊號，而遮蔽的方向是「看起來變乾淨」）。
· payload 解析不出工具名／指令 → **exit 1（出聲但不阻斷）**，不是 exit 2：shell
  載具是唯一工作面，硬擋一份讀不出內容的 payload 等於換掉整個工作面；真正要防的是
  **守衛靜默失效**，exit 1 已滿足（理由全文見證據檔 §史料搬遷）。「rc==2 才必須配窄
  matcher」由 `tools/tests/test_check_hooks_liveness.py::degraded_payload_verdict`
  機械釘住；本檔 matcher＝`OWN_TOOLS ∪ GOV_TOOLS`（R95 起）＝**恰好等於自己的射程**。
· 只想提醒的正常運作（有人值守改治理檔、`refs/stash` 被看不見的路動過）→ **exit 0＋
  `emit_to_model`**，不佔 exit 1：CC 只認 0（放行）與 2（阻斷），其餘碼一律顯示成
  hook error（DEF-200-440）。本檔的 exit 1 只留給上一條的退化 payload，每處同一行帶
  `# degraded-payload: <理由>`（`tools/tests/test_block_destructive_git_r83.py` 家族鎖）。
· 任何非預期例外 → exit 0（fail-open）。`.claude/settings.json` description 記載過的 P0：
  hook 誤觸 PreToolUse deny 會把**所有**工具硬鎖死，守衛自身絕不可成為那種故障源。

🔴 為何**不**加平台閘（鐵律三自問；論證全文見證據檔 §史料搬遷）：`git stash` 在
mac 清掉的檔案與 Windows 一模一樣，而事故就發生在 macOS——照抄姊妹檔的平台閘等於
在事故現場關掉它（`DEF-101-766` 的鏡像：單平台判準兩個方向都不可無條件外推）。

兩個逃生口（刻意是兩個層級，且刻意**不與既有變數共用**）
--------------------------------------------------------
1. 環境變數 `AUTOSDD_GIT_GUARD_OFF` 有設 → git／等待兩族 no-op（R95 起治理面唯讀
   另有自己的開關 `AUTOSDD_GOVWRITE_GUARD_OFF`，本開關刻意管不到它——見 R95 節）。
   🔴 **刻意不共用** `AUTOSDD_CONTEXT_GUARD_OFF`／`AUTOSDD_SENTINEL_OFF`：repo 明文
   「共用一個會讓『我只是想暫時別被擋』順手把別的保護一起關掉，而那件事沒有人會注意到」。
   🔴 這個出口**模型碰不到**，是刻意的不對稱：hook 是 `claude` 行程的子行程，讀的是
   **它自己的** `os.environ`；在 Bash 工具裡寫 `AUTOSDD_GIT_GUARD_OFF=1 git stash`
   只會影響那一條 `git` 的環境，對 hook 行程無效。要真的關掉，人必須在啟動 `claude`
   之前設好、或改 `.claude/settings.json` 的 `env`（那是一次看得見的檔案異動）。
2. 行內豁免 `# git-guard-ok: <WHY>`（住在**真註解**裡，理由必填）。體例對齊
   `lint_powershell_command.py` 的 `# ps-lint-ok:`，標記字樣刻意不同——共用一個標記
   會讓「為了避開 lint 而寫的豁免」順手把毀滅性 git 一起放行。
   正當用途：舵手要走 CLAUDE.md 的安全暫停 SOP 而需要一個本檔擋下的形態
   （例如事故後用 `git stash pop` 把東西**還原**回來）、或刻意重現缺陷／寫探針。
   🔴 已知弱點，誠實寫在這裡：**一個無人看管的模型回合可以自己寫出這行豁免。**
   出口仍然留著，因為沒有出口的窄守衛會被整個拔掉（repo 判例）；但補上一道邊界——
   `AUTOSDD_UNATTENDED` 有設（＝被排程叫起來、沒有人在看的那種回合）時，
   行內豁免**無效**，同 `lint_powershell_command.py` 對授權邊界的處置。

誠實劃界（本檔擋不到什麼——寫在這裡，因為讀到這支 hook 的人才是會誤以為它完整的人）
--------------------------------------------------------------------------------
· **不經 shell 的路徑**：MCP git 工具、`Write`／`Edit` 直接覆寫檔案、以及**寫在 `.py`
  檔裡**的 `subprocess.run(["git","stash"])`（工具面只看得到 `python foo.py`）。指令字串裡
  **直接寫出來**的那一種已在射程內（見下方 R84 記錄）；攔不到的改由 `stash_ref_sentinel()` 偵測。
· **放寬只認「字面寫出來的目錄」**：`cd "$WT" && git checkout -- x` 裡的 `"$WT"` 會被
  `mask_inert()` 抹成空白（本檔看不到殼變數的值）⇒ 推導不出目錄 ⇒ **仍然擋**。
  同理，靠**上一次** Bash 呼叫留下的持久 cwd（主 agent 的殼會保留 `cd`）落在拋棄式
  worktree、然後只寫裸 `git checkout -- x` 的形態也仍然擋——payload 的 `cwd` 實測是專案根，
  本檔看不到那個持久狀態。兩者都是 fail-closed 方向；要放寬就把目錄寫出來
  （`cd <絕對路徑> && …` 或 `git -C <絕對路徑> …`），或用行內豁免。
· **`stash` 在真正無關的第三方 repo 內也會被擋**（例如自己在 scratchpad `git init` 出來的
  合成 repo）。技術上可鑑別——`git rev-parse --git-common-dir` 在共用 repo 的 linked
  worktree 內指回共用 `.git`、在無關 repo 內指自己（本回合實測），但那要在推導出的目錄裡
  起一支 `git` 子行程，而換到的只是一個罕見情境，行內豁免已經覆蓋它。取「不為罕見情境
  在阻斷路徑上加子行程」那一邊，代價誠實寫在這裡。
· **執行檔路徑被引號包住**時（`& '<含空白的安裝路徑>/git.exe' stash` 這種寫法）：
  引號區段會被 `mask_inert()` 抹掉 ⇒ 那個 `git` token 消失 ⇒ 漏擋。這是「遮蔽以避免
  誤擋」的必然代價，方向與姊妹檔 `_EXE_HEAD` 相同（為何寫佔位符：原文＝證據檔 §4.8）。
· **別名／函式**：`alias gst='git stash'` 之後只寫 `gst`——判準看不到定義。
· **PowerShell 的反引號行接續**（`` git ` ``↵`` stash ``）：bash 的「反斜線＋換行」已折回
  （見 `_LINE_CONT_RE`），反引號那一種**刻意沒折**——理由與代價寫在該常數旁邊：
  一起折會把 bash 側 `` X=`git rev-parse HEAD` `` 的下一行併進同一段，而每段只取第一次
  git 呼叫 ⇒ 會把**已驗平台**原本擋得住的形態換成漏擋。Windows 側因此在這一點上有缺口。
· **heredoc 內容**：R84 起依**擁有者**分流——擁有者＝`<<` 左側**最近的那個非旗標 token**
  （由右往左找；`ssh host bash <<'EOF'` 的擁有者是 bash）。餵給殼的 body 是可執行結構、
  照常判；餵給別的直譯器的（`python - <<'PY'`）仍當資料遮掉（那是寫探針的標準寫法，
  不遮就是一整類誤擋），其中的 Python 層 git 呼叫由 `argv_git_fragments()` 接住。
  🔴 擁有者**不可用「整行有沒有出現殼的名字」判**：`cd /tmp/sh && python - <<'PY'` 實測
  會被那種寫法誤擋（SD-06）。
· **`-c` 載具**（`sh|bash|zsh|ksh|dash|pwsh|powershell -c`／`-Command`／`eval`）的**引號
  operand** R84 起是獨立平面（SD-01，先前整族漏擋）。仍漏：operand 沒加引號、operand 是
  變數（`sh -c "$CMD"`），且該平面**一律不套用換樹放寬**（看不到落在哪棵樹 ⇒ fail-closed）。
· **argv 的執行檔不是字面**：`[GIT,"stash"]`／`["git","-C",wt,"stash"]`／`$(which git) stash`
  **結構上擋不住**；`sudo`／`env`／`VAR=val` 這類**字面**前綴 R84 起會跳過（SD-08）。
· `git rm`／`branch -D`／`push --force`／`filter-branch`／**`git apply -R`**：**不在射程內**
  （前四者毀的不是未提交的工作樹內容；`apply -R` 是把剛套上的 patch 退回去的正當手法而且
  可逆 ⇒ 擋它是製造誤擋）。R84 起**在**射程內的新成員：`git worktree remove --force`
  （不帶 `--force` 時 git 自己會因樹是髒的而拒絕）與 `git checkout-index -f`。
· **`git worktree remove` 穿透連結**（DEF-200-702，2026-12-06 主 `.venv` 被刪的事故）：Windows
  上目標樹內有 junction／symlink 時，**帶不帶 `--force`、樹在不在專案內一律擋**（判準
  `worktree_paths.worktree_link_hazard` → `link_safe_remove.first_link`；放寬不適用，因為被毀的
  是連結目標而非本樹）。非 Windows、路徑不存在、讀不了＝放行（fail-open）。仍擋不到：連結在指令
  執行**之後**才建、同一條指令串內先 `rmdir` 再 `remove`（PreToolUse 看到的是執行前狀態，要
  分兩次呼叫）、`-C`／`cd` 之外以變數組路徑（解析不到 ⇒ 放行）、經 `-c` operand 或腳本內部的呼叫。
· **判準③的 call operator 邊界**（DEF-200-429，續 DEF-200-158）：`&` 之前（引號／註解
  遮蔽後以 `_` 佔位、去尾端空白）為空，或以 `&><|{(=` 收尾，一律當 PowerShell 呼叫運算子放行。
  仍會**誤放**：`cmd --opt= &`（尾端 `=` 被當賦值右值 ⇒ 漏擋）。仍會**誤擋**：`return & exe`
  （關鍵字後）、`<# 註解 #> & exe`（區塊註解遮蔽後是佔位）、`Set-Location C:\\dir\\`↵`& exe`
  （路徑以反斜線收尾 ⇒ `_LINE_CONT_RE` 把兩行折成一段）——誤擋走 `# waitform-ok: <理由>`。
  `"./job.sh" &`（引號包住的命令＋後綴 `&`）**不**在此列：quoted 視圖看得到前文 ⇒ 仍擋。
· **判準④（管線尾節遮蔽 rc）只認指令字串字面**（DEF-200-086）：看不到 `-c` operand／
  `ssh host '…'` 內的管線、`sudo tail`／`xargs` 這類前綴包裝、zsh 的 `$status`、`$?` 之前
  隔了別的指令（那讀的是別人的 rc）、函式／`trap` 內的讀取，更看不到**背景工作完成通知
  的 exit code**（不在任何指令字串裡）。豁免是**整條指令**粒度：任一處有小寫 `pipestatus`／
  `pipefail`（大寫 `PIPESTATUS` 只在殼不是 zsh 時算）就不判，一句用對、另一句用錯會漏——
  此為漏擋方向。誤擋方向：白名單濾器以 `exit` 傳有語意的 rc（`sort -c`／
  `awk '{exit N}'`／`sed '/x/q1'`）照樣命中，走 `# waitform-ok:`。
  zsh 一格（殼由 `SHELL` 判，缺席且 darwin ⇒ zsh）只認**執行面**的大寫 `$PIPESTATUS`／
  `${PIPESTATUS…}` 讀取；誤擋：餵給 bash 的 heredoc body 內它其實有效，走
  `# waitform-ok:`；漏擋：工具殼是 zsh 而 `SHELL` 不是（login 殼與工具殼不同時）。
· **引號失同步（SD-11）**：`mask_inert()` 判字串收尾時認得 `"…"` 內的 `$( … )`（巢狀引號／
  heredoc／括號深度；超過 `_NEST_MAX` 層或掃不成就退回平掃），引號外的反斜線跳過下一字元，並在
  任何字串掃到 EOF 仍未收尾時，以「字串不跨行」的第二視圖聯集補判。修前漏判、已修：
  `"$(… "\\"" …)"` 與 `"$(… '…"…' …)"`（含同行尾巴）、`echo don\\'t` 這種引號外的跳脫引號、
  `curl -d @"$f"`（沒有收尾的 `@"` 不是 here-string）；PowerShell 反引號 `` `" ``、ANSI-C
  `$'…\\'…'`、`"C:\\dir\\"` 這類掃描器看不懂的形態，  # platform-ok: 守衛語料
  **下一行起**已看得見。🔴 仍擋不到：那些看不懂
  形態的**同一行後半**；雙引號內命令替換的**內容**（`"$(git stash)"` 會執行卻被當資料遮掉，
  修前即如此）；`<<` 位移運算子與 `<<< word` 被當 heredoc 開頭而吞到 EOF（修前即如此）。
  🔴 **唯一比修前弱的形態**：PowerShell 裸字路徑以反斜線結尾又緊貼引號開頭（`C:\\dir\\"x"`）——
  引號外的反斜線規則是 bash 語意，該引號被當跳脫 ⇒ 同行尾巴漏擋（修前命中）。代價：同一條指令
  若同時有失同步與合法的多行字串，後者內部會被第二視圖當成可執行結構（方向是誤擋、不是漏擋）。
  史料見本輪證據檔〈九〉。
· **登記補遺**（SD-03／ARCH-02，不改判準）：皆為合成形態，P3／P4。真實語料的實例數是
  量測值（母體含子 agent 逐字稿）：現跑 `python tools/probe/shell_command_corpus.py --summary`，
  不寫成常數。機械記錄＝`tools/tests/test_block_destructive_git_r83.py::TestRegisteredGapsAreWitnessed`
  （DEF-200-463）：每項各有見證指令，守衛哪天抓到（或不再誤擋）即紅；登記與見證表多登少登皆紅。
  · 漏擋：`${#…}` 的 `#` 被當註解吃掉同行尾巴。
  · 漏擋：引號包住的光桿執行檔 `"git" stash`、`& 'git' stash`（同上「執行檔路徑被引號包住」一族）。
  · 漏擋：載具 `iex`／`Invoke-Expression`、`cmd /c "…"`、`Start-Process`（只對引數被引號包住
    的形態：`-ArgumentList 'stash'`；未加引號的 `-ArgumentList stash` 會被擋）；`pwsh -Command`
    只漏 operand 內再包 `iex`／`-EncodedCommand` 的形態（直形態兩工具皆擋，複審鏡實測）。
  · 漏擋：`-c`／`eval` operand 內的 `nohup … &`（判準①看不到 operand 內部）。
  · 漏擋：`-c` operand 的 `\\"` 跳脫與 `'"'"'` 拼接。
  · 漏擋：`bash <<< 'git stash'`（here-string 的 word 被當資料遮掉）。
  · 漏擋：`trap 'git stash' EXIT`（trap 內容在之後才執行）。
  · 誤擋（P05）：PowerShell 反引號跳脫引號內獨立成段的 `git stash`，
    例 `Write-Output "abc`"; git stash"`。
  · 誤擋：here-string／heredoc／引號資料內的**描述文字**含 `sh -c '<毀滅性 git>'` 或
    `["git","stash"]` 這類 `-c`／argv 形態字面（兩個平面讀原文、不經遮蔽，為了接住 heredoc 內
    的 Python 呼叫）；用 PowerShell here-string 寫報告／測試會被擋 ⇒ 改用 Edit／Write 寫檔。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

# payload 讀取住共用層 `tools/lib/platform_utils.py`（R81／SUB-S1-04 的既有紀律，本檔
# R83 收尾補上）。**長出第二個家的唯一入口就是自己碰 stdin**——本檔第一版正是那樣寫的，
# 被 `tools/tests/test_pre_commit_dispatcher_sigpipe.py::TestHookPayloadSingleHome` 判紅。
# 該紀律的實證：此前 7 支 hook 各帶一份手抄本，實測已漂移成 3 種行為，其中 3 支在頂層
# 非 object 的合法 JSON（`[1,2,3]`／`null`）上 rc=1 AttributeError ⇒ 阻斷級守衛的判定
# 根本沒產出。
# 🔴 與本檔 fail-open 契約不衝突：共用層不可達時退化成回 `{}`，正好走下面既有的
# 「讀不出 tool_name → rc=1 出聲不阻斷」分支；模組層不會爆掉，也不留第二份 JSON 解析。
# 形態逐字對齊姊妹檔 `lint_powershell_command.py`（同一個 shim、同一個 except 語意）。
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools", "lib"))
try:
    from platform_utils import emit_to_model, read_hook_payload  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（fail-open 是 P0）
    def read_hook_payload() -> dict:  # type: ignore[misc]
        return {}

    def emit_to_model(event: str, msg: str) -> bool:  # type: ignore[misc]
        return False  # 送不進模型 ⇒ 治理檔提醒消失（提醒面 fail-quiet，不影響阻斷語意）

# 🔴 自己的 stdout／stderr 強制 UTF-8（DEF-101-789）。缺這段時：locale 表達不了 CJK
# （en-US ＝ cp1252）→ 整段指引變 `\uXXXX` 逃脫字面；locale 表達得了但非 UTF-8
# （zh-TW ＝ cp950）→ 讀者端拿到亂碼。兩種都讓「阻斷有了、教學沒了」，而一支只會擋、
# 不會教的守衛正是會被拔掉的那種。
#
# 🔴 **走共用層而不是自己就地 reconfigure 一次**（R83 收尾訂正）。本檔第一版抄了姊妹檔
# `block_bash_on_windows.py` 的就地形態，並在註解裡寫「不 import 的理由是 fail-open 契約
# 要求零外部相依，且 `tools/` 不在 hook 行程的 sys.path 上」——那個理由**在本檔已不成立**：
# 上面為了 `read_hook_payload` 已經把 `tools/lib` 掛上 sys.path，而 `init_utf8_streams()`
# 自己的契約就是「取不到 SSOT 時靜默不動」＝與 fail-open 同向。
# 而代價是真的：`tools/tests/test_platform_utils_dedup.py::TestR75StdioUtf8HasOneImplementation`
# 是一條 **shrink-only** 棘輪，本檔一加就讓 `.claude/hooks` 的複本數由凍結值往上跑並當場
# 判紅。那道棘輪守的正是本 repo 反覆判過的病——同一份知識住第 N 個家，而只有一個家會被改。
# ⇒ 正解是消費既有的公開名，不是把棘輪往上釘（往上釘＝放寬，本 repo 明文禁止）。
try:
    from platform_utils import init_utf8_streams  # type: ignore[import-not-found]

    init_utf8_streams()
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（模組層崩潰繞得過 main()）
    pass

#: 本守衛自己的射程。matcher 與這個集合**刻意相等**：mac 上實際送出 shell 指令的工具是
#: `Bash`（本機 60 份逐字稿 7,189 次 tool_use 實測：Bash 4,083 次），Windows 上鐵律一
#: 禁用 Bash ⇒ 指令一律走 `PowerShell`。圈一組這個 harness 不會發出的名字，會讓阻斷臂
#: 蓋好了卻永遠不觸發（R80 對 `Task` 的實測：8,106 次 tool_use 裡出現 0 次）。
OWN_TOOLS = frozenset({"Bash", "PowerShell"})

GUARD_OFF_ENV = "AUTOSDD_GIT_GUARD_OFF"

# 「這一跑沒有人在看」訊號 ＋ 授權邊界判準 ＋ 兩族的訊息，唯一的家＝
# `tools/lib/unattended_authz.py`。R85／P12 前它們散在兩支 hook 內（訊號名兩份、
# 「豁免在本回合無效」的補述兩份、判準只有 Windows 那一份有）——而 mac 上那一份
# 結構上跑不到（matcher `PowerShell` ＋ `os.name != 'nt'` 兩道都對不上），
# 於是無人看管代理在 mac 可自由 commit／push（本輪 P3 實測）。
# 🔴 **刻意不包 try/except**：理由與 `context_budget_guard.py` 對 `quota_limits` 的
# 處置逐字同構——授權邊界不是能力提供者，給它 fallback stub 等於在共用層不可達時
# 靜默放行。硬 import 失敗＝traceback ＋ 非 0/2 的 rc＝出聲但不阻斷（看得見的失效）。
from system_file_guard import block_message_for  # type: ignore[import-not-found] # noqa: E402
from unattended_authz import (  # type: ignore[import-not-found] # noqa: E402
    UNATTENDED_ENV,
    authz_header,
    authz_hits,
    waiver_void_note,
)

# 🔴 P0-1：拋棄式 worktree 根目錄的正規化與包含判斷搬到 `tools/lib/
# worktree_paths.py`（理由同上——`guardrail_cli<=750` 零餘裕，且它與 `is_foreign_tree()`
# 同族，抽出去才不會第二次長出自己的正規化邏輯）。同 `unattended_authz` 刻意不包
# try/except：這是安全判準，import 失敗要 traceback 而不是靜默退化成放行。
from worktree_paths import (  # type: ignore[import-not-found] # noqa: E402
    is_under_disposable_worktree,
    worktree_remove_note,
)

#: 行內豁免：`# git-guard-ok: <WHY>`，WHY 必填（空白理由不算豁免，讓「刻意這樣寫」
#: 與「沒注意」分得開）。
_EXEMPT_RE = re.compile(r"#\s*git-guard-ok:\s*\S")

#: git 執行檔 token：允許路徑前綴（`/usr/bin/git`、`…\\git.exe`），但前綴必須以路徑
#: 分隔符結尾——否則 `legit`／`gitk` 這種字尾／字首巧合會被誤判。
_GIT_EXE_RE = re.compile(r"^(?:[^\s]*[\\/])?git(?:\.exe)?$", re.IGNORECASE)

#: git **全域**選項裡會吃掉下一個 token 的那幾個（`git -C <path> stash` 的 `<path>`
#: 不是子指令）。漏列的後果是把參數當成子指令 ⇒ 命中不了 ⇒ 漏擋，不是誤擋。
_GIT_GLOBAL_VALUE_OPTS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace",
    "--exec-path", "--config-env", "--super-prefix",
})

#: 指令分隔符（在**遮蔽後**的結構面上切）。`(`／`)`／`` ` ``／`{`／`}` 一併切，
#: 讓 `$(git stash)`、`` `git stash` ``、`if …; then git stash; fi` 都各自成段。
_SEP_RE = re.compile(r"[;&|()\n{}`]+")

#: bash 的行接續（`\` ＋ 換行）是**行內空白**，不是語句邊界。不先折回去的話，
#: `git \`↵`  stash -q -u --keep-index` 會被 `_SEP_RE` 的 `\n` 切成「git」與「stash …」
#: 兩段而**整條漏擋**——立案的那條指令換個換行位置就繞過去了。這不是假想形態：
#: 本機 60 份逐字稿、4,087 條 shell 指令實測有 30 條用了行接續，其中 17 條是 git 指令。
#: 替換成**等長**空白，維持 `mask_inert()` 那條「遮蔽後位置一一對應」的契約。
#: 🔴 PowerShell 的接續符是**反引號＋換行**，本檔刻意不折：反引號在 bash 是命令替換的
#: 邊界（`` X=`git rev-parse HEAD` `` 的收尾正好落在行末），一起折會把下一行併進同一段，
#: 而每段只取第一次 git 呼叫 ⇒ 反而把 bash 側原本擋得住的形態變成漏擋。取「漏擋不誤擋、
#: 且不拿已驗平台的守備去換未驗平台」那一邊，代價列在模組 docstring 的誠實劃界。
_LINE_CONT_RE = re.compile(r"\\\r?\n")

#: `git stash` 的**允許清單**（其餘一律擋，含裸 `git stash`＝push）。用允許清單而不是
#: 禁止清單，是因為 stash 的子指令會增加，而「新增的那個是不是安全」的預設答案必須是否。
_STASH_SAFE = frozenset({"create", "list", "show"})

#: 危害**只限指令實際落腳的那一棵工作樹**的子指令 ⇒ 落在非共用工作樹時可以放寬。
#: 實測依據見模組 docstring：wt 內 `git checkout -- b.txt` 後主樹改動倖存。
_WORKTREE_SCOPED = frozenset({"checkout", "restore", "reset", "clean", "switch"})

#: 危害**溢出到共用 `.git`** 的子指令 ⇒ 不論在哪一棵樹都擋，放寬對它無效。
#: 實測依據：wt 內 `git stash` 讓主樹 stash 深度 0→1、兩邊 `refs/stash` 同一個 SHA。
#: 這一格就是「只看樹就放行」會漏掉的東西，而漏掉的正是立案那條指令。
_SHARED_SCOPED = frozenset({"stash"})

#: 會改變後續指令落腳目錄的動詞（bash 與 PowerShell 的聯集，大小寫不敏感）。
#: `popd`／`pop-location` 刻意**不在**這裡——它們是「放寬殺手」（見 `_RELAX_KILLER_RE`）：
#: 還原到哪一棵樹要看堆疊，猜錯的方向是放行共用工作樹。
_CD_VERBS = frozenset({"cd", "chdir", "pushd", "push-location", "set-location", "sl"})

#: 讓「換樹放行」整條失效的形態。四類各自對應一個實測到的漏擋（見模組 docstring 前提 3、4）：
#: 兩個能把危害導到任意樹的 git 全域選項、命名空間重導、以及子殼／群組／反引號／`popd`
#: 這些會讓「順序掃描 `cd`」推導出錯誤落腳目錄的結構。
_RELAX_KILLER_RE = re.compile(
    r"--work-tree|--git-dir|--namespace|\bpopd\b|\bpop-location\b|[(){}`]", re.IGNORECASE)

# ══════════════════════════════════════════════════════════════════════════════
# 🔴 R84：上面〈誠實劃界〉那兩條缺口的**第一個真實命中**（不是假想，是本輪的事故）
# ══════════════════════════════════════════════════════════════════════════════
# 2026-08-12 00:21:13，一個 agent 送出的 Bash 指令裡有一行沒刪掉的草稿殘留：
#
#     cd <repo>; .venv/bin/python - <<'PY'
#     import sys, pathlib, subprocess, tempfile, os
#     ...
#     head = subprocess.run(["git","stash"],capture_output=True)  # NO
#     PY
#
# 它清空了 R84 全輪工作樹（**91 檔、+4658/-508**），已用 `git stash apply` 全額還原
# （`stash@{0}` ＝ `7b7ce22` 留作備份）。`capture_output=True` 把 `Saved working
# directory…` 吃掉、前面的 print 照常回傳 ⇒ **rc=0、無 stderr、看起來完全正常**；
# 送出它的 agent 事後誠實自陳「我全程只跑唯讀指令」——**它自己看不見**。
#
# 差分實測（對本檔餵真 payload，exit 2＝擋、0＝放行）：原凶逐字 **0**、裸 `git stash` 2、
# heredoc 內以 `os` 模組的 `system()` 起 `git stash` **0**、無 heredoc 的
# `subprocess.run(["git","stash"])` **0**、
# 純 shell `git stash push -u` 2 ⇒ 兩條缺口（heredoc body 被當資料遮掉 ＋ 不經殼的
# Python 呼叫）**各自單獨就足以放行**，所以只補一條沒有用。
#
# 修法刻意**不開第二個家**：不新寫一套子指令判準，而是把「Python 層的 git 呼叫」
# **正規化成一段 shell 文字**（`argv_git_fragments()`），再餵回既有的 `git_invocations()`
# ⇒ `_DISPATCH`／`_STASH_SAFE`／`-C` 落腳推導全部原封不動共用。同一份語意只有一個家。
#
# 🔴 為什麼要求「引號字面 ＋ 逗號」而不是看到 `git` 就抓：判準的精準度就是這道鎖的命。
#   · 序列面（`["git","stash"]`）要求**至少一組逗號分隔的引號字面**——殼陣列 `("a" "b")`
#     沒有逗號、`print("git stash")` 沒有第二個字面，兩者都不會命中。
#   · 單字串面（`os` 模組的 `system('git stash')`）**必須有具名的呼叫者**（`os` 的
#     `system`／`popen`、`subprocess.*`／`Popen`）。🔴 這兩個名字在本註解裡刻意
#     **不寫成帶點的完整形態**：`test_the_hook_spawns_no_subprocess` 對本檔的**程式區**
#     做子字串掃描（禁用清單見該測試，含 subprocess 的 import 形態、那兩個 os 呼叫、
#     以及問 git 根目錄的那個旗標），它分不出
#     「真的呼叫」與「註解裡提到」——寫回帶點形態會當場讓那道鎖轉紅。少了這個錨，
#     `python -c "print('git clean -fd')"`
#     會當場變成假紅——那條**本檔既有的放行測試就在守它**（`test_quoted_text_is_not_a_command`）。
#: Python 層 git 呼叫的兩種形態（掃**未經 `mask_inert()` 的原始字串**——heredoc body 正是
#: 被遮掉的那一段，遮完再掃就永遠是空的）。
#: 🔴 R84／SD-02：序列的**最後一個元素可有可無**（`(?:…)?` 那一格）。少了它，**一個尾逗號
#: 就足以整條漏擋**，而 `black` 的多行格式**預設就會產生尾逗號** ⇒ 原凶只要被格式化成多行
#: 就自動逃掉。實測逐字：`x=([ "git","stash" ])` → `'git stash'`；多一個逗號 → `''`（exit 0）。
_ARGV_SEQ_RE = re.compile(
    r"""[\[(]\s*(?:(['"])[^'"]*\1\s*,\s*)+(?:(['"])[^'"]*\2\s*)?[\])]"""
    r"""|(?:os\.(?:system|popen)|subprocess\.\w+|Popen)\s*\(\s*(['"])\s*(?:[^\s'"\\/]*[\\/])?git(?:\.exe)?\s[^'"]*\3""")
_ARGV_LIT_RE = re.compile(r"""(['"])([^'"]*)\1""")

#: 殼的名字只有**一個家**：heredoc 擁有者判定與 `-c` 載具判定都從這裡長出來（R73
#: `Find-GitBash` 的判例：同一份知識住兩個家、只有一個家會被改）。
_SHELLS = r"sh|bash|zsh|ksh|dash|pwsh|powershell"
#: 一個 **token** 是不是殼執行檔（允許路徑前綴與 `.exe`，但整個 token 必須就是它）。
#: 🔴 R84／SD-06：這裡是 `match` 對**單一 token**，不是 `search` 對整行——後者正是實測到的
#: 誤擋：`cd /tmp/sh && python - <<'PY' … PY` → BLOCK，同一條去掉 `/tmp/sh` → allow，
#: 路徑裡一個 `/sh` 就把 python 的 heredoc 判成殼結構。而**誤擋是這道鎖被整個關掉的路徑**。
_SHELL_EXE_RE = re.compile(rf"^(?:[^\s]*[\\/])?(?:{_SHELLS})(?:\.exe)?$", re.IGNORECASE)
#: 🔴 R84／SD-01：`-c` 載具＝**另一個獨立的指令平面**。`sh -c '<毀滅性 git>'` 的 operand
#: 被 `mask_inert()` 當引號資料遮掉 ⇒ 實測 exit 0，而**同一件事**寫成 `bash <<'EOF'` 是
#: exit 2——一擋一放，只因換了載具。成因與 heredoc 完全同構，故修法也同構：把 operand
#: 當獨立平面遞迴餵回 `git_invocations()`，**不新開第二套子指令判準**。
#: `eval "…"` 同族（裸 `eval git stash` 本來就擋得住——`git_invocations()` 掃每個 token 位置）。
_CARRIER_RE = re.compile(
    rf"""(?:(?<![-\w.])(?:[^\s'"]*[\\/])?(?:{_SHELLS})(?:\.exe)?(?:\s+-[\w-]+)*\s+-(?:[a-z]*c|command)(?![\w-])"""
    rf"""|(?<![-\w./])eval)\s+(?P<q>['"])(?P<op>.*?)(?P=q)""", re.IGNORECASE | re.DOTALL)
#: 🔴 R84／SD-08：argv 序列的**執行檔不一定在第 0 格**（`["sudo","git","stash"]`／
#: `["env","GIT_DIR=x","git",…]`）⇒ 往後找第一個非前綴 token。誠實劃界：元素是變數
#: （`[GIT,"stash"]`／`["git","-C",wt,"stash"]`）或 `$(which git) stash` **結構上擋不住**
#: ——本檔只看得到字面，那一族改由 `stash_ref_sentinel()` 事後偵測。
_EXEC_PREFIX = frozenset({"sudo", "env", "nice", "time", "timeout", "nohup", "exec", "command"})
#: 真的會改動 `refs/stash` 的 stash 子指令（`""`＝裸 stash＝push）。`create`／`apply`／
#: `list`／`show` 一個字節都不動那個 ref ⇒ 不該點亮哨兵的 ack 位元（R84／SD-04）。
_STASH_REF_WRITERS = frozenset({"", "push", "save", "pop", "drop", "clear"})


# 回傳值餵給既有的 `git_invocations()`＝零重寫共用同一份子指令語意。刻意**不**把結果
# substitute 回原字串：那樣它會落在 heredoc body 內，接著被 `mask_inert()` 整段遮掉
# （本輪實測過的順序陷阱），而分離成獨立平面就不受遮蔽影響。落腳目錄一律 `None`
# （看不見 `cwd=` kwarg）⇒ 換樹放寬對這一面不生效，方向是 fail-closed。
def argv_git_fragments(command: str) -> str:
    """把指令字串裡**不經殼直接看得到的 git 呼叫**正規化成一段 shell 文字（`;` 分隔）。"""
    out: list[str] = []
    for m in _ARGV_SEQ_RE.finditer(command):
        lits = [t for _q, t in _ARGV_LIT_RE.findall(m.group(0))]
        # 🔴 SD-08：執行檔不一定在第 0 格（`sudo`／`env`／`VAR=val`／`timeout 30` 前綴），
        # 往後找。純數字那一格是 `timeout`／`nice` 的**值**，不跳過就會停在它身上。
        while len(lits) > 1 and (lits[0].lower() in _EXEC_PREFIX or "=" in lits[0]
                                 or lits[0].isdigit()):
            lits = lits[1:]
        # 🔴 序列面必須是**真的 argv**：第一個字面就是 git 執行檔。缺這一條時，
        # 「一串命令字串的 tuple」（`("git checkout -p", "git restore -p")` 這種探針表）
        # 會被整串攤平成一段假的指令 ⇒ 全語料實測 3 筆假紅，全部由本條收掉。
        # 單字面面（`os` 模組的 `system('git stash')`）不受此限——它的錨是呼叫者名稱。
        if len(lits) > 1 and not _GIT_EXE_RE.match(lits[0]):
            continue
        out.append(" ".join(lits))
    # 🔴 SD-01：殼 `-c`／`eval` 的 operand 也是這種「殼文字看不到、但真的會執行」的平面。
    # operand 自己可能再包一層 ⇒ 遞迴；它是原字串的**真子字串**，所以一定會停。
    out += [s for m in _CARRIER_RE.finditer(command)
            for s in (m.group("op"), argv_git_fragments(m.group("op"))) if s]
    return ";".join(out)


#: `$?`／`${?}` 的讀取（`\$?` 逃脫與 `$$?`〔PID ＋ glob〕不算）。
_STATUS_READ_RE = re.compile(r"(?<![\\$])\$(?:\?|\{\?\})")
#: 大寫 `$PIPESTATUS`／`${PIPESTATUS…}`／`${#PIPESTATUS…}` 的讀取（區分大小寫，逃脫同上）。
#: zsh 沒有這個名字：判準④的 zsh 一格在遮蔽面上用它找讀取。
_PIPESTATUS_READ_RE = re.compile(r"(?<![\\$])\$(?:\{#?)?PIPESTATUS\b")
#: `mask_inert(keep_status=True)` 在雙引號內原樣保留的讀取＝上面兩者的聯集。
_KEPT_READS_RE = re.compile(f"{_STATUS_READ_RE.pattern}|{_PIPESTATUS_READ_RE.pattern}")


#: `"…"` 內 `$( … )` 巢狀掃描的深度上限：超過就當掃不成、退回平掃。不設上限時，病態輸入的
#: `RecursionError` 會被 `main()` 的 fail-open 吞掉＝守衛對那條指令整個失效。
_NEST_MAX = 16
#: 引號外的跳脫字元（bash 語意）；PowerShell 的反斜線只是路徑字元，代價見檔頭〈誠實劃界〉。
_SHELL_ESCAPE = "\\"
#: heredoc 開頭 `<<[-] [引號]WORD`：主迴圈與 `$( … )` 內的略過共用同一個家。
_HEREDOC_OPEN_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")


def _heredoc_term_end(text: str, body: int, word: str, lim: int) -> int:
    """從 `body`（開頭那行的換行處）起找獨立一行的 `word`；回該行結尾的索引，找不到回 -1。"""
    m = re.compile(r"^[ \t]*" + re.escape(word) + r"[ \t]*$", re.MULTILINE).search(
        text, body, lim)
    return m.end() if m else -1


# 引號收尾的判定（SD-11）：史料與修前形態見本輪證據檔〈九〉。
def _quote_close(text: str, i: int, lim: int, nest: bool, depth: int = 0) -> int:
    """`text[i]` 是引號開頭 → 回收尾引號的索引；`lim` 之前找不到回 -1。

    `"…"` 內的 `$( … )` 是獨立的殼語境，裡面的引號與 heredoc 自成一格（`nest=True`）；
    `nest=False` 是平掃：反斜線跳過下一字元、遇同款引號即收（修前唯一的做法）。"""
    quote, j = text[i], i + 1
    while j < lim:
        c = text[j]
        if c == quote:
            return j
        if quote == '"':
            if c == "\\":
                j += 1
            elif nest and c == "$" and text.startswith("$(", j):
                j = _subst_close(text, j + 2, lim, depth + 1)
                if j < 0:
                    return -1
        j += 1
    return -1


def _subst_close(text: str, j: int, lim: int, depth: int) -> int:
    """`$(` 之後的索引 → 配對 `)` 的索引；掃不成（括號不平衡、heredoc 沒收尾、太深）回 -1。"""
    level = 1
    while j < lim and depth <= _NEST_MAX:
        c = text[j]
        if c in "'\"":
            j = _quote_close(text, j, lim, True, depth)
            if j < 0:
                return -1
        elif c == "\\":
            j += 1
        elif c == "<" and text.startswith("<<", j):
            if text.startswith("<<<", j):
                j += 2
            elif m := _HEREDOC_OPEN_RE.match(text, j):
                body = text.find("\n", j)
                end = _heredoc_term_end(text, body, m.group(2), lim) if 0 <= body < lim else -1
                if end < 0:
                    return -1
                j = end - 1
        elif c == "(":
            level += 1
        elif c == ")":
            level -= 1
            if level == 0:
                return j
        j += 1
    return -1


def mask_inert(text: str, *, keep_comments: bool = False,
               keep_status: bool = False) -> str:
    """把「不是可執行結構」的區段換成**等長**空白：引號字串、here-string／heredoc、註解。

    等長是關鍵：遮蔽後與原字串位置一一對應，切段與比對才不會位移（體例同
    `lint_powershell_command.mask_regions()`）。換行刻意保留，語句切割才不會被遮蔽改變。

    🔴 **刻意是一支「兩種殼的聯集」而不是兩支 dialect 專屬實作**：本檔同時服務 Bash
    （mac）與 PowerShell（Windows），而兩者的惰性區段大部分重疊（`'…'`／`"…"`／`#`）。
    寫成兩份會讓同一份知識住兩個家、只有一個家會被改；寫成聯集則多認幾種對方沒有的
    形態（bash 沒有 `@'…'@`、PowerShell 沒有 heredoc），代價是**極罕見的過度遮蔽**，
    方向是漏擋而非誤擋——與本檔在 heredoc 上的取捨同向。

    `keep_comments=True`：註解**原樣保留**、字串照樣遮。只有行內豁免偵測在用——它要的
    正是「這個標記住在真註解裡，不是住在一段被引號包起來的資料裡」。

    `keep_status=True`（判準④，DEF-200-086）：**雙引號**字串內的 `$?`／`${?}`／大寫
    `$PIPESTATUS`／`${PIPESTATUS…}` 原樣保留——`echo "rc=$?"` 的 `$?` 會被殼展開，整段遮掉
    就看不見最常見的讀法；單引號內不展開，照遮。

    🔴 **兩個視圖的聯集**（SD-11）：先在正常視圖遮一次；若有字串掃到 EOF 仍未收尾（＝失同步，
    修前會把 EOF 前全遮）就再用「字串不跨行」的視圖遮一次，任一視圖看得見的字元就算看得見
    ——只會少遮、不會多遮；沒有失同步時行為與單一視圖逐字相同（多行字串的內部仍是資料）。
    """
    masked, desync = _mask_pass(text, keep_comments, keep_status, False)
    if not desync:
        return masked
    loose, _ = _mask_pass(text, keep_comments, keep_status, True)
    return "".join(a if a != " " else b for a, b in zip(masked, loose))


def _mask_pass(text: str, keep_comments: bool, keep_status: bool,
               loose: bool) -> tuple[str, bool]:
    """`mask_inert()` 的單一視圖；回 `(遮蔽後字串, 有沒有字串掃到上限仍未收尾)`。

    `loose=True`：字串不跨行（上限＝該行行尾），失同步最多隱藏同一行的其餘部分。"""
    out = list(text)
    n = len(text)
    i = 0
    nest = True  # 巢狀掃描失敗過一次就不再試（退回修前行為），成本才與輸入成線性
    desync = False
    eol = -1

    def blank(start: int, end: int) -> None:
        for k in range(start, min(end, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        ch = text[i]
        # 殼語境的反斜線跳過下一字元：`\"`／`\'` 是跳脫的引號、不是字串開頭（`echo don\'t`）
        if ch == _SHELL_ESCAPE:
            i += 2
            continue
        # PowerShell here-string：@'…'@ / @"…"@
        if ch == "@" and i + 1 < n and text[i + 1] in "'\"":
            quote = text[i + 1]
            end = text.find(quote + "@", i + 2)
            # 沒有收尾的 `@"` 不是 here-string（bash 的 `curl -d @"$f"`）：落到下面的引號分支
            if end >= 0:
                blank(i, end + 2)
                i = end + 2
                continue
        if ch in "'\"":
            lim = n
            if loose:  # 第二視圖：字串不跨行
                if i >= eol:
                    eol = text.find("\n", i)
                    eol = n if eol < 0 else eol
                lim = eol
            j = _quote_close(text, i, lim, nest)  # bash 的 "…" 內 \" 是逃脫；'…' 內沒有逃脫
            if j < 0 and nest and ch == '"':
                nest = False  # 巢狀掃不成：退回平掃（修前行為），之後的字串也不再試
                j = _quote_close(text, i, lim, False)
            if j < 0:
                desync = True  # 平掃也掃不到收尾＝失同步（見檔頭〈誠實劃界〉）
                j = lim
            blank(i, min(j + 1, n))
            if keep_status and ch == '"':
                for m in _KEPT_READS_RE.finditer(text, i, j):
                    out[m.start():m.end()] = m.group()
            i = min(j + 1, n)
            continue
        # PowerShell 區塊註解 <# … #>
        if ch == "<" and text.startswith("<#", i):
            end = text.find("#>", i + 2)
            end = n if end < 0 else end + 2
            if not keep_comments:
                blank(i, end)
            i = end
            continue
        # bash heredoc：<<[-] [引號]WORD  → 遮到獨立一行的 WORD 為止
        if ch == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            m = _HEREDOC_OPEN_RE.match(text, i)
            if m:
                word = m.group(2)
                body = text.find("\n", i)
                if body < 0:
                    blank(i, n)
                    i = n
                    continue
                end = _heredoc_term_end(text, body, word, n)
                end = n if end < 0 else end
                # 🔴 R84：body 是不是可執行結構，由 heredoc 的**擁有者**決定（見檔頭 R84
                # 記錄）。餵給殼 ⇒ 只遮 `<<WORD` 本身、停在 `body` 讓主迴圈照常往下遮
                # body 內的引號與註解；餵給別的直譯器 ⇒ 整段當資料遮掉（維持既有行為）。
                # 🔴 SD-06：擁有者＝`<<` 左側**最近的那個非旗標 token**（由右往左找），
                # 不是「整行有沒有出現殼的名字」——後者實測會被 `cd /tmp/sh`、
                # `grep -rn bash docs/` 這種與 heredoc 無關的字面騙到而**誤擋**。
                # 由右往左也順帶正確處理 `ssh host bash <<EOF`（擁有者是 bash 不是 ssh）
                # 與 `sudo bash <<EOF`／`env FOO=1 bash <<EOF`（前綴自動被跳過）。
                exe = next((t for t in reversed(text[:i].rsplit("\n", 1)[-1].split())
                            if not t.startswith("-")), "")
                stop = body if _SHELL_EXE_RE.match(exe) else end
                blank(i, stop)
                i = stop
                continue
        # 註解：# 只在行首或前面是空白／分隔符時才是註解（`foo#bar` 不是）
        if ch == "#" and (i == 0 or text[i - 1] in " \t\n;&|(){}`"):
            end = text.find("\n", i)
            end = n if end < 0 else end
            if not keep_comments:
                blank(i, end)
            i = end
            continue
        i += 1
    return "".join(out), desync


def has_exemption(command: str) -> bool:
    """行內豁免是否存在（只認**住在真註解裡**的標記：註解留、字串遮）。"""
    return bool(_EXEMPT_RE.search(mask_inert(command, keep_comments=True)))


def _short_flags(token: str) -> set[str]:
    """`-fdx` → {'f','d','x'}；長選項與非旗標回空集合（大小寫敏感，`-B` ≠ `-b`）。"""
    return set(token[1:]) if re.fullmatch(r"-[A-Za-z]+", token) else set()


# 🔴 抽出來的理由是 **LOC 預算**，不是整潔：本檔住在 `guardrail_cli` tier，R84 收窄
# 前餘裕只剩兩位數，而下面四個 handler 各自抄了一份逐字相同的三行迴圈。純提取、
# 零行為變更（`_short_flags` 的語意原封不動），既有的 handler 測試就是它的回歸鎖。
def _all_shorts(args: list[str]) -> set[str]:
    return {c for a in args for c in _short_flags(a)}


# `target` 為 `None`＝從指令字串推導不出來 ⇒ 呼叫端一律不放寬（fail-closed）。
# （docstring 改註解的理由同 `_all_shorts`：本檔的 LOC 預算把 docstring 也算成程式行。）
class GitCall(NamedTuple):
    """一次 git 呼叫：子指令、子指令之後的參數、以及**它會落腳在哪個目錄**。"""

    sub: str
    args: list[str]
    target: str | None


# `None` 的語意是「不知道」而不是「安全」——呼叫端對 `None` 一律不放寬。`cd -`（回上一個
# 目錄）與被 `mask_inert()` 抹成空白的殼變數都落在這一格。（docstring 改註解的理由同上。）
def _resolve_dir(base: str | None, token: str) -> str | None:
    """把 `cd <token>`／`git -C <token>` 的 token 解析成絕對目錄；解析不出回 `None`。"""
    if not token or token.startswith("-"):
        return None
    token = os.path.expanduser(token)
    if os.path.isabs(token):
        return token
    return None if base is None else os.path.join(base, token)


def git_invocations(command: str, *, start_dir: str | None = None) -> list[GitCall]:
    """從指令字串抽出每一次 git 呼叫，回 `GitCall`。

    刻意**掃描每一個 token 位置**去找 git 執行檔，而不是只看每段的第一個 token：
    `sudo git stash`／`FOO=1 git stash`／`time git stash`／`xargs git stash` 都是真實
    寫法，只認段首會全部漏掉。代價是 `man git stash` 這種把 git 當**資料**的裸寫法會
    被誤判——實測 repo 存量為 0 筆（引號／管線兩種常見寫法都不會命中），故取這一邊。

    落腳目錄由**順序掃描**得出：段是照字面順序走的，段首是切目錄動詞就更新當前目錄，
    之後的 git 呼叫繼承它；該次呼叫自己的 `git -C <path>` 再覆蓋一次（實測 `-C` 會把
    危害導回它指的樹，cwd 在別處也一樣 ⇒ 它必須贏過 `cd`）。子殼會讓這個順序假設失效，
    那一族由 `_RELAX_KILLER_RE` 整條關掉放寬，不在這裡處理。
    """
    found: list[GitCall] = []
    # 🔴 R85／SD-B3：`unquote_exe_paths()` 必須在 `mask_inert()` **之前**跑——鐵律二明訂的
    # `& '<絕對路徑>\git.exe' <sub>` 寫法整段會被遮蔽抹掉（實測：帶引號的絕對路徑寫法
    # 回空 list，同一條去掉引號則正常命中）。它長度逐字元不變，下面的
    # 等長不變式與位置比對照舊成立。（docstring 改註解的理由同 `_all_shorts`：本檔的
    # `guardrail_cli` LOC 預算把 docstring 也算成程式行。）
    masked = _LINE_CONT_RE.sub(lambda m: " " * len(m.group(0)),
                               mask_inert(unquote_exe_paths(command)))
    cur = start_dir
    for segment in _SEP_RE.split(masked):
        tokens = segment.split()
        if not tokens:
            continue
        if tokens[0].lower() in _CD_VERBS:
            cur = _resolve_dir(cur, tokens[1] if len(tokens) > 1 else "")
            continue  # 切目錄段不會同時是 git 段——分隔符已把它們切開
        for idx, token in enumerate(tokens):
            if not _GIT_EXE_RE.match(token):
                continue
            args = tokens[idx + 1:]
            j = 0
            target = cur
            while j < len(args) and args[j].startswith("-"):
                if args[j] in _GIT_GLOBAL_VALUE_OPTS:
                    if args[j] == "-C" and j + 1 < len(args):
                        target = _resolve_dir(target, args[j + 1])
                    j += 2
                else:
                    j += 1
            if j >= len(args):
                break  # 裸 `git`／只有全域選項——沒有子指令，不是本檔的射程
            found.append(GitCall(args[j].lower(), args[j + 1:], target))
            break  # 一段裡取第一次 git 呼叫即可（分隔符已把多次呼叫切開）
    return found


def relaxation_blockers(command: str) -> list[str]:
    """回**讓「換樹放行」失效**的形態（空 list＝沒有阻礙）。每一類都對應一個實測漏擋。"""
    masked = _LINE_CONT_RE.sub(lambda m: " " * len(m.group(0)), mask_inert(command))
    return sorted({m.group(0).lower() for m in _RELAX_KILLER_RE.finditer(masked)})


# 存在理由是一個實測到的漏擋，不是整潔：直接寫 `path + os.sep` 在 `path` 已是檔案系統根
# （`"/"`）時得到 `"//"`，而**沒有任何路徑以 `"//"` 開頭** ⇒ 包含判準在那一格恆假。
# `rstrip` 先去掉既有的末端分隔符再補一個，根與非根走同一條路。（docstring 改註解同上。）
def _dir_prefix(path: str) -> str:
    """回「用來判包含關係」的目錄前綴（末端恰好一個分隔符）。"""
    return path.rstrip(os.sep) + os.sep


def is_foreign_tree(path: str | None) -> bool:
    """`path` 是不是一棵「不是共用工作樹、也不含共用工作樹」的既存目錄。

    四道前提的實作（理由與實測見模組 docstring）：字面推導得出、`isdir` 為真、
    與專案根**互不包含**（雙向）。任何解析失敗一律回 `False`＝不放寬。
    """
    if not path:
        return False
    try:
        root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
        target = os.path.realpath(path)
        if not os.path.isdir(target):
            # `cd /不存在; git clean -fdx` ⇒ cd 失敗、git 落在原本的 cwd（共用工作樹）。
            return False
        # 🔴 前綴一律用 `_dir_prefix()` 造，不可寫 `p + os.sep`（獨立驗證輪實測的漏擋）：
        # 檔案系統根的 `"/" + "/"` ＝ `"//"`，沒有任何路徑以它開頭 ⇒ 反向包含判準對
        # `target == "/"` **恆假** ⇒ `cd / && git clean -fdx` 被放行（實測 rc=0，
        # 而前提 ② 明文說「與專案根互不包含（雙向）」⇒ 那是判準自陳與實作不符，
        # 屬本 repo 反覆判紅的「鎖存在但那一格沒有鑑別力」）。`cd /Users …` 那一級
        # 原本就擋得住，所以只有根這一格漏，也只有實測才看得見。
        if target == root or target.startswith(_dir_prefix(root)):
            return False  # 專案根本身，或開在 repo 內的 linked worktree ⇒ 保守擋
        return not root.startswith(_dir_prefix(target))  # 反向包含：clean 會把專案整包刪掉
    except Exception:  # noqa: BLE001 — 判不出就不放寬，同 `_looks_like_worktree_path`
        return False


# 這是**加在規格之外的一層**：`git checkout <path>`（不帶 `--`）與 `git checkout <branch>`
# 在字面上分不開，而前者是最常見的毀滅形態之一（`git checkout .` 尤其）。用「工作樹裡
# 存在同名檔案」當判準，是因為分支名與現存路徑同名在實務上罕見（真同名時 git 自己也會
# 喊 ambiguous）。解析不出／任何 OSError 一律回 False（＝放行），誤擋成本高於漏擋。
# （本段由 docstring 改成註解的理由與 `_all_shorts` 同一個：本檔的 `guardrail_cli` LOC
#  預算把 docstring 也算成程式行，而 R84 這批治本要在**不調高預算**的前提下塞進來。）
def _looks_like_worktree_path(token: str, base: str | None = None) -> bool:
    """`git checkout <token>` 的 token 是不是工作樹裡真的存在的檔案／目錄。"""
    if not token or token.startswith("-"):
        return False
    try:
        root = base or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        return os.path.exists(os.path.join(root, token)) or os.path.exists(token)
    except Exception:  # noqa: BLE001 — 見 docstring：解析不出就放行
        return False


def _checkout_hit(args: list[str], target: str | None = None) -> str | None:
    flags = {a for a in args if a.startswith("-")}
    shorts = _all_shorts(args)
    if flags & {"--force", "--discard-changes"} or "f" in shorts:
        return "git checkout -f／--force／--discard-changes（強制切換會丟掉未提交的修改）"
    if "--" in args and args.index("--") + 1 < len(args):
        return "git checkout … -- <path>（把工作樹的檔案還原成 treeish 的內容，改動直接消失）"
    # 🔴 建分支旗標一出現，後面那個位置參數就是**分支名**不是路徑 ⇒ 路徑啟發式必須關掉。
    # 實測的誤擋：`git checkout -b docs`（repo 內真的有 `docs/` 目錄）會被判成路徑還原。
    # 這是普查抽樣時抓到的，不是想像——語料裡 `git checkout -b <name>` 是常見寫法。
    if flags & {"--orphan", "--detach", "--track"} or shorts & {"b", "B", "t"}:
        return None
    positional = [a for a in args if not a.startswith("-")]
    if positional and _looks_like_worktree_path(positional[0], target):
        return (f"git checkout {positional[0]}（工作樹中存在同名檔案／目錄 ⇒ 這是**路徑**"
                "還原不是切分支，改動直接消失）")
    return None


def _restore_hit(args: list[str], target: str | None = None) -> str | None:
    shorts = _all_shorts(args)
    if ("--staged" in args or "S" in shorts) and not ("--worktree" in args or "W" in shorts):
        return None  # 只動 index，工作樹內容原封不動——取捨理由見模組 docstring
    return "git restore（預設 --worktree：把工作樹的檔案還原，未提交的改動直接消失）"


def _stash_hit(args: list[str], target: str | None = None) -> str | None:
    sub = next((a for a in args if not a.startswith("-")), "")
    if {"-h", "--help"} & set(args) or sub.lower() in _STASH_SAFE:
        return None
    return (f"git stash {sub or '(裸 stash＝push)'}（把整個工作樹的改動搬走／搬回；在**多包"
            "並行共用工作樹**上這一下會清掉別人正在寫的檔案——R83 實測 16 個修改檔 + 4 個"
            "未追蹤檔瞬間消失）")


def _clean_hit(args: list[str], target: str | None = None) -> str | None:
    if "--dry-run" in args or "n" in _all_shorts(args):
        return None  # -n／--dry-run 只印不刪
    return "git clean（直接刪除未追蹤檔案，且不進 stash、不進 reflog ⇒ 沒有還原路徑）"


def _switch_hit(args: list[str], target: str | None = None) -> str | None:
    if not ({"--force", "--discard-changes"} & set(args) or "f" in _all_shorts(args)):
        return None
    return "git switch -f／--force／--discard-changes（強制切換會丟掉未提交的修改）"


# 🔴 R84／SD-07：`git worktree remove --force` 毀的正是「未提交的工作樹內容」（不帶
# `--force` 時 git 自己會因為樹是髒的而拒絕 ⇒ 那一半安全，本檔不擋）。它既不屬
# `_WORKTREE_SCOPED`（危害在**參數**指的那棵樹，不是指令落腳的那棵）也不屬
# `_SHARED_SCOPED`（不動 `refs/stash`）⇒ 兩個集合都不進，放寬寫在這個 handler 自己身上。
#
# 🔴 **放寬是量出來的，不是設計出來的**：本輪對逐字稿全語料（4,017 筆／去重 3,740 種）
# 新舊判準各跑一次，新增命中 6 種**全部**是這個動詞，而逐筆判讀 6/6 都是「拆掉自己的
# 拋棄式樹」（`.claude/worktrees/agent-*` 收工清理、scratchpad 沙盒 teardown、
# `/private/tmp/...` 測試樹）——**一筆事故形態都沒有**。無差別擋它就是拿一個從未發生的
# 危害，去換一個天天發生的誤擋，而 repo 已判過「誤擋是這道鎖被整個關掉的路徑」。
# ⇒ 判準改成問**被拆的是誰**：目標樹落在共用專案樹之外（`is_foreign_tree`，含「路徑不存在
# ⇒ 判不出來 ⇒ 不放寬」的 fail-closed）才放行；落在專案樹內（典型是**另一個 agent 還活著的**
# `.claude/worktrees/agent-*`）照擋。順帶一提 `git worktree remove` 結構上碰不到主工作樹
# （git 自己回 `fatal: … is a main working tree`）⇒ R83 立案那個形態它做不出來。
#: harness 自己的 agent 沙盒樹（`isolation: "worktree"` 建在這裡、收工就拆）。它住在專案
#: 根底下 ⇒ `is_foreign_tree()` 判它「不是外樹」而擋下，但那是**routine teardown**：全語料
#: 6 筆新增命中裡有 3 筆就是它。放行的代價誠實寫在這裡——拆掉一棵**還有 agent 活著**的沙盒
#: 樹會被放行；那個危害與 `rm -rf <該目錄>` 同級，而本檔本來就不守 `rm`。
#
# 🔴 P0-1：識別「這是不是拋棄式 worktree」的正規化與包含判斷已搬到
# `tools/lib/worktree_paths.py::is_under_disposable_worktree()`（理由與零 LOC 代價見
# 該模組檔頭）。R96 版在這裡自己寫的是**純字串包含**（`_DISPOSABLE_WT in normcase(victim)`），
# 不解析 `..`——`<repo>/.claude/worktrees/../../AutoClaude` 這種路徑 `realpath` 後其實落在
# 拋棄式樹**之外**（等於 `<repo>/AutoClaude`），卻因為字面上仍帶著 `.claude\worktrees\` 這段
# 子字串而被判定放行；同一招甚至能繞出 `<repo>/.claude/worktrees/../..`＝repo 根自己。
# 兩例當回合實測見 `tools/tests/test_worktree_paths.py` 與
# `test_block_destructive_git_r83.py::TestR84WorktreeRemoveForce
# .test_dotdot_traversal_disguised_as_disposable_worktree_is_blocked`。新函式比對前把
# `victim` 也 `realpath()`＋`normcase()`，改成**前綴**（不是子字串）比對，對齊
# `is_foreign_tree()` 的既有手法，`..` 穿越與大小寫／分隔符混用同時收斂。
# 混合分隔符／NTFS 大小寫不敏感的回歸鎖（**平台中性**，以 `ntpath` 顯式注入 Windows 語意，
# 所以 mac／Linux 上也真的走進這一格）＝`TestR84WorktreeRemoveForce
# .test_the_mixed_separator_shape_is_judged_on_every_platform` 與
# `…_the_windows_case_insensitive_shape_is_judged`。


def _worktree_hit(args: list[str], target: str | None = None) -> str | None:
    pos = [a for a in args if not a.startswith("-")]
    victim = _resolve_dir(target, pos[1] if len(pos) > 1 else "") or ""
    forced = ("--force" in args or "f" in _all_shorts(args)) and not (
        is_foreign_tree(victim) or is_under_disposable_worktree(victim))
    return pos[:1] == ["remove"] and worktree_remove_note(victim, forced) or None  # DEF-200-702


# 🔴 R84／SD-07 同族：`git checkout-index -f -a` 用 index 的內容強制覆寫工作樹。它是
# plumbing、實務上幾乎沒有人手寫（全語料實測 0 筆）⇒ 假紅面為零，故收；但也別把它
# 當成這一格的主力。**刻意不收的是 `git apply -R`**：那是「把剛套上的 patch 退回去」的
# 正當手法、而且可逆（再套一次就回來），擋它是在製造誤擋，方向與本檔的設計約束相反。
def _checkout_index_hit(args: list[str], target: str | None = None) -> str | None:
    if not ("--force" in args or "f" in _all_shorts(args)):
        return None
    return "git checkout-index -f（用 index 的內容強制覆寫工作樹檔案，未提交的改動直接消失）"


def _reset_hit(args: list[str], target: str | None = None) -> str | None:
    hit = {"--hard", "--merge", "--keep"} & set(args)   # 預設 mixed 與 --soft 不動工作樹
    return (f"git reset {sorted(hit)[0]}（重寫工作樹內容；"
            "`git reset` 預設的 mixed 與 --soft 不會，所以本檔只擋這三個）") if hit else None


_DISPATCH = {
    "stash": _stash_hit,
    "checkout": _checkout_hit,
    "restore": _restore_hit,
    "reset": _reset_hit,
    "clean": _clean_hit,
    "switch": _switch_hit,
    "worktree": _worktree_hit,
    "checkout-index": _checkout_index_hit,
}


_SPILL_NOTE = (
    "\n     ↳ **換一棵工作樹不會讓它變安全**：`refs/stash` 是 repo 級的。實測——在 linked "
    "worktree 內 stash，主樹的 stash 深度 0→1、兩邊 `rev-parse refs/stash` 是同一個 SHA。")
_BLOCKER_NOTE = (
    "\n     ↳ 這條指令**看起來**落在共用工作樹之外，但同時出現了 {} ⇒ 落腳目錄推導不可信，"
    "本檔不放寬（理由與實測見 hook 模組 docstring〈放寬的四道前提〉）。")


def destructive_git_hits(command: str, *, start_dir: str | None = None) -> list[str]:
    """回**全部**命中理由（不早退：早退會遮蔽後面的訊號，方向是「看起來變乾淨」）。

    `start_dir`＝這條指令開跑時的 cwd（production 由 payload 的 `cwd` 提供）。給 `None`
    時完全不放寬，那是直接呼叫本函式的 fail-closed 預設。

    放寬只作用在 `_WORKTREE_SCOPED` 那一族，且四道前提全過才放；`_SHARED_SCOPED`
    （stash 全家）不論在哪一棵樹都擋——實測依據見模組 docstring。
    """
    hits: list[str] = []
    # 🔴 R84：兩個平面。① 殼文字本身；② Python 層 argv ＋ 殼 `-c`／`eval` 的 operand（見
    # `argv_git_fragments()`）。②**必須**是獨立平面而不是就地 substitute：原凶那條的
    # argv 住在 heredoc body 裡，就地取代之後會連同 body 一起被遮掉（實測 exit 仍為 0）。
    hidden = argv_git_fragments(command)
    # 🔴 放寬殺手也**必須**在 ② 上跑一次（SD-01 落地時自測抓到的洞）：`sh -c '(cd /wt);
    # git clean -fdx'` 的子殼括號住在引號裡，在 ① 的遮蔽面上是空白 ⇒ 只看 ① 會判成
    # 「這條落在 /wt」而放行，實際上 `)` 已經結束了 cd 的作用域、git 落在共用工作樹。
    blockers = relaxation_blockers(command) or relaxation_blockers(hidden)
    calls = git_invocations(command, start_dir=start_dir)
    calls += [c for c in git_invocations(hidden) if c not in calls]
    for call in calls:
        handler = _DISPATCH.get(call.sub)
        if handler is None:
            continue
        hit = handler(call.args, call.target)
        if not hit:
            continue
        if call.sub in _SHARED_SCOPED:
            hits.append(hit + _SPILL_NOTE)
            continue
        if call.sub in _WORKTREE_SCOPED and is_foreign_tree(call.target):
            if not blockers:
                continue  # 危害只限那一棵樹，而那棵樹既不是、也不含共用工作樹 ⇒ 放行
            hit += _BLOCKER_NOTE.format("／".join(f"`{b}`" for b in blockers))
        hits.append(hit)
    return hits


# ══════════════════════════════════════════════════════════════════════════════
# 🔴 R84 偵測層：攔截器**結構上**接不到的那一半（本 repo「失效必須可偵測」紀律）
# ══════════════════════════════════════════════════════════════════════════════
# 上面每一道判準都只看得到**指令字串**。真正動了 `refs/stash` 卻不經過這裡的路至少四條：
# MCP git 工具（不是 Bash 呼叫）／別的 session（本行程看不到）／**寫在 `.py` 檔裡**的
# `subprocess.run(["git","stash"])`（工具面只看得到 `python foo.py`，argv 在檔案裡）／
# 別名與殼函式。這四條**不可能**靠加判準關掉 ⇒ 只能改成「事後一定看得見」。
#
# 判準刻意只看 `refs/stash` 這一個 ref：它**只會**因 stash push／pop／drop／clear 而變，
# 而那正好是本檔守的那一族。（一起看 `logs/HEAD` 是第一版的寫法，已否決——它每次
# `git commit` 都會變，那是天天發生的合法動作 ⇒ 常駐亮燈，而常駐全亮的燈等於沒有燈。）
#
# 🔴 假紅面為零的關鍵是那個 ack 位元：凡「上一次工具呼叫的指令字串裡出現過 stash」
# （不論被擋、被豁免、還是 `stash create` 這種放行形態），本次就不出聲——那一次變動
# **本守衛看見了**，不是隱形的路。只有「ref 變了、而上一次沒有任何 stash 經過」才報。
#
# 成本近零且平台中立：兩次讀檔＋一次寫檔，**不起子行程**（本檔的
# `test_the_hook_spawns_no_subprocess` 明文禁止；PreToolUse 每次工具呼叫都會跑）。
# 狀態檔住 `.git/`（不是 tempdir）⇒ 天生逐 repo 隔離、不會被別的 checkout 汙染，
# 而且 git 自己不追蹤它。誠實劃界：`.git` 是**檔案**的 linked worktree 內寫入會失敗 ⇒
# 該情境下哨兵靜默不作用（回 `None`），這是刻意的 fail-open，同本檔的 P0 契約。


# 🔴 R84／SD-04：ack 位元**不可以用子字串判**。修訂前 `main()` 傳的是 `"stash" in command`
# ⇒ 上一條指令只要「提到」stash（`grep -rn stash docs/`、`ls .git/autosdd_stash_sentinel`、
# 甚至本檔自己的檔名出現在指令裡）就把 ack 點亮，下一次**真的** drift 便靜默；而它同一次
# 已把 state 改寫成新 SHA ⇒ 之後再也不會報＝**永久吞掉**，不是延後。修法是重用
# `git_invocations()`（含 argv／`-c` 兩個隱藏平面）而不是字串比對，並且只認真的會改動
# `refs/stash` 的那幾個子指令。
def stash_writer_seen(command: str) -> bool:
    """這條指令裡真的有一次**會改動 `refs/stash`** 的 git 呼叫嗎？"""
    calls = git_invocations(command) + git_invocations(argv_git_fragments(command))
    return any(c.sub == "stash" and next((a for a in c.args if not a.startswith("-")), "").lower()
               in _STASH_REF_WRITERS for c in calls)


def stash_ref_sentinel(root: str | None = None, ack: bool = False) -> str | None:
    """`refs/stash` 相對**上一次工具呼叫**有沒有在本守衛看不見的地方被動過。"""
    git = Path(root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()) / ".git"
    ref, state = git / "refs" / "stash", git / "autosdd_stash_sentinel"
    now = ref.read_text(encoding="utf-8").strip() if ref.is_file() else ""
    head, _, seen = (state.read_text(encoding="utf-8") if state.is_file() else "").partition(" ")
    try:
        state.write_text(f"{now} {int(ack)}", encoding="utf-8")
    except OSError:
        return None
    if not head or now == head or seen.strip() == "1":
        return None
    return (f"[block_destructive_git] 🔴 refs/stash {head[:12]} → {now[:12] or '(空)'}，而上一次"
            "工具呼叫裡沒有任何 stash 經過本守衛 ⇒ 有一條它攔不到的路動了 stash（MCP git 工具／"
            "別的 session／`.py` 檔內的 subprocess／別名）。"
            "立刻查 `git stash list` 與 `git status`。\n")


# ══════════════════════════════════════════════════════════════════════════════
# 鐵律六（R84／`DEF-200-044`）：**等待／確認的機制自己靜默壞掉 ⇒ 無做工空轉**
# ══════════════════════════════════════════════════════════════════════════════
# WHY 這一族住在**這一支** hook 而不是新開一支
# --------------------------------------------
# 本檔已經是「PreToolUse × 讀 Bash／PowerShell 指令字串 × 平台中立」那個觀測面上
# 唯一的住戶（見 `OWN_TOOLS` 與模組 docstring）。鐵律六要判的兩種形態**只住在指令
# 字串裡**，需要的輸入與本檔逐字相同 ⇒ 另開一支等於把同一個 payload 解析、同一份
# `mask_inert()`、同一套逃生口語意各再抄一份，而那正是本 repo 反覆判紅的
# 「同一份知識住兩個家、只有一個家會被改」（R73 `Find-GitBash` 的形態）。
# 代價誠實寫在這裡：本檔的檔名說的是 git，而它現在也守一族與 git 無關的東西。
# 取「共用觀測面、不長第二個家」那一邊，並以本節標題把射程寫明。
#
# 立案事實（R83 收輪實帳，不是假想）
# ----------------------------------
# `nohup <cmd> > log 2>&1 &` 讓工作**脫離 harness 的完成追蹤**：實測外層 rc=0、0 秒
# 就返回，而那個工作同一刻還活著 ⇒ harness 的完成通知講的是外層那個殼。實帳
# **00:39 → 01:27 共 48 分鐘零工作**，靠掌舵者來問才發現。
# 另一半：`until ! pgrep -f 'X'` 兩支並行時**兄弟互匹**（各自命中對方的 `sh` 與
# `pgrep`）⇒ `until ! …` 永不退出。`man pgrep` 只排除**自己與祖先**，所以它在單支
# 試跑下永遠是綠的——這正是「失敗表徵與正常進行完全相同」。
#
# 🔴 判準② **不得**建在 `mask_inert()` 之上（獨立驗證輪的實測，SD-01）
# --------------------------------------------------------------------
# 判準②要判的東西——自我否定字元類 `run_root[_]unittests`——**正好住在被遮掉的那個
# 引號字串裡**。直觀實作（把 operand 也從遮蔽字串上取）會讓「壞形態」與「已修好的
# 形態」在遮蔽面上完全同形 ⇒ 兩種都放行。實測逐字：
#     FAIL "until ! pgrep -f 'run_root_unittests'; do sleep 5; done" -> []
# ⇒ 本檔採**兩軌**：迴圈頭／`;`／`do`／`pgrep` 這些**結構**在遮蔽字串上定位（避免
# 命中引號內的假結構），operand 則以**同一 offset 從原字串取**（`mask_inert()` 明文
# 保證等長 ⇒ offset 一一對應）。
#
# 🔴 假紅普查的**量測面**（SD-02；R83 鐵律五那套「對全庫 tracked 檔普查」對本族是錯的）
# ------------------------------------------------------------------------------------
# 這兩種形態**不住在 repo 裡**——它們是模型當回合現寫、送進 Bash 工具的字串。實測：
# tracked 檔上的命中**全部落在描述它們的 `.md` 散文**（根 CLAUDE.md、Defect_Log），
# 而 hook 結構上讀不到 `.md` ⇒ 照 tracked-檔普查法會得到「全是假紅」的錯誤結論並
# 否決一個好判準。正確母體＝逐字稿裡真的送出過的 `tool_input.command`，
# 可重跑產物＝`tools/probe/shell_command_corpus.py`（同時也補上鐵律五缺的那一份）。

#: 判準①的 `wait` 豁免（**指令全域**，不只同一段）。SD-02 逐筆判讀出的唯一假陽性是
#: `nohup true; python … & BGPID=$!; wait $BGPID`——`wait` 與 `nohup` 段不同段，
#: 而它是**正確**形態（外層殼真的阻塞到工作做完）⇒ 豁免必須跨段成立。
_WAIT_RE = re.compile(r"(?<![\w./-])wait(?![\w.-])")
#: 判準①的標的動詞。`disown`／`setsid` 與 `nohup` 同族：都把子行程從「外層殼結束時
#: 會被追蹤到」的關係裡拆開。
_NOHUP_RE = re.compile(r"(?<![\w./-])nohup(?![\w.-])")
_DETACH_RE = re.compile(r"(?<![\w./-])(?:disown|setsid)(?![\w.-])")
#: statement 邊界：**只切 `;` 與換行，刻意不切 `&`**——`&` 正是判準①要找的東西。
#: 不切段的後果是假陽性（`nohup foo; bar &` 被判成同一件事）；切 `&` 的後果是漏擋
#: （`nohup foo &` 自己被切成兩半）。
_STMT_SEP_RE = re.compile(r"[;\n]+")
#: 迴圈頭與 `pgrep`（判準②，在**遮蔽面**上定位）。
_LOOP_HEAD_RE = re.compile(r"(?<![\w.-])(?:until|while)(?![\w.-])")
_PGREP_RE = re.compile(r"(?<![\w./-])pgrep(?![\w.-])")
#: 條件的結束邊界：第一個 `;`／換行／`do`／`then`。`docker` 這種含 `do` 的字元不會命中
#: （右側 `\w` 邊界），引號內的 `do` 也不會（在遮蔽面上已是空白）。
_COND_END_RE = re.compile(r"[;\n]|(?<![\w.-])(?:do|then)(?![\w.-])")
#: `pgrep` 會**吃掉下一個 token** 的旗標（漏列 ⇒ 把旗標的值當 pattern ⇒ 誤判方向）。
_PGREP_VALUE_SHORT = frozenset("uUGPsgtd")
_PGREP_VALUE_LONG = frozenset({
    "--uid", "--euid", "--group", "--parent", "--session", "--pgroup",
    "--terminal", "--delimiter", "--ns", "--nslist", "--runstates",
})
#: 判準②的行內豁免。**刻意與 `# git-guard-ok:` 不同字樣**：共用一個標記會讓「為了
#: 放行一個等待形態而寫的豁免」順手把毀滅性 git 一起放行（同本檔既有的兩層逃生口論述）。
_WAITFORM_EXEMPT_RE = re.compile(r"#\s*waitform-ok:\s*\S")
#: 判準④（DEF-200-086）的 rc 遮蔽型濾器：管線的 rc 是**最後一節**的 rc，而這些濾器
#: 幾乎不會失敗 ⇒ 前面指令的失敗被整個吃掉。🔴 刻意**不含** `grep`／`rg`／`test`／
#: `jq`：它們的 rc 有語意（`ls | grep x; echo $?` 是合法用法），判它們是整批假紅，
#: 會讓這道鎖被整個關掉。白名單內以 `exit` 傳有語意 rc 的用法（`sort -c`、
#: `awk '{exit N}'`、`sed '/x/q1'`）判準分不出來，會被擋——出口是 `# waitform-ok:`
#: （見 `waitform_hits` docstring）。
_RCMASK_FILTERS = frozenset({
    "tail", "head", "tee", "sed", "awk", "cut", "sort", "uniq", "wc", "cat", "tr",
    "column", "less", "more"})
#: 語句／管線運算子，在遮蔽面上切。第一個選擇分支只負責**吃掉**重導（`2>&1`／`&>`），
#: 讓它的 `&` 不被當成背景運算子；真正的邊界是第 1 個捕獲群。`{`／`}` 刻意不切
#: （`${?}` 要保持完整）。
_PIPE_OPS_RE = re.compile(r"[<>]&|&>>?|(\|&|\|\||&&|[|;&\n()`])")
#: 豁免（指令任一處出現即整條不判）：這三個是 rc **不被**遮蔽的正解，不是遮蔽。例外：大寫
#: `PIPESTATUS` 在 zsh 殼不算（zsh 沒有它，讀到空字串），見 `waitform_hits` ④。
_RCMASK_SAFE_RE = re.compile(r"pipestatus|pipe_?fail", re.IGNORECASE)
#: ④ 命中理由的固定前綴：`main()` 靠它決定頁尾附哪一份（只有 ④ 時不附等待機制那份
#: 長篇指引）。`_RCZSH_TAG`＝同一判準的 zsh 一格（讀大寫 `PIPESTATUS`），同樣只有 ④。
_RCPIPE_TAG = "管線尾節是 rc 遮蔽型濾器"
_RCZSH_TAG = "zsh 沒有大寫 `PIPESTATUS`"
_RCZSH_HIT = (_RCZSH_TAG + "：`${PIPESTATUS[…]}` 在 zsh（本機 Bash 工具殼）展開成**空字串**，讀到的"
              "不是 rc——表徵與成功相同（DEF-200-086）。bash 才有大寫；zsh 的陣列叫小寫 "
              "`pipestatus`、下標從 1 起（`${pipestatus[1]}`）。正解：先導檔再讀 rc——"
              "`cmd > /tmp/o.log 2>&1; echo rc=$?; tail -5 /tmp/o.log`")


def _tool_shell_is_zsh(env: dict[str, str] | None = None, platform: str | None = None) -> bool:
    """Bash 工具的殼是不是 zsh（純函式；`env`／`platform` 可注入，缺省取行程環境與
    `sys.platform`）。`SHELL` 的 basename 恰為 `zsh` ⇒ 是；`SHELL` 缺席（或空）才看平台：
    darwin 的預設殼是 zsh。其餘一律否——bash／未知殼維持放行（寧可漏擋，不誤擋）。"""
    shell = (os.environ if env is None else env).get("SHELL", "")
    if shell:
        return re.split(r"[\\/]", shell)[-1] == "zsh"
    return (sys.platform if platform is None else platform) == "darwin"


def _fold(command: str, *, quoted: bool = False, keep_status: bool = False) -> str:
    """遮蔽 ＋ 折回 bash 行接續，回**與原字串等長**的結構面（判準①～④共用）。

    `quoted=True`（DEF-200-429）：被遮掉的**非空白**字元改填 `_` 佔位而不是空白，用來回答
    「這個 `&` 之前**有沒有東西**」——`"./job.sh" &` 遮蔽後前文全空白，會被誤當成段首的
    call operator。只換空白字元 ⇒ `;`／換行位置不變，兩個視圖切出的段一一對應。
    """
    masked = mask_inert(command, keep_status=keep_status)
    if quoted:
        masked = "".join("_" if m == " " and c not in " \t\r\n" else m
                         for m, c in zip(masked, command))
    return _LINE_CONT_RE.sub(lambda m: " " * len(m.group(0)), masked)


def _background_amps(segment: str) -> bool:
    """這一段裡有沒有**真的背景化**的 `&`（排除 `&&`／`2>&1`／`&>`／`|&`／call operator）。

    每一種排除都對應一個會製造假紅的真實寫法：`a && b`（邏輯與）、`cmd 2>&1`（重導，
    與背景毫無語意關係）、`cmd &> log`（bash 的合併重導）、`cmd |& next`（管線含 stderr）、
    PowerShell 呼叫運算子 `& <exe>`（DEF-200-158 只放行段首；DEF-200-429 擴及**任何**前面
    沒有命令可背景化的位置：`; & $py x`、縮排後的 `& $py x`、`$r = & git …`、`{ & exe }`、
    `(& exe)`、`| & exe`）。判準＝`&` 之前（去尾端空白）為空，或以 `&><|{(=` 收尾。
    後綴 `cmd &` 前文以命令字元收尾 ⇒ 仍是背景。呼叫端要餵 `_fold(quoted=True)` 的段。
    """
    for i, ch in enumerate(segment):
        if ch != "&":
            continue
        if i + 1 < len(segment) and segment[i + 1] in "&>":
            continue                                   # `&&` / `&>`
        head = segment[:i].rstrip()
        if not head or head[-1] in "&><|{(=":
            continue                                   # 見 docstring：前面沒有命令可背景化
        return True
    return False


# `tools/lib/shell_tokens.py` 的兩個原語，唯一的家在那裡（R84／C8 的減法：兩者都與
# 「毀滅性 git 判準」零交集）。形態與上面 `read_hook_payload` 那一格逐字相同（同一條
# sys.path、同一種 fail-open），退化方向都是**少擋**而不是憑殘缺資料誤擋：
#   · `shell_tokens`（判準②取 operand）不可達 ⇒ 切不出 token ⇒ 判準②不出手。
#   · `unquote_exe_paths`（R85／SD-B3，把引號包住的執行檔絕對路徑還原成 basename；
#     必須跑在 `mask_inert()` **之前**，否則遮蔽會把整段連 `git.exe` 一起抹掉）
#     不可達 ⇒ 恆等 ⇒ 退回 R85 之前的行為。這裡不必再蓋硬 import：`unattended_authz`
#     與它同目錄共用同一條 sys.path，真的不可達時那一行會先炸 ⇒ 姿態已是 fail-loud。
try:
    import shell_tokens as _st  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（fail-open 是 P0）
    _st = None  # type: ignore[assignment]
_shell_tokens = getattr(_st, "shell_tokens", lambda text: [])
unquote_exe_paths = getattr(_st, "unquote_exe_paths", lambda text: text)
_ci_poll_hit = getattr(_st, "ci_poll_hit", lambda view: None)  # 判準⑤的本體住 shell_tokens
_ci_poll_is = getattr(_st, "ci_poll_is", lambda reason: False)


def _pgrep_full_operand(rest: str) -> str | None:
    """`pgrep` 之後的參數列 → 「`-f` 有帶時的那個 pattern」；否則 `None`。

    `None` 有兩種來源，兩者都刻意**不擋**：① 沒有 `-f`（那樣 pgrep 只比對**行程名**，
    兄弟的 `sh -c` 包裝與 `pgrep` 自己都不會命中 ⇒ 不是本判準的危害形態）；
    ② 有 `-f` 但 pattern 缺漏（那是 usage error，擋它換不到任何東西）。
    """
    toks = _shell_tokens(rest)
    full = False
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok.startswith("--"):
            if tok in ("--full",):
                full = True
            if tok in _PGREP_VALUE_LONG:
                i += 2
                continue
            i += 1
            continue
        if len(tok) > 1 and tok.startswith("-"):
            if "f" in tok[1:]:
                full = True
            if tok[-1] in _PGREP_VALUE_SHORT:
                i += 2
                continue
            i += 1
            continue
        return tok if full else None
    return None


def _self_negating(pattern: str) -> bool:
    """pattern 是否用了**字元類自我否定**（`run_root[_]unittests`／`[p]ython.*X`）。

    這是 CLAUDE.md 鐵律六 ✅ 那一格逐字指定的形態，也是本判準的**放行面**：
    只要 pattern 裡有一段非空的 `[…]`，這條指令的字面就不再匹配它自己（兄弟的
    `sh -c` 與 `pgrep` 自身都帶著原始字面）⇒ 鑑別力保住、死鎖消失。
    實測（本輪，同一 pattern 兩支並行）：自我否定版兩支皆 rc=1（零命中），
    對真標的仍 rc=0（命中 2 支）。
    """
    return bool(re.search(r"\[[^\]]+\]", pattern))


def _rcmask_filter(view: str) -> str | None:
    """判準④的本體：`view`（`_fold(keep_status=True)`）裡有沒有「尾節是遮蔽型濾器的
    管線，且**緊接的下一個指令**讀 `$?`」；有則回該濾器名。`$?` 永遠是上一個指令的
    rc，隔了別的指令讀到的就不是管線的 rc。"""
    view = re.sub(r"(\|&?)[ \t]*\n+", r"\1 ", view)  # 運算子結尾換行：bash 視為同一條
    parts: list[tuple[str, str]] = []
    opened: list[bool] = []  # 每個尚未關閉的 `(` 是不是行程替換 `<(`／`>(`
    sep, pos = "", 0
    for m in _PIPE_OPS_RE.finditer(view):
        op = m.group(1)
        if op is None:
            continue  # 重導（`2>&1`／`&>`）只是被吃掉，不是邊界
        if op == "(":
            opened.append(m.start() > 0 and view[m.start() - 1] in "<>")
        elif op == ")" and opened and opened.pop():
            op = ")<"  # 行程替換的收尾：裡面的管線 rc 本來就讀不到 `$?`
        parts.append((sep, view[pos:m.start()]))
        sep, pos = op, m.end()
    parts.append((sep, view[pos:]))
    for i, (sep, text) in enumerate(parts[:-1]):
        if sep not in ("|", "|&") or parts[i + 1][0] in ("|", "|&", ")<"):
            continue  # 不是管線的**最後一節**（或它收在行程替換裡）
        words = text.split()
        while words and re.match(r"\w+=", words[0]):
            words.pop(0)  # `LC_ALL=C sort` 的前綴賦值
        name = words[0].rsplit("/", 1)[-1] if words else ""
        # 索引前掃，不用切片 `parts[i + 1:]`：切片每個濾器命中複製一次整串尾巴，n 條管線
        # 是 O(n²)（8 萬條 19.8 秒，超過 PreToolUse 逾時 10 秒＝hook 被殺＝fail-open，連
        # 毀滅性 git 守衛一併失效）。`islice` 要走過前 i 項，同樣平方。DEF-200-086。
        if name in _RCMASK_FILTERS and _STATUS_READ_RE.search(
                next((parts[j][1] for j in range(i + 1, len(parts))
                      if parts[j][1].strip()), "")):
            return name
    return None


def waitform_hits(command: str, *, run_in_background: bool = False,
                  tool: str = "Bash") -> list[str]:
    """鐵律六的命中理由（空 list＝通過）。**五條**判準，共用同一個遮蔽面。

    · ① `nohup`／`disown`／`setsid` 與背景 `&` 同一 statement
    · ② `until`／`while` 的**條件內**出現裸 `pgrep -f <非自我否定 pattern>`
    · ③ `run_in_background=True` 搭一個**自己就會立刻返回**的指令（背景 `&`／`disown`）
      — 本輪實測 payload 真的帶得到這個旗標（`tool_input.run_in_background: true`，
        前景呼叫則整個 key 不存在）⇒ 這一條不是靜態推論。前綴 `&`（PowerShell 呼叫運算子
        `; & exe`／`= & exe`／`{ & exe }`）不算背景，見 `_background_amps()`（DEF-200-429）。
    · ④ （僅 `tool="Bash"`；DEF-200-086）管線**尾節**是 rc 遮蔽型濾器（`tail`／`head`／
      `tee`／`sed`／`awk`／`cut`／`sort`／`uniq`／`wc`／`cat`／`tr`／`column`／`less`／
      `more`），且**緊接的下一個指令**讀 `$?`／`${?}`：讀到的是濾器的 rc，不是前面指令
      的。豁免：指令內任一處有小寫 `pipestatus`／`pipefail`，或大寫 `PIPESTATUS`（僅殼
      不是 zsh 時；行內 `# waitform-ok:` 走 `main()` 的共用豁免）。🔴 刻意**不判**
      `grep`／`rg`／`test`／`jq`（rc 有語意，`ls | grep x; echo $?` 合法）與「只有管線、
      沒讀 rc」。PowerShell 側的 `$LASTEXITCODE` 另由 `lint_powershell_command.py` 守。
      🔴 **zsh 一格**：殼是 zsh（`_tool_shell_is_zsh()`）且無小寫／`pipefail` 時，**執行面**
      讀大寫 `$PIPESTATUS`／`${PIPESTATUS…}`（雙引號內照樣展開；單引號、反斜線逃脫、非殼
      heredoc 是資料）也命中——zsh 沒有這個名字，讀到空字串，與管線尾節是誰無關。
      🔴 **誤擋方向的劃界**：白名單內的濾器若以 `exit` 傳**有語意的 rc** 也會被擋——
      `sort -c`（未排序回 1）、`awk '{exit 3}'`、`sed '/x/q1'`——判準分不出濾器自己的 rc
      語意（transcripts 母體零例）；餵給 bash 的 heredoc body 內的大寫 `PIPESTATUS` 其實
      有效，zsh 一格仍會擋。出口：行內 `# waitform-ok: <WHY>`（理由必填；
      `AUTOSDD_UNATTENDED` 有設時無效），或改讀 `${PIPESTATUS[0]}`（bash）／
      `${pipestatus[1]}`（zsh）。
    · ⑤ （Bash 與 PowerShell 兩種工具都判；本體住 `tools/lib/shell_tokens.py::ci_poll_hit`，hook
      只剩薄接線以守 `guardrail_cli<=750`；立案＝掌舵者真機回報 sid 680d8411-58ac-4adb-9e23-
      521f6a7bb557，2026-11-14）**迴圈內輪詢 `gh run`**：`while`／`until`／`do { } while|until`／
      `for (;;)` 的條件或迴圈體內出現 `gh run list|view|watch`。事故形狀：手寫背景輪詢以短 SHA
      查 `gh run list --commit`，回 `[]` 且 rc=0，結束條件永不成立，CI 全綠後主控閒置 78 分鐘——
      手寫迴圈沒有自己的截止時間，也分不出「還沒跑完」與「查不到」。出口＝`python tools/ci_wait.py
      --commit <rev>`（背景跑、輸出導檔；自帶硬截止時間、先解完整 SHA、查無 run 大聲失敗）。
      🔴 **本條不吃行內 `# waitform-ok:`**（事故那一行就帶著豁免；`main()` 只對①～④套用豁免），
      `AUTOSDD_UNATTENDED` 與否都一樣；給人的逃生口 `AUTOSDD_GIT_GUARD_OFF` 照舊有效。單次（不在
      迴圈內）的 `gh run list|view` 一律不判；迴圈後的單次查詢也不判（`do { } while (…); gh run
      list` 的尾巴 `while` 不另算迴圈）。誠實劃界：看不到 `-c`／`Invoke-Expression` operand 內
      的迴圈、經變數或別名間接呼叫的 gh、`foreach`／`for x in` 這類有限迴圈（刻意不判）；
      `shell_tokens` 不可達時退化為不判⑤（同其他共用原語的 fail-open 方向）。

    🔴 `wait` 豁免（全指令任一處出現即成立）**只罩 ①③、不罩 ②④**——`until ! pgrep …` 的
    死鎖與有沒有 `wait` 無關。這個不對稱是實作逐字的形狀（①③ 住在 `if not waited:` 內、
    ②④ 在它外面）。🔴 **本 docstring 是這一族「有幾條判準」的 SSOT**：實作住在這裡，而
    CLAUDE.md 鐵律六與缺陷帳本各自另有一份不同版本（QA-03：同一份知識三個家、三種內容）。
    """
    masked = _fold(command)
    hits: dict[str, None] = {}

    waited = bool(_WAIT_RE.search(masked))
    if not waited:
        # 兩個視圖切出的段一一對應：`&` 的前文看 quoted 視圖，動詞看 masked 視圖
        for segment, shown in zip(_STMT_SEP_RE.split(masked),
                                  _STMT_SEP_RE.split(_fold(command, quoted=True))):
            if not _background_amps(shown):
                continue
            if _NOHUP_RE.search(segment) or _DETACH_RE.search(segment):
                hits["nohup／disown／setsid ＋ 背景 `&`：這個工作**脫離 harness 的完成追蹤**"
                     "（實測外層 rc=0、0 秒返回，而工作同一刻還活著 ⇒ 完成通知講的是外層"
                     "那個殼）。R83 收輪實帳：00:39 → 01:27 共 48 分鐘零工作"] = None
            elif run_in_background:
                hits["`run_in_background: true` 搭一個自己就會立刻返回的指令（段內有背景 "
                     "`&`）：叫醒你的是**外層殼結束**的那一刻，而它 0 秒就結束 ⇒ 通知到達時"
                     "工作還在跑（PowerShell 的 `& <exe>` 是呼叫運算子、不算背景；被擋的若是"
                     "這種寫法＝誤判，請回報 DEF-200-429）"] = None
        if run_in_background and _DETACH_RE.search(masked):
            hits["`run_in_background: true` 搭 `disown`／`setsid`：同上，外層殼與真正的"
                 "工作已經沒有父子關係 ⇒ harness 追蹤不到它結束"] = None

    for head in _LOOP_HEAD_RE.finditer(masked):
        start = head.end()
        stop = _COND_END_RE.search(masked, start)
        end = stop.start() if stop else len(masked)
        for pg in _PGREP_RE.finditer(masked, start, end):
            # 🔴 operand 從**原字串**同 offset 取（SD-01：遮蔽面上它是空白 ⇒ 好壞同形）
            operand = _pgrep_full_operand(command[pg.end():end])
            if operand is None or _self_negating(operand):
                continue
            hits[f"`{head.group(0)}` 的條件內用裸 `pgrep -f {operand}`：兩支並行時**兄弟"
                 f"互匹**（各自命中對方的 `sh` 與 `pgrep`）⇒ `until ! …` 永不退出。"
                 f"`man pgrep` 只排除**自己與祖先**，所以單支試跑永遠是綠的。"
                 f"改成字元類自我否定：`{operand[:1]}[{operand[1:2] or '_'}]{operand[2:]}` "
                 f"這種形態（只否定自己、不減損鑑別力）"] = None

    hits.update(dict.fromkeys(filter(None, [_ci_poll_hit(masked)])))  # ⑤
    zsh = _tool_shell_is_zsh()
    # 豁免標記：大寫 `PIPESTATUS` 只在殼不是 zsh 時算；小寫 `pipestatus` 與 `pipefail` 一律算
    safe = [m for m in _RCMASK_SAFE_RE.findall(command) if not (zsh and m == "PIPESTATUS")]
    if tool == "Bash" and not safe:
        view = _fold(command, keep_status=True)
        if zsh and _PIPESTATUS_READ_RE.search(view):
            hits[_RCZSH_HIT] = None
        elif name := _rcmask_filter(view):
            hits[f"{_RCPIPE_TAG}：`… | {name}` 之後讀 `$?`，讀到的是 `{name}` 的 rc、"
                 f"不是前面那條指令的——前面失敗會被整個吃掉（`sh -c 'exit 7' | tail -1; "
                 f"echo $?` 印 0），表徵與成功相同（DEF-200-086）。正解：先導檔再讀 "
                 f"rc——`cmd > /tmp/o.log 2>&1; echo rc=$?; tail -5 /tmp/o.log`；或 "
                 f"bash 用 `${{PIPESTATUS[0]}}`、zsh 用 `${{pipestatus[1]}}`"
                 f"（Bash 工具殼是 zsh）"] = None
    return list(hits)


def has_waitform_exemption(command: str) -> bool:
    """判準①～④的行內豁免（只認住在**真註解**裡的 `# waitform-ok: <理由>`）；⑤不吃豁免。"""
    return bool(_WAITFORM_EXEMPT_RE.search(mask_inert(command, keep_comments=True)))


_WAITFORM_HEADER = (
    "🔴 這條指令的**等待／確認機制自己會靜默壞掉**，已擋下（鐵律六／`DEF-200-044`）。\n"
    "  一句話的本體：**我用來等待／確認的那個機制自己壞掉，而失敗的表徵與「還在正常"
    "進行」完全相同。**\n"
    "  本次命中：\n"
)
# SA-01：④ 單獨命中時首行就給解法——正解曾埋在第三段，新視窗被擋後要讀完才找得到出口。
# 首行先講主語：前面還有 harness 加的 hook error 前綴，無主語的「已擋下」會被讀成「Bash 被擋」。
# DEF-200-469：範圍句是**任何一種**阻斷訊息的第一句（見 `main()` 末段）。「本身都能用」的清單依
# 平台各寫各的——hook 零相依，自己判平台：Windows 上 Bash 工具被鐵律一停用，寫它能用是假話。
_USABLE_TOOLS = ("PowerShell／Read／Write／Edit" if sys.platform == "win32"
                 else "Bash／Read／Write／Edit")
_RC_NOT_RUN = f"🔴 這一次呼叫沒有執行（只擋這條指令字串，{_USABLE_TOOLS} 本身都能用）："
_RCPIPE_LEAD = (
    _RC_NOT_RUN + "`… | head`／`… | tail` 之後讀 `$?`，讀到的是 head／tail 的 rc。"
    "正解：`cmd > /tmp/o.log 2>&1; echo rc=$?; tail -n 20 /tmp/o.log`"
    "（輸出很短就直接跑，別接管線；鐵律六／`DEF-200-086`）\n"
)
_RCZSH_LEAD = (
    _RC_NOT_RUN + "`${PIPESTATUS[0]}` 在 zsh（本機 Bash 工具殼）展開成空字串，讀到的不是 rc。"
    "zsh 要寫 `${pipestatus[1]}`（下標從 1 起）；最穩："
    "`cmd > /tmp/o.log 2>&1; echo rc=$?; tail -n 20 /tmp/o.log`（鐵律六／`DEF-200-086`）\n"
)
_WAITFORM_FOOTER = (
    "\n"
    "  改用**有契約的**事件源（照鐵律六的 ✅ 那兩格）：\n"
    "   · `run_in_background: true` ＋ 一個**會阻塞到真的做完**的前景指令\n"
    "     （Bash 工具說明逐字：`it keeps running across turns and re-invokes you when it"
    " exits`\n"
    "       ⇒ 叫醒你的是那個行程結束的那一刻，所以它必須一直活到工作真的做完）\n"
    "   · 真的要自己輪詢 → 條件的比對面**不含自己**（字元類自我否定）：\n"
    "        until ! pgrep -f 'run_root[_]unittests'; do sleep 20; done\n"
    "   · 已經背景化、而你要等它 → 同段補 `wait`（本守衛對帶 `wait` 的指令整條放行）\n"
    "\n"
    "  🔴 只有「等額度 reset」與「等人介入」是合法的無事件源停等。其餘任何停等都必須有"
    "一個\n"
    "     會**主動叫醒你**的事件源；掛不掛得上，是派工前就要決定的事，不是事後補救。\n"
    "\n"
    "  真的確定要這樣寫？行內豁免 `# waitform-ok: <理由>`（必填；gh run 輪詢不適用）。\n"
)
_RCPIPE_FOOTER = (
    "\n"
    "  本判準只認**尾節**是 tail／head／tee／sed／awk／cut／sort／uniq／wc／cat／\n"
    "  tr／column／less／more 的管線，且**緊接**的下一個指令讀 `$?`；`grep`／`rg`／\n"
    "  `test`／`jq` 這類 rc 有語意的濾器**不判**，指令內有 `PIPESTATUS`／`pipestatus`／\n"
    "  `pipefail` 也放行（zsh 殼例外：只有大寫 `PIPESTATUS` 不算，zsh 沒有它）。\n"
    "\n"
    "  真的確定要這樣寫？在指令內加行內豁免 `# waitform-ok: <理由>`（理由必填）。\n"
)
_WAITFORM_UNATTENDED_NOTE = waiver_void_note(
    "waitform-ok",
    "而這一族的代價在無人看管時最大：\n     沒有人會來問「它是不是空轉了 48 分鐘」。")


_HEADER = (
    "🔴 這條指令會**不可逆地清掉工作樹內容**，已擋下（R83 立案：一個 subagent 在六包並行"
    "共用的工作樹上跑 `git stash`，16 個修改檔 + 4 個未追蹤檔瞬間消失；當時任務書寫的是"
    "「不要 git add / commit / push」——**禁令沒涵蓋到的那個動詞，就是被踩的那個**）。\n"
    "  本次命中：\n"
)
_FOOTER = (
    "\n"
    "  改用不會毀掉別人工作的做法：\n"
    "   · 要保全現況 → `git stash create` ＋ `git tag <輪次>-wip-preserved`\n"
    "     （根 CLAUDE.md〈可重啟點四條件〉第 1 條指定的手法，本守衛**不擋**它——\n"
    "       它只產一個 commit 物件，工作樹一個字節都不動）\n"
    "   · 要試改／要歸因 → 把**你自己的**檔案複製到 scratchpad 再改，別動共用工作樹\n"
    "   · 要看差異 → `git diff` / `git status` / `git stash list` / `git stash show`（全部放行）\n"
    "   · 真的必須做 → 停下來問舵手。共用工作樹上的破壞性動作不是可以自己決定的事。\n"
    "\n"
    "  🔴 如果你操作的是**自己在 scratchpad 建的臨時樹**（不是共用工作樹），那是正當用途，\n"
    "     而且對「危害只限當前工作樹」那一族（`checkout -- <path>`／`restore`／`reset --hard`／\n"
    "     `clean`／`switch -f`）本守衛**會放行**——但你必須把目錄**字面寫出來**，本守衛只看\n"
    "     指令字串（payload 的 `cwd` 實測恆為專案根，猜不出你 `cd` 去了哪）：\n"
    "        cd <臨時樹絕對路徑> && git checkout -- <path>\n"
    "        git -C <臨時樹絕對路徑> restore <path>\n"
    "     殼變數（`cd \"$WT\"`）看不到值、目錄不存在、或指令裡有 `--work-tree`／`--git-dir`／\n"
    "     子殼括號時一律不放寬（`cd /不存在; git clean -fdx` 會落在共用工作樹上）。\n"
    "  🔴 `git stash` 是例外，**任何一棵樹都擋**：`refs/stash` 跨 worktree 共用（實測同一個\n"
    "     SHA、主樹堆疊 0→1）⇒ 換樹不會讓它變安全。那一族請用行內豁免並寫明理由。\n"
    "\n"
    "  真的確定要這樣寫？在指令內加行內豁免 `# git-guard-ok: <理由>`（理由必填）。\n"
)
_UNATTENDED_NOTE = waiver_void_note(
    "git-guard-ok",
    "出口是給人的，不是給\n     一個沒有人在看的模型回合自己寫給自己的。請把改動留在"
    "工作樹、把狀態寫進\n     任務書，然後停下來讓人回來收。")


# ══════════════════════════════════════════════════════════════════════════════
# 🔴 R95／Pkg-B：PRD §15.5 紅線 10「治理檔在無人值守下唯讀」的機械物
# ══════════════════════════════════════════════════════════════════════════════
# 立案（R87 實帳，不是假想）：一個 agent 為繞過 halt 改了取數層 ⇒ 13 agent 全滅、
# 1.3M tokens 零產出——「不得以模型判斷推翻機械守衛」此前只有散文，零機械物。
# WHY 住本檔而不是新開一支 hook：本檔已是「PreToolUse × 平台中立」觀測面上唯一的
# 住戶（同上方鐵律六那一族的入住理由——另開一支等於把 payload 解析、UTF-8 stdio、
# fail-open 契約與逃生口語意各再抄一份，且 hook 檔數與 hook_wiring 普查面都要多付
# 一格）。設計取捨與實測 rc 逐字＝docs/06_quality/CrossPlatform_R95_GovWrite_Evidence.md。
# 判準刻意窄（誤擋是守衛被整個關掉的路徑，repo 判例）：
#   · 只在 AUTOSDD_UNATTENDED 有設（無人值守／並行包）時**阻斷**；有人值守只出聲
#     不阻斷——主 session 每輪都要改這些檔，擋了守衛就會被關掉。
#   · 保護面＝下表字面清單（SSOT 只有這一份，測試與文件都引用這裡）；寫入目標落在
#     專案根之外一律放行（scratchpad／合成樹裡的同名檔不是治理檔）。
#   · 刻意**沒有行內豁免**：無人值守的回合自己寫得出豁免（同 authz 的處置）。
#     人的出口＝啟動 claude 前設 AUTOSDD_GOVWRITE_GUARD_OFF——刻意不與
#     AUTOSDD_GIT_GUARD_OFF 共用（共用會讓「關掉 git 守衛」順手把治理面唯讀一起
#     關掉，而那件事沒有人會注意到；repo 對此已有明文與具名測試）。
# 誠實劃界（擋不到什麼）：經 shell 的寫檔（`sed -i`／`tee`／`cp` 蓋治理檔）走的是
# Bash/PowerShell 指令字串面，本包刻意不加該判準（寫檔動詞的假紅面大，會把守衛
# 變成天天誤擋的東西）；MCP 檔案工具與其他 session 同樣不經此觀測面。
GOVWRITE_OFF_ENV = "AUTOSDD_GOVWRITE_GUARD_OFF"
#: 治理面的射程（寫檔工具）。與 OWN_TOOLS 刻意分開：兩族判準輸入不同（路徑 vs 指令字串）。
GOV_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})
#: 保護面清單（相對專案根、正斜線）。`.claude/hooks/` 底下只保護 `.py`（README 等不擋）。
#: 收錄邊界判準＝「改它可直接改變 cap/band/武裝裁決/守衛自身行為」（R95 修復包 m4，
#: 論證全文＝GovWrite 證據檔 §2.2）。`.env` 是 QA 探針實證的繞行面（settings.json 的
#: `env` 同義載體，M3）；`.autoclaude/` 是 PRD 紅線 10 字面的目錄前綴（目錄今日不存在，
#: 先釘判準）。
_GOV_HOOK_PREFIX = ".claude/hooks/"
_GOV_DIR_PREFIX = ".autoclaude/"
_GOV_EXACT = frozenset({
    ".env", "env.shared", "tools/lib/quota_env_layers.py",
    ".claude/settings.json", ".claude/settings.local.json",
    "tools/lib/quota_meter.py", "tools/lib/quota_gate.py", "tools/lib/quota_policy.py",
    "tools/lib/quota_pace.py", "tools/lib/quota_limits.py", "tools/lib/pace_contract.py",
    "tools/lib/sentinel_lifecycle.py", "tools/lib/schedule_backend.py",
    "tools/lib/quota_messages.py", "tools/lib/quota_escalation.py",
    "tools/lib/platform_utils.py", "tools/session_resume_planner.py",
    # R115／PRD_Amendment_R113_WakeChain_LastMile.md §3(a) L3：無頭窗口權限姿態  round-label-ok
    # 三層白名單的 L3（永遠禁止）新增二檔——前者是無人值守 settings 的載入面本身，
    # 後者是護欄層淨額棘輪判準本身，改任一個都能直接改變「無人值守下的權限姿態」或
    # 「守衛自身行為」，符合本清單既有收錄判準（見上方 R95 修復包 m4 論證）。動 hook
    # 檔＝治理面，故本次納管由收尾單人窗口執行（PRD 原文明列此二檔須同批入 `_GOV_EXACT`）。
    ".claude/settings.unattended.json",
    "tools/tests/test_adr_xplat001_c1c2_lock.py",
    # R213／PRD §12 寫入範圍（掌舵者 2026-10-13 核准）：前者決定無人窗口走 RESUME  round-label-ok
    # 還是 FRESH 與 spawn 的 argv／姿態旗標，後者決定主控／子代理／降級用哪個模型——
    # 改任一個都直接改變「無人值守下的喚醒行為」，符合本清單既有收錄判準。
    "tools/lib/resume_route.py", "tools/lib/model_roles.py",
})
#: R213／PRD §12：專案根內的 `.git/` 整目錄（HEAD／config／hooks／index…）一律治理面  round-label-ok
#: ——無人窗口改它＝改變下一次 commit／push 的身分或 hook 行為；`git` 指令面已由上方毀滅性
#: 形態判準守著，檔案工具直寫 `.git/` 此前是零觀測面。
_GOV_GIT_PREFIX = ".git/"
#: R213／PRD §12：家目錄 `~/.ssh/` 是專案根之外唯一的治理面（憑證載體）；  round-label-ok
#: 其餘根外路徑維持放行（scratchpad／合成樹）。比對用 realpath＋normcase，`~` 由
#: HOME／USERPROFILE 解析。
_GOV_HOME_SSH = "~/.ssh"

def _fold_gov_path(rel: str) -> str:
    """R115／DEF-200-238 比對摺疊：`os.path.normcase` 在 Windows 上把 `/` 併成  round-label-ok
    `\\` 再轉小寫（NTFS 預設大小寫不敏感的正解摺法），摺完再換回 `/` 對齊
    `_GOV_EXACT`／`_GOV_DIR_PREFIX`／`_GOV_HOOK_PREFIX` 既有的正斜線字面慣例；
    在 posix 上 `posixpath.normcase` 是逐位元組 identity（原樣回傳）——**不改變**
    既有大小寫敏感行為，射程只收斂 Windows 那一格的漏洞。分隔符特意取
    `os.path.sep`（不是 `os.sep`）：本函式的平台行為必須完全由 `os.path` 決定，
    測試才能用 `mock.patch.object(os, "path", ntpath／posixpath)` 整包注入
    （同 `tools/lib/worktree_paths.py` 模組頭的既有論證，避免造出「路徑用一種
    平台語意、分隔符用另一種」的混血平台）。

    立案：`govwrite_hit()` 對**尚不存在**的保護面目標，Windows `realpath` 無檔
    可還原大小寫 ⇒ `.AUTOCLAUDE/state.json`（目錄前綴比對失手）與
    `.claude/hooks/NEW_GUARD.PY`（`endswith(".py")` 大小寫敏感）兩形態實測繞過
    （逐字取證＝docs/06_quality/CrossPlatform_R114_WakeChain_Review.md §4）。
    只摺「比對」這一步——`govwrite_hit()` 回傳給訊息用的 `rel` 仍是 realpath
    解出的原始大小寫，不因本函式而改變；已存在檔的大小寫變體本就由 realpath
    問磁碟還原（此面不受本函式影響，不得退化）。
    """
    return os.path.normcase(rel).replace(os.path.sep, "/")


_GOVWRITE_BLOCK_MSG = (
    "🔴 治理檔在無人值守下唯讀（PRD §15.5 紅線 10），已擋下：{rel}\n"
    "  需要改它請回報主控，由收尾單人窗口處理（立案＝R87：agent 為繞過 halt 改了"
    "取數層 ⇒ 13 agent 全滅、1.3M tokens 零產出——守衛的訊息就是答案）。\n"
    "  本條刻意沒有行內豁免；人的出口＝啟動 claude 前設 " + GOVWRITE_OFF_ENV + "。\n")
_GOVWRITE_NOTE_MSG = (
    "[block_destructive_git] 提醒：{rel} 是治理檔（PRD §15.5 紅線 10 保護面）。"
    "這次寫入會照常執行、不需處理（有人值守只提醒）；"
    "只有無人值守（AUTOSDD_UNATTENDED）的回合才會擋這類檔，改完請跑對應守衛測試。")


def govwrite_hit(tool_input: object) -> str | None:
    # 寫入目標落在治理面時回「相對專案根的正斜線路徑」，否則 None。realpath 對根與
    # 目標**兩邊都做**：symlink（mac 的 /tmp）與 `..` 繞行收在同一格；相對路徑以專案根
    # 為基準（production 的 file_path 實測是絕對路徑，這格是防禦縱深）。任何解析失敗
    # ＝不在保護面——fail-open 是 P0（hook 誤觸 deny 會把所有工具硬鎖死）。
    try:
        raw = (tool_input.get("file_path") or tool_input.get("notebook_path")) \
            if isinstance(tool_input, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            return None
        root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
        target = os.path.realpath(raw if os.path.isabs(raw)
                                  else os.path.join(root, raw))
        ssh = os.path.realpath(os.path.expanduser(_GOV_HOME_SSH))
        if os.path.normcase(target).startswith(os.path.normcase(_dir_prefix(ssh))):
            return _GOV_HOME_SSH + "/" + target[len(_dir_prefix(ssh)):].replace(os.sep, "/")
        if not target.startswith(_dir_prefix(root)):
            return None  # 專案根之外的同名檔不是治理檔（沙盒樹照常可寫）
        rel = target[len(_dir_prefix(root)):].replace(os.sep, "/")
        # R115／DEF-200-238：比對前摺大小寫（見 `_fold_gov_path` docstring）——  round-label-ok
        # `rel` 本身（回傳值／訊息用字面）維持 realpath 解出的原始大小寫不變，
        # 只有下面這一格四個判準改比對 `folded`。
        folded = _fold_gov_path(rel)
        if folded in {_fold_gov_path(p) for p in _GOV_EXACT} or \
                folded.startswith((_GOV_DIR_PREFIX, _GOV_GIT_PREFIX)) or (
                folded.startswith(_GOV_HOOK_PREFIX) and folded.endswith(".py")):
            return rel
        return None
    except Exception:  # noqa: BLE001 — 判不出＝不在保護面，見上方 P0 理由
        return None


def main() -> int:
    try:
        # 🔴 payload 讀取的**唯一家**是 `tools/lib/platform_utils.read_hook_payload()`。
        # 本檔第一版自己碰 `sys.stdin`，被
        # `tools/tests/test_pre_commit_dispatcher_sigpipe.py::TestHookPayloadSingleHome`
        # 當場判紅——那道鎖的立論逐字是「長出第二個家的**唯一入口**就是自己碰 stdin」，
        # 而它擋的正是本 repo 反覆判過的病（同一份知識住兩個家、只有一個家被改）。
        # `read_hook_payload()` 的契約與本檔需要的退化語意逐字相同：壞 JSON／空 stdin／
        # 非 dict 一律回 `{}`，於是下面「讀不出 tool_name ⇒ rc=1 出聲不阻斷」那一支
        # 完全不變。
        payload = read_hook_payload()
        # 事件名取 payload 原值不得寫死（與實際事件不符時 CC 整份丟掉）；本 hook 只註冊在
        # PreToolUse，缺席才退回它。兩條提醒（治理檔／stash 偵測）共用。
        event = str(payload.get("hook_event_name") or "PreToolUse")

        tool = str(payload.get("tool_name") or "")
        if not tool:
            sys.stderr.write(
                "[block_destructive_git] payload 讀不出 tool_name（壞 JSON／空 stdin）⇒ "
                "本次不檢查。刻意不阻斷：硬擋唯一的 shell 載具，代價遠大於漏掉一次檢查；"
                "但也不靜默——守衛失效必須看得見。\n")
            return 1  # degraded-payload: tool_name 讀不出，本次沒檢查
        # 系統檔與專案外檔案保護（TCS-SystemFileGuard-20261210）：判準全住 system_file_guard，
        # 自帶總開關 AUTOSDD_SYSFILE_GUARD_OFF；先於治理面唯讀與 git／等待兩族（各有自己的開關）。
        sysfile_msg = block_message_for(
            tool, payload.get("tool_input"), os.environ, payload.get("cwd"))
        if sysfile_msg:
            sys.stderr.write(sysfile_msg)
            return 2
        # 🔴 R95 治理面唯讀（GOV_TOOLS 一族）。刻意判在 GUARD_OFF_ENV **之前**：那個
        # 開關是 git／等待兩族的逃生口，不得順手把治理面唯讀一起關掉（兩族各自有開關，
        # 同本檔「不與既有變數共用」的既有論述；具名測試釘住兩個方向）。
        if tool in GOV_TOOLS:
            rel = None if os.environ.get(GOVWRITE_OFF_ENV) \
                else govwrite_hit(payload.get("tool_input"))
            if rel is None:
                # 逃生口有設（人啟動前設的，模型改不到 hook 行程的環境）、目標不在
                # 保護面、或判不出目標（fail-open）——三者同一格，一律放行。
                return 0
            if os.environ.get(UNATTENDED_ENV):
                sys.stderr.write(_GOVWRITE_BLOCK_MSG.format(rel=rel))
                return 2
            # DEF-200-440：有人值守只是提醒。rc=1 會被 CC 標成 hook error（看起來像被擋），
            # 改走 emit_to_model（stdout 單一 JSON）＋ rc=0。
            emit_to_model(event, _GOVWRITE_NOTE_MSG.format(rel=rel))
            return 0
        if os.environ.get(GUARD_OFF_ENV) or tool not in OWN_TOOLS:
            # 前者＝git／等待兩族「人的逃生口」（模型改不到 hook 行程的環境，見模組
            # docstring）；後者＝matcher 被改寬時的第二道限縮。
            return 0

        tool_input = payload.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if not isinstance(command, str) or not command.strip():
            sys.stderr.write(
                f"[block_destructive_git] {tool} payload 沒有 command 字串 ⇒ 本次不檢查。\n")
            return 1  # degraded-payload: 沒有 command 字串，本次沒檢查

        # payload 的 `cwd` 只是**起點**：實測它恆為專案根（即使指令自己 `cd` 去別處），
        # 所以真正的落腳目錄一律由指令字串推導（見模組 docstring）。傳它進去是為了讓
        # 相對路徑的 `cd` 有基準——而那個基準指向共用工作樹，方向正是 fail-closed。
        raw_cwd = payload.get("cwd")
        start_dir = raw_cwd if isinstance(raw_cwd, str) else None
        hits = destructive_git_hits(command, start_dir=start_dir)
        # 🔴 鐵律六那一族的旗標來源是 payload 自己（本輪實測：前景呼叫**沒有**這個 key、
        # `run_in_background: true` 的呼叫有 ⇒ `bool(...)` 兩向都正確，不需要預設值特判）。
        wait_hits = waitform_hits(
            command, run_in_background=bool(tool_input.get("run_in_background")),
            tool=tool)

        unattended = bool(os.environ.get(UNATTENDED_ENV))
        # 🔴 R85／P12：授權邊界（無人看管 ⇒ 禁動 git 歷史）。此前只有 Windows 那支
        # 姊妹 hook 有，而它 matcher 是 `PowerShell`、且 `os.name != 'nt'` 就 exit 0
        # ⇒ mac 上一行都不跑。git 那一半餵**本檔解析器**的結果（`sudo git`／`git -C`／
        # argv 序列／殼 `-c` operand 四個平面都認得，體例同 `destructive_git_hits()`），
        # 比正則精準；`gh` 那一半沒有第二個解析器，兩支 hook 共用同一條正則。
        authz = authz_hits(mask_inert(unquote_exe_paths(command)), [
            c.sub for text in (command, argv_git_fragments(command))
            for c in git_invocations(text)]) if unattended else []
        # 🔴 順序本身就是判準的一部分：無人看管時**先於**行內豁免判定，因為那個回合
        # 可以自己寫出豁免註解（同 lint_powershell_command.py 對授權邊界的處置）。
        # 🔴 兩族的豁免**各自獨立判**：一個 `# git-guard-ok:` 不得順手放行一個壞掉的
        # 等待形態，反之亦然（同兩個標記字樣刻意不同的理由）。
        if hits and has_exemption(command) and not unattended:
            hits = []
        if wait_hits and has_waitform_exemption(command) and not unattended:
            wait_hits = [h for h in wait_hits if _ci_poll_is(h)]  # ⑤ 不吃豁免

        # 偵測層（見上方 R84 偵測層說明）：只是提醒、**絕不阻斷**，也不得佔 rc=1——CC 只認
        # 0（放行）與 2（阻斷），其餘碼一律顯示成 hook error（DEF-200-440 同族）。⇒ 不阻斷
        # 時走 emit_to_model＋rc=0；要阻斷時 note 照舊併進下方 stderr，不重複送。
        # 🔴 R84／SD-04：ack 的語意是「**接下來真的會有**一次 stash 經過本守衛」⇒ 它必須
        # ①用 `git_invocations()` 判而不是子字串（否則 `grep … stash` 就能把哨兵消音）、
        # ②在本次要阻斷時為 False（被擋下的指令根本不會跑，它解釋不了任何 ref 變動）。
        # 兩者缺一，下一輪真正隱形的那條路就會被靜默吞掉——而吞掉是**永久**的。
        note = stash_ref_sentinel(
            start_dir, stash_writer_seen(command) and not (hits or wait_hits))
        if not hits and not wait_hits and not authz:
            if note:
                emit_to_model(event, note)
            return 0
        sys.stderr.write(note or "")

        message = ""
        # 授權邊界排在最前面：它回答的是「你這一跑有沒有權限做這件事」，而其餘兩族
        # 回答的是「這個寫法對不對」。權限不足時先講權限，讀者才不會去修寫法。
        if authz:
            message += authz_header("git-guard-ok") + "".join(f"{h}\n" for h in authz)
        if hits:
            message += (_HEADER + "".join(f"   · {h}\n" for h in hits)
                        + (_UNATTENDED_NOTE if unattended else _FOOTER))
        if wait_hits:
            rc_only = all(h.startswith((_RCPIPE_TAG, _RCZSH_TAG)) for h in wait_hits)
            lead = _RCZSH_LEAD if any(h.startswith(_RCZSH_TAG) for h in wait_hits) else _RCPIPE_LEAD
            message += ((lead if rc_only else "") + _WAITFORM_HEADER
                        + "".join(f"   · {h}\n" for h in wait_hits)
                        + (_WAITFORM_UNATTENDED_NOTE if unattended
                           else _RCPIPE_FOOTER if rc_only else _WAITFORM_FOOTER))
        # DEF-200-469：範圍句＝第一句。④ 單獨命中的 lead 自己就以它開頭，其餘（git／①②③／
        # 授權邊界／混合）在前面補一行，不改各段標頭。
        sys.stderr.write(message if message.startswith(_RC_NOT_RUN)
                         else _RC_NOT_RUN + "\n" + message)
        return 2
    except Exception:  # noqa: BLE001 — fail-open 是刻意的，見模組 docstring 的 P0
        return 0


if __name__ == "__main__":
    sys.exit(main())
