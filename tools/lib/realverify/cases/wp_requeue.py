# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""workprogress 家族（OI-20261207-001；R-4.5.13-6／REQ-WP-121／E2E-WP-82）：被排隊擠出的升級項由 `kick` 重驅動。
全部真行程：真 `claude -p`＋補一筆真人提示記錄（讓沙盒呈現互動中；D2 只認 origin.kind=human）＋真 `run-driver`／`kick` CLI＋真排程器（沙盒前綴、finally 全撤、斷言 0 殘留）；
負控在另一個沙盒：其他升級原因、已達 `max_requeues` 上限者 kick 都不得重驅。"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime

from ..driver import EnvMissing
from . import CaseContext, case
from .prd_px_lib import ev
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
from .wp_oir import LEDGER_REL, oi


def _set_params(sb, **kw) -> None:
    pp = sb.root / "docs" / "06_quality" / "OpenItems_Protocol" / "params.json"
    cfg = json.loads(pp.read_text(encoding="utf-8"))
    cfg.update(kw)
    pp.write_text(json.dumps(cfg), encoding="utf-8", newline="\n")


def _raw(sb, item: str, name: str, **fields) -> None:
    """把一筆事件直接追加進沙盒帳本（模擬已發生的升級史；帳本格式與真寫入同形）。"""
    row = {"ev": name, "id": item, "by": "driver:rv", "ts": datetime.now().astimezone().isoformat(timespec="seconds"), **fields}
    with (sb.root / LEDGER_REL).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def _open_plain(ctx: CaseContext, sb, title: str) -> str:
    r = oi(sb, "open", "--title", title, "--source", "docs/01_requirements/src.md", "--scope", "REQ-X", "--kind", "auto", "--check", '{"realverify":"RV-L1"}', "--by", "human")
    m = re.search(r"OI-\d{8}-\d{3}", r.stdout + r.stderr)
    ctx.check(r.returncode == 0 and m is not None, f"立案失敗 rc={r.returncode} {r.stdout[-200:]}{r.stderr[-200:]}")
    return m[0]


@case("RV-IW6", "workprogress", refs=("OI-20261207-001", "E2E-WP-82", "REQ-WP-121"), sched=True)
def rv_iw6(ctx: CaseContext) -> None:
    """沙盒（`max_deferrals=1`）：真 `claude -p` 剛做完一回合 ⇒ 真 `run-driver` 讓路用盡升級（`escalate deferrals_exhausted`）；
    真 `openitems kick` ⇒ 末行 `kick=ok n=1`、帳本 `requeue` 後有新 `drive`、排程器現查 NextRunTime 非空、項目回 driven。
    負控（另一沙盒）：`attempts_exhausted` 升級項、已達 `max_requeues` 上限的 `deferrals_exhausted` 項，kick 皆 `n=0`、無 `requeue`。
    OI-20261229-003：預設（不帶放行開關）花 token 的項目先交主控、不讓路也不升級；讓路用盡在開關打開的對照組驗。"""
    if os.name != "nt":
        raise EnvMissing("真 schtasks 載具只在 Windows")
    sb = ctx.sandbox(probe_hooks=False)  # 只能一個沙盒：租約綁最後建立者，第二個沙盒會讓第一個 drive 被隔離拒絕
    prefix = _drive_setup(ctx, sb)
    ctx.grant_side_effects(sb, minutes=30, window=False)  # 副作用隔離：沙盒登記真排程需租約（REQ-SE-12）
    try:
        _set_params(sb, max_deferrals=1, max_requeues=2)
        # 負控先立：X＝驗證失敗升級、Y＝已用滿 2 次 requeue；此時 kick 必須 n=0、不寫任何 requeue
        x = _open_plain(ctx, sb, "rv 負控 X（驗證失敗升級）")
        _raw(sb, x, "escalate", reason="attempts_exhausted")
        y = _open_plain(ctx, sb, "rv 負控 Y（已達重驅上限）")
        for _ in range(2):
            _raw(sb, y, "escalate", reason="deferrals_exhausted")
            _raw(sb, y, "requeue", reason="deferrals_exhausted")
        _raw(sb, y, "escalate", reason="deferrals_exhausted")
        k0 = oi(sb, "kick")
        ctx.check(k0.returncode == 0 and "OPENITEMS_KICK=ok kick=ok n=0" in k0.stdout, f"負控 kick 應 n=0：rc={k0.returncode} {k0.stdout[-200:]}{k0.stderr[-200:]}")
        seeded = sum(1 for i in (x, y) for e in _events_of(sb, i) if e["ev"] == "requeue")
        ctx.check(seeded == 2, f"負控 kick 不得新增 requeue（只應有種子的 2 筆）：{seeded}")
        r = ctx.run_claude(sb, "Reply with exactly: RV_IW6_BUSY", timeout_s=150)
        ctx.check(r.rc == 0, f"主控回合 rc={r.rc}")
        mark_human_present(ctx, sb)
        held, held_drv = _open_and_drive(sb)
        out0 = _run_driver(sb, held, held_drv["task"])  # 預設：不帶開關
        conv = [e for e in _events_of(sb, held) if e["ev"] == "convert"]
        ctx.check("OPENITEMS_DRIVER=handed_to_main" in _last(out0.stdout) and bool(conv) and "no_main_agent" in str(conv[-1].get("why")), f"預設應交主控：{_last(out0.stdout)!r} {conv} {out0.stderr[-200:]}")
        ctx.check(not [e for e in _events_of(sb, held) if e["ev"] in ("start", "attempt", "escalate")], f"被拒的項目不得起跑、記次或升級：{_events_of(sb, held)}")
        ev(ctx, "default_handed_to_main", f"{_last(out0.stdout)}；convert no_main_agent、無 start／attempt／escalate")
        item, drv = _open_and_drive(sb)
        out = _run_driver(sb, item, drv["task"], {"AUTOSDD_HEADLESS_AUTOSTART": "1"})
        last = _last(out.stdout)
        ctx.check(out.returncode == 0 and "OPENITEMS_DRIVER=escalated" in last, f"讓路用盡應升級：rc={out.returncode} {last!r} {out.stderr[-200:]}")
        esc = [e for e in _events_of(sb, item) if e["ev"] == "escalate"]
        ctx.check(len(esc) == 1 and esc[0].get("reason") == "deferrals_exhausted", f"應有一筆 escalate(deferrals_exhausted)：{esc}")
        k = oi(sb, "kick")
        ctx.check(k.returncode == 0 and "OPENITEMS_KICK=ok kick=ok n=1" in k.stdout, f"kick 應重驅 1 項：rc={k.returncode} {k.stdout[-200:]}{k.stderr[-200:]}")
        evs = _events_of(sb, item)
        names = [e["ev"] for e in evs]
        ctx.check(names.count("requeue") == 1 and names.index("requeue") > names.index("escalate"), f"帳本應在 escalate 後有一筆 requeue：{names}")
        drives = [e for e in evs if e["ev"] == "drive"]
        ctx.check(len(drives) >= 2 and evs.index(drives[-1]) > evs.index([e for e in evs if e["ev"] == "requeue"][0]), f"requeue 後應有新 drive：{names}")
        live = _prefix_tasks(prefix)
        ctx.check(drives[-1]["task"] in live and bool(live[drives[-1]["task"]]), f"排程器現查：新工作應存在且 NextRunTime 非空：{live}")
        lst = oi(sb, "list")
        ctx.check(item in lst.stdout and "escalated" not in lst.stdout.split(item, 1)[1].splitlines()[0], f"重驅後項目不應仍是 escalated：{lst.stdout[-300:]}")

        seeded2 = sum(1 for i in (x, y) for e in _events_of(sb, i) if e["ev"] == "requeue")
        ctx.check(seeded2 == 2, f"主 kick 不得動負控項 X／Y（requeue 仍只有種子的 2 筆）：{seeded2}")
        ev(ctx, "escalated_requeue", f"run-driver {last}；kick n=1：requeue→新 drive {drives[-1]['task']} NextRunTime={live[drives[-1]['task']]}；負控 attempts_exhausted／已達上限 kick n=0")
    finally:
        left = _disarm_prefix(prefix)
    ctx.check(not left, f"前綴殘留排程：{left}")
