"""Tests for v1.4.0: Multi-Floor GLB node extras, Room 3D Hotspots, Floor/Room render & PDF filtering, and Spatial Explorer UI."""

from __future__ import annotations

import importlib
import json
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from interior_cad_mcp import __version__, server as srv
from interior_cad_mcp.glb_exporter import build_glb_from_sketchup_mesh


def _two_story_house_mesh() -> dict:
    return {
        "meshes": [
            {
                "name": "Piso 1 | 01_ARQ_PISO",
                "floor": "Piso 1",
                "tag": "01_ARQ_PISO",
                "color_hex": "#B5895A",
                "alpha": 1.0,
                "vertices": [[0, 0, 0.0], [8, 0, 0.0], [8, 6, 0.0], [0, 6, 0.0]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Piso 1 | 01_ARQ_MUROS",
                "floor": "Piso 1",
                "tag": "01_ARQ_MUROS",
                "color_hex": "#EAE6DF",
                "alpha": 1.0,
                "vertices": [[0, 6, 0.0], [8, 6, 0.0], [8, 6, 2.7], [0, 6, 2.7]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Piso 2 | 01_ARQ_PISO",
                "floor": "Piso 2",
                "tag": "01_ARQ_PISO",
                "color_hex": "#A87C51",
                "alpha": 1.0,
                "vertices": [[0, 0, 2.85], [8, 0, 2.85], [8, 6, 2.85], [0, 6, 2.85]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Piso 2 | 01_ARQ_MUROS",
                "floor": "Piso 2",
                "tag": "01_ARQ_MUROS",
                "color_hex": "#EAE6DF",
                "alpha": 1.0,
                "vertices": [[0, 6, 2.85], [8, 6, 2.85], [8, 6, 5.55], [0, 6, 5.55]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
        ],
        "cameras": [
            {"name": "Sala Principal", "floor": "Piso 1", "eye_m": [1.0, 1.0, 1.5], "target_m": [4.0, 4.0, 1.2], "fov_deg": 56.0},
            {"name": "Cocina Isla", "floor": "Piso 1", "eye_m": [6.5, 1.2, 1.5], "target_m": [6.0, 4.5, 1.1], "fov_deg": 54.0},
            {"name": "Dormitorio Master", "floor": "Piso 2", "eye_m": [2.0, 1.5, 4.3], "target_m": [4.0, 4.5, 3.8], "fov_deg": 55.0},
        ],
        "section_planes": [],
    }


def test_multifloor_glb_embeds_node_extras_and_sorted_floors(tmp_path: Path):
    glb_path = tmp_path / "casa_2pisos.glb"
    res = build_glb_from_sketchup_mesh(_two_story_house_mesh(), glb_path)

    assert [f["name"] for f in res["floors"]] == ["Piso 1", "Piso 2"]
    assert res["floors"][0]["min_y"] == pytest.approx(0.0, abs=1e-3)
    assert res["floors"][1]["min_y"] == pytest.approx(2.85, abs=1e-3)
    assert [c["floor"] for c in res["cameras"]] == ["Piso 1", "Piso 1", "Piso 2"]

    # Inspect raw glTF JSON chunk to verify `node.extras.floor` is embedded for Three.js userData
    raw = glb_path.read_bytes()
    json_len, _ = struct.unpack_from("<II", raw, 12)
    doc = json.loads(raw[20 : 20 + json_len].decode("utf-8").strip())
    assert doc["asset"]["generator"] == "interior-cad-mcp v1.4.0"
    node_floors = [nd["extras"]["floor"] for nd in doc["nodes"]]
    assert node_floors == ["Piso 1", "Piso 1", "Piso 2", "Piso 2"]


def test_mcp_publish_multifloor_auto_rooms_and_portal_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        srv,
        "settings",
        srv.Settings(
            sketchup_host="127.0.0.1",
            sketchup_port=9876,
            sketchup_timeout_sec=5.0,
            skp_library_dir=tmp_path / "lib",
            output_dir=tmp_path / "out",
            gemini_api_key="",
            gemini_image_model="gemini-nano-banana-3",
            portal_url="",
            portal_publish_token="",
        ),
    )
    monkeypatch.setattr(srv.su, "call", lambda method, params=None: _two_story_house_mesh())

    r1 = tmp_path / "sala_dia.png"
    r2 = tmp_path / "sala_noche.png"
    r3 = tmp_path / "dorm_dia.png"
    for p in (r1, r2, r3):
        p.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    p1 = tmp_path / "planta_p1.pdf"
    p2 = tmp_path / "planta_p2.pdf"
    for p in (p1, p2):
        p.write_bytes(b"%PDF-1.4 fake")

    # 1. MCP dry-run local bundle automatically synthesizes floors + 3 room 3D hotspots
    raw = srv.cad_publish_client_portal(
        project_slug="casa-huancayo-2p",
        title="Casa Residencial 2 Pisos",
        render_paths=[str(r1), str(r2), str(r3)],
        render_labels=["Sala Dia", "Sala Noche", "Dormitorio Master Dia"],
        render_scenes=["Sala Principal", "Sala Principal", "Dormitorio Master"],
        render_modes=["day", "night", "day"],
        render_floors=["Piso 1", "Piso 1", "Piso 2"],
        render_rooms=["Sala Principal", "Sala Principal", "Dormitorio Master"],
        plan_pdf_paths=[str(p1), str(p2)],
        plan_labels=["A-01 Planta Piso 1", "A-02 Planta Piso 2"],
        plan_floors=["Piso 1", "Piso 2"],
        dry_run_local=True,
    )
    out = json.loads(raw)
    bundle_dir = Path(out["local_bundle_dir"])
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert [f["name"] for f in manifest["floors"]] == ["Piso 1", "Piso 2"]
    assert len(manifest["rooms"]) == 3
    assert manifest["rooms"][2]["name"] == "Dormitorio Master"
    assert manifest["rooms"][2]["floor"] == "Piso 2"
    assert len(manifest["rooms"][2]["position_3d"]) == 3

    # 2. Full FastAPI Portal test serving the 2-story project
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "portal_v140"))
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "admin-v140")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "pub-v140-token")
    monkeypatch.setenv("PORTAL_SECRET_KEY", "secret-v140-key-abcdef")
    for mod_name in ("portal.app.main", "portal.app.db", "portal.app.auth"):
        sys.modules.pop(mod_name, None)
    portal_main = importlib.import_module("portal.app.main")
    client = TestClient(portal_main.app)

    assert client.get("/health").json()["version"] == __version__
    pub = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer pub-v140-token"},
        data={"manifest_json": json.dumps(manifest)},
        files=[
            ("model_glb", ("model.glb", (bundle_dir / "model.glb").read_bytes(), "model/gltf-binary")),
            ("renders", ("sala_dia.png", r1.read_bytes(), "image/png")),
            ("renders", ("sala_noche.png", r2.read_bytes(), "image/png")),
            ("renders", ("dorm_dia.png", r3.read_bytes(), "image/png")),
            ("plans", ("planta_p1.pdf", p1.read_bytes(), "application/pdf")),
            ("plans", ("planta_p2.pdf", p2.read_bytes(), "application/pdf")),
        ],
    )
    assert pub.status_code == 200

    pdata = client.get("/api/p/casa-huancayo-2p/data").json()
    pm = pdata["manifest"]
    assert [f["name"] for f in pm["floors"]] == ["Piso 1", "Piso 2"]
    assert len(pm["rooms"]) == 3
    assert pm["renders"][2]["floor"] == "Piso 2"
    assert pm["renders"][2]["room"] == "Dormitorio Master"
    assert pm["plans"][0]["floor"] == "Piso 1"
    assert pm["plans"][1]["floor"] == "Piso 2"

    html = client.get("/p/casa-huancayo-2p").text
    assert 'id="spatialNavBar"' in html
    assert 'id="hotspotLayer"' in html
    assert 'id="btnHotspotsToggle"' in html
    js = client.get("/static/client.js").text
    assert "setFloorFilter" in js
    assert "focusRoom" in js
    assert "updateHotspotPositions" in js
