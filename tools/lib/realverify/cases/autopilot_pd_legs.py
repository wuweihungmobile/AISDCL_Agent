# ruff: noqa: E501
# WHY：全檔以中文敘述斷言訊息，東亞寬字元計 2 欄、折行會切斷句意；E501 於本檔整體豁免。
"""RV-AP-PD04～06（TCS-Autopilot §10.3／§10.6；REQ-AP-CI-11／12；OI-20261210-023）。

不跑整個 `autopilot merge`（那會跑全套又推 GitHub 預跑）：以獨立子行程呼叫容器腿總成
`container_legs.run_container_legs`（合入走的同一條路）對拋棄式 clone 真跑 docker。
子行程以 tee runner 收下每次 `docker run` 的完整輸出（腿本身只留尾 40 行）。
判決是純函式（`judge_*`，三態 pass／fail／env），單元層以假資料驗。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from lib.autopilot import cimap, cimap_table, engine_bridge_leg, linuxleg

from ..driver import EnvMissing
from ..sandbox import REPO
from . import CaseContext, case
from .autopilot_pd_lib import Box, docker_ready, git, reverse_hunks, run

PROBE_TEST = "tools/tests/test_realverify_sched_acl_owner.py"
ORCH_FIX, ORCH = "1ed47f31", "AgentConsole/engine-bridge/app/research/orchestrator.py"
MINI_FIX = "3a0d285d"
MINI = "AgentConsole/backend/src/test/java/com/aisdlc/minibridge"
D77 = "test_D_77_a_cancel_landing"
LATE_WRITE = "aRequestStillDelayedWhenTheBridgeIsResetNeverMutatesIt"
LEGS_TIMEOUT = 5400
_RESULT = "PD_LEGS_JSON="

#: 子行程本體：argv＝repo clone base tip log
_RUNNER = """\
import json, subprocess, sys
from pathlib import Path
repo, clone, base, tip, log = sys.argv[1:6]
sys.path[:0] = [str(Path(repo) / "tools"), str(Path(repo) / "tools" / "lib")]
from lib.autopilot import container_legs

def tee(argv, **kw):
    proc = subprocess.run(argv, **kw)
    if argv[:2] == ["docker", "run"]:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write("== " + " ".join(map(str, argv)) + "\\n" + (proc.stdout or "") + (proc.stderr or "") + "\\n")
    return proc

res = container_legs.run_container_legs(Path(clone), base, tip, runner=tee)
print("PD_LEGS_JSON=" + json.dumps({"fields": res.fields(), "uncovered": res.uncovered,
      "legs": [{"name": r.name, "value": r.value, "reason": r.reason, "img": r.img} for r in res.legs]}))
"""


def ct_units() -> set[str]:
    """覆蓋表裡「有容器執行者」的單位名（`workflow/job`）。"""
    return {f"{w}/{j}" for (w, j), ids in cimap_table.EXECUTORS.items() if any(x.startswith("ct:") for x in ids)}


def leg(result: dict, name: str) -> dict:
    return next((x for x in result["legs"] if x["name"] == name), {})


def judge_linux_rebuild(result: dict, tag: str, existed_after: bool) -> tuple[str, str]:
    """PD04 面一：缺映像 ⇒ 自動重建並真跑，容器腿單位不在 uncovered。"""
    x = leg(result, "linux")
    if x.get("reason") in ("docker_absent", "non_linux_capable"):
        return "env", f"docker 不可用：{x}"
    if x.get("value") != "ok" or x.get("img") != tag:
        return "fail", f"Linux 腿沒有真的跑成綠：{x}"
    if not existed_after:
        return "fail", f"映像 {tag} 沒有被重建"
    bad = sorted(set(result["uncovered"]) & ct_units())
    if bad:
        return "fail", f"容器腿單位仍在 uncovered：{bad}"
    return "pass", f"linux=ok img={tag} uncovered={result['uncovered']}"


def judge_linux_build_failed(result: dict) -> tuple[str, str]:
    """PD04 面二：建置失敗 ⇒ skip build_failed，且單位列名進 uncovered。"""
    x = leg(result, "linux")
    if x.get("reason") == "docker_absent":
        return "env", f"docker 不可用：{x}"
    if x.get("reason") != "build_failed":
        return "fail", f"建置失敗沒有報 build_failed：{x}"
    if "root-infra-ci/root-infra-unittests" not in result["uncovered"]:
        return "fail", f"uncovered 沒列 Linux 單位：{result['uncovered']}"
    return "pass", f"linux skip build_failed uncovered={result['uncovered']}"


def judge_red_green(name: str, result: dict, log: str, want_red: bool, needle: str) -> tuple[str, str]:
    """PD05／06：指定腿的紅必須紅在指定測試；好版必須真的跑成綠。"""
    x = leg(result, name)
    if x.get("value") == "skip" and x.get("reason") != "no_affected":
        return "env" if x.get("reason") in ("docker_absent", "non_linux_capable", "build_failed", "sidecar_failed") else "fail", f"{name} 腿沒有執行：{x}"
    if not x:
        return "fail", f"{name} 腿沒有被觸發"
    if "WinError 10048" in log:
        return "fail", "輸出含 WinError 10048（容器腿不該出現）"
    if want_red:
        if x.get("value") != "red" or needle not in log:
            return "fail", f"{name} 應紅於 {needle}：value={x.get('value')} 輸出含之={needle in log}"
        return "pass", f"{name}=red 紅於 {needle}"
    return ("pass", f"{name}=ok") if x.get("value") == "ok" else ("fail", f"{name} 好版應綠：{x}")


def run_legs(box: Box, clone: Path, base: str, tip: str, label: str) -> tuple[dict, str]:
    log = box.root / f"{label}.docker.log"
    r = run([sys.executable, "-c", _RUNNER, str(REPO), str(clone), base, tip, str(log)], cwd=clone, timeout=LEGS_TIMEOUT)
    line = next((x for x in r.stdout.splitlines() if x.startswith(_RESULT)), "")
    if r.returncode != 0 or not line:
        raise AssertionError(f"容器腿總成子行程失敗 rc={r.returncode}\n{r.stderr[-1500:]}")
    return json.loads(line[len(_RESULT):]), log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""


def _settle(ctx: CaseContext, face: str, verdict: str, why: str, log: str, wall: float) -> None:
    ctx.evidence(f"{face}: {verdict} {why} wall={wall:.0f}s")
    if verdict == "env":
        raise EnvMissing(why)
    ctx.check(verdict == "pass", f"{face}: {why}\n{log[-2500:]}")


def _image_exists(tag: str) -> bool:
    return run(["docker", "image", "inspect", tag], timeout=120).returncode == 0


def _probe_commit(box: Box, clone: Path, label: str) -> str:
    path = clone / PROBE_TEST
    path.write_bytes(path.read_bytes() + f"\n# {label}\n".encode())
    return box.commit(clone, f"rv-{label}")


@case("RV-AP-PD04", "autopilot-pd", refs=("E2E-PD-4", "REQ-AP-CI-11"))
def pd04_auto_build_and_uncovered(ctx: CaseContext) -> None:
    """E2E-PD-4：移除 Linux 腿映像標籤 ⇒ 自動重建真跑；建置失敗 ⇒ `uncovered` 列名。"""
    docker_ready()
    box = Box()
    try:
        head = git(REPO, "rev-parse", "HEAD")
        clone = box.clone(head, "c")
        tag = linuxleg.image_tag(clone)
        if not tag:
            raise EnvMissing("clone 內沒有 Linux 腿 Dockerfile")
        tip = _probe_commit(box, clone, "pd04")
        if _image_exists(tag):
            run(["docker", "image", "rm", tag], timeout=300)
        ctx.check(not _image_exists(tag), f"移除後映像 {tag} 仍在（有容器佔用？）")
        t0 = time.monotonic()
        result, log = run_legs(box, clone, head, tip, "pd04_rebuild")
        _settle(ctx, "rebuild", *judge_linux_rebuild(result, tag, _image_exists(tag)), log, time.monotonic() - t0)

        broken = box.clone(head, "b")
        dockerfile = broken / linuxleg.DOCKERFILE
        dockerfile.write_bytes(dockerfile.read_bytes() + b"\nRUN false\n")
        base = box.commit(broken, "rv-pd04: broken Dockerfile")
        tip = _probe_commit(box, broken, "pd04-broken")
        t0 = time.monotonic()
        result, log = run_legs(box, broken, base, tip, "pd04_broken")
        _settle(ctx, "build_failed", *judge_linux_build_failed(result), log, time.monotonic() - t0)
    finally:
        box.close()


def _red_then_green(ctx: CaseContext, label: str, name: str, sha: str, paths: tuple[str, ...], needle: str) -> None:
    docker_ready()
    box = Box()
    try:
        head = git(REPO, "rev-parse", "HEAD")
        clone = box.clone(head, "c")
        reverse_hunks(clone, sha, paths)
        bad = box.commit(clone, f"rv-{label}: back to pre-fix")
        git(clone, "checkout", "-q", head, "--", ".")
        good = box.commit(clone, f"rv-{label}: fixed again")
        for face, base, tip, want_red in (("bad", head, bad, True), ("good", bad, good, False)):
            git(clone, "checkout", "-q", "--detach", tip)
            t0 = time.monotonic()
            result, log = run_legs(box, clone, base, tip, f"{label}_{face}")
            ctx.evidence(f"{face} fields={result['fields']}")
            _settle(ctx, face, *judge_red_green(name, result, log, want_red, needle), log, time.monotonic() - t0)
    finally:
        box.close()


@case("RV-AP-PD05", "autopilot-pd", refs=("E2E-PD-5", "REQ-AP-CI-12"))
def pd05_engine_bridge_leg(ctx: CaseContext) -> None:
    """E2E-PD-5：`_halt()` 修復前的 orchestrator ⇒ `ct:engine_bridge` 紅於 D_77 回歸測試；修後綠。"""
    cimap.validate(REPO)  # 對應表讀不到＝下面的腿不會跑，先讓它大聲
    if engine_bridge_leg.image_tag(REPO) == "":
        raise EnvMissing("engine-bridge 腿 Dockerfile／pyproject 缺檔")
    _red_then_green(ctx, "pd05", "engine_bridge", ORCH_FIX, (ORCH,), D77)


@case("RV-AP-PD06", "autopilot-pd", refs=("E2E-PD-6", "REQ-AP-CI-12"))
def pd06_backend_leg(ctx: CaseContext) -> None:
    """E2E-PD-6：迷你 Bridge 遲到寫入修復前（回歸測試保留）⇒ backend 腿紅於該測試、步驟同 CI
    （`gradlew clean build` 的 `:test`）；修後綠。"""
    _red_then_green(ctx, "pd06", "agentconsole_backend", MINI_FIX, (MINI,), LATE_WRITE)


FRESHNESS_SOURCES = ("tools/lib/autopilot/container_legs.py", "tools/lib/autopilot/linuxleg.py",
                     "tools/lib/autopilot/engine_bridge_leg.py", "tools/lib/autopilot/backend_leg.py",
                     "tools/lib/autopilot/cimap_table.py", "tools/act/Dockerfile.linuxleg")
