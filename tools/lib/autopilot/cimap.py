"""CI 對應：由 `.github/workflows/*.yml` 機械推導「這批變更 CI 會跑哪些 job、本機誰負責」。

設計 `Autopilot_Pipeline_Design.md` §22.3 D-1／D-2；契約 `TCS-Autopilot-20261125.md` §10.0。
workflow 檔是唯一真相源——本檔**不手抄任何 paths**；只有「job → 本機執行者」那張表（`cimap_table`）
是人寫的，且與 workflow 雙向一致鎖住（`validate`）。

入口：`python tools/autopilot.py legs --files-from <檔|->`（stdout 三行：`LEGS=`、`UNCOVERED=`、
`LEGS_VERDICT=ok|error`）；`leg-run <執行者>` 逐字執行 workflow 內該 job 的 pytest 步驟。
"""

from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from . import cimap_table as T

_WF_DIR = Path(".github") / "workflows"
PUSH_BRANCH = "main"  # pre-push 的對象；branches 篩選以此判定（ci-e2e/** 之類不算）


class CimapError(Exception):
    """workflow 解析失敗、表缺列或表內鍵不存在（`legs` 轉成 LEGS_VERDICT=error）。"""


# ---------------------------------------------------------------- GitHub glob（TCS §10.0(c)）
@cache
def glob_regex(pat: str) -> re.Pattern[str]:
    """`*` 不跨 `/`、`**` 跨、`**/` 可匹配零層、`?` 單字元、`[..]` 字元集。"""
    out: list[str] = []
    i, n = 0, len(pat)
    while i < n:
        c = pat[i]
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[" and "]" in pat[i + 1 :]:
            j = pat.index("]", i + 1)
            body = pat[i + 1 : j]
            neg = body[:1] in ("!", "^")
            cls = re.escape(body.lstrip("!^")).replace("\\-", "-")
            out.append("[" + ("^" if neg else "") + cls + "]")
            i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z", re.DOTALL)


def path_matches(patterns: list[str], path: str) -> bool:
    """同一清單依序判定、後者覆蓋前者；`!` 為反向。只有反向條目者永不匹配（同 GitHub）。"""
    hit = False
    for p in patterns:
        if p.startswith("!"):
            if glob_regex(p[1:]).match(path):
                hit = False
        elif glob_regex(p).match(path):
            hit = True
    return hit


# ---------------------------------------------------------------- 解析 workflow
@dataclass(frozen=True)
class Unit:
    workflow: str  # 檔名去 .yml
    job: str
    os: str
    paths: tuple[str, ...] | None  # None＝無 paths 條件（全觸發）

    @property
    def key(self) -> tuple[str, str]:
        return (self.workflow, self.job)

    @property
    def label(self) -> str:
        return f"{self.workflow}/{self.job}"


def _eval_bool(n: ast.AST) -> bool:
    if isinstance(n, ast.Constant) and isinstance(n.value, bool):
        return n.value
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        return not _eval_bool(n.operand)
    if isinstance(n, ast.BoolOp):
        vals = [_eval_bool(v) for v in n.values]
        return all(vals) if isinstance(n.op, ast.And) else any(vals)
    raise ValueError(type(n).__name__)


def _if_runs_on_push(expr: object, event: str = "push") -> bool:
    """job 的 `if:` 在 `event` 下是否成立。已知原子（event_name 比較、always／success／failure／
    cancelled）精確求值；其餘不認得的原子（needs.*、github.event.* …）一律當成立——寧可多算一個單位，
    不可少算（漏算＝盲區）。"""
    if expr is None:
        return True
    s = str(expr).strip()
    if s.startswith("${{") and s.endswith("}}"):
        s = s[3:-2].strip()
    s = re.sub(
        r"github\.event_name\s*(==|!=)\s*'(\w+)'",
        lambda m: str((m.group(1) == "==") == (m.group(2) == event)),
        s,
    )
    s = re.sub(r"\b(always|success)\(\)", "True", s)
    s = re.sub(r"\b(failure|cancelled)\(\)", "False", s)
    s = s.replace("&&", " and ").replace("||", " or ")
    s = re.sub(r"!(?!=)", " not ", s)
    # 其餘原子（不含括號與布林運算子的片段）→ True
    toks = re.split(r"(\(|\)|\band\b|\bor\b|\bnot\b|\bTrue\b|\bFalse\b)", s)
    keep = ("(", ")", "and", "or", "not", "True", "False", "")
    s = "".join(t if t.strip() in keep else " True " for t in toks)
    try:
        return _eval_bool(ast.parse(s.strip(), mode="eval").body)
    except (SyntaxError, ValueError):
        return True


def _push_cfg(on: object) -> tuple[bool, dict]:
    """回 (有 push 觸發?, push 設定 dict)。"""
    if isinstance(on, str):
        return on == "push", {}
    if isinstance(on, list):
        return "push" in on, {}
    if isinstance(on, dict) and "push" in on:
        cfg = on["push"]
        return True, cfg if isinstance(cfg, dict) else {}
    return False, {}


def ci_units(root: Path) -> list[Unit]:
    """每個 push 觸發、非 continue-on-error、`if:` 在 push 下成立的 job → 一個單位。"""
    try:
        import yaml  # noqa: PLC0415 — 缺 PyYAML ⇒ 讓 legs 走 error／fail-safe，不在 import 期炸
    except ImportError as e:  # pragma: no cover
        raise CimapError(f"缺 PyYAML：{e}") from e
    wf_dir = Path(root) / _WF_DIR
    if not wf_dir.is_dir():
        raise CimapError(f"找不到 {wf_dir}")
    units: list[Unit] = []
    for f in sorted(wf_dir.glob("*.yml")):
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            raise CimapError(f"{f.name} 解析失敗：{e}") from e
        if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), dict):
            raise CimapError(f"{f.name} 缺 jobs")
        on = doc["on"] if "on" in doc else doc.get(True)  # YAML 1.1：裸 `on` 會被讀成 True
        has_push, cfg = _push_cfg(on)
        if not has_push:
            continue
        branches = cfg.get("branches")
        if branches and not path_matches(list(branches), PUSH_BRANCH):
            continue  # 只在其他分支觸發（例：ci-e2e/** 探針）
        raw = cfg.get("paths")
        paths = tuple(str(p) for p in raw) if raw else None
        for jid, job in doc["jobs"].items():
            if not isinstance(job, dict) or job.get("continue-on-error") is True:
                continue
            if not _if_runs_on_push(job.get("if")):
                continue
            units.append(Unit(f.stem, str(jid), str(job.get("runs-on", "")), paths))
    return units


def triggered(unit: Unit, files: list[str]) -> bool:
    if unit.paths is None:
        return bool(files)
    return any(path_matches(list(unit.paths), f) for f in files)


# ---------------------------------------------------------------- 表驗證與選擇
def validate(root: Path, table: dict | None = None) -> list[str]:
    """雙向一致（D-7 ①②③）：回問題清單，空＝一致。"""
    table = T.EXECUTORS if table is None else table
    units = ci_units(root)
    live = {u.key for u in units}
    problems = [f"表缺列：{w}/{j}（新 job 沒登記執行者）" for w, j in sorted(live - set(table))]
    all_jobs = _all_job_keys(root)
    problems += [f"表內鍵不存在於 workflow：{w}/{j}" for (w, j) in sorted(set(table) - all_jobs)]
    for key, ids in table.items():
        for x in ids:
            if x not in T.ALL_EXECUTORS:
                problems.append(f"{key[0]}/{key[1]} 的執行者 {x!r} 不在封閉集")
    for r, (why, reopen) in T.NONE_REASONS.items():
        if not why.strip() or not reopen.strip():
            problems.append(f"none:{r} 缺 WHY 或再開症狀")
    return problems


def _all_job_keys(root: Path) -> set[tuple[str, str]]:
    import yaml  # noqa: PLC0415

    keys: set[tuple[str, str]] = set()
    for f in sorted((Path(root) / _WF_DIR).glob("*.yml")):
        doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        keys |= {(f.stem, str(j)) for j in (doc.get("jobs") or {})}
    return keys


def select(root: Path, files: list[str], table: dict | None = None) -> tuple[list[str], list[str]]:
    """回 (執行者 id 排序串, 未覆蓋單位排序串)。表缺列／workflow 解析失敗 ⇒ CimapError。"""
    execs: set[str] = set()
    uncovered: set[str] = set()
    for label, ids in triggered_units(root, files, table):
        execs.update(x for x in ids if not x.startswith("none:"))
        if any(x.startswith("none:") for x in ids):
            uncovered.add(label)
    return sorted(execs), sorted(uncovered)


def triggered_units(
    root: Path, files: list[str], table: dict | None = None
) -> list[tuple[str, tuple[str, ...]]]:
    """這批變更觸發的 CI 單位 → [(`workflow/job`, 執行者 id 元組)]；表缺列或 workflow 壞 ⇒
    CimapError。容器腿（`container_legs`）據此判斷哪個單位的哪個執行者沒有真的跑（uncovered）。"""
    table = T.EXECUTORS if table is None else table
    problems = validate(root, table)
    if problems:
        raise CimapError("；".join(problems))
    return [(u.label, table[u.key]) for u in ci_units(root) if triggered(u, files)]


# ---------------------------------------------------------------- 入口
def _job_patterns(root: Path, workflow: str) -> list[tuple[str, re.Pattern[str]]]:
    """(job id, 看得到的 job 名的樣式)；`name:` 裡的 `${{ … }}` 與 matrix 尾綴視為任意字。"""
    import yaml  # noqa: PLC0415

    doc = yaml.safe_load((Path(root) / _WF_DIR / f"{workflow}.yml").read_text(encoding="utf-8"))
    out = []
    for jid, job in (doc.get("jobs") or {}).items():
        name = str(job.get("name") or jid)
        parts = [re.escape(p) for p in re.split(r"\$\{\{.*?\}\}", name)]
        out.append((str(jid), re.compile(".*".join(parts) + r"( \(.*\))?")))
    return out


def red_split(root: Path, reds: list[tuple[str, str]],
              table: dict | None = None) -> dict[str, int]:
    """CI 紅的 `(workflow 檔, job 名)` 逐筆分：`m_pd1`＝覆蓋表有本機執行者（pp:／ct:）卻紅、
    `m_pd2`＝只有 `none:*`（本機未覆蓋）、`unknown`＝表上對不到（不得算進 M-PD2）。
    只看覆蓋表，不查那個提交本機是否真的跑過。"""
    table = T.EXECUTORS if table is None else table
    out = {"m_pd1": 0, "m_pd2": 0, "unknown": 0}
    seen: dict[str, list] = {}
    for path, job in reds:
        stem = Path(path.split("@")[0]).stem
        if stem not in seen:
            try:
                seen[stem] = _job_patterns(root, stem)
            except (OSError, ValueError, AttributeError):
                seen[stem] = []
        jid = next((j for j, pattern in seen[stem] if pattern.fullmatch(job)), None)
        ids = table.get((stem, jid), ())
        local = any(i.startswith(("pp:", "ct:")) for i in ids)
        out["m_pd1" if local else "m_pd2" if ids else "unknown"] += 1
    return out


def _read_files(src: str) -> list[str]:
    text = sys.stdin.read() if src == "-" else Path(src).read_text(encoding="utf-8")
    return [ln.strip().replace("\\", "/") for ln in text.splitlines() if ln.strip()]


def legs_cli(root: Path, files_from: str, emit: Callable[[str], None] = print) -> int:
    try:
        files = _read_files(files_from)
        execs, uncovered = select(root, files)
    except (CimapError, OSError) as e:
        print(f"[cimap] error: {e}", file=sys.stderr)
        emit("LEGS=")
        emit("UNCOVERED=")
        emit("LEGS_VERDICT=error")
        return 2
    emit("LEGS=" + ",".join(execs))
    emit("UNCOVERED=" + ",".join(uncovered))
    emit("LEGS_VERDICT=ok")
    return 0


# ---------------------------------------------------------------- 從 workflow 讀 pytest 指令
# `leg-run pp:autoclaude_smoke` 與後續容器腿共用：指令一律取自 workflow，不手抄第二份。
_SMOKE_SOURCE = ("windows-compat-ci", "windows-smoke")


def pytest_commands(root: Path, workflow: str, job: str) -> list[tuple[str, list[str]]]:
    """job 內每個以 `python -m pytest` 開頭的行 → (工作目錄相對路徑, argv 去掉 `python -m`)。

    工作目錄取該 step 的 `working-directory`，或同一 run 區塊內前一行的 `cd <dir>`。"""
    import yaml  # noqa: PLC0415

    doc = yaml.safe_load((Path(root) / _WF_DIR / f"{workflow}.yml").read_text(encoding="utf-8"))
    out: list[tuple[str, list[str]]] = []
    for step in doc["jobs"][job].get("steps", []):
        cwd = str(step.get("working-directory") or ".")
        for line in str(step.get("run", "")).splitlines():
            line = line.strip()
            m = re.match(r"cd\s+(\S+)\s*$", line)
            if m:
                cwd = m.group(1)
            elif line.startswith("python -m pytest"):
                out.append((cwd, shlex.split(line)[2:]))
    return out


# compat smoke 的 CI runner 沒有 PG（job 無 services、無 PG 環境變數）；本機常駐的 PG 會被
# AutoClaude conftest 自動偵測並注入 DSN，再撞上 workflow 逐字的 `--dist worksteal` ⇒ conftest
# 的 PG 競態防護（DEF-200-274 X1）以 UsageError 拒絕啟動。2026-12-15 autopilot push 實證。
# 指令照 workflow 逐字跑，環境也要照 CI：關掉自動偵測、拿掉會讓 conftest 認定 PG 在場的變數。
_NO_PG_ENV_DROP = (
    "SD07_REAL_PG_E2E_ENABLED",
    "AUTOCLAUDE_TEST_PG_DSN",
    "AUTOCLAUDE_DB_DSN",
    "AUTOCLAUDE_PG_DSN",
)


def ci_parity_env(base: dict[str, str]) -> dict[str, str]:
    """compat smoke 腿的執行環境：與 CI runner 一樣沒有 PG。"""
    env = {k: v for k, v in base.items() if k not in _NO_PG_ENV_DROP}
    env["AUTOCLAUDE_NO_PG_AUTODETECT"] = "1"
    return env


def leg_run(root: Path, executor: str) -> int:
    """逐字執行 workflow 內該執行者對應的 pytest 步驟（目前只有 `pp:autoclaude_smoke`）。"""
    if executor != "pp:autoclaude_smoke":
        print(f"[cimap] leg-run 不支援 {executor}", file=sys.stderr)
        return 2
    cmds = pytest_commands(root, *_SMOKE_SOURCE)
    if not cmds:
        print(f"[cimap] {_SMOKE_SOURCE} 內找不到 pytest 步驟（workflow 被改壞？）", file=sys.stderr)
        return 2
    rc = 0
    env = ci_parity_env(dict(os.environ))
    for cwd, argv in cmds:
        shown = " ".join(shlex.quote(a) for a in argv)
        print(f"[cimap] leg-run {executor}: (cd {cwd}) python -m {shown}（環境同 CI：無 PG）")
        r = subprocess.run(
            [sys.executable, "-m", *argv], cwd=str(Path(root) / cwd), env=env, check=False
        )
        rc = rc or r.returncode
    return rc
