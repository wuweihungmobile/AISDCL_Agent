"""`autopilot merge` 的 engine-bridge 容器腿（REQ-AP-CI-12；TCS-Autopilot §10；APD §22.3 D-3）。

成因：agentconsole-ci 的 engine-bridge job（ruff＋pytest xdist＋PG18 整合）本機沒有執行者，
30 天內多次紅燈只在 CI 現形；且 Windows 本機高平行跑 DB 測試會耗盡埠（OI-20261210-021）、
假紅蓋掉真訊號。本腿在 Linux 容器內重跑 CI 同一組指令，PG18 sidecar 走私有網路。

單一真相源＝`.github/workflows/agentconsole-ci.yml`：ruff 與 pytest 兩個步驟的 `run` 文字
**逐字**取自候選 clone 的 workflow（不手抄任何指令；`cimap.pytest_commands` 負責驗它仍是
pytest 步驟）、PG 映像與環境變數、測試步驟 env 亦同。與 CI 唯一差異＝依賴安裝：映像建置期從
兩份 pyproject 裝好第三方相依，執行期離線 `pip install --no-deps --no-build-isolation -e`
（執行期無外網；PG sidecar 在 `--internal` 網路）。

模式 `AUTOSDD_ENGINE_BRIDGE_LEG_MODE=gate|observe|off`（預設 gate：本腿跑的就是 CI 的同一組
指令，沒有「受影響檔推測」那種劃界，紅就擋 ff）。前置不齊（docker 缺席、sidecar 起不來、
workflow 讀不到、建置失敗）一律誠實 skip＋原因代號，由上層計入 `uncovered`，永不偽綠。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import cimap
from . import linuxleg as ll

WORKFLOW, JOB = "agentconsole-ci", "engine-bridge"
MODE_ENV = "AUTOSDD_ENGINE_BRIDGE_LEG_MODE"
DEFAULT_MODE = "gate"
IMAGE_REPO = "autosdd-engine-bridge-leg"
DOCKERFILE = PurePosixPath("tools/act/Dockerfile.engine_bridge_leg")
# 建置上下文檔名（Dockerfile 的 COPY 名）→ repo 相對來源；標籤雜湊涵蓋這些檔，依賴一變即換標籤
CONTEXT_FILES = (
    ("engine-bridge.pyproject.toml", PurePosixPath("AgentConsole/engine-bridge/pyproject.toml")),
    ("autoclaude.pyproject.toml", PurePosixPath("AutoClaude/pyproject.toml")),
)
TIMEOUT_SECONDS = 1500  # 與 workflow 的 timeout-minutes: 25 同量級
READY_SECONDS = 90
# GitHub ubuntu-latest 為 4 vCPU；cpu_budget 讀 sched_getaffinity，所以用 cpuset 把容器釘成同核數，
# xdist worker 數才與 CI 相同（本機 20 核會開 18 worker，行程生滅類測試在該負載下逾時而假紅）。
CI_RUNNER_CPUS = 4
_PASSED = re.compile(r"(\d+) passed")
# 來源＝候選 clone 的 HEAD 淺複製（與 CI checkout 同構：有 .git、無未追蹤檔；有些測試要 git
# 倉庫）；實測 5 秒，`cp -a` 整棵（3.2 萬檔）走 Windows 綁定掛載要 5 分鐘以上，故不用 cp。
# `checkout -B main`：整合測試以 `main` 為 worktree 基底（CI 在 main 上 checkout），候選分支名不同。
# venv：conftest 在 sys.executable 旁找 aisdlc-mock-claude，所以腳本要裝進以 system-site 疊出的 venv
_SETUP = (
    "set -e; mkdir -p /tmp/w /tmp/home; git clone -q --depth 1 file:///src /tmp/w; cd /tmp/w; "
    "git checkout -q -B main; "
    "python -m venv --system-site-packages /tmp/venv; "
    'export PATH="/tmp/venv/bin:$PATH"; '
    "python -m pip install --quiet --disable-pip-version-check --no-deps "
    "--no-build-isolation -e AgentConsole/engine-bridge -e AutoClaude; "
    'aisdlc-mock-claude --version; bash -c "$1"; exec bash -c "$2"'
)


@dataclass(frozen=True)
class Spec:
    """自 workflow 讀出的腿定義（全部逐字，無手抄）。"""

    pg_image: str
    pg_env: Mapping[str, str]
    step_env: Mapping[str, str]
    ruff_run: str
    pytest_run: str


def resolve_mode(env: Mapping[str, str]) -> str:
    raw = (env.get(MODE_ENV) or "").strip().lower()
    return raw if raw in ll.MODES else DEFAULT_MODE


def _lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def image_tag(root: Path) -> str:
    """`autosdd-engine-bridge-leg:<sha12>`：Dockerfile＋兩份 pyproject 的內容雜湊（行尾正規化）。
    缺任何一檔回空字串。"""
    h = hashlib.sha256()
    try:
        for rel in (DOCKERFILE, *(r for _n, r in CONTEXT_FILES)):
            h.update(str(rel).encode() + b"\0" + _lf(Path(root) / rel) + b"\0")
    except OSError:
        return ""
    return f"{IMAGE_REPO}:{h.hexdigest()[:12]}"


def read_spec(root: Path) -> Spec:
    """workflow → `Spec`；步驟找不到或含 `${{ }}` 表達式＝CimapError（呼叫端轉 skip）。"""
    import yaml  # noqa: PLC0415 — 缺 PyYAML 時由呼叫端的 except 轉成誠實 skip

    path = Path(root) / ".github" / "workflows" / f"{WORKFLOW}.yml"
    try:
        job = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"][JOB]
        pg = job["services"]["postgres"]
        steps = job["steps"]
    except (OSError, KeyError, TypeError, yaml.YAMLError) as e:
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 讀不到：{e}") from e
    if not cimap.pytest_commands(root, WORKFLOW, JOB):
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 內找不到 python -m pytest 步驟")
    ruff = next((s for s in steps if str(s.get("run", "")).strip().startswith("ruff check")), None)
    test = next((s for s in steps if "python -m pytest" in str(s.get("run", ""))), None)
    if ruff is None or test is None:
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 缺 ruff 或 pytest 步驟")
    env = {str(k): str(v) for k, v in (test.get("env") or {}).items()}
    pg_env = {str(k): str(v) for k, v in (pg.get("env") or {}).items()}
    if any("${{" in v for v in (*env.values(), *pg_env.values())):
        raise cimap.CimapError("env 含 workflow 表達式，容器腿不展開")
    return Spec(str(pg["image"]), pg_env, env, str(ruff["run"]).strip(), str(test["run"]))


def _docker(runner: ll.Runner, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return ll._docker(runner, *args, timeout=timeout)


def build_image(
    root: Path,
    runner: ll.Runner | None = None,
    which=None,  # noqa: ANN001 — 縫與 linuxleg 同形
) -> tuple[str, str]:
    """建置（merge 內自動呼叫；可上網）。狀態同 `linuxleg.build_image`；
    上下文＝只含兩份 pyproject 的暫存目錄。"""
    runner = runner or subprocess.run
    tag = image_tag(root)
    if not tag:
        return "no_dockerfile", ""
    if (which or shutil.which)("docker") is None:
        return "docker_absent", tag
    if _docker(runner, "image", "inspect", tag).returncode == 0:
        return "exists", tag
    with tempfile.TemporaryDirectory(prefix="autosdd_engine_bridge_ctx_") as ctx:
        for name, rel in CONTEXT_FILES:
            shutil.copyfile(Path(root) / rel, Path(ctx) / name)
        proc = runner(
            ["docker", "build", "-f", str(Path(root) / DOCKERFILE), "-t", tag, ctx],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=ll.BUILD_TIMEOUT_SECONDS, creationflags=ll._NOWIN,
        )  # fmt: skip
    if proc.returncode != 0:
        tail = "\n".join(((proc.stdout or "") + (proc.stderr or "")).splitlines()[-30:])
        print(
            f"[engine_bridge_leg] docker build 失敗 rc={proc.returncode}\n{tail}", file=sys.stderr
        )
    return ("built" if proc.returncode == 0 else "failed"), tag


def container_argv(tag: str, clone: Path, spec: Spec, name: str, pg_name: str) -> list[str]:
    """測試容器 argv：與 PG 共用網路命名空間（私網；workflow 的 DSN 127.0.0.1 逐字可用）、
    來源唯讀、非 root。"""
    envs = {
        **spec.step_env,
        "TMPDIR": "/tmp",
        "HOME": "/tmp/home",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    flat = [x for k, v in envs.items() for x in ("-e", f"{k}={v}")]
    return [
        "docker", "run", "--rm", "--init", "--name", name,
        "--network", f"container:{pg_name}",
        "--user", "1000:1000",
        "--cpuset-cpus", f"0-{min(CI_RUNNER_CPUS, os.cpu_count() or 1) - 1}",
        "-v", f"{clone}:/src:ro",
        "--tmpfs", "/tmp:exec,mode=1777,size=4g",
        *flat,
        tag, "sh", "-c", _SETUP, "sh", spec.ruff_run, spec.pytest_run,
    ]  # fmt: skip


def _sidecar(runner, spec: Spec, net: str, pg: str) -> bool:
    """起私網（`--internal`：無外網）上的 PG sidecar 並等 TCP 就緒；任何一步失敗回 False。"""
    if _docker(runner, "network", "create", "--internal", net).returncode != 0:
        return False
    env = [x for k, v in spec.pg_env.items() for x in ("-e", f"{k}={v}")]
    up = _docker(
        runner, "run", "-d", "--name", pg, "--network", net,
        "--tmpfs", "/var/lib/postgresql", *env, spec.pg_image,
    )  # fmt: skip
    if up.returncode != 0:
        return False
    user, db = spec.pg_env.get("POSTGRES_USER", "postgres"), spec.pg_env.get("POSTGRES_DB", "")
    # `-h 127.0.0.1`：初始化期的暫時伺服器只聽 unix socket，預設 pg_isready 會誤報就緒
    probe = ["exec", pg, "pg_isready", "-h", "127.0.0.1", "-U", user, *(["-d", db] if db else [])]
    deadline = time.monotonic() + READY_SECONDS
    while time.monotonic() < deadline:
        if _docker(runner, *probe, timeout=30).returncode == 0:
            return True
        time.sleep(1)
    return False


def _classify(rc: int, text: str, base: ll.LegResult) -> ll.LegResult:
    base.tail = "\n".join(text.splitlines()[-40:])
    if rc != 0:
        base.value = "red"
    elif sum(int(n) for n in _PASSED.findall(text)) <= 0:
        base.value, base.reason = "skip", "no_tests"  # 0 支通過＝沒驗到東西，不是綠
    else:
        base.value = "ok"
    return base


def run_leg(
    clone: Path,
    *,
    mode: str = DEFAULT_MODE,
    runner: ll.Runner | None = None,
    which=None,  # noqa: ANN001
    guard: ll.Guard | None = None,
    auto_build: bool = True,
) -> ll.LegResult:
    """在候選 `clone` 上跑 engine-bridge 腿；回結局（`name='engine_bridge'`）。不改任何檔。"""
    runner = runner or subprocess.run
    res = ll.LegResult("skip", mode=mode, img=image_tag(clone), name="engine_bridge")
    if mode == "off":
        res.reason = "mode_off"
        return res
    try:
        spec = read_spec(clone)
    except (cimap.CimapError, ImportError) as e:
        print(f"[engine_bridge_leg] workflow 讀不到：{e}", file=sys.stderr)
        res.reason = "workflow_unreadable"
        return res
    if (which or shutil.which)("docker") is None:
        res.reason = "docker_absent"
        return res
    try:
        info = _docker(runner, "info", "--format", "{{.OSType}}")
        if info.returncode != 0:
            res.reason = "docker_absent"
            return res
        if info.stdout.strip() != "linux":
            res.reason = "non_linux_capable"
            return res
        if not res.img:
            res.reason = "no_image"
            return res
        if _docker(runner, "image", "inspect", res.img).returncode != 0:
            if not auto_build:
                res.reason = "no_image"
                return res
            status, _t = build_image(clone, runner, which)
            if status not in ("built", "exists"):
                print(
                    f"[engine_bridge_leg] 映像 {res.img} 自動建置失敗（{status}）", file=sys.stderr
                )
                res.reason = "build_failed"
                return res
    except (OSError, subprocess.TimeoutExpired):
        res.reason = "docker_absent"
        return res
    uid = uuid.uuid4().hex[:8]
    net, pg, run = (f"autosdd-engine-bridge-leg-{k}-{uid}" for k in ("net", "pg", "run"))
    box: dict[str, object] = {}

    def body() -> int:
        try:
            if not _sidecar(runner, spec, net, pg):
                box["sidecar"] = True
                return 0
            box["proc"] = runner(
                container_argv(res.img, Path(clone), spec, run, pg),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=TIMEOUT_SECONDS, creationflags=ll._NOWIN,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            box["timeout"] = f"容器逾時（{TIMEOUT_SECONDS}s）已移除"
        finally:  # 無論成敗都清：測試容器、PG、私網（先容器後網路）
            _docker(runner, "rm", "-f", run, pg, timeout=60)
            _docker(runner, "network", "rm", net, timeout=60)
        return 0

    (guard or ll._default_guard)(body)
    if "sidecar" in box:
        print("[engine_bridge_leg] PG sidecar 未就緒，本腿沒有執行", file=sys.stderr)
        res.reason = "sidecar_failed"
        return res
    if "timeout" in box:
        res.value, res.tail = "red", str(box["timeout"])
        return res
    proc = box.get("proc")
    if not isinstance(proc, subprocess.CompletedProcess):
        res.value, res.tail = "red", "suite_lock 逾時未取得，engine-bridge 腿沒有執行"
        return res
    return _classify(proc.returncode, (proc.stdout or "") + (proc.stderr or ""), res)
