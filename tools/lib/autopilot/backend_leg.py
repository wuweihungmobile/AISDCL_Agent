"""`autopilot merge` 的 AgentConsole backend 容器腿（REQ-AP-CI-12 AT-CI-12-2；APD §22.3 D-4）。

成因：agentconsole-ci 的 backend job（Gradle clean build：單元＋Testcontainers 整合＋Checkstyle＋
JaCoCo）本機沒有執行者，12-10 的 backend 紅燈（CI 42820053546）只在 CI 現形。可行性實測
（2026-12-15，Docker Desktop／WSL2）：Gradle 容器掛 `/var/run/docker.sock`、
`TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal` 即可跑 Testcontainers 兄弟容器；
2583 測試、牆鐘 7 分 39 秒（含首次下載依賴）。故本腿接上，不登記 `none:no_local_toolchain`。

與其他容器腿的差異（誠實列出）：Gradle 解依賴要外網，所以本腿**執行期有網路**（CI 亦然）；
掛 docker.sock＝容器可操作本機 Docker，故只跑「候選 clone 的 `git archive HEAD`」（唯讀 tar 檔
掛入、解到 tmpfs），不掛原始碼目錄。指令（`sh gradlew …`）、工作目錄、JDK 版本逐字取自 workflow。

模式 `AUTOSDD_BACKEND_LEG_MODE=observe|gate|off`（預設 observe：只有一次實測、尚無累積誤紅率，
先不擋 ff；紅仍印在末行並計入已覆蓋）。前置不齊一律 skip＋原因代號，由上層計入 `uncovered`。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

from . import cimap
from . import linuxleg as ll

WORKFLOW, JOB = "agentconsole-ci", "backend"
MODE_ENV = "AUTOSDD_BACKEND_LEG_MODE"
DEFAULT_MODE = "observe"
GRADLE_CACHE_VOLUME = "autosdd-backend-leg-gradle-cache"
TIMEOUT_SECONDS = 1800  # 與 workflow 的 timeout-minutes: 30 同量級
PULL_TIMEOUT_SECONDS = 900
_OK_MARK = "BUILD SUCCESSFUL"
_SETUP = (
    "set -e; mkdir -p /tmp/w; tar -x -f /src.tar -C /tmp/w; "
    'cd "/tmp/w/$1"; export GRADLE_USER_HOME=/gradle-cache; exec sh -c "$2"'
)


def resolve_mode(env: Mapping[str, str]) -> str:
    raw = (env.get(MODE_ENV) or "").strip().lower()
    return raw if raw in ll.MODES else DEFAULT_MODE


def read_spec(root: Path) -> tuple[str, str, str]:
    """workflow → (JDK 映像, 工作目錄, gradle 指令)；逐字，讀不到＝CimapError。"""
    import yaml  # noqa: PLC0415 — 缺 PyYAML 由呼叫端轉成誠實 skip

    path = Path(root) / ".github" / "workflows" / f"{WORKFLOW}.yml"
    try:
        steps = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"][JOB]["steps"]
    except (OSError, KeyError, TypeError, yaml.YAMLError) as e:
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 讀不到：{e}") from e
    java = next((s for s in steps if "setup-java" in str(s.get("uses", ""))), None)
    build = next((s for s in steps if str(s.get("run", "")).strip().startswith("sh gradlew")), None)
    if java is None or build is None:
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 缺 setup-java 或 gradlew 步驟")
    version = str((java.get("with") or {}).get("java-version", "")).strip()
    workdir = str(build.get("working-directory", "")).strip()
    if not version or not workdir or "${{" in version + workdir:
        raise cimap.CimapError(f"{WORKFLOW}/{JOB} 的 java-version／working-directory 不可解")
    return f"eclipse-temurin:{version}-jdk", workdir, str(build["run"]).strip()


def container_argv(image: str, archive: Path, workdir: str, cmd: str, name: str) -> list[str]:
    """argv：唯讀 tar 來源、docker.sock（Testcontainers）、Gradle 快取走具名 volume。"""
    return [
        "docker", "run", "--rm", "--name", name,
        "-v", f"{archive}:/src.tar:ro",
        "-v", "/var/run/docker.sock:/var/run/docker.sock",
        "-v", f"{GRADLE_CACHE_VOLUME}:/gradle-cache",
        "--add-host", "host.docker.internal:host-gateway",
        "-e", "TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal",
        "-e", "TESTCONTAINERS_RYUK_DISABLED=true",
        "--tmpfs", "/tmp:exec,mode=1777,size=6g",
        image, "sh", "-c", _SETUP, "sh", workdir, cmd,
    ]  # fmt: skip


def _archive(clone: Path, runner: ll.Runner, dest: Path) -> bool:
    proc = runner(
        ["git", "-C", str(clone), "archive", "HEAD", "-o", str(dest)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=ll._NOWIN,
    )  # fmt: skip
    return proc.returncode == 0 and dest.is_file()


def _classify(rc: int, text: str, base: ll.LegResult) -> ll.LegResult:
    base.tail = "\n".join(text.splitlines()[-40:])
    if rc != 0:
        base.value = "red"
    elif _OK_MARK not in text:
        base.value, base.reason = "skip", "no_tests"  # 沒看到成功標記＝沒驗到，不是綠
    else:
        base.value = "ok"
    return base


def run_leg(
    clone: Path,
    *,
    mode: str = DEFAULT_MODE,
    runner: ll.Runner | None = None,
    which=None,  # noqa: ANN001 — 縫與 linuxleg 同形
    guard: ll.Guard | None = None,
) -> ll.LegResult:
    """在候選 `clone` 上跑 backend 腿；回結局（`name='agentconsole_backend'`）。不改任何檔。"""
    runner = runner or subprocess.run
    res = ll.LegResult("skip", mode=mode, name="agentconsole_backend")
    if mode == "off":
        res.reason = "mode_off"
        return res
    try:
        image, workdir, cmd = read_spec(clone)
    except (cimap.CimapError, ImportError) as e:
        print(f"[backend_leg] workflow 讀不到：{e}", file=sys.stderr)
        res.reason = "workflow_unreadable"
        return res
    res.img = image
    if (which or shutil.which)("docker") is None:
        res.reason = "docker_absent"
        return res
    try:
        info = ll._docker(runner, "info", "--format", "{{.OSType}}")
        if info.returncode != 0:
            res.reason = "docker_absent"
            return res
        if info.stdout.strip() != "linux":
            res.reason = "non_linux_capable"
            return res
        if ll._docker(runner, "image", "inspect", image).returncode != 0:
            pull = ll._docker(runner, "pull", image, timeout=PULL_TIMEOUT_SECONDS)
            if pull.returncode != 0:
                print(f"[backend_leg] 映像 {image} 拉取失敗", file=sys.stderr)
                res.reason = "build_failed"
                return res
    except (OSError, subprocess.TimeoutExpired):
        res.reason = "docker_absent"
        return res
    name = f"autosdd-backend-leg-run-{uuid.uuid4().hex[:8]}"
    box: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="autosdd_backend_leg_") as tmp:
        archive = Path(tmp) / "candidate.tar"
        if not _archive(Path(clone), runner, archive):
            print("[backend_leg] git archive 失敗，本腿沒有執行", file=sys.stderr)
            res.reason = "workflow_unreadable"
            return res

        def body() -> int:
            try:
                box["proc"] = runner(
                    container_argv(image, archive, workdir, cmd, name),
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=TIMEOUT_SECONDS, creationflags=ll._NOWIN,
                )  # fmt: skip
            except subprocess.TimeoutExpired:
                box["timeout"] = f"容器逾時（{TIMEOUT_SECONDS}s）已移除"
            finally:
                ll._docker(runner, "rm", "-f", name, timeout=60)
            return 0

        (guard or ll._default_guard)(body)
    if "timeout" in box:
        res.value, res.tail = "red", str(box["timeout"])
        return res
    proc = box.get("proc")
    if not isinstance(proc, subprocess.CompletedProcess):
        res.value, res.tail = "red", "suite_lock 逾時未取得，backend 腿沒有執行"
        return res
    return _classify(proc.returncode, (proc.stdout or "") + (proc.stderr or ""), res)
