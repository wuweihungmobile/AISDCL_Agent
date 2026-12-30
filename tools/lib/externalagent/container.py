"""容器邊界：映像、原始碼快照、docker argv、匯出、移除（TCS §4；H1～H4）。

工作者看得到的只有兩樣：唯讀的 `runs/<id>/in/`（含該提交的淺裸庫）與這次專屬的 volume；
它沒有網路，對外只經同一個 volume 上的中繼容器（TCS §15；H25）。
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from .records import Deps, Refused
from .relay import KEY_ENV

PREFIX = "autosdd-ea-"
LABEL = "autosdd.extagent"
IMAGE_REPO = "autosdd-extagent"
BASE_REPO = "autosdd-linuxleg"      # 標籤規則與 `lib/autopilot/linuxleg.image_tag` 相同（測試鎖住）
ACT_DIR = Path(__file__).resolve().parents[3] / "tools" / "act"
DOCKERFILE = ACT_DIR / "Dockerfile.extagent"
BASE_DOCKERFILE = ACT_DIR / "Dockerfile.linuxleg"
BUILD_TIMEOUT = 1200
EXPORT_TIMEOUT = 300
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
_LIMITS = ("--user", "1000:1000", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--cpus", "4", "--memory", "8g", "--pids-limit", "512")


def _lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def base_tag() -> str:
    return f"{BASE_REPO}:{hashlib.sha256(_lf(BASE_DOCKERFILE)).hexdigest()[:12]}"


def image_tag() -> str:
    digest = hashlib.sha256(_lf(DOCKERFILE) + base_tag().encode()).hexdigest()[:12]
    return f"{IMAGE_REPO}:{digest}"


def _docker(deps: Deps, *args: str, timeout: float = 60,
            **kwargs) -> subprocess.CompletedProcess:
    try:
        return deps.run(["docker", *args], capture_output=True, stdin=subprocess.DEVNULL,
                        timeout=timeout, **kwargs)
    except FileNotFoundError as exc:
        raise Refused("docker_absent") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(args, 125, b"", type(exc).__name__.encode())


def _has_image(deps: Deps, tag: str) -> bool:
    return _docker(deps, "image", "inspect", "--format", "ok", tag).returncode == 0


def _build(deps: Deps, dockerfile: Path, tag: str, *extra: str) -> None:
    got = _docker(deps, "build", *extra, "-f", str(dockerfile), "-t", tag, str(ACT_DIR),
                  timeout=BUILD_TIMEOUT)
    if got.returncode:
        raise Refused("image_build", tag)


def ensure_image(deps: Deps) -> str:
    """回工作者映像標籤；缺就建（先底映像）。Docker 不在或引擎沒開＝`docker_absent`。"""
    if _docker(deps, "version", "--format", "{{.Server.Version}}").returncode:
        raise Refused("docker_absent")
    tag = image_tag()
    if _has_image(deps, tag):
        return tag
    base = base_tag()
    if not _has_image(deps, base):
        _build(deps, BASE_DOCKERFILE, base)
    _build(deps, DOCKERFILE, tag, "--build-arg", f"BASE={base}")
    return tag


def snapshot(deps: Deps, repo: Path, base: str, dest: Path) -> None:
    """只含 `base` 這一個提交的裸庫（追蹤檔；沒有未追蹤的 `.env`、沒有歷史、沒有遠端）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    steps = (["git", "init", "-q", "--bare", "-b", "main", str(dest)],
             ["git", "-C", str(dest), "fetch", "-q", "--depth", "1",
              Path(repo).resolve().as_uri(), base],
             ["git", "-C", str(dest), "update-ref", "refs/heads/main", base])
    for argv in steps:
        got = deps.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
        if got.returncode:
            raise Refused("snapshot", got.stderr.decode("utf-8", "replace")[-200:])


def _head(run_id: str, name: str) -> list[str]:
    return ["docker", "run", "--rm", "--init", "--name", name, "--label", f"{LABEL}={run_id}",
            *_LIMITS]


def work_argv(tag: str, run_id: str, in_dir: Path, env_names: list) -> list:
    """工作者容器：無網路。環境只帶名稱（值在 docker CLI 子行程的 env 裡，不進 argv）。"""
    env = [part for name in env_names for part in ("-e", name)]
    return [*_head(run_id, PREFIX + run_id), "--network", "none", "-v", f"{in_dir}:/in:ro",
            "-v", f"{PREFIX}{run_id}:/work", *env, tag, "python3", "/in/entry.py", "work"]


def relay_argv(tag: str, run_id: str, in_dir: Path, fake: bool) -> list:
    """中繼容器（背景）：唯一持金鑰；假供應商的上游在它自己裡面，所以也不給網路。"""
    head = _head(run_id, f"{PREFIX}{run_id}-r")
    head.insert(2, "-d")
    net = ["--network", "none"] if fake else []
    return [*head, *net, "-v", f"{in_dir}:/in:ro", "-v", f"{PREFIX}{run_id}:/work",
            "-e", KEY_ENV, tag, "python3", "/in/relay.py"]


@contextlib.contextmanager
def relay(deps: Deps, tag: str, run_id: str, in_dir: Path, env: dict, fake: bool, log: Path):
    """起中繼、把它的紀錄串到 `log`；離開時移除本件全部容器。`env` 是帶金鑰的 docker CLI 環境。"""
    got = _docker(deps, *relay_argv(tag, run_id, in_dir, fake)[1:], timeout=120, env=env)
    if got.returncode:
        remove(deps, run_id)
        raise Refused("relay_start", got.stderr.decode("utf-8", "replace")[-200:])
    with log.open("ab") as out:
        follow = deps.popen(["docker", "logs", "-f", f"{PREFIX}{run_id}-r"],
                            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        try:
            yield
        finally:
            remove(deps, run_id)
            try:
                follow.wait(timeout=15)
            except subprocess.TimeoutExpired:
                follow.kill()


def write_inputs(in_dir: Path, task, system: str, fake: bool) -> None:
    """容器的唯讀輸入（`job.json` 另寫）。上一段的隱藏測試與差異檔不得給工作者看。"""
    shutil.rmtree(in_dir / "hidden", ignore_errors=True)
    (in_dir / "changes.patch").unlink(missing_ok=True)
    (in_dir / "brief.md").write_bytes(Path(task.path).read_bytes())
    (in_dir / "system.md").write_text(system, encoding="utf-8", newline="\n")
    for name in ("entry.py", "relay.py", "fakebackend.py"):
        shutil.copyfile(Path(__file__).with_name(name), in_dir / name)
    if fake:
        scenario = (Path(task.path).parent / task.fake_scenario if task.fake_scenario else None)
        data = scenario.read_bytes() if scenario and scenario.is_file() else b'{"turns": []}'
        (in_dir / "scenario.json").write_bytes(data)
    (in_dir / "hb").write_text("0", encoding="utf-8")


def check_argv(tag: str, run_id: str, i: int, in_dir: Path) -> list:
    """覆驗容器：無網路、不掛 volume、不帶任何環境變數。"""
    return [*_head(run_id, f"{PREFIX}{run_id}-v{i}"), "--network", "none",
            "-v", f"{in_dir}:/in:ro", tag, "python3", "/in/entry.py", "verify", str(i)]


def export_argv(tag: str, run_id: str, in_dir: Path) -> list:
    return [*_head(run_id, f"{PREFIX}{run_id}-x"), "--network", "none", "-v", f"{in_dir}:/in:ro",
            "-v", f"{PREFIX}{run_id}:/work", tag, "python3", "/in/entry.py", "export"]


def export(deps: Deps, tag: str, run_id: str, in_dir: Path) -> tuple[bytes, str | None]:
    """`(差異檔, 報告)`；容器失敗、逾時或輸出讀不懂＝`(b"", None)`。"""
    try:
        got = deps.run(export_argv(tag, run_id, in_dir), capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=EXPORT_TIMEOUT)
        if got.returncode:
            return b"", None
        data = json.loads(got.stdout)
        report = data.get("report")
        text = None if report is None else base64.b64decode(report).decode("utf-8", "replace")
        return base64.b64decode(data["patch"]), text
    except subprocess.TimeoutExpired:
        remove(deps, run_id)
        return b"", None
    except (OSError, ValueError, KeyError, TypeError):
        return b"", None


def remove(deps: Deps, run_id: str, *, volume: bool = False) -> None:
    """只刪名稱 `autosdd-ea-<id>` 開頭、且本機有這件紀錄的容器（與 volume）。"""
    if not _ID.match(run_id) or not (deps.run_dir(run_id) / "record.json").is_file():
        return
    name = PREFIX + run_id
    try:
        listed = _docker(deps, "ps", "-a", "--filter", f"label={LABEL}={run_id}",
                         "--format", "{{.Names}}")
        mine = [n for n in listed.stdout.decode("utf-8", "replace").split()
                if n == name or n.startswith(name + "-")]
        if mine:
            _docker(deps, "rm", "-f", *mine)
        if volume:
            _docker(deps, "volume", "rm", "-f", name)
    except Refused:
        return                      # 沒有 docker 就沒有東西可刪
