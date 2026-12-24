"""驗證載具（ADR-XPLAT-018 D1～D3、D5；APD §3.2 步 0／1／4.5／4.7）。

載具＝repo 外**獨立 clone**（不是 linked worktree）＋ `.venv` 連結 ＋ `PYTHONPATH` 指向 clone ＋
每次自證。「失效是靜默的」（editable `.pth` 寫死主樹 ⇒ 忘了帶 PYTHONPATH 就靜默測到主樹）在這裡
被改成大聲：自證 fail-closed（`carrier_leak`）、機器本地狀態逐筆驗雜湊（`carrier_divergence`）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from . import childenv

#: 機器本地狀態白名單：只有「全套會讀它當判定輸入、缺席會改變判定」者才入表，每筆附 WHY。
#: `.env` 不在此表：**不進 clone**，改以 `AUTOSDD_LOCAL_ENV_FILE` 路徑覆寫唯讀讀主樹（D5，R-02）。
CARRIER_LOCAL_STATE: tuple[tuple[str, str], ...] = (
    (".dev_env_state.json", "平台出處判準讀它；缺席會走「未跑 dev_start」分支而與主樹不同"),
)
CLONE_MARK = Path(".git") / "autopilot-clone"
ENV_OVERRIDE = "AUTOSDD_LOCAL_ENV_FILE"
MAIN_TREE_ENV = "AUTOSDD_MAIN_WORKTREE"  # 與 transcript_activity.MAIN_TREE_ENV 字面相等（文字鎖）
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Git:
    """`git -C <cwd> …` 的薄包裝；`runner` 縫供測試記錄 argv（AC-MG-03g）。"""

    def __init__(
        self,
        cwd: Path,
        env: Mapping[str, str] | None = None,
        runner: Callable[..., subprocess.CompletedProcess] | None = None,
    ):
        self.cwd, self.env, self._run = (
            Path(cwd),
            dict(env) if env else None,
            runner or subprocess.run,
        )

    def __call__(
        self, *args: str, input: str | None = None, env: Mapping[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        merged = {**os.environ, **(self.env or {}), **(env or {})}
        return self._run(
            ["git", "-C", str(self.cwd), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            input=input,
            env=merged,
            timeout=900,
            creationflags=_NOWIN,
        )

    def out(self, *args: str) -> str:
        proc = self(*args)
        return proc.stdout.strip() if proc.returncode == 0 else ""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


#: 主樹「例行會被改的已追蹤帳本」白名單（DEF-200-672／694）：步驟 0／6 的髒判準只略過其 ` M`
#: （新增／刪除／衝突仍算髒）。WHY：SI 巡邏與 OI 驅動器每次到點都追加一列，算髒＝真機合入常態
#: `dirty`。不帶進 clone（取自 HEAD）；ff 若也動到同一檔，git 拒絕覆寫 ⇒ `ff_refused`（大聲）。
ROUTINE_LOCAL_LEDGERS: tuple[str, ...] = ("docs/06_quality/SelfImproving_Event_Ledger.jsonl",
                                          "docs/06_quality/SelfImproving_Observation_Ledger.md",
                                          "docs/06_quality/OpenItems_Event_Ledger.jsonl",
                                          # realverify 到點重跑追加列（12-10 ff_refused×2）
                                          "docs/06_quality/RealVerify_Result_Ledger.md")
#: SI 巡邏一次運轉另新增的四問答案檔（`selfimproving/evspec.py` 的 `_fourq/<RUN>.md`，`O_EXCL`
#: 新建；OI-20261208-006）：只略過 `??` 且路徑完全符合此樣式者。ff 若帶同名檔，git 拒絕覆寫
#: 未追蹤檔 ⇒ `ff_refused`（大聲），不丟資料；其他新增／刪除／衝突仍算髒。
ROUTINE_LOCAL_NEW_FILE = re.compile(
    r"docs/06_quality/SelfImproving_Proposals/_fourq/RUN-SI-[A-Za-z0-9_-]+\.md")


#: E2E 入帳會快速重產的 PRD 對照表（OI-20261224-005）；與 `coverage_sources.TABLE_REL` 相等
#: （測試文字鎖）。只有「逐字等於產物」的快速版不算髒，判定在 `realverify coverage --local-quick`。
COVERAGE_TABLE = "docs/06_quality/PRD_E2E_Coverage_Table.md"


def _coverage_verb(root: Path, verb: str) -> bool:
    """跑本工具所在 repo 的 `realverify coverage <verb> --root <root>`；跑不起來＝False。"""
    tool = Path(__file__).resolve().parents[2] / "realverify.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(tool), "coverage", verb, "--root", str(root)], cwd=root,
            capture_output=True, timeout=600, creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def ff_past_quick_table(git: Git) -> bool:
    """`merge --ff-only FETCH_HEAD`；本機快速版對照表擋在路上時先換回 HEAD 版。

    ff 被拒＝原樣寫回；ff 成功後本機帳本若有正式表沒有的帳列，重產快速版。呼叫前提：
    `dirty_lines` 為空（表若有改動，已驗明是產物原樣）。"""
    table = Path(git.cwd) / COVERAGE_TABLE
    quick = None
    if (git("diff", "--quiet", "--", COVERAGE_TABLE).returncode != 0
            and git("diff", "--quiet", "HEAD", "FETCH_HEAD", "--", COVERAGE_TABLE).returncode != 0):
        quick = table.read_bytes()
        official = git("show", f"HEAD:{COVERAGE_TABLE}").stdout
        table.write_text(official, encoding="utf-8", newline="\n")
    ok = git("merge", "--ff-only", "FETCH_HEAD").returncode == 0
    if quick is not None:
        if not ok:
            table.write_bytes(quick)
        else:
            _coverage_verb(Path(git.cwd), "--resync-local")
    return ok


def dirty_lines(git: Git) -> list[str]:
    """`git status --porcelain` 扣掉例行寫入面（帳本 ` M`、巡邏答案檔 `??`）；空＝主樹乾淨。"""
    # 不用 `Git.out`：它 `.strip()` 會吃掉第一列開頭的空白（` M` 的 X 欄），列首欄位就錯位
    # `-uall`：新目錄不折疊成 `?? dir/`，才能逐檔比對樣式
    proc = git("-c", "core.quotepath=false", "status", "--porcelain", "-uall")
    if proc.returncode != 0:  # 讀不到狀態不得當乾淨（fail-closed）
        return [f"git status rc={proc.returncode}"]
    raw = proc.stdout
    left = [
        ln
        for ln in raw.splitlines()
        if ln.strip()
        and not (ln[:2] == " M" and ln[3:] in ROUTINE_LOCAL_LEDGERS)
        and not (ln[:2] == "??" and ROUTINE_LOCAL_NEW_FILE.fullmatch(ln[3:]))
    ]
    if left == [f" M {COVERAGE_TABLE}"] and _coverage_verb(Path(git.cwd), "--local-quick"):
        return []
    return left


CLONE_PREFIX = "autopilot-"


def clone_dirname(short: str) -> str:
    """clone 目錄名：`autopilot-<8 hex>`。WHY 短（DEF-200-676）：Windows 260 字元上限——全套測試
    把暫存根換成 scratch、再在其下建多層沙盒與以路徑為 slug 的 Claude projects 子目錄，舊名
    `autopilot-<UTC 微秒戳>`（36 字）使 SI 測試群的路徑超限（FileNotFoundError），整片假紅。"""
    return f"{CLONE_PREFIX}{short}"


def scratch_dir(clone: Path) -> Path:
    """暫存根 `autopilot-scratch-<8 hex>`（OI-20261208-023；舊 `aps-` 看不出用途，無前綴 GC）。
    WHY 非 `<clone>-scratch`：以 clone 路徑為字串前綴，`startswith(repo)` 判準會誤判。"""
    return clone.parent / f"autopilot-scratch-{clone.name.removeprefix(CLONE_PREFIX)}"


def main_root(start: Path) -> Path:
    """主線工作樹根（DEF-200-671）：由 `start` 所在 repo 的 `--git-common-dir` 推。

    linked worktree 的 `--show-toplevel` 是 worktree 自己，`--git-common-dir` 才指向主樹的 `.git`；
    取其父目錄即主樹。common dir 不叫 `.git`（bare／`--separate-git-dir`）時退回 `--show-toplevel`，
    讓行為對一般 repo 與此前相同（不猜）。"""
    start = Path(start)
    common = Git(start).out("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common and Path(common).name == ".git":
        return Path(common).parent
    top = Git(start).out("rev-parse", "--show-toplevel")
    return Path(top) if top else start


def find_bash() -> str | None:
    """Git Bash 的 bash 執行檔（排除 system32 的 WSL 佔位版；`Find-GitBash.ps1` 的對等）。"""
    cands = [shutil.which("bash") or ""]
    try:
        exec_path = subprocess.run(
            ["git", "--exec-path"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=_NOWIN,
        ).stdout.strip()
        if exec_path:
            root = Path(exec_path).parents[2]
            cands += [str(root / "bin" / "bash.exe"), str(root / "bin" / "bash")]
    except (OSError, IndexError, subprocess.SubprocessError):
        pass
    for c in cands:
        if c and Path(c).is_file() and "system32" not in {p.lower() for p in Path(c).parts}:
            return c
    return None


# ---------------------------------------------------------------- 步驟 0：空間
def tracked_bytes(main: Path) -> int:
    names = Git(main).out("-c", "core.quotepath=false", "ls-files", "-z").split("\0")
    total = 0
    for n in names:
        try:
            total += (main / n).stat().st_size if n else 0
        except OSError:
            pass
    return total


def same_volume(a: Path, b: Path) -> bool:
    return os.stat(a).st_dev == os.stat(b).st_dev


def objects_bytes(main: Path) -> int:
    """`git count-objects -v` 的 `size-pack`＋`size`（KiB）；跨卷時 git 複製物件、不硬連結。"""
    kv = dict(
        ln.split(": ", 1) for ln in Git(main).out("count-objects", "-v").splitlines() if ": " in ln
    )
    return (int(kv.get("size-pack", 0)) + int(kv.get("size", 0))) * 1024


def space_needed(
    main: Path,
    tmp: Path,
    *,
    tracked: int | None = None,
    same: bool | None = None,
    objects: int | None = None,
) -> int:
    """2×已追蹤檔總大小；暫存目錄與主樹不同卷時再加計物件庫（APD §3.2 步 0）。"""
    need = 2 * (tracked_bytes(main) if tracked is None else tracked)
    if not (same_volume(main, tmp) if same is None else same):
        need += objects_bytes(main) if objects is None else objects
    return need


# ---------------------------------------------------------------- 步驟 1：clone
def make_clone(main: Path, clone: Path, git_main: Git) -> subprocess.CompletedProcess:
    """獨立 clone。**不帶 `--local`**（它把硬連結失敗變致命錯誤；暫存 C:、repo D: 實測 rc 128）。"""
    return git_main("clone", "--no-checkout", str(main), str(clone))


# ---------------------------------------------------------------- 步驟 4.5：載具組裝
def venv_source(main: Path) -> Path | None:
    """主樹 `.venv`；linked worktree 沒有時退到共同目錄所屬的主 checkout（同一份 repo）。"""
    cands = [main / ".venv"]
    common = Git(main).out("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        cands.append(Path(common).parent / ".venv")
    return next((c for c in cands if c.is_dir()), None)


def venv_python(venv: Path) -> Path:
    win = venv / "Scripts" / "python.exe"
    return win if win.exists() or sys.platform == "win32" else venv / "bin" / "python"


def is_link(path: Path) -> bool:
    """junction／symlink 身分（刪除前必驗；驗不到就不遞迴刪）。"""
    if path.is_symlink():
        return True
    if hasattr(os.path, "isjunction"):
        return os.path.isjunction(path)
    if sys.platform == "win32":  # 3.11：junction 的 readlink 成功、一般目錄 OSError
        try:
            os.readlink(path)
            return True
        except OSError:
            return False
    return False


def link_venv(clone: Path, src: Path) -> None:
    """clone 根建 `.venv` 連結：Windows＝junction、POSIX＝symlink（pre-push 只認它）。"""
    link = clone / ".venv"
    if sys.platform == "win32":
        import _winapi  # 僅 Windows 才有

        _winapi.CreateJunction(str(src), str(link))
    else:
        os.symlink(src, link)


def unlink_venv(clone: Path) -> bool:
    """只刪連結本身；身分驗不到回 False（呼叫端記痕跡、中止清理，不遞迴刪）。"""
    link = clone / ".venv"
    if not (link.exists() or link.is_symlink()):
        return True
    if not is_link(link):
        return False
    if link.is_symlink():
        os.unlink(link)
    else:
        os.rmdir(link)
    return True


def carrier_env(
    clone: Path,
    main: Path,
    base: Mapping[str, str],
    *,
    env_override: bool,
    scratch: Path | None = None,
) -> dict[str, str]:
    """全套環境：`PYTHONPATH` 讓 clone 原始碼排在 editable `.pth` 之前；`.env` 路徑覆寫指向主樹。"""
    env = childenv.build(base)  # 白名單環境（REQ-AP-CI-08）：父行程其餘變數一律不繼承
    env["PYTHONPATH"] = os.pathsep.join([str(clone / "AutoClaude"), str(clone / "tools")])
    env["PYTHONUTF8"], env["PYTHONIOENCODING"] = "1", "utf-8"
    env[MAIN_TREE_ENV] = str(main)  # 圍籬的 OI driver 重排豁免唯讀讀主樹帳本（真 driver 寫那裡）
    if env_override:
        env[ENV_OVERRIDE] = str(main / ".env")
    else:
        env.pop(ENV_OVERRIDE, None)
    if scratch is not None:  # 全套的暫存／快取一律落拋棄式目錄，不碰真痕跡（DEF-200-652／654／656）
        for k in ("TEMP", "TMP", "TMPDIR"):
            env[k] = str(scratch)
        env["AUTOSDD_QUOTA_CACHE_DIR"] = str(scratch / "qcache")
    return env


def _under(path: str, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def selfproof(clone: Path, env: Mapping[str, str]) -> tuple[bool, list[str]]:
    """以 clone 的 `.venv` 直譯器、同環境 `import autoclaude, lib.quota_policy` 並印 `__file__`；
    兩者都必須位於 clone 之下，否則 `carrier_leak`（fail-closed）。回 `(ok, 實際路徑)`。"""
    # `lib.quota_policy` 內有 bare `import quota_pace`（前提＝每個消費者先把 tools/lib 放進
    # sys.path，各測試檔自己做）；自證探針照同一前提把 clone 的 tools/lib **附在最後**（不蓋掉
    # 任何較前面的洩漏來源），並把 bare 載入的 `quota_pace` 也列入驗證（DEF-200-675）
    code = (
        f"import sys; sys.path.append({str(clone / 'tools' / 'lib')!r})\n"
        "import autoclaude, lib.quota_policy as q\n"
        "print('PROOF', autoclaude.__file__); print('PROOF', q.__file__)\n"
        "w = getattr(q, 'W', None)\n"
        "if w is not None: print('PROOF', w.__file__)\n"
    )
    proc = subprocess.run(
        [str(venv_python(clone / ".venv")), "-c", code],
        cwd=clone,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        creationflags=_NOWIN,
    )
    paths = [ln[6:] for ln in proc.stdout.splitlines() if ln.startswith("PROOF ")]
    if proc.returncode != 0 or len(paths) < 2:
        return False, [f"自證子行程失敗 rc={proc.returncode}", proc.stderr.strip()[-200:]]
    return all(_under(p, clone) for p in paths), paths


# ---------------------------------------------------------------- 步驟 4.5④：機器本地狀態
def local_state_digest(main: Path) -> str:
    """基線鍵的白名單雜湊：白名單檔與主樹 `.env` 的內容雜湊（改 `.env` 一個值 ⇒ 基線重跑）。"""
    h = hashlib.sha256()
    for name in [n for n, _ in CARRIER_LOCAL_STATE] + [".env"]:
        p = main / name
        h.update(f"{name}\0{sha256_file(p) if p.is_file() else '-'}\n".encode())
    return h.hexdigest()


def carry_local_state(main: Path, clone: Path, *, skip: tuple[str, ...] = ()) -> list[str]:
    """白名單帶入（複製）；主樹沒有該檔者跳過。回缺項／不符清單（空＝可跑全套）。`skip` 為縫。"""
    problems: list[str] = []
    for name, _why in CARRIER_LOCAL_STATE:
        src = main / name
        if not src.is_file():
            continue
        if name not in skip:
            shutil.copy2(src, clone / name)
        dst = clone / name
        if not dst.is_file():
            problems.append(f"{name} 缺（clone 內不存在）")
        elif sha256_file(dst) != sha256_file(src):
            problems.append(f"{name} 雜湊不等於主樹")
    return problems


def write_clone_mark(clone: Path) -> None:
    (clone / CLONE_MARK).write_text("autopilot-clone\n", encoding="utf-8")


def verify_env_override(main: Path, clone: Path, env: Mapping[str, str]) -> list[str]:
    """主樹有 `.env` 時：clone 根不得有 `.env`；兩側讀者家的本機層路徑都必須解析到主樹 `.env`。"""
    if not (main / ".env").is_file():
        return []
    problems = [".env 出現在 clone 根（應只靠路徑覆寫）"] if (clone / ".env").exists() else []
    code = (
        "import sys; from pathlib import Path\n"
        "sys.path[:0] = [sys.argv[1] + '/tools/lib', sys.argv[1] + '/AutoClaude']\n"
        "import quota_env_layers as q; from autoclaude.utils import config as c\n"
        "print(q.local_env_path(Path(sys.argv[1]))); print(c._ENV_FILES[1])"
    )
    proc = subprocess.run(
        [str(venv_python(clone / ".venv")), "-c", code, str(clone)],
        cwd=clone,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        creationflags=_NOWIN,
    )
    got = proc.stdout.strip().splitlines()[-2:]
    want = (main / ".env").resolve()
    if proc.returncode != 0 or len(got) != 2:
        return [*problems, f"本機層路徑探測失敗 rc={proc.returncode} {proc.stderr.strip()[-160:]}"]
    for who, p in zip(
        ("harness 側 quota_env_layers", "引擎側 config._ENV_FILES[1]"), got, strict=True
    ):
        if Path(p).resolve() != want:
            problems.append(f"{who} 的本機層路徑是 {p}，不是主樹 .env")
    return problems


# ---------------------------------------------------------------- 步驟 4.7：基線快取
def baseline_lookup(path: Path, key: str) -> dict | None:
    if not path.is_file():
        return None
    for raw in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if rec.get("key") == key and rec.get("green"):
            return rec
    return None


def baseline_record(path: Path, key: str, *, green: bool, red_legs: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps({"key": key, "green": green, "red_legs": red_legs}, ensure_ascii=False)
            + "\n"
        )


CANDIDATE_ONLY_MARK = "淨額棘輪"  # pre-push 的帳本淨額棘輪紅行：只看 stdin 範圍的差集、與載具無關


def carrier_candidates(legs: list[str]) -> list[str]:
    """基線紅 leg 中可能是「載具／主線本來就紅」的那些：排除只取決於候選範圍的棘輪行。

    基線改用候選的範圍 stdin 後，棘輪對同一範圍同樣會紅；那是候選的事、不是載具的事，
    算進基線紅會把真紅誤判成 `carrier_divergence`（APD §20.2）。"""
    return [leg for leg in legs if CANDIDATE_ONLY_MARK not in leg]


def scope_fingerprint(git: Git, origin: str, tip: str) -> str:
    """變更範圍指紋＝`git diff --name-only --no-renames <origin> <tip>` 路徑清單的 sha256 前 16 碼。

    與 pre-push 用同一個差集決定 leg 觸發；origin 全零（新分支，hook 走 merge-base 回退）或差集
    取不到＝固定字串 `scope-unknown`（不重用任何已知範圍的快取）。"""
    if not origin.strip("0"):
        return "scope-unknown"
    proc = git("-c", "core.quotepath=false", "diff", "--name-only", "--no-renames", origin, tip)
    if proc.returncode != 0:
        return "scope-unknown"
    names = sorted(ln for ln in proc.stdout.splitlines() if ln)
    return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
