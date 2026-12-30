"""佇列：逐窗用滿；做到攢滿一批／佇列空／需要人判斷就結束來叫醒主控（TCS §8；H13）。

`ops`＝runner 模組（只用 `main_agent_refusal`、`run_task`、`resume`、`sweep`）。睡眠期間只讀額度，
不打對話端點。
"""
from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

from . import budget, checks, providers
from .records import Config, Decision, Deps, Record, Refused, all_records, load, write_json

#: 主控不在時 runner 拒絕的代號。
_NO_MAIN = ("unattended", "no_session", "no_main_window", "main_gone")
_INTERRUPTED = ("budget", "quota", "rate", "timeout", "stalled")
MAX_RESUMES = 2


def items(deps: Deps) -> list[dict]:
    try:
        data = json.loads((deps.home / "queue.json").read_text(encoding="utf-8"))
        return [i for i in data if isinstance(i, dict) and "qid" in i]
    except (OSError, ValueError, TypeError):
        return []


def _put(deps: Deps, item: dict) -> None:
    """新增或以 qid 取代一件（讀改寫全程上鎖，`queue add` 可與 `queue run` 並行）。"""
    with budget.admit_lock(deps, "queue.data.lock"):
        rows = items(deps)
        for index, row in enumerate(rows):
            if row["qid"] == item["qid"]:
                rows[index] = item
                break
        else:
            rows.append(item)
        write_json(deps.home / "queue.json", rows)


def add(deps: Deps, task_path: str | Path, priority: int | None = None) -> str:
    task = checks.parse_task(task_path)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(deps.now()))
    qid = f"q-{stamp}-{secrets.token_hex(2)}"
    _put(deps, {"qid": qid, "brief": task.path, "size": task.size, "state": "queued",
                "priority": task.priority if priority is None else priority, "run_id": "",
                "bounces": 0, "resumes": 0, "added_at": deps.now()})
    return qid


def listing(deps: Deps) -> list[str]:
    return [f"{i['qid']} {i['state']} priority={i['priority']} size={i['size']} "
            f"run={i['run_id'] or '-'} {i.get('reason', '')} {i['brief']}" for i in items(deps)]


class _Session:
    def __init__(self, deps: Deps, cfg: Config, ops, batch: int):
        self.deps, self.cfg, self.ops = deps, cfg, ops
        self.st = providers.settings(deps)
        self.batch = batch or self.st.review_batch
        self.new_passed = 0
        self.stuck = ""                     # 本次呼叫出現 needs_human 的原因
        self.ended = ""                     # 本次呼叫被打斷：main_gone／stopped
        self.quota = None
        first = next((c for c in self.st.route if not c.startswith("claude:")), "")
        name, _, want = first.partition(":")
        self.prov = cfg.providers.get(name)
        self.want = want

    # ── 外界 ────────────────────────────────────────────────
    def refusal(self) -> str | None:
        return self.ops.main_agent_refusal(self.deps, fake=bool(self.prov and self.prov.fake))

    def interrupted(self) -> str:
        if (self.deps.home / "halt").exists():
            return "stopped"
        return "main_gone" if self.refusal() else ""

    def nap(self, seconds: float) -> None:
        end = self.deps.now() + seconds
        while (left := end - self.deps.now()) > 0 and not self.interrupted():
            self.deps.sleep(min(5.0, left))

    # ── 狀態 ────────────────────────────────────────────────
    def human(self, item: dict, reason: str) -> None:
        item.update(state="needs_human", reason=reason)
        self.stuck = reason

    def settle(self, item: dict, rec: Record) -> None:
        """一段跑完（或撿回上次留下的）之後的去向；覆驗失敗立即退改恰一次。"""
        item["run_id"] = rec.id
        item["reason"] = f"{rec.verdict}:{rec.reason}".rstrip(":")
        if rec.verdict == "pass" and rec.accept == "pass":
            item["state"] = "passed" if rec.review_required else "done"
            self.new_passed += rec.review_required
        elif rec.verdict == "fail" and not item["bounces"]:
            item["bounces"] = 1
            _put(self.deps, item)
            note = "覆驗沒過：" + "、".join(rec.accept_reasons)
            self.drive(item, lambda: self.ops.resume(self.deps, self.cfg, rec.id, note=note))
        elif rec.verdict in _INTERRUPTED and rec.reason != "item_cap":
            item["resumes"] += 1
            item["state"] = "paused"
            if item["resumes"] > MAX_RESUMES:
                self.human(item, f"resumes:{rec.verdict}")
            elif rec.verdict in ("quota", "rate"):
                self.nap(60)
        elif rec.verdict in ("main_gone", "stopped"):
            item["state"] = "paused"
            self.ended = rec.verdict
        else:
            self.human(item, item["reason"])

    def drive(self, item: dict, start) -> None:
        """跑一段；起不來的原因分成「主控不在」與「要人看」。"""
        back = "paused" if item["run_id"] else "queued"
        item.update(state="running", started_at=self.deps.now())
        _put(self.deps, item)
        try:
            rec = start()
        except Refused as exc:
            if exc.reason in _NO_MAIN:
                item["state"], self.ended = back, "main_gone"
            else:
                self.human(item, exc.reason)
        else:
            self.settle(item, rec)
        _put(self.deps, item)

    def _record_of(self, item: dict) -> Record | None:
        if item["run_id"]:
            return load(self.deps, item["run_id"])
        since = item.get("started_at", item["added_at"]) - 1
        mine = [r for r in all_records(self.deps)
                if r.brief_path == item["brief"] and r.created_at >= since]
        return mine[-1] if mine else None

    def reconcile(self) -> None:
        for item in items(self.deps):
            if item["state"] == "passed":
                rec = load(self.deps, item["run_id"])
                word = rec.review.get("verdict") if rec else None
                if word:
                    item["state"] = "done" if word == "pass" else "failed"
                    _put(self.deps, item)
            elif item["state"] == "running":            # 上一次 `queue run` 沒走完
                rec = self._record_of(item)
                if rec and rec.state == "running":
                    if self.deps.alive(rec.exec_pid, rec.exec_token):
                        continue
                    self.ops.sweep(self.deps)
                    rec = load(self.deps, rec.id)
                if rec is None:
                    item["state"] = "queued"
                elif rec.state == "done":
                    self.settle(item, rec)
                else:
                    item.update(state="paused", run_id=rec.id)
                _put(self.deps, item)

    # ── 挑件 ────────────────────────────────────────────────
    def waiting(self) -> list[dict]:
        rows = items(self.deps)
        paused = sorted((i for i in rows if i["state"] == "paused"), key=lambda i: i["added_at"])
        queued = sorted((i for i in rows if i["state"] == "queued"),
                        key=lambda i: (-i["priority"], i["added_at"]))
        return paused + queued

    def fits(self, item: dict) -> Decision:
        task = checks.parse_task(item["brief"])
        rec = load(self.deps, item["run_id"]) if item["run_id"] else None
        override = f"{rec.provider}:{rec.model}" if rec else ""
        return budget.decide(self.deps, self.cfg, self.st, task.size, task.task_type,
                             override=override)

    def never_fits(self, item: dict) -> bool:
        if self.prov is None:
            return False
        model = self.want if self.want not in ("", "auto") else self.prov.auto[0]
        if model not in self.prov.models:
            return False
        est, window = budget.estimate(self.cfg, self.prov.name, model, item["size"],
                                      all_records(self.deps))
        return est * 100 / window > 100 - self.st.reserve_pct

    def pick(self, waiting: list[dict]) -> tuple[dict, Decision] | None:
        """第一件放得下的；都放不下時，非額度原因的那件交給人，其餘睡到重置。"""
        blocked: list[tuple[dict, str]] = []
        for item in waiting:
            try:
                got = self.fits(item)
            except Refused as exc:
                self.human(item, exc.reason)
                _put(self.deps, item)
                return None
            self.quota = got.quota or self.quota
            if got.verdict == "ok":
                return item, got
            blocked.append((item, got.reason))
        for item, reason in blocked:
            forever = reason in ("reserve", "no_fit") and self.never_fits(item)
            if forever or reason not in budget.WAITABLE:
                self.human(item, reason)
                _put(self.deps, item)
                return None
        reason = blocked[0][1]
        wake = 60.0
        if self.quota:
            budget.note_window(self.deps, self.quota, len(waiting), reason)
            if reason in ("reserve", "no_fit") and self.quota.reset_5h > self.deps.now():
                wake = self.quota.reset_5h + 30 - self.deps.now()
        self.deps.emit(f"等待 {reason}：{wake:.0f} 秒後再看")
        self.nap(wake)
        return None

    def loop(self) -> tuple[str, str]:
        """回 (判決字, 原因)。"""
        if why := self.refusal():
            return "refused", why
        while True:
            if word := self.ended or self.interrupted():
                return word, word
            self.reconcile()
            if self.ended:
                return self.ended, self.ended
            if self.stuck:
                return "needs_human", self.stuck
            if self.new_passed >= self.batch:
                return "batch_ready", "batch"
            waiting = self.waiting()
            if not waiting:
                return "queue_empty", "empty"
            chosen = self.pick(waiting)
            if chosen is None:
                continue
            item, decision = chosen
            if item["run_id"]:
                self.drive(item, lambda: self.ops.resume(self.deps, self.cfg, item["run_id"],
                                                         note=""))
            else:
                self.drive(item, lambda: self._start(item, decision))

    def _start(self, item: dict, decision: Decision) -> Record:
        head = self.deps.run(["git", "-C", str(self.deps.repo), "rev-parse", "HEAD"],
                             capture_output=True, timeout=30)
        if head.returncode != 0:
            raise Refused("git_failed", "rev-parse")
        return self.ops.run_task(self.deps, self.cfg, decision, checks.parse_task(item["brief"]),
                                 base=head.stdout.decode("ascii").strip())


def run(deps: Deps, cfg: Config, ops, batch: int = 0) -> tuple[str, dict]:
    """同一時間只准一個 `queue run`。回 (判決字, {done, pending_review, left, reason})。"""
    session = _Session(deps, cfg, ops, batch)
    try:
        with budget.admit_lock(deps, "queue.lock", wait=0):
            (deps.home / "halt").unlink(missing_ok=True)
            word, reason = session.loop()
    except Refused as exc:
        word, reason = "refused", "queue_running" if exc.reason == "busy" else exc.reason
    rows = items(deps)
    left = sum(i["state"] in ("queued", "paused") for i in rows)
    if word != "queue_empty" and left and session.quota:
        budget.note_window(deps, session.quota, left, word)
    return word, {"done": sum(i["state"] == "done" for i in rows),
                  "pending_review": sum(i["state"] == "passed" for i in rows),
                  "left": left, "reason": reason}
