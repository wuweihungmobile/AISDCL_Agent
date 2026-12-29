# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（E2E-WP-16／REQ-WP-51／V-SS5）：park 到點真開 `claude -r <sid>` 互動視窗並續寫原逐字稿。

補 `sessionctl_parkroute`（RV-PR1／PR2）劃界之外的最後一步：宿主 repo 的受信任 worktree 沙盒（不跳信任框）、真 schtasks
`park --at`、備援到點（`--at`＋寬限）由排程器觸發、視窗模型鎖 haiku（沙盒 settings）。負控即 RV-PR1（模式非 auto ⇒ 不開窗、rc 1）。"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime

from .. import interactive
from ..driver import EnvMissing
from . import CaseContext, case
from .prd_px_lib import ev
from .quotawall_park_window import MainWindows
from .sessionctl_handoff import set_ctx
from .sessionctl_park import (
    PARK_GRADE_PCT,
    PARK_GRADE_RESET_MIN,
    age_transcript,
    axis,
    claude_procs,
    ctl,
    get_task,
    install_tools,
    iso_in,
    kill_verified,
    make_package,
    read_marker,
    remove_tasks_like,
    seed_session,
    trace_lines,
    tree_clean,
    wait_until,
)

_AUTO = {"AUTOSDD_SESSION_SWITCH_MODE": "auto"}
_CTX = 170_000  # 冷快取下小上下文 ⇒ 選路 RESUME（同 RV-PR1）


def _records(path) -> dict:
    out = {"user": 0, "assistant": 0}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            kind = json.loads(line).get("type")
        except ValueError:
            continue
        if kind in out:
            out[kind] += 1
    return out


def _quota(sb) -> None:
    """park 級額度快取寫進沙盒**家目錄**的 qcache（worktree 沙盒的 root≠home，`write_quota` 寫 root 不適用）。"""
    now = axis("five_hour", PARK_GRADE_PCT, PARK_GRADE_RESET_MIN)
    body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200, "measured_at": iso_in(0), "axes": [now]}
    (sb.home / "qcache").mkdir(exist_ok=True)
    (sb.home / "qcache" / "autosdd_quota.json").write_text(json.dumps(body), encoding="utf-8")


@case("RV-PR3", "workprogress", refs=("E2E-WP-16", "REQ-WP-51", "V-SS5"), sched=True, lease_minutes=45)
def rv_pr3(ctx: CaseContext) -> None:
    """受信任沙盒：真 `claude -p` 建 session（時間戳推舊 3 小時、上下文改 17 萬）→ 交接包 → 真 `park --at now+2` → 排程器在備援到點（約 13 分鐘後）真開 `claude -r <sid>`：
    痕跡 `park_route route=RESUME`、`park_resumed`。

    OI-20261229-003 起：原主視窗活著才開接手視窗（夾具以替身主視窗滿足），而同 sid 有活的互動視窗時 RESUME 一律 fork
    （舊窗保留、不雙開）⇒ 續寫落在 fork 出的新逐字稿（含原歷史）、原逐字稿位元組不變、命令列帶 `--fork-session`。"""
    if os.name != "nt":
        raise EnvMissing("互動視窗載具只在 Windows")
    exe = interactive.find_claude()
    sb = interactive.trusted_sandbox(ctx, probe_hooks=False)
    sb.write_file(".claude/settings.local.json", json.dumps({"model": "haiku"}))
    install_tools(sb)
    sid8 = sb.sid[:8]
    wins = MainWindows()
    try:
        wins.open(sb)  # park 到點要原主視窗活著才開（OI-20261229-003）
        tpath = seed_session(ctx, sb)
        age_transcript(tpath, 3 * 3600)
        pkg = make_package(ctx, sb)
        ctx.check(set_ctx(tpath, _CTX) >= 1, "逐字稿沒有帶 usage 的 assistant 記錄可改")
        ctx.check(not tree_clean(sb), f"沙盒工作樹不乾淨：{tree_clean(sb)[:200]}")
        before = _records(tpath)
        original = tpath.read_bytes()
        ctx.grant_side_effects(sb, window=True)  # D-18：真 claude 視窗要身分檔 window=true
        _quota(sb)
        r = ctl(sb, "park", "--session-id", sb.sid, "--at", iso_in(120), "--note", "realverify PR3 續跑", "--pkg", str(pkg), "--claude", exe, extra=_AUTO)
        mk = read_marker(sb.sid, sb.home / "traces")
        ctx.check(r.returncode == 0 and mk and mk["status"] == "armed", f"park 應 armed：rc={r.returncode} {r.stdout[-300:]}{r.stderr[-300:]}")
        label = mk["jobs"][0]["label"]
        ctx.check(get_task(label) is not None, f"排程器查不到 {label}")

        def events(name: str) -> list[dict]:
            return [x for x in trace_lines(sb.home / "traces", "autosdd_session_switch.jsonl", sb.sid) if x.get("event") == name]

        # 產品語意：`--at` 是主載具（保溫）醒來時刻，排程 job 是備援，在其後寬限才到點（`fire_at`）
        limit = (datetime.fromisoformat(mk["fire_at"]) - datetime.now().astimezone()).total_seconds() + 420
        done = wait_until(lambda: events("park_resumed") or events("park_chain_failed") or events("handoff_spawn_skipped"), limit, 5.0)
        ctx.check(bool(done) and bool(events("park_resumed")), f"應 park_resumed：chain_failed={events('park_chain_failed')} skipped={events('handoff_spawn_skipped')}")
        route = events("park_route")
        ctx.check(len(route) == 1 and route[0]["route"] == "RESUME", f"park_route 應 RESUME：{route}")
        spawned = events("session_switch_spawned")
        ctx.check(len(spawned) == 1 and spawned[0].get("ok") and spawned[0].get("route") == "fork" and spawned[0].get("new_sid") not in (None, sb.sid),
                  f"session_switch_spawned 應恰 1 列 ok／fork／新 sid：{spawned}")
        forked = tpath.parent / f"{spawned[0]['new_sid']}.jsonl"
        grown = wait_until(lambda: forked.is_file() and all(_records(forked)[k] > before[k] for k in before), 180, 3.0)
        after = _records(forked) if forked.is_file() else {}
        ctx.check(bool(grown), f"續跑逐字稿（含原歷史）到點後應新增 user／assistant：{before}→{after}")
        ctx.check(tpath.read_bytes() == original, "舊窗仍活著時原 sid 逐字稿不得被寫入（不雙開同 sid）")
        procs = claude_procs(sb.sid)
        ctx.check(any("-r" in p["cmd"] and "--fork-session" in p["cmd"] for p in procs), f"應有 `claude -r {sid8}… --fork-session` 視窗行程：{[p['name'] for p in procs]}")
        ev(ctx, "park_route_resume", f"{route[0]['why'][:120]}")
        ev(ctx, "transcript_grew", f"fork 新逐字稿 user／assistant {before}→{after}；原逐字稿位元組不變")
        ev(ctx, "resume_window_process", f"命令列含 -r {sid8} 的行程 {len(procs)} 支")
    finally:
        wins.__exit__(None, None, None)
        forks = [r for r in trace_lines(sb.home / "traces", "autosdd_session_switch.jsonl", sb.sid) if r.get("new_sid")]
        for row in forks:
            kill_verified(row["new_sid"])
            remove_tasks_like(f"AutoSDD_Sentinel_{row['new_sid']}")
        remove_tasks_like(f"AutoSDD_HandoffSpawn_{sid8}_*")
        remove_tasks_like(f"AutoSDD_Sentinel_{sb.sid}")
        kill_verified(sb.sid)
        time.sleep(2)
    ctx.check(not claude_procs(sb.sid), "收尾後仍有含沙盒 sid 的 claude 行程")


rv_pr3.CARRIER, rv_pr3.ASSERTS = "S＋C＋R", ("park_route_resume", "transcript_grew", "resume_window_process")
