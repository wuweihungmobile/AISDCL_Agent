#!/usr/bin/env python
"""Perf regression checker — annotation + PR comment 雙通道告警（ADR-SD08-003 §2.5）。

判定規則（ADR-SD08-003 §2.4）：
  - p95 增量 < 10%   : 🟢 通過（無動作）
  - 10% ≤ 增量 < 15% : 🟡 警告（`::warning::` annotation；非阻塞）
  - p95 增量 ≥ 15%   : 🔴 阻塞（`::error::` annotation + PR comment + exit=1）

輸入：
  perf_results.json   — pytest-benchmark / measure() 輸出（場景 → p95_ms）
  .perf_baseline.toml — 鎖定 baseline（場景 → p95_ms）

輸出：
  stdout              — 人類可讀表格
  GitHub annotation   — ::warning:: / ::error::（CI 解析）
  PR comment markdown — 寫 perf_regression_comment.md（gh pr comment -F 使用）

退出碼（SD_09 W3 Round 2 audit P0-6 三態修復）：
  0 = 全綠
  1 = 至少一個 🔴 阻塞 或 baseline 不存在
  2 = 至少一個 🟡 警告（含 BLOCK→WARN 退化），或有場景沒有被判定（跨環境／無基線）
      — 讓上游 ps1 summary 顯示 perf=2 區分真綠

CI 的硬擋不在本工具：見 tools/perf_ab_gate.py（同機 A/B，ADR-SD08-003 §2.8）。
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(PROJECT_ROOT.parent / "tools" / "lib"))
sys.path.insert(0, str(PROJECT_ROOT / "tools"))
from perf_host_load import BUSY_KEY, loaded  # noqa: E402
from platform_utils import (  # noqa: E402
    init_utf8_streams as _init_utf8_streams,  # type: ignore[import-not-found]
)

WARN_THRESHOLD = 0.10  # 10% — 觸發 ::warning::
BLOCK_THRESHOLD = 0.15  # 15% — 觸發 ::error:: + block

# SD_09 W3 Round 52 — sub-ms jitter 絕對下限
# （解 token_halt_roundtrip baseline samples=7 deadlock）。
# 亞毫秒場景（如 token_halt_roundtrip ~0.5ms）相對門檻 15% 僅 ~0.07ms 絕對窗，遠小於自然
# 量測 jitter（~0.3ms）→ current 一跳高即觸 WARN 且 baseline 永遠卡 samples=7 無法 re-lock。
# 修法：|current - baseline| < 此值視為量測噪音（green）；真實 regression（abs >> floor，
# 如 0.5→5ms）仍照常攔截。取代 R31 P2-R31-2 純標籤路線（已證會造成 perf_baseline_lock deadlock）。
# 與 tools/perf_baseline_lock.py:SUBMS_JITTER_FLOOR_MS 同步（≤ 1 處）。
SUBMS_JITTER_FLOOR_MS = 0.5

# SD_09 W0 二次 audit P1-F：baseline sample size 不足提示閾值
# SD_09 W2 audit P2-AUDIT-30：SSOT 對齊 ADR-SD08-003 v1.1 §2.6
# **不從 autoclaude.utils.perf_baseline import**：該 package __init__ 會鏈式 import
# logger/notifier，在 subprocess 內污染 stdout 編碼（contract test 用 cp950 解碼會 crash）。
# 同步責任：autoclaude/utils/perf_baseline.py:MIN_RUNS 變更時需手動同步此值（≤ 1 處）。
MIN_BASELINE_SAMPLES = 20  # ADR-SD08-003 v1.1; sync with autoclaude.utils.perf_baseline.MIN_RUNS


def load_baseline(path: Path) -> dict[str, dict]:
    """讀 .perf_baseline.toml；不存在則回空 dict。"""
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def load_results(path: Path) -> dict[str, float]:
    """讀 perf_results.json；格式：{scenario: p95_ms}。

    亦支援 pytest-benchmark 風格 {"benchmarks": [{"name": ..., "stats": {"mean":...}}]}
    """
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "benchmarks" in raw:
        out: dict[str, float] = {}
        for b in raw.get("benchmarks", []):
            name = b.get("name", "")
            stats = b.get("stats", {})
            # benchmark mean 秒 → ms
            p95 = stats.get("mean", 0) * 1000.0
            out[name] = float(p95)
        return out
    if isinstance(raw, dict):
        # 支援兩種格式：
        # 格式 A: {scenario: p95_ms}  — 數字值
        # 格式 B: {scenario: {p95_ms: ..., p50_ms: ...}}  — write_perf_results() 輸出的巢狀 dict
        result: dict[str, float] = {}
        for k, v in raw.items():
            if isinstance(v, (int, float)):
                result[k] = float(v)
            elif isinstance(v, dict) and "p95_ms" in v:
                result[k] = float(v["p95_ms"])
        return result
    return {}


def load_results_environment(path: Path) -> dict[str, str]:
    """讀 perf_results.json 各 scenario 的 environment（ADR-SD08-003 §2.7 / DEF-200-298）。

    僅格式 B（write_perf_results() 輸出的巢狀 dict）帶 `environment` 欄位；
    格式 A（純數字）與 pytest-benchmark 格式無此 provenance，回空。
    """
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        if isinstance(v, dict) and v.get("environment"):
            out[k] = str(v["environment"])
    return out


def load_results_busy(path: Path) -> dict[str, float]:
    """各場景量測當下的整機占用（OI-20261225-003；沒量到的場景不在表內）。"""
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    return {k: v[BUSY_KEY] for k, v in raw.items()
            if isinstance(v, dict) and isinstance(v.get(BUSY_KEY), (int, float))}


def classify(delta_pct: float) -> str:
    """0~1 增量百分比（0.15 = +15%）→ 等級 green / warn / block。"""
    if delta_pct < WARN_THRESHOLD:
        return "green"
    if delta_pct < BLOCK_THRESHOLD:
        return "warn"
    return "block"


def emit_annotation(level: str, scenario: str, baseline: float, current: float, pct: float) -> None:
    """寫 GitHub Actions annotation（stdout，CI runner 解析）。

    SD_09 W3 Round 31 audit P2-R31-2：WARN 訊息若亞毫秒 jitter（|baseline - current| < 1.0 ms）
    末段附 `(sub-ms jitter range)` 標籤，標示為採樣噪音而非真實 regression。
    不改判定邏輯 / 不改門檻，僅標籤輔助人類判讀（如 R30 token_halt_roundtrip 0.5→1.0ms +104.5%）。
    """
    sign = "::warning::" if level == "warn" else "::error::"
    title = "Perf Regression" if level == "block" else "Perf Warning"
    suffix = ""
    if level == "warn" and abs(baseline - current) < 1.0:
        suffix = " (sub-ms jitter range)"
    print(
        f"{sign} title={title}::"
        f"scenario={scenario} baseline_p95={baseline:.1f}ms "
        f"current_p95={current:.1f}ms delta=+{pct * 100:.1f}%{suffix}"
    )


def build_pr_comment(rows: list[dict]) -> str:
    """產出 PR comment markdown（ADR-SD08-003 §2.5 範本）。"""
    lines = ["## ⚠️ Perf Regression Alert (ADR-SD08-003)", ""]
    lines.append("| 場景 | Baseline p95 | Current p95 | 增量 | 狀態 |")
    lines.append("|------|--------------|-------------|------|------|")
    for r in rows:
        if r.get("advisory"):
            computed_label = {"green": "PASS", "warn": "WARN", "block": "BLOCK"}[r["level"]]
            emoji = f"🔵 建議（跨環境，照算={computed_label}）"
        else:
            emoji = {
                "green": "🟢 通過",
                "warn": "🟡 警告",
                "block": "🔴 阻塞",
            }[r["level"]]
        lines.append(
            f"| {r['scenario']} | {r['baseline_ms']:.1f} ms | "
            f"{r['current_ms']:.1f} ms | +{r['delta_pct'] * 100:.1f}% | {emoji} |"
        )
    lines.append("")
    lines.append("**Policy**: ADR-SD08-003 §2.4 — p95 增量 ≥ 15% 阻塞 merge；10–15% 警告。")
    lines.append("")
    lines.append(
        "**Note (SD_09 W0 二次 audit P1-F)**: baseline samples 若 < "
        f"{MIN_BASELINE_SAMPLES} 統計噪音偏高；建議拉高 baseline 取樣數降低偽陽率。"
    )
    return "\n".join(lines) + "\n"


#: 同一場景連續幾晚「無法比較」就判紅（OI-20261225-003）：一直量不到等於沒有守門，不能安靜。
UNMEASURED_NIGHTS_LIMIT = 3


def unmeasured_streak(path: Path, rows: list[dict], today: str) -> list[str]:
    """按場景累計「無法比較」的晚數（同一天重跑只算一晚、量到一次歸零），回達上限者。"""
    stale: list[str] = []
    try:
        data = dict(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError, TypeError) as exc:  # 壞掉就不知道量不到幾晚了：判紅，不安靜重算
        data = {}
        stale.append(f"連續紀錄 {path.name} 讀不懂（{type(exc).__name__}），晚數從頭算")
    for row in rows:
        name = row["scenario"]
        if not row["advisory"]:
            data.pop(name, None)
            continue
        nights, last = data.get(name, (0, ""))
        if last != today:
            nights, last = nights + 1, today
        data[name] = [nights, last]
        if nights >= UNMEASURED_NIGHTS_LIMIT:
            stale.append(f"{name} 已連續 {nights} 晚")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")
    return stale


def check(
    results_path: Path,
    baseline_path: Path,
    *,
    comment_out: Path | None = None,
    streak_path: Path | None = None,
    today: str | None = None,
) -> int:
    baseline_data = load_baseline(baseline_path)
    results = load_results(results_path)
    results_env = load_results_environment(results_path)
    results_busy = load_results_busy(results_path)

    if not baseline_data:
        print(f"::error::baseline 不存在或為空：{baseline_path}", flush=True)
        print(
            "Hint: 首次跑請執行 `python tools/perf_baseline_lock.py --init` "
            "或手動寫入 .perf_baseline.toml"
        )
        return 1

    if not results:
        print(f"::error::perf_results 為空：{results_path}", flush=True)
        return 1

    rows: list[dict] = []
    block_count = 0
    warn_count = 0
    advisory_count = 0
    for scenario, current_p95 in sorted(results.items()):
        section = baseline_data.get(scenario)
        if not section:
            print(f"::warning::scenario={scenario} 無 baseline section，跳過")
            continue
        baseline_p95 = float(section.get("p95_ms", 0))
        if baseline_p95 <= 0:
            print(f"::warning::scenario={scenario} baseline.p95_ms 異常 ({baseline_p95})")
            continue
        # SD_09 W0 二次 audit P1-F + W0 audit-#NEW：baseline samples < MIN 視為「統計噪音風險高」
        # 提示但不阻塞；長期應於 ADR-SD08-003 鎖入 samples ≥ 20 才能寫 baseline。
        baseline_samples = int(section.get("samples", 0) or 0)
        undersampled = baseline_samples < MIN_BASELINE_SAMPLES
        if undersampled:
            print(
                f"::warning::scenario={scenario} baseline samples={baseline_samples} "
                f"<{MIN_BASELINE_SAMPLES} (statistical noise high; not blocking)"
            )
        delta_pct = (current_p95 - baseline_p95) / baseline_p95
        abs_delta = abs(current_p95 - baseline_p95)
        # SD_09 W3 Round 52 修復（sub-ms jitter deadlock）：絕對差 < SUBMS_JITTER_FLOOR_MS
        # 視為量測噪音（green），不論相對 % 多大。亞毫秒場景（token_halt_roundtrip ~0.5ms）
        # 的 +59% 實為 0.3ms 絕對 jitter，非真實 regression。真實 regression（abs >> floor）仍攔截。
        if abs_delta < SUBMS_JITTER_FLOOR_MS:
            level = "green"
            print(
                f"::notice::scenario={scenario} sub-ms jitter abs_delta={abs_delta:.3f}ms "
                f"<{SUBMS_JITTER_FLOOR_MS}ms → PASS (delta=+{delta_pct * 100:.1f}% on sub-ms "
                "baseline; supersedes R31 P2-R31-2 label-only)"
            )
        else:
            level = classify(delta_pct)
            # SD_09 W0 P0-AUDIT-perf-followup 修復：語意一致性 —
            #   warning 已印「not blocking」但原邏輯仍 BLOCK → 退化為 WARN 對齊宣告意圖。
            #   long-term：等 baseline_lock 累積 7 次 samples=20 後自動切回嚴格 BLOCK。
            if undersampled and level == "block":
                print(
                    f"::notice::scenario={scenario} BLOCK→WARN downgrade "
                    f"due to undersampled baseline "
                    f"(samples={baseline_samples} <{MIN_BASELINE_SAMPLES})"
                )
                level = "warn"

        # ADR-SD08-003 §2.7 / DEF-200-298：baseline 與 current 環境 provenance 比對。
        baseline_env = section.get("environment") if isinstance(section, dict) else None
        current_env = results_env.get(scenario)
        cross_environment = bool(baseline_env and current_env and baseline_env != current_env)
        if not baseline_env or not current_env:
            print(
                f"::notice::scenario={scenario} environment provenance missing "
                f"(baseline={baseline_env or 'unknown'} current={current_env or 'unknown'}); "
                "using strict comparison"
            )

        advisory = False
        busy = results_busy.get(scenario)
        if level != "green" and loaded(busy):
            # 機器被別人占住時的超標沒有鑑別力（OI-20261225-003）：無法比較，不是通過也不是紅
            advisory = True
            advisory_count += 1
            print(
                f"::warning::title=Perf Incomparable::scenario={scenario} host_busy={busy:.0%} "
                f"baseline_p95={baseline_p95:.1f}ms current_p95={current_p95:.1f}ms "
                f"delta=+{delta_pct * 100:.1f}% — 量測時整機忙碌，無法比較（閒置時重量）"
            )
        elif cross_environment:
            # 跨環境比對缺鑑別力（DEF-200-298 / 四方審查 T1 blocking 修復）：等級照算
            # （green/warn/block）保留供人類參考，不計入 block_count／warn_count；沒有判定
            # 就不是通過，故 rc=2 而非 0（OI-20261224-011）。
            # annotation 強度依「照算等級」分流，而非一律降級：
            # 照算 green → ::notice::（人類參考）；照算 warn/block → ::warning::（提醒但不阻塞）。
            advisory = True
            advisory_count += 1
            computed_label = {"green": "PASS", "warn": "WARN", "block": "BLOCK"}[level]
            if level == "green":
                print(
                    f"::notice::scenario={scenario} cross-environment advisory "
                    f"(baseline={baseline_env} current={current_env}) level={computed_label}"
                )
            else:
                print(
                    f"::warning::title=Perf Advisory::scenario={scenario} "
                    f"baseline_p95={baseline_p95:.1f}ms current_p95={current_p95:.1f}ms "
                    f"delta=+{delta_pct * 100:.1f}% cross-environment advisory "
                    f"(baseline={baseline_env} current={current_env}) level={computed_label}"
                )
        elif level == "warn":
            warn_count += 1
            emit_annotation("warn", scenario, baseline_p95, current_p95, delta_pct)
        elif level == "block":
            block_count += 1
            emit_annotation("block", scenario, baseline_p95, current_p95, delta_pct)

        rows.append(
            {
                "scenario": scenario,
                "baseline_ms": baseline_p95,
                "current_ms": current_p95,
                "delta_pct": delta_pct,
                "level": level,
                "advisory": advisory,
            }
        )

    # 人類可讀輸出（advisory 場景標 [ADVISORY:PASS|WARN|BLOCK]，照算等級照實顯示）
    print("\n[perf_regression_check] 比對結果：")
    for r in rows:
        computed_label = {"green": "PASS", "warn": "WARN", "block": "BLOCK"}[r["level"]]
        label = f"ADVISORY:{computed_label}" if r["advisory"] else computed_label
        print(
            f"  [{label}] {r['scenario']}: "
            f"{r['baseline_ms']:.1f}ms → {r['current_ms']:.1f}ms (+{r['delta_pct'] * 100:.1f}%)"
        )

    # 寫 PR comment（若有阻塞／警告／跨環境 advisory）
    if comment_out and (block_count + warn_count + advisory_count) > 0:
        comment_out.write_text(build_pr_comment(rows), encoding="utf-8")
        print(f"\nPR comment markdown 已寫入：{comment_out}")

    green = len(rows) - warn_count - block_count - advisory_count
    unjudged = advisory_count + len(results) - len(rows)
    if unjudged:
        print(f"::notice::{unjudged} 個場景沒有被判定（跨環境或無基線）——不是通過")
    print(
        f"\nTotal: green={green} warn={warn_count} block={block_count} advisory={advisory_count}"
    )
    # SD_09 W3 Round 2 audit P0-6 修復（三態）：
    #   0=全綠 / 2=有 WARN（含 undersampled BLOCK→WARN 退化）或有未判定 / 1=有 BLOCK
    # 讓 ps1 summary 區分「綠」與「觀察期等待」— 不再用單 rc 0 蓋過真實 WARN 信號
    stale = []
    if streak_path:
        stale = unmeasured_streak(streak_path, rows, today or date.today().isoformat())
    if stale:
        print(f"::error::守門已連續 {UNMEASURED_NIGHTS_LIMIT} 晚量不到（或紀錄壞掉）："
              f"{'；'.join(stale)}"
              "（找閒置時段重量，或依環境重建基線）")
    if block_count > 0 or stale:
        return 1
    if warn_count > 0 or unjudged > 0:
        return 2
    return 0


def main() -> int:
    # DEF-82-001/DEF-101-070 家族慣例：報表含中文/非 ASCII 符號，Windows cp950 console
    # 直接 print 會 UnicodeEncodeError 中斷；stdout + stderr 皆強制 utf-8。
    _init_utf8_streams()
    parser = argparse.ArgumentParser(description="Perf regression checker (ADR-SD08-003)")
    parser.add_argument("results", type=Path, help="perf_results.json")
    parser.add_argument(
        "baseline",
        type=Path,
        nargs="?",
        default=PROJECT_ROOT / ".perf_baseline.toml",
        help="baseline TOML (default: .perf_baseline.toml)",
    )
    parser.add_argument(
        "--comment-out",
        type=Path,
        default=PROJECT_ROOT / "perf_regression_comment.md",
        help="PR comment markdown 輸出路徑",
    )
    parser.add_argument(
        "--streak-file", type=Path, default=None,
        help="夜間用：累計各場景連續「無法比較」晚數的檔；達上限判紅",
    )
    args = parser.parse_args()
    return check(args.results, args.baseline, comment_out=args.comment_out,
                 streak_path=args.streak_file)


if __name__ == "__main__":
    sys.exit(main())
