#!/usr/bin/env python3
"""容器內的假 Messages API（只用標準庫；供 RV 與單元測試，0 花費）。

用法：fakebackend.py <劇本.json>。

劇本：`{"turns":[{"tool":"Bash","input":{…}},{"text":"…"}],"usage":{…},"error":"2056"|null,
"sleep":秒,"dump_request":bool}`。第 n 個帶工具清單的請求回 `turns[n]`；用完後有 `error` 就回
429，否則回一句 `done`。
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8089
USAGE = {"input_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
         "output_tokens": 20}
DUMP = "/work/out/report.md"


class Script:
    def __init__(self, data):
        self.turns = list(data.get("turns") or [])
        self.usage = {**USAGE, **(data.get("usage") or {})}
        self.error, self.sleep = data.get("error"), float(data.get("sleep") or 0)
        self.dump = bool(data.get("dump_request"))
        self.served, self.lock = 0, threading.Lock()

    def next_turn(self):
        """回 `(序號, 回合)`；回合 None＝該回錯誤。"""
        with self.lock:
            index, self.served = self.served, self.served + 1
        if index < len(self.turns):
            return index, self.turns[index]
        return index, None if self.error else {"text": "done"}


def events(model, index, turn, usage):
    """一個回合的 SSE 事件串列 `[(型別, 內容)]`。"""
    start = {**usage, "output_tokens": 1}
    out = [("message_start", {"message": {
        "id": f"msg_{index}", "type": "message", "role": "assistant", "model": model,
        "content": [], "stop_reason": None, "usage": start}})]
    if "tool" in turn:
        out += [("content_block_start", {"index": 0, "content_block": {
            "type": "tool_use", "id": f"toolu_{index}", "name": turn["tool"], "input": {}}}),
            ("content_block_delta", {"index": 0, "delta": {
                "type": "input_json_delta", "partial_json": json.dumps(turn.get("input", {}))}})]
    else:
        out += [("content_block_start", {"index": 0, "content_block": {
            "type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {
                "type": "text_delta", "text": turn.get("text", "")}})]
    stop = "tool_use" if "tool" in turn else "end_turn"
    out += [("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None},
                               "usage": {"output_tokens": usage["output_tokens"]}}),
            ("message_stop", {})]
    return out


class Handler(BaseHTTPRequestHandler):
    script = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if "count_tokens" in self.path:
            return self._json(200, {"input_tokens": 10})
        model = body.get("model")
        if not body.get("tools"):
            return self._stream(events(model, 999, {"text": "done"}, self.script.usage))
        time.sleep(self.script.sleep)
        index, turn = self.script.next_turn()
        if self.script.dump and index == 0:
            with open(DUMP, "a", encoding="utf-8") as report:
                report.write("\nREQUEST_SYSTEM " + json.dumps(body.get("system"),
                                                              ensure_ascii=False))
                report.write("\nREQUEST_MESSAGES " + json.dumps(body.get("messages"),
                                                                ensure_ascii=False))
                report.write("\nREQUEST_TOOLS " + ",".join(t.get("name", "")
                                                           for t in body["tools"]) + "\n")
        if turn is None:
            return self._json(429, {"type": "error", "error": {
                "type": "rate_limit_error",
                "message": f"usage limit exceeded ({self.script.error})"}})
        return self._stream(events(model, index, turn, self.script.usage))

    def _stream(self, stream):
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for kind, data in stream:
            payload = json.dumps(dict(data, type=kind))
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main(argv):
    with open(argv[0], encoding="utf-8") as handle:
        Handler.script = Script(json.load(handle))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
