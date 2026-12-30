#!/usr/bin/env python3
"""中繼容器入口（只用標準庫；TCS §15；H25）：持金鑰、只放行三個端點、把請求轉給供應商。

工作者容器沒有網路，只能經 volume 裡的 unix socket 到這裡；金鑰只在本行程，目的位址只取
`job.json` 的 `upstream`（來自 `providers.toml`）。心跳停 `stale_sec` 就自己結束。
"""
import http.client
import json
import os
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

IN = "/in"
SOCK = "/work/relay/sock"
KEY_ENV = "AUTOSDD_EA_KEY"
FAKE_PORT = 8089
UPSTREAM_TIMEOUT = 600
ALLOW = frozenset({("POST", "/v1/messages"), ("POST", "/v1/messages/count_tokens"),
                   ("GET", "/v1/models")})
REQUEST_HEADERS = ("content-type", "accept", "anthropic-version", "anthropic-beta", "user-agent")
RESPONSE_HEADERS = ("content-type", "content-length", "retry-after", "request-id")


class Relay(BaseHTTPRequestHandler):
    """server 上要有 `upstream`、`key`、`fake`、`note(line)`。"""

    def log_message(self, *args):
        pass

    def __getattr__(self, name):
        if name.startswith("do_"):          # 所有方法走同一道放行表（含 CONNECT、PUT…）
            return self._serve
        raise AttributeError(name)

    def _serve(self):
        began = time.monotonic()
        # 用原始請求行：`self.path` 會把開頭的 `//` 併成 `/`。
        target = self.requestline.split()[1]
        path, mark, query = target.partition("?")
        sent = 0
        if self.command == "HEAD" and path == "/":
            status = self._reply(200)
        elif (self.command, path) not in ALLOW or not (target.isascii() and target.isprintable()):
            status = self._reply(403)
        else:
            status, sent = self._forward(path + mark + query)
        self.server.note(f"{self.command} {path[:200]!r} {status} {sent}"
                         f" {time.monotonic() - began:.1f}s")

    def _reply(self, status, body=b""):
        self.send_response_only(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return status

    def _connect(self, up):
        if up.scheme == "https":
            return http.client.HTTPSConnection(up.hostname, up.port, timeout=UPSTREAM_TIMEOUT,
                                               context=ssl.create_default_context())
        if up.scheme == "http" and self.server.fake and up.hostname == "127.0.0.1":
            return http.client.HTTPConnection(up.hostname, up.port, timeout=UPSTREAM_TIMEOUT)
        raise OSError("bad upstream")

    def _forward(self, rest):
        if self.headers.get("transfer-encoding"):
            return self._reply(411), 0
        length = self.headers.get("content-length")
        body = self.rfile.read(int(length)) if length else None
        headers = {n: self.headers[n] for n in REQUEST_HEADERS if self.headers.get(n)}
        headers["Authorization"] = f"Bearer {self.server.key}"
        up = urlsplit(self.server.upstream)
        try:
            conn = self._connect(up)
            conn.request(self.command, up.path.rstrip("/") + rest, body=body, headers=headers)
            got = conn.getresponse()            # 不跟轉址：3xx 原樣帶回
        except (OSError, ValueError, http.client.HTTPException):
            error = b'{"type":"error","error":{"type":"api_error","message":"relay upstream"}}'
            self._reply(502, error)
            return 502, len(error)
        self.send_response_only(got.status)
        for name in RESPONSE_HEADERS:
            if got.getheader(name):
                self.send_header(name, got.getheader(name))
        self.end_headers()
        sent = 0
        try:
            while chunk := got.read1(65536):    # 收到多少送多少（SSE 不整包緩衝）
                self.wfile.write(chunk)
                self.wfile.flush()
                sent += len(chunk)
        except (OSError, http.client.HTTPException):
            pass                                # 任一端中斷：關連線，讓對方看到截斷
        finally:
            conn.close()
        return got.status, sent


def unix_server(path):
    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass
    return Server(path, Relay)


def configure(server, upstream, key, fake, out=None):
    server.upstream, server.key, server.fake = upstream, key, fake
    server.note = lambda line: print(line, file=out or sys.stdout, flush=True)
    return server


def beat():
    try:
        with open(IN + "/hb", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def watch(stale_sec, read=beat, clock=time.monotonic, sleep=time.sleep):
    """心跳超過 `stale_sec` 沒變（或一直讀不到）才回。"""
    last, seen = read(), clock()
    while clock() - seen <= stale_sec:
        sleep(1)
        now = read()
        if now is not None and now != last:
            last, seen = now, clock()


def start_fake():
    argv = [sys.executable, IN + "/fakebackend.py", IN + "/scenario.json"]
    subprocess.Popen(argv, start_new_session=True)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", FAKE_PORT), 0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    sys.exit(96)


def main():
    with open(IN + "/job.json", encoding="utf-8") as f:
        job = json.load(f)
    key = os.environ.pop(KEY_ENV)           # 假上游子行程拿不到
    if job["fake"]:
        start_fake()
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    if os.path.lexists(SOCK):
        os.unlink(SOCK)
    server = configure(unix_server(SOCK), job["upstream"], key, job["fake"])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    watch(job["stale_sec"])
    return 75


if __name__ == "__main__":
    sys.exit(main())
