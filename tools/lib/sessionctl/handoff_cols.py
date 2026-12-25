"""交接包機械層第 14～17 欄（AutoSwitch AS-3a／REQ-AS-11；ADR §2.20.1 D5 的 N4／N5／N7／N14）

14 未推提交與 CI、15 背景 shell 與輸出檔、16 環境綁定、17 K=1 待決。純事實擷取、零 token、唯讀；
取不到寫「量不到：<原因>」。git 一律經呼叫端注入的 `git(*args) -> (非空行 | None, 原因)`（沿用
`handoff_build.git_lines` 的縫，本檔不另開外部指令出口）。

第 14 欄首行 `- 未推提交：N 筆` 與第 17 欄 `待決卡號：<id>` 是 `handoff_check` 的解析錨點，
改字樣要連它一起改。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import handoff_pad, hold

LIST_MAX = 20
SDD_KEYS = ("SDD_ACTIVE_VERSION", "SDD_STATE_DIR", "SDD_PROJECT")
_SECRETISH = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)
CARD_RE = re.compile(r"\[([A-Z]{2,6}-[A-Z]{2,4}-\d{1,5})\]")
NO_UNPUSHED = "無未推提交"


def _unknown(why: str) -> str:
    return f"量不到：{why}"


def no_merged(git) -> str:
    """`git branch --no-merged` 一行（N6：代理分支未合）。"""
    rows, why = git("branch", "--no-merged")
    if rows is None:
        return f"- 未合併分支（git branch --no-merged）：{_unknown(why)}"
    names = [r.strip().lstrip("*+ ") for r in rows]
    return "- 未合併分支（git branch --no-merged）：" + (
        "、".join(names[:LIST_MAX]) + (f"…共 {len(names)} 支" if len(names) > LIST_MAX else "")
        if names else "無")


def col14(git) -> str:
    """未推提交清單＋origin CI 狀態。CI 只能問伺服器、交接時不外呼 gh：誠實寫量不到並指路。"""
    rows, why = git("log", "@{u}..HEAD", "--oneline")
    if rows is None:
        head = f"- 未推提交：{_unknown(why or '無上游')}"
    elif not rows:
        head = f"- {NO_UNPUSHED}（領先上游 0）"
    else:
        shown = [f"  - {r}" for r in rows[:LIST_MAX]]
        cut = [f"  - …另 {len(rows) - LIST_MAX} 筆"] if len(rows) > LIST_MAX else []
        title = f"- 未推提交：{len(rows)} 筆（`git log @{{u}}..HEAD --oneline`）"
        head = "\n".join([title, *shown, *cut])
    ci = ("- origin CI 狀態：" + _unknown("交接時不外呼 gh；新 session 以 "
                                       "`python tools/ci_wait.py --commit <完整 SHA>` 重查"))
    return f"{head}\n{ci}"


def _pad_dir(sid: str, temp_root: Path | None, transcript: Path | None) -> Path | None:
    declared = handoff_pad.env_scratchpad(handoff_pad.transcript_for(sid, transcript))
    if declared is not None and declared.is_dir():
        return declared
    import tempfile  # noqa: PLC0415

    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    try:
        return next(iter(sorted(root.glob(f"claude/*/{sid}/scratchpad"))), None)
    except OSError:
        return None


def col15(sid: str, temp_root: Path | None, transcript: Path | None) -> str:
    """背景 shell 輸出檔：scratchpad 同層 `tasks/*.output`（含已結束者；是否仍在跑只有 Stop payload
    的 `background_tasks` 看得到，交接時量不到，所以只列檔、不判活）。"""
    pad = _pad_dir(sid, temp_root, transcript)
    if pad is None:
        return _unknown("scratchpad 解析不到，無從定位 tasks 目錄")
    tasks = pad.parent / "tasks"
    try:
        files = sorted((p for p in tasks.glob("*.output") if p.is_file()),
                       key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    except OSError as exc:
        return _unknown(f"{tasks} 讀不動（{type(exc).__name__}）")
    if not files:
        return f"無（{tasks} 沒有 *.output）"
    rows = []
    for path in files[:LIST_MAX]:
        st = path.stat()
        at = datetime.fromtimestamp(st.st_mtime).astimezone().strftime("%m-%d %H:%M:%S")
        rows.append(f"- {path}（{st.st_size} bytes，修改 {at}）")
    more = [f"…另 {len(files) - LIST_MAX} 個"] if len(files) > LIST_MAX else []
    note = "（含已結束者；仍在跑與否交接時量不到，接手先 TaskList／TaskStop 現查）"
    return "\n".join([*rows, *more, note])


def _guard(label: str, fn) -> str:
    try:
        return f"- {label}：{fn()}"
    except Exception as exc:  # noqa: BLE001 — 單項取不到不拖垮整欄
        return f"- {label}：{_unknown(f'{type(exc).__name__}: {exc}')}"


def col16(env, sid: str, now: datetime) -> str:
    """環境綁定（新 session 不繼承）：SDD 三件組、`AUTOSDD_*` 覆寫、rush／hold／park／保溫。"""
    sdd = "、".join(f"{k}={env.get(k) or '未設'}" for k in SDD_KEYS)
    over = sorted(f"{k}={str(v)[:60]}" for k, v in dict(env).items()
                  if str(k).startswith("AUTOSDD_") and not _SECRETISH.search(str(k)))

    def rush() -> str:
        import quota_rush  # noqa: PLC0415 — lazy

        return (quota_rush.status_text(now, env).splitlines() or ["（無輸出）"])[0]

    def holding() -> str:
        row = hold._load(hold.state_path(sid)) if sid else None  # noqa: SLF001
        return f"on since={row['since']} why={row.get('why')}" if row else "off"

    def parked() -> str:
        from . import park  # noqa: PLC0415

        mark = park.read_marker(sid) if sid else None
        return f"status={mark.get('status')}" if isinstance(mark, dict) else "無標記"

    def warm() -> str:
        from . import keepwarm_ledger  # noqa: PLC0415

        return f"pings={keepwarm_ledger.read_ledger(sid).get('pings', 0)}" if sid else "（無 sid）"

    return "\n".join([
        f"- SDD 三件組：{sdd}",
        "- AUTOSDD_* 覆寫：" + ("；".join(over) if over else "無覆寫"),
        _guard("rush 趕工戳記", rush), _guard("hold", holding),
        _guard("park 標記", parked), _guard("保溫帳", warm)])


def k1_cards(transcript: Path | None) -> list[str] | None:
    """K=1 待決卡號（主控最後一則含核心區標記的文字、其後無真人提示）；無待決＝`[]`、讀不到＝None。
    卡號取自卡面首行 `[PROP-SI-007]` 形態；有待決卻解析不到卡號 ⇒ `["（卡號解析不到）"]`。"""
    if transcript is None or not Path(transcript).is_file():
        return None
    try:
        if not hold.k1_pending(transcript):
            return []
        last = ""
        with Path(transcript).open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if hold.K1_MARKER not in line or '"assistant"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                main = isinstance(rec, dict) and rec.get("type") == "assistant"
                if main and not rec.get("isSidechain"):
                    last = hold._text_of(rec)  # noqa: SLF001
        ids = list(dict.fromkeys(CARD_RE.findall(last.split(hold.K1_MARKER)[0])))
        return ids or ["（卡號解析不到）"]
    except OSError:
        return None


def col17(transcript: Path | None) -> str:
    cards = k1_cards(transcript)
    if cards is None:
        return _unknown("逐字稿讀不到，無法判斷 K=1 待決")
    if not cards:
        return "無"
    return ("有 K=1 待決（DEC 只認掌舵者在本視窗親打；轉走即失效）：\n"
            + "\n".join(f"- 待決卡號：{c}" for c in cards))
