"""FastAPI Backend for Interior CAD MCP Client 3D Showcase Portal & Admin Panel (v2.1.0)."""

from __future__ import annotations

import hmac
import html
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .auth import (
    get_admin_password,
    get_publish_token,
    hash_pin,
    sign_session,
    verify_pin,
    verify_publish_token,
    verify_session,
)
from .db import PortalDB

PORTAL_VERSION = "2.1.0"

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.environ.get("PORTAL_DATA_DIR", str(BASE_DIR.parent / "portal_data"))).resolve()
UPLOADS_DIR = DATA_DIR / "uploads"
BRAND_DIR = DATA_DIR / "brand"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
BRAND_DIR.mkdir(parents=True, exist_ok=True)

db = PortalDB(DATA_DIR / "portal.db")

app = FastAPI(title="Interior CAD 3D Studio Portal", version=PORTAL_VERSION, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

ADMIN_COOKIE = "icp_admin_sess"
CLIENT_COOKIE_PREFIX = "icp_proj_"


def _safe_slug(raw: str) -> str:
    clean = re.sub(r"[^a-z0-9\-]+", "-", raw.strip().lower()).strip("-")
    if not clean or len(clean) > 80:
        raise HTTPException(status_code=400, detail="Invalid project slug.")
    return clean


def _safe_filename(name: str, fallback: str = "file.bin") -> str:
    base = Path(name or fallback).name
    clean = re.sub(r"[^a-zA-Z0-9._\-]+", "_", base).strip("._")
    return clean or fallback


def _verify_admin_password(candidate: str) -> bool:
    acc = db.get_admin_account()
    stored_hash = acc.get("admin_password_hash") or ""
    if stored_hash:
        return verify_pin(candidate, stored_hash)
    return hmac.compare_digest(candidate.strip(), get_admin_password().strip())


def _is_admin(request: Request) -> bool:
    sess = verify_session(request.cookies.get(ADMIN_COOKIE))
    if not (sess and sess.get("role") == "admin"):
        return False
    acc = db.get_admin_account()
    return int(sess.get("sv", 1)) == int(acc.get("session_version", 1))


def _require_admin(request: Request) -> None:
    if not _is_admin(request):
        raise HTTPException(status_code=401, detail="Admin authentication required.")


def _client_has_access(request: Request, proj: dict[str, Any]) -> bool:
    if _is_admin(request):
        return True
    if not proj.get("access_pin_hash"):
        return True
    sess = verify_session(request.cookies.get(f"{CLIENT_COOKIE_PREFIX}{proj['slug']}"))
    return bool(sess and sess.get("slug") == proj["slug"])


def _branding_payload() -> dict[str, Any]:
    b = db.get_branding()
    custom_logo = f"/brand/{b['logo_filename']}" if b.get("logo_filename") else ""
    default_iso = "/static/brand-iso.png" if (STATIC_DIR / "brand-iso.png").exists() else ""
    return {
        "studio_name": b.get("studio_name", "ATELIER 3D STUDIO"),
        "tagline": b.get("tagline", "Arquitectura & Diseno Interior 3D"),
        "accent_color": b.get("accent_color", "#B57A22"),
        "whatsapp_number": b.get("whatsapp_number", ""),
        "logo_url": custom_logo or default_iso,
        "has_custom_logo": bool(custom_logo),
    }


def _masked_token(tok: str) -> str:
    clean = tok.strip()
    if len(clean) <= 8:
        return "********"
    return f"{clean[:4]}••••••••{clean[-4:]}"


def _safe_hex_color(raw: str | None, fallback: str = "#B57A22") -> str:
    val = (raw or "").strip()
    return val if re.fullmatch(r"#[0-9a-fA-F]{6}", val) else fallback


def _render_branded_html(filename: str, page_title: str | None = None) -> HTMLResponse:
    """Serve HTML with live SQLite studio branding pre-injected so zero legacy placeholders flash."""
    b = _branding_payload()
    studio_name = html.escape(str(b.get("studio_name") or "Estudio 3D"), quote=True)
    tagline = html.escape(str(b.get("tagline") or ""), quote=True)
    logo_url = html.escape(str(b.get("logo_url") or "/static/brand-iso.png"), quote=True)
    accent = _safe_hex_color(str(b.get("accent_color") or "#B57A22"))
    title_text = html.escape(page_title or studio_name, quote=True)

    raw_html = (STATIC_DIR / filename).read_text(encoding="utf-8")
    rendered = (
        raw_html.replace("{{STUDIO_NAME}}", studio_name)
        .replace("{{STUDIO_TAGLINE}}", tagline)
        .replace("{{STUDIO_LOGO_URL}}", logo_url)
        .replace("{{STUDIO_ACCENT}}", accent)
        .replace("{{PAGE_TITLE}}", title_text)
        .replace("{{ASSET_VER}}", PORTAL_VERSION)
    )
    return HTMLResponse(
        content=rendered,
        headers={"Cache-Control": "no-store, max-age=0"},
    )


# =============================================================================
# HEALTH, FAVICON & PAGES
# =============================================================================


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": PORTAL_VERSION}


@app.get("/favicon.ico")
def favicon() -> FileResponse:
    ico = STATIC_DIR / "favicon.ico"
    if ico.exists():
        return FileResponse(ico, media_type="image/x-icon")
    raise HTTPException(status_code=404, detail="Favicon not found.")


@app.get("/", response_class=HTMLResponse)
def landing_page() -> HTMLResponse:
    b = _branding_payload()
    return _render_branded_html("index.html", page_title=f"{b.get('studio_name') or 'Portal 3D'} — Proyectos")


@app.get("/admin", response_class=HTMLResponse)
def admin_page() -> HTMLResponse:
    b = _branding_payload()
    return _render_branded_html("admin.html", page_title=f"Panel Admin — {b.get('studio_name') or 'Portal 3D'}")


@app.get("/p/{slug}", response_class=HTMLResponse)
def client_project_page(slug: str) -> HTMLResponse:
    s = _safe_slug(slug)
    b = _branding_payload()
    proj = db.get_project(s)
    studio = str(b.get("studio_name") or "Portal 3D")
    page_title = f"{proj['title']} — {studio}" if proj and proj.get("is_active") else f"Presentacion 3D — {studio}"
    return _render_branded_html("client.html", page_title=page_title)


@app.get("/api/branding")
def public_branding() -> dict[str, Any]:
    return _branding_payload()


@app.get("/brand/{filename}")
def serve_brand_asset(filename: str) -> FileResponse:
    safe = _safe_filename(filename)
    path = (BRAND_DIR / safe).resolve()
    if not path.exists() or path.parent != BRAND_DIR:
        raise HTTPException(status_code=404, detail="Brand asset not found.")
    return FileResponse(path)


# =============================================================================
# SMART LANDING LOOKUP (Accepts Project Slug OR Access PIN!)
# =============================================================================


class ProjectLookupRequest(BaseModel):
    query: str


@app.post("/api/lookup-project")
def lookup_project_by_slug_or_pin(body: ProjectLookupRequest) -> JSONResponse:
    """Resolve a project from the landing page using EITHER its slug code OR its access PIN."""
    raw = body.query.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Ingresa el codigo o clave de tu proyecto.")

    # 1. Try direct slug match
    slug_candidate = re.sub(r"[^a-z0-9\-]+", "-", raw.lower()).strip("-")
    if slug_candidate:
        proj = db.get_project(slug_candidate)
        if proj and proj.get("is_active"):
            return JSONResponse(
                {
                    "found": True,
                    "matched_by": "slug",
                    "slug": slug_candidate,
                    "title": proj["title"],
                    "redirect_url": f"/p/{slug_candidate}",
                }
            )

    # 2. Try matching against active projects protected by this PIN
    pin_matches: list[dict[str, Any]] = []
    for p in db.list_active_projects_for_lookup():
        h = p.get("access_pin_hash") or ""
        if h and verify_pin(raw, h):
            pin_matches.append(p)

    if len(pin_matches) == 1:
        p = pin_matches[0]
        s = p["slug"]
        resp = JSONResponse(
            {
                "found": True,
                "matched_by": "pin",
                "slug": s,
                "title": p["title"],
                "unlocked": True,
                "redirect_url": f"/p/{s}",
            }
        )
        resp.set_cookie(
            key=f"{CLIENT_COOKIE_PREFIX}{s}",
            value=sign_session({"slug": s}, ttl_sec=86400 * 14),
            httponly=True,
            samesite="lax",
            max_age=86400 * 14,
        )
        return resp

    if len(pin_matches) > 1:
        resp = JSONResponse(
            {
                "found": True,
                "matched_by": "pin_multiple",
                "matches": [
                    {"slug": m["slug"], "title": m["title"], "client_name": m["client_name"], "url": f"/p/{m['slug']}"}
                    for m in pin_matches
                ],
            }
        )
        for m in pin_matches:
            s = m["slug"]
            resp.set_cookie(
                key=f"{CLIENT_COOKIE_PREFIX}{s}",
                value=sign_session({"slug": s}, ttl_sec=86400 * 14),
                httponly=True,
                samesite="lax",
                max_age=86400 * 14,
            )
        return resp

    raise HTTPException(
        status_code=404,
        detail="No encontramos ningun proyecto activo con ese codigo o clave. Verifica el enlace enviado por el estudio.",
    )


# =============================================================================
# CLIENT PROJECT API & PROTECTED FILE SERVING
# =============================================================================


class PinUnlockRequest(BaseModel):
    pin: str


class ClientFeedbackRequest(BaseModel):
    author_name: str
    section: str = "General"
    message: str = ""
    approval_status: str | None = None


@app.post("/api/p/{slug}/unlock")
def unlock_project(slug: str, body: PinUnlockRequest) -> JSONResponse:
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj or not proj["is_active"]:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    if not verify_pin(body.pin, proj["access_pin_hash"]):
        raise HTTPException(status_code=403, detail="PIN incorrecto.")
    resp = JSONResponse({"unlocked": True})
    resp.set_cookie(
        key=f"{CLIENT_COOKIE_PREFIX}{s}",
        value=sign_session({"slug": s}, ttl_sec=86400 * 14),
        httponly=True,
        samesite="lax",
        max_age=86400 * 14,
    )
    return resp


@app.get("/api/p/{slug}/data")
def get_client_project_data(slug: str, request: Request) -> dict[str, Any]:
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj or (not proj["is_active"] and not _is_admin(request)):
        raise HTTPException(status_code=404, detail="Proyecto no disponible o desactivado.")

    branding = _branding_payload()
    if not _client_has_access(request, proj):
        return {
            "locked": True,
            "slug": s,
            "title": proj["title"],
            "client_name": proj["client_name"],
            "branding": branding,
        }

    manifest = dict(proj.get("manifest") or {})
    show_budget = bool(proj["show_budget"])
    show_melamine = bool(proj["show_melamine"])
    if not show_budget:
        manifest.pop("budget", None)
    if not show_melamine:
        manifest.pop("melamine", None)

    return {
        "locked": False,
        "slug": s,
        "title": proj["title"],
        "client_name": proj["client_name"],
        "location": proj["location"],
        "description": proj["description"],
        "is_active": bool(proj["is_active"]),
        "show_budget": show_budget,
        "show_melamine": show_melamine,
        "approval_status": proj["approval_status"],
        "updated_at": proj["updated_at"],
        "branding": branding,
        "manifest": manifest,
        "comments": db.list_comments(s),
    }


@app.post("/api/p/{slug}/feedback")
def submit_client_feedback(slug: str, body: ClientFeedbackRequest, request: Request) -> dict[str, Any]:
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj or not proj["is_active"]:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    if not _client_has_access(request, proj):
        raise HTTPException(status_code=403, detail="Acceso protegido por PIN.")

    created_comment = None
    if body.message.strip():
        author = body.author_name.strip() or proj["client_name"] or "Cliente"
        created_comment = db.add_comment(s, author, body.section, body.message)

    new_status = proj["approval_status"]
    if body.approval_status in ("approved", "changes_requested"):
        db.update_project_flags(s, {"approval_status": body.approval_status}, mark_web_overrides=False)
        new_status = body.approval_status

    return {"ok": True, "approval_status": new_status, "comment": created_comment}


@app.get("/files/{slug}/{subpath:path}")
def serve_project_file(slug: str, subpath: str, request: Request) -> FileResponse:
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj or (not proj["is_active"] and not _is_admin(request)):
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    if not _client_has_access(request, proj):
        raise HTTPException(status_code=403, detail="Acceso protegido por PIN.")

    proj_root = (UPLOADS_DIR / s).resolve()
    target = (proj_root / subpath).resolve()
    if not str(target).startswith(str(proj_root) + os.sep) or not target.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado.")

    if target.parent.name == "melamine" and not proj["show_melamine"] and not _is_admin(request):
        raise HTTPException(status_code=403, detail="Seccion no habilitada.")

    return FileResponse(target)


# =============================================================================
# PUBLISH API (Called by Antigravity `interior-cad-mcp` via Bearer Token)
# =============================================================================


@app.post("/api/publish")
async def publish_project(
    authorization: str | None = Header(default=None),
    manifest_json: str = Form(...),
    model_glb: UploadFile | None = File(default=None),
    renders: list[UploadFile] = File(default=[]),
    plans: list[UploadFile] = File(default=[]),
    melamine_diagram: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    if not verify_publish_token(authorization):
        raise HTTPException(status_code=401, detail="Invalid or missing Bearer publish token.")

    try:
        meta = json.loads(manifest_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid manifest_json: {exc}") from exc

    slug = _safe_slug(str(meta.get("slug") or meta.get("title") or "proyecto"))
    title = str(meta.get("title") or slug).strip()[:120]
    client_name = str(meta.get("client_name") or "").strip()[:100]
    client_phone = meta.get("client_phone")
    location = str(meta.get("location") or "").strip()[:120]
    description = str(meta.get("description") or "").strip()[:1000]
    overwrite_web_edits = bool(meta.get("overwrite_web_edits", False))

    proj_dir = (UPLOADS_DIR / slug).resolve()
    for sub in ("renders", "plans", "melamine"):
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)

    existing = db.get_project(slug)
    old_manifest = (existing or {}).get("manifest") or {}

    manifest: dict[str, Any] = {
        "cameras": meta.get("cameras") or old_manifest.get("cameras") or [],
        "section_planes": meta.get("section_planes") if meta.get("section_planes") is not None else (old_manifest.get("section_planes") or []),
        "floors": meta.get("floors") if meta.get("floors") is not None else (old_manifest.get("floors") or []),
        "rooms": meta.get("rooms") if meta.get("rooms") is not None else (old_manifest.get("rooms") or []),
        "boq_summary": meta.get("boq_summary") or old_manifest.get("boq_summary") or {},
        "budget": meta.get("budget") if meta.get("budget") is not None else old_manifest.get("budget"),
        "melamine": meta.get("melamine") if meta.get("melamine") is not None else old_manifest.get("melamine"),
        "model_glb": old_manifest.get("model_glb"),
        "renders": old_manifest.get("renders") or [],
        "plans": old_manifest.get("plans") or [],
    }

    if model_glb and model_glb.filename:
        dst = proj_dir / "model.glb"
        with dst.open("wb") as f:
            shutil.copyfileobj(model_glb.file, f)
        manifest["model_glb"] = f"/files/{slug}/model.glb"

    if renders:
        saved_renders = []
        render_labels = meta.get("render_labels") or []
        render_scenes = meta.get("render_scenes") or []
        render_modes = meta.get("render_modes") or []
        render_floors = meta.get("render_floors") or []
        render_rooms = meta.get("render_rooms") or []
        for idx, rf in enumerate(renders):
            if not rf.filename:
                continue
            fname = _safe_filename(rf.filename, f"render_{idx + 1}.png")
            dst = proj_dir / "renders" / fname
            with dst.open("wb") as f:
                shutil.copyfileobj(rf.file, f)
            lbl = render_labels[idx] if idx < len(render_labels) else Path(fname).stem.replace("_", " ").title()
            entry: dict[str, Any] = {"label": lbl, "filename": fname, "url": f"/files/{slug}/renders/{fname}"}
            if idx < len(render_scenes) and render_scenes[idx]:
                entry["scene"] = str(render_scenes[idx]).strip()
            if idx < len(render_modes) and render_modes[idx]:
                entry["mode"] = str(render_modes[idx]).strip().lower()
            if idx < len(render_floors) and render_floors[idx]:
                entry["floor"] = str(render_floors[idx]).strip()
            if idx < len(render_rooms) and render_rooms[idx]:
                entry["room"] = str(render_rooms[idx]).strip()
            saved_renders.append(entry)
        manifest["renders"] = saved_renders

    if plans:
        saved_plans = []
        plan_labels = meta.get("plan_labels") or []
        plan_floors = meta.get("plan_floors") or []
        for idx, pf in enumerate(plans):
            if not pf.filename:
                continue
            fname = _safe_filename(pf.filename, f"plano_{idx + 1}.pdf")
            dst = proj_dir / "plans" / fname
            with dst.open("wb") as f:
                shutil.copyfileobj(pf.file, f)
            lbl = plan_labels[idx] if idx < len(plan_labels) else Path(fname).stem.replace("_", " ").upper()
            p_entry: dict[str, Any] = {"label": lbl, "filename": fname, "url": f"/files/{slug}/plans/{fname}"}
            if idx < len(plan_floors) and plan_floors[idx]:
                p_entry["floor"] = str(plan_floors[idx]).strip()
            saved_plans.append(p_entry)
        manifest["plans"] = saved_plans

    if melamine_diagram and melamine_diagram.filename:
        fname = _safe_filename(melamine_diagram.filename, "plan_corte_melamina.png")
        dst = proj_dir / "melamine" / fname
        with dst.open("wb") as f:
            shutil.copyfileobj(melamine_diagram.file, f)
        mel_obj = dict(manifest.get("melamine") or {})
        mel_obj["diagram_url"] = f"/files/{slug}/melamine/{fname}"
        manifest["melamine"] = mel_obj

    pin_raw = meta.get("access_pin")
    pin_hash = None if pin_raw is None else (hash_pin(str(pin_raw)) if str(pin_raw).strip() else "")
    show_budget = meta.get("show_budget")
    show_melamine = meta.get("show_melamine")

    saved = db.upsert_project(
        slug=slug,
        title=title,
        client_name=client_name,
        client_phone=str(client_phone) if client_phone is not None else None,
        location=location,
        description=description,
        manifest=manifest,
        access_pin_hash=pin_hash,
        show_budget=show_budget,
        show_melamine=show_melamine,
        overwrite_web_edits=overwrite_web_edits,
    )

    return {
        "published": True,
        "slug": slug,
        "client_path": f"/p/{slug}",
        "admin_path": "/admin",
        "has_pin": bool(saved["access_pin_hash"]),
        "show_budget": bool(saved["show_budget"]),
        "show_melamine": bool(saved["show_melamine"]),
        "preserved_web_edits": bool(saved.get("web_overrides")) and not overwrite_web_edits,
        "has_3d_model": bool(manifest.get("model_glb")),
        "renders_count": len(manifest.get("renders") or []),
        "plans_count": len(manifest.get("plans") or []),
    }


# =============================================================================
# ADMIN PANEL API
# =============================================================================


class AdminLoginRequest(BaseModel):
    password: str


class ProjectUpdateRequest(BaseModel):
    title: str | None = None
    client_name: str | None = None
    client_phone: str | None = None
    location: str | None = None
    description: str | None = None
    is_active: bool | None = None
    show_budget: bool | None = None
    show_melamine: bool | None = None
    access_pin: str | None = None
    approval_status: str | None = None


class BrandingUpdateRequest(BaseModel):
    studio_name: str | None = None
    tagline: str | None = None
    accent_color: str | None = None
    whatsapp_number: str | None = None


class AdminProfileRequest(BaseModel):
    admin_name: str
    admin_email: str = ""


class AdminPasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/admin/login")
def admin_login(body: AdminLoginRequest) -> JSONResponse:
    if not _verify_admin_password(body.password):
        raise HTTPException(status_code=401, detail="Contrasena incorrecta.")
    acc = db.get_admin_account()
    resp = JSONResponse({"authenticated": True})
    resp.set_cookie(
        key=ADMIN_COOKIE,
        value=sign_session({"role": "admin", "sv": acc["session_version"]}, ttl_sec=86400 * 7),
        httponly=True,
        samesite="lax",
        max_age=86400 * 7,
    )
    return resp


@app.post("/api/admin/logout")
def admin_logout() -> JSONResponse:
    resp = JSONResponse({"authenticated": False})
    resp.delete_cookie(ADMIN_COOKIE)
    return resp


@app.get("/api/admin/overview")
def admin_overview(request: Request) -> dict[str, Any]:
    _require_admin(request)
    acc = db.get_admin_account()
    return {
        "branding": _branding_payload(),
        "account": {
            "admin_name": acc["admin_name"],
            "admin_email": acc["admin_email"],
            "has_custom_password": acc["has_custom_password"],
            "publish_token_preview": _masked_token(get_publish_token()),
            "portal_version": PORTAL_VERSION,
        },
        "projects": db.list_projects(),
        "comments": db.list_comments(),
    }


@app.put("/api/admin/account/profile")
def admin_update_profile(body: AdminProfileRequest, request: Request) -> dict[str, Any]:
    _require_admin(request)
    acc = db.update_admin_account(admin_name=body.admin_name, admin_email=body.admin_email)
    return {
        "ok": True,
        "admin_name": acc["admin_name"],
        "admin_email": acc["admin_email"],
        "has_custom_password": acc["has_custom_password"],
    }


@app.put("/api/admin/account/password")
def admin_change_password(body: AdminPasswordChangeRequest, request: Request) -> JSONResponse:
    _require_admin(request)
    if not _verify_admin_password(body.current_password):
        raise HTTPException(status_code=403, detail="La contrasena actual es incorrecta.")
    new_pw = body.new_password.strip()
    if len(new_pw) < 6:
        raise HTTPException(status_code=400, detail="La nueva contrasena debe tener al menos 6 caracteres.")
    acc = db.update_admin_account(admin_password_hash=hash_pin(new_pw), bump_session_version=True)
    resp = JSONResponse({"ok": True, "has_custom_password": True})
    resp.set_cookie(
        key=ADMIN_COOKIE,
        value=sign_session({"role": "admin", "sv": acc["session_version"]}, ttl_sec=86400 * 7),
        httponly=True,
        samesite="lax",
        max_age=86400 * 7,
    )
    return resp


@app.post("/api/admin/account/logout-all")
def admin_logout_all(request: Request) -> JSONResponse:
    _require_admin(request)
    db.update_admin_account(bump_session_version=True)
    resp = JSONResponse({"ok": True, "authenticated": False})
    resp.delete_cookie(ADMIN_COOKIE)
    return resp


@app.post("/api/admin/projects")
async def admin_create_project_manual(
    request: Request,
    title: str = Form(...),
    slug: str = Form(default=""),
    client_name: str = Form(default=""),
    client_phone: str = Form(default=""),
    location: str = Form(default=""),
    description: str = Form(default=""),
    access_pin: str = Form(default=""),
    show_budget: bool = Form(default=False),
    show_melamine: bool = Form(default=False),
    model_glb: UploadFile | None = File(default=None),
    renders: list[UploadFile] = File(default=[]),
    plans: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """Create a new project manually directly from /admin (with optional .glb, renders, and PDFs)."""
    _require_admin(request)
    clean_title = title.strip()[:120]
    if not clean_title:
        raise HTTPException(status_code=400, detail="El titulo del proyecto es obligatorio.")

    s = _safe_slug(slug or clean_title)
    if db.get_project(s):
        raise HTTPException(status_code=409, detail=f"Ya existe un proyecto con el codigo '{s}'. Usa otro codigo o edita el existente.")

    proj_dir = (UPLOADS_DIR / s).resolve()
    for sub in ("renders", "plans", "melamine"):
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)

    manifest: dict[str, Any] = {
        "cameras": [],
        "section_planes": [],
        "floors": [],
        "rooms": [],
        "boq_summary": {},
        "model_glb": None,
        "renders": [],
        "plans": [],
    }

    if model_glb and model_glb.filename:
        if Path(model_glb.filename).suffix.lower() not in (".glb", ".gltf"):
            raise HTTPException(status_code=400, detail="El modelo 3D debe ser formato .glb.")
        dst = proj_dir / "model.glb"
        with dst.open("wb") as f:
            shutil.copyfileobj(model_glb.file, f)
        manifest["model_glb"] = f"/files/{s}/model.glb"

    saved_renders: list[dict[str, Any]] = []
    for idx, rf in enumerate(renders):
        if not rf.filename:
            continue
        ext = Path(rf.filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail=f"Formato de render no valido: {ext}")
        fname = _safe_filename(rf.filename, f"render_{idx + 1}{ext}")
        dst = proj_dir / "renders" / fname
        with dst.open("wb") as f:
            shutil.copyfileobj(rf.file, f)
        saved_renders.append(
            {
                "label": Path(rf.filename).stem.replace("_", " ").replace("-", " ").strip().title()[:100] or fname,
                "filename": fname,
                "url": f"/files/{s}/renders/{fname}",
            }
        )
    manifest["renders"] = saved_renders

    saved_plans: list[dict[str, Any]] = []
    for idx, pf in enumerate(plans):
        if not pf.filename:
            continue
        if Path(pf.filename).suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail="Los planos deben ser archivos PDF.")
        fname = _safe_filename(pf.filename, f"plano_{idx + 1}.pdf")
        dst = proj_dir / "plans" / fname
        with dst.open("wb") as f:
            shutil.copyfileobj(pf.file, f)
        saved_plans.append(
            {
                "label": Path(pf.filename).stem.replace("_", " ").replace("-", " ").strip().upper()[:100] or fname,
                "filename": fname,
                "url": f"/files/{s}/plans/{fname}",
            }
        )
    manifest["plans"] = saved_plans

    pin_hash = hash_pin(access_pin) if access_pin.strip() else ""
    db.upsert_project(
        slug=s,
        title=clean_title,
        client_name=client_name.strip()[:100],
        client_phone=client_phone.strip()[:30],
        location=location.strip()[:120],
        description=description.strip()[:1000],
        manifest=manifest,
        access_pin_hash=pin_hash,
        show_budget=show_budget,
        show_melamine=show_melamine,
    )
    return {
        "created": True,
        "slug": s,
        "client_path": f"/p/{s}",
        "has_3d_model": bool(manifest["model_glb"]),
        "renders_count": len(saved_renders),
        "plans_count": len(saved_plans),
    }


@app.post("/api/admin/projects/{slug}/model")
async def admin_upload_project_model(
    slug: str,
    request: Request,
    model_glb: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload or replace the 3D .glb model of an existing project directly from /admin."""
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    if not model_glb.filename or Path(model_glb.filename).suffix.lower() not in (".glb", ".gltf"):
        raise HTTPException(status_code=400, detail="El modelo 3D debe ser formato .glb.")
    proj_dir = (UPLOADS_DIR / s).resolve()
    proj_dir.mkdir(parents=True, exist_ok=True)
    dst = proj_dir / "model.glb"
    with dst.open("wb") as f:
        shutil.copyfileobj(model_glb.file, f)
    manifest = dict(proj.get("manifest") or {})
    manifest["model_glb"] = f"/files/{s}/model.glb"
    db.update_project_manifest(s, manifest)
    return {"ok": True, "slug": s, "model_glb": manifest["model_glb"]}


@app.patch("/api/admin/projects/{slug}")
def admin_update_project(slug: str, body: ProjectUpdateRequest, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    if not db.get_project(s):
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    updates: dict[str, Any] = {}
    for k in ("title", "client_name", "client_phone", "location", "description", "approval_status"):
        val = getattr(body, k)
        if val is not None:
            updates[k] = val
    for bkey in ("is_active", "show_budget", "show_melamine"):
        val = getattr(body, bkey)
        if val is not None:
            updates[bkey] = int(bool(val))
    if body.access_pin is not None:
        updates["access_pin_hash"] = hash_pin(body.access_pin) if body.access_pin.strip() else ""

    updated = db.update_project_flags(s, updates, mark_web_overrides=True)
    return {
        "ok": True,
        "slug": s,
        "is_active": bool(updated["is_active"]),
        "show_budget": bool(updated["show_budget"]),
        "show_melamine": bool(updated["show_melamine"]),
        "has_pin": bool(updated["access_pin_hash"]),
    }


@app.delete("/api/admin/projects/{slug}")
def admin_delete_project(slug: str, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    deleted = db.delete_project(s)
    if not deleted:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    proj_dir = (UPLOADS_DIR / s).resolve()
    if proj_dir.exists() and proj_dir.parent == UPLOADS_DIR:
        shutil.rmtree(proj_dir, ignore_errors=True)
    return {"deleted": True, "slug": s}


@app.patch("/api/admin/comments/{comment_id}/resolve")
def admin_resolve_comment(comment_id: int, request: Request, resolved: bool = True) -> dict[str, Any]:
    _require_admin(request)
    ok = db.set_comment_resolved(comment_id, resolved)
    if not ok:
        raise HTTPException(status_code=404, detail="Comentario no encontrado.")
    return {"ok": True, "id": comment_id, "resolved": resolved}


@app.put("/api/admin/branding")
def admin_update_branding(body: BrandingUpdateRequest, request: Request) -> dict[str, Any]:
    _require_admin(request)
    db.update_branding(
        studio_name=body.studio_name,
        tagline=body.tagline,
        accent_color=body.accent_color,
        whatsapp_number=body.whatsapp_number,
    )
    return _branding_payload()


@app.post("/api/admin/branding/logo")
async def admin_upload_logo(request: Request, logo: UploadFile = File(...)) -> dict[str, Any]:
    _require_admin(request)
    if not logo.filename:
        raise HTTPException(status_code=400, detail="Archivo de logo vacio.")
    ext = Path(logo.filename).suffix.lower()
    if ext not in (".png", ".svg", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="Formato de logo invalido (usa PNG, SVG, JPG o WEBP).")
    fname = f"studio_logo{ext}"
    dst = BRAND_DIR / fname
    with dst.open("wb") as f:
        shutil.copyfileobj(logo.file, f)
    db.update_branding(logo_filename=fname)
    return _branding_payload()


# --- Admin Render & Plan Asset Management ---


class RenderMetaItem(BaseModel):
    filename: str
    label: str | None = None
    scene: str | None = None
    mode: str | None = None
    floor: str | None = None
    room: str | None = None


class AdminRendersUpdateRequest(BaseModel):
    renders: list[RenderMetaItem]


@app.put("/api/admin/projects/{slug}/renders")
def admin_update_project_renders(slug: str, body: AdminRendersUpdateRequest, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    manifest = dict(proj.get("manifest") or {})
    existing_by_fn = {str(r.get("filename")): r for r in (manifest.get("renders") or []) if r.get("filename")}
    updated_renders: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in body.renders:
        fn = _safe_filename(item.filename)
        if fn in seen or fn not in existing_by_fn:
            continue
        seen.add(fn)
        base = dict(existing_by_fn[fn])
        if item.label is not None:
            base["label"] = item.label.strip()[:120] or base.get("label") or Path(fn).stem
        if item.scene is not None:
            sc = item.scene.strip()[:80]
            if sc:
                base["scene"] = sc
            else:
                base.pop("scene", None)
        if item.mode is not None:
            md = item.mode.strip().lower()
            if md in ("day", "night", "other"):
                base["mode"] = md
            else:
                base.pop("mode", None)
        if item.floor is not None:
            fl = item.floor.strip()[:60]
            if fl:
                base["floor"] = fl
            else:
                base.pop("floor", None)
        if item.room is not None:
            rm = item.room.strip()[:80]
            if rm:
                base["room"] = rm
            else:
                base.pop("room", None)
        updated_renders.append(base)

    for fn, base in existing_by_fn.items():
        if fn not in seen:
            updated_renders.append(base)

    manifest["renders"] = updated_renders
    db.update_project_manifest(s, manifest, mark_renders_override=True)
    return {"ok": True, "slug": s, "renders": updated_renders}


@app.post("/api/admin/projects/{slug}/renders")
async def admin_upload_project_renders(
    slug: str,
    request: Request,
    files: list[UploadFile] = File(...),
    scene: str = Form(default=""),
    mode: str = Form(default=""),
    floor: str = Form(default=""),
    room: str = Form(default=""),
) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    renders_dir = (UPLOADS_DIR / s / "renders").resolve()
    renders_dir.mkdir(parents=True, exist_ok=True)
    manifest = dict(proj.get("manifest") or {})
    renders_list = list(manifest.get("renders") or [])
    existing_fns = {str(r.get("filename")) for r in renders_list}

    added: list[dict[str, Any]] = []
    for idx, rf in enumerate(files):
        if not rf.filename:
            continue
        ext = Path(rf.filename).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail=f"Formato no permitido: {ext}")
        fname = _safe_filename(rf.filename, f"render_{len(renders_list) + idx + 1}{ext}")
        stem = Path(fname).stem
        suffix = Path(fname).suffix
        c = 1
        while fname in existing_fns:
            fname = f"{stem}_{c}{suffix}"
            c += 1
        dst = (renders_dir / fname).resolve()
        if dst.parent != renders_dir:
            raise HTTPException(status_code=400, detail="Nombre de archivo invalido.")
        with dst.open("wb") as f:
            shutil.copyfileobj(rf.file, f)

        entry: dict[str, Any] = {
            "label": Path(rf.filename).stem.replace("_", " ").replace("-", " ").strip().title()[:100] or fname,
            "filename": fname,
            "url": f"/files/{s}/renders/{fname}",
        }
        if scene.strip():
            entry["scene"] = scene.strip()[:80]
        if mode.strip().lower() in ("day", "night", "other"):
            entry["mode"] = mode.strip().lower()
        if floor.strip():
            entry["floor"] = floor.strip()[:60]
        if room.strip():
            entry["room"] = room.strip()[:80]
        renders_list.append(entry)
        existing_fns.add(fname)
        added.append(entry)

    manifest["renders"] = renders_list
    db.update_project_manifest(s, manifest, mark_renders_override=True)
    return {"ok": True, "slug": s, "added": added, "renders": renders_list}


@app.delete("/api/admin/projects/{slug}/renders/{filename}")
def admin_delete_project_render(slug: str, filename: str, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    fn = _safe_filename(filename)
    manifest = dict(proj.get("manifest") or {})
    old_renders = list(manifest.get("renders") or [])
    new_renders = [r for r in old_renders if str(r.get("filename")) != fn]
    if len(new_renders) == len(old_renders):
        raise HTTPException(status_code=404, detail="Render no encontrado.")

    renders_dir = (UPLOADS_DIR / s / "renders").resolve()
    target = (renders_dir / fn).resolve()
    if target.exists() and target.parent == renders_dir:
        target.unlink(missing_ok=True)

    manifest["renders"] = new_renders
    db.update_project_manifest(s, manifest, mark_renders_override=True)
    return {"deleted": True, "filename": fn, "renders": new_renders}


@app.post("/api/admin/projects/{slug}/plans")
async def admin_upload_project_plans(
    slug: str,
    request: Request,
    files: list[UploadFile] = File(...),
    floor: str = Form(default=""),
) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    plans_dir = (UPLOADS_DIR / s / "plans").resolve()
    plans_dir.mkdir(parents=True, exist_ok=True)
    manifest = dict(proj.get("manifest") or {})
    plans_list = list(manifest.get("plans") or [])
    existing_fns = {str(p.get("filename")) for p in plans_list}

    added: list[dict[str, Any]] = []
    for idx, pf in enumerate(files):
        if not pf.filename:
            continue
        if Path(pf.filename).suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail="Solo se permiten planos en formato PDF.")
        fname = _safe_filename(pf.filename, f"plano_{len(plans_list) + idx + 1}.pdf")
        stem = Path(fname).stem
        c = 1
        while fname in existing_fns:
            fname = f"{stem}_{c}.pdf"
            c += 1
        dst = (plans_dir / fname).resolve()
        if dst.parent != plans_dir:
            raise HTTPException(status_code=400, detail="Nombre de archivo invalido.")
        with dst.open("wb") as f:
            shutil.copyfileobj(pf.file, f)

        entry: dict[str, Any] = {
            "label": Path(pf.filename).stem.replace("_", " ").replace("-", " ").strip().upper()[:100] or fname,
            "filename": fname,
            "url": f"/files/{s}/plans/{fname}",
        }
        if floor.strip():
            entry["floor"] = floor.strip()[:60]
        plans_list.append(entry)
        existing_fns.add(fname)
        added.append(entry)

    manifest["plans"] = plans_list
    db.update_project_manifest(s, manifest)
    return {"ok": True, "slug": s, "added": added, "plans": plans_list}


@app.delete("/api/admin/projects/{slug}/plans/{filename}")
def admin_delete_project_plan(slug: str, filename: str, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    proj = db.get_project(s)
    if not proj:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    fn = _safe_filename(filename)
    manifest = dict(proj.get("manifest") or {})
    old_plans = list(manifest.get("plans") or [])
    new_plans = [p for p in old_plans if str(p.get("filename")) != fn]
    if len(new_plans) == len(old_plans):
        raise HTTPException(status_code=404, detail="Plano no encontrado.")

    plans_dir = (UPLOADS_DIR / s / "plans").resolve()
    target = (plans_dir / fn).resolve()
    if target.exists() and target.parent == plans_dir:
        target.unlink(missing_ok=True)

    manifest["plans"] = new_plans
    db.update_project_manifest(s, manifest)
    return {"deleted": True, "filename": fn, "plans": new_plans}
