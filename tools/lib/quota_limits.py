"""額度**撞線訊息**的判讀（純函式 ＋ 只讀逐字稿）——與 context 水位是兩件事。

WHY 這一段從 `.claude/hooks/context_budget_guard.py` 搬出來（R81 收斂的減法那一半）
------------------------------------------------------------------------------
該 hook 落地當回合 raw 1,634 行、`check_loc_budget.py` 的棘輪門檻同為 1,634（餘裕 0），
而 R81 那一輪 +421 行全部灌進同一支——**壓力只作用在已經被量的那一層**。本輪要往裡面
加 B1~B4 的修復，唯一誠實的出口是先做減法（棘輪自己寫的解鎖程序逐字：「先刪死碼／抽共用
模組（先例：`tools/lib/ci_liveness.py`）」）。

搬的是一個**完整的主題**而不是隨手切一刀：本檔全部的輸入都是「一則 harness 合成訊息」
或「一支逐字稿」，全部的輸出都是判讀結果；它一行都不碰 context 水位、不碰 window 分母、
不碰阻斷決策。留在 hook 那一側的是「量 context 水位 ＋ 決定要不要擋」，兩者的失效模式
本來就不同（見 hook docstring 那句「取數與判讀的失效模式不同，必須分開」）。

消費者有兩個，這也是它不該只住在 hook 裡的理由：
  · `.claude/hooks/context_budget_guard.py`（`quota_floor_reading()` 的 L3 地板）
  · `tools/session_resume_planner.py`（哨兵巡邏、續航判定；它以 `guard.<name>` 取用，
    所以 hook 那一側把本檔的符號 import 回自己的命名空間，呼叫端一個字都不必改）

🔴 **這一支的 import 刻意不包 try/except**（與同目錄的 `quota_meter`／`quota_ledger` 不同）。
那兩支是**能力提供者**：不可達時額度軸退化成「量不到」，那是設計好的降級路徑。本檔是
**判讀原語**，hook 自己的程式路徑會無條件呼叫它 ⇒ 給它一組 fallback stub 等於讓
`SYNTHETIC_MODEL`／`LIMIT_*` 這些字面有第二個家（本 repo 的頭號病），而且 stub 會用
**錯的答案**靜默通過。硬 import 失敗時 hook 以 traceback ＋ 非 0/2 的 rc 收場——那在
Claude Code 是「出聲但不阻斷」，是**看得見**的失效，比靜默答錯好。
"""
from __future__ import annotations

import json
import re
import time
import zoneinfo
from datetime import datetime, timedelta
from pathlib import Path

#: 逐字稿裡不代表真實模型的佔位值（本機實測會出現，混進交叉否決會誤殺）。
SYNTHETIC_MODEL = "<synthetic>"

# ─────────────────────────── 額度事件（**與 context 水位是兩件事**，見下方 WHY）
# 🔴 這一段刻意**不接**任何阻斷行為，也不共用上面那條 75/90 的線。
# context 水位＝單次請求的輸入長度（分母是 window）；額度＝計費週期內的用量上限
# （分母是方案，harness 不告訴你）。兩者混為一談是本題最常見的錯誤，而它今天就會出錯：
# 額度耗盡當下本 session 的水位只有 ~20%，`block_verdict` 的四道放行條件會全數放行。
# 本段只提供**純函式的判讀**，由 `tools/session_resume_planner.py` 這個 CLI 消費者去決策。
# 住在這裡而不是住在 planner，是因為「怎麼掃逐字稿」的實作已經在本檔（`scan_transcript`），
# 而 planner 已經 import 本檔；反過來寫會讓逐字稿掃描這份知識有兩個家。

#: 可等待——session 額度，錯誤訊息自帶 reset 時刻。
LIMIT_SESSION = "quota_session"
#: 🔴 **不可等待**——月度支出上限，等到天荒地老都不會自己回來，只有人去提額才行。
#: 全庫實測：`session limit` 151 筆／`monthly spend limit` 71 筆（＝32%）。兩者的字面
#: 前綴都是 `You've hit your `，只認前綴的分類器會把那 71 筆判成可等待，然後排一支
#: 永遠不會成功的工作、每次觸發燒一次探測額度、而真正該做的事（叫人提額）一直沒發生。
LIMIT_SPEND = "quota_spend"
#: 伺服器暫時性錯誤，秒級退避即可，不進續航流程。
LIMIT_TRANSIENT = "transient"
#: 認不出來。**一律當不可等待處理**（fail-closed）：寧可叫人，也不要排一支永遠不成的工作。
LIMIT_UNKNOWN = "unknown"
#: 🔴 **正向答案**：掃過 `_LIMIT_MARKS` 全部條目、連 `_LIMIT_HINT_RE` 的泛型撞線字樣都
#: 沒中 ⇒ 這則輸出裡真的**沒有**撞線訊號。與 `LIMIT_UNKNOWN` 刻意是**兩個不同的值**。
#:
#: 立案（R100 止血 B）：`tools/session_resume_planner.py::probe_quota()` 此前逐字寫
#: `is_open = rc == 0 and kind == LIMIT_UNKNOWN` ⇒ 讓**同一個常數同時承載兩個相反的
#: 語意**：本檔的契約是「認不出來 ⇒ fail-closed，不得排程等待」，而那一行把它當成
#: 「沒有撞線字樣 ⇒ 額度已開」。而本檔自己就記載限流訊息的字面是**會漂移的量測面**
#: （`_LIMIT_MARKS` 三族字樣全部是實測來的）⇒ 措辭一改（分類器認不出）＋ rc 恰為 0，
#: 就會判成「額度已恢復」而喚醒撞牆——那是這條無人看管路徑上最貴的誤判。
LIMIT_NONE = "none"

#: 泛型撞線字樣。命中它但沒命中任何具名 mark ⇒ 判 `LIMIT_UNKNOWN`（fail-closed），
#: **不是** `LIMIT_NONE`。這一層是上面那段立案的機械解藥：措辭漂移時具名 mark 會失手，
#: 而漂移後的訊息幾乎不可能連「limit」這種字都不剩 ⇒ 漂移的淨效果從「假裝額度已開」
#: 變成「多等一輪」。母體是實測的：全庫 151 筆 `session limit` 與 71 筆 `monthly spend
#: limit` 的**共同**前綴逐字是 `You've hit your `。
#: 方向刻意保守：正常的探針輸出（`claude -p ok`）誤含這些字時只會多等一輪，而反向的
#: 誤判會白燒一次主 session 的續跑成本（見 `probe_quota()` 的 fail-closed WHY）。
#:
#: 🔴 DEF-200-266（2026-09-05 18:12 事故）訂正本段的**射程**：上一版是五個裸子字串
#: （`"limit"`／`"429"`…）掃整段 stdout+stderr，而 `claude -p --output-format json` 的
#: result 信封是一份帶 `duration_ms`／`total_cost_usd`／uuid 的 JSON ⇒ 一次**真的成功**的
#: 呼叫（真 model、真 usage、額度已開）被 `3429` 這種數值裡的 `429` 判成 `unknown` ⇒
#: open=False（假陰性）⇒ 掛回巡邏、零續跑 2h43m。「多等一輪」在這裡不是多等一輪——
#: 巡邏路上沒有人會再探第二次。修法兩層：
#:   ① 字樣層只在**非成功信封**上跑（見 `classify_probe_output`：成功信封是結構性正向
#:      憑證，字樣掃描對它沒有發言權）；
#:   ② 字樣本身改字邊界：`\blimits?\b`（`unlimited` 不算）、`\b429\b` 且鄰接
#:      `error|status|http|rate` 任一（`3429`／uuid 裡的 429 不算）。
#: 具名 mark（`_LIMIT_MARKS`）仍是裸子字串：它們都是多字詞組，不會被數值誤中。
_LIMIT_HINT_RE = re.compile(
    r"you've hit your|\blimits?\b|\bquota\b|\btoo many requests\b"
    r"|\b(?:error|status|http|rate)\b\W{0,3}429\b|\b429\b\W{0,3}(?:error|status|http|rate)\b",
    re.IGNORECASE)

#: 判讀順序即優先序。spend 必須排在 session 前面——見 `LIMIT_SPEND` 的 WHY。
_LIMIT_MARKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (LIMIT_SPEND, ("monthly spend limit",)),
    # 2026-12 真逐字稿的兩個字面：「hit your 5-hour limit」「hit your weekly limit」
    (LIMIT_SESSION, ("session limit", "usage limit", "rate limit", "hour limit", "weekly limit")),
    (LIMIT_TRANSIENT, ("overloaded", "internal server error", "stalled mid-stream",
                       "connection closed", "api error")),
)

#: `resets 9am` ／ `resets 12:20pm` 兩種格式都要吃。全庫實測到 7 個相異 reset 值
#: （`3:50am` `4am` `9am` `11pm` `12:20pm` `12:30pm` `6pm`），**沒有一個落在 5 小時的
#: 固定格點上** ⇒ reset 時刻是滾動視窗、錨在該區塊第一次用量，只能**觀測**不能算。
#: 這就是「假設 reset 固定在 5 小時後」是缺陷的證據（該預設已整支刪除）。
_RESET_RE = re.compile(
    r"(?:resets|continuing automatically at)\s+"
    r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2}),?\s+(?:at\s+)?)?"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", re.IGNORECASE)  # DEF-200-562：另認 harness 切斷通知
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

#: 訊息自報的 IANA 時區，例：`… resets 9am (Asia/Taipei)`。全庫語料實測**每一筆**
#: session limit 訊息都帶這個括號，所以「9am 是哪個時區的 9am」是**資料自己回答的**，
#: 不需要去問機器。
_ZONE_RE = re.compile(r"\(([A-Za-z]+(?:/[A-Za-z0-9_+-]+)+)\)")


def declared_zone(text: object):
    """訊息自報的時區物件；`None`＝沒寫、或這台機器沒有 tz 資料庫可以解析它。

    🔴 **R80 立案（act 在 Linux 容器抓到、Windows 本機結構上看不見的兩個紅）**：
    `sentinel_decide` 的兩支分支判定實測在 UTC 容器與 UTC+8 本機**翻面**
    （`arm_reset` vs `probe`）。根因是 `resets 9am` 這個牆上時刻**沒有被綁在任何時區
    上**：舊實作拿機器的本地時區去解它，於是同一份語料在不同機器上是不同的絕對時刻。
    訊息括號裡就寫著答案，只是沒有人去讀。

    🔴 誠實劃界（本函式會回 `None` 的第二種情況，不粉飾）：`zoneinfo` 需要 tz 資料庫。
    Linux／macOS 由系統提供；**Windows 沒有**，且本 repo 不得為此新增相依
    （`tzdata` 是 PyPI 套件）。本機實測 `ZoneInfo("Asia/Taipei")` →
    `ZoneInfoNotFoundError` ⇒ 這條路在 Windows 上回 `None`，呼叫端退回「`now` 的時區」。
    那個退路在實務上是對的（訊息本來就是 harness 在**同一台機器**上以本地時區算繪的），
    但它不是機器無關的——所以退路成立與否會被 `parse_reset_at` 的呼叫端看見，
    而不是藏起來。
    """
    match = _ZONE_RE.search(str(text or ""))
    if match is None:
        return None
    try:
        return zoneinfo.ZoneInfo(match.group(1))
    except Exception:  # noqa: BLE001 — 無 tz 資料庫／未知地名一律退回呼叫端的框架
        return None


def reset_literal(text: object) -> str | None:
    """訊息裡 `resets <hh[:mm]><am|pm>` 那一段的**字面**（小寫）；`None`＝沒有。

    🔴 立案（R85／C5，`_RESET_RE` 的第二個消費者踩到的那個洞）：
    `tools/probe/reset_window_distribution.py` 要數「相異 reset 字面有幾個」，本來直接
    伸手拿 `guard._RESET_RE`——而 R81 把判讀原語搬進本檔時，hook 那一側是**具名 import
    清單**，私有符號結構上進不了那份清單 ⇒ 該 probe 從此 `AttributeError` rc=1，
    而根 CLAUDE.md 有兩處要求「reset 分佈的數字一律現查」正是靠它。
    ⇒ 跨模組要用的東西就得有公開出口；把私有正則當公開 API 借用，壞掉時是靜默的
    （沒有人在跑它，直到有人照著文件跑一次）。
    """
    match = _RESET_RE.search(str(text or ""))
    return match.group(0).lower() if match else None


def classify_limit(text: object) -> str:
    """把一則錯誤訊息分成五類之一（見下方 R100 那段）。純函式，零 I/O。

    `LIMIT_UNKNOWN` 是 fail-closed 的那一側：認不出來時呼叫端**不得**排程等待。
    這與本檔其他地方「量不到就閉嘴」同一個方向——不確定時不要做有後果的事。

    🔴 R100：**「沒有撞線」與「有撞線但認不出來」現在是兩個回傳值**（見 `LIMIT_NONE`
    的立案）。分成五類之一而不是四類：本函式此前把兩者折成 `LIMIT_UNKNOWN`，於是任何
    想表達「額度是開的」的呼叫端只能拿 fail-closed 那個值去做**正向**判斷。
    """
    low = str(text or "").lower()
    for kind, marks in _LIMIT_MARKS:
        if any(mark in low for mark in marks):
            return kind
    return LIMIT_UNKNOWN if _LIMIT_HINT_RE.search(low) else LIMIT_NONE


def result_envelope(stdout: object) -> dict | None:
    """`claude -p --output-format json` 的 **result 信封**（`type == "result"`）；不是那個
    形狀（非 JSON、非 dict、type 不對）一律 `None`。純函式，零 I/O。"""
    try:
        data = json.loads(str(stdout or ""))
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("type") == "result" else None


def classify_probe_output(rc: int, stdout: str, stderr: str) -> dict:
    """付費探針（`claude -p ok --output-format json`）的判讀：回 `{open, kind, rc, text, source}`。

    🔴 DEF-200-266：判準從**字樣**移到**證據等級**，三層由強到弱、任一層給出正向結論即停
    （規格洞的實作面：`LIMIT_NONE` 此前的定義是「掃不到字樣」＝負向定義，從未定義「正向
    憑證是什麼」）。
      L1 成功信封（`type=="result" ∧ is_error is False`）⇒ open。那一次呼叫真的花到 token，
         是「額度開著」最強的物理證據，**結構上不可能假陽性**；字樣層對它沒有發言權
         （rc 在這一格不參與：信封是伺服器回的，rc 是 CLI 收尾時的事）。
      L1' 錯誤信封（`is_error` 非 False）⇒ 只對 `result` 文字＋stderr 跑字樣層；認得出來
         就照類別（session 可等／spend 不可等／transient 退避），認不出來 ⇒ `unknown`
         （錯誤信封本身就否定了 open，字樣層在這裡只決定「哪一種不開」）。
      L2 非 JSON 輸出才走整段字樣層（stderr、崩潰訊息、`--output-format` 被改）：沿用
         fail-closed——`open = rc == 0 ∧ kind == LIMIT_NONE`。
    `text` 保留給呼叫端**落痕跡**（`probed` 事件必記；§5-1 那次「哪個子字串命中」量不到
    正是因為它此前算好卻沒寫）；`source` 說得出正向／負向結論來自哪一層，供事後稽核
    「L0（端點）有沒有被用到、L1 有沒有生效」。
    """
    text = ((stdout or "") + "\n" + (stderr or "")).strip()[:2000]
    envelope = result_envelope(stdout)
    if envelope is not None and envelope.get("is_error") is False:
        return {"open": True, "kind": LIMIT_NONE, "rc": rc, "text": text,
                "source": "claude-p/envelope"}
    if envelope is not None:
        kind = classify_limit(str(envelope.get("result") or "") + "\n" + (stderr or ""))
        return {"open": False, "kind": kind if kind != LIMIT_NONE else LIMIT_UNKNOWN,
                "rc": rc, "text": text, "source": "claude-p/error-envelope"}
    kind = classify_limit(text)
    return {"open": rc == 0 and kind == LIMIT_NONE, "kind": kind, "rc": rc, "text": text,
            "source": "claude-p/text"}


def parse_reset_at(text: object, now: datetime) -> datetime | None:
    """從 `resets [<Mon> <d>,] <hh[:mm]><am|pm>` 解出**下一個尚未發生的**該時刻；`None`＝解不出來。
    帶日期（週額度：`resets Dec 22, 7pm`）就用那一天；那一天已過逾一日才算明年。

    🔴 「下一個尚未發生」不是文青措辭，是唯一正確的規則：那個字串**不帶日期也不帶年**。
    天真地解成「今天的 9am」在下午跑會得到一個**已經過去**的時刻 ⇒ 觸發時刻算成負值 ⇒
    立刻探測、立刻再撞、把剛回來的額度再吃光。實測值裡已經有 `11pm` 與 `3:50am`，
    跨午夜這條路徑真的會走到。

    `None` 時呼叫端**不准**退回「假設 5 小時」——那是猜的，猜出來的時刻拿去排程會得到
    一個「憑證存在、但憑證不回答那個問題」的假綠（排程成立了，只是醒在錯的時間）。

    🔴 **R80：回傳值一律帶 offset（aware），且時區框架有明確的優先序**——
    ① 訊息自報的時區（`declared_zone`，機器無關）；② `now` 自己的時區；
    ③ `now` 是 naive 時先補上機器本地時區。
    ③ 那一格是「讓時刻一律帶 offset」的最後一道：naive 的牆上時刻被 `isoformat()`
    持久化之後就再也分不出它是哪個框架的，讀回來相減會在 DST 跳點上整整差 3600 秒。
    """
    match = _RESET_RE.search(str(text or ""))
    if match is None:
        return None
    month, day = match.group(1), match.group(2)
    hour, minute, meridiem = int(match.group(3)), int(match.group(4) or 0), match.group(5)
    if not (1 <= hour <= 12) or not (0 <= minute <= 59):
        return None
    hour = hour % 12 + (12 if meridiem.lower() == "pm" else 0)
    if now.tzinfo is None:
        now = now.astimezone()
    now = now.astimezone(declared_zone(text) or now.tzinfo)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if month:
        try:
            target = target.replace(month=_MONTHS.index(month.lower()) + 1, day=int(day))
            return (target if target > now - timedelta(days=1)
                    else target.replace(year=target.year + 1))
        except ValueError:  # 日期不存在（例：Feb 30）⇒ 解不出來，不猜
            return None
    return target if target > now else target + timedelta(days=1)


# ───────────────── 撞線判讀：結構欄位優先、字面其次（REQ-CTL-67/68）
# harness 2.1.330／352 的撞線記錄帶 `apiError: usage_limit_reached`、`quotaLimits.status:
# rejected`、`quotaLimits.resetsAt`（epoch）。字面已改過兩次（5-hour／weekly），只認字面的
# 結果是重置後無聲停擺 ⇒ 結構說是額度牆就是牆，字面只用來分出「不可等待」的月費上限。
def is_quota_wall_record(record: object) -> bool:
    """結構上是「額度被拒」的錯誤記錄（暫時性 overloaded／一般 429 不帶這兩個欄位）。"""
    if not isinstance(record, dict) or record.get("isApiErrorMessage") is not True:
        return False
    limits = record.get("quotaLimits")
    return (record.get("apiError") == "usage_limit_reached"
            or (isinstance(limits, dict) and limits.get("status") == "rejected"))


def _record_resets_at(record: dict) -> str | None:
    limits = record.get("quotaLimits")
    value = limits.get("resetsAt") if isinstance(limits, dict) else None
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value).astimezone().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _limit_event(record: dict, stamp: str, text: str) -> dict:
    """撞線事件：`kind`＝月費字面 ＞ 結構額度牆 ＞ 字面分類；`wording_known`＝只靠字面
    能不能認出這筆（False＝措辭漂移，呼叫端落痕跡）。"""
    by_text = classify_limit(text)
    wall = is_quota_wall_record(record)
    kind = LIMIT_SESSION if wall and by_text != LIMIT_SPEND else by_text
    known = by_text == LIMIT_SPEND or (by_text == LIMIT_SESSION
                                       and reset_literal(text) is not None)
    return {"text": text, "timestamp": stamp, "kind": kind, "wording_known": known,
            "resets_at": _record_resets_at(record) if wall else None}


def wording_recognized(text: object) -> bool:
    """只靠字面能不能認出這則撞線（漂移盤點用；與 `_limit_event` 同一判準）。"""
    return bool(_limit_event({}, "", str(text or ""))["wording_known"])


def event_reset_at(event: dict, anchor: datetime) -> datetime | None:
    """事件的重置時刻：結構欄位／後備來源（`resets_at`）優先，其次字面；`None`＝量不到。"""
    try:
        return datetime.fromisoformat(str(event.get("resets_at") or "")).astimezone(anchor.tzinfo)
    except ValueError:
        return parse_reset_at(event.get("text"), anchor)


def fallback_reset_at(reading: object, after: datetime) -> datetime | None:
    """用量端點自報的 `resets_at`（`quota_meter` 讀數的 `axes[]`）：已滿的軸取最晚那個
    （全部重置了才算回來），都沒滿取讀數最高者；早於撞線時刻的過期值不算。絕不推算。"""
    axes = reading.get("axes") if isinstance(reading, dict) else None
    found = []
    for axis in axes if isinstance(axes, list) else []:
        try:
            when = datetime.fromisoformat(str(axis["resets_at"]).replace("Z", "+00:00"))
            pct = float(axis["pct"])
            if when > after:
                found.append((pct >= 100.0, when if pct >= 100.0 else pct, when))
        except (KeyError, TypeError, ValueError):
            continue
    full = [row[2] for row in found if row[0]]
    if full:
        return max(full)
    return max(found, key=lambda row: row[1])[2] if found else None


def latest_limit_event(path: Path) -> dict | None:
    """逐字稿裡**最後一筆**額度／錯誤事件；`None`＝這支逐字稿沒有。

    指紋是 `type=assistant` ＋ `message.model == "<synthetic>"`（全庫 135 筆皆然）。
    刻意只認這個形狀而不是「訊息裡有 limit 字樣」：同一句話會被 `queue-operation`／
    `user`／`attachment` 等記錄各複述一次（實測同一次撞線在 4 種記錄型別各留一份），
    只有 assistant 合成記錄那一筆是 harness 自己寫的權威版本，其餘是回音。
    """
    found: dict | None = None
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if SYNTHETIC_MODEL not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                message = record.get("message")
                if not isinstance(message, dict) or message.get("model") != SYNTHETIC_MODEL:
                    continue
                content = message.get("content")
                text = ""
                if isinstance(content, list):
                    text = " ".join(str(part.get("text") or "") for part in content
                                    if isinstance(part, dict))
                elif isinstance(content, str):
                    text = content
                found = _limit_event(record, str(record.get("timestamp") or ""), text.strip())
    except OSError:
        return None
    return found


# ───────────────── R80 P0：哨兵整晚失明的真正成因，與「已處理」的可證判準
# 事故（掌舵者實證）：2026-08-08 02:00~06:50 真的撞線、兩個修復 agent 與 9 個 verify
# agent 全部死在 `You've hit your session limit · resets 6:50am`，而哨兵那三次巡邏
# （08:37／08:52／09:07）**每一次都判「無未處理撞線」**。
#
# 🔴 三個候選歸因，只有第三個經得起實查（前兩個是推測，當回合逐一證偽）：
#  ① 「主逐字稿裡沒有那個字串」——**證偽**。Grep 實證主逐字稿含 `resets 6:50am`，
#     而且其中 3 筆正是 `type=assistant` ＋ `model=<synthetic>` 的權威形狀。
#  ② 「偵測面沒有涵蓋 subagent」——**成立但不是主因**。同 session 下 263 支 subagent
#     逐字稿中有 109 支抓得到限額事件；擴面是對的，但擴了也救不了本次。
#  ③ **真正的主因：`handled_through` 的立案理由是一句假話。** `_arm_sentinel` 把武裝
#     當下的最後一筆事件記為「已處理」，理由逐字是「我們此刻跑得動這支指令，就證明
#     額度是通的」。**那個推論不成立**——武裝是一個**純本機 subprocess，零 API 呼叫**，
#     額度早就見底時它照樣跑得動、照樣把撞線標成已處理。實證：狀態塊
#     `handled_through = 2026-08-07T18:38:56.348Z`，而那次撞線的事件是
#     `18:36:53.465Z`／`18:36:58.074Z` ⇒ **撞線發生兩分鐘後就被標記成「已解決」**，
#     此後每一次巡邏都合法地判 patrol。機制全程「正常運作」，只是守著一個假前提。
#
# 🔴 正解：把「已處理」從**推論**換成**可證的證據**——額度是帳號層級的資源，所以
# 「額度在某時刻之後是通的」的唯一硬證據，就是那之後**真的有一則成功的 API 回應**
# （`type=assistant` ＋ 真 model ＋ 有 `message.usage`）。這件事寫在逐字稿裡，讀檔
# 即可、**成本為零**，與哨兵「巡邏不花 token」的前提相容。
#
# 誤判率是**量出來的，不是挑的**（掃描面擴大必然放大假陽性，故先量再定判準）：
#   判準 B（擴面、只看每支檔最後一筆、無復原證據）  → 假陽性 14.8%（224/1513 支檔）
#   判準 C（擴面＋**同檔**復原證據）                 → 假陽性 **81.3%**（209/257）
#     ⇒ **被自己的量測否決**，而且成因是結構性的：被額度打死的 subagent 在它自己的
#       檔裡永遠不會再有下一則成功回應（它死了）⇒ 同檔證據對 subagent 恆為 False。
#   判準 D（擴面＋**全域**復原證據）                 → 假陽性 **0.0%**（0/257）✅
# 鑑別力反證（同一支量測腳本，把觀測時點倒推到停機進行中的 18:40:00Z）：判準 D 當時
# 會抓到 **4 筆** `quota_session`／`resets 6:50am` ⇒ 它不是靠「全部判已處理」拿到 0%。
def session_transcripts(transcript: Path, max_age_seconds: float = 86400.0,
                        now: float | None = None) -> list[Path]:
    """本 session 的主逐字稿 ＋ 它底下的 subagent 逐字稿（近期修改過的）。

    佈局是**觀察到的**（非官方契約，故 fail-soft）：`<sid>.jsonl` 旁有一個同名目錄
    `<sid>/`，subagent 落在 `<sid>/subagents/*.jsonl` 與
    `<sid>/subagents/workflows/<wf>/*.jsonl`。這裡用 `rglob` 收整棵，不寫死那兩層——
    多一層 workflow 目錄就漏掉一批，正是本次失明的形態之一。

    `max_age_seconds` 是**成本閘**不是判準：一筆「比全域最後成功回應還新」的事件不可能
    出現在很久沒被寫過的檔裡，而哨兵每 15 分鐘跑一次、母體已有 1,500+ 支檔。預設 24h
    遠大於一個額度視窗（實測最長 3.6h），所以它不會把真的未處理事件濾掉。
    """
    now = now if now is not None else time.time()
    found = [transcript] if transcript.is_file() else []
    folder = transcript.with_suffix("")
    if folder.is_dir():
        for path in folder.rglob("*.jsonl"):
            try:
                if now - path.stat().st_mtime <= max_age_seconds:
                    found.append(path)
            except OSError:
                continue
    return found


def _assistant_records(path: Path):
    """該檔裡的 assistant 記錄 `(timestamp, message, record)`。壞行跳過（常有半截尾行）。"""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "assistant":
                    continue
                message = record.get("message")
                if isinstance(message, dict):
                    yield str(record.get("timestamp") or ""), message, record
    except OSError:
        return


def latest_success_at(paths: list[Path]) -> str:
    """這批逐字稿裡**最後一次成功 API 回應**的 ISO 時間戳（沒有就回空字串）。

    「成功」＝ `type=assistant` ＋ **真的 model**（不是 `<synthetic>`）＋ 有 `message.usage`。
    `usage` 是關鍵：那是伺服器真的計費回來的證據，harness 自己合成的錯誤訊息沒有它。

    這一個字串就是「額度在何時之前確定是通的」的硬證據，取代了原本那句**假的**推論
    （「我跑得動武裝指令 ⇒ 額度是通的」——武裝零 API 呼叫，證明不了任何事）。
    """
    best = ""
    for path in paths:
        for stamp, message, _ in _assistant_records(path):
            if (stamp > best and message.get("model") != SYNTHETIC_MODEL
                    and message.get("model") and isinstance(message.get("usage"), dict)):
                best = stamp
    return best


#: harness 續接記錄（`type=user`）的兩個真機形態（harness 2.1.303／304）：`origin.kind` 為
#: `auto-continuation`（它自己把被切斷的回合接上），以及其後 9～18 ms 附上的
#: `usageLimitNote` 為 `release`（「[Earlier usage-limit notes no longer apply…]」）。寬限提示
#: （`wrap_up`）是警告、不是續接，其餘值一律不認（寧可不叫醒）。本檔是這兩個字面的**唯一的家**：
#: `transcript_activity` 的辨識與活性判準都 import 這裡，不留第二份。
RESUME_ORIGIN, NOTE_RELEASE = "auto-continuation", "release"


def is_resume_record(record: dict) -> bool:
    """`record` 是不是 harness 的續接記錄（`type=user` ＋ 見上方兩個形態之一）。"""
    origin = record.get("origin")
    return record.get("type") == "user" and (
        record.get("usageLimitNote") == NOTE_RELEASE
        or (isinstance(origin, dict) and origin.get("kind") == RESUME_ORIGIN))


def latest_resume_at(paths: list[Path]) -> str:
    """這批逐字稿裡 harness 續接記錄的最新 ISO 時間戳（沒有就回空字串）。

    harness 寫出續接記錄的前提＝它判額度已回、且互動視窗有駕駛接手 ⇒ 與「事件之後有成功回應」同
    等的復原證據，而且比後者早：續接後首則 assistant 回應要等一整個 turn（數分鐘）才落檔。
    """
    best = ""
    for path in paths:
        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if '"usageLimitNote"' not in line and RESUME_ORIGIN not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    stamp = record.get("timestamp") if isinstance(record, dict) else None
                    if isinstance(stamp, str) and stamp > best and is_resume_record(record):
                        best = stamp
        except OSError:
            continue
    return best


def unhandled_limit_event(transcript: Path, max_age_seconds: float = 86400.0,
                          now: float | None = None) -> dict | None:
    """**還沒被解決的**限額事件裡最早的那一筆；`None`＝沒有（正常情況）。

    判準 D：事件的時間戳 > 全域最後一次成功回應 ⇒ 那之後 API 再也沒通過 ⇒ 未處理。
    取**最早**一筆而不是最後一筆，是因為要拿它的 reset 時刻去排程——同一次停機裡
    每個 subagent 都會留一筆，最早那筆才是真正的撞線時刻（其餘離 reset 更近）。

    🔴 DEF-200-564：復原證據另認 harness 的續接記錄（`latest_resume_at`）——`recovered_at` 取它與
    最後成功回應的較晚者。只看成功回應時，續接後首則回應落檔前事件仍判未處理 ⇒ 哨兵與
    互動視窗雙駕駛。

    🔴 為何不沿用 `latest_limit_event`：那支只看**最後一筆**，而本次事故裡主逐字稿的
    最後一筆是 `quota_spend`（月度上限），把更早、仍未解決的 `quota_session` 整個蓋掉。

    🔴 **R80 補洞（P0 修復自己引入的反向缺陷）**：第一版把**任何**沒有後續成功回應的
    `<synthetic>` 記錄都登記成候選，而 `<synthetic>` 是 harness 對**所有**合成訊息的
    共同標記——`API Error`、`[Request interrupted by user]` 都長這樣。於是一個以中斷
    或一次 API 錯誤收尾的 session（那是常態，不是例外）會被判成「未處理的撞線」，
    走到 `sentinel_decide` 解不出 reset ⇒ `escalate` ⇒ **哨兵把自己刪掉**。
    舊病是「該醒不醒」，新病是「不該死卻自我刪除」，兩者同樣靜默：痕跡只多一行
    `sentinel_escalate`，而 `Get-ScheduledTask` 查不到那支工作，與「正常下班」外觀相同。
    註解裡那個 0.0% 假陽性是**單一時點對 257 支檔的橫斷面**量測，量不到「session 以
    一則 API 錯誤／中斷收尾」這個**縱向**情境 ⇒ 它背書不了這條路徑。
    修法是把 kind 篩選提前到登記候選那一步：只有真的額度類（`LIMIT_SESSION`／
    `LIMIT_SPEND`）才算撞線，`transient`／`unknown` 一律略過。**這不是把 fail-closed
    翻成 fail-open**——被略過的那些本來就不是額度事件，對它們「什麼都不做」才是正解。
    """
    paths = session_transcripts(transcript, max_age_seconds, now)
    if not paths:
        return None
    recovered_at = max(latest_success_at(paths), latest_resume_at(paths))
    best: dict | None = None
    for path in paths:
        for stamp, message, record in _assistant_records(path):
            if message.get("model") != SYNTHETIC_MODEL or not stamp > recovered_at:
                continue
            content = message.get("content")
            text = (content if isinstance(content, str) else
                    " ".join(str(part.get("text") or "") for part in content or []
                             if isinstance(part, dict))).strip()
            event = _limit_event(record, stamp, text)
            if event["kind"] not in (LIMIT_SESSION, LIMIT_SPEND):
                continue
            if best is None or stamp < best["timestamp"]:
                best = {**event, "source": path.name, "recovered_at": recovered_at}
    return best


def newest_activity_at(paths: list[Path]) -> float:
    """這批逐字稿裡最新的 mtime（⚠ 非存活判準：見 transcript_activity）；空清單回 0.0。

    🔴 為何不只看主逐字稿：扇出模式下主逐字稿可能好一陣子沒被寫，而 subagent 正在狂跑
    ⇒ 只看主檔會把一個很忙的 session 誤判成閒置，而閒置到門檻就會**自我解除**。
    """
    stamps = []
    for path in paths:
        try:
            stamps.append(path.stat().st_mtime)
        except OSError:
            continue
    return max(stamps) if stamps else 0.0
