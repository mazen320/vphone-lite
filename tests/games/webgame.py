"""Serve a single trusted Unity Web build to a local test phone."""
import argparse
import json
import math
import shutil
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TYPES = {"loader.js": "text/javascript", "framework.js": "text/javascript",
         "wasm": "application/wasm", "data": "application/octet-stream"}
EVENTS = {"webgl2", "no-webgl2", "lost", "error", "start", "progress", "ready",
          "pointer", "window", "hidden", "visible", "runtime"}


def assets(folder):
    """Select exactly four assets. Never serve a directory tree or follow links."""
    folder = folder.resolve(strict=True)
    loaders = list(folder.glob("*.loader.js"))
    if len(loaders) != 1:
        raise ValueError("Choose one Build directory with a single .loader.js file")
    prefix = loaders[0].name.removesuffix(".loader.js")
    files = {}
    for key, mime in TYPES.items():
        candidates = [folder / f"{prefix}.{key}{s}" for s in ("", ".unityweb", ".gz", ".br")]
        matched = [p for p in candidates if p.is_file()]
        if len(matched) != 1 or matched[0].resolve().parent != folder or matched[0].is_symlink():
            raise ValueError(f"Expected one local {key} file")
        path = matched[0]
        encoding = {".br": "br", ".gz": "gzip"}.get(path.suffix)
        if path.suffix == ".unityweb":
            with path.open("rb") as f:
                if f.read(2) != b"\x1f\x8b":
                    raise ValueError("Only gzip .unityweb files are supported")
            encoding = "gzip"
        files["/" + key] = (path, mime, encoding)
    return files


def event(raw):
    data = json.loads(raw)
    if (not isinstance(data, list) or not 1 <= len(data) <= 16
            or not isinstance(data[0], str) or data[0] not in EVENTS
            or not all(type(x) in (float, int) and 0 <= x <= 1e9 and math.isfinite(x)
                       for x in data[1:])):
        raise ValueError("Invalid test event")
    return data


def open_game(vm, port):
    """Open only the loopback page on one already unlocked Lite test phone."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phone"))
    import boot_state
    import measure

    state = measure.session(vm)
    with boot_state.process(int(state["Pid"])) as read:
        path, _, _ = read()
        boot_state.verify_image(path, "lite")
        client = measure.module("vphoned", path.parents[1] / "vphoned.py", measure.PINS["app/vphoned.py"])
        if state != measure.session(vm) or path != read()[0]:
            raise RuntimeError("Test phone changed")
        client.rpc("apps.open_url", {"url": f"http://10.0.2.2:{port}/"})


class Game(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self):
        return self.headers.get("Host") in self.server.hosts

    def reply(self, status, length=0, mime="text/plain", encoding=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self' blob: data: 'unsafe-inline' 'unsafe-eval'; "
                         "connect-src 'self' blob:; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()

    def do_GET(self):
        if not self.allowed() or self.path not in self.server.files:
            return self.reply(404)
        path, mime, encoding = self.server.files[self.path]
        with path.open("rb") as f:
            self.reply(200, path.stat().st_size, mime, encoding)
            shutil.copyfileobj(f, self.wfile, length=128 * 1024)

    def reject_post(self, status):
        # A Windows TCP close can lose the response if the client is still
        # sending the body. Reply first, then discard at most one small chunk.
        self.close_connection = True
        self.reply(status)
        try:
            self.connection.settimeout(0.25)
            self.rfile.read1(4096)
        except OSError:
            pass  # Timed out or the client already closed.

    def do_POST(self):
        if (not self.allowed() or self.path != "/event"
                or self.headers.get("Origin") != "http://" + self.headers["Host"]):
            return self.reject_post(403)
        try:
            length = int(self.headers.get("Content-Length", -1))
            if not 0 < length <= 512:
                return self.reject_post(400)
            data = event(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.reply(400)
        print(json.dumps([round(time.monotonic() - self.server.start, 3), *data]), flush=True)
        self.reply(204)


class LoopbackServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(folder, port):
    files = assets(folder)
    files["/"] = (Path(__file__).with_name("webgame.html"), "text/html; charset=utf-8", None)
    server = LoopbackServer(("127.0.0.1", port), Game)
    server.hosts = {f"{ip}:{server.server_port}" for ip in ("127.0.0.1", "10.0.2.2")}
    server.files = files
    server.start = time.monotonic()
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="Unity Build directory")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--vm", type=Path, help="Open the test page on this running, unlocked Lite phone")
    args = parser.parse_args()
    with serve(args.build, args.port) as http:
        print(f"Open http://10.0.2.2:{http.server_port}/ in the phone. Ctrl+C stops sharing.", flush=True)
        try:
            if args.vm:
                open_game(args.vm, http.server_port)
            http.serve_forever()
        except KeyboardInterrupt:
            pass
