"""Local CONNECT proxy that limits agent sessions to the model provider's hosts.

Seatbelt cannot filter by host name, so the agent profile allows localhost only and every
outbound connection has to come through this allowlist.
"""

from __future__ import annotations

import base64
import select
import socket
import socketserver
import threading
from collections.abc import Sequence
from urllib.parse import unquote, urlsplit

CLAUDE_HOSTS = (
    "api.anthropic.com",
    "console.anthropic.com",
    "platform.claude.com",
    "claude.ai",
)
COPILOT_HOSTS = (
    "github.com",
    "api.github.com",
    ".githubcopilot.com",
)


def host_allowed(host: str, allowed: Sequence[str]) -> bool:
    return any(
        host == entry or (entry.startswith(".") and host.endswith(entry)) for entry in allowed
    )


def _relay(left: socket.socket, right: socket.socket) -> None:
    pair = {left: right, right: left}
    while True:
        ready, _, _ = select.select(list(pair), [], [], 600)
        if not ready:
            return
        for sock in ready:
            data = sock.recv(65536)
            if not data:
                return
            pair[sock].sendall(data)


class _Handler(socketserver.BaseRequestHandler):
    server: _Server

    def handle(self) -> None:
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 16384:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            head += chunk
        parts = head.split(b"\r\n", 1)[0].decode("latin-1").split()
        host, _, port = (parts[1] if len(parts) > 1 else "").rpartition(":")
        if not parts or parts[0] != "CONNECT" or not port.isdigit():
            self.request.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        if not host_allowed(host, self.server.allowed_hosts):
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        try:
            remote = self._dial(host, int(port))
        except OSError:
            self.request.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        with remote:
            self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            try:
                _relay(self.request, remote)
            except OSError:
                return

    def _dial(self, host: str, port: int) -> socket.socket:
        upstream = self.server.upstream
        if upstream is None:
            return socket.create_connection((host, port), 30)
        sock = socket.create_connection((upstream.hostname, upstream.port or 80), 30)
        request = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n"
        if upstream.username:
            user = f"{unquote(upstream.username)}:{unquote(upstream.password or '')}"
            request += f"Proxy-Authorization: Basic {base64.b64encode(user.encode()).decode()}\r\n"
        sock.sendall(f"{request}\r\n".encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = sock.recv(1)
            if not chunk:
                break
            reply += chunk
        if b" 200" not in reply.split(b"\r\n", 1)[0]:
            sock.close()
            raise OSError("upstream proxy refused the tunnel")
        return sock


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allowed_hosts: Sequence[str] = ()
    upstream = None


class EgressProxy:
    def __init__(self, allowed_hosts: Sequence[str], upstream: str | None) -> None:
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.allowed_hosts = tuple(allowed_hosts)
        self._server.upstream = urlsplit(upstream) if upstream else None
        self.port = self._server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def env(self) -> dict[str, str]:
        proxy = {k: self.url for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
        local = "localhost,127.0.0.1"
        return {**proxy, "NO_PROXY": local, "no_proxy": local}

    def __enter__(self) -> EgressProxy:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
