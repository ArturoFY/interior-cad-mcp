"""End-to-end tests for v1.1.0: SketchUp->GLB exporter, MCP portal publisher, and FastAPI Client 3D Portal + Admin Panel."""

from __future__ import annotations

import importlib
import json
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from interior_cad_mcp import server as srv
from interior_cad_mcp.glb_exporter import build_glb_from_sketchup_mesh


def _sample_sketchup_mesh() -> dict:
    """Minimal triangulated room + sofa cube in SketchUp Z-up meters with a saved camera."""
    return {
        "meshes": [
            {
                "name": "Piso_Madera",
                "color_hex": "#B5895A",
                "alpha": 1.0,
                "roughness": 0.6,
                "vertices": [
                    [0.0, 0.0, 0.0],
                    [4.0, 0.0, 0.0],
                    [4.0, 3.0, 0.0],
                    [0.0, 3.0, 0.0],
                ],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Muro_Norte",
                "color_hex": "#E6E2DC",
                "alpha": 1.0,
                "roughness": 0.85,
                "vertices": [
                    [0.0, 3.0, 0.0],
                    [4.0, 3.0, 0.0],
                    [4.0, 3.0, 2.6],
                    [0.0, 3.0, 2.6],
                ],
                "indices": [0, 1, 2, 0, 2, 3],
            },
            {
                "name": "Ventana_Vidrio",
                "color_hex": "#99CCEE",
                "alpha": 0.35,
                "roughness": 0.1,
                "vertices": [
                    [1.0, 0.0, 1.0],
                    [2.5, 0.0, 1.0],
                    [2.5, 0.0, 2.2],
                    [1.0, 0.0, 2.2],
                ],
                "indices": [0, 1, 2, 0, 2, 3],
            },
        ],
        "cameras": [
            {"name": "Perspectiva_Principal", "eye_m": [0.4, 0.5, 1.55], "target_m": [2.0, 2.5, 1.1], "fov_deg": 50.0},
        ],
    }


def test_build_glb_from_sketchup_mesh_valid_gltf2_binary(tmp_path: Path):
    out_glb = tmp_path / "room.glb"
    res = build_glb_from_sketchup_mesh(_sample_sketchup_mesh(), out_glb)

    assert out_glb.exists()
    assert res["meshes_count"] == 3
    assert res["triangles_count"] == 6
    assert res["materials_count"] == 3
    assert len(res["cameras"]) == 1

    # Verify strict glTF 2.0 binary header and JSON/BIN chunk alignment
    raw = out_glb.read_bytes()
    magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF"
    assert version == 2
    assert total_len == len(raw)

    json_len, json_type = struct.unpack_from("<II", raw, 12)
    assert json_type == 0x4E4F534A  # "JSON"
    gltf_doc = json.loads(raw[20 : 20 + json_len].decode("utf-8").strip())
    assert gltf_doc["asset"]["version"] == "2.0"
    assert len(gltf_doc["meshes"]) == 3
    assert len(gltf_doc["materials"]) == 3
    assert any(m.get("alphaMode") == "BLEND" for m in gltf_doc["materials"])

    # Floor min Y must be normalized to 0.0 in glTF Y-up space
    floor_pos_acc = gltf_doc["accessors"][0]
    assert floor_pos_acc["min"][1] == pytest.approx(0.0, abs=1e-4)

    # Camera converted from SketchUp Z-up (cx=2.0, cy=1.5, min_z=0.0) -> glTF Y-up
    cam = res["cameras"][0]
    assert cam["name"] == "Perspectiva_Principal"
    assert cam["eye"] == pytest.approx([-1.6, 1.55, 1.0], abs=1e-3)
    assert cam["target"] == pytest.approx([0.0, 1.1, -1.0], abs=1e-3)


def test_mcp_cad_publish_client_portal_dry_run_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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

    def _fake_su_call(method: str, params=None):
        assert method == "extract_web_mesh"
        return _sample_sketchup_mesh()

    monkeypatch.setattr(srv.su, "call", _fake_su_call)

    render_day = tmp_path / "sala_dia.png"
    render_day.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
    plan_pdf = tmp_path / "A01_planta.pdf"
    plan_pdf.write_bytes(b"%PDF-1.4 fake")

    raw = srv.cad_publish_client_portal(
        project_slug="estudio-ninos-2026",
        title="Estudio Infantil Doble",
        client_name="Familia Perez",
        location="Huancayo",
        render_paths=[str(render_day)],
        render_labels=["Vista Dia"],
        plan_pdf_paths=[str(plan_pdf)],
        plan_labels=["A-01 Planta"],
        budget_data={"currency": "PEN", "grand_total": 8500.0},
        access_pin="2026",
        dry_run_local=True,
    )
    data = json.loads(raw)
    assert data["mode"] == "dry_run_local"
    assert data["slug"] == "estudio-ninos-2026"
    bundle_dir = Path(data["local_bundle_dir"])
    assert (bundle_dir / "model.glb").exists()
    assert (bundle_dir / "sala_dia.png").exists()
    assert (bundle_dir / "A01_planta.pdf").exists()
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["show_budget"] is False
    assert manifest["show_melamine"] is False
    assert len(manifest["cameras"]) == 1


def test_portal_full_lifecycle_pin_budget_gating_and_admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "portal_data"))
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "super-admin-pass-2026")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "secret-publish-token-xyz")
    monkeypatch.setenv("PORTAL_SESSION_SECRET", "session-secret-0123456789abcdef")

    # Reload portal modules cleanly bound to tmp_path data dir
    for mod_name in ("portal.app.main", "portal.app.db", "portal.app.auth"):
        sys.modules.pop(mod_name, None)
    portal_main = importlib.import_module("portal.app.main")

    # Build a genuine GLB to upload
    glb_path = tmp_path / "studio.glb"
    glb_res = build_glb_from_sketchup_mesh(_sample_sketchup_mesh(), glb_path)

    client_app = TestClient(portal_main.app)
    admin_app = TestClient(portal_main.app)

    # 1. Health & static pages
    assert client_app.get("/health").status_code == 200
    assert client_app.get("/").status_code == 200
    assert client_app.get("/admin").status_code == 200
    assert client_app.get("/static/studio.css").status_code == 200
    assert client_app.get("/static/client.js").status_code == 200
    assert client_app.get("/static/admin.js").status_code == 200

    # 2. Publish rejects bad token
    manifest = {
        "slug": "sala-japandi",
        "title": "Sala Japandi Residencial",
        "client_name": "Diego Arturo",
        "location": "Lima, Peru",
        "description": "Diseno interior 3D + planos tecnicos.",
        "cameras": glb_res["cameras"],
        "render_labels": ["Dia Natural", "Noche Calida"],
        "plan_labels": ["A-01 Planta y Cortes"],
        "boq_summary": {"floor_area_m2": 18.5, "furniture_count": 7},
        "budget": {
            "currency": "PEN",
            "subtotal": 10000.0,
            "igv_18": 1800.0,
            "grand_total": 11800.0,
            "lines": [{"name": "Sofa Modular", "unit": "und", "qty": 1, "unit_price": 4200.0, "total": 4200.0}],
        },
        "melamine": {
            "sheets_melamina_18mm": 3,
            "efficiency_pct": 81.4,
            "edge_banding_ml": 44.2,
            "pieces_count": 18,
        },
        "access_pin": "2026",
        "show_budget": False,
        "show_melamine": False,
    }
    bad = client_app.post(
        "/api/publish",
        headers={"Authorization": "Bearer wrong-token"},
        data={"manifest_json": json.dumps(manifest)},
    )
    assert bad.status_code == 401

    # 3. Publish succeeds with valid Bearer token
    pub = client_app.post(
        "/api/publish",
        headers={"Authorization": "Bearer secret-publish-token-xyz"},
        data={"manifest_json": json.dumps(manifest)},
        files=[
            ("model_glb", ("model.glb", glb_path.read_bytes(), "model/gltf-binary")),
            ("renders", ("dia.png", b"\x89PNG\r\n\x1a\nday", "image/png")),
            ("renders", ("noche.png", b"\x89PNG\r\n\x1a\nnight", "image/png")),
            ("plans", ("A01.pdf", b"%PDF-1.4 content", "application/pdf")),
            ("melamine_diagram", ("corte.png", b"\x89PNG\r\n\x1a\nmel", "image/png")),
        ],
    )
    assert pub.status_code == 200
    pub_json = pub.json()
    assert pub_json["published"] is True
    assert pub_json["has_pin"] is True
    assert pub_json["show_budget"] is False
    assert pub_json["show_melamine"] is False
    assert pub_json["renders_count"] == 2
    assert pub_json["plans_count"] == 1

    # 4. Client PIN protection & strict budget/melamine hiding
    locked = client_app.get("/api/p/sala-japandi/data")
    assert locked.status_code == 200
    assert locked.json()["locked"] is True
    assert "manifest" not in locked.json()
    assert client_app.get("/files/sala-japandi/model.glb").status_code == 403

    # Wrong PIN fails
    assert client_app.post("/api/p/sala-japandi/unlock", json={"pin": "0000"}).status_code == 403
    # Correct PIN unlocks
    assert client_app.post("/api/p/sala-japandi/unlock", json={"pin": "2026"}).status_code == 200

    unlocked = client_app.get("/api/p/sala-japandi/data").json()
    assert unlocked["locked"] is False
    assert unlocked["show_budget"] is False
    assert unlocked["show_melamine"] is False
    assert "budget" not in unlocked["manifest"]
    assert "melamine" not in unlocked["manifest"]
    assert unlocked["manifest"]["model_glb"] == "/files/sala-japandi/model.glb"
    assert client_app.get("/files/sala-japandi/model.glb").status_code == 200
    # Melamine diagram file is also server-side blocked while show_melamine=False
    assert client_app.get("/files/sala-japandi/melamine/corte.png").status_code == 403

    # 5. Client submits comment + approval
    fb = client_app.post(
        "/api/p/sala-japandi/feedback",
        json={
            "author_name": "Diego",
            "section": "Modelo 3D",
            "message": "Me encanta la iluminacion calida, aprobado!",
            "approval_status": "approved",
        },
    )
    assert fb.status_code == 200
    assert fb.json()["approval_status"] == "approved"
    comment_id = fb.json()["comment"]["id"]

    # 6. Admin login, live budget/melamine toggle, branding update, comment resolution, and delete
    assert admin_app.get("/api/admin/overview").status_code == 401
    assert admin_app.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    assert admin_app.post("/api/admin/login", json={"password": "super-admin-pass-2026"}).status_code == 200

    ov = admin_app.get("/api/admin/overview").json()
    assert len(ov["projects"]) == 1
    assert len(ov["comments"]) == 1
    assert ov["projects"][0]["approval_status"] == "approved"

    # Toggle budget & melamine ON from admin
    toggled = admin_app.patch(
        "/api/admin/projects/sala-japandi",
        json={"show_budget": True, "show_melamine": True},
    )
    assert toggled.status_code == 200
    assert toggled.json()["show_budget"] is True
    assert toggled.json()["show_melamine"] is True

    # Client now sees budget & melamine AND can download the melamine diagram!
    after_toggle = client_app.get("/api/p/sala-japandi/data").json()
    assert after_toggle["manifest"]["budget"]["grand_total"] == 11800.0
    assert after_toggle["manifest"]["melamine"]["sheets_melamina_18mm"] == 3
    assert client_app.get("/files/sala-japandi/melamine/corte.png").status_code == 200

    # Branding live update
    brand = admin_app.put(
        "/api/admin/branding",
        json={"studio_name": "ESTUDIO ARTURO 3D", "accent_color": "#2DD4BF", "whatsapp_number": "51999888777"},
    )
    assert brand.status_code == 200
    assert brand.json()["studio_name"] == "ESTUDIO ARTURO 3D"
    assert brand.json()["accent_color"] == "#2DD4BF"

    # Resolve comment
    res_c = admin_app.patch(f"/api/admin/comments/{comment_id}/resolve?resolved=true")
    assert res_c.status_code == 200
    assert res_c.json()["resolved"] is True

    # Delete project cleans up DB + files
    deleted = admin_app.delete("/api/admin/projects/sala-japandi")
    assert deleted.status_code == 200
    assert client_app.get("/api/p/sala-japandi/data").status_code == 404
    assert not (tmp_path / "portal_data" / "uploads" / "sala-japandi").exists()
