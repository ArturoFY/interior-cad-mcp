"""Tests for v2.0.0 Admin Manual Upload, Account/Password Management, Smart PIN Lookup, Official Favicon, and Web-vs-PC Sync Protection."""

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
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "initial-admin-200")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "test-pub-token-200")
    monkeypatch.setenv("PORTAL_SESSION_SECRET", "test-secret-200")

    repo_root = Path(__file__).resolve().parents[1]
    portal_dir = str(repo_root / "portal")
    if portal_dir not in sys.path:
        sys.path.insert(0, portal_dir)
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            del sys.modules[mod_name]
    mod = importlib.import_module("app.main")
    return mod.app


def test_favicon_and_default_official_isotipo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    client = TestClient(app)

    assert client.get("/health").json()["version"] == __version__ == "2.0.0"

    fav = client.get("/favicon.ico")
    assert fav.status_code == 200
    assert len(fav.content) > 100

    branding = client.get("/api/branding").json()
    assert branding["logo_url"] == "/static/brand-iso.png"
    assert branding["has_custom_logo"] is False


def test_smart_landing_lookup_by_slug_and_pin_with_autounlock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    client = TestClient(app)

    # Login as admin and create two projects manually: one with PIN 2026, one with PIN 9999
    assert client.post("/api/admin/login", json={"password": "initial-admin-200"}).status_code == 200

    r1 = client.post(
        "/api/admin/projects",
        data={
            "title": "Estudio Infantil Cinthia",
            "slug": "estudio-infantil-cinthia",
            "client_name": "Cinthia",
            "client_phone": "51987654321",
            "location": "Huancayo, Peru",
            "description": "Diseno interior infantil-juvenil",
            "access_pin": "2026",
            "show_budget": "false",
            "show_melamine": "false",
        },
        files=[
            ("model_glb", ("estudio.glb", b"glTF\x02\x00\x00\x00fakeglb", "model/gltf-binary")),
            ("renders", ("vista_dia.png", b"\x89PNG\r\n\x1a\nfakeday", "image/png")),
            ("plans", ("lamina_01.pdf", b"%PDF-1.4 fakepdf", "application/pdf")),
        ],
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["created"] is True
    assert body1["slug"] == "estudio-infantil-cinthia"
    assert body1["has_3d_model"] is True
    assert body1["renders_count"] == 1
    assert body1["plans_count"] == 1

    # Use a fresh unauthenticated client to test landing lookup by PIN "2026"
    guest = TestClient(app)
    locked_check = guest.get("/api/p/estudio-infantil-cinthia/data").json()
    assert locked_check["locked"] is True

    lookup = guest.post("/api/lookup-project", json={"query": "2026"})
    assert lookup.status_code == 200
    lj = lookup.json()
    assert lj["found"] is True
    assert lj["matched_by"] == "pin"
    assert lj["slug"] == "estudio-infantil-cinthia"
    assert lj["unlocked"] is True
    assert lj["redirect_url"] == "/p/estudio-infantil-cinthia"

    # Because lookup auto-set the client cookie, project data is now unlocked immediately!
    unlocked_check = guest.get("/api/p/estudio-infantil-cinthia/data").json()
    assert unlocked_check["locked"] is False
    assert unlocked_check["title"] == "Estudio Infantil Cinthia"

    # Direct slug match also works
    slug_lookup = guest.post("/api/lookup-project", json={"query": "estudio-infantil-cinthia"})
    assert slug_lookup.status_code == 200
    assert slug_lookup.json()["matched_by"] == "slug"

    # Unknown query returns 404
    bad_lookup = guest.post("/api/lookup-project", json={"query": "no-existe-1234"})
    assert bad_lookup.status_code == 404

    # Create a second project sharing PIN "2026" -> returns pin_multiple picker
    r2 = client.post(
        "/api/admin/projects",
        data={
            "title": "Sala Familiar 2026",
            "slug": "sala-familiar-2026",
            "client_name": "Cinthia",
            "access_pin": "2026",
        },
    )
    assert r2.status_code == 200
    multi = TestClient(app).post("/api/lookup-project", json={"query": "2026"})
    assert multi.status_code == 200
    mj = multi.json()
    assert mj["matched_by"] == "pin_multiple"
    assert len(mj["matches"]) == 2


def test_web_edits_preserved_when_republishing_from_pc_and_glb_replace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    client = TestClient(app)

    # 1. Initial publish from PC (MCP)
    manifest_v1 = {
        "slug": "sala-japandi",
        "title": "Sala Japandi Inicial",
        "client_name": "Cliente Inicial",
        "location": "Lima",
        "description": "Version 1 desde PC",
    }
    p1 = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer test-pub-token-200"},
        data={"manifest_json": json.dumps(manifest_v1)},
        files=[
            ("renders", ("cam1_dia.png", b"\x89PNG\r\n\x1a\ndia1", "image/png")),
            ("renders", ("cam1_noche.png", b"\x89PNG\r\n\x1a\nnoche1", "image/png")),
        ],
    )
    assert p1.status_code == 200

    # 2. Admin edits title, client_phone, and explicit Day/Night scene pairing in /admin
    assert client.post("/api/admin/login", json={"password": "initial-admin-200"}).status_code == 200
    upd = client.patch(
        "/api/admin/projects/sala-japandi",
        json={
            "title": "Sala Japandi Premium (Editado Web)",
            "client_phone": "51999111222",
            "location": "Huancayo, Junin",
        },
    )
    assert upd.status_code == 200

    pair = client.put(
        "/api/admin/projects/sala-japandi/renders",
        json={
            "renders": [
                {"filename": "cam1_dia.png", "label": "Sala Vista Principal Dia", "scene": "Sala Principal", "mode": "day", "floor": "Piso 1"},
                {"filename": "cam1_noche.png", "label": "Sala Vista Principal Noche", "scene": "Sala Principal", "mode": "night", "floor": "Piso 1"},
            ]
        },
    )
    assert pair.status_code == 200

    # Replace 3D model directly from /admin
    m_up = client.post(
        "/api/admin/projects/sala-japandi/model",
        files=[("model_glb", ("sala_nuevo.glb", b"glTF\x02\x00\x00\x00replaced", "model/gltf-binary"))],
    )
    assert m_up.status_code == 200
    assert m_up.json()["model_glb"] == "/files/sala-japandi/model.glb"

    # 3. Republish from PC with same slug and OLD title/location -> Web edits MUST be preserved!
    manifest_v2 = {
        "slug": "sala-japandi",
        "title": "Sala Japandi Desde PC v2",
        "client_name": "Cliente PC v2",
        "location": "Lima Vieja",
        "description": "Descripcion actualizada desde PC",
    }
    p2 = client.post(
        "/api/publish",
        headers={"Authorization": "Bearer test-pub-token-200"},
        data={"manifest_json": json.dumps(manifest_v2)},
        files=[
            ("renders", ("cam1_dia.png", b"\x89PNG\r\n\x1a\ndia2", "image/png")),
            ("renders", ("cam1_noche.png", b"\x89PNG\r\n\x1a\nnoche2", "image/png")),
            ("renders", ("cam2_detalle.png", b"\x89PNG\r\n\x1a\ndetalle2", "image/png")),
        ],
    )
    assert p2.status_code == 200
    assert p2.json()["preserved_web_edits"] is True
    assert p2.json()["renders_count"] == 3

    # Verify in client data + admin overview
    proj_data = client.get("/api/p/sala-japandi/data").json()
    assert proj_data["title"] == "Sala Japandi Premium (Editado Web)"
    assert proj_data["location"] == "Huancayo, Junin"
    assert proj_data["client_name"] == "Cliente PC v2"  # NOT edited on web, so PC update applied!
    assert proj_data["description"] == "Descripcion actualizada desde PC"

    # Render Day/Night scene metadata edited on web was preserved for matching filenames!
    renders_by_fn = {r["filename"]: r for r in proj_data["manifest"]["renders"]}
    assert renders_by_fn["cam1_dia.png"]["scene"] == "Sala Principal"
    assert renders_by_fn["cam1_dia.png"]["mode"] == "day"
    assert renders_by_fn["cam1_noche.png"]["scene"] == "Sala Principal"
    assert renders_by_fn["cam1_noche.png"]["mode"] == "night"
    assert "cam2_detalle.png" in renders_by_fn

    overview = client.get("/api/admin/overview").json()
    proj_row = next(p for p in overview["projects"] if p["slug"] == "sala-japandi")
    assert proj_row["client_phone"] == "51999111222"


def test_admin_account_profile_password_change_and_logout_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    admin_a = TestClient(app)
    admin_b = TestClient(app)

    assert admin_a.post("/api/admin/login", json={"password": "initial-admin-200"}).status_code == 200
    assert admin_b.post("/api/admin/login", json={"password": "initial-admin-200"}).status_code == 200

    # Update profile
    prof = admin_a.put("/api/admin/account/profile", json={"admin_name": "Arq. Diego Arturo", "admin_email": "diego@estudio.pe"})
    assert prof.status_code == 200
    assert prof.json()["admin_name"] == "Arq. Diego Arturo"

    # Wrong current password rejected
    bad_pw = admin_a.put("/api/admin/account/password", json={"current_password": "wrong", "new_password": "new-secret-2026"})
    assert bad_pw.status_code == 403

    # Short password rejected
    short_pw = admin_a.put("/api/admin/account/password", json={"current_password": "initial-admin-200", "new_password": "123"})
    assert short_pw.status_code == 400

    # Valid password change succeeds, keeps admin_a authenticated with fresh cookie, invalidates admin_b!
    ok_pw = admin_a.put("/api/admin/account/password", json={"current_password": "initial-admin-200", "new_password": "new-secret-2026"})
    assert ok_pw.status_code == 200
    assert ok_pw.json()["has_custom_password"] is True

    assert admin_a.get("/api/admin/overview").status_code == 200
    assert admin_b.get("/api/admin/overview").status_code == 401

    # Old password fails login, new password succeeds
    fresh = TestClient(app)
    assert fresh.post("/api/admin/login", json={"password": "initial-admin-200"}).status_code == 401
    assert fresh.post("/api/admin/login", json={"password": "new-secret-2026"}).status_code == 200

    # Logout all invalidates both admin_a and fresh
    lo = admin_a.post("/api/admin/account/logout-all")
    assert lo.status_code == 200
    assert admin_a.get("/api/admin/overview").status_code == 401
    assert fresh.get("/api/admin/overview").status_code == 401


def test_v200_static_assets_and_html_markers():
    static_dir = Path(__file__).resolve().parents[1] / "portal" / "app" / "static"
    for icon in ("favicon.ico", "favicon.png", "brand-iso.png", "apple-touch-icon.png"):
        assert (static_dir / icon).is_file(), f"Missing icon asset: {icon}"

    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    client_html = (static_dir / "client.html").read_text(encoding="utf-8")
    admin_html = (static_dir / "admin.html").read_text(encoding="utf-8")

    for page in (index_html, client_html, admin_html):
        assert "/static/favicon.png" in page
        assert "/static/apple-touch-icon.png" in page

    assert "/api/lookup-project" in index_html
    assert 'id="lookupMatches"' in index_html

    for needle in (
        'id="btnNewProject"',
        '<dialog id="createProjectModal"',
        'id="tabAccount"',
        'class="branding-grid"',
        'class="swatch-row"',
        'id="prevLogoLight"',
        'id="prevLogoDark"',
        'id="profileForm"',
        'id="passwordForm"',
        'id="btnLogoutAll"',
        'id="pmUploadModelForm"',
        'id="btnSendWaDirect"',
    ):
        assert needle in admin_html, f"Missing in admin.html: {needle}"
