#!/usr/bin/env python3
"""Stop hook：回合結束時把「決定／待辦」用散文留給掌舵者、本回合卻沒有給互動選項 ⇒ 推回一次。

立案（真實事故，掌舵者真機回報；sid 655d9777-cfd0-4478-b2b3-b8245313b24c）
----------------------------------------------------------------------
· 2026-10-31 03:45（line 12）掌舵者常態授權原文：「以上若需要我決策或沒有標註到，請依照最佳化,
  最理想, 最適當的解決方案(不需要顧慮成本)，我授權幫我決策, 若真需要我決定, 請以最簡單的解釋,
  讓我互動選項決策」。
· 2026-11-01 02:18（line 8657）主控收尾句：「…本輪沒有未結工作，只剩前一則提到的兩件人工決定
  （OBS-SI-362 是否刪三份多餘稽核檔、V2 對話框停用的真機目視）。」⇒ 結束回合。
· 02:18～08:20 六小時：逐字稿**零**撞額度／API 中斷事件（額度 02:00 已重置；只有 03:15 一次閒置
  壓縮）、哨兵排程巡邏 rc 0 但「無撞線可續」⇒ 整套續航架構把「主控結束回合」當成「沒事可做」。
· 08:20（line 8687）掌舵者：「請問已經完成所有任務了嗎? 請查出停在這裡的根因, 徹底改善任務中斷
  沒法繼續完成的問題!」

架構缺口（為什麼既有三層都看不到它）
------------------------------------
續航協定（ADR-XPLAT-004）守的是三類停：撞額度（哨兵＋harness auto-continuation）、context 壓縮
（precompact_restart_point.py）、session 死亡（handback／`claude -r`）。第四類——**主控自認做完、
但決定還掛在人身上**——此前沒有任何觀測者：Stop 事件唯一的守衛 `check_claim_provenance.py`
只看數字出處，不看「有沒有東西被留給人」。被留給人的決定寫在散文裡，終端上沒有任何可按的東西，
掌舵者回來前它就靜靜躺著；而 AskUserQuestion 是 harness 裡唯一「人一回來一眼看到、一鍵就續」的
通道。本檔補的就是這個觀測者。

判準（純函式 `pending_handoff_hits()` ＋ `asked_this_turn()`）
----------------------------------------------------------------
最後一則 assistant 文字（payload `last_assistant_message`）裡有句子含交棒詞（`HANDOFF_RE`：
待掌舵者／留給您／需要您／請您／人工決定…；引號內的不算），且四類抑制都不成立——
  ① 否定緊鄰交棒詞前文（`NEGATION_RE` × `NEGATION_WINDOW`：「目前沒有任何事卡在等您」是正解；
     立案那一則句內另有「本輪沒有未結工作」卻必須紅，所以不看整句）；
  ② 權限核准（`PERMISSION_RE`：harness 權限牆是唯一通道，AskUserQuestion 幫不上）；
  ③ K=1 決定須掌舵者親打（`K1_RE`：SelfImproving 的 DEC 只認掌舵者真人發言，
     AskUserQuestion 不是 DEC 載體——2026-10-25 輪實測）；
  ④ 作者已寫明用了互動選項（`INTERACTIVE_RE`）；
且本回合（最後一則真人 role=user 訊息之後）**沒有任何** `AskUserQuestion` tool_use
⇒ stdout 送 `{"decision":"block","reason":…}`（Stop 事件的官方阻斷形態），把回合推回主控一次。

為什麼這一支可以 block（姊妹檔 `check_claim_provenance.py` 刻意只出聲、永不阻斷）
----------------------------------------------------------------------------------
那支治的是「話講得太滿」，推回去只會生出更多話；本檔治的是「工作沒做完」——缺的那一步
（問，或決）正是推回去之後主控會做的事。兩個夾具：`stop_hook_active` 為真（第二次 Stop）
一律放行 ⇒ 每個回合至多一個額外回合、不可能迴圈；`AUTOSDD_UNATTENDED` 有設時 no-op
（無人可答，推回只會燒額度）。假紅的代價＝一個短回合，且逃生口在句內（見下）。

真實面假紅普查（2026-11-01 現查；母體＝本機 `~/.claude/projects/<slug>/*.jsonl` 頂層 153 支、
195 個回合；重跑＝`python tools/probe/handoff_census.py`，判準向本檔借、不另寫第二份）
-------------------------------------------------------------------------------------------
  · 只用交棒詞表：命中 15／195（7.7%）。
  · 加四類抑制（否定整句判）：命中 8／195，逐筆判讀 6 真陽性、2 假陽性皆為 K=1 親打句型
    （「現在只等您兩句話」「請您打「晉升」」）——但整句否定把**立案那一則**也靜音了
    （句內有「本輪沒有未結工作」），所以否定改看交棒詞緊鄰前文。
  · 落地版（否定看前文 8 字、`K1_RE` 補 `打[「『]`／`句話`）：命中 **7／195（3.6%）**，逐筆判讀
    **7 真陽性、0 假陽性**——全部是把決定或待辦用散文留給掌舵者就收工：含本立案那一則、
    與 2026-10-25「perf_baseline 髒檔照慣例留給您」那一則（掌舵者事後下令「日後遇到請自動
    處理」，同一型）。🔴 誠實登記：那兩個 K=1 詞是在 8 筆上補的，屬登記的調參、不是量出來的
    鑑別力；母體只有 195 回合，數字是量測值不是常數。
  · 另有 6 個回合命中詞表但同回合有 AskUserQuestion ⇒ 正確靜音（可滿足性憑證：做對的人
    本來就會用那個通道）。

誠實劃界（本檔抓不到什麼）
------------------------
· 只認詞表：改寫成詞表外的說法（「這個之後再看」）看不見。
· 只看最後一則文字；AskUserQuestion 出現在本回合任一處即放行（不逐題對應「問的是不是那件事」）。
· 第二次 Stop 放行 ⇒ 主控仍可堅持散文交棒，本檔只保證「被提醒一次」。
· 逐字稿讀不到／超 byte cap／payload 退化／任何例外 ⇒ fail-open 靜默放行（P0：hook 崩潰
  不得演變成阻斷）。
· 詞表裡的「掌舵者」「您」是本 repo 的稱謂慣例；換稱謂就要改表。

背景代理在飛時改推代決（ADR-XPLAT-004 §2.21 D2，DEF-200-690）
------------------------------------------------------------
AskUserQuestion 會讓回合不結束、代理交卷通知與 watch 叫醒全部排隊（sid 4a45bc75 2026-11-20 卡
418.9 分鐘）。有在飛背景代理（`askgate.inflight_agents`）時，散文交棒的推回文字改為
「代決＋WHY 入帳」（不含該工具名；`inflight_block_message`），並與 `sessionctl_guard.py` 的
PreToolUse 閘同一 commit；無在飛代理時文字逐字不變。

逃生口
------
`AUTOSDD_HANDOFF_GUARD_OFF=1`（刻意不與其他守衛共用開關）；句內寫明「須掌舵者親打」等
K=1 詞（`K1_RE`）；`AUTOSDD_UNATTENDED` 下 no-op。
回歸鎖：`tools/tests/test_check_pending_handoff.py`。
"""
from __future__ import annotations

import json
import os
import re
import sys

# `timezone.utc` 不用 `datetime.UTC`（py311+）：hook 鏈須在 mac 預設直譯器載入。
from datetime import datetime, timezone

# payload 讀取與 UTF-8 stdio 都住共用層 `tools/lib/platform_utils.py`，形態逐字對齊姊妹檔
# `check_claim_provenance.py`（同一個 shim、同一個 except 語意）。本檔不得自己碰 `sys.stdin`、
# 也不得自己 reconfigure（兩者各有 shrink-only 棘輪在守）。
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools", "lib"))
try:
    from platform_utils import read_hook_payload  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001 — 共用層不可達＝退化，不是崩潰（fail-open 是 P0）
    def read_hook_payload() -> dict:  # type: ignore[misc]
        return {}

try:
    from platform_utils import init_utf8_streams  # type: ignore[import-not-found]

    init_utf8_streams()
except Exception:  # noqa: BLE001 — 模組層崩潰會繞過 main() 的 fail-open，故必須吞掉
    pass

try:
    from endurance_env import trace_dir  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001
    trace_dir = None  # type: ignore[assignment]

# 半路停工判準（掌舵者 2026-11-17 真機回報，sid 16496139）住 `tools/lib/sessionctl/midwork.py`；
# import 不到＝該判準停用（fail-open），不影響上面的散文交棒判準。
sys.path.append(os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
try:
    from lib.sessionctl import midwork  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001
    midwork = None  # type: ignore[assignment]
# 完成閘（R217 第七類停＝宣告式完成）判準住 `tools/lib/openitems/gate.py`；
# import 不到＝該判準停用（fail-open）。
try:
    from lib.openitems import gate  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001
    gate = None  # type: ignore[assignment]
# CI 非綠看板閘（REQ-AP-CI-48）：只讀看板快取（≤60 分），零子行程；
# import 不到或快取舊＝放行（fail-open）。
try:
    from lib.ciwait import local as ciboard  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001
    ciboard = None  # type: ignore[assignment]

#: 交棒詞：把決定／待辦留給掌舵者的說法。「掌舵者」「您」「你」是本 repo 的稱謂（「你」＝ADR X31；
#: 「請你」「等你」在真實面普查造成 3 回合假紅，不收）。
HANDOFF_RE = re.compile(
    r"(待掌舵者|留給掌舵者|請掌舵者|交給掌舵者|交由掌舵者|等掌舵者|掌舵者本人|"
    r"待您|留給您|請您|交給您|交由您|由您決定|您來決定|等您|需要您|需您|"
    r"待你|留給你|交給你|交由你|由你決定|你來決定|需要你|需你|"
    r"人工決定|人工項|待人工|待裁決|待決定|待決策|您裁決|你裁決)")

#: 抑制 ①：否定——「沒有任何事卡在等您」是正解（普查實測的假紅）。只看交棒詞前 `NEGATION_WINDOW`
#: 個字元（含詞本身）：整句判會把立案那一則（「本輪沒有未結工作，只剩…兩件人工決定」）一起靜音。
NEGATION_RE = re.compile(r"(沒有|不需|無需|不必|不用|不再|未有|無任何)")
NEGATION_WINDOW = 8
#: 同句抑制 ②：權限核准走 harness 權限牆，不是 AskUserQuestion（普查兩筆）。
PERMISSION_RE = re.compile(r"(權限|核准此|允許我|permission)")
#: 同句抑制 ③：K=1 決定須掌舵者親打（AskUserQuestion 不是 DEC 載體）。`打[「『]`、`句話`
#: 是在 8 筆普查上補的（檔頭已登記為調參）；`須掌舵者親打` 是給主控寫在句內的明示逃生口。
K1_RE = re.compile(
    r"(親打|親自輸入|逐字輸入|決定行|一則一|打字|再打|打一次|打[「『]|句話|須掌舵者親打)")
#: 同句抑制 ④：作者已寫明用了互動選項。
INTERACTIVE_RE = re.compile(r"(互動選項|AskUserQuestion)")

_SENTENCE_RE = re.compile(r"(?<=[。！？!?\n])")
#: 引號內的詞是**被談論的對象**，不是交棒（「不採信備忘錄裡的「待您處理」字樣」）。判「落在一對
#: 引號之間」而非「剛好被夾住」：被引述的常是整個片語，交棒詞只是其中一截。
_ASYMMETRIC_QUOTES = (("「", "」"), ("『", "』"), ("“", "”"), ("‘", "’"))
_SYMMETRIC_QUOTES = ('"', "'", "`")

#: 回合邊界：真人（或 SDK）打字的 role=user 訊息。值與 `check_claim_provenance.py` 的
#: `_OPERATOR_TURN_ORIGINS`／`_HARNESS_BODY_PREFIXES` 逐字相同，由回歸鎖對帳（同一份知識
#: 允許住兩個家的唯一條件就是有東西在對帳；本檔不 import 那支檔——import 期爆掉會破壞 fail-open）。
_OPERATOR_TURN_ORIGINS = ("human", "sdk")
_HARNESS_BODY_PREFIXES = ("<task-notification>", "<command-name>",
                          "<local-command-stdout>", "This session is being continued")
_USER_TOKENS = ('"type":"user"', '"type": "user"')
ASK_TOOL = "AskUserQuestion"
#: 逐字稿上限（防呆）：本機最大逐字稿 25 MB（本立案那一場）；超限一律 fail-open。
BYTE_CAP = 64 * 1024 * 1024
#: 痕跡檔名（與 `claim_freshness.jsonl` 同目錄、同「沒觸發＝檔不長大」語意）。
TRACE_NAME = "handoff_block.jsonl"


def _is_quoted(text: str, start: int, end: int) -> bool:
    """`text[start:end]` 落在同一對引號之間（＝它是被引述的片語的一部分，不是斷言）。"""
    for opener, closer in _ASYMMETRIC_QUOTES:
        opened = text.rfind(opener, 0, start)
        if opened >= 0 and text.find(closer, opened + 1, start) < 0 and text.find(closer, end) >= 0:
            return True
    return any(text.count(mark, 0, start) % 2 == 1 and text.find(mark, end) >= 0
               for mark in _SYMMETRIC_QUOTES)


def pending_handoff_hits(claim_text: str) -> list[dict]:
    """`claim_text` 裡「把決定／待辦留給掌舵者」的句子（`[]`＝沒有）。純函式，供 Stop 分支與
    `tools/probe/handoff_census.py` 共用同一份判準。"""
    hits: list[dict] = []
    for sentence in _SENTENCE_RE.split(claim_text):
        if not sentence.strip():
            continue
        if any(rx.search(sentence) for rx in (PERMISSION_RE, K1_RE, INTERACTIVE_RE)):
            continue
        for match in HANDOFF_RE.finditer(sentence):
            if _is_quoted(sentence, match.start(), match.end()):
                continue
            # 否定只看交棒詞**緊鄰的前文**（含詞本身）：「沒有任何事卡在等您」靜音；
            # 「本輪沒有未結工作，只剩…兩件人工決定」是立案那一則，句內另有「沒有」也必須紅。
            window = sentence[max(0, match.start() - NEGATION_WINDOW):match.end()]
            if NEGATION_RE.search(window):
                continue
            hits.append({"word": match.group(0), "sentence": sentence.strip()[:200]})
    return hits


def _is_operator_turn(rec: dict) -> bool:
    """這筆記錄是真人（或 SDK）打字的一輪發言（回合邊界），不是 tool_result 中繼或 harness 代筆。"""
    if rec.get("type") != "user" or rec.get("isMeta") is True or rec.get("isCompactSummary"):
        return False
    for key in ("origin", "turnOrigin"):
        value = rec.get(key)
        kind = value.get("kind") if isinstance(value, dict) else value
        if kind is not None:
            return str(kind) in _OPERATOR_TURN_ORIGINS
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, list):
        if all(isinstance(c, dict) and c.get("type") == "tool_result" for c in content):
            return False
        text = "".join(c.get("text", "") for c in content
                       if isinstance(c, dict) and c.get("type") == "text")
    elif isinstance(content, str):
        text = content
    else:
        return False
    return not text.lstrip().startswith(_HARNESS_BODY_PREFIXES)


def _asks_user(rec: dict) -> bool:
    if rec.get("type") != "assistant" or rec.get("isSidechain"):
        return False
    content = (rec.get("message") or {}).get("content")
    return isinstance(content, list) and any(
        isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == ASK_TOOL
        for c in content)


def asked_this_turn(transcript_path: str, byte_cap: int = BYTE_CAP) -> bool:
    """本回合（最後一則真人 role=user 訊息之後）有沒有任何 `AskUserQuestion` tool_use。

    🔴 讀不到／超上限一律 **raise**，讓 `main()` 走 fail-open 靜默放行；絕不可回 False——
    「證據面拿不到」與「本回合沒問」必須分開，否則逐字稿壞掉就會把每一則收尾都推回。
    """
    return ASK_TOOL in tools_this_turn(transcript_path, byte_cap)


def tools_this_turn(transcript_path: str, byte_cap: int = BYTE_CAP) -> set[str]:
    """本回合（最後一則真人 role=user 訊息之後）主 session 用過的 tool 名集合（不含 sidechain）。
    同樣讀不到／超上限一律 raise（理由見 `asked_this_turn`）。"""
    if os.path.getsize(transcript_path) > byte_cap:  # OSError ⇒ 交給 main() fail-open
        raise ValueError("transcript exceeds byte cap")
    tools: set[str] = set()
    with open(transcript_path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            is_user = any(token in line for token in _USER_TOKENS)
            if not is_user and '"tool_use"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            if _is_operator_turn(rec):
                tools.clear()
            elif rec.get("type") == "assistant" and not rec.get("isSidechain"):
                content = (rec.get("message") or {}).get("content")
                for block in content if isinstance(content, list) else ():
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tools.add(str(block.get("name")))
    return tools


def block_message(hits: list[dict]) -> str:
    """推回主控的那一句：說清楚兩條出路與 K=1 的逃生口（可滿足性是設計約束不是客氣）。"""
    words = "／".join(sorted({str(h.get("word")) for h in hits}))
    return (f"🔴 這一則把決定或待辦用散文留給掌舵者（命中：{words}），而本回合沒有用 "
            "AskUserQuestion。掌舵者 2026-10-31 常態授權（sid 655d9777 line 12）：能代決的依"
            "最適方案代決並把 WHY 寫進帳本或 commit；真需要掌舵者的，在這一回合用 "
            "AskUserQuestion 給互動選項（最簡單解釋、建議選項排第一）。若這是只能由掌舵者親打的 "
            "K=1 決定，請在回覆寫明「須掌舵者親打」再結束。（判準："
            ".claude/hooks/check_pending_handoff.py；關閉：AUTOSDD_HANDOFF_GUARD_OFF=1）")


def inflight_block_message(hits: list[dict]) -> str:
    """背景代理在飛時的推回（ADR-XPLAT-004 §2.21 D2、DEF-200-690）：AskUserQuestion 會讓回合不結束、
    代理交卷通知與 watch 叫醒全部排隊（sid 4a45bc75 卡 418.9 分鐘），所以改推代決；文字刻意不含
    該工具名，免得與 `sessionctl_guard.py` 的 PreToolUse 閘給出互相矛盾的指令。"""
    words = "／".join(sorted({str(h.get("word")) for h in hits}))
    return (f"🔴 這一則把決定或待辦用散文留給掌舵者（命中：{words}），而仍有背景代理在飛。"
            "請代決（依最適方案決定，並把 WHY 寫進帳本或 commit）；真屬兩類人決（不可復原的整體"
            "毀壞、非訂閱制且費用 > 50 美元）⇒ 先停掉在飛代理（TaskStop）或等它們交卷（watch 會"
            "叫醒你）再問。若這是只能由掌舵者親打的 K=1 決定，請在回覆寫明「須掌舵者親打」再結束。"
            "（判準：.claude/hooks/check_pending_handoff.py；關閉：AUTOSDD_HANDOFF_GUARD_OFF=1）")


def handoff_inflight(payload: dict, now=None) -> bool:
    """有在飛背景代理（判準單一家＝`askgate.inflight_agents`）；import／判準失敗＝False。"""
    try:
        from lib.sessionctl import askgate  # type: ignore[import-not-found]  # noqa: PLC0415

        return bool(askgate.inflight_agents(payload, str(payload.get("session_id") or ""), now=now))
    except Exception:  # noqa: BLE001
        return False


def handoff_reason(hits: list[dict], payload: dict, now=None) -> str:
    """散文交棒那一段的推回文字：有在飛背景代理改推代決，否則維持原文逐字不變。"""
    return inflight_block_message(hits) if handoff_inflight(payload, now) else block_message(hits)


def system_headline(hits: list[dict], payload: dict) -> str:
    """畫面上的 systemMessage 開頭：在飛代理時與推回本文一致（請代決），不再說「沒給互動選項」。"""
    if hits and handoff_inflight(payload):
        return "⏸ check_pending_handoff：收尾把決定留給掌舵者而仍有背景代理在飛，請代決（本文已述）"
    return "⏸ check_pending_handoff：收尾把決定留給掌舵者卻沒給互動選項"


def midwork_hits(claim_text: str) -> list[dict]:
    """半路停工的措辭那一半（判準住 `tools/lib/sessionctl/midwork.py`；供本檔與普查探針共用）。"""
    return midwork.midwork_hits(claim_text, _is_quoted) if midwork else []


def work_evidence(payload: dict, tools: set[str]) -> bool:
    """狀態佐證（本回合做過非唯讀工具，或工作樹髒）；半路停工與完成閘共用，hook 內只算一次。"""
    cwd = str(payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "")
    return midwork.did_work(tools, cwd)


def midwork_stop(payload: dict, claim: str, tools: set[str],
                 evidence: bool | None = None) -> list[dict]:
    """半路停工全判準（措辭已命中時才呼叫）：沒有任何背景工作 ＋ 狀態佐證。命中回措辭列。"""
    hits = midwork_hits(claim)
    if not hits or not midwork.background_idle(payload):
        return []
    return hits if (work_evidence(payload, tools) if evidence is None else evidence) else []


def _quota_mute(payload: dict) -> str:
    """QuotaWall §6.4 靜音分類（判準住 `tools/lib/sessionctl/quotawall_guard.py`）：`wall`＝牆中，
    三種推回全部不出；`quota`＝準備帶，完成閘改一行 systemMessage；`""`＝照舊。
    import／判準失敗＝""（fail-open）。"""
    try:
        from lib.sessionctl import quotawall_guard  # type: ignore[import-not-found]  # noqa: PLC0415, E501, I001

        return quotawall_guard.mute(payload, os.environ)
    except Exception:  # noqa: BLE001
        return ""


def _trace(hits: list[dict], session_id: str, event: str = "handoff_block") -> None:
    """落一列痕跡（「沒觸發＝檔不長大」）。任何 I/O 失敗吞掉：痕跡不得反過來變成守衛的故障源。"""
    if trace_dir is None:
        return
    try:
        path = os.path.join(str(trace_dir()), TRACE_NAME)
        row = {"ts": datetime.now(timezone.utc).isoformat(), "session_id": session_id,
               "event": event, "words": sorted({str(h.get("word")) for h in hits})}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=True) + "\n")
    except Exception:  # noqa: BLE001 — 見 docstring
        pass


def _say(note: str) -> int:
    """不阻斷時只出聲（人工清單滿額的一行；沒有就靜默）。"""
    if note:
        sys.stdout.write(json.dumps({"systemMessage": note}, ensure_ascii=True) + "\n")
    return 0


def _join(*lines: str) -> str:
    return "\n".join(filter(None, lines))


def _ci_stop(remember: bool = False, session: str = ""):
    """CI 看板的收工判決（`stopgate.StopGate`）；`remember=False`＝只看、不佔掉那一次推回。"""
    try:
        if ciboard:
            now = datetime.now(timezone.utc).timestamp()
            return ciboard.stop_gate(now, remember=remember, session=session or None)
    except Exception:  # noqa: BLE001 — fail-open
        pass
    return None


def _ci_line(got=None) -> str:
    """不推回時仍要看得見的一行（APD §21.12 七）：紅的首兩行或提示行，並留一列紀錄。"""
    got = got or _ci_stop()
    if got is None:
        return ""
    line = " ".join(got.block.splitlines()[:2])[:300] or got.note
    if line:
        try:
            ciboard.stopgate.record("note", line, datetime.now(timezone.utc).timestamp())
        except Exception:  # noqa: BLE001 — 紀錄寫不進去不影響出聲
            pass
    return line


def main() -> int:
    try:
        if os.environ.get("AUTOSDD_HANDOFF_GUARD_OFF") or os.environ.get("AUTOSDD_UNATTENDED"):
            return _say(_ci_line())
        payload = read_hook_payload()
        # 🔴 迴圈煞車：CC 只在「這一回合是 Stop hook 造成的續跑」時才給 True ⇒ 第二次一律放行。
        if payload.get("stop_hook_active"):
            return _say(_ci_line())
        claim = str(payload.get("last_assistant_message") or "")
        transcript = str(payload.get("transcript_path") or "")
        if not claim or not transcript:
            return _say(_ci_line())
        sid = str(payload.get("session_id") or "")
        # 已交棒（新視窗已 ack 或 spawn）的舊 session：收尾只寫「決定請到新視窗回答」，不推回
        # （R217 F7：推回會逼舊視窗再問一次，兩個視窗問同一件事）。判準單一家＝seal.handed_over。
        try:
            from lib.sessionctl import (  # type: ignore[import-not-found]  # noqa: PLC0415
                seal,
                sealhandover,
            )

            # DEF-200-703 D-5：本次 Stop 備援會開窗（與 sessionctl_guard 同一謂詞）＝視同已交棒
            if sid and (seal.handed_over(sid) is not None or sealhandover.will_launch(payload)):
                return _say(_ci_line())
        except Exception:  # noqa: BLE001 — 判不出就照常判（fail-open 方向＝維持既有守衛）
            pass
        state = gate.load_state() if gate else None  # 只讀帳本、零子行程；讀不到＝None＝放行
        note = gate.cap_note(state, sid) if gate else ""
        hits = pending_handoff_hits(claim)
        mid = midwork_hits(claim) if midwork and midwork.background_idle(payload) else []
        und = bool(state and state.undriven)
        peek = _ci_stop()  # 先只看：下面不推回的分支不得用掉那一次推回
        red = peek.block if peek else ""
        if not hits and not mid and not und and not red:
            return _say(_join(note, _ci_line(peek)))
        mute = _quota_mute(payload)  # 只在「有東西要推」時才算（plan 讀額度，不是每次 Stop 都付）
        if mute == "wall":  # 牆中：三種推回全部不出（REQ-QW-15；牆中推回只會燒冷重寫）
            return _say(_join(note, _ci_line(peek)))
        tools = tools_this_turn(transcript)
        if ASK_TOOL in tools:
            return _say(_join(note, _ci_line(peek)))
        evidence = work_evidence(payload, tools) if (mid or und) else False
        mid = midwork_stop(payload, claim, tools, evidence) if mid else []
        oi = gate.stop_verdict(state, payload, os.environ, evidence=evidence) if und else ""
        if oi and mute == "quota":  # 準備帶：完成閘只出一行 systemMessage，不推回、不 mark_pushed
            note, oi = _join(note, oi.splitlines()[0][:200]), ""
        if mute == "quota":  # 無主紅同上：準備帶只出聲、不推回
            red, ci_note = "", _ci_line(peek)
        else:  # 真的要判了才佔掉那一次推回
            got = _ci_stop(remember=True, session=sid)
            red, ci_note = (got.block, got.note) if got else ("", "")
        if not hits and not mid and not oi and not red:
            return _say(_join(note, ci_note))
        if hits:
            _trace(hits, sid)
        if mid:
            _trace(mid, sid, "midwork_stop_block")
        if oi:
            gate.mark_pushed(sid)  # 供保溫閘讓路（同回合不再叫主控掛保溫）
        reason = "\n".join(part for part in (midwork.block_message(mid) if mid else "",
                                            handoff_reason(hits, payload) if hits else "",
                                            oi, red, note, ci_note) if part)
        doc = {"decision": "block", "reason": reason,
               "systemMessage": (system_headline(hits, payload) + "，"
                                 "、說要接著做卻沒有任何背景工作會叫醒主控，"
                                 "或 OIR 有未驅動的未結項、或 main 有無主紅 CI；已推回主控一次"
                                 "（第二次 Stop 放行）。" + (f"\n{ci_note}" if ci_note else ""))}
        sys.stdout.write(json.dumps(doc, ensure_ascii=True) + "\n")
        sys.stdout.flush()
        return 0
    except Exception:  # noqa: BLE001 — fail-open（P0：hook 崩潰不得演變成阻斷）
        return 0


if __name__ == "__main__":
    sys.exit(main())
