"""OIR 無人舵手（期 B；DES §9、TCS REQ-WP-60～66、112）。

無人且 OI 有明確驗收指令時，`run-driver` 把執行委派給 AutoClaude playbook 引擎；引擎只是「手」，
完成與否由 OIR 自己的 evaluator（`evidence.run_check`，等同 `openitems check --id`）判，LLM 說完成
不算（REQ-WP-64）。本檔提供：`mode`（`OPENITEMS_HELM` 開關）、playbook 生成（REQ-WP-63）、引擎設定
（checkpoint 走 yaml、目錄 `~/.autosdd/openitems/checkpoints/`，REQ-WP-61）、委派與讓路
（REQ-WP-64／65）、動詞 `helm-check`（REQ-WP-60）與 `helm-status`（REQ-WP-66）。
所有外部效應（子行程、引擎、讓路、evaluator）都從參數注入，單元測試走假縫。
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import drive, evidence, throttle

HELM_ENV = "OPENITEMS_HELM"
OFF, AUTOCLAUDE = "off", "autoclaude"
DRY_RUN = "autoclaude-dry-run"  # 同一開關的第三值：引擎加 `--dry-run`（不起 claude／Brain）
STEP_BUDGET_USD = "2"  # 無人引擎每次 claude 呼叫的花費上限（`--max-budget-usd`）
_CODE_REPO = Path(__file__).resolve().parents[3]  # 引擎與 CLI 的家；資料根可以是別的目錄
KEY_ENV = "MINIMAX_API_KEY"
DB_ENV_KEYS = ("AUTOCLAUDE_DB_DSN", "AUTOCLAUDE_ALLOW_INSECURE_DB")
ENGINE_DIR = "AutoClaude"
STORAGE_YAML_ONLY = "yaml_only"
CASE_DRY, CASE_REAL = "RV-WP31", "RV-WP32"  # DRY_RUN 案例、真跑案例（TCS E2E-WP-31／32）
REQUIRED_STREAK = 3  # D-10：連續 3 次真跑成功才准翻預設
POLL_SECONDS = 5.0
CHECK_TIMEOUT_SECONDS = 120
TEMPLATE_REL = "docs/06_quality/OpenItems_Protocol/playbook_template.yaml"
PG_CONTAINER = "autoclaude_pg"
_RC_MISSING = 2


# ── 開關與路徑 ───────────────────────────────────────────────────────────
def _file_env(root: Path) -> dict[str, str]:
    """env.shared → .env 的檔案層（載入鏈同額度參數；行程 env 由呼叫端疊上）。"""
    import quota_env_layers  # noqa: PLC0415 — 與 throttle 同一個 sys.path 家，只在需要時付
    return quota_env_layers.merged_file_env(Path(root))


def layered_env(root: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    env = os.environ if environ is None else environ
    return {**_file_env(root), **env}


def mode(root: Path, environ: Mapping[str, str] | None = None) -> str:
    """`OPENITEMS_HELM`：只認 `autoclaude`（含 `-dry-run`），其餘一律 `off`（拼錯不亂開 LLM）。"""
    return AUTOCLAUDE if _raw_mode(root, environ) in (AUTOCLAUDE, DRY_RUN) else OFF


def _raw_mode(root: Path, environ: Mapping[str, str] | None = None) -> str:
    return str(layered_env(root, environ).get(HELM_ENV, "")).strip().lower()


def checkpoint_dir() -> Path:
    """舵手引擎的 checkpoint 目錄：不碰 `AutoClaude/checkpoints/`（REQ-WP-61／62）。"""
    return throttle.oi_dir() / "checkpoints"


def handback_dir() -> Path:
    return throttle.oi_dir() / "handback"


def evaluator_command(root: Path, item_id: str) -> str:
    """playbook 的完成判準；rc 0 ⇔ 該列 closed。預設根不帶 `--root`（與 DES §9.2 逐字相同）。"""
    from .verbs import _REPO  # noqa: PLC0415 — verbs 載入本檔，延後到呼叫時避免循環
    if Path(root).resolve() == _REPO.resolve():
        return f"python tools/openitems.py check --id {item_id} --run"
    script = (_REPO / "tools" / "openitems.py").as_posix()  # 引擎 cwd＝root，相對路徑找不到
    return f'python "{script}" --root "{Path(root).as_posix()}" check --id {item_id} --run'


# ── playbook 與引擎設定 ──────────────────────────────────────────────────
def _fill(node, fields: Mapping[str, str]):
    if isinstance(node, str):
        return node.format_map(fields)
    if isinstance(node, list):
        return [_fill(n, fields) for n in node]
    if isinstance(node, dict):
        return {k: _fill(v, fields) for k, v in node.items()}
    return node


def build_playbook(root: Path, item: dict, check_argv: list[str], wall_seconds: int) -> dict:
    """OI → playbook dict（REQ-WP-63）。`evaluator_command` 掛在最後一步：引擎只有在它 rc 0 時
    才算完成，否則重試用盡後升級（escalation）。"""
    import yaml  # noqa: PLC0415 — 只有舵手路徑才需要，不讓每個 openitems 動詞都付 import
    template = yaml.safe_load((Path(root) / TEMPLATE_REL).read_text(encoding="utf-8")
                              if (Path(root) / TEMPLATE_REL).is_file()
                              else _repo_template())
    command = evaluator_command(root, item["id"])
    fields = {"item_id": item["id"], "title": str(item.get("title", "")).replace("\n", " "),
              "check_command": " ".join(_quote(a) for a in check_argv),
              "evaluator_command": command, "handback_dir": handback_dir().as_posix()}
    playbook = _fill(template, fields)
    last = playbook["tasks"][-1]
    last["evaluator_command"] = command
    last["evaluator_timeout_seconds"] = max(60, int(wall_seconds))
    return playbook


def _repo_template() -> str:
    from .verbs import _REPO  # noqa: PLC0415
    return (_REPO / TEMPLATE_REL).read_text(encoding="utf-8")


def _quote(arg: str) -> str:
    return f'"{arg}"' if re.search(r"\s", arg) else arg


def engine_config(subagent_model: str = "") -> dict:
    """引擎設定（只寫要偏離出廠的鍵）：checkpoint 走 yaml 與本目錄、claude 步驟用子代理角色模型。"""
    cfg: dict = {"checkpoint_dir": str(checkpoint_dir()), "storage": {"mode": STORAGE_YAML_ONLY},
                 "log_dir": str(throttle.oi_dir() / "engine_logs")}  # 不往 repo 根寫 log
    extra = ["--permission-mode", "acceptEdits", "--max-budget-usd", STEP_BUDGET_USD]
    if subagent_model:
        extra = ["--model", subagent_model, *extra]
    cfg["claude"] = {"extra_args": extra}
    return cfg


def _subagent_model(root: Path, environ: Mapping[str, str] | None) -> str:
    import model_roles  # noqa: PLC0415 — 同上，tools/lib 的 sys.path 由 drive 備妥
    roles, _problems = model_roles.load_model_roles(layered_env(root, environ))
    return roles.pinned_subagent


def _dump(path: Path, payload: dict) -> Path:
    import yaml  # noqa: PLC0415
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
                    encoding="utf-8", newline="\n")
    return path


def write_playbook(root: Path, item: dict, check_argv: list[str], wall_seconds: int,
                   now: datetime) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%S")
    return _dump(throttle.oi_dir() / f"pb-{item['id']}-{stamp}.yaml",
                 build_playbook(root, item, check_argv, wall_seconds))


# ── 引擎金鑰與環境 ───────────────────────────────────────────────────────
def _key_value(root: Path, environ: Mapping[str, str] | None) -> str:
    """金鑰值只在這裡讀、只給引擎子行程的環境用；絕不印、不落檔、不進證據。"""
    env = layered_env(root, environ)
    if str(env.get(KEY_ENV, "")).strip():
        return str(env[KEY_ENV]).strip()
    for rel in (f"{ENGINE_DIR}/.env", ".env"):  # 引擎自己不讀 .env，這裡代為解析
        value = _env_file(Path(root) / rel).get(KEY_ENV, "")
        if value.strip():
            return value.strip()
    return ""


def _env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    import quota_policy_env as qpe  # noqa: PLC0415
    return qpe.parse_env_text(path.read_text(encoding="utf-8", errors="replace"))


def engine_env(root: Path, base: Mapping[str, str], environ: Mapping[str, str] | None = None
               ) -> dict[str, str]:
    """引擎子行程環境：沿用呼叫端環境，補 PYTHONPATH（引擎住 AutoClaude/）、金鑰與 PATH 直譯器。"""
    env = dict(base)
    sep = os.pathsep
    engine_dir = Path(root) / ENGINE_DIR
    if not (engine_dir / "autoclaude").is_dir():  # 資料根沒有引擎原始碼：用本 repo 那一份
        engine_dir = _CODE_REPO / ENGINE_DIR
    engine_path = str(engine_dir)
    env["PYTHONPATH"] = engine_path + (sep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PATH"] = str(Path(throttle.console_python()).parent) + sep + env.get("PATH", "")
    key = _key_value(root, environ)
    if key:
        env[KEY_ENV] = key
    env["PYTHONUTF8"] = "1"
    return env


# ── 委派（run-driver 呼叫） ──────────────────────────────────────────────
@dataclass
class Outcome:
    yielded: bool  # 互動 session 出現而收尾（REQ-WP-65）：呼叫端記 deferred
    ok: bool       # evaluator 通過且引擎沒有升級（REQ-WP-64）
    proof: str     # 證據或失敗理由（不含任何金鑰值）


Engine = Callable[[list[str], dict, Path, float, Callable[[], bool]], tuple[int, str, bool]]


def default_engine(argv, env, cwd, timeout_s, should_stop) -> tuple[int, str, bool]:
    return drive.console_run_watched(argv, timeout_s, env, cwd, should_stop, POLL_SECONDS)


def _tail(text: str, limit: int = 160) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return (lines[-1] if lines else "")[:limit]


def delegate(root: Path, item: dict, check_argv: list[str], wall_seconds: int, base_env: dict,
             now: datetime, *, evaluate: Callable[[], tuple[bool, str]],
             yield_now: Callable[[], bool], engine: Engine = default_engine,
             environ: Mapping[str, str] | None = None) -> Outcome:
    """生成 playbook → 起引擎 → 以 evaluator 判決。引擎 rc 0 本身不算通過（MU-WP-09）；
    引擎非 0（escalation／逾時）一律 fail；讓路判準在啟動前與引擎執行中（每 POLL_SECONDS）各查。"""
    if yield_now():
        return Outcome(True, False, "yield:interactive before engine start")
    playbook = write_playbook(root, item, check_argv, wall_seconds, now)
    config = _dump(playbook.with_suffix(".config.yaml"),
                   engine_config(_subagent_model(root, environ)))
    argv = [throttle.console_python(), "-m", "autoclaude", str(playbook), "--config", str(config)]
    dry = _raw_mode(root, environ) == DRY_RUN
    if dry:
        argv.append("--dry-run")
    env = engine_env(root, base_env, environ)
    rc, out, yielded = engine(argv, env, Path(root), float(wall_seconds), yield_now)
    if env.get(KEY_ENV):  # 金鑰值不得經引擎輸出滲進帳本證據
        out = out.replace(env[KEY_ENV], "***")
    if yielded:
        return Outcome(True, False, "yield:interactive during engine run")
    if rc != 0:
        return Outcome(False, False, f"helm=autoclaude engine_rc={rc} escalated {_tail(out)}")
    ok, proof = evaluate()
    tag = "helm=autoclaude dry_run=1" if dry else "helm=autoclaude"
    return Outcome(False, ok, f"{tag} engine_rc=0 evaluator={'pass' if ok else 'fail'} "
                              f"{proof}".strip())


# ── helm-check（REQ-WP-60） ──────────────────────────────────────────────
def _storage_mode(root: Path) -> str:
    import yaml  # noqa: PLC0415
    mode_value = STORAGE_YAML_ONLY
    for name in ("config.yaml", "config.local.yaml"):  # 後者覆寫前者，與引擎個人化慣例一致
        path = Path(root) / ENGINE_DIR / name
        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            mode_value = str((data.get("storage") or {}).get("mode", mode_value))
    return mode_value


def check_requirements(root: Path, run: Callable, environ: Mapping[str, str] | None = None
                       ) -> tuple[list[str], list[str]]:
    """回 `(缺件, 資訊列)`。缺件只列鍵名／項名，不含任何值。"""
    missing: list[str] = []
    info: list[str] = []
    env = engine_env(root, os.environ if environ is None else environ, environ)
    cwd = Path(root)
    py = throttle.console_python()  # argv[0] 走父行程 PATH 解析，env 的 PATH 前綴管不到它
    rc, out = run([py, "-c", "import autoclaude;print(autoclaude.__file__)"],
                  CHECK_TIMEOUT_SECONDS, env, cwd)
    if rc == 0:
        info.append(f"engine import origin: {_tail(out, 300)}")
    else:
        missing.append("engine_import")
    rc, _out = run([py, "-m", "autoclaude", "--help"], CHECK_TIMEOUT_SECONDS, env, cwd)
    if rc != 0:
        missing.append("engine_help")
    if KEY_ENV in env:
        info.append(f"{KEY_ENV}: present")
    else:
        missing.append(KEY_ENV)
    storage = _storage_mode(root)
    needed = storage != STORAGE_YAML_ONLY  # PG 只在 storage.mode≠yaml_only 時升為必要條件
    info.append(f"storage.mode: {storage}")
    # alembic 要 DB 連線設定（住引擎 .env；呼叫端環境優先）。只給這一支探針，值不印。
    file_env = _env_file(cwd / ENGINE_DIR / ".env")
    db_env = {**{k: file_env[k] for k in DB_ENV_KEYS if k in file_env}, **env}
    probes = (("alembic_head", [py, "-m", "alembic", "current"], db_env, cwd / ENGINE_DIR,
               lambda o: "(head)" in o),
              ("autoclaude_pg_healthy", ["docker", "inspect", "-f", "{{.State.Health.Status}}",
                                         PG_CONTAINER], env, cwd, lambda o: o.strip() == "healthy"))
    for name, argv, probe_env, where, good in probes:
        rc, out = run(argv, CHECK_TIMEOUT_SECONDS, probe_env, where)
        state = "ok" if rc == 0 and good(out) else "not_ok"
        if needed and state != "ok":
            missing.append(name)
        else:
            info.append(f"{name}: {state}" + ("" if needed else "（資訊，不影響 rc）"))
    return missing, info


def do_helm_check(a, params, now, *, run: Callable = drive.console_run,
                  environ: Mapping[str, str] | None = None) -> int:
    missing, info = check_requirements(a.root, run, environ)
    for line in info:
        sys.stdout.write(f"helm-check {line}\n")
    for name in missing:
        sys.stderr.write(f"helm-check 缺件：{name}\n")
    sys.stdout.write(f"OPENITEMS_HELM_CHECK={'ok' if not missing else 'missing'} "
                     f"missing={','.join(missing) or '-'} mode={mode(a.root)}\n")
    return _RC_MISSING if missing else 0


# ── helm-status（REQ-WP-66） ─────────────────────────────────────────────
def _case_rows(rows, case: str) -> list:
    return sorted((r for r in rows if r.trusted and case in (r.executed or {r.selection})),
                  key=lambda r: r.ts)


def eligibility(rows) -> tuple[bool, list, bool]:
    """回 `(資格, 尾端連續成功的真跑列, DRY_RUN 是否已過)`。資格＝DRY_RUN 有一次 pass 且
    不晚於那三筆之首，加上 `CASE_REAL` 尾端連續 pass 至少 `REQUIRED_STREAK`（D-10）。"""
    real = _case_rows(rows, CASE_REAL)
    streak: list = []
    for row in reversed(real):
        if row.result != "pass":
            break
        streak.append(row)
    streak.reverse()
    last = streak[-REQUIRED_STREAK:]
    dry = [r for r in _case_rows(rows, CASE_DRY) if r.result == "pass"]
    dry_ok = bool(dry) and bool(last) and dry[0].ts <= last[0].ts
    return (len(streak) >= REQUIRED_STREAK and dry_ok), last, bool(dry)


def do_helm_status(a, params, now) -> int:
    ok, last, dry = eligibility(evidence.ledger_rows(a.root))
    for row in last:
        sys.stdout.write(f"helm-status row {row.ts_text} {CASE_REAL} {row.result}\n")
    sys.stdout.write(f"OPENITEMS_HELM_STATUS=eligible={'yes' if ok else 'no'} dry_run="
                     f"{'ok' if dry else 'none'} streak={len(last)}/{REQUIRED_STREAK} "
                     f"mode={mode(a.root)}\n")
    return 0
