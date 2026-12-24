"""Tests for SketchUp TCP JSON-lines client against a local mock SketchUp bridge."""

from __future__ import annotations

import json
import socket
import threading

import pytest

from interior_cad_mcp.sketchup_client import SketchUpBridgeError, SketchUpClient


def _start_mock_bridge():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    stop_event = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                data = conn.recv(65536).decode("utf-8").strip()
                req = json.loads(data)
                if req["method"] == "ping":
                    resp = {
                        "id": req["id"],
                        "ok": True,
                        "result": {"status": "ok", "sketchup_version": "25.0.0"},
                    }
                elif req["method"] == "fail_me":
                    resp = {
                        "id": req["id"],
                        "ok": False,
                        "error": "Simulated SketchUp error",
                    }
                else:
                    resp = {
                        "id": req["id"],
                        "ok": True,
                        "result": {"echo": req["method"], "params": req["params"]},
                    }
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        srv.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return port, stop_event, thread


def test_sketchup_client_ping_and_params():
    port, stop_event, thread = _start_mock_bridge()
    try:
        client = SketchUpClient(host="127.0.0.1", port=port, timeout_sec=5.0)
        res = client.call("ping")
        assert res["status"] == "ok"
        assert res["sketchup_version"] == "25.0.0"

        room = client.call("create_room_shell", {"width": 4.2, "depth": 3.5, "height": 2.6})
        assert room["echo"] == "create_room_shell"
        assert room["params"]["width"] == 4.2
    finally:
        stop_event.set()
        thread.join(timeout=2.0)


def test_sketchup_client_propagates_bridge_error():
    port, stop_event, thread = _start_mock_bridge()
    try:
        client = SketchUpClient(host="127.0.0.1", port=port, timeout_sec=5.0)
        with pytest.raises(SketchUpBridgeError, match="Simulated SketchUp error"):
            client.call("fail_me")
    finally:
        stop_event.set()
        thread.join(timeout=2.0)


def test_sketchup_client_unreachable_message():
    client = SketchUpClient(host="127.0.0.1", port=59991, timeout_sec=0.5)
    with pytest.raises(SketchUpBridgeError, match="SketchUp 2025 MCP Bridge"):
        client.call("ping")
