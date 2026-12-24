"""Threaded HTTP server and JSON API for synthetic Mini-ROLL."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from mini_roll.engine import MiniRollApp

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


class MiniRollHTTPServer(ThreadingHTTPServer):
    def __init__(self, server_address: tuple[str, int], app: MiniRollApp | None = None) -> None:
        self.app = app or MiniRollApp()
        super().__init__(server_address, MiniRollRequestHandler)


class MiniRollRequestHandler(BaseHTTPRequestHandler):
    server: MiniRollHTTPServer

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            html = STATIC_INDEX.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if parsed.path == "/api/health":
            self._send_json(200, {"status": "ok"})
            return

        if parsed.path == "/api/state":
            qs = parse_qs(parsed.query)
            conv_id = qs.get("conversation_id", ["default"])[0]
            self._send_json(200, self.server.app.get_conversation_state(conv_id))
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/chat":
            try:
                data = self._read_json()
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return
            conv_id = str(data.get("conversation_id") or "default")
            message = str(data.get("message") or "").strip()
            if not message:
                self._send_json(400, {"error": "Message cannot be empty"})
                return
            result = self.server.app.handle_message(conv_id, message)
            self._send_json(200, result)
            return

        if parsed.path == "/api/reset":
            self.server.app.reset()
            self._send_json(200, {"status": "reset"})
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    app: MiniRollApp | None = None,
) -> MiniRollHTTPServer:
    return MiniRollHTTPServer((host, port), app=app)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run synthetic Mini-ROLL HTTP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    srv = create_server(args.host, args.port)
    actual_port = srv.server_address[1]
    print(f"Mini-ROLL listening on http://{args.host}:{actual_port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
