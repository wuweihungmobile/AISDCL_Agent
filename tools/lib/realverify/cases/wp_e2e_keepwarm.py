# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（期 E δ）：保溫／watch／`openitems kick` 的真跑案例——RV-WP19、RV-WP20、RV-WP72（E2E-WP-19／20／72）。

保溫與 watch 一律是真 `python tools/sessionctl.py keepwarm|watch` 子行程（沙盒 sid、沙盒 trace 目錄、OIR 根釘沙盒），
時間只用正式參數與已登記 env（`AUTOSDD_KEEPWARM_MINUTES` 只准下修）；不 monkeypatch 被測物。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

from lib.proc_tree import popen_into

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .driver_task_shim import _switch_on_tasks
from .prd_px_lib import ev
from .sessionctl_keepwarm import LOW_CTX, _finish, _ledger, _sandbox_oir_root, _start_keepwarm
from .sessionctl_park import age_transcript
from .sessionctl_watch import (
    BYPASS,
    NO_QUOTA,
    SESSIONCTL,
    _agent_id,
    _Bg,
    _bg_agent_prompt,
    _install_watch_guard,
    _meta_of,
    _stop_bg,
    _wait_running_agent,
)
from .wp_e2e_batch import _last
from .wp_e2e_drive import (
    _disarm_prefix,
    _drive_setup,
    _events_of,
    _open_and_drive,
    _prefix_tasks,
    _run_driver,
    mark_human_present,
)
from .wp_oir import oi

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PING_DISPOSAL = "重掛同一指令並結束回合，不做任何判斷"  # 處置表 keepwarm.DISPOSAL["ping"] 的開頭（TCS：處置表 ping 列文字出現在輸出）


def _seed_pings(sb, transcript_path, offset_from_star: int) -> tuple[int, int]:
    """把沙盒保溫帳預置成 `n* + offset_from_star`（真保溫要等 45 分鐘；與 RV-AS12 同法以沙盒 trace 目錄的 `record_ping` 寫）；回 (n*, 預置 pings)。"""
    code = ("import sys; sys.path[:0] = [sys.argv[1] + '/tools/lib', sys.argv[1] + '/tools']\n"
            "from pathlib import Path\nfrom lib.sessionctl import keepwarm as k, roster\n"
            "tp, sid, off = sys.argv[2], sys.argv[3], int(sys.argv[4])\n"
            "c = roster._scan(Path(tp), False)['ctx_tokens']; n = k.n_star(c); p = max(n + off, 0)\n"
            "k.record_ping(sid, p, c, n, k.human_mark(tp), work=k.work_mark(tp)); print(n, p)\n")
    r = subprocess.run([sys.executable, "-c", code, str(REPO), str(transcript_path), sb.sid, str(offset_from_star)], cwd=str(sb.root),  # noqa: S603
                       env=sb.env(LOW_CTX), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=_NOWIN)
    if r.returncode != 0:
        raise AssertionError(f"保溫帳預置失敗 rc={r.returncode} {r.stderr[-300:]}")
    n, p = (int(x) for x in r.stdout.split()[-2:])
    return n, p


def _watch_proc(sb, *args: str, env_extra: dict | None = None) -> subprocess.Popen:
    p = popen_into(sb.procs, [sys.executable, str(SESSIONCTL), "watch", "--sid", sb.sid, *args], cwd=str(sb.root),  # noqa: S603
                         env=sb.env({**NO_QUOTA, **LOW_CTX, **_sandbox_oir_root(sb), **(env_extra or {})}), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=_NOWIN)
    return p


def _end_watch(p: subprocess.Popen, timeout_s: float) -> tuple[int, str, str]:
    """等 watch 結束；回 (rc, 全文, 末行 `WATCH_VERDICT=`)；逾時 ⇒ 殺掉回 rc -9。"""
    try:
        out, _ = p.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        return -9, out.decode("utf-8", errors="replace"), ""
    text = out.decode("utf-8", errors="replace")
    last = [ln for ln in text.splitlines() if ln.startswith("WATCH_VERDICT=")]
    return p.returncode, text, (last[-1] if last else "")


@case("RV-WP19", "workprogress", refs=("E2E-WP-19",))
def rv_wp19(ctx: CaseContext) -> None:
    """E2E-WP-19：沙盒真 `claude -p` 派一支背景子代理（睡 30 秒）；測試端另起真 `sessionctl watch`（`AUTOSDD_KEEPWARM_MINUTES=15`，env 下限；到保溫點的等待以逐字稿時間前推代替）。
    子代理交卷（meta.finished 轉 True）後 60 秒內 watch 仍在跑、沒有 `WATCH_VERDICT=`、主控逐字稿沒有 watch 的 task-notification；
    watch 持有者還活著時再起 `keepwarm` ⇒ `skip reason=holder_running`；之後 watch 以 `WATCH_VERDICT=keepwarm` rc 0 結束。
    〔載具＝測試端起 watch 子行程（不經模型掛背景 shell）：模型掛 watch 的行為屬守衛案例 RV-S2／RV-W4，保溫判準只依 watch 行程本身〕"""
    sb = ctx.sandbox()
    _install_watch_guard(sb)
    bg = _Bg(sb, _bg_agent_prompt(30), extra_args=BYPASS, timeout_s=420)
    agent = _wait_running_agent(ctx, sb, bg)
    proc = _watch_proc(sb, "--poll-sec", "2", "--stall-min", "20", env_extra={"AUTOSDD_KEEPWARM_MINUTES": "15"})
    t0 = time.monotonic()
    while _meta_of(agent).get("finished") is not True and time.monotonic() - t0 < 240:
        ctx.check(proc.poll() is None, f"子代理交卷前 watch 已結束 rc={proc.returncode}")
        time.sleep(1.0)
    ctx.check(_meta_of(agent).get("finished") is True, f"240s 內子代理 meta.finished 沒轉 True（{_agent_id(agent)}）")
    done_at = time.monotonic()
    time.sleep(60)
    ctx.check(proc.poll() is None, f"子代理交卷後 60 秒內 watch 不該通知／結束：rc={proc.returncode}")
    raw = ctx.transcript(sb).path.read_text(encoding="utf-8", errors="replace")
    # 停止守衛會讓模型自己再掛一支 watch，持有者（測試端那支）還活著 ⇒ 它秒回 `WATCH_VERDICT=duplicate`（正確的互斥行為，
    # 2026-12-16 真機證據 RV-WP19_20261216T072346）；判「watch 通知提前到」只看**非 duplicate** 的判決行。
    verdicts = re.findall(r"WATCH_VERDICT=(\w+)", raw)
    ctx.check(all(v == "duplicate" for v in verdicts), f"主控逐字稿出現非 duplicate 的 WATCH_VERDICT（watch 判決通知不該在交卷後 60 秒內到）：{sorted(set(verdicts))}")
    ev(ctx, "no_watch_notification_60s", f"子代理交卷後 {time.monotonic() - done_at:.0f}s：watch 行程仍在、無 WATCH_VERDICT、逐字稿無 watch 通知")
    kw = _finish(_start_keepwarm(sb, ctx.transcript(sb).path, 15, {"AUTOSDD_KEEPWARM_MINUTES": "15"}), 90)
    ctx.check(proc.poll() is None, "再起 keepwarm 之前 watch 已結束，無法驗持有者互斥")
    ctx.check(kw[0] == 0 and kw[2] == "KEEPWARM_VERDICT=skip reason=holder_running", f"watch 持有中再起 keepwarm 應 skip holder_running：rc={kw[0]} 末行={kw[2]!r} {kw[1][-200:]!r}")
    ev(ctx, "second_keepwarm_holder_running", kw[2])
    _stop_bg(sb, bg)  # 主控回合收掉後再把逐字稿時間往前推到保溫點之後（不與 claude 的寫入搶檔）
    age_transcript(ctx.transcript(sb).path, 1800)
    rc, text, last = _end_watch(proc, 150)
    ctx.check(rc == 0 and last.startswith("WATCH_VERDICT=keepwarm "), f"watch 應 rc 0 且以 keepwarm 結束：rc={rc} 末行={last!r} {text[-300:]!r}")
    ev(ctx, "watch_keepwarm_rc0", f"{last}（rc={rc}）")


rv_wp19.CARRIER, rv_wp19.ASSERTS = "S＋R", ("no_watch_notification_60s", "second_keepwarm_holder_running", "watch_keepwarm_rc0")


@case("RV-WP20", "workprogress", refs=("E2E-WP-20",))
def rv_wp20(ctx: CaseContext) -> None:
    """E2E-WP-20：沙盒真逐字稿、`AUTOSDD_KEEPWARM_MINUTES=1`、保溫帳預置 n*−2（子代理已全部交卷＝沒有背景代理；env 值 1 依 `t_kw_minutes` 夾到下限 15，watch 的保溫點以逐字稿時間前推 30 分到達）。真 keepwarm 叫醒一次
    （`KEEPWARM_VERDICT=ping`、輸出含處置表 ping 列文字、帳 pings＋1）；帳到 n*−1 ⇒ 下一次叫醒後帳滿、判 `cap`；
    帳滿時再起 keepwarm 立即 `cap`；（r2）重掛的 watch 在下一個保溫點以 `WATCH_VERDICT=cap` rc 0 自行結束、行程不殘留。
    〔預置 n*−2 而非 n*−1：`keepwarm_run._conclude` 在第 k＝n* 次叫醒即判 cap，n*−1 起算首次叫醒就是 cap、看不到 ping 列〕"""
    sb = ctx.sandbox()
    r = ctx.run_claude(sb, "Reply with exactly: ok")
    ctx.check(r.rc == 0, f"第一回合 rc={r.rc} {r.stderr[:200]}")
    tr = ctx.transcript(sb)
    star, seeded = _seed_pings(sb, tr.path, -2)
    ctx.check(star >= 2 and seeded == star - 2, f"帳預置不成立 n*={star} pings={seeded}")
    mins = {"AUTOSDD_KEEPWARM_MINUTES": "1"}
    rc1, text1, last1, _ = _finish(_start_keepwarm(sb, tr.path, 1, mins), 150)
    ctx.check(rc1 == 0 and last1.startswith("KEEPWARM_VERDICT=ping "), f"預置 n*−2 的首次叫醒應 ping：rc={rc1} 末行={last1!r} {text1[-300:]!r}")
    ctx.check(_PING_DISPOSAL in text1, f"輸出應含處置表 ping 列文字：{text1[-400:]!r}")
    ev(ctx, "ping_row_in_output", f"{last1}；輸出含處置表 ping 列")
    ctx.check(_ledger(sb)["pings"] == seeded + 1, f"叫醒後帳應 +1：{_ledger(sb)}")
    rc2, text2, last2, _ = _finish(_start_keepwarm(sb, tr.path, 1, mins), 150)
    ctx.check(rc2 == 0 and last2.startswith("KEEPWARM_VERDICT=cap "), f"下一次叫醒應 cap（帳滿）：rc={rc2} 末行={last2!r} {text2[-300:]!r}")
    rc3, text3, last3, _ = _finish(_start_keepwarm(sb, tr.path, 1, mins), 60)
    ctx.check(rc3 == 0 and last3.startswith("KEEPWARM_VERDICT=cap "), f"帳滿再起 keepwarm 應立即 cap：rc={rc3} 末行={last3!r}")
    ev(ctx, "wake_then_cap", f"ping→{last2}；帳滿再起→{last3}；帳={_ledger(sb)}")
    age_transcript(tr.path, 1800)  # 保溫點＝最後一筆記錄＋T_kw（env 下限 15 分）：把記錄時間往前推 30 分，免真等 15 分鐘
    p = _watch_proc(sb, "--poll-sec", "2", "--stall-min", "20", env_extra=mins)
    rcw, textw, lastw = _end_watch(p, 150)
    ctx.check(rcw == 0 and lastw.startswith("WATCH_VERDICT=cap "), f"帳滿的 watch 應在保溫點以 cap rc 0 結束：rc={rcw} 末行={lastw!r} {textw[-300:]!r}")
    ctx.check(p.poll() is not None, "watch 結束後行程殘留")
    ev(ctx, "watch_cap_exits_rc0", f"{lastw}（rc={rcw}）；行程已結束")


rv_wp20.CARRIER, rv_wp20.ASSERTS = "S＋R", ("ping_row_in_output", "wake_then_cap", "watch_cap_exits_rc0")


# ───────────────────────── E2E-WP-72：`openitems kick`（REQ-WP-109） ─────────────────────────
_KICK_FLOOR_MIN = 15  # params followup_grace_minutes 出廠值
_STAGGER_MIN = 3
_BACKOFF_MIN = 30  # deferred 重排間隔；須 > kick 底線＋兩個錯開，kick 提前才看得出來
_SETUP_MAX_MIN = 5  # 授租約→kick：一個 claude -p 回合（≤150 秒）＋三次 drive
# 租約要蓋住「觸發時槽的讓路重排」：最晚時槽＝kick＋底線＋2×錯開，重排再＋退避；排程器取整分鐘與觸發延遲容 2 分。
# 原 45 分只蓋到 kick＋39 分，觸發那跳的重排（約 kick＋51 分）被 L1 `lease_shorter_than_fire` 拒絕（rc 4，OI-20261216-009）
_LEASE_MIN = 75  # 下限由 test_realverify_lib 鎖住


def _latest_drives(sb, items: list[str]) -> dict[str, dict]:
    return {i: [e for e in _events_of(sb, i) if e["ev"] == "drive"][-1] for i in items}


def _parse_nrt(raw: str) -> datetime:
    """schtasks `NextRunTime.ToString('o')`（7 位小數）⇒ aware datetime。"""
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", raw))


def _sessionctl(sb, args: list[str], env_extra: dict) -> tuple[int, str, str]:
    r = subprocess.run([sys.executable, str(SESSIONCTL), *args], cwd=str(sb.root), env=sb.env({**NO_QUOTA, **LOW_CTX, **env_extra}),  # noqa: S603
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, creationflags=_NOWIN)
    return r.returncode, r.stdout, r.stderr


@case("RV-WP72", "workprogress", lease_minutes=_LEASE_MIN,refs=("E2E-WP-72", "REQ-WP-109"), sched=True)
def rv_wp72(ctx: CaseContext) -> None:
    """E2E-WP-72：沙盒 OIR 3 列 auto 皆 `deferred(interactive)`（重排＋30 分；TCS 原 360 超租約上限，見下）；真跑 `openitems kick`；真排程（沙盒前綴）。
    ①三個排程 NextRunTime（排程器自報）≥ kick＋15 分、彼此相距 ≥ stagger、依排隊鍵順序；(v)：到點真觸發時仍 deferred(interactive)；
    (w)：keepwarm `cap`、`park --done`、handoff 呼叫點（`spawn=stub`）之後 OIR 出現 drive 重排、kick 成功末行 `kick=ok n=3`、原 rc 不變；
    kick 失敗（OIR 根不可用）時 `kick=failed`、keepwarm 末行判決與 rc 0 不變。排程名一律沙盒前綴、finally 全撤並斷言 0 殘留。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, window=False)
    pp = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    # TCS 原寫 360 分，但沙盒登記要 fire ≤ 租約（≤ LEASE_CAP＝300 分，D-15）：360 必被 L1 `lease_shorter_than_fire` 拒絕
    # ⇒ 重排失敗、kick 找不到 deferred 列（n=0）。改 30 分（仍遠於 kick 的 ≥15 分，kick 提前語意不變；租約見 _LEASE_MIN）。
    cfg.update(retry_backoff_minutes=_BACKOFF_MIN,stagger_minutes=_STAGGER_MIN, followup_grace_minutes=_KICK_FLOOR_MIN)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")
    try:
        r = ctx.run_claude(sb, "Reply with exactly: RV_WP72_BUSY", timeout_s=150)
        ctx.check(r.rc == 0, f"主控回合 rc={r.rc}")
        mark_human_present(ctx, sb)
        held, held_drv = _open_and_drive(sb)  # 預設（不帶放行開關）：交主控、不重排，下面 kick 仍只算 3 列
        out0 = _run_driver(sb, held, held_drv["task"])
        ctx.check("OPENITEMS_DRIVER=handed_to_main" in _last(out0.stdout), f"預設應交主控：{_last(out0.stdout)!r} {out0.stderr[-200:]}")
        ctx.check(not [e for e in _events_of(sb, held) if e["ev"] in ("start", "attempt")], f"被拒的項目不得起跑或記次：{_events_of(sb, held)}")
        ctx.evidence(f"RV-WP72 預設（不帶開關）：{_last(out0.stdout)}；無 start／attempt")
        items = []
        for _ in range(3):
            item, drv = _open_and_drive(sb)
            out = _run_driver(sb, item, drv["task"], {"AUTOSDD_HEADLESS_AUTOSTART": "1"})  # 對照組
            last = _last(out.stdout)
            ctx.check(out.returncode == 0 and "OPENITEMS_DRIVER=deferred" in last and "reason=interactive" in last, f"{item} 應 deferred(interactive)：rc={out.returncode} {last!r}")
            items.append(item)
        t_kick = datetime.now().astimezone()
        k = oi(sb, "kick")
        ctx.check(k.returncode == 0 and _last(k.stdout).endswith("kick=ok n=3"), f"kick 應 rc 0 且末行 kick=ok n=3：rc={k.returncode} {k.stdout[-200:]!r} {k.stderr[-200:]!r}")
        ats = _check_slots(ctx, sb, prefix, items, t_kick)
        ev(ctx, "kick_slots_ge15_staggered_ordered", f"kick＝{_last(k.stdout)}；ledger at＝{[a.isoformat(timespec='seconds') for a in ats]}（≥ kick＋{_KICK_FLOOR_MIN} 分、相距 ≥ {_STAGGER_MIN} 分、排隊鍵序）；排程器 NextRunTime 同序")
        _call_sites(ctx, sb, items)
        _trigger_still_deferred(ctx, sb, items)
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴 {prefix} 殘留排程：{left}")


rv_wp72.CARRIER, rv_wp72.ASSERTS = "S＋R", ("kick_slots_ge15_staggered_ordered", "trigger_still_deferred_interactive", "call_sites_requeue_rc_unchanged", "kick_failed_rc_unchanged")


def _check_slots(ctx: CaseContext, sb, prefix: str, items: list[str], t_kick: datetime) -> list[datetime]:
    """三列最新 drive：ledger `at` 與排程器自報 NextRunTime 皆 ≥ t_kick＋15 分（排程器取整分鐘，容 60 秒）、依排隊鍵序、相距 ≥ stagger。"""
    drives, live = _latest_drives(sb, items), _prefix_tasks(prefix)
    ats = [datetime.fromisoformat(drives[i]["at"]) for i in items]
    nrts = []
    for i in items:
        raw = live.get(drives[i]["task"])
        ctx.check(bool(raw), f"{i}：排程器沒有 {drives[i]['task']} 的 NextRunTime：{live}")
        nrts.append(_parse_nrt(raw))
    for seq, (at, nrt) in enumerate(zip(ats, nrts, strict=True)):
        ctx.check(at >= t_kick + timedelta(minutes=_KICK_FLOOR_MIN), f"第 {seq + 1} 列 ledger at {at.isoformat()} 應 ≥ kick＋{_KICK_FLOOR_MIN} 分")
        ctx.check(nrt >= t_kick + timedelta(minutes=_KICK_FLOOR_MIN) - timedelta(seconds=60), f"第 {seq + 1} 列排程器 NextRunTime {nrt.isoformat()} 應 ≥ kick＋{_KICK_FLOOR_MIN} 分")
    for a, b in zip(ats, ats[1:], strict=False):
        ctx.check(b - a >= timedelta(minutes=_STAGGER_MIN), f"ledger at 相距應 ≥ {_STAGGER_MIN} 分：{a.isoformat()}→{b.isoformat()}")
    for a, b in zip(nrts, nrts[1:], strict=False):
        ctx.check(b - a >= timedelta(minutes=_STAGGER_MIN) - timedelta(seconds=60), f"排程器 NextRunTime 應依排隊鍵序且相距 ≥ {_STAGGER_MIN} 分（容取整）：{a.isoformat()}→{b.isoformat()}")
    return ats


def _call_sites(ctx: CaseContext, sb, items: list[str]) -> None:
    """(w) 三個呼叫點與 kick 失敗：各自輸出之後呼叫 kick、原 rc／末行判決不變。"""
    tp = ctx.transcript(sb).path
    star, _ = _seed_pings(sb, tp, 0)  # 帳滿 ⇒ keepwarm 立即 cap
    sites = []
    before = {i: len([e for e in _events_of(sb, i) if e["ev"] == "drive"]) for i in items}
    mins = {"AUTOSDD_KEEPWARM_MINUTES": "1"}
    rc, text, last, _ = _finish(_start_keepwarm(sb, tp, 1, mins), 120)
    ctx.check(rc == 0 and last.startswith("KEEPWARM_VERDICT=cap ") and "kick=ok n=3" in text, f"keepwarm cap：rc={rc} 末行={last!r} 輸出須含 kick=ok n=3：{text[-300:]!r}")
    ctx.check(text.rindex("kick=ok") < text.rindex("KEEPWARM_VERDICT="), "kick 結果行須先於末行判決")
    sites.append(f"keepwarm_cap rc={rc} {last} kick=ok n=3")
    why = "RV 沙盒收工宣告：驗 kick 呼叫點"
    prc, pout, perr = _sessionctl(sb, ["park", "--done", "--why", why, "--session-id", sb.sid], _sandbox_oir_root(sb))
    if prc == 0 and "kick=ok n=3" in perr:
        sites.append("park_done rc=0 kick=ok n=3（park=real）")
    else:  # 備援＝AT-WP-103(f)：真 park --done 被判準擋下（第七類停等）⇒ 同一呼叫點函式以子行程驗呼叫
        sites.append(f"park_done real rc={prc}（{(perr or pout)[-80:].strip()!r}）→改驗呼叫點函式（park=stub）")
        _stub_site(ctx, sb, "park_done")
    _stub_site(ctx, sb, "handoff_spawn")  # 真 handoff --spawn 要真互動視窗，沙盒不開：spawn=stub
    sites.append("handoff_spawn spawn=stub kick=ok n=3")
    after = {i: len([e for e in _events_of(sb, i) if e["ev"] == "drive"]) for i in items}
    ctx.check(all(after[i] >= before[i] + 3 for i in items), f"三個呼叫點之後每列應各多出 ≥3 筆 drive 重排：{before}→{after}")
    bad_root = {"CLAUDE_PROJECT_DIR": str(sb.root / "no_such_oir_root")}
    rc2, text2, last2, _ = _finish(_start_keepwarm(sb, tp, 1, {**mins, **bad_root}), 120)
    ctx.check(rc2 == 0 and last2.startswith("KEEPWARM_VERDICT=cap ") and "kick=failed" in text2, f"kick 失敗：keepwarm rc／末行判決不變、輸出含 kick=failed：rc={rc2} {last2!r} {text2[-300:]!r}")
    ev(ctx, "call_sites_requeue_rc_unchanged", f"n*={star}；{'；'.join(sites)}；drive 重排 {before}→{after}")
    ev(ctx, "kick_failed_rc_unchanged", f"OIR 根不可用：{last2} rc={rc2}、輸出含 kick=failed")


def _stub_site(ctx: CaseContext, sb, site: str) -> None:
    code = ("import sys; sys.path[:0] = [sys.argv[1] + '/tools/lib', sys.argv[1] + '/tools']\n"
            "from lib.sessionctl import openitems_kick\nprint(openitems_kick.kick(sys.argv[2]))\n")
    r = subprocess.run([sys.executable, "-c", code, str(REPO), site], cwd=str(sb.root), env=sb.env(_sandbox_oir_root(sb)),  # noqa: S603
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, creationflags=_NOWIN)
    ctx.check(r.returncode == 0 and "kick=ok n=3" in r.stdout, f"{site} 呼叫點 kick 應成功：rc={r.returncode} {r.stdout[-200:]!r} {r.stderr[-200:]!r}")


def _prefix_of(drives: dict) -> str:
    """沙盒排程前綴（AutoSDD_OpenItemSbx_<8 碼>_），取自任一 drive 的工作名。"""
    return re.match(r"AutoSDD_OpenItemSbx_[0-9a-f]{8}_", next(iter(drives.values()))["task"])[0]


def _trigger_still_deferred(ctx: CaseContext, sb, items: list[str]) -> None:
    """(v)：等重排時刻真觸發。每個時槽前後保持「有真人在場」（真 `claude -p` 回合＋真人提示記錄），run-driver 觸發時仍讓路。"""
    drives = _latest_drives(sb, items)
    first = min(datetime.fromisoformat(d["at"]) for d in drives.values())
    last_at = max(datetime.fromisoformat(d["at"]) for d in drives.values())
    base = {i: len([e for e in _events_of(sb, i) if e["ev"] == "attempt"]) for i in items}
    base_start = {i: sum(e["ev"] == "start" for e in _events_of(sb, i)) for i in items}
    base_drive = {i: sum(e["ev"] == "drive" for e in _events_of(sb, i)) for i in items}
    _switch_on_tasks(sb, _prefix_of(drives))  # 對照組：到點觸發的 run-driver 打開放行開關
    while datetime.now().astimezone() < first - timedelta(seconds=75):
        time.sleep(15)
    r = ctx.run_claude(sb, "Reply with exactly: RV_WP72_ACTIVE", timeout_s=150)
    ctx.check(r.rc == 0, f"觸發前真 claude -p 活動 rc={r.rc}")
    deadline = last_at + timedelta(minutes=6)
    done = False
    while datetime.now().astimezone() < deadline and not done:
        mark_human_present(ctx, sb)
        time.sleep(30)
        done = all(len([e for e in _events_of(sb, i) if e["ev"] == "attempt"]) > base[i] for i in items)
    for i in items:
        evs = _events_of(sb, i)
        att = [e for e in evs if e["ev"] == "attempt"][base[i]:]
        ctx.check(bool(att) and att[0].get("result") == "deferred" and att[0].get("reason") == "interactive", f"{i} 觸發時應仍 deferred(interactive)（不得跳過讓路）：{[(e.get('result'), e.get('reason')) for e in att]}")
        # 驅動器每次觸發先記 start 再判讓路（driver_run._run），讓路那一跳必有「start＋deferred attempt」成對；
        # 「沒有實跑」＝新 start 數恰等於新 attempt 數且每筆 attempt 皆 deferred(interactive)，不是 start 零筆
        n_start = sum(e["ev"] == "start" for e in evs) - base_start[i]
        shapes = [(e.get("result"), e.get("reason")) for e in att]
        ctx.check(n_start == len(att) and all(s == ("deferred", "interactive") for s in shapes),
                  f"{i} 不應有實跑（新 start={n_start} 應等於新 attempt={len(att)} 且皆 deferred(interactive)）：{shapes}")
        # 讓路＝記 deferred＋重排；重排被拒（例：租約短於觸發時刻 rc 4）時驅動器只落 `redrive=failed`、該列沒有下一跳
        n_drive = sum(e["ev"] == "drive" for e in evs) - base_drive[i]
        ctx.check(n_drive >= len(att) > 0, f"{i} 每次讓路都應重排成功（新 drive={n_drive} 應 ≥ 新 attempt={len(att)}）")
    ev(ctx, "trigger_still_deferred_interactive", f"三列於 {first.isoformat(timespec='minutes')}～{last_at.isoformat(timespec='minutes')} 真觸發，attempt 皆 deferred(interactive)、start 與 attempt 成對且皆重排成功")
