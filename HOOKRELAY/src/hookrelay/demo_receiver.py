"""Loopback webhook receiver used by ``hookrelay demo`` and its tests."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass(frozen=True)
class ReceivedRequest:
    """One HTTP request captured by the local receiver."""

    path: str
    headers: dict[str, str]
    body: bytes

    def header(self, name: str) -> str | None:
        """Case-insensitive header lookup."""
        lowered = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lowered:
                return value
        return None

    def json_body(self) -> Any:
        """Decode the body as JSON."""
        return json.loads(self.body.decode("utf-8"))


class _Handler(BaseHTTPRequestHandler):
    server: _ReceiverServer

    def do_POST(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError:
            length = 0
        body = self.rfile.read(length) if length > 0 else b""
        status, extra_headers, response_body = self.server.receiver.handle_request(
            self.path, dict(self.headers.items()), body
        )
        self.send_response(status)
        for name, value in extra_headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _ReceiverServer(ThreadingHTTPServer):
    receiver: DemoReceiver


class DemoReceiver:
    """Local receiver: the first POST fails with 503, later POSTs return 200."""

    def __init__(self, *, fail_first: bool = True) -> None:
        self._server = _ReceiverServer(("127.0.0.1", 0), _Handler)
        self._server.receiver = self
        self._lock = threading.Lock()
        self._requests: list[ReceivedRequest] = []
        self._fail_first = fail_first
        self._post_count = 0
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """URL that delivers to this receiver."""
        host, port = self._server.server_address[:2]
        return f"http://{str(host)}:{int(port)}/hooks"

    @property
    def requests(self) -> list[ReceivedRequest]:
        """Snapshot of the requests received so far."""
        with self._lock:
            return list(self._requests)

    def handle_request(
        self, path: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        """Record a request and decide the scripted response."""
        with self._lock:
            self._requests.append(ReceivedRequest(path=path, headers=headers, body=body))
            self._post_count += 1
            attempt = self._post_count
        if self._fail_first and attempt == 1:
            return 503, {}, b'{"status":"temporary failure"}'
        return 200, {}, b'{"status":"accepted"}'

    def start(self) -> DemoReceiver:
        """Start serving in a background thread."""
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the server (if started) and release its socket."""
        if self._thread is not None:
            self._server.shutdown()
            self._thread.join(timeout=5)
            self._thread = None
        self._server.server_close()

    def __enter__(self) -> DemoReceiver:
        return self.start()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()
