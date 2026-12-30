# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-WP71（E2E-WP-71／REQ-WP-108，TCS-WorkProgress r5.1）：無人身分（S4U）真的讀得到額度，讀不到時帶具名原因。

真排程：以 S4U 身分一次性登記三支 `AutoSDD_RealVerify_` 工作（正面／憑證不可讀／憑證過期），各跑 `tools/probe/realverify_s4u_pace_job.py`
（`--pace` 子行程＋`throttle.read_pace`＋失敗變體另走真 `driver_run.run_driver`）；另以互動身分起同一支腳本當基準。
S4U 註冊需提權：非提權視窗 ⇒ `EnvMissing`（rc 2），不退回 Interactive。判決三態：真環境（憑證不在／本身已過期／
互動基準也量不到）⇒ ENV；其餘全有證據才 PASS。**強制走補量**：S4U 的額度快取目錄是尚未建立的子目錄，讀數只能來自 S4U
自己打端點，並斷言快取檔 `measured_at` 晚於排程觸發時刻。權杖恢復備案不會叫到真 claude：PATH 前插替身，job 自驗。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from lib import platform_utils
from probe import realverify_s4u_pace_job as job

from .. import fakeclaude, sched
from ..driver import EnvMissing
from ..sandbox import REPO, Sandbox
from . import CaseContext, case
from .prd_px_lib import ev

ASSERTS = ("s4u_logon", "pos_verdict", "pos_pace_parse", "pos_pct_diff_pp", "pos_cache_fresh",
           "unreadable_detail", "expired_detail", "degraded_one_each", "fail_closed")
PCT_TOLERANCE_PP = 2.0
LEAD_SECONDS = 60          # 觸發時刻離登記完成的餘裕（三個登記約數秒）
WAIT_AFTER_FIRE_S = 240    # 觸發後等 job 落 done 的上限
MIN_TOKEN_LEFT_S = 600     # 真權杖須至少還有 10 分鐘（涵蓋基準＋S4U 正面兩次取數）
VARIANTS = ("pos", "unreadable", "expired")
_AXIS = re.compile(r"kind=(\w+) ([\d.]+)%")
_DISPATCH = re.compile(r"現在可派 (\d+) 個")
SHORT, WEEK = ("session", "five_hour"), ("weekly_all", "seven_day")


# ───────────────────────────── 純判準（單測以假資料密閉驗）
def parse_verdict(text: str) -> dict | None:
    """首個 `QUOTA_VERDICT=` 行 → `{action, acct, measured_at, deg, why…}`；沒有該行 ⇒ None。"""
    for ln in text.splitlines():
        if ln.startswith("QUOTA_VERDICT="):
            toks = ln.split()
            out = {"action": toks[0].split("=", 1)[1]}
            out.update(t.split("=", 1) for t in toks[1:] if "=" in t)
            return out
    return None


def axes_of(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for kind, pct in _AXIS.findall(text):
        out.setdefault(kind, float(pct))
    return out


def judge_positive(s4u: str, inter: str, read: dict) -> tuple[list[str], float]:
    """S4U 正面判準（TCS r5.1）；回 `(問題清單, 最大百分比差)`。"""
    bad: list[str] = []
    sv, iv = parse_verdict(s4u), parse_verdict(inter)
    if sv is None:
        return ["S4U 輸出沒有 QUOTA_VERDICT= 行"], 0.0
    if "deg" in sv or "deg=unmeasured" in s4u:
        bad.append(f"S4U 判決含 deg=unmeasured（why={sv.get('why')}）：量不到")
    if sv.get("acct") in (None, "none") or sv.get("measured_at") in (None, "none"):
        bad.append(f"S4U acct／measured_at 為 none：{sv}")
    if iv is None or sv.get("acct") != iv.get("acct"):
        bad.append(f"S4U acct={sv.get('acct')} 與互動基準 acct={(iv or {}).get('acct')} 不同")
    if not _DISPATCH.search(s4u):
        bad.append("S4U 輸出缺「現在可派 <N> 個」")
    ax = axes_of(s4u)
    if not any(k in ax for k in SHORT) or not any(k in ax for k in WEEK):
        bad.append(f"S4U 輸出缺短窗或週窗軸：{sorted(ax)}")
    if read.get("ok") is not True:
        bad.append(f"S4U 內 throttle.read_pace 不是 ok：{read}")
    base = axes_of(inter)
    diffs = {k: abs(ax[k] - base[k]) for k in ax if k in base}
    worst = max(diffs.values(), default=0.0)
    if not diffs:
        bad.append("S4U 與互動基準沒有任何同名軸可比")
    elif worst > PCT_TOLERANCE_PP:
        bad.append(f"同名軸百分比差 {worst:.2f}pp > {PCT_TOLERANCE_PP}pp：{diffs}")
    return bad, worst


def cache_fresh_problem(cache_file: Path, trigger: datetime) -> str:
    """S4U 自己補量的憑證：快取檔存在且 `measured_at` 不早於排程觸發時刻；否則回原因（空字串＝過）。

    兩個時刻都只到秒：觸發後一秒內就量好＝同一秒，是正常的快，不是舊讀數（2026-12-30 提權真跑實例）；
    快取子目錄在觸發前是空的，不會有別人先寫好的讀數。"""
    try:
        got = datetime.fromisoformat(str(json.loads(cache_file.read_text(encoding="utf-8")).get("measured_at")))
    except (OSError, ValueError):
        return f"S4U 的額度快取子目錄沒有可讀的 autosdd_quota.json：{cache_file}（讀數可能來自互動身分的快取＝假陽性）"
    if got.tzinfo is None:
        got = got.astimezone()
    return "" if got >= trigger else f"快取 measured_at={got.isoformat()} 早於觸發時刻 {trigger.isoformat()}"


def judge_failure(detail: str, pace_text: str, read: dict, oi: dict, traces: dict[str, list[str]]) -> list[str]:
    """失敗變體判準：判決行 `deg=unmeasured why=<detail>`、read_pace 讀不到且 reason＝detail、OI 驅動器
    deferred(quota) 帶 detail、各取數段痕跡恰一筆且 source＝detail。"""
    bad: list[str] = []
    v = parse_verdict(pace_text)
    if not v or v.get("deg") != "unmeasured" or v.get("why") != detail:
        bad.append(f"--pace 判決行缺 deg=unmeasured why={detail}：{v}")
    if read.get("ok") is not False or read.get("reason") != detail:
        bad.append(f"read_pace 應 ok=False reason={detail}：{read}")
    atts = oi.get("attempts") or []
    last = atts[-1] if atts else {}
    if not (last.get("result") == "deferred" and last.get("reason") == "quota" and last.get("detail") == detail):
        bad.append(f"OI attempt 應為 deferred／quota／detail={detail}：{last}")
    for label, lines in traces.items():
        rows = [json.loads(x) for x in lines if x.strip()]
        if len(rows) != 1 or rows[0].get("source") != detail:
            bad.append(f"degraded 痕跡（{label}）應恰一筆且 source={detail}：{rows}")
    return bad


#: 觸發時刻離互動基準量測的額外餘裕（秒）；底數是產品自己的補量節流 `QUOTA_CACHE_TTL_SECONDS`
RATE_GAP_SLACK_S = 30


def fire_time(now: datetime, inter_measured_at: str | None, lead_s: int = LEAD_SECONDS) -> datetime:
    """S4U 觸發時刻：至少 `now+lead_s`，且晚於互動基準量測 `QUOTA_CACHE_TTL_SECONDS+餘裕`。
    WHY（OI-20261207-009，RV-WP71_20261216T210140）：基準 21:00:28 量完、pos 在 64 秒後 21:01:32 同帳號再打
    usage 端點 ⇒ 429（`http-429-unmeasured`）。產品自己每個快取家至多每 TTL 補量一次、遇 429 刻意不重試；
    案例兩個沙盒快取各打一次，等於繞過該節流。pos 必須自己量（`pos_cache_fresh`），故改錯開時序而非共用快取。"""
    from lib.quota_gate import (
        QUOTA_CACHE_TTL_SECONDS,  # noqa: PLC0415 — lazy：與 throttle 同理，免拖重依賴進案例載入
    )

    fire = now + timedelta(seconds=lead_s)
    try:
        measured = datetime.fromisoformat(str(inter_measured_at))
    except ValueError:
        return fire.replace(microsecond=0)
    if measured.tzinfo is None:
        measured = measured.astimezone()
    gap = measured.astimezone(fire.tzinfo) + timedelta(seconds=QUOTA_CACHE_TTL_SECONDS + RATE_GAP_SLACK_S)
    return max(fire, gap).replace(microsecond=0)


def expired_copy(creds: dict, now: datetime, ago: timedelta = timedelta(hours=1)) -> dict:
    """憑證副本：只改 `claudeAiOauth.expiresAt`（毫秒 epoch）為過去時刻，其餘原樣。"""
    out = json.loads(json.dumps(creds))
    out.setdefault("claudeAiOauth", {})["expiresAt"] = int((now - ago).timestamp() * 1000)
    return out


# ───────────────────────────── 載具
def real_credentials(now: datetime) -> dict:
    """真環境憑證（只讀欄位時刻、不印 token）；不在／本身快過期 ⇒ `EnvMissing`（不得判 PASS 也不得判 FAIL）。"""
    path = platform_utils.claude_home() / ".credentials.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EnvMissing(f"真環境沒有可讀的憑證檔（no-credentials）：{path}") from exc
    exp = (data.get("claudeAiOauth") or {}).get("expiresAt")
    if not isinstance(exp, (int, float)) or exp / 1000 - now.timestamp() < MIN_TOKEN_LEFT_S:
        raise EnvMissing("真環境權杖已過期或不足 10 分鐘（token-expired）：先開一次互動 Claude Code 刷新再跑")
    return data


def make_spec(sb: Sandbox, variant: str, *, py: str, fakebin: Path, cfg: Path | None = None, oi: bool = False) -> tuple[dict, Path]:
    """spec＋spec 檔路徑。額度快取目錄刻意**不建立**（強制 S4U 自補量）；正面變體 read_pace 與 `--pace` 共用快取。"""
    base = sb.root / "s4u" / variant
    spec = {"out": str(base / "out"), "cache": str(base / "cache_pace"), "tmp": str(base / "tmp_pace"),
            "trace": str(base / "trace"), "py": py, "fakebin": str(fakebin)}
    shared = variant in ("pos", "inter")  # 兩者都是「量得到」的路徑：共用快取免多打一次端點（429 風險）
    spec["rp_cache"] = spec["cache"] if shared else str(base / "cache_rp")
    spec["rp_tmp"] = spec["tmp"] if shared else str(base / "tmp_rp")
    if cfg is not None:
        spec["cfg"] = str(cfg)
    if oi:
        spec["oi_root"] = str(base / "oi_root")
    base.mkdir(parents=True, exist_ok=True)
    path = base / "spec.json"
    path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    return spec, path


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _lines(path: Path) -> list[str]:
    return _text(path).splitlines()


def error_summary(text: str, limit: int = 300) -> str:
    """`job_error.txt`（traceback）濃縮成**單行**：例外行（`型別: 訊息`，傳統 traceback 的末行）＋最內層
    `檔:行 in 函式`。WHY：runner 只印失敗訊息的第一行；舊版 `text[-400:]` 從 traceback 中間切入，第一行只剩
    `vents)]` 這種殘尾，真因與「排程器回讀」全在被丟掉的後續行（OI-20261207-009）。"""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "（job_error.txt 空或不存在）"
    exc = lines[-1].strip()
    frames = [ln.strip() for ln in lines if ln.lstrip().startswith("File ")]
    where = ""
    if frames:
        m = re.match(r'File "(?:.*[\\/])?([^"\\/]+)", line (\d+), in (\S+)', frames[-1])
        where = f" @ {m.group(1)}:{m.group(2)} in {m.group(3)}" if m else f" @ {frames[-1][:80]}"
    one = exc if len(exc) <= limit else exc[:limit // 2] + "…" + exc[-(limit // 2):]
    return one + where


def wait_done(specs: dict[str, dict], deadline: float) -> dict[str, str]:
    """等每個變體的 `done` 檔；回 `{變體: ok|error|timeout}`。"""
    state: dict[str, str] = {}
    while True:
        for name, spec in specs.items():
            done = Path(spec["out"]) / job.DONE
            if name not in state and done.is_file():
                state[name] = _text(done).strip() or "error"
        if len(state) == len(specs) or time.monotonic() >= deadline:
            break
        time.sleep(2)
    return {n: state.get(n, "timeout") for n in specs}


def run_inter(py: str, spec_path: Path) -> int:
    """互動身分基準：同一支 job 腳本、同一份 spec 格式；回 rc。"""
    pr = subprocess.run([py, str(Path(job.__file__)), str(spec_path)], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=300, check=False, stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return pr.returncode


def _py() -> str:
    exe = REPO / ".venv" / "Scripts" / "python.exe"
    return str(exe) if exe.is_file() else sys.executable


def _on_windows() -> bool:
    """平台縫：案例流程測試在各平台以假排程器跑完整判決（不得被平台閘提早擋成 ENV）。"""
    return os.name == "nt"


@case("RV-WP71", "workprogress", refs=("E2E-WP-71", "REQ-WP-108"), sched=True)
def rv_wp71(ctx: CaseContext) -> None:
    if not _on_windows():
        raise EnvMissing("S4U 排程只在 Windows 可跑")
    now = datetime.now().astimezone()
    creds = real_credentials(now)
    sb = ctx.sandbox(probe_hooks=False)
    ctx.grant_side_effects(sb, window=False)
    ctx.fake_claude(sb, "fail")
    fakebin = sb.home / fakeclaude.EXE_REL.parent
    py = _py()
    # 失敗時把整個 s4u 目錄（各變體 out／trace／oi_root／pace.txt／job_error.txt）外帶到保留證據；
    # `cfg` 內有真憑證副本（含 token）不外帶。沙盒清理會刪光這些，不登記就再也查不到（OI-20261207-009）
    ctx.keep_tree_on_failure("s4u", sb.root / "s4u", ignore=("cfg",))
    cfg_bad, cfg_exp = sb.root / "s4u" / "unreadable" / "cfg", sb.root / "s4u" / "expired" / "cfg"
    (cfg_bad / ".credentials.json").mkdir(parents=True)  # 路徑被目錄佔住 ⇒ 讀檔必得 OSError（不可讀，免動 ACL）
    cred_copy = cfg_exp / ".credentials.json"
    cfg_exp.mkdir(parents=True)
    cred_copy.write_text(json.dumps(expired_copy(creds, now)), encoding="utf-8")
    try:
        specs, paths = {}, {}
        for name, cfg, oi in (("pos", None, False), ("unreadable", cfg_bad, True), ("expired", cfg_exp, True)):
            specs[name], paths[name] = make_spec(sb, name, py=py, fakebin=fakebin, cfg=cfg, oi=oi)
        specs["inter"], paths["inter"] = make_spec(sb, "inter", py=py, fakebin=fakebin)
        # ── 互動身分基準（同一支腳本、同一份碼）；真環境量不到 ⇒ ENV，不登記任何排程
        rc = run_inter(py, paths["inter"])
        inter_out = Path(specs["inter"]["out"])
        inter_text = _text(inter_out / "pace.txt")
        iv = parse_verdict(inter_text) or {}
        if rc != 0 or iv.get("deg") == "unmeasured" or iv.get("acct") in (None, "none"):
            raise EnvMissing(f"互動基準量不到額度（rc={rc} why={iv.get('why')}）：{error_summary(_text(inter_out / job.ERROR))}")
        # ── S4U 一次性登記（需提權；失敗 ⇒ S4UUnavailable＝EnvMissing）
        start = datetime.now().astimezone()
        fire = fire_time(start, iv.get("measured_at"))
        ctx.evidence(f"S4U 觸發時刻 {fire.isoformat()}（互動基準 measured_at={iv.get('measured_at')}；錯開補量節流避 429）")
        triggers: dict[str, datetime] = {}
        for name in VARIANTS:
            rb = ctx.sched_register(f"wp71_{name}_{sb.sid[:8]}", fire.replace(tzinfo=None).isoformat(timespec="seconds"),
                                    f'"{Path(job.__file__)}" "{paths[name]}"', s4u_workdir=str(REPO))
            triggers[name] = datetime.fromisoformat(rb["next_run_time"])
            ctx.check(rb.get("logon_type") == "S4U", f"{name} 回讀 LogonType={rb.get('logon_type')!r}，不是 S4U")
        ev(ctx, "s4u_logon", f"S4U×{len(VARIANTS)}")
        ctx.evidence(f"排程器自報 NextRunTime（憑證）：{ {n: t.isoformat() for n, t in triggers.items()} }")
        got = wait_done({n: specs[n] for n in VARIANTS}, time.monotonic() + (fire - start).total_seconds() + WAIT_AFTER_FIRE_S)
        broken = []
        for name, state in got.items():
            if state != "ok":  # 回讀排程器只在失敗時做
                err = error_summary(_text(Path(specs[name]["out"]) / job.ERROR))
                back = " ".join(str(sched.read_back(f"wp71_{name}_{sb.sid[:8]}")).split())[:200]
                broken.append(f"{name} job {state}：{err} ｜排程器回讀={back}")
        # 單行（runner 只印第一行）、全變體一次報；完整 job 輸出由 keep_failure_evidence 外帶（見上方登記）
        ctx.check(not broken, " ‖ ".join(broken))
        # ── 正面
        pos = Path(specs["pos"]["out"])
        s4u_text = _text(pos / "pace.txt")
        bad, worst = judge_positive(s4u_text, inter_text, _read_json(pos / "read_pace.json"))
        _parse_ok(ctx, s4u_text)
        ctx.check(not bad, "；".join(bad))
        sv = parse_verdict(s4u_text) or {}
        ev(ctx, "pos_verdict", f"acct={sv.get('acct')} measured_at={sv.get('measured_at')}")
        ev(ctx, "pos_pct_diff_pp", f"{worst:.2f}")
        fresh = cache_fresh_problem(Path(specs["pos"]["cache"]) / "autosdd_quota.json", triggers["pos"])
        ctx.check(not fresh, fresh)
        ev(ctx, "pos_cache_fresh", f"measured_at>=trigger={triggers['pos'].isoformat()}")
        # ── 失敗變體
        for name, detail, key in (("unreadable", "no-credentials", "unreadable_detail"),
                                  ("expired", "token-expired", "expired_detail")):
            out, spec = Path(specs[name]["out"]), specs[name]
            traces = {"pace": _lines(Path(spec["tmp"]) / "autosdd_quota_degraded.jsonl"),
                      "read_pace": _lines(Path(spec["rp_tmp"]) / "autosdd_quota_degraded.jsonl")}
            bad = judge_failure(detail, _text(out / "pace.txt"), _read_json(out / "read_pace.json"),
                                _read_json(out / "oi_attempt.json"), traces)
            ctx.check(not bad, f"{name}：" + "；".join(bad))
            ev(ctx, key, detail)
        ev(ctx, "degraded_one_each", "2變體×2段=4筆")
        ev(ctx, "fail_closed", "deferred×2（read_pace.ok=False、attempt.reason=quota）")
        ev(ctx, "pos_pace_parse", "ok")
        n_fake = len(fakeclaude.calls(sb.home))
        ctx.check(n_fake == 1, f"替身 claude 應恰被叫 1 次（只有 expired 變體的權杖恢復備案；正面權杖有效、unreadable 無憑證）：{n_fake}")
        ctx.evidence(f"替身 claude 呼叫次數={n_fake}（expired 變體的恢復備案被觸發，只叫到替身）")
    finally:
        cred_copy.unlink(missing_ok=True)  # 憑證副本含真 token：用完即刪，不等沙盒整體清理


def _parse_ok(ctx: CaseContext, text: str) -> None:
    """`throttle.parse_pace(S4U 輸出).ok` 必為真（OI 驅動器實際吃的解析器）。"""
    from lib.openitems import throttle  # noqa: PLC0415 — lazy：頂層會把 openitems 帶進所有案例載入

    pace = throttle.parse_pace(text, datetime.now().astimezone())
    ctx.check(pace.ok, f"throttle.parse_pace(S4U 輸出).ok 不為真：reason={pace.reason}")
