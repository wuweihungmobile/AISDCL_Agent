#!/usr/bin/env python
"""同一台機器的 A/B 效能回歸閘（ADR-SD08-003 §2.8 / OI-20261224-011）。

固定毫秒基線跨 runner 差 2 倍以上（13 次實測），擋不了也放不對；本閘在同一個 job 內
把基準提交與 HEAD 各自取出、用 HEAD 的量尺交錯量多輪，只比比值。

退出碼：0＝通過；1＝退化超過門檻，或 HEAD 的場景跑不起來；3＝無法比較（取不到基準、
基準跑不起來）——**不是通過**。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO_ROOT / "tools" / "lib"))
from perf_ab_base import (  # noqa: E402
    BaseUnavailable,
    commit_sha,
    git,
    record_local_result,
    resolve_base,
    resolve_local_base,
)
from perf_ab_worker import SCENARIOS  # noqa: E402
from platform_utils import (  # noqa: E402
    init_utf8_streams as _init_utf8_streams,  # type: ignore[import-not-found]
)

#: 門檻與取樣量的推導：ADR-SD08-003 §2.8（A/A 誤擋率與注入退化偵測率）。
BLOCK_RATIO = 1.15
WARN_RATIO = 1.10
ROUNDS = 21
SAMPLES = 15
#: 只報告、不擋的場景（報告會明寫「沒有在擋」）。
REPORT_ONLY: frozenset[str] = frozenset()
RC_PASS, RC_REGRESSION, RC_CANNOT_COMPARE = 0, 1, 3
#: 兩側都要用同一把量尺：量測程式取自 HEAD 覆蓋到基準側。
HARNESS = ("AutoClaude/tests/perf", "AutoClaude/autoclaude/utils/perf_baseline.py")
SIDE_PATHS = ("AutoClaude", "tools", "env.shared")
#: 會影響量測結果的路徑；基準到 HEAD 之間都沒變＝兩側同碼，量了只有誤擋曝險。
MEASURED_PATHS = ("AutoClaude/autoclaude", "AutoClaude/tests/perf", "AutoClaude/tools",
                  "AutoClaude/pyproject.toml", "env.shared")

Round = dict[str, dict]


class WorkerFailed(RuntimeError):
    pass


def materialize(repo: Path, sha: str, dest: Path) -> None:
    """把某提交的量測所需子樹解到 dest（git archive：不留 worktree 登記、不動工作樹）。"""
    paths = [p for p in SIDE_PATHS
             if git(repo, "cat-file", "-e", f"{sha}:{p}", check=False).returncode == 0]
    proc = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", sha, "--", *paths],
        capture_output=True, timeout=300,
    )
    if proc.returncode != 0:
        raise BaseUnavailable(f"git archive {sha[:10]} 失敗：{proc.stderr[-500:]!r}")
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        tar.extractall(dest, filter="data")


def overlay_harness(head_dir: Path, base_dir: Path) -> None:
    for rel in HARNESS:
        source, target = head_dir / rel, base_dir / rel
        if source.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(source, target)
        elif source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def run_side(side: Path, scratch: Path, samples: int) -> dict:
    """啟動一個工作行程量一側；回傳 {場景: [ms...] 或 {"error": ...}}。"""
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    cwd = side / "AutoClaude"
    env = {**os.environ, "PYTHONPATH": str(cwd), "PYTHONHASHSEED": "0"}
    try:
        proc = subprocess.run(
            [sys.executable, str(HERE / "perf_ab_worker.py"),
             "--scratch", str(scratch), "--samples", str(samples)],
            cwd=cwd, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        raise WorkerFailed(f"工作行程逾時 {exc.timeout}s") from exc
    for line in proc.stdout.splitlines():
        if line.startswith("PERF_AB_SAMPLES="):
            return json.loads(line.split("=", 1)[1])
    raise WorkerFailed(f"工作行程 rc={proc.returncode}：{proc.stderr[-1500:]}")


def measure_rounds(
    sides: dict[str, Path], scratch: Path, rounds: int, samples: int
) -> list[Round]:
    """交錯量測：偶數輪 base→head、奇數輪 head→base，讓漂移落在兩側。"""
    out: list[Round] = []
    for index in range(rounds):
        order = ("base", "head") if index % 2 == 0 else ("head", "base")
        row: Round = {}
        for label in order:
            try:
                row[label] = run_side(sides[label], scratch / label, samples)
            except WorkerFailed as exc:
                row[label] = {name: {"error": str(exc)} for name in SCENARIOS}
        out.append(row)
        if any(isinstance(v, dict) for side in row.values() for v in side.values()):
            break  # 跑不起來重試 N 輪不會好
    return out


def scenario_ratio(rounds: list[Round], name: str) -> float:
    """每輪各側取最小值相除，再取各輪中位數（最小值濾掉排程／I/O 尖峰）。"""
    return statistics.median(
        min(r["head"][name]) / min(r["base"][name]) for r in rounds
    )


def evaluate(rounds: list[Round], confirm: Callable[[], list[Round]]) -> list[dict]:
    """逐場景判定；超過門檻者另量一組確認，兩組都超過才算退化。"""
    rows: list[dict] = []
    second: list[Round] | None = None
    for name in sorted(SCENARIOS):
        errors = {
            side: r[side][name]["error"]
            for r in rounds for side in ("base", "head") if isinstance(r[side].get(name), dict)
        }
        if errors:
            status = "head_failed" if "head" in errors else "base_failed"
            rows.append({"scenario": name, "status": status, "detail": errors})
            continue
        ratio = scenario_ratio(rounds, name)
        row = {"scenario": name, "ratio": ratio, "confirm_ratio": None,
               "base_ms": statistics.median(min(r["base"][name]) for r in rounds),
               "head_ms": statistics.median(min(r["head"][name]) for r in rounds)}
        over = ratio > BLOCK_RATIO
        if over:
            second = confirm() if second is None else second
            if all(isinstance(r[s].get(name), list) for r in second for s in ("base", "head")):
                row["confirm_ratio"] = scenario_ratio(second, name)
                over = row["confirm_ratio"] > BLOCK_RATIO
        if name in REPORT_ONLY:
            row["status"] = "report_only"
        elif over:
            row["status"] = "block"
        else:
            row["status"] = "warn" if ratio > WARN_RATIO else "pass"
        rows.append(row)
    return rows


def verdict_rc(rows: list[dict]) -> int:
    statuses = {r["status"] for r in rows}
    if statuses & {"block", "head_failed"}:
        return RC_REGRESSION
    judged = statuses - {"report_only", "base_failed"}
    if "base_failed" in statuses or not judged:
        return RC_CANNOT_COMPARE
    return RC_PASS


STATUS_TEXT = {
    "pass": "通過", "warn": "警告（未達擋線）", "block": "退化（擋）",
    "report_only": "只報告——這一項沒有在擋", "base_failed": "基準跑不起來——未比較",
    "head_failed": "HEAD 跑不起來（擋）",
}


def render(rows: list[dict], header: str) -> str:
    lines = ["## Perf A/B 回歸閘（ADR-SD08-003 §2.8）", "", header, "",
             "| 場景 | 基準 ms | HEAD ms | HEAD／基準 | 確認組 | 判定 |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        if "ratio" in r:
            confirm = f"{r['confirm_ratio']:.3f}" if r["confirm_ratio"] else "-"
            cells = f"{r['base_ms']:.2f} | {r['head_ms']:.2f} | {r['ratio']:.3f} | {confirm}"
        else:
            cells = "- | - | - | -"
        lines.append(f"| {r['scenario']} | {cells} | {STATUS_TEXT[r['status']]} |")
    lines += ["", f"擋線：比值 > {BLOCK_RATIO}（兩組量測都超過）；警告線 {WARN_RATIO}。", ""]
    return "\n".join(lines)


def annotate(rows: list[dict]) -> None:
    for r in rows:
        status = r["status"]
        if status in ("pass",):
            continue
        level = "error" if status in ("block", "base_failed", "head_failed") else "warning"
        detail = f" ratio={r['ratio']:.3f}" if "ratio" in r else f" {r['detail']}"
        print(f"::{level} title=Perf A/B::scenario={r['scenario']} "
              f"{STATUS_TEXT[status]}{detail}".replace("\n", " "))


def load_average() -> str:
    try:
        return " ".join(f"{v:.2f}" for v in os.getloadavg())
    except (AttributeError, OSError):
        return "本平台不提供"


def write_outputs(report_dir: Path, markdown: str, payload: dict) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "perf_ab_report.md").write_text(markdown, encoding="utf-8", newline="\n")
    (report_dir / "perf_ab_report.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(markdown)


def cannot_compare(report_dir: Path, reason: str) -> int:
    print(f"::error title=Perf A/B::無法比較（不是通過）：{reason}".replace("\n", " "))
    write_outputs(report_dir, f"## Perf A/B 回歸閘：**無法比較（不是通過）**\n\n{reason}\n",
                  {"status": "cannot_compare", "reason": reason})
    return RC_CANNOT_COMPARE


def unchanged(report_dir: Path, base: str, head: str) -> int:
    text = f"基準 `{base[:10]}` 到 HEAD `{head[:10]}` 受量路徑無差異：兩側同碼，未量測"
    print(f"::notice title=Perf A/B::{text}")
    write_outputs(report_dir, f"## Perf A/B 回歸閘：未量測\n\n{text}\n",
                  {"status": "unchanged", "base": base, "head": head})
    return RC_PASS


def first_run(report_dir: Path, head: str, reason: str) -> int:
    text = f"第一次，記下 HEAD `{head[:10]}` 當下次基準（{reason}）"
    print(f"::notice title=Perf A/B::{text}")
    write_outputs(report_dir, f"## Perf A/B 回歸閘：未量測\n\n{text}\n",
                  {"status": "first_run", "head": head})
    return RC_PASS


def run_gate(repo: Path, args: argparse.Namespace, workdir: Path) -> int:
    try:
        head = commit_sha(repo, args.head)
        if args.local_state:
            base, how = resolve_local_base(repo, head, args.local_state)
            if base is None:
                return first_run(args.report_dir, head, how)
            print(f"[perf-ab-local] 基準 {base[:10]}（{how}）")
        else:
            base, how = resolve_base(repo, head, explicit=args.base, env=os.environ)
        if os.environ.get("GITHUB_EVENT_NAME") != "schedule" and not git(
            repo, "diff", "--name-only", base, head, "--", *MEASURED_PATHS
        ).stdout.strip():
            return unchanged(args.report_dir, base, head)
        sides = {"base": workdir / "base", "head": workdir / "head"}
        materialize(repo, base, sides["base"])
        materialize(repo, head, sides["head"])
    except BaseUnavailable as exc:
        return cannot_compare(args.report_dir, str(exc))
    overlay_harness(sides["head"], sides["base"])
    scratch = (args.scratch or workdir) / f"{workdir.name}_scratch"

    def measure() -> list[Round]:
        return measure_rounds(sides, scratch, args.rounds, args.samples)

    load_before = load_average()
    try:
        rounds = measure()
        confirmations: list[list[Round]] = []

        def confirm() -> list[Round]:
            confirmations.append(measure())
            return confirmations[-1]

        rows = evaluate(rounds, confirm)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    header = (f"基準 `{base[:10]}`（{how}） → HEAD `{head[:10]}`；{args.rounds} 輪 × "
              f"{args.samples} 樣本；負載 {load_before} → {load_average()}")
    markdown = render(rows, header)
    print(markdown)
    annotate(rows)
    write_outputs(args.report_dir, markdown, {
        "base": base, "head": head, "rows": rows,
        "rounds": rounds, "confirmations": confirmations,
    })
    return verdict_rc(rows)


def main(argv: list[str] | None = None) -> int:
    _init_utf8_streams()
    parser = argparse.ArgumentParser(description="同機 A/B 效能回歸閘（ADR-SD08-003 §2.8）")
    chooser = parser.add_mutually_exclusive_group()
    chooser.add_argument("--base", help="指定基準提交（預設依 CI 事件推定）")
    chooser.add_argument("--local-state", type=Path,
                         help="本機夜間：基準＝此檔記的上次通過提交，通過才更新（ADR §2.10）")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    parser.add_argument("--report-dir", type=Path, default=Path("perf_ab"))
    parser.add_argument("--scratch", type=Path, help="工作負載暫存根（CI 指向 tmpfs 以排除磁碟）")
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--samples", type=int, default=SAMPLES)
    args = parser.parse_args(argv)
    if args.local_state:
        try:  # 量測要幾分鐘，先釘住提交：期間 HEAD 移動不得讓「量的」與「記的」不同
            args.head = commit_sha(args.repo, args.head)
        except BaseUnavailable as exc:
            return cannot_compare(args.report_dir, str(exc))
    with tempfile.TemporaryDirectory(prefix="perf_ab_sides_") as tmp:
        rc = run_gate(args.repo, args, Path(tmp))
    if args.local_state:
        record_local_result(args.local_state, args.head, passed=rc == RC_PASS,
                            report=(args.report_dir / "perf_ab_report.json").resolve())
    return rc


if __name__ == "__main__":
    sys.exit(main())
