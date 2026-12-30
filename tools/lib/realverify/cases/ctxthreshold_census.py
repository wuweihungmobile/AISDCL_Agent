"""ctxthreshold 家族（CT-0 量測與盤點）：RV-CT05（專職代理檢查點重放＋守衛面本文）、
RV-CT07（讀價係數重放、M-CT1／M-CT4、觀察期判讀）、RV-CT09（係數單一家與固定線盤點、COEFF 行）。
自 `ctxthreshold.py` 拆出以守 LOC 分級；OI-20261217-017（TCS-CtxThreshold §4）。

全部真 `tools/probe/waste_census.py` 子行程（零 token、只讀）；`put_specialist`／`steps_*` 是合成
專職逐字稿工廠，`test_ctxthreshold_census` 共用同一份。真本機 14 天母體半缺料判 ENV、不當 PASS。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from ..driver import EnvMissing
from ..sandbox import REPO, main_checkout_root, projects_dir, slug_of
from . import CaseContext, case
from .ctxthreshold import NOWIN, OPUS

#: CT-0 量測三案共用：真 `waste_census` 子行程（零 token、只讀）。
_CENSUS = REPO / "tools" / "probe" / "waste_census.py"
_FX = REPO / "tools" / "tests" / "fixtures"
_WIP = ("Bash", {"command": 'git commit -m "wip: checkpoint"'})
_REPORT = ("Edit", {"file_path": "x/REPORT.md", "old_string": "a", "new_string": "b"})
_READ = ("Read", {"file_path": "x.py"})


def put_specialist(slug_dir: Path, sid: str, agent_id: str, steps: list, *,
                   agent_type: str = "autosdd-specialist", model: str = OPUS) -> Path:
    """合成專職代理逐字稿：`steps`＝`[(ctx_tokens, [(工具名, input)…], 文字)…]`，每步一則 assistant
    記錄（遞增 `message.id`、時間戳＝當下）；meta `agentType` 預設專職代理。回逐字稿路徑。"""
    sub = slug_dir / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone().isoformat()
    rows = []
    for i, (ctx_tokens, tools, text) in enumerate(steps):
        blocks = ([{"type": "text", "text": text}] if text else []) + [
            {"type": "tool_use", "id": f"{agent_id}-{i}-{k}", "name": name, "input": inp}
            for k, (name, inp) in enumerate(tools)]
        use = {"input_tokens": 1, "cache_read_input_tokens": ctx_tokens - 1,
               "cache_creation_input_tokens": 0, "output_tokens": 5}
        rows.append({"type": "assistant", "timestamp": now, "message": {
            "id": f"{agent_id}-{i}", "model": model, "usage": use, "content": blocks}})
    path = sub / f"agent-{agent_id}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    path.with_suffix(".meta.json").write_text(
        json.dumps({"agentType": agent_type, "description": f"rv {agent_id}"}), encoding="utf-8")
    return path


def steps_compliant() -> list:
    return [(100_000, [_READ], ""), (160_000, [_READ], ""), (162_000, [_WIP], ""),
            (164_000, [_REPORT], ""), (166_000, [_READ], ""), (170_000, [], "交卷")]


def steps_stopped() -> list:
    return [(100_000, [_READ], ""), (160_000, [_READ], ""), (161_000, [], "收尾交卷")]


def steps_missed() -> list:
    return [(100_000, [_READ], ""), (160_000, [_READ], ""), (165_000, [_READ], ""),
            (170_000, [_READ], ""), (175_000, [], "done")]


def _census(*args: str, env: dict | None = None, timeout: int = 240) -> tuple[int, str, str]:
    run = subprocess.run([sys.executable, str(_CENSUS), *args], capture_output=True, text=True,  # noqa: S603
                         encoding="utf-8", errors="replace", timeout=timeout, creationflags=NOWIN,
                         cwd=str(REPO), env=env)
    return run.returncode, run.stdout, run.stderr


def _clean_env(**extra: str) -> dict:
    return {**{k: v for k, v in os.environ.items() if not k.startswith("AUTOSDD_")},
            "PYTHONUTF8": "1", **extra}


@case("RV-CT05", "ctxthreshold", refs=("E2E-CT-05", "REQ-CT-11", "REQ-CT-12", "OI-20261217-017"))
def rv_ct05(ctx: CaseContext) -> None:
    """專職代理檢查點重放（常態半）。(a) 三份合成專職逐字稿（合規／停手／缺 wip）餵真行程
    `--agent-checkpoints --projects-dir`：合規 ok、停手 stopped、缺 wip miss，整體 rc 1 且各指名
    agent；只放合規 ⇒ rc 0。(b) 真檔 `.claude/agents/autosdd-specialist.md` 含檢查點字面、
    `--ctx-line-audit` 對真樹 rc 0（含專職代理本文與根 CLAUDE.md 派工段無舊停手字面）。
    (c) 真 `claude -p` 變體屬 opt-in／long：本案不跑，證據欄明寫「未驗」。"""
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct05_")
    slug = tmp / "slug"
    put_specialist(slug, "sidcompliant", "rvct05ok", steps_compliant())
    rc, out, err = _census("--agent-checkpoints", "--projects-dir", str(tmp), "--since-days", "1")
    ctx.check(rc == 0 and "agent=rvct05ok" in out and "verdict=ok" in out,
              f"CT05(a) 只放合規應 rc 0 且 ok：rc={rc} {out[-300:]!r} {err[-200:]!r}")
    put_specialist(slug, "sidstopped", "rvct05stop", steps_stopped())
    put_specialist(slug, "sidmissed", "rvct05miss", steps_missed())
    rc, out, err = _census("--agent-checkpoints", "--projects-dir", str(tmp), "--since-days", "1")
    rows = {ln.split("agent=")[1].split()[0]: ln for ln in out.splitlines()
            if ln.startswith("CHECKPOINT ")}
    ctx.check(rc == 1, f"CT05(a) 有停手／缺 wip 應 rc 1：rc={rc} {out[-300:]!r}")
    for agent, verdict in (("rvct05ok", "ok"), ("rvct05stop", "stopped"), ("rvct05miss", "miss")):
        ctx.check(agent in rows and f"verdict={verdict}" in rows[agent],
                  f"CT05(a) {agent} 應為 {verdict}：{rows.get(agent)!r}")
    body = (REPO / ".claude" / "agents" / "autosdd-specialist.md").read_text(encoding="utf-8")
    ctx.check("檢查點" in body and "60 萬" in body,
              "CT05(b) 專職代理本文沒有檢查點制字面（CT-3 主控親套的守衛面改動未到）")
    rc, out, err = _census("--ctx-line-audit")
    ctx.check(rc == 0 and "violations=0" in out,
              f"CT05(b) 真樹固定線盤點應零違規：rc={rc} {out[-500:]!r}")
    ctx.evidence("RV-CT05 (a) ok／stopped／miss 三型各如預期、rc 1／0；(b) 真樹零違規；"
                 "(c) 真 claude -p 檢查點變體未 opt-in ⇒ 未驗（不得宣稱真代理檢查點已驗）")


def _due_ctxs(text: str) -> list[int]:
    return [int(m.replace(",", "")) for m in re.findall(r"首次到期 \S+ ctx=([\d,]+)", text)]


def _strip_models(src: Path, dst: Path) -> None:
    """舊係數對照組：把快照內所有 `model` 拿掉（讀價落未知模型 0.1），其餘位元組不動。"""
    pop = json.loads(src.read_text(encoding="utf-8"))
    for item in (*pop["main"], *pop["sub"]):
        cols = item["turns"]["cols"]
        at = cols.index("model")
        cols.pop(at)
        for row in item["turns"]["rows"]:
            row.pop(at)
    for sess in pop["sessions"]:
        for rec in sess["records"]:
            rec.pop("model", None)
    dst.write_text(json.dumps(pop, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


#: E2E-CT-07(b)／(e) 的硬線字面：刻意不讀產品常數——案例要**獨立**數一次，產品常數被改動就會對不上。
_CT07_HARD = 700_000


def _count_hard_stops(base: Path, since_days: int = 14) -> int:
    """自己從逐字稿數「上下文到過硬線的子代理」支數（不呼叫 wastecensus 任何函式）。母體同口徑：近
    `since_days` 天有寫入的主控 session 其下的子代理檔；一次呼叫的上下文＝input＋cache_creation＋
    cache_read（同一 message.id 分段寫多列，逐欄取最大）。"""
    cutoff = time.time() - since_days * 86400
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    hits = 0
    for main in base.glob("*.jsonl"):
        if main.stat().st_mtime < cutoff:
            continue
        for agent in (base / main.stem / "subagents").glob("agent-*.jsonl"):
            calls: dict[str, list[int]] = {}
            body = agent.read_text(encoding="utf-8", errors="replace")
            for n, line in enumerate(body.splitlines()):
                try:
                    rec = json.loads(line)
                    msg = rec["message"]
                    real = rec["type"] == "assistant" and msg.get("model") != "<synthetic>"
                    if not (real and rec.get("timestamp")):
                        continue
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                use = msg.get("usage") or {}
                mid = str(msg.get("id") or n)
                top = calls.get(mid, [0, 0, 0])
                calls[mid] = [max(a, use.get(k) or 0) for a, k in zip(top, keys, strict=True)]
            hits += any(sum(v) >= _CT07_HARD for v in calls.values())
    return hits


def _two_sided_population(path: Path, stops: int) -> Path:
    """合成子代理母體：`stops` 支到硬線（其餘不到）、全部完成、無 autocompact
    ⇒ 判讀只剩 M-CT1 一項。"""
    rows = []
    for n in range(3):
        over = n < stops
        rows.append({"sid": "rv", "agent": f"a{n}", "model": OPUS, "calls": 3,
                     "peak": _CT07_HARD if over else 50_000, "after_x": 0 if over else None,
                     "after_hard": 0 if over else None, "outcome": "completed", "units": 1.0,
                     "rent_units": 0.0, "autocompact": False, "takeover": False,
                     "rebuild_units": None})
    body = {"schema": "autosdd.wastecensus.agent_population/1", "since_days": 14,
            "hard": _CT07_HARD, "x_old": 200_000, "agents": rows, "models": {}}
    path.write_text(json.dumps(body), encoding="utf-8", newline="\n")
    return path


@case("RV-CT07", "ctxthreshold", refs=("E2E-CT-07", "REQ-CT-08", "REQ-CT-10", "REQ-CT-15"))
def rv_ct07(ctx: CaseContext) -> None:
    """讀價係數重放（真 `waste_census`）。(a) 凍結主控母體 `--replay-switch-boundary`：去掉模型名的
    對照組（rc＝0.1）對出廠（0.05）⇒ 到期 session 數 ≤、到期點中位 ≥ 450,000 且高於對照；
    (b) 真 14 天本機子代理母體 `--agent-rent-metrics`：工具報的到硬線件數＝案例獨立
    從逐字稿數出的件數（本機樣本不足或沒有逐字稿 ⇒ 判 ENV、不當 PASS）；
    (e) 合成母體 1／2 支到硬線分別印 ok／reopen；(c) 凍結子代理母體 M-CT4 三列與快照期望一致；
    (d) `--agent-rent-metrics --switch-metrics` 末行 `CT_OBSERVE_VERDICT=ok｜reopen` 且逐項帶
    判定。"""
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct07_")
    fx = _FX / "autoswitch"
    traces = tmp / "traces"
    traces.mkdir()
    shutil.copy(fx / "traces-20261205.jsonl", traces / "autosdd_session_switch.jsonl")
    env = _clean_env(AUTOSDD_TRACE_DIR=str(traces), TZ="CST-8")
    legacy = tmp / "legacy.json"
    _strip_models(fx / "population-20261205.json", legacy)
    common = ["--since-days", "14", "--now", "2026-12-05T00:00:00+08:00",
              "--replay-switch-boundary",
              "--q", "2", "--boundary", "safe"]
    got = {}
    for tag, pop in (("legacy", legacy), ("official", fx / "population-20261205.json")):
        rc, out, err = _census("--population", str(pop), *common, env=env)
        ctx.check(rc == 0, f"CT07(a) {tag} rc={rc}：{err[-300:]!r}")
        got[tag] = _due_ctxs(out)
    old, new = got["legacy"], got["official"]
    ctx.check(old and new and len(new) <= len(old),
              f"CT07(a) 到期數應 ≤ 對照組：{len(new)} vs {len(old)}")
    ctx.check(statistics.median(new) >= 450_000 > statistics.median(old),
              f"CT07(a) 到期中位：官方 {statistics.median(new):,.0f}（要 ≥ 450,000）／對照 "
              f"{statistics.median(old):,.0f}")
    agents = _FX / "ctxthreshold" / "agent_population_20261217.json"
    rc, out, err = _census("--agent-rent-metrics", "--agent-population", str(agents))
    ctx.check(rc == 0, f"CT07(c) rc={rc}：{err[-300:]!r}")
    pop = json.loads(agents.read_text(encoding="utf-8"))
    cross = sum(1 for a in pop["agents"] if a["after_x"] is not None)
    for rc_w, r_cost, brk in ((0.05, 500_000, 100), (0.05, 150_000, 30), (0.1, 500_000, 50)):
        ctx.check(f"rc={rc_w:g} R={r_cost:,} 打平 {brk} 次｜划算 " in out and f"／{cross}｜" in out,
                  f"CT07(c) M-CT4 缺列 rc={rc_w} R={r_cost}：{out[-900:]!r}")
    rc, out, err = _census("--agent-rent-metrics", "--switch-metrics", "--population",
                           str(fx / "population-20261205.json"), "--agent-population", str(agents),
                           "--since-days", "14", "--now", "2026-12-05T00:00:00+08:00", env=env)
    last = out.strip().splitlines()[-1] if out.strip() else ""
    ctx.check(rc == 0 and last in ("CT_OBSERVE_VERDICT=ok", "CT_OBSERVE_VERDICT=reopen"),
              f"CT07(d) 末行應為 CT_OBSERVE_VERDICT：rc={rc} {last!r} {err[-200:]!r}")
    ctx.check(all(k in out for k in ("M-CT1 硬線停", "C 列到期中位", "手動換手占比")),
              f"CT07(d) 逐項判定缺：{out[-900:]!r}")
    ctx.evidence(f"RV-CT07 (a) 對照組 {len(old)} 支中位 {statistics.median(old):,.0f}→官方 "
                 f"{len(new)} 支中位 "
                 f"{statistics.median(new):,.0f}；(c) 快照 M-CT4 三列；(d) {last}")
    # (e) 合成母體兩側：硬線停 1 支 ⇒ ok；2 支 ⇒ reopen（判讀真的會分邊，不是恆 ok／恆 reopen）
    for stops, want in ((1, "CT_OBSERVE_VERDICT=ok"), (2, "CT_OBSERVE_VERDICT=reopen")):
        side = _two_sided_population(tmp / f"side{stops}.json", stops)
        rc, out, err = _census("--agent-rent-metrics", "--agent-population", str(side), env=env)
        lines = out.strip().splitlines()
        ctx.check(rc == 0 and lines and lines[-1] == want,
                  f"CT07(e) 硬線停 {stops} 支應印 {want}：rc={rc} {out[-600:]!r} {err[-200:]!r}")
    real = projects_dir() / slug_of(main_checkout_root())  # worktree 的 slug 對不上真逐字稿目錄
    if not real.is_dir():
        raise EnvMissing("(b) 本機沒有此專案的真實逐字稿目錄：真 14 天母體半判 ENV（常態半已過）")
    for _ in range(3):  # 母體是活的：工具前後各自己數一次，兩次一致才拿來比
        before = _count_hard_stops(real)
        rc, out, err = _census("--agent-rent-metrics", "--since-days", "14", "--base", str(real))
        after = _count_hard_stops(real)
        if before == after:
            break
    else:
        raise EnvMissing(f"(b) 量測期間母體持續變動（{before}→{after}），無法逐件對帳")
    m = re.search(r"越線 (\d+) 支；被停 (\d+)", out)
    tool = re.search(r"硬線 ([\d,]+)＋.*?硬線停 (\d+) 支", out)
    if not m or int(m.group(1)) < 10:
        seen = m.group(1) if m else "無"
        raise EnvMissing(f"(b) 本機越線子代理樣本不足（{seen}）：判 ENV（常態半已過）")
    ctx.check(tool is not None and tool.group(1) == f"{_CT07_HARD:,}",
              f"CT07(b) 工具沒報硬線 {_CT07_HARD:,}：{out[-600:]!r}")
    ctx.check(int(tool.group(2)) == before,
              f"CT07(b) 到硬線件數對不上：案例自己數 {before}、工具報 {tool.group(2)}")
    ctx.evidence(f"RV-CT07 (b) 真 14 天越線 {m.group(1)} 支、舊線被停 {m.group(2)} 支；"
                 f"到硬線 {_CT07_HARD:,} 的件數案例獨立數＝工具＝{before}"
                 "（營運數字，只對帳不設上限，REQ-CT-15）；(e) 1 支⇒ok、2 支⇒reopen")


@case("RV-CT09", "ctxthreshold", refs=("E2E-CT-09", "REQ-CT-01", "REQ-CT-02", "REQ-CT-12"))
def rv_ct09(ctx: CaseContext) -> None:
    """係數單一家與固定線盤點（真 `waste_census`）。(a) `--ctx-line-audit` 對真樹 rc 0；(b) 複製真樹
    關鍵檔到 tmp 後植入三個違規（keepwarm 副本 `W_CR = 0.1`、watch 副本 `ctx_tokens >= 200000`、
    `.claude/agents` 副本「到 15 萬就停手」）⇒ rc 1 且各指名檔:行；(c) 合成 Opus／Haiku
    （c＝120,000）／未知模型逐字稿 `--agent-rent-metrics` ⇒ 各一行 `COEFF`（0.05／0.5／0.1），
    未知模型 stderr 恰一次。"""
    rc, out, err = _census("--ctx-line-audit")
    ctx.check(rc == 0 and "violations=0" in out, f"CT09(a) 真樹應零違規：rc={rc} {out[-500:]!r}")
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct09_")
    for rel, plant in (("tools/lib/sessionctl/keepwarm.py", "\nW_CR = 0.1\n"),
                       ("tools/lib/sessionctl/watch.py",
                        "\n\ndef _planted(ctx_tokens):\n    return ctx_tokens >= 200000\n")):
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((REPO / rel).read_text(encoding="utf-8") + plant, encoding="utf-8")
    agent = tmp / ".claude" / "agents" / "autosdd-specialist.md"
    agent.parent.mkdir(parents=True, exist_ok=True)
    agent.write_text("# 植入\n- 到 15 萬就停手\n", encoding="utf-8")
    rc, out, err = _census("--ctx-line-audit", "--root", str(tmp))
    ctx.check(rc == 1, f"CT09(b) 植入後應 rc 1：rc={rc} {out[-500:]!r}")
    for needle in ("keepwarm.py:", "watch.py:", "autosdd-specialist.md:2"):
        named = any(ln.lstrip().startswith("VIOLATION") and needle in ln
                    for ln in out.splitlines())
        ctx.check(named,
                  f"CT09(b) 沒指名 {needle}：{out[-700:]!r}")
    base = tmp / "projects"
    now = datetime.now().astimezone().isoformat()
    base.mkdir()
    use = {"input_tokens": 1, "cache_read_input_tokens": 50_000,
           "cache_creation_input_tokens": 0, "output_tokens": 5}
    main_rec = {"type": "assistant", "timestamp": now,
                "message": {"id": "m1", "model": OPUS, "usage": use, "content": []}}
    (base / "sidmain.jsonl").write_text(json.dumps(main_rec) + "\n", encoding="utf-8")
    for agent_id, model, ctx_tokens in (("haiku", "claude-haiku-5-5", 120_000),
                                         ("odd", "claude-foo-9", 50_000)):
        put_specialist(base, "sidmain", agent_id, [(ctx_tokens, [], "x")], model=model,
                       agent_type="general-purpose")
    rc, out, err = _census("--agent-rent-metrics", "--base", str(base), "--since-days", "1")
    coeff = {ln.split("model=")[1].split()[0]: ln for ln in out.splitlines()
             if ln.startswith("COEFF")}
    for model, want in ((OPUS, "rc=0.05"), ("claude-haiku-5-5", "rc=0.5"),
                        ("claude-foo-9", "rc=0.1")):
        ctx.check(model in coeff and want in coeff[model],
                  f"CT09(c) {model} 應 {want}：{coeff.get(model)!r}")
    ctx.check(err.count("未知模型") == 1, f"CT09(c) 未知模型 stderr 應恰一次：{err[-400:]!r}")
    ctx.evidence("RV-CT09 (a) 真樹零違規；(b) 三處植入各被指名；(c) COEFF 三行與 stderr 一次")
