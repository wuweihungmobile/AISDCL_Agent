# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（期 B helm，OI-20261217-009／OI-20261207-004；E2E-WP-31～34）：`run-driver` 把執行委派給真 AutoClaude 引擎。

真帳本事件、真 `run-driver` 行程、真引擎子行程；WP32～34 另有真 schtasks／真 `claude -p`（一律 haiku、引擎每呼叫 `--max-budget-usd` 上限）。
沙盒額度快取寫入低水位替身（全新沙盒快取會向真端點取數而撞 429、讓路成 ENV；額度閘另由 RV-WP03／WP25 覆蓋，同 RV-WP68 的替身額度表）。
沙盒 `env.shared` 開 `OPENITEMS_HELM`；MiniMax 金鑰只寫進沙盒 `AutoClaude/.env` 且案例結束即刪（從不印出、不進證據）。
WP32／33 的沙盒是 repo 副本（真 `tools/`＋引擎原始碼，RV-WP68 的 `_clone`），讓資料根＝程式根：引擎 evaluator `openitems check --run`
真跑案例、帳列寫進副本帳本、驅動器讀得到（正式環境即此形態）。副本的 RV-L1 換成不掛 hook 的輕量版（副本沒有 `.venv` 載具）。
WP31 用 `autoclaude-dry-run`（引擎 `--dry-run`：不起 claude／Brain，evaluator 照跑）。
OI-20261229-003：WP32～34 各有兩半。預設（不帶放行開關）驅動器被拒（項目 `convert` 成 `work`、原因 `no_main_agent`、引擎與 claude 都不起）；
原斷言在開關打開的對照組驗。排程器起的 job 不繼承環境，開關不得寫進 job 引數或任何檔 ⇒ 拿排程器登記的 Action 引數、子行程帶環境直接跑。"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import REPO, kill_tree, main_checkout_root, projects_dir, slug_of
from . import CaseContext, case
from .prd_px_lib import ev
from .sessionctl_park import PY, axis, get_task, ps, run
from .wp_e2e_cov import _clone
from .wp_e2e_drive import (
    _attempts,
    _disarm_prefix,
    _drive_setup,
    _events_of,
    _open_item,
    _prefix_tasks,
    _run_driver,
    _wait_events,
    mark_human_present,
)
from .wp_oir import CLI, seed_docs

_KEY = "MINIMAX_API_KEY"
_WIN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
# MiniMax-M2.7 列價假設（USD／百萬 token，輸入／輸出）；只供護欄推估（REQ-WP-112 門檻 50 美元）
_PRICE_IN, _PRICE_OUT, _OUT_TOKENS_PER_CALL = 0.30, 1.20, 2000
_GOAL_CALL_CAP = 5  # 單次引擎跑的 Brain 呼叫次數上界（goal 驗證／補完／演化）
_SWITCH = {"AUTOSDD_HEADLESS_AUTOSTART": "1"}  # 只放進本案直接起的子行程環境


def _ck_count() -> int:
    ck = REPO / "AutoClaude" / "checkpoints"
    return sum(1 for p in ck.rglob("*") if p.is_file()) if ck.is_dir() else 0


def _fresh_quota(sb) -> bool:
    """重寫沙盒家目錄的額度快取（TTL 180 秒）；回 True 以便塞進等待判準。"""
    body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200, "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "axes": [axis("five_hour", 3, 200), axis("seven_day", 3, 5000)]}
    qdir = sb.home / "qcache"
    qdir.mkdir(exist_ok=True)
    tmp = qdir / "autosdd_quota.json.tmp"
    tmp.write_text(json.dumps(body), encoding="utf-8")
    for _ in range(40):
        try:
            os.replace(tmp, qdir / "autosdd_quota.json")
            return True
        except OSError:  # Windows：別的行程正開著目標檔
            time.sleep(0.05)
    raise EnvMissing("沙盒額度快取約 2 秒內換不上去（目標檔一直被別的行程開著）")


def _engine_log(sb) -> str:
    logs = sorted(p for p in sb.home.rglob("*") if p.is_file() and "engine_logs" in p.parts)
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in logs)


def _checkpoint_files(sb) -> list[Path]:
    return [p for p in sb.home.rglob("*") if p.is_file() and not p.name.startswith(".") and {"openitems", "checkpoints"} <= set(p.parts)]


def _transcripts(sb) -> list[Path]:
    d = projects_dir() / slug_of(sb.root)
    return sorted(d.glob("*.jsonl")) if d.is_dir() else []


def _minimax_key() -> str:
    for base in (REPO, main_checkout_root()):
        env_file = base / "AutoClaude" / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                name, sep, value = line.strip().partition("=")
                if sep and name.strip() == _KEY and value.strip():
                    return value.strip().strip("\"'")
    return ""


def _helm_setup(ctx: CaseContext, mode: str, *, brain: bool = True):
    """沙盒 OIR＋舵手開關＋（需要時）金鑰檔；回 `(sb, prefix, key_file)`。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    key = _minimax_key() if brain else ""
    if brain and not key:
        raise EnvMissing(f"宿主無 {_KEY}（AutoClaude/.env）")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    sb.write_file("env.shared", f"OPENITEMS_HELM={mode}\nAUTOSDD_MODEL_SUBAGENT=haiku\n")
    key_file = sb.write_file("AutoClaude/.env", f"{_KEY}={key}\n") if brain else None
    ctx.grant_side_effects(sb, window=False)  # drive 需沙盒租約
    _fresh_quota(sb)
    return sb, prefix, key_file


_L1_STUB = """\"\"\"沙盒副本的輕量 RV-L1：一個真 `claude -p`（haiku）回一句（副本無 `.venv`，不掛 repo hook）。\"\"\"
from . import case
from .prd_px_lib import ev


@case("RV-L1", "hooks")
def l1(ctx):
    sb = ctx.sandbox(probe_hooks=False)
    r = ctx.run_claude(sb, "Reply with exactly: ok", timeout_s=150)
    ctx.check(r.rc == 0, f"claude -p rc={r.rc}")
    ev(ctx, "claude_rc0", "rc=0")


l1.ASSERTS, l1.CARRIER = ("claude_rc0",), "C"
"""


def _clone_setup(ctx: CaseContext):
    """repo 副本沙盒（資料根＝程式根）＋舵手開關；回 `(sb, prefix, key_file)`。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    key = _minimax_key()
    if not key:
        raise EnvMissing(f"宿主無 {_KEY}（AutoClaude/.env）")
    sb = ctx.sandbox(probe_hooks=False)
    _clone(sb)
    seed_docs(sb)
    prefix = f"AutoSDD_OpenItemSbx_{uuid.uuid4().hex[:8]}_"
    sb.write_file("traces/oldwin/task_prefix", prefix + "\n")
    shutil.copytree(REPO / "AutoClaude" / "autoclaude", sb.root / "AutoClaude" / "autoclaude", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    proto = "docs/06_quality/OpenItems_Protocol"
    shutil.copy2(REPO / proto / "playbook_template.yaml", sb.root / proto / "playbook_template.yaml")
    pp = sb.root / proto / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg.update(task_prefix=prefix, stagger_minutes=0, retry_backoff_minutes=3, busy_backoff_minutes=3)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")
    cases_dir = sb.root / "tools" / "lib" / "realverify" / "cases"
    (cases_dir / "hooks.py").write_text(_L1_STUB, encoding="utf-8", newline="\n")
    index = sb.root / "docs" / "06_quality" / "RealVerify_Protocol" / "cases.json"
    data = json.loads(index.read_text(encoding="utf-8"))
    data["cases"].update({"RV-L1": {"family": "hooks", "refs": []}, "RV-OI1": {"family": "workprogress", "refs": []}})
    index.write_text(json.dumps(data), encoding="utf-8")
    sb.write_file("env.shared", "OPENITEMS_HELM=autoclaude\nAUTOSDD_MODEL_SUBAGENT=haiku\n")
    key_file = sb.write_file("AutoClaude/.env", f"{_KEY}={key}\n")
    ctx.grant_side_effects(sb, window=False)
    _fresh_quota(sb)
    return sb, prefix, key_file


def _clone_open(ctx: CaseContext, sb, case_id: str) -> str:
    """用**副本**的 openitems 立案＋掛驅動器（排程行程要跑副本的程式）。"""
    cli = [PY, str(sb.root / "tools" / "openitems.py"), "--root", str(sb.root), "--trace-dir", str(sb.root / "traces")]
    o = run([*cli, "open", "--title", "舵手沙盒列", "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto", "--check", json.dumps({"realverify": case_id}), "--by", "human"], cwd=sb.root, env=sb.env(), timeout=120)
    m = re.search(r"(OI-\d{8}-\d{3})", o.stdout + o.stderr)
    ctx.check(o.returncode == 0 and m is not None, f"立案失敗 rc={o.returncode} {o.stdout[-200:]}{o.stderr[-200:]}")
    d = run([*cli, "drive", m[1]], cwd=sb.root, env=sb.env(), timeout=120)
    ctx.check(d.returncode == 0 and "OPENITEMS_DRIVE=ok" in d.stdout, f"drive 失敗 rc={d.returncode} {d.stdout[-300:]}{d.stderr[-300:]}")
    return m[1]


def _pass_rows(sb, case_id: str) -> int:
    ledger = sb.root / "docs" / "06_quality" / "RealVerify_Result_Ledger.md"
    if not ledger.is_file():
        return 0
    return sum(1 for ln in ledger.read_text(encoding="utf-8", errors="replace").splitlines() if ln.startswith("| 20") and case_id in ln and "| pass |" in ln)


def _teardown(prefix: str, key_file) -> list[str]:
    if key_file is not None:
        key_file.unlink(missing_ok=True)  # 金鑰不得隨失敗證據保留
    return _disarm_prefix(prefix)


def _cost_estimate(sb, runs: int) -> str:
    """推估式（REQ-WP-112）：每次引擎跑最多 `_GOAL_CALL_CAP` 次 Brain 呼叫；輸入 token＝生成 playbook 字元數（保守 1 token/字元）。"""
    books = list(sb.home.rglob("pb-*.yaml"))
    books = [p for p in books if not p.name.endswith(".config.yaml")]
    chars = max((len(p.read_text(encoding="utf-8")) for p in books), default=4000)
    usd = runs * _GOAL_CALL_CAP * (chars * _PRICE_IN + _OUT_TOKENS_PER_CALL * _PRICE_OUT) / 1e6
    return f"{usd:.4f}（{runs} 次跑×≤{_GOAL_CALL_CAP} 呼叫×(輸入 {chars} tok×{_PRICE_IN}＋輸出 {_OUT_TOKENS_PER_CALL} tok×{_PRICE_OUT})/1e6；claude 步驟走訂閱不計）"


def _trail(evs: list[dict]) -> str:
    return str([(e["ev"], e.get("result"), e.get("reason"), str(e.get("evidence") or e.get("detail") or "")[:120]) for e in evs])


def _check_refused(ctx: CaseContext, sb, item: str) -> str:
    """拒絕收場：讀到本案原因（`convert`／`no_main_agent`），沒有任何一步起過、引擎與 claude 0 次。"""
    evs = _events_of(sb, item)
    conv = [e for e in evs if e["ev"] == "convert"]
    ctx.check(bool(conv) and conv[-1].get("kind") == "work" and "no_main_agent" in str(conv[-1].get("why")), f"應 convert(work, no_main_agent)：{conv} {_trail(evs)}")
    ctx.check(not [e for e in evs if e["ev"] in ("start", "attempt", "close")], f"被拒的項目不得起跑、記次或結案：{_trail(evs)}")
    ctx.check(not _transcripts(sb) and not _engine_log(sb) and not _engine_procs(sb), f"起了 claude／引擎：逐字稿 {_transcripts(sb)} 引擎 log {_engine_log(sb)[-300:]}")
    return f"convert(work) why={conv[-1]['why'][:60]}；引擎 log／沙盒逐字稿／引擎行程皆 0"


def _refused_on_schedule(ctx: CaseContext, sb, prefix: str, item: str) -> str:
    """預設（不帶開關）：真排程到點叫起的 `run-driver` 被拒，一次性排程自拆。"""
    _wait_events(sb, item, lambda e: _fresh_quota(sb) and any(x["ev"] in ("convert", "attempt") for x in e), timeout_s=420)
    note = _check_refused(ctx, sb, item)
    end = time.monotonic() + 30
    while _prefix_tasks(prefix) and time.monotonic() < end:
        time.sleep(2)
    ctx.check(not _prefix_tasks(prefix), f"到點被拒後排程應自拆：{_prefix_tasks(prefix)}")
    return f"預設（不帶開關）真排程到點：{note}；排程已自拆"


def _fire_with_switch(ctx: CaseContext, sb, prefix: str, item: str, timeout_s: float = 900) -> str:
    """開關對照組：取排程器登記的 Action 引數、撤掉該排程，子行程直接跑並帶放行開關；回子行程輸出。"""
    task = [e for e in _events_of(sb, item) if e["ev"] == "drive"][-1]["task"]
    registered = get_task(task)
    ctx.check(registered is not None, f"排程器查不到待跑工作 {task}：{_trail(_events_of(sb, item))}")
    args = [p.strip('"') for p in shlex.split(registered["arguments"], posix=False)]
    ctx.check("run-driver" in args and task in args, f"Action 引數不是本項的 run-driver：{args}")
    ctx.check(not _disarm_prefix(prefix), "撤不掉排程（到點的第二個行程會混進事件序）")
    log = sb.root / f"driver_switch_{len(list(sb.root.glob('driver_switch_*.log'))) + 1}.log"
    with log.open("w", encoding="utf-8") as out:
        proc = subprocess.Popen([PY, *args], cwd=str(sb.root), env=sb.env(_SWITCH), stdout=out, stderr=subprocess.STDOUT, creationflags=_WIN)
        try:
            end = time.monotonic() + timeout_s
            while proc.poll() is None and time.monotonic() < end:
                _fresh_quota(sb)  # 快取 TTL 180 秒：跑動期間要持續刷新
                time.sleep(5)
            ctx.check(proc.poll() is not None, f"run-driver {timeout_s:.0f}s 未收尾：{_trail(_events_of(sb, item))}")
        finally:
            if proc.poll() is None:
                kill_tree(proc)
    return log.read_text(encoding="utf-8", errors="replace")


@case("RV-WP31", "workprogress", refs=("E2E-WP-31", "REQ-WP-63"), sched=True, lease_minutes=30)
def rv_wp31(ctx: CaseContext) -> None:
    """E2E-WP-31：`OPENITEMS_HELM=autoclaude-dry-run`，真 `run-driver` 生成 playbook 交真引擎 `--dry-run`：引擎 rc 0、evaluator（`openitems check --id`）過 ⇒ 項目 closed；
    checkpoint 落 `<痕跡>/openitems/checkpoints/`（正式預設即 `~/.autosdd/openitems/checkpoints/`）、沙盒 slug 下 0 支逐字稿（沒起任何 claude）、`AutoClaude/checkpoints/` 檔數不變。
    OI-20261229-003：預設（不帶放行開關）起引擎先被拒、交主控；上述引擎路徑在開關打開的對照組驗。"""
    sb, prefix, key_file = _helm_setup(ctx, "autoclaude-dry-run", brain=False)
    before = _ck_count()
    try:
        held = _open_item(sb, "auto", {"argv": [PY, "-c", "print('rv-wp31')"], "pass": "rc0"})
        held_task = [e for e in _events_of(sb, held) if e["ev"] == "drive"][-1]["task"]
        out0 = _run_driver(sb, held, held_task)  # 預設：不帶開關
        ctx.check("OPENITEMS_DRIVER=handed_to_main" in out0.stdout, f"預設應交主控：rc={out0.returncode} {out0.stdout[-300:]} {out0.stderr[-200:]}")
        refused = _check_refused(ctx, sb, held)
        item = _open_item(sb, "auto", {"argv": [PY, "-c", "print('rv-wp31')"], "pass": "rc0"})
        task = [e for e in _events_of(sb, item) if e["ev"] == "drive"][-1]["task"]
        out = _run_driver(sb, item, task, _SWITCH)
        evs = _events_of(sb, item)
        att = _attempts(evs)
        if att and att[-1].get("result") == "deferred":
            raise EnvMissing(f"驅動器讓路（額度或忙）：{att[-1].get('reason')} {att[-1].get('detail')}")
        ctx.check(out.returncode == 0 and att and att[-1].get("result") == "pass", f"應 attempt(pass)：rc={out.returncode} {out.stdout[-300:]} {_trail(evs)}")
        proof = str(att[-1].get("evidence", ""))
        ctx.check("dry_run=1 engine_rc=0 evaluator=pass" in proof, f"證據應含 dry_run=1 engine_rc=0 evaluator=pass：{proof}")
        ckpt = _checkpoint_files(sb)
        ctx.check(bool(ckpt), "引擎沒有在 openitems/checkpoints/ 落任何檔")
        log = _engine_log(sb)
        ctx.check("DRY_RUN" in log, f"引擎 log 應有 DRY_RUN 宣告：{log[-400:]}")
        ran = _transcripts(sb)
        ctx.check(not ran, f"DRY_RUN 不得起 claude，沙盒 slug 下卻有逐字稿：{ran}")
        ctx.check(before == _ck_count(), f"AutoClaude/checkpoints 檔數改變 {before}→{_ck_count()}")
        ev(ctx, "default_refused", f"預設（不帶開關）：{refused}")
        ev(ctx, "dry_run_engine_rc0", proof[:160])
        ev(ctx, "checkpoint_under_openitems", f"{len(ckpt)} 檔：{', '.join(p.relative_to(sb.home).as_posix() for p in ckpt[:3])}")
        ev(ctx, "no_claude_spawned", f"沙盒 slug 逐字稿 0 支；AutoClaude/checkpoints {before}→{_ck_count()}")
    finally:
        left = _teardown(prefix, key_file)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp31.CARRIER, rv_wp31.ASSERTS = "S＋R", ("dry_run_engine_rc0", "checkpoint_under_openitems", "no_claude_spawned")


@case("RV-WP32", "workprogress", refs=("E2E-WP-32", "REQ-WP-64", "REQ-WP-112"), sched=True, lease_minutes=40)
def rv_wp32(ctx: CaseContext) -> None:
    """E2E-WP-32：沙盒 auto 列（check＝RV-L1）、`OPENITEMS_HELM=autoclaude`、**真排程**觸發 `run-driver`：引擎 log 有 GOAL_SYNTHESIS 與 evaluator rc 0、
    OIR closed、RealVerify 帳新增 RV-L1 列；證據含 `est_cost_usd=`。"""
    sb, prefix, key_file = _clone_setup(ctx)
    before_rows, before_ck = _pass_rows(sb, "RV-L1"), _ck_count()
    try:
        ctx.evidence("RV-WP32 " + _refused_on_schedule(ctx, sb, prefix, _clone_open(ctx, sb, "RV-L1")))
        item = _clone_open(ctx, sb, "RV-L1")
        _fire_with_switch(ctx, sb, prefix, item)
        evs = _events_of(sb, item)
        att = _attempts(evs)
        if att and att[-1].get("result") == "deferred":
            raise EnvMissing(f"驅動器讓路（額度或忙）：{att[-1].get('reason')} {att[-1].get('detail')}")
        evs = _wait_events(sb, item, lambda e: _fresh_quota(sb) and any(x["ev"] == "close" for x in e), timeout_s=90)
        att, closes = _attempts(evs), [e for e in evs if e["ev"] == "close"]
        log = _engine_log(sb)
        ctx.check(att and att[-1].get("result") == "pass" and closes, f"應 attempt(pass)＋close：{_trail(evs)}；引擎 log 尾：{log[-600:]}")
        proof = str(att[-1].get("evidence", ""))
        ctx.check("helm=autoclaude engine_rc=0 evaluator=pass" in proof, f"證據應為引擎路徑且 evaluator 過：{proof}")
        goal = [ln for ln in log.splitlines() if "GOAL_SYNTHESIS" in ln]
        ctx.check(bool(goal), f"引擎 log 沒有 GOAL_SYNTHESIS：{log[-600:]}")
        now_rows = _pass_rows(sb, "RV-L1")
        ctx.check(now_rows > before_rows, f"RealVerify 帳沒有新的 RV-L1 pass 列：{before_rows}→{now_rows}")
        ctx.check(before_ck == _ck_count(), f"AutoClaude/checkpoints 檔數改變 {before_ck}→{_ck_count()}")
        ev(ctx, "goal_synthesis_logged", goal[-1][-160:])
        ev(ctx, "evaluator_rc0_closed", proof[:160])
        ev(ctx, "ledger_new_row", f"RV-L1 pass 列 {before_rows}→{now_rows}")
        ev(ctx, "est_cost_usd", _cost_estimate(sb, 1))
    finally:
        left = _teardown(prefix, key_file)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp32.CARRIER, rv_wp32.ASSERTS = "S＋C＋R", ("goal_synthesis_logged", "evaluator_rc0_closed", "ledger_new_row", "est_cost_usd")


@case("RV-WP33", "workprogress", refs=("E2E-WP-33", "REQ-WP-05", "REQ-WP-64", "REQ-WP-104", "REQ-WP-112"), sched=True, lease_minutes=60)
def rv_wp33(ctx: CaseContext) -> None:
    """E2E-WP-33 外層案例：同 WP32 但 check＝必敗夾具 RV-OI1：引擎 escalation（rc≠0）⇒ attempt fail；重排後第 2 次仍 fail ⇒ escalated；`AutoClaude/checkpoints/` 檔數不變。"""
    sb, prefix, key_file = _clone_setup(ctx)
    before = _ck_count()
    try:
        ctx.evidence("RV-WP33 " + _refused_on_schedule(ctx, sb, prefix, _clone_open(ctx, sb, "RV-OI1")))
        item = _clone_open(ctx, sb, "RV-OI1")
        for _ in range(2):  # 兩次嘗試各取當次登記的 Action（重排出的工作一樣不帶開關）
            _fire_with_switch(ctx, sb, prefix, item)
            evs = _events_of(sb, item)
            if any(e["ev"] == "escalate" for e in evs) or any(a.get("result") == "deferred" for a in _attempts(evs)):
                break
        att = _attempts(evs)
        if any(a.get("result") == "deferred" for a in att):
            raise EnvMissing(f"驅動器讓路（額度或忙）：{_trail(evs)}")
        esc = [e for e in evs if e["ev"] == "escalate"]
        ctx.check(len(att) == 2 and all(a.get("result") == "fail" for a in att) and esc, f"應 fail×2 後 escalate：{_trail(evs)}")
        proofs = [str(a.get("evidence", "")) for a in att]
        ctx.check(all("helm=autoclaude engine_rc=" in p and "engine_rc=0" not in p for p in proofs), f"兩次都應是引擎 escalation（rc≠0）：{proofs}")
        ctx.check(not [e for e in evs if e["ev"] == "close"], "必敗項不得結案")
        log = _engine_log(sb)
        ctx.check("ESCALATION" in log.upper(), f"引擎 log 應有 ESCALATION：{log[-600:]}")
        ctx.check(before == _ck_count(), f"AutoClaude/checkpoints 檔數改變 {before}→{_ck_count()}")
        ev(ctx, "engine_escalated_twice", proofs[-1][:160])
        ev(ctx, "oir_escalated", f"attempt×2 fail、escalate reason={esc[-1].get('reason')}")
        ev(ctx, "autoclaude_checkpoints_unchanged", f"{before}→{_ck_count()}")
        ev(ctx, "est_cost_usd", _cost_estimate(sb, 6))  # B3 三次＋B4 一輪（兩次嘗試）
    finally:
        left = _teardown(prefix, key_file)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp33.CARRIER, rv_wp33.ASSERTS = "S＋C＋R", ("engine_escalated_twice", "oir_escalated", "autoclaude_checkpoints_unchanged", "est_cost_usd")


def _engine_procs(sb) -> list[str]:
    """命令列含本沙盒根、且是引擎（`-m autoclaude`）的行程。"""
    mark = sb.root.name
    _, out = ps(f"Get-CimInstance Win32_Process | Where-Object {{ $_.Name -like 'python*' -and $_.CommandLine -like '*-m autoclaude*' -and $_.CommandLine -like '*{mark}*' }} "
                "| Select-Object -ExpandProperty ProcessId")
    return [x for x in out.split() if x.isdigit()]


@case("RV-WP34", "workprogress", refs=("E2E-WP-34", "REQ-WP-65"), sched=True, lease_minutes=40)
def rv_wp34(ctx: CaseContext) -> None:
    """E2E-WP-34：引擎跑到第 2 步（H02）時，沙盒起真 `claude -p` 並出現真人提示 ⇒ 驅動器讓路：引擎行程收掉、`attempt(deferred, interactive)`、不記 fail。
    驗收指令睡 90 秒，讓引擎在讓路判準（每 5 秒）生效前不會自己收尾。"""
    sb, prefix, key_file = _helm_setup(ctx, "autoclaude")
    proc = None
    try:
        check = {"argv": [PY, "-c", "import time;time.sleep(90)"], "pass": "rc0"}
        held = _open_item(sb, "auto", check)
        held_task = [e for e in _events_of(sb, held) if e["ev"] == "drive"][-1]["task"]
        _disarm_prefix(prefix)
        out0 = _run_driver(sb, held, held_task)  # 預設：不帶開關
        ctx.check(out0.returncode == 0 and "OPENITEMS_DRIVER=handed_to_main" in out0.stdout, f"預設應交主控：rc={out0.returncode} {out0.stdout[-300:]}{out0.stderr[-300:]}")
        ctx.evidence("RV-WP34 預設（不帶開關）run-driver：handed_to_main；" + _check_refused(ctx, sb, held))
        item = _open_item(sb, "auto", check)
        task = [e for e in _events_of(sb, item) if e["ev"] == "drive"][-1]["task"]
        _disarm_prefix(prefix)  # 手動跑驅動器：排程到點的第二個行程會混進事件序
        proc = subprocess.Popen([PY, CLI, "--root", str(sb.root), "--trace-dir", str(sb.root / "traces"), "run-driver", item, "--task", task],
                                cwd=str(sb.root), env=sb.env(_SWITCH), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=_WIN)
        end = time.monotonic() + 420
        while time.monotonic() < end and proc.poll() is None and "H02" not in _engine_log(sb):
            time.sleep(1)
        ctx.check(proc.poll() is None and "H02" in _engine_log(sb), f"引擎沒跑到 H02：rc={proc.poll()} {_trail(_events_of(sb, item))}；log 尾 {_engine_log(sb)[-500:]}")
        ctx.check(bool(_engine_procs(sb)), "H02 時引擎行程應存在（量測面自檢）")
        r = ctx.run_claude(sb, "Reply with exactly: RV_WP34_BUSY", timeout_s=150)
        ctx.check(r.rc == 0, f"沙盒 claude -p rc={r.rc}")
        mark_human_present(ctx, sb)
        out, _ = proc.communicate(timeout=240)
        evs = _events_of(sb, item)
        att = _attempts(evs)
        ctx.check(att and att[-1].get("result") == "deferred" and att[-1].get("reason") == "interactive", f"應 deferred(interactive)：{_trail(evs)} {out[-300:]}")
        ctx.check("during engine run" in str(att[-1].get("detail", "")), f"應是引擎執行中收尾（非啟動前讓路）：{att[-1]}")
        time.sleep(3)
        alive = _engine_procs(sb)
        ctx.check(not alive, f"引擎行程未收掉：{alive}")
        ctx.check(not [e for e in evs if e["ev"] == "close"], "讓路不得結案")
        ev(ctx, "engine_yielded", f"{att[-1].get('detail')}；引擎行程 0 殘留")
        ev(ctx, "oir_deferred_interactive", json.dumps({k: att[-1].get(k) for k in ("result", "reason", "n")}, ensure_ascii=False))
    finally:
        if proc is not None and proc.poll() is None:
            kill_tree(proc)
        left = _teardown(prefix, key_file)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp34.CARRIER, rv_wp34.ASSERTS = "S＋C＋R", ("engine_yielded", "oir_deferred_interactive")
