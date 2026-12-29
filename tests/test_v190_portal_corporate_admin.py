"""Tests for v1.9.0 Corporate Day/Night Portal, Tabbed Mobile/Desktop UI, 3-Axis Cuts, and Admin Render Pairing & Asset APIs."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from interior_cad_mcp import __version__


def _load_portal_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "portal_data"))
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "test-admin-190")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "test-pub-token-190")
    monkeypatch.setenv("PORTAL_SESSION_SECRET", "test-secret-190")

    repo_root = Path(__file__).resolve().parents[1]
    portal_dir = str(repo_root / "portal")
    if portal_dir not in sys.path:
        sys.path.insert(0, portal_dir)
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            del sys.modules[mod_name]
    mod = importlib.import_module("app.main")
    return mod.app


def test_admin_render_day_night_pairing_and_direct_asset_upload_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    client = TestClient(app)

    assert client.get("/health").json()["version"] == __version__

    # 1. Publish a project with 2 unpaired renders
    manifest = {
        "slug": "estudio-gamer-v190",
        "title": "Estudio Gamer Pro",
        "client_name": "Diego",
        "render_labels": ["Vista A Luz", "Vista B Oscura"],
    }
    pub = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer test-pub-token-190"},
        data={"manifest_json": json.dumps(manifest)},
        files=[
            ("renders", ("cam1_luz.png", b"\x89PNG\r\n\x1a\nfakeday", "image/png")),
            ("renders", ("cam1_oscura.png", b"\x89PNG\r\n\x1a\nfakenight", "image/png")),
        ],
    )
    assert pub.status_code == 200
    assert pub.json()["renders_count"] == 2

    # 2. Authenticate as admin
    r_login = client.post("/api/admin/login", json={"password": "test-admin-190"})
    assert r_login.status_code == 200

    # 3. Pair both renders into the SAME scene ("Zona Escritorio") with explicit Day / Night modes
    r_pair = client.put(
        "/api/admin/projects/estudio-gamer-v190/renders",
        json={
            "renders": [
                {"filename": "cam1_luz.png", "label": "Escritorio Dia", "scene": "Zona Escritorio", "mode": "day", "floor": "Piso 1"},
                {"filename": "cam1_oscura.png", "label": "Escritorio Noche RGB", "scene": "Zona Escritorio", "mode": "night", "floor": "Piso 1"},
            ]
        },
    )
    assert r_pair.status_code == 200
    paired = r_pair.json()["renders"]
    assert len(paired) == 2
    assert paired[0]["scene"] == "Zona Escritorio" and paired[0]["mode"] == "day"
    assert paired[1]["scene"] == "Zona Escritorio" and paired[1]["mode"] == "night"

    # 4. Upload a 3rd render directly from /admin
    r_up = client.post(
        "/api/admin/projects/estudio-gamer-v190/renders",
        data={"scene": "Zona Cama", "mode": "night", "floor": "Piso 1"},
        files=[("files", ("cama_noche.png", b"\x89PNG\r\n\x1a\nfakecama", "image/png"))],
    )
    assert r_up.status_code == 200
    assert len(r_up.json()["renders"]) == 3
    assert r_up.json()["added"][0]["scene"] == "Zona Cama"

    # 5. Delete the 3rd render directly from /admin
    r_del = client.delete("/api/admin/projects/estudio-gamer-v190/renders/cama_noche.png")
    assert r_del.status_code == 200
    assert len(r_del.json()["renders"]) == 2

    # 6. Upload and delete a PDF plan directly from /admin
    r_pdf_up = client.post(
        "/api/admin/projects/estudio-gamer-v190/plans",
        data={"floor": "Piso 1"},
        files=[("files", ("lamina_a01.pdf", b"%PDF-1.4 fake", "application/pdf"))],
    )
    assert r_pdf_up.status_code == 200
    assert len(r_pdf_up.json()["plans"]) == 1

    r_pdf_del = client.delete("/api/admin/projects/estudio-gamer-v190/plans/lamina_a01.pdf")
    assert r_pdf_del.status_code == 200
    assert len(r_pdf_del.json()["plans"]) == 0


def test_corporate_portal_html_contains_day_mode_tabs_bottom_bar_3axis_cuts_and_slider():
    static_dir = Path(__file__).resolve().parents[1] / "portal" / "app" / "static"
    client_html = (static_dir / "client.html").read_text(encoding="utf-8")
    admin_html = (static_dir / "admin.html").read_text(encoding="utf-8")
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")

    # Day mode default + toggle button on all 3 pages
    for page in (client_html, admin_html, index_html):
        assert 'data-theme="light"' in page
        assert 'id="btnThemeToggle"' in page
        assert 'meta name="color-scheme"' in page

    # Client: Desktop tabs + Mobile fixed bottom nav + Tabbed 3D dock + 3-axis bidirectional cuts + Day/Night slider + native dialog
    for needle in (
        'class="workspace-tabs"',
        'id="mobileBottomNav"',
        'class="viewer-dock"',
        'id="clipY"', 'id="btnFlipY"',
        'id="clipZ"', 'id="btnFlipZ"',
        'id="clipX"', 'id="btnFlipX"',
        'id="compareBox"',
        'id="selCompareLeft"',
        'id="selCompareRight"',
        '<dialog id="lightboxDialog"',
    ):
        assert needle in client_html, f"Missing in client.html: {needle}"

    # Admin: Sidebar + Mobile bottom nav + native dialog project manager & render pairing controls
    for needle in (
        'class="admin-sidebar"',
        'id="adminMobileNav"',
        '<dialog id="projectModal"',
        'id="pmRendersList"',
        'id="btnSaveRendersMeta"',
        'id="pmUploadRenderForm"',
        '<dialog id="confirmDeleteDialog"',
    ):
        assert needle in admin_html, f"Missing in admin.html: {needle}"

    # Client JS endpoint contract check
    client_js = (static_dir / "client.js").read_text(encoding="utf-8")
    assert "/api/p/${encodeURIComponent(slug)}/data" in client_js
    assert "/api/p/${encodeURIComponent(slug)}/unlock" in client_js
    assert "/api/p/${encodeURIComponent(slug)}/feedback" in client_js
    assert "data.locked" in client_js
