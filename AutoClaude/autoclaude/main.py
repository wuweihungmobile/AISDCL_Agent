"""
AutoClaude 入口點。

用法：
  python -m autoclaude <playbook.yaml> [--config config.yaml] [--fresh]
  python -m autoclaude --last-run-summary [--config config.yaml]

  --fresh：忽略現有 checkpoint，從第一個步驟重新開始
  --config：指定設定檔（預設 config.yaml；個人化路徑建議用 config.local.yaml）
  --last-run-summary：唯讀；印出最近一次執行摘要後結束（不可與 playbook／--fresh 並用）

僅支援 Playbook 模式（YAML 須包含 `tasks:` 陣列）。
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# SD_Improving_06 W6（T6-6）：_runner_compat.py 已物理刪除，DeprecationWarning
# filter 一併拔除（不再有下游間接 import 觸發噪音）。
# 詳見 docs/08_deployment/SD06_Migration_Guide.md。
import yaml

from .core.services.auto_resume import AutoResumeService
from .core.wiring import build_kernel, build_quota_meter, build_worktree_rescue
from .decision.minimax_client import MinimaxClient, MinimaxError
from .execution.boot_self_check import (
    boot_self_check,
    cleanup_merged_worktrees,
    cli_version_verdict,
    conflict_policy_from_env,
    estimate_freeze_bytes,
    read_cli_version,
    state_dirs_to_guard,
)
from .execution.evaluator import _UNATTENDED_ENV
from .execution.run_summary import RunSummaryRecorder, show_last_run_summary
from .infra.adapters.dry_run_executor import DryRunExecutor
from .infra.adapters.minimax_brain import MinimaxBrainAdapter
from .infra.adapters.pty_executor import PtyExecutor
from .infra.adapters.shell_evaluator import ShellEvaluator
from .infra.repositories import build_state_repository
from .infra.repositories.factory import canonical_playbook_id
from .infra.repositories.file_state_repository import STATE_RETAIN_VERSIONS
from .perception.hotkey_handler import HotkeyHandler
from .utils.config import load_config
from .utils.logger import setup_logger
from .utils.notifier import notify
from .utils.platform_caps import is_windows


def _validate_playbook_format(path: str) -> None:
    """驗證 YAML 是否為合法的 Playbook 格式（含 tasks: 陣列）。"""
    try:
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except FileNotFoundError:
        raise SystemExit(f"❌ 找不到 Playbook 檔案：{path}")
    except yaml.YAMLError as exc:
        raise SystemExit(f"❌ Playbook YAML 解析失敗：{exc}")

    if not isinstance(raw, dict):
        raise SystemExit(f"❌ Playbook 格式錯誤：根節點必須是物件（dict），實際為 {type(raw).__name__}")  # noqa: E501
    if "tasks" not in raw:
        raise SystemExit(
            f"❌ {path} 不是合法的 Playbook（缺少 `tasks:` 欄位）。\n"
            "   AutoClaude 0.2+ 已僅支援 Playbook 多步驟模式，請參考 scripts/example_playbook.yaml。"  # noqa: E501
        )


def build_executor(cfg, hotkey=None, logger=None):
    """依 cfg.executor.backend 建構執行器（pty 預設 / sdk opt-in）。

    improving_71 DEF-71-001：原 main() 內 `PtyExecutor(cfg)` 接線錯誤——PtyExecutor 簽章
    為 (claude_cfg, loop_cfg, log_dir, hotkey)，傳整個 AppConfig 當 claude_cfg 又缺 loop_cfg
    → 預設 pty 經 CLI 必崩（TypeError）；因 executor 建構未被任何測試覆蓋而長期潛伏（測試
    皆直接 `PtyExecutor(ClaudeConfig(), LoopConfig())`）。抽為可測單元並接線正確，由
    tests/test_main_build_executor.py 守門。
    """
    if cfg.executor.backend == "sdk":
        from .infra.adapters.sdk_executor_adapter import (
            SdkExecutorAdapter,
            build_tool_allowlist_predicate,
        )

        # improving_69 W-69-2：can_use_tool production 接線（None→permission_mode 守門）。
        allowlist = cfg.executor.sdk_tool_allowlist
        predicate = (
            build_tool_allowlist_predicate(allowlist) if allowlist is not None else None
        )
        if logger is not None:
            logger.info(
                "執行器後端：Claude Agent SDK（permission_mode=%s, tool_allowlist=%s）",
                cfg.executor.permission_mode,
                "None(permission_mode 守門)" if allowlist is None else allowlist,
            )
        return SdkExecutorAdapter(cfg, can_use_tool=predicate)
    return PtyExecutor(cfg.claude, cfg.loop, log_dir=cfg.log_dir, hotkey=hotkey)


def build_dry_run_executor(playbook_path: str) -> DryRunExecutor:
    """`--dry-run`：不啟動 claude，各步輸出由它自己的 `expected_output_regex` 合成。"""
    with open(playbook_path, encoding="utf-8") as f:
        tasks = yaml.safe_load(f)["tasks"]
    return DryRunExecutor({
        t["step_id"]: DryRunExecutor.keyword_from_regex(t.get("expected_output_regex"))
        for t in tasks})


def _stdin_is_tty() -> bool:
    """stdin 後面真的有人在終端機前（POSIX＝isatty()；Windows 另要求它是真 console）。"""
    try:
        if not (sys.stdin and sys.stdin.isatty()):
            return False
    except (ValueError, OSError):                  # stdin 被關掉／無效 fd＝沒有人在終端機前
        return False
    if not is_windows():
        return True
    # Windows 行為＝`isatty()` 對 NUL 這個字元裝置也回 True（Python 3.11.9 實測）：Bridge 以
    # `stdin=DEVNULL` 起的無頭引擎因此被當成有人在終端機前，掛上全域 ESC+F12 hook（suppress 會
    # 吃掉開發機的 ESC／F12）。真判準＝stdin 把手是 console 輸入緩衝，即 `GetConsoleMode` 成功
    # （NUL、管線、檔案皆失敗）。prototype 只設在私有的 WinDLL 實例上，不改 `ctypes.windll` 的共用
    # 物件；handle 宣告為 c_void_p 免得 64 位元被截成 int。判不出來＝False（寧可少一個熱鍵）。
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        kernel32.GetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        kernel32.GetConsoleMode.restype = ctypes.c_int
        handle = kernel32.GetStdHandle(-10)             # STD_INPUT_HANDLE
        return bool(kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong())))
    except Exception:                              # noqa: BLE001 — 判不出來就當沒有 TTY
        return False


# PRD §3.2：ESC+F12 全域中斷。此前入口只 `HotkeyHandler()` 卻從不 `register()` ⇒ 熱鍵從未生效、
# `triggered` 永遠是 False。閘門：有 TTY（有人在終端機前）且非無人值守回合（`AUTOSDD_UNATTENDED`
# 有設＝沒有人會按鍵；全域鍵盤 hook 的 suppress 在那種環境只有副作用）才註冊。註冊失敗（keyboard
# 未裝／macOS listener 非 root）的細部判準住 `HotkeyHandler.register()`，這裡再包一層是因為
# 註冊失敗只能 warning、不得讓引擎起不來。回 True＝呼叫了 register()。
def register_global_hotkey(hotkey, logger: logging.Logger) -> bool:
    if os.environ.get(_UNATTENDED_ENV):
        logger.info("無人值守回合（%s 有設），略過全域熱鍵", _UNATTENDED_ENV)
        return False
    if not _stdin_is_tty():
        logger.info("無 TTY，略過全域熱鍵")
        return False
    try:
        hotkey.register()
    except Exception as exc:                       # noqa: BLE001 — 見上方：註冊失敗不得中止
        logger.warning("全域中斷熱鍵註冊拋例外（%s: %s），ESC+F12 中斷將無法使用",
                       type(exc).__name__, exc)
        return False
    return True


# 🔴 DEF-200-205：`execution/boot_self_check.py`（PRD §6.2／§6.1 不變式 11~13）修前**零生產
# 呼叫端**——機制蓋好沒接電。接點選 `main()` 而不是 AutoResumeService，理由有兩層：
#   ① 語意：§6.2 的三項（殘留整合佇列／CLI 版本／可用空間）逐字都寫「**啟動時**判一次」，
#      而本實作的「一次啟動」就是一個被叫起來的行程 ⇒ 行程入口才是那一刻。放進
#      AutoResumeService.run() 會變成「每一輪 auto-resume 迴圈重判一次」＝另一個語意。
#   ② 機械：`problems` 非空時呼叫端須以非零退出碼結束（boot_self_check 自己的 docstring
#      逐字要求），而全程只有 `main()` 握得到行程的 rc。
# 🔴 `dry_run` **刻意不接到執行器**：R-6.2-2 同時要求「未知版本不阻止啟動」，而已驗證清單
#    現況只有 2 個版號 ⇒ 接上去等於幾乎所有使用者的 playbook 都被靜默降級成不動作，那種
#    守衛會被整個關掉，比沒有守衛更糟。本輪只交付 R-6.2-2 的另一半（loud 一次＋自檢輸出
#    印出「本次以 DRY_RUN 執行」與確認方式）；「DRY_RUN 真的不動作」那一半仍未接電。
def run_boot_self_check(cfg, *, state_repo, playbook_path: str, quota_meter,
                        logger: logging.Logger, preview: bool = False) -> int:
    """§6.2 開機自檢。回 0＝可以啟動；非 0＝呼叫端須以此值退出（不變式 11~13 有違反）。"""
    # 「DRAINING 以上只登記不重排」要的是**啟動當下**的帶位（R-6.2-1 末段）。
    read_pace = getattr(quota_meter, "read_pace", None)
    band = read_pace().band if read_pace is not None else ""
    # 🔴 版本在這裡讀**一次**，再經 `cli_runner` 把同一個讀數餵回去，理由是 G5：
    #    「DRY_RUN 真的不動作」逐字含「零 worktree 寫入」，而 `cleanup` 是一個 opaque
    #    callable ——`boot_self_check` 沒辦法替它決定要不要 dry-run，那件事只有組裝端做得到
    #    （`cleanup_merged_worktrees` 的 `dry_run` 參數就是為此存在）。要在傳 `cleanup`
    #    之前就知道 dry_run，就得先有版本裁決 ⇒ 順序被判準決定，不是被方便決定。
    #    餵回去（而不是讓它自己再跑一次 `claude --version`）是因為同一次啟動只能有一個
    #    版本讀數：兩次 spawn 之間版本若不同，自檢輸出與 cleanup 的依據就會各說各話。
    version = read_cli_version(cfg.claude.command)
    dry_run, _ = cli_version_verdict(version)
    # 🔴 空間檢查的量測面是 `checkpoint_dir` 所在的檔案系統（patch／state.json 都寫在那），
    #    預估量的是**工作樹**（R-6.2-3 ②：各 worktree `git diff HEAD --binary` 的位元組數）。
    #    兩者刻意是不同的路徑，寫成同一個就量錯磁碟。
    playbook_id = canonical_playbook_id(playbook_path, mode=cfg.storage.mode)
    # DEF-200-264：R-6.2-3 ② 的「state.json ×（1＋保留份數）」此前**從未計入**——呼叫端
    # 沒傳這兩個參數，於是 `STATE_RETAIN_VERSIONS` 的出廠值改動對預估零效果。
    # 🔴 用鴨子型別探測、不加進 `StateRepositoryPort` 契約。哪些後端回 0 是**正確值**：
    #    `db_only`（純 PG）與 InMemory 不在本機磁碟留 state 檔，回 0 正確；`state_repo=None`
    #    （測試組裝）同理。而 `yaml_only` 與 `both` **都會**留——`both` 的主端就是
    #    `FileStateRepository`，所以 `DualStateRepository` 必須把這個方法轉發下去，
    #    否則探測拿不到方法就靜默退回 0（`DEF-200-264` 的同一個病灶換一層再犯；本輪
    #    Architect 鏡實查發現並補上轉發）。
    read_state_bytes = getattr(state_repo, "state_bytes", None)
    state_bytes = read_state_bytes(playbook_id) if read_state_bytes is not None else 0
    report = boot_self_check(
        repo=state_repo,
        playbook_id=playbook_id,
        # DEF-200-206 ③：PRD §6 的 CONFLICT_POLICY 從 env 讀（非法值由不變式 11 報紅）。
        conflict_policy=conflict_policy_from_env(),
        band=band,
        cli_command=cfg.claude.command,
        cli_runner=lambda _argv: (0, version) if version else (127, ""),
        space_target=cfg.checkpoint_dir,
        estimate_bytes=estimate_freeze_bytes(
            [Path.cwd()], state_bytes=state_bytes,
            retain_versions=STATE_RETAIN_VERSIONS),
        cleanup=lambda: cleanup_merged_worktrees(Path.cwd(), dry_run=dry_run or preview),
        notifier=lambda msg: notify(
            "AutoClaude — 開機自檢", msg, enabled=cfg.notification.enabled),
        # PRD §6.1 不變式 8：bypass 權限只准「容器＋ALLOW_PERMISSION_BYPASS=true」，違反即拒絕啟動。
        # 設定面兩條路（SDK 後端的 permission_mode、PTY 後端的 extra_args）都要餵，漏一條就是缺口。
        permission_mode=cfg.executor.permission_mode,
        extra_args=cfg.claude.extra_args,
        # PRD §6.1 不變式 9：引擎真的會寫的狀態目錄（＋已存在的 `.autoclaude/`）必須在 .gitignore。
        repo_root=Path.cwd(),
        ignored_dirs=state_dirs_to_guard(Path.cwd(), cfg.checkpoint_dir),
    )
    if report.ok:
        return 0
    for problem in report.problems:
        logger.error("開機自檢未過 | %s", problem)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoClaude — Claude Code Playbook 自動執行引擎")
    parser.add_argument(
        "playbook", nargs="?", default=None, help="Playbook YAML 路徑（須含 tasks: 陣列）")
    parser.add_argument("--config", default="config.yaml", help="設定檔路徑 (預設: config.yaml)")
    parser.add_argument(
        "--fresh",
        action="store_true",
        default=False,
        help="忽略現有 checkpoint，從頭開始執行 Playbook",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="不啟動 claude、不呼叫 Brain：步驟輸出合成，evaluator 照跑",
    )
    parser.add_argument(
        "--last-run-summary",
        action="store_true",
        default=False,
        help="唯讀：印出最近一次執行摘要後結束（不可與 playbook／--fresh 並用）",
    )
    args = parser.parse_args()

    # F-LRS-001：查詢模式在任何執行路徑之前分派（不驗 playbook、不建 logger、不建目錄）。
    # 拒絕並用而非忽略 playbook：靜默忽略會把「想跑」讀成「只是看」，且查詢絕不能啟動真實 claude。
    if args.last_run_summary:
        if args.playbook is not None or args.fresh:
            parser.error("--last-run-summary 為唯讀查詢，不可與 playbook 位置參數或 --fresh 並用")
        return show_last_run_summary(args.config)
    # playbook 改為 nargs="?" 後 argparse 不再自己擋缺引數；訊息與 rc=2 逐字沿用修前行為。
    if args.playbook is None:
        parser.error("the following arguments are required: playbook")

    _validate_playbook_format(args.playbook)

    cfg = load_config(args.config)
    setup_logger(cfg.log_dir)
    logger = logging.getLogger("autoclaude")

    api_key = os.environ.get("MINIMAX_API_KEY") or cfg.minimax.api_key
    # env 覆蓋（讓本機可把 Brain 指向 localhost OpenAI 相容端點：mock_brain_server / vLLM）
    # 對齊 .env.example 既有的 MINIMAX_BASE_URL / MINIMAX_MODEL 文件（先前僅 config.yaml 生效）。
    base_url = os.environ.get("MINIMAX_BASE_URL") or cfg.minimax.base_url
    model = os.environ.get("MINIMAX_MODEL") or cfg.minimax.model

    # R85 AC-(b)：Brain 是**選配**能力，缺金鑰不得阻斷整支 playbook。
    # 舊行為無條件建 MinimaxClient，空金鑰即 raise → 沒有 Minimax 帳號的人一步都跑不了
    # 任何 playbook（連 enable_kernel_brain=False 這個「本來就不用 Brain」的預設組態也一樣）。
    # 新行為分兩路，且**顯式要求 Brain 時仍 fail-closed**（不靜默降級）：
    #   有金鑰            → 照舊建 client
    #   無金鑰 + 要 Brain → rc=1 停機（要什麼就必須拿到什麼）
    #   無金鑰 + 不要 Brain → minimax=None，warn 一次後照常跑
    # 下游三個消費者皆已具 None 守衛：GoalSynthesisPlugin（:55/:157）、
    # EvolutionPlugin（:213）、wiring 簽名本身即 `Any | None = None`。
    minimax = None
    if args.dry_run:
        logger.info("DRY_RUN：不啟動 claude、不呼叫 Brain（evaluator 照跑）")
    elif api_key:
        try:
            minimax = MinimaxClient(
                api_key=api_key,
                base_url=base_url,
                model=model,
                timeout=cfg.minimax.timeout_seconds,
            )
        except MinimaxError as exc:
            logger.error("初始化失敗: %s", exc)
            return 1
    elif cfg.minimax.enable_kernel_brain:
        logger.error(
            "初始化失敗: enable_kernel_brain=True 但未設定 MINIMAX_API_KEY／config.minimax.api_key"
        )
        return 1
    else:
        logger.warning(
            "未設定 MINIMAX_API_KEY：Brain 相關能力（步驟 correction／goal synthesis／"
            "自演化提案）本次停用，playbook 仍會照常執行"
        )

    hotkey = HotkeyHandler()
    logger.info("Playbook 模式啟動 (fresh=%s) | %s", args.fresh, args.playbook)

    # SD_Improving_05 W6：雙路徑已移除；Kernel 路徑為唯一正式路徑。
    # 舊 PlaybookRunner 直連模式已於 W6 拔除（DeprecationWarning 期已結束）。
    # improving_68 W-68-3：執行器後端可切換（預設 pty → 零行為變更；sdk 為 opt-in）。
    # improving_71 DEF-71-001：建構抽至可測的 build_executor()（修 PtyExecutor 接線崩潰）。
    executor = (build_dry_run_executor(args.playbook) if args.dry_run
                else build_executor(cfg, hotkey=hotkey, logger=logger))
    evaluator = ShellEvaluator(cfg.playbook)
    state_repo = build_state_repository(cfg.checkpoint_dir, cfg.storage)
    # R82（ACQ-05）：額度水位量測器建**一個**，開機自檢與 AutoResumeService 共用同一份
    # 讀數來源（各自 new 一個等於同一份知識住兩個家）。
    quota_meter = None if args.dry_run else build_quota_meter()  # DRY_RUN 不花額度、不等重置
    # DEF-200-205：§6.2 開機自檢接上生產啟動路徑；不變式 11~13 有違反即以非零退出碼停機。
    boot_rc = run_boot_self_check(cfg, state_repo=state_repo, playbook_path=args.playbook,
                                  quota_meter=quota_meter, logger=logger, preview=args.dry_run)
    if boot_rc:
        return boot_rc
    # DEF-01-008：flag-gated brain 注入。預設 enable_kernel_brain=False → brain=None，
    # 維持既有 production 行為（無 Minimax 逐步 correction、SddGovernance escalation 諮詢
    # 不啟用），零退化。顯式啟用後死碼轉為可達能力（行為差異見 improving_03 §2.1）。
    brain = MinimaxBrainAdapter(minimax) if cfg.minimax.enable_kernel_brain and minimax else None
    kernel = build_kernel(cfg, executor=executor, evaluator=evaluator,
                          hotkey=hotkey, minimax_client=minimax, brain=brain,
                          state_repository=state_repo)
    # R82（ACQ-05）：注入額度水位量測器，讓 halt 後的等待時間由**觀測到的 resets_at** 決定，
    # 而不是寫死的 resume_delay_minutes（實測額度視窗 min 0.5 分／max 253 分，30 分沒有一段對）。
    # DEF-200-205：注入 IWorktreeRescue（PRD §4.5.9）——halt 後轉入等待前，先把髒污工作樹
    # 存成 patch；救援失敗（DIRTY_UNSAVED）時 AutoResumeService 就地返回、不排自動喚醒。
    # improving_113：等待改為分片休眠，片與片之間會檢查 is_interrupted；中斷事件由呼叫端注入，
    # 這裡把 hotkey.triggered 接進去。熱鍵在下方 service.run 之前由 register_global_hotkey 註冊
    # （PRD §3.2；有 TTY 且非無人值守才註冊），結束時卸下。
    service = AutoResumeService(kernel, cfg, state_repository=state_repo,
                                quota_meter=quota_meter,
                                worktree_rescue=build_worktree_rescue(cfg),
                                is_interrupted=lambda: hotkey.triggered)
    # F-LRS-001：兩階段落檔。開始標記緊貼 service.run——上面的提前 return（啟動前失敗）因此
    # 不碰既有記錄；崩潰／Ctrl+C／kill 時 finish 沒機會執行，檔案停在 running。best-effort：
    # recorder 的寫入失敗只記 WARNING，永不改變 rc 與例外傳遞。
    recorder = RunSummaryRecorder(cfg.log_dir, args.playbook)
    recorder.start()
    register_global_hotkey(hotkey, logger)
    try:
        result = service.run(args.playbook, fresh=args.fresh)
    finally:
        hotkey.unregister()

    logger.info("Playbook 結束 | %s", result)
    recorder.finish(result)
    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
