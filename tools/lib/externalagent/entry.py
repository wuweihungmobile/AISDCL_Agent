#!/usr/bin/env python3
"""容器內入口（只用標準庫）：work｜verify <i>｜export。

work 容器沒有網路（H25）：`127.0.0.1:RELAY_PORT` 的位元組原樣轉到中繼容器的 unix socket。
"""
import base64
import json
import os
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time

IN, WORK = "/in", "/work"
REPO, OUT = WORK + "/repo", WORK + "/out"
REPORT_MAX = 200_000
RELAY_PORT = 8787
SOCK = WORK + "/relay/sock"
RC_RELAY = 73                   # 中繼不在了
RELAY_WAIT_SEC, PROBE_SEC = 20, 2


def job():
    with open(IN + "/job.json", encoding="utf-8") as f:
        return json.load(f)


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, check=True).stdout


def clone(dst):
    if not os.path.isdir(dst + "/.git"):
        subprocess.run(["git", "clone", "-q", "file:///in/src", dst], check=True)


def heartbeat(last):
    try:
        with open(IN + "/hb", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return last


def supervise(argv, cwd, stale_sec, max_sec, probe=None):
    """起子行程；心跳停 stale_sec（75）、超過 max_sec（124）或 `probe()` 假（73）就整組殺掉。

    本行程結束＝容器結束。
    """
    proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True)
    start = seen = probed = time.monotonic()
    last = heartbeat(None)
    while proc.poll() is None:
        time.sleep(1)
        now, beat = time.monotonic(), heartbeat(last)
        if beat != last:
            last, seen = beat, now
        code = 75 if now - seen > stale_sec else 124 if now - start > max_sec else 0
        if not code and probe and now - probed >= PROBE_SEC:
            probed = now
            code = 0 if probe() else RC_RELAY
        if code:
            os.killpg(proc.pid, signal.SIGKILL)  # xplat-ok: 本檔只在 Linux 容器內執行
            proc.wait()
            return code
    if proc.returncode and probe and not probe():
        return RC_RELAY
    return proc.returncode


def dial_relay():
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(SOCK)
    return sock


def relay_up(dial):
    try:
        dial().close()
        return True
    except OSError:
        return False


def pipe(src, dst):
    try:
        while data := src.recv(65536):
            dst.sendall(data)
        dst.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class _Pipe(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            up = self.server.dial()
        except OSError:
            return
        with up:
            back = threading.Thread(target=pipe, args=(up, self.request), daemon=True)
            back.start()
            pipe(self.request, up)
            back.join()


class _Forwarder(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def forwarder(port, dial):
    server = _Forwarder(("127.0.0.1", port), _Pipe)
    server.dial = dial
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def drop_report():
    """每一段開跑前清掉上一段的報告：沒重寫就是沒報告。"""
    path = OUT + "/report.md"
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def work(j):
    for d in (OUT, WORK + "/home", WORK + "/cfg"):
        os.makedirs(d, exist_ok=True)
    drop_report()
    clone(REPO)
    end = time.monotonic() + RELAY_WAIT_SEC
    while not relay_up(dial_relay):
        if time.monotonic() > end:
            return RC_RELAY
        time.sleep(0.2)
    forwarder(RELAY_PORT, dial_relay)
    return supervise(j["claude_argv"], REPO, j["stale_sec"], j["max_sec"],
                     probe=lambda: relay_up(dial_relay))


def verify(j, index):
    dst = "/tmp/verify"
    clone(dst)
    if os.path.getsize(IN + "/changes.patch"):
        argv = ["git", "-C", dst, "apply", "--binary", "--index", IN + "/changes.patch"]
        done = subprocess.run(argv)
        if done.returncode:
            return 97
    if os.path.isdir(IN + "/hidden"):
        subprocess.run(["cp", "-R", IN + "/hidden/.", dst], check=True)
    return supervise(["bash", "-c", j["checks"][index]], dst, j["stale_sec"], j["check_sec"])


def export(j):
    report = None
    try:
        fd = os.open(OUT + "/report.md", os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            report = base64.b64encode(f.read(REPORT_MAX)).decode()
    except OSError:
        pass
    git(REPO, "add", "-A")
    patch = git(REPO, "diff", "--cached", "--binary", "--full-index", "--no-ext-diff",
                "--no-textconv", "--no-renames", j["base"])
    json.dump({"patch": base64.b64encode(patch).decode(), "report": report}, sys.stdout)
    return 0


def main(argv):
    j = job()
    if argv[0] == "work":
        return work(j)
    if argv[0] == "verify":
        return verify(j, int(argv[1]))
    return export(j)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
