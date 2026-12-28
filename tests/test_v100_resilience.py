"""Tests for v1.0.0 resilience: COM anti-busy retry, SketchUp multi-instance discovery, .rbz packager, and consolidated tools."""

from __future__ import annotations

import json
import socket
import threading
import zipfile
from pathlib import Path

import pytest

from interior_cad_mcp import server as srv
from interior_cad_mcp.autocad_client import _com_retry
from interior_cad_mcp.sketchup_client import SketchUpClient


def test_com_retry_recovers_from_rpc_call_rejected():
    attempts = {"n": 0}

    def _flaky_com():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("(-2147418111, 'Call was rejected by callee.', None, None)")
        return "SUCCESS"

    assert _com_retry(_flaky_com, retries=5, base_delay=0.01) == "SUCCESS"
    assert attempts["n"] == 3


def test_com_retry_does_not_swallow_non_busy_errors():
    def _fatal():
        raise ValueError("Invalid argument")

    with pytest.raises(ValueError, match="Invalid argument"):
        _com_retry(_fatal, retries=4, base_delay=0.01)


def test_sketchup_multi_instance_discover_and_switch_port():
    # Spin up two tiny ephemeral TCP mock SketchUp servers on consecutive ports
    def _serve_once(sock: socket.socket, title: str):
        try:
            conn, _ = sock.accept()
            with conn:
                data = conn.recv(4096).decode("utf-8")
                req = json.loads(data.strip())
                resp = {
                    "id": req["id"],
                    "ok": True,
                    "result": {"model_title": title, "bridge_version": "1.0.0", "sketchup_version": "25.0"},
                }
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except OSError:
            pass

    s1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s1.bind(("127.0.0.1", 0))
    p1 = s1.getsockname()[1]
    s1.listen(2)

    t1 = threading.Thread(target=_serve_once, args=(s1, "Estudio_Ninos.skp"), daemon=True)
    t1.start()

    try:
        client = SketchUpClient(host="127.0.0.1", port=p1)
        found = client.discover_instances(port_start=p1, port_end=p1, probe_timeout_sec=0.5)
        assert len(found) == 1
        assert found[0]["model_title"] == "Estudio_Ninos.skp"
        assert found[0]["active_target"] is True

        sw = client.switch_port(9877)
        assert sw["previous_port"] == p1
        assert sw["active_port"] == 9877
        assert client.port == 9877
    finally:
        s1.close()
        t1.join(timeout=1.0)


def test_build_rbz_extension_archive(tmp_path: Path):
    import importlib.util

    repo_root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("build_rbz", repo_root / "scripts" / "build_rbz.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    from interior_cad_mcp import __version__

    rbz = mod.build_rbz(repo_root=repo_root, output_dir=tmp_path)
    assert rbz.exists()
    assert rbz.name == f"interior_cad_mcp_bridge_v{__version__}.rbz"
    with zipfile.ZipFile(rbz, "r") as zf:
        names = set(zf.namelist())
    assert {
        "su_mcp_bridge.rb",
        "su_mcp_bridge/main.rb",
        "su_mcp_bridge/server.rb",
        "su_mcp_bridge/commands.rb",
        "su_mcp_bridge/modeling_pro.rb",
        "su_mcp_bridge/furniture_studio.rb",
    }.issubset(names)


def test_cad_melamine_cutlist_and_budget_mcp_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(srv, "settings", srv.Settings(
        sketchup_host="127.0.0.1",
        sketchup_port=9876,
        sketchup_timeout_sec=5.0,
        skp_library_dir=tmp_path / "lib",
        output_dir=tmp_path / "out",
        gemini_api_key="",
        gemini_image_model="gemini-nano-banana-3",
    ))
    raw = srv.cad_melamine_cutlist_and_budget(
        furniture_specs=[{"name": "Librero_Test", "width_m": 2.0, "depth_m": 0.35, "height_m": 2.1, "shelves": 4, "vertical_dividers": 2}],
        from_active_sketchup=False,
        project_name="estudio_test",
        include_preliminary_budget=True,
        currency="PEN",
    )
    data = json.loads(raw)
    assert data["melamine_cutlist"]["sheets_melamina_18mm"] >= 1
    assert Path(data["melamine_cutlist"]["csv_path"]).exists()
    assert Path(data["melamine_cutlist"]["diagram_png_path"]).exists()
    assert data["budget"]["grand_total"] > 0
