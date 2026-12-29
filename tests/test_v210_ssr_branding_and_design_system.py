"""Tests for v2.1.0 SSR Branding Injection (zero legacy flash) & Spatial Glass Design System."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from interior_cad_mcp import __version__


def _load_portal_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "portal_data"))
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD", "test-admin-210")
    monkeypatch.setenv("PORTAL_PUBLISH_TOKEN", "test-pub-token-210")
    monkeypatch.setenv("PORTAL_SESSION_SECRET", "test-secret-210")

    repo_root = Path(__file__).resolve().parents[1]
    portal_dir = str(repo_root / "portal")
    if portal_dir not in sys.path:
        sys.path.insert(0, portal_dir)
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            del sys.modules[mod_name]
    mod = importlib.import_module("app.main")
    return mod.app


def test_ssr_branding_injection_eliminates_flash_and_escapes_html(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = _load_portal_app(tmp_path, monkeypatch)
    client = TestClient(app)

    assert client.get("/health").json()["version"] == __version__ == "2.1.0"

    assert client.post("/api/admin/login", json={"password": "test-admin-210"}).status_code == 200

    # Configure custom brand name, tagline, accent, and create a project
    r_brand = client.put(
        "/api/admin/branding",
        json={
            "studio_name": "ARKODE & ESTUDIO <3D>",
            "tagline": "Arquitectura Contemporanea",
            "accent_color": "#0F766E",
        },
    )
    assert r_brand.status_code == 200

    r_proj = client.post(
        "/api/admin/projects",
        data={"title": "Casa del Valle", "slug": "casa-del-valle", "access_pin": "2026"},
    )
    assert r_proj.status_code == 200

    for path in ("/", "/admin", "/p/casa-del-valle"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("cache-control", "")
        html_body = resp.text
        # Live brand is baked right into the first HTML byte, safely escaped
        assert "ARKODE &amp; ESTUDIO &lt;3D&gt;" in html_body
        assert "#0F766E" in html_body
        assert "ATELIER 3D STUDIO" not in html_body
        assert "brandMark" not in html_body
        assert "{{STUDIO_NAME}}" not in html_body
        assert "{{ASSET_VER}}" not in html_body

    # Client project page also injects real project title in <title>
    proj_html = client.get("/p/casa-del-valle").text
    assert "Casa del Valle" in proj_html


def test_v210_design_system_8pt_grid_typography_glass_ambient_and_fullscreen():
    static_dir = Path(__file__).resolve().parents[1] / "portal" / "app" / "static"

    # Zero legacy placeholders in static frontend files
    for fname in ("index.html", "client.html", "admin.html", "client.js", "admin.js"):
        txt = (static_dir / fname).read_text(encoding="utf-8")
        assert "ATELIER 3D STUDIO" not in txt, f"Legacy studio placeholder left in {fname}"
        assert "brandMark" not in txt, f"Legacy orange 3D brandMark left in {fname}"

    css = (static_dir / "studio.css").read_text(encoding="utf-8")
    for token in (
        "--sp-1: 8px;",
        "--sp-2: 16px;",
        "--sp-3: 24px;",
        "--sp-4: 32px;",
        "--sp-8: 64px;",
        "--text-display:",
        "--text-h1:",
        "--text-h2:",
        "--text-body:",
        "--glass-base:",
        "--glass-elevated:",
        "--glass-modal:",
        "--glass-rim:",
        "--ambient-warm:",
        "--ambient-cool:",
        "body::before",
        "body::after",
        "backdrop-filter:",
        "width: 100vw;",
        "height: 100dvh;",
        ".compare-box:fullscreen",
        ".pdf-stage:fullscreen",
    ):
        assert token in css, f"Missing v2.1.0 design token/rule in studio.css: {token}"

    client_html = (static_dir / "client.html").read_text(encoding="utf-8")
    for marker in (
        'id="loadingGate"',
        'window.__projDataPromise',
        'id="heroCover"',
        'id="btnCompareFullscreen"',
        'id="btnPdfFullscreen"',
        'id="pdfStage"',
    ):
        assert marker in client_html, f"Missing v2.1.0 marker in client.html: {marker}"
