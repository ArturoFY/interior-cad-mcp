"""HTTP Multipart Publisher connecting Antigravity MCP to the self-hosted Client 3D Portal (v1.1.0)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import requests


def publish_project_to_portal(
    portal_url: str,
    publish_token: str,
    manifest: dict[str, Any],
    model_glb_path: Path | None = None,
    render_paths: list[Path] | None = None,
    plan_pdf_paths: list[Path] | None = None,
    melamine_diagram_path: Path | None = None,
    timeout_sec: float = 120.0,
) -> dict[str, Any]:
    """Upload a complete project bundle (.glb, renders, PDFs, manifest) to the VPS Client Portal."""
    base = (portal_url or "").strip().rstrip("/")
    token = (publish_token or "").strip()
    if not base:
        raise ValueError("PORTAL_URL is not configured. Set PORTAL_URL in mcp_config.json or pass portal_url.")
    if not token:
        raise ValueError("PORTAL_PUBLISH_TOKEN is not configured. Set PORTAL_PUBLISH_TOKEN in mcp_config.json.")

    endpoint = f"{base}/api/publish"
    opened_files: list[Any] = []
    multipart: list[tuple[str, Any]] = []

    try:
        if model_glb_path and model_glb_path.exists():
            fh = model_glb_path.open("rb")
            opened_files.append(fh)
            multipart.append(("model_glb", (model_glb_path.name, fh, "model/gltf-binary")))

        for rp in render_paths or []:
            if rp.exists():
                fh = rp.open("rb")
                opened_files.append(fh)
                ctype = "image/jpeg" if rp.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                multipart.append(("renders", (rp.name, fh, ctype)))

        for pp in plan_pdf_paths or []:
            if pp.exists():
                fh = pp.open("rb")
                opened_files.append(fh)
                multipart.append(("plans", (pp.name, fh, "application/pdf")))

        if melamine_diagram_path and melamine_diagram_path.exists():
            fh = melamine_diagram_path.open("rb")
            opened_files.append(fh)
            multipart.append(("melamine_diagram", (melamine_diagram_path.name, fh, "image/png")))

        resp = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}"},
            data={"manifest_json": json.dumps(manifest, ensure_ascii=False)},
            files=multipart,
            timeout=timeout_sec,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Portal publish failed (HTTP {resp.status_code}): {resp.text[:300]}")
        res = resp.json()
        res["client_url"] = f"{base}{res.get('client_path', '')}"
        res["admin_url"] = f"{base}{res.get('admin_path', '/admin')}"
        return res
    finally:
        for fh in opened_files:
            try:
                fh.close()
            except Exception:
                pass


def save_local_portal_bundle(
    output_dir: Path,
    manifest: dict[str, Any],
    model_glb_path: Path | None = None,
    render_paths: list[Path] | None = None,
    plan_pdf_paths: list[Path] | None = None,
    melamine_diagram_path: Path | None = None,
) -> dict[str, Any]:
    """Save a local preview copy of the published portal bundle (useful for offline/dry-run verification)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    if model_glb_path and model_glb_path.exists():
        dst = output_dir / "model.glb"
        if model_glb_path.resolve() != dst.resolve():
            shutil.copy2(model_glb_path, dst)
        copied.append(str(dst))
    for rp in render_paths or []:
        if rp.exists():
            dst = output_dir / rp.name
            if rp.resolve() != dst.resolve():
                shutil.copy2(rp, dst)
            copied.append(str(dst))
    for pp in plan_pdf_paths or []:
        if pp.exists():
            dst = output_dir / pp.name
            if pp.resolve() != dst.resolve():
                shutil.copy2(pp, dst)
            copied.append(str(dst))
    if melamine_diagram_path and melamine_diagram_path.exists():
        dst = output_dir / melamine_diagram_path.name
        if melamine_diagram_path.resolve() != dst.resolve():
            shutil.copy2(melamine_diagram_path, dst)
        copied.append(str(dst))
    m_path = output_dir / "manifest.json"
    m_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"local_bundle_dir": str(output_dir), "manifest_path": str(m_path), "files": copied}
