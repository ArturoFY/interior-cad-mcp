"""Unified FastMCP server for SketchUp 2025, AutoCAD 2024, and Gemini Interior Rendering."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # pragma: no cover - compatibility with mcp 1.x
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from .autocad_client import AutoCADClient
from .config import Settings
from .gemini_render import GeminiRenderer
from .sketchup_client import SketchUpClient

settings = Settings.from_env()
su = SketchUpClient(
    host=settings.sketchup_host,
    port=settings.sketchup_port,
    timeout_sec=settings.sketchup_timeout_sec,
)
acad = AutoCADClient()
renderer = GeminiRenderer(
    api_key=settings.gemini_api_key,
    model=settings.gemini_image_model,
)

mcp = _MCPServer("interior-cad-mcp")


def _slug(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_\-]+", "_", text.strip())
    return clean.strip("_") or "scene"


def _as_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


# =============================================================================
# SKETCHUP 2025 TOOLS (All dimensions & coordinates in METERS)
# =============================================================================


@mcp.tool()
def su_ping() -> str:
    """Verify connection to SketchUp 2025 Ruby MCP Bridge and get active model info."""
    return _as_json(su.call("ping"))


@mcp.tool()
def su_get_model_info() -> str:
    """Inspect active SketchUp 2025 model: entity counts, tags, scenes, and bounds (meters)."""
    return _as_json(su.call("get_model_info"))


@mcp.tool()
def su_list_entities(tag: str | None = None) -> str:
    """List top-level Groups and ComponentInstances in SketchUp with bounding boxes (meters)."""
    params = {"tag": tag} if tag else {}
    return _as_json(su.call("list_entities", params))


@mcp.tool()
def su_create_tag(name: str) -> str:
    """Create or ensure a SketchUp Tag (layer) exists."""
    return _as_json(su.call("create_tag", {"name": name}))


@mcp.tool()
def su_create_room_shell(
    width: float,
    depth: float,
    height: float = 2.60,
    wall_thickness: float = 0.15,
    name_prefix: str = "Room",
    origin_x: float = 0.0,
    origin_y: float = 0.0,
    origin_z: float = 0.0,
    include_ceiling: bool = True,
) -> str:
    """Create a complete room shell in SketchUp (floor, 4 perimeter walls, optional ceiling) in METERS.

    Inner clear dimensions are `width` (X) x `depth` (Y) x `height` (Z).
    """
    return _as_json(
        su.call(
            "create_room_shell",
            {
                "width": width,
                "depth": depth,
                "height": height,
                "wall_thickness": wall_thickness,
                "name_prefix": name_prefix,
                "origin_x": origin_x,
                "origin_y": origin_y,
                "origin_z": origin_z,
                "include_ceiling": include_ceiling,
            },
        )
    )


@mcp.tool()
def su_create_wall(
    name: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    thickness: float = 0.15,
    height: float = 2.60,
    z: float = 0.0,
    tag: str = "01_ARQ_MUROS",
    color_hex: str | None = None,
) -> str:
    """Create an individual wall segment from (x1, y1) to (x2, y2) in METERS."""
    params: dict[str, Any] = {
        "name": name,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "thickness": thickness,
        "height": height,
        "z": z,
        "tag": tag,
    }
    if color_hex:
        params["color_hex"] = color_hex
    return _as_json(su.call("create_wall", params))


@mcp.tool()
def su_cut_opening(
    wall_name: str,
    offset_m: float,
    width_m: float,
    height_m: float,
    sill_height_m: float = 0.0,
) -> str:
    """Cut a door (sill_height_m=0) or window opening through an existing named wall group (METERS)."""
    return _as_json(
        su.call(
            "cut_opening",
            {
                "wall_name": wall_name,
                "offset_m": offset_m,
                "width_m": width_m,
                "height_m": height_m,
                "sill_height_m": sill_height_m,
            },
        )
    )


@mcp.tool()
def su_create_box_furniture(
    name: str,
    x: float,
    y: float,
    width: float,
    depth: float,
    height: float,
    z: float = 0.0,
    rotation_deg: float = 0.0,
    tag: str = "02_INT_MOBILIARIO",
    color_hex: str | None = None,
) -> str:
    """Create grouped parametric box furniture or carpentry volume in METERS."""
    params: dict[str, Any] = {
        "name": name,
        "x": x,
        "y": y,
        "z": z,
        "width": width,
        "depth": depth,
        "height": height,
        "rotation_deg": rotation_deg,
        "tag": tag,
    }
    if color_hex:
        params["color_hex"] = color_hex
    return _as_json(su.call("create_box_furniture", params))


@mcp.tool()
def su_list_skp_library(category: str | None = None) -> str:
    """List available local .skp furniture/component files inside SKP_LIBRARY_DIR."""
    base = settings.skp_library_dir
    search_root = (base / category) if category else base
    if not search_root.exists():
        return _as_json(
            {
                "library_dir": str(base),
                "exists": False,
                "files": [],
                "note": "Drop .skp models into category subfolders under SKP_LIBRARY_DIR.",
            }
        )
    files = sorted(
        str(p.relative_to(base))
        for p in search_root.rglob("*.skp")
        if p.is_file()
    )
    return _as_json({"library_dir": str(base), "count": len(files), "files": files})


@mcp.tool()
def su_place_skp_component(
    skp_path: str,
    x: float,
    y: float,
    z: float = 0.0,
    rotation_deg: float = 0.0,
    name: str | None = None,
    tag: str = "02_INT_MOBILIARIO",
    target_width_m: float | None = None,
    target_depth_m: float | None = None,
    target_height_m: float | None = None,
) -> str:
    """Import and place a local .skp model (absolute path or relative to SKP_LIBRARY_DIR) in METERS."""
    candidate = Path(skp_path)
    if not candidate.is_absolute():
        candidate = settings.skp_library_dir / candidate
    params: dict[str, Any] = {
        "skp_path": str(candidate.resolve()),
        "x": x,
        "y": y,
        "z": z,
        "rotation_deg": rotation_deg,
        "tag": tag,
    }
    if name:
        params["name"] = name
    if target_width_m is not None:
        params["target_width_m"] = target_width_m
    if target_depth_m is not None:
        params["target_depth_m"] = target_depth_m
    if target_height_m is not None:
        params["target_height_m"] = target_height_m
    return _as_json(su.call("place_skp_component", params))


@mcp.tool()
def su_apply_material(
    entity_name: str,
    material_name: str,
    color_hex: str | None = None,
    texture_path: str | None = None,
    tile_width_m: float | None = None,
    tile_height_m: float | None = None,
    alpha: float | None = None,
) -> str:
    """Apply a solid hex color or image texture to a named SketchUp group or component."""
    params: dict[str, Any] = {
        "entity_name": entity_name,
        "material_name": material_name,
    }
    if color_hex:
        params["color_hex"] = color_hex
    if texture_path:
        params["texture_path"] = str(Path(texture_path).expanduser().resolve())
    if tile_width_m is not None:
        params["tile_width_m"] = tile_width_m
    if tile_height_m is not None:
        params["tile_height_m"] = tile_height_m
    if alpha is not None:
        params["alpha"] = alpha
    return _as_json(su.call("apply_material", params))


@mcp.tool()
def su_create_scene_camera(
    name: str,
    eye_m: list[float],
    target_m: list[float],
    fov_deg: float = 58.0,
    perspective: bool = True,
    two_point_perspective: bool = True,
    hide_tags: list[str] | None = None,
) -> str:
    """Create/update a named SketchUp camera scene (interior perspective or orthographic plan).

    For interior perspectives, eye Z around 1.50-1.60m and FOV 55-65 deg looks natural.
    For top-down 2D plan views, set perspective=False, eye above room center, up=[0,1,0],
    and hide_tags=['01_ARQ_TECHO'].
    """
    up = [0.0, 1.0, 0.0] if not perspective and abs(eye_m[0] - target_m[0]) < 1e-3 and abs(eye_m[1] - target_m[1]) < 1e-3 else [0.0, 0.0, 1.0]
    params: dict[str, Any] = {
        "name": name,
        "eye_m": eye_m,
        "target_m": target_m,
        "up": up,
        "fov_deg": fov_deg,
        "perspective": perspective,
        "two_point_perspective": two_point_perspective,
    }
    if hide_tags:
        params["hide_tags"] = hide_tags
    return _as_json(su.call("create_scene_camera", params))


@mcp.tool()
def su_capture_viewport(
    scene_name: str | None = None,
    filename: str | None = None,
    width: int = 1600,
    height: int = 1000,
) -> str:
    """Export a high-resolution PNG screenshot of a SketchUp scene for visual inspection or AI rendering."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"{_slug(scene_name or 'viewport')}_{stamp}.png"
    out_path = settings.output_dir / "viewports" / fname
    return _as_json(
        su.call(
            "capture_viewport",
            {
                "scene_name": scene_name,
                "output_path": str(out_path),
                "width": width,
                "height": height,
            },
        )
    )


@mcp.tool()
def su_export_2d_dxf(
    scene_name: str | None = None,
    filename: str | None = None,
) -> str:
    """Export a 2D orthographic plan/elevation DXF from SketchUp ready for AutoCAD 2024."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = filename or f"{_slug(scene_name or 'plan')}_{stamp}.dxf"
    if not fname.lower().endswith(".dxf"):
        fname += ".dxf"
    out_path = settings.output_dir / "dxf" / fname
    return _as_json(
        su.call(
            "export_2d_dxf",
            {
                "scene_name": scene_name,
                "output_path": str(out_path),
            },
        )
    )


@mcp.tool()
def su_delete_entity(entity_name: str) -> str:
    """Delete a SketchUp group or component instance by name or persistent_id."""
    return _as_json(su.call("delete_entity", {"entity_name": entity_name}))


@mcp.tool()
def su_undo() -> str:
    """Undo the last atomic operation in SketchUp 2025."""
    return _as_json(su.call("undo"))


@mcp.tool()
def su_run_ruby(code: str) -> str:
    """Execute custom SketchUp Ruby code inside an undoable operation (advanced escape hatch)."""
    return _as_json(su.call("run_ruby", {"code": code}))


# =============================================================================
# AUTOCAD 2024 TOOLS (Live Windows COM + Headless ezdxf)
# =============================================================================


@mcp.tool()
def acad_status() -> str:
    """Check AutoCAD 2024 Windows COM connectivity and DXF toolchain availability."""
    return _as_json(acad.status())


@mcp.tool()
def acad_setup_interior_layers(
    dxf_path: str | None = None,
    apply_to_live_autocad: bool = False,
) -> str:
    """Create standard interior architecture layers (A-MUROS, A-MOBILIARIO, A-COTAS, etc.)."""
    result: dict[str, Any] = {}
    if dxf_path:
        result["dxf"] = acad.setup_layers_dxf(Path(dxf_path).expanduser().resolve())
    if apply_to_live_autocad:
        result["live_autocad"] = acad.setup_layers_live()
    if not result:
        default_dxf = settings.output_dir / "dxf" / "interior_plan.dxf"
        result["dxf"] = acad.setup_layers_dxf(default_dxf)
    return _as_json(result)


@mcp.tool()
def acad_add_plan_elements_dxf(
    dxf_path: str,
    rectangles: list[dict[str, Any]] | None = None,
    lines: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    dimensions: list[dict[str, Any]] | None = None,
) -> str:
    """Add 2D walls/furniture rectangles, lines, room labels, and aligned dimensions to a DXF plan (METERS)."""
    return _as_json(
        acad.add_plan_elements_dxf(
            dxf_path=Path(dxf_path).expanduser().resolve(),
            rectangles=rectangles,
            lines=lines,
            labels=labels,
            dimensions=dimensions,
        )
    )


@mcp.tool()
def acad_open_dxf_live(dxf_path: str) -> str:
    """Open a DXF file directly inside the running AutoCAD 2024 desktop window on Windows 11."""
    return _as_json(acad.open_dxf_in_autocad(Path(dxf_path).expanduser().resolve()))


@mcp.tool()
def acad_send_command(command: str) -> str:
    """Send a native AutoCAD command string to the active AutoCAD 2024 document (Windows COM)."""
    return _as_json(acad.send_command_live(command))


# =============================================================================
# GOOGLE GEMINI IMAGE API (NANO BANANA) POST-RENDER TOOLS
# =============================================================================


@mcp.tool()
def render_perspective_gemini(
    viewport_image_path: str,
    instructions: str,
    style: str = "modern contemporary warm minimalism",
    lighting: str = "soft natural daylight with warm indirect LED accents",
    reference_image_paths: list[str] | None = None,
    output_filename: str | None = None,
    preserve_geometry: bool = True,
) -> str:
    """Generate a photorealistic interior render from a SketchUp PNG screenshot via Google Gemini Image API."""
    src = Path(viewport_image_path).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = output_filename or f"render_{_slug(src.stem)}_{stamp}.png"
    out_path = settings.output_dir / "renders" / fname
    refs = [Path(p).expanduser().resolve() for p in (reference_image_paths or [])]

    return _as_json(
        renderer.render_from_viewport(
            viewport_image_path=src,
            instructions=instructions,
            output_path=out_path,
            style=style,
            lighting=lighting,
            reference_images=refs,
            preserve_geometry=preserve_geometry,
        )
    )


@mcp.tool()
def render_style_variations(
    viewport_image_path: str,
    base_instructions: str,
    variants: list[dict[str, str]],
    reference_image_paths: list[str] | None = None,
) -> str:
    """Render multiple lighting or material variants from one SketchUp perspective in batch.

    Each item in `variants` accepts keys: `name`, `style`, `lighting`, `extra_instructions`.
    """
    src = Path(viewport_image_path).expanduser().resolve()
    refs = [Path(p).expanduser().resolve() for p in (reference_image_paths or [])]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    outputs = []
    for idx, var in enumerate(variants, start=1):
        vname = _slug(var.get("name", f"variant_{idx}"))
        out_path = settings.output_dir / "renders" / f"render_{_slug(src.stem)}_{vname}_{stamp}.png"
        combined = f"{base_instructions}. {var.get('extra_instructions', '')}".strip()
        res = renderer.render_from_viewport(
            viewport_image_path=src,
            instructions=combined,
            output_path=out_path,
            style=var.get("style", "modern contemporary warm minimalism"),
            lighting=var.get("lighting", "soft natural daylight"),
            reference_images=refs,
            preserve_geometry=True,
        )
        outputs.append({"variant": vname, **res})
    return _as_json({"count": len(outputs), "renders": outputs})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
