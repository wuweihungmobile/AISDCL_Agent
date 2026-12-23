"""週用量去向小報表（TCS-QuotaWall REQ-QW-96）：本週期各角色×模型的價格加權占比、主控每回合
重讀上下文占比、照目前速度幾天後用完、保留段何時進入。零 token、只讀逐字稿與 `quota_burn.jsonl`。

加權單位＝tier-1 input 單價（USD）×（input＋寫入加權×寫入＋讀價係數×讀取＋5×output）；
價目與係數全取 `lib.claude_price_weights`（唯一的家）。量測探針，不接閘門 rc。
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import quota_reserve

from lib.claude_price_weights import (
    input_usd_per_mtok,
    is_known_model,
    price_tier,
    read_weight,
    write_weight,
)

OUTPUT_WEIGHT = 5.0
STEP = timedelta(hours=1)


def week_position(burn_file: Path, now: datetime) -> tuple[float, datetime] | None:
    """`(週用量 %, 週重置時刻)`＝痕跡裡最後一筆帶週軸且重置未過的讀數；量不到 ⇒ None。"""
    try:
        lines = Path(burn_file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
            reset = datetime.fromisoformat(row["resets_at"]["weekly_all"])
            pct = float(row["pct"]["weekly_all"])
            if datetime.fromisoformat(row["ts"]) > now:
                continue  # --now 重放：只用當時已經有的讀數
        except (ValueError, KeyError, TypeError):
            continue
        return (pct, reset) if reset > now else None
    return None


def spend_rows(base: Path, since: datetime, now: datetime) -> tuple[Counter, float, int]:
    """`({(角色, 模型): 加權}, 主控讀取加權, 未知價呼叫數)`；以 (message.id, requestId) 去重。"""
    spent: Counter = Counter()
    reread, unknown, seen = 0.0, 0, set()
    paths = [*base.glob("*.jsonl"), *base.glob("*/subagents/*.jsonl")]
    for path in paths:
        if path.stat().st_mtime < since.timestamp():
            continue
        role = "子代理" if "subagents" in path.parts else "主控"
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"usage"' not in line:
                    continue
                try:
                    row = json.loads(line)
                    usage = row["message"]["usage"]
                    at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                model = str(row["message"].get("model") or "")
                key = (row["message"].get("id"), row.get("requestId"))
                if at < since or at > now or key in seen or model.startswith("<"):
                    continue
                seen.add(key)
                price = input_usd_per_mtok(model)
                if not price:
                    unknown += 1
                    continue
                created = usage.get("cache_creation") or {}
                one_hour = int(created.get("ephemeral_1h_input_tokens") or 0)
                five_min = int(created.get("ephemeral_5m_input_tokens") or 0)
                if not (one_hour or five_min):
                    five_min = int(usage.get("cache_creation_input_tokens") or 0)
                read = int(usage.get("cache_read_input_tokens") or 0)
                plain = int(usage.get("input_tokens") or 0)
                ctx = plain + read + one_hour + five_min
                tier = price_tier(model, ctx)
                read_cost = price * read_weight(model, ctx) * read / 1e6
                cost = read_cost + price * (
                    plain * tier + write_weight(model, ctx, "5m") * five_min
                    + write_weight(model, ctx, "1h") * one_hour
                    + OUTPUT_WEIGHT * tier * int(usage.get("output_tokens") or 0)) / 1e6
                spent[(role, model)] += cost
                if role == "主控":
                    reread += read_cost
    return spent, reread, unknown


def forecast(pct: float, reset: datetime, now: datetime, per_hour: float, halt: float,
             cfg: tuple[float, float]) -> tuple[datetime | None, datetime | None]:
    """以本週平均燒速推算 `(自主工作進保留段時刻, 用到 halt 時刻)`；重置前到不了＝None。"""
    held_at, at, used = None, now, pct
    while at < reset and per_hour > 0:
        if held_at is None and quota_reserve.evaluate(used, reset, at, halt, *cfg):
            held_at = at
        if used >= halt:
            return held_at, at
        at, used = at + STEP, used + per_hour
    return held_at, None


def run(base: Path, burn_file: Path, now: datetime, halt: float, env) -> int:
    position = week_position(burn_file, now)
    if position is None:
        print(f"週用量去向：量不到本週週軸讀數（{burn_file}）——先跑一次 --pace 再量")
        return 1
    pct, reset = position
    since = reset - timedelta(days=7)
    spent, reread, unknown = spend_rows(base, since, now)
    total = sum(spent.values())
    print(f"週用量去向（本週期 {since.astimezone():%m-%d %H:%M} 起，重置 "
          f"{reset.astimezone():%m-%d %H:%M}；目前 {pct:.0f}%）")
    for (role, model), cost in spent.most_common():
        print(f"  {role:<4} {model:<28} {100 * cost / total:5.1f}%")
    if total:
        print(f"  主控每回合重讀上下文：占全部 {100 * reread / total:.1f}%")
    if unknown:
        print(f"  未列入（模型無價目）：{unknown} 次呼叫——補 claude_price_weights")
    missing = sorted({model for _role, model in spent if not is_known_model(model)})
    if missing:
        print(f"  ⚠️ 待辦：係數表未列 {'、'.join(missing)}（讀價暫取 0.1）——補 claude_price_weights")
    hours = (now - since).total_seconds() / 3600.0
    per_hour = pct / hours if hours > 0 else 0.0
    held, empty = forecast(pct, reset, now, per_hour, halt, quota_reserve.config(env))
    text = lambda t: "重置前不會" if t is None else f"{t.astimezone():%m-%d %H:%M}"  # noqa: E731
    left = None if per_hour <= 0 else (halt - pct) / per_hour / 24.0
    print(f"  本週平均燒速 {per_hour * 24:.1f}pp／天；照此速度"
          f"{'用不完' if left is None else f' {left:.1f} 天後用到 {halt:.0f}%'}"
          f"（{text(empty)}）")
    print(f"  自主工作進保留段：{text(held)}")
    return 0


def cli(base: Path, burn_file, now_text: str | None) -> int:
    """`waste_census.py --weekly-spend`：政策與環境一律經 `policy_env()`。"""
    import quota_gate  # noqa: PLC0415 — lazy
    import quota_policy  # noqa: PLC0415

    now = datetime.fromisoformat(now_text) if now_text else datetime.now().astimezone()
    halt = quota_policy.load_policy(quota_gate.policy_env())[0].halt_pct
    return run(base, Path(burn_file), now, halt, quota_gate.policy_env())
