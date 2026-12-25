"""主控快取保溫 `sessionctl keepwarm`＋watch 額度閂鎖（R216；設計 SessionSwitch_CostModel_Design
§3.3 F1、§4.1～§4.3、§5 D6／D7／D8／D14；掌舵者 2026-11-18：「專注在不要讓Cache過期!」）。

WHY：主控快取壽命 1 小時，且閒置約 55 分鐘 harness 會自動壓縮大上下文（9／17 次自動壓縮發生在閒置
54.6～56.5 分之後）。主控無背景工作、人離開時沒有任何事件源叫醒它——本檔補這個洞：
  · `anchor`／`deadline`：截止＝主控**最後一筆帶 usage 的 assistant 記錄**＋`T_kw`（出廠 45 分），
    不是任何程序的啟動時刻；`watch` 的保溫點與 `keepwarm` 共用同一個錨點函式。
  · 保溫帳（`trace_dir()/keepwarm/<sid>.json`）：`pings`／`n*`（F1 ski-rental 上限）；真人提示一出現
    即歸零。寫不進帳 ⇒ 判 `cap`（失效往少花走：停止保溫＝退回沒有保溫的現況，不是無界燒錢）。
  · `stop_verdict`（D6 保溫閘）：Stop 時無任何 running 背景任務 ∧ 非「不掛的情形」∧ pings < n*
    ⇒ 推回。
  · `quota_latch`（D14）：watch 的額度事件以 (sid, reset 分鐘, 帶級) 為鍵，同窗同帶只觸發一次。
全部純讀檔、零 token；時鐘／sleep 以參數注入（不開任何測試用環境變數）。
sessionctl 不得 import wastecensus；事件名常數由測試與量測端核對相等。
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import endurance_env

from . import costmodel, keepwarm_ledger, procstop, roster, seal, switch
from .keepwarm_ledger import (
    SCHEMA as SCHEMA,  # 再匯出：保溫帳 schema 對外仍以 `keepwarm.SCHEMA` 取用
)

EV_VERDICT = "keepwarm_verdict"
EV_STOP_BLOCK = "keepwarm_stop_block"
EV_QUOTA_LATCHED = "watch_quota_latched"
MINUTES_KEY = "AUTOSDD_KEEPWARM_MINUTES"
MIN_CTX_KEY = "AUTOSDD_KEEPWARM_MIN_CTX_TOKENS"
OFF_ENV = "AUTOSDD_KEEPWARM_OFF"
#: 出廠值唯一的家是 `quota_policy_env.ENV_SPEC`；本常數供 `watch.Cfg` 預設用，由測試斷言兩者相等。
DEFAULT_MINUTES = 45
FLOOR_MINUTES = 15
CMD_MARK = "sessionctl.py keepwarm"
CMD = "python tools/sessionctl.py keepwarm"
#: 判決一律 rc 0、只看末行 `KEEPWARM_VERDICT=`（DEF-200-622：ping／cap 是設計內的正常叫醒，harness
#: 卻把非 0 的背景指令顯示成「failed」）。非 0 只留給真錯誤（缺 --sid／形態不合＝2）。
POLL_SECONDS = 60.0
#: F1 的單位（`tools/lib/wastecensus/reader.py` 同一組）：cache_read 依模型
#: （`costmodel.read_weight`，本檔不留讀價常數）、主控 1h 層 cache_write 2.0；P_FIX＝每次保溫的
#: 固定單位（叫醒＋重掛兩回合的輸出與新增上下文；推估值，M-K5 實測回寫）。
W_CC1, P_FIX = costmodel.W_CC1, 4500.0
DISPOSAL = {
    "ping": "重掛同一指令並結束回合，不做任何判斷（程式已先判過 OIR 積壓：無可自主工作或額度不許，"
            "有就會是 work 判決；run_in_background、輸出導檔；本回合輸出 ≤ 50 token）",
    "work": "OIR 有可自主進行的積壓且額度許可：**不要重掛保溫**，先 "
            "`python tools/openitems.py backlog` 看清單，claim 第一項並做；不可做者逐項 snooze／"
            "convert（human-reason 列舉）；全部處置完才重掛 keepwarm（第七類停，DEF-200-706）",
    "cap": "已到保溫損益點（再保溫比放冷重寫更貴）：不重掛，直接結束回合讓快取過期",
    "skip": "本情形不需要保溫：什麼都不做、不要重掛",
    "resume": "已到預定時刻：照停工前計畫繼續（做完依 `openitems backlog` 接下一件）",
    "handed_over": "本視窗已交棒（備援已在別的 session 接手）：不得動工作樹、不得重掛，"
                   "直接結束回合",
}


def _warn(msg: str) -> None:
    print(f"⚠️ {msg}", file=sys.stderr)


def _num(raw) -> float | None:
    try:
        return float(str(raw).strip())
    except ValueError:
        return None


def t_kw_minutes(env=None) -> float:
    """`T_kw`：env 缺席＝出廠 45；只准下修（大於 45／病態值退回 45 並出聲）、下限 15
    （低於夾到 15）。"""
    raw = str((os.environ if env is None else env).get(MINUTES_KEY) or "").strip()
    if not raw:
        return float(DEFAULT_MINUTES)
    val = _num(raw)
    if val is None or not math.isfinite(val) or val <= 0 or val > DEFAULT_MINUTES:
        _warn(f"{MINUTES_KEY}={raw!r} 不在 {FLOOR_MINUTES}～{DEFAULT_MINUTES} 分（只准下修）"
              f" ⇒ 退回出廠值 {DEFAULT_MINUTES}")
        return float(DEFAULT_MINUTES)
    if val < FLOOR_MINUTES:
        _warn(f"{MINUTES_KEY}={raw!r} 低於下限 {FLOOR_MINUTES} ⇒ 夾到 {FLOOR_MINUTES}")
        return float(FLOOR_MINUTES)
    return val


def n_star(ctx, model=None) -> int:
    """F1：最多保溫次數 `floor(R(c)/p(c))`，`R=W_CC1·c`（放冷後整份重寫）、`p=2·rc·c+P_FIX`
    （叫醒回合＋重掛回合各讀一次；`rc＝costmodel.read_weight(model, c)`）。Opus／Sonnet 5.5
    c=30 萬 ⇒ 17；未知模型（rc 0.1）c=40 萬 ⇒ 9、15 萬 ⇒ 8、3 萬 ⇒ 5。"""
    c = max(int(ctx or 0), 0)
    return math.floor(W_CC1 * c / (2 * costmodel.read_weight(model, c) * c + P_FIX))


# ───────────────────────────────────────────────────────────── 錨點
def find_transcript(sid: str, projects_dir=None) -> Path | None:
    return roster._main_transcript(roster._projects(projects_dir), sid)


def model_of(transcript) -> str | None:
    """主控逐字稿最後一筆真呼叫（非 `<synthetic>`）的模型名；讀不到＝None（n* 取未知模型係數）。"""
    if transcript is None:
        return None
    return roster._scan(Path(transcript), False).get("model")


def anchor(transcript) -> float | None:
    """主控逐字稿**最後一筆帶 usage 的 assistant 記錄**時刻（epoch 秒；只讀尾端）。
    略過子代理側鏈與 `<synthetic>`（harness 補的零用量記錄，不代表真的打過 API）。
    讀不到 ⇒ `None`。"""
    if transcript is None:
        return None
    for rec in reversed(list(roster._records(Path(transcript), tail=True))):
        msg = rec.get("message")
        if rec.get("isSidechain") or roster._usage(rec) is None or (
                isinstance(msg, dict) and msg.get("model") == "<synthetic>"):
            continue
        stamp = procstop.parse_iso(rec.get("timestamp"))
        if stamp is not None:
            return stamp
    return None


def deadline(transcript, t_kw_min: float) -> float | None:
    at = anchor(transcript)
    return None if at is None else at + t_kw_min * 60


# ───────────────────────────────────────────────────────────── 保溫帳
# 帳的讀寫與歸零標記住 keepwarm_ledger.py（LOC 分級抽出）；此處重新匯出，呼叫端與測試不變。
ledger_path, human_mark, work_mark = (keepwarm_ledger.ledger_path, keepwarm_ledger.human_mark,
                                      keepwarm_ledger.work_mark)
read_ledger, load_ledger, record_ping = (keepwarm_ledger.read_ledger, keepwarm_ledger.load_ledger,
                                         keepwarm_ledger.record_ping)


# ───────────────────────────────────────────────────────────── 不掛的情形
def skip_reason(sid: str, env, *, ctx, now: datetime | None = None) -> str:
    """§5.1 不掛的情形；回原因代號，需要保溫 ⇒ `""`。次序 `unattended → mode → off → handed_over →
    no_usage → small_ctx`：無人窗口（print 模式背景上限會殺掉它）、模式非 auto、
    `AUTOSDD_KEEPWARM_OFF`、已交棒、量不到上下文、上下文太小。R218 Q2 起**沒有 `park`**：park 只是
    備援，主載具照掛（REQ-QW-20）；有 `wake_target` 時只有前四項會讓指令不掛，`no_usage`／
    `small_ctx` 只讓它不付費 ping、仍單跳到目標（`keepwarm_run`）。`now` 保留供呼叫端相容。"""
    if env.get("AUTOSDD_UNATTENDED"):
        return "unattended"
    if switch.switch_mode(env) != "auto":
        return "mode"
    if env.get(OFF_ENV):
        return "off"
    if seal.handed_over(sid, env) is not None:
        return "handed_over"
    from . import switchexec  # noqa: PLC0415 — lazy

    if switchexec.keepwarm_skip(sid, env):  # 封存且 C 到期：等換手，不再保溫（AS-2，REQ-AS-09）
        return "switch_due"
    if ctx is None:
        return "no_usage"
    return "small_ctx" if ctx < switch.threshold(MIN_CTX_KEY, env)[0] else ""


def is_keepwarm_task(task: dict) -> bool:
    """payload `background_tasks` 的一項是不是 keepwarm 背景 shell（冷叫醒閘豁免用）。"""
    cmd = str(task.get("command") or "")
    return task.get("type") == "shell" and roster.KEEPWARM_CMD_RE.search(cmd) is not None


# ───────────────────────────────────────────────────────────── Stop 保溫閘（D6）
def stop_verdict(payload: dict, env=None, now: datetime | None = None, *, ruling_fn=None) -> str:
    """回 reason；不推回 ⇒ `""`；任何例外 `""`（fail-open）。不寫閂鎖：第二次 Stop 放行。
    前置：非 `stop_hook_active`、payload 有 `background_tasks` 欄（舊 harness 沒有＝量不到＝不判）、
    `skip_reason` 前四項（unattended／mode／off／handed_over）皆不成立。
    ②判決分支（QVD §3.6〈掛載的推動者〉，先判）：當下判決 `WAIT_RESET` 且沒有 running 的 keepwarm
    shell ⇒ 推回一次要求掛 keepwarm（`small_ctx`／`no_usage`／保溫帳 n* 皆不豁免；其他 running
    背景任務不算叫醒載具）。縫 `ruling_fn(sid, transcript)->Ruling`；取數失敗 ⇒ 落回③。
    ③原判準：沒有任何 running 項、`skip_reason` 全六項皆不成立、保溫帳 pings < n*。"""
    env = os.environ if env is None else env
    try:
        if not isinstance(payload, dict) or payload.get("stop_hook_active"):
            return ""
        sid, raw = roster._payload_sid(payload), payload.get("transcript_path")
        tasks = roster._tasks(payload)
        if not sid or not isinstance(raw, str) or not Path(raw).is_file() or tasks is None:
            return ""
        scan = roster._scan(Path(raw), False)
        ctx = scan["ctx_tokens"]
        why = skip_reason(sid, env, ctx=ctx, now=now)
        if why in HARD_SKIPS:
            return ""
        running = [t for t in tasks if str(t.get("status") or "running") == "running"]
        pushed = _wait_reset_push(sid, Path(raw), running, ruling_fn)
        if pushed is not None:
            return pushed
        if running or why:
            return ""
        star, pings = n_star(ctx, scan.get("model")), load_ledger(sid, raw)["pings"]
        if pings >= star:  # 帳滿：c 已超過 F4 臨界卻未封存 ⇒ 預封存（AS-2；修 TH-5 F′ 無載具）
            from . import switchexec  # noqa: PLC0415 — lazy：switchexec 依賴本檔的鄰居

            return switchexec.preseal_text(payload, sid, int(ctx or 0), pings, star, env)
        switch.trace(EV_STOP_BLOCK, sid=sid, ctx=ctx, pings=pings, n_star=star)
        return (f"保溫閘（Stop）：本 session 上下文 {ctx:,} token，現在結束回合後沒有任何背景工作"
                "會叫醒它。主控快取壽命 1 小時、閒置約 55 分鐘 harness 還會自動壓縮——下次回來整份"
                "重寫甚至被砍掉。\n"
                f"請現在掛上：{CMD} --sid {sid}（Bash／PowerShell 工具用 run_in_background、"
                f"輸出導檔）。它每 {t_kw_minutes(env):g} 分鐘叫醒一次只讀快取，最多 {star} 次"
                f"（已 {pings} 次）。若同時被要求封存交接包，先封存再掛。"
                "（只推回這一次；第二次 Stop 放行。）")
    except Exception:  # noqa: BLE001 — hook 內任何例外一律放行
        return ""


#: `skip_reason` 的前四項：成立時任何分支都不推（模式非 auto／保溫關閉由判決理由句明寫無載具；
#: 無人窗口交哨兵；已交棒由新 session 自己判）。
HARD_SKIPS = ("unattended", "mode", "off", "handed_over")


def _wait_reset_push(sid: str, transcript: Path, running: list, ruling_fn) -> str | None:
    """判決分支：`None`＝不適用（非 WAIT_RESET／取不到判決，落回原判準）；`""`＝已掛 keepwarm。"""
    try:
        if ruling_fn is None:
            from . import ruling_io  # noqa: PLC0415 — lazy：ruling_io 依賴本檔

            r = ruling_io.gather(sid, transcript).ruling
        else:
            r = ruling_fn(sid, transcript)
    except Exception:  # noqa: BLE001 — 取數失敗 ⇒ 跳過本分支
        return None
    if getattr(r, "action", None) != "WAIT_RESET":
        return None
    # 保溫持有者＝watch 或 keepwarm（REQ-WP-31 同 sid 只准一個；與 `keepwarm_run` 同判準）：
    # 任一在跑即已有叫醒載具，再推回只會得 `skip reason=holder_running`（OI-20261207-011）。
    if any(t.get("type") == "shell" and roster.is_supervision_shell(t) for t in running):
        return ""
    switch.trace(EV_STOP_BLOCK, sid=sid, ruling="WAIT_RESET", vid=getattr(r, "vid", None))
    return (f"判決 WAIT_RESET（短窗 {r.win} 重置）：請掛 `python tools/sessionctl.py keepwarm "
            f"--sid {sid}`（run_in_background、輸出導檔）——它只單跳到重置後叫醒、不付費 ping。\n"
            f"{r.line()}\n（只推回這一次；第二次 Stop 放行。）")

# ───────────────────────────────────────────────────────────── 指令本體（D7／D8）
def run(sid: str, transcript, **kw) -> int:
    """阻塞到叫醒時刻才結束；本體住 `keepwarm_run.py`（LOC 分級抽出）。簽名見 `keepwarm_run.run`：
    `t_kw_min`／`env`／`now_fn`／`sleep_fn`／`poll_sec`／`out`／`pid`／`idle_min`／`heartbeat_min`／
    `read_quota`／`refresh`／`platform_name`。"""
    from . import keepwarm_run  # noqa: PLC0415 — keepwarm_run 反向 import 本檔，頂層會成環

    return keepwarm_run.run(sid, transcript, **kw)


class WakeBudget:
    """叫醒預算（REQ-WP-32）：`watch` 的 keepwarm 事件與 `keepwarm` 指令共用同一本保溫帳 `pings`
    與上限 `n*`。`check` 讀（不寫）、`charge` 才記一次叫醒；兩者各自重讀逐字稿與帳，不快取
    （主控在兩次叫醒之間可能說了話，真人提示會讓帳歸零）。"""

    def __init__(self, sid: str, projects_dir=None, env=None) -> None:
        self.sid, self.projects_dir = sid, projects_dir
        self.env = os.environ if env is None else env

    def check(self) -> tuple[str, int, int, int]:
        """`(不掛原因｜"", pings, n*, ctx)`；找不到逐字稿 ⇒ 原因 `no_transcript`。"""
        transcript = find_transcript(self.sid, self.projects_dir)
        if transcript is None:
            return "no_transcript", 0, 0, 0
        scan = roster._scan(Path(transcript), False)
        ctx = scan["ctx_tokens"]
        why = skip_reason(self.sid, self.env, ctx=ctx)
        return (why, load_ledger(self.sid, transcript)["pings"], n_star(ctx, scan.get("model")),
                int(ctx or 0))

    def charge(self, pings: int, ctx: int, star: int, *, plan=None,
               now: float | None = None) -> bool:
        """記一次叫醒（帳上 pings 設為 `pings+1`）；寫不進去／找不到逐字稿 ⇒ `False`。`plan`／`now`
        （叫醒當下補量後的 `Plan` 與時刻，watch 傳入）供 S-25 記相鄰兩次 ping 的實測 Δ。"""
        from . import (
            keepwarm_wake,  # noqa: PLC0415 — keepwarm_wake 不 import 本檔，但保持與 run 同一種 lazy 形態
        )

        transcript = find_transcript(self.sid, self.projects_dir)
        if transcript is None:
            return False
        row = load_ledger(self.sid, transcript)
        last, costs, last_reset = keepwarm_wake.ping_cost(
            self.sid, row, plan, time.time() if now is None else now, transcript=transcript)
        return record_ping(self.sid, pings + 1, ctx, star, human_mark(transcript),
                           work=work_mark(transcript), last=last, costs=costs,
                           last_reset=last_reset)


def cli(argv: list[str]) -> int:
    import argparse  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="sessionctl keepwarm")
    ap.add_argument("--sid")
    ap.add_argument("--min", type=float, help="截止分鐘數（1～生效值，只准下修；<15 出聲；E2E 用）")
    ap.add_argument("--poll-sec", type=float, default=POLL_SECONDS)
    ap.add_argument("--idle-min", type=float,
                    help="最後一段閒置上限分鐘（只准下修，供 E2E 縮時；出廠 IDLE_LIMIT_MIN）")
    ap.add_argument("--heartbeat-min", type=float,
                    help="darwin 心跳間隔分鐘（只准下修，供 E2E 縮時；出廠 MAC_HEARTBEAT_MIN）")
    ap.add_argument("--projects-dir", help="逐字稿根目錄（預設＝Claude home 的 projects；測試用）")
    args = ap.parse_args(argv)
    sid = args.sid or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not sid or not roster._ID_RE.match(sid):
        print("sessionctl keepwarm：缺 --sid（或形態不合），且環境變數 CLAUDE_CODE_SESSION_ID 未設 "
              "⇒ 無法判定要保溫哪個 session", file=sys.stderr)
        return 2
    t_kw = t_kw_minutes()
    if args.min is not None:
        if not 1 <= args.min <= t_kw:
            _warn(f"--min={args.min:g} 不在 1～{t_kw:g}（只准下修）⇒ 沿用 {t_kw:g}")
        else:
            if args.min < FLOOR_MINUTES:
                _warn(f"--min={args.min:g} 低於建議下限 {FLOOR_MINUTES}（只該用於實測）")
            t_kw = args.min
    return run(sid, find_transcript(sid, args.projects_dir), t_kw_min=t_kw, poll_sec=args.poll_sec,
               idle_min=args.idle_min, heartbeat_min=args.heartbeat_min)


# ───────────────────────────────────────────────────────────── watch 額度閂鎖（D14）
RESET_JITTER_SECONDS = 300  # 只准下修；同一 reset 窗的觀測值抖動上界


def _same_reset(a: str, b: str) -> bool:
    """同一 reset 窗＝兩個觀測時刻相差 ≤ `RESET_JITTER_SECONDS`。

    WHY（DEF 立案證據，2026-11-19 主控真機）：端點回的 reset 落在 `…:59:59.99Z` 一帶，取到分鐘時
    在 03:59 與 04:00 之間來回跳；字串相等判準把同一窗當成新窗，watch 重掛又立刻 `quota rc=5`
    （痕跡 `watch_quota_latched` reset=04:00:00 → 閂鎖檔 03:59:00，相隔 6 分鐘）。視窗長度以小時計，
    數分鐘的容差不會把真的新窗誤當舊窗。字面相同即同窗；否則解析失敗 ⇒ 回 False
    （照觸發，PRD 原則 5）。"""
    if a == b:
        return True
    try:
        return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()) \
            <= RESET_JITTER_SECONDS
    except (TypeError, ValueError):
        return False


def latch_path(sid: str) -> Path:
    return endurance_env.trace_dir() / "watch" / f"{sid}.quota.json"


#: 閂鎖檔 schema v3（QVD §3.5 C5；v2.1.28 取代 r9 W11d 的兩序列）：**單一序列**，鍵＝
#: `(acct, ACTION, win)`。舊（v1／v2）檔讀回＝無閂鎖。`keepwarm.SERIES` 退役（兩序列兩句並陳的
#: 形狀正是 E2 自相矛盾的來源）。帳號不同的鍵自然不命中（換帳號＝新序列）。
QUOTA_LATCH_SCHEMA = "autosdd.watch.quota/3"
#: 判決動作的升級序：NODISPATCH＜WAIT_RESET＜PARK＜HALT_WEEKLY（同窗升級才再觸發）。
_ACTION_RANK = {"NODISPATCH": 1, "WAIT_RESET": 2, "PARK": 3, "HALT_WEEKLY": 4}


def _read_latch(path: Path) -> dict:
    """v3 閂鎖列；不存在、舊 schema ⇒ `{}`（視為無閂鎖、不報錯）；壞檔 ⇒ 出聲後 `{}`（照觸發）。"""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(got, dict):
            raise ValueError("結構不符")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _warn(f"額度閂鎖 {path} 讀不動（{type(exc).__name__}: {exc}）⇒ 照觸發")
        return {}
    return got if got.get("schema") == QUOTA_LATCH_SCHEMA else {}


def quota_latch(sid: str, action: str, reset: str, *, acct: str | None = None,
                n: int | None = None) -> bool:
    """`True`＝該觸發（並記入閂鎖）；`False`＝同帳號、同 reset 窗、同動作或更低動作已觸發過。
    動作升級（例 WAIT_RESET→PARK）或 reset 改變（新窗）或帳號改變 ⇒ 再觸發；`n`＝當下在飛代理數：
    已閂鎖後 `n` 比 `n_latched` 大（新派工）⇒ 再觸發一次（REQ-QW-76 沿用）。讀／寫失敗一律照觸發
    並出聲（寧可再吵一次，也不靜默吞掉額度事件；PRD 原則 5）。"""
    path, rank = latch_path(sid), _ACTION_RANK.get(action, 1)
    row = _read_latch(path)
    # 帳號「量不到」(None) 與已知帳號互為相容（DEF-200-663：none↔帳號翻轉不是換帳號，不得重發）；
    # 兩個都已知且不同才是真換帳號。重寫閂鎖時保留已知帳號，翻轉才不會把它洗掉。
    acct_known, row_acct = acct or None, row.get("acct")
    acct_compat = acct_known is None or row_acct is None or acct_known == row_acct
    acct = acct_known or row_acct
    if (acct_compat and row.get("action") in _ACTION_RANK
            and isinstance(row.get("reset"), str) and _same_reset(row["reset"], reset)):
        latched_rank = _ACTION_RANK[row["action"]]
        grown = (isinstance(n, int) and not isinstance(n, bool)
                 and isinstance(row.get("n_latched"), int) and n > row["n_latched"])
        if latched_rank >= rank and not grown:
            if row_acct is None and acct is not None:  # 首次得知帳號：補記，不重發
                try:
                    path.write_text(json.dumps({**row, "acct": acct}), encoding="utf-8",
                                    newline="\n")
                except OSError:
                    pass  # 只是補記帳號；寫不進就維持原閂鎖（下次照樣不重發）
            return False
        if latched_rank > rank:  # 新派工重判：動作不降（閂鎖記該窗最高動作）
            action = row["action"]
    n_known = isinstance(n, int) and not isinstance(n, bool)
    new = {"schema": QUOTA_LATCH_SCHEMA, "sid": sid, "acct": acct or None, "action": action,
           "reset": reset, "n_latched": n if n_known else row.get("n_latched")}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new), encoding="utf-8", newline="\n")
    except OSError as exc:
        _warn(f"額度閂鎖寫不進 {path}（{type(exc).__name__}）⇒ 照觸發")
    return True
