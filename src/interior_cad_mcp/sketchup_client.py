"""TCP JSON-lines client for the SketchUp 2025 Ruby MCP Bridge."""

from __future__ import annotations

import json
import socket
import uuid
from typing import Any


class SketchUpBridgeError(RuntimeError):
    """Raised when SketchUp bridge is unreachable or returns an error."""


class SketchUpClient:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        timeout_sec: float = 30.0,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_sec = timeout_sec

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = uuid.uuid4().hex[:10]
        payload = json.dumps(
            {"id": req_id, "method": method, "params": params or {}},
            ensure_ascii=False,
        ) + "\n"

        try:
            with socket.create_connection(
                (self.host, self.port), timeout=self.timeout_sec
            ) as sock:
                sock.settimeout(self.timeout_sec)
                sock.sendall(payload.encode("utf-8"))
                raw_line = self._recv_line(sock)
        except OSError as exc:
            raise SketchUpBridgeError(
                f"Cannot reach SketchUp 2025 MCP Bridge at {self.host}:{self.port} ({exc}). "
                "Make sure SketchUp 2025 is open and 'Extensions > Interior CAD MCP Bridge > "
                "Start Bridge Server' is running."
            ) from exc

        try:
            resp = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise SketchUpBridgeError(
                f"Malformed JSON from SketchUp bridge: {raw_line[:200]}"
            ) from exc

        if not resp.get("ok"):
            detail = resp.get("error", "Unknown SketchUp error")
            raise SketchUpBridgeError(f"SketchUp '{method}' failed: {detail}")

        return resp.get("result", {})

    @staticmethod
    def _recv_line(sock: socket.socket) -> str:
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        joined = b"".join(chunks).decode("utf-8", errors="replace")
        return joined.split("\n", 1)[0].strip()
