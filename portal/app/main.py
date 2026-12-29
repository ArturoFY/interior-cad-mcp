"""FastAPI Backend for Interior CAD MCP Client 3D Showcase Portal & Admin Panel (v1.1.0)."""

from __future__ import annotations

import hmac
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
    hash_pin,
    sign_session,
    verify_pin,
    verify_publish_token,
    verify_session,
)
from .db import PortalDB

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.environ.get("PORTAL_DATA_DIR", str(BASE_DIR.parent / "portal_data"))).resolve()
UPLOADS_DIR = DATA_DIR / "uploads"
BRAND_DIR = DATA_DIR / "brand"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
BRAND_DIR.mkdir(parents=True, exist_ok=True)

db = PortalDB(DATA_DIR / "portal.db")

app = FastAPI(title="Interior CAD 3D Studio Portal", version="1.9.0", docs_url=None, redoc_url=None)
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


def _is_admin(request: Request) -> bool:
    sess = verify_session(request.cookies.get(ADMIN_COOKIE))
    return bool(sess and sess.get("role") == "admin")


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
    return {
        "studio_name": b.get("studio_name", "ATELIER 3D STUDIO"),
        "tagline": b.get("tagline", "Arquitectura & Diseno Interior 3D"),
        "accent_color": b.get("accent_color", "#D69630"),
        "whatsapp_number": b.get("whatsapp_number", ""),
        "logo_url": f"/brand/{b['logo_filename']}" if b.get("logo_filename") else "",
    }


# =============================================================================
# HEALTH & PAGES
# =============================================================================


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": "1.9.0"}


@app.get("/", response_class=HTMLResponse)
def landing_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin", response_class=HTMLResponse)
def admin_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/p/{slug}", response_class=HTMLResponse)
def client_project_page(slug: str) -> FileResponse:
    _safe_slug(slug)
    return FileResponse(STATIC_DIR / "client.html")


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
# CLIENT PROJECT API & PROTECTED FILE SERVING
# =============================================================================


class PinUnlockRequest(BaseModel):
    pin: str


class ClientFeedbackRequest(BaseModel):
    author_name: str
    section: str = "General"
    message: str = ""
    approval_status: str | None = None  # "approved" | "changes_requested" | None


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
    # Strictly enforce server-side visibility toggles (budget & melamine hidden by default!)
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
        db.update_project_flags(s, {"approval_status": body.approval_status})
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

    # Hide melamine cutlist diagram file if show_melamine is OFF (unless admin)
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
    location = str(meta.get("location") or "").strip()[:120]
    description = str(meta.get("description") or "").strip()[:1000]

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
        location=location,
        description=description,
        manifest=manifest,
        access_pin_hash=pin_hash,
        show_budget=show_budget,
        show_melamine=show_melamine,
    )

    return {
        "published": True,
        "slug": slug,
        "client_path": f"/p/{slug}",
        "admin_path": "/admin",
        "has_pin": bool(saved["access_pin_hash"]),
        "show_budget": bool(saved["show_budget"]),
        "show_melamine": bool(saved["show_melamine"]),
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
    location: str | None = None
    description: str | None = None
    is_active: bool | None = None
    show_budget: bool | None = None
    show_melamine: bool | None = None
    access_pin: str | None = None  # pass "" to remove PIN, non-empty to set/change PIN
    approval_status: str | None = None


class BrandingUpdateRequest(BaseModel):
    studio_name: str | None = None
    tagline: str | None = None
    accent_color: str | None = None
    whatsapp_number: str | None = None


@app.post("/api/admin/login")
def admin_login(body: AdminLoginRequest) -> JSONResponse:
    if not hmac.compare_digest(body.password.strip(), get_admin_password().strip()):
        raise HTTPException(status_code=401, detail="Contrasena incorrecta.")
    resp = JSONResponse({"authenticated": True})
    resp.set_cookie(
        key=ADMIN_COOKIE,
        value=sign_session({"role": "admin"}, ttl_sec=86400 * 7),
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
    return {
        "branding": _branding_payload(),
        "projects": db.list_projects(),
        "comments": db.list_comments(),
    }


@app.patch("/api/admin/projects/{slug}")
def admin_update_project(slug: str, body: ProjectUpdateRequest, request: Request) -> dict[str, Any]:
    _require_admin(request)
    s = _safe_slug(slug)
    if not db.get_project(s):
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

    updates: dict[str, Any] = {}
    for k in ("title", "client_name", "location", "description", "approval_status"):
        val = getattr(body, k)
        if val is not None:
            updates[k] = val
    for bkey in ("is_active", "show_budget", "show_melamine"):
        val = getattr(body, bkey)
        if val is not None:
            updates[bkey] = int(bool(val))
    if body.access_pin is not None:
        updates["access_pin_hash"] = hash_pin(body.access_pin) if body.access_pin.strip() else ""

    updated = db.update_project_flags(s, updates)
    return {"ok": True, "slug": s, "is_active": bool(updated["is_active"]), "show_budget": bool(updated["show_budget"]), "show_melamine": bool(updated["show_melamine"]), "has_pin": bool(updated["access_pin_hash"])}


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


# --- Admin Render & Plan Asset Management (v1.9.0) ---


class RenderMetaItem(BaseModel):
    filename: str
    label: str | None = None
    scene: str | None = None
    mode: str | None = None  # "day" | "night" | "other"
    floor: str | None = None
    room: str | None = None


class AdminRendersUpdateRequest(BaseModel):
    renders: list[RenderMetaItem]


@app.put("/api/admin/projects/{slug}/renders")
def admin_update_project_renders(slug: str, body: AdminRendersUpdateRequest, request: Request) -> dict[str, Any]:
    """Update render ordering, labels, scene pairing (Day/Night sync), floor, and room tags."""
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

    # Preserve any existing render not listed (safe non-destructive reorder/update)
    for fn, base in existing_by_fn.items():
        if fn not in seen:
            updated_renders.append(base)

    manifest["renders"] = updated_renders
    db.update_project_manifest(s, manifest)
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
    """Upload one or more renders directly from /admin and attach optional scene/Day/Night metadata."""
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
        # Prevent silent overwrite collision when uploading similarly named files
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
    db.update_project_manifest(s, manifest)
    return {"ok": True, "slug": s, "added": added, "renders": renders_list}


@app.delete("/api/admin/projects/{slug}/renders/{filename}")
def admin_delete_project_render(slug: str, filename: str, request: Request) -> dict[str, Any]:
    """Delete a single render from a project."""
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
    db.update_project_manifest(s, manifest)
    return {"deleted": True, "filename": fn, "renders": new_renders}


@app.post("/api/admin/projects/{slug}/plans")
async def admin_upload_project_plans(
    slug: str,
    request: Request,
    files: list[UploadFile] = File(...),
    floor: str = Form(default=""),
) -> dict[str, Any]:
    """Upload one or more PDF plan sheets directly from /admin."""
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
    """Delete a single PDF plan from a project."""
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
