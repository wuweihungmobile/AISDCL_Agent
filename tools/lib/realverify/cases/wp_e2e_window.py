# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免（同 wp_e2e_drive）。
"""workprogress 家族（互動視窗類：RV-WP13／62；自 wp_e2e_drive 拆出以守 LOC 分級）：宿主 worktree 沙盒＋真開新視窗，只經 `interactive.trusted_sandbox`。"""

from __future__ import annotations

import time

from ..driver import EnvMissing
from . import CaseContext, case
from .prd_px_lib import ev


# ───────────────────────── 互動視窗類（只經 interactive.trusted_sandbox；宿主未信任＝ENV） ─────────────────────────
def _new_window_transcript(sb, timeout_s: float = 240):
    from ..transcript import Transcript  # noqa: PLC0415
    from .wp_lib import other_transcript, wait_until  # noqa: PLC0415

    p = wait_until(lambda: other_transcript(sb), timeout_s, 3.0)
    return Transcript(p, None) if p else None


def _check_minimized(ctx, pids: list[int]) -> None:
    """產品開出的視窗（行程號取自 spawn 痕跡）必須是最小化且不在前景（OI-20261217-007）。"""
    from .. import ui_capture  # noqa: PLC0415

    seen = ui_capture.list_windows(ctx.tmpdir("autosdd_realverify_probe_"))
    wins = [w for w in seen.values() if w["pid"] in pids]
    if not wins:  # 預設終端機不是傳統主控台時視窗屬於別的行程：量不到不算綠
        raise EnvMissing(f"量不到 pid={pids} 的視窗，無法確認有沒有最小化")
    ctx.evidence(f"新視窗量測 pid={pids}：{[(w['cls'], w['iconic'], w['foreground']) for w in wins]}")
    ctx.check(all(w["iconic"] and not w["foreground"] for w in wins),
              f"沙盒開的視窗沒有最小化（或搶了焦點）：{wins}")
    ev(ctx, "window_minimized", f"pid={pids} iconic=True foreground=False")


def _close_windows(sb, extra_pids=()) -> list[int]:
    from .sessionctl_handoff import kill_verified, pid_alive, spawn_trace  # noqa: PLC0415

    pids = sorted({*extra_pids, *(int(x["pid"]) for ev_ in ("session_switch_spawned", "forward_spawned") for x in spawn_trace(sb, ev_) if isinstance(x.get("pid"), int))})
    for p in pids:
        kill_verified(p, sb.sid)
    time.sleep(2)
    return [p for p in pids if pid_alive(p)]


@case("RV-WP13", "workprogress", refs=("E2E-WP-13", "REQ-WP-48", "V3"))
def rv_wp13(ctx: CaseContext) -> None:
    """（RV-H6）互動視窗：宿主 worktree 沙盒（信任鍵＝宿主，不跳信任框）封存後真 `handoff --spawn`：新視窗（haiku）自己的逐字稿出現
    SessionStart 公告「未接手的交接包」與 Read 該交接包路徑的工具記錄；不改任何全域設定（宿主信任由掌舵者一次性同意）。"""
    from .. import interactive  # noqa: PLC0415
    from .sessionctl_handoff import run_cli, seal_session, spawn_trace  # noqa: PLC0415
    from .wp_lib import reads_of, wait_until  # noqa: PLC0415

    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
    ctx.grant_side_effects(sb, window=True)  # 開真互動窗需沙盒租約（sandbox_no_lease，REQ-SE-03／50）
    pkg = seal_session(ctx, sb, announce=True)
    pids: list[int] = []
    try:
        rc, out, err = run_cli(sb, "handoff", "--spawn", str(pkg), timeout=120)
        rows = spawn_trace(sb, "session_switch_spawned")
        ctx.check(bool(rows), f"沒有 session_switch_spawned 痕跡：rc={rc} {err[:300]}")
        pids = [int(x["pid"]) for x in rows if isinstance(x.get("pid"), int)]
        _check_minimized(ctx, pids)
        tr = _new_window_transcript(sb)
        ctx.check(tr is not None, f"新視窗沒有在時限內產生自己的逐字稿（rc={rc} {err[:200]}）")
        ok = wait_until(lambda: reads_of(_reload(tr), pkg.name), 240, 5.0)
        tr = _reload(tr)
        blob = "\n".join(tr.raw_line(x, 100000) for x in tr.recs)
        ctx.check("未接手的交接包" in blob, "新視窗逐字稿沒有 SessionStart 公告「未接手的交接包」")
        ctx.check(bool(ok), f"新視窗沒有 Read 交接包 {pkg.name} 的工具記錄")
        ev(ctx, "new_window_read_package", f"新視窗逐字稿 {tr.path.name[:8]} 含公告與 Read {pkg.name}（spawn rc={rc}、pid={pids}）")
    finally:
        left = _close_windows(sb, pids)
    ctx.check(not left, f"視窗沒收乾淨：{left}")


def _reload(tr):
    from ..transcript import Transcript  # noqa: PLC0415

    return Transcript(tr.path, None)


@case("RV-WP62", "workprogress", refs=("E2E-WP-62", "REQ-WP-92", "V-F1"))
def rv_wp62(ctx: CaseContext) -> None:
    """（RV-F4）互動視窗：宿主 worktree 沙盒封存後，冷窗＋大上下文的真人提示 ⇒ UserPromptSubmit 轉送真開新視窗（haiku）；
    新視窗自己的逐字稿有 Read 該 `forward-*.md` 的工具記錄（原文逐字送到新 session）。視窗收尾依 pid＋命令列驗身分。"""
    from .. import interactive  # noqa: PLC0415
    from .sessionctl_handoff import (  # noqa: PLC0415
        backdate_transcript,
        sc_env,
        seal_session,
        set_ctx,
        spawn_trace,
    )
    from .wp_lib import reads_of, wait_until  # noqa: PLC0415

    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
    ctx.grant_side_effects(sb, window=True)  # 轉送開真互動窗需沙盒租約（sandbox_no_lease）
    pkg = seal_session(ctx, sb)
    pids: list[int] = []
    try:
        tp = ctx.transcript(sb).path
        set_ctx(tp, 600_000)
        backdate_transcript(tp, 3)
        r = ctx.run_claude(sb, "RV_F4_ORIGINAL 這是掌舵者原文，要逐字轉送", env_extra=sc_env(sb), timeout_s=180)
        ctx.check(r.rc == 0, f"轉送回合 rc={r.rc}")
        files = sorted(pkg.parent.glob(f"{pkg.stem}.forward-*.md"))
        ctx.check(len(files) == 1, f"原文應落檔 1 份：{files}")
        pids = [int(x["pid"]) for x in spawn_trace(sb, "session_switch_spawned") if isinstance(x.get("pid"), int)]
        _check_minimized(ctx, pids)
        tr = _new_window_transcript(sb)
        ctx.check(tr is not None, "轉送開出的新視窗沒有在時限內產生自己的逐字稿")
        ok = wait_until(lambda: reads_of(_reload(tr), files[0].name), 240, 5.0)
        ctx.check(bool(ok), f"新視窗沒有 Read {files[0].name} 的工具記錄")
        ev(ctx, "forward_file_read", f"新視窗逐字稿 {tr.path.name[:8]} Read {files[0].name}（pid={pids}）")
    finally:
        left = _close_windows(sb, pids)
    ctx.check(not left, f"視窗沒收乾淨：{left}")
