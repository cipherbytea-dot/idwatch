"""Local ingest: ThreadingHTTPServer bound to 127.0.0.1, POST /ingest."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_REQUEST_BYTES = 16 * 1024 * 1024


class _IngestServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, handler, callback):
        super().__init__(address, handler)
        self.callback = callback


class _Handler(BaseHTTPRequestHandler):
    server_version = "idwatch-ingest/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Quiet: dropped/out-of-scope traffic must not spam.
        pass

    def _send(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/ingest":
            self._send(404, b"not found")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_REQUEST_BYTES:
            self._send(400, b"bad length")
            return
        try:
            raw = self.rfile.read(length)
            event = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, OSError):
            self._send(400, b"bad json")
            return
        if not isinstance(event, dict):
            self._send(400, b"bad event")
            return
        try:
            self.server.callback(event)
        except Exception:
            # One bad event must never crash the ingest server.
            pass
        self._send(200, b"ok")


def create_ingest_server(port, callback):
    # Bind localhost only; never expose ingest to the network.
    return _IngestServer(("127.0.0.1", port), _Handler, callback)
