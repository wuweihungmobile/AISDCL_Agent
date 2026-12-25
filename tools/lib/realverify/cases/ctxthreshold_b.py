"""ctxthreshold 家族（下）：RV-CT04（續棒閘）、RV-CT06（舊 env 退役）、RV-CT10（n* 隨係數）。

OI-20261217-017 CT-4。全部真行程：真 PreToolUse hook 行程（`.claude/hooks/sessionctl_guard.py`，
stdin 餵 payload）、真 `sessionctl watch`／`keepwarm`、真 `quota_policy.py --print-env-example`、
`waste_census.py`；不 monkeypatch 被測模組、不改被測碼、環境不含任何 `*_OFF`。
CT-04 是真 hook＋合成逐字稿，不是真 `SendMessage` 工具呼叫（真模型不可確定性觸發；同型真模型實證
＝`sessionctl_gates.py` RV-M1）。
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .ctxthreshold import NOWIN, OPUS, SONNET, _put_agent, _quiet_watch
from .sessionctl_keepwarm import _finish
from .sessionctl_watch import NO_QUOTA, SESSIONCTL

HOOK = REPO / ".claude" / "hooks" / "sessionctl_guard.py"
POLICY = REPO / "tools" / "lib" / "quota_policy.py"
CENSUS = REPO / "tools" / "probe" / "waste_census.py"
RETIRED = "AUTOSDD_WATCH_AGENT_CTX_TOKENS"
NEW_KEYS = {"AUTOSDD_WATCH_AGENT_HARD_CTX_TOKENS": 700000.0,
            "AUTOSDD_WATCH_AGENT_STEADY_CTX_TOKENS": 100000.0,
            "AUTOSDD_WATCH_AGENT_REBUILD_UNITS": 500000.0, "AUTOSDD_WATCH_AGENT_Q": 1.0}
REASON = "續棒理由：上一棒只差一個檔未寫完"


def _age_agent(slug_dir: Path, sid: str, agent_id: str, minutes: float) -> None:
    """把合成代理逐字稿的時間戳往前推（造出快取已冷）。"""
    path = slug_dir / sid / "subagents" / f"agent-{agent_id}.jsonl"
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        then = datetime.fromisoformat(row["timestamp"]) - timedelta(minutes=minutes)
        row["timestamp"] = then.isoformat()
        rows.append(json.dumps(row))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _clean_hook_env(sb: Sandbox, **extra: str) -> dict:
    """沙盒環境去掉所有 `*_OFF`（`Sandbox.env` 預設會設 `AUTOSDD_SENTINEL_OFF`）；回傳前自檢。"""
    env = {k: v for k, v in sb.env(extra).items() if not k.endswith("_OFF")}
    return env


def _hook(sb: Sandbox, projects: Path, target: str, message: str, env: dict,
          sid: str | None = None) -> subprocess.CompletedProcess:
    sid = sid or sb.sid
    payload = {"hook_event_name": "PreToolUse", "tool_name": "SendMessage", "session_id": sid,
               "transcript_path": str(projects / f"{sid}.jsonl"),
               "tool_input": {"to": target, "message": message}}
    return subprocess.run(  # noqa: S603
        [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60, cwd=str(sb.root), env=env,
        creationflags=NOWIN)


def _trace_rows(env: dict) -> list[dict]:
    path = Path(env["AUTOSDD_TRACE_DIR"]) / "autosdd_session_switch.jsonl"
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


@case("RV-CT04", "ctxthreshold", refs=("E2E-CT-04", "REQ-CT-07", "OI-20261217-017"))
def rv_ct04(ctx: CaseContext) -> None:
    """真 hook 行程（PreToolUse／SendMessage）＋合成代理逐字稿。(a) 熱 600,000 互動、(b) 同但無人、
    (c) 冷 300,000 互動＋無人、(d) 冷 850,000 互動＋無人 rc 2、(e) (d) 互動＋`續棒理由：` rc 0 並
    落 `resume_gate_override`、無人仍 rc 2、(f) 目標代理不在本 sid ⇒ rc 0（TCS §9 D 現況）、
    (g) `AUTOSDD_RESUME_AGENT_TOKENS` 只准下修（下修 ⇒ 300,000 冷被擋；上修 ⇒ 850,000 仍擋）。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct04_")
    slug = tmp / "slug"
    _put_agent(slug, sb.sid, "rvct04hot", OPUS, 600_000)
    _put_agent(slug, sb.sid, "rvct04c300", OPUS, 300_000)
    _put_agent(slug, sb.sid, "rvct04c850", OPUS, 850_000)
    for aid in ("rvct04c300", "rvct04c850"):
        _age_agent(slug, sb.sid, aid, 10)
    other = uuid.uuid4().hex[:8] + "-" + uuid.uuid4().hex[:4]
    _put_agent(slug, other, "rvct04old", OPUS, 850_000)
    _age_agent(slug, other, "rvct04old", 10)
    inter = _clean_hook_env(sb)
    unatt = _clean_hook_env(sb, AUTOSDD_UNATTENDED="1")
    ctx.check(not any(k.endswith("_OFF") for k in (*inter, *unatt)), "hook 環境含 *_OFF")

    def run(target, env, message="hello", **kw):
        return _hook(sb, tmp, target, message, env, **kw)

    for tag, target, env in (("a", "rvct04hot", inter), ("b", "rvct04hot", unatt),
                             ("c-互動", "rvct04c300", inter), ("c-無人", "rvct04c300", unatt)):
        got = run(target, env)
        ctx.check(got.returncode == 0 and not got.stdout.strip() and not got.stderr.strip(),
                  f"CT04({tag})：要 rc 0 且無輸出：rc={got.returncode} {got.stderr[:200]!r}")
    for tag, env, head in (("d-互動", inter, "續棒成本閘"), ("d-無人", unatt, "續棒成本閘")):
        got = run("rvct04c850", env)
        miss = [w for w in (head, "改派新代理", "850,000", "5m") if w not in got.stderr]
        ctx.check(got.returncode == 2 and not miss,
                  f"CT04({tag})：要 rc 2 且含關鍵字：rc={got.returncode} 缺={miss} "
                  f"{got.stderr[:300]!r}")
    ctx.check("無人窗口" in run("rvct04c850", unatt).stderr, "CT04(d-無人)：沒有無人窗口字樣")
    n_over = sum(r.get("event") == "resume_gate_override" for r in _trace_rows(inter))
    got = run("rvct04c850", inter, f"hello\n{REASON}")
    ctx.check(got.returncode == 0 and not got.stderr.strip(),
              f"CT04(e-互動)：帶理由要放行：rc={got.returncode} {got.stderr[:200]!r}")
    rows = _trace_rows(inter)
    ctx.check(sum(r.get("event") == "resume_gate_override" for r in rows) == n_over + 1
              and any(r.get("event") == "resume_gate_block" for r in rows),
              f"CT04(e)：沒有 resume_gate_override 新痕跡：{[r.get('event') for r in rows]}")
    got = run("rvct04c850", unatt, f"hello\n{REASON}")
    ctx.check(got.returncode == 2, f"CT04(e-無人)：無人窗口理由無效仍 rc 2：rc={got.returncode}")
    for tag, target in (("f-他 sid 代理", "rvct04old"), ("f-不存在", "rvct04ghost")):
        got = run(target, inter)
        ctx.check(got.returncode == 0 and not got.stderr.strip(),
                  f"CT04({tag})：現況 fail-open 要 rc 0：rc={got.returncode} {got.stderr[:200]!r}")
    low = _clean_hook_env(sb, AUTOSDD_RESUME_AGENT_TOKENS="1")
    high = _clean_hook_env(sb, AUTOSDD_RESUME_AGENT_TOKENS="9999999")
    ctx.check(run("rvct04c300", low).returncode == 2, "CT04(g)：下修 1 後 300,000 冷應被擋")
    ctx.check(run("rvct04c850", high).returncode == 2, "CT04(g)：上修不得放寬（850,000 仍擋）")
    ctx.check(run("rvct04hot", low).returncode == 0, "CT04(g)：熱代理即使下修也放行")
    ctx.evidence("RV-CT04 (a)(b)(c) 放行；(d) 互動／無人 rc 2；(e) 互動 override 痕跡、無人仍擋；"
                 "(f) 他 sid fail-open；(g) 只准下修")


def _py(sb: Sandbox, code: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120, cwd=str(REPO), env=sb.env(), creationflags=NOWIN)


@case("RV-CT06", "ctxthreshold", refs=("E2E-CT-06", "REQ-CT-03", "REQ-CT-14", "OI-20261217-017"))
def rv_ct06(ctx: CaseContext) -> None:
    """(a) 真 watch：行程環境 `AUTOSDD_WATCH_AGENT_CTX_TOKENS=200000`＋Sonnet 300,000 子代理 ⇒
    stderr「已退役」、無判決、心跳 `ctx_max`＝70 萬（與未設相同）；(b) `.env.example` 新鮮（真
    `env_example_problems` 與 `--print-env-example` 比對）且無退役鍵；(c) `--print-env-example`
    無舊鍵、四新鍵出廠值正確。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct06_")
    _put_agent(tmp / "slug", sb.sid, "rvct06a", SONNET, 300_000)
    text0, beat0 = _quiet_watch(ctx, sb, tmp, label="CT06(a-未設)")
    text1, beat1 = _quiet_watch(ctx, sb, tmp, env_extra={RETIRED: "200000"}, label="CT06(a-退役鍵)")
    ctx.check(RETIRED not in text0 and "已退役" not in text0,
              f"CT06(a)：未設卻出聲：{text0[-200:]!r}")
    ctx.check("已退役" in text1 and RETIRED in text1, f"CT06(a)：沒有出聲退役鍵：{text1[-300:]!r}")
    ctx.check(all(b is not None and b.get("ctx_max") == 700000 for b in (beat0, beat1)),
              f"CT06(a)：ctx_max 應皆 700000：{beat0!r} {beat1!r}")
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    ctx.check(RETIRED not in example, "CT06(b)：.env.example 仍有退役鍵")
    got = _py(sb, "import sys;sys.path.insert(0,'tools/lib');import quota_policy as Q;"
                  "print(repr(Q.env_example_problems(open('.env.example',encoding='utf-8').read())))")
    ctx.check(got.returncode == 0 and got.stdout.strip() == "[]",
              f"CT06(b)：env_example_problems 非空：{got.stdout[:300]!r}{got.stderr[:200]!r}")
    run = subprocess.run([sys.executable, str(POLICY), "--print-env-example"],  # noqa: S603
                         capture_output=True, text=True, encoding="utf-8", timeout=60,
                         cwd=str(REPO), env=sb.env(), creationflags=NOWIN)
    same = run.stdout.replace("\r\n", "\n") == example.replace("\r\n", "\n")
    ctx.check(run.returncode == 0 and same,
              f"CT06(b)：--print-env-example 與 .env.example 不同步：rc={run.returncode}")
    ctx.check(RETIRED not in run.stdout, "CT06(c)：ENV_SPEC 輸出含退役鍵")
    for key, want in NEW_KEYS.items():
        found = [ln.split("=", 1)[1].strip() for ln in run.stdout.splitlines()
                 if ln.startswith(f"{key}=")]
        ctx.check(len(found) == 1 and float(found[0]) == want,
                  f"CT06(c)：{key} 出廠值要 {want:g}：{found}")
    ctx.evidence("RV-CT06 (a) 退役鍵出聲不生效 ctx_max=700000；(b) .env.example 新鮮無舊鍵；"
                 "(c) 四新鍵出廠值 700000／100000／500000／1.0")


def _put_main(slug: Path, sid: str, model: str, ctx_tokens: int, age_s: float) -> Path:
    """合成主控逐字稿：一筆 assistant（`age_s` 秒前、cache_read 撐上下文）⇒ 快取熱、錨點已過期。"""
    slug.mkdir(parents=True, exist_ok=True)
    stamp = (datetime.now().astimezone() - timedelta(seconds=age_s)).isoformat()
    row = {"type": "assistant", "timestamp": stamp, "message": {
        "id": f"{sid}-0", "model": model, "stop_reason": "end_turn", "usage": {
            "input_tokens": 1, "cache_read_input_tokens": ctx_tokens - 1,
            "cache_creation_input_tokens": 0, "output_tokens": 5}}}
    path = slug / f"{sid}.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return path


def _keepwarm_ledger(sb: Sandbox, projects: Path, sid: str, model: str, label: str) -> dict:
    _put_main(projects / "slug", sid, model, 300_000, 90)
    env = sb.env({**NO_QUOTA, "CLAUDE_PROJECT_DIR": str(sb.root)})
    proc = popen_into(sb.procs,  # noqa: S603
        [sys.executable, str(SESSIONCTL), "keepwarm", "--sid", sid, "--projects-dir",
         str(projects / "slug"), "--min", "1", "--poll-sec", "1"], cwd=str(sb.root), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=NOWIN)
    rc, text, last, _ended = _finish(proc, 120)
    path = Path(env["AUTOSDD_TRACE_DIR"]) / "keepwarm" / f"{sid}.json"
    ok = path.is_file()
    return {"rc": rc, "last": last, "text": text,
            "row": json.loads(path.read_text(encoding="utf-8")) if ok else None, "label": label}


@case("RV-CT10", "ctxthreshold", refs=("E2E-CT-10", "REQ-CT-09", "OI-20261217-017"))
def rv_ct10(ctx: CaseContext) -> None:
    """c＝300,000 的保溫 n*：(a) Opus 真 `sessionctl keepwarm --min 1` ⇒ 保溫帳 `n_star`＝
    ⌊2.0·c/(2·0.05·c+4500)⌋＝17；(b) 未知模型（rc 0.1）＝⌊2.0·c/(2·0.1·c+4500)⌋＝9；(c) census
    `sections_keep.n_star` 與產品同式同值，`waste_census --switch-metrics` 真跑 rc 0；
    (d) longwait `n_s*`＝⌊1.25·c/(rc·c+1500)⌋（Opus 22／未知 11）；(e) `quotawall_calc.p_of(c)`＝
    64,500＝讀額度權重常數 0.1（`QUOTA_READ_WEIGHT`）、與成本面 `read_weight`（Opus 0.05）分開。"""
    sb = ctx.sandbox()
    tmp = ctx.tmpdir("AutoSDD_RealVerify_ct10_")
    c = 300_000
    want = {"opus": int(2.0 * c // (2 * 0.05 * c + 4500)),
            "unknown": int(2.0 * c // (2 * 0.1 * c + 4500))}
    ctx.check(want == {"opus": 17, "unknown": 9}, f"CT10：預期值自算偏離規格：{want}")
    got = {}
    for tag, model in (("opus", OPUS), ("unknown", "claude-rvct10-unknown-9")):
        sid = sb.sid if tag == "opus" else str(uuid.uuid4())
        r = _keepwarm_ledger(sb, tmp, sid, model, tag)
        got[tag] = r
        pinged = r["last"].startswith("KEEPWARM_VERDICT=ping")
        ctx.check(r["rc"] == 0 and r["row"] is not None and pinged,
                  f"CT10({tag})：keepwarm rc={r['rc']} 末行={r['last']!r} 帳={r['row']!r} "
                  f"輸出={r['text'][-300:]!r}")
        ctx.check(r["row"]["n_star"] == want[tag] and f"n={want[tag]}" in r["last"],
                  f"CT10({tag})：n* 要 {want[tag]}：帳={r['row']} 末行={r['last']!r}")
    ctx.check(got["unknown"]["row"]["n_star"] < got["opus"]["row"]["n_star"],
              "CT10：未知模型 n* 應較小")
    code = ("import sys,json;sys.path.insert(0,'tools');sys.path.insert(0,'tools/lib');"
            "from lib.sessionctl import costmodel, longwait, quotawall_calc;"
            "from lib.wastecensus import sections_keep as sk;"
            "o,u,c=sys.argv[1],sys.argv[2],300000;"
            "print(json.dumps({'ck':[sk.n_star(c,o),sk.n_star(c,u)],"
            "'ns':[longwait.n_s_star(c,o),longwait.n_s_star(c,u)],'p':quotawall_calc.p_of(c),"
            "'qrw':costmodel.QUOTA_READ_WEIGHT,'rw':costmodel.read_weight(o,c)}))")
    py = _py(sb, code, OPUS, "claude-rvct10-unknown-9")
    ctx.check(py.returncode == 0, f"CT10：量測行程失敗 rc={py.returncode} {py.stderr[-300:]!r}")
    val = json.loads(py.stdout.strip().splitlines()[-1])
    ctx.check(val["ck"] == [want["opus"], want["unknown"]],
              f"CT10(c)：census n* 與產品不同源：{val['ck']}")
    ctx.check(val["ns"] == [22, 11], f"CT10(d)：longwait n_s* 要 [22, 11]：{val['ns']}")
    ctx.check(val["p"] == 64_500 and val["qrw"] == 0.1 and val["rw"] == 0.05,
              f"CT10(e)：quotawall_calc 要維持額度權重 0.1、成本面 0.05 分開：{val}")
    (tmp / "census_out.jsonl").write_text("", encoding="utf-8")
    run = subprocess.run(  # noqa: S603
        [sys.executable, str(CENSUS), "--switch-metrics", "--since-days", "1", "--base",
         str(tmp / "slug"), "--out", str(tmp / "census_out.jsonl")], capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=240, cwd=str(REPO), env=sb.env(),
        creationflags=NOWIN)
    # WHY 不斷言輸出內 n*：census F1 段只印加權單位彙總，不印 n*（見 sections_keep.replay_p1）；
    # n* 同源由上方「同行程 import sections_keep.n_star」比對保證，這裡只驗真行程 rc 0＋M-K 段。
    ctx.check(run.returncode == 0 and "M-K" in run.stdout,
              f"CT10(c)：waste_census --switch-metrics rc={run.returncode} {run.stderr[-300:]!r}")
    ctx.evidence(f"RV-CT10 n* opus={want['opus']}／未知={want['unknown']}（保溫帳）；census 同值；"
                 f"n_s*={val['ns']}；quotawall_calc p(c)={val['p']:,.0f}（額度權重 0.1）")
