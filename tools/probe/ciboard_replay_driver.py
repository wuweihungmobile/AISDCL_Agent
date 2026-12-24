"""RV-AP-CI30／31／34 的子行程驅動：把 `subprocess.run` 上的 `gh` 換成唯讀假後端，再跑產品入口。

用法：`python tools/probe/ciboard_replay_driver.py <tools 目錄> <spec.json>`。
spec：`mode`（items｜cli）、`snapshot`
（gzip JSON，選填）、`board_age_h`（選填：假看板的清單年齡）、`count_skew`（選填：逐結論計數故意
多算幾筆）、`argv`（cli 模式交給 `ci_wait.main`）。任何寫入呼叫一律 raise。
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl

_WRITE_VERBS = {"create", "edit", "close", "reopen", "comment", "delete", "rerun", "cancel",
                "pin", "run"}


def load_rows(path: str) -> list[dict]:
    """快照欄位縮寫 → GitHub REST 的 run 列。"""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        body = json.load(fh)
    rows = []
    for values in body["rows"]:
        r = dict(zip(body["cols"], values, strict=True))
        rows.append({"id": r["id"], "run_attempt": r["att"], "name": r["n"], "path": r["wf"],
                     "event": r["ev"], "head_branch": r["br"], "head_sha": r["sha"],
                     "status": r["st"], "conclusion": r["con"], "created_at": r["at"],
                     "updated_at": r["up"], "html_url": ""})
    return rows


class FakeGh:
    def __init__(self, spec: dict, board_text: str | None) -> None:
        self.rows = load_rows(spec["snapshot"]) if spec.get("snapshot") else []
        self.rows.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        self.skew = int(spec.get("count_skew", 0))
        self.board = board_text

    def answer(self, argv: list[str]) -> tuple[int, str, str]:
        if argv[1] != "api":
            if argv[2] == "list":
                return 0, "[]", ""
            raise AssertionError("唯讀案例不得呼叫：" + " ".join(argv[:4]))
        if "-X" in argv or "--method" in argv or _WRITE_VERBS & set(argv[1:3]):
            raise AssertionError("唯讀案例不得寫入：" + " ".join(argv[:4]))
        path, _, query = argv[2].partition("?")
        body = self._get(path, dict(parse_qsl(query)))
        if body is None:
            return 1, "", "gh: Not Found (HTTP 404)"
        return 0, json.dumps(body), ""

    def _get(self, path: str, query: dict) -> object:
        if path == "rate_limit":
            return {"resources": {"core": {"remaining": 5000}}}
        if path.endswith("/actions/runs"):
            rows = self.rows
            if "status" in query:
                rows = [r for r in rows if r["conclusion"] == query["status"]]
            size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            skew = self.skew if query.get("status") == "failure" else 0
            return {"total_count": len(rows) + skew,
                    "workflow_runs": rows[(page - 1) * size:][:size]}
        if "/git/" in path and self.board is not None:
            kind = path.split("/git/")[1].split("/")[0]
            return {"ref": {"object": {"sha": "c1"}}, "commits": {"tree": {"sha": "t1"}},
                    "trees": {"tree": [{"path": "board.json", "sha": "b1"}]},
                    "blobs": {"content": base64.b64encode(self.board.encode()).decode()}}[kind]
        return None


def main(tools: str, spec_path: str) -> int:
    sys.path[:0] = [tools, tools + "/lib"]
    with open(spec_path, encoding="utf-8") as fh:
        spec = json.load(fh)
    from lib.ciwait import board, ghio, tick  # noqa: PLC0415
    from lib.ciwait.model import Board, Trust  # noqa: PLC0415

    text = None
    if "board_age_h" in spec:
        made = datetime.now(UTC) - timedelta(hours=spec["board_age_h"])
        text = board.to_json(Board(generated_at=made, trust=Trust(ok=True), items=[]))
    fake, real = FakeGh(spec, text), subprocess.run

    def run(argv, *a, **kw):
        if not (isinstance(argv, list) and argv and argv[0] == "gh"):
            return real(argv, *a, **kw)
        rc, out, err = fake.answer(argv)
        return subprocess.CompletedProcess(argv, rc, out, err)

    subprocess.run = run
    if spec["mode"] == "items":
        meter = tick.Meter(ghio.default_runner)
        state, _runs = tick.compute(None, meter, datetime.now(UTC), 0, lambda _s: None)
        print("RESULT=" + json.dumps({
            "trust": state.trust.ok, "reason": state.trust.reason,
            "ids": [i.run.id for i in state.items],
            "states": sorted({i.state.value for i in state.items}),
            "summary": board.summary_line(state, datetime.now(UTC))}, ensure_ascii=False))
        return 0
    import ci_wait  # noqa: PLC0415

    out = io.StringIO()
    with redirect_stdout(out):
        rc = ci_wait.main(spec["argv"])
    print("RESULT=" + json.dumps({"rc": rc, "out": out.getvalue()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
