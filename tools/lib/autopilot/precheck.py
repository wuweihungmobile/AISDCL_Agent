"""`autopilot check`／合入前快檢（OI-20261209-006；S1 架構報告 D1、D2）。

WHY：12-23 起 22 次合入只成 3 次，其中 7 次（214 分）紅在掃描型的鎖，幾分鐘就能抓到，卻排在
全套（30 分級）之後。本模組把三樣東西提到任何全套之前：①pre-push 快層（呼叫同一支 hook 的
`--fast-layer-only`，清單不抄第二份）②明列的掃描型模組 `SCAN_MODULES` ③本次變更的受影響測試
（`linuxleg.affected_tests` 看 import；`mentions` 看有沒有提到檔名；不截檔數）
④全套開跑前的判定（`STATIC`：呼叫 `run_root_unittests`
自己的函式，不抄判準）。全部跑完一次列出所有紅。

`SCAN_MODULES` 無法靠原始碼特徵自動抓（S1 §2.2 實測 65 個命中只涵蓋 2/9），故明列；全套紅而
本快檢沒跑到的模組，合入末行印 `precheck_miss=<模組>`，補進清單才算修完。

歸屬判定（`attribute`／`run_on_base`）：候選紅才在主樹 HEAD 上只重跑紅的那幾支，取代整套基線。
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from lib import temp_roots

from . import carrier as cr
from . import linuxleg, mentions, repin, scratchgc
from .locks import SUITE_TIMEOUT_SECONDS

TESTS_DIR = "tools/tests"
HOOK = "tools/git-hooks/pre-push"
FAST_FLAG = "--fast-layer-only"
#: 快層整體的項目名；紅時細分成 `fast:<守門>`。
FAST = "fast"
FAST_PREFIX = "fast:"
#: 全套開跑前的判定（這段紅＝整套一支都不跑）。
STATIC = "static"
RUNNER = "tools/run_root_unittests.py"
#: `_run` 起不來的輸出前綴。起不來≠紅：主樹也起不來時是載具問題，不得讀成「main 本來就紅」。
UNSTARTED = "ERROR: 起不來："
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: 根層測試照 GitHub Windows runner 的主控台跑：沒有 UTF-8 模式、子行程管線是 cp1252。本機若固定
#: UTF-8，「比對子行程輸出」的錯要到 GitHub 才現形（OI-20261225-009；`e2915c70`）。
CI_CONSOLE_ENCODING = "cp1252"
_ESCAPED = re.compile(r"\\u([0-9a-f]{4})")

#: 掃描型鎖（掃整棵樹、任何改動都可能翻紅者）。出過事的模組一律留在表內。
SCAN_MODULES: tuple[str, ...] = (
    "test_act_local_runner_image",
    "test_adr_xplat001_c1c2_lock",
    "test_archive_defect_log",
    "test_autopilot_childenv",
    "test_autopilot_cimap",
    "test_autopilot_cipreflight",
    "test_autopilot_merge",
    "test_autopilot_push",
    "test_bash_probe_spec_contract",
    "test_bash32_compat",
    "test_block_destructive_git_r83",
    "test_bounded_wait_lock",
    "test_check_defect_log_crossref",
    "test_check_gha_action_versions",
    "test_check_hooks_liveness",
    "test_check_script_parity",
    "test_ci_gate_xdist_allowlist",
    "test_ci_paths_cover_root_consumers",
    "test_ciwait_actuate",
    "test_ciwait_capacity",
    "test_ciwait_evidence",
    "test_ciwait_failures",
    "test_ciwait_local",
    "test_ciwait_quota",
    "test_ciwait_recheck",
    "test_ciwait_tick",
    "test_dev_platform_provenance",
    "test_doc_loc_baseline_freshness_r60",
    "test_extras_quoting_zsh_safety",
    "test_find_git_bash_parity",
    "test_gha_action_versions",
    "test_link_safe_remove",
    "test_mac_readiness_r82",
    "test_negative_existence_claims_r82",
    "test_no_invalid_escape_sequences",
    "test_ntfs_trailing_space_device_name",
    "test_openitems_marker_lock",
    "test_platform_neutral_paths",
    "test_platform_utils_dedup",
    "test_pre_commit_dispatcher_sigpipe",
    "test_pre_push_dispatcher",
    "test_ps_engine_ssot",
    "test_ps1_bom",
    "test_ps51_compat",
    "test_python_c_percent_shim",
    "test_quota_env_layers",
    "test_quota_policy",
    "test_quota_rush",
    "test_realverify_se_locks",
    "test_realverify_wp_rest_cases",
    "test_root_infra_parity",
    "test_root_module_layout",
    "test_run_root_unittests",
    "test_sandbox_scope",
    "test_script_scan_surface_ssot",
    "test_selfimproving_fourq_gate",
    "test_sessionctl_crashguard",
    "test_skip_discoverability_r83",
    "test_smoke_ci_sync",
    "test_subprocess_encoding_hygiene",
    "test_suite_lock_oi017",
    "test_suite_shard",
    "test_temp_roots",
    "test_tools_lib_package_import_boundary",
    "test_waste_census_metrics",
    "test_windows_forbidden_filename_parity",
    "test_windowsapps_guard_bash_parity",
    "test_windowsapps_guard_cross_consistency",
    "test_workflow_permission_concurrency_lock",
    "test_workflow_schedule_sync",
    "test_workflow_timeout_coverage",
    "test_worktree_paths",
)
#: 劃界：engine-bridge 的模組登記鎖（12-23 紅過）需要該服務的相依（fastapi／psycopg），主機
#: `.venv` 沒有，只能在 engine-bridge 容器腿驗，不列入本快檢。

_UNITTEST_HEAD = re.compile(r"^(?:ERROR|FAIL|UNEXPECTED SUCCESS): (\S+) \(([^)]+)\)", re.M)
_PYTEST_HEAD = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)
_FAST_RED = re.compile(r"❌ root-infra：(?:(ruff) check|(\S+\.py))")
_LOADER = "unittest.loader._FailedTest."

# 在受測樹的直譯器內把模組清單展開成派工單位（沿用全套的細分判準，不寫第二套）
_PROBE = r"""
import json, sys, unittest
tests, lib = sys.argv[1], sys.argv[2]
sys.path[:0] = [tests, lib]
import dispatch_granularity, parallel_shard, parallel_timing_cache as cache
suite = unittest.TestLoader().loadTestsFromNames(sys.argv[3:])
units = dispatch_granularity.auto_suite_dispatch_units(
    parallel_shard._flatten(suite), parallel_shard.worker_count())
seed = cache.read_json(cache.SEED_PATH)
# 最久的先派（沒量過的當最久）：排到最後會單獨拖長整體牆鐘
print("UNITS=" + json.dumps(sorted(units, key=lambda u: (-seed.get(u, float("inf")), u))))
"""


# 在受測樹的直譯器內呼叫全套 runner 自己的函式。`main()` 多一道開跑前判定而這裡沒接，
# 由測試比對 `main()` 抓出來。
_PREFLIGHT = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import run_root_unittests as R
bad = []
if R.report_min_tests_note_stale_tokens():
    bad.append("MIN_TESTS 取證敘述保鮮自檢")
if R.report_missing_third_party_prereqs() or R.suite_shard.spec_problem():
    bad.append("第三方相依齊備性／分片參數檢查")
bad += R.report_untagged_windows_skip_decorators(R._TESTS_DIR, R._PATTERN)
lib, estimate = os.path.join(sys.argv[1], "lib"), None
if os.path.isfile(os.path.join(lib, "skip_platform_estimate.py")):
    # 別平台的略過數要在探索時記下標籤才估得出；匯入失敗照炸，不得悄悄不估
    sys.path.append(lib)
    import parallel_shard, skip_platform_estimate as estimate
    estimate.install()
suite = R.discover_suite(R._TESTS_DIR)
if estimate:
    estimate.uninstall()
count = suite.countTestCases()
if count < R.MIN_TESTS:
    R.report_floor_failure(R._TESTS_DIR, count, R.MIN_TESTS, R.discovery_placeholders(suite),
                           R.missing_third_party_prereqs())
    bad.append(f"MIN_TESTS 下限：{count} < {R.MIN_TESTS}")
gaps = R.collection_gaps(suite, R._TESTS_DIR)
if gaps:
    R.report_collection_gaps(gaps, R._TESTS_DIR)
    bad += [f"收集面缺口：{g}" for g in gaps]
bad += [f"佔位測試：{mid}" for mid, _ in R.report_discovery_placeholders(suite)]
if estimate:
    for name, detail in estimate.problems(parallel_shard._flatten(suite)):
        print(detail)
        bad.append(name)
for line in bad:
    print("PREFLIGHT=" + line)
print("PREFLIGHT_DONE")
"""


@dataclass
class ItemResult:
    ok: bool
    names: set[str] = field(default_factory=set)
    tail: str = ""
    unstarted: bool = False


@dataclass
class CheckResult:
    results: dict[str, ItemResult]
    sec: float
    problems: list[str] = field(default_factory=list)  # 自動重釘擋下的格（僅 `check` 用）

    @property
    def ran(self) -> set[str]:
        return set(self.results)

    @property
    def failed(self) -> dict[str, set[str]]:
        return {i: r.names for i, r in self.results.items() if not r.ok}

    def red_names(self) -> list[str]:
        return (["repin"] if self.problems else []) + sorted(self.failed)

    def detail(self) -> list[str]:
        out = [f"重釘擋下：{p}" for p in self.problems]
        for item, names in sorted(self.failed.items()):
            word = "起不來" if self.results[item].unstarted else "紅"
            out.append(f"{word} {item}：{'; '.join(sorted(names)[:5]) or '(無測試名)'}")
            if self.results[item].tail:
                out.append(self.results[item].tail)
        return out

    def line(self) -> str:
        red = self.red_names()
        return (f"PRECHECK_VERDICT={'red' if red else 'ok'} "
                f"failed={','.join(red) or 'none'} sec={self.sec:.0f}")


def _python(tree: Path) -> str:
    found = cr.venv_python(tree / ".venv")
    return str(found) if found.is_file() else sys.executable


def _run(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> tuple[int, str]:
    try:
        p = subprocess.run(
            list(argv), cwd=cwd, env=dict(env), capture_output=True, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=SUITE_TIMEOUT_SECONDS,
            creationflags=_NOWIN, check=False,
        )  # fmt: skip
    except OSError as exc:
        return 127, f"{UNSTARTED}{exc}"
    except subprocess.SubprocessError as exc:  # 逾時：跑起來了但沒跑完，算紅不算起不來
        return 127, f"ERROR: 跑不完：{exc}"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _test_name(method: str, where: str) -> str:
    """unittest 標頭 `FAIL: m (where)` → 與全套明細同形的 test id（3.11／3.12 兩種寫法）。"""
    if method in ("setUpClass", "tearDownClass", "setUpModule", "tearDownModule"):
        return f"{method}({where})"
    full = where if where.endswith(f".{method}") else f"{where}.{method}"
    return full.removeprefix(_LOADER)


def normalize_name(name: str) -> str:
    return name.removeprefix(_LOADER)


def item_of(tree: Path, name: str) -> str | None:
    """全套的失敗測試名 → 可單獨重跑的項目（模組名或 repo 相對 pytest 檔）；認不出＝None。"""
    name = normalize_name(name)
    if "::" in name:
        path = name.split("::", 1)[0]
        for root in ("AutoClaude/", ""):
            if (tree / f"{root}{path}").is_file():
                return f"{root}{path}"
        return None
    mod = name.split(".", 1)[0]
    return mod if (tree / TESTS_DIR / f"{mod}.py").is_file() else None


def _exists(tree: Path, item: str) -> bool:
    if item in (FAST, STATIC):
        return (tree / (HOOK if item == FAST else RUNNER)).is_file()
    return (tree / (item if item.endswith(".py") else f"{TESTS_DIR}/{item}.py")).is_file()


def plan(tree: Path, changed: Sequence[str]) -> list[str]:
    """本次要跑的項目：快層、掃描清單（樹上有的）、受影響測試（import 或提到檔名，不截檔數）。"""
    affected, _capped = linuxleg.affected_tests(tree, changed, limit=None)
    wanted = [*SCAN_MODULES, *(Path(f).stem for f in affected), *mentions.items(tree, changed)]
    mods = [m for m in dict.fromkeys(wanted) if _exists(tree, m)]
    return [FAST, *([STATIC] if _exists(tree, STATIC) else []), *mods]


def _fast_layer(tree: Path, env: Mapping[str, str]) -> dict[str, ItemResult]:
    hook = tree / HOOK
    if not hook.is_file() or FAST_FLAG not in hook.read_text(encoding="utf-8", errors="replace"):
        # 不支援旗標的舊 hook 收到它會整套照跑，故寧可紅
        return {f"{FAST_PREFIX}unsupported": ItemResult(
            False, tail=f"{HOOK} 沒有 {FAST_FLAG}", unstarted=True)}
    bash = cr.find_bash()
    if bash is None:
        return {f"{FAST_PREFIX}no-bash": ItemResult(
            False, tail="找不到 Git Bash", unstarted=True)}
    rc, text = _run([bash, hook.as_posix(), FAST_FLAG], tree, env)
    if rc == 0:
        return {FAST: ItemResult(True)}
    reds = [ln.strip() for ln in text.splitlines() if "❌" in ln]
    keys = [m.group(1) or m.group(2) for ln in reds if (m := _FAST_RED.search(ln))]
    tail = "\n".join(text.splitlines()[-30:])
    dead = text.startswith(UNSTARTED)
    return {f"{FAST_PREFIX}{k}": ItemResult(False, tail=tail, unstarted=dead)
            for k in keys or [f"rc={rc}"]}


def _static(tree: Path, env: Mapping[str, str]) -> ItemResult:
    """全套開跑前那段判定。名字抹掉數字：主樹舊紅的數字跟著候選變動時仍是同一筆。"""
    rc, text = _run([_python(tree), "-c", _PREFLIGHT, str(tree / "tools")], tree / "tools", env)
    lines = text.splitlines()
    names = {re.sub(r"\d+", "N", ln[10:]) for ln in lines if ln.startswith("PREFLIGHT=")}
    done = rc == 0 and "PREFLIGHT_DONE" in lines
    # 探針自己炸掉（沒有任何判定可讀）＝起不來
    return ItemResult(done and not names, names, "\n".join(lines[-60:]),
                      unstarted=not done and not names)


def _units(tree: Path, env: Mapping[str, str], mods: list[str]) -> list[str]:
    """模組 → 派工單位（大模組拆到類別）；展開失敗＝照模組跑，一支都不少。"""
    if not mods or not (tree / "tools" / "lib" / "dispatch_granularity.py").is_file():
        return mods
    rc, text = _run(
        [_python(tree), "-c", _PROBE, str(tree / TESTS_DIR), str(tree / "tools" / "lib"), *mods],
        tree / TESTS_DIR, env)
    line = next((ln for ln in text.splitlines() if ln.startswith("UNITS=")), "")
    units = json.loads(line[6:]) if rc == 0 and line else []
    covered = {u.split(".", 1)[0] for u in units}
    return [u for u in units if u.split(".", 1)[0] in mods] + [m for m in mods if m not in covered]


def _ci_console(env: Mapping[str, str]) -> dict[str, str]:
    out = {k: v for k, v in env.items() if k != "PYTHONUTF8"}
    out["PYTHONIOENCODING"] = CI_CONSOLE_ENCODING
    return out


def _one_unit(tree: Path, env: Mapping[str, str], unit: str) -> tuple[str, bool, set[str], str]:
    """回 `(項目, 綠否, 紅的測試名, 全部輸出)`。"""
    if unit.endswith(".py"):  # pytest 項目
        rc, text = _run(*mentions.pytest_call(tree, _python(tree), unit, env))
        return unit, mentions.passed(unit, rc), set(_PYTEST_HEAD.findall(text)), text
    rc, text = _run([_python(tree), "-m", "unittest", unit], tree / TESTS_DIR, _ci_console(env))
    if rc:  # cp1252 管線把中文印成 \\uXXXX，還原成字給人讀
        text = _ESCAPED.sub(lambda m: chr(int(m.group(1), 16)), text)
    ok = rc == 0 and re.search(r"^Ran \d+ tests? in ", text, re.M) is not None
    names = {_test_name(m, w) for m, w in _UNITTEST_HEAD.findall(text)}
    return unit.split(".", 1)[0], ok, names, text


def run_items(tree: Path, env: Mapping[str, str], items: Sequence[str],
              *, workers: int | None = None) -> dict[str, ItemResult]:
    """平行跑指定項目（行程數取 `cpu_budget`，經 `parallel_shard.worker_count`）。"""
    from lib import parallel_shard  # noqa: PLC0415 — 只有真要跑才付依賴

    tree = Path(tree)
    env = dict(env)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (env.get("PYTHONPATH", ""), str(tree / TESTS_DIR), str(tree / "tools")) if p)
    env["PYTHONUTF8"] = "1"
    out: dict[str, ItemResult] = {}
    if any(i == FAST or i.startswith(FAST_PREFIX) for i in items):
        out.update(_fast_layer(tree, env))
    mods = [i for i in items if i not in (FAST, STATIC) and not i.startswith(FAST_PREFIX)]
    units = _units(tree, env, [m for m in mods if not m.endswith(".py")])
    units += [m for m in mods if m.endswith(".py")]
    with cf.ThreadPoolExecutor(max(1, workers or parallel_shard.worker_count())) as ex:
        # 靜態判定約半分鐘：佔一個行程與測試並行，不加長快檢牆鐘
        static = ex.submit(_static, tree, env) if STATIC in items else None
        for item, ok, names, text in ex.map(lambda u: _one_unit(tree, env, u), units):
            got = out.setdefault(item, ItemResult(True))
            if not ok:
                got.ok = False
                got.names |= names
                got.tail = "\n".join(text.splitlines()[-30:])
                got.unstarted = text.startswith(UNSTARTED)
        if static is not None:
            out[STATIC] = static.result()
    return out


def check(tree: Path, env: Mapping[str, str], base: str, tip: str, *,
          workers: int | None = None) -> CheckResult:
    """`tree`（已檢出 `tip`）上跑完整快檢；不在第一個紅停。"""
    start = time.monotonic()
    items = plan(Path(tree), linuxleg.changed_files(Path(tree), base, tip))
    results = run_items(tree, env, items, workers=workers)
    return CheckResult(results, time.monotonic() - start)


# ---------------------------------------------------------------- 歸屬判定
Rerun = Callable[[Path, Mapping[str, str], Sequence[str]], Mapping[str, ItemResult]]


def run_on_base(cg: cr.Git, tree: Path, env: Mapping[str, str], head: str,
                items: Sequence[str], rerun: Rerun) -> Mapping[str, ItemResult]:
    """在同一 clone 切到主樹 HEAD，只重跑紅的項目，再切回。切不過去＝空（一律算候選的紅）。"""
    back = cg.out("symbolic-ref", "--short", "HEAD")
    if not back or cg("switch", "-q", "--detach", head).returncode != 0:
        return {}
    try:
        have = list(dict.fromkeys(
            FAST if i.startswith(FAST_PREFIX) else i
            for i in items if i.startswith(FAST_PREFIX) or _exists(Path(tree), i)))
        return rerun(tree, env, have) if have else {}
    finally:
        cg("switch", "-q", back)


def attribute(candidate: Mapping[str, set[str]], base: Mapping[str, ItemResult]) -> list[str]:
    """回「候選多出來的」紅項目；空清單＝每一項在主樹 HEAD 本來就紅（同名測試也紅）。"""
    extra = []
    for item, names in sorted(candidate.items()):
        got = base.get(item)
        if got is None or got.ok or set(names) - got.names:
            extra.append(item)
    return extra


def red_precheck(pre: CheckResult,
                 on_base: Callable[[list[str]], Mapping[str, ItemResult]]
                 ) -> tuple[str, list[str], dict[str, object]]:
    """快檢紅的歸屬 → `(verdict, detail, 末行鍵值)`。起不來且主樹也一樣＝`carrier_leak`。"""
    extra = attribute(pre.failed, on_base(list(pre.failed)))
    kv: dict[str, object] = {"legs": "precheck", "failed": ",".join(extra or sorted(pre.failed))}
    if extra:
        return "red", pre.detail(), kv
    if any(pre.results[i].unstarted for i in pre.failed):
        return "carrier_leak", pre.detail(), {**kv, "why": "precheck_unstarted"}
    return "carrier_divergence", pre.detail(), kv


def red_suite(cand, found, clone: Path, pre: CheckResult | None,
              on_base: Callable[[list[str]], Mapping[str, ItemResult]]
              ) -> tuple[str, list[str], dict[str, object]]:
    """全套紅的歸屬 → `(verdict, detail, 末行鍵值)`。有測試名且認得出檔案者才回主樹 HEAD 重跑；
    否則一律算候選的紅。"""
    kv: dict[str, object] = {**found.verdict_fields()}
    items: dict[str, set[str]] = {}
    unknown = not found.failed_tests
    for name in found.failed_tests:
        item = item_of(clone, name)
        if item is None:
            unknown = True
        else:
            items.setdefault(item, set()).add(normalize_name(name))
    if pre is not None and (miss := sorted(set(items) - pre.ran)):
        kv["precheck_miss"] = "|".join(miss)
    extra = attribute(items, on_base(list(items))) if items else []
    if items and not unknown and not extra:
        return "carrier_divergence", [cand.tail], {"legs": "|".join(sorted(items)), **kv}
    if set(extra) < set(items):
        kv["main_red"] = "|".join(sorted(set(items) - set(extra)))
    return "red", [cand.tail], {"legs": "|".join(cand.red_legs), **kv}


# ---------------------------------------------------------------- 開發者端 `autopilot check`
def _copy_worktree_state(tree: Path, clone: Path) -> str:
    """把 `tree` 的未提交修改與未追蹤檔搬進 clone 並提交（驗的是「現在這個樣子」）。回問題字串。"""
    diff = subprocess.run(["git", "-C", str(tree), "diff", "--binary", "HEAD"],
                          capture_output=True, timeout=600, creationflags=_NOWIN, check=False)
    if diff.returncode != 0:
        return "git diff 失敗"
    if diff.stdout:
        done = subprocess.run(
            ["git", "-C", str(clone), "apply", "--binary", "--index", "--whitespace=nowarn"],
            input=diff.stdout, capture_output=True, timeout=600, creationflags=_NOWIN, check=False)
        if done.returncode != 0:
            return f"git apply 失敗：{done.stderr.decode('utf-8', 'replace')[-300:]}"
    for rel in cr.Git(tree).out("ls-files", "-o", "--exclude-standard", "-z").split("\0"):
        if rel and (tree / rel).is_file():
            (clone / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tree / rel, clone / rel)
    cg = cr.Git(clone)
    cg("add", "-A")
    if cg("diff", "--cached", "--quiet").returncode != 0:
        cg("-c", "user.name=autopilot", "-c", "user.email=autopilot@localhost",
           "commit", "-q", "-m", "wip: autopilot check 工作樹快照")
    return ""


def check_worktree(tree: Path, *, base: str | None = None, home: Path | None = None,
                   workers: int | None = None, emit: Callable[[str], object] = print,
                   repin_fn: Callable = repin.repin) -> CheckResult:
    """`autopilot check`：與合入同構——暫存 clone 內先套自動重釘、再跑快檢。

    選「暫存副本重釘」而非「就地跑再註記」：自動重釘會改的值（`_TREE_FILE_FLOORS`、
    `_FROZEN_GUARD_LINES` 等）在工作樹上必紅，就地跑分不出它與真紅；副本內先重釘，紅的就是
    合入時也會紅的。重釘擋下的格（需人為語意）記為 `repin` 紅，與合入的 `repin_blocked` 同判。"""
    tree = Path(tree)
    start = time.monotonic()
    main = cr.main_root(tree)
    head = cr.Git(tree).out("rev-parse", "HEAD")
    base = base or cr.Git(tree).out("merge-base", cr.Git(main).out("rev-parse", "HEAD"), head)
    tmp = Path(temp_roots.configured_tmp_root())
    clone = tmp / cr.clone_dirname(uuid.uuid4().hex[:8])
    scratch = cr.scratch_dir(clone)
    try:
        cg = cr.Git(clone)
        if (cr.make_clone(tree, clone, cr.Git(tree)).returncode != 0
                or cg("checkout", "-q", "-b", "ap-ts", head).returncode != 0):
            return CheckResult({}, time.monotonic() - start, ["暫存 clone 建不起來"])
        why = _copy_worktree_state(tree, clone)
        if why:
            return CheckResult({}, time.monotonic() - start, [why])
        problems = repin_fn(clone, os.environ)
        venv = cr.venv_source(main)
        if venv is None:
            return CheckResult({}, time.monotonic() - start, ["找不到可連結的主樹 .venv"])
        cr.link_venv(clone, venv)
        cr.write_clone_mark(clone)
        scratch.mkdir(exist_ok=True)
        env = cr.carrier_env(clone, main, os.environ, env_override=(main / ".env").is_file(),
                             scratch=scratch)
        problems += cr.carry_local_state(main, clone)
        tip = cg.out("rev-parse", "HEAD")
        emit(f"[check] base={base[:12]} head={head[:12]} 快照={tip[:12]}")
        got = check(clone, env, base, tip, workers=workers)
        return CheckResult(got.results, time.monotonic() - start, problems)
    finally:
        scratchgc.remove_root(scratch, home)
        if clone.exists() and cr.unlink_venv(clone):
            scratchgc.remove_root(clone, home)
