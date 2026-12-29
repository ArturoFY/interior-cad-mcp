"""Tests for v1.3.0 Web 3D Pro: SketchUp SectionPlane -> Three.js glTF clipping math, paired Day/Night render_scenes, Auto-Tour & Lightbox UI."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from interior_cad_mcp.glb_exporter import build_glb_from_sketchup_mesh


def _mesh_with_section_planes() -> dict:
    # Room x in [0, 4], y in [0, 3], z in [0, 2.6] -> cx=2.0, cy=1.5, min_z=0.0
    return {
        "meshes": [
            {
                "name": "Piso",
                "color_hex": "#B5895A",
                "alpha": 1.0,
                "vertices": [[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Techo",
                "color_hex": "#FFFFFF",
                "alpha": 1.0,
                "vertices": [[0, 0, 2.6], [4, 0, 2.6], [4, 3, 2.6], [0, 3, 2.6]],
                "indices": [0, 1, 2, 0, 2, 3],
            },
        ],
        "cameras": [
            {
                "name": "Perspectiva General",
                "eye_m": [0.5, 0.4, 1.5],
                "target_m": [2.0, 2.5, 1.1],
                "fov_deg": 55.0,
            },
            {
                "name": "Corte A-A",
                "eye_m": [2.0, -2.0, 1.3],
                "target_m": [2.0, 2.5, 1.3],
                "fov_deg": 48.0,
                # Horizontal cut at y_su = 1.0 keeping y_su >= 1.0 (n = (0, 1, 0), d = -1.0)
                "section_plane": {"name": "Corte_AA", "symbol": "A", "plane_m": [0.0, 1.0, 0.0, -1.0]},
            },
        ],
        "section_planes": [
            {"name": "Corte_AA", "symbol": "A", "active": True, "plane_m": [0.0, 1.0, 0.0, -1.0]},
            # Plan cut at z_su = 1.5 keeping z_su <= 1.5 (n = (0, 0, -1), d = +1.5)
            {"name": "Planta_150", "symbol": "P", "active": False, "plane_m": [0.0, 0.0, -1.0, 1.5]},
        ],
    }


def test_section_plane_transform_sketchup_to_gltf_threejs_clipping(tmp_path: Path):
    glb_path = tmp_path / "cut_room.glb"
    res = build_glb_from_sketchup_mesh(_mesh_with_section_planes(), glb_path)

    assert len(res["cameras"]) == 2
    assert "section_plane" not in res["cameras"][0]
    cam_cut = res["cameras"][1]
    sp = cam_cut["section_plane"]
    assert sp["name"] == "Corte_AA"
    # SketchUp (0, 1, 0, -1.0) with cy=1.5 -> glTF normal=(0, 0, -1), constant=+0.5
    assert sp["normal"] == pytest.approx([0.0, 0.0, -1.0], abs=1e-4)
    assert sp["constant"] == pytest.approx(0.5, abs=1e-4)

    # Verify Three.js clipping equation n·p + constant >= 0 keeps interior (y_su=2.0 -> z_g=-0.5)
    # and clips foreground blocking wall (y_su=0.2 -> z_g=+1.3)
    nx, ny, nz = sp["normal"]
    c = sp["constant"]
    assert (nx * 0.0 + ny * 1.0 + nz * (-0.5) + c) > 0.0   # kept!
    assert (nx * 0.0 + ny * 1.0 + nz * (+1.3) + c) < 0.0   # wall clipped!

    # Verify plan cut (z_su <= 1.5) keeps floor (y_g=0.5) and clips ceiling (y_g=2.6)
    plan_sp = res["section_planes"][1]
    assert plan_sp["normal"] == pytest.approx([0.0, -1.0, 0.0], abs=1e-4)
    assert plan_sp["constant"] == pytest.approx(1.5, abs=1e-4)
    assert (-1.0 * 0.5 + 1.5) > 0.0   # floor kept
    assert (-1.0 * 2.6 + 1.5) < 0.0   # ceiling clipped


def test_portal_v130_section_planes_and_grouped_day_night_renders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "portal_v130"))
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "admin-v130")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "pub-v130-token")
    monkeypatch.setenv("PORTAL_SECRET_KEY", "secret-key-v130-abcdef")

    for mod_name in ("portal.app.main", "portal.app.db", "portal.app.auth"):
        sys.modules.pop(mod_name, None)
    portal_main = importlib.import_module("portal.app.main")

    glb_path = tmp_path / "estudio.glb"
    glb_res = build_glb_from_sketchup_mesh(_mesh_with_section_planes(), glb_path)

    from interior_cad_mcp import __version__

    client = TestClient(portal_main.app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["version"] == __version__

    manifest = {
        "slug": "estudio-v130",
        "title": "Estudio v1.3.0 Pro",
        "cameras": glb_res["cameras"],
        "section_planes": glb_res["section_planes"],
        "render_labels": ["Escritorio Dia", "Escritorio Noche", "Librero Dia", "Librero Noche"],
        "render_scenes": ["Zona Escritorio", "Zona Escritorio", "Zona Librero", "Zona Librero"],
        "render_modes": ["day", "night", "day", "night"],
        "show_budget": False,
        "show_melamine": False,
    }
    pub = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer pub-v130-token"},
        data={"manifest_json": json.dumps(manifest)},
        files=[
            ("model_glb", ("model.glb", glb_path.read_bytes(), "model/gltf-binary")),
            ("renders", ("esc_dia.png", b"\x89PNG\r\n\x1a\n1", "image/png")),
            ("renders", ("esc_noche.png", b"\x89PNG\r\n\x1a\n2", "image/png")),
            ("renders", ("lib_dia.png", b"\x89PNG\r\n\x1a\n3", "image/png")),
            ("renders", ("lib_noche.png", b"\x89PNG\r\n\x1a\n4", "image/png")),
        ],
    )
    assert pub.status_code == 200

    data = client.get("/api/p/estudio-v130/data").json()
    m = data["manifest"]
    assert len(m["section_planes"]) == 2
    assert m["cameras"][1]["section_plane"]["name"] == "Corte_AA"
    assert len(m["renders"]) == 4
    assert m["renders"][0]["scene"] == "Zona Escritorio"
    assert m["renders"][0]["mode"] == "day"
    assert m["renders"][1]["mode"] == "night"

    # Verify v1.3.0+ UI controls exist in served HTML & JS
    html = client.get("/p/estudio-v130").text
    assert 'id="dockCuts"' in html
    assert 'id="btnTourPlay"' in html
    assert 'id="btnRecordVideo"' in html
    assert 'id="lightboxDialog"' in html
    js = client.get("/static/client.js").text
    assert "localClippingEnabled = true" in js
    assert "groupRendersByScene" in js
