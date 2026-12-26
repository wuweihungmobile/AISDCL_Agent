# ruff: noqa: E501
"""quotawall 閘門面（RV-QW03／04／05／10／16／31／32／35）的共用載具（不是案例檔，沒有 @case）。

沙盒＝完整工具複本（`sessionctl_park.install_tools`）＋ repo 同形 hook 註冊（`_hook_launcher` 跑沙盒內真守衛）。
hook 前面墊一支沙盒內的 `.claude/rv_hook_env.py`：只改**環境與額度讀數**（讀 `traces/rv_hook_env.json`：寫一份
量測時戳＝當下的額度快取、把額度取數的 HTTPS 出口指到死埠），其後照原樣執行 `_hook_launcher`＋真守衛碼。
真 `claude -p` 的回合因此拿到固定讀數，且 hook 子行程打不到真端點（claude 本身的網路與憑證不受影響）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lib.proc_tree import popen_into

from ..sandbox import Sandbox, projects_dir, slug_of, venv_python
from ..transcript import Transcript
from . import CaseContext
from .sessionctl_park import install_tools

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GUARD = ".claude/hooks/sessionctl_guard.py"
BUDGET = ".claude/hooks/context_budget_guard.py"
PENDING = ".claude/hooks/check_pending_handoff.py"
WRAPPER_REL = ".claude/rv_hook_env.py"
CFG_REL = "traces/rv_hook_env.json"
DEAD_PROXY = "http://127.0.0.1:9"  # 額度取數的死出口：讀數只由快取檔決定，且永遠打不到真端點
LOW_MIN_CTX = {"AUTOSDD_KEEPWARM_MIN_CTX_TOKENS": "1000"}
DISPATCH_MATCHER = "Task|Agent|Workflow|WebFetch|WebSearch"
GUARD_MATCHER = "SendMessage|Task|Agent|Workflow|PowerShell|Bash"

WRAPPER_SRC = '''\
import json, os, runpy, sys
from datetime import datetime, timedelta
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg_path = os.path.join(root, "traces", "rv_hook_env.json")
if os.path.isfile(cfg_path):
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    os.environ.update(cfg.get("env") or {})
    axes = cfg.get("axes")
    if axes:
        now = datetime.now().astimezone()
        rows = [{"kind": k, "pct": p, "via": "rv",
                 "resets_at": datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds")}
                for k, p, at in axes]
        qdir = os.environ["AUTOSDD_QUOTA_CACHE_DIR"]
        os.makedirs(qdir, exist_ok=True)
        body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200,
                "measured_at": now.isoformat(timespec="seconds"), "axes": rows}
        with open(os.path.join(qdir, "autosdd_quota.json"), "w", encoding="utf-8") as f:
            json.dump(body, f)
launcher = os.path.join(root, ".claude", "hooks", "_hook_launcher.py")
sys.argv = [launcher, *sys.argv[1:]]
runpy.run_path(launcher, run_name="__main__")
'''


def gate_sandbox(ctx: CaseContext, hooks: tuple[tuple[str, str, str | None], ...]) -> Sandbox:
    """建沙盒：掛 `hooks`（事件、守衛相對路徑、matcher）＋整套工具複本，commit 成乾淨工作樹。"""
    sb = ctx.sandbox(probe_hooks=False)
    sb.write_file(WRAPPER_REL, WRAPPER_SRC)
    for event, rel, matcher in hooks:
        group: dict = {"hooks": [{"type": "command", "command": venv_python(), "args": [str(sb.root / WRAPPER_REL), rel], "timeout": 60}]}
        if matcher:
            group["matcher"] = matcher
        sb.settings.setdefault("hooks", {}).setdefault(event, []).append(group)
    sb.write_settings()
    excl = sb.root / ".git" / "info" / "exclude"
    excl.write_text(excl.read_text(encoding="utf-8") + "\ntmp/\n*.log\nqcache/\nclaude_home/\nt5stub/\n", encoding="utf-8")
    install_tools(sb)
    return sb


def axes_at(axes: dict[str, tuple[float, float]]) -> list:
    """`{種類: (百分比, 距 reset 分鐘)}` → `[[種類, 百分比, reset epoch]]`（reset 釘成固定時刻）。"""
    now = datetime.now().astimezone()
    return [[k, pct, (now + timedelta(minutes=m)).timestamp()] for k, (pct, m) in axes.items()]


def set_reading(sb: Sandbox, axes: dict[str, tuple[float, float]] | None, **env: str) -> None:
    """換讀數與 hook 環境：寫 wrapper 設定檔，並同時寫一份當下量測的快取（供非 hook 的 CLI 讀）。"""
    rows = axes_at(axes) if axes else []
    path = sb.root / CFG_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    hook_env = {"HTTPS_PROXY": DEAD_PROXY, "HTTP_PROXY": DEAD_PROXY, **LOW_MIN_CTX, **env}
    path.write_text(json.dumps({"axes": rows, "env": hook_env}), encoding="utf-8")
    write_cache(sb, rows)


def write_cache(sb: Sandbox, rows: list) -> None:
    qdir = sb.root / "qcache"
    qdir.mkdir(exist_ok=True)
    if not rows:
        return
    body = {"schema": "autosdd.quota/2", "source": "endpoint", "http_status": 200,
            "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "axes": [{"kind": k, "pct": p, "via": "rv", "resets_at": datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds")} for k, p, at in rows]}
    (qdir / "autosdd_quota.json").write_text(json.dumps(body), encoding="utf-8")


def gate_env(sb: Sandbox, **extra: str) -> dict:
    """直接餵 hook／跑沙盒 CLI 的環境：額度出口指死埠、交接包與痕跡全在沙盒。"""
    tmp = sb.root / "tmp"  # 派發帳、撞線閂鎖住系統暫存：不導開，別窗的派工會擋住沙盒守衛、沙盒的派工也寫進真帳
    tmp.mkdir(exist_ok=True)
    return sb.env({"CLAUDE_PROJECT_DIR": str(sb.root), "HTTPS_PROXY": DEAD_PROXY, "HTTP_PROXY": DEAD_PROXY,
                   "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp),
                   "PYTHONDONTWRITEBYTECODE": "1", **LOW_MIN_CTX, **extra})


def run_hook(sb: Sandbox, rel: str, payload: dict, **env: str) -> tuple[int, str, str]:
    """以真 hook 行程（wrapper → `_hook_launcher` → 沙盒守衛複本）餵一份 payload。"""
    p = subprocess.run([sys.executable, str(sb.root / WRAPPER_REL), rel], input=json.dumps(payload), cwd=str(sb.root),  # noqa: S603
                       env=gate_env(sb, **env), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=120, creationflags=NOWIN)
    return p.returncode, p.stdout, p.stderr


def cli(sb: Sandbox, *args: str, env: dict | None = None, timeout: int = 150) -> subprocess.CompletedProcess:
    """跑沙盒內的真 `tools/sessionctl.py`。"""
    return subprocess.run([sys.executable, str(sb.root / "tools" / "sessionctl.py"), *args], cwd=str(sb.root),  # noqa: S603
                          env=env or gate_env(sb), capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL, creationflags=NOWIN)


def block_doc(out: str) -> dict:
    """Stop hook 的 stdout → `{decision, reason, systemMessage}`；空／壞 JSON ⇒ 空 dict。"""
    for ln in reversed(out.splitlines()):
        try:
            doc = json.loads(ln)
        except ValueError:
            continue
        if isinstance(doc, dict):
            return doc
    return {}


def write_transcript(sb: Sandbox, *, ctx_tokens: int, age_s: float = 30, model: str = "claude-opus-4-8", tail: list | None = None) -> Path:
    """合成逐字稿（上下文＝`ctx_tokens`、模型可指定；視窗 1M 的模型名免得 context 守衛先擋）。"""
    proj = projects_dir() / slug_of(sb.root)
    proj.mkdir(parents=True, exist_ok=True)
    base = datetime.now(UTC) - timedelta(seconds=age_s + 6)
    rows = []
    for i in range(6):
        stamp = (base + timedelta(seconds=i)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        common = {"sessionId": sb.sid, "cwd": str(sb.root), "timestamp": stamp, "uuid": str(uuid.uuid4())}
        if i % 2 == 0:
            rows.append({**common, "type": "user", "message": {"role": "user", "content": f"rv gates L{i + 1}"}})
            continue
        usage = {"input_tokens": 1, "cache_read_input_tokens": ctx_tokens - 1, "cache_creation_input_tokens": 0, "output_tokens": 5}
        rows.append({**common, "type": "assistant", "message": {"id": f"msg_rvg_{i}", "role": "assistant", "model": model, "usage": usage,
                                                                "content": [{"type": "text", "text": f"ok L{i + 1}"}]}})
    path = proj / f"{sb.sid}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows + (tail or [])) + "\n", encoding="utf-8", newline="\n")
    return path


def tool_record(sb: Sandbox, name: str, tool_input: dict) -> dict:
    """一筆主控 assistant `tool_use` 記錄（當下時戳；供 Stop 的工作佐證）。"""
    use = {"type": "tool_use", "id": f"toolu_rv_{uuid.uuid4().hex[:8]}", "name": name, "input": tool_input}
    return {"sessionId": sb.sid, "cwd": str(sb.root), "type": "assistant", "uuid": str(uuid.uuid4()),
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "message": {"id": f"msg_rvt_{uuid.uuid4().hex[:6]}", "role": "assistant", "model": "claude-opus-4-8", "content": [use],
                        "usage": {"input_tokens": 1, "cache_read_input_tokens": 100_000, "cache_creation_input_tokens": 0, "output_tokens": 5}}}


def add_agent(tr: Path, sid: str, idx: int) -> Path:
    """roster 加掛一支在飛子代理（合成逐字稿＋meta、無 finished）。"""
    sub = tr.parent / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    use = {"input_tokens": 1, "cache_read_input_tokens": 40_000, "cache_creation_input_tokens": 0, "output_tokens": 5}
    rec = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(), "message": {"id": f"rvg-agent-{idx}", "stop_reason": "tool_use", "usage": use}}
    log = sub / f"agent-rvgates{idx}.jsonl"
    log.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    (sub / f"agent-rvgates{idx}.meta.json").write_text(json.dumps({"agentType": "general-purpose", "description": f"rv gates agent {idx}"}), encoding="utf-8")
    return log


def agent_results(tr: Transcript) -> list[tuple[bool, str]]:
    """主鏈裡 Agent／Task `tool_use` 的結果列 `(is_error, 文字)`，依出現序。"""
    ids: set[str] = set()
    out: list[tuple[bool, str]] = []
    for r in tr.recs:
        msg = r.data.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        for c in content if isinstance(content, list) else ():
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use" and c.get("name") in ("Agent", "Task"):
                ids.add(c.get("id"))
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in ids:
                body = c.get("content")
                if isinstance(body, list):
                    body = " ".join(str(x.get("text", "")) for x in body if isinstance(x, dict))
                out.append((bool(c.get("is_error")), str(body)))
    return out


def stop_payload(sb: Sandbox, tr: Path, *, claim: str = "OK。", tasks: list | None = None, active: bool = False) -> dict:
    return {"hook_event_name": "Stop", "session_id": sb.sid, "transcript_path": str(tr), "cwd": str(sb.root),
            "last_assistant_message": claim, "background_tasks": tasks or [], "stop_hook_active": active}


def kill_after(sb: Sandbox, args: list[str], **kw) -> subprocess.Popen:
    return popen_into(sb.procs, args, **kw)
