"""Centralized configuration for interior-cad-mcp."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _repo_root() -> Path:
    # src/interior_cad_mcp/config.py -> repo root is 3 levels up
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    sketchup_host: str
    sketchup_port: int
    sketchup_timeout_sec: float
    skp_library_dir: Path
    output_dir: Path
    gemini_api_key: str
    gemini_image_model: str
    cad_template_path: Path | None = None
    portal_url: str = ""
    portal_publish_token: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        root = _repo_root()
        lib_raw = os.environ.get("SKP_LIBRARY_DIR", "").strip()
        out_raw = os.environ.get("OUTPUT_DIR", "").strip()
        tpl_raw = os.environ.get("CAD_TEMPLATE_PATH", "").strip()
        return cls(
            sketchup_host=os.environ.get("SKETCHUP_HOST", "127.0.0.1"),
            sketchup_port=int(os.environ.get("SKETCHUP_PORT", "9876")),
            sketchup_timeout_sec=float(os.environ.get("SKETCHUP_TIMEOUT_SEC", "30")),
            skp_library_dir=Path(lib_raw).expanduser().resolve()
            if lib_raw
            else (root / "assets" / "skp_library").resolve(),
            output_dir=Path(out_raw).expanduser().resolve()
            if out_raw
            else (root / "outputs").resolve(),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_image_model=os.environ.get(
                "GEMINI_IMAGE_MODEL", "gemini-nano-banana-3"
            ).strip(),
            cad_template_path=Path(tpl_raw).expanduser().resolve() if tpl_raw else None,
            portal_url=os.environ.get("PORTAL_URL", "").strip().rstrip("/"),
            portal_publish_token=os.environ.get("PORTAL_PUBLISH_TOKEN", "").strip(),
        )
