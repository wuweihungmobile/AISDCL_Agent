"""讀取溢價 A 的增量累積器（ADR-XPLAT-004 §2.20.1 D1；TCS-AutoSwitch REQ-AS-01）。

WHY：邊界成本換手（C 列）要回答「這個 session 因為上下文偏大，已經多付了多少讀取費」。
`A = Σ rc_i·max(0, c_i − B)`：每一個主控回合 i，超出新 session 穩態 B 的那一段上下文，在快取熱時
每次請求仍要付一次讀價 `rc_i＝costmodel.read_weight(model_i, c_i)`（Opus／Sonnet 5.5＝0.05）。
A 累計到 `R = F·(1+q_b)` 才到期——大但很快結束的 session 累積不到 A。

口徑（與 `wastecensus/reader.py::read_thread` 的主控回合同一定義，但本檔自帶一份、不 import
量測套件：判準模組不依賴量測模組）：只算主控執行緒（`isSidechain` 不算）、合成額度訊息
（model＝`<synthetic>`）不算、同一 `message.id` 的多列串流只算一次（取 usage 各欄最大值）；
回合上下文 `c = input + cache_creation + cache_read`。

epoch（A 的歸零點）：session 開始、`compact_boundary`、`c_i < 0.6·c_{i−1}`（壓縮的另一種形狀；
第 i 回合屬於新 epoch）。換手後的新 session 是另一支逐字稿、自己從 0 開始。

增量：狀態檔 `trace_dir()/switch/<sid>.premium.json` 記 `offset`（已消化的位元組）、已提交的 `A`、
`prev`（前一個已提交回合的上下文）、`epoch`、尚未提交的最後一個回合（`pend_*`；同 id 的後續列還會
把它的 usage 推大，所以它在下一個不同 id 出現前不提交）、最近見過的 id。只讀新增位元組；
**全量＝從 offset 0 起跑同一條增量路徑**，所以增量與全量逐位相同（浮點加法順序相同）。
狀態檔壞掉／B 改了／逐字稿變短 ⇒ 丟棄、全掃；寫不進去 ⇒ 每次全掃、結果不變。
逐字稿讀不到 ⇒ `None`（呼叫端據此讓 C 列不評，偏續跑）。
"""
from __future__ import annotations

import json
from pathlib import Path

import endurance_env

from . import costmodel

STATE_VERSION = 2       # v2：讀價改逐呼叫依模型（`costmodel.read_weight`）；舊版累積值不得混加
COMPACT_RATIO = 0.6     # c_i < 0.6·c_{i−1} ⇒ 新 epoch
SEEN_KEEP = 256         # 記住最近這麼多個已提交 id，擋非相鄰的重複列
SYNTHETIC_MODEL = "<synthetic>"


def state_path(sid: str, base: Path | None = None) -> Path:
    return (base or endurance_env.trace_dir() / "switch") / f"{sid}.premium.json"


def _fresh(steady: float) -> dict:
    return {"v": STATE_VERSION, "offset": 0, "A": 0.0, "prev": None, "epoch": 0, "B": steady,
            "pend_id": None, "pend_ctx": 0, "pend_model": None, "seen": [], "n": 0}


def _usable(st: object, steady: float, size: int) -> bool:
    return (isinstance(st, dict) and st.get("v") == STATE_VERSION and st.get("B") == steady
            and isinstance(st.get("offset"), int) and 0 <= st["offset"] <= size
            and isinstance(st.get("A"), (int, float)) and isinstance(st.get("seen"), list)
            and isinstance(st.get("pend_ctx"), int) and isinstance(st.get("n"), int))


def _ctx(use: dict) -> int:
    return sum(v for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
               if type(v := use.get(k)) is int)


def _step(a: float, prev: int | None, epoch: int, c: int, steady: float, model=None):
    """提交一個回合：回 `(A, prev, epoch)`（純函式；`value` 也用它預覽尚未提交的回合）。
    讀價逐呼叫取 `costmodel.read_weight(model, c)`（單一家；Opus／Sonnet 5.5＝0.05）。"""
    if prev is not None and c < COMPACT_RATIO * prev:
        a, epoch = 0.0, epoch + 1
    return a + costmodel.read_weight(model, c) * max(0.0, c - steady), c, epoch


def _commit(st: dict) -> None:
    if st["pend_id"] is None:
        return
    st["A"], st["prev"], st["epoch"] = _step(st["A"], st["prev"], st["epoch"], st["pend_ctx"],
                                             st["B"], st.get("pend_model"))
    st["seen"] = [*st["seen"], st["pend_id"]][-SEEN_KEEP:]
    st["pend_id"], st["pend_ctx"], st["pend_model"] = None, 0, None


def _feed(st: dict, rec: dict) -> None:
    kind = rec.get("type")
    if kind == "system" and rec.get("subtype") == "compact_boundary":
        _commit(st)
        st["A"], st["prev"], st["epoch"] = 0.0, None, st["epoch"] + 1
        return
    msg = rec.get("message")
    if kind != "assistant" or rec.get("isSidechain") is True or not isinstance(msg, dict):
        return
    if msg.get("model") == SYNTHETIC_MODEL or not isinstance(msg.get("usage"), dict):
        return
    mid = msg.get("id")
    if not isinstance(mid, str) or not mid:
        st["n"] += 1
        mid = f"noid-{st['n']}"  # 無 id 的列各算一個回合（同 reader 的 `noid-<序>`）
    ctx = _ctx(msg["usage"])
    if mid == st["pend_id"]:
        st["pend_ctx"] = max(st["pend_ctx"], ctx)
    elif mid not in st["seen"]:
        _commit(st)
        st["pend_id"], st["pend_ctx"], st["pend_model"] = mid, ctx, msg.get("model")


def _consume(st: dict, raw: bytes) -> None:
    """消化 `raw`（從 `st['offset']` 起的新增位元組）；只吃完整行，末行沒有換行但能解析也吃。"""
    consumed = 0
    for line in raw.split(b"\n"):
        end = consumed + len(line) + 1
        tail = end > len(raw)  # 最後一段（沒有以換行結尾）
        if line.strip():
            try:
                rec = json.loads(line.decode("utf-8", errors="replace"))
            except ValueError:
                if tail:
                    break  # 寫到一半的行：留給下次
                consumed = end
                continue
            if isinstance(rec, dict):
                _feed(st, rec)
        consumed = len(raw) if tail else end
    st["offset"] += consumed


def value(st: dict) -> float:
    """目前的 A（含尚未提交的最後一個回合；不改 `st`）。"""
    if st["pend_id"] is None:
        return float(st["A"])
    return float(_step(st["A"], st["prev"], st["epoch"], st["pend_ctx"], st["B"],
                       st.get("pend_model"))[0])


def accumulate(transcript, sid: str, env=None, base: Path | None = None) -> float | None:
    """本 session 當前 epoch 的 A；逐字稿讀不到 ⇒ `None`。"""
    return (snapshot(transcript, sid, env, base) or {}).get("A")


def snapshot(transcript, sid: str, env=None, base: Path | None = None) -> dict | None:
    """`{"A", "epoch", "prev", "offset"}`（增量；狀態壞／B 改了／變短 ⇒ 全掃）；讀不到＝`None`。"""
    if transcript is None:
        return None
    path = Path(transcript)
    steady = costmodel.steady_ctx(env)
    try:
        size = path.stat().st_size
        path_state = state_path(sid, base)
        try:
            st = json.loads(path_state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = None
        if not _usable(st, steady, size):
            st = _fresh(steady)
        with path.open("rb") as handle:
            handle.seek(st["offset"])
            _consume(st, handle.read())
    except OSError:
        return None
    try:
        path_state.parent.mkdir(parents=True, exist_ok=True)
        path_state.write_text(json.dumps(st), encoding="utf-8", newline="\n")
    except OSError:
        pass  # 寫不進去：下次全掃，結果相同
    return {"A": value(st), "epoch": st["epoch"], "prev": st["prev"], "offset": st["offset"]}
