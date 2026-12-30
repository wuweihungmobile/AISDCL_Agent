"""`autopilot merge` 的 Linux 腿（REQ-AP-CI-06；ADR-XPLAT-018 §6 D6；TCS-Autopilot §9）。

成因（2026-12-08 實證）：Windows 全套綠、推上去 Linux／macOS CI 紅（路徑上限、無 `.venv`、CRLF、
工具缺席…）。本檔在 Windows 全套之後、ff 之前，用固定映像在容器內只跑「受影響的測試檔」，把
Linux 才會現形的紅提早到本機。映像標籤規則（Dockerfile 內容雜湊）只在本檔；**執行**一律無網路
（`--network none`），缺什麼就誠實 `skip`，**永不偽綠**。WP-PD-3 增修：映像缺席時 merge 內自動
建置一次（只有建置可上網；建置失敗＝skip `build_failed` 並出聲、計入 `uncovered`），不再靜默 skip。

模式 `AUTOSDD_LINUX_LEG_MODE=observe|gate|off`（預設 gate：紅擋 ff；observe：只記錄）。紅了先重跑
一次、兩次都紅才算紅（`linuxretry`）；改 gate 的理由在 APD §21.6。受影響檔算法只做**一層** import
展開（變更模組 → import 它的測試檔）；動態載入（importlib、子行程）看不見，是已知劃界。
"""

from __future__ import annotations

import ast
import hashlib
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import linuxretry

MODE_ENV = "AUTOSDD_LINUX_LEG_MODE"
MODES = ("observe", "gate", "off")
DEFAULT_MODE = "gate"
VALUES = ("ok", "red", "skip")
REASONS = (
    "docker_absent",
    "no_image",
    "no_affected",
    "no_tests",
    "mode_off",
    "non_linux_capable",
    "build_failed",  # 映像缺席、merge 內自動建置失敗（WP-PD-3；大聲 skip，計入 uncovered）
    "workflow_unreadable",  # 容器腿的指令取自 workflow，讀不到＝不猜、不手抄
    "sidecar_failed",  # engine-bridge 腿的 PG sidecar 起不來／未就緒
)
IMAGE_REPO = "autosdd-linuxleg"
DOCKERFILE = PurePosixPath("tools/act/Dockerfile.linuxleg")
TESTS_DIR = PurePosixPath("tools/tests")
MAX_FILES = 60
TIMEOUT_SECONDS = 900  # 容器牆鐘；全集 15 分鐘級，受影響腿必須明顯短於全套
BUILD_TIMEOUT_SECONDS = 1200  # 自動建置牆鐘（可上網；逾時＝建置失敗，不是卡住 merge）
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

Runner = Callable[..., subprocess.CompletedProcess]
Guard = Callable[[Callable[[], int]], int]

# 容器內暫存根與 macOS runner 同深（OI-20261226-015）：mac 的 TMPDIR 是 48 字元、解析後多 `/private`
# 是 56；暫存根太淺就重現不出「路徑上限」那類紅。上層放符號連結＝mac 的 `/var` → `/private/var`。
_TMP_REAL, _TMP_LINK = "/tmp/private", "/tmp/t"
_TMP_DEPTH = "folders/zz/zyxvpxvq6csfxvn_n0000000000000/T"
REAL_TMP_ROOT = f"{_TMP_REAL}/{_TMP_DEPTH}"
TMP_ROOT = f"{_TMP_LINK}/{_TMP_DEPTH}"
# CI 經 `run_root_unittests` 跑，暫存根外面多一層 `suite_tmp_<8 碼>/`（`fence_enter`）；腿直接跑
# `unittest`，不補這層的話假家目錄與假 repo 各短 19 字元，路徑上限紅照樣重現不出來。
FENCE_NAME = "suite_tmp_linuxleg"
# 容器內：唯讀來源以 git clone 取進 tmpfs（同 engine_bridge 腿；`cp -a` 3.4 萬檔走 Windows 綁定
# 掛載要 10 分鐘，牆鐘大半耗在複製）。含完整歷史（根層測試查 git log）。
# 非 root、無網路、不掛 `.venv`；解譯器與第三方相依全在映像內。每檔一個行程、平行跑（worker 數取
# SSOT `cpu_budget`）：60 檔擠在單一行程序列跑，機器一忙就撞容器牆鐘。綠的輸出先印、紅的排最後，
# 末行列紅檔名（上層只留尾段）。
_SCRIPT = (
    f"set -e; mkdir -p /tmp/w /tmp/home /tmp/leg {REAL_TMP_ROOT}/{FENCE_NAME}; "
    # 暫存根走符號連結（macOS 的 `/var` 就是）：沒解析真路徑的比對在此現形（OI-20261225-009）
    f"ln -s {_TMP_REAL} {_TMP_LINK}; export TMPDIR={TMP_ROOT}/{FENCE_NAME}; "
    "git clone -q file:///src /tmp/w; "
    "cd /tmp/w/tools/tests; w=${LEG_WORKERS:-$(python3 ../lib/cpu_budget.py --legs 1)}; "
    'echo "[cpu_budget] linux-leg workers=$w"; '
    """printf '%s\\n' "$@" | xargs -P "$w" -I{} sh -c """
    """'python3 -m unittest {} >/tmp/leg/{}.log 2>&1 || touch /tmp/leg/{}.red'; red=; """
    'for m in "$@"; do if [ -e /tmp/leg/$m.red ]; then red="$red $m"; '
    "else cat /tmp/leg/$m.log; fi; done; "
    'for m in $red; do echo "== 紅：$m"; tail -n 30 /tmp/leg/$m.log; done; '
    'if [ -n "$red" ]; then echo "linuxleg 紅檔：$red"; exit 1; fi'
)
_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
_SKIPPED = re.compile(r"skipped=(\d+)")


@dataclass
class LegResult:
    """Linux 腿結局；`fields()` 即併入 `MERGE_VERDICT=` 末行的鍵值。"""

    value: str  # ok | red | skip
    reason: str = ""  # skip 的原因代號（REASONS）
    img: str = ""
    files: int = 0
    capped: bool = False
    tail: str = ""
    mode: str = DEFAULT_MODE
    retried: int = 0  # 第一次紅、重跑的檔數（0＝沒重跑）
    name: str = "linux"  # 末行鍵前綴；engine_bridge 腿共用本結局型別（WP-PD-3）

    @property
    def label(self) -> str:
        """`MERGE_VERDICT=red legs=` 的腿名。"""
        return self.name

    @property
    def blocks(self) -> bool:
        """只有 gate 模式下的紅會擋 ff；observe 的紅只記錄。"""
        return self.mode == "gate" and self.value == "red"

    def fields(self) -> dict[str, object]:
        p = self.name
        out: dict[str, object] = {p: self.value}
        if self.value == "skip":
            out[f"{p}_reason"] = self.reason
        if self.img:
            out[f"{p}_img"] = self.img
        if self.files:
            out[f"{p}_files"] = self.files
        if self.capped:
            out[f"{p}_capped"] = 1
        if self.retried:
            out[f"{p}_retried"] = self.retried
        return out


def resolve_mode(env: Mapping[str, str], *, force: bool = False) -> str:
    """環境 → 模式；未知值＝預設 gate。`force`（`--linux-affected`）把 off 升回預設。"""
    raw = (env.get(MODE_ENV) or "").strip().lower()
    mode = raw if raw in MODES else DEFAULT_MODE
    return DEFAULT_MODE if force and mode == "off" else mode


def dockerfile_digest(root: Path) -> str:
    """Dockerfile 內容 sha256 前 12 碼；行尾先正規化為 LF（autocrlf 不得改標籤）。缺檔回空字串。"""
    path = Path(root) / DOCKERFILE
    try:
        data = path.read_bytes().replace(b"\r\n", b"\n")
    except OSError:
        return ""
    return hashlib.sha256(data).hexdigest()[:12]


def image_tag(root: Path) -> str:
    """映像標籤規則的唯一實作：`autosdd-linuxleg:<Dockerfile sha12>`；缺 Dockerfile 回空字串。"""
    digest = dockerfile_digest(root)
    return f"{IMAGE_REPO}:{digest}" if digest else ""


def _candidates(rel: str) -> tuple[list[str], bool]:
    """變更的非測試 `.py` → 可能被 import 的點名（含 `lib.`／`tools.` 前綴形）與是否套件 init。"""
    p = PurePosixPath(rel)
    if p.suffix != ".py":
        return [], False
    parts = list(p.with_suffix("").parts)
    if parts[:2] == ["tools", "lib"] and len(parts) > 2:
        sub, roots = parts[2:], ("", "lib.")
    elif parts[:2] == ["tools", "tests"] and len(parts) == 3:  # 測試共用輔助（_platform_helpers…）
        sub, roots = parts[2:], ("",)
    elif parts[:1] == ["tools"] and len(parts) == 2:
        sub, roots = parts[1:], ("", "tools.")
    else:
        return [], False
    is_init = sub[-1] == "__init__"
    dotted = ".".join(sub[:-1] if is_init else sub)
    return ([r + dotted for r in roots] if dotted else []), is_init


def _imported_names(source: str) -> set[str]:
    """一個檔案 import 的完整點名（`from a import b` 同時記 `a` 與 `a.b`；相對 import 不算）。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def affected_tests(
    root: Path, changed: Sequence[str], limit: int | None = MAX_FILES
) -> tuple[list[str], bool]:
    """變更檔清單 →（受影響的 `tools/tests/test_*.py`；是否截斷）。`limit=None` 不截（`precheck`）。

    改過的測試檔（仍存在者）排最前、一律入列；改過的 `tools/lib`／`tools/` 模組 → import 它的
    測試檔，補到 `limit` 為止。WHY：剛寫的測試最可能綁死平台；照檔名排序截斷，`test_s*` 整批
    沒在 Linux 跑過，到 GitHub 才紅（2026-12-30 預跑 52686057367：時區與平台共 4 支）。"""
    root = Path(root)
    tests_dir = root / TESTS_DIR
    direct: set[str] = set()
    indirect: set[str] = set()
    wanted: list[tuple[list[str], bool]] = []
    for rel in changed:
        p = PurePosixPath(rel)
        if p.parent == TESTS_DIR and p.name.startswith("test_") and p.suffix == ".py":
            if (root / rel).is_file():
                direct.add(rel)
        else:
            cands, is_init = _candidates(rel)
            if cands:
                wanted.append((cands, is_init))
    if wanted and tests_dir.is_dir():
        for path in sorted(tests_dir.glob("test_*.py")):
            names = _imported_names(path.read_text(encoding="utf-8", errors="replace"))
            if any(
                n == c or (init and n.startswith(c + "."))
                for cands, init in wanted
                for c in cands
                for n in names
            ):
                indirect.add(f"{TESTS_DIR}/{path.name}")
    rest = sorted(indirect - direct)
    room = len(rest) if limit is None else max(0, limit - len(direct))
    return [*sorted(direct), *rest[:room]], len(rest) > room


def changed_files(clone: Path, base: str, tip: str, runner: Runner | None = None) -> list[str]:
    """`base..tip` 變更的檔（含刪除）；讀不到＝空清單（上層判 no_affected，不偽綠）。"""
    proc = (runner or subprocess.run)(
        ["git", "-C", str(clone), "diff", "--name-only", "-z", f"{base}..{tip}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NOWIN,
    )
    return [p for p in proc.stdout.split("\0") if p] if proc.returncode == 0 else []


def container_argv(
    tag: str, clone: Path, files: Sequence[str], name: str, workers: int | None = None
) -> list[str]:
    """`docker run` 的 argv：用完即棄、無網路、來源唯讀、tmpfs 暫存、不掛 `.venv`、非 root。

    `--init`：讓 tini 當 PID 1（與 engine_bridge 腿同）。沒有它時 `exec python3` 自己是 PID 1：
    ①孤兒孫行程被收養給不收屍的 python，砍樹後仍以殭屍態「活著」（test_openitems_run_died）；
    ②測試以 `os.getpid()==1` 對撞 `holder.live_other(sid, 1)` 的哨兵值（test_sessionctl_watch）。"""
    mods = [PurePosixPath(f).stem for f in files]
    pin = [] if workers is None else ["-e", f"LEG_WORKERS={workers}"]
    return [
        "docker", "run", "--rm", "--init", "--name", name,
        "--network", "none",
        "--user", "1000:1000",
        "-v", f"{clone}:/src:ro",
        "--tmpfs", "/tmp:exec,mode=1777,size=4g",
        "-e", "TMPDIR=/tmp", "-e", "HOME=/tmp/home", "-e", f"AUTOSDD_TEST_TMP_ROOT={TMP_ROOT}",
        "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONUTF8=1",
        *pin, tag, "sh", "-c", _SCRIPT, "sh", *mods,
    ]  # fmt: skip


def _default_guard(body: Callable[[], int]) -> int:
    from lib import suite_lock  # noqa: PLC0415 — 只有真要跑容器才付依賴

    return suite_lock.guard(body)


def _docker(runner: Runner, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return runner(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_NOWIN,
    )


def _classify_run(rc: int, text: str, base: LegResult) -> LegResult:
    """容器輸出 → 結局：rc≠0＝red；rc=0 但沒跑到測試（0 支、全 skip、無摘要行）＝skip，不是 ok。"""
    tail = "\n".join(text.splitlines()[-40:])
    base.tail = tail
    ran = _RAN.findall(text)
    if rc != 0:
        base.value = "red"
        return base
    skipped = sum(int(n) for n in _SKIPPED.findall(text))
    if sum(int(n) for n in ran) - skipped <= 0:  # 每檔一份摘要行，要加總
        base.value, base.reason = "skip", "no_tests"
        return base
    base.value = "ok"
    return base


def run_leg(
    clone: Path,
    base: str,
    tip: str,
    *,
    mode: str = DEFAULT_MODE,
    runner: Runner | None = None,
    which: Callable[[str], str | None] = shutil.which,
    guard: Guard | None = None,
    auto_build: bool = True,
) -> LegResult:
    """在 `clone` 上對 `base..tip` 的受影響測試檔跑容器；只回結局，不改任何檔。

    映像缺席時自動建置一次（`auto_build`；WP-PD-3／MU-PD-7：缺映像不得靜默 skip——這正是 Linux 紅
    漏到 CI 的洞）：建置可上網，**執行**仍 `--network none`；建置失敗＝skip `build_failed` 並在
    stderr 出聲，由上層計入 `uncovered`。`auto_build=False` 保留舊行為（缺標籤＝skip `no_image`）。

    前置不齊一律 skip 並寫明原因（docker 缺席／非 Linux 容器模式／缺標籤／0 支受影響／0 支收集），
    絕不印 ok。容器在 `guard`（預設全機單套鎖）內跑：Windows 全套已結束、與別套全套不並行。"""
    runner = runner or subprocess.run
    res = LegResult("skip", mode=mode, img=image_tag(clone))
    if mode == "off":
        res.reason = "mode_off"
        return res
    files, capped = affected_tests(clone, changed_files(clone, base, tip, runner))
    res.files, res.capped = len(files), capped
    if not files:
        res.reason = "no_affected"
        return res
    if which("docker") is None:
        res.reason = "docker_absent"
        return res
    try:
        info = _docker(runner, "info", "--format", "{{.OSType}}")
        if info.returncode != 0:  # 引擎沒起來＝等同 docker 不可用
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
            status, _tag = build_image(clone, runner, which, capture=True)
            if status not in ("built", "exists"):
                print(f"[linuxleg] 映像 {res.img} 自動建置失敗（{status}）", file=sys.stderr)
                res.reason = "build_failed"
                return res
    except (OSError, subprocess.TimeoutExpired):
        res.reason = "docker_absent"
        return res
    name = f"autosdd-linuxleg-{uuid.uuid4().hex[:8]}"
    box: dict[str, tuple] = {}

    def once(
        picked: Sequence[str], workers: int | None, suffix: str
    ) -> subprocess.CompletedProcess | str:
        try:
            return runner(
                container_argv(res.img, Path(clone), picked, name + suffix, workers),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT_SECONDS,
                creationflags=_NOWIN,
            )
        except subprocess.TimeoutExpired:
            _docker(runner, "rm", "-f", name + suffix, timeout=60)
            return f"容器逾時（{TIMEOUT_SECONDS}s）已移除"

    def body() -> int:
        box["run"] = linuxretry.run_twice(files, once)
        return 0

    (guard or _default_guard)(body)
    if "run" not in box:  # 鎖逾時：body 沒跑，不得當成綠
        res.value, res.tail = "red", "suite_lock 逾時未取得，Linux 腿沒有執行"
        return res
    last, res.retried, first = box["run"]
    if isinstance(last, str):
        res.value, res.tail = "red", last
    else:
        _classify_run(last.returncode, linuxretry.output_of(last), res)
        if res.retried and res.value == "skip":  # 重跑沒跑到測試＝沒有推翻第一次的紅
            res.value, res.reason = "red", ""
    if res.retried and res.value == "red":
        head = "\n".join(first.splitlines()[-40:])
        res.tail = f"== 第一次\n{head}\n== 重跑\n{res.tail}"
    return res


def build_image(
    root: Path,
    runner: Runner | None = None,
    which: Callable[[str], str | None] | None = None,
    *,
    capture: bool = False,
) -> tuple[str, str]:
    """建置映像（`autopilot linux-image build` 顯式呼叫；merge 內缺映像時由 `run_leg` 自動呼叫）。
    回（狀態, 標籤）：`exists`（標籤已在，不重建）｜`built`｜`failed`｜`no_dockerfile`｜
    `docker_absent`。`capture`＝合入內自動建置：輸出收進緩衝，失敗時把末 30 行印到 stderr。"""
    runner = runner or subprocess.run
    tag = image_tag(root)
    if not tag:
        return "no_dockerfile", ""
    if (which or shutil.which)("docker") is None:
        return "docker_absent", tag
    if _docker(runner, "image", "inspect", tag).returncode == 0:
        return "exists", tag
    root = Path(root)
    argv = ["docker", "build", "-f", str(root / DOCKERFILE), "-t", tag, str(root / "tools" / "act")]
    if not capture:
        proc = runner(argv, creationflags=_NOWIN)
        return ("built" if proc.returncode == 0 else "failed"), tag
    proc = runner(
        argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=BUILD_TIMEOUT_SECONDS, creationflags=_NOWIN,
    )  # fmt: skip
    if proc.returncode != 0:
        tail = "\n".join(((proc.stdout or "") + (proc.stderr or "")).splitlines()[-30:])
        print(f"[linuxleg] docker build 失敗 rc={proc.returncode}\n{tail}", file=sys.stderr)
    return ("built" if proc.returncode == 0 else "failed"), tag
